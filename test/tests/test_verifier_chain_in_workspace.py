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
        cls.template, _ = cls.runner.create_workspace_template(
            cls.suite_root, f"{label}-{os.getpid()}", offline_dev_source=True)
        cls.demo_after = demo_state()

    @classmethod
    def tearDownClass(cls) -> None:
        if cls.shared:
            return                      # 共享的那一份归准备它的父进程清
        shutil.rmtree(cls.template.parent, ignore_errors=True)
        cls._tmp.cleanup()

    def test_the_assembly_leaves_demo_untouched_and_records_its_inputs(self) -> None:
        self.assertEqual(self.demo_before, self.demo_after, "装配前后 demo 的提交或工作区变了")
        boundary = json.loads((self.suite_root / "workspace-boundary.json").read_text(encoding="utf-8"))
        record = boundary["framework"]
        if os.environ.get("STORY_TEST_FRAMEWORK_ROOT") is not None:
            from design_fixture import offline_framework_override  # noqa: PLC0415
            ov = offline_framework_override()
            self.assertIsNotNone(ov)
            self.assertEqual("offline_candidate_override", record.get("mode"))
            self.assertEqual(ov["root"].resolve(), Path(record["framework_root"]).resolve())
            self.assertEqual(ov["manifest_sha256"], record.get("manifest_sha256"))
            self.assertEqual(ov.get("version"), record.get("version"))
            self.assertEqual(ov.get("source_commit"), record.get("source_commit"))
        else:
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
        # 输入回执：装配记下的 demo 提交就是它实际复制的那个提交，装配之后 demo 仍停在它
        self.assertEqual(self.demo_before[0], boundary["demo"]["head"], "装配回执记的 demo 提交不是装配实际复制的提交")
        self.assertEqual(self.demo_before[0], demo_state()[0], "装配之后 demo 的提交变了")

    def _assert_framework_pin_and_sidecar_read_back(self) -> None:
        """同一次装配读回被测 Framework 的固定身份：发布清单、侧车与全量文件摘要逐字节等于固定发布提交（或离线候选），零本地补丁。"""
        import hashlib
        if os.environ.get("STORY_TEST_FRAMEWORK_ROOT") is not None:
            from design_fixture import offline_framework_override  # noqa: PLC0415
            ov = offline_framework_override()
            self.assertIsNotNone(ov)
            manifest_bytes = (ov["root"] / "RELEASE-MANIFEST.json").read_bytes()
            sidecar_bytes = (ov["root"] / "RELEASE-MANIFEST.sha256").read_bytes()
        else:
            manifest_bytes = framework_blob(self.cfg, "RELEASE-MANIFEST.json")
            sidecar_bytes = framework_blob(self.cfg, "RELEASE-MANIFEST.sha256")
            expected = framework_plus_patch(self.cfg)
            self.assertEqual({}, expected, "S10 起应保持零本地 Framework 补丁")
        self.assertEqual(manifest_bytes, (self.template / "framework/RELEASE-MANIFEST.json").read_bytes())
        self.assertEqual(sidecar_bytes, (self.template / "framework/RELEASE-MANIFEST.sha256").read_bytes())
        manifest = json.loads(manifest_bytes.decode("utf-8"))
        differ = [f["path"] for f in manifest["files"]
                  if hashlib.sha256((self.template / "framework" / f["path"]).read_bytes()).hexdigest() != f["sha256"]]
        self.assertEqual([], differ, "template 的 Framework 与被测官方发布件不是同一份")

    def _assert_no_retired_shadows(self) -> None:
        """同一次装配读回已退场的旧影子：五个旧本地阶段 verifier、私有 framework/agents/dsh/ 与旧 verifier 模板都不在，官方 adapter 在。"""
        for rel in RETIRED_VERIFIERS:
            with self.subTest(retired=str(rel)):
                self.assertFalse((self.template / rel).exists(), f"template 仍残留已退场的旧文件 {rel}")
        self.assertFalse((self.template / "framework/agents/dsh").exists(), "template 仍残留私有 framework/agents/dsh/")
        self.assertFalse((self.template / "framework/agents/opencode/templates/agents/verifier.md").exists(),
                         "template 仍残留旧本地阶段 verifier 模板 agents/opencode/templates/agents/verifier.md")
        self.assertTrue((self.template / "framework/agents/deepseek-harness/adapter.yaml").is_file())

    def _assert_candidate_bytes_read_back(self) -> None:
        """同一次装配读回完整候选安装字节：发行包、目标自有知识/适配、清单与已适配游标，装配回执与实际字节对得上。"""
        import yaml
        publish = self.runner.publish_to_demo
        demo_ext = DEMO / "doc/extensions"
        tpl_ext = self.template / "doc/extensions"
        boundary = json.loads((self.suite_root / "workspace-boundary.json").read_text(encoding="utf-8"))
        offline_mode = (
            boundary.get("assembly_mode") == "offline_dev_source"
            or (boundary.get("installed") or {}).get("mode") == "offline_dev_source_reinstall"
        )
        demo_files = sorted(r for r in publish.enumerate_source(demo_ext) if not r.startswith(("devops/.adapt/", ".adapt/")))
        tpl_files = sorted(r for r in publish.enumerate_source(tpl_ext) if not r.startswith(("devops/.adapt/", ".adapt/")))
        if offline_mode:
            owned_prefixes = ("devops/knowledge/", "devops/adapters/")
            self.assertEqual([r for r in demo_files if r.startswith(owned_prefixes)],
                             [r for r in tpl_files if r.startswith(owned_prefixes)])
            for rel in (r for r in demo_files if r.startswith(owned_prefixes)):
                with self.subTest(demo_owned_vs_template=rel):
                    self.assertTrue(self.runner._files_equal_text_lf_or_binary(demo_ext / rel, tpl_ext / rel))
        else:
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
        receipt = boundary["installed"]
        cursor = biz_doc["adapted_for"]
        if offline_mode:
            # 开发源替换不包含目标知识独审。以装配前业务仓游标为准，必须能发现待适配。
            original = yaml.safe_load((demo_ext / "devops/knowledge/manifest.yaml").read_bytes())
            self.assertEqual(original["adapted_for"], cursor)
            self.assertEqual(original["reviewed_knowledge_digest"], biz_doc["reviewed_knowledge_digest"])
            if cursor != pkg_ver:
                self.assertIs(receipt["adaptation_complete"], False)
                self.assertIn(f"adapted_for:{cursor}!={pkg_ver}", receipt["pending_reasons"])
            else:
                self.assertTrue(receipt["adaptation_complete"], receipt["pending_reasons"])
        else:
            self.assertEqual(pkg_ver, cursor, "正式安装必须按本版知识完成适配")
        self.assertRegex(str(biz_doc.get("reviewed_knowledge_digest") or ""), r"^sha256:[a-f0-9]{16}$")
        # 装配回执与实际装进 template 的字节对得上：版本、已适配游标与知识摘要都不是回执自说自话
        self.assertEqual(pkg_ver, str(receipt.get("source_version")),
                         "装配回执的源版本与实际装进 template 的插件清单不一致")
        self.assertEqual(str(biz_doc.get("adapted_for")), str(receipt.get("adapted_for")),
                         "装配回执的已适配游标与实际知识清单不一致")
        self.assertEqual(str(biz_doc.get("reviewed_knowledge_digest")), str(receipt.get("reviewed_knowledge_digest")),
                         "装配回执的知识摘要与实际知识清单不一致")
        ident = boundary["identity"]
        if not offline_mode:
            self.assertEqual(ident["demo_installed"]["digest"], ident["template_extension"]["digest"])
        else:
            for rel_f, digest in ident["demo_installed"]["files"].items():
                if rel_f.startswith(("devops/knowledge/", "devops/adapters/")):
                    self.assertEqual(digest, ident["template_extension"]["files"].get(rel_f), rel_f)
        self.assertNotEqual(ident["distribution_package"]["digest"], ident["template_extension"]["digest"],
                            "发行包身份（纯 base/）与已安装态身份（含 knowledge/adapters/manifest/adaptation）应分开记录")


class ASecondEmptyDirectoryRebuildsTheSameCombination(AssembledFromTheFixedInputs, unittest.TestCase):
    """第二次从空目录经同一入口重建：身份核对与第一次相同，不复用第一次的任何产物。"""

    @classmethod
    def setUpClass(cls) -> None:
        cls.build("assembly-rebuild-test")

    def test_the_assembly_leaves_demo_untouched_and_records_its_inputs(self) -> None:
        """同一次从空根重建读回全部装配结果：Framework pin 与侧车、完整候选安装字节、旧影子退场、输入回执与 demo 保护。"""
        self.assertFalse(self.shared, "第二次重建必须自己从空目录装配，不能读父进程准备的共享模板")
        super().test_the_assembly_leaves_demo_untouched_and_records_its_inputs()
        self._assert_framework_pin_and_sidecar_read_back()
        self._assert_no_retired_shadows()
        self._assert_candidate_bytes_read_back()


if __name__ == "__main__":
    unittest.main()
