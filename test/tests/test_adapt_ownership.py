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
import shared_state  # noqa: E402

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
                "doc/features/.usage-state.json*\n/doc/usage.json.lock\n/doc/.usage.json.*.tmp\n",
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


class TheTargetKeepsWhatIsItsOwn(AdaptCase):
    """`devops/adapters/` 与 `devops/knowledge/` 归目标，适配脚本碰都不碰。"""


    def test_dependencies_under_the_adapters_dir_are_free(self) -> None:
        """对接层脚本及其依赖闭包都归目标：`scripts/`、`package.json`、`node_modules/` 一律不碰。"""
        mine = "// 这个仓自己实现的\nmodule.exports = {};\n"
        scripts = self.adapters / "scripts"
        scripts.mkdir(parents=True, exist_ok=True)
        for name in ("story.js", "token.js"):
            (scripts / name).write_text(mine, encoding="utf-8")
        (self.adapters / "package.json").write_text(
            json.dumps({"name": "story-adapters", "dependencies": {"axios": "^1"}}),
            encoding="utf-8",
        )
        dep = self.adapters / "node_modules" / "axios" / "lib"
        dep.mkdir(parents=True)
        (dep / "axios.js").write_text("module.exports = {};\n", encoding="utf-8")
        (self.adapters / "pnpm-lock.yaml").write_text("lockfileVersion: 9\n", encoding="utf-8")
        self.commit("目标自己实现对接层及依赖")

        proc = self.adapt("--apply")
        self.assertEqual(0, proc.returncode, self.out(proc))
        for name in ("story.js", "token.js"):
            self.assertEqual(mine, (scripts / name).read_text(encoding="utf-8"), f"适配动了 {name}")
        self.assertTrue((dep / "axios.js").is_file(), "适配把对接层的依赖删了")
        check = self.adapt("--check")
        self.assertEqual(0, check.returncode, self.out(check))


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


    def test_broken_knowledge_and_unreadable_config_are_distinct_errors(self) -> None:
        orig_manifest = self.biz_manifest.read_bytes()
        doc = yaml.safe_load(orig_manifest.decode("utf-8"))
        doc["entries"].insert(0, {"path": "facts/gone.md", "enabled": True})
        self.biz_manifest.write_text(yaml.safe_dump(doc, allow_unicode=True, sort_keys=False), encoding="utf-8")
        code, got = self.status()
        self.assertEqual(1, code, got)
        self.assertEqual("FAIL", got["knowledge"]["status"])
        self.assertIn("facts/gone.md", "\n".join(got["knowledge"]["problems"]))

        self.biz_manifest.write_bytes(orig_manifest)
        (self.target / "framework.config.json").write_text("{坏了", encoding="utf-8")
        code2, got2 = self.status()
        self.assertEqual(2, code2, got2)
        self.assertEqual("config", got2["error"]["category"])
        self.assertIn("framework.config.json", got2["error"]["message"])

    def test_after_an_upgrade_the_items_follow_the_current_cursor(self) -> None:
        self.set_biz_cursor(None)
        code_none, got_none = self.status()
        self.assertEqual(0, code_none, got_none)
        self.assertIsNone(got_none["target"]["adapted_for"])
        self.assertEqual(set(change_versions(PKG_DEVOPS, "知识")),
                         {t.split("：", 1)[0] for t in got_none["items"]["知识"]})

        self.set_biz_cursor("1.9.6")
        code, got = self.status()
        self.assertEqual(0, code, got)
        self.assertEqual("1.9.6", got["target"]["adapted_for"])
        self.assertTrue(got["items"]["知识"], got["items"])
        self.assertNotIn("在途单", got["items"], "adapt 不处理旧需求，跟进里不该有在途单块")

        self.set_biz_cursor("2.0.3")
        code3, got3 = self.status()
        self.assertEqual(0, code3, got3)
        topics = got3["items"]["知识"]
        self.assertEqual(["2.0.4", "2.0.4", "2.0.5", "2.0.5", "2.0.5"], [t.split("：", 1)[0] for t in topics[:5]], topics)
        self.assertIn("工程能力", topics[0])
        self.assertIn("性能与资源引入", topics[1])
        for theme in ("蓝图唯一决定", "Story 评审回流", "原话与知识验收责任"):
            self.assertTrue(any(theme in t for t in topics[2:]), (theme, topics))
        adapter_versions = [i.split("：", 1)[0] for i in got3["items"]["对接层"]]
        self.assertIn("2.0.5", adapter_versions, got3["items"])
        self.assertTrue(any("review_out" in i for i in got3["items"]["对接层"]))
        self.assertNotIn("目标仓已采用", json.dumps(topics, ensure_ascii=False), "把待判断的主题写成了目标已采用")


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


