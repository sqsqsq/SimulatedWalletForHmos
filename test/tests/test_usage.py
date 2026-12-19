"""账本的独立写者与互斥边界。"""
import hashlib
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from test_knowledge_task import consumer,native
from test_s03_story_and_svg import CLI,invoke,DRAFT


class WriteProtection(unittest.TestCase):
    def test_two_requirements_written_at_once_both_survive(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            consumer(root)
            commands=[]
            ledger=root/"doc/usage.json"
            for feature in ("A","B"):
                home=root/"doc/features"/feature
                story=home/"AR/story.md"
                story.parent.mkdir(parents=True)
                story.write_bytes(DRAFT.encode())
                args=["update","--feature",feature,"--update-id","change","--action"]
                invoke(root,*args,"inputs","--request","修订名称","--data",json.dumps(
                    {"actor":{"agent":"host","model":"example"}}))
                story.write_bytes(story.read_bytes()+feature.encode())
                data=json.dumps({"AR/story.md":{"sha256":hashlib.sha256(story.read_bytes()).hexdigest()}})
                commands.append(["node",CLI,*args,"close","--data",data])
            held=ledger.with_name("usage.json.lock.held")
            held.write_bytes(b"")
            stopped=subprocess.run(commands[0],cwd=root,env={**os.environ,"USAGE_LOCK_WAIT_MS":"100"},
                                   capture_output=True,check=True,timeout=40)
            self.assertFalse(json.loads(stopped.stdout)["usage"]["recorded"])
            self.assertFalse(ledger.exists())
            held.unlink()
            procs=[subprocess.Popen(cmd,cwd=root,stdout=subprocess.PIPE,stderr=subprocess.PIPE) for cmd in commands]
            for proc in procs:
                out,err=proc.communicate(timeout=80)
                self.assertEqual(0,proc.returncode,err)
                self.assertTrue(json.loads(out)["usage"]["recorded"],out)
            items=json.loads(ledger.read_bytes())["requirements"]
            self.assertEqual({"A","B"},{k.split("-")[0] for k in items})
            for node in items.values():
                self.assertEqual(("host","example"),(node["agent"],node["model"]))
                self.assertEqual(1,node["steps"]["story update"]["rounds"])
            self.assertFalse(held.exists())

    def test_no_authority_for_managed_or_unfinished_work(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            consumer(root)
            results=native(root,"""
              const url=require("node:url").pathToFileURL(path.join(projectRoot,
                "doc/extensions/devops/base/skills/story/scripts/core/usage.mjs"));
              import(url).then(({recordUsage})=>{
                const items=["spec","plan","review","coding","ut","testing","story","archive","restore",
                  "story update","story update","story update"].map((activity,index)=>{
                  const status=["COMPLETED","waiting","partial"][index%3];
                  try {
                    return recordUsage({root:projectRoot,feature:"REQ"},activity,
                      {feature:"REQ",status,completion_target:"verify",exit_code:0});
                  } catch (error) {return error.constructor.name;}
                });
                console.log(JSON.stringify(items));
              });
            """)
            self.assertEqual(["UsageError"]*12,results)
            self.assertFalse((root/"doc/usage.json").exists())
            self.assertFalse(list((root/"doc/features").rglob(".usage*")))
