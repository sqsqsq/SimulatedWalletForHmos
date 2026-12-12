"""story 里由脚本管理的正式图：一张图一个 ID，`.mmd` 是唯一真源，同一块里在 Mermaid 与同 ID 的增强 SVG 之间切换。

锁的是视图合同：正式图源的建立、按源重铺与坏块零写入；一块一次只放一种形态，块外正文一个字节不动；
没有正式图就不适用；有图时只列已开始的增强（已有 SVG 或图审工作目录），普通 Mermaid 不是待办；验收请求只绑图源、SVG 与本地资源，任一变化让这一张过期，
别的章节、编号、分隔空行与显隐不让它过期；旧版补充阅读槽与旧补充图报告不被当成本版对象；
正式入口（story-build 其它命令、阶段钩子、预检、story_flow）先回到 Mermaid，结束或失败后恢复可用的 SVG。
SVG 与源对不对、好不好读不在这里——那是独立审查的事。
"""
from __future__ import annotations

import base64
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from ext_workspace import DEV_EXT, DEV_EXT_ROOT, link_harness_yaml

CORE = DEV_EXT / "base" / "skills" / "story" / "scripts" / "core"
BUILD = CORE / "story-cli.mjs"
FEATURE = "FIG90001"
FLOW_SRC = "flowchart TD\n  A[提交] --> B{受理?}\n  B -->|是| C[等回执]\n  B -->|否| D[提示重试]\n"
PNG = bytes([0x89, 0x50, 0x4E, 0x47, 0x0D, 0x0A, 0x1A, 0x0A])
SUBMIT = ("### 提交与回执\n\n看这张图要看出受理失败去哪。\n\n```mermaid\n" + FLOW_SRC + "```\n\n图后：回执超时由服务端重试。\n\n"
          "| 情形 | 去向 |\n|---|---|\n| 受理失败 | 提示重试 |\n\n")
REST = "### 取消\n\n取消后退款。\n\n## 异常与恢复\n\n### 共同恢复规则\n\n本地记录清掉后按远端事实恢复。\n"
STORY = "# FIG90001 甲需求\n\n## 业务流程\n\n" + SUBMIT + REST


def svg(extra: str = "") -> str:
    return f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 400 200"><text x="10" y="20">提交</text>{extra}</svg>\n'


