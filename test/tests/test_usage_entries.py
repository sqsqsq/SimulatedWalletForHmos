"""使用记录的入口接线（S06 全 Node `story-cli.mjs` + `usage.mjs`）：正常产品入口被执行就采集，不手工往运行态里垫起点。"""
from __future__ import annotations

import _winapi
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from ext_workspace import DEV_EXT, DEV_EXT_ROOT, link_framework
from design_fixture import BLUEPRINT_FIXTURE, framework_under_test, install_blueprint, write_gaps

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
#: 设计职责交出 change unit 的原生入口：夹具自带的 canonical CU 绑定本蓝图身份后，由原生 accept 校验并写出
ACCEPT_CHANGE_UNIT = """
import * as fs from 'node:fs';
import { pathToFileURL } from 'node:url';
const [root, access, blueprintId, fixture] = process.argv.slice(1);
const { loadNative, readBlueprint } = await import(pathToFileURL(access).href);
const native = loadNative(root);
const read = readBlueprint(root, blueprintId, 'delivery');
if (read.status !== 'ok') throw new Error(`夹具蓝图未准入（${read.status}）`);
const unit = native.require('yaml').parse(fs.readFileSync(fixture, 'utf8'));
const owner = read.blueprint_ref;
const repoint = ref => ({ ...ref, blueprint_id: blueprintId, revision: owner.revision,
  source_fingerprint: owner.source_fingerprint, artifact_sha256: owner.artifact_sha256 });
const candidate = { providerId: unit.provenance.extraction_method, artifact: {
  ...unit, blueprint_id: blueprintId, component_blueprint_ref: owner,
  provenance: { ...unit.provenance, source_ref: `${read.canonical_path}#blueprint:${blueprintId}` },
  design_refs: unit.design_refs.map(repoint),
  touches: unit.touches.map(touch => ({ ...touch, design_ref: repoint(touch.design_ref) })),
} };
const written = native.module('scripts/utils/change-unit-provider-boundary.ts').acceptChangeUnitCandidates(root, [candidate]);
const featureId = readBlueprint(root, blueprintId, 'delivery').units
  .find(row => row.change_unit_id === unit.change_unit_id)?.feature_id;
process.stdout.write(JSON.stringify({ path: written[0].canonicalPath, feature_id: featureId }));
"""


def usage(root: Path) -> dict:
    return json.loads((root / "doc" / "usage.json").read_text(encoding="utf-8"))


def moment(text: str) -> datetime:
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


def seconds_between(start: str, end: str) -> float:
    return (moment(end) - moment(start)).total_seconds()


