"""回看清单：十章齐后作者逐条处置的对象，由脚本枚举与定位，不判去向。

清单三类各有确定的来源——初筛表里「还要核实」那一格非空的行、骨架里的 `待核：` 行、
正文里每张图所在的节。这一组锁的是「枚举对不对得上来源」：表外的行、占位的「—」不算疑点；
图按它所在的节定位。

测不了的是作者处置得对不对——那归独立审查拿同一张清单复核。
"""
from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from ext_workspace import DEV_EXT

REPO_ROOT = Path(__file__).resolve().parents[2]
CORE = DEV_EXT / "base" / "skills" / "story" / "scripts" / "core"
CONTRACT = DEV_EXT / "base" / "skills" / "story" / "contracts" / "story-chapters.json"
PLAN_FIXTURE = (REPO_ROOT / "test" / "fixtures" / "failure-modes" / "R01-verdict-echo"
                / "good" / "doc" / "features" / "REQ-DEMO" / "AR" / "story-src" / "story-template.md")

ANALYSIS = """# 需求分析

## ⑥ 来源初筛

| 来源位置 | 对本需求的作用 | 还要核实的矛盾或缺口 | 不适用的依据 |
|---|---|---|---|
| RR §2 流程 | 两条路径 | — | — |
| SR §3 接口 | 四个接口 | 修改设置走哪个接口没写 | — |
| SR §4 失败 | 失败分支 | 超时后谁重试两份材料说法不同 |  |

## 其它

| 来源位置 | 还要核实的矛盾或缺口 |
|---|---|
| 不该算 | 这一行不在初筛表里 |
"""
STORY = ("# AR1 甲需求\n\n## 业务流程\n\n### 总览\n\n先说一句这张图讲什么。\n\n"
         "```mermaid\ngraph TD\nA-->B\n```\n\n## 功能说明\n\n正文，没有图。\n\n"
         "```text\n不是图\n```\n")


def with_chapter(text: str, chapter_id: str, block: str) -> str:
    start = text.index(f"### {chapter_id}\n")
    nxt = text.find("\n### ", start + 1)
    end = len(text) if nxt < 0 else nxt + 1
    return text[:start] + f"### {chapter_id}\n{block.strip()}\n\n" + text[end:]


class TheListComesFromItsSources(unittest.TestCase):
    def setUp(self) -> None:
        if shutil.which("node") is None:
            self.skipTest("环境里没有 node")
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        src = self.root / "AR" / "story-src"
        src.mkdir(parents=True)
        (src / "init-analysis.md").write_text(ANALYSIS, encoding="utf-8")
        plan = PLAN_FIXTURE.read_text(encoding="utf-8")
        plan = with_chapter(plan, "02-terms", "- 本章主线：解释等待态\n- 待核：等待态这个词评审人认不认得")
        plan = with_chapter(plan, "06-features", "- 本章主线：x\n#### 本地数据\n- 待核：保存多久由谁定")
        (src / "story-template.md").write_text(plan, encoding="utf-8")
        (self.root / "AR" / "story.md").write_text(STORY, encoding="utf-8")

    def items(self) -> list[str]:
        script = (
            "import {pathToFileURL} from 'node:url'; import * as fs from 'node:fs';"
            "import * as path from 'node:path';"
            "const [core, contractPath, root] = process.argv.slice(1);"
            "const sd = await import(pathToFileURL(path.join(core, 'story-doc.mjs')).href);"
            "const wp = await import(pathToFileURL(path.join(core, 'story', 'writing-plan.mjs')).href);"
            "const src = path.join(root, 'AR', 'story-src');"
            "const ctx = {contract: JSON.parse(fs.readFileSync(contractPath, 'utf-8')), featureRoot: root,"
            " srcDir: src,"
            " templatePath: path.join(src, 'story-template.md'), storyPath: path.join(root, 'AR', 'story.md')};"
            "const story = fs.readFileSync(ctx.storyPath, 'utf-8');"
            "const rows = sd.recheckRows(src, wp.readWritingPlan(ctx), story);"
            "process.stdout.write(JSON.stringify(rows));")
        proc = subprocess.run(["node", "--input-type=module", "-e", script, "--",
                               str(CORE), str(CONTRACT), str(self.root)],
                              capture_output=True, text=True, encoding="utf-8", errors="replace",
                              timeout=60, cwd=str(REPO_ROOT))
        self.assertEqual(0, proc.returncode, proc.stderr)
        return json.loads(proc.stdout)

    def test_each_kind_matches_its_source(self) -> None:
        rows = self.items()
        doubts = [r for r in rows if "[初筛疑点]" in r]
        self.assertEqual(2, len(doubts), rows)
        self.assertIn("SR §3 接口：修改设置走哪个接口没写", doubts[0])
        self.assertIn("SR §4 失败", doubts[1])
        skel = "\n".join(r for r in rows if "[骨架待核]" in r)
        self.assertIn("02-terms：等待态这个词评审人认不认得", skel)
        self.assertIn("06-features·本地数据：保存多久由谁定", skel)
        figs = [r for r in rows if "[图]" in r]
        self.assertEqual(1, len(figs), rows)
        self.assertIn("业务流程·总览", figs[0])

    def test_nothing_to_list_is_said_plainly(self) -> None:
        for name in ("init-analysis.md", "story-template.md"):
            (self.root / "AR" / "story-src" / name).unlink()
        (self.root / "AR" / "story.md").write_text("# AR1\n\n## 背景\n\n正文。\n", encoding="utf-8")
        rows = self.items()
        self.assertEqual("（没有初筛疑点、骨架待核与图，这一张是空的）", rows[-1])


if __name__ == "__main__":
    unittest.main()
