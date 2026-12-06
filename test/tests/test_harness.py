"""Story runner 机制回归。

跑法：python -m unittest discover -s test/tests

只测**会被静默吞掉的机制**：游标丢事件、指纹忙轮询、历史迁移越界、`stop_failed` 伪装成
`stopped`——这四类坏了都看不出来，必须有回归。

本文件只保护运行、观测、恢复和阶段事实，不判断被测产物内容质量。
"""
from __future__ import annotations

import importlib.util
import io
import json
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = REPO_ROOT / "test" / "scripts"
sys.path.insert(0, str(REPO_ROOT))
sys.path.insert(0, str(SCRIPTS))


def _load(name: str, filename: str):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / filename)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


observe = _load("story_observe", "observe.py")
rc = _load("story_run_case", "run_case.py")
import end_target  # noqa: E402  —— run_case 已把 test/scripts 放进导入路径


class PollCadenceTest(unittest.TestCase):
    """观测节奏是 harness 契约，避免观察者退回逐事件高频轮询。"""

    def test_urgent_or_backlogged_states_are_not_throttled(self) -> None:
        self.assertEqual(120, rc.next_poll_after_sec(
            "running", has_more=False, changed=True, deadline_reached=False))
        self.assertEqual(0, rc.next_poll_after_sec(
            "running", has_more=False, changed=False, deadline_reached=True))
        self.assertEqual(0, rc.next_poll_after_sec(
            "running", has_more=True, changed=True, deadline_reached=False))
        self.assertEqual(0, rc.next_poll_after_sec(
            "awaiting_reply", has_more=False, changed=True, deadline_reached=False))
        self.assertEqual(0, rc.next_poll_after_sec(
            "finished", has_more=False, changed=True, deadline_reached=False))


class CaseConfigTest(unittest.TestCase):
    """用例配置的机械看护：起点、终点与回话来源都写在配置里。

    Story Case 只用命令起手（`../cases/README.md`），诉求由宿主在关卡上说出口，
    所以这里只核配置齐全、交互用例有固定的回话来源。
    """

    CASES = REPO_ROOT / "test" / "cases"

    def _cases(self) -> list[tuple[str, Path, dict, str]]:
        import yaml
        out = []
        for path in sorted(self.CASES.glob("*/case.yaml")):
            text = path.read_text(encoding="utf-8")
            out.append((path.parent.name, path, yaml.safe_load(text) or {}, text))
        return out


    SPLIT_WORDS = ("只做其中一部分", "切开", "先做第一份", "本单承载", "拆开", "只做一部分")

    def test_interactive_cases_have_fixed_reply_and_do_not_preload_answer(self) -> None:
        """交互用例有固定回话来源（script 或 suggested_reply）且 prompt 不预塞拆分诉求。"""
        for name, path, cfg, _ in self._cases():
            if not rc.is_interactive(cfg):
                continue
            with self.subTest(case=name):
                prompt = str(cfg.get("prompt") or "")
                hit = [w for w in self.SPLIT_WORDS if w in prompt]
                self.assertFalse(
                    hit, f"{path} 声明了交互模式，prompt 里却预塞了诉求 {hit}"
                         "——那又退回测记忆了")
                script = path.parent / "interaction-script.yaml"
                self.assertTrue(
                    script.is_file() or str(cfg.get("suggested_reply") or "").strip(),
                    f"{path} 既没有 interaction-script.yaml 也没有 suggested_reply："
                    "每轮现编回话，轮次之间就不可比")




class FeedCursorTest(unittest.TestCase):
    """同一 cursor 不重复消费，推进后不漏事件，超限分页且不丢内容。"""

    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp())
        self.path = self.tmp / "live.jsonl"

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_no_duplicate_no_gap(self) -> None:
        feed = observe.LiveFeed(self.path)
        for i in range(5):
            feed.emit("turn", n=i)

        first, cursor, has_more = observe.read_feed(self.path, 0, 1_000_000)
        self.assertEqual([e["seq"] for e in first], [1, 2, 3, 4, 5])
        self.assertEqual(cursor, 5)
        self.assertFalse(has_more)

        again, cursor2, _ = observe.read_feed(self.path, 5, 1_000_000)
        self.assertEqual(again, [])
        self.assertEqual(cursor2, 5)

        feed.emit("turn", n=5)
        more, cursor3, _ = observe.read_feed(self.path, 5, 1_000_000)
        self.assertEqual([e["seq"] for e in more], [6])
        self.assertEqual(cursor3, 6)




class ModelStreamTest(unittest.TestCase):
    """`model` 流是评价者读模型行为的通道，游标与 live feed 相互独立。"""

    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp())
        self.path = self.tmp / "events.jsonl"

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _write(self, *records: dict) -> None:
        with self.path.open("a", encoding="utf-8") as fh:
            for r in records:
                fh.write(json.dumps(r, ensure_ascii=False) + "\n")

    def test_keeps_reasoning_and_condenses_tools(self) -> None:
        self._write(
            {"type": "reasoning", "content": "我先读 SKILL"},
            {"type": "tool", "tool_name": "bash",
             "tool_input": {"command": "node story-build.mjs check"},
             "tool_status": "completed"},
            {"type": "usage", "content": "ignored"},
            {"type": "text", "content": "已完成"},
        )
        items, cursor, _ = observe.read_model(self.path, 0, 1_000_000)
        self.assertEqual([i["type"] for i in items], ["reasoning", "tool", "text"])
        self.assertEqual(items[1]["detail"], "node story-build.mjs check")
        self.assertEqual(cursor, 3, "usage 不进流，游标只数进流的条目")



