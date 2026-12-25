"""离线验证的固定入口（test/scripts/verify.py）：每个场景的命令、通道、并发上限与先后由脚本定，调用方只选场景。

核命令拼接、通道划分、共享前态准备与清理、自动影响面选例与升级、每轮 summary.json 落盘与跨轮 report 对比；
不真跑全量或失效形态。交回通道的共享前态由真实装配准备一次，各步的子进程只在最外层替身执行；
影响面与对比用例在临时 Git 仓里用真实入口跑出真实摘要。
"""
import argparse
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "test" / "scripts"))
import verify  # noqa: E402
from ext_workspace import AWAITING_HOST, HOST_READS_PUBLICLY  # noqa: E402


class TheHandbackRunsInLanes(unittest.TestCase):
    def scratch_repo(self):
        """整轮入口的日志目录落在临时目录，不在真实 output/verify 下留下假的交回证据。"""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        return mock.patch.object(verify, "REPO", Path(tmp.name))

    @unittest.skipUnless(HOST_READS_PUBLICLY, AWAITING_HOST)
    def test_the_parent_prepares_once_hands_the_paths_down_and_clears_them(self) -> None:
        """交回：父进程真实装一次模板与安装包，路径经环境变量交给三条通道的每一步，全部跑完后由父进程清掉，并落 summary.json。

        起点是真实入口 verify.main(["handback"]) 与真实共享前态（真实装配的模板、按合同安装的包）；只在最外层替掉各步的子进程，
        核真实派发的 argv、真实交到每一步的环境、真实落盘的回执与真实清理。父准备失败（最早一步与装了一半两种）与单条通道准备失败
        同样由真实入口判：停、报清楚、清临时路径；装了一半那一段只替掉最贵的整树复制。
        """
        import publish_to_demo
        import run_multi_case

        real_repo, real_prepare, real_run, real_run_lane = verify.REPO, verify.prepare_shared, verify.run, verify.run_lane
        real_create = run_multi_case.create_workspace_template
        prepared, created, lanes, steps = [], [], [], []
        shared_keys = ("STORY_TEST_ASSEMBLY_ROOT", "STORY_TEST_ASSEMBLY_BOUNDARY", "STORY_TEST_INSTALLED_PACKAGE")

        def prepare(scenario_or_args, log_dir):
            # 准备阶段用真实仓根（开发源与 demo 就在那里）；派发与落盘阶段用临时仓根，不在真实 output/verify 留假回执。
            prepared.append(scenario_or_args)
            with mock.patch.object(verify, "REPO", real_repo):
                real_prepare(scenario_or_args, log_dir)

        def counting_create(*args, **kwargs):
            created.append(args[1] if len(args) > 1 else kwargs.get("suite_id"))
            return real_create(*args, **kwargs)

        def record_lane(lane, log_dir):
            result = real_run_lane(lane, log_dir)
            lanes.append([name for name, _ok, _line in result])
            return result

        def record_run(name, argv, log_dir):
            env = dict(verify.SHARED.env)
            steps.append({"name": name, "argv": list(argv), "env": env, "real": {
                "template": (Path(env["STORY_TEST_ASSEMBLY_ROOT"]) / "framework" / "harness").is_dir()
                            and (Path(env["STORY_TEST_ASSEMBLY_ROOT"]) / "doc" / "extensions" / "devops").is_dir(),
                "boundary": Path(env["STORY_TEST_ASSEMBLY_BOUNDARY"]).is_file(),
                "package": (Path(env["STORY_TEST_INSTALLED_PACKAGE"]) / "doc" / "extensions" / "devops").is_dir(),
            }})
            return real_run(name, argv, log_dir)

        def no_spawn(argv, cwd, env):
            return 0, "未起子进程（只核调度）：" + " ".join(map(str, argv)), None

        with self.scratch_repo() as repo_patch, \
                mock.patch.object(verify, "prepare_shared", side_effect=prepare), \
                mock.patch.object(run_multi_case, "create_workspace_template", side_effect=counting_create), \
                mock.patch.object(verify, "run", side_effect=record_run), \
                mock.patch.object(verify, "run_lane", side_effect=record_lane), \
                mock.patch.object(verify, "_run_with_peak_memory", side_effect=no_spawn), \
                mock.patch("builtins.print"):
            (repo_patch / "extensions").mkdir()
            code = verify.main(["handback"])
            run_dirs = list((repo_patch / "output" / "verify").iterdir())
            summary_data = json.loads((run_dirs[0] / "summary.json").read_text(encoding="utf-8"))
        self.assertEqual(0, code, (summary_data["preparation"],
                                    [s.get("summary_line") for s in summary_data["steps"] if not s.get("ok")]))
        self.assertEqual(1, len(run_dirs))
        self.assertEqual(("handback", True, 0), (summary_data["scenario"], summary_data["ok"], summary_data["exit_code"]))
        self.assertTrue(summary_data["preparation"]["ok"], summary_data["preparation"])
        # 父只准备一次：真实装配只建了一次模板，失效形态那条通道拿到的是同一份。
        self.assertEqual(1, len(prepared))
        self.assertEqual(1, len(created), created)
        self.assertEqual(3, len(lanes), lanes)
        self.assertEqual([["full"], ["failure-modes"]], lanes[:2])
        self.assertTrue(lanes[2] and not set(lanes[2]) & {"full", "failure-modes", "assembly", "cases"}, lanes[2])
        # 环境：每一步都拿到同一组真实路径，且跑的那一刻模板、边界记录与安装包都真实在场。
        for step in steps:
            self.assertEqual({k: step["env"][k] for k in shared_keys}, {k: steps[0]["env"][k] for k in shared_keys}, step["name"])
            self.assertTrue(all(step["real"].values()), step)
        template, package = steps[0]["env"][shared_keys[0]], steps[0]["env"][shared_keys[2]]
        by_name = {step["name"]: step["argv"] for step in steps}
        self.assertEqual(["--project-root", template], by_name["failure-modes"][-4:-2], "失效形态没对父进程准备的那份共享模板跑")
        # 启动参数：交回用完整组合（固定 worker 数、loadscope、只排除第二次从空目录重建）。
        full = by_name["full"]
        self.assertIn(f"-n {verify.FULL_WORKERS} --dist loadscope", " ".join(full))
        self.assertIn("--durations", full)
        self.assertIn(str(verify.TESTS), full)
        self.assertEqual(["--deselect", verify.SECOND_REBUILD], full[-2:])
        # 这一轮只核调度（子进程被替掉）：选择上是完整组合，但没有可计量的结果
        self.assertTrue(summary_data["selection"]["selection_complete"], summary_data["selection"])
        self.assertFalse(summary_data["selection"]["measurable"], summary_data["selection"])
        self.assertEqual([name for lane in lanes for name in lane], [s["name"] for s in summary_data["steps"]])
        self.assertEqual(full, summary_data["steps"][0]["argv"])
        # 全部跑完后由父进程清掉：真实模板与安装包的临时路径都不在了，共享前态复位。
        self.assertFalse(Path(template).parent.exists(), "模板的临时工作区没清掉")
        self.assertFalse(Path(package).parent.exists(), "共享安装包的临时目录没清掉")
        self.assertEqual(({}, None, []), (verify.SHARED.env, verify.SHARED.template, verify.SHARED.cleanup))

        # 父准备失败（真实守卫在 demo 不干净时拒绝装配）：该调度前零执行，报出原错误，退出码非 0，finally 清一次共享前态。
        cleared = []
        real_clear = verify.SHARED.clear

        def counting_clear():
            cleared.append(True)
            real_clear()

        with self.scratch_repo() as repo_patch, \
                mock.patch.object(verify, "prepare_shared", side_effect=prepare), \
                mock.patch.object(publish_to_demo, "git_dirty", return_value=[" M demo/framework/x"]), \
                mock.patch.object(verify.SHARED, "clear", side_effect=counting_clear), \
                mock.patch.object(verify, "_run_with_peak_memory", side_effect=AssertionError("共享前态失败还跑了步骤")), \
                mock.patch("builtins.print"):
            code = verify.main(["handback"])
            run_dirs = list((repo_patch / "output" / "verify").iterdir())
            failed_summary = json.loads((run_dirs[0] / "summary.json").read_text(encoding="utf-8"))
        self.assertEqual(1, code)
        self.assertFalse(failed_summary["ok"])
        self.assertFalse(failed_summary["preparation"]["ok"])
        self.assertIn("demo 有没提交的改动，不装配", failed_summary["preparation"]["error"])
        self.assertTrue(failed_summary["steps"] and all(s["status"] == "not_run" for s in failed_summary["steps"]))
        self.assertEqual([True], cleared, "共享前态失败也要由 finally 清一次")
        self.assertEqual(({}, None, []), (verify.SHARED.env, verify.SHARED.template, verify.SHARED.cleanup))

        # 父准备装了一半才失败（模板已登记、共享安装包装不上）：同样零执行、报原错误；已登记的临时路径由 finally 清掉，共享前态复位。
        cleared, half_built = [], {}

        def stub_template(log_dir, suite_id, **kwargs):
            # 只替掉最贵的整树复制：模板工作区仍由真实 Shared.assembly 登记进 cleanup，失败后的清理走真实代码。
            workspace = Path(tempfile.mkdtemp(prefix="story-half-built-"))
            template = workspace / "template"
            template.mkdir()
            return template, workspace

        def prepare_and_record(scenario_or_args, log_dir):
            try:
                prepare(scenario_or_args, log_dir)
            finally:
                half_built["cleanup"] = [str(p) for p in verify.SHARED.cleanup]
                half_built["existed"] = [p.exists() for p in verify.SHARED.cleanup]
                half_built["env"] = dict(verify.SHARED.env)

        with self.scratch_repo() as repo_patch, \
                mock.patch.object(verify, "prepare_shared", side_effect=prepare_and_record), \
                mock.patch.object(run_multi_case, "create_workspace_template", side_effect=stub_template), \
                mock.patch.object(publish_to_demo, "install_extension",
                                  return_value=publish_to_demo.InstallResult("write_failed", None, "half-built",
                                                                            problems=["共享安装包装不上"])), \
                mock.patch.object(verify.SHARED, "clear", side_effect=counting_clear), \
                mock.patch.object(verify, "_run_with_peak_memory", side_effect=AssertionError("共享前态失败还跑了步骤")), \
                mock.patch("builtins.print"):
            code = verify.main(["handback"])
            run_dirs = list((repo_patch / "output" / "verify").iterdir())
            half_summary = json.loads((run_dirs[0] / "summary.json").read_text(encoding="utf-8"))
        self.assertEqual(1, code)
        self.assertFalse(half_summary["ok"])
        self.assertFalse(half_summary["preparation"]["ok"])
        self.assertIn("开发源装不进共享安装包", half_summary["preparation"]["error"])
        self.assertTrue(half_summary["steps"] and all(s["status"] == "not_run" for s in half_summary["steps"]))
        self.assertEqual(2, len(half_built["cleanup"]), half_built)
        self.assertTrue(all(half_built["existed"]) and "STORY_TEST_ASSEMBLY_ROOT" in half_built["env"], half_built)
        self.assertEqual([True], cleared, "装了一半失败也要由 finally 清一次")
        self.assertTrue(all(not Path(p).exists() for p in half_built["cleanup"]), half_built)
        self.assertEqual(({}, None, []), (verify.SHARED.env, verify.SHARED.template, verify.SHARED.cleanup))

        # 单条通道准备失败（单跑失效形态时模板在它那条通道里装）：记 prep_failed、退出码非 0，不吞。
        real_assembly = verify.SHARED.assembly

        def assembly_with_real_repo(log_dir):
            # 这条通道自己装模板：同样用真实仓根（demo 就在那里），再让真实守卫拒绝装配。
            with mock.patch.object(verify, "REPO", real_repo):
                return real_assembly(log_dir)

        with self.scratch_repo() as repo_patch, \
                mock.patch.object(verify.SHARED, "assembly", side_effect=assembly_with_real_repo), \
                mock.patch.object(publish_to_demo, "git_dirty", return_value=[" M demo/framework/x"]), \
                mock.patch.object(verify, "_run_with_peak_memory", side_effect=AssertionError("通道准备失败还跑了步骤")), \
                mock.patch("builtins.print"):
            code = verify.main(["failure-modes"])
            run_dirs = list((repo_patch / "output" / "verify").iterdir())
            lane_summary = json.loads((run_dirs[0] / "summary.json").read_text(encoding="utf-8"))
            lane_log = (run_dirs[0] / "failure-modes.log").read_text(encoding="utf-8")
        self.assertEqual(1, code)
        self.assertEqual(("failure-modes", "prep_failed"), (lane_summary["steps"][0]["name"], lane_summary["steps"][0]["status"]))
        self.assertIn("demo 有没提交的改动，不装配", lane_summary["steps"][0]["error"])
        self.assertIn("demo 有没提交的改动，不装配", lane_log)

        handback_scope = "test/tests/test_verify_entry.py::TheHandbackRunsInLanes"
        selection_scope = "test/tests/test_verify_entry.py::AutoAffectedSelectionAndReport"
        handback_node = handback_scope + "::test_the_parent_prepares_once_hands_the_paths_down_and_clears_them"
        selection_node = selection_scope + "::test_s16_deleted_test_without_successor_escalates_and_real_git_add_delete_rename"
        history_order = [selection_scope]
        affected_runs = []

        def timed_affected(argv, cwd, env):
            if str(env.get("STORY_TEST_TIMING_JSON", "")).endswith("affected-classes.json"):
                affected_runs.append(json.loads(env.get("STORY_TEST_SCOPE_ORDER", "[]")))
                if "-n" in argv and argv[argv.index("-n") + 1] == "2":
                    Path(env["STORY_TEST_TIMING_JSON"]).write_text(json.dumps({
                        "collected": 2,
                        "classes": [{"class": handback_scope, "seconds": 46, "tests": 1},
                                    {"class": selection_scope, "seconds": 38, "tests": 1}],
                        "workers": {"gw0": {"start_ts": 100, "end_ts": 138, "nodes": [selection_node]},
                                    "gw1": {"start_ts": 105, "end_ts": 151, "nodes": [handback_node]}},
                        "failed_nodes": [handback_node],
                    }), encoding="utf-8")
                    return 1, "1 failed, 1 passed in 52.00s", None
            return no_spawn(argv, cwd, env)

        # 单独 full 与 affected 的启动参数由真实入口派发；共享前态与交回走同一个 prepare_shared，已在上面用真实装配验过，这里不重复准备。
        with self.scratch_repo() as repo_patch, \
                mock.patch.object(verify, "prepare_shared"), \
                mock.patch.object(verify, "_run_with_peak_memory", side_effect=timed_affected), \
                mock.patch.object(verify, "version", return_value="3.8.0"), \
                mock.patch("builtins.print"):
            (repo_patch / "extensions").mkdir()
            inventory = repo_patch / "test" / "inventory" / "node-map.yaml"
            inventory.parent.mkdir(parents=True)
            inventory.write_text(json.dumps({"nodes": {handback_node.removeprefix("test/tests/"): {"group": "T"}}}), encoding="utf-8")

            def latest(scenario: str) -> dict:
                dirs = sorted((repo_patch / "output" / "verify").iterdir(), reverse=True)
                return json.loads((next(d for d in dirs if d.name.endswith(f"-{scenario}")) / "summary.json").read_text(encoding="utf-8"))

            codes = []
            codes.append(verify.main(["full"]))
            solo_full = latest("full")
            codes.append(verify.main(["full", "--workers", "12"]))
            workers_full = latest("full")
            codes.append(verify.main(["affected", "test_verify_entry.py", "-k", "parallel"]))
            affected = latest("affected")

            history = repo_patch / "output" / "verify" / "20000101-000000-full"
            history.mkdir(parents=True)
            (history / "summary.json").write_text(json.dumps({"scenario": "full", "finished_at": "2000-01-01T00:00:10",
                "steps": [{"name": "full", "exit_code": 0, "status": "passed", "counts": {"collected": 3, "passed": 3},
                           "timing_file": "full-classes.json"}]}), encoding="utf-8")
            other_scope = "test/tests/not_selected.py::TestOther"
            (history / "full-classes.json").write_text(json.dumps({
                "classes": [{"class": other_scope, "seconds": 95, "tests": 1},
                            {"class": selection_scope, "seconds": 72, "tests": 1},
                            {"class": handback_scope, "seconds": 30, "tests": 1}],
            }), encoding="utf-8")

            codes.append(verify.main([
                "affected", handback_node.removeprefix("test/tests/"), handback_scope, selection_node,
            ]))
            exact_two_groups = latest("affected")
            self.assertEqual(history_order, affected_runs[-1])
            codes.append(verify.main(["affected", handback_node]))
            one_group = latest("affected")["steps"][0]
            self.assertEqual([], affected_runs[-1])
            codes.append(verify.main([
                "affected",
                "test_verify_entry.py::TheHandbackRunsInLanes::test_the_parent_prepares_once_hands_the_paths_down_and_clears_them",
                "--workers", "4", "--lane", "cli-tests", "--lane", "cli-tests", "--lane", "assembly",
                "--lane", "compileall", "--lane", "validate-clis", "--lane", "node-check",
            ]))
            explicit_workers_and_lanes = latest("affected")
            before = {p.name for p in (repo_patch / "output" / "verify").iterdir()}
            with self.assertRaises(SystemExit):
                verify.main(["affected", "no_such_test.py::MissingCls::test_x"])
            with self.assertRaises(SystemExit):
                verify.main(["affected", "test_verify_entry.py", "--workers", "0"])
            self.assertEqual(before, {p.name for p in (repo_patch / "output" / "verify").iterdir()}, "找不到的测试先报，不该建日志目录")
        self.assertEqual([0, 0, 0, 1, 0, 0], codes)
        self.assertEqual("full", solo_full["steps"][0]["name"])
        solo = solo_full["steps"][0]["argv"]
        self.assertNotEqual(full, solo, "日常 full 比交回的完整组合少两条重型链")
        self.assertEqual(["--deselect", verify.SECOND_REBUILD, "--deselect", verify.HEAVY_CHAINS[0],
                          "--deselect", verify.HEAVY_CHAINS[1]], solo[-6:])
        self.assertFalse(solo_full["selection"]["selection_complete"], solo_full["selection"])
        self.assertFalse(solo_full["selection"]["measurable"], solo_full["selection"])
        self.assertEqual("unavailable", solo_full["budget_delta"]["status"])
        self.assertIn("-n 12 --dist loadscope", " ".join(workers_full["steps"][0]["argv"]))
        affected_argv = affected["steps"][0]["argv"]
        self.assertEqual("affected", affected["steps"][0]["name"])
        self.assertIn(f"-n {verify.FULL_WORKERS} --dist loadscope", " ".join(affected_argv))
        self.assertEqual(verify.FULL_WORKERS, affected["resources"]["workers"])
        self.assertIn("--durations", affected_argv)
        self.assertEqual(str(verify.TESTS / "test_verify_entry.py"), affected_argv[5], "只写文件名时没落到 test/tests")
        self.assertEqual(["-k", "parallel"], affected_argv[-2:])
        exact_argv = exact_two_groups["steps"][0]["argv"]
        self.assertEqual(2, exact_two_groups["resources"]["workers"], exact_two_groups["resources"])
        self.assertIn("-n 2 --dist loadscope", " ".join(exact_argv))
        self.assertIn("--no-loadscope-reorder", exact_argv)
        self.assertNotIn("--no-loadscope-reorder", one_group["argv"])
        self.assertEqual(1, one_group["workers_configured"])
        self.assertEqual([
            handback_scope.removeprefix("test/tests/"), selection_node.removeprefix("test/tests/"),
        ], exact_two_groups["selection"]["selected_targets"])
        self.assertEqual(2, exact_two_groups["selection"]["selected_count"])
        exact_step = exact_two_groups["steps"][0]
        self.assertEqual(("failed", [handback_node]), (exact_step["status"], exact_step["failed_nodes"]))
        parallelism = exact_step["parallelism"]
        self.assertTrue(parallelism["timing_available"])
        slowest_worker = parallelism["slowest_worker"]
        self.assertEqual(("gw1", 46, [handback_scope]),
                         (slowest_worker["id"], slowest_worker["wall_seconds"], slowest_worker["slow_classes"]))
        self.assertEqual([handback_scope], parallelism["new_slow_classes"])
        self.assertEqual([selection_node.removeprefix("test/tests/")], exact_step["inventory"]["unmapped_nodes"])
        exp_step_by_name = {s["name"]: s for s in explicit_workers_and_lanes["steps"]}
        self.assertEqual(["affected", "assembly", "cli-tests", "compileall", "node-check", "validate-clis"], sorted(exp_step_by_name))
        self.assertEqual(4, exp_step_by_name["affected"]["workers_configured"])
        self.assertEqual(4, explicit_workers_and_lanes["resources"]["workers"])
        self.assertEqual(["cli-tests", "assembly", "compileall", "validate-clis", "node-check"], explicit_workers_and_lanes["selection"]["extra_lanes"])
        self.assertIn("-n 4 --dist loadscope", " ".join(exp_step_by_name["affected"]["argv"]))

        from conftest import pytest_collection_modifyitems

        # 实际收到的慢类前移。其他组沿 xdist 的按大小派发顺序，同长与组内保持顺序。
        primary = [selection_scope + "::test_z", selection_scope + "::test_a"]
        remaining = ["test/tests/new.py::test_z", "test/tests/new.py::test_a"]
        collected = [SimpleNamespace(nodeid=node) for node in [handback_node, remaining[0], primary[0], remaining[1], primary[1]]]
        original = collected[:]
        with mock.patch.dict(os.environ, {"STORY_TEST_SCOPE_ORDER": ""}):
            pytest_collection_modifyitems(collected)
        self.assertEqual(original, collected)
        with mock.patch.dict(os.environ, {"STORY_TEST_SCOPE_ORDER": json.dumps([other_scope])}):
            pytest_collection_modifyitems(collected)
        self.assertEqual([remaining[0], primary[0], remaining[1], primary[1], handback_node],
                         [item.nodeid for item in collected])
        collected[:] = original
        order = [selection_scope, handback_scope]
        with mock.patch.dict(os.environ, {"STORY_TEST_SCOPE_ORDER": json.dumps(order)}):
            pytest_collection_modifyitems(collected)
        self.assertEqual([*primary, handback_node, *remaining], [item.nodeid for item in collected])

        # R5：正常回执省略零项（没有 skipped / errors 键）仍要可计量；缺收集数、四类计数全缺、类型不对、不守恒、中断都不算
        def full_step(counts: dict, *, exit_code: int = 1, complete: bool = True) -> dict:
            argv = [sys.executable, "-m", "pytest", "-q", str(verify.TESTS), "-n", "8", "--dist", "loadscope",
                    "--durations", "10", "--deselect", verify.SECOND_REBUILD]
            if not complete:
                for node in verify.HEAVY_CHAINS:
                    argv += ["--deselect", node]
            return {"name": "full", "argv": argv, "counts": counts, "exit_code": exit_code, "status": "failed"}

        sparse = full_step({"collected": 87, "passed": 86, "failed": 1, "duration_s": 424.26})
        self.assertTrue(verify._step_result_measurable(sparse), "稀疏回执（省略零项）应可计量")
        self.assertTrue(verify._step_result_measurable(full_step({"collected": 87, "passed": 86, "failed": 1, "skipped": 0, "errors": 0})))
        self.assertTrue(verify._step_result_measurable(full_step({"collected": 87, "passed": 86, "failed": 1, "subtests": 47})),
                        "subtests 不计入四类之和")
        for bad in (None, full_step({}), full_step({"collected": 87}), full_step({"collected": 87, "passed": "86", "failed": 1}),
                    full_step({"collected": 87, "passed": 85, "failed": 1}),
                    full_step({"collected": 87, "passed": 86, "failed": 1}, exit_code=2)):
            self.assertFalse(verify._step_result_measurable(bad), bad)

        handback_block = verify._build_selection_block(argparse.Namespace(scenario="handback"), Path("."), [sparse])
        self.assertEqual((True, True, True, 87, "self"),
                         (handback_block["selection_complete"], handback_block["measurable"], handback_block["complete"],
                          handback_block["full_denominator"], handback_block["full_denominator_source"]), handback_block)
        daily = full_step({"collected": 85, "passed": 84, "failed": 1}, complete=False)
        daily_block = verify._build_selection_block(argparse.Namespace(scenario="full"), Path("."), [daily])
        self.assertEqual((False, True, False),
                         (daily_block["selection_complete"], daily_block["measurable"], daily_block["complete"]), daily_block)
        self.assertNotEqual("self", daily_block["full_denominator_source"], daily_block)

        # 历史分母只认完整且可计量的组合：按回执顺序回放（无计数、中断、日常、完整）
        with tempfile.TemporaryDirectory() as td:
            fake_repo = Path(td)
            for name, step in (("20261212-054808-handback", sparse),
                               ("20261212-070000-full", daily),
                               ("20261212-070500-interrupted", full_step({"collected": 87, "passed": 86, "failed": 1}, exit_code=2)),
                               ("20261212-071000-nocounts", full_step({}))):
                run_dir = fake_repo / "output" / "verify" / name
                run_dir.mkdir(parents=True)
                (run_dir / "summary.json").write_text(json.dumps({"steps": [step]}), encoding="utf-8")
            with mock.patch.object(verify, "REPO", fake_repo):
                self.assertEqual((87, "output/verify/20261212-054808-handback/summary.json"), verify._latest_full_denominator())


