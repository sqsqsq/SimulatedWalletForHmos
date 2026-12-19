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