class SnapshotTest(unittest.TestCase):
    """产物变化要唤醒 poll；只有 activity_age_sec 变化时不得唤醒。"""

    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp())
        self.out = self.tmp / "out"
        self.feature = self.tmp / "AR1"
        self.out.mkdir(parents=True)
        self.feature.mkdir(parents=True)

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)


    def test_new_artifact_changes_revision(self) -> None:
        (self.out / "runlog.md").write_text("a", encoding="utf-8")
        before = observe.snapshot(self.out, self.feature)["revision"]
        (self.feature / "AR").mkdir()
        (self.feature / "AR" / "story.md").write_text("x", encoding="utf-8")
        self.assertNotEqual(before, observe.snapshot(self.out, self.feature)["revision"],
                            "产物出现却没唤醒 poll")


class FeatureHistoryMigrationTest(unittest.TestCase):
    """新链只迁移当前 feature 到本次运行的 feature-history/；其它需求、扩展与续跑输入保持原位。"""

    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp())
        self.repo = self.tmp / "repo"
        self.repo.mkdir()
        self.out = self.tmp / "output" / "run-1"
        self.backup = self.out / "feature-history"
        self._root, self._dir = rc.REPO_ROOT, rc.FEATURES_DIR
        rc.REPO_ROOT = self.repo

    def tearDown(self) -> None:
        rc.REPO_ROOT, rc.FEATURES_DIR = self._root, self._dir
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_rejects_dangerous_and_inside_roots(self) -> None:
        """危险产物根或落在 features_root 内的备份目录均被拒，原产物不动。"""
        for bad in (".", "doc", "framework"):
            rc.FEATURES_DIR = bad
            with self.assertRaises(SystemExit, msg=f"未拦截危险产物根: {bad}"):
                rc.migrate_feature_history("AR1", "story", self.out)
        rc.FEATURES_DIR = "doc/features"
        (self.repo / "doc/features/AR1").mkdir(parents=True)
        with self.assertRaises(SystemExit):
            rc.migrate_feature_history("AR1", "story", self.repo / "doc/features/run-1")
        self.assertTrue((self.repo / "doc/features/AR1").is_dir())

    def test_moves_only_current_feature_and_keeps_siblings(self) -> None:
        rc.FEATURES_DIR = "doc/features"
        (self.repo / "doc" / "features" / "AR1" / "AR").mkdir(parents=True)
        history = self.repo / "doc" / "features" / "AR1" / "AR" / "story.md"
        history.write_text("上一轮", encoding="utf-8")
        (self.repo / "doc" / "features" / "AR2").mkdir(parents=True)
        (self.repo / "doc" / "extensions").mkdir(parents=True)
        subject = self.repo / "doc" / "extensions" / "skill.md"
        subject.write_text("被测对象", encoding="utf-8")

        result = rc.migrate_feature_history("AR1", "story", self.out, "run-1")
        self.assertEqual(result["status"], "moved")
        target = Path(result["target"])
        self.assertEqual(self.backup.resolve(), target.parent, "旧产物没落在本次运行的 feature-history/")
        self.assertRegex(target.name, r"^AR1-\d{8}-\d{6}")
        self.assertTrue((target / "AR" / "story.md").is_file())
        self.assertFalse((self.repo / "doc" / "features" / "AR1").exists())
        self.assertTrue((self.repo / "doc" / "features" / "AR2").is_dir())
        self.assertTrue(subject.exists(), "迁移碰了被测对象")



class WorkspaceSeedTest(unittest.TestCase):
    """用例材料在历史迁移之后重铺，新链起点干净且不会丢当前夹具。"""

    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp())
        self.repo = self.tmp / "repo"
        self.repo.mkdir()
        self._root, self._dir, self._here = rc.REPO_ROOT, rc.FEATURES_DIR, rc.HERE
        rc.REPO_ROOT, rc.FEATURES_DIR = self.repo, "doc/features"
        rc.HERE = self.repo / "test" / "scripts"
        self.workspace = self.repo / "test" / "cases" / "c1" / "workspace"

    def tearDown(self) -> None:
        rc.REPO_ROOT, rc.FEATURES_DIR, rc.HERE = self._root, self._dir, self._here
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_seeds_subtree_and_empty_case(self) -> None:
        """有材料时原字节铺设并上报相对路径；无材料的用例不凭空建 feature 目录。"""
        self.assertEqual(rc.seed_case_workspace("no-such-case", "AR1"), [])
        self.assertFalse((self.repo / "doc" / "features" / "AR1").exists(),
                         "无材料的用例不该凭空建出 feature 目录")

        (self.workspace / "inbox").mkdir(parents=True)
        (self.workspace / "inbox" / "prd.docx").write_bytes(b"PK\x03\x04material")
        self.assertEqual(rc.seed_case_workspace("c1", "AR1"), ["inbox/prd.docx"])
        landed = self.repo / "doc" / "features" / "AR1" / "inbox" / "prd.docx"
        self.assertEqual(landed.read_bytes(), b"PK\x03\x04material", "材料未按原字节铺设")





