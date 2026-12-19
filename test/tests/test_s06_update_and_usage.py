"""增量更新从实际材料、被评原件和用户意见走到本单实物。"""
import hashlib
import json
import shutil
import tempfile
import unittest
from pathlib import Path

import yaml
from test_knowledge_task import REPO_ROOT,consumer,native
from test_s03_story_and_svg import invoke,DRAFT

STORY = "AR/story.md"


def sha(file):
    return hashlib.sha256(file.read_bytes()).hexdigest()


class Update(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        consumer(self.root)
        self.feature = "AR90006"
        self.home = self.root/"doc/features"/self.feature
        self.story = self.home/STORY
        self.story.parent.mkdir(parents=True)
        self.story.write_text(DRAFT+"\n单日上限 200 元。\n",encoding="utf8")

    def action(self,name,*args,uid="round1",ok=True,data=None):
        flag = ["--data",json.dumps(data,ensure_ascii=False)] if data is not None else []
        return invoke(self.root,"update","--feature",self.feature,"--update-id",uid,"--action",name,*args,*flag,ok=ok)

    def test_material_opinion_and_decision(self):
        files = REPO_ROOT/"test/cases/auto-topup/update-inputs"
        shutil.copytree(files,self.root/"batch")
        got = invoke(self.root,"init",self.feature,"--source-dir","batch")
        ref = next(x["readable_path"] for x in got["items"] if "v2" in x["origin"])
        self.assertIn("300",(self.root/ref).read_text(encoding="utf8"))
        prep = self.action("inputs","--request","按材料核对限额",data={"sources":[ref],
            "opinions":[{"text":"单日改为 300","anchor":"单日上限","kind":"behavior"}]})
        self.assertEqual("acquired",prep["sources"][0]["status"])
        self.assertEqual("original_request",prep["opinions"][0]["route"])
        self.assertEqual(sha(self.story),prep["before"][STORY])
        def files_now():
            return {p:sha(p) for p in self.home.rglob("*") if p.is_file()}
        before = files_now()
        self.assertEqual(prep,self.action("prepare"))
        self.assertEqual(before,files_now())
        decision={"index":0,"outcome":"accepted","reason":"适用限额已确认","authority":ref}
        self.action("feedback",data=decision,ok=False)
        (self.root/"decision.md").write_text("本单确认单日 300 元。",encoding="utf8")
        self.action("feedback",data={**decision,"authority":"decision.md"})
        self.assertTrue(self.action("close",data={},ok=False)["pending"])
        self.story.write_text(self.story.read_text(encoding="utf8").replace("200","300"),encoding="utf8")
        done = self.action("close",data={STORY:{"sha256":sha(self.story)}})
        self.assertEqual("closed",done["status"])
        self.assertEqual(sha(self.story),done["ownedAfter"][STORY])
        self.assertFalse((self.home/"AR/story-src/state.json").exists())

    def test_reviewed_version_is_not_the_working_copy(self):
        self.feature = "ISSUE-206"
        home = self.root/"doc/features"/self.feature
        story = home/STORY
        story.parent.mkdir(parents=True)
        base = self.root/"old.md"
        base.write_text("撤销起立即拒绝开门。",encoding="utf8")
        story.write_text("撤销起车辆即拒绝开门。",encoding="utf8")
        feedback = "car-review-feedback.yaml"
        shutil.copyfile(REPO_ROOT/"test/cases/car-key-sharing/update-inputs"/feedback,self.root/feedback)
        quote = yaml.safe_load((self.root/feedback).read_bytes())[0]["opinion"]
        data={"sources":[feedback],"base":"old.md","opinions":[
            {"text":quote,"anchor":"撤销起","version":sha(base),"kind":"behavior","external":True}]}
        facts=self.action("inputs","--request","核对退回批注",data=data)
        self.assertIn("36",facts["opinions"][0]["text"])
        self.assertTrue(facts["opinions"][0]["conflict"])
        self.action("feedback",data={"index":0,"outcome":"pending","reason":"开门条件冲突"})
        self.action("close",data={STORY:{"sha256":sha(story),"kept":"仍有分歧"}},ok=False)
        self.assertIn("即拒绝",story.read_text(encoding="utf8"))
        facts=self.action("inputs","--request","补充另一份意见",data={**data,"base":"absent.md"},uid="second")
        self.assertIn("缺被评版",facts["opinions"][0]["conflict"])
        self.action("inputs","--request","不得改原件",uid="bad",data={"targets":["AR/figures/../../inbox/a"]},ok=False)
        self.assertFalse((home/"AR/story-src/updates/bad").exists())

    def test_edition_inputs_and_request_boundaries(self):
        data=native(self.root,"""
          const file=path.join(projectRoot,"doc/extensions/devops/base/skills/story/scripts/core/story-doc.mjs");
          import(require("node:url").pathToFileURL(file)).then(({describeEdition,decideStory})=>{
            const edition=(story="稿",png="a",basis="D")=>describeEdition({storyBytes:Buffer.from(story),
              figureAssets:[{id:"f",path:"AR/figures/f.png",bytes:Buffer.from(png)}],
              basisIdentity:{design:basis}}).edition_id;
            const scales=["micro","small","medium","complex"];
            console.log(JSON.stringify({editions:[edition(),edition(),edition("改"),edition("稿","b"),edition("稿","a","E")],
              normal:["AR90006","ISSUE-206"].map(id=>scales.map(scale=>decideStory(id,scale,"unspecified"))),
              local:decideStory("ISSUE-206","micro","local_story"),archive:decideStory("AR-1","small","archive"),
              conflict:decideStory("AR-1","small","exclude"),missing:decideStory("AR-1")}));
          });
        """)
        self.assertEqual(data["editions"][0],data["editions"][1])
        self.assertEqual(4,len(set(data["editions"])))
        self.assertTrue(all(r["should_write"] and not r["escalate_scale"] for r in data["normal"][0]))
        self.assertEqual([False,False,True,True],[r["should_write"] for r in data["normal"][1]])
        self.assertEqual("local_story",data["local"]["stop_at"])
        self.assertEqual("standalone_archive",data["archive"]["route"])
        self.assertEqual("conflict",data["conflict"]["status"])
        self.assertEqual("missing_input",data["missing"]["status"])
