"""统一安装动作（publish_to_demo）：仅走 Framework 原生 2.0 插件安装，测试装一次性 template，发布时装 demo。

锁四件：源集合按当前字节取、排除运行态；缺少 2.0 插件清单、混用 overlay 或非法清单写前即停、目标零写；
重复同源安装幂等、entries --action check 过检；目标在 git 里时有未提交改动或查询失败就不装。
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import yaml
from ext_workspace import git_init_excluding_framework, link_framework

REPO_ROOT = Path(__file__).resolve().parents[2]
SOURCE = REPO_ROOT / "extensions"
sys.path.insert(0, str(REPO_ROOT / "test" / "scripts"))
import publish_to_demo as pub  # noqa: E402


def files_of(root: Path) -> dict[str, bytes]:
    """工程里的文件（相对路径 → 字节），不进 .git 与指向 demo 的 framework 链接。"""
    out: dict[str, bytes] = {}
    for dirpath, dirnames, filenames in os.walk(root):
        rel = Path(dirpath).relative_to(root)
        if rel == Path("."):
            dirnames[:] = [d for d in dirnames if d not in (".git", "framework")]
        for name in filenames:
            path = Path(dirpath) / name
            out[(rel / name).as_posix()] = path.read_bytes()
    return dict(sorted(out.items()))


class PublishCase(unittest.TestCase):
    def setUp(self) -> None:
        if shutil.which("node") is None:
            self.skipTest("环境里没有 node")
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.source = self.root / "src"
        shutil.copytree(SOURCE, self.source, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        self.src_base = pub.package_base_dir(self.source)
        assert self.src_base is not None
        self.target = self.root / "consumer"
        self.target.mkdir()
        config = json.loads((REPO_ROOT / "demo" / "framework.config.json").read_text(encoding="utf-8"))
        config["project_name"] = "C"
        config["materialized_adapters"] = ["opencode", "claude"]
        (self.target / "framework.config.json").write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8")
        link_framework(self.target)

    def install(self, **kw) -> pub.InstallResult:
        return pub.install_extension(self.source, self.target, **kw)

    def snapshot(self) -> dict[str, bytes]:
        return files_of(self.target)

    def git(self, *args: str) -> None:
        subprocess.run(["git", "-C", str(self.target), *args], capture_output=True, check=True)

    def commit(self) -> None:
        git_init_excluding_framework(self.target)
        self.git("add", "-A")
        self.git("-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "baseline")

    def cli(self, *, stdin_text: str = "later\n") -> tuple[int, dict]:
        env = {k: v for k, v in os.environ.items() if k != "NODE_OPTIONS"}
        proc = subprocess.run(
            [sys.executable, str(REPO_ROOT / "test/scripts/publish_to_demo.py"),
             "--source", str(self.source), "--target", str(self.target)],
            input=stdin_text, capture_output=True, text=True, encoding="utf-8", env=env,
        )
        return proc.returncode, json.loads(proc.stdout)


class TheSourceSetIsWhatIsOnDisk(PublishCase):
    def test_untracked_and_modified_files_are_installed_and_runtime_state_is_not(self) -> None:
        (self.src_base / "hooks" / "shared" / "new-probe.mjs").write_text("export const x = 1;\n", encoding="utf-8")
        skill = self.src_base / "skills" / "story" / "SKILL.md"
        skill.write_text(skill.read_text(encoding="utf-8") + "\n还没提交的一行。\n", encoding="utf-8")
        for rel in ("node_modules/pkg/i.js", ".adapt-1.9.8/plan.json",
                    "skills/story/scripts/core/__pycache__/m.cpython-313.pyc", "hooks/stale.pyc"):
            (self.src_base / rel).parent.mkdir(parents=True, exist_ok=True)
            (self.src_base / rel).write_text("runtime", encoding="utf-8")
        (self.source / "adapt" / "old.md").parent.mkdir(parents=True, exist_ok=True)
        (self.source / "adapt" / "old.md").write_text("runtime", encoding="utf-8")
        (self.src_base / "rules" / ".keep").write_text("", encoding="utf-8")

        result = self.install()
        self.assertEqual("installed", result.status, result.problems)
        devops = self.target / "doc" / "extensions" / "devops"
        self.assertTrue((devops / "base" / "hooks" / "shared" / "new-probe.mjs").is_file(), "未跟踪的新文件没进来")
        self.assertIn("还没提交的一行", (devops / "base" / "skills" / "story" / "SKILL.md").read_text(encoding="utf-8"))
        self.assertTrue((devops / "base" / "rules" / ".keep").is_file(), "普通隐藏文件被当成运行态丢了")
        self.assertFalse((devops / "base" / ".gitignore").exists(), "已退出的 base/.gitignore 不应存在")
        self.assertFalse((devops / "base" / "examples").exists(), "已退出的 base/examples 不应存在")
        for rel in ("base/node_modules", "base/.adapt-1.9.8", "base/skills/story/scripts/core/__pycache__", "base/hooks/stale.pyc"):
            self.assertFalse((devops / rel).exists(), f"运行态 {rel} 进了目标")

    def test_everything_in_the_source_lands_and_declared_skill_gets_its_host_bridges(self) -> None:
        result = self.install()
        self.assertEqual("installed", result.status, result.problems)
        devops = self.target / "doc" / "extensions" / "devops"
        for rel in pub.enumerate_source(self.src_base):
            self.assertEqual((self.src_base / rel).read_bytes(), (devops / "base" / rel).read_bytes(), rel)
        for rel in (".claude/commands/story.md", ".opencode/skill/story/SKILL.md"):
            text = (self.target / rel).read_text(encoding="utf-8")
            self.assertIn("agent-maison:instance-extension-bridge", text, rel)
            self.assertIn("doc/extensions/devops/base/skills/story/SKILL.md", text, rel)
        entries = devops / "base/skills/story-adaptation/scripts/entries.mjs"
        chk = subprocess.run(["node", str(entries), "--project-root", str(self.target), "--action", "check"],
                             capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(0, chk.returncode, chk.stdout + chk.stderr)


class BadInputWritesNothing(PublishCase):
    def test_a_dry_run_only_plans(self) -> None:
        before = self.snapshot()
        result = self.install(dry_run=True)
        self.assertEqual("planned", result.status, result.problems)
        self.assertTrue(any("install devops/manifest.yaml" in p for p in result.planned))
        self.assertEqual(before, self.snapshot())

    def test_missing_plugin_manifest_or_legacy_1x_source_or_overlay_refuses_without_writing(self) -> None:
        before = self.snapshot()
        legacy = self.root / "legacy-1x"
        (legacy / "base").mkdir(parents=True)
        (legacy / "base" / "package-manifest.yaml").write_text("schema_version: '1.1'\nversion: '2.0.7'\n", encoding="utf-8")
        r_leg = pub.install_extension(legacy, self.target)
        self.assertEqual("preflight_failed", r_leg.status)
        self.assertEqual(before, self.snapshot(), "旧 1.x 源不得写目标")

        r_ov = self.install(overlay=legacy)
        self.assertEqual("preflight_failed", r_ov.status)
        self.assertEqual(before, self.snapshot(), "混用 overlay 不得写目标")

        # R2：正式 manifest.yaml 与旧 package-manifest.yaml 混放来源在目标写入前即拒绝，且目标树零新增（含不留空 .extension-install）
        mixed = self.root / "mixed-20-1x"
        shutil.copytree(self.source, mixed)
        (mixed / "devops" / "base" / "package-manifest.yaml").write_text("schema_version: '1.1'\nversion: '2.0.7'\n", encoding="utf-8")
        dirs_before = sorted(p.relative_to(self.target).as_posix() for p in self.target.rglob("*")
                             if ".git" not in p.parts and "framework" not in p.parts)
        r_mix = pub.install_extension(mixed, self.target)
        self.assertEqual("preflight_failed", r_mix.status, r_mix)
        self.assertFalse((self.target / ".extension-install").exists(), "预检失败后目标不得残留 .extension-install")
        dirs_after = sorted(p.relative_to(self.target).as_posix() for p in self.target.rglob("*")
                            if ".git" not in p.parts and "framework" not in p.parts)
        self.assertEqual(dirs_before, dirs_after, "混合来源拒绝后目标目录树发生变化")
        self.assertEqual(before, self.snapshot())

        # 插件清单指向不存在的 Skill 文件 → 原生 preflight 拒收、目标零写（且不留空 .extension-install）
        mf = self.source / "devops" / "manifest.yaml"
        mf.write_text(mf.read_text(encoding="utf-8").replace("base/skills/story/SKILL.md", "base/skills/missing/SKILL.md"), encoding="utf-8")
        for dry in (True, False):
            r_bad = self.install(dry_run=dry)
            self.assertEqual("preflight_failed", r_bad.status, r_bad)
        self.assertFalse((self.target / ".extension-install").exists(), "原生 preflight 失败后目标不得残留 .extension-install")
        self.assertEqual(before, self.snapshot(), "坏插件清单不得写目标")


class TheWriteFaceIsExact(PublishCase):
    def test_a_second_run_leaves_the_same_bytes_and_retired_entries_actions_fail_loudly(self) -> None:
        self.assertEqual("installed", self.install().status)
        first = self.snapshot()
        repeat = self.install()
        self.assertEqual("installed", repeat.status, repeat.problems)
        self.assertEqual([], repeat.completed)
        self.assertEqual(first, self.snapshot())

        entries = self.target / "doc/extensions/devops/base/skills/story-adaptation/scripts/entries.mjs"
        for retired in ("plan", "materialize"):
            p = subprocess.run(["node", str(entries), "--project-root", str(self.target), "--action", retired],
                               capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(2, p.returncode, f"--action {retired} 应退出 2")
            self.assertIn("已退出", p.stderr)


class APublishTargetInGitMustBeClean(PublishCase):
    def test_uncommitted_work_stops_the_publish(self) -> None:
        self.commit()
        (self.target / "01-Product.ets").write_text("人改了没提交", encoding="utf-8")
        before = self.snapshot()
        code, result = self.cli()
        self.assertEqual((2, "preflight_failed"), (code, result["status"]))
        self.assertTrue(any("没提交的改动" in p for p in result["problems"]))
        self.assertEqual(before, self.snapshot())

    def test_a_clean_target_publishes_and_defers_adapt_with_zero_scan(self) -> None:
        self.commit()
        code, result = self.cli(stdin_text="later\n")
        self.assertEqual((0, "installed"), (code, result["status"]), result)
        self.assertEqual("deferred_by_user", (result.get("adapt_followup") or {}).get("status"))
        self.assertFalse((self.target / "doc/extensions/devops/.adapt").exists())

    def test_a_failed_git_query_stops_the_publish(self) -> None:
        self.commit()
        real = subprocess.run
        for word in ("rev-parse", "status"):
            with self.subTest(word):
                def failing(cmd, *a, _word=word, **k):
                    if cmd[:1] == ["git"] and _word in cmd:
                        return subprocess.CompletedProcess(cmd, 128, "", "fatal: 模拟查询失败")
                    return real(cmd, *a, **k)

                before = self.snapshot()
                with mock.patch.object(pub.subprocess, "run", failing), \
                        mock.patch("sys.stdout"), mock.patch("sys.stderr"):
                    code = pub.main(["--source", str(self.source), "--target", str(self.target)])
                self.assertEqual(2, code)
                self.assertEqual(before, self.snapshot())

    def test_a_target_outside_git_is_not_published(self) -> None:
        with mock.patch.object(pub.subprocess, "run",
                               return_value=subprocess.CompletedProcess([], 128, "", "not a git repository")):
            with self.assertRaises(pub.InputError):
                pub.git_dirty(self.target)
