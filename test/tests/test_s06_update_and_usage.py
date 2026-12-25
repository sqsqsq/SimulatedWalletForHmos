"""增量更新从实际材料、被评原件和用户意见走到本单实物。"""
import base64
import hashlib
import json
import shutil
import re
import tempfile
import unittest
from pathlib import Path

import yaml
from ext_workspace import MaterialTalk, host_data, host_queries, host_reply, managed_story, use_host_replies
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

    def full(self, *args, **kw):
        """完整更新开轮：材料按本次操作的起点定过。"""
        return self.action("inputs", "--operation-ref", "s1#u1", *args, **kw)

    def talk(self):
        return MaterialTalk(self.root, self.feature, request=None)

    def candidate(self, rel=STORY, uid="round1"):
        return self.home / "AR/story-src/updates" / uid / "candidates" / rel.removeprefix("AR/")

    def put(self, rel, content, uid="round1"):
        at = self.candidate(rel, uid)
        at.parent.mkdir(parents=True, exist_ok=True)
        at.write_bytes(content) if isinstance(content, bytes) else at.write_text(content, encoding="utf8")
        return at

    def apply_story(self, content, uid="round1", ok=True):
        self.put(STORY, content, uid)
        return self.action("apply", uid=uid, ok=ok)

    def files(self, folder=None):
        return {p.relative_to(self.root).as_posix(): sha(p) for p in sorted((folder or self.home).rglob("*")) if p.is_file()}

    def rounds(self):
        ledger = self.root/"doc/usage.json"
        rows = json.loads(ledger.read_text(encoding="utf8"))["requirements"].values() if ledger.is_file() else []
        return sum(r["steps"].get("story update", {}).get("rounds", 0) for r in rows)

    def test_material_opinion_and_decision(self):
        shutil.copytree(REPO_ROOT/"test/cases/auto-topup/update-inputs",self.root/"batch")
        talk = self.talk()
        got = talk.take("--source-dir","batch")
        ref = next(x["readable_path"] for x in got["items"] if "v2" in x["origin"])
        self.assertIn("300",(self.root/ref).read_text(encoding="utf8"))
        ask = ("--request","按材料核对限额")
        data = {"sources":[ref],"opinions":[{"text":"单日改为 300","anchor":"单日上限","kind":"behavior"}]}
        # 材料没定：不开轮、不给候选，照样交回盘点和下一句问话
        before = self.files()
        early = self.full(*ask,data=data,ok=False)
        self.assertEqual(("not_opened","source_selection_required"),(early["status"],early["reason"]))
        self.assertEqual(talk.asked,early["confirmation_handoff"]["ask"])
        self.assertNotIn("candidates",early)
        self.assertEqual(before,self.files())
        talk.answer()
        prep = self.full(*ask,data=data)
        self.assertEqual("acquired",prep["sources"][0]["status"])
        self.assertEqual("original_request",prep["opinions"][0]["route"])
        self.assertEqual(sha(self.story),prep["before"][STORY])
        self.assertEqual({"index":0,"outcome":None,"reason":None,"authority":None},prep["decision_templates"][0])
        before = self.files()
        self.assertEqual(prep,self.action("prepare"))
        self.assertEqual(before,self.files())
        decision={"index":0,"outcome":"accepted","reason":"适用限额已确认","authority":ref}
        self.action("feedback",data=decision,ok=False)
        (self.root/"decision.md").write_text("本单确认单日 300 元。",encoding="utf8")
        self.put(STORY,self.story.read_bytes().replace(b"200",b"300"))
        self.assertEqual("pending_decisions_or_issues",self.action("apply",ok=False)["reason"])
        self.assertIn(b"200",self.story.read_bytes())
        self.action("feedback",data={**decision,"authority":"decision.md"})
        self.assertTrue(self.action("close",data={},ok=False)["pending"])
        done = self.action("apply")
        self.assertEqual("closed",done["status"],done)
        self.assertEqual(sha(self.story),done["ownedAfter"][STORY])
        self.assertTrue(done["review_checks"]["needs_engineering_recheck"])
        self.assertEqual([0],[o["index"] for o in done["review_checks"]["engineering_items"]])
        self.assertFalse((self.home/"AR/story-src/state.json").exists())

    def test_reviewed_version_is_not_the_working_copy(self):
        self.feature = "ISSUE-206"
        home = self.home = self.root/"doc/features"/self.feature
        story = home/STORY
        story.parent.mkdir(parents=True)
        base = self.root/"old.md"
        base.write_text("撤销起立即拒绝开门。",encoding="utf8")
        story.write_text("撤销起车辆即拒绝开门。",encoding="utf8")
        self.talk().settle()
        feedback = "car-review-feedback.yaml"
        shutil.copyfile(REPO_ROOT/"test/cases/car-key-sharing/update-inputs"/feedback,self.root/feedback)
        quote = yaml.safe_load((self.root/feedback).read_bytes())[0]["opinion"]
        data={"sources":[feedback],"base":"old.md","opinions":[
            {"text":quote,"anchor":"撤销起","version":sha(base),"kind":"behavior","external":True}]}
        facts=self.full("--request","核对退回批注",data=data)
        self.assertIn("36",facts["opinions"][0]["text"])
        self.assertTrue(facts["opinions"][0]["conflict"])
        self.action("feedback",data={"index":0,"outcome":"pending","reason":"开门条件冲突"})
        self.action("close",data={STORY:{"kept":"仍有分歧"}},ok=False)
        self.assertIn("即拒绝",story.read_text(encoding="utf8"))
        facts=self.full("--request","补充另一份意见",data={**data,"base":"absent.md"},uid="second")
        self.assertIn("缺被评版",facts["opinions"][0]["conflict"])
        self.action("inputs","--request","不得改原件",uid="bad",data={"targets":["AR/figures/../../inbox/a"]},ok=False)
        self.assertFalse((home/"AR/story-src/updates/bad").exists())

    def test_publication_policy_covers_every_scale_and_intent(self):
        data={}
        decide = lambda subject, scale, publication: {"subject_id": subject, "scale": scale, "intent": {"publication": publication}}  # noqa: E731
        scales = ["trivial", "small", "medium", "complex"]
        asked = {"systems": [[decide(i, "small", "unspecified"), decide(i, "trivial", "none")] for i in ("ARX17", "AR-17", "AR17", "ARX")],
                 "normal": [[decide(i, s, "unspecified") for s in scales] for i in ("AR90006", "ISSUE-206")],
                 "rest": [decide("area-picker", "trivial", "unspecified"), decide("ISSUE-206", "trivial", "local"), decide("AR-1", "small", "archive"),
                          decide("ISSUE-206", "unknown", "unspecified"), decide("AR-1", "small", "exclude")]}
        data.update(native(self.root, """
          const url=require("node:url").pathToFileURL(path.join(projectRoot,"doc/extensions/devops/adapters/hooks/story-policy.mjs"));
          import(url).then(async({default:policy})=>{
            const run=async v=>Array.isArray(v)?Promise.all(v.map(run)):policy({project_root:projectRoot,...v});
            const asked=JSON.parse(args[0]);
            console.log(JSON.stringify({systems:await run(asked.systems),normal:await run(asked.normal),rest:await run(asked.rest)}));
          });
        """, json.dumps(asked)))
        data.update(zip(("lowercase_ar", "local", "archive", "unknown_local", "invalid_intent"), data.pop("rest")))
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
        shots = REPO_ROOT/"test/cases/car-key-sharing/visual-sources"
        pic.write_bytes((shots/"accept-page.png").read_bytes())
        art.write_text(bound_svg(mirror, '<image href="asset.png"/>'),encoding="utf8")
        view("svg")
        old = [p.read_bytes() for p in [self.story,art,mirror,pic]]
        new = art.parent/"added.png"
        rel = lambda p: p.relative_to(self.home).as_posix()
        def change(uid):
            """一轮里改正文、图源、成图和它的依赖，并添一张新图。"""
            self.action("inputs","--request","更新图和限额",uid=uid,data={"targets":[rel(p) for p in (self.story,mirror,art,pic,new)]})
            source = self.put(rel(mirror),old[2].replace(b"LR",b"TD"),uid)
            self.put(rel(art),bound_svg(source, '<image href="asset.png"/>').replace("400","450"),uid)
            self.put(rel(pic),(shots/"key-card-detail.png").read_bytes(),uid)
            self.put(rel(new),old[3],uid)
            done = self.apply_story(old[0].replace(b"200",b"300"),uid)
            self.assertEqual("closed",done["status"],done)
            self.assertEqual({rel(p):sha(p) for p in (self.story,mirror,art,pic,new)},done["ownedAfter"])
        change("round1")
        # 同一段后来又被改过：这一段留着，图照退
        self.story.write_bytes(old[0].replace(b"200",b"450"))
        partial = self.action("restore")
        self.assertEqual("partially_restored",partial["status"])
        self.assertRegex(next(f["reason"] for f in partial["files"] if f["path"]==STORY),r"第 [\d、]+ 段后来又被改过")
        self.assertIn(b"450",self.story.read_bytes())
        self.assertEqual(old[1:],[p.read_bytes() for p in (art,mirror,pic)])
        self.assertFalse(new.exists())

        # 成图后来被人改过就留下，正文照退；新图又被人引用，也留下
        self.story.write_bytes(old[0])
        change("round2")
        art.write_text(svg(),encoding="utf8")
        self.story.write_bytes(self.story.read_bytes()+b"\n\n![manual](figures/added.png)\n")
        restored=self.action("restore",uid="round2")
        got={f["path"]:f for f in restored["files"]}
        self.assertEqual(("kept","edited_after"),(got[rel(art)]["result"],got[rel(art)]["reason"]))
        self.assertEqual(("kept","still_referenced"),(got["AR/figures/added.png"]["result"],got["AR/figures/added.png"]["reason"]))
        self.assertTrue(self.story.read_bytes().startswith(old[0]))
        self.assertEqual(svg(),art.read_text(encoding="utf8"))

        # 都没人动过就全部退回，切换图形照常
        for p, body in zip((self.story,art,mirror,pic),old):
            p.write_bytes(body)
        new.unlink()
        change("round3")
        self.story.write_bytes(self.story.read_bytes()+b"\n\n![manual](figures/added.png)\n")
        restored=self.action("restore",uid="round3")
        self.assertEqual(["AR/figures/added.png"],[f["path"] for f in restored["files"] if f["result"]=="kept"])
        self.assertTrue(self.story.read_bytes().startswith(old[0]))
        self.assertEqual(old[1:],[p.read_bytes() for p in (art,mirror,pic)])
        view("mermaid")
        self.assertIn(b"flowchart LR",self.story.read_bytes())
        self.assertTrue(new.is_file())
        view("svg")
        self.assertIn(art.name,self.story.read_text(encoding="utf8"))
        self.assertIn("manual",self.story.read_text(encoding="utf8"))

    def test_one_sentence_changed_does_not_force_the_whole_old_draft_renumbered(self):
        """旧稿原本就整组无号、有断链：只改一句话能结案；这一轮新造成的漏号在写入前拦下，现稿不动。"""
        old = DRAFT.replace("## 6. 功能说明\n返回首页立即请求，刷新中保留旧值。", "## 6. 功能说明\n### 发起\n返回首页立即请求。\n### 展示\n刷新中保留旧值。") + "\n[旧清单](attachments/gone.csv)\n"
        self.assertNotEqual(DRAFT, old)
        self.story.write_text(old, encoding="utf8")
        self.action("inputs", "--request", "只改这一处", data={"targets": [STORY]}, uid="one")
        done = self.apply_story(old.replace("立即请求。", "立即重新请求。", 1), uid="one")
        self.assertEqual("closed", done["status"], done)
        self.assertIn("gone.csv", str(done["existing_problems"]))
        self.story.write_text(old, encoding="utf8")
        self.action("inputs", "--request", "只改这一处", data={"targets": [STORY]}, uid="two")
        res = self.apply_story(old.replace("## 5.", "### 新增甲\n甲。\n### 新增乙\n乙。\n\n## 5.", 1), uid="two", ok=False)
        self.assertEqual("story_check_failed", res["reason"], res)
        self.assertIn("这组小节都没有编号", str(res["problems"]))
        self.assertNotIn("gone.csv", str(res["problems"]))
        self.assertEqual(old, self.story.read_text(encoding="utf8"))

    def test_a_shown_picture_brings_the_files_it_is_made_of(self):
        from test_figure_view import svg
        art = self.home/"AR/figures/chart.svg"
        art.parent.mkdir(parents=True)
        art.write_text(svg('<image href="part.png"/>'),encoding="utf8")
        dep = art.parent/"part.png"
        dep.write_bytes((REPO_ROOT/"test/cases/car-key-sharing/visual-sources/key-card-detail.png").read_bytes())
        self.story.write_bytes(self.story.read_bytes()+b"\n![chart](figures/chart.svg)\n")
        shown=lambda: native(self.root,"""
          import(require('node:url').pathToFileURL(path.join(projectRoot,'doc/extensions/devops/base/skills/story/scripts/core/figures.mjs')))
            .then(({figureAssets})=>console.log(JSON.stringify(figureAssets(args[0],fs.readFileSync(args[1],'utf8')))));
        """,str(self.home),str(self.story))
        self.assertEqual({sha(dep),sha(art)},{r["sha256"] for r in shown()})
        dep.unlink()
        with self.assertRaisesRegex(AssertionError,"part.png"):
            shown()

    def test_independent_decision_cannot_be_replaced_by_current_work(self):
        self.talk().settle()
        incoming=self.root/"feedback.md"
        incoming.write_bytes(b"change to 300")
        data={"sources":["feedback.md"],"base":"submitted.md","opinions":[
            {"kind":"behavior","text":"改为 300","anchor":"单日上限","external":True}]}
        self.full("--request","核对批注",data=data)
        self.put(STORY,self.story.read_bytes().replace(b"200",b"300"))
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
        proof.write_bytes(b"new revision")
        self.assertTrue(self.action("prepare")["opinions"][0]["pending"])
        self.assertEqual([0],self.action("apply",ok=False)["pending_opinions"])
        self.assertIn(b"200",self.story.read_bytes())
        decide("decision.md",True)
        self.assertEqual("closed",self.action("apply")["status"])
        # 被评版换过字节也不能签自己。没有外来意见的改词仍交原作者。
        submitted=self.root/"submitted.md"
        submitted.write_bytes(self.story.read_bytes())
        self.full("--request","核实新批注",data=data,uid="second")
        submitted.write_bytes(b"changed base")
        self.action("feedback",uid="second",data={"index":0,"outcome":"accepted","reason":"判定",
                    "authority":"submitted.md"},ok=False)
        plain=self.action("inputs","--request","修订文案",uid="wording",data={"opinions":[
            {"text":"统一措辞","anchor":"单日上限","kind":"wording"}]})
        self.assertEqual("author",plain["opinions"][0]["route"])
        self.action("feedback",uid="wording",data={"index":0,"outcome":"accepted","reason":"措辞调整"})
        done=self.apply_story(self.story.read_bytes().replace("单日上限".encode(),"每日上限".encode()), uid="wording")
        self.assertEqual("closed",done["status"])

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
        def change(uid):
            self.story.write_bytes(before)
            self.action("inputs","--request","更新说明和示意图",uid=uid,data={"targets":[STORY,"AR/figures/shared.png"]})
            self.put("AR/figures/shared.png",new,uid)
            self.assertEqual("closed",self.apply_story(before.replace(b"200",b"300"),uid)["status"])
        result=lambda out:{f["path"]:(f["result"],f.get("reason")) for f in out["files"]}
        change("round1")
        manual=folder/"manual.svg"
        manual.write_text(svg('<image href="nested.svg"/>'),encoding="utf8")
        nested=folder/"nested.svg"
        nested.write_text(svg('<image href="shared.png"/>'),encoding="utf8")
        self.story.write_bytes(self.story.read_bytes()+b"\n\n![manual](figures/manual.svg)\n")
        # 旧图和后来的人工图要用同一依赖的不同版本：依赖保留现状并列出，正文照退
        restored=self.action("restore")
        self.assertEqual("partially_restored",restored["status"])
        self.assertEqual("conflict",result(restored)["AR/figures/shared.png"][0])
        self.assertEqual("reverted",result(restored)[STORY][0])
        self.assertEqual(new,shared.read_bytes())
        self.assertEqual(before+b"\n\n![manual](figures/manual.svg)\n",self.story.read_bytes())

        # 同名不同路径互不争用，正文提到文件名也不指定一份新版。
        shared.write_bytes(old)
        (folder/"local").mkdir()
        (folder/"local/shared.png").write_bytes(new)
        nested.write_text(svg('<image href="local/shared.png"/>'),encoding="utf8")
        change("round2")
        self.story.write_bytes(self.story.read_bytes()+b"\n\n![manual](figures/manual.svg)\n\nshared.png\n")
        self.assertEqual("restored",self.action("restore",uid="round2")["status"])
        self.assertEqual(old,shared.read_bytes())
        self.assertEqual(new,(folder/"local/shared.png").read_bytes())
        self.assertTrue(self.story.read_bytes().startswith(before))
        self.assertIn(b"manual.svg",self.story.read_bytes())

        # 旧图不再被引用时，独占该路径的人工图要留下更新后的依赖。
        nested.write_text(svg('<image href="shared.png"/>'),encoding="utf8")
        change("round3")
        self.story.write_bytes(self.story.read_bytes().replace(b"original.svg",b"manual.svg"))
        restored=self.action("restore",uid="round3")
        self.assertEqual(("kept","still_referenced"),result(restored)["AR/figures/shared.png"])
        self.assertEqual(new,shared.read_bytes())
        self.assertEqual(before.replace(b"original.svg",b"manual.svg"),self.story.read_bytes())

    def test_installed_update_example_is_actionable(self):
        """页面只教意见怎么写，后几步照回件里的样板填。"""
        page=self.root/"doc/extensions/devops/base/skills/story/phases/update.md"
        [inputs]=[json.loads(body) for body in re.findall(r"\x60\x60\x60json\n(.*?)\n\x60\x60\x60",page.read_text(encoding="utf8"),re.S)]
        self.story.write_text(DRAFT+"\n返回列表\n",encoding="utf8")
        extra="AR/attachments/清单.md"
        ready=self.action("inputs","--request",inputs["opinions"][0]["text"],data={**inputs,"targets":[STORY,extra]})
        self.assertEqual("author",ready["opinions"][0]["route"])
        [blank]=ready["decision_templates"]
        self.assertEqual({"index":0,"outcome":None,"reason":None},blank)
        self.assertEqual(["pending_decisions"],[b["reason"] for b in ready["apply_blocked_by"]])
        ready=self.action("feedback",data={**blank,"outcome":"accepted","reason":"仅统一名称，返回位置不变"})
        self.assertEqual(([],[]),(ready["decision_templates"],ready["apply_blocked_by"]))
        cand=self.home/ready["candidates"][STORY]
        cand.write_bytes(cand.read_bytes().replace("返回列表".encode(),"返回清单".encode()))
        applied=self.action("apply")
        self.assertEqual(([STORY],"open"),(applied["applied_files"],applied["status"]),applied)
        close={rel:{"kept":"这次不需要清单"} for rel in applied["close_template"]}
        self.assertEqual([extra],list(close))
        result=self.action("close",data=close)
        self.assertEqual(({STORY:sha(cand)},"closed"),(result["ownedAfter"],result["status"]))
        self.assertTrue(result["usage"]["recorded"])
        self.assertFalse((self.home/"AR/story-src/publish.json").exists())

    def test_s12_partial_close_ownership_conflict_deletion_and_idempotent_close(self):
        """补件期间别人改的不归本轮；缺一件不结案不记账；重收不重计；删掉又被人重建的不再删。"""
        extra = "AR/attachments/notes.md"
        notes = self.home/extra
        self.action("inputs", "--request", "同步正文和附件", uid="split", data={"targets": [STORY, extra]})
        partial = self.apply_story(self.story.read_text(encoding="utf8").replace("200", "300"), uid="split")
        self.assertEqual("open", partial["status"])
        self.assertEqual([extra], list(partial["close_template"]))
        self.assertEqual(0, self.rounds())
        human = self.story.read_text(encoding="utf8") + "\n人工补充的独有约束。\n"
        self.story.write_text(human, encoding="utf8")
        self.put(extra, "补充材料正文\n", "split")
        done = self.action("apply", uid="split")
        self.assertEqual(([extra], "closed"), (done["applied_files"], done["status"]), done)
        self.assertEqual(human, self.story.read_text(encoding="utf8"))
        self.assertEqual(sha(self.candidate(uid="split")), done["ownedAfter"][STORY])
        self.assertEqual("merged_with_human_edits", done["preservedExternal"][STORY]["mode"])
        self.assertEqual(1, self.rounds())
        self.assertEqual("closed", self.action("close", uid="split", data={})["status"])
        self.assertEqual(1, self.rounds())

        # 删除先记本轮所有，后来被人按原名重建：不结案，写明 kept 才放行，重建的那份原样留着
        obsolete = self.home/"AR/figures/obsolete.png"
        obsolete.parent.mkdir(parents=True, exist_ok=True)
        obsolete.write_bytes(b"old-asset-bytes")
        gone = "AR/figures/obsolete.png"
        self.action("inputs", "--request", "退场旧图并改正文", uid="del1", data={"targets": [STORY, gone]})
        step = self.action("apply", uid="del1", data={"deletes": [gone]})
        self.assertEqual(([gone], "open"), (step["applied_files"], step["status"]))
        self.assertFalse(obsolete.exists())
        obsolete.write_bytes(b"human-recreated-bytes")
        step = self.apply_story(human.replace("300", "400"), uid="del1")
        self.assertEqual("open", step["status"])
        self.assertTrue(step["close_template"][gone]["live_changed"])
        self.assertEqual(b"human-recreated-bytes", obsolete.read_bytes())
        done = self.action("close", uid="del1", data={gone: {"kept": "有人按原名放回来了，先留着"}})
        self.assertEqual("closed", done["status"], done)
        self.assertNotIn(gone, done["ownedAfter"])
        self.action("restore", uid="del1")
        self.assertEqual(b"human-recreated-bytes", obsolete.read_bytes())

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
        detail, unused, part = (f"AR/figures/{n}" for n in ("detail.svg", "unused.svg", "part.png"))
        self.action("inputs", "--request", "更新限额并新增详图与草图", uid="fence1", data={"targets": [STORY, detail, unused, part]})
        self.put(part, (REPO_ROOT/"test/cases/car-key-sharing/visual-sources/key-card-detail.png").read_bytes(), "fence1")
        self.put(detail, svg('<image href="part.png"/>'), "fence1")
        self.put(unused, svg(), "fence1")
        self.assertEqual("closed", self.apply_story(before_bytes.replace("单日上限 200".encode(), "单日上限 300".encode()), uid="fence1")["status"])
        # 人在尾段后追加仅通过普通 Markdown 链接（非 ![]）指向 detail.svg 的说明
        self.story.write_bytes(self.story.read_bytes() + "\n\n补充阅读入口：[详图](figures/detail.svg)\n".encode("utf8"))
        restored = self.action("restore", uid="fence1")
        self.assertEqual("partially_restored", restored["status"])
        self.assertEqual({detail, part}, {f["path"] for f in restored["files"] if f.get("reason") == "still_referenced"})
        self.assertEqual([True, False, True], [(self.home/p).is_file() for p in (detail, unused, part)])
        self.assertEqual(before_bytes + "\n\n补充阅读入口：[详图](figures/detail.svg)\n".encode("utf8"), self.story.read_bytes())
        self.assertFalse((self.home/"AR/story-src/publish.json").exists())

    def test_rework_r12_external_missing_version_and_editable_views_attachments(self):
        # 1) 外来批注缺 64 位 version 即使锚点相同也必须标冲突并交 original_request；顶层有 base 而行上漏写 external 时同样如此
        self.talk().settle()
        base = self.root / "reviewed-base.md"
        base.write_text(self.story.read_text(encoding="utf8"), encoding="utf8")
        for uid, flag in (("ext-novers", {"external": True}), ("ext-noflag", {})):
            facts = self.full("--request", "核对外来意见", uid=uid, data={"base": "reviewed-base.md",
                "opinions": [{"text": "改文案", "anchor": "最新余额", "kind": "wording", **flag}]})
            self.assertEqual("original_request", facts["opinions"][0]["route"], facts["opinions"])
            self.assertIn("缺被评版", facts["opinions"][0]["conflict"] or "", facts["opinions"])

        # 2) 本轮一件都没写过时，撤回保留未知改动且不落账
        self.action("inputs", "--request", "未交回即撤回", uid="unconfirmed-rst", data={"targets": [STORY]})
        unknown_edit = self.story.read_text(encoding="utf8") + "\n外部未确认改动。\n"
        self.story.write_text(unknown_edit, encoding="utf8")
        blocked = self.action("restore", uid="unconfirmed-rst", ok=False)
        self.assertEqual(("restore_blocked", "no_after_evidence"), (blocked["status"], blocked["files"][0]["reason"]), blocked)
        self.assertEqual(unknown_edit, self.story.read_text(encoding="utf8"), "未知改动不得被自动覆盖")
        self.assertEqual(0, self.rounds())

        # 3) AR/story-src/views/** 与 AR/attachments/** 可作为 update 合法编辑目标
        targets = [STORY, "AR/story-src/views/flow.png", "AR/attachments/spec.md"]
        self.assertEqual(targets, self.action("inputs", "--request", "同步图预览与附件", uid="views-att", data={"targets": targets})["targets"])

        # 4) 写过附件而没结案，正文有认不清是谁的改动：附件退回，正文原样保留
        part = "AR/attachments/part.md"
        att = self.home / part
        att.parent.mkdir(parents=True, exist_ok=True)
        att.write_text("before-part\n", encoding="utf8")
        self.action("inputs", "--request", "部分交件测试", uid="partial-own", data={"targets": [STORY, part]})
        self.put(part, "after-part\n", "partial-own")
        self.assertEqual("open", self.action("apply", uid="partial-own")["status"])
        self.assertEqual("after-part\n", att.read_text(encoding="utf8"))
        self.story.write_text(self.story.read_text(encoding="utf8") + "\n人工未登记改稿。\n", encoding="utf8")
        undone = self.action("restore", uid="partial-own")
        self.assertEqual("partially_restored", undone["status"], undone)
        self.assertEqual({STORY: "kept", part: "reverted"}, {f["path"]: f["result"] for f in undone["files"]})
        self.assertIn("人工未登记改稿", self.story.read_text(encoding="utf8"), "未知人改必须原样保留")
        self.assertEqual("before-part\n", att.read_text(encoding="utf8"))

        # 5) 没打算动的已引用图在开轮以后被人换过：先列出，写明 kept 才能结案，图不归本轮
        shown = "AR/figures/publish/ref-only.svg"
        ref_svg = self.home / shown
        ref_svg.parent.mkdir(parents=True, exist_ok=True)
        picture = lambda text: f"<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 10 10'><text>{text}</text></svg>\n"
        ref_svg.write_text(picture("v1"), encoding="utf8")
        self.story.write_text(self.story.read_text(encoding="utf8") + "\n![参考图](figures/publish/ref-only.svg)\n", encoding="utf8")
        self.action("inputs", "--request", "仅改正文不动图", uid="asset-drift", data={"targets": [STORY]})
        ref_svg.write_text(picture("v2-outside-target"), encoding="utf8")
        drift = self.apply_story(self.story.read_text(encoding="utf8") + "\n正文小改。\n", uid="asset-drift")
        self.assertEqual("open", drift["status"], drift)
        self.assertTrue(drift["close_template"][shown]["outside"], drift)
        closed = self.action("close", uid="asset-drift", data={shown: {"kept": "设计那边换的，这轮不动"}})
        self.assertEqual("closed", closed["status"], closed)
        self.assertEqual([STORY], list(closed["ownedAfter"]))
        self.assertEqual("outside", closed["preservedExternal"][shown]["mode"])
        self.action("restore", uid="asset-drift")
        self.assertEqual(picture("v2-outside-target"), ref_svg.read_text(encoding="utf8"))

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
        # 材料还没定：只报盘点事实和下一句问话，不给业务差异
        self.assertFalse(inv["comparison"]["settled"])
        self.assertEqual((["pending_inbox"], []), ([c["kind"] for c in inv["comparison"]["changed"]], inv["comparison"]["unchanged"]))
        self.assertEqual("operation_origin_unavailable", inv["confirmation_handoff"]["reason"])
        self.assertIn("patch-note.md", inv["confirmation_handoff"]["facts"])
        self.assertTrue(any(p["path"] == "patch-note.md" for p in inv["comparison"]["pending_inbox"]), inv["comparison"])
        # 具名查询不存在编号仍精确报错
        invoke(self.root, "update", "--feature", self.feature, "--update-id", "absent-id", "--action", "status", ok=False)

        # 2) 先导入补料再一次 inputs 冻结，单在途给出 resume_point；多在途列差异且不猜单
        (self.home / "inbox" / ".classify.json").write_text(json.dumps({"patch-note.md": "AR"}, ensure_ascii=False), encoding="utf8")
        imp = self.talk().settle()
        self.assertTrue(imp.get("ok", True), imp)
        settled = invoke(self.root, "update", "--feature", self.feature, "--action", "status")
        self.assertTrue(settled["comparison"]["settled"])
        self.assertFalse(settled["comparison"]["has_prior_closed_baseline"])
        self.assertTrue(any("没有可对照的历史基线" in m for m in settled["comparison"]["missing_evidence"]), settled["comparison"])
        self.action("inputs", "--request", "合并补料", uid="u1", data={"targets": [STORY]})
        one_open = invoke(self.root, "update", "--feature", self.feature, "--action", "status")
        self.assertEqual("u1", one_open["resume_point"]["update_id"])
        self.assertEqual(1, len(one_open["open_updates"]))
        self.assertEqual([], one_open["comparison"]["pending_inbox"])

        self.action("inputs", "--request", "并发修改术语", uid="u2", data={"targets": [STORY]})
        two_open = invoke(self.root, "update", "--feature", self.feature, "--action", "status")
        self.assertIsNone(two_open["resume_point"])
        self.assertEqual({"u1", "u2"}, {r["update_id"] for r in two_open["open_updates"]})

        # 3) 关闭一轮后仅改引用图，并通过真实目录对接 init 产生系统回执（含回流与真实失败项，不预写 fetched.json），核 status 准确区分变化/不变/缺证
        fig = self.home / "AR/figures/flow.svg"
        fig.parent.mkdir(parents=True, exist_ok=True)
        fig.write_text("<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 10 10'><text>v1</text></svg>\n", encoding="utf8")
        self.story.write_text(self.story.read_text(encoding="utf8") + "\n![流程](figures/flow.svg)\n", encoding="utf8")
        self.action("inputs", "--request", "挂图基线", uid="u3", data={"targets": [STORY]})
        self.action("close", uid="u3", data={STORY: {"kept": "建立基线"}})
        # 仅改动引用图，不动正文
        fig.write_text("<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 10 10'><text>v2</text></svg>\n", encoding="utf8")

        # 用随包的目录对接脚本，通过真实 init 生成系统批次回执（含 AR 交付回流与一项真实缺失/失败对照）
        sys_dir = self.root / "req-sys-s06"
        shutil.copytree(REPO_ROOT / "test/requirement-system", sys_dir)
        # 包装真实 story.js，在原真实返回基础上追加一项真实对端失败状态，验证不靠手写 fetched.json
        story_js = self.root / "doc/extensions/devops/adapters/scripts/story.js"
        real_js = story_js.with_name("story-real.js")
        story_js.rename(real_js)
        story_js.write_text(
            "const { spawnSync } = require('node:child_process');\n"
            "const path = require('node:path');\n"
            "module.exports = { identify: require('./story-real.js').identify };\n"
            "if (require.main === module) {\n"
            "const r = spawnSync(process.execPath, [path.join(__dirname, 'story-real.js'), ...process.argv.slice(2)], { encoding: 'utf8' });\n"
            "if (process.argv[2] === 'fetch' && r.stdout && r.stdout.trim().startsWith('{')) {\n"
            "  const d = JSON.parse(r.stdout);\n"
            "  d.delivery_return = true;\n"
            "  d.items = [...(d.items || []), { name: 'review-return.md', status: 'failed', note: '远端接口超时' }];\n"
            "  process.stdout.write(JSON.stringify(d));\n"
            "  process.exit(0);\n"
            "}\n"
            "process.stdout.write(r.stdout || ''); process.stderr.write(r.stderr || ''); process.exit(r.status ?? 1);\n}\n",
            encoding="utf8",
        )
        talk = MaterialTalk(self.root, self.feature, request=None, env={"STORY_REQUIREMENT_SYSTEM_DIR": str(sys_dir)})
        init_out = talk.take()
        receipt_rel = init_out["batch_receipt_path"]
        self.assertTrue(receipt_rel, init_out)
        talk.answer()
        self.assertFalse((self.home / "AR/story-src/fetched.json").exists(), "真实目录对接不得依赖旧 fetched.json")

        after_fig = invoke(self.root, "update", "--feature", self.feature, "--action", "status", "--receipt", receipt_rel)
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
        c_same = self.action("close", uid="ret-same", data={STORY: {"kept": "维持原判未改稿"}})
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
        # 交现场摘要不带 kept -> 不能把异段人改认领为本轮写后归属
        claim_denied = self.action("close", uid="ret-other", ok=False, data={STORY: {"sha256": sha(self.story)}})
        self.assertEqual("open", claim_denied["status"])
        self.assertEqual({}, claim_denied["ownedAfter"])
        # 带 kept 说明保留原段 -> 正常关闭且不认领 ownedAfter，保留异段人改；restore 阻断绝不清人改
        c_other = self.action("close", uid="ret-other", data={STORY: {"kept": "维持原段，保留异段人改"}})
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
        c_para = self.action("close", uid="ret-samepara", ok=False, data={STORY: {"kept": "误用旧决定"}})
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
        c_acc = self.apply_story(base_text.replace("单日上限 200 元。", "每日上限 200 元。"), uid="acc-ok")
        self.assertFalse(c_acc["opinions"][0]["pending"], "获准 accepted 改写同段不应误判失效")
        self.assertEqual("closed", c_acc["status"])
        self.assertEqual(sha(self.story), c_acc["ownedAfter"][STORY])
        self.assertTrue(c_acc["review_checks"]["local_closed_not_platform_accepted"])

    def test_s06_r02_same_second_material_swap_figure_ref_stability_and_restored_baseline_skip(self):
        """R02：同秒换件按摘要/版本检出、新增/取消图引用不跨轮重报、已撤回记录不充当关闭基线。"""
        inbox = self.home / "inbox"
        inbox.mkdir(parents=True, exist_ok=True)
        (inbox / "note.md").write_text("# 补料 v1\n原口径。\n", encoding="utf8")
        (inbox / ".classify.json").write_text(json.dumps({"note.md": "AR"}), encoding="utf8")
        invoke(self.root, "import", "--feature", self.feature)
        self.talk().settle()

        fig1 = self.home / "AR/figures/f1.svg"
        fig2 = self.home / "AR/figures/f2.svg"
        fig1.parent.mkdir(parents=True, exist_ok=True)
        fig1.write_text("<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 10 10'><text>f1</text></svg>\n", encoding="utf8")
        fig2.write_text("<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 10 10'><text>f2</text></svg>\n", encoding="utf8")
        self.story.write_text(DRAFT + "\n![图一](figures/f1.svg)\n", encoding="utf8")

        # 轮 1：仅在正文新增对既有图 f2.svg 的引用并关闭（不修改 f2 文件本身）
        self.action("inputs", "--request", "增加已有图引用", uid="r-fig1", data={"targets": [STORY]})
        c1 = self.apply_story(DRAFT + "\n![图一](figures/f1.svg)\n![图二](figures/f2.svg)\n", uid="r-fig1")
        self.assertEqual("closed", c1["status"])

        # 下轮只读 status：f1 与 f2 均记录在 closed_figures 中，绝不重报新增图
        st_clean = invoke(self.root, "update", "--feature", self.feature, "--action", "status")
        self.assertFalse(any(c["kind"] == "figure" for c in st_clean["comparison"]["changed"]), st_clean["comparison"])
        self.assertEqual(2, sum(1 for u in st_clean["comparison"]["unchanged"] if u["kind"] == "figure"))

        # 轮 2：取消对 f1.svg 的引用（但不删除磁盘文件），关闭后再查 status 不重报移除
        self.action("inputs", "--request", "取消旧图引用", uid="r-fig2", data={"targets": [STORY]})
        c2 = self.apply_story(DRAFT + "\n![图二](figures/f2.svg)\n", uid="r-fig2")
        self.assertEqual("closed", c2["status"])
        self.assertTrue(fig1.is_file())
        st_after_unrefs = invoke(self.root, "update", "--feature", self.feature, "--action", "status")
        self.assertFalse(any(c["kind"] == "figure" for c in st_after_unrefs["comparison"]["changed"]), st_after_unrefs["comparison"])

        # 同秒换件并导入：即使与 closed_at 在同一秒内，材料快照对比仍按 source_sha256 / version 精确检出变化
        (inbox / "note.md").write_text("# 补料 v2\n同秒换版新口径。\n", encoding="utf8")
        self.talk().settle()
        st_swap = invoke(self.root, "update", "--feature", self.feature, "--action", "status")
        self.assertTrue(any(c["kind"] == "material" and c["path"] == "note.md" for c in st_swap["comparison"]["changed"]), st_swap["comparison"])

        # 轮 3 关闭后撤回 -> 下一轮 status 基线回退到 r-fig2（跳过已 restored 的 r-fig3）
        self.action("inputs", "--request", "临时改词随后撤回", uid="r-fig3", data={"targets": [STORY]})
        self.apply_story(self.story.read_text(encoding="utf8") + "\n临时句。\n", uid="r-fig3")
        self.action("restore", uid="r-fig3")
        st_after_restore = invoke(self.root, "update", "--feature", self.feature, "--action", "status")
        self.assertEqual("r-fig2", st_after_restore["comparison"]["baseline"]["update_id"])

    def test_s06_r03_r04_r05_three_way_ownership_author_candidate_renumber_and_behavior_recheck(self):
        """甲段作者改、乙段别人改：合入与撤回都只动甲段；同段冲突零写入；候选里重排编号；保留原判的行为意见不要求回工程。"""
        import os, subprocess
        limit = lambda text: "单日上限 200 元。".replace("200 元", text)
        base = DRAFT + "\n### 10.1 限额规则\n单日上限 200 元。\n\n### 10.2 服务时间\n营业时间 09:00-18:00。\n"
        self.story.write_text(base, encoding="utf8")
        read = lambda: self.story.read_text(encoding="utf8")

        # 1) 交现场摘要认不成自己的；候选重入不被覆盖；合入保乙段，重复合入不再写
        request = ("inputs", "--request", "将单日上限改为 300 元")
        prep = self.action(*request, uid="merge")
        cand = self.home / prep["candidates"][STORY]
        self.assertEqual(base, cand.read_text(encoding="utf8"))
        human = base.replace("09:00-18:00", "08:30-20:00")
        self.story.write_text(human, encoding="utf8")
        claimed = self.action("close", uid="merge", ok=False, data={STORY: {"sha256": sha(self.story)}})
        self.assertEqual(("open", {}), (claimed["status"], claimed["ownedAfter"]))
        self.assertEqual({"evidence": None, "observed_sha256": sha(self.story), "kept": None}, claimed["close_template"][STORY])
        edited = base.replace(limit("200 元"), limit("300 元"))
        self.put(STORY, edited, "merge")
        self.action(*request, uid="merge")
        self.assertEqual(edited, cand.read_text(encoding="utf8"))
        done = self.action("apply", uid="merge")
        merged = human.replace(limit("200 元"), limit("300 元"))
        self.assertEqual((merged, "closed"), (read(), done["status"]), done)
        self.assertEqual(sha(cand), done["ownedAfter"][STORY])
        self.assertEqual("merged_with_human_edits", done["preservedExternal"][STORY]["mode"])
        self.action("apply", uid="merge", ok=False)
        self.story.write_text(merged + "\n人工补充：节假日顺延。\n", encoding="utf8")
        self.assertEqual("restored", self.action("restore", uid="merge")["status"])
        self.assertEqual(human + "\n人工补充：节假日顺延。\n", read(), "只退甲段，乙段和后来新增的都逐字节保留")

        # 2) 同段冲突：一件都不写，列出第几段和双方内容，没有冲突标记
        self.story.write_text(base, encoding="utf8")
        fig = "AR/figures/only-new.svg"
        self.action("inputs", "--request", "改限额并补图", uid="conflict", data={"targets": [STORY, fig]})
        self.put(fig, "<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 10 10'/>\n", "conflict")
        theirs = base.replace(limit("200 元"), limit("500 元（人改）"))
        self.story.write_text(theirs, encoding="utf8")
        stopped = self.apply_story(edited, uid="conflict", ok=False)
        self.assertEqual(("apply_blocked", "live_changed"), (stopped["status"], stopped["reason"]), stopped)
        [clash] = stopped["live_changed"][0]["conflicts"]
        self.assertTrue(clash["live"].strip().endswith(limit("500 元（人改）")) and clash["candidate"].strip().endswith(limit("300 元")), clash)
        self.assertEqual(theirs, read())
        self.assertFalse((self.home/fig).exists())
        # 保留别人那一版：正文候选改回写前，只合入图；正文写明 kept，不归本轮
        only = self.apply_story(base, uid="conflict")
        self.assertEqual(([fig], [STORY]), (only["applied_files"], list(only["close_template"])))
        only = self.action("close", uid="conflict", data={STORY: {"kept": "保留对方的限额"}})
        self.assertEqual(({fig: sha(self.home/fig)}, "closed"), (only["ownedAfter"], only["status"]))

        # 3) 合并工具不可用时说明原因，零写入
        self.story.write_text(base, encoding="utf8")
        self.action("inputs", "--request", "无合并工具", uid="nogit")
        self.put(STORY, edited, "nogit")
        run = subprocess.run([shutil.which("node"), "doc/extensions/devops/base/skills/story/scripts/core/story-cli.mjs",
                              "update", "--feature", self.feature, "--update-id", "nogit", "--action", "apply", "--json"],
                             cwd=self.root, env={**os.environ, "PATH": ""}, capture_output=True, text=True, encoding="utf8")
        self.assertEqual((1, "merge_tool_failed"), (run.returncode, json.loads(run.stdout).get("reason")), run.stdout + run.stderr)
        self.assertEqual(base, read())

        # 4) 编号重复在写入前拦下；重排只动候选；合入后撤回只退作者改的部分
        misnum = DRAFT.replace("## 6. 功能说明\n返回首页立即请求，刷新中保留旧值。",
                               "## 6. 功能说明\n### 6.1 查询余额\n返回首页立即请求。\n\n### 6.2 展示余额\n刷新中保留旧值。") + "\n营业时间 09:00-18:00。\n"
        self.story.write_text(misnum, encoding="utf8")
        self.action("inputs", "--request", "补一节并改说明", uid="renum")
        broken = misnum.replace("返回首页立即请求。\n", "返回首页立即触发查询。\n\n### 6.1 等待提示\n查询中显示旧值。\n")
        wrong = self.apply_story(broken, uid="renum", ok=False)
        self.assertEqual("story_check_failed", wrong["reason"], wrong)
        self.assertTrue(any("编号" in p for p in wrong["problems"]), wrong)
        fixed = self.action("prepare", "--renumber", uid="renum")["renumber_applied"]
        self.assertTrue(fixed["applied"] and fixed["changed"], fixed)
        self.assertEqual(misnum, read(), "重排只改候选")
        renumbered = self.candidate(uid="renum").read_text(encoding="utf8")
        self.assertIn("### 6.3 展示余额", renumbered)
        self.story.write_text(misnum.replace("09:00-18:00", "07:00-22:00"), encoding="utf8")
        self.assertEqual("closed", self.action("apply", uid="renum")["status"])
        self.assertEqual(renumbered.replace("09:00-18:00", "07:00-22:00"), read())
        self.action("restore", uid="renum")
        self.assertEqual(misnum.replace("09:00-18:00", "07:00-22:00"), read())

        # 5) 关闭后同一段又被人改过：没有别的可退，完整保留
        self.story.write_text(base, encoding="utf8")
        self.action("inputs", "--request", "改单日上限", uid="later")
        self.apply_story(edited, uid="later")
        self.story.write_text(theirs, encoding="utf8")
        kept = self.action("restore", uid="later", ok=False)
        self.assertEqual(("restore_blocked", "conflict"), (kept["status"], kept["files"][0]["result"]))
        self.assertEqual(theirs, read())

        # 6) 行为意见裁定保留原判，不要求回工程复核
        self.story.write_text(base, encoding="utf8")
        self.talk().settle()
        (self.root / "owner-ruling.md").write_text("经架构与产品确认维持原单日 200 元上限。\n", encoding="utf8")
        self.full("--request", "核查是否调整单日上限", uid="hold",
                  data={"opinions": [{"text": "是否把单日上限提高到 500", "anchor": "单日上限 200 元", "kind": "behavior"}]})
        self.action("feedback", uid="hold", data={"index": 0, "outcome": "retained", "reason": "维持原限额", "authority": "owner-ruling.md"})
        rounds = self.rounds()
        hold = self.action("close", uid="hold", data={STORY: {"kept": "维持原行为不变"}})
        self.assertEqual("closed", hold["status"], hold)
        self.assertFalse(hold["review_checks"]["needs_engineering_recheck"])
        self.assertEqual("no_draft_edit_retained", hold["review_checks"]["outcome_category"])
        self.assertEqual(rounds, self.rounds(), "全部保留原样不加一轮")

    def test_who_owns_the_draft_decides_where_it_is_edited(self):
        """没有请求照常改；在办的交回原请求；写候选期间才受理的也拦下；查不清只备候选；办完的可以连续润色。"""
        text = self.story.read_text(encoding="utf8")
        read = lambda: self.story.read_text(encoding="utf8")
        def polish(uid, old, new, ok=True):
            opened = self.action("inputs", "--request", "润色", uid=uid, ok=ok)
            return self.apply_story(read().replace(old, new), uid=uid) if ok else opened
        elsewhere = {"output_root": "doc/features/OTHER", "locator": None}
        working = {"publication": {"complete": False}, "request": {"complete": False, "next_action": "resume_active"}, "owner_run": {"feature": "example", "run_id": "r1"}}

        # 别处的在办请求，稿件字节相同也不相干
        managed_story(self.root, "OTHER", self.story, **working, **elsewhere)
        self.assertEqual("closed", polish("plain", "200 元", "210 元")["status"])
        # 在办的那张主体另有名字，外部单号是本单
        held = managed_story(self.root, "example", self.story, locator=self.feature, **working)["request_file"]
        before = self.files()
        back = polish("held", "210 元", "220 元", ok=False)
        self.assertEqual(("not_opened", "owned_by_request", held), (back["status"], back["reason"], back["request_file"]), back)
        self.assertEqual(before, self.files())

        # 开轮时没有请求，写候选期间有人受理
        use_host_replies(self.root, requests=[], delivery=[])
        self.action("inputs", "--request", "润色", uid="late")
        held = managed_story(self.root, self.feature, self.story, **working)["request_file"]
        live = read()
        late = self.apply_story(live.replace("210 元", "230 元"), uid="late", ok=False)
        self.assertEqual(("owned_by_request", held, "resume_active"), (late["reason"], late["request_file"], late["next_action"]), late)
        self.assertEqual(live, read())
        self.assertIn("230 元", self.candidate(uid="late").read_text(encoding="utf8"), "候选留着交过去")

        # 查不清：能开轮、写候选，不写现稿；恢复后原编号直接合入
        use_host_replies(self.root, requests={"status": "unavailable", "reason": "索引读不了", "recovery": "重跑查询"}, delivery=[])
        ready = self.action("inputs", "--request", "润色", uid="dark")
        self.assertEqual([("owner_unverified", "索引读不了", "重跑查询")], [(b["reason"], b["query"], b["recovery"]) for b in ready["apply_blocked_by"]])
        self.assertEqual("owner_unverified", self.apply_story(live.replace("210 元", "240 元"), uid="dark", ok=False)["reason"])
        self.assertEqual(live, read())
        use_host_replies(self.root, requests=[], delivery=[])
        self.assertEqual("closed", self.action("apply", uid="dark")["status"])

        # 还有归档待办就没办完；只做核验的办完了不再占着稿；宿主没给出结论的按核不清
        for over, owner in (({"publication": {"complete": True, "archive_pending": True}, "request": {"complete": True}}, "request"),
                            ({"publication": {"complete": False}, "request": {"complete": False, "next_action": "verification_completed"}}, "free"),
                            ({"publication": {"complete": False}, "request": {"complete": None, "next_action": None}}, "unknown")):
            managed_story(self.root, self.feature, self.story, **over)
            self.assertEqual(owner, invoke(self.root, "update", "--feature", self.feature, "--action", "status")["draft_owner"]["result"], over)

        # 受管运行办完、直办已交付：都能连续润色两次，手改过也一样
        sealed = {"publication": {"complete": True}, "request": {"complete": False, "next_action": "new_request"}, "owner_run": {"feature": "example", "run_id": "r1"}}
        managed_story(self.root, self.feature, self.story, **sealed)
        for uid, words in (("sealed1", ("元。", "元整。")), ("sealed2", ("元整。", "元。"))):
            self.assertEqual("closed", polish(uid, *words)["status"])
        direct = managed_story(self.root, self.feature, self.story, publication={"complete": True}, request={"complete": None, "next_action": None}, owner_run=None)
        signed = direct["publication"]["document"]
        self.assertEqual("closed", polish("direct1", "240", "250")["status"])
        released = {"publication": {"complete": False, "local_current": False, "document": signed}, "request": {"complete": False, "next_action": "new_request"}, "owner_run": None}
        managed_story(self.root, self.feature, self.story, **released)
        self.assertEqual("closed", polish("direct2", "250", "260")["status"])
        self.story.write_text(read() + "\n手改。\n", encoding="utf8")
        for uid, old, new in (("direct3", "260", "270"), ("direct4", "270", "280")):
            self.assertEqual("closed", polish(uid, old, new)["status"])
        self.assertIn("手改。", read())
        # 宿主改说原请求还没办完：现稿就是上一轮润色留下的那份字节，签收的也还是同一份稿，照样算在办，开轮、合入、撤回都不许
        self.action("inputs", "--request", "润色", uid="direct5")
        live = read()
        self.put(STORY, live.replace("280", "290"), uid="direct5")
        managed_story(self.root, self.feature, self.story, **{**released, "request": {"complete": False, "next_action": "resume_publication"}})
        kept = self.files()
        self.assertEqual("owned_by_request", self.action("apply", uid="direct5", ok=False)["reason"])
        self.assertEqual("owned_by_request", self.action("inputs", "--request", "润色", uid="direct6", ok=False)["reason"])
        undo = self.action("restore", uid="direct4", ok=False)
        self.assertEqual(("restore_blocked", "owned_by_request", "resume_publication"), (undo["status"], undo["reason"], undo["next_action"]), undo)
        self.assertEqual(kept, self.files())
        # 又有一张办完的请求也管着这份稿：先定沿哪一张办，指明以后原编号接着合入
        named = "doc/reports/request/later/component-design/request.json"
        both = [managed_story(self.root, self.feature, self.story, **released), managed_story(self.root, self.feature, self.story, request_file=named, **released)]
        use_host_replies(self.root, requests=[{k: d[k] for k in host_data("requests")["items"][0]} for d in both],
                         delivery=[{"when": {"request_file": d["request_file"]}, "reply": host_reply("delivery", d)} for d in both])
        torn = self.action("apply", uid="direct5", ok=False)
        self.assertEqual("owner_unverified", torn["reason"], torn)
        self.assertIn("--request-file", torn["recovery"])
        self.assertEqual(2, len(invoke(self.root, "update", "--feature", self.feature, "--action", "status")["host_context"]["candidates"]))
        self.assertEqual("owner_unverified", self.action("restore", uid="direct4", ok=False)["reason"])
        self.assertEqual(kept, self.files())
        self.assertEqual("closed", self.action("apply", "--request-file", named, uid="direct5")["status"])
        self.assertEqual("restored", self.action("restore", "--request-file", named, uid="direct5")["status"])
        self.assertEqual(live, read())
        # 已经了结、从没有成过稿的请求不占这份稿，读到的件也不受它限制；没有成稿位置但还在办、或核不清的照样占着
        live, never = read(), {"request_file": "doc/reports/request/bare/component-design/request.json", "output_root": None, "recorded_document_sha256": None}
        def beside(**bare):
            rows = [managed_story(self.root, self.feature, self.story, **released), managed_story(self.root, self.feature, self.story, **{**never, **bare})]
            use_host_replies(self.root, requests=[{k: d[k] for k in host_data("requests")["items"][0]} for d in rows],
                             delivery=[{"when": {"request_file": d["request_file"]}, "reply": host_reply("delivery", d)} for d in rows])
            out = invoke(self.root, "update", "--feature", self.feature, "--action", "status")
            return out["draft_owner"]["result"], out["host_context"]["ambiguous_request"]
        free = {"required": False, "complete": True, "document": None}
        self.assertEqual(("free", False), beside(publication=free, request={"complete": True}))
        self.assertEqual("closed", polish("bare1", "280", "281")["status"])
        self.assertEqual("closed", polish("bare2", "281", "280")["status"])
        self.assertEqual(("request", True), beside(publication={**free, "complete": False}, request={"complete": False, "next_action": "resume_active"}))
        self.assertEqual(("unknown", True), beside(publication={**free, "complete": False}, request={"complete": None, "next_action": None}))
        self.assertEqual(("free", False), beside(publication={**free, "complete": False}, request={"complete": False, "next_action": "resume_active"}, output_root="doc/reports/request/bare"))
        self.assertEqual(live, read())
        # 还有归档没了结、或写候选期间又有人受理，照样拦
        for over in ({"publication": {**released["publication"], "archive_pending": True}}, {"pending_operation_id": "op-1"}, {"pending_unknown_reason": "归档日志读不了"}):
            managed_story(self.root, self.feature, self.story, **{**released, **over})
            self.assertEqual("owned_by_request", polish("direct6", "280", "290", ok=False)["reason"], over)
            self.assertEqual(("restore_blocked", "owned_by_request"), tuple(self.action("restore", uid="direct4", ok=False)[k] for k in ("status", "reason")), over)
        managed_story(self.root, self.feature, self.story, **released)
        self.action("inputs", "--request", "润色", uid="direct7")
        managed_story(self.root, self.feature, self.story, request_file="doc/reports/request/next/component-design/request.json", **working)
        live = read()
        self.assertEqual("owned_by_request", self.apply_story(live.replace("280", "290"), uid="direct7", ok=False)["reason"])
        self.assertEqual(live, read())
        self.assertNotEqual(text, read())

    def test_a_candidate_written_from_changed_material_never_reaches_the_draft(self):
        shots = REPO_ROOT/"test/cases/car-key-sharing/visual-sources"
        old, new = [(shots/n).read_bytes() for n in ("accept-page.png", "key-card-detail.png")]
        design, picture = self.home/"SR/design.md", self.home/"SR/media/flow.png"
        picture.parent.mkdir(parents=True)
        picture.write_bytes(old)
        design.write_text("# 设计\n\n![流程](media/flow.png)\n\n![状态](media/state.png)\n", encoding="utf8")
        box = self.home/"inbox"
        box.mkdir()
        (box/"参考说明.md").write_text("# 参考\n第 3 章按这份写。\n", encoding="utf8")
        (box/".classify.json").write_text('{"参考说明.md": "SR"}', encoding="utf8")
        talk = self.talk()
        talk.settle()
        read = lambda: self.story.read_text(encoding="utf8")
        (self.root/"note.md").write_text("第 3 章照参考说明写。\n", encoding="utf8")
        def begin(uid):
            opened = self.full("--request", "按新材料改", uid=uid, data={"sources": ["note.md"]})
            self.assertEqual([], opened["apply_blocked_by"])
            self.put(STORY, read() + f"\n{uid} 的改动。\n", uid)
        def stopped(uid, key, image, reason):
            live = read()
            got = self.action("apply", uid=uid, ok=False)
            self.assertEqual("source_selection_changed", got["reason"], got)
            self.assertIn((key, image, reason), [(c["key"], c.get("image"), c["reason"]) for c in got["changed"]])
            self.assertEqual([got["reason"]], [b["reason"] for b in self.action("prepare", uid=uid)["apply_blocked_by"]])
            self.assertEqual(live, read())
        sd, flow = "direct:SR/design.md", (self.home/"SR/media/flow.png").relative_to(self.root).as_posix()

        # 同一批材料重复导入：原轮继续
        begin("same")
        talk.settle()
        self.assertEqual("closed", self.action("apply", uid="same")["status"])
        # 正文一字未改，只在原路径换图：没重跑导入和重跑过都拦下
        begin("swap")
        picture.write_bytes(new)
        stopped("swap", sd, flow, "随附图换过")
        self.assertEqual("source_selection_required", self.full("--request", "接着改", uid="next", data={"sources": ["note.md"]}, ok=False)["reason"])
        talk.settle()
        stopped("swap", sd, flow, "随附图换过")
        # 图被误删：恢复原图后原轮照常合入
        begin("lost")
        picture.unlink()
        stopped("lost", sd, flow, "随附图不在了")
        picture.write_bytes(new)
        self.assertEqual("closed", self.action("apply", uid="lost")["status"])
        # 原来缺的图补上了
        begin("filled")
        (picture.parent/"state.png").write_bytes(old)
        stopped("filled", sd, flow.replace("flow", "state"), "随附图补上了")
        talk.settle()
        # 改用途，再排除：字节都没变
        begin("usage")
        talk.settle({"overrides": [{"path": "local:参考说明.md", "usage": "publication_only"}]})
        stopped("usage", "local:参考说明.md", None, "用途由 engineering 改为 publication_only")
        begin("drop")
        talk.settle({"excluded": [{"path": "local:参考说明.md", "reason": "用户说别用了"}]})
        stopped("drop", "local:参考说明.md", None, "用途由 publication_only 改为 excluded")
        self.assertNotIn("drop 的改动", read())
        # 只改措辞的一轮不看材料
        (box/"新到.md").write_text("# 新到\n", encoding="utf8")
        self.action("inputs", "--request", "润色", uid="wording")
        self.assertEqual("closed", self.apply_story(read().replace("元。", "元整。"), uid="wording")["status"])

    def test_only_bytes_the_script_wrote_count_as_ours(self):
        """图和附件：别人先换过就整次不写；别人先放了同样字节也不算本轮的；写到一半的不认。"""
        flow, part, data = "AR/figures/publish/flow.svg", "AR/attachments/part.md", "AR/story-src/views/flow.json"
        picture = lambda text: f"<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 10 10'><text>{text}</text></svg>\n".encode()
        live = self.home/flow
        live.parent.mkdir(parents=True)
        start = self.story.read_bytes() + "\n![流程](figures/publish/flow.svg)\n".encode()
        def begin(uid, *targets):
            self.story.write_bytes(start)
            live.write_bytes(picture("B"))
            self.action("inputs", "--request", "改限额和图", uid=uid, data={"targets": [STORY, *targets]})
            self.put(STORY, start.replace(b"200", b"300"), uid)
            self.put(flow, picture("A"), uid)
        result = lambda out: {f["path"]: (f["result"], f.get("reason")) for f in out["files"]}

        begin("foreign", flow)
        live.write_bytes(picture("人改"))
        got = self.action("apply", uid="foreign", ok=False)
        self.assertEqual(("live_changed", [flow]), (got["reason"], [f["path"] for f in got["live_changed"]]))
        self.assertEqual((start, picture("人改")), (self.story.read_bytes(), live.read_bytes()))

        # 写前是 B，别人先换成与候选一样的 A：不写、不登记、不计改，撤回也不退回 B
        begin("twin", flow)
        live.write_bytes(picture("A"))
        got = self.action("apply", uid="twin")
        self.assertEqual(([STORY], [flow], "open"), (got["applied_files"], got["already_present"], got["status"]), got)
        self.assertEqual({flow: {"evidence": None, "observed_sha256": sha(live), "kept": None}}, got["close_template"])
        self.assertEqual("open", self.action("close", uid="twin", ok=False, data={flow: {"sha256": sha(live)}})["status"])
        done = self.action("close", uid="twin", data={flow: {"kept": "对方已换成同一张"}})
        self.assertEqual(([STORY], [flow]), (list(done["ownedAfter"]), done["review_checks"]["changed_by_others"]))
        undone = self.action("restore", uid="twin")
        self.assertEqual({STORY: ("reverted", None), flow: ("kept", "no_after_evidence")}, result(undone))
        self.assertEqual((start, picture("A")), (self.story.read_bytes(), live.read_bytes()))

        # 同样是 A，这次是脚本写的：重入不重写，补件期间别人改的都不归本轮
        begin("ours", flow, part)
        got = self.action("apply", uid="ours")
        self.assertEqual(({STORY, flow}, "open"), (set(got["applied_files"]), got["status"]))
        stamp = live.stat().st_mtime_ns
        self.assertEqual([], self.action("apply", uid="ours")["applied_files"])
        self.assertEqual(stamp, live.stat().st_mtime_ns)
        self.story.write_bytes(self.story.read_bytes().replace("仅显示本人账户。".encode(), "仅显示本人名下账户。".encode()))
        human = self.story.read_bytes()
        live.write_bytes(picture("后来人改"))
        self.put(part, "补来的附件\n", "ours")
        got = self.action("apply", uid="ours")
        self.assertEqual(([part], [flow], True), (got["applied_files"], list(got["close_template"]), got["close_template"][flow]["live_changed"]))
        self.assertEqual((human, picture("后来人改")), (self.story.read_bytes(), live.read_bytes()))
        done = self.action("close", uid="ours", data={flow: {"kept": "后来换过，保留"}})
        self.assertEqual({STORY, part}, set(done["ownedAfter"]))
        undone = result(self.action("restore", uid="ours"))
        self.assertEqual({STORY: ("reverted", None), flow: ("kept", "edited_after"), part: ("reverted", None)}, undone)
        self.assertEqual(human.replace(b"300", b"200"), self.story.read_bytes())

        # 写了一半、没有读回记录：现场等于候选也不认，不登记、不撤
        begin("half", flow)
        journal = self.home/"AR/story-src/updates/half/record.json"
        record = json.loads(journal.read_text(encoding="utf8"))
        after = record["before"][flow] | {"sha256": hashlib.sha256(picture("A")).hexdigest(), "bytes": base64.b64encode(picture("A")).decode()}
        record["applied"] = {flow: {"candidate_sha256": after["sha256"], "prior": record["before"][flow], "after": after, "live_sha256": after["sha256"], "confirmed": False, "at": "2026-01-01T00:00:00Z"}}
        journal.write_text(json.dumps(record), encoding="utf8")
        live.write_bytes(picture("A"))
        got = self.action("apply", uid="half")
        self.assertEqual(([STORY], [flow]), (got["applied_files"], got["already_present"]))
        self.assertIsNone(got["close_template"][flow]["evidence"])
        self.assertEqual(("kept", "no_after_evidence"), result(self.action("restore", uid="half"))[flow])

        # 两张图共用一份数据，后来的人又引用了第二张：撤回第一张时，共用的数据留着
        second = self.home/"AR/figures/publish/other.svg"
        begin("shared", flow, data, second.relative_to(self.home).as_posix())
        self.put(data, '{"steps": 2}\n', "shared")
        self.put(second.relative_to(self.home).as_posix(), picture("第二张"), "shared")
        self.assertEqual("closed", self.action("apply", uid="shared")["status"])
        self.story.write_bytes(self.story.read_bytes() + "\n![另一张](figures/publish/other.svg)\n".encode())
        undone = result(self.action("restore", uid="shared"))
        self.assertEqual(("reverted", "kept", "kept"), tuple(undone[p][0] for p in (flow, data, "AR/figures/publish/other.svg")), undone)
        self.assertTrue(second.is_file() and (self.home/data).is_file())

    def test_undo_takes_back_only_the_paragraph_this_round_wrote(self):
        first, view, retry = "确认后生效。", "首页查看。", "可重试一次。"
        page = lambda *rows: DRAFT + "\n" + "\n\n".join(rows) + "\n"
        author = "确认前仅为待生效，确认后生效。"
        def round_(uid):
            self.story.write_text(page(first, view, retry), encoding="utf8")
            self.action("inputs", "--request", "写清生效条件", uid=uid)
            self.story.write_text(page(first, view, "可重试三次。"), encoding="utf8")
            self.assertEqual("closed", self.apply_story(page(author, view, retry), uid=uid)["status"])
        round_("four")
        self.story.write_text(page(author, "在“我的”页查看。", "可重试三次。"), encoding="utf8")
        self.assertEqual("restored", self.action("restore", uid="four")["status"])
        self.assertEqual(page(first, "在“我的”页查看。", "可重试三次。"), self.story.read_text(encoding="utf8"))
        again = self.action("restore", uid="four")
        self.assertEqual(("restored", []), (again["status"], again["restored"]), "重复撤回不再写")
        # 作者那一段后来又被别人改过：保留现场，列为冲突；没有别的可退
        round_("five")
        mixed = page("以短信为准。", view, "可重试三次。")
        self.story.write_text(mixed, encoding="utf8")
        got = self.action("restore", uid="five", ok=False)
        self.assertEqual(("restore_blocked", "conflict"), (got["status"], got["files"][0]["result"]))
        self.assertEqual(mixed, self.story.read_text(encoding="utf8"))

    def test_undo_asks_who_owns_the_draft_before_it_writes(self):
        """独立改过又结案的稿后来被受管请求接手：撤回和合入守同一条线，不能绕过归属盖掉在办的稿。"""
        before, first = self.story.read_text(encoding="utf8"), sha(self.story)
        after = before.replace("200 元", "210 元")
        self.action("inputs", "--request", "润色", uid="old")
        self.assertEqual("closed", self.apply_story(after, uid="old")["status"])
        kept = self.files()
        pending = {"publication": {"complete": True, "archive_pending": True}, "request": {"complete": True}}
        held = managed_story(self.root, self.feature, self.story, **pending)["request_file"]
        self.assertEqual("owned_by_request", self.action("inputs", "--request", "再改", uid="new", ok=False)["reason"])
        for replies, reason in ((None, "owned_by_request"), ({"requests": {"status": "unavailable", "reason": "索引读不了", "recovery": "重跑查询"}}, "owner_unverified")):
            with self.subTest(reason):
                if replies:
                    use_host_replies(self.root, **replies)
                got = self.action("restore", uid="old", ok=False)
                self.assertEqual(("restore_blocked", reason, []), (got["status"], got["reason"], got["restored"]), got)
                self.assertEqual([(STORY, first)], [(w["path"], w["restore_sha256"]) for w in got["would_restore"]])
                self.assertEqual(kept, self.files(), "拦下时改了现稿或原记录")
        self.assertEqual("owner_unverified", got["reason"])
        # 请求办完，原编号照样能退
        self.assertEqual(held, managed_story(self.root, self.feature, self.story, publication={"complete": True}, request={"complete": True})["request_file"])
        self.assertEqual("restored", self.action("restore", uid="old")["status"])
        self.assertEqual(before, self.story.read_text(encoding="utf8"))

    def test_a_correction_after_opening_stops_the_round_even_when_nothing_on_disk_moved(self):
        """V11：开轮后用户说撤掉一份材料，还没重新导入，磁盘和选用记录都没变：不能照旧合入，也不能另开一轮。"""
        box = self.home/"inbox"
        box.mkdir()
        (box/"参考说明.md").write_text("# 参考\n", encoding="utf8")
        (box/".classify.json").write_text('{"参考说明.md": "SR"}', encoding="utf8")
        (self.root/"note.md").write_text("照参考说明写。\n", encoding="utf8")
        talk = self.talk()
        talk.settle()
        good, live = list(talk.told), self.story.read_text(encoding="utf8")
        def host(reply=None):
            """已选定的那句答复，宿主现在怎么说。"""
            use_host_replies(self.root, interaction=[{**row, "reply": reply} if reply and row["when"].get("reply_ref") else row for row in good])
        self.full("--request", "按材料改", uid="r1", data={"sources": ["note.md"]})
        self.put(STORY, live + "\n新增一句。\n", "r1")
        for status, reason in (("stale", "selection_corrected"), ("unavailable", "selection_unverified")):
            with self.subTest(status):
                host({"status": status, "reason": "用户后来说参考说明撤掉" if status == "stale" else "会话记录暂时读不到"})
                got = self.action("apply", uid="r1", ok=False)
                self.assertEqual(("apply_blocked", reason), (got["status"], got["reason"]), got)
                self.assertIn("不让用户重答", got["recovery"])
                self.assertEqual([reason], [b["reason"] for b in self.action("prepare", uid="r1")["apply_blocked_by"]])
                again = self.full("--request", "接着改", uid="r2", data={"sources": ["note.md"]}, ok=False)
                self.assertEqual(("not_opened", reason, None), (again["status"], again["reason"], again["confirmation_handoff"]["ask"]), again)
                self.assertEqual(live, self.story.read_text(encoding="utf8"))
                # 只改措辞的一轮不看材料选择
                if status == "stale":
                    self.action("inputs", "--request", "润色", uid="wording")
                    self.assertEqual([], self.action("prepare", uid="wording")["apply_blocked_by"])
        # 读口恢复、答复仍有效：同一轮接着合入，不再问用户
        host()
        self.assertEqual("closed", self.action("apply", uid="r1")["status"])
        # 开着一轮时用户主动撤掉材料并已重新导入：旧候选不能合入，新一轮按更正后的选择开，凭据是那句话
        live = self.story.read_text(encoding="utf8")
        self.full("--request", "按材料改", uid="r3", data={"sources": ["note.md"]})
        self.put(STORY, live + "\n再加一句。\n", "r3")
        self.assertTrue(talk.tell("参考说明撤掉", {"excluded": [{"path": "local:参考说明.md", "reason": "用户撤掉", "quote": "参考说明撤掉"}]})["confirmation"]["applied"])
        got = self.action("apply", uid="r3", ok=False)
        self.assertEqual(("source_selection_changed", ["local:参考说明.md"]), (got["reason"], [c["key"] for c in got["changed"]][:1]), got)
        self.assertEqual(live, self.story.read_text(encoding="utf8"))
        fresh = self.full("--request", "按材料改", uid="r4", data={"sources": ["note.md"]})
        self.assertEqual(("statement", talk.fact["data"]["message_ref"]), (fresh["selection"]["basis"], fresh["selection"]["message_ref"]))
        self.put(STORY, live + "\n再加一句。\n", "r4")
        self.assertEqual("closed", self.action("apply", uid="r4")["status"])

    def test_another_round_with_the_same_materials_does_not_vouch_for_this_one(self):
        """A 轮选定材料后用户更正过；B 是另一次委托，恰好选了同样的件，答复有效。A 的候选仍按 A 自己那句话核，不借 B 的。"""
        box = self.home/"inbox"
        box.mkdir()
        (box/"参考说明.md").write_text("# 参考\n", encoding="utf8")
        (box/".classify.json").write_text('{"参考说明.md": "SR"}', encoding="utf8")
        (self.root/"note.md").write_text("照参考说明写。\n", encoding="utf8")
        live = self.story.read_text(encoding="utf8")
        read = lambda: self.story.read_text(encoding="utf8")
        def begin(ref, uid):
            talk = MaterialTalk(self.root, self.feature, request=None, ref=ref)
            talk.turn = {"A": 0, "B": 5}[uid]
            talk.settle()
            self.action("inputs", "--operation-ref", ref, "--request", "按材料改", uid=uid, data={"sources": ["note.md"]})
            self.put(STORY, {"A": read().replace("200 元", "210 元"), "B": read() + "\nB 轮的一句。\n"}[uid], uid)
            return talk
        a = begin("s1#uA", "A")
        b = begin("s1#uB", "B")
        told = lambda reply: [{**r, "reply": reply} if reply and r["when"].get("reply_ref") else r for r in a.told] + b.told
        fact = a.fact["data"]
        mine = {"kind": "interaction", "plugin_id": "devops", "subject_ref": self.feature, "operation_ref": "s1#uA", "basis": "reply", "question_ref": fact["question_ref"], "reply_ref": fact["reply_ref"]}
        for reply, reason in (({"status": "stale", "reason": "用户后来说参考说明撤掉"}, "selection_corrected"),
                              ({"status": "unavailable", "reason": "会话记录暂时读不到"}, "selection_unverified"),
                              ({"status": "invalid", "reason": "这句话说的不是本单"}, "selection_unverified"),
                              (host_reply("interaction", {**fact, "origin_ref": "s1#uB"}), "selection_unverified")):
            with self.subTest(reply["status"]):
                use_host_replies(self.root, interaction=told(reply))
                for name in ("prepare", "apply"):
                    got = self.action(name, uid="A", ok=name == "prepare")
                    self.assertEqual([reason], [x["reason"] for x in got.get("apply_blocked_by", [got])], got)
                    self.assertEqual(mine, host_queries(self.root, "interaction")[-1])
                self.assertEqual(live, read())
        # B 自己的那轮不受影响；A 的答复恢复可核以后，A 用原编号接着合入
        use_host_replies(self.root, interaction=told({"status": "stale", "reason": "用户后来说参考说明撤掉"}))
        self.assertEqual("closed", self.action("apply", uid="B")["status"])
        self.assertEqual("s1#uB", host_queries(self.root, "interaction")[-1]["operation_ref"])
        use_host_replies(self.root, interaction=told(None))
        self.assertEqual("closed", self.action("apply", uid="A")["status"])
        self.assertEqual(live.replace("200 元", "210 元") + "\nB 轮的一句。\n", read())

    def test_first_update_compares_with_what_was_delivered_and_later_ones_with_what_was_handled(self):
        """第一次更新拿原请求交付过的材料作基线；开轮以后才导入的件不算这一轮处理过。"""
        from test_figure_view import svg
        box = self.home/"inbox"
        box.mkdir()
        rule, extra = b"# \xe8\xa7\x84\xe5\x88\x99 v1\n", "# 供写稿\n".encode()
        (box/"规则.md").write_bytes(rule)
        (box/"参考.md").write_bytes(extra)
        (box/"新件.md").write_bytes("# 后来补的\n".encode())
        (box/".classify.json").write_text(json.dumps({n: "SR" for n in ("规则.md", "参考.md", "新件.md")}), encoding="utf8")
        out = self.root/"out/batch"
        out.mkdir(parents=True)
        digest = lambda b: "sha256:" + hashlib.sha256(b).hexdigest()
        (out/"materialization.json").write_text(json.dumps({"items": [{"source_ref": "x", "origin": {"name": "规则.md", "sha256": digest(rule)}}]}), encoding="utf8")
        (out/"参考.md").write_bytes(extra)
        chart = "AR/figures/chart.svg"
        (self.home/chart).parent.mkdir(parents=True)
        (self.home/chart).write_text(svg(), encoding="utf8")
        answer = lambda *signed: managed_story(self.root, self.feature, self.story, publication={"complete": True}, request={"complete": True}, source_refs=[f"{self.home.relative_to(self.root).as_posix()}/{r}" for r in signed],
                      external_source={"plugin_id": "devops", "locator": self.feature, "material_sources": [], "missing_materials": [], "materialization": "out/batch/materialization.json", "publication_sources": [{"path": "out/batch/参考.md", "sha256": hashlib.sha256(extra).hexdigest()}]})
        answer(chart)
        talk = self.talk()
        talk.settle({"overrides": [{"path": "local:参考.md", "usage": "publication_only"}]})
        def materials():
            rows = invoke(self.root, "update", "--feature", self.feature, "--action", "status", "--operation-ref", "s1#u1")["comparison"]
            return rows, *[{r["path"] for r in rows[k] if r["kind"] == "material"} for k in ("changed", "unchanged")]
        got, changed, same = materials()
        self.assertEqual(({"新件.md"}, {"规则.md", "参考.md"}), (changed, same), got)
        self.assertTrue(got["baseline"]["exists"] and got["baseline"]["request_file"], got["baseline"])

        (self.root/"note.md").write_text("补一句。\n", encoding="utf8")
        opened = self.full("--request", "按补件改", uid="r1", data={"sources": ["note.md"]})
        self.assertEqual({r["path"]: r["reason"] for r in got["changed"]}, {r["path"]: r["reason"] for r in opened["comparison"]["changed"]}, "两个入口用同一份盘点")
        self.assertEqual("closed", self.apply_story(self.story.read_text(encoding="utf8") + "\n补一句。\n\n![图表](figures/chart.svg)\n", uid="r1")["status"])
        self.assertEqual((set(), {"规则.md", "参考.md", "新件.md"}), materials()[1:])
        # 上次的图也是比较依据，能不能读仍看这张请求：签入的照常比出变化；没签入的不读，说明没有比较，不报成移除
        (self.home/chart).write_text(svg("<text>换过</text>"), encoding="utf8")
        for signed, changes in (((chart,), ["引用图或资源内容已变化"]), ((), [])):
            answer(*signed)
            got = materials()[0]
            self.assertEqual(changes, [r["reason"] for r in got["changed"] if r["kind"] == "figure"], got)
            self.assertEqual(not signed, any(chart in m and "没有读" in m for m in got["missing_evidence"]), got["missing_evidence"])
        # 润色这一轮开着时又导入了一件：结案不把它记成处理过
        self.action("inputs", "--request", "润色", uid="r2")
        (box/"半路.md").write_text("# 半路到\n", encoding="utf8")
        (box/".classify.json").write_text(json.dumps({n: "SR" for n in ("规则.md", "参考.md", "新件.md", "半路.md")}), encoding="utf8")
        talk.settle()
        self.apply_story(self.story.read_text(encoding="utf8").replace("补一句。", "补一句话。"), uid="r2")
        self.assertEqual({"半路.md"}, materials()[1])

    def test_legacy_records_and_returned_drafts_are_compared_without_guessing(self):
        """旧记录没存引用图就说缺，不猜；自己交出去又原样传回的稿不算新意见；新到的评审回稿算一次。"""
        self.talk().settle()
        ret_dir = self.home / "AR/story-src/system/batch-r3"
        ret_dir.mkdir(parents=True, exist_ok=True)
        (ret_dir / "AR-design.md").write_text("# 回流审阅稿\n无新改动。\n", encoding="utf8")
        ret_sha, folder = sha(ret_dir / "AR-design.md"), ret_dir.relative_to(self.root).as_posix()
        review = self.home / "AR/review/out/v2/comments.md"
        review.parent.mkdir(parents=True)
        review.write_text("限额写错了\n", encoding="utf8")
        (ret_dir / ".batch-receipt.json").write_text(json.dumps({
            "schema": 1, "feature": self.feature, "mode": "system", "delivery_return": True, "missing": [],
            "items": [{"role": "AR", "ticket": self.feature, "name": "AR-design.md", "status": "fetched",
                       "original_path": f"{folder}/AR-design.md", "original_sha256": ret_sha}],
            "reviews": [{"path": review.relative_to(self.root).as_posix(), "status": "fetched", "sha256": sha(review)}],
        }), encoding="utf8")
        legacy = self.home / "AR/story-src/updates/zz-legacy"
        legacy.mkdir(parents=True, exist_ok=True)
        record = {
            "feature": self.feature, "update_id": "zz-legacy", "status": "closed", "closed_at": "2026-01-01T00:00:00Z",
            "input": {"request": "旧记录", "targets": [STORY], "sources": [], "opinions": [], "base": None},
            "before": {STORY: {"sha256": "0" * 64, "bytes": ""}}, "ownedAfter": {STORY: {"sha256": sha(self.story), "bytes": ""}},
            "originalAssets": [], "closed_story_sha256": sha(self.story),
            "closed_materials": {"digest": "d", "items": [{"id": f"system:AR:{self.feature}", "key": "AR-design.md", "kind": "system", "version": 1,
                                                          "usage": "delivery_return", "source_sha256": ret_sha, "reading_sha256": ret_sha}]}}
        (legacy / "record.json").write_text(json.dumps(record), encoding="utf8")
        def compare():
            return invoke(self.root, "update", "--feature", self.feature, "--action", "status", "--receipt", f"{folder}/.batch-receipt.json")["comparison"]
        kinds = lambda rows: {r["kind"]: r.get("sha256") or r.get("current_sha256") for r in rows if r["kind"].endswith("_return")}
        first = compare()
        self.assertTrue(any("zz-legacy" in m and "引用图" in m for m in first["missing_evidence"]), first)
        self.assertEqual({"delivery_return": ret_sha}, kinds(first["unchanged"]), first)
        self.assertEqual({"review_return": sha(review)}, kinds(first["changed"]), first)
        # 办过一轮的回稿不再当新的
        (legacy / "record.json").write_text(json.dumps({**record, "incoming": {"x": {"sha256": sha(review), "bytes": ""}}}), encoding="utf8")
        again = compare()
        self.assertEqual({}, kinds(again["changed"]), again)
