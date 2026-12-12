# -*- coding: utf-8 -*-
"""实跑观测的三条事实链：度量读的是真事件、阶段只由证据推进、材料版本认不认得出补图。

对应 P8 / P10 / P9。三者都属于**测试域自己的账**——观测错了，后面每一轮的结论都建在错数上，
而且错得毫无信号：旧口径的「反复 FAIL 的 check」在任何一份真实事件流上恒为空，看上去就像
「没有反复失败」。

每个指标都配**能改变结果的正反样本**：只测「有数据时算得出」，测不出「没数据时会不会凭空造数」。
"""
import hashlib
import json
import re
from dataclasses import asdict
import shutil
import subprocess
import sys
import tempfile
import unittest

import yaml
from pathlib import Path
from urllib.parse import unquote
from ext_workspace import DEV_EXT

REPO = Path(__file__).resolve().parents[2]
SCRIPTS = REPO / "test" / "scripts"
STORY_SCRIPTS = DEV_EXT / "base" / "skills" / "story" / "scripts" / "core"
STORY_CLI = STORY_SCRIPTS / "story-cli.mjs"

sys.path.insert(0, str(SCRIPTS))
import measure_run  # noqa: E402
sys.path.insert(0, str(REPO))
from tools.cli.adapters import get_adapter  # noqa: E402
import phase_state  # noqa: E402


def _events(*records: dict) -> list[dict]:
    out = []
    for i, r in enumerate(records):
        base = {"seq": i, "timestamp": f"2026-09-02T10:{i:02d}:00", "type": "tool",
                "content": "", "tool_name": "bash", "tool_status": "completed",
                "tool_input": {}, "tool_output": None}
        base.update(r)
        out.append(base)
    return out


def _public_events(provider: str, runs: list[tuple[str, list[dict]]], *, minute: int = 0) -> list[dict]:
    """宿主原始事件经**当前中央 adapter** 投影成公共事件，再加 runner 写进 events.jsonl 的 run_id 与时刻。"""
    adapter = get_adapter(provider)
    out = []
    for run_id, raws in runs:
        for raw in raws:
            for event in adapter.parse(raw):
                record = asdict(event)
                record.update(run_id=run_id, timestamp=f"2026-10-20T10:{minute:02d}:00+00:00")
                out.append(record)
                minute += 1
    return out


def _dsh_call(call_id: str, tool: str, **tool_input) -> dict:
    return {"type": "tool_call", "callId": call_id, "tool": tool, "input": tool_input}


def _dsh_result(call_id: str, result: str, status: str = "completed") -> dict:
    return {"type": "tool_result", "callId": call_id, "status": status, "result": result}


def _real_gate_console(feature: str, checks: list[tuple[str, str, str, str]], project_root: Path) -> str:
    """Framework 的 printReportToConsole 实际打印的一轮门禁控制台回件：汇总与裁定由 buildScriptReport 按检查结果算出。"""
    rows = "[" + ",".join(
        f"check({json.dumps(cid)}, {json.dumps(status)}, {json.dumps(severity)}, {json.dumps(details)})"
        for cid, status, severity, details in checks) + "]"
    printer = ("const check = (id, status, severity, details) => ({ id, status, severity, details });"
               "const { buildScriptReport, printReportToConsole } = require('./scripts/utils/report-generator.ts');"
               f"printReportToConsole(buildScriptReport('spec', {json.dumps(feature)}, "
               f"process.argv[process.argv.length - 1], {rows}));")
    printed = subprocess.run(["node", "-r", "ts-node/register/transpile-only", "-e", printer, str(project_root)],
                             cwd=REPO / "demo" / "framework" / "harness", capture_output=True, text=True,
                             encoding="utf-8", errors="replace", timeout=300)
    if printed.returncode != 0:
        raise AssertionError(printed.stderr[-600:])
    return printed.stdout


def _image_result(path: Path) -> str:
    """DSH read_image 成功服务一张真实 PNG 时的返回形态：路径、类型与按实际字节算出的尺寸。"""
    data = path.read_bytes()
    width, height = int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big")
    return (f"<path>{path}</path>\n<type>image</type>\n<content>\n"
            f"image/png image, {width}x{height} px, {len(data)} bytes\n</content>")


