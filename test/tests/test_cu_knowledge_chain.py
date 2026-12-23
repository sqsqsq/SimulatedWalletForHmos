"""从蓝图实际责任对象读取工程契约、验收和跨层引用。"""
import json
import tempfile
import unittest
from pathlib import Path

from test_knowledge_task import BLUEPRINT, REPO_ROOT, consumer, native


class DesignEvidence(unittest.TestCase):
    def test_real_node_contract_and_acceptance(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            consumer(root)
            facts = native(root, """
              const api = utils('component-blueprint-path');
              const {blueprint} = api.loadCanonicalBlueprint(projectRoot,args[0],{allowUnboundDraft:true});
              const nodes = blueprint.design_views.flatMap(view => view.nodes ?? []);
              console.log(JSON.stringify(nodes.filter(n=>n.contracts && n.acceptance)));
            """,BLUEPRINT)
            self.assertTrue(facts)
            self.assertTrue(any(n["contracts"]["interfaces"] for n in facts))
            self.assertIn("账户卡片展示最新余额",[ac["expected_result"] for n in facts for ac in n["acceptance"]["criteria"]])

    def test_outlets_observe_the_values_and_actual_report_count(self):
        """对照候选只在测试侧。接收边界以外使用目标仓真实脱敏、统计和日志分派实现。"""
        shared = REPO_ROOT/"demo/05-SystemBase/CommFunc/src/main/ets/shared"
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            consumer(root)
            # 从签发资源定位查询入口，按清单逐件读回。不在夹具里替作者选定哪篇适用。
            receipts = native(root, """
              const page=knowledge.assembleKnowledge({
                projectRoot,frameworkRoot,subject:"component-design",role:"author"
              },"design-knowledge").entries.find(e=>e.kind==="extension");
              const base=path.resolve(projectRoot,path.dirname(page.path),"../shared");
              const url=name=>require("node:url").pathToFileURL(path.join(base,name));
              (async()=>{
              const {listKnowledge}=await import(url("knowledge-task.mjs"));
              const {activeKnowledge}=await import(url("knowledge.mjs"));
              const all=activeKnowledge(projectRoot);
              const catalog=listKnowledge(projectRoot,{role:"blueprint"});
              const texts=catalog.enabled.map(row=>{
                const entry=all[row.kind].find(item=>row.path.endsWith("/"+item.file));
                return {row,halves:entry.halves};
              });
              const ts=require("typescript"), cache=new Map();
              let receipt;
              const ports={
                '@kit.PerformanceAnalysisKit':{hiAppEvent:{EventType:{STATISTIC:"chart",BEHAVIOR:"voc"},
                  write:e=>{receipt.reports.push(e);return Promise.resolve()}}},
                '../log/Logger':{Logger:{info:(...v)=>receipt.logs.push(v),error:(...v)=>receipt.logs.push(v)}}
              };
              function load(file) {
                if(cache.has(file))return cache.get(file);
                const exports={};
                cache.set(file,exports);
                const code=ts.transpileModule(fs.readFileSync(file+'.ets','utf8'),{compilerOptions:{
                  target:ts.ScriptTarget.ES2022,module:ts.ModuleKind.CommonJS}}).outputText;
                new Function('exports','require',code)(exports,id=>ports[id]??load(path.resolve(path.dirname(file),id)));
                return exports;
              }
              const {MaskUtil}=load(args[0]+'/utils/MaskUtil');
              const {WalletHAManager:ha}=load(args[0]+'/ha/WalletHAManager');
              const {WalletHAEventID}=load(args[0]+'/ha/WalletHAEventID');
              function attempt(raw,variant) {
                receipt={peer:[],logs:[],reports:[]};
                const display=MaskUtil.maskAccount(raw);
                const send=value=>receipt.peer.push(value);
                send(variant==="masked" ? display : raw);
                if(variant==="retry") send(raw);
                ports['../log/Logger'].Logger.info(variant==="unsafe" ? display : "submitted");
                ha.chartBuilder(WalletHAEventID.Wallet_COMMON,"send","success").report();
                if(variant==="extra") ha.vocBuilder("send","success").report();
                return receipt;
              }
              const attempts=[attempt("ABC1234","masked"),attempt("AB","unsafe"),
                attempt("ABC1234","extra"),attempt("AB","retry"),attempt("ABC1234","normal")];
              const {WalletFuncResult:result}=load(args[0]+'/ha/WalletFuncResult');
              function observe(actions) {
                receipt={logs:[],reports:[]};
                for(const action of actions) {
                  if (action==="diagnostic") ports["../log/Logger"].Logger.info("waiting");
                  else if(action==="coupled") ha.logAndReport("notify","waiting");
                  else {
                    const point=ha.chartBuilder(WalletHAEventID.Wallet_COMMON,"003","001");
                    point.setWalletEventDesc("received").setWalletFuncResult(action);
                    if (action===result.STEP_ERROR_BY_ERROR) point.setWalletEventExtCode("E42");
                    point.report();
                  }
                }
                return receipt;
              }
              const done=result.STEP_SUCCESS,failed=result.STEP_ERROR_BY_ERROR;
              const samples=[[],["diagnostic"],["coupled"],[done],[done,done],[failed,done],[result.SUCCESS]].map(observe);
              ports["@kit.PerformanceAnalysisKit"].hiAppEvent.write=()=>{throw Error("offline")};
              const interrupted=observe([done]);
              console.log(JSON.stringify({attempts,texts,samples,interrupted}));
              })();
            """,str(shared))
            halves=[]
            for item in receipts["texts"]:
                row=item["row"]
                if row["form"]!="halves":
                    continue
                raw=(root/row["path"]).read_text(encoding="utf8")
                self.assertTrue(row["applies_when"])
                for section in ("上篇","下篇"):
                    self.assertIn(item["halves"][section],raw)
                halves.append(row["kind"])
            self.assertIn("facts",halves)
            self.assertIn("patterns",halves)
            self.assertFalse(receipts["interrupted"]["reports"])
            self.assertTrue(receipts["interrupted"]["logs"])

            # 只判断接收侧的值与次数。是否应该调用、哪个结果可知由原件决定。
            quiet,diagnostic,coupled,once,repeated,retry,wrong=receipts["samples"]
            self.assertFalse(quiet["reports"] or quiet["logs"])
            self.assertTrue(diagnostic["logs"])
            self.assertFalse(diagnostic["reports"])
            self.assertEqual(["voc"],[event["eventType"] for event in coupled["reports"]])
            def accepted(sample,expected):
                values=[(e["eventType"],e["params"]["WalletEventID"],e["params"].get("WalletFuncResult"),
                         e["params"].get("WalletEventExtCode")) for e in sample["reports"]]
                return values==expected
            success=("chart","003_001","STEP_SUCCESS",None)
            error=("chart","003_001","STEP_ERROR_BY_ERROR","E42")
            self.assertTrue(accepted(once,[success]))
            self.assertFalse(accepted(quiet,[success]))  # 应发漏报
            self.assertFalse(accepted(once,[]))  # 尚未到达的步骤
            self.assertFalse(accepted(wrong,[success]))  # 步骤被当成整个流程
            self.assertFalse(accepted(repeated,[success]))  # 同一次迟到重复
            self.assertTrue(accepted(retry,[error,success]))  # 失败后获准的新尝试

            def issues(row, raw, calls=1):
                bad = []
                if row["peer"] != [raw]*calls:
                    bad.append("peer")
                if raw in json.dumps([row["logs"],row["reports"]]):
                    bad.append("exposure")
                if [event["eventType"] for event in row["reports"]] != ["chart"]:
                    bad.append("events")
                return bad
            self.assertEqual([["peer"],["exposure"],["events"],[],[]],
                             [issues(row,key,calls) for row,key,calls in zip(receipts["attempts"],
                              ["ABC1234","AB","ABC1234","AB","ABC1234"],[1,1,1,2,1],strict=True)])

    def test_s07_blueprint_author_consolidates_evidence_rules_and_scope_divergence(self):
        """S07：并入工程核实方法、撤空指针 evidence-rules.md、核设计发现装配交付与外方建设本端回传对照。"""
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            consumer(root)
            base = root / "doc/extensions/devops/base"
            self.assertFalse((base / "skills/story/reference/evidence-rules.md").exists(), "无接收者的 evidence-rules.md 必须退出")
            for p in base.rglob("*.md"):
                self.assertNotIn("evidence-rules.md", p.read_text(encoding="utf8"), f"残留失效引用: {p}")

            assembled = native(root, """
              const page = knowledge.assembleKnowledge({
                projectRoot, frameworkRoot, extensionBundle: bundle, role: "author", subject: "component-design"
              }, "design-knowledge");
              const entry = page.entries.find(e => e.kind === "extension");
              console.log(JSON.stringify({ path: entry.path, text: entry.content ?? read(entry.path) }));
            """)
            text = assembled["text"]
            self.assertIn("skills/story/reference/knowledge/protocol.md", text)
            self.assertNotIn("knowledge-task.mjs", text)
            self.assertNotIn("knowledge/manifest.yaml", text)
            proto_txt = (base / "skills/story/reference/knowledge/protocol.md").read_text(encoding="utf8")
            self.assertIn('knowledge-task.mjs" --project-root "."', proto_txt)
            self.assertIn("manifest.yaml", proto_txt)
            self.assertIn("真实调用、入参、返回和接收者", text)
            self.assertIn("外方负责建设", text)
            self.assertIn("微型单", text)
            self.assertIn("design_refs", text)
            for forbidden in ("MaskUtil", "WalletHAManager", "AR90006", "next-driver", "evidence-rules"):
                self.assertNotIn(forbidden, text)

    def test_s03_preselection_methods_review_defects_and_verifier_evidence_controls(self):
        """S03：核施工首轮验证选型依据、review.defects 降级规则、二级知识误入 evidence 拒收及 UT 五态与单/多 CU 归属边界。"""
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            consumer(root)

            # 1) 检查 blueprint / coding / ut / testing / meeting-read 关键指导到位且无 D9 过拟合
            base = root / "doc/extensions/devops/base"
            bp_md = (base / "hooks/blueprint/author.md").read_text(encoding="utf8")
            coding_md = (base / "hooks/coding/author.md").read_text(encoding="utf8")
            ut_md = (base / "hooks/ut/author.md").read_text(encoding="utf8")
            test_md = (base / "hooks/testing/author.md").read_text(encoding="utf8")
            mtg_md = (base / "skills/story/phases/meeting-read.md").read_text(encoding="utf8")

            self.assertIn("一份单不等于整个需求", bp_md)
            self.assertIn("兄弟单", bp_md)
            self.assertIn("在首次选择验证手段前确定依据", coding_md)
            self.assertIn("不向只读独核授予写权", coding_md)
            self.assertIn("仅编译通过、测试文件存在或未实际执行均不得视作通过", ut_md)
            self.assertIn("不得用本地模拟或单测代签真机结论", test_md)
            self.assertIn("禁止根据代码常量推定业务上限", mtg_md)
            for doc_text in (bp_md, coding_md, ut_md, test_md, mtg_md):
                for forbidden in ("MaskUtil", "WalletHAManager", "AR90006", "ISSUE-206", "chartBuilder", "vocBuilder"):
                    self.assertNotIn(forbidden, doc_text)

            # 2) 用 Maison 3.1 真实工作单元接收路径（readActualResults / readCurrentWorkUnitTools / readWorkUnitKnowledgeReferences）核实：
            #    review.defects 降级、UT 五态与候选/调用号变更、直接签入 vs 二级未签入知识、知识变更失效与多 CU 归属
            probe = native(root, r"""
              const crypto = require('node:crypto');
              const { parseQualityReview, readCurrentWorkUnitTools } = utils('work-unit-completion');
              const utCaseAt = internal('utils/work-unit-completion', 'utCaseAt');
              const readActualResults = internal('utils/work-unit-completion', 'readActualResults');
              const readWorkUnitKnowledgeReferences = internal('utils/work-unit-completion', 'readWorkUnitKnowledgeReferences');
              const { readRequestExecutionInputs } = utils('request-execution-inputs');
              const { readExtensionVerifierKnowledge } = utils('extension-runtime');
              const resolveOwn = internal('utils/independent-request-observations', 'resolveIndependentDesignOwnership');

              const sha = buf => crypto.createHash('sha256').update(buf).digest('hex');

              // A) review.defects: 合法 consequence(correctness) 保留为阻断 defect；非法 consequence(style) 降级为 suggestion
              const rev = parseQualityReview(JSON.stringify({
                review: {
                  coverage: { read: ['src/a.ts'], unread: [] },
                  defects: [
                    { location: 'src/a.ts:12', consequence: 'correctness', counterexample: '空输入未拦截', evidence: ['src/a.ts:12'], close_condition: '补空值校验' },
                    { location: 'src/a.ts:20', consequence: 'style', counterexample: '命名不够直观', evidence: ['src/a.ts:20'], close_condition: '重命名' },
                  ],
                  suggestions: ['补充注释'],
                  closed: [],
                },
              }));

              // B) 独立定位解析用例（仅证明 JSON Pointer 解析，绝不替代执行判定）
              const locatorParse = {
                passParsed: utCaseAt({ testResult: { passed_tests: [{ suite: 's', test: 't_pass' }] } }, '/testResult/passed_tests/0') ?? null,
                failParsed: utCaseAt({ testResult: { failures: [{ suite: 's', test: 't_fail' }] } }, '/testResult/failures/0') ?? null,
                emptyParsed: utCaseAt({ testResult: { passed_tests: [], failures: [] } }, '/testResult/passed_tests/0') ?? null,
              };

              // C) 构造真实工作单元输入与原件（含 HarmonyOS build-profile.json5），送入 Maison 3.1 真实接收路径（零测试侧布尔短路）
              const feature = args[0];
              const runId = 'run-ut-5states';
              const modDir = '01-Product/app';
              const srcRel = `${modDir}/src/main/ets/balance.ets`;
              const testRel = `${modDir}/src/test/balance.test.ets`;
              const toolDirRel = `doc/features/${feature}/goal-runs/${runId}/tools`;
              fs.mkdirSync(path.join(projectRoot, `${modDir}/src/main/ets`), { recursive: true });
              fs.mkdirSync(path.join(projectRoot, `${modDir}/src/test`), { recursive: true });
              fs.mkdirSync(path.join(projectRoot, toolDirRel), { recursive: true });
              fs.writeFileSync(path.join(projectRoot, 'build-profile.json5'), JSON.stringify({
                app: { products: [{ name: 'default' }] },
                modules: [{ name: 'app', srcPath: `./${modDir}` }],
              }), 'utf8');
              fs.writeFileSync(path.join(projectRoot, srcRel), 'export function refreshBalance(x: number): number { return x + 1; }\n', 'utf8');
              fs.writeFileSync(path.join(projectRoot, testRel), 'export function t_pass(): boolean { return true; }\n', 'utf8');

              const utInputs = readRequestExecutionInputs(projectRoot, frameworkRoot, 'ut', [testRel]);
              const compileInputs = readRequestExecutionInputs(projectRoot, frameworkRoot, 'compile', [srcRel]);
              if (!utInputs || !compileInputs) throw new Error('无法读取真实执行输入摘要');

              const writeFile = (relPath, objOrText) => {
                const abs = path.join(projectRoot, relPath);
                fs.mkdirSync(path.dirname(abs), { recursive: true });
                const text = typeof objOrText === 'string' ? objOrText : JSON.stringify(objOrText, null, 2);
                fs.writeFileSync(abs, text, 'utf8');
                return { path: relPath, sha256: sha(fs.readFileSync(abs)) };
              };

              const passUtObs = writeFile(`${toolDirRel}/ut-pass-result.json`, {
                testResult: { total: 1, passed: 1, failed: 0, passed_tests: [{ suite: 'balance', test: 't_pass' }], failures: [] },
              });
              const passReport = writeFile(`${toolDirRel}/ut-pass-report.json`, {
                checks: [{ id: 'request_ut_native', status: 'PASS', affected_files: [passUtObs.path], structured: { request_ut_sources: [{ file: testRel, cases: ['t_pass'] }] } }],
              });
              const failUtObs = writeFile(`${toolDirRel}/ut-fail-result.json`, {
                testResult: { total: 1, passed: 0, failed: 1, passed_tests: [], failures: [{ suite: 'balance', test: 't_fail', message: 'expected 2 got 1' }] },
              });
              const failReport = writeFile(`${toolDirRel}/ut-fail-report.json`, {
                checks: [{ id: 'request_ut_native', status: 'FAIL', affected_files: [failUtObs.path], structured: { request_ut_native_summary: { total: 1, failure: 1, error: 0, passed: 0 } } }],
              });
              const compileReport = writeFile(`${toolDirRel}/compile-report.json`, { checks: [{ id: 'compile', status: 'PASS' }] });

              const reqSourceRel = 'doc/features/wallet-balance-refresh/AR/design.md';
              const reqSourceAbs = path.join(projectRoot, reqSourceRel);
              fs.mkdirSync(path.dirname(reqSourceAbs), { recursive: true });
              fs.writeFileSync(reqSourceAbs, '# 需求\n刷新余额必须通过单元测试验证。\n', 'utf8');

              const expectation = {
                source_ref: `${reqSourceRel}#L2`,
                initial_state: '账户卡片已加载',
                action: '执行余额刷新单测',
                expected_result: '单测 t_pass 逐例通过',
                close_condition: '当前候选 UT 原件证明 t_pass 通过',
              };
              const candSha = 'cand-sha-v1';
              const currentCandidate = { sha256: candSha, files: new Set([srcRel, testRel]) };

              const signedKnowledge = readExtensionVerifierKnowledge(projectRoot, frameworkRoot, ['ut']);
              const signedRulePath = signedKnowledge.bindings.find(b => b.selected && b.enabled && b.path)?.path ?? null;
              if (!signedRulePath) {
                throw new Error('临时目标工程必须实际选中至少一条有效 UT 独核知识原件，不得静默跳过签入与漂移验证');
              }
              const secondaryLeafRel = 'doc/extensions/devops/knowledge/constraints/security-privacy.md';

              function runCase({ events, verdictStatus, evidenceRefs, materialCandidate = candSha, candidateOverride = currentCandidate, materialTools = [], knowledgeCurrent = true, customKnowledge = signedKnowledge }) {
                const output = JSON.stringify({
                  results: [{ expectation: 0, status: verdictStatus, actual: '按原件复核', evidence: evidenceRefs }],
                });
                const citedKnowledge = readWorkUnitKnowledgeReferences(projectRoot, customKnowledge, knowledgeCurrent, output);
                const judgment = {
                  id: 'v-1',
                  index: events.length,
                  original: { path: 'phases/work-unit-verifier/v-1/construction-output.txt', sha256: sha(Buffer.from(output, 'utf8')) },
                  output,
                  material: {
                    candidate_sha256: materialCandidate,
                    required_operations: ['ut'],
                    available_operations: ['compile', 'ut'],
                    expectations: [expectation],
                    expectation_numbers: [0],
                    tools: materialTools,
                  },
                  session: 'verifier-session-1',
                  adapter: 'claude',
                  rebuiltFrom: undefined,
                  knowledgeCurrent: citedKnowledge.current,
                  knowledgeReferences: citedKnowledge.references,
                  revised: [],
                  rejectedCorrections: new Map(),
                  rejectedBases: new Map(),
                  sameBasis: true,
                  awaitingFinal: false,
                  selectedOperations: [],
                  numbers: [0],
                  expectations: [expectation],
                };
                const criteria = {
                  expectations: [expectation],
                  numbers: [0],
                  sources: [{ source_ref: `${reqSourceRel}#L2` }],
                  verifierSession: 'verifier-session-1',
                  correctedAt: new Map(),
                  corrections: [],
                  judgments: [judgment],
                  pendingUserSources: [],
                  conditionProblems: new Map(),
                  designCorrectionProblems: [],
                  continuationImpacts: [],
                };
                const currentTools = readCurrentWorkUnitTools(projectRoot, feature, runId, events, candidateOverride.sha256);
                const res = readActualResults(projectRoot, feature, runId, events, criteria, candidateOverride);
                return {
                  currentToolOps: currentTools.map(t => `${t.operation}:${t.invoke_id}:${t.executed}:${t.successful}`),
                  status: res.results[0]?.status,
                  actual: res.results[0]?.actual,
                  evidence: res.results[0]?.evidence ?? [],
                  missingOperations: res.missingOperations,
                  verificationComplete: res.verificationComplete,
                  judgmentIssues: res.judgmentIssues,
                  knowledgeRecheckNeeded: res.knowledgeRecheckNeeded,
                  expiredOriginalsRejected: res.evidenceCounts?.expiredOriginalsRejected ?? 0,
                  citedKnowledgeRefs: [...citedKnowledge.references.entries()].map(([k, v]) => ({ ref: k, evidence: v.evidence ?? null, unread: Boolean(v.unread), note: v.note })),
                };
              }

              const makeUtTool = ({ invokeId = 'ut-1', executed = true, successful = true, conclusiveFailure = false, report = passReport, obs = passUtObs }) => ({
                operation: 'ut',
                invoke_id: invokeId,
                executed,
                successful,
                ...(conclusiveFailure ? { conclusive_failure: true } : {}),
                evidence: [report, obs],
                observations: [obs],
                binding: { targets: [testRel], execution_sha256: utInputs.sha256 },
              });

              const makeUtEvents = (tool, startInvokeId = tool.invoke_id, candidate = candSha) => ([
                { type: 'harness_start', phase: 'ut', invoke_id: startInvokeId, work_unit_evidence_tool: 'ut', candidate_sha256: candidate, work_unit_subject: { tests: [testRel], inputs: [] } },
                { type: 'harness_end', phase: 'ut', invoke_id: tool.invoke_id, work_unit_evidence_tool: 'ut', candidate_sha256: candidate, work_unit_tool_result: tool },
              ]);

              // 态 1：真实执行并逐例通过（同时签入直接知识依据）
              const passTool = makeUtTool({ executed: true, successful: true });
              const statePass = runCase({
                events: makeUtEvents(passTool),
                verdictStatus: 'satisfied',
                evidenceRefs: [`${passUtObs.path}#/testResult/passed_tests/0`, ...(signedRulePath ? [`${signedRulePath}#L1`] : [])],
                materialTools: [passTool],
              });

              // 态 2：仅将 executed 换为 false，保留一字未改的成功断言文本与原件 -> 真实接收必须拒收
              const unexecTool = makeUtTool({ executed: false, successful: true });
              const stateNotExecuted = runCase({
                events: makeUtEvents(unexecTool),
                verdictStatus: 'satisfied',
                evidenceRefs: [`${passUtObs.path}#/testResult/passed_tests/0`],
                materialTools: [unexecTool],
              });

              // 态 3：只有编译通过，无 UT 执行 -> 拒收且缺 ut 操作
              const compileTool = {
                operation: 'compile', invoke_id: 'cmp-1', executed: true, successful: true,
                evidence: [compileReport], observations: [compileReport],
                binding: { targets: [srcRel], execution_sha256: compileInputs.sha256 },
              };
              const stateCompileOnly = runCase({
                events: [
                  { type: 'harness_start', phase: 'compile', invoke_id: 'cmp-1', work_unit_evidence_tool: 'compile', candidate_sha256: candSha, work_unit_subject: { inputs: [] } },
                  { type: 'harness_end', phase: 'compile', invoke_id: 'cmp-1', work_unit_evidence_tool: 'compile', candidate_sha256: candSha, work_unit_tool_result: compileTool },
                ],
                verdictStatus: 'satisfied',
                evidenceRefs: [`${compileReport.path}#/checks/0/status`],
                materialTools: [compileTool],
              });

              // 态 4：只有测试源码文件存在、未执行 UT，判词只引测试源码行 -> 拒收并明确指出只引测试源码
              const stateFileOnly = runCase({
                events: [
                  { type: 'harness_start', phase: 'ut', invoke_id: 'ut-file-only', work_unit_evidence_tool: 'ut', candidate_sha256: candSha, work_unit_subject: { tests: [testRel], inputs: [] } },
                ],
                verdictStatus: 'satisfied',
                evidenceRefs: [`${testRel}#L1`],
                materialTools: [],
              });

              // 态 5a/5b：真实执行且断言失败 -> 反例被采信（可与未执行明确区分）；若判词谎称 satisfied 则拒收
              const failTool = makeUtTool({ invokeId: 'ut-fail', executed: true, successful: false, conclusiveFailure: true, report: failReport, obs: failUtObs });
              const stateFailCounterexample = runCase({
                events: makeUtEvents(failTool),
                verdictStatus: 'counterexample',
                evidenceRefs: [`${failUtObs.path}#/testResult/failures/0`],
                materialTools: [failTool],
              });
              const stateFailClaimPass = runCase({
                events: makeUtEvents(failTool),
                verdictStatus: 'satisfied',
                evidenceRefs: [`${failUtObs.path}#/testResult/failures/0`],
                materialTools: [failTool],
              });

              // 态 6a/6b：换候选摘要 或 操作号(invoke_id)不匹配 -> 禁止复用旧成功证据
              const stateCandidateChanged = runCase({
                events: makeUtEvents(passTool, 'ut-1', candSha),
                verdictStatus: 'satisfied',
                evidenceRefs: [`${passUtObs.path}#/testResult/passed_tests/0`],
                materialCandidate: 'cand-sha-v2',
                candidateOverride: { sha256: 'cand-sha-v2', files: new Set([srcRel, testRel]) },
                materialTools: [passTool],
              });
              const stateInvokeMismatch = runCase({
                events: makeUtEvents(passTool, 'ut-other', candSha),
                verdictStatus: 'satisfied',
                evidenceRefs: [`${passUtObs.path}#/testResult/passed_tests/0`],
                materialTools: [passTool],
              });

              // 态 7a/7b：二级未签入知识叶文件不得伪造 knowledge_evidence；已签入知识文件变更后触发重核
              const stateSecondaryLeaf = runCase({
                events: makeUtEvents(passTool),
                verdictStatus: 'satisfied',
                evidenceRefs: [`${secondaryLeafRel}#L1`],
                materialTools: [passTool],
              });
              const savedRuleBytes = fs.readFileSync(path.join(projectRoot, signedRulePath));
              let stateKnowledgeDrifted = null;
              fs.writeFileSync(path.join(projectRoot, signedRulePath), savedRuleBytes.toString('utf8') + '\n<!-- changed -->\n', 'utf8');
              try {
                stateKnowledgeDrifted = runCase({
                  events: makeUtEvents(passTool),
                  verdictStatus: 'satisfied',
                  evidenceRefs: [`${passUtObs.path}#/testResult/passed_tests/0`, `${signedRulePath}#L1`],
                  materialTools: [passTool],
                });
              } finally {
                fs.writeFileSync(path.join(projectRoot, signedRulePath), savedRuleBytes);
              }
              // 合法无知识对照：无扩展知识绑定时仍可独立完成 UT 采信
              const stateLegalNoKnowledge = runCase({
                events: makeUtEvents(passTool),
                verdictStatus: 'satisfied',
                evidenceRefs: [`${passUtObs.path}#/testResult/passed_tests/0`],
                materialTools: [passTool],
                customKnowledge: { bindings: [] },
              });

              // D) 多 CU 归属：用真实蓝图地址核实合法指派、伪造 CU、漏指派与单结果 combination 拒收
              const { blueprint: bp } = utils('component-blueprint-path').loadCanonicalBlueprint(projectRoot, args[0], { allowUnboundDraft: true });
              const firstNode = bp.design_views.flatMap(v => (v.nodes ?? []).map(n => ({ view_id: v.view_id ?? v.id, id: n.id ?? n.node_id })))[0];
              const addr = `view:${firstNode.view_id}/node:${firstNode.id}`;
              const units = [
                { change_unit_id: 'cu-1', design_refs: [{ target: { kind: 'node', view_id: firstNode.view_id, id: firstNode.id } }], provides: [], requires: [] },
                { change_unit_id: 'cu-2', design_refs: [], provides: [], requires: [] },
              ];
              const ownership = resolveOwn(3, bp, units, [[
                { expectation: 0, owner: { change_unit_id: 'cu-1' }, design_ref: addr },
                { expectation: 1, owner: { change_unit_id: 'cu-ghost' }, design_ref: addr },
              ]]);
              console.log(JSON.stringify({
                defectsCount: rev.defects.length,
                defectConsequence: rev.defects[0]?.consequence,
                demoted: rev.demoted,
                suggestionsCount: rev.suggestions.length,
                locatorParse,
                signedRulePath,
                secondaryLeafRel,
                utStates: {
                  pass: statePass,
                  notExecuted: stateNotExecuted,
                  compileOnly: stateCompileOnly,
                  fileOnly: stateFileOnly,
                  failCounterexample: stateFailCounterexample,
                  failClaimPass: stateFailClaimPass,
                  candidateChanged: stateCandidateChanged,
                  invokeMismatch: stateInvokeMismatch,
                  secondaryLeaf: stateSecondaryLeaf,
                  knowledgeDrifted: stateKnowledgeDrifted,
                  legalNoKnowledge: stateLegalNoKnowledge,
                },
                ownership,
              }));
            """, BLUEPRINT)
            self.assertEqual(1, probe["defectsCount"])
            self.assertEqual("correctness", probe["defectConsequence"])
            self.assertEqual(1, probe["demoted"])
            self.assertEqual(2, probe["suggestionsCount"])
            self.assertEqual(["passed_tests", "s", "t_pass"], probe["locatorParse"]["passParsed"])
            self.assertEqual(["failures", "s", "t_fail"], probe["locatorParse"]["failParsed"])
            self.assertIsNone(probe["locatorParse"]["emptyParsed"])

            st = probe["utStates"]
            # 1) 真实执行通过 -> satisfied + verificationComplete + 采信原件含逐例指针与已签直接知识
            self.assertEqual("satisfied", st["pass"]["status"], st["pass"])
            self.assertTrue(st["pass"]["verificationComplete"], st["pass"])
            self.assertEqual([], st["pass"]["missingOperations"], st["pass"])
            self.assertTrue(any("#/testResult/passed_tests/0" in e for e in st["pass"]["evidence"]), st["pass"])
            self.assertTrue(probe["signedRulePath"], "必须实际选中有效已签知识原件")
            self.assertTrue(any(r["evidence"] and probe["signedRulePath"] in r["evidence"] for r in st["pass"]["citedKnowledgeRefs"]), st["pass"])

            # 2) 仅 executed=false，保留完全相同的通过断言文本 -> 真实接收必须拒收
            self.assertEqual([], st["notExecuted"]["currentToolOps"], st["notExecuted"])
            self.assertEqual("missing_evidence", st["notExecuted"]["status"], st["notExecuted"])
            self.assertFalse(st["notExecuted"]["verificationComplete"], st["notExecuted"])
            self.assertIn("ut", st["notExecuted"]["missingOperations"], st["notExecuted"])
            self.assertTrue(st["notExecuted"]["judgmentIssues"], st["notExecuted"])

            # 3) 仅编译通过 -> 拒收且仍缺 ut
            self.assertEqual("missing_evidence", st["compileOnly"]["status"], st["compileOnly"])
            self.assertFalse(st["compileOnly"]["verificationComplete"], st["compileOnly"])
            self.assertIn("ut", st["compileOnly"]["missingOperations"], st["compileOnly"])

            # 4) 仅测试源码文件 -> 拒收并报只引测试源码
            self.assertEqual("missing_evidence", st["fileOnly"]["status"], st["fileOnly"])
            self.assertFalse(st["fileOnly"]["verificationComplete"], st["fileOnly"])
            self.assertIn("只引了测试源码", st["fileOnly"]["actual"], st["fileOnly"])

            # 5) 真实执行失败 -> 反例成立（与未执行可区分）；谎称 satisfied 被拒收
            self.assertEqual("counterexample", st["failCounterexample"]["status"], st["failCounterexample"])
            self.assertTrue(st["failCounterexample"]["verificationComplete"], st["failCounterexample"])
            self.assertTrue(any("#/testResult/failures/0" in e for e in st["failCounterexample"]["evidence"]), st["failCounterexample"])
            self.assertEqual("missing_evidence", st["failClaimPass"]["status"], st["failClaimPass"])
            self.assertFalse(st["failClaimPass"]["verificationComplete"], st["failClaimPass"])

            # 6) 换候选摘要 / 操作号不匹配 -> 均不得复用旧通过证据
            self.assertEqual("missing_evidence", st["candidateChanged"]["status"], st["candidateChanged"])
            self.assertGreaterEqual(st["candidateChanged"]["expiredOriginalsRejected"], 1, st["candidateChanged"])
            self.assertIn("ut", st["candidateChanged"]["missingOperations"], st["candidateChanged"])
            self.assertEqual("missing_evidence", st["invokeMismatch"]["status"], st["invokeMismatch"])
            self.assertEqual([], st["invokeMismatch"]["currentToolOps"], st["invokeMismatch"])

            # 7) 二级未签入叶文件不得伪造 knowledge_evidence；已签入知识变更后必须触发重核（零条件跳过）；合法无知识另测
            self.assertEqual([], st["secondaryLeaf"]["citedKnowledgeRefs"], "未签入二级叶文件不得进入 knowledge_evidence")
            self.assertEqual("missing_evidence", st["secondaryLeaf"]["status"], st["secondaryLeaf"])
            self.assertIsNotNone(st["knowledgeDrifted"], "已签入知识漂移验证必须真实执行")
            self.assertTrue(st["knowledgeDrifted"]["knowledgeRecheckNeeded"], st["knowledgeDrifted"])
            self.assertEqual("missing_evidence", st["knowledgeDrifted"]["status"], st["knowledgeDrifted"])
            self.assertFalse(st["knowledgeDrifted"]["verificationComplete"], st["knowledgeDrifted"])
            self.assertEqual("satisfied", st["legalNoKnowledge"]["status"], st["legalNoKnowledge"])
            self.assertTrue(st["legalNoKnowledge"]["verificationComplete"], st["legalNoKnowledge"])
            self.assertEqual([], st["legalNoKnowledge"]["citedKnowledgeRefs"], st["legalNoKnowledge"])

            self.assertEqual({"change_unit_id": "cu-1"}, probe["ownership"][0]["owner"])
            self.assertEqual("unassigned", probe["ownership"][1]["owner"])
            self.assertEqual("unassigned", probe["ownership"][2]["owner"])

    def test_s03_host_boundary_load_native_withdrawn_projection_unified_and_knowledge_faults(self):
        """S03/R11：收回 framework-access.loadNative 对外导出、评审投影检查统一、好坏混合/禁用/损坏知识分报不静默。"""
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            consumer(root)

            # 1) 验证 framework-access 不再对外导出 loadNative，entries.mjs 通过具名 inspectHostExtension 正常运行
            check = native(root, r"""
              const { pathToFileURL } = require('node:url');
              (async () => {
                const fa = await import(pathToFileURL(path.join(projectRoot, 'doc/extensions/devops/base/hooks/shared/framework-access.mjs')).href);
                const entries = await import(pathToFileURL(path.join(projectRoot, 'doc/extensions/devops/base/skills/story-adaptation/scripts/entries.mjs')).href);
                const kt = await import(pathToFileURL(path.join(projectRoot, 'doc/extensions/devops/base/hooks/shared/knowledge-task.mjs')).href);
                const ev = entries.evaluateDevopsEntries(projectRoot, null, { purpose: 'general' });
                const bpMissing = fa.readBlueprint(projectRoot, args[0], 'draft');
                const valMissing = fa.validateReviewProjection(projectRoot, args[0]);
                const projAbs = path.join(projectRoot, bpMissing.projection.path);
                fs.writeFileSync(projAbs, '# 过期投影\n', 'utf8');
                const bpStale = fa.readBlueprint(projectRoot, args[0], 'draft');
                const valStale = fa.validateReviewProjection(projectRoot, args[0]);
                const cleanList = kt.listKnowledge(projectRoot);
                console.log(JSON.stringify({
                  hasLoadNative: 'loadNative' in fa,
                  hasInspectHostExtension: typeof fa.inspectHostExtension === 'function',
                  entriesEnabled: ev.enabled,
                  entriesStatus: ev.status,
                  entriesActiveCount: (ev.active_bindings || []).length,
                  entriesBroken: ev.broken_bindings || [],
                  missingMatch: bpMissing.projection.status === 'missing' && !valMissing.exists && bpMissing.projection.path === valMissing.path,
                  staleMatch: bpStale.projection.status === 'stale' && valStale.exists && !valStale.ok && Boolean(valStale.sha256) && bpStale.projection.path === valStale.path && bpStale.projection.issues.length === valStale.issues.length && valStale.issues.length > 0,
                  cleanStatus: cleanList.status,
                  cleanEnabledCount: cleanList.enabled.length,
                }));
              })().catch(e => { console.error(e); process.exitCode = 1; });
            """, BLUEPRINT)
            self.assertFalse(check["hasLoadNative"], "framework-access 不得再对外导出通用 loadNative")
            self.assertTrue(check["hasInspectHostExtension"])
            self.assertTrue(check["entriesEnabled"], check)
            self.assertGreater(check["entriesActiveCount"], 0, check)
            self.assertEqual([], check["entriesBroken"], check)
            self.assertTrue(check["missingMatch"], check)
            self.assertTrue(check["staleMatch"], check)
            self.assertEqual("ok", check["cleanStatus"])
            self.assertGreater(check["cleanEnabledCount"], 0)

            # 2) 损坏一个已启用知识文件、禁用另一个知识文件 -> 好坏混合分报 incomplete，可用项保留，坏项显式列在 issues
            manifest_path = root / "doc/extensions/devops/knowledge/manifest.yaml"
            import yaml
            mdoc = yaml.safe_load(manifest_path.read_text(encoding="utf8"))
            entries = mdoc["entries"]
            first_key = entries[0]["path"]
            second_key = entries[1]["path"]
            entries[1]["enabled"] = False
            manifest_path.write_text(yaml.safe_dump(mdoc, allow_unicode=True, sort_keys=False), encoding="utf8")
            broken_file = root / "doc/extensions/devops/knowledge" / first_key
            broken_file.write_text("---\nkind: [unclosed\n---\nbody\n", encoding="utf8")

            mixed = native(root, r"""
              const { pathToFileURL } = require('node:url');
              (async () => {
                const kt = await import(pathToFileURL(path.join(projectRoot, 'doc/extensions/devops/base/hooks/shared/knowledge-task.mjs')).href);
                console.log(JSON.stringify(kt.listKnowledge(projectRoot)));
              })().catch(e => { console.error(e); process.exitCode = 1; });
            """)
            self.assertEqual("incomplete", mixed["status"], mixed)
            self.assertTrue(any(first_key in i["path"] for i in mixed["issues"]), mixed["issues"])
            self.assertTrue(any(second_key == d["id"] for d in mixed["disabled"]), mixed["disabled"])
            self.assertGreater(len(mixed["enabled"]), 0, "好坏混合时已启用且完好的知识项不得被误清空")
