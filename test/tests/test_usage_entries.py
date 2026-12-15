"""使用记录的入口接线（S06 全 Node `story-cli.mjs` + `usage.mjs`）：正常产品入口被执行就采集，不手工往运行态里垫起点。"""
from __future__ import annotations

import _winapi
import hashlib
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
import design_kit  # noqa: E402

CORE = DEV_EXT / "base" / "skills" / "story" / "scripts" / "core"
ACCESS = DEV_EXT / "base" / "hooks" / "shared" / "framework-access.mjs"
KNOWLEDGE_TASK = DEV_EXT / "base" / "hooks" / "shared" / "knowledge-task.mjs"
SKILL_MD = DEV_EXT / "base" / "skills" / "story" / "SKILL.md"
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
        # next --preview 对未建工作区严格只读：不建目录、不写 state.json、不记 usage
        preview_feat = "AR-PREV"
        prev_res = self.story_cli("next", "--preview", "--json", feature=preview_feat)
        self.assertEqual(0, prev_res.returncode, prev_res.stdout + prev_res.stderr)
        self.assertTrue(json.loads(prev_res.stdout).get("preview"), prev_res.stdout)
        self.assertFalse((self.root / "doc" / "features" / preview_feat).exists(), "next --preview 不得创建需求目录")
        self.assertFalse((self.root / "doc" / "usage.json").exists())
        # 夹具蓝图带一个真实 change unit：CU 路径的 prepare-only 与 dispatch 均不提前预写 starts['coding']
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
        # S07：normal dispatch 在实际作者运行前也不提前预写 starts['coding']（发卡与作者执行分开）；knowledge-task --read-obligations 只读零写
        ro = subprocess.run(
            ["node", str(self.ext("hooks", "shared", "knowledge-task.mjs")),
             "--project-root", str(self.root), "--feature", cu, "--action", "coding", "--read-obligations"],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60,
        )
        self.assertEqual(0, ro.returncode, ro.stderr)
        self.assertIn("派实际工作前确认本轮起点。收到正式完成结果后，在交付、交回代码或新一轮改写之前，核本次使用记录已随成果写好。", ro.stdout)
        full = self.story_cli("dispatch", "--phase", "coding", "--json", feature=cu)
        self.assertEqual(0, full.returncode, full.stdout + full.stderr)
        self.assertEqual((True, False), (json.loads(full.stdout)["ok"], json.loads(full.stdout)["prepare_only"]))
        self.assertFalse((cu_dir / ".usage-id").exists(), "dispatch 不得提前预写 CU .usage-id")
        self.assertFalse((self.root / "doc" / "features" / ".usage-state.json").exists(), "dispatch 不得预写 starts['coding']")
        self.assertFalse((self.root / "doc" / "usage.json").exists())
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
        # 查询（stats）仍只读：事实里只有这一条真实启动的需求，不出 begin、不出完成
        raw = (self.root / "doc" / "usage.json").read_bytes()
        state_file = self.root / "doc" / "features" / ".usage-state.json"
        raw_state = state_file.read_bytes()
        res = self.stats(env)
        self.assertTrue(res["ok"], res)
        facts = json.loads(Path(res["facts"]).read_text(encoding="utf-8"))
        self.assertFalse(Path(res["facts"]).resolve().is_relative_to(self.root.resolve()), "统计输出写进了工程")
        rows = {r["key"]: r for r in facts["requirements"]}
        self.assertEqual({f"{self.FEATURE}-{stamp}"}, set(rows))
        row = rows[f"{self.FEATURE}-{stamp}"]
        self.assertEqual((self.FEATURE, stamp, "opencode", "m1", {}),
                         (row["number"], row["stamp"], row["agent"], row["model"], row["steps"]))
        self.assertEqual(raw, (self.root / "doc" / "usage.json").read_bytes(), "统计改了 usage")
        self.assertEqual(raw_state, state_file.read_bytes(), "统计记了 begin 或完成")