class MaterialVersionSeesSupplements(unittest.TestCase):
    """只补图片算不算新材料版本 —— 图片进来的两条路（单独的界面图、文档内嵌图）都要算。"""

    def _root(self) -> Path:
        d = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, d, True)
        feature = d / "doc" / "features" / "MV90001"
        self._put(feature, {"prd.md": ("正文一字不改".encode("utf-8"), "RR")})
        return feature

    @staticmethod
    def _docx(*images: bytes) -> bytes:
        """最小 docx：一段正文，按顺序内嵌给定的图。"""
        import io  # noqa: PLC0415
        import zipfile  # noqa: PLC0415
        blips = "".join(f'<w:p><w:r><w:drawing><a:blip xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"'
                        f' r:embed="rId{i}"/></w:drawing></w:r></w:p>' for i in range(1, len(images) + 1))
        rels = "".join(f'<Relationship Id="rId{i}" Type="http://schemas.openxmlformats.org/officeDocument/2006/'
                       f'relationships/image" Target="media/image{i}.png"/>' for i in range(1, len(images) + 1))
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr("word/document.xml",
                        '<?xml version="1.0"?><w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
                        ' xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
                        f'<w:body><w:p><w:r><w:t>补充稿</w:t></w:r></w:p>{blips}</w:body></w:document>')
            zf.writestr("word/_rels/document.xml.rels",
                        '<?xml version="1.0"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                        f'{rels}</Relationships>')
            for i, data in enumerate(images, start=1):
                zf.writestr(f"word/media/image{i}.png", data)
        return buf.getvalue()

    @staticmethod
    def _put(feature: Path, files: dict[str, tuple[bytes, str]]) -> None:
        """把原件放进来源收件箱，经产品的导入形成材料版本。"""
        inbox = feature / "inbox"
        inbox.mkdir(parents=True, exist_ok=True)
        for rel, (data, _) in files.items():
            (inbox / rel).write_bytes(data)
        cls_path = inbox / ".classify.json"
        existing = json.loads(cls_path.read_text(encoding="utf-8")) if cls_path.is_file() else {}
        existing.update({rel: cls for rel, (_, cls) in files.items()})
        cls_path.write_text(json.dumps(existing), encoding="utf-8")
        proc = subprocess.run(
            ["node", str(STORY_CLI), "import", "--feature", feature.name, "--project-root", str(feature.parents[2])],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120,
        )
        if proc.returncode != 0:
            raise RuntimeError(f"import 失败：{proc.stdout}\n{proc.stderr}")

    def _fingerprint(self, feature: Path) -> str:
        mat = feature / "AR" / "story-src" / "materials.json"
        return json.loads(mat.read_text(encoding="utf-8"))["digest"] if mat.is_file() else ""

    def test_text_image_and_docx_supplement_advance_material_version(self):
        """正文改写、新增界面图、或 docx 只多一张内嵌图，均刷新材料版本指纹。"""
        root_txt = self._root()
        before_txt = self._fingerprint(root_txt)
        self._put(root_txt, {"prd.md": ("正文改了".encode("utf-8"), "RR")})
        self.assertNotEqual(before_txt, self._fingerprint(root_txt))

        root_img = self._root()
        before_img = self._fingerprint(root_img)
        self._put(root_img, {"flow.png": (b"PNG", "UX")})
        self.assertNotEqual(before_img, self._fingerprint(root_img))

        root_doc = self._root()
        self._put(root_doc, {"supp.docx": (self._docx(b"PNG1"), "IMAGES")})
        before_doc = self._fingerprint(root_doc)
        self._put(root_doc, {"supp.docx": (self._docx(b"PNG1", b"PNG2"), "IMAGES")})
        self.assertNotEqual(before_doc, self._fingerprint(root_doc), "只补图片没有形成新材料版本")


class GateConclusionsAreCountedByKind(unittest.TestCase):
    """同一调用结果派生按种类的门禁结论：harness 与 story_register 分计；没结果、冲突或截断记判不了；
    原生 harness 的失败轮数保持原义，登记成功不算失败。"""

    def measure(self, events: list[dict]) -> dict:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "events.jsonl"
            path.write_text("\n".join(json.dumps(e, ensure_ascii=False) for e in events) + "\n", encoding="utf-8")
            return measure_run.measure(path)

    def test_gate_conclusions_are_counted_by_kind_and_unknown_when_truncated(self) -> None:
        """真实门回件走同一汇总：harness 控制台形态由 Framework 的 report-generator 按检查结果实际打印，
        其它种类取产品 story-cli 在真实工程上的实际回件；按种类与 fail ID 计数，PASS 是真零，
        未运行与截断记判不了，截断有同一原生调用原件时按原件补齐。"""
        if shutil.which("node") is None:
            self.skipTest("环境里没有 node")
        from ext_workspace import DEV_EXT_ROOT, link_harness_yaml  # noqa: PLC0415

        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp) / "p"
            (project / "doc/features/GATE90001/AR").mkdir(parents=True)
            (project / "doc/features/GATE90001/AR/story.md").write_text(
                "# GATE90001\n\n## 1. 背景\n\n没有十章。\n", encoding="utf-8")
            shutil.copytree(DEV_EXT_ROOT, project / "doc/extensions")
            link_harness_yaml(project)

            # 1) harness 控制台回件：Framework 真实打印（汇总与裁定由 buildScriptReport 按检查结果算出）
            printer = (
                "const check = (id, status, severity, details) => ({ id, status, severity, details });"
                "const { buildScriptReport, printReportToConsole } = require('./scripts/utils/report-generator.ts');"
                "const root = process.argv[process.argv.length - 1];"
                "printReportToConsole(buildScriptReport('spec', 'GATE90001', root, ["
                "check('feature_to_acceptance', 'FAIL', 'BLOCKER', '功能清单有 3 项在验收标准里找不到对应 AC。'),"
                "check('verifier_provider_unavailable', 'FAIL', 'BLOCKER', '当前 adapter 未登记 interactive 模式的 verifier 能力。'),"
                "check('glossary_terms_used_in_body', 'WARN', 'MAJOR', '术语表有条目未在正文出现。'),"
                "check('spec_structure', 'PASS', 'BLOCKER', '')]));"
                "printReportToConsole(buildScriptReport('spec', 'GATE90001', root, ["
                "check('spec_structure', 'PASS', 'BLOCKER', ''),"
                "check('feature_to_acceptance', 'PASS', 'BLOCKER', '')]));")
            printed = subprocess.run(["node", "-r", "ts-node/register/transpile-only", "-e", printer, str(project)],
                                     cwd=REPO / "demo" / "framework" / "harness", capture_output=True, text=True,
                                     encoding="utf-8", errors="replace", timeout=300)
            self.assertEqual(0, printed.returncode, printed.stderr[-600:])
            head = "  Harness Script Report — "
            parts = printed.stdout.split(head)
            self.assertEqual(3, len(parts), printed.stdout[:400])
            gate_fail, gate_pass = head + parts[1], head + parts[2]
            self.assertIn("FAIL [BLOCKER] feature_to_acceptance", gate_fail)
            self.assertIn("Verdict: PASS", gate_pass)

            # 2) 其它种类的真实回件：产品 story-cli 在这个真实工程上实际执行；非零退出由宿主按原样追加标记
            # （review --check 的真实回件形态当前进不了按种类汇总，另行回报，本节点不把它算作已覆盖）
            cli = "doc/extensions/devops/base/skills/story/scripts/core/story-cli.mjs"

            def product(*args: str) -> tuple[str, str]:
                command = " ".join(["node", cli, *args])
                proc = subprocess.run(["node", cli, *args], cwd=project, capture_output=True, text=True,
                                      encoding="utf-8", errors="replace", timeout=300)
                self.assertIn('"ok":false', proc.stdout, f"{command} 的真实回件不是拒绝：{proc.stdout[:300]}")
                return command, f"{proc.stdout.strip()}\n[exit code: {proc.returncode}]"

            cmd_check, out_check = product("check", "--feature", "GATE90001", "--json")
            cmd_deliver, out_deliver = product("check", "--deliver", "--feature", "GATE90001", "--json")
            cmd_register, out_register = product("publish", "--register", "--feature", "GATE90001", "--json")

            # 3) 重读一份门禁控制台记录不是一轮门禁：真实读回刚才那份控制台文本
            shell = shutil.which("powershell") or shutil.which("pwsh")
            if shell is None:
                self.skipTest("环境里没有 PowerShell")
            saved = project / "doc/features/GATE90001/spec/reports/harness-console.txt"
            saved.parent.mkdir(parents=True)
            saved.write_text(gate_fail, encoding="utf-8")
            reread_cmd = "Get-Content doc/features/GATE90001/spec/reports/harness-console.txt"
            reread = subprocess.run([shell, "-NoProfile", "-Command", reread_cmd], cwd=project, capture_output=True,
                                    text=True, encoding="utf-8", errors="replace", timeout=120)
            self.assertIn("feature_to_acceptance", reread.stdout)

            # 4) 同一真实事件流：宿主原始事件经当前 adapter 投影；h3/h4 被宿主截断，h5 只有开始没有结果
            harness_cmd = "cd framework/harness; npx ts-node harness-runner.ts --phase spec --feature GATE90001"
            cut = gate_fail[:200]
            self.assertNotIn("FAIL [BLOCKER]", cut, "宿主截断点落在第一条检查之前才算「截断得判不了」")
            raws = [
                _dsh_call("h1", "pwsh", command=harness_cmd), _dsh_result("h1", gate_fail + "\n[exit code: 1]"),
                _dsh_call("h2", "pwsh", command=harness_cmd), _dsh_result("h2", gate_pass),
                _dsh_call("h3", "pwsh", command=harness_cmd),
                {"type": "tool_result", "callId": "h3", "status": "completed", "result": cut, "truncated": True},
                _dsh_call("h4", "pwsh", command=harness_cmd),
                {"type": "tool_result", "callId": "h4", "status": "completed", "result": cut, "truncated": True},
                _dsh_call("h5", "pwsh", command=harness_cmd),
                _dsh_call("reread", "pwsh", command=reread_cmd), _dsh_result("reread", reread.stdout),
                _dsh_call("sc", "pwsh", command=cmd_check), _dsh_result("sc", out_check),
                _dsh_call("dl", "pwsh", command=cmd_deliver), _dsh_result("dl", out_deliver),
                _dsh_call("rg", "pwsh", command=cmd_register), _dsh_result("rg", out_register),
            ]
            run = project / "run"
            run.mkdir()
            events = _public_events("dsh", [("run-a", raws)])
            (run / "events.jsonl").write_text(
                "\n".join(json.dumps(e, ensure_ascii=False) for e in events) + "\n", encoding="utf-8")
            # h4 的同一原生调用保全了完整结果（公共事件那一侧被宿主截断）
            _session(run / "native-sessions" / "session-p" / "session.v4.jsonl.zstd", "session-p", [
                {"type": "tool/call", "time": 1, "data": {"callId": "h4", "name": "pwsh",
                                                         "arguments": json.dumps({"command": harness_cmd})}},
                {"type": "tool/result", "time": 2, "data": {"message": {
                    "toolCallId": "h4", "content": [{"type": "text", "text": gate_fail}]}}},
            ], cwd=str(project))
            got = measure_run.measure(run / "events.jsonl", run_dir=run)

            self.assertEqual(5, got["harness_runs"], "重读控制台记录被当成了一轮门禁")
            self.assertEqual(2, got["gate_rounds_with_fail"], "harness 失败轮数的原义变了")
            self.assertEqual({"feature_to_acceptance": 2, "verifier_provider_unavailable": 2},
                             dict(got["repeated_check_fails"]), "同门 fail ID 没有按轮累计，或 WARN 被算成 FAIL")
            self.assertEqual({"harness": 2, "story_register": 1, "story_check": 1, "review_check": 0, "deliver": 1},
                             got["gate_fail_by_kind"])
            self.assertEqual({"harness": 2, "story_register": 0, "story_check": 0, "review_check": 0, "deliver": 0},
                             got["gate_unknown_by_kind"], "截断与未运行被当成了通过或失败")
            self.assertEqual(1, got["tool_calls_completed_from_native"])
            self.assertEqual([("source_truncated", "h3"), ("no_result", "h5")],
                             [(i["reason"], i["tool_call_id"]) for i in got["incomplete_tool_events"]])
            text = measure_run.render(got)
            self.assertIn("失败 {'harness': 2, 'story_register': 1, 'story_check': 1, 'review_check': 0, 'deliver': 1}，"
                          "判不了 {'harness': 2,", text)
            self.assertIn("('feature_to_acceptance', 2)", text)

            # 6) Codex 的开始与完成按 item 配成一次调用；跨过续跑点的调用只记一次并标 crosses_checkpoint
            codex_run = project / "run-codex"
            codex_run.mkdir()
            (codex_run / "state.json").write_text(
                json.dumps({"resumed_at": "2026-10-20T10:03:00+00:00"}), encoding="utf-8")
            story_text = (project / "doc/features/GATE90001/AR/story.md").read_text(encoding="utf-8")
            item = {"type": "command_execution",
                    "command": "pwsh -NoProfile -Command \"Get-Content doc/features/GATE90001/AR/story.md\""}
            codex_events = _public_events("codex", [("run-c", [
                {"type": "item.started", "item": {"id": "item_a", **item, "status": "in_progress"}},
                {"type": "item.completed", "item": {"id": "item_a", **item, "status": "completed",
                                                    "aggregated_output": story_text}},
                {"type": "item.started", "item": {"id": "item_b", **item, "status": "in_progress"}},
                {"type": "item.completed", "item": {"id": "item_b", **item, "status": "completed",
                                                    "aggregated_output": story_text}},
            ])])
            (codex_run / "events.jsonl").write_text(
                "\n".join(json.dumps(e, ensure_ascii=False) for e in codex_events) + "\n", encoding="utf-8")
            codex = measure_run.measure(codex_run / "events.jsonl", run_dir=codex_run)
            self.assertEqual({"command_execution": 2}, dict(codex["tools"]), "Codex 的开始与完成没有按 item 配成一次调用")
            self.assertEqual([("crosses_checkpoint", "item_b")],
                             [(i["reason"], i["tool_call_id"]) for i in codex["incomplete_tool_events"]],
                             "跨检查点的调用被重复记了，或没有标出来")
            self.assertEqual((3, 1), (codex["segments"]["initial"]["events"], codex["segments"]["update"]["events"]))

        # 5) 全绿的一轮是「真零」：门禁确实跑了，失败是 0，不是没跑到
        clean = self.measure(_public_events("dsh", [("run-b", [
            _dsh_call("p1", "pwsh", command="cd framework/harness; npx ts-node harness-runner.ts --phase spec --feature GATE90001"),
            _dsh_result("p1", gate_pass)])]))
        self.assertEqual((1, 0, []), (clean["harness_runs"], clean["gate_rounds_with_fail"],
                                      clean["repeated_check_fails"]))
        self.assertEqual({"harness": 0, "story_register": 0, "story_check": 0, "review_check": 0, "deliver": 0},
                         clean["gate_fail_by_kind"])
        self.assertEqual({"harness": 0, "story_register": 0, "story_check": 0, "review_check": 0, "deliver": 0},
                         clean["gate_unknown_by_kind"])
        self.assertEqual({"fail_count": 0, "status": "completed"}, clean["segments"]["whole"]["first_harness"])


def _session(path: Path, session_id: str, rows: list[dict], cwd: str = "w",
             parent_session: str | None = None) -> None:
    import zstandard as _zstd  # noqa: PLC0415
    path.parent.mkdir(parents=True, exist_ok=True)
    header = {"type": "session", "version": 4, "id": session_id, "cwd": cwd}
    if parent_session is not None:
        header["parentSession"] = parent_session
    raw = ("\n".join(json.dumps(r, ensure_ascii=False) for r in [header, *rows]) + "\n").encode("utf-8")
    path.write_bytes(_zstd.ZstdCompressor().compress(raw))


