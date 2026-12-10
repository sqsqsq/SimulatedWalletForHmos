"""S07 观察者首屏、5s 纯 Node 状态探针、双重去重、有界中性续行、检查点授权续更及共享回执装置链测试。"""
from __future__ import annotations

import contextlib
import hashlib
import io
import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import yaml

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


class S07ObserverBriefTests(unittest.TestCase):
    """S07 表第 1 行：Brief 首屏与段落/授权边界。"""

    def _two_case_suite(self, root: Path, *, auto_segment: str = "initial", authorize_update: bool = False) -> Path:
        suite_dir = root / "s07-brief-suite"
        suite_dir.mkdir(parents=True, exist_ok=True)
        suite = {
            "suite_id": "s07-brief-suite",
            "status": "running",
            "authorize_update": authorize_update,
            "cases": ["auto-topup", "car-key-sharing"],
            "case_states": {
                "auto-topup": {
                    "case": "auto-topup",
                    "feature": "AR90006",
                    "status": "running",
                    "after_initial": "update",
                    "authorize_update": authorize_update,
                    "checkpoint_stage": auto_segment,
                    "resumed_update": {"at": "2026-12-09T10:00:00"} if auto_segment == "update" else None,
                    "effective_end_at": "story:submitted",
                    "cursor": 7,
                    "model_cursor": 3,
                },
                "car-key-sharing": {
                    "case": "car-key-sharing",
                    "feature": "ISSUE-206",
                    "status": "running",
                    "after_initial": None,
                    "authorize_update": False,
                    "checkpoint_stage": None,
                    "effective_end_at": "phase:plan",
                    "cursor": 5,
                    "model_cursor": 2,
                },
            },
            "events": [],
        }
        (suite_dir / "suite.json").write_text(json.dumps(suite, ensure_ascii=False, indent=2), encoding="utf-8")
        return suite_dir

    def test_observer_brief_two_case_limit_readonly_and_initial_boundary(self) -> None:
        with tempfile.TemporaryDirectory(prefix="s07-brief-") as td:
            root = Path(td)
            suite_dir = self._two_case_suite(root, auto_segment="initial", authorize_update=False)
            before_bytes = (suite_dir / "suite.json").read_bytes()
            buf = io.StringIO()
            with mock.patch.object(rmc, "SUITES_ROOT", root), contextlib.redirect_stdout(buf):
                code = rmc.command_observer_brief("s07-brief-suite")
            self.assertEqual(0, code)
            out = buf.getvalue()
            lines = out.splitlines()
            self.assertLessEqual(len(lines), 150, f"observer-brief 超限：{len(lines)} 行")
            self.assertIn("auto-topup（initial 段）", out)
            self.assertIn("car-key-sharing（initial 段）", out)
            self.assertNotIn("auto-topup（update 段", out)
            self.assertNotIn("resume-update", out)
            self.assertNotIn("--authorize-update", out)
            self.assertEqual(before_bytes, (suite_dir / "suite.json").read_bytes(), "observer-brief 必须严格只读")

    def test_observer_brief_rejects_missing_malformed_and_over_limit(self) -> None:
        with tempfile.TemporaryDirectory(prefix="s07-brief-bad-") as td:
            root = Path(td)
            self._two_case_suite(root, auto_segment="initial", authorize_update=False)
            with mock.patch.object(rmc, "SUITES_ROOT", root), \
                    mock.patch.object(rmc, "OBSERVER_BRIEF_FILE", root / "missing.md"):
                with self.assertRaises(SystemExit):
                    rmc.command_observer_brief("s07-brief-suite")

            bad_cases = root / "cases"
            (bad_cases / "auto-topup").mkdir(parents=True)
            (bad_cases / "car-key-sharing").mkdir(parents=True)
            (bad_cases / "auto-topup" / "OBSERVER-BRIEF.md").write_text("# 无段标记\n", encoding="utf-8")
            (bad_cases / "car-key-sharing" / "OBSERVER-BRIEF.md").write_text(
                "<!-- segment:initial -->\n正文。\n<!-- /segment:initial -->\n", encoding="utf-8"
            )
            with mock.patch.object(rmc, "SUITES_ROOT", root), mock.patch.object(rmc, "CASES_ROOT", bad_cases):
                with self.assertRaises(SystemExit):
                    rmc.command_observer_brief("s07-brief-suite")

            # 超出 150 行硬拒，不得截断输出
            (bad_cases / "auto-topup" / "OBSERVER-BRIEF.md").write_text(
                "<!-- segment:initial -->\n" + "\n".join(f"line-{i}" for i in range(160)) + "\n<!-- /segment:initial -->\n",
                encoding="utf-8",
            )
            with mock.patch.object(rmc, "SUITES_ROOT", root), mock.patch.object(rmc, "CASES_ROOT", bad_cases):
                with self.assertRaises(SystemExit):
                    rmc.command_observer_brief("s07-brief-suite")


