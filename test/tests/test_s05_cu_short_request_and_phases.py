"""固定版合并一次施工交接，保留各方法的实际输入。"""
import json
import tempfile
import unittest
from pathlib import Path

from test_knowledge_task import BLUEPRINT, consumer, native


def author_inputs(root):
    return native(root, """
      const author = internal("goal-phase-runtime","prepareWorkUnitExtensions");
      const work = author(projectRoot,['coding','ut','testing'],{frameworkRoot,feature:args[0]});
      const discovery = knowledge.assembleKnowledge({
        projectRoot,frameworkRoot,extensionBundle:bundle,role:"author",subject:"component-design"
      },'design-knowledge');
      const methods = ['coding','ut','testing'].map(phase=>author(projectRoot,[phase],{frameworkRoot,feature:args[0]}));
      const file = path.join(projectRoot,"doc/conventions.md");
      const ctx={projectRoot,frameworkRoot,extensionBundle:bundle,role:"author",subject:"feature",phase:"coding"};
      const normal=knowledge.assembleKnowledge(ctx).entries.find(e=>e.kind==="extension");
      const prior="约定资料 📚\\n".repeat(35);
      fs.writeFileSync(file,prior);
      let pointer;
      try {
        const partial=knowledge.assembleKnowledge({...ctx,inlineBudgetChars:prior.length+normal.content.length-1});
        const slot=partial.entries.find(e=>e.kind==="extension");
        pointer={path:slot.path,inline:slot.content!==undefined,render:knowledge.renderKnowledge(partial),
          consumed:partial.entries.find(e=>e.kind==="conventions").content,source:read(slot.path)};
      } finally {fs.unlinkSync(file);}
      const source = read("doc/requirements/"+args[0]+".md");
      const design = read("doc/features/"+args[0]+"/blueprint/component-blueprint.yaml");
      const history = [];
      let issued;
      utils("work-unit-construction").runWorkUnitConstruction({
       projectRoot,frameworkRoot,feature:args[0],runDir:path.join(projectRoot,"work"),runId:"unit",
       source,design,writeScope:"doc/features/"+args[0]+"/balance-refresh",allowAuthor:true,allowRepair:true,
       requestedTools:["ut","testing"], history:()=>history, emit:ev=>history.push(ev),
       invoke:async (role,prompt,material)=>{issued={role,prompt};return {started:false,ok:false,detail:"end of input"};}
      }).then(out=>console.log(JSON.stringify({work,design:knowledge.renderKnowledge(discovery),methods,pointer,issued:issued||out})));
    """, BLUEPRINT)


def lengths(pages):
    def measure(text):
        return [len(text.encode("utf8")), len(text.encode("utf-16-le")) // 2]
    combined = "\n\n".join(pages["work"]["instructions"])
    return {"design": measure(pages["design"]),
            "single": [measure("\n\n".join(m["instructions"])) for m in pages["methods"]],
            "merged": measure(combined),
            "with_host": measure(pages["issued"]["prompt"] + "\n\n" + combined),
            "pointer": measure(pages["pointer"]["render"])}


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
            pointer = pages["pointer"]
            self.assertTrue(pointer["consumed"])
            self.assertFalse(pointer["inline"])
            self.assertIn(pointer["path"],pointer["render"])
            self.assertEqual((root/pointer["path"]).read_text(encoding="utf8"),pointer["source"])
            self.assertEqual("work-unit-author",pages["issued"]["role"])
            self.assertIn((root/f"doc/requirements/{BLUEPRINT}.md").read_text(encoding="utf8"),pages["issued"]["prompt"])
            paragraphs = []
            for index, row in enumerate(rows):
                body = (root / row["path"]).read_text(encoding="utf8").strip()
                paragraphs.extend(body.split("\n\n"))
                self.assertIn(body,"\n".join(pages["methods"][index]["instructions"]))
            self.assertEqual(len(paragraphs),len(set(paragraphs)))
            for name in ("MaskUtil","WalletHAManager","chartBuilder","vocBuilder","AR90006","ISSUE-206"):
                self.assertNotIn(name,pages["design"]+text)
            # S08：确认工程三种方法保持职责边界，不把写稿、审读、图形工具、平台凭据或结算职责塞给施工作者
            for non_eng in ("story-write.md", "story-review.md", "story-tool.mjs", "archive-story.mjs", "usage --finalize", "--mcp-token"):
                self.assertNotIn(non_eng, text, f"工程方法误混入非工程职责: {non_eng}")
            self.assertIn('knowledge-task.mjs" --project-root "."', "\n".join(pages["methods"][0]["instructions"]))
            self.assertIn("manifest.yaml", "\n".join(pages["methods"][1]["instructions"]))
            self.assertIn("manifest.yaml", "\n".join(pages["methods"][2]["instructions"]))
            print(json.dumps(lengths(pages)))
