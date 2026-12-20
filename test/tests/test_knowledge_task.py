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
                # 按签发路径代入入口，实际打开清单并执行脚本，不用开发源兜底。
                body=page["body"].replace("<ext>",prefix)
                paths=re.findall(r'\x60(?:node )?"?([^"\x60\n ]+/devops/(?:knowledge/manifest\.yaml|base/hooks/shared/knowledge-task\.mjs))"?(?:\s+--project-root\s+"?[^"\x60\n]+"?)?\x60',body)
                manifests=[root/ref for ref in paths if ref.endswith(".yaml")]
                self.assertTrue(manifests,page["phase"])
                for manifest in manifests:
                    entries=yaml.safe_load(manifest.read_bytes())["entries"]
                    self.assertTrue(all((manifest.parent/row["path"]).is_file() for row in entries if row["enabled"]))
                if page["phase"] not in ("ut","testing"):
                    scripts.add(next(ref for ref in paths if ref.endswith(".mjs") and (root/ref).is_file()))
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
