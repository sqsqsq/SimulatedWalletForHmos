"""story 里由脚本管理的正式图：一张图一个 ID，`.mmd` 是唯一真源，同一块里在 Mermaid 与同 ID 的增强 SVG 之间切换。

锁的是视图合同：正式图源的建立、按源重铺与坏块零写入；一块一次只放一种形态，块外正文一个字节不动；
没有正式图就不适用；有图时只列已开始的增强（已有 SVG 或图审工作目录），普通 Mermaid 不是待办；验收请求只绑图源、SVG 与本地资源，任一变化让这一张过期，
别的章节、编号、分隔空行与显隐不让它过期；旧版补充阅读槽与旧补充图报告不被当成本版对象；
正式入口（story-build 其它命令、阶段钩子、预检、story_flow）先回到 Mermaid，结束或失败后恢复可用的 SVG。
SVG 与源对不对、好不好读不在这里——那是独立审查的事。
"""
from __future__ import annotations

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
BUILD = CORE / "story-build.mjs"
CHECK = CORE / "story" / "figure-check.py"
FLOW = CORE / "story_flow.py"
FEATURE = "FIG90001"
FLOW_SRC = "flowchart TD\n  A[提交] --> B{受理?}\n  B -->|是| C[等回执]\n  B -->|否| D[提示重试]\n"
SEQ_SRC = "sequenceDiagram\n  用户->>钱包: 申请退款\n  钱包->>云侧: 提交退款\n  云侧-->>钱包: 受理结果\n  钱包-->>用户: 展示结果\n"
PNG = bytes([0x89, 0x50, 0x4E, 0x47, 0x0D, 0x0A, 0x1A, 0x0A])
SUBMIT = ("### 提交与回执\n\n看这张图要看出受理失败去哪。\n\n```mermaid\n" + FLOW_SRC + "```\n\n图后：回执超时由服务端重试。\n\n"
          "| 情形 | 去向 |\n|---|---|\n| 受理失败 | 提示重试 |\n\n")
REST = "### 取消\n\n取消后退款。\n\n## 异常与恢复\n\n### 共同恢复规则\n\n本地记录清掉后按远端事实恢复。\n"
STORY = "# FIG90001 甲需求\n\n## 业务流程\n\n" + SUBMIT + REST
#: 两种题材：流程与时序各一张
TWO = STORY.replace("取消后退款。\n", "取消后退款。\n\n```mermaid\n" + SEQ_SRC + "```\n")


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
        return json.loads(self.view("status").stdout)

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

    def make_ready(self, fid: str | None = None, verdict: str = "PASS", **report: object) -> dict:
        """走完验收：生成请求、放一份独立审查报告（替身，只为绑定与结论自洽）。"""
        fid = fid or self.fig_id()
        self.ok("review-request", "--id", fid)
        request = json.loads((self.reading(fid) / "request.json").read_text(encoding="utf-8"))
        body = {"request_id": request["request_id"], "executor": "subagent-7",
                "checks": [{"id": c, "verdict": verdict, "evidence": f"核过 {c}"} for c in request["checks"]],
                "blocking_findings": [], "advisories": [], "unreviewed": [], **report}
        (self.reading(fid) / "report.json").write_text(json.dumps(body, ensure_ascii=False), encoding="utf-8")
        return request

    def ready(self, fid: str | None = None) -> None:
        self.ok("prepare")
        fid = fid or self.fig_id()
        self.put_svg(fid)
        self.make_ready(fid)
        self.assertEqual("ready", self.state(fid))


class OneFigureTwoForms(FigureViewCase):
    def test_no_figure_is_not_applicable_and_the_views_change_nothing(self) -> None:
        self.story.write_text(STORY.replace("```mermaid\n" + FLOW_SRC + "```\n\n", ""), encoding="utf-8")
        self.ok("prepare")
        self.assertEqual({"applicable": False, "complete": True, "items": [], "figures": [], "active_svg_ids": [], "problems": [], "next": None}, self.work())
        before = self.story.read_bytes()
        for mode in ("svg", "mermaid"):
            self.ok(mode)
        self.assertIn("不需要 SVG", self.ok("toggle").stdout)
        self.assertEqual(before, self.story.read_bytes(), "没有图时视图改了 story")
        self.assertFalse((self.fr / "AR" / "figures").exists())

    def test_a_plain_mermaid_figure_is_not_work_and_a_started_one_is_until_reviewed(self) -> None:
        """不是每张图都要做：只有 Mermaid 的图不进工作集合；放了 SVG 或开了图审工作就是本轮要做完的工作。"""
        self.ok("prepare")
        fid = self.fig_id()
        work0 = self.work()
        self.assertEqual((True, True, [], [], None, []),
                         (work0["applicable"], work0["complete"], work0["items"], work0["problems"], work0["next"], work0["active_svg_ids"]),
                         "普通 Mermaid 图被当成了待办")
        self.assertEqual([fid], [f["id"] for f in work0["figures"]])
        self.put_svg()
        work = self.work()
        self.assertEqual((False, [(fid, "no-request")]), (work["complete"], [(i["id"], i["state"]) for i in work["items"]]))
        self.assertIn(fid, work["next"])
        self.make_ready()
        work = self.work()
        self.assertEqual((True, None), (work["complete"], work["next"]))
        (self.fr / "AR" / "figures" / f"{fid}.svg").unlink()           # 图审工作还在、SVG 丢了：仍是没做完的增强
        self.assertEqual("no-svg", self.state())

    def test_svg_replaces_mermaid_in_the_same_block_and_comes_back_byte_for_byte(self) -> None:
        self.ready()
        fid = self.fig_id()
        formal = self.text()
        proc = self.ok("svg")
        self.assertIn("其中显示增强 SVG 的 1 张", proc.stdout)
        self.assertTrue(self.shown(), "SVG 没有放进原图块")
        self.assertNotIn("```mermaid", self.text(), "两种形态同时出现")
        outside = lambda t: t[:t.index(f"<!-- story-figure:{fid}:begin -->")] + t[t.index(f"<!-- story-figure:{fid}:end -->"):]  # noqa: E731
        self.assertEqual(outside(formal), outside(self.text()), "切换动了块外正文")
        self.ok("mermaid")
        self.assertEqual(formal, self.text(), "收回后不是原来的 Mermaid")
        self.ok("toggle")
        self.assertTrue(self.shown())
        self.ok("toggle")
        self.assertEqual(formal, self.text())
        shown = None
        for _ in range(3):
            self.ok("svg")
            shown = shown or self.text()
            self.assertEqual(shown, self.text(), "再显示一次又改了 story")
            self.ok("mermaid")
            self.assertEqual(formal, self.text(), "收回后没回到正式形态")
        for _ in range(2):
            self.ok("prepare")
            self.assertEqual(formal, self.text(), "重跑 prepare 改了已就位的 story")
        self.assertNotIn("\n\n\n", formal + shown)
        self.assertEqual("ready", self.state(), "显隐周期后已验收证据失效")

    def test_flow_and_sequence_figures_are_handled_one_by_one(self) -> None:
        self.story.write_text(TWO, encoding="utf-8")
        self.ok("prepare")
        flow, seq = self.fig_id(FLOW_SRC), self.fig_id(SEQ_SRC)
        self.assertEqual([flow, seq], self.ids())
        self.put_svg(seq)
        self.make_ready(seq)
        proc = self.ok("svg")
        self.assertTrue(self.shown(seq))
        self.assertEqual("```mermaid", self.block(flow)[0], "没做增强的图也换成了 SVG")
        self.assertNotIn(flow, proc.stdout, "没做增强的图被报成待办")
        work = self.work()
        self.assertEqual((True, {seq: "ready"}), (work["complete"], {i["id"]: i["state"] for i in work["items"]}))
        self.put_svg(flow)                                                  # 开始做这一张、还没审：如实说
        self.assertIn(f"{flow}：", self.ok("svg").stdout, "已开始却没审完的图没说清为什么没显示")
        self.ok("mermaid", "--id", seq)
        self.assertEqual("```mermaid", self.block(seq)[0], "--id 只收回这一张")
        self.ok("svg", "--id", seq)
        self.assertTrue(self.shown(seq))

    def test_a_reference_to_another_figure_is_a_broken_block(self) -> None:
        self.ok("prepare")
        fid = self.fig_id()
        text = self.text()
        begin, end = f"<!-- story-figure:{fid}:begin -->", f"<!-- story-figure:{fid}:end -->"
        self.story.write_text(text[:text.index(begin) + len(begin)] + "\n\n![别的图](figures/other.svg)\n\n" + text[text.index(end):],
                              encoding="utf-8")
        before = self.story.read_bytes()
        for mode in ("mermaid", "svg"):
            with self.subTest(mode):
                proc = self.view(mode)
                self.assertEqual(1, proc.returncode)
                self.assertIn(f"不是 ![{fid}](figures/{fid}.svg) 这一行", proc.stderr)
        self.assertEqual(before, self.story.read_bytes())
        self.ok("prepare", "--id", fid)
        self.assertEqual("```mermaid", self.block()[0])