class ThePackageKeepsItsOwnDirectoriesStraight(AdaptCase):
    """`base/skills/story/scripts/` 下只有 `core/`，不含任何替身 adapters 或游离脚本。"""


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

    def assert_set_up(self, proc: subprocess.CompletedProcess) -> None:
        self.assertEqual(0, proc.returncode, self.out(proc))
        self.assertEqual(self.EMPTY, json.loads(self.record.read_text(encoding="utf-8")))
        self.assertIn("已建立使用记录 doc/usage.json", proc.stdout)
        self.git("add", "doc/usage.json")
        self.assertIn("A  doc/usage.json", self.git("status", "--porcelain", "doc/usage.json").stdout)
        self.assertEqual(0, self.adapt("--check").returncode, self.out(self.adapt("--check")))

    def test_bad_or_ignored_record_stops_apply_before_writing(self) -> None:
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

        self.without_record()
        exclude = self.target / ".git" / "info" / "exclude"
        orig_exclude = exclude.read_text(encoding="utf-8")
        exclude.write_text(orig_exclude + "\n/doc/usage.json\n", encoding="utf-8")
        proc_ign = self.adapt("--apply")
        self.assertEqual(1, proc_ign.returncode, self.out(proc_ign))
        self.assertIn("仍被", proc_ign.stdout)
        self.assertIn("未解决前适配不算完成", proc_ign.stdout)
        exclude.write_text(orig_exclude, encoding="utf-8")

        # 缺失使用记录时由 --apply 建立空表并通过 --check
        self.without_record("空仓缺使用记录")
        self.assert_set_up(self.adapt("--apply"))


class S09FeedbackThinEntry(unittest.TestCase):
    """S09/S23 `/story feedback` demo 模拟反馈边界（不走真实外发）、多行保真与目录联接逃逸拦截。"""

    def test_s23_feedback_preserves_verbatim_and_blocks_junction_escape(self) -> None:
        """S09/S23：隔离 mock 不走真实外部、逐字保真多行/引号/首尾空白、拒纯空白、越界 TMP 与写阻塞，并拦目录联接逃逸。"""
        mock_skill = REPO / "demo" / "doc" / "extensions" / "devops" / "adapters" / "skills" / "feedback" / "SKILL.md"
        mock_js = mock_skill.parent / "record-mock.mjs"
        self.assertTrue(mock_skill.is_file() and mock_js.is_file())
        self.assertIn("模拟反馈（未外发）", mock_skill.read_text(encoding="utf-8"))

        raw_msg = '  首尾空白保留\n第二行含"双引号"与\'单引号\'  \n'
        with tempfile.TemporaryDirectory() as tmp:
            troot = Path(tmp)
            # 1) 同原话两次隔离写盘各自独立且均标 sent=False，不走真实外部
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

            # 2) TMP 指向工作区外或落盘路径被文件占住时均失败不写入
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

            # 3) 多行、引号与首尾空白逐字保真；纯空白拒写；经目录联接指向旁案一律失败且案外零写入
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


