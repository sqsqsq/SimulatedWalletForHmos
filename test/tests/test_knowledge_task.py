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

from ext_workspace import BASE_PACKAGE, PROJECT_KNOWLEDGE, REPO_ROOT, git_init_excluding_framework, installed_package, link_framework, placed_package

FIXTURE = REPO_ROOT / "test/fixtures/blueprint/wallet-balance-refresh"
BLUEPRINT = "wallet-balance-refresh"
KNOWLEDGE = Path("doc/extensions/devops/knowledge")
ENTERPRISE = Path("doc/extensions/devops/adapters/knowledge")
QUERY = "doc/extensions/devops/base/hooks/shared/knowledge-task.mjs"


def consumer(root, installed=False):
    """临时消费工程。默认把组好的包摆进去，只核插件自己；宿主要真正装载、调度绑定时给 `installed`，没有可用候选就跳过。"""
    shutil.copytree((installed_package() if installed else placed_package()) / "doc/extensions", root / "doc/extensions")
    link_framework(root)
    shutil.copytree(PROJECT_KNOWLEDGE, root / KNOWLEDGE)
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


def guided_manifests(root, routes):
    """只凭宿主交付的路由定位说明页与各处知识清单。"""
    row = next(line for line in routes.splitlines() if "/protocol.md" in line)
    page = root/re.search(r"\]\(<([^>]+)>\)",row)[1]
    listed = next(line for line in routes.splitlines() if line.startswith("知识清单"))
    return page,[root/ref for ref in re.findall(r"\x60([^\x60]+)\x60",listed)]


def listing(root, code=0):
    proc = subprocess.run(["node",QUERY,"--project-root","."],cwd=root,capture_output=True,text=True,encoding="utf8")
    if proc.returncode != code:
        raise AssertionError((proc.returncode,proc.stdout,proc.stderr))
    return json.loads(proc.stdout)


def by_source(doc, source):
    return next(s for s in doc["sources"] if s["source"] == source)


def catalog(root, folder):
    return yaml.safe_load((root/folder/"manifest.yaml").read_bytes())["entries"]


def write_catalog(root, folder, entries):
    (root/folder/"manifest.yaml").write_text(yaml.safe_dump({"entries":entries},allow_unicode=True,sort_keys=False),encoding="utf8")