class FigureViewCase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name) / "work"
        self.fr = self.root / "doc" / "features" / FEATURE
        (self.fr / "AR" / "story-src").mkdir(parents=True)
        self.story = self.fr / "AR" / "story.md"
        self.story.write_text(STORY, encoding="utf-8")
        link_harness_yaml(self.root)

    def view(self, mode: str, *extra: str) -> subprocess.CompletedProcess:
        return self.build("view", "--mode", mode, *extra)

    def build(self, command: str, *extra: str) -> subprocess.CompletedProcess:
        return subprocess.run(["node", str(BUILD), command, "--feature", FEATURE, "--project-root", str(self.root), *extra],
                              capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180)

    def ok(self, mode: str, *extra: str) -> subprocess.CompletedProcess:
        proc = self.view(mode, *extra)
        self.assertEqual(0, proc.returncode, proc.stderr + proc.stdout)
        return proc

    def text(self) -> str:
        return self.story.read_text(encoding="utf-8")

    def edit(self, old: str, new: str) -> None:
        text = self.text()
        self.assertIn(old, text)
        self.story.write_text(text.replace(old, new), encoding="utf-8")

    def ids(self) -> list[str]:
        """story 里正式图块的 ID，按出现顺序。"""
        text = self.text()
        return [line.split(":")[1] for line in text.splitlines() if line.startswith("<!-- story-figure:") and line.endswith(":begin -->")]

    def fig_id(self, src: str = FLOW_SRC) -> str:
        return next(p.stem for p in self.fr.glob("AR/story-src/figures/*.mmd") if p.read_text(encoding="utf-8") == src)

    def block(self, fid: str | None = None) -> list[str]:
        """图块里的形态行（去掉标记与内侧分隔空行）。"""
        fid = fid or self.fig_id()
        text = self.text()
        begin, end = f"<!-- story-figure:{fid}:begin -->", f"<!-- story-figure:{fid}:end -->"
        return [l for l in text[text.index(begin) + len(begin):text.index(end)].splitlines() if l.strip()]

    def shown(self, fid: str | None = None) -> bool:
        fid = fid or self.fig_id()
        return self.block(fid) == [f"![{fid}](figures/{fid}.svg)"]

    def src(self, fid: str) -> Path:
        return self.fr / "AR" / "story-src" / "figures" / f"{fid}.mmd"

    def reading(self, fid: str | None = None) -> Path:
        return self.fr / "AR" / "story-src" / "figures" / f"{fid or self.fig_id()}.reading"

    def work(self) -> dict:
        raw = json.loads(self.view("status").stdout)
        return {k: v for k, v in raw.items() if k not in ("ok", "feature", "basis_digest")}

    def item(self, fid: str | None = None) -> dict:
        fid = fid or self.fig_id()
        return next(i for i in self.work()["items"] if i["id"] == fid)

    def state(self, fid: str | None = None) -> str:
        return self.item(fid)["state"]

    def put_svg(self, fid: str | None = None, text: str | None = None) -> Path:
        path = self.fr / "AR" / "figures" / f"{fid or self.fig_id()}.svg"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text if text is not None else svg(), encoding="utf-8")
        return path

    def _ensure_s4_state(self) -> None:
        import hashlib  # noqa: PLC0415
        bp_dir = self.fr / "blueprint"
        bp_dir.mkdir(parents=True, exist_ok=True)
        bp_yaml = bp_dir / "component-blueprint.yaml"
        bp_rev = bp_dir / "component-blueprint.review.md"
        if not bp_yaml.is_file():
            bp_yaml.write_text("component_id: WalletMain\nrevision: 1\n", encoding="utf-8")
        if not bp_rev.is_file():
            bp_rev.write_text("# 蓝图评审投影\n", encoding="utf-8")
        mat_file = self.fr / "AR" / "story-src" / "materials.json"
        if not mat_file.is_file():
            mat_file.write_text(
                json.dumps({"schema": 1, "digest": "d1", "items": [{"id": "m1", "kind": "requirement", "version": 1, "sha256": "s1"}]}),
                encoding="utf-8",
            )
        ext_cfg = self.root / "doc" / "extensions" / "devops" / "base"
        for rel_cfg in ("skills/story/contracts/story-chapters.json", "rules/story-reader-rules.yaml"):
            dst = ext_cfg / rel_cfg
            if not dst.is_file():
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(DEV_EXT / "base" / rel_cfg, dst)
        st_file = self.fr / "AR" / "story-src" / "state.json"
        if st_file.is_file():
            return
        bp_sha = "sha256:" + hashlib.sha256(bp_yaml.read_bytes()).hexdigest()
        proj_sha = hashlib.sha256(bp_rev.read_bytes()).hexdigest()
        mat = json.loads(mat_file.read_text(encoding="utf-8"))
        driver = (
            "import * as fs from 'node:fs'; import * as path from 'node:path';"
            "const m = await import(process.argv[1]);"
            "process.stdout.write(m.computeMaterialBasisFromDoc(JSON.parse(fs.readFileSync(process.argv[2], 'utf8'))));"
        )
        basis = subprocess.check_output(
            ["node", "--input-type=module", "-e", driver, (CORE / "next-driver.mjs").as_uri(), str(mat_file)],
            text=True, encoding="utf-8",
        ).strip()
        st_file.write_text(json.dumps({
            "schema": 1, "feature": FEATURE, "gate": {"id": "Q1", "basis": basis, "decision": "confirm_scope"},
            "answers": [{"id": "Q1", "basis": basis, "choice": "confirm_scope"}],
            "blueprint": {"artifact_sha256": bp_sha, "projection_sha256": proj_sha, "admission": {"status": "pass"}},
        }), encoding="utf-8")

    def make_ready(self, fid: str | None = None, verdict: str = "PASS", visual_verification: str = "rendered_view",
                   rendered_view: object = "default", creator: str = "subagent-fig-creator", executor: str = "subagent-7",
                   report_body: str | None = None) -> dict:
        """走完单一正式单图审轨迹：story-cli review --prepare --figure -> 写入报告 -> review --receive。"""
        import hashlib  # noqa: PLC0415
        fid = fid or self.fig_id()
        self._ensure_s4_state()
        prep_proc = self.build("review", "--prepare", "--figure", fid, "--creator", creator, "--new", "--json")
        self.assertEqual(0, prep_proc.returncode, prep_proc.stdout + prep_proc.stderr)
        prep = json.loads([ln for ln in prep_proc.stdout.splitlines() if ln.strip().startswith("{")][-1])
        rep = self.root / prep["report"]
        rep.parent.mkdir(parents=True, exist_ok=True)
        conclusion = "fail" if verdict.upper() == "FAIL" else "pass"
        blocker_count = 1 if conclusion == "fail" else 0
        vis_line = f"visual_verification: {visual_verification}\n" if visual_verification else ""
        if rendered_view is None:
            viewed_line = ""
        elif rendered_view == "default":
            viewed_line = f"viewed_artifact: AR/figures/{fid}.svg\n" if visual_verification == "rendered_view" else "viewed_artifact: none\n"
        else:
            viewed_line = f"viewed_artifact: {rendered_view}\n"
        body = report_body if report_body is not None else "## 视觉复核\n\n- 核过图源语义与图面排布，关系清楚。\n"
        rep.write_text(
            f"content_key: {prep['contentKey']}\nfigure_id: {fid}\nconclusion: {conclusion}\n{vis_line}{viewed_line}\n{body}",
            encoding="utf-8",
        )
        inv = f"inv-fig-{fid}-{prep['round_id']}-{hashlib.sha256(rep.read_bytes()).hexdigest()[:8]}"
        rec_proc = self.build(
            "review", "--receive", "--task", prep["task"],
            "--completion", json.dumps({"invocation": inv, "state": "completed"}),
            "--receipt", json.dumps({"status": "ok", "report_path": rep.name, "sha256": hashlib.sha256(rep.read_bytes()).hexdigest(), "blocker_count": blocker_count}),
            *(["--executor", executor] if executor else []),
            "--json",
        )
        self.assertEqual(0, rec_proc.returncode, rec_proc.stdout + rec_proc.stderr)
        return prep

    def ready(self, fid: str | None = None) -> None:
        self.ok("prepare")
        fid = fid or self.fig_id()
        self.put_svg(fid)
        self.make_ready(fid)
        self.assertEqual("ready", self.state(fid))


