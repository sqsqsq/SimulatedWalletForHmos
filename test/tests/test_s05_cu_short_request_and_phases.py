"""固定版合并一次施工交接，保留各方法的实际输入。"""
import tempfile
import unittest
from pathlib import Path

from test_knowledge_task import BLUEPRINT, consumer, native


def author_inputs(root):
    return native(root, """
      const author = internal("goal-phase-runtime","prepareWorkUnitExtensions");
      const work = author(projectRoot,['coding','ut','testing'],{frameworkRoot,feature:args[0]});
      const design = knowledge.assembleKnowledge({
        projectRoot,frameworkRoot,extensionBundle:bundle,role:"author",subject:"component-design"
      },'design-knowledge');
      console.log(JSON.stringify({work,design:knowledge.renderKnowledge(design)}));
    """, BLUEPRINT)


class WorkUnitInputs(unittest.TestCase):
    def test_all_methods_reach_one_author(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            consumer(root)
            pages = author_inputs(root)
            work = pages["work"]
            text = "\n".join(work["instructions"])
            rows = [row for segment in work["segments"] for row in segment.get("extension_feature_bindings", [])]
            self.assertEqual(["coding","ut","testing"], [r["phase"] for r in rows])
            for row in rows:
                self.assertIn(row["path"], text)
                if row["delivery"] == "inline":
                    self.assertIn((root / row["path"]).read_text(encoding="utf8").strip(), text)
            self.assertIn("devops", pages["design"])
            for retired in ("next-driver", "knowledge-application.mjs", "story-cli next", "spec/post_check"):
                self.assertNotIn(retired, pages["design"] + text)