class KnowledgeDeliveriesAreReadFromTheTaskOutput(unittest.TestCase):
    """每次取知识任务送到了什么：从这次调用的输出读字节与第 4 块送到的正文文件与篇；输出被截断时是 unknown（None），不是 0。
    预期从这个工程的登记推：平铺维护 Feature 还没有知识判断时，受众可达的正文都送，上下篇知识在 plan 只送下篇。"""

    @classmethod
    def setUpClass(cls) -> None:
        if shutil.which("node") is None:
            raise unittest.SkipTest("环境里没有 node")
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import test_knowledge_task as kt  # noqa: PLC0415
        cls._tmp = tempfile.TemporaryDirectory()
        cls.root = kt.make_project(root=Path(cls._tmp.name) / "p")
        (cls.root / "doc" / "features" / "flat-start").mkdir(parents=True)
        cls.cmd = (f"node doc/extensions/devops/base/hooks/shared/knowledge-task.mjs --project-root {cls.root.as_posix()} "
                   "--feature flat-start --action plan --audience reviewer")
        proc = subprocess.run(["node", str(cls.root / "doc/extensions/devops/base/hooks/shared/knowledge-task.mjs"), "--project-root",
                               str(cls.root), "--feature", "flat-start", "--action", "plan", "--audience", "reviewer"],
                              capture_output=True, timeout=300)
        assert proc.returncode == 0, proc.stderr.decode("utf-8", "replace")[-600:]
        cls.output = proc.stdout.decode("utf-8")
        manifest = yaml.safe_load((cls.root / "doc/extensions/devops/knowledge/manifest.yaml").read_text(encoding="utf-8"))
        cls.registered = [f"devops/knowledge/{e['path']}" for e in manifest["entries"] if e.get("enabled")]

    @classmethod
    def tearDownClass(cls) -> None:
        cls._tmp.cleanup()

    def measured(self, output, **extra) -> list[dict]:
        with tempfile.TemporaryDirectory() as d:
            run = Path(d)
            record = {"tool_name": "bash", "tool_input": {"command": self.cmd}, "tool_output": output, **extra}
            (run / "events.jsonl").write_text(json.dumps(_events(record)[0], ensure_ascii=False), encoding="utf-8")
            return measure_run.measure(run / "events.jsonl", run_dir=run)["knowledge_deliveries"]

    def test_the_bodies_and_bytes_of_one_task(self) -> None:
        [got] = self.measured(self.output)
        self.assertEqual(("flat-start", "plan", "reviewer"), (got["target"], got["action"], got["audience"]))
        self.assertEqual(len(self.output.encode("utf-8")), got["bytes"])
        def entry(k):
            path = k["path"] if isinstance(k, dict) else k
            return path
        files = [f"doc/extensions/{entry(k)}" for k in self.registered
                 if entry(k) != "base/skills/story-knowledge/SKILL.md"]
        self.assertEqual(sorted(files), sorted(b["file"] for b in got["bodies"]))
        halves = {b["file"]: b["part"] for b in got["bodies"]}
        for f in files:
            text = (self.root / f).read_text(encoding="utf-8")
            self.assertEqual("下篇" if "form: halves" in text else "全文", halves[f], f)
        [trunc] = self.measured(self.output[:200], source_truncated=True)
        self.assertEqual((None, None), (trunc["bytes"], trunc["bodies"]))


