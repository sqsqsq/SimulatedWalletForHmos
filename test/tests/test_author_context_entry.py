# -*- coding: utf-8 -*-
"""作者起手内容有没有在**动笔之前**送到作者手上（A03/A05）。

宿主的作者事件只在装配 verifier ai-prompt 时消费，从不进入作者动笔前的上下文——
登记在那里，作者要到产物落盘之后才读得到。所以本扩展的作者要求由作者自己取：
原则页是 `doc/extensions/hooks/<动作>/author.md`，这一次的知识、承接的判断与缺口由知识任务命令给出。

所以这里测的不是「文件在不在」，是**通道**：

1. 蓝图设计与六个阶段各有自己那一份原则页，知识任务命令跑得出内容并指回原则页；
2. 参数缺席 / 真源读不到 → 明确失败、退出非零，**不降级成空**（静默的空和真正的空长得一样）；
3. 取法写在作者一定读得到的地方：流程的下一步文本、SKILL；每个阶段动笔前 Framework 按 phase_bindings 调知识 Skill；
4. 「读过了」有唯一机械留痕：原则页路径进了 `key_inputs_read` 才过既有门禁。
"""
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import yaml
from ext_workspace import link_harness_yaml, DEV_BASE, DEV_EXT, DEV_ROOT
from flow_steps import ensure_framework

REPO = Path(__file__).resolve().parents[2]
EXT = DEV_EXT
BASE = DEV_BASE
PLUGIN_MANIFEST = REPO / "extensions" / "devops" / "manifest.yaml"
RULES = BASE / "rules"
TASK_CLI = "doc/extensions/devops/base/hooks/shared/knowledge-task.mjs"
FLOW = BASE / "skills" / "story" / "scripts" / "core" / "story_flow.py"
PHASES = ("spec", "plan", "coding", "review", "ut", "testing")
# context-exploration 门禁只覆盖这五个；testing 没有，如实无留痕。
GATED_PHASES = ("spec", "plan", "coding", "review", "ut")


def workspace(case: unittest.TestCase | None = None) -> Path:
    """一份装了开发版 2.0 插件的工作区，带一个平铺维护 Feature `demo` 与业务知识清单。"""
    ws = Path(tempfile.mkdtemp())
    if case:
        case.addCleanup(shutil.rmtree, ws, True)
    devops = ws / "doc" / "extensions" / "devops"
    shutil.copytree(REPO / "extensions" / "devops", devops,
                    ignore=shutil.ignore_patterns("__pycache__", ".adapt*", "node_modules"))
    kdir = devops / "knowledge"
    kdir.mkdir(parents=True, exist_ok=True)
    (kdir / "facts").mkdir(parents=True, exist_ok=True)
    (kdir / "facts" / "sample.md").write_text(
        "---\nname: Sample\nkind: facts\nform: facets\napplies_when: 演示事实\n---\n\n## 面一\n\n演示内容。\n",
        encoding="utf-8",
    )
    (kdir / "manifest.yaml").write_text("entries:\n  - {path: facts/sample.md, enabled: true}\n", encoding="utf-8")
    link_harness_yaml(ws)
    (ws / "doc" / "features" / "demo").mkdir(parents=True)
    return ws


def task(ws: Path, *args: str) -> subprocess.CompletedProcess:
    return _node([TASK_CLI, "--project-root", str(ws), *args], ws)


def _node(args, cwd: Path) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["node", *args], cwd=str(cwd), capture_output=True, text=True,
        encoding="utf-8", stdin=subprocess.DEVNULL,
    )


