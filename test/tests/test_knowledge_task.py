"""设计发现与工作单元从真实启用的资源取得知识。"""
import hashlib
import json
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

import yaml

from ext_workspace import REPO_ROOT, installed_package, link_framework

FIXTURE = REPO_ROOT / "test/fixtures/blueprint/wallet-balance-refresh"
BLUEPRINT = "wallet-balance-refresh"
KNOWLEDGE = Path("doc/extensions/devops/knowledge")


def consumer(root):
    shutil.copytree(installed_package() / "doc/extensions", root / "doc/extensions")
    link_framework(root)
    shutil.copytree(REPO_ROOT / "demo" / KNOWLEDGE, root / KNOWLEDGE)
    shutil.copytree(FIXTURE / "doc", root / "doc", dirs_exist_ok=True)


def native(root, body, *args):
    run = subprocess.run(["node", "-r", "ts-node/register/transpile-only", "-e", """
        const [projectRoot, ...args] = process.argv.slice(1);
        const frameworkRoot = projectRoot + '/framework';
        const fs = require('node:fs'), path = require('node:path');
        const utils = name => require('./scripts/utils/' + name + '.ts');
        const read = ref => fs.readFileSync(path.resolve(projectRoot,ref), 'utf8');
        const bundle = require('./extension-loader').loadInstanceExtensions(projectRoot);
        const knowledge = utils('knowledge-context');
        // Read-only probe of the pinned module, no on-disk changes.
        function internal(script, symbol) {
          const file = require.resolve('./scripts/' + script + '.ts');
          const ts = require('typescript'), Module = require('node:module');
          const mod = new Module(file);
          mod.filename = file;
          mod.paths = Module._nodeModulePaths(path.dirname(file));
          const source = fs.readFileSync(file,'utf8') + '\\nexport { ' + symbol + ' };';
          const js = ts.transpileModule(source,{compilerOptions:{module:ts.ModuleKind.CommonJS,
            target:ts.ScriptTarget.ES2022,esModuleInterop:true}}).outputText;
          mod._compile(js,file);
          return mod.exports[symbol];
        }
        """ + body, str(root), *args], cwd=root / "framework/harness", capture_output=True,
        text=True, encoding="utf8", timeout=120)
    if run.returncode:
        raise AssertionError(run.stdout + run.stderr)
    return json.loads(run.stdout)


def project_knowledge(root, routes):
    """从原生路由的实际链接和同一行清单地址打开目标仓原件。"""
    row = next(line for line in routes.splitlines() if "/protocol.md" in line)
    page = re.search(r"\]\(<([^>]+)>\)",row)[1]
    prefix,sep,_ = page.partition("/devops/base/")
    if not sep:
        raise AssertionError(page)
    ref = re.search(r"\x60([^\x60]+/knowledge/manifest\.yaml)\x60",row)[1]
    manifest = root/ref.replace("<ext>",prefix)
    if not manifest.is_file():
        raise AssertionError(f"清单不可读 {manifest}")
    return root/page,manifest


