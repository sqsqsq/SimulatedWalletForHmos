"""S02 插件提供方交付物与 S02/S03 临时目录/正式独审报告/业务知识清单独立治理测试。"""
from __future__ import annotations

import atexit
import hashlib
import io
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
LEGACY_DEMO_COMMIT = "860cf4e2"
EXPECTED_DEMO_REVIEW_SHA = "8f226859f10bc621f37b69e583bbe8090b065a1646b5fb81d52e3384c2104bec"
_LEGACY_DEMO_TMP = tempfile.TemporaryDirectory(prefix="s03-legacy-demo-ext-")
atexit.register(_LEGACY_DEMO_TMP.cleanup)


def _extract_legacy_demo_ext() -> Path:
    """从保留的历史 1.x 基线提交 860cf4e2 提取 demo/doc/extensions，仓内 demo 切 2.0 后旧布局回归仍恒测真实旧对象。"""
    dest = Path(_LEGACY_DEMO_TMP.name) / "demo" / "doc" / "extensions"
    if dest.is_dir():
        return dest
    raw = subprocess.check_output(
        ["git", "archive", "--format=tar", LEGACY_DEMO_COMMIT, "demo/doc/extensions"],
        cwd=str(REPO_ROOT),
    )
    with tarfile.open(fileobj=io.BytesIO(raw), mode="r:") as tf:
        tf.extractall(_LEGACY_DEMO_TMP.name)
    return dest