class RegisteredNodesMustExist(unittest.TestCase):
    def test_a_renamed_method_stops_the_entry_instead_of_quietly_dropping_out(self):
        with mock.patch.object(verify, "REPO", Path("别处")):  # 日志落在别处时，节点仍到本仓的测试里核
            verify.full_steps()
            verify.assembly_steps()
        for name, value, build in (("SECOND_REBUILD", verify.SECOND_REBUILD + "X", verify.assembly_steps),
                                   ("HEAVY_CHAINS", (verify.HEAVY_CHAINS[0], verify.HEAVY_CHAINS[1] + "_old"), verify.full_steps),
                                   ("HEAVY_CHAINS", ("test/tests/test_gone.py::Gone",), lambda: verify.full_steps(complete=True))):
            with self.subTest(value=value), mock.patch.object(verify, name, value), self.assertRaisesRegex(SystemExit, "登记的测试节点不存在"):
                build()


class FixedHostRepliesStayApart(unittest.TestCase):
    def test_they_are_counted_apart_and_never_assembled(self):
        """靠固定回件通过的用例单独计数；模板里的宿主读口是固定回件就不装配。"""
        import subprocess
        import run_multi_case
        from ext_workspace import use_host_replies
        with tempfile.TemporaryDirectory() as td:
            dump = Path(td) / "timing.json"
            subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "test/tests/test_usage.py", "-k", "adds_up_exactly"],
                           cwd=REPO, env={**os.environ, "STORY_TEST_TIMING_JSON": str(dump)}, check=True, capture_output=True)
            hosts = json.loads(dump.read_text(encoding="utf-8"))["hosts"]
            self.assertEqual({"fixture": 1}, hosts)
            side = {"scenario": "affected", "ok": True, "wall_seconds": 1, "steps": [{"name": "affected", "status": "passed", "hosts": hosts}]}
            for name in "ab":
                (Path(td) / name).mkdir()
                (Path(td) / name / "summary.json").write_text(json.dumps({**side, "run_id": name}), encoding="utf-8")
            text = verify.format_report(verify.compare_runs(str(Path(td) / "a"), str(Path(td) / "b")))
            self.assertIn("靠固定回件通过 1 条，不算真实接入", text)

            template = Path(td) / "template"
            use_host_replies(template, requests=[])
            with self.assertRaisesRegex(SystemExit, "固定回件"):
                run_multi_case.framework_identity(template)