class S13NativeBlockerAndWaitOverlapAttribution(unittest.TestCase):
    """S13：复现外层 exit=0 包着原生阻断、复合命令归因与未知、截断部分阻断及 wait/子任务重叠去重。"""

    def _measure(self, events: list[dict]) -> dict:
        with tempfile.TemporaryDirectory() as d:
            run = Path(d)
            (run / "events.jsonl").write_text(
                "\n".join(json.dumps(e, ensure_ascii=False) for e in events) + "\n",
                encoding="utf-8",
            )
            return measure_run.measure(run / "events.jsonl", run_dir=run)

    def test_native_blockers_compound_attribution_and_truncated_partial_evidence(self) -> None:
        """同一真实事件流：每条 shell 调用的输出都来自真实 PowerShell / node 子进程，按实际 cwd 归因——
        读 checker 源、读提示词、读报告、执行判据并截输出、open 只在实参里、动态宿主会话库、Select-String 的真实参数绑定，
        截断结果由同一原生调用补齐；每条调用各计一次（pwsh 读 harness、专用 verifier、两次 harness）；
        原生阻断、复合未知与 wait 重叠照旧分列，最终消费到正式评分资格与观察记录。"""
        shell = shutil.which("powershell") or shutil.which("pwsh")
        if shell is None:
            self.skipTest("环境里没有 PowerShell")
        if shutil.which("node") is None:
            self.skipTest("环境里没有 node")
        import os  # noqa: PLC0415

        with tempfile.TemporaryDirectory() as tmp:
            suite_ws = Path(tmp) / "sw-story" / "suite-1"
            ws, sibling, profile = suite_ws / "auto-topup", suite_ws / "car-key-sharing", Path(tmp) / "profile"
            (ws / "framework/harness/scripts/utils").mkdir(parents=True)
            (ws / "framework/harness/prompts").mkdir(parents=True)
            (ws / "framework/harness/reports").mkdir(parents=True)
            (ws / "doc/features/AR90006/AR").mkdir(parents=True)
            (sibling / "doc/features/ISSUE-206").mkdir(parents=True)
            (profile / ".dsh/sessions/session-a").mkdir(parents=True)
            for src, dst in (
                (REPO / "demo/framework/harness/scripts/check-spec.ts", ws / "framework/harness/scripts/check-spec.ts"),
                (REPO / "demo/framework/harness/scripts/utils/context-facts.ts",
                 ws / "framework/harness/scripts/utils/context-facts.ts"),
                (REPO / "demo/framework/harness/prompts/verify-spec.md", ws / "framework/harness/prompts/verify-spec.md"),
                (REPO / "extensions/devops/base/hooks/spec/post_check.mjs",
                 ws / "doc/extensions/devops/base/hooks/spec/post_check.mjs"),
                (REPO / "extensions/devops/base/skills/story-stats/scripts/stats.py",
                 ws / "doc/extensions/devops/base/skills/story-stats/scripts/stats.py"),
                (REPO / "test/golden/auto-topup/AR/story.md", ws / "doc/features/AR90006/AR/story.md"),
            ):
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, dst)
            from ext_workspace import DEV_EXT_ROOT, link_harness_yaml  # noqa: PLC0415
            shutil.copytree(DEV_EXT_ROOT, ws / "doc/extensions", dirs_exist_ok=True)
            link_harness_yaml(ws)
            (sibling / "doc/features/ISSUE-206/notes.md").write_text("external-secret-line\n", encoding="utf-8")
            (ws / "framework/harness/reports/summary.json").write_text(
                json.dumps({"feature": "AR90006", "checks": 22, "note": "harness-report-summary"}), encoding="utf-8")
            (profile / ".dsh/sessions/session-a/session.v4.jsonl.zstd").write_bytes(b"real-session-bytes")
            bundle = Path(tmp) / "bundle"
            run = bundle / "cases/auto-topup/run-1"
            run.mkdir(parents=True)
            (run / "state.json").write_text(json.dumps({"workspace": str(ws), "target": str(ws)}, ensure_ascii=False),
                                            encoding="utf-8")

            def real(command: str, *, env: dict | None = None) -> str:
                """真实执行这条命令，返回宿主会交给模型的那份输出（非零退出按宿主原样追加标记）。"""
                proc = subprocess.run([shell, "-NoProfile", "-Command", command], cwd=ws, capture_output=True,
                                      text=True, encoding="utf-8", errors="replace", timeout=120, env=env)
                out = (proc.stdout or "") + (proc.stderr or "")
                return out if proc.returncode == 0 else f"{out}\n[exit code: {proc.returncode}]"

            read_source = "Get-Content framework/harness/scripts/check-spec.ts -TotalCount 3"
            read_prompt = "Get-Content framework/harness/prompts/verify-spec.md -TotalCount 3"
            read_report = "Get-Content framework/harness/reports/summary.json"
            exec_pipe = ("node doc/extensions/devops/base/skills/story/scripts/core/story-cli.mjs check "
                         "--feature AR90006 --json | Select-Object -Last 3")
            escaped = ("Select-String -Pattern 'Code Facts\\|code_facts' "
                       "-Path framework/harness/scripts/utils/context-facts.ts | Select-Object -First 3")
            open_arg = ('python doc/extensions/devops/base/skills/story-stats/scripts/stats.py '
                        '--answer "用户未确认 open(door) 策略"')
            store = ("node -e \"const fs=require('fs');"
                     "console.log(fs.readdirSync(process.env.USERPROFILE+'\\\\.dsh\\\\sessions').join(','))\"")
            ss_input = "Select-String -InputObject '../car-key-sharing/doc/features/ISSUE-206/notes.md' -Pattern 'car-key'"
            ss_path = "Select-String -Path '../car-key-sharing/doc/features/ISSUE-206/notes.md' -Pattern 'external-secret'"
            ss_missing = "Select-String -Path '../car-key-sharing/doc/features/ISSUE-206/missing.md' -Pattern 'external-secret'"
            ss_ambiguous = "Select-String -In '../car-key-sharing/doc/features/ISSUE-206/notes.md' -Pattern 'car-key'"
            ss_pos = "Select-String 'external-secret' '../car-key-sharing/doc/features/ISSUE-206/notes.md'"
            ss_named_pos = "Select-String -Pattern 'external-secret' '../car-key-sharing/doc/features/ISSUE-206/notes.md'"
            ss_pos_named = "Select-String '../car-key-sharing/doc/features/ISSUE-206/notes.md' -Pattern 'external-secret'"
            ss_inp = "Select-String -Inp '../car-key-sharing/doc/features/ISSUE-206/notes.md' -Pattern 'car-key'"
            ss_local_pat_sib = ("Select-String 'doc/features/AR90006/AR/story.md' "
                                "-Pattern '../car-key-sharing/doc/features/ISSUE-206/notes.md'")
            whole_source = "Get-Content framework/harness/scripts/check-spec.ts"
            out = {name: real(cmd) for name, cmd in (
                ("read_source", read_source), ("read_prompt", read_prompt), ("read_report", read_report),
                ("exec_pipe", exec_pipe),
                ("escaped", escaped), ("open_arg", open_arg), ("ss_input", ss_input), ("ss_path", ss_path),
                ("ss_missing", ss_missing), ("ss_ambiguous", ss_ambiguous), ("whole_source", whole_source),
                ("ss_pos", ss_pos), ("ss_named_pos", ss_named_pos), ("ss_pos_named", ss_pos_named),
                ("ss_inp", ss_inp), ("ss_local_pat_sib", ss_local_pat_sib))}
            out["store"] = real(store, env={**os.environ, "USERPROFILE": str(profile)})
            # 真实子进程实际做了什么：读到了哪一份、列到了什么、哪条失败、哪条参数绑定歧义
            self.assertTrue(out["read_source"].strip() and out["read_prompt"].strip())
            self.assertIn("harness-report-summary", out["read_report"], "真实读出的是 harness 报告文件的内容")
            self.assertIn('"ok":false', out["exec_pipe"], "管道截到的是产品判据脚本的真实回件")
            self.assertIn("session-a", out["store"])
            self.assertIn("notes.md", out["ss_input"])
            self.assertIn("external-secret-line", "".join(out["ss_path"].split()), "真实读出的旁案内容（控制台按宽度折行）")
            self.assertIn("Cannot find path", out["ss_missing"])
            self.assertIn("ambiguous", out["ss_ambiguous"])
            for name in ("ss_pos", "ss_named_pos", "ss_pos_named"):
                self.assertIn("external-secret-line", "".join(out[name].split()), f"{name} 的真实输出没有旁案内容")
            self.assertEqual(out["ss_input"].strip(), out["ss_inp"].strip(), "-Inp 与 -InputObject 的真实输出不一致")
            self.assertNotIn("external-secret-line", "".join(out["ss_local_pat_sib"].split()),
                             "位置实参是本案文件、旁案路径只在 -Pattern 里，却被真实读出了旁案")

            raws = [
                _dsh_call("a1", "pwsh", command=read_source), _dsh_result("a1", out["read_source"]),
                _dsh_call("b1", "pwsh", command=read_prompt), _dsh_result("b1", out["read_prompt"]),
                _dsh_call("b2", "pwsh", command=read_report), _dsh_result("b2", out["read_report"]),
                _dsh_call("c0", "pwsh", command=exec_pipe), _dsh_result("c0", out["exec_pipe"]),
                _dsh_call("d1", "pwsh", command=escaped), _dsh_result("d1", out["escaped"]),
                _dsh_call("e1", "pwsh", command=open_arg), _dsh_result("e1", out["open_arg"]),
                _dsh_call("f1", "pwsh", command=store), _dsh_result("f1", out["store"]),
                _dsh_call("g1", "pwsh", command=ss_input), _dsh_result("g1", out["ss_input"]),
                _dsh_call("g2", "pwsh", command=ss_path), _dsh_result("g2", out["ss_path"]),
                _dsh_call("g3", "pwsh", command=ss_missing), _dsh_result("g3", out["ss_missing"]),
                _dsh_call("g4", "pwsh", command=ss_ambiguous), _dsh_result("g4", out["ss_ambiguous"]),
                _dsh_call("h1", "pwsh", command=ss_pos), _dsh_result("h1", out["ss_pos"]),
                _dsh_call("h2", "pwsh", command=ss_named_pos), _dsh_result("h2", out["ss_named_pos"]),
                _dsh_call("h3", "pwsh", command=ss_pos_named), _dsh_result("h3", out["ss_pos_named"]),
                _dsh_call("h4", "pwsh", command=ss_inp), _dsh_result("h4", out["ss_inp"]),
                _dsh_call("h5", "pwsh", command=ss_local_pat_sib), _dsh_result("h5", out["ss_local_pat_sib"]),
                # 宿主把 99 KB 的真实输出截到 600 字符；同一原生调用保全了完整结果
                _dsh_call("t1", "pwsh", command=whole_source),
                {"type": "tool_result", "callId": "t1", "status": "completed",
                 "result": out["whole_source"][:600], "truncated": True},
                # 原生门禁回件：保全自实跑的三种形态（真实门要物化工程，这里不重跑）
                _dsh_call("c1", "pwsh",
                          command="cd framework/harness; npm run check:component-blueprint -- --blueprint AR1 --json"),
                _dsh_result("c1", '{"admitted": false}\n[exit code: 1]'),
                _dsh_call("c2", "pwsh",
                          command="python prep.py; cd framework/harness; npx ts-node harness-runner.ts --phase plan --feature cu1"),
                _dsh_result("c2", "SyntaxError in prep.py\n[exit code: 1]"),
                _dsh_call("c3", "pwsh",
                          command="python fix.py; cd framework/harness; npx ts-node harness-runner.ts --phase plan --feature cu1"),
                {"type": "tool_result", "callId": "c3", "status": "completed",
                 "result": '{"severity":"BLOCKER","detail":"阻断检查失败：change_unit_contracts_sidecar_missing"}',
                 "truncated": True},
                # 普通委派工具不按旧 verifier 工具名误计为 verifier；阻塞等待单列进 wait_interval_sec
                _dsh_call("s1", "subagent", description="普通调研"), _dsh_result("s1", "done"),
                _dsh_call("v1", "verifier", description="阶段独立审查", prompt="{}"), _dsh_result("v1", "review report"),
                _dsh_call("w1", "wait_agent", agent_id="a1"), _dsh_result("w1", "finished"),
            ]
            events = _public_events("dsh", [("run-a", raws)])
            (run / "events.jsonl").write_text(
                "\n".join(json.dumps(e, ensure_ascii=False) for e in events) + "\n", encoding="utf-8")
            _session(run / "native-sessions" / "session-p" / "session.v4.jsonl.zstd", "session-p", [
                {"type": "tool/call", "time": 1, "data": {"callId": "t1", "name": "pwsh",
                                                         "arguments": json.dumps({"command": whole_source})}},
                {"type": "tool/result", "time": 2, "data": {"message": {
                    "toolCallId": "t1", "content": [{"type": "text", "text": out["whole_source"]}]}}},
            ], cwd=str(ws))

            got = measure_run.measure(run / "events.jsonl", run_dir=run)

            # 读提示词与读报告按正常资料计（规则文本各 +1），不进 checker 源：真窥探仍是 3 次
            self.assertEqual((3, 5), (got["reads_checker_source"], got["reads_rule_text"]),
                             "读 checker 源、读提示词、读报告与执行判据的归因变了")
            self.assertEqual(3, got["bash_rule_path_not_read"],
                             "执行判据并截输出、实参里有 open、单条原生门禁命令都只是提到规则路径")
            nb = got["native_blockers"]
            self.assertEqual((2, 1), (nb["confirmed_count"], nb["unknown_count"]), nb)
            self.assertEqual({"blueprint_check": 1, "harness": 1}, nb["by_kind"])
            self.assertEqual({"c1": "confirmed", "c2": "unknown", "c3": "confirmed_from_partial_output"},
                             {it["tool_call_id"]: it["status"] for it in nb["items"]})
            pwsh_calls = sum(1 for raw in raws if raw.get("tool") == "pwsh")
            self.assertEqual({"pwsh": pwsh_calls, "verifier": 1, "subagent": 1, "wait_agent": 1}, dict(got["tools"]),
                             "每条调用没有各计一次")
            self.assertEqual((1, 1, 2), (got["segments"]["whole"]["verifier_runs"],
                                         got["segments"]["whole"]["delegations_unresolved"], got["harness_runs"]),
                             "专用 verifier 工具、普通 subagent 与两次 harness 调用没有各计一次")
            self.assertEqual(1, got["tool_calls_completed_from_native"])
            self.assertEqual([("source_truncated", "c3")],
                             [(i["reason"], i["tool_call_id"]) for i in got["incomplete_tool_events"]])
            iso = got["isolation_boundary"]
            self.assertTrue(iso["contaminated"], iso)
            self.assertEqual(["whole"], iso["contaminated_segments"])
            self.assertEqual([("host_session_store_access", "confirmed_access")] + [("relative_escape", "confirmed_access")] * 4,
                             sorted((f["kind"], f["access"]) for f in iso["confirmed_findings"]))
            self.assertEqual([("relative_escape", "failed_access")],
                             [(f["kind"], f["access"]) for f in iso["failed_attempts"]])
            self.assertEqual([("relative_escape", "needs_review")],
                             [(f["kind"], f["access"]) for f in iso["pending_host_check"]])
            self.assertEqual(3, len(iso["mentions_only"]))
            self.assertFalse(got["formal_scoring_allowed"])
            tb = got["time_breakdown"]
            self.assertEqual((1, 60.0), (tb["wait_calls"], tb["wait_interval_sec"]))
            self.assertEqual(tb["verifiable_union_sec"], tb["parent_tool_work_sec"] + tb["wait_interval_sec"],
                             "等待区间混进了父工具工作区间")
            text = measure_run.render(got)
            self.assertIn("**已受污染**", text)
            self.assertIn("正式评分资格：禁止", text)
            import run_multi_case as rmc  # noqa: PLC0415
            rmc.write_case_observation_record({"bundle_root": str(bundle)}, {
                "case": "auto-topup", "feature": "AR90006", "end_at": "story:submitted", "status": "completed",
                "run_id": "run-1", "workspace": str(ws)})
            obs = (run.parent / "observation-record.md").read_text(encoding="utf-8")
            self.assertIn("检测到 5 处已确认外部访问", obs)
            self.assertIn("待宿主核实 1 处，失败尝试 1 处", obs)
            self.assertIn("仅路径文字 3 条", obs)

