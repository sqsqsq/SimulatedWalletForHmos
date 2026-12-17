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
        cls.ledger = root / br.LEDGER
        cls.ledger.parent.mkdir(parents=True)
        test_dir = root / "test" / "tests"
        test_dir.mkdir()
        for name in ("test_a.py", "test_x.py"):
            (test_dir / name).touch()
        cls.ledger.write_text(yaml.safe_dump({
            "release": {"id": "t", "baseline_ref": cls.base, "control_g": 3},
            "active_review": {"source": "doc/plan/example.md", "base": cls.c1, "steps": {
                "S02": {"paths": ["hooks/*.mjs"], "G": [1, 2], "X": [2, 2],
                        "first": "test/tests/test_a.py::TestIssue::test_first"},
                "S03": {"paths": ["skills/x.md"], "G": [2, 3], "X": [1, 1],
                        "first": "test/tests/test_x.py::TestIssue::test_first"},
            }},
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
        cls.clean_delta = br.verification_delta(root)
        cls.zero_delta = br.verification_delta(root, cls.c2)
        write(root, "skills/x.md", "  row1\nrow2\n")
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
        clean = self.clean_delta
        self.assertEqual((self.c1, self.c2, 1), (clean["base"], clean["to"], clean["net"]))
        self.assertEqual((0, {}), (self.zero_delta["net"], self.zero_delta["files"]))
        self.assertEqual("no_changes", self.zero_delta["review"]["status"])
        self.assertEqual({}, self.zero_delta["review"]["steps"])
        self.assertEqual({"base": self.c1, "to": br.WORKTREE, "G": 2, "X": 1, "net": 1},
                         self.zero_delta["review"]["cumulative"])
        self.assertEqual(clean["delivery_sha256"], self.zero_delta["delivery_sha256"])
        clean_review = clean["review"]
        self.assertEqual("single_step", clean_review["status"])
        self.assertNotIn("cumulative", clean_review)
        self.assertEqual(["skills/y.py"], clean_review["unmapped_paths"])
        self.assertEqual({"G": 2, "X": 0, "net": 2}, clean_review["unmapped_actual"])
        s02 = clean_review["steps"]["S02"]
        self.assertEqual(["hooks/a.mjs"], s02["matched_paths"])
        self.assertEqual(["hooks/a.mjs"], s02["measured_paths"])
        self.assertEqual({"G": 0, "X": 1, "net": -1}, s02["actual"])
        self.assertIn("唯一归属文件的退出少于原估，核未归属改动、原职责的消费者和旧入口是否已迁移。",
                      br.step_review_lines(clean_review))
        worktree = br.verification_delta(self.root)
        self.assertEqual((self.c2, br.WORKTREE, 0, 1, ["skills/x.md"]),
                         (worktree["base"], worktree["to"], worktree["net"], worktree["relocated"],
                          list(worktree["files"])))
        self.assertEqual(r["review"], worktree["review"])
        self.assertEqual({"base": self.c1, "to": br.WORKTREE, "G": 3, "X": 2, "net": 1}, r["review"]["cumulative"])
        self.assertEqual({"S03"}, set(worktree["review"]["steps"]))
        self.assertEqual(r["identity"]["delivered_files"]["sha256"], worktree["delivery_sha256"])
        self.assertNotEqual(clean["delivery_sha256"], worktree["delivery_sha256"])
        step = worktree["review"]["steps"]["S03"]
        self.assertEqual({"G": [2, 3], "X": [1, 1], "net": [1, 2]}, step["estimate"])
        self.assertEqual({"G": -1, "X": 0, "net": -1}, step["difference"])
        self.assertEqual({"path": "skills/x.md", "G": 1, "X": 1}, step["largest_change"])
        self.assertIn("`test/tests/test_x.py::TestIssue::test_first`", br.markdown(r))
        across = br.verification_delta(self.root, self.c1)["review"]
        self.assertEqual("multiple_steps", across["status"])
        self.assertEqual({"G": 0, "X": 1, "net": -1}, across["steps"]["S02"]["actual"])
        self.assertNotIn("difference", across["steps"]["S02"])
        self.assertEqual(["skills/y.py"], across["unmapped_paths"])
        overlapping = br.load_ledger(self.root, self.ledger)
        overlapping["active_review"]["steps"]["S03"]["paths"].append("hooks/a.mjs")
        with mock.patch.object(br, "load_ledger", return_value=overlapping):
            shared = br.verification_delta(self.root, self.c1)["review"]
        self.assertEqual({"hooks/a.mjs": ["S02", "S03"]}, shared["shared_paths"])
        self.assertEqual({"G": 0, "X": 1, "net": -1}, shared["shared_actual"])
        self.assertEqual(["hooks/a.mjs"], shared["steps"]["S02"]["matched_paths"])
        self.assertEqual([], shared["steps"]["S02"]["measured_paths"])
        self.assertEqual(["skills/x.md"], shared["steps"]["S03"]["measured_paths"])
        self.assertIn("多义文件 G0/X1/净-1。", br.step_review_lines(shared))
        explicit = br.verification_delta(self.root, self.base)
        self.assertEqual((self.base, br.WORKTREE, 2, e["files"]),
                         (explicit["base"], explicit["to"], explicit["net"], explicit["files"]))
        self.assertEqual("outside_active_review", explicit["review"]["status"])
        self.assertEqual(r["review"]["cumulative"], explicit["review"]["cumulative"])
        self.assertEqual({}, explicit["review"]["steps"])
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
        self.assertIn(f"本轮累计端点差分（{self.c1[:8]} → {br.WORKTREE}）G3/X2/净+1", md)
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
        wt_snap = br.snapshot(self.root, br.WORKTREE, {})
        with self.assertRaisesRegex(br.ReportError, r"未批量准备有效行.*hooks/a\.mjs"):
            wt_snap.rows("hooks/a.mjs")
        br.prepare_js_rows([wt_snap])
        over = br.control(tight, r["identity"]["base"], wt_snap,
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

        with self.subTest("重复首节点、重复步骤和首节点文件找不到时定位台账"):
            text = "active_review:\n  steps:\n    S07:\n      first: test/tests/test_a.py::TestIssue::test_first\n"
            bad_ledger = self.root / "bad-ledger.yaml"
            bad_ledger.write_text(text + "      first: test/tests/test_x.py::TestIssue::test_first\n", encoding="utf-8")
            with self.assertRaisesRegex(br.ActiveReviewError, r"bad-ledger\.yaml:5 重复定义 active_review\.steps\.S07\.first"):
                br.load_ledger(self.root, bad_ledger)
            bad_ledger.write_text(text + "    S07:\n      first: test/tests/test_x.py::TestIssue::test_first\n", encoding="utf-8")
            with self.assertRaisesRegex(br.ActiveReviewError, r"bad-ledger\.yaml:5 重复定义 active_review\.steps\.S07"):
                br.load_ledger(self.root, bad_ledger)
            bad_ledger.write_text(text.replace("test_a.py", "test_missing.py"), encoding="utf-8")
            with self.assertRaisesRegex(br.ActiveReviewError, r"active_review\.steps\.S07\.first.*test/tests/test_missing\.py"):
                br.load_ledger(self.root, bad_ledger)

        with self.subTest("Acorn 块注释剥离保留字符串与模板中的路径通配符，并对缺包与坏语法报错"):
            sample_js = (
                "#!/usr/bin/env node\n"
                "// 整行注释应退\n"
                "const pattern = 'docs/**';\n"
                "/* 中文多行块注释第一行\n"
                "   块注释第二行 */\n"
                "const label = `前缀/*模板内非注释*/中文${pattern}`;\n"
                "const closeToken = '*/'; /* 行尾块注释 */\n"
                "export const keep = [pattern, label, closeToken];\n"
            )
            snap = br.Snapshot("sample", {"hooks/mixed.mjs": sample_js.encode("utf-8")})
            br.prepare_js_rows([snap])
            self.assertEqual([
                "#!/usr/bin/env node",
                "const pattern = 'docs/**';",
                "const label = `前缀/*模板内非注释*/中文${pattern}`;",
                "const closeToken = '*/'; ",
                "export const keep = [pattern, label, closeToken];",
            ], snap.rows("hooks/mixed.mjs"))
            bad_snap = br.Snapshot("broken", {"hooks/bad.mjs": b"const x = (;\n"})
            with self.assertRaisesRegex(br.ReportError, r"broken:extensions/hooks/bad\.mjs"):
                br.prepare_js_rows([bad_snap])
            missing_snap = br.Snapshot("missing-pkg", {"hooks/ok.mjs": b"export const a = 1;\n"})
            with self.assertRaisesRegex(br.ReportError, r"missing_package"):
                br.prepare_js_rows([missing_snap], harness_pkg=self.root / "nonexistent" / "package.json")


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


if __name__ == "__main__":
    unittest.main()
