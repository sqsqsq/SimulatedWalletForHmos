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
            self.assertIn('knowledge-task.mjs" --project-root "."', text)
            self.assertIn("manifest.yaml", text)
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

            # 2) 用 Maison 3.1 真实内部解析器核 review.defects 后果枚举与降级、UT 五态可观测判定、多 CU 未归属 finding
            probe = native(root, r"""
              const { parseQualityReview } = utils('work-unit-completion');
              const utCaseAt = internal('utils/work-unit-completion', 'utCaseAt');
              const resolveOwn = internal('utils/independent-request-observations', 'resolveIndependentDesignOwnership');

              // review.defects: 合法 consequence(correctness) 保留为阻断 defect；非法 consequence(style) 降级为 suggestion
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

              // UT 五态结构对照：compile-only(无testResult)、仅有测试文件、executed=false、断言失败(failures/0)、当前候选逐例通过(passed_tests/0)
              const utFiveStates = {
                compileOnly: Boolean(utCaseAt({}, '/testResult/passed_tests/0')),
                fileExistsOnly: Boolean(utCaseAt({ testResult: { passed_tests: [], failures: [] } }, '/testResult/passed_tests/0')),
                notExecuted: Boolean(({ executed: false }).executed && utCaseAt({ testResult: { passed_tests: [{ suite: 's', test: 't1' }] } }, '/testResult/passed_tests/0')),
                failedCase: utCaseAt({ testResult: { failures: [{ suite: 's', test: 't_fail' }] } }, '/testResult/failures/0') ?? null,
                passedCase: utCaseAt({ testResult: { passed_tests: [{ suite: 's', test: 't_pass' }] } }, '/testResult/passed_tests/0') ?? null,
              };

              // 多 CU 归属：用真实蓝图地址核实合法指派、伪造 CU、漏指派与单结果 combination 拒收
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
                utFiveStates,
                ownership,
              }));
            """, BLUEPRINT)
            self.assertEqual(1, probe["defectsCount"])
            self.assertEqual("correctness", probe["defectConsequence"])
            self.assertEqual(1, probe["demoted"])
            self.assertEqual(2, probe["suggestionsCount"])
            self.assertFalse(probe["utFiveStates"]["compileOnly"])
            self.assertFalse(probe["utFiveStates"]["fileExistsOnly"])
            self.assertFalse(probe["utFiveStates"]["notExecuted"])
            self.assertEqual(["failures", "s", "t_fail"], probe["utFiveStates"]["failedCase"])
            self.assertEqual(["passed_tests", "s", "t_pass"], probe["utFiveStates"]["passedCase"])
            self.assertEqual({"change_unit_id": "cu-1"}, probe["ownership"][0]["owner"])
            self.assertEqual("unassigned", probe["ownership"][1]["owner"])
            self.assertEqual("unassigned", probe["ownership"][2]["owner"])
