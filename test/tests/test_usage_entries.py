"""使用记录的入口接线（S06 全 Node `story-cli.mjs` + `usage.mjs`）：正常产品入口被执行就采集，不手工往运行态里垫起点。"""
from __future__ import annotations

import _winapi
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from ext_workspace import DEV_EXT, DEV_EXT_ROOT, link_framework
from design_fixture import framework_under_test, install_blueprint, write_gaps

CORE = DEV_EXT / "base" / "skills" / "story" / "scripts" / "core"
ACCESS = DEV_EXT / "base" / "hooks" / "shared" / "framework-access.mjs"
CLI = CORE / "story-cli.mjs"
USAGE = CORE / "usage.mjs"
REPO = Path(__file__).resolve().parents[2]
DEMO = REPO / "demo"
NOTES = (
    "## 当前依据\n依据当前材料与蓝图。\n\n"
    "## 变化与影响\n本轮无业务变更。\n\n"
    "## 决定与修订\n无新增修订。\n\n"
    "## 不变项与理由\n\n| 不变项 | 理由 |\n|---|---|\n| 原已定规则 | 仍适用 |\n\n"
    "## 核对与剩余\n已核。\n"
)


def usage(root: Path) -> dict:
    return json.loads((root / "doc" / "usage.json").read_text(encoding="utf-8"))


