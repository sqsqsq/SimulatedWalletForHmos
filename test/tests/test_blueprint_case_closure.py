"""真实蓝图可解析与获准施工分开取证。"""
import tempfile
import unittest
from pathlib import Path

from test_knowledge_task import BLUEPRINT, consumer
from end_target import observe_native


class BlueprintClosure(unittest.TestCase):
    def test_unadmitted_and_broken_blueprint_are_not_engineering_closure(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            consumer(root)
            def current():
                return observe_native(root, BLUEPRINT, [], settle=False, feature=BLUEPRINT)["blueprint"]
            draft = current()
            self.assertEqual("ok", draft["status"])
            self.assertFalse(draft["admitted"])
            self.assertTrue(draft["issues"])
            path = root / draft["canonical_path"]
            path.write_text("design_views: [", encoding="utf8")
            broken = current()
            self.assertNotEqual("ok", broken["status"])
            self.assertFalse(broken.get("admitted"))
            path.unlink()
            missing = current()
            self.assertNotEqual("ok", missing["status"])
            self.assertFalse(missing.get("admitted"))