class TheSourceOwnsTheMeaning(FigureViewCase):
    """`AR/story.md` 正式 Mermaid 围栏是唯一图义编辑面，`.mmd` 是只读派生镜像：完好图块绝不被旧镜像覆盖，坏块才按 `--id` 从备份重建。"""

    def test_broken_blocks_name_themselves_and_give_the_rebuild_entry(self) -> None:
        self.ok("prepare")
        fid = self.fig_id()
        good = self.text()
        variants = {
            "两段围栏夹正文": (good.replace(f"```\n\n<!-- story-figure:{fid}:end -->",
                                       f"```\n受理失败三次转人工。\n```mermaid\nflowchart TD\n  X --> Y\n```\n\n<!-- story-figure:{fid}:end -->"), f"图块 {fid}"),
            "夹了正文": (good.replace(f"<!-- story-figure:{fid}:end -->", f"夹进来的一句。\n<!-- story-figure:{fid}:end -->"), f"图块 {fid}"),
            "孤立标记": (good + "\n<!-- story-figure:lonely:begin -->\n", "没有结束标记"),
        }
        for name, (text, needle) in variants.items():
            with self.subTest(name):
                self.story.write_text(text, encoding="utf-8")
                before = self.story.read_bytes()
                proc = self.view("mermaid")
                self.assertEqual(1, proc.returncode, proc.stdout)
                self.assertIn(needle, proc.stdout + proc.stderr)
                self.assertIn("view --mode prepare --id", proc.stdout + proc.stderr, "没给恢复入口")
                self.assertEqual(before, self.story.read_bytes())
        # 正式入口（number）与装置侧（reading_facts）对坏块与缺源同一口径拒收且零写盘
        self.assertEqual(1, self.build("number").returncode, "正式命令带着坏块照常执行")
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
        import run_case as rc  # noqa: PLC0415
        ext = self.root / "doc" / "extensions"
        if not ext.exists():
            shutil.copytree(DEV_EXT_ROOT, ext, ignore=shutil.ignore_patterns("__pycache__"))
        from unittest import mock  # noqa: PLC0415
        with mock.patch.object(rc, "REPO_ROOT", self.root):
            self.assertEqual("pending", rc.reading_facts(self.fr)["state"], "装置把坏块读成完成")
        self.story.write_text(good, encoding="utf-8")
        self.src(fid).unlink()
        proc = self.view("mermaid")
        self.assertEqual(1, proc.returncode)
        self.assertIn(f"{fid}.mmd 不在", proc.stdout + proc.stderr)


