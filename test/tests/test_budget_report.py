# -*- coding: utf-8 -*-
"""budget_report 各指标的独立算例：合成小仓，预期值手算，不照抄实现。

仓的演变（有效行，`//` 注释不计）：
  base  hooks/a.mjs = A B C（另有一行注释）；skills/x.md = row1 row2；knowledge/k.md 不计量
  c1    a.mjs = A B2 C D                         → G2 X1
  c2    a.mjs = A C D；新增 skills/y.py 两行代码   → G2 X1
  工作区 x.md 第一行只改缩进                       → G1 X1，relocated 1
两端：base 5 行 → 工作区 7 行；endpoint G4 X2；invested G5 X3；churn G1 X1；总量峰值 7 首次出现在 c2。
包从 c1 起：invested G3 X2；endpoint 退出 B2（本版新增行）与 row1（基线保留行）各 1。
"""
import copy
import importlib.util
import subprocess
import tempfile
import unittest
from unittest import mock
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("budget_report", REPO / "test" / "scripts" / "budget_report.py")
br = importlib.util.module_from_spec(spec)
spec.loader.exec_module(br)


def run(root: Path, *args: str) -> str:
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args], cwd=root,
                          check=True, capture_output=True, text=True).stdout.strip()


def write(root: Path, rel: str, text: str) -> None:
    p = root / "extensions" / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8", newline="\n")


