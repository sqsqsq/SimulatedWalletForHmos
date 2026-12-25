"""适配边界：完整包随安装替换，项目知识归工程；适配结论只由知识内容决定。

- `--status` 只读，坏件准确报出；
- `--mark-adapted` 须有对当前内容的独立审查，登记写进项目知识清单；
- 换版本、换渠道地址不要求重新适配，企业知识变化只提示复核；
- 丢失的清单不被空清单盖掉，1.x 知识迁入后顺序与启停不变；
- `doc/usage.json` 与根 `.gitignore` 归项目，脚本不改写。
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
    AWAITING_HOST,
    HOST_READS_PUBLICLY,
    BASE_PACKAGE,
    FULL_PACKAGE,
    PROJECT_KNOWLEDGE,
    copy_host_entries,
    git_init_excluding_framework,
    placed_package,
    link_framework,
)

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "test" / "scripts"))
import shared_state  # noqa: E402

#: 已装好完整包的参考工程（没有项目知识，绑定启停是安装默认值）
PKG_ROOT = placed_package()
PKG_EXT = PKG_ROOT / "doc" / "extensions"
PKG_VERSION = str(yaml.safe_load((FULL_PACKAGE / "manifest.yaml").read_text(encoding="utf-8"))["version"])


class AdaptCase(unittest.TestCase):
    """每个用例搭一个「接入被测 Framework、已装完整包、带夹具项目知识、已提交」的目标工程。"""

    def setUp(self) -> None:  # noqa: D102
        for tool in ("node", "git"):
            if shutil.which(tool) is None:
                self.skipTest(f"环境里没有 {tool}")
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        key = shared_state.digest(
            PKG_EXT,
            PROJECT_KNOWLEDGE,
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
            shutil.copytree(PROJECT_KNOWLEDGE, kdir)
            mf = kdir / "manifest.yaml"
            entries = yaml.safe_load(mf.read_text(encoding="utf-8"))["entries"]
            mf.write_text(yaml.safe_dump({"entries": entries}, allow_unicode=True, sort_keys=False), encoding="utf-8")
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
        self.adapters = self.plugin / "adapters"
        self.knowledge = self.plugin / "knowledge"
        self.biz_manifest = self.knowledge / "manifest.yaml"
        self.scan = self.base / "skills" / "story-adaptation" / "scripts" / "adapt-scan.mjs"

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

    def adapt(self, mode: str, *extra: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            ["node", str(self.scan), mode, *extra],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300,
        )

    def status(self) -> dict:
        proc = self.adapt("--status")
        self.assertEqual(0, proc.returncode, self.out(proc))
        return json.loads(proc.stdout)

    def mark(self) -> subprocess.CompletedProcess:
        return self.adapt("--mark-adapted")

    def out(self, proc: subprocess.CompletedProcess) -> str:
        return ((proc.stdout or "") + (proc.stderr or "")).strip()

    def manifest(self) -> dict:
        return yaml.safe_load(self.biz_manifest.read_text(encoding="utf-8"))

    def write_review(self, *, digest: str | None = None, verdict: str = "PASS", skip: int = 0,
                     dup_pass: bool = False, impact: list[str] | None = None, **over) -> None:
        """独立审查者交回的本机证据块（落于 devops/.adapt/knowledge-review.md）。"""
        knowledge = self.status()["knowledge"]
        files = knowledge["files"][skip:]
        dims = lambda v: {d: {"verdict": v, "evidence": f"核过 {d}"} for d in ("granularity", "fact_use", "duplication", "coding_boundary")}  # noqa: E731
        rows = [{"path": f, **dims(verdict)} for f in files]
        if dup_pass:
            rows.append({"path": files[0], **dims("PASS")})
        doc = {"digest": digest or knowledge["digest"], "enterprise_digest": knowledge["enterprise_digest"],
               "executor": "subagent-run-1", "files": rows, "blocking": [], "unreviewed": [], **over}
        doc = {k: v for k, v in doc.items() if v is not ...}
        if impact is not None:
            doc["enterprise_impact"] = impact
        review = self.plugin / ".adapt" / "knowledge-review.md"
        review.parent.mkdir(parents=True, exist_ok=True)
        review.write_text(f"# 知识独审\n\n```yaml\n{yaml.safe_dump({'knowledge_review': doc}, allow_unicode=True, sort_keys=False)}```\n", encoding="utf-8")

    def adopt(self) -> None:
        self.write_review()
        proc = self.mark()
        self.assertEqual(0, proc.returncode, self.out(proc))
        shutil.rmtree(self.plugin / ".adapt")
        self.commit("adapted")


class TheAdaptedVersionIsWrittenByTheScript(AdaptCase):
    """`--mark-adapted` 核过知识与独审后，登记写进项目知识清单。"""

    def test_knowledge_due_for_adaptation_needs_matching_independent_evidence(self) -> None:
        before = self.biz_manifest.read_text(encoding="utf-8")
        cases = {
            "缺审": (None, "missing"),
            "过期": ({"digest": "sha256:0000000000000000"}, "stale"),
            "没写对照哪版企业知识": ({"enterprise_digest": ...}, "stale"),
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
                self.assertEqual(status, self.status()["knowledge"]["review"]["status"])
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
        promoted = self.status()
        self.assertTrue(promoted["adaptation_complete"], promoted["pending_reasons"])
        k = promoted["knowledge"]
        self.assertEqual({"adapted_for": PKG_VERSION, "reviewed_knowledge_digest": k["digest"], "reviewed_enterprise_digest": k["enterprise_digest"]},
                         {key: value for key, value in self.manifest().items() if key != "entries"})
        chk = self.adapt("--check")
        self.assertEqual(0, chk.returncode, self.out(chk))

        # 知识改过之后旧结论失效为 stale
        fact.write_text(fact_orig + "\n补一句。\n", encoding="utf-8")
        self.assertEqual(
            "stale",
            self.status()["knowledge"]["review"]["status"],
            "知识改过之后旧结论还盖着新内容",
        )

    def test_s05_apply_preserves_root_gitignore_reports_usage_block_and_leaves_features_untouched(self) -> None:
        """S05：--apply 不改写目标根 .gitignore、使用记录被挡仅报来源与影响、在途旧需求目录零扫描零改动。"""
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

        # 4) 放行后完成独审与登记，在途旧需求始终没被碰过
        root_gi.unlink()
        self.commit("unblock usage ledger")
        self.adopt()
        self.assertEqual(sentinel_bytes, sentinel.read_bytes(), "在途旧需求目录在整个适配流程中必须零修改")


class OnlyKnowledgeChangesReopenAdaptation(AdaptCase):
    def test_versions_and_channels_do_not_reopen_adaptation_but_enterprise_changes_ask_for_a_look(self) -> None:
        self.adopt()
        # 换包版本：仍是已适配，更新登记不需要重审
        plugin_manifest = self.plugin / "manifest.yaml"
        original = plugin_manifest.read_text(encoding="utf-8")
        plugin_manifest.write_text(original.replace(PKG_VERSION, "3.0.9.1"), encoding="utf-8")
        self.assertTrue(self.status()["adaptation_complete"])
        proc = self.mark()
        self.assertEqual(0, proc.returncode, self.out(proc))
        self.assertEqual("3.0.9.1", self.manifest()["adapted_for"])
        plugin_manifest.write_text(original, encoding="utf-8")
        # 只换渠道脚本：不提示复核
        channel = self.adapters / "scripts" / "story.js"
        channel.write_text(channel.read_text(encoding="utf-8") + "\n// 换了地址\n", encoding="utf-8")
        self.assertTrue(self.status()["adaptation_complete"])
        # 改一条没有项目条目引用的企业规约：只提示复核，没有判成知识坏了
        rule = self.adapters / "knowledge" / "constraints" / "ux-consistency.md"
        self.assertFalse([p for p in (self.knowledge).rglob("*.md") if "ux-consistency" in p.read_text(encoding="utf-8")])
        rule.write_text(rule.read_text(encoding="utf-8") + "\n新增一句说明。\n", encoding="utf-8")
        state = self.status()
        self.assertFalse(state["adaptation_complete"])
        self.assertEqual("PASS", state["knowledge"]["status"])
        self.assertIn("企业知识已更新，项目条目尚未对照", "\n".join(state["next_actions"]))
        self.assertEqual(0, self.adapt("--check").returncode)
        # 复核须写明影响；只列受影响的项目条目即可，不要求全部重审
        everything = len(state["knowledge"]["files"])
        self.write_review(skip=everything)
        self.assertEqual("incomplete", self.status()["knowledge"]["review"]["status"])
        self.write_review(skip=everything, impact=["ux-consistency 加了一句说明，没有项目条目受影响"])
        proc = self.mark()
        self.assertEqual(0, proc.returncode, self.out(proc))
        self.assertTrue(self.status()["adaptation_complete"])

    def test_what_gets_recorded_is_the_version_the_reviewer_actually_read(self) -> None:
        """审后、登记前企业或项目知识换了版：不管登记过没有，都不能拿旧报告登记新版。"""
        rule = self.adapters / "knowledge" / "constraints" / "ux-consistency.md"
        fact = next((self.knowledge / "facts").glob("*.md"))
        texts = {f: f.read_text(encoding="utf-8") for f in (rule, fact)}
        change = lambda *files: [f.write_text(f.read_text(encoding="utf-8") + "\n扩大到全部页面。\n", encoding="utf-8") for f in files]  # noqa: E731
        for registered in (False, True):
            if registered:
                self.adopt()
            before = self.biz_manifest.read_bytes()
            for changed in ((rule,), (fact,), (rule, fact)):
                with self.subTest(registered=registered, changed=[f.name for f in changed]):
                    if registered:
                        change(rule)  # 已登记过，先有一次要复核的变化
                    self.write_review(impact=["逐条对照过"] if registered else None)
                    self.assertEqual("valid", self.status()["knowledge"]["review"]["status"])
                    change(*changed)
                    self.assertEqual("stale", self.status()["knowledge"]["review"]["status"])
                    proc = self.mark()
                    self.assertEqual((2, before), (proc.returncode, self.biz_manifest.read_bytes()), self.out(proc))
                    self.assertFalse(self.status()["adaptation_complete"])
                    for file, text in texts.items():
                        file.write_text(text, encoding="utf-8")

    def test_a_project_without_enterprise_knowledge_registers_without_naming_one(self) -> None:
        shutil.rmtree(self.adapters)
        shutil.copy2(BASE_PACKAGE / "manifest.yaml", self.plugin / "manifest.yaml")
        self.assertIsNone(self.status()["knowledge"]["enterprise_digest"])
        self.write_review(enterprise_digest=...)
        proc = self.mark()
        self.assertEqual(0, proc.returncode, self.out(proc))
        self.assertIsNone(self.manifest().get("reviewed_enterprise_digest"))
        self.assertTrue(self.status()["adaptation_complete"])

    def test_unreadable_enterprise_knowledge_keeps_the_recorded_conclusion(self) -> None:
        self.adopt()
        recorded = self.biz_manifest.read_bytes()
        (self.adapters / "knowledge" / "constraints" / "dfx-baseline.md").unlink()
        state = self.status()
        self.assertFalse(state["knowledge"]["enterprise_readable"])
        self.assertIn("企业知识读不全", "\n".join(state["next_actions"]))
        self.assertEqual(2, self.mark().returncode)
        self.assertEqual(recorded, self.biz_manifest.read_bytes())

    @unittest.skipUnless(HOST_READS_PUBLICLY, AWAITING_HOST)
    def test_managed_files_are_told_apart_by_what_depends_on_them(self) -> None:
        entries = lambda: self.status()["entries"]  # noqa: E731
        self.assertEqual([], entries()["drifted_files"])
        # 只有换行不同的干净检出不算改动
        for rel in ("base/hooks/blueprint/fetch-source.mjs", "adapters/scripts/story.js"):
            file = self.plugin / rel
            data = file.read_bytes().replace(b"\r\n", b"\n")
            file.write_bytes(data.replace(b"\n", b"\r\n") if data == file.read_bytes() else data)
        self.assertEqual([], entries()["drifted_files"])
        self.assertEqual([], entries()["broken_bindings"])
        self.assertEqual("ready", entries()["status"])
        # 企业知识清单被改：只列入改动，不影响安装状态，也不影响任何绑定
        catalog = self.adapters / "knowledge" / "manifest.yaml"
        catalog.write_text(catalog.read_text(encoding="utf-8") + "# 手改\n", encoding="utf-8")
        now = entries()
        self.assertEqual([{"path": "adapters/knowledge/manifest.yaml", "state": "changed"}], now["drifted_files"])
        self.assertEqual("ready", now["status"], now["problems"])
        # 已启用绑定的正文与声明的依赖：指到那一项绑定
        body = self.plugin / "base/hooks/blueprint/fetch-source.mjs"
        body.write_text(body.read_text(encoding="utf-8") + "\n// 手改\n", encoding="utf-8")
        now = entries()
        self.assertEqual("binding_drift", now["status"])
        self.assertEqual([("blueprint-fetch-source", "changed")], [(b["binding"], b["state"]) for b in now["broken_bindings"]])
        body.unlink()
        self.assertEqual([("blueprint-fetch-source", "missing")], [(b["binding"], b["state"]) for b in entries()["broken_bindings"]])


class TheProjectListIsNeverReplacedByAnEmptyOne(AdaptCase):
    def test_a_lost_list_is_restored_from_the_repository_not_recreated(self) -> None:
        self.biz_manifest.unlink()
        state = self.status()
        self.assertEqual("FAIL", state["knowledge"]["status"])
        self.assertNotIn("尚未", "\n".join(state["next_actions"]))
        proc = self.adapt("--apply")
        self.assertEqual(1, proc.returncode, self.out(proc))
        self.assertIn("从版本库恢复", self.out(proc))
        self.assertFalse(self.biz_manifest.exists())
        # 清单不再被跟踪、只剩原件：建清单并列出待登记件，状态仍不是空
        self.git("rm", "-q", "--cached", "doc/extensions/devops/knowledge/manifest.yaml")
        self.commit("drop the list")
        proc = self.adapt("--apply")
        self.assertEqual(1, proc.returncode, self.out(proc))
        self.assertEqual([], self.manifest()["entries"])
        self.assertIn("facts/component-profile.md", self.out(proc))
        self.assertEqual("FAIL", self.status()["knowledge"]["status"])

    def test_knowledge_from_1x_keeps_its_order_and_switches(self) -> None:
        # 1.x 把知识放在扩展根下的 knowledge/；换一个次序并停用一份，看迁入后是否原样
        entries = list(reversed(self.manifest()["entries"]))
        entries[0]["enabled"] = False
        old = self.ext / "knowledge"
        shutil.move(self.knowledge, old)
        (old / "manifest.yaml").write_text(yaml.safe_dump({"entries": entries}, allow_unicode=True, sort_keys=False), encoding="utf-8")
        self.commit("1.x layout")
        proc = self.adapt("--apply")
        self.assertIn(proc.returncode, (0, 1), self.out(proc))
        self.assertEqual(entries, self.manifest()["entries"])
        self.assertEqual(sorted(e["path"] for e in entries), sorted(p.relative_to(self.knowledge).as_posix() for p in self.knowledge.rglob("*.md")))


class FeedbackWorksWhereverTheExtensionIsInstalled(unittest.TestCase):
    def test_the_command_written_in_the_skill_runs_from_a_renamed_extension_directory(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            skill = root / "tools" / "ext" / "devops" / "adapters" / "skills" / "feedback"
            shutil.copytree(FULL_PACKAGE / "adapters" / "skills" / "feedback", skill)
            page = (skill / "SKILL.md").read_text(encoding="utf-8")
            self.assertNotIn("doc/extensions", page)
            (root / "t").mkdir()
            message = "第一行\n  第二行 “引号”"
            proc = subprocess.run(["node", str(skill / "record-mock.mjs"), "--text", message], cwd=root, capture_output=True,
                                  text=True, encoding="utf-8", timeout=60, env={**os.environ, "TMP": str(root / "t"), "TEMP": str(root / "t")})
            self.assertEqual(0, proc.returncode, proc.stderr)
            saved = json.loads(proc.stdout)
            self.assertEqual(("simulated", message), (saved["status"], saved["message"]))
            self.assertTrue(Path(saved["saved_to"]).is_file())


if __name__ == "__main__":
    unittest.main()
