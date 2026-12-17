"""S37：安装启用后自动执行 DevOps 适配准备（activation.steps[prepare-adapt]）与原生全生命周期实证。"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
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
    exclude = root / ".git" / "info" / "exclude"
    exclude.parent.mkdir(parents=True, exist_ok=True)
    exclude.write_text("/framework/\n", encoding="utf-8")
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


def _host_bridges(repo: Path) -> dict[str, bytes]:
    """工程里已物化的宿主入口桥（opencode 的 `.opencode/skill/*/SKILL.md`、DSH 的 `.dsh/skills/*/SKILL.md`）。"""
    found: dict[str, bytes] = {}
    for base in (repo / ".opencode" / "skill", repo / ".dsh" / "skills"):
        for p in sorted(base.glob("*/SKILL.md")):
            found[p.relative_to(repo).as_posix()] = p.read_bytes()
    return found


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
        *, include_teardown: bool = True,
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

        # 升级二次稳定：同一新版本再装一次，已装插件树逐字节不变
        devops = installed_mf.parent
        upgraded = {p.relative_to(devops).as_posix(): p.read_bytes() for p in sorted(devops.rglob("*")) if p.is_file()}
        p_up2, d_up2 = _ext_cli(repo, "install", "--source", str(pkg_src))
        self.assertEqual(0, p_up2.returncode, p_up2.stdout + p_up2.stderr)
        self.assertEqual(next_ver, _receipt_version(d_up2), d_up2)
        self.assertEqual(upgraded, {p.relative_to(devops).as_posix(): p.read_bytes()
                                    for p in sorted(devops.rglob("*")) if p.is_file()}, "同版再装改写了已装字节")
        self.assertEqual(snap_bytes, [p.read_bytes() for p in watched])

        if not include_teardown:
            return

        p_dis, _ = _ext_cli(repo, "disable", "devops")
        self.assertEqual(0, p_dis.returncode, p_dis.stdout + p_dis.stderr)
        self.assertEqual(snap_bytes, [p.read_bytes() for p in watched])
        self.assertEqual(work_bytes, work_file.read_bytes(), "S41 无 local 声明后 disable 保留 .adapt/ 工作件供手工清理")
        self.assertEqual(b"*\n", adapt_gi.read_bytes())
        # disable 停：宿主入口撤下，Story 入口不再能打开
        self.assertEqual([], sorted(_host_bridges(repo)), "停用后宿主入口仍在")
        p_off, d_off = _ext_cli(repo, "prepare-skill", "--plugin", "devops", "--skill", "story")
        self.assertNotEqual(0, p_off.returncode, "停用后 Story 入口仍可打开")
        self.assertIn("未启用", str(d_off.get("issue")))
        p_ins_dis, _ = _ext_cli(repo, "inspect")
        self.assertEqual(0, p_ins_dis.returncode, p_ins_dis.stdout + p_ins_dis.stderr)

        p_un, _ = _ext_cli(repo, "uninstall", "devops")
        self.assertEqual(0, p_un.returncode, p_un.stdout + p_un.stderr)
        self.assertEqual(snap_bytes, [p.read_bytes() for p in watched], "正常卸载绝不得删除业务成果")
        self.assertEqual(work_bytes, work_file.read_bytes(), "正常卸载保留非受管 .adapt/ 工作件，明确手工清理边界")
        self.assertEqual(b"*\n", adapt_gi.read_bytes())
        p_ins_un, _ = _ext_cli(repo, "inspect")
        self.assertEqual(0, p_ins_un.returncode, p_ins_un.stdout + p_ins_un.stderr)

    def _verify_r13_five_exits_and_write_protections(
        self,
        repo_a: Path,
        clone_a: Path,
        root: Path,
        dev_ver: str,
        dirty_non_fw,
    ) -> None:
        """R13 + 裁决 6：在克隆与适配节点验证五个出口同源、四类宿主情景、恢复重入、写锁/人改/写失败与同版幂等。"""
        def set_adapters(repo: Path, adapters: list[str]) -> None:
            cfg_p = repo / "framework.config.json"
            cfg = json.loads(cfg_p.read_text(encoding="utf-8"))
            cfg["materialized_adapters"] = adapters
            cfg_p.write_text(json.dumps(cfg, indent=2) + "\n", encoding="utf-8")

        def run_exits(repo: Path) -> dict[str, tuple[subprocess.CompletedProcess, dict | None]]:
            base = repo / "doc" / "extensions" / "devops" / "base" / "skills" / "story-adaptation" / "scripts"
            entries_mjs = base / "entries.mjs"
            scan_mjs = base / "adapt-scan.mjs"
            p_ent = _run(["node", str(entries_mjs), "--project-root", str(repo), "--action", "check"], repo)
            d_ent = json.loads(p_ent.stdout) if p_ent.stdout.strip().startswith("{") else None
            p_chk = _run(["node", str(scan_mjs), "--check", "--target", str(repo)], repo)
            p_st = _run(["node", str(scan_mjs), "--status", "--target", str(repo)], repo)
            d_st = json.loads(p_st.stdout) if p_st.stdout.strip().startswith("{") else None
            p_mark = _run(["node", str(scan_mjs), "--mark-adapted", "--target", str(repo)], repo)
            p_app = _run(["node", str(scan_mjs), "--apply", "--target", str(repo)], repo)
            m_follow = re.search(r"^\[adapt-scan\] 按版本跟进：(\{.*\})$", p_app.stdout, re.M)
            d_follow = json.loads(m_follow.group(1)) if m_follow else None
            return {
                "entries": (p_ent, d_ent),
                "check": (p_chk, None),
                "status": (p_st, d_st),
                "mark": (p_mark, None),
                "apply": (p_app, d_follow),
            }

        cl_cfg_p = clone_a / "framework.config.json"
        cl_cfg_orig = cl_cfg_p.read_bytes()
        cl_mf_p = clone_a / "doc" / "extensions" / "devops" / "knowledge" / "manifest.yaml"
        cl_mf_orig = cl_mf_p.read_bytes()
        cl_adapt_dir = clone_a / "doc" / "extensions" / "devops" / ".adapt"
        cl_agents_p = clone_a / "AGENTS.md"
        cl_agents_orig = cl_agents_p.read_bytes() if cl_agents_p.exists() else None

        try:
            # 1) 干净克隆基线：五出口一致通过且不创建 .adapt/，缺本机独审时 --mark-adapted 仍拒写
            ex0 = run_exits(clone_a)
            self.assertEqual(0, ex0["entries"][0].returncode, ex0["entries"][0].stdout)
            self.assertEqual([], ex0["entries"][1]["problems"])
            self.assertEqual([], ex0["entries"][1]["warnings"])
            self.assertEqual(0, ex0["check"][0].returncode, ex0["check"][0].stderr)
            self.assertEqual(0, ex0["status"][0].returncode, ex0["status"][0].stdout)
            self.assertTrue(ex0["status"][1]["adaptation_complete"])
            self.assertEqual("persisted", ex0["status"][1]["knowledge"]["review"]["source"])
            self.assertEqual(0, ex0["apply"][0].returncode, ex0["apply"][0].stdout + ex0["apply"][0].stderr)
            self.assertIn("零写入", ex0["apply"][0].stdout)
            self.assertIsNotNone(ex0["apply"][1], ex0["apply"][0].stdout)
            self.assertTrue(ex0["apply"][1]["adaptation_complete"])
            self.assertEqual(ex0["status"][1]["entries"], ex0["apply"][1]["entries"])
            self.assertFalse(cl_adapt_dir.exists(), "干净克隆已适配时 --apply 预判不得创建 .adapt/")
            self.assertEqual(2, ex0["mark"][0].returncode, "缺本机独审不得仅凭持久摘要写入游标")
            self.assertEqual(cl_mf_orig, cl_mf_p.read_bytes())

            # 2) 有可用桥另有不支持宿主：warnings/unsupported 独立披露且不替不支持者签桥，仍签适配完成且零 .adapt/ 创建
            set_adapters(clone_a, ["opencode", "unsupported-host"])
            ex_mix = run_exits(clone_a)
            self.assertEqual(0, ex_mix["entries"][0].returncode, ex_mix["entries"][0].stdout)
            self.assertEqual([], ex_mix["entries"][1]["problems"])
            self.assertEqual([".opencode/skill/story/SKILL.md"], ex_mix["entries"][1]["present_bridges"])
            self.assertEqual(1, len(ex_mix["entries"][1]["warnings"]))
            self.assertIn("unsupported-host", ex_mix["entries"][1]["warnings"][0])
            self.assertIn("通过宿主根入口导航读取 Skill", ex_mix["entries"][1]["warnings"][0])
            self.assertEqual(0, ex_mix["check"][0].returncode, ex_mix["check"][0].stderr)
            self.assertIn("宿主入口限制提示", ex_mix["check"][0].stdout)
            self.assertIn("unsupported-host", ex_mix["check"][0].stdout)
            self.assertEqual(0, ex_mix["status"][0].returncode, ex_mix["status"][0].stdout)
            self.assertTrue(ex_mix["status"][1]["adaptation_complete"], ex_mix["status"][1])
            self.assertEqual([], ex_mix["status"][1]["pending_reasons"])
            self.assertEqual([".opencode/skill/story/SKILL.md"], ex_mix["status"][1]["entries"]["present_bridges"])
            self.assertEqual(ex_mix["entries"][1]["warnings"], ex_mix["status"][1]["entries"]["unsupported"])
            self.assertEqual(ex_mix["entries"][1]["warnings"], ex_mix["status"][1]["entries"]["warnings"])
            self.assertEqual(0, ex_mix["apply"][0].returncode, ex_mix["apply"][0].stdout + ex_mix["apply"][0].stderr)
            self.assertIn("零写入", ex_mix["apply"][0].stdout)
            self.assertIn("宿主入口限制提示", ex_mix["apply"][0].stdout)
            self.assertTrue(ex_mix["apply"][1]["adaptation_complete"])
            self.assertEqual(ex_mix["status"][1]["entries"], ex_mix["apply"][1]["entries"])
            self.assertFalse(cl_adapt_dir.exists(), "有可用桥加不支持宿主且已适配时 --apply 预判不得创建 .adapt/")
            self.assertEqual(2, ex_mix["mark"][0].returncode)
            self.assertEqual(cl_mf_orig, cl_mf_p.read_bytes())

            # 3) 全不支持宿主：披露原生导航与限制，同时因无可用桥而五个出口全部不签完成、不重写知识
            set_adapters(clone_a, ["unsupported-host"])
            ex_unsup = run_exits(clone_a)
            self.assertEqual(1, ex_unsup["entries"][0].returncode, ex_unsup["entries"][0].stdout)
            self.assertEqual([], ex_unsup["entries"][1]["present_bridges"])
            self.assertTrue(ex_unsup["entries"][1]["problems"])
            self.assertIn("没有可用桥", ex_unsup["entries"][1]["problems"][0])
            self.assertIn("通过宿主根入口导航读取 Skill", ex_unsup["entries"][1]["problems"][0])
            self.assertTrue(ex_unsup["entries"][1]["warnings"])
            self.assertEqual(1, ex_unsup["check"][0].returncode)
            self.assertIn("宿主入口", ex_unsup["check"][0].stderr)
            self.assertEqual(1, ex_unsup["status"][0].returncode, ex_unsup["status"][0].stdout)
            self.assertFalse(ex_unsup["status"][1]["adaptation_complete"])
            self.assertEqual(["plugin_entries:1"], ex_unsup["status"][1]["pending_reasons"])
            self.assertEqual(ex_unsup["entries"][1]["problems"], ex_unsup["status"][1]["entries"]["problems"])
            self.assertEqual(2, ex_unsup["mark"][0].returncode)
            self.assertEqual(cl_mf_orig, cl_mf_p.read_bytes())
            self.assertEqual(1, ex_unsup["apply"][0].returncode, ex_unsup["apply"][0].stdout + ex_unsup["apply"][0].stderr)
            self.assertTrue((cl_adapt_dir / ".gitignore").is_file(), "--apply 预判应随入口未过判定未完成")
            self.assertIn("知识可用", ex_unsup["apply"][0].stdout)
            self.assertIn("宿主入口问题", ex_unsup["apply"][0].stdout)
            self.assertIn("无需重写或重审知识", ex_unsup["apply"][0].stdout)
            self.assertNotIn("交独立审查", ex_unsup["apply"][0].stdout)
            self.assertNotIn("现在做这些适配吗", ex_unsup["apply"][0].stdout)
            self.assertFalse(ex_unsup["apply"][1]["adaptation_complete"])
            self.assertEqual(["plugin_entries:1"], ex_unsup["apply"][1]["pending_reasons"])
            self.assertEqual(ex_unsup["status"][1]["entries"], ex_unsup["apply"][1]["entries"])
            shutil.rmtree(cl_adapt_dir, ignore_errors=True)

            # 4) 两座受支持已选桥缺一（opencode + claude 缺 claude）：五个出口统一报缺且不要求重写知识
            set_adapters(clone_a, ["opencode", "claude"])
            ex_miss = run_exits(clone_a)
            self.assertEqual(1, ex_miss["entries"][0].returncode, ex_miss["entries"][0].stdout)
            self.assertIn(".claude/commands/story.md", "\n".join(ex_miss["entries"][1]["problems"]))
            self.assertEqual([".opencode/skill/story/SKILL.md"], ex_miss["entries"][1]["present_bridges"])
            self.assertEqual(1, ex_miss["check"][0].returncode)
            self.assertIn(".claude/commands/story.md", ex_miss["check"][0].stderr)
            self.assertEqual(1, ex_miss["status"][0].returncode, ex_miss["status"][0].stdout)
            self.assertFalse(ex_miss["status"][1]["adaptation_complete"])
            self.assertEqual(["plugin_entries:1"], ex_miss["status"][1]["pending_reasons"])
            self.assertEqual(ex_miss["entries"][1]["problems"], ex_miss["status"][1]["entries"]["problems"])
            self.assertEqual(2, ex_miss["mark"][0].returncode)
            self.assertEqual(cl_mf_orig, cl_mf_p.read_bytes())
            self.assertEqual(1, ex_miss["apply"][0].returncode, ex_miss["apply"][0].stdout + ex_miss["apply"][0].stderr)
            self.assertIn("知识可用", ex_miss["apply"][0].stdout)
            self.assertIn(".claude/commands/story.md", ex_miss["apply"][0].stdout)
            self.assertIn("无需重写或重审知识", ex_miss["apply"][0].stdout)
            self.assertFalse(ex_miss["apply"][1]["adaptation_complete"])
            self.assertEqual(["plugin_entries:1"], ex_miss["apply"][1]["pending_reasons"])
            self.assertEqual(ex_miss["status"][1]["entries"], ex_miss["apply"][1]["entries"])

            # 5) 恢复后重入：补齐物化桥后清理临时 .adapt/ 再重入，五出口全部恢复且不再写 .adapt/
            p_mat, _ = _ext_cli(clone_a, "materialize")
            self.assertEqual(0, p_mat.returncode, p_mat.stdout + p_mat.stderr)
            shutil.rmtree(cl_adapt_dir, ignore_errors=True)
            ex_rec = run_exits(clone_a)
            self.assertEqual(0, ex_rec["entries"][0].returncode, ex_rec["entries"][0].stdout)
            self.assertEqual([".claude/commands/story.md", ".opencode/skill/story/SKILL.md"],
                             sorted(ex_rec["entries"][1]["present_bridges"]))
            self.assertEqual(0, ex_rec["check"][0].returncode, ex_rec["check"][0].stderr)
            self.assertEqual(0, ex_rec["status"][0].returncode, ex_rec["status"][0].stdout)
            self.assertTrue(ex_rec["status"][1]["adaptation_complete"])
            self.assertEqual("persisted", ex_rec["status"][1]["knowledge"]["review"]["source"])
            self.assertEqual(0, ex_rec["apply"][0].returncode, ex_rec["apply"][0].stdout + ex_rec["apply"][0].stderr)
            self.assertIn("零写入", ex_rec["apply"][0].stdout)
            self.assertTrue(ex_rec["apply"][1]["adaptation_complete"])
            self.assertFalse(cl_adapt_dir.exists(), "恢复后干净克隆重入 --apply 不得新建 .adapt/")
        finally:
            cl_cfg_p.write_bytes(cl_cfg_orig)
            shutil.rmtree(clone_a / ".claude", ignore_errors=True)
            (clone_a / "CLAUDE.md").unlink(missing_ok=True)
            if cl_agents_orig is None:
                cl_agents_p.unlink(missing_ok=True)
            else:
                cl_agents_p.write_bytes(cl_agents_orig)
            shutil.rmtree(cl_adapt_dir, ignore_errors=True)

        self.assertEqual([], dirty_non_fw(clone_a))

        # 6) 写保护与 --mark-adapted 入口门禁（在带本机独审报告的独立克隆上验证，不动 repo_a 基准资产）
        guard_repo = root / "repo-write-guard"
        self.assertEqual(0, _run(["git", "clone", str(repo_a), str(guard_repo)], root).returncode)
        _link_fw(guard_repo)
        g_ext = guard_repo / "doc" / "extensions"
        g_adapt = g_ext / "devops" / ".adapt"
        g_adapt.mkdir(parents=True, exist_ok=True)
        shutil.copy2(repo_a / "doc" / "extensions" / "devops" / ".adapt" / ".gitignore", g_adapt / ".gitignore")
        shutil.copy2(repo_a / "doc" / "extensions" / "devops" / ".adapt" / "knowledge-review.md", g_adapt / "knowledge-review.md")
        g_scan = g_ext / "devops" / "base" / "skills" / "story-adaptation" / "scripts" / "adapt-scan.mjs"
        g_mf = g_ext / "devops" / "knowledge" / "manifest.yaml"
        g_cfg_orig = (guard_repo / "framework.config.json").read_bytes()

        # 6a) 即使有本机有效独审，入口不合格（全不支持 / 两座缺一）仍阻断 --mark-adapted；有可用桥+不支持放行并披露
        try:
            mf_snap = g_mf.read_bytes()
            for bad_adapters in (["unsupported-host"], ["opencode", "claude"]):
                set_adapters(guard_repo, bad_adapters)
                p_bad_mark = _run(["node", str(g_scan), "--mark-adapted", "--target", str(guard_repo)], guard_repo)
                self.assertEqual(2, p_bad_mark.returncode, f"{bad_adapters}: {p_bad_mark.stdout}{p_bad_mark.stderr}")
                self.assertIn("宿主入口核对不符", p_bad_mark.stderr)
                self.assertEqual(mf_snap, g_mf.read_bytes())

            set_adapters(guard_repo, ["opencode", "unsupported-host"])
            p_mix_mark = _run(["node", str(g_scan), "--mark-adapted", "--target", str(guard_repo)], guard_repo)
            self.assertEqual(0, p_mix_mark.returncode, p_mix_mark.stdout + p_mix_mark.stderr)
            self.assertIn("宿主入口限制提示", p_mix_mark.stdout)
            self.assertIn("已一致零写入", p_mix_mark.stdout)
            self.assertEqual(mf_snap, g_mf.read_bytes())
        finally:
            (guard_repo / "framework.config.json").write_bytes(g_cfg_orig)

        # 6b) 同版幂等
        for _ in range(2):
            p_idem = _run(["node", str(g_scan), "--mark-adapted", "--target", str(guard_repo)], guard_repo)
            self.assertEqual(0, p_idem.returncode, p_idem.stdout + p_idem.stderr)
            self.assertIn("已一致零写入", p_idem.stdout)
            self.assertEqual(mf_snap, g_mf.read_bytes())

        # 6c) 写锁互斥：冲突指回锁文件与持有者信息且不自动清除他人锁，移除后可重入
        lock_file = g_adapt / ".knowledge-manifest.lock"
        lock_bytes = json.dumps({"pid": 999999, "startedAt": "2026-12-17T00:00:00.000Z"}).encode("utf-8")
        lock_file.write_bytes(lock_bytes)
        try:
            for args in (["--mark-adapted"], ["--apply"]):
                p_lk = _run(["node", str(g_scan), *args, "--target", str(guard_repo)], guard_repo)
                self.assertEqual(1, p_lk.returncode, f"{args}: {p_lk.stdout}{p_lk.stderr}")
                self.assertIn(".adapt/.knowledge-manifest.lock", p_lk.stderr)
                self.assertIn("999999", p_lk.stderr)
                self.assertEqual(lock_bytes, lock_file.read_bytes(), "不得自动清除他人持有的写锁")
                self.assertEqual(mf_snap, g_mf.read_bytes())
        finally:
            lock_file.unlink(missing_ok=True)
        self.assertEqual(0, _run(["node", str(g_scan), "--mark-adapted", "--target", str(guard_repo)], guard_repo).returncode)

        # 6d) 写前人工修改停止：落盘临时件 fsync 后替换前人改清单，立即中止、保留人改原件并清理临时文件与锁
        mf_behind = re.sub(r'^adapted_for:\s*[^\r\n]*', 'adapted_for: "2.0.7"', mf_snap.decode("utf-8"), count=1, flags=re.M)
        self.assertIn('"2.0.7"', mf_behind)
        g_mf.write_bytes(mf_behind.encode("utf-8"))
        hook_human_js = (
            "import fs from 'node:fs';\n"
            "import { syncBuiltinESMExports } from 'node:module';\n"
            "import { pathToFileURL } from 'node:url';\n"
            "const [scanPath, repoRoot, mfPath] = process.argv.slice(1);\n"
            "const origFsync = fs.fsyncSync;\n"
            "let edited = false;\n"
            "fs.fsyncSync = (fd) => {\n"
            "  origFsync(fd);\n"
            "  if (!edited) {\n"
            "    edited = true;\n"
            "    fs.appendFileSync(mfPath, '# human-concurrent-edit\\n', 'utf8');\n"
            "  }\n"
            "};\n"
            "syncBuiltinESMExports();\n"
            "process.argv = [process.execPath, scanPath, '--mark-adapted', '--target', repoRoot];\n"
            "try {\n"
            "  await import(pathToFileURL(scanPath).href);\n"
            "} finally {\n"
            "  fs.fsyncSync = origFsync;\n"
            "  syncBuiltinESMExports();\n"
            "}\n"
        )
        p_human = subprocess.run(
            ["node", "--input-type=module", "-e", hook_human_js, str(g_scan), str(guard_repo), str(g_mf)],
            cwd=str(guard_repo), stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8", errors="replace", check=False,
        )
        self.assertEqual(1, p_human.returncode, p_human.stdout + p_human.stderr)
        self.assertIn("已被修改：已停止写入并保留原件", p_human.stderr)
        human_mf_bytes = g_mf.read_bytes()
        self.assertIn(b"# human-concurrent-edit\n", human_mf_bytes)
        self.assertIn(b'adapted_for: "2.0.7"', human_mf_bytes)
        self.assertEqual([], list((g_ext / "devops" / "knowledge").glob(".manifest.yaml.tmp.*")))
        self.assertFalse(lock_file.exists())

        # 6e) 原子替换写失败保原件并清理临时文件与锁，故障消除后重入完成
        hook_fail_js = (
            "import fs from 'node:fs';\n"
            "import { syncBuiltinESMExports } from 'node:module';\n"
            "import { pathToFileURL } from 'node:url';\n"
            "const [scanPath, repoRoot] = process.argv.slice(1);\n"
            "const origRename = fs.renameSync;\n"
            "fs.renameSync = () => { const e = new Error('injected rename EIO'); e.code = 'EIO'; throw e; };\n"
            "syncBuiltinESMExports();\n"
            "process.argv = [process.execPath, scanPath, '--mark-adapted', '--target', repoRoot];\n"
            "try {\n"
            "  await import(pathToFileURL(scanPath).href);\n"
            "} finally {\n"
            "  fs.renameSync = origRename;\n"
            "  syncBuiltinESMExports();\n"
            "}\n"
        )
        p_fail = subprocess.run(
            ["node", "--input-type=module", "-e", hook_fail_js, str(g_scan), str(guard_repo)],
            cwd=str(guard_repo), stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8", errors="replace", check=False,
        )
        self.assertEqual(1, p_fail.returncode, p_fail.stdout + p_fail.stderr)
        self.assertIn("原子替换", p_fail.stderr)
        self.assertEqual(human_mf_bytes, g_mf.read_bytes(), "替换写失败时必须逐字节保留原件")
        self.assertEqual([], list((g_ext / "devops" / "knowledge").glob(".manifest.yaml.tmp.*")))
        self.assertFalse(lock_file.exists(), "写失败后必须清理写锁以支持重入")

        p_reenter = _run(["node", str(g_scan), "--mark-adapted", "--target", str(guard_repo)], guard_repo)
        self.assertEqual(0, p_reenter.returncode, p_reenter.stdout + p_reenter.stderr)
        self.assertIn("已写入", p_reenter.stdout)
        reentered_text = g_mf.read_text(encoding="utf-8")
        self.assertEqual(dev_ver, str(yaml.safe_load(reentered_text)["adapted_for"]))
        self.assertIn("# human-concurrent-edit\n", reentered_text, "重入更新游标须保留原人工注释")
        p_reenter_idem = _run(["node", str(g_scan), "--mark-adapted", "--target", str(guard_repo)], guard_repo)
        self.assertEqual(0, p_reenter_idem.returncode, p_reenter_idem.stdout + p_reenter_idem.stderr)
        self.assertIn("已一致零写入", p_reenter_idem.stdout)


class S37ActivationAutoAdaptTests(_S37ActivationAutoAdaptBase):
    def test_s37_fresh_install_no_enable_enable_reinstall_upgrade_clone_and_disable(self) -> None:
        import re  # noqa: PLC0415

        def devops_tree(repo: Path) -> dict[str, bytes]:
            devops = repo / "doc" / "extensions" / "devops"
            return {p.relative_to(devops).as_posix(): p.read_bytes() for p in sorted(devops.rglob("*")) if p.is_file()}

        with tempfile.TemporaryDirectory(prefix="s37-lifecycle-") as td:
            root = Path(td)
            pkg_209 = root / "pkg-2.0.8"
            shutil.copytree(self.pkg, pkg_209)
            dev_ver = str(yaml.safe_load((pkg_209 / "manifest.yaml").read_text(encoding="utf-8"))["version"])

            # 1) S41 证据组 1：新包首装默认启用 → 无 activation、无 .adapt/、无 install-input.json；
            #    prepare-skill 仅打开唯一顶层 story，3 个多余顶层桥退场，零写共享业务文件
            repo_a = root / "repo-fresh"
            _init_repo(repo_a)
            p_init, _ = _ext_cli(repo_a, "init")
            self.assertEqual(0, p_init.returncode, p_init.stdout + p_init.stderr)
            p_inst, d_inst = _ext_cli(repo_a, "install", "--source", str(pkg_209))
            self.assertEqual(0, p_inst.returncode, p_inst.stdout + p_inst.stderr)
            self.assertEqual(dev_ver, _receipt_version(d_inst), d_inst)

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
            # 废 action 必须仍拒：已退出的 1.x 入口动作在真实已装树上仍被拒收（只认退出码，不认旧错误文字）
            entries_a = ext_a / "devops" / "base" / "skills" / "story-adaptation" / "scripts" / "entries.mjs"
            for retired_action in ("plan", "materialize"):
                r_ret = _run(["node", str(entries_a), "--project-root", str(repo_a), "--action", retired_action], repo_a)
                self.assertEqual(2, r_ret.returncode, f"已退出的 --action {retired_action} 仍被接受")

            # 2) 首装 --no-enable：真安装但未启用 → 宿主入口不物化、Story 入口打不开、零 .adapt/ 与零业务写
            repo_b = root / "repo-no-enable"
            _init_repo(repo_b)
            self.assertEqual(0, _ext_cli(repo_b, "init")[0].returncode)
            p_noen, d_noen = _ext_cli(repo_b, "install", "--source", str(pkg_209), "--no-enable")
            self.assertEqual(0, p_noen.returncode, p_noen.stdout + p_noen.stderr)
            self.assertEqual((dev_ver, "installed"),
                             next((i["version"], i["state"]) for i in d_noen["inspection"]["installations"] if i["ability"] == "devops"))
            self.assertEqual({}, _host_bridges(repo_b), "未启用的插件不该物化宿主入口")
            p_off, d_off = _ext_cli(repo_b, "prepare-skill", "--plugin", "devops", "--skill", "story")
            self.assertNotEqual(0, p_off.returncode, "未启用时 Story 入口仍可打开")
            self.assertIn("未启用", str(d_off.get("issue")))
            self.assertFalse((repo_b / "doc" / "extensions" / "devops" / ".adapt").exists())
            p_en, _ = _ext_cli(repo_b, "enable", "devops")
            self.assertEqual(0, p_en.returncode, p_en.stdout + p_en.stderr)
            self.assertEqual([".dsh/skills/story/SKILL.md", ".opencode/skill/story/SKILL.md"], sorted(_host_bridges(repo_b)))
            self.assertFalse((repo_b / "doc" / "extensions" / "devops" / ".adapt").exists())
            # 启用后按物化出来的宿主桥实际运行 Story 入口
            bridge_b = repo_b / ".opencode" / "skill" / "story" / "SKILL.md"
            m_src = re.search(r'"sourceRel"\s*:\s*"([^"]+)"', bridge_b.read_text(encoding="utf-8"))
            self.assertIsNotNone(m_src, bridge_b.read_text(encoding="utf-8"))
            skill_txt = (repo_b / Path(*m_src.group(1).split("/"))).read_text(encoding="utf-8")
            m_cli = re.search(r"(node\s+<ext>/devops/base/skills/story/scripts/core/story-cli\.mjs)\s+<子命令>\s+--feature\s+<编号>", skill_txt)
            self.assertTrue(m_cli, "正文缺少 story-cli 主入口")
            ext_dir = json.loads((repo_b / "framework.config.json").read_text(encoding="utf-8")).get("paths", {}).get("extension_dir") or "doc/extensions"
            r_live = _run(m_cli.group(1).replace("<ext>", ext_dir).split() + ["next", "--feature", "LOCAL-S37", "--json"], repo_b)
            self.assertEqual(0, r_live.returncode, r_live.stdout + r_live.stderr)
            live = json.loads(r_live.stdout)
            self.assertEqual(("LOCAL-S37", True, "local"), (live.get("feature"), live.get("ok"), live.get("source")))
            self.assertTrue((repo_b / "doc" / "features" / "LOCAL-S37" / "AR" / "story-src" / "state.json").is_file())
            # 启用二次稳定：再 enable 一次零改写
            host_b = (repo_b / "doc" / "extensions" / "manifest.yaml").read_bytes()
            bridges_b = _host_bridges(repo_b)
            p_en2, d_en2 = _ext_cli(repo_b, "enable", "devops")
            self.assertEqual(0, p_en2.returncode, p_en2.stdout + p_en2.stderr)
            self.assertFalse(d_en2["mutation"]["changed"], d_en2["mutation"])
            self.assertEqual(host_b, (repo_b / "doc" / "extensions" / "manifest.yaml").read_bytes())
            self.assertEqual(bridges_b, _host_bridges(repo_b))

            # 3) 在 repo_a 显式 adapt（--apply 按需创建 .adapt/.gitignore + 独审 + 对接 + 游标 2.0.8）
            shutil.copytree(REPO_ROOT / "test" / "fixtures" / "demo-extension" / "knowledge", ext_a / "knowledge")
            ad_dir = ext_a / "devops" / "adapters" / "scripts"
            ad_dir.mkdir(parents=True, exist_ok=True)
            (ad_dir / "story.js").write_text("module.exports = { ok: true };\n", encoding="utf-8")
            (ad_dir / "token.js").write_text("module.exports = { token: 'ok' };\n", encoding="utf-8")
            scan_a = ext_a / "devops" / "base" / "skills" / "story-adaptation" / "scripts" / "adapt-scan.mjs"
            self.assertEqual(0, _run(["node", str(scan_a), "--apply", "--target", str(repo_a)], repo_a).returncode)
            adapt_gi = ext_a / "devops" / ".adapt" / ".gitignore"
            ci_a = _run(["git", "check-ignore", "-v", "--no-index", "doc/extensions/devops/.adapt/knowledge-review.md"], repo_a)
            self.assertEqual(0, ci_a.returncode, ci_a.stdout + ci_a.stderr)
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

            # 4) 同版同源重装 → 身份不变、已装插件树与 .adapt/ 工作件原字节保留
            before_reinstall = devops_tree(repo_a)
            p_re, d_re = _ext_cli(repo_a, "install", "--source", str(pkg_209))
            self.assertEqual(0, p_re.returncode, p_re.stdout + p_re.stderr)
            self.assertEqual(dev_ver, _receipt_version(d_re), d_re)
            self.assertEqual(before_reinstall, devops_tree(repo_a), "同版重装改写了已装字节")
            self.assertEqual(snap_bytes, [p.read_bytes() for p in watched])
            self.assertEqual(work_bytes, work_note.read_bytes())

            # 5) S41 证据组 1：干净克隆 + prepare-skill + 只读 --status → 零 .adapt/ 创建，已就绪且零脏文件；二次运行仍稳定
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

            def dirty_non_fw(repo: Path) -> list[str]:
                return [l for l in _run(["git", "status", "--porcelain"], repo).stdout.splitlines() if l.strip() != "?? framework/"]

            self.assertEqual([], dirty_non_fw(clone_a), "干净克隆运行后不得产生非忽略改动")
            cl_tree = devops_tree(clone_a)
            p_cl_ps2, _ = _ext_cli(clone_a, "prepare-skill", "--plugin", "devops", "--skill", "story")
            self.assertEqual(0, p_cl_ps2.returncode, p_cl_ps2.stdout + p_cl_ps2.stderr)
            cl_st2 = json.loads(_run(["node", str(cl_scan), "--status", "--target", str(clone_a)], clone_a).stdout)
            self.assertTrue(cl_st2["adaptation_complete"])
            self.assertEqual(cl_tree, devops_tree(clone_a), "克隆里二次运行改写了已装字节")
            self.assertFalse((clone_a / "doc" / "extensions" / "devops" / ".adapt").exists())
            self.assertEqual([], dirty_non_fw(clone_a))

            # 5b) R13 + 裁决 6：统一五出口（entries check / --check / --status / --apply 预判 & printFollowUp / --mark-adapted）与适配写保护
            self._verify_r13_five_exits_and_write_protections(repo_a, clone_a, root, dev_ver, dirty_non_fw)

            # 6) S41/S44 共用后继升版→停用→卸载→inspect 校验（全新历史）
            self._assert_post_adapt_upgrade_disable_uninstall_lifecycle(
                repo_a, pkg_209, watched, snap_bytes, work_note, work_bytes, adapt_gi,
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

            # 2) 从正文原样提取主入口与 status 命令，按 paths.extension_dir 代入 <ext> 并实际执行（本地需求 LOCAL-R2）
            m_cli = re.search(r"(node\s+<ext>/devops/base/skills/story/scripts/core/story-cli\.mjs)\s+<子命令>\s+--feature\s+<编号>", skill_txt)
            m_status = re.search(r"(node\s+<ext>/devops/base/skills/story/scripts/core/story-cli\.mjs\s+status\s+--feature\s+<编号>\s+--json)", skill_txt)
            self.assertTrue(m_cli and m_status, "正文缺少 story-cli 主入口或 status 原命令")

            ext_dir = json.loads((repo / "framework.config.json").read_text(encoding="utf-8")).get("paths", {}).get("extension_dir") or "doc/extensions"
            cmd_next = m_cli.group(1).replace("<ext>", ext_dir).split() + ["next", "--feature", "LOCAL-R2", "--json"]
            cmd_status = m_status.group(1).replace("<ext>", ext_dir).replace("<编号>", "LOCAL-R2").split()
            for idx, cmd in enumerate((cmd_next, cmd_status)):
                r = _run(cmd, repo)
                self.assertEqual(0, r.returncode, f"step={idx} cmd={cmd}: {r.stdout}{r.stderr}")
                out = json.loads(r.stdout)
                self.assertEqual("LOCAL-R2", out.get("feature"), out)
                self.assertTrue(out.get("ok"), out)
                self.assertEqual("local", out.get("source"), out)
                self.assertNotIn("doc/extensions/base/", r.stdout)

            self.assertTrue((repo / "doc" / "features" / "LOCAL-R2" / "AR" / "story-src" / "state.json").is_file())
            self.assertTrue((repo / "doc" / "features" / "LOCAL-R2" / "inbox" / "README.md").is_file())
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

            # 4) 核 story-cli 只读 status 与 story-stats/SKILL.md 实跑命令
            r_upd = _run(cmd_status, repo)
            self.assertEqual(0, r_upd.returncode, r_upd.stdout + r_upd.stderr)
            r_stats = _run([sys.executable, "doc/extensions/devops/base/skills/story-stats/scripts/stats.py", "collect", "--project-root", "."], repo)
            self.assertEqual(0, r_stats.returncode, r_stats.stdout + r_stats.stderr)


if __name__ == "__main__":
    unittest.main()
