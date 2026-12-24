"""真实发布写界下的十章初稿与本地结构校验。"""
import base64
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

                # 显式停用 story-review 以验证 S09/S11 约定：缺审读绑定时 review_required 保留原生等待
                dis_rev = subprocess.run(
                    ["node", "-r", ts_reg, str(harness / "scripts" / "extension.ts"),
                     "disable", "--project-root", str(root), "--ability", "devops", "--binding", "story-review"],
                    cwd=str(harness), capture_output=True, text=True, encoding="utf8",
                )
                self.assertEqual(0, dis_rev.returncode, dis_rev.stdout + dis_rev.stderr)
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
                # 停用 story-review 时，review_required 必须保留原生等待，不能静默放行
                self.assertEqual("waiting", matrix["delivered"]["status"], matrix["delivered"])
                self.assertIn("独立审读", matrix["delivered"].get("reason", ""))

    def test_s11_structure_check_boundaries_and_native_independent_review_loop(self):
        """S11：精确编号边界、免刚性图/表/标题限制、退场旧 reader-review-task，以及原生独审否决→补证→复审→复用→仅换审读重审闭环。"""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "proj"
            consumer(root)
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
            harness = root / "framework" / "harness"
            ts_reg = str(harness / "node_modules" / "ts-node" / "register" / "transpile-only")
            en = subprocess.run(
                ["node", "-r", ts_reg, str(harness / "scripts" / "extension.ts"),
                 "enable", "--project-root", str(root), "--ability", "devops", "--binding", "story-policy"],
                cwd=str(harness), capture_output=True, text=True, encoding="utf8",
            )
            self.assertEqual(0, en.returncode, en.stdout + en.stderr)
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
                "doc/extensions/devops/base/hooks/blueprint/story-policy.mjs"));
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

    def test_r8_1_check_reuses_detail_and_distinguishes_standalone_unreviewed_verified_drift_ambiguous(self):
        """8.1：check 复用已解析的 ctx.row/detail，区分独立文件、受管未签发/未审、独审已通过、正文换版与多候选。"""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "proj"
            consumer(root)
            git_init_excluding_framework(root)

            # 1) 普通独立文件（无受管原请求）
            standalone = root / "doc/features/LOCAL-SOLO/AR/story.md"
            standalone.parent.mkdir(parents=True)
            standalone.write_text(DRAFT, encoding="utf8")
            r_solo = invoke(root, "check", "--feature", "LOCAL-SOLO", ok=True)
            self.assertFalse(r_solo["request_present"])
            self.assertFalse(r_solo["request_signed"])
            self.assertFalse(r_solo["publication_issued"])
            self.assertIsNone(r_solo["host_review_verified"])
            self.assertTrue(any("未关联受管原请求" in s for s in r_solo["unverified_scope"]), r_solo)

            # 2) 受管原请求存在但尚未签发草稿（请求存在 != 正式签发）
            harness = root / "framework" / "harness"
            ts_reg = str(harness / "node_modules/ts-node/register/transpile-only.js")
            subprocess.run(
                ["node", "-r", ts_reg, str(harness / "scripts/extension.ts"),
                 "enable", "--project-root", str(root), "--ability", "devops", "--binding", "story-policy"],
                cwd=str(harness), capture_output=True, text=True, encoding="utf8", check=True,
            )
            home = Path(tmp) / "host"
            session = home / "projects/r8-1.jsonl"
            session.parent.mkdir(parents=True)
            session.write_text(
                json.dumps({
                    "type": "user", "uuid": "u1", "sessionId": "r8-1", "cwd": str(root),
                    "timestamp": "2026-12-21T01:00:00Z",
                    "message": {"role": "user", "content": "按特别简单流程调整 AR88100 提示文案，交一份本地 Story。"},
                }, ensure_ascii=False) + "\n",
                encoding="utf8",
            )
            with patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": str(home)}):
                prep = native(root, r"""
                  const api = utils("automatic-request");
                  const pub = utils("design-publication");
                  const opts = { projectRoot, frameworkRoot, blueprintId: "AR88100" };
                  (async () => {
                    const p1 = await api.prepareDesignRequestWithSource({
                      ...opts, sessionRef: args[0] + "#u1",
                      designIntent: { user_id: "u1", publication: "local" },
                    });
                    const rf1 = path.relative(projectRoot, p1.requestFile).split(path.sep).join("/");
                    await pub.prepareDesignPublication({ ...opts, requestFile: rf1 });
                    const desc = pub.describeDesignPublication({ ...opts, requestFile: rf1 });
                    console.log(JSON.stringify({ rf1, output_root: desc?.output_root ?? null }));
                  })();
                """, str(session))
                rf1 = prep["rf1"]
                out_root = prep["output_root"] or "doc/features/AR88100"
                ar_story = root / out_root / "AR/story.md"
                ar_story.parent.mkdir(parents=True, exist_ok=True)
                ar_story.write_text(DRAFT, encoding="utf8")
                r_unissued = invoke(root, "check", "--feature", "AR88100", "--request-file", rf1, ok=True)
                self.assertTrue(r_unissued["request_present"], r_unissued)
                self.assertEqual(rf1, r_unissued["request_file"])
                self.assertFalse(r_unissued["publication_issued"], "请求存在不等于正式签发")
                self.assertFalse(r_unissued["request_signed"], "无已签发草稿不得标 request_signed=True")
                self.assertFalse(r_unissued["host_review_verified"], r_unissued)
                self.assertTrue(any("请求存在不等于正式签发" in s for s in r_unissued["unverified_scope"]), r_unissued)

                # 3) 经宿主完整签发并独立审读通过
                delivered = native(root, r"""
                  const pub = utils("design-publication");
                  const pwb = utils("phase-write-boundary");
                  const bpId = "AR88100";
                  const rf = args[0];
                  const runtimeDir = path.join(projectRoot, "doc/reports/r8-1-rt");
                  const writeReport = (role, invId, text) => {
                    const p = path.join(runtimeDir, "phases", role, invId, "report.md");
                    fs.mkdirSync(path.dirname(p), { recursive: true });
                    fs.writeFileSync(p, text, "utf8");
                    return path.relative(projectRoot, p).split(path.sep).join("/");
                  };
                  let writtenDoc = null;
                  const author = async (_ins, guard) => {
                    writtenDoc = guard.resolution.domains[0].path;
                    const target = path.join(projectRoot, writtenDoc);
                    fs.mkdirSync(path.dirname(target), { recursive: true });
                    fs.writeFileSync(target, args[1], "utf8");
                    const out = '{"status":"ready"}';
                    const postSnapshot = pwb.capturePhaseInvocationSnapshot(guard.resolution, guard.options);
                    return { ok: true, started: true, invokeId: "r8-a1", providerSessionId: "s-author", reportRef: writeReport("design-publication-author", "r8-a1", out), output: out, preSnapshot: guard.pre, postSnapshot };
                  };
                  const verifier = async (_ins, guard) => {
                    const mmdRef = writtenDoc + "#mermaid-1";
                    const out = JSON.stringify({
                      status: "ready",
                      findings: [],
                      observations: [{
                        subject: mmdRef,
                        basis: "source",
                        evidence: [mmdRef],
                        finding: "核对内联 Mermaid 流程图源：A 到 B 的流程方向与正文一致；本单无显示要求，未实看渲染画面。",
                      }],
                    });
                    const postSnapshot = pwb.capturePhaseInvocationSnapshot(guard.resolution, guard.options);
                    return { ok: true, started: true, invokeId: "r8-v1", providerSessionId: "s-verifier", reportRef: writeReport("design-publication-verifier", "r8-v1", out), output: out, preSnapshot: guard.pre, postSnapshot };
                  };
                  (async () => {
                    const res = await pub.deliverDesignPublication({ projectRoot, frameworkRoot, blueprintId: bpId, requestFile: rf }, "direct", author, runtimeDir, verifier);
                    const desc = pub.describeDesignPublication({ projectRoot, frameworkRoot, blueprintId: bpId, requestFile: rf });
                    console.log(JSON.stringify({ res, document: desc?.document ?? null }));
                  })();
                """, rf1, DRAFT)
                self.assertEqual("local", delivered["res"]["status"], delivered)
                actual_story = root / delivered["document"]
                r_verified = invoke(root, "check", "--feature", "AR88100", "--request-file", rf1, ok=True)
                self.assertTrue(r_verified["publication_issued"], r_verified)
                self.assertTrue(r_verified["draft_sha256_matches"], r_verified)
                self.assertTrue(r_verified["host_review_required"], r_verified)
                self.assertTrue(r_verified["host_review_verified"], r_verified)
                self.assertTrue(r_verified["host_accepted"], r_verified)

                # 4) 磁盘正文换版（改动 1 字）：旧独审与接受必须立即失效
                actual_story.write_text(DRAFT + "\n补充未审句子。\n", encoding="utf8")
                r_drifted = invoke(root, "check", "--feature", "AR88100", "--request-file", rf1, ok=True)
                self.assertFalse(r_drifted["draft_sha256_matches"], r_drifted)
                self.assertFalse(r_drifted["host_review_verified"], r_drifted)
                self.assertFalse(r_drifted["host_accepted"], r_drifted)
                self.assertTrue(any("换版" in s for s in r_drifted["unverified_scope"]), r_drifted)

                # 5) 多候选原请求未传 --request-file 时返回 ambiguous_request，不猜稿
                dup_req = (root / rf1).parent.parent / "alt-req" / "component-design" / "request.json"
                dup_req.parent.mkdir(parents=True, exist_ok=True)
                dup_req.write_text((root / rf1).read_text(encoding="utf8"), encoding="utf8")
                r_amb = invoke(root, "check", "--feature", "AR88100", ok=False)
                self.assertEqual("ambiguous_request", r_amb["error"]["rule"], r_amb)
                self.assertGreaterEqual(len(r_amb.get("candidates", [])), 2, r_amb)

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
            self.assertIn("已收到", write_md)
            self.assertIn("needs_owner", write_md)
            self.assertIn("unverified_not_in_input", write_md)
            self.assertIn("checked_document_sha256", write_md)
            self.assertIn("三步独立读稿", review_md)
            self.assertIn("仅有 SVG 转 PNG", svg_md)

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
            req_file.write_text(json.dumps({
                "blueprint_id": "DEEP",
                "blueprint_binding": {"acceptance_ids": ["AC-001", "AC-009"]},
            }, ensure_ascii=False), encoding="utf8")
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
            self.assertIn("AC-009", pw_text)
            # 未传入的 unpassed.md 只能标未传入，不得给已核链接
            self.assertNotIn("](../../../../doc/reports/request/DEEP/external-source/batch-1/readable/unpassed.md)", pw_text)

            # 2) Helper B：交前结构自查（纯内存、检出缺号 AC-009、未传图源/图片记 unverified_not_in_input 而不扫盘）
            r_check = call_tool({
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
            write_md = (root / "doc/extensions/devops/base/skills/story/phases/story-write.md").read_text(encoding="utf8")
            self.assertIn("ASCII 短图", write_md)
            self.assertIn("ASCII 不进入图源镜像、SVG 切换或归档附件", write_md)
            self.assertIn("提交申请后，页面显示“已收到”仅说明受理", write_md)
            self.assertIn("来源侧", write_md)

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

            # 1) R12：工具分支示范仅保留在 reference/svg.md 一处，默认仅产出正式 SVG，不把 PNG 写成完成增强的唯一前提
            write_md = (root / "doc/extensions/devops/base/skills/story/phases/story-write.md").read_text(encoding="utf8")
            svg_md = (root / "doc/extensions/devops/base/skills/story/reference/svg.md").read_text(encoding="utf8")
            self.assertIn("../reference/svg.md#工具分支示范", write_md)
            self.assertNotIn("views/flow.png", write_md, "story-write.md 不应重复强制 SVG+PNG 成对调用示例")
            self.assertIn("## 工具分支示范", svg_md)
            self.assertIn("无 `sharp` 亦可交付", svg_md)
            self.assertIn("仅产出带同版图源绑定的正式 SVG", svg_md)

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
                  providedFiles: new Map(),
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

            # 5) S17：第 9 章存量可达路径、第 10 章三类观测要素及 story-tool 纯签入内存派生（材料组/图去向/内联契约/开关/知识摘要，零越权读 materials.json）
            contract = json.loads((root / "doc/extensions/devops/base/skills/story/contracts/story-chapters.json").read_text(encoding="utf8"))
            ch9 = next(c for c in contract["chapters"] if c["id"] == "09-rollout")
            ch10 = next(c for c in contract["chapters"] if c["id"] == "10-appendix")
            self.assertEqual(10, len(contract["chapters"]))
            self.assertEqual(7, len(ch10["starter"]["sections"]))
            self.assertNotIn("subsections", ch10)
            for field in (ch9["guide"], ch9["questions"][2], ch9["starter"]["sections"][1]["hint"]):
                self.assertIn("存量与在途用户仍可到达的查看、撤销、续办路径", field)
            for field in (ch10["questions"][2], ch10["starter"]["sections"][5]["hint"]):
                self.assertIn("诊断日志、运维上报、业务统计", field)
                self.assertIn("跨日与去重", field)
            review_md = (root / "doc/extensions/devops/base/skills/story/phases/story-review.md").read_text(encoding="utf8")
            self.assertIn("存量与在途用户仍可到达的查看、撤销、续办路径", review_md)
            self.assertIn("诊断日志、运维上报、业务统计", review_md)
            self.assertIn("诊断日志、运维上报、业务统计", write_md)
            self.assertIn("存量与在途用户仍可到达的查看、撤销、续办路径", write_md)
            self.assertIn("三级至六级独立子节", write_md)

            # 构造纯受管签入集合（无 AR/story-src/materials.json，且放一份未传入图验证不扫盘）
            import yaml
            s17_batch = root / "doc/reports/request/S17T/external-source/batch-1"
            (s17_batch / "readable").mkdir(parents=True)
            (s17_batch / "originals").mkdir(parents=True)
            p1_rel = "doc/reports/request/S17T/external-source/batch-1/readable/prd.part1.md"
            p2_rel = "doc/reports/request/S17T/external-source/batch-1/readable/prd.part2.md"
            img_emb_rel = "doc/reports/request/S17T/external-source/batch-1/originals/emb-flow.png"
            img_std_rel = "doc/reports/request/S17T/external-source/batch-1/originals/ui-detail.png"
            pub_src_rel = "doc/reports/request/S17T/external-source/batch-1/originals/pub-wireframe.png"
            (root / p1_rel).write_text("# 产品需求 第一片\n正文\n", encoding="utf8")
            (root / p2_rel).write_text("# 产品需求 第二片\n尾部例外\n", encoding="utf8")
            (root / img_emb_rel).write_bytes(b"\x89PNG\r\n\x1a\nemb")
            (root / img_std_rel).write_bytes(b"\x89PNG\r\n\x1a\nstd")
            (root / pub_src_rel).write_bytes(b"\x89PNG\r\n\x1a\npub")
            mat17_rel = "doc/reports/request/S17T/external-source/batch-1/requirement-source-materialization.json"
            (root / mat17_rel).write_text(json.dumps({
                "artifact": "requirement-source-materialization@1",
                "blueprint_id": "S17T", "component_id": "S17T",
                "items": [
                    {
                        "item_id": "i-1", "source_ref": p1_rel, "source_revision": "r2",
                        "source_sha256": "sha256:" + "1" * 64,
                        "origin": {
                            "name": "prd.docx", "sha256": "sha256:" + "a" * 64, "part": 1, "total_parts": 2,
                            "images": [{"source": "emb-flow.png", "path": img_emb_rel, "sha256": "sha256:" + "b" * 64}],
                        },
                    },
                    {
                        "item_id": "i-2", "source_ref": p2_rel, "source_revision": "r2",
                        "source_sha256": "sha256:" + "2" * 64,
                        "origin": {"name": "prd.docx", "sha256": "sha256:" + "a" * 64, "part": 2, "total_parts": 2},
                    },
                ],
                "standalone_images": [
                    {"source": "ui-detail.png", "path": img_std_rel, "sha256": "sha256:" + "c" * 64},
                ],
            }, ensure_ascii=False), encoding="utf8")
            req17_rel = "doc/reports/request/S17T/component-design/request.json"
            (root / req17_rel).parent.mkdir(parents=True)
            (root / req17_rel).write_text(json.dumps({
                "blueprint_id": "S17T",
                "blueprint_binding": {"acceptance_ids": ["AC-001"]},
                "external_source": {
                    "locator": "S17T",
                    "materialization": mat17_rel,
                    "publication_sources": [{"path": pub_src_rel, "sha256": "sha256:" + "d" * 64}],
                },
            }, ensure_ascii=False), encoding="utf8")
            bp17_rel = "doc/features/S17T/blueprint/component-blueprint.yaml"
            (root / bp17_rel).parent.mkdir(parents=True)
            (root / bp17_rel).write_text(yaml.safe_dump({
                "blueprint_id": "S17T", "component_id": "S17T",
                "app_lens": {"feature_flags": {"disposition": "applicable", "flags": ["wallet_nfc_v2"]}},
                "contracts": [{
                    "contract_id": "nfc-enable-api",
                    "owner": "wallet-team",
                    "operation": {"operation_id": "enableNfcCard", "direction": "outbound", "version": "v1"},
                    "request_dto": {"fields": [{"field_id": "cardNo", "type": "string", "required": True, "nullable": False}]},
                    "response_dto": {"fields": [{"field_id": "status", "type": "string", "required": True, "nullable": False}]},
                    "errors": {"codes": ["ERR_LOCKED"]},
                    "provenance": {"source_kind": "external_contract"},
                }],
                "design_views": [{
                    "view_id": "development",
                    "nodes": [{
                        "node_id": "nfc-node", "owner": "wallet-team",
                        "acceptance": {
                            "criteria": [{"id": "AC-001", "description": "开关关闭后存量可撤销", "expected_result": "显示终止凭据"}],
                            "boundaries": [{"id": "BD-001", "condition": "回退旧版无入口"}],
                        },
                    }],
                }],
                "decisions_and_gaps": {"gaps": [{"gap_id": "GAP-1", "summary": "运营补偿时限待确认"}]},
            }, allow_unicode=True, sort_keys=False), encoding="utf8")
            # 确认无 AR/story-src/materials.json，且放一份同名误导文件验证不按 basename 猜
            self.assertFalse((root / "doc/features/S17T/AR/story-src/materials.json").exists())
            story17_rel = "doc/features/S17T/AR/story.md"
            (root / story17_rel).parent.mkdir(parents=True)
            # 正例：正文引用 emb-flow.png，附录链接 prd.part1.md 并标明 ui-detail.png 与 pub-wireframe.png 摘要
            story17_ok = (
                DRAFT.replace("返回首页立即请求", f"返回首页立即请求\n\n![内嵌流图](../../../../{img_emb_rel})\n")
                + f"\n- [prd.docx](../../../../{p1_rel})（orig=`{'a'*12}`）\n"
                + f"- 仅取图/未贴入说明：`{img_std_rel}`（sha256:{'c'*12}）、`{pub_src_rel}`（sha256:{'d'*12}）。\n"
            )
            (root / story17_rel).write_text(story17_ok, encoding="utf8")
            scratch17 = "doc/reports/request/S17T/scratch"
            km_rel = "doc/extensions/devops/knowledge/manifest.yaml"
            km_obj = yaml.safe_load((root / km_rel).read_text(encoding="utf8"))
            en_k_rel = "doc/extensions/devops/knowledge/" + next(r["path"] for r in km_obj["entries"] if r.get("enabled"))
            s17_res = native(root, r"""
              const url = require('node:url').pathToFileURL(path.join(projectRoot,
                'doc/extensions/devops/base/hooks/blueprint/story-tool.mjs'));
              import(url).then(async ({ default: runTool }) => {
                const baseInputs = JSON.parse(args[0]);
                const pw = await runTool({
                  project_root: projectRoot, output_root: 'doc/features/S17T', document: args[1],
                  request_file: args[2], scratch_dir: args[3],
                  input: baseInputs, output: [args[3] + '/prewrite.md'], allowed_writes: [],
                });
                const pcOk = await runTool({
                  project_root: projectRoot, output_root: 'doc/features/S17T', document: args[1],
                  request_file: args[2], scratch_dir: args[3],
                  input: [args[1], ...baseInputs], output: [args[3] + '/precheck-ok.json'], allowed_writes: [],
                });
                // 反例：拿掉 ui-detail.png 的路径与摘要，仅写裸文件名 ui-detail.png -> 必须命中 unaccounted_images
                const badText = fs.readFileSync(path.join(projectRoot, args[1]), 'utf8')
                  .replace(args[4], '仅提裸文件名 ui-detail.png');
                fs.writeFileSync(path.join(projectRoot, args[1]), badText, 'utf8');
                const pcBad = await runTool({
                  project_root: projectRoot, output_root: 'doc/features/S17T', document: args[1],
                  request_file: args[2], scratch_dir: args[3],
                  input: [args[1], ...baseInputs], output: [args[3] + '/precheck-bad.json'], allowed_writes: [],
                });
                console.log(JSON.stringify({ pw, pcOk, pcBad }));
              });
            """, json.dumps([mat17_rel, p1_rel, img_emb_rel, req17_rel, bp17_rel, km_rel, en_k_rel]),
               story17_rel, req17_rel, scratch17, f"`{img_std_rel}`（sha256:{'c'*12}）")
            self.assertEqual("success", s17_res["pw"]["status"], s17_res["pw"])
            self.assertEqual("success", s17_res["pcOk"]["status"], s17_res["pcOk"])
            self.assertEqual("success", s17_res["pcBad"]["status"], s17_res["pcBad"])
            pw17 = (root / scratch17 / "prewrite.md").read_text(encoding="utf8")
            self.assertIn("prd.docx", pw17)
            self.assertIn("nfc-enable-api", pw17)
            self.assertIn("wallet_nfc_v2", pw17)
            self.assertIn("GAP-1", pw17)
            self.assertIn("设计契约", pw17)
            self.assertIn("待决", pw17)
            self.assertIn("publication_sources", pw17)
            self.assertIn("末片未传入，不得定尾部例外", pw17)
            self.assertIn("unverified_not_in_input", pw17)
            pc_ok = json.loads((root / scratch17 / "precheck-ok.json").read_text(encoding="utf8"))
            self.assertEqual([], pc_ok["material_ledger"]["unaccounted_groups"], pc_ok["material_ledger"])
            self.assertEqual([], pc_ok["material_ledger"]["unaccounted_images"], pc_ok["material_ledger"])
            self.assertEqual(1, len(pc_ok["blueprint_summary"]["contracts"]))
            self.assertEqual("cardNo", pc_ok["blueprint_summary"]["contracts"][0]["request_fields"][0]["field_id"])
            self.assertTrue(pc_ok["blueprint_summary"]["enabled_knowledge"])
            pc_bad = json.loads((root / scratch17 / "precheck-bad.json").read_text(encoding="utf8"))
            self.assertIn(img_std_rel, pc_bad["material_ledger"]["unaccounted_images"], "仅提裸文件名不得替代规范路径或摘要")

    def test_s05_story_validate_protocol_coordinator_entries_and_dependency_invalidation(self):
        """S05：story.validate@1 生产动作、entries --purpose validation、bound/none/from_sources、counterexample vs missing_evidence、依赖改版失效与协调器真闭环。"""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "proj"
            consumer(root)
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

            # 1) 默认关闭 story-validation：local_story 不把 validation 当必选；validation 报 binding_unavailable；未知 purpose 显式报错不回退 general；selectStoryValidation 为空
            p_loc = subprocess.run(["node", str(entries_mjs), "--project-root", str(root), "--action", "check", "--purpose", "local_story"],
                                   cwd=str(root), capture_output=True, text=True, encoding="utf8")
            loc_out = json.loads(p_loc.stdout)
            self.assertEqual([], loc_out["missing_for_purpose"], loc_out)

            p_val_off = subprocess.run(["node", str(entries_mjs), "--project-root", str(root), "--action", "check", "--purpose", "validation"],
                                       cwd=str(root), capture_output=True, text=True, encoding="utf8")
            self.assertEqual(1, p_val_off.returncode, p_val_off.stdout + p_val_off.stderr)
            val_off = json.loads(p_val_off.stdout)
            self.assertEqual("binding_unavailable", val_off["status"], val_off)
            self.assertTrue(any("story-validation" in m for m in val_off["missing_for_purpose"]))

            unselected_check = native(root, r"""
              const sel = utils("story-publication-validation").selectStoryValidation(projectRoot, frameworkRoot, "devops");
              console.log(JSON.stringify({ selected: Boolean(sel) }));
            """)
            self.assertFalse(unselected_check["selected"], "默认关闭时宿主不得选中 story-validation")

            p_bogus = subprocess.run(["node", str(entries_mjs), "--project-root", str(root), "--action", "check", "--purpose", "unknown_x"],
                                     cwd=str(root), capture_output=True, text=True, encoding="utf8")
            self.assertEqual(2, p_bogus.returncode, p_bogus.stdout + p_bogus.stderr)
            self.assertIn("不支持的 --purpose", p_bogus.stderr)

            # 2) 原生启用 story-validation 与 story-policy，核 entries --purpose validation 通过
            for bind in ("story-policy", "story-validation"):
                en = subprocess.run(["node", "-r", ts_reg, str(harness / "scripts/extension.ts"),
                                     "enable", "--project-root", str(root), "--ability", "devops", "--binding", bind],
                                    cwd=str(harness), capture_output=True, text=True, encoding="utf8")
                self.assertEqual(0, en.returncode, en.stdout + en.stderr)
            p_val_on = subprocess.run(["node", str(entries_mjs), "--project-root", str(root), "--action", "check", "--purpose", "validation"],
                                      cwd=str(root), capture_output=True, text=True, encoding="utf8")
            val_on = json.loads(p_val_on.stdout)
            self.assertEqual([], val_on["missing_for_purpose"], val_on)
            self.assertEqual([], val_on["broken_bindings"], val_on)

            # 3) 真实 Maison selectStoryValidation + storyValidationMaterial + runDesignExtensionAction + parseStoryValidationResult + deliverDesignPublication 协调器闭环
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
                  const valMod = utils("story-publication-validation");
                  const actMod = utils("design-extension-action");
                  const pwb = utils("phase-write-boundary");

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
                    const okVerifier = async (_ins, guard) => {
                      vCalls++;
                      const invId = "s05-v-" + vCalls;
                      const mmdRef = lastDoc + "#mermaid-1";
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

                    // Case D: 直接用 selectStoryValidation + storyValidationMaterial + runDesignExtensionAction + parseStoryValidationResult 核 from_sources（缺蓝图 -> missing_evidence；有蓝图 -> 提取真实编号）及依赖改动改 scope_sha256
                    const sel = valMod.selectStoryValidation(projectRoot, frameworkRoot, "devops");
                    const docPath = "doc/features/compact-s05/AR/story.md";
                    const docSha = require("crypto").createHash("sha256").update(fs.readFileSync(path.join(projectRoot, docPath))).digest("hex");
                    const draft = { basis: "b1", document: { path: docPath, sha256: docSha }, resources: [], editor_sources: [], view_paths: [] };
                    const bpSha = require("crypto").createHash("sha256").update(fs.readFileSync(path.join(projectRoot, c1.bpFile))).digest("hex");

                    const matNone = valMod.storyValidationMaterial(projectRoot, sel.binding, {
                      project_root: projectRoot, plugin_id: "devops", request_file: c1.rf,
                      basis: { kind: "trivial", sha256: "t1" },
                      rule_refs: [], sources: [], acceptance: { kind: "none", ids: [] },
                    }, draft, null);
                    const rawNone = await actMod.runDesignExtensionAction(projectRoot, sel.binding, matNone.input, {
                      frameworkRoot, expectedSha256: matNone.implementation.script.sha256,
                      expectedValidationInputs: matNone.implementation.validation_inputs,
                    });
                    const parsedNone = valMod.parseStoryValidationResult(rawNone, matNone);

                    const matMissing = valMod.storyValidationMaterial(projectRoot, sel.binding, {
                      project_root: projectRoot, plugin_id: "devops", request_file: c1.rf,
                      basis: { kind: "full", sha256: "x", design: { revision: 1, sha256: bpSha } },
                      rule_refs: [], sources: [], acceptance: { kind: "from_sources", ids: [] },
                    }, draft, null);
                    const rawMissing = await actMod.runDesignExtensionAction(projectRoot, sel.binding, matMissing.input, {
                      frameworkRoot, expectedSha256: matMissing.implementation.script.sha256,
                      expectedValidationInputs: matMissing.implementation.validation_inputs,
                    });
                    const parsedMissing = valMod.parseStoryValidationResult(rawMissing, matMissing);

                    const matWithBp = valMod.storyValidationMaterial(projectRoot, sel.binding, {
                      project_root: projectRoot, plugin_id: "devops", request_file: c1.rf,
                      basis: { kind: "full", sha256: "x", design: { revision: 1, sha256: bpSha } },
                      rule_refs: [], sources: [{ path: c1.bpFile, sha256: bpSha }], acceptance: { kind: "from_sources", ids: [] },
                    }, draft, null);
                    const rawWithBp = await actMod.runDesignExtensionAction(projectRoot, sel.binding, matWithBp.input, {
                      frameworkRoot, expectedSha256: matWithBp.implementation.script.sha256,
                      expectedValidationInputs: matWithBp.implementation.validation_inputs,
                    });
                    const parsedWithBp = valMod.parseStoryValidationResult(rawWithBp, matWithBp);

                    // 修改 validation_inputs 里的 story-chapters.json -> scope_sha256 立即变化
                    const chFile = path.join(projectRoot, "doc/extensions/devops/base/skills/story/contracts/story-chapters.json");
                    const chOrig = fs.readFileSync(chFile, "utf8");
                    fs.writeFileSync(chFile, chOrig + " \n", "utf8");
                    const matAfterDep = valMod.storyValidationMaterial(projectRoot, sel.binding, {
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
            consumer(root)
            git_init_excluding_framework(root)
            harness = root / "framework/harness"
            ts_reg = str(harness / "node_modules/ts-node/register/transpile-only.js")
            for bind in ("story-policy", "story-validation"):
                en = subprocess.run(["node", "-r", ts_reg, str(harness / "scripts/extension.ts"),
                                     "enable", "--project-root", str(root), "--ability", "devops", "--binding", bind],
                                    cwd=str(harness), capture_output=True, text=True, encoding="utf8")
                self.assertEqual(0, en.returncode, en.stdout + en.stderr)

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
            story_abs.write_text(good_story, encoding="utf8")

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

            # 3) 通过真实 Maison storyValidationMaterial + runDesignExtensionAction + parseStoryValidationResult 验证
            probe = native(root, r"""
              const crypto = require('node:crypto');
              const valMod = utils('story-publication-validation');
              const actMod = utils('design-extension-action');
              const { pathToFileURL } = require('node:url');
              const sha = rel => crypto.createHash('sha256').update(fs.readFileSync(path.join(projectRoot, rel))).digest('hex');

              (async () => {
                const sel = valMod.selectStoryValidation(projectRoot, frameworkRoot, 'devops');
                const [reqRel, bpRel, noiseRel, storyRel, dupRel, iconRel, svgOkRel, svgEscRel, svgUndRel] = args;
                const bpSha = sha(bpRel), noiseSha = sha(noiseRel);

                async function runVal(docPath, resources, extraSources = []) {
                  const draft = { basis: 'b1', document: { path: docPath, sha256: sha(docPath) }, resources: resources.map(r => ({ path: r, sha256: sha(r) })), editor_sources: [], view_paths: [] };
                  const mat = valMod.storyValidationMaterial(projectRoot, sel.binding, {
                    project_root: projectRoot, plugin_id: 'devops', request_file: reqRel,
                    basis: { kind: 'full', sha256: 'bf1', design: { revision: 1, sha256: bpSha } },
                    rule_refs: [],
                    sources: [{ path: bpRel, sha256: bpSha }, { path: noiseRel, sha256: noiseSha }, ...extraSources],
                    acceptance: { kind: 'from_sources', ids: [] },
                  }, draft, null);
                  const raw = await actMod.runDesignExtensionAction(projectRoot, sel.binding, mat.input, {
                    frameworkRoot, expectedSha256: mat.implementation.script.sha256,
                    expectedValidationInputs: mat.implementation.validation_inputs,
                  });
                  return { mat, raw, parsed: valMod.parseStoryValidationResult(raw, mat) };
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
            self.assertTrue(any("未随本次交付声明" in f["problem"] for f in probe["undParsed"]["findings"]))

            # 缺 validation_inputs 章节合同时必须 waiting，不暗读磁盘
            self.assertEqual("waiting", probe["noContract"]["status"])
            self.assertEqual("missing_chapter_contract", probe["noContract"]["reason"])

            # 依赖精准失效：改无关运行模块 framework-access 不影响 scope_sha256；改 story-acceptance 立即失效
            self.assertEqual(probe["scopeBase"], probe["afterFa"], "改无关运行状态模块不得导致旧校验失效")
            self.assertNotEqual(probe["scopeBase"], probe["afterAcc"], "改校验依赖 story-acceptance.mjs 必须使旧校验失效")

            # R12 SVG-only 分支不依赖 sharp 即可生成带图源绑定的正式 SVG
            self.assertEqual("success", probe["svgOnly"]["status"], probe["svgOnly"])
            self.assertTrue(probe["svgHasBinding"])

            # 4) S18：整组无号 H3/H4 硬报 + story-tool normalized_text 幂等采纳、混合复制恶意 .SVG 零落盘、
            #    已签材料组与已签材料图确定性终检（同字节副本与附录说明放行、同名异源/漏交代拦截）、
            #    unverified_not_in_input 本地缺失引用报 missing_evidence（Mermaid 镜像放行）及关键接口/运行路径零误报
            unnum_rel = "doc/features/FLOWBP/AR/story-unnum.md"
            unnum_story = good_story.replace(
                "## 6. 功能说明\n返回首页立即请求，刷新中保留旧值。",
                "## 6. 功能说明\n"
                "### 余额查询接口\n"
                "#### 正常返回\n"
                "接口签名：`refreshBalance(cardId: string): Promise<BalanceDto>`；运行期缓存位于 `/data/storage/el2/base/haps/wallet/cache`。\n"
                "```text\n"
                "### ASCII 围栏内伪标题不受编号检查影响\n"
                "A --> B\n"
                "```\n"
                "> ### 引用块内伪标题也不受编号检查影响\n",
            )
            (root / unnum_rel).write_text(unnum_story, encoding="utf8")

            # 构造已签物化材料与两张已签材料图（图1经同字节副本贴入正文，图2在附录按固定摘要说明仅取图/未贴入）
            import hashlib
            s18_batch = root / "doc/reports/request/FLOWBP/external-source/batch-1"
            (s18_batch / "readable").mkdir(parents=True, exist_ok=True)
            (s18_batch / "originals").mkdir(parents=True, exist_ok=True)
            prd18_rel = "doc/reports/request/FLOWBP/external-source/batch-1/readable/prd.md"
            (root / prd18_rel).write_text("# 产品需求\n详情。\n", encoding="utf8")
            img1_bytes = b"\x89PNG\r\n\x1a\n" + b"IMG1_EXACT_BYTES"
            img2_bytes = b"\x89PNG\r\n\x1a\n" + b"IMG2_EXACT_BYTES"
            img1_sha = hashlib.sha256(img1_bytes).hexdigest()
            img2_sha = hashlib.sha256(img2_bytes).hexdigest()
            img1_orig_rel = "doc/reports/request/FLOWBP/external-source/batch-1/originals/proto1.png"
            img2_orig_rel = "doc/reports/request/FLOWBP/external-source/batch-1/originals/proto2.png"
            (root / img1_orig_rel).write_bytes(img1_bytes)
            (root / img2_orig_rel).write_bytes(img2_bytes)
            # 同字节副本放入 AR/attachments/proto1-copy.png；同名异源假图放入 AR/attachments/proto2.png（字节不同！）
            copy1_rel = "doc/features/FLOWBP/AR/attachments/proto1-copy.png"
            fake2_rel = "doc/features/FLOWBP/AR/attachments/proto2.png"
            (root / copy1_rel).write_bytes(img1_bytes)
            (root / fake2_rel).write_bytes(b"\x89PNG\r\n\x1a\n" + b"DIFFERENT_CONTENT_SAME_BASENAME")
            mat18_rel = "doc/reports/request/FLOWBP/external-source/batch-1/requirement-source-materialization.json"
            (root / mat18_rel).write_text(json.dumps({
                "artifact": "requirement-source-materialization@1",
                "blueprint_id": "FLOWBP", "component_id": "FLOWBP",
                "items": [{
                    "item_id": "m-1", "source_ref": prd18_rel,
                    "source_sha256": "sha256:" + hashlib.sha256((root / prd18_rel).read_bytes()).hexdigest(),
                    "origin": {
                        "name": "prd.docx", "sha256": "sha256:" + "9" * 64,
                        "images": [{"source": "proto1.png", "path": img1_orig_rel, "sha256": "sha256:" + img1_sha}],
                    },
                }],
                "standalone_images": [
                    {"source": "proto2.png", "path": img2_orig_rel, "sha256": "sha256:" + img2_sha},
                ],
            }, ensure_ascii=False), encoding="utf8")

            # 混合多输入复制的恶意 .SVG 与合法带 base64 PNG 截图的原型 .svg
            mixed_png_rel = "doc/reports/request/FLOWBP/external-source/batch-1/originals/safe-shot.png"
            (root / mixed_png_rel).write_bytes(img1_bytes)
            bad_svg_rel = "doc/reports/request/FLOWBP/external-source/batch-1/originals/evil.SVG"
            (root / bad_svg_rel).write_text(
                '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 60" onload="alert(1)"><script>x()</script></svg>\n',
                encoding="utf8",
            )
            bad_data_svg_rel = "doc/reports/request/FLOWBP/external-source/batch-1/originals/bad-data.svg"
            (root / bad_data_svg_rel).write_text(
                '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 60"><image href="data:image/svg+xml;base64,PHN2Zz4="/></svg>\n',
                encoding="utf8",
            )
            good_proto_svg_rel = "doc/reports/request/FLOWBP/external-source/batch-1/originals/proto-shot.svg"
            (root / good_proto_svg_rel).write_text(
                '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 60">'
                '<image href="data:image/png;base64,iVBORw0KGgo=" width="10" height="10"/></svg>\n',
                encoding="utf8",
            )

            s18_probe = native(root, r"""
              const crypto = require('node:crypto');
              const valMod = utils('story-publication-validation');
              const actMod = utils('design-extension-action');
              const { pathToFileURL } = require('node:url');
              const sha = rel => crypto.createHash('sha256').update(fs.readFileSync(path.join(projectRoot, rel))).digest('hex');

              (async () => {
                const sel = valMod.selectStoryValidation(projectRoot, frameworkRoot, 'devops');
                const toolFn = (await import(pathToFileURL(path.join(projectRoot, 'doc/extensions/devops/base/hooks/blueprint/story-tool.mjs')).href)).default;
                const [reqRel, bpRel, unnumRel, mat18Rel, prd18Rel, copy1Rel, fake2Rel, mixedPngRel, badSvgRel, badDataSvgRel, goodProtoSvgRel] = args;
                const bpSha = sha(bpRel);
                const runVal = async (docPath, resources, extraSources = [], basis = null, acc = null) => {
                  const draft = { basis: 'b1', document: { path: docPath, sha256: sha(docPath) }, resources: resources.map(r => ({ path: r, sha256: sha(r) })), editor_sources: [], view_paths: [] };
                  const mat = valMod.storyValidationMaterial(projectRoot, sel.binding, {
                    project_root: projectRoot, plugin_id: 'devops', request_file: reqRel,
                    basis: basis ?? { kind: 'full', sha256: 'bf1', design: { revision: 1, sha256: bpSha } },
                    rule_refs: [],
                    sources: basis ? extraSources : [{ path: bpRel, sha256: bpSha }, ...extraSources],
                    acceptance: acc ?? { kind: 'from_sources', ids: [] },
                  }, draft, null);
                  const raw = await actMod.runDesignExtensionAction(projectRoot, sel.binding, mat.input, {
                    frameworkRoot, expectedSha256: mat.implementation.script.sha256,
                    expectedValidationInputs: mat.implementation.validation_inputs,
                  });
                  return valMod.parseStoryValidationResult(raw, mat);
                };

                // (A) 整组无号 H3/H4 -> story-validate 报 counterexample；应用 story-tool normalized_text 后重验通过
                const vUnnum = await runVal(unnumRel, []);
                const scratchRel = 'doc/reports/request/FLOWBP/scratch';
                const preUnnum = await toolFn({
                  project_root: projectRoot, output_root: 'doc/features/FLOWBP', document: unnumRel, request_file: reqRel,
                  scratch_dir: scratchRel, input: [unnumRel, bpRel], output: [scratchRel + '/unnum-precheck.json'], allowed_writes: [],
                });
                const preJson = JSON.parse(fs.readFileSync(path.join(projectRoot, scratchRel, 'unnum-precheck.json'), 'utf8'));
                const fixedRel = 'doc/features/FLOWBP/AR/story-unnum-fixed.md';
                fs.writeFileSync(path.join(projectRoot, fixedRel), preJson.numbering.normalized_text, 'utf8');
                const vFixed = await runVal(fixedRel, []);

                // (B) 混合多输入复制含恶意 .SVG 与 data:image/svg+xml -> 零写盘拦截；合法 base64 PNG 原型 .svg 放行
                const outPngRel = 'doc/features/FLOWBP/AR/attachments/should-not-exist.png';
                const outBadSvgRel = 'doc/features/FLOWBP/AR/attachments/evil.SVG';
                const mixBlocked = await toolFn({
                  project_root: projectRoot, output_root: 'doc/features/FLOWBP',
                  input: [mixedPngRel, badSvgRel], output: [outPngRel, outBadSvgRel],
                  allowed_writes: [{ path: 'doc/features/FLOWBP/AR/attachments', match: 'prefix' }],
                });
                const mixDataBlocked = await toolFn({
                  project_root: projectRoot, output_root: 'doc/features/FLOWBP',
                  input: [mixedPngRel, badDataSvgRel], output: [outPngRel, 'doc/features/FLOWBP/AR/attachments/bad-data.svg'],
                  allowed_writes: [{ path: 'doc/features/FLOWBP/AR/attachments', match: 'prefix' }],
                });
                const mixGood = await toolFn({
                  project_root: projectRoot, output_root: 'doc/features/FLOWBP',
                  input: [mixedPngRel, goodProtoSvgRel],
                  output: ['doc/features/FLOWBP/AR/attachments/safe-shot.png', 'doc/features/FLOWBP/AR/attachments/proto-shot.svg'],
                  allowed_writes: [{ path: 'doc/features/FLOWBP/AR/attachments', match: 'prefix' }],
                });

                // (C) 已签材料组、已签材料图（同字节副本/附录说明/同名异源反例）与未签本地图片 missing_evidence
                const baseFixed = preJson.numbering.normalized_text;
                const matSources = [{ path: mat18Rel, sha256: sha(mat18Rel) }, { path: prd18Rel, sha256: sha(prd18Rel) }];
                // 反例：漏附录材料组 + 用同名异源 fake2_rel 冒充 proto2 + 引用未签入本地图片 absent-local.png
                const badMatRel = 'doc/features/FLOWBP/AR/story-mat-bad.md';
                fs.writeFileSync(path.join(projectRoot, badMatRel),
                  baseFixed + '\n![同名异源假图](attachments/proto2.png)\n![未签本地图](attachments/absent-local.png)\n', 'utf8');
                const vMatBad = await runVal(badMatRel, [fake2Rel], matSources);

                // 正例：正文引用同字节副本 attachments/proto1-copy.png，附录链接 prd.md 并以固定摘要交代 proto2.png 未贴入原因
                const okMatRel = 'doc/features/FLOWBP/AR/story-mat-ok.md';
                const img2Short = sha('doc/reports/request/FLOWBP/external-source/batch-1/originals/proto2.png').slice(0, 12);
                fs.writeFileSync(path.join(projectRoot, okMatRel),
                  baseFixed
                  + '\n![同字节原型副本](attachments/proto1-copy.png)\n'
                  + '\n- [产品需求 prd.docx](../../../../' + prd18Rel + ')\n'
                  + '- 仅取图/未贴入正文说明：proto2.png（sha256:' + img2Short + '，仅参考静态页未单插）\n',
                  'utf8');
                const vMatOk = await runVal(okMatRel, [copy1Rel], matSources);

                // 无外部物化的 trivial 稿件：跳过材料组检查直接 pass
                const vTrivial = await runVal(fixedRel, [], [], { kind: 'trivial', sha256: 't18' }, { kind: 'none', ids: [] });

                console.log(JSON.stringify({
                  vUnnum, preOk: preUnnum.status === 'success', adoptable: preJson.numbering.adoptable,
                  idempotent: preJson.numbering.idempotent_verified, vFixed,
                  mixBlocked, mixDataBlocked, mixGood,
                  outPngExists: fs.existsSync(path.join(projectRoot, outPngRel)),
                  outBadSvgExists: fs.existsSync(path.join(projectRoot, outBadSvgRel)),
                  vMatBad, vMatOk, vTrivial,
                }));
              })().catch(e => { console.error(e); process.exitCode = 1; });
            """, req_rel, bp_rel, unnum_rel, mat18_rel, prd18_rel, copy1_rel, fake2_rel,
               mixed_png_rel, bad_svg_rel, bad_data_svg_rel, good_proto_svg_rel)

            # 验证 (A)
            self.assertEqual("findings", s18_probe["vUnnum"]["status"], s18_probe["vUnnum"])
            unnum_probs = [f["problem"] for f in s18_probe["vUnnum"]["findings"]]
            self.assertTrue(any("子节缺少章内层次编号" in p and "6.1 余额查询接口" in p for p in unnum_probs), unnum_probs)
            self.assertTrue(any("子节缺少章内层次编号" in p and "6.1.1 正常返回" in p for p in unnum_probs), unnum_probs)
            self.assertFalse(any("ASCII" in p or "引用块" in p for p in unnum_probs), unnum_probs)
            self.assertTrue(s18_probe["preOk"] and s18_probe["adoptable"] and s18_probe["idempotent"])
            self.assertEqual("pass", s18_probe["vFixed"]["status"], s18_probe["vFixed"])

            # 验证 (B)
            self.assertEqual("waiting", s18_probe["mixBlocked"]["status"])
            self.assertEqual("invalid_svg_source", s18_probe["mixBlocked"]["reason"])
            self.assertEqual("waiting", s18_probe["mixDataBlocked"]["status"])
            self.assertEqual("invalid_svg_source", s18_probe["mixDataBlocked"]["reason"])
            self.assertFalse(s18_probe["outPngExists"], "混合复制因恶意 SVG 拦截时必须零写盘")
            self.assertFalse(s18_probe["outBadSvgExists"])
            self.assertEqual("success", s18_probe["mixGood"]["status"], s18_probe["mixGood"])

            # 验证 (C)
            self.assertEqual("findings", s18_probe["vMatBad"]["status"], s18_probe["vMatBad"])
            bad_f = s18_probe["vMatBad"]["findings"]
            self.assertTrue(any(f["kind"] == "counterexample" and "prd.docx" in f["problem"] for f in bad_f), bad_f)
            self.assertTrue(any(f["kind"] == "counterexample" and "proto1.png" in f["problem"] for f in bad_f), bad_f)
            self.assertTrue(any(f["kind"] == "counterexample" and "proto2.png" in f["problem"] for f in bad_f), bad_f)
            self.assertTrue(any(f["kind"] == "missing_evidence" and "absent-local.png" in f["problem"] for f in bad_f), bad_f)
            self.assertTrue(all("#L" not in ev for f in bad_f for ev in f["evidence"]), "findings.evidence 严禁拼 #L 行号")

            # R05 回归：SVG <text>onError = 1</text> 正例、<foreignObject>/<svg:script> 反例、大写 .SVG+.mmd 同号、4空格代码块 ### 与 837623e0 标准 request.json
            text_on_svg = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 120 40"><text x="4" y="20">onError = 1; online = true</text></svg>'
            fo_svg = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 120 40"><foreignObject width="100" height="30"><div xmlns="http://www.w3.org/1999/xhtml">x</div></foreignObject></svg>'
            ns_script_svg = '<svg xmlns="http://www.w3.org/2000/svg" xmlns:s="http://www.w3.org/2000/svg" viewBox="0 0 120 40"><s:script>alert(1)</s:script></svg>'
            evt_attr_svg = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 120 40"><rect width="10" height="10" onclick="alert(1)"/></svg>'

            upper_svg_rel = "doc/reports/request/FLOWBP/r05/FLOW-UPPER.SVG"
            upper_mmd_rel = "doc/reports/request/FLOWBP/r05/FLOW-UPPER.mmd"
            fo_svg_rel = "doc/reports/request/FLOWBP/r05/fo.svg"
            (root / upper_svg_rel).parent.mkdir(parents=True, exist_ok=True)
            (root / upper_svg_rel).write_text(text_on_svg, encoding="utf8")
            (root / upper_mmd_rel).write_text("flowchart LR\n  A-->B\n", encoding="utf8")
            (root / fo_svg_rel).write_text(fo_svg, encoding="utf8")

            # docx-svg.py 对 <text>onError = 1</text> 放行、对 <foreignObject> 拦阻
            import sys
            docx_svg_py = root / "doc/extensions/devops/base/skills/story/scripts/core/docx-svg.py"
            p_py_ok = subprocess.run([sys.executable, str(docx_svg_py), "--check-svg", str(root / upper_svg_rel)],
                                     capture_output=True, text=True, encoding="utf8")
            self.assertEqual(0, p_py_ok.returncode, p_py_ok.stdout + p_py_ok.stderr)
            p_py_fo = subprocess.run([sys.executable, str(docx_svg_py), "--check-svg", str(root / fo_svg_rel)],
                                     capture_output=True, text=True, encoding="utf8")
            self.assertNotEqual(0, p_py_fo.returncode, p_py_fo.stdout + p_py_fo.stderr)

            # 含 4 空格缩进代码块与 Tab 缩进代码块的 Story 草稿，以及标准 837623e0 request.json（仅含 intake_context + blueprint.ref/acceptance_ids）
            indented_rel = "doc/features/FLOWBP/AR/story-r05-indent.md"
            indented_draft = (
                s18_probe["vFixed"] and (root / "doc/features/FLOWBP/AR/story-unnum-fixed.md").read_text(encoding="utf8")
            ) + "\n    ### 缩进代码块里的注释不是子标题\n\t### Tab代码块里的注释也不是子标题\n"
            (root / indented_rel).write_text(indented_draft, encoding="utf8")

            std_req_rel = "doc/reports/request/FLOWBP/r05/std-request.json"
            (root / std_req_rel).write_text(json.dumps({
                "phase": "component-design",
                "intake_context": {"session_ref": "s#1", "design_intent": {"blueprint_id": "FLOWBP"}},
                "blueprint": {"ref": {"blueprint_id": "FLOWBP"}, "acceptance_ids": ["BD-BOUNDARY-1"]},
            }), encoding="utf8")

            r05_probe = native(root, r"""
              const { pathToFileURL } = require('node:url');
              const [upperSvgRel, upperMmdRel, indentedRel, stdReqRel, bpRel, textOnSvg, foSvg, nsScriptSvg, evtAttrSvg] = args;
              (async () => {
                const checkMod = await import(pathToFileURL(path.join(projectRoot, 'doc/extensions/devops/base/skills/story/scripts/core/story-check.mjs')).href);
                const docMod = await import(pathToFileURL(path.join(projectRoot, 'doc/extensions/devops/base/skills/story/scripts/core/story-doc.mjs')).href);
                const toolFn = (await import(pathToFileURL(path.join(projectRoot, 'doc/extensions/devops/base/hooks/blueprint/story-tool.mjs')).href)).default;
                const valFn = (await import(pathToFileURL(path.join(projectRoot, 'doc/extensions/devops/base/hooks/blueprint/story-validate.mjs')).href)).default;
                const sha = rel => require('node:crypto').createHash('sha256').update(fs.readFileSync(path.join(projectRoot, rel))).digest('hex');

                const pTextOn = checkMod.checkSvgInMemory('a.svg', textOnSvg);
                const pFo = checkMod.checkSvgInMemory('fo.svg', foSvg);
                const pNsScript = checkMod.checkSvgInMemory('ns.svg', nsScriptSvg);
                const pEvt = checkMod.checkSvgInMemory('evt.svg', evtAttrSvg);

                // 大写 .SVG + .mmd 配对不报 figure_id_mismatch 且 <text>onError = 1</text> 放行
                const outUpperSvg = 'doc/features/FLOWBP/AR/figures/publish/FLOW-UPPER.svg';
                const upperPairRes = await toolFn({
                  project_root: projectRoot, output_root: 'doc/features/FLOWBP',
                  input: [upperSvgRel, upperMmdRel], output: [outUpperSvg],
                  allowed_writes: [{ path: 'doc/features/FLOWBP/AR/figures/publish', match: 'prefix' }],
                });

                // 4 空格 / Tab 缩进 ### 不识别为标题，且 renumberStory 原样保留缩进
                const indText = fs.readFileSync(path.join(projectRoot, indentedRel), 'utf8');
                const parsedInd = docMod.parseDocument(indText);
                const renumInd = docMod.renumberStory(indText);

                // 标准 837623e0 request.json 被 story-tool 识别并提取 blueprint.acceptance_ids（BD-BOUNDARY-1），且 checkStoryInMemory 拿到 chapters
                const scr = 'doc/reports/request/FLOWBP/r05/scratch';
                const preStd = await toolFn({
                  project_root: projectRoot, output_root: 'doc/features/FLOWBP', document: indentedRel, request_file: stdReqRel,
                  scratch_dir: scr, input: [indentedRel, stdReqRel, bpRel], output: [scr + '/std-precheck.json'], allowed_writes: [],
                });
                const preStdDoc = JSON.parse(fs.readFileSync(path.join(projectRoot, scr, 'std-precheck.json'), 'utf8'));

                // story-validate 读标准 blueprint.ref.blueprint_id 与 4 空格代码块草稿 -> 正常通过
                const chRel = 'doc/extensions/devops/base/skills/story/contracts/story-chapters.json';
                const valStd = await valFn({
                  project_root: projectRoot, scope_sha256: 'r05-scope',
                  request_file: stdReqRel,
                  document: { path: indentedRel, sha256: sha(indentedRel) },
                  validation_inputs: [{ path: chRel, sha256: sha(chRel) }],
                  sources: [{ path: bpRel, sha256: sha(bpRel) }],
                  acceptance: { kind: 'from_sources', ids: [] },
                });

                console.log(JSON.stringify({
                  pTextOn, pFo, pNsScript, pEvt, upperPairRes,
                  indHasFakeHeading: parsedInd.headings.some(h => h.raw.includes('缩进代码块') || h.raw.includes('Tab代码块')),
                  indPreserved: renumInd.text.includes('    ### 缩进代码块里的注释不是子标题') && renumInd.text.includes('\t### Tab代码块里的注释也不是子标题'),
                  preStdOk: preStd.status === 'success',
                  preStdIds: preStdDoc.acceptance_ids_checked,
                  preStdRoles: preStdDoc.checked_inputs.map(x => [x.path, x.role]),
                  valStd,
                }));
              })().catch(e => { console.error(e); process.exitCode = 1; });
            """, upper_svg_rel, upper_mmd_rel, indented_rel, std_req_rel, bp_rel, text_on_svg, fo_svg, ns_script_svg, evt_attr_svg)

            self.assertEqual([], r05_probe["pTextOn"], f"<text>onError = 1</text> 不得误杀：{r05_probe['pTextOn']}")
            self.assertTrue(r05_probe["pFo"], "<foreignObject> 必须被拦阻")
            self.assertTrue(r05_probe["pNsScript"], "<s:script> 必须被拦阻")
            self.assertTrue(r05_probe["pEvt"], "开标签内 onclick 属性必须被拦阻")
            self.assertEqual("success", r05_probe["upperPairRes"]["status"], r05_probe["upperPairRes"])
            self.assertFalse(r05_probe["indHasFakeHeading"], "4 空格/Tab 缩进代码块内 ### 不得识别为标题")
            self.assertTrue(r05_probe["indPreserved"], "renumberStory 必须原样保留 4 空格/Tab 缩进代码块")
            self.assertTrue(r05_probe["preStdOk"])
            self.assertEqual(["BD-BOUNDARY-1"], r05_probe["preStdIds"], r05_probe["preStdRoles"])
            self.assertIn([std_req_rel, "request"], r05_probe["preStdRoles"])
            self.assertEqual("success", r05_probe["valStd"]["status"], r05_probe["valStd"])
            self.assertEqual("pass", r05_probe["valStd"]["validation"]["status"], r05_probe["valStd"])
            self.assertEqual(["BD-BOUNDARY-1", "FL-BOUND-2", "FL-FLOW-1"], sorted(r05_probe["valStd"]["validation"]["applicable_acceptance_ids"]))
            self.assertEqual("pass", s18_probe["vMatOk"]["status"], s18_probe["vMatOk"])
            self.assertEqual("pass", s18_probe["vTrivial"]["status"], s18_probe["vTrivial"])

    def test_s05_r09_per_figure_observations_and_acceptance_boundaries(self):
        """S05/R09（f9d1757f）：无图最小回件、三图漏一张拦截、沿原 feedback_invoke_id 补齐、无进展复用不循环、只改查看件重审、必要显示缺证拒收、CU 缺 bound 不猜范围。"""
        from test_figure_view import svg
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "proj"
            consumer(root)
            git_init_excluding_framework(root)
            harness = root / "framework/harness"
            ts_reg = str(harness / "node_modules/ts-node/register/transpile-only.js")
            subprocess.run(
                ["node", "-r", ts_reg, str(harness / "scripts/extension.ts"),
                 "enable", "--project-root", str(root), "--ability", "devops", "--binding", "story-policy"],
                cwd=str(harness), capture_output=True, text=True, encoding="utf8", check=True,
            )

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
                        const f = path.resolve(projectRoot, g.storyScope.document);
                        fs.mkdirSync(path.dirname(f), { recursive: true });
                        fs.writeFileSync(f, cfg.textOnlyDraft, "utf8");
                        return makeInv("design-publication-author", "t-a1", JSON.stringify({ status: "ready", document: g.storyScope.document, resources: [], editor_sources: [], view_paths: [] }), g);
                      },
                      rt,
                      async (_i, g) => makeInv("design-publication-verifier", "t-v1", JSON.stringify({ status: "ready", findings: [] }), g),
                    );

                    // 2) 三张图（#mermaid-1、f1.svg、f2.svg）：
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
                      const outRoot = path.resolve(projectRoot, g.storyScope.outputRoot);
                      const pubDir = path.join(outRoot, "AR", "figures", "publish");
                      const srcDir = path.join(outRoot, "AR", "story-src", "figures");
                      const viewDir = path.join(outRoot, "AR", "story-src", "views");
                      fs.mkdirSync(pubDir, { recursive: true }); fs.mkdirSync(srcDir, { recursive: true }); fs.mkdirSync(viewDir, { recursive: true });
                      fs.writeFileSync(path.join(pubDir, "f1.svg"), cfg.svg1, "utf8");
                      fs.writeFileSync(path.join(pubDir, "f2.svg"), cfg.svg2, "utf8");
                      fs.writeFileSync(path.join(srcDir, "f1.svg"), cfg.svg1, "utf8");
                      fs.writeFileSync(path.join(srcDir, "f2.svg"), cfg.svg2, "utf8");
                      fs.writeFileSync(path.join(viewDir, "f1.png"), Buffer.from(cfg.pngV1, "base64"));
                      const storyFile = path.resolve(projectRoot, g.storyScope.document);
                      fs.mkdirSync(path.dirname(storyFile), { recursive: true });
                      fs.writeFileSync(storyFile, cfg.draft + "\n\n![f1](figures/publish/f1.svg)\n![f2](figures/publish/f2.svg)\n", "utf8");
                      threePaths = {
                        doc: g.storyScope.document,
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
                    const verifierThree = async (_i, g) => {
                      vThree++;
                      const obs = [
                        { subject: threePaths.doc + "#mermaid-1", basis: "source", evidence: [threePaths.doc + "#mermaid-1"], finding: "核对内联 Mermaid 源：A 到 B 方向正确；无显示要求，未实看渲染画面。" },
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
                        dispDoc = g.storyScope.document;
                        const f = path.resolve(projectRoot, dispDoc);
                        fs.mkdirSync(path.dirname(f), { recursive: true });
                        fs.writeFileSync(f, cfg.draft, "utf8");
                        return makeInv("design-publication-author", "d-a1", JSON.stringify({ status: "ready", document: dispDoc, resources: [], editor_sources: [], view_paths: [] }), g);
                      },
                      rt,
                      async (_i, g) => makeInv("design-publication-verifier", "d-v1", JSON.stringify({
                        status: "ready", findings: [],
                        observations: [{ subject: dispDoc + "#mermaid-1", basis: "source", evidence: [dispDoc + "#mermaid-1"], finding: "仅核对源码：A 到 B 方向正确，但未实看渲染画面。" }],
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

    def test_s23_story_tool_knowledge_grant_scope_deep_headings_and_readability_guides(self):
        """S23：真实 story-policy → publicationToolGrant.read_paths → story-tool 知识读域对照（完整/撤回/换版/深层标题/尾部例外/未签文件不读）及四级表达与能力式审读。"""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "proj"
            consumer(root)
            git_init_excluding_framework(root)

            # 1) 写/审/图面指引核查：四级表达优先级、无固定行退稿、svg 连通、能力式看图与第 4/5 章反查
            base_story = root / "doc/extensions/devops/base/skills/story"
            write_md = (base_story / "phases/story-write.md").read_text(encoding="utf8")
            review_md = (base_story / "phases/story-review.md").read_text(encoding="utf8")
            svg_md = (base_story / "reference/svg.md").read_text(encoding="utf8")
            self.assertIn("四级表达优先级", write_md)
            self.assertIn("不按固定段落行数硬判退稿", write_md)
            self.assertIn("语义重排", svg_md)
            self.assertIn("../reference/svg.md", review_md)
            self.assertIn("具备视觉能力且同版画面可读时", review_md)
            self.assertIn("第 4 章", review_md)
            self.assertIn("第 5 章", review_md)
            self.assertIn("禁止要求或放任作者自行编造工程事实", review_md)

            # 2) 准备受控业务知识：1 个启用规约（含条目表、深层 H3/H4 标题与落法附注）、1 个启用事实、1 个停用项、1 个未授权秘密文件
            know_dir = root / "doc/extensions/devops/knowledge"
            (know_dir / "constraints/s23-rule.md").write_text(
                "---\nname: s23-rule\nkind: constraints\nform: entries\napplies_when: 涉及限额与并发控制时\n---\n\n"
                "# 限额与并发\n\n## 条目\n\n"
                "| 编号 | 约束 | 强制力 | 命中条件 | 处置 | 验证（执行体） |\n"
                "|---|---|---|---|---|---|\n"
                "| LIM-01 | 单笔上限须按配置校验 | 红线 | 涉及金额 | 按配置拦 | 模型：核边界 |\n\n"
                "## 落法附注\n\n### 深层细分场景\n\n#### 四级例外说明\n\n"
                "- **LIM-01**：离线演示模式不覆盖正式上限。\n"
                "- 全域通则：禁止吞掉并发冲突。\n",
                encoding="utf8",
            )
            (know_dir / "facts/s23-fact.md").write_text(
                "---\nname: s23-fact\nkind: facts\nform: facets\napplies_when: 核工程接口边界时\n---\n\n"
                "# 工程接口\n\n## 1. 调用链\n\n### 深层调用细节\n\n正文。\n",
                encoding="utf8",
            )
            (know_dir / "facts/s23-disabled.md").write_text(
                "---\nname: s23-disabled\nkind: facts\nform: facets\napplies_when: 停用项\n---\n\n# 停用\n\n## 1. 无效\n\n不应出现。\n",
                encoding="utf8",
            )
            (know_dir / "manifest.yaml").write_text(
                "entries:\n"
                "  - {path: constraints/s23-rule.md, enabled: true}\n"
                "  - {path: facts/s23-fact.md, enabled: true}\n"
                "  - {path: facts/s23-disabled.md, enabled: false}\n",
                encoding="utf8",
            )
            secret_file = root / "doc/secret-ungranted.md"
            secret_file.write_text("# 未授权机密\n\nSECRET_CANARY_S23\n", encoding="utf8")

            # 启用 story-policy 并运行真实 Maison 出版准备 + publicationToolGrant
            harness = root / "framework/harness"
            ts_reg = str(harness / "node_modules/ts-node/register/transpile-only.js")
            subprocess.run(
                ["node", "-r", ts_reg, str(harness / "scripts/extension.ts"),
                 "enable", "--project-root", str(root), "--ability", "devops", "--binding", "story-policy"],
                cwd=str(harness), capture_output=True, text=True, encoding="utf8", check=True,
            )
            home = Path(tmp) / "host"
            session = home / "projects/s23.jsonl"
            session.parent.mkdir(parents=True)
            session.write_text(json.dumps({
                "type": "user", "uuid": "u1", "sessionId": "s23", "cwd": str(root),
                "timestamp": "2026-12-24T02:00:00Z",
                "message": {"role": "user", "content": "按特别简单流程处理 AR23001，交付一份本地 Story。"},
            }, ensure_ascii=False) + "\n", encoding="utf8")

            with patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": str(home)}):
                res = native(root, r"""
                  const { pathToFileURL } = require("node:url");
                  const api = utils("automatic-request");
                  const pub = utils("design-publication");
                  const arts = utils("story-publication-artifacts");
                  const pubGrant = internal("utils/design-publication", "publicationToolGrant");
                  const selectB = internal("utils/design-publication", "selectBindings");
                  const readOrig = internal("utils/design-publication", "readOriginal");
                  const readSt = internal("utils/design-publication", "readPublicationState");
                  const pubRec = internal("utils/design-publication", "publicationRecord");
                  const bpId = "AR23001";
                  (async () => {
                    const prep = await api.prepareDesignRequestWithSource({
                      projectRoot, frameworkRoot, blueprintId: bpId, sessionRef: args[0] + "#u1",
                      designIntent: { user_id: "u1", publication: "local" },
                    });
                    const rf = path.relative(projectRoot, prep.requestFile).split(path.sep).join("/");
                    await pub.prepareDesignPublication({ projectRoot, frameworkRoot, blueprintId: bpId, requestFile: rf });
                    const st = readSt(pubRec(projectRoot, prep.requestFile));
                    const orig = readOrig({ projectRoot, frameworkRoot, blueprintId: bpId, requestFile: rf });
                    const sel = selectB({ projectRoot, frameworkRoot, blueprintId: bpId, requestFile: rf }, "local", orig.source, st.decision?.rule?.plugin, orig.prepared);
                    const rulePaths = (st.decision?.rule?.rule_refs ?? []).map(r => r.path.split("#", 1)[0]);
                    const outRoot = path.join(projectRoot, "doc/features", bpId);
                    const scope = arts.resolveStoryWriteScope(
                      projectRoot, outRoot, sel.knowledge, "design-publication-author",
                      [...new Set([rf, ...rulePaths])], [], [],
                    );
                    const grant = pubGrant({ projectRoot, frameworkRoot, blueprintId: bpId, requestFile: rf }, sel.knowledge, scope);
                    const { default: runTool } = await import(pathToFileURL(path.join(projectRoot, "doc/extensions/devops/base/hooks/blueprint/story-tool.mjs")).href);
                    const scratchRel = "doc/reports/request/s23-scratch";
                    fs.mkdirSync(path.join(projectRoot, scratchRel), { recursive: true });

                    const mfRel = "doc/extensions/devops/knowledge/manifest.yaml";
                    const ruleRel = "doc/extensions/devops/knowledge/constraints/s23-rule.md";
                    const factRel = "doc/extensions/devops/knowledge/facts/s23-fact.md";
                    const storyRel = scope.document;
                    fs.mkdirSync(path.dirname(path.join(projectRoot, storyRel)), { recursive: true });
                    fs.writeFileSync(path.join(projectRoot, storyRel), args[1], "utf8");

                    // 1) 完整获准输入 -> prewrite.md 与 precheck.json 均见深层标题、条目编号、尾部例外、disabled 区分与章问题
                    const rFull = await runTool({
                      project_root: projectRoot, output_root: scope.outputRoot, document: storyRel, request_file: rf,
                      scratch_dir: scratchRel, input: [rf, mfRel, ruleRel, factRel],
                      output: [scratchRel + "/prewrite-full.md"], allowed_writes: [],
                    });
                    const pwFull = fs.readFileSync(path.join(projectRoot, scratchRel, "prewrite-full.md"), "utf8");
                    const rChkFull = await runTool({
                      project_root: projectRoot, output_root: scope.outputRoot, document: storyRel, request_file: rf,
                      scratch_dir: scratchRel, input: [storyRel, rf, mfRel, ruleRel, factRel],
                      output: [scratchRel + "/precheck-full.json"], allowed_writes: [],
                    });
                    const pcFull = JSON.parse(fs.readFileSync(path.join(projectRoot, scratchRel, "precheck-full.json"), "utf8"));

                    // 2) 撤去 ruleRel 传入 -> 立即标 unverified_not_in_input，绝不扫盘读回 LIM-01
                    const rWithdraw = await runTool({
                      project_root: projectRoot, output_root: scope.outputRoot, document: storyRel, request_file: rf,
                      scratch_dir: scratchRel, input: [rf, mfRel, factRel],
                      output: [scratchRel + "/prewrite-withdraw.md"], allowed_writes: [],
                    });
                    const pwWithdraw = fs.readFileSync(path.join(projectRoot, scratchRel, "prewrite-withdraw.md"), "utf8");

                    // 3) 启用项换版（新增 LIM-02 与新深层标题）-> 刷新决定并再次运行，摘要变化且检出新条目
                    const ruleAbs = path.join(projectRoot, ruleRel);
                    fs.writeFileSync(ruleAbs, fs.readFileSync(ruleAbs, "utf8").replace(
                      "| LIM-01 | 单笔上限须按配置校验 | 红线 | 涉及金额 | 按配置拦 | 模型：核边界 |",
                      "| LIM-01 | 单笔上限须按配置校验 | 红线 | 涉及金额 | 按配置拦 | 模型：核边界 |\n| LIM-02 | 跨日额度零点重置 | 基线 | 跨日 | 按自然日算 | 模型：核时区 |"
                    ) + "\n### 换版新增深层标题\n\n新例外说明。\n", "utf8");
                    await pub.prepareDesignPublication({ projectRoot, frameworkRoot, blueprintId: bpId, requestFile: rf });
                    const stV2 = readSt(pubRec(projectRoot, prep.requestFile));
                    const rV2 = await runTool({
                      project_root: projectRoot, output_root: scope.outputRoot, document: storyRel, request_file: rf,
                      scratch_dir: scratchRel, input: [storyRel, rf, mfRel, ruleRel, factRel],
                      output: [scratchRel + "/precheck-v2.json"], allowed_writes: [],
                    });
                    const pcV2 = JSON.parse(fs.readFileSync(path.join(projectRoot, scratchRel, "precheck-v2.json"), "utf8"));

                    console.log(JSON.stringify({
                      readPaths: grant.read_paths,
                      ruleRefsV1: st.decision.rule.rule_refs,
                      ruleRefsV2: stV2.decision.rule.rule_refs,
                      rFull, pwFull, rChkFull, pcFull, rWithdraw, pwWithdraw, rV2, pcV2,
                    }));
                  })().catch(e => { console.error(e); process.exitCode = 1; });
                """, str(session), DRAFT)

                read_paths = res["readPaths"]
                self.assertIn("doc/extensions/devops/knowledge/manifest.yaml", read_paths)
                self.assertIn("doc/extensions/devops/knowledge/constraints/s23-rule.md", read_paths)
                self.assertIn("doc/extensions/devops/knowledge/facts/s23-fact.md", read_paths)
                self.assertNotIn("doc/extensions/devops/knowledge/facts/s23-disabled.md", read_paths, "停用知识不得进入 read_paths")
                self.assertNotIn("doc/secret-ungranted.md", read_paths, "未签文件不得进入 read_paths")

                # 完整传入：深层标题、表内条目、尾部例外、disabled 区分、章问题在位，未抄全章规则或未授权机密
                self.assertEqual("success", res["rFull"]["status"])
                pw_full = res["pwFull"]
                self.assertIn("LIM-01", pw_full)
                self.assertIn("H3:深层细分场景", pw_full)
                self.assertIn("H4:四级例外说明", pw_full)
                self.assertIn("#落法附注", pw_full)
                self.assertIn("disabled", pw_full)
                self.assertIn("按章待答问题与可打开出处", pw_full)
                self.assertNotIn("SECRET_CANARY_S23", pw_full)
                self.assertNotIn("开篇从同一角色的一次动作交代旧困难", pw_full, "prewrite 不得抄录整段章规则 guide")

                ek_full = {e["entry"]: e for e in res["pcFull"]["blueprint_summary"]["enabled_knowledge"]}
                self.assertTrue(ek_full["constraints/s23-rule.md"]["verified_in_input"])
                self.assertEqual(["LIM-01"], ek_full["constraints/s23-rule.md"]["entry_ids"])
                self.assertTrue(any(h["level"] == 4 and h["text"] == "四级例外说明" for h in ek_full["constraints/s23-rule.md"]["deep_headings"]))
                self.assertTrue(any(t["anchor"] == "落法附注" for t in ek_full["constraints/s23-rule.md"]["tail_exceptions"]))
                self.assertEqual(["facts/s23-disabled.md"], [d["entry"] for d in res["pcFull"]["blueprint_summary"]["disabled_knowledge"]])

                # 撤去传入：必须标 unverified_not_in_input 且零扫盘
                self.assertEqual("success", res["rWithdraw"]["status"])
                self.assertIn("unverified_not_in_input", res["pwWithdraw"])
                self.assertNotIn("LIM-01", res["pwWithdraw"], "撤去输入后不得从磁盘扫出 LIM-01")
                self.assertNotIn("四级例外说明", res["pwWithdraw"])

                # 启用项换版：规则引用 sha256 更新、precheck 立刻检出 LIM-02 与新深层标题
                sha_v1 = next(r["sha256"] for r in res["ruleRefsV1"] if r["path"].endswith("s23-rule.md"))
                sha_v2 = next(r["sha256"] for r in res["ruleRefsV2"] if r["path"].endswith("s23-rule.md"))
                self.assertNotEqual(sha_v1, sha_v2)
                ek_v2 = {e["entry"]: e for e in res["pcV2"]["blueprint_summary"]["enabled_knowledge"]}
                self.assertEqual(["LIM-01", "LIM-02"], ek_v2["constraints/s23-rule.md"]["entry_ids"])
                self.assertTrue(any(h["text"] == "换版新增深层标题" for h in ek_v2["constraints/s23-rule.md"]["deep_headings"]))

                # R2：protocol.md 写明 knowledge_ref 字段名为 { path, sha256 }；knowledge.mjs 正确归属并合并带子标题的多条落法附注（如 demo/security-privacy.md 的 SEC-01 与 compatibility-checklist.md 的 COMPAT-02）
                proto_txt = (root / "doc/extensions/devops/base/skills/story/reference/knowledge/protocol.md").read_text(encoding="utf8")
                self.assertIn("`{ path, sha256 }`", proto_txt)
                self.assertIn("`sha256` 取该绑定的 `resource_sha256`", proto_txt)
                sec_raw = (REPO_ROOT / "demo/doc/extensions/devops/knowledge/constraints/security-privacy.md").read_text(encoding="utf8")
                compat_raw = (REPO_ROOT / "demo/doc/extensions/devops/knowledge/constraints/compatibility-checklist.md").read_text(encoding="utf8")
                parsed_notes = native(root, r"""
                  const { pathToFileURL } = require('node:url');
                  import(pathToFileURL(path.join(projectRoot, 'doc/extensions/devops/base/hooks/shared/knowledge.mjs')).href)
                    .then(({ parseKnowledgeText }) => {
                      const sec = parseKnowledgeText(args[0], 'constraints/security-privacy.md', projectRoot);
                      const compat = parseKnowledgeText(args[1], 'constraints/compatibility-checklist.md', projectRoot);
                      console.log(JSON.stringify({ sec, compat }));
                    });
                """, sec_raw, compat_raw)
                self.assertTrue(parsed_notes["sec"]["ok"], parsed_notes["sec"])
                sec_entry = next(e for e in parsed_notes["sec"]["entries"] if e["id"] == "SEC-01")
                for sub_lbl in ("业务处理：", "展示与观察性输出：", "跨重启存储：", "缺依据："):
                    self.assertIn(sub_lbl, sec_entry["note"], sec_entry)
                self.assertIn("；", sec_entry["note"])
                for gen_item in [t for t in parsed_notes["sec"]["tail_exceptions"] if t["item"] is None]:
                    self.assertNotIn("SEC-01", gen_item["summary"], "带子标题的 SEC-01 附注不得漏进 general")
                self.assertTrue(parsed_notes["compat"]["ok"], parsed_notes["compat"])
                compat_entry = next(e for e in parsed_notes["compat"]["entries"] if e["id"] == "COMPAT-02")
                self.assertIn("的「改动」包含纯新增：", compat_entry["note"], compat_entry)