class S07ProbeDedupAndStallTests(unittest.TestCase):
    """S07 表第 2、3 行：5s 纯 Node 状态探针、结构化/NL 双重去重、清窗及有界中性续行。"""

    def test_pure_node_probe_real_timeout_bad_json_and_fallback(self) -> None:
        with tempfile.TemporaryDirectory(prefix="s07-probe-") as td:
            ws = Path(td) / "proj"
            link_framework(ws)
            shutil.copytree(DEV_EXT_ROOT, ws / "doc" / "extensions")
            fid = "LOCAL7001"
            ok = rmc.probe_story_cli_status(ws, fid, timeout=5.0)
            self.assertTrue(ok.get("ok"), ok)
            self.assertTrue(ok.get("available"), ok)
            self.assertEqual("S1", ok.get("stage"))
            self.assertLessEqual(rmc.STORY_CLI_PROBE_TIMEOUT_SEC, 5.0)

            with mock.patch.object(rmc.subprocess, "run", side_effect=subprocess.TimeoutExpired(["node"], 5)):
                to_res = rmc.probe_story_cli_status(ws, fid, timeout=5.0)
            self.assertFalse(to_res["ok"])
            self.assertIn("timeout", to_res["error"])

            with mock.patch.object(rmc.subprocess, "run", return_value=subprocess.CompletedProcess(["node"], 0, stdout="{bad", stderr="")):
                bad_res = rmc.probe_story_cli_status(ws, fid, timeout=5.0)
            self.assertFalse(bad_res["ok"])
            self.assertIn("malformed_json", bad_res["error"])

    def test_structured_dedup_retry_new_basis_and_stale_window_clear(self) -> None:
        with tempfile.TemporaryDirectory(prefix="s07-dedup-") as td:
            bundle = Path(td)
            suite_dir = bundle / "s-dedup"
            suite_dir.mkdir(parents=True)
            rec = {
                "case": "c1", "feature": "AR-1", "run_id": "r1",
                "status": rmc.WAITING_STATUS, "after_initial": None,
                "current_phase": "story", "answered_steps": [], "answered_questions": [],
                "interaction_script": [],
                "last_awaiting": {"turn": 1, "kind": "story_gate", "prompt": "请确认需求范围？", "prompt_complete": True},
                "story_cli_status": {"ok": True, "available": True, "outcome": "wait", "kind": "human_question",
                                     "question": "q-scope-1", "basis": "b-1"},
            }
            suite = {"suite_id": "s-dedup", "bundle_root": str(bundle), "case_states": {"c1": rec}, "events": []}
            # 第 1 次派单建立结构化待答；相同 `(question, basis)` 在同段重 poll 不重复派
            self.assertTrue(rmc.is_new_gate(rec))
            rmc.request_host_reply(rec, suite)
            self.assertEqual("initial:q-scope-1:b-1", rec["last_adaptive_request"]["structured_dedup_key"])
            self.assertFalse(rmc.is_new_gate(rec))
            self.assertEqual(1, len(rmc.adaptive_requests(suite)))

            # 发送失败（refused）沿原待答重试，不得记为已答
            with mock.patch.object(rmc, "load_suite", return_value=(suite_dir, suite)), \
                    mock.patch.object(rmc, "refresh_record", side_effect=lambda r: r), \
                    mock.patch.object(rmc, "save_suite"), \
                    mock.patch.object(rmc, "invoke_case", return_value=(1, {"ok": False, "error": "busy"}, "", "")), \
                    mock.patch("builtins.print"):
                rc_fail = rmc.command_reply("s-dedup", "c1", "确认不拆单", "answered", "r", [], [], "answered", "r1", "1")
            self.assertEqual(1, rc_fail)
            self.assertEqual([], rec["answered_questions"])
            self.assertEqual(1, len(rmc.adaptive_requests(suite)), "失败后同待答必须仍可重试")

            # 成功才记已答；随后即不再出现在 adaptive_requests
            with mock.patch.object(rmc, "load_suite", return_value=(suite_dir, suite)), \
                    mock.patch.object(rmc, "refresh_record", side_effect=lambda r: r), \
                    mock.patch.object(rmc, "save_suite"), \
                    mock.patch.object(rmc, "invoke_case", return_value=(0, {"ok": True, "delivered": []}, "", "")), \
                    mock.patch("builtins.print"):
                rc_ok = rmc.command_reply("s-dedup", "c1", "确认不拆单", "answered", "r", [], [], "answered", "r1", "1")
            self.assertEqual(0, rc_ok)
            self.assertIsNotNone(rmc.answered_question(rec, "q-scope-1", "b-1", "initial"))
            self.assertEqual([], rmc.adaptive_requests(suite))

            # basis 变化即使同 turn 也重新打开询问
            rec["story_cli_status"] = {"ok": True, "available": True, "outcome": "wait", "kind": "human_question",
                                       "question": "q-scope-1", "basis": "b-2"}
            self.assertTrue(rmc.is_new_gate(rec))
            rmc.request_host_reply(rec, suite)
            self.assertEqual("initial:q-scope-1:b-2", rec["last_adaptive_request"]["structured_dedup_key"])

            # 离开 WAITING_STATUS 清空 last_awaiting 与待答展示
            rec["status"] = "running"
            rmc._clear_stale_awaiting(rec)
            self.assertIsNone(rec["last_awaiting"])
            self.assertIsNone(rec["last_adaptive_request"])
            self.assertEqual("idle", rec["interaction_state"])

    def test_bounded_neutral_stall_three_windows_and_reset_on_progress_or_question(self) -> None:
        with tempfile.TemporaryDirectory(prefix="s07-stall-") as td:
            ws = Path(td) / "ws"
            fr = ws / "doc" / "features" / "AR-1" / "AR" / "story-src"
            fr.mkdir(parents=True)
            (fr / "state.json").write_text(json.dumps({"schema": 1, "feature": "AR-1", "step": 1}), encoding="utf-8")
            bundle = Path(td) / "bundle"
            rec = {
                "case": "c1", "feature": "AR-1", "workspace": str(ws), "run_id": "r1",
                "status": rmc.WAITING_STATUS, "current_phase": "story", "highest_phase_reached": "story",
                "last_awaiting": {"turn": 1, "kind": "story_gate", "prompt": "", "no_question": True, "prompt_complete": True},
                "story_cli_status": {"ok": True, "available": True, "outcome": "action", "next": "project"},
            }
            suite = {"suite_id": "s-stall", "bundle_root": str(bundle), "case_states": {"c1": rec}, "events": []}

            # 第 1 个停轮：入队失败不增计数；重连成功计数 1；同 turn 重 poll 不增计数
            with mock.patch.object(rmc, "invoke_case", return_value=(1, {"ok": False, "error": "err"}, "", "")):
                self.assertTrue(rmc._handle_bounded_stall(rec, suite, rec["story_cli_status"]))
            self.assertEqual(0, len((rec.get("stall_state") or {}).get("stalled_windows") or []))

            with mock.patch.object(rmc, "invoke_case", return_value=(0, {"ok": True}, "", "")) as m_inv:
                self.assertTrue(rmc._handle_bounded_stall(rec, suite, rec["story_cli_status"]))
                self.assertTrue(rmc._handle_bounded_stall(rec, suite, rec["story_cli_status"]))
            self.assertEqual(1, m_inv.call_count, "同真实停轮重 poll 只能入队一次")
            self.assertEqual(1, len(rec["stall_state"]["stalled_windows"]))

            # 第 2 个不同真实停轮：允许第 2 次中性催办，仍未到 stalled_no_question
            rec["last_awaiting"]["turn"] = 2
            with mock.patch.object(rmc, "invoke_case", return_value=(0, {"ok": True}, "", "")) as m_inv2:
                self.assertTrue(rmc._handle_bounded_stall(rec, suite, rec["story_cli_status"]))
            self.assertEqual(1, m_inv2.call_count)
            self.assertEqual(2, len(rec["stall_state"]["stalled_windows"]))
            self.assertFalse(rec.get("stalled_no_question"))

            # state.json 发生实质变化（非时间戳）：清零计数后重新累计
            (fr / "state.json").write_text(json.dumps({"schema": 1, "feature": "AR-1", "step": 2}), encoding="utf-8")
            rec["last_awaiting"]["turn"] = 3
            with mock.patch.object(rmc, "invoke_case", return_value=(0, {"ok": True}, "", "")):
                self.assertTrue(rmc._handle_bounded_stall(rec, suite, rec["story_cli_status"]))
            self.assertEqual(1, len(rec["stall_state"]["stalled_windows"]), "实质变化后应先清零再记第 1 轮")

            # 第 2、3 个无进展新停轮 → 精确在 第 3 轮派生 stalled_no_question 并停报
            rec["last_awaiting"]["turn"] = 4
            with mock.patch.object(rmc, "invoke_case", return_value=(0, {"ok": True}, "", "")):
                self.assertTrue(rmc._handle_bounded_stall(rec, suite, rec["story_cli_status"]))
            rec["last_awaiting"]["turn"] = 5
            with mock.patch.object(rmc, "invoke_case", side_effect=AssertionError("第 3 轮不得继续入队第 3 次催办")):
                self.assertTrue(rmc._handle_bounded_stall(rec, suite, rec["story_cli_status"]))
            self.assertTrue(rec["stalled_no_question"])
            self.assertEqual("stalled_no_question", rec["stall_state"]["status"])
            self.assertEqual(3, len(rec["stall_state"]["stalled_windows"]))
            self.assertEqual("stalled_no_question", rmc.derive_case_action(rec))

            # 非空 NL 话术不得凭空清零停轮状态；仅结构化真问或实质推进才清零
            rec["last_awaiting"] = {"turn": 6, "kind": "story_gate", "prompt": "日限额取 200 还是 300？", "prompt_complete": True}
            self.assertFalse(rmc._handle_bounded_stall(rec, suite, rec["story_cli_status"]))
            self.assertTrue(rec["stalled_no_question"], "nl 提示交观察者裁决，不得直接清零停轮态")
            structured_probe = {"ok": True, "available": True, "outcome": "wait", "kind": "human_question", "question": "materials-1", "basis": "b-1"}
            self.assertFalse(rmc._handle_bounded_stall(rec, suite, structured_probe))
            self.assertFalse(rec["stalled_no_question"])

    def test_r3_non_empty_stop_turn_prompts_reach_observer_without_keyword_filter(self) -> None:
        """S07 R3：取消关键词/标点过滤后，所有非空公开停轮话术（除非显式 no_question=True）一律原样送观察者，不截成中性催办。"""
        with tempfile.TemporaryDirectory(prefix="s07-r3-obs-") as td:
            bundle = Path(td)
            for idx, prompt in enumerate((
                "请确认本单使用哪个限额？",
                "本单的单笔限额取哪个值，烦请明确。",
                "正文已写，继续整理。",
            ), start=1):
                rec = {
                    "case": f"c{idx}", "feature": "AR-1", "run_id": "r1",
                    "status": rmc.WAITING_STATUS, "current_phase": "story",
                    "last_awaiting": {"turn": idx, "kind": "story_gate", "prompt": prompt, "prompt_complete": True},
                    "story_cli_status": {"ok": True, "available": True, "outcome": "action", "next": "project"},
                }
                suite = {"suite_id": f"s-r3-{idx}", "bundle_root": str(bundle), "case_states": {f"c{idx}": rec}, "events": []}
                with mock.patch.object(rmc, "invoke_case", side_effect=AssertionError("非空停轮提示不得截流发中性催办")):
                    self.assertFalse(rmc._handle_bounded_stall(rec, suite, rec["story_cli_status"]), prompt)
                self.assertEqual("nl", rmc._question_classification(rec, rec["story_cli_status"]))
                rmc.request_host_reply(rec, suite)
                self.assertEqual("adaptive_reply_required", rec["interaction_state"])
                self.assertEqual(prompt, rec["last_adaptive_request"]["model_prompt"])
                self.assertEqual(prompt, rec["last_adaptive_request"]["question"])

            # 仅显式 no_question=True 或空 prompt 时进入有界中性续行
            for label, awaiting in (
                ("explicit_no_question", {"turn": 9, "kind": "story_gate", "prompt": "状态检查提示", "no_question": True, "prompt_complete": True}),
                ("empty_prompt", {"turn": 10, "kind": "story_gate", "prompt": "", "prompt_complete": True}),
            ):
                rec_n = {
                    "case": label, "feature": "AR-1", "run_id": "r1",
                    "status": rmc.WAITING_STATUS, "current_phase": "story",
                    "last_awaiting": awaiting,
                    "story_cli_status": {"ok": True, "available": True, "outcome": "action", "next": "project"},
                }
                suite_n = {"suite_id": f"s-{label}", "bundle_root": str(bundle), "case_states": {label: rec_n}, "events": []}
                with mock.patch.object(rmc, "invoke_case", return_value=(0, {"ok": True}, "", "")) as m_inv:
                    self.assertTrue(rmc._handle_bounded_stall(rec_n, suite_n, rec_n["story_cli_status"]), label)
                self.assertEqual(1, m_inv.call_count)
                self.assertEqual("neutral_sent", rec_n["last_reply_status"])

    def test_f5_observer_neutral_shares_bounded_stall_limit_and_progress_reset(self) -> None:
        """F5：观察者判定 reply_kind=neutral 与无问停轮共用同一段窗口计数/去重，两次受理后第 3 个不同无进展窗口在 command_reply 收敛 stalled_no_question，非 neutral 真正答复才清零。"""
        with tempfile.TemporaryDirectory(prefix="s07-f5-neutral-") as td:
            bundle = Path(td)
            ws = bundle / "ws"
            fr = ws / "doc" / "features" / "AR-1" / "AR" / "story-src"
            fr.mkdir(parents=True)
            (fr / "state.json").write_text(json.dumps({"schema": 1, "feature": "AR-1", "step": 1}), encoding="utf-8")
            rec = {
                "case": "c1", "feature": "AR-1", "run_id": "r1", "workspace": str(ws),
                "status": rmc.WAITING_STATUS, "current_phase": "story", "highest_phase_reached": "story",
                "last_awaiting": {"turn": 1, "kind": "story_gate", "prompt": "还在梳理材料。", "prompt_complete": True},
                "story_cli_status": {"ok": True, "available": True, "outcome": "action", "next": "project"},
            }
            suite_dir = bundle / "s-f5"
            suite_dir.mkdir(parents=True)
            suite = {"suite_id": "s-f5", "bundle_root": str(bundle), "case_states": {"c1": rec}, "events": []}
            rmc.save_suite(suite_dir / "suite.json", suite)

            def sim_poll(turn: int, prompt: str) -> None:
                _, s_cur = rmc.load_suite("s-f5")
                r = s_cur["case_states"]["c1"]
                r["last_awaiting"] = {"turn": turn, "kind": "story_gate", "prompt": prompt, "prompt_complete": True}
                if not rmc._handle_bounded_stall(r, s_cur, r["story_cli_status"]):
                    if not r.get("stalled_no_question") and rmc.is_new_gate(r):
                        rmc.request_host_reply(r, s_cur)
                rmc.save_suite(suite_dir / "suite.json", s_cur)

            with mock.patch.object(rmc, "SUITES_ROOT", bundle), \
                    mock.patch.object(rmc, "refresh_record", side_effect=lambda r: r):
                # 窗口 1（nl -> 观察者 neutral，计第 1 次）
                sim_poll(1, "还在梳理材料。")
                with mock.patch.object(rmc, "invoke_case", return_value=(0, {"ok": True}, "", "")) as m1, \
                        contextlib.redirect_stdout(io.StringIO()):
                    rc1 = rmc.command_reply("s-f5", "c1", "请继续", reply_mode="adaptive", reply_kind="neutral", run_id="r1", turn="1")
                self.assertEqual((0, 1), (rc1, m1.call_count))
                _, s1 = rmc.load_suite("s-f5")
                r1 = s1["case_states"]["c1"]
                self.assertEqual(1, len(r1["stall_state"]["stalled_windows"]))
                self.assertFalse(r1["stalled_no_question"])

                # 窗口 2（nl 再次到来不得清零，观察者 neutral，计第 2 次）
                sim_poll(2, "准备下一步。")
                _, s2_pre = rmc.load_suite("s-f5")
                self.assertEqual(1, len(s2_pre["case_states"]["c1"]["stall_state"]["stalled_windows"]), "nl 停轮不可清零前序中性窗口")
                with mock.patch.object(rmc, "invoke_case", return_value=(0, {"ok": True}, "", "")) as m2, \
                        contextlib.redirect_stdout(io.StringIO()):
                    rc2 = rmc.command_reply("s-f5", "c1", "请继续", reply_mode="adaptive", reply_kind="neutral", run_id="r1", turn="2")
                self.assertEqual((0, 1), (rc2, m2.call_count))
                _, s2 = rmc.load_suite("s-f5")
                self.assertEqual(2, len(s2["case_states"]["c1"]["stall_state"]["stalled_windows"]))

                # 同窗通过 _handle_bounded_stall 先发则同窗 observer neutral 亦受 duplicate 拦截（另测边界）：
                # 这里先走第 3 个无业务进展新窗口 → 在 command_reply(..., reply_kind="neutral") 直接停报 stalled_no_question 且零发第 3 次
                sim_poll(3, "即将继续执行。")
                buf3 = io.StringIO()
                with mock.patch.object(rmc, "invoke_case", side_effect=AssertionError("第 3 次不得入队 neutral")), \
                        contextlib.redirect_stdout(buf3):
                    rc3 = rmc.command_reply("s-f5", "c1", "请继续", reply_mode="adaptive", reply_kind="neutral", run_id="r1", turn="3")
                self.assertEqual(1, rc3)
                payload3 = json.loads(buf3.getvalue())
                self.assertTrue(payload3.get("stalled_no_question"), payload3)
                self.assertEqual("stalled_no_question", payload3.get("action"), payload3)
                _, s3 = rmc.load_suite("s-f5")
                r3 = s3["case_states"]["c1"]
                self.assertTrue(r3["stalled_no_question"])
                self.assertEqual("stalled_no_question", rmc.derive_case_action(r3))
                self.assertEqual([], rmc.adaptive_requests(s3))
                self.assertEqual(3, len(r3["stall_state"]["stalled_windows"]))

                # 复 poll 同第 3 窗仍保持 stalled_no_question，不覆盖回 adaptive_reply_required
                sim_poll(3, "即将继续执行。")
                _, s3_repoll = rmc.load_suite("s-f5")
                self.assertTrue(s3_repoll["case_states"]["c1"]["stalled_no_question"])
                self.assertEqual("stalled_no_question", rmc.derive_case_action(s3_repoll["case_states"]["c1"]))

                # 同义真问（非 neutral 答复 answered）受理后清零停轮态并正常记账
                _, s4_pre = rmc.load_suite("s-f5")
                s4_pre["case_states"]["c1"]["last_awaiting"] = {"turn": 4, "kind": "story_gate", "prompt": "本单限额取 200 还是 300？", "prompt_complete": True}
                rmc.save_suite(suite_dir / "suite.json", s4_pre)
                with mock.patch.object(rmc, "invoke_case", return_value=(0, {"ok": True}, "", "")) as m4, \
                        contextlib.redirect_stdout(io.StringIO()):
                    rc4 = rmc.command_reply("s-f5", "c1", "限额取 300", reply_mode="adaptive", reply_kind="answered", run_id="r1", turn="4")
                self.assertEqual((0, 1), (rc4, m4.call_count))
                _, s4 = rmc.load_suite("s-f5")
                r4 = s4["case_states"]["c1"]
                self.assertFalse(r4["stalled_no_question"])
                self.assertEqual([], r4["stall_state"]["stalled_windows"])
                self.assertEqual("answered", r4["host_reply_kinds"][-1])

                # 同窗去重：_handle_bounded_stall 对 turn=5 已发中性后，同窗再调 command_reply(reply_kind="neutral") 必被拒绝且零重发
                _, s5_pre = rmc.load_suite("s-f5")
                r5_pre = s5_pre["case_states"]["c1"]
                r5_pre["last_awaiting"] = {"turn": 5, "kind": "story_gate", "prompt": "", "no_question": True, "prompt_complete": True}
                with mock.patch.object(rmc, "invoke_case", return_value=(0, {"ok": True}, "", "")) as m5a:
                    self.assertTrue(rmc._handle_bounded_stall(r5_pre, s5_pre, r5_pre["story_cli_status"]))
                self.assertEqual(1, m5a.call_count)
                rmc.save_suite(suite_dir / "suite.json", s5_pre)
                with mock.patch.object(rmc, "invoke_case", side_effect=AssertionError("同窗重复 neutral 不得发送")), \
                        contextlib.redirect_stdout(io.StringIO()):
                    rc5_dup = rmc.command_reply("s-f5", "c1", "请继续", reply_mode="adaptive", reply_kind="neutral", run_id="r1", turn="5")
                self.assertEqual(1, rc5_dup)


