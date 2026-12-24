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
from ext_workspace import DEV_SOURCE, git_init_excluding_framework, link_framework  # noqa: E402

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
        p_local = run_clean(["node", str(biz_scripts / "story.js"), "fetch", "ISSUE-1", "--project-root", str(biz)], biz)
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
        # 构造模拟目标自有对接脚本（放在 devops/adapters/scripts/，验证全程保留且符合静态合同）
        biz_adapters = ext / "devops" / "adapters" / "scripts"
        biz_adapters.mkdir(parents=True, exist_ok=True)
        (biz_adapters / "story.js").write_text("const mode = process.argv[2]; if (mode === 'fetch' && process.argv.includes('--batch-dir')) process.stdout.write('{}');\n", encoding="utf-8")
        (biz_adapters / "token.js").write_text("process.stdout.write('biz-token\\n');\n", encoding="utf-8")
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
        # S07：首次建档无旧知识清单时绝不无条件写 enabled: true 或提前删旧源，先列明待确认
        r_apply_unconf = run_clean(["node", str(scan), "--apply", "--target", str(repo)], repo)
        self.assertEqual(1, r_apply_unconf.returncode, r_apply_unconf.stdout + r_apply_unconf.stderr)
        biz_mf = ext / "devops/knowledge/manifest.yaml"
        self.assertEqual([], yaml.safe_load(biz_mf.read_text(encoding="utf-8"))["entries"], "无可靠旧登记时不得自动写 true")
        for rel in legacy_knowledge:
            self.assertTrue((ext / "knowledge" / rel).is_file(), f"未确认前不得提前删除旧源：{rel}")
        # 维护者核对并在清单显式确认启停后重跑 --apply：核同字节并逐件清理已迁入旧源
        biz_mf.write_text(
            "entries:\n" + "".join(f"  - {{path: {rel}, enabled: true}}\n" for rel in legacy_knowledge),
            encoding="utf-8",
        )
        r_apply = run_clean(["node", str(scan), "--apply", "--target", str(repo)], repo)
        self.assertEqual(0, r_apply.returncode, r_apply.stdout + r_apply.stderr)
        entries = yaml.safe_load(biz_mf.read_text(encoding="utf-8"))["entries"]
        self.assertEqual(sorted(legacy_knowledge), sorted(e["path"] for e in entries))
        for rel, orig_sha in legacy_knowledge_sha.items():
            migrated = ext / "devops/knowledge" / rel
            self.assertTrue(migrated.is_file(), f"旧知识未迁入：{rel}")
            self.assertEqual(orig_sha, sha256_file(migrated), f"旧知识迁入后正文字节被改写：{rel}")
            # S07 §3.1: apply 经目标读回字节一致且 manifest 已登记后逐件清理已迁入旧源
            self.assertFalse((ext / "knowledge" / rel).exists(), f"已验证迁入的旧源应被清理：{rel}")
        self.assertIn("已验证并清理已迁入旧源", r_apply.stdout)
        for n, h in ad_sha.items():
            self.assertEqual(h, sha256_file(biz_adapters / n))

        # S07 §3.1: 二次 --apply 幂等零写入
        r_apply2 = run_clean(["node", str(scan), "--apply", "--target", str(repo)], repo)
        self.assertEqual(0, r_apply2.returncode, r_apply2.stdout + r_apply2.stderr)
        self.assertIn("零写入", r_apply2.stdout)

        # S07 §3.1: 同路径目标与旧件内容分歧 -> 保留目标为生效稿、旧件为分歧原件，status/dry-run/apply 均报 conflicts 且不删旧件
        first_rel = legacy_knowledge[0]
        div_legacy = ext / "knowledge" / first_rel
        div_legacy.parent.mkdir(parents=True, exist_ok=True)
        div_target = ext / "devops/knowledge" / first_rel
        div_target_orig = div_target.read_bytes()
        div_legacy.write_bytes(div_target_orig + b"\n<!-- legacy-divergent -->\n")
        st_div = json.loads(run_clean(["node", str(scan), "--status", "--target", str(repo)], repo).stdout)
        self.assertTrue(st_div.get("knowledge_migration_conflicts"), st_div)
        r_div_dry = run_clean(["node", str(scan), "--apply", "--dry-run", "--target", str(repo)], repo)
        self.assertEqual(2, r_div_dry.returncode, r_div_dry.stdout + r_div_dry.stderr)
        r_div_apply = run_clean(["node", str(scan), "--apply", "--target", str(repo)], repo)
        self.assertEqual(2, r_div_apply.returncode, r_div_apply.stdout + r_div_apply.stderr)
        self.assertEqual(div_target_orig, div_target.read_bytes(), "分歧时不得覆盖目标生效稿")
        self.assertTrue(div_legacy.is_file(), "分歧时不得删除旧分歧原件")
        div_legacy.unlink()

        # S07 §3.1: 合法不同语法的 .adapt/.gitignore（带注释与 CRLF）仍被 Git 有效忽略 -> --check 通过，不再强制要求 *\n 精确字节
        adapt_gi = ext / "devops/.adapt/.gitignore"
        adapt_gi.write_bytes(b"# custom ignore comment\r\n*\r\n")
        r_chk_gi = run_clean(["node", str(scan), "--check", "--target", str(repo)], repo)
        self.assertEqual(0, r_chk_gi.returncode, r_chk_gi.stdout + r_chk_gi.stderr)

        # S07 §3.1: 仅外层旧目录 adapters/scripts/ 存在时，当前 devops/adapters/scripts 仍报 missing（不 fallback）
        saved_biz_ad = self.root / "saved-biz-ad-check"
        shutil.copytree(biz_adapters, saved_biz_ad)
        shutil.rmtree(biz_adapters)
        leg_ad = ext / "adapters/scripts"
        leg_ad.mkdir(parents=True, exist_ok=True)
        (leg_ad / "story.js").write_text("// legacy\n", encoding="utf-8")
        (leg_ad / "token.js").write_text("// legacy\n", encoding="utf-8")
        try:
            st_leg_ad = json.loads(run_clean(["node", str(scan), "--status", "--target", str(repo)], repo).stdout)
            self.assertEqual("missing", st_leg_ad["target"]["adapters"]["status"], st_leg_ad["target"]["adapters"])
            self.assertEqual("doc/extensions/devops/adapters/scripts", st_leg_ad["target"]["adapters"]["dir"])
        finally:
            shutil.rmtree(ext / "adapters", ignore_errors=True)
            shutil.copytree(saved_biz_ad, biz_adapters)

        # 4) S42 延后目录扫描：已有清单时，目录内未登记的孤立坏 frontmatter 文件不触发全目录分类；外层新增合法旧知识仍报 pending_knowledge_registration
        stray_unreg = ext / "devops/knowledge/unregistered-draft.md"
        stray_unreg.write_text("---\nkind: facts\nform: invalid_form\n---\nbroken\n", encoding="utf-8")
        st_clean = run_clean(["node", str(scan), "--status", "--target", str(repo)], repo)
        self.assertEqual(0, st_clean.returncode, st_clean.stdout + st_clean.stderr)
        st_doc = json.loads(st_clean.stdout)
        self.assertFalse(st_doc["adaptation_complete"])
        self.assertNotIn("knowledge_migration_conflicts", st_doc)
        stray_unreg.unlink()

        (ext / "knowledge/facts").mkdir(parents=True, exist_ok=True)
        (ext / "knowledge/facts/new-legacy-s42.md").write_text(
            "---\nname: S42New\nkind: facts\nform: facets\napplies_when: S42 待登记检测\n---\n\n## 面一\n\n内容。\n",
            encoding="utf-8",
        )
        st_pend = json.loads(run_clean(["node", str(scan), "--status", "--target", str(repo)], repo).stdout)
        self.assertIn("facts/new-legacy-s42.md", st_pend.get("pending_knowledge_registration") or [])
        self.assertFalse(st_pend["adaptation_complete"])
        self.assertTrue(any(r.startswith("pending_knowledge_registration:") for r in st_pend.get("pending_reasons") or []))
        # S07 §3.1: 已复制后补登重入 -> --apply 清理已登记同字节旧源
        r_pend_apply = run_clean(["node", str(scan), "--apply", "--target", str(repo)], repo)
        self.assertEqual(1, r_pend_apply.returncode, r_pend_apply.stdout + r_pend_apply.stderr)
        self.assertTrue((ext / "devops/knowledge/facts/new-legacy-s42.md").is_file())
        self.assertTrue((ext / "knowledge/facts/new-legacy-s42.md").is_file(), "未登记前不得清旧源")
        biz_mf.write_text(biz_mf.read_text(encoding="utf-8") + "  - {path: facts/new-legacy-s42.md, enabled: false}\n", encoding="utf-8")
        r_reg_apply = run_clean(["node", str(scan), "--apply", "--target", str(repo)], repo)
        self.assertEqual(0, r_reg_apply.returncode, r_reg_apply.stdout + r_reg_apply.stderr)
        self.assertFalse((ext / "knowledge/facts/new-legacy-s42.md").exists(), "补登后重跑 --apply 应清理同字节旧源")

        # 5) 同一来源原生续升至 2.0.10：业务知识清单与对接脚本逐字节保留
        import re as _re
        mf_before = biz_mf.read_bytes()
        v_mf = vendor / "manifest.yaml"
        v_mf.write_text(_re.sub(r'^version:\s*".*"$', 'version: "2.0.10"', v_mf.read_text(encoding="utf-8"), count=1, flags=_re.M),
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
            self.assertIn("不支持参数", p_ret.stderr)
        self.assertEqual(mf_before, biz_mf.read_bytes())

    def test_s02_maison31_manifest_readonly_entries_and_lossless_209_upgrade(self) -> None:
        """S02 §5：3.1 清单零错加载、entries/adapt-scan 严格只读零写盘、2.0.9→2.0.10 无损升级（退旧 overlay 且保人工编辑与停用条目）、停用/损坏/越权边界准确识别。"""
        def tree_snapshot(root: Path) -> dict[str, str]:
            snap: dict[str, str] = {}
            for p in sorted(root.rglob("*")):
                rel = p.relative_to(root).as_posix()
                if rel.startswith(".git/") or rel == ".git" or rel.startswith("framework/") or rel == "framework":
                    continue
                if p.is_file():
                    snap[rel] = sha256_file(p)
            return snap

        # 固定升级前的真实宿主选择、受管摘要、物化桥和配置，不依赖 demo 日后实装的版本。
        repo = self.root / "demo"
        archive = subprocess.check_output(["git", "archive", "83a446c6a", "--", "demo/doc/extensions",
                                           "demo/framework.config.json", "demo/.dsh/skills/story", "demo/AGENTS.md"],
                                          cwd=REPO_ROOT)
        with tarfile.open(fileobj=io.BytesIO(archive)) as tf:
            tf.extractall(self.root, filter="data")
        link_framework(repo)
        host = repo / "doc/extensions/manifest.yaml"
        original = yaml.safe_load(host.read_bytes())["plugins"]["devops"]
        # Git 归档规范化换行，按旧宿主原摘要复原工作树字节，绝不重算清单覆盖漂移。
        for name, expected in original["files"].items():
            path = host.parent / "devops" / name
            if sha256_file(path) != expected:
                raw = path.read_bytes().replace(b"\r\n", b"\n")
                path.write_bytes(raw if hashlib.sha256(raw).hexdigest() == expected else raw.replace(b"\n", b"\r\n"))
                self.assertEqual(expected, sha256_file(path), name)
        before = original["bindings"]
        additions = (
            "story-update-entry", "project-knowledge-entry", "usage-entry",
            "blueprint-fetch-source", "story-policy", "story-write-knowledge",
            "story-local-tool", "story-validation", "story-review", "story-archive-action",
        )
        default_on_additions = tuple(b for b in additions if b not in ("story-policy", "story-validation"))
        self.assertTrue(set(additions).isdisjoint(before))
        retained = repo / "doc/features/old/request.md"
        retained.parent.mkdir(parents=True)
        retained.write_text("已受理", encoding="utf-8")
        other = repo / ".claude/skills/custom/SKILL.md"
        other.parent.mkdir(parents=True)
        other.write_text("自有入口", encoding="utf-8")

        # 在 2.0.9 目标仓加入人工编辑的 security-privacy.md、停用一条知识条目与业务 adapters
        ext = repo / "doc" / "extensions" / "devops"
        sec_path = ext / "knowledge" / "constraints" / "security-privacy.md"
        sec_path.parent.mkdir(parents=True, exist_ok=True)
        sec_custom = (
            "---\nname: 安全隐私\nkind: constraints\nform: entries\napplies_when: 涉及个人数据与鉴权时必读\n---\n\n"
            "| 编号 | 约束 | 强制力 | 验证 |\n"
            "|---|---|---|---|\n"
            "| SEC-01 | 手机号与卡号日志出口必须经项目自定义脱敏器。 | 红线 | 模型：核日志出口调用项目脱敏封装 |\n"
        )
        sec_path.write_text(sec_custom, encoding="utf-8")
        disabled_doc = ext / "knowledge" / "facts" / "optional-topic.md"
        disabled_doc.parent.mkdir(parents=True, exist_ok=True)
        disabled_doc.write_text(
            "---\nname: 可选主题\nkind: facts\nform: facets\napplies_when: 可选场景\n---\n\n## 面一\n\n停用测试内容。\n",
            encoding="utf-8",
        )
        biz_mf = ext / "knowledge" / "manifest.yaml"
        biz_mf_text = (
            "adapted_for: \"2.0.9\"\n"
            "entries:\n"
            "  - {path: constraints/security-privacy.md, enabled: true}\n"
            "  - {path: facts/optional-topic.md, enabled: false}\n"
        )
        biz_mf.write_text(biz_mf_text, encoding="utf-8")
        ad_dir = ext / "adapters" / "scripts"
        ad_dir.mkdir(parents=True, exist_ok=True)
        (ad_dir / "private.js").write_text("// custom adapter", encoding="utf-8")
        owned = {path: path.read_bytes() for path in (retained, other, *ad_dir.glob("*.js"))}
        sec_sha = sha256_file(sec_path)
        biz_mf_sha = sha256_file(biz_mf)
        story_ad_sha = sha256_file(ad_dir / "story.js")

        # 确认 2.0.9 状态存在 overlay 文件，随后原生升级到当前 2.0.10-rc.1 开发源
        self.assertTrue((ext / "base" / "rules" / "coding-rules.overlay.yaml").is_file())
        unapproved = self.root / "no-change"
        shutil.copytree(repo, unapproved, ignore=shutil.ignore_patterns("framework"))
        link_framework(unapproved)
        pending = pub.install_extension(DEV_SOURCE, unapproved)
        self.assertEqual("installed", pending.status, pending.problems)
        self.assertEqual(len(additions), len(pending.warnings))
        check = unapproved / "doc/extensions/devops/base/skills/story-adaptation/scripts/entries.mjs"
        unavailable = run_clean(["node", str(check), "--action", "check", "--project-root", str(unapproved)], unapproved)
        self.assertEqual(1, unavailable.returncode)
        self.assertEqual("binding_unavailable", json.loads(unavailable.stdout)["status"])
        self.assertEqual(4, len(json.loads(unavailable.stdout)["active_bindings"]))
        upgraded = pub.install_extension(DEV_SOURCE, repo, enable_new=default_on_additions)
        self.assertEqual("installed", upgraded.status, upgraded.problems)
        old_rows = upgraded.install_receipt["inspection"]["rows"]
        self.assertEqual(4, sum(row.get("ability") == "devops" and bool(row.get("bindingId"))
                                and row["state"] == "scheduled" for row in old_rows))
        self.assertEqual(set(default_on_additions), {line.split("/")[-1] for line in upgraded.completed
                                          if line.startswith("enable ")})
        self.assertEqual(owned, {path: path.read_bytes() for path in owned})
        # 由原生受理者自行选提供方，读项目入口和已装桥。
        selected = run_clean(["node", "-r", REG_TS, "-e", """
            const projectRoot = process.argv[1], frameworkRoot = projectRoot + '/framework';
            const model = require('./extension-loader').loadInstanceExtensions(projectRoot);
            const routes = require('./scripts/utils/knowledge-context').renderExtensionKnowledgeRoutes(model, projectRoot);
            const source = require('./scripts/utils/design-source-acquisition').resolveDesignSourceSelection(
                {projectRoot, frameworkRoot}, {locator:'AR90006'}, '请按需求系统的 AR90006 开发交通卡自动充值');
            console.log(JSON.stringify({routes, source}));
        """, str(repo)], HARNESS)
        self.assertEqual(0, selected.returncode, selected.stderr)
        delivered = json.loads(selected.stdout)
        self.assertEqual({"plugin_id": "devops", "locator": "AR90006"}, delivered["source"])
        self.assertIn("base/hooks/shared/story-update-entry.md", delivered["routes"])
        self.assertIn("先查原请求与运行", delivered["routes"])
        self.assertIn("材料确认段盘点问答", delivered["routes"])
        self.assertIn("停等回复", delivered["routes"])
        self.assertNotIn("base/skills/story/phases/update.md", delivered["routes"])
        from test_knowledge_task import project_knowledge
        guide,actual_manifest=project_knowledge(repo,delivered["routes"])
        self.assertTrue(guide.is_file())
        self.assertTrue(actual_manifest.samefile(biz_mf))
        self.assertEqual(biz_mf_sha,sha256_file(actual_manifest))
        self.assertIn("story", (repo / ".dsh/skills/story/SKILL.md").read_text(encoding="utf8"))

        # 2) 验证旧 overlay 全部退出、人工编辑与停用条目及 adapters 逐字节保留
        for ph in ("spec", "plan", "coding", "review", "ut", "testing"):
            self.assertFalse((ext / "base" / "rules" / f"{ph}-rules.overlay.yaml").exists(), f"旧 overlay 未退出：{ph}")
        self.assertEqual(sec_sha, sha256_file(sec_path), "人工编辑的 security-privacy.md 必须原样保留")
        self.assertEqual(biz_mf_sha, sha256_file(biz_mf), "含停用条目的 knowledge/manifest.yaml 必须原样保留")
        self.assertEqual(story_ad_sha, sha256_file(ad_dir / "story.js"), "adapters/ 必须原样保留")

        # 3) 严格只读验证：运行 entries.mjs --action check、adapt-scan.mjs --status 与 --check 前后零文件增删改
        entries_mjs = ext / "base" / "skills" / "story-adaptation" / "scripts" / "entries.mjs"
        scan_mjs = ext / "base" / "skills" / "story-adaptation" / "scripts" / "adapt-scan.mjs"
        snap_before = tree_snapshot(repo)
        r_ent = run_clean(["node", str(entries_mjs), "--project-root", str(repo), "--action", "check"], repo)
        self.assertEqual(0, r_ent.returncode, r_ent.stdout + r_ent.stderr)
        ent = json.loads(r_ent.stdout)
        self.assertEqual("not_adapted", ent["status"], "2.0.9 游标升级到 2.0.10-rc.1 后应区分 reporting not_adapted")
        self.assertEqual([], ent["problems"])
        self.assertNotIn("retired_overlays", ent)
        self.assertEqual([], ent["broken_bindings"])
        self.assertEqual([], ent["missing_for_purpose"])
        active_ids = {b["id"] for b in ent["active_bindings"]}
        self.assertEqual(
            {*default_on_additions, "blueprint-knowledge",
             "coding-author-knowledge", "ut-author-knowledge", "testing-author-knowledge"},
            active_ids,
        )
        self.assertTrue(all(b["digest_matches_host"] is True for b in ent["selected_bindings"]))

        r_st = run_clean(["node", str(scan_mjs), "--status", "--target", str(repo)], repo)
        self.assertEqual(0, r_st.returncode, r_st.stdout + r_st.stderr)
        st = json.loads(r_st.stdout)
        self.assertEqual("unselected_origin_unknown", st["capabilities"]["story_policy"])
        self.assertEqual("scheduled", st["capabilities"]["story_local_tool"])
        self.assertEqual("scheduled", st["capabilities"]["usage_entry"])
        self.assertFalse((ext / "base/skills/story-adaptation/reference/upgrade-changes.md").exists(), "R18: upgrade-changes.md 应已退出发布包")
        r_chk = run_clean(["node", str(scan_mjs), "--check", "--target", str(repo)], repo)
        self.assertIn(r_chk.returncode, (0, 1))
        self.assertEqual(snap_before, tree_snapshot(repo), "只读检查（entries / --status / --check）严禁修改任何文件")

        def expect_status(status, code=1):
            check = ["node", str(entries_mjs), "--project-root", str(repo), "--action", "check"]
            snap = tree_snapshot(repo)
            found = run_clean(check, repo)
            plain = run_clean(check + ["--text"], repo)
            self.assertEqual((code, code), (found.returncode, plain.returncode), found.stdout + found.stderr)
            doc = json.loads(found.stdout)
            self.assertEqual(status, doc["status"], doc)
            self.assertEqual(status, plain.stdout.splitlines()[0])
            for issue in doc["problems"]:
                self.assertIn(issue, plain.stdout)
            if code:
                scan = run_clean(["node", str(scan_mjs), "--status", "--target", str(repo)], repo)
                self.assertEqual(1, scan.returncode, scan.stdout + scan.stderr)
                actual = json.loads(scan.stdout)
                self.assertEqual(doc, actual["entries"])
                self.assertFalse(actual["adaptation_complete"])
            self.assertEqual(snap, tree_snapshot(repo))
            return doc

        biz_mf.write_text("entries: [", encoding="utf8")
        expect_status("corrupt_manifest")
        biz_mf.write_text(biz_mf_text.replace("2.0.9", ent["version"]), encoding="utf8")
        expect_status("ready", 0)
        bridge = repo / ".dsh/skills/story/SKILL.md"
        original_bridge = bridge.read_bytes()
        bridge.unlink()
        expect_status("missing_bridge")
        bridge.write_bytes(original_bridge)

        # 4) 同版本号文件摘要核验：修改已选绑定 ref 文件内容后，entries.mjs 必须报摘要不一致
        coding_author = ext / "base" / "hooks" / "coding" / "author.md"
        orig_coding = coding_author.read_bytes()
        coding_author.write_bytes(orig_coding + b"\n<!-- tampered -->\n")
        tamper_doc = expect_status("binding_drift")
        self.assertTrue(any("摘要" in p for p in tamper_doc["problems"]), tamper_doc)
        coding_author.write_bytes(orig_coding)

        # 重办不把明确停用的同名入口重新打开。
        disable_one = run_clean(["node", "-r", REG_TS, EXT_TS, "disable", "--project-root", str(repo),
                                 "--ability", "devops", "--binding", "blueprint-fetch-source"], HARNESS)
        self.assertEqual(0, disable_one.returncode, disable_one.stderr)
        again = pub.install_extension(DEV_SOURCE, repo, enable_new=default_on_additions)
        self.assertEqual("installed", again.status, again.problems)
        self.assertFalse(any(line.startswith("enable ") for line in again.completed))
        inactive = expect_status("binding_unavailable")
        self.assertIn("enable --ability devops --binding blueprint-fetch-source", " ".join(inactive["problems"]))
        self.assertEqual(active_ids - {"blueprint-fetch-source"}, {b["id"] for b in inactive["active_bindings"]})

        # 目标仓自行迁移渠道后：未确认先拦 source_selection_required，经本轮 init/import 确认后沿原生时点实际取回并复读。
        enable = run_clean(["node", "-r", REG_TS, EXT_TS, "enable", "--project-root", str(repo),
                            "--ability", "devops", "--binding", "blueprint-fetch-source"], HARNESS)
        self.assertEqual(0, enable.returncode, enable.stderr)
        shutil.copytree(pub.DEMO_OVERLAY / "adapters", ext / "adapters", dirs_exist_ok=True)
        unconfirmed = run_clean(["node", "-r", REG_TS, "-e", """
          const [projectRoot, system] = process.argv.slice(1);
          process.env.STORY_REQUIREMENT_SYSTEM_DIR = system;
          const api = require('./scripts/utils/design-source-acquisition');
          const ctx = {projectRoot, frameworkRoot: projectRoot + '/framework', blueprintId: 'AR90006',
            reportDir: projectRoot + '/doc/reports/request/upgrade/component-design',
            requestFile: projectRoot + '/doc/reports/request/upgrade/component-design/request.json'};
          const source = api.resolveDesignSourceSelection(ctx, {locator:'AR90006'}, '请开发 AR90006');
          ctx.intake = {design_intent:{source, blueprint_id:ctx.blueprintId, evidence:{user_id:'request'}}};
          api.acquireExternalDesignSource(ctx, {persist() {}}).then(result => console.log(JSON.stringify(result)));
        """, str(repo), str(REPO_ROOT / "test/requirement-system")], HARNESS)
        self.assertEqual(0, unconfirmed.returncode, unconfirmed.stderr)
        self.assertEqual("source_selection_required", json.loads(unconfirmed.stdout).get("waiting", {}).get("reason"))
        self.assertFalse((repo / "doc/features/AR90006").exists())

        cli_upg = ext / "base/skills/story/scripts/core/story-cli.mjs"
        env_upg = {**os.environ, "STORY_REQUIREMENT_SYSTEM_DIR": str(REPO_ROOT / "test/requirement-system")}
        p_upg_init = subprocess.run(
            [
                "node", str(cli_upg), "import", "--feature", "AR90006", "--session-ref", "upgrade#request",
                "--data", json.dumps({"operation": "inventory"}), "--json",
            ],
            cwd=str(repo), env=env_upg, capture_output=True, text=True, encoding="utf-8",
        )
        self.assertEqual(0, p_upg_init.returncode, p_upg_init.stdout + p_upg_init.stderr)
        upg_handoff = json.loads(p_upg_init.stdout)["confirmation_handoff"]
        p_upg_imp = subprocess.run(
            [
                "node", str(cli_upg), *upg_handoff["next_import_args"],
                "--data", json.dumps({"decision": {"basis": "reply", "choice": "no_supplement", "quote": "现有材料就是全部"}}, ensure_ascii=False),
            ],
            cwd=str(repo), env=env_upg, capture_output=True, text=True, encoding="utf-8",
        )
        self.assertEqual(0, p_upg_imp.returncode, p_upg_imp.stdout + p_upg_imp.stderr)

        upg_req_file = repo / "doc/reports/request/upgrade/component-design/request.json"
        upg_req_file.parent.mkdir(parents=True, exist_ok=True)
        upg_req_file.write_text(json.dumps({
            "phase": "component-design",
            "intake_context": {"session_ref": "upgrade#request", "user": {"id": "request"}},
        }), encoding="utf-8")

        accepted = run_clean(["node", "-r", REG_TS, "-e", """
          const [projectRoot, system] = process.argv.slice(1);
          process.env.STORY_REQUIREMENT_SYSTEM_DIR = system;
          const api = require('./scripts/utils/design-source-acquisition');
          const ctx = {projectRoot, frameworkRoot: projectRoot + '/framework', blueprintId: 'AR90006',
            reportDir: projectRoot + '/doc/reports/request/upgrade/component-design',
            requestFile: projectRoot + '/doc/reports/request/upgrade/component-design/request.json'};
          const source = api.resolveDesignSourceSelection(ctx, {locator:'AR90006'}, '请开发 AR90006');
          ctx.intake = {design_intent:{source, blueprint_id:ctx.blueprintId, evidence:{user_id:'request'}}};
          api.acquireExternalDesignSource(ctx, {persist() {}}).then(result => {
            const material = api.verifyExternalDesignSource(ctx, result);
            console.log(JSON.stringify(material.items.map(item => item.source_ref)));
          });
        """, str(repo), str(REPO_ROOT / "test/requirement-system")], HARNESS)
        self.assertEqual(0, accepted.returncode, accepted.stderr)
        refs = json.loads(accepted.stdout)
        self.assertEqual(3, len(refs))
        self.assertIn((REPO_ROOT / "test/requirement-system/AR90006/design.md").read_bytes(),
                      [(repo / ref).read_bytes() for ref in refs])

        # 5) 禁用插件时 entries.mjs 准确报 disabled 且绑定不装载
        r_dis = run_clean(["node", "-r", REG_TS, EXT_TS, "disable", "--project-root", str(repo), "--ability", "devops"], HARNESS)
        self.assertEqual(0, r_dis.returncode, r_dis.stdout + r_dis.stderr)
        r_ent_dis = run_clean(["node", str(entries_mjs), "--project-root", str(repo), "--action", "check"], repo)
        self.assertEqual(1, r_ent_dis.returncode, r_ent_dis.stdout)
        dis_doc = json.loads(r_ent_dis.stdout)
        self.assertEqual("disabled", dis_doc["status"])
        self.assertEqual("disabled", dis_doc["state"])
        self.assertTrue(dis_doc["disabled"])
        self.assertEqual([], dis_doc["active_bindings"])

        # 6) 损坏清单时准确报 corrupt_manifest（不吞错成空对象）；paths.mjs 拒绝越出授权目录的写入
        host_mf = repo / "doc" / "extensions" / "manifest.yaml"
        orig_host = host_mf.read_bytes()
        host_mf.write_text("schema_version: [\n  broken_yaml\n", encoding="utf-8")
        r_bad = run_clean(["node", str(entries_mjs), "--project-root", str(repo), "--action", "check"], repo)
        self.assertEqual(1, r_bad.returncode, r_bad.stdout + r_bad.stderr)
        bad_doc = json.loads(r_bad.stdout)
        self.assertEqual("corrupt_manifest", bad_doc["status"])
        host_mf.write_bytes(orig_host)

        paths_mjs = ext / "base" / "hooks" / "shared" / "paths.mjs"
        yaml_mjs = ext / "base" / "hooks" / "shared" / "yaml.mjs"
        guard_js = (
            "import { pathToFileURL } from 'node:url';"
            "const { resolveAuthorizedPath, atomicWriteJson } = await import(pathToFileURL(process.argv[1]).href);"
            "const { parseYaml } = await import(pathToFileURL(process.argv[2]).href);"
            "const root = process.argv[3];"
            "let escaped = false;"
            "try { atomicWriteJson(`${root}/../outside.json`, { bad: true }, { root, allowedRoots: [`${root}/allowed`] }); } catch { escaped = true; }"
            "let okPath = resolveAuthorizedPath(root, [`${root}/allowed`], `${root}/allowed/sub/file.json`);"
            "let badYaml = false;"
            "try { parseYaml('a: [1, 2', { filePath: 'bad.yaml', projectRoot: root }); } catch { badYaml = true; }"
            "console.log(JSON.stringify({ escaped, okInside: okPath.includes('allowed'), badYaml }));"
        )
        r_guard = run_clean(["node", "--input-type=module", "-e", guard_js, str(paths_mjs), str(yaml_mjs), str(repo)], repo)
        self.assertEqual(0, r_guard.returncode, r_guard.stdout + r_guard.stderr)
        g = json.loads(r_guard.stdout)
        self.assertEqual({"escaped": True, "okInside": True, "badYaml": True}, g)

    def test_s04_non_default_root_purpose_check_and_9_to_13_upgrade(self) -> None:
        """S04：非默认 extension_dir=pkg、按用途区分停用/默认关闭/缺失、同号异内容拒绝升级、九项→十三项升级保停用与 yaml 三分返回。"""
        import design_fixture

        # 1) 非默认扩展根 pkg：原生安装 -> 停用归档剩 8 项 -> general/local_story 通过而 archive 报缺
        ws = self.root / "s04-pkg"
        ws.mkdir()
        link_framework(ws)
        cfg = json.loads((ws / "framework.config.json").read_text(encoding="utf-8"))
        cfg.setdefault("paths", {})["extension_dir"] = "pkg"
        (ws / "framework.config.json").write_text(json.dumps(cfg, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

        res = pub.install_extension(DEV_SOURCE, ws)
        self.assertEqual("installed", res.status, res.problems)
        harness = ws / "framework" / "harness"
        reg_ts = str(harness / "node_modules/ts-node/register/transpile-only")

        r_dis = run_clean(
            ["node", "-r", reg_ts, "scripts/extension.ts", "disable", "--project-root", str(ws),
             "--ability", "devops", "--binding", "story-archive-action", "--json"],
            harness,
        )
        self.assertEqual(0, r_dis.returncode, r_dis.stdout + r_dis.stderr)
        entries_mjs = ws / "pkg/devops/base/skills/story-adaptation/scripts/entries.mjs"

        # general 与 local_story 不因主动停用的归档动作全局失败
        for purpose in ("general", "local_story"):
            chk = run_clean(["node", str(entries_mjs), "--project-root", str(ws), "--action", "check", "--purpose", purpose], ws)
            self.assertEqual(0, chk.returncode, chk.stdout + chk.stderr)
            doc = json.loads(chk.stdout)
            self.assertEqual("not_adapted", doc["status"])
            self.assertEqual([], doc["problems"])
            self.assertEqual(11, len(doc["active_bindings"]))
            self.assertTrue(any(u["id"] == "story-archive-action" and u["reason"] == "unselected_origin_unknown"
                                for u in doc["unselected_bindings"]), doc["unselected_bindings"])

        # purpose=archive 必须指出 story-archive-action 未启用
        chk_arch = run_clean(["node", str(entries_mjs), "--project-root", str(ws), "--action", "check", "--purpose", "archive"], ws)
        self.assertEqual(1, chk_arch.returncode, chk_arch.stdout)
        arch_doc = json.loads(chk_arch.stdout)
        self.assertEqual("binding_unavailable", arch_doc["status"])
        self.assertTrue(any("story-archive-action" in m for m in arch_doc["missing_for_purpose"]), arch_doc)

        # 2) 同号异内容不得静默覆盖升级（R02）
        same_ver_src = self.root / "same-ver-src"
        shutil.copytree(DEV_SOURCE / "devops", same_ver_src / "devops")
        skill_f = same_ver_src / "devops/base/skills/story/SKILL.md"
        skill_f.write_text(skill_f.read_text(encoding="utf-8") + "\n<!-- modified same version -->\n", encoding="utf-8")
        res_same = pub.install_extension(same_ver_src, ws)
        self.assertNotEqual("installed", res_same.status, "同号异内容必须拒绝覆盖升级")

        # 3) 隔离样件：九项停归档（8 项调度）→ 升级到十三项最终布局（版本号递增），仍保持 8 项调度、原归档保持停用，逐项启用后递增
        if design_fixture.offline_framework_override() is not None:
            v13_src = self.root / "v13-src"
            shutil.copytree(DEV_SOURCE / "devops", v13_src / "devops")
            (v13_src / "devops/base/hooks/blueprint/story-policy.mjs").write_text("export default async function() { return { status: 'skip' }; }\n", encoding="utf-8")
            (v13_src / "devops/base/hooks/blueprint/story-tool.mjs").write_text("export default async function() { return { ok: true }; }\n", encoding="utf-8")
            (v13_src / "devops/base/skills/story/phases/story-review.md").write_text("# 独立读稿\n", encoding="utf-8")
            mf_path = v13_src / "devops/manifest.yaml"
            mf = yaml.safe_load(mf_path.read_text(encoding="utf-8"))
            mf["version"] = "2.0.10-rc.9"
            mf["bindings"]["usage-entry"] = {
                "at": "project.entry@1", "kind": "knowledge", "ref": "base/skills/story/SKILL.md",
                "summary": "主会话收尾按使用记录办理", "enabled_by_default": True,
            }
            mf["bindings"]["story-policy"] = {
                "at": "story.publication_requirement@1", "kind": "action",
                "ref": "base/hooks/blueprint/story-policy.mjs", "enabled_by_default": False,
            }
            mf["bindings"]["story-write-knowledge"]["write_paths"] = [
                {"path": "AR/story-src/figures", "match": "directory", "delivery": "production", "purpose": "正式图源"},
                {"path": "AR/story-src/views", "match": "directory", "delivery": "production", "purpose": "同版查看件"},
                {"path": "AR/figures/local", "match": "directory", "delivery": "local", "purpose": "本地增强图", "editor_source_required": True},
                {"path": "AR/figures/publish", "match": "directory", "delivery": "archive", "purpose": "归档正文用图", "editor_source_required": True},
                {"path": "AR/figures/original", "match": "directory", "delivery": "local", "purpose": "本地只读图副本"},
                {"path": "AR/attachments", "match": "directory", "delivery": "archive", "purpose": "获准随稿提交的原件副本"},
            ]
            mf["bindings"]["story-local-tool"] = {
                "at": "story.local_tool@1", "kind": "action",
                "ref": "base/hooks/blueprint/story-tool.mjs", "enabled_by_default": True,
            }
            mf["bindings"]["story-review"] = {
                "at": "story.review@1", "kind": "knowledge",
                "ref": "base/skills/story/phases/story-review.md", "enabled_by_default": True,
            }
            mf_path.write_text(yaml.safe_dump(mf, allow_unicode=True, sort_keys=False), encoding="utf-8")

            up13 = pub.install_extension(v13_src, ws)
            self.assertEqual("installed", up13.status, up13.problems)
            insp13 = up13.install_receipt["inspection"]
            self.assertEqual([], insp13.get("manifestErrors") or [])
            sched13 = [r["bindingId"] for r in insp13["rows"] if r.get("ability") == "devops" and r.get("state") == "scheduled"]
            self.assertEqual(11, len(sched13), f"升级前 11 项调度升级后应仍为 11 项：{sched13}")
            self.assertNotIn("story-archive-action", sched13)
            self.assertNotIn("story-policy", sched13)

            # R08 对照：git 仓内提交旧清单（含原停用项，无新增项）后升级，entries.mjs 如实区分 previously_disabled 与 upgrade_new
            git_ws = self.root / "git-upgrade-origin"
            git_ws.mkdir()
            link_framework(git_ws)
            (git_ws / "framework.config.json").write_text(json.dumps(cfg, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            old_src = self.root / "v-old-src"
            shutil.copytree(DEV_SOURCE / "devops", old_src / "devops")
            old_mf_path = old_src / "devops/manifest.yaml"
            old_mf = yaml.safe_load(old_mf_path.read_text(encoding="utf-8"))
            old_mf["version"] = "2.0.9"
            old_mf["bindings"].pop("story-policy", None)
            old_mf_path.write_text(yaml.safe_dump(old_mf, allow_unicode=True, sort_keys=False), encoding="utf-8")
            self.assertEqual("installed", pub.install_extension(old_src, git_ws).status)
            run_clean(["node", "-r", reg_ts, "scripts/extension.ts", "disable", "--project-root", str(git_ws),
                       "--ability", "devops", "--binding", "story-archive-action"], git_ws / "framework/harness")
            git_init_excluding_framework(git_ws)
            run_clean(["git", "-C", str(git_ws), "add", "pkg/manifest.yaml"], git_ws)
            run_clean(["git", "-C", str(git_ws), "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "pre-upgrade"], git_ws)
            self.assertEqual("installed", pub.install_extension(DEV_SOURCE, git_ws).status)
            git_ent = json.loads(run_clean(
                ["node", str(git_ws / "pkg/devops/base/skills/story-adaptation/scripts/entries.mjs"),
                 "--project-root", str(git_ws), "--action", "check"], git_ws,
            ).stdout)
            unsel_map = {u["id"]: u["reason"] for u in git_ent["unselected_bindings"]}
            self.assertEqual("previously_disabled", unsel_map.get("story-archive-action"), unsel_map)
            self.assertEqual("upgrade_new", unsel_map.get("story-policy"), unsel_map)

            # 显式启用 story-policy -> 12 项，story-archive-action 仍停用
            r_en = run_clean(
                ["node", "-r", reg_ts, "scripts/extension.ts", "enable", "--project-root", str(ws),
                 "--ability", "devops", "--binding", "story-policy", "--json"],
                harness,
            )
            self.assertEqual(0, r_en.returncode, r_en.stdout + r_en.stderr)
            en_sched = [r["bindingId"] for r in json.loads(r_en.stdout)["inspection"]["rows"]
                        if r.get("ability") == "devops" and r.get("state") == "scheduled"]
            self.assertEqual(12, len(en_sched), en_sched)
            self.assertNotIn("story-archive-action", en_sched)

        # 4) yaml.mjs 三分返回：合法空配置返回 {}、坏语法 category=syntax、缺依赖工程根 category=environment
        yaml_mjs = ws / "pkg/devops/base/hooks/shared/yaml.mjs"
        no_fw = self.root / "no-fw"
        no_fw.mkdir()
        (no_fw / "framework.config.json").write_text("{}\n", encoding="utf-8")
        yaml_probe = (
            "import { pathToFileURL } from 'node:url';"
            "const { parseYaml } = await import(pathToFileURL(process.argv[1]).href);"
            "const empty = parseYaml('   \\n', { projectRoot: process.argv[2] });"
            "let syn = null, env = null;"
            "try { parseYaml('a: [1, 2', { filePath: 'x.yaml', projectRoot: process.argv[2] }); } catch (e) { syn = e.category; }"
            "try { parseYaml('a: 1', { projectRoot: process.argv[3] }); } catch (e) { env = e.category; }"
            "console.log(JSON.stringify({ empty, syn, env }));"
        )
        r_y = run_clean(["node", "--input-type=module", "-e", yaml_probe, str(yaml_mjs), str(ws), str(no_fw)], ws)
        self.assertEqual(0, r_y.returncode, r_y.stdout + r_y.stderr)
        self.assertEqual({"empty": {}, "syn": "syntax", "env": "environment"}, json.loads(r_y.stdout))

    def test_s07_adapter_contract_bridge_dedup_purpose_and_demo_fetch(self) -> None:
        """S07：桥路径去重保各 adapter 选择、adapt-scan --purpose 透传与拒未知、旧/空对接合同拦截、初建知识优先旧登记不自动 true、真实 demo story.js 接通 S02 取材。"""
        ws = self.root / "s07-ws"
        make_consumer(ws, "S07Proj", ["codex", "opencode"])
        link_framework(ws)
        init_commit(ws)
        inst = pub.install_extension(DEV_SOURCE, ws)
        self.assertEqual("installed", inst.status, inst.problems)
        ext = ws / "doc/extensions/devops"
        entries_mjs = ext / "base/skills/story-adaptation/scripts/entries.mjs"
        scan_mjs = ext / "base/skills/story-adaptation/scripts/adapt-scan.mjs"

        # 1) 桥路径去重且保留 bridge_adapters 逐 adapter 状态
        ent_raw = run_clean(["node", str(entries_mjs), "--project-root", str(ws), "--action", "check"], ws)
        self.assertEqual(0, ent_raw.returncode, ent_raw.stdout + ent_raw.stderr)
        ent = json.loads(ent_raw.stdout)
        self.assertEqual(len(ent["present_bridges"]), len(set(ent["present_bridges"])), "present_bridges 必须去重")
        self.assertTrue(len(ent["bridge_adapters"]) >= 1, ent["bridge_adapters"])

        # 2) adapt-scan --purpose 透传给 entries.mjs：general 通过、validation 报缺、误拼退出 2 不伪报 corrupt_manifest
        st_gen = run_clean(["node", str(scan_mjs), "--status", "--target", str(ws), "--purpose", "general"], ws)
        self.assertEqual("general", json.loads(st_gen.stdout)["entries"]["purpose"])
        st_val = run_clean(["node", str(scan_mjs), "--status", "--target", str(ws), "--purpose", "validation"], ws)
        self.assertEqual(1, st_val.returncode)
        st_val_doc = json.loads(st_val.stdout)
        self.assertEqual("validation", st_val_doc["entries"]["purpose"])
        self.assertEqual("binding_unavailable", st_val_doc["entries"]["status"])
        st_bad = run_clean(["node", str(scan_mjs), "--status", "--target", str(ws), "--purpose", "bogus_p"], ws)
        self.assertEqual(2, st_bad.returncode, st_bad.stdout + st_bad.stderr)
        self.assertEqual("input", json.loads(st_bad.stdout)["error"]["category"])

        # 3) syncBizKnowledgeManifest：优先沿用旧 knowledge/manifest.yaml 的 false 与顺序，无旧登记时不自动标 true
        leg_dir = ws / "doc/extensions/knowledge"
        (leg_dir / "facts").mkdir(parents=True, exist_ok=True)
        (leg_dir / "facts/k-on.md").write_text("---\nname: On\nkind: facts\nform: facets\napplies_when: 开\n---\n\n## 面\n\n开。\n", encoding="utf-8")
        (leg_dir / "facts/k-off.md").write_text("---\nname: Off\nkind: facts\nform: facets\napplies_when: 关\n---\n\n## 面\n\n关。\n", encoding="utf-8")
        (leg_dir / "facts/k-unconf.md").write_text("---\nname: Unconf\nkind: facts\nform: facets\napplies_when: 待定\n---\n\n## 面\n\n待定。\n", encoding="utf-8")
        (leg_dir / "manifest.yaml").write_text(
            "entries:\n  - {path: facts/k-off.md, enabled: false}\n  - {path: facts/k-on.md, enabled: true}\n",
            encoding="utf-8",
        )
        p_app = run_clean(["node", str(scan_mjs), "--apply", "--target", str(ws)], ws)
        self.assertEqual(1, p_app.returncode, "存在未确认候选 k-unconf.md 时 --apply 应列明待确认")
        self.assertIn("facts/k-unconf.md", p_app.stderr)
        biz_mf = yaml.safe_load((ext / "knowledge/manifest.yaml").read_text(encoding="utf-8"))
        self.assertEqual([
            {"path": "facts/k-off.md", "enabled": False},
            {"path": "facts/k-on.md", "enabled": True},
        ], biz_mf["entries"], "旧登记顺序与 enabled:false 须完整保留，未确认候选不得自动 true")
        self.assertTrue((leg_dir / "facts/k-unconf.md").is_file(), "未确认候选旧源不得提前清理")
        self.assertFalse((leg_dir / "facts/k-on.md").exists(), "已由旧登记确认且同字节迁入的旧源可清理")

        # 4) R07 / 会审 C：删除源码猜测后，只读扫描仅核文件在场/空/缺失，按用途分流，实际契约仅由真实使用入口判定
        ad_dir = ext / "adapters/scripts"
        ad_dir.mkdir(parents=True, exist_ok=True)
        # 4a) 未知用途在直接模块调用与 CLI 均拒绝（绝不回退 general）
        direct_bad = run_clean([
            "node", "-e",
            "const u=require('node:url').pathToFileURL(process.argv[1]).href;"
            "import(u).then(m=>{try{m.evaluateAdapterContract(process.argv[2],'doc/extensions',{purpose:'bogus_x'});"
            "console.log('NO_THROW');process.exit(1);}catch(e){console.log(e.message);}});",
            str(ext / "base/skills/story-adaptation/scripts/adapter-contract.mjs"),
            str(ext),
        ], ws)
        self.assertEqual(0, direct_bad.returncode, direct_bad.stdout + direct_bad.stderr)
        self.assertIn("不支持的 --purpose", direct_bad.stdout)

        # 4b) 无渠道用途（general / local_story / usage）在缺外部脚本时不阻塞，且绝不伪报 controlled=true
        for p_local in ("general", "local_story", "usage"):
            st_nc = json.loads(run_clean(["node", str(scan_mjs), "--status", "--target", str(ws), "--purpose", p_local], ws).stdout)
            ad_nc = st_nc["target"]["adapters"]
            self.assertEqual("not_required", ad_nc["purpose_evaluation"]["status"], ad_nc)
            self.assertEqual("not_applicable", ad_nc["verification"], ad_nc)
            self.assertNotIn("controlled_contract_verified", ad_nc)
            self.assertEqual([], ad_nc["purpose_evaluation"]["gaps"])
            self.assertFalse(any(r.startswith("adapters:") for r in st_nc["pending_reasons"]), st_nc["pending_reasons"])
        # 显式 --purpose fetch 在缺文件时必须阻断 --check
        chk_fetch_miss = run_clean(["node", str(scan_mjs), "--check", "--target", str(ws), "--purpose", "fetch"], ws)
        self.assertEqual(1, chk_fetch_miss.returncode, chk_fetch_miss.stdout + chk_fetch_miss.stderr)
        self.assertIn("story.js", chk_fetch_miss.stderr)

        # 4c) 仅空白 -> empty（阻断 fetch）；仅注释或仅帮助常量 -> 最多证明文件 present，契约明确 unverified（绝无 static_contract_ok）
        (ad_dir / "story.js").write_text("   \n", encoding="utf-8")
        (ad_dir / "token.js").write_text("process.stdout.write('tok\\n');\n", encoding="utf-8")
        st_empty = json.loads(run_clean(["node", str(scan_mjs), "--status", "--target", str(ws), "--purpose", "fetch"], ws).stdout)
        self.assertEqual("partial", st_empty["target"]["adapters"]["status"], st_empty["target"]["adapters"])
        self.assertEqual("empty", st_empty["target"]["adapters"]["files"]["story"])
        self.assertFalse(st_empty["target"]["adapters"]["purpose_evaluation"]["files_ready"])
        self.assertEqual(1, run_clean(["node", str(scan_mjs), "--check", "--target", str(ws), "--purpose", "fetch"], ws).returncode)

        (ad_dir / "story.js").write_text("// fetch --batch-dir\n/* only comments */\n", encoding="utf-8")
        st_comment_only = json.loads(run_clean(["node", str(scan_mjs), "--status", "--target", str(ws), "--purpose", "fetch"], ws).stdout)
        ad_co = st_comment_only["target"]["adapters"]
        self.assertEqual("present", ad_co["files"]["story"], ad_co)
        self.assertEqual("unverified", ad_co["verification"], ad_co)
        self.assertNotIn("static_contract_ok", json.dumps(ad_co))
        self.assertNotIn("controlled_contract_verified", ad_co)

        # 会审 C 原反例：仅含帮助常量数组与打印帮助的 token.js -> 文件 present，契约 unverified；由真实 story-cli init 暴露回件错
        (ad_dir / "story.js").write_text("const HELP = ['fetch', '--batch-dir']; console.log(HELP.join(' '));\n", encoding="utf-8")
        (ad_dir / "token.js").write_text("console.log('help: token');\n", encoding="utf-8")
        st_help = json.loads(run_clean(["node", str(scan_mjs), "--status", "--target", str(ws), "--purpose", "fetch"], ws).stdout)
        self.assertEqual("present", st_help["target"]["adapters"]["status"], st_help["target"]["adapters"])
        self.assertEqual("unverified", st_help["target"]["adapters"]["verification"], st_help["target"]["adapters"])
        self.assertTrue(any(a["kind"] == "contract_unverified" and a["purpose"] == "fetch" for a in st_help["target"]["adapters"]["advisories"]))
        cli_mjs = ext / "base/skills/story/scripts/core/story-cli.mjs"
        p_bad_init = subprocess.run(
            ["node", str(cli_mjs), "init", "AR90006", "--json"],
            cwd=str(ws), env={**os.environ, "STORY_REQUIREMENT_SYSTEM_DIR": str(REPO_ROOT / "test/requirement-system")},
            capture_output=True, text=True, encoding="utf-8",
        )
        self.assertNotEqual(0, p_bad_init.returncode, p_bad_init.stdout + p_bad_init.stderr)
        bad_init_doc = json.loads(p_bad_init.stdout)
        self.assertFalse(bad_init_doc["ok"], bad_init_doc)

        # 4d) 缺 archive.js（具备 story.js/token.js/restore.js）：只阻断 archive，绝不影响 general / local_story / fetch / restore
        demo_adapters = REPO_ROOT / "demo/doc/extensions/devops/adapters/scripts"
        for js_file in demo_adapters.glob("*.js"):
            shutil.copy2(js_file, ad_dir / js_file.name)
        (ad_dir / "archive.js").unlink()
        for ok_p in ("general", "local_story", "fetch", "restore"):
            st_p = json.loads(run_clean(["node", str(scan_mjs), "--status", "--target", str(ws), "--purpose", ok_p], ws).stdout)
            self.assertTrue(st_p["target"]["adapters"]["purpose_evaluation"]["files_ready"], (ok_p, st_p["target"]["adapters"]))
            self.assertFalse(any(r.startswith("adapters:") for r in st_p["pending_reasons"]), (ok_p, st_p["pending_reasons"]))
        st_arch_miss = json.loads(run_clean(["node", str(scan_mjs), "--status", "--target", str(ws), "--purpose", "archive"], ws).stdout)
        self.assertEqual("partial", st_arch_miss["target"]["adapters"]["status"], st_arch_miss["target"]["adapters"])
        self.assertFalse(st_arch_miss["target"]["adapters"]["purpose_evaluation"]["files_ready"])
        self.assertIn("archive.js", st_arch_miss["target"]["adapters"]["purpose_evaluation"]["missing_files"])
        self.assertEqual(1, run_clean(["node", str(scan_mjs), "--check", "--target", str(ws), "--purpose", "archive"], ws).returncode)

        # 4e) 补回完整主仓 demo 真实对接脚本后：文件均 present、契约仍诚实标 unverified，经真实目录 story-cli init + 读回验证
        shutil.copy2(demo_adapters / "archive.js", ad_dir / "archive.js")
        st_ok = json.loads(run_clean(["node", str(scan_mjs), "--status", "--target", str(ws), "--purpose", "fetch"], ws).stdout)
        self.assertEqual("present", st_ok["target"]["adapters"]["status"], st_ok["target"]["adapters"])
        self.assertEqual("unverified", st_ok["target"]["adapters"]["verification"], st_ok["target"]["adapters"])
        self.assertTrue(st_ok["target"]["adapters"]["by_purpose"]["archive"]["files_ready"])
        self.assertTrue(st_ok["target"]["adapters"]["by_purpose"]["restore"]["files_ready"])
        self.assertTrue(st_ok["target"]["adapters"]["by_purpose"]["local_story"]["files_ready"])
        self.assertEqual("not_applicable", st_ok["target"]["adapters"]["by_purpose"]["local_story"]["verification"])

        # 实测主仓 demo story.js 通过 S02 story-cli init (materials.acquire) 真实目录取 AR90006 并读回
        env_sys = {**os.environ, "STORY_REQUIREMENT_SYSTEM_DIR": str(REPO_ROOT / "test/requirement-system")}
        p_init = subprocess.run(
            ["node", str(cli_mjs), "init", "AR90006", "--json"],
            cwd=str(ws), env=env_sys, capture_output=True, text=True, encoding="utf-8",
        )
        self.assertEqual(0, p_init.returncode, p_init.stdout + p_init.stderr)
        init_doc = json.loads(p_init.stdout)
        self.assertTrue(init_doc["ok"], init_doc)
        self.assertGreaterEqual(len(init_doc["items"]), 1)
        self.assertTrue((ws / init_doc["items"][0]["original_path"]).is_file())
