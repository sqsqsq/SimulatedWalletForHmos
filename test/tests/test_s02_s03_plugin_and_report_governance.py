"""S02 插件提供方交付物与 S02/S03 临时目录/正式独审报告/业务知识清单独立治理测试。"""
from __future__ import annotations

import atexit
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "test" / "scripts"))
import publish_to_demo  # noqa: E402

DEV_EXT = REPO_ROOT / "extensions"
DEV_DEVOPS = DEV_EXT / "devops"
FW_SRC = REPO_ROOT / "demo" / "framework"
LEGACY_DEMO_COMMIT = "860cf4e2"
_LEGACY_DEMO_TMP = tempfile.TemporaryDirectory(prefix="s03-legacy-demo-ext-")
atexit.register(_LEGACY_DEMO_TMP.cleanup)


def _extract_legacy_demo_ext() -> Path:
    """从保留的历史 1.x 基线提交 860cf4e2 提取 demo/doc/extensions，仓内 demo 切 2.0 后旧布局回归仍恒测真实旧对象。"""
    dest = Path(_LEGACY_DEMO_TMP.name) / "demo" / "doc" / "extensions"
    if dest.is_dir():
        return dest
    raw = subprocess.check_output(
        ["git", "archive", "--format=tar", LEGACY_DEMO_COMMIT, "demo/doc/extensions"],
        cwd=str(REPO_ROOT),
    )
    with tarfile.open(fileobj=io.BytesIO(raw), mode="r:") as tf:
        tf.extractall(_LEGACY_DEMO_TMP.name)
    return dest


DEMO_EXT = _extract_legacy_demo_ext()


def _run(cmd: list[str], cwd: Path) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, cwd=str(cwd), capture_output=True, text=True, encoding="utf-8", errors="replace", check=False)


def _ext_run(repo: Path, *args: str) -> subprocess.CompletedProcess:
    harness = repo / "framework" / "harness"
    ts_reg = str(harness / "node_modules" / "ts-node" / "register" / "transpile-only")
    return _run(["node", "-r", ts_reg, "scripts/extension.ts", *args, "--project-root", str(repo), "--json"], harness)


def _link_fw(target: Path) -> None:
    dst = target / "framework"
    if dst.exists():
        return
    if os.name == "nt":
        subprocess.run(["cmd", "/c", "mklink", "/J", str(dst), str(FW_SRC)], check=True, capture_output=True)
    else:
        dst.symlink_to(FW_SRC, target_is_directory=True)


def _init_git_target(root: Path) -> None:
    root.mkdir(parents=True, exist_ok=True)
    _link_fw(root)
    (root / "framework.config.json").write_text(json.dumps({
        "schema_version": "2.0", "project_name": "IsoTarget", "profile": "hmos-app", "workflow": "full",
        "materialized_adapters": ["dsh", "opencode"],
        "paths": {"extension_dir": "doc/extensions", "features_dir": "doc/features"},
    }, indent=2) + "\n", encoding="utf-8")
    _run(["git", "init", "-b", "main"], root)
    _run(["git", "config", "core.autocrlf", "false"], root)
    _run(["git", "config", "user.email", "t@example.local"], root)
    _run(["git", "config", "user.name", "Test"], root)
    _run(["git", "add", "framework.config.json"], root)
    _run(["git", "commit", "-m", "init"], root)


def _dev_version() -> str:
    return str(yaml.safe_load((DEV_DEVOPS / "manifest.yaml").read_text(encoding="utf-8"))["version"])