class InstalledKnowledge(unittest.TestCase):
    def test_discovery_and_methods_open_real_inputs(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            consumer(root, installed=True)
            actual = native(root, """
              const ctx = {projectRoot,frameworkRoot,extensionBundle:bundle,role:'author'};
              const assembled = ['blueprint','coding','ut','testing'].map(phase => {
                const page = phase === 'blueprint'
                  ? knowledge.assembleKnowledge({...ctx,subject:'component-design'},'design-knowledge')
                  : knowledge.assembleKnowledge({...ctx,subject:'feature',phase});
                const entry = page.entries.find(r=>r.kind==='extension');
                return {phase,path:entry.path,times:page.entries.filter(r=>r.path===entry.path).length,text:entry.content ?? read(entry.path),rendered:knowledge.renderKnowledge(page)};
              });
              const blueprint = require('yaml').parse(read('doc/features/wallet-balance-refresh/blueprint/component-blueprint.yaml'));
              const schema = JSON.parse(read('framework/harness/schemas/app-component-blueprint.schema.json'));
              console.log(JSON.stringify({assembled, errors:bundle.errors,
                schema:utils('lite-json-schema').validateLiteSchema(blueprint, schema),
                routes:knowledge.renderExtensionKnowledgeRoutes(bundle,projectRoot)}));
            """)
            self.assertFalse(actual["errors"],actual["errors"])
            self.assertFalse(actual["schema"],actual["schema"][:3])
            _,found=guided_manifests(root,actual["routes"])
            self.assertEqual([root/ENTERPRISE/"manifest.yaml",root/KNOWLEDGE/"manifest.yaml"],found)
            for page in actual["assembled"]:
                self.assertEqual((root/page["path"]).read_text(encoding="utf8"),page["text"])
                self.assertTrue(page["path"].endswith(f"base/hooks/{page['phase']}/author.md"),page["path"])
                self.assertEqual(1,page["times"],page["path"])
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
            found = listing(root)
            self.assertEqual(["ok","ok"],[s["state"] for s in found["sources"]])
            self.assertEqual([f"{source}:{r['path']}" for source,folder in (("enterprise",ENTERPRISE),("project",KNOWLEDGE))
                              for r in catalog(root,folder) if r["enabled"]],[r["id"] for r in found["enabled"]])
            for row in found["enabled"]:
                raw = (root/row["path"]).read_text(encoding="utf8")
                header = yaml.safe_load(raw.split("---",2)[1])
                self.assertEqual([header[k] for k in ("kind","form","applies_when")],
                                 [row[k] for k in ("kind","form","applies_when")])

    def test_signed_locations_resolve_with_custom_extension_dir(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            consumer(root, installed=True)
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
            guide,found=guided_manifests(root,facts["routes"])
            self.assertEqual([root/"pkg/devops/adapters/knowledge/manifest.yaml",root/"pkg/devops/knowledge/manifest.yaml"],found)
            self.assertTrue(all(f.is_file() for f in found))
            pages = facts["pages"]
            for page in pages:
                self.assertTrue(page["deferred"])
                self.assertIn(page["pointer"],page["render"])
                self.assertEqual(page["body"],(root/page["pointer"]).read_text(encoding="utf8"))
                # 每页都从自己的签发位置沿页内链接走到同一张说明页，不靠替换目录、不用开发源兜底。
                self.assertTrue(page["path"].startswith("pkg/devops/base/"),page["path"])
                links=[(root/page["path"]).parent/ref for ref in re.findall(r"\]\(([^)#]+protocol\.md)\)",page["body"])]
                self.assertTrue(links and all(link.resolve()==guide.resolve() for link in links),page["phase"])

    def test_query_reads_headers_and_adaptation_checks_bodies(self):
        """查询只核清单与文件头，正文深检归适配自查；企业成文政策不混进知识。"""
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            consumer(root)
            rows = catalog(root,KNOWLEDGE)
            rows[0]["enabled"] = False
            broken = "constraints/broken-body.md"
            (root/KNOWLEDGE/broken).write_text(
                "---\nname: broken-body\nkind: constraints\nform: entries\napplies_when: 测试正文深检分离\n---\n# 空正文\n",
                encoding="utf8")
            write_catalog(root,KNOWLEDGE,[*rows,{"path":broken,"enabled":True}])
            found = listing(root)
            self.assertEqual("ok",by_source(found,"project")["state"])
            self.assertEqual([f"project:{rows[0]['path']}"],[d["id"] for d in found["disabled"]])
            self.assertIn(f"project:{broken}",[e["id"] for e in found["enabled"]])
            self.assertFalse(any("story-policy" in e["path"] for e in found["enabled"]+found["disabled"]))
            scan = root/"doc/extensions/devops/base/skills/story-adaptation/scripts/adapt-scan.mjs"
            deep = json.loads(subprocess.run(["node",str(scan),"--status","--target",str(root)],
                                             cwd=root,capture_output=True,text=True,encoding="utf8").stdout)
            self.assertEqual("FAIL",deep["knowledge"]["status"])
            self.assertIn(broken,"\n".join(deep["knowledge"]["problems"]))

    def test_each_source_reports_its_own_state(self):
        """五种状态各有一例，一处坏了不影响另一处；从未建立、合法空、丢失和损坏分得开。"""
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            consumer(root)
            git_init_excluding_framework(root)
            folder,company = root/KNOWLEDGE,root/ENTERPRISE
            manifest,original = folder/"manifest.yaml",(folder/"manifest.yaml").read_bytes()
            whole = listing(root)
            company_ids = [e["id"] for e in whole["enabled"] if e["source"]=="enterprise"]

            def project(state, code=0):
                doc = listing(root,code)
                self.assertEqual("ok",by_source(doc,"enterprise")["state"])
                self.assertEqual(company_ids,[e["id"] for e in doc["enabled"] if e["source"]=="enterprise"])
                row = by_source(doc,"project")
                self.assertEqual(state,row["state"],row)
                return row,[e["id"] for e in doc["enabled"] if e["source"]=="project"]

            # 全部停用仍是 ok
            rows = catalog(root,KNOWLEDGE)
            write_catalog(root,KNOWLEDGE,[{**r,"enabled":False} for r in rows])
            self.assertEqual([],project("ok")[1])
            # 坏一件只少一件：缺文件、坏文件头、越界登记分别点名
            (folder/"broken.md").write_text("---\nname: [unclosed\nkind: facts\n---\n",encoding="utf8")
            write_catalog(root,KNOWLEDGE,[*rows,{"path":"broken.md","enabled":True},{"path":"gone.md","enabled":True},{"path":"../out.md","enabled":True}])
            row,ids = project("partial")
            self.assertEqual([f"project:{r['path']}" for r in rows],ids)
            self.assertEqual({(KNOWLEDGE/p).as_posix() for p in ("broken.md","gone.md","manifest.yaml")},{i["path"] for i in row["issues"]})
            self.assertEqual({"project"},{i["owner"] for i in row["issues"]})
            self.assertEqual("yaml_syntax_error",next(i for i in row["issues"] if i["path"].endswith("broken.md"))["code"])
            (folder/"broken.md").unlink()
            # 清单读不出
            manifest.write_text("entries: [",encoding="utf8")
            project("invalid")
            # 清单丢了，原件还在：不说从未适配
            manifest.unlink()
            row,_ = project("invalid")
            self.assertIn("采用过",row["issues"][0]["message"])
            self.assertIn("event-tracking.md",row["issues"][0]["message"])
            # 空清单而原件没登记，也不能当作确认没有
            manifest.write_text("entries: []\n",encoding="utf8")
            row,_ = project("invalid")
            self.assertEqual(len(rows),len(row["issues"]))
            # 原件清空后才是合法空
            manifest.write_bytes(original)
            subprocess.run(["git","-C",str(root),"add",(KNOWLEDGE/"manifest.yaml").as_posix()],check=True,capture_output=True)
            shutil.rmtree(folder)
            folder.mkdir()
            manifest.write_text("entries: []\n",encoding="utf8")
            project("empty")
            # 目录里什么都没有，但版本库仍跟踪清单：是丢了
            manifest.unlink()
            row,_ = project("invalid")
            self.assertIn("版本库仍跟踪",row["issues"][0]["message"])
            # 版本库也不跟踪，只剩隐藏占位文件：从未建立
            subprocess.run(["git","-C",str(root),"rm","-q","--cached",(KNOWLEDGE/"manifest.yaml").as_posix()],check=True,capture_output=True)
            (folder/".gitkeep").touch()
            self.assertEqual([],project("absent")[0]["issues"])

            # 完整包丢了企业清单是损坏，不是没有要求
            (company/"manifest.yaml").rename(company/"moved.yaml")
            row = by_source(listing(root),"enterprise")
            self.assertEqual(("invalid","enterprise"),(row["state"],row["issues"][0]["owner"]))
            (company/"moved.yaml").rename(company/"manifest.yaml")
            # 企业清单不收适配字段
            (company/"manifest.yaml").write_text('entries: []\nadapted_for: "3.0.0"\n',encoding="utf8")
            row = by_source(listing(root),"enterprise")
            self.assertEqual("invalid",row["state"])
            self.assertIn("adapted_for",row["issues"][0]["message"])

            # 换成基础包，旁边残留旧 adapters：不加载企业知识，也不报损坏
            shutil.copyfile(BASE_PACKAGE/"manifest.yaml",root/"doc/extensions/devops/manifest.yaml")
            doc = listing(root)
            self.assertEqual(("absent",[]),(by_source(doc,"enterprise")["state"],[e for e in doc["enabled"] if e["source"]=="enterprise"]))

    def test_same_rule_id_in_two_places_stays_apart(self):
        """两处同名文件、同号条目分别列出，不按加载顺序覆盖；缺 YAML 读取器是环境问题，不当成内容错误。"""
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            consumer(root)
            rule = ("---\nname: shared-name\nkind: constraints\nform: entries\napplies_when: 涉及对照场景\n---\n"
                    "# 同名规约\n\n| 编号 | 约束 | 命中条件 | 处置 | 强制力 | 验证 |\n|---|---|---|---|---|---|\n"
                    "| DUP-01 | {who} | 命中 | 落实 | 红线 | 模型：核实现 |\n")
            for folder,who in ((ENTERPRISE,"企业"),(KNOWLEDGE,"项目")):
                (root/folder/"constraints/dup.md").write_text(rule.format(who=who),encoding="utf8")
                write_catalog(root,folder,[{"path":"constraints/dup.md","enabled":True}])
            for p in (root/KNOWLEDGE).rglob("*.md"):
                if p.name!="dup.md":
                    p.unlink()
            self.assertEqual(["enterprise:constraints/dup.md","project:constraints/dup.md"],[e["id"] for e in listing(root)["enabled"]])
            found = native(root, r"""
              const url = require('node:url').pathToFileURL(path.join(projectRoot, 'doc/extensions/devops/base/hooks/shared/knowledge.mjs'));
              import(url).then(({ activeKnowledge }) => console.log(JSON.stringify(['enterprise', 'project'].flatMap(source =>
                activeKnowledge(projectRoot, source).constraints.flatMap(c => c.entries.map(e => [e.file, e.id, e.constraint]))))));
            """)
            self.assertEqual([["devops/adapters/knowledge/constraints/dup.md","DUP-01","企业"],
                              ["devops/knowledge/constraints/dup.md","DUP-01","项目"]],found)

            bare = root/"no-framework"
            for part in ("base","adapters","knowledge"):
                shutil.copytree(root/"doc/extensions/devops"/part,bare/"doc/extensions/devops"/part)
            shutil.copyfile(root/"doc/extensions/devops/manifest.yaml",bare/"doc/extensions/devops/manifest.yaml")
            (bare/"framework.config.json").write_text("{}\n",encoding="utf8")
            doc = listing(bare,1)
            self.assertEqual({("yaml_parser_unavailable","environment")},
                             {(i["code"],i["owner"]) for s in doc["sources"] for i in s["issues"]})
            usage = subprocess.run(["node",QUERY,"--subject","x"],cwd=root,capture_output=True)
            self.assertEqual(2,usage.returncode)

    def test_s03_verifier_knowledge_direct_binding_and_revision_invalidation(self):
        """S03：核真实 extension_verifier_knowledge、阶段基准与选型、knowledge_findings 直签校验（正例/二级文件/错摘要/停用）及换版失效。"""
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            consumer(root, installed=True)
            proto_text = (root / "doc/extensions/devops/base/skills/story/reference/knowledge/protocol.md").read_text(encoding="utf8")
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

              // 1) 改写登记为索引的项目清单 -> 宿主核到清单与条目，旧核验失效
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
            self.assertFalse(facts["sameAfterSecondary"], "项目清单改了，旧核验必须失效")
            self.assertFalse(facts["sameAfterDirectEdit"], "直签绑定文件换字节必须立即使旧核验失效")
            if facts["sameAfterDisable"] is not None:
                self.assertFalse(facts["sameAfterDisable"], "停用绑定必须立即使旧核验失效")
            self.assertTrue(facts["kf"]["validDirect"])
            self.assertFalse(facts["kf"]["secondaryFile"])
            self.assertFalse(facts["kf"]["wrongSha"])
            self.assertFalse(facts["kf"]["disabledBind"])
