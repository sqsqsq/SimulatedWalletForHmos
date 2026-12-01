"""S10/S11/S42 端到端验证：外网 2.0 插件包边界、内网两轮导入保 adapters、固定 1.9.8 历史仓清理后原生升级与 2.x 续升、旧安装写选项退场。"""
from __future__ import annotations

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
import publish_to_demo as pub  # noqa: E402
import shared_state  # noqa: E402
from ext_workspace import DEV_SOURCE, link_framework  # noqa: E402

HARNESS = REPO_ROOT / "demo" / "framework" / "harness"
REG_TS = str(HARNESS / "node_modules" / "ts-node" / "register" / "transpile-only")
EXT_TS = str(HARNESS / "scripts" / "extension.ts")
LEGACY_198_REV = "6735fc79"


def _legacy_198_demo_archive() -> Path:
    """只读缓存固定历史提交 `6735fc79` 的 1.9.8 demo 树（不含 framework/），由用例复制到隔离临时根。"""
    key = shared_state.digest("legacy-198-demo-v1", LEGACY_198_REV)

    def build(work: Path) -> None:
        work.mkdir(parents=True, exist_ok=True)
        arc = subprocess.run(
            ["git", "-C", str(REPO_ROOT), "archive", LEGACY_198_REV, "--", "demo"],
            check=True, capture_output=True,
        )
        with tarfile.open(fileobj=io.BytesIO(arc.stdout), mode="r:*") as tf:
            for m in tf.getmembers():
                if not m.name.startswith("demo/"):
                    continue
                rel = m.name[len("demo/"):]
                if not rel or rel == "framework" or rel.startswith("framework/"):
                    continue
                dst = work / rel
                if m.isdir():
                    dst.mkdir(parents=True, exist_ok=True)
                elif m.isfile():
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    dst.write_bytes(tf.extractfile(m).read())

    return shared_state.shared_tree("legacy-demo-6735fc79", key, build)


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run_clean(cmd: list[str], cwd: Path) -> subprocess.CompletedProcess:
    env = {k: v for k, v in os.environ.items() if k != "NODE_OPTIONS"}
    return subprocess.run(cmd, cwd=str(cwd), capture_output=True, text=True,
                          encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL, env=env)


def init_commit(repo_root: Path) -> None:
    run_clean(["git", "init", "-q"], repo_root)
    exclude = repo_root / ".git" / "info" / "exclude"
    exclude.parent.mkdir(parents=True, exist_ok=True)
    exclude.write_text("/framework/\n", encoding="utf-8")
    run_clean(["git", "config", "user.email", "t@example.com"], repo_root)
    run_clean(["git", "config", "user.name", "Test"], repo_root)
    run_clean(["git", "add", "-A"], repo_root)
    run_clean(["git", "commit", "-q", "-m", "baseline"], repo_root)


def make_consumer(root: Path, project_name: str, adapters: list[str]) -> None:
    root.mkdir(parents=True, exist_ok=True)
    cfg = {
        "schema_version": "2.0",
        "project_name": project_name,
        "profile": "hmos-app",
        "project_profile": {"name": "hmos-app"},
        "workflow": "full",
        "materialized_adapters": adapters,
        "paths": {"extension_dir": "doc/extensions", "features_dir": "doc/features"},
    }
    (root / "framework.config.json").write_text(json.dumps(cfg, indent=2) + "\n", encoding="utf-8")
    link_framework(root)