class AutoAffectedSelectionAndReport(unittest.TestCase):

    def test_s16_deleted_test_without_successor_escalates_and_real_git_add_delete_rename(self) -> None:
        """S16 R1：真 Git 增删改名、删除无接替、规则指向缺失测试、窄选、未映射、纯文档与公共装配，都由真实选择器在真实变更上判。"""
        import subprocess

        # 全仓每个 test/tests/test_*.py 都必须能由 affected-map 的某条规则到达：未映射不静默。
        cfg = verify.load_affected_map()
        mapped = {Path(t).name for rule in cfg["rules"] for t in (rule.get("tests") or [])}
        actual = {p.name for p in (REPO / "test" / "tests").glob("test_*.py")}
        missing = sorted(actual - mapped)
        self.assertEqual([], missing, f"以下测试文件在 test/config/affected-map.yaml 中无任何归属规则：{missing}")

        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            # 真实登记状态：影响面映射、固定 pin、忽略规则与测试文件都取仓内原件；只有 Git 变更发生在这个临时仓里。
            (repo / "test" / "config").mkdir(parents=True)
            for src in (verify.AFFECTED_MAP, verify.FRAMEWORK_PIN):
                shutil.copy2(src, repo / "test" / "config" / src.name)
            shutil.copy2(REPO / ".gitignore", repo / ".gitignore")
            shutil.copytree(verify.TESTS, repo / "test" / "tests", ignore=shutil.ignore_patterns("__pycache__", ".pytest_cache"))
            knowledge = repo / "extensions" / "devops" / "base" / "hooks" / "shared" / "knowledge.mjs"
            knowledge.parent.mkdir(parents=True)
            shutil.copy2(REPO / "extensions" / "devops" / "base" / "hooks" / "shared" / "knowledge.mjs", knowledge)
            (repo / "doc" / "plan" / "2.0.7").mkdir(parents=True)
            (repo / "doc" / "plan" / "2.0.7" / "sample.md").write_text("方案草稿\n", encoding="utf-8")
            shutil.copy2(REPO / "test" / "TEST.md", repo / "test" / "TEST.md")

            def git(*args: str) -> None:
                subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args], cwd=repo, check=True, capture_output=True)

            def commit(message: str) -> None:
                git("add", "-A")
                git("commit", "-qm", message)

            def select() -> tuple[dict, int]:
                """真实入口按 HEAD~1..HEAD 的真实 Git 变更自动选例；返回它落盘的 summary 与退出码。"""
                with mock.patch.object(verify, "REPO", repo), \
                        mock.patch.object(verify, "TESTS", repo / "test" / "tests"), \
                        mock.patch.object(verify, "AFFECTED_MAP", repo / "test" / "config" / "affected-map.yaml"), \
                        mock.patch.object(verify, "FRAMEWORK_PIN", repo / "test" / "config" / "framework-under-test.json"), \
                        mock.patch.object(verify, "prepare_shared"), \
                        mock.patch.object(verify, "awaiting_host", return_value=None), \
                        mock.patch.object(verify.SHARED, "assembly", return_value=str(repo / "shared-template")), \
                        mock.patch.object(verify, "_run_with_peak_memory", side_effect=lambda argv, cwd, env: (
                            0, "未起子进程（只核选择与派发）：" + " ".join(map(str, argv)), None)), \
                        mock.patch("sys.stdout"):
                    code = verify.main(["affected", "--changed", "--base", "HEAD~1"])
                    run_dirs = sorted((repo / "output" / "verify").iterdir())
                    return json.loads((run_dirs[-1] / "summary.json").read_text(encoding="utf-8")), code

            # 改名样例用临时 Git 树里自建的普通测试（走真实的 test/tests/test_*.py 自选规则），不依赖任何将来会清退的业务文件名。
            (repo / "test" / "tests" / "test_selfbuilt_sample.py").write_text("def test_sample(): pass\n", encoding="utf-8")
            git("init", "-q", "-b", "main")
            commit("base")

            # 1) 窄选：改知识读取器，只选知识相关测试集合（含两个消费端），不升级。
            knowledge.write_text(knowledge.read_text(encoding="utf-8") + "\nexport const budgetProbe = 1;\n", encoding="utf-8")
            commit("knowledge reader")
            summary, code = select()
            sel = summary["selection"]
            self.assertEqual(0, code)
            self.assertIsNone(sel["escalated_to"], sel)
            self.assertEqual([], sel["unknown_paths"])
            self.assertEqual([], sel["invalid_paths"])
            self.assertIn("test/tests/test_neutral_knowledge.py", sel["selected_files"])
            self.assertIn("test/tests/test_knowledge_task.py", sel["selected_files"])
            self.assertLess(len(sel["selected_files"]), 15)
            self.assertEqual(["affected"], [s["name"] for s in summary["steps"]])
            self.assertEqual((1, 0, 1, 0), tuple(summary["budget_delta"][k] for k in ("G", "X", "net", "relocated")))
            knowledge_delta = summary["budget_delta"]["files"][knowledge.relative_to(repo / "extensions").as_posix()]
            self.assertEqual(1, knowledge_delta["G"])
            self.assertEqual(sorted(Path(p).name for p in sel["selected_files"]),
                             verify._pytest_argv_signature(summary["steps"][0]["argv"])["targets"])

            # 2) 公共装配：改 Framework pin，升级到 full 并加 assembly 与 failure-modes；assembly 专选第二次重建，full 排除它。
            pin = repo / "test" / "config" / "framework-under-test.json"
            pin.write_text(pin.read_text(encoding="utf-8") + "\n", encoding="utf-8")
            commit("framework pin")
            summary, _ = select()
            sel = summary["selection"]
            self.assertEqual("full", sel["escalated_to"], sel)
            self.assertEqual(["assembly", "failure-modes"], sorted(sel["extra_lanes"]))
            self.assertTrue(sel["escalation_reasons"])
            by_name = {s["name"]: s["argv"] for s in summary["steps"]}
            self.assertEqual(["assembly", "failure-modes", "full"], sorted(by_name))
            self.assertIn(verify.SECOND_REBUILD, by_name["assembly"])
            self.assertNotIn("--deselect", by_name["assembly"])
            self.assertEqual(["--deselect", verify.SECOND_REBUILD], by_name["full"][-2:])

            # 3) 未映射：新增表外文件，点名并升级到完整 handback（三路，失效形态对共享模板跑）。
            (repo / "mystery").mkdir()
            (repo / "mystery" / "unmapped_module.py").write_text("x = 1\n", encoding="utf-8")
            commit("unmapped")
            summary, _ = select()
            sel = summary["selection"]
            self.assertEqual("handback", sel["escalated_to"], sel)
            self.assertEqual(["mystery/unmapped_module.py"], sel["unknown_paths"])
            self.assertTrue(any("mystery/unmapped_module.py" in r for r in sel["escalation_reasons"]), sel)
            names = [s["name"] for s in summary["steps"]]
            self.assertEqual(["full", "failure-modes"], names[:2])
            self.assertGreater(len(names), 2, "完整 handback 还有其余离线检查那一路")
            self.assertEqual(["--project-root", str(repo / "shared-template")], summary["steps"][1]["argv"][-4:-2])

            # 4) 纯文档：明确免选依据，不触发任何测试。
            (repo / "doc" / "plan" / "2.0.7" / "sample.md").write_text("方案草稿（改）\n", encoding="utf-8")
            (repo / "test" / "TEST.md").write_text((repo / "test" / "TEST.md").read_text(encoding="utf-8") + "\n", encoding="utf-8")
            commit("docs only")
            summary, code = select()
            sel = summary["selection"]
            self.assertEqual(0, code)
            self.assertTrue(sel["docs_only"])
            self.assertEqual([], sel["selected_files"])
            self.assertEqual([], sel["unknown_paths"])
            self.assertEqual([], summary["steps"], "纯文档改动不该触发任何测试")
            self.assertEqual(["doc/plan/2.0.7/sample.md", "test/TEST.md"], [d["path"] for d in sel["docs_exempt_paths"]])
            self.assertTrue(all(d["reason"] for d in sel["docs_exempt_paths"]), sel["docs_exempt_paths"])

            # 5) 真 Git 改名（有接替者）与新增：定向选接替者与新文件本身，不升级。
            git("mv", "test/tests/test_selfbuilt_sample.py", "test/tests/test_selfbuilt_sample_v2.py")
            (repo / "test" / "tests" / "test_added_contract.py").write_text("def test_add(): pass\n", encoding="utf-8")
            commit("rename and add")
            summary, _ = select()
            sel = summary["selection"]
            self.assertIsNone(sel["escalated_to"], sel)
            self.assertEqual([], sel["invalid_paths"])
            self.assertEqual(["test/tests/test_added_contract.py", "test/tests/test_selfbuilt_sample_v2.py"], sorted(sel["selected_files"]))

            # 6) 删除无接替者：记失效路径并升级到 handback。
            git("rm", "-q", "test/tests/test_added_contract.py")
            commit("delete without successor")
            summary, _ = select()
            sel = summary["selection"]
            self.assertEqual("handback", sel["escalated_to"], sel)
            self.assertEqual([{"path": "test/tests/test_added_contract.py", "rule": "self-test-deleted",
                               "reason": "deleted_test_without_successor"}], sel["invalid_paths"])

            # 7) 规则命中但目标测试已不存在：点名缺失目标并升级到 handback；同规则里仍存在的目标照常选中。
            knowledge.write_text(knowledge.read_text(encoding="utf-8") + "\n// w1-07 again\n", encoding="utf-8")
            git("rm", "-q", "test/tests/test_neutral_knowledge.py")
            commit("stale rule target")
            summary, _ = select()
            sel = summary["selection"]
            self.assertEqual("handback", sel["escalated_to"], sel)
            self.assertEqual([{"path": "extensions/devops/base/hooks/shared/knowledge.mjs", "rule": "knowledge-subsystem",
                               "reason": "missing_rule_target", "missing_targets": ["test/tests/test_neutral_knowledge.py"]}],
                             [p for p in sel["invalid_paths"] if p["reason"] == "missing_rule_target"])
            self.assertIn("test/tests/test_knowledge_task.py", sel["selected_files"])

            # 入口的用法守卫：--changed 与显式目标互斥、--base 只能与 --changed 合用、affected 不能什么都没有。
            for argv in (["affected", "--changed", "test_verify_entry.py"],
                         ["affected", "--base", "HEAD~1", "test_verify_entry.py"], ["affected"]):
                with self.assertRaises(SystemExit):
                    verify.main(argv)

            from contextlib import chdir

            sample = repo / "test" / "tests" / "test_selfbuilt_sample.py"
            target = sample.relative_to(repo).as_posix()
            node = target + "::TestStartup::test_sample"
            nearby = target + "::TestStartup::test_nearby"
            sibling = target + "::TestOther::test_sibling"
            all_nodes = [node, nearby, sibling]
            independent = "test/tests/test_verify_entry.py"
            independent_node = f"{independent}::AutoAffectedSelectionAndReport::{self._testMethodName}"
            broad = ["affected", target, "--lane", "compileall"]
            observed = []
            failure = "first_call()"
            pytest_error = False
            lane_exit = 0

            def write_body(statement):
                sample.write_text(f"class TestStartup:\n    def test_sample(self):\n        {statement}\n"
                                  "    def test_nearby(self):\n        pass\n\n"
                                  "class TestOther:\n    def test_sibling(self):\n        pass\n", encoding="utf-8")

            def run_test_or_lane(argv, cwd, env):
                if argv[1:3] != ["-m", "pytest"]:
                    if Path(argv[1]).name == "check_failure_modes.py":
                        observed.append("failure-modes")
                        return lane_exit, "FAIL 1" if lane_exit else "PASS 1", None
                    observed.append("compileall")
                    return 0, "", None
                selected = verify._pytest_argv_signature(argv)["targets"]
                actual = [n for n in [*all_nodes, independent_node] if any(
                    verify._normalize_target_token(n) == t or verify._normalize_target_token(n).startswith(t + "::")
                    for t in selected)]
                observed.append(actual)
                failed = [node] if failure and node in actual else []
                Path(env["STORY_TEST_TIMING_JSON"]).write_text(json.dumps({
                    "collected": len(actual), "failed_nodes": failed,
                    "nodes": [{"node": n, "outcome": "failed" if n in failed else "passed"} for n in actual],
                }), encoding="utf-8")
                if failed:
                    result = "error" if pytest_error else "failed"
                    summary = f"1 {result}, {len(actual) - 1} passed in 1.0s"
                    return 1, f">    {failure}\n{target}:2: NameError\n{summary}", None
                return 0, f"{len(actual)} passed in 1.0s", None

            write_body(failure)
            # 自动选例已经生成了候选展示字段。回放只按真实 Git 身份和历史回执裁定复验。
            with chdir(repo), mock.patch.object(verify, "REPO", repo), \
                    mock.patch.object(verify, "TESTS", repo / "test" / "tests"), \
                    mock.patch.object(verify, "candidate_identity", return_value=summary["candidate"]), \
                    mock.patch.object(verify, "load_affected_map", return_value=cfg), \
                    mock.patch.object(verify, "_budget_delta", return_value={}) as delta, \
                    mock.patch.object(verify, "prepare_shared") as prepare, \
                    mock.patch.object(verify.SHARED, "assembly", return_value=str(repo / "shared-template")) as assembly, \
                    mock.patch.object(verify, "_run_with_peak_memory", side_effect=run_test_or_lane):
                def manual(argv):
                    observed.clear()
                    assembly.reset_mock()
                    code = verify.main(argv)
                    receipt = max((repo / "output" / "verify").glob("*-affected")) / "summary.json"
                    return code, json.loads(receipt.read_text(encoding="utf-8"))

                self.assertEqual(1, manual(broad)[0])
                self.assertCountEqual([all_nodes, "compileall"], observed)
                written_reason = ["--repeat-reason", "恢复合验"]
                for failure in ("second_call()", "third_call()"):
                    write_body(failure)
                    code, receipt = manual([*broad, *written_reason])
                    self.assertEqual((1, [[node]]), (code, observed))
                    self.assertEqual([target.removeprefix("test/tests/")], receipt["selection"]["retry"]["request"]["targets"])
                    self.assertFalse(receipt["selection"]["requested_coverage_complete"])
                prepare.reset_mock()
                code, receipt = manual([*broad, *written_reason])
                self.assertEqual((2, [], "diagnosis"), (code, observed, receipt["selection"]["retry"]["action"]))
                prepare.assert_not_called()

                # 修改失败方法后恢复局部验证，实际通过后才能再拿完整回执。
                failure = ""
                write_body("pass")
                code, receipt = manual(broad)
                self.assertEqual((2, [[node]], False), (code, observed, receipt["selection"]["requested_coverage_complete"]))
                self.assertEqual("passed", receipt["steps"][0]["status"])
                self.assertEqual(0, manual(broad)[0])
                self.assertCountEqual([all_nodes, "compileall"], observed)
                failure = "new_call()"
                write_body(failure)
                self.assertEqual(1, manual(broad)[0])
                (sample.parent / "conftest.py").write_text("# shared fixture changed\n", encoding="utf-8")
                self.assertEqual(1, manual(broad)[0])
                self.assertCountEqual([all_nodes, "compileall"], observed)
                failure = ""
                write_body("pass")

                budget_problem = "步骤 S04 缺少有效首节点"
                delta.return_value = {"status": "active_review_error", "reason": budget_problem}
                code, receipt = manual(["affected", target, "--lane", "failure-modes", *written_reason])
                retry = receipt["selection"]["retry"]
                self.assertEqual((2, [], "first_path"), (code, observed, retry["action"]))
                self.assertIn(budget_problem, retry["reason"])
                assembly.assert_not_called()
                self.assertEqual(0, manual(["affected", sibling, "--lane", "compileall"])[0])
                self.assertCountEqual([[sibling], "compileall"], observed)

                # 知识规则的目标已在上面删除，独立文件对照使用目标仍齐全的评审规则。
                first_steps = {"S02": {"first": node, "measured_paths": ["devops/base/skills/story/phases/story-review.md"]}}
                delta.return_value = {"to": "worktree", "delivery_sha256": "first-source", "review": {
                    "status": "single_step", "steps": first_steps,
                }}
                code, receipt = manual(["affected", independent])
                self.assertEqual((0, [[independent_node]], True), (code, observed, receipt["selection"]["requested_coverage_complete"]))
                # 整文件、单类和漏选首方法的组合均需首测，文字和关键字不能代替通过记录。
                for selection in ([target, *written_reason], [target, "-k", "sample"],
                                  [target + "::TestStartup"], [sibling, "--lane", "failure-modes"]):
                    with self.subTest(selection=selection):
                        code, receipt = manual(["affected", *selection])
                        self.assertEqual((2, [], "first_path"), (code, observed, receipt["selection"]["retry"]["action"]))
                        assembly.assert_not_called()
                self.assertEqual(0, manual(["affected", sibling])[0])
                self.assertEqual(0, manual(["affected", node])[0])
                self.assertEqual(0, manual(["affected", target])[0])
                self.assertEqual([all_nodes], observed)

                delta.return_value = {"to": "worktree", "delivery_sha256": "two-step-source", "review": {
                    "status": "multiple_steps", "steps": {**first_steps, "S05": {
                        "first": sibling, "measured_paths": ["devops/second.mjs"],
                    }},
                }}
                # 两步首方法可以同跑。只过其中一步时，整组仍缺另一步首测。
                self.assertEqual(0, manual(["affected", node])[0])
                code, receipt = manual(["affected", target])
                self.assertEqual((2, [], "first_path"), (code, observed, receipt["selection"]["retry"]["action"]))
                self.assertEqual(0, manual(["affected", node, sibling])[0])
                self.assertEqual([[node, sibling]], observed)
                self.assertEqual(0, manual(["affected", target])[0])

                delta.return_value = {"to": "worktree", "delivery_sha256": "same-failure-mode-source"}
                combination = [*broad, "--lane", "failure-modes"]
                unrelated = sample.with_name("test_other_lane_input.py")
                pytest_error = True
                failure = "setup_call()"
                code, receipt = manual(combination)
                self.assertEqual(1, code)
                self.assertCountEqual([all_nodes, "failure-modes", "compileall"], observed)
                self.assertEqual(1, next(s for s in receipt["steps"] if s["name"] == "affected")["counts"]["errors"])
                original = f"output/verify/{receipt['run_id']}/summary.json"
                for attempt in range(3):
                    unrelated.write_text(f"# fixture edit {attempt}\n", encoding="utf-8")
                    if attempt == 2:
                        failure = ""
                    code, receipt = manual([*combination, *written_reason])
                    self.assertEqual(1 if failure else 2, code)
                    self.assertCountEqual([all_nodes, "compileall"], observed)
                    self.assertEqual({"failure-modes": original}, receipt["selection"]["retry"]["deferred_lanes"])
                    self.assertFalse(receipt["selection"]["requested_coverage_complete"])
                    self.assertNotIn("failure-modes", [s["name"] for s in receipt["steps"]])
                    assembly.assert_not_called()
                code, receipt = manual(combination)
                self.assertEqual(0, code)
                self.assertCountEqual([all_nodes, "failure-modes", "compileall"], observed)
                self.assertTrue(receipt["selection"]["requested_coverage_complete"])

                # 一个新风险足以要求重跑通道，其他条件保持与最近的失败组合相同。
                tool_input = repo / "test" / "scripts" / "check_failure_modes.py"
                tool_input.parent.mkdir()
                invalidators = {"product": knowledge, "tool": tool_input, "fixture": sample.parent / "conftest.py",
                                "missing-log": None, "failed-lane": None}
                for case, changed_input in invalidators.items():
                    with self.subTest(case=case):
                        request = [*combination, "-k", f"sample_{case}"]
                        failure = "setup_call()"
                        lane_exit = int(case == "failed-lane")
                        code, receipt = manual(request)
                        self.assertEqual(1, code)
                        unrelated.write_text(f"# repair alongside {case}\n", encoding="utf-8")
                        if changed_input is not None:
                            with changed_input.open("a", encoding="utf-8") as source:
                                source.write("\n# changed shared input\n")
                        elif case == "missing-log":
                            (repo / "output" / "verify" / receipt["run_id"] / "failure-modes.log").unlink()
                        lane_exit = 0
                        code, receipt = manual(request)
                        self.assertEqual(1, code)
                        self.assertCountEqual([all_nodes, "failure-modes", "compileall"], observed)
                        self.assertNotIn("deferred_lanes", receipt["selection"]["retry"])

if __name__ == "__main__":
    unittest.main()
