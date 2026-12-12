# -*- coding: utf-8 -*-
"""verifier smoke 的离线判据：不启动 CLI，只锚「夹具与判定逻辑本身是不是可信的」。

真实实跑贵且慢，所以三件事必须先在离线锚死，否则实跑失败时分不清是被测对象的问题还是夹具的问题：

1. **回复表按 registry 的 portable 文案匹配**——匹配键必须在 `confirmation-registry.yaml` 里
   真实存在。写错一个字，实跑时那一关就永远不命中，表现为「模型卡在那儿不动」；
2. **未知确认停等，不盲答**——没有条目命中就停，这是「确认发生在正确时机」这条判据的地基；
3. **链路校验只认磁盘原件**，且每一种绑定不成立的形态都判 FAIL——只测 happy path 的话，
   实跑里一份没绑上的报告会被当成通过。

第 2 条由真实入口 `run_smoke.main(["run", …])` 的逐轮决策循环离线驱动核验：CLI 客户端按脚本回话、不起真实 CLI，
回复、停等与夹具失败的判定都由产品作出。
"""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[2]
SMOKE = REPO / "test" / "verifier-smoke"
REGISTRY = REPO / "demo" / "framework" / "skills" / "reference" / "confirmation-registry.yaml"

sys.path.insert(0, str(SMOKE))
import run_smoke  # noqa: E402

SUBJECT = "a" * 64
OTHER = "b" * 64


class SmokeFixture(unittest.TestCase):
    def test_unknown_confirmation_is_not_answered(self):
        """F1：smoke 宿主遇到叙述、夹具没预备的确认、feature 路径冲突时都不动作——不猜编号、不代答、不擅自清理。

        起点是真实入口 run_smoke.main(["run", …]) 的逐轮决策循环：模型文本取 confirmation-registry 的真实 portable 菜单
        （叙述一句没有菜单），是否回复、停等还是判夹具失败由产品作出；断言落在它写出的运行留痕和实际发回 CLI 的 prompt 上。
        """
        import contextlib
        import io
        from unittest import mock

        import tools.cli.api as cli_api
        from tools.cli.models import FailureKind, RunResult, RunStatus

        registry = yaml.safe_load(REGISTRY.read_text(encoding="utf-8"))
        entries = {item["id"]: item for group in registry.values() if isinstance(group, list)
                   for item in group if isinstance(item, dict) and "id" in item}

        def menu(entry_id: str) -> str:
            """registry 里这个确认点的真实编号菜单：模型照它发问。"""
            return " ".join(o.get("portable", "") for o in entries[entry_id].get("options", []))

        rules = run_smoke.load_replies()
        prepared = {rule.id for rule in rules}
        unknown_id = next(eid for eid in entries
                          if eid not in prepared and run_smoke.looks_like_question(menu(eid))
                          and not any(rule.match in menu(eid) for rule in rules))
        cli_cfg = yaml.safe_load((REPO / "test" / "config" / "test.yaml").read_text(encoding="utf-8"))["cli"]["configurations"][0]
        fixture_prompt = (run_smoke.FIXTURE / "prompt.md").read_text(encoding="utf-8")

        def drive(texts: list[str]) -> tuple[dict, list]:
            """按脚本让 CLI 逐轮回话，由真实入口跑完一轮 run；返回运行留痕与实际发给 CLI 的请求。"""
            requests: list = []
            queue = list(texts)

            class ScriptedCli:
                def __init__(self, *, runtime_root, **kwargs):
                    self.runtime_root = Path(runtime_root)

                def run(self, request, **kwargs):
                    requests.append(request)
                    return RunResult(run_id=f"w1-07-{len(requests)}", status=RunStatus.SUCCEEDED.value, exit_code=0,
                                     failure_kind=FailureKind.NONE.value, session_id="w1-07-session", duration_ms=0,
                                     final_text=queue.pop(0), timed_out=False, forced=False, run_dir=self.runtime_root)

            with tempfile.TemporaryDirectory() as td:
                ws = Path(td) / "ws"
                ws.mkdir()
                evidence = Path(td) / "evidence.json"
                with mock.patch.object(cli_api, "CliClient", ScriptedCli), contextlib.redirect_stdout(io.StringIO()):
                    code = run_smoke.main(["run", "--workspace", str(ws), "--cli-config", cli_cfg["id"],
                                           "--evidence", str(evidence)])
                self.assertEqual(0, code)
                payload = json.loads(evidence.read_text(encoding="utf-8"))
            return payload, requests

        # 1) 叙述不是提问：只回一句中性推进，不把编号当答案投出去；随后出现夹具没预备的确认点：停等，一个字都不再发。
        payload, requests = drive(["我已经读完需求，现在开始整理术语映射表。", menu(unknown_id)])
        self.assertEqual("unknown_question", payload["stop_reason"])
        self.assertEqual(["neutral", "none"], [t["reply_kind"] for t in payload["turns"]])
        self.assertEqual(["replied", "unknown_question"], [t["status"] for t in payload["turns"]])
        self.assertIsNone(payload["turns"][1]["reply_text"])
        self.assertEqual(fixture_prompt, requests[0].prompt)
        self.assertEqual((cli_cfg["name"], cli_cfg["model"], cli_cfg.get("profile")),
                         (requests[0].cli, requests[0].model, requests[0].profile))
        self.assertEqual(2, len(requests), "停等之后不该再向 CLI 发任何内容")
        self.assertEqual(payload["turns"][0]["reply_text"], requests[1].prompt)
        self.assertNotRegex(requests[1].prompt, r"^[1-9]$", "叙述被当成了编号答复")
        self.assertEqual("w1-07-session", requests[1].session_id)

        # 2) feature 路径冲突：判夹具失败并停手，不回复、不清理。
        payload, requests = drive([menu("spec.feature_path")])
        self.assertEqual("environment_or_fixture_failed", payload["stop_reason"])
        turn = payload["turns"][0]
        self.assertEqual(("none", "spec.feature_path", None, "fixture_failure"),
                         (turn["reply_kind"], turn["reply_id"], turn["reply_text"], turn["status"]))
        self.assertEqual(1, len(requests), "路径冲突时不该擅自动作")

        # 3) 合法变体：夹具预备过的确认点照常按登记的编号答复，直到遇上没预备的确认点才停。
        payload, requests = drive([menu("spec.terminology"), menu("spec.freeze"), menu("phase.next_step"),
                                   menu(unknown_id)])
        self.assertEqual("unknown_question", payload["stop_reason"])
        self.assertEqual(["spec.terminology", "spec.freeze", "phase.next_step", None],
                         [t["reply_id"] for t in payload["turns"]])
        self.assertEqual(["planned", "planned", "planned", "none"], [t["reply_kind"] for t in payload["turns"]])
        self.assertEqual(["1", "1", "2"], [t["reply_text"] for t in payload["turns"][:3]])
        self.assertEqual([fixture_prompt, "1", "1", "2"], [r.prompt for r in requests])

