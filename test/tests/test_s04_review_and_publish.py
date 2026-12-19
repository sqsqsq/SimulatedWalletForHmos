"""发布动作走真实绑定，独立读回与新写入资格分开验证。"""
import hashlib
import json
import shutil
import subprocess
import os
import end_target
import tempfile
import unittest
from pathlib import Path

from test_knowledge_task import consumer, native, REPO_ROOT
from test_s03_story_and_svg import CLI, DRAFT

ADAPTERS = REPO_ROOT / "test/fixtures/demo-extension/adapters"


class NativePublication(unittest.TestCase):
    def test_verified_receipt_and_pending_recovery(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            consumer(root)
            shutil.copytree(ADAPTERS,root/"doc/extensions/devops/adapters")
            feature = root/"doc/features/AR17"
            story = feature/"AR/story.md"
            story.parent.mkdir(parents=True)
            story.write_text(DRAFT,encoding="utf8")
            report = root/"doc/reports/request/17/component-design"
            report.mkdir(parents=True)
            request = report/"request.json"
            request.write_text("{}",encoding="utf8")
            receipt = report/"publication-test.receipt.json"
            payload = dict(locator="AR17",blueprint_id="AR17",component_id="main",
                           request_file=request.relative_to(root).as_posix(),
                           design={"kind":"compact","revision":1,"sha256":"d"*64},
                           document={"path":story.relative_to(root).as_posix(),
                                     "sha256":hashlib.sha256(story.read_bytes()).hexdigest()},
                           baseline={"revision":"1","sha256":"b"*64})
            def action(recover):
                return native(root, """
                  const api=utils('design-extension-action');
                  const [action]=api.resolveDesignExtensionBindings(projectRoot,'component-design.after_design_completion@1',
                    'devops',frameworkRoot).filter(b=>b.kind==='action' && b.enabled);
                  api.runDesignExtensionAction(projectRoot,action,{project_root:projectRoot,...JSON.parse(args[0])},
                    {frameworkRoot}).then(res=>console.log(JSON.stringify(res)));
                """,json.dumps(dict(payload,feature_dir="doc/features/AR17",receipt_path=receipt.relative_to(root).as_posix(),
                                    recover_only=recover)))
            self.assertEqual("write_state_unknown", action(True)["reason"])
            self.assertEqual("review_required",action(False)["reason"])
            self.assertFalse(receipt.exists())
            self.assertFalse((feature/".backups").exists())
            story.write_text("人改稿 v2",encoding="utf8")
            self.assertEqual("not_written",action(True)["reason"])
            history = feature/"AR/story-src/publish.json"
            item={"pending":True}
            doc={"schema":1,"feature":"AR17","archive":{"id":"archive-1","seq":1,"payload":payload,
                                                         "items":{"AR-design.md":item}}}
            history.write_text(json.dumps(doc),encoding="utf8")
            self.assertEqual("write_state_unknown",action(False)["reason"])
            self.assertEqual("write_state_unknown",action(True)["reason"])
            self.assertFalse(receipt.exists())
            item.clear()
            item["readback"]={"revision":"2","sha256":payload["document"]["sha256"]}
            history.write_text(json.dumps(doc),encoding="utf8")
            before=history.read_bytes()
            self.assertEqual("success",action(True)["status"])
            self.assertEqual({**payload,"readback":item["readback"]},json.loads(receipt.read_bytes()))
            readback = native(root, """
              const accept = internal('utils/design-publication','readReceipt');
              const pending = JSON.parse(args[0]);
              const right = accept(projectRoot, pending);
              pending.payload.design.revision++;
              console.log(JSON.stringify([right,accept(projectRoot,pending)]));
            """, json.dumps({"payload":payload,"receipt":receipt.relative_to(root).as_posix(),"plugin":"devops"}))
            self.assertEqual([item["readback"],None],readback)
            self.assertEqual(before,history.read_bytes())
            self.assertEqual("人改稿 v2",story.read_text(encoding="utf8"))


class ChannelBoundary(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name)
        consumer(self.root)
        self.ticket="ARX17"
        self.adapter=self.root/"doc/extensions/devops/adapters"
        shutil.copytree(ADAPTERS,self.adapter)
        (self.root/"framework.config.json").write_text("{}",encoding="utf8")
        self.home=self.root/"doc/features"/self.ticket
        self.story=self.home/"AR/story.md"
        self.story.parent.mkdir(parents=True)
        self.story.write_bytes(b"B")
        self.remote=self.root/"system"/self.ticket/"design.md"
        self.remote.parent.mkdir(parents=True)
        self.remote.write_bytes(b"A")
        (self.remote.parent/"detail.json").write_text(json.dumps({"reqNo":self.ticket,"type":"AR"}),encoding="utf8")
        self.env={**os.environ,"STORY_REQUIREMENT_SYSTEM_DIR":str(self.remote.parents[1]),
                  "TEMP":str(self.root),"TMP":str(self.root)}

    def call(self,*args,ok=True):
        proc=subprocess.run(["node",*args],cwd=self.root,env=self.env,
                            capture_output=True,text=True,encoding="utf8",timeout=80)
        if ok!=(proc.returncode==0):
            raise AssertionError(proc.stdout+proc.stderr)
        return json.loads(proc.stdout) if proc.stdout else proc.stderr

    def publish(self,*args,ok=True):
        return self.call(CLI,"publish","--feature",self.ticket,*args,ok=ok)

    def send(self,identity,*,fault="",ok=True):
        # 从适配器已获权的边界核渠道，绝不制造独审回执。
        item={"local_path":"AR/story.md","local_sha256":hashlib.sha256(self.story.read_bytes()).hexdigest(),
              "remote_path":"design.md","expected_remote_sha256":hashlib.sha256(self.remote.read_bytes()).hexdigest()
              if self.remote.exists() else None,"mode":"write"}
        operation={"id":identity,"items":{"AR-design.md":item}}
        return self.call("-e","""
            const dir='./doc/extensions/devops/adapters/scripts/';
            const m=require(dir+'mcp');
        """+fault+"""
            require(dir+'archive').archiveOne(process.argv[2],null,JSON.parse(process.argv[1]))
               .then(out=>console.log(JSON.stringify(out)));
        """,json.dumps(operation),self.ticket,ok=ok)

    def test_archive_restore_original_while_local_moves_on(self):
        self.assertEqual("system",self.call(CLI,"status","--feature",self.ticket)["source"])
        local=self.root/"manual"
        local.mkdir()
        (local/"request.md").write_bytes(b"local material")
        fetched=self.call(CLI,"init",self.ticket,"--source-dir","manual","--json")
        self.assertEqual("local",fetched["mode"])
        self.assertIsNone(fetched["remote_baseline"])
        self.assertEqual("review_required",self.publish("--archive",ok=False)["reason"])
        self.assertEqual(b"A",self.remote.read_bytes())
        sent=self.send("first")
        backup=self.home/sent["backupPath"]
        query=native(self.root,"""
          const url=require("node:url").pathToFileURL(path.join(projectRoot,
            "doc/extensions/devops/base/skills/story/scripts/core/publish.mjs"));
          import(url).then(({readPublishHistory})=>console.log(JSON.stringify([
            readPublishHistory(args[0],{archive_id:"first"}).before,
            readPublishHistory(args[0],{archive_id:"wrong"}).before,
            readPublishHistory(args[0],{target:"design-review.md"}).last_confirmed])));
        """,str(self.home))
        self.assertEqual([{"sha256":hashlib.sha256(b"A").hexdigest(),"path":sent["backupPath"]},None,None],query)
        self.assertEqual(b"A",backup.read_bytes())
        self.assertEqual(b"B",self.remote.read_bytes())
        def submitted():
            return end_target.story_submitted(self.root,"doc/features",self.ticket,self.remote.parents[1])
        self.assertEqual([],submitted())
        self.story.write_bytes(b"C")
        self.assertTrue(submitted())
        self.assertEqual("review_required",self.publish("--archive",ok=False)["reason"])
        self.assertTrue(self.publish("--restore","--archive-id","first")["verified"])
        self.assertEqual((b"A",b"C"),(self.remote.read_bytes(),self.story.read_bytes()))
        self.assertEqual("restore",self.publish("--status")["last_confirmed"]["kind"])
        self.assertTrue(submitted())
        backup.unlink()
        self.publish("--restore","--archive-id","first",ok=False)
        self.assertEqual(b"A",self.remote.read_bytes())

    def test_reentry_and_conflict_cancellation(self):
        self.send("interrupted",fault="""
          const call=m.callMcp; let sent=false;
          m.callMcp=async (...args)=>{
            if (sent) throw Error("offline");
            const result=await call(...args);
            if(args[1]==="putBody") sent=true;
            return result;
          };
        """,ok=False)
        stamp=self.remote.stat().st_mtime_ns
        self.assertEqual(1,len(self.publish("--status")["pending"]))
        self.story.write_bytes(b"C")
        self.assertTrue(self.publish("--archive")["recovered"])
        self.assertEqual(stamp,self.remote.stat().st_mtime_ns)
        self.assertEqual([b"A"],[p.read_bytes() for p in (self.home/".backups/cloud").glob("*.md")])
        self.remote.write_bytes(b"D")
        conflict=self.publish("--restore",ok=False)
        self.assertEqual(hashlib.sha256(b"D").hexdigest(),conflict["conflict_version"])
        cancel=self.publish("--restore","--cancel-conflict",conflict["conflict_version"])
        self.assertEqual("cancelled",cancel["status"])
        record=self.home/"AR/story-src/publish.json"
        saved=record.read_bytes()
        self.assertEqual(cancel,self.publish("--restore"))
        self.assertEqual(saved,record.read_bytes())
        self.assertEqual(b"D",self.remote.read_bytes())
        self.remote.write_bytes(b"B")
        self.publish("--restore")
        self.assertEqual(b"A",self.remote.read_bytes())
        self.send("not-sent",fault='m.callMcp=()=>{throw Error("offline")};',ok=False)
        self.assertEqual("restore",self.publish("--status")["last_confirmed"]["kind"])

    def test_backup_failure_identical_and_absent(self):
        block=self.home/".backups"
        block.write_bytes(b"local")
        self.send("failed",ok=False)
        self.assertEqual(b"A",self.remote.read_bytes())
        block.unlink()
        self.remote.write_bytes(b"B")
        stamp=self.remote.stat().st_mtime_ns
        self.assertIsNone(self.send("no-change")["backupPath"])
        self.assertEqual(stamp,self.remote.stat().st_mtime_ns)
        self.remote.unlink()
        self.assertIsNone(self.send("fresh")["backupPath"])
        self.assertEqual(b"B",self.remote.read_bytes())
        self.publish("--restore",ok=False)

    def test_feedback_transfers_original_message(self):
        msg='  多行问题\n"原话"  '
        folder=self.adapter/"skills/feedback"
        def submit(ok=True):
            return self.call(CLI,"feedback","--text",msg,ok=ok)
        receipt=submit()
        self.assertEqual("mock",receipt["status"])
        self.assertEqual(msg,json.loads(Path(receipt["receipt"]["saved_to"]).read_bytes())["message"])
        service=folder/"record.mjs"
        service.write_text("throw Error('offline')",encoding="utf8")
        self.assertEqual("failed",submit(False)["status"])
        service.write_text("""
          import fs from 'node:fs';
          fs.writeFileSync('received.txt',fs.readFileSync(0));
          console.log(JSON.stringify({sent:true,id:"received"}));
        """,encoding="utf8")
        self.assertEqual("received",submit()["status"])
        self.assertEqual(msg.encode(),(self.root/"received.txt").read_bytes())
        (folder/"SKILL.md").unlink()
        self.assertEqual("unconfigured",submit()["status"])

    def test_put_response_lost_then_recovered_and_restored(self):
        self.send("lost",fault="""
          const call=m.callMcp;
          m.callMcp=async (...args)=>{
            const receipt=await call(...args);
            if(args[1]==="putBody") throw Error("response lost");
            return receipt;
          };
        """,ok=False)
        self.assertEqual(b"B",self.remote.read_bytes())
        original=self.publish("--status")["pending"][0]["items"]["AR-design.md"]
        self.assertNotIn("written_at",original)
        backup=self.home/original["before"]["path"]
        self.assertEqual(b"A",backup.read_bytes())
        self.story.write_bytes(b"C")
        stamp=self.remote.stat().st_mtime_ns
        self.assertTrue(self.publish("--archive")["recovered"])
        self.assertEqual(stamp,self.remote.stat().st_mtime_ns)
        status=self.publish("--status")
        self.assertEqual([],status["pending"])
        self.assertNotIn("written_at",status["last_confirmed"]["items"]["AR-design.md"])
        self.assertEqual(original["before"],status["before"])
        self.assertEqual([backup],list(backup.parent.glob("*.md")))
        self.assertTrue(self.publish("--restore","--archive-id","lost")["verified"])
        self.assertEqual((b"A",b"C"),(self.remote.read_bytes(),self.story.read_bytes()))
