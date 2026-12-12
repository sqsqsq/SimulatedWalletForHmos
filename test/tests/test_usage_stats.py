"""使用统计（story-stats）按 V5：真实临时 Git 仓 + 真实脚本入口，核 usage 变更归属、混合提交、merge、缺口，
以及统计只读 usage 与 Git——没有需求目录的独立代码仓也能统计，现场缺了或坏了不影响，缺的步骤不替记录端补。"""
from __future__ import annotations

import hashlib
import importlib.util
import io
import json
from datetime import datetime, timezone
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

from ext_workspace import DEV_EXT, link_framework
import shared_state

STATS = DEV_EXT / "base" / "skills" / "story-stats" / "scripts" / "stats.py"


def _load_stats_cli():
    spec = importlib.util.spec_from_file_location("story_stats_cli", STATS)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


_STATS_CLI = _load_stats_cli()
A, B, C = "AR1-20261001T010000.000Z", "DTS22-20261002T010000.000Z", "AR333-20261003T010000.000Z"


def node(steps: dict | None = None, agent="opencode", model="m-a") -> dict:
    return {"ext": "1.9.9", "fw": "3.0.0", "agent": agent, "model": model, "steps": steps or {}}


def usage(reqs: dict) -> str:
    return json.dumps({"schema": 1, "requirements": reqs}, ensure_ascii=False, indent=2) + "\n"


def moment(text: str) -> datetime:
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


class GitRepo(unittest.TestCase):
    @classmethod
    def make_repo(cls) -> Path:
        cls._tmp = tempfile.TemporaryDirectory()
        cls.root = root = Path(cls._tmp.name) / "repo"
        root.mkdir()
        cls.git("init", "-q", "-b", "main")
        (root / "framework.config.json").write_text(json.dumps({"project_name": "示例工程"}), encoding="utf-8")
        return root

    @classmethod
    def tearDownClass(cls) -> None:
        cls._tmp.cleanup()

    @staticmethod
    def env(author=("Alice", "alice@x"), at="2026-10-01T09:00:00+08:00") -> dict:
        return {**os.environ, "GIT_AUTHOR_NAME": author[0], "GIT_AUTHOR_EMAIL": author[1], "GIT_AUTHOR_DATE": at,
                "GIT_COMMITTER_NAME": author[0], "GIT_COMMITTER_EMAIL": author[1], "GIT_COMMITTER_DATE": at,
                "GIT_CEILING_DIRECTORIES": str(Path(tempfile.gettempdir()).resolve())}

    @classmethod
    def git(cls, *args, author=("Alice", "alice@x"), at="2026-10-01T09:00:00+08:00", check=True) -> str:
        return subprocess.run(["git", "-C", str(cls.root), *args], capture_output=True, text=True, encoding="utf-8",
                              check=check, env=cls.env(author, at)).stdout

    @classmethod
    def commit(cls, message, files: dict, author=("Alice", "alice@x"), at="2026-10-01T09:00:00+08:00") -> str:
        for rel, text in files.items():
            (cls.root / rel).parent.mkdir(parents=True, exist_ok=True)
            (cls.root / rel).write_text(text, encoding="utf-8")
        cls.git("add", "-A")
        cls.git("commit", "-q", "-m", message, author=author, at=at)
        return cls.git("rev-parse", "HEAD").strip()

    @classmethod
    def _run_stats(cls, root: Path) -> dict:
        argv = [str(STATS), "collect", "--project-root", str(root)]
        old_argv, old_out, old_err = sys.argv, sys.stdout, sys.stderr
        old_cwd, old_env = os.getcwd(), os.environ.copy()
        out_buf, err_buf = io.StringIO(), io.StringIO()
        try:
            for key, val in cls.env().items():
                if os.environ.get(key) != val:
                    os.environ[key] = val
            sys.argv = argv
            sys.stdout = out_buf
            sys.stderr = err_buf
            try:
                _STATS_CLI.main()
            except SystemExit:
                pass
        finally:
            sys.argv = old_argv
            sys.stdout = old_out
            sys.stderr = old_err
            os.chdir(old_cwd)
            for key in list(os.environ):
                if key not in old_env:
                    os.environ.pop(key, None)
            for key, val in old_env.items():
                if os.environ.get(key) != val:
                    os.environ[key] = val
        return json.loads(out_buf.getvalue())

    def collect(self, root: Path | None = None, *, subprocess_mode: bool = False) -> dict:
        target = root or self.root
        if subprocess_mode:
            p = subprocess.run([sys.executable, str(STATS), "collect", "--project-root", str(target)],
                               capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120,
                               env=self.env())
            return json.loads(p.stdout)
        return self._run_stats(target)

    def facts(self) -> dict:
        out = self.collect()
        self.assertTrue(out["ok"], out)
        return json.loads(Path(out["facts"]).read_text(encoding="utf-8"))


