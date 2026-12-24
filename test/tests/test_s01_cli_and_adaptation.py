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
        """S03/G2：help、只读 status 与参数校验零写盘；已退出 next 明拒；init 仅取材即止（零 state.json/蓝图/usage）；旧 2.x flow 与 schema 5 明拒并保原件。"""
        usage_file = self.root / "doc" / "usage.json"
        before = sorted(p.relative_to(self.root).as_posix() for p in self.root.rglob("*"))

        # 公开帮助与参数校验（未初始化）：可运行 help 分派到每条命令，非法参数点名规则
        h_all = _run(["node", str(CLI), "--help"], self.root)
        self.assertEqual(0, h_all.returncode)
        self.assertLessEqual(len(h_all.stdout.splitlines()), 20)
        for sub in ("init", "status", "import", "check", "view", "publish", "update"):
            h_sub = _run(["node", str(CLI), sub, "--help"], self.root)
            self.assertEqual(0, h_sub.returncode, sub)
            self.assertLessEqual(len(h_sub.stdout.splitlines()), 20, sub)
        for args, rule in (
            (["status", "--project-root", str(self.root), "--json"], "missing_feature"),
            (["next", "--feature", "LOCAL-17", "--project-root", str(self.root), "--json"], "unknown_command"),
            (["frobnicate", "--feature", "LOCAL-17", "--project-root", str(self.root), "--json"], "unknown_command"),
            (["status", "--feature", "bad id", "--project-root", str(self.root), "--json"], "invalid_feature_id"),
        ):
            bad = _run(["node", str(CLI), *args], self.root)
            self.assertEqual(1, bad.returncode, bad.stdout + bad.stderr)
            self.assertEqual(rule, json.loads(bad.stdout)["error"]["rule"], bad.stdout)

        # 未初始化 status 严格只读：连续两次同字节，help、status 与参数校验整棵树零写盘
        for feat, expected_src in (("LOCAL-17", "local"), ("AR90001", "system")):
            r1 = _run(["node", str(CLI), "status", "--feature", feat, "--project-root", str(self.root), "--json"], self.root)
            r2 = _run(["node", str(CLI), "status", "--feature", feat, "--project-root", str(self.root), "--json"], self.root)
            self.assertEqual(0, r1.returncode, r1.stdout + r1.stderr)
            self.assertEqual(r1.stdout, r2.stdout, "连续两次只读 status 输出不一致")
            doc = json.loads(r1.stdout)
            self.assertEqual({
                "ok": True,
                "feature": feat,
                "source": expected_src,
                "story": False,
                "output_root": f"doc/features/{feat}",
                "story_path": f"doc/features/{feat}/AR/story.md",
                "inventory": {
                    "inbox": "inbox",
                    "exists": False,
                    "items": [],
                    "direct_items": [],
                    "missing": [],
                    "gaps": [],
                },
            }, doc)
        self.assertEqual(before, sorted(p.relative_to(self.root).as_posix() for p in self.root.rglob("*")),
                         "help / 只读 status / 参数校验都不应写盘或建 usage")

        # 旧版 2.x story-flow.json：status 明拒、原件与现场零改动
        leg_dir = self.root / "doc" / "features" / "LEGACY-1" / "AR" / "story-src"
        leg_dir.mkdir(parents=True, exist_ok=True)
        leg_file = leg_dir / "story-flow.json"
        leg_bytes = b'{"schema":7,"status":"gathering"}\n'
        leg_file.write_bytes(leg_bytes)
        leg_before = sorted(p.relative_to(self.root).as_posix() for p in self.root.rglob("*"))
        r_leg = _run(["node", str(CLI), "status", "--feature", "LEGACY-1", "--project-root", str(self.root), "--json"], self.root)
        self.assertEqual(1, r_leg.returncode, r_leg.stdout + r_leg.stderr)
        err = json.loads(r_leg.stdout)
        self.assertFalse(err["ok"])
        self.assertEqual("unsupported_src_state", err["error"]["rule"])
        self.assertEqual("doc/features/LEGACY-1/AR/story-src/story-flow.json", err["error"]["path"])
        self.assertNotIn("旧运行", err["error"]["observed"])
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

        # 旧版 schema 5 materials.json：import 与 resolveAdoptedMaterials 统一明拒，且 imagesIn/parseChapter 已清退
        sch5_dir = self.root / "doc" / "features" / "LEGACY-MAT" / "AR" / "story-src"
        sch5_dir.mkdir(parents=True, exist_ok=True)
        (sch5_dir / "materials.json").write_text('{"schema":5,"feature":"LEGACY-MAT","sources":[],"materials":[]}\n', encoding="utf-8")
        r_sch5_imp = _run(["node", str(CLI), "import", "--feature", "LEGACY-MAT", "--project-root", str(self.root), "--json"], self.root)
        self.assertEqual(1, r_sch5_imp.returncode, r_sch5_imp.stdout + r_sch5_imp.stderr)
        self.assertIn("schema 1", r_sch5_imp.stdout + r_sch5_imp.stderr)
        adopt_mod = (DEV_EXT/"base/skills/story/scripts/core/material-adoption.mjs").resolve().as_uri()
        doc_mod = (DEV_EXT/"base/skills/story/scripts/core/story-doc.mjs").resolve().as_uri()
        fig_mod = (DEV_EXT/"base/skills/story/scripts/core/figures.mjs").resolve().as_uri()
        probe = (
            "const adopt = await import(process.argv[1]);"
            "const docM = await import(process.argv[2]);"
            "const figM = await import(process.argv[3]);"
            "const r = adopt.resolveAdoptedMaterials(process.argv[4], 'LEGACY-MAT', { featureRoot: process.argv[5] });"
            "process.stdout.write(JSON.stringify({ gaps: r.adopted_gaps, hasParseChapter: 'parseChapter' in docM, hasImagesIn: 'imagesIn' in figM }));"
        )
        r_probe = _run(["node", "--input-type=module", "-e", probe, adopt_mod, doc_mod, fig_mod,
                        str(self.root), str(self.root / "doc/features/LEGACY-MAT")], self.root)
        self.assertEqual(0, r_probe.returncode, r_probe.stderr)
        p_res = json.loads(r_probe.stdout)
        self.assertTrue(any("schema 1" in str(g) for g in p_res["gaps"]), p_res)
        self.assertFalse(p_res["hasParseChapter"], "零生产调用的 parseChapter 必须已清退")
        self.assertFalse(p_res["hasImagesIn"], "零生产调用的 imagesIn 必须已清退")

        # S03 init：仅拉取/转换本地材料即止，不创建 state.json、不建蓝图、不写 doc/usage.json
        loc_inbox = self.root / "doc" / "features" / "LOCAL-17" / "inbox"
        loc_inbox.mkdir(parents=True, exist_ok=True)
        (loc_inbox / "prd.md").write_text("# 本地需求\n\n支持数字车钥匙分享。\n", encoding="utf-8")
        r_init = _run(["node", str(CLI), "init", "LOCAL-17", "--project-root", str(self.root), "--json"], self.root)
        self.assertEqual(0, r_init.returncode, r_init.stdout + r_init.stderr)
        d_init = json.loads(r_init.stdout)
        self.assertTrue(d_init["ok"])
        self.assertEqual("local", d_init["mode"])
        self.assertEqual(1, len(d_init["items"]))
        self.assertFalse((self.root / "doc" / "features" / "LOCAL-17" / "AR" / "story-src" / "state.json").exists())
        self.assertFalse((self.root / "doc" / "features" / "LOCAL-17" / "blueprint").exists())
        self.assertFalse(usage_file.exists(), "story-cli init 仅取材，不预写 doc/usage.json")
        self.assertNotIn("confirmation_handoff", d_init, "独立 init 不带 --session-ref 时不附加确认交接块")

        # S01 返修3：带 --session-ref 时 init 直接返回 confirmation_handoff（免额外 status 往返），
        # 且 --request-file 缺失时 status 与 import 均明拒，不降级猜最近或默认单
        r_init_s = _run(
            ["node", str(CLI), "init", "LOCAL-17", "--session-ref", "s1#u1", "--project-root", str(self.root), "--json"],
            self.root,
        )
        self.assertEqual(0, r_init_s.returncode, r_init_s.stdout + r_init_s.stderr)
        d_init_s = json.loads(r_init_s.stdout)
        handoff = d_init_s.get("confirmation_handoff") or {}
        self.assertEqual("s1#u1", handoff.get("session_ref"))
        self.assertEqual("u1", handoff.get("user_id"))
        self.assertEqual("doc/features/LOCAL-17/inbox", handoff.get("inbox_rel"))
        self.assertEqual(["import", "--feature", "LOCAL-17", "--session-ref", "s1#u1", "--json"], handoff.get("next_import_args"))
        self.assertEqual(1, len(handoff.get("inbox_items") or []))

        for sub in ("status", "import"):
            bad_req = _run(
                ["node", str(CLI), sub, "--feature", "LOCAL-17", "--request-file", "doc/features/LOCAL-17/missing-request.json",
                 "--project-root", str(self.root), "--json"],
                self.root,
            )
            self.assertEqual(1, bad_req.returncode, f"{sub} 对无效 --request-file 必须明拒：{bad_req.stdout}{bad_req.stderr}")
            self.assertFalse(json.loads(bad_req.stdout)["ok"], bad_req.stdout)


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
            from_1x_bytes = (leg_k / "from-1x.md").read_bytes()
            # S07 §3.1: 同路径目标与旧件内容不同时须报 conflicts，保留目标为生效稿、旧件为分歧原件，不静默放行
            r_div = _run(["node", str(scan), "--apply", "--target", str(repo)], repo)
            self.assertEqual(2, r_div.returncode, r_div.stdout + r_div.stderr)
            self.assertIn("内容不同", r_div.stderr)
            self.assertEqual(target_shared, (biz_k / "shared.md").read_bytes(), "同名已有目标内容必须优先保留")
            self.assertTrue((leg_k / "shared.md").is_file(), "分歧旧件必须保留供人工合入")

            # 人工合入后移除分歧旧件，重跑 --apply：无旧登记清单时绝不无条件写 enabled: true 或提前删旧源，列明待确认；人工登记后再重跑清理已迁旧源与空目录
            (leg_k / "shared.md").unlink()
            r_unconf = _run(["node", str(scan), "--apply", "--target", str(repo)], repo)
            self.assertEqual(1, r_unconf.returncode, r_unconf.stdout + r_unconf.stderr)
            self.assertIn("facts/from-1x.md", r_unconf.stderr)
            self.assertEqual(from_1x_bytes, (biz_k / "from-1x.md").read_bytes())
            self.assertTrue((leg_k / "from-1x.md").is_file(), "S07: 未确认旧源不得在首次自动删源")
            self.assertEqual(target_shared, (biz_k / "shared.md").read_bytes(), "同名已有目标内容必须优先保留")
            # 维护者在清单显式确认启停后重跑 --apply：核同字节并清理已登记旧源与空目录
            (ext / "devops" / "knowledge" / "manifest.yaml").write_text(
                "entries:\n  - {path: facts/from-1x.md, enabled: true}\n  - {path: facts/shared.md, enabled: true}\n",
                encoding="utf-8",
            )
            r1 = _run(["node", str(scan), "--apply", "--target", str(repo)], repo)
            self.assertEqual(0, r1.returncode, r1.stdout + r1.stderr)
            self.assertEqual(from_1x_bytes, (biz_k / "from-1x.md").read_bytes())
            self.assertFalse((leg_k / "from-1x.md").exists(), "已验证同字节迁入并显式登记的旧源应清理")
            self.assertFalse((ext / "knowledge").exists(), "S07 §3.1: 迁空后的旧知识空目录应由 rmdirSync 真实清理")
            self.assertEqual(target_shared, (biz_k / "shared.md").read_bytes(), "同名已有目标内容必须优先保留")
            self.assertEqual(b"// target story adapter\n", (ad_dir / "story.js").read_bytes())

            # S07 §3.1 修订18：已有合法 manifest 下的混合迁移——同一次同时存在
            # (1) 已登记同字节旧源、(2) 异字节冲突旧源、(3) 未登记合法旧源
            # 冲突只排除冲突项本身，不短路清理已登记同字节项，也不隐藏待登记 pending！
            mixed_reg_dir = ext / "knowledge" / "facts"
            mixed_reg_dir.mkdir(parents=True, exist_ok=True)
            (mixed_reg_dir / "from-1x.md").write_bytes(from_1x_bytes)  # 已登记同字节
            (mixed_reg_dir / "shared.md").write_text("---\nname: DiffShared\nkind: facts\nform: facets\napplies_when: 冲突\n---\n\n## 面\n\n冲突稿。\n", encoding="utf-8")
            unreg_bytes = b"---\nname: UnregNew\nkind: facts\nform: facets\napplies_when: \xe6\x96\xb0\xe5\xa2\x9e\n---\n\n## \xe9\x9d\xa2\n\n\xe6\x9c\xaa\xe7\x99\xbb\xe8\xae\xb0\xe5\x86\x85\xe5\xae\xb9\xe3\x80\x82\n"
            (mixed_reg_dir / "unreg-new.md").write_bytes(unreg_bytes)
            r_mix_st = _run(["node", str(scan), "--status", "--target", str(repo)], repo)
            self.assertEqual(0, r_mix_st.returncode, r_mix_st.stdout + r_mix_st.stderr)
            st_mix = json.loads(r_mix_st.stdout)
            self.assertTrue(st_mix.get("knowledge_migration_conflicts"), st_mix)
            self.assertEqual(["facts/unreg-new.md"], st_mix.get("pending_knowledge_registration"), st_mix)

            r_mix = _run(["node", str(scan), "--apply", "--target", str(repo)], repo)
            self.assertEqual(2, r_mix.returncode, r_mix.stdout + r_mix.stderr)
            self.assertIn("内容不同", r_mix.stderr)
            self.assertIn("facts/unreg-new.md", r_mix.stderr, "冲突不得屏蔽其余未登记 pending 项")
            self.assertFalse((mixed_reg_dir / "from-1x.md").exists(), "已登记同字节项不应被其他项冲突短路保留")
            self.assertTrue((mixed_reg_dir / "shared.md").is_file(), "异字节冲突旧源必须保留")
            self.assertTrue((mixed_reg_dir / "unreg-new.md").is_file(), "未登记项旧源在登记前必须保留")
            self.assertEqual(unreg_bytes, (biz_k / "unreg-new.md").read_bytes(), "未登记合法项应独占发布至目标")

            # manifest 损坏时全量保护原件（零删除）
            biz_manifest_path = ext / "devops" / "knowledge" / "manifest.yaml"
            biz_manifest_good = biz_manifest_path.read_text(encoding="utf-8")
            (mixed_reg_dir / "from-1x.md").write_bytes(from_1x_bytes)
            try:
                biz_manifest_path.write_text("entries: [\nbroken\n", encoding="utf-8")
                r_corrupt = _run(["node", str(scan), "--apply", "--target", str(repo)], repo)
                self.assertEqual(2, r_corrupt.returncode, r_corrupt.stdout + r_corrupt.stderr)
                self.assertTrue((mixed_reg_dir / "from-1x.md").is_file(), "manifest 损坏时不得删除任何旧源")
            finally:
                biz_manifest_path.write_text(biz_manifest_good, encoding="utf-8")

            # 解决冲突并登记 unreg-new.md 后重跑 --apply -> 全部清理且空目录彻底移除
            (mixed_reg_dir / "shared.md").unlink()
            biz_manifest_path.write_text(
                biz_manifest_good.rstrip() + '\n  - {path: "facts/unreg-new.md", enabled: true}\n',
                encoding="utf-8",
            )
            r_fin = _run(["node", str(scan), "--apply", "--target", str(repo)], repo)
            self.assertEqual(0, r_fin.returncode, r_fin.stdout + r_fin.stderr)
            self.assertFalse((ext / "knowledge").exists(), "全部迁完后旧 knowledge 空目录应清理完毕")

            # 第二次 --apply 幂等且不重复登记
            biz_manifest_before = biz_manifest_path.read_text(encoding="utf-8")
            r2 = _run(["node", str(scan), "--apply", "--target", str(repo)], repo)
            self.assertEqual(0, r2.returncode, r2.stdout + r2.stderr)
            self.assertIn("幂等重入", r2.stdout)
            self.assertEqual(biz_manifest_before, biz_manifest_path.read_text(encoding="utf-8"))

            entries_mjs = ext / "devops" / "base" / "skills" / "story-adaptation" / "scripts" / "entries.mjs"
            r_ent = _run(["node", str(entries_mjs), "--project-root", str(repo), "--action", "check"], repo)
            self.assertEqual(0, r_ent.returncode, r_ent.stdout + r_ent.stderr)

            # 关联项1：两座已选宿主桥（opencode + claude）只缺一座时，entries check / adapt-scan --status / --check 共享同一原生判定并全部拒绝
            cfg_path = repo / "framework.config.json"
            cfg_orig = cfg_path.read_text(encoding="utf-8")
            try:
                cfg_two = json.loads(cfg_orig)
                cfg_two["materialized_adapters"] = ["opencode", "claude"]
                cfg_path.write_text(json.dumps(cfg_two, indent=2) + "\n", encoding="utf-8")
                r_ent_miss = _run(["node", str(entries_mjs), "--project-root", str(repo), "--action", "check"], repo)
                self.assertEqual(1, r_ent_miss.returncode, f"两座已选桥缺 claude 桥时 entries check 必须拦截：{r_ent_miss.stdout}{r_ent_miss.stderr}")
                r_st_miss = _run(["node", str(scan), "--status", "--target", str(repo)], repo)
                self.assertEqual(1, r_st_miss.returncode, f"缺一座桥时 adapt-scan --status 必须拒报可用：{r_st_miss.stdout}{r_st_miss.stderr}")
                st_miss_doc = json.loads(r_st_miss.stdout)
                self.assertFalse(st_miss_doc.get("adaptation_complete"), st_miss_doc)
                self.assertTrue((st_miss_doc.get("entries") or {}).get("problems"), st_miss_doc)
                r_chk_miss = _run(["node", str(scan), "--check", "--target", str(repo)], repo)
                self.assertNotEqual(0, r_chk_miss.returncode, r_chk_miss.stdout + r_chk_miss.stderr)
            finally:
                cfg_path.write_text(cfg_orig, encoding="utf-8")

            # S19：① 启用知识缺件报错不静默参算摘要；② entries 核 validation_inputs 四态（unrecorded/mismatch）；
            #      ③ adapt-scan 对 present 输出「适配器脚本在场（连通未实核）」绝不报「对接已核」；
            #      ④ 非默认 extension_dir 相对执行模拟反馈；⑤ describeEdition 在正文/图/依据变化时驱动 edition_id；⑥ D9 清零
            # (1) 启用知识缺件 -> parseBizKnowledgeManifest / computeEnabledKnowledgeDigest / entries 均明拒
            missing_k_manifest = biz_manifest_path.read_text(encoding="utf-8")
            try:
                biz_manifest_path.write_text(
                    missing_k_manifest.rstrip() + '\n  - {path: "facts/absent-doc.md", enabled: true}\n',
                    encoding="utf-8",
                )
                r_ent_kmiss = _run(["node", str(entries_mjs), "--project-root", str(repo), "--action", "check"], repo)
                self.assertEqual(1, r_ent_kmiss.returncode, r_ent_kmiss.stdout + r_ent_kmiss.stderr)
                self.assertEqual("corrupt_manifest", json.loads(r_ent_kmiss.stdout)["status"])
                k_mod = (ext / "devops/base/hooks/shared/knowledge.mjs").resolve().as_uri()
                r_dig = _run(["node", "--input-type=module", "-e",
                              "const k = await import(process.argv[1]);"
                              "try { k.computeEnabledKnowledgeDigest(process.argv[2], [{path:'facts/absent-doc.md', enabled:true}]); console.log('UNEXPECTED'); }"
                              "catch (e) { console.log('REJECTED:' + e.message); }",
                              k_mod, str(ext)], repo)
                self.assertIn("REJECTED:", r_dig.stdout)
            finally:
                biz_manifest_path.write_text(missing_k_manifest, encoding="utf-8")

            # (2) 启用 story-validation 后核 validation_inputs 的 unrecorded 与 mismatch 均报 binding_drift
            harness = repo / "framework" / "harness"
            ts_reg = str(harness / "node_modules" / "ts-node" / "register" / "transpile-only.js")
            r_en_val = _run(["node", "-r", ts_reg, str(harness / "scripts" / "extension.ts"),
                             "enable", "--project-root", str(repo), "--ability", "devops", "--binding", "story-validation"], harness)
            self.assertEqual(0, r_en_val.returncode, r_en_val.stdout + r_en_val.stderr)
            host_mf_path = ext / "manifest.yaml"
            host_mf_orig = host_mf_path.read_text(encoding="utf-8")
            try:
                hm_doc = yaml.safe_load(host_mf_orig)
                dep_key = "base/skills/story/scripts/core/story-check.mjs"
                self.assertIn(dep_key, hm_doc["plugins"]["devops"]["files"])
                del hm_doc["plugins"]["devops"]["files"][dep_key]
                host_mf_path.write_text(yaml.safe_dump(hm_doc, allow_unicode=True, sort_keys=False), encoding="utf-8")
                r_unrec = _run(["node", str(entries_mjs), "--project-root", str(repo), "--action", "check", "--purpose", "validation"], repo)
                self.assertEqual(1, r_unrec.returncode, r_unrec.stdout + r_unrec.stderr)
                unrec_doc = json.loads(r_unrec.stdout)
                self.assertEqual("binding_drift", unrec_doc["status"], unrec_doc)
                self.assertTrue(any("未登记" in m and "story-check.mjs" in m for m in unrec_doc["broken_bindings"]), unrec_doc)
            finally:
                host_mf_path.write_text(host_mf_orig, encoding="utf-8")

            # (3) adapt-scan --check 对 present 适配器绝不报「对接已核」，且清零 2.0 维护文案
            r_chk_ok = _run(["node", str(scan), "--check", "--target", str(repo)], repo)
            self.assertEqual(0, r_chk_ok.returncode, r_chk_ok.stdout + r_chk_ok.stderr)
            self.assertIn("适配器脚本在场（连通未实核）", r_chk_ok.stdout)
            self.assertNotIn("对接（present）已核", r_chk_ok.stdout)
            self.assertNotIn("2.0 插件布局", r_chk_ok.stdout)

            # (4) demo 模拟反馈 SKILL.md 不硬编码 doc/extensions/devops/，复制到自定义 extension_dir 后相对执行成功
            import os
            fb_skill = (REPO_ROOT / "demo/doc/extensions/devops/adapters/skills/feedback/SKILL.md").read_text(encoding="utf-8")
            self.assertNotIn("node doc/extensions/devops/", fb_skill)
            custom_fb_dir = Path(td) / "custom-ext-root" / "my-ext" / "devops" / "adapters" / "skills" / "feedback"
            shutil.copytree(REPO_ROOT / "demo/doc/extensions/devops/adapters/skills/feedback", custom_fb_dir)
            fb_tmp = Path(td) / "custom-ext-root" / ".tmp-fb"
            fb_tmp.mkdir(parents=True)
            r_fb = subprocess.run(
                ["node", str(custom_fb_dir / "record-mock.mjs"), "--text", "自定义目录模拟反馈"],
                cwd=str(Path(td) / "custom-ext-root"),
                env={**os.environ, "TMP": str(fb_tmp), "TEMP": str(fb_tmp)},
                capture_output=True, text=True, encoding="utf-8",
            )
            self.assertEqual(0, r_fb.returncode, r_fb.stdout + r_fb.stderr)
            fb_out = json.loads(r_fb.stdout)
            self.assertFalse(fb_out["sent"])
            self.assertTrue(Path(fb_out["saved_to"]).is_file())

            # (5) describeEdition 接入 story-cli status：正文、图或材料依据任一变化均驱动 edition_id 变化
            ed_story = repo / "doc/features/ED19/AR/story.md"
            ed_fig = repo / "doc/features/ED19/AR/figures/publish/f1.svg"
            ed_fig.parent.mkdir(parents=True, exist_ok=True)
            ed_fig.write_text('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 50"><rect width="100" height="50"/></svg>\n', encoding="utf-8")
            ed_story.write_text("# ED19\n\n![图1](figures/publish/f1.svg)\n", encoding="utf-8")
            cli_repo = ext / "devops/base/skills/story/scripts/core/story-cli.mjs"
            st1 = json.loads(_run(["node", str(cli_repo), "status", "--feature", "ED19", "--project-root", str(repo), "--json"], repo).stdout)
            self.assertTrue(st1.get("edition_id"), st1)
            ed_fig.write_text('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 120 50"><rect width="120" height="50"/></svg>\n', encoding="utf-8")
            st2 = json.loads(_run(["node", str(cli_repo), "status", "--feature", "ED19", "--project-root", str(repo), "--json"], repo).stdout)
            self.assertNotEqual(st1["edition_id"], st2["edition_id"], "引用图变化必须改变 edition_id")
            mat_p = repo / "doc/features/ED19/AR/story-src/materials.json"
            mat_p.parent.mkdir(parents=True, exist_ok=True)
            mat_p.write_text(json.dumps({"schema": 1, "feature": "ED19", "digest": "a" * 64, "items": []}), encoding="utf-8")
            st3 = json.loads(_run(["node", str(cli_repo), "status", "--feature", "ED19", "--project-root", str(repo), "--json"], repo).stdout)
            self.assertNotEqual(st2["edition_id"], st3["edition_id"], "正式依据变化必须改变 edition_id")
            ed_story.write_text("# ED19 v2\n\n![图1](figures/publish/f1.svg)\n", encoding="utf-8")
            st4 = json.loads(_run(["node", str(cli_repo), "status", "--feature", "ED19", "--project-root", str(repo), "--json"], repo).stdout)
            self.assertNotEqual(st3["edition_id"], st4["edition_id"], "正文变化必须改变 edition_id")

            # (6) D9 核查：发布包与 demo 适配器清退维护残留，同时保留业务合法措辞
            for rel_check, forbidden in (
                (DEV_EXT / "base/skills/story-adaptation/scripts/adapt-scan.mjs", "s40-knowledge-digest"),
                (DEV_EXT / "base/skills/story-adaptation/scripts/entries.mjs", "2.0 插件清单"),
                (DEV_EXT / "base/hooks/shared/knowledge.mjs", "2.0 私有"),
                (REPO_ROOT / "demo/doc/extensions/devops/adapters/scripts/restore.js", "候选 S04/S08"),
                (REPO_ROOT / "demo/doc/extensions/devops/adapters/skills/feedback/record-mock.mjs", "Case runner"),
            ):
                self.assertNotIn(forbidden, rel_check.read_text(encoding="utf-8"), f"{rel_check} 残留 D9 文本 {forbidden}")
            self.assertIn("退回无入口旧版", (DEV_EXT / "base/skills/story/contracts/story-chapters.json").read_text(encoding="utf-8"))


