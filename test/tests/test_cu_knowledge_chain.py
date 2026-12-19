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
            receipts = native(root, """
              const ts=require("typescript"), cache=new Map();
              let receipt;
              const ports={
                '@kit.PerformanceAnalysisKit':{hiAppEvent:{EventType:{STATISTIC:"chart",BEHAVIOR:"voc"},
                  write:async e=>receipt.reports.push(e)}},
                '../log/Logger':{Logger:{info:(...v)=>receipt.logs.push(v)}}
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
              console.log(JSON.stringify([attempt("ABC1234","masked"),attempt("AB","unsafe"),
                attempt("ABC1234","extra"),attempt("AB","retry"),attempt("ABC1234","normal")]));
            """,str(shared))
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
                             [issues(row,key,calls) for row,key,calls in zip(receipts,
                              ["ABC1234","AB","ABC1234","AB","ABC1234"],[1,1,1,2,1],strict=True)])