class EvidenceFollowsTheFigure(FigureViewCase):
    def test_the_request_binds_only_the_source_the_svg_and_its_resources(self) -> None:
        self.ready()
        fid = self.fig_id()
        request = json.loads((self.reading() / "request.json").read_text(encoding="utf-8"))
        self.assertEqual((1, "story-figure-svg/1"), (request["version"], request["method"]))
        self.assertEqual(["semantic_fidelity", "reading_quality"], request["checks"])
        self.assertEqual({"source", "svg", "resources"}, set(request["inputs"]), "请求还绑着章节、依据或放置")
        self.assertEqual(f"AR/story-src/figures/{fid}.mmd", request["inputs"]["source"]["path"])
        self.assertEqual(f"AR/figures/{fid}.svg", request["inputs"]["svg"]["path"])
        out = self.ok("review-request", "--id", fid).stdout
        lines = out.splitlines()
        reviewer = "\n".join(lines[lines.index("【交给审查者】") + 1:lines.index("【作者收尾】")])
        self.assertIn(FLOW_SRC.strip(), reviewer, "任务里没有图源原文")
        for needle in ("方向错", "漏异常", "把动作画成状态变化", "不以「与 Mermaid 重复」拒绝", "重叠"):
            self.assertIn(needle, reviewer, f"审查要点缺「{needle}」")
        self.assertNotIn("review-check", reviewer, "让只读审查者去跑核对命令")
        self.assertNotIn("reading_gain", out)
        self.assertNotIn("placement", out)
        # S24：公开图审派审使用宿主可承载自足任务的独立隔离执行体，不指定已退场的阶段专用角色或排除公共子代理
        self.assertIn("独立隔离执行体", out)
        self.assertIn("独立审查入口缺失", out)
        for retired in ("专用独立只读审查入口", "verifier 子代理", "不走后台通用子代理"):
            self.assertNotIn(retired, out, f"S24 仍残留已退场旧派审说法：{retired}")
        svg_doc = (DEV_EXT / "base" / "skills" / "story" / "reference" / "svg.md").read_text(encoding="utf-8")
        self.assertIn("独立隔离执行体", svg_doc)
        self.assertNotIn("专用独立只读审查入口", svg_doc)
        self.assertIn("以当前已接收全篇审查报告的 `enhance_figures` 为唯一触发依据", svg_doc)
        self.assertTrue(self.work()["applicable"])

    def test_only_the_figure_itself_makes_it_stale(self) -> None:
        self.ready()
        fid = self.fig_id()
        story = self.story.read_bytes()
        source = self.src(fid).read_bytes()
        changes = {
            "SVG": (lambda: self.put_svg(fid, svg("<text>多一句</text>")), lambda: self.put_svg(fid)),
            "图源": (lambda: self.src(fid).write_text(FLOW_SRC.replace("提示重试", "转人工"), encoding="utf-8"),
                   lambda: self.src(fid).write_bytes(source)),
        }
        for name, (change, undo) in changes.items():
            with self.subTest(name):
                change()
                item = self.item(fid)
                self.assertEqual("stale", item["state"], f"{name}变了，旧验收照样成立")
                self.assertIn("生成新请求，交独立审查", item["reason"])
                undo()
                self.assertEqual("ready", self.state(fid))
        unrelated = {
            "别的章节": lambda: self.edit("取消后退款。", "取消后原路退款。"),
            "放置小节的正文": lambda: self.edit("图后：", "图后（改了）："),
            "分隔空行": lambda: self.edit(f"<!-- story-figure:{fid}:begin -->\n\n", f"<!-- story-figure:{fid}:begin -->\n"),
            "标题编号": lambda: self.edit("### 提交与回执", "### 5.1 提交与回执"),
        }
        for name, change in unrelated.items():
            with self.subTest(name):
                change()
                self.assertEqual("ready", self.state(), f"{name}变了，验收被误判过期")
                self.story.write_bytes(story)
        for mode in ("svg", "mermaid", "svg", "mermaid"):
            self.ok(mode)
        self.assertEqual("ready", self.state(), "显隐让验收过期")
        (self.reading() / "render.png").write_bytes(PNG + b"left over")
        self.assertEqual("ready", self.state(), "遗留的渲染图参与了验收")

    def test_each_change_names_the_smallest_recovery(self) -> None:
        self.ready()
        before = json.loads((self.reading() / "request.json").read_text(encoding="utf-8"))["request_id"]
        self.put_svg(text=svg("<text>多一句</text>"))
        self.ok("review-request", "--id", self.fig_id())
        after = json.loads((self.reading() / "request.json").read_text(encoding="utf-8"))["request_id"]
        self.assertNotEqual(before, after, "SVG 变了却没换请求")
        item = self.item()
        self.assertEqual("invalid", item["state"], "旧报告被当成新请求的结论")
        self.assertIn("不重建输入", item["reason"])
        (self.reading() / "report.json").unlink()
        item = self.item()
        self.assertEqual("no-report", item["state"])
        self.assertIn("请求不变", item["reason"])
        self.make_ready()
        self.assertEqual("ready", self.state())
        self.make_ready(verdict="FAIL")
        reason = self.item()["reason"]
        self.assertIn("按意见改 SVG", reason)
        self.assertIn("改 .mmd", reason, "要改图义时没指回图源")

    def test_reports_that_do_not_complete_the_review_are_not_usable(self) -> None:
        self.ready()
        fid = self.fig_id()
        cases = {
            "FAIL": ({}, "FAIL", "failed"),
            "UNKNOWN": ({}, "UNKNOWN", "incomplete"),
            "非法值": ({}, "OK", "invalid"),
            "阻断项": ({"blocking_findings": ["时序方向反了"]}, "PASS", "failed"),
            "未核": ({"unreviewed": ["关键状态名只在嵌入位图里"]}, "PASS", "incomplete"),
            "没有执行引用": ({"executor": ""}, "PASS", "invalid"),
        }
        for name, (extra, verdict, want) in cases.items():
            with self.subTest(name):
                self.make_ready(verdict=verdict, **extra)
                self.assertEqual(want, self.state())
                self.assertEqual(1, self.view("review-check", "--id", fid).returncode)
        self.make_ready()
        report = json.loads((self.reading() / "report.json").read_text(encoding="utf-8"))
        report["checks"] = [c for c in report["checks"] if c["id"] != "reading_quality"]
        (self.reading() / "report.json").write_text(json.dumps(report), encoding="utf-8")
        self.assertEqual("incomplete", self.state(), "缺可读性结论也收了")
        report["checks"].append({"id": "reading_gain", "verdict": "PASS", "evidence": "旧补充图的增益项"})
        (self.reading() / "report.json").write_text(json.dumps(report), encoding="utf-8")
        self.assertEqual("invalid", self.state(), "旧补充图的必核项被当成本版结论")


    def test_a_resource_reached_through_a_nested_svg_is_bound(self) -> None:
        self.ok("prepare")
        figs = self.fr / "AR" / "figures"
        figs.mkdir(parents=True, exist_ok=True)
        (figs / "nested.svg").write_text('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1 1"><image href="../assets/deep.png"/></svg>',
                                         encoding="utf-8")
        (self.fr / "AR" / "assets").mkdir(parents=True, exist_ok=True)
        deep = self.fr / "AR" / "assets" / "deep.png"
        deep.write_bytes(PNG + b"deep")
        self.put_svg(text=svg('<image href="nested.svg"/>'))
        request = self.make_ready()
        self.assertIn("assets/deep.png", json.dumps(request["inputs"]["resources"]), "嵌套 SVG 引用的资源没进请求")
        deep.write_bytes(PNG + b"deep2")
        self.assertEqual("stale", self.state(), "改了嵌套资源，旧验收照样成立")

    def test_review_only_accepts_figures_in_the_story(self) -> None:
        self.ready()
        self.put_svg("other")
        for mode in ("review-request", "review-check"):
            with self.subTest(mode):
                proc = self.view(mode, "--id", "other")
                self.assertEqual(1, proc.returncode)
                self.assertIn("没有 ID 为 other 的正式图块", proc.stderr)


class OldReadingSlotsAreRefused(FigureViewCase):
    """旧版补充阅读槽不是本版对象：各入口拒绝、零写入，并给出旧版收口或 init 重起的去向。"""

    SLOT = "<!-- story-reading:recovery:begin -->\n<!-- story-reading:recovery:end -->\n\n"

    def test_a_story_with_an_old_slot_writes_nothing_and_says_where_to_go(self) -> None:
        self.ok("prepare")
        self.edit("### 取消\n", self.SLOT + "### 取消\n")
        before = self.story.read_bytes()
        work = self.work()
        self.assertFalse(work["complete"])
        self.assertIn("旧版的补充阅读槽", "；".join(work["problems"]))
        for mode in ("prepare", "mermaid", "svg", "toggle"):
            with self.subTest(mode):
                proc = self.view(mode)
                self.assertEqual(1, proc.returncode, proc.stdout)
                self.assertIn("旧版收口，或从 init 重起", proc.stderr)
        self.assertEqual(1, self.build("number").returncode, "带着旧阅读槽的 story 照常进了正式命令")
        self.assertEqual(before, self.story.read_bytes())

    def test_a_stray_reading_link_blocks_check_and_a_registered_image_does_not(self) -> None:
        self.ready()
        fid = self.fig_id()
        (self.fr / "AR" / "story-src" / "decisions.json").write_text(json.dumps({"decisions": []}), encoding="utf-8")
        (self.fr / "AR" / "story-src" / "story-template.md").write_text(
            "# 写作设计\n\n## 骨架\n\n### 05-flow\n\n#### 提交与回执\n- 依据：受理失败去哪\n", encoding="utf-8")
        (self.fr / "AR" / "story-src" / "materials.json").write_text(
            json.dumps({"origins": [{"path": "AR/figures/shot.png"}]}), encoding="utf-8")
        self.edit("取消后退款。", f"取消后退款。\n\n![旧图](figures/{fid}.svg)\n\n![截图](figures/shot.png)\n\n[旧链接]: figures/old.svg")
        shutil.copytree(DEV_EXT_ROOT, self.root / "doc" / "extensions", ignore=shutil.ignore_patterns("__pycache__"))
        self.ok("svg")
        proc = self.build("check")
        self.assertEqual(1, proc.returncode)
        self.assertIn(f"正式图块之外引用了本地阅读资产 AR/figures/{fid}.svg", proc.stderr)
        self.assertIn("AR/figures/old.svg", proc.stderr, "引用式定义漏检")
        self.assertNotIn("本地阅读资产 AR/figures/shot.png", proc.stderr, "登记过的原始材料图片被误拦")
        self.assertEqual(1, proc.stderr.count(f"本地阅读资产 AR/figures/{fid}.svg"), "块里的 SVG 也被当成了块外引用")
        self.assertTrue(self.shown(), "check 之后没有恢复 SVG")


