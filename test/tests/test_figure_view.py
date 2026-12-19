"""内嵌图解析、受权同图切换、读回与原件保全。"""
import json
import tempfile
import unittest
from pathlib import Path

from test_knowledge_task import consumer, native
from test_s03_story_and_svg import DRAFT, invoke


def svg(extra=""):
    return f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 400 200"><text x="10" y="20">提交</text>{extra}</svg>\n'


class ExistingFigures(unittest.TestCase):
    def test_inline_and_authorized_view(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            consumer(root)
            ar = root/"doc/features/VIEW/AR"
            ar.mkdir(parents=True)
            file = ar/"story.md"
            file.write_text(DRAFT,encoding="utf8")
            def view(mode,ok=True):
                return invoke(root,"view","--feature","VIEW","--mode",mode,ok=ok)
            result = native(root, """
              const url = require('node:url').pathToFileURL(path.join(projectRoot,
                  'doc/extensions/devops/base/skills/story/scripts/core/figures.mjs'));
              import(url).then(api=>console.log(JSON.stringify(api.formalFigures(read('doc/features/VIEW/AR/story.md')))));
            """)
            self.assertEqual(1,len(result))
            self.assertIn("返回首页",result[0]["source"])
            view("status")
            self.assertEqual([file],list(ar.rglob("*")))
            view("prepare")
            mirror, = (ar/"story-src/figures").glob("*.mmd")
            picture = ar/"figures"/(mirror.stem + ".svg")
            picture.parent.mkdir()
            picture.write_text(svg(),encoding="utf8")
            view("svg")
            self.assertIn(picture.name,file.read_text(encoding="utf8"))
            before=file.read_bytes()
            self.assertTrue(invoke(root,"check","--feature","VIEW")["structure_ok"])
            self.assertEqual(before,file.read_bytes())
            view("mermaid")
            self.assertIn("返回首页",file.read_text(encoding="utf8"))
            self.assertFalse(list(ar.rglob("*.cmd")))
            picture.write_text(svg('<image href="missing.png"/>'),encoding="utf8")
            self.assertTrue(view("svg")["kept"])
            self.assertIn("返回首页",file.read_text(encoding="utf8"))
