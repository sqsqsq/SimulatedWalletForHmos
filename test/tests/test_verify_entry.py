"""离线验证的固定入口（test/scripts/verify.py）：每个场景的命令、通道、并发上限与先后由脚本定，调用方只选场景。

核命令拼接、通道划分、共享前态准备与清理、自动影响面选例与升级、每轮 summary.json 落盘与跨轮 report 对比；
不真跑全量或失效形态。
"""
import argparse
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "test" / "scripts"))
import verify  # noqa: E402


def steps_of(scenario: str, **extra) -> list[tuple[str, list[str]]]:
    args = argparse.Namespace(
        scenario=scenario,
        targets=extra.get("targets", []),
        keyword=extra.get("keyword"),
        changed=extra.get("changed", False),
        base=extra.get("base"),
        workers=extra.get("workers"),
        _affected_plan=extra.get("_affected_plan"),
    )
    with mock.patch.object(verify.SHARED, "assembly", return_value="TEMPLATE"):
        return [step for lane in verify.scenario(args) for group in lane for step in group(REPO)]


class EveryPytestRunIsParallel(unittest.TestCase):
    def test_full_and_affected_carry_the_parallel_arguments(self) -> None:
        """全量单跑与交回里的全量是同一个固定 worker 数；改一处按机器自动。"""
        full, handback = " ".join(steps_of("full")[0][1]), " ".join(dict(steps_of("handback"))["full"])
        self.assertIn(f"-n {verify.FULL_WORKERS} --dist loadscope", full)
        self.assertEqual(full, handback, "单跑的全量与交回里的全量命令不同")
        self.assertIn("-n auto --dist loadscope", " ".join(steps_of("affected", targets=["test_verify_entry.py"], keyword="parallel")[0][1]))
        self.assertIn("--durations", steps_of("full")[0][1])
        affected = steps_of("affected", targets=["test_verify_entry.py"], keyword="parallel")[0][1]
        self.assertIn(str(REPO / "test" / "tests" / "test_verify_entry.py"), affected, "只写文件名时没落到 test/tests")
        self.assertEqual(["-k", "parallel"], affected[-2:])

    def test_the_handback_lanes_have_fixed_concurrency(self) -> None:
        """交回时各通道的并发上限固定：全量 8 个 worker、失效形态 1 个进程、CLI 测试不并行、compileall 单进程。"""
        got = dict(steps_of("handback"))
        self.assertIn("-n 8 --dist loadscope", " ".join(got["full"]))
        self.assertEqual(["--jobs", "1"], got["failure-modes"][-2:])
        self.assertIn("-p no:xdist", " ".join(got["cli-tests"]))
        self.assertIn("-j 1", " ".join(got["compileall"]))

    def test_an_unknown_test_file_stops_before_running(self) -> None:
        with self.assertRaises(SystemExit):
            verify.affected_steps(["no_such_test.py"], None)

    def test_full_supports_single_variable_worker_override(self) -> None:
        cmd = " ".join(steps_of("full", workers=12)[0][1])
        self.assertIn("-n 12 --dist loadscope", cmd)