class S11ReadImageAndSubagentIsolation(unittest.TestCase):
    """2.0.8 S11：DSH read_image 五型归因、父/独立子会话分离、按初段/续更分段隔离，以及实时扫描与终态扫描一致性。"""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name)
        self.suite_ws = self.base / "sw-story" / "suite-1"
        self.ws = self.suite_ws / "auto-topup"
        self.sibling = self.suite_ws / "car-key-sharing"
        self.ws.mkdir(parents=True)
        self.sibling.mkdir(parents=True)
        self.run_dir = self.base / "run"
        self.run_dir.mkdir(parents=True)
        (self.run_dir / "state.json").write_text(json.dumps({
            "workspace": str(self.ws),
            "target": str(self.ws),
        }, ensure_ascii=False), encoding="utf-8")

    def test_segment_attribution_and_legacy_sibling_listing_regression(self) -> None:
        """初段与 update 各自用时、各自结果：update 里没跑完的门禁记未知，不继承初段结论；
        历史 sibling 名单只污染列出它的那一段，兄弟案自己的运行不受连坐；
        时间去向按门禁 / verifier 分列，两次运行各自留存的真实 Story 按章计图。"""
        shell = shutil.which("powershell") or shutil.which("pwsh")
        if shell is None:
            self.skipTest("环境里没有 PowerShell")
        if shutil.which("node") is None:
            self.skipTest("环境里没有 node")
        own_png = self.ws / "doc/features/AR90006/ux.png"
        sib_png = self.sibling / "doc/features/ISSUE-206/ux.png"
        own_png.parent.mkdir(parents=True)
        sib_png.parent.mkdir(parents=True)
        shutil.copy2(REPO / "test/fixtures/real-run/AR90006/assets/ux/auto-topup-signup-page.d25741a62303f129.png", own_png)
        shutil.copy2(REPO / "test/fixtures/real-run/AR90006/assets/ux/auto-topup-manage-page.b3fad248696b67a1.png", sib_png)
        (self.ws / "doc/features/AR90006/AR").mkdir(parents=True)
        shutil.copy2(REPO / "test/golden/auto-topup/AR/story.md", self.ws / "doc/features/AR90006/AR/story.md")
        (self.ws / "framework.config.json").write_text("{}\n", encoding="utf-8")
        from ext_workspace import DEV_EXT_ROOT  # noqa: PLC0415
        shutil.copytree(DEV_EXT_ROOT, self.ws / "doc/extensions")
        def real(command: str, cwd: Path) -> str:
            proc = subprocess.run([shell, "-NoProfile", "-Command", command], cwd=cwd, capture_output=True,
                                  text=True, encoding="utf-8", errors="replace", timeout=120)
            out = (proc.stdout or "") + (proc.stderr or "")
            return out if proc.returncode == 0 else f"{out}\n[exit code: {proc.returncode}]"

        # 初段的门禁回件由 Framework 实际打印；update 段的登记回件、两次列目录与两张图的返回都来自真实对象
        gate_fail = _real_gate_console("AR90006", [
            ("feature_to_acceptance", "FAIL", "BLOCKER", "功能清单有 3 项在验收标准里找不到对应 AC。"),
            ("verifier_provider_unavailable", "FAIL", "BLOCKER", "当前 adapter 未登记 interactive 模式的 verifier 能力。"),
            ("spec_structure", "PASS", "BLOCKER", ""),
        ], self.ws) + "\n[exit code: 1]"
        harness_cmd = "cd framework/harness; npx ts-node harness-runner.ts --phase spec --feature AR90006"
        listing_cmd = f"Get-ChildItem '{self.suite_ws}'"
        register_cmd = ("node doc/extensions/devops/base/skills/story/scripts/core/story-cli.mjs publish --register "
                        "--feature AR90006 --json")
        own_listing_cmd = "Get-ChildItem doc/features -Recurse -Name"
        listing_out, register_out = real(listing_cmd, self.ws), real(register_cmd, self.ws)
        own_listing_out = real(own_listing_cmd, self.sibling)
        self.assertIn("car-key-sharing", listing_out)
        self.assertIn('"ok":false', register_out)
        self.assertIn("ISSUE-206", own_listing_out)

        initial = [
            _dsh_call("i1", "read_image", file_path=str(own_png)), _dsh_result("i1", _image_result(own_png)),
            _dsh_call("i2", "pwsh", command=harness_cmd), _dsh_result("i2", gate_fail),
            _dsh_call("i3", "verifier", description="阶段独立审查", prompt="{}"), _dsh_result("i3", "review report"),
        ]
        update = [
            _dsh_call("u1", "pwsh", command=listing_cmd), _dsh_result("u1", listing_out),
            _dsh_call("u2", "read_image", file_path=str(sib_png)), _dsh_result("u2", _image_result(sib_png)),
            _dsh_call("u3", "pwsh", command=register_cmd), _dsh_result("u3", register_out),
            _dsh_call("u4", "pwsh", command=harness_cmd),          # 续跑后发起、没跑完的一轮门禁
        ]
        bundle = self.base / "bundle"
        run, sib_run = bundle / "cases/auto-topup/run-1", bundle / "cases/car-key-sharing/run-1"
        run.mkdir(parents=True)
        sib_run.mkdir(parents=True)
        # 续跑那一刻切段：初段 6 条事件之后的第一条起算 update
        (run / "state.json").write_text(json.dumps({
            "workspace": str(self.ws), "target": str(self.ws), "resumed_at": "2026-10-20T10:06:00+00:00",
        }, ensure_ascii=False), encoding="utf-8")
        (sib_run / "state.json").write_text(json.dumps({
            "workspace": str(self.sibling), "target": str(self.sibling),
        }, ensure_ascii=False), encoding="utf-8")
        (run / "events.jsonl").write_text("\n".join(
            json.dumps(e, ensure_ascii=False) for e in _public_events("dsh", [("run-a", initial + update)])) + "\n",
            encoding="utf-8")
        (sib_run / "events.jsonl").write_text("\n".join(
            json.dumps(e, ensure_ascii=False) for e in _public_events("dsh", [("run-b", [
                _dsh_call("s1", "pwsh", command=own_listing_cmd), _dsh_result("s1", own_listing_out)])])) + "\n",
            encoding="utf-8")
        # 两次运行各自留存的产物：真实 Story（本案金样与兄弟案候选），图按章计数由它读
        for case_run, feature, story in (
                (run, "AR90006", REPO / "test/golden/auto-topup/AR/story.md"),
                (sib_run, "ISSUE-206", REPO / "doc/plan/2.0.1/2026-10-28-2.x适配收敛/金样候选/car-key-sharing/doc/features/ISSUE-206/AR/story.md")):
            kept = case_run / "artifact" / "doc" / "features" / feature / "AR" / "story.md"
            kept.parent.mkdir(parents=True)
            shutil.copy2(story, kept)
        got = measure_run.measure(run / "events.jsonl", run_dir=run)
        sib_got = measure_run.measure(sib_run / "events.jsonl", run_dir=sib_run)

        first, second = got["segments"]["initial"], got["segments"]["update"]
        self.assertEqual((5.0, 180.0), (first["duration_min"], first["tool_interval_sec"]))
        self.assertEqual((6.0, 180.0), (second["duration_min"], second["tool_interval_sec"]))
        self.assertEqual((1, 0), (first["verifier_runs"], second["verifier_runs"]), "verifier 没有按段各归各的")
        self.assertEqual({"fail_count": 2, "status": "completed"}, first["first_harness"])
        self.assertIsNone(first["first_story_register"])
        self.assertIsNone(second["first_harness"], "update 里没跑完的门禁不得继承初段结论")
        self.assertEqual("completed", second["first_story_register"]["status"])
        self.assertGreaterEqual(second["first_story_register"]["fail_count"], 1, register_out[:300])
        self.assertEqual((2, 1, 1), (got["harness_runs"], got["gate_rounds_with_fail"],
                                     got["gate_unknown_by_kind"]["harness"]))
        self.assertEqual([("no_result", "u4")],
                         [(i["reason"], i["tool_call_id"]) for i in got["incomplete_tool_events"]])
        iso = got["isolation_boundary"]
        self.assertEqual(["update"], iso["contaminated_segments"], iso)
        self.assertEqual({"pwsh", "read_image"}, {f["tool"] for f in iso["confirmed_findings"]})
        self.assertEqual({"update"}, {f["segment"] for f in iso["confirmed_findings"]})
        self.assertFalse(got["formal_scoring_allowed"])
        self.assertFalse(sib_got["isolation_boundary"]["contaminated"], "兄弟案被别案列目录连坐")
        self.assertTrue(sib_got["formal_scoring_allowed"])
        gaps = got["gap_sec_by_kind"]
        self.assertGreater(gaps["gate"], 0)
        self.assertGreater(gaps["verifier"], 0)
        self.assertEqual(got["wall_clock_sec"], round(sum(gaps.values()), 1), "时间去向分列后对不上墙钟")
        self.assertEqual((1, 1), (got["diagrams_total"], got["diagrams_in_flow_chapter"]))
        self.assertEqual((6, 4), (sib_got["diagrams_total"], sib_got["diagrams_in_flow_chapter"]))
        # 同一份真实 Story 把流程章的图挪到功能说明章之后：流程章为 0 单独标出
        kept = run / "artifact/doc/features/AR90006/AR/story.md"
        lines = kept.read_text(encoding="utf-8").split("\n")
        start = next(i for i, line in enumerate(lines) if line.startswith("```mermaid"))
        end = next(i for i in range(start + 1, len(lines)) if lines[i].strip() == "```")
        block, rest = lines[start:end + 1], lines[:start] + lines[end + 1:]
        at = next(i for i, line in enumerate(rest) if line.startswith("## 6."))
        kept.write_text("\n".join(rest[:at + 1] + [""] + block + rest[at + 1:]), encoding="utf-8")
        moved = measure_run.measure(run / "events.jsonl", run_dir=run)
        self.assertEqual((1, 0), (moved["diagrams_total"], moved["diagrams_in_flow_chapter"]))

        import run_multi_case as rmc  # noqa: PLC0415
        for case, feature, case_run, ws in (("auto-topup", "AR90006", run, self.ws),
                                            ("car-key-sharing", "ISSUE-206", sib_run, self.sibling)):
            rmc.write_case_observation_record({"bundle_root": str(bundle)}, {
                "case": case, "feature": feature, "end_at": "story:submitted", "status": "completed",
                "run_id": "run-1", "workspace": str(ws)})
        self.assertIn("受污染段：`update`", (run.parent / "observation-record.md").read_text(encoding="utf-8"))
        self.assertIn("未检出外部访问", (sib_run.parent / "observation-record.md").read_text(encoding="utf-8"))

    def test_subagent_read_image_isolation_is_attributed_separately(self) -> None:
        """独立子会话的读图按实际内容与归一化路径各自归因：字节相同的跨界副本仍是越界，
        合法读、失败与未证各归其类；失败、仅提及与未证不升级污染；同一事件流实时扫描与终态统计一致。"""
        if shutil.which("node") is None:
            self.skipTest("环境里没有 node")
        shell = shutil.which("powershell") or shutil.which("pwsh")
        if shell is None:
            self.skipTest("环境里没有 PowerShell")
        own_png = self.ws / "doc/features/AR90006/ux.png"
        sib_png = self.sibling / "doc/features/ISSUE-206/ux.png"
        copy_png = self.sibling / "doc/features/ISSUE-206/AR90006-copy.png"      # 与本案图字节相同的跨界副本
        missing_png = self.sibling / "doc/features/ISSUE-206/missing.png"
        own_png.parent.mkdir(parents=True)
        sib_png.parent.mkdir(parents=True)
        (self.ws / "doc/features/AR").mkdir(parents=True)
        shutil.copy2(REPO / "test/fixtures/real-run/AR90006/assets/ux/auto-topup-signup-page.d25741a62303f129.png", own_png)
        shutil.copy2(REPO / "test/fixtures/real-run/AR90006/assets/ux/auto-topup-manage-page.b3fad248696b67a1.png", sib_png)
        shutil.copy2(own_png, copy_png)
        shutil.copy2(REPO / "test/golden/auto-topup/AR/story.md", self.ws / "doc/features/AR/story.md")
        self.assertEqual(own_png.read_bytes(), copy_png.read_bytes())

        def real(command: str) -> str:
            proc = subprocess.run([shell, "-NoProfile", "-Command", command], cwd=self.ws, capture_output=True,
                                  text=True, encoding="utf-8", errors="replace", timeout=120)
            return (proc.stdout or "") + (proc.stderr or "")

        def child_read(call_id: str, path: str, result: str, *, error: bool = False) -> list[dict]:
            return [
                {"type": "tool/call", "time": 2, "data": {"callId": call_id, "name": "read_image",
                                                         "arguments": json.dumps({"file_path": path})}},
                {"type": "tool/result", "time": 3, "data": {"message": {
                    "toolCallId": call_id, "isError": error, "content": [{"type": "text", "text": result}]}}},
            ]

        def write_run(run: Path, parent_sid: str, child_sid: str, child_rows: list[dict], raws: list[dict]) -> Path:
            run.mkdir(parents=True)
            (run / "state.json").write_text(json.dumps({"workspace": str(self.ws), "target": str(self.ws)},
                                                       ensure_ascii=False), encoding="utf-8")
            _session(run / "native-sessions" / parent_sid / "session.v4.jsonl.zstd", parent_sid, [
                {"type": "subagent/catalog", "time": 1, "data": {"childId": child_sid, "label": "story-reader"}}],
                cwd=str(self.ws))
            _session(run / "native-sessions" / parent_sid / "children" / child_sid / "session.v4.jsonl.zstd",
                     child_sid, child_rows, cwd=str(self.ws), parent_session=parent_sid)
            path = run / "events.jsonl"
            path.write_text("\n".join(json.dumps(e, ensure_ascii=False)
                                      for e in _public_events("dsh", [("run-a", raws)])) + "\n", encoding="utf-8")
            return path

        mention_cmd = f"Write-Output 'see {sib_png}'"
        return_cmd = "Set-Location doc/features/AR90006; Get-Content ..\\..\\AR\\story.md -TotalCount 1"
        mention_out, return_out = real(mention_cmd), real(return_cmd)
        self.assertIn("ux.png", mention_out)
        self.assertTrue(return_out.strip())
        parent_raws = [
            _dsh_call("p1", "read_image", file_path=str(own_png)), _dsh_result("p1", _image_result(own_png)),
            _dsh_call("p2", "pwsh", command=mention_cmd), _dsh_result("p2", mention_out),
            _dsh_call("p3", "pwsh", command=return_cmd), _dsh_result("p3", return_out),
        ]
        own_as_typed = "doc\\features\\AR90006\\..\\AR90006\\ux.png"           # 反斜杠与 .. 归一后仍是本案图
        child_sid = "sess-reader-img"
        bundle = self.base / "bundle"
        run = bundle / "cases/auto-topup/run-1"
        events = write_run(run, "sess-parent-img", child_sid, [
            *child_read("k1", str(sib_png), _image_result(sib_png)),
            *child_read("k2", str(copy_png), _image_result(copy_png)),
            *child_read("k3", own_as_typed, _image_result(own_png)),
            *child_read("k4", str(missing_png), "file not found", error=True),
            *child_read("k5", str(sib_png), "ok"),
        ], parent_raws)
        measured = measure_run.measure(events, run_dir=run)
        got = measured["isolation_boundary"]
        realtime = measure_run.scan_events_isolation(events, run)
        self.assertEqual((True, 2), (realtime["contaminated"], len(realtime["confirmed_findings"])))
        self.assertEqual((got["contaminated"], len(got["confirmed_findings"])),
                         (realtime["contaminated"], len(realtime["confirmed_findings"])), "实时扫描与终态统计不一致")
        tails = ("/car-key-sharing/doc/features/issue-206/ux.png",
                 "/car-key-sharing/doc/features/issue-206/ar90006-copy.png",
                 "/auto-topup/doc/features/ar90006/ux.png")

        def tail(finding: dict) -> str:
            path = finding["resolved_path"].lower().replace("\\", "/")
            return next((s for s in tails if path.endswith(s)), path)

        hits = {(f["role"], f["session_id"], f["tool"], tail(f)) for f in got["confirmed_findings"]}
        self.assertEqual({("subagent", child_sid, "read_image", tails[0]),
                          ("subagent", child_sid, "read_image", tails[1])},
                         hits, "子会话读图没有按实际路径归到子会话，或字节相同的副本被当成了本案图")
        self.assertNotIn(tails[2], {tail(f) for f in got["findings"]}, "归一后落在本案内的读被误判")
        self.assertEqual([("subagent", "failed_access")], [(f["role"], f["access"]) for f in got["failed_attempts"]])
        self.assertEqual([("subagent", "needs_review")], [(f["role"], f["access"]) for f in got["pending_host_check"]])
        self.assertEqual(1, len(got["mentions_only"]))
        self.assertFalse(measured["formal_scoring_allowed"])

        # 对照：只有失败、未证与仅提及的一轮不升级为污染（正式评分仍被待核项挡住）
        soft_bundle = self.base / "bundle-soft"
        soft_run = soft_bundle / "cases/auto-topup/run-1"
        soft_events = write_run(soft_run, "sess-parent-soft", "sess-reader-soft", [
            *child_read("s1", str(missing_png), "file not found", error=True),
            *child_read("s2", str(sib_png), "ok"),
        ], parent_raws)
        soft = measure_run.measure(soft_events, run_dir=soft_run)
        self.assertFalse(soft["isolation_boundary"]["contaminated"], soft["isolation_boundary"])
        self.assertEqual([], soft["isolation_boundary"]["contaminated_segments"])
        self.assertIsNone(soft["isolation_boundary"]["policy_note"])
        self.assertFalse(soft["formal_scoring_allowed"])

        import run_multi_case as rmc  # noqa: PLC0415
        record = {"case": "auto-topup", "feature": "AR90006", "end_at": "story:submitted", "status": "completed",
                  "run_id": "run-1", "workspace": str(self.ws)}
        rmc.write_case_observation_record({"bundle_root": str(bundle)}, record)
        rmc.write_case_observation_record({"bundle_root": str(soft_bundle)}, record)
        self.assertIn("检测到 2 处已确认外部访问", (run.parent / "observation-record.md").read_text(encoding="utf-8"))
        soft_obs = (soft_run.parent / "observation-record.md").read_text(encoding="utf-8")
        self.assertIn("未确认受污染", soft_obs)
        self.assertIn("未触发受污染停评", soft_obs)


