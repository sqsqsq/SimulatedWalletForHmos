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

    def candidate(self, uid="round1"):
        return self.home / "AR/story-src/updates" / uid / "candidates/story.md"

    def apply_story(self, content, uid="round1"):
        cand = self.candidate(uid)
        if isinstance(content, bytes):
            cand.write_bytes(content)
        else:
            cand.write_text(content, encoding="utf8")
        return self.action("apply", uid=uid)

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
        self.apply_story(self.story.read_text(encoding="utf8").replace("200","300"))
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
        from test_figure_view import svg, bound_svg
        def view(mode):
            return invoke(self.root,"view","--feature",self.feature,"--mode",mode)
        view("prepare")
        mirror = next((self.home/"AR/story-src/figures").glob("*.mmd"))
        art = self.home/"AR/figures"/(mirror.stem+".svg")
        art.parent.mkdir(parents=True,exist_ok=True)
        pic = art.parent/"asset.png"
        pic.write_bytes((REPO_ROOT/"test/cases/car-key-sharing/visual-sources/accept-page.png").read_bytes())
        art.write_text(bound_svg(mirror, '<image href="asset.png"/>'),encoding="utf8")
        view("svg")
        old = [p.read_bytes() for p in [self.story,art,mirror,pic]]
        new = art.parent/"added.png"
        targets = {p.relative_to(self.home).as_posix():p for p in (self.story,mirror,art,pic,new)}
        self.action("inputs","--request","更新图和限额",data={"targets":list(targets)})
        self.apply_story(old[0].replace(b"200",b"300"))
        mirror.write_bytes(old[2].replace(b"LR",b"TD"))
        art.write_text(bound_svg(mirror, '<image href="asset.png"/>').replace("400","450"),encoding="utf8")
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
        self.candidate().write_bytes(self.story.read_bytes().replace(b"200",b"300"))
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
        self.action("apply")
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
        self.apply_story(self.story.read_bytes().replace("单日上限".encode(),"每日上限".encode()), uid="wording")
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
        self.apply_story(before.replace(b"200",b"300"))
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
        self.apply_story(before.replace(b"200",b"300"), uid="second")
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
        inputs,feedback,close,ext_example=[json.loads(body) for body in re.findall(r"\x60\x60\x60json\n(.*?)\n\x60\x60\x60",doc,re.S)]
        self.assertIn("base", ext_example)
        self.assertTrue(ext_example["opinions"][0]["external"])
        self.assertIn("version", ext_example["opinions"][0])
        self.assertIn("author_candidate", close[STORY])
        self.assertIn("--action apply", doc)
        request=re.search(r'--action inputs --request "([^"]+)"',doc)[1]
        self.story.write_text(DRAFT+"\n返回列表\n",encoding="utf8")
        prep_in=self.action("inputs","--request",request,data=inputs)
        ready=self.action("prepare")
        self.assertEqual("author",ready["opinions"][feedback["index"]]["route"])
        self.action("feedback",data=feedback)
        cand=self.home/prep_in["candidate_path"]
        self.assertTrue(cand.is_file(), "inputs 必须使用前像 B 初始化候选 A")
        cand.write_bytes(cand.read_bytes().replace("返回列表".encode(),"返回清单".encode()))
        ap=self.action("apply")
        self.assertTrue(ap["applied"], ap)
        current=self.action("prepare")["current"]
        self.assertEqual(sha(self.story),current[STORY])
        close[STORY]["base_sha256"]=prep_in["before"][STORY]
        result=self.action("close",data=close)
        self.assertEqual({STORY:sha(cand)},result["ownedAfter"])
        self.assertEqual("closed",result["status"])
        self.assertTrue(result["usage"]["recorded"])
        self.assertFalse((self.home/"AR/story-src/publish.json").exists())

    def test_s12_partial_close_ownership_conflict_deletion_and_idempotent_close(self):
        # 1) 旧输入甲乙：先只交甲，随后人在甲增独有信息，第二次同交甲现场摘要与乙仍须报甲冲突、原像不变、账本不增
        doc_b = self.home/"AR/story-src/doc-refresh.md"
        targets = [STORY, "AR/story-src/doc-refresh.md"]
        self.action("inputs", "--request", "同步甲乙两文件", uid="conflict1", data={"targets": targets})
        self.apply_story(self.story.read_text(encoding="utf8").replace("200", "300"), uid="conflict1")
        sha_a1 = sha(self.story)
        first = self.action("close", uid="conflict1", data={STORY: {"sha256": sha_a1}}, ok=False)
        self.assertEqual("open", first["status"])
        self.assertEqual(sha_a1, first["ownedAfter"][STORY])
        self.assertFalse((self.root/"doc/usage.json").exists())

        # 人在甲追加独有信息，同时交回乙与甲的新摘要
        human_text = self.story.read_text(encoding="utf8") + "\n人工补充的独有约束。\n"
        self.story.write_text(human_text, encoding="utf8")
        sha_a2 = sha(self.story)
        doc_b.parent.mkdir(parents=True, exist_ok=True)
        doc_b.write_text("补充材料正文\n", encoding="utf8")
        sha_b = sha(doc_b)
        second = self.action(
            "close", uid="conflict1",
            data={STORY: {"sha256": sha_a2}, "AR/story-src/doc-refresh.md": {"sha256": sha_b}},
            ok=False,
        )
        self.assertEqual("open", second["status"])
        self.assertTrue(any(STORY in p and "分叉" in p for p in second["pending"]), second["pending"])
        self.assertEqual(sha_a1, second["ownedAfter"][STORY])
        self.assertEqual(sha_b, second["ownedAfter"]["AR/story-src/doc-refresh.md"])
        self.assertEqual(human_text, self.story.read_text(encoding="utf8"))
        self.assertFalse((self.root/"doc/usage.json").exists())

        # 2) 仅补乙且甲未变应正常关闭，关闭后重收幂等不重计
        doc_b.unlink()
        self.story.write_text(DRAFT + "\n单日上限 200 元。\n", encoding="utf8")
        self.action("inputs", "--request", "分步交付甲乙", uid="clean1", data={"targets": targets})
        self.apply_story(DRAFT + "\n单日上限 350 元。\n", uid="clean1")
        sha_clean_a = sha(self.story)
        partial = self.action("close", uid="clean1", data={STORY: {"sha256": sha_clean_a}}, ok=False)
        self.assertEqual("open", partial["status"])
        doc_b.write_text("第二批补件\n", encoding="utf8")
        done = self.action("close", uid="clean1", data={"AR/story-src/doc-refresh.md": {"sha256": sha(doc_b)}})
        self.assertEqual("closed", done["status"])
        self.assertTrue(done["usage"]["recorded"])
        usage_after_first = json.loads((self.root/"doc/usage.json").read_text(encoding="utf8"))
        self.assertEqual(1, len(usage_after_first["requirements"]))
        first_rounds = next(iter(usage_after_first["requirements"].values()))["steps"]["story update"]["rounds"]
        self.assertEqual(1, first_rounds)
        again = self.action("close", uid="clean1", data={})
        self.assertEqual("closed", again["status"])
        usage_after_second = json.loads((self.root/"doc/usage.json").read_text(encoding="utf8"))
        self.assertEqual(1, len(usage_after_second["requirements"]))
        self.assertEqual(1, next(iter(usage_after_second["requirements"].values()))["steps"]["story update"]["rounds"])

        # 3) 已确认删除也有所有权语义：非正文删除后若现场被重新创建，后续 close 不得覆盖旧归属
        obsolete = self.home/"AR/figures/obsolete.png"
        obsolete.parent.mkdir(parents=True, exist_ok=True)
        obsolete.write_bytes(b"old-asset-bytes")
        self.action("inputs", "--request", "退场旧图并改正文", uid="del1",
                    data={"targets": [STORY, "AR/figures/obsolete.png"]})
        obsolete.unlink()
        step1 = self.action("close", uid="del1", data={"AR/figures/obsolete.png": {"sha256": None, "deleted": True}}, ok=False)
        self.assertEqual("open", step1["status"])
        self.assertIn("AR/figures/obsolete.png", step1["ownedAfter"])
        self.assertIsNone(step1["ownedAfter"]["AR/figures/obsolete.png"])
        # 现场又被人重建同名文件
        obsolete.write_bytes(b"human-recreated-bytes")
        self.apply_story(DRAFT + "\n单日上限 400 元。\n", uid="del1")
        step2 = self.action(
            "close", uid="del1",
            data={STORY: {"sha256": sha(self.story)}, "AR/figures/obsolete.png": {"sha256": sha(obsolete)}},
            ok=False,
        )
        self.assertEqual("open", step2["status"])
        self.assertTrue(any("obsolete.png" in p and "分叉" in p for p in step2["pending"]), step2["pending"])
        self.assertIsNone(step2["ownedAfter"]["AR/figures/obsolete.png"])

    def test_s12_restore_skips_fenced_blocks_and_preserves_ordinary_markdown_links(self):
        from test_figure_view import svg
        # 混合换行 + 围栏内包含空行与 # 标题，以及普通 Markdown 链接与未引用删除文件的对照
        fenced_block = (
            "```python\r\n"
            "# 围栏内标题不得被当成 Markdown 章节切分\r\n"
            "\r\n"
            "limit = 200\r\n"
            "```\r\n"
        )
        before_bytes = (DRAFT + "\r\n单日上限 200 元。\r\n\r\n" + fenced_block + "\n尾段说明。\n").encode("utf8")
        self.story.write_bytes(before_bytes)
        fig_dir = self.home/"AR/figures"
        fig_dir.mkdir(parents=True, exist_ok=True)
        detail = fig_dir/"detail.svg"
        unused = fig_dir/"unused.svg"
        part = fig_dir/"part.png"
        part_bytes = (REPO_ROOT/"test/cases/car-key-sharing/visual-sources/key-card-detail.png").read_bytes()
        targets = [STORY, "AR/figures/detail.svg", "AR/figures/unused.svg", "AR/figures/part.png"]
        self.action("inputs", "--request", "更新限额并新增详图与草图", uid="fence1", data={"targets": targets})
        self.apply_story(before_bytes.replace(b"\xe5\x8d\x95\xe6\x97\xa5\xe4\xb8\x8a\xe9\x99\x90 200", b"\xe5\x8d\x95\xe6\x97\xa5\xe4\xb8\x8a\xe9\x99\x90 300"), uid="fence1")
        part.write_bytes(part_bytes)
        detail.write_text(svg('<image href="part.png"/>'), encoding="utf8")
        unused.write_text(svg(), encoding="utf8")
        self.action("close", uid="fence1", data={
            STORY: {"sha256": sha(self.story)},
            "AR/figures/detail.svg": {"sha256": sha(detail)},
            "AR/figures/unused.svg": {"sha256": sha(unused)},
            "AR/figures/part.png": {"sha256": sha(part)},
        })
        # 人在尾段后追加仅通过普通 Markdown 链接（非 ![]）指向 detail.svg 的说明
        self.story.write_bytes(self.story.read_bytes() + "\n\n补充阅读入口：[详图](figures/detail.svg)\n".encode("utf8"))
        restored = self.action("restore", uid="fence1")
        self.assertEqual("restored", restored["status"])
        self.assertIn("AR/figures/detail.svg", restored["kept"])
        self.assertIn("AR/figures/part.png", restored["kept"])
        self.assertTrue(detail.is_file())
        self.assertTrue(part.is_file())
        self.assertFalse(unused.exists())
        final_bytes = self.story.read_bytes()
        self.assertIn(fenced_block.encode("utf8"), final_bytes)
        self.assertIn("单日上限 200 元。".encode("utf8"), final_bytes)
        self.assertIn("[详图](figures/detail.svg)".encode("utf8"), final_bytes)
        self.assertFalse((self.home/"AR/story-src/publish.json").exists())

    def test_rework_r12_external_missing_version_and_editable_views_attachments(self):
        # 1) 外来批注缺 64 位 version 即使锚点相同也必须标冲突并交 original_request
        base = self.root / "reviewed-base.md"
        base.write_text(self.story.read_text(encoding="utf8"), encoding="utf8")
        facts = self.action(
            "inputs", "--request", "核对外来意见", uid="ext-novers",
            data={
                "base": "reviewed-base.md",
                "opinions": [{"text": "改文案", "anchor": "最新余额", "kind": "wording", "external": True}],
            },
        )
        self.assertEqual("original_request", facts["opinions"][0]["route"], facts["opinions"])
        self.assertIn("缺被评版", facts["opinions"][0]["conflict"] or "", facts["opinions"])

        # 2) 顶层存在 base 但行上漏写 external:true 时，仍须强制校验 64 位 version 不得绕过
        facts_no_flag = self.action(
            "inputs", "--request", "漏标外部标志", uid="ext-noflag",
            data={
                "base": "reviewed-base.md",
                "opinions": [{"text": "改文案", "anchor": "最新余额", "kind": "wording"}],
            },
        )
        self.assertEqual("original_request", facts_no_flag["opinions"][0]["route"], facts_no_flag["opinions"])
        self.assertIn("缺被评版", facts_no_flag["opinions"][0]["conflict"] or "", facts_no_flag["opinions"])

        # 3) 仅留前像而尚无本轮已确认写后像时，restore 返回 restore_blocked 保留未知改动且不落账
        self.action("inputs", "--request", "未交回即撤回", uid="unconfirmed-rst", data={"targets": [STORY]})
        unknown_edit = self.story.read_text(encoding="utf8") + "\n外部未确认改动。\n"
        self.story.write_text(unknown_edit, encoding="utf8")
        blocked_rst = self.action("restore", uid="unconfirmed-rst", ok=False)
        self.assertEqual("restore_blocked", blocked_rst["status"], blocked_rst)
        self.assertEqual("no_confirmed_after_snapshot", blocked_rst["reason"], blocked_rst)
        self.assertEqual(unknown_edit, self.story.read_text(encoding="utf8"), "未知改动不得被自动覆盖")
        self.assertFalse((self.root / "doc/usage.json").exists(), "撤回受阻不得落账")

        # 4) AR/story-src/views/** 与 AR/attachments/** 可作为 update 合法编辑目标
        views_targets = [STORY, "AR/story-src/views/flow.png", "AR/attachments/spec.md"]
        ok_targets = self.action(
            "inputs", "--request", "同步图预览与附件", uid="views-att",
            data={"targets": views_targets},
        )
        self.assertEqual(views_targets, ok_targets["targets"])

        # 5) 7.6 / R12: 部分交件（附件有 ownedAfter 而 AR/story.md 发生无归属改动）时 restore 阻断并保留现场，绝不标整轮 restored
        att = self.home / "AR/attachments/part.md"
        att.parent.mkdir(parents=True, exist_ok=True)
        att.write_text("before-part\n", encoding="utf8")
        self.action("inputs", "--request", "部分交件测试", uid="partial-own", data={"targets": [STORY, "AR/attachments/part.md"]})
        att.write_text("after-part\n", encoding="utf8")
        self.story.write_text(self.story.read_text(encoding="utf8") + "\n人工未登记改稿。\n", encoding="utf8")
        # 只提交附件的写后摘要（故意不提交 AR/story.md），close 会把附件记入 ownedAfter 而保持未关闭
        self.action(
            "close", uid="partial-own", ok=False,
            data={"AR/attachments/part.md": {"sha256": sha(att)}},
        )
        partial_rst = self.action("restore", uid="partial-own", ok=False)
        self.assertEqual("restore_blocked", partial_rst["status"], partial_rst)
        self.assertEqual("partial_unowned_changes", partial_rst["reason"], partial_rst)
        self.assertIn("人工未登记改稿", self.story.read_text(encoding="utf8"), "未知人改必须原样保留")
        self.assertEqual("after-part\n", att.read_text(encoding="utf8"), "阻断时不得改写任何文件")

        # 6) 7.6 / R12: 原已引用资产发生未纳入写集的变化，close 必须拦截真实冲突而不能关成可撤回
        ref_svg = self.home / "AR/figures/publish/ref-only.svg"
        ref_svg.parent.mkdir(parents=True, exist_ok=True)
        ref_svg.write_text("<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 10 10'><text>v1</text></svg>\n", encoding="utf8")
        self.story.write_text(self.story.read_text(encoding="utf8") + "\n![参考图](figures/publish/ref-only.svg)\n", encoding="utf8")
        self.action("inputs", "--request", "仅改正文不动图", uid="asset-drift", data={"targets": [STORY]})
        self.apply_story(self.story.read_text(encoding="utf8") + "\n正文小改。\n", uid="asset-drift")
        ref_svg.write_text("<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 10 10'><text>v2-outside-target</text></svg>\n", encoding="utf8")
        drift_close = self.action("close", uid="asset-drift", ok=False, data={STORY: {"sha256": sha(self.story)}})
        self.assertNotEqual("closed", drift_close["status"], drift_close)
        self.assertTrue(any("ref-only.svg" in p for p in drift_close["pending"]), drift_close)

    def test_s06_readonly_status_inventory_no_draft_path_and_concurrent_resume(self):
        """S06：不带 --update-id 只读 status 盘点、无记录零写盘、无稿路径不造空稿不记账、多在途列明差异、系统回流/失败与仅图变对比。"""
        # 1) 首次不带 --update-id 跑只读 status：零写盘、不建 updates 目录、报缺基线且列出收件箱待导入件
        inbox_file = self.home / "inbox" / "patch-note.md"
        inbox_file.parent.mkdir(parents=True, exist_ok=True)
        inbox_file.write_text("# 补料说明\n新增异常提示。\n", encoding="utf8")
        def tree_snap(base):
            return {p.relative_to(base).as_posix(): sha(p) for p in sorted(base.rglob("*")) if p.is_file()}
        snap_before = tree_snap(self.home)

        inv = invoke(self.root, "update", "--feature", self.feature, "--action", "status")
        self.assertEqual(snap_before, tree_snap(self.home), "只读 status 盘点不得写入任何文件")
        self.assertFalse((self.home / "AR/story-src/updates").exists(), "无记录时不得偷偷创建 updates 目录")
        self.assertEqual("draft_inventory", inv["mode"])
        self.assertTrue(inv["has_story"])
        self.assertIsNone(inv["update_id"])
        self.assertEqual([], inv["open_updates"])
        self.assertFalse(inv["comparison"]["has_prior_closed_baseline"])
        self.assertTrue(inv["comparison"]["missing_evidence"])
        self.assertTrue(any(p["path"] == "patch-note.md" for p in inv["comparison"]["pending_inbox"]), inv["comparison"])
        # 具名查询不存在编号仍精确报错
        invoke(self.root, "update", "--feature", self.feature, "--update-id", "absent-id", "--action", "status", ok=False)

        # 2) 未登记当轮确认（裸 import 无 decision）即使省略 --session-ref 也不得直接 inputs；完成盘点确认并导入后再一次 inputs 冻结，单在途给出 resume_point；多在途列差异且不猜单
        (self.home / "inbox" / ".classify.json").write_text(json.dumps({"patch-note.md": "AR"}, ensure_ascii=False), encoding="utf8")
        imp_bare = invoke(self.root, "import", "--feature", self.feature)
        self.assertTrue(imp_bare.get("ok", True), imp_bare)
        self.action("inputs", "--request", "合并补料", uid="u-unconf", data={"targets": [STORY]}, ok=False)
        self.assertFalse((self.home / "AR/story-src/updates/u-unconf").exists())
        s06_conf = "s06-status-sess#c1"
        inv_s06 = invoke(self.root, "import", "--feature", self.feature, "--session-ref", s06_conf,
                         "--data", json.dumps({"operation": "inventory", "mode": "update", "locator": f"local:doc/features/{self.feature}/inbox"}))
        self.assertEqual("inventory", inv_s06["operation"])
        imp = invoke(self.root, "import", "--feature", self.feature, "--session-ref", s06_conf,
                     "--data", json.dumps({"decision": {"basis": "reply", "choice": "added", "quote": "补料已放入收件箱，请导入"}}, ensure_ascii=False))
        self.assertTrue(imp.get("ok", True), imp)
        self.action("inputs", "--request", "合并补料", uid="u1", data={"targets": [STORY]})
        one_open = invoke(self.root, "update", "--feature", self.feature, "--action", "status")
        self.assertEqual("u1", one_open["resume_point"]["update_id"])
        self.assertEqual(1, len(one_open["open_updates"]))
        self.assertEqual([], one_open["comparison"]["pending_inbox"])

        self.action("inputs", "--request", "并发修改术语", uid="u2", data={"targets": [STORY]})
        two_open = invoke(self.root, "update", "--feature", self.feature, "--action", "status")
        self.assertIsNone(two_open["resume_point"])
        self.assertEqual({"u1", "u2"}, {r["update_id"] for r in two_open["open_updates"]})

        # 3) 关闭一轮后仅改引用图，并通过真实目录对接 init --session-ref 产生系统回执（含回流与真实失败项，不预写 fetched.json），核 status 准确区分变化/不变/缺证
        fig = self.home / "AR/figures/flow.svg"
        fig.parent.mkdir(parents=True, exist_ok=True)
        fig.write_text("<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 10 10'><text>v1</text></svg>\n", encoding="utf8")
        self.story.write_text(self.story.read_text(encoding="utf8") + "\n![流程](figures/flow.svg)\n", encoding="utf8")
        self.action("inputs", "--request", "挂图基线", uid="u3", data={"targets": [STORY]})
        self.action("close", uid="u3", data={STORY: {"sha256": sha(self.story), "kept": "建立基线"}})
        # 仅改动引用图，不动正文
        fig.write_text("<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 10 10'><text>v2</text></svg>\n", encoding="utf8")

        # 接入真实 demo 目录对接脚本，通过真实 init --session-ref 生成系统批次回执（含 AR 交付回流与一项真实缺失/失败对照）
        shutil.copytree(REPO_ROOT / "demo/doc/extensions/devops/adapters", self.root / "doc/extensions/devops/adapters", dirs_exist_ok=True)
        sys_dir = self.root / "req-sys-s06"
        shutil.copytree(REPO_ROOT / "test/requirement-system", sys_dir)
        # 包装真实 story.js，在原真实返回基础上追加一项真实对端失败状态，验证不靠手写 fetched.json
        story_js = self.root / "doc/extensions/devops/adapters/scripts/story.js"
        real_js = story_js.with_name("story-real.js")
        story_js.rename(real_js)
        story_js.write_text(
            "const { spawnSync } = require('node:child_process');\n"
            "const path = require('node:path');\n"
            "const r = spawnSync(process.execPath, [path.join(__dirname, 'story-real.js'), ...process.argv.slice(2)], { encoding: 'utf8' });\n"
            "if (process.argv[2] === 'fetch' && r.stdout && r.stdout.trim().startsWith('{')) {\n"
            "  const d = JSON.parse(r.stdout);\n"
            "  d.delivery_return = true;\n"
            "  d.items = [...(d.items || []), { name: 'review-return.md', status: 'failed', note: '远端接口超时' }];\n"
            "  process.stdout.write(JSON.stringify(d));\n"
            "  process.exit(0);\n"
            "}\n"
            "process.stdout.write(r.stdout || ''); process.stderr.write(r.stderr || ''); process.exit(r.status ?? 1);\n",
            encoding="utf8",
        )
        import os, subprocess
        s06_sess = "s06-update-session#u1"
        env = {**os.environ, "STORY_REQUIREMENT_SYSTEM_DIR": str(sys_dir)}
        p_init = subprocess.run(
            ["node", "doc/extensions/devops/base/skills/story/scripts/core/story-cli.mjs", "init", self.feature, "--session-ref", s06_sess, "--json"],
            cwd=self.root, env=env, capture_output=True, text=True, encoding="utf8",
        )
        init_out = json.loads(p_init.stdout)
        receipt_rel = init_out["batch_receipt_path"]
        self.assertTrue(receipt_rel, init_out)
        self.assertFalse((self.home / "AR/story-src/fetched.json").exists(), "真实目录对接不得依赖旧 fetched.json")

        after_fig = invoke(self.root, "update", "--feature", self.feature, "--action", "status", "--session-ref", s06_sess)
        self.assertTrue(after_fig["comparison"]["has_prior_closed_baseline"])
        self.assertTrue(any(c["kind"] == "figure" and c["path"] == "AR/figures/flow.svg" for c in after_fig["comparison"]["changed"]), after_fig["comparison"])
        self.assertTrue(any(u["kind"] == "story" for u in after_fig["comparison"]["unchanged"]), after_fig["comparison"])
        self.assertTrue(after_fig["comparison"]["system_fetch"]["delivery_return"])
        self.assertEqual(1, len(after_fig["comparison"]["system_fetch"]["failed"]))
        self.assertTrue(any("系统件取得失败" in m for m in after_fig["comparison"]["missing_evidence"]))
        self.assertTrue(any(c["kind"] == "delivery_return" for c in after_fig["comparison"]["changed"]), after_fig["comparison"])

        # 4) 无稿路径：仅有收件箱材料、没有 AR/story.md —— 只读 status 成功，零写盘、不造空稿、不分配编号、不写 usage.json
        usage_before = (self.root / "doc/usage.json").read_bytes() if (self.root / "doc/usage.json").exists() else None
        nodraft = self.root / "doc/features/NODRAFT-1"
        (nodraft / "inbox").mkdir(parents=True, exist_ok=True)
        (nodraft / "inbox/spec.md").write_text("仅有前期材料，尚无 Story。\n", encoding="utf8")
        nd_snap = tree_snap(nodraft)
        nd_res = invoke(self.root, "update", "--feature", "NODRAFT-1", "--action", "status")
        self.assertEqual("no_draft_inventory", nd_res["mode"])
        self.assertFalse(nd_res["has_story"])
        self.assertIsNone(nd_res["update_id"])
        self.assertTrue(any(p["path"] == "spec.md" for p in nd_res["comparison"]["pending_inbox"]))
        self.assertEqual(nd_snap, tree_snap(nodraft), "无稿盘点不得创建空稿或任何目录")
        self.assertFalse((nodraft / STORY).exists())
        self.assertEqual(usage_before, (self.root / "doc/usage.json").read_bytes() if (self.root / "doc/usage.json").exists() else None)
        # 无稿直接 inputs 必须报错，绝不造空稿开轮
        nd_bad = invoke(self.root, "update", "--feature", "NODRAFT-1", "--update-id", "nd1", "--action", "inputs",
                        "--request", "尝试无稿开轮", "--data", json.dumps({"targets": [STORY]}), ok=False)
        self.assertIn("当前稿缺失", nd_bad["error"]["observed"])
        self.assertFalse((nodraft / STORY).exists())

    def test_s06_retained_decision_binding_four_way_and_accepted_preserved(self):
        """S06：retained/equivalent 绑定被评版与唯一段落；四路对照（原貌/异段人改/同段改动/锚点消失与歧义）与 accepted 采纳保留。"""
        base_text = DRAFT + "\n单日上限 200 元。\n\n## 补充说明\n原段落说明。\n"
        self.story.write_text(base_text, encoding="utf8")

        # 对照 1：原貌 -> retained 有效，带 kept 可正常关闭，不认领 ownedAfter
        self.action("inputs", "--request", "核对限额意见-原貌", uid="ret-same",
                    data={"opinions": [{"text": "确认是否调整限额", "anchor": "单日上限", "kind": "wording"}]})
        self.action("feedback", uid="ret-same", data={"index": 0, "outcome": "retained", "reason": "按现行规则维持 200 元"})
        p_same = self.action("prepare", uid="ret-same")
        self.assertFalse(p_same["opinions"][0]["pending"])
        c_same = self.action("close", uid="ret-same", data={STORY: {"sha256": sha(self.story), "kept": "维持原判未改稿"}})
        self.assertEqual("closed", c_same["status"])
        self.assertEqual({}, c_same["ownedAfter"])
        self.assertEqual("no_draft_edit_retained", c_same["review_checks"]["outcome_category"])

        # 对照 2：异段人改 -> 保留决定仍有效不必再问；无 kept 拒认领人改；带 kept 关闭后保护人改且 restore 绝不抹除
        self.action("inputs", "--request", "核对限额意见-异段人改", uid="ret-other",
                    data={"opinions": [{"text": "确认是否调整限额", "anchor": "单日上限", "kind": "wording"}]})
        self.action("feedback", uid="ret-other", data={"index": 0, "outcome": "retained", "reason": "维持 200 元"})
        human_edited = base_text + "\n人工异段补充：节假日顺延处理。\n"
        self.story.write_text(human_edited, encoding="utf8")
        p_other = self.action("prepare", uid="ret-other")
        self.assertFalse(p_other["opinions"][0]["pending"], f"异段人改不应使原段 retained 失效: {p_other}")
        # 仅传现件 sha256 不带 kept -> 不能把异段人改认领为本轮写后归属
        claim_denied = self.action("close", uid="ret-other", ok=False, data={STORY: {"sha256": sha(self.story)}})
        self.assertEqual("open", claim_denied["status"])
        self.assertEqual({}, claim_denied["ownedAfter"])
        # 带 kept 说明保留原段 -> 正常关闭且不认领 ownedAfter，保留异段人改；restore 阻断绝不清人改
        c_other = self.action("close", uid="ret-other", data={STORY: {"sha256": sha(self.story), "kept": "维持原段，保留异段人改"}})
        self.assertEqual("closed", c_other["status"])
        self.assertEqual({}, c_other["ownedAfter"])
        self.assertIn(STORY, c_other["preservedExternal"])
        rst_other = self.action("restore", uid="ret-other", ok=False)
        self.assertEqual("restore_blocked", rst_other["status"])
        self.assertEqual(human_edited, self.story.read_text(encoding="utf8"))

        # 对照 3：同段改动 -> 原 retained 立即失效，不能因旧 decision.conflict 为空而关闭
        self.story.write_text(base_text, encoding="utf8")
        self.action("inputs", "--request", "核对限额意见-同段改", uid="ret-samepara",
                    data={"opinions": [{"text": "确认是否调整限额", "anchor": "单日上限", "kind": "wording"}]})
        self.action("feedback", uid="ret-samepara", data={"index": 0, "outcome": "retained", "reason": "维持 200 元"})
        self.story.write_text(base_text.replace("单日上限 200 元。", "单日上限 200 元（按自然日计）。"), encoding="utf8")
        p_para = self.action("prepare", uid="ret-samepara")
        self.assertTrue(p_para["opinions"][0]["pending"], "同段改写后旧 retained 必须失效")
        self.assertIn("同段", p_para["opinions"][0]["conflict"])
        c_para = self.action("close", uid="ret-samepara", ok=False, data={STORY: {"sha256": sha(self.story), "kept": "误用旧决定"}})
        self.assertEqual("open", c_para["status"])

        # 对照 4：锚点消失 与 锚点重复歧义 -> 原 equivalent/retained 立即失效
        self.story.write_text(base_text, encoding="utf8")
        self.action("inputs", "--request", "核对限额意见-锚点消失", uid="ret-gone",
                    data={"opinions": [{"text": "确认等价表述", "anchor": "单日上限", "kind": "wording"}]})
        self.action("feedback", uid="ret-gone", data={"index": 0, "outcome": "equivalent", "reason": "现有表达等价"})
        self.story.write_text(base_text.replace("单日上限 200 元。", "限额已移至配置中心。"), encoding="utf8")
        p_gone = self.action("prepare", uid="ret-gone")
        self.assertTrue(p_gone["opinions"][0]["pending"], "锚点消失后旧 equivalent 必须失效")
        self.assertIn("消失", p_gone["opinions"][0]["conflict"])
        # 锚点重复出现导致歧义同样失效
        self.story.write_text(base_text + "\n单日上限另见说明。\n", encoding="utf8")
        p_dup = self.action("prepare", uid="ret-gone")
        self.assertTrue(p_dup["opinions"][0]["pending"], "锚点定位不再唯一时必须失效")
        self.assertIn("不再唯一", p_dup["opinions"][0]["conflict"])

        # 对照 5：accepted 正常改写同段不误判失效，可正常闭环且明确标记本地关闭不等于平台签收
        self.story.write_text(base_text, encoding="utf8")
        self.action("inputs", "--request", "采纳改词", uid="acc-ok",
                    data={"opinions": [{"text": "单日上限改为每日上限", "anchor": "单日上限", "kind": "wording"}]})
        self.action("feedback", uid="acc-ok", data={"index": 0, "outcome": "accepted", "reason": "统一措辞"})
        self.apply_story(base_text.replace("单日上限 200 元。", "每日上限 200 元。"), uid="acc-ok")
        p_acc = self.action("prepare", uid="acc-ok")
        self.assertFalse(p_acc["opinions"][0]["pending"], "获准 accepted 改写同段不应误判失效")
        c_acc = self.action("close", uid="acc-ok", data={STORY: {"sha256": sha(self.story)}})
        self.assertEqual("closed", c_acc["status"])
        self.assertEqual(sha(self.story), c_acc["ownedAfter"][STORY])
        self.assertTrue(c_acc["review_checks"]["local_closed_not_platform_accepted"])

    def test_s06_r02_same_second_material_swap_figure_ref_stability_and_restored_baseline_skip(self):
        """R02：同秒换件按摘要/版本检出、新增/取消图引用不跨轮重报、已撤回记录不充当关闭基线。"""
        inbox = self.home / "inbox"
        inbox.mkdir(parents=True, exist_ok=True)
        (inbox / "note.md").write_text("# 补料 v1\n原口径。\n", encoding="utf8")
        (inbox / ".classify.json").write_text(json.dumps({"note.md": "AR"}), encoding="utf8")
        r02_sess = "s06-r02-sess#r1"
        invoke(self.root, "import", "--feature", self.feature, "--session-ref", r02_sess,
               "--data", json.dumps({"operation": "inventory", "mode": "update", "locator": f"local:doc/features/{self.feature}/inbox"}))
        invoke(self.root, "import", "--feature", self.feature, "--session-ref", r02_sess,
               "--data", json.dumps({"decision": {"basis": "reply", "choice": "added", "quote": "材料已放入收件箱，请导入"}}, ensure_ascii=False))

        fig1 = self.home / "AR/figures/f1.svg"
        fig2 = self.home / "AR/figures/f2.svg"
        fig1.parent.mkdir(parents=True, exist_ok=True)
        fig1.write_text("<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 10 10'><text>f1</text></svg>\n", encoding="utf8")
        fig2.write_text("<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 10 10'><text>f2</text></svg>\n", encoding="utf8")
        self.story.write_text(DRAFT + "\n![图一](figures/f1.svg)\n", encoding="utf8")

        # 轮 1：仅在正文新增对既有图 f2.svg 的引用并关闭（不修改 f2 文件本身）
        self.action("inputs", "--request", "增加已有图引用", uid="r-fig1", data={"targets": [STORY]})
        self.apply_story(DRAFT + "\n![图一](figures/f1.svg)\n![图二](figures/f2.svg)\n", uid="r-fig1")
        c1 = self.action("close", uid="r-fig1", data={STORY: {"sha256": sha(self.story)}})
        self.assertEqual("closed", c1["status"])

        # 下轮只读 status：f1 与 f2 均记录在 closed_figures 中，绝不重报新增图
        st_clean = invoke(self.root, "update", "--feature", self.feature, "--action", "status")
        self.assertFalse(any(c["kind"] == "figure" for c in st_clean["comparison"]["changed"]), st_clean["comparison"])
        self.assertEqual(2, sum(1 for u in st_clean["comparison"]["unchanged"] if u["kind"] == "figure"))

        # 轮 2：取消对 f1.svg 的引用（但不删除磁盘文件），关闭后再查 status 不重报移除
        self.action("inputs", "--request", "取消旧图引用", uid="r-fig2", data={"targets": [STORY]})
        self.apply_story(DRAFT + "\n![图二](figures/f2.svg)\n", uid="r-fig2")
        c2 = self.action("close", uid="r-fig2", data={STORY: {"sha256": sha(self.story)}})
        self.assertEqual("closed", c2["status"])
        self.assertTrue(fig1.is_file())
        st_after_unrefs = invoke(self.root, "update", "--feature", self.feature, "--action", "status")
        self.assertFalse(any(c["kind"] == "figure" for c in st_after_unrefs["comparison"]["changed"]), st_after_unrefs["comparison"])

        # 同秒换件并导入：即使与 closed_at 在同一秒内，材料快照对比仍按 source_sha256 / version 精确检出变化
        (inbox / "note.md").write_text("# 补料 v2\n同秒换版新口径。\n", encoding="utf8")
        invoke(self.root, "import", "--feature", self.feature)
        st_swap = invoke(self.root, "update", "--feature", self.feature, "--action", "status")
        self.assertTrue(any(c["kind"] == "material" and c["path"] == "note.md" for c in st_swap["comparison"]["changed"]), st_swap["comparison"])

        # 轮 3 关闭后撤回 -> 下一轮 status 基线回退到 r-fig2（跳过已 restored 的 r-fig3）
        self.action("inputs", "--request", "临时改词随后撤回", uid="r-fig3", data={"targets": [STORY]})
        self.apply_story(self.story.read_text(encoding="utf8") + "\n临时句。\n", uid="r-fig3")
        self.action("close", uid="r-fig3", data={STORY: {"sha256": sha(self.story)}})
        self.action("restore", uid="r-fig3")
        st_after_restore = invoke(self.root, "update", "--feature", self.feature, "--action", "status")
        self.assertEqual("r-fig2", st_after_restore["comparison"]["baseline"]["update_id"])

    def test_s06_r03_r04_r05_three_way_ownership_author_candidate_renumber_and_behavior_recheck(self):
        """R03/R04/R05：甲采纳且乙人改（就地合成 + 独立候选）、prepare --renumber、三方逆向撤回逐字节保乙撤甲、同段冲突与非采纳 behavior 不误标工程重验。"""
        base_text = (
            DRAFT
            + "\n### 10.1 限额规则\n单日上限 200 元。\n"
            + "\n### 10.2 服务时间\n营业时间 09:00-18:00。\n"
        )
        self.story.write_text(base_text, encoding="utf8")

        # 1) S06 返修3 核心反例（会审 B）：用户只要求改甲段、无 opinions，同时乙段发生并发人改
        #    a) 仅凭现场摘要直接 close 必须拒收（绝不认领 ownedAfter）
        #    b) 在 inputs 初始化的候选 A 中只改甲段 -> 同轮重入 inputs 不覆盖已改候选 -> --action apply 无冲突合入并保留乙段人改
        #    c) 重复 --action apply 幂等不重写 -> close 仅将 A 记入 ownedAfter（不等于 L），随后再有丙段人改 -> restore 只撤甲段、逐字节保乙段与丙段
        p_no_op = self.action("inputs", "--request", "将单日上限改为 300 元", uid="r-apply-no-op", data={"targets": [STORY]})
        cand_no_op = self.home / p_no_op["candidate_path"]
        self.assertEqual(base_text, cand_no_op.read_text(encoding="utf8"), "inputs 须由前像 B 初始化候选 A")
        # 现场发生并发乙段人改
        human_live = base_text.replace("营业时间 09:00-18:00。", "营业时间 08:30-20:00。")
        self.story.write_text(human_live, encoding="utf8")
        # 无候选/无 apply 仅传现场 sha256 -> 严禁认领 ownedAfter
        bare_denied = self.action("close", uid="r-apply-no-op", ok=False, data={STORY: {"sha256": sha(self.story)}})
        self.assertEqual("open", bare_denied["status"])
        self.assertEqual({}, bare_denied["ownedAfter"], "仅凭现场摘要绝不能取得正文写后归属")
        self.assertTrue(any("候选" in p or "apply" in p for p in bare_denied["pending"]), bare_denied["pending"])

        # 作者只改候选 A 的甲段；重入 inputs 不覆盖已编辑候选 A
        cand_edited = base_text.replace("单日上限 200 元。", "单日上限 300 元。")
        cand_no_op.write_text(cand_edited, encoding="utf8")
        self.action("inputs", "--request", "将单日上限改为 300 元", uid="r-apply-no-op", data={"targets": [STORY]})
        self.assertEqual(cand_edited, cand_no_op.read_text(encoding="utf8"), "同轮重入 inputs 不得覆盖已编辑候选 A")

        # 显式 apply 合入现场 L（保乙段人改）+ 重复 apply 幂等不重写
        ap1 = self.action("apply", uid="r-apply-no-op")
        self.assertTrue(ap1["ok"] and ap1["applied"] and ap1["preserved_human_edits"], ap1)
        merged_after_apply = self.story.read_text(encoding="utf8")
        self.assertIn("单日上限 300 元。", merged_after_apply)
        self.assertIn("营业时间 08:30-20:00。", merged_after_apply)
        self.assertEqual(cand_edited, cand_no_op.read_text(encoding="utf8"), "apply 绝不得把现场 L 回写覆盖候选 A")
        ap2 = self.action("apply", uid="r-apply-no-op")
        self.assertTrue(ap2["ok"] and ap2["already_applied"] and not ap2["applied"], ap2)
        self.assertEqual(merged_after_apply, self.story.read_text(encoding="utf8"))

        # close 仅将 A 记入 ownedAfter，preservedExternal 保留乙段人改
        c_ap = self.action("close", uid="r-apply-no-op", data={})
        self.assertEqual("closed", c_ap["status"], c_ap)
        self.assertEqual(sha(cand_no_op), c_ap["ownedAfter"][STORY])
        self.assertNotEqual(sha(self.story), c_ap["ownedAfter"][STORY])
        self.assertEqual("merged_with_human_edits", c_ap["preservedExternal"][STORY]["mode"])

        # 关闭后再次追加丙段人改 -> restore 只逆转甲段（300 -> 200），逐字节保留乙段和丙段人改
        self.story.write_text(merged_after_apply + "\n人工补充：节假日顺延。\n", encoding="utf8")
        rst_ap = self.action("restore", uid="r-apply-no-op")
        self.assertEqual("restored", rst_ap["status"], rst_ap)
        after_rst = self.story.read_text(encoding="utf8")
        self.assertIn("单日上限 200 元。", after_rst, "甲段作者修改必须逆转回 B")
        self.assertIn("营业时间 08:30-20:00。", after_rst, "乙段人改必须逐字节保留")
        self.assertIn("人工补充：节假日顺延。", after_rst, "关闭后新增的丙段人改必须逐字节保留")

        # 1b) apply 同段冲突：零冲突标记落盘，现场逐字节不变；另验仅补图（正文 kept）不授予正文 ownedAfter
        self.story.write_text(base_text, encoding="utf8")
        self.action("inputs", "--request", "同段冲突测试", uid="r-apply-conf", data={"targets": [STORY]})
        self.candidate("r-apply-conf").write_text(base_text.replace("单日上限 200 元。", "单日上限 300 元。"), encoding="utf8")
        live_conflict = base_text.replace("单日上限 200 元。", "单日上限 500 元（人改）。")
        self.story.write_text(live_conflict, encoding="utf8")
        ap_conf = self.action("apply", uid="r-apply-conf", ok=False)
        self.assertEqual("apply_blocked", ap_conf["status"], ap_conf)
        self.assertEqual("merge_conflict", ap_conf["reason"], ap_conf)
        self.assertEqual(live_conflict, self.story.read_text(encoding="utf8"), "冲突时严禁向现场落入冲突标记")
        self.assertNotIn("<<<<<<<", self.story.read_text(encoding="utf8"))

        # 只补图（正文 kept）
        self.story.write_text(base_text, encoding="utf8")
        only_fig = self.home / "AR/figures/only-new.svg"
        only_fig.parent.mkdir(parents=True, exist_ok=True)
        self.action("inputs", "--request", "只补图不改正文", uid="r-fig-only", data={"targets": [STORY, "AR/figures/only-new.svg"]})
        only_fig.write_text("<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 10 10'/>\n", encoding="utf8")
        c_fig = self.action("close", uid="r-fig-only", data={STORY: {"sha256": sha(self.story), "kept": "本轮只补图"}, "AR/figures/only-new.svg": {"sha256": sha(only_fig)}})
        self.assertEqual("closed", c_fig["status"], c_fig)
        self.assertNotIn(STORY, c_fig["ownedAfter"])
        self.assertEqual(sha(only_fig), c_fig["ownedAfter"]["AR/figures/only-new.svg"])

        # 1c) update-comparison 返修3：旧记录缺 closed_figures 且关闭正文 != 写前正文 -> missing_evidence；相同摘要二次系统 delivery_return 进 unchanged
        ret_dir = self.home / "AR/story-src/system/batch-r3"
        ret_dir.mkdir(parents=True, exist_ok=True)
        ret_file = ret_dir / "AR-design.md"
        ret_file.write_text("# 回流审阅稿\n无新改动。\n", encoding="utf8")
        ret_sha = sha(ret_file)
        ret_receipt = ret_dir / ".batch-receipt.json"
        ret_receipt.write_text(json.dumps({
            "schema": 1, "feature": self.feature, "session_ref": "sess-r3#u1",
            "mode": "system", "delivery_return": True,
            "items": [{
                "role": "AR", "ticket": self.feature, "name": "AR-design.md", "status": "fetched",
                "original_path": f"doc/features/{self.feature}/AR/story-src/system/batch-r3/AR-design.md",
                "original_sha256": ret_sha,
            }],
            "missing": [],
        }), encoding="utf8")
        legacy_dir = self.home / "AR/story-src/updates/zz-legacy"
        legacy_dir.mkdir(parents=True, exist_ok=True)
        (legacy_dir / "record.json").write_text(json.dumps({
            "feature": self.feature, "update_id": "zz-legacy", "status": "closed",
            "closed_at": "2099-01-01T00:00:00Z", "input": {"request": "旧记录", "targets": [STORY], "sources": [], "opinions": [], "base": None},
            "before": {STORY: {"sha256": "0" * 64, "bytes": ""}},
            "ownedAfter": {STORY: {"sha256": sha(self.story), "bytes": ""}},
            "originalAssets": [], "closed_story_sha256": sha(self.story),
            "closed_materials": {"digest": "d", "items": [
                {"id": f"system:AR:{self.feature}", "key": "AR-design.md", "kind": "system", "version": 1, "usage": "delivery_return", "source_sha256": ret_sha, "reading_sha256": ret_sha},
            ]},
        }), encoding="utf8")
        st_leg = invoke(self.root, "update", "--feature", self.feature, "--action", "status",
                        "--session-ref", "sess-r3#u1",
                        "--receipt", f"doc/features/{self.feature}/AR/story-src/system/batch-r3/.batch-receipt.json")
        self.assertTrue(any("closed_figures" in m for m in st_leg["comparison"]["missing_evidence"]), st_leg["comparison"])
        self.assertTrue(any(x.get("kind") == "delivery_return" and x.get("sha256") == ret_sha for x in st_leg["comparison"]["unchanged"]), st_leg["comparison"])
        self.assertFalse(any(x.get("kind") == "delivery_return" for x in st_leg["comparison"]["changed"]), st_leg["comparison"])
        shutil.rmtree(legacy_dir)
        shutil.rmtree(ret_dir)

        # 1d) 合并工具不可用（空 PATH）-> 返回 merge_tool_failed 且零写盘；已签受管稿被 apply 拒绝
        import os, subprocess
        self.story.write_text(base_text, encoding="utf8")
        self.action("inputs", "--request", "无git工具测试", uid="r-nogit", data={"targets": [STORY]})
        self.candidate("r-nogit").write_text(base_text.replace("单日上限 200 元。", "单日上限 250 元。"), encoding="utf8")
        p_nogit = subprocess.run(
            [shutil.which("node"), "doc/extensions/devops/base/skills/story/scripts/core/story-cli.mjs",
             "update", "--feature", self.feature, "--update-id", "r-nogit", "--action", "apply", "--json"],
            cwd=self.root, env={**os.environ, "PATH": ""}, capture_output=True, text=True, encoding="utf8",
        )
        self.assertNotEqual(0, p_nogit.returncode, p_nogit.stdout + p_nogit.stderr)
        nogit_out = json.loads(p_nogit.stdout)
        self.assertEqual("merge_tool_failed", nogit_out.get("reason"), nogit_out)
        self.assertEqual(base_text, self.story.read_text(encoding="utf8"))

        # 已签受管稿禁止独立 apply（经真实 Maison deliverDesignPublication 签发受管草稿）
        host_mf = self.root / "doc/extensions/manifest.yaml"
        host_mf_orig = host_mf.read_bytes()
        mf_doc = yaml.safe_load(host_mf_orig.decode("utf8"))
        for ext_item in mf_doc.get("extensions") or []:
            if ext_item.get("id") == "devops":
                ext_item.setdefault("bindings", {})["story-policy"] = True
        host_mf.write_text(yaml.safe_dump(mf_doc, allow_unicode=True, sort_keys=False), encoding="utf8")
        sess_home = self.root / "tmp-s06-host"
        sess_file = sess_home / "projects" / "offline.jsonl"
        sess_file.parent.mkdir(parents=True, exist_ok=True)
        sess_file.write_text(json.dumps({
            "type": "user", "uuid": "u1", "sessionId": "offline", "cwd": str(self.root),
            "timestamp": "2026-12-01T12:00:00Z",
            "message": {"role": "user", "content": f"按特别简单流程处理 {self.feature}，只需本地交付业务 Story，不要归档。"},
        }, ensure_ascii=False) + "\n", encoding="utf8")
        mgd_info = native(self.root, r"""
          process.env.CLAUDE_CONFIG_DIR = args[3];
          const autoReq = utils('automatic-request');
          const pub = utils('design-publication');
          const wb = utils('phase-write-boundary');
          const feat = args[0], storyText = args[1], sessRef = args[2];
          (async () => {
            const prep = await autoReq.prepareDesignRequestWithSource({
              projectRoot, frameworkRoot, blueprintId: feat,
              sessionRef: sessRef,
              fixedScale: 'trivial',
              designTarget: `doc/features/${feat}/AR`,
              designIntent: { user_id: 'u1', publication: 'local' },
            });
            const rf = path.relative(projectRoot, prep.requestFile).replace(/\\/g, '/');
            const runtimeDir = path.join(projectRoot, 'tmp-s06-rt');
            fs.mkdirSync(runtimeDir, { recursive: true });
            const makeInv = (role, output, guard) => {
              const id = `inv-${role}`;
              const rdir = path.join(runtimeDir, 'phases', role, id);
              fs.mkdirSync(rdir, { recursive: true });
              const rep = path.join(rdir, 'report.md');
              fs.writeFileSync(rep, output, 'utf8');
              return {
                ok: true, started: true, output, invokeId: id, providerSessionId: `sess-${role}`,
                reportRef: path.relative(projectRoot, rep).split(path.sep).join('/'),
                preSnapshot: guard.pre,
                postSnapshot: wb.capturePhaseInvocationSnapshot(guard.resolution, guard.options),
              };
            };
            let docRel = null;
            const author = async (_instr, guard) => {
              docRel = guard.storyScope.document;
              fs.writeFileSync(path.resolve(projectRoot, docRel), storyText, 'utf8');
              return makeInv('design-publication-author', JSON.stringify({
                status: 'ready', document: docRel, resources: [], editor_sources: [], view_paths: [],
              }), guard);
            };
            const verifier = async (_instr, guard) => makeInv('design-publication-verifier', JSON.stringify({
              status: 'ready', findings: [],
              observations: [{ subject: docRel + '#mermaid-1', basis: 'source', evidence: [docRel + '#mermaid-1'], finding: '核对内联 Mermaid 源与正文一致；无显示要求，未实看渲染画面。' }],
            }), guard);
            const res = await pub.deliverDesignPublication(
              { projectRoot, frameworkRoot, blueprintId: feat, requestFile: rf },
              'direct', author, runtimeDir, verifier,
            );
            console.log(JSON.stringify({ request_file: rf, status: res.status, reason: res.reason ?? null }));
          })();
        """, self.feature, base_text, f"{sess_file}#u1", str(sess_home))
        self.assertEqual("local", mgd_info["status"], mgd_info)
        mgd_env = {**os.environ, "CLAUDE_CONFIG_DIR": str(sess_home)}
        p_mgd_in = subprocess.run(
            [shutil.which("node"), "doc/extensions/devops/base/skills/story/scripts/core/story-cli.mjs",
             "update", "--feature", self.feature, "--request-file", mgd_info["request_file"],
             "--update-id", "r-mgd", "--action", "inputs", "--request", "尝试独立改写受管稿",
             "--data", json.dumps({"targets": [STORY]}), "--json"],
            cwd=self.root, env=mgd_env, capture_output=True, text=True, encoding="utf8",
        )
        self.assertEqual(0, p_mgd_in.returncode, p_mgd_in.stdout + p_mgd_in.stderr)
        p_mgd_proc = subprocess.run(
            [shutil.which("node"), "doc/extensions/devops/base/skills/story/scripts/core/story-cli.mjs",
             "update", "--feature", self.feature, "--request-file", mgd_info["request_file"],
             "--update-id", "r-mgd", "--action", "apply", "--json"],
            cwd=self.root, env=mgd_env, capture_output=True, text=True, encoding="utf8",
        )
        self.assertNotEqual(0, p_mgd_proc.returncode, p_mgd_proc.stdout + p_mgd_proc.stderr)
        p_mgd = json.loads(p_mgd_proc.stdout)
        self.assertEqual("managed_draft_forbidden", p_mgd.get("reason"), p_mgd)
        host_mf.write_bytes(host_mf_orig)
        shutil.rmtree(self.root / "doc/reports/request", ignore_errors=True)
        shutil.rmtree(self.root / "tmp-s06-rt", ignore_errors=True)
        shutil.rmtree(sess_home, ignore_errors=True)

        # 2) 独立作者候选 author_candidate + prepare --renumber + 异段人改 + close 编号拦截 + 逆向三方撤回
        misnum_base = (
            DRAFT.replace("## 6. 功能说明\n返回首页立即请求，刷新中保留旧值。",
                          "## 6. 功能说明\n### 6.1 查询余额\n返回首页立即请求。\n\n### 6.1 展示余额\n刷新中保留旧值。")
            + "\n## 10. 补充条款\n营业时间 09:00-18:00。\n"
        )
        # 保留正好 10 章（把补充段落放进第 10 章内避免多出 H2）
        misnum_base = (
            DRAFT.replace("## 6. 功能说明\n返回首页立即请求，刷新中保留旧值。",
                          "## 6. 功能说明\n### 6.1 查询余额\n返回首页立即请求。\n\n### 6.1 展示余额\n刷新中保留旧值。")
            + "\n营业时间 09:00-18:00。\n"
        )
        self.story.write_text(misnum_base, encoding="utf8")
        base_sha = sha(self.story)
        prep_m = self.action("inputs", "--request", "重排第 6 章重复编号并改说明", uid="r-cand", data={"targets": [STORY]})
        self.assertGreater(prep_m["numbering"]["error_count"], 0, prep_m["numbering"])
        cand_rel = prep_m["candidate_dir"] + "/story.md"

        # 未修正重复 6.1 经独立候选尝试 close -> 被确定性编号检查拦截，且不偷改正文、不提前锁死归属
        cand_abs = self.home / cand_rel
        cand_abs.parent.mkdir(parents=True, exist_ok=True)
        misnum_edited = misnum_base.replace("返回首页立即请求。", "返回首页立即触发查询。")
        cand_abs.write_text(misnum_edited, encoding="utf8")
        self.story.write_text(misnum_edited, encoding="utf8")
        bad_num_close = self.action("close", uid="r-cand", ok=False,
                                    data={STORY: {"author_candidate": cand_rel, "base_sha256": base_sha}})
        self.assertEqual("open", bad_num_close["status"])
        self.assertEqual({}, bad_num_close["ownedAfter"])
        self.assertTrue(any("编号" in p and "6.2 展示余额" in p for p in bad_num_close["pending"]), bad_num_close["pending"])
        self.assertIn("### 6.1 展示余额", self.story.read_text(encoding="utf8"), "close 不得偷改正文")

        # 在本轮授权候选目录运行 prepare --renumber（不碰正式 AR/story.md）
        live_before_renum = self.story.read_bytes()
        renum_res = self.action("prepare", "--renumber", "--candidate", cand_rel, uid="r-cand")
        self.assertTrue(renum_res["renumber_applied"]["applied"], renum_res)
        self.assertEqual(live_before_renum, self.story.read_bytes(), "prepare --renumber 只能改写本轮候选，绝不碰正式正文")
        cand_fixed = cand_abs.read_text(encoding="utf8")
        self.assertIn("### 6.2 展示余额", cand_fixed)

        # 越权 base_sha256（企图用现场伪造起点）与越界候选路径均被拒
        live_with_human = cand_fixed.replace("营业时间 09:00-18:00。", "营业时间 07:00-22:00。")
        self.story.write_text(live_with_human, encoding="utf8")
        wrong_base = self.action("close", uid="r-cand", ok=False,
                                 data={STORY: {"author_candidate": cand_rel, "base_sha256": sha(self.story)}})
        self.assertEqual("open", wrong_base["status"])
        self.assertTrue(any("base_sha256" in p for p in wrong_base["pending"]), wrong_base["pending"])
        bad_cand_path = self.action("close", uid="r-cand", ok=False,
                                    data={STORY: {"author_candidate": "AR/story.md", "base_sha256": base_sha}})
        self.assertEqual("open", bad_cand_path["status"])

        # 正确传 author_candidate + base_sha256 关闭：ownedAfter 为干净候选 A，preservedExternal 记录人改
        ok_cand_close = self.action("close", uid="r-cand",
                                    data={STORY: {"author_candidate": cand_rel, "base_sha256": base_sha}})
        self.assertEqual("closed", ok_cand_close["status"], ok_cand_close)
        self.assertEqual(sha(cand_abs), ok_cand_close["ownedAfter"][STORY])
        self.assertEqual("merged_with_human_edits", ok_cand_close["preservedExternal"][STORY]["mode"])

        # 逆向三方撤回：作者改的 6.1/6.2 与查询句全部逆转回 B，同时乙段人改 07:00-22:00 逐字节保留
        rst_cand = self.action("restore", uid="r-cand")
        self.assertEqual("restored", rst_cand["status"], rst_cand)
        restored_txt = self.story.read_text(encoding="utf8")
        self.assertIn("返回首页立即请求。", restored_txt)
        self.assertIn("### 6.1 展示余额", restored_txt)
        self.assertIn("营业时间 07:00-22:00。", restored_txt, "独立候选撤回必须逐字节保留乙段人改")

        # 2b) 同段人改冲突撤回：关闭后人工再改同一作者段落，restore 必须报冲突并原样保现场，不静默覆盖
        self.story.write_text(base_text, encoding="utf8")
        self.action("inputs", "--request", "改单日上限为 350 元", uid="r-conflict",
                    data={"opinions": [{"text": "上限改为 350", "anchor": "单日上限 200 元", "kind": "wording"}]})
        self.action("feedback", uid="r-conflict", data={"index": 0, "outcome": "accepted", "reason": "调整示例"})
        self.apply_story(base_text.replace("单日上限 200 元。", "单日上限 350 元。"), uid="r-conflict")
        self.action("close", uid="r-conflict", data={STORY: {"sha256": sha(self.story)}})
        human_conflict = base_text.replace("单日上限 200 元。", "单日上限 450 元（人工二次定稿）。")
        self.story.write_text(human_conflict, encoding="utf8")
        self.action("restore", uid="r-conflict", ok=False)
        self.assertEqual(human_conflict, self.story.read_text(encoding="utf8"), "同段冲突撤回必须完整保留人工二次定稿")

        # 3) R05：behavior 意见裁定 retained（未改行为）不得误标 needs_engineering_recheck=True
        self.story.write_text(base_text, encoding="utf8")
        (self.root / "owner-ruling.md").write_text("经架构与产品确认维持原单日 200 元上限。\n", encoding="utf8")
        self.action("inputs", "--request", "核查是否调整单日上限", uid="r-beh-ret",
                    data={"opinions": [{"text": "是否把单日上限提高到 500", "anchor": "单日上限 200 元", "kind": "behavior"}]})
        self.action("feedback", uid="r-beh-ret",
                    data={"index": 0, "outcome": "retained", "reason": "维持原限额", "authority": "owner-ruling.md"})
        c_beh_ret = self.action("close", uid="r-beh-ret",
                                data={STORY: {"sha256": sha(self.story), "kept": "维持原行为不变"}})
        self.assertEqual("closed", c_beh_ret["status"], c_beh_ret)
        self.assertFalse(c_beh_ret["review_checks"]["needs_engineering_recheck"], "retained 的 behavior 意见未改行为，不得误报需要工程重验")
        self.assertEqual("no_draft_edit_retained", c_beh_ret["review_checks"]["outcome_category"])

    def test_s14_inventory_three_part_prompt_decision_gate_and_update_prewrite_guards(self):
        """S14：import operation:inventory 三段式问答、decision 强校验、短答无须 user_messages、updatePrepare/status 参数补齐与早冻门禁。"""
        import os, subprocess
        cli = self.root / "doc/extensions/devops/base/skills/story/scripts/core/story-cli.mjs"

        # 1) 本地单（无 inbox/）经 import --data '{"operation":"inventory"}' 盘点：零建目录、返回 1.9.9 三段式选项与推荐行且绝不预填 decision
        fid = "LOC-DEMO"
        f_root = self.root / "doc/features" / fid
        (f_root / "SR").mkdir(parents=True)
        (f_root / "SR/design.md").write_text("# 车钥匙本地原稿\n\n超时 30 秒。\n", encoding="utf8")
        sess = "sess-s14#m1"

        inv_dev = invoke(self.root, "import", "--feature", fid, "--session-ref", sess,
                         "--data", json.dumps({"operation": "inventory"}))
        self.assertEqual("inventory", inv_dev.get("operation"), inv_dev)
        self.assertFalse((f_root / "inbox").exists(), "inventory 绝不预建空 inbox")
        ho_dev = inv_dev["confirmation_handoff"]
        self.assertEqual(f"doc/features/{fid}/inbox", ho_dev["inbox_rel"])
        self.assertEqual(["SR/design.md"], [d["path"] for d in ho_dev.get("direct_items", [])])
        self.assertNotIn("--data", ho_dev["next_import_args"])
        prompt_dev = ho_dev["user_prompt"]
        self.assertIn(f"1. 材料已放进 doc/features/{fid}/inbox/，请导入", prompt_dev)
        self.assertIn("2. 现有材料就是全部，开始需求分析", prompt_dev)
        self.assertRegex(prompt_dev, r"(?m)^推荐：[12]（.+）$")
        for forbidden in ("story-cli", ".mjs", "operation", "A5", "S14"):
            self.assertNotIn(forbidden, prompt_dev)
        self.assertEqual(2, ho_dev["recommend"]["number"], "有直放原稿且无缺口时应推荐 2")

        # 独立更新 mode:update -> 第 2 项改为“开始对比与修订”
        inv_upd = invoke(self.root, "import", "--feature", fid, "--session-ref", sess,
                         "--data", json.dumps({"operation": "inventory", "mode": "update"}))
        self.assertIn("2. 现有材料就是全部，开始对比与修订", inv_upd["confirmation_handoff"]["user_prompt"])

        # 互斥与未知 operation 写前硬拒
        for bad_data in (
            {"operation": "unknown_op"},
            {"operation": "inventory", "decision": {"basis": "reply", "choice": "no_supplement", "quote": "2"}},
            {"operation": "inventory", "excluded": ["SR/design.md"]},
        ):
            invoke(self.root, "import", "--feature", fid, "--session-ref", sess,
                   "--data", json.dumps(bad_data, ensure_ascii=False), ok=False)
        invoke(self.root, "import", "--feature", fid, "--session-ref", sess,
               "--preview", f"doc/features/{fid}/SR/design.md",
               "--data", json.dumps({"operation": "inventory"}), ok=False)
        invoke(self.root, "import", "--feature", fid, "--request-file", "doc/features/NOPE/request.json",
               "--data", json.dumps({"operation": "inventory"}), ok=False)

        # 2) 裸 import --session-ref（未传 decision）不得自动代签 notes.source_selection；非法 decision 硬拒；短答不进 user_messages 仍可续办
        bare_imp = invoke(self.root, "import", "--feature", fid, "--session-ref", sess)
        self.assertNotIn("source_selection", bare_imp)
        mat_bare = json.loads((f_root / "AR/story-src/materials.json").read_text(encoding="utf8"))
        self.assertNotIn("source_selection", mat_bare.get("notes") or {})

        for bad_dec in (
            {"decision": {"basis": "origin", "choice": "added", "quote": "非法组合"}},
            {"decision": {"basis": "reply", "choice": "use_current", "quote": "非法组合"}},
            {"decision": {"basis": "reply", "choice": "no_supplement", "quote": "   "}},
            {"overrides": [{"path": "direct:SR/design.md", "usage": "publication_only"}]},
        ):
            invoke(self.root, "import", "--feature", fid, "--session-ref", sess,
                   "--data", json.dumps(bad_dec, ensure_ascii=False), ok=False)

        # 缺 --session-ref 传 decision 同样拒落盘确认
        invoke(self.root, "import", "--feature", fid,
               "--data", json.dumps({"decision": {"basis": "reply", "choice": "no_supplement", "quote": "2"}}, ensure_ascii=False),
               ok=False)

        # 短答 "2" 不在 request.json 的 user_messages 中，fetch-source 仍能按 decision 正常续办
        ok_imp = invoke(self.root, "import", "--feature", fid, "--session-ref", sess,
                        "--data", json.dumps({"decision": {"basis": "reply", "choice": "no_supplement", "quote": "2"}}, ensure_ascii=False))
        self.assertEqual("no_supplement", ok_imp["source_selection"]["decision"]["choice"])
        req_f = f_root / "req-short.json"
        req_f.write_text(json.dumps({
            "intake_context": {
                "session_ref": sess,
                "user": {"id": "m1", "text": "开发 S14LOC"},
                "user_messages": [{"id": "m1", "text": "开发 S14LOC"}],
            }
        }, ensure_ascii=False), encoding="utf8")
        hook_runner = self.root / "framework/harness/scripts/hook-runner.mjs"
        fetch_script = self.root / "doc/extensions/devops/base/hooks/blueprint/fetch-source.mjs"
        p_fetch = subprocess.run(
            ["node", str(hook_runner), str(fetch_script)],
            cwd=self.root,
            input=json.dumps({
                "project_root": str(self.root), "plugin_id": "devops", "locator": fid,
                "request_ref": f"doc/features/{fid}/req-short.json",
                "blueprint_id": fid, "component_id": fid, "material_dir": f"doc/features/{fid}/b-short",
            }),
            capture_output=True, text=True, encoding="utf8",
        )
        self.assertEqual(0, p_fetch.returncode, p_fetch.stderr)
        fetch_res = json.loads(p_fetch.stdout)
        self.assertEqual("success", fetch_res.get("status"), fetch_res)

        # 3) 独立更新：updateInputs 未完成当轮确认/收件箱有未导入件时阻断早冻（空 sources 不得推定纯改词），
        #    纯改词意见在有无关待导入件时照常放行且不扩写权，updatePrepare 可见冻结后新入收件箱文件
        upd_fid = "UPD-DEMO"
        upd_root = self.root / "doc/features" / upd_fid
        (upd_root / "AR").mkdir(parents=True)
        (upd_root / STORY).write_text(DRAFT + "\n单日上限 200 元。\n", encoding="utf8")
        (upd_root / "inbox").mkdir(parents=True)
        (upd_root / "inbox/extra.md").write_text("# 新增需求\n\n支持跨行转账。\n", encoding="utf8")

        # 3a) 非纯改词（空 sources、空 opinions）遇到收件箱待处理件 -> 写前阻断，零建 updates 目录
        invoke(self.root, "update", "--feature", upd_fid, "--update-id", "u-early",
               "--action", "inputs", "--request", "同步新材料更新需求",
               "--data", json.dumps({"targets": [STORY], "sources": []}), ok=False)
        self.assertFalse((upd_root / "AR/story-src/updates/u-early").exists())

        # 3b) 带本轮 --session-ref 但未确认材料（即使空 sources）-> 写前阻断
        invoke(self.root, "update", "--feature", upd_fid, "--session-ref", "upd-sess#u9",
               "--update-id", "u-unconf", "--action", "inputs", "--request", "按最新材料更新",
               "--data", json.dumps({"targets": [STORY], "sources": []}), ok=False)
        self.assertFalse((upd_root / "AR/story-src/updates/u-unconf").exists())

        # 3c) 纯改词意见（wording only、无 sources、无 session-ref）：无关待处理件不拦纯改词且不扩写权
        wording_prep = invoke(self.root, "update", "--feature", upd_fid, "--update-id", "u-word",
                              "--action", "inputs", "--request", "把单日上限改为每日上限",
                              "--data", json.dumps({
                                  "targets": [STORY],
                                  "opinions": [{"text": "改称每日上限", "anchor": "单日上限", "kind": "wording"}],
                              }, ensure_ascii=False))
        self.assertEqual([STORY], wording_prep["targets"])
        self.assertEqual([], wording_prep["sources"])

        # 3d) 冻结后向收件箱新增新文件 -> updatePrepare 通过同一盘点检出 pending_inbox 变化
        (upd_root / "inbox/later-after-freeze.md").write_text("# 冻结后补件\n\n新增约束。\n", encoding="utf8")
        prep_after = invoke(self.root, "update", "--feature", upd_fid, "--update-id", "u-word", "--action", "prepare")
        self.assertTrue(
            any(p["path"] == "later-after-freeze.md" for p in prep_after["comparison"]["pending_inbox"]),
            prep_after["comparison"],
        )

        # 3e) 同轮完成盘点、归类、带 decision 导入后，带 --session-ref 调用 update --action inputs 正常放行
        upd_sess = "upd-sess#u10"
        (upd_root / "inbox/.classify.json").write_text(
            json.dumps({"extra.md": "RR", "later-after-freeze.md": "AR"}, ensure_ascii=False), encoding="utf8"
        )
        imp_upd = invoke(self.root, "import", "--feature", upd_fid, "--session-ref", upd_sess,
                         "--data", json.dumps({"decision": {"basis": "reply", "choice": "added", "quote": "已放入两份补件"}}, ensure_ascii=False))
        self.assertEqual("added", imp_upd["source_selection"]["decision"]["choice"])
        ok_upd_in = invoke(self.root, "update", "--feature", upd_fid, "--session-ref", upd_sess,
                           "--update-id", "u-confirmed", "--action", "inputs", "--request", "合并两份新材料更新",
                           "--data", json.dumps({"targets": [STORY], "sources": []}, ensure_ascii=False))
        self.assertEqual([STORY], ok_upd_in["targets"])

        # 4) AR 单经 import operation:"inventory" 仅在缺同轮回执时拉取一次，再次同会话 inventory 直接复用零二次拉取，
        #    同会话用户改口重提有效 decision 时按当前磁盘原件重核摘要覆盖，且 choice:"added" 空 inbox 硬拒
        shutil.copytree(REPO_ROOT / "demo/doc/extensions/devops/adapters", self.root / "doc/extensions/devops/adapters", dirs_exist_ok=True)
        sys_dir = self.root / "req-sys-s14"
        shutil.copytree(REPO_ROOT / "test/requirement-system", sys_dir)
        cnt_f = self.root / "s14-fetch-count.txt"
        cnt_f.write_text("0", encoding="utf8")
        story_js = self.root / "doc/extensions/devops/adapters/scripts/story.js"
        real_js = story_js.with_name("story-real.js")
        story_js.rename(real_js)
        story_js.write_text(
            "const fs = require('node:fs'), path = require('node:path');\n"
            "const { spawnSync } = require('node:child_process');\n"
            f"const cf = {json.dumps(str(cnt_f))};\n"
            "if (process.argv[2] === 'fetch') fs.writeFileSync(cf, String(Number(fs.readFileSync(cf, 'utf8')) + 1));\n"
            "const r = spawnSync(process.execPath, [path.join(__dirname, 'story-real.js'), ...process.argv.slice(2)], { stdio: 'inherit' });\n"
            "process.exit(r.status ?? 1);\n",
            encoding="utf8",
        )
        env = {**os.environ, "STORY_REQUIREMENT_SYSTEM_DIR": str(sys_dir)}
        ar_sess = "ar-inv-sess#a1"
        p_inv1 = subprocess.run(
            ["node", str(cli), "import", "--feature", "AR90006", "--session-ref", ar_sess,
             "--data", json.dumps({"operation": "inventory"}), "--json"],
            cwd=self.root, env=env, capture_output=True, text=True, encoding="utf8",
        )
        self.assertEqual(0, p_inv1.returncode, p_inv1.stdout + p_inv1.stderr)
        inv1 = json.loads(p_inv1.stdout)
        self.assertEqual("1", cnt_f.read_text(encoding="utf8"), "首次 AR inventory 应拉取一次")
        rec1 = inv1["confirmation_handoff"]["receipt_path"]
        self.assertTrue(rec1, inv1["confirmation_handoff"])

        p_inv2 = subprocess.run(
            ["node", str(cli), "import", "--feature", "AR90006", "--session-ref", ar_sess,
             "--data", json.dumps({"operation": "inventory"}), "--json"],
            cwd=self.root, env=env, capture_output=True, text=True, encoding="utf8",
        )
        self.assertEqual(0, p_inv2.returncode, p_inv2.stdout + p_inv2.stderr)
        inv2 = json.loads(p_inv2.stdout)
        self.assertEqual("1", cnt_f.read_text(encoding="utf8"), "同轮再次 AR inventory 必须复用已核回执、零二次拉取")
        self.assertEqual(rec1, inv2["confirmation_handoff"]["receipt_path"])

        # choice:"added" 且 inbox 为空且无新直放件 -> 硬拒并指向真实 inbox_rel
        p_empty_add = subprocess.run(
            ["node", str(cli), *inv2["confirmation_handoff"]["next_import_args"],
             "--data", json.dumps({"decision": {"basis": "reply", "choice": "added", "quote": "已放入"}}, ensure_ascii=False)],
            cwd=self.root, env=env, capture_output=True, text=True, encoding="utf8",
        )
        self.assertNotEqual(0, p_empty_add.returncode, p_empty_add.stdout)
        self.assertIn("doc/features/AR90006/inbox/", p_empty_add.stdout + p_empty_add.stderr)

        # origin/use_current 带单号自签拒绝；有效范围子句确认后改口重提（且修改原稿字节）-> 重核当前磁盘摘要覆盖
        invoke(self.root, "import", "--feature", fid, "--session-ref", sess,
               "--data", json.dumps({"decision": {"basis": "origin", "choice": "use_current", "quote": f"请开发 {fid} 需求"}}, ensure_ascii=False),
               ok=False)
        (f_root / "SR/design.md").write_text("# 车钥匙本地原稿 v2\n\n超时改为 45 秒。\n", encoding="utf8")
        re_imp = invoke(self.root, "import", "--feature", fid, "--session-ref", sess,
                        "--data", json.dumps({"decision": {"basis": "origin", "choice": "use_current", "quote": "就按现有本地设计做"}}, ensure_ascii=False))
        self.assertEqual("origin", re_imp["source_selection"]["decision"]["basis"])
        self.assertEqual(sha(f_root / "SR/design.md"), re_imp["source_selection"]["selected_items"][0]["original_sha256"])

        # S21：独立更新只补图（targets 含非正文图且收件箱仍有待处理件）必须先确认，不能走纯改词豁免；同时校验 reply 整句复用更新原话被 updateInputs 拦截
        (upd_root / "inbox/new-diagram.png").write_bytes(b"\x89PNG\r\n\x1a\n")
        invoke(self.root, "update", "--feature", upd_fid, "--update-id", "u-fig-block",
               "--action", "inputs", "--request", "仅补一张新流程示意图",
               "--data", json.dumps({
                   "targets": [STORY, "AR/figures/new-diagram.png"],
                   "opinions": [{"text": "补充附图说明", "anchor": "单日上限", "kind": "wording"}],
               }, ensure_ascii=False), ok=False)
        self.assertFalse((upd_root / "AR/story-src/updates/u-fig-block").exists())
        (upd_root / "inbox/new-diagram.png").unlink()

        same_req_text = "按最新材料更新限额"
        self.assertEqual(0, subprocess.run(
            ["node", str(cli), "import", "--feature", upd_fid, "--session-ref", "upd-echo#e1",
             "--data", json.dumps({"decision": {"basis": "reply", "choice": "no_supplement", "quote": same_req_text}}, ensure_ascii=False), "--json"],
            cwd=self.root, capture_output=True, text=True, encoding="utf8",
        ).returncode)
        invoke(self.root, "update", "--feature", upd_fid, "--session-ref", "upd-echo#e1",
               "--update-id", "u-echo-block", "--action", "inputs", "--request", same_req_text,
               "--data", json.dumps({"targets": [STORY]}), ok=False)
        self.assertFalse((upd_root / "AR/story-src/updates/u-echo-block").exists())

        # R1 对偶对照：存量/当轮合法 origin/use_current 确认后，update --action inputs 传入与原话无关的变更摘要（含 behavior 意见）必须正常放行
        invoke(self.root, "import", "--feature", upd_fid, "--session-ref", "upd-origin#o1",
               "--data", json.dumps({"decision": {"basis": "origin", "choice": "use_current", "quote": "现有材料就是全部"}}, ensure_ascii=False))
        origin_ok_upd = invoke(
            self.root, "update", "--feature", upd_fid, "--session-ref", "upd-origin#o1",
            "--update-id", "u-origin-ok", "--action", "inputs", "--request", "修改限额描述",
            "--data", json.dumps({
                "targets": [STORY],
                "opinions": [{"text": "调整限额口径说明", "anchor": "单日上限", "kind": "behavior"}],
            }, ensure_ascii=False),
        )
        self.assertEqual([STORY], origin_ok_upd["targets"])
        self.assertTrue((upd_root / "AR/story-src/updates/u-origin-ok/record.json").is_file())
        # 恢复合法确认供后续断言使用
        invoke(self.root, "import", "--feature", upd_fid, "--session-ref", upd_sess,
               "--data", json.dumps({"decision": {"basis": "reply", "choice": "no_supplement", "quote": "2"}}, ensure_ascii=False))

        # 5) update --action status 传同版 designRead 给 resolveAdoptedMaterials，且不将蓝图写入更新 record.json
        st_upd = invoke(self.root, "update", "--feature", upd_fid, "--action", "status", "--session-ref", upd_sess)
        self.assertIn("confirmation_handoff", st_upd)
        self.assertIn("2. 现有材料就是全部，开始对比与修订", st_upd["confirmation_handoff"]["user_prompt"])
        self.assertIn("adopted_materials", st_upd)
        rec_upd = json.loads((upd_root / "AR/story-src/updates/u-confirmed/record.json").read_text(encoding="utf8"))
        self.assertNotIn("blueprint", rec_upd)
        self.assertNotIn("designRead", rec_upd)

        # 6) R03 回归：SKILL.md 含明确 --design-intent、带 --session-ref 纯改词放行、DIRECT 待导入与缺件阻断、local:AR* 盘点零联网
        skill_text = (self.root / "doc/extensions/devops/base/skills/story/SKILL.md").read_text(encoding="utf8")
        self.assertIn('--design-intent \'{"user_id":"<起始消息ID>","source":{"locator":"<单号>"},"publication":"unspecified"}\'', skill_text)

        # 6a) 新增未导入 DIRECT 原稿 -> status 报告 pending_direct，非纯改词 inputs 阻断，带 --session-ref 纯改词 inputs 正常放行
        (upd_root / "SR").mkdir(parents=True, exist_ok=True)
        (upd_root / "SR/design.md").write_text("# 新增直放原稿\n\n单日限额 500 元。\n", encoding="utf8")
        st_direct = invoke(self.root, "update", "--feature", upd_fid, "--action", "status")
        self.assertTrue(any("本地直放原稿" in p for p in st_direct.get("pending") or []), st_direct.get("pending"))
        invoke(self.root, "update", "--feature", upd_fid, "--update-id", "u-direct-block",
               "--action", "inputs", "--request", "同步直放原稿",
               "--data", json.dumps({"targets": [STORY], "sources": []}), ok=False)
        self.assertFalse((upd_root / "AR/story-src/updates/u-direct-block").exists())

        wording_with_sess = invoke(
            self.root, "update", "--feature", upd_fid, "--session-ref", "upd-wording-sess#w1",
            "--update-id", "u-word-sess", "--action", "inputs", "--request", "微调措辞",
            "--data", json.dumps({
                "targets": [STORY],
                "opinions": [{"text": "改称每日上限", "anchor": "单日上限", "kind": "wording"}],
            }, ensure_ascii=False),
        )
        self.assertEqual([STORY], wording_with_sess["targets"])
        self.assertEqual([], wording_with_sess["sources"])

        # 6b) 已有登记原件从 inbox 移除（inv.missing 非空）-> 非纯改词 inputs 阻断
        (upd_root / "SR/design.md").unlink()
        (upd_root / "inbox/extra.md").unlink()
        invoke(self.root, "update", "--feature", upd_fid, "--update-id", "u-miss-block",
               "--action", "inputs", "--request", "缺件同步",
               "--data", json.dumps({"targets": [STORY], "sources": []}), ok=False)
        self.assertFalse((upd_root / "AR/story-src/updates/u-miss-block").exists())

        # 6c) local:doc/features/AR90006/inbox 别名盘点（通过 data.locator 与 --request-file 双路径）均零联网（fetch 计数保持 1）
        p_loc_inv = subprocess.run(
            ["node", str(cli), "import", "--feature", "AR90006", "--session-ref", "ar-local-alias#l1",
             "--data", json.dumps({"operation": "inventory", "locator": "local:doc/features/AR90006/inbox"}), "--json"],
            cwd=self.root, env=env, capture_output=True, text=True, encoding="utf8",
        )
        self.assertEqual(0, p_loc_inv.returncode, p_loc_inv.stdout + p_loc_inv.stderr)
        self.assertEqual("1", cnt_f.read_text(encoding="utf8"), "data.locator=local:* 的 AR 盘点严禁联网拉取")

        ar_loc_req = self.root / "doc/reports/request/ar-local-alias/component-design/request.json"
        ar_loc_req.parent.mkdir(parents=True, exist_ok=True)
        ar_loc_req.write_text(json.dumps({
            "schema_version": "1.0",
            "phase": "component-design",
            "requested_result": "按本地别名目录盘点 AR90006",
            "targets": {"files": [], "tests": []},
            "baseline": {"head": "WORKTREE"},
            "inputs": {},
            "allowed_test_writes": [],
            "requirement_sources": [],
            "design_target": "doc/features/AR90006/blueprint/component-blueprint.yaml",
            "intake_context": {
                "session_ref": "ar-local-alias#l2",
                "design_intent": {"blueprint_id": "AR90006", "source": {"locator": "local:doc/features/AR90006/inbox"}},
            },
        }, ensure_ascii=False), encoding="utf8")
        p_loc_req_inv = subprocess.run(
            ["node", str(cli), "import", "--feature", "AR90006",
             "--request-file", "doc/reports/request/ar-local-alias/component-design/request.json",
             "--data", json.dumps({"operation": "inventory"}), "--json"],
            cwd=self.root, env=env, capture_output=True, text=True, encoding="utf8",
        )
        self.assertEqual(0, p_loc_req_inv.returncode, p_loc_req_inv.stdout + p_loc_req_inv.stderr)
        self.assertEqual("1", cnt_f.read_text(encoding="utf8"), "原请求含 local:* locator 的 AR 盘点严禁联网拉取")
