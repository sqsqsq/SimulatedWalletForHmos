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

from ext_workspace import AWAITING_HOST, HOST_READS_PUBLICLY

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


ENTERPRISE = REPO_ROOT / "test" / "fixtures" / "demo-extension"
#: 首次安装后三项选择的实际默认值，随本仓清单与宿主版本变化；装置只读出，不代开也不代关
FIRST_INSTALL_DEFAULTS = {"story-archive-action": False, "story-validation": False, "story-policy": True}


class AssembledFromTheFixedInputs:
    """一次装配的身份核对：被测 Framework、物化结果、开发源、demo 都按固定输入推算，不拿另一次装配互证。
    两个类各从空目录建一份 template，各自过这组核对，即两次重建结果一致。"""

    template: Path
    runner: object
    _tmp: tempfile.TemporaryDirectory

    #: 模板初态：`adapted` 那一支由父进程准备共享模板时走过，装配本身逐件核过
    initial_state = "adapted"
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
            cls.suite_root, f"{label}-{os.getpid()}", offline_dev_source=True, initial_state=cls.initial_state)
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
        """同一次装配读回：六种身份各自可查，模板用的就是本次组出的完整包，初态是原生安装写下的那一份，装置什么都没替用户做。"""
        import yaml
        publish = self.runner.publish_to_demo
        tpl_ext = self.template / "doc/extensions"
        devops = tpl_ext / "devops"
        boundary = json.loads((self.suite_root / "workspace-boundary.json").read_text(encoding="utf-8"))
        ident, receipt = boundary["identity"], boundary["installed"]
        for rel in self.runner.LEGACY_LAYOUT:
            self.assertFalse((tpl_ext / rel).exists(), f"模板残留旧布局 {rel}")
        dev = {k.removeprefix("devops/"): v for k, v in ident["dev_source"]["files"].items()}
        base, full = ident["base_package"]["files"], ident["complete_package"]["files"]
        self.assertEqual(dev, base, "基础包不是开发源的 manifest.yaml 与 base/")
        self.assertEqual({r: d for r, d in base.items() if r.startswith("base/")}, {r: d for r, d in full.items() if r.startswith("base/")})
        self.assertEqual(sorted(p.relative_to(ENTERPRISE).as_posix() for p in (ENTERPRISE / "adapters").rglob("*") if p.is_file()),
                         sorted(r for r in full if r.startswith("adapters/")), "完整包的企业层不是逐件来自企业目录")
        self.assertEqual({f"devops/{r}": d for r, d in full.items()}, ident["template_installed"]["files"])
        self.assertFalse(set(ident["project_assets"]["files"]) & set(ident["template_installed"]["files"]))
        self.assertIn("manifest.yaml", ident["project_assets"]["files"])
        self.assertTrue(all(r.startswith("devops/base/") or r == "devops/manifest.yaml" for r in ident["demo_installed"]["files"]))
        self.assertEqual(ident["template_installed"]["files"],
                         self.runner.installed_identity(tpl_ext)["mechanism"]["files"], "回执的身份与模板实际字节不同")

        self.assertEqual("complete_deferred", receipt["initial_state"])
        self.assertFalse((devops / "knowledge").exists() or (devops / ".adapt").exists())
        self.assertIs(receipt["adaptation_complete"], False)
        host = yaml.safe_load((tpl_ext / "manifest.yaml").read_text(encoding="utf-8"))["plugins"]["devops"]
        self.assertEqual(host["bindings"], receipt["bindings"])
        self.assertEqual(FIRST_INSTALL_DEFAULTS, {key: host["bindings"][key] for key in FIRST_INSTALL_DEFAULTS})
        self.assertEqual("install", receipt["install_receipt"]["action"], "启停只能来自安装动作")

        # 装配自己的守卫：少一件、换一件、无归属，或替用户改了启停、放了知识，都在起跑前停下并点名
        package = self.suite_root / "package"
        _base, package = self.runner.build_packages(package)
        check = lambda: self.runner._verify_initial_state(self.template, package, "complete_deferred")  # noqa: E731
        host_file = tpl_ext / "manifest.yaml"
        for rel in ("manifest.yaml", "adapters/scripts/story.js", "base/hooks/ut/author.md"):
            target, original = devops / rel, (devops / rel).read_bytes()
            target.write_bytes(original + b"\n# changed\n")
            with self.subTest(changed=rel), self.assertRaisesRegex(SystemExit, f"内容不同 {rel}"):
                check()
            target.write_bytes(original)
        original = host_file.read_text(encoding="utf-8")
        host_file.write_text(original.replace("story-archive-action: false", "story-archive-action: true"), encoding="utf-8")
        with self.assertRaisesRegex(SystemExit, "启停与原生安装写下的不同.*story-archive-action"):
            check()
        host_file.write_text(original, encoding="utf-8")
        (devops / "knowledge").mkdir()
        with self.assertRaisesRegex(SystemExit, "已经有项目知识"):
            check()
        (devops / "knowledge").rmdir()
        self.assertEqual({k: v for k, v in receipt.items() if k in ("bindings", "source_version", "pending_reasons")},
                         {k: v for k, v in check().items() if k in ("bindings", "source_version", "pending_reasons")})