class TheOneClickEntry(FigureViewCase):
    """AR 下的一键切换入口：合同登记的唯一文件名，只覆盖自己生成的同名文件，不依赖 cwd 与机器路径。"""

    NAME = "切换视图.cmd"

    @unittest.skipUnless(sys.platform == "win32", "一键入口是 Windows 批处理")
    def test_double_click_from_any_cwd_in_a_path_with_spaces(self) -> None:
        import shutil  # noqa: PLC0415
        moved = Path(self._tmp.name) / "带 空格 (副本)" / "work"
        (moved / "doc").mkdir(parents=True)
        shutil.copytree(DEV_EXT_ROOT, moved / "doc" / "extensions")
        shutil.copytree(self.fr, moved / "doc" / "features" / FEATURE)
        link_harness_yaml(moved)
        build = moved / "doc/extensions/devops/base/skills/story/scripts/core/story-cli.mjs"
        prep = subprocess.run(["node", str(build), "view", "--mode", "prepare", "--feature", FEATURE, "--project-root", str(moved)],
                              capture_output=True, text=True, encoding="utf-8", timeout=120)
        self.assertEqual(0, prep.returncode, prep.stdout + prep.stderr)
        entry = moved / "doc" / "features" / FEATURE / "AR" / self.NAME
        self.assertTrue(entry.is_file())
        proc = subprocess.run(["cmd", "/c", str(entry)], cwd=str(Path(self._tmp.name)), input="\n",
                              capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
        said = proc.stdout + proc.stderr
        self.assertIn("view] toggle", said, said[-800:])
        self.assertIn("显示增强 SVG 的 0 张", said)
        # 同一工作区里实际跑过的这份入口：重跑 prepare 不改它，用户换成自己的脚本后 prepare 不覆盖
        body = entry.read_bytes()
        self.assertNotIn(str(moved).encode("utf-8"), body, "入口里写死了机器路径")
        self.assertNotIn(FEATURE.encode("utf-8"), body, "入口里写死了需求名")
        again = subprocess.run(["node", str(build), "view", "--mode", "prepare", "--feature", FEATURE, "--project-root", str(moved)],
                               capture_output=True, text=True, encoding="utf-8", timeout=120)
        self.assertEqual(0, again.returncode, again.stdout + again.stderr)
        self.assertEqual(body, entry.read_bytes())
        entry.write_text("@echo off\nrem 我自己的脚本\n", encoding="utf-8")
        kept = subprocess.run(["node", str(build), "view", "--mode", "prepare", "--feature", FEATURE, "--project-root", str(moved)],
                              capture_output=True, text=True, encoding="utf-8", timeout=120)
        self.assertIn("不是本机制生成的", kept.stdout)
        self.assertEqual("@echo off\nrem 我自己的脚本\n", entry.read_text(encoding="utf-8"))


class TheCoreArchiveEntry(FigureViewCase):
    """归档只有一个核心入口：交付门不过零系统调用；本地单与缺 token 不调；token 不出现在输出里。"""

    FEATURE_AR = "AR90009"

    def fake_adapter(self) -> Path:
        """站在合同登记的对接入口位置：被调用就留一个标记文件，回一份成功回执。"""
        adapter = self.root / "doc" / "extensions" / "devops" / "adapters" / "scripts" / "story.js"
        adapter.parent.mkdir(parents=True, exist_ok=True)
        marker = self.root / "adapter-called"
        adapter.write_text(
            "require('fs').writeFileSync(" + json.dumps(str(marker)) + ", process.argv.slice(2).join(' '));"
            "process.stdout.write(JSON.stringify({mode:'archive',reqNo:process.argv[3],archived:true,verified:true,"
            "reviewArchived:true,success:true}));", encoding="utf-8")
        return marker

    def archive(self, feature: str, *extra: str) -> subprocess.CompletedProcess:
        return subprocess.run(["node", str(BUILD), "publish", "--archive", "--feature", feature, "--project-root", str(self.root), *extra],
                              capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180)

    def test_local_missing_token_and_failed_gate_never_reach_system(self) -> None:
        marker = self.fake_adapter()
        proc = self.archive(FEATURE, "--token", "secret-123")
        self.assertEqual(1, proc.returncode)
        self.assertIn("本地需求", proc.stdout + proc.stderr)
        ar = self.root / "doc" / "features" / self.FEATURE_AR / "AR"
        ar.mkdir(parents=True)
        (ar / "story.md").write_text(STORY.replace(FEATURE, self.FEATURE_AR), encoding="utf-8")
        proc = self.archive(self.FEATURE_AR)
        self.assertEqual(1, proc.returncode)
        self.assertIn("发布阻塞", proc.stdout + proc.stderr)
        proc = self.archive(self.FEATURE_AR, "--token", "secret-123")
        self.assertEqual(1, proc.returncode)
        self.assertIn("发布阻塞", proc.stdout + proc.stderr)
        self.assertFalse(marker.exists(), "本地/交付门没过却调用了对接层")
        self.assertNotIn("secret-123", proc.stdout + proc.stderr)