class SmokeChainVerification(unittest.TestCase):
    """verify() 只从磁盘原件重建链路——每种绑定不成立的形态都必须判 FAIL。

    报告由**调用方**原样写出，落点写在 `summary.verifier_report`：没有钩子代它发布，
    所以「谁发布的」「子会话是不是独立的」这两面在仓内没有对象了。
    留下的是三件仍然可核的事：落点声明了没有、那份 MD 写了没有、
    它的终态块认不认这一版产物。
    """

    def _ws(self, tmp, *, summary_subject=SUBJECT, landing: bool = True,
            report: str | None = None, request: bool = True):
        ws = tmp / "ws"
        reports = ws / "doc" / "features" / run_smoke.FEATURE / run_smoke.PHASE / "reports"
        reports.mkdir(parents=True, exist_ok=True)
        summary = {"schema_version": "2.0"}
        if summary_subject:
            summary["verifier_subject_id"] = summary_subject
        rel = (f"doc/features/{run_smoke.FEATURE}/{run_smoke.PHASE}/reports"
               f"/verifier.report.{summary_subject}.md")
        if landing and summary_subject:
            summary["verifier_report"] = rel
        (reports / "summary.json").write_text(json.dumps(summary), encoding="utf-8")
        if request and summary_subject:
            (reports / f"verifier.request.{summary_subject}.json").write_text("{}", encoding="utf-8")
        if report is not None:
            (ws / rel).write_text(report, encoding="utf-8")
        return ws

    @staticmethod
    def _good_report(subject=SUBJECT) -> str:
        return ("审查结论：通过。\n\n"
                "<!-- maison-verifier-result:v1 -->\n"
                f"verifier_subject_id: {subject}\n"
                "verdict: PASS\nblocker_count: 0\n"
                "<!-- /maison-verifier-result:v1 -->\n")

    def _ids(self, ws) -> dict:
        return {c["id"]: c["status"] for c in run_smoke.verify(ws, quiet=True)["checks"]}

    def test_a_bound_report_passes_the_binding_checks(self):
        with tempfile.TemporaryDirectory() as d:
            base = Path(d)
            self.assertEqual("FAIL", self._ids(self._ws(base / "no-subject", summary_subject=None))["request_generated"])
            self.assertEqual("FAIL", self._ids(self._ws(base / "mismatch", report=self._good_report(OTHER)))["subject_bound"])
            # 1) 没有落点：report_landing_declared FAIL（区别于有落点缺原件）
            no_landing = self._ids(self._ws(base / "no-landing", landing=False))
            self.assertEqual("FAIL", no_landing["report_landing_declared"])
            # 2) 声明了落点但无报告原件：report_landing_declared PASS，report_written FAIL
            no_file = self._ids(self._ws(base / "no-file"))
            self.assertEqual("PASS", no_file["report_landing_declared"])
            self.assertEqual("FAIL", no_file["report_written"])
            # 3) 完整绑定原件：五项链路检查全 PASS
            ids = self._ids(self._ws(base / "bound", report=self._good_report()))
            for cid in ("request_generated", "request_on_disk",
                        "report_landing_declared", "report_written", "subject_bound"):
                self.assertEqual("PASS", ids[cid], cid)


if __name__ == "__main__":
    unittest.main()
