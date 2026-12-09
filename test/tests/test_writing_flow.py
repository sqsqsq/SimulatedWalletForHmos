"""成文流程的第两步是「统稿」——逐章渲染之后必须有一次通读全篇。

②③ 把整篇切成十次有界的小任务，代价是没有任何一步从头读到尾：同一件事在三章
各讲一遍、两句逐字重复、图连图没有承接、图题一章一个样子——每章单看都对，
合起来才看得出来。实测两份产物的重复与样式问题全部落在这个缺口上。

这里判三件事：
  ① 流程里真的有这一步（阶段说明与作业书都写着，且两处不打架）；
  ② 逐章维度里有「一处完整表述」这一维——统稿判不了的那部分交裁决者；
  ③ **没有**混进相似度 / 重复率 / 字数配额类的新判据——多形态重复只有通读的人能判，
     机器守既有的两条（同段重复、跨章同引文）就够，加指标只会逼出凑数的改写。
"""
from __future__ import annotations

import json
import re
import subprocess
import unittest
from pathlib import Path
from ext_workspace import DEV_EXT

REPO_ROOT = Path(__file__).resolve().parents[2]
SKILL = DEV_EXT / "base" / "skills" / "story"
CONTRACT = json.loads((SKILL / "contracts" / "story-chapters.json").read_text(encoding="utf-8"))


def read(rel: str) -> str:
    return (SKILL / rel).read_text(encoding="utf-8")


def read_ext(rel: str) -> str:
    """扩展根下的文件——任务包在 hooks 那边，与作业书不在同一棵子树。"""
    return (DEV_EXT / "base" / rel).read_text(encoding="utf-8")


def section(guide: str, name: str) -> str:
    """按章名切出作业书的一节 —— **锁内容，不锁它排第几**。

    作业书按写章时机排，中间插一节、并两节都是正常的重排；用 `## 四、回看` 这种
    带序号的字面去定位，重排一次就红一片，而红的全是「序号变了」，不是内容丢了。
    章名本身仍然是锁：改名要连着改这里。
    """
    m = re.search(rf"^## [一二三四五六七八九十]+、{re.escape(name)}.*$", guide, re.M)
    assert m, f"作业书里没有「{name}」这一节"
    return guide[m.end():].split("\n## ", 1)[0]
















class TestFormHasOneSourceOfTruth(unittest.TestCase):
    """结构只有一处真源——两份说法迟早对不上，而没人保证会同步。

    必要结构在章节合同的 `structure` 里：chapter-contract 唯一解释，
    skeleton 章头与 check ⑪ 都从它走。作业书只留机器不判、要作者自己把关的几条。
    """




    def test_every_chapter_declares_its_boundary(self) -> None:
        """章头唯一化之后，boundary 是草稿章头与读者审查的合同数据，一章不能缺。"""
        import json
        contract = json.loads((SKILL / "contracts" / "story-chapters.json")
                              .read_text(encoding="utf-8"))
        for ch in contract["chapters"]:
            self.assertTrue(str(ch.get("boundary", "")).strip(),
                            f"{ch['id']} 没有细则主责——章头的「完整细则主责」从它渲染")
            self.assertFalse(str(ch["boundary"]).startswith("讲"),
                             f"{ch['id']} 的分工写成了本章职责，会被改写成开场白")
            self.assertTrue(ch.get("questions"), f"{ch['id']} 没有读者问题")





if __name__ == "__main__":
    unittest.main()




class NumbersAndSourcesAreOneDuty(unittest.TestCase):
    """数值连同单位与条件、来源指得回去、引文与模板残文：作者页写一处，语义归审查，机器不按单位白名单判。"""

    GUIDE = read("phases/story-write.md")
    STORY_CHECK = (SKILL / "scripts/core/story-check.mjs").resolve().as_uri()
    STORY_DOC = (SKILL / "scripts/core/story-doc.mjs").resolve().as_uri()
    CONTEXT = (SKILL / "scripts/core/story/context.mjs").resolve().as_uri()

    #: 中性业务的合法写法：换算、按条件不同的时限、比例写明分母、有出处的业务引文
    LEGAL = (
        "单个附件上限 2 MiB，即 2048 KiB，超过时提交页提示换小一些的文件。\n\n"
        "前台等待 10 秒仍无结果时提示稍后查看；后台同步 60 秒内没有回执的，记为结果未知，由下一次查询确认。\n\n"
        "预约转化率按提交预约的人数除以进入预约页的人数计，观察窗口为上线后 30 天。\n\n"
        "> 评审会上产品负责人说：「超过 2 MiB 的附件先拒收，后面再看要不要放宽。」\n"
    )

    def node(self, script: str) -> str:
        proc = subprocess.run(["node", "--input-type=module", "-e", script],
                              capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
        self.assertEqual(0, proc.returncode, proc.stderr)
        return proc.stdout

    def test_legal_number_forms_and_business_quotes_pass_the_redlines(self) -> None:
        """红线只看形态：合法的换算、按条件不同的时限、比例分母与业务引文不该被拦。"""
        import tempfile  # noqa: PLC0415
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            fr = root / "doc" / "features" / "WF901"
            (fr / "AR" / "story-src").mkdir(parents=True)
            (root / "doc" / "extensions").mkdir(parents=True, exist_ok=True)
            (root / "doc" / "extensions" / "manifest.yaml").write_text('schema_version: "2.0"\nkind: host\nplugins:\n  devops:\n    enabled: true\n', encoding="utf-8")
            (root / "doc" / "extensions" / "devops" / "knowledge").mkdir(parents=True, exist_ok=True)
            (root / "doc" / "extensions" / "devops" / "knowledge" / "manifest.yaml").write_text("entries: []\n", encoding="utf-8")
            (fr / "AR" / "story-src" / "state.json").write_text(json.dumps({"schema": 1, "feature": "WF901"}), encoding="utf-8")
            (fr / "AR" / "story.md").write_text(f"# WF901 测试\n\n## 背景\n\n{self.LEGAL}\n", encoding="utf-8")
            hits = self.node(
                f"const sc = await import({json.dumps(self.STORY_CHECK)});"
                f"const d = await import({json.dumps(self.STORY_DOC)});"
                f"const c = await import({json.dumps(self.CONTEXT)});"
                f"const ctx = c.requirementContext({json.dumps(str(root))}, {json.dumps(str(fr))}, {json.dumps(CONTRACT)});"
                "const r = sc.storyCheck(ctx, { registration: false, draft: true });"
                f"const redline = r.problems.filter(p => /红线|工程标识|规约编号|文档坐标|仓内路径|占位符/.test(p));"
                f"process.stdout.write(JSON.stringify([...redline, ...d.placeholderProblems({json.dumps(self.LEGAL)})]));")
            self.assertEqual([], json.loads(hits))

    def test_template_residue_is_caught_and_semantic_residue_left_to_review(self) -> None:
        """`{{…}}` 是形态，机器拦；「请在此处填写」这类说明是语义，交审查，机器不按字句判。"""
        out = json.loads(self.node(
            f"const d = await import({json.dumps(self.STORY_DOC)});"
            "process.stdout.write(JSON.stringify(d.placeholderProblems('上限 {{填写阈值}}。\\n> 请在此处填写会议结论。')));"))
        self.assertEqual(1, len(out), out)
        self.assertIn("{{填写阈值}}", out[0])