class S01EntryRoutingAndVerifierIsolationTests(unittest.TestCase):
    """S01：首屏入口路由、四态开关对照、readExtensionVerifierKnowledge 隔离与升级保留。"""

    def _run_harness(self, repo: Path, script: str, *args: str) -> dict:
        harness = repo / "framework" / "harness"
        ts_reg = str(harness / "node_modules" / "ts-node" / "register" / "transpile-only.js")
        res = _run(["node", "-r", ts_reg, "-e", script, str(repo), *args], harness)
        self.assertEqual(0, res.returncode, res.stdout + res.stderr)
        return json.loads(res.stdout)

    def _inspect_entry_and_verifier(self, repo: Path) -> dict:
        return self._run_harness(
            repo,
            """
            const projectRoot = process.argv[1];
            const frameworkRoot = projectRoot + '/framework';
            const model = require('./extension-loader').loadInstanceExtensions(projectRoot, undefined, { frameworkRoot });
            const routes = require('./scripts/utils/knowledge-context').renderExtensionKnowledgeRoutes(model, projectRoot);
            const vk = require('./scripts/utils/extension-runtime').readExtensionVerifierKnowledge(projectRoot, frameworkRoot, ['coding', 'review']);
            console.log(JSON.stringify({ routes, vk }));
            """,
        )

    def _toggle_binding(self, repo: Path, action: str, binding: str) -> None:
        harness = repo / "framework" / "harness"
        ts_reg = str(harness / "node_modules" / "ts-node" / "register" / "transpile-only.js")
        res = _run(
            ["node", "-r", ts_reg, str(harness / "scripts" / "extension.ts"),
             action, "--project-root", str(repo), "--ability", "devops", "--binding", binding],
            harness,
        )
        self.assertEqual(0, res.returncode, res.stdout + res.stderr)

    def test_s01_entry_routes_four_toggle_states_verifier_isolation_and_upgrade(self) -> None:
        if shutil.which("node") is None or shutil.which("git") is None:
            self.skipTest("需要 node 与 git")
        with tempfile.TemporaryDirectory(prefix="s01-entry-") as td:
            repo = Path(td) / "proj"
            repo.mkdir()
            (repo / "framework.config.json").write_text(json.dumps({
                "schema_version": "2.0", "project_name": "S01Entry", "profile": "hmos-app", "workflow": "full",
                "materialized_adapters": ["deepseek-harness", "opencode"],
                "paths": {"extension_dir": "doc/extensions", "features_dir": "doc/features"},
            }, indent=2) + "\n", encoding="utf-8")
            _init_git(repo)
            link_framework(repo)

            inst = publish_to_demo.install_extension(DEV_SOURCE, repo)
            self.assertEqual("installed", inst.status, inst.problems)
            dsh_bridge = repo / ".dsh" / "skills" / "story" / "SKILL.md"
            self.assertTrue(dsh_bridge.is_file(), "目标 adapter 桥必须就位")

            # 1) 两项全开：物化索引与独核绑定均指向独立边界页，绝不直指 update.md 或 SKILL.md
            both_on = self._inspect_entry_and_verifier(repo)
            routes_on = both_on["routes"]
            self.assertIn("base/hooks/shared/story-update-entry.md", routes_on)
            self.assertIn("base/hooks/shared/usage-entry.md", routes_on)
            self.assertIn("base/skills/story/reference/knowledge/protocol.md", routes_on)
            self.assertNotIn("base/skills/story/phases/update.md", routes_on)
            self.assertNotIn("base/skills/story/SKILL.md", routes_on)
            self.assertIn("开发或更新一张需求单，先查原请求与运行", routes_on)
            self.assertIn("新开发直接走宿主原生受理", routes_on)
            self.assertIn("材料确认段盘点问答后继续原请求", routes_on)
            self.assertIn("按已装 Story Skill 的使用记录段结算", routes_on)

            # 核已装 SKILL.md 覆盖五类入口分流、首屏直通原生受理与 1.9.9 三段式问答，导入命令仅留 rules/inbox_import.md
            skill_text = (repo / "doc" / "extensions" / "devops" / "base" / "skills" / "story" / "SKILL.md").read_text(encoding="utf-8")
            for required_clause in (
                "已有运行沿原请求接续",
                "保留发起委托时的原生引用",
                "无单日常微改",
                "只有明确单号或明确目录才走单据盘点与补料确认",
                "--prepare-source",
                "--prepare-run --run-mode attended",
                "rules/inbox_import.md",
                "只取材料，交本批即止",
            ):
                self.assertIn(required_clause, skill_text, f"已装 SKILL.md 缺少入口分流要素：{required_clause}")

            vk_on = {b["id"]: b for b in both_on["vk"]["bindings"] if b["ability"] == "devops"}
            self.assertTrue(vk_on["story-update-entry"]["enabled"])
            self.assertTrue(vk_on["usage-entry"]["enabled"])
            self.assertNotEqual(vk_on["story-update-entry"]["path"], vk_on["usage-entry"]["path"])
            self.assertTrue(vk_on["story-update-entry"]["path"].endswith("base/hooks/shared/story-update-entry.md"))
            self.assertTrue(vk_on["usage-entry"]["path"].endswith("base/hooks/shared/usage-entry.md"))
            for b in vk_on.values():
                p = b.get("path") or ""
                self.assertFalse(p.endswith("phases/update.md"), b)
                self.assertFalse(p.endswith("skills/story/SKILL.md"), b)

            # 两份边界页正文核查：仅流程边界，不含命令、不互相夹带动作、不产生业务验收要求
            upd_body = (repo / vk_on["story-update-entry"]["path"]).read_text(encoding="utf-8")
            usg_body = (repo / vk_on["usage-entry"]["path"]).read_text(encoding="utf-8")
            for body, name in ((upd_body, "story-update-entry.md"), (usg_body, "usage-entry.md")):
                self.assertIn("不产生业务需求或工程验收要求", body, name)
                for forbidden in ("story-cli", "--prepare-run", "--finalize", "/story "):
                    self.assertNotIn(forbidden, body, f"{name} 不应含命令 {forbidden}")
            self.assertNotIn("结算", upd_body, "story-update-entry.md 不得夹带使用记录结算")
            self.assertNotIn("补料", usg_body, "usage-entry.md 不得夹带补料动作")

            # 2) 仅关 usage-entry：物化入口与独核集合均少 usage-entry，开发提示保持不受影响
            self._toggle_binding(repo, "disable", "usage-entry")
            only_upd = self._inspect_entry_and_verifier(repo)
            self.assertIn("story-update-entry.md", only_upd["routes"])
            self.assertNotIn("usage-entry.md", only_upd["routes"])
            self.assertNotIn("使用记录段结算", only_upd["routes"])
            vk_only_upd = {b["id"]: b for b in only_upd["vk"]["bindings"] if b["ability"] == "devops"}
            self.assertTrue(vk_only_upd["story-update-entry"]["enabled"])
            self.assertFalse(vk_only_upd["usage-entry"]["selected"])
            self.assertFalse(vk_only_upd["usage-entry"]["enabled"])

            # 3) 仅开 usage-entry（关闭 story-update-entry）：只读结算页不得触发补料，且独核集合少 story-update-entry
            self._toggle_binding(repo, "enable", "usage-entry")
            self._toggle_binding(repo, "disable", "story-update-entry")
            only_usg = self._inspect_entry_and_verifier(repo)
            self.assertNotIn("story-update-entry.md", only_usg["routes"])
            self.assertNotIn("材料确认段盘点问答", only_usg["routes"])
            self.assertNotIn("先查原请求与运行", only_usg["routes"])
            self.assertIn("usage-entry.md", only_usg["routes"])
            vk_only_usg = {b["id"]: b for b in only_usg["vk"]["bindings"] if b["ability"] == "devops"}
            self.assertFalse(vk_only_usg["story-update-entry"]["selected"])
            self.assertTrue(vk_only_usg["usage-entry"]["enabled"])

            # 4) 两项全关：物化入口与独核均不含这两项，独立 Skill 桥仍可用
            self._toggle_binding(repo, "disable", "usage-entry")
            both_off = self._inspect_entry_and_verifier(repo)
            self.assertNotIn("story-update-entry.md", both_off["routes"])
            self.assertNotIn("usage-entry.md", both_off["routes"])
            self.assertTrue(dsh_bridge.is_file(), "关闭入口知识绑定后独立 /story 桥仍须可用")

            # 5) 升级保留选择对照：模拟旧版（story-update-entry=true，usage-entry=false，旧 ref）升至新版
            up_repo = Path(td) / "proj-upgrade"
            up_repo.mkdir()
            (up_repo / "framework.config.json").write_text(json.dumps({
                "schema_version": "2.0", "project_name": "S01Upgrade", "profile": "hmos-app", "workflow": "full",
                "materialized_adapters": ["deepseek-harness"],
                "paths": {"extension_dir": "doc/extensions", "features_dir": "doc/features"},
            }, indent=2) + "\n", encoding="utf-8")
            _init_git(up_repo)
            link_framework(up_repo)
            old_src = Path(td) / "old-pkg"
            shutil.copytree(DEV_SOURCE / "devops", old_src / "devops")
            old_mf_p = old_src / "devops" / "manifest.yaml"
            old_mf = yaml.safe_load(old_mf_p.read_text(encoding="utf-8"))
            old_mf["version"] = "2.0.10-rc.4"
            old_mf["bindings"]["story-update-entry"]["ref"] = "base/skills/story/phases/update.md"
            old_mf["bindings"]["usage-entry"]["ref"] = "base/skills/story/SKILL.md"
            old_mf_p.write_text(yaml.safe_dump(old_mf, allow_unicode=True, sort_keys=False), encoding="utf-8")
            self.assertEqual("installed", publish_to_demo.install_extension(old_src, up_repo).status)
            self._toggle_binding(up_repo, "disable", "usage-entry")
            # 升至当前开发源（版本不同，升级保留 usage-entry=false，且 story-update-entry 切换到独立边界页）
            up_res = publish_to_demo.install_extension(DEV_SOURCE, up_repo)
            self.assertEqual("installed", up_res.status, up_res.problems)
            up_state = self._inspect_entry_and_verifier(up_repo)
            self.assertIn("base/hooks/shared/story-update-entry.md", up_state["routes"])
            self.assertNotIn("base/skills/story/phases/update.md", up_state["routes"])
            self.assertNotIn("usage-entry.md", up_state["routes"], "升级后原停用的 usage-entry 必须保持关闭")

            # 6) 实装 Skill 与共用材料确认对齐核查
            skill_text = (up_repo / "doc/extensions/devops/base/skills/story/SKILL.md").read_text(encoding="utf-8")
            update_text = (up_repo / "doc/extensions/devops/base/skills/story/phases/update.md").read_text(encoding="utf-8")
            bp_author_text = (up_repo / "doc/extensions/devops/base/hooks/blueprint/author.md").read_text(encoding="utf-8")
            self.assertIn("framework/docs/operations/project-entry.md", skill_text)
            self.assertIn("framework/skills/project/goal-mode/SKILL.md", skill_text)
            self.assertIn("--prepare-run --run-mode attended", skill_text)
            self.assertIn("材料已放进 `<本单实际 inbox 相对路径>/`，请导入", skill_text)
            self.assertIn("现有材料就是全部，开始需求分析", skill_text)
            self.assertIn("材料已放进 `<实际单目录>/inbox/`，请导入", update_text)
            self.assertIn("现有材料就是全部，开始对比与修订", update_text)
            self.assertIn("rules/inbox_import.md", bp_author_text)

    def test_s24_public_readonly_inspect_issue7_five_scenarios_and_zero_cleanup(self) -> None:
        """S24 / Issue #7 五场景复验：残留目录零清理、正常安装、主动停用、单条绑定停用、桥损坏、全量与指定插件绑定一致及失败不降级。"""
        with tempfile.TemporaryDirectory(prefix="s24-issue7-") as td:
            repo = Path(td) / "proj"
            repo.mkdir()
            (repo / "framework.config.json").write_text(json.dumps({
                "schema_version": "2.0", "project_name": "S24Issue7", "profile": "hmos-app", "workflow": "full",
                "materialized_adapters": ["deepseek-harness"],
                "paths": {"extension_dir": "doc/extensions", "features_dir": "doc/features"},
            }, indent=2) + "\n", encoding="utf-8")
            _init_git(repo)
            link_framework(repo)
            res_inst = publish_to_demo.install_extension(DEV_SOURCE, repo)
            self.assertEqual("installed", res_inst.status, res_inst.problems)
            (repo / "doc/extensions/devops/knowledge").mkdir(parents=True, exist_ok=True)
            (repo / "doc/extensions/devops/knowledge/manifest.yaml").write_text("entries: []\n", encoding="utf-8")

            fa_url = (repo / "doc/extensions/devops/base/hooks/shared/framework-access.mjs").resolve().as_uri()
            entries_mjs = repo / "doc/extensions/devops/base/skills/story-adaptation/scripts/entries.mjs"
            scan_mjs = repo / "doc/extensions/devops/base/skills/story-adaptation/scripts/adapt-scan.mjs"
            ext_ts = repo / "framework/harness/scripts/extension.ts"

            def call_inspect_host(target_dir: Path, ability: str = "devops") -> subprocess.CompletedProcess:
                code = (
                    "const [url, root, ab] = process.argv.slice(1);\n"
                    "const { inspectHostExtension } = await import(url);\n"
                    "const out = inspectHostExtension(root, ab);\n"
                    "process.stdout.write(JSON.stringify(out));\n"
                )
                return _run(["node", "--input-type=module", "-e", code, fa_url, str(target_dir), ability], target_dir)

            def call_public_cli(*extra: str) -> dict:
                p = _run([
                    "npm.cmd" if sys.platform == "win32" else "npm",
                    "--prefix", str(repo / "framework/harness"),
                    "run", "--silent", "extension", "--", *extra,
                    "--project-root", str(repo), "--readonly", "--json",
                ], repo)
                self.assertEqual(0, p.returncode, p.stdout + p.stderr)
                return json.loads(p.stdout)

            # 场景 1：布置残留未跟踪目录与样本字节 -> 公开 inspect --readonly --json、inspectHostExtension、entries.mjs、adapt-scan.mjs 全部零清理零写入
            res_dir = repo / "doc/extensions/.deleted-residual"
            res_dir.mkdir(parents=True, exist_ok=True)
            res_file = res_dir / "sample.bin"
            sample_bytes = b"ISSUE7-RESIDUAL-SAMPLE-BYTES-0123456789\n"
            res_file.write_bytes(sample_bytes)
            ghost_dir = repo / "doc/extensions/ghost-untracked"
            ghost_dir.mkdir(parents=True, exist_ok=True)
            ghost_file = ghost_dir / "keep.txt"
            ghost_bytes = b"KEEP-ME-UNTOUCHED\n"
            ghost_file.write_bytes(ghost_bytes)

            ext_dir_before = {p.relative_to(repo / "doc/extensions").as_posix(): p.read_bytes()
                              for p in (repo / "doc/extensions").rglob("*") if p.is_file()}
            raw_devops = call_public_cli("inspect", "devops")
            self.assertEqual("inspect", raw_devops["action"])
            self.assertEqual([], raw_devops["cleaned"], "只读检视必须零清理")
            self.assertTrue(res_file.is_file() and res_file.read_bytes() == sample_bytes)
            self.assertTrue(ghost_file.is_file() and ghost_file.read_bytes() == ghost_bytes)

            # 全量与指定插件查询绑定一致
            raw_all = call_public_cli("inspect")
            self.assertEqual([], raw_all["cleaned"])
            all_dev_rows = [r for r in raw_all["inspection"]["rows"] if r.get("ability") == "devops"]
            spec_dev_rows = [r for r in raw_devops["inspection"]["rows"] if r.get("ability") == "devops"]
            self.assertEqual(all_dev_rows, spec_dev_rows, "全量与指定 devops 查询的绑定行必须一致")

            # 场景 2：正常安装下 inspectHostExtension + entries.mjs + adapt-scan.mjs 准确读取选中项且零写盘
            p_fa = call_inspect_host(repo, "devops")
            self.assertEqual(0, p_fa.returncode, p_fa.stdout + p_fa.stderr)
            fa_out = json.loads(p_fa.stdout)
            inst_row = next(i for i in fa_out["inspect"]["installations"] if i["ability"] == "devops")
            self.assertEqual("enabled", inst_row["state"])
            p_ent = _run(["node", str(entries_mjs), "--project-root", str(repo), "--action", "check"], repo)
            self.assertEqual(0, p_ent.returncode, p_ent.stdout + p_ent.stderr)
            self.assertEqual("not_adapted", json.loads(p_ent.stdout)["status"])
            p_st = _run(["node", str(scan_mjs), "--status", "--target", str(repo)], repo)
            self.assertEqual(0, p_st.returncode, p_st.stdout + p_st.stderr)
            self.assertTrue(json.loads(p_st.stdout)["target"]["installed"])
            ext_dir_after = {p.relative_to(repo / "doc/extensions").as_posix(): p.read_bytes()
                             for p in (repo / "doc/extensions").rglob("*") if p.is_file()}
            self.assertEqual(ext_dir_before, ext_dir_after, "公开只读检视与下游消费必须严格零写盘")

            # 场景 3：单条绑定停用（usage-entry）
            self._toggle_binding(repo, "disable", "usage-entry")
            p_ent_one_off = _run(["node", str(entries_mjs), "--project-root", str(repo), "--action", "check"], repo)
            self.assertEqual(0, p_ent_one_off.returncode, p_ent_one_off.stdout + p_ent_one_off.stderr)
            d_one_off = json.loads(p_ent_one_off.stdout)
            usage_b = next(b for b in d_one_off["selected_bindings"] if b["id"] == "usage-entry")
            self.assertFalse(usage_b["selected"])
            self.assertFalse(usage_b["scheduled"])
            self.assertTrue(res_file.is_file() and res_file.read_bytes() == sample_bytes)

            # 场景 4：主动停用整插件（disable devops）
            p_dis = _run([
                "node", "-r", str(repo / "framework/harness/node_modules/ts-node/register/transpile-only"),
                str(ext_ts), "disable", "--project-root", str(repo), "--ability", "devops",
            ], repo / "framework/harness")
            self.assertEqual(0, p_dis.returncode, p_dis.stdout + p_dis.stderr)
            p_ent_dis = _run(["node", str(entries_mjs), "--project-root", str(repo), "--action", "check"], repo)
            self.assertEqual(1, p_ent_dis.returncode)
            self.assertEqual("disabled", json.loads(p_ent_dis.stdout)["status"])
            # 重新启用后再测场景 5：桥损坏
            p_en = _run([
                "node", "-r", str(repo / "framework/harness/node_modules/ts-node/register/transpile-only"),
                str(ext_ts), "enable", "--project-root", str(repo), "--ability", "devops",
            ], repo / "framework/harness")
            self.assertEqual(0, p_en.returncode, p_en.stdout + p_en.stderr)
            bridge_file = repo / ".dsh/skills/story/SKILL.md"
            self.assertTrue(bridge_file.is_file())
            bridge_file.unlink()
            p_ent_brk = _run(["node", str(entries_mjs), "--project-root", str(repo), "--action", "check"], repo)
            self.assertEqual(1, p_ent_brk.returncode)
            self.assertEqual("missing_bridge", json.loads(p_ent_brk.stdout)["status"])
            self.assertTrue(res_file.is_file() and res_file.read_bytes() == sample_bytes, "桥损坏只读检视不得清理残留目录")

            # 场景 6：缺框架时清晰报错、绝不降级触发清理
            no_fw = Path(td) / "no-fw"
            no_fw.mkdir()
            (no_fw / "doc/extensions/.deleted-residual").mkdir(parents=True)
            (no_fw / "doc/extensions/.deleted-residual/keep.bin").write_bytes(sample_bytes)
            p_nofw = call_inspect_host(no_fw, "devops")
            self.assertNotEqual(0, p_nofw.returncode)
            self.assertIn("framework/harness/package.json", p_nofw.stderr)
            self.assertEqual(sample_bytes, (no_fw / "doc/extensions/.deleted-residual/keep.bin").read_bytes())


if __name__ == "__main__":
    unittest.main()
