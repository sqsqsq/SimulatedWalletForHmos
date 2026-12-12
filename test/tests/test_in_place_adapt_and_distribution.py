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
TS_NODE_PKG = str(HARNESS / "node_modules" / "ts-node")
HARNESS_TSCONFIG = str(HARNESS / "tsconfig.json")
EXT_TS = str(HARNESS / "scripts" / "extension.ts")
LEGACY_198_REV = "6735fc79"

_EXT_TS_RUNNER = (
    "import { createRequire } from 'node:module';"
    "const [tsn, tsconfig, ext, ...rest] = process.argv.slice(1);"
    "const req = createRequire(ext);"
    "if (globalThis.__extTsRegistered !== tsconfig || globalThis.__extTsHandler !== req.extensions['.ts']) {"
    "  req(tsn).register({ project: tsconfig, transpileOnly: true });"
    "  globalThis.__extTsRegistered = tsconfig;"
    "  globalThis.__extTsHandler = req.extensions['.ts'];"
    "}"
    "const M = req('node:module');"
    "const resolved = req.resolve(ext);"
    "delete M._cache[resolved];"
    "process.argv = process._eval !== undefined ? [process.execPath, ...rest] : [process.execPath, resolved, ...rest];"
    "M._load(resolved, null, true);"
)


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
    import time  # noqa: PLC0415
    env = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE")}
    is_ext_ts = len(cmd) >= 4 and cmd[:3] == ["node", "-r", REG_TS] and cmd[3] == EXT_TS
    actual_cmd = (
        ["node", "--input-type=module", "-e", _EXT_TS_RUNNER, "--", TS_NODE_PKG, HARNESS_TSCONFIG, EXT_TS, *cmd[4:]]
        if is_ext_ts else cmd
    )
    run_kwargs: dict = {
        "cwd": str(cwd),
        "capture_output": True,
        "text": True,
        "encoding": "utf-8",
        "errors": "replace",
        "env": env,
    }
    if not actual_cmd or Path(actual_cmd[0]).name.lower() not in ("node", "node.exe"):
        run_kwargs["stdin"] = subprocess.DEVNULL
    proc = subprocess.run(actual_cmd, **run_kwargs)
    # Windows 并发测试下偶发 .manifest-upgrades/.incomplete-* 目录瞬时 rename EPERM；仅对该 OS 瞬时错误重试，仍核最终退出码与业务资产
    if os.name == "nt" and is_ext_ts:
        for _ in range(3):
            out_err = (proc.stdout or "") + (proc.stderr or "")
            if proc.returncode == 0 or "EPERM: operation not permitted, rename" not in out_err:
                break
            time.sleep(0.4)
            proc = subprocess.run(actual_cmd, **run_kwargs)
    return proc