class S10DistributionAndFrameworkContractTests(unittest.TestCase):
    """外网 2.0 插件包边界、内网两轮导入保 adapters、正式 Framework 加载与六阶段前置知识绑定。"""

    def setUp(self) -> None:
        if shutil.which("node") is None or shutil.which("git") is None:
            self.skipTest("需要 node 与 git")
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)

    def test_external_base_package_excludes_demo_knowledge_and_standin_adapters(self) -> None:
        packed_root = self.root / "external-release"
        files = pub.pack_external_base(DEV_SOURCE, packed_root)
        self.assertIn("manifest.yaml", files)
        self.assertFalse(any(f.endswith(".gitignore") for f in files), "已退出的 .gitignore 漏进外网包")
        self.assertFalse(any("examples/" in f or f.endswith("/examples") for f in files), "已退出的 examples/ 漏进外网包")
        self.assertFalse(any(f.startswith(("knowledge/", "base/knowledge/", "devops/knowledge/")) for f in files), "demo 知识漏进外网包")
        self.assertFalse(any("adapters/" in f for f in files), "替身 adapters 漏进外网包")
        self.assertFalse((DEV_SOURCE / "manifest.yaml").exists(), "旧顶层 extensions/manifest.yaml 应已退出")
        self.assertFalse((DEV_SOURCE / "knowledge").exists(), "旧顶层 extensions/knowledge 应已迁至 test/fixtures")
        self.assertFalse((DEV_SOURCE / "hooks").exists(), "旧顶层 extensions/hooks 应已退出")

    def test_pack_rejects_reintroduced_examples_or_base_gitignore_or_legacy_manifest(self) -> None:
        for bad_name in ("examples/draft.md", ".gitignore", "package-manifest.yaml"):
            with self.subTest(bad=bad_name):
                src = self.root / f"bad-{bad_name.replace('/', '_')}"
                shutil.copytree(DEV_SOURCE, src, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
                f = src / "devops" / "base" / bad_name
                f.parent.mkdir(parents=True, exist_ok=True)
                f.write_text("bad\n", encoding="utf-8")
                with self.assertRaises(pub.InputError):
                    pub.pack_external_base(src, self.root / f"out-{bad_name.replace('/', '_')}")

    def test_two_round_intranet_import_preserves_adapters_and_business_install_uses_same_release(self) -> None:
        intranet = self.root / "intranet-release"
        adapters = intranet / "adapters" / "scripts"
        adapters.mkdir(parents=True)
        (adapters / "story.js").write_text("// intranet story adapter v1\nmodule.exports = { ok: true };\n", encoding="utf-8")
        (adapters / "token.js").write_text("// intranet token adapter v1\nconsole.log('tok');\n", encoding="utf-8")
        before_sha = {name: sha256_file(adapters / name) for name in ("story.js", "token.js")}

        for round_no in (1, 2):
            pub.pack_external_base(DEV_SOURCE, intranet)
            after_sha = {name: sha256_file(adapters / name) for name in ("story.js", "token.js")}
            self.assertEqual(before_sha, after_sha, f"第 {round_no} 轮内网导入改写了 adapters")

        biz = self.root / "biz-app"
        make_consumer(biz, "BizApp", ["codex", "claude"])
        init_commit(biz)
        r_inst = run_clean(["node", "-r", REG_TS, EXT_TS, "install", "--project-root", str(biz),
                            "--source", str(intranet)], HARNESS)
        self.assertEqual(0, r_inst.returncode, r_inst.stdout + r_inst.stderr)
        shutil.copytree(intranet / "adapters", biz / "doc/extensions/devops/adapters", dirs_exist_ok=True)
        scan = biz / "doc/extensions/devops/base/skills/story-adaptation/scripts/adapt-scan.mjs"
        p_apply = run_clean(["node", str(scan), "--apply"], biz)
        self.assertEqual(0, p_apply.returncode, p_apply.stdout + p_apply.stderr)
        for name in ("story.js", "token.js"):
            self.assertEqual(before_sha[name], sha256_file(biz / "doc/extensions/devops/adapters/scripts" / name))

    def test_formal_framework_loads_plugin_and_delivers_feature_stage_tasks(self) -> None:
        consumer = self.root / "formal-consumer"
        make_consumer(consumer, "FormalApp", ["codex"])
        res = pub.install_extension(DEV_SOURCE, consumer)
        self.assertEqual("installed", res.status, res.problems)

        probe = (
            "const [root] = process.argv.slice(1);"
            "const path = require('node:path');"
            "const { createRequire } = require('node:module');"
            "const fw = path.join(root, 'framework');"
            "const req = createRequire(path.join(fw, 'harness', 'package.json'));"
            "req('ts-node').register({ project: path.join(fw, 'harness', 'tsconfig.json'), transpileOnly: true });"
            "const { loadInstanceExtensions } = req('./extension-loader.ts');"
            "const bundle = loadInstanceExtensions(root, 'doc/extensions', { frameworkRoot: fw });"
            "const binds = bundle.bindings ?? [];"
            "const phaseRefs = Object.fromEntries(['spec', 'plan', 'coding', 'review', 'ut', 'testing'].map("
            "  ph => [ph, binds.filter(b => b.at === 'feature.before_phase_work@1' && b.phase === ph).map(b => b.ref)]"
            "));"
            "process.stdout.write(JSON.stringify({ errors: bundle.errors, overlays: Object.keys(bundle.phaseRuleOverlayPaths).sort(), phaseRefs }));"
        )
        proc = run_clean(["node", "-e", probe, str(consumer)], consumer)
        self.assertEqual(0, proc.returncode, proc.stderr)
        data = json.loads(proc.stdout)
        self.assertEqual([], data["errors"], f"正式 Framework 拒绝了 2.0 插件：{data['errors']}")
        self.assertEqual(["coding", "plan", "review", "spec", "testing", "ut"], data["overlays"])
        for phase in ("spec", "plan", "coding", "review", "ut", "testing"):
            self.assertIn("base/skills/story-knowledge/SKILL.md", data["phaseRefs"][phase], f"{phase} 未收到前置知识入口")


class S42LegacyCleanupNativeInstallAndRetiredFlagsTests(unittest.TestCase):
    """S42：固定 1.9.8 旧仓人工清理旧机制 → 原生安装 2.0 → 13 份知识迁入与延迟扫描 → 2.x 同源升级；已退休写选项零写拒收。"""

    def setUp(self) -> None:
        if shutil.which("node") is None or shutil.which("git") is None:
            self.skipTest("需要 node 与 git")
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)

    def test_real_198_legacy_cleanup_native_install_adapt_deferred_scan_and_2x_upgrade(self) -> None:
        # 1) 从固定历史提交 6735fc79 取得真实 1.9.8 旧 demo，先记录旧知识与旧桥身份
        repo = self.root / "legacy-198"
        shutil.copytree(_legacy_198_demo_archive(), repo)
        link_framework(repo)
        ext = repo / "doc" / "extensions"
        legacy_knowledge = sorted(p.relative_to(ext / "knowledge").as_posix()
                                  for p in (ext / "knowledge").rglob("*.md"))
        self.assertGreaterEqual(len(legacy_knowledge), 10)
        cfg = json.loads((repo / "framework.config.json").read_text(encoding="utf-8"))
        cfg["materialized_adapters"] = ["opencode", "claude"]
        (repo / "framework.config.json").write_text(json.dumps(cfg, indent=2) + "\n", encoding="utf-8")
        # 构造模拟目标自有对接脚本（放在 devops/adapters/scripts/，验证全程保留）
        biz_adapters = ext / "devops" / "adapters" / "scripts"
        biz_adapters.mkdir(parents=True, exist_ok=True)
        (biz_adapters / "story.js").write_text("// real biz story adapter\n", encoding="utf-8")
        (biz_adapters / "token.js").write_text("// real biz token adapter\n", encoding="utf-8")
        ad_sha = {n: sha256_file(biz_adapters / n) for n in ("story.js", "token.js")}
        init_commit(repo)

        # 2) 按 2.0 升级指南人工暂存旧 knowledge/ 与自有 adapters/，清理旧 1.x 扩展目录与旧桥，再原生 init + install，随后放回旧 knowledge/ 与自有 adapters/ 进 adapt
        saved_k = self.root / "saved-knowledge"
        saved_ad = self.root / "saved-adapters"
        shutil.copytree(ext / "knowledge", saved_k)
        shutil.copytree(biz_adapters, saved_ad)
        shutil.rmtree(ext)
        for old_bridge in (repo / ".opencode/skill/story/SKILL.md", repo / ".claude/commands/story.md"):
            if old_bridge.is_file():
                old_bridge.unlink()
        run_clean(["git", "add", "-A"], repo)
        run_clean(["git", "commit", "-q", "-m", "manual legacy cleanup"], repo)

        # 3) 原生 extension.ts init + install（2.0.8），再放回旧 knowledge/ 与自有 adapters/ 后跑 --apply 迁入
        r_init = run_clean(["node", "-r", REG_TS, EXT_TS, "init", "--project-root", str(repo)], HARNESS)
        self.assertEqual(0, r_init.returncode, r_init.stdout + r_init.stderr)
        vendor = self.root / "vendor" / "devops"
        pub.pack_external_base(DEV_SOURCE, vendor)
        r_inst = run_clean(["node", "-r", REG_TS, EXT_TS, "install", "--project-root", str(repo),
                            "--source", str(vendor)], HARNESS)
        self.assertEqual(0, r_inst.returncode, r_inst.stdout + r_inst.stderr)
        shutil.copytree(saved_k, ext / "knowledge")
        shutil.copytree(saved_ad, biz_adapters, dirs_exist_ok=True)
        self.assertIn("doc/extensions/devops/base/skills/story/SKILL.md",
                      (repo / ".opencode/skill/story/SKILL.md").read_text(encoding="utf-8"))

        scan = ext / "devops/base/skills/story-adaptation/scripts/adapt-scan.mjs"
        r_apply = run_clean(["node", str(scan), "--apply", "--target", str(repo)], repo)
        self.assertEqual(0, r_apply.returncode, r_apply.stdout + r_apply.stderr)
        biz_mf = ext / "devops/knowledge/manifest.yaml"
        entries = yaml.safe_load(biz_mf.read_text(encoding="utf-8"))["entries"]
        self.assertEqual(sorted(legacy_knowledge), sorted(e["path"] for e in entries))
        for n, h in ad_sha.items():
            self.assertEqual(h, sha256_file(biz_adapters / n))

        # 4) S42 延后目录扫描：已有清单时，目录内未登记的孤立坏 frontmatter 文件不触发全目录分类；外层新增合法旧知识仍报 pending_knowledge_registration
        stray_unreg = ext / "devops/knowledge/unregistered-draft.md"
        stray_unreg.write_text("---\nkind: facts\nform: invalid_form\n---\nbroken\n", encoding="utf-8")
        st_clean = run_clean(["node", str(scan), "--status", "--target", str(repo)], repo)
        self.assertEqual(0, st_clean.returncode, st_clean.stdout + st_clean.stderr)
        st_doc = json.loads(st_clean.stdout)
        self.assertFalse(st_doc["adaptation_complete"])
        self.assertNotIn("knowledge_migration_conflicts", st_doc)
        stray_unreg.unlink()

        (ext / "knowledge/facts/new-legacy-s42.md").write_text(
            "---\nname: S42New\nkind: facts\nform: facets\napplies_when: S42 待登记检测\n---\n\n## 面一\n\n内容。\n",
            encoding="utf-8",
        )
        st_pend = json.loads(run_clean(["node", str(scan), "--status", "--target", str(repo)], repo).stdout)
        self.assertIn("facts/new-legacy-s42.md", st_pend.get("pending_knowledge_registration") or [])
        self.assertFalse(st_pend["adaptation_complete"])
        self.assertTrue(any(r.startswith("pending_knowledge_registration:") for r in st_pend.get("pending_reasons") or []))

        # 5) 同一来源 2.0.8 → 2.0.9 原生续升：业务知识清单与对接脚本逐字节保留
        mf_before = biz_mf.read_bytes()
        v_mf = vendor / "manifest.yaml"
        v_mf.write_text(v_mf.read_text(encoding="utf-8").replace('version: "2.0.8"', 'version: "2.0.9"', 1), encoding="utf-8")
        r_up = run_clean(["node", "-r", REG_TS, EXT_TS, "install", "--project-root", str(repo),
                          "--source", str(vendor)], HARNESS)
        self.assertEqual(0, r_up.returncode, r_up.stdout + r_up.stderr)
        self.assertEqual(mf_before, biz_mf.read_bytes())
        for n, h in ad_sha.items():
            self.assertEqual(h, sha256_file(biz_adapters / n))

        # 6) 已退休写选项（--prepare-init / --check-base / --source-base / --package）均在写入前返回 2 且目标零写
        for retired in ("--prepare-init", "--check-base", "--source-base", "--package"):
            extra = [str(vendor)] if retired in ("--source-base", "--package") else []
            p_ret = run_clean(["node", str(scan), retired, *extra, "--target", str(repo)], repo)
            self.assertEqual(2, p_ret.returncode, f"{retired}: {p_ret.stdout}{p_ret.stderr}")
            self.assertIn("已退出", p_ret.stderr)
        self.assertEqual(mf_before, biz_mf.read_bytes())