DEMO_EXT = _extract_legacy_demo_ext()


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
        self.assertEqual(
            {skill: f"base/skills/{skill}/SKILL.md"
             for skill in ("story", "story-adaptation", "story-knowledge", "story-stats")},
            doc["provides"]["skills"],
        )
        self.assertEqual(25, len(doc["bindings"]))

        sys.path.insert(0, str(DEV_DEVOPS / "base" / "skills" / "story" / "scripts" / "core"))
        import usage as usage_mod  # noqa: E402
        self.assertEqual("2.0.8", usage_mod.ext_version())

        with tempfile.TemporaryDirectory(prefix="s02-pack-") as td:
            dest = Path(td) / "pkg"
            files = publish_to_demo.pack_external_base(DEV_EXT, dest)
            self.assertIn("manifest.yaml", files)
            for skill_path in doc["provides"]["skills"].values():
                self.assertIn(skill_path, files)
                self.assertEqual((DEV_DEVOPS / skill_path).read_bytes(), (dest / skill_path).read_bytes())
            self.assertEqual(["base", "manifest.yaml"], sorted(p.name for p in dest.iterdir()))
            self.assertFalse(any(f.startswith(("knowledge/", "base/knowledge/", "devops/knowledge/", "adapters/", "base/adapters/"))
                                 or f in ("knowledge-review.md", "base/knowledge-review.md") or "/.adapt/" in f"/{f}" for f in files))
            mapped, ver, skills, _ = publish_to_demo.compose_extension_files(DEV_EXT)
            self.assertEqual("2.0.8", ver)
            self.assertEqual(["story", "story-adaptation", "story-knowledge", "story-stats"], skills)
            self.assertIn("devops/manifest.yaml", mapped)
            self.assertNotIn("manifest.yaml", mapped)

    def test_native_install_bridges_survive_removal_of_staged_source(self) -> None:
        with tempfile.TemporaryDirectory(prefix="s02-install-") as td:
            target = Path(td) / "host"
            _init_git_target(target)
            config = target / "framework.config.json"
            settings = json.loads(config.read_text(encoding="utf-8"))
            settings["materialized_adapters"] = ["opencode"]
            config.write_text(json.dumps(settings), encoding="utf-8")

            plan = publish_to_demo.install_extension(DEV_EXT, target, dry_run=True)
            self.assertEqual("planned", plan.status, plan.problems)
            self.assertFalse((target / ".extension-install").exists())
            self.assertFalse((target / "doc/extensions").exists())

            install = publish_to_demo.install_extension(DEV_EXT, target)
            self.assertEqual("installed", install.status, install.problems)
            self.assertFalse((target / ".extension-install/devops").exists())
            ext = target / "doc/extensions"
            host = (ext / "manifest.yaml").read_bytes()
            self.assertEqual(".extension-install/devops", yaml.safe_load(host)["plugins"]["devops"]["source"])
            skills = yaml.safe_load((ext / "devops/manifest.yaml").read_text(encoding="utf-8"))["provides"]["skills"]
            for skill, path in skills.items():
                bridge = target / ".opencode/skill" / skill / "SKILL.md"
                self.assertIn(f"doc/extensions/devops/{path}", bridge.read_text(encoding="utf-8"))
            entries = ext / "devops/base/skills/story-adaptation/scripts/entries.mjs"
            check = _run(["node", str(entries), "--project-root", str(target), "--action", "check"], target)
            self.assertEqual(0, check.returncode, check.stdout + check.stderr)

            repeat = publish_to_demo.install_extension(DEV_EXT, target)
            self.assertEqual("installed", repeat.status, repeat.problems)
            self.assertEqual([], repeat.completed)
            self.assertEqual(host, (ext / "manifest.yaml").read_bytes())

            prior_source = target / ".extension-install/devops"
            prior_source.mkdir()
            prior_note = prior_source / "keep.txt"
            prior_note.write_bytes(b"owner material")
            blocked = publish_to_demo.install_extension(DEV_EXT, target)
            self.assertEqual("preflight_failed", blocked.status, blocked.problems)
            self.assertEqual(b"owner material", prior_note.read_bytes())
            self.assertEqual(host, (ext / "manifest.yaml").read_bytes())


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
            watched = [biz_manifest, ext / "devops" / "knowledge-review.md", repo / ".gitignore", ext / "devops" / "adaptation.yaml"]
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

            # 6) 写端提示词已指向 devops/knowledge-review.md 与 devops/base 路径
            skill_txt = (DEV_DEVOPS / "base" / "skills" / "story-adaptation" / "SKILL.md").read_text(encoding="utf-8")
            ref_txt = (DEV_DEVOPS / "base" / "skills" / "story-adaptation" / "reference" / "knowledge-review.md").read_text(encoding="utf-8")
            adapt_ref_txt = (DEV_DEVOPS / "base" / "skills" / "story-adaptation" / "reference" / "knowledge-adaptation.md").read_text(encoding="utf-8")
            self.assertIn("<ext>/devops/knowledge-review.md", skill_txt)
            self.assertIn("<ext>/devops/knowledge-review.md", ref_txt)
            self.assertIn("doc/extensions/devops/base/skills/story-adaptation/scripts/adapt-scan.mjs --apply", skill_txt)
            self.assertIn("doc/extensions/devops/base/skills/story-adaptation/scripts/adapt-scan.mjs --check", adapt_ref_txt)
            self.assertNotIn("doc/extensions/base/skills/story-adaptation/scripts/adapt-scan.mjs", skill_txt)
            self.assertNotIn("doc/extensions/base/skills/story-adaptation/scripts/adapt-scan.mjs", adapt_ref_txt)
            self.assertNotIn("结论原样写进 `<ext>/.adapt/knowledge-review.md`", skill_txt)
            self.assertNotIn("原样写进目标扩展目录 `<ext>/.adapt/knowledge-review.md`", ref_txt)

    def test_s03_incremental_merge_plugin_cursor_clean_clone_reinstall_and_real_consumers(self) -> None:
        """S03 全链复验：已有清单增量合并+内容筛选+目标优先+停用保序 → 蓝图/CU 作者与 pre_verifier 真实消费同一条知识 → 插件私有 adapters/游标 → 干净克隆与二次 install。"""
        with tempfile.TemporaryDirectory(prefix="s03-e2e-consumers-") as td:
            td_path = Path(td)
            repo = td_path / "repo"
            vendor_devops = td_path / "vendor" / "devops"
            publish_to_demo.pack_external_base(DEV_EXT, vendor_devops)
            repo.mkdir()
            _init_git_target(repo)
            (repo / "framework.config.json").write_text(
                json.dumps({
                    "schema_version": "2.0", "project_name": "S03ConsumerProbe", "profile": "hmos-app", "workflow": "full",
                    "materialized_adapters": ["opencode", "deepseek-harness"],
                    "paths": {"extension_dir": "doc/extensions", "features_dir": "doc/features"},
                }, indent=2) + "\n",
                encoding="utf-8",
            )
            (repo / "doc").mkdir(parents=True, exist_ok=True)
            shutil.copy2(REPO_ROOT / "demo" / "doc" / "module-catalog.yaml", repo / "doc" / "module-catalog.yaml")
            _run(["git", "add", "framework.config.json", "doc/module-catalog.yaml"], repo)
            _run(["git", "commit", "-m", "config"], repo)

            # 1) 真实原生 extension.ts init + install
            npx = "npx.cmd" if os.name == "nt" else "npx"
            r_init = _run([npx, "ts-node", "scripts/extension.ts", "init", "--project-root", str(repo), "--json"], repo / "framework" / "harness")
            self.assertEqual(0, r_init.returncode, r_init.stdout + r_init.stderr)
            r_inst = _run([npx, "ts-node", "scripts/extension.ts", "install", "--project-root", str(repo), "--source", str(vendor_devops), "--json"], repo / "framework" / "harness")
            self.assertEqual(0, r_inst.returncode, r_inst.stdout + r_inst.stderr)

            ext = repo / "doc" / "extensions"
            # 放入旧 knowledge/ + 无关 README.md
            shutil.copytree(DEMO_EXT / "knowledge", ext / "knowledge")
            (ext / "knowledge" / "README.md").write_text("# 非知识说明文档\n\n无 frontmatter。\n", encoding="utf-8")
            scan = ext / "devops" / "base" / "skills" / "story-adaptation" / "scripts" / "adapt-scan.mjs"

            # 2) 首次 --apply：只迁入合法知识（13 条），排除无关 README.md；adaptation.yaml 写进 devops/
            r1 = _run(["node", str(scan), "--apply", "--target", str(repo)], repo)
            self.assertEqual(0, r1.returncode, r1.stdout + r1.stderr)
            biz_manifest = ext / "devops" / "knowledge" / "manifest.yaml"
            entries1 = yaml.safe_load(biz_manifest.read_text(encoding="utf-8"))["entries"]
            paths1 = [e["path"] for e in entries1]
            self.assertEqual(13, len(paths1), paths1)
            self.assertNotIn("README.md", paths1)
            self.assertFalse((ext / "devops" / "knowledge" / "README.md").exists())
            self.assertTrue((ext / "devops" / "adaptation.yaml").is_file())
            self.assertFalse((ext / "adaptation.yaml").exists(), "2.0 模式不得在宿主根写入 adaptation.yaml")

            # 3) 首次适配后：修改目标知识（目标优先）、停用一条知识、在旧 knowledge/ 新增合法知识与无关 notes.md
            target_fact = ext / "devops" / "knowledge" / "facts" / "component-profile.md"
            target_fact.write_text(target_fact.read_text(encoding="utf-8") + "\n<!-- TARGET_FIRST_MARKER -->\n", encoding="utf-8")
            disabled_path = "constraints/deliverables.md"
            for e in entries1:
                if e["path"] == disabled_path:
                    e["enabled"] = False
            biz_manifest.write_text(
                "entries:\n" + "".join(f"  - {{path: {e['path']}, enabled: {'true' if e['enabled'] else 'false'}}}\n" for e in entries1),
                encoding="utf-8",
            )
            late_doc = (
                "---\n"
                "name: 增量新增约束\n"
                "kind: constraints\n"
                "form: entries\n"
                "applies_when: 任何新增交互或数据出口：验证增量迁入到真实消费者\n"
                "domain: LATE\n"
                "---\n\n"
                "# 增量新增约束\n\n"
                "| 编号 | 约束 | 强制力 | 命中条件 | 处置 | 验证（执行体） | 探针 |\n"
                "|---|---|---|---|---|---|---|\n"
                "| LATE-01 | 增量迁入的业务约束必须直达蓝图、阶段作者与独立审查 | 基线 | 存在新增出口 | 在契约挂出 LATE-01 义务 | 模型：核对契约落点 | 无 |\n"
            )
            (ext / "knowledge" / "constraints" / "late-added.md").write_text(late_doc, encoding="utf-8")
            (ext / "knowledge" / "notes.md").write_text("---\ntitle: 杂记\n---\n不是知识\n", encoding="utf-8")

            # 二次 --apply（已有合法清单缺 late-added.md）：独占发布目标正文、清单原字节零覆写、返回 rc=1 给续办行（保护并发人工停用！）
            manifest_before_r2 = biz_manifest.read_bytes()
            r2 = _run(["node", str(scan), "--apply", "--target", str(repo)], repo)
            self.assertEqual(1, r2.returncode, r2.stdout + r2.stderr)
            self.assertIn("constraints/late-added.md", r2.stderr)
            self.assertEqual(manifest_before_r2, biz_manifest.read_bytes(), "已有清单存在缺项时不得无条件覆写清单")
            self.assertTrue((ext / "devops" / "knowledge" / "constraints" / "late-added.md").is_file())
            self.assertFalse((ext / "devops" / "knowledge" / "notes.md").exists())
            self.assertIn("TARGET_FIRST_MARKER", target_fact.read_text(encoding="utf-8"))

            # 未登记的目标正文不得进入 --status 激活集合，但在 --status 可见 pending_knowledge_registration
            r_st_pend = _run(["node", str(scan), "--status", "--target", str(repo)], repo)
            self.assertEqual(0, r_st_pend.returncode, r_st_pend.stdout + r_st_pend.stderr)
            st_pend = json.loads(r_st_pend.stdout)
            self.assertIn("constraints/late-added.md", st_pend.get("pending_knowledge_registration") or [])
            self.assertNotIn("devops/knowledge/constraints/late-added.md", st_pend["knowledge"]["files"])

            # 3b) 第 6 次评审反例：字符串 "false" / 数字 0 / 缺 enabled 均被 --apply、--status、knowledge-task 同口径拒收，零写入且原像保全！
            kt_script = ext / "devops" / "base" / "hooks" / "shared" / "knowledge-task.mjs"
            ad_before_bad = (ext / "devops" / "adaptation.yaml").read_bytes()
            for bad_label, bad_val in (("string", '"false"'), ("number", "0"), ("missing", None)):
                bad_lines = []
                for e in entries1:
                    if e["path"] == disabled_path:
                        bad_lines.append(f"  - {{path: {e['path']}}}\n" if bad_val is None else f"  - {{path: {e['path']}, enabled: {bad_val}}}\n")
                    else:
                        bad_lines.append(f"  - {{path: {e['path']}, enabled: {'true' if e['enabled'] else 'false'}}}\n")
                bad_bytes = ("entries:\n" + "".join(bad_lines)).encode("utf-8")
                biz_manifest.write_bytes(bad_bytes)
                rb_apply = _run(["node", str(scan), "--apply", "--target", str(repo)], repo)
                self.assertNotEqual(0, rb_apply.returncode, f"{bad_label} 坏清单必须非零退出")
                self.assertIn(disabled_path, rb_apply.stderr)
                self.assertEqual(bad_bytes, biz_manifest.read_bytes(), f"{bad_label} 坏清单不得被静默改写")
                self.assertEqual(ad_before_bad, (ext / "devops" / "adaptation.yaml").read_bytes())
                rb_status = _run(["node", str(scan), "--status", "--target", str(repo)], repo)
                self.assertEqual(1, rb_status.returncode, rb_status.stdout)
                self.assertIn(disabled_path, rb_status.stdout)
                rb_kt = _run(["node", str(kt_script), "--project-root", str(repo), "--action", "discovery", "--audience", "author", "--blueprint", "BP-S03"], repo)
                self.assertNotEqual(0, rb_kt.returncode, f"{bad_label} 坏清单不得放行真实作者任务")

            # 3c) 维护者在编辑器修复布尔值 false 并追加 late-added.md（保留原序与停用项），再跑同一 --apply → rc=0 且清单零写入！
            merged_text = (
                "entries:\n"
                + "".join(f"  - {{path: {e['path']}, enabled: {'true' if e['enabled'] else 'false'}}}\n" for e in entries1)
                + "  - {path: constraints/late-added.md, enabled: true}\n"
            )
            biz_manifest.write_text(merged_text, encoding="utf-8")
            mtime_before = biz_manifest.stat().st_mtime_ns
            bytes_before = biz_manifest.read_bytes()
            r3 = _run(["node", str(scan), "--apply", "--target", str(repo)], repo)
            self.assertEqual(0, r3.returncode, r3.stdout + r3.stderr)
            self.assertEqual(mtime_before, biz_manifest.stat().st_mtime_ns)
            self.assertEqual(bytes_before, biz_manifest.read_bytes())
            entries2 = yaml.safe_load(biz_manifest.read_text(encoding="utf-8"))["entries"]
            self.assertEqual([*paths1, "constraints/late-added.md"], [e["path"] for e in entries2])
            self.assertFalse(next(e["enabled"] for e in entries2 if e["path"] == disabled_path))

            # 4) 同一条增量迁入知识（LATE-01）与停用项（deliverables.md）进入真实消费者：蓝图作者、蓝图独审、CU Plan 作者、pre_verifier
            pv_script = ext / "devops" / "base" / "hooks" / "shared" / "pre_verifier.mjs"
            req_file = repo / "doc" / "features" / "FT-S03" / "SR" / "design.md"
            req_file.parent.mkdir(parents=True, exist_ok=True)
            req_file.write_text("# S03 需求\n\n新增出口，验证知识传递。\n", encoding="utf-8")
            (repo / "doc" / "features" / "FT-S03" / "contracts.yaml").write_text(
                "interfaces:\n  - class: S03ExitClient\n    file: 02-Feature/WalletMain/src/main/ets/S03ExitClient.ets\n"
                "    methods:\n      - name: emit\n        must:\n"
                "          - text: 增量迁入的业务约束 LATE-01 义务\n"
                "            source_ref: doc/extensions/devops/knowledge/constraints/late-added.md#LATE-01\n"
                "            verify: ut\n",
                encoding="utf-8",
            )
            (repo / "doc" / "features" / "FT-S03" / "acceptance.yaml").write_text(
                "criteria:\n  - id: AC-1\n    knowledge_refs: [doc/extensions/devops/knowledge/constraints/late-added.md#LATE-01]\n"
                "    description: 增量迁入规约 LATE-01 承接验收\n",
                encoding="utf-8",
            )
            (repo / "doc" / "features" / "FT-S03" / "spec").mkdir(parents=True, exist_ok=True)
            (repo / "doc" / "features" / "FT-S03" / "spec" / "spec.md").write_text("# FT-S03 Spec\n\n承接 LATE-01。\n", encoding="utf-8")

            r_bp_a = _run(["node", str(kt_script), "--project-root", str(repo), "--action", "discovery", "--audience", "author", "--blueprint", "BP-S03"], repo)
            self.assertEqual(0, r_bp_a.returncode, r_bp_a.stdout + r_bp_a.stderr)
            self.assertIn("LATE-01", r_bp_a.stdout)
            self.assertIn("TARGET_FIRST_MARKER", r_bp_a.stdout)
            self.assertNotIn("deliverables.md", r_bp_a.stdout)

            r_bp_r = _run(["node", str(kt_script), "--project-root", str(repo), "--action", "discovery", "--audience", "reviewer", "--blueprint", "BP-S03"], repo)
            self.assertEqual(0, r_bp_r.returncode, r_bp_r.stdout + r_bp_r.stderr)
            self.assertIn("LATE-01", r_bp_r.stdout)
            self.assertNotIn("deliverables.md", r_bp_r.stdout)

            r_cu_a = _run(["node", str(kt_script), "--project-root", str(repo), "--action", "plan", "--audience", "author", "--feature", "FT-S03", "--requirement-file", "doc/features/FT-S03/SR/design.md"], repo)
            self.assertEqual(0, r_cu_a.returncode, r_cu_a.stdout + r_cu_a.stderr)
            self.assertIn("LATE-01", r_cu_a.stdout)
            self.assertNotIn("deliverables.md", r_cu_a.stdout)

            pv_proc = subprocess.run(
                ["node", "--input-type=module", "-e",
                 "import { pathToFileURL } from 'node:url'; "
                 "const m = await import(pathToFileURL(process.argv[1]).href); "
                 "console.log(JSON.stringify(await m.default({ projectRoot: process.argv[2], feature: 'FT-S03', phase: 'plan' })));",
                 "--", str(pv_script), str(repo)],
                cwd=str(repo), capture_output=True, text=True, encoding="utf-8", errors="replace",
            )
            self.assertEqual(0, pv_proc.returncode, pv_proc.stdout + pv_proc.stderr)
            pv_out = json.loads(pv_proc.stdout)
            pv_text = "\n".join(pv_out.get("promptFragments") or [])
            self.assertIn("LATE-01", pv_text)
            self.assertNotIn("deliverables.md", pv_text)

            # 5) 仅放 devops/adapters/scripts/{story.js,token.js}（宿主根无 adapters/）+ 有效正式报告 → --mark-adapted 写 devops/adaptation.yaml
            ad_dir = ext / "devops" / "adapters" / "scripts"
            ad_dir.mkdir(parents=True, exist_ok=True)
            (ad_dir / "story.js").write_text("module.exports = {};\n", encoding="utf-8")
            (ad_dir / "token.js").write_text("module.exports = {};\n", encoding="utf-8")
            r_st0 = _run(["node", str(scan), "--status", "--target", str(repo)], repo)
            self.assertEqual(0, r_st0.returncode, r_st0.stdout + r_st0.stderr)
            st0 = json.loads(r_st0.stdout)
            self.assertEqual("doc/extensions/devops/adapters/scripts", st0["target"]["adapters"]["dir"])
            self.assertEqual("present", st0["target"]["adapters"]["status"])
            k_digest = st0["knowledge"]["digest"]
            k_files = st0["knowledge"]["files"]
            self.assertIn("devops/knowledge/constraints/late-added.md", k_files)
            self.assertNotIn("devops/knowledge/constraints/deliverables.md", k_files)

            # 构造受控有效格式报告专验游标（不冒充独立语义审查）
            rows_yaml = "".join(
                f"    - path: {fp}\n"
                "      granularity: {verdict: PASS, evidence: 核过条目粒度}\n"
                "      fact_use: {verdict: PASS, evidence: 核过工程事实}\n"
                "      duplication: {verdict: PASS, evidence: 核过无重复}\n"
                "      coding_boundary: {verdict: PASS, evidence: 核过不越编码规范边界}\n"
                for fp in k_files
            )
            (ext / "devops" / "knowledge-review.md").write_text(
                f"# 知识审查报告\n\n```yaml\nknowledge_review:\n  digest: {k_digest}\n  executor: controlled-cursor-standin\n  blocking: []\n  unreviewed: []\n  files:\n{rows_yaml}```\n",
                encoding="utf-8",
            )
            r_mark = _run(["node", str(scan), "--mark-adapted", "--target", str(repo)], repo)
            self.assertEqual(0, r_mark.returncode, r_mark.stdout + r_mark.stderr)
            self.assertTrue((ext / "devops" / "adaptation.yaml").is_file())
            self.assertFalse((ext / "adaptation.yaml").exists(), "--mark-adapted 不得写入宿主根 adaptation.yaml")
            self.assertEqual("2.0.8", yaml.safe_load((ext / "devops" / "adaptation.yaml").read_text(encoding="utf-8"))["adapted_for"])

            r_chk = _run(["node", str(scan), "--check", "--target", str(repo)], repo)
            self.assertEqual(0, r_chk.returncode, r_chk.stdout + r_chk.stderr)

            # 核 .gitignore 规则有效性
            self.assertEqual(0, _run(["git", "check-ignore", "-q", "--no-index", "doc/extensions/devops/.adapt/probe.tmp"], repo).returncode)
            self.assertNotEqual(0, _run(["git", "check-ignore", "-q", "--no-index", "doc/extensions/devops/knowledge-review.md"], repo).returncode)

            # 6) 干净克隆普通 --status + 下一次 extension.ts install 保留全部业务资产与游标
            _run(["git", "add", ".gitignore", "framework.config.json", "doc/module-catalog.yaml", "doc/usage.json", "doc/extensions"], repo)
            c_res = _run(["git", "commit", "-m", "s03 adapted snapshot"], repo)
            self.assertEqual(0, c_res.returncode, c_res.stdout + c_res.stderr)
            clone_dir = td_path / "clean-clone"
            cl_res = _run(["git", "clone", str(repo), str(clone_dir)], td_path)
            self.assertEqual(0, cl_res.returncode, cl_res.stdout + cl_res.stderr)
            _link_fw(clone_dir)

            clone_scan = clone_dir / "doc" / "extensions" / "devops" / "base" / "skills" / "story-adaptation" / "scripts" / "adapt-scan.mjs"
            r_cl_st = _run(["node", str(clone_scan), "--status", "--target", str(clone_dir)], clone_dir)
            self.assertEqual(0, r_cl_st.returncode, r_cl_st.stdout + r_cl_st.stderr)
            cl_st = json.loads(r_cl_st.stdout)
            self.assertEqual("2.0.8", cl_st["target"]["adapted_for"])
            self.assertEqual("valid", cl_st["knowledge"]["review"]["status"])
            self.assertEqual("present", cl_st["target"]["adapters"]["status"])

            r_reinst = _run([npx, "ts-node", "scripts/extension.ts", "install", "--project-root", str(clone_dir), "--source", str(vendor_devops), "--json"], clone_dir / "framework" / "harness")
            self.assertEqual(0, r_reinst.returncode, r_reinst.stdout + r_reinst.stderr)
            self.assertTrue((clone_dir / "doc" / "extensions" / "devops" / "knowledge" / "constraints" / "late-added.md").is_file())
            self.assertTrue((clone_dir / "doc" / "extensions" / "devops" / "knowledge-review.md").is_file())
            self.assertEqual("2.0.8", yaml.safe_load((clone_dir / "doc" / "extensions" / "devops" / "adaptation.yaml").read_text(encoding="utf-8"))["adapted_for"])
            self.assertTrue((clone_dir / "doc" / "extensions" / "devops" / "adapters" / "scripts" / "story.js").is_file())

    def test_s03_concurrent_human_disable_and_bad_frontmatter_protection(self) -> None:
        """S03 并发人工停用保护 + 坏知识 frontmatter 定位报错（无关 Markdown 留原位）。"""
        with tempfile.TemporaryDirectory(prefix="s03-concurrency-") as td:
            td_path = Path(td)
            repo = td_path / "repo"
            vendor_devops = td_path / "vendor" / "devops"
            publish_to_demo.pack_external_base(DEV_EXT, vendor_devops)
            repo.mkdir()
            _init_git_target(repo)
            (repo / "framework.config.json").write_text(
                json.dumps({
                    "schema_version": "2.0", "project_name": "S03Concurrency", "profile": "hmos-app", "workflow": "full",
                    "materialized_adapters": ["opencode", "deepseek-harness"],
                    "paths": {"extension_dir": "doc/extensions", "features_dir": "doc/features"},
                }, indent=2) + "\n",
                encoding="utf-8",
            )
            _run(["git", "add", "framework.config.json"], repo)
            _run(["git", "commit", "-m", "config"], repo)
            npx = "npx.cmd" if os.name == "nt" else "npx"
            self.assertEqual(0, _run([npx, "ts-node", "scripts/extension.ts", "init", "--project-root", str(repo), "--json"], repo / "framework" / "harness").returncode)
            self.assertEqual(0, _run([npx, "ts-node", "scripts/extension.ts", "install", "--project-root", str(repo), "--source", str(vendor_devops), "--json"], repo / "framework" / "harness").returncode)

            ext = repo / "doc" / "extensions"
            shutil.copytree(DEMO_EXT / "knowledge", ext / "knowledge")
            scan = ext / "devops" / "base" / "skills" / "story-adaptation" / "scripts" / "adapt-scan.mjs"
            self.assertEqual(0, _run(["node", str(scan), "--apply", "--target", str(repo)], repo).returncode)

            # 1) 模拟并发人工在编辑器里停用一项，同时旧 knowledge/ 新增一条合法知识 → --apply 绝不把人工停用盖回 true！
            biz_manifest = ext / "devops" / "knowledge" / "manifest.yaml"
            entries = yaml.safe_load(biz_manifest.read_text(encoding="utf-8"))["entries"]
            target_disable = entries[0]["path"]
            for e in entries:
                if e["path"] == target_disable:
                    e["enabled"] = False
            human_saved = ("entries:\n" + "".join(f"  - {{path: {e['path']}, enabled: {'true' if e['enabled'] else 'false'}}}\n" for e in entries)).encode("utf-8")
            biz_manifest.write_bytes(human_saved)
            (ext / "knowledge" / "facts" / "concurrent-new.md").write_text(
                "---\nname: 并发新增事实\nkind: facts\nform: facets\napplies_when: 验证并发停用保护\n---\n\n## 并发事实面\n\n内容。\n",
                encoding="utf-8",
            )
            r_conc = _run(["node", str(scan), "--apply", "--target", str(repo)], repo)
            self.assertEqual(1, r_conc.returncode, r_conc.stdout + r_conc.stderr)
            self.assertEqual(human_saved, biz_manifest.read_bytes(), "并发停用被 --apply 覆盖")
            self.assertFalse(yaml.safe_load(biz_manifest.read_text(encoding="utf-8"))["entries"][0]["enabled"])
            self.assertTrue((ext / "devops" / "knowledge" / "facts" / "concurrent-new.md").is_file())

            # 2) 旧 knowledge/ 存在声称属于三类但 form 坏的文件 → 显式报错指出路径与原因，原件保留
            (ext / "knowledge" / "constraints" / "broken-form.md").write_text(
                "---\nname: 坏形态规约\nkind: constraints\nform: halves\napplies_when: 测试坏形态\n---\n\n正文\n",
                encoding="utf-8",
            )
            r_bad_fm = _run(["node", str(scan), "--apply", "--target", str(repo)], repo)
            self.assertEqual(2, r_bad_fm.returncode, r_bad_fm.stdout + r_bad_fm.stderr)
            self.assertIn("broken-form.md", r_bad_fm.stderr)
            self.assertEqual(human_saved, biz_manifest.read_bytes())