@unittest.skipUnless((DEMO / "framework" / "harness" / "node_modules" / "ts-node").is_dir(), "没有 demo harness 依赖")
@unittest.skipUnless(demo_toolchain(), "demo/framework.local.json 没配 DevEco 工具链：coding 等阶段过不了 harness 前置")
class ForegroundS6HandoffRecordsUse(unittest.TestCase):
    FEATURE = "LOCAL90124"

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        root = self.root = Path(self._tmp.name) / "proj"
        source = framework_under_test()
        shutil.copytree(source, root / "framework", ignore=shutil.ignore_patterns("node_modules", "state", "reports"))
        _winapi.CreateJunction(str((source / "harness" / "node_modules").resolve()),
                               str(root / "framework" / "harness" / "node_modules"))
        self.addCleanup(lambda: shutil.rmtree(root / "framework" / "harness" / "node_modules", ignore_errors=True))
        shutil.copy2(DEMO / "framework.config.json", root / "framework.config.json")
        for name in (".agents", ".cac", ".claude", ".codex", ".cursor", ".opencode"):
            shutil.copytree(DEMO / name, root / name)
        for name in ("AGENTS.md", "CLAUDE.md"):
            shutil.copy2(DEMO / name, root / name)
        shutil.copytree(DEV_EXT_ROOT, root / "doc" / "extensions")
        (root / "doc" / "extensions" / "manifest.yaml").write_text('schema_version: "2.0"\nkind: host\nplugins: {}\n', encoding="utf-8")
        k_mf = root / "doc" / "extensions" / "devops" / "knowledge" / "manifest.yaml"
        if not k_mf.exists():
            k_mf.parent.mkdir(parents=True, exist_ok=True)
            k_mf.write_text("entries: []\n", encoding="utf-8")
        (root / "framework.local.json").write_text(json.dumps({
            "schema_version": "1.0", "agent_adapter": "opencode", "toolchain": demo_toolchain()}), encoding="utf-8")
        self.fr = root / "doc" / "features" / self.FEATURE
        self.fr.mkdir(parents=True)

    def ext(self, *parts: str) -> Path:
        return self.root.joinpath("doc", "extensions", "devops", "base", *parts)

    def story_cli(self, *args: str, feature: str | None = None, when: datetime | None = None) -> subprocess.CompletedProcess:
        env = dict(os.environ)
        if when is not None:
            env["USAGE_NOW_ISO"] = when.astimezone(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
        return subprocess.run(["node", str(self.ext("skills", "story", "scripts", "core", "story-cli.mjs")), *args,
                               "--feature", feature or self.FEATURE, "--project-root", str(self.root), "--json"],
                              capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120, env=env)

    def story_ok(self, *args: str, feature: str | None = None, when: datetime | None = None) -> dict:
        p = self.story_cli(*args, feature=feature, when=when)
        self.assertEqual(0, p.returncode, p.stdout + p.stderr)
        return json.loads(p.stdout)

    def test_foreground_s6_handoff_settles_final_cu_phase_and_delivers_guidance(self) -> None:
        """S07 正常前台交回：S6 任务卡、SKILL 与六阶段作者知识均交付关键句；--prepare-scope 零开工；CU 末阶段(testing)随 next 自动结算。"""
        import yaml  # noqa: PLC0415
        handoff_sentence = "派实际工作前确认本轮起点。收到正式完成结果后，在交付、交回代码或新一轮改写之前，核本次使用记录已随成果写好。"
        self.assertIn(handoff_sentence, SKILL_MD.read_text(encoding="utf-8"))

        # 1) 真实 Story 走过 S1 -> import -> decide -> 蓝图准入 -> project/review -> publish --register 进入 S6
        t_story0 = datetime(2026, 11, 5, 9, 0, 0, tzinfo=timezone.utc)
        inbox = self.fr / "inbox" / "RR"
        inbox.mkdir(parents=True, exist_ok=True)
        (inbox / "prd.md").write_text("# 产品需求\n\n余额刷新按原生蓝图执行。\n", encoding="utf-8")
        (self.fr / "inbox" / ".classify.json").write_text('{"RR/prd.md":"RR"}', encoding="utf-8")
        self.story_ok("next", when=t_story0)
        self.story_ok("import")
        write_gaps(self.fr / "AR" / "story-src")
        ask = self.story_ok("next")
        if ask.get("question") and ask.get("basis"):
            self.story_ok("decide", "--id", ask["question"], "--basis", ask["basis"], "--choice", "confirm_scope", "--reply", "ok")

        access = self.ext("hooks", "shared", "framework-access.mjs")
        install_blueprint(self.root, self.FEATURE, access, judgements=[], exact=False, consume=True, projection=False)
        bp_file = self.fr / "blueprint" / "component-blueprint.yaml"
        bp = yaml.safe_load(bp_file.read_text(encoding="utf-8"))
        bp["discovery"]["inputs"]["knowledge_context"] = design_kit.knowledge_context(self.root, access)
        cand = bp_file.with_name("candidate.yaml")
        cand.write_text(yaml.safe_dump(bp, allow_unicode=True, sort_keys=False), encoding="utf-8")
        prep_bp = self.story_ok("review", "--prepare", "--candidate", str(cand), "--provider", "offline-s07-bp")
        rep_bp = self.root / prep_bp["reply"]
        rep_bp.parent.mkdir(parents=True, exist_ok=True)
        rep_bp.write_text(json.dumps({"items": [{**it, "disposition": "answered_with_evidence"}
                                                for it in bp["review_summary"]["questioning"]["items"]]},
                                     ensure_ascii=False, indent=2, default=str), encoding="utf-8")
        self.story_ok("review", "--receive", "--task", prep_bp["task"],
                      "--completion", json.dumps({"invocation": "inv-bp-s07", "state": "completed"}),
                      "--receipt", json.dumps({"status": "ok", "report_path": "reply.md", "blocker_count": 0,
                                               "sha256": hashlib.sha256(rep_bp.read_bytes()).hexdigest()}),
                      "--provider", "offline-s07-bp")
        self.story_ok("review", "--admit", "--candidate", prep_bp["candidate"])

        # 接受真实 CU 后按原生命令重建蓝图评审投影
        fixture = BLUEPRINT_FIXTURE / "doc" / "features" / "wallet-balance-refresh" / "balance-refresh" / "change-unit.yaml"
        cu_proc = subprocess.run(["node", "--input-type=module", "-e", ACCEPT_CHANGE_UNIT, str(self.root), str(access),
                                  self.FEATURE, str(fixture)], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300)
        self.assertEqual(0, cu_proc.returncode, cu_proc.stdout + cu_proc.stderr)
        cu = json.loads(cu_proc.stdout)["feature_id"]
        cu_dir = self.fr / "balance-refresh"
        wr = subprocess.run(
            ["node", "-r", "ts-node/register/transpile-only", "scripts/check-component-blueprint.ts",
             "--project-root", str(self.root), "--blueprint", self.FEATURE, "--write-review"],
            cwd=self.root / "framework" / "harness", capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120,
        )
        self.assertEqual(0, wr.returncode, wr.stdout + wr.stderr)

        # 完成 Story 成文 + 审查 + 登记（并核 idempotent 复登不再计一轮）
        self.story_ok("project")
        contract = json.loads((self.ext("skills", "story", "contracts", "story-chapters.json")).read_text(encoding="utf-8"))
        story_file = self.fr / "AR" / "story.md"
        story_txt = story_file.read_text(encoding="utf-8")
        bodies = {
            "背景": "用户返回首页查看最新余额。",
            "术语": "余额指可用账户额度。",
            "范围": "覆盖首页余额刷新，不涉及账单导出。",
            "业务方案": "调用查询接口更新卡片余额。",
            "业务流程": "```mermaid\nflowchart TD\n  A[进入首页] --> B[刷新余额]\n```",
            "功能说明": "首页显示当前账户余额与状态。",
            "异常与恢复": "查询超时保留上次缓存余额并提示重试。",
            "验收": "| 编号 | 场景与前置 | 触发动作 | 通过条件 | 预期结果 | 观察对象 | 负责方 |\n|---|---|---|---|---|---|---|\n| AC-001 | 首页 | 返回 | 余额刷新 | 展示最新余额 | 首页卡片 | WalletMain |",
            "交付与上线": "### 交付物\n\n| 交付物 | 给谁 | 做什么用 |\n|---|---|---|\n| 说明书 | 研发 | 对齐接口 |",
        }
        chapters = [f"<!-- story-build:chapter {ch['id']} -->\n## {ch['title']}\n\n{bodies[ch['title']]}\n"
                    for ch in contract["chapters"] if ch["id"] != "10-appendix"]
        tail = story_txt[story_txt.index("<!-- story-build:chapter 10-appendix -->"):].replace("<!-- 待写：附录 -->\n\n", "")
        for title, body in (("#### 10.1.1 端云接口", "按蓝图沿用余额查询接口。"),
                            ("#### 10.1.2 数据存储", "沿用本地缓存余额字段。"),
                            ("#### 10.1.3 配置项", "不新增配置项。"),
                            ("### 10.2 规约", "无新增激活规约义务。"),
                            ("### 10.3 埋点", "不涉及新增埋点事件。")):
            tail = tail.replace(title + "\n", f"{title}\n\n{body}\n")
        mat = json.loads((self.fr / "AR" / "story-src" / "materials.json").read_text(encoding="utf-8"))
        mat_rows = [f"| [{it.get('title') or it['id']}](<../{it['reading']['path']}>) | [原件](<../{it['source']['path']}>) | 余额刷新需求 |"
                    for it in mat["items"] if (it.get("reading") or {}).get("path") and (it.get("source") or {}).get("path")]
        tail = tail.replace("### 10.4 材料清单\n", "\n".join(["### 10.4 材料清单", "", "| 材料 | 来源 | 贡献 |", "|---|---|---|", *mat_rows, ""]))
        story_file.write_text(f"# {self.FEATURE} 首页余额刷新\n\n" + "\n".join(chapters) + "\n" + tail, encoding="utf-8")
        self.story_ok("project")
        self.story_ok("check")
        self.story_ok("review", "--prepare", "--reader", "unavailable", "--reason", "offline s07")
        self.story_ok("publish", "--register", when=t_story0 + timedelta(seconds=300))
        before_idemp = (self.root / "doc" / "usage.json").read_bytes()
        self.story_ok("publish", "--register", when=t_story0 + timedelta(seconds=350))
        self.assertEqual(before_idemp, (self.root / "doc" / "usage.json").read_bytes(), "相同内容重复登记不得补写一轮 Story")

        # 2) --prepare-scope 仅写候选范围，绝不记 CU usage 开工
        req_file = self.root / "doc" / "requirements" / "prd.md"
        req_file.parent.mkdir(parents=True, exist_ok=True)
        req_file.write_text("# 产品需求\n\n余额刷新按原生蓝图执行。\n", encoding="utf-8")
        prep = subprocess.run(
            ["node", "node_modules/ts-node/dist/bin.js", "--transpile-only", "scripts/goal-mode-entry.ts",
             "--project-root", str(self.root), "--feature", cu, "--prepare-scope",
             "--completion-target", "feature", "--requested-results", "余额刷新到位",
             "--requested-phases", "plan,testing", "--requirement-file", "doc/requirements/prd.md"],
            cwd=self.root / "framework" / "harness", capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120,
        )
        self.assertEqual(0, prep.returncode, prep.stdout + prep.stderr)
        self.assertFalse((cu_dir / ".usage-id").exists(), "--prepare-scope 不得启动 usage")

        s6_first = self.story_cli("next", "--json")
        self.assertEqual(0, s6_first.returncode, s6_first.stdout + s6_first.stderr)
        s6_json = json.loads(s6_first.stdout)
        self.assertEqual("S6", s6_json.get("stage"), s6_json)
        self.assertIn(handoff_sentence, s6_json.get("card") or "")
        kt = subprocess.run(
            ["node", str(KNOWLEDGE_TASK), "--project-root", str(self.root), "--action", "testing", "--audience", "author", "--feature", cu],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60,
        )
        self.assertEqual(0, kt.returncode, kt.stderr)
        self.assertIn(handoff_sentence, kt.stdout)

        # 3) 真实写入 CU 的 goal-run 活动与两阶段闭环（含末阶段 testing），不手工跑 update --close / finalize，只走 story-cli next 正常交回
        t_p0 = datetime(2026, 11, 5, 10, 0, 0, tzinfo=timezone.utc)
        t_p1 = datetime(2026, 11, 5, 10, 2, 0, tzinfo=timezone.utc)
        t_t0 = datetime(2026, 11, 5, 10, 3, 0, tzinfo=timezone.utc)
        t_t1 = datetime(2026, 11, 5, 10, 5, 30, tzinfo=timezone.utc)
        run_id = "run-20261105-cu1"
        run_dir = cu_dir / "goal-runs" / run_id
        run_dir.mkdir(parents=True, exist_ok=True)
        (run_dir / "manifest.json").write_text(json.dumps({
            "schema_version": "1.0",
            "feature": cu,
            "run_id": run_id,
            "report_dir": run_dir.relative_to(self.root).as_posix(),
            "phase_chain": ["plan", "testing"],
            "created_at": t_p0.isoformat().replace("+00:00", "Z"),
        }), encoding="utf-8")
        events = [
            {"type": "run_start", "ts": t_p0.isoformat().replace("+00:00", "Z"), "run_id": run_id},
            {"type": "agent_invoke_start", "ts": t_p0.isoformat().replace("+00:00", "Z"), "phase": "work-unit-author", "invoke_id": "wua-plan"},
            {"type": "agent_process_bound", "ts": t_p0.isoformat().replace("+00:00", "Z"), "phase": "work-unit-author",
             "invoke_id": "wua-plan", "started_at_ms": int(t_p0.timestamp() * 1000)},
            {"type": "phase_verdict", "ts": t_p1.isoformat().replace("+00:00", "Z"), "phase": "plan", "verdict": "PASS"},
            {"type": "agent_invoke_start", "ts": t_t0.isoformat().replace("+00:00", "Z"), "phase": "work-unit-author", "invoke_id": "wua-test", "purpose": "testing-evidence"},
            {"type": "agent_process_bound", "ts": t_t0.isoformat().replace("+00:00", "Z"), "phase": "work-unit-author",
             "invoke_id": "wua-test", "started_at_ms": int(t_t0.timestamp() * 1000)},
            {"type": "phase_verdict", "ts": t_t1.isoformat().replace("+00:00", "Z"), "phase": "testing", "verdict": "PASS"},
        ]
        (run_dir / "events.jsonl").write_text("".join(json.dumps(e) + "\n" for e in events), encoding="utf-8")
        req_p = run_dir / "phases" / "work-unit-author" / "wua-plan" / "request-e1.json"
        req_p.parent.mkdir(parents=True, exist_ok=True)
        req_p.write_text(json.dumps({
            "invoke_id": "wua-plan", "write_boundary": {"executionRole": "author", "domains": [{"owner": "plan", "path": "p"}]},
            "context": {"phase": "work-unit-author", "chain": ["plan"]},
        }), encoding="utf-8")
        for ph, when_dt, gate in (("plan", t_p1, "3.0.0:p111"), ("testing", t_t1, "3.1.0:t222")):
            rep = cu_dir / ph / "reports"
            rep.mkdir(parents=True, exist_ok=True)
            rcp = cu_dir / ph / "phase-completion-receipt.md"
            rcp.write_text(f"# {cu} {ph}\n", encoding="utf-8")
            (rep / "summary.json").write_text(json.dumps({
                "verdict": "PASS", "closure_status": "closed", "phase": ph, "feature": cu, "run_id": run_id,
                "gate_fingerprint": gate,
                "closure_commit": {
                    "schema_version": "1.0", "committed_at": when_dt.isoformat().replace("+00:00", "Z"),
                    "receipt_path": rcp.relative_to(self.root).as_posix(),
                    "evidence_manifest_path": (rep / "phase-evidence-manifest.json").relative_to(self.root).as_posix(),
                },
            }), encoding="utf-8")
        design_kit.write_native_evidence(self.root, cu, ["plan", "testing"], access)
        fut = (datetime.now(timezone.utc) + timedelta(days=3)).timestamp()
        os.utime(cu_dir / "plan" / "reports" / "summary.json", (fut, fut))

        s6_done = self.story_cli("next", "--json")
        self.assertEqual(0, s6_done.returncode, s6_done.stdout + s6_done.stderr)
        cu_stamp = (cu_dir / ".usage-id").read_text(encoding="utf-8").strip()
        cu_node = usage(self.root)["requirements"][f"{cu}-{cu_stamp}"]
        self.assertEqual({"plan": {"spent": 120}, "testing": {"spent": 150}}, cu_node["steps"])
        self.assertEqual("3.1.0", cu_node["fw"], "最后完成阶段为 testing(3.1.0)，旧报告更大 mtime 不得回拨为 3.0.0")
        before_bytes = (self.root / "doc" / "usage.json").read_bytes()
        s6_again = self.story_cli("next")
        self.assertEqual(0, s6_again.returncode, s6_again.stdout + s6_again.stderr)
        self.assertEqual(before_bytes, (self.root / "doc" / "usage.json").read_bytes(), "重复 next 不得重复计账")
        # 正常 dispatch 接回与 next --preview 均不重复加账，--preview 对未动字节零写入
        disp_done = self.story_cli("dispatch", "--feature", cu)
        self.assertEqual(0, disp_done.returncode, disp_done.stdout + disp_done.stderr)
        self.assertEqual(before_bytes, (self.root / "doc" / "usage.json").read_bytes())
        prev_s6 = self.story_cli("next", "--preview")
        self.assertEqual(0, prev_s6.returncode, prev_s6.stdout + prev_s6.stderr)
        self.assertEqual(before_bytes, (self.root / "doc" / "usage.json").read_bytes())


if __name__ == "__main__":
    unittest.main()
