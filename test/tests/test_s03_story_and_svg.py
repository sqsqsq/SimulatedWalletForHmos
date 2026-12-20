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
              const author = bundle.bindings.find(b=>b.enabled && b.id==='story-write-knowledge');
              const archive = bundle.bindings.find(b=>b.enabled && b.id==='story-archive-action');
              const scope = {
                outputRoot: 'doc/features/F1',
                document: 'doc/features/F1/' + author.document,
                declarations: [],
                domains: [{ owner: 'design-publication-author', kind: 'artifact', match: 'exact', path: 'doc/features/F1/' + author.document, source: 'test' }],
                sources: [author.absPath],
              };
              const guard = utils('design-publication').publicationWriteGuard(
                { projectRoot, frameworkRoot, blueprintId: 'F1', requestFile: 'doc/reports/request/F1/component-design/request.json' },
                scope, [author.absPath], []
              );
              console.log(JSON.stringify({domains:guard.resolution.domains,document:author.document,archive_doc:archive?.document ?? null}));
            """,str(story))
            self.assertEqual(["doc/features/F1/AR/story.md"],[d["path"] for d in guard["domains"]])
            self.assertEqual("AR/story.md",guard["document"])
            self.assertIsNone(guard["archive_doc"])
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
                       return {ok:true,started:true,output:'{"status":"ready"}',preSnapshot:guard.pre,postSnapshot};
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
                self.assertEqual([
                    "doc/features/compact-title-change/AR/story.md",
                    "doc/features/compact-title-change/AR/story-src/figures",
                    "doc/features/compact-title-change/AR/story-src/views",
                    "doc/features/compact-title-change/AR/figures/local",
                    "doc/features/compact-title-change/AR/figures/publish",
                    "doc/features/compact-title-change/AR/figures/original",
                    "doc/features/compact-title-change/AR/attachments",
                ], observed["issued"]["writable"])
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

    def test_s09_story_policy_adoption_conflict_trivial_and_rule_invalidation(self):
        """S09：默认关闭企业规则、显式启用后按前缀/规模/意图判必交与拒稿冲突、规则原件改动失效缓存及直出微型单。"""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "proj"
            consumer(root)
            git_init_excluding_framework(root)
            home = Path(tmp) / "host"
            session = home / "projects" / "offline.jsonl"
            session.parent.mkdir(parents=True)
            msgs = [
                ("m_ar_unspec", "按特别简单流程处理 AR90006 余额刷新"),
                ("m_ar_none", "按特别简单流程处理 AR90006，不要写 Story"),
                ("m_area_unspec", "按特别简单流程修复 area-picker 文案，参考 AR90006"),
                ("m_arx_small", "按小型流程处理 ARX 逻辑"),
                ("m_med_unspec", "按中型流程重构 local-medium 模块"),
                ("m_unk_local", "调整 local-unknown 提示文案"),
            ]
            session.write_text(
                "\n".join(json.dumps({
                    "type": "user", "uuid": uid, "sessionId": "offline", "cwd": str(root),
                    "timestamp": "2026-12-01T12:00:00Z", "message": {"role": "user", "content": text},
                }, ensure_ascii=False) for uid, text in msgs) + "\n",
                encoding="utf8",
            )
            with patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": str(home)}):
                # 1) 默认关闭 story-policy：AR90006 unspecified 不产生企业规则强制要求
                before_enable = native(root, r"""
                  const api = utils("automatic-request");
                  const pub = utils("design-publication");
                  (async () => {
                    const prep = await api.prepareDesignRequestWithSource({
                      projectRoot, frameworkRoot, blueprintId: "AR90006", sessionRef: args[0] + "#m_ar_unspec",
                      fixedScale: "trivial", designIntent: { user_id: "m_ar_unspec", publication: "unspecified" }
                    });
                    const rf = path.relative(projectRoot, prep.requestFile).split(path.sep).join("/");
                    await pub.prepareDesignPublication({ projectRoot, frameworkRoot, blueprintId: "AR90006", requestFile: rf });
                    const desc = pub.describeDesignPublication({ projectRoot, frameworkRoot, blueprintId: "AR90006", requestFile: rf });
                    console.log(JSON.stringify({ rf, desc }));
                  })();
                """, str(session))
                self.assertIsNone(before_enable["desc"].get("rule") if before_enable["desc"] else None)

                # 2) 原生显式启用 story-policy 后验证全套矩阵与规则出处失效
                harness = root / "framework" / "harness"
                ts_reg = str(harness / "node_modules" / "ts-node" / "register" / "transpile-only")
                en = subprocess.run(
                    ["node", "-r", ts_reg, str(harness / "scripts" / "extension.ts"),
                     "enable", "--project-root", str(root), "--ability", "devops", "--binding", "story-policy"],
                    cwd=str(harness), capture_output=True, text=True, encoding="utf8",
                )
                self.assertEqual(0, en.returncode, en.stdout + en.stderr)

                matrix = native(root, r"""
                  const api = utils("automatic-request");
                  const pub = utils("design-publication");
                  const readPub = rf => JSON.parse(fs.readFileSync(path.join(projectRoot, path.dirname(rf), "publication.json"), "utf8"));
                  (async () => {
                    async function runCase(bpId, uid, fixedScale, publication, extra = {}) {
                      const prep = await api.prepareDesignRequestWithSource({
                        projectRoot, frameworkRoot, blueprintId: bpId, sessionRef: args[0] + "#" + uid,
                        ...(fixedScale ? { fixedScale } : {}),
                        designIntent: { user_id: uid, publication }, ...extra
                      });
                      const rf = path.relative(projectRoot, prep.requestFile).split(path.sep).join("/");
                      await pub.prepareDesignPublication({ projectRoot, frameworkRoot, blueprintId: bpId, requestFile: rf });
                      return { rf, state: readPub(rf) };
                    }
                    const arTrivial = await runCase("AR90006", "m_ar_unspec", "trivial", "unspecified");
                    const arNone = await runCase("AR90006-none", "m_ar_none", "trivial", "none");
                    const areaLocal = await runCase("area-picker", "m_area_unspec", "trivial", "unspecified");
                    const arxSmall = await runCase("ARX", "m_arx_small", "small", "unspecified");
                    const medLocal = await runCase("local-medium", "m_med_unspec", "medium", "unspecified");

                    // 仅改规则出处 svg.md 必须令缓存 decision.input_sha256 失效并重算
                    const beforeHash = arTrivial.state.decision.input_sha256;
                    const svgDoc = path.join(projectRoot, "doc/extensions/devops/base/skills/story/reference/svg.md");
                    const origSvg = fs.readFileSync(svgDoc, "utf8");
                    fs.writeFileSync(svgDoc, origSvg + "\n<!-- rule-ref-change -->\n", "utf8");
                    await pub.prepareDesignPublication({ projectRoot, frameworkRoot, blueprintId: "AR90006", requestFile: arTrivial.rf });
                    const afterHash = readPub(arTrivial.rf).decision.input_sha256;
                    fs.writeFileSync(svgDoc, origSvg, "utf8");

                    // 直接微型单交纯正文 {"status":"ready"}，因未接 story-review 保留待审 waiting
                    const delivered = await pub.deliverDesignPublication(
                      { projectRoot, frameworkRoot, blueprintId: "AR90006", requestFile: arTrivial.rf },
                      "direct",
                      async (instruction, guard) => {
                        const target = path.join(projectRoot, guard.resolution.domains[0].path);
                        fs.mkdirSync(path.dirname(target), { recursive: true });
                        fs.writeFileSync(target, args[1], "utf8");
                        const postSnapshot = utils("phase-write-boundary").capturePhaseInvocationSnapshot(guard.resolution, guard.options);
                        return { ok: true, started: true, output: '{"status":"ready"}', preSnapshot: guard.pre, postSnapshot };
                      }
                    );
                    console.log(JSON.stringify({ arTrivial, arNone, areaLocal, arxSmall, medLocal, beforeHash, afterHash, delivered }));
                  })();
                """, str(session), DRAFT)

                d_ar = matrix["arTrivial"]["state"]["decision"]
                self.assertEqual("local", d_ar["mode"])
                self.assertTrue(d_ar["rule"]["required"])
                self.assertTrue(d_ar["review_required"])
                d_none = matrix["arNone"]["state"]["decision"]
                self.assertTrue(d_none["rule"]["required"])
                self.assertIn("本单明确不要稿", d_none.get("reason", ""))
                d_area = matrix["areaLocal"]["state"]["decision"]
                self.assertEqual("none", d_area["mode"])
                self.assertFalse(d_area["rule"]["required"])
                self.assertFalse(d_area["review_required"])
                d_arx = matrix["arxSmall"]["state"]["decision"]
                self.assertEqual("local", d_arx["mode"])
                self.assertTrue(d_arx["rule"]["required"])
                d_med = matrix["medLocal"]["state"]["decision"]
                self.assertEqual("local", d_med["mode"])
                self.assertTrue(d_med["rule"]["required"])
                self.assertTrue(d_med["review_required"])
                self.assertNotEqual(matrix["beforeHash"], matrix["afterHash"])
                # S09 未装 story-review 时，review_required 必须保留原生等待，不能静默放行
                self.assertEqual("waiting", matrix["delivered"]["status"], matrix["delivered"])
                self.assertIn("独立审读", matrix["delivered"].get("reason", ""))
