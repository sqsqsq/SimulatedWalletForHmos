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

    def test_s16_deleted_test_without_successor_escalates_and_real_git_add_delete_rename(self) -> None:
        """S16 R1：删除无接替测试或规则指向缺失测试不得静默零选，必须记录失效路径并升级至 handback；真实 Git 增删改名全覆盖。"""
        import subprocess
        # 1) 删除无单独归属规则的测试文件 → invalid_paths 非空并升级至 handback
        plan_del = verify.plan_affected_changes(["test/tests/test_deleted_contract.py"])
        self.assertEqual("handback", plan_del["escalated_to"], plan_del)
        self.assertTrue(any(p["path"] == "test/tests/test_deleted_contract.py" for p in plan_del["invalid_paths"]), plan_del)

        # 2) 真实临时 Git 仓库：新增、删除、改名
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            tdir = repo / "test" / "tests"
            tdir.mkdir(parents=True)
            cfg_file = repo / "affected-map.yaml"
            cfg_file.write_text(
                "schema_version: 1\ndocs_exempt: []\nrules:\n"
                "  - id: mod-a\n    paths: ['src/a.py']\n    tests: ['test_gone.py']\n",
                encoding="utf-8",
            )
            def git(*args: str) -> None:
                subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True)

            git("init")
            git("config", "user.email", "t@example.com")
            git("config", "user.name", "t")
            (tdir / "test_old.py").write_text("def test_one(): pass\n", encoding="utf-8")
            (tdir / "test_remove.py").write_text("def test_two(): pass\n", encoding="utf-8")
            git("add", ".")
            git("commit", "-m", "init")

            # 改名 test_old -> test_new（可运行接替者存在）+ 新增 test_added.py
            git("mv", "test/tests/test_old.py", "test/tests/test_new.py")
            (tdir / "test_added.py").write_text("def test_add(): pass\n", encoding="utf-8")
            paths, renames = verify.collect_changed_detail(cwd=repo)
            plan_ren = verify.plan_affected_changes(paths, map_path=cfg_file, tests_dir=tdir, renames=renames)
            self.assertIsNone(plan_ren["escalated_to"], plan_ren)
            self.assertEqual([], plan_ren["invalid_paths"], plan_ren)
            self.assertIn("test/tests/test_new.py", plan_ren["selected_files"])
            self.assertIn("test/tests/test_added.py", plan_ren["selected_files"])

            # 删除 test_remove.py（无接替者）→ 升级 handback
            git("rm", "test/tests/test_remove.py")
            paths2, renames2 = verify.collect_changed_detail(cwd=repo)
            plan_rm = verify.plan_affected_changes(paths2, map_path=cfg_file, tests_dir=tdir, renames=renames2)
            self.assertEqual("handback", plan_rm["escalated_to"], plan_rm)
            self.assertTrue(any(p["path"] == "test/tests/test_remove.py" for p in plan_rm["invalid_paths"]), plan_rm)

            # 规则命中但目标测试已不存在 → 升级 handback
            plan_stale_rule = verify.plan_affected_changes(["src/a.py"], map_path=cfg_file, tests_dir=tdir)
            self.assertEqual("handback", plan_stale_rule["escalated_to"], plan_stale_rule)
            self.assertTrue(any(p["reason"] == "missing_rule_target" for p in plan_stale_rule["invalid_paths"]), plan_stale_rule)

    def test_s16_report_rejects_different_targets_missing_lanes_failed_or_dirty_and_accepts_split_same_files(self) -> None:
        """S16 R2：同数量不同目标、单方缺通道、失败或脏被测工作区必判不可比；同文件同数量类拆分可判可比。"""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            base_cand = {"head": "aaa", "extensions_tree": "ext1", "framework_pin": {"release_commit": "f894"}, "dirty": False, "dirty_tested": False}

            def write_run(name: str, *, scenario: str = "affected", ok: bool = True, cand: dict | None = None,
                          sel_files: list[str] | None = None, steps: list[dict] | None = None) -> Path:
                d = root / name
                d.mkdir()
                (d / "summary.json").write_text(json.dumps({
                    "run_id": name, "scenario": scenario, "wall_seconds": 100.0, "ok": ok,
                    "candidate": cand or base_cand,
                    "resources": {"workers": 8, "peak_rss_mb": 1000.0},
                    "selection": {"selected_files": sel_files or []},
                    "steps": steps or [],
                }), encoding="utf-8")
                return d

            # 1) 等量不同所选测试与 argv → 不可比
            a1 = write_run("a1", sel_files=["test/tests/test_a.py"], steps=[{
                "name": "affected", "status": "passed", "wall_seconds": 90.0,
                "argv": ["python", "-m", "pytest", "-q", "test/tests/test_a.py"],
                "counts": {"collected": 10, "passed": 10}, "test_files": ["test_a.py"],
            }])
            b1 = write_run("b1", sel_files=["test/tests/test_b.py"], steps=[{
                "name": "affected", "status": "passed", "wall_seconds": 80.0,
                "argv": ["python", "-m", "pytest", "-q", "test/tests/test_b.py"],
                "counts": {"collected": 10, "passed": 10}, "test_files": ["test_b.py"],
            }])
            d1 = verify.compare_runs(str(a1), str(b1))
            self.assertFalse(d1["comparable"], d1)
            self.assertTrue(any("所选测试集合不同" in r for r in d1["incomparable_reasons"]), d1)

            # 2) 单方缺通道 → 不可比
            full_step = {"name": "full", "status": "passed", "wall_seconds": 100.0,
                         "argv": ["python", "-m", "pytest", "-q", "test/tests"],
                         "counts": {"collected": 2289, "passed": 2289}, "test_files": ["test_a.py", "test_b.py"]}
            fm_step = {"name": "failure-modes", "status": "passed", "wall_seconds": 50.0,
                       "argv": ["python", "check_failure_modes.py"], "counts": {"total": 56, "passed": 48}}
            a2 = write_run("a2", scenario="handback", steps=[full_step, fm_step])
            b2 = write_run("b2", scenario="handback", steps=[full_step])
            d2 = verify.compare_runs(str(a2), str(b2))
            self.assertFalse(d2["comparable"], d2)
            self.assertTrue(any("通道缺失" in r for r in d2["incomparable_reasons"]), d2)

            # 3) 脏被测输入或失败运行 → 不可比
            a3 = write_run("a3", scenario="full", ok=False, steps=[{**full_step, "status": "failed"}])
            b3 = write_run("b3", scenario="full", ok=True, cand={**base_cand, "dirty": True, "dirty_tested": True, "dirty_tested_paths": ["extensions/base/x.mjs"]}, steps=[full_step])
            d3 = verify.compare_runs(str(a3), str(b3))
            self.assertFalse(d3["comparable"], d3)
            self.assertTrue(any("失败" in r for r in d3["incomparable_reasons"]), d3)
            self.assertTrue(any("未提交的被测文件" in r for r in d3["incomparable_reasons"]), d3)

            # 4) S20：同文件同数量但换了类且无映射 → 不可比；提供经逐项核实的 --coverage-map → 可比
            a4 = write_run("a4", scenario="full", steps=[{**full_step, "timing_file": "full-classes.json"}])
            b4 = write_run("b4", scenario="full", steps=[{**full_step, "timing_file": "full-classes.json"}])
            (a4 / "full-classes.json").write_text(json.dumps({"classes": [{"class": "test/tests/test_a.py::BigClass", "tests": 5}, {"class": "test/tests/test_b.py::B", "tests": 2284}]}), encoding="utf-8")
            (b4 / "full-classes.json").write_text(json.dumps({"classes": [{"class": "test/tests/test_a.py::Part1", "tests": 2}, {"class": "test/tests/test_a.py::Part2", "tests": 3}, {"class": "test/tests/test_b.py::B", "tests": 2284}]}), encoding="utf-8")
            d4_nomap = verify.compare_runs(str(a4), str(b4))
            self.assertFalse(d4_nomap["comparable"], d4_nomap)
            self.assertTrue(any("缺少可追溯类拆分映射" in r for r in d4_nomap["incomparable_reasons"]), d4_nomap)
            cmap = {"test/tests/test_a.py::BigClass": ["test/tests/test_a.py::Part1", "test/tests/test_a.py::Part2"]}
            d4_ok = verify.compare_runs(str(a4), str(b4), coverage_map=cmap)
            self.assertTrue(d4_ok["comparable"], d4_ok)
            self.assertTrue(any("已逐项核实类拆分映射" in n for n in d4_ok["coverage_notes"]), d4_ok)

            # 4b) S20：同文件等量换无关类（TestTransfer -> TestUnrelated）无映射与假映射均不可比；缺 timing_file 报缺证据
            swap_step = {"name": "affected", "status": "passed", "wall_seconds": 10.0,
                         "argv": ["python", "-m", "pytest", "-q", "test/tests/test_a.py"],
                         "counts": {"collected": 1, "passed": 1}, "test_files": ["test_a.py"], "timing_file": "affected-classes.json"}
            s_a = write_run("sa", scenario="affected", sel_files=["test/tests/test_a.py"], steps=[swap_step])
            s_b = write_run("sb", scenario="affected", sel_files=["test/tests/test_a.py"], steps=[swap_step])
            (s_a / "affected-classes.json").write_text(json.dumps({"classes": [{"class": "test/tests/test_a.py::TestTransfer", "tests": 1}]}), encoding="utf-8")
            (s_b / "affected-classes.json").write_text(json.dumps({"classes": [{"class": "test/tests/test_a.py::TestUnrelated", "tests": 1}]}), encoding="utf-8")
            d_swap = verify.compare_runs(str(s_a), str(s_b))
            self.assertFalse(d_swap["comparable"], d_swap)
            d_fakemap = verify.compare_runs(str(s_a), str(s_b), coverage_map={"test/tests/test_a.py::Ghost": ["test/tests/test_a.py::TestUnrelated"]})
            self.assertFalse(d_fakemap["comparable"], d_fakemap)
            self.assertTrue(any("映射核对失败" in r for r in d_fakemap["incomparable_reasons"]), d_fakemap)
            m_a = write_run("ma", scenario="full", steps=[full_step])
            m_b = write_run("mb", scenario="full", steps=[full_step])
            d_miss = verify.compare_runs(str(m_a), str(m_b))
            self.assertFalse(d_miss["comparable"], d_miss)
            self.assertTrue(any("timing_file 缺失" in r for r in d_miss["incomparable_reasons"]), d_miss)

            # 4c) S20：同 release_commit 下不同 tree_oid/local_patch/demo_tree；纯测试通道不因 demo_tree 失可比
            cand_p1 = {**base_cand, "demo_tree": "demo1", "framework_pin": {"release_commit": "ce0d", "tree_oid": "t1", "local_patch": None}}
            cand_p2 = {**base_cand, "demo_tree": "demo2", "framework_pin": {"release_commit": "ce0d", "tree_oid": "t2", "local_patch": "x.patch"}}
            fa = write_run("fa", scenario="full", cand=cand_p1, steps=[{**full_step, "timing_file": "full-classes.json"}])
            fb = write_run("fb", scenario="full", cand=cand_p2, steps=[{**full_step, "timing_file": "full-classes.json"}])
            (fa / "full-classes.json").write_text(json.dumps({"classes": [{"class": "test/tests/test_a.py::A", "tests": 1}, {"class": "test/tests/test_b.py::B", "tests": 2288}]}), encoding="utf-8")
            (fb / "full-classes.json").write_text(json.dumps({"classes": [{"class": "test/tests/test_a.py::A", "tests": 1}, {"class": "test/tests/test_b.py::B", "tests": 2288}]}), encoding="utf-8")
            d_pin = verify.compare_runs(str(fa), str(fb))
            self.assertFalse(d_pin["comparable"], d_pin)
            for needle in ("tree_oid 不同", "local_patch 不同", "demo 装配树不同"):
                self.assertTrue(any(needle in r for r in d_pin["incomparable_reasons"]), (needle, d_pin["incomparable_reasons"]))
            cli_step = {"name": "cli-tests", "status": "passed", "wall_seconds": 5.0,
                        "argv": ["python", "-m", "pytest", "-q", "test/tools/cli"], "counts": {"collected": 78, "passed": 78}}
            ca_only = write_run("ca_only", scenario="affected", cand={**cand_p1, "demo_tree": "d1"}, steps=[cli_step])
            cb_only = write_run("cb_only", scenario="affected", cand={**cand_p1, "demo_tree": "d2"}, steps=[cli_step])
            self.assertTrue(verify.compare_runs(str(ca_only), str(cb_only))["comparable"])

            # 4d) S26：affected 选例实际消费 demo（如 test_adapt_ownership.py 读 demo 接收器）→ 只改 demo 树必判不可比；
            #     确不消费 demo 的 affected 选例（test_budget_report.py）→ 可比；未知测试文件 → 保守不可比。
            adapt_step = {
                "name": "affected", "status": "passed", "wall_seconds": 8.0,
                "argv": ["python", "-m", "pytest", "-q", "test/tests/test_adapt_ownership.py", "-k", "test_s23_feedback_preserves_verbatim_and_blocks_junction_escape"],
                "counts": {"collected": 1, "passed": 1}, "test_files": ["test/tests/test_adapt_ownership.py"],
                "timing_file": "affected-classes.json",
            }
            ad_a = write_run("ad_a", scenario="affected", cand={**cand_p1, "demo_tree": "demo-A"}, steps=[adapt_step])
            ad_b = write_run("ad_b", scenario="affected", cand={**cand_p1, "demo_tree": "demo-B"}, steps=[adapt_step])
            for d in (ad_a, ad_b):
                (d / "affected-classes.json").write_text(json.dumps({"classes": [{"class": "test/tests/test_adapt_ownership.py::AdaptTest", "tests": 1}]}), encoding="utf-8")
            d_adapt = verify.compare_runs(str(ad_a), str(ad_b))
            self.assertFalse(d_adapt["comparable"], d_adapt)
            self.assertTrue(any("demo 装配树不同" in r and "test_adapt_ownership.py" in r for r in d_adapt["incomparable_reasons"]), d_adapt)

            pure_step = {
                "name": "affected", "status": "passed", "wall_seconds": 3.0,
                "argv": ["python", "-m", "pytest", "-q", "test/tests/test_budget_report.py"],
                "counts": {"collected": 5, "passed": 5}, "test_files": ["test/tests/test_budget_report.py"],
                "timing_file": "affected-classes.json",
            }
            pr_a = write_run("pr_a", scenario="affected", cand={**cand_p1, "demo_tree": "demo-A"}, steps=[pure_step])
            pr_b = write_run("pr_b", scenario="affected", cand={**cand_p1, "demo_tree": "demo-B"}, steps=[pure_step])
            for d in (pr_a, pr_b):
                (d / "affected-classes.json").write_text(json.dumps({"classes": [{"class": "test/tests/test_budget_report.py::BudgetTest", "tests": 5}]}), encoding="utf-8")
            d_pure = verify.compare_runs(str(pr_a), str(pr_b))
            self.assertTrue(d_pure["comparable"], d_pure)

            unk_step = {
                "name": "affected", "status": "passed", "wall_seconds": 2.0,
                "argv": ["python", "-m", "pytest", "-q", "test/tests/test_nonexistent_s26.py"],
                "counts": {"collected": 1, "passed": 1}, "test_files": ["test/tests/test_nonexistent_s26.py"],
                "timing_file": "affected-classes.json",
            }
            uk_a = write_run("uk_a", scenario="affected", cand={**cand_p1, "demo_tree": "demo-A"}, steps=[unk_step])
            uk_b = write_run("uk_b", scenario="affected", cand={**cand_p1, "demo_tree": "demo-B"}, steps=[unk_step])
            for d in (uk_a, uk_b):
                (d / "affected-classes.json").write_text(json.dumps({"classes": [{"class": "test/tests/test_nonexistent_s26.py::Ghost", "tests": 1}]}), encoding="utf-8")
            d_unk = verify.compare_runs(str(uk_a), str(uk_b))
            self.assertFalse(d_unk["comparable"], d_unk)
            self.assertTrue(any("缺少可核实的测试文件消费依据" in r for r in d_unk["incomparable_reasons"]), d_unk)

            # 5) candidate_identity 保留 git status --porcelain 首列空格，不截断 doc/plan/... 首字符
            fake_status = " M doc/plan/2.0.7/00-实施方案.md\n?? doc/spec/draft.md\n"
            real_run = verify.subprocess.run

            def fake_git(cmd, *args, **kwargs):
                if isinstance(cmd, list) and "status" in cmd and "--porcelain" in cmd:
                    return verify.subprocess.CompletedProcess(cmd, 0, stdout=fake_status, stderr="")
                return real_run(cmd, *args, **kwargs)

            with unittest.mock.patch.object(verify.subprocess, "run", side_effect=fake_git):
                ident = verify.candidate_identity()
            self.assertTrue(ident["dirty"])
            self.assertFalse(ident["dirty_tested"], ident)
            self.assertEqual([], ident["dirty_tested_paths"])


class CasesPlanEveryCase(unittest.TestCase):
    def test_jobs_equal_the_number_of_cases(self) -> None:
        cmd = steps_of("cases")[0][1]
        count = sum(1 for p in (REPO / "test" / "cases").iterdir() if (p / "case.yaml").is_file())
        self.assertEqual(["plan", "--all", "--jobs", str(count)], cmd[-4:])


if __name__ == "__main__":
    unittest.main()
