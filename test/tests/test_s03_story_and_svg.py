"""真实发布写界下的十章初稿与本地结构校验。"""
import json
import subprocess
import tempfile
import unittest
import os
import shutil
import re
from unittest.mock import patch
from ext_workspace import git_init_excluding_framework
from pathlib import Path

from test_knowledge_task import BLUEPRINT, REPO_ROOT, consumer, native
import end_target

CLI = "doc/extensions/devops/base/skills/story/scripts/core/story-cli.mjs"
DRAFT = """# 余额刷新
## 1. 背景
用户返回首页时能看到最新余额。
## 2. 术语
余额为账户的可用金额。
## 3. 范围
仅显示本人账户。
## 4. 业务方案
首页向账户服务查询，服务返回后显示。
## 5. 业务流程
~~~mermaid
flowchart LR
 A[返回首页] --> B[刷新余额]
~~~
## 6. 功能说明
返回首页立即请求，刷新中保留旧值。
## 7. 异常与恢复
请求失败时提示并允许重试。
## 8. 验收
|编号|通过条件|
|---|---|
|AC-001|返回首页后显示最新余额|
## 9. 交付与上线
### 交付物
|交付物|给谁|用途|
|---|---|---|
|首页|账户用户|查看余额|
## 10. 附录
余额来自账户服务。
"""


def invoke(root, *args, ok=True):
    proc = subprocess.run(["node",CLI,*args,"--json"],cwd=root,capture_output=True,text=True,encoding="utf8")
    if (proc.returncode == 0) != ok:
        raise AssertionError(proc.stdout+proc.stderr)
    return json.loads(proc.stdout)


