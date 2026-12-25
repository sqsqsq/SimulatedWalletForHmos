"""真实发布写界下的十章初稿与本地结构校验。"""
import base64
import hashlib
import json
import subprocess
import tempfile
import unittest
import yaml
import os
import shutil
import re
from unittest.mock import patch
from ext_workspace import git_init_excluding_framework, host_data, host_reply, as_candidate, managed_story, policy_review, set_binding, use_host_replies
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
### 9.1 交付物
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
            consumer(root, installed=True)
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

    def test_the_local_check_reports_without_touching_the_draft(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            consumer(root)
            story = root/"doc/features/F1/AR/story.md"
            story.parent.mkdir(parents=True)
            for source, problem in [(DRAFT,""),(DRAFT.replace("## 2. 术语","### 术语"),"章"),
                                    (DRAFT+"![缺图](absent.png)","absent.png"),
                                    (DRAFT.replace("AC-001","AC-002"),"AC-001")]:
                story.write_text(source,encoding="utf8")
                original = story.read_bytes()
                report = invoke(root,"check","--feature","F1","--acceptance",'["AC-001"]',ok=not problem)
                self.assertEqual(not problem,report["structure_ok"])
                self.assertFalse(report["review_verified"])
                self.assertEqual("not_provided",report["decide_story"])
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
            consumer(root, installed=True)
            git_init_excluding_framework(root)
            policy_review(root,False)  # 这里只核正式编号怎样送到检查，不带企业的独审要求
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
                   const runtimeDir=abs("doc/reports/compact-rt");
                   const result=await publication.deliverDesignPublication({...opts,requestFile},"direct",
                     async (instruction,guard)=>{
                       issued={instruction,writable:guard.resolution.domains.map(d=>d.path)};
                       fs.writeFileSync(abs(issued.writable[0]),args[1]);
                       const invId="compact-auth-1";
                       const repAbs=path.join(runtimeDir,"phases","design-publication-author",invId,"report.md");
                       fs.mkdirSync(path.dirname(repAbs),{recursive:true});
                       fs.writeFileSync(repAbs,'{"status":"ready"}',"utf8");
                       const reportRef=path.relative(projectRoot,repAbs).split(path.sep).join('/');
                       const postSnapshot=utils("phase-write-boundary").capturePhaseInvocationSnapshot(guard.resolution,guard.options);
                       return {ok:true,started:true,invokeId:invId,providerSessionId:"sess-compact-auth",reportRef,output:'{"status":"ready"}',preSnapshot:guard.pre,postSnapshot};
                     }, runtimeDir);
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
                bound={"kind":"compact","sha256":"a"*64,"acceptance_ids":["AC-1"]}
                def observe(case=None,basis=bound):
                    # 原请求绑定了哪几条由宿主说，短设计换版后宿主不再给依据
                    managed_story(root,feature,story,request_file=observed["requestFile"],basis=basis)
                    work=host_reply("activities",feature=feature,run_id=observed["run"],request_file=observed["requestFile"])
                    use_host_replies(root,activities=[{"when":{},"reply":work}])
                    with patch.dict(os.environ,as_candidate(root)):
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
                wrong=observe()
                with patch.dict(os.environ,as_candidate(root)):
                    direct=end_target.observe(root,"doc/features",feature,{"kind":"story","delivery":"local"},
                        case=None,story_build=CLI,batches=batches)
                self.assertTrue(direct["delivery"]["acceptance_checked"],direct["delivery"])
                self.assertFalse(direct["reached"])
                self.assertFalse(wrong["reached"],wrong["delivery"])
                self.assertTrue(wrong["delivery"]["acceptance_checked"])
                self.assertIn("AC-1",str(wrong["missing"]))
                story.write_bytes(DRAFT.replace("AC-001","AC-1").encode())
                valid=observe()
                self.assertTrue(valid["reached"],valid["missing"])
                self.assertTrue(valid["delivery"]["acceptance_checked"])
                self.assertFalse(valid["delivery"]["review_verified"])
                foreign=observe({"blueprint_id":"wallet-balance-refresh"},{"kind":"full","sha256":"b"*64})
                self.assertFalse(foreign["delivery"]["acceptance_checked"])
                stale=observe(basis=None)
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
            consumer(root, installed=True)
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
                # 1) 首装没有旧选择，强制政策直接生效；宿主管理员停用后不当作没有规则，停在原处并说清由谁恢复
                chosen=lambda: yaml.safe_load((root/"doc/extensions/manifest.yaml").read_text(encoding="utf8"))["plugins"]["devops"]["bindings"]["story-policy"]  # noqa: E731
                self.assertIs(True,chosen())
                set_binding(root, "story-policy", False)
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
                    console.log(JSON.stringify(JSON.parse(fs.readFileSync(path.join(projectRoot, path.dirname(rf), "publication.json"), "utf8"))));
                  })();
                """, str(session))
                self.assertIsNone(before_enable["decision"]["rule"])
                self.assertIn("story-policy 恢复", before_enable["decision"]["reason"])

                # 2) 重新启用 story-policy 后验证全套矩阵与规则出处失效
                set_binding(root, "story-policy")

                # 显式停用 story-review 以验证 S09/S11 约定：缺审读绑定时 review_required 保留原生等待
                set_binding(root, "story-review", False)
                matrix = native(root, r"""
                  const api = utils("automatic-request");
                  const pub = utils("design-publication");
                  const readPub = rf => JSON.parse(fs.readFileSync(path.join(projectRoot, path.dirname(rf), "publication.json"), "utf8"));
                  (async () => {
                    async function runCase(bpId, uid, fixedScale, publication, quote) {
                      const prep = await api.prepareDesignRequestWithSource({
                        projectRoot, frameworkRoot, blueprintId: bpId, sessionRef: args[0] + "#" + uid,
                        ...(fixedScale ? { fixedScale } : {}),
                        designIntent: { user_id: uid, publication, ...(quote ? { publication_quote: quote } : {}) }
                      });
                      const rf = path.relative(projectRoot, prep.requestFile).split(path.sep).join("/");
                      await pub.prepareDesignPublication({ projectRoot, frameworkRoot, blueprintId: bpId, requestFile: rf });
                      return { rf, state: readPub(rf) };
                    }
                    const arTrivial = await runCase("AR90006", "m_ar_unspec", "trivial", "unspecified");
                    const arNone = await runCase("AR90006-none", "m_ar_none", "trivial", "none", "不要写 Story");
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
                    const runtimeDir = path.join(projectRoot, "doc/reports/s09-rt");
                    const delivered = await pub.deliverDesignPublication(
                      { projectRoot, frameworkRoot, blueprintId: "AR90006", requestFile: arTrivial.rf },
                      "direct",
                      async (instruction, guard) => {
                        const target = path.join(projectRoot, guard.resolution.domains[0].path);
                        fs.mkdirSync(path.dirname(target), { recursive: true });
                        fs.writeFileSync(target, args[1], "utf8");
                        const invId = "s09-auth-1";
                        const repAbs = path.join(runtimeDir, "phases", "design-publication-author", invId, "report.md");
                        fs.mkdirSync(path.dirname(repAbs), { recursive: true });
                        fs.writeFileSync(repAbs, '{"status":"ready"}', "utf8");
                        const reportRef = path.relative(projectRoot, repAbs).split(path.sep).join("/");
                        const postSnapshot = utils("phase-write-boundary").capturePhaseInvocationSnapshot(guard.resolution, guard.options);
                        return { ok: true, started: true, invokeId: invId, providerSessionId: "sess-s09-auth", reportRef, output: '{"status":"ready"}', preSnapshot: guard.pre, postSnapshot };
                      },
                      runtimeDir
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
                self.assertIn("本单明确不要稿", d_none.get("reason", ""), matrix["arNone"])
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
                # 停用 story-review 时，review_required 必须保留原生等待，不能静默放行
                self.assertEqual("waiting", matrix["delivered"]["status"], matrix["delivered"])
                self.assertIn("独立审读", matrix["delivered"].get("reason", ""))

    def test_s11_structure_check_boundaries_and_native_independent_review_loop(self):
        """S11：精确编号边界、免刚性图/表/标题限制、退场旧 reader-review-task，以及原生独审否决→补证→复审→复用→仅换审读重审闭环。"""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "proj"
            consumer(root, installed=True)
            git_init_excluding_framework(root)
            base = root / "doc/extensions/devops/base"
            self.assertFalse((base / "hooks/shared/reader-review-task.mjs").exists())
            self.assertFalse((base / "rules/story-reader-rules.yaml").exists())
            self.assertTrue((base / "skills/story/phases/story-review.md").is_file())

            # 1) 结构检查边界：无流程图、无「### 交付物」、等义列表式验收可过；AC-1 不与 AC-10 或代码块内示例混认
            story = root / "doc/features/S11CHK/AR/story.md"
            story.parent.mkdir(parents=True)
            simple_story = """# 简单文案调整
## 1. 背景
把按钮旧文案改为新文案。
## 2. 术语
仅涉及主按钮文案。
## 3. 范围
只改首页主按钮。
## 4. 业务方案
直接更新按钮文案资源。
## 5. 业务流程
用户进入首页即可看到新文案，无多分支流程。
## 6. 功能说明
首页按钮展示新文案。
## 7. 异常与恢复
文案资源缺失时按默认兜底。
## 8. 验收
- AC-1：进入首页显示新文案，不显示旧文案。
## 9. 交付与上线
首页版本发布即生效。
## 10. 附录
无新增接口。
"""
            story.write_text(simple_story, encoding="utf8")
            ok_rep = invoke(root, "check", "--feature", "S11CHK", "--acceptance", '["AC-1"]')
            self.assertTrue(ok_rep["structure_ok"], ok_rep)
            self.assertEqual("not_provided", ok_rep["decide_story"])
            self.assertTrue(ok_rep["acceptance_checked"])

            # AC-10 不能冒充 AC-1
            story.write_text(simple_story.replace("AC-1", "AC-10"), encoding="utf8")
            bad_prefix = invoke(root, "check", "--feature", "S11CHK", "--acceptance", '["AC-1"]', ok=False)
            self.assertIn("AC-1", str(bad_prefix["problems"]))

            # 代码围栏中的 AC-1 不能冒充正式验收
            story.write_text(simple_story.replace("- AC-1：进入首页显示新文案，不显示旧文案。", "```text\nAC-1 示例\n```\n正文说明。"), encoding="utf8")
            bad_fence = invoke(root, "check", "--feature", "S11CHK", "--acceptance", '["AC-1"]', ok=False)
            self.assertIn("AC-1", str(bad_fence["problems"]))

            # 2) 原生独审闭环：先否决（双反例）→ 拒作者与读者同会话 → 原责任人补答 + 作者改稿 → 独立读者通过 → 重入零调用 → 只换 story-review.md 仅重审
            home = Path(tmp) / "host"
            session = home / "projects" / "offline.jsonl"
            session.parent.mkdir(parents=True)
            session.write_text(json.dumps({
                "type": "user", "uuid": "u1", "sessionId": "offline", "cwd": str(root),
                "timestamp": "2026-12-01T12:00:00Z",
                "message": {"role": "user", "content": "按特别简单流程调整 S11-REVIEW 提示文案，交一份本地 Story。"},
            }, ensure_ascii=False) + "\n", encoding="utf8")
            set_binding(root, "story-policy")
            (root / "owner-proof.md").write_text("原责任人核实：已确认补充例外说明。\n", encoding="utf8")

            with patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": str(home)}):
                loop = native(root, r"""
                  const api = utils("automatic-request");
                  const pub = utils("design-publication");
                  const wb = utils("phase-write-boundary");
                  (async () => {
                    const bpId = "AR-S11-REV";
                    const prep = await api.prepareDesignRequestWithSource({
                      projectRoot, frameworkRoot, blueprintId: bpId, sessionRef: args[0] + "#u1",
                      designIntent: { user_id: "u1", publication: "local" }
                    });
                    const rf = path.relative(projectRoot, prep.requestFile).split(path.sep).join("/");
                    const runtimeDir = path.join(projectRoot, "doc/reports/s11-rt");
                    const writeReport = (role, invId, text) => {
                      const p = path.join(runtimeDir, "phases", role, invId, "report.md");
                      fs.mkdirSync(path.dirname(p), { recursive: true });
                      fs.writeFileSync(p, text, "utf8");
                      return path.relative(projectRoot, p).split(path.sep).join("/");
                    };
                    let authorCalls = 0, verifierCalls = 0, draftBody = args[1];
                    let authorMode = "write";
                    const author = async (instruction, guard) => {
                      authorCalls++;
                      const invId = "auth-" + authorCalls;
                      const postSnapshotBefore = wb.capturePhaseInvocationSnapshot(guard.resolution, guard.options);
                      if (authorMode === "escalate_owner") {
                        const escalate = {
                          status: "needs_owner",
                          findings: [{ kind: "counterexample", problem: "原请求未明示例外场景", evidence: ["AR/story.md"], close_condition: "原责任人提供例外说明" }],
                        };
                        const reportRef = writeReport("design-publication-author", invId, JSON.stringify(escalate));
                        return {
                          ok: true, started: true, invokeId: invId, providerSessionId: "sess-author",
                          reportRef, output: JSON.stringify(escalate), preSnapshot: guard.pre, postSnapshot: postSnapshotBefore,
                        };
                      }
                      const target = path.join(projectRoot, guard.resolution.domains[0].path);
                      fs.mkdirSync(path.dirname(target), { recursive: true });
                      fs.writeFileSync(target, draftBody, "utf8");
                      const postSnapshot = wb.capturePhaseInvocationSnapshot(guard.resolution, guard.options);
                      const reportRef = writeReport("design-publication-author", invId, "authored " + authorCalls);
                      return {
                        ok: true, started: true, invokeId: invId, providerSessionId: "sess-author",
                        reportRef, output: '{"status":"ready"}', preSnapshot: guard.pre, postSnapshot,
                      };
                    };
                    let nextVerdict = {
                      status: "needs_owner",
                      findings: [
                        { kind: "counterexample", problem: "漏写异常恢复条件", evidence: ["AR/story.md#7"], close_condition: "补齐异常恢复说明" },
                        { kind: "counterexample", problem: "漏写例外场景", evidence: ["AR/story.md#6"], close_condition: "补齐例外说明" },
                      ],
                    };
                    let verifierSession = "";
                    const verifier = async (instruction, guard) => {
                      verifierCalls++;
                      const invId = "ver-" + verifierCalls;
                      const postSnapshot = wb.capturePhaseInvocationSnapshot(guard.resolution, guard.options);
                      const reportRef = writeReport("design-publication-verifier", invId, JSON.stringify(nextVerdict));
                      return {
                        ok: true, started: true, invokeId: invId, providerSessionId: verifierSession,
                        reportRef, output: JSON.stringify(nextVerdict), preSnapshot: guard.pre, postSnapshot,
                      };
                    };

                    // Round 0: 缺独立会话身份（空 providerSessionId）必须被拒（waiting）
                    verifierSession = "";
                    const noSess = await pub.deliverDesignPublication({ projectRoot, frameworkRoot, blueprintId: bpId, requestFile: rf }, "direct", author, runtimeDir, verifier);

                    // Round 1: 独立读者否决双反例 → 作者无权擅定原决定而带半稿上交 needs_owner
                    verifierSession = "sess-verifier";
                    authorMode = "escalate_owner";
                    const rejected = await pub.deliverDesignPublication({ projectRoot, frameworkRoot, blueprintId: bpId, requestFile: rf }, "direct", author, runtimeDir, verifier);

                    // Round 2: 原责任人补答 + 作者改稿 + 独立读者通过
                    authorMode = "write";
                    draftBody = args[1] + "\n补充异常恢复与例外说明。\n";
                    nextVerdict = { status: "ready", findings: [] };
                    const approved = await pub.deliverDesignPublication({
                      projectRoot, frameworkRoot, blueprintId: bpId, requestFile: rf,
                      publicationResponse: {
                        feedback_invoke_id: rejected.feedback_invoke_id,
                        explanation: "已按原件补齐两处说明",
                        evidence_refs: ["owner-proof.md"],
                      },
                    }, "direct", author, runtimeDir, verifier);
                    const comp = pub.readPublicationCompletion({ projectRoot, frameworkRoot, blueprintId: bpId, requestFile: rf });

                    // Round 3: 无变化重入零新增调用
                    const callsBeforeReuse = { authorCalls, verifierCalls };
                    const reused = await pub.deliverDesignPublication({ projectRoot, frameworkRoot, blueprintId: bpId, requestFile: rf }, "direct", author, runtimeDir, verifier);
                    const callsAfterReuse = { authorCalls, verifierCalls };

                    // Round 4: 仅改 story-review.md → 只重审、不重派作者
                    const revFile = path.join(projectRoot, "doc/extensions/devops/base/skills/story/phases/story-review.md");
                    fs.writeFileSync(revFile, fs.readFileSync(revFile, "utf8") + "\n<!-- review-rule-updated -->\n", "utf8");
                    const reReviewed = await pub.deliverDesignPublication({ projectRoot, frameworkRoot, blueprintId: bpId, requestFile: rf }, "direct", author, runtimeDir, verifier);
                    const callsAfterReviewOnly = { authorCalls, verifierCalls };

                    console.log(JSON.stringify({ noSess, rejected, approved, comp, reused, reReviewed, callsBeforeReuse, callsAfterReuse, callsAfterReviewOnly }));
                  })();
                """, str(session), simple_story)

                self.assertEqual("waiting", loop["noSess"]["status"], loop["noSess"])
                self.assertEqual("needs_owner", loop["rejected"]["status"], loop["rejected"])
                self.assertEqual(1, len(loop["rejected"]["findings"]))
                self.assertEqual("local", loop["approved"]["status"], loop["approved"])
                self.assertTrue(loop["comp"]["required"] and loop["comp"]["complete"], loop["comp"])
                self.assertEqual("local", loop["reused"]["status"])
                self.assertEqual(loop["callsBeforeReuse"], loop["callsAfterReuse"], "无变化重入必须零新增调用")
                self.assertEqual("local", loop["reReviewed"]["status"])
                self.assertEqual(loop["callsAfterReuse"]["authorCalls"], loop["callsAfterReviewOnly"]["authorCalls"], "仅改审读知识不得重派作者")
                self.assertEqual(loop["callsAfterReuse"]["verifierCalls"] + 1, loop["callsAfterReviewOnly"]["verifierCalls"], "仅改审读知识必须触发一次重审")

    def test_rework_r08_r10_policy_casing_titles_comments_and_code_placeholders(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            consumer(root)
            # R08: user_messages 精确还原 ARX17 大小写，非 AR 前缀 area-picker 保持免稿
            policy_res = native(root, r"""
              const url = require("node:url").pathToFileURL(path.join(projectRoot,
                "doc/extensions/devops/adapters/hooks/story-policy.mjs"));
              import(url).then(async ({ default: evaluateStoryPolicy }) => {
                const arRes = await evaluateStoryPolicy({
                  subject_id: "arx17",
                  scale: "trivial",
                  user_messages: [{ text: "请按常规需求处理 ARX17 的结算流程" }],
                  intent: { publication: "unspecified" },
                });
                const localRes = await evaluateStoryPolicy({
                  subject_id: "area-picker",
                  scale: "trivial",
                  user_messages: [{ text: "修复 area-picker 滚轮回弹" }],
                  intent: { publication: "unspecified" },
                });
                console.log(JSON.stringify({ arRes, localRes }));
              });
            """)
            self.assertTrue(policy_res["arRes"]["required"], policy_res["arRes"])
            self.assertIn("ARX17", policy_res["arRes"]["reason"], policy_res["arRes"])
            self.assertFalse(policy_res["localRes"]["required"], policy_res["localRes"])

            # R10: 等价章名放行；HTML 注释内验收号不计可见；围栏/行内代码模板语法不误判占位词
            story = root / "doc/features/R10CHK/AR/story.md"
            story.parent.mkdir(parents=True)
            equiv_draft = (
                DRAFT.replace("## 概览", "## 需求概览")
                .replace("## 验收", "## 验收口径")
                + "\n示例模板：`{{user_id}}`\n\n```handlebars\n<div>{{order_no}}</div>\n```\n"
            )
            story.write_text(equiv_draft, encoding="utf8")
            ok_equiv = invoke(root, "check", "--feature", "R10CHK", ok=True)
            self.assertTrue(ok_equiv["ok"], ok_equiv)

            # HTML 注释中的 <!-- AC-1 --> 不能通过 --acceptance 核查
            story.write_text(equiv_draft + "\n<!-- AC-1 -->\n", encoding="utf8")
            hidden_ac = invoke(root, "check", "--feature", "R10CHK", "--acceptance", '["AC-1"]', ok=False)
            self.assertIn("AC-1", str(hidden_ac["problems"]))

            # 裸正文占位词 {{TBD}} 依然被拦
            story.write_text(equiv_draft + "\n正文仍待补：{{TBD}}\n", encoding="utf8")
            bare_ph = invoke(root, "check", "--feature", "R10CHK", ok=False)
            self.assertTrue(any("占位" in p for p in bare_ph["problems"]), bare_ph["problems"])

            # R10 返修2: 第七章为空且第八章误标第七章标记时，不得复用第八章掩盖第七章为空
            mis_tagged = DRAFT.replace(
                "## 7. 异常与恢复\n请求失败时提示并允许重试。\n## 8. 验收",
                "## 7. 异常与恢复\n\n## 8. 验收\n<!-- story-build:chapter exceptions -->",
            )
            story.write_text(mis_tagged, encoding="utf8")
            bad_tag = invoke(root, "check", "--feature", "R10CHK", ok=False)
            self.assertFalse(bad_tag["structure_ok"], bad_tag)
            self.assertTrue(any("缺少正文" in p or "标记" in p for p in bad_tag["problems"]), bad_tag["problems"])

    def test_check_keeps_each_conclusion_apart(self):
        """V10：查过结构、有原请求、初稿、收件、独审和整单完成各说各的，一项变化不带动别的；几张请求都对得上时不猜。"""
        keys = ["review_history", "review_current", "local_current", "publication_complete", "request_complete"]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "proj"
            consumer(root)
            story = root / "doc/features/AR88100/AR/story.md"
            story.parent.mkdir(parents=True)
            story.write_text(DRAFT, encoding="utf8")
            request = "doc/reports/request/AR88100/component-design/request.json"

            solo = invoke(root, "check", "--feature", "AR88100")
            self.assertIsNone(solo["request_file"])
            self.assertEqual({"unknown"}, {row["state"] for row in solo["conclusions"]})
            self.assertTrue(any("没有原请求管着这份稿" in s for s in solo["unverified_scope"]), solo)

            def state(publication=None, request_state=None):
                managed_story(root, "AR88100", story, request_file=request, publication=publication or {}, request=request_state or {})
                got = invoke(root, "check", "--feature", "AR88100", "--request-file", request)
                self.assertTrue(got["structure_ok"], got)
                self.assertEqual(request, got["request_file"])
                self.assertFalse(any("没有原请求" in s for s in got["unverified_scope"]), got)
                self.assertEqual(keys, [row["key"] for row in got["conclusions"]])
                return [row["state"] for row in got["conclusions"]], "；".join(row["text"] for row in got["conclusions"])

            review = lambda verdict, current: {"required": True, "verdict": verdict, "current": current}
            accepted = {"review": review("ready", True)}
            rows = {
                "独审通过并完成": (accepted, {}, ["yes"] * 5, "当前版本已通过独立审读"),
                "只有整单没完": (accepted, {"complete": False, "next_action": "execute_signed_request"}, ["yes"] * 4 + ["no"], "整单未完成"),
                "只有整单不明": (accepted, {"complete": None}, ["yes"] * 4 + ["unknown"], "没有可核的整单结论"),
                "只有上传没核清": ({**accepted, "archive_pending": True, "complete": False}, {}, ["yes"] * 3 + ["no", "yes"], "有一次上传还没核清结果"),
                "收件后没审": ({"review": review(None, False), "complete": False}, {"complete": False}, ["unknown", "no", "yes", "no", "no"], "当前版本未审"),
                "审后换版": ({"review": review("ready", False), "local_current": False, "complete": False}, {"complete": False},
                          ["yes", "no", "no", "no", "no"], "针对之前的版本"),
                "只有初稿": ({"review": review(None, False), "preview_only": True, "local_current": False, "complete": False}, {"complete": False},
                         ["unknown", "no", "no", "no", "no"], "只有初稿，还没有正式收件"),
                "只要初稿已交": ({"preview_only": True, "local_current": False, "complete": True}, {}, ["unknown", "not_required", "no", "yes", "yes"], "本次只要初稿，已交"),
                "免稿": ({"required": False, "document": None, "local_current": False, "complete": True}, {},
                       ["unknown", "not_required", "not_required", "yes", "yes"], "本单免稿"),
                "只核收已有的稿": (accepted, {"target": "publication"}, ["yes"] * 5, "本单只核收已有的稿，已完成，没有施工要办"),
                "核收的稿后来又改了": ({"review": review("ready", False), "local_current": False}, {"complete": False, "target": "publication", "next_action": "new_request"},
                             ["yes", "no", "no", "yes", "no"], "原交付成立，后来的改动按新请求办"),
            }
            for name, (publication, whole, states, words) in rows.items():
                with self.subTest(name):
                    got, text = state(publication, whole)
                    self.assertEqual(states, got, text)
                    self.assertIn(words, text)

            row = host_data("requests")["items"][0]
            use_host_replies(root, requests=[{**row, "subject_id": "AR88100", "request_file": f"doc/reports/request/{n}/component-design/request.json"} for n in ("a", "b")])
            several = invoke(root, "check", "--feature", "AR88100", ok=False)
            self.assertEqual("ambiguous_request", several["error"]["rule"], several)
            self.assertEqual(2, len(several["candidates"]), several)

    def test_r8_3_8_4_chapters_guides_and_story_tool_scratch_helpers(self):
        """8.3/8.4：十章与七类附录查阅、写作/独审/图面指引，以及 story-tool 的写前与交前临时辅助（纯内存零扫盘、正式目录不触发、同扩展复制与 SVG 保留）。"""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "proj"
            consumer(root)
            base_story = root / "doc/extensions/devops/base/skills/story"
            chapters_doc = json.loads((base_story / "contracts/story-chapters.json").read_text(encoding="utf8"))
            self.assertEqual(10, len(chapters_doc["chapters"]))
            app_sections = chapters_doc["chapters"][9]["starter"]["sections"]
            self.assertEqual(7, len(app_sections), "第 10 章应提供 7 类可选查阅分项")
            write_md = (base_story / "phases/story-write.md").read_text(encoding="utf8")
            review_md = (base_story / "phases/story-review.md").read_text(encoding="utf8")
            svg_md = (base_story / "reference/svg.md").read_text(encoding="utf8")
            # 写作页的三种用法和图面页的一种都给出输入与输出；怎么用由下面真的调用来证明
            taught = lambda text: [yaml.safe_load(m.replace(":", ": ")) for m in re.findall(r'extension_tool\((\{.+\})\)$', text, re.M)]  # noqa: E731
            self.assertEqual([["<临时目录>/prewrite.md"], ["<正文>"], ["<临时目录>/precheck.json"]], [u["output"] for u in taught(write_md)])
            uses = taught(write_md) + taught(svg_md)
            self.assertEqual((4, {"story-local-tool"}, {"binding_id", "input", "output"}), (len(uses), {u["binding_id"] for u in uses}, set().union(*uses)))
            self.assertNotIn("extension_tool", review_md, "独立审读不运行命令")

            # 构造深层目录与受管 scratch_dir
            doc_rel = "work/deep/sub/AR/story.md"
            story_path = root / doc_rel
            story_path.parent.mkdir(parents=True)
            mat_dir = root / "doc/reports/request/DEEP/external-source/batch-1"
            mat_dir.mkdir(parents=True)
            read_md = mat_dir / "readable/prd.md"
            read_md.parent.mkdir(parents=True)
            read_md.write_text("# 产品原件\n\n单笔限额 100 元。\n", encoding="utf8")
            unpassed_md = mat_dir / "readable/unpassed.md"
            unpassed_md.write_text("# 未传入原件\n", encoding="utf8")
            mat_file = mat_dir / "requirement-source-materialization.json"
            mat_file.write_text(json.dumps({
                "artifact": "requirement-source-materialization@1",
                "blueprint_id": "DEEP",
                "component_id": "DEEP",
                "items": [
                    {
                        "item_id": "src-1", "kind": "requirement",
                        "source_ref": "doc/reports/request/DEEP/external-source/batch-1/readable/prd.md",
                        "source_revision": "v3",
                        "source_sha256": "sha256:" + "a" * 64,
                        "origin": {"name": "prd.docx", "sha256": "sha256:" + "b" * 64, "bytes": 1234},
                    },
                    {
                        "item_id": "src-2", "kind": "requirement",
                        "source_ref": "doc/reports/request/DEEP/external-source/batch-1/readable/unpassed.md",
                        "source_sha256": "sha256:" + "c" * 64,
                        "origin": {"name": "extra.docx", "sha256": "sha256:" + "d" * 64, "bytes": 567},
                    },
                ],
                "standalone_images": [
                    {"source": "ui.png", "path": "doc/reports/request/DEEP/external-source/batch-1/originals/ui.png", "sha256": "sha256:" + "e" * 64},
                ],
            }, ensure_ascii=False), encoding="utf8")
            req_file = root / "doc/reports/request/DEEP/component-design/request.json"
            req_file.parent.mkdir(parents=True)
            # 原请求里的编号不是依据，本次适用的编号、主体和外部来源由宿主随动作给出
            req_file.write_text(json.dumps({"blueprint_id": "DEEP", "blueprint_binding": {"acceptance_ids": ["AC-777"]}}), encoding="utf8")
            granted = {"subject_id": "DEEP", "acceptance": {"kind": "bound", "ids": ["AC-001", "AC-009"]}, "external_source": {
                "locator": "AR-DEEP", "materialization": "doc/reports/request/DEEP/external-source/batch-1/requirement-source-materialization.json",
                "missing_materials": [{"kind": "ui", "reason": "没有设计稿"}]}}
            scratch_rel = "doc/features/DEEP/runtime/phases/design-publication-author/inv1/scratch"
            (root / scratch_rel).mkdir(parents=True)

            # 磁盘上放一个未传入的 .mmd，用于证明纯内存自查绝不扫盘
            unpassed_mmd = root / "work/deep/sub/AR/story-src/figures/flow.mmd"
            unpassed_mmd.parent.mkdir(parents=True)
            unpassed_mmd.write_text("flowchart LR\nA-->B\n", encoding="utf8")
            story_with_fig = (
                DRAFT
                + "\n[产品原件](../../../../doc/reports/request/DEEP/external-source/batch-1/readable/prd.md)\n"
                + "\n![未传图](figures/missing-pic.png)\n"
                + "\n<!-- story-figure:flow:begin -->\n```mermaid\nflowchart LR\nA-->B\n```\n<!-- story-figure:flow:end -->\n"
            )
            story_path.write_text(story_with_fig, encoding="utf8")

            tool_url = (root / "doc/extensions/devops/base/hooks/blueprint/story-tool.mjs").resolve().as_uri()
            def call_tool(payload):
                probe = (
                    "const [url, raw] = process.argv.slice(1);\n"
                    "const { default: runTool } = await import(url);\n"
                    "const res = await runTool(JSON.parse(raw));\n"
                    "process.stdout.write(JSON.stringify(res));\n"
                )
                p = subprocess.run(
                    ["node", "--input-type=module", "-e", probe, tool_url, json.dumps(payload, ensure_ascii=False)],
                    cwd=root, capture_output=True, text=True, encoding="utf8", check=True,
                )
                return json.loads(p.stdout)

            # 1) Helper A：写前相对链接视图（跨深层目录计算精确相对路径，未传入文件标 unverified_not_in_input）
            r_prewrite = call_tool({
                **granted,
                "project_root": str(root),
                "output_root": "work/deep/sub",
                "document": doc_rel,
                "request_file": "doc/reports/request/DEEP/component-design/request.json",
                "scratch_dir": scratch_rel,
                "input": [
                    "doc/reports/request/DEEP/external-source/batch-1/requirement-source-materialization.json",
                    "doc/reports/request/DEEP/external-source/batch-1/readable/prd.md",
                    "doc/reports/request/DEEP/component-design/request.json",
                ],
                "output": [f"{scratch_rel}/my-links.md"],
                "allowed_writes": [],
            })
            self.assertEqual("success", r_prewrite["status"], r_prewrite)
            pw_text = (root / scratch_rel / "my-links.md").read_text(encoding="utf8")
            self.assertIn("../../../../doc/reports/request/DEEP/external-source/batch-1/readable/prd.md", pw_text)
            self.assertIn("verified_in_input", pw_text)
            self.assertIn("unverified_not_in_input", pw_text)
            self.assertIn("本次绑定的验收编号：`AC-001`、`AC-009`", pw_text)
            self.assertIn("外部单号：`AR-DEEP`", pw_text)
            self.assertIn("缺件记录：ui — 没有设计稿", pw_text)
            self.assertNotIn("AC-777", pw_text)
            # 未传入的 unpassed.md 只能标未传入，不得给已核链接
            self.assertNotIn("](../../../../doc/reports/request/DEEP/external-source/batch-1/readable/unpassed.md)", pw_text)

            # 2) Helper B：交前结构自查（纯内存、检出缺号 AC-009、未传图源/图片记 unverified_not_in_input 而不扫盘）
            r_check = call_tool({
                **granted,
                "project_root": str(root),
                "output_root": "work/deep/sub",
                "document": doc_rel,
                "request_file": "doc/reports/request/DEEP/component-design/request.json",
                "scratch_dir": scratch_rel,
                "input": [
                    doc_rel,
                    "doc/reports/request/DEEP/component-design/request.json",
                    "doc/reports/request/DEEP/external-source/batch-1/readable/prd.md",
                ],
                "output": [f"{scratch_rel}/self-check.json"],
                "allowed_writes": [],
            })
            self.assertEqual("success", r_check["status"], r_check)
            chk1 = json.loads((root / scratch_rel / "self-check.json").read_text(encoding="utf8"))
            self.assertFalse(chk1["ok"], chk1)
            self.assertTrue(any("AC-009" in p for p in chk1["problems"]), chk1)
            self.assertTrue(any(u.get("kind") == "figure_source" and u.get("id") == "flow" for u in chk1["unverified_not_in_input"]), chk1)
            self.assertTrue(any(u.get("kind") == "image" and "missing-pic.png" in u.get("target", "") for u in chk1["unverified_not_in_input"]), chk1)
            self.assertTrue(any(l.get("resolved", "").endswith("readable/prd.md") and l.get("ok") for l in chk1["checked_links"]), chk1)
            self.assertEqual(["AC-001", "AC-009"], chk1["acceptance_ids_checked"])
            sha_before_edit = chk1["checked_document_sha256"]

            # 查后改稿：新自查的 checked_document_sha256 立即改变
            story_path.write_text(story_with_fig + "\n修改一行。\n", encoding="utf8")
            r_check2 = call_tool({
                "project_root": str(root),
                "output_root": "work/deep/sub",
                "document": doc_rel,
                "scratch_dir": scratch_rel,
                "input": [doc_rel],
                "output": [f"{scratch_rel}/self-check-2.json"],
                "allowed_writes": [],
            })
            self.assertEqual("success", r_check2["status"], r_check2)
            chk2 = json.loads((root / scratch_rel / "self-check-2.json").read_text(encoding="utf8"))
            self.assertNotEqual(sha_before_edit, chk2["checked_document_sha256"])

            # 3) 不按文件名猜正文：传普通 .md 而不传签发 document -> 拒绝
            r_no_doc = call_tool({
                "project_root": str(root),
                "output_root": "work/deep/sub",
                "document": doc_rel,
                "scratch_dir": scratch_rel,
                "input": ["doc/reports/request/DEEP/external-source/batch-1/readable/prd.md"],
                "output": [f"{scratch_rel}/bad-check.json"],
                "allowed_writes": [],
            })
            self.assertEqual("waiting", r_no_doc["status"], r_no_doc)
            self.assertEqual("missing_story_document", r_no_doc["reason"])

            # 4) 同扩展名一对一（.md -> .md）在 scratch 内仍按原件同字节复制
            r_copy = call_tool({
                "project_root": str(root),
                "output_root": "work/deep/sub",
                "document": doc_rel,
                "scratch_dir": scratch_rel,
                "input": ["doc/reports/request/DEEP/external-source/batch-1/readable/prd.md"],
                "output": [f"{scratch_rel}/copied.md"],
                "allowed_writes": [],
            })
            self.assertEqual("success", r_copy["status"], r_copy)
            self.assertEqual(read_md.read_bytes(), (root / scratch_rel / "copied.md").read_bytes())

            # 页面上的四种写法换成真实路径后原样调用，都办得成
            read_rel, home = read_md.relative_to(root).as_posix(), "work/deep/sub/AR"
            drawn = root / home / "story-src/figures/pic.svg"
            drawn.write_text('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 120 60"><rect width="120" height="60"/></svg>\n', encoding="utf8")
            drawn.with_suffix(".mmd").write_text("flowchart LR\nA-->B\n", encoding="utf8")
            real = {"<材料清单>": mat_file.relative_to(root).as_posix(), "<正式设计>": read_rel, "<要用的材料和知识原件>": read_rel, "<正文>": doc_rel,
                    "<每件正式图和附件>": read_rel, "<每份图源>": f"{home}/story-src/figures/pic.mmd", "<正文引用的原件>": read_rel}
            place = lambda p: real.get(p) or p.replace("<临时目录>", scratch_rel).replace("<图源目录>", f"{home}/story-src/figures")\
                .replace("<正式图目录>", f"{home}/figures/publish").replace("<图号>", "pic")  # noqa: E731
            for given, [made] in [(u["input"], u["output"]) for u in uses]:
                files = list(dict.fromkeys(map(place, given)))
                self.assertNotIn("<", "".join([*files, place(made)]), "页面示例多了一个没有对应的占位")
                done = call_tool({**granted, "project_root": str(root), "output_root": "work/deep/sub", "document": doc_rel,
                                  "request_file": "doc/reports/request/DEEP/component-design/request.json", "scratch_dir": scratch_rel,
                                  "input": files, "output": [place(made)], "allowed_writes": [{"path": home, "match": "prefix"}]})
                self.assertEqual("success", done["status"], (made, done))
                self.assertTrue((root / place(made)).is_file(), made)

            # 5) 正式目录（AR/attachments/）输出 .json 绝不触发 scratch 辅助（走原件复制校验，拒绝改扩展名）
            r_formal = call_tool({
                "project_root": str(root),
                "output_root": "work/deep/sub",
                "document": doc_rel,
                "scratch_dir": scratch_rel,
                "input": [doc_rel],
                "output": ["work/deep/sub/AR/attachments/check.json"],
                "allowed_writes": [{"path": "work/deep/sub/AR/attachments", "match": "prefix"}],
            })
            self.assertEqual("waiting", r_formal["status"], r_formal)
            self.assertEqual("extension_mismatch", r_formal["reason"])

    def test_s04_chapters_ascii_and_deterministic_renumbering(self):
        """S04：十章合同七类附录唯一定义、ASCII 短图说明、确定性 H3-H6/图题重排、跳级报缺、自然数字保护、锚点同步与分片写前汇总。"""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            consumer(root)

            # 1) 合同唯一分类与 story-write.md 核心表达
            contract = json.loads((root / "doc/extensions/devops/base/skills/story/contracts/story-chapters.json").read_text(encoding="utf8"))
            ch10 = next(c for c in contract["chapters"] if c["id"] == "10-appendix")
            self.assertNotIn("subsections", ch10, "旧四类 subsections 必须退出，统一以 starter.sections 七类为准")
            self.assertEqual(7, len(ch10["starter"]["sections"]))

            # 2) renumberStory：H3-H6 编号、自然数字保护、跳级不虚构、ASCII 跳过、业务图题重排、唯一锚点同步与歧义保留、二次幂等与 CRLF 保持
            sample_md = (
                "# 标题\r\n"
                "## 5. 业务流程\r\n"
                "参考 [首节](#59-提交申请) 与同名 [细节](#细节)。\r\n"
                "### 5.9 提交申请\r\n"
                "#### 细节\r\n"
                "```text\r\n"
                "### 围栏内伪标题\r\n"
                "图 9-9 ASCII 短链\r\n"
                "A --> B\r\n"
                "```\r\n"
                "```mermaid\r\n"
                "flowchart LR\r\n"
                "A-->B\r\n"
                "```\r\n"
                "**图 9-3 办理主路**\r\n"
                "### 3种支付方式\r\n"
                "#### 细节\r\n"
                "<!-- story-figure:flow:begin -->\r\n"
                "![图 8-2 业务总览](figures/publish/flow.svg)\r\n"
                "<!-- story-figure:flow:end -->\r\n"
                "![无前缀普通图](attachments/proto.png)\r\n"
                "### 2.5%手续费说明\r\n"
                "## 6. 功能说明\r\n"
                "#### 跳级无父节\r\n"
                "### 30天有效期\r\n"
            )
            res = native(root, r"""
              const url = require('node:url').pathToFileURL(path.join(projectRoot,
                'doc/extensions/devops/base/skills/story/scripts/core/story-doc.mjs'));
              import(url).then(({ renumberStory }) => {
                const r1 = renumberStory(args[0]);
                const r2 = renumberStory(r1.text);
                console.log(JSON.stringify({ r1, r2 }));
              });
            """, sample_md)
            r1, r2 = res["r1"], res["r2"]
            self.assertTrue(r1["changed"])
            self.assertFalse(r2["changed"], "二次执行 renumberStory 必须严格幂等")
            self.assertEqual(r1["text"], r2["text"])
            self.assertIn("\r\n", r1["text"], "应保持原始 CRLF 行尾")
            out = r1["text"]
            self.assertIn("### 5.1 提交申请", out)
            self.assertIn("#### 5.1.1 细节", out)
            self.assertIn("### 5.2 3种支付方式", out, "自然数字开头不得被当旧编号剥掉")
            self.assertIn("#### 5.2.1 细节", out)
            self.assertIn("### 5.3 2.5%手续费说明", out, "百分数开头不得被剥掉")
            self.assertIn("### 6.1 30天有效期", out, "自然天数开头不得被剥掉")
            # 围栏内完全不动，ASCII 不计为业务图
            self.assertIn("### 围栏内伪标题", out)
            self.assertIn("图 9-9 ASCII 短链", out)
            # 业务图题顺序重排：Mermaid 为图 5-1，其后带前缀图片为图 5-2，无前缀图片保持原 alt
            self.assertIn("**图 5-1 办理主路**", out)
            self.assertIn("![图 5-2 业务总览](figures/publish/flow.svg)", out)
            self.assertIn("![无前缀普通图](attachments/proto.png)", out)
            # 唯一锚点同步，同名歧义锚点保留不动并报告
            self.assertIn("[首节](#51-提交申请)", out)
            self.assertIn("[细节](#细节)", out)
            self.assertEqual(1, len(r1["updated_links"]))
            self.assertEqual(1, len(r1["ambiguous_links"]))
            # 跳级标题不虚构父节，仅在 gaps 报缺
            self.assertIn("#### 跳级无父节", out)
            self.assertEqual(1, len(r1["gaps"]))
            self.assertEqual("heading_level_skip", r1["gaps"][0]["kind"])

            # 3) story-tool 临时视图：分片材料汇总（提示末片未传入）与 precheck.json 附带 numbering 报告（零改动正文）
            batch_dir = root / "doc/reports/request/SHARD/external-source/batch-1"
            (batch_dir / "readable").mkdir(parents=True)
            p1 = batch_dir / "readable/spec.part1.md"
            p1.write_text("# 第一片\n正文\n", encoding="utf8")
            mat_file = batch_dir / "requirement-source-materialization.json"
            mat_file.write_text(json.dumps({
                "artifact": "requirement-source-materialization@1",
                "blueprint_id": "SHARD", "component_id": "SHARD",
                "items": [
                    {"item_id": "s-1", "source_ref": "doc/reports/request/SHARD/external-source/batch-1/readable/spec.part1.md",
                     "origin": {"name": "spec.md", "sha256": "sha256:" + "a" * 64, "part": 1, "total_parts": 2}},
                    {"item_id": "s-2", "source_ref": "doc/reports/request/SHARD/external-source/batch-1/readable/spec.part2.md",
                     "origin": {"name": "spec.md", "sha256": "sha256:" + "a" * 64, "part": 2, "total_parts": 2}},
                ],
            }), encoding="utf8")
            story_rel = "doc/features/SHARD/AR/story.md"
            story_abs = root / story_rel
            story_abs.parent.mkdir(parents=True)
            story_abs.write_bytes(sample_md.encode("utf8"))
            orig_bytes = story_abs.read_bytes()
            scratch_rel = "doc/reports/request/SHARD/scratch"
            tool_out = native(root, r"""
              const url = require('node:url').pathToFileURL(path.join(projectRoot,
                'doc/extensions/devops/base/hooks/blueprint/story-tool.mjs'));
              import(url).then(async ({ default: runTool }) => {
                const pw = await runTool({
                  project_root: projectRoot, output_root: 'doc/features/SHARD', document: args[0], scratch_dir: args[1],
                  input: [args[2], args[3]], output: [args[1] + '/prewrite.md'], allowed_writes: [],
                });
                const pc = await runTool({
                  project_root: projectRoot, output_root: 'doc/features/SHARD', document: args[0], scratch_dir: args[1],
                  input: [args[0]], output: [args[1] + '/precheck.json'], allowed_writes: [],
                });
                console.log(JSON.stringify({ pw, pc }));
              });
            """, story_rel, scratch_rel, "doc/reports/request/SHARD/external-source/batch-1/requirement-source-materialization.json",
               "doc/reports/request/SHARD/external-source/batch-1/readable/spec.part1.md")
            self.assertEqual("success", tool_out["pw"]["status"])
            self.assertEqual("success", tool_out["pc"]["status"])
            self.assertEqual(orig_bytes, story_abs.read_bytes(), "临时自查不得改写正式正文")
            pw_md = (root / scratch_rel / "prewrite.md").read_text(encoding="utf8")
            self.assertIn("末片未传入，不得定尾部例外", pw_md)
            pc_json = json.loads((root / scratch_rel / "precheck.json").read_text(encoding="utf8"))
            self.assertTrue(pc_json["numbering"]["changed"])
            self.assertEqual(1, len(pc_json["numbering"]["gaps"]))

    def test_s04_r04_r10_r12_visible_text_duplicate_numbering_ambiguous_candidates_and_svg_first_guide(self):
        """S04/R04/R10/R12：同层重复编号无跳级、图题改序与唯一内链、注释与行内假链/假标题/假验收、同名子节歧义候选及单处 SVG-first 示范。"""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "proj"
            consumer(root)

            # 2) R04/R10：同层重复编号（无跳级）、图题顺序改序、注释/行内代码/ASCII 内假标题与假链接、自然业务数字、跨章同名节候选列表
            story_md = (
                "# 测试故事\n"
                "## 5. 业务流程\n"
                "正向参考 [重试说明](#51-重试流程) 与 [二号流程](#54-回查流程)，以及同名 [异常处理](#异常处理)。\n"
                "<!-- 多行注释内的假内容：\n"
                "### 5.9 注释伪标题\n"
                "假链 [勿改](#54-回查流程) 与假断链 [坏链](missing-in-comment.md)\n"
                "![图 9-9 注释伪图](figures/ghost.svg)\n"
                "-->\n"
                "行内代码示例 `[勿改行内](#54-回查流程)` 与 `[假文件](missing-in-code.md)` 不得被改写。\n"
                "### 5.1 提交申请\n"
                "#### 异常处理\n"
                "### 5.1 重试流程\n"
                "```text\n"
                "### 5.1 ASCII 内伪标题\n"
                "图 5-9 ASCII 假图\n"
                "```\n"
                "### 5.4 回查流程\n"
                "**图 5-4 核验流程**\n"
                "```mermaid\n"
                "flowchart LR\n"
                "A-->B\n"
                "```\n"
                "![图 5-1 总览图](figures/publish/overview.svg)\n"
                "### 5G切换说明\n"
                "## 6. 功能说明\n"
                "#### 异常处理\n"
                "### 6.2 实际首节\n"
                "## 8. 验收\n"
                "<!-- AC-HIDDEN-IN-COMMENT -->\n"
                "可见验收项：`AC-VISIBLE`。\n"
            )
            acc_draft = DRAFT.replace("AC-001", "<!-- AC-HIDDEN-IN-COMMENT -->\n<!-- [坏链](missing-in-comment.md) -->\n`[假文件](missing-in-code.md)`\n可见验收项：`AC-VISIBLE`。")
            res = native(root, r"""
              const { pathToFileURL } = require('node:url');
              (async () => {
                const docMod = await import(pathToFileURL(path.join(projectRoot, 'doc/extensions/devops/base/skills/story/scripts/core/story-doc.mjs')).href);
                const chkMod = await import(pathToFileURL(path.join(projectRoot, 'doc/extensions/devops/base/skills/story/scripts/core/story-check.mjs')).href);
                const r = docMod.renumberStory(args[0]);
                const parsed = docMod.parseDocument(args[0]);
                const chkHidden = chkMod.checkStoryInMemory({
                  storyText: args[1],
                  storyPath: 'AR/story.md',
                  chapters: chkMod.loadChapterContract().chapters,
                  applicableIds: ['AC-HIDDEN-IN-COMMENT', 'AC-VISIBLE'],
                });
                console.log(JSON.stringify({ r, headings: parsed.headings.map(h => h.raw), chkHidden }));
              })().catch(e => { console.error(e); process.exitCode = 1; });
            """, story_md, acc_draft)
            r = res["r"]
            out = r["text"]
            # 注释与 ASCII 伪标题均不进入 headings
            self.assertNotIn("5.9 注释伪标题", res["headings"])
            self.assertNotIn("5.1 ASCII 内伪标题", res["headings"])
            # 同层重复 5.1（无跳级）被确定性检出并重排为 5.2，5.4 -> 5.3，5G 保留
            self.assertIn("### 5.1 提交申请", out)
            self.assertIn("### 5.2 重试流程", out)
            self.assertIn("### 5.3 回查流程", out)
            self.assertIn("### 5.4 5G切换说明", out)
            self.assertIn("### 6.1 实际首节", out)
            self.assertTrue(any(c["kind"] == "heading" and "5.2 重试流程" in c["after"] for c in r["changes"]), r["changes"])
            # 图题按实际可见顺序重排：Mermaid 为图 5-1，图片为图 5-2；注释内假图与 ASCII 假图均不动
            self.assertIn("**图 5-1 核验流程**", out)
            self.assertIn("![图 5-2 总览图](figures/publish/overview.svg)", out)
            self.assertIn("![图 9-9 注释伪图](figures/ghost.svg)", out)
            self.assertIn("图 5-9 ASCII 假图", out)
            # 可见正文唯一内链同步；注释内与行内代码假链绝不改写；同名歧义内链保留并附候选位置
            self.assertIn("[重试说明](#52-重试流程)", out)
            self.assertIn("[二号流程](#53-回查流程)", out)
            self.assertIn("假链 [勿改](#54-回查流程)", out)
            self.assertIn("`[勿改行内](#54-回查流程)`", out)
            self.assertIn("[异常处理](#异常处理)", out)
            self.assertEqual(2, len(r["updated_links"]), r["updated_links"])
            # 第 6 章的 #### 异常处理 缺 H3 父节（跳级 gap），第 5 章的 #### 异常处理 变成 5.1.1 异常处理
            # 且注释/行内代码的假链接不被 checkStoryInMemory 误报为缺文件或断链
            unv_targets = {u["target"] for u in res["chkHidden"]["unverified_not_in_input"]}
            self.assertNotIn("missing-in-comment.md", unv_targets)
            self.assertNotIn("missing-in-code.md", unv_targets)
            # 注释里的 AC-HIDDEN-IN-COMMENT 不算验收覆盖，可见行内代码 `AC-VISIBLE` 算有效覆盖
            probs = res["chkHidden"]["problems"]
            self.assertTrue(any("AC-HIDDEN-IN-COMMENT" in p for p in probs), probs)
            self.assertFalse(any("AC-VISIBLE" in p for p in probs), probs)

            # 3) 跨章两个合法同名子节（无跳级）-> ambiguous_links 报告原行与两个候选，绝不跨章一律替换
            amb_md = (
                "## 5. 流程\n"
                "查看 [通用异常](#异常处理)。\n"
                "### 异常处理\n"
                "## 6. 功能\n"
                "### 异常处理\n"
            )
            amb_res = native(root, r"""
              const { pathToFileURL } = require('node:url');
              import(pathToFileURL(path.join(projectRoot, 'doc/extensions/devops/base/skills/story/scripts/core/story-doc.mjs')).href)
                .then(({ renumberStory }) => console.log(JSON.stringify(renumberStory(args[0]))));
            """, amb_md)
            self.assertEqual([], amb_res["gaps"])
            self.assertIn("### 5.1 异常处理", amb_res["text"])
            self.assertIn("### 6.1 异常处理", amb_res["text"])
            self.assertIn("[通用异常](#异常处理)", amb_res["text"], "跨章同名歧义锚点不得被跨章自动替换")
            self.assertEqual(1, len(amb_res["ambiguous_links"]), amb_res["ambiguous_links"])
            self.assertEqual(2, len(amb_res["ambiguous_links"][0]["candidates"]), amb_res["ambiguous_links"])

            # 4) S04 返修3：两张自制业务图中间夹带原图号的原型图（attachments / figures/original / ../assets）-> 原型图题注、原号、链接完全不动且不占业务图号；
            #    上级有号、下级整体无号不误报同级 mixed_numbering；同父兄弟真正混用则报 mixed_numbering
            proto_and_sib_md = (
                "## 5. 业务流程\n"
                "### 5.1 办理主流程\n"
                "#### 入口校验\n"
                "#### 结果回调\n"
                "![图 5-9 办理主路](figures/publish/flow.svg)\n"
                "**图 5-9 办理主路**\n"
                "![图 2-3 首页原型](attachments/home-proto.png)\n"
                "*图 2-3 首页原图题注*\n"
                "![图 7-1 本地原图副本](figures/original/raw-ui.png)\n"
                "![图 8-4 上级资产原型](../assets/ux/legacy.png)\n"
                "![图 5-8 异常分支](figures/local/err.svg)\n"
                "**图 5-8 异常分支**\n"
                "## 6. 混用对照\n"
                "### 6.1 有号首节\n"
                "### 无号兄弟\n"
            )
            ps_res = native(root, r"""
              const { pathToFileURL } = require('node:url');
              import(pathToFileURL(path.join(projectRoot, 'doc/extensions/devops/base/skills/story/scripts/core/story-doc.mjs')).href)
                .then(({ renumberStory }) => {
                  const r1 = renumberStory(args[0]);
                  const r2 = renumberStory(r1.text);
                  console.log(JSON.stringify({ r1, r2 }));
                });
            """, proto_and_sib_md)
            ps1, ps2 = ps_res["r1"], ps_res["r2"]
            self.assertFalse(ps2["changed"], "原型与同级兄弟场景二次 renumberStory 必须严格幂等")
            self.assertEqual(ps1["text"], ps2["text"])
            # 业务图 1 与业务图 2 紧邻排序为 5-1 与 5-2，中间三张原型/外来图完全保原号与原题注
            self.assertIn("![图 5-1 办理主路](figures/publish/flow.svg)", ps1["text"])
            self.assertIn("**图 5-1 办理主路**", ps1["text"])
            self.assertIn("![图 2-3 首页原型](attachments/home-proto.png)", ps1["text"])
            self.assertIn("*图 2-3 首页原图题注*", ps1["text"])
            self.assertIn("![图 7-1 本地原图副本](figures/original/raw-ui.png)", ps1["text"])
            self.assertIn("![图 8-4 上级资产原型](../assets/ux/legacy.png)", ps1["text"])
            self.assertIn("![图 5-2 异常分支](figures/local/err.svg)", ps1["text"])
            self.assertIn("**图 5-2 异常分支**", ps1["text"])
            # 第 5 章 H3 有号而其下 H4 整体无号：H4 不得被误报为 error / mixed_numbering
            h4_changes = [c for c in ps1["changes"] if c["kind"] == "heading" and c["before"].startswith("#### ")]
            self.assertEqual(2, len(h4_changes), h4_changes)
            for c in h4_changes:
                self.assertFalse(c["error"], f"上级有号、下级整体无号不应误报同级错误：{c}")
                self.assertEqual("unnumbered_style", c["error_kind"], c)
            # 第 6 章同一父节下 H3 真正混用（6.1 + 无号兄弟）-> 报 error=True, mixed_numbering
            ch6_mixed = [c for c in ps1["changes"] if c["kind"] == "heading" and "无号兄弟" in c["before"]]
            self.assertEqual(1, len(ch6_mixed), ch6_mixed)
            self.assertTrue(ch6_mixed[0]["error"], ch6_mixed)
            self.assertEqual("mixed_numbering", ch6_mixed[0]["error_kind"], ch6_mixed)

    def test_s05_story_validate_protocol_coordinator_entries_and_dependency_invalidation(self):
        """S05：末稿检查动作、入口启停状态、bound/none/from_sources、counterexample vs missing_evidence、依赖改版失效与协调器真闭环。"""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "proj"
            consumer(root, installed=True)
            git_init_excluding_framework(root)
            harness = root / "framework/harness"
            ts_reg = str(harness / "node_modules/ts-node/register/transpile-only.js")
            entries_mjs = root / "doc/extensions/devops/base/skills/story-adaptation/scripts/entries.mjs"

            # 先配置 materialized_adapters 并物化 claude 宿主入口桥，使 entries 能准确区分桥接与绑定启停
            cfg_path = root / "framework.config.json"
            cfg_obj = json.loads(cfg_path.read_text(encoding="utf8"))
            cfg_obj["materialized_adapters"] = ["claude"]
            cfg_path.write_text(json.dumps(cfg_obj, ensure_ascii=False, indent=2) + "\n", encoding="utf8")
            mat_cmd = subprocess.run(["node", "-r", ts_reg, str(harness / "scripts/extension.ts"),
                                      "materialize", "--project-root", str(root)],
                                     cwd=str(harness), capture_output=True, text=True, encoding="utf8")
            self.assertEqual(0, mat_cmd.returncode, mat_cmd.stdout + mat_cmd.stderr)

            def entries():
                proc = subprocess.run(["node", str(entries_mjs), "--project-root", str(root), "--action", "check"],
                                      cwd=str(root), capture_output=True, text=True, encoding="utf8")
                self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
                return json.loads(proc.stdout)

            # 1) 默认关闭 story-validation：安装状态照常可用，只说明没启用；宿主不选中它
            off = entries()
            self.assertEqual("ready", off["status"], off)
            self.assertIn("story-validation", {u["id"] for u in off["unselected_bindings"]})
            unselected_check = native(root, r"""
              const sel = utils("publication-validation").selectPublicationValidation(projectRoot, frameworkRoot, "devops");
              console.log(JSON.stringify({ selected: Boolean(sel) }));
            """)
            self.assertFalse(unselected_check["selected"], "默认关闭时宿主不得选中 story-validation")

            # 2) 原生启用 story-validation 与 story-policy，绑定及其声明的检查依赖都完好
            for bind in ("story-policy", "story-validation"):
                set_binding(root, bind)
            on = entries()
            self.assertEqual([], on["broken_bindings"], on)
            self.assertLessEqual({"story-policy", "story-validation"}, {b["id"] for b in on["active_bindings"]})

            # 3) 真实 Maison selectPublicationValidation + publicationValidationMaterial + runDesignExtensionAction + parsePublicationValidationResult + deliverDesignPublication 协调器闭环
            home = Path(tmp) / "host"
            session = home / "projects/s05.jsonl"
            session.parent.mkdir(parents=True)
            session.write_text("\n".join(json.dumps({
                "type": "user", "uuid": uid, "sessionId": "s05", "cwd": str(root),
                "timestamp": "2026-12-21T12:00:00Z", "message": {"role": "user", "content": msg},
            }, ensure_ascii=False) for uid, msg in (
                ("u_bound", "按小型流程处理 compact-s05 变更，交一份本地 Story。"),
                ("u_stuck", "按小型流程处理 compact-stuck 变更，交一份本地 Story。"),
                ("u_trivial", "按特别简单流程处理 AR90501 提示文案，交一份本地 Story。"),
            )) + "\n", encoding="utf8")

            broken_draft = DRAFT.replace("AC-001", "AC-OTHER").replace("## 6. 功能说明", "## 6. 功能说明\n#### 跳级标题\n参考 [断链](#no-such-heading)")
            fixed_draft = DRAFT.replace("AC-001", "BD-7")

            with patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": str(home)}):
                res = native(root, r"""
                  const api = utils("automatic-request");
                  const pub = utils("design-publication");
                  const valMod = utils("publication-validation");
                  const actMod = utils("design-extension-action");
                  const pwb = utils("phase-write-boundary");
                  // 稿内图的定位由插件解析给出，随审读指令一起到
                  const inlineFigure = ins => ins.match(/[^\s"`（）]+story\.md#fig-\w+/)[0];

                  async function setupCompact(bpId, uid, accIds) {
                    const prep = await api.prepareDesignRequestWithSource({
                      projectRoot, frameworkRoot, blueprintId: bpId, sessionRef: args[0] + "#" + uid,
                      designIntent: { user_id: uid, publication: "local" },
                    });
                    const rf = path.relative(projectRoot, prep.requestFile).split(path.sep).join("/");
                    const bp = require("yaml").parse(read("framework/harness/schemas/examples/compact-blueprint.yaml"));
                    bp.blueprint_id = bpId;
                    const owner = bp.design_views[0].nodes[0];
                    owner.acceptance.criteria[0].id = accIds[0];
                    owner.verification_refs = [...accIds];
                    const item = prep.currentScopeItems[0];
                    bp.discovery.inputs.current_scope_items = prep.currentScopeItems;
                    bp.discovery.requirement_traceability[0].item_id = item.item_id;
                    owner.provenance.source_ref = item.source_ref;
                    bp.source_fingerprint = utils("blueprint-discovery").fingerprintBlueprintSources(bp);
                    const bpFile = path.join(projectRoot, "doc/features", bpId, "blueprint/component-blueprint.yaml");
                    fs.mkdirSync(path.dirname(bpFile), { recursive: true });
                    fs.writeFileSync(bpFile, require("yaml").stringify(bp), "utf8");
                    utils("blueprint-review-materialization").materializeBlueprintReview(projectRoot, bpId, {}, { requireTrustedSources: true });
                    api.bindDesignRequestBlueprint({ projectRoot, frameworkRoot, blueprintId: bpId, requestFile: rf, acceptanceIds: accIds });
                    return { rf, bpFile: path.relative(projectRoot, bpFile).split(path.sep).join("/") };
                  }

                  (async () => {
                    const runtimeDir = path.join(projectRoot, "doc/reports/s05-rt");
                    const writeRep = (role, invId, txt) => {
                      const p = path.join(runtimeDir, "phases", role, invId, "report.md");
                      fs.mkdirSync(path.dirname(p), { recursive: true });
                      fs.writeFileSync(p, txt, "utf8");
                      return path.relative(projectRoot, p).split(path.sep).join("/");
                    };

                    // Case A: 无身份离线替身必须先被拒（waiting），证明非放宽校验
                    const c1 = await setupCompact("compact-s05", "u_bound", ["BD-7"]);
                    const noIdAuthor = async (_ins, guard) => {
                      fs.writeFileSync(path.join(projectRoot, guard.resolution.domains[0].path), args[2], "utf8");
                      const postSnapshot = pwb.capturePhaseInvocationSnapshot(guard.resolution, guard.options);
                      return { ok: true, started: true, output: '{"status":"ready"}', preSnapshot: guard.pre, postSnapshot };
                    };
                    const rejectedNoId = await pub.deliverDesignPublication(
                      { projectRoot, frameworkRoot, blueprintId: "compact-s05", requestFile: c1.rf }, "direct", noIdAuthor, runtimeDir
                    );

                    // Case B: bound 验收编号 BD-7（非 AC 前缀）——第 1 轮交坏稿(漏BD-7/跳级/断链) -> validator 返 counterexample -> 宿主自动退回作者 -> 第 2 轮改好 -> validator pass -> 独立读者通过
                    let aCalls = 0, vCalls = 0, lastDoc = null;
                    const fixingAuthor = async (_ins, guard) => {
                      aCalls++;
                      const invId = "s05-a-" + aCalls;
                      const body = aCalls === 1 ? args[1] : args[2];
                      lastDoc = guard.resolution.domains[0].path;
                      fs.writeFileSync(path.join(projectRoot, lastDoc), body, "utf8");
                      const postSnapshot = pwb.capturePhaseInvocationSnapshot(guard.resolution, guard.options);
                      return {
                        ok: true, started: true, invokeId: invId, providerSessionId: "sess-a",
                        reportRef: writeRep("design-publication-author", invId, '{"status":"ready"}'),
                        output: '{"status":"ready"}', preSnapshot: guard.pre, postSnapshot,
                      };
                    };
                    const okVerifier = async (ins, guard) => {
                      vCalls++;
                      const invId = "s05-v-" + vCalls;
                      const mmdRef = inlineFigure(ins);
                      const out = JSON.stringify({
                        status: "ready",
                        findings: [],
                        observations: [{
                          subject: mmdRef,
                          basis: "source",
                          evidence: [mmdRef],
                          finding: "核对内联 Mermaid 流程图源：节点 A 到 B 符合正文条件；无显示要求，未实看渲染画面。",
                        }],
                      });
                      const postSnapshot = pwb.capturePhaseInvocationSnapshot(guard.resolution, guard.options);
                      return {
                        ok: true, started: true, invokeId: invId, providerSessionId: "sess-v",
                        reportRef: writeRep("design-publication-verifier", invId, out),
                        output: out, preSnapshot: guard.pre, postSnapshot,
                      };
                    };
                    const fixedLoop = await pub.deliverDesignPublication(
                      { projectRoot, frameworkRoot, blueprintId: "compact-s05", requestFile: c1.rf }, "direct", fixingAuthor, runtimeDir, okVerifier
                    );
                    const state1 = JSON.parse(fs.readFileSync(path.join(projectRoot, path.dirname(c1.rf), "publication.json"), "utf8"));

                    // Case C: 同一反例无进展 -> 暂停并保留原反例（不无限循环）
                    const c2 = await setupCompact("compact-stuck", "u_stuck", ["BD-7"]);
                    let stuckCalls = 0;
                    const stuckAuthor = async (_ins, guard) => {
                      stuckCalls++;
                      const invId = "stuck-a-" + stuckCalls;
                      fs.writeFileSync(path.join(projectRoot, guard.resolution.domains[0].path), args[1], "utf8");
                      const postSnapshot = pwb.capturePhaseInvocationSnapshot(guard.resolution, guard.options);
                      return {
                        ok: true, started: true, invokeId: invId, providerSessionId: "sess-stuck",
                        reportRef: writeRep("design-publication-author", invId, '{"status":"ready"}'),
                        output: '{"status":"ready"}', preSnapshot: guard.pre, postSnapshot,
                      };
                    };
                    const stuckRes = await pub.deliverDesignPublication(
                      { projectRoot, frameworkRoot, blueprintId: "compact-stuck", requestFile: c2.rf }, "direct", stuckAuthor, runtimeDir, okVerifier
                    );

                    // Case D: 直接用 selectPublicationValidation + publicationValidationMaterial + runDesignExtensionAction + parsePublicationValidationResult 核 from_sources（缺蓝图 -> missing_evidence；有蓝图 -> 提取真实编号）及依赖改动改 scope_sha256
                    const sel = valMod.selectPublicationValidation(projectRoot, frameworkRoot, "devops");
                    const docPath = "doc/features/compact-s05/AR/story.md";
                    const docSha = require("crypto").createHash("sha256").update(fs.readFileSync(path.join(projectRoot, docPath))).digest("hex");
                    const draft = { basis: "b1", document: { path: docPath, sha256: docSha }, resources: [], editor_sources: [], view_paths: [] };
                    const bpSha = require("crypto").createHash("sha256").update(fs.readFileSync(path.join(projectRoot, c1.bpFile))).digest("hex");

                    const matNone = valMod.publicationValidationMaterial(projectRoot, sel.binding, {
                      project_root: projectRoot, plugin_id: "devops", request_file: c1.rf,
                      basis: { kind: "trivial", sha256: "t1" },
                      rule_refs: [], sources: [], acceptance: { kind: "none", ids: [] },
                    }, draft, null);
                    const rawNone = await actMod.runDesignExtensionAction(projectRoot, sel.binding, matNone.input, {
                      frameworkRoot, expectedSha256: matNone.implementation.script.sha256,
                      expectedInputs: matNone.implementation.validation_inputs,
                    });
                    const parsedNone = valMod.parsePublicationValidationResult(rawNone, matNone);

                    const matMissing = valMod.publicationValidationMaterial(projectRoot, sel.binding, {
                      project_root: projectRoot, plugin_id: "devops", request_file: c1.rf,
                      basis: { kind: "full", sha256: "x", design: { revision: 1, sha256: bpSha } },
                      rule_refs: [], sources: [], acceptance: { kind: "from_sources", ids: [] },
                    }, draft, null);
                    const rawMissing = await actMod.runDesignExtensionAction(projectRoot, sel.binding, matMissing.input, {
                      frameworkRoot, expectedSha256: matMissing.implementation.script.sha256,
                      expectedInputs: matMissing.implementation.validation_inputs,
                    });
                    const parsedMissing = valMod.parsePublicationValidationResult(rawMissing, matMissing);

                    const matWithBp = valMod.publicationValidationMaterial(projectRoot, sel.binding, {
                      project_root: projectRoot, plugin_id: "devops", request_file: c1.rf,
                      basis: { kind: "full", sha256: "x", design: { revision: 1, sha256: bpSha } },
                      rule_refs: [], sources: [{ path: c1.bpFile, sha256: bpSha }], acceptance: { kind: "from_sources", ids: [] },
                    }, draft, null);
                    const rawWithBp = await actMod.runDesignExtensionAction(projectRoot, sel.binding, matWithBp.input, {
                      frameworkRoot, expectedSha256: matWithBp.implementation.script.sha256,
                      expectedInputs: matWithBp.implementation.validation_inputs,
                    });
                    const parsedWithBp = valMod.parsePublicationValidationResult(rawWithBp, matWithBp);

                    // 修改 validation_inputs 里的 story-chapters.json -> scope_sha256 立即变化
                    const chFile = path.join(projectRoot, "doc/extensions/devops/base/skills/story/contracts/story-chapters.json");
                    const chOrig = fs.readFileSync(chFile, "utf8");
                    fs.writeFileSync(chFile, chOrig + " \n", "utf8");
                    const matAfterDep = valMod.publicationValidationMaterial(projectRoot, sel.binding, {
                      project_root: projectRoot, plugin_id: "devops", request_file: c1.rf,
                      basis: { kind: "full", sha256: "x", design: { revision: 1, sha256: bpSha } },
                      rule_refs: [], sources: [{ path: c1.bpFile, sha256: bpSha }], acceptance: { kind: "from_sources", ids: [] },
                    }, draft, null);
                    fs.writeFileSync(chFile, chOrig, "utf8");

                    console.log(JSON.stringify({
                      rejectedNoId, aCalls, vCalls, fixedLoop,
                      valState: state1.validation?.result?.validation,
                      stuckCalls, stuckRes,
                      parsedNone, parsedMissing, parsedWithBp,
                      scopeBefore: matWithBp.scope_sha256, scopeAfter: matAfterDep.scope_sha256,
                    }));
                  })().catch(e => { console.error(e); process.exitCode = 1; });
                """, str(session), broken_draft, fixed_draft)

                self.assertEqual("waiting", res["rejectedNoId"]["status"], "无身份替身必须被宿主拒收")
                self.assertEqual(2, res["aCalls"], f"第 1 轮坏稿须由专业校验退回作者修正，第 2 轮通过: {res['fixedLoop']} val={res.get('valState')}")
                self.assertEqual(1, res["vCalls"], "仅校验通过后的稿件进入独立读者")
                self.assertEqual("local", res["fixedLoop"]["status"], res["fixedLoop"])
                self.assertEqual("pass", res["valState"]["status"], res["valState"])
                self.assertEqual(["BD-7"], res["valState"]["applicable_acceptance_ids"])
                self.assertFalse(any("story-validate.mjs" in e for e in res["valState"]["evidence_refs"]))

                self.assertEqual(2, res["stuckCalls"], "相同反例无进展须暂停而非死循环")
                self.assertEqual("waiting", res["stuckRes"]["status"], res["stuckRes"])

                self.assertEqual("pass", res["parsedNone"]["status"])
                self.assertEqual([], res["parsedNone"]["applicable_acceptance_ids"])
                self.assertEqual("findings", res["parsedMissing"]["status"])
                self.assertEqual("missing_evidence", res["parsedMissing"]["findings"][0]["kind"])
                self.assertEqual("pass", res["parsedWithBp"]["status"])
                self.assertEqual(["BD-7"], res["parsedWithBp"]["applicable_acceptance_ids"])
                self.assertTrue(res["parsedWithBp"]["scope_reason"])
                self.assertNotEqual(res["scopeBefore"], res["scopeAfter"], "修改 validation_inputs 必须使旧校验 scope_sha256 失效")

    def test_s05_r04_r10_r11_r12_unified_acceptance_svg_scope_svg_only_and_pure_closure(self):
        """S05/R04/R10/R11/R12：统一验收提取（仅流/仅边界/排除verification_refs与无关参考件/歧义）、无跳级重号反例、SVG交付域引用、无sharp仅SVG分支与五条纯路径零framework-access闭环。"""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "proj"
            consumer(root, installed=True)
            git_init_excluding_framework(root)
            for bind in ("story-policy", "story-validation"):
                set_binding(root, bind)

            # 1) 静态验证五条纯路径（取材、成文、校验、图形工具、知识）均零传递依赖 framework-access / feature-paths，且 validation_inputs 精确覆盖校验闭包
            ext_root = root / "doc/extensions/devops"
            def static_closure(rel_entry: str) -> set[str]:
                seen, stack = set(), [(ext_root / rel_entry).resolve()]
                while stack:
                    cur = stack.pop()
                    if cur in seen or not cur.exists():
                        continue
                    seen.add(cur)
                    for m in re.finditer(r"(?:from|import)\s*\(?['\"](\.[^'\"]+)['\"]", cur.read_text(encoding="utf8")):
                        tgt = (cur.parent / m.group(1)).resolve()
                        if tgt.exists():
                            stack.append(tgt)
                return {p.relative_to(ext_root.resolve()).as_posix() for p in seen}

            for pure_entry in (
                "base/hooks/blueprint/fetch-source.mjs",
                "base/hooks/blueprint/story-validate.mjs",
                "base/hooks/blueprint/story-tool.mjs",
                "base/hooks/shared/knowledge-task.mjs",
                "base/skills/story/scripts/core/story-doc.mjs",
                "base/skills/story/scripts/core/story-acceptance.mjs",
                "base/skills/story/scripts/core/figures.mjs",
            ):
                cl = static_closure(pure_entry)
                self.assertFalse(any("framework-access" in x or "feature-paths" in x for x in cl), f"{pure_entry} 误带宿主加载器：{cl}")

            import yaml
            mf = yaml.safe_load((ext_root / "manifest.yaml").read_text(encoding="utf8"))
            declared_val_inputs = set(mf["bindings"]["story-validation"]["validation_inputs"])
            actual_val_deps = (static_closure("base/hooks/blueprint/story-validate.mjs") - {"base/hooks/blueprint/story-validate.mjs"}) | {"base/skills/story/contracts/story-chapters.json"}
            self.assertEqual(actual_val_deps, declared_val_inputs, "manifest.validation_inputs 必须精确等于 story-validate 的真实依赖闭包")

            # 2) 构造含「仅视图内 runtime_data_flows 编号 + 仅 boundaries 编号 + verification_refs（不得作分母）」的正式蓝图，
            #    以及一份碰巧含同名 design_views 字段的无关参考文档（不得污染分母）
            bp_rel = "doc/features/FLOWBP/blueprint/component-blueprint.yaml"
            bp_abs = root / bp_rel
            bp_abs.parent.mkdir(parents=True, exist_ok=True)
            bp_doc = {
                "blueprint_id": "FLOWBP",
                "component_id": "FLOWBP",
                "design_views": [{
                    "view_id": "v1",
                    "nodes": [{
                        "node_id": "n-edge",
                        "verification_refs": ["VR-NOT-AN-ACCEPTANCE-ID"],
                        "acceptance": {
                            "criteria": [],
                            "boundaries": [{"id": "BD-BOUNDARY-1", "condition": "余额不足"}],
                        },
                    }],
                    "runtime_data_flows": [{
                        "flow_id": "f-sync",
                        "verification_refs": ["VR-FLOW-ONLY"],
                        "acceptance": {
                            "criteria": [{"id": "FL-FLOW-1", "expected_result": "异步回查一致"}],
                            "boundaries": [{"id": "FL-BOUND-2", "condition": "超时重试"}],
                        },
                    }],
                }],
            }
            bp_abs.write_text(yaml.safe_dump(bp_doc, allow_unicode=True, sort_keys=False), encoding="utf8")

            noise_rel = "doc/features/FLOWBP/materials/unrelated-ref.yaml"
            noise_abs = root / noise_rel
            noise_abs.parent.mkdir(parents=True, exist_ok=True)
            noise_abs.write_text(yaml.safe_dump({
                "blueprint_id": "OTHER-REF",
                "design_views": [{"view_id": "v9", "nodes": [{"node_id": "n9", "acceptance": {"criteria": [{"id": "NOISE-999"}]}}]}],
            }, allow_unicode=True), encoding="utf8")

            story_rel = "doc/features/FLOWBP/AR/story.md"
            story_abs = root / story_rel
            story_abs.parent.mkdir(parents=True, exist_ok=True)
            good_story = DRAFT.replace("AC-001", "BD-BOUNDARY-1 / FL-FLOW-1 / FL-BOUND-2")
            story_abs.write_text(good_story + "\n![示例图](figures/publish/ok.svg)\n", encoding="utf8")

            # 同层重复编号（无跳级）+ 图题错序稿件
            dup_story_rel = "doc/features/FLOWBP/AR/story-dup.md"
            dup_story = good_story.replace(
                "## 6. 功能说明\n返回首页立即请求，刷新中保留旧值。",
                "## 6. 功能说明\n### 6.1 发起请求\n说明甲。\n### 6.1 展示结果\n说明乙。\n**图 6-9 错号图**\n```mermaid\nflowchart LR\nA-->B\n```",
            )
            (root / dup_story_rel).write_text(dup_story, encoding="utf8")

            # SVG 资源对照：合法片内引用 + 同版授权相对图 vs 越出交付范围 ../../outside.png vs 未声明缺依赖
            icon_rel = "doc/features/FLOWBP/AR/attachments/icon.png"
            (root / icon_rel).parent.mkdir(parents=True, exist_ok=True)
            (root / icon_rel).write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 16)
            svg_ok_rel = "doc/features/FLOWBP/AR/figures/publish/ok.svg"
            (root / svg_ok_rel).parent.mkdir(parents=True, exist_ok=True)
            (root / svg_ok_rel).write_text(
                '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 60">'
                '<defs><linearGradient id="g1"/></defs>'
                '<rect fill="url(#g1)" width="100" height="60"/>'
                '<image href="../../attachments/icon.png" width="16" height="16"/>'
                '</svg>\n',
                encoding="utf8",
            )
            svg_escape_rel = "doc/features/FLOWBP/AR/figures/publish/escape.svg"
            (root / svg_escape_rel).write_text(
                '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 60">'
                '<image href="../../../../outside.png" width="16" height="16"/>'
                '</svg>\n',
                encoding="utf8",
            )
            svg_undecl_rel = "doc/features/FLOWBP/AR/figures/publish/undecl.svg"
            (root / svg_undecl_rel).write_text(
                '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 60">'
                '<image href="../../attachments/missing.png" width="16" height="16"/>'
                '</svg>\n',
                encoding="utf8",
            )

            req_rel = "doc/reports/request/FLOWBP/component-design/request.json"
            (root / req_rel).parent.mkdir(parents=True, exist_ok=True)
            (root / req_rel).write_text(json.dumps({"blueprint_id": "FLOWBP"}), encoding="utf8")

            # 3) 通过真实 Maison publicationValidationMaterial + runDesignExtensionAction + parsePublicationValidationResult 验证
            probe = native(root, r"""
              const crypto = require('node:crypto');
              const valMod = utils('publication-validation');
              const actMod = utils('design-extension-action');
              const { pathToFileURL } = require('node:url');
              const sha = rel => crypto.createHash('sha256').update(fs.readFileSync(path.join(projectRoot, rel))).digest('hex');

              (async () => {
                const sel = valMod.selectPublicationValidation(projectRoot, frameworkRoot, 'devops');
                const [reqRel, bpRel, noiseRel, storyRel, dupRel, iconRel, svgOkRel, svgEscRel, svgUndRel] = args;
                const bpSha = sha(bpRel), noiseSha = sha(noiseRel);

                async function runVal(docPath, resources, extraSources = []) {
                  const draft = { basis: 'b1', document: { path: docPath, sha256: sha(docPath) }, resources: resources.map(r => ({ path: r, sha256: sha(r) })), editor_sources: [], view_paths: [] };
                  const mat = valMod.publicationValidationMaterial(projectRoot, sel.binding, {
                    project_root: projectRoot, plugin_id: 'devops', request_file: reqRel,
                    basis: { kind: 'full', sha256: 'bf1', design: { revision: 1, sha256: bpSha } },
                    rule_refs: [],
                    sources: [{ path: bpRel, sha256: bpSha }, { path: noiseRel, sha256: noiseSha }, ...extraSources],
                    acceptance: { kind: 'from_sources', ids: [] },
                  }, draft, null);
                  const raw = await actMod.runDesignExtensionAction(projectRoot, sel.binding, mat.input, {
                    frameworkRoot, expectedSha256: mat.implementation.script.sha256,
                    expectedInputs: mat.implementation.validation_inputs,
                  });
                  return { mat, raw, parsed: valMod.parsePublicationValidationResult(raw, mat) };
                }

                const okRes = await runVal(storyRel, [svgOkRel, iconRel]);
                const dupRes = await runVal(dupRel, []);
                const escRes = await runVal(storyRel, [svgEscRel]);
                const undRes = await runVal(storyRel, [svgUndRel]);

                // 缺 story-chapters.json 时必须 waiting，不暗读工作区合同
                const validateFn = (await import(pathToFileURL(path.join(projectRoot, 'doc/extensions/devops/base/hooks/blueprint/story-validate.mjs')).href)).default;
                const noContract = await validateFn({
                  project_root: projectRoot, scope_sha256: 's1',
                  document: { path: storyRel, sha256: sha(storyRel) },
                  validation_inputs: [],
                });

                // 改无关运行模块 framework-access.mjs 不改变 scope_sha256；改 story-acceptance.mjs 立即改变 scope_sha256
                const faPath = path.join(projectRoot, 'doc/extensions/devops/base/hooks/shared/framework-access.mjs');
                const faOrig = fs.readFileSync(faPath, 'utf8');
                fs.writeFileSync(faPath, faOrig + '\n// noop\n', 'utf8');
                const afterFa = (await runVal(storyRel, [svgOkRel, iconRel])).mat.scope_sha256;
                fs.writeFileSync(faPath, faOrig, 'utf8');

                const accPath = path.join(projectRoot, 'doc/extensions/devops/base/skills/story/scripts/core/story-acceptance.mjs');
                const accOrig = fs.readFileSync(accPath, 'utf8');
                fs.writeFileSync(accPath, accOrig + '\n// changed\n', 'utf8');
                const afterAcc = (await runVal(storyRel, [svgOkRel, iconRel])).mat.scope_sha256;
                fs.writeFileSync(accPath, accOrig, 'utf8');

                // story-tool 同口径提取验收编号 + 无 sharp 时 SVG-only 分支成功而 PNG 返回 renderer_unavailable
                const toolFn = (await import(pathToFileURL(path.join(projectRoot, 'doc/extensions/devops/base/hooks/blueprint/story-tool.mjs')).href)).default;
                const scratchRel = 'doc/reports/request/FLOWBP/scratch';
                fs.mkdirSync(path.join(projectRoot, scratchRel), { recursive: true });
                const preRes = await toolFn({
                  project_root: projectRoot, output_root: 'doc/features/FLOWBP', document: dupRel, request_file: reqRel,
                  scratch_dir: scratchRel, input: [dupRel, reqRel, bpRel, noiseRel], output: [scratchRel + '/precheck.json'], allowed_writes: [],
                });
                const precheck = JSON.parse(fs.readFileSync(path.join(projectRoot, scratchRel, 'precheck.json'), 'utf8'));

                const srcSvgRel = 'doc/features/FLOWBP/AR/story-src/figures/f1.svg';
                const srcMmdRel = 'doc/features/FLOWBP/AR/story-src/figures/f1.mmd';
                fs.mkdirSync(path.dirname(path.join(projectRoot, srcSvgRel)), { recursive: true });
                fs.writeFileSync(path.join(projectRoot, srcSvgRel), '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 120 60"><rect width="120" height="60"/></svg>\n', 'utf8');
                fs.writeFileSync(path.join(projectRoot, srcMmdRel), 'flowchart LR\nA-->B\n', 'utf8');
                const outSvgRel = 'doc/features/FLOWBP/AR/figures/publish/f1.svg';
                const svgOnly = await toolFn({
                  project_root: projectRoot, output_root: 'doc/features/FLOWBP',
                  input: [srcSvgRel, srcMmdRel], output: [outSvgRel],
                  allowed_writes: [{ path: outSvgRel, match: 'exact' }],
                });
                const outSvgText = fs.readFileSync(path.join(projectRoot, outSvgRel), 'utf8');

                console.log(JSON.stringify({
                  okParsed: okRes.parsed,
                  dupParsed: dupRes.parsed,
                  escParsed: escRes.parsed,
                  undParsed: undRes.parsed,
                  noContract,
                  scopeBase: okRes.mat.scope_sha256,
                  afterFa,
                  afterAcc,
                  preRes,
                  precheckIds: precheck.acceptance_ids_checked,
                  precheckChanges: precheck.numbering.changes,
                  svgOnly,
                  svgHasBinding: outSvgText.includes('story-figure-source-sha256:'),
                }));
              })().catch(e => { console.error(e); process.exitCode = 1; });
            """, req_rel, bp_rel, noise_rel, story_rel, dup_story_rel, icon_rel, svg_ok_rel, svg_escape_rel, svg_undecl_rel)

            # 验收分母：包含边界与运行流编号，绝不包含 verification_refs 或无关参考文档的 NOISE-999
            expected_ids = ["BD-BOUNDARY-1", "FL-FLOW-1", "FL-BOUND-2"]
            self.assertEqual("pass", probe["okParsed"]["status"], probe["okParsed"])
            self.assertEqual(expected_ids, probe["okParsed"]["applicable_acceptance_ids"])
            self.assertEqual(expected_ids, probe["precheckIds"], "story-tool 与 story-validate 验收分母必须同源一致")

            # 同层重复 6.1（无跳级）+ 图 6-9 错序 -> story-validate 产出具体 counterexample（含行号与预期值）
            self.assertEqual("findings", probe["dupParsed"]["status"], probe["dupParsed"])
            dup_probs = [f["problem"] for f in probe["dupParsed"]["findings"]]
            self.assertTrue(any("同层重复编号" in p and "6.2 展示结果" in p for p in dup_probs), dup_probs)
            self.assertTrue(any("图题编号错序" in p and "图 6-1" in p for p in dup_probs), dup_probs)
            self.assertTrue(all(f["kind"] == "counterexample" for f in probe["dupParsed"]["findings"]))

            # SVG 交付域检查：合法片内+同版声明图通过；越出交付范围与未声明相对依赖均按 counterexample 拒收
            self.assertEqual("findings", probe["escParsed"]["status"], probe["escParsed"])
            self.assertTrue(any("越出当前交付范围" in f["problem"] for f in probe["escParsed"]["findings"]))
            self.assertEqual("findings", probe["undParsed"]["status"], probe["undParsed"])
            self.assertEqual({"missing_evidence"}, {f["kind"] for f in probe["undParsed"]["findings"] if "未随本次交付声明" in f["problem"]})
            # 交了却没被正文引用的资源是误列，移出清单就能关闭，不用改稿
            self.assertTrue(any("没有被正文引用" in f["problem"] and svg_undecl_rel in f["problem"] for f in probe["undParsed"]["findings"]))

            # 缺 validation_inputs 章节合同时必须 waiting，不暗读磁盘
            self.assertEqual("waiting", probe["noContract"]["status"])
            self.assertEqual("missing_chapter_contract", probe["noContract"]["reason"])

            # 依赖精准失效：改无关运行模块 framework-access 不影响 scope_sha256；改 story-acceptance 立即失效
            self.assertEqual(probe["scopeBase"], probe["afterFa"], "改无关运行状态模块不得导致旧校验失效")
            self.assertNotEqual(probe["scopeBase"], probe["afterAcc"], "改校验依赖 story-acceptance.mjs 必须使旧校验失效")

            # R12 SVG-only 分支不依赖 sharp 即可生成带图源绑定的正式 SVG
            self.assertEqual("success", probe["svgOnly"]["status"], probe["svgOnly"])
            self.assertTrue(probe["svgHasBinding"])

    def test_s05_r09_per_figure_observations_and_acceptance_boundaries(self):
        """S05/R09（f9d1757f）：无图最小回件、三图漏一张拦截、沿原 feedback_invoke_id 补齐、无进展复用不循环、只改查看件重审、必要显示缺证拒收、CU 缺 bound 不猜范围。"""
        from test_figure_view import svg
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "proj"
            consumer(root, installed=True)
            git_init_excluding_framework(root)
            set_binding(root, "story-policy")

            home = Path(tmp) / "host"
            session = home / "projects/r09.jsonl"
            session.parent.mkdir(parents=True)
            session.write_text("\n".join(json.dumps({
                "type": "user", "uuid": uid, "sessionId": "r09", "cwd": str(root),
                "timestamp": "2026-12-22T01:00:00Z", "message": {"role": "user", "content": msg},
            }, ensure_ascii=False) for uid, msg in (
                ("u_textonly", "按特别简单流程处理 AR90901，调整文案，交一份无图本地 Story。"),
                ("u_three", "按特别简单流程处理 AR90902，更新业务主流程与异常图，交一份本地 Story。"),
                ("u_display", "按特别简单流程处理 AR90903，交一份本地 Story，请目视检查 Story 流程图是否有裁切。"),
            )) + "\n", encoding="utf8")

            text_only_draft = re.sub(r"(?:```|~~~)mermaid[\s\S]*?(?:```|~~~)\s*", "", DRAFT)
            self.assertNotIn("mermaid", text_only_draft)
            svg1 = svg()
            svg2 = svg().replace("400", "420")
            png_v1 = b"\x89PNG\r\n\x1a\n" + b"\x00\x00\x00\rIHDR" + b"\x00" * 16 + b"V1"
            png_v2 = b"\x89PNG\r\n\x1a\n" + b"\x00\x00\x00\rIHDR" + b"\x00" * 16 + b"V2"

            with patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": str(home)}):
                res = native(root, r"""
                  const api = utils("automatic-request");
                  const pub = utils("design-publication");
                  const pwb = utils("phase-write-boundary");
                  // 稿内图的定位由插件解析给出，随审读指令一起到
                  const inlineFigure = ins => ins.match(/[^\s"`（）]+story\.md#fig-\w+/)[0];
                  const { pathToFileURL } = require("node:url");
                  const cfg = JSON.parse(args[0]);

                  (async () => {
                    const rt = path.join(projectRoot, "doc/reports/r09-rt");
                    const makeInv = (role, invId, output, guard) => {
                      const p = path.join(rt, "phases", role, invId, "report.md");
                      fs.mkdirSync(path.dirname(p), { recursive: true });
                      fs.writeFileSync(p, output, "utf8");
                      return {
                        ok: true, started: true, invokeId: invId, providerSessionId: `sess-${role}`,
                        reportRef: path.relative(projectRoot, p).split(path.sep).join("/"),
                        output, preSnapshot: guard.pre,
                        postSnapshot: pwb.capturePhaseInvocationSnapshot(guard.resolution, guard.options),
                      };
                    };
                    const rel = p => path.relative(projectRoot, p).split(path.sep).join("/");

                    // 1) 无图稿：最小 {"status":"ready","findings":[]} 直接通过为 local
                    const pText = await api.prepareDesignRequestWithSource({
                      projectRoot, frameworkRoot, blueprintId: "AR90901", sessionRef: cfg.session + "#u_textonly",
                      fixedScale: "trivial", designIntent: { user_id: "u_textonly", publication: "local" },
                    });
                    const rfText = rel(pText.requestFile);
                    const resText = await pub.deliverDesignPublication(
                      { projectRoot, frameworkRoot, blueprintId: "AR90901", requestFile: rfText }, "direct",
                      async (_i, g) => {
                        const f = path.resolve(projectRoot, g.publicationScope.document);
                        fs.mkdirSync(path.dirname(f), { recursive: true });
                        fs.writeFileSync(f, cfg.textOnlyDraft, "utf8");
                        return makeInv("design-publication-author", "t-a1", JSON.stringify({ status: "ready", document: g.publicationScope.document, resources: [], editor_sources: [], view_paths: [] }), g);
                      },
                      rt,
                      async (_i, g) => makeInv("design-publication-verifier", "t-v1", JSON.stringify({ status: "ready", findings: [] }), g),
                    );

                    // 2) 三张图（稿内一张、f1.svg、f2.svg）：
                    //    第 1 轮漏 f2.svg 观察 -> waiting + feedback_invoke_id；
                    //    第 2 轮重复同样漏 f2.svg（无进展）-> 仍 waiting 不放行；
                    //    第 3 轮沿原 feedback_invoke_id 补齐三图观察 -> local（作者零重写）；
                    //    第 4 轮无改动重入 -> 复用既有结果（作者 0 次、读者 0 次）；
                    //    第 5 轮只改查看件 views/f1.png 字节（正文与 f1/f2.svg 均不动）-> 触发复审
                    const pThree = await api.prepareDesignRequestWithSource({
                      projectRoot, frameworkRoot, blueprintId: "AR90902", sessionRef: cfg.session + "#u_three",
                      fixedScale: "trivial", designIntent: { user_id: "u_three", publication: "local" },
                    });
                    const rfThree = rel(pThree.requestFile);
                    let aThree = 0, vThree = 0, threePaths = null, threeMode = "missing_one";
                    const authorThree = async (_i, g) => {
                      aThree++;
                      const outRoot = path.resolve(projectRoot, g.publicationScope.outputRoot);
                      const pubDir = path.join(outRoot, "AR", "figures", "publish");
                      const srcDir = path.join(outRoot, "AR", "story-src", "figures");
                      const viewDir = path.join(outRoot, "AR", "story-src", "views");
                      fs.mkdirSync(pubDir, { recursive: true }); fs.mkdirSync(srcDir, { recursive: true }); fs.mkdirSync(viewDir, { recursive: true });
                      fs.writeFileSync(path.join(pubDir, "f1.svg"), cfg.svg1, "utf8");
                      fs.writeFileSync(path.join(pubDir, "f2.svg"), cfg.svg2, "utf8");
                      fs.writeFileSync(path.join(srcDir, "f1.svg"), cfg.svg1, "utf8");
                      fs.writeFileSync(path.join(srcDir, "f2.svg"), cfg.svg2, "utf8");
                      fs.writeFileSync(path.join(viewDir, "f1.png"), Buffer.from(cfg.pngV1, "base64"));
                      const storyFile = path.resolve(projectRoot, g.publicationScope.document);
                      fs.mkdirSync(path.dirname(storyFile), { recursive: true });
                      fs.writeFileSync(storyFile, cfg.draft + "\n\n![f1](figures/publish/f1.svg)\n![f2](figures/publish/f2.svg)\n", "utf8");
                      threePaths = {
                        doc: g.publicationScope.document,
                        f1: rel(path.join(pubDir, "f1.svg")),
                        f2: rel(path.join(pubDir, "f2.svg")),
                        s1: rel(path.join(srcDir, "f1.svg")),
                        s2: rel(path.join(srcDir, "f2.svg")),
                        v1: rel(path.join(viewDir, "f1.png")),
                      };
                      return makeInv("design-publication-author", "th-a-" + aThree, JSON.stringify({
                        status: "ready", document: threePaths.doc,
                        resources: [threePaths.f1, threePaths.f2],
                        editor_sources: [{ resource: threePaths.f1, source: threePaths.s1 }, { resource: threePaths.f2, source: threePaths.s2 }],
                        view_paths: [threePaths.v1],
                      }), g);
                    };
                    const verifierThree = async (ins, g) => {
                      vThree++;
                      const inline = inlineFigure(ins);
                      const obs = [
                        { subject: inline, basis: "source", evidence: [inline], finding: "核对内联 Mermaid 源：A 到 B 方向正确；无显示要求，未实看渲染画面。" },
                        { subject: threePaths.f1, basis: "source", evidence: [threePaths.f1, threePaths.s1], finding: "核对 f1.svg 与同版图源：业务步骤与正文一致；无显示要求，未实看画面。" },
                      ];
                      if (threeMode === "complete") {
                        obs.push({ subject: threePaths.f2, basis: "source", evidence: [threePaths.f2, threePaths.s2], finding: "核对 f2.svg 与同版图源：异常回退分支与正文一致；无显示要求，未实看画面。" });
                      }
                      return makeInv("design-publication-verifier", "th-v-" + vThree, JSON.stringify({ status: "ready", findings: [], observations: obs }), g);
                    };
                    const rMiss = await pub.deliverDesignPublication({ projectRoot, frameworkRoot, blueprintId: "AR90902", requestFile: rfThree }, "direct", authorThree, rt, verifierThree);
                    const aAfterMiss = aThree, vAfterMiss = vThree;
                    // 无进展重入（不交新证据也不改变模式）
                    const rNoProg = await pub.deliverDesignPublication({ projectRoot, frameworkRoot, blueprintId: "AR90902", requestFile: rfThree }, "direct", authorThree, rt, verifierThree);
                    const vAfterNoProg = vThree;
                    // 沿原 feedback_invoke_id 续办并补齐第 3 张图观察
                    threeMode = "complete";
                    const rFixed = await pub.deliverDesignPublication(
                      {
                        projectRoot, frameworkRoot, blueprintId: "AR90902", requestFile: rfThree,
                        publicationResponse: { feedback_invoke_id: rMiss.feedback_invoke_id, explanation: "已补齐 f2.svg 源观察", evidence_refs: [threePaths.f2] },
                      },
                      "direct", authorThree, rt, verifierThree,
                    );
                    const aAfterFixed = aThree, vAfterFixed = vThree;
                    // 已完成后无变动重入 -> 复用，零新增作者与读者调用
                    const rReuse = await pub.deliverDesignPublication({ projectRoot, frameworkRoot, blueprintId: "AR90902", requestFile: rfThree }, "direct", authorThree, rt, verifierThree);
                    const aAfterReuse = aThree, vAfterReuse = vThree;
                    // 只改查看件 views/f1.png（正文与 f1/f2.svg 字节不变）-> 不得沿用旧审核
                    fs.writeFileSync(path.join(projectRoot, threePaths.v1), Buffer.from(cfg.pngV2, "base64"));
                    const descAfterViewEdit = pub.describeDesignPublication({ projectRoot, frameworkRoot, blueprintId: "AR90902", requestFile: rfThree });
                    const rAfterViewEdit = await pub.deliverDesignPublication({ projectRoot, frameworkRoot, blueprintId: "AR90902", requestFile: rfThree }, "direct", authorThree, rt, verifierThree);
                    const vAfterViewEdit = vThree;

                    // 3) 必要显示缺证：用户要求目视检查流程图裁切，但读者仅交 basis:"source" -> waiting(missing_evidence) 绝不放行
                    const pDisp = await api.prepareDesignRequestWithSource({
                      projectRoot, frameworkRoot, blueprintId: "AR90903", sessionRef: cfg.session + "#u_display",
                      fixedScale: "trivial", designIntent: { user_id: "u_display", publication: "local" },
                    });
                    const rfDisp = rel(pDisp.requestFile);
                    let dispDoc = null;
                    const rDispWait = await pub.deliverDesignPublication(
                      { projectRoot, frameworkRoot, blueprintId: "AR90903", requestFile: rfDisp }, "direct",
                      async (_i, g) => {
                        dispDoc = g.publicationScope.document;
                        const f = path.resolve(projectRoot, dispDoc);
                        fs.mkdirSync(path.dirname(f), { recursive: true });
                        fs.writeFileSync(f, cfg.draft, "utf8");
                        return makeInv("design-publication-author", "d-a1", JSON.stringify({ status: "ready", document: dispDoc, resources: [], editor_sources: [], view_paths: [] }), g);
                      },
                      rt,
                      async (ins, g) => makeInv("design-publication-verifier", "d-v1", JSON.stringify({
                        status: "ready", findings: [],
                        observations: [{ subject: inlineFigure(ins), basis: "source", evidence: [inlineFigure(ins)], finding: "仅核对源码：A 到 B 方向正确，但未实看渲染画面。" }],
                      }), g),
                    );

                    // 4) 清理后的 story-acceptance.mjs：cu- 主体走 from_sources（无宿主 bound）直接报 missing_evidence，不凭目录/文件名猜单元范围
                    const accMod = await import(pathToFileURL(path.join(projectRoot, "doc/extensions/devops/base/skills/story/scripts/core/story-acceptance.mjs")).href);
                    const cuFromSrc = accMod.resolveApplicableAcceptance({
                      mode: "from_sources",
                      subjectId: "cu-FLOWBP--unit-a",
                      sources: [{ rel: "doc/features/FLOWBP/change-units/unit-a.yaml", doc: { change_unit_id: "unit-a", design_refs: [] } }],
                    });

                    console.log(JSON.stringify({
                      resText, rMiss, aAfterMiss, vAfterMiss, rNoProg, vAfterNoProg,
                      rFixed, aAfterFixed, vAfterFixed, rReuse, aAfterReuse, vAfterReuse,
                      viewCompleteBeforeRedeliver: descAfterViewEdit?.completion?.complete ?? null,
                      rAfterViewEdit, vAfterViewEdit,
                      rDispWait, cuFromSrc,
                    }));
                  })().catch(e => { console.error(e); process.exitCode = 1; });
                """, json.dumps({
                    "session": str(session),
                    "draft": DRAFT,
                    "textOnlyDraft": text_only_draft,
                    "svg1": svg1, "svg2": svg2,
                    "pngV1": base64.b64encode(png_v1).decode("ascii"),
                    "pngV2": base64.b64encode(png_v2).decode("ascii"),
                }))

                # 1) 无图最小回件直接 local
                self.assertEqual("local", res["resText"]["status"], res["resText"])
                # 2) 三图漏 f2.svg -> waiting 且点名 f2.svg；无进展不伪放行；沿原 feedback_invoke_id 补齐后 local 且作者零重写；已完成重入零调用
                self.assertEqual("waiting", res["rMiss"]["status"], res["rMiss"])
                self.assertTrue(res["rMiss"].get("feedback_invoke_id"), res["rMiss"])
                self.assertTrue(any("f2.svg" in str(f.get("problem")) for f in res["rMiss"].get("findings") or []), res["rMiss"])
                self.assertEqual("waiting", res["rNoProg"]["status"], res["rNoProg"])
                self.assertEqual(res["vAfterMiss"], res["vAfterNoProg"], "无新证据续办时宿主必须复用既有缺证暂停，不重复派读者")
                self.assertEqual("local", res["rFixed"]["status"], res["rFixed"])
                self.assertEqual(res["aAfterMiss"], res["aAfterFixed"], "补齐读者观察不得重派作者重写正文")
                self.assertEqual("local", res["rReuse"]["status"], res["rReuse"])
                self.assertEqual(res["aAfterFixed"], res["aAfterReuse"], "已接受稿无改动重入不得重派作者")
                self.assertEqual(res["vAfterFixed"], res["vAfterReuse"], "已接受稿无改动重入不得重派读者")
                # 只改查看件 PNG -> 旧审核失效，必须触发新审核
                self.assertFalse(res["viewCompleteBeforeRedeliver"], "修改查看件后旧同版审核必须立即失效")
                self.assertGreater(res["vAfterViewEdit"], res["vAfterReuse"], "修改查看件后必须重新审读")
                # 3) 必要显示缺证 -> waiting 且点名缺必要实际显示观察
                self.assertEqual("waiting", res["rDispWait"]["status"], res["rDispWait"])
                self.assertTrue(any("实际显示" in str(f.get("problem")) for f in res["rDispWait"].get("findings") or []), res["rDispWait"])
                # 4) story-acceptance.mjs 对 cu- 主体无 bound 时明报 missing_evidence，不猜单元范围
                self.assertEqual("missing_evidence", res["cuFromSrc"]["status"], res["cuFromSrc"])


class OneReadingOfTheStory(unittest.TestCase):
    """同一稿经作者自查、收件解析、末稿检查和本地检查，对图、引用和编号的判断一致。"""

    FID = "PARSE1"
    HOME = f"doc/features/{FID}/AR"
    STORY = f"{HOME}/story.md"
    CORE = "doc/extensions/devops/base/skills/story/scripts/core"
    HOOKS = "doc/extensions/devops/base/hooks/blueprint"

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name) / "proj"
        consumer(self.root)

    def put(self, rel, body):
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(body if isinstance(body, bytes) else body.encode("utf8"))
        return {"path": rel, "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}

    def signed(self, *rels):
        return [{"path": r, "sha256": hashlib.sha256((self.root / r).read_bytes()).hexdigest()} for r in rels]

    def call(self, hook, payload):
        return native(self.root, """
          import(require('node:url').pathToFileURL(path.join(projectRoot, args[0]))).then(async m =>
            console.log(JSON.stringify(await m.default(JSON.parse(fs.readFileSync(args[1], 'utf8'))))));
        """, f"{self.HOOKS}/{hook}", str(self.root / self.put("payload.json", json.dumps({"project_root": str(self.root), **payload}, ensure_ascii=False))["path"]))

    def describe(self, resources=(), **kw):
        payload = {"scope_sha256": "ab" * 32, "document": self.signed(self.STORY)[0], "resources": self.signed(*resources), **kw}
        res = self.call("story-describe.mjs", payload)
        self.assertEqual("success", res["status"], res)
        return res

    def tool(self, inputs, outputs, writes=None):
        return self.call("story-tool.mjs", {
            "output_root": f"doc/features/{self.FID}", "document": self.STORY, "scratch_dir": "scratch", "input": inputs, "output": outputs,
            "allowed_writes": [{"path": w, "match": "exact"} for w in (writes if writes is not None else outputs)]})

    def check(self):
        proc = subprocess.run(["node", str(self.root / self.CORE / "story-cli.mjs"), "check", "--feature", self.FID, "--project-root", str(self.root)],
                              cwd=self.root, capture_output=True, text=True, encoding="utf8")
        return json.loads(proc.stdout)

    def test_the_same_defects_are_seen_at_all_four_places(self):
        from test_figure_view import svg
        contract = "doc/extensions/devops/base/skills/story/contracts/story-chapters.json"
        ok, orphan = f"{self.HOME}/figures/publish/flow.svg", f"{self.HOME}/attachments/home.png"
        self.put(ok, svg('<text>once = 1</text>'))
        self.put(orphan, b"\x89PNG\r\n\x1a\n")
        self.put(f"{self.HOME}/figures/publish/evil.svg", svg('<rect onclick="x()"/>'))
        self.put(self.STORY, DRAFT + "\n![流程](figures/publish/flow.svg)\n![坏图](figures/publish/evil.svg)\n[清单](attachments/none.csv)\n![写坏](a b.png)\n")
        listed = [ok, f"{self.HOME}/figures/publish/evil.svg"]
        problems = lambda rows: {p for p in rows if "evil.svg" in p or "none.csv" in p or "a b.png" in p or "flow.svg" in p}

        described = self.describe(listed)
        want = problems(f["problem"] for f in described["findings"])
        self.assertEqual(3, len(want), described["findings"])
        self.assertTrue(any("脚本或事件" in p and "evil.svg" in p for p in want), want)
        self.assertFalse(any("flow.svg" in p for p in want), "标签文字里的 once = 1 不是事件")
        validated = self.call("story-validate.mjs", {
            "scope_sha256": "ab" * 32, "document": self.signed(self.STORY)[0], "resources": self.signed(*listed), "sources": [], "rule_refs": [],
            "editor_sources": [], "view_paths": [], "acceptance": {"kind": "none", "ids": []}, "validation_inputs": self.signed(contract)})
        self.assertEqual(want, problems(f["problem"] for f in validated["validation"]["findings"]))
        self.assertEqual("success", self.tool([self.STORY, *listed], ["scratch/precheck.json"], [])["status"])
        self.assertEqual(want, problems(json.loads((self.root / "scratch/precheck.json").read_text(encoding="utf8"))["problems"]))
        self.assertEqual(want, problems(self.check()["problems"]))

        # 没签入的同名文件不从旁处补：报缺证，移进清单就关闭；交了没用到的资源是误列，移出清单就关闭
        self.put("elsewhere/none.csv", "a,b\n")
        gap = [f for f in described["findings"] if "none.csv" in f["problem"]]
        self.assertEqual(["missing_evidence"], [f["kind"] for f in gap])
        self.put(f"{self.HOME}/attachments/none.csv", "a,b\n")
        added = self.describe([*listed, f"{self.HOME}/attachments/none.csv", orphan])
        self.assertFalse([f for f in added["findings"] if "none.csv" in f["problem"]])
        self.assertEqual([orphan], [f["evidence"][0] for f in added["findings"] if "没有被正文引用" in f["problem"]])

    def test_a_finished_draft_received_on_its_originals_needs_no_invented_numbers(self):
        """只核收已有的稿：依据是业务原件时没有编号可核也照常查稿；本该有正式设计却没签入的，仍是缺证。"""
        contract, source = "doc/extensions/devops/base/skills/story/contracts/story-chapters.json", "docs/需求.md"
        self.put(self.STORY, DRAFT)
        self.put(source, "# 需求\n\n支付成功以后短信通知。\n")
        run = lambda basis, *rels: self.call("story-validate.mjs", {
            "scope_sha256": "ab" * 32, "subject_id": self.FID, "document": self.signed(self.STORY)[0], "resources": [], "sources": self.signed(*rels), "rule_refs": [], "editor_sources": [],
            "view_paths": [], "acceptance": {"kind": "from_sources"}, "basis": basis, "validation_inputs": self.signed(contract)})["validation"]
        before = (self.root / self.STORY).read_bytes()
        got = run({"kind": "sources", "sha256": "c" * 64}, source)
        self.assertEqual(("pass", []), (got["status"], got["applicable_acceptance_ids"]), got)
        self.assertIn("不说明依据已经充分", got["no_applicable_reason"])
        self.assertEqual(before, (self.root / self.STORY).read_bytes())
        self.put(self.STORY, DRAFT.replace("## 1", "## 9", 1) + "\n![写坏](a b.png)\n")
        self.assertEqual("findings", run({"kind": "sources", "sha256": "c" * 64}, source)["status"], "没有编号不等于免查稿件")
        self.put(self.STORY, DRAFT)
        lacking = run({"kind": "full", "sha256": "c" * 64}, source)
        self.assertEqual(["missing_evidence"], [f["kind"] for f in lacking["findings"]], lacking)

    def test_figures_sources_and_views_are_located_one_by_one(self):
        from test_figure_view import svg
        flow, shot, mmd, view = (f"{self.HOME}/{p}" for p in ("figures/publish/flow.svg", "attachments/result.png", "story-src/figures/flow.mmd", "story-src/views/flow.png"))
        source = "flowchart LR\nA-->B\n"
        bound = svg(f"<!-- story-figure-source-sha256:{hashlib.sha256(source.encode()).hexdigest()} -->")
        self.put(flow, bound), self.put(shot, b"\x89PNG\r\n\x1a\n"), self.put(mmd, source), self.put(view, b"\x89PNG\r\n\x1a\nview")
        self.put(self.STORY, DRAFT + "\n![付款流程图](figures/publish/flow.svg)\n![结果](attachments/result.png)\n"
                 "\n```text\n![示例](figures/ghost.svg)\n```\n<!-- ![注释](figures/ghost2.svg) -->\n`![行内](figures/ghost3.svg)`\n")
        extra = {"editor_sources": [{"resource": flow, "source": mmd, "sha256": self.signed(mmd)[0]["sha256"]}], "view_paths": self.signed(view)}
        res = self.describe([flow, shot], **extra)
        self.assertEqual([], res["findings"])
        self.assertTrue(res["requires_reference_evidence"])
        by = {s["subject"]: s for s in res["subjects"]}
        [mermaid] = [s for s in by if s.startswith(self.STORY)]
        self.assertRegex(mermaid, r"#fig-[0-9a-f]{8}$")
        self.assertEqual([mermaid], by[mermaid]["source_refs"])
        self.assertEqual([[flow, mmd], True, False], [by[flow][k] for k in ("source_refs", "source_allowed", "display_required")])
        self.assertEqual([(flow, "object", True), (view, "identified", False)], [(v["path"], v["association"], v["native_only"]) for v in by[flow]["views"]])
        self.assertEqual([False, True], [by[shot][k] for k in ("source_allowed", "display_required")])
        # 图源换了版，照旧图源做的 SVG 不能再用；少交图源是缺证，不是错
        self.put(mmd, source + "B-->C\n")
        extra["editor_sources"][0]["sha256"] = self.signed(mmd)[0]["sha256"]
        stale = self.describe([flow, shot], **extra)["findings"]
        self.assertEqual(["counterexample"], [f["kind"] for f in stale])
        self.assertIn("绑定旧源", stale[0]["problem"])
        block = "\n<!-- story-figure:flow:begin -->\n\n![flow](figures/publish/flow.svg)\n\n<!-- story-figure:flow:end -->\n"
        self.put(self.STORY, DRAFT + block)
        self.assertEqual(["missing_evidence"], [f["kind"] for f in self.describe([flow])["findings"]])
        # 签入之后变了就停下，不拿新字节充数；结果太大时停下，不截断
        drift = self.call("story-describe.mjs", {"scope_sha256": "x", "document": {"path": self.STORY, "sha256": "0" * 64}})
        self.assertEqual("signed_input_drift", drift["reason"])
        self.put(self.STORY, DRAFT + "".join(f"[附{i}](attachments/{'长' * 40}{i}.csv)\n" for i in range(400)))
        huge = self.call("story-describe.mjs", {"scope_sha256": "x", "document": self.signed(self.STORY)[0]})
        self.assertEqual("description_too_large", huge["reason"])

    def test_the_users_own_words_decide_which_pictures_must_be_looked_at(self):
        diagrams = ["```mermaid\nflowchart LR\nA-->B\n```", "```mermaid\nflowchart TD\nC-->D\n```", "```mermaid\nsequenceDiagram\nA->>B: x\n```"]
        flow_state = ["# 流程图\n```mermaid\nflowchart LR\nA-->B\n```", "# 状态图\n```mermaid\nstateDiagram-v2\nA --> B\n```"]
        both = "Story 中的图必须目视检查裁切和遮挡"
        cases = [(diagrams, *c) for c in (
            (["请目检流程图有无裁切"], [0, 1]), (["请目检取消流程图有无裁切"], [1]), ([both], [0, 1, 2]),
            (["Story 中的图不用目视检查裁切", "不用看裁切", "真机检查页面流程图裁切", "例如，请目检流程图有无裁切", f"> {both}", f"他说“{both}”", "建议目检流程图有无裁切", "请目检参考图有无裁切"], []),
            (["请目检流程图有无裁切", "更正：不用看裁切"], []), ([both, "更正：Story 中的图只核图义"], []), ([both, "更正：不用看裁切"], [0, 1, 2]),
            (["Story 中的图必须目检裁切，不能只核图义"], [0, 1, 2]), (["Story 中的图必须目检裁切，不要只检查图义"], [0, 1, 2]),
            (["流程图不能只核图义，必须目检"], [0, 1]), (["不需要检查代码但必须目检 Story 图裁切"], [0, 1, 2]),
            *((["Story 中的图必须目检裁切", t], [0, 1, 2]) for t in ("不能只核图义", "不要只检查图义", "不得只核图义", "不应只核图义", "别只核图义")),
            *(([t], [0, 1, 2]) for t in ("Story 中的图必须目检裁切，不应该只核图义", "不需要检查代码但要目检 Story 图裁切", "Story 中的图必须目检裁切但不用查看代码",
                                         "Story 中的图必须目检裁切，不能仅仅核图义", "Story 中的图必须目检裁切，并非只核图义", "Story 中的图不但要目检裁切，而且要核对遮挡")),
            (["Story 中的图必须目检裁切", "更正：流程图和时序图分别只核图义"], []))]
        # 第 2 张图的标题写着“取消流程图”，可以单独点名
        cases = [([diagrams[0], "# 取消流程图\n" + diagrams[1], "# 其他\n" + diagrams[2]], said, want) for _, said, want in cases]
        cases += [(flow_state, *c) for c in (
            (["Story 的流程图需要目检裁切，状态图只核图义。"], [0]), (["请目检流程图有无裁切，状态图不用看裁切。"], [0]), (["Story 流程图和状态图都要视觉还原原型。"], [0, 1]),
            (["请核对 Story 中的每张图是否与原型视觉一致。"], [0, 1]), (["不需要对 Story 的图进行目检裁切。"], []), (["无需验证应用页面，" + both + "。"], [0, 1]),
            ([both + "，无需验证应用页面。"], [0, 1]), (["Story 的图要目检裁切，没问题就可以归档。"], [0, 1]), (["请目检流程图，不用看裁切。"], []), (["请目检流程图裁切和遮挡，不用看裁切。"], [0]))]
        out = native(self.root, """
          import(require('node:url').pathToFileURL(path.join(projectRoot, args[0]))).then(({ describeStory }) => console.log(JSON.stringify(
            JSON.parse(fs.readFileSync(args[1], 'utf8')).map(([body, said]) => {
              const res = describeStory({ storyText: body.join('\\n\\n'), storyPath: 'AR/story.md', userMessages: said.map((text, i) => ({ id: 'm' + i, text })) });
              return { hit: res.subjects.flatMap((s, i) => (s.display_required ? [i] : [])), why: res.subjects.flatMap(s => s.requirements), gaps: res.findings.map(f => f.problem) };
            }))));
        """, f"{self.CORE}/story-check.mjs", str(self.root / self.put("cases.json", json.dumps([[b, s] for b, s, _ in cases], ensure_ascii=False))["path"]))
        for (_, said, want), got in zip(cases, out):
            self.assertEqual(want, got["hit"], said)
            self.assertTrue(all("用户消息 m" in w for w in got["why"]))
        # 点了名却没有这种图，规则要求看却一张都没有：报缺口，不交空清单
        self.put(self.STORY, DRAFT)
        named = self.describe(user_messages=[{"id": "m1", "text": "请目检时序图有无裁切"}])
        self.assertEqual(["missing_evidence"], [f["kind"] for f in named["findings"]])
        self.assertIn("要求目检时序图", named["findings"][0]["problem"])
        self.put(self.STORY, re.sub(r"(?:```|~~~)mermaid[\s\S]*?(?:```|~~~)\s*", "", DRAFT))
        self.assertIn("稿件里没有正式图", str(self.describe(display_required=True)["findings"]))
        self.assertEqual([], self.describe()["findings"], "没有显示要求的无图稿是合法稿")

    def test_an_unsafe_picture_stops_the_whole_write(self):
        from test_figure_view import svg
        src = f"{self.HOME}/story-src/figures"
        self.put(f"{src}/bad.svg", svg('<script>1</script>')), self.put(f"{src}/bad.mmd", "flowchart LR\nA-->B\n"), self.put(f"{src}/good.svg", svg('<text>once = 1</text>'))
        for name in "abc":
            self.put(f"材料/{name}.csv", name)
        att = lambda *names: [f"{self.HOME}/attachments/{n}" for n in names]
        for inputs, outputs in (([f"{src}/bad.svg"], att("bad.svg")), ([f"{src}/bad.svg", f"{src}/bad.mmd"], att("bad.svg")),
                                (["材料/a.csv", f"{src}/bad.svg", "材料/b.csv", "材料/c.csv"], att("a.csv", "bad.svg", "b.csv", "c.csv"))):
            self.assertEqual("invalid_svg_source", self.tool(inputs, outputs)["reason"])
            self.assertFalse((self.root / self.HOME / "attachments").exists(), "任何一件不合格，整次不写")
        self.assertEqual("success", self.tool(["材料/a.csv", f"{src}/good.svg", "材料/b.csv"], att("a.csv", "good.svg", "b.csv"))["status"])
        self.assertEqual((self.root / src / "good.svg").read_bytes(), (self.root / att("good.svg")[0]).read_bytes())
        self.assertEqual("empty_input", self.tool(["材料/a.csv", self.put("材料/空.csv", "")["path"]], att("d.csv", "e.csv"))["reason"])
        self.assertFalse((self.root / att("d.csv")[0]).exists(), "核完全部输入再写，不留半批")

    def number(self, chapter6):
        self.put(self.STORY, DRAFT.replace("## 6. 功能说明\n返回首页立即请求，刷新中保留旧值。", "## 6. 功能说明\n" + chapter6))
        before = (self.root / self.STORY).read_bytes()
        checked = self.check()
        self.assertEqual(before, (self.root / self.STORY).read_bytes(), "检查不改稿")
        return checked

    def test_a_group_left_unnumbered_is_reported_and_filled_in_one_go(self):
        missing = lambda res: [p for p in res["problems"] if "都没有编号" in p]
        tidy = lambda: self.tool([self.STORY], [self.STORY])
        text = lambda: (self.root / self.STORY).read_text(encoding="utf8")
        # 三级整组漏号、部分漏号、增删后错序都报错；整理一次写全，再跑没有差异
        for body, count in (("### 发起\n甲。\n### 展示\n乙。\n", 1), ("### 6.1 发起\n甲。\n### 展示\n乙。\n", 0), ("### 6.1 发起\n甲。\n### 6.3 展示\n乙，见 [发起](#61-发起)。\n", 0)):
            res = self.number(body)
            self.assertFalse(res["ok"])
            self.assertEqual(count, len(missing(res)), res["problems"])
            self.assertEqual("success", tidy()["status"])
            self.assertIn("### 6.1 发起", text())
            self.assertIn("### 6.2 展示", text())
            again = tidy()
            self.assertIn("没有改动", again["observations"][0])
            self.assertTrue(self.check()["ok"])
        self.assertTrue(self.number("返回首页立即请求。\n")["ok"], "只有段落的短章合法")

        # 四级整组无号：被链接指到就是独立小节，要编号；否则只请作者确认，字节不动
        plain = "### 6.1 发起\n#### 条件\n甲。\n#### 例外\n乙。\n"
        res = self.number(plain)
        self.assertTrue(res["ok"], res["problems"])
        self.assertEqual(["条件", "例外"], res["confirm_headings"][0]["headings"])
        kept = text()
        self.assertIn("请确认是否为独立小节", str(tidy()["observations"]))
        self.assertEqual(kept, text())
        res = self.number(plain + "详见 [例外](#例外)。\n")
        self.assertEqual(1, len(missing(res)), res["problems"])
        self.assertEqual("success", tidy()["status"])
        self.assertIn("#### 6.1.1 条件", text())
        self.assertIn("[例外](#612-例外)", text())
        # 作者给第一个写上编号，再整理一次同组补齐
        self.number(plain.replace("#### 条件", "#### 6.1.1 条件"))
        self.assertEqual("success", tidy()["status"])
        self.assertIn("#### 6.1.2 例外", text())
        # 有定不下来的链接就一处也不写
        self.number("### 发起\n#### 条件\n甲。\n### 展示\n#### 条件\n乙，见 [条件](#条件)。\n")
        kept = text()
        stop = tidy()
        self.assertEqual("numbering_undecided", stop["reason"])
        self.assertIn("对得上多节", stop["unlock_condition"])
        self.assertEqual(kept, text())

    def test_a_local_check_stays_inside_this_ticket(self):
        self.put("02-Feature/pay.ts", "secret source")
        self.put("doc/features/OTHER/AR/story.md", "other ticket")
        self.put(self.STORY, DRAFT + "\n见 [源码](../../../../02-Feature/pay.ts)、[别的单](../../OTHER/AR/story.md)。\n[断链](attachments/gone.csv)\n")
        reads = native(self.root, """
          const seen = [], real = fs.readFileSync;
          fs.readFileSync = (f, ...rest) => { if (typeof f !== 'number') seen.push(String(f)); return real(f, ...rest); };
          require('node:module').syncBuiltinESMExports();
          import(require('node:url').pathToFileURL(path.join(projectRoot, args[0]))).then(({ checkFile }) => {
            const res = checkFile({ root: projectRoot, feature: args[1], storyPath: path.join(projectRoot, args[2]), featureRel: 'doc/features/' + args[1] }, []);
            console.log(JSON.stringify({ res, seen }));
          });
        """, f"{self.CORE}/story-check.mjs", self.FID, self.STORY)
        self.assertEqual(["02-Feature/pay.ts", "doc/features/OTHER/AR/story.md"], [u["path"] for u in reads["res"]["unverified"]])
        self.assertEqual(["gone.csv"], [p.split("attachments/")[1][:8] for p in reads["res"]["problems"]])
        self.assertFalse([f for f in reads["seen"] if "pay.ts" in f or "OTHER" in f], "范围外的目标不读字节")

    def test_parsing_reads_only_signed_files_and_declared_code(self):
        from test_figure_view import svg
        flow = self.put(f"{self.HOME}/figures/publish/flow.svg", svg())["path"]
        self.put(f"{self.HOME}/attachments/unsigned.png", b"\x89PNG\r\n\x1a\n")
        self.put(self.STORY, DRAFT + "\n![流程](figures/publish/flow.svg)\n![没签入](attachments/unsigned.png)\n")
        manifest = yaml.safe_load((self.root / "doc/extensions/devops/manifest.yaml").read_text(encoding="utf8"))
        declared = {f"doc/extensions/devops/{rel}" for rel in manifest["bindings"]["story-write-knowledge"]["description_inputs"]}
        entry = f"{self.HOOKS}/story-describe.mjs"
        # 静态导入闭包就是声明的依赖
        closure, todo = set(), [entry]
        while todo:
            rel = todo.pop()
            for ref in re.findall(r"""from\s+['"](\.[^'"]+)['"]""", (self.root / rel).read_text(encoding="utf8")):
                hit = (self.root / rel).parent.joinpath(ref).resolve().relative_to(self.root.resolve()).as_posix()
                if hit not in closure:
                    closure.add(hit)
                    todo.append(hit)
        self.assertEqual(declared, closure)
        payload = self.put("payload.json", json.dumps({"project_root": str(self.root), "scope_sha256": "x", "document": self.signed(self.STORY)[0], "resources": self.signed(flow)}))["path"]
        run = native(self.root, """
          const { pathToFileURL } = require('node:url');
          const cp = require('node:child_process'), seen = [], ran = [], payload = JSON.parse(fs.readFileSync(args[1], 'utf8'));
          import(pathToFileURL(path.join(projectRoot, args[0]))).then(async ({ default: describe }) => {
            for (const name of ['readFileSync', 'openSync', 'readdirSync', 'opendirSync', 'createReadStream']) { const real = fs[name]; fs[name] = (f, ...rest) => { if (typeof f !== 'number') seen.push(String(f)); return real(f, ...rest); }; }
            for (const name of ['spawnSync', 'spawn', 'execFileSync', 'execSync']) { const real = cp[name]; cp[name] = (...a) => { ran.push(String(a[0])); return real(...a); }; }
            require('node:module').syncBuiltinESMExports();
            const res = await describe(payload);
            console.log(JSON.stringify({ status: res.status, gaps: res.findings.map(f => f.kind), seen, ran }));
          });
        """, entry, str(self.root / payload))
        self.assertEqual(("success", ["missing_evidence"], []), (run["status"], run["gaps"], run["ran"]))
        allowed = {(self.root / p).resolve() for p in (self.STORY, flow)}
        self.assertEqual(allowed, {Path(p).resolve() for p in run["seen"]})

    def test_a_drifted_diagram_comes_with_both_ready_made_commands(self):
        self.put(self.STORY, DRAFT)
        view = lambda *a: json.loads(subprocess.run(["node", str(self.root / self.CORE / "story-cli.mjs"), "view", "--feature", self.FID, "--project-root", str(self.root), *a],
                                                    cwd=self.root, capture_output=True, text=True, encoding="utf8").stdout)
        view("--mode", "prepare")
        [mmd] = (self.root / self.HOME / "story-src/figures").glob("*.mmd")
        mmd.write_text("flowchart LR\nX-->Y\n", encoding="utf8")
        [drift] = self.check()["figure_drift"]
        self.assertEqual([drift], view("--mode", "status")["figure_drift"])
        mirror = drift["sync_commands"]["mirror"]
        run = subprocess.run(["node", str(self.root / self.CORE / "story-cli.mjs"), *mirror, "--project-root", str(self.root)], cwd=self.root, capture_output=True, text=True, encoding="utf8")
        self.assertEqual(0, run.returncode, run.stdout)
        self.assertIn("X-->Y", (self.root / self.STORY).read_text(encoding="utf8"))
        self.assertNotIn("figure_drift", self.check())