class StateMachineTest(unittest.TestCase):
    """stop_failed 必须是独立终态，不能被伪装成 stopped。"""


    def test_worker_liveness_and_dead_lease_convergence(self) -> None:
        """活着的 pid 即使过期也不丢 running；死了的 pid 等租约到期后再收敛为 worker_lost。"""
        live_state = {"pid": 123, "status": "running", "lease_expires_epoch": 1.0}
        with mock.patch.object(rc, "_pid_alive", return_value=True):
            self.assertEqual(
                rc.reconcile_worker_state(Path(tempfile.gettempdir()), live_state, now=999.0, reap_cli=False)["status"],
                "running")
        root = Path(tempfile.mkdtemp())
        try:
            state = {"case": "c", "pid": 123, "status": "running",
                     "lease_expires_epoch": 200.0, "last_phase": "plan"}
            rc.write_state(root, state)
            with mock.patch.object(rc, "_pid_alive", return_value=False):
                before = rc.reconcile_worker_state(root, state, now=199.0, reap_cli=False)
                self.assertEqual(before["status"], "running")
                after = rc.reconcile_worker_state(root, state, now=201.0, reap_cli=False)
            self.assertEqual(after["status"], "worker_lost")
            self.assertEqual(after["last_phase"], "plan")
            self.assertIn("重新执行", after["recovery_advice"])
        finally:
            shutil.rmtree(root, ignore_errors=True)


    def test_stop_is_idempotent_after_terminal_result(self) -> None:
        root = Path(tempfile.mkdtemp())
        try:
            phase_results = {"plan": {"execution_status": "pass", "closure_status": "closed"}}
            state = {"case": "c", "pid": 123, "status": "finished",
                     "phase_results": phase_results}
            rc.write_state(root, state)
            with mock.patch.object(rc, "_load_case", return_value=({}, root, "AR1")):
                output = io.StringIO()
                with redirect_stdout(output):
                    code = rc.cmd_stop("c", force=False)
            self.assertEqual(code, 0)
            self.assertTrue(json.loads(output.getvalue())["already_terminal"])
            self.assertEqual(rc.read_state(root)["phase_results"], phase_results)
            self.assertEqual(rc.read_state(root)["status"], "finished")
        finally:
            shutil.rmtree(root, ignore_errors=True)


class CliRuntimeIsolationTest(unittest.TestCase):
    """运行隔离避免 OpenCode 启动时写入或误建用户的配置目录。

    这条隔离只对那一个宿主成立，所以判据**显式指定宿主**，不读当前配置——
    否则换一次被测宿主，这条保护就会跟着变成红灯或悄悄失效，两者都不对。
    """

    def _env(self, cli_name: str, root: Path) -> dict[str, str]:
        config = {**rc.CFG, "cli": {**rc.CFG.get("cli", {}), "name": cli_name}}
        with mock.patch.object(rc, "CFG", config):
            return rc.build_cli_env(root)

    def test_cli_env_isolation_and_opencode_limit(self) -> None:
        """OpenCode 重定向 XDG 到用例目录并按声明带模型上限，其余 CLI 不重定 XDG。"""
        root = Path(tempfile.mkdtemp())
        try:
            env = self._env("opencode", root)
            self.assertEqual(Path(env["XDG_CONFIG_HOME"]).parent, root)
            self.assertEqual(Path(env["XDG_DATA_HOME"]).parent, root)
            limit = {"context": 1048576, "input": 1000000, "output": 131072}
            env_lim = rc.build_cli_env(root, "opencode", "bailian/deepseek-v4-flash-0731", limit)
            self.assertEqual({"provider": {"bailian": {"models": {"deepseek-v4-flash-0731": {"limit": limit}}}}},
                             json.loads(env_lim["OPENCODE_CONFIG_CONTENT"]))
            self.assertNotIn("OPENCODE_CONFIG_CONTENT", rc.build_cli_env(root, "opencode", "volcengine/GLM5.3-Flash", None))
            env_other = self._env("codex", root)
            self.assertNotIn("XDG_CONFIG_HOME", env_other)
            self.assertNotIn("XDG_DATA_HOME", env_other)
        finally:
            shutil.rmtree(root, ignore_errors=True)


class ImmutableRunLayoutTest(unittest.TestCase):
    """稳定 case 命令只是索引；每轮证据都在新 run-id 目录且不覆盖。"""

    def setUp(self) -> None:
        self.root = Path(tempfile.mkdtemp())

    def tearDown(self) -> None:
        shutil.rmtree(self.root, ignore_errors=True)

    def test_active_then_latest_resolves_the_same_immutable_run(self) -> None:
        first, first_id = rc.run_layout.create_run(self.root, "case-a", "run-001")
        (first / "evidence.txt").write_text("first", encoding="utf-8")
        resolved, rid = rc.run_layout.resolve_run(self.root, "case-a")
        self.assertEqual((resolved, rid), (first, first_id))

        rc.run_layout.publish_latest(self.root, "case-a", first_id, "finished")
        self.assertFalse((self.root / "case-a" / "active.json").exists())
        self.assertEqual(rc.run_layout.resolve_run(self.root, "case-a"), (first, first_id))

        second, second_id = rc.run_layout.create_run(self.root, "case-a", "run-002")
        self.assertNotEqual(first, second)
        self.assertTrue((first / "evidence.txt").is_file(), "新 run 覆盖了历史证据")
        self.assertEqual(rc.run_layout.resolve_run(self.root, "case-a"), (second, second_id))



