"""组包与统一安装动作（publish_to_demo）：基础包、完整包各有身份，仅走 Framework 原生 2.0 插件安装。

锁四件：同一份源码组出两种包，一个版本号只对应一份内容；夹带、缺件或改写通用绑定的来源写前即停、输出零变化；
装后写了什么、保留了什么、实际能不能用分开报；目标在 git 里时有未提交改动或查询失败就不装。
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import yaml
from ext_workspace import AWAITING_HOST, HOST_READS_PUBLICLY, git_init_excluding_framework, link_framework

REPO_ROOT = Path(__file__).resolve().parents[2]
SOURCE = REPO_ROOT / "extensions"
ENTERPRISE = REPO_ROOT / "test" / "fixtures" / "demo-extension"
sys.path.insert(0, str(REPO_ROOT / "test" / "scripts"))
import publish_to_demo as pub  # noqa: E402


def files_of(root: Path) -> dict[str, bytes]:
    """工程里的文件（相对路径 → 字节），不进 .git 与指向 demo 的 framework 链接。"""
    out: dict[str, bytes] = {}
    for dirpath, dirnames, filenames in os.walk(root):
        rel = Path(dirpath).relative_to(root)
        if rel == Path("."):
            dirnames[:] = [d for d in dirnames if d not in (".git", "framework")]
        for name in filenames:
            path = Path(dirpath) / name
            out[(rel / name).as_posix()] = path.read_bytes()
    return dict(sorted(out.items()))


class PublishCase(unittest.TestCase):
    def setUp(self) -> None:
        if shutil.which("node") is None:
            self.skipTest("环境里没有 node")
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.source = SOURCE
        self.src_base = pub.package_base_dir(self.source)
        assert self.src_base is not None
        self.target = self.root / "consumer"
        self.target.mkdir()
        config = json.loads((REPO_ROOT / "demo" / "framework.config.json").read_text(encoding="utf-8"))
        config["project_name"] = "C"
        config["materialized_adapters"] = ["opencode", "claude"]
        (self.target / "framework.config.json").write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8")
        link_framework(self.target)

    def install(self, **kw) -> pub.InstallResult:
        return pub.install_extension(self.source, self.target, **kw)

    def snapshot(self) -> dict[str, bytes]:
        return files_of(self.target)

    def git(self, *args: str) -> None:
        subprocess.run(["git", "-C", str(self.target), *args], capture_output=True, check=True)

    def commit(self) -> None:
        git_init_excluding_framework(self.target)
        self.git("add", "-A")
        self.git("-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "baseline")

    def cli(self, *extra: str, source: Path | None = None, stdin_text: str = "later\n") -> tuple[int, dict]:
        proc = subprocess.run(
            [sys.executable, str(REPO_ROOT / "test/scripts/publish_to_demo.py"),
             "--source", str(source or self.source), "--target", str(self.target), *extra],
            input=stdin_text, capture_output=True, text=True, encoding="utf-8",
        )
        self.assertTrue(proc.stdout.strip(), f"publish_to_demo.py 无标准输出，stderr={proc.stderr}")
        return proc.returncode, json.loads(proc.stdout)

class APublishTargetInGitMustBeClean(PublishCase):
    def test_uncommitted_work_stops_the_publish(self) -> None:
        with mock.patch.object(pub.subprocess, "run",
                               return_value=subprocess.CompletedProcess([], 128, "", "not a git repository")):
            with self.assertRaises(pub.InputError):
                pub.git_dirty(self.target)

        self.commit()
        real = subprocess.run
        for word in ("rev-parse", "status"):
            with self.subTest(word):
                def failing(cmd, *a, _word=word, **k):
                    if cmd[:1] == ["git"] and _word in cmd:
                        return subprocess.CompletedProcess(cmd, 128, "", "fatal: 模拟查询失败")
                    return real(cmd, *a, **k)

                before = self.snapshot()
                with mock.patch.object(pub.subprocess, "run", failing), \
                        mock.patch("sys.stdout"), mock.patch("sys.stderr"):
                    code = pub.main(["--source", str(self.source), "--target", str(self.target)])
                self.assertEqual(2, code)
                self.assertEqual(before, self.snapshot())

        (self.target / "01-Product.ets").write_text("人改了没提交", encoding="utf-8")
        before = self.snapshot()
        code, result = self.cli()
        self.assertEqual((2, "preflight_failed"), (code, result["status"]))
        self.assertTrue(any("没提交的改动" in p for p in result["problems"]))
        self.assertEqual(before, self.snapshot())

    @unittest.skipUnless(HOST_READS_PUBLICLY, AWAITING_HOST)
    def test_cli_main_dry_run_and_isolated_upgrade_binding_controls(self) -> None:
        """7.1：正常 CLI main 入口可完成干净 dry-run 与真实隔离升级，未授权新增项不启用、原停用项不重开。"""
        self.commit()
        before = self.snapshot()
        code, planned = self.cli("--dry-run")
        self.assertEqual((0, "planned"), (code, planned["status"]), planned)
        self.assertEqual(before, self.snapshot(), "--dry-run 不应写入目标")

        # 首次通过正式 CLI main 安装
        code, installed = self.cli(stdin_text="later\n")
        self.assertEqual((0, "installed"), (code, installed["status"]), installed)
        host_mf_path = self.target / "doc" / "extensions" / "manifest.yaml"
        self.assertTrue(host_mf_path.is_file())
        host_mf = yaml.safe_load(host_mf_path.read_text(encoding="utf-8"))
        # 停用已有绑定并提交，核升级不会重开旧停用项
        self.assertIn("usage-entry", host_mf["plugins"]["devops"]["bindings"])
        host_mf["plugins"]["devops"]["bindings"]["usage-entry"] = False
        host_mf_path.write_text(yaml.safe_dump(host_mf, allow_unicode=True, sort_keys=False), encoding="utf-8")
        self.git("add", "-A")
        self.git("-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "disable-usage")

        # 构造带新增可选绑定的同源升级包
        src_v2 = self.root / "ext-v2"
        shutil.copytree(self.source / "devops", src_v2 / "devops",
                        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        mf_v2_path = src_v2 / "devops" / "manifest.yaml"
        mf_v2 = yaml.safe_load(mf_v2_path.read_text(encoding="utf-8"))
        mf_v2["version"] = "2.0.10-rc.99"
        mf_v2["bindings"]["extra-opt-note"] = {
            "at": "project.entry@1",
            "kind": "knowledge",
            "ref": "base/skills/story/SKILL.md",
            "summary": "新增可选绑定测试",
            "enabled_by_default": True,
            "required": False,
        }
        mf_v2_path.write_text(yaml.safe_dump(mf_v2, allow_unicode=True, sort_keys=False), encoding="utf-8")

        # 不传 --enable-new-binding：旧停用项不重开，未授权新增项保持关闭
        code, up1 = self.cli(source=src_v2 / "devops", stdin_text="later\n")
        self.assertEqual((0, "installed"), (code, up1["status"]), up1)
        host_after1 = yaml.safe_load(host_mf_path.read_text(encoding="utf-8"))["plugins"]["devops"]["bindings"]
        self.assertFalse(host_after1["usage-entry"], "原停用项不得重开")
        self.assertFalse(host_after1["extra-opt-note"], "未授权新增项不得自动启用")
        self.git("add", "-A")
        self.git("-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "after-up1")

        # 显式传 --enable-new-binding：只启用获准新增项，原停用项与此前未授权的新增项均不重开
        mf_v2["version"] = "2.0.10-rc.100"
        mf_v2["bindings"]["extra-opt-note-2"] = {
            "at": "project.entry@1",
            "kind": "knowledge",
            "ref": "base/skills/story/SKILL.md",
            "summary": "新增可选绑定测试2",
            "enabled_by_default": True,
            "required": False,
        }
        mf_v2_path.write_text(yaml.safe_dump(mf_v2, allow_unicode=True, sort_keys=False), encoding="utf-8")
        code, up2 = self.cli("--enable-new-binding", "extra-opt-note-2", source=src_v2 / "devops", stdin_text="later\n")
        self.assertEqual((0, "installed"), (code, up2["status"]), up2)
        host_after2 = yaml.safe_load(host_mf_path.read_text(encoding="utf-8"))["plugins"]["devops"]["bindings"]
        self.assertFalse(host_after2["usage-entry"], "原停用项仍不得重开")
        self.assertFalse(host_after2["extra-opt-note"], "上次未授权已落盘停用的项不得重开")
        self.assertTrue(host_after2["extra-opt-note-2"], "显式授权的新增项应启用")


class TwoPackagesFromOneSource(PublishCase):
    """基础包与完整包：组合、身份、拒绝条件与真实安装。"""

    def setUp(self) -> None:
        super().setUp()
        self.out = self.root / "out"
        self.enterprise = self.root / "enterprise"
        shutil.copytree(ENTERPRISE / "adapters", self.enterprise / "adapters")
        shutil.copy2(ENTERPRISE / "enterprise.yaml", self.enterprise)

    def pack(self, source: Path, enterprise: Path | None = None) -> dict:
        return pub.pack_release(source, self.out, enterprise)

    def pack_cli(self, *args) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, str(REPO_ROOT / "test/scripts/publish_to_demo.py"), *map(str, args)],
                              capture_output=True, text=True, encoding="utf-8")

    def host(self) -> dict:
        return yaml.safe_load((self.target / "doc/extensions/manifest.yaml").read_text(encoding="utf-8"))["plugins"]["devops"]

    @unittest.skipUnless(HOST_READS_PUBLICLY, AWAITING_HOST)
    def test_one_source_gives_two_identified_packages_and_both_install(self) -> None:
        base = json.loads(self.pack_cli("--source", self.source, "--pack-out", self.out).stdout)
        full = json.loads(self.pack_cli("--source", base["package"], "--pack-out", self.out, "--enterprise", self.enterprise).stdout)
        self.assertEqual(2, self.pack_cli("--source", self.source, "--pack-out", self.out, "--target", self.target).returncode)
        base_dir, full_dir = Path(base["package"]), Path(full["package"])
        base_files, full_files = files_of(base_dir), files_of(full_dir)
        adapters = {f"adapters/{rel}": body for rel, body in files_of(self.enterprise / "adapters").items()}
        self.assertEqual({**{r: b for r, b in base_files.items() if r != "manifest.yaml"}, **adapters},
                         {r: b for r, b in full_files.items() if r != "manifest.yaml"})
        self.assertNotIn(pub.ENTERPRISE_FILE, full_files, "清单片段只供组包")
        base_doc, full_doc = (yaml.safe_load((d / "manifest.yaml").read_text(encoding="utf-8")) for d in (base_dir, full_dir))
        self.assertEqual((full["version"], base["version"]), (full_doc["version"], base_doc["version"]))
        self.assertNotEqual(base["version"], full["version"], "两种包必须不同号")
        fragment = yaml.safe_load((self.enterprise / "enterprise.yaml").read_text(encoding="utf-8"))
        entry = base_doc["bindings"]["project-knowledge-entry"]
        joined = {**base_doc["bindings"], **fragment["bindings"], "project-knowledge-entry": {**entry, "indexes": fragment["indexes"] + entry["indexes"]}}
        self.assertEqual({**base_doc, "version": full["version"], "bindings": joined}, full_doc)
        self.assertEqual({"story-policy", "story-archive-action"}, set(fragment["bindings"]) - set(base_doc["bindings"]), "企业绑定只随完整包来")
        # 通用层身份两份记录相同，来源提交沿基础包记录带过来；记录在包外
        self.assertEqual(base["base"], full["base"])
        self.assertRegex(full["base"]["source_commit"], "^[0-9a-f]{40}$")
        self.assertIsNone(base["enterprise"])
        self.assertRegex(full["enterprise"]["content_digest"], "^sha256:")
        self.assertEqual(4, len(list(self.out.iterdir())))
        before = files_of(self.out)
        self.assertEqual(full, self.pack(base_dir, self.enterprise), "内容相同直接返回")
        self.assertEqual(before, files_of(self.out))

        # 两种包各自装进空宿主：全部文件都有归属，启停就是安装动作写下的默认值
        first = {"story-archive-action": False, "story-policy": True, "story-validation": False}
        for package, defaults in ((base_dir, {"story-validation": False}), (full_dir, first)):
            with self.subTest(package=package.name):
                target = self.root / f"host-{package.name}"
                target.mkdir()
                shutil.copy2(self.target / "framework.config.json", target)
                link_framework(target)
                self.target = target
                result = pub.install_extension(package, target)
                self.assertEqual(("installed", []), (result.status, result.problems), result.warnings)
                self.assertEqual(set(files_of(package)), set(self.host()["files"]))
                self.assertEqual({r: b for r, b in files_of(package).items()}, files_of(target / "doc/extensions/devops"))
                self.assertEqual(defaults, {k: v for k, v in self.host()["bindings"].items() if k in first}, "首装默认值，没有人代为启停")
                self.assertEqual("ready", result.effective["status"], result.effective)

    def test_unfit_sources_stop_before_anything_is_written(self) -> None:
        base = Path(self.pack(self.source)["package"])
        self.pack(base, self.enterprise)
        before = files_of(self.out)
        work, fragment = self.root / "source", self.enterprise / "enterprise.yaml"

        def refused(reason: str, *, enterprise: bool = False) -> None:
            with self.assertRaises(pub.InputError) as caught:
                self.pack(work, self.enterprise if enterprise else None)
            self.assertIn(reason, str(caught.exception))
            self.assertEqual(before, files_of(self.out), "拒绝后输出目录变了")

        def fresh() -> None:
            shutil.rmtree(work, ignore_errors=True)
            shutil.copytree(base, work)

        def edit_manifest(change) -> None:
            doc = yaml.safe_load((work / "manifest.yaml").read_text(encoding="utf-8"))
            change(doc)
            (work / "manifest.yaml").write_text(yaml.safe_dump(doc, allow_unicode=True, sort_keys=False), encoding="utf-8")

        story = "base/skills/story/SKILL.md"
        with self.subTest("同号异件"):
            fresh()
            (work / story).write_bytes((work / story).read_bytes() + b"x")
            refused("请换版本号")
        for rel, reason in {
            "knowledge/manifest.yaml": "多出 knowledge", "base/hooks/.adapt/state.json": "本机过程件",
            "base/skills/knowledge-review.md": "过程件", "base/examples/a.md": "项目资产", "base/hooks/a.bak": "过程件",
            "base/.env.local": "凭据", "base/hooks/credentials.json": "凭据", "base/hooks/site.local.yaml": "凭据",
            "base/host-read/reply.json": "测试材料", "base/golden/story.md": "测试材料",
            "adapters/scripts/story.js": "--enterprise",
        }.items():
            with self.subTest(rel):
                fresh()
                (work / rel).parent.mkdir(parents=True, exist_ok=True)
                (work / rel).write_text("x", encoding="utf-8")
                refused(reason)
        entry = lambda doc: doc["bindings"]["project-knowledge-entry"]  # noqa: E731
        for name, change, reason in (
            ("引用缺件", lambda d: d["bindings"]["story-review"].update(ref="base/none.md"), "story-review.ref → base/none.md"),
            ("依赖缺件", lambda d: d["bindings"]["story-validation"]["validation_inputs"].append("base/none.mjs"), "base/none.mjs"),
            ("基础包引用企业文件", lambda d: d["bindings"]["usage-entry"].update(ref="adapters/hooks/p.md"), "基础包不能引用企业文件"),
            ("项目索引没写可缺", lambda d: entry(d).update(indexes=[{"path": "knowledge/manifest.yaml"}]), "optional: true"),
            ("版本号不能解析", lambda d: d.update(version="3.0.0+ent.1"), "版本号不能解析"),
            ("旧时点", lambda d: d["bindings"]["story-review"].update(at="story.review@1"), "已退役的时点 story.review@1"),
            ("解析脚本缺件", lambda d: d["bindings"]["story-write-knowledge"].update(describe="base/none.mjs"), "story-write-knowledge.describe → base/none.mjs"),
            ("解析依赖缺件", lambda d: d["bindings"]["story-write-knowledge"].update(description_inputs=["base/none.mjs"]), "description_inputs → base/none.mjs"),
            ("随包索引缺件", lambda d: entry(d).update(indexes=[{"path": "base/none.yaml"}]), "indexes → base/none.yaml"),
            ("检查默认开启", lambda d: d["bindings"]["story-validation"].update(purpose="check", enabled_by_default=True), "story-validation 是 check"),
        ):
            with self.subTest(name):
                fresh()
                edit_manifest(change)
                refused(reason)
        fresh()
        good = fragment.read_text(encoding="utf-8")
        note = {"at": "project.entry@1", "kind": "knowledge"}
        for name, change, reason in (
            ("改写通用绑定", lambda d: d["bindings"].update({"usage-entry": {**note, "ref": "adapters/x.md"}}), "不能改写通用绑定：usage-entry"),
            ("多余的键", lambda d: d.update(description="企业版"), "多出 description"),
            ("两种包同号", lambda d: d.update(version=yaml.safe_load((base / "manifest.yaml").read_text(encoding="utf-8"))["version"]), "必须不同号"),
            ("企业引用缺件", lambda d: d["bindings"].update({"story-extra": {**note, "ref": "adapters/none.md"}}), "adapters/none.md"),
            ("上传默认开启", lambda d: d["bindings"]["story-archive-action"].update(purpose="external_write", enabled_by_default=True), "story-archive-action 是 external_write"),
            ("规则默认开启却非必需", lambda d: d["bindings"]["story-policy"].pop("required"), "须同时写 required: true"),
            ("企业片段沿用旧时点", lambda d: d["bindings"]["story-archive-action"].update(at="component-design.after_design_completion@1"), "story-archive-action 用了宿主已退役的时点"),
            ("缺政策", lambda d: d["bindings"].pop("story-policy"), "缺企业政策绑定 story-policy"),
            ("认不出企业层", lambda d: (d.pop("bindings"), d.pop("indexes")), "没有任何绑定或索引指向 adapters/"),
        ):
            with self.subTest(name):
                doc = yaml.safe_load(good)
                change(doc)
                fragment.write_text(yaml.safe_dump(doc, allow_unicode=True, sort_keys=False), encoding="utf-8")
                refused(reason, enterprise=True)
        fragment.write_text(good, encoding="utf-8")
        script, catalog = self.enterprise / "adapters/scripts/story.js", self.enterprise / "adapters/knowledge/manifest.yaml"
        for name, file, text, reason in (
            ("缺识别脚本", script, None, "缺企业识别脚本"),
            ("旧版脚本没有识别", script, "module.exports = {};\n", "导出 identify()"),
            ("加载就有输出", script, "console.log('hi'); exports.identify = () => ({ system: false });\n", "安静加载"),
            ("加载就退出进程", script, "exports.identify = () => ({ system: false }); process.exit(0);\n", "安静加载"),
            ("缺知识清单", catalog, None, "缺企业知识清单"),
            ("知识清单夹带登记", catalog, "entries: []\nadapted_for: 3.0.0\n", "只许 entries"),
            ("启用原件没随包", catalog, "entries: [{path: none.md, enabled: true}, {path: off.md, enabled: false}]\n", "adapters/knowledge/none.md"),
        ):
            with self.subTest(name):
                kept = file.read_bytes()
                file.unlink() if text is None else file.write_text(text, encoding="utf-8")
                refused(reason, enterprise=True)
                file.write_bytes(kept)
        with self.subTest("基础包与旁边的记录不一致"):
            (base / story).write_bytes((base / story).read_bytes() + b"x")
            with self.assertRaisesRegex(pub.InputError, "内容被改过"):
                self.pack(base, self.enterprise)

        # 没有项目知识不算缺件；同目录的其他企业文件不读也不报错；两处索引合在同一个入口下
        fresh()
        edit_manifest(lambda d: (d.update(version="9.0.0"), entry(d).update(indexes=[{"path": "knowledge/manifest.yaml", "optional": True}])))
        (self.enterprise / "notes.local.md").write_text("内网笔记", encoding="utf-8")
        fragment.write_text(good.replace("3.0.0.1-rc.1", "9.0.0.1") + "indexes: [{path: adapters/knowledge/manifest.yaml}]\n", encoding="utf-8")
        merged = yaml.safe_load((Path(self.pack(work, self.enterprise)["package"]) / "manifest.yaml").read_text(encoding="utf-8"))
        self.assertEqual(["adapters/knowledge/manifest.yaml", "knowledge/manifest.yaml"], [i["path"] for i in entry(merged)["indexes"]])

    def test_packages_carry_no_batch_numbers_or_case_answers(self) -> None:
        """两种包都给别的工程用：不带批次号、验收编号、被测单据和用例名。"""
        marks = re.compile(r"(?<![A-Za-z0-9_/.#-])(?:[SVR]\d{2}|[QMD]\d{1,2}|F\d)(?![0-9A-Za-z_.-])|(?:返修|修订)\s*\d|ISSUE-\d+|AR9000\d|car-key-sharing|auto-topup")
        base = Path(self.pack(self.source)["package"])
        full = Path(self.pack(base, self.enterprise)["package"])
        self.assertTrue(marks.search("见 S09 的说明") and marks.search("按（V02）核"), "检查本身要认得出")
        found = [f"{rel}: {hit[0]}" for rel, body in files_of(full).items() if not rel.endswith((".docx", ".png"))
                 for hit in marks.finditer(body.decode("utf-8"))]
        self.assertEqual([], found)

    @unittest.skipUnless(HOST_READS_PUBLICLY, AWAITING_HOST)
    def test_the_receipt_separates_installed_retained_and_effective(self) -> None:
        full = self.root / "full"
        pub.pack_external_base(self.source, self.root / "base")
        pub.pack_full(self.root / "base", self.enterprise, full)
        real = subprocess.run

        def interrupted(cmd, *a, **k):
            return subprocess.CompletedProcess(cmd, 1, "", "安装进程被中断") if "install" in cmd else real(cmd, *a, **k)

        with mock.patch.object(pub.subprocess, "run", interrupted):
            stopped = pub.install_extension(full, self.target)
        self.assertEqual("write_failed", stopped.status, "中断不能报已装")
        self.assertFalse((self.target / ".extension-install").exists())
        first = pub.install_extension(full, self.target)
        self.assertEqual(("installed", []), (first.status, first.retained), first.problems)
        self.assertTrue({"AGENTS.md", "CLAUDE.md"} <= set(first.written))
        again = pub.install_extension(full, self.target)
        self.assertEqual(("installed", []), (again.status, again.written), "重入不重复写入")

        # 人工改过入口段与一处宿主桥：保留原件，回执分别写明保留了什么、是否仍可达
        agents, bridge = self.target / "AGENTS.md", self.target / ".opencode/skill/story/SKILL.md"
        text = agents.read_text(encoding="utf-8")
        mark = text.index("instance-extension:EXTENSION_SKILL_SECTION")
        agents.write_text(text[:mark] + text[mark:].replace("-->", "-->\n人工补充的一行", 1), encoding="utf-8")
        kept = agents.read_bytes()
        entry_only = pub.install_extension(full, self.target)
        self.assertEqual(("installed", ["AGENTS.md"], []),
                         (entry_only.status, entry_only.retained, entry_only.effective["problems"]), entry_only.problems)
        self.assertEqual(kept, agents.read_bytes())
        bridge.write_text(bridge.read_text(encoding="utf-8") + "\n人工改过\n", encoding="utf-8")
        broken = pub.install_extension(full, self.target)
        self.assertEqual("installed", broken.status, "已装与是否生效是两件事")
        self.assertEqual(["AGENTS.md", ".opencode/skill/story/SKILL.md"], [p.replace("\\", "/") for p in broken.retained])
        self.assertEqual("missing_bridge", broken.effective["status"], broken.effective)
        self.assertTrue(any("未生效" in w for w in broken.warnings), broken.warnings)