class SyntheticHistory(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        root = cls.root = Path(cls.tmp.name)
        run(root, "init", "-q")
        write(root, "hooks/a.mjs", "// 说明\nA\nB\nC\n")
        write(root, "skills/x.md", "row1\nrow2\n")
        write(root, "knowledge/k.md", "k1\nk2\n")
        run(root, "add", "-A"); run(root, "commit", "-qm", "base")
        cls.base = run(root, "rev-parse", "HEAD")
        write(root, "hooks/a.mjs", "// 说明\nA\nB2\nC\nD\n")
        run(root, "commit", "-qam", "c1")
        cls.c1 = run(root, "rev-parse", "HEAD")
        write(root, "hooks/a.mjs", "// 说明\nA\nC\nD\n")
        write(root, "skills/y.py", '"""doc"""\nx = 1\ny = 2\n')
        run(root, "add", "-A"); run(root, "commit", "-qm", "c2")
        cls.c2 = run(root, "rev-parse", "HEAD")
        write(root, "skills/x.md", "  row1\nrow2\n")
        cls.ledger = root / "ledger.yaml"
        cls.ledger.write_text(yaml.safe_dump({
            "release": {"id": "t", "baseline_ref": cls.base, "control_g": 3},
            "requirement": {"status": "in_progress"},
            "categories": {"hooks_mjs": {"interim_ceiling": 4, "target": 3}},
            "total": {"interim_ceiling": 8, "target": 7},
            "packages": [
                {"id": "p", "start_ref": cls.c1, "approved_g": 2,
                 "scopes": {"钩子": ["hooks/*"], "技能": ["skills/*"]}},
                {"id": "p-ok", "start_ref": cls.c1, "approved_g": 2,
                 "confirmations": [{"band": "125–150%", "by": "reviewer", "at": "2026-10-25"}]},
                {"id": "p-no-by", "start_ref": cls.c1, "approved_g": 2,
                 "confirmations": [{"band": "125–150%", "at": "2026-10-25"}]},
                {"id": "p-blank-by", "start_ref": cls.c1, "approved_g": 2,
                 "confirmations": [{"band": "125–150%", "by": "  ", "at": "2026-10-25"}]},
            ]}, allow_unicode=True), encoding="utf-8")
        cls.r = br.build(root, cls.ledger, None, br.WORKTREE, "p", None)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_package_r_band_x_origin_and_named_confirmation(self):
        """包原始基线、R 分档、端点与累计序列同出一份完整报告；签收须具名且可核——缺名、空白名、具名但不可核都不代签。

        起点是 setUpClass 里真实建仓、真实提交之后由生产入口算出的一份报告 self.r；不为同一结果另造第二份收集。
        """
        r = self.r
        t = r["totals"]
        self.assertEqual(5, t["base"]["total"])
        self.assertEqual({"hooks_mjs": 3, "prompts_md": 2, "scripts_py": 2}, {k: v for k, v in t["to"]["by_category"].items() if v})
        self.assertEqual(7, t["to"]["total"])
        e = r["endpoint"]
        self.assertEqual((4, 2, 1), (e["total"]["G"], e["total"]["X"], e["total"]["relocated"]))
        self.assertEqual((1, 1), (e["by_category"]["hooks_mjs"]["G"], e["by_category"]["hooks_mjs"]["X"]))
        self.assertEqual("added", e["files"]["skills/y.py"]["status"])
        self.assertEqual(1, e["total"]["files_added"])
        self.assertNotIn("knowledge/k.md", e["files"])
        self.assertEqual({"hooks", "skills"}, set(e["by_module"]))
        self.assertEqual([self.c1, self.c2, br.WORKTREE], [s["at"] for s in r["series"]])
        self.assertEqual([(2, 1), (2, 1), (1, 1)], [(s["total"]["G"], s["total"]["X"]) for s in r["series"]])
        self.assertEqual((5, 3), (r["invested"]["total"]["G"], r["invested"]["total"]["X"]))
        self.assertEqual({"G": 1, "X": 1}, r["churn"])
        self.assertEqual({"value": 7, "at": self.c2}, r["peak"]["total"])
        self.assertEqual({"value": 4, "at": self.c1}, r["peak"]["by_category"]["hooks_mjs"])
        c = r["control"]
        self.assertEqual({"id": "t", "G": 4, "control_g": 3, "delta": 1, "within": False}, c["version"])
        self.assertEqual(("interim_ceiling", True), (c["categories"]["hooks_mjs"]["bound_in_force"], c["categories"]["hooks_mjs"]["within"]))
        i = r["identity"]
        self.assertEqual(["extensions/skills/x.md"], i["uncommitted_counted"])
        self.assertEqual(4, i["delivered_files"]["total"])
        self.assertEqual(3, i["counted_files"]["total"])
        p = r["package"]
        self.assertEqual(self.c1, p["start_ref"])
        self.assertEqual((3, 2), (p["invested"]["total"]["G"], p["invested"]["total"]["X"]))
        self.assertEqual((1, 1), (p["endpoint"]["total"]["X_retained"], p["endpoint"]["total"]["X_version_added"]))
        self.assertEqual((1.5, "125–150%", True), (p["control"]["R"], p["control"]["band"], p["control"]["confirmation_missing"]))
        self.assertEqual("pending", p["control"]["review_status"])
        self.assertEqual((0, 1), (p["endpoint"]["by_scope"]["钩子"]["G"], p["endpoint"]["by_scope"]["钩子"]["X"]))
        self.assertEqual(3, p["invested"]["by_scope"]["技能"]["G"])
        # 交回读者实际读到的报告：包起点、累计与批准差额、X 来源拆分、R 分档、待复核与整版越线都在同一份里。
        md = br.markdown(r)
        self.assertIn(f"包 p（起点 {self.c1[:8]}）累计 invested G3，原批准 G 2，差额 +1", md)
        self.assertEqual((3, 2, 1, 1), (p["endpoint"]["total"]["G"], p["endpoint"]["total"]["X"],
                                         p["endpoint"]["total"]["X_retained"], p["endpoint"]["total"]["X_version_added"]))
        self.assertIn("端点 G3/X2（退出保留行 1、退出本版新增行 1）", md)
        self.assertIn("R=150.0%，125–150%", md)
        self.assertIn("待设计者复核", md)
        self.assertIn("整版 t endpoint G 实测 4，台账控制数 3，差额 +1", md)
        self.assertIn("G1 / X1；series 3 段", md)
        self.assertIn("未提交的计量文件：extensions/skills/x.md", md)
        # 分类级对照：同一份报告里每个分类的实测、在途/期末估计与差额都落在对照表上（越估与否按同一行显示，within 只是数据），
        # 生产完整性门只看计量守恒——带着越估数据的报告照常过门。
        for name, row in c["categories"].items():
            bound = row["target"] if row["bound_in_force"] == "target" else row["interim_ceiling"]
            self.assertEqual(row["within"], bound is None or row["actual"] <= bound, name)
            self.assertEqual(row["delta_to_bound"], None if bound is None else row["actual"] - bound, name)
        self.assertIn("| hooks_mjs | 3 | 4 | 3 | -1 | +0 | 4 | +0 |", md)
        self.assertIn("| total | 7 | 8 | 7 | -1 | +0 | 7 | -1 |", md)
        br.check(r)
        # 真实触发一次分类级越估：只换更紧的台账重算对照块，端点、峰值与包都取 self.r 的已有结果（只重读一次工作区快照，不重跑 build）。
        tight = yaml.safe_load(self.ledger.read_text(encoding="utf-8"))
        tight["categories"]["hooks_mjs"] = {"interim_ceiling": 2, "target": 1}
        tight["total"] = {"interim_ceiling": 6, "target": 5}
        over = br.control(tight, r["identity"]["base"], br.snapshot(self.root, br.WORKTREE, {}),
                          r["endpoint"], r["peak"], r["package"], self.root, None)
        self.assertTrue(all(row["within"] for row in c["categories"].values()), "正常台账下各分类都在估计内")
        over_rows = {name: row for name, row in over["categories"].items() if row["within"] is False}
        self.assertEqual({"hooks_mjs", "total"}, set(over_rows), "更紧的台账下没有触发预期的分类越估")
        self.assertTrue(all(row["delta_to_bound"] > 0 for row in over_rows.values()), over_rows)
        over_report = {**r, "control": over}
        over_md = br.markdown(over_report)
        self.assertIn("| hooks_mjs | 3 | 2 | 1 | +1 | +2 | 4 | +2 |", over_md)
        self.assertIn("| total | 7 | 6 | 5 | +1 | +2 | 7 | +1 |", over_md)
        br.check(over_report)
        for pid in ("p-no-by", "p-blank-by"):
            with self.subTest(pid):
                built = br.build(self.root, self.ledger, None, br.WORKTREE, pid, None)
                ctl = built["package"]["control"]
                self.assertEqual(("125–150%", True, []), (ctl["band"], ctl["confirmation_missing"], ctl["confirmations"]))
                self.assertIn("待设计者复核", br.markdown(built))
        named = br.build(self.root, self.ledger, None, br.WORKTREE, "p-ok", None)
        # 历史上的“具名”行缺少裁定、范围和交付身份，必须保留为历史而不代签。
        self.assertEqual("pending", named["package"]["control"]["review_status"])
        self.assertTrue(named["package"]["control"]["confirmation_missing"])
        self.assertEqual([], named["package"]["control"]["confirmations"])
        self.assertEqual(1, len(named["package"]["control"]["historical_confirmations"]))
        # 分类及整版超线是可见报告数据，不阻断报告生成。
        self.assertFalse(named["control"]["version"]["within"])
        self.assertIn("待设计者复核", br.markdown(named))
        # 合法变体：具名、裁定整包、绑定当前交付的确认照常签收（同一仓的另一包与端点，不是同一结果的第二份收集）。
        ledger = yaml.safe_load(self.ledger.read_text(encoding="utf-8"))
        ledger["packages"].append({
            "id": "p-signed", "start_ref": self.base, "approved_g": 3,
            "confirmations": [{"band": "125–150%", "decision": "approved", "scope": "package",
                               "by": "reviewer", "source": "plan review", "at_ref": self.c2}]})
        signed_ledger = self.root / "signed-ledger.yaml"
        signed_ledger.write_text(yaml.safe_dump(ledger, allow_unicode=True), encoding="utf-8")
        signed = br.build(self.root, signed_ledger, None, self.c2, "p-signed", None)
        sc = signed["package"]["control"]
        self.assertEqual(("125–150%", "confirmed", False), (sc["band"], sc["review_status"], sc["confirmation_missing"]))
        self.assertEqual(1, len(sc["confirmations"]))
        signed_md = br.markdown(signed)
        self.assertIn("当前交付已有具名预算裁定", signed_md)
        self.assertIn(f"reviewer 在 {self.c2[:8]} 的裁定依据见 `plan review`", signed_md)


class PackageConfirmationIdentity(unittest.TestCase):
    """整包签认只覆盖签认时的实际交付；文档提交可复用相同交付，业务字节变化不可代签。"""

    def build_case(self, record: dict, *, change_delivery: bool = False, invalid_ref: bool = False,
                   later_decisions: list[dict] | None = None):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            run(root, "init", "-q", "-b", "main")
            write(root, "hooks/a.mjs", "A\n")
            run(root, "add", "-A"); run(root, "commit", "-qm", "start")
            start = run(root, "rev-parse", "HEAD")
            # G=3。实际在途 R 将达到 150%（分母 2），使本例需要具名复核。
            write(root, "hooks/a.mjs", "A\nB\nC\nD\n")
            run(root, "commit", "-qam", "candidate")
            reviewed = run(root, "rev-parse", "HEAD")
            (root / "doc").mkdir()
            (root / "doc" / "review.md").write_text(
                "Decision recorded outside the delivered extension.\n", encoding="utf-8")
            run(root, "add", "doc/review.md")
            run(root, "commit", "-qm", "record review decision in docs")
            signed = {"decision": "approved", "scope": "package", "band": "125–150%",
                      "at_ref": reviewed, "by": "designer", "source": "plan review", **record}
            decisions = [signed]
            decisions.extend({**signed, **item, "at_ref": item.get("at_ref", reviewed)}
                             for item in (later_decisions or []))
            if invalid_ref:
                signed["at_ref"] = "not-a-commit"
            if change_delivery:
                # 同样三行新增，内容不同：工作量相等，签认绑定的交付身份已变。
                write(root, "hooks/a.mjs", "A\nX\nY\nZ\n")
            ledger = root / "ledger.yaml"
            ledger.write_text(yaml.safe_dump({
                "release": {"id": "t", "baseline_ref": start, "control_g": 10},
                "requirement": {"status": "in_progress"},
                "packages": [{"id": "p", "start_ref": start, "approved_g": 4 if change_delivery else 2,
                              "confirmations": decisions}]}, allow_unicode=True), encoding="utf-8")
            report = br.build(root, ledger, None, br.WORKTREE, "p", None)
            self.assertEqual(6 if change_delivery else 3, report["package"]["invested"]["total"]["G"])
            return report["package"]["control"]

    def test_same_size_business_change_cannot_reuse_signature(self):
        # 同一交付树签署后先提交 docs-only：交付身份保留，签名照常有效。
        kept = self.build_case({})
        self.assertEqual(("125–150%", "confirmed", False),
                         (kept["band"], kept["review_status"], kept["confirmation_missing"]))
        self.assertEqual(1, len(kept["confirmations"]))
        # 再做等大小内容替换：签认绑定的交付身份已变，不可复用。
        c = self.build_case({}, change_delivery=True)
        self.assertEqual(("125–150%", "pending", True),
                         (c["band"], c["review_status"], c["confirmation_missing"]))
        self.assertEqual([], c["confirmations"])
        # 同一签收记录误填作用域或缺签名字段：看到待复核，不代签。
        wrong_scope = self.build_case({"scope": "step"})
        self.assertEqual(("pending", True, []), (wrong_scope["review_status"], wrong_scope["confirmation_missing"], wrong_scope["confirmations"]))
        blank_by = self.build_case({"by": ""})
        self.assertEqual(("pending", True, []), (blank_by["review_status"], blank_by["confirmation_missing"], blank_by["confirmations"]))
        blank_source = self.build_case({"source": ""})
        self.assertEqual(("pending", True, []), (blank_source["review_status"], blank_source["confirmation_missing"], blank_source["confirmations"]))
        rejected = self.build_case({"decision": "rejected"})
        self.assertEqual(("pending", True, []), (rejected["review_status"], rejected["confirmation_missing"], rejected["confirmations"]))
        pending_g = self.build_case({"pending_confirmation_g": 1})
        self.assertEqual(("pending", True, []), (pending_g["review_status"], pending_g["confirmation_missing"], pending_g["confirmations"]))
        overrun_g = self.build_case({"unapproved_overrun_g": 1})
        self.assertEqual(("pending", True, []), (overrun_g["review_status"], overrun_g["confirmation_missing"], overrun_g["confirmations"]))
        # 签名输入合同里的结构 ref 无效：正式报告入口给出可定位错误，不当成「没有签认」。
        with self.assertRaises(br.ReportError) as invalid_ref:
            self.build_case({}, invalid_ref=True)
        self.assertIn("at_ref 须为完整提交 SHA", str(invalid_ref.exception))

    def test_latest_rework_overrides_approval_and_later_approval_releases(self):
        rework = {"decision": "rework", "source": "review findings"}
        c = self.build_case({}, later_decisions=[rework])
        self.assertEqual("rework", c["review_status"])
        self.assertFalse(c["confirmation_missing"])
        self.assertEqual("rework", c["review_decision"]["decision"])

        c2 = self.build_case({}, later_decisions=[rework, {"decision": "approved", "source": "revised review"}])
        self.assertEqual("confirmed", c2["review_status"])
        self.assertEqual("revised review", c2["review_decision"]["source"])



class SecondParentBaseline(unittest.TestCase):
    """基线在合并进来的第二父链上：endpoint 照算，逐提交序列不适用；包起点按自己是否在 first-parent 链上判定。

      base0  hooks/a.mjs = A B
      m1     （主线）新增 skills/x.md = r1                 主线总量 3
      s1     （支线，自 base0）a.mjs = A B C               支线总量 3
      M      合并 s1 进主线：a.mjs = A B C，x.md = r1      总量 4
    以 s1 为基线到 M：endpoint G1（x.md 一行）X0；series/invested/peak 不适用。
    包从 m1 起：endpoint 与 invested 都是 G1 X0（C 一行）；包从 s1 起：前置不成立。
    """

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        root = cls.root = Path(cls.tmp.name)
        run(root, "init", "-q", "-b", "main")
        write(root, "hooks/a.mjs", "A\nB\n")
        run(root, "add", "-A"); run(root, "commit", "-qm", "base0")
        run(root, "checkout", "-qb", "side")
        write(root, "hooks/a.mjs", "A\nB\nC\n")
        run(root, "commit", "-qam", "s1")
        cls.s1 = run(root, "rev-parse", "HEAD")
        run(root, "checkout", "-q", "main")
        write(root, "skills/x.md", "r1\n")
        run(root, "add", "-A"); run(root, "commit", "-qm", "m1")
        cls.m1 = run(root, "rev-parse", "HEAD")
        run(root, "merge", "-q", "--no-ff", "-m", "M", "side")
        cls.merge = run(root, "rev-parse", "HEAD")
        cls.ledger = root / "ledger.yaml"
        cls.ledger.write_text(yaml.safe_dump({
            "release": {"id": "t", "baseline_ref": cls.s1, "control_g": 5},
            "requirement": {"status": "in_progress"},
            "packages": [{"id": "main-line", "start_ref": cls.m1, "approved_g": 10},
                         {"id": "side-line", "start_ref": cls.s1, "approved_g": 10}]}), encoding="utf-8")

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_endpoint_is_kept_and_the_series_is_not_applicable(self):
        r = br.build(self.root, self.ledger, None, self.merge, None, None)
        self.assertEqual((3, 4), (r["totals"]["base"]["total"], r["totals"]["to"]["total"]))
        self.assertEqual((1, 0), (r["endpoint"]["total"]["G"], r["endpoint"]["total"]["X"]))
        self.assertFalse(r["applicability"]["first_parent"])
        self.assertIn("invested 守恒检查", r["applicability"]["not_executed"])
        self.assertEqual((None, None, None, None), (r["series"], r["invested"], r["churn"], r["peak"]))
        self.assertIsNone(r["control"]["categories"]["total"]["peak"])
        self.assertEqual(1, r["control"]["version"]["G"])
        self.assertIn("不适用", br.markdown(r))


class DevopsBaseRelocationMetering(unittest.TestCase):
    """2.0.8 S02：base/ → devops/base/ 纯 1:1 搬迁在 endpoint 与 invested 上均计 G0/X0，真实增改/删除正常进入 G/X；并存副本的删除归属（X_retained / X_version_added）按现行 DevOps 树核。"""

    def test_pure_move_to_devops_base_is_zero_gx_while_edit_and_delete_are_counted(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            run(root, "init", "-q", "-b", "main")
            write(root, "base/package-manifest.yaml", "schema_version: '1.1'\nname: demo\n")
            write(root, "base/hooks/a.mjs", "const a = 1;\nconst b = 2;\n")
            write(root, "base/skills/story/SKILL.md", "# story\nline1\n")
            write(root, "base/skills/story/scripts/core/b.py", "x = 1\n")
            run(root, "add", "-A"); run(root, "commit", "-qm", "base_start")
            start = run(root, "rev-parse", "HEAD")

            # 纯 1:1 搬迁至 devops/base/
            (root / "extensions" / "devops").mkdir(parents=True)
            run(root, "mv", "extensions/base", "extensions/devops/base")
            run(root, "commit", "-qm", "pure_move")
            moved = run(root, "rev-parse", "HEAD")

            # 现行 DevOps 树里的真实重复：旧路径与 devops/base/ 副本同时存活，再各删一份（走分支，主线不动）
            run(root, "checkout", "-qb", "coexist")
            write(root, "base/hooks/a.mjs", "const a = 1;\nconst b = 2;\n")
            run(root, "add", "-A"); run(root, "commit", "-qm", "coexist")
            coexist = run(root, "rev-parse", "HEAD")
            (root / "extensions" / "devops" / "base" / "hooks" / "a.mjs").unlink()
            run(root, "add", "-A"); run(root, "commit", "-qm", "delete_added_copy")
            del_added = run(root, "rev-parse", "HEAD")
            run(root, "checkout", "-qb", "drop-old", coexist)
            (root / "extensions" / "base" / "hooks" / "a.mjs").unlink()
            run(root, "add", "-A"); run(root, "commit", "-qm", "delete_original_path")
            del_old = run(root, "rev-parse", "HEAD")
            run(root, "checkout", "-q", "main")

            ledger = root / "ledger.yaml"
            ledger.write_text(yaml.safe_dump({
                "release": {"id": "2.0.8", "baseline_ref": start, "control_g": 100},
                "requirement": {"status": "in_progress"},
                "packages": [{"id": "p", "start_ref": start, "approved_g": 100},
                             {"id": "coexist-pkg", "start_ref": coexist, "approved_g": 10}],
            }, allow_unicode=True), encoding="utf-8")

            r_move = br.build(root, ledger, start, moved, "p", None)
            self.assertEqual(r_move["totals"]["base"]["by_category"], r_move["totals"]["to"]["by_category"])
            self.assertEqual((0, 0), (r_move["endpoint"]["total"]["G"], r_move["endpoint"]["total"]["X"]))
            self.assertEqual((0, 0), (r_move["invested"]["total"]["G"], r_move["invested"]["total"]["X"]))

            # 改一条指令并删一个机制文件 → 正常进入 G/X
            write(root, "devops/base/skills/story/SKILL.md", "# story\nline1\nline2\n")
            (root / "extensions" / "devops" / "base" / "skills" / "story" / "scripts" / "core" / "b.py").unlink()
            run(root, "add", "-A"); run(root, "commit", "-qm", "real_edit_and_delete")
            edited = run(root, "rev-parse", "HEAD")

            r_edit = br.build(root, ledger, start, edited, "p", None)
            self.assertEqual((1, 1), (r_edit["endpoint"]["total"]["G"], r_edit["endpoint"]["total"]["X"]))
            self.assertEqual((1, 1), (r_edit["invested"]["total"]["G"], r_edit["invested"]["total"]["X"]))

            # 并存起点后删新增副本：X 全属本版新增，不重复认领原路径的基线来源
            r_added = br.build(root, ledger, start, del_added, "coexist-pkg", None)
            p_added = r_added["package"]["endpoint"]
            self.assertEqual((0, 2), (p_added["total"]["G"], p_added["total"]["X"]))
            self.assertEqual((0, 2), (p_added["total"]["X_retained"], p_added["total"]["X_version_added"]))
            self.assertEqual(0, p_added["files"]["devops/base/hooks/a.mjs"]["X_retained"])
            self.assertEqual(2, p_added["files"]["devops/base/hooks/a.mjs"]["X_version_added"])
            self.assertIn("退出保留行 0、退出本版新增行 2", br.markdown(r_added))
            # 并存起点后删原路径：X 属退出上一正式版保留行
            r_old = br.build(root, ledger, start, del_old, "coexist-pkg", None)
            p_old = r_old["package"]["endpoint"]
            self.assertEqual((0, 2), (p_old["total"]["G"], p_old["total"]["X"]))
            self.assertEqual((2, 0), (p_old["total"]["X_retained"], p_old["total"]["X_version_added"]))
            self.assertEqual(2, p_old["files"]["base/hooks/a.mjs"]["X_retained"])
            self.assertEqual(0, p_old["files"]["base/hooks/a.mjs"]["X_version_added"])
            self.assertIn("退出保留行 2、退出本版新增行 0", br.markdown(r_old))


if __name__ == "__main__":
    unittest.main()