class TheHandbackRunsInLanes(unittest.TestCase):
    def scratch_repo(self):
        """整轮入口的日志目录落在临时目录，不在真实 output/verify 下留下假的交回证据。"""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        return mock.patch.object(verify, "REPO", Path(tmp.name))

    def test_full_failure_modes_and_the_rest_are_three_lanes(self) -> None:
        args = argparse.Namespace(scenario="handback", targets=[], keyword=None)
        with mock.patch.object(verify.SHARED, "assembly", return_value="TEMPLATE"):
            lanes = [[name for group in lane for name, _ in group(REPO)] for lane in verify.scenario(args)]
        self.assertEqual([["full"], ["failure-modes"], ["cli-tests", "compileall", "validate-clis", "node-check"]], lanes)
        failure_modes = dict(steps_of("handback"))["failure-modes"]
        self.assertEqual(["--project-root", "TEMPLATE"], failure_modes[-4:-2], "失效形态没对共享的模板跑")

    def test_laying_out_the_lanes_builds_nothing(self) -> None:
        """排通道时不装任何东西：共享前态由父进程在计时之内准备，全量那条通道不碰模板。"""
        args = argparse.Namespace(scenario="handback", targets=[], keyword=None)
        with mock.patch.object(verify.SHARED, "assembly", side_effect=AssertionError("排通道时建了模板")):
            lanes = verify.scenario(args)
            lanes[0][0](REPO)
            lanes[2][0](REPO)

    def test_the_parent_prepares_once_hands_the_paths_down_and_clears_them(self) -> None:
        """交回：父进程装一次模板与安装包，路径经环境变量交给每一步，全部跑完后由父进程清掉，并落 summary.json。"""
        seen = []

        def fake_run(name, cmd, log_dir):
            seen.append(dict(verify.SHARED.env))
            return name, True, f"[{name}]"

        def prepare(scenario, log_dir):
            verify.SHARED.env.update(STORY_TEST_ASSEMBLY_ROOT="TEMPLATE", STORY_TEST_INSTALLED_PACKAGE="PKG")
            verify.SHARED.template = "TEMPLATE"

        cleared = []
        with self.scratch_repo() as repo_patch, \
                mock.patch.object(verify, "run", side_effect=fake_run), \
                mock.patch.object(verify, "prepare_shared", side_effect=prepare), \
                mock.patch.object(verify.SHARED, "clear", side_effect=lambda: cleared.append(True)), \
                mock.patch.object(verify.SHARED, "env", {}), mock.patch.object(verify.SHARED, "template", None), \
                mock.patch("sys.stdout"):
            self.assertEqual(0, verify.main(["handback"]))
            run_dirs = list((repo_patch / "output" / "verify").iterdir())
            self.assertEqual(1, len(run_dirs))
            summary_data = json.loads((run_dirs[0] / "summary.json").read_text(encoding="utf-8"))
        self.assertTrue(seen and all(e.get("STORY_TEST_ASSEMBLY_ROOT") == "TEMPLATE" and e.get("STORY_TEST_INSTALLED_PACKAGE") == "PKG"
                                     for e in seen), seen)
        self.assertEqual([True], cleared, "共享前态没由父进程清掉")
        self.assertEqual("handback", summary_data["scenario"])
        self.assertTrue(summary_data["ok"])
        self.assertEqual(0, summary_data["exit_code"])

    def test_full_and_handback_prepare_the_same_shared_state(self) -> None:
        """单跑全量与交回都由父进程装一次模板与安装包：两轮全量的 worker 拿到同一种前态；改一处什么都不装。"""
        for scenario, expected in (("full", ["assembly", "package"]), ("handback", ["assembly", "package"]), ("affected", [])):
            made = []
            with self.subTest(scenario=scenario), \
                    mock.patch.object(verify.SHARED, "assembly", side_effect=lambda d: made.append("assembly")), \
                    mock.patch.object(verify.SHARED, "installed_package", side_effect=lambda: made.append("package")):
                verify.prepare_shared(scenario, REPO)
                self.assertEqual(expected, made)

    def test_every_lane_reports_in_a_fixed_order(self) -> None:
        """通道同时跑、完成有先后，汇总仍按通道顺序，有一步失败退出码非 0。"""
        def fake_run(name, cmd, log_dir):
            return name, name != "compileall", f"[{name}]"
        with mock.patch.object(verify, "run", side_effect=fake_run), \
                mock.patch.object(verify, "prepare_shared"), \
                mock.patch.object(verify.SHARED, "assembly", return_value="TEMPLATE"), \
                mock.patch("sys.stdout"), self.scratch_repo():
            code = verify.main(["handback"])
        self.assertEqual(1, code)

    def test_a_failed_shared_preparation_is_reported_and_nothing_runs(self) -> None:
        """共享前态装不成：报出原错误与各通道没执行，summary.json 记录未执行步骤，退出码非 0，装了一半的也清掉。"""
        ran, printed, cleared = [], [], []

        def fake_run(name, cmd, log_dir):
            ran.append(name)
            return name, True, f"[通过] {name}"
        with self.scratch_repo() as repo_patch, \
                mock.patch.object(verify, "run", side_effect=fake_run), \
                mock.patch.object(verify, "prepare_shared", side_effect=SystemExit("装配前后 demo 的提交变了")), \
                mock.patch.object(verify.SHARED, "clear", side_effect=lambda: cleared.append(True)), \
                mock.patch("builtins.print", side_effect=lambda *a, **k: printed.append(" ".join(map(str, a)))):
            code = verify.main(["handback"])
            run_dirs = list((repo_patch / "output" / "verify").iterdir())
            summary_data = json.loads((run_dirs[0] / "summary.json").read_text(encoding="utf-8"))
        self.assertEqual(1, code)
        self.assertEqual([], ran)
        self.assertTrue(any("装配前后 demo 的提交变了" in line and "没有执行" in line for line in printed), printed)
        self.assertEqual([True], cleared)
        self.assertFalse(summary_data["ok"])
        self.assertFalse(summary_data["preparation"]["ok"])
        self.assertTrue(summary_data["steps"])
        self.assertTrue(all(s["status"] == "not_run" for s in summary_data["steps"]))

    def test_a_lane_whose_preparation_fails_is_reported_not_swallowed(self) -> None:
        """单跑失效形态时模板在它那条通道里装：装不成记为失败、写明原错误与没执行，summary 标 prep_failed，退出码非 0。"""
        printed = []
        with self.scratch_repo() as repo_patch, \
                mock.patch.object(verify, "run", side_effect=AssertionError("准备失败还跑了")), \
                mock.patch.object(verify.SHARED, "assembly", side_effect=SystemExit("装配前后 demo 的提交变了")), \
                mock.patch("builtins.print", side_effect=lambda *a, **k: printed.append(" ".join(map(str, a)))):
            code = verify.main(["failure-modes"])
            run_dirs = list((repo_patch / "output" / "verify").iterdir())
            summary_data = json.loads((run_dirs[0] / "summary.json").read_text(encoding="utf-8"))
        self.assertEqual(1, code)
        failed = [line for line in printed if "failure-modes" in line and "准备" in line]
        self.assertTrue(failed and "装配前后 demo 的提交变了" in failed[-1] and "没有执行" in failed[-1], printed)
        self.assertEqual("prep_failed", summary_data["steps"][0]["status"])


