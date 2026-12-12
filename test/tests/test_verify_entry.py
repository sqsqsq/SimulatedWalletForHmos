"""离线验证的固定入口（test/scripts/verify.py）：每个场景的命令、通道、并发上限与先后由脚本定，调用方只选场景。

核命令拼接、通道划分、共享前态准备与清理、自动影响面选例与升级、每轮 summary.json 落盘与跨轮 report 对比；
不真跑全量或失效形态。交回通道的共享前态由真实装配准备一次，各步的子进程只在最外层替身执行；
影响面与对比用例在临时 Git 仓里用真实入口跑出真实摘要。
"""
import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "test" / "scripts"))
import verify  # noqa: E402


class TheHandbackRunsInLanes(unittest.TestCase):
    def scratch_repo(self):
        """整轮入口的日志目录落在临时目录，不在真实 output/verify 下留下假的交回证据。"""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        return mock.patch.object(verify, "REPO", Path(tmp.name))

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
        prepared, created, lanes, steps, printed = [], [], [], [], []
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

        def keep_print(*args, **kwargs):
            printed.append(" ".join(map(str, args)))

        with self.scratch_repo() as repo_patch, \
                mock.patch.object(verify, "prepare_shared", side_effect=prepare), \
                mock.patch.object(run_multi_case, "create_workspace_template", side_effect=counting_create), \
                mock.patch.object(verify, "run", side_effect=record_run), \
                mock.patch.object(verify, "run_lane", side_effect=record_lane), \
                mock.patch.object(verify, "_run_with_peak_memory", side_effect=no_spawn), \
                mock.patch("builtins.print", side_effect=keep_print):
            (repo_patch / "extensions").mkdir()
            code = verify.main(["handback"])
            run_dirs = list((repo_patch / "output" / "verify").iterdir())
            summary_data = json.loads((run_dirs[0] / "summary.json").read_text(encoding="utf-8"))
        self.assertEqual(0, code, printed)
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
        # 启动参数：全量用固定 worker 数并排除第二次从空目录重建。
        full = by_name["full"]
        self.assertIn(f"-n {verify.FULL_WORKERS} --dist loadscope", " ".join(full))
        self.assertIn("--durations", full)
        self.assertIn(str(verify.TESTS), full)
        self.assertEqual(["--deselect", verify.SECOND_REBUILD], full[-2:])
        self.assertEqual([name for lane in lanes for name in lane], [s["name"] for s in summary_data["steps"]])
        self.assertEqual(full, summary_data["steps"][0]["argv"])
        # 全部跑完后由父进程清掉：真实模板与安装包的临时路径都不在了，共享前态复位。
        self.assertFalse(Path(template).parent.exists(), "模板的临时工作区没清掉")
        self.assertFalse(Path(package).parent.exists(), "共享安装包的临时目录没清掉")
        self.assertEqual(({}, None, []), (verify.SHARED.env, verify.SHARED.template, verify.SHARED.cleanup))

        # 父准备失败（真实守卫在 demo 不干净时拒绝装配）：该调度前零执行，报出原错误，退出码非 0，finally 清一次共享前态。
        printed, cleared = [], []
        real_clear = verify.SHARED.clear

        def counting_clear():
            cleared.append(True)
            real_clear()

        with self.scratch_repo() as repo_patch, \
                mock.patch.object(verify, "prepare_shared", side_effect=prepare), \
                mock.patch.object(publish_to_demo, "git_dirty", return_value=[" M demo/framework/x"]), \
                mock.patch.object(verify.SHARED, "clear", side_effect=counting_clear), \
                mock.patch.object(verify, "_run_with_peak_memory", side_effect=AssertionError("共享前态失败还跑了步骤")), \
                mock.patch("builtins.print", side_effect=keep_print):
            code = verify.main(["handback"])
            run_dirs = list((repo_patch / "output" / "verify").iterdir())
            failed_summary = json.loads((run_dirs[0] / "summary.json").read_text(encoding="utf-8"))
        self.assertEqual(1, code)
        self.assertTrue(any("demo 有没提交的改动，不装配" in line and "各通道没有执行" in line for line in printed), printed)
        self.assertFalse(failed_summary["ok"])
        self.assertFalse(failed_summary["preparation"]["ok"])
        self.assertIn("demo 有没提交的改动，不装配", failed_summary["preparation"]["error"])
        self.assertTrue(failed_summary["steps"] and all(s["status"] == "not_run" for s in failed_summary["steps"]))
        self.assertEqual([True], cleared, "共享前态失败也要由 finally 清一次")
        self.assertEqual(({}, None, []), (verify.SHARED.env, verify.SHARED.template, verify.SHARED.cleanup))

        # 父准备装了一半才失败（模板已登记、共享安装包装不上）：同样零执行、报原错误；已登记的临时路径由 finally 清掉，共享前态复位。
        printed, cleared, half_built = [], [], {}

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
                mock.patch("builtins.print", side_effect=keep_print):
            code = verify.main(["handback"])
            run_dirs = list((repo_patch / "output" / "verify").iterdir())
            half_summary = json.loads((run_dirs[0] / "summary.json").read_text(encoding="utf-8"))
        self.assertEqual(1, code)
        self.assertTrue(any("开发源装不进共享安装包" in line and "各通道没有执行" in line for line in printed), printed)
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
        printed = []
        real_assembly = verify.SHARED.assembly

        def assembly_with_real_repo(log_dir):
            # 这条通道自己装模板：同样用真实仓根（demo 就在那里），再让真实守卫拒绝装配。
            with mock.patch.object(verify, "REPO", real_repo):
                return real_assembly(log_dir)

        with self.scratch_repo() as repo_patch, \
                mock.patch.object(verify.SHARED, "assembly", side_effect=assembly_with_real_repo), \
                mock.patch.object(publish_to_demo, "git_dirty", return_value=[" M demo/framework/x"]), \
                mock.patch.object(verify, "_run_with_peak_memory", side_effect=AssertionError("通道准备失败还跑了步骤")), \
                mock.patch("builtins.print", side_effect=keep_print):
            code = verify.main(["failure-modes"])
            run_dirs = list((repo_patch / "output" / "verify").iterdir())
            lane_summary = json.loads((run_dirs[0] / "summary.json").read_text(encoding="utf-8"))
            lane_log = (run_dirs[0] / "failure-modes.log").read_text(encoding="utf-8")
        self.assertEqual(1, code)
        failed = [line for line in printed if "failure-modes" in line and "准备" in line]
        self.assertTrue(failed and "demo 有没提交的改动，不装配" in failed[-1] and "没有执行" in failed[-1], printed)
        self.assertEqual(("failure-modes", "prep_failed"), (lane_summary["steps"][0]["name"], lane_summary["steps"][0]["status"]))
        self.assertIn("准备失败，步骤没有执行", lane_log)

        # 单独 full 与 affected 的启动参数由真实入口派发；共享前态与交回走同一个 prepare_shared，已在上面用真实装配验过，这里不重复准备。
        with self.scratch_repo() as repo_patch, \
                mock.patch.object(verify, "prepare_shared"), \
                mock.patch.object(verify, "_run_with_peak_memory", side_effect=no_spawn), \
                mock.patch("builtins.print"):
            (repo_patch / "extensions").mkdir()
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
            before = {p.name for p in (repo_patch / "output" / "verify").iterdir()}
            with self.assertRaises(SystemExit):
                verify.main(["affected", "no_such_test.py"])
            self.assertEqual(before, {p.name for p in (repo_patch / "output" / "verify").iterdir()}, "找不到的测试先报，不该建日志目录")
        self.assertEqual([0, 0, 0], codes)
        self.assertEqual("full", solo_full["steps"][0]["name"])
        self.assertEqual(full, solo_full["steps"][0]["argv"], "单跑的全量与交回里的全量命令不同")
        self.assertIn("-n 12 --dist loadscope", " ".join(workers_full["steps"][0]["argv"]))
        affected_argv = affected["steps"][0]["argv"]
        self.assertEqual("affected", affected["steps"][0]["name"])
        self.assertIn("-n auto --dist loadscope", " ".join(affected_argv))
        self.assertIn("--durations", affected_argv)
        self.assertEqual(str(verify.TESTS / "test_verify_entry.py"), affected_argv[5], "只写文件名时没落到 test/tests")
        self.assertEqual(["-k", "parallel"], affected_argv[-2:])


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
                        mock.patch.object(verify.SHARED, "assembly", return_value=str(repo / "shared-template")), \
                        mock.patch.object(verify, "_run_with_peak_memory", side_effect=lambda argv, cwd, env: (
                            0, "未起子进程（只核选择与派发）：" + " ".join(map(str, argv)), None)), \
                        mock.patch("sys.stdout"):
                    code = verify.main(["affected", "--changed", "--base", "HEAD~1"])
                    run_dirs = sorted((repo / "output" / "verify").iterdir())
                    return json.loads((run_dirs[-1] / "summary.json").read_text(encoding="utf-8")), code

            git("init", "-q", "-b", "main")
            commit("base")

            # 1) 窄选：改知识读取器，只选知识相关测试集合（含两个消费端），不升级。
            knowledge.write_text(knowledge.read_text(encoding="utf-8") + "\n// w1-07\n", encoding="utf-8")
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
            git("mv", "test/tests/test_features_dir_config.py", "test/tests/test_features_dir_config_v2.py")
            (repo / "test" / "tests" / "test_added_contract.py").write_text("def test_add(): pass\n", encoding="utf-8")
            commit("rename and add")
            summary, _ = select()
            sel = summary["selection"]
            self.assertIsNone(sel["escalated_to"], sel)
            self.assertEqual([], sel["invalid_paths"])
            self.assertEqual(["test/tests/test_added_contract.py", "test/tests/test_features_dir_config_v2.py"], sorted(sel["selected_files"]))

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

    def test_s16_report_rejects_different_targets_missing_lanes_failed_or_dirty_and_accepts_split_same_files(self) -> None:
        """S16 R2 / G4：同范围的两轮真实运行才可比；pin、目标、通道、失败与 dirty 各自列明原因，类拆分须有逐项核实的映射。

        起点是真实入口在临时 Git 仓里跑出的真实摘要（真 pytest、真计时文件、真候选身份），再经真实 report 入口对比；
        不可比时仍按真实摘要输出墙钟差与不同的 pin。
        """
        import subprocess

        with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryDirectory() as kept:
            repo, outside = Path(tmp), Path(kept)
            shutil.copy2(REPO / "pytest.ini", repo / "pytest.ini")
            shutil.copy2(REPO / ".gitignore", repo / ".gitignore")
            (repo / "test" / "config").mkdir(parents=True)
            pin = repo / "test" / "config" / "framework-under-test.json"
            shutil.copy2(verify.FRAMEWORK_PIN, pin)
            shutil.copytree(verify.TESTS, repo / "test" / "tests", ignore=shutil.ignore_patterns("__pycache__", ".pytest_cache"))
            (repo / "doc" / "plan" / "2.0.7").mkdir(parents=True)
            plan_doc = repo / "doc" / "plan" / "2.0.7" / "00-实施方案.md"
            plan_doc.write_text("方案\n", encoding="utf-8")
            (repo / "demo").mkdir()
            (repo / "demo" / "README.md").write_text("demo\n", encoding="utf-8")
            a, b = repo / "test" / "tests" / "test_w107_a.py", repo / "test" / "tests" / "test_w107_b.py"

            # 每个用例带一点真 setup（pytest 夹具）耗时：真实摘要里才有「最慢准备」可核，报告不能只把键带过去。
            slow_setup = "import time\nimport unittest\nimport pytest\n\n@pytest.fixture(autouse=True)\ndef _slow_setup():\n    time.sleep(0.02)\n\n"

            def write_tests(*classes: tuple[str, int]) -> None:
                a.write_text(slow_setup + "\n\n".join(
                    f"class {name}(unittest.TestCase):\n" + "".join(f"    def test_{i}(self): pass\n" for i in range(n))
                    for name, n in classes), encoding="utf-8")

            write_tests(("TestBig", 5))
            b.write_text(slow_setup + "class TestB(unittest.TestCase):\n"
                         + "".join(f"    def test_{i}(self): pass\n" for i in range(2)), encoding="utf-8")

            def git(*args: str) -> None:
                subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args], cwd=repo, check=True, capture_output=True)

            def commit(message: str) -> None:
                git("add", "-A")
                git("commit", "-qm", message)

            def run_affected(label: str, *args: str) -> tuple[Path, dict, int]:
                """真实入口跑一次 affected（真 pytest、真计时文件），把这次运行归档到仓外后返回目录、摘要与退出码。"""
                with mock.patch.object(verify, "REPO", repo), \
                        mock.patch.object(verify, "TESTS", repo / "test" / "tests"), \
                        mock.patch.object(verify, "FRAMEWORK_PIN", pin), \
                        mock.patch.dict(os.environ, {"PYTEST_XDIST_AUTO_NUM_WORKERS": "2"}), \
                        contextlib.redirect_stdout(io.StringIO()):
                    code = verify.main(["affected", *args])
                archive = outside / label
                shutil.copytree(sorted((repo / "output" / "verify").iterdir())[-1], archive)
                return archive, json.loads((archive / "summary.json").read_text(encoding="utf-8")), code

            def report(dir_a: Path, dir_b: Path, *extra: str) -> tuple[dict, str]:
                """真实 report 入口：返回 --json 的机器可读结果与默认文本输出。"""
                out = {}
                for mode in ("--json", ""):
                    buf = io.StringIO()
                    with contextlib.redirect_stdout(buf):
                        code = verify.main(["report", str(dir_a), str(dir_b), *([mode] if mode else []), *extra])
                    self.assertEqual(0, code)
                    out[mode] = buf.getvalue()
                return json.loads(out["--json"]), out[""]

            git("init", "-q", "-b", "main")
            commit("base")
            targets = ("test_w107_a.py", "test_w107_b.py")

            # 1) 同范围两轮：可比，类级覆盖身份一致。
            x1_dir, x1, code = run_affected("x1", *targets)
            self.assertEqual(0, code)
            x2_dir, _, _ = run_affected("x2", *targets)
            diff, text = report(x1_dir, x2_dir)
            self.assertEqual([], diff["incomparable_reasons"])
            self.assertTrue(diff["comparable"])
            self.assertIn("可比性：可比", text)
            self.assertTrue(any("实际覆盖文件与类集合一致" in n for n in diff["coverage_notes"]), diff["coverage_notes"])
            self.assertEqual((7, "affected-classes.json"), (x1["steps"][0]["counts"]["collected"], x1["steps"][0]["timing_file"]))

            # 2) pin 不同：只列 pin 这一条原因；不可比时仍按真实摘要输出墙钟差与两个 pin。
            pin_doc = json.loads(pin.read_text(encoding="utf-8"))
            pin.write_text(json.dumps({**pin_doc, "release_commit": "0" * 40}, ensure_ascii=False, indent=2), encoding="utf-8")
            commit("pin")
            xp_dir, xp, _ = run_affected("xp", *targets)
            diff, text = report(x1_dir, xp_dir)
            self.assertEqual([f"Framework pin 不同：{pin_doc['release_commit']} vs {'0' * 40}"], diff["incomparable_reasons"])
            self.assertIn(f"不可比（Framework pin 不同：{pin_doc['release_commit']} vs {'0' * 40}）", text)
            self.assertIn(f"总墙钟：{x1['wall_seconds']}s → {xp['wall_seconds']}s（差 {diff['wall_delta_seconds']}s", text)
            self.assertEqual(round(xp["wall_seconds"] - x1["wall_seconds"], 2), diff["wall_delta_seconds"])
            # 报告文本列出两份真实摘要里最慢的准备项（按真实摘要取前三条），不是只把键带过去。
            self.assertIn("最慢准备（setup）：", text)
            for data in (x1, xp):
                top = sorted((item for step in data["steps"] for item in step["slowest"] if item["phase"] == "setup"),
                             key=lambda r: -r["seconds"])[:3]
                self.assertTrue(top, data["steps"][0]["slowest"])
                for item in top:
                    self.assertIn(f"{item['seconds']}s {item['test']}", text)

            # 3) 同一 release_commit 下 tree_oid / local_patch / demo 装配树不同：逐条列明，并点名实际消费 demo 的测试。
            pin.write_text(json.dumps({**pin_doc, "tree_oid": "1" * 40, "local_patch": "w1-07.patch"}, ensure_ascii=False, indent=2), encoding="utf-8")
            (repo / "demo" / "README.md").write_text("demo（改）\n", encoding="utf-8")
            commit("tree and demo")
            xd_dir, _, _ = run_affected("xd", *targets)
            diff, _ = report(x1_dir, xd_dir)
            self.assertFalse(diff["comparable"])
            for needle in ("tree_oid 不同", "local_patch 不同", "demo 装配树不同"):
                self.assertTrue(any(needle in r for r in diff["incomparable_reasons"]), (needle, diff["incomparable_reasons"]))
            self.assertTrue(any("demo 装配树不同" in r and "test_w107_a.py" in r for r in diff["incomparable_reasons"]), diff)

            # 4) 同文件同数量、类拆分：无映射不可比；经逐项核实的 --coverage-map 才可比。
            pin.write_text(json.dumps(pin_doc, ensure_ascii=False, indent=2), encoding="utf-8")
            (repo / "demo" / "README.md").write_text("demo\n", encoding="utf-8")
            write_tests(("TestPart1", 2), ("TestPart2", 3))
            commit("split")
            y_dir, _, _ = run_affected("y", *targets)
            diff, _ = report(x1_dir, y_dir)
            self.assertFalse(diff["comparable"])
            self.assertTrue(any("缺少可追溯类拆分映射" in r for r in diff["incomparable_reasons"]), diff)
            cmap = outside / "coverage-map.json"
            cmap.write_text(json.dumps({"test/tests/test_w107_a.py::TestBig": ["test/tests/test_w107_a.py::TestPart1",
                                                                              "test/tests/test_w107_a.py::TestPart2"]}), encoding="utf-8")
            diff, text = report(x1_dir, y_dir, "--coverage-map", str(cmap))
            self.assertEqual([], diff["incomparable_reasons"])
            self.assertTrue(any("已逐项核实类拆分映射" in n for n in diff["coverage_notes"]), diff)
            self.assertIn("可比性：可比", text)

            # 5) 同文件等量换成无关类：无映射与假映射都不可比。
            write_tests(("TestUnrelated", 5))
            commit("swap")
            z_dir, _, _ = run_affected("z", *targets)
            diff, _ = report(x1_dir, z_dir)
            self.assertFalse(diff["comparable"])
            self.assertTrue(any("缺少可追溯类拆分映射" in r for r in diff["incomparable_reasons"]), diff)
            fake = outside / "fake-map.json"
            fake.write_text(json.dumps({"test/tests/test_w107_a.py::Ghost": ["test/tests/test_w107_a.py::TestUnrelated"]}), encoding="utf-8")
            diff, _ = report(x1_dir, z_dir, "--coverage-map", str(fake))
            self.assertFalse(diff["comparable"])
            self.assertTrue(any("映射核对失败" in r for r in diff["incomparable_reasons"]), diff)

            # 6) 目标不同：所选集合、执行目标与实际覆盖文件逐条列明。
            t_dir, _, _ = run_affected("t", targets[0])
            diff, _ = report(x1_dir, t_dir)
            self.assertFalse(diff["comparable"])
            for needle in ("所选测试集合不同", "执行目标或过滤参数不同", "实际覆盖测试文件集合不同"):
                self.assertTrue(any(needle in r for r in diff["incomparable_reasons"]), (needle, diff["incomparable_reasons"]))

            # 7) 通道缺失：纯文档改动那一轮合法地没有任何通道，与有 affected 通道的一轮不可比。
            plan_doc.write_text("方案（改）\n", encoding="utf-8")
            with mock.patch.object(verify, "REPO", repo), \
                    mock.patch.object(verify, "TESTS", repo / "test" / "tests"), \
                    mock.patch.object(verify, "FRAMEWORK_PIN", pin), contextlib.redirect_stdout(io.StringIO()):
                code = verify.main(["affected", "--changed"])
            shutil.copytree(sorted((repo / "output" / "verify").iterdir())[-1], outside / "l")
            lanes_only = json.loads((outside / "l" / "summary.json").read_text(encoding="utf-8"))
            self.assertEqual((0, [], True), (code, lanes_only["steps"], lanes_only["selection"]["docs_only"]))
            diff, _ = report(x1_dir, outside / "l")
            self.assertFalse(diff["comparable"])
            self.assertTrue(any("通道缺失" in r and "affected" in r for r in diff["incomparable_reasons"]), diff)
            plan_doc.write_text("方案\n", encoding="utf-8")

            # 8) 失败运行：真实 pytest 没选中任何用例（退出码 5）——失败与缺类级证据都列明。
            f_dir, f, code = run_affected("f", *targets, "-k", "w107_no_such_test")
            self.assertEqual((1, False), (code, f["ok"]))
            self.assertEqual((5, None), (f["steps"][0]["exit_code"], f["steps"][0]["timing_file"]))
            diff, _ = report(x1_dir, f_dir)
            self.assertFalse(diff["comparable"])
            for needle in ("运行含失败或未通过", "状态异常或不同", "timing_file 缺失"):
                self.assertTrue(any(needle in r for r in diff["incomparable_reasons"]), (needle, diff["incomparable_reasons"]))

            # 9) 被测工作区脏：未提交的测试文件改动列名（与同一类集合的干净一轮比，只多这一条）。
            a.write_text(a.read_text(encoding="utf-8") + "# 未提交的改动\n", encoding="utf-8")
            d_dir, d, _ = run_affected("d", *targets)
            self.assertEqual(["test/tests/test_w107_a.py"], d["candidate"]["dirty_tested_paths"])
            diff, _ = report(z_dir, d_dir)
            self.assertEqual(["B 存在未提交的被测文件改动：test/tests/test_w107_a.py"], diff["incomparable_reasons"])

            # 10) candidate_identity 保留 git status --porcelain 首列空格：维护文档的未提交改动不算被测文件脏。
            write_tests(("TestUnrelated", 5))
            plan_doc.write_text("方案（改）\n", encoding="utf-8")
            (repo / "doc" / "spec").mkdir()
            (repo / "doc" / "spec" / "draft.md").write_text("草稿\n", encoding="utf-8")
            with mock.patch.object(verify, "REPO", repo), mock.patch.object(verify, "FRAMEWORK_PIN", pin):
                ident = verify.candidate_identity()
            self.assertTrue(ident["dirty"])
            self.assertFalse(ident["dirty_tested"], ident)
            self.assertEqual([], ident["dirty_tested_paths"])

            # 11) 真实运行做不到的一段（这些目标真跑要整仓装配）：demo 装配树不同时，直接消费 demo、经辅助夹具间接消费 demo、
            #     未知目标与已核实无关的目标，按两次运行已保存的覆盖证据分别判——不扫描当前工作区源码猜测。
            cand_p1 = {"head": "aaa", "extensions_tree": "ext1", "dirty": False, "dirty_tested": False,
                       "framework_pin": {"release_commit": "ce0d", "tree_oid": "t1", "local_patch": None}}

            def write_run(name: str, *, cand: dict, steps: list[dict]) -> Path:
                d = outside / name
                d.mkdir()
                (d / "summary.json").write_text(json.dumps({
                    "run_id": name, "scenario": "affected", "wall_seconds": 100.0, "ok": True, "candidate": cand,
                    "resources": {"workers": 8, "peak_rss_mb": 1000.0}, "selection": {"selected_files": []}, "steps": steps,
                }), encoding="utf-8")
                return d

            cli_step = {"name": "cli-tests", "status": "passed", "wall_seconds": 5.0,
                        "argv": ["python", "-m", "pytest", "-q", "test/tools/cli"], "counts": {"collected": 78, "passed": 78}}
            ca_only = write_run("ca_only", cand={**cand_p1, "demo_tree": "d1"}, steps=[cli_step])
            cb_only = write_run("cb_only", cand={**cand_p1, "demo_tree": "d2"}, steps=[cli_step])
            self.assertTrue(verify.compare_runs(str(ca_only), str(cb_only))["comparable"], "纯测试通道不因 demo 装配树失可比")
            for label, tf, cls_name, want_comp in (
                ("direct_demo", "test/tests/test_adapt_ownership.py", "AdaptTest", False),
                ("indirect_demo_make_project", "test/tests/test_cu_knowledge_chain.py", "CuChainTest", False),
                ("unknown_target", "test/tests/test_nonexistent_s26.py", "Ghost", False),
                ("verified_demo_independent", "test/tests/test_budget_report.py", "BudgetTest", True),
            ):
                with self.subTest(demo_dep=label):
                    step_obj = {
                        "name": "affected", "status": "passed", "wall_seconds": 3.0,
                        "argv": ["python", "-m", "pytest", "-q", tf],
                        "counts": {"collected": 1, "passed": 1}, "test_files": [tf],
                        "timing_file": "affected-classes.json",
                    }
                    ra = write_run(f"s33_{label}_a", cand={**cand_p1, "demo_tree": "demo-A"}, steps=[step_obj])
                    rb = write_run(f"s33_{label}_b", cand={**cand_p1, "demo_tree": "demo-B"}, steps=[step_obj])
                    for d in (ra, rb):
                        (d / "affected-classes.json").write_text(json.dumps({"classes": [{"class": f"{tf}::{cls_name}", "tests": 1}]}), encoding="utf-8")
                    diff = verify.compare_runs(str(ra), str(rb))
                    self.assertEqual(want_comp, diff["comparable"], diff)
                    if not want_comp:
                        self.assertTrue(
                            any("demo 装配树不同" in r and Path(tf).name in r for r in diff["incomparable_reasons"]),
                            diff,
                        )




if __name__ == "__main__":
    unittest.main()
