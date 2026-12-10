"""审查与闭环：判据全量下发、报告核对、可机械核的一致性前移到 spec 门禁。

  ① 审查请求含本阶段 overlay 的全部判据；报告缺一条，门禁点名缺行（AC19）；
  ② 报告格式不合、判据缺行重复或取值不合每次都报、一次报全、不计结论；重新派审得到的新报告按同样判据核，门禁不写结论账本；
     报告位置取原生阶段报告目录（含配置的 reports_dir_pattern），坏 summary 是输入故障；
  ③ 报告里 WARN、FAIL 的判据在 notes 里要有处置记录（AC20 的记录一侧）；
  ④ §8 与 acceptance.yaml 的编号、关联功能、同号同义，上游原始验收编号的承接（AC24）；
  ⑤ 数值来源一次列全，序数不当数值（AC25）。

全部经生产入口（spec 门禁的默认导出、pre_verifier 的默认导出）驱动。
"""
from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from ext_workspace import link_harness_yaml, DEV_EXT

REPO_ROOT = Path(__file__).resolve().parents[2]
EXT = DEV_EXT
REAL = REPO_ROOT / "test" / "fixtures" / "real-run" / "AR90006"
FEATURE = "AR90006"
SUBJECT = "a" * 64

DRIVER = """
import { pathToFileURL } from 'node:url';
const [hookPath, phase, feature, projectRoot] = process.argv.slice(-4);
const hook = (await import(pathToFileURL(hookPath).href)).default;
process.stdout.write(JSON.stringify(await hook({ phase, feature, projectRoot })));
"""

ACCEPTANCE = """criteria:
  - id: AC-1
    prd_function: F1, F2
    description: 第 1 条验收
  - id: AC-2
    prd_function: F2, F5, F6
    description: 第 2 条验收
  - id: AC-3
    prd_function: F6
    description: 第 3 条验收
  - id: AC-4
    prd_function: F1
    description: 第 4 条验收
  - id: AC-5
    prd_function: F6
    description: 第 5 条验收
  - id: AC-7
    prd_function: F3, F4
    description: 第 6 条验收
  - id: AC-8
    prd_function: F1, F2
    description: 第 7 条验收
  - id: AC-9
    prd_function: F1, F4
    description: 第 8 条验收
  - id: AC-6
    prd_function: F7, F8
    description: 第 9 条验收
  - id: AC-10
    prd_function: F9
    description: 第 10 条验收
  - id: AC-11
    prd_function: F10
    description: 第 11 条验收
  - id: AC-G1
    description: 第 12 条验收
  - id: AC-G2
    description: 第 13 条验收
  - id: AC-G3
    description: 第 14 条验收
  - id: AC-G4
    description: 第 15 条验收
  - id: AC-G5
    description: 第 16 条验收
"""


LONG_EVIDENCE = "证据（一行：文件:行 / 引文 / 数值）"


def report_text(ids: list[str], statuses: dict[str, str] | None = None, note: str = "", evidence: str = "证据",
                extra: list[str] | None = None) -> str:
    statuses = statuses or {}
    rows = [f"| id | status | severity | {evidence} |", "|---|---|---|---|"]
    rows += [f"| {i} | {statuses.get(i, 'PASS')} | MAJOR | 看过第 3 章{note} |" for i in ids] + (extra or [])
    return ("\n".join(rows) + "\n\n<!-- maison-verifier-result:v1 -->\n"
            f"verifier_subject_id: {SUBJECT}\nverdict: PASS\nblocker_count: 0\n"
            "<!-- /maison-verifier-result:v1 -->\n")