class SourceTransactionTest(unittest.TestCase):
    """Coding 在真实工作区运行，但跑前脏状态必须逐字节恢复。"""

    def setUp(self) -> None:
        self.root = Path(tempfile.mkdtemp())
        self.source = self.root / "01-Product"
        self.source.mkdir()
        self._git("init")
        self._git("config", "user.email", "story-test@example.invalid")
        self._git("config", "user.name", "Story Test")
        self._git("config", "core.autocrlf", "false")
        (self.source / "tracked.txt").write_bytes(b"base\r\n")
        (self.source / "kept.txt").write_bytes(b"kept\n")
        self._git("add", ".")
        self._git("commit", "-m", "baseline")
        self.original_root = rc.REPO_ROOT
        self.original_dirs = rc.SOURCE_DIRS
        rc.REPO_ROOT = self.root
        rc.SOURCE_DIRS = ("01-Product",)
        self.out = self.root / "output" / "run"
        self.out.mkdir(parents=True)

    def tearDown(self) -> None:
        rc.REPO_ROOT = self.original_root
        rc.SOURCE_DIRS = self.original_dirs
        shutil.rmtree(self.root, ignore_errors=True)

    def _git(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run(["git", *args], cwd=self.root, check=True,
                              capture_output=True, text=False)

    def test_success_archives_real_diff_and_restores_index_worktree_and_untracked(self) -> None:
        tracked = self.source / "tracked.txt"
        tracked.write_bytes(b"user staged\r\n")
        self._git("add", "01-Product/tracked.txt")
        tracked.write_bytes(b"user unstaged\x00bytes")
        untracked = self.source / "personal.bin"
        untracked.write_bytes(b"personal\x00data")
        before = rc.source_state_fingerprint()
        before_status = self._git("status", "--porcelain=v1", "-z", "--",
                                  "01-Product").stdout

        manifest = rc.begin_source_transaction(self.out)
        self.assertEqual(manifest["status"], "baseline_ready")
        self.assertEqual(tracked.read_bytes(), b"base\r\n")
        self.assertFalse(untracked.exists())
        self.assertEqual(self._git("status", "--porcelain=v1", "-z", "--",
                                   "01-Product").stdout, b"")

        tracked.write_bytes(b"coding result\n")
        created = self.source / "created.ets"
        created.write_text("export const changed = true;\n", encoding="utf-8")
        self._git("add", "01-Product/created.ets")  # 即使被测 CLI 误暂存也要恢复
        evidence = rc.archive_source_evidence(self.out)
        self.assertIn("01-Product/tracked.txt", evidence["changed_paths"])
        self.assertIn("01-Product/created.ets", evidence["changed_paths"])
        self.assertTrue((self.out / rc.SOURCE_TRANSACTION_DIR / evidence["patch"]).is_file())

        restored = rc.restore_source_transaction(self.out)
        self.assertEqual(restored["status"], "restored")
        self.assertEqual(rc.source_state_fingerprint(), before)
        self.assertEqual(tracked.read_bytes(), b"user unstaged\x00bytes")
        self.assertEqual(untracked.read_bytes(), b"personal\x00data")
        self.assertFalse(created.exists(), "本轮 Coding 新建文件未被删除")
        self.assertEqual(self._git("status", "--porcelain=v1", "-z", "--",
                                   "01-Product").stdout, before_status)

    def test_restore_failure_is_an_explicit_terminal_condition(self) -> None:
        (self.source / "tracked.txt").write_text("user change", encoding="utf-8")
        rc.begin_source_transaction(self.out)
        snapshot = (self.out / rc.SOURCE_TRANSACTION_DIR / "pre-run" / "tracked"
                    / "01-Product" / "tracked.txt")
        snapshot.unlink()
        (self.source / "tracked.txt").write_text("coding", encoding="utf-8")
        restored = rc.restore_source_transaction(self.out)
        self.assertEqual(restored["status"], "source_restore_failed")
        state = rc.settle_terminal_source(self.out, {"status": "stopped"})
        self.assertEqual(state["status"], "source_restore_failed")
        self.assertIn("recovery", restored)



class EndAtTest(unittest.TestCase):
    """end_at：本轮终点。一个真源（Case 的 end_at），命令行只作一次性覆盖，写法同一套。"""


    def test_the_four_kinds_and_their_phase_rule(self) -> None:
        for value, want in (({"kind": "story", "delivery": "submitted"}, {"kind": "story", "delivery": "submitted"}),
                            ("story", {"kind": "story", "delivery": "local"}),
                            ("story:submitted", {"kind": "story", "delivery": "submitted"}),
                            ("blueprint", {"kind": "blueprint"}),
                            ("design_handoff", {"kind": "design_handoff"}),
                            ({"kind": "phase", "phase": "plan"}, {"kind": "phase", "phase": "plan"}),
                            ("phase:coding", {"kind": "phase", "phase": "coding"})):
            with self.subTest(value=value):
                self.assertEqual(want, rc.resolve_end_at({"id": "c", "end_at": value}))
        for bad in ({"kind": "phase"}, {"kind": "story", "delivery": "local", "phase": "plan"}, {"kind": "spec"},
                    {"kind": "story"}, {"kind": "story", "delivery": "sent"}, {"kind": "blueprint", "delivery": "local"},
                    {"kind": "phase", "phase": "plan", "extra": 1}, "phase:codeing"):
            with self.subTest(bad=bad), self.assertRaises(SystemExit):
                rc.resolve_end_at({"id": "c", "end_at": bad})
        self.assertEqual({"kind": "blueprint"}, rc.resolve_end_at({"id": "c", "end_at": {"kind": "story", "delivery": "submitted"}}, "blueprint"))
        with self.assertRaises(SystemExit) as ctx:
            rc.resolve_end_at({"id": "c", "end_phase": "spec"})
        self.assertIn("end_at", str(ctx.exception))
        with self.assertRaises(SystemExit):
            rc.resolve_end_at({"id": "c"})

    def test_phase_state_follows_the_native_facts(self) -> None:
        """**分支消费**：原生事实 → 阶段结论（真实原生判定见 test_blueprint_case_closure）。"""
        done = {"summary": True, "closure": True, "verdict": "PASS"}
        cases = [
            ({"kind": "executed", "completion": {**done, "summary": False}}, "open", "身份相符"),
            ({"kind": "executed", "completion": {**done, "closure": False}}, "open", "正式收口"),
            ({"kind": "executed", "completion": {**done, "verdict": "FAIL"}}, "open", "质量结论是 FAIL"),
            ({"kind": "executed", "completion": done, "freshness": {"verdict": "stale", "changed_paths": ["a"]}}, "open", "不再新鲜"),
            ({"kind": "executed", "completion": done}, "closed", None),
            ({"kind": "executed", "completion": done, "freshness": {"verdict": "fresh"}}, "closed", None),
            ({"kind": "satisfied", "unsatisfied": [], "issues": []}, "reused", None),
            ({"kind": "satisfied", "unsatisfied": ["x"], "issues": []}, "open", "没有承接证据"),
            ({"kind": "satisfied", "unsatisfied": [], "issues": ["x: input binding stale"]}, "open", "input binding stale"),
            ({"kind": "not_applicable"}, "not_applicable", None),
            ({"kind": "not_in_scope"}, "not_in_scope", None),
        ]
        for native, state, why in cases:
            with self.subTest(native=native):
                got, missing = end_target.phase_state("spec", native)
                self.assertEqual(state, got)
                if why:
                    self.assertIn(why, "；".join(missing))


class PhaseResultModelTest(unittest.TestCase):
    """phase 结果是不可变事实；case stop 只聚合，不覆盖它。"""

    def setUp(self) -> None:
        self.root = Path(tempfile.mkdtemp())
        self.original = rc.REPO_ROOT
        rc.REPO_ROOT = self.root
        self.feature = "AR90099"
        self.feature_root = self.root / rc.FEATURES_DIR / self.feature

    def tearDown(self) -> None:
        rc.REPO_ROOT = self.original
        shutil.rmtree(self.root, ignore_errors=True)

    def _closed_phase(self, phase: str, artifact_name: str) -> None:
        phase_root = self.feature_root / phase
        reports = phase_root / "reports"
        reports.mkdir(parents=True)
        (phase_root / artifact_name).write_text(phase, encoding="utf-8")
        (reports / "trace.json").write_text("{}", encoding="utf-8")
        (reports / "verifier.report.md").write_text("PASS", encoding="utf-8")
        (reports / "summary.json").write_text(
            json.dumps({"verdict": "PASS", "receipt_status": "passed",
                        "closure_status": "closed"}), encoding="utf-8")
        (phase_root / "phase-completion-receipt.md").write_text("ok", encoding="utf-8")

    def facts(self, state: str = "closed", missing: list | None = None, phases=("plan",)) -> dict:
        return {"responsible_phases": list(phases), "units": [{
            "change_unit_id": "cu1", "feature_id": "cu-x", "feature_path": "doc/features/bp/cu1", "design": "constructable",
            "phases": {p: {"state": state, "missing": missing or [],
                           "native": {"kind": "executed", "completion": {"summary": True, "closure": state == "closed"}}}
                       for p in phases}}]}


    def test_plan_execution_and_formal_closure_statuses(self) -> None:
        """阶段已完成时，执行已完成与正式闭环（closed / open 及缺失项）分别记录。"""
        self.feature_root = self.root / "doc" / "features" / "bp" / "cu1"
        self._closed_phase("plan", "plan.md")
        closed_res = rc.build_phase_results(self.feature, "plan", {"harness_plan@cu1": "pass"}, self.facts())
        self.assertEqual(("completed", "closed", {"harness_plan@cu1": "pass"}),
                         (closed_res["plan@cu1"]["execution_status"], closed_res["plan@cu1"]["closure_status"],
                          closed_res["plan@cu1"]["gates"]))

        open_res = rc.build_phase_results(self.feature, "plan", {"harness_plan@cu1": "pass"},
                                          self.facts("open", ["formal closure 未完成"]))
        self.assertEqual(("completed", "open"), (open_res["plan@cu1"]["execution_status"], open_res["plan@cu1"]["closure_status"]))
        self.assertIn("formal closure", open_res["plan@cu1"]["closure_missing"][0])

    def test_published_phase_result_is_write_once(self) -> None:
        out = self.root / "out"
        original = {"plan": {"phase": "plan", "execution_status": "pass"}}
        rc.publish_phase_results(out, original)
        rc.publish_phase_results(out, original)  # 相同内容可重入
        with self.assertRaises(RuntimeError):
            rc.publish_phase_results(
                out, {"plan": {"phase": "plan", "execution_status": "fail"}})



class ResumeFromPhaseTest(unittest.TestCase):
    """任意阶段 start / 任意阶段 stop。

    story+spec 跑一趟要 40 分钟。要观测 plan 就重跑一遍上游，是把最贵的部分白烧一次；
    而上一轮的产物还在、闭环凭证齐全，它本来就是 plan 的合法输入。

    这里守的是续跑最容易被搞砸的三处：历史迁移、前置校验、prompt。
    """

    def test_resume_preconditions_and_no_history_wipe(self) -> None:
        """续跑不迁走输入历史、要求前序阶段已闭环，且默认从 story 起步。"""
        self.assertEqual(rc.resolve_start_phase({}), "story")
        self.assertEqual(rc.resolve_start_phase({"ar": "AR90003"}), "story")
        self.assertFalse(rc.should_migrate_feature_history("plan"))
        self.assertFalse(rc.should_migrate_feature_history("coding"))
        self.assertTrue(rc.should_migrate_feature_history("story"))
        self.assertEqual(rc.phase_before("plan"), "spec")
        self.assertEqual(rc.phase_before("coding"), "plan")
        self.assertIsNone(rc.phase_before("story"), "从头跑没有前序阶段可校验")

    def test_resume_prompt_does_not_restart_the_pipeline(self) -> None:
        """续跑 prompt 只带续跑阶段与对象，不复发 `/story init`。"""
        prompt = rc.resume_prompt("AR90003", "plan", {"kind": "phase", "phase": "plan"}, ["cu1"])
        self.assertNotIn("/story init", prompt)
        self.assertIn("plan", prompt)
        self.assertIn("AR90003", prompt)
        self.assertIn("cu1", prompt)


class GateReplyRoutingTest(unittest.TestCase):
    """续话路由按**卡在哪一层**分流。"""

    def test_continuation_reply_routes_before_and_after_delivery(self) -> None:
        """未交付或仅到 story 时走统一门禁回话常量；交付后分流到设计准备或指名施工单位与阶段。"""
        self.assertEqual(rc.GATE_REPLY, rc.continuation_reply("AR90003", story_done=False, facts={"end_at": "phase:plan"}))
        self.assertEqual(rc.GATE_REPLY, rc.continuation_reply("AR90003", story_done=True, facts={"end_at": "story"}))
        handoff = rc.continuation_reply("AR90003", story_done=True, facts={"end_at": "phase:plan", "units": []})
        self.assertNotEqual(rc.GATE_REPLY, handoff)
        self.assertTrue(bool(handoff.strip()))
        reply = rc.continuation_reply("AR90003", story_done=True, facts={"end_at": "phase:plan", "units": [
            {"change_unit_id": "cu1", "phases": {"spec": {"state": "closed", "missing": []},
                                                 "plan": {"state": "open", "missing": ["完成回执"]}}}]})
        self.assertNotEqual(rc.GATE_REPLY, reply)
        self.assertIn("cu1", reply)
        self.assertIn("plan", reply)





class HumanReplyTest(unittest.TestCase):
    """交互模式：真人回话的投递、取用与「取走即消失」。

    为什么需要这条通道：自动模式替人给出的永远是同一句「按你推荐的走」，
    它只模拟得了**全自动用户**这一种人。关卡呈现质量、用户口述新诉求、
    拆分讨论这些行为在自动模式下结构上就测不到——曾为了测「用户要求拆分」
    把答案预塞进初始 prompt，逼出来的是记忆衰减，与真实交互无关。

    这些点坏了都是静默的：回话没被取走 → 驱动器一直等；取了不删 → 同一句话
    被反复送进被测会话；上一轮的残留没清 → 新一轮开局就被一句陈年回话推着走。
    """

    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp())

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _queue(self, text: str) -> None:
        (self.tmp / rc.REPLY_FILE).write_text(
            json.dumps({"text": text, "at": "2026-08-15T20:00:00"}, ensure_ascii=False),
            encoding="utf-8")

    def test_reply_queue_pop_half_written_and_interactive_default(self) -> None:
        """回复取一次即删，空队列/半写/空白不触发回复，interactive 缺省为关。"""
        self.assertIsNone(rc.pop_pending_reply(self.tmp))
        (self.tmp / rc.REPLY_FILE).write_text('{"text": "本次先做', encoding="utf-8")
        self.assertIsNone(rc.pop_pending_reply(self.tmp))
        self._queue("   ")
        self.assertIsNone(rc.pop_pending_reply(self.tmp))
        self._queue("本次先做挂失申请流程，其余留给后续单据")
        self.assertEqual(rc.pop_pending_reply(self.tmp), "本次先做挂失申请流程，其余留给后续单据")
        self.assertIsNone(rc.pop_pending_reply(self.tmp), "回话被取走后仍然存在")
        self.assertFalse((self.tmp / rc.REPLY_FILE).exists())
        self.assertFalse(rc.is_interactive({}))
        self.assertFalse(rc.is_interactive({"id": "x", "ar": "AR-FIXTURE"}))
        self.assertTrue(rc.is_interactive({"interactive": True}))

    @staticmethod
    def _bounded_wait_sleep(limit: int = 5):
        calls = 0

        def _sleep(_sec: float) -> None:
            nonlocal calls
            calls += 1
            if calls > limit:
                raise RuntimeError(f"wait_for_human_reply 超过 {limit} 次轮询仍未退出（防止收工合同变化导致无限等待）")

        return _sleep


    def test_waiting_publishes_the_model_words_for_the_poller(self) -> None:
        """状态要能被轮询看到，且**带上模型说了什么**与完整来源元数据；技术提示单走 synthetic_notice。

        此前宿主只拿得到「它停了」，原话得自己去 events.jsonl 尾部捞——
        一轮观测因此变成两轮。
        """
        feed = observe.LiveFeed(self.tmp / "live.jsonl")
        runlog = observe.RunLog(self.tmp / "runlog.md")
        state: dict = {"run_id": "run-wait-2", "checkpoint_stage": "initial", "closure": {"target_closed": True}}
        (self.tmp / rc.CONCLUDE_FILE).write_text(
            json.dumps({"reason": "x", "run_id": "run-wait-2", "segment": "initial", "turn": 1}),
            encoding="utf-8")
        with unittest.mock.patch.object(rc.time, "sleep", side_effect=self._bounded_wait_sleep()):
            got = rc.wait_for_human_reply(self.tmp, feed, runlog, state, turn=1,
                                          prompt="术语我列好了，请确认",
                                          synthetic_notice="等待技术复核")
        runlog.close()
        self.assertIsNone(got)
        self.assertFalse((self.tmp / rc.CONCLUDE_FILE).exists())
        state = rc.read_state(self.tmp)
        self.assertEqual(state.get("status"), "awaiting_reply")
        self.assertEqual(state.get("awaiting_prompt"), "术语我列好了，请确认")
        self.assertTrue(state.get("awaiting_prompt_complete"))
        self.assertEqual(state.get("awaiting_prompt_source"), "cli_text_events")
        self.assertEqual(state.get("awaiting_synthetic_notice"), "等待技术复核")



    def test_a_queued_reply_ends_the_wait(self) -> None:
        feed = observe.LiveFeed(self.tmp / "live.jsonl")
        runlog = observe.RunLog(self.tmp / "runlog.md")
        self._queue("按端侧特性切开，本单先做第一份")
        got = rc.wait_for_human_reply(self.tmp, feed, runlog, {}, turn=1)
        runlog.close()
        self.assertEqual(got, "按端侧特性切开，本单先做第一份")
        self.assertEqual(rc.read_state(self.tmp).get("status"), "running")


