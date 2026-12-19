"""启用路径按目标仓声明，直接访问与脚本访问读到同一原件。"""
import json
import subprocess
import tempfile
import unittest
from pathlib import Path

import yaml
from test_knowledge_task import KNOWLEDGE, consumer


def query(root, role="coding", target=""):
    script = root/"doc/extensions/devops/base/hooks/shared/knowledge-task.mjs"
    probe = """const [url, root, role, target] = process.argv.slice(1);
      const {listKnowledge} = await import(url);
      console.log(JSON.stringify(listKnowledge(root,{role,target})));"""
    result = subprocess.run(["node","--input-type=module","-e",probe,script.as_uri(),str(root),role,target],
                            cwd=root,capture_output=True,text=True,encoding="utf8")
    if result.returncode:
        raise AssertionError(result.stderr)
    return json.loads(result.stdout)


class ActiveKnowledge(unittest.TestCase):
    def test_current_sources_and_disabled(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            consumer(root)
            manifest = root/KNOWLEDGE/"manifest.yaml"
            doc = yaml.safe_load(manifest.read_bytes())
            off = doc["entries"][0]
            off["enabled"] = False
            (root/KNOWLEDGE/off["path"]).unlink()
            manifest.write_text(yaml.safe_dump(doc,allow_unicode=True),encoding="utf8")
            before = {p:p.read_bytes() for p in (root/KNOWLEDGE).rglob("*") if p.is_file()}
            data = query(root, "blueprint", "unregistered")
            self.assertFalse(data["issues"])
            self.assertEqual([off["path"]],[i["id"] for i in data["disabled"]])
            self.assertEqual([i["path"] for i in doc["entries"][1:]],[i["id"] for i in data["enabled"]])
            self.assertEqual(before,{p:p.read_bytes() for p in (root/KNOWLEDGE).rglob("*") if p.is_file()})

            missing, broken = doc["entries"][1:3]
            (root/KNOWLEDGE/missing["path"]).unlink()
            file = root/KNOWLEDGE/broken["path"]
            file.write_text("---\nkind: bad\n---\n", encoding="utf8")
            doc["entries"].append({"path":"../outside.md","enabled":True})
            manifest.write_text(yaml.safe_dump(doc,allow_unicode=True),encoding="utf8")
            result = query(root)
            self.assertEqual("incomplete", result["status"])
            self.assertEqual(result, query(root,"blueprint","unknown-new-feature"))
            self.assertEqual(data["disabled"], result["disabled"])
            self.assertEqual({(KNOWLEDGE/p).as_posix() for p in (missing["path"], broken["path"], "manifest.yaml")},
                             {issue["path"] for issue in result["issues"]})
            self.assertEqual(data["enabled"][2:], result["enabled"])
