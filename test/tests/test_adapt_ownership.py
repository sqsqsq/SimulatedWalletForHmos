"""2.0 插件所有权与适配边界 —— `devops/base/` 随原生安装替换，`devops/adapters/` 与 `devops/knowledge/` 归目标仓。

## 为什么有这一份

2.0.8（S02/S03/S40–S42）起，安装与宿主桥物化归 Framework 原生 `extension.ts install/materialize`，
业务知识登记与游标（`adapted_for` / `reviewed_knowledge_digest`）归目标自有的 `devops/knowledge/manifest.yaml`，
本机一次性独审报告归 `devops/.adapt/knowledge-review.md`，不再使用旧 1.x 的 `package-manifest.yaml`、
`adaptation.yaml`、`entries.mjs --action materialize` 与平铺对接自动迁移（上述 1.x 协议退场及历史升级
已在 `test_in_place_adapt_and_distribution.py` 与 `test_s02_s03_plugin_and_report_governance.py` 承接）。

本模块锁定 2.0 当前能力的直接消费者：
- 目录所有权保护（`--apply` 不动 `devops/adapters/` 及依赖闭包、`devops/knowledge/` 正文）；
- `--status` 严格只读、坏知识/坏配置精准报错、同用途提示与演进主题按游标筛选；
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
    change_versions,
    copy_host_entries,
    git_init_excluding_framework,
    installed_package,
    link_framework,
)

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "test" / "scripts"))
import publish_to_demo  # noqa: E402

#: 已装好 2.0 开发源的参考工程（含 host manifest、devops/base 与原生宿主桥）
PKG_ROOT = installed_package()
PKG_EXT = PKG_ROOT / "doc" / "extensions"
PKG_DEVOPS = PKG_EXT / "devops"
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
        self.target = Path(self._tmp.name) / "target"
        link_framework(self.target)
        (self.target / ".gitignore").write_text(
            "doc/features/**/AR/story-src/drafts/\ndoc/features/**/.usage-input.json\ndoc/features/.usage-stats/\n"
            "doc/features/.usage-state.json*\n/doc/usage.json.lock\n/doc/.usage.json.*.tmp\n",
            encoding="utf-8",
        )
        shutil.copytree(
            PKG_EXT,
            self.target / "doc" / "extensions",
            ignore=shutil.ignore_patterns("__pycache__", ".adapt", ".adapt-*"),
        )
        copy_host_entries(PKG_ROOT, self.target)
        self.ext = self.target / "doc" / "extensions"
        self.plugin = self.ext / "devops"
        self.base = self.plugin / "base"
        self.core = self.base / "skills" / "story" / "scripts" / "core"
        self.adapters = self.plugin / "adapters"
        self.knowledge = self.plugin / "knowledge"
        self.biz_manifest = self.knowledge / "manifest.yaml"
        self.scan = self.base / "skills" / "story-adaptation" / "scripts" / "adapt-scan.mjs"
        self.entries_script = self.base / "skills" / "story-adaptation" / "scripts" / "entries.mjs"

        # 放入真实 2.0 业务知识与对接层（与 demo 同形）
        shutil.copytree(
            REPO / "demo" / "doc" / "extensions" / "devops" / "knowledge",
            self.knowledge,
            dirs_exist_ok=True,
        )
        shutil.copytree(
            REPO / "demo" / "doc" / "extensions" / "devops" / "adapters",
            self.adapters,
            dirs_exist_ok=True,
        )
        # 游标先设为当前开发源版本，确保默认基线洁净；各用例可按需覆盖
        self.set_biz_cursor(PKG_VERSION, None)
        (self.target / "doc" / "usage.json").write_text(
            '{\n  "schema": 1,\n  "requirements": {}\n}\n', encoding="utf-8"
        )
        self.commit("baseline")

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


class TheTargetKeepsWhatIsItsOwn(AdaptCase):
    """`devops/adapters/` 与 `devops/knowledge/` 归目标，适配脚本碰都不碰。"""

    def test_a_clean_target_passes(self) -> None:
        proc = self.adapt("--check")
        self.assertEqual(0, proc.returncode, self.out(proc))

    def test_an_upgrade_leaves_the_adapters_untouched(self) -> None:
        mine = "// 这个仓自己实现的\nmodule.exports = {};\n"
        scripts = self.adapters / "scripts"
        scripts.mkdir(parents=True, exist_ok=True)
        for name in ("story.js", "token.js"):
            (scripts / name).write_text(mine, encoding="utf-8")
        self.commit("目标自己实现对接层")

        proc = self.adapt("--apply")
        self.assertEqual(0, proc.returncode, self.out(proc))
        for name in ("story.js", "token.js"):
            self.assertEqual(mine, (scripts / name).read_text(encoding="utf-8"), f"适配动了 {name}")

    def test_dependencies_under_the_adapters_dir_are_free(self) -> None:
        """对接层的依赖闭包也归目标：`package.json`、`node_modules/` 一律不碰。"""
        (self.adapters / "package.json").write_text(
            json.dumps({"name": "story-adapters", "dependencies": {"axios": "^1"}}),
            encoding="utf-8",
        )
        dep = self.adapters / "node_modules" / "axios" / "lib"
        dep.mkdir(parents=True)
        (dep / "axios.js").write_text("module.exports = {};\n", encoding="utf-8")
        (self.adapters / "pnpm-lock.yaml").write_text("lockfileVersion: 9\n", encoding="utf-8")
        self.commit("目标装了对接层的依赖")

        proc = self.adapt("--apply")
        self.assertEqual(0, proc.returncode, self.out(proc))
        self.assertTrue((dep / "axios.js").is_file(), "适配把对接层的依赖删了")
        check = self.adapt("--check")
        self.assertEqual(0, check.returncode, self.out(check))

    def test_an_upgrade_leaves_the_knowledge_untouched(self) -> None:
        """知识归目标：适配不改业务知识正文（A2）。"""
        mine = self.knowledge / "facts" / "component-profile.md"
        body = "---\nname: 我的画像\nkind: facts\nform: facets\napplies_when: 判断部件职责时\n---\n\n# 这个仓自己写的\n"
        mine.write_text(body, encoding="utf-8")
        self.commit("目标写了自己的画像")

        proc = self.adapt("--apply")
        self.assertEqual(0, proc.returncode, self.out(proc))
        self.assertEqual(body, mine.read_text(encoding="utf-8"), "适配盖掉了目标的知识")


class TheManifestAndLayoutFollowOwnership(AdaptCase):
    """2.0 业务知识清单所有权守恒；已退休 1.x 参数在写入前零写拒绝。"""

    def test_the_biz_manifest_keeps_only_targets_entries(self) -> None:
        own = self.knowledge / "facts" / "own-profile.md"
        own.write_text(
            "---\nname: 自己的画像\nkind: facts\nform: facets\n"
            "applies_when: 判断需求归不归本部件时读：本部件是谁\n---\n\n## 职责\n\n负责本部件的业务。\n",
            encoding="utf-8",
        )
        self.biz_manifest.write_text(
            f'adapted_for: "{PKG_VERSION}"\nentries:\n  - path: facts/own-profile.md\n    enabled: true\n',
            encoding="utf-8",
        )
        self.commit("目标只激活一份知识")

        proc = self.adapt("--apply")
        self.assertEqual(0, proc.returncode, self.out(proc))
        after = self.biz_manifest.read_text(encoding="utf-8")
        self.assertIn("facts/own-profile.md", after)
        self.assertNotIn("constraints/ux-consistency.md", after, "适配把未登记样例塞进了业务清单")

    def test_retired_legacy_flags_are_refused(self) -> None:
        for flag in ("--package", "--prepare-init", "--check-base", "--source-base"):
            with self.subTest(flag=flag):
                extra = [str(PKG_ROOT)] if flag in ("--package", "--source-base") else []
                proc = self.adapt("--apply", flag, *extra)
                self.assertEqual(2, proc.returncode, self.out(proc))
                self.assertIn(flag, self.out(proc))


class StatusCase(AdaptCase):
    """只读状态视图的辅助：跑 `--status` 并核前后文件一字不变。本类不含用例。"""

    def tree(self) -> dict[str, bytes]:
        return {
            p.relative_to(self.target).as_posix(): p.read_bytes()
            for p in self.target.rglob("*")
            if p.is_file() and ".git" not in p.parts
        }

    def status(self) -> tuple[int, dict]:
        before = self.tree()
        proc = self.adapt("--status")
        self.assertEqual(before, self.tree(), "--status 写了文件")
        return proc.returncode, json.loads(proc.stdout)


class TheStatusViewOnlyReads(StatusCase):
    """`--status`：只读；坏知识、坏配置、演进游标分别是不同的事实。"""

    def test_an_installed_target_reports_versions_counts_and_digest(self) -> None:
        code, got = self.status()
        self.assertEqual(0, code, got)
        self.assertEqual(PKG_VERSION, got["package"]["version"])
        self.assertTrue(got["target"]["installed"])
        self.assertEqual("PASS", got["knowledge"]["status"])
        self.assertTrue(got["knowledge"]["counts"])
        self.assertTrue(got["knowledge"]["digest"].startswith("sha256:"))

    def test_broken_knowledge_exits_one_with_the_file(self) -> None:
        doc = yaml.safe_load(self.biz_manifest.read_text(encoding="utf-8"))
        doc["entries"].insert(0, {"path": "facts/gone.md", "enabled": True})
        self.biz_manifest.write_text(yaml.safe_dump(doc, allow_unicode=True, sort_keys=False), encoding="utf-8")
        code, got = self.status()
        self.assertEqual(1, code, got)
        self.assertEqual("FAIL", got["knowledge"]["status"])
        self.assertIn("facts/gone.md", "\n".join(got["knowledge"]["problems"]))

    def test_an_unreadable_config_is_an_input_error(self) -> None:
        (self.target / "framework.config.json").write_text("{坏了", encoding="utf-8")
        code, got = self.status()
        self.assertEqual(2, code, got)
        self.assertEqual("config", got["error"]["category"])
        self.assertIn("framework.config.json", got["error"]["message"])

    def test_after_an_upgrade_the_items_follow_the_current_cursor(self) -> None:
        self.set_biz_cursor("1.9.6")
        code, got = self.status()
        self.assertEqual(0, code, got)
        self.assertEqual("1.9.6", got["target"]["adapted_for"])
        self.assertTrue(got["items"]["知识"], got["items"])
        self.assertNotIn("在途单", got["items"], "adapt 不处理旧需求，跟进里不该有在途单块")

    def test_a_target_on_2_0_3_gets_the_newer_knowledge_and_adapter_topics(self) -> None:
        """游标在 2.0.3：跟进里含 2.0.4/2.0.5 知识主题与 2.0.5+ 对接层条目；机制升级不改目标知识。"""
        self.set_biz_cursor("2.0.3")
        code, got = self.status()
        self.assertEqual(0, code, got)
        topics = got["items"]["知识"]
        self.assertEqual(["2.0.4", "2.0.4", "2.0.5", "2.0.5", "2.0.5"], [t.split("：", 1)[0] for t in topics[:5]], topics)
        self.assertIn("工程能力", topics[0])
        self.assertIn("性能与资源引入", topics[1])
        for theme in ("蓝图唯一决定", "Story 评审回流", "原话与知识验收责任"):
            self.assertTrue(any(theme in t for t in topics[2:]), (theme, topics))
        adapter_versions = [i.split("：", 1)[0] for i in got["items"]["对接层"]]
        self.assertIn("2.0.5", adapter_versions, got["items"])
        self.assertTrue(any("review_out" in i for i in got["items"]["对接层"]))
        self.assertNotIn("目标仓已采用", json.dumps(topics, ensure_ascii=False), "把待判断的主题写成了目标已采用")


class SameUseCandidatesAreOnlyHints(StatusCase):
    """同用途声明候选只按 `applies_when` 原文相同分组，给独立审查当线索。"""

    def set_applies(self, name: str, text: str) -> None:
        f = self.knowledge / "facts" / name
        rows = [f"applies_when: {text}" if l.startswith("applies_when:") else l for l in f.read_text(encoding="utf-8").split("\n")]
        f.write_text("\n".join(rows), encoding="utf-8")

    def test_the_same_declared_use_is_listed_without_changing_the_verdict(self) -> None:
        self.set_applies("component-profile.md", "设计要用项目已有能力时：在哪、怎么用")
        self.set_applies("engineering-capabilities.md", "  设计要用项目已有能力时：在哪、怎么用  ")
        code, got = self.status()
        self.assertEqual(0, code, got)
        self.assertEqual("PASS", got["knowledge"]["status"])
        self.assertEqual("同用途声明候选，须语义核对", got["knowledge"]["sameUse"]["note"])
        files = [g["files"] for g in got["knowledge"]["sameUse"]["groups"]]
        self.assertIn(
            sorted(["devops/knowledge/facts/component-profile.md", "devops/knowledge/facts/engineering-capabilities.md"]),
            [sorted(f) for f in files],
        )

    def test_different_wording_is_not_claimed_free_of_duplicates(self) -> None:
        self.set_applies("component-profile.md", "查本部件边界时")
        self.set_applies("engineering-capabilities.md", "查已有能力时")
        code, got = self.status()
        self.assertEqual(0, code, got)
        listed = [f for g in got["knowledge"]["sameUse"]["groups"] for f in g["files"]]
        self.assertNotIn("devops/knowledge/facts/component-profile.md", listed)
        self.assertNotIn("无重复", json.dumps(got, ensure_ascii=False))


class TheIndependentReviewIsDeliveredBeforeMarking(unittest.TestCase):
    """独立审查的任务页交付四个维度，SKILL 与方法页在 --mark-adapted 之前送达它。"""

    REF = DEV_BASE / "skills" / "story-adaptation"

    def test_the_task_page_names_the_four_dimensions_and_its_inputs(self) -> None:
        page = (self.REF / "reference" / "knowledge-review.md").read_text(encoding="utf-8")
        for dim in ("条目粒度与归类", "项目事实的用途", "跨文件重复", "编码规范边界"):
            self.assertIn(dim, page)
        for given in ("knowledge.digest", "knowledge.sameUse", "正常需求", "未审"):
            self.assertIn(given, page)

    def test_the_review_comes_before_marking_in_both_entry_pages(self) -> None:
        for rel in ("SKILL.md", "reference/knowledge-adaptation.md"):
            text = (self.REF / rel).read_text(encoding="utf-8")
            with self.subTest(page=rel):
                self.assertIn("knowledge-review.md", text)
                self.assertLess(text.index("knowledge-review.md"), text.rindex("--mark-adapted"))


class TheUpgradeFollowsTheVersionRecord(AdaptCase):
    """按演进记录（晚于目标 adapted_for 的条目）与只读检查决定问不问人；不越权写游标。"""

    def test_newer_protocol_entries_are_listed_and_asked(self) -> None:
        self.set_biz_cursor("1.9.6")
        self.commit("知识按 1.9.6 适配过")
        proc = self.adapt("--apply")
        self.assertEqual(0, proc.returncode, self.out(proc))
        self.assertIn("1.9.7：每份知识的 frontmatter 写齐", proc.stdout)
        self.assertIn("停一次问人「现在做这些适配吗」", proc.stdout)
        for older in ("1.9.4：", "1.9.5：", "1.9.6："):
            self.assertNotIn(older, proc.stdout, "已适配过的版本又列了一遍")
        self.assertEqual("1.9.6", yaml.safe_load(self.biz_manifest.read_text(encoding="utf-8")).get("adapted_for"))

    def test_a_knowledge_breach_is_listed_and_asked(self) -> None:
        fact = next((self.knowledge / "facts").glob("*.md"))
        fact.write_text(fact.read_text(encoding="utf-8").replace("\nform:", "\nshape:", 1), encoding="utf-8")
        self.commit("有一份知识没写 form")
        proc = self.adapt("--apply")
        self.assertEqual(0, proc.returncode, self.out(proc))
        self.assertIn('"status":"FAIL"', proc.stdout)
        self.assertIn(f"{fact.name} 的 frontmatter 缺 form", proc.stdout)
        self.assertIn("停一次问人", proc.stdout)

    def test_a_target_without_adapted_for_starts_from_the_knowledge_baseline(self) -> None:
        self.set_biz_cursor(None)
        self.commit("没写过 adapted_for")
        proc = self.adapt("--apply")
        self.assertEqual(0, proc.returncode, self.out(proc))
        line = next(l for l in proc.stdout.splitlines() if "按版本跟进：" in l)
        knowledge = json.loads(line.split("按版本跟进：", 1)[1])["items"]["知识"]
        self.assertEqual(
            set(change_versions(PKG_DEVOPS, "知识")),
            {i.split("：", 1)[0] for i in knowledge},
            "没从知识基线起列全各版知识条目",
        )
        self.assertIn("停一次问人", proc.stdout)
        self.assertIn("条目是待判断的适配主题", proc.stdout)
        self.assertNotIn("adapted_for", yaml.safe_load(self.biz_manifest.read_text(encoding="utf-8")))


class TheUpgradeRecordKeepsTheOldSiteBoundary(unittest.TestCase):
    """2.0.5 起旧流程契约不迁移：记录写明原版收口/新 init 与保原件，主题只写待判断，不写成目标已采用。"""

    RECORD = DEV_BASE / "skills" / "story-adaptation" / "reference" / "upgrade-changes.md"

    def section(self) -> str:
        text = self.RECORD.read_text(encoding="utf-8")
        self.assertIn("## 2.0.5", text, "演进记录没有 2.0.5 一节")
        after = text.split("## 2.0.5", 1)[1]
        return after.split("\n## ", 1)[0]

    def test_it_names_the_old_site_boundary_and_keeps_originals(self) -> None:
        section = self.section()
        for needle in ("schema 6", "原版", "init", "原件", "不盘点", "在途"):
            with self.subTest(needle=needle):
                self.assertIn(needle, section)

    def test_the_topics_are_checks_on_target_knowledge_not_adoption_claims(self) -> None:
        section = self.section()
        self.assertIn("不表示目标仓已经采用", section)
        topics = [l for l in section.splitlines() if l.startswith("- [知识]")]
        self.assertTrue(topics, "2.0.5 没有知识主题")
        for line in topics:
            with self.subTest(topic=line[:24]):
                self.assertIn("目标知识", line)
                self.assertIn("核：", line)

    def test_the_topics_keep_real_business_requirements_and_only_remove_the_runtime_text(self) -> None:
        topics = [l for l in self.section().splitlines() if l.startswith("- [知识]")]
        self.assertEqual(3, len(topics))
        for line in topics:
            with self.subTest(topic=line[:24]):
                for needle in ("真实", "保留", "只删掉混进目标知识的", "已安装机制"):
                    self.assertIn(needle, line, f"升级主题少了「{needle}」")
                for gone in ("改为指向蓝图 gap/decision", "改为上面这条链", "改为蓝图设计形成"):
                    self.assertNotIn(gone, line)


class TheAdaptedVersionIsWrittenByTheScript(AdaptCase):
    """`--mark-adapted` 核入口/知识/独审与对接后最后写 `devops/knowledge/manifest.yaml` 游标。"""

    def mark(self) -> subprocess.CompletedProcess:
        return self.adapt("--mark-adapted")

    def test_it_writes_the_package_version_and_the_check_still_passes(self) -> None:
        self.set_biz_cursor("1.9.6")
        self.commit("adapted_for 1.9.6")
        self.write_review()
        proc = self.mark()
        self.assertEqual(0, proc.returncode, self.out(proc))
        doc = yaml.safe_load(self.biz_manifest.read_text(encoding="utf-8"))
        self.assertEqual(PKG_VERSION, str(doc.get("adapted_for")))
        self.assertTrue(str(doc.get("reviewed_knowledge_digest", "")).startswith("sha256:"))
        self.assertEqual(0, self.adapt("--check").returncode, self.out(self.adapt("--check")))

    def test_knowledge_due_for_adaptation_needs_matching_independent_evidence(self) -> None:
        self.set_biz_cursor("1.9.2")
        self.commit("adapted_for 1.9.2")
        before = self.biz_manifest.read_text(encoding="utf-8")
        cases = {
            "缺审": (None, "missing"),
            "过期": ({"digest": "sha256:0000000000000000"}, "stale"),
            "漏一份": ({"skip": 1}, "incomplete"),
            "判 FAIL": ({"verdict": "FAIL"}, "incomplete"),
            "未知": ({"verdict": "UNKNOWN"}, "incomplete"),
            "非法值": ({"verdict": "OK"}, "incomplete"),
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
        self.write_review()
        self.assertEqual(0, self.mark().returncode)
        fact = next((self.knowledge / "facts").glob("*.md"))
        fact.write_text(fact.read_text(encoding="utf-8") + "\n补一句。\n", encoding="utf-8")
        self.assertEqual(
            "stale",
            json.loads(self.adapt("--status").stdout)["knowledge"]["review"]["status"],
            "知识改过之后旧结论还盖着新内容",
        )

    def test_it_stops_when_the_knowledge_does_not_load(self) -> None:
        self.write_review()
        fact = next((self.knowledge / "facts").glob("*.md"))
        fact.write_text(fact.read_text(encoding="utf-8").replace("\nform:", "\nshape:", 1), encoding="utf-8")
        self.commit("有一份知识没写 form")
        before = self.biz_manifest.read_text(encoding="utf-8")
        proc = self.mark()
        self.assertEqual(2, proc.returncode, self.out(proc))
        self.assertIn(fact.name, self.out(proc))
        self.assertEqual(before, self.biz_manifest.read_text(encoding="utf-8"))


class ThePackageKeepsItsOwnDirectoriesStraight(AdaptCase):
    """`base/skills/story/scripts/` 下只有 `core/`，不含任何替身 adapters 或游离脚本。"""

    def test_the_package_scripts_dir_has_only_core(self) -> None:
        at = DEV_BASE / "skills" / "story" / "scripts"
        dirs = sorted(p.name for p in at.iterdir() if p.is_dir() and p.name != "__pycache__")
        self.assertEqual(["core"], dirs)
        files = sorted(p.name for p in at.iterdir() if p.is_file())
        self.assertEqual([], files, "base/skills/story/scripts/ 根下多了文件")

    def test_a_stray_file_in_base_scripts_is_named(self) -> None:
        (self.base / "skills" / "story" / "scripts" / "loose.mjs").write_text("export const x = 1;\n", encoding="utf-8")
        proc = self.adapt("--check")
        self.assertEqual(1, proc.returncode, "base scripts 根下有游离脚本却判通过了")
        self.assertIn("loose.mjs", self.out(proc))


class TheUsageRecordIsSetUpByApply(AdaptCase):
    """adapt 给业务仓建立可入库的 `doc/usage.json`：缺了建空表，在了逐字节保留，检查只读，坏了不覆盖。"""

    EMPTY = {"schema": 1, "requirements": {}}
    REAL = (
        '{"schema":1,"requirements":{"AR1-20261021T080102.123Z":{"ext":"1.9.9","fw":null,'
        '"agent":null,"model":null,"steps":{"story":{"spent":1656}}}}}'
    )

    def setUp(self) -> None:  # noqa: D102
        super().setUp()
        self.record = self.target / "doc" / "usage.json"

    def without_record(self, message: str = "还没有使用记录") -> None:
        self.record.unlink()
        self.commit(message)

    def doc_listing(self) -> list[str]:
        return sorted(p.name for p in (self.target / "doc").iterdir())

    def assert_set_up(self, proc: subprocess.CompletedProcess) -> None:
        self.assertEqual(0, proc.returncode, self.out(proc))
        self.assertEqual(self.EMPTY, json.loads(self.record.read_text(encoding="utf-8")))
        self.assertIn("已建立使用记录 doc/usage.json", proc.stdout)
        self.git("add", "doc/usage.json")
        self.assertIn("A  doc/usage.json", self.git("status", "--porcelain", "doc/usage.json").stdout)
        self.assertEqual(0, self.adapt("--check").returncode, self.out(self.adapt("--check")))

    def test_missing_record_is_created_by_apply(self) -> None:
        self.without_record("空仓缺使用记录")
        self.assert_set_up(self.adapt("--apply"))

    def test_an_existing_record_is_kept_byte_for_byte(self) -> None:
        for text in ('{\n  "schema": 1,\n  "requirements": {}\n}\n', self.REAL):
            with self.subTest(text=text[:20]):
                self.record.write_text(text, encoding="utf-8")
                proc = self.adapt("--apply")
                self.assertEqual(0, proc.returncode, self.out(proc))
                self.assertIn("已在且合法，保留未动", proc.stdout)
                self.assertEqual(text, self.record.read_text(encoding="utf-8"))

    def test_status_and_check_only_read(self) -> None:
        self.without_record()
        before = self.doc_listing()
        check = self.adapt("--check")
        self.assertEqual(1, check.returncode, self.out(check))
        self.assertIn("doc/usage.json", self.out(check))
        self.adapt("--status")
        self.assertEqual(before, self.doc_listing(), "检查命令建了文件、锁或临时文件")

    def test_a_bad_record_stops_apply_before_anything_is_written(self) -> None:
        for name, text in {
            "坏 JSON": "{ 坏了",
            "冲突标记": '<<<<<<< HEAD\n{"schema": 1}\n=======\n{}\n>>>>>>> b\n',
            "旧 schema": '{"schema": 0, "requirements": {}}',
        }.items():
            with self.subTest(name):
                self.record.write_text(text, encoding="utf-8")
                self.commit(name)
                proc = self.adapt("--apply")
                self.assertEqual(1, proc.returncode, self.out(proc))
                self.assertIn("没有建立", self.out(proc))
                self.assertEqual(text, self.record.read_text(encoding="utf-8"))

    def test_an_ignored_record_is_not_called_a_finished_adaptation(self) -> None:
        self.without_record()
        exclude = self.target / ".git" / "info" / "exclude"
        exclude.write_text(exclude.read_text(encoding="utf-8") + "\n/doc/usage.json\n", encoding="utf-8")
        proc = self.adapt("--apply")
        self.assertEqual(1, proc.returncode, self.out(proc))
        self.assertIn("仍被", proc.stdout)
        self.assertIn("未解决前适配不算完成", proc.stdout)

    def test_a_record_that_cannot_be_written_gives_the_one_repair(self) -> None:
        shell = _pick_runnable_shell()
        env = dict(os.environ)
        if shell == "powershell":
            env.pop("SHELL", None)
        else:
            env.setdefault("SHELL", "/bin/bash")
        self.without_record()
        lock = self.target / "doc" / "usage.json.lock"
        lock.mkdir()
        proc = self.adapt("--apply", env=env)
        self.assertEqual(1, proc.returncode, self.out(proc))
        self.assertIn("没有建立", proc.stdout)
        self.assertFalse(self.record.exists())
        lock.rmdir()
        line = repair_line(proc.stdout)
        done = run_in_shell(line, cwd=PKG_ROOT, shell=shell)
        self.assertEqual(0, done.returncode, done.stdout + done.stderr)
        self.assertEqual(self.EMPTY, json.loads(self.record.read_text(encoding="utf-8")))
        self.assertEqual(0, self.adapt("--check", env=env).returncode, self.out(self.adapt("--check", env=env)))


def repair_line(stdout: str) -> str:
    """apply 输出里那一行补建命令：提示句的下一行，原样取出。"""
    lines = stdout.splitlines()
    at = next(i for i, l in enumerate(lines) if "只补这一份" in l)
    return lines[at + 1].strip()


def _shell_works(shell: str) -> bool:
    if shutil.which(shell) is None:
        return False
    probe = ["powershell", "-NoProfile", "-Command", "exit 0"] if shell == "powershell" else ["bash", "-c", "true"]
    try:
        return subprocess.run(probe, capture_output=True, timeout=15).returncode == 0
    except OSError:
        return False


def _pick_runnable_shell() -> str:
    if os.environ.get("SHELL") and _shell_works("bash"):
        return "bash"
    if _shell_works("powershell"):
        return "powershell"
    if _shell_works("bash"):
        return "bash"
    return "powershell" if os.name == "nt" else "bash"


def run_in_shell(line: str, *, cwd: Path, shell: str | None = None) -> subprocess.CompletedProcess:
    """按命令打印时所针对的宿主 shell 原样执行，不拆参数。"""
    shell = shell or _pick_runnable_shell()
    argv = ["powershell", "-NoProfile", "-Command", line] if shell == "powershell" else ["bash", "-c", line]
    return subprocess.run(argv, cwd=str(cwd), capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)


class TheRepairLineRunsAsPrinted(unittest.TestCase):
    """补建那一行在两种宿主 shell 下原样可跑：目标根带单引号、空格与中文，扩展目录自定义且带空格，从别的目录执行。"""

    def setUp(self) -> None:  # noqa: D102
        for tool in ("node", "git"):
            if shutil.which(tool) is None:
                self.skipTest(f"环境里没有 {tool}")
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)

    def make_target(self, name: str) -> Path:
        target = Path(self._tmp.name) / name
        target.mkdir(parents=True)
        link_framework(target)
        config = json.loads((target / "framework.config.json").read_text(encoding="utf-8"))
        config.setdefault("paths", {})["extension_dir"] = "doc/my ext"
        (target / "framework.config.json").write_text(json.dumps(config, ensure_ascii=False), encoding="utf-8")
        res = publish_to_demo.install_extension(DEV_SOURCE, target)
        self.assertEqual("installed", res.status, res.problems or res.failed)
        ad = target / "doc" / "my ext" / "devops" / "adapters" / "scripts"
        ad.mkdir(parents=True, exist_ok=True)
        for f in ("story.js", "token.js"):
            (ad / f).write_text(f"// real {f}\nmodule.exports = {{}};\n", encoding="utf-8")
        git_init_excluding_framework(target)
        for args in (["add", "-A"], ["-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "base"]):
            subprocess.run(["git", "-C", str(target), *args], capture_output=True)
        (target / "doc").mkdir(exist_ok=True)
        (target / "doc" / "usage.json.lock").mkdir()
        return target

    def adapt(self, target: Path, mode: str, env: dict) -> subprocess.CompletedProcess:
        scan = target / "doc" / "my ext" / "devops" / "base" / "skills" / "story-adaptation" / "scripts" / "adapt-scan.mjs"
        return subprocess.run(
            ["node", str(scan), mode],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300, env=env,
        )

    def check_shell(self, shell: str) -> None:
        if not _shell_works(shell):
            self.skipTest(f"环境里没有可用的 {shell}")
        env = dict(os.environ)
        if shell == "powershell":
            env.pop("SHELL", None)
        else:
            env["SHELL"] = "/bin/bash"
        target = self.make_target(f"O'Brien 目标 {shell}")
        proc = self.adapt(target, "--apply", env)
        self.assertEqual(1, proc.returncode, proc.stdout + proc.stderr)
        (target / "doc" / "usage.json.lock").rmdir()
        line = repair_line(proc.stdout)
        self.assertIn("python -B", line)
        done = run_in_shell(line, cwd=REPO, shell=shell)
        self.assertEqual(0, done.returncode, f"{line}\n{done.stdout}{done.stderr}")
        record = target / "doc" / "usage.json"
        self.assertEqual({"schema": 1, "requirements": {}}, json.loads(record.read_text(encoding="utf-8")))
        ext = target / "doc" / "my ext"
        self.assertTrue((ext / "manifest.yaml").is_file(), "扩展没装到自定义目录")
        self.assertEqual([], [p for p in ext.rglob("__pycache__")], "补建命令在机制目录里留了字节码")
        check = self.adapt(target, "--check", env)
        self.assertEqual(0, check.returncode, check.stdout + check.stderr)

    def test_powershell(self) -> None:
        self.check_shell("powershell")

    def test_posix_shell(self) -> None:
        self.check_shell("bash")


class S09FeedbackThinEntry(unittest.TestCase):
    """S09/S23 `/story feedback` 路由、demo 模拟反馈隔离、多行保真与目录联接逃逸拦截。"""

    def test_s09_feedback_route_and_isolated_demo_mock_boundaries(self) -> None:
        story_skill = (DEV_BASE / "skills" / "story" / "SKILL.md").read_text(encoding="utf-8")
        for needle in (
            "/story feedback [问题描述]",
            "这是使用 Framework 或 Story Extension 的问题反馈。当前环境有反馈 Skill 就按其说明办理，实际接收结果由它返回；未配置则提示并结束。",
            "<ext>/devops/adapters/skills/feedback/SKILL.md",
            "当前环境未配置问题反馈服务",
        ):
            self.assertIn(needle, story_skill)
        mock_skill = REPO / "demo" / "doc" / "extensions" / "devops" / "adapters" / "skills" / "feedback" / "SKILL.md"
        mock_js = mock_skill.parent / "record-mock.mjs"
        self.assertTrue(mock_skill.is_file() and mock_js.is_file())
        self.assertIn("模拟反馈（未外发）", mock_skill.read_text(encoding="utf-8"))

        with tempfile.TemporaryDirectory() as tmp:
            troot = Path(tmp)
            saved_paths = []
            for cid in ("case-a", "case-b"):
                cdir = troot / cid
                (cdir / ".tool-output").mkdir(parents=True)
                env = {k: v for k, v in os.environ.items() if k not in ("TMP", "TEMP", "TMPDIR")}
                env["TMP"] = str(cdir / ".tool-output")
                env["TEMP"] = str(cdir / ".tool-output")
                r = subprocess.run(
                    ["node", str(mock_js), "--text", "同一个使用问题原话"],
                    cwd=str(cdir), env=env, capture_output=True, text=True, encoding="utf-8", timeout=30,
                )
                self.assertEqual(0, r.returncode, r.stdout + r.stderr)
                data = json.loads(r.stdout.strip())
                self.assertEqual("模拟反馈（未外发）", data["label"])
                self.assertEqual("同一个使用问题原话", data["message"])
                self.assertFalse(data["sent"])
                p = Path(data["saved_to"])
                self.assertTrue(p.is_file() and p.is_relative_to(cdir / ".tool-output" / "story-feedback-mock"))
                saved_paths.append(p)
            self.assertNotEqual(saved_paths[0], saved_paths[1])

            c_out = troot / "case-out"
            (c_out / ".tool-output").mkdir(parents=True)
            outside = troot / "outside-tmp"
            outside.mkdir()
            env_bad = {k: v for k, v in os.environ.items() if k not in ("TMP", "TEMP", "TMPDIR")}
            env_bad["TMP"] = str(outside)
            env_bad["TEMP"] = str(outside)
            r_bad = subprocess.run(
                ["node", str(mock_js), "--text", "越界测试"],
                cwd=str(c_out), env=env_bad, capture_output=True, text=True, encoding="utf-8", timeout=30,
            )
            self.assertNotEqual(0, r_bad.returncode, r_bad.stdout + r_bad.stderr)
            self.assertFalse((outside / "story-feedback-mock").exists())

            c_fail = troot / "case-fail"
            (c_fail / ".tool-output").mkdir(parents=True)
            (c_fail / ".tool-output" / "story-feedback-mock").write_text("blocker", encoding="utf-8")
            env_f = {k: v for k, v in os.environ.items() if k not in ("TMP", "TEMP", "TMPDIR")}
            env_f["TMP"] = str(c_fail / ".tool-output")
            env_f["TEMP"] = str(c_fail / ".tool-output")
            r_f = subprocess.run(
                ["node", str(mock_js), "--text", "写失败测试"],
                cwd=str(c_fail), env=env_f, capture_output=True, text=True, encoding="utf-8", timeout=30,
            )
            self.assertNotEqual(0, r_f.returncode, r_f.stdout + r_f.stderr)
            self.assertEqual("", r_f.stdout.strip())

    def test_s23_feedback_preserves_verbatim_and_blocks_junction_escape(self) -> None:
        """S23：多行、引号与首尾空白逐字保真；纯空白拒写；经目录联接指向旁案一律失败且案外零写入。"""
        mock_js = REPO / "demo" / "doc" / "extensions" / "devops" / "adapters" / "skills" / "feedback" / "record-mock.mjs"
        raw_msg = '  首尾空白保留\n第二行含"双引号"与\'单引号\'  \n'
        with tempfile.TemporaryDirectory() as tmp:
            troot = Path(tmp)
            c1 = troot / "case-1"
            c2 = troot / "case-2"
            (c1 / ".tool-output").mkdir(parents=True)
            (c2 / ".tool-output").mkdir(parents=True)
            env = {k: v for k, v in os.environ.items() if k not in ("TMP", "TEMP", "TMPDIR")}
            env["TMP"] = str(c1 / ".tool-output")
            env["TEMP"] = str(c1 / ".tool-output")
            r_ok = subprocess.run(
                ["node", str(mock_js), "--text", raw_msg],
                cwd=str(c1), env=env, capture_output=True, text=True, encoding="utf-8", timeout=30,
            )
            self.assertEqual(0, r_ok.returncode, r_ok.stdout + r_ok.stderr)
            saved = json.loads(Path(json.loads(r_ok.stdout.strip())["saved_to"]).read_text(encoding="utf-8"))
            self.assertEqual(raw_msg, saved["message"])

            r_blank = subprocess.run(
                ["node", str(mock_js), "--text", "  \n\t  "],
                cwd=str(c1), env=env, capture_output=True, text=True, encoding="utf-8", timeout=30,
            )
            self.assertNotEqual(0, r_blank.returncode)
            self.assertEqual("", r_blank.stdout.strip())

            c3 = troot / "case-3"
            (c3 / ".tool-output").mkdir(parents=True)
            junc = c3 / ".tool-output" / "story-feedback-mock"
            if sys.platform == "win32":
                import _winapi

                _winapi.CreateJunction(str(c2 / ".tool-output"), str(junc))
            else:
                os.symlink(str(c2 / ".tool-output"), str(junc), target_is_directory=True)
            env3 = {**env, "TMP": str(c3 / ".tool-output"), "TEMP": str(c3 / ".tool-output")}
            r_esc = subprocess.run(
                ["node", str(mock_js), "--text", "联接逃逸测试"],
                cwd=str(c3), env=env3, capture_output=True, text=True, encoding="utf-8", timeout=30,
            )
            self.assertNotEqual(0, r_esc.returncode, r_esc.stdout + r_esc.stderr)
            self.assertEqual("", r_esc.stdout.strip())
            self.assertEqual([], list((c2 / ".tool-output").iterdir()), "经目录联接向旁案写入了文件")


if __name__ == "__main__":
    unittest.main()