class AuthorRequirementsAreReachable(unittest.TestCase):
    """蓝图设计与六个阶段的原则页在，知识任务命令出得来这一次的内容。"""

    @classmethod
    def setUpClass(cls) -> None:
        cls.ws = workspace()
        cls.task = task(cls.ws, "--feature", "demo", "--action", "spec", "--audience", "author")

    @classmethod
    def tearDownClass(cls) -> None:
        shutil.rmtree(cls.ws, True)

    def test_every_phase_has_its_own_principles_page(self):
        for phase in ("blueprint", *PHASES):
            with self.subTest(phase=phase):
                self.assertTrue((BASE / "hooks" / phase / "author.md").is_file(),
                                f"{phase} 没有原则页，作者动笔前无从取要求")

    def test_the_task_command_prints_this_round(self):
        proc = self.task
        self.assertEqual(0, proc.returncode, f"知识任务命令挂了：{proc.stderr[-600:]}")
        self.assertIn("demo", proc.stdout, "知识任务没带上本次 feature")
        self.assertIn("doc/extensions/devops/base/hooks/spec/author.md", proc.stdout,
                      "知识任务没指回原则页——那是 key_inputs_read 要逐字引用的坐标")

    def test_the_task_carries_its_six_blocks(self):
        """对象、知识原文、事实与决定、契约与义务、完成条件、缺口：一份不缺。"""
        for needle in ("当前动作与对象", "激活知识：索引与本动作的原文", "有效事实与决定", "当前契约与义务", "本次完成条件", "缺口与责任"):
            with self.subTest(needle=needle):
                self.assertIn(needle, self.task.stdout)


class ChannelFailuresAreLoud(unittest.TestCase):
    """参数缺席 / 真源读不到必须能分辨——它们的处置完全不同，都不许静默出空。"""

    def test_missing_object_is_refused_with_the_usage(self):
        proc = task(workspace(self), "--action", "spec", "--audience", "author")
        self.assertNotEqual(0, proc.returncode, "没给对象却当成功返回")
        self.assertIn("--feature", proc.stderr)
        self.assertEqual("", proc.stdout.strip(), "失败了还印出半份任务")

    def test_missing_knowledge_fails_loudly_instead_of_degrading_to_empty(self):
        """激活的知识文件读不到 → 明确失败，**不**降级成空。

        静默的空和真正的空长得一样；这条链路一旦静默失效，现场只表现为「作者又漏判了几条」。
        """
        ws = workspace(self)
        kdir = ws / "doc" / "extensions" / "devops" / "knowledge"
        manifest = yaml.safe_load((kdir / "manifest.yaml").read_text(encoding="utf-8"))
        first = next(e["path"] for e in manifest["entries"] if e.get("enabled"))
        (kdir / first).unlink()
        proc = task(ws, "--feature", "demo", "--action", "spec", "--audience", "author")
        self.assertNotEqual(0, proc.returncode, "知识读不到却照样返回成功")
        self.assertIn("知识", proc.stderr)
        self.assertEqual("", proc.stdout.strip())


