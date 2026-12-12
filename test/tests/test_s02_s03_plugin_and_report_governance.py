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
LEGACY_DEMO_COMMIT = "860cf4e2"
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


def _dev_version() -> str:
    return str(yaml.safe_load((DEV_DEVOPS / "manifest.yaml").read_text(encoding="utf-8"))["version"])


class S02ProviderAndPackagingTests(unittest.TestCase):

    def test_native_install_bridges_survive_removal_of_staged_source(self) -> None:
        import re  # noqa: PLC0415

        with tempfile.TemporaryDirectory(prefix="s02-install-") as td:
            td_path = Path(td)
            target = td_path / "host"
            _init_git_target(target)
            config = target / "framework.config.json"
            settings = json.loads(config.read_text(encoding="utf-8"))
            settings["materialized_adapters"] = ["opencode"]
            config.write_text(json.dumps(settings), encoding="utf-8")

            def tree(base: Path, only: tuple[str, ...] | None = None) -> dict[str, bytes]:
                return {p.relative_to(base).as_posix(): p.read_bytes() for p in sorted(base.rglob("*"))
                        if p.is_file() and (only is None or p.relative_to(base).parts[0] in only)}

            # 1) Framework 真实发包与安装：外网发行件放进工程内的 staging，走原生 init + install
            staging = target / ".extension-install" / "devops"
            packed = publish_to_demo.pack_external_base(DEV_EXT, staging)
            r_init = _ext_run(target, "init")
            self.assertEqual(0, r_init.returncode, r_init.stdout + r_init.stderr)
            r_inst = _ext_run(target, "install", "--source", str(staging))
            self.assertEqual(0, r_inst.returncode, r_inst.stdout + r_inst.stderr)
            receipt = json.loads(r_inst.stdout)
            installed = next(i for i in receipt["inspection"]["installations"] if i["ability"] == "devops")
            self.assertEqual((_dev_version(), "enabled"), (installed["version"], installed["state"]))
            ext = target / "doc" / "extensions"
            devops = ext / "devops"
            self.assertEqual(".extension-install/devops", yaml.safe_load((ext / "manifest.yaml").read_text(encoding="utf-8"))
                             ["plugins"]["devops"]["source"])

            # 2) 交付字节：已装插件树与发行件逐文件同字节、不多不少（包里没有替身对接或知识）
            self.assertEqual(sorted(packed), sorted(tree(devops)))
            for rel in packed:
                self.assertEqual((staging / rel).read_bytes(), (devops / rel).read_bytes(), rel)
            skills = yaml.safe_load((devops / "manifest.yaml").read_text(encoding="utf-8"))["provides"]["skills"]
            for skill, path in skills.items():
                bridge = target / ".opencode/skill" / skill / "SKILL.md"
                self.assertIn(f"doc/extensions/devops/{path}", bridge.read_text(encoding="utf-8"))

            # 3) 目标自有物：业务知识与对接脚本就位后再装一次，安装不覆盖它们
            shutil.copytree(REPO_ROOT / "demo" / "doc" / "extensions" / "devops" / "knowledge", devops / "knowledge")
            shutil.copytree(REPO_ROOT / "demo" / "doc" / "extensions" / "devops" / "adapters", devops / "adapters")
            own = tree(devops, ("knowledge", "adapters"))
            r_again = _ext_run(target, "install", "--source", str(staging))
            self.assertEqual(0, r_again.returncode, r_again.stdout + r_again.stderr)
            self.assertEqual("enabled", next(i for i in json.loads(r_again.stdout)["inspection"]["installations"]
                                             if i["ability"] == "devops")["state"])
            self.assertEqual(own, tree(devops, ("knowledge", "adapters")), "安装覆盖了目标自有的知识或对接")

            # 4) 移走 staging：按物化出来的宿主桥实际运行，交付字节仍与发行件一致
            shutil.rmtree(target / ".extension-install")
            self.assertFalse((target / ".extension-install").exists())
            bridge = target / ".opencode" / "skill" / "story" / "SKILL.md"
            m_src = re.search(r'"sourceRel"\s*:\s*"([^"]+)"', bridge.read_text(encoding="utf-8"))
            self.assertIsNotNone(m_src, bridge.read_text(encoding="utf-8"))
            source_rel = m_src.group(1)
            self.assertEqual("doc/extensions/devops/base/skills/story/SKILL.md", source_rel)
            skill_txt = (target / Path(*source_rel.split("/"))).read_text(encoding="utf-8")
            m_cli = re.search(r"(node\s+<ext>/devops/base/skills/story/scripts/core/story-cli\.mjs)\s+<子命令>\s+--feature\s+<编号>", skill_txt)
            m_status = re.search(r"(node\s+<ext>/devops/base/skills/story/scripts/core/story-cli\.mjs\s+status\s+--feature\s+<编号>\s+--json)", skill_txt)
            self.assertTrue(m_cli and m_status, "正文缺少 story-cli 主入口或 status 原命令")
            ext_dir = json.loads(config.read_text(encoding="utf-8")).get("paths", {}).get("extension_dir") or "doc/extensions"
            cmd_next = m_cli.group(1).replace("<ext>", ext_dir).split() + ["next", "--feature", "LOCAL-S02", "--json"]
            cmd_status = m_status.group(1).replace("<ext>", ext_dir).replace("<编号>", "LOCAL-S02").split()
            r_next = _run(cmd_next, target)
            self.assertEqual(0, r_next.returncode, r_next.stdout + r_next.stderr)
            started = json.loads(r_next.stdout)
            self.assertEqual(("LOCAL-S02", True, "local"), (started.get("feature"), started.get("ok"), started.get("source")))
            self.assertTrue((target / "doc" / "features" / "LOCAL-S02" / "AR" / "story-src" / "state.json").is_file())
            r_status = _run(cmd_status, target)
            self.assertEqual(0, r_status.returncode, r_status.stdout + r_status.stderr)
            self.assertEqual("local", json.loads(r_status.stdout)["source"])
            entries = devops / "base/skills/story-adaptation/scripts/entries.mjs"
            check = _run(["node", str(entries), "--project-root", str(target), "--action", "check"], target)
            self.assertEqual(0, check.returncode, check.stdout + check.stderr)
            fresh = td_path / "fresh-pack"
            publish_to_demo.pack_external_base(DEV_EXT, fresh)
            for rel in packed:
                self.assertEqual((fresh / rel).read_bytes(), (devops / rel).read_bytes(), rel)

            # 5) 坏件对照：同一来源、同一版本但 staging 内容被改 → 原生安装拒收，已装字节不变
            publish_to_demo.pack_external_base(DEV_EXT, staging)
            staged_skill = staging / "base" / "skills" / "story" / "SKILL.md"
            staged_skill.write_bytes(staged_skill.read_bytes() + b"\n<!-- same version, different bytes -->\n")
            delivered = {rel: (devops / rel).read_bytes() for rel in packed}
            r_bad = _ext_run(target, "install", "--source", str(staging))
            self.assertNotEqual(0, r_bad.returncode, "同源同版本的来源内容已变化必须被拒")
            self.assertIn("同源同版本", r_bad.stderr + r_bad.stdout)
            self.assertEqual(delivered, {rel: (devops / rel).read_bytes() for rel in packed})

            # 6) 坏件对照：人工改过的宿主桥不被安装覆盖，并在回执里被点名
            shutil.rmtree(target / ".extension-install")
            publish_to_demo.pack_external_base(DEV_EXT, staging)
            human_bridge = bridge.read_bytes() + b"\n<!-- maintainer note -->\n"
            bridge.write_bytes(human_bridge)
            r_drift = _ext_run(target, "install", "--source", str(staging))
            drift = json.loads(r_drift.stdout)
            self.assertEqual(human_bridge, bridge.read_bytes(), "安装覆盖了人工改过的宿主桥")
            self.assertEqual([".opencode/skill/story/SKILL.md"],
                             [f["path"].replace("\\", "/") for f in drift["inspection"]["findings"]
                              if f.get("code") == "extension_bridge_drifted"])

            # 7) 维护前台：工程里已有别人的 staging 时拒绝安装，原件与宿主登记都保留
            shutil.rmtree(target / ".extension-install")
            prior_source = target / ".extension-install/devops"
            prior_source.mkdir(parents=True)
            prior_note = prior_source / "keep.txt"
            prior_note.write_bytes(b"owner material")
            host = (ext / "manifest.yaml").read_bytes()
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

    def test_s03_concurrent_human_disable_and_bad_frontmatter_protection(self) -> None:
        """S03/S40 全链合并验证：插件自有 .adapt 托管忽略、空清单确定摘要、清单启停/换序/坏校验、并发人工停用保护、真实消费者与干净克隆重装。"""
        with tempfile.TemporaryDirectory(prefix="s03-consolidated-") as td:
            td_path = Path(td)
            repo = td_path / "repo"
            vendor_devops = td_path / "vendor" / "devops"
            publish_to_demo.pack_external_base(DEV_EXT, vendor_devops)
            _init_git_target(repo)
            (repo / "framework.config.json").write_text(
                json.dumps({
                    "schema_version": "2.0", "project_name": "S03Consolidated", "profile": "hmos-app", "workflow": "full",
                    "materialized_adapters": ["opencode", "deepseek-harness"],
                    "paths": {"extension_dir": "doc/extensions", "features_dir": "doc/features"},
                }, indent=2) + "\n",
                encoding="utf-8",
            )
            (repo / "doc").mkdir(parents=True, exist_ok=True)
            shutil.copy2(REPO_ROOT / "demo" / "doc" / "module-catalog.yaml", repo / "doc" / "module-catalog.yaml")
            _run(["git", "add", "framework.config.json", "doc/module-catalog.yaml"], repo)
            _run(["git", "commit", "-m", "config"], repo)
            self.assertEqual(0, _ext_run(repo, "init").returncode)

            # 1) install --no-enable 与 enable 均不创建 .adapt/；已退场命令返回 2
            self.assertFalse((repo / ".gitignore").exists())
            r_noen = _ext_run(repo, "install", "--source", str(vendor_devops), "--no-enable")
            self.assertEqual(0, r_noen.returncode, r_noen.stdout + r_noen.stderr)
            ext = repo / "doc" / "extensions"
            self.assertFalse((ext / "devops" / ".adapt").exists(), "S41 install --no-enable 不应创建 .adapt/")

            r_en = _ext_run(repo, "enable", "devops")
            self.assertEqual(0, r_en.returncode, r_en.stdout + r_en.stderr)
            self.assertFalse((ext / "devops" / ".adapt").exists(), "S41 enable 不应创建 .adapt/")
            self.assertFalse((ext / "devops" / "adaptation.yaml").exists())

            scan = ext / "devops" / "base" / "skills" / "story-adaptation" / "scripts" / "adapt-scan.mjs"
            self.assertEqual(2, _run(["node", str(scan), "--migrate-report", "--target", str(repo)], repo).returncode)
            self.assertEqual(2, _run(["node", str(scan), "--prepare-on-enable", "--target", str(repo)], repo).returncode)

            # 2) 空清单 entries: []：显式 --apply 按需建立 .adapt/.gitignore（严格 "*\n"），并保护人工 .gitignore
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
            adapt_gi.write_bytes(b"custom-rule\n")
            r_bad_gi = _run(["node", str(scan), "--apply", "--target", str(repo)], repo)
            self.assertEqual(1, r_bad_gi.returncode, r_bad_gi.stdout + r_bad_gi.stderr)
            self.assertEqual(b"custom-rule\n", adapt_gi.read_bytes(), "人工异常 .adapt/.gitignore 必须保留原件不得覆盖")
            adapt_gi.write_bytes(b"*\n")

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
            dev_ver = _dev_version()
            doc_empty = yaml.safe_load(biz_manifest.read_text(encoding="utf-8"))
            self.assertEqual(dev_ver, doc_empty["adapted_for"])
            self.assertEqual(empty_digest, doc_empty["reviewed_knowledge_digest"])

            # 3) 知识清单顺序/启停/摘要不变性/安全写回与坏元数据拒绝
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
            (kdir / "facts" / "off.md").write_text("NOT EVEN VALID FRONTMATTER v1\n", encoding="utf-8")

            biz_manifest.write_text("# keep-human-comment\nadapters: stand-in\nentries:\n  - {path: facts/f1.md, enabled: true}\n", encoding="utf-8")
            self.assertNotEqual(0, _run(["node", str(scan), "--status", "--target", str(repo)], repo).returncode)

            m_v1 = (
                "# keep-human-comment\n"
                "entries:\n"
                "  - {path: facts/f1.md, enabled: true}\n"
                "  - {path: facts/off.md, enabled: false}\n"
                "  - {path: constraints/c1.md, enabled: true}\n"
            )
            biz_manifest.write_text(m_v1, encoding="utf-8")

            mod_uri = (ext / "devops" / "base" / "hooks" / "shared" / "knowledge.mjs").resolve().as_uri()
            def eval_k(expr: str) -> subprocess.CompletedProcess:
                return _run(["node", "--input-type=module", "-e",
                             f"import * as K from {json.dumps(mod_uri)}; console.log(JSON.stringify({expr}));"], repo)

            ok = eval_k(f"K.knowledgeRegistrations({json.dumps(str(repo))}).map(x => x.file)")
            self.assertEqual(0, ok.returncode, ok.stderr)
            self.assertEqual(["devops/knowledge/facts/f1.md", "devops/knowledge/constraints/c1.md"], json.loads(ok.stdout))
            act = eval_k(f"K.activeKnowledge({json.dumps(str(repo))}).facts.map(x => x.file)")
            self.assertEqual(0, act.returncode, act.stderr)
            self.assertEqual(["devops/knowledge/facts/f1.md"], json.loads(act.stdout))
            for bad_yaml in (
                "entries:\n  - {path: facts/f1.md, enabled: true}\n  - {path: ./facts/f1.md, enabled: true}\n",
                "entries:\n  - {path: ../escape.md, enabled: true}\n",
                "entries: not-a-list\n",
            ):
                biz_manifest.write_text(bad_yaml, encoding="utf-8")
                self.assertNotEqual(0, eval_k(f"K.knowledgeRegistrations({json.dumps(str(repo))})").returncode, bad_yaml)
            biz_manifest.write_text(m_v1, encoding="utf-8")

            st1 = json.loads(_run(["node", str(scan), "--status", "--target", str(repo)], repo).stdout)
            d1 = st1["knowledge"]["digest"]
            self.assertEqual(["devops/knowledge/facts/f1.md", "devops/knowledge/constraints/c1.md"], st1["knowledge"]["files"])
            self.assertEqual("present", st1["target"]["adapters"]["status"])
            self.assertNotIn("standIn", st1["target"]["adapters"])

            (kdir / "facts" / "off.md").write_text("disabled raw text v2 completely different!\n", encoding="utf-8")
            (kdir / "facts" / "f1.md").write_bytes((kdir / "facts" / "f1.md").read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))
            biz_manifest.write_text("# another comment\n" + m_v1, encoding="utf-8")
            self.assertEqual(d1, json.loads(_run(["node", str(scan), "--status", "--target", str(repo)], repo).stdout)["knowledge"]["digest"])

            biz_manifest.write_text(
                "# keep-human-comment\nentries:\n"
                "  - {path: constraints/c1.md, enabled: true}\n"
                "  - {path: facts/f1.md, enabled: true}\n"
                "  - {path: facts/off.md, enabled: false}\n",
                encoding="utf-8",
            )
            d_reordered = json.loads(_run(["node", str(scan), "--status", "--target", str(repo)], repo).stdout)["knowledge"]["digest"]
            self.assertNotEqual(d1, d_reordered, "跨类重排必须改变知识摘要")

            biz_manifest.write_text(m_v1, encoding="utf-8")
            local_rev.write_text(self._make_review_md(d1, st1["knowledge"]["files"]), encoding="utf-8")
            self.assertEqual(0, _run(["node", str(scan), "--mark-adapted", "--target", str(repo)], repo).returncode)
            marked_txt = biz_manifest.read_text(encoding="utf-8")
            self.assertIn("# keep-human-comment", marked_txt)
            self.assertNotIn("adapters:", marked_txt)
            self.assertIn(f'adapted_for: "{dev_ver}"', marked_txt)
            self.assertIn(f'reviewed_knowledge_digest: "{d1}"', marked_txt)

            before_mt, before_b = biz_manifest.stat().st_mtime_ns, biz_manifest.read_bytes()
            r_idem = _run(["node", str(scan), "--mark-adapted", "--target", str(repo)], repo)
            self.assertEqual(0, r_idem.returncode, r_idem.stdout + r_idem.stderr)
            self.assertIn("零写入", r_idem.stdout)
            self.assertEqual((before_mt, before_b), (biz_manifest.stat().st_mtime_ns, biz_manifest.read_bytes()))

            # 提交安全验证：(a) swap 与写锁
            swap = kdir / ".manifest.yaml.swp"
            swap.write_bytes(b"vim-swap")
            self.assertEqual(1, _run(["node", str(scan), "--mark-adapted", "--target", str(repo)], repo).returncode)
            self.assertEqual(before_b, biz_manifest.read_bytes())
            swap.unlink()
            lock = ext / "devops" / ".adapt" / ".knowledge-manifest.lock"
            lock.write_text('{"pid":999999,"startedAt":"2026-12-01T00:00:00.000Z","target":"devops/knowledge/manifest.yaml"}\n', encoding="utf-8")
            r_lck = _run(["node", str(scan), "--mark-adapted", "--target", str(repo)], repo)
            self.assertEqual(1, r_lck.returncode, r_lck.stdout + r_lck.stderr)
            self.assertIn("pid=999999", r_lck.stderr)
            self.assertIn("删除该锁文件", r_lck.stderr)
            self.assertEqual(before_b, biz_manifest.read_bytes())
            lock.unlink()

            # (b) 写前人工保存变动触发停止并保全原件
            biz_manifest.write_bytes(m_v1.encode("utf-8"))
            preload_edit = td_path / "inject-saved-edit-before-replace.cjs"
            preload_edit.write_text(
                "const fs = require('node:fs');\nconst orig = fs.fsyncSync;\nlet fired = false;\n"
                "fs.fsyncSync = function(fd) {\n  const res = orig.call(this, fd);\n  if (!fired) {\n    fired = true;\n"
                f"    const p = {json.dumps(str(biz_manifest))};\n"
                "    fs.writeFileSync(p, fs.readFileSync(p, 'utf8') + '# human-saved-before-replace\\n', 'utf8');\n  }\n  return res;\n};\n",
                encoding="utf-8",
            )
            r_edit = _run(["node", "--require", str(preload_edit), str(scan), "--mark-adapted", "--target", str(repo)], repo)
            self.assertEqual(1, r_edit.returncode, r_edit.stdout + r_edit.stderr)
            edit_txt = biz_manifest.read_text(encoding="utf-8")
            self.assertIn("# human-saved-before-replace", edit_txt)
            self.assertNotIn("adapted_for:", edit_txt)
            self.assertNotIn("reviewed_knowledge_digest:", edit_txt)
            self.assertFalse(lock.exists())
            self.assertEqual([], [p.name for p in kdir.glob(".manifest.yaml.*")])

            # (c) 最终替换前写失败保留原件，重入可正常完成
            biz_manifest.write_bytes(m_v1.encode("utf-8"))
            orig_bytes = biz_manifest.read_bytes()
            preload_crash = td_path / "inject-fail-before-replace.cjs"
            preload_crash.write_text(
                "const fs = require('node:fs');\nconst orig = fs.fsyncSync;\nlet fired = false;\n"
                "fs.fsyncSync = function(fd) {\n  const res = orig.call(this, fd);\n  if (!fired) { fired = true; process.exit(99); }\n  return res;\n};\n",
                encoding="utf-8",
            )
            r_crash = _run(["node", "--require", str(preload_crash), str(scan), "--mark-adapted", "--target", str(repo)], repo)
            self.assertEqual(99, r_crash.returncode, r_crash.stdout + r_crash.stderr)
            self.assertEqual(orig_bytes, biz_manifest.read_bytes())
            self.assertFalse(lock.exists())
            self.assertEqual([], [p.name for p in kdir.glob(".manifest.yaml.*")])
            self.assertEqual(0, _run(["node", str(scan), "--mark-adapted", "--target", str(repo)], repo).returncode)
            self.assertIn(f'adapted_for: "{dev_ver}"', biz_manifest.read_text(encoding="utf-8"))
            biz_manifest.write_bytes(orig_bytes)

            # (d) 缺失/篡改宿主桥时拒绝写游标，恢复后正常写入
            opencode_bridge = repo / ".opencode" / "skill" / "story" / "SKILL.md"
            self.assertTrue(opencode_bridge.is_file())
            saved_bridge = opencode_bridge.read_bytes()
            opencode_bridge.unlink()
            self.assertEqual(2, _run(["node", str(scan), "--mark-adapted", "--target", str(repo)], repo).returncode)
            self.assertEqual(orig_bytes, biz_manifest.read_bytes())
            opencode_bridge.write_text("# drifted-bridge\n", encoding="utf-8")
            self.assertEqual(2, _run(["node", str(scan), "--mark-adapted", "--target", str(repo)], repo).returncode)
            self.assertEqual(orig_bytes, biz_manifest.read_bytes())
            opencode_bridge.write_bytes(saved_bridge)
            self.assertEqual(0, _run(["node", str(scan), "--mark-adapted", "--target", str(repo)], repo).returncode)
            self.assertIn(f'adapted_for: "{dev_ver}"', biz_manifest.read_text(encoding="utf-8"))

            # 本地报告缺席 / 旧摘要 / FAIL / 损坏yaml / 坏元字段
            local_rev.unlink()
            st_pers = json.loads(_run(["node", str(scan), "--status", "--target", str(repo)], repo).stdout)
            self.assertEqual(("valid", "persisted", True),
                             (st_pers["knowledge"]["review"]["status"], st_pers["knowledge"]["review"]["source"], st_pers["adaptation_complete"]))
            self.assertEqual(2, _run(["node", str(scan), "--mark-adapted", "--target", str(repo)], repo).returncode)

            local_rev.write_text(self._make_review_md(empty_digest, []), encoding="utf-8")
            st_old = json.loads(_run(["node", str(scan), "--status", "--target", str(repo)], repo).stdout)
            self.assertEqual(("valid", "persisted", "stale_old_object"),
                             (st_old["knowledge"]["review"]["status"], st_old["knowledge"]["review"]["source"], st_old["knowledge"]["review"]["local_status"]))
            self.assertEqual(2, _run(["node", str(scan), "--mark-adapted", "--target", str(repo)], repo).returncode)

            local_rev.write_text(self._make_review_md(d1, st1["knowledge"]["files"], verdict="FAIL", blocking=["fact mismatch"]), encoding="utf-8")
            st_fail = json.loads(_run(["node", str(scan), "--status", "--target", str(repo)], repo).stdout)
            self.assertEqual("incomplete", st_fail["knowledge"]["review"]["status"])
            self.assertFalse(st_fail["adaptation_complete"])
            local_rev.write_text("# broken yaml\n", encoding="utf-8")
            st_bad = json.loads(_run(["node", str(scan), "--status", "--target", str(repo)], repo).stdout)
            self.assertEqual("invalid", st_bad["knowledge"]["review"]["status"])
            self.assertFalse(st_bad["adaptation_complete"])
            local_rev.unlink()

            for bad_m in (
                m_v1 + 'adapted_for: "not-a-ver"\n',
                m_v1 + 'reviewed_knowledge_digest: "sha256:ZZZZ"\n',
                'adapters: stand-in\n' + m_v1,
                'adapters: custom\n' + m_v1,
                m_v1 + 'adapted_for: "2.0.8"\nadapted_for: "2.0.8"\n',
            ):
                biz_manifest.write_text(bad_m, encoding="utf-8")
                self.assertEqual(1, _run(["node", str(scan), "--status", "--target", str(repo)], repo).returncode, bad_m)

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

            # 4) 切入旧 knowledge/ 迁移、增量合并、并发人工停用保护、坏 frontmatter、真实消费者与干净克隆重装
            shutil.rmtree(kdir)
            shutil.copytree(DEMO_EXT / "knowledge", ext / "knowledge")
            (ext / "knowledge" / "README.md").write_text("# 非知识说明文档\n\n无 frontmatter。\n", encoding="utf-8")
            r1 = _run(["node", str(scan), "--apply", "--target", str(repo)], repo)
            self.assertEqual(0, r1.returncode, r1.stdout + r1.stderr)
            entries1 = yaml.safe_load(biz_manifest.read_text(encoding="utf-8"))["entries"]
            paths1 = [e["path"] for e in entries1]
            self.assertEqual(13, len(paths1), paths1)
            self.assertNotIn("README.md", paths1)
            self.assertFalse((kdir / "README.md").exists())
            self.assertFalse((ext / "devops" / "adaptation.yaml").exists())
            self.assertFalse((ext / "adaptation.yaml").exists())

            # 并发人工停用（含 deliverables.md）+ 修改目标知识 + 新增合法知识 + 杂记
            target_fact = kdir / "facts" / "component-profile.md"
            target_fact.write_text(target_fact.read_text(encoding="utf-8") + "\n<!-- TARGET_FIRST_MARKER -->\n", encoding="utf-8")
            disabled_path = "constraints/deliverables.md"
            for e in entries1:
                if e["path"] == disabled_path:
                    e["enabled"] = False
            human_saved = ("entries:\n" + "".join(f"  - {{path: {e['path']}, enabled: {'true' if e['enabled'] else 'false'}}}\n" for e in entries1)).encode("utf-8")
            biz_manifest.write_bytes(human_saved)
            late_doc = (
                "---\nname: 增量新增约束\nkind: constraints\nform: entries\n"
                "applies_when: 任何新增交互或数据出口：验证增量迁入到真实消费者\ndomain: LATE\n---\n\n"
                "# 增量新增约束\n\n"
                "| 编号 | 约束 | 强制力 | 命中条件 | 处置 | 验证（执行体） | 探针 |\n"
                "|---|---|---|---|---|---|---|\n"
                "| LATE-01 | 增量迁入的业务约束必须直达蓝图、阶段作者与独立审查 | 基线 | 存在新增出口 | 在契约挂出 LATE-01 义务 | 模型：核对契约落点 | 无 |\n"
            )
            (ext / "knowledge" / "constraints" / "late-added.md").write_text(late_doc, encoding="utf-8")
            (ext / "knowledge" / "facts" / "concurrent-new.md").write_text(
                "---\nname: 并发新增事实\nkind: facts\nform: facets\napplies_when: 验证并发停用保护\n---\n\n## 并发事实面\n\n内容。\n",
                encoding="utf-8",
            )
            (ext / "knowledge" / "notes.md").write_text("---\ntitle: 杂记\n---\n不是知识\n", encoding="utf-8")

            r2 = _run(["node", str(scan), "--apply", "--target", str(repo)], repo)
            self.assertEqual(1, r2.returncode, r2.stdout + r2.stderr)
            self.assertIn("constraints/late-added.md", r2.stderr)
            self.assertEqual(human_saved, biz_manifest.read_bytes(), "并发停用被 --apply 覆盖")
            self.assertTrue((kdir / "constraints" / "late-added.md").is_file())
            self.assertTrue((kdir / "facts" / "concurrent-new.md").is_file())
            self.assertFalse((kdir / "notes.md").exists())
            self.assertIn("TARGET_FIRST_MARKER", target_fact.read_text(encoding="utf-8"))

            # 坏知识 frontmatter 定位报错并保全清单
            broken_fm = ext / "knowledge" / "constraints" / "broken-form.md"
            broken_fm.write_text("---\nname: 坏形态规约\nkind: constraints\nform: halves\napplies_when: 测试坏形态\n---\n\n正文\n", encoding="utf-8")
            r_bad_fm = _run(["node", str(scan), "--apply", "--target", str(repo)], repo)
            self.assertEqual(2, r_bad_fm.returncode, r_bad_fm.stdout + r_bad_fm.stderr)
            self.assertIn("broken-form.md", r_bad_fm.stderr)
            self.assertEqual(human_saved, biz_manifest.read_bytes())
            broken_fm.unlink()

            st_pend = json.loads(_run(["node", str(scan), "--status", "--target", str(repo)], repo).stdout)
            self.assertIn("constraints/late-added.md", st_pend.get("pending_knowledge_registration") or [])
            self.assertNotIn("devops/knowledge/constraints/late-added.md", st_pend["knowledge"]["files"])

            # 非布尔 enabled 同口径拒收
            kt_script = ext / "devops" / "base" / "hooks" / "shared" / "knowledge-task.mjs"
            for bad_label, bad_val in (("string", '"false"'), ("number", "0"), ("missing", None)):
                bad_lines = [
                    (f"  - {{path: {e['path']}}}\n" if bad_val is None else f"  - {{path: {e['path']}, enabled: {bad_val}}}\n")
                    if e["path"] == disabled_path else f"  - {{path: {e['path']}, enabled: {'true' if e['enabled'] else 'false'}}}\n"
                    for e in entries1
                ]
                bad_bytes = ("entries:\n" + "".join(bad_lines)).encode("utf-8")
                biz_manifest.write_bytes(bad_bytes)
                rb_apply = _run(["node", str(scan), "--apply", "--target", str(repo)], repo)
                self.assertNotEqual(0, rb_apply.returncode, f"{bad_label} 坏清单必须非零退出")
                self.assertIn(disabled_path, rb_apply.stderr)
                self.assertEqual(bad_bytes, biz_manifest.read_bytes())
                rb_status = _run(["node", str(scan), "--status", "--target", str(repo)], repo)
                self.assertEqual(1, rb_status.returncode, rb_status.stdout)
                self.assertIn(disabled_path, rb_status.stdout)
                self.assertNotEqual(0, _run(["node", str(kt_script), "--project-root", str(repo), "--action", "discovery", "--audience", "author", "--blueprint", "BP-S03"], repo).returncode)

            # 维护者补齐增量登记并保留停用项 → --apply 零写入
            merged_text = (
                "entries:\n"
                + "".join(f"  - {{path: {e['path']}, enabled: {'true' if e['enabled'] else 'false'}}}\n" for e in entries1)
                + "  - {path: constraints/late-added.md, enabled: true}\n"
                + "  - {path: facts/concurrent-new.md, enabled: true}\n"
            )
            biz_manifest.write_text(merged_text, encoding="utf-8")
            mtime_before, bytes_before = biz_manifest.stat().st_mtime_ns, biz_manifest.read_bytes()
            r3 = _run(["node", str(scan), "--apply", "--target", str(repo)], repo)
            self.assertEqual(0, r3.returncode, r3.stdout + r3.stderr)
            self.assertEqual((mtime_before, bytes_before), (biz_manifest.stat().st_mtime_ns, biz_manifest.read_bytes()))
            entries2 = yaml.safe_load(biz_manifest.read_text(encoding="utf-8"))["entries"]
            self.assertEqual([*paths1, "constraints/late-added.md", "facts/concurrent-new.md"], [e["path"] for e in entries2])
            self.assertFalse(next(e["enabled"] for e in entries2 if e["path"] == disabled_path))

            # 5) 真实消费者（蓝图作者/独审、CU Plan 作者、pre_verifier）消费同一条增量知识并跳过停用项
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
            import re
            pv_text = "\n".join(json.loads(pv_proc.stdout).get("promptFragments") or [])
            self.assertLessEqual(len(pv_text.encode("utf-8")), 3072, pv_text)
            m_ptr = re.search(r"完整对照表路径：`([^`]+)`", pv_text)
            pv_full = (repo / m_ptr.group(1)).read_text(encoding="utf-8") if m_ptr else pv_text
            self.assertIn("LATE-01", pv_full)
            self.assertNotIn("deliverables.md", pv_full)

            # 6) 写游标 → git commit → 干净克隆 --status（持久摘要有效且零 .adapt/）→ 二次 install 保留业务资产与游标
            st0 = json.loads(_run(["node", str(scan), "--status", "--target", str(repo)], repo).stdout)
            self.assertEqual(("doc/extensions/devops/adapters/scripts", "present"), (st0["target"]["adapters"]["dir"], st0["target"]["adapters"]["status"]))
            k_digest, k_files = st0["knowledge"]["digest"], st0["knowledge"]["files"]
            self.assertIn("devops/knowledge/constraints/late-added.md", k_files)
            self.assertNotIn("devops/knowledge/constraints/deliverables.md", k_files)

            local_rev.write_text(self._make_review_md(k_digest, k_files, executor="controlled-cursor-standin"), encoding="utf-8")
            self.assertEqual(0, _run(["node", str(scan), "--mark-adapted", "--target", str(repo)], repo).returncode)
            self.assertEqual(0, _run(["node", str(scan), "--check", "--target", str(repo)], repo).returncode)
            self.assertEqual(0, _run(["git", "check-ignore", "-q", "--no-index", "doc/extensions/devops/.adapt/knowledge-review.md"], repo).returncode)

            _run(["git", "add", ".gitignore", "framework.config.json", "doc/module-catalog.yaml", "doc/usage.json", "doc/extensions"], repo)
            c_res = _run(["git", "commit", "-m", "s03 adapted snapshot"], repo)
            self.assertEqual(0, c_res.returncode, c_res.stdout + c_res.stderr)
            clone_dir = td_path / "clean-clone"
            cl_res = _run(["git", "clone", str(repo), str(clone_dir)], td_path)
            self.assertEqual(0, cl_res.returncode, cl_res.stdout + cl_res.stderr)
            _link_fw(clone_dir)
            self.assertFalse((clone_dir / "doc" / "extensions" / "devops" / ".adapt" / "knowledge-review.md").exists())

            clone_scan = clone_dir / "doc" / "extensions" / "devops" / "base" / "skills" / "story-adaptation" / "scripts" / "adapt-scan.mjs"
            cl_st = json.loads(_run(["node", str(clone_scan), "--status", "--target", str(clone_dir)], clone_dir).stdout)
            self.assertEqual((dev_ver, k_digest, "valid", "persisted", True, "present"),
                             (cl_st["target"]["adapted_for"], cl_st["target"]["reviewed_knowledge_digest"],
                              cl_st["knowledge"]["review"]["status"], cl_st["knowledge"]["review"]["source"],
                              cl_st["adaptation_complete"], cl_st["target"]["adapters"]["status"]))
            self.assertFalse((clone_dir / "doc" / "extensions" / "devops" / ".adapt").exists())

            r_reinst = _ext_run(clone_dir, "install", "--source", str(vendor_devops))
            self.assertEqual(0, r_reinst.returncode, r_reinst.stdout + r_reinst.stderr)
            self.assertFalse((clone_dir / "doc" / "extensions" / "devops" / ".adapt").exists())
            self.assertTrue((clone_dir / "doc" / "extensions" / "devops" / "knowledge" / "constraints" / "late-added.md").is_file())
            cl_km = yaml.safe_load((clone_dir / "doc" / "extensions" / "devops" / "knowledge" / "manifest.yaml").read_text(encoding="utf-8"))
            self.assertEqual((dev_ver, k_digest), (cl_km["adapted_for"], cl_km["reviewed_knowledge_digest"]))
            self.assertTrue((clone_dir / "doc" / "extensions" / "devops" / "adapters" / "scripts" / "story.js").is_file())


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
            dev_ver = _dev_version()
            for extra_meta in ("", 'adapted_for: "2.0.7"\n', f'adapted_for: "{dev_ver}"\n'):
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
            self.assertEqual(dev_ver, dis_doc["adapted_for"])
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
            self.assertEqual(dev_ver, en_doc["adapted_for"])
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
            self.assertEqual(dev_ver, c_st["target"]["adapted_for"])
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
