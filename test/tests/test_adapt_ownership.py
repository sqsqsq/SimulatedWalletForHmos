"""2.0 插件所有权与适配边界 —— `devops/base/` 随原生安装替换，`devops/adapters/` 与 `devops/knowledge/` 归目标仓。

## 为什么有这一份

2.0.8（S02/S03/S40–S42）起，安装与宿主桥物化归 Framework 原生 `extension.ts install/materialize`，
业务知识登记与游标（`adapted_for` / `reviewed_knowledge_digest`）归目标自有的 `devops/knowledge/manifest.yaml`，
本机一次性独审报告归 `devops/.adapt/knowledge-review.md`，不再使用旧 1.x 的 `package-manifest.yaml`、
`adaptation.yaml`、`entries.mjs --action materialize` 与平铺对接自动迁移（上述 1.x 协议退场及历史升级
已在 `test_in_place_adapt_and_distribution.py` 与 `test_s02_s03_plugin_and_report_governance.py` 承接）。

本模块锁定 2.0 当前能力的直接消费者：
- `--status` 严格只读、坏知识/坏配置精准报错；
- 独立审查门禁与 `--mark-adapted` 写入业务清单游标；
- `doc/usage.json` 建立/保留/坏件保护及双 shell 补建命令原样可执行；
- `/story feedback` 路由与 demo 模拟反馈边界（含多行保真与目录联接逃逸拦截）。
"""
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
from ext_workspace import (
    DEV_BASE,
    DEV_SOURCE,
    copy_host_entries,
    git_init_excluding_framework,
    installed_package,
    link_framework,
)

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "test" / "scripts"))
import publish_to_demo  # noqa: E402
import shared_state  # noqa: E402

#: 已装好 2.0 开发源的参考工程（含 host manifest、devops/base 与原生宿主桥）
PKG_ROOT = installed_package()
PKG_EXT = PKG_ROOT / "doc" / "extensions"
#: 2.0 插件包版本真源：`extensions/devops/manifest.yaml`
PKG_VERSION = str(yaml.safe_load((DEV_SOURCE / "devops" / "manifest.yaml").read_text(encoding="utf-8"))["version"])


