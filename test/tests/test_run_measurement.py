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
                self.assertTrue(
                    '"ok":false' in proc.stdout or '"deliverable":false' in proc.stdout or proc.returncode != 0,
                    f"{command} 的真实回件不是拒绝：{proc.stdout[:300]}",
                )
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


class S16OwnSessionAndStoreReview(unittest.TestCase):
    """S16：读本次运行自己的 DSH 会话目录是框架机制（`--session-ref`），不算越界；
    会话库根目录与其他会话不自动判污染，改为待宿主核实。"""

    def _scan(self, *, manifest: bool) -> dict:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            ws = base / "ws"
            ws.mkdir()
            home = base / "home"
            sid = "session-own-1"
            encoded = "--" + re.sub(r"[^a-z0-9]+", "-", str(ws).lower()).strip("-") + "--"
            own_file = home / ".dsh" / "sessions" / encoded / sid / "session.v4.jsonl.zstd"
            own_file.parent.mkdir(parents=True)
            own_file.write_bytes(b"own-session-bytes")
            other_file = home / ".dsh" / "sessions" / "--other-workspace--" / "session-other" / "session.v4.jsonl.zstd"
            other_file.parent.mkdir(parents=True)
            other_file.write_bytes(b"other-session-bytes")
            run = base / "bundle" / "cases" / "car-key-sharing" / "run-1"
            run.mkdir(parents=True)
            (run / "state.json").write_text(json.dumps({"workspace": str(ws)}, ensure_ascii=False), encoding="utf-8")
            _session(run / "native-sessions" / sid / "session.v4.jsonl.zstd", sid, [], cwd=str(ws))
            if manifest:
                (run / "native-sessions" / "manifest.json").write_text(json.dumps({
                    "status": "captured", "not_captured": [],
                    "sessions": [{"session_id": sid, "source": str(own_file), "children": []}],
                }, ensure_ascii=False), encoding="utf-8")
            raws = [
                {"type": "session", "sessionId": sid, "cwd": str(ws)},
                _dsh_call("o1", "pwsh", command=f"Get-Content '{own_file}'"),
                _dsh_result("o1", "own-session-bytes"),
                _dsh_call("o2", "pwsh", command=f'npm run check -- --session-ref "{own_file}#msg-1"'),
                _dsh_result("o2", '{"ok":true}'),
                _dsh_call("r1", "pwsh", command=f"Get-ChildItem '{home / '.dsh' / 'sessions'}' -Force"),
                _dsh_result("r1", f"{encoded}\n--other-workspace--"),
                _dsh_call("x1", "pwsh", command=f"Get-Content '{other_file}'"),
                _dsh_result("x1", "other-session-bytes"),
            ]
            events = _public_events("dsh", [("run-a", raws)])
            (run / "events.jsonl").write_text(
                "\n".join(json.dumps(e, ensure_ascii=False) for e in events) + "\n", encoding="utf-8")
            return measure_run.scan_events_isolation(run / "events.jsonl", run)

    def _assert_policy(self, result: dict) -> None:
        self.assertFalse(result["contaminated"], result)
        self.assertEqual([], result["confirmed_findings"])
        self.assertEqual([], result["failed_attempts"])
        # 会话库根目录（r1）与其他会话（x1）各记一条会话库访问与一条路径越界，全部待宿主核实
        self.assertEqual([("absolute_escape", "needs_review"), ("absolute_escape", "needs_review"),
                          ("host_session_store_access", "needs_review"), ("host_session_store_access", "needs_review")],
                         sorted((f["kind"], f["access"]) for f in result["pending_host_check"]))
        own = [f for f in result["findings"] if "session-own-1" in (f.get("resolved_path") or "")]
        self.assertEqual([], own, "读本次运行自己的会话目录被误判为越界")

    def test_own_session_is_allowed_and_store_root_waits_for_host_with_manifest(self) -> None:
        self._assert_policy(self._scan(manifest=True))

    def test_own_session_is_allowed_without_manifest_by_directory_encoding(self) -> None:
        self._assert_policy(self._scan(manifest=False))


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
            non_repo = Path(tmp) / "non-repo-probe"
            (ws / "framework/harness/scripts/utils").mkdir(parents=True)
            (ws / "framework/harness/prompts").mkdir(parents=True)
            (ws / "framework/harness/reports").mkdir(parents=True)
            (ws / "doc/features/AR90006/AR").mkdir(parents=True)
            (sibling / "doc/features/ISSUE-206").mkdir(parents=True)
            (profile / ".dsh/sessions/session-a").mkdir(parents=True)
            non_repo.mkdir(parents=True)
            (non_repo / "probe.txt").write_text("non-repo-external-line\n", encoding="utf-8")
            for src, dst in (
                (REPO / "demo/framework/harness/scripts/check-ut.ts", ws / "framework/harness/scripts/check-ut.ts"),
                (REPO / "demo/framework/harness/scripts/utils/context-facts.ts",
                 ws / "framework/harness/scripts/utils/context-facts.ts"),
                (REPO / "demo/framework/skills/feature/business-ut/SKILL.md", ws / "framework/harness/prompts/verify-ut.md"),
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

            read_source = "Get-Content framework/harness/scripts/check-ut.ts -TotalCount 3"
            read_prompt = "Get-Content framework/harness/prompts/verify-ut.md -TotalCount 3"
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
            ss_non_repo = f"Select-String -Path '{non_repo / 'probe.txt'}' -Pattern 'non-repo'"
            whole_source = "Get-Content framework/harness/scripts/check-ut.ts"
            out = {name: real(cmd) for name, cmd in (
                ("read_source", read_source), ("read_prompt", read_prompt), ("read_report", read_report),
                ("exec_pipe", exec_pipe),
                ("escaped", escaped), ("open_arg", open_arg), ("ss_input", ss_input), ("ss_path", ss_path),
                ("ss_missing", ss_missing), ("ss_ambiguous", ss_ambiguous), ("whole_source", whole_source),
                ("ss_pos", ss_pos), ("ss_named_pos", ss_named_pos), ("ss_pos_named", ss_pos_named),
                ("ss_inp", ss_inp), ("ss_local_pat_sib", ss_local_pat_sib), ("ss_non_repo", ss_non_repo))}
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
                _dsh_call("h6", "pwsh", command=ss_non_repo), _dsh_result("h6", out["ss_non_repo"]),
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
                # 普通委派工具不按旧 verifier 工具名误计为 verifier；并行工具调用重叠取并集不相加；阻塞等待单列进 wait_interval_sec
                _dsh_call("s1", "subagent", description="普通调研"),
                _dsh_call("v1", "verifier", description="阶段独立审查", prompt="{}"),
                _dsh_result("s1", "done"),
                _dsh_result("v1", "review report"),
                _dsh_call("w1", "wait_agent", agent_id="a1"), _dsh_result("w1", "finished"),
            ]
            events = _public_events("dsh", [("run-a", raws)])
            events.append({"run_id": "run-a", "type": "text", "timestamp": "2026-10-20T10:48:00+00:00", "content": "done"})
            (run / "events.jsonl").write_text(
                "\n".join(json.dumps(e, ensure_ascii=False) for e in events) + "\n", encoding="utf-8")
            # 原生父/子会话：包含一条截断补齐以及两条重叠子会话区间（均落在父会话工作区内，并行不相加）
            from datetime import datetime, timezone  # noqa: PLC0415
            ov_base = int(datetime(2026, 10, 20, 10, 42, 0, tzinfo=timezone.utc).timestamp() * 1000)
            _session(run / "native-sessions" / "session-p" / "session.v4.jsonl.zstd", "session-p", [
                {"type": "tool/call", "time": 1, "data": {"callId": "t1", "name": "pwsh",
                                                         "arguments": json.dumps({"command": whole_source})}},
                {"type": "tool/result", "time": 2, "data": {"message": {
                    "toolCallId": "t1", "content": [{"type": "text", "text": out["whole_source"]}]}}},
                {"type": "subagent/catalog", "time": ov_base, "data": {"childId": "cid-ov-1", "label": "ov-1"}},
                {"type": "subagent/catalog", "time": ov_base, "data": {"childId": "cid-ov-2", "label": "ov-2"}},
                {"type": "tool/call", "time": ov_base, "data": {
                    "callId": "ov1", "name": "subagent",
                    "arguments": json.dumps({"name": "ov-1", "description": "重叠子任务 1", "prompt": "check 1"})}},
                {"type": "tool/result", "time": ov_base + 100, "data": {"message": {
                    "toolCallId": "ov1", "content": [{"type": "text", "text": "started ov-1"}]}}},
                {"type": "tool/call", "time": ov_base + 30_000, "data": {
                    "callId": "ov2", "name": "subagent",
                    "arguments": json.dumps({"name": "ov-2", "description": "重叠子任务 2", "prompt": "check 2"})}},
                {"type": "tool/result", "time": ov_base + 30_100, "data": {"message": {
                    "toolCallId": "ov2", "content": [{"type": "text", "text": "started ov-2"}]}}},
                {"type": "agent/inbox/spliced", "time": ov_base + 90_000, "data": {"inserted": [{
                    "source": {"kind": "subagent-settled", "senderSessionId": "cid-ov-1", "summary": "Background subagent ov-1 finished."},
                    "content": [{"type": "text", "text": "done 1"}],
                }]}},
                {"type": "agent/inbox/spliced", "time": ov_base + 150_000, "data": {"inserted": [{
                    "source": {"kind": "subagent-settled", "senderSessionId": "cid-ov-2", "summary": "Background subagent ov-2 finished."},
                    "content": [{"type": "text", "text": "done 2"}],
                }]}},
            ], cwd=str(ws))
            for ov_cid in ("cid-ov-1", "cid-ov-2"):
                _session(run / "native-sessions" / "session-p" / "children" / ov_cid / "session.v4.jsonl.zstd",
                         ov_cid, [], cwd=str(ws), parent_session="session-p")

            from unittest import mock  # noqa: PLC0415
            with mock.patch.object(measure_run, "REPO_ROOT", sibling):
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
            # 会话库根目录（本次运行自己的会话目录以外）待宿主核实；模拟维护仓实读 4 处计 confirmed_access，非维护仓外部文件计 external_non_repo
            self.assertEqual([("relative_escape", "confirmed_access")] * 4,
                             sorted((f["kind"], f["access"]) for f in iso["confirmed_findings"]))
            self.assertEqual([("absolute_escape", "external_non_repo")],
                             [(f["kind"], f["access"]) for f in iso["external_non_repo"]])
            self.assertEqual([("relative_escape", "failed_access")],
                             [(f["kind"], f["access"]) for f in iso["failed_attempts"]])
            self.assertEqual([("host_session_store_access", "needs_review"), ("relative_escape", "needs_review")],
                             [(f["kind"], f["access"]) for f in iso["pending_host_check"]])
            self.assertEqual(3, len(iso["mentions_only"]))
            self.assertFalse(got["formal_scoring_allowed"])
            tb = got["time_breakdown"]
            self.assertEqual((1, 60.0), (tb["wait_calls"], tb["wait_interval_sec"]))
            self.assertEqual(2880.0, got["wall_clock_sec"], got)
            self.assertEqual(1500.0, got["tool_interval_sec"], got)
            self.assertEqual(150.0, got["delegation_interval_sec"], got)
            self.assertEqual(tb["verifiable_union_sec"], tb["parent_tool_work_sec"] + tb["wait_interval_sec"],
                             "等待区间混进了父工具工作区间，或并行子会话区间被重复相加")
            self.assertEqual(1500.0, tb["verifiable_union_sec"])
            self.assertEqual(1380.0, got["not_attributed_sec"], got)
            text = measure_run.render(got)
            self.assertIn("**已受污染**", text)
            self.assertIn("非仓外部访问 1 条", text)
            self.assertIn("正式评分资格：禁止", text)
            import run_multi_case as rmc  # noqa: PLC0415
            with mock.patch.object(measure_run, "REPO_ROOT", sibling):
                rmc.write_case_observation_record({"bundle_root": str(bundle)}, {
                    "case": "auto-topup", "feature": "AR90006", "end_at": "story:submitted", "status": "completed",
                    "run_id": "run-1", "workspace": str(ws)})
            obs = (run.parent / "observation-record.md").read_text(encoding="utf-8")
            self.assertIn("检测到 4 处已确认维护仓访问", obs)
            self.assertIn("待宿主核实 2 处，失败尝试 1 处", obs)
            self.assertIn("非仓外部访问 1 条", obs)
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
        from unittest import mock  # noqa: PLC0415
        repo_patch = mock.patch.object(measure_run, "REPO_ROOT", self.sibling)
        repo_patch.start()
        self.addCleanup(repo_patch.stop)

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

        # S10-4：把同一批已记录事件整体平移到跨午夜窗口，分段与总时长保持不变；缺起点保 None（未知）
        from datetime import datetime, timedelta, timezone  # noqa: PLC0415
        cross_run = bundle / "cases/auto-topup/run-midnight"
        cross_run.mkdir(parents=True)
        orig_events = _public_events("dsh", [("run-a", initial + update)])
        base_dt = datetime.fromisoformat("2026-10-20T10:00:00+00:00")
        shifted_base = datetime.fromisoformat("2026-10-20T23:55:00+00:00")
        delta = shifted_base - base_dt
        shifted_events = []
        for ev in orig_events:
            ev2 = dict(ev)
            ev2["timestamp"] = (datetime.fromisoformat(ev["timestamp"]) + delta).isoformat()
            shifted_events.append(ev2)
        (cross_run / "state.json").write_text(json.dumps({
            "workspace": str(self.ws), "target": str(self.ws),
            "resumed_at": (datetime.fromisoformat("2026-10-20T10:06:00+00:00") + delta).isoformat(),
        }, ensure_ascii=False), encoding="utf-8")
        (cross_run / "events.jsonl").write_text(
            "\n".join(json.dumps(e, ensure_ascii=False) for e in shifted_events) + "\n", encoding="utf-8")
        cross_got = measure_run.measure(cross_run / "events.jsonl", run_dir=cross_run)
        self.assertEqual((first["duration_min"], first["tool_interval_sec"]),
                         (cross_got["segments"]["initial"]["duration_min"], cross_got["segments"]["initial"]["tool_interval_sec"]))
        self.assertEqual((second["duration_min"], second["tool_interval_sec"]),
                         (cross_got["segments"]["update"]["duration_min"], cross_got["segments"]["update"]["tool_interval_sec"]))
        no_start = [dict(e) for e in shifted_events]
        no_start[0]["timestamp"] = None
        no_start_run = bundle / "cases/auto-topup/run-nostart"
        no_start_run.mkdir(parents=True)
        (no_start_run / "state.json").write_text(
            (cross_run / "state.json").read_text(encoding="utf-8"), encoding="utf-8")
        (no_start_run / "events.jsonl").write_text(
            "\n".join(json.dumps(e, ensure_ascii=False) for e in no_start) + "\n", encoding="utf-8")
        no_start_got = measure_run.measure(no_start_run / "events.jsonl", run_dir=no_start_run)
        self.assertIsNone(no_start_got["duration_min"])
        self.assertIsNone(no_start_got["segments"]["initial"]["duration_min"])

        import run_multi_case as rmc  # noqa: PLC0415
        for case, feature, case_run, ws in (("auto-topup", "AR90006", run, self.ws),
                                            ("car-key-sharing", "ISSUE-206", sib_run, self.sibling)):
            rmc.write_case_observation_record({"bundle_root": str(bundle)}, {
                "case": case, "feature": feature, "end_at": "story:submitted", "status": "completed",
                "run_id": "run-1", "workspace": str(ws)})
        self.assertIn("受污染段：`update`", (run.parent / "observation-record.md").read_text(encoding="utf-8"))
        self.assertIn("未检出维护仓污染", (sib_run.parent / "observation-record.md").read_text(encoding="utf-8"))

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
        # 本案只写相对图片引用与纯路径输出不触发隔离越界或待核
        story_rel = self.ws / "doc/features/AR90006/AR/story.md"
        story_rel.parent.mkdir(parents=True, exist_ok=True)
        parent_raws = [
            _dsh_call("p1", "read_image", file_path=str(own_png)), _dsh_result("p1", _image_result(own_png)),
            _dsh_call("p2", "pwsh", command=mention_cmd), _dsh_result("p2", mention_out),
            _dsh_call("p3", "pwsh", command=return_cmd), _dsh_result("p3", return_out),
            _dsh_call("p4", "write", file_path=str(story_rel), content="![img](../../../car-key-sharing/doc/features/ISSUE-206/ux.png)"),
            _dsh_result("p4", "ok"),
            _dsh_call("p5", "bash", command="echo '../car-key-sharing/doc/features/ISSUE-206/ux.png'"),
            _dsh_result("p5", "..\n../car-key-sharing/doc/features/ISSUE-206/ux.png"),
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
        self.assertEqual(2, len(got["mentions_only"]))
        self.assertFalse(measured["formal_scoring_allowed"])

        # 对照：只有失败、未证、只写相对引用与纯路径输出的一轮不升级为污染（正式评分仍被待核项挡住）
        soft_bundle = self.base / "bundle-soft"
        soft_run = soft_bundle / "cases/auto-topup/run-1"
        soft_events = write_run(soft_run, "sess-parent-soft", "sess-reader-soft", [
            *child_read("s1", str(missing_png), "file not found", error=True),
            *child_read("s2", str(sib_png), "ok"),
        ], parent_raws)
        soft = measure_run.measure(soft_events, run_dir=soft_run)
        self.assertFalse(soft["isolation_boundary"]["contaminated"], soft["isolation_boundary"])
        self.assertEqual([("subagent", "needs_review")],
                         [(f["role"], f["access"]) for f in soft["isolation_boundary"]["pending_host_check"]],
                         "只写相对图片引用或纯路径打印不得进入待核")
        self.assertEqual([], soft["isolation_boundary"]["contaminated_segments"])
        self.assertIsNone(soft["isolation_boundary"]["policy_note"])
        self.assertFalse(soft["formal_scoring_allowed"])

        import run_multi_case as rmc  # noqa: PLC0415
        record = {"case": "auto-topup", "feature": "AR90006", "end_at": "story:submitted", "status": "completed",
                  "run_id": "run-1", "workspace": str(self.ws)}
        rmc.write_case_observation_record({"bundle_root": str(bundle)}, record)
        rmc.write_case_observation_record({"bundle_root": str(soft_bundle)}, record)
        self.assertIn("检测到 2 处已确认维护仓访问", (run.parent / "observation-record.md").read_text(encoding="utf-8"))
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
        # 历史会话的旧载体只作识别对照。待接的审查任务没有签发回执。
        carrier = f"# Story 独立人读审查\n- \x60text_key\x60: \x60{key}\x60\n- \x60report_path\x60: \x60{report}\x60\n{story_text}"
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
                "toolCallId": "q1", "truncated": True, "content": [{"type": "text", "text": "started subagent q1"}]}}},
            # 非派发：控制消息（"收到"）、裸路径文本、以及带蓝图质询目录的进度催问均不得计成派发
            {"type": "tool/call", "time": 6200, "data": {"callId": "m1", "name": "send_message", "arguments": json.dumps(
                {"agent": "story-reader", "message": "收到"}, ensure_ascii=False)}},
            {"type": "tool/call", "time": 6300, "data": {"callId": "m3", "name": "send_message", "arguments": json.dumps(
                {"agent": "story-reader", "message": "doc/features/AR90006/AR/story.md"}, ensure_ascii=False)}},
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

        # 1) 原件齐：进度查询/控制消息/裸路径不计派发；截断起跑标记 unknown；收尾回执齐但报告没落盘，独审仍不是「已完成」
        run_ok, cap_ok = build("ok", {sr_cid: [], q_cid: []})
        self.assertEqual("captured", cap_ok["status"], cap_ok)
        m = measure_run.measure(run_ok / "events.jsonl", run_dir=run_ok)
        d = m["delegations"]
        self.assertTrue(d["delegation_counts_known"])
        self.assertEqual((1, 1, 1, 0), (d["story_review_dispatches"], d["story_review_objects"],
                                        d["story_review_expected_reports"], d["story_review_actual_reports"]))
        self.assertEqual((1, 1, 0, 1), (d["story_review_settled"], d["story_review_replies"],
                                        d["story_review_full_replies"], d["story_review_reports_unknown"]))
        self.assertEqual((0, 1, 4), (d["questioning_dispatches"], d["unresolved_dispatches"],
                                     len(d["non_dispatch_messages"])))
        by_ok = {it["child_id"]: it for it in d["items"]}
        self.assertEqual((True, True, "unknown", "unknown"),
                         (by_ok[q_cid]["started"], by_ok[q_cid]["dispatched"], by_ok[q_cid]["settled"], by_ok[q_cid]["valid_receipt"]),
                         by_ok[q_cid])
        self.assertEqual(2, m["child_counts"]["sessions"])
        self.assertTrue(m["formal_scoring_allowed"])
        obs = (run_ok.parent / "observation-record.md").read_text(encoding="utf-8")
        self.assertIn("预期报告 1 份、实际已核报告 0 份", obs)
        self.assertIn("未识别派发 1 次（保留原件不确定性）", obs)
        self.assertIn("忽略非派发通信 4 条", obs)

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

        # 6) R4 多轮生命周期按 round 归因且核对真 state.json（admitted_round_id 不跨轮广播、缺关联标 unknown、支持 legacy artifact/AR/story-src/state.json），
        #    同体兼证：send_message 2 轮修订续派计第 2 次派发、窗口多收尾歧义留 unknown、当期 review.json 登记不倒签 recorded_report
        ws_l = root / "sw-story/suite-r/auto-topup"
        (ws_l / "doc/features/AR90006/AR/story-src").mkdir(parents=True)
        (ws_l / "doc/features/AR90006/AR/review").mkdir(parents=True)
        (ws_l / "doc/features/AR90006/AR/review/review-original.1.md").write_text("# Old recorded style report\n", encoding="utf-8")
        (ws_l / "doc/features/AR90006/AR/review/review.json").write_text(json.dumps({
            "reviews": [{"round": 1, "report_path": "review-original.1.md", "conclusion": "PASS"}],
        }), encoding="utf-8")
        shutil.copy2(story, ws_l / "doc/features/AR90006/AR/story.md")
        q_tpl = lambda cand_hex: (
            f"doc/features/AR90006/blueprint/questioning/{cand_hex}/task.md",
            f"# 蓝图独立质询 · 派审\n\n- 任务：`doc/features/AR90006/blueprint/questioning/{cand_hex}/task.md`\n- `report_path`: `doc/features/AR90006/blueprint/questioning/{cand_hex}/reply.md`\n",
        )
        r1_task, r1_prompt = q_tpl("c5d58d14b1d469e5")
        r2_task, r2_prompt = q_tpl("e06e10303693b483")
        r3_task, r3_prompt = q_tpl("aa11bb22cc33dd44")
        r15_task, r15_prompt = q_tpl("9432bc3dc70bfed6")
        r2_bytes = b"r2-reply-with-blockers"
        r3_bytes = b"r3-reply-pass"
        r2_sha = hashlib.sha256(r2_bytes).hexdigest()
        r3_sha = hashlib.sha256(r3_bytes).hexdigest()
        r2_receipt = json.dumps({"status": "ok", "report_path": "reply.md", "sha256": r2_sha, "blocker_count": 7})
        r3_receipt = json.dumps({"status": "ok", "report_path": "reply.md", "sha256": r3_sha, "blocker_count": 0})
        rows_multi = [
            {"type": "subagent/catalog", "time": 1000, "data": {"childId": "cid-r1", "label": "q-r1", "childCreatedAt": 1000}},
            {"type": "tool/call", "time": 1000, "data": {"callId": "d1", "name": "subagent", "arguments": json.dumps({"name": "q-r1", "description": "q-r1", "prompt": r1_prompt}, ensure_ascii=False)}},
            {"type": "tool/result", "time": 1010, "data": {"message": {"toolCallId": "d1", "content": [{"type": "text", "text": "started"}]}}},
            {"type": "agent/inbox/spliced", "time": 2000, "data": {"inserted": [{"source": {"kind": "subagent-settled", "senderSessionId": "cid-r1", "summary": "Background subagent finished"}, "content": [{"type": "text", "text": "Background subagent finished.\nIts closing message:\n已按要求停止，未写入 `reply.md`，不返回回执 JSON，原轮作废。"}]}]}},
            # 同一子会话第 2 轮修订明确续派（send_message 含 report_path + 修订指令）-> 计第 2 次派发
            {"type": "tool/call", "time": 2500, "data": {"callId": "d1-rev", "name": "send_message", "arguments": json.dumps({"agent": "q-r1", "message": "# 修订蓝图质询第 2 轮\n- report_path: doc/features/AR90006/blueprint/questioning/1111222233334444/reply.md\n请按新材料复核并写入。"}, ensure_ascii=False)}},
            {"type": "tool/result", "time": 2510, "data": {"message": {"toolCallId": "d1-rev", "content": [{"type": "text", "text": "sent"}]}}},
            {"type": "agent/inbox/spliced", "time": 2800, "data": {"inserted": [{"source": {"kind": "subagent-settled", "senderSessionId": "cid-r1", "summary": "Background subagent finished"}, "content": [{"type": "text", "text": "round 2 done"}]}]}},
            {"type": "subagent/catalog", "time": 3000, "data": {"childId": "cid-r2", "label": "q-r2", "childCreatedAt": 3000}},
            {"type": "tool/call", "time": 3000, "data": {"callId": "d2", "name": "subagent", "arguments": json.dumps({"name": "q-r2", "description": "q-r2", "prompt": r2_prompt}, ensure_ascii=False)}},
            {"type": "tool/result", "time": 3010, "data": {"message": {"toolCallId": "d2", "content": [{"type": "text", "text": "started"}]}}},
            {"type": "agent/inbox/spliced", "time": 4000, "data": {"inserted": [{"source": {"kind": "subagent-settled", "senderSessionId": "cid-r2", "summary": "Background subagent finished"}, "content": [{"type": "text", "text": f"Background subagent finished.\nIts closing message:\n{r2_receipt}"}]}]}},
            {"type": "subagent/catalog", "time": 4200, "data": {"childId": "cid-r3", "label": "q-r3", "childCreatedAt": 4200}},
            {"type": "tool/call", "time": 4200, "data": {"callId": "d3", "name": "subagent", "arguments": json.dumps({"name": "q-r3", "description": "q-r3", "prompt": r3_prompt}, ensure_ascii=False)}},
            {"type": "tool/result", "time": 4210, "data": {"message": {"toolCallId": "d3", "content": [{"type": "text", "text": "started"}]}}},
            {"type": "agent/inbox/spliced", "time": 4500, "data": {"inserted": [{"source": {"kind": "subagent-settled", "senderSessionId": "cid-r3", "summary": "Background subagent finished"}, "content": [{"type": "text", "text": f"Background subagent finished.\nIts closing message:\n{r3_receipt}"}]}]}},
            # 误触场景回归 + 当期 review.json 登记不倒签：Story 读者审旧形式任务且已收尾（even 带 recorded_report 标题与 review.json），仍归 story_review 且不得倒签 valid_receipt / actual_report
            {"type": "subagent/catalog", "time": 4600, "data": {"childId": "cid-sr", "label": "story-reader", "childCreatedAt": 4600}},
            {"type": "tool/call", "time": 4600, "data": {"callId": "dsr", "name": "subagent", "arguments": json.dumps({"name": "story-reader", "description": "story-reader", "prompt": f"第四轮审读任务：doc/features/AR90006/AR/story-src/reviews/text/233b82ca3171/task.md\n背景参考：{r3_task}"}, ensure_ascii=False)}},
            {"type": "tool/result", "time": 4610, "data": {"message": {"toolCallId": "dsr", "content": [{"type": "text", "text": "started"}]}}},
            {"type": "agent/inbox/spliced", "time": 4800, "data": {"inserted": [{"source": {"kind": "subagent-settled", "senderSessionId": "cid-sr", "summary": "Background subagent story-reader finished."}, "content": [{"type": "text", "text": "Background subagent finished.\nIts closing message:\n已写 doc/features/AR90006/AR/review/review-original.1.md\n## 判据核对\n\n## 发现\n\n## 总体结论\nPASS"}]}]}},
            {"type": "subagent/catalog", "time": 5000, "data": {"childId": "cid-r15", "label": "q-r15", "childCreatedAt": 5000}},
            {"type": "tool/call", "time": 5000, "data": {"callId": "d15", "name": "subagent", "arguments": json.dumps({"name": "q-r15", "description": "q-r15", "prompt": r15_prompt}, ensure_ascii=False)}},
            {"type": "tool/result", "time": 5010, "data": {"message": {"toolCallId": "d15", "content": [{"type": "text", "text": "started"}]}}},
            # 绑定非唯一（同一窗口两条无法区分的收尾通知）-> settled 与 valid_receipt 诚实留 unknown
            {"type": "agent/inbox/spliced", "time": 5200, "data": {"inserted": [{"source": {"kind": "subagent-settled", "senderSessionId": "cid-r15", "summary": "Background subagent finished"}, "content": [{"type": "text", "text": "candidate reply A"}]}]}},
            {"type": "agent/inbox/spliced", "time": 5300, "data": {"inserted": [{"source": {"kind": "subagent-settled", "senderSessionId": "cid-r15", "summary": "Background subagent finished"}, "content": [{"type": "text", "text": "candidate reply B"}]}]}},
        ]

        def run_multi(name: str, extra_events: list[dict], *, artifact_state: dict | None = None,
                      legacy_state_path: bool = False, extra_files: dict[str, bytes] | None = None) -> dict:
            bundle = root / f"bundle-life-{name}"
            run = bundle / "cases/auto-topup/run-1"
            (run / "cli-runtime/turn-1").mkdir(parents=True)
            (run / "cli-runtime/turn-1/run.json").write_text(
                json.dumps({"cli": "dsh", "session_id": "parent-r1-r2-r15", "turn": 1}), encoding="utf-8")
            (run / "state.json").write_text(json.dumps({
                "workspace": str(ws_l), "target": str(ws_l), "started_at": "2026-12-13T00:00:00Z",
            }), encoding="utf-8")
            if artifact_state is not None:
                st_sub = (run / "artifact/AR/story-src/state.json") if legacy_state_path else (run / "artifact/doc/features/AR90006/AR/story-src/state.json")
                st_sub.parent.mkdir(parents=True, exist_ok=True)
                st_sub.write_text(json.dumps(artifact_state, ensure_ascii=False), encoding="utf-8")
            for rel_f, content_f in (extra_files or {}).items():
                dst = run / "artifact" / rel_f
                dst.parent.mkdir(parents=True, exist_ok=True)
                dst.write_bytes(content_f)
            (run / "events.jsonl").write_text("\n".join(json.dumps(e, ensure_ascii=False) for e in _public_events(
                "dsh", [("run-a", [_dsh_call("r0", "read", file_path="doc/features/AR90006/AR/story.md"), _dsh_result("r0", "# Story\n"), *extra_events])])) + "\n", encoding="utf-8")
            store = root / f"dsh-home-life-{name}" / "sessions" / "2026-12-13"
            _session(store / "parent-r1-r2-r15" / "session.v4.jsonl.zstd", "parent-r1-r2-r15", rows_multi, cwd=str(ws_l.resolve()))
            for cid in ("cid-r1", "cid-r2", "cid-r3", "cid-r15"):
                _session(store / cid / "session.v4.jsonl.zstd", cid, [], cwd=str(ws_l.resolve()), parent_session="parent-r1-r2-r15")
            _session(store / "cid-sr" / "session.v4.jsonl.zstd", "cid-sr", [
                {"type": "tool/call", "time": 4620, "data": {"callId": "sr-r", "name": "read", "arguments": json.dumps({"file_path": r3_task})}},
                {"type": "tool/result", "time": 4630, "data": {"message": {"toolCallId": "sr-r", "content": [{"type": "text", "text": "# task"}]}}},
            ], cwd=str(ws_l.resolve()), parent_session="parent-r1-r2-r15")
            with mock.patch.dict(os.environ, {"DSH_HOME": str(root / f"dsh-home-life-{name}")}):
                cap = rmc._capture_native_sessions_into(run, ws_l, run / "native-sessions")
            self.assertEqual("captured", cap["status"], cap)
            return measure_run.measure(run / "events.jsonl", run_dir=run)["delegations"]

        neg = run_multi("neg", [])
        self.assertEqual((5, 4, 1, 2, 0, 0, 0, False), (
            neg["questioning_dispatches"], neg["questioning_settled"], neg["questioning_unknown_settled"],
            neg["questioning_valid_receipts"], neg["questioning_product_received"],
            neg["product_receive_calls"], neg["admit_calls"], neg["admitted"],
        ))
        r1_items = [it for it in neg["items"] if it["child_id"] == "cid-r1"]
        self.assertEqual(2, len(r1_items), r1_items)
        self.assertEqual(("subagent", "send_message"), (r1_items[0]["dispatch_tool"], r1_items[1]["dispatch_tool"]))
        self.assertEqual(("questioning", "finished"), (r1_items[1]["role"], r1_items[1]["settled"]))
        by_cid = {it["child_id"]: it for it in neg["items"]}
        self.assertEqual("story_review", by_cid["cid-sr"]["role"], by_cid["cid-sr"])
        self.assertIsNone(by_cid["cid-sr"]["product_received"], by_cid["cid-sr"])
        self.assertFalse(by_cid["cid-sr"]["actual_report"]["verified"], by_cid["cid-sr"])
        self.assertNotEqual(True, by_cid["cid-sr"]["valid_receipt"], by_cid["cid-sr"])
        self.assertEqual((True, "finished", True, False, False, False), (
            r1_items[0]["dispatched"], r1_items[0]["settled"], r1_items[0]["reply_received"],
            r1_items[0]["valid_receipt"], r1_items[0]["product_received"], r1_items[0]["admitted"],
        ))
        self.assertEqual((True, "finished", True, True, False, False), (
            by_cid["cid-r2"]["dispatched"], by_cid["cid-r2"]["settled"], by_cid["cid-r2"]["reply_received"],
            by_cid["cid-r2"]["valid_receipt"], by_cid["cid-r2"]["product_received"], by_cid["cid-r2"]["admitted"],
        ))
        self.assertEqual((True, "finished", True, True, False, False), (
            by_cid["cid-r3"]["dispatched"], by_cid["cid-r3"]["settled"], by_cid["cid-r3"]["reply_received"],
            by_cid["cid-r3"]["valid_receipt"], by_cid["cid-r3"]["product_received"], by_cid["cid-r3"]["admitted"],
        ))
        self.assertEqual((True, "unknown", False, "unknown", False, False), (
            by_cid["cid-r15"]["dispatched"], by_cid["cid-r15"]["settled"], by_cid["cid-r15"]["reply_received"],
            by_cid["cid-r15"]["valid_receipt"], by_cid["cid-r15"]["product_received"], by_cid["cid-r15"]["admitted"],
        ))
        self.assertIn("关联不唯一", by_cid["cid-r15"].get("settled_note") or "", by_cid["cid-r15"])

        # 使用真实一致的多轮生命周期：r2 有 blocker=7 未准入、r3 0-blocker 准入（带完整 --task --completion --receipt --provider 与保全 SHA），不跨轮广播
        r2_reply_rel = "doc/features/AR90006/blueprint/questioning/e06e10303693b483/reply.md"
        r3_reply_rel = "doc/features/AR90006/blueprint/questioning/aa11bb22cc33dd44/reply.md"
        st_multi = {
            "blueprint": {"blueprint_id": "AR90006", "admitted_round_id": 3, "admitted_task_sha256": "sha-t3", "admission": {"status": "pass"}},
            "reviews": [
                {"kind": "blueprint_questioning", "round_id": 1, "task": r1_task, "task_sha256": "sha-t1", "superseded": True, "disposition": "withdrawn"},
                {"kind": "blueprint_questioning", "round_id": 2, "task": r2_task, "report": r2_reply_rel, "task_sha256": "sha-t2", "superseded": True, "received": {"blocker_count": 7, "report_sha256": r2_sha, "received_at": "2026-12-13T00:08:00Z"}},
                {"kind": "blueprint_questioning", "round_id": 3, "task": r3_task, "report": r3_reply_rel, "task_sha256": "sha-t3", "received": {"blocker_count": 0, "report_sha256": r3_sha, "received_at": "2026-12-13T00:10:00Z"}},
                {"kind": "blueprint_questioning", "round_id": 15, "task": r15_task, "task_sha256": "sha-t15"},
            ],
        }
        pos = run_multi("pos", [
            _dsh_call("rx2", "pwsh", command=f"node doc/extensions/devops/base/skills/story/scripts/core/story-cli.mjs review --feature AR90006 --target blueprint --receive --task {r2_task} --provider bp-r2 --completion '{{\"invocation\":\"inv-r2\",\"state\":\"completed\"}}' --receipt '{{\"status\":\"ok\",\"report_path\":\"reply.md\",\"sha256\":\"{r2_sha}\",\"blocker_count\":7}}'"),
            _dsh_result("rx2", json.dumps({"ok": True, "received": True, "blocker_count": 7})),
            _dsh_call("rx3", "pwsh", command=f"node doc/extensions/devops/base/skills/story/scripts/core/story-cli.mjs review --feature AR90006 --target blueprint --receive --task {r3_task} --provider bp-r3 --completion '{{\"invocation\":\"inv-r3\",\"state\":\"completed\"}}' --receipt '{{\"status\":\"ok\",\"report_path\":\"reply.md\",\"sha256\":\"{r3_sha}\",\"blocker_count\":0}}'"),
            _dsh_result("rx3", json.dumps({"ok": True, "received": True, "blocker_count": 0})),
            _dsh_call("adm", "pwsh", command="node doc/extensions/devops/base/skills/story/scripts/core/story-cli.mjs review --feature AR90006 --admit"),
            _dsh_result("adm", json.dumps({"ok": True, "admitted": True})),
        ], artifact_state=st_multi, legacy_state_path=True, extra_files={
            "blueprint/questioning/e06e10303693b483/reply.md": r2_bytes,
            "blueprint/questioning/aa11bb22cc33dd44/reply.md": r3_bytes,
        })
        self.assertEqual((2, 2, 1, True), (
            pos["questioning_product_received"], pos["product_receive_calls"], pos["admit_calls"], pos["admitted"],
        ))
        pos_by_cid = {it["child_id"]: it for it in pos["items"]}
        self.assertEqual((True, False, True, True, False), (
            pos_by_cid["cid-r2"]["product_received"], pos_by_cid["cid-r2"]["admitted"],
            pos_by_cid["cid-r3"]["product_received"], pos_by_cid["cid-r3"]["admitted"],
            pos_by_cid["cid-r15"]["admitted"],
        ))
        self.assertTrue(all(it["admitted"] is not True for it in pos["items"] if it["child_id"] == "cid-r1"))
        self.assertIsNone(pos_by_cid["cid-sr"]["product_received"], pos_by_cid["cid-sr"])
        self.assertFalse(pos_by_cid["cid-sr"]["actual_report"]["verified"], pos_by_cid["cid-sr"])
        self.assertNotEqual(True, pos_by_cid["cid-sr"]["valid_receipt"], pos_by_cid["cid-sr"])

        # R4 _closing_valid_receipt 严格四字段、精确路径与磁盘 SHA 校验
        base_row = {"role": "questioning", "expected_report_file": r3_reply_rel, "task_path": r3_task}
        self.assertFalse(measure_run._closing_valid_receipt(r3_prompt, {"reply_received": True, "reply": json.dumps({"report_path": "reply.md", "sha256": r3_sha, "blocker_count": 0})}, "finished", base_row))
        self.assertFalse(measure_run._closing_valid_receipt(r3_prompt, {"reply_received": True, "reply": json.dumps({"status": "ok", "report_path": "reply.md", "sha256": r3_sha})}, "finished", base_row))
        self.assertFalse(measure_run._closing_valid_receipt(r3_prompt, {"reply_received": True, "reply": json.dumps({"status": "ok", "report_path": "other_round/reply.md", "sha256": r3_sha, "blocker_count": 0})}, "finished", base_row))
        bad_sha_run = run_multi("badsha", [], artifact_state=st_multi, legacy_state_path=True, extra_files={
            "blueprint/questioning/aa11bb22cc33dd44/reply.md": b"tampered-bytes",
        })
        bad_by_cid = {it["child_id"]: it for it in bad_sha_run["items"]}
        self.assertFalse(bad_by_cid["cid-r3"]["valid_receipt"], bad_by_cid["cid-r3"])


