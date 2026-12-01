"""工作区装配与官方原生阶段核验链核对（2.0.7 S10：零本地 Framework 补丁）。

工作区模板与 demo 必须对齐固定官方 Framework 发布树（`local_patch: null`），带齐官方宿主技能桥
（`.opencode/skill/story/SKILL.md`、`.dsh/skills/story/SKILL.md`、`.agents/skills/story/SKILL.md`），
并确认五个已退场的旧本地阶段 verifier 文件及私有 `framework/agents/dsh/` 均已清理。

**这条测试不跑模型、不是 smoke**：只核固定输入装配、官方跨适配器阶段核验契约与两次空重建一致。
"""
from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = REPO_ROOT / "test" / "scripts"
#: 被测侧从它复制：宿主入口与正式发布件均以 demo 里的为准
DEMO = REPO_ROOT / "demo"
#: 宿主钩子配置：由 framework-init 物化进消费工程
HOOK_CONFIGS = (".claude/settings.json", ".cac/settings.json", ".codex/hooks.json", ".cursor/hooks.json")

#: 当前官方宿主作者入口链（阶段独核改由官方 harness-runner.ts --execute-verifier 承接）
CHAIN = (
    Path(".opencode/skill/story/SKILL.md"),
    Path(".dsh/skills/story/SKILL.md"),
    Path(".agents/skills/story/SKILL.md"),
)
DEMO_CHAIN = CHAIN

#: 2.0.7 S10 退场的五个旧本地阶段 verifier 物化文件
RETIRED_VERIFIERS = (
    Path(".opencode/agent/verifier.md"),
    Path(".dsh/framework-verifier.patch.yml"),
    Path(".claude/agents/verifier.md"),
    Path(".cac/agents/verifier.md"),
    Path(".codex/agents/verifier.toml"),
)
DSH_INTERACTIVE_PATCH = REPO_ROOT / "test" / "config" / "dsh-interactive.patch.yml"


def load_runner():
    """按路径加载驱动器——它不是包，直接 import 会因同名冲突取到别的模块。"""
    sys.path.insert(0, str(SCRIPTS))
    spec = importlib.util.spec_from_file_location(
        "run_multi_case_for_test", SCRIPTS / "run_multi_case.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def demo_state() -> tuple[str, str]:
    head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=str(DEMO), capture_output=True, text=True).stdout
    status = subprocess.run(["git", "status", "--porcelain", "-uall", "--", "."], cwd=str(DEMO),
                            capture_output=True, text=True, encoding="utf-8").stdout
    return head.strip(), status


def framework_blobs(cfg: dict, rels: list[str]) -> dict[str, bytes | None]:
    """固定发布提交里这些文件的原件，一次 `git cat-file --batch` 读完：逐个核对象类别与长度，提交里没有的为 None。"""
    request = "".join(f"{cfg['release_commit']}:{cfg['framework_path']}/{rel}\n" for rel in rels).encode("utf-8")
    proc = subprocess.run(["git", "cat-file", "--batch"], cwd=str(REPO_ROOT), input=request, capture_output=True, check=True)
    out, at = {}, 0
    data = proc.stdout
    for rel in rels:
        end = data.index(b"\n", at)
        header = data[at:end].decode("utf-8").split()
        at = end + 1
        if header[-1] == "missing":
            out[rel] = None
            continue
        kind, size = header[1], int(header[2])
        if kind != "blob":
            raise AssertionError(f"{rel} 在发布提交里是 {kind}，不是文件")
        out[rel] = data[at:at + size]
        if len(out[rel]) != size or data[at + size:at + size + 1] != b"\n":
            raise AssertionError(f"{rel} 的原件没读全（要 {size} 字节）")
        at += size + 1
    if at != len(data):
        raise AssertionError("git cat-file --batch 的输出多出了内容")
    return out


def framework_blob(cfg: dict, rel: str) -> bytes | None:
    return framework_blobs(cfg, [rel])[rel]


def framework_plus_patch(cfg: dict) -> dict[str, bytes]:
    """独立推算补丁涉及的文件；零本地补丁（local_patch=null）时返回空字典。"""
    if cfg.get("patch_path") is None:
        return {}
    rels = [line[len("+++ b/"):] for line in Path(cfg["patch_path"]).read_text(encoding="utf-8").splitlines()
            if line.startswith("+++ b/")]
    originals = framework_blobs(cfg, rels)
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "pkg"
        for rel in rels:
            body = originals[rel]
            if body is not None:
                (root / "framework" / rel).parent.mkdir(parents=True, exist_ok=True)
                (root / "framework" / rel).write_bytes(body)
        root.mkdir(parents=True, exist_ok=True)
        subprocess.run(["git", "-c", "core.autocrlf=false", "apply", "--directory=framework", str(cfg["patch_path"])],
                       cwd=str(root), check=True, capture_output=True,
                       env={**os.environ, "GIT_CEILING_DIRECTORIES": str(root.parent)})
        return {rel: (root / "framework" / rel).read_bytes() for rel in rels}


