# -*- coding: utf-8 -*-
"""features_dir 配置的归一真源——JS 统一入口与配置解析必须落到同一个 feature 目录。

公共入口（paths.mjs 的 featuresDir / story-cli.mjs）保持同一语义：只有字符串且 trim 后非空才采用配置值，
其余一律回默认 doc/features。合并前调用方曾出现空串指向工程根、两端空白原样进路径等问题，
Spec hook 还会把「文件不在」误读成「Spec 尚未生成」。

这里黑盒跑真实 story-cli.mjs（node 子进程）作判别：夹具只在**预期目录**放
台账，JS 归一到别处时先把 feature 建到错处，归一对了才会走到
「读不到 <预期目录>/AR/story.md」。另用 story-cli next（带空格配置）先建工作区，check 必须读到
同一个（trim 后的）目录。
"""
from __future__ import annotations

import base64
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from ext_workspace import DEV_EXT, link_framework

REPO_ROOT = Path(__file__).resolve().parents[2]
CLI = (DEV_EXT / "base" / "skills" / "story"
       / "scripts" / "core" / "story-cli.mjs")
FEATURE = "B01FEAT"
LEDGERS = ("story-template.md",)
#: CU 入口确认用的真实蓝图夹具：蓝图、它的施工单位与来源需求原件
FIXTURE = REPO_ROOT / "test" / "fixtures" / "blueprint" / "wallet-balance-refresh"
BLUEPRINT = "wallet-balance-refresh"
#: 夹具蓝图的设计依据引用的工程源码（消费工程里本来就有）
IMPACT_BASIS = "02-Feature/WalletMain/src/main/ets/data/repository/HomeRepository.ets"


class FeaturesDirConfigTest(unittest.TestCase):
    def setUp(self) -> None:
        self.node = shutil.which("node")
        if self.node is None:
            self.skipTest("环境里没有 node")
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)

    def write_config(self, value) -> None:
        (self.root / "framework.config.json").write_text(
            json.dumps({"paths": {"features_dir": value}}, ensure_ascii=False),
            encoding="utf-8")

    def put_ledgers(self, rel: str) -> None:
        """只在预期解析到的 feature 里放台账：路径不对则读不到目标根目录里的 AR/story.md。"""
        story_src = self.root / rel / FEATURE / "AR" / "story-src"
        story_src.mkdir(parents=True, exist_ok=True)
        for name in LEDGERS:
            (story_src / name).write_text("[]", encoding="utf-8")

    def check_missing_story_path(self) -> str:
        proc = subprocess.run(
            [self.node, str(CLI), "check", "--feature", FEATURE,
             "--project-root", str(self.root)],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=90)
        out = (proc.stderr + proc.stdout).strip()
        self.assertNotEqual(proc.returncode, 0, out)
        self.assertIn("读不到", out, out)
        return out

    def test_js_reads_the_feature_python_created(self) -> None:
        """缺失/无效配置回退默认 doc/features，trim 后的配置传给 story-cli next 与 check 读到同一目录。"""
        default_expected = str(self.root / "doc" / "features" / FEATURE / "AR" / "story.md")
        self.put_ledgers("doc/features")
        self.assertIn(default_expected, self.check_missing_story_path())
        for value in ("", "   ", 123, None):
            with self.subTest(fallback=repr(value)):
                self.write_config(value)
                self.assertIn(default_expected, self.check_missing_story_path())

        custom_expected = str(self.root / "feat dir" / FEATURE / "AR" / "story.md")
        self.write_config("feat dir")
        self.put_ledgers("feat dir")
        self.assertIn(custom_expected, self.check_missing_story_path())

        self.write_config(" feat dir ")
        proc = subprocess.run(
            [self.node, str(CLI), "next", "--feature", FEATURE,
             "--project-root", str(self.root)],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=90)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertFalse((self.root / " feat dir ").exists(),
                         "带边缘空格的目录不该被创建")
        self.assertTrue((self.root / "feat dir" / FEATURE / "inbox" / "README.md").is_file())
        self.assertIn(custom_expected, self.check_missing_story_path())

        # 同一自定义目录经 CU 入口（knowledge-task）确认：蓝图与施工单位都按 feat dir 解析，读取不造出默认需求目录
        # 原生入口按 paths.features_dir 原样取目录（不 trim），这里写回归一后的 feat dir——story-cli 从 " feat dir " 读到的就是它
        self.write_config("feat dir")
        link_framework(self.root)
        knowledge = self.root / "doc" / "extensions" / "devops" / "knowledge"
        knowledge.mkdir(parents=True)
        (knowledge / "manifest.yaml").write_text("entries: []\n", encoding="utf-8")
        shutil.copytree(FIXTURE / "doc" / "features", self.root / "feat dir", dirs_exist_ok=True)
        unit = self.root / "feat dir" / BLUEPRINT / "balance-refresh" / "change-unit.yaml"
        unit.write_text(unit.read_text(encoding="utf-8").replace("source_ref: doc/features/", "source_ref: feat dir/"),
                        encoding="utf-8")
        shutil.copytree(FIXTURE / "doc" / "requirements", self.root / "doc" / "requirements", dirs_exist_ok=True)
        shutil.copy2(REPO_ROOT / "demo" / "doc" / "module-catalog.yaml", self.root / "doc" / "module-catalog.yaml")
        basis = self.root / IMPACT_BASIS
        basis.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(REPO_ROOT / "demo" / IMPACT_BASIS, basis)
        cu = "cu-" + base64.urlsafe_b64encode(f"{BLUEPRINT}\0balance-refresh".encode()).decode().rstrip("=")
        task_cli = DEV_EXT / "base" / "hooks" / "shared" / "knowledge-task.mjs"
        blueprint_task = subprocess.run(
            [self.node, str(task_cli), "--project-root", str(self.root), "--blueprint", BLUEPRINT,
             "--action", "discovery", "--audience", "author"],
            capture_output=True, text=True, encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL, timeout=300)
        self.assertEqual(0, blueprint_task.returncode, blueprint_task.stderr)
        self.assertIn("`feat dir/wallet-balance-refresh/blueprint/component-blueprint.yaml`", blueprint_task.stdout)
        cu_task = subprocess.run(
            [self.node, str(task_cli), "--project-root", str(self.root), "--feature", cu,
             "--action", "plan", "--audience", "author"],
            capture_output=True, text=True, encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL, timeout=300)
        self.assertEqual(0, cu_task.returncode, cu_task.stderr)
        self.assertIn("施工单位 `balance-refresh`（蓝图 `wallet-balance-refresh` revision 4），"
                      "位置 `feat dir/wallet-balance-refresh/balance-refresh`", cu_task.stdout)
        self.assertEqual([FEATURE], sorted(p.name for p in (self.root / "doc" / "features").iterdir()),
                         "读取在默认需求目录下造出了蓝图或施工单位")


if __name__ == "__main__":
    sys.exit(0 if unittest.main(exit=False).result.wasSuccessful() else 1)
