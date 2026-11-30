"""S37：安装启用后自动执行 DevOps 适配准备（activation.steps[prepare-adapt]）与原生全生命周期实证。"""
from __future__ import annotations

import json
import os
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
    proc = _run([NPX, "ts-node", "scripts/extension.ts", *args, "--project-root", str(repo), "--json"],
                repo / "framework" / "harness")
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
    p = ext / "devops" / "knowledge-review.md"
    p.write_text(
        f"# 知识审查报告\n\n```yaml\nknowledge_review:\n  digest: {digest}\n"
        f"  executor: controlled-s37-standin\n  blocking: []\n  unreviewed: []\n  files:\n{rows}```\n",
        encoding="utf-8",
    )
    return p.read_bytes()


class S37ActivationAutoAdaptTests(unittest.TestCase):
    """覆盖 S37 原生 activation local step、prepare-skill、分流与保持、异常拒绝和桥冲突保护。"""

    def test_s37_fresh_install_no_enable_enable_reinstall_upgrade_clone_and_disable(self) -> None:
        with tempfile.TemporaryDirectory(prefix="s37-lifecycle-") as td:
            root = Path(td)
            pkg_208 = root / "pkg-2.0.8"
            publish_to_demo.pack_external_base(DEV_EXT, pkg_208)

            # 1) 首装默认启用 → 自动运行 prepare-adapt，生成 .adapt/install-input.json（待建档），零写共享业务文件，prepare-skill 返回真实路径
            repo_a = root / "repo-fresh"
            _init_repo(repo_a)
            p_init, _ = _ext_cli(repo_a, "init")
            self.assertEqual(0, p_init.returncode, p_init.stdout + p_init.stderr)
            p_inst, d_inst = _ext_cli(repo_a, "install", "--source", str(pkg_208))
            self.assertEqual(0, p_inst.returncode, p_inst.stdout + p_inst.stderr)

            ext_a = repo_a / "doc" / "extensions"
            inp_file = ext_a / "devops" / ".adapt" / "install-input.json"
            self.assertTrue(inp_file.is_file(), f"默认安装启用未生成 .adapt/install-input.json: {d_inst}")
            inp_doc = json.loads(inp_file.read_text(encoding="utf-8"))
            self.assertEqual("2.0.8", inp_doc["plugin_version"])
            self.assertEqual("story-adaptation", inp_doc["adapt_skill_id"])
            self.assertEqual("待建档", inp_doc["knowledge_state"])
            self.assertTrue(inp_doc["needs_adapt"])
            self.assertFalse((ext_a / "devops" / "knowledge" / "manifest.yaml").exists(), "local prepare 不得越界写业务知识清单")
            self.assertFalse((ext_a / "devops" / "adaptation.yaml").exists(), "local prepare 不得越界写游标")
            self.assertFalse((repo_a / "doc" / "usage.json").exists(), "local prepare 不得越界写 usage.json")

            p_ps, d_ps = _ext_cli(repo_a, "prepare-skill", "--plugin", "devops", "--skill", "story-adaptation")
            self.assertEqual(0, p_ps.returncode, p_ps.stdout + p_ps.stderr)
            ps_path = str(d_ps.get("path") or (d_ps.get("skill") or {}).get("path") or "")
            self.assertTrue(ps_path.endswith("base/skills/story-adaptation/SKILL.md"), d_ps)
            for sid in ("story", "story-adaptation", "story-knowledge", "story-stats"):
                self.assertTrue((repo_a / ".opencode" / "skill" / sid / "SKILL.md").is_file(), sid)
                self.assertTrue((repo_a / ".dsh" / "skills" / sid / "SKILL.md").is_file(), sid)

            # 2) 首装 --no-enable → 不触发 prepare-adapt；显式 enable 后触发
            repo_b = root / "repo-no-enable"
            _init_repo(repo_b)
            self.assertEqual(0, _ext_cli(repo_b, "init")[0].returncode)
            p_noen, _ = _ext_cli(repo_b, "install", "--source", str(pkg_208), "--no-enable")
            self.assertEqual(0, p_noen.returncode, p_noen.stdout + p_noen.stderr)
            inp_b = repo_b / "doc" / "extensions" / "devops" / ".adapt" / "install-input.json"
            self.assertFalse(inp_b.exists(), "--no-enable 安装时不得执行 prepare-adapt")

            p_en, _ = _ext_cli(repo_b, "enable", "devops")
            self.assertEqual(0, p_en.returncode, p_en.stdout + p_en.stderr)
            self.assertTrue(inp_b.is_file(), "显式 enable 后必须生成 .adapt/install-input.json")
            self.assertEqual("2.0.8", json.loads(inp_b.read_text(encoding="utf-8"))["plugin_version"])

            # 3) 在 repo_a 完成真实适配（知识清单 + 有效独审 + 私有对接 + 游标 2.0.8）
            shutil.copytree(DEMO_EXT / "knowledge", ext_a / "knowledge")
            ad_dir = ext_a / "devops" / "adapters" / "scripts"
            ad_dir.mkdir(parents=True, exist_ok=True)
            (ad_dir / "story.js").write_text("module.exports = { ok: true };\n", encoding="utf-8")
            (ad_dir / "token.js").write_text("module.exports = { token: 'ok' };\n", encoding="utf-8")
            scan_a = ext_a / "devops" / "base" / "skills" / "story-adaptation" / "scripts" / "adapt-scan.mjs"
            self.assertEqual(0, _run(["node", str(scan_a), "--apply", "--target", str(repo_a)], repo_a).returncode)
            st_a = json.loads(_run(["node", str(scan_a), "--status", "--target", str(repo_a)], repo_a).stdout)
            _write_valid_review(ext_a, st_a["knowledge"]["digest"], st_a["knowledge"]["files"])
            self.assertEqual(0, _run(["node", str(scan_a), "--mark-adapted", "--target", str(repo_a)], repo_a).returncode)

            watched = [
                ext_a / "devops" / "knowledge" / "manifest.yaml",
                ext_a / "devops" / "knowledge-review.md",
                ext_a / "devops" / "adaptation.yaml",
                ad_dir / "story.js",
                repo_a / "doc" / "usage.json",
            ]
            snap_bytes = [p.read_bytes() for p in watched]

            # 4) 同版同源重装 → ready 复用，全部业务资产零覆盖
            p_re, _ = _ext_cli(repo_a, "install", "--source", str(pkg_208))
            self.assertEqual(0, p_re.returncode, p_re.stdout + p_re.stderr)
            self.assertEqual(snap_bytes, [p.read_bytes() for p in watched])
            self.assertTrue(inp_file.is_file())

            # 5) 干净克隆 + prepare-skill → 仅生成 .adapt/install-input.json（needs_adapt=False，已就绪），业务资产零改动
            _run(["git", "add", ".gitignore", "doc/usage.json", "doc/extensions", ".opencode", ".dsh"], repo_a)
            self.assertEqual(0, _run(["git", "commit", "-m", "adapted 2.0.8"], repo_a).returncode)
            clone_a = root / "clone-a"
            self.assertEqual(0, _run(["git", "clone", str(repo_a), str(clone_a)], root).returncode)
            _link_fw(clone_a)
            clone_inp = clone_a / "doc" / "extensions" / "devops" / ".adapt" / "install-input.json"
            self.assertFalse(clone_inp.exists(), "干净克隆中 .adapt/ 不应入库")
            p_cl_ps, _ = _ext_cli(clone_a, "prepare-skill", "--plugin", "devops", "--skill", "story-adaptation")
            self.assertEqual(0, p_cl_ps.returncode, p_cl_ps.stdout + p_cl_ps.stderr)
            self.assertTrue(clone_inp.is_file())
            cl_doc = json.loads(clone_inp.read_text(encoding="utf-8"))
            self.assertEqual("2.0.8", cl_doc["plugin_version"])
            self.assertEqual("已就绪", cl_doc["knowledge_state"])
            self.assertFalse(cl_doc["needs_adapt"])
            dirty_non_fw = [l for l in _run(["git", "status", "--porcelain"], clone_a).stdout.splitlines() if l.strip() != "?? framework/"]
            self.assertEqual([], dirty_non_fw, f"干净克隆 local 准备不得修改或新增非忽略文件：{dirty_non_fw}")

            # 6) 停用 → 清理 .adapt/install-input.json，全部业务资产原字节保全；停用状态下从同源升级至真实 2.0.9 仍保持停用
            p_dis, _ = _ext_cli(repo_a, "disable", "devops")
            self.assertEqual(0, p_dis.returncode, p_dis.stdout + p_dis.stderr)
            self.assertFalse(inp_file.exists(), "disable 后必须退出 local 步骤产物 .adapt/install-input.json")
            self.assertEqual(snap_bytes, [p.read_bytes() for p in watched], "disable 不得破坏任何业务资产")

            m_src = pkg_208 / "manifest.yaml"
            m_src.write_text(m_src.read_text(encoding="utf-8").replace('version: "2.0.8"', 'version: "2.0.9"', 1), encoding="utf-8")

            p_up_dis, _ = _ext_cli(repo_a, "install", "--source", str(pkg_208))
            self.assertEqual(0, p_up_dis.returncode, p_up_dis.stdout + p_up_dis.stderr)
            self.assertFalse(inp_file.exists(), "停用态升级必须保持停用，不得运行 prepare-adapt")
            self.assertEqual(snap_bytes, [p.read_bytes() for p in watched])

            # 7a) 停用态升版后重新启用 2.0.9 → 生成新版 .adapt/install-input.json（needs_adapt=True），业务资产原字节保全
            p_en_209, _ = _ext_cli(repo_a, "enable", "devops")
            self.assertEqual(0, p_en_209.returncode, p_en_209.stdout + p_en_209.stderr)
            self.assertTrue(inp_file.is_file())
            doc_209 = json.loads(inp_file.read_text(encoding="utf-8"))
            self.assertEqual("2.0.9", doc_209["plugin_version"])
            self.assertTrue(doc_209["needs_adapt"], "升级至 2.0.9 后 adapted_for 仍为 2.0.8，needs_adapt 应为 True")
            self.assertEqual("2.0.8", doc_209["adapted_for"])
            self.assertEqual(snap_bytes, [p.read_bytes() for p in watched], "升版不得覆盖任何业务资产")

            # 7b) 启用态直接升版（repo_b 当前已启用 2.0.8 → 直接从同源 install 2.0.9）→ 自动重跑 prepare-adapt 并刷新 plugin_version=2.0.9
            p_up_en, _ = _ext_cli(repo_b, "install", "--source", str(pkg_208))
            self.assertEqual(0, p_up_en.returncode, p_up_en.stdout + p_up_en.stderr)
            self.assertTrue(inp_b.is_file())
            self.assertEqual("2.0.9", json.loads(inp_b.read_text(encoding="utf-8"))["plugin_version"])

            # 8) 正常卸载（clone_a）→ 退出 .adapt/install-input.json，不删除目标业务成果（knowledge / review / adapters / adaptation / usage）
            cl_watched = [
                clone_a / "doc" / "extensions" / "devops" / "knowledge" / "manifest.yaml",
                clone_a / "doc" / "extensions" / "devops" / "knowledge-review.md",
                clone_a / "doc" / "extensions" / "devops" / "adaptation.yaml",
                clone_a / "doc" / "extensions" / "devops" / "adapters" / "scripts" / "story.js",
                clone_a / "doc" / "usage.json",
            ]
            cl_snap = [p.read_bytes() for p in cl_watched]
            p_un, _ = _ext_cli(clone_a, "uninstall", "devops")
            self.assertEqual(0, p_un.returncode, p_un.stdout + p_un.stderr)
            self.assertFalse(clone_inp.exists(), "uninstall 必须退出 .adapt/install-input.json")
            self.assertEqual(cl_snap, [p.read_bytes() for p in cl_watched], "正常卸载绝不得删除业务成果")

    def test_s37_negative_env_mismatch_readiness_failure_bad_source_and_bridge_conflict(self) -> None:
        with tempfile.TemporaryDirectory(prefix="s37-neg-") as td:
            root = Path(td)
            pkg = root / "pkg"
            publish_to_demo.pack_external_base(DEV_EXT, pkg)
            repo = root / "repo"
            _init_repo(repo, adapters=["opencode"])
            self.assertEqual(0, _ext_cli(repo, "init")[0].returncode)

            # 1) 坏源包（缺 manifest.yaml）在安装前拒绝，宿主零污染
            bad_pkg = root / "bad-pkg"
            bad_pkg.mkdir()
            (bad_pkg / "README.md").write_text("not a plugin\n", encoding="utf-8")
            p_bad, _ = _ext_cli(repo, "install", "--source", str(bad_pkg))
            self.assertNotEqual(0, p_bad.returncode)
            self.assertFalse((repo / "doc" / "extensions" / "devops").exists())

            # 2) 手写桥冲突保护：无 --overwrite 保留手写文件，显式 --overwrite 仅替换授权路径
            hand_bridge = repo / ".opencode" / "skill" / "story" / "SKILL.md"
            hand_bridge.parent.mkdir(parents=True, exist_ok=True)
            hand_bytes = b"# hand-written custom story skill\n"
            hand_bridge.write_bytes(hand_bytes)
            p_inst, _ = _ext_cli(repo, "install", "--source", str(pkg))
            self.assertEqual(0, p_inst.returncode, p_inst.stdout + p_inst.stderr)
            self.assertEqual(hand_bytes, hand_bridge.read_bytes(), "未授权 --overwrite 时必须保留手写桥")
            self.assertTrue((repo / ".opencode" / "skill" / "story-adaptation" / "SKILL.md").is_file(),
                            "其余无冲突桥应照常物化")
            p_ow, _ = _ext_cli(repo, "materialize", "--overwrite", ".opencode/skill/story/SKILL.md")
            self.assertEqual(0, p_ow.returncode, p_ow.stdout + p_ow.stderr)
            self.assertIn("doc/extensions/devops/base/skills/story/SKILL.md", hand_bridge.read_text(encoding="utf-8"))

            # 3) --prepare-on-enable 环境变量核对：缺项/版本不符/工程根不符均非零失败且不落盘
            ext = repo / "doc" / "extensions"
            inp_file = ext / "devops" / ".adapt" / "install-input.json"
            scan = ext / "devops" / "base" / "skills" / "story-adaptation" / "scripts" / "adapt-scan.mjs"
            base_env = {
                **os.environ,
                "MAISON_EXTENSION_PROJECT_ROOT": str(repo),
                "MAISON_EXTENSION_ROOT": str(ext / "devops"),
                "MAISON_EXTENSION_VERSION": "2.0.8",
            }
            for bad_env in (
                {**base_env, "MAISON_EXTENSION_VERSION": "9.9.9"},
                {**base_env, "MAISON_EXTENSION_PROJECT_ROOT": str(root)},
                {**base_env, "MAISON_EXTENSION_ROOT": str(ext)},
            ):
                inp_file.unlink(missing_ok=True)
                proc = _run(["node", str(scan), "--prepare-on-enable"], ext / "devops", env=bad_env)
                self.assertEqual(2, proc.returncode, proc.stdout + proc.stderr)
                self.assertFalse(inp_file.exists(), "环境不符时绝不得写出 .adapt/install-input.json")

            # 4) 真实读取错误（既有业务知识清单损坏）导致 enable readiness 失败，不留下假 ready 文件
            self.assertEqual(0, _ext_cli(repo, "disable", "devops")[0].returncode)
            bad_km = ext / "devops" / "knowledge" / "manifest.yaml"
            bad_km.parent.mkdir(parents=True, exist_ok=True)
            bad_km.write_text('entries:\n  - {path: a.md, enabled: "false"}\n', encoding="utf-8")
            p_fail_en, _ = _ext_cli(repo, "enable", "devops")
            self.assertNotEqual(0, p_fail_en.returncode, p_fail_en.stdout + p_fail_en.stderr)
            self.assertFalse(inp_file.exists(), "真实读取错误时不得留下 .adapt/install-input.json")


if __name__ == "__main__":
    unittest.main()
