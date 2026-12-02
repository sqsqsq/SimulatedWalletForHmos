"""三方发行与 2.0 就地适配边界：`devops/base/` 零替身、`devops/adapters/` 归业务、宿主入口/忽略规则/1.x 退场拒绝与写前保护。

2.0.8 起外网通用机制发行包只含 `devops/manifest.yaml` 与 `devops/base/`（零 Demo 替身），由 Framework 原生
`extension.ts install` 安装与物化唯一顶层 `/story` 宿主桥；业务侧自行在 `<ext>/devops/adapters/` 与
`<ext>/devops/knowledge/` 维护真实对接实现与业务知识，`adapt-scan.mjs` 在目标工程内就地运行，不碰业务资产。

本文件锁：
  · `devops/base/` 首装不带对接替身；`--apply` 不覆盖业务 `devops/adapters/`；
  · 演进记录解析严格拒绝缩进子项与缺块标签（写前停，零写入）；
  · 坏宿主入口、CRLF 业务知识清单、`.gitignore` 覆盖与父目录阻断、`lifecycle_hooks_enabled: false`、目标知识登记错误；
  · 宿主入口跟随目标 `materialized_adapters` 且按 S41 单桥合同只物化 `story` 指向 `devops/base/skills/story/SKILL.md`；
  · 1.9.8 旧混装仓与已退出的 1.x `entries.mjs --action materialize` 均写前拒绝、零写入。
"""
from __future__ import annotations

import atexit
import io
import json
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path
import yaml
from ext_workspace import (
    DEV_BASE,
    DEV_SOURCE,
    REPO_ROOT,
    change_versions,
    copy_host_entries,
    git_init_excluding_framework,
    installed_package,
    link_framework,
)

sys.path.insert(0, str(REPO_ROOT / "test" / "scripts"))
import publish_to_demo  # noqa: E402

PKG_ROOT = installed_package()
PKG_EXT = PKG_ROOT / "doc" / "extensions"
PKG_DEVOPS = PKG_EXT / "devops"
ENTRIES_REF = DEV_BASE / "skills" / "story-adaptation" / "scripts" / "entries.mjs"
ADAPTERS = "doc/extensions/devops/adapters/scripts"
DEMO = REPO_ROOT / "demo"
#: 1.9.8 真实 demo 原件所在提交（验证 2.0.8 显式拒绝旧 1.x 混装仓且零写入）
LEGACY_DEMO_COMMIT = "6735fc79"


def _extract_legacy_demo_198() -> Path:
    root = Path(tempfile.mkdtemp(prefix="story-legacy-demo-198-"))
    atexit.register(shutil.rmtree, root, True)
    arc = subprocess.run(
        ["git", "-C", str(REPO_ROOT), "archive", LEGACY_DEMO_COMMIT, "--",
         "demo/doc/extensions", "demo/.gitignore", "demo/AGENTS.md", "demo/CLAUDE.md",
         "demo/.agents", "demo/.cac", "demo/.claude", "demo/.codex", "demo/.cursor", "demo/.opencode"],
        check=True, capture_output=True,
    )
    with tarfile.open(fileobj=io.BytesIO(arc.stdout), mode="r:*") as tf:
        for m in tf.getmembers():
            if not m.name.startswith("demo/"):
                continue
            rel = m.name[len("demo/"):]
            if not rel:
                continue
            dst = root / rel
            if m.isdir():
                dst.mkdir(parents=True, exist_ok=True)
            elif m.isfile():
                dst.parent.mkdir(parents=True, exist_ok=True)
                dst.write_bytes(tf.extractfile(m).read())
    return root


LEGACY_DEMO = _extract_legacy_demo_198()
LEGACY_ENTRIES = tuple(b["target"] for b in yaml.safe_load(
    (LEGACY_DEMO / "doc/extensions/manifest.yaml").read_text(encoding="utf-8"))["provides"].get("bridges", []))