class AssembledFromTheFixedInputs:
    """一次装配的身份核对：被测 Framework、物化结果、开发源、demo 都按固定输入推算，不拿另一次装配互证。
    两个类各从空目录建一份 template，各自过这组核对，即两次重建结果一致。"""

    template: Path
    runner: object
    _tmp: tempfile.TemporaryDirectory

    #: 这一轮父进程已正式装配了一份（交回时 verify 准备）：读它，不再装第二份；第二次重建的那一类从不读它
    shared = False

    @classmethod
    def build(cls, label: str, use_shared: bool = False) -> None:
        cls.runner = load_runner()
        cls.cfg = cls.runner.load_framework_under_test()
        root, boundary = os.environ.get("STORY_TEST_ASSEMBLY_ROOT"), os.environ.get("STORY_TEST_ASSEMBLY_BOUNDARY")
        if use_shared and root and boundary:
            cls.shared = True
            cls.template, cls.suite_root = Path(root), Path(boundary).parent
            demo = json.loads((cls.suite_root / "assembly-demo.json").read_text(encoding="utf-8"))
            cls.demo_before, cls.demo_after = tuple(demo["before"]), tuple(demo["after"])
            return
        cls._tmp = tempfile.TemporaryDirectory()
        cls.suite_root = Path(cls._tmp.name) / "suite"
        cls.suite_root.mkdir(parents=True)
        cls.demo_before = demo_state()
        # suite-id 带进程号：模板落在共享的系统临时目录下，并行跑时几个 worker 会撞同一条路径
        cls.template, _ = cls.runner.create_workspace_template(cls.suite_root, f"{label}-{os.getpid()}")
        cls.demo_after = demo_state()

    @classmethod
    def tearDownClass(cls) -> None:
        if cls.shared:
            return                      # 共享的那一份归准备它的父进程清
        shutil.rmtree(cls.template.parent, ignore_errors=True)
        cls._tmp.cleanup()

    def test_the_template_carries_the_framework_under_test(self) -> None:
        """template 的 Framework 是未打补丁的固定官方发布树：发布清单、侧车与全量文件摘要逐字节一致。"""
        import hashlib
        manifest_bytes = framework_blob(self.cfg, "RELEASE-MANIFEST.json")
        sidecar_bytes = framework_blob(self.cfg, "RELEASE-MANIFEST.sha256")
        self.assertEqual(manifest_bytes, (self.template / "framework/RELEASE-MANIFEST.json").read_bytes())
        self.assertEqual(sidecar_bytes, (self.template / "framework/RELEASE-MANIFEST.sha256").read_bytes())
        expected = framework_plus_patch(self.cfg)
        self.assertEqual({}, expected, "S10 起应保持零本地 Framework 补丁")
        manifest = json.loads(manifest_bytes.decode("utf-8"))
        differ = [f["path"] for f in manifest["files"]
                  if hashlib.sha256((self.template / "framework" / f["path"]).read_bytes()).hexdigest() != f["sha256"]]
        self.assertEqual([], differ, "template 的 Framework 与被测官方发布件不是同一份")

    def test_retired_local_verifiers_and_private_dsh_adapter_are_absent(self) -> None:
        """五个旧本地阶段 verifier 文件与私有 framework/agents/dsh/ 均已从 template 退场。"""
        for rel in RETIRED_VERIFIERS:
            with self.subTest(retired=str(rel)):
                self.assertFalse((self.template / rel).exists(), f"template 仍残留已退场的旧文件 {rel}")
        self.assertFalse((self.template / "framework/agents/dsh").exists(), "template 仍残留私有 framework/agents/dsh/")
        self.assertTrue((self.template / "framework/agents/deepseek-harness/adapter.yaml").is_file())

    def test_the_dev_source_is_installed_byte_for_byte(self) -> None:
        """template 消费已提交的 demo 候选：与 demo/doc/extensions 按文本 LF 归一化 / 二进制逐字节同源一致，
        base（剔除已清理 examples/）与开发源同源，保留已适配游标 adapted_for 与清理后的 examples 状态，
        boundary 分开记录发行包与已安装态身份。"""
        import yaml
        publish = self.runner.publish_to_demo
        demo_ext = DEMO / "doc/extensions"
        tpl_ext = self.template / "doc/extensions"
        demo_files = sorted(r for r in publish.enumerate_source(demo_ext) if not r.startswith(("devops/.adapt/", ".adapt/")))
        tpl_files = sorted(r for r in publish.enumerate_source(tpl_ext) if not r.startswith(("devops/.adapt/", ".adapt/")))
        self.assertEqual(demo_files, tpl_files)
        for rel in demo_files:
            with self.subTest(demo_vs_template=rel):
                self.assertTrue(self.runner._files_equal_text_lf_or_binary(demo_ext / rel, tpl_ext / rel))
        dev_base = self.runner.DEV_SOURCE / "devops" / "base"
        tpl_base = tpl_ext / "devops" / "base"
        self.assertTrue(tpl_base.is_dir(), "正式 2.0 模板必须使用 devops/base，不得回退旧 base/")
        self.assertFalse((tpl_ext / "base").exists(), "正式 2.0 模板不得残留旧外层 base/")
        self.assertFalse((tpl_ext / "adaptation.yaml").exists(), "正式 2.0 模板不得残留旧 adaptation.yaml")
        self.assertFalse((tpl_ext / "devops" / "adaptation.yaml").exists(), "S40 后正式模板不得残留 devops/adaptation.yaml")
        self.assertFalse((tpl_ext / "devops" / "knowledge-review.md").exists(), "S40 后正式模板不得跟踪 devops/knowledge-review.md")
        dev_non_examples = sorted(r for r in publish.enumerate_source(dev_base)
                                  if not (r == "examples" or r.startswith("examples/")))
        self.assertEqual(dev_non_examples, sorted(publish.enumerate_source(tpl_base)))
        for rel in dev_non_examples:
            with self.subTest(dev_base=rel):
                self.assertTrue(self.runner._files_equal_text_lf_or_binary(dev_base / rel, tpl_base / rel))
        self.assertFalse((tpl_base / "examples").exists(), "template 残留已退出的 base/examples/")
        self.assertFalse((tpl_base / ".gitignore").exists(), "template 残留已退出的 base/.gitignore")
        pkg_manifest = tpl_ext / "devops" / "manifest.yaml"
        self.assertTrue(pkg_manifest.is_file(), "正式 2.0 模板必须包含 devops/manifest.yaml")
        self.assertTrue(self.runner._files_equal_text_lf_or_binary(self.runner.DEV_SOURCE / "devops" / "manifest.yaml", pkg_manifest))
        biz_manifest = tpl_ext / "devops" / "knowledge" / "manifest.yaml"
        self.assertTrue(biz_manifest.is_file(), "S40 正式模板必须包含 devops/knowledge/manifest.yaml")
        pkg_ver = str(yaml.safe_load(pkg_manifest.read_text(encoding="utf-8"))["version"])
        biz_doc = yaml.safe_load(biz_manifest.read_text(encoding="utf-8"))
        self.assertEqual(pkg_ver, biz_doc.get("adapted_for"), "template 丢失了已适配游标 adapted_for")
        self.assertRegex(str(biz_doc.get("reviewed_knowledge_digest") or ""), r"^sha256:[a-f0-9]{16}$")
        boundary = json.loads((self.suite_root / "workspace-boundary.json").read_text(encoding="utf-8"))
        ident = boundary["identity"]
        self.assertEqual(ident["demo_installed"]["digest"], ident["template_extension"]["digest"])
        self.assertNotEqual(ident["distribution_package"]["digest"], ident["template_extension"]["digest"],
                            "发行包身份（纯 base/）与已安装态身份（含 knowledge/adapters/manifest/adaptation）应分开记录")

    def test_the_assembly_leaves_demo_untouched_and_records_its_inputs(self) -> None:
        self.assertEqual(self.demo_before, self.demo_after, "装配前后 demo 的提交或工作区变了")
        record = json.loads((self.suite_root / "workspace-boundary.json").read_text(encoding="utf-8"))["framework"]
        for key in ("release_commit", "tree_oid", "local_patch"):
            with self.subTest(key):
                self.assertEqual(self.cfg[key], record[key])
        self.assertIsNone(record["local_patch"])
        self.assertEqual("none", record["local_patch_sha256"])
        self.assertEqual(self.cfg["patch_sha256"], record["local_patch_sha256"])
        self.assertEqual([], record["patched_files"])
        self.assertEqual({}, record["subagents"])
        self.assertIn("deepseek-harness", record["materialized_adapters"])
        self.assertNotIn("dsh", record["materialized_adapters"])


