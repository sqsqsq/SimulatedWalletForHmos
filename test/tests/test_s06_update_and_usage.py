"""增量更新从实际材料、被评原件和用户意见走到本单实物。"""
import hashlib
import json
import shutil
import re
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
            const scales=["trivial","small","medium","complex"];
            console.log(JSON.stringify({editions:[edition(),edition(),edition("改"),edition("稿","b"),edition("稿","a","E")],
              systems:["ARX17","AR-17","AR17","ARX"].map(id=>[decideStory(id,"small","unspecified"),
                decideStory(id,"trivial","none")]),
              normal:["AR90006","ISSUE-206"].map(id=>scales.map(scale=>decideStory(id,scale,"unspecified"))),
              lowercase_ar:decideStory("area-picker","trivial","unspecified"),
              local:decideStory("ISSUE-206","trivial","local"),
              archive:decideStory("AR-1","small","archive"),
              unknown_local:decideStory("ISSUE-206","unknown","unspecified"),
              invalid_intent:decideStory("AR-1","small","exclude")}));
          });
        """)
        self.assertEqual(data["editions"][0],data["editions"][1])
        self.assertEqual(4,len(set(data["editions"])))
        for normal, none_res in data["systems"]:
            self.assertEqual("success",normal["status"])
            self.assertTrue(normal["required"])
            self.assertTrue(normal["review_required"])
            self.assertEqual("success",none_res["status"])
            self.assertTrue(none_res["required"])
        self.assertTrue(all(r["required"] and r["review_required"] for r in data["normal"][0]))
        self.assertEqual([False,False,True,True],[r["required"] for r in data["normal"][1]])
        self.assertEqual([False,False,True,True],[r["review_required"] for r in data["normal"][1]])
        self.assertFalse(data["lowercase_ar"]["required"])
        self.assertFalse(data["local"]["required"])
        self.assertTrue(data["local"]["review_required"])
        self.assertTrue(data["archive"]["required"])
        self.assertTrue(data["archive"]["review_required"])
        self.assertEqual("waiting",data["unknown_local"]["status"])
        self.assertEqual("scale_unknown",data["unknown_local"]["reason"])
        self.assertEqual("waiting",data["invalid_intent"]["status"])

    def test_restore_media_and_human_paragraph(self):
        from test_figure_view import svg
        def view(mode):
            return invoke(self.root,"view","--feature",self.feature,"--mode",mode)
        view("prepare")
        mirror = next((self.home/"AR/story-src/figures").glob("*.mmd"))
        art = self.home/"AR/figures"/(mirror.stem+".svg")
        art.parent.mkdir(parents=True,exist_ok=True)
        pic = art.parent/"asset.png"
        pic.write_bytes((REPO_ROOT/"test/cases/car-key-sharing/visual-sources/accept-page.png").read_bytes())
        art.write_text(svg('<image href="asset.png"/>'),encoding="utf8")
        view("svg")
        old = [p.read_bytes() for p in [self.story,art,mirror,pic]]
        new = art.parent/"added.png"
        targets = {p.relative_to(self.home).as_posix():p for p in (self.story,mirror,art,pic,new)}
        self.action("inputs","--request","更新图和限额",data={"targets":list(targets)})
        self.story.write_bytes(old[0].replace(b"200",b"300"))
        mirror.write_bytes(old[2].replace(b"LR",b"TD"))
        art.write_bytes(old[1].replace(b"400",b"450"))
        new.write_bytes(old[3])
        pic.write_bytes((REPO_ROOT/"test/cases/car-key-sharing/visual-sources/key-card-detail.png").read_bytes())
        self.action("close",data={r:{"sha256":sha(p)} for r,p in targets.items()})
        self.story.write_bytes(old[0].replace(b"200",b"450"))
        conflict=self.action("restore",ok=False)
        self.assertRegex(conflict["error"]["observed"],r"AR/story\.md .+段落 [1-9]")
        self.assertIn(b"450",self.story.read_bytes())
        self.story.write_bytes(old[0].replace(b"200",b"300"))
        after=art.read_bytes()
        art.write_text(svg(),encoding="utf8")
        self.action("restore",ok=False)
        self.assertIn(b"300",self.story.read_bytes())
        art.write_bytes(after)
        self.story.write_bytes(self.story.read_bytes()+b"\n\n![manual](figures/added.png)\n")
        restored=self.action("restore")
        self.assertIn("AR/figures/added.png",restored["kept"])
        self.assertTrue(self.story.read_bytes().startswith(old[0]))
        self.assertEqual(old[1:],[p.read_bytes() for p in (art,mirror,pic)])
        view("mermaid")
        self.assertIn(b"flowchart LR",self.story.read_bytes())
        self.assertTrue(new.is_file())
        view("svg")
        self.assertIn(art.name,self.story.read_text(encoding="utf8"))
        self.assertIn("manual",self.story.read_text(encoding="utf8"))

    def test_reader_task_is_bound_to_real_images_and_basis(self):
        from test_figure_view import svg
        art = self.home/"AR/figures/chart.svg"
        art.parent.mkdir(parents=True)
        art.write_text(svg('<image href="part.png"/>'),encoding="utf8")
        dep = art.parent/"part.png"
        dep.write_bytes((REPO_ROOT/"test/cases/car-key-sharing/visual-sources/key-card-detail.png").read_bytes())
        self.story.write_bytes(self.story.read_bytes()+b"\n![chart](figures/chart.svg)\n")
        basis = self.home/"request.md"
        basis.write_text("只查本人余额",encoding="utf8")
        def edition_snapshot():
            return native(self.root,"""
              const docUrl=require('node:url').pathToFileURL(path.join(projectRoot,
                'doc/extensions/devops/base/skills/story/scripts/core/story-doc.mjs'));
              const figUrl=require('node:url').pathToFileURL(path.join(projectRoot,
                'doc/extensions/devops/base/skills/story/scripts/core/figures.mjs'));
              (async()=>{
                const {describeEdition}=await import(docUrl);
                const {figureAssets}=await import(figUrl);
                const crypto=require('node:crypto');
                const sha=p=>crypto.createHash('sha256').update(fs.readFileSync(p)).digest('hex');
                const storyBytes=fs.readFileSync(args[1]);
                const figures=figureAssets(args[0],storyBytes.toString('utf8'));
                const contract=path.join(projectRoot,'doc/extensions/devops/base/skills/story/contracts/story-chapters.json');
                const reviewGuide=path.join(projectRoot,'doc/extensions/devops/base/skills/story/phases/story-review.md');
                const parsed=JSON.parse(fs.readFileSync(contract,'utf8'));
                const edition=describeEdition({
                  storyBytes, figureAssets:figures,
                  basisIdentity:{ basis:sha(args[2]), contract:sha(contract), review:sha(reviewGuide) }
                });
                console.log(JSON.stringify({
                  chapters:parsed.chapters.map(({title,guide,boundary,questions})=>({title,guide,boundary,questions})),
                  chapter_dimensions:parsed.verdicts.chapter_dimensions,
                  figures, edition, review_guide_exists:fs.existsSync(reviewGuide)
                }));
              })();
            """,str(self.home),str(self.story),str(basis))
        initial=edition_snapshot()
        self.assertTrue(initial["review_guide_exists"])
        contract=self.root/"doc/extensions/devops/base/skills/story/contracts/story-chapters.json"
        source=json.loads(contract.read_bytes())
        self.assertEqual(10,len(initial["chapters"]))
        self.assertEqual(source["verdicts"]["chapter_dimensions"],initial["chapter_dimensions"])
        previous=initial
        for change in ("whole","chapter","review"):
            if change=="whole":
                source["verdicts"]["chapter_dimensions"][0]+="。换读者身份重新判断。"
                contract.write_text(json.dumps(source,ensure_ascii=False),encoding="utf8")
            elif change=="chapter":
                source["chapters"][1]["boundary"]+="。核对同一词在不同时间的含义。"
                contract.write_text(json.dumps(source,ensure_ascii=False),encoding="utf8")
            else:
                rev=self.root/"doc/extensions/devops/base/skills/story/phases/story-review.md"
                rev.write_text(rev.read_text(encoding="utf8")+"\n补一条审读核对点。\n",encoding="utf8")
            changed=edition_snapshot()
            self.assertNotEqual(previous["edition"]["edition_id"],changed["edition"]["edition_id"])
            previous=changed
        self.assertEqual({sha(dep),sha(art)},{r["sha256"] for r in initial["figures"]})
        dep.write_bytes((REPO_ROOT/"test/cases/car-key-sharing/visual-sources/accept-page.png").read_bytes())
        self.assertNotEqual(previous["edition"]["edition_id"],edition_snapshot()["edition"]["edition_id"])
        dep.unlink()
        with self.assertRaisesRegex(AssertionError,"part.png"):
            edition_snapshot()

    def test_independent_decision_cannot_be_replaced_by_current_work(self):
        incoming=self.root/"feedback.md"
        incoming.write_bytes(b"change to 300")
        data={"sources":["feedback.md"],"base":"submitted.md","opinions":[
            {"kind":"behavior","text":"改为 300","anchor":"单日上限","external":True}]}
        self.action("inputs","--request","核对批注",data=data)
        self.story.write_bytes(self.story.read_bytes().replace(b"200",b"300"))
        def decide(ref,ok):
            return self.action("feedback",data={"index":0,"outcome":"accepted","reason":"按原决定","authority":ref},ok=ok)
        attempted=self.story.relative_to(self.root).as_posix()
        journal=self.home/"AR/story-src/updates/round1/record.json"
        (self.root/"alias.md").hardlink_to(self.story)
        for bad in (attempted,"alias.md","feedback.md",journal.relative_to(self.root).as_posix()):
            with self.subTest(bad=bad):
                before=journal.read_bytes()
                decide(bad,False)
                self.assertEqual(before,journal.read_bytes())
        self.assertTrue(self.action("prepare")["opinions"][0]["pending"])
        proof=self.root/"decision.md"
        proof.write_bytes(incoming.read_bytes())  # 两份独立原件允许采纳同一原话
        decide("decision.md",True)
        changed={STORY:{"sha256":sha(self.story)}}
        proof.write_bytes(b"new revision")
        self.assertTrue(self.action("prepare")["opinions"][0]["pending"])
        self.assertTrue(self.action("close",data=changed,ok=False)["pending"])
        decide("decision.md",True)
        self.assertEqual("closed",self.action("close",data=changed)["status"])
        # 被评版换过字节也不能签自己。没有外来意见的改词仍交原作者。
        submitted=self.root/"submitted.md"
        submitted.write_bytes(self.story.read_bytes())
        self.action("inputs","--request","核实新批注",data=data,uid="second")
        submitted.write_bytes(b"changed base")
        self.action("feedback",uid="second",data={"index":0,"outcome":"accepted","reason":"判定",
                    "authority":"submitted.md"},ok=False)
        plain=self.action("inputs","--request","修订文案",uid="wording",data={"opinions":[
            {"text":"统一措辞","anchor":"单日上限","kind":"wording"}]})
        self.assertEqual("author",plain["opinions"][0]["route"])
        self.action("feedback",uid="wording",data={"index":0,"outcome":"accepted","reason":"措辞调整"})
        self.story.write_bytes(self.story.read_bytes().replace("单日上限".encode(),"每日上限".encode()))
        self.assertEqual("closed",self.action("close",uid="wording",data={STORY:{"sha256":sha(self.story)}})["status"])

    def test_restore_shared_dependency_preserves_both_versions(self):
        from test_figure_view import svg
        folder=self.home/"AR/figures"
        folder.mkdir()
        source=REPO_ROOT/"test/cases/car-key-sharing/visual-sources"
        old,new=[(source/name).read_bytes() for name in ("accept-page.png","key-card-detail.png")]
        shared=folder/"shared.png"
        shared.write_bytes(old)
        (folder/"original.svg").write_text(svg('<image href="shared.png"/>'),encoding="utf8")
        before=self.story.read_bytes()+b"\n\n![original](figures/original.svg)\n"
        self.story.write_bytes(before)
        self.action("inputs","--request","更新说明和示意图",data={"targets":[STORY,"AR/figures/shared.png"]})
        self.story.write_bytes(before.replace(b"200",b"300"))
        shared.write_bytes(new)
        self.action("close",data={STORY:{"sha256":sha(self.story)},"AR/figures/shared.png":{"sha256":sha(shared)}})
        manual=folder/"manual.svg"
        manual.write_text(svg('<image href="nested.svg"/>'),encoding="utf8")
        nested=folder/"nested.svg"
        nested.write_text(svg('<image href="shared.png"/>'),encoding="utf8")
        self.story.write_bytes(self.story.read_bytes()+b"\n\n![manual](figures/manual.svg)\n")
        current={p:p.read_bytes() for p in self.home.rglob("*") if p.is_file()}
        blocked=self.action("restore",ok=False)
        for name in ("shared.png","original.svg","manual.svg"):
            self.assertIn(name,blocked["error"]["observed"])
        self.assertEqual(current,{p:p.read_bytes() for p in self.home.rglob("*") if p.is_file()})
        # 同名不同路径互不争用，正文提到文件名也不指定一份新版。
        (folder/"local").mkdir()
        (folder/"local/shared.png").write_bytes(new)
        nested.write_text(svg('<image href="local/shared.png"/>'),encoding="utf8")
        self.story.write_bytes(self.story.read_bytes()+b"\n\nshared.png\n")
        self.assertEqual("restored",self.action("restore")["status"])
        self.assertEqual(old,shared.read_bytes())
        self.assertEqual(new,(folder/"local/shared.png").read_bytes())
        self.assertTrue(self.story.read_bytes().startswith(before))
        self.assertIn(b"manual.svg",self.story.read_bytes())

        # 旧图不再被引用时，独占该路径的人工图要留下更新后的依赖。
        nested.write_text(svg('<image href="shared.png"/>'),encoding="utf8")
        self.story.write_bytes(before)
        self.action("inputs","--request","只改限额与图片",uid="second",data={"targets":[STORY,"AR/figures/shared.png"]})
        self.story.write_bytes(before.replace(b"200",b"300"))
        shared.write_bytes(new)
        self.action("close",uid="second",data={STORY:{"sha256":sha(self.story)},"AR/figures/shared.png":{"sha256":sha(shared)}})
        self.story.write_bytes(self.story.read_bytes().replace(b"original.svg",b"manual.svg"))
        restored=self.action("restore",uid="second")
        self.assertIn("AR/figures/shared.png",restored["kept"])
        self.assertEqual(new,shared.read_bytes())
        self.assertEqual(before.replace(b"original.svg",b"manual.svg"),self.story.read_bytes())

    def test_installed_update_example_is_actionable(self):
        page=self.root/"doc/extensions/devops/base/skills/story/phases/update.md"
        doc=page.read_text(encoding="utf8")
        inputs,feedback,close=[json.loads(body) for body in re.findall(r"\x60\x60\x60json\n(.*?)\n\x60\x60\x60",doc,re.S)]
        request=re.search(r'--action inputs --request "([^"]+)"',doc)[1]
        self.story.write_text(DRAFT+"\n返回列表\n",encoding="utf8")
        self.action("inputs","--request",request,data=inputs)
        ready=self.action("prepare")
        self.assertEqual("author",ready["opinions"][feedback["index"]]["route"])
        self.action("feedback",data=feedback)
        self.story.write_bytes(self.story.read_bytes().replace("返回列表".encode(),"返回清单".encode()))
        current=self.action("prepare")["current"]
        self.assertEqual(sha(self.story),current[STORY])
        close[STORY]["sha256"]=current[STORY]
        result=self.action("close",data=close)
        self.assertEqual({STORY:current[STORY]},result["ownedAfter"])
        self.assertEqual("closed",result["status"])
        self.assertTrue(result["usage"]["recorded"])
        self.assertFalse((self.home/"AR/story-src/publish.json").exists())