def settled(start: str, end: str) -> int:
    """update 一轮的结算口径：起点到收口的整秒数，不足一秒不计，收口早于起点记零。"""
    return max(0, math.floor(seconds_between(start, end)))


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

    def key(self) -> str:
        return f"{self.FEATURE}-{(self.feature_root / '.usage-id').read_text(encoding='utf-8').strip()}"

    def recorder(self, request: dict) -> dict:
        """记录器自己的入口（usage.mjs，动作经 stdin 传入）：各命令在进程内调用的同一个写入者。"""
        proc = subprocess.run(["node", str(USAGE), "--project-root", str(self.root)], input=json.dumps(request),
                              capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
        return json.loads(proc.stdout)

    def begin(self, step: str) -> dict:
        proc = subprocess.run(["node", str(USAGE), "--project-root", str(self.root), "--feature", self.FEATURE,
                               "--begin", "--step", step], capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=60)
        return json.loads(proc.stdout)

    def native_closure(self, *phases: str) -> str:
        """这几个阶段的原生闭环：闭环提交时刻取两分钟后（这一阶段跨了两分钟），证据清单按原生算法写。"""
        committed = (datetime.now(timezone.utc) + timedelta(seconds=120)).isoformat()
        for phase in phases:
            reports = self.feature_root / phase / "reports"
            reports.mkdir(parents=True, exist_ok=True)
            (reports / "summary.json").write_text(json.dumps({
                "closure_status": "closed", "gate_fingerprint": "3.0.0:abc",
                "closure_commit": {"committed_at": committed}}), encoding="utf-8")
        import design_kit  # noqa: PLC0415
        design_kit.write_native_evidence(self.root, self.FEATURE, list(phases), ACCESS)
        return committed

    def close_round(self, rid: str) -> dict:
        (self.updates / rid / "update-notes.md").write_text(NOTES, encoding="utf-8")
        return json.loads(self.cli("update", "--action", "close", "--json").stdout)

    def prepare_round(self) -> dict:
        prep = json.loads(self.cli("update", "--action", "prepare", "--result", "materials", "--json").stdout)
        self.assertTrue(prep.get("ok"), prep)
        return prep

    def test_next_begins_story_and_preserves_single_identity(self) -> None:
        node = self.node()
        self.assertEqual((None, None), (node["agent"], node["model"]))
        self.assertEqual({"ext", "fw", "agent", "model", "steps"}, set(node))
        self.assertEqual({}, node["steps"])
        self.assertEqual([self.key()], list(usage(self.root)["requirements"]))
        # next 记下的 Story 起点只有一刻：再进一次 next（真实 begin）不重置它
        state_file = self.root / "doc" / "features" / ".usage-state.json"
        starts = self.state()[self.key()]["starts"]
        self.assertEqual(["story"], list(starts))
        self.assertIsNotNone(moment(starts["story"]).tzinfo, "Story 起点不是带时区的时刻")
        usage_raw = (self.root / "doc" / "usage.json").read_bytes()
        state_raw = state_file.read_bytes()
        again = self.cli("next", "--json")
        self.assertEqual(0, again.returncode, again.stdout + again.stderr)
        self.assertEqual(state_raw, state_file.read_bytes(), "重入 next 又记了一次 Story 起点")
        # 空查询与初始/普通刷新不记额外时刻，也不换键
        st = self.cli("status", "--json")
        self.assertEqual(0, st.returncode, st.stderr)
        init = self.recorder({"action": "init", "feature": self.FEATURE})
        self.assertEqual((True, False), (init["ok"], init["changed"]), init)
        self.assertEqual(state_raw, state_file.read_bytes(), "init 记了额外时刻")
        refreshed = self.recorder({"action": "refresh", "feature": self.FEATURE})
        self.assertEqual((True, False), (refreshed["ok"], refreshed["changed"]), refreshed)
        self.assertEqual(state_raw, state_file.read_bytes(), "refresh 记了额外时刻")
        self.assertEqual(usage_raw, (self.root / "doc" / "usage.json").read_bytes())
        self.assertEqual(node, self.node())
        self.assertEqual([self.key()], list(usage(self.root)["requirements"]))

    def _confirm_inputs(self) -> dict:
        inp = json.loads(self.cli("update", "--action", "inputs", "--json").stdout)
        self.assertTrue(inp.get("ok"), inp)
        q = inp.get("question")
        if q:
            dec = self.cli("decide", "--id", q["id"], "--basis", q["basis"], "--choice", "confirm_scope", "--reply", "ok")
            self.assertEqual(0, dec.returncode, dec.stdout + dec.stderr)
        return inp

    def test_an_update_round_runs_from_inputs_begin_to_closing(self) -> None:
        key = self.key()
        story_start = self.state()[key]["starts"]["story"]
        inp = json.loads(self.cli("update", "--action", "inputs", "--json").stdout)
        self.assertTrue(inp["ok"], inp)
        stash = self.state()[key]["starts"]["story update"]
        q = inp.get("question")
        if q:
            dec = self.cli("decide", "--id", q["id"], "--basis", q["basis"], "--choice", "confirm_scope", "--reply", "ok")
            self.assertEqual(0, dec.returncode, dec.stdout + dec.stderr)
        # 本轮实际开始 plan（记录器 begin）；spec 与 plan 各有一份当前有效的原生闭环
        self.assertTrue(self.begin("plan")["ok"])
        plan_start = self.state()[key]["starts"]["plan"]
        committed = self.native_closure("spec", "plan")
        prep = self.prepare_round()
        rid = prep["update"]
        rec = self.record(rid)
        self.assertEqual(stash, rec["started_at"])
        self.assertLessEqual(rec["started_at"][:19], rec["opened_at"][:19])
        starts = self.state()[key]["starts"]
        self.assertNotIn("story update", starts)
        self.assertIn("plan", starts)
        self.assertNotIn("story update", self.node()["steps"])

        closed = self.close_round(rid)
        self.assertEqual((True, "closed"), (closed.get("ok"), closed.get("status")), closed)
        row = {"spent": settled(rec["started_at"], self.record(rid)["closed_at"]), "rounds": 1}
        plan = {"spent": int(seconds_between(plan_start, committed) + 0.5)}
        # 只结本轮开始的阶段：plan 有 begin 有闭环，按闭环提交时刻结算；spec 有闭环没 begin，不计
        self.assertEqual({"story update": row, "plan": plan}, self.node()["steps"])
        self.assertGreaterEqual(plan["spent"], 60, "plan 按收口时刻结算了，不是按闭环提交时刻")
        # Story 登记计时是另一条路：update close 不结算 Story 起点，登记没成也不写 Story 完成
        self.assertEqual({"story": story_start}, self.state()[key]["starts"])
        reg = self.cli("publish", "--register", "--json")
        self.assertEqual(1, reg.returncode, reg.stdout + reg.stderr)
        self.assertEqual({"story": story_start}, self.state()[key]["starts"])
        self.assertNotIn("story", self.node()["steps"])

        before = (self.root / "doc" / "usage.json").read_bytes()
        st = json.loads(self.cli("update", "--action", "status", "--json").stdout)
        self.assertTrue(st["ok"])
        self.assertEqual(before, (self.root / "doc" / "usage.json").read_bytes())
        # 清掉本地运行态再重刷：轮次仍按真实 update 记录定，不因重刷加轮
        state_file = self.root / "doc" / "features" / ".usage-state.json"
        state_file.unlink()
        refreshed = self.recorder({"action": "refresh", "feature": self.FEATURE})
        self.assertEqual((True, False), (refreshed["ok"], refreshed["changed"]), refreshed)
        self.assertEqual(before, (self.root / "doc" / "usage.json").read_bytes())
        self.assertFalse(state_file.exists(), "重刷又写出了本地运行态")
        self.assertEqual({"story update": row, "plan": plan}, self.node()["steps"])

    def test_a_round_without_begin_counts_but_has_no_time(self) -> None:
        # 入轮后本地运行态丢了：这一轮没有可靠起点，收口只计轮数，不拿开轮或收口时刻编造耗时
        self._confirm_inputs()
        (self.root / "doc" / "features" / ".usage-state.json").unlink()
        rid = self.prepare_round()["update"]
        self.assertNotIn("started_at", self.record(rid), "没有起点时记录端自己补了开始时刻")
        time.sleep(1.2)     # 这一轮确实跨了时间：收口若拿开轮到收口的跨度补记，下面的相等就不成立
        closed = self.close_round(rid)
        self.assertTrue(closed["ok"], closed)
        self.assertEqual({"rounds": 1}, self.node()["steps"]["story update"])
        first = self.record(rid)
        self.assertGreaterEqual(settled(first["opened_at"], first["closed_at"]), 1)

        # 之后有时钟的轮照常计：轮数累加，耗时只来自有起点的那一轮
        self._confirm_inputs()
        rid2 = self.prepare_round()["update"]
        self.assertIn("started_at", self.record(rid2))
        closed2 = self.close_round(rid2)
        self.assertTrue(closed2["ok"], closed2)
        timed = self.record(rid2)
        self.assertEqual({"spent": settled(timed["started_at"], timed["closed_at"]), "rounds": 2},
                         self.node()["steps"]["story update"])

    def test_restore_and_broken_record_leave_usage_uncompleted(self) -> None:
        # 先有一轮真实收口的历史基线
        self._confirm_inputs()
        first = self.prepare_round()["update"]
        self.assertTrue(self.close_round(first)["ok"])
        baseline = dict(self.node()["steps"]["story update"])
        self.assertEqual(1, baseline["rounds"])
        # 有起点的轮 restore：还原本轮改动，历史基线不动，这一轮不算完成，开始时刻留在它自己的记录里
        self._confirm_inputs()
        second = self.prepare_round()["update"]
        self.assertIn("started_at", self.record(second))
        restored = json.loads(self.cli("update", "--action", "restore", "--json").stdout)
        self.assertEqual("restored", restored["status"])
        self.assertEqual(baseline, self.node()["steps"]["story update"])
        rec = self.record(second)
        self.assertEqual(("restored", True, False), (rec["status"], "started_at" in rec, "closed_at" in rec))
        self.assertNotIn("story update", self.state()[self.key()]["starts"])
        # 没有起点的轮 restore：有/无开始都保持原状
        self._confirm_inputs()
        (self.root / "doc" / "features" / ".usage-state.json").unlink()
        third = self.prepare_round()["update"]
        restored3 = json.loads(self.cli("update", "--action", "restore", "--json").stdout)
        self.assertEqual("restored", restored3["status"])
        self.assertEqual(baseline, self.node()["steps"]["story update"])
        self.assertNotIn("started_at", self.record(third))
        # 坏 record：begin 记不进去（开始缺口如实留着），历史字节不被改写
        record_file = self.root / "doc" / "usage.json"
        record_file.write_text("{ 坏了", encoding="utf-8")
        inp = self._confirm_inputs()
        self.assertTrue(any("不是合法 JSON" in e for e in inp.get("usage_errors", [])), inp)
        out = self.prepare_round()
        self.assertTrue(out.get("update"))
        self.assertTrue(any("不是合法 JSON" in e for e in out.get("usage_errors", [])), out)
        self.assertNotIn("started_at", self.record(out["update"]))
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

    def ext(self, *parts: str) -> Path:
        return self.root.joinpath("doc", "extensions", "devops", "base", *parts)

    def story_cli(self, *args: str, feature: str | None = None) -> subprocess.CompletedProcess:
        return subprocess.run(["node", str(self.ext("skills", "story", "scripts", "core", "story-cli.mjs")), *args,
                               "--feature", feature or self.FEATURE, "--project-root", str(self.root)],
                              capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)

    def state(self) -> dict:
        p = self.root / "doc" / "features" / ".usage-state.json"
        return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}

    def change_unit(self) -> str:
        """给已准入的夹具蓝图带一个真实 change unit：夹具自带的 canonical CU 绑定本蓝图身份后经原生 accept 校验并写出，
        返回原生枚举给出的逻辑 Feature 标识。"""
        access = self.ext("hooks", "shared", "framework-access.mjs")
        install_blueprint(self.root, self.FEATURE, access)
        fixture = BLUEPRINT_FIXTURE / "doc" / "features" / "wallet-balance-refresh" / "balance-refresh" / "change-unit.yaml"
        proc = subprocess.run(["node", "--input-type=module", "-e", ACCEPT_CHANGE_UNIT, str(self.root), str(access),
                               self.FEATURE, str(fixture)], capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=300)
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        return json.loads(proc.stdout)["feature_id"]

    def recorder(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run(["node", str(self.ext("skills", "story", "scripts", "core", "usage.mjs")),
                               "--project-root", str(self.root), "--feature", self.FEATURE, *args],
                              capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)

    def stats(self, env: dict) -> dict:
        script = self.ext("skills", "story-stats", "scripts", "stats.py")
        proc = subprocess.run([sys.executable, str(script), "collect", "--project-root", str(self.root)],
                              capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120, env=env)
        return json.loads(proc.stdout)

    def test_a_harness_check_is_not_the_start_of_work(self) -> None:
        # 消费工程是个真实的 Git 仓：统计只读 usage 与 Git
        env = {**os.environ, "GIT_AUTHOR_NAME": "Alice", "GIT_AUTHOR_EMAIL": "alice@x", "GIT_COMMITTER_NAME": "Alice",
               "GIT_COMMITTER_EMAIL": "alice@x", "GIT_AUTHOR_DATE": "2026-10-01T09:00:00+08:00",
               "GIT_COMMITTER_DATE": "2026-10-01T09:00:00+08:00",
               "GIT_CEILING_DIRECTORIES": str(Path(tempfile.gettempdir()).resolve())}
        (self.root / ".gitignore").write_text("\n".join((
            "framework/", "framework.config.json", "framework.local.json", ".agents/", ".cac/", ".claude/", ".codex/",
            ".cursor/", ".opencode/", "AGENTS.md", "CLAUDE.md", "doc/extensions/", "doc/features/")) + "\n", encoding="utf-8")
        (self.root / "src").mkdir()
        (self.root / "src" / "app.txt").write_text("1\n", encoding="utf-8")
        for args in (("init", "-q", "-b", "main"), ("add", "-A"), ("commit", "-q", "-m", "项目起点")):
            subprocess.run(["git", "-C", str(self.root), *args], check=True, capture_output=True, env=env)
        # 真 harness check：执行范围没冻结，只据状态拒绝，不启实际工作
        proc = self.harness("coding")
        self.assertEqual(1, proc.returncode, proc.stdout[-800:] + proc.stderr[-800:])
        self.assertIn("execution_scope_frozen", proc.stderr)
        self.assertFalse((self.fr / "coding" / "reports" / "script-report.json").exists())
        # status 查询只读；统计（查询）没有 begin 可记，也不建使用记录
        st = self.story_cli("status", "--json")
        self.assertEqual(0, st.returncode, st.stdout + st.stderr)
        self.assertTrue(json.loads(st.stdout)["ok"], st.stdout)
        res = self.stats(env)
        self.assertTrue(res["ok"], res)
        self.assertEqual([], json.loads(Path(res["facts"]).read_text(encoding="utf-8"))["requirements"])
        # 夹具蓝图带一个真实 change unit：CU 路径的 prepare-only 预览同样零写
        cu = self.change_unit()
        cu_dir = self.fr / "balance-refresh"
        pre = self.story_cli("dispatch", "--phase", "coding", "--prepare-only", "--json", feature=cu)
        self.assertEqual(0, pre.returncode, pre.stdout + pre.stderr)
        preview = json.loads(pre.stdout)
        self.assertEqual((True, True, "cu"), (preview["ok"], preview["prepare_only"], preview["kind"]), preview)
        self.assertFalse((self.fr / ".usage-id").exists())
        self.assertFalse((cu_dir / ".usage-id").exists())
        self.assertFalse((self.root / "doc" / "features" / ".usage-state.json").exists())
        self.assertFalse((self.root / "doc" / "usage.json").exists())
        self.assertFalse((cu_dir / "coding" / "reports" / "script-report.json").exists())
        # 对照：同一条 CU dispatch 不带 --prepare-only 就是派阶段作者，记产品 begin
        full = self.story_cli("dispatch", "--phase", "coding", "--json", feature=cu)
        self.assertEqual(0, full.returncode, full.stdout + full.stderr)
        self.assertEqual((True, False), (json.loads(full.stdout)["ok"], json.loads(full.stdout)["prepare_only"]))
        cu_key = f"{cu}-{(cu_dir / '.usage-id').read_text(encoding='utf-8').strip()}"
        self.assertEqual({}, usage(self.root)["requirements"][cu_key]["steps"])
        self.assertEqual(["coding"], list(self.state()[cu_key]["starts"]))
        # 对照：普通 Feature 实际工作开始才写 begin（记录器 begin + 原任务自报的身份）；没有真实闭环时 finalize 被拒，不写完成
        (self.fr / ".usage-input.json").write_text(json.dumps({"agent": "opencode", "model": "m1"}), encoding="utf-8")
        begun = self.recorder("--begin", "--step", "review")
        self.assertEqual(0, begun.returncode, begun.stdout + begun.stderr)
        stamp = (self.fr / ".usage-id").read_text(encoding="utf-8").strip()
        node = usage(self.root)["requirements"][f"{self.FEATURE}-{stamp}"]
        self.assertEqual(("opencode", "m1", {}), (node["agent"], node["model"], node["steps"]))
        self.assertFalse((self.fr / ".usage-input.json").exists())
        fin = self.recorder("--finalize", "--phase", "review")
        self.assertEqual(1, fin.returncode, fin.stdout + fin.stderr)
        self.assertIn("还没有当前有效的原生闭环", fin.stdout + fin.stderr)
        self.assertEqual({}, usage(self.root)["requirements"][f"{self.FEATURE}-{stamp}"]["steps"])
        # 查询（stats）仍只读：事实里只有这两条需求，不出 begin、不出完成
        raw = (self.root / "doc" / "usage.json").read_bytes()
        state_file = self.root / "doc" / "features" / ".usage-state.json"
        raw_state = state_file.read_bytes()
        res = self.stats(env)
        self.assertTrue(res["ok"], res)
        facts = json.loads(Path(res["facts"]).read_text(encoding="utf-8"))
        self.assertFalse(Path(res["facts"]).resolve().is_relative_to(self.root.resolve()), "统计输出写进了工程")
        rows = {r["key"]: r for r in facts["requirements"]}
        self.assertEqual({cu_key, f"{self.FEATURE}-{stamp}"}, set(rows))
        row = rows[f"{self.FEATURE}-{stamp}"]
        self.assertEqual((self.FEATURE, stamp, "opencode", "m1", {}),
                         (row["number"], row["stamp"], row["agent"], row["model"], row["steps"]))
        self.assertEqual({}, rows[cu_key]["steps"], "统计给 CU 补了完成")
        self.assertEqual(raw, (self.root / "doc" / "usage.json").read_bytes(), "统计改了 usage")
        self.assertEqual(raw_state, state_file.read_bytes(), "统计记了 begin 或完成")


if __name__ == "__main__":
    unittest.main()