class ASecondEmptyDirectoryRebuildsTheSameCombination(AssembledFromTheFixedInputs, unittest.TestCase):
    """第二次从空目录经同一入口重建：身份核对与第一次相同，不复用第一次的任何产物。"""

    @classmethod
    def setUpClass(cls) -> None:
        cls.build("assembly-rebuild-test")


class TheWorkspaceCarriesTheVerifierChain(AssembledFromTheFixedInputs, unittest.TestCase):
    """模板一个类建一次：它是只读夹具，而建一次要复制一份带依赖的完整工程。"""

    @classmethod
    def setUpClass(cls) -> None:
        cls.build("verifier-chain-test", use_shared=True)

    def test_the_repo_has_the_chain_materialised(self) -> None:
        """先看 demo：官方宿主桥在位且旧本地阶段 verifier 已清。"""
        for rel in DEMO_CHAIN:
            with self.subTest(file=str(rel)):
                self.assertTrue((DEMO / rel).is_file(), f"demo 里没有 {rel}")
        for rel in RETIRED_VERIFIERS:
            with self.subTest(retired=str(rel)):
                self.assertFalse((DEMO / rel).exists(), f"demo 仍残留已退场的旧文件 {rel}")

    def test_the_chain_is_not_git_ignored(self) -> None:
        """宿主技能桥不能被 git 忽略，否则换机 clone 后缺失。"""
        for rel in DEMO_CHAIN:
            with self.subTest(file=str(rel)):
                proc = subprocess.run(
                    ["git", "check-ignore", "-q", str(rel)],
                    cwd=str(DEMO), capture_output=True, text=True)
                self.assertNotEqual(0, proc.returncode,
                                    f"{rel} 被 git 忽略了——它是随仓交付的协议件")

    def test_the_workspace_template_carries_the_chain(self) -> None:
        """三个官方宿主入口桥都要在模板里。"""
        for rel in CHAIN:
            with self.subTest(file=str(rel)):
                self.assertTrue((self.template / rel).is_file(),
                                f"工作区模板里没有 {rel}——被测侧缺少宿主作者入口")

    def test_dependencies_ride_along_so_nothing_needs_installing(self) -> None:
        """依赖跟着进工作区（用户 2026-09-04 裁定）——工作区就是一个能直接跑的工程。"""
        if not (DEMO / "framework" / "harness" / "node_modules").is_dir():
            self.skipTest("本仓还没装 harness 依赖，无从判断它带没带过来")
        self.assertTrue((self.template / "framework" / "harness" / "node_modules").is_dir(),
                        "harness 依赖没进工作区——被测模型又要现装一遍")

    def test_official_deepseek_harness_and_dsh_interactive_patch_keep_narrow_boundary(self) -> None:
        """DSH 使用官方 deepseek-harness adapter；测试域 patch 仅禁用 tool-goal，不含旧审查员 preset。"""
        import yaml
        adapter = yaml.safe_load((self.template / "framework/agents/deepseek-harness/adapter.yaml").read_text(encoding="utf-8"))
        self.assertEqual("deepseek-harness", adapter["adapter_name"])
        self.assertEqual(".dsh/skills", adapter["skill_bridge"]["target_dir"])
        self.assertNotIn("verifier_subagent", adapter)
        config = json.loads((self.template / "framework.config.json").read_text(encoding="utf-8"))
        self.assertIn("deepseek-harness", config["materialized_adapters"])
        self.assertNotIn("dsh", config["materialized_adapters"])
        self.assertEqual([], (config.get("integrity") or {}).get("drift_allowlist", []))
        self.assertTrue(DSH_INTERACTIVE_PATCH.is_file(), "缺少测试域 DSH interactive 单项补丁")
        patch_text = DSH_INTERACTIVE_PATCH.read_text(encoding="utf-8")
        patch_rows = yaml.safe_load(patch_text)
        self.assertEqual([{"id": "tool-goal", "disabled": True}], patch_rows)
        for forbidden in ("maison-verifier", "agent-preset-registry", "preset-standard", "toolName: verifier"):
            self.assertNotIn(forbidden, patch_text)

    def test_official_native_stage_verifier_resolves_plan_eligibility_and_evidence_binding(self) -> None:
        """用正式未打补丁发布件核请求资格、正常跳过与证据绑定/失配拒收（不启动模型）。"""
        probe = """
        const [access, root] = process.argv.slice(1);
        const { loadNative } = await import(access);
        const native = loadNative(root);
        const planMod = native.module('scripts/utils/verifier-plan.ts');
        const evMod = native.module('scripts/utils/verifier-evidence.ts');

        const enabledPlan = planMod.resolveVerifierPlan({
          phase: 'spec', track: 'full', runtimeMode: 'interactive',
          policy: { verifier: 'required' }, workflowVerifierPrompt: 'prompts/verify-spec.md',
        });
        const skippedPlan = planMod.resolveVerifierPlan({
          phase: 'plan', track: 'balanced', runtimeMode: 'interactive',
          policy: { verifier: 'off' }, workflowVerifierPrompt: 'prompts/verify-plan.md',
        });
        const normalReq = planMod.canProduceVerifierRequest({
          planMode: enabledPlan.mode, phase: 'spec', scriptVerdict: 'PASS',
          checks: [], reportValidity: 'PASS', hasBlockedCapability: false,
        });
        const skippedReq = planMod.canProduceVerifierRequest({
          planMode: skippedPlan.mode, phase: 'plan', scriptVerdict: 'PASS',
          checks: [], reportValidity: 'PASS', hasBlockedCapability: false,
        });

        const subj = 'a'.repeat(64);
        const other = 'b'.repeat(64);
        const mkReport = (s, v, b) => [
          '# Verifier Report',
          '',
          '<!-- maison-verifier-result:v1 -->',
          `verifier_subject_id: ${s}`,
          `verdict: ${v}`,
          `blocker_count: ${b}`,
          '<!-- /maison-verifier-result:v1 -->',
        ].join('\\n');
        const okEv = evMod.parseVerifierEvidenceText({
          feature: 'f1', phase: 'spec', currentSubject: subj,
          text: mkReport(subj, 'PASS', 0), mdAbs: '/tmp/r.md', mdRel: 'r.md',
        });
        const mismatchEv = evMod.parseVerifierEvidenceText({
          feature: 'f1', phase: 'spec', currentSubject: subj,
          text: mkReport(other, 'PASS', 0), mdAbs: '/tmp/r.md', mdRel: 'r.md',
        });
        const inconsistentEv = evMod.parseVerifierEvidenceText({
          feature: 'f1', phase: 'spec', currentSubject: subj,
          text: mkReport(subj, 'PASS', 2), mdAbs: '/tmp/r.md', mdRel: 'r.md',
        });

        process.stdout.write(JSON.stringify({
          enabledPlan: { mode: enabledPlan.mode, reason: enabledPlan.reason },
          skippedPlan: { mode: skippedPlan.mode, reason: skippedPlan.reason },
          normalReq: { allowed: normalReq.allowed, kind: normalReq.kind },
          skippedReq: { allowed: skippedReq.allowed, kind: skippedReq.kind },
          okEv: { ok: okEv.ok, verdict: okEv.ok ? okEv.evidence.verdict : null, subject: okEv.ok ? okEv.evidence.subject_id : null },
          mismatchEv: { ok: mismatchEv.ok, code: mismatchEv.ok ? null : mismatchEv.code },
          inconsistentEv: { ok: inconsistentEv.ok, code: inconsistentEv.ok ? null : inconsistentEv.code },
        }));
        """
        access = self.template / "doc/extensions/devops/base/hooks/shared/framework-access.mjs"
        proc = subprocess.run(
            ["node", "--input-type=module", "-e", probe, access.resolve().as_uri(), str(self.template)],
            capture_output=True, encoding="utf-8", errors="replace", timeout=120)
        self.assertEqual(0, proc.returncode, proc.stderr)
        got = json.loads(proc.stdout)
        self.assertEqual({"mode": "enabled", "reason": "policy_required"}, got["enabledPlan"])
        self.assertEqual({"mode": "disabled", "reason": "policy_off"}, got["skippedPlan"])
        self.assertEqual({"allowed": True, "kind": "normal"}, got["normalReq"])
        self.assertEqual({"allowed": False, "kind": "none"}, got["skippedReq"])
        self.assertEqual({"ok": True, "verdict": "PASS", "subject": "a" * 64}, got["okEv"])
        self.assertEqual({"ok": False, "code": "subject_mismatch"}, got["mismatchEv"])
        self.assertEqual({"ok": False, "code": "verdict_inconsistent"}, got["inconsistentEv"])

    def test_phase_closure_and_skill_bridges_use_official_native_verifier_entry(self) -> None:
        """phase-closure.md 指向官方 --execute-verifier 与原生字段，不残留旧手工派发口令；DSH/OpenCode 技能桥指向 devops/base。"""
        closure = (self.template / "doc/extensions/devops/base/skills/story/reference/phase-closure.md").read_text(encoding="utf-8")
        self.assertIn("--execute-verifier", closure)
        self.assertIn("verifier.report_path", closure)
        self.assertIn("verifier.verdict", closure)
        for stale in ("专用 verifier 角色", "subagent_type=verifier", "framework-verifier.patch.yml"):
            self.assertNotIn(stale, closure)
        for bridge in (Path(".dsh/skills/story/SKILL.md"), Path(".opencode/skill/story/SKILL.md")):
            with self.subTest(bridge=str(bridge)):
                text = (self.template / bridge).read_text(encoding="utf-8")
                self.assertIn("doc/extensions/devops/base/skills/story/SKILL.md", text)

    def test_the_init_registry_offers_exactly_the_adapters_on_disk(self) -> None:
        """framework-init 的物化选项与 framework/agents 下的官方 adapter 双向对上。"""
        import yaml
        registry = yaml.safe_load((self.template / "framework/skills/reference/confirmation-registry.yaml")
                                  .read_text(encoding="utf-8"))
        entry = next(e for e in registry["entries"] if e["id"] == "init.materialized_adapters")
        on_disk = {p.parent.name for p in (self.template / "framework/agents").glob("*/adapter.yaml")}
        self.assertEqual(on_disk, {o["value"] for o in entry["options"]})
        self.assertIn("deepseek-harness", on_disk)
        self.assertNotIn("dsh", on_disk)

    def test_the_two_agents_entries_follow_their_owners(self) -> None:
        """demo 与 template 均装着 2.0.8：对外仅物化唯一顶层 /story 入口（由 /story adapt、/story stats 路由，
        story-knowledge 经 6 阶段绑定内部生效），带归属标记且 demo 与 template 一致，不再残留多余顶层桥。"""
        demo_text = (DEMO / ".agents/skills/story/SKILL.md").read_text(encoding="utf-8")
        tpl_text = (self.template / ".agents/skills/story/SKILL.md").read_text(encoding="utf-8")
        self.assertEqual(demo_text, tpl_text)
        self.assertIn("agent-maison:instance-extension-bridge", tpl_text)
        self.assertIn("doc/extensions/devops/base/skills/story/SKILL.md", tpl_text)
        for retired in ("story-adaptation", "story-knowledge", "story-stats"):
            with self.subTest(retired_bridge=retired):
                self.assertFalse((DEMO / f".agents/skills/{retired}").exists(), f"demo 仍残留已退场顶层桥 {retired}")
                self.assertFalse((self.template / f".agents/skills/{retired}").exists(), f"template 仍残留已退场顶层桥 {retired}")

    def test_hook_configs_live_in_the_consumer_and_resolve_from_its_root(self) -> None:
        """四份钩子配置只在消费工程里；其中每条命令都从消费根（含带空格的 workspace）找得到脚本。"""
        import re

        def commands(node):
            if isinstance(node, dict):
                for key, value in node.items():
                    if key == "command" and isinstance(value, str):
                        yield value
                    else:
                        yield from commands(value)
            elif isinstance(node, list):
                for item in node:
                    yield from commands(item)

        scripts = []
        demo_prefix = DEMO.resolve().as_posix() + "/"
        # 隔离 git worktree 中 REPO_ROOT 位于临时子路径，而 demo/.codex/hooks.json 记录的是主仓提交路径
        common_git = subprocess.run(
            ["git", "-C", str(REPO_ROOT), "rev-parse", "--git-common-dir"],
            capture_output=True, text=True, encoding="utf-8", check=False,
        )
        common_demo_prefix = (
            ((REPO_ROOT / common_git.stdout.strip()).resolve().parent / "demo").as_posix() + "/"
            if common_git.returncode == 0 and common_git.stdout.strip()
            else demo_prefix
        )
        tpl_prefix = self.template.resolve().as_posix() + "/"
        for rel in HOOK_CONFIGS:
            with self.subTest(rel):
                self.assertTrue((DEMO / rel).is_file())
                self.assertTrue((self.template / rel).is_file())
                self.assertFalse((REPO_ROOT / rel).exists(), f"维护仓根还挂着消费钩子 {rel}")
                for command in commands(json.loads((DEMO / rel).read_text(encoding="utf-8"))):
                    self.assertNotIn(":\\", command, f"{rel} 还是写死的反斜杠机器路径：{command}")
                    arg = command.split(None, 1)[1].strip().strip('"')
                    if rel == ".codex/hooks.json":
                        matched_prefix = next((p for p in (demo_prefix, common_demo_prefix) if arg.startswith(p)), None)
                        self.assertIsNotNone(matched_prefix, f"{rel} 未指向 demo 根：{command}")
                        script = arg[len(matched_prefix):]
                        tpl_cmds = list(commands(json.loads((self.template / rel).read_text(encoding="utf-8"))))
                        self.assertTrue(any(tpl_prefix + script in c for c in tpl_cmds),
                                        f"template/{rel} 未改写为 template 根（仍回指 demo）：{tpl_cmds}")
                    else:
                        self.assertNotIn(":/", command, f"{rel} 含写死的绝对路径：{command}")
                        script = re.sub(r"^\$\{[A-Z0-9_]+\}/", "", arg)
                    scripts.append(script)
        self.assertTrue(scripts, "四份钩子配置里一条命令都没有")
        spaced = Path(tempfile.mkdtemp(prefix="ws with space-"))
        self.addCleanup(shutil.rmtree, spaced, True)
        for script in scripts:
            (spaced / script).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(self.template / script, spaced / script)
        for root in (DEMO, self.template, spaced):
            for script in scripts:
                with self.subTest(root=str(root), script=script):
                    self.assertTrue((root / script).is_file(), f"{root} 下找不到 {script}")