class S40ReadOnlyInstallCheckTests(AdaptCase):
    """S40：安装检查经原生纯只读 inspectInstanceExtensions，绝不触发 extension.ts 清理其他插件目录；配置错误显式失败。"""

    def test_s40_readonly_check_preserves_unlisted_plugin_and_enforces_native_config(self) -> None:
        target = self.target
        ext_root = target / "doc" / "extensions"
        # 1) 构造另一个已从根清单撤销、仍在受管 .gitignore 登记且目录尚在的插件，以及一个已有 CU 目录
        other_dir = ext_root / "other-plugin"
        other_dir.mkdir(parents=True)
        other_file = other_dir / "keep.txt"
        other_file.write_text("do-not-delete\n", encoding="utf-8")
        gi = ext_root / ".gitignore"
        gi_text = (
            "# BEGIN AgentMaison extension management\n"
            "/.manifest.lock*\n"
            "/.upgrades/\n"
            "# plugin: other-plugin\n"
            "/other-plugin/local.txt\n"
            "# END AgentMaison extension management\n"
        )
        gi.write_text(gi_text, encoding="utf-8")
        cu_dir = target / "doc" / "features" / "BP-ZERO" / "cu-keep"
        cu_dir.mkdir(parents=True)
        cu_file = cu_dir / "change-unit.yaml"
        cu_file.write_text("change_unit_id: cu-keep\n", encoding="utf-8")
        before = {
            "other": other_file.read_bytes(),
            "gi": gi.read_bytes(),
            "manifest": (ext_root / "manifest.yaml").read_bytes(),
            "cu": cu_file.read_bytes(),
        }

        # entries.mjs --action check、adapt-scan --status/--check 与 publish_to_demo 消费均零写盘，不删除 other-plugin
        chk = subprocess.run(
            ["node", str(self.entries_script), "--project-root", str(target), "--action", "check"],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120,
        )
        self.assertEqual(0, chk.returncode, chk.stdout + chk.stderr)
        self.assertEqual([], json.loads(chk.stdout)["problems"])
        st = self.adapt("--status")
        self.assertEqual(0, st.returncode, st.stdout + st.stderr)
        ck = self.adapt("--check")
        self.assertIn(ck.returncode, (0, 1), ck.stdout + ck.stderr)
        dry = publish_to_demo.install_extension(REPO / "extensions" / "devops", target, dry_run=True)
        self.assertEqual("planned", dry.status, dry.problems)
        self.assertTrue(other_dir.is_dir() and other_file.is_file(), "S40：只读检查误删了其他已卸插件目录")
        self.assertEqual(before["other"], other_file.read_bytes())
        self.assertEqual(before["gi"], gi.read_bytes())
        self.assertEqual(before["manifest"], (ext_root / "manifest.yaml").read_bytes())
        self.assertEqual(before["cu"], cu_file.read_bytes())

        # 2) 自定义合法扩展目录（paths.extension_dir）按原生有效配置解析，不硬编码 doc/extensions
        cfg = target / "framework.config.json"
        saved_cfg = cfg.read_bytes()
        self.addCleanup(cfg.write_bytes, saved_cfg)
        custom_ext = target / "custom" / "ext-root"
        shutil.copytree(ext_root, custom_ext)
        self.addCleanup(lambda: shutil.rmtree(target / "custom", ignore_errors=True))
        # 更新自定义目录下的宿主桥接指向（或仅验 manifest 解析与 extensionRoot 路由）
        cfg_data = json.loads(saved_cfg.decode("utf-8"))
        cfg_data.setdefault("paths", {})["extension_dir"] = "custom/ext-root"
        cfg.write_text(json.dumps(cfg_data, ensure_ascii=False, indent=2), encoding="utf-8")
        custom_entries = custom_ext / "devops" / "base" / "skills" / "story-adaptation" / "scripts" / "entries.mjs"
        custom_chk = subprocess.run(
            ["node", str(custom_entries), "--project-root", str(target), "--action", "check"],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120,
        )
        self.assertIn(custom_chk.returncode, (0, 1), custom_chk.stdout + custom_chk.stderr)
        self.assertTrue(custom_chk.stdout.strip().startswith("{"), custom_chk.stdout + custom_chk.stderr)
        self.assertTrue((custom_ext / "other-plugin" / "keep.txt").is_file(), "自定义扩展目录检查不得删除未列插件")
        self.assertTrue(other_file.is_file())

        # 3) 配置损坏时必须显式退出 2，不得静默回退默认 doc/extensions
        cfg.write_text("{ broken json", encoding="utf-8")
        bad = subprocess.run(
            ["node", str(self.entries_script), "--project-root", str(target), "--action", "check"],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120,
        )
        self.assertEqual(2, bad.returncode, bad.stdout + bad.stderr)
        self.assertTrue(other_file.is_file(), "配置异常路径不得产生写副作用")

        # 4) 缺失 framework.config.json 时按原生默认解析（零 CU 同样正常）
        cfg.unlink()
        shutil.rmtree(target / "doc" / "features" / "BP-ZERO")
        missing_cfg = subprocess.run(
            ["node", str(self.entries_script), "--project-root", str(target), "--action", "check"],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120,
        )
        self.assertEqual(0, missing_cfg.returncode, missing_cfg.stdout + missing_cfg.stderr)
        self.assertTrue(other_file.is_file())


if __name__ == "__main__":
    unittest.main()