class StoryDraft(unittest.TestCase):
    def test_readonly_structure_and_local_observer(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            consumer(root)
            story = root/"doc/features/F1/AR/story.md"
            story.parent.mkdir(parents=True)
            guard = native(root, """
              const binding = bundle.bindings.find(b=>b.enabled && b.id==='story-archive-action');
              const author = bundle.bindings.find(b=>b.enabled && b.id==='story-write-knowledge');
              const guard = utils('design-publication').publicationWriteGuard({projectRoot},args[0],[author.absPath]);
              console.log(JSON.stringify({domains:guard.resolution.domains,document:binding.document}));
            """,str(story))
            self.assertEqual(["doc/features/F1/AR/story.md"],[d["path"] for d in guard["domains"]])
            self.assertEqual("AR/story.md",guard["document"])
            for source, problem in [(DRAFT,""),(DRAFT.replace("## 2. 术语","### 术语"),"章"),
                                    (DRAFT+"![缺图](absent.png)","absent.png"),
                                    (DRAFT.replace("AC-001","AC-002"),"AC-001")]:
                story.write_text(source,encoding="utf8")
                original = story.read_bytes()
                report = invoke(root,"check","--feature","F1","--acceptance",'["AC-001"]',ok=not problem)
                self.assertEqual(not problem,report["structure_ok"])
                self.assertFalse(report["review_verified"])
                self.assertEqual("decide_story_uncalled",report["decide_story"])
                self.assertIn(problem,str(report["problems"]))
                self.assertEqual(original,story.read_bytes())
                self.assertEqual([story],list(story.parent.rglob("*")))
            story.write_text(DRAFT,encoding="utf8")
            facts = end_target.observe(root,"doc/features","F1",{"kind":"story","delivery":"local"},case=None,story_build=CLI)
            self.assertTrue(facts["reached"],facts)
            self.assertFalse(facts["delivery"]["review_verified"])
            self.assertFalse(facts["delivery"]["acceptance_checked"])
            self.assertTrue(facts["delivery"]["acceptance_gap"])
            story.write_text("  ",encoding="utf8")
            self.assertFalse(end_target.story_delivery(root,"doc/features","F1",CLI)["ok"])

    def test_only_this_requests_formal_ids_reach_the_local_check(self):
        """用同一原请求绑定短设计，按绑定子集核实际稿，换版不借旧号。"""
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)/"proj"
            consumer(root)
            git_init_excluding_framework(root)
            home=Path(tmp)/'host'
            session=home/'projects'/'offline.jsonl'
            session.parent.mkdir(parents=True)
            session.write_text(json.dumps({"type":"user","uuid":"input","sessionId":"offline","cwd":str(root),
                "timestamp":"2026-12-01T12:00:00Z","message":{"role":"user","content":"按小型流程，空标题显示未命名，非空标题保持原样。交一份本地 Story。"}})+"\n",encoding="utf8")
            with patch.dict(os.environ,{"CLAUDE_CONFIG_DIR":str(home)}):
                observed=native(root,r"""
                  const feature="compact-title-change";
                  const abs = name=>path.join(projectRoot,name);
                  const api = utils("automatic-request");
                  const opts={projectRoot,frameworkRoot,blueprintId:feature};
                  (async()=>{
                   const prep = await api.prepareDesignRequestWithSource({...opts,sessionRef:args[0]+"#input",
                      designIntent:{user_id:"input",publication:"local"}});
                   if (prep.originGap) throw Error(prep.originGap);
                   const requestFile=path.relative(projectRoot,prep.requestFile).split(path.sep).join('/');
                   const {manifest} = utils("initial-design-delivery").prepareInitialDesignRun({
                     projectRoot,frameworkRoot,feature,adapter:"claude",requirement:"",sourceRequestFile:requestFile});
                   const bp=require('yaml').parse(read("framework/harness/schemas/examples/compact-blueprint.yaml"));
                   const owner=bp.design_views[0].nodes[0];
                   owner.acceptance.criteria.push({...owner.acceptance.criteria[0],id:"AC-2",description:"非空标题维持原样"});
                   owner.verification_refs.push("AC-2");
                   const item=prep.currentScopeItems[0];
                   bp.discovery.inputs.current_scope_items=prep.currentScopeItems;
                   bp.discovery.requirement_traceability[0].item_id=item.item_id;
                   bp.design_views[0].nodes[0].provenance.source_ref=item.source_ref;
                   bp.source_fingerprint=utils("blueprint-discovery").fingerprintBlueprintSources(bp);
                   const file=abs("doc/features/"+feature+"/blueprint/component-blueprint.yaml");
                   fs.mkdirSync(path.dirname(file),{recursive:true});
                   fs.writeFileSync(file,require("yaml").stringify(bp));
                   const projection=utils('blueprint-review-materialization').materializeBlueprintReview(projectRoot,feature,{}, {requireTrustedSources:true});
                   const binding=api.bindDesignRequestBlueprint({...opts,requestFile,acceptanceIds:["AC-1"]});
                   const publication=utils("design-publication");
                   let issued;
                   const result=await publication.deliverDesignPublication({...opts,requestFile},"direct",
                     async (instruction,guard)=>{
                       issued={instruction,writable:guard.resolution.domains.map(d=>d.path)};
                       fs.writeFileSync(abs(issued.writable[0]),args[1]);
                       const postSnapshot=utils("phase-write-boundary").capturePhaseInvocationSnapshot(guard.resolution,guard.options);
                       return {ok:true,started:true,preSnapshot:guard.pre,postSnapshot};
                     });
                   console.log(JSON.stringify({run:manifest.run_id,requestFile,ids:binding.acceptance_ids,
                     projection:projection.status,valid:publication.compactPublicationBound({...opts,requestFile}),
                     issued,result}));
                  })();
                """,str(session),DRAFT.replace("AC-001","AC-999"))
                self.assertTrue(observed["valid"],observed)
                self.assertEqual(["AC-1"],observed["ids"])
                feature="compact-title-change"
                self.assertIn("issued",observed,observed["result"])
                self.assertEqual(["doc/features/compact-title-change/AR/story.md"],observed["issued"]["writable"])
                instruction=observed["issued"]["instruction"]
                self.assertIn(observed["requestFile"],instruction)
                page=next(line.split("：")[-1].rstrip("。") for line in instruction.splitlines() if "story-write.md" in line)
                guide=root/page.split("。")[0]
                contract=guide.parent/re.search(r"\]\(([^)]+story-chapters.json)\)",guide.read_text(encoding="utf8"))[1]
                self.assertEqual(10,len(json.loads(contract.read_bytes())["chapters"]))
                folder=root/"doc/features"/feature
                story=folder/"AR/story.md"
                story.parent.mkdir(exist_ok=True)
                def observe(case=None):
                    return end_target.observe(root,"doc/features",feature,{"kind":"story","delivery":"local"},
                        case=case,story_build=CLI,run_id=observed["run"])
                self.assertEqual("local",observed["result"]["status"],observed["result"])
                self.assertIn(b"AC-999",story.read_bytes())
                stream=Path(tmp)/"events.jsonl"
                command="npm run check:component-blueprint -- --deliver-publication --blueprint "+feature+" --request-file "+observed["requestFile"]+" --json"
                stream.write_text(json.dumps({"type":"tool","tool_call_id":"publish","tool_name":"pwsh",
                    "tool_status":"completed","tool_input":{"command":command},"tool_output":json.dumps(observed["result"])})+"\n",encoding="utf8")
                run,batches=end_target.current_handoff(stream,feature)
                self.assertIsNone(run)
                direct=end_target.observe(root,"doc/features",feature,{"kind":"story","delivery":"local"},
                    case=None,story_build=CLI,batches=batches)
                self.assertTrue(direct["delivery"]["acceptance_checked"],direct["delivery"])
                self.assertFalse(direct["reached"])
                wrong=observe()
                self.assertFalse(wrong["reached"],wrong["delivery"])
                self.assertTrue(wrong["delivery"]["acceptance_checked"])
                self.assertIn("AC-1",str(wrong["missing"]))
                story.write_bytes(DRAFT.replace("AC-001","AC-1").encode())
                valid=observe()
                self.assertTrue(valid["reached"],valid["missing"])
                self.assertTrue(valid["delivery"]["acceptance_checked"])
                self.assertFalse(valid["delivery"]["review_verified"])
                foreign=observe({"blueprint_id":"wallet-balance-refresh"})
                self.assertFalse(foreign["delivery"]["acceptance_checked"])
                blueprint=folder/"blueprint/component-blueprint.yaml"
                blueprint.write_bytes(blueprint.read_bytes()+b"\n# next revision\n")
                stale=observe()
                self.assertTrue(stale["reached"])
                self.assertFalse(stale["delivery"]["acceptance_checked"])
                self.assertTrue(stale["delivery"]["acceptance_gap"])

    def test_full_design_uses_its_own_admitted_acceptance(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            consumer(root)
            folder=root/"doc/features"/BLUEPRINT
            story=folder/"AR/story.md"
            story.parent.mkdir(exist_ok=True)
            story.write_bytes(DRAFT.replace("AC-001","AC-999").encode())
            def local():
                return end_target.observe(root,"doc/features",BLUEPRINT,{"kind":"story","delivery":"local"},
                                          case=None,story_build=CLI)
            draft=local()
            self.assertTrue(draft["reached"])
            self.assertFalse(draft["delivery"]["acceptance_checked"])
            shutil.copyfile(REPO_ROOT/"demo/doc/module-catalog.yaml",root/"doc/module-catalog.yaml")
            issues=native(root,"""
              const {blueprint,canonicalPath}=utils('component-blueprint-path').loadCanonicalBlueprint(projectRoot,args[0]);
              const fp=utils('blueprint-discovery').fingerprintBlueprintSources(blueprint);
              fs.writeFileSync(canonicalPath,fs.readFileSync(canonicalPath,'utf8').replace(blueprint.source_fingerprint,fp));
              const checked=require('./scripts/check-component-blueprint').checkCanonicalComponentBlueprint(projectRoot,args[0]);
              console.log(JSON.stringify(checked.issues.filter(i=>i.severity==='BLOCKER')));
            """,BLUEPRINT)
            self.assertFalse(issues,issues)
            wrong=local()
            self.assertFalse(wrong["reached"],wrong)
            self.assertTrue(wrong["delivery"]["acceptance_checked"])
            self.assertIn("AC-001",str(wrong["missing"]))
            story.write_bytes(DRAFT.encode())
            valid=local()
            self.assertTrue(valid["reached"],valid["missing"])
            self.assertTrue(valid["delivery"]["acceptance_checked"])
            self.assertEqual(valid["blueprint"]["canonical_path"],valid["delivery"]["acceptance_source"])
