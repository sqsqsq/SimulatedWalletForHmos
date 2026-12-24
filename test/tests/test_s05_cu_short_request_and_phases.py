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
            # S08/S15：确认工程三种方法保持职责边界、合并签发不再重复公共知识套话，且多出口/单条件翻转/无设备 missing_evidence 三条硬红线完整在位
            for non_eng in ("story-write.md", "story-review.md", "story-tool.mjs", "archive-story.mjs", "usage --finalize", "--mcp-token"):
                self.assertNotIn(non_eng, text, f"工程方法误混入非工程职责: {non_eng}")
            proto_path = root / "doc/extensions/devops/base/skills/story/reference/knowledge/protocol.md"
            proto_text = proto_path.read_text(encoding="utf8")
            self.assertIn('knowledge-task.mjs" --project-root "."', proto_text)
            self.assertIn("manifest.yaml", proto_text)
            for idx, phase_name in enumerate(("coding", "ut", "testing")):
                phase_txt = "\n".join(pages["methods"][idx]["instructions"])
                self.assertIn("skills/story/reference/knowledge/protocol.md", phase_txt, f"{phase_name} 须指向唯一知识协议页")
                self.assertNotIn('knowledge-task.mjs" --project-root "."', phase_txt, f"{phase_name} 不应重复抄录 knowledge-task 命令套话")
                self.assertNotIn("knowledge/manifest.yaml", phase_txt, f"{phase_name} 不应重复抄录 manifest 路径套话")
            for redline in (
                "全部读写出口",
                "清退已被替代的旧分支",
                "design_refs",
                "微型无蓝图请求",
                "单条件翻转",
                "禁止源码文本匹配",
                "missing_evidence",
                "严禁凭静态读码或编译通过代签设备测试通过",
            ):
                self.assertIn(redline, text, f"合并签发缺失关键工程红线: {redline}")
            print(json.dumps(lengths(pages)))

    def test_s22_component_closure_knowledge_authority_refs_and_exceptions(self):
        """S22：真实 component-closure-knowledge.ts 核验权威决定精确引用、表内裸 ID 失败、对象资产失败、合法标题通过与非权威状态例外。"""
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            consumer(root)
            ux_rel = "doc/extensions/devops/knowledge/constraints/ux-consistency.md"
            ev_rel = "doc/extensions/devops/knowledge/facts/event-tracking.md"
            sec_rel = "doc/extensions/devops/knowledge/constraints/security-privacy.md"
            out = native(root, r"""
              const cck = utils("component-closure-knowledge");
              const [uxRel, evRel, secRel] = args;
              const runCase = (knowledgeAssets, decisions) => {
                const inputs = {
                  blueprint: {
                    blueprint: {
                      discovery: { inputs: { knowledge_assets: knowledgeAssets } },
                      decisions_and_gaps: { decisions },
                    },
                  },
                };
                return cck.validateComponentClosureKnowledge(projectRoot, inputs);
              };

              // 1) decided_with_authority 缺 knowledge_refs -> component_closure_knowledge_conclusion_unplaced
              const unplaced = runCase([uxRel], [
                { decision_id: "D-UNPLACED", status: "decided_with_authority", rationale: "漏填引用" },
              ]);

              // 2) knowledge_assets 为对象（非 string[]）-> component_closure_knowledge_unresolved
              const objAsset = runCase([{ path: uxRel }], [
                { decision_id: "D-OBJ", status: "decided_with_authority", knowledge_refs: [uxRel + "#条目"] },
              ]);

              // 3) 路径未登记在 knowledge_assets -> component_closure_knowledge_unresolved
              const unregistered = runCase([uxRel], [
                { decision_id: "D-UNREG", status: "decided_with_authority", knowledge_refs: [secRel + "#条目"] },
              ]);

              // 4) 裸表内条目 ID (#UX-01) 非 Markdown 标题 -> component_closure_knowledge_unresolved
              const bareTableId = runCase([uxRel], [
                { decision_id: "D-TABLE-ID", status: "decided_with_authority", knowledge_refs: [uxRel + "#UX-01"] },
              ]);

              // 5) 真实完整 Markdown 标题文本（去前导 #）+ 有实质内容的所属节 -> 通过
              const validHeadings = runCase([uxRel, evRel], [
                { decision_id: "D-UX", status: "decided_with_authority", knowledge_refs: [uxRel + "#条目", uxRel + "#落法附注"], rationale: "命中 UX-01 与落法附注" },
                { decision_id: "D-EV", status: "decided_with_authority", knowledge_refs: [evRel + "#上篇 · 适用与统计设计（读者：蓝图设计）"] },
              ]);

              // 6) 非 decided_with_authority 合法例外（answered_with_evidence / open）不强求 knowledge_refs
              const legalNonAuthority = runCase([], [
                { decision_id: "D-EVID", status: "answered_with_evidence", rationale: "现有源码实证已回答" },
                { decision_id: "D-OPEN", status: "open", rationale: "待产品拍板" },
              ]);

              console.log(JSON.stringify({ unplaced, objAsset, unregistered, bareTableId, validHeadings, legalNonAuthority }));
            """, ux_rel, ev_rel, sec_rel)

            self.assertEqual(["component_closure_knowledge_conclusion_unplaced"], [i["id"] for i in out["unplaced"]["issues"]], out["unplaced"])
            self.assertEqual(["component_closure_knowledge_unresolved"], [i["id"] for i in out["objAsset"]["issues"]], out["objAsset"])
            self.assertEqual(["component_closure_knowledge_unresolved"], [i["id"] for i in out["unregistered"]["issues"]], out["unregistered"])
            self.assertEqual(["component_closure_knowledge_unresolved"], [i["id"] for i in out["bareTableId"]["issues"]], out["bareTableId"])
            self.assertEqual([], out["validHeadings"]["issues"], out["validHeadings"])
            self.assertEqual(3, len(out["validHeadings"]["refs"]))
            self.assertEqual([], out["legalNonAuthority"]["issues"], out["legalNonAuthority"])

    def test_s22_author_verifier_two_layer_fingerprints_and_knowledge_listing_boundaries(self):
        """S22：绑定摘要与首轮三步定位到达作者和独核；第一层直接签发与第二层业务正文指纹独立分离；禁用/空集/坏项各留可区分证据。"""
        import subprocess
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            consumer(root)
            probe = native(root, r"""
              const extRt = utils("extension-runtime");
              const author = internal("goal-phase-runtime", "prepareWorkUnitExtensions");

              // 首轮仅 coding（尚无 ut/testing）：核摘要、三步定位与首轮验证选型已到达
              const firstRound = author(projectRoot, ["coding"], { frameworkRoot, feature: args[0] });
              const firstText = firstRound.instructions.join("\n\n");

              // 独核索引与渲染：同时覆盖 blueprint/coding/ut/testing 与公共入口
              const vBefore = extRt.readExtensionVerifierKnowledge(projectRoot, frameworkRoot, ["coding", "ut", "testing"]);
              const vRendered = extRt.renderExtensionVerifierKnowledge(vBefore);
              const vFiles = extRt.extensionVerifierKnowledgeFiles(vBefore);

              // 第二层业务知识修改：直接签发绑定未变，宿主 sameExtensionVerifierKnowledge 仍为 true（须独立核对同版二级原件）
              const bizFile = path.join(projectRoot, "doc/extensions/devops/knowledge/constraints/ux-consistency.md");
              fs.writeFileSync(bizFile, fs.readFileSync(bizFile, "utf8") + "\n<!-- biz-edition-2 -->\n", "utf8");
              const vAfterBizEdit = extRt.readExtensionVerifierKnowledge(projectRoot, frameworkRoot, ["coding", "ut", "testing"]);
              const sameAfterBizEdit = extRt.sameExtensionVerifierKnowledge(vBefore, vAfterBizEdit);

              // 第一层直接签发绑定修改（coding/author.md）：宿主 sameExtensionVerifierKnowledge 立即失效为 false
              const layer1File = path.join(projectRoot, "doc/extensions/devops/base/hooks/coding/author.md");
              fs.writeFileSync(layer1File, fs.readFileSync(layer1File, "utf8") + "\n<!-- layer1-drift -->\n", "utf8");
              const vAfterLayer1Edit = extRt.readExtensionVerifierKnowledge(projectRoot, frameworkRoot, ["coding", "ut", "testing"]);
              const sameAfterLayer1Edit = extRt.sameExtensionVerifierKnowledge(vBefore, vAfterLayer1Edit);

              console.log(JSON.stringify({
                firstText,
                vBefore,
                vRendered,
                vFiles,
                sameAfterBizEdit,
                sameAfterLayer1Edit,
              }));
            """, BLUEPRINT)

            # 1) 四个绑定摘要不再空泛，作者与独核索引均可见关键判断对象
            by_id = {b["id"]: b for b in probe["vBefore"]["bindings"]}
            for bid, expected_cue in (
                ("blueprint-knowledge", "权威知识精确引用"),
                ("coding-author-knowledge", "正式蓝图尾部"),
                ("ut-author-knowledge", "单条件翻转"),
                ("testing-author-knowledge", "missing_evidence"),
            ):
                self.assertTrue(by_id[bid]["enabled"], by_id[bid])
                self.assertIn(expected_cue, by_id[bid].get("summary", ""), by_id[bid])
                self.assertIn(expected_cue, probe["vRendered"])
                self.assertTrue((root / by_id[bid]["path"]).is_file())

            # 2) 首轮仅 coding 时三步取依据与验证手段前置选择已到位，且不要求独核具备 shell 执行权
            self.assertIn("quality_attributes", probe["firstText"])
            self.assertIn("decisions_and_gaps", probe["firstText"])
            self.assertIn("投影截断不能推断后文没有约束", probe["firstText"])
            self.assertIn("在首次选择验证手段前确定依据", probe["firstText"])
            self.assertNotIn("--check-probes", probe["firstText"])

            # 3) 两层指纹分离验证：改二级业务知识不触发 sameExtensionVerifierKnowledge 失效，改直接签发绑定立即失效
            self.assertNotIn("doc/extensions/devops/knowledge/constraints/ux-consistency.md", probe["vFiles"])
            self.assertIn("doc/extensions/devops/base/hooks/coding/author.md", probe["vFiles"])
            self.assertTrue(probe["sameAfterBizEdit"], "二级业务知识变更不会自动令宿主第一层指纹失效，协议须明示独立复核")
            self.assertFalse(probe["sameAfterLayer1Edit"], "第一层直接签发绑定变更必须令宿主指纹失效")

            # 4) 禁用项、坏项（其余项继续）与合法空集各留可区分证据
            kt_script = root / "doc/extensions/devops/base/hooks/shared/knowledge-task.mjs"
            mf = root / "doc/extensions/devops/knowledge/manifest.yaml"
            # 4a) 禁用一项 + 坏项一项（其余合法启用项保留）
            broken = root / "doc/extensions/devops/knowledge/constraints/broken-item.md"
            broken.write_text("---\nname: [unclosed\n---\n坏头\n", encoding="utf8")
            mf.write_text(
                "entries:\n"
                "  - {path: constraints/ux-consistency.md, enabled: true}\n"
                "  - {path: constraints/observability.md, enabled: false}\n"
                "  - {path: constraints/broken-item.md, enabled: true}\n",
                encoding="utf8",
            )
            p_inc = subprocess.run(["node", str(kt_script), "--project-root", str(root)], capture_output=True, text=True, encoding="utf8")
            self.assertEqual(1, p_inc.returncode, p_inc.stdout + p_inc.stderr)
            d_inc = json.loads(p_inc.stdout)
            self.assertEqual("incomplete", d_inc["status"])
            self.assertEqual(["constraints/ux-consistency.md"], [e["id"] for e in d_inc["enabled"]])
            self.assertEqual(["constraints/observability.md"], [e["id"] for e in d_inc["disabled"]])
            self.assertTrue(any("broken-item.md" in (i.get("path") or "") for i in d_inc["issues"]), d_inc["issues"])

            # 4b) 合法空集 entries: [] -> ok 且 enabled: []
            mf.write_text("entries: []\n", encoding="utf8")
            p_empty = subprocess.run(["node", str(kt_script), "--project-root", str(root)], capture_output=True, text=True, encoding="utf8")
            self.assertEqual(0, p_empty.returncode, p_empty.stdout + p_empty.stderr)
            d_empty = json.loads(p_empty.stdout)
            self.assertEqual("ok", d_empty["status"])
            self.assertEqual([], d_empty["enabled"])
            self.assertEqual([], d_empty["issues"])
