"""发布动作走真实绑定，独立读回与新写入资格分开验证。"""
import hashlib
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from test_knowledge_task import consumer, native, REPO_ROOT
from test_s03_story_and_svg import DRAFT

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
