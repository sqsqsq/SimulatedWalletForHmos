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
    harness = repo / "framework" / "harness"
    ts_reg = str(harness / "node_modules" / "ts-node" / "register" / "transpile-only")
    proc = _run(["node", "-r", ts_reg, "scripts/extension.ts", *args, "--project-root", str(repo), "--json"], harness)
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
            shutil.copytree(REPO_ROOT / "test" / "fixtures" / "demo-extension" / "knowledge", ext_a / "knowledge")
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
                ad_dir / "story.js",
                repo_a / "doc" / "usage.json",
            ]
            snap_bytes = [p.read_bytes() for p in watched]
            self.assertFalse((ext_a / "devops" / "adaptation.yaml").exists())
            self.assertTrue((ext_a / "devops" / ".adapt" / "knowledge-review.md").is_file())

            # 4) 同版同源重装 → ready 复用，全部业务资产零覆盖
            p_re, _ = _ext_cli(repo_a, "install", "--source", str(pkg_208))
            self.assertEqual(0, p_re.returncode, p_re.stdout + p_re.stderr)
            self.assertEqual(snap_bytes, [p.read_bytes() for p in watched])
            self.assertTrue(inp_file.is_file())

            # 5) 干净克隆 + prepare-skill → 无本机临时报告仍判已就绪（needs_adapt=False），仅生成 .adapt/install-input.json，业务资产零改动
            _run(["git", "add", ".gitignore", "doc/usage.json", "doc/extensions", ".opencode", ".dsh"], repo_a)
            self.assertEqual(0, _run(["git", "commit", "-m", "adapted 2.0.8"], repo_a).returncode)
            clone_a = root / "clone-a"
            self.assertEqual(0, _run(["git", "clone", str(repo_a), str(clone_a)], root).returncode)
            _link_fw(clone_a)
            clone_inp = clone_a / "doc" / "extensions" / "devops" / ".adapt" / "install-input.json"
            self.assertFalse(clone_inp.exists(), "干净克隆中 .adapt/ 不应入库")
            self.assertFalse((clone_a / "doc" / "extensions" / "devops" / ".adapt" / "knowledge-review.md").exists(), "临时独审报告不应入库")
            p_cl_ps, _ = _ext_cli(clone_a, "prepare-skill", "--plugin", "devops", "--skill", "story-adaptation")
            self.assertEqual(0, p_cl_ps.returncode, p_cl_ps.stdout + p_cl_ps.stderr)
            self.assertTrue(clone_inp.is_file())
            cl_doc = json.loads(clone_inp.read_text(encoding="utf-8"))
            self.assertEqual("2.0.8", cl_doc["plugin_version"])
            self.assertEqual("已就绪", cl_doc["knowledge_state"])
            self.assertEqual("persisted", cl_doc["review_source"])
            self.assertFalse(cl_doc["needs_adapt"])
            dirty_non_fw = [l for l in _run(["git", "status", "--porcelain"], clone_a).stdout.splitlines() if l.strip() != "?? framework/"]
            self.assertEqual([], dirty_non_fw, f"干净克隆 local 准备不得修改或新增非忽略文件：{dirty_non_fw}")

            # 6) 停用 → 清理声明目录 .adapt（含临时报告），全部业务资产（含 manifest.yaml 游标与摘要）原字节保全；停用态升版 2.0.9 仍停用
            p_dis, _ = _ext_cli(repo_a, "disable", "devops")
            self.assertEqual(0, p_dis.returncode, p_dis.stdout + p_dis.stderr)
            self.assertFalse((ext_a / "devops" / ".adapt").exists(), "disable 后必须清理声明输出目录 .adapt")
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

            # 8) 正常卸载（clone_a）→ 清理 .adapt，不删除目标业务成果（knowledge/manifest.yaml 游标与摘要 / adapters / usage）
            cl_watched = [
                clone_a / "doc" / "extensions" / "devops" / "knowledge" / "manifest.yaml",
                clone_a / "doc" / "extensions" / "devops" / "adapters" / "scripts" / "story.js",
                clone_a / "doc" / "usage.json",
            ]
            cl_snap = [p.read_bytes() for p in cl_watched]
            p_un, _ = _ext_cli(clone_a, "uninstall", "devops")
            self.assertEqual(0, p_un.returncode, p_un.stdout + p_un.stderr)
            self.assertFalse((clone_a / "doc" / "extensions" / "devops" / ".adapt").exists(), "uninstall 必须退出 .adapt 目录")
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

    def test_s37_real_old_demo_copy_four_step_host_bridge_overwrite_and_prompt_choices(self) -> None:
        """真实旧 demo（保留基线提交 860cf4e2）副本按用户场景 B 四步升级：清旧保 knowledge → 手建三行 2.0 host → framework-init → install → 逐项授权覆盖旧桥 + 可控前台「稍后 / 现在适配」双选择。"""
        import tarfile
        with tempfile.TemporaryDirectory(prefix="s37-old-demo-copy-") as td:
            root = Path(td)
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

            # 步骤 4：准备项目相对来源（含外网包）并执行原生 extension.ts install + verify
            rel_pkg = repo / ".vendor-pkg" / "devops"
            publish_to_demo.pack_external_base(DEV_EXT, rel_pkg)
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
                if str(f.get("file") or f.get("path") or "").replace("\\", "/").startswith((".opencode/skill/story", ".dsh/skills/story"))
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
            self.assertEqual("待建档", seen_prompts[0]["knowledge_state"])
            self.assertFalse((ext / "devops" / "knowledge" / "manifest.yaml").exists(), "选择稍后绝不得写业务知识清单")
            self.assertFalse((ext / "devops" / "adaptation.yaml").exists(), "选择稍后绝不得写游标")

            # 步骤 5b：用户选择「现在适配（now）」：同会话调用 prepare-skill 取得真实 SKILL.md 并执行已装 --apply，迁移 13 份知识且保留外层旧源与无关文件
            res_now = publish_to_demo.run_post_install_adapt_prompt(
                d_inst, repo, choice_provider=lambda _p: "now",
            )
            self.assertEqual("adapt_pending_followup", res_now["status"], res_now)
            self.assertTrue(any(r.startswith("knowledge_review:") for r in res_now["pending_reasons"]), res_now["pending_reasons"])
            self.assertTrue(res_now["prepare_skill_called"])
            self.assertTrue(str(res_now["prepare_skill_path"]).endswith("base/skills/story-adaptation/SKILL.md"))
            self.assertTrue(res_now["apply_called"])
            self.assertEqual(0, res_now["apply_returncode"])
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

    def test_s37_intranet_vs_internet_adapter_upgrade_and_unmanaged_conflict_protection(self) -> None:
        """内网包（含 adapters）同源升级自动覆盖受管 adapters，外网包保全业务自有 adapters，未归属同名文件触发冲突保护。"""
        with tempfile.TemporaryDirectory(prefix="s37-pkg-kinds-") as td:
            root = Path(td)
            # 1) 内网包：base + adapters + manifest.yaml
            intra_pkg = root / "pkg-intranet"
            publish_to_demo.pack_external_base(DEV_EXT, intra_pkg)
            (intra_pkg / "adapters" / "scripts").mkdir(parents=True)
            (intra_pkg / "adapters" / "scripts" / "story.js").write_text("module.exports = { ver: '2.0.8-intra' };\n", encoding="utf-8")
            (intra_pkg / "adapters" / "scripts" / "token.js").write_text("module.exports = { token: '2.0.8-intra' };\n", encoding="utf-8")

            repo_in = root / "repo-intranet"
            _init_repo(repo_in, adapters=["opencode"])
            self.assertEqual(0, _ext_cli(repo_in, "init")[0].returncode)
            p_i1, d_i1 = _ext_cli(repo_in, "install", "--source", str(intra_pkg))
            self.assertEqual(0, p_i1.returncode, p_i1.stdout + p_i1.stderr)
            ext_in = repo_in / "doc" / "extensions"
            self.assertIn("2.0.8-intra", (ext_in / "devops" / "adapters" / "scripts" / "story.js").read_text(encoding="utf-8"))

            # 前台选择稍后 → 零写业务资产；选择现在 → 正常走 prepare-skill 与 --apply（因尚无知识独审与游标，真实报 adapt_pending_followup）
            r_lat = publish_to_demo.run_post_install_adapt_prompt(d_i1, repo_in, choice_provider=lambda _p: "later")
            self.assertEqual("deferred_by_user", r_lat["status"])
            self.assertFalse((ext_in / "devops" / "knowledge" / "manifest.yaml").exists())
            r_now = publish_to_demo.run_post_install_adapt_prompt(d_i1, repo_in, choice_provider=lambda _p: "now")
            self.assertEqual("adapt_pending_followup", r_now["status"], r_now)
            self.assertTrue(r_now["prepare_skill_called"] and r_now["apply_called"])
            km_bytes = (ext_in / "devops" / "knowledge" / "manifest.yaml").read_bytes()
            self.assertFalse((ext_in / "devops" / "adaptation.yaml").exists())

            # 同源内网包升级至 2.0.9（更新受管 adapters/scripts/story.js）→ 自动覆盖 adapters，保全知识清单与游标
            m_in = intra_pkg / "manifest.yaml"
            m_in.write_text(m_in.read_text(encoding="utf-8").replace('version: "2.0.8"', 'version: "2.0.9"', 1), encoding="utf-8")
            (intra_pkg / "adapters" / "scripts" / "story.js").write_text("module.exports = { ver: '2.0.9-intra' };\n", encoding="utf-8")
            p_i2, _ = _ext_cli(repo_in, "install", "--source", str(intra_pkg))
            self.assertEqual(0, p_i2.returncode, p_i2.stdout + p_i2.stderr)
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
            m_out.write_text(m_out.read_text(encoding="utf-8").replace('version: "2.0.8"', 'version: "2.0.9"', 1), encoding="utf-8")
            p_o2, _ = _ext_cli(repo_out, "install", "--source", str(inter_pkg))
            self.assertEqual(0, p_o2.returncode, p_o2.stdout + p_o2.stderr)
            self.assertEqual(biz_bytes, biz_story.read_bytes(), "外网包升版绝不得触碰业务自有 adapters")

            # 同源升版 2.0.10 且携带与未归属业务文件同名的 adapters/scripts/story.js → 冲突保护拒绝覆写
            m_out.write_text(m_out.read_text(encoding="utf-8").replace('version: "2.0.9"', 'version: "2.0.10"', 1), encoding="utf-8")
            (inter_pkg / "adapters" / "scripts").mkdir(parents=True)
            (inter_pkg / "adapters" / "scripts" / "story.js").write_text("module.exports = { ver: '2.0.10-conflict' };\n", encoding="utf-8")
            p_o3, _ = _ext_cli(repo_out, "install", "--source", str(inter_pkg))
            self.assertNotEqual(0, p_o3.returncode, p_o3.stdout + p_o3.stderr)
            self.assertEqual(biz_bytes, biz_story.read_bytes(), "未归属同名文件发生升级冲突时必须保留原字节")

    def test_s39_maintainer_cli_real_terminal_choices_and_negative_guards(self) -> None:
        """S39：公开维护者命令 publish_to_demo.py 接真实终端输入（now/later/cancel/非交互/dry-run），两份独立初态各走真实安装与选择，并区分已就绪与待独审/对接，以及缺步骤/错工程/旧版本/状态失败拦截。"""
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
            # 1) 独立初态 A：维护者真实输入 later\n → stderr 有提示、stdout 含新鲜 install_receipt 与 deferred_by_user、零业务写、插件保持 enabled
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
            self.assertFalse((repo_later / "doc/extensions/devops/knowledge/manifest.yaml").exists())
            self.assertFalse((repo_later / "doc/extensions/devops/adaptation.yaml").exists())
            self.assertTrue((repo_later / "doc/extensions/knowledge/README-keep.md").is_file())

            # 2) 独立初态 B（与 A 相同初态）：维护者真实输入 now\n → 同会话 prepare-skill + --apply 迁入 13 份知识，且因缺独审/对接/游标真实返回 adapt_pending_followup（绝不凭 apply_rc=0 报完成）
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
            self.assertTrue(str(af_now["prepare_skill_path"]).endswith("base/skills/story-adaptation/SKILL.md"))
            self.assertTrue(af_now["apply_called"])
            self.assertTrue(any(r.startswith("knowledge_review:missing") for r in af_now["pending_reasons"]), af_now["pending_reasons"])
            self.assertTrue(any(r.startswith("adapters:missing") for r in af_now["pending_reasons"]), af_now["pending_reasons"])
            self.assertEqual(13, len(yaml.safe_load((repo_now / "doc/extensions/devops/knowledge/manifest.yaml").read_text(encoding="utf-8"))["entries"]))
            self.assertTrue((repo_now / "doc/extensions/knowledge/README-keep.md").is_file())

            # 3) 已就绪实例（知识 + 有效独审 + 对接 + adapted_for=2.0.8）：重跑公开命令并选 now → 识别 already_adapted 并返回 adapted_complete（零待办）
            ext_now = repo_now / "doc" / "extensions"
            shutil.copytree(fixture_a, ext_now / "devops" / "adapters", dirs_exist_ok=True)
            # 先迁出已迁完的外层旧知识并放行独审与游标
            shutil.rmtree(ext_now / "knowledge")
            scan_now = ext_now / "devops/base/skills/story-adaptation/scripts/adapt-scan.mjs"
            st_ready = json.loads(_run(["node", str(scan_now), "--status", "--target", str(repo_now)], repo_now).stdout)
            _write_valid_review(ext_now, st_ready["knowledge"]["digest"], st_ready["knowledge"]["files"])
            p_mk = _run(["node", str(scan_now), "--mark-adapted", "--target", str(repo_now)], repo_now)
            self.assertEqual(0, p_mk.returncode, p_mk.stdout + p_mk.stderr)
            _run(["git", "add", "."], repo_now)
            _run(["git", "commit", "-m", "fully adapted 2.0.8"], repo_now)

            p_ready, d_ready = _run_pub(repo_now, stdin_text="now\n")
            self.assertEqual(0, p_ready.returncode, p_ready.stdout + p_ready.stderr)
            af_ready = d_ready["adapt_followup"]
            self.assertEqual("already_adapted", af_ready["prompt"]["readiness"], af_ready["prompt"])
            self.assertEqual("adapted_complete", af_ready["status"], af_ready)
            self.assertEqual([], af_ready["pending_reasons"])
            self.assertTrue(af_ready["live_after_eval"]["complete"])

            # 4) --dry-run、非交互空 EOF、取消 cancel 对照（均零业务写、不阻塞）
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
            self.assertFalse((repo_ctrl / "doc/extensions/devops/knowledge/manifest.yaml").exists())

            # 空闲未关闭继承管道 + 半行无换行未关闭管道（R1）：均必须在数秒内返回 non_interactive_pending 绝不阻塞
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
                self.assertFalse((repo_ctrl / "doc/extensions/devops/knowledge/manifest.yaml").exists())

            # R1 EOF 无换行合法尾行（写端关闭后）：later 零业务写返回 deferred_by_user；now 经原生 prepare-skill 与 --apply 接续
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
                    self.assertFalse((repo_ctrl / "doc/extensions/devops/knowledge/manifest.yaml").exists())
                else:
                    self.assertTrue((repo_ctrl / "doc/extensions/devops/knowledge/manifest.yaml").is_file())

            # 重置回无业务清单态供后续 cancel 对照
            repo_can = root / "target-cancel"
            _make_clean_target(repo_can)
            p_can, d_can = _run_pub(repo_can, stdin_text="cancel\n")
            self.assertEqual(0, p_can.returncode, p_can.stdout + p_can.stderr)
            self.assertEqual("cancelled_by_user", d_can["adapt_followup"]["status"])
            self.assertFalse(d_can["adapt_followup"]["prepare_skill_called"])
            self.assertFalse((repo_can / "doc/extensions/devops/knowledge/manifest.yaml").exists())
            repo_ctrl = repo_can

            # 5) 负向门禁：缺 prepare-adapt 步骤、错工程回执、旧版本回执、实时 --status 失败均绝不进入提示或 now
            fresh_receipt = d_can["install_receipt"]
            # (a) 缺 prepare-adapt 步骤
            no_prep = json.loads(json.dumps(fresh_receipt))
            no_prep["mutation"]["outcomes"][0]["activation"]["steps"] = []
            r_noprep = publish_to_demo.run_post_install_adapt_prompt(no_prep, repo_ctrl, choice_provider=lambda _p: "now")
            self.assertEqual("prepare_not_ready", r_noprep["status"])
            self.assertFalse(r_noprep["prompted"] or r_noprep["prepare_skill_called"] or r_noprep["apply_called"])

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

            # (d) R3：同版本但篡改 plugin_id / adapt_skill_id / evidence_refs 的 install-input.json 均被拒收
            inp_ctrl = repo_ctrl / "doc/extensions/devops/.adapt/install-input.json"
            orig_inp = json.loads(inp_ctrl.read_text(encoding="utf-8"))
            for field, bad_val in (
                ("plugin_id", "evil-plugin"),
                ("adapt_skill_id", "evil-skill"),
                ("evidence_refs", {**orig_inp["evidence_refs"], "knowledge_manifest": "other/manifest.yaml"}),
            ):
                bad_doc = json.loads(json.dumps(orig_inp))
                bad_doc[field] = bad_val
                inp_ctrl.write_text(json.dumps(bad_doc, indent=2) + "\n", encoding="utf-8")
                r_bad_inp = publish_to_demo.run_post_install_adapt_prompt(
                    fresh_receipt, repo_ctrl, choice_provider=lambda _p: "now",
                )
                self.assertEqual("install_input_identity_mismatch", r_bad_inp["status"], f"{field}: {r_bad_inp}")
                self.assertFalse(r_bad_inp["prompted"] or r_bad_inp["prepare_skill_called"] or r_bad_inp["apply_called"])

            # (e) R3：install-input.json 含陈旧 pending_knowledge_registration 时，提示严格以实时 --status 为准，绝不回落安装快照
            stale_inp = json.loads(json.dumps(orig_inp))
            stale_inp["pending_knowledge_registration"] = ["facts/stale-snapshot-only.md"]
            inp_ctrl.write_text(json.dumps(stale_inp, indent=2) + "\n", encoding="utf-8")
            seen_live_only: list[dict] = []
            r_live_only = publish_to_demo.run_post_install_adapt_prompt(
                fresh_receipt, repo_ctrl, choice_provider=lambda p: (seen_live_only.append(p), "later")[1],
            )
            self.assertEqual("deferred_by_user", r_live_only["status"], r_live_only)
            self.assertEqual([], seen_live_only[0]["pending_knowledge_registration"], "不得回落到 install-input.json 的陈旧 pending 列表")
            inp_ctrl.write_text(json.dumps(orig_inp, indent=2) + "\n", encoding="utf-8")

            # (f) 实时 --status 失败（损坏既有 devops/knowledge/manifest.yaml）→ 严格拦截，绝不进入提示或 now
            km_bad = repo_ctrl / "doc/extensions/devops/knowledge/manifest.yaml"
            km_bad.parent.mkdir(parents=True, exist_ok=True)
            km_bad.write_text("schema_version: '2.0'\nentries: not-a-list\n", encoding="utf-8")
            r_bad_st = publish_to_demo.run_post_install_adapt_prompt(
                fresh_receipt, repo_ctrl, choice_provider=lambda _p: "now",
            )
            self.assertEqual("live_status_failed", r_bad_st["status"], r_bad_st)
            self.assertFalse(r_bad_st["prompted"] or r_bad_st["prepare_skill_called"] or r_bad_st["apply_called"])


if __name__ == "__main__":
    unittest.main()
