"""S37：安装启用后自动执行 DevOps 适配准备（activation.steps[prepare-adapt]）与原生全生命周期实证。"""
from __future__ import annotations

import json
import os
import re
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
DEMO_EXT = REPO_ROOT / "demo" / "doc" / "extensions"
FW_SRC = REPO_ROOT / "demo" / "framework"
NPX = "npx.cmd" if os.name == "nt" else "npx"


def _receipt_version(receipt: dict) -> str:
    return next(i["version"] for i in receipt["inspection"]["installations"] if i["ability"] == "devops")


def _dev_version() -> str:
    return str(yaml.safe_load((DEV_EXT / "devops" / "manifest.yaml").read_text(encoding="utf-8"))["version"])


def _set_manifest_version(manifest_path: Path, new_ver: str) -> str:
    raw = manifest_path.read_text(encoding="utf-8")
    old_ver = str(yaml.safe_load(raw)["version"])
    if old_ver == new_ver:
        raise AssertionError(f"模拟升版前后版本相同（{old_ver}），无法证明真实升版")
    updated, count = re.subn(r'^version:\s*".*"$', f'version: "{new_ver}"', raw, count=1, flags=re.M)
    if count != 1:
        raise AssertionError(f"未在 {manifest_path} 替换到唯一 version 行（count={count}）")
    manifest_path.write_text(updated, encoding="utf-8")
    actual = str(yaml.safe_load(manifest_path.read_text(encoding="utf-8"))["version"])
    if actual != new_ver:
        raise AssertionError(f"写回版本校验失败：{actual!r} != {new_ver!r}")
    return old_ver