class AFrameworkInputThatDoesNotMatchStopsTheAssembly(unittest.TestCase):
    """固定输入登记的树 OID 与发布提交对不上：装配在写任何东西之前停下，不拿别的版本顶替。"""

    def test_a_wrong_tree_oid_stops(self) -> None:
        runner = load_runner()
        with tempfile.TemporaryDirectory() as tmp:
            cfg = json.loads(runner.FRAMEWORK_UNDER_TEST.read_text(encoding="utf-8"))
            cfg["tree_oid"] = "0" * 40
            wrong = Path(tmp) / "framework-under-test.json"
            wrong.write_text(json.dumps(cfg), encoding="utf-8")
            original = runner.FRAMEWORK_UNDER_TEST
            runner.FRAMEWORK_UNDER_TEST = wrong
            try:
                with self.assertRaises(SystemExit) as caught:
                    runner.load_framework_under_test()
            finally:
                runner.FRAMEWORK_UNDER_TEST = original
        self.assertIn("被测 Framework 发布树", str(caught.exception))


class TheOfficialFrameworkIsUnpatchedAndPreservesUpstreamBytes(unittest.TestCase):
    """被测 Framework 保持官方发布树原字节，不含旧本地 verifier 补丁，且各宿主规则与官方模板同源。"""

    RULE = "agents/shared/agent-bundle/templates/rules/framework-agent-execution.mdc"
    OFFICIAL_FILES = (
        RULE,
        "harness/harness-runner.ts",
        "harness/scripts/utils/verifier-evidence.ts",
        "harness/scripts/utils/verifier-plan.ts",
        "agents/deepseek-harness/adapter.yaml",
        "agents/opencode/adapter.yaml",
    )

    @staticmethod
    def framework() -> Path:
        sys.path.insert(0, str(SCRIPTS))
        from design_fixture import framework_under_test  # noqa: PLC0415
        return framework_under_test()

    def test_key_official_files_match_release_commit_bytes(self) -> None:
        sys.path.insert(0, str(SCRIPTS))
        import run_multi_case as rmc  # noqa: PLC0415
        cfg = rmc.load_framework_under_test()
        self.assertIsNone(cfg["local_patch"])
        root = self.framework()
        for rel in self.OFFICIAL_FILES:
            with self.subTest(rel):
                blob = subprocess.run(["git", "cat-file", "blob", f"{cfg['release_commit']}:{cfg['framework_path']}/{rel}"],
                                      cwd=REPO_ROOT, capture_output=True, check=True).stdout
                self.assertEqual(blob, (root / rel).read_bytes())
        self.assertFalse((root / "agents/dsh").exists())
        self.assertFalse((root / "agents/opencode/templates/agents/verifier.md").exists())

    def test_the_installed_rule_copies_are_the_template(self) -> None:
        template = (DEMO / "framework" / self.RULE).read_bytes()
        for host in (".agents", ".codex", ".cursor", ".dsh", ".opencode"):
            with self.subTest(host):
                self.assertEqual(template, (DEMO / host / "rules" / "framework-agent-execution.mdc").read_bytes())


