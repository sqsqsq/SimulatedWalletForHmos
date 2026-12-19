"""从蓝图实际责任对象读取工程契约、验收和跨层引用。"""
import tempfile
import unittest
from pathlib import Path

from test_knowledge_task import BLUEPRINT, consumer, native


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
