"""真实发布写界下的十章初稿与本地结构校验。"""
import json
import subprocess
import tempfile
import unittest
from pathlib import Path

from test_knowledge_task import consumer, native
import end_target

CLI = "doc/extensions/devops/base/skills/story/scripts/core/story-cli.mjs"
DRAFT = """# 余额刷新
## 1. 背景
用户返回首页时能看到最新余额。
## 2. 术语
余额为账户的可用金额。
## 3. 范围
仅显示本人账户。
## 4. 业务方案
首页向账户服务查询，服务返回后显示。
## 5. 业务流程
~~~mermaid
flowchart LR
 A[返回首页] --> B[刷新余额]
~~~
## 6. 功能说明
返回首页立即请求，刷新中保留旧值。
## 7. 异常与恢复
请求失败时提示并允许重试。
## 8. 验收
|编号|通过条件|
|---|---|
|AC-001|返回首页后显示最新余额|
## 9. 交付与上线
### 交付物
|交付物|给谁|用途|
|---|---|---|
|首页|账户用户|查看余额|
## 10. 附录
余额来自账户服务。
"""


def invoke(root, *args, ok=True):
    proc = subprocess.run(["node",CLI,*args,"--json"],cwd=root,capture_output=True,text=True,encoding="utf8")
    if (proc.returncode == 0) != ok:
        raise AssertionError(proc.stdout+proc.stderr)
    return json.loads(proc.stdout)


class StoryDraft(unittest.TestCase):
    def test_readonly_structure_and_local_observer(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            consumer(root)
            story = root/"doc/features/F1/AR/story.md"
            story.parent.mkdir(parents=True)
            guard = native(root, """
              const binding = bundle.bindings.find(b=>b.enabled && b.id==='story-archive-action');
              const author = bundle.bindings.find(b=>b.enabled && b.id==='story-write-knowledge');
              const guard = utils('design-publication').publicationWriteGuard({projectRoot},args[0],[author.absPath]);
              console.log(JSON.stringify({domains:guard.resolution.domains,document:binding.document}));
            """,str(story))
            self.assertEqual(["doc/features/F1/AR/story.md"],[d["path"] for d in guard["domains"]])
            self.assertEqual("AR/story.md",guard["document"])
            for source, problem in [(DRAFT,""),(DRAFT.replace("## 2. 术语","### 术语"),"章"),
                                    (DRAFT+"![缺图](absent.png)","absent.png"),
                                    (DRAFT.replace("AC-001","AC-002"),"AC-001")]:
                story.write_text(source,encoding="utf8")
                original = story.read_bytes()
                report = invoke(root,"check","--feature","F1","--acceptance",'["AC-001"]',ok=not problem)
                self.assertEqual(not problem,report["structure_ok"])
                self.assertFalse(report["review_verified"])
                self.assertEqual("decide_story_uncalled",report["decide_story"])
                self.assertIn(problem,str(report["problems"]))
                self.assertEqual(original,story.read_bytes())
                self.assertEqual([story],list(story.parent.rglob("*")))
            story.write_text(DRAFT,encoding="utf8")
            facts = end_target.observe(root,"doc/features","F1",{"kind":"story","delivery":"local"},case=None,story_build=CLI)
            self.assertTrue(facts["reached"],facts)
            self.assertFalse(facts["delivery"]["review_verified"])
            story.write_text("  ",encoding="utf8")
            self.assertFalse(end_target.story_delivery(root,"doc/features","F1",CLI)["ok"])