class StrictCandidateAssemblyRejectsDrift(unittest.TestCase):
    """S32 R4：正式候选严格核对单文件 Framework 漂移与缺失适配身份，发现偏差即写前停并点出路径，绝不静默覆盖或回退合成安装。"""

    def test_rejects_single_file_framework_drift_and_missing_adaptation_without_overwrite(self) -> None:
        runner = load_runner()
        with tempfile.TemporaryDirectory(prefix="s32-r4-strict-") as td:
            tpl = Path(td) / "template"
            runner._copy_workspace_tree(DEMO, tpl)
            # 1) 合法一致候选通过严格核对
            fw_ok = runner.install_framework_under_test(tpl, strict=True)
            self.assertEqual("verified_demo_framework", fw_ok["mode"])
            dev_ok = runner.install_dev_source(tpl, strict=True)
            self.assertEqual("verified_demo_candidate", dev_ok["status"])

            # 2) 单文件 Framework 漂移（修改 README.md 1 字节）→ 停止并指出 framework/README.md，不覆盖恢复
            readme = tpl / "framework" / "README.md"
            orig_readme = readme.read_bytes()
            mutated = orig_readme + b"\n<!-- drift -->\n"
            readme.write_bytes(mutated)
            with self.assertRaises(SystemExit) as cm_fw:
                runner.install_framework_under_test(tpl, strict=True)
            self.assertIn("framework/README.md", str(cm_fw.exception))
            self.assertEqual(mutated, readme.read_bytes(), "严格模式遇漂移却静默覆盖恢复了 README.md")
            readme.write_bytes(orig_readme)

            # 2b) S36 R5：仅改坏或删除 RELEASE-MANIFEST.sha256 侧车 → 写前直停并指明实际路径，绝不静默覆盖恢复
            sidecar = tpl / "framework" / "RELEASE-MANIFEST.sha256"
            orig_sidecar = sidecar.read_bytes()
            bad_sidecar = b"0" * 64 + b"  RELEASE-MANIFEST.json\n"
            sidecar.write_bytes(bad_sidecar)
            with self.assertRaises(SystemExit) as cm_sc:
                runner.install_framework_under_test(tpl, strict=True)
            self.assertIn("framework/RELEASE-MANIFEST.sha256", str(cm_sc.exception))
            self.assertEqual(bad_sidecar, sidecar.read_bytes(), "严格模式遇侧车漂移却静默恢复了 RELEASE-MANIFEST.sha256")
            sidecar.unlink()
            with self.assertRaises(SystemExit) as cm_sc_miss:
                runner.install_framework_under_test(tpl, strict=True)
            self.assertIn("framework/RELEASE-MANIFEST.sha256", str(cm_sc_miss.exception))
            self.assertFalse(sidecar.exists(), "严格模式缺侧车却写回恢复了 RELEASE-MANIFEST.sha256")
            sidecar.write_bytes(orig_sidecar)

            # 3) S12 R2 / S40：缺失 devops/knowledge/manifest.yaml 或出现旧布局/新旧混搭残留均严格拒绝，绝不回退合成安装
            biz_yaml = tpl / "doc" / "extensions" / "devops" / "knowledge" / "manifest.yaml"
            orig_biz = biz_yaml.read_bytes()
            biz_yaml.unlink()
            with self.assertRaises(SystemExit) as cm_dev:
                runner.install_dev_source(tpl, strict=True)
            self.assertIn("devops/knowledge/manifest.yaml", str(cm_dev.exception))
            self.assertFalse(biz_yaml.exists(), "严格模式缺 devops/knowledge/manifest.yaml 却回退合成写回文件")
            biz_yaml.write_bytes(orig_biz)

            for bad_rel in ("adaptation.yaml", "devops/adaptation.yaml", "devops/knowledge-review.md"):
                bad_p = tpl / "doc" / "extensions" / Path(*bad_rel.split("/"))
                bad_p.write_text("# legacy residue\n", encoding="utf-8")
                with self.assertRaises(SystemExit) as cm_mix:
                    runner.install_dev_source(tpl, strict=True)
                self.assertIn(bad_rel, str(cm_mix.exception))
                bad_p.unlink()


if __name__ == "__main__":
    unittest.main()
