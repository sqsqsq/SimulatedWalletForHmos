"""使用记录（core/usage.mjs）契约验证：身份件与复合键、完成态与累计耗时、版本与自报身份、两文件写入保护。

在隔离临时工程里放置 framework 树与原生 summary / evidence，通过 Node CLI（`usage.mjs`）调用，不触碰维护仓的
doc/usage.json；Story 的开始与登记走真实 `story-cli.mjs`（`next` / `publish --register`），不自垫登记状态。
阶段起止时刻由 `USAGE_NOW_ISO` 注入时钟或实机时间产生。
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import stat
import subprocess
import sys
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
STORY_CLI = CORE / "story-cli.mjs"
STATS = DEV_EXT / "base" / "skills" / "story-stats" / "scripts" / "stats.py"
CHAPTERS = json.loads((DEV_EXT / "base" / "skills" / "story" / "contracts" / "story-chapters.json").read_text(encoding="utf-8"))["chapters"]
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
                    gate: str = "3.0.0:e88e81fec381", native_shape: bool = False) -> None:
        """原生 summary 的闭环态。`native_shape` 为真时按原生 summary 的完整形状写：带 phase / feature 身份，
        closure_commit 带 receipt_path 与 evidence_manifest_path（各自指向盘上真实存在的回执与原生证据清单）：
        缺回执即「旧关闭」。"""
        commit = {"schema_version": "1.0", "committed_at": native(when)} if when else {}
        if when and native_shape:
            receipt_file = self.fr(feature) / phase / "phase-completion-receipt.md"
            receipt_file.parent.mkdir(parents=True, exist_ok=True)
            receipt_file.write_text(f"# {feature} {phase} 阶段完成回执\n\n闭环提交于 {native(when)}。\n", encoding="utf-8")
            commit["receipt_path"] = receipt_file.relative_to(self.root).as_posix()
            commit["evidence_manifest_path"] = (self.reports(phase, feature) / "phase-evidence-manifest.json").relative_to(self.root).as_posix()
        (self.reports(phase, feature) / "summary.json").write_text(json.dumps({
            "verdict": "PASS", "closure_status": "closed" if when else "open", "gate_fingerprint": gate,
            **({"phase": phase, "feature": feature} if native_shape else {}),
            **({"closure_commit": commit} if when else {})}), encoding="utf-8")
        if when:
            design_kit.write_native_evidence(self.root, feature, list(PHASES[:PHASES.index(phase) + 1]), ACCESS)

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

    def git(self, *args: str) -> None:
        subprocess.run(["git", "-C", str(self.root), *args], check=True, capture_output=True, env=self.env)

    def story_cli(self, *args: str, feature: str = "AR1", when: datetime | None = None) -> dict:
        """真实 `story-cli.mjs` 入口（产品自己的 Story 推进与登记命令）：退出码、它输出的 JSON 与原始输出。"""
        env = dict(self.env)
        if when is not None:
            env["USAGE_NOW_ISO"] = native(when)
        proc = subprocess.run(
            ["node", str(STORY_CLI), *args, "--feature", feature, "--project-root", str(self.root), "--json"],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180, env=env)
        lines = [ln for ln in proc.stdout.splitlines() if ln.strip().startswith("{")]
        return {"code": proc.returncode, "out": json.loads(lines[-1]) if lines else {},
                "raw": (proc.stdout or "") + (proc.stderr or "")}

    def story_ok(self, *args: str, feature: str = "AR1", when: datetime | None = None) -> dict:
        said = self.story_cli(*args, feature=feature, when=when)
        self.assertEqual(0, said["code"], said["raw"])
        return said["out"]

    def story_workspace(self, feature: str) -> None:
        """真实需求工作区：收件箱一份产品需求；未装扩展的工程按既有做法放空的宿主与业务知识清单。"""
        inbox = self.fr(feature) / "inbox" / "RR"
        inbox.mkdir(parents=True, exist_ok=True)
        (inbox / "prd.md").write_text("# 产品需求\n\n初始需求正文。\n", encoding="utf-8")
        (self.fr(feature) / "inbox" / ".classify.json").write_text('{"RR/prd.md":"RR"}', encoding="utf-8")
        for path, text in ((self.root / "doc" / "extensions" / "manifest.yaml", 'schema_version: "2.0"\nkind: host\nplugins: {}\n'),
                           (self.root / "doc" / "extensions" / "devops" / "knowledge" / "manifest.yaml", "entries: []\n")):
            if not path.exists():
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(text, encoding="utf-8")

    def facts(self) -> dict:
        """最终消费者：真实 `story-stats` 事实层只读 usage 字节与 Git 给出的逐需求事实（维护报告由它成文）。"""
        proc = subprocess.run([sys.executable, str(STATS), "collect", "--project-root", str(self.root)],
                              capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120, env=self.env)
        said = json.loads(proc.stdout)
        self.assertTrue(said.get("ok"), proc.stdout + proc.stderr)
        facts_file = Path(said["facts"])
        self.addCleanup(shutil.rmtree, facts_file.parent, True)
        return json.loads(facts_file.read_text(encoding="utf-8"))

    def cli_write_denied(self, target: Path, *args: str, payload: dict | None = None,
                         when: datetime | None = None) -> subprocess.CompletedProcess:
        """经真实 CLI 跑一条记录动作；目标文件的只读位让这次真实写入被操作系统拒绝（零测试钩子）。"""
        self.assertTrue(target.is_file(), f"预置写入失败目标不存在：{target}")
        target.chmod(stat.S_IREAD)
        try:
            return self._run_usage_text(*args, payload=payload, when=when)
        finally:
            target.chmod(stat.S_IREAD | stat.S_IWRITE)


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
    def admit_blueprint(self, feature: str) -> None:
        """蓝图经真实 `review --prepare/--receive/--admit` 准入：夹具只按质询合同逐条回一份答复。"""
        import yaml  # noqa: PLC0415
        design_kit.install_blueprint(self.root, feature, ACCESS, judgements=[], exact=False, consume=True, projection=False)
        bp_file = self.fr(feature) / "blueprint" / "component-blueprint.yaml"
        bp = yaml.safe_load(bp_file.read_text(encoding="utf-8"))
        bp["discovery"]["inputs"].pop("knowledge_context", None)
        cand = bp_file.with_name("candidate.yaml")
        cand.write_text(yaml.safe_dump(bp, allow_unicode=True, sort_keys=False), encoding="utf-8")
        prep = self.story_ok("review", "--prepare", "--candidate", str(cand), "--provider", "offline-usage-bp-reader", feature=feature)
        reply = self.root / prep["reply"]
        reply.parent.mkdir(parents=True, exist_ok=True)
        reply.write_text(json.dumps({"items": [{**it, "disposition": "answered_with_evidence"}
                                              for it in bp["review_summary"]["questioning"]["items"]]},
                                    ensure_ascii=False, indent=2, default=str), encoding="utf-8")
        self.story_ok("review", "--receive", "--task", prep["task"],
                      "--completion", json.dumps({"invocation": f"inv-bp-{feature}", "state": "completed"}),
                      "--receipt", json.dumps({"status": "ok", "report_path": "reply.md", "blocker_count": 0,
                                               "sha256": hashlib.sha256(reply.read_bytes()).hexdigest()}),
                      "--provider", "offline-usage-bp-reader", feature=feature)
        self.story_ok("review", "--admit", "--candidate", prep["candidate"], feature=feature)

    def author_story(self, feature: str) -> None:
        """把 `story-cli project` 给的十章骨架按章节合同写全（夹具作者），再由真实 `project` 与 `check` 核。"""
        story_file = self.fr(feature) / "AR" / "story.md"
        text = story_file.read_text(encoding="utf-8")
        tail = text[text.index("<!-- story-build:chapter 10-appendix -->"):]
        bodies = {
            "背景": "单日消费限额保护账户安全，超限即拒绝。",
            "术语": "单日限额指自然日累计支付上限，就近一句话说明即可。",
            "范围": "本需求覆盖单日限额校验与超限提示，不涉及年度限额。",
            "业务方案": "### 方案规则\n\n采用前置校验拦截超限请求，保障资金安全。",
            "业务流程": "### 消费与限额流转\n\n消费请求先核限额再扣款：\n\n```mermaid\nflowchart TD\n  A[提交消费] --> B{未超限}\n  B -->|是| C[扣款成功]\n  B -->|否| D[提示超限]\n```\n\n结果未知时按原单号查询终态，不重发支付。",
            "功能说明": "### 限额校验\n\n超出日限额时拒绝支付并展示具体差额。",
            "异常与恢复": "查询无回应时保留原请求号等待查询确认，禁止重发扣款。",
            "验收": "### 验收条目\n\n| 编号 | 场景与前置 | 触发动作 | 通过条件 | 预期结果 | 观察对象 | 负责方 |\n|---|---|---|---|---|---|---|\n| AC-1 | 设置日限额 100 元 | 提交 120 元消费 | 页面提示超出日限额且账户余额未扣减 | 提示超出日限额且未扣款 | 消费结果页与余额 | 钱包客户端与服务端 |",
            "交付与上线": "### 交付物\n\n| 交付物 | 给谁 | 做什么用 |\n|---|---|---|\n| 限额功能说明 | 评审人 | 核对业务行为与验收 |",
        }
        chapters = [f"<!-- story-build:chapter {ch['id']} -->\n## {ch['title']}\n\n{bodies[ch['title']]}\n"
                    for ch in CHAPTERS if ch["id"] != "10-appendix"]
        materials = json.loads((self.fr(feature) / "AR" / "story-src" / "materials.json").read_text(encoding="utf-8"))
        tail = tail.replace("<!-- 待写：附录 -->\n\n", "")
        for title, body in (("#### 10.1.1 端云接口", "按蓝图沿用既有消费鉴权接口。"),
                            ("#### 10.1.2 数据存储", "沿用账户日限额本地字段。"),
                            ("#### 10.1.3 配置项", "限额值由账户设置页写入既有字段，本需求不新增配置项。"),
                            ("### 10.2 规约", "无新增激活规约义务。"),
                            ("### 10.3 埋点", "不涉及新增埋点事件。")):
            self.assertIn(title + "\n", tail)
            tail = tail.replace(title + "\n", f"{title}\n\n{body}\n")
        rows = [f"| [{it.get('title') or it['id']}](<../{it['reading']['path']}>) | [原件](<../{it['source']['path']}>) | 采用日限额校验规则 |"
                for it in materials["items"] if (it.get("reading") or {}).get("path") and (it.get("source") or {}).get("path")]
        tail = tail.replace("### 10.4 材料清单\n", "\n".join(["### 10.4 材料清单", "", "| 材料 | 来源 | 贡献 |", "|---|---|---|", *rows, ""]))
        story_file.write_text(f"# {feature} 单日消费限额\n\n" + "\n".join(chapters) + "\n" + tail, encoding="utf-8")
        self.story_ok("project", feature=feature)
        self.assertTrue(self.story_ok("check", feature=feature).get("ok"))

    def receive_story_review(self, feature: str) -> None:
        """真实 `review --prepare/--receive`：夹具读者按报告合同回一份通过件（只验件协议，不签语义）。"""
        prep = self.story_ok("review", "--prepare", "--reader", "task", feature=feature)
        report = self.root / prep["report"]
        report.parent.mkdir(parents=True, exist_ok=True)
        report.write_text(f"content_key: {prep['contentKey']}\nconclusion: pass\nenhance_figures: none\n\n"
                          "## 第一章首答\n\n首章说明了单日消费限额保护账户安全与超限拦截口径。\n\n"
                          "## 审查发现\n\n- 逻辑与边界完整。\n", encoding="utf-8")
        self.story_ok("review", "--receive", "--task", prep["task"],
                      "--completion", json.dumps({"invocation": f"inv-story-{feature}", "state": "completed"}),
                      "--receipt", json.dumps({"status": "ok", "report_path": Path(prep["report"]).name, "blocker_count": 0,
                                               "sha256": hashlib.sha256(report.read_bytes()).hexdigest()}),
                      "--executor", "offline-usage-story-reader", feature=feature)

    def walk_to_skeleton(self, feature: str, when: datetime) -> None:
        """真实 `story-cli` 走到十章骨架：`next` 记本轮 begin、import、材料确认、蓝图准入、project。"""
        self.story_workspace(feature)
        self.story_ok("next", feature=feature, when=when)
        self.story_ok("import", feature=feature)
        design_kit.write_gaps(self.fr(feature) / "AR" / "story-src")
        ask = self.story_ok("next", feature=feature)
        if ask.get("question") and ask.get("basis"):
            self.story_ok("decide", "--id", ask["question"], "--basis", ask["basis"], "--choice", "confirm_scope",
                          "--reply", "ok", feature=feature)
        self.admit_blueprint(feature)
        self.story_ok("project", feature=feature)

    def finish_story(self, feature: str) -> None:
        """把骨架写成可登记的 Story 并收件独立审查（真实 project / check / review）。"""
        self.author_story(feature)
        self.receive_story_review(feature)

    def test_story_runs_from_its_begin_to_each_successful_registration(self) -> None:
        feature = "LOCAL90081"
        # 起点：真实 next（产品自己的 Story 推进）记下这一轮 begin
        self.walk_to_skeleton(feature, T0)
        key = self.key(feature)
        self.assertEqual(native(T0), self.story_start(feature))
        self.assertNotIn("story", self.steps(feature))

        # 反例：Story 还没成文，真实 publish --register 拒绝登记 → 不产生完成，起点留着
        refused = self.story_cli("publish", "--register", feature=feature, when=T0 + timedelta(seconds=100))
        self.assertNotEqual(0, refused["code"], refused["raw"])
        self.assertIn("登记阻塞", refused["raw"])
        self.assertNotIn("story", self.steps(feature))
        self.assertEqual(native(T0), self.story_start(feature))

        # 正例：成文并收件独立审查后真实登记成功 → 从 begin 到登记成功计时
        self.finish_story(feature)
        reg = self.story_cli("publish", "--register", feature=feature, when=T0 + timedelta(seconds=900))
        self.assertEqual((0, True), (reg["code"], reg["out"].get("ok")), reg["raw"])
        self.assertEqual({"spent": 900}, self.steps(feature)["story"])
        self.assertEqual("absent", self.story_start(feature))

        # 重复消费与以后的未知轮：同一次登记再跑一遍，本地运行态已没有可靠起点 → 已计的账不动
        again = self.story_cli("publish", "--register", feature=feature, when=T0 + timedelta(seconds=950))
        self.assertEqual((0, True), (again["code"], again["out"].get("idempotent")), again["raw"])
        self.assertEqual({"spent": 900}, self.steps(feature)["story"])

        # 版本按最后一次活动读取：ext 取真实插件清单；fw 随最后一份阶段 summary 的门禁指纹
        node = self.node(feature)
        manifest = (DEV_EXT / "manifest.yaml").read_text(encoding="utf-8")
        self.assertIn(f'version: "{node["ext"]}"' if f'version: "{node["ext"]}"' in manifest else f"version: {node['ext']}", manifest)
        self.assertIsNone(node["fw"])
        self.close_phase("spec", T0 + timedelta(seconds=1000), feature=feature, gate="3.0.0:aaaa")
        self.call("refresh", feature=feature)
        self.assertEqual("3.0.0", self.node(feature)["fw"])
        self.close_phase("plan", T0 + timedelta(seconds=1100), feature=feature, gate="3.1.0:bbbb")
        self.call("refresh", feature=feature)
        self.assertEqual("3.1.0", self.node(feature)["fw"])

        # 无开始：另一需求走到可登记，本地运行态丢了（不入库的运行态）→ 登记成功也只记完成行，耗时是缺口
        other = "LOCAL90082"
        self.walk_to_skeleton(other, T0)
        self.finish_story(other)
        self.state_file.unlink()
        reg = self.story_cli("publish", "--register", feature=other, when=T0 + timedelta(seconds=600))
        self.assertEqual((0, True), (reg["code"], reg["out"].get("ok")), reg["raw"])
        self.assertEqual({}, self.steps(other)["story"])

        # 最终消费者：story-stats 事实层从 usage 字节读到的逐需求事实与汇总
        self.git("init", "-q")
        facts = self.facts()
        row = next(r for r in facts["requirements"] if r["key"] == key)
        self.assertEqual({"story": {"spent": 900}}, row["steps"])
        self.assertEqual((node["ext"], "3.1.0"), (row["ext"], row["fw"]))
        self.assertEqual({"completed": 2, "timed": 1, "spent_total": 900}, facts["summary"]["steps"]["story"])


class TheExtensionClosesTheStep(UsageCase):
    PHASES = ("spec", "plan", "coding", "review", "ut", "testing")

    def test_every_phase_can_be_the_last_one_through_the_cli(self) -> None:
        for phase in self.PHASES:
            with self.subTest(phase=phase):
                feature = f"F-{phase}"
                begun = self._run_usage_text("--project-root", str(self.root), "--feature", feature, "--begin", "--step", phase)
                self.assertEqual(0, begun.returncode, begun.stderr)
                self.close_phase(phase, datetime.now(timezone.utc), feature=feature, native_shape=True)
                out = self.finalize(phase, feature=feature)
                self.assertEqual(0, out.returncode, out.stderr)
                said = json.loads(out.stdout)
                self.assertEqual((phase, False), (said["phase"], said["timing_gap"]))
                self.assertIsInstance(said["recorded"]["spent"], int)
                self.assertEqual(said["recorded"], self.steps(feature)[phase])
        self.assertFalse(self.state_file.exists())

        # 未闭拒：阶段 summary 还 open（没有当前有效的原生闭环）→ 真 finalize 拒绝，零记录
        self.at_time("begin", "ut", T0)
        self.close_phase("ut", None)
        out = self.finalize("ut", when=T0 + timedelta(seconds=10))
        self.assertNotEqual(0, out.returncode)
        self.assertIn("还没有当前有效的原生闭环", out.stdout)
        self.assertIn("先完成阶段", out.stderr)
        self.assertNotIn("已闭环", out.stderr)
        self.assertNotIn("ut", self.steps())

        # 旧关闭：闭环记的回执已不在（当前 receipt 缺失）→ 同样拒；补回当前回执后照常结算
        self.close_phase("ut", T0 + timedelta(seconds=20), native_shape=True)
        receipt = self.fr() / "ut" / "phase-completion-receipt.md"
        gone = receipt.with_name("phase-completion-receipt.md.gone")
        receipt.rename(gone)
        out = self.finalize("ut", when=T0 + timedelta(seconds=30))
        self.assertNotEqual(0, out.returncode)
        self.assertIn("还没有当前有效的原生闭环", out.stdout)
        self.assertNotIn("ut", self.steps())
        gone.rename(receipt)
        fin = self.at_time("finalize", "ut", T0 + timedelta(seconds=40))
        self.assertEqual((True, False, {"spent": 20}), (fin["ok"], fin["timing_gap"], fin["recorded"]), fin)

        # 毫秒级算到最终关闭：起点 .900、闭环落在 1500s、1800.1s 才来收尾 → 1499；只读刷新不结算，重试不重复计
        self.at_time("begin", "spec", T0 + timedelta(milliseconds=900))
        self.trace("spec", T0 + timedelta(seconds=1200))
        self.close_phase("spec", T0 + timedelta(seconds=1500), native_shape=True)
        for _ in range(2):
            self.call("refresh")
        self.assertNotIn("spec", self.steps())
        fin = self.at_time("finalize", "spec", T0 + timedelta(seconds=1800, milliseconds=100))
        self.assertEqual({"spent": 1499}, fin["recorded"])
        self.at_time("finalize", "spec", T0 + timedelta(seconds=2500))
        self.assertEqual({"spent": 1499}, self.steps()["spec"])
        self.assertFalse(self.state_file.exists())

        # 重做保最早时刻：未收尾的轮次再 begin 不改最早起点，最终从最早起点算到最终关闭
        self.at_time("begin", "plan", T0, feature="AR2")
        self.close_phase("plan", T0 + timedelta(seconds=2143), feature="AR2", native_shape=True)
        self.call("refresh", feature="AR2")
        self.at_time("begin", "plan", T0 + timedelta(seconds=2200), feature="AR2")
        self.close_phase("plan", T0 + timedelta(seconds=5046), feature="AR2", native_shape=True)
        fin = self.at_time("finalize", "plan", T0 + timedelta(seconds=5100), feature="AR2")
        self.assertEqual({"spent": 5046}, fin["recorded"])

        # 无可靠开始：有真闭环但没跑 begin → 完成行照记、回执披露 timing_gap，不拿关闭时刻反推
        self.at_time("begin", "story", T0, feature="AR3")
        self.close_phase("review", T0 + timedelta(seconds=60), feature="AR3", native_shape=True)
        fin = self.at_time("finalize", "review", T0 + timedelta(seconds=90), feature="AR3")
        self.assertEqual((True, True, {}), (fin["ok"], fin["timing_gap"], fin["recorded"]), fin)
        self.assertIn("没有开始记录", fin["note"])

    def test_failures_converge_by_retrying_the_finalize(self) -> None:
        # 真实写失败（usage.json 只读）：诊断点名文件、原因与重跑办法；旧字节不动；pending 只带本次结算的变化
        self.at_time("begin", "story", T0, feature="R1")
        self.at_time("begin", "plan", T0, feature="R1")
        self.close_phase("plan", T0 + timedelta(seconds=10), feature="R1", native_shape=True)
        self.assertTrue(self.at_time("finalize", "plan", T0 + timedelta(seconds=12), feature="R1")["ok"])
        self.at_time("begin", "spec", T0 + timedelta(seconds=20), feature="R1")
        self.close_phase("spec", T0 + timedelta(seconds=50), feature="R1", native_shape=True)
        before = self.record.read_bytes()
        out = self.cli_write_denied(self.record, "--project-root", str(self.root), "--feature", "R1",
                                    "--finalize", "--phase", "spec", when=T0 + timedelta(seconds=60))
        self.assertEqual(1, out.returncode)
        said = json.loads(out.stdout)
        self.assertFalse(said["ok"])
        self.assertTrue(any("usage.json 写不进去" in e and "原文件保持不变" in e and "重跑原操作即可补记" in e
                            for e in said["errors"]), said)
        self.assertIn("[usage] usage.json 写不进去", out.stderr)
        self.assertIn("重跑同一条收尾命令", out.stderr)
        self.assertNotIn("还没有当前有效的原生闭环", out.stdout + out.stderr)
        self.assertEqual(before, self.record.read_bytes())
        self.assertNotIn("spec", self.steps("R1"))
        self.assertEqual({"spec": {"spent": 30}}, self.state()[self.key("R1")]["pending"])
        # 重跑同一条收尾命令：恰好结算一次，pending 清空
        for k in range(2):
            fin = self.at_time("finalize", "spec", T0 + timedelta(seconds=90 + k), feature="R1")
            self.assertEqual((True, {"spent": 30}), (fin["ok"], fin["recorded"]), fin)
        self.assertEqual({"spent": 30}, self.steps("R1")["spec"])
        self.assertNotIn("pending", self.state().get(self.key("R1"), {}))

        # 真实写失败（本地运行态只读）：诊断点名 .usage-state.json；记录不动；修好后重跑收敛恰好一次
        self.at_time("begin", "ut", T0, feature="R2")
        self.close_phase("ut", T0 + timedelta(seconds=30), feature="R2", native_shape=True)
        before = self.record.read_bytes()
        out = self.cli_write_denied(self.state_file, "--project-root", str(self.root), "--feature", "R2",
                                    "--finalize", "--phase", "ut", when=T0 + timedelta(seconds=40))
        self.assertEqual(1, out.returncode)
        said = json.loads(out.stdout)
        self.assertTrue(any(".usage-state.json 写不进去" in e and "原文件保持不变" in e and "重跑原操作即可补记" in e
                            for e in said["errors"]), said)
        self.assertEqual(before, self.record.read_bytes())
        self.assertNotIn("ut", self.steps("R2"))
        for k in range(2):
            fin = self.at_time("finalize", "ut", T0 + timedelta(seconds=90 + k), feature="R2")
            self.assertEqual((True, {"spent": 30}), (fin["ok"], fin["recorded"]), fin)

        # 锁打不开（被目录占用）：已闭环却写不进去，诊断说 I/O 原因而不是「还没闭环」；移开占用后重跑同一条命令补记
        self.at_time("begin", "coding", T0, feature="R3")
        self.close_phase("coding", T0 + timedelta(seconds=20), feature="R3", native_shape=True)
        lock = self.record.with_name("usage.json.lock")
        lock.unlink(missing_ok=True)
        lock.mkdir()
        out = self.finalize("coding", feature="R3", when=T0 + timedelta(seconds=25))
        self.assertNotEqual(0, out.returncode)
        self.assertIn("usage.json.lock 打不开", out.stdout)
        self.assertNotIn("还没有当前有效的原生闭环", out.stdout + out.stderr)
        self.assertIn("重跑同一条收尾命令", out.stderr)
        lock.rmdir()
        fin = self.at_time("finalize", "coding", T0 + timedelta(seconds=30), feature="R3")
        self.assertEqual((True, {"spent": 20}), (fin["ok"], fin["recorded"]), fin)

        # update close 的真实写失败重试：轮次只落一次
        self.at_time("begin", "story", T0, feature="R4")
        self.update_record("u1", T0, T0 + timedelta(seconds=120), feature="R4")
        out = self.cli_write_denied(self.record, "--project-root", str(self.root),
                                    payload={"action": "close", "step": None, "feature": "R4"},
                                    when=T0 + timedelta(seconds=130))
        self.assertFalse(json.loads(out.stdout)["ok"])
        self.assertNotIn("story update", self.steps("R4"))
        self.call("close", None, feature="R4")
        self.call("refresh", feature="R4")
        self.assertEqual({"spent": 120, "rounds": 1}, self.steps("R4")["story update"])


class VersionsAndIdentity(UsageCase):
    def test_the_self_report_is_taken_once_and_story_needs_it(self) -> None:
        # 起点：真实 next 建身份与 Story 状态；自报缺口由真实 refresh 的回执披露
        self.story_workspace("AR1")
        self.story_ok("next", when=T0)
        out = self.call("refresh")
        self.assertTrue(out["pending_identity"], out)
        self.assertIn(".usage-input.json", out["note"])
        self.assertEqual((None, None), (self.node()["agent"], self.node()["model"]))
        # 首次有效交付：自报件带 BOM、模型是中文，经带 BOM 的真实 stdin 收下；未知项保持 null
        path = self.fr() / ".usage-input.json"
        path.write_bytes(b"\xef\xbb\xbf" + json.dumps({"agent": None, "model": "深度求索-M4"}, ensure_ascii=False).encode("utf-8"))
        said = json.loads(self._run_usage("--project-root", str(self.root),
                                          stdin_bytes=b'\xef\xbb\xbf{"action": "refresh", "feature": "AR1"}').stdout)
        self.assertEqual((True, False), (said["ok"], said["pending_identity"]), said)
        self.assertEqual((None, "深度求索-M4"), (self.node()["agent"], self.node()["model"]))
        self.assertFalse(path.exists())
        # 再交付一次：已知项固定不覆盖，未知项这次补上
        path.write_text(json.dumps({"agent": "深度求索", "model": "别的模型"}, ensure_ascii=False), encoding="utf-8")
        self.call("refresh")
        self.assertEqual(("深度求索", "深度求索-M4"), (self.node()["agent"], self.node()["model"]))
        # Story 需要它：没有 Story 状态的需求不催自报
        out = self.at_time("begin", "spec", T0, feature="AR2")
        self.assertEqual((True, False), (out["ok"], out["pending_identity"]), out)
        self.assertEqual((None, None), (self.node("AR2")["agent"], self.node("AR2")["model"]))
        # 真实 stdin 的中文需求编号：中文确实进了记录
        said = json.loads(self._run_usage("--project-root", str(self.root),
                                          stdin_bytes='{"action": "begin", "step": "story", "feature": "需求一"}'.encode("utf-8")).stdout)
        self.assertTrue(said["ok"], said)
        self.assertTrue(said["requirement"].startswith("需求一-"), said)
        self.assertIn(said["requirement"], self.usage()["requirements"])
        # 最终消费者：story-stats 事实层读到的身份（已自报的不再是缺口，没自报的仍是）
        self.git("init", "-q")
        rows = {r["number"]: r for r in self.facts()["requirements"]}
        self.assertEqual(("深度求索", "深度求索-M4"), (rows["AR1"]["agent"], rows["AR1"]["model"]))
        self.assertNotIn("身份未知", rows["AR1"]["gaps"])
        self.assertIn("身份未知", rows["AR2"]["gaps"])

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
        # 权限拒绝安全：锁文件只读 → 真 ensure 拒绝，doc/ 下不留记录也不留临时件；恢复后照常建表
        lock = self.record.with_name("usage.json.lock")
        lock.parent.mkdir(parents=True)
        lock.write_text("", encoding="utf-8")
        lock.chmod(stat.S_IREAD)
        out = self.call("ensure", feature=None)
        self.assertFalse(out["ok"])
        self.assertTrue(any("usage.json.lock 打不开" in e for e in out["errors"]), out)
        self.assertEqual(["usage.json.lock"], sorted(p.name for p in self.record.parent.iterdir()))
        lock.chmod(stat.S_IREAD | stat.S_IWRITE)
        lock.unlink()
        # 实际 ensure：首次建出空表
        out = self.call("ensure", feature=None)
        self.assertEqual((True, True), (out["ok"], out["changed"]), out)
        self.assertEqual({"schema": 1, "requirements": {}}, self.usage())
        # 重试与已有内容都不改旧字节
        self.at_time("begin", "story", T0)
        before = self.record.read_bytes()
        for _ in range(2):
            out = self.call("ensure", feature=None)
            self.assertEqual((True, False), (out["ok"], out["changed"]), out)
        self.assertEqual(before, self.record.read_bytes())
        # 坏、冲突、旧合同：真实 init 拒绝并点名，原字节不改
        old = ('{"schema": 1, "requirements": {"AR1": {"name": "甲", "version": null, "features": ["AR1"], '
               '"fw": null, "ext": null, "agent": null, "model": null, "steps": {}}}}')
        for text, said in (("{坏", "不是合法 JSON"), ('<<<<<<< HEAD\n{}\n=======\n{}\n>>>>>>> x\n', "冲突标记"), (old, "旧合同")):
            with self.subTest(said):
                self.record.write_text(text, encoding="utf-8")
                out = self.call("init")
                self.assertFalse(out["ok"])
                self.assertTrue(any(said in e for e in out["errors"]), out)
                self.assertEqual(text, self.record.read_text(encoding="utf-8"))
        # 建表入口同样不改坏记录
        out = self.call("ensure", feature=None)
        self.assertFalse(out["ok"])
        self.assertTrue(any("旧合同" in e for e in out["errors"]), out)
        self.assertEqual(old, self.record.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
