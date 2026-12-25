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
from ext_workspace import (  # noqa: E402
    AWAITING_HOST, HOST_READS_PUBLICLY,
    DEV_SOURCE, ENTERPRISE_SOURCE, FULL_PACKAGE, PROJECT_KNOWLEDGE, MaterialTalk, framework_under_test, link_framework, set_binding)

HARNESS = framework_under_test() / "harness"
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

        intranet, enterprise = self.root / "intranet-release", self.root / "enterprise"
        # 企业目录是内网自己的：清单片段、对接脚本（含内部依赖模块）、企业知识与成文政策
        shutil.copytree(ENTERPRISE_SOURCE / "adapters", enterprise / "adapters")
        shutil.copy2(ENTERPRISE_SOURCE / "enterprise.yaml", enterprise)
        adapters = enterprise / "adapters" / "scripts"
        before_sha = tree(enterprise / "adapters")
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
            files = pub.pack_external_base(DEV_SOURCE, self.root / f"base-{round_no}")
            packed = pub.pack_full(self.root / f"base-{round_no}", enterprise, intranet)
            self.assertEqual(sorted([*files, *(f"adapters/{rel}" for rel in before_sha)]), sorted(packed))
            if round_no == 1:
                self.assertIn("manifest.yaml", files)
                self.assertFalse(any(f.endswith(".gitignore") for f in files), "已退出的 .gitignore 漏进外网包")
                self.assertFalse(any("examples/" in f or f.endswith("/examples") for f in files), "已退出的 examples/ 漏进外网包")
                self.assertFalse(any(f.startswith(("knowledge/", "base/knowledge/", "devops/knowledge/")) for f in files), "demo 知识漏进外网包")
                self.assertFalse(any("adapters/" in f for f in files), "替身 adapters 漏进外网包")
                self.assertFalse((DEV_SOURCE / "manifest.yaml").exists(), "旧顶层 extensions/manifest.yaml 应已退出")
                self.assertFalse((DEV_SOURCE / "knowledge").exists(), "旧顶层 extensions/knowledge 应已迁至 test/fixtures")
                self.assertFalse((DEV_SOURCE / "hooks").exists(), "旧顶层 extensions/hooks 应已退出")
            self.assertEqual(before_sha, tree(intranet / "adapters"), f"第 {round_no} 轮内网组包改写了 adapters")
            self.assertEqual(before_sha, tree(enterprise / "adapters"))

            # 业务机接收同一内网发行：装到的插件树与发行件逐文件同字节，adapters 是内网原字节
            r_inst = run_clean(["node", "-r", REG_TS, EXT_TS, "install", "--project-root", str(biz),
                                "--source", str(intranet)], HARNESS)
            self.assertEqual(0, r_inst.returncode, r_inst.stdout + r_inst.stderr)
            self.assertEqual(sorted(files), sorted(["manifest.yaml", *(f"base/{rel}" for rel in tree(biz_devops / "base"))]),
                             "业务机装的不是内网这一版发行件")
            for rel in packed:
                self.assertEqual((intranet / rel).read_bytes(), (biz_devops / rel).read_bytes(), rel)
            host_files = yaml.safe_load((biz / "doc/extensions/manifest.yaml").read_text(encoding="utf-8"))["plugins"]["devops"]["files"]
            self.assertEqual({rel: sha256_file(intranet / rel) for rel in packed}, host_files, "adapters 必须全部登记归属")
            self.assertEqual(before_sha, tree(biz_devops / "adapters"), f"第 {round_no} 轮业务安装后的 adapters 不是内网原字节")
            if round_no == 1:
                # 业务工程保留自己的知识与登记，安装和升级都不碰
                shutil.copytree(PROJECT_KNOWLEDGE, biz_devops / "knowledge")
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

        # 项目清单只登记工程自己的条目，企业条目只在企业清单里；两处都读得全
        st = json.loads(run_clean(["node", str(scan), "--status"], biz).stdout)
        self.assertEqual({"fetch": True, "archive": True, "restore": True}, {k: v["ready"] for k, v in st["adapters"].items()})
        self.assertEqual(["enterprise", "project"], [s["source"] for s in st["knowledge"]["sources"]])
        self.assertEqual({"ok"}, {s["state"] for s in st["knowledge"]["sources"]}, st["knowledge"]["sources"])
        self.assertEqual([f"devops/knowledge/{p}" for p in entries_round1], st["knowledge"]["files"])
        self.assertTrue(all((biz_devops / "knowledge" / p).is_file() for p in entries_round1))
        self.assertEqual(([], []), (st["pending_knowledge_registration"], st["knowledge_migration_conflicts"]))
        self.assertFalse((biz_devops / "base" / "adapters").exists(), "通用包把对接替身装进业务仓了")
        self.assertFalse((biz_devops / "base" / "knowledge").exists(), "通用包把知识样例装进业务仓了")
        self.assertFalse(any("adapters/" in rel for rel in tree(biz_devops / "base")))
        self.assertTrue((biz_devops / "base" / "skills" / "story" / "scripts" / "core").is_dir())
        plugin_text = (biz_devops / "manifest.yaml").read_text(encoding="utf-8")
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
        init_commit(repo)

        # 2) 人工暂存旧 knowledge/，清理旧 1.x 扩展目录与旧桥，再原生 init + install，随后放回旧 knowledge/ 进 adapt。对接脚本随完整包到位
        biz_adapters = ext / "devops" / "adapters" / "scripts"
        saved_k = self.root / "saved-knowledge"
        shutil.copytree(ext / "knowledge", saved_k)
        shutil.rmtree(ext)
        for old_bridge in (repo / ".opencode/skill/story/SKILL.md", repo / ".claude/commands/story.md"):
            if old_bridge.is_file():
                old_bridge.unlink()
        run_clean(["git", "add", "-A"], repo)
        run_clean(["git", "-c", "user.email=t@example.com", "-c", "user.name=Test", "commit", "-q", "-m", "manual legacy cleanup"], repo)

        # 3) 原生 extension.ts init + install 完整包，再放回旧 knowledge/ 后跑 --apply 迁入
        r_init = run_clean(["node", "-r", REG_TS, EXT_TS, "init", "--project-root", str(repo)], HARNESS)
        self.assertEqual(0, r_init.returncode, r_init.stdout + r_init.stderr)
        vendor = self.root / "vendor" / "devops"
        shutil.copytree(FULL_PACKAGE, vendor)
        r_inst = run_clean(["node", "-r", REG_TS, EXT_TS, "install", "--project-root", str(repo),
                            "--source", str(vendor)], HARNESS)
        self.assertEqual(0, r_inst.returncode, r_inst.stdout + r_inst.stderr)
        shutil.copytree(saved_k, ext / "knowledge")
        ad_sha = {n: sha256_file(FULL_PACKAGE / "adapters/scripts" / n) for n in ("story.js", "token.js")}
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

        # 仅外层旧目录 adapters/scripts/ 存在时，当前 devops/adapters/scripts 仍报缺（不 fallback），受管文件缺失一并列出
        saved_biz_ad = self.root / "saved-biz-ad-check"
        shutil.copytree(biz_adapters, saved_biz_ad)
        shutil.rmtree(biz_adapters)
        leg_ad = ext / "adapters/scripts"
        leg_ad.mkdir(parents=True, exist_ok=True)
        (leg_ad / "story.js").write_text("// legacy\n", encoding="utf-8")
        (leg_ad / "token.js").write_text("// legacy\n", encoding="utf-8")
        try:
            st_leg_ad = json.loads(run_clean(["node", str(scan), "--status", "--target", str(repo)], repo).stdout)
            self.assertEqual([{"file": f"adapters/scripts/{n}", "state": "missing"} for n in ("story.js", "token.js")],
                             st_leg_ad["adapters"]["fetch"]["problems"])
            self.assertIn("adapters/scripts/story.js", [f["path"] for f in st_leg_ad["entries"]["drifted_files"]])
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
        self.assertEqual([], st_doc["knowledge_migration_conflicts"])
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

        # 5) 同一来源原生续升：业务知识清单逐字节保留，对接脚本仍是包内原件
        import re as _re
        mf_before = biz_mf.read_bytes()
        v_mf = vendor / "manifest.yaml"
        v_mf.write_text(_re.sub(r'^version:.*$', 'version: "3.0.0.1-rc.2"', v_mf.read_text(encoding="utf-8"), count=1, flags=_re.M),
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

    @unittest.skipUnless(HOST_READS_PUBLICLY, AWAITING_HOST)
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
        declared = yaml.safe_load((DEV_SOURCE / "devops/manifest.yaml").read_text(encoding="utf-8"))["bindings"]
        additions = tuple(sorted(set(declared) - set(before)))
        default_on_additions = tuple(b for b in additions if declared[b]["enabled_by_default"])
        self.assertEqual({"story-validation"}, set(additions) - set(default_on_additions))
        self.assertIn("blueprint-fetch-source", additions)
        retained = repo / "doc/features/old/request.md"
        retained.parent.mkdir(parents=True)
        retained.write_text("已受理", encoding="utf-8")
        other = repo / ".claude/skills/custom/SKILL.md"
        other.parent.mkdir(parents=True)
        other.write_text("自有入口", encoding="utf-8")

        # 在 2.0.9 目标仓加入人工编辑的 security-privacy.md 与停用的知识条目。旧对接脚本本来就在，没有登记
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

        # 确认 2.0.9 状态存在 overlay 文件，随后原生升级到当前开发源的基础包
        self.assertTrue((ext / "base" / "rules" / "coding-rules.overlay.yaml").is_file())
        unapproved = self.root / "no-change"
        shutil.copytree(repo, unapproved, ignore=shutil.ignore_patterns("framework"))
        link_framework(unapproved)
        pending = pub.install_extension(DEV_SOURCE, unapproved)
        self.assertEqual("installed", pending.status, pending.problems)
        self.assertEqual(len(additions), len([w for w in pending.warnings if w.startswith("新增未调度")]))
        self.assertEqual("binding_unavailable", pending.effective["status"], "随包必需项未获准启用：已装，未生效")
        check = unapproved / "doc/extensions/devops/base/skills/story-adaptation/scripts/entries.mjs"
        unavailable = run_clean(["node", str(check), "--action", "check", "--project-root", str(unapproved)], unapproved)
        self.assertEqual(0, unavailable.returncode, unavailable.stderr)
        self.assertEqual("binding_unavailable", json.loads(unavailable.stdout)["status"])
        self.assertEqual(4, len(json.loads(unavailable.stdout)["active_bindings"]))
        upgraded = pub.install_extension(DEV_SOURCE, repo, enable_new=default_on_additions)
        self.assertEqual("installed", upgraded.status, upgraded.problems)
        old_rows = upgraded.install_receipt["inspection"]["rows"]
        self.assertEqual(4, sum(row.get("ability") == "devops" and bool(row.get("bindingId"))
                                and row["state"] == "scheduled" for row in old_rows))
        self.assertEqual(set(default_on_additions), {line.split("/")[-1] for line in upgraded.written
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
        self.assertNotIn("base/skills/story/phases/update.md", delivered["routes"])
        from test_knowledge_task import guided_manifests
        guide, (actual_manifest,) = guided_manifests(repo, delivered["routes"])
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
        self.assertEqual("ready", ent["status"], ent["problems"])
        self.assertEqual(([], [], []), (ent["problems"], ent["broken_bindings"], ent["drifted_files"]))
        self.assertIsNone(ent["policy_conflict"], "基础包没有成文政策，谈不上冲突")
        active_ids = {b["id"] for b in ent["active_bindings"]}
        self.assertEqual(
            {*default_on_additions, "blueprint-knowledge",
             "coding-author-knowledge", "ut-author-knowledge", "testing-author-knowledge"},
            active_ids,
        )
        self.assertEqual(["story-validation"], [b["id"] for b in ent["unselected_bindings"]])

        r_st = run_clean(["node", str(scan_mjs), "--status", "--target", str(repo)], repo)
        self.assertEqual(0, r_st.returncode, r_st.stdout + r_st.stderr)
        st = json.loads(r_st.stdout)
        self.assertEqual(ent, st["entries"], "安装状态只有一份算法")
        self.assertEqual(["reviewed_knowledge_digest", "reviewed_enterprise_digest"],
                         [k for k, v in st["knowledge"]["registered"].items() if v is None], "旧游标只有版本号，内容结论还没有登记过")
        enterprise_source = st["knowledge"]["sources"][0]
        self.assertEqual(("enterprise", "absent"), (enterprise_source["source"], enterprise_source["state"]))
        self.assertIn("没有使用", enterprise_source["note"], "基础包旁边的旧对接目录要说明没有使用")
        self.assertFalse((ext / "base/skills/story-adaptation/reference/upgrade-changes.md").exists(), "R18: upgrade-changes.md 应已退出发布包")
        r_chk = run_clean(["node", str(scan_mjs), "--check", "--target", str(repo)], repo)
        self.assertIn(r_chk.returncode, (0, 1))
        self.assertEqual(snap_before, tree_snapshot(repo), "只读检查（entries / --status / --check）严禁修改任何文件")

        def expect_status(status):
            check = ["node", str(entries_mjs), "--project-root", str(repo), "--action", "check"]
            snap = tree_snapshot(repo)
            found = run_clean(check, repo)
            plain = run_clean(check + ["--text"], repo)
            self.assertEqual((0, 0), (found.returncode, plain.returncode), found.stdout + found.stderr)
            doc = json.loads(found.stdout)
            self.assertEqual(status, doc["status"], doc)
            self.assertEqual(status, plain.stdout.splitlines()[0])
            for issue in doc["problems"]:
                self.assertIn(issue, plain.stdout)
            scan = run_clean(["node", str(scan_mjs), "--status", "--target", str(repo)], repo)
            self.assertEqual(0, scan.returncode, scan.stdout + scan.stderr)
            self.assertEqual(doc, json.loads(scan.stdout)["entries"])
            self.assertEqual(snap, tree_snapshot(repo))
            return doc

        # 项目知识清单坏了只说知识坏，安装、取件和归档的状态不受牵连
        biz_mf.write_text("entries: [", encoding="utf8")
        expect_status("ready")
        broken_k = json.loads(run_clean(["node", str(scan_mjs), "--status", "--target", str(repo)], repo).stdout)
        self.assertEqual(("invalid", False), (broken_k["knowledge"]["sources"][1]["state"], broken_k["adaptation_complete"]))
        biz_mf.write_text(biz_mf_text, encoding="utf8")
        bridge = repo / ".dsh/skills/story/SKILL.md"
        original_bridge = bridge.read_bytes()
        bridge.unlink()
        expect_status("missing_bridge")
        bridge.write_bytes(original_bridge)

        # 4) 修改已启用绑定引用的文件后，entries.mjs 必须指到那一项绑定
        coding_author = ext / "base" / "hooks" / "coding" / "author.md"
        orig_coding = coding_author.read_bytes()
        coding_author.write_bytes(orig_coding + b"\n<!-- tampered -->\n")
        tamper_doc = expect_status("binding_drift")
        self.assertEqual([("coding-author-knowledge", "base/hooks/coding/author.md", "changed")],
                         [(b["binding"], b["path"], b["state"]) for b in tamper_doc["broken_bindings"]])
        coding_author.write_bytes(orig_coding)

        # 重办不把明确停用的同名入口重新打开。
        disable_one = run_clean(["node", "-r", REG_TS, EXT_TS, "disable", "--project-root", str(repo),
                                 "--ability", "devops", "--binding", "blueprint-fetch-source"], HARNESS)
        self.assertEqual(0, disable_one.returncode, disable_one.stderr)
        again = pub.install_extension(DEV_SOURCE, repo, enable_new=default_on_additions)
        self.assertEqual("installed", again.status, again.problems)
        self.assertFalse(any(line.startswith("enable ") for line in again.written))
        inactive = expect_status("binding_unavailable")
        self.assertIn("enable --ability devops --binding blueprint-fetch-source", " ".join(inactive["problems"]))
        self.assertEqual(active_ids - {"blueprint-fetch-source"}, {b["id"] for b in inactive["active_bindings"]})

        # 换装完整包：没有登记的旧对接脚本占着同一路径，安装停下，双方原样保留。工程负责人移走旧件后再装。
        blocked = pub.install_extension(FULL_PACKAGE, repo)
        self.assertNotEqual("installed", blocked.status)
        self.assertIn("adapters", " ".join(blocked.problems))
        self.assertEqual(owned, {path: path.read_bytes() for path in owned})
        self.assertEqual(ent["version"], expect_status("binding_unavailable")["version"], "被拒的安装改动了现有版本")
        shutil.move(ext / "adapters", self.root / "old-adapters")
        full = pub.install_extension(FULL_PACKAGE, repo)
        self.assertEqual("installed", full.status, full.problems)
        self.assertEqual(biz_mf_text.encode(), biz_mf.read_bytes().replace(b"\r\n", b"\n"))

        # 有了随包渠道：原生取材时点认得出这条渠道。没选过先拦；选过了但宿主没有交来核实结果，照样停住，不自己找证据放行。
        enable = run_clean(["node", "-r", REG_TS, EXT_TS, "enable", "--project-root", str(repo),
                            "--ability", "devops", "--binding", "blueprint-fetch-source"], HARNESS)
        self.assertEqual(0, enable.returncode, enable.stderr)
        system = REPO_ROOT / "test/requirement-system"

        def acquire() -> str:
            got = run_clean(["node", "-r", REG_TS, "-e", """
              const [projectRoot, system] = process.argv.slice(1);
              process.env.STORY_REQUIREMENT_SYSTEM_DIR = system;
              const api = require('./scripts/utils/design-source-acquisition');
              const ctx = {projectRoot, frameworkRoot: projectRoot + '/framework', blueprintId: 'AR90006',
                reportDir: projectRoot + '/doc/reports/request/upgrade/component-design',
                requestFile: projectRoot + '/doc/reports/request/upgrade/component-design/request.json'};
              const source = api.resolveDesignSourceSelection(ctx, {locator:'AR90006'}, '请开发 AR90006');
              ctx.intake = {session_ref:'s1#u1', user:{id:'u1'}, design_intent:{source, blueprint_id:ctx.blueprintId, evidence:{user_id:'request'}}};
              api.acquireExternalDesignSource(ctx, {persist() {}}).then(result => console.log(JSON.stringify(result)));
            """, str(repo), str(system)], HARNESS)
            self.assertEqual(0, got.returncode, got.stderr)
            return json.loads(got.stdout).get("waiting", {}).get("reason")

        self.assertEqual("source_selection_required", acquire())
        self.assertFalse((repo / "doc/features/AR90006").exists())
        talk = MaterialTalk(repo, "AR90006", "doc/reports/request/upgrade/component-design/request.json", env={"STORY_REQUIREMENT_SYSTEM_DIR": str(system)})
        (repo / talk.request).write_text(json.dumps({"phase": "component-design", "intake_context": {"session_ref": "s1#u1", "user": {"id": "u1"}}}), encoding="utf-8")
        batch = talk.take()
        self.assertIn((system / "AR90006/design.md").read_bytes(), [(repo / item["original_path"]).read_bytes() for item in batch["items"]])
        self.assertTrue(talk.answer()["confirmation"]["applied"])
        self.assertEqual("confirmation_unverified", acquire())

        # 5) 禁用插件时 entries.mjs 准确报 disabled 且绑定不装载
        r_dis = run_clean(["node", "-r", REG_TS, EXT_TS, "disable", "--project-root", str(repo), "--ability", "devops"], HARNESS)
        self.assertEqual(0, r_dis.returncode, r_dis.stdout + r_dis.stderr)
        r_ent_dis = run_clean(["node", str(entries_mjs), "--project-root", str(repo), "--action", "check"], repo)
        self.assertEqual(0, r_ent_dis.returncode, r_ent_dis.stderr)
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
        self.assertEqual(0, r_bad.returncode, r_bad.stdout + r_bad.stderr)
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

    @unittest.skipUnless(HOST_READS_PUBLICLY, AWAITING_HOST)
    def test_s04_non_default_root_keeps_choices_across_upgrade(self) -> None:
        """非默认 extension_dir=pkg：首装只调度默认开启的绑定，停用非必需项不算故障，同号异内容拒绝升级，升级保留每项启停，yaml 三分返回。"""
        # 1) 非默认扩展根 pkg：原生安装完整包 -> 默认关闭的三项各自说明，不影响安装状态
        ws = self.root / "s04-pkg"
        ws.mkdir()
        link_framework(ws)
        cfg = json.loads((ws / "framework.config.json").read_text(encoding="utf-8"))
        cfg.setdefault("paths", {})["extension_dir"] = "pkg"
        (ws / "framework.config.json").write_text(json.dumps(cfg, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

        res = pub.install_extension(FULL_PACKAGE, ws)
        self.assertEqual("installed", res.status, res.problems)
        entries_mjs = ws / "pkg/devops/base/skills/story-adaptation/scripts/entries.mjs"
        declared = yaml.safe_load((FULL_PACKAGE / "manifest.yaml").read_text(encoding="utf-8"))["bindings"]
        default_on = {b for b, d in declared.items() if d["enabled_by_default"]}

        def entries() -> dict:
            chk = run_clean(["node", str(entries_mjs), "--project-root", str(ws), "--action", "check"], ws)
            self.assertEqual(0, chk.returncode, chk.stdout + chk.stderr)
            return json.loads(chk.stdout)

        def active(doc: dict) -> set[str]:
            return {b["id"] for b in doc["active_bindings"]}

        first = entries()
        self.assertEqual(("ready", []), (first["status"], first["problems"]))
        self.assertEqual(default_on, active(first))
        self.assertEqual({"story-archive-action", "story-validation"}, {b["id"] for b in first["unselected_bindings"]})
        self.assertIsNone(first["policy_conflict"])
        set_binding(ws, "story-policy", False)
        self.assertEqual("story-policy", entries()["policy_conflict"]["binding"])
        set_binding(ws, "story-policy")

        # 归档须先显式启用才在调度；再停用，或停用一项非必需能力，安装状态都仍是就绪
        set_binding(ws, "story-archive-action")
        self.assertEqual(default_on | {"story-archive-action"}, active(entries()))
        set_binding(ws, "usage-entry", False)
        chosen = entries()
        self.assertEqual(("ready", (default_on | {"story-archive-action"}) - {"usage-entry"}), (chosen["status"], active(chosen)))

        # 2) 同号异内容不得静默覆盖升级（R02）
        changed = self.root / "changed-src"
        shutil.copytree(FULL_PACKAGE, changed)
        skill_f = changed / "base/skills/story/SKILL.md"
        skill_f.write_text(skill_f.read_text(encoding="utf-8") + "\n<!-- modified same version -->\n", encoding="utf-8")
        res_same = pub.install_extension(changed, ws)
        self.assertNotEqual("installed", res_same.status, "同号异内容必须拒绝覆盖升级")

        # 3) 版本递增后同一内容可以升级：人工打开的归档和关掉的使用入口都原样保留
        mf_path = changed / "manifest.yaml"
        mf_text = mf_path.read_text(encoding="utf-8")
        version = yaml.safe_load(mf_text)["version"]
        mf_path.write_text(mf_text.replace(version, "3.0.0.1-rc.2", 1), encoding="utf-8")
        upgraded = pub.install_extension(changed, ws)
        self.assertEqual("installed", upgraded.status, upgraded.problems)
        after = entries()
        self.assertEqual("3.0.0.1-rc.2", after["version"])
        self.assertEqual(active(chosen), active(after), "升级改动了工程自己的启停选择")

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

    @unittest.skipUnless(HOST_READS_PUBLICLY, AWAITING_HOST)
    def test_s07_adapter_files_bridge_dedup_and_real_fetch(self) -> None:
        """桥路径去重保各 adapter 选择、已退出的 --purpose 拒收、对接文件按用途分别报、初建知识优先旧登记不自动 true、随包 story.js 真实取材。"""
        ws = self.root / "s07-ws"
        make_consumer(ws, "S07Proj", ["codex", "opencode"])
        link_framework(ws)
        init_commit(ws)
        inst = pub.install_extension(FULL_PACKAGE, ws)
        self.assertEqual("installed", inst.status, inst.problems)
        ext = ws / "doc/extensions/devops"
        entries_mjs = ext / "base/skills/story-adaptation/scripts/entries.mjs"
        scan_mjs = ext / "base/skills/story-adaptation/scripts/adapt-scan.mjs"

        def status() -> dict:
            proc = run_clean(["node", str(scan_mjs), "--status", "--target", str(ws)], ws)
            self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
            return json.loads(proc.stdout)

        # 1) 桥路径去重且保留 bridge_adapters 逐 adapter 状态
        ent_raw = run_clean(["node", str(entries_mjs), "--project-root", str(ws), "--action", "check"], ws)
        self.assertEqual(0, ent_raw.returncode, ent_raw.stdout + ent_raw.stderr)
        ent = json.loads(ent_raw.stdout)
        self.assertEqual(len(ent["present_bridges"]), len(set(ent["present_bridges"])), "present_bridges 必须去重")
        self.assertTrue(len(ent["bridge_adapters"]) >= 1, ent["bridge_adapters"])

        # 2) 状态不再按用途分流：误传 --purpose 明确拒收，不当成别的模式
        st_bad = run_clean(["node", str(scan_mjs), "--status", "--target", str(ws), "--purpose", "archive"], ws)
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

        # 4) 只读扫描只核文件在场、空、缺失，不猜内容。能不能用以真实取件为准，提示不得写成已经核过
        ad_dir = ext / "adapters/scripts"
        cli_mjs = ext / "base/skills/story/scripts/core/story-cli.mjs"
        env_sys = {**os.environ, "STORY_REQUIREMENT_SYSTEM_DIR": str(REPO_ROOT / "test/requirement-system")}
        original = {n: (ad_dir / n).read_bytes() for n in ("story.js", "archive.js")}
        ready = status()["adapters"]
        self.assertEqual({"fetch": True, "archive": True, "restore": True}, {k: v["ready"] for k, v in ready.items()})
        self.assertTrue(all(v["note"] == "文件在，未在真实环境核过" for v in ready.values()), ready)

        # 4a) 缺 archive.js 只影响归档，取件与恢复照常；空的 story.js 只影响取件
        (ad_dir / "archive.js").unlink()
        missing = status()
        self.assertEqual({"fetch": True, "archive": False, "restore": True}, {k: v["ready"] for k, v in missing["adapters"].items()})
        self.assertEqual([{"file": "adapters/scripts/archive.js", "state": "missing"}], missing["adapters"]["archive"]["problems"])
        self.assertFalse(any("adapters" in r for r in missing["pending_reasons"]), "渠道文件不参与知识适配结论")
        (ad_dir / "archive.js").write_bytes(original["archive.js"])
        (ad_dir / "story.js").write_text("   \n", encoding="utf-8")
        self.assertEqual([{"file": "adapters/scripts/story.js", "state": "empty"}], status()["adapters"]["fetch"]["problems"])

        # 4b) 只有注释或帮助常量的脚本：扫描说文件在，由真实取件暴露企业能力不可用，不当成本地单
        for body in ("// fetch --batch-dir\n/* only comments */\n", "const HELP = ['fetch', '--batch-dir']; console.log(HELP.join(' '));\n"):
            (ad_dir / "story.js").write_text(body, encoding="utf-8")
            self.assertTrue(status()["adapters"]["fetch"]["ready"])
            p_bad_init = subprocess.run(
                ["node", str(cli_mjs), "init", "AR90006", "--json"], cwd=str(ws), env=env_sys, capture_output=True, text=True, encoding="utf-8",
            )
            self.assertNotEqual(0, p_bad_init.returncode, p_bad_init.stdout + p_bad_init.stderr)
            bad_init_doc = json.loads(p_bad_init.stdout)
            self.assertFalse(bad_init_doc["ok"], bad_init_doc)
            self.assertIn("企业对接当前不可用", json.dumps(bad_init_doc, ensure_ascii=False))
            self.assertFalse((ws / "doc/features/AR90006").exists(), "能力损坏时不得按本地单建目录")
        (ad_dir / "story.js").write_bytes(original["story.js"])

        # 恢复随包原件后经 story-cli init 从模拟目录取 AR90006 并读回
        p_init = subprocess.run(
            ["node", str(cli_mjs), "init", "AR90006", "--json"],
            cwd=str(ws), env=env_sys, capture_output=True, text=True, encoding="utf-8",
        )
        self.assertEqual(0, p_init.returncode, p_init.stdout + p_init.stderr)
        init_doc = json.loads(p_init.stdout)
        self.assertTrue(init_doc["ok"], init_doc)
        self.assertGreaterEqual(len(init_doc["items"]), 1)
        self.assertTrue((ws / init_doc["items"][0]["original_path"]).is_file())
