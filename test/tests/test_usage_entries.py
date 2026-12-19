"""独立交回复用、坏账恢复和查询隔离。"""
import hashlib
import json
import tempfile
import unittest
from unittest import mock
import run_case
from pathlib import Path

from test_knowledge_task import consumer
from test_s03_story_and_svg import DRAFT,invoke


class StoryCommandsRecordUse(unittest.TestCase):
    def test_an_update_round_runs_from_inputs_begin_to_closing(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            consumer(root)
            home=root/"doc/features/T1"
            story=home/"AR/story.md"
            story.parent.mkdir(parents=True)
            story.write_bytes(DRAFT.encode())
            ledger=root/"doc/usage.json"
            def update(action,*args,uid="one",ok=True):
                return invoke(root,"update","--feature","T1","--update-id",uid,"--action",action,*args,ok=ok)
            new=root/"incoming"
            new.mkdir()
            (new/"request.md").write_bytes(b"content")
            invoke(root,"init","T1","--source-dir",str(new))
            invoke(root,"check","--feature","T1")
            invoke(root,"publish","--feature","T1","--status")
            self.assertFalse(ledger.exists())
            self.assertFalse(list(home.rglob(".usage*")))
            update("inputs","--request","仅改第一处文案")
            update("prepare")
            with mock.patch.object(run_case,"REPO_ROOT",root):
                self.assertEqual(["one"],run_case.update_round("T1")["open"])
            update("close",ok=False)
            self.assertFalse(ledger.exists())
            self.assertFalse(list(home.rglob(".usage*")))
            story.write_bytes(story.read_bytes().replace("最新余额".encode(),"可用余额".encode(),1))
            results={"AR/story.md":{"sha256":hashlib.sha256(story.read_bytes()).hexdigest()}}
            for invalid in (b"{oops",b"<<<<<<< merge",b'{"schema":0}',b"\xff"):
                ledger.write_bytes(invalid)
                facts=update("close","--data",json.dumps(results))
                self.assertEqual("closed",facts["status"])
                self.assertFalse(facts["usage"]["recorded"])
                self.assertEqual(invalid,ledger.read_bytes())
            story.write_bytes(b"later manual work")
            old={"schema":1,"requirements":{"AR7-20260909T123456.123Z":{"ext":"2.0.9","fw":None,
                  "agent":None,"model":None,"steps":{"spec":{"spent":5},"plan":{}}}}}
            ledger.write_text(json.dumps(old),encoding="utf8")
            use=update("close")["usage"]
            self.assertTrue(use["recorded"],use)
            key=use["key"]
            first=ledger.read_bytes()
            nodes=json.loads(first)["requirements"]
            self.assertEqual(old["requirements"]["AR7-20260909T123456.123Z"],nodes["AR7-20260909T123456.123Z"])
            self.assertEqual(1,nodes[key]["steps"]["story update"]["rounds"])
            self.assertEqual("3.1.0",nodes[key]["fw"])
            self.assertIsNone(nodes[key]["agent"])
            self.assertIsNone(nodes[key]["model"])
            self.assertTrue(use["warnings"])
            self.assertFalse(update("close")["usage"]["changed"])
            update("status")
            self.assertEqual(first,ledger.read_bytes())
            self.assertEqual(b"later manual work",story.read_bytes())
            update("inputs","--request","补正文",uid="two")
            story.write_bytes(DRAFT.encode())
            results["AR/story.md"]["sha256"]=hashlib.sha256(story.read_bytes()).hexdigest()
            update("close","--data",json.dumps(results),uid="two")
            self.assertFalse(update("close")["usage"]["changed"])
            with mock.patch.object(run_case,"REPO_ROOT",root):
                self.assertEqual(["one","two"],run_case.update_round("T1")["closed"])
            self.assertEqual(2,json.loads(ledger.read_bytes())["requirements"][key]["steps"]["story update"]["rounds"])

    def test_late_settlement_keeps_completion_version_and_last_actor(self):
        import yaml
        from datetime import datetime
        for intervening in (False,True):
            with self.subTest(intervening=intervening),tempfile.TemporaryDirectory() as tmp:
                root=Path(tmp)
                consumer(root)
                story=root/"doc/features/T1/AR/story.md"
                story.parent.mkdir(parents=True)
                story.write_bytes(DRAFT.encode())
                ledger=root/"doc/usage.json"
                manifest=root/"doc/extensions/devops/manifest.yaml"
                installed=yaml.safe_load(manifest.read_bytes())
                def call(uid,name,*args):
                    return invoke(root,"update","--feature","T1","--update-id",uid,"--action",name,*args)
                def complete(n):
                    call("r"+n,"inputs","--request","补充说明","--data",json.dumps(
                        {"actor":{"agent":"a"+n,"model":"m"+n}}))
                    story.write_bytes(story.read_bytes()+n.encode())
                    return call("r"+n,"close","--data",json.dumps(
                        {"AR/story.md":{"sha256":hashlib.sha256(story.read_bytes()).hexdigest()}}))
                ledger.write_bytes(b"{broken")
                first=complete("1")
                self.assertFalse(first["usage"]["recorded"])
                ledger.unlink()
                newer="2.0.10-rc.2"
                manifest.write_text(yaml.safe_dump({**installed,"version":newer}),encoding="utf8")
                rounds=[first]
                if intervening:
                    second=complete("2")
                    self.assertTrue(second["usage"]["recorded"])
                    rounds.append(second)
                original=story.read_bytes()
                retry=call("r1","close")
                self.assertEqual(first["closed_at"],retry["closed_at"])
                node=json.loads(ledger.read_bytes())["requirements"][retry["usage"]["key"]]
                self.assertEqual(2 if intervening else 1,node["steps"]["story update"]["rounds"])
                self.assertEqual((newer,"a2","m2") if intervening else (installed["version"],"a1","m1"),
                                 (node["ext"],node["agent"],node["model"]))
                elapsed=sum(int((datetime.fromisoformat(row["closed_at"])-datetime.fromisoformat(row["started_at"])).total_seconds()+0.5)
                            for row in rounds)
                self.assertEqual(elapsed,node["steps"]["story update"].get("spent",0))
                self.assertIn("等待",retry["usage"]["timing"])
                settled=ledger.read_bytes()
                self.assertFalse(call("r1","close")["usage"]["changed"])
                self.assertEqual(ledger.read_bytes(),settled)
                if intervening:
                    self.assertFalse(call("r2","close")["usage"]["changed"])
                    self.assertEqual(ledger.read_bytes(),settled)
                self.assertEqual(story.read_bytes(),original)