class PhaseSlotTest(unittest.TestCase):
    """全局阶段槽的快照/还原。

    `.current-phase.json` 是 framework 的**全局单槽**，观测者会话与被测模型共用。
    被测模型跑 /spec 会写它；观测者会话的 Stop hook 会读它并盖上观测者自己的
    session_id，于是把被测模型的阶段误判成观测者的未闭环阶段、反复拦截。
    framework 是只读 vendored 目录，改不了那个 hook，只能由 harness 善后。

    TEST.md 承诺了「运行前快照，终态还原」，但驱动器里一直没实现——
    实测被拦过一次才发现。这组断言把它钉住。
    """

    def setUp(self) -> None:
        self.root = Path(tempfile.mkdtemp())
        self.original = rc.REPO_ROOT
        rc.REPO_ROOT = self.root
        self.slot = self.root / rc.PHASE_SLOT
        self.slot.parent.mkdir(parents=True)

    def tearDown(self) -> None:
        rc.REPO_ROOT = self.original
        shutil.rmtree(self.root, ignore_errors=True)


    def test_pre_existing_slot_is_restored_verbatim(self) -> None:
        """未变化的缺席/已存在槽不删不写；跑之前就有的槽若被改动要一字不差地还回去。"""
        absent_snap = rc.snapshot_phase_slot()
        self.assertIsNone(absent_snap)
        self.assertEqual(rc.restore_phase_slot(absent_snap), "absent")
        self.assertFalse(self.slot.exists())

        self.slot.write_text('{"phase":"spec","feature":"AR90001"}', encoding="utf-8")
        snap = rc.snapshot_phase_slot()
        self.assertEqual(rc.restore_phase_slot(snap), "unchanged")
        self.assertEqual(self.slot.read_text(encoding="utf-8"),
                         '{"phase":"spec","feature":"AR90001"}')

        self.slot.write_text('{"phase":"ut","feature":"AR90003"}', encoding="utf-8")
        self.assertEqual(rc.restore_phase_slot(snap), "restored")
        self.assertEqual(self.slot.read_text(encoding="utf-8"),
                         '{"phase":"spec","feature":"AR90001"}')


