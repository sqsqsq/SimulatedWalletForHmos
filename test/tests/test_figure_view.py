"""story 里由脚本管理的正式图：一张图一个 ID，`.mmd` 是唯一真源，同一块里在 Mermaid 与同 ID 的增强 SVG 之间切换。

锁的是视图合同：正式图源的建立、按源重铺与坏块零写入；一块一次只放一种形态，块外正文一个字节不动；
没有正式图就不适用；有图时只列已开始的增强（已有 SVG 或图审工作目录），普通 Mermaid 不是待办；验收请求只绑图源、SVG 与本地资源，任一变化让这一张过期，
别的章节、编号、分隔空行与显隐不让它过期；旧版补充阅读槽与旧补充图报告不被当成本版对象；
正式入口（story-build 其它命令、阶段钩子、预检、story_flow）先回到 Mermaid，结束或失败后恢复可用的 SVG。
SVG 与源对不对、好不好读不在这里——那是独立审查的事。
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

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
        self.root.mkdir(parents=True, exist_ok=True)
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


class SingleFigureReviewAndInvalidationParity(FigureViewCase):
    """S03 L7 & L62：双正式图独立单图复核、改单 SVG 只失效该图、未点名现存 SVG 须补审、点名缺失 SVG 报明确缺件、它图独立替换不牵连完好图。"""

    FLOW_SRC_2 = "flowchart LR\n  S[开始对账] --> E[完成对账]\n"

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name) / "work"
        self.root.mkdir(parents=True, exist_ok=True)
        self.fr = self.root / "doc" / "features" / FEATURE
        (self.fr / "inbox" / "RR").mkdir(parents=True, exist_ok=True)
        (self.fr / "inbox" / "RR" / "prd.md").write_text("# 单图复核需求\n\n核验提交与对账两张图。\n", encoding="utf-8")
        (self.fr / "inbox" / ".classify.json").write_text('{"RR/prd.md":"RR"}', encoding="utf-8")
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
        import design_fixture  # noqa: PLC0415
        design_fixture.prepare_designed(
            self.root, FEATURE,
            access=DEV_EXT / "base" / "hooks" / "shared" / "framework-access.mjs",
            build_script=BUILD, project_must_pass=False,
        )
        design_fixture.install_review_mechanism(self.root, DEV_EXT)
        for rel, body in (
            ("doc/extensions/manifest.yaml", 'schema_version: "2.0"\nkind: host\nplugins:\n  devops:\n    enabled: true\n'),
            ("doc/extensions/devops/manifest.yaml", (DEV_EXT / "manifest.yaml").read_text(encoding="utf-8")),
            ("doc/extensions/devops/knowledge/manifest.yaml", "entries: []\n"),
        ):
            p = self.root / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(body, encoding="utf-8")
        bp_file = self.fr / "blueprint" / "component-blueprint.yaml"
        bp_doc = yaml.safe_load(bp_file.read_text(encoding="utf-8"))
        q_prep = self._cli_json("review", "--prepare", "--candidate", str(bp_file), "--provider", "offline-fig-reviewer")
        q_rep = self.root / q_prep["reply"]
        q_rep.parent.mkdir(parents=True, exist_ok=True)
        q_rep.write_text(json.dumps({"items": [{**it, "disposition": "answered_with_evidence"}
                                               for it in bp_doc.get("review_summary", {}).get("questioning", {}).get("items", [])]},
                                    ensure_ascii=False, indent=2, default=str), encoding="utf-8")
        self._cli_json(
            "review", "--receive", "--task", q_prep["task"],
            "--completion", json.dumps({"invocation": "inv-fig-bp-1", "state": "completed"}),
            "--receipt", json.dumps({"status": "ok", "report_path": "reply.md",
                                     "sha256": hashlib.sha256(q_rep.read_bytes()).hexdigest(), "blocker_count": 0}),
            "--provider", "offline-fig-reviewer",
        )
        self._cli_json("review", "--admit", "--candidate", q_prep["candidate"])
        self.story = self.fr / "AR" / "story.md"
        proj0 = self.build("project", "--json")
        self.assertEqual(0, proj0.returncode, proj0.stdout + proj0.stderr)
        contract = json.loads((DEV_EXT / "base" / "skills" / "story" / "contracts" / "story-chapters.json").read_text(encoding="utf-8"))
        scaffold = self.story.read_text(encoding="utf-8")
        app_start = scaffold.index("<!-- story-build:chapter 10-appendix -->")
        body_map = {
            "背景": "核验提交受理与对账双图的触发、最早可见反馈与终态闭环。",
            "术语": "提交请求与对账流程分别以独立请求号追踪终态。",
            "范围": "本需求覆盖提交受理与对账流转，不涉及跨币种清算。",
            "业务方案": "### 方案规则\n\n采用先核日限额、受理后按原请求号对账方案。",
            "业务流程": f"### 提交与对账流程\n\n看图核对提交与对账去向：\n\n```mermaid\n{FLOW_SRC}```\n\n```mermaid\n{self.FLOW_SRC_2}```\n",
            "功能说明": "### 限额校验\n\n超出日限额时拒绝支付。",
            "异常与恢复": "查询无回应时保留原请求号等待确认，禁止重发扣款。",
            "验收": "### 验收条目\n\n| 编号 | 场景与前置 | 触发动作 | 通过条件 | 预期结果 | 观察对象 | 负责方 |\n|---|---|---|---|---|---|---|\n| AC-1 | 设置日限额 100 元 | 提交 120 元消费 | 页面明确提示超出日限额且未扣款 | 提示超出日限额且未扣款 | 结果页与余额 | 客户端与服务端 |",
            "交付与上线": "### 交付物\n\n| 交付物 | 给谁 | 做什么用 |\n|---|---|---|\n| 双图流程说明 | 评审人 | 核对提交流程与对账流转 |",
        }
        chunks = [f"<!-- story-build:chapter {ch['id']} -->\n## {ch['title']}\n\n{body_map[ch['title']]}\n"
                  for ch in contract["chapters"] if ch["id"] != "10-appendix"]
        mat = json.loads((self.fr / "AR" / "story-src" / "materials.json").read_text(encoding="utf-8"))
        mat_rows = [
            f"| [{it.get('title') or it['id']}](<../{it['reading']['path']}>) | [原件](<../{it['source']['path']}>) | 采用单图复核需求文档 |"
            for it in mat["items"] if (it.get("reading") or {}).get("path") and (it.get("source") or {}).get("path")
        ]
        app_tail = scaffold[app_start:].replace(f"<!-- {contract['pending_mark']}：附录 -->\n\n", "")
        for heading, content in (
            ("#### 10.1.1 端云接口\n", "#### 10.1.1 端云接口\n\n按蓝图沿用既有消费鉴权接口。\n"),
            ("#### 10.1.2 数据存储\n", "#### 10.1.2 数据存储\n\n沿用账户日限额本地字段。\n"),
            ("#### 10.1.2 数据与存储\n", "#### 10.1.2 数据与存储\n\n沿用账户日限额本地字段。\n"),
            ("### 10.2 规约\n", "### 10.2 规约\n\n无新增激活规约义务。\n"),
            ("### 10.3 埋点\n", "### 10.3 埋点\n\n本需求不涉及新增埋点事件。\n"),
        ):
            app_tail = app_tail.replace(heading, content)
        app_tail = app_tail.replace(
            "### 10.4 材料清单",
            "\n".join(["### 10.4 材料清单", "", "| 材料 | 来源 | 贡献 |", "|---|---|---|", *mat_rows]),
        )
        self.story.write_text(f"# {FEATURE} 单图复核需求\n\n" + "\n".join(chunks) + "\n" + app_tail, encoding="utf-8")
        proj_proc = self.build("project", "--json")
        self.assertEqual(0, proj_proc.returncode, proj_proc.stdout + proj_proc.stderr)
        chk_proc = self.build("check", "--json")
        self.assertEqual(0, chk_proc.returncode, chk_proc.stdout + chk_proc.stderr)

    def _cli_json(self, command: str, *extra: str) -> dict:
        proc = self.build(command, *extra, "--json")
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        return json.loads([ln for ln in proc.stdout.splitlines() if ln.strip().startswith("{")][-1])

    def _setup_two_figures(self) -> tuple[str, str]:
        self.ok("prepare")
        fid1 = self.fig_id(FLOW_SRC)
        fid2 = self.fig_id(self.FLOW_SRC_2)
        self.assertNotEqual(fid1, fid2)
        return fid1, fid2

    def _pass_story_review(self, enhance_figures: str = "none") -> dict:
        import hashlib  # noqa: PLC0415
        prep_proc = self.build("review", "--prepare", "--target", "story", "--reader", "task", "--new", "--json")
        self.assertEqual(0, prep_proc.returncode, prep_proc.stdout + prep_proc.stderr)
        prep = json.loads([ln for ln in prep_proc.stdout.splitlines() if ln.strip().startswith("{")][-1])
        rep = self.root / prep["report"]
        rep.parent.mkdir(parents=True, exist_ok=True)
        rep.write_text(
            f"content_key: {prep['contentKey']}\nconclusion: pass\nenhance_figures: {enhance_figures}\n\n"
            "## 第一章首答\n\n首章已交代触发与终态。\n\n## 通篇复核\n\n十章逻辑闭合。\n",
            encoding="utf-8",
        )
        inv = f"inv-sr-{prep['round_id']}-{hashlib.sha256(rep.read_bytes()).hexdigest()[:8]}"
        rec_proc = self.build(
            "review", "--receive", "--target", "story", "--task", prep["task"],
            "--completion", json.dumps({"invocation": inv, "state": "completed"}),
            "--receipt", json.dumps({"status": "ok", "report_path": rep.name, "sha256": hashlib.sha256(rep.read_bytes()).hexdigest(), "blocker_count": 0}),
            "--executor", "reader-story", "--json",
        )
        self.assertEqual(0, rec_proc.returncode, rec_proc.stdout + rec_proc.stderr)
        return prep

    def _check_review(self) -> dict:
        chk = self.build("review", "--check", "--json")
        self.assertEqual(0, chk.returncode, chk.stdout + chk.stderr)
        return json.loads([ln for ln in chk.stdout.splitlines() if ln.strip().startswith("{")][-1])

    def _elig(self) -> dict:
        out = subprocess.check_output(
            ["node", "--input-type=module", "-e",
             "const m = await import(process.argv[1]); console.log(JSON.stringify(m.inspectFigureViewEligibility(process.argv[2], process.argv[3])));",
             (CORE / "review.mjs").as_uri(), str(self.root), FEATURE],
            text=True, encoding="utf-8",
        ).strip()
        return json.loads(out.splitlines()[-1])

    def test_swapping_one_svg_invalidates_only_that_figure_and_preserves_other(self) -> None:
        fid1, fid2 = self._setup_two_figures()
        self.put_svg(fid1, svg('<rect x="1" y="1" width="10" height="10"/>'))
        self.put_svg(fid2, svg('<rect x="2" y="2" width="12" height="12"/>'))
        self._pass_story_review(f"{fid1},{fid2}")
        p_f1 = self.make_ready(fid1)
        p_f2 = self.make_ready(fid2)
        chk0 = self._check_review()
        self.assertTrue(chk0["deliverable"], chk0)

        # Swap fig1.svg ONLY -> fig1 invalidated, fig2 remains completely valid and reusable
        self.put_svg(fid1, svg('<rect x="5" y="5" width="40" height="20"/>'))
        chk1 = self._check_review()
        self.assertFalse(chk1["deliverable"], chk1)
        self.assertEqual([fid1], chk1["pending_figures"])
        self.assertIn(fid2, chk1["visual_verification"])
        self.assertNotIn(fid1, chk1["visual_verification"])
        self.assertNotEqual(p_f1["contentKey"], chk1["figureAssets"][fid1]["single_key"])
        self.assertEqual(p_f2["contentKey"], chk1["figureAssets"][fid2]["single_key"])

        prep_f2 = self.build("review", "--prepare", "--figure", fid2, "--creator", "svg-c", "--json")
        self.assertEqual(0, prep_f2.returncode, prep_f2.stdout + prep_f2.stderr)
        res_f2 = json.loads([ln for ln in prep_f2.stdout.splitlines() if ln.strip().startswith("{")][-1])
        self.assertTrue(res_f2["reused"], res_f2)

        # Re-review fig1 -> deliverable again without touching fig2
        self.make_ready(fid1)
        self.assertTrue(self._check_review()["deliverable"])

        # Independent replacement of fig2 -> preserves fig1 validity
        self.put_svg(fid2, svg('<rect x="9" y="9" width="30" height="15"/>'))
        chk2 = self._check_review()
        self.assertFalse(chk2["deliverable"])
        self.assertEqual([fid2], chk2["pending_figures"])
        self.assertIn(fid1, chk2["visual_verification"])

        # S03 §3 three-entry consistency on same figure_id (fid2):
        # Case 1: A received -> B received -> revert to A => check, prepare AND view --mode svg ALL reuse A cleanly while fid1 stays untouched
        svg_a = svg('<rect x="10" y="10" width="32" height="16"/>')
        svg_b = svg('<rect x="12" y="12" width="36" height="18"/>')
        self.put_svg(fid2, svg_a)
        prep_a = self.make_ready(fid2)
        self.assertTrue(self._check_review()["deliverable"])
        self.put_svg(fid2, svg_b)
        self.make_ready(fid2)
        self.assertTrue(self._check_review()["deliverable"])
        self.put_svg(fid2, svg_a)
        chk_reuse_a = self._check_review()
        self.assertTrue(chk_reuse_a["deliverable"], chk_reuse_a)
        prep_reuse_a = self.build("review", "--prepare", "--figure", fid2, "--creator", "svg-c", "--json")
        self.assertEqual(0, prep_reuse_a.returncode, prep_reuse_a.stdout + prep_reuse_a.stderr)
        res_reuse_a = json.loads([ln for ln in prep_reuse_a.stdout.splitlines() if ln.strip().startswith("{")][-1])
        self.assertTrue(res_reuse_a.get("reused"), res_reuse_a)
        self.assertEqual(prep_a["task"], res_reuse_a.get("task"))
        # readingState / view --mode svg shares the same eligibility judgment: switches fid2 to SVG cleanly, leaves fid1 untouched
        sw_a = self.build("view", "--mode", "svg", "--id", fid2, "--json")
        self.assertEqual(0, sw_a.returncode, sw_a.stdout + sw_a.stderr)
        story_after_sw = self.story.read_text(encoding="utf-8")
        self.assertIn(f"![{fid2}](figures/{fid2}.svg)", story_after_sw)
        self.assertNotIn(f"![{fid1}](figures/{fid1}.svg)", story_after_sw)
        self.assertEqual(0, self.build("view", "--mode", "mermaid", "--json").returncode)

        # Tampering with prep_a's task.md bytes invalidates BOTH checkStoryReview AND view --mode status
        a_task_path = self.root / prep_a["task"]
        a_task_orig = a_task_path.read_bytes()
        try:
            a_task_path.write_bytes(a_task_orig + b"\n<!-- tampered -->\n")
            chk_tamp = self._check_review()
            self.assertFalse(chk_tamp["deliverable"], "篡改单图任务原件后不得继续判定可交付")
            self.assertIn(fid2, chk_tamp["pending_figures"])
            st_tamp = json.loads(self.build("view", "--mode", "status", "--json").stdout.strip().splitlines()[-1])
            f2_item = next(it for it in st_tamp["items"] if it["id"] == fid2)
            self.assertEqual("invalid", f2_item["state"], f2_item)
        finally:
            a_task_path.write_bytes(a_task_orig)
        self.assertTrue(self._check_review()["deliverable"])

        # Case 2: A received -> C dispatched (pending, NOT received) -> revert to A => check, status/next, prepare, register ALL block on pending C!
        svg_c = svg('<rect x="14" y="14" width="44" height="22"/>')
        self.put_svg(fid2, svg_c)
        prep_c_proc = self.build("review", "--prepare", "--figure", fid2, "--creator", "svg-c", "--json")
        self.assertEqual(0, prep_c_proc.returncode, prep_c_proc.stdout + prep_c_proc.stderr)
        prep_c = json.loads([ln for ln in prep_c_proc.stdout.splitlines() if ln.strip().startswith("{")][-1])
        self.assertFalse(prep_c.get("reused"), prep_c)
        c_task_bytes = (self.root / prep_c["task"]).read_bytes()
        for out_j in (self._cli_json("status"), self._cli_json("next")):
            self.assertEqual(
                ("S4", "action", True, f"review --prepare --figure {fid2}", fid2, prep_c["task"], False),
                (out_j.get("stage"), out_j.get("outcome"), out_j.get("work_remaining"), out_j.get("next"), out_j.get("figure_id"), out_j.get("review_task"), out_j.get("report_receivable")),
                out_j,
            )

        # Revert disk back to A while C is still pending -> check, status, next, prepare, register ALL block on pending C!
        self.put_svg(fid2, svg_a)
        chk_stale = self._check_review()
        self.assertFalse(chk_stale["deliverable"], chk_stale)
        self.assertEqual(prep_c["task"], chk_stale.get("stale_pending_figure_reviews", {}).get(fid2, {}).get("task"), chk_stale)
        for out_stale in (self._cli_json("status"), self._cli_json("next")):
            self.assertEqual(f"review --prepare --figure {fid2}", out_stale.get("next"), out_stale)
            self.assertEqual(prep_c["task"], out_stale.get("review_task"), out_stale)
            self.assertIs(False, out_stale.get("report_receivable"), out_stale)
            self.assertEqual(prep_c["task"], out_stale.get("stale_pending_figure_review", {}).get("task"), out_stale)
        prep_plain_blk = self.build("review", "--prepare", "--figure", fid2, "--creator", "svg-c", "--json")
        self.assertEqual(1, prep_plain_blk.returncode, prep_plain_blk.stdout + prep_plain_blk.stderr)
        self.assertIn(prep_c["task"], prep_plain_blk.stdout + prep_plain_blk.stderr)
        self.assertEqual(c_task_bytes, (self.root / prep_c["task"]).read_bytes(), "旧待收单图任务文件不得被覆盖")
        self.assertEqual(1, self.build("publish", "--register", "--json").returncode)

        # Explicitly withdraw C -> C's task file preserved, new round opened and received -> deliverable restored
        wd_proc = self.build(
            "review", "--prepare", "--figure", fid2, "--creator", "svg-c", "--new",
            "--task", prep_c["task"],
            "--completion", json.dumps({"invocation": "inv-wd-fig-c", "state": "cancelled"}),
            "--reason", "reverted fig2 back to A before C completed", "--json",
        )
        self.assertEqual(0, wd_proc.returncode, wd_proc.stdout + wd_proc.stderr)
        self.assertEqual(c_task_bytes, (self.root / prep_c["task"]).read_bytes())
        wd_j = json.loads([ln for ln in wd_proc.stdout.splitlines() if ln.strip().startswith("{")][-1])
        import hashlib  # noqa: PLC0415
        rep_wd = self.root / wd_j["report"]
        rep_wd.parent.mkdir(parents=True, exist_ok=True)
        rep_wd.write_text(
            f"content_key: {wd_j['contentKey']}\nfigure_id: {fid2}\nconclusion: pass\nvisual_verification: rendered_view\nviewed_artifact: AR/figures/{fid2}.svg\n\n恢复 A 复核通过。\n",
            encoding="utf-8",
        )
        st_fig_rdy, nx_fig_rdy = self._cli_json("status"), self._cli_json("next")
        for out_rdy in (st_fig_rdy, nx_fig_rdy):
            self.assertEqual(
                ("S4", "action", True, "review --receive", fid2, wd_j["task"], True),
                (out_rdy.get("stage"), out_rdy.get("outcome"), out_rdy.get("work_remaining"), out_rdy.get("next"), out_rdy.get("figure_id"), out_rdy.get("review_task"), out_rdy.get("report_receivable")),
                out_rdy,
            )
        for cmd_val in (st_fig_rdy.get("next_public_command", ""), nx_fig_rdy.get("next_public_command", ""), nx_fig_rdy.get("card", "")):
            self.assertIn(wd_j["task"], cmd_val)
            self.assertIn("--executor", cmd_val)
            self.assertNotIn("<任务md路径>", cmd_val)
        rx_wd = self.build(
            "review", "--receive", "--task", wd_j["task"],
            "--completion", json.dumps({"invocation": "inv-fig-a-after-wd", "state": "completed"}),
            "--receipt", json.dumps({"status": "ok", "report_path": rep_wd.name, "sha256": hashlib.sha256(rep_wd.read_bytes()).hexdigest(), "blocker_count": 0}),
            "--executor", "subagent-fig-after-wd", "--json",
        )
        self.assertEqual(0, rx_wd.returncode, rx_wd.stdout + rx_wd.stderr)
        self.assertTrue(self._check_review()["deliverable"])

        # Case 3 (R1): deleting an optional self-chosen SVG while its figure_review is pending must NOT drop the pending review
        (self.fr / "AR" / "figures" / f"{fid1}.svg").unlink(missing_ok=True)
        (self.fr / "AR" / "figures" / f"{fid2}.svg").unlink(missing_ok=True)
        self.edit("超出日限额时拒绝支付。", "超出日限额时拒绝支付并展示明确原因。")
        self._pass_story_review("none")
        self.assertTrue(self._check_review()["deliverable"])
        svg_opt = svg('<rect x="18" y="18" width="24" height="12"/>')
        self.put_svg(fid2, svg_opt)
        prep_opt = json.loads(self.build("review", "--prepare", "--figure", fid2, "--creator", "svg-c", "--json").stdout.strip().splitlines()[-1])
        (self.fr / "AR" / "figures" / f"{fid2}.svg").unlink()
        chk_del_opt = self._check_review()
        self.assertFalse(chk_del_opt["deliverable"], "撤下自选 SVG 不得抹去尚未处置的待收单图复核")
        self.assertIn(fid2, chk_del_opt.get("stale_pending_figure_reviews", {}), chk_del_opt)
        self.assertEqual(prep_opt["task"], chk_del_opt["stale_pending_figure_reviews"][fid2]["task"])
        for out_opt_blk in (self._cli_json("status"), self._cli_json("next")):
            self.assertEqual(f"review --prepare --figure {fid2}", out_opt_blk.get("next"), out_opt_blk)
            self.assertEqual(prep_opt["task"], out_opt_blk.get("review_task"), out_opt_blk)
        self.assertEqual(1, self.build("publish", "--register", "--json").returncode)
        # R2 Rev15: 主动撤回已删除且无必做义务的自选 SVG 旧轮 -> 仅处置旧轮为 withdrawn，不要求恢复 SVG、不开新轮，前台立刻放行至 publish --register
        wd_opt_proc = self.build(
            "review", "--prepare", "--figure", fid2, "--creator", "svg-c", "--new",
            "--task", prep_opt["task"],
            "--completion", json.dumps({"invocation": "inv-wd-opt-del", "state": "cancelled"}),
            "--reason", "主动撤下自选 SVG 不再增强", "--json",
        )
        self.assertEqual(0, wd_opt_proc.returncode, wd_opt_proc.stdout + wd_opt_proc.stderr)
        wd_opt = json.loads([ln for ln in wd_opt_proc.stdout.splitlines() if ln.strip().startswith("{")][-1])
        self.assertTrue(wd_opt.get("withdrawn_only"), wd_opt)
        self.assertFalse((self.fr / "AR" / "figures" / f"{fid2}.svg").exists())
        self.assertTrue(self._check_review()["deliverable"], "撤回无义务自选图旧轮后应恢复可交付")
        for out_opt_ok in (self._cli_json("status"), self._cli_json("next")):
            self.assertEqual("publish --register", out_opt_ok.get("next"), out_opt_ok)

    def test_unnominated_existing_svg_and_reader_nominated_missing_svg_block_until_fulfilled(self) -> None:
        fid1, fid2 = self._setup_two_figures()
        # Case A: Story passes with enhance_figures: none, while author already created fid1.svg on disk -> un-nominated SVG still requires figure_review
        self.put_svg(fid1, svg('<rect x="3" y="3" width="20" height="10"/>'))
        self._pass_story_review("none")
        chk_unnom = self._check_review()
        self.assertFalse(chk_unnom["deliverable"], chk_unnom)
        self.assertIn(fid1, chk_unnom["enhance_figures"])
        self.assertEqual([fid1], chk_unnom["pending_figures"])
        self.assertTrue(any(fid1 in m for m in chk_unnom.get("missing_artifacts", [])), chk_unnom)

        # Fulfill fid1 review -> passes
        self.make_ready(fid1)
        self.assertTrue(self._check_review()["deliverable"])

        # S03 §4: Story text changes while fid1.svg bytes stay unchanged -> view --status reports display_ready=True
        # AND review state="stale" (NOT "ready"), matching review --check!
        self.edit("超出日限额时拒绝支付。", "超出日限额时拒绝支付并给出明确超限说明。")
        chk_after_edit = self._check_review()
        self.assertFalse(chk_after_edit["deliverable"], chk_after_edit)
        st_after_edit = json.loads(self.build("view", "--mode", "status", "--json").stdout.strip().splitlines()[-1])
        self.assertFalse(st_after_edit["complete"], st_after_edit)
        self.assertEqual("blocked", st_after_edit["story_review_status"], st_after_edit)
        f1_after_edit = next(it for it in st_after_edit["items"] if it["id"] == fid1)
        self.assertTrue(f1_after_edit["display_ready"], f1_after_edit)
        self.assertEqual("stale", f1_after_edit["state"], f1_after_edit)
        # Even after Story v2 passes review, unchanged fid1.svg still needs single_key re-review for v2 textKey
        self._pass_story_review("none")
        st_after_v2_story = json.loads(self.build("view", "--mode", "status", "--json").stdout.strip().splitlines()[-1])
        f1_v2 = next(it for it in st_after_v2_story["items"] if it["id"] == fid1)
        self.assertTrue(f1_v2["display_ready"], f1_v2)
        self.assertEqual("stale", f1_v2["state"], f1_v2)
        self.assertFalse(self._check_review()["deliverable"])
        self.make_ready(fid1)
        st_v2_ok = json.loads(self.build("view", "--mode", "status", "--json").stdout.strip().splitlines()[-1])
        self.assertTrue(st_v2_ok["complete"], st_v2_ok)
        self.assertTrue(st_v2_ok["review_eligible"], st_v2_ok)

        # Case B: Story nominates fid2 in enhance_figures while fid2.svg does NOT exist on disk -> blocks with missing AR/figures/<fid2>.svg
        self._pass_story_review(fid2)
        chk_miss = self._check_review()
        self.assertFalse(chk_miss["deliverable"], chk_miss)
        self.assertIn(fid2, chk_miss["enhance_figures"])
        self.assertIn(fid2, chk_miss["pending_figures"])
        self.assertTrue(any(f"AR/figures/{fid2}.svg" in m for m in chk_miss.get("missing_artifacts", [])), chk_miss)
        # 接续核验 R3：轮次快照直接交付、不静默换路径、同源渲染保留、缺证不可借 --new 抹掉实质否决与 A->B->A 复用
        self.setUp()
        self._assert_r3_rendered_view_replacement_preservation_and_unverifiable_guard()

    def _assert_r3_rendered_view_replacement_preservation_and_unverifiable_guard(self) -> None:
        """R3：原图实看后换图（轮次快照与同源 PNG 渲染保留、B 不得替 A 签字、旧 pass 不放行新图、缺证不可用 --new 抹掉实质否决、view 状态区分可收/仅源码/实际画面与 A->B->A）。"""
        import hashlib  # noqa: PLC0415

        fid1, fid2 = self._setup_two_figures()
        svg_a = svg('<rect x="1" y="1" width="18" height="10"/>')
        svg_b = svg('<rect x="2" y="2" width="48" height="24"/>')
        self.put_svg(fid1, svg_a)
        self.put_svg(fid2, svg('<rect x="3" y="3" width="14" height="14"/>'))
        self._pass_story_review(f"{fid1},{fid2}")

        # 0) view --mode status 区分 仅源码(source_only) vs 实际画面(rendered_view) vs 可收(pending-receive)
        self.make_ready(fid2, verdict="PASS", visual_verification="source_only")
        st0 = json.loads(self.build("view", "--mode", "status", "--json").stdout.strip().splitlines()[-1])
        it_f2_src = next(i for i in st0["items"] if i["id"] == fid2)
        self.assertEqual(("ready", "source_only"), (it_f2_src.get("state"), it_f2_src.get("visual_verification")), it_f2_src)
        el0_f2 = self._elig()["figures"][fid2]
        self.assertEqual(("ready", "source_only", True), (el0_f2.get("state"), el0_f2.get("visual_verification"), el0_f2.get("visual_benefit_pending")), el0_f2)
        self.assertFalse(el0_f2.get("viewed_artifact"))

        # 1) Case A1: 原图 A 实看(rendered_view, AR/figures/fid1.svg)给出实质 fail，收件前原图已被替换成 B ->
        #    prepare 保存的轮次快照可核同版 A：--new 不可跳过收件；view 显可收；receive 保留 A 历史否决；
        #    B 的检查显未闭环旧否决报告与归责，B 重派带 previous_report=A.report
        prep_a_fail = json.loads(self.build("review", "--prepare", "--figure", fid1, "--creator", "svg-c", "--json").stdout.strip().splitlines()[-1])
        snap_a_svg = prep_a_fail.get("snapshot", {}).get("svg", "")
        self.assertTrue(snap_a_svg, prep_a_fail)
        task_a_txt = (self.root / prep_a_fail["task"]).read_text(encoding="utf-8")
        self.assertIn(snap_a_svg, task_a_txt, "单图任务书须直接交付本轮冻结快照 SVG，不送可变活动路径")
        rep_a_fail = self.root / prep_a_fail["report"]
        rep_a_fail.parent.mkdir(parents=True, exist_ok=True)
        # 先验证：活动路径已换 B 后，报告若误填活动路径 AR/figures/<fid1>.svg 必须严格拒绝（绝不静默改指快照）
        self.put_svg(fid1, svg_b)
        rep_a_fail.write_text(
            f"content_key: {prep_a_fail['contentKey']}\nfigure_id: {fid1}\nconclusion: fail\n"
            f"visual_verification: rendered_view\nviewed_artifact: AR/figures/{fid1}.svg\n\n"
            "## 视觉阻断\n\n- 回退箭头穿过主节点造成误读，回图修订布局。\n",
            encoding="utf-8",
        )
        rec_a_stale_live = self.build(
            "review", "--receive", "--task", prep_a_fail["task"],
            "--completion", json.dumps({"invocation": "inv-fig1-a-stale-live", "state": "completed"}),
            "--receipt", json.dumps({"status": "ok", "report_path": rep_a_fail.name, "sha256": hashlib.sha256(rep_a_fail.read_bytes()).hexdigest(), "blocker_count": 1}),
            "--executor", "fig-reviewer-a", "--json",
        )
        self.assertEqual(1, rec_a_stale_live.returncode, "活动路径已换图时禁止静默把活动路径换成快照收件")
        # 报告按任务书交付的冻结快照路径填写 -> 严格核对快照字节通过，且 --new 不可跳过收件
        rep_a_fail.write_text(
            f"content_key: {prep_a_fail['contentKey']}\nfigure_id: {fid1}\nconclusion: fail\n"
            f"visual_verification: rendered_view\nviewed_artifact: {snap_a_svg}\n\n"
            "## 视觉阻断\n\n- 回退箭头穿过主节点造成误读，回图修订布局。\n",
            encoding="utf-8",
        )
        proc_skip = self.build(
            "review", "--prepare", "--figure", fid1, "--creator", "svg-c", "--new",
            "--task", prep_a_fail["task"],
            "--completion", json.dumps({"invocation": "inv-skip-a-fail", "state": "cancelled"}),
            "--reason", "企图用 --new 跳过 A 实看否决", "--json",
        )
        self.assertEqual(1, proc_skip.returncode, proc_skip.stdout + proc_skip.stderr)
        st_pend_a = json.loads(self.build("view", "--mode", "status", "--json").stdout.strip().splitlines()[-1])
        it_f1_pend = next(i for i in st_pend_a["items"] if i["id"] == fid1)
        self.assertEqual(("stale", True, True, "receivable"),
                         (it_f1_pend.get("state"), it_f1_pend.get("report_present"), it_f1_pend.get("report_receivable"), it_f1_pend.get("report_status")),
                         it_f1_pend)
        el_pend_a = self._elig()["figures"][fid1]
        self.assertEqual(("stale", True, True, "fail"),
                         (el_pend_a.get("state"), el_pend_a.get("report_present"), el_pend_a.get("report_receivable"), el_pend_a.get("pending_conclusion")),
                         el_pend_a)

        rec_a_fail_proc = self.build(
            "review", "--receive", "--task", prep_a_fail["task"],
            "--completion", json.dumps({"invocation": "inv-fig1-a-fail", "state": "completed"}),
            "--receipt", json.dumps({"status": "ok", "report_path": rep_a_fail.name, "sha256": hashlib.sha256(rep_a_fail.read_bytes()).hexdigest(), "blocker_count": 1}),
            "--executor", "fig-reviewer-a", "--json",
        )
        self.assertEqual(0, rec_a_fail_proc.returncode, rec_a_fail_proc.stdout + rec_a_fail_proc.stderr)
        rec_a_fail = json.loads(rec_a_fail_proc.stdout.strip().splitlines()[-1])
        self.assertEqual((True, False, "fail"), (rec_a_fail.get("historical_round"), rec_a_fail.get("applies_to_current"), rec_a_fail.get("conclusion")), rec_a_fail)
        self.assertIn("snapshot/", rec_a_fail.get("viewed_artifact", ""), rec_a_fail)

        chk_after_a_fail = self._check_review()
        self.assertFalse(chk_after_a_fail["deliverable"], chk_after_a_fail)
        unres_f1 = chk_after_a_fail.get("unresolved_failed_figure_reviews", {}).get(fid1)
        self.assertTrue(unres_f1, chk_after_a_fail)
        self.assertEqual(prep_a_fail["report"], unres_f1.get("report"))
        self.assertTrue(unres_f1.get("blockers"), unres_f1)
        self.assertIn(f"AR/figures/{fid1}.svg", unres_f1.get("attribution", ""))
        self.assertEqual(prep_a_fail["report"], self._elig()["figures"][fid1].get("unresolved_failed_report"))

        # 2) Case A2: 同源 PNG 渲染保留 & 旧 pass 换图后不给 B 签字
        #    为 B 配 render.json + PNG 实看 pass -> 换回 C，再写 C 的 render.json + PNG 之前先验证 B 的旧 pass 被收为 historical 且不给 C 放行
        b_info = chk_after_a_fail["figureAssets"][fid1]
        png_b_path = self.fr / "AR" / "figures" / f"{fid1}.png"
        png_b_bytes = PNG + b"render-B"
        png_b_path.write_bytes(png_b_bytes)
        render_json_path = self.fr / "AR" / "story-src" / "figures" / f"{fid1}.render.json"
        render_json_path.parent.mkdir(parents=True, exist_ok=True)
        render_json_path.write_text(json.dumps({
            "figure_id": fid1,
            "svg_tree_sha256": b_info["tree_sha256"],
            "artifact_path": f"AR/figures/{fid1}.png",
            "artifact_sha256": hashlib.sha256(png_b_bytes).hexdigest(),
        }), encoding="utf-8")
        prep_b_png = json.loads(self.build("review", "--prepare", "--figure", fid1, "--creator", "svg-c", "--json").stdout.strip().splitlines()[-1])
        self.assertEqual(prep_a_fail["report"], prep_b_png.get("previous_report"), prep_b_png)
        snap_b_png = prep_b_png.get("snapshot", {}).get("png", "")
        self.assertTrue(snap_b_png, prep_b_png)
        self.assertIn(snap_b_png, (self.root / prep_b_png["task"]).read_text(encoding="utf-8"))
        rep_b_png = self.root / prep_b_png["report"]
        rep_b_png.parent.mkdir(parents=True, exist_ok=True)
        rep_b_png.write_text(
            f"content_key: {prep_b_png['contentKey']}\nfigure_id: {fid1}\nconclusion: pass\n"
            f"visual_verification: rendered_view\nviewed_artifact: {snap_b_png}\n\n## 视觉复核\n\n- 实看 PNG 布局清楚。\n",
            encoding="utf-8",
        )
        # Swap disk SVG & PNG & render.json from B -> C BEFORE receiving B's report!
        svg_c = svg('<rect x="4" y="4" width="64" height="28"/>')
        self.put_svg(fid1, svg_c)
        c_info = self._check_review()["figureAssets"][fid1]
        png_c_bytes = PNG + b"render-C"
        png_b_path.write_bytes(png_c_bytes)
        render_json_path.write_text(json.dumps({
            "figure_id": fid1,
            "svg_tree_sha256": c_info["tree_sha256"],
            "artifact_path": f"AR/figures/{fid1}.png",
            "artifact_sha256": hashlib.sha256(png_c_bytes).hexdigest(),
        }), encoding="utf-8")
        rec_b_png_proc = self.build(
            "review", "--receive", "--task", prep_b_png["task"],
            "--completion", json.dumps({"invocation": "inv-fig1-b-png", "state": "completed"}),
            "--receipt", json.dumps({"status": "ok", "report_path": rep_b_png.name, "sha256": hashlib.sha256(rep_b_png.read_bytes()).hexdigest(), "blocker_count": 0}),
            "--executor", "fig-reviewer-b", "--json",
        )
        self.assertEqual(0, rec_b_png_proc.returncode, rec_b_png_proc.stdout + rec_b_png_proc.stderr)
        rec_b_png = json.loads(rec_b_png_proc.stdout.strip().splitlines()[-1])
        self.assertEqual((True, False, "pass"), (rec_b_png.get("historical_round"), rec_b_png.get("applies_to_current"), rec_b_png.get("conclusion")), rec_b_png)
        self.assertIn("snapshot/", rec_b_png.get("viewed_artifact", ""), rec_b_png)
        # C MUST NOT inherit B's pass: review --check blocks, view --status is stale, view --mode svg refuses switching C
        chk_c = self._check_review()
        self.assertFalse(chk_c["deliverable"], "旧图 B 的通过不能签给新图 C")
        self.assertIn(fid1, chk_c["pending_figures"])
        self.assertFalse(chk_c.get("unresolved_failed_figure_reviews", {}).get(fid1), chk_c)
        self.assertIsNone(self._elig()["figures"][fid1].get("unresolved_failed_report"))
        st_c = json.loads(self.build("view", "--mode", "status", "--json").stdout.strip().splitlines()[-1])
        it_c = next(i for i in st_c["items"] if i["id"] == fid1)
        self.assertTrue(it_c["display_ready"], it_c)
        self.assertEqual("stale", it_c["state"], it_c)
        self.build("view", "--mode", "svg", "--id", fid1)
        self.assertFalse(self.shown(fid1), "未获自身复核的新图 C 不得切换到 SVG 视图")

        # 3) Case A3: 不能证明旧实看（B 替换 A、且报告指向仅含 B 证明的 .png 或缺失同版快照）->
        #    绝不借 B 给 A 签字；不给实看通过；绝不让实质否决借 --new 消失！
        # Remove PNG/render.json before preparing C, then report on C claims rendered_view with unverified PNG; then swap C -> D with D's PNG/render.json!
        png_b_path.unlink(missing_ok=True)
        render_json_path.unlink(missing_ok=True)
        prep_c_unver = json.loads(self.build("review", "--prepare", "--figure", fid1, "--creator", "svg-c", "--json").stdout.strip().splitlines()[-1])
        self.assertFalse(prep_c_unver.get("snapshot", {}).get("png"), prep_c_unver)
        rep_c_unver = self.root / prep_c_unver["report"]
        rep_c_unver.parent.mkdir(parents=True, exist_ok=True)
        rep_c_unver.write_text(
            f"content_key: {prep_c_unver['contentKey']}\nfigure_id: {fid1}\nconclusion: fail\n"
            f"visual_verification: rendered_view\nviewed_artifact: AR/figures/{fid1}.png\n\n"
            "## 视觉阻断\n\n- 原图 C 连线交叉严重，必须重排。\n",
            encoding="utf-8",
        )
        svg_d = svg('<rect x="8" y="8" width="72" height="32"/>')
        self.put_svg(fid1, svg_d)
        d_info = self._check_review()["figureAssets"][fid1]
        png_d_bytes = PNG + b"render-D"
        png_b_path.write_bytes(png_d_bytes)
        render_json_path.write_text(json.dumps({
            "figure_id": fid1,
            "svg_tree_sha256": d_info["tree_sha256"],
            "artifact_path": f"AR/figures/{fid1}.png",
            "artifact_sha256": hashlib.sha256(png_d_bytes).hexdigest(),
        }), encoding="utf-8")
        # receive MUST reject borrowing D's PNG/render.json for C!
        rec_c_bad = self.build(
            "review", "--receive", "--task", prep_c_unver["task"],
            "--completion", json.dumps({"invocation": "inv-fig1-c-bad", "state": "completed"}),
            "--receipt", json.dumps({"status": "ok", "report_path": rep_c_unver.name, "sha256": hashlib.sha256(rep_c_unver.read_bytes()).hexdigest(), "blocker_count": 1}),
            "--executor", "fig-reviewer-c", "--json",
        )
        self.assertEqual(1, rec_c_bad.returncode, "换成 D 后绝不能借 D 的渲染证明替 C 签字")
        self.assertIn("严禁借新图", rec_c_bad.stdout + rec_c_bad.stderr)
        # --new MUST NOT withdraw/erase C's substantive fail report even though viewed_artifact is invalid_viewed_artifact!
        wd_c_bad = self.build(
            "review", "--prepare", "--figure", fid1, "--creator", "svg-c", "--new",
            "--task", prep_c_unver["task"],
            "--completion", json.dumps({"invocation": "inv-wd-c-fail", "state": "cancelled"}),
            "--reason", "企图把原图实看缺证折成可撤回", "--json",
        )
        self.assertEqual(1, wd_c_bad.returncode, wd_c_bad.stdout + wd_c_bad.stderr)
        self.assertIn("不能借 --new 撤回", wd_c_bad.stdout + wd_c_bad.stderr)
        chk_c_unver = self._check_review()
        self.assertFalse(chk_c_unver["deliverable"])
        stale_c = chk_c_unver.get("stale_pending_figure_reviews", {}).get(fid1, {})
        self.assertEqual((prep_c_unver["report"], "fail", "invalid_viewed_artifact", False),
                         (stale_c.get("report"), stale_c.get("pending_conclusion"), stale_c.get("report_status"), stale_c.get("report_receivable")),
                         chk_c_unver)
        st_c_unver = json.loads(self.build("view", "--mode", "status", "--json").stdout.strip().splitlines()[-1])
        it_c_unver = next(i for i in st_c_unver["items"] if i["id"] == fid1)
        self.assertEqual(("stale", "invalid_viewed_artifact", False),
                         (it_c_unver.get("state"), it_c_unver.get("report_status"), it_c_unver.get("report_receivable")),
                         it_c_unver)

        # Also verify: missing snapshot on SVG pass report -> receive rejects ("不给实看通过") and --new rejects withdrawing
        snap_svg_c = self.root / prep_c_unver["snapshot"]["svg"]
        snap_svg_c.unlink()
        rep_c_unver.write_text(
            f"content_key: {prep_c_unver['contentKey']}\nfigure_id: {fid1}\nconclusion: pass\n"
            f"visual_verification: rendered_view\nviewed_artifact: AR/figures/{fid1}.svg\n\n## 视觉复核\n\n- 声称实看过旧 SVG。\n",
            encoding="utf-8",
        )
        rec_c_nosnap = self.build(
            "review", "--receive", "--task", prep_c_unver["task"],
            "--completion", json.dumps({"invocation": "inv-fig1-c-nosnap", "state": "completed"}),
            "--receipt", json.dumps({"status": "ok", "report_path": rep_c_unver.name, "sha256": hashlib.sha256(rep_c_unver.read_bytes()).hexdigest(), "blocker_count": 0}),
            "--executor", "fig-reviewer-c", "--json",
        )
        self.assertEqual(1, rec_c_nosnap.returncode, "无同版可核原件或快照时不得给实看通过")
        self.assertEqual(1, self.build(
            "review", "--prepare", "--figure", fid1, "--creator", "svg-c", "--new",
            "--task", prep_c_unver["task"],
            "--completion", json.dumps({"invocation": "inv-wd-c-pass", "state": "cancelled"}),
            "--reason", "企图撤回无法核实实看的旧报告", "--json",
        ).returncode)

        # 4) Once original reviewer updates report to source_only (honest recovery when image unreachable), receive succeeds, then D passes rendered_view -> view shows rendered_view + viewed_artifact!
        rep_c_unver.write_text(
            f"content_key: {prep_c_unver['contentKey']}\nfigure_id: {fid1}\nconclusion: fail\n"
            "visual_verification: source_only\nviewed_artifact: none\n\n## 视觉阻断\n\n- 源码分组存在遮挡风险。\n",
            encoding="utf-8",
        )
        self.assertEqual(0, self.build(
            "review", "--receive", "--task", prep_c_unver["task"],
            "--completion", json.dumps({"invocation": "inv-fig1-c-src-fail", "state": "completed"}),
            "--receipt", json.dumps({"status": "ok", "report_path": rep_c_unver.name, "sha256": hashlib.sha256(rep_c_unver.read_bytes()).hexdigest(), "blocker_count": 1}),
            "--executor", "fig-reviewer-c", "--json",
        ).returncode)
        self.make_ready(fid1, verdict="PASS", visual_verification="rendered_view", rendered_view=f"AR/figures/{fid1}.png")
        st_final = json.loads(self.build("view", "--mode", "status", "--json").stdout.strip().splitlines()[-1])
        it_f1_final = next(i for i in st_final["items"] if i["id"] == fid1)
        self.assertEqual(("ready", "rendered_view"), (it_f1_final.get("state"), it_f1_final.get("visual_verification")), it_f1_final)
        el_final_f1 = self._elig()["figures"][fid1]
        self.assertEqual(("ready", "rendered_view", False, f"doc/features/{FEATURE}/AR/figures/{fid1}.png"),
                         (el_final_f1.get("state"), el_final_f1.get("visual_verification"), el_final_f1.get("visual_benefit_pending"), el_final_f1.get("viewed_artifact")),
                         el_final_f1)
        chk_final = self._check_review()
        self.assertTrue(chk_final["deliverable"])
        self.assertEqual(f"doc/features/{FEATURE}/AR/figures/{fid1}.png", chk_final["visual_verification"][fid1].get("viewed_artifact"))

        # A->B->A legal reuse preserved on fid2 (fid2 was ready on source_only, switch to temp X then back to original svg)
        p_f2_src = next(r for r in json.loads((self.fr / "AR" / "story-src" / "state.json").read_text(encoding="utf-8"))["reviews"] if r.get("figure_id") == fid2)
        f2_orig_svg = (self.fr / "AR" / "figures" / f"{fid2}.svg").read_text(encoding="utf-8")
        self.put_svg(fid2, svg('<rect x="99" y="99" width="12" height="12"/>'))
        self.assertFalse(self._check_review()["deliverable"])
        self.put_svg(fid2, f2_orig_svg)
        self.assertTrue(self._check_review()["deliverable"])
        prep_f2_re = json.loads(self.build("review", "--prepare", "--figure", fid2, "--creator", "svg-c", "--json").stdout.strip().splitlines()[-1])
        self.assertEqual((True, p_f2_src["task"]), (prep_f2_re.get("reused"), prep_f2_re.get("task")), prep_f2_re)
