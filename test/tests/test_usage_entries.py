"""独立交回复用、坏账恢复和查询隔离。"""
import json
import tempfile
import unittest
from unittest import mock
import run_case
from pathlib import Path

from ext_workspace import HOST_VERSION, host_data, host_reply, managed_story, use_host_replies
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
            inp1=update("inputs","--request","仅改第一处文案")
            update("prepare")
            with mock.patch.object(run_case,"REPO_ROOT",root):
                self.assertEqual(["one"],run_case.update_round("T1")["open"])
            update("close",ok=False)
            self.assertFalse(ledger.exists())
            self.assertFalse(list(home.rglob(".usage*")))
            cand1=home/inp1["candidates"]["AR/story.md"]
            cand1.write_bytes(cand1.read_bytes().replace("最新余额".encode(),"可用余额".encode(),1))
            # 账坏了不耽误合入结案，之后每次只重试记账
            for name,invalid in (("apply",b"{oops"),("close",b"<<<<<<< merge"),("close",b'{"schema":0}'),("close",b"\xff")):
                ledger.write_bytes(invalid)
                facts=update(name)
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
            self.assertEqual(HOST_VERSION,nodes[key]["fw"])
            self.assertIsNone(nodes[key]["agent"])
            self.assertIsNone(nodes[key]["model"])
            self.assertTrue(use["warnings"])
            self.assertFalse(update("close")["usage"]["changed"])
            update("status")
            self.assertEqual(first,ledger.read_bytes())
            self.assertEqual(b"later manual work",story.read_bytes())
            inp2=update("inputs","--request","补正文",uid="two")
            cand2=home/inp2["candidates"]["AR/story.md"]
            cand2.write_bytes(DRAFT.encode())
            self.assertTrue(update("apply",uid="two")["usage"]["recorded"])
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
                    inp = call("r"+n,"inputs","--request","补充说明","--data",json.dumps(
                        {"actor":{"agent":"a"+n,"model":"m"+n}}))
                    cand = root/"doc/features/T1"/inp["candidates"]["AR/story.md"]
                    cand.write_bytes(cand.read_bytes()+n.encode())
                    return call("r"+n,"apply")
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

    def test_a_signed_story_is_settled_once_per_accepted_call(self):
        """直办成文与独审各记一次；身份沿用输出根里的旧时刻，需求行不变；只交预览时宿主没有列出活动，账本不动。"""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            consumer(root)
            request = "doc/reports/request/AR-PUB/component-design/request.json"
            story = root / "work/deep/AR/story.md"
            story.parent.mkdir(parents=True)
            story.write_text(DRAFT, encoding="utf8")
            (root / "work/deep/.usage-id").write_text("20261130T080000.000Z\n", encoding="utf8")
            sha = managed_story(root, "AR-PUB", story, request_file=request)["publication"]["document"]["sha256"]
            ledger = root / "doc/usage.json"

            def settle(rows, ok=True):
                use_host_replies(root, activities=[{"when": {}, "reply": host_reply("activities", feature="AR-PUB", request_file=request, created_at="2026-12-01T12:00:00Z", activities=rows)}])
                return invoke(root, "usage", "--finalize", "--request-file", request, ok=ok)

            preview = settle([], ok=False)
            self.assertEqual("completion_evidence_unavailable", preview["reason"])
            self.assertFalse(ledger.exists())
            call = lambda role, who, start, end: host_data("activity", feature="AR-PUB", role=role, subject_ref=sha, invoke_id=who,
                                                           started_at=f"2026-12-01T12:{start}:00Z", ended_at=f"2026-12-01T12:{end}:00Z")
            author, review = call("publication_author", "p1", "01", "03"), call("publication_review", "p2", "03", "04")
            done = settle([author, review])
            self.assertEqual("AR-PUB-20261130T080000.000Z", done["key"])
            steps = lambda: json.loads(ledger.read_text(encoding="utf8"))["requirements"][done["key"]]["steps"]
            self.assertEqual({"story": {"spent": 120}, "review": {"spent": 60}}, steps())
            before = ledger.read_bytes()
            self.assertFalse(settle([author, review])["changed"])
            nameless = settle([author, {**review, "invoke_id": None}])
            self.assertFalse(nameless["changed"])
            self.assertTrue(any("publication_review" in s for s in nameless["missing_identity"]), nameless)
            self.assertEqual(before, ledger.read_bytes())
            # 两处都有身份：新记录归主体目录，旧目录里确认过的、写完账却没来得及确认的都不再记
            home, old = root / "doc/features/AR-PUB", root / "work/deep/AR/story-src/usage-pending.json"
            mine = home / "AR/story-src/usage-pending.json"
            (home / ".usage-id").write_text("20261130T090000.000Z\n", encoding="utf8")
            old.parent.mkdir(parents=True, exist_ok=True)
            old.write_text(json.dumps({"schema": 1, "key": done["key"], "confirmed_ids": ["invoke:p1"], "last_completed_at": None,
                                       "pending": {"had_node": True, "before_steps": {}, "after_steps": steps(), "new_ids": ["invoke:p2"]}}), encoding="utf8")
            mine.unlink()
            self.assertEqual([], settle([author, review])["added"])
            self.assertEqual(before, ledger.read_bytes())
            moved = settle([author, review, call("publication_review", "p3", "05", "06")])
            self.assertEqual(("AR-PUB-20261130T090000.000Z", ["invoke:p3"]), (moved["key"], [row["id"] for row in moved["added"]]))
            self.assertEqual({"story": {"spent": 120}, "review": {"spent": 60}}, steps(), "旧行保持原样")
            # 工程改动没有完成事实时，成文照记，缺的那一项写明
            self.assertEqual("completion_evidence_unavailable", done["unrecorded_work"]["reason"])

            # 只核收已有的稿：没有人写稿也没有施工，不算漏记；为核收做的独审是真的工作，记一次，重复核收不再记
            before = ledger.read_bytes()
            managed_story(root, "AR-PUB", story, request_file=request, request={"target": "publication"})
            read_only = {**author, "role": "publication_receipt"}
            empty = settle([read_only], ok=False)
            self.assertEqual(("receipt_only", False), (empty["reason"], empty["changed"]), empty)
            self.assertNotIn("unrecorded", str(empty))
            self.assertNotIn("missing_identity", str(empty))
            self.assertEqual(before, ledger.read_bytes())
            taken = settle([read_only, call("publication_review", "p4", "07", "08")])
            self.assertEqual((["invoke:p4"], False, False), ([row["id"] for row in taken["added"]], "unrecorded_work" in taken, "missing_identity" in taken), taken)
            self.assertEqual({"review": {"spent": 120}}, json.loads(ledger.read_text(encoding="utf8"))["requirements"][moved["key"]]["steps"])
            self.assertFalse(settle([read_only, call("publication_review", "p4", "07", "08")])["changed"])