class S07CheckpointAuthorizationAndSessionResumeTests(unittest.TestCase):
    """S07 表第 4 行：auto-topup 无授权正常收工、未授权零写入拒绝及原 session/workspace 接续。"""

    def test_unauthorized_resume_rejected_before_any_writes(self) -> None:
        with tempfile.TemporaryDirectory(prefix="s07-unauth-") as td:
            bundle = Path(td)
            suite_dir = bundle / "s-unauth"
            suite_dir.mkdir(parents=True)
            suite = {
                "suite_id": "s-unauth",
                "status": "running",
                "authorize_update": False,
                "case_states": {
                    "auto-topup": {
                        "case": "auto-topup", "feature": "AR90006", "after_initial": "update",
                        "authorize_update": False,
                        "promotions": {"initial": {"status": "promoted"}},
                    },
                },
            }
            buf = io.StringIO()
            with mock.patch.object(rmc, "SUITES_ROOT", bundle), \
                    mock.patch.object(rmc, "invoke_case", side_effect=AssertionError("未授权绝不得调用 worker")) as m_inv, \
                    contextlib.redirect_stdout(buf):
                rc1 = rmc.command_resume_update("s-unauth", "auto-topup", "/story update AR90006", authorize_update=False)
            self.assertEqual(1, rc1)
            self.assertEqual(0, m_inv.call_count)
            self.assertIn("authorize-update", buf.getvalue())

            buf2 = io.StringIO()
            with mock.patch.object(rc, "deliver_update_inputs", side_effect=AssertionError("未授权绝不得投放任何 update 输入")) as m_del, \
                    contextlib.redirect_stdout(buf2):
                rc2 = rc.cmd_resume_update("auto-topup", "/story update AR90006", authorize_update=False)
            self.assertEqual(1, rc2)
            self.assertEqual(0, m_del.call_count)

    def test_session_resume_validation_and_cliclient_resume_wiring(self) -> None:
        with tempfile.TemporaryDirectory(prefix="s07-ses-") as td:
            root = Path(td)
            ws = root / "ws"
            feat = ws / "doc" / "features" / "AR90006"
            (feat / "AR" / "story-src").mkdir(parents=True)
            (feat / "AR" / "story.md").write_text("# Story\n", encoding="utf-8")
            run_dir = root / "runs" / "r-init"
            (run_dir / "checkpoints" / "initial").mkdir(parents=True)
            (run_dir / "checkpoints" / "initial.review").mkdir(parents=True)
            (run_dir / "checkpoints" / "initial.review" / "events.jsonl").write_text("", encoding="utf-8")

            bad_cases = [
                ("missing_session", {"status": "finished", "after_initial": "update", "workspace": str(ws), "cli_session_id": ""}),
                ("wrong_workspace", {"status": "finished", "after_initial": "update", "workspace": str(root / "other-ws"), "cli_session_id": "ses-123"}),
            ]
            for label, bad_state in bad_cases:
                buf = io.StringIO()
                with mock.patch.object(rc, "REPO_ROOT", ws), \
                        mock.patch.object(rc, "OUT_ROOT", root / "runs"), \
                        mock.patch.object(rc, "_load_case", return_value=({"feature": "AR90006", "update_request": "/story update"}, run_dir, "AR90006")), \
                        mock.patch.object(rc, "reconcile_worker_state", return_value=bad_state), \
                        mock.patch.object(rc, "verify_checkpoint_bundle", return_value={"ok": True, "formal_scoring_allowed": True, "tree_digest": "d1"}), \
                        mock.patch.object(rc, "_initial_checkpoint_isolation_error", return_value=None), \
                        mock.patch.object(rc, "deliver_update_inputs", side_effect=AssertionError(f"{label}: 校验失败前不得写入")), \
                        contextlib.redirect_stdout(buf):
                    code = rc.cmd_resume_update("auto-topup", "/story update AR90006", authorize_update=True)
                self.assertEqual(1, code, label)
                self.assertNotIn("independent_from_initial", buf.getvalue())

            # 正向：已固定原 session_id + 同身份工作区 → 签发 session_resume，并在 foreground 首轮直走 CliClient.resume
            good_state = {"run_id": "r-init", "status": "finished", "after_initial": "update",
                          "workspace": str(ws), "cli_session_id": "ses-orig-99", "cli_config_id": rc.CLI_CONFIGURATIONS[0]["id"]}
            buf_ok = io.StringIO()
            with mock.patch.object(rc, "REPO_ROOT", ws), \
                    mock.patch.object(rc, "OUT_ROOT", root / "out"), \
                    mock.patch.object(rc, "_load_case", return_value=({"feature": "AR90006", "update_request": "/story update"}, run_dir, "AR90006")), \
                    mock.patch.object(rc, "reconcile_worker_state", return_value=good_state), \
                    mock.patch.object(rc, "verify_checkpoint_bundle", return_value={"ok": True, "formal_scoring_allowed": True, "tree_digest": "d1"}), \
                    mock.patch.object(rc, "_initial_checkpoint_isolation_error", return_value=None), \
                    mock.patch.object(rc, "deliver_update_inputs", return_value=[{"file": "u1.md"}]), \
                    mock.patch.object(rc.subprocess, "Popen", return_value=mock.MagicMock(pid=4242, poll=lambda: None)), \
                    contextlib.redirect_stdout(buf_ok):
                code_ok = rc.cmd_resume_update("auto-topup", "/story update AR90006", authorize_update=True)
            self.assertEqual(0, code_ok, buf_ok.getvalue())
            res_json = json.loads(buf_ok.getvalue())
            self.assertEqual("session_resume", res_json["mode"])
            self.assertEqual("ses-orig-99", res_json["session_id"])
            self.assertEqual(str(ws), res_json["workspace"])
            new_dir = Path(res_json["run_dir"])
            resume_doc = json.loads((new_dir / rc.RESUME_FILE).read_text(encoding="utf-8"))
            self.assertEqual("session_resume", resume_doc["mode"])
            self.assertEqual("ses-orig-99", resume_doc["session_id"])

            # 验证 foreground 首轮严格调用 CliClient.resume 且携带原 session_id 与 ws cwd
            captured_reqs: list = []

            class _FakeClient:
                def __init__(self, **_kw):
                    pass

                def resume(self, req, *, on_event=None, parent_run_id=None):
                    captured_reqs.append(req)
                    return rc.CliClient if False else type("Res", (), {
                        "run_id": "cli-res-1", "status": "succeeded", "exit_code": 0,
                        "failure_kind": "none", "session_id": req.session_id,
                        "duration_ms": 10, "final_text": "ok", "timed_out": False,
                        "forced": False, "run_dir": new_dir,
                    })()

                def stop(self, *_a, **_kw):
                    pass

            with mock.patch.object(rc, "REPO_ROOT", ws), \
                    mock.patch.object(rc, "TARGET", ws), \
                    mock.patch.object(rc, "OUT_ROOT", root / "out"), \
                    mock.patch.object(rc, "_load_case", return_value=({"id": "auto-topup", "feature": "AR90006", "after_initial": "update", "end_at": {"kind": "story", "delivery": "submitted"}, "interactive": True}, new_dir, "AR90006")), \
                    mock.patch.object(rc, "CliClient", _FakeClient), \
                    mock.patch.object(rc, "update_round", side_effect=[{"open": None, "last_closed": "u-0"}, {"open": None, "last_closed": "u-1"}]), \
                    mock.patch.object(rc, "closure_facts", return_value={"target_closed": True, "target_complete": True, "target_missing": [], "responsible_phases": [], "units": [], "reading": {"state": "not_applicable"}}), \
                    mock.patch.object(rc, "reading_turn", return_value=None), \
                    mock.patch.object(rc, "run_gates", return_value={"story_build_check": "pass"}), \
                    mock.patch.object(rc, "wait_at_update_checkpoint", return_value={"reason": "done"}), \
                    mock.patch.object(rc, "snapshot_phase_slot", return_value=None), \
                    mock.patch.object(rc, "restore_phase_slot", return_value="restored"):
                rc.foreground("auto-topup", prepared=True, run_id=res_json["run_id"],
                              cli_config_id=rc.CLI_CONFIGURATIONS[0]["id"],
                              resume_update_from_initial=True, authorize_update=True)
            self.assertEqual(1, len(captured_reqs))
            self.assertEqual("ses-orig-99", captured_reqs[0].session_id)
            self.assertEqual(ws, captured_reqs[0].cwd)