class AdaptCase(unittest.TestCase):
    """每个用例搭一个「接入被测 Framework、已原生装好 2.0 devops 插件、带 demo 业务知识与对接、已提交」的目标工程。"""

    def setUp(self) -> None:  # noqa: D102
        for tool in ("node", "git"):
            if shutil.which(tool) is None:
                self.skipTest(f"环境里没有 {tool}")
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        key = shared_state.digest(
            PKG_EXT,
            REPO / "demo" / "doc" / "extensions" / "devops" / "knowledge",
            REPO / "demo" / "doc" / "extensions" / "devops" / "adapters",
            *shared_state.COMMON, Path(__file__), shared_state.framework_version(), PKG_VERSION,
            "adapt-ownership-baseline",
        )
        def build_base(out: Path) -> None:
            out.mkdir(parents=True, exist_ok=True)
            (out / ".gitignore").write_text(
                "doc/features/**/AR/story-src/drafts/\ndoc/features/**/.usage-input.json\ndoc/features/.usage-stats/\n"
                "doc/features/.usage-state.json*\n/doc/usage.json.lock\n/doc/usage.json.lock.held\n/doc/.usage.json.*.tmp\n",
                encoding="utf-8",
            )
            shutil.copytree(PKG_EXT, out / "doc" / "extensions", ignore=shutil.ignore_patterns("__pycache__", ".adapt", ".adapt-*"))
            copy_host_entries(PKG_ROOT, out)
            kdir = out / "doc" / "extensions" / "devops" / "knowledge"
            shutil.copytree(REPO / "demo" / "doc" / "extensions" / "devops" / "knowledge", kdir, dirs_exist_ok=True)
            shutil.copytree(REPO / "demo" / "doc" / "extensions" / "devops" / "adapters", out / "doc" / "extensions" / "devops" / "adapters", dirs_exist_ok=True)
            mf = kdir / "manifest.yaml"
            doc = yaml.safe_load(mf.read_text(encoding="utf-8")) or {}
            doc["adapted_for"] = PKG_VERSION
            doc.pop("reviewed_knowledge_digest", None)
            mf.write_text(yaml.safe_dump(doc, allow_unicode=True, sort_keys=False), encoding="utf-8")
            (out / "doc" / "usage.json").write_text('{\n  "schema": 1,\n  "requirements": {}\n}\n', encoding="utf-8")
            git_init_excluding_framework(out)
            subprocess.run(["git", "-C", str(out), "add", "-A"], check=True, capture_output=True)
            subprocess.run(["git", "-C", str(out), "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "baseline"], check=True, capture_output=True)
        self.target = Path(self._tmp.name) / "target"
        shared_state.copy_tree(shared_state.shared_tree("adapt-ownership-base", key, build_base), self.target)
        link_framework(self.target)
        self.ext = self.target / "doc" / "extensions"
        self.plugin = self.ext / "devops"
        self.base = self.plugin / "base"
        self.core = self.base / "skills" / "story" / "scripts" / "core"
        self.adapters = self.plugin / "adapters"
        self.knowledge = self.plugin / "knowledge"
        self.biz_manifest = self.knowledge / "manifest.yaml"
        self.scan = self.base / "skills" / "story-adaptation" / "scripts" / "adapt-scan.mjs"
        self.entries_script = self.base / "skills" / "story-adaptation" / "scripts" / "entries.mjs"

    # ---- 驱动 ----

    def git(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            ["git", "-C", str(self.target), *args],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120,
        )

    def commit(self, message: str) -> None:
        if not (self.target / ".git").exists():
            git_init_excluding_framework(self.target)
        self.git("add", "-A")
        self.git("-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", message)

    def adapt(self, mode: str, *extra: str, env: dict[str, str] | None = None) -> subprocess.CompletedProcess:
        return subprocess.run(
            ["node", str(self.scan), mode, *extra],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300, env=env,
        )

    def out(self, proc: subprocess.CompletedProcess) -> str:
        return ((proc.stdout or "") + (proc.stderr or "")).strip()

    def set_biz_cursor(self, adapted_for: str | None, reviewed_digest: str | None = None) -> None:
        doc = yaml.safe_load(self.biz_manifest.read_text(encoding="utf-8")) or {}
        if adapted_for is None:
            doc.pop("adapted_for", None)
        else:
            doc["adapted_for"] = adapted_for
        if reviewed_digest is None:
            doc.pop("reviewed_knowledge_digest", None)
        else:
            doc["reviewed_knowledge_digest"] = reviewed_digest
        self.biz_manifest.write_text(yaml.safe_dump(doc, allow_unicode=True, sort_keys=False), encoding="utf-8")

    def write_review(
        self,
        *,
        digest: str | None = None,
        verdict: str = "PASS",
        skip: int = 0,
        dup_pass: bool = False,
    ) -> None:
        """独立审查者交回的本机证据块（落于 devops/.adapt/knowledge-review.md）。"""
        knowledge = json.loads(self.adapt("--status").stdout)["knowledge"]
        files = knowledge["files"][skip:]
        dims = lambda v: "".join(  # noqa: E731
            f"      {d}: {{verdict: {v}, evidence: 核过 {d}}}\n"
            for d in ("granularity", "fact_use", "duplication", "coding_boundary")
        )
        rows = "".join(f"    - path: {f}\n{dims(verdict)}" for f in files)
        if dup_pass and files:
            rows += f"    - path: {files[0]}\n{dims('PASS')}"
        review = self.plugin / ".adapt" / "knowledge-review.md"
        review.parent.mkdir(parents=True, exist_ok=True)
        review.write_text(
            "# 知识独审\n\n```yaml\nknowledge_review:\n"
            f'  digest: "{digest or knowledge["digest"]}"\n  executor: subagent-run-1\n'
            f"  files:\n{rows}  blocking: []\n  unreviewed: []\n```\n",
            encoding="utf-8",
        )


class TheAdaptedVersionIsWrittenByTheScript(AdaptCase):
    """`--mark-adapted` 核入口/知识/独审与对接后最后写 `devops/knowledge/manifest.yaml` 游标。"""

    def mark(self) -> subprocess.CompletedProcess:
        return self.adapt("--mark-adapted")

    def test_knowledge_due_for_adaptation_needs_matching_independent_evidence(self) -> None:
        self.set_biz_cursor("1.9.2")
        self.commit("adapted_for 1.9.2")
        before = self.biz_manifest.read_text(encoding="utf-8")
        cases = {
            "缺审": (None, "missing"),
            "过期": ({"digest": "sha256:0000000000000000"}, "stale"),
            "漏一份": ({"skip": 1}, "incomplete"),
            "判 FAIL": ({"verdict": "FAIL"}, "incomplete"),
            "重复盖住 FAIL": ({"verdict": "FAIL", "dup_pass": True}, "incomplete"),
        }
        for name, (kw, status) in cases.items():
            with self.subTest(name):
                review = self.plugin / ".adapt" / "knowledge-review.md"
                review.unlink(missing_ok=True)
                if kw is not None:
                    self.write_review(**kw)
                status_json = json.loads(self.adapt("--status").stdout)
                self.assertEqual(status, status_json["knowledge"]["review"]["status"])
                proc = self.mark()
                self.assertEqual(2, proc.returncode, self.out(proc))
                self.assertTrue(
                    "知识独审未通过" in self.out(proc) or "knowledge-review.md 不存在" in self.out(proc),
                    self.out(proc),
                )
                self.assertEqual(before, self.biz_manifest.read_text(encoding="utf-8"))

        # 知识自身不加载时：有诊断且禁止写游标，快照前后一致
        self.write_review()
        fact = next((self.knowledge / "facts").glob("*.md"))
        fact_orig = fact.read_text(encoding="utf-8")
        fact.write_text(fact_orig.replace("\nform:", "\nshape:", 1), encoding="utf-8")
        broken_mark = self.mark()
        self.assertEqual(2, broken_mark.returncode, self.out(broken_mark))
        self.assertIn(fact.name, self.out(broken_mark))
        self.assertEqual(before, self.biz_manifest.read_text(encoding="utf-8"))
        fact.write_text(fact_orig, encoding="utf-8")

        # 独审通过且知识合法后：写入当前包版本与 reviewed_knowledge_digest，--check 仍通过
        self.write_review()
        ok_mark = self.mark()
        self.assertEqual(0, ok_mark.returncode, self.out(ok_mark))
        # 同一次真实晋升后再读一次 status：适配游标已是当前包版本
        promoted = json.loads(self.adapt("--status").stdout)
        self.assertEqual(PKG_VERSION, promoted["target"]["adapted_for"])
        doc = yaml.safe_load(self.biz_manifest.read_text(encoding="utf-8"))
        self.assertEqual(PKG_VERSION, str(doc.get("adapted_for")))
        self.assertTrue(str(doc.get("reviewed_knowledge_digest", "")).startswith("sha256:"))
        chk = self.adapt("--check")
        self.assertEqual(0, chk.returncode, self.out(chk))

        # 知识改过之后旧结论失效为 stale
        fact.write_text(fact_orig + "\n补一句。\n", encoding="utf-8")
        self.assertEqual(
            "stale",
            json.loads(self.adapt("--status").stdout)["knowledge"]["review"]["status"],
            "知识改过之后旧结论还盖着新内容",
        )

    def test_s05_apply_preserves_root_gitignore_reports_usage_block_and_leaves_features_untouched(self) -> None:
        """S05：--apply 不改写目标根 .gitignore、使用记录被挡仅报来源与影响、在途旧需求目录零扫描零改动、按用途状态同步。"""
        # 1) 旧需求目录加只读哨兵，确认整个适配周期不扫描、不修改在途旧需求
        old_feat = self.target / "doc" / "features" / "AR-OLD-S05"
        sentinel = old_feat / "AR" / "story-src" / "story-flow.json"
        sentinel.parent.mkdir(parents=True, exist_ok=True)
        sentinel_bytes = b'{"schema": 6, "feature": "AR-OLD-S05"}\n'
        sentinel.write_bytes(sentinel_bytes)

        # 2) 删除根 .gitignore 后执行 --apply：不得创建或追加锁/报告/反向规则到根 .gitignore
        root_gi = self.target / ".gitignore"
        root_gi.unlink(missing_ok=True)
        self.commit("remove root gitignore and add old feature sentinel")

        p_apply_clean = self.adapt("--apply")
        self.assertEqual(0, p_apply_clean.returncode, self.out(p_apply_clean))
        self.assertFalse(root_gi.exists(), "--apply 不得创建目标根 .gitignore")
        self.assertTrue((self.plugin / ".adapt" / ".gitignore").is_file(), "devops/.adapt/.gitignore 应按需创建")
        ci_rev = self.git("check-ignore", "-q", "--no-index", "doc/extensions/devops/.adapt/knowledge-review.md")
        self.assertEqual(0, ci_rev.returncode, "devops/.adapt/knowledge-review.md 必须被 git 有效忽略")
        self.assertEqual(sentinel_bytes, sentinel.read_bytes())

        # 3) 当项目根 .gitignore 挡住 doc/usage.json 时：--apply 与 --check 均报冲突来源与影响，且根 .gitignore 逐字节不变
        blocked_rule = b"doc/usage.json\n"
        root_gi.write_bytes(blocked_rule)
        self.commit("block usage ledger in root gitignore")

        p_apply_blk = self.adapt("--apply")
        self.assertEqual(1, p_apply_blk.returncode, self.out(p_apply_blk))
        self.assertEqual(blocked_rule, root_gi.read_bytes(), "--apply 不得向目标根 .gitignore 擅自写入反向规则")
        self.assertIn(".gitignore:1:doc/usage.json", self.out(p_apply_blk))
        self.assertIn("无法随普通 git add 入库", self.out(p_apply_blk))

        p_chk_blk = self.adapt("--check")
        self.assertEqual(1, p_chk_blk.returncode, self.out(p_chk_blk))
        self.assertEqual(blocked_rule, root_gi.read_bytes())
        self.assertIn(".gitignore:1:doc/usage.json", self.out(p_chk_blk))

        # 4) 放行后完成独审与 --mark-adapted，并验证 --status --purpose archive 反映停用归档而不阻塞 general
        root_gi.unlink()
        self.commit("unblock usage ledger")
        self.write_review()
        self.assertEqual(0, self.mark().returncode)
        self.assertEqual(sentinel_bytes, sentinel.read_bytes())

        harness = self.target / "framework" / "harness"
        ts_reg = str(harness / "node_modules" / "ts-node" / "register" / "transpile-only")
        p_dis = subprocess.run(
            ["node", "-r", ts_reg, str(harness / "scripts" / "extension.ts"),
             "disable", "--project-root", str(self.target), "--ability", "devops", "--binding", "story-archive-action"],
            cwd=str(harness), capture_output=True, text=True, encoding="utf-8", errors="replace",
        )
        self.assertEqual(0, p_dis.returncode, p_dis.stdout + p_dis.stderr)
        st_gen = json.loads(self.adapt("--status", "--purpose", "general").stdout)
        self.assertEqual("ready", st_gen["entries"]["status"], st_gen["entries"])
        self.assertEqual("not_selected", st_gen["capabilities"]["story_archive"])
        self.assertEqual("scheduled", st_gen["capabilities"]["story_local_tool"])
        self.assertEqual("scheduled", st_gen["capabilities"]["usage_entry"])
        self.assertTrue(any(m["id"] == "story-archive-action" for m in st_gen["capabilities"]["missing"]))
        st_arc_proc = self.adapt("--status", "--purpose", "archive")
        self.assertEqual(1, st_arc_proc.returncode, st_arc_proc.stdout + st_arc_proc.stderr)
        st_arc = json.loads(st_arc_proc.stdout)
        self.assertEqual("binding_unavailable", st_arc["entries"]["status"], st_arc["entries"])
        self.assertTrue(any("story-archive-action" in m for m in st_arc["entries"]["missing_for_purpose"]))
        self.assertEqual(sentinel_bytes, sentinel.read_bytes(), "在途旧需求目录在整个适配流程中必须零修改")


if __name__ == "__main__":
    unittest.main()