def init_commit(repo_root: Path) -> None:
    run_clean(["git", "init", "-q"], repo_root)
    exclude = repo_root / ".git" / "info" / "exclude"
    exclude.parent.mkdir(parents=True, exist_ok=True)
    exclude.write_text("/framework/\n", encoding="utf-8")
    run_clean(["git", "add", "-A"], repo_root)
    run_clean(["git", "-c", "user.email=t@example.com", "-c", "user.name=Test", "commit", "-q", "-m", "baseline"], repo_root)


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

    def test_two_round_intranet_import_preserves_adapters_and_business_install_uses_same_release(self) -> None:
        import re  # noqa: PLC0415

        def tree(base: Path) -> dict[str, str]:
            return {p.relative_to(base).as_posix(): sha256_file(p) for p in sorted(base.rglob("*")) if p.is_file()}

        intranet = self.root / "intranet-release"
        # 内网发行目录只有 base 与 adapters：adapters 是内网自己的环境对接，取 demo 自持的那一套真实脚本（含内部依赖模块）
        shutil.copytree(REPO_ROOT / "demo" / "doc" / "extensions" / "devops" / "adapters", intranet / "adapters")
        adapters = intranet / "adapters" / "scripts"
        before_sha = tree(intranet / "adapters")
        # 对接入口实际 require 的内部依赖闭包：从真实脚本里读出来，不手写清单
        closure, pending = {"story.js", "token.js"}, ["story.js", "token.js"]
        while pending:
            name = pending.pop()
            for dep in re.findall(r"require\('\./([A-Za-z0-9_-]+)'\)", (adapters / name).read_text(encoding="utf-8")):
                if f"{dep}.js" not in closure:
                    closure.add(f"{dep}.js")
                    pending.append(f"{dep}.js")
        self.assertTrue({"fetch.js", "mcp.js", "dirs.js"} <= closure, closure)

        biz = self.root / "biz-app"
        make_consumer(biz, "BizApp", ["codex", "claude"])
        init_commit(biz)
        biz_devops = biz / "doc" / "extensions" / "devops"
        biz_mf = biz_devops / "knowledge" / "manifest.yaml"
        entries_round1: list[str] = []
        for round_no in (1, 2):
            files = pub.pack_external_base(DEV_SOURCE, intranet)
            if round_no == 1:
                self.assertIn("manifest.yaml", files)
                self.assertFalse(any(f.endswith(".gitignore") for f in files), "已退出的 .gitignore 漏进外网包")
                self.assertFalse(any("examples/" in f or f.endswith("/examples") for f in files), "已退出的 examples/ 漏进外网包")
                self.assertFalse(any(f.startswith(("knowledge/", "base/knowledge/", "devops/knowledge/")) for f in files), "demo 知识漏进外网包")
                self.assertFalse(any("adapters/" in f for f in files), "替身 adapters 漏进外网包")
                self.assertFalse((DEV_SOURCE / "manifest.yaml").exists(), "旧顶层 extensions/manifest.yaml 应已退出")
                self.assertFalse((DEV_SOURCE / "knowledge").exists(), "旧顶层 extensions/knowledge 应已迁至 test/fixtures")
                self.assertFalse((DEV_SOURCE / "hooks").exists(), "旧顶层 extensions/hooks 应已退出")
            self.assertEqual(before_sha, tree(intranet / "adapters"), f"第 {round_no} 轮内网导入改写了 adapters")

            # 业务机接收同一内网发行：装到的插件树与发行件逐文件同字节，adapters 是内网原字节
            r_inst = run_clean(["node", "-r", REG_TS, EXT_TS, "install", "--project-root", str(biz),
                                "--source", str(intranet)], HARNESS)
            self.assertEqual(0, r_inst.returncode, r_inst.stdout + r_inst.stderr)
            self.assertEqual(sorted(files), sorted(["manifest.yaml", *(f"base/{rel}" for rel in tree(biz_devops / "base"))]),
                             "业务机装的不是内网这一版发行件")
            for rel in files:
                self.assertEqual((intranet / rel).read_bytes(), (biz_devops / rel).read_bytes(), rel)
            self.assertEqual(before_sha, tree(biz_devops / "adapters"), f"第 {round_no} 轮业务安装后的 adapters 不是内网原字节")
            if round_no == 1:
                # 业务工程保留自己的知识与适配状态：取 demo 自持的那一套真实知识与业务清单
                shutil.copytree(REPO_ROOT / "demo" / "doc" / "extensions" / "devops" / "knowledge", biz_devops / "knowledge")
                entries_round1 = [e["path"] for e in yaml.safe_load(biz_mf.read_text(encoding="utf-8"))["entries"]]
            mf_before = biz_mf.read_bytes()
            scan = biz_devops / "base/skills/story-adaptation/scripts/adapt-scan.mjs"
            p_apply = run_clean(["node", str(scan), "--apply"], biz)
            self.assertEqual(0, p_apply.returncode, p_apply.stdout + p_apply.stderr)
            self.assertEqual(mf_before, biz_mf.read_bytes(), f"第 {round_no} 轮 --apply 改写了业务知识清单")
            self.assertEqual(entries_round1, [e["path"] for e in yaml.safe_load(biz_mf.read_text(encoding="utf-8"))["entries"]],
                             f"第 {round_no} 轮业务清单不再是上一轮的目标条目")
        host = yaml.safe_load((biz / "doc" / "extensions" / "manifest.yaml").read_text(encoding="utf-8"))
        self.assertEqual(intranet.resolve(), Path(host["plugins"]["devops"]["source"]).resolve())

        # 业务知识清单只登记目标自己的条目；业务安装树里没有 stand-in
        st = json.loads(run_clean(["node", str(scan), "--status"], biz).stdout)
        self.assertEqual(("doc/extensions/devops/adapters/scripts", True, True, "present"),
                         (st["target"]["adapters"]["dir"], st["target"]["adapters"]["story"], st["target"]["adapters"]["token"],
                          st["target"]["adapters"]["status"]))
        self.assertNotIn("standIn", st["target"]["adapters"])
        self.assertEqual([f"devops/knowledge/{p}" for p in entries_round1], st["knowledge"]["files"])
        self.assertTrue(all((biz_devops / "knowledge" / p).is_file() for p in entries_round1))
        self.assertIsNone(st.get("pending_knowledge_registration"))
        self.assertNotIn("knowledge_migration_conflicts", st)
        self.assertFalse((biz_devops / "base" / "adapters").exists(), "通用包把对接替身装进业务仓了")
        self.assertFalse((biz_devops / "base" / "knowledge").exists(), "通用包把知识样例装进业务仓了")
        self.assertFalse(any("adapters/" in rel for rel in tree(biz_devops / "base")))
        self.assertTrue((biz_devops / "base" / "skills" / "story" / "scripts" / "core").is_dir())
        plugin_text = (biz_devops / "manifest.yaml").read_text(encoding="utf-8")
        self.assertNotIn("adapters:", plugin_text)
        self.assertNotIn("adapted_for:", plugin_text)
        self.assertFalse((biz_devops / "adaptation.yaml").exists())
        self.assertFalse((biz / "doc" / "extensions" / "adaptation.yaml").exists())
        p_check = run_clean(["node", str(scan), "--check"], biz)
        self.assertEqual(0, p_check.returncode, p_check.stdout + p_check.stderr)

        # 最终消费者实际运行：业务树里的对接入口与其依赖闭包真的能加载，且仍是内网原字节
        biz_scripts = biz_devops / "adapters" / "scripts"
        p_tok = run_clean(["node", str(biz_scripts / "token.js")], biz)
        self.assertEqual(0, p_tok.returncode, p_tok.stdout + p_tok.stderr)
        mcp_token = p_tok.stdout.strip()
        self.assertTrue(mcp_token)
        p_local = run_clean(["node", str(biz_scripts / "story.js"), "fetch", "ISSUE-1", mcp_token, "--project-root", str(biz)], biz)
        self.assertNotEqual(0, p_local.returncode)
        self.assertIn("本地需求", p_local.stderr)
        self.assertEqual(before_sha, tree(biz_devops / "adapters"))

        # 坏件对照：带样例、运行态文件、旧 1.x 清单、替身对接或知识样例的发行源在写目标前被拒，内网发行目录不动
        intranet_before = tree(intranet)
        bad_src = self.root / "bad-pack-src"
        shutil.copytree(DEV_SOURCE, bad_src, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        rejected = {}
        for bad_name in ("examples/draft.md", ".gitignore", "package-manifest.yaml", "adapters/scripts/story.js", "knowledge/sample.md"):
            f = bad_src / "devops" / "base" / bad_name
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text("bad\n", encoding="utf-8")
            out = self.root / f"out-{bad_name.replace('/', '_')}"
            try:
                pub.pack_external_base(bad_src, out)
                rejected[bad_name] = "accepted"
            except pub.InputError:
                rejected[bad_name] = "rejected" if not out.exists() else "rejected_but_wrote"
            finally:
                f.unlink(missing_ok=True)
        self.assertEqual({name: "rejected" for name in rejected}, rejected)
        self.assertEqual(intranet_before, tree(intranet), "被拒的发行源改动了内网发行目录")

class _S42LegacyCleanupBase(unittest.TestCase):
    """S42/S45 共用初始化：node/git 检查与临时工作区。"""

    def setUp(self) -> None:
        if shutil.which("node") is None or shutil.which("git") is None:
            self.skipTest("需要 node 与 git")
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)


