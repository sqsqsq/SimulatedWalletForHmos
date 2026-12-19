"""设计发现与工作单元从真实启用的资源取得知识。"""
import hashlib
import json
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
            self.assertIn("knowledge/manifest.yaml",actual["routes"])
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