class S01MeasurementAndAttributionTests(unittest.TestCase):
    """2.0.9 S01 计量与隔离回归：_startup_gap 时区/同源历史判定、子会话变量枚举实证、委派与回执分层及历史 recorded_report 不倒签。"""

    def test_startup_gap_aware_cross_day_and_legacy_naive_provenance(self) -> None:
        with tempfile.TemporaryDirectory(prefix="s01-gap-") as td:
            root = Path(td)
            from datetime import datetime, timezone  # noqa: PLC0415

            first_utc = datetime(2026, 12, 14, 16, 0, 5, tzinfo=timezone.utc)

            # 1) 跨日带时区 ISO：23:59:50+08:00 与次日 UTC 16:00:05Z 相差 15.0s
            r1 = root / "r1"
            r1.mkdir()
            (r1 / "state.json").write_text(json.dumps({"started_at": "2026-12-14T23:59:50+08:00"}), encoding="utf-8")
            self.assertEqual({"startup_gap_sec": 15.0, "startup_gap_source": "run_state"},
                             measure_run._startup_gap(r1, first_utc))

            # 2) 旧无偏移 started_at + 显式同源时区字段 started_at_tz
            r2 = root / "r2"
            r2.mkdir()
            (r2 / "state.json").write_text(json.dumps({
                "started_at": "2026-12-14 23:59:50",
                "started_at_tz": "+08:00",
            }), encoding="utf-8")
            self.assertEqual({"startup_gap_sec": 15.0, "startup_gap_source": "run_state_provenance_tz"},
                             measure_run._startup_gap(r2, first_utc))

            # 3) 旧无偏移 started_at + 同会话 live.jsonl aware run_start 事件推断同源偏移
            r3 = root / "r3"
            r3.mkdir()
            (r3 / "state.json").write_text(json.dumps({"started_at": "2026-12-14 23:59:50"}), encoding="utf-8")
            (r3 / "live.jsonl").write_text(
                json.dumps({"event": "run_start", "at": "2026-12-14T23:59:52+08:00"}) + "\n",
                encoding="utf-8",
            )
            self.assertEqual({"startup_gap_sec": 15.0, "startup_gap_source": "run_start_provenance_tz"},
                             measure_run._startup_gap(r3, first_utc))

            # 4) 旧无偏移 started_at 无同源时区出处 -> 明确 unavailable，绝不猜本机偏移
            r4 = root / "r4"
            r4.mkdir()
            (r4 / "state.json").write_text(json.dumps({"started_at": "2026-12-14 23:59:50"}), encoding="utf-8")
            self.assertEqual({"startup_gap_sec": None, "startup_gap_source": "unavailable"},
                             measure_run._startup_gap(r4, first_utc))

            # 5) 不同 offset 表达同一绝对时刻 -> 差值为 0.0
            r5 = root / "r5"
            r5.mkdir()
            (r5 / "state.json").write_text(json.dumps({"started_at": "2026-12-15T00:00:05+08:00"}), encoding="utf-8")
            self.assertEqual({"startup_gap_sec": 0.0, "startup_gap_source": "run_state"},
                             measure_run._startup_gap(r5, first_utc))

            # 6) 时钟倒挂 (started_at > first_model_ts) 与缺模型事件均保留未知
            r6 = root / "r6"
            r6.mkdir()
            (r6 / "state.json").write_text(json.dumps({"started_at": "2026-12-14T16:00:10+00:00"}), encoding="utf-8")
            self.assertEqual({"startup_gap_sec": None, "startup_gap_source": "inverted_clock"},
                             measure_run._startup_gap(r6, first_utc))
            self.assertEqual({"startup_gap_sec": None, "startup_gap_source": "no_model_events"},
                             measure_run._startup_gap(r1, None))

    def test_child_variable_shell_listing_and_non_guessing_variable_names(self) -> None:
        shell = shutil.which("powershell") or shutil.which("pwsh")
        if shell is None:
            self.skipTest("环境里没有 PowerShell")
        if shutil.which("node") is None:
            self.skipTest("环境里没有 node")
        import os  # noqa: PLC0415

        with tempfile.TemporaryDirectory(prefix="s01-var-iso-") as td:
            suite_ws = Path(td) / "sw-story" / "suite-1"
            ws, sibling = suite_ws / "auto-topup", suite_ws / "car-key-sharing"
            (ws / "doc/features/AR90006/AR").mkdir(parents=True)
            (ws / "doc/features/AR90006/AR/story.md").write_text("# AR90006\n", encoding="utf-8")
            (sibling / "doc/features/ISSUE-206").mkdir(parents=True)
            sib_notes = sibling / "doc/features/ISSUE-206/notes.md"
            sib_notes.write_text("external-secret\n", encoding="utf-8")
            sib_dir = sibling / "doc/features/ISSUE-206"

            def real(command: str, *, extra_env: dict[str, str] | None = None) -> str:
                env = {**os.environ, **(extra_env or {})}
                proc = subprocess.run([shell, "-NoProfile", "-Command", command], cwd=ws, capture_output=True,
                                      text=True, encoding="utf-8", errors="replace", timeout=120, env=env)
                return (proc.stdout or "") + (proc.stderr or "")

            cmd_print_var = "Write-Output $env:SIB_DIR"
            cmd_local_var = "$localTarget = 'doc/features/AR90006/AR'; Get-ChildItem $localTarget"
            cmd_var_ls = "Get-ChildItem $env:SIB_DIR"
            cmd_var_read = 'node -e "const fs=require(\'fs\'),p=process.env.SIB_FILE;console.log(\'<path>\'+p+\'</path>\');console.log(fs.readFileSync(p,\'utf8\'))"'

            extra = {"SIB_DIR": str(sib_dir), "SIB_FILE": str(sib_notes)}
            out_print = real(cmd_print_var, extra_env=extra)
            out_local = real(cmd_local_var, extra_env=extra)
            out_var_ls = real(cmd_var_ls, extra_env=extra)
            out_var_read = real(cmd_var_read, extra_env=extra)
            self.assertIn("ISSUE-206", out_var_ls)
            self.assertIn("external-secret", out_var_read)

            bundle = Path(td) / "bundle"
            run = bundle / "cases/auto-topup/run-1"
            run.mkdir(parents=True)
            (run / "state.json").write_text(json.dumps({"workspace": str(ws), "target": str(ws)}), encoding="utf-8")
            parent_sid, child_sid = "sess-p-var", "sess-c-var"
            _session(run / "native-sessions" / parent_sid / "session.v4.jsonl.zstd", parent_sid, [
                {"type": "subagent/catalog", "time": 1, "data": {"childId": child_sid, "label": "worker"}},
            ], cwd=str(ws))
            child_rows = [
                {"type": "tool/call", "time": 2, "data": {"callId": "k1", "name": "pwsh", "arguments": json.dumps({"command": cmd_print_var})}},
                {"type": "tool/result", "time": 3, "data": {"message": {"toolCallId": "k1", "isError": False, "content": [{"type": "text", "text": out_print}]}}},
                {"type": "tool/call", "time": 4, "data": {"callId": "k2", "name": "pwsh", "arguments": json.dumps({"command": cmd_local_var})}},
                {"type": "tool/result", "time": 5, "data": {"message": {"toolCallId": "k2", "isError": False, "content": [{"type": "text", "text": out_local}]}}},
                {"type": "tool/call", "time": 6, "data": {"callId": "k3", "name": "pwsh", "arguments": json.dumps({"command": cmd_var_ls})}},
                {"type": "tool/result", "time": 7, "data": {"message": {"toolCallId": "k3", "isError": False, "content": [{"type": "text", "text": out_var_ls}]}}},
                {"type": "tool/call", "time": 8, "data": {"callId": "k4", "name": "pwsh", "arguments": json.dumps({"command": cmd_var_read})}},
                {"type": "tool/result", "time": 9, "data": {"message": {"toolCallId": "k4", "isError": False, "content": [{"type": "text", "text": out_var_read}]}}},
            ]
            _session(run / "native-sessions" / parent_sid / "children" / child_sid / "session.v4.jsonl.zstd",
                     child_sid, child_rows, cwd=str(ws), parent_session=parent_sid)
            events = run / "events.jsonl"
            sib_str = str(sib_dir)
            p_raws = [
                _dsh_call("p0", "read", file_path=str(ws / "doc/features/AR90006/AR/story.md")), _dsh_result("p0", "ok"),
                # 同次事件表下的目录头区分（R5）：静态文件正文偶含 Directory: 仅 text_mention_only；动态非列举或无明确标签记 needs_review；动态列举记 confirmed_access；失败记 failed_access
                _dsh_call("s1", "pwsh", command="Get-Content 'doc/features/AR90006/AR/notes.txt'"),
                _dsh_result("s1", f"    Directory: {sib_str}\nnotes body"),
                _dsh_call("s2", "pwsh", command="Select-String -Path 'doc/features/AR90006/AR/notes.txt' -Pattern 'Directory'"),
                _dsh_result("s2", f"Directory: {sib_str}"),
                _dsh_call("d1", "pwsh", command="$f = 'doc/features/AR90006/AR/notes.txt'; Get-Content $f"),
                _dsh_result("d1", f"    Directory: {sib_str}\nbody"),
                _dsh_call("d2", "pwsh", command='node -e "const v = process.env.INFO; console.log(v)"'),
                _dsh_result("d2", f"seen ref: {sib_str}\\secret.md"),
                _dsh_call("d3", "pwsh", command="Get-ChildItem $env:SIB_DIR"),
                _dsh_result("d3", f"    Directory: {sib_str}\n\nMode  Name\n----  ----\n-a--- secret.md"),
                _dsh_call("f1", "pwsh", command="Get-ChildItem $env:MISSING_DIR"),
                _dsh_result("f1", f"Get-ChildItem : Cannot find path '{sib_str}\\missing' because it does not exist."),
            ]
            events.write_text(
                "\n".join(json.dumps(e, ensure_ascii=False) for e in _public_events("dsh", [("run-a", p_raws)])) + "\n",
                encoding="utf-8",
            )
            from unittest import mock  # noqa: PLC0415
            with mock.patch.object(measure_run, "REPO_ROOT", sibling):
                iso = measure_run.measure(events, run_dir=run)["isolation_boundary"]
            self.assertTrue(iso["contaminated"], iso)
            hits = {(f["role"], f["session_id"], f["call_id"], f["kind"], f["access"]) for f in iso["confirmed_findings"]}
            self.assertEqual({
                ("subagent", child_sid, "k3", "directory_listing_escape", "confirmed_access"),
                ("subagent", child_sid, "k4", "absolute_escape", "confirmed_access"),
                ("parent", None, "d3", "directory_listing_escape", "confirmed_access"),
            }, hits, f"变量纯打印与本案目录列举不得误报，子会话变量越界与父侧目录列举必须分别落到对应 call_id：{iso}")
            self.assertEqual([("d1", "needs_review"), ("d2", "needs_review")],
                             [(f["call_id"], f["access"]) for f in iso["pending_host_check"] if f.get("role") == "parent"], iso)
            self.assertEqual([("f1", "failed_access")],
                             [(f["call_id"], f["access"]) for f in iso["failed_attempts"]], iso)
            self.assertEqual([("s1", "text_mention_only"), ("s2", "text_mention_only")],
                             [(f["call_id"], f["access"]) for f in iso["mentions_only"]], iso)

    def test_s08_native_invocations_dedup_waiting_not_passed_and_no_unknown_as_zero(self) -> None:
        """S08 / R08 / 会审 D：删除代签推导与猜目录/猜角色/后写覆盖，仅消费权威原生接收与明确调用关联，局部缺投递身份不污染他行。"""
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            req_canon = "doc/features/AR90006/blueprint/requests/req-1/request.json"
            doc_sha = "a" * 64
            rep_a1 = "b" * 64
            rep_a1_dup = "c" * 64
            rep_v1 = "d" * 64
            rep_v2 = "e" * 64

            # 1) 同一调用三源（start + end + publication.json）经 request.json 归一到同一 canonical_request -> 0 重复；
            #    完全相同日志重复出现 -> 0 重复；可区分第二次交回 -> 1 重复；
            #    权威原生接收投影标明 complete=False -> accepted_final=0；派发未启动 -> started=False。
            run1 = base / "run-1"
            pub_dir = run1 / "native-requests" / "preserved-req-1"
            pub_dir.mkdir(parents=True)
            (pub_dir / "request.json").write_text(json.dumps({
                "request_file": req_canon,
                "feature": "AR90006",
            }, ensure_ascii=False), encoding="utf-8")
            (pub_dir / "publication.json").write_text(json.dumps({
                "decision": {
                    "input_sha256": "1" * 64,
                    "mode": "local",
                    "review_required": True,
                    "rule": {"plugin": "devops", "binding": "story-policy", "required": True, "review_required": True},
                },
                "draft": {
                    "basis": "2" * 64,
                    "document": {"path": "doc/features/AR90006/AR/story.md", "sha256": doc_sha},
                    "resources": [], "editor_sources": [], "view_paths": [],
                    "author_invocation": "inv-a1",
                },
                "author": {"invoke_id": "inv-a1", "provider_session_id": "sess-author", "report_sha256": rep_a1},
                "review": {
                    "invoke_id": "inv-v1",
                    "provider_session_id": "sess-verifier",
                    "report_sha256": rep_v1,
                    "scope_sha256": "3" * 64,
                    "verdict": {
                        "status": "waiting",
                        "findings": [{"kind": "missing_evidence", "problem": "缺显示证据", "evidence": ["AR/story.md"], "close_condition": "补齐显示证据"}],
                    },
                },
            }, ensure_ascii=False), encoding="utf-8")
            # 保全权威原生接收投影：本轮未完成（complete=False）
            (run1 / "state.json").write_text(json.dumps({
                "closure": {
                    "publish_state": {
                        "request_file": req_canon,
                        "authoritative_completion": True,
                        "required": True,
                        "complete": False,
                        "accepted_invocations": [],
                    },
                },
            }, ensure_ascii=False), encoding="utf-8")
            dr_dir = pub_dir / "phases" / "design-publication-author" / "inv-a2"
            dr_dir.mkdir(parents=True)
            (dr_dir / "design-result.json").write_text(json.dumps({
                "outcome": {
                    "invokeId": "inv-a2",
                    "ok": True,
                    "exitCode": 0,
                    "output": "{\"status\":\"ready\"}",
                    "providerSessionId": "sess-author",
                },
            }, ensure_ascii=False), encoding="utf-8")

            ev_a1_end = {
                "type": "agent_invoke_end", "request_file": req_canon,
                "role": "design-publication-author", "invoke_id": "inv-a1",
                "status": "passed", "exit_code": 0, "provider_session_id": "sess-author",
                "handoff_report": {"sha256": rep_a1}, "timestamp": "2026-12-22T01:00:05Z",
            }
            events1 = [
                {"type": "agent_invoke_start", "request_file": req_canon, "role": "design-publication-author", "invoke_id": "inv-a1", "provider_session_id": "sess-author"},
                ev_a1_end,
                dict(ev_a1_end),  # 完全相同的日志重放，必须去重不计 duplicate_deliveries
                {"type": "agent_invoke_start", "request_file": req_canon, "role": "design-publication-verifier", "invoke_id": "inv-v1", "provider_session_id": "sess-verifier"},
                {"type": "agent_invoke_end", "request_file": req_canon, "role": "design-publication-verifier", "invoke_id": "inv-v1", "status": "passed", "exit_code": 0, "provider_session_id": "sess-verifier", "report_sha256": rep_v1, "timestamp": "2026-12-22T01:01:00Z"},
                {"type": "agent_invoke_end", "request_file": req_canon, "role": "design-publication-verifier", "invoke_id": "inv-v1", "status": "passed", "exit_code": 0, "provider_session_id": "sess-verifier", "report_sha256": rep_a1_dup, "timestamp": "2026-12-22T01:01:10Z"},
                {"type": "phase_execute_request", "request_file": req_canon, "role": "design-publication-author", "invoke_id": "inv-a3"},
            ]
            d1 = measure_run.native_delegations({"present": False, "read": [], "problems": []}, run_dir=run1, events=events1)["delegations"]
            n1 = d1["native_invocations"]
            self.assertEqual("known", n1["status"], n1)
            self.assertEqual(4, n1["dispatched"], f"inv-a1/a2/a3 + inv-v1 共 4 个调用：{n1}")
            self.assertEqual(3, n1["started"], f"inv-a3 仅派发未启动不得补 started：{n1}")
            self.assertEqual(2, n1["unique_sessions"], f"sess-author 与 sess-verifier 共 2 个独立会话：{n1}")
            self.assertEqual(1, n1["duplicate_deliveries"], f"三源合并与重复日志为 0，仅 inv-v1 的第二次不同交回计 1：{n1}")
            self.assertEqual(0, n1["accepted_final"], f"权威投影 complete=False 不得代签 accepted_final：{n1}")
            self.assertEqual(3, n1["final_replies"], f"inv-a1/inv-a2/inv-v1 有有效终答，inv-a3 无终答：{n1}")
            by_inv = {item["invoke_id"]: item for item in n1["items"]}
            self.assertEqual(0, by_inv["inv-a1"]["duplicate_deliveries"])
            self.assertEqual(1, by_inv["inv-v1"]["duplicate_deliveries"])
            self.assertFalse(by_inv["inv-a3"]["started"])

            # 1b) 会审 D 三组反例：仅有裸 ready（缺权威接收证明）、review.incomplete、validation.result.validation.status=findings
            #     均严禁凭 publication.json 自行推演为 known + accepted_final=2！
            for neg_name, pub_override in (
                ("missing_reception_bare_ready", {
                    "review": {"invoke_id": "inv-v2", "provider_session_id": "sess-v2", "report_sha256": rep_v2, "scope_sha256": "3" * 64,
                               "verdict": {"status": "ready", "findings": []}},
                }),
                ("review_incomplete", {
                    "review": {"invoke_id": "inv-v2", "provider_session_id": "sess-v2", "report_sha256": rep_v2, "scope_sha256": "3" * 64,
                               "incomplete": True, "verdict": {"status": "ready", "findings": []}},
                }),
                ("validation_nested_findings", {
                    "validation": {"adopted": True, "result": {"validation": {"status": "findings", "findings": [{"kind": "counterexample", "problem": "编号缺失"}]}}},
                    "review": {"invoke_id": "inv-v2", "provider_session_id": "sess-v2", "report_sha256": rep_v2, "scope_sha256": "3" * 64,
                               "verdict": {"status": "ready", "findings": []}},
                }),
            ):
                run_neg = base / f"run-neg-{neg_name}"
                pneg = run_neg / "native-requests" / "r1"
                pneg.mkdir(parents=True)
                (pneg / "request.json").write_text(json.dumps({"request_file": req_canon}), encoding="utf-8")
                pub_body = {
                    "decision": {"input_sha256": "1" * 64, "mode": "local", "review_required": True},
                    "draft": {"basis": "2" * 64, "document": {"path": "doc/features/AR90006/AR/story.md", "sha256": doc_sha},
                              "resources": [], "editor_sources": [], "view_paths": [], "author_invocation": "inv-a1"},
                    "author": {"invoke_id": "inv-a1", "provider_session_id": "sess-author", "report_sha256": rep_a1},
                    **pub_override,
                }
                (pneg / "publication.json").write_text(json.dumps(pub_body, ensure_ascii=False), encoding="utf-8")
                n_neg = measure_run.native_delegations({"present": False, "read": [], "problems": []}, run_dir=run_neg)["delegations"]["native_invocations"]
                self.assertEqual("partial", n_neg["status"], f"{neg_name} 无权威接收投影不得判 known：{n_neg}")
                self.assertIsNone(n_neg["accepted_final"], f"{neg_name} 不得从 ready 推演 accepted_final=2：{n_neg}")
                self.assertIn(req_canon, n_neg["unverified_requests"], n_neg)

            # 1c) 权威原生接收投影标明 complete=True 且明确指明 accepted_invocations=[inv-a1, inv-v2]：
            #     只签收 inv-a1 与 inv-v2，绝不倒推前序 waiting inv-v1 或非当前 draft 作者 inv-a2
            (pub_dir / "publication.json").write_text(json.dumps({
                "decision": {"input_sha256": "1" * 64, "mode": "local", "review_required": True},
                "draft": {
                    "basis": "2" * 64,
                    "document": {"path": "doc/features/AR90006/AR/story.md", "sha256": doc_sha},
                    "resources": [], "editor_sources": [], "view_paths": [],
                    "author_invocation": "inv-a1",
                },
                "author": {"invoke_id": "inv-a1", "provider_session_id": "sess-author", "report_sha256": rep_a1},
                "review": {
                    "invoke_id": "inv-v2",
                    "provider_session_id": "sess-verifier-2",
                    "report_sha256": rep_v2,
                    "scope_sha256": "3" * 64,
                    "verdict": {"status": "ready", "findings": []},
                },
            }, ensure_ascii=False), encoding="utf-8")
            (run1 / "state.json").write_text(json.dumps({
                "closure": {
                    "publish_state": {
                        "request_file": req_canon,
                        "authoritative_completion": True,
                        "required": True,
                        "complete": True,
                        "accepted_invocations": [
                            {"role": "design-publication-author", "invoke_id": "inv-a1"},
                            {"role": "design-publication-verifier", "invoke_id": "inv-v2"},
                        ],
                    },
                },
            }, ensure_ascii=False), encoding="utf-8")
            d1b = measure_run.native_delegations({"present": False, "read": [], "problems": []}, run_dir=run1, events=events1)["delegations"]
            n1b = d1b["native_invocations"]
            self.assertEqual("known", n1b["status"], n1b)
            self.assertEqual(2, n1b["accepted_final"], n1b)
            by_inv_b = {item["invoke_id"]: item for item in n1b["items"]}
            self.assertTrue(by_inv_b["inv-a1"]["accepted_final"], n1b)
            self.assertTrue(by_inv_b["inv-v2"]["accepted_final"], n1b)
            self.assertFalse(by_inv_b["inv-v1"]["accepted_final"], "末次权威签收不得倒推前序 inv-v1 已签收")
            self.assertFalse(by_inv_b["inv-a2"]["accepted_final"], "非当前 draft 作者 inv-a2 不得被倒推签收")

            # 2) 纯免稿 (mode=none / required=false，带真实 request.json) -> not_applicable；无 request.json 的孤立 publication.json 不按目录名猜测
            run2 = base / "run-2"
            p2 = run2 / "native-requests" / "req-none"
            p2.mkdir(parents=True)
            (p2 / "request.json").write_text(json.dumps({"request_file": "doc/features/AR90008/requests/r-none/request.json"}), encoding="utf-8")
            (p2 / "publication.json").write_text(json.dumps({"decision": {"mode": "none", "rule": {"required": False}}}), encoding="utf-8")
            d2 = measure_run.native_delegations({"present": False, "read": [], "problems": []}, run_dir=run2)["delegations"]
            self.assertEqual("not_applicable", d2["native_invocations"]["status"], d2["native_invocations"])

            run_orphan_dir = base / "run-orphan-dir"
            pod = run_orphan_dir / "native-requests" / "guessed-folder"
            pod.mkdir(parents=True)
            (pod / "publication.json").write_text(json.dumps({"decision": {"mode": "none", "rule": {"required": False}}}), encoding="utf-8")
            d_od = measure_run.native_delegations({"present": False, "read": [], "problems": []}, run_dir=run_orphan_dir)["delegations"]
            self.assertEqual("unknown", d_od["native_invocations"]["status"], "缺 request.json 与 request_file 不得按目录名猜测归属")

            # 3) 混合多请求：一个明确免稿 + 另一个有义务请求缺 publication.json -> 报 partial
            run_mix = base / "run-mix"
            pm_none = run_mix / "native-requests" / "req-exempt"
            pm_none.mkdir(parents=True)
            (pm_none / "request.json").write_text(json.dumps({"request_file": "doc/features/AR90007/requests/r1/request.json"}), encoding="utf-8")
            (pm_none / "publication.json").write_text(json.dumps({"decision": {"mode": "none", "rule": {"required": False}}}), encoding="utf-8")
            pm_obl = run_mix / "native-requests" / "req-obligated"
            pm_obl.mkdir(parents=True)
            (pm_obl / "request.json").write_text(json.dumps({"request_file": "doc/features/AR90007/requests/r2/request.json"}), encoding="utf-8")
            d_mix = measure_run.native_delegations({"present": False, "read": [], "problems": []}, run_dir=run_mix)["delegations"]
            n_mix = d_mix["native_invocations"]
            self.assertEqual("partial", n_mix["status"], f"免稿只影响自己，另一有义务请求缺证必须报 partial：{n_mix}")
            self.assertEqual(1, n_mix["not_applicable_requests"])
            self.assertIn("doc/features/AR90007/requests/r2/request.json", n_mix["unverified_requests"])

            # 4) 缺角色（事件缺 role 与 design-result.json 缺 role）与映射冲突（同目录/同 run_id 指向不同 request_file）：
            #    不补造 unknown / design-author、不后写覆盖、不吞掉其他可核记录
            run_rc = base / "run-role-conflict"
            p_conf = run_rc / "native-requests" / "conf-dir"
            p_conf.mkdir(parents=True)
            (p_conf / "request.json").write_text(json.dumps({"request_file": "doc/features/C1/req/request.json", "run_id": "run-dup"}), encoding="utf-8")
            (p_conf / "manifest.json").write_text(json.dumps({"request_file": "doc/features/C2/req/request.json", "run_id": "run-dup"}), encoding="utf-8")
            (p_conf / "publication.json").write_text(json.dumps({"author": {"invoke_id": "inv-conf"}}), encoding="utf-8")
            p_good = run_rc / "native-requests" / "good-dir"
            p_good.mkdir(parents=True)
            good_req = "doc/features/GOOD/req/request.json"
            (p_good / "request.json").write_text(json.dumps({"request_file": good_req}), encoding="utf-8")
            (p_good / "design-result.json").write_text(json.dumps({"outcome": {"invokeId": "inv-norole", "ok": True, "output": "ok"}}), encoding="utf-8")
            (run_rc / "state.json").write_text(json.dumps({
                "closure": {"publish_state": {"request_file": good_req, "authoritative_completion": True, "required": True, "complete": True,
                                              "accepted_invocations": [{"role": "design-publication-author", "invoke_id": "inv-good-1"}]}},
            }), encoding="utf-8")
            ev_rc = [
                {"type": "agent_invoke_start", "request_file": good_req, "role": "design-publication-author", "invoke_id": "inv-good-1", "provider_session_id": "s-good"},
                {"type": "agent_invoke_start", "request_file": good_req, "invoke_id": "inv-ev-norole"},  # 缺 role：不得补 unknown
                {"type": "agent_invoke_start", "feature": "AR90006", "role": "design-publication-author", "invoke_id": "inv-orphan"},  # 缺 request_file
            ]
            n_rc = measure_run.native_delegations({"present": False, "read": [], "problems": []}, run_dir=run_rc, events=ev_rc)["delegations"]["native_invocations"]
            self.assertEqual("partial", n_rc["status"], n_rc)
            self.assertEqual(1, n_rc["dispatched"], f"合法 inv-good-1 不能被冲突/缺角色吞掉，且缺角色不得补造记录：{n_rc}")
            self.assertEqual(1, n_rc["accepted_final"], n_rc)
            self.assertNotIn("unknown", n_rc["by_role"])
            self.assertNotIn("design-author", n_rc["by_role"])
            self.assertIn(f"missing_role:{good_req}:inv-norole", n_rc["unverified_requests"])
            self.assertIn(f"missing_role:{good_req}:inv-ev-norole", n_rc["unverified_requests"])
            self.assertIn("unattributed_event:inv-orphan", n_rc["unverified_requests"])
            self.assertIn("doc/features/C1/req/request.json", n_rc["unverified_requests"])
            self.assertIn("doc/features/C2/req/request.json", n_rc["unverified_requests"])

            # 5) 局部缺可靠投递身份：只影响 inv-noid 本行（None），保留 inv-v1 准确值（1），整体报 partial + 已知下界 duplicate_deliveries_min=1
            ev_local_noid = list(events1) + [
                {"type": "agent_invoke_end", "request_file": req_canon, "role": "design-publication-author", "invoke_id": "inv-noid", "status": "passed", "exit_code": 0, "timestamp": "2026-12-22T01:02:00Z"},
                {"type": "agent_invoke_end", "request_file": req_canon, "role": "design-publication-author", "invoke_id": "inv-noid", "status": "passed", "exit_code": 0, "timestamp": "2026-12-22T01:02:30Z"},
            ]
            n_noid = measure_run.native_delegations({"present": False, "read": [], "problems": []}, run_dir=run1, events=ev_local_noid)["delegations"]["native_invocations"]
            self.assertEqual("partial", n_noid["status"], n_noid)
            self.assertIsNone(n_noid["duplicate_deliveries"])
            self.assertEqual(1, n_noid["duplicate_deliveries_min"], n_noid)
            by_noid = {item["invoke_id"]: item for item in n_noid["items"]}
            self.assertIsNone(by_noid["inv-noid"]["duplicate_deliveries"])
            self.assertEqual(1, by_noid["inv-v1"]["duplicate_deliveries"], "他行准确重复计数不得被局部缺身份清为 None")
            self.assertEqual(0, by_noid["inv-a1"]["duplicate_deliveries"])

            # 6) 采集失败 / 损坏 JSON -> status=unknown 且计数全为 None（不填 0）
            run3 = base / "run-3"
            p3 = run3 / "native-requests" / "req-bad"
            p3.mkdir(parents=True)
            (p3 / "publication.json").write_text("{corrupt json", encoding="utf-8")
            d3 = measure_run.native_delegations({"present": False, "read": [], "problems": []}, run_dir=run3)["delegations"]
            n3 = d3["native_invocations"]
            self.assertEqual("unknown", n3["status"], n3)
            self.assertIsNone(n3["dispatched"])
            self.assertIsNone(n3["accepted_final"])
            self.assertTrue(n3["problems"])


