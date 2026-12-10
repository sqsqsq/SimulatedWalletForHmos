"""使用记录（core/usage.mjs）契约验证：身份件与复合键、完成态与累计耗时、版本与自报身份、两文件写入保护。

在隔离临时工程里放置 framework 树、原生 summary / evidence 与 Story 状态，通过 Node CLI（`usage.mjs`）调用，
不触碰维护仓的 doc/usage.json。阶段起止时刻由 `USAGE_NOW_ISO` 注入时钟或实机时间产生。
"""
from __future__ import annotations

import json
import os
import shutil
import stat
import subprocess
import tempfile
import threading
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from ext_workspace import DEV_EXT, link_framework
import design_kit  # noqa: E402

CORE = DEV_EXT / "base" / "skills" / "story" / "scripts" / "core"
ACCESS = DEV_EXT / "base" / "hooks" / "shared" / "framework-access.mjs"
USAGE = CORE / "usage.mjs"
PHASES = ("spec", "plan", "coding", "review", "ut", "testing")
T0 = datetime(2026, 10, 21, 8, 0, 0, tzinfo=timezone.utc)


def at(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def native(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


class UsageCase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name) / "proj"
        link_framework(self.root)
        self.record = self.root / "doc" / "usage.json"
        self.state_file = self.root / "doc" / "features" / ".usage-state.json"
        self.env = {**os.environ, "GIT_CEILING_DIRECTORIES": str(Path(self._tmp.name).resolve())}

    def fr(self, feature: str = "AR1") -> Path:
        path = self.root / "doc" / "features" / feature
        path.mkdir(parents=True, exist_ok=True)
        return path

    def _run_usage(self, *args: str, stdin_bytes: bytes | None = None,
                   when: datetime | None = None) -> subprocess.CompletedProcess:
        env = dict(self.env)
        if when is not None:
            env["USAGE_NOW_ISO"] = native(when)
        return subprocess.run(
            ["node", str(USAGE), *args],
            input=stdin_bytes,
            capture_output=True,
            timeout=60,
            env=env,
        )

    def _run_usage_text(self, *args: str, payload: dict | None = None,
                        when: datetime | None = None) -> subprocess.CompletedProcess:
        stdin_b = json.dumps(payload).encode("utf-8") if payload is not None else None
        raw = self._run_usage(*args, stdin_bytes=stdin_b, when=when)
        return subprocess.CompletedProcess(
            raw.args, raw.returncode,
            raw.stdout.decode("utf-8", "replace") if raw.stdout else "",
            raw.stderr.decode("utf-8", "replace") if raw.stderr else "",
        )

    def call(self, action: str, step: str | None = None, feature: str | None = "AR1",
             when: datetime | None = None) -> dict:
        if feature:
            self.fr(feature)
        proc = self._run_usage_text("--project-root", str(self.root),
                                    payload={"action": action, "step": step, "feature": feature},
                                    when=when)
        return json.loads(proc.stdout)

    def finalize(self, phase: str, feature: str = "AR1", when: datetime | None = None) -> subprocess.CompletedProcess:
        return self._run_usage_text("--project-root", str(self.root), "--feature", feature,
                                    "--finalize", "--phase", phase, when=when)

    def at_time(self, action: str, step: str | None = None, when: datetime = T0, feature: str = "AR1") -> dict:
        return self.call(action, step, feature=feature, when=when)

    def usage(self) -> dict:
        return json.loads(self.record.read_text(encoding="utf-8"))

    def key(self, feature: str = "AR1") -> str:
        return f"{feature}-{(self.fr(feature) / '.usage-id').read_text(encoding='utf-8').strip()}"

    def node(self, feature: str = "AR1") -> dict:
        return self.usage()["requirements"][self.key(feature)]

    def steps(self, feature: str = "AR1") -> dict:
        return self.node(feature)["steps"]

    def state(self) -> dict:
        return json.loads(self.state_file.read_text(encoding="utf-8")) if self.state_file.exists() else {}

    def story_start(self, feature: str = "AR1") -> object:
        return self.state().get(self.key(feature), {}).get("starts", {}).get("story", "absent")

    def reports(self, phase: str, feature: str = "AR1") -> Path:
        path = self.fr(feature) / phase / "reports"
        path.mkdir(parents=True, exist_ok=True)
        return path

    def trace(self, phase: str, when: datetime, feature: str = "AR1") -> None:
        (self.reports(phase, feature) / "trace.json").write_text(json.dumps(
            {"phase": phase, "started_at": native(when), "start_commit": "abc"}), encoding="utf-8")

    def close_phase(self, phase: str, when: datetime | None, feature: str = "AR1",
                    gate: str = "3.0.0:e88e81fec381") -> None:
        (self.reports(phase, feature) / "summary.json").write_text(json.dumps({
            "verdict": "PASS", "closure_status": "closed" if when else "open", "gate_fingerprint": gate,
            **({"closure_commit": {"schema_version": "1.0", "committed_at": native(when)}} if when else {})}), encoding="utf-8")
        if when:
            design_kit.write_native_evidence(self.root, feature, list(PHASES[:PHASES.index(phase) + 1]), ACCESS)

    def story_state(self, feature: str = "AR1", *, with_story: bool = False) -> None:
        src = self.fr(feature) / "AR" / "story-src"
        src.mkdir(parents=True, exist_ok=True)
        body: dict = {"schema": 1, "feature": feature}
        if with_story:
            body["story"] = {"registered_at": native(T0), "story_sha256": "a" * 64}
        (src / "state.json").write_text(json.dumps(body), encoding="utf-8")

    def update_record(self, rid: str, opened: datetime, closed: datetime | None = None,
                      status: str | None = None, feature: str = "AR1", begun: bool = True) -> None:
        folder = self.fr(feature) / "AR" / "story-src" / "updates" / rid
        folder.mkdir(parents=True, exist_ok=True)
        rec = {"id": rid, "opened_at": at(opened), **({"started_at": at(opened)} if begun else {}),
               "status": status or ("closed" if closed else "open")}
        if closed:
            rec["closed_at"] = at(closed)
        (folder / "record.json").write_text(json.dumps(rec), encoding="utf-8")

    def story_done(self, when: datetime, feature: str = "AR1") -> dict:
        self.fr(feature)
        code = (
            "import { pathToFileURL } from 'node:url';"
            "const u = await import(pathToFileURL(process.argv[2]).href);"
            "u.setClockForTests(() => process.env.USAGE_NOW_ISO);"
            "const out = u.afterCommand(process.argv[3], process.argv[4], 'story');"
            "process.stdout.write(JSON.stringify(out));"
        )
        proc = subprocess.run(
            ["node", "--input-type=module", "-e", code, "runner", str(USAGE), str(self.root), feature],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60,
            env={**self.env, "USAGE_NOW_ISO": native(when)},
        )
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        return json.loads(proc.stdout)

    def _call_with_usage_fail(self, fail_mode: str, action: str, step: str | None = None,
                              when: datetime = T0, feature: str = "AR1") -> dict:
        """经独立 Node 子进程注入写入失败（只失败首次目标文件名 writeJsonAtomic），读与锁照常走真路径。"""
        self.fr(feature)
        code = (
            "import * as path from 'node:path';"
            "import { pathToFileURL } from 'node:url';"
            "const [usageUrl, root, failOn, act, stepArg, feature, whenIso] = process.argv.slice(2);"
            "const u = await import(pathToFileURL(usageUrl).href);"
            "u.setClockForTests(() => whenIso);"
            "let tripped = false;"
            "const hook = (f, d) => {"
            "  if (!tripped && path.basename(f) === failOn) { tripped = true; throw new u.UsageError(`${failOn} 写不进去（注入）`); }"
            "  u.setWriterForTests(null); try { u.writeJsonAtomic(f, d); } finally { u.setWriterForTests(hook); }"
            "};"
            "u.setWriterForTests(hook);"
            "const out = act === 'story_done' ? u.afterCommand(root, feature, 'story')"
            "  : u.recordUsage(root, act, { feature, step: stepArg || null });"
            "u.setWriterForTests(null);"
            "process.stdout.write(JSON.stringify(out));"
        )
        proc = subprocess.run(
            ["node", "--input-type=module", "-e", code, "runner", str(USAGE), str(self.root), fail_mode,
             action, step or "", feature, native(when)],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60, env=self.env,
        )
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        return json.loads(proc.stdout)

    def git(self, *args: str) -> None:
        subprocess.run(["git", "-C", str(self.root), *args], check=True, capture_output=True, env=self.env)


class IdentityAndNodes(UsageCase):
    def test_begin_writes_the_identity_once_and_init_or_refresh_keep_the_key(self) -> None:
        init_out = self.at_time("init")
        self.assertTrue(init_out["ok"], init_out)
        self.assertIn("没有开始记录", init_out["note"])
        self.assertEqual({}, self.steps())
        self.assertIsNone(self.story_start())
        key = self.key()
        self.assertRegex(key, r"^AR1-\d{8}T\d{6}\.\d{3}Z$")
        out = self.at_time("begin", "story")
        self.assertTrue(out["ok"], out)
        self.assertEqual(key, self.key())
        self.assertEqual({key: {"ext": self.node()["ext"], "fw": None, "agent": None, "model": None, "steps": {}}},
                         self.usage()["requirements"])
        for action in ("init", "refresh"):
            self.at_time(action)
        self.assertEqual([key], list(self.usage()["requirements"]))

        self.assertTrue(self.at_time("refresh", feature="AR2")["ok"])
        self.assertFalse((self.fr("AR2") / ".usage-id").exists())
        self.close_phase("coding", T0, feature="AR2")
        fin = self.finalize("coding", feature="AR2")
        self.assertNotEqual(0, fin.returncode)
        self.assertIn("没有使用记录身份", fin.stdout)
        self.assertFalse((self.fr("AR2") / ".usage-id").exists())
        self.at_time("begin", "coding", feature="AR2")
        node = self.node("AR2")
        self.assertEqual((None, None), (node["agent"], node["model"]))
        self.assertEqual(2, len(self.usage()["requirements"]))
        self.assertIn("coding", self.state()[self.key("AR2")]["starts"])
        for retired in ("reconcile", "phase"):
            self.assertIn(f"未知动作 {retired}", self.at_time(retired, "coding")["errors"][0])


class IdentityAndNodesPart2(UsageCase):
    def test_the_same_number_started_twice_and_local_restart_vs_no_git(self) -> None:
        self.at_time("begin", "story", feature="AR0")
        old0 = self.key("AR0")
        (self.fr("AR0") / ".usage-id").unlink()
        out0 = self.at_time("begin", "story", T0 + timedelta(seconds=1), feature="AR0")
        self.assertIn(old0, self.usage()["requirements"])
        self.assertTrue(any("同编号旧节点" in e for e in out0["errors"]), out0)

        self.git("init", "-q")
        exclude = self.root / ".git" / "info" / "exclude"
        exclude.parent.mkdir(parents=True, exist_ok=True)
        exclude.write_text("/framework/\n", encoding="utf-8")
        self.git("config", "user.email", "a@b")
        self.git("config", "user.name", "A")
        self.at_time("begin", "story", T0)
        self.at_time("begin", "story", T0, feature="AR10")
        old, other = self.key(), self.key("AR10")
        (self.fr() / ".usage-id").unlink()
        out = self.at_time("begin", "story", T0 + timedelta(seconds=1))
        self.assertTrue(out["ok"], out)
        reqs = self.usage()["requirements"]
        self.assertNotIn(old, reqs)
        self.assertIn(other, reqs)
        first = self.key()
        self.git("add", "-A")
        self.git("commit", "-qm", "first")
        (self.fr() / ".usage-id").unlink()
        self.at_time("begin", "story", T0 + timedelta(seconds=2))
        self.assertIn(first, self.usage()["requirements"])
        self.assertEqual(5, len(self.usage()["requirements"]))


class Completion(UsageCase):
    def test_a_round_runs_from_begin_to_the_finalize_request(self) -> None:
        self.at_time("begin", "spec", T0 + timedelta(milliseconds=900))
        self.assertRegex(self.state()[self.key()]["starts"]["spec"], r"\.900Z$")
        self.trace("spec", T0 + timedelta(seconds=1200))
        self.close_phase("spec", T0 + timedelta(seconds=1500))
        for _ in range(2):
            self.call("refresh")
        self.assertNotIn("spec", self.steps())
        self.at_time("finalize", "spec", T0 + timedelta(seconds=1800, milliseconds=100))
        self.assertEqual({"spent": 1799}, self.steps()["spec"])
        self.at_time("finalize", "spec", T0 + timedelta(seconds=2500))
        self.assertEqual({"spent": 1799}, self.steps()["spec"])
        self.assertFalse(self.state_file.exists())

        self.at_time("begin", "plan", T0 + timedelta(milliseconds=700))
        self.close_phase("plan", T0 + timedelta(milliseconds=800))
        fin = self.at_time("finalize", "plan", T0 + timedelta(milliseconds=900))
        self.assertTrue(fin["ok"], fin)
        self.assertEqual({"spent": 0}, self.steps()["plan"])

        self.at_time("begin", "coding", T0)
        self.close_phase("coding", T0 + timedelta(seconds=5))
        fin_round = self.at_time("finalize", "coding", T0 + timedelta(seconds=9, milliseconds=700))
        self.assertTrue(fin_round["ok"], fin_round)
        self.assertEqual({"spent": 10}, self.steps()["coding"])

        folder = self.fr() / "AR" / "story-src" / "updates" / "u1"
        folder.mkdir(parents=True)
        (folder / "record.json").write_text(json.dumps({"id": "u1", "status": "closed", "opened_at": at(T0),
                                                        "started_at": native(T0 + timedelta(milliseconds=700)),
                                                        "closed_at": at(T0)}), encoding="utf-8")
        self.call("refresh")
        self.assertEqual({"spent": 0, "rounds": 1}, self.steps()["story update"])

    def test_unclosed_and_rework_rounds_preserve_earliest_start(self) -> None:
        self.at_time("begin", "plan", T0)
        self.assertNotIn("plan", self.steps())
        out = self.at_time("finalize", "plan", T0 + timedelta(seconds=20))
        self.assertFalse(out["ok"])
        self.close_phase("plan", T0 + timedelta(seconds=25))
        self.at_time("finalize", "plan", T0 + timedelta(seconds=30))
        self.assertEqual({"spent": 30}, self.steps()["plan"])

        self.at_time("begin", "spec", T0)
        self.close_phase("spec", T0 + timedelta(seconds=2143))
        self.call("refresh")
        self.at_time("begin", "spec", T0 + timedelta(seconds=2200))
        self.close_phase("spec", T0 + timedelta(seconds=5046))
        self.at_time("finalize", "spec", T0 + timedelta(seconds=5100))
        self.assertEqual({"spent": 5100}, self.steps()["spec"])

    def test_a_missing_begin_is_a_gap_and_nothing_fills_it(self) -> None:
        for late in (True, False):
            with self.subTest(late_begin=late):
                feature = f"M{int(late)}"
                said = self.at_time("init", feature=feature)
                self.assertIn("没有开始记录", said.get("note", ""), said)
                self.assertIsNone(self.story_start(feature))
                if late:
                    out = self.at_time("begin", "story", T0 + timedelta(seconds=60), feature=feature)
                    self.assertIn("起点不可核", out["note"])
                    self.assertIsNone(self.story_start(feature))
                self.at_time("init", feature=feature)
                self.assertIsNone(self.story_start(feature))
                self.assertNotIn("story", self.steps(feature))
                res = self._call_with_usage_fail("usage.json", "story_done", when=T0 + timedelta(seconds=510), feature=feature)
                self.assertFalse(res["ok"])
                self.assertEqual({"story": {}}, self.state()[self.key(feature)]["pending"])
                self.call("refresh", feature=feature)
                self.assertEqual({}, self.steps(feature)["story"])
                self.assertEqual("absent", self.story_start(feature))

        self.update_record("u1", T0, T0 + timedelta(seconds=300), begun=False, feature="M1")
        self.call("refresh", feature="M1")
        self.assertEqual({"rounds": 1}, self.steps("M1")["story update"])
        self.update_record("u2", T0 + timedelta(seconds=1000), T0 + timedelta(seconds=1100), feature="M1")
        self.call("refresh", feature="M1")
        self.assertEqual({"spent": 100, "rounds": 2}, self.steps("M1")["story update"])

        self.call("begin", "story")
        self.trace("review", T0)
        self.close_phase("review", T0 + timedelta(seconds=60))
        out = self.at_time("finalize", "review", T0 + timedelta(seconds=90))
        self.assertEqual({}, self.steps()["review"])
        self.assertIn("没有开始记录", out["note"])
        self.at_time("begin", "review", T0 + timedelta(seconds=100))
        self.close_phase("review", T0 + timedelta(seconds=150))
        self.at_time("finalize", "review", T0 + timedelta(seconds=160))
        self.assertEqual({"spent": 60}, self.steps()["review"])
        self.state_file.unlink(missing_ok=True)
        self.close_phase("review", T0 + timedelta(seconds=400))
        self.at_time("finalize", "review", T0 + timedelta(seconds=410))
        self.assertEqual({"spent": 60}, self.steps()["review"])

    def test_an_update_close_settles_only_the_phases_this_round_began(self) -> None:
        self.at_time("begin", "spec", T0)
        self.close_phase("spec", T0 + timedelta(seconds=50))
        self.at_time("finalize", "spec", T0 + timedelta(seconds=100))
        self.close_phase("plan", T0 + timedelta(seconds=50))
        self.at_time("begin", "spec", T0 + timedelta(seconds=200))
        self.at_time("begin", "ut", T0 + timedelta(seconds=210))
        self.close_phase("spec", T0 + timedelta(seconds=250))
        out = self.at_time("close", None, T0 + timedelta(seconds=260))
        self.assertTrue(out["ok"], out)
        self.assertEqual({"spent": 160}, self.steps()["spec"])
        self.assertNotIn("plan", self.steps())
        self.assertNotIn("ut", self.steps())
        self.assertIn("ut", self.state()[self.key()]["starts"])
        self.at_time("close", None, T0 + timedelta(seconds=300))
        self.at_time("finalize", "spec", T0 + timedelta(seconds=310))
        self.assertEqual({"spent": 160}, self.steps()["spec"])

    def test_story_runs_from_its_begin_to_each_successful_registration(self) -> None:
        (self.fr() / "inbox").mkdir()
        (self.fr() / "inbox" / "requirements.md").write_text("用户预放的需求材料\n", encoding="utf-8")
        self.at_time("begin", "story", T0)
        key = self.key()
        self.assertEqual(native(T0), self.story_start())
        self.at_time("begin", "story", T0 + timedelta(seconds=30))
        self.at_time("init")
        self.assertEqual((key, native(T0)), (self.key(), self.story_start()))
        self.assertNotIn("story", self.steps())
        self.story_state(with_story=True)
        self.call("refresh")
        self.assertNotIn("story", self.steps())
        self.story_done(T0 + timedelta(seconds=900))
        self.assertEqual({"spent": 900}, self.steps()["story"])
        self.assertEqual("absent", self.story_start())
        self.story_done(T0 + timedelta(seconds=950))
        self.assertEqual({"spent": 900}, self.steps()["story"])
        self.at_time("begin", "story", T0 + timedelta(seconds=1000))
        self.call("refresh")
        self.assertEqual(({"spent": 900}, native(T0 + timedelta(seconds=1000))), (self.steps()["story"], self.story_start()))
        self.story_done(T0 + timedelta(seconds=1100))
        self.at_time("begin", "story", T0 + timedelta(seconds=2000))
        self.story_done(T0 + timedelta(seconds=2010))
        self.assertEqual((key, {"spent": 1010}, "absent"), (self.key(), self.steps()["story"], self.story_start()))

    def test_an_unknown_later_round_keeps_what_was_counted(self) -> None:
        self.at_time("begin", "story", T0)
        self.story_done(T0 + timedelta(seconds=100))
        st = self.state()
        st.setdefault(self.key(), {}).setdefault("starts", {})["story"] = None
        self.state_file.write_text(json.dumps(st), encoding="utf-8")
        out = self.story_done(T0 + timedelta(seconds=300))
        self.assertIn("起点不可核", out["note"])
        self.assertEqual(({"spent": 100}, "absent"), (self.steps()["story"], self.story_start()))
        self.at_time("begin", "story", T0 + timedelta(seconds=500))
        out = self.story_done(T0 + timedelta(seconds=400))
        self.assertIn("早于", out["note"])
        self.assertEqual(({"spent": 100}, native(T0 + timedelta(seconds=500))), (self.steps()["story"], self.story_start()))

    def test_only_a_successful_registration_completes_the_story(self) -> None:
        self.story_state("W1", with_story=True)
        self.at_time("begin", "spec", T0 + timedelta(seconds=100), feature="W1")
        self.assertNotIn("story", self.steps("W1"))
        self.story_done(T0 + timedelta(seconds=200), feature="W1")
        self.assertEqual({}, self.steps("W1")["story"])
        story_md = self.fr("W2") / "AR" / "story.md"
        story_md.parent.mkdir(parents=True)
        story_md.write_text("# 只有文件\n", encoding="utf-8")
        self.at_time("begin", "spec", T0, feature="W2")
        self.assertNotIn("story", self.steps("W2"))

    def test_update_rounds_come_from_the_records_even_without_local_state(self) -> None:
        self.call("begin", "story")
        self.update_record("u1", T0)
        self.call("refresh")
        self.assertNotIn("story update", self.steps())
        self.state_file.unlink(missing_ok=True)
        self.update_record("u1", T0, T0 + timedelta(seconds=300))
        for _ in range(3):
            self.call("refresh")
        self.assertEqual({"spent": 300, "rounds": 1}, self.steps()["story update"])
        self.update_record("u2", T0 + timedelta(seconds=1000))
        self.call("refresh")
        self.assertEqual({"spent": 300, "rounds": 1}, self.steps()["story update"])
        self.update_record("u2", T0 + timedelta(seconds=1000), T0 + timedelta(seconds=1100))
        self.call("refresh")
        self.assertEqual({"spent": 400, "rounds": 2}, self.steps()["story update"])

    def test_restores_baselines_and_missing_starts(self) -> None:
        self.call("begin", "story")
        self.update_record("u1", T0, T0 + timedelta(seconds=60), status="restored")
        self.update_record("u2", T0 + timedelta(seconds=500), status="restored")
        folder = self.fr() / "AR" / "story-src" / "updates"
        (folder / "u3").mkdir(parents=True)
        (folder / "u3" / "record.json").write_text(json.dumps(
            {"id": "u3", "status": "closed", "closed_at": at(T0 + timedelta(seconds=900))}), encoding="utf-8")
        (folder / "u0").mkdir(parents=True)
        (folder / "u0" / "record.json").write_text(json.dumps(
            {"id": "u0", "kind": "story_baseline", "status": "closed", "closed_at": at(T0)}), encoding="utf-8")
        self.call("refresh")
        self.assertEqual({"spent": 60, "rounds": 2}, self.steps()["story update"])

    def test_a_failed_usage_write_keeps_the_update_round_once(self) -> None:
        self.call("begin", "story")
        self.update_record("u1", T0, T0 + timedelta(seconds=120))
        out = self._call_with_usage_fail("usage.json", "refresh")
        self.assertFalse(out["ok"])
        self.call("refresh")
        self.call("refresh")
        self.assertEqual({"spent": 120, "rounds": 1}, self.steps()["story update"])


class TheExtensionClosesTheStep(UsageCase):
    PHASES = ("spec", "plan", "coding", "review", "ut", "testing")

    def test_every_phase_can_be_the_last_one_through_the_cli(self) -> None:
        for phase in self.PHASES:
            with self.subTest(phase=phase):
                feature = f"F-{phase}"
                begun = self._run_usage_text("--project-root", str(self.root), "--feature", feature, "--begin", "--step", phase)
                self.assertEqual(0, begun.returncode, begun.stderr)
                self.close_phase(phase, datetime.now(timezone.utc), feature=feature)
                out = self.finalize(phase, feature=feature)
                self.assertEqual(0, out.returncode, out.stderr)
                said = json.loads(out.stdout)
                self.assertEqual((phase, False), (said["phase"], said["timing_gap"]))
                self.assertIsInstance(said["recorded"]["spent"], int)
                self.assertEqual(said["recorded"], self.steps(feature)[phase])
        self.assertFalse(self.state_file.exists())

    def test_an_unclosed_phase_is_refused_and_records_nothing(self) -> None:
        self.call("begin", "story")
        self.call("begin", "ut")
        out = self.finalize("ut")
        self.assertNotEqual(0, out.returncode)
        self.assertIn("还没有当前有效的原生闭环", out.stdout)
        self.assertIn("先完成阶段", out.stderr)
        self.assertNotIn("已闭环", out.stderr)
        self.assertNotIn("ut", self.steps())

    def test_a_closed_phase_that_cannot_be_written_says_why(self) -> None:
        self.at_time("begin", "ut", T0)
        self.close_phase("ut", T0 + timedelta(seconds=20))
        lock = self.record.with_name("usage.json.lock")
        lock.unlink(missing_ok=True)
        lock.mkdir()
        out = self.finalize("ut")
        self.assertNotEqual(0, out.returncode)
        self.assertIn("打不开", out.stdout)
        self.assertNotIn("还没有当前有效的原生闭环", out.stdout + out.stderr)
        self.assertIn("重跑同一条收尾命令", out.stderr)
        lock.rmdir()
        self.assertEqual(0, self.finalize("ut").returncode)
        self.assertIsInstance(self.steps()["ut"]["spent"], int)

    def test_failures_converge_by_retrying_the_finalize(self) -> None:
        for fail_on, want in (("usage.json", 40), (".usage-state.json", 90)):
            with self.subTest(fail_on=fail_on):
                feature = f"R{len(fail_on)}"
                self.at_time("begin", "spec", T0, feature=feature)
                key_before = self.key(feature)
                self.close_phase("spec", T0 + timedelta(seconds=30), feature=feature)
                out = self._call_with_usage_fail(fail_on, "finalize", "spec", T0 + timedelta(seconds=40), feature=feature)
                self.assertFalse(out["ok"])
                self.assertNotIn("spec", self.steps(feature))
                self.call("refresh", feature=feature)
                for k in range(2):
                    self.assertTrue(self.at_time("finalize", "spec", T0 + timedelta(seconds=90 + k), feature=feature)["ok"])
                self.assertEqual(key_before, self.key(feature))
                self.assertEqual({"spent": want}, self.steps(feature)["spec"])


class VersionsAndIdentity(UsageCase):
    def test_pending_only_carries_what_this_settlement_changed(self) -> None:
        self.call("begin", "story")
        self.close_phase("plan", T0)
        self.finalize("plan")
        self.at_time("begin", "spec", T0)
        self.close_phase("spec", T0 + timedelta(seconds=5))
        self.assertFalse(self._call_with_usage_fail("usage.json", "finalize", "spec", T0 + timedelta(seconds=9))["ok"])
        self.assertEqual({"spec": {"spent": 9}}, self.state()[self.key()]["pending"])

    def test_versions_follow_the_last_activity(self) -> None:
        self.call("begin", "story")
        node = self.node()
        self.assertIsNone(node["fw"])
        manifest = (DEV_EXT / "manifest.yaml").read_text(encoding="utf-8")
        self.assertIn(f'version: "{node["ext"]}"' if f'version: "{node["ext"]}"' in manifest else f"version: {node['ext']}",
                      manifest)
        self.close_phase("spec", T0, gate="3.0.0:aaaa")
        self.call("refresh")
        self.assertEqual("3.0.0", self.node()["fw"])

    def test_the_self_report_is_taken_once_and_story_needs_it(self) -> None:
        self.call("begin", "story")
        self.story_state(with_story=True)
        out = self.call("refresh")
        self.assertTrue(out["pending_identity"], out)
        self.assertIn(".usage-input.json", out["note"])
        path = self.fr() / ".usage-input.json"
        path.write_text(json.dumps({"agent": "dsh", "model": "m1"}), encoding="utf-8")
        out = self.call("refresh")
        self.assertEqual(("dsh", "m1", False), (self.node()["agent"], self.node()["model"], out["pending_identity"]))
        self.assertFalse(path.exists())
        path.write_text(json.dumps({"agent": "codex", "model": "m2"}), encoding="utf-8")
        self.call("refresh")
        self.assertEqual(("dsh", "m1"), (self.node()["agent"], self.node()["model"]))

    def test_each_field_is_fixed_once_known_and_unknown_stays_null(self) -> None:
        self.call("begin", "story")
        self.story_state(with_story=True)
        path = self.fr() / ".usage-input.json"
        path.write_text(json.dumps({"agent": None, "model": "m1"}), encoding="utf-8")
        out = self.call("refresh")
        self.assertEqual((None, "m1"), (self.node()["agent"], self.node()["model"]))
        self.assertFalse(out["pending_identity"])
        path.write_text(json.dumps({"agent": "dsh", "model": "m2"}), encoding="utf-8")
        self.call("refresh")
        self.assertEqual(("dsh", "m1"), (self.node()["agent"], self.node()["model"]))

    def test_the_update_close_uses_close_and_story_uses_story_completion(self) -> None:
        self.at_time("begin", "story", T0)
        self.story_done(T0 + timedelta(seconds=30))
        self.assertEqual({"spent": 30}, self.steps()["story"])
        self.update_record("u1", T0 + timedelta(seconds=40), T0 + timedelta(seconds=100))
        code = (
            "import { pathToFileURL } from 'node:url';"
            "const u = await import(pathToFileURL(process.argv[2]).href);"
            "u.afterCommand(process.argv[3], 'AR1', 'update', 'close');"
        )
        subprocess.run(["node", "--input-type=module", "-e", code, "runner", str(USAGE), str(self.root)], check=True, env=self.env)
        self.assertEqual({"spent": 60, "rounds": 1}, self.steps()["story update"])


class WriteProtection(UsageCase):
    def test_two_requirements_written_at_once_both_survive(self) -> None:
        calls: dict[str, dict] = {}

        def begin(feature: str) -> None:
            self.fr(feature)
            proc = self._run_usage_text("--project-root", str(self.root),
                                        payload={"action": "begin", "step": "story", "feature": feature})
            calls[feature] = {"code": proc.returncode, "stdout": proc.stdout, "stderr": proc.stderr[-1500:]}

        threads = [threading.Thread(target=begin, args=(f"AR{i}",)) for i in range(1, 5)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        said = {f: json.loads(c["stdout"]) for f, c in calls.items() if c["stdout"].strip().startswith("{")}
        self.assertEqual(sorted(calls), sorted(said), f"有调用没给出结果：{calls}")
        kept = {key.split("-")[0] for key in self.usage()["requirements"]}
        for feature, out in said.items():
            if out["ok"]:
                self.assertIn(feature, kept)
            else:
                again = self.call("begin", "story", feature)
                self.assertTrue(again["ok"], again)
        self.assertEqual({f"AR{i}" for i in range(1, 5)}, {key.split("-")[0] for key in self.usage()["requirements"]})

    def test_a_broken_conflicted_or_old_record_is_never_overwritten(self) -> None:
        self.record.parent.mkdir(parents=True)
        for text, said in (("{坏", "不是合法 JSON"), ('<<<<<<< HEAD\n{}\n=======\n{}\n>>>>>>> x\n', "冲突标记"),
                           ('{"schema": 1, "requirements": {"AR1": {"name": "甲", "version": null, "features": ["AR1"], '
                            '"fw": null, "ext": null, "agent": null, "model": null, "steps": {}}}}', "旧合同")):
            with self.subTest(said):
                self.record.write_text(text, encoding="utf-8")
                out = self.call("init")
                self.assertFalse(out["ok"])
                self.assertTrue(any(said in e for e in out["errors"]), out)
                self.assertEqual(text, self.record.read_text(encoding="utf-8"))

    def test_stdin_is_read_as_utf8_with_or_without_a_bom(self) -> None:
        for raw in (b'{"action": "init", "feature": "AR1"}', b'\xef\xbb\xbf{"action": "refresh", "feature": "AR1"}'):
            self.fr()
            proc = self._run_usage("--project-root", str(self.root), stdin_bytes=raw)
            self.assertEqual(0, proc.returncode, proc.stderr.decode("utf-8", "replace"))


class TheRecordFileIsSetUpOnce(UsageCase):
    def test_ensure_creates_the_empty_table_once_and_never_rewrites(self) -> None:
        inspect_out = self.call("inspect", feature=None)
        self.assertFalse(inspect_out["ok"])
        self.assertFalse(self.record.parent.exists())
        self.assertTrue(self.call("ensure", feature=None)["changed"])
        self.assertEqual({"schema": 1, "requirements": {}}, self.usage())
        self.call("begin", "story")
        before = self.record.read_bytes()
        out = self.call("ensure", feature=None)
        self.assertEqual((True, False), (out["ok"], out["changed"]))
        self.assertEqual(before, self.record.read_bytes())

    def test_ensure_refuses_a_read_only_directory_without_damage(self) -> None:
        if os.name == "nt":
            self.skipTest("Windows 上目录只读位不阻止写入")
        self.record.parent.mkdir(parents=True)
        self.record.parent.chmod(stat.S_IREAD | stat.S_IEXEC)
        self.addCleanup(self.record.parent.chmod, stat.S_IRWXU)
        self.assertFalse(self.call("ensure", feature=None)["ok"])


if __name__ == "__main__":
    unittest.main()
