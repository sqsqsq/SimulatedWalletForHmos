"""统一安装动作（publish_to_demo）：仅走 Framework 原生 2.0 插件安装，测试装一次性 template，发布时装 demo。

锁三件：源集合按当前字节取、排除运行态；缺少 2.0 插件清单、混用 overlay 或非法清单写前即停、目标零写；
目标在 git 里时有未提交改动或查询失败就不装。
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
        self.source = SOURCE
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

    def cli(self, *extra: str, source: Path | None = None, stdin_text: str = "later\n") -> tuple[int, dict]:
        proc = subprocess.run(
            [sys.executable, str(REPO_ROOT / "test/scripts/publish_to_demo.py"),
             "--source", str(source or self.source), "--target", str(self.target), *extra],
            input=stdin_text, capture_output=True, text=True, encoding="utf-8",
        )
        self.assertTrue(proc.stdout.strip(), f"publish_to_demo.py 无标准输出，stderr={proc.stderr}")
        return proc.returncode, json.loads(proc.stdout)

class APublishTargetInGitMustBeClean(PublishCase):
    def test_uncommitted_work_stops_the_publish(self) -> None:
        with mock.patch.object(pub.subprocess, "run",
                               return_value=subprocess.CompletedProcess([], 128, "", "not a git repository")):
            with self.assertRaises(pub.InputError):
                pub.git_dirty(self.target)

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

        (self.target / "01-Product.ets").write_text("人改了没提交", encoding="utf-8")
        before = self.snapshot()
        code, result = self.cli()
        self.assertEqual((2, "preflight_failed"), (code, result["status"]))
        self.assertTrue(any("没提交的改动" in p for p in result["problems"]))
        self.assertEqual(before, self.snapshot())

    def test_cli_main_dry_run_and_isolated_upgrade_binding_controls(self) -> None:
        """7.1：正常 CLI main 入口可完成干净 dry-run 与真实隔离升级，未授权新增项不启用、原停用项不重开。"""
        self.commit()
        before = self.snapshot()
        code, planned = self.cli("--dry-run")
        self.assertEqual((0, "planned"), (code, planned["status"]), planned)
        self.assertEqual(before, self.snapshot(), "--dry-run 不应写入目标")

        # 首次通过正式 CLI main 安装
        code, installed = self.cli(stdin_text="later\n")
        self.assertEqual((0, "installed"), (code, installed["status"]), installed)
        host_mf_path = self.target / "doc" / "extensions" / "manifest.yaml"
        self.assertTrue(host_mf_path.is_file())
        host_mf = yaml.safe_load(host_mf_path.read_text(encoding="utf-8"))
        # 停用已有绑定并提交，核升级不会重开旧停用项
        self.assertIn("story-archive-action", host_mf["plugins"]["devops"]["bindings"])
        host_mf["plugins"]["devops"]["bindings"]["story-archive-action"] = False
        host_mf_path.write_text(yaml.safe_dump(host_mf, allow_unicode=True, sort_keys=False), encoding="utf-8")
        self.git("add", "-A")
        self.git("-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "disable-archive")

        # 构造带新增可选绑定的同源升级包
        src_v2 = self.root / "ext-v2"
        shutil.copytree(self.source / "devops", src_v2 / "devops",
                        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        mf_v2_path = src_v2 / "devops" / "manifest.yaml"
        mf_v2 = yaml.safe_load(mf_v2_path.read_text(encoding="utf-8"))
        mf_v2["version"] = "2.0.10-rc.99"
        mf_v2["bindings"]["extra-opt-note"] = {
            "at": "project.entry@1",
            "kind": "knowledge",
            "ref": "base/skills/story/SKILL.md",
            "summary": "新增可选绑定测试",
            "enabled_by_default": True,
            "required": False,
        }
        mf_v2_path.write_text(yaml.safe_dump(mf_v2, allow_unicode=True, sort_keys=False), encoding="utf-8")

        # 不传 --enable-new-binding：旧停用项不重开，未授权新增项保持关闭
        code, up1 = self.cli(source=src_v2 / "devops", stdin_text="later\n")
        self.assertEqual((0, "installed"), (code, up1["status"]), up1)
        host_after1 = yaml.safe_load(host_mf_path.read_text(encoding="utf-8"))["plugins"]["devops"]["bindings"]
        self.assertFalse(host_after1["story-archive-action"], "原停用项不得重开")
        self.assertFalse(host_after1["extra-opt-note"], "未授权新增项不得自动启用")
        self.git("add", "-A")
        self.git("-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "after-up1")

        # 显式传 --enable-new-binding：只启用获准新增项，原停用项与此前未授权的新增项均不重开
        mf_v2["version"] = "2.0.10-rc.100"
        mf_v2["bindings"]["extra-opt-note-2"] = {
            "at": "project.entry@1",
            "kind": "knowledge",
            "ref": "base/skills/story/SKILL.md",
            "summary": "新增可选绑定测试2",
            "enabled_by_default": True,
            "required": False,
        }
        mf_v2_path.write_text(yaml.safe_dump(mf_v2, allow_unicode=True, sort_keys=False), encoding="utf-8")
        code, up2 = self.cli("--enable-new-binding", "extra-opt-note-2", source=src_v2 / "devops", stdin_text="later\n")
        self.assertEqual((0, "installed"), (code, up2["status"]), up2)
        host_after2 = yaml.safe_load(host_mf_path.read_text(encoding="utf-8"))["plugins"]["devops"]["bindings"]
        self.assertFalse(host_after2["story-archive-action"], "原停用项仍不得重开")
        self.assertFalse(host_after2["extra-opt-note"], "上次未授权已落盘停用的项不得重开")
        self.assertTrue(host_after2["extra-opt-note-2"], "显式授权的新增项应启用")