class S42LegacyCleanupNativeInstallAndRetiredFlagsTests(_S42LegacyCleanupBase):
    """S42：固定 1.9.8 旧仓人工清理旧机制 → 原生安装 2.0 → 13 份知识迁入与延迟扫描 → 2.x 同源升级；已退休写选项零写拒收。"""

    def test_real_198_legacy_cleanup_native_install_adapt_deferred_scan_and_2x_upgrade(self) -> None:
        # 1) 从固定历史提交 6735fc79 取得真实 1.9.8 旧 demo，先记录旧知识与旧桥身份
        repo = self.root / "legacy-198"
        shutil.copytree(_legacy_198_demo_archive(), repo)
        link_framework(repo)
        ext = repo / "doc" / "extensions"
        legacy_knowledge = sorted(p.relative_to(ext / "knowledge").as_posix()
                                  for p in (ext / "knowledge").rglob("*.md"))
        legacy_knowledge_sha = {rel: sha256_file(ext / "knowledge" / rel) for rel in legacy_knowledge}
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
        run_clean(["git", "-c", "user.email=t@example.com", "-c", "user.name=Test", "commit", "-q", "-m", "manual legacy cleanup"], repo)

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
        for rel, orig_sha in legacy_knowledge_sha.items():
            migrated = ext / "devops/knowledge" / rel
            self.assertTrue(migrated.is_file(), f"旧知识未迁入：{rel}")
            self.assertEqual(orig_sha, sha256_file(migrated), f"旧知识迁入后正文字节被改写：{rel}")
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

        # 5) 同一来源原生续升至 2.0.9：业务知识清单与对接脚本逐字节保留
        import re as _re
        mf_before = biz_mf.read_bytes()
        v_mf = vendor / "manifest.yaml"
        v_mf.write_text(_re.sub(r'^version:\s*".*"$', 'version: "2.0.9"', v_mf.read_text(encoding="utf-8"), count=1, flags=_re.M),
                        encoding="utf-8")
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


