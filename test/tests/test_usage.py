"""账本的独立写者与互斥边界。"""
import hashlib
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from test_knowledge_task import consumer,native
from test_s03_story_and_svg import CLI,invoke,DRAFT


class WriteProtection(unittest.TestCase):
    def test_two_requirements_written_at_once_both_survive(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            consumer(root)
            commands=[]
            ledger=root/"doc/usage.json"
            for feature in ("A","B"):
                home=root/"doc/features"/feature
                story=home/"AR/story.md"
                story.parent.mkdir(parents=True)
                story.write_bytes(DRAFT.encode())
                args=["update","--feature",feature,"--update-id","change","--action"]
                inp=invoke(root,*args,"inputs","--request","修订名称","--data",json.dumps(
                    {"actor":{"agent":"host","model":"example"}}))
                cand=home/inp["candidate_path"]
                cand.write_bytes(cand.read_bytes()+feature.encode())
                invoke(root,*args,"apply")
                data=json.dumps({"AR/story.md":{"sha256":hashlib.sha256(story.read_bytes()).hexdigest()}})
                commands.append(["node",CLI,*args,"close","--data",data])
            held=ledger.with_name("usage.json.lock.held")
            held.write_bytes(b"")
            import time
            t0=time.monotonic()
            stopped=subprocess.run(commands[0],cwd=root,capture_output=True,check=True,timeout=40)
            waited=time.monotonic()-t0
            self.assertGreaterEqual(waited,9.0,"生产持锁超时保护应等待约 10 秒而非立即退回")
            self.assertFalse(json.loads(stopped.stdout)["usage"]["recorded"])
            self.assertFalse(ledger.exists())
            held.unlink()
            procs=[subprocess.Popen(cmd,cwd=root,stdout=subprocess.PIPE,stderr=subprocess.PIPE) for cmd in commands]
            for proc in procs:
                out,err=proc.communicate(timeout=80)
                self.assertEqual(0,proc.returncode,err)
                self.assertTrue(json.loads(out)["usage"]["recorded"],out)
            items=json.loads(ledger.read_bytes())["requirements"]
            self.assertEqual({"A","B"},{k.split("-")[0] for k in items})
            for node in items.values():
                self.assertEqual(("host","example"),(node["agent"],node["model"]))
                self.assertEqual(1,node["steps"]["story update"]["rounds"])
            self.assertFalse(held.exists())

    def test_no_authority_for_managed_or_unfinished_work(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            consumer(root)
            results=native(root,"""
              const url=require("node:url").pathToFileURL(path.join(projectRoot,
                "doc/extensions/devops/base/skills/story/scripts/core/usage.mjs"));
              import(url).then(({recordUsage})=>{
                const items=["spec","plan","review","coding","ut","testing","story","archive","restore",
                  "story update","story update","story update"].map((activity,index)=>{
                  const status=["COMPLETED","waiting","partial"][index%3];
                  try {
                    return recordUsage({root:projectRoot,feature:"REQ"},activity,
                      {feature:"REQ",status,completion_target:"verify",exit_code:0});
                  } catch (error) {return error.constructor.name;}
                });
                console.log(JSON.stringify(items));
              });
            """)
            self.assertEqual(["UsageError"]*12,results)
            self.assertFalse((root/"doc/usage.json").exists())
            self.assertFalse(list((root/"doc/features").rglob(".usage*")))

    def test_s14_usage_entry_toggle_and_independent_version_parsing(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            consumer(root)
            # 1) usage-entry 随 manifest.yaml 登记（共 13 条绑定），停用 usage-entry 不影响更新与工程知识
            harness = root / "framework" / "harness"
            ts_reg = str(harness / "node_modules" / "ts-node" / "register" / "transpile-only")
            dis = subprocess.run(
                ["node", "-r", ts_reg, str(harness / "scripts" / "extension.ts"),
                 "disable", "--project-root", str(root), "--ability", "devops", "--binding", "usage-entry"],
                cwd=str(harness), capture_output=True, text=True, encoding="utf8", timeout=60,
            )
            self.assertEqual(0, dis.returncode, dis.stdout + dis.stderr)
            checked = native(root, r"""
              const url = require("node:url").pathToFileURL(path.join(projectRoot,
                "doc/extensions/devops/base/skills/story-adaptation/scripts/entries.mjs"));
              import(url).then(({ evaluateDevopsEntries }) => {
                const res = evaluateDevopsEntries(projectRoot, null, { purpose: "general" });
                console.log(JSON.stringify({
                  total: res.selected_bindings.length,
                  usage_entry: res.selected_bindings.find(b => b.id === "usage-entry"),
                  update_entry: res.selected_bindings.find(b => b.id === "story-update-entry"),
                  knowledge_entry: res.selected_bindings.find(b => b.id === "project-knowledge-entry"),
                  problems: res.problems,
                }));
              });
            """)
            self.assertEqual(14, checked["total"])
            self.assertFalse(checked["usage_entry"]["selected"])
            self.assertTrue(checked["update_entry"]["selected"] and checked["update_entry"]["scheduled"])
            self.assertTrue(checked["knowledge_entry"]["selected"] and checked["knowledge_entry"]["scheduled"])
            self.assertEqual([], checked["problems"])

            # 2) 拒绝手工耗时/成功/提交人参数，零写入
            for bad_flag in ("--spent", "--duration", "--success", "--author", "--steps"):
                proc = subprocess.run(
                    ["node", CLI, "usage", "--finalize", "--feature", "AR1", "--direct", bad_flag, "12", "--json"],
                    cwd=root, capture_output=True, text=True, encoding="utf8", timeout=40,
                )
                self.assertNotEqual(0, proc.returncode, bad_flag)
                self.assertEqual("forbidden_usage_flag", json.loads(proc.stdout)["error"]["rule"])
            self.assertFalse((root / "doc/usage.json").exists())

            # 3) completedBy / readEnvironmentVersions 独立解析 YAML 与 JSON：坏一个不清空另一个
            manifest = root / "doc/extensions/devops/manifest.yaml"
            orig_mf = manifest.read_bytes()
            manifest.write_text(":::broken_yaml:::\n  [", encoding="utf8")
            broken_ext = native(root, r"""
              const url = require("node:url").pathToFileURL(path.join(projectRoot,
                "doc/extensions/devops/base/skills/story/scripts/core/usage.mjs"));
              import(url).then(({ readEnvironmentVersions }) => {
                console.log(JSON.stringify(readEnvironmentVersions(projectRoot, { agent: "host", model: "m1" })));
              });
            """)
            self.assertIsNone(broken_ext["ext"])
            self.assertEqual("3.1.0", broken_ext["fw"])
            self.assertTrue(any("Extension" in g for g in broken_ext["gaps"]))
            manifest.write_bytes(orig_mf)

    def test_s14_direct_micro_edit_candidate_conflict_and_timing_gap(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            consumer(root)
            ledger = root / "doc/usage.json"
            src_btn = root / "src/button.ts"
            src_btn.parent.mkdir(parents=True, exist_ok=True)
            src_btn.write_text("export const label = 'v1';\n", encoding="utf8")

            # 准备真实请求原件（request.json）
            req_rel = "doc/reports/request/LOCAL-MICRO-1/component-design/request.json"
            req_abs = root / req_rel
            req_abs.parent.mkdir(parents=True, exist_ok=True)
            req_abs.write_text(json.dumps({
                "created_at": "2026-12-01T10:00:00Z",
                "blueprint": {"ref": {"blueprint_id": "LOCAL-MICRO-1"}},
                "intake_context": {
                    "session_id": "sess-micro-1",
                    "user": {"id": "u1", "timestamp": "2026-12-01T10:00:00Z"},
                    "targets": ["src/button.ts"],
                },
            }, ensure_ascii=False), encoding="utf8")

            # 1) R06 反例：根目录手拼的普通 JSON（{ok:true, targets:[...]}）与纯验证结果必须零写入拒收
            for name, payload, expected_reason in [
                ("verify-only.json", {"ok": True, "verification_only": True}, "unrecognized_producer_evidence"),
                ("check-1.json", {"ok": True, "work_id": "edit-round-1", "targets": ["src/button.ts"]}, "unrecognized_producer_evidence"),
                ("compile-1.json", {"ok": True, "targets": ["src/button.ts"], "tool_started_at": "2026-12-01T10:00:00Z", "tool_ended_at": "2026-12-01T10:00:30Z"}, "unrecognized_producer_evidence"),
            ]:
                (root / name).write_text(json.dumps(payload), encoding="utf8")
                res_bad = invoke(root, "usage", "--finalize", "--direct", "--feature", "LOCAL-MICRO-1", "--evidence", name, ok=False)
                self.assertEqual(expected_reason, res_bad["reason"], (name, res_bad))
            self.assertFalse(ledger.exists(), "手拼普通 JSON 绝不能写入账本")

            # 2) 正例：真实生产者 compile-report.json（无 durationMs 时保留完成行 + timing_gaps，且 .usage-id 取原请求时间）
            fp1 = hashlib.sha256(src_btn.read_bytes()).hexdigest()
            rep1_rel = "doc/reports/request/LOCAL-MICRO-1/compile/compile-report.json"
            rep1 = root / rep1_rel
            rep1.parent.mkdir(parents=True, exist_ok=True)
            rep1.write_text(json.dumps({
                "request_file": req_rel,
                "targets": ["src/button.ts"],
                "content_fingerprint": fp1,
                "checks": [{"id": "coding_compile", "status": "PASS", "severity": "BLOCKER"}],
                "execution": {"executed": True, "exitCode": 0},
                "timestamp": "2026-12-01T10:03:00Z",
            }), encoding="utf8")
            first = invoke(root, "usage", "--finalize", "--direct", "--request-file", req_rel, "--evidence", rep1_rel, "--agent", "cli", "--model", "neon")
            self.assertTrue(first["recorded"] and first["changed"], first)
            self.assertEqual("compile_report", first["producer"])
            self.assertTrue(first["timing_gaps"], "缺实测时长时须保留完成行并报告计时缺口")
            self.assertIn("20261201T100000.000Z", first["key"], "直改开户应沿原请求时间而非结算时钟")
            data1 = json.loads(ledger.read_text(encoding="utf8"))
            node1 = data1["requirements"][first["key"]]
            self.assertEqual({}, node1["steps"]["coding"])
            self.assertEqual(("cli", "neon"), (node1["agent"], node1["model"]))
            self.assertFalse((root / "doc/features/LOCAL-MICRO-1/AR/story-src/usage-settlements.json").exists())

            # 3) R06 跨定位重收：同一工作改用 --feature 定位（不传 --request-file）→ 同一身份、零增量
            before_bytes = ledger.read_bytes()
            same_via_feature = invoke(root, "usage", "--finalize", "--direct", "--feature", "LOCAL-MICRO-1", "--evidence", rep1_rel)
            self.assertTrue(same_via_feature["recorded"])
            self.assertFalse(same_via_feature["changed"], "同一工作换 --feature 定位重收必须零增量")
            self.assertEqual(first["key"], same_via_feature["key"])
            self.assertEqual(before_bytes, ledger.read_bytes())

            # 4) R06 对同一目标做另一轮真实修改（新内容指纹 + 实测 durationMs=45000）→ 新增增量（spent=45）
            src_btn.write_text("export const label = 'v2-changed';\n", encoding="utf8")
            fp2 = hashlib.sha256(src_btn.read_bytes()).hexdigest()
            rep2_rel = "doc/reports/request/LOCAL-MICRO-1/compile/compile-report-2.json"
            (root / rep2_rel).write_text(json.dumps({
                "request_file": req_rel,
                "targets": ["src/button.ts"],
                "content_fingerprint": fp2,
                "checks": [{"id": "coding_compile", "status": "PASS", "severity": "BLOCKER"}],
                "execution": {"executed": True, "exitCode": 0, "durationMs": 45000},
                "timestamp": "2026-12-01T10:05:45Z",
            }), encoding="utf8")
            second = invoke(root, "usage", "--finalize", "--direct", "--request-file", req_rel, "--evidence", rep2_rel)
            self.assertTrue(second["changed"], second)
            data2 = json.loads(ledger.read_text(encoding="utf8"))
            self.assertEqual({"spent": 45}, data2["requirements"][first["key"]]["steps"]["coding"])

            # 5) 候选保护与超范围拦截：含 doc/usage.json 停写；含请求外目标拒收
            before_bytes2 = ledger.read_bytes()
            rep_oos_rel = "doc/reports/request/LOCAL-MICRO-1/compile/compile-oos.json"
            (root / rep_oos_rel).write_text(json.dumps({
                "request_file": req_rel,
                "targets": ["src/button.ts", "src/unrelated.ts"],
                "content_fingerprint": hashlib.sha256(b"oos").hexdigest(),
                "checks": [{"id": "coding_compile", "status": "PASS", "severity": "BLOCKER"}],
                "execution": {"executed": True, "exitCode": 0, "durationMs": 5000},
            }), encoding="utf8")
            oos = invoke(root, "usage", "--finalize", "--direct", "--request-file", req_rel, "--evidence", rep_oos_rel, ok=False)
            self.assertEqual("evidence_scope_mismatch", oos["reason"])
            conflict = invoke(root, "usage", "--finalize", "--direct", "--request-file", req_rel, "--evidence", rep2_rel, "--candidate", "doc/usage.json", ok=False)
            self.assertEqual("candidate_conflict", conflict["reason"])
            self.assertEqual(before_bytes2, ledger.read_bytes())

    def test_rework_r05_r06_direct_evidence_stable_id_actor_preservation_and_no_second_ledger(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            consumer(root)
            ledger = root / "doc/usage.json"
            # 1) R06: 纯文本日志与缺少生产者字段的普通 JSON 全部零写入拒收
            (root / "build.log").write_text("BUILD SUCCESSFUL\n", encoding="utf8")
            r_txt = invoke(root, "usage", "--finalize", "--direct", "--feature", "R05-DIRECT", "--evidence", "build.log", ok=False)
            self.assertEqual("evidence_unstructured", r_txt["reason"])
            (root / "plain.json").write_text(json.dumps({"ok": True, "targets": ["src/a.ts"]}), encoding="utf8")
            r_plain = invoke(root, "usage", "--finalize", "--direct", "--feature", "R05-DIRECT", "--evidence", "plain.json", ok=False)
            self.assertEqual("unrecognized_producer_evidence", r_plain["reason"])
            self.assertFalse(ledger.exists())

            # 2) R06: 真实 Maison request summary.json 正例 + 较早补记不覆盖较新身份与原版本
            src_a = root / "src/a.ts"
            src_a.parent.mkdir(parents=True, exist_ok=True)
            src_a.write_text("export const a = 1;\n", encoding="utf8")
            req_rel = "doc/reports/request/R05-DIRECT/ut/request.json"
            req_abs = root / req_rel
            req_abs.parent.mkdir(parents=True, exist_ok=True)
            req_abs.write_text(json.dumps({
                "created_at": "2026-12-02T10:00:00Z",
                "blueprint": {"ref": {"blueprint_id": "R05-DIRECT"}},
                "targets": ["src/a.ts"],
            }), encoding="utf8")
            req_sha = hashlib.sha256(req_abs.read_bytes()).hexdigest()
            sr_rel = "doc/reports/request/R05-DIRECT/ut/script-report.json"
            (root / sr_rel).write_text(json.dumps({"verdict": "PASS"}), encoding="utf8")
            sr_sha = hashlib.sha256((root / sr_rel).read_bytes()).hexdigest()
            sum_rel = "doc/reports/request/R05-DIRECT/ut/summary.json"
            (root / sum_rel).write_text(json.dumps({
                "subject": "request", "completion_target": "request", "phase": "ut",
                "request_file": req_rel, "request_sha256": req_sha, "gate_fingerprint": "gf-ut-1",
                "verdict": "PASS", "fail": 0, "blockers": 0,
                "targets": [{"path": "src/a.ts", "sha256": hashlib.sha256(src_a.read_bytes()).hexdigest()}],
                "timestamp": "2026-12-02T10:05:00Z",
                "evidence": {"script_report": sr_rel, "script_report_sha256": sr_sha, "native": []},
            }), encoding="utf8")
            first = invoke(root, "usage", "--finalize", "--direct", "--request-file", req_rel, "--evidence", sum_rel, "--agent", "new-agent", "--model", "new-model")
            self.assertTrue(first["recorded"] and first["changed"], first)
            self.assertEqual("request_report", first["producer"])
            node1 = json.loads(ledger.read_text(encoding="utf8"))["requirements"][first["key"]]
            self.assertIn("ut", node1["steps"])
            orig_ext, orig_fw = node1["ext"], node1["fw"]

            # 较早时点补记（compile-report，完成时间早于 10:05）不得覆盖较新 agent/model，且不以补记环境覆写版本
            earlier_rel = "doc/reports/request/R05-DIRECT/compile/compile-earlier.json"
            (root / earlier_rel).parent.mkdir(parents=True, exist_ok=True)
            (root / earlier_rel).write_text(json.dumps({
                "request_file": req_rel,
                "targets": ["src/a.ts"],
                "content_fingerprint": hashlib.sha256(b"earlier-bytes").hexdigest(),
                "checks": [{"id": "coding_compile", "status": "PASS", "severity": "BLOCKER"}],
                "execution": {"executed": True, "exitCode": 0, "durationMs": 10000},
                "timestamp": "2026-12-02T09:50:00Z",
            }), encoding="utf8")
            back = invoke(root, "usage", "--finalize", "--direct", "--feature", "R05-DIRECT", "--evidence", earlier_rel, "--agent", "old-agent", "--model", "old-model")
            self.assertTrue(back["changed"], back)
            node2 = json.loads(ledger.read_text(encoding="utf8"))["requirements"][first["key"]]
            self.assertEqual(("new-agent", "new-model"), (node2["agent"], node2["model"]), "旧轮补记不得冲掉较新已知身份")
            self.assertEqual((orig_ext, orig_fw), (node2["ext"], node2["fw"]))
            self.assertEqual({"spent": 10}, node2["steps"]["coding"])

            # 3) R05 三种受管核验事实：先缺判词后有效、已收反例但父单未过、首轮即通过
            r05 = native(root, r"""
              const faUrl = require("node:url").pathToFileURL(path.join(projectRoot,
                "doc/extensions/devops/base/hooks/shared/framework-access.mjs"));
              const uUrl = require("node:url").pathToFileURL(path.join(projectRoot,
                "doc/extensions/devops/base/skills/story/scripts/core/usage.mjs"));
              Promise.all([import(faUrl), import(uUrl)]).then(([{ extractWorkUnitAcceptedActivities }, { recordUsage }]) => {
                const mkOut = (runRel, invId, obj) => {
                  const p = path.join(projectRoot, runRel, 'phases', 'work-unit-verifier', invId, 'construction-output.txt');
                  fs.mkdirSync(path.dirname(p), { recursive: true });
                  const text = JSON.stringify(obj);
                  fs.writeFileSync(p, text, 'utf8');
                  return {
                    path: `phases/work-unit-verifier/${invId}/construction-output.txt`,
                    sha256: require('node:crypto').createHash('sha256').update(Buffer.from(text, 'utf8')).digest('hex'),
                  };
                };
                // Case A: 第一轮 inv-v1 正常结束但缺可采信判词（60s），第二轮 inv-v2 提交有效判词（25s）→ 只计 inv-v2
                const runA = 'doc/features/R05-A/goal-runs/run-a';
                const oA1 = mkOut(runA, 'inv-v1', { results: [{ expectation: 0, status: 'missing_evidence', actual: '未核', evidence: [] }] });
                const oA2 = mkOut(runA, 'inv-v2', { results: [{ expectation: 0, status: 'satisfied', actual: '已核', evidence: ['src/a.ts'] }] });
                const evA = [
                  { type: 'agent_invoke_start', phase: 'work-unit-verifier', invoke_id: 'inv-v1', ts: '2026-12-03T10:00:00Z' },
                  { type: 'agent_invoke_end', phase: 'work-unit-verifier', invoke_id: 'inv-v1', status: 'passed', ts: '2026-12-03T10:01:00Z' },
                  { type: 'work_unit_evidence', invoke_id: 'inv-v1', candidate_sha256: 'cand-a', original: oA1 },
                  { type: 'agent_invoke_start', phase: 'work-unit-verifier', invoke_id: 'inv-v2', ts: '2026-12-03T10:02:00Z' },
                  { type: 'agent_invoke_end', phase: 'work-unit-verifier', invoke_id: 'inv-v2', status: 'passed', ts: '2026-12-03T10:02:25Z' },
                  { type: 'work_unit_evidence', invoke_id: 'inv-v2', candidate_sha256: 'cand-a', original: oA2 },
                ];
                const actsA = extractWorkUnitAcceptedActivities(projectRoot, {
                  runId: 'run-a', feature: 'R05-A', reportDir: runA, events: evA,
                  evidence: {
                    candidateSha256: 'cand-a', completionEligible: true, verificationComplete: true,
                    judgmentIssues: { 'inv-v1': ['未提供有效观察'] },
                    workUnitResults: [{ expectation_number: 0, status: 'satisfied', evidence: ['src/a.ts'] }],
                  },
                });

                // Case B: 已收反例但父单/本单元未通过（completionEligible=false）→ 立即计入 inv-ce，且不造 coding
                const runB = 'doc/features/R05-B/goal-runs/run-b';
                const oB = mkOut(runB, 'inv-ce', { results: [{ expectation: 0, status: 'counterexample', actual: '边界越界', evidence: ['src/b.ts'] }] });
                const evB = [
                  { type: 'phase_write_observed', phase: 'work-unit-author', invoke_id: 'inv-a-unpassed', owned: [{ path: 'src/b.ts' }] },
                  { type: 'work_unit_evidence', invoke_id: 'inv-ce', candidate_sha256: 'cand-b', original: oB },
                ];
                const actsB = extractWorkUnitAcceptedActivities(projectRoot, {
                  runId: 'run-b', feature: 'R05-B', reportDir: runB, events: evB,
                  deliveredChanges: [{ path: 'src/b.ts' }],
                  evidence: {
                    candidateSha256: 'cand-b', completionEligible: false, verificationComplete: false,
                    workUnitResults: [{ expectation_number: 0, status: 'counterexample', evidence: ['src/b.ts'] }],
                  },
                });

                // Case C: 首轮即通过（author + verifier 各自精确归属）
                const runC = 'doc/features/R05-C/goal-runs/run-c';
                const oC = mkOut(runC, 'inv-vc1', { results: [{ expectation: 0, status: 'satisfied', actual: '通过', evidence: ['src/c.ts'] }] });
                const evC = [
                  { type: 'phase_write_observed', phase: 'work-unit-author', invoke_id: 'inv-ac1', owned: [{ path: 'src/c.ts' }] },
                  { type: 'work_unit_evidence', invoke_id: 'inv-vc1', candidate_sha256: 'cand-c', original: oC },
                ];
                const actsC = extractWorkUnitAcceptedActivities(projectRoot, {
                  runId: 'run-c', feature: 'R05-C', reportDir: runC, events: evC,
                  deliveredChanges: [{ path: 'src/c.ts' }],
                  evidence: {
                    candidateSha256: 'cand-c', completionEligible: true, verificationComplete: true,
                    workUnitResults: [{ expectation_number: 0, status: 'satisfied', evidence: ['src/c.ts'] }],
                  },
                });

                console.log(JSON.stringify({ actsA, actsB, actsC }));
              });
            """)
            self.assertEqual([{"id": "invoke:run-a:inv-v2", "step": "review", "invoke_id": "inv-v2", "kind": "invoke"}], r05["actsA"])
            self.assertEqual([{"id": "invoke:run-b:inv-ce", "step": "review", "invoke_id": "inv-ce", "kind": "invoke"}], r05["actsB"])
            self.assertEqual([
                {"id": "invoke:run-c:inv-ac1", "step": "coding", "invoke_id": "inv-ac1", "kind": "invoke"},
                {"id": "invoke:run-c:inv-vc1", "step": "review", "invoke_id": "inv-vc1", "kind": "invoke"},
            ], r05["actsC"])

    def test_7_5_real_producer_reports_strict_r05_and_no_settlement_clock(self):
        """7.5：用固定包真实无模型生产路径产出 compile-report.json 与 summary.json，验严格 R05 唯一归属、无目标/无改动/中大型阻断/缺原时间均零写入。"""
        from ext_workspace import git_init_excluding_framework
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            consumer(root)
            git_init_excluding_framework(root)
            ledger = root / "doc/usage.json"
            src_w = root / "src/widget.ts"
            src_w.parent.mkdir(parents=True, exist_ok=True)
            src_w.write_text("export const widget = 'v1';\n", encoding="utf8")

            # 构造真实的原生会话原件（供 compile.ts:runCompile 与 report-generator.ts:generateRequestScriptReport 使用）
            claude_home = root / ".claude-home"
            sess_file = claude_home / "projects" / "real-prod.jsonl"
            sess_file.parent.mkdir(parents=True, exist_ok=True)
            sess_file.write_text(
                json.dumps({
                    "type": "user", "uuid": "u-micro-1", "sessionId": "real-prod", "cwd": str(root),
                    "timestamp": "2026-12-05T08:00:00Z",
                    "message": {"role": "user", "content": "请直接修复 src/widget.ts 文案，不需要写 Story"},
                }, ensure_ascii=False) + "\n",
                encoding="utf8",
            )
            env_claude = {**os.environ, "CLAUDE_CONFIG_DIR": str(claude_home)}

            # 1) 真实无模型生产者 1：runCompile --architecture-only（无 request_file，输出 intake_context.targets 与 intake_context.content_fingerprint）
            harness = root / "framework" / "harness"
            run_compile_js = (
                "const [projectRoot, sessRef] = process.argv.slice(1);\n"
                "const frameworkRoot = projectRoot + '/framework';\n"
                "const { runCompile } = require('./scripts/compile.ts');\n"
                "const res = runCompile({ projectRoot, frameworkRoot, sessionRef: sessRef, targets: ['src/widget.ts'], architectureOnly: true, reportDir: 'doc/reports/compile/real-1' });\n"
                "console.log(JSON.stringify({ reportDir: res.reportDir, arch: res.architectureAnalyzed }));\n"
            )
            p_c1 = subprocess.run(
                ["node", "-r", "ts-node/register/transpile-only", "-e", run_compile_js, str(root), f"{sess_file}#u-micro-1"],
                cwd=str(harness), env=env_claude, capture_output=True, text=True, encoding="utf8", timeout=60,
            )
            self.assertEqual(0, p_c1.returncode, p_c1.stdout + p_c1.stderr)
            rep_real_rel = "doc/reports/compile/real-1/compile-report.json"
            rep_real = json.loads((root / rep_real_rel).read_text(encoding="utf8"))
            self.assertNotIn("request_file", rep_real)
            self.assertNotIn("targets", rep_real, "无 request_file 时真实 compile.ts 不写顶层 targets，只写 intake_context.targets")
            self.assertEqual(["src/widget.ts"], rep_real["intake_context"]["targets"])

            s1 = invoke(root, "usage", "--finalize", "--direct", "--feature", "REAL-MICRO", "--evidence", rep_real_rel)
            self.assertTrue(s1["recorded"] and s1["changed"], s1)
            self.assertEqual("compile_report", s1["producer"])
            self.assertIn("20261205T080000.000Z", s1["key"])
            before_bytes = ledger.read_bytes()
            # 同一份报告重收 -> 零增量
            s1_dup = invoke(root, "usage", "--finalize", "--direct", "--feature", "REAL-MICRO", "--evidence", rep_real_rel)
            self.assertFalse(s1_dup["changed"], s1_dup)
            self.assertEqual(before_bytes, ledger.read_bytes())

            # 修改同一文件后再次走真实 runCompile -> 新指纹产生增量
            src_w.write_text("export const widget = 'v2-updated';\n", encoding="utf8")
            p_c2 = subprocess.run(
                ["node", "-r", "ts-node/register/transpile-only", "-e",
                 run_compile_js.replace("real-1", "real-2"), str(root), f"{sess_file}#u-micro-1"],
                cwd=str(harness), env=env_claude, capture_output=True, text=True, encoding="utf8", timeout=60,
            )
            self.assertEqual(0, p_c2.returncode, p_c2.stdout + p_c2.stderr)
            s2 = invoke(root, "usage", "--finalize", "--direct", "--feature", "REAL-MICRO", "--evidence", "doc/reports/compile/real-2/compile-report.json")
            self.assertTrue(s2["changed"], s2)

            # 2) 真实无模型生产者 2：report-generator.ts:generateRequestScriptReport 产出真实 summary.json + script-report.json
            gen_req_js = (
                "const fs = require('fs'), path = require('path'), crypto = require('crypto');\n"
                "const [projectRoot] = process.argv.slice(1);\n"
                "const frameworkRoot = projectRoot + '/framework';\n"
                "const { generateRequestScriptReport } = require('./scripts/utils/report-generator.ts');\n"
                "const reqDir = path.join(projectRoot, 'doc/reports/request/REAL-REQ/ut');\n"
                "fs.mkdirSync(reqDir, { recursive: true });\n"
                "const reqFile = path.join(reqDir, 'request.json');\n"
                "const wPath = path.join(projectRoot, 'src/widget.ts');\n"
                "const wSha = crypto.createHash('sha256').update(fs.readFileSync(wPath)).digest('hex');\n"
                "const reqBody = { created_at: '2026-12-06T09:00:00Z', blueprint: { ref: { blueprint_id: 'REAL-REQ' } }, targets: ['src/widget.ts'] };\n"
                "fs.writeFileSync(reqFile, JSON.stringify(reqBody, null, 2));\n"
                "const reqSha = crypto.createHash('sha256').update(fs.readFileSync(reqFile)).digest('hex');\n"
                "const ctx = {\n"
                "  projectRoot, frameworkRoot, phase: 'ut', reportDir: reqDir,\n"
                "  request: { requestFile: reqFile, request_sha256: reqSha, requested_result: 'implementation', baseline: null,\n"
                "    bindings: [{ path: 'src/widget.ts', sha256: wSha }], inputs: {} },\n"
                "  resolvedInputs: { values: {} },\n"
                "};\n"
                "const out = generateRequestScriptReport(ctx, [{ id: 'ut_pass', name: 'UT', status: 'PASS', severity: 'BLOCKER', details: 'ok' }]);\n"
                "console.log(JSON.stringify(out));\n"
            )
            p_req = subprocess.run(
                ["node", "-r", "ts-node/register/transpile-only", "-e", gen_req_js, str(root)],
                cwd=str(harness), env=env_claude, capture_output=True, text=True, encoding="utf8", timeout=60,
            )
            self.assertEqual(0, p_req.returncode, p_req.stdout + p_req.stderr)
            sr_res = invoke(root, "usage", "--finalize", "--direct",
                            "--request-file", "doc/reports/request/REAL-REQ/ut/request.json",
                            "--evidence", "doc/reports/request/REAL-REQ/ut/summary.json")
            self.assertTrue(sr_res["recorded"] and sr_res["changed"], sr_res)
            self.assertEqual("request_report", sr_res["producer"])
            sr_dup = invoke(root, "usage", "--finalize", "--direct",
                            "--feature", "REAL-REQ",
                            "--evidence", "doc/reports/request/REAL-REQ/ut/summary.json")
            self.assertFalse(sr_dup["changed"], sr_dup)

            # 3) 零写反例：无目标编译、无改动编译（comparison_candidates=[]）、中大型受阻交付借 --direct、无原时间开户
            before_neg = ledger.read_bytes()
            # (a) 无目标 compile-report
            (root / "no-target.json").write_text(json.dumps({
                "checks": [{"id": "coding_compile", "status": "PASS", "severity": "BLOCKER"}],
                "execution": {"executed": True, "exitCode": 0, "durationMs": 5000},
                "intake_context": {"session_id": "s1", "user": {"id": "u1", "timestamp": "2026-12-06T10:00:00Z"}, "targets": [], "content_fingerprint": "a" * 64},
            }), encoding="utf8")
            self.assertEqual("evidence_missing_targets", invoke(root, "usage", "--finalize", "--direct", "--feature", "NEG-1", "--evidence", "no-target.json", ok=False)["reason"])
            # (b) 无改动 compile-report (comparison_candidates: [])
            (root / "unchanged.json").write_text(json.dumps({
                "checks": [{"id": "coding_compile", "status": "PASS", "severity": "BLOCKER"}],
                "execution": {"executed": True, "exitCode": 0, "durationMs": 5000},
                "comparison_candidates": [],
                "intake_context": {"session_id": "s1", "user": {"id": "u1", "timestamp": "2026-12-06T10:00:00Z"}, "targets": ["src/widget.ts"], "content_fingerprint": "b" * 64},
            }), encoding="utf8")
            self.assertEqual("no_effective_changes", invoke(root, "usage", "--finalize", "--direct", "--feature", "NEG-2", "--evidence", "unchanged.json", ok=False)["reason"])
            # (c) 中型完整交付借 --direct 结算 -> 拒绝
            med_req = root / "doc/reports/request/MED-1/component-design/request.json"
            med_req.parent.mkdir(parents=True, exist_ok=True)
            med_req.write_text(json.dumps({
                "created_at": "2026-12-06T10:00:00Z",
                "blueprint": {"blueprint_id": "MED-1"},
                "intake_context": {"session_id": "s1", "user": {"id": "u1", "timestamp": "2026-12-06T10:00:00Z"}, "policy": {"selected": "medium"}, "targets": ["src/widget.ts"]},
            }), encoding="utf8")
            (root / "med-comp.json").write_text(json.dumps({
                "request_file": "doc/reports/request/MED-1/component-design/request.json",
                "targets": ["src/widget.ts"], "content_fingerprint": "c" * 64,
                "checks": [{"id": "coding_compile", "status": "PASS", "severity": "BLOCKER"}],
                "execution": {"executed": True, "exitCode": 0, "durationMs": 5000},
            }), encoding="utf8")
            self.assertEqual("full_delivery_cannot_use_direct", invoke(root, "usage", "--finalize", "--direct", "--request-file", "doc/reports/request/MED-1/component-design/request.json", "--evidence", "med-comp.json", ok=False)["reason"])
            # (d) 缺可信原始时间且无既有 .usage-id -> 拒绝以结算时刻开户
            (root / "no-ts.json").write_text(json.dumps({
                "checks": [{"id": "coding_compile", "status": "PASS", "severity": "BLOCKER"}],
                "execution": {"executed": True, "exitCode": 0, "durationMs": 5000},
                "intake_context": {"session_id": "s1", "user": {"id": "u1"}, "targets": ["src/widget.ts"], "content_fingerprint": "d" * 64},
            }), encoding="utf8")
            self.assertEqual("missing_origin_timestamp", invoke(root, "usage", "--finalize", "--direct", "--feature", "NEG-NOTS", "--evidence", "no-ts.json", ok=False)["reason"])
            self.assertFalse((root / "doc/features/NEG-NOTS/.usage-id").exists(), "缺原时间绝不能按结算时刻建 .usage-id")
            self.assertEqual(before_neg, ledger.read_bytes(), "四个零写反例均不得改动账本")

            # 4) R05 严格归属：多条记录结果行相同、同作者会话或任意 quality_review 均不得误归因
            strict_r05 = native(root, r"""
              const faUrl = require("node:url").pathToFileURL(path.join(projectRoot,
                "doc/extensions/devops/base/hooks/shared/framework-access.mjs"));
              import(faUrl).then(({ extractWorkUnitAcceptedActivities }) => {
                const mkOut = (runRel, invId, obj) => {
                  const p = path.join(projectRoot, runRel, 'phases', 'work-unit-verifier', invId, 'construction-output.txt');
                  fs.mkdirSync(path.dirname(p), { recursive: true });
                  const text = JSON.stringify(obj);
                  fs.writeFileSync(p, text, 'utf8');
                  return {
                    path: `phases/work-unit-verifier/${invId}/construction-output.txt`,
                    sha256: require('node:crypto').createHash('sha256').update(Buffer.from(text, 'utf8')).digest('hex'),
                  };
                };
                const runRel = 'doc/features/R05-AMB/goal-runs/run-amb';
                const o1 = mkOut(runRel, 'inv-1', { results: [{ expectation: 0, status: 'satisfied', actual: 'a', evidence: ['x'] }] });
                const o2 = mkOut(runRel, 'inv-2', { results: [{ expectation: 0, status: 'satisfied', actual: 'b', evidence: ['y'] }] });
                const evs = [
                  { type: 'agent_invoke_end', phase: 'work-unit-verifier', invoke_id: 'inv-1', provider_session_id: 'vs-1' },
                  { type: 'work_unit_evidence', invoke_id: 'inv-1', candidate_sha256: 'cand-1', original: o1 },
                  { type: 'agent_invoke_end', phase: 'work-unit-verifier', invoke_id: 'inv-2', provider_session_id: 'vs-2' },
                  { type: 'work_unit_evidence', invoke_id: 'inv-2', candidate_sha256: 'cand-1', original: o2 },
                ];
                const amb = extractWorkUnitAcceptedActivities(projectRoot, {
                  runId: 'run-amb', feature: 'R05-AMB', reportDir: runRel, events: evs,
                  evidence: { candidateSha256: 'cand-1', completionEligible: true, workUnitResults: [{ expectation_number: 0, status: 'satisfied', evidence: ['x'] }] },
                });
                // 同作者会话的 verifier 不能归属
                const evSame = [
                  { type: 'agent_invoke_end', phase: 'work-unit-author', invoke_id: 'inv-a', provider_session_id: 'shared-sess' },
                  { type: 'agent_invoke_end', phase: 'work-unit-verifier', invoke_id: 'inv-1', provider_session_id: 'shared-sess' },
                  { type: 'work_unit_evidence', invoke_id: 'inv-1', candidate_sha256: 'cand-1', original: o1 },
                ];
                const sameSess = extractWorkUnitAcceptedActivities(projectRoot, {
                  runId: 'run-amb', feature: 'R05-AMB', reportDir: runRel, events: evSame,
                  evidence: { candidateSha256: 'cand-1', completionEligible: true, workUnitResults: [{ expectation_number: 0, status: 'satisfied', evidence: ['x'] }] },
                });
                console.log(JSON.stringify({ amb, sameSess }));
              });
            """)
            self.assertEqual(1, len(strict_r05["amb"]))
            self.assertEqual("unattributed", strict_r05["amb"][0]["kind"], strict_r05["amb"])
            self.assertIsNone(strict_r05["amb"][0]["invoke_id"])
            self.assertEqual(1, len(strict_r05["sameSess"]))
            self.assertEqual("unattributed", strict_r05["sameSess"][0]["kind"], strict_r05["sameSess"])

            # 5) S03 返修3 反例：有效/无效 CU 身份边界、缺结束事件不归属、只有建议不新建完成活动、
            #    质量缺陷须由原生 parseQualityReview 归属（不手抄替代分支）、反例归属保留
            s03_extra = native(root, r"""
              const { pathToFileURL } = require("node:url");
              const work = utils("work-unit-completion");
              const fi = require("./scripts/utils/feature-identity.js");
              const cuMod = utils("change-unit-path");
              Promise.all([
                import(pathToFileURL(path.join(projectRoot, "doc/extensions/devops/base/hooks/shared/framework-access.mjs")).href),
                import(pathToFileURL(path.join(projectRoot, "doc/extensions/devops/base/hooks/shared/feature-paths.mjs")).href),
              ]).then(([fa, fp]) => {
                // 5a) 有效 CU vs 无效 CU：无效 CU 不得给出可用目录，featureRoot/resolveProjectPaths 必须在读写前抛错
                const bpId = "wallet-balance-refresh";
                const validUnits = cuMod.enumerateCanonicalChangeUnits(projectRoot, bpId);
                const validCuFid = validUnits.length ? fi.encodeCuFeatureId(bpId, validUnits[0].changeUnit.change_unit_id) : null;
                const validIdent = validCuFid ? fa.featureIdentity(projectRoot, validCuFid) : null;
                const validDir = validCuFid ? fa.featureDir(projectRoot, validCuFid) : null;
                const validRoot = validCuFid ? fp.featureRoot(projectRoot, validCuFid) : null;

                const badCuFid = fi.encodeCuFeatureId(bpId, "cu-nonexistent-ghost");
                const badIdent = fa.featureIdentity(projectRoot, badCuFid);
                const badDir = fa.featureDir(projectRoot, badCuFid);
                let badRootErr = null;
                try { fp.featureRoot(projectRoot, badCuFid); } catch (e) { badRootErr = String(e.message); }
                let badPathsErr = null;
                try { fp.resolveProjectPaths(projectRoot, badCuFid); } catch (e) { badPathsErr = String(e.message); }

                const mkOut = (runRel, invId, obj) => {
                  const p = path.join(projectRoot, runRel, 'phases', 'work-unit-verifier', invId, 'construction-output.txt');
                  fs.mkdirSync(path.dirname(p), { recursive: true });
                  const text = JSON.stringify(obj);
                  fs.writeFileSync(p, text, 'utf8');
                  return {
                    path: `phases/work-unit-verifier/${invId}/construction-output.txt`,
                    sha256: require('node:crypto').createHash('sha256').update(Buffer.from(text, 'utf8')).digest('hex'),
                  };
                };
                const runRel = 'doc/features/S03-EXTRA/goal-runs/run-s03';
                // 5b) 缺 agent_invoke_end（只有 start + evidence）-> 不可归属为已完成 invoke
                const oOpen = mkOut(runRel, 'inv-open', { results: [{ expectation: 0, status: 'satisfied', actual: 'ok', evidence: ['a'] }] });
                const missingEnd = fa.extractWorkUnitAcceptedActivities(projectRoot, {
                  runId: 'run-s03', feature: 'S03-EXTRA', reportDir: runRel,
                  events: [
                    { type: 'agent_invoke_start', phase: 'work-unit-verifier', invoke_id: 'inv-open', ts: '2026-12-03T10:00:00Z' },
                    { type: 'work_unit_evidence', invoke_id: 'inv-open', candidate_sha256: 'cand-s03', original: oOpen },
                  ],
                  evidence: { candidateSha256: 'cand-s03', completionEligible: true, workUnitResults: [{ expectation_number: 0, status: 'satisfied', evidence: ['a'] }] },
                });

                // 5c) 只有建议文字（无 results、无 defects）-> 不产生新完成活动
                const oSug = mkOut(runRel, 'inv-sug', { results: [], quality_review: { defects: [], suggestions: ['建议调整命名'] } });
                const suggestionsOnly = fa.extractWorkUnitAcceptedActivities(projectRoot, {
                  runId: 'run-s03', feature: 'S03-EXTRA', reportDir: runRel,
                  events: [
                    { type: 'agent_invoke_start', phase: 'work-unit-verifier', invoke_id: 'inv-sug' },
                    { type: 'agent_invoke_end', phase: 'work-unit-verifier', invoke_id: 'inv-sug', status: 'passed' },
                    { type: 'work_unit_evidence', invoke_id: 'inv-sug', candidate_sha256: 'cand-s03', original: oSug },
                  ],
                  evidence: { candidateSha256: 'cand-s03', completionEligible: false, workUnitResults: [], qualityDefects: [], qualitySuggestions: ['建议调整命名'] },
                  parseQualityReview: typeof work.parseQualityReview === 'function' ? work.parseQualityReview : null,
                });

                // 5d) 质量缺陷：传入原生 parseQualityReview 精确归属；不传原生解析器时不手抄替代分支，返回 unattributed
                const defectObj = { location: 'src/a.ts:10', counterexample: '空输入未拦', close_condition: '空输入报错', consequence: 'correctness' };
                const oDef = mkOut(runRel, 'inv-def', { results: [], review: { defects: [defectObj], suggestions: [] } });
                const evDef = [
                  { type: 'agent_invoke_start', phase: 'work-unit-verifier', invoke_id: 'inv-def' },
                  { type: 'agent_invoke_end', phase: 'work-unit-verifier', invoke_id: 'inv-def', status: 'passed' },
                  { type: 'work_unit_evidence', invoke_id: 'inv-def', candidate_sha256: 'cand-s03', original: oDef },
                ];
                const defNoNative = fa.extractWorkUnitAcceptedActivities(projectRoot, {
                  runId: 'run-s03', feature: 'S03-EXTRA', reportDir: runRel, events: evDef,
                  evidence: { candidateSha256: 'cand-s03', completionEligible: false, workUnitResults: [], qualityDefects: [defectObj] },
                  parseQualityReview: null,
                });
                const defWithNative = fa.extractWorkUnitAcceptedActivities(projectRoot, {
                  runId: 'run-s03', feature: 'S03-EXTRA', reportDir: runRel, events: evDef,
                  evidence: { candidateSha256: 'cand-s03', completionEligible: false, workUnitResults: [], qualityDefects: [defectObj] },
                  parseQualityReview: typeof work.parseQualityReview === 'function' ? work.parseQualityReview : null,
                });

                console.log(JSON.stringify({
                  validCuFid, validStatus: validIdent?.status ?? null, validDirOk: Boolean(validDir && validRoot === validDir),
                  badStatus: badIdent.status, badDir, badRootErr, badPathsErr,
                  missingEnd, suggestionsOnly, defNoNative, defWithNative,
                  hasNativeParser: typeof work.parseQualityReview === 'function',
                }));
              });
            """)
            self.assertEqual("invalid", s03_extra["badStatus"])
            self.assertIsNone(s03_extra["badDir"], "无效 CU 的 featureDir 必须为 null")
            self.assertTrue(s03_extra["badRootErr"], "无效 CU 的 featureRoot 必须在读写前报错")
            self.assertTrue(s03_extra["badPathsErr"], "无效 CU 的 resolveProjectPaths 必须在读写前报错")
            self.assertTrue(s03_extra["validCuFid"], "夹具必须存在真实合法 CU")
            self.assertEqual("ok", s03_extra["validStatus"])
            self.assertTrue(s03_extra["validDirOk"])
            self.assertEqual(1, len(s03_extra["missingEnd"]))
            self.assertEqual("unattributed", s03_extra["missingEnd"][0]["kind"], "缺结束事件不可归属为已完成 invoke")
            self.assertEqual([], s03_extra["suggestionsOnly"], "只有建议文字不得新建完成活动")
            self.assertEqual("unattributed", s03_extra["defNoNative"][0]["kind"], "缺少原生 parseQualityReview 时不得靠手抄分支替代")
            self.assertTrue(s03_extra["hasNativeParser"], "固定包应导出原生 parseQualityReview")
            self.assertEqual("invoke", s03_extra["defWithNative"][0]["kind"], s03_extra["defWithNative"])
            self.assertEqual("inv-def", s03_extra["defWithNative"][0]["invoke_id"])

    def test_s07_update_completion_preserved_when_start_missing_and_unattributable_rejected(self):
        """S07：已关闭且由既有 .usage-id 唯一归属的更新缺起点时保留完成与轮次、耗时未取得；缺身份又缺起点则拒猜钟；stats 分开表达完成与计时缺失。"""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            consumer(root)
            ledger = root / "doc/usage.json"
            home = root / "doc/features/AR90701"
            story = home / "AR/story.md"
            story.parent.mkdir(parents=True)
            story.write_text(DRAFT + "\n旧限额 200。\n", encoding="utf8")

            # 1) 预先存在可信 .usage-id（例如由原需求起单建立），但更新记录缺失 started_at
            (home / ".usage-id").write_text("20261210T090000.000Z\n", encoding="utf8")
            rec_dir = home / "AR/story-src/updates/u-nostart"
            rec_dir.mkdir(parents=True)
            rec_file = rec_dir / "record.json"
            rec_file.write_text(json.dumps({
                "feature": "AR90701",
                "update_id": "u-nostart",
                "input": {"request": "补记缺起点更新", "targets": ["AR/story.md"], "sources": [], "opinions": [], "base": None, "actor": {"agent": "cli", "model": None}},
                "started_at": None,
                "status": "closed",
                "closed_at": "2026-12-10T09:15:00.000Z",
                "pending": [],
                "completed_by": {"agent": "cli", "model": None, "ext": "2.0.10-rc.5", "fw": "3.1.0", "gaps": []},
                "before": {}, "ownedAfter": {}, "originalAssets": [], "reviewed": None, "incoming": {}, "decisions": [],
            }, ensure_ascii=False), encoding="utf8")

            res = native(root, r"""
              const uUrl = require("node:url").pathToFileURL(path.join(projectRoot, "doc/extensions/devops/base/skills/story/scripts/core/usage.mjs"));
              const pUrl = require("node:url").pathToFileURL(path.join(projectRoot, "doc/extensions/devops/base/hooks/shared/feature-paths.mjs"));
              Promise.all([import(uUrl), import(pUrl)]).then(([{ recordUsage }, { resolveProjectPaths }]) => {
                const paths = resolveProjectPaths(projectRoot, "AR90701");
                const r1 = recordUsage(paths, "story update", {
                  feature: "AR90701", update_id: "u-nostart", status: "closed", closed_at: "2026-12-10T09:15:00.000Z",
                });
                // 重入幂等：轮次不重复累加
                const r2 = recordUsage(paths, "story update", {
                  feature: "AR90701", update_id: "u-nostart", status: "closed", closed_at: "2026-12-10T09:15:00.000Z",
                });
                console.log(JSON.stringify({ r1, r2 }));
              });
            """)
            self.assertTrue(res["r1"]["recorded"] and res["r1"]["changed"], res["r1"])
            self.assertTrue(res["r1"]["timing_missing"], res["r1"])
            self.assertEqual("AR90701-20261210T090000.000Z", res["r1"]["key"])
            self.assertFalse(res["r2"]["changed"], "重入补记不得重复计数")
            node = json.loads(ledger.read_text(encoding="utf8"))["requirements"]["AR90701-20261210T090000.000Z"]
            self.assertEqual({"rounds": 1}, node["steps"]["story update"], "缺起点时只保留 rounds=1，绝不填 spent=0")

            # 2) 反例：既无 .usage-id 又缺 started_at -> 无法归属，拒绝猜钟，账本不变
            before_bytes = ledger.read_bytes()
            home2 = root / "doc/features/AR90702"
            rec2 = home2 / "AR/story-src/updates/u-noid/record.json"
            rec2.parent.mkdir(parents=True)
            rec2.write_text(json.dumps({
                "feature": "AR90702", "update_id": "u-noid",
                "input": {"request": "无身份更新", "targets": ["AR/story.md"], "sources": [], "opinions": [], "base": None, "actor": None},
                "started_at": None, "status": "closed", "closed_at": "2026-12-10T09:20:00.000Z", "pending": [],
                "before": {}, "ownedAfter": {}, "originalAssets": [], "reviewed": None, "incoming": {}, "decisions": [],
            }, ensure_ascii=False), encoding="utf8")
            denied = native(root, r"""
              const uUrl = require("node:url").pathToFileURL(path.join(projectRoot, "doc/extensions/devops/base/skills/story/scripts/core/usage.mjs"));
              const pUrl = require("node:url").pathToFileURL(path.join(projectRoot, "doc/extensions/devops/base/hooks/shared/feature-paths.mjs"));
              Promise.all([import(uUrl), import(pUrl)]).then(([{ recordUsage }, { resolveProjectPaths }]) => {
                try {
                  recordUsage(resolveProjectPaths(projectRoot, "AR90702"), "story update", {
                    feature: "AR90702", update_id: "u-noid", status: "closed", closed_at: "2026-12-10T09:20:00.000Z",
                  });
                  console.log(JSON.stringify({ ok: true }));
                } catch (e) {
                  console.log(JSON.stringify({ ok: false, reason: e.reason ?? null, message: e.message }));
                }
              });
            """)
            self.assertFalse(denied["ok"])
            self.assertEqual("missing_origin_timestamp", denied["reason"])
            self.assertEqual(before_bytes, ledger.read_bytes())

            # 3) stats.py collect 分别表达 completed=1, timed=0, rounds_total=1
            subprocess.run(["git", "init", "-q"], cwd=root, check=True)
            subprocess.run(["git", "add", "doc/usage.json"], cwd=root, check=True)
            subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "usage"], cwd=root, check=True)
            stats_py = root / "doc/extensions/devops/base/skills/story-stats/scripts/stats.py"
            p_st = subprocess.run(["python", "-X", "utf8", str(stats_py), "collect", "--project-root", str(root)],
                                  cwd=root, capture_output=True, text=True, encoding="utf8", check=True)
            st_out = json.loads(p_st.stdout)
            facts = json.loads(Path(st_out["facts"]).read_text(encoding="utf8"))
            upd_stats = facts["summary"]["steps"]["story update"]
            self.assertEqual({"completed": 1, "timed": 0, "spent_total": 0, "rounds_total": 1}, upd_stats)

    def test_s07_verifier_review_attribution_and_no_dead_target_fingerprint_export(self):
        """S07：核对 framework-access 已移除无消费者 computeRequestTargetFingerprint，且工作单元核验归属兼容 Maison 3.1 review 字符串建议并在多调用同结果时保持 unattributed。"""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            consumer(root)
            run_dir = root / "doc/features/AR90710/goal-runs/run-1"
            run_dir.mkdir(parents=True)

            # 构造三份原件：v-plain（无建议）、v-sugg（含 Maison 3.1 `review` 字符串建议与降级缺陷）、v-dup（同结果重复调用）
            plain_reply = json.dumps({"results": [{"expectation": 1, "status": "satisfied"}]}, ensure_ascii=False).encode("utf8")
            sugg_reply = json.dumps({
                "results": [{"expectation": 1, "status": "satisfied"}],
                "review": {
                    "coverage": {"read": ["a.ets"], "unread": []},
                    "defects": [{"location": "a.ets:10", "counterexample": "未写 close_condition 应降级为建议"}],
                    "suggestions": ["建议补充异常分支注释"],
                },
            }, ensure_ascii=False).encode("utf8")
            (run_dir / "v-plain.txt").write_bytes(plain_reply)
            (run_dir / "v-sugg.txt").write_bytes(sugg_reply)
            (run_dir / "v-dup.txt").write_bytes(sugg_reply)

            res = native(root, r"""
              const crypto = require("node:crypto");
              const { pathToFileURL } = require("node:url");
              const faUrl = pathToFileURL(path.join(projectRoot, "doc/extensions/devops/base/hooks/shared/framework-access.mjs"));
              const { parseQualityReview } = utils("work-unit-completion");
              const sha = b => crypto.createHash("sha256").update(b).digest("hex");
              const rDir = "doc/features/AR90710/goal-runs/run-1";
              const plainSha = sha(fs.readFileSync(path.join(projectRoot, rDir, "v-plain.txt")));
              const suggSha = sha(fs.readFileSync(path.join(projectRoot, rDir, "v-sugg.txt")));
              const cand = "a".repeat(64);
              import(faUrl).then((fa) => {
                // 1) computeRequestTargetFingerprint 必须已退出导出
                const hasDeadFp = Object.hasOwn(fa, "computeRequestTargetFingerprint");
                // 2) 单次完成核验（无建议）-> 唯一归属 inv-plain
                const actPlain = fa.extractWorkUnitAcceptedActivities(projectRoot, {
                  runId: "run-1", feature: "AR90710", reportDir: rDir,
                  events: [
                    { type: "agent_invoke_end", phase: "work-unit-verifier", invoke_id: "inv-plain", provider_session_id: "s-v1" },
                    { type: "work_unit_evidence", invoke_id: "inv-plain", candidate_sha256: cand, original: { path: "v-plain.txt", sha256: plainSha } },
                  ],
                  evidence: { candidateSha256: cand, workUnitResults: [{ expectation_number: 1, status: "satisfied" }], qualityDefects: [], qualitySuggestions: [] },
                  parseQualityReview,
                });
                // 3) 单次完成核验（含 review 字符串建议 + 降级建议）-> 仍唯一归属 inv-sugg，不误判 unattributed
                const actSugg = fa.extractWorkUnitAcceptedActivities(projectRoot, {
                  runId: "run-1", feature: "AR90710", reportDir: rDir,
                  events: [
                    { type: "agent_invoke_end", phase: "work-unit-verifier", invoke_id: "inv-sugg", provider_session_id: "s-v2" },
                    { type: "work_unit_evidence", invoke_id: "inv-sugg", candidate_sha256: cand, original: { path: "v-sugg.txt", sha256: suggSha } },
                  ],
                  evidence: {
                    candidateSha256: cand,
                    workUnitResults: [{ expectation_number: 1, status: "satisfied" }],
                    qualityDefects: [],
                    qualitySuggestions: ["建议补充异常分支注释", "a.ets:10：未写 close_condition 应降级为建议"],
                  },
                  parseQualityReview,
                });
                // 4) 同结果两次核验调用 -> 无法唯一归属，必须保留 unattributed + timing_gap，不得乱记
                const actDup = fa.extractWorkUnitAcceptedActivities(projectRoot, {
                  runId: "run-1", feature: "AR90710", reportDir: rDir,
                  events: [
                    { type: "agent_invoke_end", phase: "work-unit-verifier", invoke_id: "inv-sugg", provider_session_id: "s-v2" },
                    { type: "agent_invoke_end", phase: "work-unit-verifier", invoke_id: "inv-dup", provider_session_id: "s-v3" },
                    { type: "work_unit_evidence", invoke_id: "inv-sugg", candidate_sha256: cand, original: { path: "v-sugg.txt", sha256: suggSha } },
                    { type: "work_unit_evidence", invoke_id: "inv-dup", candidate_sha256: cand, original: { path: "v-dup.txt", sha256: suggSha } },
                  ],
                  evidence: {
                    candidateSha256: cand,
                    workUnitResults: [{ expectation_number: 1, status: "satisfied" }],
                    qualityDefects: [],
                    qualitySuggestions: ["建议补充异常分支注释"],
                  },
                  parseQualityReview,
                });
                console.log(JSON.stringify({ hasDeadFp, actPlain, actSugg, actDup }));
              });
            """)
            self.assertFalse(res["hasDeadFp"], "computeRequestTargetFingerprint 应已删除")
            self.assertEqual([{"id": "invoke:run-1:inv-plain", "step": "review", "invoke_id": "inv-plain", "kind": "invoke"}], res["actPlain"])
            self.assertEqual([{"id": "invoke:run-1:inv-sugg", "step": "review", "invoke_id": "inv-sugg", "kind": "invoke"}], res["actSugg"])
            self.assertEqual(1, len(res["actDup"]))
            self.assertEqual("unattributed", res["actDup"][0]["kind"])
            self.assertIsNone(res["actDup"][0]["invoke_id"])
            self.assertTrue(res["actDup"][0].get("timing_gap"))

    def test_s19_direct_usage_governance_and_legacy_alias_dedup(self):
        """S19：--direct 双分支拦截活动运行与未结完整单、拒 cu-*、历史终结后新微改放行、同改动不同委托不吞并、同报告双入口去重与旧账 alias 兼容。"""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            consumer(root)
            ledger = root / "doc/usage.json"
            src_f = root / "src/app.ts"
            src_f.parent.mkdir(parents=True, exist_ok=True)
            src_f.write_text("export const v = 1;\n", encoding="utf8")
            fp1 = hashlib.sha256(src_f.read_bytes()).hexdigest()

            def write_comp(rel, sid, uid, fp, dur=12000, req_file=None):
                p = root / rel
                p.parent.mkdir(parents=True, exist_ok=True)
                doc = {
                    "checks": [{"id": "coding_compile", "status": "PASS", "severity": "BLOCKER"}],
                    "execution": {"executed": True, "exitCode": 0, "durationMs": dur},
                    "timestamp": "2026-12-22T10:05:00Z",
                    "intake_context": {
                        "session_id": sid,
                        "user": {"id": uid, "timestamp": "2026-12-22T10:00:00Z"},
                        "targets": ["src/app.ts"],
                        "content_fingerprint": fp,
                    },
                }
                if req_file:
                    doc["request_file"] = req_file
                    doc["targets"] = ["src/app.ts"]
                    doc["content_fingerprint"] = fp
                p.write_text(json.dumps(doc), encoding="utf8")
                return rel

            # 1) 拒绝 cu-* 编码主体走 --direct
            ev_cu = write_comp("rep-cu.json", "s-cu", "u-cu", fp1)
            r_cu = invoke(root, "usage", "--finalize", "--direct", "--feature", "cu-wallet-01", "--evidence", ev_cu, ok=False)
            self.assertEqual("invalid_feature_id", r_cu["reason"], r_cu)
            self.assertFalse(ledger.exists())

            # 2) 活动受管运行（RUNNING / 缺 run_end）走 --direct --feature（不传 --request-file）-> active_managed_run 零写入
            run_dir = root / "doc/features/RUN-LIVE/goal-runs/run-active-1"
            run_dir.mkdir(parents=True, exist_ok=True)
            (run_dir / "manifest.json").write_text(json.dumps({
                "schema_version": "1.0", "run_id": "run-active-1", "feature": "RUN-LIVE",
                "report_dir": "doc/features/RUN-LIVE/goal-runs/run-active-1",
                "created_at": "2026-12-22T09:00:00Z",
            }), encoding="utf8")
            (run_dir / "events.jsonl").write_text(json.dumps({"type": "run_start", "ts": "2026-12-22T09:00:00Z"}) + "\n", encoding="utf8")
            ev_live = write_comp("rep-live.json", "s-live", "u-live", fp1)
            r_live = invoke(root, "usage", "--finalize", "--direct", "--feature", "RUN-LIVE", "--evidence", ev_live, ok=False)
            self.assertEqual("active_managed_run", r_live["reason"], r_live)
            self.assertFalse(ledger.exists())

            def write_cd_req(rel, feat, sid, uid, policy, *, origin_request=None, requested_result="开发变更", extra=None):
                p = root / rel
                p.parent.mkdir(parents=True, exist_ok=True)
                doc = {
                    "schema_version": "1.0",
                    "phase": "component-design",
                    "requested_result": requested_result,
                    "targets": {"files": ["src/app.ts"], "tests": []},
                    "baseline": {"head": "WORKTREE"},
                    "inputs": {},
                    "allowed_test_writes": [],
                    "requirement_sources": [],
                    "design_target": f"doc/features/{feat}/blueprint/component-blueprint.yaml",
                    "intake_context": {
                        "session_id": sid,
                        "session_ref": f"{sid}#{uid}",
                        "user": {"id": uid, "timestamp": "2026-12-22T09:30:00Z"},
                        "policy": policy,
                        "targets": ["src/app.ts"],
                    },
                }
                if origin_request:
                    doc["origin_request"] = origin_request
                if extra:
                    doc.update(extra)
                p.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf8")
                return p

            # 3) 未结算的中型受管交付请求走 --direct --feature（不传 --request-file）-> full_delivery_cannot_use_direct 零写入
            write_cd_req(
                "doc/reports/request/MED-BYPASS/component-design/request.json",
                "MED-BYPASS", "s-med", "u-med", {"selected": "medium", "blueprint": "full"},
            )
            ev_med = write_comp("rep-med.json", "s-med-other", "u-med-other", fp1)
            r_med = invoke(root, "usage", "--finalize", "--direct", "--feature", "MED-BYPASS", "--evidence", ev_med, ok=False)
            self.assertEqual("full_delivery_cannot_use_direct", r_med["reason"], r_med)
            self.assertFalse(ledger.exists())

            # 4) 历史受管运行已终结（COMPLETED）后，同主体新独立微改正常放行记账
            done_dir = root / "doc/features/DONE-HIST/goal-runs/run-done-1"
            done_dir.mkdir(parents=True, exist_ok=True)
            (done_dir / "manifest.json").write_text(json.dumps({
                "schema_version": "1.0", "run_id": "run-done-1", "feature": "DONE-HIST",
                "report_dir": "doc/features/DONE-HIST/goal-runs/run-done-1",
                "created_at": "2026-12-21T09:00:00Z",
            }), encoding="utf8")
            (done_dir / "events.jsonl").write_text(
                json.dumps({"type": "run_start", "ts": "2026-12-21T09:00:00Z"}) + "\n"
                + json.dumps({"type": "run_end", "status": "COMPLETED", "ts": "2026-12-21T09:10:00Z"}) + "\n",
                encoding="utf8",
            )
            ev_hist = write_comp("rep-hist.json", "s-new", "u-new", fp1, dur=15000)
            r_hist = invoke(root, "usage", "--finalize", "--direct", "--feature", "DONE-HIST", "--evidence", ev_hist)
            self.assertTrue(r_hist["recorded"] and r_hist["changed"], r_hist)

            # 5) 同单同改动指纹（fp1）在不同委托（s-A/u1 vs s-B/u2）下均计入（不吞并），且同一报告经 --request-file 与 --feature 双入口只记一次
            req_small_rel = "doc/reports/request/DUAL-19/component-design/request.json"
            write_cd_req(req_small_rel, "DUAL-19", "sess-A", "u1", {"selected": "trivial", "blueprint": "none"})
            ev_a = write_comp("rep-dual-a.json", "sess-A", "u1", fp1, dur=10000)
            ev_b = write_comp("rep-dual-b.json", "sess-B", "u2", fp1, dur=20000)
            r_a1 = invoke(root, "usage", "--finalize", "--direct", "--request-file", req_small_rel, "--evidence", ev_a)
            self.assertTrue(r_a1["changed"], r_a1)
            r_a2 = invoke(root, "usage", "--finalize", "--direct", "--feature", "DUAL-19", "--evidence", ev_a)
            self.assertFalse(r_a2["changed"], "同一报告先后经 --request-file 与 --feature 调用必须去重零增量")
            r_b1 = invoke(root, "usage", "--finalize", "--direct", "--feature", "DUAL-19", "--evidence", ev_b)
            self.assertTrue(r_b1["changed"], "同改动指纹的不同独立委托不得被误吞并")
            led_doc = json.loads(ledger.read_text(encoding="utf8"))
            self.assertEqual(30, led_doc["requirements"][r_a1["key"]]["steps"]["coding"]["spent"])

            # 6) 历史旧格式 confirmed_ids 通过 aliases 识别为 reused，不重复累加且不改写旧账
            leg_feat = "LEGACY-ALIAS-19"
            leg_ev = write_comp("rep-leg.json", "sess-leg", "u-leg", fp1, dur=25000)
            leg_r1 = invoke(root, "usage", "--finalize", "--direct", "--feature", leg_feat, "--evidence", leg_ev)
            self.assertTrue(leg_r1["changed"], leg_r1)
            pend_path = root / "doc/features" / leg_feat / "AR/story-src/usage-pending.json"
            pend_doc = json.loads(pend_path.read_text(encoding="utf8"))
            # 把 confirmed_ids 替换成旧版（无 originKey）格式 ID，模拟升级前已结账历史记录
            legacy_id = "direct:" + leg_feat + ":coding:" + hashlib.sha256(
                json.dumps({"change": fp1, "request_file": None}, separators=(",", ":")).encode("utf8")
            ).hexdigest()[:16]
            pend_doc["confirmed_ids"] = [legacy_id]
            pend_path.write_text(json.dumps(pend_doc), encoding="utf8")
            before_leg_ledger = ledger.read_bytes()
            leg_r2 = invoke(root, "usage", "--finalize", "--direct", "--feature", leg_feat, "--evidence", leg_ev)
            self.assertFalse(leg_r2["changed"], f"旧格式 confirmed_ids 必须经 aliases 识别为 reused：{leg_r2}")
            self.assertEqual(before_leg_ledger, ledger.read_bytes())

            # 7) R04 回归：FAILED/HALTED 运行不视作 originDone、缺 manifest.json 与损坏 request.json fail-closed、--request-file 拒 cu-* 并统一扫同主体未结完整单、已完结纯工程完整单放行新独立微改
            # 7a) 真实 goal-mode-entry.ts 创建的 initial-design Goal 运行停在 HALTED + 关联完整单 -> originDone=false -> full_delivery_cannot_use_direct 零写盘
            halt_feat = "HALT-FULL-19"
            if not (root / ".git").exists():
                subprocess.run(["git", "init", "-q"], cwd=root, check=True)
                subprocess.run(["git", "add", "src/app.ts"], cwd=root, check=True)
                subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "init"], cwd=root, check=True)
            harness_dir = root / "framework/harness"
            p_prep = subprocess.run(
                ["node", "-r", "ts-node/register/transpile-only", "scripts/goal-mode-entry.ts",
                 "--prepare-run", "--run-mode", "attended", "--project-root", str(root),
                 "--feature", halt_feat, "--requirement", "HALT 完整单开发", "--adapter", "claude"],
                cwd=harness_dir, capture_output=True, text=True, encoding="utf8", timeout=60,
            )
            self.assertEqual(0, p_prep.returncode, p_prep.stdout + p_prep.stderr)
            prep_doc = json.loads(p_prep.stdout)
            halt_run = Path(prep_doc["run_dir"])
            halt_mf_rel = (halt_run / "manifest.json").relative_to(root).as_posix()
            with (halt_run / "events.jsonl").open("a", encoding="utf8") as fh:
                fh.write(json.dumps({"type": "run_end", "status": "HALTED", "ts": "2026-12-22T09:05:00Z"}) + "\n")
            write_cd_req(
                f"doc/reports/request/{halt_feat}/component-design/request.json",
                halt_feat, "s-halt", "u-halt", {"selected": "medium", "blueprint": "full"},
                origin_request=halt_mf_rel, requested_result="HALT 完整单开发",
            )
            ev_halt = write_comp("rep-halt.json", "s-halt-new", "u-halt-new", fp1)
            before_r04 = ledger.read_bytes()
            r_halt = invoke(root, "usage", "--finalize", "--direct", "--feature", halt_feat, "--evidence", ev_halt, ok=False)
            self.assertEqual("full_delivery_cannot_use_direct", r_halt["reason"], r_halt)
            self.assertEqual(before_r04, ledger.read_bytes())

            # 7b) goal-runs 子目录缺失 manifest.json 与非法损坏 request.json -> active_managed_run + managed_state_unreadable 零写盘
            miss_mf_feat = "BROKEN-RUN-19"
            (root / "doc/features" / miss_mf_feat / "goal-runs/broken-dir").mkdir(parents=True, exist_ok=True)
            ev_bm = write_comp("rep-bm.json", "s-bm", "u-bm", fp1)
            r_bm = invoke(root, "usage", "--finalize", "--direct", "--feature", miss_mf_feat, "--evidence", ev_bm, ok=False)
            self.assertEqual("active_managed_run", r_bm["reason"], r_bm)
            self.assertEqual("managed_state_unreadable", r_bm.get("detail_reason"), r_bm)
            self.assertEqual(before_r04, ledger.read_bytes())

            bad_req_feat = "BAD-REQ-19"
            bad_req_p = root / "doc/reports/request" / bad_req_feat / "component-design/request.json"
            bad_req_p.parent.mkdir(parents=True, exist_ok=True)
            bad_req_p.write_text(json.dumps({
                "schema_version": "1.0", "phase": "component-design", "unknown_corrupt_field": 1,
                "design_target": f"doc/features/{bad_req_feat}/blueprint/component-blueprint.yaml",
            }), encoding="utf8")
            ev_br = write_comp("rep-br.json", "s-br", "u-br", fp1)
            r_br = invoke(root, "usage", "--finalize", "--direct", "--feature", bad_req_feat, "--evidence", ev_br, ok=False)
            self.assertEqual("active_managed_run", r_br["reason"], r_br)
            self.assertEqual("managed_state_unreadable", r_br.get("detail_reason"), r_br)
            self.assertEqual(before_r04, ledger.read_bytes())

            # 7c) --request-file 指向 cu-* 主体 -> invalid_feature_id 零写盘
            cu_req_rel = "doc/reports/request/cu-req-19/component-design/request.json"
            (root / cu_req_rel).parent.mkdir(parents=True, exist_ok=True)
            (root / cu_req_rel).write_text(json.dumps({
                "schema_version": "1.0", "phase": "component-design",
                "blueprint": {"ref": {"blueprint_id": "cu-AR90006--c1"}},
                "intake_context": {"session_id": "s-cu-r", "user": {"id": "u-cu-r", "timestamp": "2026-12-22T09:00:00Z"}, "targets": ["src/app.ts"]},
            }), encoding="utf8")
            r_cu_req = invoke(root, "usage", "--finalize", "--direct", "--request-file", cu_req_rel, "--evidence", ev_cu, ok=False)
            self.assertEqual("invalid_feature_id", r_cu_req["reason"], r_cu_req)
            self.assertEqual(before_r04, ledger.read_bytes())

            # 7d) 传小型 --request-file 但同主体存在另一份未结 medium 完整单 -> 统一扫描拦截 full_delivery_cannot_use_direct
            triv_req_rel = "doc/reports/request/MED-BYPASS-triv/component-design/request.json"
            write_cd_req(triv_req_rel, "MED-BYPASS", "s-med-triv", "u-med-triv", {"selected": "trivial", "blueprint": "none"})
            ev_triv_med = write_comp("rep-triv-med.json", "s-med-triv", "u-med-triv", fp1)
            r_triv_med = invoke(root, "usage", "--finalize", "--direct", "--request-file", triv_req_rel, "--evidence", ev_triv_med, ok=False)
            self.assertEqual("full_delivery_cannot_use_direct", r_triv_med["reason"], r_triv_med)
            self.assertEqual(before_r04, ledger.read_bytes())

            # 7e) 无 Goal 无需出版的纯工程 medium 完整单已有匹配 summary.json(PASS) -> 同委托仍阻断，新独立委托在双分支下均合法放行
            done_eng_feat = "ENG-DONE-19"
            done_eng_rel = f"doc/reports/request/{done_eng_feat}/component-design/request.json"
            done_eng_abs = write_cd_req(
                done_eng_rel, done_eng_feat, "s-eng-orig", "u-eng-orig", {"selected": "medium", "blueprint": "full"},
            )
            (done_eng_abs.parent / "summary.json").write_text(json.dumps({
                "subject": "request", "phase": "component-design", "requested_result": "开发变更",
                "verdict": "PASS", "fail": 0, "blockers": 0,
                "request_file": done_eng_rel,
            }, ensure_ascii=False), encoding="utf8")
            ev_eng_same = write_comp("rep-eng-same.json", "s-eng-orig", "u-eng-orig", fp1)
            r_eng_same = invoke(root, "usage", "--finalize", "--direct", "--feature", done_eng_feat, "--evidence", ev_eng_same, ok=False)
            self.assertEqual("full_delivery_cannot_use_direct", r_eng_same["reason"], r_eng_same)

            micro_eng_rel = f"doc/reports/request/{done_eng_feat}-micro/component-design/request.json"
            write_cd_req(micro_eng_rel, done_eng_feat, "s-eng-micro", "u-eng-micro", {"selected": "trivial", "blueprint": "none"})
            ev_eng_new = write_comp("rep-eng-new.json", "s-eng-micro", "u-eng-micro", fp1, dur=11000)
            r_eng_rf = invoke(root, "usage", "--finalize", "--direct", "--request-file", micro_eng_rel, "--evidence", ev_eng_new)
            self.assertTrue(r_eng_rf["recorded"] and r_eng_rf["changed"], r_eng_rf)
            r_eng_feat = invoke(root, "usage", "--finalize", "--direct", "--feature", done_eng_feat, "--evidence", ev_eng_new)
            self.assertFalse(r_eng_feat["changed"], "双分支对同一已完结历史单后的新独立微改报告去重零增量")