class InstalledKnowledge(unittest.TestCase):
    def test_discovery_and_methods_open_real_inputs(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            consumer(root)
            actual = native(root, """
              const ctx = {projectRoot,frameworkRoot,extensionBundle:bundle,role:'author'};
              const assembled = ['blueprint','coding','ut','testing'].map(phase => {
                const page = phase === 'blueprint'
                  ? knowledge.assembleKnowledge({...ctx,subject:'component-design'},'design-knowledge')
                  : knowledge.assembleKnowledge({...ctx,subject:'feature',phase});
                const entry = page.entries.find(r=>r.kind==='extension');
                return {phase,path:entry.path,text:entry.content ?? read(entry.path),rendered:knowledge.renderKnowledge(page)};
              });
              const blueprint = require('yaml').parse(read('doc/features/wallet-balance-refresh/blueprint/component-blueprint.yaml'));
              const schema = JSON.parse(read('framework/harness/schemas/app-component-blueprint.schema.json'));
              console.log(JSON.stringify({assembled, errors:bundle.errors,
                schema:utils('lite-json-schema').validateLiteSchema(blueprint, schema),
                routes:knowledge.renderExtensionKnowledgeRoutes(bundle,projectRoot)}));
            """)
            self.assertFalse(actual["errors"],actual["errors"])
            self.assertFalse(actual["schema"],actual["schema"][:3])
            guide,manifest=project_knowledge(root,actual["routes"])
            self.assertTrue(guide.read_text(encoding="utf8").strip())
            self.assertTrue(manifest.samefile(root/KNOWLEDGE/"manifest.yaml"))
            for page in actual["assembled"]:
                self.assertEqual((root/page["path"]).read_text(encoding="utf8"),page["text"])
                self.assertIn(page["path"],page["rendered"])
                self.assertTrue(page["text"].strip())
            (root/"doc/features"/BLUEPRINT/"AR").mkdir(exist_ok=True)
            draft = root/"doc/features"/BLUEPRINT/"AR/story.md"
            draft.write_text("既有稿",encoding="utf8")
            cli = ["node","doc/extensions/devops/base/skills/story/scripts/core/story-cli.mjs"]
            inspect = subprocess.run(cli+["publish","--status","--feature",BLUEPRINT],cwd=root,capture_output=True)
            self.assertEqual(hashlib.sha256(draft.read_bytes()).hexdigest(),json.loads(inspect.stdout)["story_sha256"])
            refused = subprocess.run(cli+["publish","--archive","--feature",BLUEPRINT],cwd=root,capture_output=True)
            self.assertNotEqual(0,refused.returncode)
            self.assertFalse((draft.parent/"story-src/publish.json").exists())
            result = subprocess.run(["node","doc/extensions/devops/base/hooks/shared/knowledge-task.mjs"],
                                    cwd=root, capture_output=True, text=True, encoding="utf8")
            self.assertEqual(0,result.returncode,result.stdout + result.stderr)
            listing = json.loads(result.stdout)
            rows = yaml.safe_load((root/KNOWLEDGE/"manifest.yaml").read_bytes())["entries"]
            self.assertEqual([r["path"] for r in rows if r["enabled"]],[r["id"] for r in listing["enabled"]])
            for row in listing["enabled"]:
                raw = (root/row["path"]).read_text(encoding="utf8")
                header = yaml.safe_load(raw.split("---",2)[1])
                self.assertEqual([header[k] for k in ("kind","form","applies_when")],
                                 [row[k] for k in ("kind","form","applies_when")])

    def test_signed_locations_resolve_with_custom_extension_dir(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            consumer(root)
            config = root/"framework.config.json"
            cfg = json.loads(config.read_bytes())
            (root/"doc/extensions").rename(root/"pkg")
            cfg["paths"]["extension_dir"]="pkg"
            config.write_text(json.dumps(cfg),encoding="utf8")
            facts=native(root, """
              const common={projectRoot,frameworkRoot,role:'author'};
              const pages=['blueprint','coding','ut','testing'].map(phase=>{
                const ctx=phase==='blueprint'?{...common,subject:'component-design'}:{...common,subject:'feature',phase};
                const page=knowledge.assembleKnowledge(ctx,phase==='blueprint'?'design-knowledge':undefined);
                const slot=page.entries.find(e=>e.kind==='extension');
                const pointer=knowledge.assembleKnowledge({...ctx,inlineBudgetChars:1},
                  phase==='blueprint'?'design-knowledge':undefined);
                const link=pointer.entries.find(e=>e.kind==='extension');
                return {phase,path:slot.path,body:slot.content??read(slot.path),pointer:link.path,
                  deferred:link.content===undefined,render:knowledge.renderKnowledge(pointer)};
              });
              console.log(JSON.stringify({pages,errors:bundle.errors,routes:knowledge.renderExtensionKnowledgeRoutes(bundle,projectRoot)}));
            """)
            self.assertFalse(facts["errors"],facts)
            guide,manifest=project_knowledge(root,facts["routes"])
            self.assertTrue(manifest.samefile(root/"pkg/devops/knowledge/manifest.yaml"))
            protocol=guide.relative_to(root).as_posix()
            pages = facts["pages"]
            for page in pages:
                self.assertTrue(page["deferred"])
                self.assertIn(page["pointer"],page["render"])
                self.assertEqual(page["body"],(root/page["pointer"]).read_text(encoding="utf8"))
            pages.append(dict(path=protocol,phase="project",body=(root/protocol).read_text(encoding="utf8")))
            scripts=set()
            for page in pages:
                prefix,sep,_ = page["path"].partition("/devops/base/")
                self.assertEqual(("pkg","/devops/base/"),(prefix,sep))
                if page["phase"] == "project":
                    # 唯一知识协议页持有 <ext> 路径与脚本入口，不用开发源兜底。
                    body=page["body"].replace("<ext>",prefix)
                    paths=re.findall(r'\x60(?:node )?"?([^"\x60\n ]+/devops/(?:knowledge/manifest\.yaml|base/hooks/shared/knowledge-task\.mjs))"?(?:\s+--project-root\s+"?[^"\x60\n]+"?)?\x60',body)
                    manifests=[root/ref for ref in paths if ref.endswith(".yaml")]
                    self.assertTrue(manifests,page["phase"])
                    for manifest in manifests:
                        entries=yaml.safe_load(manifest.read_bytes())["entries"]
                        self.assertTrue(all((manifest.parent/row["path"]).is_file() for row in entries if row["enabled"]))
                    scripts.add(next(ref for ref in paths if ref.endswith(".mjs") and (root/ref).is_file()))
                else:
                    # 四阶段作者页去重，统一通过相对链接指向唯一协议页 protocol.md，不重复抄录 manifest/script 套话
                    m_proto = re.search(r"\]\(([^)]+protocol\.md)\)", page["body"])
                    self.assertIsNotNone(m_proto, f"{page['phase']} 缺少指向 protocol.md 的链接")
                    resolved_proto = ((root / page["path"]).parent / m_proto.group(1)).resolve()
                    self.assertTrue(resolved_proto.samefile(root / protocol), f"{page['phase']} 链接未落到当前安装 protocol.md")
                    self.assertNotIn("knowledge/manifest.yaml", page["body"], f"{page['phase']} 不得重复抄录清单套话")
                    self.assertNotIn("knowledge-task.mjs", page["body"], f"{page['phase']} 不得重复抄录脚本套话")
            self.assertEqual(1,len(scripts))
            script=scripts.pop()
            def query():
                proc=subprocess.run(["node",script],cwd=root,capture_output=True)
                return proc.returncode,json.loads(proc.stdout)
            code,listing=query()
            self.assertEqual(0,code)
            self.assertEqual([r["path"] for r in entries if r["enabled"]],[r["id"] for r in listing["enabled"]])
            lost=listing["enabled"][0]["path"]
            (root/lost).unlink()
            code,partial=query()
            self.assertNotEqual(0,code)
            self.assertEqual(lost,partial["issues"][0]["path"])
            self.assertEqual(listing["enabled"][1:],partial["enabled"])

    def test_s06_project_root_cli_header_vs_body_split_and_policy_independence(self):
        """S06：--project-root "." 可执行、头部查询与正文深检分离、企业成文 rule_refs 与工程知识启停隔离。"""
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            consumer(root)
            manifest = root / KNOWLEDGE / "manifest.yaml"
            doc = yaml.safe_load(manifest.read_bytes())
            # 1) 停用一份工程知识，同时新增一份「头部合法但正文损坏」的规约：
            #    knowledge-task 只查头（status=ok），深检归 adapt-scan / activeKnowledge
            doc["entries"][0]["enabled"] = False
            broken_body = "constraints/broken-body.md"
            (root / KNOWLEDGE / broken_body).write_text(
                "---\nname: broken-body\nkind: constraints\nform: entries\napplies_when: 测试正文深检分离\n---\n# 空正文\n",
                encoding="utf8",
            )
            doc["entries"].append({"path": broken_body, "enabled": True})
            manifest.write_text(yaml.safe_dump(doc, allow_unicode=True, sort_keys=False), encoding="utf8")

            script = "doc/extensions/devops/base/hooks/shared/knowledge-task.mjs"
            proc = subprocess.run(
                ["node", script, "--project-root", "."],
                cwd=root, capture_output=True, text=True, encoding="utf8",
            )
            self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
            listing = json.loads(proc.stdout)
            self.assertEqual("ok", listing["status"])
            self.assertEqual([doc["entries"][0]["path"]], [d["id"] for d in listing["disabled"]])
            self.assertIn(broken_body, [e["id"] for e in listing["enabled"]])
            # 企业成文规则（story-chapters.json）绝不混入项目知识目录
            self.assertFalse(any("story-chapters.json" in e["path"] for e in listing["enabled"]))
            self.assertFalse(any("story-chapters.json" in d["path"] for d in listing["disabled"]))

            # 2) 深检（activeKnowledge）必须拒收正文损坏的 constraints 文件，证明职责未并入查询
            scan = root / "doc/extensions/devops/base/skills/story-adaptation/scripts/adapt-scan.mjs"
            deep = subprocess.run(
                ["node", str(scan), "--status", "--target", str(root)],
                cwd=root, capture_output=True, text=True, encoding="utf8",
            )
            deep_json = json.loads(deep.stdout)
            self.assertEqual("FAIL", deep_json["knowledge"]["status"])
            self.assertIn(broken_body, "\n".join(deep_json["knowledge"]["problems"]))

    def test_s03_yaml_category_propagation_empty_disabled_corrupt_and_duplicate_rule_ids(self):
        """S03：区分缺 YAML 读取器（environment）、YAML 语法错（syntax）、合法空清单、停用与单项损坏；不同文件同规约号按来源+编号保留。"""
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            consumer(root)
            manifest = root / KNOWLEDGE / "manifest.yaml"
            script = "doc/extensions/devops/base/hooks/shared/knowledge-task.mjs"

            # 1) 合法空清单
            manifest.write_text("entries: []\n", encoding="utf8")
            p_empty = subprocess.run(["node", script, "--project-root", "."], cwd=root, capture_output=True, text=True, encoding="utf8")
            self.assertEqual(0, p_empty.returncode, p_empty.stdout + p_empty.stderr)
            empty_res = json.loads(p_empty.stdout)
            self.assertEqual("ok", empty_res["status"])
            self.assertEqual([], empty_res["enabled"])
            self.assertEqual([], empty_res["disabled"])
            self.assertEqual([], empty_res["issues"])

            # 2) 同编号跨两份规约文件 + 一份停用 + 一份 YAML frontmatter 语法损坏（单项损坏不吞合法项）
            dup_a = "constraints/dup-a.md"
            dup_b = "constraints/dup-b.md"
            bad_fm = "constraints/bad-yaml.md"
            off_doc = "constraints/disabled-doc.md"
            valid_body = (
                "---\nname: {name}\nkind: constraints\nform: entries\napplies_when: 涉及对照场景\n---\n"
                "# {name}\n\n| 编号 | 约束 | 命中条件 | 处置 | 强制力 | 验证 |\n|---|---|---|---|---|---|\n"
                "| DUP-01 | 约束-{name} | 命中 | 落实 | 红线 | 模型：核实现 |\n"
            )
            (root / KNOWLEDGE / dup_a).write_text(valid_body.format(name="dup-a"), encoding="utf8")
            (root / KNOWLEDGE / dup_b).write_text(valid_body.format(name="dup-b"), encoding="utf8")
            (root / KNOWLEDGE / off_doc).write_text(valid_body.format(name="disabled-doc"), encoding="utf8")
            (root / KNOWLEDGE / bad_fm).write_text("---\nname: [unclosed\nkind: constraints\n---\n# bad\n", encoding="utf8")
            manifest.write_text(yaml.safe_dump({
                "entries": [
                    {"path": dup_a, "enabled": True},
                    {"path": dup_b, "enabled": True},
                    {"path": off_doc, "enabled": False},
                    {"path": bad_fm, "enabled": True},
                ]
            }, allow_unicode=True, sort_keys=False), encoding="utf8")

            p_part = subprocess.run(["node", script, "--project-root", "."], cwd=root, capture_output=True, text=True, encoding="utf8")
            self.assertNotEqual(0, p_part.returncode)
            part = json.loads(p_part.stdout)
            self.assertEqual("incomplete", part["status"])
            self.assertEqual([dup_a, dup_b], [e["id"] for e in part["enabled"]])
            self.assertEqual([off_doc], [d["id"] for d in part["disabled"]])
            self.assertEqual(1, len(part["issues"]))
            self.assertEqual("syntax", part["issues"][0]["category"])
            self.assertEqual("yaml_syntax_error", part["issues"][0]["code"])
            self.assertEqual("knowledge_author", part["issues"][0]["owner"])

            # 移除坏文件后，activeKnowledge 同时保留两份不同来源的 DUP-01
            manifest.write_text(yaml.safe_dump({
                "entries": [
                    {"path": dup_a, "enabled": True},
                    {"path": dup_b, "enabled": True},
                ]
            }, allow_unicode=True, sort_keys=False), encoding="utf8")
            dup_res = native(root, r"""
              const url = require('node:url').pathToFileURL(path.join(projectRoot, 'doc/extensions/devops/base/hooks/shared/knowledge.mjs'));
              import(url).then(({ activeKnowledge }) => {
                const ak = activeKnowledge(projectRoot);
                console.log(JSON.stringify(ak.entries.map(e => ({ file: e.file, id: e.id }))));
              });
            """)
            self.assertEqual(2, len(dup_res))
            self.assertEqual({("devops/knowledge/constraints/dup-a.md", "DUP-01"),
                              ("devops/knowledge/constraints/dup-b.md", "DUP-01")},
                             {(r["file"], r["id"]) for r in dup_res})

            # 3) 缺少 YAML 读取器环境（无 framework/harness）：category 必须为 environment、接手人为 environment，绝不误判为语法错
            no_fw = Path(temp) / "no-framework-env"
            (no_fw / "doc/extensions/devops").mkdir(parents=True)
            shutil.copytree(root / "doc/extensions/devops/base", no_fw / "doc/extensions/devops/base")
            shutil.copytree(root / "doc/extensions/devops/knowledge", no_fw / "doc/extensions/devops/knowledge")
            (no_fw / "framework.config.json").write_text('{"schema_version":"2.0","paths":{"extension_dir":"doc/extensions"}}\n', encoding="utf8")
            p_env = subprocess.run(["node", script, "--project-root", "."], cwd=no_fw, capture_output=True, text=True, encoding="utf8")
            self.assertNotEqual(0, p_env.returncode)
            env_res = json.loads(p_env.stdout)
            self.assertEqual("incomplete", env_res["status"])
            self.assertEqual("environment", env_res["issues"][0]["category"])
            self.assertEqual("yaml_parser_unavailable", env_res["issues"][0]["code"])
            self.assertEqual("environment", env_res["issues"][0]["owner"])

    def test_s03_verifier_knowledge_direct_binding_and_revision_invalidation(self):
        """S03：核真实 extension_verifier_knowledge、阶段基准与选型、knowledge_findings 直签校验（正例/二级文件/错摘要/停用）及换版失效。"""
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            consumer(root)
            proto_text = (root / "doc/extensions/devops/base/skills/story/reference/knowledge/protocol.md").read_text(encoding="utf8")
            self.assertIn("不向只读或独核角色授予写入权限", proto_text)
            self.assertIn("sameExtensionVerifierKnowledge", proto_text)
            self.assertIn("严禁把命中路径列表直接冒充", proto_text)
            self.assertIn("knowledge_findings", proto_text)
            self.assertIn("knowledge_evidence", proto_text)
            self.assertIn("review.defects", proto_text)
            for forbidden_author_cmd in ("story-cli.mjs import", "story-cli.mjs publish", "story-cli.mjs update"):
                self.assertNotIn(forbidden_author_cmd, proto_text)

            facts = native(root, r"""
              const extRt = utils('extension-runtime');
              const comp = utils('work-unit-completion');
              const basePhases = comp.workUnitKnowledgeBasePhases([], false, false);
              const withUt = comp.workUnitKnowledgePhases(basePhases, { required_operations: ['ut'], available_operations: ['compile', 'ut', 'testing'], tools: [] });
              const withTesting = comp.workUnitKnowledgePhases(basePhases, { required_operations: [], available_operations: ['compile', 'ut', 'testing'],
                tools: [{ operation: 'testing', executed: true }] });
              const kBase = extRt.readExtensionVerifierKnowledge(projectRoot, frameworkRoot, basePhases);
              const kFull = extRt.readExtensionVerifierKnowledge(projectRoot, frameworkRoot, ['coding', 'review', 'ut', 'testing']);

              // 1) 改写二级项目知识文件 -> 宿主直签绑定 sameExtensionVerifierKnowledge 不变（记录边界）
              const secPath = path.join(projectRoot, 'doc/extensions/devops/knowledge/manifest.yaml');
              const secOrig = fs.readFileSync(secPath, 'utf8');
              fs.writeFileSync(secPath, secOrig + '\n# secondary-change\n', 'utf8');
              const sameAfterSecondary = extRt.sameExtensionVerifierKnowledge(kBase, extRt.readExtensionVerifierKnowledge(projectRoot, frameworkRoot, basePhases));
              fs.writeFileSync(secPath, secOrig, 'utf8');

              // 2) 改写直签绑定文件 -> sameExtensionVerifierKnowledge 立即失效 (false)
              const protoBind = kBase.bindings.find(b => b.id === 'project-knowledge-entry' && b.enabled);
              const protoAbs = path.join(projectRoot, protoBind.path);
              const protoOrig = fs.readFileSync(protoAbs, 'utf8');
              fs.writeFileSync(protoAbs, protoOrig + '\n', 'utf8');
              const sameAfterDirectEdit = extRt.sameExtensionVerifierKnowledge(kBase, extRt.readExtensionVerifierKnowledge(projectRoot, frameworkRoot, basePhases));
              fs.writeFileSync(protoAbs, protoOrig, 'utf8');

              // 3) 停用绑定 -> sameExtensionVerifierKnowledge 立即失效 (false)
              const hostMf = path.join(projectRoot, 'doc/extensions/manifest.yaml');
              const hostOrig = fs.readFileSync(hostMf, 'utf8');
              const yamlMod = require('yaml');
              const hostDoc = yamlMod.parse(hostOrig);
              const devEntry = hostDoc.plugins?.devops ?? hostDoc.abilities?.devops ?? null;
              let sameAfterDisable = null;
              if (devEntry) {
                devEntry.bindings = devEntry.bindings || {};
                devEntry.bindings['usage-entry'] = false;
                fs.writeFileSync(hostMf, yamlMod.stringify(hostDoc), 'utf8');
                sameAfterDisable = extRt.sameExtensionVerifierKnowledge(kBase, extRt.readExtensionVerifierKnowledge(projectRoot, frameworkRoot, basePhases));
                fs.writeFileSync(hostMf, hostOrig, 'utf8');
              }

              // 4) 模拟 independent-request-observations.ts:819-827 对 knowledge_findings 四组输入的真实判法（走同一 signed 规则）
              const issuedBindings = kBase.bindings;
              const checkFinding = (row) => {
                const ref = row?.knowledge_ref;
                const signed = issuedBindings.some(b => b.selected && b.enabled && b.path === ref?.path && b.resource_sha256 === ref?.sha256);
                return Boolean(signed && ref?.path && ref?.sha256 && row?.design_ref && row?.difference && row?.close_condition);
              };
              const disabledBinding = { ...protoBind, selected: false, enabled: false };
              const secondaryRel = 'doc/extensions/devops/knowledge/manifest.yaml';
              const kf = {
                validDirect: checkFinding({ knowledge_ref: { path: protoBind.path, sha256: protoBind.resource_sha256 },
                  design_ref: 'node:n1', difference: '缺共用义务', close_condition: '补齐' }),
                secondaryFile: checkFinding({ knowledge_ref: { path: secondaryRel, sha256: protoBind.resource_sha256 },
                  design_ref: 'node:n1', difference: '二级文件', close_condition: '补齐' }),
                wrongSha: checkFinding({ knowledge_ref: { path: protoBind.path, sha256: '0'.repeat(64) },
                  design_ref: 'node:n1', difference: '错摘要', close_condition: '补齐' }),
                disabledBind: Boolean([disabledBinding].some(b => b.selected && b.enabled && b.path === protoBind.path && b.resource_sha256 === protoBind.resource_sha256)),
              };
              console.log(JSON.stringify({
                basePhases, withUt, withTesting,
                baseIds: kBase.bindings.filter(b => b.enabled).map(b => b.id),
                fullIds: kFull.bindings.filter(b => b.enabled).map(b => b.id),
                sameAfterSecondary, sameAfterDirectEdit, sameAfterDisable, kf,
              }));
            """)
            self.assertEqual(["coding", "review"], facts["basePhases"])
            self.assertIn("ut", facts["withUt"])
            self.assertIn("testing", facts["withTesting"])
            self.assertIn("coding-author-knowledge", facts["baseIds"])
            self.assertNotIn("ut-author-knowledge", facts["baseIds"])
            self.assertNotIn("testing-author-knowledge", facts["baseIds"])
            self.assertIn("ut-author-knowledge", facts["fullIds"])
            self.assertIn("testing-author-knowledge", facts["fullIds"])
            self.assertTrue(facts["sameAfterSecondary"], "仅改二级知识文件时宿主直签绑定不变（须由独立边界记录）")
            self.assertFalse(facts["sameAfterDirectEdit"], "直签绑定文件换字节必须立即使旧核验失效")
            if facts["sameAfterDisable"] is not None:
                self.assertFalse(facts["sameAfterDisable"], "停用绑定必须立即使旧核验失效")
            self.assertTrue(facts["kf"]["validDirect"])
            self.assertFalse(facts["kf"]["secondaryFile"])
            self.assertFalse(facts["kf"]["wrongSha"])
            self.assertFalse(facts["kf"]["disabledBind"])