class Attribution(GitRepo):
    """usage 与代码在同一些提交里；一笔混合提交、一笔纯代码提交、一个侧枝与一个带解决冲突改动的 merge。"""

    @classmethod
    def setUpClass(cls) -> None:
        root = cls.make_repo()
        cls.c1 = cls.commit("c1", {"doc/usage.json": usage({A: node()}), "a.txt": "1\n2\n3\n"})
        cls.c2 = cls.commit("c2", {"doc/usage.json": usage({A: node({"spec": {"spent": 600}})}), "b.txt": "1\n2\n"},
                            author=("Bob", "bob@x"), at="2026-10-02T09:00:00+08:00")
        cls.c3 = cls.commit("c3", {"doc/usage.json": usage({A: node({"spec": {"spent": 600}, "plan": {"spent": 300}}), B: node()}),
                                   "t.txt": "1\n2\n3\n4\n5\n"}, at="2026-10-03T09:00:00+08:00")
        cls.c4 = cls.commit("c4", {"f.txt": "1\n"}, author=("Carol", "carol@x"), at="2026-10-04T09:00:00+08:00")
        cls.git("checkout", "-q", "-b", "side")
        side = {A: node({"spec": {"spent": 600}, "plan": {"spent": 300}}), B: node({"spec": {}})}
        cls.c5 = cls.commit("c5", {"doc/usage.json": usage(side), "h.txt": "1\n"}, author=("Bob", "bob@x"),
                            at="2026-10-05T09:00:00+08:00")
        cls.git("checkout", "-q", "main")
        main = {A: node({"spec": {"spent": 600}, "plan": {"spent": 300}}), B: node(), C: node(agent=None, model=None)}
        cls.c6 = cls.commit("c6", {"doc/usage.json": usage(main)}, at="2026-10-06T09:00:00+08:00")
        cls.git("merge", "-q", "--no-commit", "--no-ff", "side", check=False, author=("Eve", "eve@x"))
        merged = {A: node({"spec": {"spent": 600}, "plan": {"spent": 300}, "coding": {"spent": 50}}),
                  B: node({"spec": {}}), C: node(agent=None, model=None)}
        (root / "doc/usage.json").write_text(usage(merged), encoding="utf-8")
        cls.git("add", "-A")
        cls.git("commit", "-q", "-m", "merge", author=("Eve", "eve@x"), at="2026-10-07T09:00:00+08:00")
        cls.merge = cls.git("rev-parse", "HEAD").strip()
        cls.data = cls.facts_once()

    @classmethod
    def facts_once(cls) -> dict:
        out = cls._run_stats(cls.root)
        assert out["ok"], out
        cls.out = out
        return json.loads(Path(out["facts"]).read_text(encoding="utf-8"))

    def row(self, key: str) -> dict:
        return next(r for r in self.data["requirements"] if r["key"] == key)

    def test_commit_attribution_mixed_and_merge_rules(self) -> None:
        """提交按需求节点归属，混合提交全量计入并标 mixed，merge 只计相对所有父提交的新增改动。"""
        self.assertEqual([self.c1, self.c2, self.c3, self.merge], sorted((c["sha"] for c in self.row(A)["commits"]),
                         key=[self.c1, self.c2, self.c3, self.merge].index))
        self.assertEqual({self.c3, self.c5}, {c["sha"] for c in self.row(B)["commits"]})
        self.assertEqual({self.c6}, {c["sha"] for c in self.row(C)["commits"]})
        self.assertNotIn(self.c4, json.dumps(self.data), "没改 usage 的提交被算进了需求")
        for key in (A, B):
            c3 = next(c for c in self.row(key)["commits"] if c["sha"] == self.c3)
            self.assertTrue(c3["mixed"])
            self.assertGreaterEqual(c3["added"], 5, "混合提交的行数被拆分或去重了")
        self.assertFalse(next(c for c in self.row(A)["commits"] if c["sha"] == self.c1)["mixed"])
        self.assertNotIn(self.merge, {c["sha"] for c in self.row(B)["commits"]}, "merge 把侧枝已有的改动又算了一次")
        self.assertNotIn(self.merge, {c["sha"] for c in self.row(C)["commits"]})
        self.assertIn(("Eve", "eve@x"), [tuple(x) for x in self.row(A)["committers"]])
        # 需求列与汇总：编号、启动身份、缺口、逐行可复算，都对着真实提交号
        rows = self.data["requirements"]
        self.assertEqual({A, B, C}, {r["key"] for r in rows})
        self.assertEqual(("AR1", "20261001T010000.000Z"), (self.row(A)["number"], self.row(A)["stamp"]))
        self.assertEqual(("DTS22", "20261002T010000.000Z"), (self.row(B)["number"], self.row(B)["stamp"]))
        self.assertEqual(["身份未知"], self.row(C)["gaps"])
        self.assertEqual([], self.row(A)["gaps"])
        self.assertFalse({"name", "name_source"} & set(self.row(A)), "还在取需求名称")
        self.assertEqual(self.root.name, self.data["project"], "项目名不是工程目录名")
        self.assertEqual(self.git("rev-parse", "HEAD").strip(), self.data["head"], "事实没有对着当前 HEAD")
        s = self.data["summary"]
        self.assertEqual(3, s["requirements"])
        self.assertEqual(len({self.c1, self.c2, self.c3, self.c5, self.c6, self.merge}), s["commits"], "去重后的关联提交数不对")
        self.assertEqual(sum(r["added"] for r in rows), s["added"], "汇总 added 不是逐需求之和")
        self.assertEqual(sum(c["added"] for r in rows for c in r["commits"]), s["added"])
        self.assertEqual(sum(r["deleted"] for r in rows), s["deleted"], "汇总 deleted 不是逐需求之和")
        self.assertEqual(sum(c["deleted"] for r in rows for c in r["commits"]), s["deleted"])
        unique = {c["sha"]: c["added"] for r in rows for c in r["commits"]}
        self.assertEqual(s["added"] - sum(unique.values()), next(c for c in self.row(A)["commits"] if c["sha"] == self.c3)["added"],
                         "混合提交没有在第二个需求里再计一次整笔")
        stat = self.git("show", "--numstat", "--format=", self.c3)
        raw = sum(int(line.split("\t")[0]) for line in stat.splitlines() if line.split("\t")[0].isdigit())
        self.assertEqual(raw, next(c for c in self.row(B)["commits"] if c["sha"] == self.c3)["added"], "不是这笔提交的原始 numstat")
        self.assertEqual(["alice@x", "bob@x", "eve@x"], [d["email"] for d in s["developers"]])
        self.assertEqual({"completed": 2, "timed": 1, "spent_total": 600}, s["steps"]["spec"])
        self.assertEqual([{"agent": None, "model": None, "requirements": 1}, {"agent": "opencode", "model": "m-a", "requirements": 2}],
                         sorted(s["identities"], key=lambda g: str(g["agent"])))
        self.assertEqual(hashlib.sha256((self.root / "doc" / "usage.json").read_bytes()).hexdigest(), self.data["usage_sha256"])
        self.assertTrue(self.data["record_tracked"])
        # 报告留给模型：脚本只给事实与随包模板，不代写报告
        self.assertEqual(Path(self.out["facts"]).parent, Path(self.out["report"]).parent)
        self.assertFalse(Path(self.out["report"]).exists(), "脚本自己写了报告")
        self.assertEqual((STATS.parents[1] / "templates" / "report.md").resolve(), Path(self.out["template"]).resolve())
        # 工程在仓内子目录：同一套归属规则，仓根的同名坏文件不相干
        with tempfile.TemporaryDirectory() as tmp:
            outer = Path(tmp) / "repo"
            (outer / "app").mkdir(parents=True)

            def git(*args: str) -> str:
                return subprocess.run(["git", "-C", str(outer), *args], capture_output=True, text=True, encoding="utf-8",
                                      check=True, env=self.env()).stdout

            def commit(message: str, files: dict) -> str:
                for rel, text in files.items():
                    (outer / rel).parent.mkdir(parents=True, exist_ok=True)
                    (outer / rel).write_text(text, encoding="utf-8")
                git("add", "-A")
                git("commit", "-q", "-m", message)
                return git("rev-parse", "HEAD").strip()

            git("init", "-q", "-b", "main")
            commit("c0", {"doc/usage.json": "{坏", "app/a.txt": "1\n"})
            s1 = commit("s1", {"app/doc/usage.json": usage({A: node()})})
            s2 = commit("s2", {"app/doc/usage.json": usage({A: node({"spec": {"spent": 60}}), B: node()}), "app/b.txt": "1\n"})
            s3 = commit("s3", {"app/doc/usage.json": usage({A: node({"spec": {"spent": 60}}), B: node(), C: node()})})
            s4 = commit("s4", {"app/c.txt": "1\n"})
            out = self.collect(outer / "app")
            self.assertTrue(out["ok"], out)
            sub = json.loads(Path(out["facts"]).read_text(encoding="utf-8"))
            self.assertEqual("app", sub["project"])
            by_key = {r["key"]: r for r in sub["requirements"]}
            self.assertEqual({A: [s2, s1], B: [s2], C: [s3]}, {k: [c["sha"] for c in r["commits"]] for k, r in by_key.items()})
            self.assertNotIn(s4, [c["sha"] for r in sub["requirements"] for c in r["commits"]], "没改 usage 的提交被算进了需求")
            numstat = sum(int(line.split("\t")[0]) for line in git("show", "--numstat", "--format=", s2).splitlines()
                          if line.split("\t")[0].isdigit())
            self.assertEqual((True, numstat), (by_key[A]["commits"][0]["mixed"], by_key[A]["commits"][0]["added"]))
            self.assertEqual((True, numstat), (by_key[B]["commits"][0]["mixed"], by_key[B]["commits"][0]["added"]),
                             "混合提交在第二个需求里没有再计一次整笔")
            self.assertEqual(3, sub["summary"]["commits"])


