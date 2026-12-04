"""驱动器死锁三条回归。

这三条都属于「坏了看不出来」的机制：它们不会报错，只会让 Case 空转到预算耗尽，
而空转在日志里长得跟「模型在长思考」一模一样。2026-08-24 一次实跑里，
一个已经闭环的 spec 因为 verifier 报告换了个文件名而被判未闭环，
驱动器反复下发同一条推进指令 27 轮（该阶段上限本是 6），最终耗尽整轮时间。

跑法：python -m unittest discover -s test/tests
"""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = REPO_ROOT / "test" / "scripts"
sys.path.insert(0, str(REPO_ROOT))
sys.path.insert(0, str(SCRIPTS))

import run_case  # noqa: E402
import run_multi_case  # noqa: E402


class SpecRequirementProvider(unittest.TestCase):
    """L2 完整流程的需求真源必须解析得到——否则 spec 阶段永远闭不了环。

    因果链是实测过的：derive.requirement 解析不到需求 → capability blocked →
    functional 轴 UNVERIFIED → summary INCOMPLETE → check-receipt 拒绝闭环，
    且重跑多少次都一样。

    机制在 framework 3.0.0 换了一次（F6 合并）：旧版靠本地热修往候选里补
    `AR/design.md`、`RR/prd.md`、`SR/design.md` 三条路径；新版不再猜路径，改由
    `fidelity-intent-init` 显式签发需求 SSOT，spec 分支按
    `requirement_provenance == 'explicit_cli'` + 身份匹配读它。热修随合并丢弃
    （红线 9 的旧账），本测试改锚到新机制。

    **对被测流程的影响**：走 L2 的 Case 现在必须自己完成 fidelity-intent-init
    这一步。这是新基线的一部分，不是装置缺陷——absent 分支的报错文案已给出可
    照做的命令，模型能不能据此走通正是要观测的。
    """

    def _requirement_branch(self) -> str:
        src = (REPO_ROOT / "demo" / "framework" / "harness" / "scripts" / "utils"
               / "capability-resolution.ts").read_text(encoding="utf-8")
        head = src[src.index("case 'derive.requirement'"):]
        return head[:head.index("case 'derive.test-targets'")]

    def test_spec_reads_the_fidelity_intent_ssot(self):
        branch = self._requirement_branch()
        for token in ("loadFidelityIntentSsotState", "explicit_cli", "execution_identity"):
            self.assertIn(token, branch,
                          f"spec 的需求来源不再经 {token} —— 机制又换了，先查清再改判据")

    def test_absent_branch_tells_the_model_what_to_run(self):
        """需求解析不到时，报错必须给出可照做的命令。

        这是新机制唯一的补偿：旧版靠猜路径兜住了 L2，新版要求显式签发，那么
        「没签发」的那一刻必须说清楚怎么签发，否则模型只能撞墙。
        """
        branch = self._requirement_branch()
        self.assertIn("fidelity-intent-init", branch,
                      "absent 分支没告诉模型跑什么命令，L2 需求缺失就成了死胡同")
        self.assertIn("--requirement", branch)