def _run(cmd: list[str], cwd: Path, env: dict[str, str] | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(
        cmd, cwd=str(cwd), capture_output=True, text=True, encoding="utf-8", errors="replace", check=False, env=env,
    )


def _link_fw(target: Path) -> None:
    dst = target / "framework"
    if dst.exists():
        return
    if os.name == "nt":
        subprocess.run(["cmd", "/c", "mklink", "/J", str(dst), str(FW_SRC)], check=True, capture_output=True)
    else:
        dst.symlink_to(FW_SRC, target_is_directory=True)


def _init_repo(root: Path, adapters: list[str] | None = None) -> None:
    root.mkdir(parents=True, exist_ok=True)
    _link_fw(root)
    (root / "framework.config.json").write_text(
        json.dumps({
            "schema_version": "2.0", "project_name": "S37Target", "profile": "hmos-app", "workflow": "full",
            "materialized_adapters": adapters or ["opencode", "deepseek-harness"],
            "paths": {"extension_dir": "doc/extensions", "features_dir": "doc/features"},
        }, indent=2) + "\n",
        encoding="utf-8",
    )
    _run(["git", "init", "-b", "main"], root)
    _run(["git", "config", "core.autocrlf", "false"], root)
    _run(["git", "config", "user.email", "t@example.local"], root)
    _run(["git", "config", "user.name", "Test"], root)
    _run(["git", "add", "framework.config.json"], root)
    _run(["git", "commit", "-m", "init"], root)


def _ext_cli(repo: Path, *args: str) -> tuple[subprocess.CompletedProcess, dict]:
    import time  # noqa: PLC0415
    harness = repo / "framework" / "harness"
    ts_reg = str(harness / "node_modules" / "ts-node" / "register" / "transpile-only")
    cmd = ["node", "-r", ts_reg, "scripts/extension.ts", *args, "--project-root", str(repo), "--json"]
    proc = _run(cmd, harness)
    # Windows 并发测试下 Defender/索引器偶发短暂锁定新建的 .manifest-upgrades/.incomplete-* 目录导致 EPERM rename；仅对 OS 级瞬时 rename 锁重试
    for _ in range(3):
        if proc.returncode == 0 or os.name != "nt" or "EPERM: operation not permitted, rename" not in (proc.stderr or ""):
            break
        time.sleep(0.4)
        proc = _run(cmd, harness)
    data = {}
    if proc.stdout.strip():
        try:
            data = json.loads(proc.stdout)
        except ValueError:
            data = {"raw_stdout": proc.stdout}
    return proc, data


def _write_valid_review(ext: Path, digest: str, files: list[str]) -> bytes:
    rows = "".join(
        f"    - path: {fp}\n"
        "      granularity: {verdict: PASS, evidence: 核过条目粒度}\n"
        "      fact_use: {verdict: PASS, evidence: 核过工程事实}\n"
        "      duplication: {verdict: PASS, evidence: 核过无重复}\n"
        "      coding_boundary: {verdict: PASS, evidence: 核过不越编码规范边界}\n"
        for fp in files
    )
    p = ext / "devops" / ".adapt" / "knowledge-review.md"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(
        f"# 知识审查报告\n\n```yaml\nknowledge_review:\n  digest: {digest}\n"
        f"  executor: controlled-s37-standin\n  blocking: []\n  unreviewed: []\n  files:\n{rows}```\n",
        encoding="utf-8",
    )
    return p.read_bytes()


class _S37ActivationAutoAdaptBase(unittest.TestCase):
    """覆盖 S37 原生 activation local step、prepare-skill、分流与保持、异常拒绝和桥冲突保护。"""

    @classmethod
    def setUpClass(cls) -> None:
        cls._pkg_tmp = tempfile.TemporaryDirectory(prefix="s37-shared-pkg-")
        cls.pkg = Path(cls._pkg_tmp.name) / "pkg"
        publish_to_demo.pack_external_base(DEV_EXT, cls.pkg)
        assert not (cls.pkg / ".adapt").exists()
        assert not (cls.pkg / ".gitignore").exists()

    @classmethod
    def tearDownClass(cls) -> None:
        cls._pkg_tmp.cleanup()

    def _assert_post_adapt_upgrade_disable_uninstall_lifecycle(
        self, repo: Path, pkg_src: Path, watched: list[Path], snap_bytes: list[bytes],
        work_file: Path, work_bytes: bytes, adapt_gi: Path,
    ) -> None:
        """S44 合并新装与旧版迁入共用的后继同源升版（当前候选→2.0.9）、停用、卸载与 inspect 资产保全断言。"""
        installed_mf = repo / "doc" / "extensions" / "devops" / "manifest.yaml"
        before_ver = str(yaml.safe_load(installed_mf.read_text(encoding="utf-8"))["version"])
        m_src = pkg_src / "manifest.yaml"
        next_ver = "2.0.9"
        old_src_ver = _set_manifest_version(m_src, next_ver)
        self.assertEqual(before_ver, old_src_ver)
        self.assertNotEqual(before_ver, next_ver)

        p_up, d_up = _ext_cli(repo, "install", "--source", str(pkg_src))
        self.assertEqual(0, p_up.returncode, p_up.stdout + p_up.stderr)
        self.assertEqual(next_ver, _receipt_version(d_up), d_up)
        self.assertTrue(d_up["mutation"]["changed"], d_up)
        self.assertEqual(next_ver, yaml.safe_load(installed_mf.read_text(encoding="utf-8"))["version"])
        self.assertEqual(snap_bytes, [p.read_bytes() for p in watched], f"{before_ver}->{next_ver} 升版不得覆盖任何业务资产")
        self.assertEqual(work_bytes, work_file.read_bytes(), f"{before_ver}->{next_ver} 升版不得清理非 activation 的 .adapt/ 工作件")
        self.assertEqual(b"*\n", adapt_gi.read_bytes())

        p_dis, _ = _ext_cli(repo, "disable", "devops")
        self.assertEqual(0, p_dis.returncode, p_dis.stdout + p_dis.stderr)
        self.assertEqual(snap_bytes, [p.read_bytes() for p in watched])
        self.assertEqual(work_bytes, work_file.read_bytes(), "S41 无 local 声明后 disable 保留 .adapt/ 工作件供手工清理")
        self.assertEqual(b"*\n", adapt_gi.read_bytes())
        p_ins_dis, _ = _ext_cli(repo, "inspect")
        self.assertEqual(0, p_ins_dis.returncode, p_ins_dis.stdout + p_ins_dis.stderr)

        p_un, _ = _ext_cli(repo, "uninstall", "devops")
        self.assertEqual(0, p_un.returncode, p_un.stdout + p_un.stderr)
        self.assertEqual(snap_bytes, [p.read_bytes() for p in watched], "正常卸载绝不得删除业务成果")
        self.assertEqual(work_bytes, work_file.read_bytes(), "正常卸载保留非受管 .adapt/ 工作件，明确手工清理边界")
        self.assertEqual(b"*\n", adapt_gi.read_bytes())
        p_ins_un, _ = _ext_cli(repo, "inspect")
        self.assertEqual(0, p_ins_un.returncode, p_ins_un.stdout + p_ins_un.stderr)


class S37ActivationAutoAdaptTests(_S37ActivationAutoAdaptBase):
    def test_s37_fresh_install_no_enable_enable_reinstall_upgrade_clone_and_disable(self) -> None:
        with tempfile.TemporaryDirectory(prefix="s37-lifecycle-") as td:
            root = Path(td)
            pkg_209 = root / "pkg-2.0.8"
            shutil.copytree(self.pkg, pkg_209)

            # 1) S41 证据组 1：新包首装默认启用 → 无 activation、无 .adapt/、无 install-input.json；
            #    prepare-skill 仅打开唯一顶层 story，3 个多余顶层桥退场，零写共享业务文件
            repo_a = root / "repo-fresh"
            _init_repo(repo_a)
            p_init, _ = _ext_cli(repo_a, "init")
            self.assertEqual(0, p_init.returncode, p_init.stdout + p_init.stderr)
            p_inst, d_inst = _ext_cli(repo_a, "install", "--source", str(pkg_209))
            self.assertEqual(0, p_inst.returncode, p_inst.stdout + p_inst.stderr)

            ext_a = repo_a / "doc" / "extensions"
            self.assertFalse((ext_a / "devops" / ".adapt").exists(), f"S41 首装不得生成 .adapt/ 或 install-input.json: {d_inst}")
            self.assertFalse((ext_a / "devops" / "knowledge" / "manifest.yaml").exists())
            self.assertFalse((ext_a / "devops" / "adaptation.yaml").exists())
            self.assertFalse((repo_a / "doc" / "usage.json").exists())

            p_ps, d_ps = _ext_cli(repo_a, "prepare-skill", "--plugin", "devops", "--skill", "story")
            self.assertEqual(0, p_ps.returncode, p_ps.stdout + p_ps.stderr)
            ps_path = str(d_ps.get("path") or (d_ps.get("skill") or {}).get("path") or "")
            self.assertTrue(ps_path.endswith("base/skills/story/SKILL.md"), d_ps)
            self.assertFalse((ext_a / "devops" / ".adapt").exists(), "prepare-skill 不得创建 .adapt/")
            self.assertTrue((repo_a / ".opencode" / "skill" / "story" / "SKILL.md").is_file())
            self.assertTrue((repo_a / ".dsh" / "skills" / "story" / "SKILL.md").is_file())
            for retired_sid in ("story-adaptation", "story-knowledge", "story-stats"):
                self.assertFalse((repo_a / ".opencode" / "skill" / retired_sid).exists(), retired_sid)
                self.assertFalse((repo_a / ".dsh" / "skills" / retired_sid).exists(), retired_sid)
                self.assertNotEqual(0, _ext_cli(repo_a, "prepare-skill", "--plugin", "devops", "--skill", retired_sid)[0].returncode)

            # 2) 首装 --no-enable 与显式 enable 均零 .adapt/ 与零业务写
            repo_b = root / "repo-no-enable"
            _init_repo(repo_b)
            self.assertEqual(0, _ext_cli(repo_b, "init")[0].returncode)
            p_noen, _ = _ext_cli(repo_b, "install", "--source", str(pkg_209), "--no-enable")
            self.assertEqual(0, p_noen.returncode, p_noen.stdout + p_noen.stderr)
            self.assertFalse((repo_b / "doc" / "extensions" / "devops" / ".adapt").exists())
            p_en, _ = _ext_cli(repo_b, "enable", "devops")
            self.assertEqual(0, p_en.returncode, p_en.stdout + p_en.stderr)
            self.assertFalse((repo_b / "doc" / "extensions" / "devops" / ".adapt").exists())

            # 3) 在 repo_a 显式 adapt（--apply 按需创建 .adapt/.gitignore="*\n" + 独审 + 对接 + 游标 2.0.8）
            shutil.copytree(REPO_ROOT / "test" / "fixtures" / "demo-extension" / "knowledge", ext_a / "knowledge")
            ad_dir = ext_a / "devops" / "adapters" / "scripts"
            ad_dir.mkdir(parents=True, exist_ok=True)
            (ad_dir / "story.js").write_text("module.exports = { ok: true };\n", encoding="utf-8")
            (ad_dir / "token.js").write_text("module.exports = { token: 'ok' };\n", encoding="utf-8")
            scan_a = ext_a / "devops" / "base" / "skills" / "story-adaptation" / "scripts" / "adapt-scan.mjs"
            self.assertEqual(0, _run(["node", str(scan_a), "--apply", "--target", str(repo_a)], repo_a).returncode)
            adapt_gi = ext_a / "devops" / ".adapt" / ".gitignore"
            self.assertEqual(b"*\n", adapt_gi.read_bytes())
            ci_a = _run(["git", "check-ignore", "-v", "--no-index", "doc/extensions/devops/.adapt/knowledge-review.md"], repo_a)
            self.assertEqual(0, ci_a.returncode, ci_a.stdout + ci_a.stderr)
            self.assertIn("doc/extensions/devops/.adapt/.gitignore:1:*", ci_a.stdout)
            st_a = json.loads(_run(["node", str(scan_a), "--status", "--target", str(repo_a)], repo_a).stdout)
            _write_valid_review(ext_a, st_a["knowledge"]["digest"], st_a["knowledge"]["files"])
            self.assertEqual(0, _run(["node", str(scan_a), "--mark-adapted", "--target", str(repo_a)], repo_a).returncode)

            # 固定 .adapt/ 测试工作件字节供组 4 升版/停用/卸载保留边界验证
            work_note = ext_a / "devops" / ".adapt" / "work-note.tmp"
            work_bytes = b"adapt-temp-work-note-v1\n"
            work_note.write_bytes(work_bytes)

            watched = [
                ext_a / "devops" / "knowledge" / "manifest.yaml",
                ad_dir / "story.js",
                repo_a / "doc" / "usage.json",
            ]
            snap_bytes = [p.read_bytes() for p in watched]
            self.assertFalse((ext_a / "devops" / "adaptation.yaml").exists())
            self.assertTrue((ext_a / "devops" / ".adapt" / "knowledge-review.md").is_file())

            # 4) 同版同源重装 → 全部业务资产与 .adapt/ 工作件原字节保留
            p_re, _ = _ext_cli(repo_a, "install", "--source", str(pkg_209))
            self.assertEqual(0, p_re.returncode, p_re.stdout + p_re.stderr)
            self.assertEqual(snap_bytes, [p.read_bytes() for p in watched])
            self.assertEqual(work_bytes, work_note.read_bytes())

            # 5) S41 证据组 1：干净克隆 + prepare-skill + 只读 --status → 零 .adapt/ 创建，已就绪且零脏文件
            _run(["git", "add", ".gitignore", "doc/usage.json", "doc/extensions", ".opencode", ".dsh"], repo_a)
            self.assertEqual(0, _run(["git", "commit", "-m", "adapted 2.0.8"], repo_a).returncode)
            clone_a = root / "clone-a"
            self.assertEqual(0, _run(["git", "clone", str(repo_a), str(clone_a)], root).returncode)
            _link_fw(clone_a)
            self.assertFalse((clone_a / "doc" / "extensions" / "devops" / ".adapt").exists(), "干净克隆中 .adapt/ 不应入库")
            p_cl_ps, _ = _ext_cli(clone_a, "prepare-skill", "--plugin", "devops", "--skill", "story")
            self.assertEqual(0, p_cl_ps.returncode, p_cl_ps.stdout + p_cl_ps.stderr)
            self.assertFalse((clone_a / "doc" / "extensions" / "devops" / ".adapt").exists(), "干净克隆 prepare-skill 不得创建 .adapt/")
            cl_scan = clone_a / "doc" / "extensions" / "devops" / "base" / "skills" / "story-adaptation" / "scripts" / "adapt-scan.mjs"
            cl_st = json.loads(_run(["node", str(cl_scan), "--status", "--target", str(clone_a)], clone_a).stdout)
            self.assertTrue(cl_st["adaptation_complete"])
            self.assertEqual("persisted", cl_st["knowledge"]["review"]["source"])
            self.assertFalse((clone_a / "doc" / "extensions" / "devops" / ".adapt").exists(), "只读 --status 不得创建 .adapt/")
            dirty_non_fw = [l for l in _run(["git", "status", "--porcelain"], clone_a).stdout.splitlines() if l.strip() != "?? framework/"]
            self.assertEqual([], dirty_non_fw, f"干净克隆运行后不得产生非忽略改动：{dirty_non_fw}")

            # 6) S41/S44 共用后继升版→停用→卸载→inspect 校验（全新历史）
            self._assert_post_adapt_upgrade_disable_uninstall_lifecycle(
                repo_a, pkg_209, watched, snap_bytes, work_note, work_bytes, adapt_gi,
            )


class S37NegativeGuardsTests(_S37ActivationAutoAdaptBase):
    def test_s37_negative_env_mismatch_readiness_failure_bad_source_and_bridge_conflict(self) -> None:
        with tempfile.TemporaryDirectory(prefix="s37-neg-") as td:
            root = Path(td)
            pkg = root / "pkg"
            publish_to_demo.pack_external_base(DEV_EXT, pkg)
            repo = root / "repo"
            _init_repo(repo, adapters=["opencode", "deepseek-harness"])
            self.assertEqual(0, _ext_cli(repo, "init")[0].returncode)

            # 1) 坏源包（缺 manifest.yaml）在安装前拒绝，宿主零污染
            bad_pkg = root / "bad-pkg"
            bad_pkg.mkdir()
            (bad_pkg / "README.md").write_text("not a plugin\n", encoding="utf-8")
            p_bad, _ = _ext_cli(repo, "install", "--source", str(bad_pkg))
            self.assertNotEqual(0, p_bad.returncode)
            self.assertFalse((repo / "doc" / "extensions" / "devops").exists())

            # 2) 手写桥冲突保护：无 --overwrite 保留手写文件，显式 --overwrite 仅替换授权路径，且 3 个多余顶层桥不物化
            hand_bridge = repo / ".opencode" / "skill" / "story" / "SKILL.md"
            hand_bridge.parent.mkdir(parents=True, exist_ok=True)
            hand_bytes = b"# hand-written custom story skill\n"
            hand_bridge.write_bytes(hand_bytes)
            p_inst, _ = _ext_cli(repo, "install", "--source", str(pkg))
            self.assertEqual(0, p_inst.returncode, p_inst.stdout + p_inst.stderr)
            self.assertEqual(hand_bytes, hand_bridge.read_bytes(), "未授权 --overwrite 时必须保留手写桥")
            self.assertTrue((repo / ".dsh" / "skills" / "story" / "SKILL.md").is_file(),
                            "其余无冲突宿主的 /story 桥应照常物化")
            for retired_sid in ("story-adaptation", "story-knowledge", "story-stats"):
                self.assertFalse((repo / ".opencode" / "skill" / retired_sid).exists(), retired_sid)
            p_ow, _ = _ext_cli(repo, "materialize", "--overwrite", ".opencode/skill/story/SKILL.md")
            self.assertEqual(0, p_ow.returncode, p_ow.stdout + p_ow.stderr)
            self.assertIn("doc/extensions/devops/base/skills/story/SKILL.md", hand_bridge.read_text(encoding="utf-8"))

            # 3) S41：--prepare-on-enable 已退场，且损坏既有业务知识清单不影响普通 enable / prepare-skill（业务检查仅在显式 adapt / --status 时触发）
            ext = repo / "doc" / "extensions"
            scan = ext / "devops" / "base" / "skills" / "story-adaptation" / "scripts" / "adapt-scan.mjs"
            self.assertEqual(2, _run(["node", str(scan), "--prepare-on-enable", "--target", str(repo)], repo).returncode)
            self.assertEqual(0, _ext_cli(repo, "disable", "devops")[0].returncode)
            bad_km = ext / "devops" / "knowledge" / "manifest.yaml"
            bad_km.parent.mkdir(parents=True, exist_ok=True)
            bad_km.write_text('entries:\n  - {path: a.md, enabled: "false"}\n', encoding="utf-8")
            p_en_ok, _ = _ext_cli(repo, "enable", "devops")
            self.assertEqual(0, p_en_ok.returncode, "S41 业务知识清单待修不得阻断插件普通启用")
            self.assertFalse((ext / "devops" / ".adapt").exists())
            p_ps_ok, _ = _ext_cli(repo, "prepare-skill", "--plugin", "devops", "--skill", "story")
            self.assertEqual(0, p_ps_ok.returncode, "S41 缺适配临时目录或待审知识不得阻断普通 /story prepare-skill")
            self.assertEqual(1, _run(["node", str(scan), "--status", "--target", str(repo)], repo).returncode)


class S37Legacy1xMigrationTests(_S37ActivationAutoAdaptBase):
    def test_s37_legacy_1x_native_migration(self) -> None:
        """真实旧 demo（保留基线提交 860cf4e2）副本按官方支持的 1.x 原生迁移四步升级：清旧保 knowledge → 手建三行 2.0 host → framework-init → 相对源 install → verify → 逐项授权覆盖旧桥 + 自定义桥保持 + 前台「稍后 / 现在适配」双选择。"""
        with tempfile.TemporaryDirectory(prefix="s37-legacy-1x-") as td:
            root = Path(td)
            pkg_src = self.pkg
            repo = root / "demo-copy"
            # 从保留的历史基线 860cf4e2 导出真实 1.x demo（排除 framework/node_modules 等），仓内 demo 切 2.0 后仍恒测真实旧布局
            tar_path = root / "legacy-demo.tar"
            p_arch = _run(["git", "archive", "--format=tar", "-o", str(tar_path), "860cf4e2", "demo"], REPO_ROOT)
            self.assertEqual(0, p_arch.returncode, p_arch.stdout + p_arch.stderr)
            extract_root = root / "extracted"
            extract_root.mkdir()
            with tarfile.open(tar_path, "r") as tf:
                members = [
                    m for m in tf.getmembers()
                    if m.name != "demo/framework" and not m.name.startswith("demo/framework/") and "/node_modules/" not in m.name
                ]
                tf.extractall(extract_root, members=members, filter="data")
            shutil.move(str(extract_root / "demo"), str(repo))
            # 隔离复制当前 framework（仅 node_modules 联接，避免 init-orchestrate 报告落进仓内 demo/framework/harness/reports）
            shutil.copytree(FW_SRC, repo / "framework", ignore=shutil.ignore_patterns("node_modules", "reports"))
            nm_dst = repo / "framework" / "harness" / "node_modules"
            nm_src = FW_SRC / "harness" / "node_modules"
            if os.name == "nt":
                subprocess.run(["cmd", "/c", "mklink", "/J", str(nm_dst), str(nm_src)], check=True, capture_output=True)
            else:
                nm_dst.symlink_to(nm_src, target_is_directory=True)
            # 放入无关文件与自定义手写桥，验证绝不被误删/误登记/未经授权覆盖
            unrelated_md = repo / "doc" / "extensions" / "knowledge" / "README-keep.md"
            unrelated_md.write_text("# 无关说明\n\n非三类知识，应原样保留。\n", encoding="utf-8")
            custom_bridge = repo / ".opencode" / "skill" / "custom-team" / "SKILL.md"
            custom_bridge.parent.mkdir(parents=True, exist_ok=True)
            custom_bridge_bytes = b"# team custom skill\n"
            custom_bridge.write_bytes(custom_bridge_bytes)
            _run(["git", "init", "-b", "main"], repo)
            _run(["git", "config", "core.autocrlf", "false"], repo)
            _run(["git", "config", "user.email", "t@example.local"], repo)
            _run(["git", "config", "user.name", "Test"], repo)
            _run(["git", "add", "."], repo)
            _run(["git", "commit", "-m", "legacy demo 1.x snapshot"], repo)

            ext = repo / "doc" / "extensions"
            # 步骤 1：先将旧独审报告备份到扩展根外（同时 Git 历史仍保全），删除 doc/extensions 下除 knowledge/ 外的所有文件与目录
            backup_review = root / "backup-old-knowledge-review.md"
            shutil.copy2(ext / ".adapt" / "knowledge-review.md", backup_review)
            for child in list(ext.iterdir()):
                if child.name == "knowledge":
                    continue
                if child.is_dir():
                    shutil.rmtree(child)
                else:
                    child.unlink()
            self.assertEqual(["knowledge"], sorted(p.name for p in ext.iterdir()))

            # 步骤 2：手动在 doc/extensions/ 新建三行 2.0 host manifest.yaml
            (ext / "manifest.yaml").write_text('schema_version: "2.0"\nkind: host\nplugins: {}\n', encoding="utf-8")

            # 写入本地活动 adapter 配置（generic 对应 .agents/，与仓内 demo 默认一致），供 catalog 全局门禁确定当前个人 adapter
            (repo / "framework.local.json").write_text(
                json.dumps({"schema_version": "1.0", "agent_adapter": "generic"}, indent=2) + "\n",
                encoding="utf-8",
            )
            # 步骤 3：执行真实项目级 framework-init UPDATE（剥离 pytest conftest 注入的 NODE_OPTIONS 预载，还原真实开发者 shell 环境，避免误触 P0-7 防篡改门禁）
            clean_env = {k: v for k, v in os.environ.items() if k != "NODE_OPTIONS"}
            demo_adapters = ",".join(json.loads((repo / "framework.config.json").read_text(encoding="utf-8")).get("materialized_adapters") or ["opencode", "deepseek-harness"])
            p_finit = _run(
                [NPX, "ts-node", "scripts/init-orchestrate.ts", "--execute", "--smart-auto", "--scope", "project",
                 "--project-root", str(repo), "--materialized-adapters", demo_adapters, "--adapter", "generic"],
                repo / "framework" / "harness",
                env=clean_env,
            )
            if p_finit.returncode != 0:
                extra = []
                for rp in sorted((repo / "framework" / "harness" / "reports").rglob("*.json")):
                    extra.append(f"=== {rp.relative_to(repo)} ===\n{rp.read_text(encoding='utf-8', errors='replace')[:1500]}")
                self.fail(f"init-orchestrate rc={p_finit.returncode}\nSTDOUT:\n{p_finit.stdout}\nSTDERR:\n{p_finit.stderr}\n" + "\n".join(extra))

            # 步骤 4：复用当前打包源作为项目相对来源并执行原生 extension.ts install + verify
            rel_pkg = repo / ".vendor-pkg" / "devops"
            shutil.copytree(pkg_src, rel_pkg)
            p_inst, d_inst = _ext_cli(repo, "install", "--source", str(rel_pkg))
            self.assertEqual(0, p_inst.returncode, p_inst.stdout + p_inst.stderr)
            host_doc = yaml.safe_load((ext / "manifest.yaml").read_text(encoding="utf-8"))
            self.assertEqual(".vendor-pkg/devops", (host_doc.get("plugins") or {}).get("devops", {}).get("source"))
            p_ver, d_ver = _ext_cli(repo, "verify")
            self.assertEqual(0, p_ver.returncode, p_ver.stdout + p_ver.stderr)

            # 核对旧桥漂移回执：存在 extension_bridge_drifted 时，先回读再仅对授权的旧 Story 桥执行 materialize --overwrite
            drifted = [f for f in (d_inst.get("inspection") or {}).get("findings") or []
                       if str(f.get("code") or "") == "extension_bridge_drifted"]
            self.assertTrue(len(drifted) > 0, f"真实旧 demo 应检出旧桥漂移：{d_inst.get('inspection')}")
            authorized_paths = sorted({
                str(f.get("file") or f.get("path") or "").replace("\\", "/")
                for f in drifted
                if str(f.get("file") or f.get("path") or "").replace("\\", "/") in {
                    ".opencode/skill/story/SKILL.md",
                    ".dsh/skills/story/SKILL.md",
                }
            })
            self.assertTrue(authorized_paths, drifted)
            # 仅覆盖已授权的 .opencode/skill/story* 与 .dsh/skills/story*，未授权的自定义桥与其余未列路径原字节保留
            ow_args = ["materialize"]
            for ap in authorized_paths:
                ow_args.extend(["--overwrite", ap])
            p_ow, _ = _ext_cli(repo, *ow_args)
            self.assertEqual(0, p_ow.returncode, p_ow.stdout + p_ow.stderr)
            for ap in authorized_paths:
                self.assertIn("doc/extensions/devops/base/skills/", (repo / Path(*ap.split("/"))).read_text(encoding="utf-8"))
            self.assertEqual(custom_bridge_bytes, custom_bridge.read_bytes(), "未授权自定义桥绝不得被覆盖")

            # 步骤 5a：可控前台安装后提示——用户选择「稍后（later）」：零调 prepare-skill、零业务写入、插件保持 enabled
            seen_prompts: list[dict] = []
            res_later = publish_to_demo.run_post_install_adapt_prompt(
                d_inst, repo, choice_provider=lambda p: (seen_prompts.append(p), "later")[1],
            )
            self.assertEqual("deferred_by_user", res_later["status"], res_later)
            self.assertTrue(res_later["prompted"])
            self.assertEqual("later", res_later["choice"])
            self.assertFalse(res_later["prepare_skill_called"])
            self.assertFalse(res_later["apply_called"])
            self.assertEqual(_dev_version(), seen_prompts[0]["plugin_version"])
            self.assertFalse((ext / "devops" / ".adapt").exists(), "选择稍后绝不得创建 .adapt/")
            self.assertFalse((ext / "devops" / "knowledge" / "manifest.yaml").exists(), "选择稍后绝不得写业务知识清单")
            self.assertFalse((ext / "devops" / "adaptation.yaml").exists(), "选择稍后绝不得写游标")

            # 步骤 5b：用户选择「现在适配（now）」：同会话调用 prepare-skill 取得真实 /story 入口并执行已装 --apply，迁移 13 份知识且按需创建 .adapt/.gitignore
            res_now = publish_to_demo.run_post_install_adapt_prompt(
                d_inst, repo, choice_provider=lambda _p: "now",
            )
            self.assertEqual("adapt_pending_followup", res_now["status"], res_now)
            self.assertTrue(any(r.startswith("knowledge_review:") for r in res_now["pending_reasons"]), res_now["pending_reasons"])
            self.assertTrue(res_now["prepare_skill_called"])
            self.assertTrue(str(res_now["prepare_skill_path"]).endswith("base/skills/story/SKILL.md"))
            self.assertTrue(res_now["apply_called"])
            self.assertEqual(0, res_now["apply_returncode"])
            self.assertEqual(b"*\n", (ext / "devops" / ".adapt" / ".gitignore").read_bytes())
            biz_manifest = ext / "devops" / "knowledge" / "manifest.yaml"
            self.assertTrue(biz_manifest.is_file())
            entries = yaml.safe_load(biz_manifest.read_text(encoding="utf-8"))["entries"]
            self.assertEqual(13, len(entries), entries)
            self.assertNotIn("README-keep.md", [e["path"] for e in entries])
            self.assertFalse((ext / "devops" / "knowledge" / "README-keep.md").exists())
            self.assertTrue(unrelated_md.is_file(), "外层无关文件必须保留")
            self.assertEqual(13, len([p for p in (ext / "knowledge").rglob("*.md") if p.name != "README-keep.md"]))
            for e in entries:
                self.assertEqual(
                    (ext / "knowledge" / Path(*e["path"].split("/"))).read_bytes(),
                    (ext / "devops" / "knowledge" / Path(*e["path"].split("/"))).read_bytes(),
                )
            self.assertTrue(backup_review.is_file())


class S37IntranetVsInternetAdapterTests(_S37ActivationAutoAdaptBase):
    def test_s37_intranet_vs_internet_adapter_upgrade_and_unmanaged_conflict_protection(self) -> None:
        """内网包（含 adapters）同源升级自动覆盖受管 adapters，外网包保全业务自有 adapters，未归属同名文件触发冲突保护。"""
        with tempfile.TemporaryDirectory(prefix="s37-pkg-kinds-") as td:
            root = Path(td)
            # 1) 内网包：base + adapters + manifest.yaml（排除 .adapt 与顶层 .gitignore）
            intra_pkg = root / "pkg-intranet"
            publish_to_demo.pack_external_base(DEV_EXT, intra_pkg)
            (intra_pkg / "adapters" / "scripts").mkdir(parents=True)
            (intra_pkg / "adapters" / "scripts" / "story.js").write_text("module.exports = { ver: '2.0.8-intra' };\n", encoding="utf-8")
            (intra_pkg / "adapters" / "scripts" / "token.js").write_text("module.exports = { token: '2.0.8-intra' };\n", encoding="utf-8")
            self.assertFalse((intra_pkg / ".adapt").exists())
            self.assertFalse((intra_pkg / ".gitignore").exists())

            repo_in = root / "repo-intranet"
            _init_repo(repo_in, adapters=["opencode"])
            self.assertEqual(0, _ext_cli(repo_in, "init")[0].returncode)
            p_i1, d_i1 = _ext_cli(repo_in, "install", "--source", str(intra_pkg))
            self.assertEqual(0, p_i1.returncode, p_i1.stdout + p_i1.stderr)
            ext_in = repo_in / "doc" / "extensions"
            self.assertIn("2.0.8-intra", (ext_in / "devops" / "adapters" / "scripts" / "story.js").read_text(encoding="utf-8"))
            self.assertFalse((ext_in / "devops" / ".adapt").exists())

            # 前台选择稍后 → 零写业务资产与零 .adapt/；选择现在 → 正常走 prepare-skill(story) 与 --apply
            r_lat = publish_to_demo.run_post_install_adapt_prompt(d_i1, repo_in, choice_provider=lambda _p: "later")
            self.assertEqual("deferred_by_user", r_lat["status"])
            self.assertFalse((ext_in / "devops" / "knowledge" / "manifest.yaml").exists())
            self.assertFalse((ext_in / "devops" / ".adapt").exists())
            r_now = publish_to_demo.run_post_install_adapt_prompt(d_i1, repo_in, choice_provider=lambda _p: "now")
            self.assertEqual("adapt_pending_followup", r_now["status"], r_now)
            self.assertTrue(r_now["prepare_skill_called"] and r_now["apply_called"])
            km_bytes = (ext_in / "devops" / "knowledge" / "manifest.yaml").read_bytes()
            self.assertFalse((ext_in / "devops" / "adaptation.yaml").exists())

            # 同源内网包升级至 2.0.9（更新受管 adapters/scripts/story.js）→ 自动覆盖 adapters，保全知识清单与游标
            m_in = intra_pkg / "manifest.yaml"
            old_in_ver = _set_manifest_version(m_in, "2.0.9")
            self.assertEqual(_dev_version(), old_in_ver)
            (intra_pkg / "adapters" / "scripts" / "story.js").write_text("module.exports = { ver: '2.0.9-intra' };\n", encoding="utf-8")
            p_i2, d_i2 = _ext_cli(repo_in, "install", "--source", str(intra_pkg))
            self.assertEqual(0, p_i2.returncode, p_i2.stdout + p_i2.stderr)
            self.assertEqual("2.0.9", _receipt_version(d_i2), d_i2)
            self.assertTrue(d_i2["mutation"]["changed"], d_i2)
            self.assertEqual("2.0.9", yaml.safe_load((ext_in / "devops" / "manifest.yaml").read_text(encoding="utf-8"))["version"])
            self.assertIn("2.0.9-intra", (ext_in / "devops" / "adapters" / "scripts" / "story.js").read_text(encoding="utf-8"))
            self.assertEqual(km_bytes, (ext_in / "devops" / "knowledge" / "manifest.yaml").read_bytes())

            # 2) 外网包（无 adapters）+ 业务自有 devops/adapters/ → 同源升级至 2.0.9 保全自有 adapters；
            #    若同源后续突然新增同名受管 adapters/scripts/story.js，则触发「已有文件无本次安装归属」冲突保护！
            inter_pkg = root / "pkg-internet"
            publish_to_demo.pack_external_base(DEV_EXT, inter_pkg)
            repo_out = root / "repo-internet"
            _init_repo(repo_out, adapters=["opencode"])
            self.assertEqual(0, _ext_cli(repo_out, "init")[0].returncode)
            self.assertEqual(0, _ext_cli(repo_out, "install", "--source", str(inter_pkg))[0].returncode)
            biz_story = repo_out / "doc" / "extensions" / "devops" / "adapters" / "scripts" / "story.js"
            biz_story.parent.mkdir(parents=True, exist_ok=True)
            biz_bytes = b"module.exports = { owner: 'business-custom' };\n"
            biz_story.write_bytes(biz_bytes)

            m_out = inter_pkg / "manifest.yaml"
            old_out_ver = _set_manifest_version(m_out, "2.0.9")
            self.assertEqual(_dev_version(), old_out_ver)
            p_o2, d_o2 = _ext_cli(repo_out, "install", "--source", str(inter_pkg))
            self.assertEqual(0, p_o2.returncode, p_o2.stdout + p_o2.stderr)
            self.assertEqual("2.0.9", _receipt_version(d_o2), d_o2)
            self.assertTrue(d_o2["mutation"]["changed"], d_o2)
            self.assertEqual("2.0.9", yaml.safe_load((repo_out / "doc" / "extensions" / "devops" / "manifest.yaml").read_text(encoding="utf-8"))["version"])
            self.assertEqual(biz_bytes, biz_story.read_bytes(), "外网包升版绝不得触碰业务自有 adapters")

            # 同源升版 2.0.10 且携带与未归属业务文件同名的 adapters/scripts/story.js → 冲突保护拒绝覆写
            _set_manifest_version(m_out, "2.0.10")
            (inter_pkg / "adapters" / "scripts").mkdir(parents=True)
            (inter_pkg / "adapters" / "scripts" / "story.js").write_text("module.exports = { ver: '2.0.10-conflict' };\n", encoding="utf-8")
            p_o3, _ = _ext_cli(repo_out, "install", "--source", str(inter_pkg))
            self.assertNotEqual(0, p_o3.returncode, p_o3.stdout + p_o3.stderr)
            self.assertEqual(biz_bytes, biz_story.read_bytes(), "未归属同名文件发生升级冲突时必须保留原字节")


class S39MaintainerCliTests(_S37ActivationAutoAdaptBase):
    def test_s39_maintainer_cli_real_terminal_choices_and_negative_guards(self) -> None:
        """S39/S41：公开维护者命令 publish_to_demo.py 接真实终端/管道选择（now/later/cancel/非交互/EOF无换行/dry-run），
        两份独立初态验证 later 零业务与零 .adapt/ 写、now 走 prepare-skill(story) + --apply 按需建立 .adapt/.gitignore="*\n"，
        以及失败回执/错工程/旧版本/状态失败拦截。"""
        cli_script = REPO_ROOT / "test" / "scripts" / "publish_to_demo.py"
        fixture_k = REPO_ROOT / "test" / "fixtures" / "demo-extension" / "knowledge"
        fixture_a = REPO_ROOT / "test" / "fixtures" / "demo-extension" / "adapters"

        def _make_clean_target(repo: Path, *, with_outer_knowledge: bool = True) -> None:
            _init_repo(repo, adapters=["opencode"])
            ext = repo / "doc" / "extensions"
            ext.mkdir(parents=True, exist_ok=True)
            (ext / "manifest.yaml").write_text('schema_version: "2.0"\nkind: host\nplugins: {}\n', encoding="utf-8")
            if with_outer_knowledge:
                shutil.copytree(fixture_k, ext / "knowledge")
                (ext / "knowledge" / "README-keep.md").write_text("# unrelated\n", encoding="utf-8")
            _run(["git", "add", "."], repo)
            _run(["git", "commit", "-m", "clean host target"], repo)

        def _run_pub(target: Path, *extra: str, stdin_text: str | None = None) -> tuple[subprocess.CompletedProcess, dict]:
            proc = subprocess.run(
                [sys.executable, str(cli_script), "--source", str(DEV_EXT), "--target", str(target), *extra],
                cwd=str(REPO_ROOT), input=stdin_text, capture_output=True, text=True, encoding="utf-8", errors="replace",
                check=False,
            )
            data = json.loads(proc.stdout) if proc.stdout.strip().startswith("{") else {"raw": proc.stdout}
            return proc, data

        with tempfile.TemporaryDirectory(prefix="s39-cli-") as td:
            root = Path(td)
            # 1) S41 证据组 2：独立初态 A 真实输入 later\n → 零业务写且零 .adapt/ 创建，插件保持 enabled
            repo_later = root / "target-later"
            _make_clean_target(repo_later)
            p_lat, d_lat = _run_pub(repo_later, stdin_text="later\n")
            self.assertEqual(0, p_lat.returncode, p_lat.stdout + p_lat.stderr)
            self.assertIn("是否现在进入 Story 适配", p_lat.stderr)
            self.assertIn("now", p_lat.stderr)
            self.assertEqual("installed", d_lat["status"])
            self.assertEqual("install", (d_lat.get("install_receipt") or {}).get("action"))
            af_lat = d_lat["adapt_followup"]
            self.assertEqual("deferred_by_user", af_lat["status"], af_lat)
            self.assertEqual("pipe", af_lat["choice_source"])
            self.assertEqual("later", af_lat["raw_choice"])
            self.assertFalse(af_lat["prepare_skill_called"])
            self.assertFalse(af_lat["apply_called"])
            self.assertFalse((repo_later / "doc/extensions/devops/.adapt").exists(), "选择 later 绝不得创建 .adapt/")
            self.assertFalse((repo_later / "doc/extensions/devops/knowledge/manifest.yaml").exists())
            self.assertFalse((repo_later / "doc/extensions/devops/adaptation.yaml").exists())
            self.assertTrue((repo_later / "doc/extensions/knowledge/README-keep.md").is_file())

            # 2) S41 证据组 2：独立初态 B 真实输入 now\n → prepare-skill(story) + --apply 按需建立 .adapt/.gitignore="*\n"，git check-ignore 命中目录内 .gitignore，git archive 不含工作件
            repo_now = root / "target-now"
            _make_clean_target(repo_now)
            p_now, d_now = _run_pub(repo_now, stdin_text="now\n")
            self.assertEqual(0, p_now.returncode, p_now.stdout + p_now.stderr)
            self.assertIn("是否现在进入 Story 适配", p_now.stderr)
            self.assertEqual("installed", d_now["status"])
            af_now = d_now["adapt_followup"]
            self.assertEqual("adapt_pending_followup", af_now["status"], af_now)
            self.assertEqual("pipe", af_now["choice_source"])
            self.assertTrue(af_now["prepare_skill_called"])
            self.assertTrue(str(af_now["prepare_skill_path"]).endswith("base/skills/story/SKILL.md"))
            self.assertTrue(af_now["apply_called"])
            self.assertTrue(any(r.startswith("knowledge_review:missing") for r in af_now["pending_reasons"]), af_now["pending_reasons"])
            self.assertTrue(any(r.startswith("adapters:missing") for r in af_now["pending_reasons"]), af_now["pending_reasons"])
            self.assertEqual(13, len(yaml.safe_load((repo_now / "doc/extensions/devops/knowledge/manifest.yaml").read_text(encoding="utf-8"))["entries"]))
            self.assertEqual(b"*\n", (repo_now / "doc/extensions/devops/.adapt/.gitignore").read_bytes())
            ci_now = _run(["git", "check-ignore", "-v", "--no-index", "doc/extensions/devops/.adapt/knowledge-review.md"], repo_now)
            self.assertEqual(0, ci_now.returncode, ci_now.stdout + ci_now.stderr)
            self.assertIn("doc/extensions/devops/.adapt/.gitignore:1:*", ci_now.stdout)
            self.assertTrue((repo_now / "doc/extensions/knowledge/README-keep.md").is_file())

            # 3) 已就绪实例（知识 + 有效独审 + 对接 + adapted_for=2.0.8）：重跑公开命令并选 now → 识别 already_adapted 并返回 adapted_complete，git archive 不含 .adapt/
            ext_now = repo_now / "doc" / "extensions"
            shutil.copytree(fixture_a, ext_now / "devops" / "adapters", dirs_exist_ok=True)
            shutil.rmtree(ext_now / "knowledge")
            scan_now = ext_now / "devops/base/skills/story-adaptation/scripts/adapt-scan.mjs"
            st_ready = json.loads(_run(["node", str(scan_now), "--status", "--target", str(repo_now)], repo_now).stdout)
            _write_valid_review(ext_now, st_ready["knowledge"]["digest"], st_ready["knowledge"]["files"])
            p_mk = _run(["node", str(scan_now), "--mark-adapted", "--target", str(repo_now)], repo_now)
            self.assertEqual(0, p_mk.returncode, p_mk.stdout + p_mk.stderr)
            _run(["git", "add", "."], repo_now)
            _run(["git", "commit", "-m", "fully adapted 2.0.8"], repo_now)
            arch_list = _run(["git", "ls-tree", "-r", "--name-only", "HEAD"], repo_now).stdout.splitlines()
            self.assertFalse(any(".adapt/" in p for p in arch_list), f"git 归档不得包含 .adapt/: {arch_list}")

            p_ready, d_ready = _run_pub(repo_now, stdin_text="now\n")
            self.assertEqual(0, p_ready.returncode, p_ready.stdout + p_ready.stderr)
            af_ready = d_ready["adapt_followup"]
            self.assertEqual("already_adapted", af_ready["live_before_eval"]["readiness"], af_ready)
            self.assertEqual("adapted_complete", af_ready["status"], af_ready)
            self.assertEqual([], af_ready["pending_reasons"])
            self.assertTrue(af_ready["live_after_eval"]["complete"])

            # 4) --dry-run、非交互空 EOF、空闲/半行未关闭管道、EOF 无换行尾行与 cancel 对照
            repo_ctrl = root / "target-ctrl"
            _make_clean_target(repo_ctrl)
            p_dry, d_dry = _run_pub(repo_ctrl, "--dry-run", stdin_text="")
            self.assertEqual(0, p_dry.returncode, p_dry.stdout + p_dry.stderr)
            self.assertEqual("planned", d_dry["status"])
            self.assertIsNone(d_dry.get("adapt_followup"))
            self.assertFalse((repo_ctrl / "doc/extensions/devops").exists())

            p_eof, d_eof = _run_pub(repo_ctrl, stdin_text="")
            self.assertEqual(0, p_eof.returncode, p_eof.stdout + p_eof.stderr)
            self.assertEqual("non_interactive_pending", d_eof["adapt_followup"]["status"])
            self.assertFalse(d_eof["adapt_followup"]["prepare_skill_called"])
            self.assertFalse((repo_ctrl / "doc/extensions/devops/.adapt").exists())
            self.assertFalse((repo_ctrl / "doc/extensions/devops/knowledge/manifest.yaml").exists())

            _run(["git", "add", "."], repo_ctrl)
            _run(["git", "commit", "-m", "after eof install"], repo_ctrl)
            for pipe_payload in (b"", b"now"):
                r_fd, w_fd = os.pipe()
                try:
                    if pipe_payload:
                        os.write(w_fd, pipe_payload)
                    p_idle = subprocess.run(
                        [sys.executable, str(cli_script), "--source", str(DEV_EXT), "--target", str(repo_ctrl)],
                        cwd=str(REPO_ROOT), stdin=r_fd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                        timeout=60, check=False,
                    )
                finally:
                    os.close(r_fd)
                    os.close(w_fd)
                self.assertEqual(0, p_idle.returncode, f"payload={pipe_payload!r}: {p_idle.stdout}{p_idle.stderr}")
                d_idle = json.loads(p_idle.stdout)
                self.assertEqual("non_interactive_pending", d_idle["adapt_followup"]["status"], pipe_payload)
                self.assertFalse(d_idle["adapt_followup"]["prepare_skill_called"])
                self.assertFalse((repo_ctrl / "doc/extensions/devops/.adapt").exists())
                self.assertFalse((repo_ctrl / "doc/extensions/devops/knowledge/manifest.yaml").exists())

            # R1 EOF 无换行合法尾行（写端关闭后）：later 零业务与零 .adapt/ 写；now 经原生 prepare-skill(story) 与 --apply 接续
            for eof_bytes, exp_status, exp_apply in ((b"later", "deferred_by_user", False), (b"now", "adapt_pending_followup", True)):
                r_fd, w_fd = os.pipe()
                try:
                    os.write(w_fd, eof_bytes)
                    os.close(w_fd)
                    w_fd = -1
                    p_eof_tail = subprocess.run(
                        [sys.executable, str(cli_script), "--source", str(DEV_EXT), "--target", str(repo_ctrl)],
                        cwd=str(REPO_ROOT), stdin=r_fd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                        timeout=60, check=False,
                    )
                finally:
                    os.close(r_fd)
                    if w_fd >= 0:
                        os.close(w_fd)
                self.assertEqual(0, p_eof_tail.returncode, f"eof_bytes={eof_bytes!r}: {p_eof_tail.stdout}{p_eof_tail.stderr}")
                d_eof_tail = json.loads(p_eof_tail.stdout)
                af_tail = d_eof_tail["adapt_followup"]
                self.assertEqual(exp_status, af_tail["status"], af_tail)
                self.assertEqual("pipe", af_tail["choice_source"], af_tail)
                self.assertEqual(exp_apply, af_tail["prepare_skill_called"], af_tail)
                self.assertEqual(exp_apply, af_tail["apply_called"], af_tail)
                if not exp_apply:
                    self.assertFalse((repo_ctrl / "doc/extensions/devops/.adapt").exists())
                    self.assertFalse((repo_ctrl / "doc/extensions/devops/knowledge/manifest.yaml").exists())
                else:
                    self.assertTrue((repo_ctrl / "doc/extensions/devops/knowledge/manifest.yaml").is_file())
                    self.assertEqual(b"*\n", (repo_ctrl / "doc/extensions/devops/.adapt/.gitignore").read_bytes())

            repo_can = root / "target-cancel"
            _make_clean_target(repo_can)
            p_can, d_can = _run_pub(repo_can, stdin_text="cancel\n")
            self.assertEqual(0, p_can.returncode, p_can.stdout + p_can.stderr)
            self.assertEqual("cancelled_by_user", d_can["adapt_followup"]["status"])
            self.assertFalse(d_can["adapt_followup"]["prepare_skill_called"])
            self.assertFalse((repo_can / "doc/extensions/devops/.adapt").exists())
            self.assertFalse((repo_can / "doc/extensions/devops/knowledge/manifest.yaml").exists())
            repo_ctrl = repo_can

            # 5) 负向门禁：停用/失败回执、错工程回执、旧版本回执、选 now 时损坏清单 live_status_failed 均严格拦截
            fresh_receipt = d_can["install_receipt"]
            # (a) 停用/在途/失败回执
            bad_state = json.loads(json.dumps(fresh_receipt))
            bad_state["mutation"]["outcomes"][0]["state"] = "failed"
            r_bad_state = publish_to_demo.run_post_install_adapt_prompt(bad_state, repo_ctrl, choice_provider=lambda _p: "now")
            self.assertEqual("not_enabled", r_bad_state["status"])
            self.assertFalse(r_bad_state["prompted"] or r_bad_state["prepare_skill_called"] or r_bad_state["apply_called"])

            # (b) 错工程回执（拿 repo_later 的回执去跑 repo_ctrl）
            r_wrong_proj = publish_to_demo.run_post_install_adapt_prompt(
                d_lat["install_receipt"], repo_ctrl, choice_provider=lambda _p: "now",
            )
            self.assertEqual("receipt_project_mismatch", r_wrong_proj["status"])
            self.assertFalse(r_wrong_proj["prompted"] or r_wrong_proj["prepare_skill_called"])

            # (c) 旧版本回执
            r_wrong_ver = publish_to_demo.run_post_install_adapt_prompt(
                fresh_receipt, repo_ctrl, expected_version="2.0.9", choice_provider=lambda _p: "now",
            )
            self.assertEqual("receipt_version_mismatch", r_wrong_ver["status"])
            self.assertFalse(r_wrong_ver["prompted"] or r_wrong_ver["prepare_skill_called"])

            # (d) 损坏既有 devops/knowledge/manifest.yaml → 选 later 零阻塞零写入，选 now 经实时 --status 严格拦截不调 --apply
            km_bad = repo_ctrl / "doc/extensions/devops/knowledge/manifest.yaml"
            km_bad.parent.mkdir(parents=True, exist_ok=True)
            km_bad.write_text("schema_version: '2.0'\nentries: not-a-list\n", encoding="utf-8")
            r_lat_bad = publish_to_demo.run_post_install_adapt_prompt(
                fresh_receipt, repo_ctrl, choice_provider=lambda _p: "later",
            )
            self.assertEqual("deferred_by_user", r_lat_bad["status"])
            self.assertFalse(r_lat_bad["prepare_skill_called"] or r_lat_bad["apply_called"])
            r_bad_st = publish_to_demo.run_post_install_adapt_prompt(
                fresh_receipt, repo_ctrl, choice_provider=lambda _p: "now",
            )
            self.assertEqual("live_status_failed", r_bad_st["status"], r_bad_st)
            self.assertFalse(r_bad_st["apply_called"])


class S41MigratedHistoryTests(_S37ActivationAutoAdaptBase):
    def test_s41_migrated_history_legacy_activation_to_208_to_209_teardown_and_lifecycle(self) -> None:
        """S41 证据组 3 + 证据组 4（从旧 activation 历史升级）：真实 ec77fa22（标 2.0.7 模拟旧版）→ 2.0.8 退场旧 activation/三桥 + 显式 --apply 按需建 .adapt/.gitignore + 2.0.8→2.0.9 升级保全与 disable/uninstall/inspect。"""
        with tempfile.TemporaryDirectory(prefix="s41-migrated-history-") as td:
            root = Path(td)
            repo = root / "repo-208"
            _init_repo(repo, adapters=["opencode", "deepseek-harness"])
            self.assertEqual(0, _ext_cli(repo, "init")[0].returncode)

            # 1) 从真实历史提交 ec77fa22 导出 2.0.8 源包（带旧 activation.steps[prepare-adapt] + 4 桥）并同源安装
            pkg_src = repo / ".vendor-pkg" / "devops"
            tar_208 = root / "devops-208.tar"
            r_arch = _run(["git", "archive", "--format=tar", "-o", str(tar_208), "ec77fa22", "extensions/devops"], REPO_ROOT)
            self.assertEqual(0, r_arch.returncode, r_arch.stderr)
            extract_208 = root / "extract-208"
            extract_208.mkdir()
            with tarfile.open(tar_208, "r") as tf:
                tf.extractall(extract_208, filter="data")
            shutil.copytree(extract_208 / "extensions" / "devops", pkg_src)
            legacy_mf = pkg_src / "manifest.yaml"
            legacy_mf.write_text(legacy_mf.read_text(encoding="utf-8").replace('version: "2.0.8"', 'version: "2.0.7"', 1), encoding="utf-8")
            self.assertEqual("2.0.7", yaml.safe_load(legacy_mf.read_text(encoding="utf-8"))["version"])

            p_208, d_208 = _ext_cli(repo, "install", "--source", str(pkg_src))
            self.assertEqual(0, p_208.returncode, p_208.stdout + p_208.stderr)
            ext = repo / "doc" / "extensions"
            self.assertTrue((ext / "devops" / ".adapt" / "install-input.json").is_file(), "2.0.8 基线应由旧 activation 生成 install-input.json")
            self.assertTrue((repo / ".opencode" / "skill" / "story-adaptation" / "SKILL.md").is_file(), "2.0.8 基线含旧 story-adaptation 桥")
            # 模拟 2.0.8 下已存在业务资产与 .adapt/knowledge-review.md（升级前备份到扩展外）
            (ext / "devops" / "knowledge").mkdir(parents=True, exist_ok=True)
            (ext / "devops" / "knowledge" / "facts").mkdir(parents=True, exist_ok=True)
            (ext / "devops" / "knowledge" / "facts" / "f.md").write_text(
                "---\nname: 事实\nkind: facts\nform: facets\napplies_when: 通用\n---\n\n## 概览\n\n业务事实。\n",
                encoding="utf-8",
            )
            (ext / "devops" / "knowledge" / "manifest.yaml").write_text(
                "entries:\n  - {path: facts/f.md, enabled: true}\nadapted_for: \"2.0.7\"\n",
                encoding="utf-8",
            )
            (ext / "devops" / "adapters" / "scripts").mkdir(parents=True, exist_ok=True)
            (ext / "devops" / "adapters" / "scripts" / "story.js").write_text("module.exports = {};\n", encoding="utf-8")
            (ext / "devops" / "adapters" / "scripts" / "token.js").write_text("module.exports = {};\n", encoding="utf-8")
            rev_208_bytes = b"# preserved review from 2.0.8\n"
            (ext / "devops" / ".adapt" / "knowledge-review.md").write_bytes(rev_208_bytes)
            rev_backup = root / "backup-review.md"
            shutil.copy2(ext / "devops" / ".adapt" / "knowledge-review.md", rev_backup)

            # 2) 同源升级到 2.0.8（无 activation，仅暴露 /story 单桥）
            shutil.rmtree(pkg_src)
            publish_to_demo.pack_external_base(DEV_EXT, pkg_src)
            p_209, d_209 = _ext_cli(repo, "install", "--source", str(pkg_src))
            self.assertEqual(0, p_209.returncode, p_209.stdout + p_209.stderr)
            self.assertEqual(_dev_version(), yaml.safe_load((ext / "devops" / "manifest.yaml").read_text(encoding="utf-8"))["version"])
            self.assertFalse((ext / "devops" / ".adapt" / "install-input.json").exists(), "升级到 2.0.8 后旧 install-input.json 应已退场")
            self.assertTrue((repo / ".opencode" / "skill" / "story" / "SKILL.md").is_file())
            for retired in ("story-adaptation", "story-knowledge", "story-stats"):
                self.assertFalse((repo / ".opencode" / "skill" / retired / "SKILL.md").exists(), f"旧顶层桥 {retired} 应已退场")
                self.assertFalse((repo / ".dsh" / "skills" / retired / "SKILL.md").exists(), f"旧顶层桥 {retired} 应已退场")
            # 旧 --prepare-on-enable 参数明确报错退场
            scan = ext / "devops" / "base" / "skills" / "story-adaptation" / "scripts" / "adapt-scan.mjs"
            r_old_flag = _run(["node", str(scan), "--prepare-on-enable", "--target", str(repo)], repo)
            self.assertNotEqual(0, r_old_flag.returncode)

            # 3) 显式 --apply 在升级后的仓按需创建 devops/.adapt/.gitignore（*\n），写入工作文件并校验 git check-ignore 与 git archive
            r_app = _run(["node", str(scan), "--apply", "--target", str(repo)], repo)
            self.assertEqual(0, r_app.returncode, r_app.stdout + r_app.stderr)
            self.assertEqual(b"*\n", (ext / "devops" / ".adapt" / ".gitignore").read_bytes())
            (ext / "devops" / ".adapt" / "knowledge-review.md").write_bytes(rev_backup.read_bytes())
            r_ign = _run(["git", "check-ignore", "-v", "--no-index", "doc/extensions/devops/.adapt/knowledge-review.md"], repo)
            self.assertEqual(0, r_ign.returncode, r_ign.stdout + r_ign.stderr)
            ign_out = r_ign.stdout.replace("\\", "/")
            # 实测 2.0.8→2.0.8 升级后 Maison 保留历史 doc/extensions/.gitignore 中的 /devops/.adapt 段（若不存在则直接命中 devops/.adapt/.gitignore:1:*）
            self.assertTrue(
                "doc/extensions/devops/.adapt/.gitignore:1:*" in ign_out
                or "doc/extensions/.gitignore:" in ign_out,
                ign_out,
            )
            # 若移除历史 <ext>/.gitignore，单靠 devops/.adapt/.gitignore（*\n）自身仍独立忽略
            ext_gi = ext / ".gitignore"
            saved_ext_gi = ext_gi.read_bytes() if ext_gi.is_file() else None
            if saved_ext_gi is not None:
                ext_gi.unlink()
            try:
                r_ign_self = _run(["git", "check-ignore", "-v", "--no-index", "doc/extensions/devops/.adapt/knowledge-review.md"], repo)
                self.assertEqual(0, r_ign_self.returncode, r_ign_self.stdout + r_ign_self.stderr)
                self.assertIn("doc/extensions/devops/.adapt/.gitignore:1:*", r_ign_self.stdout.replace("\\", "/"))
            finally:
                if saved_ext_gi is not None:
                    ext_gi.write_bytes(saved_ext_gi)

            _run(["git", "add", "."], repo)
            _run(["git", "commit", "-m", "migrated 2.0.8"], repo)
            arch_209 = root / "migrated-209.tar"
            self.assertEqual(0, _run(["git", "archive", "--format=tar", "-o", str(arch_209), "HEAD"], repo).returncode)
            with tarfile.open(arch_209, "r") as tf:
                self.assertEqual([], [n for n in tf.getnames() if "/.adapt" in f"/{n}"])

            # 4–5) S44 共用后继同源升版（2.0.8→2.0.9）、disable、uninstall 与 inspect 资产保全校验（旧 activation 迁入历史）
            watched_mig = [ext / "devops" / "knowledge" / "manifest.yaml", ext / "devops" / "adapters" / "scripts" / "story.js"]
            self._assert_post_adapt_upgrade_disable_uninstall_lifecycle(
                repo, pkg_src, watched_mig, [p.read_bytes() for p in watched_mig],
                ext / "devops" / ".adapt" / "knowledge-review.md", rev_208_bytes,
                ext / "devops" / ".adapt" / ".gitignore",
            )


class S41R2LiveStoryBridgeTests(_S37ActivationAutoAdaptBase):
    def test_s41_r2_live_story_bridge_commands_and_all_routes(self) -> None:
        """S41 R2：从已装唯一 Story 桥打开正文，按正文原命令执行本地需求计时、init 与 status，并核全量 2.0 路由落点。"""
        import re
        with tempfile.TemporaryDirectory(prefix="s41-r2-story-live-") as td:
            root = Path(td)
            pkg = root / "pkg-2.0.8"
            publish_to_demo.pack_external_base(DEV_EXT, pkg)
            repo = root / "consumer"
            _init_repo(repo, adapters=["codex", "opencode", "deepseek-harness"])
            self.assertEqual(0, _ext_cli(repo, "init")[0].returncode)
            p_in, _ = _ext_cli(repo, "install", "--source", str(pkg))
            self.assertEqual(0, p_in.returncode, p_in.stdout + p_in.stderr)

            # 1) 从真实物化的 Codex 桥解析 sourceRel 并打开正文
            bridge = repo / ".codex" / "skills" / "story" / "SKILL.md"
            self.assertTrue(bridge.is_file())
            b_txt = bridge.read_text(encoding="utf-8")
            m_src = re.search(r'"sourceRel"\s*:\s*"([^"]+)"', b_txt)
            self.assertIsNotNone(m_src, b_txt)
            source_rel = m_src.group(1)
            self.assertEqual("doc/extensions/devops/base/skills/story/SKILL.md", source_rel)
            skill_doc = repo / Path(*source_rel.split("/"))
            self.assertTrue(skill_doc.is_file())
            skill_txt = skill_doc.read_text(encoding="utf-8")
            self.assertNotIn("doc/extensions/base/", skill_txt)
            self.assertNotIn("doc/extensions/adapters/", skill_txt)

            # 2) 从正文原样提取计时、init、status 三条命令，按 paths.extension_dir 代入 <ext> 并实际执行（本地需求 LOCAL-R2）
            m_begin = re.search(r"(python\s+<ext>/devops/base/skills/story/scripts/core/usage\.py\s+--project-root\s+\.\s+--feature\s+<AR>\s+--begin\s+--step\s+story)", skill_txt)
            m_init = re.search(r"(python\s+<ext>/devops/base/skills/story/scripts/core/story_flow\.py\s+init\s+--feature\s+<AR>)", skill_txt)
            m_status = re.search(r"(python\s+<ext>/devops/base/skills/story/scripts/core/story_flow\.py\s+status\s+--feature\s+<编号>)", skill_txt)
            self.assertTrue(m_begin and m_init and m_status, "正文缺少计时/init/status 原命令")

            ext_dir = json.loads((repo / "framework.config.json").read_text(encoding="utf-8")).get("paths", {}).get("extension_dir") or "doc/extensions"
            cmd_begin = m_begin.group(1).replace("<ext>", ext_dir).replace("<AR>", "LOCAL-R2").split()
            cmd_init = m_init.group(1).replace("<ext>", ext_dir).replace("<AR>", "LOCAL-R2").split()
            cmd_status = m_status.group(1).replace("<ext>", ext_dir).replace("<编号>", "LOCAL-R2").split()
            for idx, cmd in enumerate((cmd_begin, cmd_init, cmd_status)):
                cmd[0] = sys.executable
                r = _run(cmd, repo)
                self.assertEqual(0, r.returncode, f"step={idx} cmd={cmd}: {r.stdout}{r.stderr}")
                if idx == 2:
                    st_out = json.loads(r.stdout)
                    self.assertEqual("LOCAL-R2", st_out.get("reqNo"), st_out)
                    self.assertTrue(st_out.get("success"), st_out)
                    self.assertNotIn("doc/extensions/base/", r.stdout)

            self.assertTrue((repo / "doc" / "features" / "LOCAL-R2" / "AR" / "story-src" / "materials.json").is_file())
            self.assertTrue((repo / "doc" / "features" / "LOCAL-R2" / "inbox" / "README.md").is_file())
            self.assertTrue((repo / "doc" / "features" / "LOCAL-R2" / ".usage-id").is_file())
            self.assertTrue((repo / "doc" / "usage.json").is_file())
            self.assertFalse((repo / "doc" / "extensions" / "devops" / ".adapt").exists(), "普通 /story 起步不得创建 .adapt/")

            # 3) 核对正文与子路由（update / archive / stats / knowledge / phases / rules）引用的全部 <ext>/devops/base/ 路径均落到真实文件
            base_root = repo / "doc" / "extensions" / "devops" / "base"
            for doc_p in list(base_root.rglob("*.md")) + list(base_root.rglob("*.yaml")):
                if doc_p.name == "upgrade-changes.md":
                    continue
                txt = doc_p.read_text(encoding="utf-8")
                self.assertNotIn("doc/extensions/base/", txt, f"残留旧 1.x 路径: {doc_p}")
                self.assertNotIn("doc/extensions/adapters/", txt, f"残留旧 1.x adapters 路径: {doc_p}")
                for ref in re.findall(r"(?:<ext>|doc/extensions)/devops/base/[A-Za-z0-9_./-]+", txt):
                    resolved = ref.replace("<ext>", ext_dir)
                    if "<" in resolved:
                        continue
                    self.assertTrue((repo / Path(*resolved.split("/"))).exists(), f"{doc_p.name} 引用不存在: {ref}")

            # 4) 核 update --action status 与 story-stats/SKILL.md 实跑命令
            r_upd = _run([sys.executable, "doc/extensions/devops/base/skills/story/scripts/core/story_flow.py", "update", "--feature", "LOCAL-R2", "--action", "status"], repo)
            self.assertEqual(0, r_upd.returncode, r_upd.stdout + r_upd.stderr)
            r_stats = _run([sys.executable, "doc/extensions/devops/base/skills/story-stats/scripts/stats.py", "collect", "--project-root", "."], repo)
            self.assertEqual(0, r_stats.returncode, r_stats.stdout + r_stats.stderr)


if __name__ == "__main__":
    unittest.main()