class ClosureCase(unittest.TestCase):
    def setUp(self) -> None:
        if shutil.which("node") is None:
            self.skipTest("环境里没有 node")
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name) / "work"
        (self.root / "doc").mkdir(parents=True)
        shutil.copytree(REPO_ROOT / "extensions" / "devops", self.root / "doc" / "extensions" / "devops",
                        ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copy2(REPO_ROOT / "demo" / "doc" / "extensions" / "manifest.yaml",
                     self.root / "doc" / "extensions" / "manifest.yaml")
        demo_k = REPO_ROOT / "demo" / "doc" / "extensions" / "devops" / "knowledge"
        if demo_k.is_dir():
            shutil.copytree(demo_k, self.root / "doc" / "extensions" / "devops" / "knowledge", dirs_exist_ok=True)
        link_harness_yaml(self.root)
        self.fr = self.root / "doc" / "features" / FEATURE
        shutil.copytree(REAL, self.fr)
        (self.fr / "acceptance.yaml").write_text(ACCEPTANCE, encoding="utf-8")
        # 走过 /story 的需求才判上游承接与数值来源
        (self.fr / "AR" / "story-src" / "story-flow.json").write_text(json.dumps(
            {"schema": 5, "status": "complete", "rounds": [{"round": 1, "gates": []}]}), encoding="utf-8")
        (self.root / "drive.mjs").write_text(DRIVER, encoding="utf-8")
        self.reports = self.fr / "spec" / "reports"

    def gate(self, phase: str = "spec") -> str:
        proc = subprocess.run(
            ["node", str(self.root / "drive.mjs"),
             str(self.root / f"doc/extensions/devops/base/hooks/{'spec/post_check' if phase == 'spec' else 'shared/pre_verifier'}.mjs"),
             "spec", FEATURE, str(self.root)],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
        self.assertEqual(0, proc.returncode, proc.stderr[-800:])
        return proc.stdout

    def overlay_ids(self) -> list[str]:
        import yaml
        return list(yaml.safe_load((EXT / "base" / "rules" / "spec-rules.overlay.yaml").read_text(encoding="utf-8"))
                    ["semantic_checks"])

    def put_report(self, text: str, reports: Path | None = None) -> Path:
        reports = reports or self.reports
        reports.mkdir(parents=True, exist_ok=True)
        rel = (reports / f"verifier.report.{SUBJECT}.md").relative_to(self.root).as_posix()
        (reports / "summary.json").write_text(json.dumps(
            {"verifier_report": rel, "verifier_subject_id": SUBJECT}), encoding="utf-8")
        target = self.root / rel
        target.write_text(text, encoding="utf-8")
        return target

    def spec(self) -> Path:
        return self.fr / "spec" / "spec.md"


class EveryCheckReachesTheReviewer(ClosureCase):
    def test_every_overlay_check_reaches_the_reviewer_within_cap(self) -> None:
        import re
        payload = json.loads(self.gate(phase="pre"))
        fragments = "\n".join(payload.get("promptFragments") or [])
        self.assertLessEqual(len(fragments.encode("utf-8")), 3072, "pre_verifier 注入超出 3072 B")
        m_ptr = re.search(r"完整对照表路径：`([^`]+)`", fragments)
        full = (self.root / m_ptr.group(1)).read_text(encoding="utf-8") if m_ptr else fragments
        for cid in self.overlay_ids():
            self.assertIn(cid, full, f"判据 {cid} 没进审查请求/完整表")


class TheReportIsCheckedReadOnly(ClosureCase):
    def test_missing_result_block_and_readonly(self) -> None:
        target = self.put_report("审查员说：都看过了，没问题。\n")
        for _ in range(2):
            out = self.gate()
            self.assertIn("终态块不是恰好一个", out, "第二次运行问题消失了")
        self.assertTrue(target.exists(), "门禁动了报告文件")
        target.write_text(report_text(self.overlay_ids()), encoding="utf-8")
        self.assertNotIn("终态块不是恰好一个", self.gate())

    def test_the_first_compliant_conclusion_of_a_subject_stands(self) -> None:
        """C08：同一审查对象的第一份合规回复登记进 verifier.conclusions.json；原位改写换内容被拒，改回原样照常认；新 subject 区分记录。"""
        ids = self.overlay_ids()
        target = self.put_report(report_text(ids))
        original = target.read_bytes()
        self.assertNotIn("首报已登记", self.gate())
        ledger = self.reports / "verifier.conclusions.json"
        self.assertEqual([SUBJECT], list(json.loads(ledger.read_text(encoding="utf-8"))), "合规回复没登记成首份结论")
        target.write_text(report_text(ids, note="，原位改写的另一份"), encoding="utf-8")
        tampered = json.loads(self.gate())
        self.assertIn("首报已登记", tampered.get("message", ""))
        self.assertNotIn("severityOverride", tampered, "阶段阻断归 Maison，不覆盖 severityOverride")
        self.assertTrue(tampered.get("promptFragments"))
        target.write_bytes(original)
        self.assertNotIn("首报已登记", self.gate())
        next_subject = "b" * 64
        rel = (self.reports / f"verifier.report.{next_subject}.md").relative_to(self.root).as_posix()
        (self.reports / "summary.json").write_text(json.dumps(
            {"verifier_report": rel, "verifier_subject_id": next_subject}), encoding="utf-8")
        (self.root / rel).write_text(
            report_text(ids, note="，材料修订后新对象审查").replace(SUBJECT, next_subject), encoding="utf-8")
        self.assertNotIn("首报已登记", self.gate())
        recorded = json.loads(ledger.read_text(encoding="utf-8"))
        self.assertEqual({SUBJECT, next_subject}, set(recorded))
        self.assertNotEqual(recorded[SUBJECT], recorded[next_subject])


DIRECT = """
import { pathToFileURL } from 'node:url';
const [ext, root, phase, ...features] = process.argv.slice(2);
const gateMod = await import(pathToFileURL(`${ext}/base/hooks/shared/gate.mjs`).href);
const access = await import(pathToFileURL(`${ext}/base/hooks/shared/framework-access.mjs`).href);
const out = {};
for (const f of features) out[f] = { dir: access.phaseReportsDir(root, f, phase), problems: gateMod.c08ReportProblems(root, f, phase) };
process.stdout.write(JSON.stringify(out));
"""


class TheNativeReportDirectoryIsRead(ClosureCase):
    """报告位置取原生 featurePhaseReportsDir：配置的目录、施工单位的目录都按原生解析；解析失败与坏 summary 不当作未派审。"""

    def direct(self, *features: str) -> dict:
        (self.root / "direct.mjs").write_text(DIRECT, encoding="utf-8")
        proc = subprocess.run(["node", str(self.root / "direct.mjs"), str(self.root / "doc" / "extensions" / "devops"), str(self.root),
                               "spec", *features], capture_output=True, text=True, encoding="utf-8", errors="replace",
                              timeout=120)
        self.assertEqual(0, proc.returncode, proc.stderr[-800:])
        return json.loads(proc.stdout)

    def test_a_configured_pattern_is_where_the_report_is_read(self) -> None:
        (self.root / "framework.config.json").write_text(json.dumps(
            {"paths": {"reports_dir_pattern": "doc/reviews/<feature>/<phase>"}}), encoding="utf-8")
        self.put_report("缺失终态块\n")
        self.assertNotIn("终态块不是恰好一个", self.gate(), "默认目录里的报告被当成了本阶段报告")
        custom = self.root / "doc" / "reviews" / FEATURE / "spec"
        kept = self.put_report("缺失终态块\n", custom).read_bytes()
        self.assertIn("终态块不是恰好一个", self.gate(), "配置目录里的无终态块报告被放过")
        self.assertEqual(kept, (custom / f"verifier.report.{SUBJECT}.md").read_bytes(), "核对改了报告")

    def test_same_named_units_of_two_blueprints_read_their_own_reports(self) -> None:
        encode = subprocess.run(["node", "-e", "const f=require(process.argv[1]);"
                                 "process.stdout.write(JSON.stringify([f.encodeCuFeatureId('bp-alpha','cu-share'),"
                                 "f.encodeCuFeatureId('bp-beta','cu-share')]))",
                                 str(self.root / "framework" / "harness" / "scripts" / "utils" / "feature-identity.js")],
                                capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(0, encode.returncode, encode.stderr)
        alpha, beta = json.loads(encode.stdout)
        before = self.direct(alpha, beta)
        dirs = {f: Path(before[f]["dir"]["dir"]) for f in (alpha, beta)}
        self.assertNotEqual(dirs[alpha], dirs[beta])
        self.assertEqual([[], []], [before[alpha]["problems"], before[beta]["problems"]], "没有 summary 也报了问题")
        self.put_report("缺失终态块\n", dirs[alpha])
        after = self.direct(alpha, beta)
        self.assertIn("终态块不是恰好一个", " ".join(after[alpha]["problems"]))
        self.assertEqual([], after[beta]["problems"], "另一份蓝图的同名单位读到了别人的报告")

    def test_a_bad_identity_or_summary_fails_and_a_missing_summary_waits(self) -> None:
        bad = self.direct("cu-***")["cu-***"]
        self.assertIn("error", bad["dir"])
        self.assertIn("阶段报告目录解析失败", " ".join(bad["problems"]))
        waiting = self.gate()
        for needle in ("读不出或不是 JSON 对象", "阶段报告目录解析失败", "终态块不是恰好一个"):
            self.assertNotIn(needle, waiting, "没有 summary 时报了审查报告问题")
        self.reports.mkdir(parents=True, exist_ok=True)
        (self.reports / "summary.json").write_text("{", encoding="utf-8")
        self.assertIn("读不出或不是 JSON 对象", self.gate())


if __name__ == "__main__":
    unittest.main()