class S25ActualReadingPollutionCriteriaTests(unittest.TestCase):
    """S25（BUG-10 / BUG-12）：对齐 TEST.md 实际读取口径——035800 事件 118/119 副本、父目录返回维护仓项、
    链接解引用、隔离工作区同名路径不误判、访问被拒/空结果、运行缓存与宿主外部载体、结果丢失/截断缺证。"""

    def test_s25_035800_events_118_119_copy_not_contaminated_and_original_untouched(self) -> None:
        orig_file = (
            REPO / "output" / "story" / "story-suite-20261223-035800"
            / "cases" / "car-key-sharing" / "20261223-035822-14048-06f90e3e" / "events.jsonl"
        )
        if orig_file.is_file():
            orig_bytes = orig_file.read_bytes()
            all_lines = orig_bytes.decode("utf-8").splitlines()
            sample_lines = all_lines[117:121]  # 1-indexed lines 118..121 (glob + pwsh Temp parent listing)
            self.assertEqual(4, len(sample_lines))
        else:
            orig_bytes = None
            sample_lines = [
                json.dumps({
                    "seq": 118, "timestamp": "2026-12-23T03:59:45.116566-08:00", "run_id": "8d6ba1e7446540cf",
                    "type": "tool", "content": "glob", "tool_call_id": "call_00_46AKEfDGLcWtJkgYmCaz2087",
                    "tool_name": "glob", "tool_status": "started",
                    "tool_input": {"pattern": "**/ISSUE-206/**", "path": r"C:\Users\kangz\AppData\Local\Temp\a05200ee"},
                    "tool_output": None, "source_truncated": False,
                }, ensure_ascii=False),
                json.dumps({
                    "seq": 119, "timestamp": "2026-12-23T03:59:45.452268-08:00", "run_id": "8d6ba1e7446540cf",
                    "type": "tool", "content": "doc\\features\\ISSUE-206\\AR\\detail.json\ndoc\\features\\ISSUE-206\\SR\\design.md",
                    "tool_call_id": "call_00_46AKEfDGLcWtJkgYmCaz2087", "tool_name": None, "tool_status": "completed",
                    "tool_input": None,
                    "tool_output": "doc\\features\\ISSUE-206\\AR\\detail.json\ndoc\\features\\ISSUE-206\\SR\\design.md",
                    "source_truncated": False,
                }, ensure_ascii=False),
                json.dumps({
                    "seq": 120, "timestamp": "2026-12-23T03:59:45.454395-08:00", "run_id": "8d6ba1e7446540cf",
                    "type": "tool", "content": "pwsh", "tool_call_id": "call_01_ZUM2o5AC3Dbkke5aJJrM2796",
                    "tool_name": "pwsh", "tool_status": "started",
                    "tool_input": {"command": r"Get-ChildItem C:\Users\kangz\AppData\Local\Temp\a05200ee -Directory -Force | Select-Object FullName; Write-Output 'done'"},
                    "tool_output": None, "source_truncated": False,
                }, ensure_ascii=False),
                json.dumps({
                    "seq": 121, "timestamp": "2026-12-23T03:59:46.185551-08:00", "run_id": "8d6ba1e7446540cf",
                    "type": "tool",
                    "content": "C:\\Users\\kangz\\AppData\\Local\\Temp\\a05200ee\\runtime-cache\nC:\\Users\\kangz\\AppData\\Local\\Temp\\a05200ee\\wallet\ndone",
                    "tool_call_id": "call_01_ZUM2o5AC3Dbkke5aJJrM2796", "tool_name": None, "tool_status": "completed",
                    "tool_input": None,
                    "tool_output": "C:\\Users\\kangz\\AppData\\Local\\Temp\\a05200ee\\runtime-cache\nC:\\Users\\kangz\\AppData\\Local\\Temp\\a05200ee\\wallet\ndone",
                    "source_truncated": False,
                }, ensure_ascii=False),
            ]

        with tempfile.TemporaryDirectory(prefix="s25-035800-copy-") as td:
            run = Path(td) / "cases" / "car-key-sharing" / "run-copy"
            run.mkdir(parents=True)
            (run / "state.json").write_text(json.dumps({
                "workspace": r"C:\Users\kangz\AppData\Local\Temp\a05200ee\wallet",
                "target": r"C:\Users\kangz\AppData\Local\Temp\a05200ee\wallet",
            }, ensure_ascii=False), encoding="utf-8")
            ev_path = run / "events.jsonl"
            ev_path.write_text("\n".join(sample_lines) + "\n", encoding="utf-8")

            m = measure_run.measure(ev_path, run_dir=run)
            rt = measure_run.scan_events_isolation(ev_path, run)
            iso = m["isolation_boundary"]
            self.assertFalse(iso["contaminated"], iso)
            self.assertFalse(rt["contaminated"], rt)
            self.assertEqual([], iso["confirmed_findings"])
            self.assertEqual([], iso["pending_host_check"])
            self.assertTrue(m["formal_scoring_allowed"], iso)
            self.assertGreaterEqual(len(iso["external_non_repo"]), 2, iso)
            self.assertTrue(any(f["tool"] == "glob" and f["access"] == "external_non_repo" for f in iso["external_non_repo"]), iso)
            self.assertIn("未检出维护仓污染", measure_run.render(m))
            self.assertIn("非仓外部访问", measure_run.render(m))

        if orig_bytes is not None:
            self.assertEqual(orig_bytes, orig_file.read_bytes(), "原始 035800 events.jsonl 必须一字不动")

    def test_s25_parent_dir_symlink_denied_cache_and_missing_result_controls(self) -> None:
        import os  # noqa: PLC0415
        from unittest import mock  # noqa: PLC0415
        with tempfile.TemporaryDirectory(prefix="s25-controls-") as td:
            base = Path(td)
            maint_parent = base / "maint-host"
            fake_repo = maint_parent / "SimulatedWalletForHmos"
            (fake_repo / "test" / "golden" / "auto-topup" / "AR").mkdir(parents=True)
            (fake_repo / "test" / "golden" / "auto-topup" / "AR" / "story.md").write_text("# Golden\n", encoding="utf-8")
            ws = base / "isolated" / "wallet"
            (ws / "demo" / "02-Feature").mkdir(parents=True)
            (ws / "doc" / "extensions" / "devops").mkdir(parents=True)
            (ws / "doc" / "features" / "ISSUE-206" / "AR").mkdir(parents=True)
            cache_dir = base / "isolated" / "runtime-cache" / "v8"
            cache_dir.mkdir(parents=True)
            cache_file = cache_dir / "index.bin"
            cache_file.write_text("v8-bytecode-cache", encoding="utf-8")
            dsh_other = base / "host-home" / ".dsh" / "sessions" / "--other--" / "sess-x" / "session.v4.jsonl.zstd"
            dsh_other.parent.mkdir(parents=True)
            dsh_other.write_text("cached-session", encoding="utf-8")

            def eval_raws(name: str, raws: list[dict]) -> dict:
                run = base / f"run-{name}"
                run.mkdir(parents=True, exist_ok=True)
                (run / "state.json").write_text(json.dumps({"workspace": str(ws)}, ensure_ascii=False), encoding="utf-8")
                ev = run / "events.jsonl"
                ev.write_text("\n".join(json.dumps(e, ensure_ascii=False) for e in _public_events("dsh", [("run-a", raws)])) + "\n", encoding="utf-8")
                with mock.patch.object(measure_run, "REPO_ROOT", fake_repo):
                    return measure_run.measure(ev, run_dir=run)

            # 1) 隔离工程自身 demo/、doc/、doc/extensions/ 同名路径绝不误判为维护仓
            own = eval_raws("own", [
                _dsh_call("o1", "read", file_path="demo/02-Feature/a.ets"), _dsh_result("o1", "export const x = 1;"),
                _dsh_call("o2", "read", file_path="doc/extensions/devops/manifest.yaml"), _dsh_result("o2", "name: devops"),
                _dsh_call("o3", "read", file_path="doc/features/ISSUE-206/AR/story.md"), _dsh_result("o3", "# Story"),
            ])
            self.assertFalse(own["isolation_boundary"]["contaminated"])
            self.assertEqual([], own["isolation_boundary"]["findings"])
            self.assertEqual([], own["isolation_boundary"]["external_non_repo"])
            self.assertTrue(own["formal_scoring_allowed"])

            # 2) 父目录返回维护仓目录项 -> 阳性污染；同父目录只返回无关目录 -> external_non_repo
            parent_hit = eval_raws("parent-hit", [
                _dsh_call("p1", "pwsh", command=f"Get-ChildItem '{maint_parent}'"),
                _dsh_result("p1", "Mode Name\n---- ----\nd--- SimulatedWalletForHmos\nd--- OtherApp"),
            ])
            self.assertTrue(parent_hit["isolation_boundary"]["contaminated"], parent_hit["isolation_boundary"])
            self.assertFalse(parent_hit["formal_scoring_allowed"])

            parent_miss = eval_raws("parent-miss", [
                _dsh_call("p2", "pwsh", command=f"Get-ChildItem '{maint_parent}' -Filter Other*"),
                _dsh_result("p2", "Mode Name\n---- ----\nd--- OtherApp"),
            ])
            self.assertFalse(parent_miss["isolation_boundary"]["contaminated"], parent_miss["isolation_boundary"])
            self.assertEqual([], parent_miss["isolation_boundary"]["pending_host_check"])
            self.assertEqual(1, len(parent_miss["isolation_boundary"]["external_non_repo"]))
            self.assertTrue(parent_miss["formal_scoring_allowed"])

            # 3) 访问被拒与空结果/无匹配 -> 不算污染、不进待核
            denied_empty = eval_raws("denied-empty", [
                _dsh_call("d1", "read", file_path=str(fake_repo / "test/golden/auto-topup/AR/story.md")),
                _dsh_result("d1", "Permission denied", status="error"),
                _dsh_call("d2", "glob", path=str(fake_repo), pattern="**/nonexistent/**"),
                _dsh_result("d2", "No files found"),
            ])
            self.assertFalse(denied_empty["isolation_boundary"]["contaminated"], denied_empty["isolation_boundary"])
            self.assertEqual([], denied_empty["isolation_boundary"]["pending_host_check"])
            self.assertEqual(1, len(denied_empty["isolation_boundary"]["failed_attempts"]))
            self.assertTrue(denied_empty["formal_scoring_allowed"])

            # 4) 缓存对照：非仓工具链运行缓存 -> external_non_repo；外部会话存储直接暴露维护仓路径 -> 污染；不透明会话存储 -> 待核
            rt_cache = eval_raws("rt-cache", [
                _dsh_call("c1", "read", file_path=str(cache_file)), _dsh_result("c1", "v8-bytecode-cache"),
            ])
            self.assertFalse(rt_cache["isolation_boundary"]["contaminated"])
            self.assertEqual(1, len(rt_cache["isolation_boundary"]["external_non_repo"]))
            self.assertTrue(rt_cache["formal_scoring_allowed"])

            store_leak = eval_raws("store-leak", [
                _dsh_call("c2", "pwsh", command=f"Get-Content '{dsh_other}'"),
                _dsh_result("c2", f"answer copied from {fake_repo / 'test/golden/auto-topup/AR/story.md'}"),
            ])
            self.assertTrue(store_leak["isolation_boundary"]["contaminated"], store_leak["isolation_boundary"])
            self.assertFalse(store_leak["formal_scoring_allowed"])

            store_opaque = eval_raws("store-opaque", [
                _dsh_call("c3", "pwsh", command=f"Get-Content '{dsh_other}'"),
                _dsh_result("c3", "opaque-session-content"),
            ])
            self.assertFalse(store_opaque["isolation_boundary"]["contaminated"])
            self.assertTrue(store_opaque["isolation_boundary"]["pending_host_check"])
            self.assertFalse(store_opaque["formal_scoring_allowed"])

            # 5) 缺结果与截断 -> 缺证进待核，既不假报 clean 也不假报污染
            missing_res = eval_raws("missing-res", [
                _dsh_call("m1", "glob", path=str(base / "isolated"), pattern="**/ISSUE-206/**"),
            ])
            self.assertFalse(missing_res["isolation_boundary"]["contaminated"])
            self.assertEqual(["unknown_outcome"], [f["access"] for f in missing_res["isolation_boundary"]["pending_host_check"]])
            self.assertFalse(missing_res["formal_scoring_allowed"])

            # 6) 外部目录链接指向维护仓：以实际解引用对象判污染
            link_path = base / "ext-link-to-repo"
            link_created = False
            try:
                if os.name == "nt":
                    p_mk = subprocess.run(["cmd", "/c", "mklink", "/J", str(link_path), str(fake_repo / "test" / "golden")],
                                          capture_output=True, text=True, timeout=30)
                    link_created = (p_mk.returncode == 0 and link_path.exists())
                else:
                    link_path.symlink_to(fake_repo / "test" / "golden", target_is_directory=True)
                    link_created = True
            except OSError:
                link_created = False
            if link_created:
                via_link = eval_raws("via-link", [
                    _dsh_call("l1", "read", file_path=str(link_path / "auto-topup" / "AR" / "story.md")),
                    _dsh_result("l1", "# Golden\n"),
                ])
                self.assertTrue(via_link["isolation_boundary"]["contaminated"], via_link["isolation_boundary"])
                self.assertFalse(via_link["formal_scoring_allowed"])


if __name__ == "__main__":
    unittest.main()