class S45RcPromotionAndReviewReuseTests(_S42LegacyCleanupBase):
    @staticmethod
    def _setup_rc1_repo(root: Path, name: str) -> tuple[Path, Path, Path]:
        import re as _re
        repo = root / name
        repo.mkdir()
        link_framework(repo)
        (repo / "framework.config.json").write_text(json.dumps({
            "schema_version": "2.0", "project_name": "S45RcProbe", "profile": "hmos-app", "workflow": "full",
            "project_profile": {"name": "hmos-app"},
            "materialized_adapters": ["opencode"],
            "paths": {"extension_dir": "doc/extensions", "features_dir": "doc/features"},
        }, indent=2) + "\n", encoding="utf-8")
        (repo / ".gitignore").write_text(
            "doc/features/**/AR/story-src/drafts/\ndoc/features/**/.usage-input.json\ndoc/features/.usage-stats/\n"
            "doc/features/.usage-state.json*\n/doc/usage.json.lock\n/doc/.usage.json.*.tmp\n",
            encoding="utf-8",
        )
        init_commit(repo)
        vendor = repo / ".extension-install" / "devops"
        pub.pack_external_base(DEV_SOURCE, vendor)
        v_mf = vendor / "manifest.yaml"
        v_mf.write_text(_re.sub(r'^version:\s*".*"$', 'version: "2.0.8-rc.1"', v_mf.read_text(encoding="utf-8"), count=1, flags=_re.M),
                        encoding="utf-8")
        r_inst1 = run_clean(["node", "-r", REG_TS, EXT_TS, "install", "--project-root", str(repo),
                             "--source", str(vendor)], HARNESS)
        if r_inst1.returncode != 0:
            raise AssertionError(r_inst1.stdout + r_inst1.stderr)
        return repo, vendor, v_mf

    def test_s45_rc_evolution_upper_bound_and_promotion(self) -> None:
        """S45：演进标题严格定位、未来主题上界过滤、相邻 RC 升级、仅改 version 转正复用本机报告及 R1 缺报告拒绝。"""
        import re as _re
        repo, vendor, v_mf = self._setup_rc1_repo(self.root, "s45-rc-promo")

        # 4) 放入业务知识与对接，显式 --apply + 独审 + --mark-adapted，核 adapted_for=2.0.8-rc.1 与读回
        ext = repo / "doc/extensions"
        shutil.copytree(REPO_ROOT / "demo/doc/extensions/devops/knowledge", ext / "devops/knowledge", dirs_exist_ok=True)
        shutil.copytree(REPO_ROOT / "demo/doc/extensions/devops/adapters", ext / "devops/adapters", dirs_exist_ok=True)
        biz_mf = ext / "devops/knowledge/manifest.yaml"
        biz_doc = yaml.safe_load(biz_mf.read_text(encoding="utf-8"))
        biz_doc.pop("adapted_for", None)
        biz_doc.pop("reviewed_knowledge_digest", None)
        biz_mf.write_text(yaml.safe_dump(biz_doc, allow_unicode=True, sort_keys=False), encoding="utf-8")

        scan = ext / "devops/base/skills/story-adaptation/scripts/adapt-scan.mjs"
        self.assertEqual(0, run_clean(["node", str(scan), "--apply", "--target", str(repo)], repo).returncode)

        def write_valid_review() -> str:
            st = json.loads(run_clean(["node", str(scan), "--status", "--target", str(repo)], repo).stdout)
            k = st["knowledge"]
            dims = "".join(f"      {d}: {{verdict: PASS, evidence: ok}}\n"
                           for d in ("granularity", "fact_use", "duplication", "coding_boundary"))
            rows = "".join(f"    - path: {f}\n{dims}" for f in k["files"])
            rev = ext / "devops/.adapt/knowledge-review.md"
            rev.parent.mkdir(parents=True, exist_ok=True)
            rev.write_text(f"# 独审\n\n```yaml\nknowledge_review:\n  digest: \"{k['digest']}\"\n  executor: s45-test\n  files:\n{rows}  blocking: []\n  unreviewed: []\n```\n", encoding="utf-8")
            return k["digest"]

        dig = write_valid_review()
        r_m1 = run_clean(["node", str(scan), "--mark-adapted", "--target", str(repo)], repo)
        self.assertEqual(0, r_m1.returncode, r_m1.stdout + r_m1.stderr)
        st1 = json.loads(run_clean(["node", str(scan), "--status", "--target", str(repo)], repo).stdout)
        self.assertEqual("2.0.8-rc.1", st1["target"]["adapted_for"])
        self.assertEqual(dig, st1["target"]["reviewed_knowledge_digest"])
        self.assertTrue(st1["adaptation_complete"], st1)

        # 5) 演进标题不可识别时给出精确行号定位，不静默继承前一节
        changes_inst = ext / "devops/base/skills/story-adaptation/reference/upgrade-changes.md"
        orig_changes_bytes = changes_inst.read_bytes()
        changes_inst.write_bytes(orig_changes_bytes + "\n## 2.0.8-alpha.1\n\n- [知识] 非法标题测试\n".encode("utf-8"))
        r_bad_head = run_clean(["node", str(scan), "--status", "--target", str(repo)], repo)
        self.assertEqual(2, r_bad_head.returncode, r_bad_head.stdout + r_bad_head.stderr)
        self.assertIn("版本标题无法识别", r_bad_head.stdout + r_bad_head.stderr)
        self.assertIn("2.0.8-alpha.1", r_bad_head.stdout + r_bad_head.stderr)
        changes_inst.write_bytes(orig_changes_bytes)

        # 6) 未来主题上界与相邻 RC 升级：
        #    (a) 先用 2.0.8-rc.2 装入含 2.0.8-rc.2 与未来 2.0.8-rc.3 的演进记录，确认仅列出 > rc.1 且 <= rc.2 的主题、不漏出未来 rc.3；
        #    (b) 再以新号 2.0.8-rc.3 固定不含未来条目的干净候选源包并落游标 2.0.8-rc.3，供下一节纯粹「仅改号转正」逐字节比对。
        vendor_changes = vendor / "base/skills/story-adaptation/reference/upgrade-changes.md"
        orig_vendor_changes = vendor_changes.read_text(encoding="utf-8")
        rc2_changes = orig_vendor_changes + "\n## 2.0.8-rc.2\n\n- [知识] RC2 新增核对主题：仅测试相邻 RC 筛选。\n"
        vendor_changes.write_text(
            rc2_changes + "\n## 2.0.8-rc.3\n\n- [知识] RC3 未来主题：不得在 rc.2 列出。\n",
            encoding="utf-8",
        )
        v_mf.write_text(_re.sub(r'^version:\s*".*"$', 'version: "2.0.8-rc.2"', v_mf.read_text(encoding="utf-8"), count=1, flags=_re.M),
                        encoding="utf-8")
        def _installed_ver(stdout: str) -> str:
            data = json.loads(stdout)
            return next(i["version"] for i in data["inspection"]["installations"] if i["ability"] == "devops")

        r_inst2_ub = run_clean(["node", "-r", REG_TS, EXT_TS, "install", "--project-root", str(repo),
                                "--source", str(vendor), "--json"], HARNESS)
        self.assertEqual(0, r_inst2_ub.returncode, r_inst2_ub.stdout + r_inst2_ub.stderr)
        self.assertEqual("2.0.8-rc.2", _installed_ver(r_inst2_ub.stdout))
        st2_ub = json.loads(run_clean(["node", str(scan), "--status", "--target", str(repo)], repo).stdout)
        self.assertFalse(st2_ub["adaptation_complete"])
        k_items = st2_ub["items"]["知识"]
        self.assertTrue(any("2.0.8-rc.2：RC2 新增核对主题" in x for x in k_items), k_items)
        self.assertFalse(any("2.0.8-rc.3" in x for x in k_items), k_items)

        # (b) 独立出干净候选 2.0.8-rc.3（去掉未来条目）并落游标 2.0.8-rc.3
        vendor_changes.write_text(rc2_changes, encoding="utf-8")
        v_mf.write_text(_re.sub(r'^version:\s*".*"$', 'version: "2.0.8-rc.3"', v_mf.read_text(encoding="utf-8"), count=1, flags=_re.M),
                        encoding="utf-8")
        r_inst2 = run_clean(["node", "-r", REG_TS, EXT_TS, "install", "--project-root", str(repo),
                             "--source", str(vendor), "--json"], HARNESS)
        self.assertEqual(0, r_inst2.returncode, r_inst2.stdout + r_inst2.stderr)
        self.assertEqual("2.0.8-rc.3", _installed_ver(r_inst2.stdout))
        r_m2 = run_clean(["node", str(scan), "--mark-adapted", "--target", str(repo)], repo)
        self.assertEqual(0, r_m2.returncode, r_m2.stdout + r_m2.stderr)
        st2 = json.loads(run_clean(["node", str(scan), "--status", "--target", str(repo)], repo).stdout)
        self.assertEqual("2.0.8-rc.3", st2["target"]["adapted_for"])
        self.assertTrue(st2["adaptation_complete"], st2)

        # 7) 仅改号转正（2.0.8-rc.3 → 2.0.8）：保持演进记录在内的全部其余文件集合与字节逐一相同，只改 manifest.yaml version；
        #    核 R1 文本与 JSON next_actions 均指向直接复用同摘要有效本机报告（绝不诱导重审），复用报告字节不变并读回新游标 2.0.8。
        pre_vendor_files = {
            p.relative_to(vendor).as_posix(): p.read_bytes()
            for p in sorted(vendor.rglob("*")) if p.is_file()
        }
        local_rev = ext / "devops/.adapt/knowledge-review.md"
        pre_rev_bytes = local_rev.read_bytes()
        v_mf.write_text(_re.sub(r'^version:\s*".*"$', 'version: "2.0.8"', v_mf.read_text(encoding="utf-8"), count=1, flags=_re.M),
                        encoding="utf-8")
        post_vendor_files = {
            p.relative_to(vendor).as_posix(): p.read_bytes()
            for p in sorted(vendor.rglob("*")) if p.is_file()
        }
        self.assertEqual(set(pre_vendor_files.keys()), set(post_vendor_files.keys()), "仅改号转正不得增删任何文件")
        for rel_p, pre_b in pre_vendor_files.items():
            if rel_p == "manifest.yaml":
                self.assertNotEqual(pre_b, post_vendor_files[rel_p], "manifest.yaml 版本必须已变化")
                self.assertEqual(
                    pre_b,
                    post_vendor_files[rel_p].replace(b'version: "2.0.8"', b'version: "2.0.8-rc.3"', 1),
                    "manifest.yaml 除 version 字段外其余字节必须完全一致",
                )
            else:
                self.assertEqual(pre_b, post_vendor_files[rel_p], f"仅改号转正不得改动 {rel_p}")
        r_inst3 = run_clean(["node", "-r", REG_TS, EXT_TS, "install", "--project-root", str(repo),
                             "--source", str(vendor), "--json"], HARNESS)
        self.assertEqual(0, r_inst3.returncode, r_inst3.stdout + r_inst3.stderr)
        self.assertEqual("2.0.8", _installed_ver(r_inst3.stdout))
        st3_pre = json.loads(run_clean(["node", str(scan), "--status", "--target", str(repo)], repo).stdout)
        self.assertEqual([], st3_pre["items"]["知识"], "转正不应重抄已在 rc.2/rc.3 处理过的主题")
        self.assertEqual([], st3_pre["items"]["对接层"])
        self.assertEqual(["adapted_for:2.0.8-rc.3!=2.0.8"], st3_pre["pending_reasons"], st3_pre)
        self.assertEqual("local", st3_pre["knowledge"]["review"]["source"])
        self.assertEqual("valid", st3_pre["knowledge"]["review"]["status"])
        r_apply3 = run_clean(["node", str(scan), "--apply", "--target", str(repo)], repo)
        self.assertEqual(0, r_apply3.returncode, r_apply3.stdout + r_apply3.stderr)
        r_chk3 = run_clean(["node", str(scan), "--check", "--target", str(repo)], repo)
        self.assertEqual(0, r_chk3.returncode, r_chk3.stdout + r_chk3.stderr)
        r_m3 = run_clean(["node", str(scan), "--mark-adapted", "--target", str(repo)], repo)
        self.assertEqual(0, r_m3.returncode, r_m3.stdout + r_m3.stderr)
        self.assertEqual(pre_rev_bytes, local_rev.read_bytes(), "复用本机独审报告时原报告字节不得变化")
        st3 = json.loads(run_clean(["node", str(scan), "--status", "--target", str(repo)], repo).stdout)
        self.assertEqual("2.0.8", st3["target"]["adapted_for"])
        self.assertTrue(st3["adaptation_complete"], st3)

        # 8) 同一版本晋升消费的运行守卫：同版同件再装合法且身份不变；同版异件被拒且已装字节不变
        r_same = run_clean(["node", "-r", REG_TS, EXT_TS, "install", "--project-root", str(repo),
                            "--source", str(vendor), "--json"], HARNESS)
        self.assertEqual(0, r_same.returncode, r_same.stdout + r_same.stderr)
        self.assertEqual("2.0.8", _installed_ver(r_same.stdout))
        vendor_skill = vendor / "base" / "skills" / "story" / "SKILL.md"
        orig_vendor_skill = vendor_skill.read_bytes()
        installed_skill = ext / "devops/base/skills/story/SKILL.md"
        orig_inst_skill = installed_skill.read_bytes()
        vendor_skill.write_bytes(orig_vendor_skill + b"\n<!-- mutated same 2.0.8 -->\n")
        r_diff = run_clean(["node", "-r", REG_TS, EXT_TS, "install", "--project-root", str(repo),
                            "--source", str(vendor)], HARNESS)
        self.assertNotEqual(0, r_diff.returncode, "同版异件必须被拒")
        self.assertEqual(orig_inst_skill, installed_skill.read_bytes(), "拒绝后不得改写已装字节")
        vendor_skill.write_bytes(orig_vendor_skill)

        # 9) R1 守卫：主动写游标时若删除本机报告（仅有持久摘要），不得误导直接复用，且 --mark-adapted 仍拒绝
        local_rev.unlink()
        v_mf.write_text(_re.sub(r'^version:\s*".*"$', 'version: "2.0.9"', v_mf.read_text(encoding="utf-8"), count=1, flags=_re.M),
                        encoding="utf-8")
        r_inst4 = run_clean(["node", "-r", REG_TS, EXT_TS, "install", "--project-root", str(repo),
                             "--source", str(vendor), "--json"], HARNESS)
        self.assertEqual(0, r_inst4.returncode, r_inst4.stdout + r_inst4.stderr)
        st4_pre = json.loads(run_clean(["node", str(scan), "--status", "--target", str(repo)], repo).stdout)
        self.assertEqual("persisted", st4_pre["knowledge"]["review"]["source"])
        self.assertFalse(st4_pre["adaptation_complete"], st4_pre)
        r_apply4 = run_clean(["node", str(scan), "--apply", "--target", str(repo)], repo)
        self.assertEqual(0, r_apply4.returncode, r_apply4.stdout + r_apply4.stderr)
        r_m4 = run_clean(["node", str(scan), "--mark-adapted", "--target", str(repo)], repo)
        self.assertEqual(2, r_m4.returncode, r_m4.stdout + r_m4.stderr)
