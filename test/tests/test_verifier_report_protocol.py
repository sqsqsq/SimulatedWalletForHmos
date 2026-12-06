"""交付门拦不拦得住、读者审查的任务送不送得到。

## 审查、登记与交付门

审查用 Story 专属报告：准备时定稿、算材料键，审查者的回复原样存下，按报告合同只读核对后归类。
登记只读核对，审查结果可消费才写新依据，失败保留旧依据；`check --deliver` 核的是**登记过、审过的那一份**，
登记之后蓝图、输入、知识或被审文件变了就拦下；通过之后给出一次交付选择（本地单没有送审）。

## 送达与任务定义

判据没进审查者的任务清单，或者任务里没有一条问「材料登记的每张图用了没有」，
审查那一步就没有对象。这两道也在这一份里锚住。
"""
import json
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from ext_workspace import link_framework, link_harness_yaml, DEV_EXT, DEV_EXT_ROOT
from designed_fixture import designed_copy
import design_kit
import shared_state

REPO = Path(__file__).resolve().parents[2]
STORY_BUILD = DEV_EXT / "base" / "skills/story/scripts/core/story-build.mjs"
CONTRACT = DEV_EXT / "base" / "skills/story/contracts/story-chapters.json"
ACCESS = DEV_EXT / "base" / "hooks/shared/framework-access.mjs"
FEATURE = "RT90001"
#: 主执行者核过、本次准备给出的独立读者情况：有可用读者，或没有可用读者及其原因
READER_TASK = ("--reader", "task")
READER_NONE = ("--reader", "unavailable", "--reader-reason",
               "夹具宿主没有能只读材料、写本次报告并返回完成回复的隔离读者")


def with_reader(args: tuple, reader: tuple = READER_TASK) -> tuple:
    """story-build 参数：review --action prepare 没给读者情况时按 `reader` 补上。"""
    return (*args, *reader) if args[:3] == ("review", "--action", "prepare") and "--reader" not in args else args
#: 导入用的图：明确选定一张现有图片，它的字节进共享前态的键
PICTURE = REPO / "test/fixtures/real-run/AR90006/assets/ux/auto-topup-manage-page.b3fad248696b67a1.png"
#: 这张图按内容身份导入后的名字后缀
PICTURE_ID = "b3fad248696b67a1"

STORY_MD = """# 甲需求（SMPFEAT）

## 背景

用户现在拿不到凭据。
"""