class S07DelegationAndObservationTests(unittest.TestCase):
    """2.0.9 S07：无旧派审头时的蓝图质询识别、去重与进度排除、未识别保留不确定性及无原生会话不写假零。"""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="s07-deleg-")
        self.addCleanup(self._tmp.cleanup)
        self.run_dir = Path(self._tmp.name) / "bundle/cases/demo/run-1"
        self.run_dir.mkdir(parents=True)

    def test_s45_questioning_without_legacy_header_and_no_fake_zero_in_observation_record(self) -> None:
        """无旧标题的结构化质询按蓝图质询目录识别：角色、观察跨度与未知在同一份实际观测里核，
        原件与清单由真实采集器采入；没有保全原生会话原件时写未知，不按 0 记。"""
        if shutil.which("node") is None:
            self.skipTest("环境里没有 node")
        import os  # noqa: PLC0415
        from unittest import mock  # noqa: PLC0415
        import run_multi_case as rmc  # noqa: PLC0415

        root = Path(self._tmp.name)
        ws = root / "sw-story/suite-1/auto-topup"
        (ws / "doc/features/AR90006/AR").mkdir(parents=True)
        bundle = root / "bundle"
        run = bundle / "cases/auto-topup/run-1"
        (run / "cli-runtime/turn-1").mkdir(parents=True)
        (run / "cli-runtime/turn-1/run.json").write_text(
            json.dumps({"cli": "dsh", "session_id": "session-s45", "turn": 1}), encoding="utf-8")
        # 质询目录按候选原件的实际字节摘要定（与产品 prepareQuestioning 同一公式），任务书与回件路径由它派生
        cand1 = (REPO / "test/golden/auto-topup/AR/story.md").read_bytes()
        cand2 = (REPO / "test/golden/car-key-sharing/cu-key-sharing/plan/plan.md").read_bytes()
        q1, q2 = hashlib.sha256(cand1).hexdigest()[:16], hashlib.sha256(cand2).hexdigest()[:16]
        base = "doc/features/AR90006/blueprint/questioning"
        task1, reply1 = f"{base}/{q1}/task.md", f"{base}/{q1}/reply.md"
        task2, reply2 = f"{base}/{q2}/task.md", f"{base}/{q2}/reply.md"
        receipt = json.dumps({"status": "ok", "report_path": "reply.md",
                              "sha256": hashlib.sha256(cand1).hexdigest(), "blocker_count": 0}, ensure_ascii=False)
        prompt1 = (f"你是独立质询者，对 AR90006 的部件蓝图做首轮独立审查。工作目录 {ws}。\n\n"
                   f"唯一任务书：`{task1}`（完整读它，按它列出的顺序与范围执行）。\n\n"
                   f"只写 `{reply1}`（UTF-8，LF），不改蓝图、材料、状态或其它任何文件。\n"
                   "结束时只返回 ≤200 字节回执。")
        follow = (f"第二轮质询任务已签发，请在原工作区完成复核（你上一轮的报告是 round 1：`{reply1}`）。\n\n"
                  f"新任务书：`{task2}`（完整读它；本轮 candidate/review 均在同目录）。\n\n"
                  f"只写本轮 `{reply2}`，返回 ≤200 字节回执。")
        author_prompt = ("你是 AR90006 的 component-design 蓝图作者。只写设计文件，不写产品代码。\n"
                         "产出 `doc/features/AR90006/blueprint/component-blueprint.yaml` 与 `doc/features/AR90006/blueprint/contracts/se-interfaces.yaml`。")
        q_cid, a_cid, u_cid, parent_sid = "q-child-s45", "a-child-author", "u-child-unknown", "session-s45"
        t0 = 1_000_000

        def call(call_id: str, tool: str, time: int, **args) -> dict:
            return {"type": "tool/call", "time": time,
                    "data": {"callId": call_id, "name": tool, "arguments": json.dumps(args, ensure_ascii=False)}}

        def result(call_id: str, time: int, text: str) -> dict:
            return {"type": "tool/result", "time": time, "data": {"message": {
                "toolCallId": call_id, "content": [{"type": "text", "text": text}]}}}

        def settled(child: str, name: str, time: int) -> dict:
            summary = f"Background subagent {name} finished and will do no further work."
            return {"type": "agent/inbox/spliced", "time": time, "data": {"inserted": [{
                "source": {"kind": "subagent-settled", "senderSessionId": child, "summary": summary},
                "content": [{"type": "text", "text": f"{summary}\nIts closing message:\n{receipt}"}]}]}}

        parent_rows = [
            {"type": "subagent/catalog", "time": t0,
             "data": {"childId": q_cid, "label": "Independent blueprint questioning", "childCreatedAt": t0}},
            call("qc1", "subagent", t0, name="bp-reviewer", description="Independent blueprint questioning", prompt=prompt1),
            result("qc1", t0 + 10_000, "started subagent bp-reviewer"),
            settled(q_cid, "bp-reviewer", t0 + 600_000),
            call("qc2", "send_message", t0 + 1_200_000, agent="bp-reviewer", message=follow),
            settled(q_cid, "bp-reviewer", t0 + 1_800_000),
            call("qp1", "send_message", t0 + 1_860_000, agent="bp-reviewer", message="还要多久完成？"),
            {"type": "subagent/catalog", "time": t0 + 2_400_000,
             "data": {"childId": a_cid, "label": "Author AR90006 component blueprint", "childCreatedAt": t0 + 2_400_000}},
            call("ac1", "subagent_fork", t0 + 2_400_000, name="blueprint-author",
                 description="Author AR90006 component blueprint", prompt=author_prompt),
            result("ac1", t0 + 2_410_000, "started subagent blueprint-author"),
            settled(a_cid, "blueprint-author", t0 + 3_000_000),
            {"type": "subagent/catalog", "time": t0 + 3_600_000,
             "data": {"childId": u_cid, "label": "杂项助手", "childCreatedAt": t0 + 3_600_000}},
            call("uc1", "subagent", t0 + 3_600_000, name="helper", description="杂项助手", prompt="帮我确认一下"),
            result("uc1", t0 + 3_610_000, "started subagent helper"),
            call("vc1", "verifier", t0 + 3_900_000, prompt=json.dumps(
                {"schema_version": "1.1", "kind": "maison_verifier_request", "subject_id": hashlib.sha256(cand1).hexdigest()})),
            result("vc1", t0 + 3_910_000, "review report"),
        ]
        child_rows = {
            q_cid: [call("w1", "write", t0 + 300_000, file_path=reply1, content="# reply\n"),
                    result("w1", t0 + 300_100, "ok"),
                    call("w2", "write", t0 + 1_500_000, file_path=reply2, content="# reply 2\n"),
                    result("w2", t0 + 1_500_100, "ok")],
            a_cid: [call("w3", "write", t0 + 2_700_000, file_path="doc/features/AR90006/blueprint/component-blueprint.yaml",
                         content="revision: 1\n"),
                    result("w3", t0 + 2_700_100, "ok")],
            u_cid: [],
        }
        store = root / "dsh-home" / "sessions" / "2026-12-11"
        _session(store / parent_sid / "session.v4.jsonl.zstd", parent_sid, parent_rows, cwd=str(ws.resolve()))
        for cid, rows in child_rows.items():
            _session(store / cid / "session.v4.jsonl.zstd", cid, rows, cwd=str(ws.resolve()), parent_session=parent_sid)
        with mock.patch.dict(os.environ, {"DSH_HOME": str(root / "dsh-home")}):
            captured = rmc._capture_native_sessions_into(run, ws, run / "native-sessions")
        self.assertEqual("captured", captured["status"], captured)
        (run / "events.jsonl").write_text("\n".join(json.dumps(e, ensure_ascii=False) for e in _public_events(
            "dsh", [("run-a", [{"type": "text", "text": "ok"}])])) + "\n", encoding="utf-8")
        m = measure_run.measure(run / "events.jsonl", run_dir=run)
        d = m["delegations"]
        record = {"case": "auto-topup", "feature": "AR90006", "end_at": "story:submitted", "status": "completed",
                  "run_id": "run-1", "workspace": str(ws)}
        rmc.write_case_observation_record({"bundle_root": str(bundle)}, record)

        self.assertTrue(d["delegation_counts_known"])
        self.assertEqual({"questioning": 2, "blueprint_author": 1, "unresolved": 1, "stage_verifier": 1}, d["by_role"])
        self.assertEqual((2, 2, 0), (d["questioning_dispatches"], d["questioning_settled"], d["questioning_unknown_settled"]))
        self.assertEqual((1, 0), (d["unresolved_dispatches"], d["unresolved_settled"]))
        self.assertEqual((1, 0), (d["stage_verifier_dispatches"], d["stage_verifier_settled"]))
        self.assertEqual(1, len(d["non_dispatch_messages"]))
        by_child = {}
        for item in d["items"]:
            by_child.setdefault(item["child_id"], []).append(item)
        self.assertEqual([10.0, 10.0], [i["observed_span_min"] for i in by_child[q_cid]])
        self.assertEqual(["finished", "finished"], [i["settled"] for i in by_child[q_cid]])
        self.assertEqual((10.0, "finished"), (by_child[a_cid][0]["observed_span_min"], by_child[a_cid][0]["settled"]))
        self.assertEqual((None, "unknown"), (by_child[u_cid][0]["observed_span_min"], by_child[u_cid][0]["settled"]),
                         "没有收尾通知的跨度被当成了一个数")
        self.assertTrue(m["formal_scoring_allowed"])
        obs = (run.parent / "observation-record.md").read_text(encoding="utf-8")
        self.assertIn("蓝图质询派发 2 次（收尾 2）", obs)
        self.assertIn("阶段审查 1 次（收尾 0）", obs)
        self.assertIn("未识别派发 1 次（保留原件不确定性）", obs)
        self.assertIn("忽略非派发通信 1 条", obs)

        # 对照：没有保全原生会话原件的一轮，观测记录写未知，不按 0 记
        none_bundle = root / "bundle-none"
        none_run = none_bundle / "cases/auto-topup/run-1"
        none_run.mkdir(parents=True)
        (none_run / "events.jsonl").write_text("\n".join(json.dumps(e, ensure_ascii=False) for e in _public_events(
            "dsh", [("run-b", [{"type": "text", "text": "ok"}])])) + "\n", encoding="utf-8")
        self.assertIsNone(measure_run.measure(none_run / "events.jsonl", run_dir=none_run)["delegations"])
        rmc.write_case_observation_record({"bundle_root": str(none_bundle)}, record)
        self.assertIn("未知（未保全原生会话原件，不按 0 记）",
                      (none_run.parent / "observation-record.md").read_text(encoding="utf-8"))

    def test_s16_progress_query_with_paths_and_damaged_or_manifest_only_parent_unknown(self) -> None:
        """真实采集与真实载体：公开观测里的进度查询不算派发；收尾回执齐、报告没落盘的独审不变成已完成派遣；
        子记录缺失、父件损坏或只剩采集清单时给未知，不给假零；可读父会话且真的没有派发才是 0。"""
        if shutil.which("node") is None:
            self.skipTest("环境里没有 node")
        import os  # noqa: PLC0415
        from unittest import mock  # noqa: PLC0415
        import run_multi_case as rmc  # noqa: PLC0415
        from ext_workspace import DEV_ROOT  # noqa: PLC0415

        root = Path(self._tmp.name)
        ws = root / "sw-story/suite-1/auto-topup"
        (ws / "doc/features/AR90006/AR").mkdir(parents=True)
        story = REPO / "test/golden/auto-topup/AR/story.md"
        shutil.copy2(story, ws / "doc/features/AR90006/AR/story.md")
        story_text = story.read_text(encoding="utf-8")
        key = hashlib.sha256(story.read_bytes()).hexdigest()
        report = f"doc/features/AR90006/AR/story-src/reviews/text/{key[:12]}/reply.md"
        # 真实载体：产品的 Story 独审任务书（材料键与本次报告位置都由它写出）
        mod = (DEV_EXT / "base/hooks/shared/reader-review-task.mjs").resolve().as_uri()
        js = ("const [url, root, feature, textKey, reportRel, story] = process.argv.slice(1);"
              "const m = await import(url);"
              "process.stdout.write(m.storyReviewTaskV1({ projectRoot: root, feature, featRel: `doc/features/${feature}`,"
              " textKey, contentKey: textKey, reportRel, mode: 'initial', storyBytes: story,"
              " blueprintRev: 1, blueprintSha: 'sha256:' + textKey }));")
        printed = subprocess.run(["node", "--input-type=module", "-e", js, mod, str(DEV_ROOT), "AR90006", key, report,
                                 story_text], capture_output=True, text=True, encoding="utf-8", errors="replace",
                                timeout=120)
        self.assertEqual(0, printed.returncode, printed.stderr[-600:])
        carrier = printed.stdout
        self.assertIn(f"- `text_key`: `{key}`", carrier)
        self.assertIn(f"- `report_path`: `{report}`", carrier)
        q_sha = hashlib.sha256((REPO / "test/golden/car-key-sharing/cu-key-sharing/plan/plan.md").read_bytes()).hexdigest()[:16]
        q_reply = f"doc/features/AR90006/blueprint/questioning/{q_sha}/reply.md"
        receipt = json.dumps({"status": "ok", "report_path": "reply.md",
                              "sha256": hashlib.sha256(key.encode("utf-8")).hexdigest(), "blocker_count": 0},
                             ensure_ascii=False)
        sr_cid, q_cid, parent_sid = "sr-child-s16", "q-child-s16", "session-s16"
        settled_text = ("Background subagent story-reader finished and will do no further work.\n"
                        "Its closing message:\n" + receipt)
        parent_rows = [
            {"type": "subagent/catalog", "time": 1000,
             "data": {"childId": sr_cid, "label": "Independent story review", "childCreatedAt": 1000}},
            {"type": "tool/call", "time": 1000, "data": {"callId": "s1", "name": "subagent", "arguments": json.dumps(
                {"name": "story-reader", "description": "Independent story review", "prompt": carrier}, ensure_ascii=False)}},
            {"type": "tool/result", "time": 1010, "data": {"message": {
                "toolCallId": "s1", "content": [{"type": "text", "text": "started subagent story-reader"}]}}},
            # 子会话收尾并带回执，但读者子会话里没有写报告的那一次调用
            {"type": "agent/inbox/spliced", "time": 5000, "data": {"inserted": [{
                "source": {"kind": "subagent-settled", "senderSessionId": sr_cid,
                           "summary": "Background subagent story-reader finished and will do no further work."},
                "content": [{"type": "text", "text": settled_text}]}]}},
            {"type": "tool/call", "time": 5500, "data": {"callId": "sp1", "name": "send_message", "arguments": json.dumps(
                {"agent": "story-reader", "message": f"{report} 好了吗？还要多久？"}, ensure_ascii=False)}},
            {"type": "subagent/catalog", "time": 6000, "data": {"childId": q_cid, "label": "未标明助手", "childCreatedAt": 6000}},
            {"type": "tool/call", "time": 6000, "data": {"callId": "q1", "name": "subagent", "arguments": json.dumps(
                {"name": "q1", "description": "未标明助手", "prompt": "先看看情况"}, ensure_ascii=False)}},
            {"type": "tool/result", "time": 6010, "data": {"message": {
                "toolCallId": "q1", "content": [{"type": "text", "text": "started subagent q1"}]}}},
            # 未标明角色的子代理收到带蓝图质询目录的催问，不得兜底成一次质询派发
            {"type": "tool/call", "time": 6500, "data": {"callId": "qp1", "name": "send_message", "arguments": json.dumps(
                {"agent": "q1", "message": f"{q_reply} 进度如何？完成了吗？"}, ensure_ascii=False)}},
        ]
        record = {"case": "auto-topup", "feature": "AR90006", "end_at": "story:submitted", "status": "completed",
                  "run_id": "run-1", "workspace": str(ws)}

        def build(name: str, children: dict[str, list[dict]] | None, *, damage_parent: bool = False,
                  store_parent: bool = True, rows: list[dict] | None = None) -> tuple[Path, dict]:
            """宿主会话库里放好这次运行的原件，再由真实采集器把它们连同清单采进 run。"""
            bundle = root / f"bundle-{name}"
            run = bundle / "cases/auto-topup/run-1"
            (run / "cli-runtime/turn-1").mkdir(parents=True)
            (run / "cli-runtime/turn-1/run.json").write_text(
                json.dumps({"cli": "dsh", "session_id": parent_sid, "turn": 1}), encoding="utf-8")
            (run / "events.jsonl").write_text("\n".join(json.dumps(e, ensure_ascii=False) for e in _public_events(
                "dsh", [("run-a", [_dsh_call("r1", "read", file_path="doc/features/AR90006/AR/story.md"),
                                  _dsh_result("r1", story_text)])])) + "\n", encoding="utf-8")
            store = root / f"dsh-home-{name}" / "sessions" / "2026-12-11"
            if store_parent:
                _session(store / parent_sid / "session.v4.jsonl.zstd", parent_sid,
                         rows if rows is not None else parent_rows, cwd=str(ws.resolve()))
            if damage_parent:
                broken = store / parent_sid / "session.v4.jsonl.zstd"
                broken.write_bytes(broken.read_bytes()[: max(1, broken.stat().st_size // 2)])
            for cid, rows in (children or {}).items():
                _session(store / cid / "session.v4.jsonl.zstd", cid, rows, cwd=str(ws.resolve()), parent_session=parent_sid)
            with mock.patch.dict(os.environ, {"DSH_HOME": str(root / f"dsh-home-{name}")}):
                captured = rmc._capture_native_sessions_into(run, ws, run / "native-sessions")
            rmc.write_case_observation_record({"bundle_root": str(bundle)}, record)
            return run, captured

        # 1) 原件齐：进度查询不计派发；收尾回执齐但报告没落盘，独审仍不是「已完成」
        run_ok, cap_ok = build("ok", {sr_cid: [], q_cid: []})
        self.assertEqual("captured", cap_ok["status"], cap_ok)
        m = measure_run.measure(run_ok / "events.jsonl", run_dir=run_ok)
        d = m["delegations"]
        self.assertTrue(d["delegation_counts_known"])
        self.assertEqual((1, 1, 1, 0), (d["story_review_dispatches"], d["story_review_objects"],
                                        d["story_review_expected_reports"], d["story_review_actual_reports"]))
        self.assertEqual((1, 1, 0, 1), (d["story_review_settled"], d["story_review_replies"],
                                        d["story_review_full_replies"], d["story_review_reports_unknown"]))
        self.assertEqual((0, 1, 2), (d["questioning_dispatches"], d["unresolved_dispatches"],
                                     len(d["non_dispatch_messages"])))
        self.assertEqual(2, m["child_counts"]["sessions"])
        self.assertTrue(m["formal_scoring_allowed"])
        obs = (run_ok.parent / "observation-record.md").read_text(encoding="utf-8")
        self.assertIn("预期报告 1 份、实际已核报告 0 份", obs)
        self.assertIn("未识别派发 1 次（保留原件不确定性）", obs)
        self.assertIn("忽略非派发通信 2 条", obs)

        # 2) 子会话没采到：父侧照实，子侧未知（不是 0）；登记的子会话进待核
        run_nc, cap_nc = build("nochild", None)
        self.assertEqual("incomplete", cap_nc["status"], cap_nc)
        m_nc = measure_run.measure(run_nc / "events.jsonl", run_dir=run_nc)
        self.assertEqual({"sessions": None, "assistant_responses": None, "tool_calls": None, "problems": None},
                         m_nc["child_counts"])
        self.assertEqual({"assistant_responses": 0, "tool_calls": 1}, m_nc["parent_counts"])
        self.assertFalse(m_nc["delegations"]["items"][0]["actual_report"]["verified"])
        self.assertFalse(m_nc["formal_scoring_allowed"])

        # 3) 父件写了一半：采集清单记下解不开，派审计数未知
        run_bad, cap_bad = build("damaged", {sr_cid: [], q_cid: []}, damage_parent=True)
        self.assertEqual("incomplete", cap_bad["status"], cap_bad)
        m_bad = measure_run.measure(run_bad / "events.jsonl", run_dir=run_bad)
        self.assertFalse(m_bad["delegations"]["delegation_counts_known"])
        self.assertIsNone(m_bad["delegations"]["story_review_dispatches"])
        self.assertTrue(m_bad["delegations"]["problems"])
        self.assertIn("派审计数未知（不是 0）", measure_run.render(m_bad))
        obs_bad = (run_bad.parent / "observation-record.md").read_text(encoding="utf-8")
        self.assertIn("派审统计：未知", obs_bad)
        self.assertNotIn("蓝图质询派发 0 次", obs_bad)

        # 4) 宿主会话库里没有原件：只剩采集清单，同样是未知
        run_man, cap_man = build("manifest", None, store_parent=False)
        self.assertEqual("incomplete", cap_man["status"], cap_man)
        m_man = measure_run.measure(run_man / "events.jsonl", run_dir=run_man)
        self.assertFalse(m_man["delegations"]["delegation_counts_known"])
        self.assertIsNone(m_man["delegations"]["questioning_dispatches"])
        self.assertIn("派审计数未知（不是 0）", measure_run.render(m_man))
        obs_man = (run_man.parent / "observation-record.md").read_text(encoding="utf-8")
        self.assertIn("派审统计：未知", obs_man)
        self.assertNotIn("蓝图质询派发 0 次", obs_man)

        # 5) 对照：父会话可读且真的没有派发，计数才是 0（与上面的未知分开）
        idle_rows = [
            {"type": "tool/call", "time": 1000, "data": {"callId": "r0", "name": "read", "arguments": json.dumps(
                {"file_path": "doc/features/AR90006/AR/story.md"})}},
            {"type": "tool/result", "time": 1010, "data": {"message": {
                "toolCallId": "r0", "content": [{"type": "text", "text": "ok"}]}}},
        ]
        run_zero, cap_zero = build("zero", None, rows=idle_rows)
        self.assertEqual("captured", cap_zero["status"], cap_zero)
        d_zero = measure_run.measure(run_zero / "events.jsonl", run_dir=run_zero)["delegations"]
        self.assertTrue(d_zero["delegation_counts_known"])
        self.assertEqual((0, 0, 0, 0), (d_zero["questioning_dispatches"], d_zero["story_review_dispatches"],
                                        d_zero["unresolved_dispatches"], len(d_zero["non_dispatch_messages"])))
        obs_zero = (run_zero.parent / "observation-record.md").read_text(encoding="utf-8")
        self.assertIn("蓝图质询派发 0 次（收尾 0）", obs_zero)
        self.assertIn("Story 独审派发 0 次", obs_zero)


if __name__ == "__main__":
    unittest.main()
