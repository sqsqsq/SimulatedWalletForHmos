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

    def test_next_initializes_idempotently_and_rejects_legacy_2x_flow(self) -> None:
        """G2：新工程上 help、只读 status 与参数校验全部零写盘；首 next 初始化、重入幂等；旧 2.x flow 明拒并保原件，按公开恢复路线可重起。"""
        usage_file = self.root / "doc" / "usage.json"
        before = sorted(p.relative_to(self.root).as_posix() for p in self.root.rglob("*"))

        # 公开帮助与参数校验（未初始化）：可运行 help 分派到每条命令，非法参数点名规则
        h_all = _run(["node", str(CLI), "--help"], self.root)
        self.assertEqual(0, h_all.returncode)
        self.assertLessEqual(len(h_all.stdout.splitlines()), 20)
        for sub in ("status", "next", "import", "decide", "project", "check", "view", "review", "publish", "update", "dispatch"):
            h_sub = _run(["node", str(CLI), sub, "--help"], self.root)
            self.assertEqual(0, h_sub.returncode, sub)
            self.assertLessEqual(len(h_sub.stdout.splitlines()), 20, sub)
        for args, rule in (
            (["status", "--project-root", str(self.root), "--json"], "missing_feature"),
            (["frobnicate", "--feature", "LOCAL-17", "--project-root", str(self.root), "--json"], "unknown_command"),
            (["status", "--feature", "bad id", "--project-root", str(self.root), "--json"], "invalid_feature_id"),
        ):
            bad = _run(["node", str(CLI), *args], self.root)
            self.assertEqual(1, bad.returncode, bad.stdout + bad.stderr)
            self.assertEqual(rule, json.loads(bad.stdout)["error"]["rule"], bad.stdout)

        # 未初始化 status 严格只读：连续两次同字节，本地单与系统单同一 S1 起点；help、status 与参数校验整棵树零写盘
        for feat, expected_src in (("LOCAL-17", "local"), ("AR90001", "system")):
            r1 = _run(["node", str(CLI), "status", "--feature", feat, "--project-root", str(self.root), "--json"], self.root)
            r2 = _run(["node", str(CLI), "status", "--feature", feat, "--project-root", str(self.root), "--json"], self.root)
            self.assertEqual(0, r1.returncode, r1.stdout + r1.stderr)
            self.assertEqual(r1.stdout, r2.stdout, "连续两次只读 status 输出不一致")
            doc = json.loads(r1.stdout)
            self.assertEqual({"ok": True, "feature": feat, "source": expected_src,
                              "stage": "S1", "outcome": "action", "work_remaining": True, "next": "next", "evidence": []}, doc)
        self.assertEqual(before, sorted(p.relative_to(self.root).as_posix() for p in self.root.rglob("*")),
                         "help / 只读 status / 参数校验都不应写盘或建 usage")

        # next --preview：S07 §3.1 全程只读、不建目录、不初始化、不记 usage
        r_prev = _run(["node", str(CLI), "next", "--feature", "LOCAL-PREV", "--preview", "--project-root", str(self.root), "--json"], self.root)
        self.assertEqual(0, r_prev.returncode)
        self.assertFalse(json.loads(r_prev.stdout)["initialized"])
        self.assertFalse((self.root / "doc" / "features" / "LOCAL-PREV").exists(), "next --preview 不得新建需求目录")
        self.assertFalse(usage_file.exists(), "next --preview 不应私自写 doc/usage.json")

        # 旧版 2.x story-flow.json：status 与 next 都明拒、原件与现场零改动；按公开恢复路线清理后 next 可重起
        leg_dir = self.root / "doc" / "features" / "LEGACY-1" / "AR" / "story-src"
        leg_dir.mkdir(parents=True, exist_ok=True)
        leg_file = leg_dir / "story-flow.json"
        leg_bytes = b'{"schema":7,"status":"gathering"}\n'
        leg_file.write_bytes(leg_bytes)
        leg_before = sorted(p.relative_to(self.root).as_posix() for p in self.root.rglob("*"))
        for cmd in ("status", "next"):
            r_leg = _run(["node", str(CLI), cmd, "--feature", "LEGACY-1", "--project-root", str(self.root), "--json"], self.root)
            self.assertEqual(1, r_leg.returncode, r_leg.stdout + r_leg.stderr)
            err = json.loads(r_leg.stdout)
            self.assertFalse(err["ok"])
            self.assertEqual("legacy_2x_flow_unsupported", err["error"]["rule"])
            self.assertEqual("doc/features/LEGACY-1/AR/story-src/story-flow.json", err["error"]["path"])
            self.assertIn("story-cli next", err["error"]["action"], "拒绝时须指回公开的重起命令")
        # check --deliver 同样统一经过 loadStateForFeature，不走旧 fallback 并点名 story-flow.json
        (self.root / "doc" / "features" / "LEGACY-1" / "AR" / "story.md").write_text("# LEGACY-1 旧稿\n", encoding="utf-8")
        r_chk_del = _run(["node", str(CLI), "check", "--deliver", "--feature", "LEGACY-1", "--project-root", str(self.root), "--json"], self.root)
        self.assertEqual(1, r_chk_del.returncode, r_chk_del.stdout + r_chk_del.stderr)
        chk_doc = json.loads(r_chk_del.stdout)
        self.assertFalse(chk_doc["deliverable"])
        self.assertTrue(any("story-flow.json" in p for p in chk_doc["problems"]), chk_doc)
        (self.root / "doc" / "features" / "LEGACY-1" / "AR" / "story.md").unlink()
        self.assertEqual(leg_bytes, leg_file.read_bytes())
        self.assertEqual(leg_before, sorted(p.relative_to(self.root).as_posix() for p in self.root.rglob("*")),
                         "旧 2.x 现场被拒时不应新建 state.json 或改写任何文件")

        # 旧版 schema 5 materials.json：import、requiredAnswers 与 imagesIn 统一明拒，不静默归一化为 schema 5
        sch5_dir = self.root / "doc" / "features" / "LEGACY-MAT" / "AR" / "story-src"
        sch5_dir.mkdir(parents=True, exist_ok=True)
        (sch5_dir / "state.json").write_text('{"schema":1,"feature":"LEGACY-MAT"}\n', encoding="utf-8")
        (sch5_dir / "materials.json").write_text('{"schema":5,"feature":"LEGACY-MAT","sources":[],"materials":[]}\n', encoding="utf-8")
        r_sch5_imp = _run(["node", str(CLI), "import", "--feature", "LEGACY-MAT", "--project-root", str(self.root), "--json"], self.root)
        self.assertEqual(1, r_sch5_imp.returncode, r_sch5_imp.stdout + r_sch5_imp.stderr)
        self.assertIn("schema 1", r_sch5_imp.stdout + r_sch5_imp.stderr)
        mat_mod = (DEV_EXT / "base" / "skills" / "story" / "scripts" / "core" / "materials.mjs").resolve().as_uri()
        fig_mod = (DEV_EXT / "base" / "skills" / "story" / "scripts" / "core" / "figures.mjs").resolve().as_uri()
        probe = (
            "const [mUrl, fUrl, root, feat] = process.argv.slice(1);"
            "const m = await import(mUrl); const f = await import(fUrl);"
            "const ans = m.requiredAnswers({ projectRoot: root, featureRoot: root + '/doc/features/' + feat, args: { feature: feat } });"
            "const img = f.imagesIn({ schema: 5, materials: [] });"
            "process.stdout.write(JSON.stringify({ ans, img }));"
        )
        r_probe = _run(["node", "--input-type=module", "-e", probe, mat_mod, fig_mod, str(self.root), "LEGACY-MAT"], self.root)
        self.assertEqual(0, r_probe.returncode, r_probe.stderr)
        p_res = json.loads(r_probe.stdout)
        self.assertTrue(any("schema" in x for x in p_res["ans"]["problems"]), p_res)
        self.assertIn("schema 1", p_res["img"]["gap"], p_res)
        leg_file.unlink()
        r_restart = _run(["node", str(CLI), "next", "--feature", "LEGACY-1", "--project-root", str(self.root), "--json"], self.root)
        self.assertEqual(0, r_restart.returncode, r_restart.stdout + r_restart.stderr)
        self.assertTrue(json.loads(r_restart.stdout)["initialized"])
        self.assertEqual({"schema": 1, "feature": "LEGACY-1"}, json.loads((leg_dir / "state.json").read_text(encoding="utf-8")))

        # 首 next 初始化：建骨架与 state.json、写 usage begin，五槽短卡不超限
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
        readme_file = self.root / "doc" / "features" / "LOCAL-17" / "inbox" / "README.md"
        self.assertTrue(readme_file.is_file())
        self.assertTrue(usage_file.is_file(), "S06：有效 next 触发 S1 应写入 doc/usage.json begin")
        usage_before_status = usage_file.read_bytes()
        state_bytes, readme_bytes = state_file.read_bytes(), readme_file.read_bytes()

        # 重入幂等：不重复初始化，state.json 与收件箱说明原字节不变，同一张卡
        r2 = _run(["node", str(CLI), "next", "--feature", "LOCAL-17", "--project-root", str(self.root), "--json"], self.root)
        self.assertEqual(0, r2.returncode)
        d2 = json.loads(r2.stdout)
        self.assertFalse(d2["initialized"])
        self.assertEqual((d1["stage"], d1["next"], d1["card"]), (d2["stage"], d2["next"], d2["card"]))
        self.assertEqual(state_bytes, state_file.read_bytes(), "重入 next 不应改写 state.json")
        self.assertEqual(readme_bytes, readme_file.read_bytes())

        # 已初始化后 status 仍只读
        s1 = _run(["node", str(CLI), "status", "--feature", "LOCAL-17", "--project-root", str(self.root), "--json"], self.root)
        s2 = _run(["node", str(CLI), "status", "--feature", "LOCAL-17", "--project-root", str(self.root), "--json"], self.root)
        self.assertEqual(0, s1.returncode)
        self.assertEqual(s1.stdout, s2.stdout)
        self.assertEqual(usage_before_status, usage_file.read_bytes(), "status 不应修改 doc/usage.json")
        self.assertEqual(state_bytes, state_file.read_bytes(), "status 不应修改 state.json")


        # 导入材料、确认并推进到 S2 import --scope：卡片统一指向 rules/inbox_import.md（不再引用已退场 init_analysis.md）
        self.assertIn("rules/inbox_import.md", d1["card"])
        ar_inbox = self.root / "doc" / "features" / "AR90009" / "inbox"
        ar_inbox.mkdir(parents=True, exist_ok=True)
        (ar_inbox / "prd.md").write_text("# 需求\n", encoding="utf-8")
        (ar_inbox / ".classify.json").write_text('{"prd.md":"RR"}\n', encoding="utf-8")
        self.assertEqual(0, _run(["node", str(CLI), "next", "--feature", "AR90009", "--project-root", str(self.root), "--json"], self.root).returncode)
        self.assertEqual(0, _run(["node", str(CLI), "import", "--feature", "AR90009", "--project-root", str(self.root), "--json"], self.root).returncode)
        r_s2q = _run(["node", str(CLI), "next", "--feature", "AR90009", "--project-root", str(self.root), "--json"], self.root)
        d_s2q = json.loads(r_s2q.stdout)
        self.assertEqual((0, "S2"), (r_s2q.returncode, d_s2q["stage"]), d_s2q)
        self.assertEqual(0, _run(["node", str(CLI), "decide", "--feature", "AR90009", "--id", d_s2q["question"], "--basis", d_s2q["basis"], "--choice", "confirm_scope", "--reply", "确认", "--project-root", str(self.root), "--json"], self.root).returncode)
        r_s2 = _run(["node", str(CLI), "next", "--feature", "AR90009", "--project-root", str(self.root), "--json"], self.root)
        d_s2 = json.loads(r_s2.stdout)
        self.assertEqual((0, "S2", "import --scope"), (r_s2.returncode, d_s2["stage"], d_s2["next"]), d_s2)
        self.assertIn("rules/inbox_import.md", d_s2["card"])
        self.assertNotIn("init_analysis.md", d_s2["card"])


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
            self.assertFalse((leg_k / "from-1x.md").exists(), "已核实同字节迁入的旧原件应被安全清理")
            self.assertTrue((biz_k / "from-1x.md").is_file(), "迁入目标件应落盘")
            self.assertEqual(target_shared, (biz_k / "shared.md").read_bytes(), "同名已有目标内容必须优先保留")
            self.assertTrue((leg_k / "shared.md").is_file(), "内容分歧的旧原件必须保留不得删除")
            self.assertIn("shared.md", r1.stdout)
            self.assertEqual(b"// target story adapter\n", (ad_dir / "story.js").read_bytes())

            # 第二次 --apply 幂等且不重复登记，仍保留分歧原件并披露
            biz_manifest_before = (ext / "devops" / "knowledge" / "manifest.yaml").read_text(encoding="utf-8")
            r2 = _run(["node", str(scan), "--apply", "--target", str(repo)], repo)
            self.assertEqual(0, r2.returncode, r2.stdout + r2.stderr)
            self.assertIn("幂等重入", r2.stdout)
            self.assertIn("shared.md", r2.stdout)
            self.assertTrue((leg_k / "shared.md").is_file())
            self.assertEqual(biz_manifest_before, (ext / "devops" / "knowledge" / "manifest.yaml").read_text(encoding="utf-8"))

            # S07：1.x 迁后重入（missing 为空时清理已登记同字节件）、非普通/无关/损坏件保留现场、只读 --status/--check 零写
            (ext / "knowledge" / "README-1x.txt").write_text("non-knowledge note\n", encoding="utf-8")
            non_ord_dir = leg_k / "dir-as-doc.md"
            non_ord_dir.mkdir(parents=True, exist_ok=True)
            reentry_src = leg_k / "reentry-1x.md"
            reentry_bytes = b"---\nname: Reentry1x\nkind: facts\nform: facets\napplies_when: \xe9\x87\x8d\xe5\x85\xa5\xe6\xb8\x85\xe7\x90\x86\n---\n\n## \xe9\x9d\xa2\n\n\xe5\x86\x85\xe5\xae\xb9\xe3\x80\x82\n"
            reentry_src.write_bytes(reentry_bytes)
            r_pend = _run(["node", str(scan), "--apply", "--target", str(repo)], repo)
            self.assertEqual(1, r_pend.returncode, r_pend.stdout + r_pend.stderr)
            self.assertTrue(reentry_src.is_file(), "未登记进 manifest.yaml 前不得清理旧原件")
            self.assertEqual(reentry_bytes, (biz_k / "reentry-1x.md").read_bytes())

            biz_mf_file = ext / "devops" / "knowledge" / "manifest.yaml"
            biz_mf_file.write_text(
                biz_mf_file.read_text(encoding="utf-8") + "  - {path: facts/reentry-1x.md, enabled: true}\n",
                encoding="utf-8",
            )
            # 只读 --status 与 --check 零写零删（即使此刻 reentry-1x.md 已可清理）
            st_ro = json.loads(_run(["node", str(scan), "--status", "--target", str(repo)], repo).stdout)
            self.assertIn("knowledge/facts/reentry-1x.md", st_ro.get("knowledge_migration_cleanable") or [])
            self.assertIn("knowledge/facts/shared.md", " ".join(st_ro.get("knowledge_migration_divergences") or []))
            r_chk_ro = _run(["node", str(scan), "--check", "--target", str(repo)], repo)
            self.assertEqual(0, r_chk_ro.returncode, r_chk_ro.stdout + r_chk_ro.stderr)
            self.assertTrue(reentry_src.is_file(), "只读 --status/--check 不得删除旧原件")

            r_reclean = _run(["node", str(scan), "--apply", "--target", str(repo)], repo)
            self.assertEqual(0, r_reclean.returncode, r_reclean.stdout + r_reclean.stderr)
            self.assertFalse(reentry_src.exists(), "missing 为空时重跑 --apply 应清理已核实同字节迁入的原件")
            self.assertEqual(reentry_bytes, (biz_k / "reentry-1x.md").read_bytes())
            self.assertTrue((ext / "knowledge" / "README-1x.txt").is_file(), "非知识文件不得删除")
            self.assertTrue(non_ord_dir.is_dir(), "非普通文件必须保留现场")
            self.assertTrue((leg_k / "shared.md").is_file(), "分歧原件仍保留")

            # 损坏旧知识停止写入并保留现场
            bad_leg = leg_k / "corrupt-1x.md"
            bad_leg.write_text("---\nkind: facts\nform: broken_form\n---\nbad\n", encoding="utf-8")
            r_bad = _run(["node", str(scan), "--apply", "--target", str(repo)], repo)
            self.assertEqual(2, r_bad.returncode, r_bad.stdout + r_bad.stderr)
            self.assertTrue(bad_leg.is_file())
            bad_leg.unlink()

            entries_mjs = ext / "devops" / "base" / "skills" / "story-adaptation" / "scripts" / "entries.mjs"
            r_ent = _run(["node", str(entries_mjs), "--project-root", str(repo), "--action", "check"], repo)
            self.assertEqual(0, r_ent.returncode, r_ent.stdout + r_ent.stderr)


if __name__ == "__main__":
    unittest.main()