class ThePointersAreWhereTheAuthorLooks(unittest.TestCase):
    """取法写在作者一定读得到的地方——文件在磁盘上不等于作者看见了。"""

    def test_the_flow_next_step_text_carries_the_knowledge_entry(self):
        """范围定了、进设计时，作者逐步跟的 `status` 下一步文本要带着设计前取知识的入口。"""
        ws = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, ws, True)
        ensure_framework(ws)
        feature_root = ws / "doc" / "features" / "demo"
        (feature_root / "AR" / "story-src").mkdir(parents=True)
        for mode in ("init", "round"):
            done = subprocess.run([sys.executable, str(FLOW), mode, "--feature", "demo", "--project-root", str(ws)],
                                  cwd=str(ws), capture_output=True, text=True, encoding="utf-8", stdin=subprocess.DEVNULL)
            self.assertEqual(0, done.returncode, done.stderr[-600:])
        # 材料已确认：定位写成后直接进设计
        path = feature_root / "AR" / "story-src" / "story-flow.json"
        contract = json.loads(path.read_text(encoding="utf-8"))
        contract["rounds"][-1].update(
            positioning={"scope_text": "本 AR 承载演示", "sr_related_ars": []})
        contract["rounds"][-1]["gates"] = [
            {"gate": "material_scope", "chosen": "confirm_scope", "outcome": "accepted",
             "by": "human", "ask_id": "m1", "reply": "2", "options": [{"key": "confirm_scope"}]}]
        path.write_text(json.dumps(contract, ensure_ascii=False), encoding="utf-8")

        proc = subprocess.run(
            [sys.executable, str(FLOW), "status", "--feature", "demo",
             "--project-root", str(ws)],
            cwd=str(ws), capture_output=True, text=True, encoding="utf-8",
            stdin=subprocess.DEVNULL,
        )
        self.assertEqual(0, proc.returncode, proc.stderr[-600:])
        action = json.loads(proc.stdout)["action"]
        self.assertIn("component-design", action)
        self.assertIn("story-knowledge", action, "流程的下一步文本没给设计前取知识的入口")

    def test_the_skill_carries_both_entries(self):
        text = (BASE / "skills" / "story" / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn("story-knowledge", text)
        self.assertIn("<ext>/devops/base/hooks/<阶段>/author.md", text)
        self.assertIn("sourceRel", text)
        self.assertIn("paths.extension_dir", text)

    def test_every_phase_binds_the_knowledge_skill_before_work(self):
        """每个阶段动笔前，2.0 插件清单经 feature.before_phase_work@1 绑定 story-knowledge。"""
        self.assertTrue((BASE / "skills" / "story-knowledge" / "SKILL.md").is_file())
        doc = yaml.safe_load(PLUGIN_MANIFEST.read_text(encoding="utf-8"))
        bindings = list((doc.get("bindings") or {}).values())
        for phase in PHASES:
            with self.subTest(phase=phase):
                hit = [b for b in bindings
                       if b.get("at") == "feature.before_phase_work@1"
                       and b.get("phase") == phase
                       and b.get("kind") == "knowledge"
                       and b.get("ref") == "base/skills/story-knowledge/SKILL.md"]
                self.assertTrue(hit, f"{phase} 未绑定 story-knowledge")


class TheEntryTextMatchesTheCurrentFlow(unittest.TestCase):
    """入口/help 写当前行为：蓝图唯一决定、读者直接交报告；已退场的评审载体不再出现在文案里。"""

    TEXT = (BASE / "skills" / "story" / "SKILL.md").read_text(encoding="utf-8")

    def test_the_retired_review_carrier_is_not_advertised(self):
        self.assertNotIn("评审载体", self.TEXT, "入口/help 还在把已退场的评审载体写成交付物")

    def test_the_chain_names_the_blueprint_decisions_and_the_reader_writer(self):
        self.assertIn("蓝图 gap/decision", self.TEXT, "入口没写业务决定的唯一登记处")
        self.assertIn("读者直接写报告", self.TEXT, "入口没写独立读者是本次报告的唯一写者")


class TheHostChannelIsNotUsed(unittest.TestCase):
    """作者要求不占宿主的作者事件，也不再引用已退场的框架入口。"""

    def test_manifest_registers_no_author_event(self):
        doc = yaml.safe_load(PLUGIN_MANIFEST.read_text(encoding="utf-8"))
        for bid, b in (doc.get("bindings") or {}).items():
            with self.subTest(binding=bid):
                self.assertNotIn("on_context_load", str(b.get("at", "")),
                                 "作者要求又登记回宿主的作者事件了——那里到不了动笔之前")

    def test_no_delivery_surface_points_at_the_retired_framework_entry(self):
        surfaces = [PLUGIN_MANIFEST, BASE / "skills" / "story" / "SKILL.md"]
        surfaces += [RULES / f"{p}-rules.overlay.yaml" for p in GATED_PHASES]
        for f in surfaces:
            with self.subTest(file=f.name):
                self.assertNotIn("author-context", f.read_text(encoding="utf-8"),
                                 "还指着已退场的框架入口")


class ReadingItLeavesExactlyOneTrace(unittest.TestCase):
    """「读过了」的唯一机械留痕：原则页路径片段进 `key_inputs_read`，适配默认及自定义 `paths.extension_dir`。"""

    def test_gated_phases_declare_the_principles_page_as_required_snippet(self):
        for phase in GATED_PHASES:
            with self.subTest(phase=phase):
                doc = yaml.safe_load((RULES / f"{phase}-rules.overlay.yaml").read_text(encoding="utf-8"))
                extra = (doc.get("exploration_thresholds") or {}).get("phase_input_snippets_extra") or []
                snippet = f"devops/base/hooks/{phase}/author.md"
                self.assertIn(snippet, extra)
                for ext_dir in ("doc/extensions", "project-extensions"):
                    self.assertIn(snippet, f"{ext_dir}/{snippet}".lower())

    def test_ungated_phase_declares_nothing(self):
        """testing 没有 context-exploration 门禁——如实不声明，不造一个假留痕。"""
        doc = yaml.safe_load((RULES / "testing-rules.overlay.yaml").read_text(encoding="utf-8"))
        self.assertIsNone(doc.get("exploration_thresholds"))

    def test_declared_snippet_is_a_file_that_exists(self):
        """声明的片段必须指向真实存在的原则页，否则门禁永远命中不了。"""
        for phase in GATED_PHASES:
            with self.subTest(phase=phase):
                doc = yaml.safe_load((RULES / f"{phase}-rules.overlay.yaml").read_text(encoding="utf-8"))
                declared = doc["exploration_thresholds"]["phase_input_snippets_extra"][0]
                self.assertTrue((REPO / "extensions" / declared).is_file(), f"extensions/{declared} 不存在")


class BothDefaultAndCustomExtensionRootsWork(unittest.TestCase):
    """S41 入口路径返修：默认根与非默认 `paths.extension_dir` 下，从真实宿主桥走通计时/init/status/update/archive/阶段规则。"""

    def _run_clean(self, cmd: list[str], cwd: Path) -> subprocess.CompletedProcess:
        import os
        env = {k: v for k, v in os.environ.items() if k != "NODE_OPTIONS"}
        return subprocess.run(cmd, cwd=str(cwd), capture_output=True, text=True,
                              encoding="utf-8", stdin=subprocess.DEVNULL, env=env)

    def test_bridge_flow_update_archive_and_overlay_on_default_and_custom_root(self):
        import re
        import publish_to_demo
        harness = REPO / "demo" / "framework" / "harness"
        reg_ts = str(harness / "node_modules" / "ts-node" / "register" / "transpile-only")
        ext_ts = str(harness / "scripts" / "extension.ts")
        for ext_dir in ("doc/extensions", "project-extensions"):
            with self.subTest(ext_dir=ext_dir), tempfile.TemporaryDirectory(prefix="s41-root-") as td:
                td_path = Path(td)
                vendor = td_path / "vendor" / "devops"
                publish_to_demo.pack_external_base(REPO / "extensions", vendor)
                repo = td_path / "consumer"
                repo.mkdir()
                for c in (["git", "init", "-q"], ["git", "config", "user.email", "t@e.c"],
                          ["git", "config", "user.name", "T"]):
                    self._run_clean(c, repo)
                (repo / "framework.config.json").write_text(json.dumps({
                    "schema_version": "2.0", "project_name": "S41RootProbe", "profile": "hmos-app", "workflow": "full",
                    "project_profile": {"name": "hmos-app"},
                    "materialized_adapters": ["opencode"],
                    "paths": {"extension_dir": ext_dir, "features_dir": "doc/features"},
                }, indent=2) + "\n", encoding="utf-8")
                self._run_clean(["git", "add", "framework.config.json"], repo)
                self._run_clean(["git", "commit", "-q", "-m", "init"], repo)
                link_harness_yaml(repo)

                r_inst = self._run_clean(["node", "-r", reg_ts, ext_ts, "install", "--project-root", str(repo),
                                          "--source", str(vendor)], harness)
                self.assertEqual(0, r_inst.returncode, r_inst.stdout + r_inst.stderr)

                bridge = repo / ".opencode" / "skill" / "story" / "SKILL.md"
                self.assertTrue(bridge.is_file(), f"{ext_dir}: 缺少原生 /story 桥")
                m = re.search(r'"sourceRel"\s*:\s*"([^"]+)"', bridge.read_text(encoding="utf-8"))
                self.assertIsNotNone(m, "桥未声明 sourceRel")
                source_rel = m.group(1)
                self.assertEqual(f"{ext_dir}/devops/base/skills/story/SKILL.md", source_rel)
                skill_file = repo / source_rel
                self.assertTrue(skill_file.is_file())
                core_dir = skill_file.parent / "scripts" / "core"

                # 1) 计时 → init → status 读回同一编号
                req = "FEAT-S41"
                r_use = self._run_clean([sys.executable, str(core_dir / "usage.py"), "--project-root", ".",
                                         "--feature", req, "--begin", "--step", "story"], repo)
                self.assertEqual(0, r_use.returncode, r_use.stdout + r_use.stderr)
                r_init = self._run_clean([sys.executable, str(core_dir / "story_flow.py"), "init",
                                          "--feature", req, "--project-root", "."], repo)
                self.assertEqual(0, r_init.returncode, r_init.stdout + r_init.stderr)
                r_st = self._run_clean([sys.executable, str(core_dir / "story_flow.py"), "status",
                                        "--feature", req, "--project-root", "."], repo)
                self.assertEqual(0, r_st.returncode, r_st.stdout + r_st.stderr)
                st_doc = json.loads(r_st.stdout)
                self.assertEqual(req, st_doc["reqNo"])

                # 2) update 与 archive 入口路径与参数（含 routing.py 导出路径不含硬编码 doc/extensions）
                r_upd = self._run_clean([sys.executable, str(core_dir / "story_flow.py"), "update",
                                         "--feature", req, "--action", "status", "--project-root", "."], repo)
                self.assertEqual(0, r_upd.returncode, r_upd.stdout + r_upd.stderr)
                upd_doc = json.loads(r_upd.stdout)
                self.assertEqual(str(repo.resolve()), str(Path(upd_doc["paths"]["project_root"]).resolve()))

                r_arch_help = self._run_clean(["node", str((core_dir / "story-build.mjs").relative_to(repo)),
                                               "archive", "--help"], repo)
                self.assertEqual(0, r_arch_help.returncode, r_arch_help.stdout + r_arch_help.stderr)
                self.assertIn(f"{ext_dir}/devops/base/skills/story/scripts/core/story-build.mjs", r_arch_help.stdout)
                self.assertIn("--mcp-token", r_arch_help.stdout)

                # routing.py register_command 导出实际路径
                r_cmd = self._run_clean([sys.executable, "-c",
                    f"import sys; from pathlib import Path; sys.path.insert(0, {json.dumps(str(core_dir))}); "
                    f"from flow import routing; print(routing.register_command(Path({json.dumps(str(repo / 'doc/features' / req))}), 'archived'))"], repo)
                self.assertEqual(0, r_cmd.returncode, r_cmd.stderr)
                self.assertIn(f"{ext_dir}/devops/base/skills/story/scripts/core/story_flow.py archived", r_cmd.stdout)

                # 3) 知识任务与原生阶段规则 overlay 对齐（非默认根下 snippet 同样命中 key_inputs_read）
                kdir = repo / ext_dir / "devops" / "knowledge"
                kdir.mkdir(parents=True, exist_ok=True)
                (kdir / "manifest.yaml").write_text("entries: []\n", encoding="utf-8")
                kt = repo / ext_dir / "devops" / "base" / "hooks" / "shared" / "knowledge-task.mjs"
                r_kt = self._run_clean(["node", str(kt), "--project-root", str(repo),
                                        "--feature", req, "--action", "spec", "--audience", "author"], repo)
                self.assertEqual(0, r_kt.returncode, r_kt.stdout + r_kt.stderr)
                expected_author = f"{ext_dir}/devops/base/hooks/spec/author.md"
                self.assertIn(expected_author, r_kt.stdout)

                overlay_check = self._run_clean(["node", "-r", reg_ts, "-e",
                    "const fs = require('fs'), path = require('path');"
                    "const { loadInstanceExtensions } = require('./extension-loader.ts');"
                    "const { loadResolvedProfile, loadPhaseRuleWithOverlays } = require('./profile-loader.ts');"
                    "const root = process.argv[1];"
                    "const fwRoot = path.resolve(process.cwd(), '..');"
                    "const cfg = JSON.parse(fs.readFileSync(path.join(root, 'framework.config.json'), 'utf8'));"
                    "const bundle = loadInstanceExtensions(root, cfg.paths?.extension_dir, { frameworkRoot: fwRoot });"
                    "const prof = loadResolvedProfile(root, cfg, fwRoot, bundle);"
                    "const rule = loadPhaseRuleWithOverlays('spec', {}, prof);"
                    "console.log(JSON.stringify(rule?.exploration_thresholds?.phase_input_snippets_extra ?? []));",
                    str(repo)], harness)
                self.assertEqual(0, overlay_check.returncode, overlay_check.stdout + overlay_check.stderr)
                snippets = json.loads(overlay_check.stdout)
                self.assertIn("devops/base/hooks/spec/author.md", snippets)
                self.assertTrue(all(s.lower() in expected_author.lower() for s in snippets if "author.md" in s))

    def test_space_containing_root_emitted_commands_are_shell_quoted_and_executable(self):
        """R3（S41）：含空格扩展根生成的完稿登记续行命令必须带 shell 引号，PowerShell 原样执行能直接抵达 story_flow.py。"""
        import os, re
        import publish_to_demo
        harness = REPO / "demo" / "framework" / "harness"
        reg_ts = str(harness / "node_modules" / "ts-node" / "register" / "transpile-only")
        ext_ts = str(harness / "scripts" / "extension.ts")
        ext_dir = "project addons"
        with tempfile.TemporaryDirectory(prefix="s41-space-") as td:
            td_path = Path(td)
            vendor = td_path / "vendor" / "devops"
            publish_to_demo.pack_external_base(REPO / "extensions", vendor)
            repo = td_path / "ws space"
            repo.mkdir()
            for c in (["git", "init", "-q"], ["git", "config", "user.email", "t@e.c"],
                      ["git", "config", "user.name", "T"]):
                self._run_clean(c, repo)
            (repo / "framework.config.json").write_text(json.dumps({
                "schema_version": "2.0", "project_name": "S41SpaceProbe", "profile": "hmos-app", "workflow": "full",
                "project_profile": {"name": "hmos-app"},
                "materialized_adapters": ["opencode"],
                "paths": {"extension_dir": ext_dir, "features_dir": "doc/features"},
            }, indent=2) + "\n", encoding="utf-8")
            self._run_clean(["git", "add", "framework.config.json"], repo)
            self._run_clean(["git", "commit", "-q", "-m", "init"], repo)
            link_harness_yaml(repo)
            r_inst = self._run_clean(["node", "-r", reg_ts, ext_ts, "install", "--project-root", str(repo),
                                      "--source", str(vendor)], harness)
            self.assertEqual(0, r_inst.returncode, r_inst.stdout + r_inst.stderr)

            core_dir = repo / ext_dir / "devops" / "base" / "skills" / "story" / "scripts" / "core"
            chap_uri = (core_dir / "story" / "chapter.mjs").resolve().as_uri()
            probe_js = (
                "import * as path from 'node:path';"
                "const { nextSteps } = await import(process.argv[1]);"
                "const root = process.argv[2], extDir = process.argv[3];"
                "const scriptPath = path.join(root, extDir, 'devops', 'base', 'skills', 'story', 'scripts', 'core', 'story-build.mjs');"
                "const feat = path.join(root, 'doc', 'features', 'LOCAL-SPACE');"
                "const ctx = { projectRoot: root, featureRoot: feat, srcDir: path.join(feat, 'AR', 'story-src'), "
                "storyPath: path.join(feat, 'AR', 'story.md'), templatePath: path.join(feat, 'AR', 'story-src', 'story-template.md'), "
                "scriptPath, args: { feature: 'LOCAL-SPACE' }, contract: { chapters: [] } };"
                "process.stdout.write(nextSteps(ctx, '## 背景\\n内容\\n', '「背景」已落盘', { plan: { problems: [], carry: [], skeletons: new Map() }, docs: [] }));"
            )
            r_emit = self._run_clean(["node", "--input-type=module", "-e", probe_js, chap_uri, str(repo), ext_dir], repo)
            self.assertEqual(0, r_emit.returncode, r_emit.stdout + r_emit.stderr)
            m = re.search(r"再跑 (python '[^']+' story --feature '[^']+' --project-root '[^']+')", r_emit.stdout)
            self.assertIsNotNone(m, f"未生成带 shell 引号的续行命令：\n{r_emit.stdout}")
            emitted_cmd = m.group(1)
            self.assertIn(f"'{ext_dir}/devops/base/skills/story/scripts/core/story_flow.py'", emitted_cmd)

            # 在 PowerShell（Windows）或 sh（POSIX）里原样执行该命令：Python 必须正确打开 story_flow.py 并返回结构化业务结果，不得拆断空格路径
            shell_cmd = ["powershell", "-NoProfile", "-Command", emitted_cmd] if os.name == "nt" else ["sh", "-c", emitted_cmd]
            r_exec = self._run_clean(shell_cmd, repo)
            combined = r_exec.stdout + r_exec.stderr
            self.assertNotIn("can't open file", combined, f"空格路径被 shell 拆断：{combined}")
            try:
                payload = json.loads(r_exec.stdout)
            except json.JSONDecodeError as exc:
                self.fail(f"原样命令未返回 story_flow.py 的 JSON 业务结果：{exc}\nstdout={r_exec.stdout!r}\nstderr={r_exec.stderr!r}")
            self.assertEqual("story", payload.get("mode"), combined)
            self.assertEqual("LOCAL-SPACE", payload.get("reqNo"), combined)
            self.assertTrue(payload.get("error"), f"隔离空夹具应返回缺失契约/轮次的业务提示：{payload}")
            # 静态核对 story-build.mjs 归档补登记命令同样使用 shellArg 包裹脚本路径与 feature
            sb_text = (core_dir / "story-build.mjs").read_text(encoding="utf-8")
            self.assertIn("python ${shellArg(relDisplay(ctx.projectRoot, flow))} archived --feature ${shellArg(feature)}", sb_text)


class ManifestKeepsOneSourceOfTruth(unittest.TestCase):
    def test_author_content_is_not_duplicated_anywhere(self):
        """一份真源：author 正文不许被复制进 Skill / AGENTS / 模板。

        判据取每份 author.md 的首个非空标题行——它被复制出去就会在别处出现。
        """
        for phase in PHASES:
            author = BASE / "hooks" / phase / "author.md"
            heading = next(l.strip() for l in author.read_text(encoding="utf-8").splitlines()
                           if l.strip().startswith("#"))
            hits = []
            for base_dir in (REPO / "extensions", REPO / "demo" / "framework"):
                for p in sorted(base_dir.rglob("*.md")):
                    if heading in p.read_text(encoding="utf-8", errors="replace"):
                        hits.append(p.relative_to(REPO).as_posix())
            for entry in (REPO / "demo" / "CLAUDE.md", REPO / "demo" / "AGENTS.md"):
                if entry.is_file() and heading in entry.read_text(encoding="utf-8", errors="replace"):
                    hits.append(entry.relative_to(REPO).as_posix())
            with self.subTest(phase=phase):
                self.assertEqual([f"extensions/devops/base/hooks/{phase}/author.md"], hits,
                                 f"{phase} 的作者内容出现了第二份：{hits}")


if __name__ == "__main__":
    unittest.main()
