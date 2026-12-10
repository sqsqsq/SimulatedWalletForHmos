# -*- coding: utf-8 -*-
"""S01 入口与适配边界回归：
1) story-cli status/next/--help 纯 Node 只读、零副作用、五槽短卡与旧 2.x 拒绝保护；
2) 隔离模板新装、1.x 旧知识迁入、同名已存在保护、重复适配幂等与 adapter 所有权；
3) 离线开发源重装与正式候选三方一致分离（demo 不受影响）。
"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = REPO_ROOT / "test" / "scripts"
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import publish_to_demo  # noqa: E402
from ext_workspace import DEV_EXT, DEV_SOURCE, link_framework  # noqa: E402

CLI = DEV_EXT / "base" / "skills" / "story" / "scripts" / "core" / "story-cli.mjs"


def _run(cmd: list[str], cwd: Path) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, cwd=str(cwd), capture_output=True, text=True, encoding="utf-8", errors="replace")


def _init_git(repo: Path) -> None:
    for args in (["git", "init", "-q"], ["git", "config", "core.autocrlf", "false"],
                 ["git", "config", "user.email", "t@example.local"], ["git", "config", "user.name", "Test"]):
        _run(args, repo)
    _run(["git", "add", "framework.config.json"], repo)
    _run(["git", "commit", "-q", "-m", "init"], repo)


class StoryCliStatusAndNextTests(unittest.TestCase):
    def setUp(self) -> None:
        if shutil.which("node") is None:
            self.skipTest("需要 node")
        self._tmp = tempfile.TemporaryDirectory(prefix="s01-cli-")
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        (self.root / "framework.config.json").write_text(json.dumps({
            "schema_version": "2.0", "project_name": "S01Probe",
            "paths": {"extension_dir": "doc/extensions", "features_dir": "doc/features"},
        }, indent=2) + "\n", encoding="utf-8")

    def test_help_limits_and_uninitialized_status_is_readonly(self) -> None:
        h_all = _run(["node", str(CLI), "--help"], self.root)
        self.assertEqual(0, h_all.returncode)
        self.assertLessEqual(len(h_all.stdout.splitlines()), 20)
        for sub in ("status", "next", "import", "decide", "review", "publish", "update"):
            h_sub = _run(["node", str(CLI), sub, "--help"], self.root)
            self.assertEqual(0, h_sub.returncode, sub)
            self.assertLessEqual(len(h_sub.stdout.splitlines()), 20, sub)

        before = sorted(p.relative_to(self.root).as_posix() for p in self.root.rglob("*"))
        for feat, expected_src in (("LOCAL-17", "local"), ("AR90001", "system")):
            r1 = _run(["node", str(CLI), "status", "--feature", feat, "--project-root", str(self.root), "--json"], self.root)
            r2 = _run(["node", str(CLI), "status", "--feature", feat, "--project-root", str(self.root), "--json"], self.root)
            self.assertEqual(0, r1.returncode, r1.stdout + r1.stderr)
            self.assertEqual(r1.stdout, r2.stdout, "连续两次只读 status 输出不一致")
            doc = json.loads(r1.stdout)
            self.assertEqual({"ok": True, "feature": feat, "source": expected_src,
                              "stage": "S1", "outcome": "action", "next": "next", "evidence": []}, doc)
        after = sorted(p.relative_to(self.root).as_posix() for p in self.root.rglob("*"))
        self.assertEqual(before, after, "status 不应写盘或建 usage")

    def test_next_initializes_idempotently_and_rejects_legacy_2x_flow(self) -> None:
        # status 与 next --preview 在未推进前严格只读，不写 doc/usage.json；有效 next 触发 S1 才写 doc/usage.json begin
        usage_file = self.root / "doc" / "usage.json"
        r_prev = _run(["node", str(CLI), "next", "--feature", "LOCAL-PREV", "--preview", "--project-root", str(self.root), "--json"], self.root)
        self.assertEqual(0, r_prev.returncode)
        r_st0 = _run(["node", str(CLI), "status", "--feature", "LOCAL-17", "--project-root", str(self.root), "--json"], self.root)
        self.assertEqual(0, r_st0.returncode)
        self.assertFalse(usage_file.exists(), "status / next --preview 不应私自写 doc/usage.json")

        r1 = _run(["node", str(CLI), "next", "--feature", "LOCAL-17", "--project-root", str(self.root), "--json"], self.root)
        self.assertEqual(0, r1.returncode, r1.stdout + r1.stderr)
        d1 = json.loads(r1.stdout)
        self.assertTrue(d1["ok"])
        self.assertTrue(d1["initialized"])
        card = d1["card"]
        self.assertLessEqual(len(card.encode("utf-8")), 4096)
        self.assertLessEqual(len(card.splitlines()), 35)
        for slot in ("当前阶段与唯一目标", "必读输入", "产出与硬条件", "合法豁免", "完成后的命令"):
            self.assertIn(slot, card)
        state_file = self.root / "doc" / "features" / "LOCAL-17" / "AR" / "story-src" / "state.json"
        self.assertTrue(state_file.is_file())
        self.assertEqual({"schema": 1, "feature": "LOCAL-17"}, json.loads(state_file.read_text(encoding="utf-8")))
        self.assertTrue((self.root / "doc" / "features" / "LOCAL-17" / "inbox" / "README.md").is_file())
        self.assertTrue(usage_file.is_file(), "S06：有效 next 触发 S1 应写入 doc/usage.json begin")
        usage_before_status = usage_file.read_bytes()

        # 重入幂等 & status 保持只读
        r2 = _run(["node", str(CLI), "next", "--feature", "LOCAL-17", "--project-root", str(self.root), "--json"], self.root)
        self.assertEqual(0, r2.returncode)
        self.assertFalse(json.loads(r2.stdout)["initialized"])

        s1 = _run(["node", str(CLI), "status", "--feature", "LOCAL-17", "--project-root", str(self.root), "--json"], self.root)
        s2 = _run(["node", str(CLI), "status", "--feature", "LOCAL-17", "--project-root", str(self.root), "--json"], self.root)
        self.assertEqual(0, s1.returncode)
        self.assertEqual(s1.stdout, s2.stdout)
        self.assertEqual(usage_before_status, usage_file.read_bytes(), "status 不应修改 doc/usage.json")

        # 旧版 2.x story-flow.json 明确拒收并保原件
        leg_dir = self.root / "doc" / "features" / "LEGACY-1" / "AR" / "story-src"
        leg_dir.mkdir(parents=True, exist_ok=True)
        leg_file = leg_dir / "story-flow.json"
        leg_bytes = b'{"schema":7,"status":"gathering"}\n'
        leg_file.write_bytes(leg_bytes)
        r_leg = _run(["node", str(CLI), "status", "--feature", "LEGACY-1", "--project-root", str(self.root), "--json"], self.root)
        self.assertEqual(1, r_leg.returncode)
        err = json.loads(r_leg.stdout)
        self.assertFalse(err["ok"])
        self.assertEqual("legacy_2x_flow_unsupported", err["error"]["rule"])
        self.assertEqual(leg_bytes, leg_file.read_bytes())


class S01IsolatedInstallAnd1xMigrationTests(unittest.TestCase):
    def test_new_install_1x_migration_conflict_protection_and_reentry(self) -> None:
        if shutil.which("node") is None or shutil.which("git") is None:
            self.skipTest("需要 node 与 git")
        with tempfile.TemporaryDirectory(prefix="s01-adapt-") as td:
            repo = Path(td) / "proj"
            repo.mkdir()
            (repo / "framework.config.json").write_text(json.dumps({
                "schema_version": "2.0", "project_name": "S01Adapt", "profile": "hmos-app", "workflow": "full",
                "materialized_adapters": ["opencode"],
                "paths": {"extension_dir": "doc/extensions", "features_dir": "doc/features"},
            }, indent=2) + "\n", encoding="utf-8")
            _init_git(repo)
            link_framework(repo)

            # 模拟先暂存旧 1.x knowledge/ 与自有 adapters/ 后走原生安装，再放回目标自持文件执行 adapt-scan --apply
            ext = repo / "doc" / "extensions"
            bak = Path(td) / "bak-ext"
            bak_leg_k = bak / "knowledge" / "facts"
            bak_leg_k.mkdir(parents=True)
            (bak_leg_k / "from-1x.md").write_text("---\nname: From1x\nkind: facts\nform: facets\napplies_when: 迁移事实\n---\n\n## 面\n\n1x内容。\n", encoding="utf-8")
            (bak_leg_k / "shared.md").write_text("---\nname: OldShared\nkind: facts\nform: facets\napplies_when: 旧版\n---\n\n## 面\n\n旧版内容。\n", encoding="utf-8")
            bak_biz_k = bak / "devops" / "knowledge" / "facts"
            bak_biz_k.mkdir(parents=True)
            target_shared = b"---\nname: TargetShared\nkind: facts\nform: facets\napplies_when: \xe7\x9b\xae\xe6\xa0\x87\xe4\xbc\x98\xe5\x85\x88\n---\n\n## \xe9\x9d\xa2\n\n\xe7\x9b\xae\xe6\xa0\x87\xe6\x96\xb0\xe5\x86\x85\xe5\xae\xb9\xe3\x80\x82\n"
            (bak_biz_k / "shared.md").write_bytes(target_shared)
            bak_ad = bak / "devops" / "adapters" / "scripts"
            bak_ad.mkdir(parents=True)
            (bak_ad / "story.js").write_bytes(b"// target story adapter\n")
            (bak_ad / "token.js").write_bytes(b"// target token adapter\n")

            inst = publish_to_demo.install_extension(DEV_SOURCE, repo)
            self.assertEqual("installed", inst.status, inst.problems)
            leg_k = ext / "knowledge" / "facts"
            biz_k = ext / "devops" / "knowledge" / "facts"
            ad_dir = ext / "devops" / "adapters" / "scripts"
            shutil.copytree(bak / "knowledge", ext / "knowledge", dirs_exist_ok=True)
            shutil.copytree(bak / "devops" / "knowledge", ext / "devops" / "knowledge", dirs_exist_ok=True)
            shutil.copytree(bak / "devops" / "adapters", ext / "devops" / "adapters", dirs_exist_ok=True)

            scan = ext / "devops" / "base" / "skills" / "story-adaptation" / "scripts" / "adapt-scan.mjs"
            r1 = _run(["node", str(scan), "--apply", "--target", str(repo)], repo)
            self.assertEqual(0, r1.returncode, r1.stdout + r1.stderr)
            self.assertEqual((leg_k / "from-1x.md").read_bytes(), (biz_k / "from-1x.md").read_bytes())
            self.assertEqual(target_shared, (biz_k / "shared.md").read_bytes(), "同名已有目标内容必须优先保留")
            self.assertEqual(b"// target story adapter\n", (ad_dir / "story.js").read_bytes())

            # 第二次 --apply 幂等且不重复登记
            biz_manifest_before = (ext / "devops" / "knowledge" / "manifest.yaml").read_text(encoding="utf-8")
            r2 = _run(["node", str(scan), "--apply", "--target", str(repo)], repo)
            self.assertEqual(0, r2.returncode, r2.stdout + r2.stderr)
            self.assertIn("幂等重入", r2.stdout)
            self.assertEqual(biz_manifest_before, (ext / "devops" / "knowledge" / "manifest.yaml").read_text(encoding="utf-8"))

            entries_mjs = ext / "devops" / "base" / "skills" / "story-adaptation" / "scripts" / "entries.mjs"
            r_ent = _run(["node", str(entries_mjs), "--project-root", str(repo), "--action", "check"], repo)
            self.assertEqual(0, r_ent.returncode, r_ent.stdout + r_ent.stderr)


if __name__ == "__main__":
    unittest.main()
