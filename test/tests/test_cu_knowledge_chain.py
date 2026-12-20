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