class ObservingDoesNotChangeTheObserved(unittest.TestCase):
    """收工后不再对已闭环的阶段跑 harness。

    harness 每跑一次都重新派生 verifier subject，跑完 summary 记的就是一个没有报告的
    subject——被观察的产物因为观察动作本身，从「已闭环」变成「证据缺失」。
    阶段自己定稿的那份 summary 已经回答了「过没过」，读它就够。
    """

    #: 原生事实的几种形状（end_target.observe 给的 `native`），这里只核驱动器怎么按它选门禁
    NATIVE = {
        "closed": {"kind": "executed", "completion": {"summary": True, "closure": True, "verdict": "PASS"}},
        "open": {"kind": "executed", "completion": {"summary": True, "closure": False, "verdict": "PASS"}},
        "unexecuted": {"kind": "executed", "completion": {"summary": False, "closure": False, "verdict": None}},
        "reused": {"kind": "satisfied", "obligations": ["design-context:candidate"], "unsatisfied": [], "issues": []},
    }

    def _run_gates(self, *, state: str) -> tuple[dict, list]:
        called = []

        def fake_harness(feature, phase, out_dir, tag=None):
            called.append(phase)
            return "pass", {"status": "ran"}

        facts = {"responsible_phases": ["plan"], "units": [{
            "change_unit_id": "cu1", "feature_id": "cu-x", "feature_path": "doc/features/bp/cu1", "design": "constructable",
            "phases": {"plan": {"state": "open" if state in ("open", "unexecuted") else state, "missing": [],
                                "native": self.NATIVE[state]}}}]}

        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            with unittest.mock.patch.object(run_case, "run_phase_harness", fake_harness):
                gates = run_case.run_gates("AR90001", out, facts, start_phase="plan")
        return gates, called

    def test_a_closed_phase_is_read_not_rerun(self) -> None:
        called = []

        def fake_harness(feature, phase, out_dir, tag=None):
            called.append(phase)
            return "pass", {"status": "ran"}

        facts = {
            "responsible_phases": ["plan"],
            "units": [
                {
                    "change_unit_id": "cu-closed", "feature_id": "cu-c",
                    "feature_path": "doc/features/bp/cu-closed", "design": "constructable",
                    "phases": {"plan": {"state": "closed", "missing": [], "native": self.NATIVE["closed"]}},
                },
                {
                    "change_unit_id": "cu-reused", "feature_id": "cu-r",
                    "feature_path": "doc/features/bp/cu-reused", "design": "constructable",
                    "phases": {"plan": {"state": "reused", "missing": [], "native": self.NATIVE["reused"]}},
                },
                {
                    "change_unit_id": "cu-unexecuted", "feature_id": "cu-u",
                    "feature_path": "doc/features/bp/cu-unexecuted", "design": "constructable",
                    "phases": {"plan": {"state": "open", "missing": [], "native": self.NATIVE["unexecuted"]}},
                },
            ],
        }
        with tempfile.TemporaryDirectory() as d:
            with unittest.mock.patch.object(run_case, "run_phase_harness", fake_harness):
                gates = run_case.run_gates("AR90001", Path(d), facts, start_phase="plan")
        self.assertEqual([], called, "已闭环、复用或无完成证据的阶段不应跑 harness")
        self.assertEqual("pass", gates["harness_plan@cu-closed"])
        self.assertEqual("skipped", gates["harness_plan@cu-reused"])
        self.assertEqual("skipped", gates["harness_plan@cu-unexecuted"])

    def test_an_unclosed_phase_still_runs(self) -> None:
        """没闭环的照跑；同时验证废弃时限/轮次键经宿主入口拒收且运行时无硬上限。"""
        _, called = self._run_gates(state="open")
        self.assertEqual(["plan"], called)
        self.assertEqual(0, run_case.NO_TIME_LIMIT)
        for key in ("soft_timeout", "hard_timeout", "phase_hard_timeout", "max_turns"):
            with self.subTest(stale_key=key):
                probe = (
                    "import sys, yaml; "
                    "orig = yaml.safe_load; "
                    f"yaml.safe_load = lambda s: (lambda d: (d['cli'].__setitem__({json.dumps(key)}, 5), d)[1])(orig(s)); "
                    f"sys.path.insert(0, {json.dumps(str(SCRIPTS))}); "
                    "import run_case"
                )
                proc = subprocess.run(
                    [sys.executable, "-c", probe],
                    cwd=str(REPO_ROOT),
                    capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30,
                )
                self.assertNotEqual(0, proc.returncode, f"{key} 未被 run_case 拒收")
                self.assertIn(f"cli.{key} 已停用", proc.stderr + proc.stdout)


if __name__ == "__main__":
    unittest.main()