class GateScopeTest(unittest.TestCase):
    """门禁执行本身的事实留痕（门禁按原生完成事实选，见 test_driver_deadlock）。

    实测教训：终点为 ut 时驱动器为 plan/coding/review/ut 四个从未执行过的阶段
    跑了 harness，13 秒内连产四份 FAIL summary，并把 framework 的全局阶段槽写成 ut，
    反过来拦住观测者会话的 Stop hook。

    跑一个没有产物的阶段，得到的 FAIL 不含任何信息——它只说明"没跑过"，而这件事
    我们本来就知道。
    """

    def test_gate_launch_exception_is_a_diagnostic_not_a_silent_crash(self) -> None:
        root = Path(tempfile.mkdtemp())
        try:
            log = root / "gate.log"
            completed, diagnosis = rc._run_logged_gate(
                [str(root / "definitely-not-an-executable")], cwd=root, log_path=log)
            self.assertIsNone(completed)
            self.assertIn("exception", diagnosis)
            self.assertIsNone(diagnosis["returncode"])
            self.assertTrue(log.is_file())
        finally:
            shutil.rmtree(root, ignore_errors=True)


class EndPhaseTest(unittest.TestCase):
    """end_phase：跑到哪个阶段为止。

    加它是因为 harness 原来只驱动到 spec——三份产物一齐备就 break，
    后面的 plan/coding/review/ut 无从驱动。**缺省必须是 spec**：既有用例一个字没改，
    行为要与从前逐字节一致，否则这次改造本身就成了变量。
    """


    def test_story_runner_passes_zero_timeouts_explicitly(self) -> None:
        """`clis.json` 的全局默认仍是有限时限时，story 驱动经真实 foreground + CliRegistry 显式传递 0 时限。"""
        clis_json = REPO_ROOT / "tools" / "cli" / "config" / "clis.json"
        defaults = json.loads(clis_json.read_text(encoding="utf-8"))["defaults"]["timeout"]
        if defaults.get("soft_sec", 0) <= 0 and defaults.get("hard_sec", 0) <= 0:
            self.skipTest("全局默认已是无限制，这条守卫无对象")
        from tools.cli.models import EventPage, RunHandle  # noqa: PLC0415
        from tools.cli.registry import CliRegistry  # noqa: PLC0415

        captured: list = []

        class FakeClient:
            def __init__(self, *a, **k) -> None:
                pass

            def start(self, request):
                captured.append(request)
                return RunHandle(run_id="r-zero", status="running")

            def poll(self, run_id, **k):
                return EventPage(run_id=run_id, cursor=0, next_cursor=0, has_more=False, events=[],
                                 run={"status": "succeeded", "session_id": "s-zero"})

            def stop(self, *a, **k) -> None:
                pass

        with tempfile.TemporaryDirectory(prefix="harness-zero-") as td:
            root = Path(td)
            target = root / "target"
            out_root = root / "out"
            target.mkdir(parents=True)
            out_root.mkdir(parents=True)
            closure = {"end_at": "story:local", "target_closed": True, "target_complete": True,
                       "target_missing": [], "responsible_phases": [], "units": []}
            with mock.patch.object(rc, "OUT_ROOT", out_root), \
                    mock.patch.object(rc, "TARGET", target), \
                    mock.patch.object(rc, "REPO_ROOT", target), \
                    mock.patch.object(rc, "CliClient", FakeClient), \
                    mock.patch.object(rc, "_load_case_definition", return_value=(
                        {"id": "c-zero", "ar": "AR-ZERO", "prompt": "测试无时限",
                         "start_phase": "story", "end_at": "story"},
                        root / "case.yaml", "AR-ZERO")), \
                    mock.patch.object(rc, "select_cli", return_value={
                        "id": "opencode-test", "name": "opencode", "model": "test-model", "profile": "build"}), \
                    mock.patch.object(rc, "migrate_feature_history", return_value={"status": "none"}), \
                    mock.patch.object(rc, "seed_case_workspace", return_value=[]), \
                    mock.patch.object(rc, "cli_version", return_value={"value": "test", "why": None}), \
                    mock.patch.object(rc, "snapshot_phase_slot", return_value=None), \
                    mock.patch.object(rc, "restore_phase_slot", return_value="absent"), \
                    mock.patch.object(rc, "publish_closure", return_value=closure), \
                    mock.patch.object(rc, "closure_facts", return_value=closure), \
                    mock.patch.object(rc, "pop_conclude_request", return_value={"reason": "done", "segment": "initial", "turn": 1}), \
                    mock.patch.object(rc, "run_gates", return_value={"story_build_check": "pass"}), \
                    redirect_stdout(io.StringIO()), \
                    mock.patch("sys.stderr"):
                code = rc.foreground("c-zero", prepared=False)
            self.assertEqual(0, code)
            self.assertEqual(1, len(captured))
            req = captured[0]
            self.assertEqual((0, 0), (req.soft_timeout_sec, req.hard_timeout_sec))
            resolved = CliRegistry(clis_json).build(req, check_executable=False)
            self.assertEqual((0.0, 0.0), (resolved.soft_timeout_sec, resolved.hard_timeout_sec))
            self.assertTrue(resolved.argv)
            self.assertIn("test-model", resolved.argv)

    def test_source_reset_scope_is_enumerated_not_inferred(self) -> None:
        """源码复位范围必须是**列举**的。

        写成「除 doc/test 之外」那种反向规则，一旦仓库多出一个顶层目录就会被卷进去删——
        而被测件（doc/extensions）与 harness 自己（test）都在仓库里。
        漏列一个目录只是少复位一处，多算一个目录是删掉被测对象。
        """
        for forbidden in ("doc", "test", "framework", "tools", "output", ""):
            self.assertNotIn(forbidden, rc.SOURCE_DIRS)
        self.assertTrue(all(d[:2].isdigit() for d in rc.SOURCE_DIRS),
                         f"源码目录应是 NN-Name 形态：{rc.SOURCE_DIRS}")



if __name__ == "__main__":
    unittest.main()