class StoryCommandsRecordUse(unittest.TestCase):
    FEATURE = "LOCAL90081"

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name) / "proj"
        link_framework(self.root)
        self.feature_root = self.root / "doc" / "features" / self.FEATURE
        self.src = self.feature_root / "AR" / "story-src"
        self.updates = self.src / "updates"
        inbox = self.feature_root / "inbox" / "RR"
        inbox.mkdir(parents=True, exist_ok=True)
        (inbox / "prd.md").write_text("# 产品需求\n\n初始需求正文。\n", encoding="utf-8")
        (self.feature_root / "inbox" / ".classify.json").write_text('{"RR/prd.md":"RR"}', encoding="utf-8")
        # status 只读不建使用记录
        st0 = self.cli("status", "--json")
        self.assertEqual(0, st0.returncode, st0.stderr)
        self.assertFalse((self.root / "doc" / "usage.json").exists())
        # next 首次实际进入 S1 开始记录 story begin
        nxt = self.cli("next", "--json")
        self.assertEqual(0, nxt.returncode, nxt.stderr)
        imp = self.cli("import", "--json")
        self.assertEqual(0, imp.returncode, imp.stderr)
        write_gaps(self.src)
        q = json.loads(self.cli("next", "--json").stdout)
        if q.get("question") and q.get("basis"):
            dec = self.cli("decide", "--id", q["question"], "--basis", q["basis"], "--choice", "confirm_scope", "--reply", "ok")
            self.assertEqual(0, dec.returncode, dec.stdout + dec.stderr)
        install_blueprint(self.root, self.FEATURE, ACCESS)

    def cli(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            ["node", str(CLI), *args, "--feature", self.FEATURE, "--project-root", str(self.root)],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120,
        )

    def node(self) -> dict:
        stamp = (self.feature_root / ".usage-id").read_text(encoding="utf-8").strip()
        return usage(self.root)["requirements"][f"{self.FEATURE}-{stamp}"]

    def state(self) -> dict:
        p = self.root / "doc" / "features" / ".usage-state.json"
        return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}

    def record(self, rid: str) -> dict:
        return json.loads((self.updates / rid / "record.json").read_text(encoding="utf-8"))

    def test_next_begins_story_and_preserves_single_identity(self) -> None:
        node = self.node()
        self.assertEqual((None, None), (node["agent"], node["model"]))
        self.assertEqual({"ext", "fw", "agent", "model", "steps"}, set(node))
        self.assertEqual(1, len(usage(self.root)["requirements"]))

    def _confirm_inputs(self) -> dict:
        inp = json.loads(self.cli("update", "--action", "inputs", "--json").stdout)
        self.assertTrue(inp.get("ok"), inp)
        q = inp.get("question")
        if q:
            dec = self.cli("decide", "--id", q["id"], "--basis", q["basis"], "--choice", "confirm_scope", "--reply", "ok")
            self.assertEqual(0, dec.returncode, dec.stdout + dec.stderr)
        return inp

    def test_an_update_round_runs_from_inputs_begin_to_closing(self) -> None:
        inp = json.loads(self.cli("update", "--action", "inputs", "--json").stdout)
        self.assertTrue(inp["ok"], inp)
        stash = next(iter(self.state().values()))["starts"]["story update"]
        q = inp.get("question")
        if q:
            dec = self.cli("decide", "--id", q["id"], "--basis", q["basis"], "--choice", "confirm_scope", "--reply", "ok")
            self.assertEqual(0, dec.returncode, dec.stdout + dec.stderr)
        prep = json.loads(self.cli("update", "--action", "prepare", "--result", "materials", "--json").stdout)
        self.assertTrue(prep["ok"], prep)
        rid = prep["update"]
        rec = self.record(rid)
        self.assertEqual(stash, rec["started_at"])
        self.assertLessEqual(rec["started_at"][:19], rec["opened_at"][:19])
        self.assertFalse(any("story update" in (s.get("starts") or {}) for s in self.state().values()))
        self.assertNotIn("story update", self.node()["steps"])

        (self.updates / rid / "update-notes.md").write_text(NOTES, encoding="utf-8")
        closed = json.loads(self.cli("update", "--action", "close", "--json").stdout)
        self.assertEqual((True, "closed"), (closed.get("ok"), closed.get("status")), closed)
        row = self.node()["steps"]["story update"]
        self.assertEqual(1, row["rounds"])
        self.assertIsInstance(row["spent"], int)

        before = (self.root / "doc" / "usage.json").read_bytes()
        st = json.loads(self.cli("update", "--action", "status", "--json").stdout)
        self.assertTrue(st["ok"])
        self.assertEqual(before, (self.root / "doc" / "usage.json").read_bytes())

    def test_a_round_without_begin_counts_but_has_no_time(self) -> None:
        # 完成 inputs->decide 后模拟 record 缺失 started_at，再收口仅计轮数不编造耗时
        self._confirm_inputs()
        self.state_path = self.root / "doc" / "features" / ".usage-state.json"
        if self.state_path.exists():
            self.state_path.unlink()
        prep = json.loads(self.cli("update", "--action", "prepare", "--result", "materials", "--json").stdout)
        self.assertTrue(prep.get("ok"), prep)
        rid = prep["update"]
        self.state_path = self.root / "doc" / "features" / ".usage-state.json"
        rec = self.record(rid)
        rec.pop("started_at", None)
        (self.updates / rid / "record.json").write_text(json.dumps(rec), encoding="utf-8")
        (self.updates / rid / "update-notes.md").write_text(NOTES, encoding="utf-8")
        closed = json.loads(self.cli("update", "--action", "close", "--json").stdout)
        self.assertTrue(closed["ok"], closed)
        self.assertEqual({"rounds": 1}, self.node()["steps"]["story update"])

    def test_restore_and_broken_record_leave_usage_uncompleted(self) -> None:
        self._confirm_inputs()
        prep = json.loads(self.cli("update", "--action", "prepare", "--result", "materials", "--json").stdout)
        self.assertTrue(prep["ok"], prep)
        restored = json.loads(self.cli("update", "--action", "restore", "--json").stdout)
        self.assertEqual("restored", restored["status"])
        self.assertNotIn("story update", self.node()["steps"])
        record_file = self.root / "doc" / "usage.json"
        record_file.write_text("{ 坏了", encoding="utf-8")
        self._confirm_inputs()
        out = json.loads(self.cli("update", "--action", "prepare", "--result", "materials", "--json").stdout)
        self.assertTrue(out.get("ok"), out)
        self.assertTrue(out.get("update"))
        self.assertTrue(any("不是合法 JSON" in e for e in out.get("usage_errors", [])), out)
        self.assertEqual("{ 坏了", record_file.read_text(encoding="utf-8"))