class S34PendingKnowledgeCursorConsistencyTests(unittest.TestCase):
    """S34：待登记合法旧知识与 --apply/--status/--check/--mark-adapted 同口径，及组包/派发后变更拒收证据。"""

    @staticmethod
    def _write_valid_review(ext: Path, digest: str, files: list[str], executor: str = "controlled-s34-standin") -> bytes:
        rows_yaml = "".join(
            f"    - path: {fp}\n"
            "      granularity: {verdict: PASS, evidence: 核过条目粒度}\n"
            "      fact_use: {verdict: PASS, evidence: 核过工程事实}\n"
            "      duplication: {verdict: PASS, evidence: 核过无重复}\n"
            "      coding_boundary: {verdict: PASS, evidence: 核过不越编码规范边界}\n"
            for fp in files
        )
        content = (
            f"# 知识审查报告\n\n```yaml\nknowledge_review:\n  digest: {digest}\n"
            f"  executor: {executor}\n  blocking: []\n  unreviewed: []\n  files:\n{rows_yaml}```\n"
        )
        p = ext / "devops" / "knowledge-review.md"
        p.write_text(content, encoding="utf-8")
        return p.read_bytes()

    def test_s34_pending_legacy_blocks_mark_and_check_preserves_review_and_completes_after_disposition(self) -> None:
        with tempfile.TemporaryDirectory(prefix="s34-pending-cursor-") as td:
            td_path = Path(td)
            repo = td_path / "repo"
            vendor_devops = td_path / "vendor" / "devops"
            publish_to_demo.pack_external_base(DEV_EXT, vendor_devops)
            _init_git_target(repo)
            (repo / "framework.config.json").write_text(
                json.dumps({
                    "schema_version": "2.0", "project_name": "S34PendingProbe", "profile": "hmos-app", "workflow": "full",
                    "materialized_adapters": ["opencode", "deepseek-harness"],
                    "paths": {"extension_dir": "doc/extensions", "features_dir": "doc/features"},
                }, indent=2) + "\n",
                encoding="utf-8",
            )
            _run(["git", "add", "framework.config.json"], repo)
            _run(["git", "commit", "-m", "config"], repo)

            npx = "npx.cmd" if os.name == "nt" else "npx"
            self.assertEqual(0, _run([npx, "ts-node", "scripts/extension.ts", "init", "--project-root", str(repo), "--json"], repo / "framework" / "harness").returncode)
            self.assertEqual(0, _run([npx, "ts-node", "scripts/extension.ts", "install", "--project-root", str(repo), "--source", str(vendor_devops), "--json"], repo / "framework" / "harness").returncode)

            ext = repo / "doc" / "extensions"
            shutil.copytree(DEMO_EXT / "knowledge", ext / "knowledge")
            ad_dir = ext / "devops" / "adapters" / "scripts"
            ad_dir.mkdir(parents=True, exist_ok=True)
            (ad_dir / "story.js").write_text("module.exports = {};\n", encoding="utf-8")
            (ad_dir / "token.js").write_text("module.exports = {};\n", encoding="utf-8")

            scan = ext / "devops" / "base" / "skills" / "story-adaptation" / "scripts" / "adapt-scan.mjs"
            self.assertEqual(0, _run(["node", str(scan), "--apply", "--target", str(repo)], repo).returncode)

            st0 = json.loads(_run(["node", str(scan), "--status", "--target", str(repo)], repo).stdout)
            review_bytes_0 = self._write_valid_review(ext, st0["knowledge"]["digest"], st0["knowledge"]["files"])

            # 首次无游标与旧游标两种前提均测试：先测无游标 {}
            ad_file = ext / "devops" / "adaptation.yaml"
            ad_file.write_text("{}\n", encoding="utf-8")
            ad_bytes_empty = ad_file.read_bytes()
            biz_manifest = ext / "devops" / "knowledge" / "manifest.yaml"
            manifest_bytes_0 = biz_manifest.read_bytes()

            # 只增加原件同名的合法旧知识 facts/review-pending.md
            pending_doc = (
                "---\n"
                "name: 待登记评审事实\n"
                "kind: facts\n"
                "form: facets\n"
                "applies_when: 复验待登记旧知识与游标一致\n"
                "---\n\n"
                "## 评审待登记事实\n\n"
                "S34_PENDING_FACT_MARKER。\n"
            )
            (ext / "knowledge" / "facts" / "review-pending.md").write_text(pending_doc, encoding="utf-8")

            # 1) --apply 返回 rc=1、保清单原字节、保有效独审原件、独占发布目标正文
            r_app = _run(["node", str(scan), "--apply", "--target", str(repo)], repo)
            self.assertEqual(1, r_app.returncode, r_app.stdout + r_app.stderr)
            self.assertIn("facts/review-pending.md", r_app.stderr)
            self.assertEqual(manifest_bytes_0, biz_manifest.read_bytes())
            self.assertEqual(review_bytes_0, (ext / "devops" / "knowledge-review.md").read_bytes())
            self.assertEqual(ad_bytes_empty, ad_file.read_bytes())

            # 2) --status 保留原激活集独审 valid，同时明示 pending 与 adaptation_complete=False
            r_st = _run(["node", str(scan), "--status", "--target", str(repo)], repo)
            self.assertEqual(0, r_st.returncode, r_st.stdout + r_st.stderr)
            st_p = json.loads(r_st.stdout)
            self.assertEqual(["facts/review-pending.md"], st_p.get("pending_knowledge_registration"))
            self.assertFalse(st_p.get("adaptation_complete", True))
            self.assertEqual("PASS", st_p["knowledge"]["status"])
            self.assertEqual("valid", st_p["knowledge"]["review"]["status"])
            self.assertEqual(review_bytes_0, (ext / "devops" / "knowledge-review.md").read_bytes())

            # 3) --check 复用同一次只读判定，不得放行
            r_chk = _run(["node", str(scan), "--check", "--target", str(repo)], repo)
            self.assertEqual(1, r_chk.returncode, r_chk.stdout + r_chk.stderr)
            self.assertIn("facts/review-pending.md", r_chk.stderr)

            # 4) --mark-adapted 首次不得写游标；旧游标（2.0.7）与同版再次调用同样拒绝且游标字节不变
            for prior in (b"{}\n", b'adapted_for: "2.0.7"\n', b'adapted_for: "2.0.8"\n'):
                ad_file.write_bytes(prior)
                r_mk = _run(["node", str(scan), "--mark-adapted", "--target", str(repo)], repo)
                self.assertEqual(2, r_mk.returncode, f"prior={prior!r}: {r_mk.stdout}{r_mk.stderr}")
                self.assertIn("facts/review-pending.md", r_mk.stderr)
                self.assertEqual(prior, ad_file.read_bytes(), "存在待登记旧知识时 adaptation.yaml 字节不得变化")
                self.assertEqual(review_bytes_0, (ext / "devops" / "knowledge-review.md").read_bytes())

            # 5) 处置路径 A：在清单中显式停用（enabled: false）→ 原独审仍有效，apply/check/mark 全部通过
            ad_file.write_bytes(b"{}\n")
            biz_manifest.write_text(
                manifest_bytes_0.decode("utf-8") + "  - {path: facts/review-pending.md, enabled: false}\n",
                encoding="utf-8",
            )
            self.assertEqual(0, _run(["node", str(scan), "--apply", "--target", str(repo)], repo).returncode)
            self.assertEqual(0, _run(["node", str(scan), "--check", "--target", str(repo)], repo).returncode)
            r_mk_dis = _run(["node", str(scan), "--mark-adapted", "--target", str(repo)], repo)
            self.assertEqual(0, r_mk_dis.returncode, r_mk_dis.stdout + r_mk_dis.stderr)
            self.assertEqual("2.0.8", yaml.safe_load(ad_file.read_text(encoding="utf-8"))["adapted_for"])

            # 6) 处置路径 B：改为启用（enabled: true）→ 旧独审立刻失效（stale），mark 拒绝；按新集合重审后通过
            ad_file.write_bytes(b"{}\n")
            biz_manifest.write_text(
                manifest_bytes_0.decode("utf-8") + "  - {path: facts/review-pending.md, enabled: true}\n",
                encoding="utf-8",
            )
            st_en = json.loads(_run(["node", str(scan), "--status", "--target", str(repo)], repo).stdout)
            self.assertIsNone(st_en.get("pending_knowledge_registration"))
            self.assertEqual("stale", st_en["knowledge"]["review"]["status"])
            self.assertIn("devops/knowledge/facts/review-pending.md", st_en["knowledge"]["files"])
            self.assertEqual(2, _run(["node", str(scan), "--mark-adapted", "--target", str(repo)], repo).returncode)
            self.assertEqual(b"{}\n", ad_file.read_bytes())

            self._write_valid_review(ext, st_en["knowledge"]["digest"], st_en["knowledge"]["files"])
            self.assertEqual(0, _run(["node", str(scan), "--mark-adapted", "--target", str(repo)], repo).returncode)
            self.assertEqual("2.0.8", yaml.safe_load(ad_file.read_text(encoding="utf-8"))["adapted_for"])

            # 7) 干净克隆复验 status / mark / 真实作者与独审从同一身份读取
            _run(["git", "add", ".gitignore", "doc/usage.json", "doc/extensions"], repo)
            self.assertEqual(0, _run(["git", "commit", "-m", "s34 adapted"], repo).returncode)
            clone = td_path / "clean-clone"
            self.assertEqual(0, _run(["git", "clone", str(repo), str(clone)], td_path).returncode)
            _link_fw(clone)
            c_scan = clone / "doc" / "extensions" / "devops" / "base" / "skills" / "story-adaptation" / "scripts" / "adapt-scan.mjs"
            c_st = json.loads(_run(["node", str(c_scan), "--status", "--target", str(clone)], clone).stdout)
            self.assertEqual("2.0.8", c_st["target"]["adapted_for"])
            self.assertEqual("valid", c_st["knowledge"]["review"]["status"])
            self.assertIsNone(c_st.get("pending_knowledge_registration"))
            self.assertEqual(0, _run(["node", str(c_scan), "--mark-adapted", "--target", str(clone)], clone).returncode)

            c_kt = clone / "doc" / "extensions" / "devops" / "base" / "hooks" / "shared" / "knowledge-task.mjs"
            for aud in ("author", "reviewer"):
                r_kt = _run(["node", str(c_kt), "--project-root", str(clone), "--action", "discovery", "--audience", aud, "--blueprint", "BP-S34"], clone)
                self.assertEqual(0, r_kt.returncode, r_kt.stdout + r_kt.stderr)
                self.assertIn("S34_PENDING_FACT_MARKER", r_kt.stdout)
                self.assertIn("doc/extensions/devops/knowledge/facts/review-pending.md", r_kt.stdout)

            # 8) 组包期间与派发后改变：
            #    8a) 派发后知识内容变化 → 旧知识上下文摘要与旧独审报告均被拒收（同件不可签收新轮）
            ka_uri = (clone / "doc" / "extensions" / "devops" / "base" / "hooks" / "shared" / "knowledge-application.mjs").resolve().as_uri()
            ctx_before = json.loads(_run(
                ["node", "--input-type=module", "-e",
                 f"import * as KA from {json.dumps(ka_uri)}; console.log(JSON.stringify(KA.knowledgeContext({json.dumps(str(clone))})));"],
                clone,
            ).stdout)
            c_fact = clone / "doc" / "extensions" / "devops" / "knowledge" / "facts" / "review-pending.md"
            c_fact.write_text(c_fact.read_text(encoding="utf-8") + "\n派发后新增事实变更。\n", encoding="utf-8")
            ctx_after = json.loads(_run(
                ["node", "--input-type=module", "-e",
                 f"import * as KA from {json.dumps(ka_uri)}; console.log(JSON.stringify(KA.knowledgeContext({json.dumps(str(clone))})));"],
                clone,
            ).stdout)
            self.assertNotEqual(ctx_before["digest"], ctx_after["digest"], "派发后变更须改变知识上下文摘要")
            st_after = json.loads(_run(["node", str(c_scan), "--status", "--target", str(clone)], clone).stdout)
            self.assertEqual("stale", st_after["knowledge"]["review"]["status"], "旧独审报告在派发后变更时须被判 stale")
            self.assertEqual(2, _run(["node", str(c_scan), "--mark-adapted", "--target", str(clone)], clone).returncode)

            #    8b) 组包前/期间清单变为无效（非布尔 enabled）→ knowledge-task.mjs 失败且 stdout 零半份输出
            c_manifest = clone / "doc" / "extensions" / "devops" / "knowledge" / "manifest.yaml"
            c_manifest.write_text(
                c_manifest.read_text(encoding="utf-8").replace("enabled: true", 'enabled: "true"', 1),
                encoding="utf-8",
            )
            r_mid_fail = _run(["node", str(c_kt), "--project-root", str(clone), "--action", "discovery", "--audience", "author", "--blueprint", "BP-S34"], clone)
            self.assertNotEqual(0, r_mid_fail.returncode)
            self.assertEqual("", r_mid_fail.stdout.strip(), "组包异常时不得向 stdout 吐出半份任务")


if __name__ == "__main__":
    unittest.main()