class InPlaceAdaptCase(unittest.TestCase):
    """目标仓已通过 2.0 原生安装 `doc/extensions/devops/`，在目标内就地运行 `adapt-scan.mjs`。"""

    def setUp(self) -> None:  # noqa: D102
        for tool in ("node", "git"):
            if shutil.which(tool) is None:
                self.skipTest(f"环境里没有 {tool}")
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)

    def blank_repo(self, project: str, adapters: list[str] | None = None) -> Path:
        """一个接入了被测 Framework、已原生安装 2.0 `devops` 插件但尚未 `--apply`（无业务知识与对接）的新仓，已提交。"""
        at = self.root / project
        at.mkdir(parents=True)
        config = json.loads((DEMO / "framework.config.json").read_text(encoding="utf-8"))
        config["project_name"] = project
        if adapters is not None:
            config["materialized_adapters"] = adapters
        (at / "framework.config.json").write_text(json.dumps(config, ensure_ascii=False), encoding="utf-8")
        link_framework(at)
        (at / ".gitignore").write_text("doc/features/**/AR/story-src/drafts/\n", encoding="utf-8")
        if adapters is None:
            shutil.copytree(PKG_EXT, at / "doc" / "extensions",
                            ignore=shutil.ignore_patterns("__pycache__", ".adapt", ".adapt-*"))
            copy_host_entries(PKG_ROOT, at)
        else:
            res = publish_to_demo.install_extension(DEV_SOURCE, at)
            self.assertEqual("installed", res.status, res.problems)
        self.commit(at, "baseline 2.0 installed")
        return at

    def legacy_repo(self, project: str = "Legacy") -> Path:
        """一个装着 1.9.8 混装布局的目标仓（无 2.0 devops/manifest.yaml）。"""
        at = self.root / project
        at.mkdir(parents=True)
        config = json.loads((DEMO / "framework.config.json").read_text(encoding="utf-8"))
        config["project_name"] = project
        (at / "framework.config.json").write_text(json.dumps(config, ensure_ascii=False), encoding="utf-8")
        link_framework(at)
        shutil.copytree(LEGACY_DEMO / "doc" / "extensions", at / "doc" / "extensions",
                        ignore=shutil.ignore_patterns("__pycache__"))
        for rel in (*LEGACY_ENTRIES, ".gitignore", "AGENTS.md", "CLAUDE.md"):
            (at / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(LEGACY_DEMO / rel, at / rel)
        self.commit(at, "1.9.8 legacy baseline")
        return at

    def entries(self, at: Path, action: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            ["node", str(ENTRIES_REF), "--project-root", str(at), "--action", action],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300,
        )

    def snapshot(self, at: Path) -> dict[str, bytes]:
        return {p.relative_to(at).as_posix(): p.read_bytes() for p in at.rglob("*")
                if p.is_file() and not {".git", "framework"} & set(p.relative_to(at).parts)}

    def commit(self, at: Path, message: str) -> None:
        run = lambda *a: subprocess.run(["git", "-C", str(at), *a], capture_output=True,
                                        text=True, encoding="utf-8", timeout=120)
        if not (at / ".git").exists():
            git_init_excluding_framework(at)
        run("add", "-A")
        run("-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", message)

    def adapt(self, mode: str, target: Path, *extra: str) -> subprocess.CompletedProcess:
        scan = target / "doc" / "extensions" / "devops" / "base" / "skills" / "story-adaptation" / "scripts" / "adapt-scan.mjs"
        if not scan.is_file():
            scan = DEV_BASE / "skills" / "story-adaptation" / "scripts" / "adapt-scan.mjs"
            return subprocess.run(
                ["node", str(scan), mode, "--target", str(target), *extra],
                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300,
            )
        return subprocess.run(
            ["node", str(scan), mode, *extra],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300,
        )

    def out(self, proc: subprocess.CompletedProcess) -> str:
        return ((proc.stdout or "") + (proc.stderr or "")).strip()

    def write_adapters(self, at: Path, mark: str) -> None:
        d = at / ADAPTERS
        d.mkdir(parents=True, exist_ok=True)
        for name in ("story.js", "token.js"):
            (d / name).write_text(f"// {mark}\nmodule.exports = {{ who: '{mark}-{name}' }};\n", encoding="utf-8")

    def adapter_text(self, at: Path, name: str = "story.js") -> str:
        f = at / ADAPTERS / name
        return f.read_text(encoding="utf-8") if f.is_file() else ""

    def status_json(self, target: Path) -> dict:
        proc = self.adapt("--status", target)
        self.assertIn(proc.returncode, (0, 1), self.out(proc))
        return json.loads(proc.stdout)

    def set_plugin_version(self, target: Path, version: str) -> None:
        manifest = target / "doc/extensions/devops/manifest.yaml"
        rows = [f'version: "{version}"' if l.startswith("version:") else l
                for l in manifest.read_text(encoding="utf-8").split("\n")]
        manifest.write_text("\n".join(rows), encoding="utf-8")
        self.commit(target, f"装的是 {version}")


class BasePackageAndAdapterOwnership(InPlaceAdaptCase):
    """通用包零替身；业务 `devops/adapters/` 由业务仓维护、升级与 `--apply` 永不覆盖。"""

    def test_a_base_install_does_not_hand_over_stand_ins(self) -> None:
        target = self.blank_repo("BizA")
        proc = self.adapt("--apply", target)
        self.assertEqual(0, proc.returncode, self.out(proc))
        self.assertFalse((target / ADAPTERS).exists(), "通用包把对接替身装进业务仓了")
        self.assertFalse((target / "doc/extensions/devops/base/skills/story/scripts/adapters").exists())
        self.assertTrue((target / "doc/extensions/devops/base/skills/story/scripts/core").is_dir())
        chk = self.adapt("--check", target)
        self.assertEqual(1, chk.returncode, "缺真实对接层时 --check 不应通过")
        self.assertIn("story.js", self.out(chk))

    def test_a_base_upgrade_never_overwrites_business_adapters(self) -> None:
        target = self.blank_repo("BizA")
        self.adapt("--apply", target)
        self.write_adapters(target, "BizA 的真实现")
        self.commit(target, "自己实现对接层")

        proc = self.adapt("--apply", target)
        self.assertEqual(0, proc.returncode, self.out(proc))
        self.assertIn("BizA 的真实现", self.adapter_text(target))
        self.assertEqual("present", self.status_json(target)["target"]["adapters"]["status"])

    def test_a_business_repo_carries_no_stand_in_mark(self) -> None:
        target = self.blank_repo("BizA")
        self.adapt("--apply", target)
        text = (target / "doc" / "extensions" / "devops" / "manifest.yaml").read_text(encoding="utf-8")
        self.assertNotIn("adapters:", text)
        self.assertNotIn("adapted_for:", text)
        self.assertFalse((target / "doc" / "extensions" / "adaptation.yaml").exists())
        biz = yaml.safe_load((target / "doc" / "extensions" / "devops" / "knowledge" / "manifest.yaml").read_text(encoding="utf-8"))
        self.assertNotIn("adapted_for", biz)


class TheAdapterBlocks(InPlaceAdaptCase):
    """演进块：未适配目标拿到知识与对接层两块；坏演进记录写前停。"""

    def test_an_unadapted_target_gets_every_block(self) -> None:
        target = self.blank_repo("BizA")
        proc = self.adapt("--apply", target)
        self.assertEqual(0, proc.returncode, self.out(proc))
        got = self.status_json(target)
        self.assertIsNone(got["target"]["adapted_for"])
        self.assertEqual({"知识", "对接层"}, set(got["items"]), "跟进只有知识与对接层两块")
        for block, items in got["items"].items():
            with self.subTest(block=block):
                self.assertTrue(items, f"{block} 一条都没列")
        self.assertTrue(any(i.startswith("1.9.4：") for i in got["items"]["对接层"]))
        self.assertEqual(change_versions(PKG_DEVOPS, "知识")[0], got["items"]["知识"][0].split("：", 1)[0],
                         "知识没从最早一节（基线）列起")

    def test_the_installed_version_is_a_fact_not_a_filter(self) -> None:
        target = self.blank_repo("BizA")
        self.adapt("--apply", target)
        self.set_plugin_version(target, "1.9.6")
        got = self.status_json(target)
        self.assertEqual("1.9.6", got["target"]["version"])
        self.assertEqual({"知识", "对接层"}, set(got["items"]))
        self.assertTrue(any(i.startswith("1.9.5：") for i in got["items"]["知识"]), "按装的版本筛掉了知识条目")

    def test_an_indented_sub_item_stops_before_writing(self) -> None:
        target = self.blank_repo("BizA")
        changes = target / "doc/extensions/devops/base/skills/story-adaptation/reference/upgrade-changes.md"
        changes.write_text(changes.read_text(encoding="utf-8") + "  - 缩进的子项\n", encoding="utf-8")
        proc = self.adapt("--apply", target)
        self.assertEqual(2, proc.returncode, self.out(proc))
        self.assertIn("不用子项", self.out(proc))

    def test_an_entry_without_a_block_stops_before_writing(self) -> None:
        target = self.blank_repo("BizA")
        changes = target / "doc/extensions/devops/base/skills/story-adaptation/reference/upgrade-changes.md"
        changes.write_text(changes.read_text(encoding="utf-8") + "- 没标块的一条\n", encoding="utf-8")
        before = self.snapshot(target)
        proc = self.adapt("--apply", target)
        self.assertEqual(2, proc.returncode, self.out(proc))
        self.assertIn("没有块标签", self.out(proc))
        self.assertEqual(before, self.snapshot(target), "停之前已经写过盘了")


class HostBridgesAndLineEndings(InPlaceAdaptCase):
    def test_a_broken_bridge_is_caught(self) -> None:
        target = self.blank_repo("BizA")
        self.adapt("--apply", target)
        self.commit(target, "装好")
        (target / ".cac" / "commands" / "story.md").write_text("坏掉的内容\n", encoding="utf-8")
        proc = self.adapt("--check", target)
        self.assertEqual(1, proc.returncode, "宿主入口被改坏却判通过了")
        self.assertIn(".cac/commands/story.md", self.out(proc))

    def test_crlf_in_the_manifest_is_not_a_failure(self) -> None:
        target = self.blank_repo("BizA")
        self.write_adapters(target, "BizA")
        self.adapt("--apply", target)
        manifest = target / "doc" / "extensions" / "devops" / "knowledge" / "manifest.yaml"
        raw = manifest.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
        manifest.write_bytes(raw)
        proc = self.adapt("--check", target)
        self.assertEqual(0, proc.returncode, self.out(proc))


class WhatTheTargetGets(InPlaceAdaptCase):
    """目标工程拿到什么：忽略规则、知识登记核对、宿主入口、生命周期钩子提醒，发布说明不随行。"""

    def test_it_adds_nothing_to_a_gitignore_that_already_covers_the_drafts(self) -> None:
        target = self.blank_repo("BizA")
        self.write_adapters(target, "BizA")
        (target / ".gitignore").write_text("doc/features/\nbuild/\n", encoding="utf-8")
        self.commit(target, "需求目录整个不入库")

        proc = self.adapt("--apply", target)
        self.assertEqual(0, proc.returncode, self.out(proc))
        gi_lines = [l for l in (target / ".gitignore").read_text(encoding="utf-8").splitlines() if l.strip()]
        self.assertEqual(["doc/features/", "build/", "/doc/usage.json.lock", "/doc/.usage.json.*.tmp"],
                         gi_lines, "已经被挡住了还往 .gitignore 里加")
        self.assertEqual(0, self.adapt("--check", target).returncode)

    def git_add_takes(self, target: Path, rel: str) -> bool:
        path = target / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        if not path.exists():
            path.write_text("{}\n", encoding="utf-8")
        return subprocess.run(["git", "-C", str(target), "add", "--dry-run", rel], capture_output=True,
                              text=True, encoding="utf-8").returncode == 0

    def test_the_usage_record_can_be_added_and_its_work_files_cannot(self) -> None:
        target = self.blank_repo("BizU")
        self.write_adapters(target, "BizU")
        (target / ".gitignore").write_text("doc/*\n!doc/features/\n", encoding="utf-8")
        self.commit(target, "doc 下的文件默认不入库")
        self.assertFalse(self.git_add_takes(target, "doc/usage.json"), "前提不成立：规则本来就没挡住")
        (target / "doc" / "usage.json").unlink()
        self.assertNotEqual(0, self.adapt("--check", target).returncode, "挡住了却说核对通过")
        proc = self.adapt("--apply", target)
        self.assertEqual(0, proc.returncode, self.out(proc))
        self.assertTrue(self.git_add_takes(target, "doc/usage.json"), "放行之后普通 git add 仍纳入不了")
        for rel in ("doc/features/AR1/.usage-input.json", "doc/features/.usage-state.json",
                    "doc/usage.json.lock", "doc/.usage.json.123.tmp"):
            with self.subTest(rel):
                self.assertFalse(self.git_add_takes(target, rel), f"{rel} 没被挡住")
        check = self.adapt("--check", target)
        self.assertEqual(0, check.returncode, self.out(check))

    def test_disabled_lifecycle_hooks_are_named_and_left_as_the_target_set_them(self) -> None:
        target = self.blank_repo("BizH")
        self.write_adapters(target, "BizH")
        self.assertEqual(0, self.adapt("--apply", target).returncode)
        self.commit(target, "装好")
        on = self.adapt("--check", target)
        self.assertEqual(0, on.returncode, self.out(on))
        self.assertNotIn("采集限制", self.out(on))
        cfg_file = target / "framework.config.json"
        cfg = json.loads(cfg_file.read_text(encoding="utf-8"))
        cfg_file.write_text(json.dumps({**cfg, "lifecycle_hooks_enabled": False}, ensure_ascii=False), encoding="utf-8")
        off = self.adapt("--check", target)
        self.assertIn("采集限制", off.stdout, "钩子被关了，检查却和开着时一样")
        self.assertIn("lifecycle_hooks_enabled", off.stdout)
        self.commit(target, "目标关掉生命周期钩子")
        applied = self.adapt("--apply", target)
        self.assertIn("采集限制", applied.stdout, self.out(applied))
        self.assertIs(False, json.loads(cfg_file.read_text(encoding="utf-8"))["lifecycle_hooks_enabled"], "adapt 改了目标的设置")
        hook = target / "doc" / "extensions" / "devops" / "base" / "hooks" / "shared" / "usage.mjs"
        hook.unlink()
        missing = self.adapt("--check", target)
        self.assertNotEqual(0, missing.returncode)
        self.assertIn("usage.mjs", self.out(missing))
        shutil.copy2(DEV_BASE / "hooks" / "shared" / "usage.mjs", hook)
        cfg_file.write_text(json.dumps({**cfg, "lifecycle_hooks_enabled": True}, ensure_ascii=False), encoding="utf-8")
        back = self.adapt("--check", target)
        self.assertEqual(0, back.returncode, self.out(back))
        self.assertNotIn("采集限制", self.out(back))

    def test_a_parent_directory_rule_is_named_not_papered_over(self) -> None:
        target = self.blank_repo("BizV")
        (target / ".gitignore").write_text("doc/\n", encoding="utf-8")
        self.commit(target, "doc 整个不入库")
        proc = self.adapt("--apply", target)
        self.assertIn("仍被 .gitignore:1:doc/", self.out(proc))
        check = self.adapt("--check", target)
        self.assertNotEqual(0, check.returncode)
        self.assertIn("使用记录 doc/usage.json 被", self.out(check))

    def test_a_target_knowledge_registration_framework_rejects_stops_before_writing(self) -> None:
        target = self.blank_repo("BizBadK")
        self.adapt("--apply", target)
        biz = target / "doc" / "extensions" / "devops" / "knowledge" / "manifest.yaml"
        biz.write_text("entries:\n  - {path: facts/gone.md, enabled: true}\n", encoding="utf-8")
        self.commit(target, "目标登记了一份不存在的知识")
        chk = self.adapt("--check", target)
        self.assertEqual(1, chk.returncode, self.out(chk))
        self.assertIn("facts/gone.md", self.out(chk))

    def test_an_edited_entry_file_is_caught_by_entries_check(self) -> None:
        target = self.blank_repo("BizA")
        bridge = target / ".claude" / "commands" / "story.md"
        bridge.write_text(bridge.read_text(encoding="utf-8") + "\n## 手改残留\n", encoding="utf-8")
        self.commit(target, "人在宿主入口桥里手改了一节")
        chk = self.entries(target, "check")
        self.assertNotEqual(0, chk.returncode, self.out(chk))
        self.assertIn(".claude/commands/story.md", self.out(chk))

    def test_the_entry_files_follow_the_targets_hosts(self) -> None:
        target = self.blank_repo("BizA", adapters=["claude"])
        self.write_adapters(target, "BizA")
        self.assertFalse((target / "AGENTS.md").exists())
        proc = self.adapt("--apply", target)
        self.assertEqual(0, proc.returncode, self.out(proc))
        self.assertFalse((target / "AGENTS.md").exists(), "替目标加了它不用的宿主入口")
        self.assertTrue((target / ".claude" / "commands" / "story.md").is_file())
        self.assertFalse((target / ".codex").exists(), "替目标物化了它不用的宿主")
        check = self.adapt("--check", target)
        self.assertEqual(0, check.returncode, self.out(check))

    def test_the_packages_release_notes_do_not_travel(self) -> None:
        target = self.blank_repo("BizA")
        self.adapt("--apply", target)
        manifest = target / "doc" / "extensions" / "devops" / "manifest.yaml"
        head = manifest.read_text(encoding="utf-8").split("version:", 1)[0]
        self.assertNotIn("#", head, "包的演进记录跟着装进目标了")


class IdentityAndUpgrade(InPlaceAdaptCase):
    def test_the_version_follows_the_package(self) -> None:
        target = self.blank_repo("BizA")
        self.adapt("--apply", target)
        pkg = (DEV_SOURCE / "devops" / "manifest.yaml").read_text(encoding="utf-8")
        version = next(l for l in pkg.splitlines() if l.startswith("version:"))
        self.assertIn(version, (target / "doc" / "extensions" / "devops" / "manifest.yaml").read_text(encoding="utf-8"))

    def test_every_skill_gets_a_framework_owned_entry_pointing_to_base(self) -> None:
        """S41 单桥合同：2.0 插件对外只公布顶层 `story` Skill，宿主入口指向 `doc/extensions/devops/base/skills/story/SKILL.md`。"""
        target = self.blank_repo("Fresh")
        proc = self.adapt("--apply", target)
        self.assertEqual(0, proc.returncode, self.out(proc))
        skills = yaml.safe_load((DEV_SOURCE / "devops" / "manifest.yaml").read_text(encoding="utf-8"))["provides"]["skills"]
        self.assertEqual(["story"], sorted(skills.keys()))
        for rel in (".claude/commands/story.md", ".opencode/skill/story/SKILL.md", ".codex/skills/story/SKILL.md"):
            with self.subTest(entry=rel):
                text = (target / rel).read_text(encoding="utf-8")
                self.assertIn("agent-maison:instance-extension-bridge", text)
                self.assertIn("doc/extensions/devops/base/skills/story/SKILL.md", text)
        for internal in ("story-adaptation", "story-stats", "story-knowledge"):
            self.assertFalse((target / ".claude" / "commands" / f"{internal}.md").exists(), f"内部 Skill {internal} 被误物化为顶层命令")

    def test_a_1x_install_is_rejected_without_writing(self) -> None:
        """2.0.8 退场旧 1.x 就地升级：遇到 1.9.8 混装仓直接报错并零写入，提示清理后走原生 extension.ts install。"""
        target = self.legacy_repo()
        before = self.snapshot(target)
        proc = self.adapt("--apply", target)
        self.assertEqual(2, proc.returncode, self.out(proc))
        self.assertIn("devops/manifest.yaml", self.out(proc))
        self.assertEqual(before, self.snapshot(target), "拒绝旧 1.x 仓之前写了盘")

    def test_entries_materialize_is_retired_in_2_0(self) -> None:
        """2.0.8 退场旧 entries.mjs --action materialize，仅保留只读 check。"""
        target = self.blank_repo("BizRetire")
        before = self.snapshot(target)
        proc = self.entries(target, "materialize")
        self.assertEqual(2, proc.returncode, self.out(proc))
        self.assertIn("已退出旧 1.x --action materialize", self.out(proc))
        self.assertEqual(before, self.snapshot(target), "拒绝退场命令前写了盘")


if __name__ == "__main__":
    unittest.main()
