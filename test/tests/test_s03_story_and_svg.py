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
