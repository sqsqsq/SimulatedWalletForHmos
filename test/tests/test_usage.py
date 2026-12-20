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
                invoke(root,*args,"inputs","--request","修订名称","--data",json.dumps(
                    {"actor":{"agent":"host","model":"example"}}))
                story.write_bytes(story.read_bytes()+feature.encode())
                data=json.dumps({"AR/story.md":{"sha256":hashlib.sha256(story.read_bytes()).hexdigest()}})
                commands.append(["node",CLI,*args,"close","--data",data])
            held=ledger.with_name("usage.json.lock.held")
            held.write_bytes(b"")
            stopped=subprocess.run(commands[0],cwd=root,env={**os.environ,"USAGE_LOCK_WAIT_MS":"100"},
                                   capture_output=True,check=True,timeout=40)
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
            self.assertEqual(13, checked["total"])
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