class S07SharedReceiptHarnessChainTests(unittest.TestCase):
    """S07 表第 5 行：共享回执装置链正反例及 measure_run 历史只读解析。"""

    def test_story_local_submitted_reading_update_and_negatives(self) -> None:
        with tempfile.TemporaryDirectory(prefix="s07-chain-") as td:
            root = Path(td) / "proj"
            sys_dir = Path(td) / "reqsys"
            link_framework(root)
            shutil.copytree(DEV_EXT_ROOT, root / "doc" / "extensions")
            fid = "AR77001"
            cli = root / "doc" / "extensions" / "devops" / "base" / "skills" / "story" / "scripts" / "core" / "story-cli.mjs"

            def scli(*args: str, check: bool = True) -> dict:
                full = ["node", str(cli), *args, "--json", "--project-root", str(root)]
                p = subprocess.run(full, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
                lines = [ln for ln in (p.stdout or "").splitlines() if ln.strip().startswith("{")]
                if check:
                    self.assertEqual(0, p.returncode, f"args={args} out={p.stdout} err={p.stderr}")
                self.assertTrue(lines, f"rc={p.returncode} out={p.stdout} err={p.stderr}")
                return json.loads(lines[-1])

            # 1) 初始化 + reading_facts (无图 not_applicable vs 无 story unknown)
            scli("next", "--feature", fid)
            feat = root / "doc" / "features" / fid
            with mock.patch.object(rc, "REPO_ROOT", root), mock.patch.object(rc, "FEATURES_DIR", "doc/features"):
                self.assertEqual("unknown", rc.reading_facts(feat, story_required=True)["state"])

            # 建立完整材料、蓝图与无图 Story 正文并登记
            (feat / "inbox").mkdir(parents=True, exist_ok=True)
            (feat / "inbox" / "prd.md").write_text("# PRD\n\n单日充值限额规则。\n", encoding="utf-8")
            (feat / "inbox" / "sr.md").write_text("# SR\n\n前置限额核验设计。\n", encoding="utf-8")
            (feat / "inbox" / ".classify.json").write_text('{"prd.md":"RR","sr.md":"SR"}', encoding="utf-8")
            scli("import", "--feature", fid)
            q = scli("next", "--feature", fid)
            ans = feat / "AR" / "story-src" / "ans.json"
            ans.write_text(json.dumps({"id": q["question"], "basis": q["basis"], "choice": "confirm_scope", "reply": "ok"}), encoding="utf-8")
            scli("decide", "--feature", fid, "--input", str(ans))
            mat = json.loads((feat / "AR" / "story-src" / "materials.json").read_text(encoding="utf-8"))
            rr_read = next(it["reading"]["path"] for it in mat["items"] if it["class"] == "RR")
            sf = feat / "scope.json"
            sf.write_text(json.dumps([{"item_id": "req-1", "kind": "requirement", "source": rr_read,
                                       "authority": {"owner": "产品负责人", "formality": "formal_requirement"}}], ensure_ascii=False), encoding="utf-8")
            scli("import", "--feature", fid, "--scope", str(sf), "--component", "WalletMain")
            design_fixture.install_blueprint(root, fid, ACCESS, judgements=[], exact=False, consume=True, projection=False)
            bp_p = feat / "blueprint" / "component-blueprint.yaml"
            bp = yaml.safe_load(bp_p.read_text(encoding="utf-8"))
            bp["discovery"]["inputs"]["knowledge_context"] = design_fixture.knowledge_context(root, ACCESS)
            cand = feat / "blueprint" / "cand.yaml"
            cand.write_text(yaml.safe_dump(bp, allow_unicode=True, sort_keys=False), encoding="utf-8")
            p_bp = scli("review", "--feature", fid, "--prepare", "--candidate", str(cand), "--provider", "r")
            rep = root / p_bp["reply"]
            rep.parent.mkdir(parents=True, exist_ok=True)
            rep.write_text(json.dumps({"items": [{**it, "disposition": "answered_with_evidence"} for it in bp["review_summary"]["questioning"]["items"]]}, ensure_ascii=False, default=str), encoding="utf-8")
            scli("review", "--feature", fid, "--receive", "--task", p_bp["task"],
                 "--completion", json.dumps({"invocation": "b1", "state": "completed"}),
                 "--receipt", json.dumps({"status": "ok", "report_path": "reply.md", "sha256": _sha(rep.read_bytes()), "blocker_count": 0}),
                 "--provider", "r")
            scli("review", "--feature", fid, "--admit", "--candidate", p_bp["candidate"])

            scli("project", "--feature", fid)
            story_p = feat / "AR" / "story.md"
            st_txt = story_p.read_text(encoding="utf-8")
            app_pos = st_txt.index("<!-- story-build:chapter 10-appendix -->")
            body_map = {
                "背景": "单日充值限额保护账户安全，超限即拦截。",
                "术语": "单日限额指自然日累计充值上限。",
                "范围": "本需求覆盖单日充值限额校验，不涉及年度限额。",
                "业务方案": "### 方案规则\n\n超限拦截并提示原因。",
                "业务流程": "### 充值流转\n\n先检查日限额再发起扣款：\n\n```mermaid\nflowchart TD\n  A[发起充值] --> B{未超日限额}\n  B -->|是| C[扣款成功]\n  B -->|否| D[提示超限]\n```\n\n超出即拦。",
                "功能说明": "### 限额校验\n\n超出日限额时拒绝提交。",
                "异常与恢复": "查询无回应时保留原请求号等待查询确认，不重复扣款。",
                "验收": "### 验收条目\n\n| 编号 | 场景与前置 | 触发动作 | 通过条件 | 预期结果 | 观察对象 | 负责方 |\n|---|---|---|---|---|---|---|\n| AC-1 | 默认 | 提交 | 拦截 | 提示超限 | 充值页 | 客户端 |",
                "交付与上线": "### 交付物\n\n| 交付物 | 给谁 | 做什么用 |\n|---|---|---|\n| 限额说明 | 评审人 | 核对业务行为与验收 |",
            }
            chs = [f"<!-- story-build:chapter {c['id']} -->\n## {c['title']}\n\n{body_map[c['title']]}\n"
                   for c in CONTRACT["chapters"] if c["id"] != "10-appendix"]
            tail = st_txt[app_pos:].replace("<!-- 待写：附录 -->\n\n", "")
            tail = tail.replace("#### 10.1.1 端云接口\n", "#### 10.1.1 端云接口\n\n按蓝图沿用既有接口。\n")
            tail = tail.replace("#### 10.1.2 数据与存储\n", "#### 10.1.2 数据与存储\n\n沿用本地限额字段。\n")
            tail = tail.replace("### 10.2 规约\n", "### 10.2 规约\n\n无新增激活规约义务。\n")
            tail = tail.replace("### 10.3 埋点\n", "### 10.3 埋点\n\n不涉及新增埋点事件。\n")
            mat_rows = [
                f"| [{it.get('title') or it['id']}](<../{it['reading']['path']}>) | [原件](<../{it['source']['path']}>) | 采用日限额规则 |"
                for it in mat["items"] if (it.get("reading") or {}).get("path") and (it.get("source") or {}).get("path")
            ]
            mat_sec = "\n".join(["### 10.4 材料清单", "", "| 材料 | 来源 | 贡献 |", "|---|---|---|", *mat_rows, ""])
            tail = re.sub(r"### 10\.4 材料清单[\s\S]*?(?=\n### |\Z)", lambda _: mat_sec, tail)
            story_p.write_text(f"# {fid} 单日充值限额\n\n" + "\n".join(chs) + "\n" + tail, encoding="utf-8")
            scli("project", "--feature", fid)
            pr_s = scli("review", "--feature", fid, "--prepare", "--target", "story")
            srep = root / pr_s["report"]
            srep.parent.mkdir(parents=True, exist_ok=True)
            srep.write_text(f"content_key: {pr_s['contentKey']}\nconclusion: pass\nenhance_figures: none\n\n## 第一章首答\n\n清晰。\n", encoding="utf-8")
            scli("review", "--feature", fid, "--receive", "--task", pr_s["task"],
                 "--completion", json.dumps({"invocation": "s1", "state": "completed"}),
                 "--receipt", json.dumps({"status": "ok", "report_path": srep.name, "sha256": _sha(srep.read_bytes()), "blocker_count": 0}),
                 "--executor", "offline")

            # 缺 publish --register 时 story:local 必须拒绝
            local_unreg = end_target.observe(root, "doc/features", fid, {"kind": "story", "delivery": "local"},
                                             case=None,
                                             story_build="doc/extensions/devops/base/skills/story/scripts/core/story-cli.mjs")
            self.assertFalse(local_unreg["reached"])

            scli("publish", "--feature", fid, "--register")
            local_ok = end_target.observe(root, "doc/features", fid, {"kind": "story", "delivery": "local"},
                                          case=None,
                                          story_build="doc/extensions/devops/base/skills/story/scripts/core/story-cli.mjs")
            self.assertTrue(local_ok["reached"], local_ok)

            # reading_facts：有正式图且已审查放行 → complete；无图适用条件(applicable=False) → not_applicable；损坏 CLI 退出码 → unknown
            with mock.patch.object(rc, "REPO_ROOT", root), mock.patch.object(rc, "FEATURES_DIR", "doc/features"):
                self.assertEqual("complete", rc.reading_facts(feat, story_required=True)["state"])
            with mock.patch.object(rc, "REPO_ROOT", root), mock.patch.object(rc, "FEATURES_DIR", "doc/features"), \
                    mock.patch.object(rc.subprocess, "run", return_value=subprocess.CompletedProcess(
                        ["node"], 0, stdout=json.dumps({"applicable": False, "complete": True, "items": [], "problems": [], "next": None}), stderr=""
                    )):
                self.assertEqual("not_applicable", rc.reading_facts(feat, story_required=True)["state"])
            with mock.patch.object(rc, "REPO_ROOT", root), mock.patch.object(rc, "FEATURES_DIR", "doc/features"), \
                    mock.patch.object(rc.subprocess, "run", return_value=subprocess.CompletedProcess(["node"], 1, stdout="", stderr="err")):
                self.assertEqual("unknown", rc.reading_facts(feat, story_required=True)["state"])

            # story:submitted 正反例（远端字节符、必交附件漏件、字节不符）
            st_doc = json.loads((feat / "AR" / "story-src" / "state.json").read_text(encoding="utf-8"))
            story_sha = st_doc["story"]["story_sha256"]
            rev_sha = _sha((feat / "blueprint" / "component-blueprint.review.md").read_bytes())
            (feat / ".backups" / "published").mkdir(parents=True, exist_ok=True)
            (feat / ".backups" / "published" / "story.md").write_bytes((feat / "AR" / "story.md").read_bytes())
            (feat / ".backups" / "published" / "design-review.md").write_bytes((feat / "blueprint" / "component-blueprint.review.md").read_bytes())
            (feat / "AR" / "story-src" / "publish.json").write_text(json.dumps({
                "schema": 1, "feature": fid,
                "archive": {
                    "id": "arch-1", "completed_at": "2026-12-10T01:00:00Z",
                    "registered_story_sha256": story_sha,
                    "items": {
                        "AR-design.md": {"local_sha256": story_sha, "published": {"sha256": story_sha}, "readback": {"sha256": story_sha}},
                        "design-review.md": {"local_sha256": rev_sha, "published": {"sha256": rev_sha}, "readback": {"sha256": rev_sha}},
                    },
                },
            }), encoding="utf-8")
            (feat / "AR" / "story-src" / "fetched.json").write_text(json.dumps({
                "mode": "fetch", "reqNo": fid, "fetchedAt": "2026-12-10T01:00:00Z",
                "delivery_requirements": {"design_reference": True},
            }), encoding="utf-8")
            (sys_dir / fid / "attachments").mkdir(parents=True, exist_ok=True)
            (sys_dir / fid / "detail.json").write_text(json.dumps({"reqNo": fid, "type": "AR", "design_reference_required": True}), encoding="utf-8")
            (sys_dir / fid / "design.md").write_bytes((feat / "AR" / "story.md").read_bytes())
            (sys_dir / fid / "attachments" / "design-review.md").write_bytes((feat / "blueprint" / "component-blueprint.review.md").read_bytes())

            sub_ok = end_target.observe(root, "doc/features", fid, {"kind": "story", "delivery": "submitted"},
                                        case=None,
                                        story_build="doc/extensions/devops/base/skills/story/scripts/core/story-cli.mjs",
                                        system_dir=sys_dir)
            self.assertTrue(sub_ok["reached"], sub_ok)

            # 必交附件缺件 & 远端字节篡改 → 均拒绝
            (sys_dir / fid / "attachments" / "design-review.md").unlink()
            sub_miss = end_target.observe(root, "doc/features", fid, {"kind": "story", "delivery": "submitted"},
                                          case=None,
                                          story_build="doc/extensions/devops/base/skills/story/scripts/core/story-cli.mjs",
                                          system_dir=sys_dir)
            self.assertFalse(sub_miss["reached"])
            (sys_dir / fid / "attachments" / "design-review.md").write_text("# bad bytes\n", encoding="utf-8")
            sub_bad = end_target.observe(root, "doc/features", fid, {"kind": "story", "delivery": "submitted"},
                                         case=None,
                                         story_build="doc/extensions/devops/base/skills/story/scripts/core/story-cli.mjs",
                                         system_dir=sys_dir)
            self.assertFalse(sub_bad["reached"])

            # measure_run 对历史 logs（含旧 story-build / 新 story-cli 命令）保持只读解析
            ev_log = Path(td) / "hist-events.jsonl"
            ev_log.write_text("\n".join([
                json.dumps({
                    "seq": 1, "timestamp": "2026-12-09T01:00:00Z", "run_id": "r-hist",
                    "type": "tool", "tool_status": "completed", "tool_call_id": "tc-1", "tool_name": "bash",
                    "tool_input": {"command": f"node doc/extensions/devops/base/skills/story/scripts/core/story-build.mjs check --feature {fid}"},
                }),
                json.dumps({
                    "seq": 2, "timestamp": "2026-12-09T01:00:05Z", "run_id": "r-hist",
                    "type": "tool", "tool_status": "completed", "tool_call_id": "tc-2", "tool_name": "bash",
                    "tool_input": {"command": f"node doc/extensions/devops/base/skills/story/scripts/core/story-cli.mjs check --feature {fid}"},
                }),
            ]) + "\n", encoding="utf-8")
            m = measure_run.measure(ev_log)
            self.assertEqual(2, m["events"])
            self.assertEqual(2, m["tool_calls"])


if __name__ == "__main__":
    unittest.main()
