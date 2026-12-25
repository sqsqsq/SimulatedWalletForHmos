# -*- coding: utf-8 -*-
"""随包提示页的结构：页面教的命令、参数、链接和锚点都真实存在。只查结构，不锁句子。"""
from __future__ import annotations

import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

from ext_workspace import DEV_SOURCE

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import check_failure_modes  # noqa: E402

BASE = DEV_SOURCE / "devops/base"
CLI = BASE / "skills/story/scripts/core/story-cli.mjs"
PAGES = sorted(BASE.rglob("*.md"))
COMMANDS = "init|status|import|check|view|update|feedback|publish|usage"
# 会话由宿主自己定位，单号归谁由识别规则判断，页面都不教
RETIRED = re.compile(r"session[-_]ref|会话引用|起始引用|消息 ID|按 `?AR`? 前缀|AR 需先"
                     # 宿主内部脚本不是入口，插件目录由页面自己的位置得出，不从宿主配置拼
                     r"|framework/(?:harness|scripts|skills)|harness-runner|extension_dir|<ext>|story_tool")


def prose(text: str) -> str:
    return re.sub(r"^[ \t]*(```|~~~).*?^[ \t]*\1", "", text, flags=re.S | re.M)


def anchors(text: str) -> set[str]:
    heads = re.findall(r"^#+\s+(.+?)\s*$", prose(text), re.M)
    return {re.sub(r"[^\w\- ]", "", h.lower()).replace(" ", "-") for h in heads} | set(re.findall(r'<a id="([^"]+)"', text))


def taught(text: str) -> list[tuple[str, str]]:
    """页面里写出的 story-cli 命令：代码块整行、行内的 `/story <子命令>`，以及行内以子命令开头、带不带参数的写法。"""
    rows = re.findall(r"story-cli\.mjs\"?\s+([a-z]+)\b([^`\n]*)", text)
    return rows + re.findall(rf"`({COMMANDS})((?: [^`\n]*)?)`", text)


class PromptPages(unittest.TestCase):
    def test_every_taught_command_is_one_the_cli_accepts(self):
        usage = {name: subprocess.run(["node", str(CLI), name, "--help"], capture_output=True, text=True, encoding="utf-8", check=True).stdout
                 for name in COMMANDS.split("|")}
        seen, every = 0, set(re.findall(r"--[a-z][a-z-]*", "".join(p.read_text(encoding="utf-8") for ext in ("mjs", "py") for p in BASE.rglob(f"*.{ext}"))))
        for page in PAGES:
            for name, rest in taught(page.read_text(encoding="utf-8")):
                seen += 1
                self.assertIn(name, usage, str(page.relative_to(BASE)))
                accepted = set(re.findall(r"--[a-z][a-z-]*", usage[name]))
                unknown = set(re.findall(r"(?<![\w-])--[a-z][a-z-]*", rest)) - accepted
                self.assertFalse(unknown, f"{page.relative_to(BASE)}: {name}{rest}")
            # 单独写在行内的参数，也得是随包脚本真的收的
            loose = {flag for code in re.findall(r"`(--[^`\n]*)`", page.read_text(encoding="utf-8")) for flag in re.findall(r"--[a-z][a-z-]*", code)}
            self.assertFalse(loose - every, str(page.relative_to(BASE)))
        self.assertGreater(seen, 9, "没有从页面取到命令，这项检查就是空转")

    def test_links_and_anchors_lead_somewhere(self):
        for page in PAGES:
            for href in re.findall(r"\]\(([^)\s]+)\)", re.sub(r"`[^`\n]*`", "", prose(page.read_text(encoding="utf-8")))):
                if re.match(r"[a-z]+:", href):
                    continue
                name, _, anchor = href.partition("#")
                target = (page.parent / name).resolve() if name else page
                with self.subTest(page=str(page.relative_to(BASE)), href=href):
                    self.assertTrue(target.exists())
                    if anchor:
                        self.assertIn(anchor, anchors(target.read_text(encoding="utf-8")))

    def test_pages_do_not_teach_what_the_host_or_the_rules_decide(self):
        for page in PAGES:
            self.assertEqual([], RETIRED.findall(page.read_text(encoding="utf-8")), str(page.relative_to(BASE)))

    def test_every_stage_page_reaches_that_stage_whatever_the_host_calls_the_moment(self):
        """时点改名不影响结论。少挂一个、挂错阶段、几个阶段时点不一或文件不在，都指名报出。"""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            shutil.copytree(DEV_SOURCE, root, dirs_exist_ok=True)
            manifest = root / "devops/manifest.yaml"
            good = yaml.safe_load(manifest.read_text(encoding="utf-8"))

            def judged(change) -> list[check_failure_modes.Outcome]:
                doc = yaml.safe_load(yaml.safe_dump(good))
                change(doc["bindings"])
                manifest.write_text(yaml.safe_dump(doc, allow_unicode=True), encoding="utf-8")
                return [check(root, None) for check in (check_failure_modes.a03_author_channel_broken, check_failure_modes.a05_author_knowledge_unbound)]

            def renamed(bindings) -> None:
                for row in bindings.values():
                    row["at"] = f"renamed.{row['at']}"

            for change in (lambda b: None, renamed):
                self.assertTrue(all(o.ok for o in judged(change)), judged(change))
            for change, said in ((lambda b: b.pop("ut-author-knowledge"), "ut 有 author.md"),
                                 (lambda b: b.pop("blueprint-knowledge"), "blueprint 有 author.md"),
                                 (lambda b: b["ut-author-knowledge"].update(phase="coding"), "ut 的方法挂到了 coding"),
                                 (lambda b: b["ut-author-knowledge"].update(at="other@1"), "不同时点"),
                                 (lambda b: b["ut-author-knowledge"].update(ref="base/none.md"), "base/none.md")):
                outcome = judged(change)[1]
                self.assertFalse(outcome.ok, said)
                self.assertIn(said, outcome.evidence)
            self.assertFalse(judged(lambda b: b.pop("usage-entry"))[0].ok, "没有绑定的共用页谁也读不到")


if __name__ == "__main__":
    unittest.main()