class AFormalRunInstallsOnlyTheCommittedCandidate(unittest.TestCase):
    """“稍后适配”也是正式初态：卸下重装以前，先证明要装的包就是已提交 demo 里的那一份。安装动作本身由替身代替，只看放不放行。"""

    def test_a_package_the_demo_never_committed_is_not_installed(self) -> None:
        import yaml
        from unittest import mock
        runner = load_runner()
        with tempfile.TemporaryDirectory() as tmp:
            _base, package = runner.build_packages(Path(tmp) / "packages")
            ext = Path(tmp) / "template" / "doc" / "extensions"
            shutil.copytree(package, ext / "devops")
            files = {rel: "registered" for rel in runner.publish_to_demo.enumerate_source(package)}
            (ext / "manifest.yaml").write_text(yaml.safe_dump({"schema_version": "2.0", "kind": "host", "plugins": {"devops": {"files": files, "bindings": {}}}}), encoding="utf-8")
            (ext / "devops/knowledge").mkdir()
            (ext / "devops/knowledge/manifest.yaml").write_text("entries: []\n", encoding="utf-8")
            body = ext / "devops/base/hooks/blueprint/fetch-source.mjs"
            committed = body.read_bytes()

            def run(spoil=None, **kw):
                """`spoil` 在安装替身里改一件，模拟装下的不是候选那一份。"""
                def install(_template, _package):
                    if spoil:
                        body.write_bytes(committed + b"\n// another build\n")
                    return {"action": "install"}
                with mock.patch.object(runner, "_install_deferred", side_effect=install) as installs, \
                        mock.patch.object(runner, "_verify_initial_state", return_value={"initial_state": "complete_deferred"}):
                    try:
                        return runner.install_dev_source(ext.parents[1], package, initial_state="complete_deferred", **kw), installs.call_count
                    except SystemExit as stopped:
                        return str(stopped), installs.call_count

            done, installs = run()
            self.assertEqual(("installed_demo_candidate", 1), (done["status"], installs), "项目知识不同不妨碍")
            self.assertEqual(runner.installed_identity(ext)["mechanism"]["digest"], done["demo_candidate_digest"])
            self.assertEqual("installed_offline_dev_source", run(offline_dev_source=True)[0]["status"], "离线开发源单列，不冒充候选")

            body.write_bytes(committed + b"\n// older build\n")
            stopped, installs = run()
            self.assertIn("内容不同 base/hooks/blueprint/fetch-source.mjs", stopped)
            self.assertEqual(0, installs, "身份不符时不能先卸掉候选再装")
            body.write_bytes(committed)
            (ext / "devops/adapters/scripts/extra.js").write_text("// not packed\n", encoding="utf-8")
            self.assertEqual(0, run()[1])
            (ext / "devops/adapters/scripts/extra.js").unlink()
            stopped, _ = run(spoil=True)
            self.assertIsInstance(stopped, str, stopped)


@unittest.skipUnless(HOST_READS_PUBLICLY, AWAITING_HOST)
class ASecondEmptyDirectoryRebuildsTheSameCombination(AssembledFromTheFixedInputs, unittest.TestCase):
    """第二次从空目录经同一入口重建，取首装完整包并选稍后的初态：Framework、包与 demo 保护的核对与第一次相同，不复用第一次的任何产物。"""

    initial_state = "complete_deferred"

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