class AutoAffectedSelectionAndReport(unittest.TestCase):
    def test_targeted_knowledge_reader_selects_narrow_subset(self) -> None:
        """局部改一个知识读取器：只选知识相关测试集合，不升级全量。"""
        plan = verify.plan_affected_changes(["extensions/base/hooks/shared/knowledge.mjs"])
        self.assertIsNone(plan["escalated_to"])
        self.assertEqual([], plan["unknown_paths"])
        self.assertIn("test/tests/test_knowledge_protocol.py", plan["selected_files"])
        self.assertIn("test/tests/test_knowledge_task.py", plan["selected_files"])
        self.assertLess(len(plan["selected_files"]), 15)

    def test_public_assembly_change_escalates_to_full_with_assembly_and_failure_modes(self) -> None:
        """改公共装配或 Framework pin：升级到 full 并加 assembly 与 failure-modes。"""
        plan = verify.plan_affected_changes(["test/config/framework-under-test.json"])
        self.assertEqual("full", plan["escalated_to"])
        self.assertIn("assembly", plan["extra_lanes"])
        self.assertIn("failure-modes", plan["extra_lanes"])
        self.assertTrue(plan["escalation_reasons"])
        names = [n for n, _ in steps_of("affected", changed=True, _affected_plan=plan)]
        self.assertEqual(["full", "failure-modes", "assembly"], names)

    def test_unmapped_file_escalates_to_handback_and_names_unknown_path(self) -> None:
        """新增未映射文件：点名未知路径并升级至完整 handback。"""
        plan = verify.plan_affected_changes(["mystery/unmapped_module.py"])
        self.assertEqual(["mystery/unmapped_module.py"], plan["unknown_paths"])
        self.assertEqual("handback", plan["escalated_to"])
        self.assertTrue(any("mystery/unmapped_module.py" in r for r in plan["escalation_reasons"]))
        names = [n for n, _ in steps_of("affected", changed=True, _affected_plan=plan)]
        self.assertIn("full", names)
        self.assertIn("failure-modes", names)
        self.assertIn("cli-tests", names)

    def test_docs_only_change_is_exempt_with_explicit_reason(self) -> None:
        """纯维护文档改动：明确免选依据，不触发任何测试。"""
        plan = verify.plan_affected_changes(["doc/plan/2.0.7/sample.md", "test/TEST.md"])
        self.assertTrue(plan["docs_only"])
        self.assertEqual([], plan["selected_files"])
        self.assertEqual([], plan["unknown_paths"])
        self.assertEqual(2, len(plan["docs_exempt_paths"]))
        self.assertEqual([], steps_of("affected", changed=True, _affected_plan=plan))

    def test_rename_and_delete_keep_old_paths(self) -> None:
        """git diff --name-status -M 解析：改名保留新旧路径，删除保留旧路径。"""
        raw = "R100\textensions/base/hooks/shared/knowledge.mjs\textensions/base/hooks/shared/knowledge2.mjs\nD\ttest/scripts/verify.py\n"
        parsed = verify._parse_name_status(raw)
        self.assertEqual([
            "extensions/base/hooks/shared/knowledge.mjs",
            "extensions/base/hooks/shared/knowledge2.mjs",
            "test/scripts/verify.py",
        ], parsed)

    def test_cli_flag_mutual_exclusion(self) -> None:
        with self.assertRaises(SystemExit):
            verify.main(["affected", "--changed", "test_verify_entry.py"])
        with self.assertRaises(SystemExit):
            verify.main(["affected", "--base", "HEAD~1", "test_verify_entry.py"])
        with self.assertRaises(SystemExit):
            verify.main(["affected"])

    def test_every_test_file_in_repo_is_reachable_from_affected_map(self) -> None:
        """新增测试必须能由某条归属到达：全仓每个 test/tests/test_*.py 都在 affected-map.yaml 有归属。"""
        cfg = verify.load_affected_map()
        mapped = {Path(t).name for rule in cfg["rules"] for t in (rule.get("tests") or [])}
        actual = {p.name for p in (REPO / "test" / "tests").glob("test_*.py")}
        missing = sorted(actual - mapped)
        self.assertEqual([], missing, f"以下测试文件在 test/config/affected-map.yaml 中无任何归属规则：{missing}")

    def test_report_compares_two_runs_and_flags_incomparable_reasons(self) -> None:
        """verify.py report 读取两份 summary.json，报出范围变化、最慢准备、耗时差与不可比原因。"""
        with tempfile.TemporaryDirectory() as tmp:
            a_dir = Path(tmp) / "20261126-100000-full"
            b_dir = Path(tmp) / "20261126-110000-full"
            a_dir.mkdir()
            b_dir.mkdir()
            base_candidate = {
                "head": "aaa", "extensions_tree": "ext1",
                "framework_pin": {"release_commit": "f894"},
            }
            (a_dir / "summary.json").write_text(json.dumps({
                "run_id": a_dir.name, "scenario": "full", "wall_seconds": 900.0, "ok": True,
                "candidate": base_candidate,
                "resources": {"workers": 8, "peak_rss_mb": 2900.0},
                "steps": [{
                    "name": "full", "status": "passed", "wall_seconds": 880.0,
                    "counts": {"collected": 2276, "passed": 2276},
                    "slowest": [{"seconds": 290.0, "phase": "setup", "test": "test_a::setup"}],
                    "slowest_classes": [{"class": "test_a.py::SlowClass", "seconds": 800.0, "tests": 15}],
                    "peak_rss_mb": 2900.0,
                }],
            }), encoding="utf-8")
            (b_dir / "summary.json").write_text(json.dumps({
                "run_id": b_dir.name, "scenario": "full", "wall_seconds": 600.0, "ok": True,
                "candidate": {**base_candidate, "framework_pin": {"release_commit": "ce0d"}},
                "resources": {"workers": 8, "peak_rss_mb": 3100.0},
                "steps": [{
                    "name": "full", "status": "passed", "wall_seconds": 580.0,
                    "counts": {"collected": 2276, "passed": 2276},
                    "slowest": [{"seconds": 120.0, "phase": "setup", "test": "test_a::setup"}],
                    "slowest_classes": [{"class": "test_a.py::SlowClass", "seconds": 240.0, "tests": 5}],
                    "peak_rss_mb": 3100.0,
                }],
            }), encoding="utf-8")
            diff = verify.compare_runs(str(a_dir), str(b_dir))
            self.assertFalse(diff["comparable"])
            self.assertTrue(any("Framework pin" in r for r in diff["incomparable_reasons"]))
            self.assertEqual(-300.0, diff["wall_delta_seconds"])
            text = verify.format_report(diff)
            self.assertIn("不可比", text)
            self.assertIn("test_a::setup", text)


class CasesPlanEveryCase(unittest.TestCase):
    def test_jobs_equal_the_number_of_cases(self) -> None:
        cmd = steps_of("cases")[0][1]
        count = sum(1 for p in (REPO / "test" / "cases").iterdir() if (p / "case.yaml").is_file())
        self.assertEqual(["plan", "--all", "--jobs", str(count)], cmd[-4:])


if __name__ == "__main__":
    unittest.main()
