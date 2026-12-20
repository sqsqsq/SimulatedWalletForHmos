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
        # 同一仓中同时保留明确零秒、未计时和多轮汇总，另有完全无行的步骤。
        untimed=node({"ut":{}, "testing":{"spent":0}, "story update":{"rounds":2,"spent":15}},
                     agent=None,model=None)
        main = {A: node({"spec": {"spent": 600}, "plan": {"spent": 300}}), B: node(), C: untimed}
        cls.c6 = cls.commit("c6", {"doc/usage.json": usage(main)}, at="2026-10-06T09:00:00+08:00")
        cls.git("merge", "-q", "--no-commit", "--no-ff", "side", check=False, author=("Eve", "eve@x"))
        merged = {A: node({"spec": {"spent": 600}, "plan": {"spent": 300}, "coding": {"spent": 50}}),
                  B: node({"spec": {}}), C: untimed}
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
        for field in ("added","deleted"):
            unique = {c["sha"]:c[field] for r in rows for c in r["commits"]}
            self.assertIsNone(unique[self.merge])
            self.assertEqual(sum(n for n in unique.values() if n is not None),s[field])
            self.assertIn(self.merge,[gap["sha"] for gap in self.data["evidence_gaps"]])
        stat = self.git("show", "--numstat", "--format=", self.c3)
        raw = sum(int(line.split("\t")[0]) for line in stat.splitlines() if line.split("\t")[0].isdigit())
        self.assertEqual(raw, next(c for c in self.row(B)["commits"] if c["sha"] == self.c3)["added"], "不是这笔提交的原始 numstat")
        self.assertEqual(["alice@x", "bob@x", "eve@x"], [d["email"] for d in s["developers"]])
        steps=s["steps"]
        self.assertEqual({"completed":2,"timed":1,"spent_total":600},steps["spec"])
        self.assertEqual((0,0),(steps["story"]["completed"],steps["story"]["timed"]))
        self.assertEqual((1,0),(steps["ut"]["completed"],steps["ut"]["timed"]))
        self.assertNotIn("spent",self.row(C)["steps"]["ut"])
        self.assertEqual({"completed":1,"timed":1,"spent_total":0},steps["testing"])
        self.assertEqual(0,self.row(C)["steps"]["testing"]["spent"])
        self.assertEqual({"completed":1,"timed":1,"spent_total":15,"rounds_total":2},steps["story update"])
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
            self.assertEqual(sum(int(line.split("\t")[0]) for sha in (s1,s2,s3)
                                 for line in git("show","--numstat","--format=",sha).splitlines()
                                 if line.split("\t")[0].isdigit()), sub["summary"]["added"])


class MixedTotals(GitRepo):
    def test_project_counts_the_full_commit_once(self):
        self.make_repo()
        def one_line(table):
            return json.dumps(json.loads(usage(table)))+"\n"
        self.commit("root",{"README":"repo\n"})
        self.commit("single",{"doc/usage.json":one_line({A:node()}),"old":"old\n"*19})
        before=self.facts()["summary"]
        sha=self.commit("mixed",{"doc/usage.json":one_line({A:node({"story update":{"rounds":1}}),B:node()}),
                               "old":"new\n"*99})
        after=self.facts()
        for row in after["requirements"]:
            change=next(c for c in row["commits"] if c["sha"]==sha)
            self.assertEqual((True,100,20),(change["mixed"],change["added"],change["deleted"]))
        self.assertEqual([1,100,20],[after["summary"][key]-before[key] for key in ("commits","added","deleted")])


class EvidenceGaps(GitRepo):
    def test_corrupt_parent_and_shallow_checkout(self):
        self.make_repo()
        bad = self.commit("bad",{"doc/usage.json":"{bad"})
        fix = self.commit("fixed",{"doc/usage.json":usage({A:node()})})
        def read_only(repo):
            def snapshot():
                return {p:p.read_bytes() for p in repo.rglob("*") if p.is_file()}
            old = snapshot()
            out = self.collect(repo)
            self.assertEqual(old,snapshot())
            facts = json.loads(Path(out["facts"]).read_bytes())
            self.assertIn(bad,[g["sha"] for g in facts["evidence_gaps"]])
            self.assertNotIn(fix,[c["sha"] for r in facts["requirements"] for c in r["commits"]])
            self.assertIsNone(facts["summary"]["added"])
        read_only(self.root)
        shallow=self.root.parent/"shallow"
        self.git("clone","-q","--depth=1",self.root.as_uri(),str(shallow))
        read_only(shallow)

    def test_s14_design_step_and_readonly_stats_attribution(self):
        self.make_repo()
        # 1) 合法含 design 与历史 spec/plan 的混合提交，只读统计且项目汇总按提交去重一次
        self.commit("init", {"README.md": "hello\n"})
        c_mix = self.commit("design-and-code", {
            "doc/usage.json": usage({
                A: node({"design": {"spent": 120}, "story": {}, "review": {"spent": 0}}),
                B: node({"design": {"spent": 30}, "coding": {"spent": 60}}),
            }),
            "src/a.txt": "line\n" * 10,
        })
        snap_before = {p: p.read_bytes() for p in self.root.rglob("*") if p.is_file()}
        out = self.collect(self.root)
        self.assertTrue(out["ok"], out)
        self.assertEqual(snap_before, {p: p.read_bytes() for p in self.root.rglob("*") if p.is_file()})
        facts = json.loads(Path(out["facts"]).read_text(encoding="utf-8"))
        steps = facts["summary"]["steps"]
        self.assertEqual({"completed": 2, "timed": 2, "spent_total": 150}, steps["design"])
        self.assertEqual({"completed": 1, "timed": 0, "spent_total": 0}, steps["story"])
        self.assertEqual({"completed": 1, "timed": 1, "spent_total": 0}, steps["review"])
        self.assertEqual(1, facts["summary"]["commits"])
        self.assertTrue(all(c["sha"] == c_mix and c["mixed"] for r in facts["requirements"] for c in r["commits"]))

        # 2) 合同外未知步骤键仍被拒绝，原文件不改写
        (self.root / "doc/usage.json").write_text(usage({A: node({"bogus_step": {"spent": 1}})}), encoding="utf-8")
        bad_out = self.collect(self.root)
        self.assertFalse(bad_out["ok"])
        self.assertIn("bogus_step", bad_out["error"])


if __name__ == "__main__":
    unittest.main()
