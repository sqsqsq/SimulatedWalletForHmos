"""S02 插件提供方交付物与 S02/S03 临时目录/正式独审报告/业务知识清单独立治理测试。"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "test" / "scripts"))
import publish_to_demo  # noqa: E402

DEV_EXT = REPO_ROOT / "extensions"
DEV_DEVOPS = DEV_EXT / "devops"
FW_SRC = REPO_ROOT / "demo" / "framework"
SCAN_JS = DEV_DEVOPS / "base" / "skills" / "story-adaptation" / "scripts" / "adapt-scan.mjs"
KNOWLEDGE_JS = DEV_DEVOPS / "base" / "hooks" / "shared" / "knowledge.mjs"
DEMO_EXT = REPO_ROOT / "demo" / "doc" / "extensions"
EXPECTED_DEMO_REVIEW_SHA = "8f226859f10bc621f37b69e583bbe8090b065a1646b5fb81d52e3384c2104bec"


def _run(cmd: list[str], cwd: Path) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, cwd=str(cwd), capture_output=True, text=True, encoding="utf-8", errors="replace", check=False)


def _link_fw(target: Path) -> None:
    dst = target / "framework"
    if dst.exists():
        return
    if os.name == "nt":
        subprocess.run(["cmd", "/c", "mklink", "/J", str(dst), str(FW_SRC)], check=True, capture_output=True)
    else:
        dst.symlink_to(FW_SRC, target_is_directory=True)


def _init_git_target(root: Path) -> None:
    root.mkdir(parents=True, exist_ok=True)
    _link_fw(root)
    (root / "framework.config.json").write_text(json.dumps({
        "schema_version": "2.0", "project_name": "IsoTarget", "profile": "hmos-app", "workflow": "full",
        "materialized_adapters": ["dsh", "opencode"],
        "paths": {"extension_dir": "doc/extensions", "features_dir": "doc/features"},
    }, indent=2) + "\n", encoding="utf-8")
    _run(["git", "init", "-b", "main"], root)
    _run(["git", "config", "core.autocrlf", "false"], root)
    _run(["git", "config", "user.email", "t@example.local"], root)
    _run(["git", "config", "user.name", "Test"], root)
    _run(["git", "add", "framework.config.json"], root)
    _run(["git", "commit", "-m", "init"], root)


class S02ProviderAndPackagingTests(unittest.TestCase):
    def test_provider_manifest_is_sole_source_and_external_pack_is_clean(self) -> None:
        manifest_path = DEV_DEVOPS / "manifest.yaml"
        self.assertTrue(manifest_path.is_file(), "缺少 2.0 插件声明 extensions/devops/manifest.yaml")
        self.assertFalse((DEV_DEVOPS / "base" / "package-manifest.yaml").exists(),
                         "不应在 devops/base/ 保留双真源 package-manifest.yaml")
        doc = yaml.safe_load(manifest_path.read_text(encoding="utf-8"))
        self.assertEqual(("2.0", "plugin", "devops", "2.0.8"),
                         (doc["schema_version"], doc["kind"], doc["name"], doc["version"]))
        self.assertEqual(["story", "story-adaptation", "story-knowledge", "story-stats"], doc["provides"]["skills"])
        self.assertEqual(25, len(doc["bindings"]))

        sys.path.insert(0, str(DEV_DEVOPS / "base" / "skills" / "story" / "scripts" / "core"))
        import usage as usage_mod  # noqa: E402
        self.assertEqual("2.0.8", usage_mod.ext_version())

        with tempfile.TemporaryDirectory(prefix="s02-pack-") as td:
            dest = Path(td) / "pkg"
            files = publish_to_demo.pack_external_base(DEV_EXT, dest)
            self.assertIn("manifest.yaml", files)
            self.assertEqual(["base", "manifest.yaml"], sorted(p.name for p in dest.iterdir()))
            self.assertFalse(any(f.startswith(("knowledge/", "base/knowledge/", "devops/knowledge/", "adapters/", "base/adapters/"))
                                 or f in ("knowledge-review.md", "base/knowledge-review.md") or "/.adapt/" in f"/{f}" for f in files))
            mapped, ver, skills, _ = publish_to_demo.compose_extension_files(DEV_EXT)
            self.assertEqual("2.0.8", ver)
            self.assertEqual(["story", "story-adaptation", "story-knowledge", "story-stats"], skills)
            self.assertIn("devops/manifest.yaml", mapped)
            self.assertNotIn("manifest.yaml", mapped)


class S03ReportMigrationAndKnowledgeManifestTests(unittest.TestCase):
    def test_report_migration_gitignore_conflict_corrupt_and_clean_clone(self) -> None:
        with tempfile.TemporaryDirectory(prefix="s03-mig-") as td:
            tmp = Path(td)
            repo = tmp / "repo"
            _init_git_target(repo)
            shutil.copytree(DEMO_EXT / "knowledge", repo / "doc" / "extensions" / "knowledge")
            (repo / "doc" / "extensions" / ".adapt").mkdir(parents=True, exist_ok=True)
            shutil.copy2(DEMO_EXT / ".adapt" / "knowledge-review.md", repo / "doc" / "extensions" / ".adapt" / "knowledge-review.md")
            shutil.copy2(DEMO_EXT / "manifest.yaml", repo / "doc" / "extensions" / "manifest.yaml")
            publish_to_demo.pack_external_base(DEV_EXT, repo / "doc" / "extensions" / "devops")
            _run(["git", "add", "doc/extensions"], repo)
            _run(["git", "commit", "-m", "old tracked review"], repo)

            repo_scan = repo / "doc" / "extensions" / "devops" / "base" / "skills" / "story-adaptation" / "scripts" / "adapt-scan.mjs"
            # 1) 正常迁移：核旧报告摘要、逐字节迁移到 devops/knowledge-review.md、写双目录忽略规则
            res = _run(["node", str(repo_scan), "--migrate-report", "--target", str(repo)], repo)
            self.assertEqual(0, res.returncode, res.stdout + res.stderr)
            payload = json.loads(res.stdout)
            self.assertEqual("migrated_verbatim", payload["action"])
            self.assertEqual(EXPECTED_DEMO_REVIEW_SHA, payload["legacy_sha256"])
            self.assertEqual(EXPECTED_DEMO_REVIEW_SHA, payload["formal_sha256"])
            self.assertTrue(payload["legacy_removable"])

            # 2) 验证 git check-ignore：新旧 .adapt/ 均忽略，正式报告可正常暂存
            self.assertEqual(0, _run(["git", "check-ignore", "-v", "--no-index", "doc/extensions/devops/.adapt/a.tmp"], repo).returncode)
            self.assertEqual(0, _run(["git", "check-ignore", "-v", "--no-index", "doc/extensions/.adapt/a.tmp"], repo).returncode)
            self.assertNotEqual(0, _run(["git", "check-ignore", "-v", "--no-index", "doc/extensions/devops/knowledge-review.md"], repo).returncode)

            # 3) 撤旧跟踪、提交新正本 → 核 git ls-files、git archive 与洁净克隆读回
            _run(["git", "add", ".gitignore", "doc/extensions/devops/knowledge-review.md"], repo)
            _run(["git", "rm", "--cached", "doc/extensions/.adapt/knowledge-review.md"], repo)
            _run(["git", "commit", "-m", "switch formal review"], repo)
            tracked = _run(["git", "ls-files", "doc/extensions"], repo).stdout.splitlines()
            self.assertIn("doc/extensions/devops/knowledge-review.md", tracked)
            self.assertNotIn("doc/extensions/.adapt/knowledge-review.md", tracked)

            arc = tmp / "head.tar"
            _run(["git", "archive", "--format=tar", "-o", str(arc), "HEAD"], repo)
            with tarfile.open(arc, "r") as tf:
                names = tf.getnames()
                self.assertIn("doc/extensions/devops/knowledge-review.md", names)
                self.assertFalse(any("/.adapt/" in f"/{n}" for n in names))
                self.assertEqual(EXPECTED_DEMO_REVIEW_SHA,
                                 hashlib.sha256(tf.extractfile("doc/extensions/devops/knowledge-review.md").read()).hexdigest())

            clone = tmp / "clone"
            _run(["git", "clone", "-c", "core.autocrlf=false", str(repo), str(clone)], tmp)
            _link_fw(clone)
            clone_scan = clone / "doc" / "extensions" / "devops" / "base" / "skills" / "story-adaptation" / "scripts" / "adapt-scan.mjs"
            self.assertFalse((clone / "doc" / "extensions" / ".adapt").exists())
            self.assertFalse((clone / "doc" / "extensions" / "devops" / ".adapt").exists())
            st = _run(["node", str(clone_scan), "--status", "--target", str(clone)], clone)
            self.assertEqual(0, st.returncode, st.stdout + st.stderr)
            self.assertEqual("valid", json.loads(st.stdout)["knowledge"]["review"]["status"])
            rep = json.loads(_run(["node", str(clone_scan), "--migrate-report", "--target", str(clone)], clone).stdout)
            self.assertEqual("already_formal_clean", rep["action"])

            # 4) 知识变更后克隆仓的正式报告自动暴露 stale
            k0 = next((clone / "doc" / "extensions" / "knowledge").rglob("*.md"))
            k0.write_text(k0.read_text(encoding="utf-8") + "\n补充变更。\n", encoding="utf-8")
            st_stale = json.loads(_run(["node", str(clone_scan), "--status", "--target", str(clone)], clone).stdout)
            self.assertEqual("stale", st_stale["knowledge"]["review"]["status"])

            # 5) 冲突与坏旧报告保护：目标已有异文不覆盖；坏旧报告保留原件不迁移
            (clone / "doc" / "extensions" / ".adapt").mkdir(parents=True, exist_ok=True)
            (clone / "doc" / "extensions" / ".adapt" / "knowledge-review.md").write_text("# other legacy\n", encoding="utf-8")
            conf = _run(["node", str(clone_scan), "--migrate-report", "--target", str(clone)], clone)
            self.assertEqual(1, conf.returncode)
            self.assertEqual("conflict_preserved_target", json.loads(conf.stdout)["action"])
            self.assertEqual(EXPECTED_DEMO_REVIEW_SHA,
                             hashlib.sha256((clone / "doc" / "extensions" / "devops" / "knowledge-review.md").read_bytes()).hexdigest())

            (clone / "doc" / "extensions" / "devops" / "knowledge-review.md").unlink()
            bad = _run(["node", str(clone_scan), "--migrate-report", "--target", str(clone)], clone)
            self.assertEqual(1, bad.returncode)
            self.assertEqual("preserved_unverified_legacy", json.loads(bad.stdout)["action"])
            self.assertFalse((clone / "doc" / "extensions" / "devops" / "knowledge-review.md").exists())

    def test_private_business_knowledge_manifest_order_toggle_and_validation(self) -> None:
        with tempfile.TemporaryDirectory(prefix="s03-kmanifest-") as td:
            root = Path(td)
            _init_git_target(root)
            kdir = root / "doc" / "extensions" / "devops" / "knowledge"
            kdir.mkdir(parents=True, exist_ok=True)
            (kdir / "b.md").write_text("---\nkind: facts\nform: facets\nname: B\napplies_when: 事实B\n---\n\n## 概览\n\n内容B。\n", encoding="utf-8")
            (kdir / "a.md").write_text("---\nkind: facts\nform: facets\nname: A\napplies_when: 事实A\n---\n\n## 概览\n\n内容A。\n", encoding="utf-8")
            (kdir / "off.md").write_text("NOT EVEN VALID FRONTMATTER", encoding="utf-8")
            (kdir / "manifest.yaml").write_text(yaml.safe_dump({
                "entries": [
                    {"path": "b.md", "enabled": True},
                    {"path": "off.md", "enabled": False},
                    {"path": "a.md", "enabled": True},
                ],
            }, allow_unicode=True, sort_keys=False), encoding="utf-8")

            publish_to_demo.pack_external_base(DEV_EXT, root / "doc" / "extensions" / "devops")
            mod_uri = (root / "doc" / "extensions" / "devops" / "base" / "hooks" / "shared" / "knowledge.mjs").resolve().as_uri()
            def eval_k(expr: str) -> subprocess.CompletedProcess:
                return _run(["node", "--input-type=module", "-e",
                             f"import * as K from {json.dumps(mod_uri)}; console.log(JSON.stringify({expr}));"], root)

            ok = eval_k(f"K.knowledgeRegistrations({json.dumps(str(root))}).map(x => x.file)")
            self.assertEqual(0, ok.returncode, ok.stderr)
            self.assertEqual(["devops/knowledge/b.md", "devops/knowledge/a.md"], json.loads(ok.stdout))
            # 停用项正文不合规也不会阻断加载
            act = eval_k(f"K.activeKnowledge({json.dumps(str(root))}).facts.map(x => x.file)")
            self.assertEqual(0, act.returncode, act.stderr)
            self.assertEqual(["devops/knowledge/b.md", "devops/knowledge/a.md"], json.loads(act.stdout))

            # 反例：重复路径、越界路径、坏 YAML 均抛错
            for bad_yaml in (
                "entries:\n  - {path: a.md, enabled: true}\n  - {path: ./a.md, enabled: true}\n",
                "entries:\n  - {path: ../escape.md, enabled: true}\n",
                "entries: not-a-list\n",
            ):
                (kdir / "manifest.yaml").write_text(bad_yaml, encoding="utf-8")
                bad = eval_k(f"K.knowledgeRegistrations({json.dumps(str(root))})")
                self.assertNotEqual(0, bad.returncode, bad_yaml)

    def test_s03_r1_r2_adapt_20_private_manifest_invalid_identical_and_append_only_gitignore(self) -> None:
        with tempfile.TemporaryDirectory(prefix="s03-r1r2-") as td:
            repo = Path(td) / "repo"
            _init_git_target(repo)
            ext = repo / "doc" / "extensions"
            ext.mkdir(parents=True, exist_ok=True)
            # 1) 2.0 host 清单 + 已装 devops 插件 + 仅旧 knowledge/（无 devops/knowledge/manifest.yaml）
            (ext / "manifest.yaml").write_text(
                "schema_version: \"2.0\"\nkind: host\nplugins:\n  devops:\n    enabled: true\n    path: devops\n",
                encoding="utf-8",
            )
            shutil.copytree(DEMO_EXT / "knowledge", ext / "knowledge")
            (ext / ".adapt").mkdir(parents=True, exist_ok=True)
            shutil.copy2(DEMO_EXT / ".adapt" / "knowledge-review.md", ext / ".adapt" / "knowledge-review.md")
            publish_to_demo.pack_external_base(DEV_EXT, ext / "devops")
            # 人手 .gitignore 无末尾换行，验证 append-only 不拼接行、不覆盖手工编辑
            (repo / ".gitignore").write_text("# human-manual-rule\ncustom-local-dir/", encoding="utf-8")
            _run(["git", "add", ".gitignore", "doc/extensions"], repo)
            _run(["git", "commit", "-m", "host-20-with-legacy-knowledge"], repo)

            scan = ext / "devops" / "base" / "skills" / "story-adaptation" / "scripts" / "adapt-scan.mjs"
            # 2) 正常 /story adapt（--apply）建立 devops/knowledge/manifest.yaml、保全旧知识、迁出报告、append-only 更新 .gitignore
            r1 = _run(["node", str(scan), "--apply", "--target", str(repo)], repo)
            self.assertEqual(0, r1.returncode, r1.stdout + r1.stderr)
            biz_manifest = ext / "devops" / "knowledge" / "manifest.yaml"
            self.assertTrue(biz_manifest.is_file(), "正常 adapt 未生成私有业务知识清单")
            entries = yaml.safe_load(biz_manifest.read_text(encoding="utf-8"))["entries"]
            self.assertGreaterEqual(len(entries), 13)
            self.assertTrue((ext / "knowledge").is_dir() and any((ext / "knowledge").rglob("*.md")), "旧 knowledge/ 须保留原件")
            self.assertTrue((ext / "devops" / "knowledge-review.md").is_file(), "合法旧报告应逐字节迁入正式位置")
            gi_text = (repo / ".gitignore").read_text(encoding="utf-8")
            self.assertIn("custom-local-dir/\n", gi_text, "append-only 须保留无末尾换行的既有手工规则且单独成行")
            self.assertIn("/doc/extensions/devops/.adapt/\n", gi_text)
            # 无遗留临时文件
            self.assertFalse(any((ext / "devops").glob("*.tmp")))

            # 3) 无变化幂等重入：第二次 --apply 零写入（关键文件 mtime_ns 与字节不变）
            watched = [biz_manifest, ext / "devops" / "knowledge-review.md", repo / ".gitignore", ext / "adaptation.yaml"]
            before_stat = [(p.stat().st_mtime_ns, p.read_bytes()) for p in watched]
            r2 = _run(["node", str(scan), "--apply", "--target", str(repo)], repo)
            self.assertEqual(0, r2.returncode, r2.stdout + r2.stderr)
            self.assertIn("零写入", r2.stdout)
            after_stat = [(p.stat().st_mtime_ns, p.read_bytes()) for p in watched]
            self.assertEqual(before_stat, after_stat, "无变化重入不得重复改写已有文件")

            # 4) R1 反例：同字节无效新旧报告，绝不返回 rc=0 或 legacy_removable=True
            invalid_bytes = b"# broken review without yaml block\n"
            (ext / "devops" / "knowledge-review.md").write_bytes(invalid_bytes)
            (ext / ".adapt" / "knowledge-review.md").write_bytes(invalid_bytes)
            r_inv = _run(["node", str(scan), "--migrate-report", "--target", str(repo)], repo)
            self.assertEqual(1, r_inv.returncode, r_inv.stdout)
            inv_out = json.loads(r_inv.stdout)
            self.assertEqual("invalid_formal_and_legacy_identical", inv_out["action"])
            self.assertFalse(inv_out["legacy_removable"])
            self.assertTrue(inv_out["problems"])
            self.assertEqual(invalid_bytes, (ext / "devops" / "knowledge-review.md").read_bytes())
            self.assertEqual(invalid_bytes, (ext / ".adapt" / "knowledge-review.md").read_bytes())

            # 5) 断写残余临时件恢复、目标非普通文件占位保护、并发手工改 .gitignore 保全
            (ext / "devops" / "knowledge-review.md").unlink()
            shutil.copy2(DEMO_EXT / ".adapt" / "knowledge-review.md", ext / ".adapt" / "knowledge-review.md")
            # 模拟上次写临时文件时崩溃遗留的半写临时件：不得被当成正式报告，也不得阻断安全重试
            orphan_tmp = ext / "devops" / ".knowledge-review.99999.tmp"
            orphan_tmp.write_bytes(b"half-written-crash")
            # 重置 .gitignore 到手工内容，并用并发线程在迁移窗口内追加手工规则，核 O_APPEND 不丢人工改动
            (repo / ".gitignore").write_text("human-before/\n", encoding="utf-8")
            import threading
            def _concurrent_human_edit() -> None:
                with (repo / ".gitignore").open("a", encoding="utf-8") as fh:
                    fh.write("human-concurrent-edit/\n")
            t = threading.Thread(target=_concurrent_human_edit)
            t.start()
            r_mig = _run(["node", str(scan), "--migrate-report", "--target", str(repo)], repo)
            t.join()
            self.assertEqual(0, r_mig.returncode, r_mig.stdout + r_mig.stderr)
            self.assertEqual("migrated_verbatim", json.loads(r_mig.stdout)["action"])
            self.assertEqual(EXPECTED_DEMO_REVIEW_SHA,
                             hashlib.sha256((ext / "devops" / "knowledge-review.md").read_bytes()).hexdigest())
            gi_after = (repo / ".gitignore").read_text(encoding="utf-8")
            self.assertIn("human-before/", gi_after)
            self.assertIn("human-concurrent-edit/", gi_after)
            self.assertIn("/doc/extensions/devops/.adapt/", gi_after)

            # 同字节但过期（stale）新旧报告：同样不得返回 rc=0 或 legacy_removable=True
            r_stale = _run(["node", str(scan), "--migrate-report", "--target", str(repo)], repo)
            self.assertEqual(1, r_stale.returncode, r_stale.stdout)
            stale_out = json.loads(r_stale.stdout)
            self.assertEqual("invalid_formal_and_legacy_identical", stale_out["action"])
            self.assertFalse(stale_out["legacy_removable"])

            # 6) 写端提示词已指向 devops/knowledge-review.md
            skill_txt = (DEV_DEVOPS / "base" / "skills" / "story-adaptation" / "SKILL.md").read_text(encoding="utf-8")
            ref_txt = (DEV_DEVOPS / "base" / "skills" / "story-adaptation" / "reference" / "knowledge-review.md").read_text(encoding="utf-8")
            self.assertIn("<ext>/devops/knowledge-review.md", skill_txt)
            self.assertIn("<ext>/devops/knowledge-review.md", ref_txt)
            self.assertNotIn("结论原样写进 `<ext>/.adapt/knowledge-review.md`", skill_txt)
            self.assertNotIn("原样写进目标扩展目录 `<ext>/.adapt/knowledge-review.md`", ref_txt)


if __name__ == "__main__":
    unittest.main()
