"""启用路径按目标仓声明，直接访问与脚本访问读到同一原件。"""
import json
import re
import shutil
from ext_workspace import PROJECT_KNOWLEDGE,placed_package,link_framework,git_init_excluding_framework
import subprocess
import tempfile
import unittest
from pathlib import Path

import yaml
from test_knowledge_task import ENTERPRISE, KNOWLEDGE, by_source, catalog, consumer, listing, write_catalog


class ActiveKnowledge(unittest.TestCase):
    def test_disabled_and_lost_items_leave_the_rest(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            consumer(root)
            rows = catalog(root,KNOWLEDGE)
            off,missing,*rest = rows
            off["enabled"] = False
            (root/KNOWLEDGE/off["path"]).unlink()
            write_catalog(root,KNOWLEDGE,rows)
            before = {p:p.read_bytes() for p in (root/KNOWLEDGE).rglob("*") if p.is_file()}
            data = listing(root)
            self.assertEqual("ok",by_source(data,"project")["state"])
            self.assertEqual([f"project:{off['path']}"],[i["id"] for i in data["disabled"]])
            self.assertEqual([f"project:{i['path']}" for i in rows[1:]],[i["id"] for i in data["enabled"] if i["source"]=="project"])
            self.assertEqual(before,{p:p.read_bytes() for p in (root/KNOWLEDGE).rglob("*") if p.is_file()})

            (root/KNOWLEDGE/missing["path"]).unlink()
            result = listing(root)
            self.assertEqual("partial",by_source(result,"project")["state"])
            self.assertEqual(data["disabled"],result["disabled"])
            self.assertEqual([(KNOWLEDGE/missing["path"]).as_posix()],[i["path"] for i in by_source(result,"project")["issues"]])
            self.assertEqual([i for i in data["enabled"] if i["id"]!=f"project:{missing['path']}"],result["enabled"])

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
                item = listing(root)["enabled"][-1]
                self.assertEqual((f"project:{target}","对外展示标识时"),(item["id"],item["applies_when"]))
                self.assertEqual(header+"".join(body),(root/item["path"]).read_text(encoding="utf8"))

    def test_first_author_can_repair_and_load_the_installed_examples(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            link_framework(root)
            shutil.copytree(placed_package()/"doc/extensions",root/"doc/extensions")
            git_init_excluding_framework(root)
            folder=root/KNOWLEDGE
            self.assertFalse(folder.exists())
            folder.mkdir(exist_ok=True)
            manifest=folder/"manifest.yaml"
            adapt=folder.parent/"base/skills/story-adaptation"
            def status():
                proc=subprocess.run(["node",str(adapt/"scripts/adapt-scan.mjs"),"--status"],
                                    cwd=root,capture_output=True)
                self.assertTrue(proc.stdout,proc.stderr)
                doc=json.loads(proc.stdout)
                return {**doc["knowledge"],"next":doc["next_actions"]}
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
            self.assertEqual("ok",by_source(listing(root),"project")["state"])
            bad=status()
            self.assertEqual("FAIL",bad["status"])
            message="\n".join(bad["problems"])
            for value in ("N1","必须","读回队列","上篇","下篇","roles"):
                self.assertIn(value,message)
            guide=adapt/"reference/knowledge-adaptation.md"
            self.assertTrue(any(guide.relative_to(adapt).as_posix() in step for step in bad["next"]),bad["next"])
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
            self.assertEqual({"facts":2,"constraints":1,"patterns":1},fixed["counts"])
            self.assertEqual([f"project:{row['path']}" for row in rows],[row["id"] for row in listing(root)["enabled"] if row["source"]=="project"])

    def test_only_pointers_into_the_plugin_itself_are_refused(self):
        """按表头猜「阶段路由」的规则已退出，交独审判断；正文指向插件机制目录仍报错，工程里同名目录不误伤。"""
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

            # 普通职责表提到在册知识名称，不误拦
            good_md.write_text(
                "---\nname: ui-hooks\nkind: facts\nform: facets\napplies_when: 页面状态钩子与提交流程\n---\n"
                "## hooks\n调用 `src/hooks/useSelection.ts` 保持多选状态。\n\n"
                "| 主题 | plan | coding | review | testing |\n|---|---|---|---|---|\n"
                "| 多选说明 | 参考 ui-hooks 记录范围 | 落实页面状态 | 核对回退逻辑 | 校验边界值 |\n",
                encoding="utf8",
            )
            ok_prose = check()
            self.assertEqual("PASS", ok_prose["status"], ok_prose)

            # 引用企业条目是合法写法：项目只写怎样落实，不抄条文
            good_md.write_text(
                "---\nname: ui-hooks\nkind: facts\nform: facets\napplies_when: 页面状态钩子与提交流程\n---\n"
                "## hooks\n落实企业 `constraints/security-privacy.md` 的 SEC-01：展示值由 `base/mask.ts` 生成。\n",
                encoding="utf8",
            )
            ok_ref = check()
            self.assertEqual("PASS", ok_ref["status"], ok_ref)

            # 对照：引用真实存在的插件机制路径仍被拦截
            good_md.write_text(
                "---\nname: ui-hooks\nkind: facts\nform: facets\napplies_when: 页面状态钩子与提交流程\n---\n"
                "## hooks\n参见 `<ext>/devops/base/hooks/blueprint/author.md`。\n",
                encoding="utf8",
            )
            bad = check()
            self.assertEqual("FAIL", bad["status"], bad)

    def test_policy_lists_both_catalogs_and_every_enabled_source(self):
        """要交稿时，政策原件、两处清单和全部已启用原件都是出处；坏一件只少列一件；免写时不带知识。"""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            link_framework(root)
            shutil.copytree(placed_package() / "doc/extensions", root / "doc/extensions")
            git_init_excluding_framework(root)
            plugin = root / "doc/extensions/devops"
            know = root / KNOWLEDGE
            probe = ("const [url, payload] = process.argv.slice(1); const { default: evaluate } = await import(url);"
                     "process.stdout.write(JSON.stringify(await evaluate(JSON.parse(payload))));")

            def policy(subject="AR90001", scale="medium", publication="unspecified", **extra):
                payload = {"project_root": str(root), "subject_id": subject, "scale": scale,
                           "intent": {"publication": publication}, **extra}
                proc = subprocess.run(["node", "--input-type=module", "-e", probe,
                                       (plugin / "adapters/hooks/story-policy.mjs").as_uri(), json.dumps(payload)],
                                      cwd=root, capture_output=True, text=True, encoding="utf8")
                self.assertEqual("", proc.stderr)
                return json.loads(proc.stdout)

            own = ["adapters/hooks/story-policy.json", "base/skills/story/reference/svg.md"]
            company = ["adapters/knowledge/manifest.yaml"]
            company_files = sorted(f"adapters/knowledge/{r['path']}" for r in catalog(root, ENTERPRISE) if r["enabled"])

            # 1) 没建过项目知识：正常得出结论，只列企业一处
            first = policy()
            self.assertEqual(("success", True, True), (first["status"], first["required"], first["review_required"]), first)
            self.assertEqual([*own, *company, *company_files], first["rule_refs"])

            # 2) 可免写：不带任何知识；用户仍要稿时照样列全
            for publication in ("unspecified", "none"):
                exempt = policy("ISSUE-1", "small", publication)
                self.assertEqual((False, False, own), (exempt["required"], exempt["review_required"], exempt["rule_refs"]))
            wanted = policy("ISSUE-1", "small", "local")
            self.assertEqual((False, True, first["rule_refs"]), (wanted["required"], wanted["review_required"], wanted["rule_refs"]))

            # 3) 项目清单零启用也列清单，之后启用某项才能让旧判断失效
            know.mkdir()
            write_catalog(root, KNOWLEDGE, [])
            self.assertEqual([*own, *company, "knowledge/manifest.yaml", *company_files], policy()["rule_refs"])

            # 4) 三类启用项都列，停用项不列
            shutil.copytree(PROJECT_KNOWLEDGE, know, dirs_exist_ok=True)
            rows = catalog(root, KNOWLEDGE)
            rows[0]["enabled"] = False
            write_catalog(root, KNOWLEDGE, rows)
            both = policy()
            files = sorted([*company_files, *(f"knowledge/{r['path']}" for r in rows[1:])])
            self.assertEqual([*own, *company, "knowledge/manifest.yaml", *files], both["rule_refs"])
            self.assertTrue(all((plugin / ref).is_file() for ref in both["rule_refs"]))
            self.assertEqual(both["rule_refs"], policy("ISSUE-1", "trivial", "archive")["rule_refs"])

            # 5) 坏一件只少列一件，并在理由里点名，不拦住整张单
            broken = f"knowledge/{rows[1]['path']}"
            (plugin / broken).write_text("---\nkind: broken\n---\n", encoding="utf8")
            partial = policy()
            self.assertEqual("success", partial["status"])
            self.assertEqual([ref for ref in both["rule_refs"] if ref != broken], partial["rule_refs"])
            self.assertIn(rows[1]["path"], partial["reason"])
            write_catalog(root, KNOWLEDGE, [{"path": "../escape.md", "enabled": True}])
            self.assertIn("escape.md", policy()["reason"])

            # 6) 本地来源能得结论；判断不了归属就等，不当本地单
            local = policy("AR90001", "small", source={"locator": "local:inbox/note"})
            self.assertEqual(("success", True), (local["status"], local["required"]), "收件号本身仍是企业系统单")
            self.assertEqual(("success", False), tuple(policy("note", "small", source={"locator": "local:inbox/note"})[k] for k in ("status", "required")))
            (plugin / "adapters/scripts/story.js").write_text("throw new Error('坏件');\n// identify\n", encoding="utf8")
            self.assertEqual("ticket_unidentified", policy()["reason"])


if __name__ == "__main__":
    unittest.main()
