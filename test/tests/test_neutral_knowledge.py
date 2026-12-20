"""启用路径按目标仓声明，直接访问与脚本访问读到同一原件。"""
import json
import re
import shutil
from ext_workspace import installed_package,link_framework,git_init_excluding_framework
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

    def test_same_exception_in_each_position(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            consumer(root)
            folder = root/KNOWLEDGE
            manifest = folder/"manifest.yaml"
            rows = yaml.safe_load(manifest.read_bytes())
            target = "constraints/general.md"
            rows["entries"].append({"path":target,"enabled":True})
            manifest.write_text(yaml.safe_dump(rows),encoding="utf8")
            header = "---\nname: general\nkind: constraints\nform: entries\napplies_when: 对外展示标识时\n---\n"
            exception = "短值同样不得出现在提示中。"
            background = "其余情形沿用现有展示范围。📚\n" * 1100
            for i in range(3):
                body = [background,background]
                body.insert(i,exception)
                (folder/target).write_text(header+"".join(body),encoding="utf8")
                item = query(root,"coding","unknown")["enabled"][-1]
                self.assertEqual((target,"对外展示标识时"),(item["id"],item["applies_when"]))
                self.assertEqual(header+"".join(body),(root/item["path"]).read_text(encoding="utf8"))

    def test_first_author_can_repair_and_load_the_installed_examples(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            link_framework(root)
            shutil.copytree(installed_package()/"doc/extensions",root/"doc/extensions")
            git_init_excluding_framework(root)
            folder=root/KNOWLEDGE
            self.assertFalse(list(folder.rglob("*.md")))
            folder.mkdir(exist_ok=True)
            manifest=folder/"manifest.yaml"
            adapt=folder.parent/"base/skills/story-adaptation"
            def status():
                proc=subprocess.run(["node",str(adapt/"scripts/adapt-scan.mjs"),"--status"],
                                    cwd=root,capture_output=True)
                self.assertTrue(proc.stdout,proc.stderr)
                return json.loads(proc.stdout)["knowledge"]
            manifest.write_text(
                "entries:\n  - {path: rules.md, enabled: true}\n  - {path: method.md, enabled: true}\n  - {path: pattern.md, enabled: true}\n",
                encoding="utf8",
            )
            (folder/"rules.md").write_text("""---
name: delivery
kind: constraints
form: entries
applies_when: 提交
---
|编号|约束|强制力|命中条件|处置|验证|
|---|---|---|---|---|---|
|N1|核读回|必须|发送|取回执|读回队列|
|NT-02|核读回|必须|发送|取回执|读回队列|
""",encoding="utf8")
            (folder/"method.md").write_text("---\nname: queue\nkind: facts\nform: halves\napplies_when: 通知\n---\n# 上篇\n# 下篇\n",encoding="utf8")
            (folder/"pattern.md").write_text(
                "---\nname: missing-roles\nkind: patterns\nform: halves\napplies_when: 编排\n---\n# 上篇 · 边界\n## 入口\n正文\n# 下篇 · 协作\n## 交接\n正文\n",
                encoding="utf8",
            )
            self.assertEqual("ok",query(root)["status"])
            bad=status()
            self.assertEqual("FAIL",bad["status"])
            message="\n".join(bad["problems"])
            for value in ("N1","必须","读回队列","上篇","下篇","roles"):
                self.assertIn(value,message)
            guide=adapt/"reference/knowledge-adaptation.md"
            self.assertIn(guide.relative_to(root).as_posix(),message)
            skill=(adapt/"SKILL.md").read_text(encoding="utf8")
            link=re.search(r"\]\(([^)]+knowledge-adaptation.md)#",skill)[1]
            self.assertTrue(guide.samefile(adapt/link))
            text=guide.read_text(encoding="utf8")
            doc=re.search(r"\x60{3}yaml\n(entries:\n.*?)\n\x60{3}",text,re.S)[1]
            rows=yaml.safe_load(doc)["entries"]
            examples=re.findall(r"\x60{3}markdown\n(---\n.*?)\n\x60{3}",text,re.S)
            self.assertEqual(4,len(examples))
            for row,example in zip(rows,examples,strict=True):
                target=folder/row["path"]
                target.parent.mkdir(exist_ok=True,parents=True)
                target.write_text(example+"\n",encoding="utf8")
            manifest.write_text(doc+"\n",encoding="utf8")
            # 只改人工动作的验证方也须拒绝，修复后从同一清单继续。
            rule=next(folder/r["path"] for r in rows if "kind: constraints" in (folder/r["path"]).read_text(encoding="utf8"))
            original=rule.read_text(encoding="utf8")
            rule.write_text(original.replace("人工：","模型："),encoding="utf8")
            self.assertEqual("FAIL",status()["status"])
            rule.write_text(original,encoding="utf8")
            fixed=status()
            self.assertEqual("PASS",fixed["status"],fixed)
            self.assertEqual({"facts × facets":1,"facts × halves":1,"constraints × entries":1,"patterns × halves":1},fixed["counts"])
            self.assertEqual([row["path"] for row in rows],[row["id"] for row in query(root)["enabled"]])

    def test_rework_r17_no_false_positive_on_project_hooks_or_prose_table(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            consumer(root)
            adapt = root / "doc/extensions/devops/base/skills/story-adaptation"
            scan = adapt / "scripts/adapt-scan.mjs"
            folder = root / "doc/extensions/devops/knowledge"
            folder.mkdir(parents=True, exist_ok=True)
            good_md = folder / "project-ui-hooks.md"
            good_md.write_text(
                "---\nname: ui-hooks\nkind: facts\nform: facets\napplies_when: 页面状态钩子与提交流程\n---\n"
                "## hooks\n调用 `src/hooks/useSelection.ts` 保持多选状态。\n\n"
                "| 主题 | plan | coding | review | testing |\n|---|---|---|---|---|\n| 多选 | 必须记录范围 | ✓ 实现状态 | 核对回退 | 校验边界 |\n",
                encoding="utf8",
            )
            (folder / "manifest.yaml").write_text(
                "entries:\n  - path: project-ui-hooks.md\n    enabled: true\n",
                encoding="utf8",
            )
            def check():
                out = subprocess.run(
                    ["node", str(scan), "--status", "--target", str(root)],
                    cwd=root, capture_output=True, text=True, encoding="utf8", timeout=60,
                )
                return json.loads(out.stdout)["knowledge"]

            ok = check()
            self.assertEqual("PASS", ok["status"], ok)

            # 对照：引用真实存在的插件机制路径仍被拦截
            good_md.write_text(
                good_md.read_text(encoding="utf8") + "\n参见 `base/hooks/blueprint/author.md`。\n",
                encoding="utf8",
            )
            bad = check()
            self.assertEqual("FAIL", bad["status"], bad)