def demo_toolchain() -> dict | None:
    try:
        return json.loads((DEMO / "framework.local.json").read_text(encoding="utf-8")).get("toolchain")
    except (OSError, ValueError):
        return None


@unittest.skipUnless((DEMO / "framework" / "harness" / "node_modules" / "ts-node").is_dir(), "没有 demo harness 依赖")
@unittest.skipUnless(demo_toolchain(), "demo/framework.local.json 没配 DevEco 工具链：coding 等阶段过不了 harness 前置")
class TheRealHarnessRecordsUse(unittest.TestCase):
    FEATURE = "AR90123"

    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = tempfile.TemporaryDirectory()
        root = cls.root = Path(cls._tmp.name) / "proj"
        source = framework_under_test()
        shutil.copytree(source, root / "framework", ignore=shutil.ignore_patterns("node_modules", "state", "reports"))
        _winapi.CreateJunction(str((source / "harness" / "node_modules").resolve()),
                               str(root / "framework" / "harness" / "node_modules"))
        shutil.copy2(DEMO / "framework.config.json", root / "framework.config.json")
        for name in (".agents", ".cac", ".claude", ".codex", ".cursor", ".opencode"):
            shutil.copytree(DEMO / name, root / name)
        for name in ("AGENTS.md", "CLAUDE.md"):
            shutil.copy2(DEMO / name, root / name)
        shutil.copytree(DEV_EXT_ROOT, root / "doc" / "extensions")
        (root / "framework.local.json").write_text(json.dumps({
            "schema_version": "1.0", "agent_adapter": "opencode", "toolchain": demo_toolchain()}), encoding="utf-8")
        cls.fr = root / "doc" / "features" / cls.FEATURE
        cls.fr.mkdir(parents=True)

    @classmethod
    def tearDownClass(cls) -> None:
        shutil.rmtree(cls.root / "framework" / "harness" / "node_modules", ignore_errors=True)
        cls._tmp.cleanup()

    def harness(self, phase: str) -> subprocess.CompletedProcess:
        return subprocess.run(["node", "node_modules/ts-node/dist/bin.js", "--transpile-only", "harness-runner.ts",
                               "--phase", phase, "--feature", self.FEATURE], cwd=self.root / "framework" / "harness",
                              capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=600)

    def test_a_harness_check_is_not_the_start_of_work(self) -> None:
        proc = self.harness("coding")
        self.assertEqual(1, proc.returncode, proc.stdout[-800:] + proc.stderr[-800:])
        self.assertIn("execution_scope_frozen", proc.stderr)
        self.assertFalse((self.fr / "coding" / "reports" / "script-report.json").exists())
        self.assertFalse((self.fr / ".usage-id").exists())
        self.assertFalse((self.root / "doc" / "features" / ".usage-state.json").exists())
        (self.fr / ".usage-input.json").write_text(json.dumps({"agent": "opencode", "model": "m1"}), encoding="utf-8")
        begun = subprocess.run(["node", str(USAGE), "--project-root", str(self.root), "--feature", self.FEATURE,
                                "--begin", "--step", "review"], capture_output=True, text=True, encoding="utf-8",
                               errors="replace", timeout=60)
        self.assertEqual(0, begun.returncode, begun.stdout + begun.stderr)
        stamp = (self.fr / ".usage-id").read_text(encoding="utf-8").strip()
        node = usage(self.root)["requirements"][f"{self.FEATURE}-{stamp}"]
        self.assertEqual(("opencode", "m1"), (node["agent"], node["model"]))
        self.assertFalse((self.fr / ".usage-input.json").exists())


if __name__ == "__main__":
    unittest.main()
