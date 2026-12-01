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


def _ext_run(repo: Path, *args: str) -> subprocess.CompletedProcess:
    harness = repo / "framework" / "harness"
    ts_reg = str(harness / "node_modules" / "ts-node" / "register" / "transpile-only")
    return _run(["node", "-r", ts_reg, "scripts/extension.ts", *args, "--project-root", str(repo), "--json"], harness)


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
        self.assertNotIn("activation", doc, "S41 退出插件 activation / prepare-adapt 声明")
        self.assertEqual(
            {"story": "base/skills/story/SKILL.md"},
            doc["provides"]["skills"],
        )
        self.assertEqual(25, len(doc["bindings"]))
        for phase in ("spec", "plan", "coding", "review", "ut", "testing"):
            self.assertEqual("base/skills/story-knowledge/SKILL.md", doc["bindings"][f"{phase}-author-knowledge"]["ref"])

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
            for internal_skill in ("story-adaptation", "story-knowledge", "story-stats"):
                self.assertIn(f"base/skills/{internal_skill}/SKILL.md", files)
            self.assertEqual(["base", "manifest.yaml"], sorted(p.name for p in dest.iterdir()))
            self.assertFalse((dest / ".gitignore").exists(), "S41 新包根不得额外放置 .gitignore")
            self.assertFalse((dest / ".adapt").exists(), "S41 新包不得包含 .adapt/")
            self.assertFalse(any(f.startswith(("knowledge/", "base/knowledge/", "devops/knowledge/", "adapters/", "base/adapters/"))
                                 or f in ("knowledge-review.md", "base/knowledge-review.md", ".gitignore") or "/.adapt/" in f"/{f}" for f in files))
            mapped, ver, skills, _ = publish_to_demo.compose_extension_files(DEV_EXT)
            self.assertEqual("2.0.8", ver)
            self.assertEqual(["story"], skills)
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
    @staticmethod
    def _make_review_md(digest: str, files: list[str], *, executor: str = "controlled-s40-standin",
                        verdict: str = "PASS", blocking: list[str] | None = None) -> str:
        rows_yaml = "".join(
            f"    - path: {fp}\n"
            f"      granularity: {{verdict: {verdict}, evidence: 核过条目粒度}}\n"
            f"      fact_use: {{verdict: {verdict}, evidence: 核过工程事实}}\n"
            f"      duplication: {{verdict: {verdict}, evidence: 核过无重复}}\n"
            f"      coding_boundary: {{verdict: {verdict}, evidence: 核过不越编码规范边界}}\n"
            for fp in files
        )
        files_block = f"\n{rows_yaml}" if rows_yaml else " []\n"
        blk = json.dumps(blocking or [], ensure_ascii=False)
        return (
            f"# 知识审查报告\n\n```yaml\nknowledge_review:\n  digest: {digest}\n"
            f"  executor: {executor}\n  blocking: {blk}\n  unreviewed: []\n  files:{files_block}```\n"
        )

    def test_s40_plugin_ignore_empty_manifest_digest_invariants_and_cursor_safety(self) -> None:
        """S40：插件自有 .adapt 托管忽略、空清单确定摘要、跨类换序/关闭正文/注释不变性、本地报告覆盖/旧对象回退、原位安全写回与并发保护。"""
        with tempfile.TemporaryDirectory(prefix="s40-cursor-") as td:
            root = Path(td)
            vendor_devops = root / "vendor" / "devops"
            publish_to_demo.pack_external_base(DEV_EXT, vendor_devops)
            repo = root / "repo"
            _init_git_target(repo)
            (repo / "framework.config.json").write_text(
                json.dumps({
                    "schema_version": "2.0", "project_name": "S40Target", "profile": "hmos-app", "workflow": "full",
                    "materialized_adapters": ["opencode"],
                    "paths": {"extension_dir": "doc/extensions", "features_dir": "doc/features"},
                }, indent=2) + "\n",
                encoding="utf-8",
            )
            _run(["git", "add", "framework.config.json"], repo)
            _run(["git", "commit", "-m", "config"], repo)
            self.assertEqual(0, _ext_run(repo, "init").returncode)

            # 1) S41：无手补 .gitignore 工程执行 install --no-enable 与 enable → 零 .adapt/ 目录、零 install-input.json、零 <ext>/.gitignore 托管依赖
            self.assertFalse((repo / ".gitignore").exists())
            r_noen = _ext_run(repo, "install", "--source", str(vendor_devops), "--no-enable")
            self.assertEqual(0, r_noen.returncode, r_noen.stdout + r_noen.stderr)
            ext = repo / "doc" / "extensions"
            self.assertFalse((ext / "devops" / ".adapt").exists(), "S41 install --no-enable 不应创建 .adapt/")

            # 2) enable 后同样不创建 .adapt/ 与 install-input.json；--migrate-report 与 --prepare-on-enable 均已正式退场
            r_en = _ext_run(repo, "enable", "devops")
            self.assertEqual(0, r_en.returncode, r_en.stdout + r_en.stderr)
            self.assertFalse((ext / "devops" / ".adapt").exists(), "S41 enable 不应创建 .adapt/ 或 install-input.json")
            self.assertFalse((ext / "devops" / "adaptation.yaml").exists())

            scan = ext / "devops" / "base" / "skills" / "story-adaptation" / "scripts" / "adapt-scan.mjs"
            self.assertEqual(2, _run(["node", str(scan), "--migrate-report", "--target", str(repo)], repo).returncode)
            self.assertEqual(2, _run(["node", str(scan), "--prepare-on-enable", "--target", str(repo)], repo).returncode)

            # 3) 合法空清单 entries: []：仅显式 --apply 按需建立 .adapt/.gitignore（严格 "*\n"），git check-ignore 命中该目录内 .gitignore
            ad_dir = ext / "devops" / "adapters" / "scripts"
            ad_dir.mkdir(parents=True, exist_ok=True)
            (ad_dir / "story.js").write_text("module.exports = {};\n", encoding="utf-8")
            (ad_dir / "token.js").write_text("module.exports = {};\n", encoding="utf-8")
            self.assertEqual(0, _run(["node", str(scan), "--apply", "--target", str(repo)], repo).returncode)
            self.assertNotIn("devops/.adapt", (repo / ".gitignore").read_text(encoding="utf-8"), "仓根 .gitignore 不应硬编码 DevOps 临时目录")
            adapt_gi = ext / "devops" / ".adapt" / ".gitignore"
            self.assertTrue(adapt_gi.is_file(), "显式 --apply 必须按需创建 devops/.adapt/.gitignore")
            self.assertEqual(b"*\n", adapt_gi.read_bytes(), "devops/.adapt/.gitignore 必须逐字节为 *\\n")
            ci = _run(["git", "check-ignore", "-v", "--no-index", "doc/extensions/devops/.adapt/knowledge-review.md"], repo)
            self.assertEqual(0, ci.returncode, ci.stdout + ci.stderr)
            self.assertIn("doc/extensions/devops/.adapt/.gitignore:1:*", ci.stdout, ci.stdout)
            # 异常/人工 .adapt/.gitignore 冲突保护：不覆盖原件并报错
            adapt_gi.write_bytes(b"custom-rule\n")
            r_bad_gi = _run(["node", str(scan), "--apply", "--target", str(repo)], repo)
            self.assertEqual(1, r_bad_gi.returncode, r_bad_gi.stdout + r_bad_gi.stderr)
            self.assertEqual(b"custom-rule\n", adapt_gi.read_bytes(), "人工异常 .adapt/.gitignore 必须保留原件不得覆盖")
            adapt_gi.write_bytes(b"*\n")

            self.assertFalse((ext / "devops" / "adaptation.yaml").exists())
            biz_manifest = ext / "devops" / "knowledge" / "manifest.yaml"
            self.assertEqual("entries: []\n", biz_manifest.read_text(encoding="utf-8"))

            st_empty = json.loads(_run(["node", str(scan), "--status", "--target", str(repo)], repo).stdout)
            self.assertEqual("PASS", st_empty["knowledge"]["status"])
            self.assertEqual([], st_empty["knowledge"]["files"])
            self.assertFalse(st_empty["adaptation_complete"], "仅空表未独审不足以完成适配")
            empty_digest = st_empty["knowledge"]["digest"]
            self.assertRegex(empty_digest, r"^sha256:[a-f0-9]{16}$")
            self.assertEqual(2, _run(["node", str(scan), "--mark-adapted", "--target", str(repo)], repo).returncode)

            local_rev = ext / "devops" / ".adapt" / "knowledge-review.md"
            local_rev.write_text(self._make_review_md(empty_digest, []), encoding="utf-8")
            r_mk_empty = _run(["node", str(scan), "--mark-adapted", "--target", str(repo)], repo)
            self.assertEqual(0, r_mk_empty.returncode, r_mk_empty.stdout + r_mk_empty.stderr)
            doc_empty = yaml.safe_load(biz_manifest.read_text(encoding="utf-8"))
            self.assertEqual("2.0.8", doc_empty["adapted_for"])
            self.assertEqual(empty_digest, doc_empty["reviewed_knowledge_digest"])

            # 4) 摘要与元数据边界：跨类换序改摘要、关闭项改正文不改摘要、改注释/格式/adapters: stand-in/元字段不改摘要、重复键与坏元字段拒绝
            kdir = ext / "devops" / "knowledge"
            (kdir / "facts").mkdir(parents=True, exist_ok=True)
            (kdir / "constraints").mkdir(parents=True, exist_ok=True)
            (kdir / "facts" / "f1.md").write_text("---\nname: F1\nkind: facts\nform: facets\napplies_when: 事实1\n---\n\n## 面一\n\n事实内容。\n", encoding="utf-8")
            (kdir / "constraints" / "c1.md").write_text(
                "---\nname: C1\nkind: constraints\nform: entries\napplies_when: 约束1\ndomain: TST\n---\n\n# 约束1\n\n"
                "| 编号 | 约束 | 强制力 | 命中条件 | 处置 | 验证（执行体） | 探针 |\n"
                "|---|---|---|---|---|---|---|\n"
                "| TST-01 | 示例约束 | 基线 | 触发 | 落实 | 模型：核对 | 无 |\n",
                encoding="utf-8",
            )
            (kdir / "facts" / "off.md").write_text("disabled raw text v1\n", encoding="utf-8")
            # 已退场的 adapters: stand-in 在 2.0 业务知识清单中必须被严格拒绝
            biz_manifest.write_text(
                "# keep-human-comment\n"
                "adapters: stand-in\n"
                "entries:\n"
                "  - {path: facts/f1.md, enabled: true}\n",
                encoding="utf-8",
            )
            r_standin = _run(["node", str(scan), "--status", "--target", str(repo)], repo)
            self.assertNotEqual(0, r_standin.returncode, "2.0 业务知识清单不再允许已退场的 adapters 字段")

            m_v1 = (
                "# keep-human-comment\n"
                "entries:\n"
                "  - {path: facts/f1.md, enabled: true}\n"
                "  - {path: constraints/c1.md, enabled: true}\n"
                "  - {path: facts/off.md, enabled: false}\n"
            )
            biz_manifest.write_text(m_v1, encoding="utf-8")
            st1 = json.loads(_run(["node", str(scan), "--status", "--target", str(repo)], repo).stdout)
            d1 = st1["knowledge"]["digest"]
            self.assertEqual(["devops/knowledge/facts/f1.md", "devops/knowledge/constraints/c1.md"], st1["knowledge"]["files"])
            self.assertEqual("present", st1["target"]["adapters"]["status"])
            self.assertNotIn("standIn", st1["target"]["adapters"])

            # 关闭正文编辑不改摘要；CRLF 换行等价不改摘要；注释/格式不改摘要
            (kdir / "facts" / "off.md").write_text("disabled raw text v2 completely different!\n", encoding="utf-8")
            (kdir / "facts" / "f1.md").write_bytes((kdir / "facts" / "f1.md").read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))
            biz_manifest.write_text("# another comment\n" + m_v1, encoding="utf-8")
            self.assertEqual(d1, json.loads(_run(["node", str(scan), "--status", "--target", str(repo)], repo).stdout)["knowledge"]["digest"])

            # 跨类重排（constraints 移到 facts 前）必须改变摘要
            biz_manifest.write_text(
                "# keep-human-comment\nentries:\n"
                "  - {path: constraints/c1.md, enabled: true}\n"
                "  - {path: facts/f1.md, enabled: true}\n"
                "  - {path: facts/off.md, enabled: false}\n",
                encoding="utf-8",
            )
            d_reordered = json.loads(_run(["node", str(scan), "--status", "--target", str(repo)], repo).stdout)["knowledge"]["digest"]
            self.assertNotEqual(d1, d_reordered, "跨类重排必须改变知识摘要")

            # 恢复 m_v1，完成本机独审并 --mark-adapted，核原位保注释/重复执行零写入
            biz_manifest.write_text(m_v1, encoding="utf-8")
            local_rev.write_text(self._make_review_md(d1, st1["knowledge"]["files"]), encoding="utf-8")
            self.assertEqual(0, _run(["node", str(scan), "--mark-adapted", "--target", str(repo)], repo).returncode)
            marked_txt = biz_manifest.read_text(encoding="utf-8")
            self.assertIn("# keep-human-comment", marked_txt)
            self.assertNotIn("adapters:", marked_txt)
            self.assertIn('adapted_for: "2.0.8"', marked_txt)
            self.assertIn(f'reviewed_knowledge_digest: "{d1}"', marked_txt)

            # 同版同摘要重复 --mark-adapted（有效本机报告仍在）→ 零写入
            before_mt, before_b = biz_manifest.stat().st_mtime_ns, biz_manifest.read_bytes()
            r_idem = _run(["node", str(scan), "--mark-adapted", "--target", str(repo)], repo)
            self.assertEqual(0, r_idem.returncode, r_idem.stdout + r_idem.stderr)
            self.assertIn("零写入", r_idem.stdout)
            self.assertEqual((before_mt, before_b), (biz_manifest.stat().st_mtime_ns, biz_manifest.read_bytes()))

            # 5) 保守并发保护与崩溃安全（R1）：
            # (a) 存在编辑器交换文件或写锁时拒绝写入且原字节不变
            swap = kdir / ".manifest.yaml.swp"
            swap.write_bytes(b"vim-swap")
            r_swp = _run(["node", str(scan), "--mark-adapted", "--target", str(repo)], repo)
            self.assertEqual(1, r_swp.returncode, r_swp.stdout + r_swp.stderr)
            self.assertEqual(before_b, biz_manifest.read_bytes())
            swap.unlink()
            lock = ext / "devops" / ".adapt" / ".knowledge-manifest.lock"
            lock.write_text('{"pid":999999,"startedAt":"2026-12-01T00:00:00.000Z","target":"devops/knowledge/manifest.yaml","origBackup":"devops/knowledge/.manifest.yaml.orig.999999"}\n', encoding="utf-8")
            r_lck = _run(["node", str(scan), "--mark-adapted", "--target", str(repo)], repo)
            self.assertEqual(1, r_lck.returncode, r_lck.stdout + r_lck.stderr)
            self.assertIn("pid=999999", r_lck.stderr)
            self.assertIn("删除该锁文件", r_lck.stderr)
            self.assertEqual(before_b, biz_manifest.read_bytes())
            # 模拟强杀导致 manifest 缺失而原像仍在：残锁提示须指出原像恢复路径
            stale_orig = kdir / ".manifest.yaml.orig.999999"
            stale_orig.write_bytes(before_b)
            biz_manifest.unlink()
            r_lck_rec = _run(["node", str(scan), "--mark-adapted", "--target", str(repo)], repo)
            self.assertEqual(1, r_lck_rec.returncode, r_lck_rec.stdout + r_lck_rec.stderr)
            self.assertIn("manifest.yaml.orig.999999", r_lck_rec.stderr)
            biz_manifest.write_bytes(before_b)
            stale_orig.unlink()
            lock.unlink()

            # (b) 真实 preload 注入（R1 完整矩阵）：原位并发保存 + 临时件原子 rename（move 前 / link 前 / link 后）→ 全部返回 1、完整保留人工字节且未写入两项游标
            for mode_name, hook_js, marker in (
                (
                    "in_place_before_move",
                    "const fs = require('node:fs');\n"
                    "const orig = fs.renameSync;\n"
                    "let fired = false;\n"
                    "fs.renameSync = function(a, b) {\n"
                    "  if (!fired && String(a).endsWith('manifest.yaml')) {\n"
                    "    fired = true;\n"
                    "    fs.writeFileSync(a, fs.readFileSync(a, 'utf8') + '# editor-inplace-save\\n', 'utf8');\n"
                    "  }\n"
                    "  return orig.call(this, a, b);\n"
                    "};\n",
                    "# editor-inplace-save",
                ),
                (
                    "atomic_rename_before_move",
                    "const fs = require('node:fs'); const path = require('node:path');\n"
                    "const orig = fs.renameSync;\n"
                    "let fired = false;\n"
                    "fs.renameSync = function(a, b) {\n"
                    "  if (!fired && String(a).endsWith('manifest.yaml')) {\n"
                    "    fired = true;\n"
                    "    const ed = path.join(path.dirname(String(a)), '.editor-atomic-1.tmp');\n"
                    "    fs.writeFileSync(ed, fs.readFileSync(a, 'utf8') + '# editor-atomic-before-move\\n', 'utf8');\n"
                    "    orig.call(fs, ed, a);\n"
                    "  }\n"
                    "  return orig.call(this, a, b);\n"
                    "};\n",
                    "# editor-atomic-before-move",
                ),
                (
                    "atomic_rename_before_link",
                    "const fs = require('node:fs'); const path = require('node:path');\n"
                    "const origLink = fs.linkSync;\n"
                    "let fired = false;\n"
                    "fs.linkSync = function(a, b) {\n"
                    "  if (!fired && String(b).endsWith('manifest.yaml')) {\n"
                    "    fired = true;\n"
                    "    const ed = path.join(path.dirname(String(b)), '.editor-atomic-2.tmp');\n"
                    "    fs.writeFileSync(ed, 'entries: []\\n# editor-atomic-before-link\\n', 'utf8');\n"
                    "    fs.renameSync(ed, b);\n"
                    "  }\n"
                    "  return origLink.call(this, a, b);\n"
                    "};\n",
                    "# editor-atomic-before-link",
                ),
                (
                    "atomic_rename_after_link",
                    "const fs = require('node:fs'); const path = require('node:path');\n"
                    "const origLink = fs.linkSync;\n"
                    "let fired = false;\n"
                    "fs.linkSync = function(a, b) {\n"
                    "  const res = origLink.call(this, a, b);\n"
                    "  if (!fired && String(b).endsWith('manifest.yaml')) {\n"
                    "    fired = true;\n"
                    "    const ed = path.join(path.dirname(String(b)), '.editor-atomic-3.tmp');\n"
                    "    fs.writeFileSync(ed, 'entries: []\\n# editor-atomic-after-link\\n', 'utf8');\n"
                    "    fs.renameSync(ed, b);\n"
                    "  }\n"
                    "  return res;\n"
                    "};\n",
                    "# editor-atomic-after-link",
                ),
            ):
                biz_manifest.write_bytes(m_v1.encode("utf-8"))
                preload_race = root / f"inject-race-{mode_name}.cjs"
                preload_race.write_text(hook_js, encoding="utf-8")
                r_race = _run(["node", "--require", str(preload_race), str(scan), "--mark-adapted", "--target", str(repo)], repo)
                self.assertEqual(1, r_race.returncode, f"{mode_name}: {r_race.stdout}{r_race.stderr}")
                race_txt = biz_manifest.read_text(encoding="utf-8")
                self.assertIn(marker, race_txt, f"{mode_name}: 并发保存的新人工注释不得丢失")
                self.assertNotIn("adapted_for:", race_txt, f"{mode_name}: 检测到并发保存时不得写入 adapted_for")
                self.assertNotIn("reviewed_knowledge_digest:", race_txt, f"{mode_name}: 检测到并发保存时不得写入 reviewed_knowledge_digest")
                self.assertFalse(lock.exists(), f"{mode_name}: 并发中止后不得残留写锁")
                self.assertEqual([], [p.name for p in kdir.glob(".manifest.yaml.*")], f"{mode_name}: 不得残留临时/原像文件")

            # (c) 真实 preload 注入：fsync 后及 move→link 间隙强制 process.exit(99) → 原清单完好且零残件
            for crash_name, crash_js in (
                (
                    "after_fsync",
                    "const fs = require('node:fs');\n"
                    "const orig = fs.fsyncSync;\n"
                    "let fired = false;\n"
                    "fs.fsyncSync = function(fd) {\n"
                    "  const res = orig.call(this, fd);\n"
                    "  if (!fired) { fired = true; process.exit(99); }\n"
                    "  return res;\n"
                    "};\n",
                ),
                (
                    "between_move_and_link",
                    "const fs = require('node:fs');\n"
                    "const origLink = fs.linkSync;\n"
                    "let fired = false;\n"
                    "fs.linkSync = function(a, b) {\n"
                    "  if (!fired && String(b).endsWith('manifest.yaml')) { fired = true; process.exit(99); }\n"
                    "  return origLink.call(this, a, b);\n"
                    "};\n",
                ),
            ):
                biz_manifest.write_bytes(m_v1.encode("utf-8"))
                orig_bytes = biz_manifest.read_bytes()
                preload_crash = root / f"inject-crash-{crash_name}.cjs"
                preload_crash.write_text(crash_js, encoding="utf-8")
                r_crash = _run(["node", "--require", str(preload_crash), str(scan), "--mark-adapted", "--target", str(repo)], repo)
                self.assertEqual(99, r_crash.returncode, f"{crash_name}: {r_crash.stdout}{r_crash.stderr}")
                self.assertEqual(orig_bytes, biz_manifest.read_bytes(), f"{crash_name}: 崩溃后清单原件必须保持完整字节")
                self.assertFalse(lock.exists(), f"{crash_name}: 崩溃退出后不得残留写锁")
                self.assertEqual([], [p.name for p in kdir.glob(".manifest.yaml.*")], f"{crash_name}: 崩溃退出后不得残留临时/原像文件")

            # (d) R2：缺失或篡改宿主桥时 --mark-adapted 拒绝写游标且清单字节不变；恢复后正常写入
            opencode_bridge = repo / ".opencode" / "skill" / "story" / "SKILL.md"
            self.assertTrue(opencode_bridge.is_file(), "安装后应存在原生 opencode 宿主桥")
            saved_bridge = opencode_bridge.read_bytes()
            opencode_bridge.unlink()
            r_miss_bridge = _run(["node", str(scan), "--mark-adapted", "--target", str(repo)], repo)
            self.assertEqual(2, r_miss_bridge.returncode, r_miss_bridge.stdout + r_miss_bridge.stderr)
            self.assertEqual(orig_bytes, biz_manifest.read_bytes(), "缺宿主桥时不得写游标")
            opencode_bridge.write_text("# drifted-bridge\n", encoding="utf-8")
            r_drift_bridge = _run(["node", str(scan), "--mark-adapted", "--target", str(repo)], repo)
            self.assertEqual(2, r_drift_bridge.returncode, r_drift_bridge.stdout + r_drift_bridge.stderr)
            self.assertEqual(orig_bytes, biz_manifest.read_bytes(), "宿主桥过期/漂移时不得写游标")
            opencode_bridge.write_bytes(saved_bridge)
            r_ok_again = _run(["node", str(scan), "--mark-adapted", "--target", str(repo)], repo)
            self.assertEqual(0, r_ok_again.returncode, r_ok_again.stdout + r_ok_again.stderr)
            self.assertIn('adapted_for: "2.0.8"', biz_manifest.read_text(encoding="utf-8"))

            # 6) 本地报告缺席/旧摘要/当前 FAIL 与持久摘要的交互边界
            # (a) 删除本机临时报告 → --status 靠持久摘要仍判已适配；但 --mark-adapted 拒绝（持久摘要不替本机报告）
            local_rev.unlink()
            st_pers = json.loads(_run(["node", str(scan), "--status", "--target", str(repo)], repo).stdout)
            self.assertEqual("valid", st_pers["knowledge"]["review"]["status"])
            self.assertEqual("persisted", st_pers["knowledge"]["review"]["source"])
            self.assertTrue(st_pers["adaptation_complete"])
            self.assertEqual(2, _run(["node", str(scan), "--mark-adapted", "--target", str(repo)], repo).returncode)

            # (b) 本机残留属于已知旧摘要的报告 + 当前有有效持久证明 → --status 显式说明旧对象并按持久摘要判 valid；--mark-adapted 仍拒绝
            local_rev.write_text(self._make_review_md(empty_digest, []), encoding="utf-8")
            st_old = json.loads(_run(["node", str(scan), "--status", "--target", str(repo)], repo).stdout)
            self.assertEqual("valid", st_old["knowledge"]["review"]["status"])
            self.assertEqual("persisted", st_old["knowledge"]["review"]["source"])
            self.assertEqual("stale_old_object", st_old["knowledge"]["review"]["local_status"])
            self.assertEqual(2, _run(["node", str(scan), "--mark-adapted", "--target", str(repo)], repo).returncode)

            # (c) 本机报告针对当前摘要判 FAIL / blocking 或格式损坏 → 绝不被持久摘要遮盖
            local_rev.write_text(self._make_review_md(d1, st1["knowledge"]["files"], verdict="FAIL", blocking=["fact mismatch"]), encoding="utf-8")
            st_fail = json.loads(_run(["node", str(scan), "--status", "--target", str(repo)], repo).stdout)
            self.assertEqual("incomplete", st_fail["knowledge"]["review"]["status"])
            self.assertFalse(st_fail["adaptation_complete"])
            local_rev.write_text("# broken yaml\n", encoding="utf-8")
            st_bad = json.loads(_run(["node", str(scan), "--status", "--target", str(repo)], repo).stdout)
            self.assertEqual("invalid", st_bad["knowledge"]["review"]["status"])
            self.assertFalse(st_bad["adaptation_complete"])
            local_rev.unlink()

            # (d) 坏元字段（重复键 / 非法 adapted_for / 非法 reviewed_knowledge_digest / 已退出的 adapters）均被严格解析拒绝
            for bad_m in (
                m_v1 + 'adapted_for: "not-a-ver"\n',
                m_v1 + 'reviewed_knowledge_digest: "sha256:ZZZZ"\n',
                'adapters: stand-in\n' + m_v1,
                'adapters: custom\n' + m_v1,
                m_v1 + 'adapted_for: "2.0.8"\nadapted_for: "2.0.8"\n',
            ):
                biz_manifest.write_text(bad_m, encoding="utf-8")
                self.assertEqual(1, _run(["node", str(scan), "--status", "--target", str(repo)], repo).returncode, bad_m)
            biz_manifest.write_bytes(before_b)

            # 7) 写端提示词已对齐 S40 新落点且退出旧报告迁移描述
            skill_txt = (DEV_DEVOPS / "base" / "skills" / "story-adaptation" / "SKILL.md").read_text(encoding="utf-8")
            ref_txt = (DEV_DEVOPS / "base" / "skills" / "story-adaptation" / "reference" / "knowledge-review.md").read_text(encoding="utf-8")
            adapt_ref_txt = (DEV_DEVOPS / "base" / "skills" / "story-adaptation" / "reference" / "knowledge-adaptation.md").read_text(encoding="utf-8")
            self.assertIn("<ext>/devops/.adapt/knowledge-review.md", skill_txt)
            self.assertIn("<ext>/devops/.adapt/knowledge-review.md", ref_txt)
            self.assertIn("reviewed_knowledge_digest", skill_txt)
            self.assertIn("reviewed_knowledge_digest", adapt_ref_txt)
            self.assertNotIn("--migrate-report", skill_txt)
            self.assertNotIn("devops/adaptation.yaml", skill_txt)
            self.assertNotIn("<ext>/devops/knowledge-review.md", ref_txt)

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
            act = eval_k(f"K.activeKnowledge({json.dumps(str(root))}).facts.map(x => x.file)")
            self.assertEqual(0, act.returncode, act.stderr)
            self.assertEqual(["devops/knowledge/b.md", "devops/knowledge/a.md"], json.loads(act.stdout))

            for bad_yaml in (
                "entries:\n  - {path: a.md, enabled: true}\n  - {path: ./a.md, enabled: true}\n",
                "entries:\n  - {path: ../escape.md, enabled: true}\n",
                "entries: not-a-list\n",
            ):
                (kdir / "manifest.yaml").write_text(bad_yaml, encoding="utf-8")
                bad = eval_k(f"K.knowledgeRegistrations({json.dumps(str(root))})")
                self.assertNotEqual(0, bad.returncode, bad_yaml)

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
            r_init = _ext_run(repo, "init")
            self.assertEqual(0, r_init.returncode, r_init.stdout + r_init.stderr)
            r_inst = _ext_run(repo, "install", "--source", str(vendor_devops))
            self.assertEqual(0, r_inst.returncode, r_inst.stdout + r_inst.stderr)

            ext = repo / "doc" / "extensions"
            # 放入旧 knowledge/ + 无关 README.md
            shutil.copytree(DEMO_EXT / "knowledge", ext / "knowledge")
            (ext / "knowledge" / "README.md").write_text("# 非知识说明文档\n\n无 frontmatter。\n", encoding="utf-8")
            scan = ext / "devops" / "base" / "skills" / "story-adaptation" / "scripts" / "adapt-scan.mjs"

            # 2) 首次 --apply：只迁入合法知识（13 条），排除无关 README.md；不写 devops/adaptation.yaml
            r1 = _run(["node", str(scan), "--apply", "--target", str(repo)], repo)
            self.assertEqual(0, r1.returncode, r1.stdout + r1.stderr)
            biz_manifest = ext / "devops" / "knowledge" / "manifest.yaml"
            entries1 = yaml.safe_load(biz_manifest.read_text(encoding="utf-8"))["entries"]
            paths1 = [e["path"] for e in entries1]
            self.assertEqual(13, len(paths1), paths1)
            self.assertNotIn("README.md", paths1)
            self.assertFalse((ext / "devops" / "knowledge" / "README.md").exists())
            self.assertFalse((ext / "devops" / "adaptation.yaml").exists(), "S40 不得再写独立 devops/adaptation.yaml")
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

            # 5) 仅放 devops/adapters/scripts/{story.js,token.js}（宿主根无 adapters/）+ 本机临时报告 → --mark-adapted 原位写 devops/knowledge/manifest.yaml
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
            local_rev = ext / "devops" / ".adapt" / "knowledge-review.md"
            local_rev.parent.mkdir(parents=True, exist_ok=True)
            local_rev.write_text(self._make_review_md(k_digest, k_files, executor="controlled-cursor-standin"), encoding="utf-8")
            r_mark = _run(["node", str(scan), "--mark-adapted", "--target", str(repo)], repo)
            self.assertEqual(0, r_mark.returncode, r_mark.stdout + r_mark.stderr)
            self.assertFalse((ext / "devops" / "adaptation.yaml").exists(), "S40 不得写独立 devops/adaptation.yaml")
            self.assertFalse((ext / "adaptation.yaml").exists(), "--mark-adapted 不得写入宿主根 adaptation.yaml")
            km_doc = yaml.safe_load(biz_manifest.read_text(encoding="utf-8"))
            self.assertEqual("2.0.8", km_doc["adapted_for"])
            self.assertEqual(k_digest, km_doc["reviewed_knowledge_digest"])

            r_chk = _run(["node", str(scan), "--check", "--target", str(repo)], repo)
            self.assertEqual(0, r_chk.returncode, r_chk.stdout + r_chk.stderr)

            # 核 .gitignore 规则有效性：插件托管段忽略 devops/.adapt/knowledge-review.md
            self.assertEqual(0, _run(["git", "check-ignore", "-q", "--no-index", "doc/extensions/devops/.adapt/knowledge-review.md"], repo).returncode)

            # 6) 干净克隆普通 --status（无本机临时报告，凭持久摘要仍已适配）+ 下一次 extension.ts install 保留全部业务资产与游标
            _run(["git", "add", ".gitignore", "framework.config.json", "doc/module-catalog.yaml", "doc/usage.json", "doc/extensions"], repo)
            c_res = _run(["git", "commit", "-m", "s03 adapted snapshot"], repo)
            self.assertEqual(0, c_res.returncode, c_res.stdout + c_res.stderr)
            clone_dir = td_path / "clean-clone"
            cl_res = _run(["git", "clone", str(repo), str(clone_dir)], td_path)
            self.assertEqual(0, cl_res.returncode, cl_res.stdout + cl_res.stderr)
            _link_fw(clone_dir)
            self.assertFalse((clone_dir / "doc" / "extensions" / "devops" / ".adapt" / "knowledge-review.md").exists(), "临时独审报告不应入 Git")

            clone_scan = clone_dir / "doc" / "extensions" / "devops" / "base" / "skills" / "story-adaptation" / "scripts" / "adapt-scan.mjs"
            r_cl_st = _run(["node", str(clone_scan), "--status", "--target", str(clone_dir)], clone_dir)
            self.assertEqual(0, r_cl_st.returncode, r_cl_st.stdout + r_cl_st.stderr)
            cl_st = json.loads(r_cl_st.stdout)
            self.assertEqual("2.0.8", cl_st["target"]["adapted_for"])
            self.assertEqual(k_digest, cl_st["target"]["reviewed_knowledge_digest"])
            self.assertEqual("valid", cl_st["knowledge"]["review"]["status"])
            self.assertEqual("persisted", cl_st["knowledge"]["review"]["source"])
            self.assertTrue(cl_st["adaptation_complete"])
            self.assertEqual("present", cl_st["target"]["adapters"]["status"])
            self.assertFalse((clone_dir / "doc" / "extensions" / "devops" / ".adapt").exists(), "干净克隆只读 --status 不得创建 .adapt/")

            r_reinst = _ext_run(clone_dir, "install", "--source", str(vendor_devops))
            self.assertEqual(0, r_reinst.returncode, r_reinst.stdout + r_reinst.stderr)
            self.assertFalse((clone_dir / "doc" / "extensions" / "devops" / ".adapt").exists(), "干净克隆二次 install 不得创建 .adapt/")
            self.assertTrue((clone_dir / "doc" / "extensions" / "devops" / "knowledge" / "constraints" / "late-added.md").is_file())
            cl_km = yaml.safe_load((clone_dir / "doc" / "extensions" / "devops" / "knowledge" / "manifest.yaml").read_text(encoding="utf-8"))
            self.assertEqual("2.0.8", cl_km["adapted_for"])
            self.assertEqual(k_digest, cl_km["reviewed_knowledge_digest"])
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
            self.assertEqual(0, _ext_run(repo, "init").returncode)
            self.assertEqual(0, _ext_run(repo, "install", "--source", str(vendor_devops)).returncode)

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
        p = ext / "devops" / ".adapt" / "knowledge-review.md"
        p.parent.mkdir(parents=True, exist_ok=True)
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

            self.assertEqual(0, _ext_run(repo, "init").returncode)
            self.assertEqual(0, _ext_run(repo, "install", "--source", str(vendor_devops)).returncode)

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

            biz_manifest = ext / "devops" / "knowledge" / "manifest.yaml"
            manifest_bytes_0 = biz_manifest.read_bytes()
            rev_path = ext / "devops" / ".adapt" / "knowledge-review.md"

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
            self.assertEqual(review_bytes_0, rev_path.read_bytes())

            # 2) --status 保留原激活集独审 valid，同时明示 pending 与 adaptation_complete=False
            r_st = _run(["node", str(scan), "--status", "--target", str(repo)], repo)
            self.assertEqual(0, r_st.returncode, r_st.stdout + r_st.stderr)
            st_p = json.loads(r_st.stdout)
            self.assertEqual(["facts/review-pending.md"], st_p.get("pending_knowledge_registration"))
            self.assertFalse(st_p.get("adaptation_complete", True))
            self.assertEqual("PASS", st_p["knowledge"]["status"])
            self.assertEqual("valid", st_p["knowledge"]["review"]["status"])
            self.assertEqual(review_bytes_0, rev_path.read_bytes())

            # 3) --check 复用同一次只读判定，不得放行
            r_chk = _run(["node", str(scan), "--check", "--target", str(repo)], repo)
            self.assertEqual(1, r_chk.returncode, r_chk.stdout + r_chk.stderr)
            self.assertIn("facts/review-pending.md", r_chk.stderr)

            # 4) --mark-adapted 首次/旧游标（2.0.7）/同版均拒绝且业务清单原字节不变
            for extra_meta in ("", 'adapted_for: "2.0.7"\n', 'adapted_for: "2.0.8"\n'):
                prior = manifest_bytes_0 + extra_meta.encode("utf-8")
                biz_manifest.write_bytes(prior)
                r_mk = _run(["node", str(scan), "--mark-adapted", "--target", str(repo)], repo)
                self.assertEqual(2, r_mk.returncode, f"extra={extra_meta!r}: {r_mk.stdout}{r_mk.stderr}")
                self.assertIn("facts/review-pending.md", r_mk.stderr)
                self.assertEqual(prior, biz_manifest.read_bytes(), "存在待登记旧知识时业务清单字节不得变化")
                self.assertEqual(review_bytes_0, rev_path.read_bytes())

            # 5) 处置路径 A：在清单中显式停用（enabled: false）→ S40 登记集变化故摘要更新，需按新登记摘要重审后通过
            biz_manifest.write_text(
                manifest_bytes_0.decode("utf-8") + "  - {path: facts/review-pending.md, enabled: false}\n",
                encoding="utf-8",
            )
            self.assertEqual(0, _run(["node", str(scan), "--apply", "--target", str(repo)], repo).returncode)
            self.assertEqual(0, _run(["node", str(scan), "--check", "--target", str(repo)], repo).returncode)
            st_dis = json.loads(_run(["node", str(scan), "--status", "--target", str(repo)], repo).stdout)
            self.assertEqual("stale", st_dis["knowledge"]["review"]["status"], "S40 新增停用登记项后摘要变化，旧报告须失效")
            self.assertEqual(2, _run(["node", str(scan), "--mark-adapted", "--target", str(repo)], repo).returncode)
            self._write_valid_review(ext, st_dis["knowledge"]["digest"], st_dis["knowledge"]["files"])
            r_mk_dis = _run(["node", str(scan), "--mark-adapted", "--target", str(repo)], repo)
            self.assertEqual(0, r_mk_dis.returncode, r_mk_dis.stdout + r_mk_dis.stderr)
            dis_doc = yaml.safe_load(biz_manifest.read_text(encoding="utf-8"))
            self.assertEqual("2.0.8", dis_doc["adapted_for"])
            self.assertEqual(st_dis["knowledge"]["digest"], dis_doc["reviewed_knowledge_digest"])

            # 6) 处置路径 B：改为启用（enabled: true）→ 旧独审立刻失效（stale），mark 拒绝；按新集合重审后通过
            biz_manifest.write_text(
                manifest_bytes_0.decode("utf-8") + "  - {path: facts/review-pending.md, enabled: true}\n",
                encoding="utf-8",
            )
            st_en = json.loads(_run(["node", str(scan), "--status", "--target", str(repo)], repo).stdout)
            self.assertIsNone(st_en.get("pending_knowledge_registration"))
            self.assertEqual("stale", st_en["knowledge"]["review"]["status"])
            self.assertIn("devops/knowledge/facts/review-pending.md", st_en["knowledge"]["files"])
            self.assertEqual(2, _run(["node", str(scan), "--mark-adapted", "--target", str(repo)], repo).returncode)

            self._write_valid_review(ext, st_en["knowledge"]["digest"], st_en["knowledge"]["files"])
            self.assertEqual(0, _run(["node", str(scan), "--mark-adapted", "--target", str(repo)], repo).returncode)
            en_doc = yaml.safe_load(biz_manifest.read_text(encoding="utf-8"))
            self.assertEqual("2.0.8", en_doc["adapted_for"])
            self.assertEqual(st_en["knowledge"]["digest"], en_doc["reviewed_knowledge_digest"])

            # 7) 干净克隆复验：无本机临时报告仍由持久摘要判已适配（--mark-adapted 无本机报告拒绝，--status 放行）
            _run(["git", "add", ".gitignore", "doc/usage.json", "doc/extensions"], repo)
            self.assertEqual(0, _run(["git", "commit", "-m", "s34 adapted"], repo).returncode)
            clone = td_path / "clean-clone"
            self.assertEqual(0, _run(["git", "clone", str(repo), str(clone)], td_path).returncode)
            _link_fw(clone)
            self.assertFalse((clone / "doc" / "extensions" / "devops" / ".adapt" / "knowledge-review.md").exists())
            c_scan = clone / "doc" / "extensions" / "devops" / "base" / "skills" / "story-adaptation" / "scripts" / "adapt-scan.mjs"
            c_st = json.loads(_run(["node", str(c_scan), "--status", "--target", str(clone)], clone).stdout)
            self.assertEqual("2.0.8", c_st["target"]["adapted_for"])
            self.assertEqual(st_en["knowledge"]["digest"], c_st["target"]["reviewed_knowledge_digest"])
            self.assertEqual("valid", c_st["knowledge"]["review"]["status"])
            self.assertEqual("persisted", c_st["knowledge"]["review"]["source"])
            self.assertTrue(c_st["adaptation_complete"])
            self.assertIsNone(c_st.get("pending_knowledge_registration"))
            self.assertEqual(2, _run(["node", str(c_scan), "--mark-adapted", "--target", str(clone)], clone).returncode)

            c_kt = clone / "doc" / "extensions" / "devops" / "base" / "hooks" / "shared" / "knowledge-task.mjs"
            for aud in ("author", "reviewer"):
                r_kt = _run(["node", str(c_kt), "--project-root", str(clone), "--action", "discovery", "--audience", aud, "--blueprint", "BP-S34"], clone)
                self.assertEqual(0, r_kt.returncode, r_kt.stdout + r_kt.stderr)
                self.assertIn("S34_PENDING_FACT_MARKER", r_kt.stdout)
                self.assertIn("doc/extensions/devops/knowledge/facts/review-pending.md", r_kt.stdout)

            # 8) 组包期间与派发后改变：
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
            self.assertEqual("missing", st_after["knowledge"]["review"]["status"], "持久摘要失配且无新本机报告时须要求重审")
            self.assertFalse(st_after["adaptation_complete"])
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