class TheStoryIsReviewedRegisteredAndDeliveredCase(unittest.TestCase):
    """一条真实的正常链：定稿并准备审查 → 审查者回复 → 按报告合同核对 → 登记 → 交付门。

    审查者是夹具（按 Story 报告合同写回复），只验证协议接得上；真实的独立执行与业务效果在 CLI 里核。
    默认有可用的独立读者（`--reader task`，没给时由 `run_node` 补上）。
    """

    FIXTURE = REPO / "test" / "fixtures" / "failure-modes" / "R01-verdict-echo" / "good"

    FLOW = DEV_EXT / "base" / "skills/story/scripts/core/story_flow.py"
    reader = READER_TASK

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name) / "work"
        designed_copy(self.FIXTURE, "REQ-DEMO", self.root)
        design_kit.install_review_mechanism(self.root, DEV_EXT)
        self.assertFalse((self.root / "doc" / "features" / "REQ-DEMO" / "spec").exists(), "2.0 的需求目录没有 Spec 产物")
        self.flow_path = self.root / "doc" / "features" / "REQ-DEMO" / "AR" / "story-src" / "story-flow.json"
        self.story = self.flow_path.parent.parent / "story.md"

    def run_node(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run(["node", str(STORY_BUILD), *with_reader(args, self.reader), "--feature", "REQ-DEMO",
                               "--project-root", str(self.root)],
                              capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=240)

    def check(self, *extra: str) -> subprocess.CompletedProcess:
        return self.run_node("check", *extra)

    def review(self, action: str) -> subprocess.CompletedProcess:
        return self.run_node("review", "--action", action)

    def result(self) -> dict:
        out = self.review("check")
        return json.loads([l for l in out.stdout.splitlines() if l.startswith("{")][-1])

    def register(self) -> subprocess.CompletedProcess:
        return subprocess.run(["python", str(self.FLOW), "story", "--feature", "REQ-DEMO", "--project-root", str(self.root)],
                              capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300)

    def prepare(self) -> dict:
        out = self.review("prepare")
        self.assertEqual(0, out.returncode, out.stdout + out.stderr)
        return json.loads([line for line in out.stdout.splitlines() if line.startswith("{")][-1])

    def replied(self, kind: str = "pass", mutate=None) -> Path:
        """准备、审查者原样回复（还没接收）。`mutate` 改的是审查者给出的回复本身：造合同反例用。返回回复原件。"""
        prepared = self.review("prepare")
        self.assertEqual(0, prepared.returncode, prepared.stdout + prepared.stderr)
        reply = design_kit.write_review(self.root, "REQ-DEMO", kind)
        if mutate:
            reply.write_text(mutate(reply.read_text(encoding="utf-8")), encoding="utf-8")
        return reply

    def reviewed(self, kind: str = "pass", mutate=None) -> Path:
        """正常一轮：准备、审查者原样回复、主执行者重跑 prepare 接收。返回回复原件。"""
        reply = self.replied(kind, mutate)
        self.receive()
        return reply

    def answer(self, kind: str = "pass") -> Path:
        """审查者按当前派审载体回复，主执行者接收。"""
        reply = design_kit.write_review(self.root, "REQ-DEMO", kind)
        self.receive()
        return reply

    def context_text(self) -> str:
        """前轮上下文：首读之后读，没有就是空串。"""
        f = self.flow_path.parent / "review" / "context.md"
        return f.read_text(encoding="utf-8") if f.exists() else ""

    def fresh(self) -> None:
        """回到没准备过的审查状态：准备记录、载体与报告目录都清掉。"""
        for name in ("prepared.json", "dispatch.md", "context.md"):
            (self.flow_path.parent / "review" / name).unlink(missing_ok=True)
        shutil.rmtree(self.root / "doc" / "reports", ignore_errors=True)

    def replies(self, cases: dict) -> None:
        """报告合同的局部变体（标签 → 回复种类、改法、应得结果）：真实准备一次，记下准备之后的审查现场；
        每个变体回到这份现场、只换审查者的回复再核结果：合合同的回复先接收才读出结论，信不过的回复不接收也直接判出，回复原件不被改。"""
        self.prepare()
        roots = (self.flow_path.parent / "review", self.root / "doc" / "reports")
        scene = {f: f.read_bytes() for r in roots if r.is_dir() for f in r.rglob("*") if f.is_file()}
        for label, (kind, mutate, want) in cases.items():
            with self.subTest(case=label):
                for f in [f for r in roots if r.is_dir() for f in r.rglob("*") if f.is_file() and f not in scene]:
                    f.unlink()
                for f, data in scene.items():
                    f.write_bytes(data)
                reply = design_kit.write_review(self.root, "REQ-DEMO", kind)
                reply.write_text(mutate(reply.read_text(encoding="utf-8")), encoding="utf-8")
                kept = reply.read_bytes()
                if want in ("pass", "warn"):
                    self.receive()
                got = self.result()
                self.assertEqual(want, got["result"], got)
                self.assertEqual(kept, reply.read_bytes(), "接收或核对改了回复原件")

    def receive(self) -> None:
        """回复落盘后重跑 prepare 接收它（记下原样字节的摘要）。"""
        out = self.review("prepare")
        self.assertEqual(0, out.returncode, out.stdout + out.stderr)

    def flow(self) -> dict:
        return json.loads(self.flow_path.read_text(encoding="utf-8"))

    def prepared(self) -> dict:
        return json.loads((self.flow_path.parent / "review" / "prepared.json").read_text(encoding="utf-8"))

    def tree(self) -> dict:
        return {p.relative_to(self.root).as_posix(): p.read_bytes()
                for p in (self.root / "doc").rglob("*") if p.is_file()}

    def restored(self, kind: str) -> tuple[Path, dict, dict]:
        """材料 A 有了回复 → 改成 B 并准备 → 恢复 A 的原始字节再准备。返回 A 的回复、第二次准备 A 的输出、check 的结果。"""
        original = self.reviewed(kind)
        a = self.story.read_bytes()
        self.story.write_bytes(a + "\n改成 B 的一句。\n".encode("utf-8"))
        self.assertEqual(0, self.review("prepare").returncode)
        self.story.write_bytes(a)
        out = self.review("prepare")
        self.assertEqual(0, out.returncode, out.stdout + out.stderr)
        prepared = json.loads([line for line in out.stdout.splitlines() if line.startswith("{")][-1])
        return original, prepared, self.result()

    def blueprint_path(self) -> str:
        task = (self.flow_path.parent / "review" / "task.md").read_text(encoding="utf-8")
        return next(part for part in task.split("`") if part.endswith("component-blueprint.yaml"))

    def host(self, reviewer: bool) -> None:
        """之后的准备按哪种读者情况给参数：有可用的独立读者，或没有（带实际原因）。"""
        self.reader = READER_TASK if reviewer else READER_NONE


class TheStoryIsReviewedRegisteredAndDelivered(TheStoryIsReviewedRegisteredAndDeliveredCase):
    def test_an_unregistered_story_is_not_delivered(self) -> None:
        """未登记与各类不能登记反例（未准备/缺回复、坏格式、blocker、审查后改稿过期）共一条快速拒绝链。"""
        out = self.check("--deliver")
        self.assertNotEqual(0, out.returncode)
        self.assertIn("还没登记成文", out.stdout + out.stderr)

        # 缺回复：准备前与准备后均为 report_missing，不能登记
        self.assertEqual("report_missing", self.result()["result"], "没准备也没回复却给了结果")
        self.assertEqual(0, self.review("prepare").returncode)
        self.assertEqual("report_missing", self.result()["result"])
        self.assertNotEqual(0, self.register().returncode)

        # 回复格式不合合同：判 report_invalid，原回复字节不变，不能登记
        original = self.replied("pass", lambda _t: "看过了，整体还行。\n")
        kept = original.read_bytes()
        result = self.result()
        self.assertEqual("report_invalid", result["result"], result)
        self.assertEqual(kept, original.read_bytes(), "归类改了审查者的原回复")
        self.assertNotEqual(0, self.register().returncode)

        # 阻断发现（block）：判 fail，停在 gathering，不能登记
        self.reviewed("block")
        self.assertEqual("fail", self.result()["result"])
        refused = self.register()
        self.assertNotEqual(0, refused.returncode)
        self.assertIn("fail", refused.stdout)
        self.assertEqual("gathering", self.flow()["status"])

        # 通过后再改 Story 正文：判 subject_stale，不能登记也不交付
        self.reviewed("pass")
        self.story.write_text(self.story.read_text(encoding="utf-8") + "\n", encoding="utf-8")
        self.assertEqual("subject_stale", self.result()["result"])
        self.assertNotEqual(0, self.register().returncode)
        self.assertNotEqual(0, self.check("--deliver").returncode)


class TheStoryNormalChainTests(TheStoryIsReviewedRegisteredAndDeliveredCase):
    def test_the_normal_chain_reviews_registers_and_delivers(self) -> None:
        """任务列出 Story 与对照材料；审查通过之后登记，交付门放行并按授权问交付选择。"""
        original = self.reviewed("pass")
        kept = original.read_bytes()
        task = (self.flow_path.parent / "review" / "task.md").read_text(encoding="utf-8")
        for need in ("doc/features/REQ-DEMO/AR/story.md",
                     "doc/extensions/devops/base/rules/story-reader-rules.yaml"):
            self.assertIn(f"`{need}`", task)
        self.assertIn("`doc/features/REQ-DEMO/.backups/local/RR/prd-直接-v1.md` —— 设计采用的阅读稿", task, "设计采用的材料版本没进审查对象")
        self.assertIn("component-blueprint.yaml", task, "蓝图没进审查对象")
        self.assertNotIn(self.prepared()["material_key"], task, "任务里嵌了由它自己算出的材料键")
        self.assertEqual("pass", self.result()["result"])
        registered = self.register()
        self.assertEqual(0, registered.returncode, registered.stdout + registered.stderr)
        self.assertEqual("story_written", self.flow()["status"])
        self.assertIn("AR/story.md", self.flow()["story_basis"]["files"])
        out = self.check("--deliver")
        text = out.stdout + out.stderr
        self.assertEqual(0, out.returncode, text)
        for choice in ("完整设计交接", "实现方案", "完整实现", "暂不推进"):
            self.assertIn(choice, text)
        self.assertIn("--prepare-scope --completion-target request --requested-phases spec,plan --requested-results spec.md --requested-results plan.md --requirement-file doc/features/REQ-DEMO/AR/story.md", text)
        self.assertEqual(kept, original.read_bytes(), "核对、登记或交付门改了审查者的原回复")
        again = json.loads([l for l in self.register().stdout.splitlines() if l.startswith("{")][-1])
        self.assertFalse(again["registered"], "同一份对象重复登记换了身份")
        self.assertNotIn("交付门", self.check().stdout + self.check().stderr, "普通 check 去判了交付门")


class TheStoryIsReviewedRegisteredAndDeliveredPart2(TheStoryIsReviewedRegisteredAndDeliveredCase):
    def test_advisories_on_markdown_are_delivered_with_the_story(self) -> None:
        """读者判 warn：登记并带建议交付，交付说明指向原样报告，建议由主执行者按原报告如实说明，不在这里重抄一份。"""
        report = self.reviewed("advice").relative_to(self.root).as_posix()
        result = self.result()
        self.assertEqual("warn", result["result"], result)
        self.assertEqual(0, self.register().returncode)
        out = self.check("--deliver")
        self.assertEqual(0, out.returncode, out.stdout + out.stderr)
        self.assertIn(f"非阻断建议在原样报告 {report} 里", out.stdout)


class TheStoryIsReviewedRegisteredAndDeliveredPart3(TheStoryIsReviewedRegisteredAndDeliveredCase):
    def test_a_failed_registration_keeps_the_old_basis(self) -> None:
        """重新登记没过：旧依据原样留着，派生为待同步，不交付。"""
        self.reviewed("pass")
        self.assertEqual(0, self.register().returncode)
        before = self.flow()["story_basis"]
        self.story.write_text(self.story.read_text(encoding="utf-8") + "\n", encoding="utf-8")
        self.reviewed("block")
        self.assertNotEqual(0, self.register().returncode)
        self.assertEqual(("story_written", before), (self.flow()["status"], self.flow()["story_basis"]))
        self.assertNotEqual(0, self.check("--deliver").returncode)


class TheStoryIsReviewedRegisteredAndDeliveredPart4(TheStoryIsReviewedRegisteredAndDeliveredCase):
    def test_a_late_design_change_returns_to_the_delivery_gate_through_review_and_registration(self) -> None:
        """同一已登记基线：改设计支撑记录、改蓝图内容不换版、改蓝图节点目标态、改蓝图 revision 各自按实际变化类阻断交付门；
        按新蓝图同步复核并重新登记后，交付门按新依据通过。"""
        rel = f"{design_kit.features_dir(self.root)}/REQ-DEMO/blueprint/local-design.md"
        record = self.root / rel
        orig_record = "# 刷新职责\n\n返回首页时由本部件刷新余额。\n"
        record.write_text(orig_record, encoding="utf-8")
        canonical = (self.root / design_kit.features_dir(self.root) / design_kit.blueprint_of(self.root, "REQ-DEMO")
                     / "blueprint" / "component-blueprint.yaml")
        projection = canonical.with_name("component-blueprint.review.md")
        node = re.search(r"\n( *)- node_id: wallet-balance\n(?:\1  .*\n)*?(\1  provenance:.*\n(?:\1    .*\n)*)",
                         canonical.read_text(encoding="utf-8"))
        self.assertIsNotNone(node, "夹具变了：找不到 wallet-balance 节点的 provenance")
        pad = node.group(1) + "  "
        whole = node.group(0)[1:]
        design_kit.change_blueprint(self.root, "REQ-DEMO", design_kit.ACCESS, whole,
                                    whole[:-len(node.group(2))] + f"{pad}provenance:\n{pad}  source_kind: component_design\n{pad}  source_ref: {rel}#刷新职责\n"
                                    f"{pad}  observed_at: 2026-10-30T10:00:00+08:00\n{pad}  evidence_strength: observed\n"
                                    f"{pad}  extraction_method: local-design\n")
        self.reviewed("pass")
        registered = self.register()
        self.assertEqual(0, registered.returncode, registered.stdout + registered.stderr)
        self.assertEqual(0, self.check("--deliver").returncode)

        revision = self.blueprint_revision()
        bp_bytes = canonical.read_bytes()
        proj_bytes = projection.read_bytes()

        # 1) 改动蓝图引用的设计记录：拦下并提示回设计负责方同步，不误说「恢复原件」
        record.write_text("# 刷新职责\n\n返回首页与下拉时由本部件刷新余额。\n", encoding="utf-8")
        rec_out = self.check("--deliver")
        rec_text = rec_out.stdout + rec_out.stderr
        self.assertNotEqual(0, rec_out.returncode)
        self.assertIn("登记之后设计采用的来源或必读人答变了", rec_text)
        self.assertNotIn("恢复原件", rec_text, "合法修订的设计记录被当成不可改的材料")
        record.write_text(orig_record, encoding="utf-8")

        # 2) 只改蓝图内容不换 revision：分别改上报内容与节点 target_state，每次恢复已登记快照后单独验证均阻断交付
        design_kit.change_blueprint(self.root, "REQ-DEMO", design_kit.ACCESS, "本需求没有任何上报动作", "本需求只在提交时上报一次")
        content_out = self.check("--deliver")
        self.assertNotEqual(0, content_out.returncode)
        self.assertIn(f"登记之后蓝图内容变了（版本仍是 r{revision}，内容摘要 ", content_out.stdout + content_out.stderr)

        canonical.write_bytes(bp_bytes)
        projection.write_bytes(proj_bytes)
        restored_out = self.check("--deliver")
        self.assertEqual(0, restored_out.returncode, restored_out.stdout + restored_out.stderr)

        design_kit.change_blueprint(self.root, "REQ-DEMO", design_kit.ACCESS, "target_state: refresh trigger",
                                    "target_state: refresh trigger and badge")
        target_out = self.check("--deliver")
        self.assertNotEqual(0, target_out.returncode, "蓝图节点目标态变了却仍放行交付")
        self.assertIn(f"登记之后蓝图内容变了（版本仍是 r{revision}，内容摘要 ", target_out.stdout + target_out.stderr)

        # 恢复已登记快照后 3) 换蓝图 revision：明确报换版并给出复核重登三步，照做后通过
        canonical.write_bytes(bp_bytes)
        projection.write_bytes(proj_bytes)
        design_kit.change_blueprint(self.root, "REQ-DEMO", design_kit.ACCESS,
                                    f"\nrevision: {revision}\n", f"\nrevision: {revision + 1}\n")
        out = self.check("--deliver")
        text = out.stdout + out.stderr
        self.assertNotEqual(0, out.returncode)
        self.assertIn(f"登记之后蓝图换了版本（登记时 r{revision}，现在 r{revision + 1}）", text)
        for step in ("同步 Story 里受影响的章节", "交独立读者按当前正式全文复核（同父会话优先续接原读者）", "`story_flow.py story` 重新登记"):
            self.assertIn(step, text)
        self.reviewed("pass")
        self.assertEqual(0, self.register().returncode)
        self.assertEqual(revision + 1, self.flow()["story_basis"]["blueprint_ref"]["revision"])
        again = self.check("--deliver")
        self.assertEqual(0, again.returncode, again.stdout + again.stderr)

    def blueprint_revision(self) -> int:
        """需求关联的蓝图现在的 revision。"""
        blueprint = design_kit.blueprint_of(self.root, "REQ-DEMO")
        text = (self.root / design_kit.features_dir(self.root) / blueprint / "blueprint"
                / "component-blueprint.yaml").read_text(encoding="utf-8")
        return int(re.search(r"^revision: (\d+)$", text, re.M).group(1))


class TheDispatchCarriesTheReviewIdentity(TheStoryIsReviewedRegisteredAndDeliveredCase):
    """派审载体：prepare 把完整材料键、任务与回复位置写进 dispatch.md，返修与复审的上下文也在里面；check 核它与准备记录一致。"""

    def dispatch_file(self) -> Path:
        return self.flow_path.parent / "review" / "dispatch.md"

    def test_the_dispatch_carries_the_full_identity_and_is_checked(self) -> None:
        out = self.prepare()
        text = self.dispatch_file().read_text(encoding="utf-8")
        self.assertEqual(text, out["dispatch_text"])
        for needle in (out["material_key"], out["task"], out["report_file"], "## 分段首读与全篇首次审查", "单次全量写盘",
                       "第 2 章概念判别", "第 3 章范围归属", "第 4 章方案取舍", "读不出的地方"):
            self.assertIn(needle, text)
        self.assertEqual(64, len(out["material_key"]))
        self.dispatch_file().write_text(text.replace(out["material_key"], out["material_key"][:16]), encoding="utf-8")
        self.assertEqual("input_invalid", self.result()["result"], "改过的派审载体没被认出来")
        self.dispatch_file().unlink()
        self.assertEqual("input_invalid", self.result()["result"], "缺派审载体没被认出来")
        again = self.prepare()
        self.assertEqual(out["report_file"], again["report_file"], "同一份材料再准备，空回复位置又递增了")
        self.assertEqual("report_missing", self.result()["result"])

        # 接收过的原回复被改：结果是证据错误，不读它的结论、不可登记；恢复原样后照常可消费
        passing = self.answer("pass")
        kept = passing.read_bytes()
        passing.write_bytes(kept.replace(b"conclusion: pass", b"conclusion: warn"))
        got = self.result()
        self.assertEqual("report_invalid", got["result"])
        self.assertIn("接收之后被改过", got["detail"])
        self.assertNotEqual(0, self.register().returncode, "改过的原回复被登记了")
        passing.write_bytes(kept)
        self.assertEqual("pass", self.result()["result"], "原件恢复之后正常审查结果反而不可消费")


class AWrittenStoryKeepsFixedChaptersAndNumberingThroughRegistration(TheStoryIsReviewedRegisteredAndDeliveredCase):
    """登记后再改单章（第 6 章、第 8 章及小节）会失号：交付门与登记前核按定稿字面编号拦住；
    重新 prepare（补号并定稿）→ 独立审查 → 再登记全部恢复，且审查任务书带入阅读质量判法。"""

    FEATURES = ("## 功能说明\n\n### 入口与操作\n\n提交动作带原请求身份，界面按云侧回执显示受理状态。\n")
    ACCEPTANCE = ("## 验收\n\n### 核心验收\n\n| 编号 | 验收点 | 可观察的通过条件 |\n|---|---|---|\n"
                  "| AC-01 | 提交后看到回执 | 云侧回执到达后界面显示受理单编号 |\n")

    def tag_chapters(self) -> None:
        """夹具成稿早于章锚：按现行 skeleton 的写法，在每章标题前补上它的章锚（章 ID 按合同固定十章）。"""
        ids = [c["id"] for c in json.loads((DEV_EXT / "base" / "skills/story/contracts/story-chapters.json").read_text(encoding="utf-8"))["chapters"]]
        lines, out, k = self.story.read_text(encoding="utf-8").split("\n"), [], 0
        for line in lines:
            if line.startswith("## "):
                out.append(f"<!-- story-build:chapter {ids[k]} -->")
                k += 1
            out.append(line)
        self.story.write_text("\n".join(out), encoding="utf-8")

    def test_post_registration_chapter_edits_require_renumbering_and_rereview(self) -> None:
        self.tag_chapters()
        self.reviewed("pass")
        first = self.register()
        self.assertEqual(0, first.returncode, first.stdout + first.stderr)

        # 登记后直接改 AR/story.md 第 6 章和第 8 章（不带编号的标题与小节），两章标题与小节立即失号
        story_text = self.story.read_text(encoding="utf-8")
        for title, body in (("功能说明", self.FEATURES), ("验收", self.ACCEPTANCE)):
            m = re.search(rf"(?m)^## (?:\d+\.\s*)?{re.escape(title)}\n.*?(?=\n<!-- story-build:chapter |\n## |\Z)",
                          story_text, re.S)
            self.assertIsNotNone(m, f"未找到章节 {title}")
            story_text = story_text[:m.start()] + f"{body.strip()}\n" + story_text[m.end():]
        self.story.write_text(story_text, encoding="utf-8")
        chk = self.run_node("check", "--draft")
        self.assertEqual(0, chk.returncode, chk.stdout + chk.stderr)

        # 登记前核（registration-check）与交付门（check --deliver）都应拦住未编号的 6/8 章及小节
        reg_check = self.run_node("registration-check")
        self.assertEqual(1, reg_check.returncode, reg_check.stdout + reg_check.stderr)
        reg_payload = json.loads(reg_check.stdout)
        self.assertFalse(reg_payload["ok"])
        check_detail = reg_payload["steps"][0]["detail"]
        self.assertIn("定稿标题字面编号", check_detail)
        self.assertIn("6. 功能说明", check_detail)
        self.assertIn("6.1 入口与操作", check_detail)
        self.assertIn("8. 验收", check_detail)
        self.assertIn("8.1 核心验收", check_detail)

        deliver = self.run_node("check", "--deliver")
        self.assertEqual(1, deliver.returncode, deliver.stdout + deliver.stderr)
        self.assertIn("定稿标题字面编号", deliver.stdout + deliver.stderr)

        # 走 prepare 重新定稿补号并验证标题编号落地
        self.prepare()
        story = self.story.read_text(encoding="utf-8")
        self.assertIn("## 6. 功能说明", story)
        self.assertIn("### 6.1 入口与操作", story)
        self.assertIn("## 8. 验收", story)
        self.assertIn("### 8.1 核心验收", story)

        # 完成独立审查后再登记与交付门均通过
        self.reviewed("pass")
        again = self.register()
        self.assertEqual(0, again.returncode, again.stdout + again.stderr)
        deliver_ok = self.run_node("check", "--deliver")
        self.assertEqual(0, deliver_ok.returncode, deliver_ok.stdout + deliver_ok.stderr)


class TheWholeSourceSetIsReviewed(TheStoryIsReviewedRegisteredAndDeliveredCase):
    """完整核源：设计未见引用的阅读稿、登记不用的图与会议纠偏留痕也在独立审查的对象里——任务列它、读者可以回查它；
    冻结采用版本仍是设计权威，同字节的当前文件是它的别名，换了内容的当前文件另列对照；二进制原件只核在场与来源摘要。"""

    IMPORT = DEV_EXT / "base" / "skills/story/scripts/core/import_sources.py"
    FEATURE = "doc/features/REQ-DEMO"
    CORRECTIONS = f"{FEATURE}/AR/story-src/meetings/续期会/v1/corrections.json"

    def put(self, files: dict[str, tuple[bytes, str]]) -> None:
        """经真实导入命令导成材料版本并登记本轮。"""
        inbox = self.root / self.FEATURE / "inbox"
        classify = {}
        for rel, (body, cls) in files.items():
            (inbox / rel).parent.mkdir(parents=True, exist_ok=True)
            (inbox / rel).write_bytes(body)
            classify[rel] = cls
        (inbox / ".classify.json").write_text(json.dumps(classify, ensure_ascii=False), encoding="utf-8")
        self.run_py(self.IMPORT)
        self.run_py(self.FLOW, "round")

    def latest(self, key: str) -> str:
        index = json.loads((self.flow_path.parent / "materials.json").read_text(encoding="utf-8"))
        return next(s for s in index["sources"] if s["source_id"] == f"local:{key}")["versions"][-1]["original"]["path"]

    def origin(self, key: str) -> tuple[str, str]:
        """材料表那一行该写的 (原件, 阅读稿)：原件在收件箱原处，阅读稿是它所在的当前阅读稿。"""
        index = json.loads((self.flow_path.parent / "materials.json").read_text(encoding="utf-8"))
        o = next(o for o in index["origins"] if o["source_id"] == f"local:{key}")
        return o["path"], o["readable_paths"][0]

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        target = Path(self._tmp.name) / "work"
        prepared_copy("whole-source", "base", self.build, target)
        self.root = target   # 前态在这个用例里建时，build 临时指向了构建目录
        self.flow_path = self.root / "doc" / "features" / "REQ-DEMO" / "AR" / "story-src" / "story-flow.json"
        self.story = self.flow_path.parent.parent / "story.md"
        self.sr_original, self.sr_rel = self.origin("SR/design.md")
        sr_original = self.sr_original
        self.SR = f"{self.FEATURE}/{self.sr_rel}"
        self.IMAGE = f"{self.FEATURE}/{self.latest('old.png')}"
        self.SR_ROW = (f"| 系统设计 [design.md](../{self.sr_rel}) | [design.md](../{sr_original}) "
                       "| 续期按月的提法与产品需求冲突，未采用：以产品需求的按年为准。 |")

    def build(self, base: Path) -> None:
        """完整核源的前态：设计准备之后经真实导入命令补一份没采用的系统设计与一张登记不用的图，作者在材料表写明，
        另放一次会议的原文、纠偏与阅读件。"""
        self.root = base
        designed_copy(self.FIXTURE, "REQ-DEMO", base)
        design_kit.install_review_mechanism(base, DEV_EXT)
        self.flow_path = base / "doc" / "features" / "REQ-DEMO" / "AR" / "story-src" / "story-flow.json"
        self.story = self.flow_path.parent.parent / "story.md"
        self.put({"SR/design.md": ("# 系统设计\n\n续期改为按月扣费，与产品需求的按年不同。\n".encode("utf-8"), "SR"),
                  "old.png": (PICTURE.read_bytes(), "UX")})
        sr_original, sr_rel = self.origin("SR/design.md")
        image = f"{self.FEATURE}/{self.latest('old.png')}"
        self.run_py(self.IMPORT, "--caption-image", image, "--unused", "旧版签约页，本需求不改签约页")
        # 作者在材料表里写明没采用的那份与原因：材料表按 origins 核覆盖
        row = (f"| 系统设计 [design.md](../{sr_rel}) | [design.md](../{sr_original}) "
               "| 续期按月的提法与产品需求冲突，未采用：以产品需求的按年为准。 |")
        anchor = "| 开发需求 [design.md](design.md) |"
        self.story.write_text(self.story.read_text(encoding="utf-8").replace(anchor, row + "\n" + anchor), encoding="utf-8")
        meeting = self.flow_path.parent / "meetings" / "续期会" / "v1"
        meeting.mkdir(parents=True)
        (meeting / "raw.md").write_text("主持人：续期按年。\n", encoding="utf-8")
        (meeting / "corrections.json").write_text(json.dumps({"corrections": [{"line": 1, "note": "按年无误"}]}, ensure_ascii=False),
                                                  encoding="utf-8")
        (meeting / "evidence.md").write_text("续期按年。\n", encoding="utf-8")

    def run_py(self, script: Path, *args: str) -> None:
        out = subprocess.run(["python", str(script), *args, "--feature", "REQ-DEMO", "--project-root", str(self.root)],
                             capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300)
        self.assertEqual(0, out.returncode, out.stdout + out.stderr)

    def task_text(self) -> str:
        return (self.root / self.prepare()["task"]).read_text(encoding="utf-8")

    def test_the_task_lists_what_the_author_left_out(self) -> None:
        # 1) 初态任务：未采用设计、未用图、人答原件、会议纠偏、已采用 v1 阅读稿；本地需求不报缺 SR
        task = self.task_text()
        for rel in (self.SR, self.IMAGE, self.CORRECTIONS):
            self.assertIn(f"`{rel}`", task)
        sr_line = next(l for l in task.splitlines() if f"`{self.SR}`" in l)
        self.assertIn("（按问题回查）", sr_line)
        self.assertIn("AR/story-src/answers/", task, "必读人答没进独立审查的核源集合")
        self.assertIn("旧版签约页，本需求不改签约页", task)
        prd = ".backups/local/RR/prd-直接-v1.md"
        prd_line = next(l for l in task.splitlines() if f"`{self.FEATURE}/{prd}`" in l)
        self.assertNotIn("（按问题回查）", prd_line)
        self.assertNotIn("读不到系统设计（SR）", task, "本地单没有系统设计是正常的")

        # 2) 产品需求取得 v2 后与已采用的 v1 并存，且同图不同字节落点分别核读
        current = self.root / self.FEATURE / "RR" / "prd.md"
        current.write_bytes(current.read_bytes() + "\n新版补了一句。\n".encode("utf-8"))
        self.put({})

        manifest = self.flow_path.parent / "materials.json"
        data = json.loads(manifest.read_text(encoding="utf-8"))
        image = next(m for m in data["materials"] if "image" in str(m.get("kind")) and any("/old." in p for p in m["paths"]))
        folder = Path(self.IMAGE).parent.relative_to(self.FEATURE).as_posix()
        original = self.root / self.IMAGE
        (original.parent / "old-copy.png").write_bytes(original.read_bytes())
        (original.parent / "old-edited.png").write_bytes(original.read_bytes() + b"x")
        image["paths"] += [f"{folder}/old-copy.png", f"{folder}/old-edited.png"]
        manifest.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

        task2 = self.task_text()
        copy_rel, edited_rel = f"{self.FEATURE}/{folder}/old-copy.png", f"{self.FEATURE}/{folder}/old-edited.png"
        self.assertIn(f"`{copy_rel}` —— ", task2)
        self.assertIn(f"（与 `{self.IMAGE}` 同一内容）", task2.split(f"`{copy_rel}`", 1)[1].split("\n", 1)[0])
        edited = task2.split(f"`{edited_rel}`", 1)[1].split("\n", 1)[0]
        self.assertIn("内容不同，单独核读", edited)
        self.assertNotIn("同一内容", edited)
        new = "RR/prd.md"
        new_line = next(l for l in task2.splitlines() if f"`{self.FEATURE}/{new}`" in l)
        prd_line2 = next(l for l in task2.splitlines() if f"`{self.FEATURE}/{prd}`" in l)
        self.assertIn("（按问题回查）", new_line)
        self.assertNotIn("（按问题回查）", prd_line2)

        # 4) 未采用新版或未采用系统设计字节变化均使旧报告失效（subject_stale）
        self.reviewed("pass")
        self.assertEqual("pass", self.result()["result"])
        current.write_bytes(current.read_bytes() + "\n新版再改了一句。\n".encode("utf-8"))
        self.put({})
        self.assertEqual("subject_stale", self.result()["result"])
        self.reviewed("pass")
        self.assertEqual("pass", self.result()["result"])
        self.put({"SR/design.md": ("# 系统设计\n\n续期改为按季。\n".encode("utf-8"), "SR")})
        self.assertEqual("subject_stale", self.result()["result"])


class TheReaderAnswersAndTheLatestReplyIsKept(TheStoryIsReviewedRegisteredAndDeliveredCase):
    """准备记录只记当前请求与最近一次可消费的回复：不合格回复不成为依据，最近 fail 在新结论前保持，不回找历史 PASS；
    读者情况由 --reader 给出，已有结论正是当前对象时换了读者情况也直接复用。"""

    def test_the_latest_fail_holds_until_a_new_consumable_reply(self) -> None:
        # 1) 不合格回复不成为依据：作者随后改稿，新载体仍按首读交出且不记 last_received
        bad = self.replied("pass", lambda t: t.replace("conclusion: pass\n", "")).relative_to(self.root).as_posix()
        self.assertEqual("report_invalid", self.result()["result"])
        self.story.write_text(self.story.read_text(encoding="utf-8") + "\n作者改的一句。\n", encoding="utf-8")
        prep = self.prepare()
        self.assertNotIn("last_received", self.prepared())
        self.assertNotIn(bad, prep["dispatch_text"], "改稿之后不合格的旧回复成了复核依据")
        self.assertNotIn("## 复核", prep["dispatch_text"])
        self.assertEqual("report_missing", self.result()["result"])
        self.answer("pass")
        self.assertEqual("pass", self.result()["result"])

        # 2) 最近阻断（fail）受信且准备记录只留当前请求与最近可消费回复（拒绝旧版 review_contexts 格式）
        self.story.write_text(self.story.read_text(encoding="utf-8") + "\n进入阻断复核。\n", encoding="utf-8")
        first = self.reviewed("block")
        self.assertEqual("fail", self.result()["result"])
        self.prepare()
        record = self.prepared()
        allowed = {"material_key", "project_root", "report_dir", "report_file", "reader_mode", "reused", "prior_report", "invalid_report", "prior_problem",
                   "disclosure", "last_received", "chapter_one_range", "chapters_2_4_range", "formal_figure_ids"}
        self.assertLessEqual(set(record), allowed, set(record) - allowed)
        self.assertEqual({"material_key", "report_file", "report_sha256"}, set(record["last_received"]))
        old = self.flow_path.parent / "review" / "prepared.json"
        kept_record = old.read_bytes()
        old.write_text(json.dumps({**record, "review_contexts": {}}, ensure_ascii=False), encoding="utf-8")
        legacy = self.result()
        self.assertEqual("input_invalid", legacy["result"])
        self.assertIn("旧版审查格式", legacy["detail"])
        old.write_bytes(kept_record)

        # 3) 改稿重审期间已知 fail 保持、不合格补正不洗掉已知 fail 且保留前次有效 fail 与无效尝试双原件；取得新的可消费 pass 另起一份并保留旧回复
        self.story.write_text(self.story.read_text(encoding="utf-8") + "\n按发现补的一句。\n", encoding="utf-8")
        prep_rereview = self.prepare()
        got = self.result()
        self.assertEqual("fail", got["result"], got)
        self.assertIn("已知必修未复核", got["detail"])
        bad_attempt = self.replied("pass", lambda t: t.replace("conclusion: pass", "conclusion: 通过")).relative_to(self.root).as_posix()
        self.assertEqual("report_invalid", self.result()["result"])
        prep_repair = self.prepare()
        prep_rec = self.prepared()
        self.assertEqual("fail", self.result()["result"], "不合格的补正把已知 fail 洗掉了")
        first_rel = first.relative_to(self.root).as_posix()
        self.assertEqual(first_rel, prep_rec["last_received"]["report_file"])
        self.assertEqual(first_rel, prep_rec.get("prior_report"))
        self.assertEqual(bad_attempt, prep_rec.get("invalid_report"))
        self.assertIn(first_rel, prep_repair["dispatch_text"])
        self.assertIn(bad_attempt, prep_repair["dispatch_text"])
        self.assertRegex(prep_repair["dispatch_text"], r"第一章「[^」]+」第 \d+–\d+ 行；第二至四章第 \d+–\d+ 行")
        second = self.answer("pass")
        self.assertNotEqual(first, second, "不通过之后重新派审没有另起一份")
        self.assertTrue(first.is_file(), "旧回复没保留")
        self.assertEqual("pass", self.result()["result"])

        # 4) 已有可消费 pass 时宿主后续没了可用读者，仍直接复用而不改写正文加未审披露
        story = self.story.read_bytes()
        self.host(reviewer=False)
        out = self.prepare()
        self.assertTrue(out["reused"])
        self.assertEqual(story, self.story.read_bytes(), "已有结论还被改写成未审")
        self.assertEqual("pass", self.result()["result"])

        # 5) 不改 Story 材料直接 A→A 复审：block 后原样重派取得 pass，另起新报告文件且保留旧 block 报告
        self.host(reviewer=True)
        self.story.write_text(self.story.read_text(encoding="utf-8") + "\n同材复审对照。\n", encoding="utf-8")
        same_block = self.reviewed("block")
        same_key = self.prepared()["material_key"]
        self.assertEqual("fail", self.result()["result"])
        same_pass = self.reviewed("pass")
        self.assertEqual(same_key, self.prepared()["material_key"], "对照用例意外改变了 material_key")
        self.assertNotEqual(same_block, same_pass, "不改材料直接复审没有另起新报告文件")
        self.assertTrue(same_block.is_file(), "同材料复审后旧 block 报告没保留")
        self.assertTrue(same_pass.is_file())
        self.assertEqual("pass", self.result()["result"])


class TheReaderFactsAndRecencyRuleTests(TheStoryIsReviewedRegisteredAndDeliveredCase):
    """拆类均衡 loadscope：回找历史 PASS 禁令与 --reader 能力约束核验。"""

    def test_no_older_pass_is_searched_after_a_newer_reply(self) -> None:
        """A 通过 → B 也有了回复 → 改回 A：最近一次可消费的是 B 的回复，A 的旧 PASS 不被翻出来复用。"""
        self.reviewed("pass")
        a = self.story.read_bytes()
        self.story.write_bytes(a + "\nB 的一句。\n".encode("utf-8"))
        self.reviewed("pass")
        self.story.write_bytes(a)
        out = self.prepare()
        self.assertFalse(out["reused"], "改回 A 时翻出了更早的 PASS")
        self.assertEqual("report_missing", self.result()["result"])

    def test_preparing_needs_the_reader_fact(self) -> None:
        """缺 --reader 或非法取值时报错并零写盘；unavailable 缺 --reader-reason 同样拦截。"""
        before = self.tree()
        for args in (("review", "--action", "prepare"),
                     ("review", "--action", "prepare", "--reader", "maybe"),
                     ("review", "--action", "prepare", "--reader", "unavailable")):
            with self.subTest(args=args):
                out = subprocess.run(["node", str(STORY_BUILD), *args, "--feature", "REQ-DEMO", "--project-root", str(self.root)],
                                     capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=240)
                self.assertNotEqual(0, out.returncode)
                self.assertIn("--reader", out.stderr)
                if "unavailable" not in args:
                    self.assertIn("--reader-reason", out.stderr)
                self.assertEqual(before, self.tree(), "读者情况没给全就写了盘")


class TheDesignReferenceIsTheNativeProjection(TheStoryIsReviewedRegisteredAndDeliveredCase):
    """设计参考是同根蓝图的原生评审投影：审查任务把它列作只读对照，待审的只有 Story；本地不另存副本，
    蓝图换版后旧登记不再交付。"""

    def projection(self) -> Path:
        return self.root / "doc" / "features" / design_kit.blueprint_of(self.root, "REQ-DEMO") / "blueprint" / "component-blueprint.review.md"

    def test_business_sources_are_read_and_technical_references_are_looked_up(self) -> None:
        """审查对象仍是完整库存：业务入口、当前蓝图与评审投影均列作必读对照，知识按问题回查，激活清单只核在场；
        后读任务给蓝图的知识判断作定位，适用与不适用都在；只读投影不回写交付层副本。"""
        self.assertEqual(0, self.review("prepare").returncode)
        self.assertFalse((self.story.parent / "design-review.md").exists(), "准备又在交付层复制了一份设计")
        task = (self.flow_path.parent / "review" / "task.md").read_text(encoding="utf-8")
        objects, sources_all = task.split("待审（结论针对它们）：", 1)[1].split("只读对照（据以判断，不在这次改）：", 1)
        self.assertEqual(["AR/story.md"],
                         sorted(line.split("`")[1].split("REQ-DEMO/", 1)[1] for line in objects.splitlines() if line.startswith("- `")))
        sources = sources_all.split("\n### ", 1)[0]
        lines = [line for line in sources.splitlines() if line.startswith("- `")]
        blueprint = design_kit.blueprint_of(self.root, "REQ-DEMO")

        def marked(needle: str) -> list[str]:
            hits = [line for line in lines if needle in line]
            self.assertTrue(hits, f"材料表里没有「{needle}」")
            return hits

        for needle in ("蓝图的原生评审投影", f"{blueprint}/blueprint/component-blueprint.yaml"):
            self.assertTrue(all(not line.endswith("（按问题回查）") and not line.endswith("（核在场与来源摘要，不必通读）")
                                for line in marked(needle)), f"「{needle}」仍被标成了全文件按问题回查")
        self.assertTrue(all(line.endswith("（按问题回查）") for line in marked("激活知识 devops/knowledge/")),
                        "激活知识 devops/knowledge/ 没标按问题回查")
        self.assertTrue(all(line.endswith("（核在场与来源摘要，不必通读）") for line in marked("知识激活清单")))
        for needle in ("—— 设计采用的阅读稿", "—— 审查判据"):
            self.assertFalse(any("按问题回查" in line or "不必通读" in line for line in marked(needle)), f"业务入口「{needle}」被降成了回查")
        located = task.split("### 蓝图里的知识判断（定位用，待核）", 1)[1].split("\n### ", 1)[0]
        self.assertIn("→ applied：本需求新增提交入口", located)
        self.assertIn("→ not_applicable：本需求没有任何上报动作", located)


    def reading(self) -> str:
        """现在这份材料的审查任务里「怎么读」一节。"""
        module = DEV_EXT / "base" / "hooks/shared/reader-review-task.mjs"
        r = subprocess.run(
            ["node", "--input-type=module", "-e",
             "const m = await import(process.argv[1]); process.stdout.write(m.readerReviewTask(process.argv[2], 'REQ-DEMO'));",
             module.resolve().as_uri(), str(self.root)],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
        self.assertEqual(0, r.returncode, r.stderr[:600])
        return r.stdout.split("### 怎么读", 1)[1].split("\n### ", 1)[0]


class _UnreviewedHostCase(TheStoryIsReviewedRegisteredAndDeliveredCase):
    def setUp(self) -> None:
        super().setUp()
        self.host(reviewer=False)


class AHostWithoutAReviewerDisclosesUnreviewed(_UnreviewedHostCase):
    """本次准备没有可用的独立读者（`--reader unavailable` 带实际原因）：未审披露写进 Story 交付章与 Review 题头，结果 unreviewed，
    可以登记与交付，不问人要授权、流程契约里没有授权记录。已知必修未复核不按未审放行；之后有了读者，重新准备撤掉披露。"""

    def test_unreviewed_is_disclosed_in_both_documents_without_asking(self) -> None:
        prepared = self.review("prepare")
        self.assertEqual(0, prepared.returncode, prepared.stdout + prepared.stderr)
        dispatch = (self.flow_path.parent / "review" / "dispatch.md").read_text(encoding="utf-8")
        self.assertNotIn(self.prepared()["report_file"], dispatch)
        self.assertEqual("unreviewed", self.result()["result"])
        story = self.story.read_text(encoding="utf-8")
        chapter = story.split("## 9.", 1)[1].split("\n## ", 1)[0]
        self.assertIn("story-build:begin 审查状态", chapter, "Story 交付章没有审查状态区")
        self.assertIn("夹具宿主没有能只读材料、写本次报告并返回完成回复的隔离读者", chapter, "未审披露没写实际原因")
        before = self.tree()
        self.assertEqual(0, self.review("prepare").returncode)
        self.assertEqual(before, self.tree(), "同样的输入重跑准备改了字节")
        self.assertEqual(0, self.register().returncode)
        out = self.check("--deliver")
        self.assertEqual(0, out.returncode, out.stdout + out.stderr)
        self.assertIn("夹具宿主没有能只读材料、写本次报告并返回完成回复的隔离读者", out.stdout)
        self.assertNotIn("review_waiver", self.flow())
        retired = subprocess.run(["python", str(self.FLOW), "unreviewed", "--feature", "REQ-DEMO", "--project-root", str(self.root)],
                                 capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
        self.assertNotEqual(0, retired.returncode, "免审授权命令还在")
        # CRLF 换行 Story 同样只披露一次、重跑准备字节不变
        self.story.write_bytes(self.story.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))
        self.assertEqual(0, self.review("prepare").returncode)
        crlf_bytes = self.story.read_bytes()
        self.assertEqual(1, crlf_bytes.decode("utf-8").count("本版未经独立审查"))
        self.assertEqual(0, self.review("prepare").returncode)
        self.assertEqual(crlf_bytes, self.story.read_bytes(), "重跑准备改了 CRLF Story 的字节")


def prepared_copy(name: str, variant: str, build, target: Path) -> None:
    """一组用例共同的前态（还没准备独审、没登记报告）：同一业务输入只真实生产一次，各用例拿私有副本，副本重接 Framework。
    前态由当前生产者产生，键是输入内容（夹具、开发源与造状态的脚本、构造前态的本文件、导入的图、被测 Framework）
    与变体名，不剥导入时刻、不手补状态。"""
    key = shared_state.digest(REPO / "test" / "fixtures" / "failure-modes" / "R01-verdict-echo" / "good",
                              *shared_state.COMMON, Path(__file__), PICTURE, shared_state.framework_version(), name, variant)
    shared_state.copy_tree(shared_state.shared_tree(name, key, build), target)
    link_framework(target)


def import_fixture(fixture: Path, files: dict[str, tuple[bytes, str]]) -> None:
    """在夹具副本上经真实导入命令导成材料版本（需求 REQ-DEMO）。"""
    inbox = fixture / "doc" / "features" / "REQ-DEMO" / "inbox"
    classify = {}
    for rel, (body, cls) in files.items():
        (inbox / rel).parent.mkdir(parents=True, exist_ok=True)
        (inbox / rel).write_bytes(body)
        classify[rel] = cls
    (inbox / ".classify.json").write_text(json.dumps(classify, ensure_ascii=False), encoding="utf-8")
    proc = subprocess.run(["python", str(DEV_EXT / "base" / "skills/story/scripts/core/import_sources.py"), "--feature", "REQ-DEMO",
                           "--project-root", str(fixture)], capture_output=True, text=True, encoding="utf-8",
                          errors="replace", timeout=120)
    assert proc.returncode == 0, proc.stdout + proc.stderr


class TheVisualRulingIsTheNativeRouting(unittest.TestCase):
    """冻结输入里有图时，看图能力与保真路由由独立 Story 审查在准备与核对时调原生纯函数算，不读预置的裁定文件。

    夹具宿主是 generic（看不了图、OCR 就绪）：需求没写强保真时原生路由 semantic_layout / best_effort、不延期，
    图面未核是能力缺口，文本审完最高判 WARN；需求写了强保真时 strictness=hard，图没核就是没审完。
    """

    FLOW = DEV_EXT / "base" / "skills/story/scripts/core/story_flow.py"
    IMPORT = DEV_EXT / "base" / "skills/story/scripts/core/import_sources.py"
    IMAGE = f"assets/ux/home.{PICTURE_ID}.png"

    def make(self, hard: bool = False) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name) / "work"
        prepared_copy("visual-ruling", "hard" if hard else "normal", lambda base: self.build(base, hard), self.root)

    def build(self, base: Path, hard: bool) -> None:
        """有图的前态：真实导入图（强保真再导一版产品需求、Story 改引新版）、设计准备、登记这张图不用的理由。"""
        with tempfile.TemporaryDirectory() as tmp:
            fixture = Path(tmp) / "fixture"
            shutil.copytree(REPO / "test" / "fixtures" / "failure-modes" / "R01-verdict-echo" / "good", fixture)
            feature = fixture / "doc" / "features" / "REQ-DEMO"
            files = {"home.png": (PICTURE.read_bytes(), "UX")}
            if hard:
                prd = feature / "RR" / "prd.md"
                prd.write_bytes(prd.read_bytes() + "\n签约页必须像素级还原设计稿，不接受降级。\n".encode("utf-8"))
            import_fixture(fixture, files)
            designed_copy(fixture, "REQ-DEMO", base)
        design_kit.install_review_mechanism(base, DEV_EXT)
        done = subprocess.run(["python", str(self.IMPORT), "--feature", "REQ-DEMO", "--project-root", str(base),
                               "--caption-image", f"doc/features/REQ-DEMO/{self.IMAGE}", "--unused", "签约页现状参考，本需求不改签约页"],
                              capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
        assert done.returncode == 0, done.stdout + done.stderr

    def run_node(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run(["node", str(STORY_BUILD), *with_reader(args), "--feature", "REQ-DEMO", "--project-root", str(self.root)],
                              capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300)

    def result(self) -> dict:
        out = self.run_node("review", "--action", "check")
        return json.loads([line for line in out.stdout.splitlines() if line.startswith("{")][-1])

    def review(self, kind: str) -> dict:
        """准备审查、夹具审查者回复（写明图面未核）、接收；返回核对结果。"""
        prepared = self.run_node("review", "--action", "prepare")
        self.assertEqual(0, prepared.returncode, prepared.stdout + prepared.stderr)
        report = design_kit.write_review(self.root, "REQ-DEMO", kind)
        report.write_text(report.read_text(encoding="utf-8") + "\n宿主看不了图，图面未核。\n", encoding="utf-8")
        received = self.run_node("review", "--action", "prepare")
        self.assertEqual(0, received.returncode, received.stdout + received.stderr)
        return self.result()

    def task(self) -> str:
        return (self.root / "doc/features/REQ-DEMO/AR/story-src/review/task.md").read_text(encoding="utf-8")


    def test_a_hard_fidelity_requirement_is_not_deferred(self) -> None:
        """UX 原图就地打开核对与同图 SVG 增强分离：不凭静态声明一律判 fail，实际打不开且另有完整依据可标「图面未核」并收 WARN；
        缺图或蓝图身份变化仍立即淘汰旧报告；强保真需求保留 strictness=hard 提示。"""
        self.make()
        got = self.review("advice")
        self.assertEqual("warn", got["result"], got)
        task_normal = self.task()
        self.assertIn("就地打开", task_normal)
        self.assertIn("enhance_figures", task_normal)
        self.assertNotIn("图面核对不能延期：实际看不了图就是没读完", task_normal)

        # 登记的图从盘上消失：审查对象不成立，不按「看不了图」放行；恢复后回到 warn
        img_path = self.root / "doc/features/REQ-DEMO" / self.IMAGE
        img_bytes = img_path.read_bytes()
        img_path.unlink()
        self.assertNotIn(self.result()["result"], ("pass", "warn"))
        img_path.write_bytes(img_bytes)
        self.assertEqual("warn", self.result()["result"])

        # 蓝图修订换了审查身份：旧报告不再是当前结论
        design_kit.change_blueprint(self.root, "REQ-DEMO", ACCESS, "  admission:\n    status: pass", "  admission:\n    status: fail")
        self.assertNotIn(self.result()["result"], ("pass", "warn"))

        # 强保真需求：strictness=hard 保留，且不凭 !deferral 一律判 fail，明确按实际打开结果与是否缺独有关键事实判断
        self.make(hard=True)
        self.assertEqual(0, self.run_node("review", "--action", "prepare").returncode)
        task = self.task()
        self.assertIn("strictness=hard", task)
        self.assertIn("图面未核", task)
        self.assertNotIn("图面核对不能延期：实际看不了图就是没读完", task)
        hard_rep = design_kit.write_review(self.root, "REQ-DEMO", "advice")
        hard_rep.write_text(
            hard_rep.read_text(encoding="utf-8") + "\n尝试打开图面失败，正文与原件另有完整依据，图面未核。\n",
            encoding="utf-8",
        )
        self.assertEqual(0, self.run_node("review", "--action", "prepare").returncode)
        self.assertEqual("warn", self.result()["result"])




class ReviewTaskReachesTheVerifierCase(unittest.TestCase):
    """判据要先成为「任务」，才谈得上做没做：Story 的独立审查任务带着判据原文与这一次的输入交给审查者。

    输入自带：临时工作区里造一个最小需求目录。拿仓内真实需求当输入的话，
    CLI 起跑时装置会把 `doc/features` 整个迁走，测试跟着一起塌。
    """

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name) / "work"
        (self.root / "doc").mkdir(parents=True)
        shutil.copytree(DEV_EXT_ROOT, self.root / "doc" / "extensions")
        link_harness_yaml(self.root)
        src = self.root / "doc" / "features" / FEATURE / "AR" / "story-src"
        src.mkdir(parents=True)
        (src.parent / "story.md").write_text(STORY_MD, encoding="utf-8")
        (src / "materials.json").write_text(json.dumps({"materials": [
            {"kind": "image", "paths": ["assets/doc-a/one.png"], "caption": "签约页"},
        ]}, ensure_ascii=False), encoding="utf-8")

    def inject(self, feature: str = FEATURE) -> str:
        """这一次的审查任务（`story-build review --action prepare` 写进审查目录的那一份）。"""
        module = self.root / "doc/extensions/devops/base/hooks/shared/reader-review-task.mjs"
        r = subprocess.run(
            ["node", "--input-type=module", "-e",
             "const m = await import(process.argv[1]); process.stdout.write(m.readerReviewTask(process.argv[2], process.argv[3]));",
             module.resolve().as_uri(), str(self.root), feature],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
        self.assertEqual(0, r.returncode, r.stderr[:600])
        return r.stdout

    def spec_phase_fragments(self) -> str:
        """spec 阶段 pre_verifier 交给审查者的片段。"""
        driver = """
        import(process.argv[2]).then(async m => {
          const out = await m.default({ projectRoot: process.argv[3],
                                        feature: process.argv[4], phase: 'spec' });
          process.stdout.write((out.promptFragments || []).join('\\n\\n'));
        });
        """
        script = self.root / "drive.mjs"
        script.write_text(driver, encoding="utf-8")
        hook = self.root / "doc/extensions/devops/base/hooks/shared/pre_verifier.mjs"
        r = subprocess.run(
            ["node", str(script), hook.resolve().as_uri(), str(self.root), FEATURE],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
        self.assertEqual(0, r.returncode, r.stderr[:600])
        return r.stdout

    @property
    def rules(self) -> Path:
        return self.root / "doc" / "extensions" / "devops" / "base" / "rules" / "story-reader-rules.yaml"

    def overlay_method(self) -> str:
        """判据与结论要求的**唯一维护处**：`rules/story-reader-rules.yaml` 的 `story_reader_review`。"""
        text = self.rules.read_text(encoding="utf-8")
        return text[text.index("story_reader_review:"):]

    def material_key(self) -> str:
        module = (DEV_EXT / "base" / "skills/story/scripts/core/story/review-object.mjs").resolve().as_uri()
        r = subprocess.run(
            ["node", "--input-type=module", "-e",
             "const m = await import(process.argv[1]); const {rows} = m.reviewObject(process.argv[2], process.argv[3]);"
             "process.stdout.write(m.materialKey(process.argv[2], rows));", module, str(self.root), FEATURE],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
        self.assertEqual(0, r.returncode, r.stderr[:600])
        return r.stdout

    def plan_path(self) -> Path:
        return self.root / "doc" / "features" / FEATURE / "AR" / "story-src" / "story-template.md"

    def base_plan(self) -> str:
        return (REPO / "test/fixtures/failure-modes/R01-verdict-echo/good/doc/features"
                / "REQ-DEMO/AR/story-src/story-template.md").read_text(encoding="utf-8")


class ReviewTaskReachesTheVerifier(ReviewTaskReachesTheVerifierCase):

    def test_every_registered_criterion_is_sent(self) -> None:
        """判据文件、合同问题、回看清单、每图状态、缺图告警与单份文件索引完整送达，spec 阶段不携带它。"""
        self.assertNotIn("story_reader_review", self.spec_phase_fragments())
        rules = self.root / "doc/extensions/devops/base/rules/story-reader-rules.yaml"
        rules.write_text(rules.read_text(encoding="utf-8").rstrip("\n") + "\n  neutral_second_criterion:\n"
                         "    description: 第二条中性判据的说明。\n    severity: MAJOR\n"
                         "    ai_prompt_hint: 第二条判据怎么审。\n", encoding="utf-8")
        self.plan_path().write_text(self.base_plan().replace("## 骨架\n\n", "## 骨架\n\n<!-- 设计里独有的一句甲。 -->\n\n"),
                                    encoding="utf-8")
        task = self.inject()
        for needle in ("story_reader_review",
                       "### 判据 story_reader_review（BLOCKER）", "### 判据 neutral_second_criterion（MAJOR）",
                       "第二条中性判据的说明。", "第二条判据怎么审。",
                       "assets/doc-a/one.png", "签约页",
                       "### 怎么读", "### 报告怎么写", "### 回看清单"):
            self.assertIn(needle, task)

        # S17：任务书「怎么读」与「报告怎么写」对齐第 2、3、4 章分章判断与读不出的地方要求及续接原读者
        reading_sec = task.split("### 怎么读", 1)[1].split("\n### ", 1)[0]
        report_sec = task.split("### 报告怎么写", 1)[1].split("\n### ", 1)[0]
        for sec in (reading_sec, report_sec):
            for kw in ("第 2 章概念判别", "第 3 章范围归属", "第 4 章方案取舍", "读不出的地方", "续接原读者"):
                self.assertIn(kw, sec)

        contract = json.loads(CONTRACT.read_text(encoding="utf-8"))
        for chapter in contract["chapters"]:
            self.assertIn(chapter["questions"][0], task, f"「{chapter['title']}」的读者问题没送到")

        index = task.split("### 本次审查的材料", 1)[1].split("\n### ", 1)[0]
        for rel in ("AR/story.md", "AR/story-src/story-template.md"):
            self.assertEqual(1, index.count(f"doc/features/{FEATURE}/{rel}`"), f"{rel} 在索引里不是恰好一次")
        self.assertNotIn("用户现在拿不到凭据。", task, "Story 正文又嵌进了任务")
        self.assertNotIn("设计里独有的一句甲。", task, "写作设计全文又嵌进了任务")

        story = self.root / "doc" / "features" / FEATURE / "AR" / "story.md"
        story.write_text(STORY_MD + "\n作者补的一句。\n", encoding="utf-8")
        again = self.inject()
        self.assertNotEqual(task, again, "作者改了正文，阅读入口的作者区摘要没跟着换")
        self.assertNotIn("作者补的一句。", again, "Story 正文又嵌进了任务")

    def test_broken_or_empty_manifest_rules(self) -> None:
        """合法空清单判「没有图片」，损坏清单则统一报缺口且给出修法。"""
        src = self.root / "doc" / "features" / FEATURE / "AR" / "story-src"
        (src / "materials.json").write_text(
            json.dumps({"schema": 5, "sources": [], "inbox": [], "materials": [{"kind": "doc", "paths": ["RR/prd.md"]}],
                        "origins": [], "files": []}, ensure_ascii=False), encoding="utf-8")
        legal = self.inject()
        self.assertIn("材料清单里没有图片", legal)
        self.assertNotIn("输入有缺口", legal)

        for name, payload in (("空对象", "{}"),
                              ("materials 是字符串", '{"materials":"invalid"}'),
                              ("旧的 items/path",
                               '{"items":[{"kind":"image","path":"a.png"}]}'),
                              ("坏 JSON", "{ 坏了")):
            with self.subTest(shape=name):
                (src / "materials.json").write_text(payload, encoding="utf-8")
                text = self.inject()
                self.assertIn("输入有缺口", text, "坏清单被当成「无图不适用」")
                self.assertIn("story_flow.py round", text, "没给修法")
                self.assertNotIn("材料清单里没有图片", text)


class ALargeTaskKeepsEveryItem(ReviewTaskReachesTheVerifierCase):
    def test_many_images_choices_and_topics_are_all_listed_and_the_rules_once(self) -> None:
        """条目多时不丢项、不截断，判据仍只出现一次；普通材料不因数量变成逐条裁决表。"""
        src = self.root / "doc" / "features" / FEATURE / "AR" / "story-src"
        images = [{"kind": "image", "paths": [f"assets/doc-{i}/p{i}.png"], "caption": f"页面{i}" + "说明" * (i % 5)}
                  for i in range(1, 13)]
        (src / "materials.json").write_text(json.dumps({"materials": images}, ensure_ascii=False), encoding="utf-8")
        raw = "\n".join(f"第{i}行原话。" for i in range(1, 61))
        (src / "meetings" / "评审会" / "abcdef12").mkdir(parents=True)
        (src / "meetings" / "评审会" / "abcdef12" / "raw.md").write_text(raw, encoding="utf-8")
        topics = [{"id": f"T{i}", "title": f"话题{i}", "finding": f"判断{i}",
                   "evidence": [{"start": i * 3 - 2, "end": i * 3}]} for i in range(1, 21)]
        (src / "meeting-notes.json").write_text(json.dumps({"meetings": [
            {"source": "评审会.md", "source_sha": "abcdef1234", "topics": topics}]}, ensure_ascii=False), encoding="utf-8")
        task = self.inject()
        for tp in topics:
            self.assertEqual(1, task.count(f"#### 评审会@abcdef12/{tp['id']} {tp['title']}\n"), tp["id"])
        self.assertIn("第60行原话。", task, "最后一个话题的原话没带上")
        images_section = task.split("### 材料里的图", 1)[1].split("\n### ", 1)[0]
        for img in images:
            self.assertIn(img["paths"][0], images_section)
        self.assertEqual(1, task.count("### 判据 story_reader_review（BLOCKER）"))


class ReviewTaskReachesTheVerifierPart3(ReviewTaskReachesTheVerifierCase):
    def test_s21_unused_image_is_check_on_doubt_while_adopted_or_referenced_stays_mandatory_and_byte_bound(self) -> None:
        """S21 R3：未用图保留身份与字节绑定（改真实图字节令旧 PASS 报告 subject_stale），阅读级别标为按问题回查，
        与对象表总则和图像规则一致；被设计采用或正文实际引用的图、同字节别名均保持正确阅读义务。"""
        img_dir = self.root / "doc/features" / FEATURE / "AR/story-src/images"
        img_dir.mkdir(parents=True, exist_ok=True)
        png_a = b"\x89PNG\r\n\x1a\nUNUSED-V1"
        png_a_v2 = b"\x89PNG\r\n\x1a\nUNUSED-V2"
        png_used = b"\x89PNG\r\n\x1a\nUSED-V1"
        (img_dir / "old.png").write_bytes(png_a)
        (img_dir / "old-copy.png").write_bytes(png_a)
        (img_dir / "active.png").write_bytes(png_used)
        src = self.root / "doc/features" / FEATURE / "AR/story-src"
        (src / "materials.json").write_text(json.dumps({
            "schema": 5, "sources": [], "inbox": [],
            "materials": [
                {"kind": "image", "paths": ["AR/story-src/images/old.png", "AR/story-src/images/old-copy.png"],
                 "caption": "旧版草图", "unused": "本单界面已改版，不再沿用旧图"},
                {"kind": "image", "paths": ["AR/story-src/images/active.png"],
                 "caption": "新版主界面", "unused": ""},
            ],
            "origins": [], "files": [],
        }, ensure_ascii=False), encoding="utf-8")

        probe = (
            "const m = await import(process.argv[1]);"
            "const t = await import(process.argv[2]);"
            "const obj = m.reviewObject(process.argv[3], process.argv[4]);"
            "const key = m.materialKey(process.argv[3], obj.rows);"
            "const task = t.readerReviewTask(process.argv[3], process.argv[4], obj);"
            "process.stdout.write(JSON.stringify({ rows: obj.rows, alias: [...obj.alias.entries()], key, task }));"
        )
        obj_mod = (DEV_EXT / "base" / "skills/story/scripts/core/story/review-object.mjs").resolve().as_uri()
        task_mod = (DEV_EXT / "base" / "hooks/shared/reader-review-task.mjs").resolve().as_uri()

        def run_probe() -> dict:
            p = subprocess.run(["node", "--input-type=module", "-e", probe, obj_mod, task_mod, str(self.root), FEATURE],
                               capture_output=True, text=True, encoding="utf-8", timeout=60)
            self.assertEqual(0, p.returncode, p.stderr)
            return json.loads(p.stdout)

        d1 = run_probe()
        old_row = next(r for r in d1["rows"] if r["path"].endswith("old.png"))
        copy_row = next(r for r in d1["rows"] if r["path"].endswith("old-copy.png"))
        active_row = next(r for r in d1["rows"] if r["path"].endswith("active.png"))
        self.assertFalse(old_row["required_read"], "未用图不应标为必读")
        self.assertFalse(copy_row["required_read"], "未用图的同字节副本不应标为必读")
        self.assertTrue(active_row["required_read"], "已采用/在用图必须标为必读")
        self.assertTrue(any(k.endswith("old-copy.png") and v.endswith("old.png") for k, v in d1["alias"]), d1["alias"])
        # 任务书行标一致：未用图带「按问题回查」与同字节别名，在用图不带「按问题回查」
        old_line = next(l for l in d1["task"].splitlines() if "old.png` —— 登记的图" in l)
        copy_line = next(l for l in d1["task"].splitlines() if "old-copy.png` —— 登记的图" in l)
        active_line = next(l for l in d1["task"].splitlines() if "active.png` —— 登记的图" in l)
        self.assertIn("（按问题回查）", old_line)
        self.assertIn("（按问题回查）", copy_line)
        self.assertIn("同一内容", copy_line)
        self.assertNotIn("（按问题回查）", active_line)

        # 未用图真实字节变化 -> materialKey 立即失效
        (img_dir / "old.png").write_bytes(png_a_v2)
        d2 = run_probe()
        self.assertNotEqual(d1["key"], d2["key"], "未用图字节变化必须令 materialKey 失效")
        (img_dir / "old.png").write_bytes(png_a)

        # 未用图若被 Story 正文实质引用 -> 自动升级为 required_read=True（不放过口头标不用却实际引用的图）
        story_file = self.root / "doc/features" / FEATURE / "AR/story.md"
        orig_story = story_file.read_bytes()
        self.addCleanup(story_file.write_bytes, orig_story)
        story_file.write_text(orig_story.decode("utf-8") + "\n![被正文引用的旧图](story-src/images/old.png)\n", encoding="utf-8")
        d3 = run_probe()
        old_row_ref = next(r for r in d3["rows"] if r["path"].endswith("old.png"))
        self.assertTrue(old_row_ref["required_read"], "正文实际引用的图必须升级为必读")


class S08SingleShotReviewAndExplicitFigureAuditTests(TheStoryIsReviewedRegisteredAndDeliveredCase):
    """2.0.9 S08 & 02 批组合：退出 isFirstAnswerDraft 拆写，零 SVG 时逐张列出正式图 fig-ID 与所在章，
    rules 含三项 MAJOR 表达/图阻断与 B2@9 合法重现豁免，且串联 S05+S06+S07+S08 闭环。"""

    def test_s08_retires_first_answer_draft_and_lists_all_formal_figures_with_major_rules(self) -> None:
        # 1) 全扩展仓 0 命中 isFirstAnswerDraft
        hits = []
        for p in (DEV_EXT / "base").rglob("*"):
            if p.is_file() and p.suffix in (".mjs", ".js", ".py", ".md", ".yaml", ".json"):
                if "isFirstAnswerDraft" in p.read_text(encoding="utf-8", errors="replace"):
                    hits.append(str(p))
        self.assertEqual([], hits, f"extensions/ 仍残留 isFirstAnswerDraft：{hits}")

        # 2) 零 SVG 时 review --action prepare 生成的任务列出每张正式图 ID 与所在章，dispatch 与 task 携带首读分段范围与第 2–4 章分章判断
        out = self.prepare()
        prep = self.prepared()
        dispatch = (self.flow_path.parent / "review" / "dispatch.md").read_text(encoding="utf-8")
        task = (self.flow_path.parent / "review" / "task.md").read_text(encoding="utf-8")
        self.assertIn("chapter_one_range", prep)
        self.assertIn("chapters_2_4_range", prep)
        self.assertIn("## 第一章首答", dispatch)
        self.assertNotIn("写入临时首答", dispatch)
        for sec_num in ("第 2", "第 3", "第 4"):
            self.assertIn(sec_num, dispatch)
            self.assertIn(sec_num, task)
        for fid in prep.get("formal_figure_ids") or []:
            self.assertIn(fid, task)
        self.assertIn("业务流程", task)

        # 4) 单次全量写入完整报告（含 ## 第一章首答）接收、登记并过交付门
        report_path = self.root / out["report_file"]
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(
            f"material_key: {out['material_key']}\nconclusion: pass\nenhance_figures: none\n\n"
            "## 第一章首答\n\n"
            "本需求面向提交等待态用户，解决回执到达前状态不明确问题；受限于仅读第一章，具体超时与异常口径待后章核实。\n\n"
            "## 证据澄清与全篇审查结论\n\n"
            "核对十章、附录投影与正文正式图均清晰自足，无阻断发现。\n",
            encoding="utf-8",
        )
        self.receive()
        self.assertEqual("pass", self.result()["result"])
        self.assertEqual(0, self.register().returncode)
        self.assertEqual(0, self.check("--deliver").returncode)

    def test_s27_r4_initial_and_repair_require_non_empty_first_answer_while_followup_allows_scoped_review(self) -> None:
        """S27 R4 / 2.0.9 S02：首次审查及其格式补正缺 `## 第一章首答` 或为空时按 report_invalid 拒收并阻断登记交付；
        首份报告接收后的复核要求全篇复核并核销原报告发现。"""
        out = self.prepare()
        key = out["material_key"]
        report1 = self.root / out["report_file"]
        report1.parent.mkdir(parents=True, exist_ok=True)
        # 1) 首次报告有普通正文发现但缺 `## 第一章首答` → check 判 report_invalid，不可登记/交付
        report1.write_text(
            f"material_key: {key}\nconclusion: pass\nenhance_figures: none\n\n## 全篇发现\n\n已通读十章，业务闭环完整。\n",
            encoding="utf-8",
        )
        r1 = self.result()
        self.assertEqual("report_invalid", r1["result"], r1)
        self.assertIn("## 第一章首答", r1["detail"])
        self.assertNotEqual(0, self.register().returncode)
        self.assertNotEqual(0, self.check("--deliver").returncode)

        # 2) 重跑 prepare 进入首次格式补正，不记 last_received；载体含两段行区间并区分续接原读者与更换隔离读者；补正仍只给空 `## 第一章首答` 同样拒收
        out2 = self.prepare()
        prep2 = self.prepared()
        self.assertNotIn("last_received", prep2)
        self.assertIn("chapter_one_range", prep2)
        self.assertIn("chapters_2_4_range", prep2)
        ch1, ch2to4 = prep2["chapter_one_range"], prep2["chapters_2_4_range"]
        self.assertIn(f"{ch1['start']}–{ch1['end']}", out2["dispatch_text"])
        self.assertIn(f"{ch2to4['start']}–{ch2to4['end']}", out2["dispatch_text"])
        self.assertIn(prep2["invalid_report"], out2["dispatch_text"])
        self.assertIn("续接", out2["dispatch_text"])
        self.assertIn("更换", out2["dispatch_text"])
        self.assertIn("## 第一章首答", out2["dispatch_text"])
        report2 = self.root / out2["report_file"]
        report2.write_text(
            f"material_key: {key}\nconclusion: pass\nenhance_figures: none\n\n## 第一章首答\n\n<!-- 仅注释 -->\n\n## 全篇发现\n\n通读无问题。\n",
            encoding="utf-8",
        )
        r2 = self.result()
        self.assertEqual("report_invalid", r2["result"], r2)
        self.assertIn("## 第一章首答", r2["detail"])

        # 3) 首次格式补正给出非空 `## 第一章首答`（结论 fail）→ 成功接收并记录 last_received
        out3 = self.prepare()
        report3 = self.root / out3["report_file"]
        report3.write_text(
            f"material_key: {key}\nconclusion: fail\nenhance_figures: none\n\n## 第一章首答\n\n首章交代了业务目标与受影响用户，尚缺超时口径。\n\n## 发现\n\n- 第 7 章漏写超时恢复。\n",
            encoding="utf-8",
        )
        self.assertEqual("report_unreceived", self.result()["result"])
        self.receive()
        self.assertEqual("fail", self.result()["result"])

        # 4) 作者修订后进入复核（已有 last_received）→ 全篇复核载体不再缩小影响范围，完整复核报告接收并通过
        story_p = self.root / "doc" / "features" / "REQ-DEMO" / "AR" / "story.md"
        story_p.write_text(story_p.read_text(encoding="utf-8") + "\n<!-- 复核修订标记 -->\n", encoding="utf-8")
        out4 = self.prepare()
        self.assertIn("## 复核", out4["dispatch_text"])
        report4 = self.root / out4["report_file"]
        report4.parent.mkdir(parents=True, exist_ok=True)
        report4.write_text(
            f"material_key: {out4['material_key']}\nconclusion: pass\nenhance_figures: none\n\n## 复核结论\n\n已核实全篇及第 7 章超时恢复补齐，原阻断发现关闭。\n",
            encoding="utf-8",
        )
        self.assertEqual("report_unreceived", self.result()["result"])
        self.receive()
        self.assertEqual("pass", self.result()["result"])
        self.assertEqual(0, self.register().returncode)
        self.assertEqual(0, self.check("--deliver").returncode)


class S02ThreeLineReportAndBoundedReviewTests(TheStoryIsReviewedRegisteredAndDeliveredCase):
    """2.0.9 S02：三行报告头校验（enhance_figures）、旧版两行报告不可复用且保留阻断、rereview_pending 阻断而不写未审、跨会话复核与静态任务不变性。"""

    def test_enhance_figures_header_validation_and_static_task_invariance(self) -> None:
        out = self.prepare()
        key = out["material_key"]
        rec = self.prepared()
        figs = rec.get("formal_figure_ids") or []
        self.assertTrue(figs, f"样本 Story 应含至少一张正式图：{rec}")
        fid = figs[0]
        task_path = self.flow_path.parent / "review" / "task.md"
        task_before = task_path.read_text(encoding="utf-8")

        # 1) 静态 task.md 与 material_key 不随本地 SVG 资产或 .reading 进度变化
        fig_dir = self.root / "doc" / "features" / "REQ-DEMO" / "AR" / "figures"
        fig_dir.mkdir(parents=True, exist_ok=True)
        (fig_dir / f"{fid}.svg").write_text("<svg xmlns='http://www.w3.org/2000/svg'><text>preview</text></svg>", encoding="utf-8")
        reading_dir = self.flow_path.parent / "figures" / f"{fid}.reading"
        reading_dir.mkdir(parents=True, exist_ok=True)
        (reading_dir / "request.json").write_text(json.dumps({"request_id": "req-1"}), encoding="utf-8")
        self.assertEqual("report_missing", self.result()["result"])
        self.assertEqual(task_before, task_path.read_text(encoding="utf-8"))

        # 2) enhance_figures 各种坏格式与未知图 ID 一律拒收，有效已有图 ID 可接收
        body = "\n## 第一章首答\n\n首章已交代受影响角色与变化。\n\n## 发现\n\n图面排布难追。\n"
        bad_headers = {
            "缺第三行": f"material_key: {key}\nconclusion: pass\n{body}",
            "空值": f"material_key: {key}\nconclusion: warn\nenhance_figures:\n{body}",
            "空逗号段": f"material_key: {key}\nconclusion: warn\nenhance_figures: {fid},\n{body}",
            "重复图ID": f"material_key: {key}\nconclusion: warn\nenhance_figures: {fid}, {fid}\n{body}",
            "none混写": f"material_key: {key}\nconclusion: warn\nenhance_figures: none, {fid}\n{body}",
            "未知图ID": f"material_key: {key}\nconclusion: warn\nenhance_figures: fig-unknown99\n{body}",
        }
        report_file = self.root / out["report_file"]
        report_file.parent.mkdir(parents=True, exist_ok=True)
        for label, content in bad_headers.items():
            with self.subTest(case=label):
                report_file.write_text(content, encoding="utf-8")
                res = self.result()
                self.assertEqual("report_invalid", res["result"], (label, res))
                prep = self.prepare()
                self.assertNotIn("last_received", self.prepared(), label)
                report_file = self.root / prep["report_file"]
                report_file.parent.mkdir(parents=True, exist_ok=True)
                key = prep["material_key"]

        report_file.write_text(f"material_key: {key}\nconclusion: warn\nenhance_figures: {fid}\n{body}", encoding="utf-8")
        self.receive()
        chk = self.result()
        self.assertEqual([fid], chk.get("enhance_figures"), chk)


class S02RereviewPendingAndLegacyReportTests(TheStoryIsReviewedRegisteredAndDeliveredCase):
    """拆类均衡 loadscope：rereview_pending 阻断而不写未审、跨会话复核及历史两行旧报告不复用核验。"""

    def test_rereview_pending_and_legacy_two_line_report_handling(self) -> None:
        # 1) 首次 warn 接收后改正式稿，--reader unavailable 进入 rereview_pending，不改 Story 正文且阻断登记/交付
        self.reviewed("advice")
        story_before = self.story.read_bytes()
        self.story.write_bytes(story_before + "\n<!-- 触发复核修订标记 -->\n".encode("utf-8"))
        after_edit = self.story.read_bytes()
        self.host(reviewer=False)
        prep_unavail = self.prepare()
        self.assertFalse(prep_unavail["reused"])
        self.assertEqual(after_edit, self.story.read_bytes(), "rereview_pending 分支向 Story 写入了未审披露")
        self.assertNotIn("未审披露", self.story.read_text(encoding="utf-8"))
        res = self.result()
        self.assertEqual("rereview_pending", res["result"], res)
        self.assertNotEqual(0, self.register().returncode, "rereview_pending 被错误登记")
        self.assertNotEqual(0, self.check("--deliver").returncode, "rereview_pending 通过了交付门")

        # 2) 恢复 --reader task 后生成带两段行区间与跨会话替换指引的复核载体，新读者全审并核销后放行
        self.host(reviewer=True)
        prep_task = self.prepare()
        prep_after = self.prepared()
        dispatch = prep_task["dispatch_text"]
        ch1, ch2to4 = prep_after["chapter_one_range"], prep_after["chapters_2_4_range"]
        self.assertIn(f"{ch1['start']}–{ch1['end']}", dispatch)
        self.assertIn(f"{ch2to4['start']}–{ch2to4['end']}", dispatch)
        self.assertIn(prep_after["prior_report"], dispatch)
        self.assertIn("续接", dispatch)
        self.assertIn("更换", dispatch)
        rep2 = self.root / prep_task["report_file"]
        rep2.parent.mkdir(parents=True, exist_ok=True)
        rep2.write_text(
            f"material_key: {prep_task['material_key']}\nconclusion: pass\nenhance_figures: none\n\n"
            "## 第一章首答\n\n替换独立读者重新首读第一章，目标与对象清晰。\n\n## 复核结论\n\n已逐项核销原报告并重判全篇，无阻断发现。\n",
            encoding="utf-8",
        )
        self.receive()
        self.assertEqual("pass", self.result()["result"])
        self.assertEqual(0, self.register().returncode)

        # 3) 历史两行旧报告（pass 与 fail）：均不复用、不签收，保留作 prior_report，fail 继续阻断，pass+unavailable 走 rereview_pending
        import hashlib  # noqa: PLC0415
        prep_cur = self.prepared()
        legacy_pass = self.root / prep_cur["report_dir"] / "review-original.legacy1.md"
        legacy_pass.write_text(
            f"material_key: {prep_cur['material_key']}\nconclusion: pass\n\n## 第一章首答\n\n旧版两行报告。\n",
            encoding="utf-8",
        )
        prep_file = self.flow_path.parent / "review" / "prepared.json"
        prep_cur["last_received"] = {
            "material_key": prep_cur["material_key"],
            "report_file": legacy_pass.relative_to(self.root).as_posix(),
            "report_sha256": hashlib.sha256(legacy_pass.read_bytes()).hexdigest(),
        }
        prep_cur["reused"] = True
        prep_file.write_text(json.dumps(prep_cur, ensure_ascii=False, indent=2), encoding="utf-8")
        self.host(reviewer=False)
        out_leg_pass = self.prepare()
        self.assertFalse(out_leg_pass["reused"], "缺第 3 行的旧版 pass 报告被直接复用")
        self.assertEqual(legacy_pass.relative_to(self.root).as_posix(), self.prepared().get("prior_report"))
        self.assertEqual("rereview_pending", self.result()["result"])

        legacy_fail = self.root / prep_cur["report_dir"] / "review-original.legacy2.md"
        legacy_fail.write_text(
            f"material_key: {prep_cur['material_key']}\nconclusion: fail\n\n## 第一章首答\n\n旧版 fail。\n",
            encoding="utf-8",
        )
        prep_cur2 = self.prepared()
        prep_cur2["last_received"] = {
            "material_key": prep_cur["material_key"],
            "report_file": legacy_fail.relative_to(self.root).as_posix(),
            "report_sha256": hashlib.sha256(legacy_fail.read_bytes()).hexdigest(),
        }
        prep_file.write_text(json.dumps(prep_cur2, ensure_ascii=False, indent=2), encoding="utf-8")
        out_leg_fail = self.prepare()
        self.assertFalse(out_leg_fail["reused"])
        self.assertEqual("fail", self.result()["result"])

    def test_s20_reader_mode_replace_requires_new_first_answer_and_continue_follows_prior(self) -> None:
        """S20：已有 last_received 时，--reader-mode replace 写入 prepared.json 并在收件与 check 强制校验新 ## 第一章首答；
        --reader-mode continue 则沿前报核销且不强制重交 ## 第一章首答。"""
        # 1) 完成首次有效审查并记录 last_received（无前报时默认 initial）
        first = self.prepare()
        self.assertEqual("initial", self.prepared().get("reader_mode"))
        rep1 = self.root / first["report_file"]
        rep1.parent.mkdir(parents=True, exist_ok=True)
        rep1.write_text(
            f"material_key: {first['material_key']}\nconclusion: pass\nenhance_figures: none\n\n"
            "## 第一章首答\n\n首次阅读明确了目标用户与核心变化。\n\n## 全篇结论\n\n通过。\n",
            encoding="utf-8",
        )
        self.receive()
        first_last = self.prepared()["last_received"]

        # 2) 修改 Story 后以 --reader-mode replace 派审：生成 replace 载体，只交综合总结缺 ## 第一章首答必被拦截
        self.story.write_text(self.story.read_text(encoding="utf-8") + "\n<!-- s20-replace -->\n", encoding="utf-8")
        proc_rep = self.run_node("review", "--action", "prepare", "--reader", "task", "--reader-mode", "replace")
        self.assertEqual(0, proc_rep.returncode, proc_rep.stdout + proc_rep.stderr)
        out_rep = json.loads(next(l for l in proc_rep.stdout.splitlines() if l.lstrip().startswith("{")))
        self.assertEqual("replace", self.prepared().get("reader_mode"))
        self.assertIn("更换隔离读者", out_rep["dispatch_text"])
        self.assertIn("同图 SVG 增强仅在已点名且需增强时走现有视觉流（采用 UX 与业务原图按需就地核对）", out_rep["dispatch_text"])

        rep2 = self.root / out_rep["report_file"]
        rep2.parent.mkdir(parents=True, exist_ok=True)
        rep2.write_text(
            f"material_key: {out_rep['material_key']}\nconclusion: pass\nenhance_figures: none\n\n"
            "## 复核结论\n\n仅提供综合总结，未重做第一章首答。\n",
            encoding="utf-8",
        )
        chk_missing = self.result()
        self.assertEqual("report_invalid", chk_missing["result"], chk_missing)
        self.assertIn("## 第一章首答", chk_missing["detail"])
        # 重跑 prepare 收件同样拒收并保留原 last_received（即使不重复传 --reader-mode，was.reader_mode='replace' 也拦截）
        recv_reject = self.prepare()
        self.assertEqual(first_last, self.prepared()["last_received"])
        self.assertIn("第一章首答", self.prepared().get("prior_problem", ""))

        # 补上新读者自己的非空 ## 第一章首答后接收通过
        rep3 = self.root / recv_reject["report_file"]
        rep3.write_text(
            f"material_key: {recv_reject['material_key']}\nconclusion: pass\nenhance_figures: none\n\n"
            "## 第一章首答\n\n新隔离读者重读第一章：目标、受影响方与早期可见变化清楚。\n\n## 复核结论\n\n已核销全篇。\n",
            encoding="utf-8",
        )
        self.receive()
        self.assertEqual("pass", self.result()["result"])

        # 3) 再次修改 Story 后以 --reader-mode continue 派审：沿前报核销，无需新 ## 第一章首答即可通过
        self.story.write_text(self.story.read_text(encoding="utf-8") + "\n<!-- s20-continue -->\n", encoding="utf-8")
        proc_cont = self.run_node("review", "--action", "prepare", "--reader", "task", "--reader-mode", "continue")
        self.assertEqual(0, proc_cont.returncode, proc_cont.stdout + proc_cont.stderr)
        out_cont = json.loads(next(l for l in proc_cont.stdout.splitlines() if l.lstrip().startswith("{")))
        self.assertEqual("continue", self.prepared().get("reader_mode"))
        self.assertIn("续接原独立读者", out_cont["dispatch_text"])
        self.assertNotIn("更换隔离读者", out_cont["dispatch_text"])
        rep4 = self.root / out_cont["report_file"]
        rep4.parent.mkdir(parents=True, exist_ok=True)
        rep4.write_text(
            f"material_key: {out_cont['material_key']}\nconclusion: pass\nenhance_figures: none\n\n"
            "## 复核结论\n\n续接原读者已核销增量修订与全篇一致性，无阻断。\n",
            encoding="utf-8",
        )
        self.receive()
        self.assertEqual("pass", self.result()["result"])

    def test_s24_reader_mode_transition_sequences_and_unified_visual_rules(self) -> None:
        """S24：先换后续与先续后换均按派审时 was.reader_mode 接收旧报告、新 --reader-mode 仅作用于下一次派审；
        reusable 时保留原 reader_mode；story-reader-rules.yaml 零「延期」矛盾且 design.md 明确先选 mode 再派审。"""
        rules_text = (DEV_EXT / "base" / "rules" / "story-reader-rules.yaml").read_text(encoding="utf-8")
        self.assertNotIn("延期", rules_text)
        self.assertIn("就地打开核对", rules_text)
        self.assertIn("图面未核", rules_text)
        design_text = (DEV_EXT / "base" / "skills" / "story" / "phases" / "design.md").read_text(encoding="utf-8")
        self.assertIn("--reader-mode continue` 或 `--reader-mode replace", design_text)
        self.assertIn("始终按派审时记录的 `reader_mode` 核验", design_text)

        # 1) 完成首次有效审查 rep1 -> last_received = rep1
        first = self.prepare()
        rep1 = self.root / first["report_file"]
        rep1.parent.mkdir(parents=True, exist_ok=True)
        rep1.write_text(
            f"material_key: {first['material_key']}\nconclusion: pass\nenhance_figures: none\n\n"
            "## 第一章首答\n\n首次阅读清晰。\n\n## 全篇结论\n\n通过。\n",
            encoding="utf-8",
        )
        self.receive()
        first_last = self.prepared()["last_received"]

        # 2) 先换后续：replace 派审 -> 交出缺 ## 第一章首答 的 rep2 -> 下次跑 prepare --reader-mode continue
        #    必须按派审时的 replace 拒收 rep2（report_invalid，last_received 仍为 rep1），同时将新记录设成 continue
        self.story.write_text(self.story.read_text(encoding="utf-8") + "\n<!-- s24-replace-1 -->\n", encoding="utf-8")
        p_rep = self.run_node("review", "--action", "prepare", "--reader", "task", "--reader-mode", "replace")
        self.assertEqual(0, p_rep.returncode, p_rep.stdout + p_rep.stderr)
        out_rep = json.loads(next(l for l in p_rep.stdout.splitlines() if l.lstrip().startswith("{")))
        rep2 = self.root / out_rep["report_file"]
        rep2.parent.mkdir(parents=True, exist_ok=True)
        rep2.write_text(
            f"material_key: {out_rep['material_key']}\nconclusion: pass\nenhance_figures: none\n\n"
            "## 复核结论\n\n缺第一章首答的总结。\n",
            encoding="utf-8",
        )
        p_switch_cont = self.run_node("review", "--action", "prepare", "--reader", "task", "--reader-mode", "continue")
        self.assertEqual(0, p_switch_cont.returncode, p_switch_cont.stdout + p_switch_cont.stderr)
        out_sc = json.loads(next(l for l in p_switch_cont.stdout.splitlines() if l.lstrip().startswith("{")))
        prep_sc = self.prepared()
        self.assertEqual(first_last, prep_sc["last_received"])
        self.assertEqual(out_rep["report_file"], prep_sc.get("invalid_report"))
        self.assertEqual(first["report_file"], prep_sc.get("prior_report"))
        self.assertIn("第一章首答", prep_sc.get("prior_problem", ""))
        self.assertEqual("continue", prep_sc["reader_mode"])
        self.assertNotEqual(out_rep["report_file"], out_sc["report_file"])
        self.assertIn("续接原独立读者", out_sc["dispatch_text"])
        self.assertEqual("report_invalid", self.result()["result"])

        # 按新 continue 载体写出无 ## 第一章首答 的 rep3 -> 接收成功
        rep3 = self.root / out_sc["report_file"]
        rep3.write_text(
            f"material_key: {out_sc['material_key']}\nconclusion: pass\nenhance_figures: none\n\n"
            "## 复核结论\n\n续接核销无阻断。\n",
            encoding="utf-8",
        )
        self.receive()
        self.assertEqual("pass", self.result()["result"])

        # 3) 先续后换：continue 派审 -> 交出合法但无 ## 第一章首答 的 rep4 -> 改稿后跑 prepare --reader-mode replace
        #    必须按派审时的 continue 接收 rep4 为 last_received，同时将新记录设成 replace
        self.story.write_text(self.story.read_text(encoding="utf-8") + "\n<!-- s24-continue-1 -->\n", encoding="utf-8")
        p_cont = self.run_node("review", "--action", "prepare", "--reader", "task", "--reader-mode", "continue")
        self.assertEqual(0, p_cont.returncode, p_cont.stdout + p_cont.stderr)
        out_cont = json.loads(next(l for l in p_cont.stdout.splitlines() if l.lstrip().startswith("{")))
        rep4 = self.root / out_cont["report_file"]
        rep4.parent.mkdir(parents=True, exist_ok=True)
        rep4.write_text(
            f"material_key: {out_cont['material_key']}\nconclusion: pass\nenhance_figures: none\n\n"
            "## 复核结论\n\n续接核销通过，无需重交第一章首答。\n",
            encoding="utf-8",
        )
        self.story.write_text(self.story.read_text(encoding="utf-8") + "\n<!-- s24-replace-2 -->\n", encoding="utf-8")
        p_switch_rep = self.run_node("review", "--action", "prepare", "--reader", "task", "--reader-mode", "replace")
        self.assertEqual(0, p_switch_rep.returncode, p_switch_rep.stdout + p_switch_rep.stderr)
        out_sr = json.loads(next(l for l in p_switch_rep.stdout.splitlines() if l.lstrip().startswith("{")))
        prep_sr = self.prepared()
        self.assertEqual(out_cont["report_file"], prep_sr["last_received"]["report_file"])
        self.assertEqual(out_cont["report_file"], prep_sr.get("prior_report"))
        self.assertEqual("replace", prep_sr["reader_mode"])
        self.assertNotEqual(out_cont["report_file"], out_sr["report_file"])
        self.assertIn("更换隔离读者", out_sr["dispatch_text"])

        # 4) 完成 replace 报告 rep5 后同材料带 --reader-mode continue 复用：reused 保持原 reader_mode='replace' 且 dispatch 自洽
        rep5 = self.root / out_sr["report_file"]
        rep5.parent.mkdir(parents=True, exist_ok=True)
        rep5.write_text(
            f"material_key: {out_sr['material_key']}\nconclusion: pass\nenhance_figures: none\n\n"
            "## 第一章首答\n\n新读者首读清晰。\n\n## 复核结论\n\n全篇复核通过。\n",
            encoding="utf-8",
        )
        p_reuse = self.run_node("review", "--action", "prepare", "--reader", "task", "--reader-mode", "continue")
        self.assertEqual(0, p_reuse.returncode, p_reuse.stdout + p_reuse.stderr)
        out_reuse = json.loads(next(l for l in p_reuse.stdout.splitlines() if l.lstrip().startswith("{")))
        self.assertTrue(out_reuse["reused"])
        self.assertEqual("replace", self.prepared()["reader_mode"])
        self.assertIn("这份材料已有可复用的审查结论", out_reuse["dispatch_text"])



if __name__ == "__main__":
    unittest.main()