class Gaps(GitRepo):
    @classmethod
    def setUpClass(cls) -> None:
        cls.make_repo()
        cls.commit("init", {"x.txt": "1\n"})

    def test_an_uncommitted_record_is_reported_not_guessed(self) -> None:
        (self.root / "doc").mkdir(exist_ok=True)
        (self.root / "doc/usage.json").write_text(usage({A: node()}), encoding="utf-8")
        data = self.facts()
        self.assertFalse(data["record_tracked"])
        self.assertEqual(["文件未入库", "无提交"], data["requirements"][0]["gaps"])

    def test_two_collects_at_once_each_keep_their_own_facts(self) -> None:
        (self.root / "doc").mkdir(exist_ok=True)
        (self.root / "doc/usage.json").write_text(usage({A: node()}), encoding="utf-8")
        outs = []
        threads = [threading.Thread(target=lambda: outs.append(self.collect(subprocess_mode=True))) for _ in range(2)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertTrue(all(o["ok"] for o in outs), outs)
        self.assertNotEqual(outs[0]["facts"], outs[1]["facts"])


class TheArchivedRecordIsSelfContained(GitRepo):
    """记录端在交付前收尾，代码与 usage 一起提交；统计只读这两样，独立代码仓与原现场得出同样的业务事实。"""

    @classmethod
    def setUpClass(cls) -> None:
        from ext_workspace import installed_package
        cls._tmp = tempfile.TemporaryDirectory()
        base = Path(cls._tmp.name)
        cls.package = installed_package()
        cls.root = root = base / "work"
        # framework/ 与 doc/extensions/ 在本测试中仅作只读入口使用，忽略后用联接挂载以省去 250+ 文件的全量复制与 Git 散列
        ext_dst = root / "doc" / "extensions"
        ext_dst.parent.mkdir(parents=True, exist_ok=True)
        ext_src = cls.package / "doc" / "extensions"
        if os.name == "nt":
            subprocess.run(["cmd", "/c", "mklink", "/J", str(ext_dst), str(ext_src)], check=True, capture_output=True)
        else:
            ext_dst.symlink_to(ext_src, target_is_directory=True)
        if (cls.package / "framework.config.json").is_file():
            shutil.copy2(cls.package / "framework.config.json", root / "framework.config.json")
        link_framework(root)
        cls.git("init", "-q", "-b", "main")
        # 目标仓的做法：需求目录整体不入库，随代码归档的使用记录只有 doc/usage.json
        cls.commit("项目起点", {"src/app.txt": "1\n", ".gitignore": "doc/features/\nframework/\ndoc/extensions/\n"})
        # 纯 Framework 需求：开始 plan 的工作（共享记录器 begin 建身份），做完、原生闭环后直接运行 usage.mjs --finalize
        finalize = "node <ext>/devops/base/skills/story/scripts/core/usage.mjs --project-root . --feature <Feature id> --finalize --phase <阶段>"

        def run(args: list[str]) -> subprocess.CompletedProcess:
            return subprocess.run(["node", *args], cwd=root, capture_output=True, text=True,
                                  encoding="utf-8", errors="replace", env=cls.env())
        cls.begun = run(["doc/extensions/devops/base/skills/story/scripts/core/usage.mjs", "--project-root", ".", "--feature", "AR77",
                         "--begin", "--step", "plan"])
        assert cls.begun.returncode == 0, cls.begun.stderr
        cls.started_plan = next(iter(json.loads(
            (root / "doc" / "features" / ".usage-state.json").read_text(encoding="utf-8")).values()))["starts"]["plan"]
        reports = root / "doc" / "features" / "AR77" / "plan" / "reports"
        reports.mkdir(parents=True, exist_ok=True)
        time.sleep(2)      # 这一步真实做了两秒：收尾按闭环提交时刻结算，耗时不是恒零
        cls.closure_at = datetime.now(timezone.utc).isoformat()
        (reports / "summary.json").write_text(json.dumps({
            "closure_status": "closed", "gate_fingerprint": "3.0.0:abc",
            "closure_commit": {"committed_at": cls.closure_at}}), encoding="utf-8")
        import design_kit  # noqa: PLC0415
        design_kit.write_native_evidence(root, "AR77", ["spec", "plan"],
                                         root / "doc/extensions/devops/base/hooks/shared/framework-access.mjs")
        cls.closed = run(finalize.replace("<ext>", "doc/extensions").replace("<Feature id>", "AR77").replace("<阶段>", "plan").split()[1:])
        cls.commit("plan 设计落地", {"src/app.txt": "1\n2\n3\n"})
        # 需求目录不入库：工作区里 doc/features 一直在，提交里只有代码与 usage
        # 比的是「同一份 usage 字节与 HEAD」：检出不做换行转换
        cls.git("clone", "-q", "-c", "core.autocrlf=false", str(root), str(base / "clone"))
        cls.clone = base / "clone"

    def stats(self, root: Path) -> dict:
        script = self.package / "doc" / "extensions" / "devops" / "base" / "skills" / "story-stats" / "scripts" / "stats.py"
        out = json.loads(subprocess.run([sys.executable, str(script), "collect", "--project-root", str(root)],
                                        capture_output=True, text=True, encoding="utf-8", errors="replace",
                                        timeout=120, env=self.env()).stdout)
        self.assertTrue(out["ok"], out)
        self.assertFalse(Path(out["facts"]).resolve().is_relative_to(root.resolve()), "统计输出写进了工程")
        return json.loads(Path(out["facts"]).read_text(encoding="utf-8"))

    @staticmethod
    def business(facts: dict) -> dict:
        """业务事实：去掉采集时刻与工程目录名这两样随调用变的。"""
        return {k: v for k, v in facts.items() if k not in ("collected_at", "project")}

    def steps(self) -> dict:
        return next(iter(json.loads((self.root / "doc" / "usage.json").read_text(encoding="utf-8"))["requirements"].values()))["steps"]

    def test_a_clone_without_requirement_folders_gives_the_same_facts(self) -> None:
        # 关闭命令把最后一步落进随代码归档的记录：这一步真实做了两秒，耗时按闭环提交时刻结算
        self.assertEqual(0, self.begun.returncode, self.begun.stderr)
        self.assertEqual(0, self.closed.returncode, self.closed.stderr)
        spent = int((moment(self.closure_at) - moment(self.started_plan)).total_seconds() + 0.5)
        self.assertGreaterEqual(spent, 2)
        self.assertEqual({"plan": {"spent": spent}}, self.steps())
        self.assertFalse((self.clone / "doc" / "features").exists())
        self.assertEqual("", self.git("log", "--all", "--format=%H", "--", "doc/features"), "需求目录进了提交历史")
        fr = self.root / "doc" / "features" / "AR77"
        # 现场另有一个原生闭环（ut）而记录端没有收尾：统计不替它补这一步
        ut = fr / "ut" / "reports"
        ut.mkdir(parents=True, exist_ok=True)
        (ut / "summary.json").write_text(json.dumps({"closure_status": "closed", "gate_fingerprint": "3.0.0:abc",
            "closure_commit": {"committed_at": datetime.now(timezone.utc).isoformat()}}), encoding="utf-8")
        import design_kit  # noqa: PLC0415
        design_kit.write_native_evidence(self.root, "AR77", ["spec", "plan", "coding", "review", "ut"],
                                         self.root / "doc" / "extensions" / "devops" / "base" / "hooks" / "shared" / "framework-access.mjs")
        (fr / "plan" / "reports" / "summary.json").write_text("{坏", encoding="utf-8")
        (fr / ".usage-id").write_text("坏了\n", encoding="utf-8")
        (fr / "detail.json").write_text("{坏", encoding="utf-8")
        (self.root / "doc" / "features" / ".usage-state.json").write_text("{坏", encoding="utf-8")
        raw = (self.root / "doc" / "usage.json").read_bytes()
        status = self.git("status", "--porcelain", "--ignored")
        clone, here = self.stats(self.clone), self.stats(self.root)
        self.assertEqual(self.business(here), self.business(clone), "现场坏了，统计跟着变")
        self.assertEqual(raw, (self.root / "doc" / "usage.json").read_bytes(), "统计改了 usage")
        self.assertEqual(status, self.git("status", "--porcelain", "--ignored"), "统计在工程里写了东西")
        self.assertNotIn("ut", here["requirements"][0]["steps"], "记录端没收尾的步骤被统计补上了")
        row = clone["requirements"][0]
        self.assertEqual(("AR77", {"plan": {"spent": spent}}), (row["number"], row["steps"]))
        self.assertNotIn("无提交", row["gaps"], "代码与 usage 的那笔提交没归到需求上")


class HistoryVersions(GitRepo):
    """历史里确实没有 usage 才是空基线；文件在却读不出、Git 查不了，统计停下，不当作空表继续精确归属（I5@3/I6@3）。"""

    def setUp(self) -> None:
        self.make_repo()
        self.addCleanup(type(self)._tmp.cleanup)

    def failed(self) -> str:
        raw = (self.root / "doc" / "usage.json").read_bytes()
        out = self.collect()
        self.assertFalse(out["ok"], out)
        self.assertNotIn("facts", out, "失败了还给出成功的事实路径")
        self.assertEqual(raw, (self.root / "doc" / "usage.json").read_bytes(), "统计改了 usage")
        return out["error"]

    def test_broken_or_invalid_utf8_version_stops_the_statistics(self) -> None:
        for name, text in (("空文件", ""), ("坏 JSON", "{坏"),
                           ("requirements 不是对象", json.dumps({"schema": 1, "requirements": []}))):
            with self.subTest(name):
                self.setUp()
                self.commit("c1", {"doc/usage.json": usage({A: node()})})
                bad = self.commit("c2", {"doc/usage.json": text})
                self.commit("c3", {"doc/usage.json": usage({A: node(), B: node()})})
                error = self.failed()
                self.assertIn(bad[:12], error)
                self.assertIn("doc/usage.json", error)
                self.assertIn("本次不出统计", error)

        # 旧合同的一版在历史里：不是「没有记录」，报出那一版与文件并停下
        old_contract = json.dumps({"schema": 1, "requirements": {"AR1": {
            "name": "甲", "version": "1", "features": ["AR1"], "fw": None, "ext": None, "agent": None, "model": None,
            "steps": {}}}}, ensure_ascii=False)
        self.setUp()
        self.commit("c1", {"doc/usage.json": usage({A: node()})})
        bad = self.commit("c2", {"doc/usage.json": old_contract})
        self.commit("c3", {"doc/usage.json": usage({A: node(), B: node()})})
        error = self.failed()
        self.assertIn(bad[:12], error)
        self.assertIn("doc/usage.json", error)
        self.assertIn("旧合同", error)
        self.assertIn("本次不出统计", error)
        # 旧合同只在场上的未提交记录里：同样明确报错，不改写
        self.setUp()
        self.commit("c1", {"doc/usage.json": usage({A: node()})})
        (self.root / "doc" / "usage.json").write_text(old_contract, encoding="utf-8")
        self.assertIn("旧合同", self.failed())

        # 非 UTF-8 的一版
        self.setUp()
        record = self.root / "doc" / "usage.json"
        record.parent.mkdir(parents=True, exist_ok=True)
        record.write_bytes(usage({A: node(agent="AGENT")}).encode("utf-8").replace(b"AGENT", b"ag\xffent"))
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "c1")
        bad = self.git("rev-parse", "HEAD").strip()
        self.assertIn(b"\xff", subprocess.run(["git", "-C", str(self.root), "show", f"{bad}:doc/usage.json"],
                                              capture_output=True, env=self.env()).stdout, "夹具没把坏字节写进历史")
        self.commit("c2", {"doc/usage.json": usage({A: node(), B: node()})})
        head = self.git("rev-parse", "HEAD")
        error = self.failed()
        self.assertIn(bad[:12], error)
        self.assertIn("UTF-8", error)
        self.assertEqual(head, self.git("rev-parse", "HEAD"), "统计动了 Git")

        # Git 读不出那一版的正文（blob 对象不在）：文件在却读不出，不同于合法不存在
        self.setUp()
        self.commit("c1", {"doc/usage.json": usage({A: node()})})
        c2 = self.commit("c2", {"doc/usage.json": usage({A: node({"spec": {"spent": 60}})})})
        self.commit("c3", {"doc/usage.json": usage({A: node({"spec": {"spent": 60}}), B: node()})})
        blob = self.git("rev-parse", f"{c2}:doc/usage.json").strip()
        obj = self.root / ".git" / "objects" / blob[:2] / blob[2:]
        obj.chmod(0o644)                       # Git 把对象写成只读
        obj.unlink()
        error = self.failed()
        self.assertIn(c2[:12], error)
        self.assertIn("doc/usage.json", error)
        self.assertIn("查不了", error)

        # Git 读不出那一版的目录（tree 对象不在）：真实 Git 下遍历历史的 git log 先失败，统计停在真实错误并点名读不出的对象，不当空表
        self.setUp()
        self.commit("c1", {"doc/usage.json": usage({A: node()})})
        c2 = self.commit("c2", {"doc/usage.json": usage({A: node({"spec": {"spent": 60}})})})
        self.commit("c3", {"doc/usage.json": usage({A: node({"spec": {"spent": 60}}), B: node()})})
        tree = self.git("rev-parse", f"{c2}^{{tree}}").strip()
        obj = self.root / ".git" / "objects" / tree[:2] / tree[2:]
        obj.chmod(0o644)
        obj.unlink()
        self.assertIn(tree, self.failed(), "报错没有点名读不出的目录对象")

        # 实际不存在才是缺口：根提交里没有 usage.json，统计照常从空基线算起
        self.setUp()
        self.commit("c1", {"a.txt": "1\n"})
        c2 = self.commit("c2", {"doc/usage.json": usage({A: node()})})
        out = self.collect()
        self.assertTrue(out["ok"], out)
        facts = json.loads(Path(out["facts"]).read_text(encoding="utf-8"))
        self.assertEqual(([c2], []), ([c["sha"] for c in facts["requirements"][0]["commits"]], facts["requirements"][0]["gaps"]))

if __name__ == "__main__":
    unittest.main()