class S02ProviderAndPackagingTests(unittest.TestCase):

    def test_native_install_bridges_survive_removal_of_staged_source(self) -> None:
        import re  # noqa: PLC0415

        with tempfile.TemporaryDirectory(prefix="s02-install-") as td:
            td_path = Path(td)
            target = td_path / "host"
            _init_git_target(target)
            config = target / "framework.config.json"
            settings = json.loads(config.read_text(encoding="utf-8"))
            settings["materialized_adapters"] = ["opencode"]
            config.write_text(json.dumps(settings), encoding="utf-8")

            def tree(base: Path, only: tuple[str, ...] | None = None) -> dict[str, bytes]:
                return {p.relative_to(base).as_posix(): p.read_bytes() for p in sorted(base.rglob("*"))
                        if p.is_file() and (only is None or p.relative_to(base).parts[0] in only)}

            # 1) Framework 真实发包与安装：外网发行件放进工程内的 staging，走原生 init + install
            staging = target / ".extension-install" / "devops"
            packed = publish_to_demo.pack_external_base(DEV_EXT, staging)
            r_init = _ext_run(target, "init")
            self.assertEqual(0, r_init.returncode, r_init.stdout + r_init.stderr)
            r_inst = _ext_run(target, "install", "--source", str(staging))
            self.assertEqual(0, r_inst.returncode, r_inst.stdout + r_inst.stderr)
            receipt = json.loads(r_inst.stdout)
            installed = next(i for i in receipt["inspection"]["installations"] if i["ability"] == "devops")
            self.assertEqual((_dev_version(), "enabled"), (installed["version"], installed["state"]))
            ext = target / "doc" / "extensions"
            devops = ext / "devops"
            self.assertEqual(".extension-install/devops", yaml.safe_load((ext / "manifest.yaml").read_text(encoding="utf-8"))
                             ["plugins"]["devops"]["source"])

            # 2) 交付字节：已装插件树与发行件逐文件同字节、不多不少（包里没有替身对接或知识）
            self.assertEqual(sorted(packed), sorted(tree(devops)))
            for rel in packed:
                self.assertEqual((staging / rel).read_bytes(), (devops / rel).read_bytes(), rel)
            skills = yaml.safe_load((devops / "manifest.yaml").read_text(encoding="utf-8"))["provides"]["skills"]
            for skill, path in skills.items():
                bridge = target / ".opencode/skill" / skill / "SKILL.md"
                self.assertIn(f"doc/extensions/devops/{path}", bridge.read_text(encoding="utf-8"))

            # 3) 目标自有物：业务知识与对接脚本就位后再装一次，安装不覆盖它们
            shutil.copytree(REPO_ROOT / "demo" / "doc" / "extensions" / "devops" / "knowledge", devops / "knowledge")
            shutil.copytree(REPO_ROOT / "demo" / "doc" / "extensions" / "devops" / "adapters", devops / "adapters")
            own = tree(devops, ("knowledge", "adapters"))
            r_again = _ext_run(target, "install", "--source", str(staging))
            self.assertEqual(0, r_again.returncode, r_again.stdout + r_again.stderr)
            self.assertEqual("enabled", next(i for i in json.loads(r_again.stdout)["inspection"]["installations"]
                                             if i["ability"] == "devops")["state"])
            self.assertEqual(own, tree(devops, ("knowledge", "adapters")), "安装覆盖了目标自有的知识或对接")

            # 4) 移走 staging：按物化出来的宿主桥实际运行，交付字节仍与发行件一致
            shutil.rmtree(target / ".extension-install")
            self.assertFalse((target / ".extension-install").exists())
            bridge = target / ".opencode" / "skill" / "story" / "SKILL.md"
            m_src = re.search(r'"sourceRel"\s*:\s*"([^"]+)"', bridge.read_text(encoding="utf-8"))
            self.assertIsNotNone(m_src, bridge.read_text(encoding="utf-8"))
            source_rel = m_src.group(1)
            self.assertEqual("doc/extensions/devops/base/skills/story/SKILL.md", source_rel)
            skill_txt = (target / Path(*source_rel.split("/"))).read_text(encoding="utf-8")
            m_cli = re.search(r"(node\s+<ext>/devops/base/skills/story/scripts/core/story-cli\.mjs)\s+<子命令>\s+--feature\s+<编号>", skill_txt)
            m_status = re.search(r"(node\s+<ext>/devops/base/skills/story/scripts/core/story-cli\.mjs\s+status\s+--feature\s+<编号>\s+--json)", skill_txt)
            self.assertTrue(m_cli and m_status, "正文缺少 story-cli 主入口或 status 原命令")
            ext_dir = json.loads(config.read_text(encoding="utf-8")).get("paths", {}).get("extension_dir") or "doc/extensions"
            cmd_next = m_cli.group(1).replace("<ext>", ext_dir).split() + ["next", "--feature", "LOCAL-S02", "--json"]
            cmd_status = m_status.group(1).replace("<ext>", ext_dir).replace("<编号>", "LOCAL-S02").split()
            r_next = _run(cmd_next, target)
            self.assertEqual(0, r_next.returncode, r_next.stdout + r_next.stderr)
            started = json.loads(r_next.stdout)
            self.assertEqual(("LOCAL-S02", True, "local"), (started.get("feature"), started.get("ok"), started.get("source")))
            self.assertTrue((target / "doc" / "features" / "LOCAL-S02" / "AR" / "story-src" / "state.json").is_file())
            r_status = _run(cmd_status, target)
            self.assertEqual(0, r_status.returncode, r_status.stdout + r_status.stderr)
            self.assertEqual("local", json.loads(r_status.stdout)["source"])
            entries = devops / "base/skills/story-adaptation/scripts/entries.mjs"
            check = _run(["node", str(entries), "--project-root", str(target), "--action", "check"], target)
            self.assertEqual(0, check.returncode, check.stdout + check.stderr)
            fresh = td_path / "fresh-pack"
            publish_to_demo.pack_external_base(DEV_EXT, fresh)
            for rel in packed:
                self.assertEqual((fresh / rel).read_bytes(), (devops / rel).read_bytes(), rel)

            # 5) 坏件对照：同一来源、同一版本但 staging 内容被改 → 原生安装拒收，已装字节不变
            publish_to_demo.pack_external_base(DEV_EXT, staging)
            staged_skill = staging / "base" / "skills" / "story" / "SKILL.md"
            staged_skill.write_bytes(staged_skill.read_bytes() + b"\n<!-- same version, different bytes -->\n")
            delivered = {rel: (devops / rel).read_bytes() for rel in packed}
            r_bad = _ext_run(target, "install", "--source", str(staging))
            self.assertNotEqual(0, r_bad.returncode, "同源同版本的来源内容已变化必须被拒")
            self.assertIn("同源同版本", r_bad.stderr + r_bad.stdout)
            self.assertEqual(delivered, {rel: (devops / rel).read_bytes() for rel in packed})

            # 6) 坏件对照：人工改过的宿主桥不被安装覆盖，并在回执里被点名
            shutil.rmtree(target / ".extension-install")
            publish_to_demo.pack_external_base(DEV_EXT, staging)
            human_bridge = bridge.read_bytes() + b"\n<!-- maintainer note -->\n"
            bridge.write_bytes(human_bridge)
            r_drift = _ext_run(target, "install", "--source", str(staging))
            drift = json.loads(r_drift.stdout)
            self.assertEqual(human_bridge, bridge.read_bytes(), "安装覆盖了人工改过的宿主桥")
            self.assertEqual([".opencode/skill/story/SKILL.md"],
                             [f["path"].replace("\\", "/") for f in drift["inspection"]["findings"]
                              if f.get("code") == "extension_bridge_drifted"])

            # 7) 维护前台：工程里已有别人的 staging 时拒绝安装，原件与宿主登记都保留
            shutil.rmtree(target / ".extension-install")
            prior_source = target / ".extension-install/devops"
            prior_source.mkdir(parents=True)
            prior_note = prior_source / "keep.txt"
            prior_note.write_bytes(b"owner material")
            host = (ext / "manifest.yaml").read_bytes()
            blocked = publish_to_demo.install_extension(DEV_EXT, target)
            self.assertEqual("preflight_failed", blocked.status, blocked.problems)
            self.assertEqual(b"owner material", prior_note.read_bytes())
            self.assertEqual(host, (ext / "manifest.yaml").read_bytes())


if __name__ == "__main__":
    unittest.main()