class TheFormalFormIsMermaid(FigureViewCase):
    def test_hooks_and_preflight_bring_back_mermaid(self) -> None:
        self.ready()
        self.ok("svg")
        hook = DEV_EXT / "base" / "hooks" / "shared" / "story-view.mjs"
        driver = ("const h = (await import(process.argv[1])).default;"
                  "process.stdout.write(JSON.stringify(await h({phase:'spec', feature: process.argv[2], projectRoot: process.argv[3]})));")
        got = json.loads(subprocess.run(["node", "--input-type=module", "-e", driver, hook.as_uri(), FEATURE, str(self.root)],
                                        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120).stdout)
        self.assertEqual({"ok": True}, got)
        self.assertFalse(self.shown(), "阶段钩子没有收回 Mermaid")
        self.assertNotIn("figures/", self.text())
        self.ok("svg")
        pre = DEV_EXT / "base" / "hooks" / "shared" / "pre_verifier.mjs"
        driver = ("const h = (await import(process.argv[1])).default;"
                  "process.stdout.write(JSON.stringify(await h({feature: process.argv[2], projectRoot: process.argv[3]})));")
        proc = subprocess.run(["node", "--input-type=module", "-e", driver, pre.as_uri(), FEATURE, str(self.root)],
                              capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
        self.assertEqual(0, proc.returncode, proc.stderr)
        self.assertFalse(self.shown(), "预检没有收回 Mermaid")

    def test_formal_commands_bring_back_mermaid_then_restore_and_keep_their_exit_code(self) -> None:
        self.ready()
        self.ok("svg")
        proc = self.build("number")
        self.assertEqual(0, proc.returncode, proc.stderr)
        self.assertIn("已恢复 1 张图的增强 SVG", proc.stderr)
        self.assertTrue(self.shown(), "成功之后没有恢复 SVG")
        proc = self.build("check")
        self.assertEqual(1, proc.returncode, "业务失败被视图恢复盖掉了")
        self.assertTrue(self.shown(), "失败之后没有恢复 SVG")


    def test_the_flow_reader_restores_and_an_internal_query_does_not(self) -> None:
        self.ready()
        client = CORE / "flow" / "client.mjs"
        driver = ("const m = await import(process.argv[1]);"
                  "const r = m.queryFlowStatus(process.argv[2], process.argv[3], { timeoutMs: 120000 });"
                  "process.stdout.write(JSON.stringify({ error: r.error }));")
        proc = subprocess.run(["node", "--input-type=module", "-e", driver, client.as_uri(), str(self.root), FEATURE],
                              capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180)
        self.assertEqual(0, proc.returncode, proc.stderr)
        self.assertFalse(self.shown(), "内部查询把正式读取的 story 换成了阅读形态")
        # 2.0.8：退出仅恢复调用前原本处于 SVG 形态的图；原本在 Mermaid 时 status 保持 Mermaid
        proc0 = subprocess.run([sys.executable, str(FLOW), "status", "--feature", FEATURE, "--project-root", str(self.root)],
                               capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180)
        out0 = json.loads(proc0.stdout[proc0.stdout.index("{"):])
        self.assertNotIn("view", out0)
        self.assertFalse(self.shown(), "原本是 Mermaid 时 status 不该强行切成 SVG")
        self.ok("svg")
        shown_bytes = self.story.read_bytes()
        mtime_before = self.story.stat().st_mtime_ns
        proc = subprocess.run([sys.executable, str(FLOW), "status", "--feature", FEATURE, "--project-root", str(self.root)],
                              capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180)
        out = json.loads(proc.stdout[proc.stdout.index("{"):])
        self.assertNotIn("view", out, "S07 后只读 status 脱离 VIEW_READERS 零写盘，不再切出/恢复视图")
        self.assertTrue(self.shown(), "只读 status 不得把 SVG 视图改掉")
        self.assertEqual(shown_bytes, self.story.read_bytes(), "只读 status 改写了 AR/story.md 字节")
        self.assertEqual(mtime_before, self.story.stat().st_mtime_ns, "只读 status 改写了 AR/story.md mtime")

    def test_a_started_enhancement_is_finished_before_the_usual_next_step(self) -> None:
        """未点名增强时，即使本地已开始但未做完也不再阻断交付门或返回 finish_reading，只附非阻断阅读提示；仅当全文审查点名 figure_pending 时才路由 finish_reading。"""
        self.ok("prepare")
        fid = self.fig_id()
        sys.path.insert(0, str(CORE))
        from flow import routing  # noqa: PLC0415
        from unittest import mock  # noqa: PLC0415
        contract = {"rounds": [{"round": 1}], "status": "story_written"}
        archived = {**contract, "archived": {"at": "2026-10-21T00:00:00+00:00"}}
        with mock.patch.object(routing, "registration_step", return_value=None):
            step, action = routing.next_step(self.fr, contract)
            self.assertEqual("run_delivery_gate", step, "普通 Mermaid 图被当成了待办")
            self.assertIn("`story-build check --deliver` 交付门", action)
            self.assertIn("本单是本地需求：完整设计交接", action, "本地单的交付选择没按它的来源给")
            self.assertNotIn("送审 /", action, "本地单列出了送审")
            self.assertEqual("done", routing.next_step(self.fr, archived)[0])
            self.put_svg()
            for c, want in ((contract, "run_delivery_gate"), (archived, "done")):
                step, action = routing.next_step(self.fr, c)
                self.assertEqual(want, step, "未点名的本地未完图审不应阻断正常路由")
                self.assertIn("阅读提示", action)
                self.assertIn(fid, action, "阅读提示没说是哪张图")
        driver = ("const m = await import(process.argv[1]);"
                  "process.stdout.write(m.deliveryNextSteps({ featureRoot: process.argv[2], flowPath: process.argv[3],"
                  " args: { feature: process.argv[4] } }));")
        said = subprocess.run(["node", "--input-type=module", "-e", driver, (CORE / "story" / "delivery.mjs").as_uri(),
                               str(self.fr), str(self.fr / "AR" / "story-src" / "story-flow.json"), FEATURE],
                              capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180)
        self.assertIn("交付门通过", said.stdout)
        self.assertIn("阅读提示", said.stdout, f"交付门后的下一步少了非阻断阅读提示：{said.stderr}")
        # 点名 figure_pending 时 registration_step 路由到单图制作与复核（不重审全文）
        self.enterContext(mock.patch.object(routing, "design_gate", return_value=None))
        self.enterContext(mock.patch.object(routing, "registration_drift", return_value=[]))
        self.enterContext(mock.patch.object(routing, "basis_drift", return_value=[]))
        (self.fr / "AR" / "story-src" / "review").mkdir(parents=True, exist_ok=True)
        (self.fr / "AR" / "story-src" / "review" / "prepared.json").write_text("{}", encoding="utf-8")
        with mock.patch.object(routing, "_story_build_json", return_value={"result": "figure_pending", "detail": f"{fid}（no-svg）"}):
            reg_step = routing.registration_step(self.fr, contract, check_review=True)
        self.assertEqual("finish_reading", reg_step[0])
        self.assertIn("不重审全文", reg_step[1])
        self.put_svg()
        self.make_ready()
        self.ok("svg")
        self.ok("mermaid")
        with mock.patch.object(routing, "registration_step", return_value=None):
            step, action = routing.next_step(self.fr, contract)
        self.assertEqual("run_delivery_gate", step)
        self.assertNotIn("阅读提示", action, "增强完成后还挂着阅读提示")

    def test_an_outer_owner_switches_once_and_nested_calls_do_not_switch_again(self) -> None:
        """外层持有同一需求的视图时，嵌套的 story-build 与 story_flow 不再切入、也不恢复；没有外层的独立调用照常切入。"""
        self.ready()
        self.ok("svg")
        fid = self.fig_id()
        shown = self.story.read_bytes()
        env = {**os.environ, "STORY_VIEW_OWNER": os.path.realpath(self.fr).lower()}
        nested = [["node", str(BUILD), "check", "--feature", FEATURE, "--project-root", str(self.root)],
                  [sys.executable, str(FLOW), "status", "--feature", FEATURE, "--project-root", str(self.root)]]
        for argv in nested:
            with self.subTest(argv[1]):
                proc = subprocess.run(argv, capture_output=True, text=True, encoding="utf-8", errors="replace",
                                      timeout=180, env=env)
                self.assertEqual(shown, self.story.read_bytes(), f"{Path(argv[1]).name} 在外层持有时又切了一次")
                self.assertNotIn("已恢复", proc.stderr, "嵌套调用自己恢复了 SVG")
        self.ok("mermaid")
        self.edit("D[提示重试]", "D[提示稍后重试]")       # S07：正文 Mermaid 是唯一图义编辑面，只读 check 零写盘且不覆盖正文
        before_check = self.story.read_bytes()
        self.build("check")
        self.assertEqual(before_check, self.story.read_bytes(), "只读 check 改写了盘上 AR/story.md")
        self.assertIn("D[提示稍后重试]", self.text(), "只读 check 抹掉了正文 Mermaid 修改")
        self.assertFalse(self.shown(), "调用前已是 Mermaid，独立调用结束不应强行切到 SVG")
        self.ok("prepare")
        self.assertIn("D[提示稍后重试]", self.src(fid).read_text(encoding="utf-8"), "prepare 未将正文 Mermaid 同步到派生镜像 .mmd")
        self.ok("mermaid")
        self.assertIn("D[提示稍后重试]", self.text())

class TheReadingTodoNeverHidesAProblem(unittest.TestCase):
    def test_only_a_consistent_finish_is_done(self) -> None:
        sys.path.insert(0, str(CORE))
        from flow import routing  # noqa: PLC0415
        base = {"items": [], "next": None}
        self.assertIsNone(routing.reading_todo({**base, "applicable": False, "complete": True, "problems": []}))
        masked = routing.reading_todo({**base, "applicable": False, "complete": False, "problems": ["图块结构坏了"]})
        self.assertIn("图块结构坏了", masked, "不适用掩盖了坏结构")
        self.assertIn("自相矛盾", routing.reading_todo({**base, "applicable": True, "complete": True, "problems": ["图块坏了"]}))
        self.assertIn("读不出", routing.reading_todo({"complete": True}))


class TheSourceOwnsTheMeaning(FigureViewCase):
    """`AR/story.md` 正式 Mermaid 围栏是唯一图义编辑面，`.mmd` 是只读派生镜像：完好图块绝不被旧镜像覆盖，坏块才按 `--id` 从备份重建。"""

    def test_prepare_wraps_the_figure_writes_its_source_and_is_idempotent(self) -> None:
        self.ok("prepare")
        fid = self.fig_id()
        self.assertIn(f"\n\n<!-- story-figure:{fid}:begin -->\n\n```mermaid\n{FLOW_SRC}```\n\n<!-- story-figure:{fid}:end -->\n\n", self.text())
        self.assertEqual(FLOW_SRC, self.src(fid).read_text(encoding="utf-8"))
        before = self.story.read_bytes()
        self.ok("prepare")
        self.assertEqual(before, self.story.read_bytes(), "重跑 prepare 又改了 story")

    def test_a_story_mermaid_edit_syncs_mmd_and_stales_existing_svg(self) -> None:
        """S07 输入 A：直接修改 AR/story.md 里的正式 Mermaid 围栏后跑 prepare/mermaid，正文保留、.mmd 自动更新、旧 SVG 自动 stale。"""
        self.ready()
        fid = self.fig_id()
        self.assertEqual("ready", self.work()["items"][0]["state"])
        self.edit("D[提示重试]", "D[提示重试]\n  C -->|超时未知| E[查询状态]")
        proc = self.ok("prepare")
        self.assertIn("超时未知", self.text())
        self.assertIn("超时未知", self.src(fid).read_text(encoding="utf-8"))
        self.assertIn("已同步派生镜像", proc.stdout)
        self.assertEqual("stale", self.work()["items"][0]["state"], "更新 .mmd 后旧 SVG 未自动失效")
        self.assertIn("图后：回执超时由服务端重试。", self.text(), "块外正文被动了")

    def test_prepare_id_preserves_intact_story_mermaid_and_only_rebuilds_broken_block(self) -> None:
        """S27 R2：完好 Mermaid 图块调 prepare --id 保全正文并同步镜像，不被旧 .mmd 反盖；仅块结构损坏时从备份重建。"""
        self.ok("prepare")
        fid = self.fig_id()
        self.edit("提示重试", "改写正文节点")
        proc = self.ok("prepare", "--id", fid)
        self.assertIn("改写正文节点", self.text(), "prepare --id 拿旧镜像反盖了完好正文")
        self.assertIn("改写正文节点", self.src(fid).read_text(encoding="utf-8"), "完好图块未同步镜像")
        self.assertIn("图块完整", proc.stdout)
        # 块结构坏了时，prepare --id 仍从备份 .mmd 恢复
        self.edit(f"```\n\n<!-- story-figure:{fid}:end -->",
                  f"```\n夹带损坏正文\n<!-- story-figure:{fid}:end -->")
        rebuilt = self.ok("prepare", "--id", fid)
        self.assertIn("改写正文节点", self.text())
        self.assertNotIn("夹带损坏正文", self.text())
        self.assertIn("已从备份镜像", rebuilt.stdout)

    def test_mermaid_mode_preserves_story_mermaid_edit_and_syncs_mirror(self) -> None:
        self.ok("prepare")
        fid = self.fig_id()
        self.edit("等回执", "等短信")
        proc = self.ok("mermaid")
        self.assertIn("等短信", self.text(), "正文 Mermaid 改动被旧 .mmd 静默覆盖")
        self.assertIn("等短信", self.src(fid).read_text(encoding="utf-8"), "mermaid 模式未同步更新 .mmd 镜像")
        self.assertIn(f"{fid}：正文 Mermaid 与派生镜像", proc.stdout)

    def test_two_fences_with_prose_between_are_a_broken_block(self) -> None:
        self.ok("prepare")
        fid = self.fig_id()
        self.edit(f"```\n\n<!-- story-figure:{fid}:end -->",
                  f"```\n受理失败三次转人工。\n```mermaid\nflowchart TD\n  X --> Y\n```\n\n<!-- story-figure:{fid}:end -->")
        before = self.story.read_bytes()
        for mode in ("mermaid", "svg"):
            with self.subTest(mode=mode):
                proc = self.view(mode)
                self.assertNotEqual(0, proc.returncode, proc.stdout)
                self.assertIn(f"图块 {fid}", proc.stderr)
                self.assertEqual(before, self.story.read_bytes(), "结构坏的块被自动重铺，块里的正文没了")
        self.ok("prepare", "--id", fid)
        self.assertNotIn("X --> Y", self.text())

    def test_first_prepare_does_not_overwrite_a_different_source_at_the_same_id(self) -> None:
        import hashlib  # noqa: PLC0415
        fid = f"fig-{hashlib.sha256(FLOW_SRC.rstrip(chr(10)).encode('utf-8')).hexdigest()[:8]}"
        self.src(fid).parent.mkdir(parents=True, exist_ok=True)
        self.src(fid).write_text("flowchart TD\n  X --> Y\n", encoding="utf-8")
        before = self.story.read_bytes()
        proc = self.view("prepare")
        self.assertNotEqual(0, proc.returncode, proc.stdout)
        self.assertIn("不覆盖已有的源", proc.stderr)
        self.assertEqual(before, self.story.read_bytes())

    def test_broken_blocks_name_themselves_and_give_the_rebuild_entry(self) -> None:
        self.ok("prepare")
        fid = self.fig_id()
        good = self.text()
        variants = {
            "夹了正文": (good.replace(f"<!-- story-figure:{fid}:end -->", f"夹进来的一句。\n<!-- story-figure:{fid}:end -->"), f"图块 {fid}"),
            "孤立标记": (good + "\n<!-- story-figure:lonely:begin -->\n", "没有结束标记"),
        }
        for name, (text, needle) in variants.items():
            with self.subTest(name):
                self.story.write_text(text, encoding="utf-8")
                before = self.story.read_bytes()
                proc = self.view("mermaid")
                self.assertEqual(1, proc.returncode, proc.stdout)
                self.assertIn(needle, proc.stderr)
                self.assertIn("view --mode prepare --id", proc.stderr, "没给恢复入口")
                self.assertEqual(before, self.story.read_bytes())
        self.story.write_text(good, encoding="utf-8")
        self.src(fid).unlink()
        proc = self.view("mermaid")
        self.assertEqual(1, proc.returncode)
        self.assertIn(f"{fid}.mmd 不在", proc.stderr)


class TheStructureCheck(FigureViewCase):
    def check(self, text: str, fid: str = "fig-a") -> subprocess.CompletedProcess:
        path = self.put_svg(fid, text)
        return subprocess.run([sys.executable, str(CHECK), str(path), "--id", fid],
                              capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)

    def test_a_valid_view_passes_with_or_without_metadata(self) -> None:
        (self.fr / "AR" / "figures" / "fonts").mkdir(parents=True, exist_ok=True)
        (self.fr / "AR" / "figures" / "icon.png").write_bytes(b"PNG")
        (self.fr / "AR" / "figures" / "fonts" / "ui.woff2").write_bytes(b"WOFF")
        extra = ('<image href="icon.png"/><image href="data:image/png;base64,AA=="/>'
                 '<image xmlns:xlink="http://www.w3.org/1999/xlink" xlink:href="icon.png"/>'
                 '<style>@font-face{font-family:ui;src:url("fonts/ui.woff2")} .t{font-family:ui}</style>'
                 '<defs><linearGradient id="g"/></defs><rect fill="url(#g)" transform="translate(1 2)" width="5" height="5"/>')
        self.assertEqual(0, self.check(svg(extra)).returncode)
        self.assertEqual(0, self.check(svg("<metadata>依据：业务流程 › 提交与回执</metadata>")).returncode)

    def test_each_structural_fault_is_named(self) -> None:
        cases = {
            "<svg": "不是合法 XML",
            '<g xmlns="http://www.w3.org/2000/svg"/>': "不是 svg",
            '<notsvg viewBox="0 0 1 1"></notsvg>': "不是 svg",
            '<svg viewBox="0 0 1 1"></svg>': "缺 SVG 命名空间",
            svg().replace("0 0 400 200", "0 0 400"): "viewBox",
            svg().replace("0 0 400 200", "0 0 NaN Infinity"): "四个有限数",
            svg("<style>@font-face{src:url(missing.woff2)}</style>"): "引用「missing.woff2」读不到",
            svg("<style>@import 'theme.css';</style>"): "引用「theme.css」读不到",
            svg('<text style="fill:url(https://cdn.example/p.svg#p)">x</text>'): "不是本地相对路径",
            svg('<image href="C:/机器/图.png"/>'): "不是本地相对路径",
            svg('<image href="../../../外面.png"/>'): "逃出了 AR/",
            svg('<image href="没有.png"/>'): "读不到",
        }
        for text, needle in cases.items():
            with self.subTest(needle=needle):
                proc = self.check(text)
                self.assertEqual(1, proc.returncode, proc.stdout)
                self.assertIn(needle, proc.stdout)
        self.check(svg(), fid="fig-a")
        renamed = subprocess.run([sys.executable, str(CHECK), str(self.fr / "AR" / "figures" / "fig-a.svg"), "--id", "fig-b"],
                                 capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
        self.assertIn("与正式图 ID fig-b 不一致", renamed.stdout)


class TheCheckCommandRunsAsPrinted(unittest.TestCase):
    """审查任务末尾的核对命令照抄就能跑：入口按工程配置的扩展目录，工程与扩展路径带空格，从别的目录执行。"""

    def run_printed(self, project: Path, ext_dir: str | None) -> subprocess.CompletedProcess:
        fr = project / "doc" / "features" / FEATURE
        (fr / "AR" / "story-src").mkdir(parents=True)
        link_harness_yaml(project)
        if ext_dir:
            (project / "framework.config.json").write_text(json.dumps({"paths": {"extension_dir": ext_dir}}), encoding="utf-8")
        ext = project / (ext_dir or "doc/extensions")
        shutil.copytree(DEV_EXT_ROOT, ext, ignore=shutil.ignore_patterns("__pycache__"))
        (fr / "AR" / "story.md").write_text(STORY, encoding="utf-8")
        build = ext / "devops" / "base" / "skills" / "story" / "scripts" / "core" / "story-build.mjs"
        run = lambda *a: subprocess.run(["node", str(build), "view", *a, "--feature", FEATURE, "--project-root", str(project)],  # noqa: E731
                                        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
        self.assertEqual(0, run("--mode", "prepare").returncode)
        fid = next(fr.glob("AR/story-src/figures/*.mmd")).stem
        (fr / "AR" / "figures").mkdir(parents=True)
        (fr / "AR" / "figures" / f"{fid}.svg").write_text(svg(), encoding="utf-8")
        out = run("--mode", "review-request", "--id", fid)
        self.assertEqual(0, out.returncode, out.stderr)
        line = next(l for l in out.stdout.splitlines() if "review-check" in l)
        command = line[line.index("`") + 1:line.rindex("`")]
        self.assertIn(str(build), command)
        sys.path.insert(0, str(Path(__file__).parent))
        from test_adapt_ownership import run_in_shell  # noqa: PLC0415
        return run_in_shell(command, cwd=Path(tempfile.gettempdir()))

    def test_default_and_custom_extension_dirs_with_spaces(self) -> None:
        for name, ext_dir in (("work", None), ("带 空格 (副本)", "custom ext/extensions")):
            with self.subTest(ext_dir=ext_dir), tempfile.TemporaryDirectory() as tmp:
                done = self.run_printed(Path(tmp) / name, ext_dir)
                said = done.stdout + done.stderr
                self.assertNotIn("Cannot find module", said, said)
                self.assertEqual(1, done.returncode, said)
                self.assertIn("的增强 SVG 验收没有成立（no-report）", said, "核对命令没到达正确的入口")


class TheOneClickEntry(FigureViewCase):
    """AR 下的一键切换入口：合同登记的唯一文件名，只覆盖自己生成的同名文件，不依赖 cwd 与机器路径。"""

    NAME = "切换视图.cmd"

    def test_prepare_writes_it_once_and_keeps_a_users_file(self) -> None:
        self.ok("prepare")
        entry = self.fr / "AR" / self.NAME
        self.assertTrue(entry.is_file())
        body = entry.read_bytes()
        self.assertNotIn(str(self.root).encode("utf-8"), body, "入口里写死了机器路径")
        self.assertNotIn(FEATURE.encode("utf-8"), body, "入口里写死了需求名")
        self.ok("prepare")
        self.assertEqual(body, entry.read_bytes())
        entry.write_text("@echo off\nrem 我自己的脚本\n", encoding="utf-8")
        self.assertIn("不是本机制生成的", self.view("prepare").stdout)
        self.assertEqual("@echo off\nrem 我自己的脚本\n", entry.read_text(encoding="utf-8"))

    @unittest.skipUnless(sys.platform == "win32", "一键入口是 Windows 批处理")
    def test_double_click_from_any_cwd_in_a_path_with_spaces(self) -> None:
        import shutil  # noqa: PLC0415
        moved = Path(self._tmp.name) / "带 空格 (副本)" / "work"
        (moved / "doc").mkdir(parents=True)
        shutil.copytree(DEV_EXT_ROOT, moved / "doc" / "extensions")
        shutil.copytree(self.fr, moved / "doc" / "features" / FEATURE)
        link_harness_yaml(moved)
        build = moved / "doc/extensions/devops/base/skills/story/scripts/core/story-build.mjs"
        subprocess.run(["node", str(build), "view", "--mode", "prepare", "--feature", FEATURE, "--project-root", str(moved)],
                       capture_output=True, timeout=120)
        entry = moved / "doc" / "features" / FEATURE / "AR" / self.NAME
        proc = subprocess.run(["cmd", "/c", str(entry)], cwd=str(Path(self._tmp.name)), input="\n",
                              capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
        said = proc.stdout + proc.stderr
        self.assertIn("view] toggle", said, said[-800:])
        self.assertIn("显示增强 SVG 的 0 张", said)


class TheCoreArchiveEntry(FigureViewCase):
    """归档只有一个核心入口：交付门不过零系统调用；本地单与缺 token 不调；token 不出现在输出里。"""

    FEATURE_AR = "AR90009"

    def fake_adapter(self) -> Path:
        """站在合同登记的对接入口位置：被调用就留一个标记文件，回一份成功回执。"""
        adapter = self.root / "doc" / "extensions" / "adapters" / "scripts" / "story.js"
        adapter.parent.mkdir(parents=True, exist_ok=True)
        marker = self.root / "adapter-called"
        adapter.write_text(
            "require('fs').writeFileSync(" + json.dumps(str(marker)) + ", process.argv.slice(2).join(' '));"
            "process.stdout.write(JSON.stringify({mode:'archive',reqNo:process.argv[3],archived:true,verified:true,"
            "reviewArchived:true,success:true}));", encoding="utf-8")
        return marker

    def archive(self, feature: str, *extra: str) -> subprocess.CompletedProcess:
        return subprocess.run(["node", str(BUILD), "archive", "--feature", feature, "--project-root", str(self.root), *extra],
                              capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180)

    def test_a_local_requirement_and_a_missing_token_never_reach_the_system(self) -> None:
        marker = self.fake_adapter()
        proc = self.archive(FEATURE, "--mcp-token", "secret-123")
        self.assertEqual(1, proc.returncode)
        self.assertIn("本地需求", proc.stderr)
        ar = self.root / "doc" / "features" / self.FEATURE_AR / "AR"
        ar.mkdir(parents=True)
        (ar / "story.md").write_text(STORY.replace(FEATURE, self.FEATURE_AR), encoding="utf-8")
        proc = self.archive(self.FEATURE_AR)
        self.assertEqual(1, proc.returncode)
        self.assertIn("--mcp-token", proc.stderr)
        self.assertFalse(marker.exists())

    def test_a_failed_delivery_gate_makes_no_system_call(self) -> None:
        marker = self.fake_adapter()
        ar = self.root / "doc" / "features" / self.FEATURE_AR / "AR"
        ar.mkdir(parents=True)
        (ar / "story.md").write_text(STORY.replace(FEATURE, self.FEATURE_AR), encoding="utf-8")
        proc = self.archive(self.FEATURE_AR, "--mcp-token", "secret-123")
        self.assertEqual(1, proc.returncode)
        self.assertIn("交付门没过，没有调用需求系统", proc.stderr)
        self.assertFalse(marker.exists(), "交付门没过却调用了对接层")
        self.assertNotIn("secret-123", proc.stdout + proc.stderr)



class DerivedReadingEvidenceStaysOutOfUpdates(unittest.TestCase):
    """update 的镜像只收本扩展拥有的件，阅读图验收证据与一键入口不进；图源、正文与增强 SVG 照常进镜像。"""

    def test_only_the_launcher_and_reading_evidence_are_skipped(self) -> None:
        sys.path.insert(0, str(CORE))
        try:
            from flow import update  # noqa: PLC0415
        finally:
            sys.path.remove(str(CORE))
        with tempfile.TemporaryDirectory() as tmp:
            fr = Path(tmp)
            rels = ("AR/story-src/figures/fig-1.reading/report.json", "AR/story-src/figures/fig-1.reading/render.png",
                    "AR/切换视图.cmd", "AR/story.md", "AR/story-src/figures/fig-1.mmd", "AR/story-src/reading/report.json")
            for rel in rels:
                (fr / rel).parent.mkdir(parents=True, exist_ok=True)
                (fr / rel).write_bytes(b"x")
            owned = set(update._owned(fr))
        self.assertEqual({"AR/story.md", "AR/story-src/figures/fig-1.mmd"},
                         owned & set(rels), "镜像收件不对：阅读证据与一键入口不进，正文与图源要进")


class OneVerdictEverywhere(FigureViewCase):
    """同一份结构在各入口结论一致（产品状态、视图、正式命令、装置）；阶段闭环按工程配置的报告目录判。"""

    def device_reading(self) -> dict:
        """装置读阅读状态的那条路：把这个临时工程当仓库根，扩展按运行态位置挂进去。"""
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
        import run_case as rc  # noqa: PLC0415
        ext = self.root / "doc" / "extensions"
        if not ext.exists():
            import shutil  # noqa: PLC0415
            shutil.copytree(DEV_EXT_ROOT, ext, ignore=shutil.ignore_patterns("__pycache__"))
        from unittest import mock  # noqa: PLC0415
        with mock.patch.object(rc, "REPO_ROOT", self.root):
            return rc.reading_facts(self.fr)

    def test_a_broken_figure_block_is_refused_everywhere_and_nothing_is_written(self) -> None:
        self.ready()
        self.ok("svg")
        fid = self.fig_id()
        good = self.text()
        begin, end = f"<!-- story-figure:{fid}:begin -->", f"<!-- story-figure:{fid}:end -->"
        block = good[good.index(begin):good.index(end) + len(end)]
        variants = {
            "块体不是图": good.replace(block, f"{begin}\n这里被改成了普通文字\n{end}"),
            "重复 ID": good.replace(block, f"{block}\n\n{block}"),
            "孤立开始标记": good.replace(end, ""),
        }
        for name, text in variants.items():
            with self.subTest(name):
                self.story.write_text(text, encoding="utf-8")
                before = self.story.read_bytes()
                work = self.work()
                self.assertFalse(work["complete"], f"{name}：状态说阅读已完成")
                self.assertTrue(work["next"], f"{name}：没给下一动作")
                for mode in ("mermaid", "svg", "toggle"):
                    self.assertEqual(1, self.view(mode).returncode, f"{name}：view {mode} 没拒绝坏块")
                self.assertEqual(1, self.build("number").returncode, f"{name}：正式命令带着坏块照常执行")
                self.assertEqual(before, self.story.read_bytes(), f"{name}：坏块时写了 story")
                self.assertEqual("pending", self.device_reading()["state"], f"{name}：装置把坏块读成完成")
        self.story.write_text(good, encoding="utf-8")
        self.src(fid).unlink()
        work = self.work()
        self.assertFalse(work["complete"])
        self.assertIn(f"{fid}.mmd 不在", "；".join(work["problems"]))

    def test_a_story_without_figures_is_not_applicable_anywhere(self) -> None:
        self.story.write_text("# FIG90001 甲需求\n\n## 业务流程\n\n### 提交与回执\n\n没有图。\n", encoding="utf-8")
        work = self.work()
        self.assertEqual((False, True, None), (work["applicable"], work["complete"], work["next"]))
        got = self.device_reading()
        self.assertEqual("not_applicable", got["state"], got)


class S07SingleDiagramTruthAndZeroWriteTests(unittest.TestCase):
    """2.0.9 S07 §2.4 输入 A（正文改 Mermaid + project 同步 .mmd 并使旧 SVG stale）与输入 B（LF/CRLF 下 SVG 视图态跨端同 SHA-256 零写盘核验）。"""

    FIXTURE = Path(__file__).resolve().parents[2] / "test" / "fixtures" / "failure-modes" / "R01-verdict-echo" / "good"

    def setUp(self) -> None:
        from designed_fixture import designed_copy  # noqa: PLC0415
        import design_kit  # noqa: PLC0415
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name) / "work"
        self.feature = "REQ-DEMO"
        designed_copy(self.FIXTURE, self.feature, self.root)
        import shutil  # noqa: PLC0415
        for rel_cfg in ("skills/story/contracts/story-chapters.json", "rules/story-reader-rules.yaml"):
            dst = self.root / "doc" / "extensions" / "devops" / "base" / rel_cfg
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(DEV_EXT / "base" / rel_cfg, dst)
        self.fr = self.root / "doc" / "features" / self.feature
        self.story = self.fr / "AR" / "story.md"
        self.src_dir = self.fr / "AR" / "story-src"
        self._design_kit = design_kit

    def _build(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            ["node", str(BUILD), *args, "--feature", self.feature, "--project-root", str(self.root)],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120,
        )

    def _flow(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, str(FLOW), *args, "--feature", self.feature, "--project-root", str(self.root)],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120,
        )

    def _make_ready_svg(self, fid: str) -> None:
        svg_path = self.fr / "AR" / "figures" / f"{fid}.svg"
        svg_path.parent.mkdir(parents=True, exist_ok=True)
        svg_path.write_text(
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 240 120"><text x="10" y="50">{fid}</text></svg>\n',
            encoding="utf-8",
        )
        rr = self._build("view", "--mode", "review-request", "--id", fid)
        self.assertEqual(0, rr.returncode, rr.stdout + rr.stderr)
        req = json.loads((self.src_dir / "figures" / f"{fid}.reading" / "request.json").read_text(encoding="utf-8"))
        report = {
            "request_id": req["request_id"], "executor": "isolated-s07-reader",
            "checks": [
                {"id": "semantic_fidelity", "verdict": "PASS", "evidence": "与图源语义一致"},
                {"id": "reading_quality", "verdict": "PASS", "evidence": "分区清晰"},
            ],
            "blocking_findings": [], "advisories": [], "unreviewed": [],
        }
        (self.src_dir / "figures" / f"{fid}.reading" / "report.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    def _register_story(self) -> None:
        p1 = self._build("review", "--action", "prepare", "--reader", "task")
        self.assertEqual(0, p1.returncode, p1.stdout + p1.stderr)
        self._design_kit.write_review(self.root, self.feature, "pass")
        p2 = self._build("review", "--action", "prepare", "--reader", "task")
        self.assertEqual(0, p2.returncode, p2.stdout + p2.stderr)
        reg = self._flow("story")
        self.assertEqual(0, reg.returncode, reg.stdout + reg.stderr)

    def test_s07_input_a_story_mermaid_edit_and_project_updates_mmd_and_stales_svg(self) -> None:
        st0 = json.loads(self._build("view", "--mode", "status").stdout)
        fid = st0["figures"][0]["id"]
        self._make_ready_svg(fid)
        st_ready = json.loads(self._build("view", "--mode", "status").stdout)
        self.assertEqual("ready", st_ready["items"][0]["state"])

        # 直接在 AR/story.md 修改 Mermaid 围栏增加超时未知分支，然后跑 project
        text = self.story.read_text(encoding="utf-8")
        self.assertIn("B[等待回执]", text)
        self.story.write_text(text.replace("B --> C[展示受理单编号]", "B --> C[展示受理单编号]\nB -->|超时未知| D[保留待查询态]", 1), encoding="utf-8")
        proj = self._build("project")
        self.assertEqual(0, proj.returncode, proj.stdout + proj.stderr)
        self.assertIn("超时未知", self.story.read_text(encoding="utf-8"), "project 覆盖掉了正文新图")
        mmd = (self.src_dir / "figures" / f"{fid}.mmd").read_text(encoding="utf-8")
        self.assertIn("超时未知", mmd, "project 未同步更新派生镜像 .mmd")
        st_after = json.loads(self._build("view", "--mode", "status").stdout)
        self.assertEqual("stale", st_after["items"][0]["state"], "同步 .mmd 后旧 SVG 应自动变为 stale")

    def test_s07_input_b_lf_and_crlf_svg_view_zero_write_and_identical_sha256(self) -> None:
        import hashlib  # noqa: PLC0415
        sys.path.insert(0, str(CORE))
        try:
            from flow import state as flow_state  # noqa: PLC0415
        finally:
            sys.path.remove(str(CORE))
        st0 = json.loads(self._build("view", "--mode", "status").stdout)
        fid = st0["figures"][0]["id"]
        self._make_ready_svg(fid)

        # 挂一个真实施工单位 CU，供 unitSources 跨需求核对关联 Story 的 current 状态与 Mermaid 正文
        from test_knowledge_task import place_unit  # noqa: PLC0415
        fa_uri = (DEV_EXT / "base" / "hooks" / "shared" / "framework-access.mjs").resolve().as_uri()
        bp_ref = json.loads(subprocess.run(
            ["node", "--input-type=module", "-e",
             f"const fa = await import({json.dumps(fa_uri)});"
             f"process.stdout.write(JSON.stringify(fa.readBlueprint({json.dumps(str(self.root))}, {json.dumps(self.feature)}, 'draft').blueprint_ref));"],
            capture_output=True, text=True, encoding="utf-8", check=True,
        ).stdout)
        _, cu_feature = place_unit(self.root, self.feature, bp_ref)

        for label, eol in (("LF", "\n"), ("CRLF", "\r\n")):
            with self.subTest(eol=label):
                # 切回 Mermaid 并设置目标换行符，登记成文
                self.assertEqual(0, self._build("view", "--mode", "mermaid").returncode)
                raw = self.story.read_text(encoding="utf-8").replace("\r\n", "\n")
                self.story.write_bytes(raw.replace("\n", eol).encode("utf-8"))
                self._register_story()
                registered_sha = hashlib.sha256(self.story.read_bytes()).hexdigest()

                # 切到 SVG 阅读视图
                sw = self._build("view", "--mode", "svg")
                self.assertEqual(0, sw.returncode, sw.stdout + sw.stderr)
                svg_bytes = self.story.read_bytes()
                self.assertIn(f"![{fid}](figures/{fid}.svg)".encode("utf-8"), svg_bytes)
                mtime_before = self.story.stat().st_mtime_ns

                # 1) Python story_sha256 & registration_drift 与登记 SHA-256 逐位一致
                py_sha = flow_state.story_sha256(self.fr, self.story)
                self.assertEqual(registered_sha, py_sha, f"{label}: Python story_sha256 不一致")
                contract = json.loads((self.src_dir / "story-flow.json").read_text(encoding="utf-8"))
                self.assertEqual([], flow_state.registration_drift(self.fr, contract))

                # 2) Node canonicalStoryBytes & ledgerDigestProblems & unitSources（真实 CU）均零写盘且同 SHA-256 / current
                fv_uri = (CORE / "story" / "figure-view.mjs").resolve().as_uri()
                ctx_uri = (CORE / "story" / "context.mjs").resolve().as_uri()
                ds_uri = (CORE / "story" / "design-source.mjs").resolve().as_uri()
                script = (
                    f"import crypto from 'node:crypto';"
                    f"import {{ canonicalStoryBytes }} from {json.dumps(fv_uri)};"
                    f"import {{ ledgerDigestProblems, requirementContext }} from {json.dumps(ctx_uri)};"
                    f"import {{ unitSources }} from {json.dumps(ds_uri)};"
                    f"const c = canonicalStoryBytes({json.dumps(str(self.fr))});"
                    f"const sha = c.bytes ? crypto.createHash('sha256').update(c.bytes).digest('hex') : null;"
                    f"const ldp = ledgerDigestProblems(requirementContext({json.dumps(str(self.root))}, {json.dumps(str(self.fr))}));"
                    f"const u = unitSources({json.dumps(str(self.root))}, {json.dumps(cu_feature)});"
                    f"const storyDoc = u.documents.get('doc/features/{self.feature}/AR/story.md') ?? '';"
                    f"console.log(JSON.stringify({{ sha, problems: c.problems, ldp, states: u.stories.map(s => s.state), hasMermaid: storyDoc.includes('```mermaid'), hasSvg: storyDoc.includes('.svg') }}));"
                )
                node_p = subprocess.run(["node", "--input-type=module", "-e", script],
                                        capture_output=True, text=True, encoding="utf-8", check=True)
                node_out = json.loads(node_p.stdout)
                self.assertEqual(registered_sha, node_out["sha"], f"{label}: Node canonicalStoryBytes SHA-256 不一致")
                self.assertEqual([], node_out["problems"])
                self.assertEqual([], node_out["ldp"], f"{label}: ledgerDigestProblems 误报漂移")
                self.assertEqual(["current"], node_out["states"], f"{label}: unitSources 在 SVG 视图误判 stale")
                self.assertTrue(node_out["hasMermaid"], f"{label}: unitSources 送给下游 CU 的不是正式 Mermaid")
                self.assertFalse(node_out["hasSvg"], f"{label}: unitSources 泄露了本地 SVG 链接")

                # 3) 只读 CLI（story_flow.py status、story-build check、check --deliver、registration-check）全通且零写盘
                for proc in (
                    self._flow("status"),
                    self._build("check"),
                    self._build("check", "--deliver"),
                    self._build("registration-check"),
                ):
                    self.assertEqual(0, proc.returncode, (label, proc.stdout + proc.stderr))
                self.assertEqual(svg_bytes, self.story.read_bytes(), f"{label}: 只读命令改写了盘上 AR/story.md 字节")
                self.assertEqual(mtime_before, self.story.stat().st_mtime_ns, f"{label}: 只读命令改写了盘上 AR/story.md mtime")
                # 验证 status 返回不含漂移告警
                st_json = json.loads(self._flow("status").stdout)
                self.assertEqual("registered", st_json.get("state"), st_json)

    def test_s27_r2_svg_and_toggle_preserve_story_mermaid_edit_and_stale_old_svg(self) -> None:
        """S27 R2：已审 SVG 图的正文 Mermaid 被修改后，直接跑 view --mode svg 或 toggle 均先保全正文并同步 .mmd、
        旧 SVG 随源 stale 不覆盖正文；切回 mermaid 仍保留正文改动。"""
        import re  # noqa: PLC0415
        st0 = json.loads(self._build("view", "--mode", "status").stdout)
        fid = st0["figures"][0]["id"]
        self._make_ready_svg(fid)
        for mode in ("svg", "toggle"):
            with self.subTest(mode=mode):
                self.assertEqual(0, self._build("view", "--mode", "mermaid").returncode)
                self._make_ready_svg(fid)
                marker = f"新增节点_{mode}"
                raw = self.story.read_text(encoding="utf-8")
                m = re.search(rf"(<!-- story-figure:{re.escape(fid)}:begin -->\s*```mermaid\n[\s\S]*?)(\n```\s*<!-- story-figure:{re.escape(fid)}:end -->)", raw)
                self.assertIsNotNone(m, raw)
                edited = raw[:m.start()] + m.group(1) + f"\n  A --> Z[{marker}]" + m.group(2) + raw[m.end():]
                self.assertIn(marker, edited)
                self.story.write_text(edited, encoding="utf-8")
                proc = self._build("view", "--mode", mode)
                self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
                after = self.story.read_text(encoding="utf-8")
                self.assertIn(marker, after, f"{mode} 模式下正文 Mermaid 改动被旧 SVG 覆盖")
                self.assertNotIn(f"![{fid}](figures/{fid}.svg)", after, f"{mode} 模式不应展示已陈旧的旧 SVG")
                mmd_text = (self.src_dir / "figures" / f"{fid}.mmd").read_text(encoding="utf-8")
                self.assertIn(marker, mmd_text, f"{mode} 模式未同步更新派生镜像 .mmd")
                st = json.loads(self._build("view", "--mode", "status").stdout)
                self.assertEqual("stale", st["items"][0]["state"], f"{mode} 后旧 SVG 图审未随源失效")
                self.assertEqual(0, self._build("view", "--mode", "mermaid").returncode)
                self.assertIn(marker, self.story.read_text(encoding="utf-8"))

    def test_s27_r3_asymmetric_fence_lf_crlf_hash_parity_and_cross_chapter_coords(self) -> None:
        """S27 R3：① 四反引号开/五反引号关的合法样例围栏在 SVG 图之前，LF 与 CRLF 下 Python/Node 同 SHA-256 且零写盘；
        ② 跨章双图（第 4 章长图切 SVG 后第 5 章第二图）在 SVG 视图态下任务章名准确、review check 不误报 subject_stale、零写盘；
        ③ 仅有图审目录无 SVG 文件时任务不自相矛盾声称“已有 SVG”。"""
        import hashlib  # noqa: PLC0415
        sys.path.insert(0, str(CORE))
        try:
            from flow import state as flow_state  # noqa: PLC0415
        finally:
            sys.path.remove(str(CORE))
        long_mmd = "\n".join(["```mermaid", "flowchart TD"] + [f"  N{i}[步骤{i}] --> N{i + 1}[步骤{i + 1}]" for i in range(1, 21)] + ["```"])
        asym_fence = "````markdown\n示例围栏\n```mermaid\nflowchart TD\n  Z1 --> Z2\n```\n`````"
        raw = self.story.read_text(encoding="utf-8")
        raw = raw.replace("## 4. 业务方案\n", f"## 4. 业务方案\n\n{asym_fence}\n\n图前：第 4 章长图。\n\n{long_mmd}\n\n图后：第 4 章补充。\n", 1)
        self.story.write_text(raw, encoding="utf-8")
        self.assertEqual(0, self._build("project").returncode)
        st0 = json.loads(self._build("view", "--mode", "status").stdout)
        self.assertEqual(2, len(st0["figures"]), st0)
        fid1, fid2 = st0["figures"][0]["id"], st0["figures"][1]["id"]
        self._make_ready_svg(fid1)
        (self.src_dir / "figures" / f"{fid2}.reading").mkdir(parents=True, exist_ok=True)
        (self.src_dir / "figures" / f"{fid2}.reading" / "request.json").write_text("{}", encoding="utf-8")

        for label, eol in (("LF", "\n"), ("CRLF", "\r\n")):
            with self.subTest(eol=label):
                self.assertEqual(0, self._build("view", "--mode", "mermaid").returncode)
                txt = self.story.read_text(encoding="utf-8").replace("\r\n", "\n")
                self.story.write_bytes(txt.replace("\n", eol).encode("utf-8"))
                self._register_story()
                reg_sha = hashlib.sha256(self.story.read_bytes()).hexdigest()

                sw = self._build("view", "--mode", "svg", "--id", fid1)
                self.assertEqual(0, sw.returncode, sw.stdout + sw.stderr)
                svg_bytes = self.story.read_bytes()
                mtime_before = self.story.stat().st_mtime_ns
                self.assertIn(f"![{fid1}](figures/{fid1}.svg)".encode("utf-8"), svg_bytes)

                self.assertEqual(reg_sha, flow_state.story_sha256(self.fr, self.story), f"{label}: Python 围栏解析偏移")
                contract = json.loads((self.src_dir / "story-flow.json").read_text(encoding="utf-8"))
                self.assertEqual([], flow_state.registration_drift(self.fr, contract))

                rc_rev = self._build("review", "--action", "check")
                self.assertEqual(0, rc_rev.returncode, f"{label}: SVG 视图态 review check 误报: {rc_rev.stdout}{rc_rev.stderr}")
                self.assertNotIn("subject_stale", rc_rev.stdout + rc_rev.stderr)
                for proc in (self._flow("status"), self._build("check"), self._build("registration-check")):
                    self.assertEqual(0, proc.returncode, (label, proc.stdout + proc.stderr))
                self.assertEqual(svg_bytes, self.story.read_bytes(), f"{label}: 只读命令改写了磁盘字节")
                self.assertEqual(mtime_before, self.story.stat().st_mtime_ns, f"{label}: 只读命令改写了磁盘 mtime")

                task_text = (self.src_dir / "review" / "task.md").read_text(encoding="utf-8")
                self.assertIn(f"**{fid1}**（所在章「4. 业务方案」", task_text)
                self.assertIn(f"**{fid2}**（所在章「5. 业务流程」", task_text)
                self.assertNotIn(f"尚未生成 `AR/figures/{fid2}.svg`", task_text)
                self.assertNotIn(f"已有 `AR/figures/{fid2}.svg`", task_text)

    def test_s37_r1_fenced_pending_marker_and_r3_ch1_long_diagram_disk_coords(self) -> None:
        """S37 R1 & R3：① 仅在合法 Markdown 围栏内引用 `<!-- 待写 -->` 时 Python `status` 与 Node `check` 一致不误报未写章；
        ② 第 1 章含 18 连线长图时，分别从 Mermaid 与已审 SVG 视图调公开 `review --action prepare`，按返回物理行范围实际读取磁盘
        `AR/story.md` 均严格限于第 1 章（绝不跨读第 2/3/4 章），保持同一 material_key、后章图坐标、只读 check 零写盘及合法视图切换。"""
        import re  # noqa: PLC0415
        long_ch1_mmd = "\n".join(
            ["```mermaid", "flowchart TD"] + [f"  S{i}[节点{i}] --> S{i + 1}[节点{i + 1}]" for i in range(1, 19)] + ["```"]
        )
        fenced_pending = "```markdown\n<!-- 待写 -->\n<!-- 待写：示例章 -->\n```"
        raw = self.story.read_text(encoding="utf-8")
        m_ch1 = re.search(r"(?m)^## 1\. [^\n]+\n", raw)
        self.assertIsNotNone(m_ch1, raw[:300])
        ch1_heading = m_ch1.group(0).strip()
        raw = raw[: m_ch1.end()] + f"\n第 1 章总览如下。\n\n{long_ch1_mmd}\n\n{fenced_pending}\n" + raw[m_ch1.end() :]
        self.story.write_text(raw, encoding="utf-8")
        self.assertEqual(0, self._build("project").returncode)
        st0 = json.loads(self._build("view", "--mode", "status").stdout)
        self.assertEqual(2, len(st0["figures"]), st0)
        ch1_fid, ch5_fid = st0["figures"][0]["id"], st0["figures"][1]["id"]
        self._make_ready_svg(ch1_fid)

        # R1：正文围栏内含待写注释时，Python status 与 Node check 均不误判未写章
        sys.path.insert(0, str(CORE))
        try:
            from flow import routing as flow_routing  # noqa: PLC0415
        finally:
            sys.path.remove(str(CORE))
        self.assertEqual(0, flow_routing.pending_chapters(self.fr), "围栏内的待写注释不应计入 pending_chapters")
        self.assertNotEqual("story_chapters", flow_routing.story_stage_step(self.fr)[0])
        self.assertEqual(0, self._build("check").returncode)

        # R3：分别在 Mermaid 视图与已审 SVG 视图调公开 prepare，核返回行区间在当前磁盘文件内严格限于第 1 章
        seen_keys: list[str] = []
        ranges: dict[str, tuple[int, int]] = {}
        for mode in ("mermaid", "svg"):
            # 清空上一次 prepare 记录，让两种形态都走首次首读派审路径
            review_dir = self.src_dir / "review"
            if review_dir.exists():
                shutil.rmtree(review_dir)
            if mode == "svg":
                self.assertEqual(0, self._build("view", "--mode", "svg", "--id", ch1_fid).returncode)
            else:
                self.assertEqual(0, self._build("view", "--mode", "mermaid").returncode)
            prep = self._build("review", "--action", "prepare", "--reader", "task")
            self.assertEqual(0, prep.returncode, prep.stdout + prep.stderr)
            payload = json.loads(next(l for l in prep.stdout.splitlines() if l.lstrip().startswith("{")))
            seen_keys.append(payload["material_key"])
            m = re.search(r"第一章「[^」]+」第 (\d+)–(\d+) 行；第二至四章第 (\d+)–(\d+) 行", payload["dispatch_text"])
            self.assertIsNotNone(m, payload["dispatch_text"])
            start, end = int(m.group(1)), int(m.group(2))
            s2, e2 = int(m.group(3)), int(m.group(4))
            ranges[mode] = (start, end)
            disk_lines = self.story.read_text(encoding="utf-8").splitlines()
            if mode == "svg":
                self.assertIn(f"![{ch1_fid}](figures/{ch1_fid}.svg)", "\n".join(disk_lines))
            sliced = "\n".join(disk_lines[start - 1 : end])
            self.assertIn(ch1_heading, sliced)
            for leak in ("## 2.", "## 3.", "## 4."):
                self.assertNotIn(leak, sliced, f"{mode} 视图下首读物理行 {start}-{end} 越界泄漏了 {leak}：\n{sliced}")
            sliced24 = "\n".join(disk_lines[s2 - 1 : e2])
            self.assertIn("## 2.", sliced24)
            self.assertIn("## 4.", sliced24)
            self.assertNotIn("## 5.", sliced24, f"{mode} 视图下 §2–4 物理行 {s2}-{e2} 越界泄漏了 §5：\n{sliced24}")
            # 后章图定位保持准确（静态目录列出正式图 ID 与所在章及 Mermaid 源）
            task_text = (self.src_dir / "review" / "task.md").read_text(encoding="utf-8")
            self.assertIn(f"**{ch5_fid}**（所在章「5. 业务流程」", task_text)
            # 合法切换视图后，只读 review check 仍不报 input_invalid / subject_stale 且零写盘
            other = "mermaid" if mode == "svg" else "svg"
            sw = self._build("view", "--mode", other)
            self.assertEqual(0, sw.returncode, sw.stdout + sw.stderr)
            before_bytes = self.story.read_bytes()
            chk = self._build("review", "--action", "check")
            chk_out = json.loads(next(l for l in chk.stdout.splitlines() if l.lstrip().startswith("{")))
            self.assertEqual("report_missing", chk_out["result"], (mode, chk_out))
            self.assertEqual(before_bytes, self.story.read_bytes())
        self.assertEqual(seen_keys[0], seen_keys[1], "Mermaid 与 SVG 视图派审必须共享同一 material_key")
        self.assertLess(ranges["svg"][1], ranges["mermaid"][1], "SVG 视图下第 1 章物理终点行应显著短于 Mermaid 视图")

    def test_s03_nominated_figure_gate_creator_isolation_and_inplace_enablement(self) -> None:
        """2.0.9 S03：首审点名 enhance_figures 但未制图时进入 figure_pending 阻断登记且保持 Mermaid；制作者与图审 executor 同人被拒；
        隔离图审就绪后复用同一全文回件完成登记并自动原位启用该 SVG（正式登记仍按 Mermaid 哈希）；仅改 SVG 只重开单图审。"""
        import hashlib  # noqa: PLC0415
        st0 = json.loads(self._build("view", "--mode", "status").stdout)
        fid = st0["figures"][0]["id"]
        # 1) 全文审查通过但点名 fid 需要同图增强（此时尚未制图 no-svg）
        prep = self._build("review", "--action", "prepare", "--reader", "task")
        self.assertEqual(0, prep.returncode, prep.stdout + prep.stderr)
        p_out = json.loads(next(l for l in prep.stdout.splitlines() if l.lstrip().startswith("{")))
        rep = self.root / p_out["report_file"]
        rep.parent.mkdir(parents=True, exist_ok=True)
        rep.write_text(
            f"material_key: {p_out['material_key']}\nconclusion: warn\nenhance_figures: {fid}\n\n"
            "## 第一章首答\n\n业务变化与目标清楚。\n\n## 发现\n\n"
            f"- {fid} 因分支多排布较难一眼分清责任，点名做同图增强 SVG。\n",
            encoding="utf-8",
        )
        recv = self._build("review", "--action", "prepare", "--reader", "task")
        self.assertEqual(0, recv.returncode, recv.stdout + recv.stderr)
        chk1 = self._build("review", "--action", "check")
        self.assertEqual(1, chk1.returncode)
        c1 = json.loads(next(l for l in chk1.stdout.splitlines() if l.lstrip().startswith("{")))
        self.assertEqual("figure_pending", c1["result"], c1)
        self.assertEqual([fid], c1["enhance_figures"])
        # 阻断登记且保持 Mermaid 可读
        reg_fail = self._flow("story")
        self.assertEqual(1, reg_fail.returncode)
        self.assertIn("figure_pending", reg_fail.stderr)
        self.assertNotIn(f"![{fid}](figures/{fid}.svg)", self.story.read_text(encoding="utf-8"))

        # 2) 按点名做 SVG，发起带 --creator 的验收请求；缺失报告停在 no-report/figure_pending，同制作者/同会话回件被拒
        svg_path = self.fr / "AR" / "figures" / f"{fid}.svg"
        svg_path.parent.mkdir(parents=True, exist_ok=True)
        svg_path.write_text(svg(), encoding="utf-8")
        req_proc = self._build("view", "--mode", "review-request", "--id", fid, "--creator", "Creator-Session-1")
        self.assertEqual(0, req_proc.returncode, req_proc.stdout + req_proc.stderr)
        self.assertIn("与制作者隔离", req_proc.stdout)
        req_file = self.src_dir / "figures" / f"{fid}.reading" / "request.json"
        req = json.loads(req_file.read_text(encoding="utf-8"))
        self.assertEqual("Creator-Session-1", req.get("creator"))
        # 无独立图审（no-report）显式停在待验，保持 figure_pending
        chk_no_rep = json.loads(next(l for l in self._build("review", "--action", "check").stdout.splitlines() if l.lstrip().startswith("{")))
        self.assertEqual("figure_pending", chk_no_rep["result"])
        # 同制作者（大小写不敏感）签收被拒
        rep_fig_file = self.src_dir / "figures" / f"{fid}.reading" / "report.json"
        same_rep = {
            "request_id": req["request_id"], "executor": "creator-session-1",
            "checks": [{"id": c, "verdict": "PASS", "evidence": f"核过 {c}"} for c in req["checks"]],
            "blocking_findings": [], "advisories": [], "unreviewed": [],
        }
        rep_fig_file.write_text(json.dumps(same_rep, ensure_ascii=False), encoding="utf-8")
        rc_same = self._build("view", "--mode", "review-check", "--id", fid)
        self.assertEqual(1, rc_same.returncode)
        self.assertIn("隔离", rc_same.stderr)

        # 3) 独立图审 executor 签收通过 → prepare 复用同一全文回件，story_flow.py story 登记成功并自动原位启用点名 SVG，交付门通过
        iso_rep = {**same_rep, "executor": "Subagent-FigReviewer-2"}
        rep_fig_file.write_text(json.dumps(iso_rep, ensure_ascii=False), encoding="utf-8")
        self.assertEqual(0, self._build("view", "--mode", "review-check", "--id", fid).returncode)
        prep_reuse = self._build("review", "--action", "prepare", "--reader", "task")
        self.assertEqual(0, prep_reuse.returncode, prep_reuse.stdout + prep_reuse.stderr)
        reuse_out = json.loads(next(l for l in prep_reuse.stdout.splitlines() if l.lstrip().startswith("{")))
        self.assertTrue(reuse_out["reused"], "单图就绪后应直接复用同一份全文审查回件")
        canon_before = hashlib.sha256(self.story.read_bytes()).hexdigest()
        reg_ok = self._flow("story")
        self.assertEqual(0, reg_ok.returncode, reg_ok.stdout + reg_ok.stderr)
        self.assertIn(f"![{fid}](figures/{fid}.svg)", self.story.read_text(encoding="utf-8"), "登记后未自动原位启用点名的就绪 SVG")
        flow_saved = json.loads((self.src_dir / "story-flow.json").read_text(encoding="utf-8"))
        self.assertEqual(canon_before, flow_saved["story_basis"]["files"]["AR/story.md"], "登记指纹未按正式 Mermaid 计算")
        self.assertEqual(0, self._build("check", "--deliver").returncode)

        # 4) 仅重改 SVG 文件本身：单图变为 stale（仅重开单图审），正文 material_key 与全文 reuse 不失效
        svg_path.write_text(svg("<text x='10' y='40'>排布重做</text>"), encoding="utf-8")
        chk_stale = json.loads(next(l for l in self._build("review", "--action", "check").stdout.splitlines() if l.lstrip().startswith("{")))
        self.assertEqual("figure_pending", chk_stale["result"])
        prep_after_svg = json.loads(next(l for l in self._build("review", "--action", "prepare", "--reader", "task").stdout.splitlines() if l.lstrip().startswith("{")))
        self.assertTrue(prep_after_svg["reused"], "仅重做 SVG 不应作废全文审查结论")
