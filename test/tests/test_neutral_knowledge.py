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

            # R17 修订：普通职责表即使正文提及在册知识名称也不误拦；只有明确以阶段列映射在册知识的路由矩阵才拦
            good_md.write_text(
                "---\nname: ui-hooks\nkind: facts\nform: facets\napplies_when: 页面状态钩子与提交流程\n---\n"
                "## hooks\n调用 `src/hooks/useSelection.ts` 保持多选状态。\n\n"
                "| 主题 | plan | coding | review | testing |\n|---|---|---|---|---|\n"
                "| 多选说明 | 参考 ui-hooks 记录范围 | 落实页面状态 | 核对回退逻辑 | 校验边界值 |\n",
                encoding="utf8",
            )
            ok_prose = check()
            self.assertEqual("PASS", ok_prose["status"], ok_prose)

            # 真正的路由矩阵：主体列是在册知识路径/名称，阶段列含显式路由加载标记 -> 必须拦截
            good_md.write_text(
                "---\nname: ui-hooks\nkind: facts\nform: facets\napplies_when: 页面状态钩子与提交流程\n---\n"
                "## hooks\n| 知识文件 | spec | plan | coding | review | testing |\n|---|---|---|---|---|---|\n"
                "| `project-ui-hooks.md` | 必读 | 必读 | 核对 | 核对 | - |\n",
                encoding="utf8",
            )
            bad_matrix = check()
            self.assertEqual("FAIL", bad_matrix["status"], bad_matrix)
            self.assertTrue(any("路由矩阵" in p for p in bad_matrix["problems"]), bad_matrix)

            # 对照：引用真实存在的插件机制路径仍被拦截
            good_md.write_text(
                "---\nname: ui-hooks\nkind: facts\nform: facets\napplies_when: 页面状态钩子与提交流程\n---\n"
                "## hooks\n参见 `base/hooks/blueprint/author.md`。\n",
                encoding="utf8",
            )
            bad = check()
            self.assertEqual("FAIL", bad["status"], bad)

    def test_7_4_story_policy_rule_refs_four_arrival_points(self):
        """7.4：story-policy 复用真实知识清单与启用规约进入 rule_refs，核四个到达点与无知识项目兼容。"""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            link_framework(root)
            shutil.copytree(installed_package() / "doc/extensions", root / "doc/extensions")
            git_init_excluding_framework(root)
            policy_url = (root / "doc/extensions/devops/base/hooks/blueprint/story-policy.mjs").resolve().as_uri()
            probe = (
                "const [url, projectRoot] = process.argv.slice(1);\n"
                "const { default: evalPolicy } = await import(url);\n"
                "const res = await evalPolicy({ project_root: projectRoot, subject_id: 'AR90001', scale: 'medium', intent: { publication: 'unspecified' } });\n"
                "process.stdout.write(JSON.stringify(res));\n"
            )

            # 1) 无知识清单的合法项目：正常通过，仅返回基础 2 条 rule_refs，不凭空失败
            r0 = subprocess.run(["node", "--input-type=module", "-e", probe, policy_url, str(root)],
                                cwd=root, capture_output=True, text=True, encoding="utf8", check=True)
            res0 = json.loads(r0.stdout)
            self.assertEqual("success", res0["status"], res0)
            self.assertTrue(res0["required"])
            self.assertEqual([
                "base/skills/story/contracts/story-chapters.json#publication",
                "base/skills/story/reference/svg.md",
            ], res0["rule_refs"])

            # 2) 配置启用规约（constraints）、启用事实（facts）与停用规约（disabled）：
            #    只带入清单与启用规约；非规约与停用项不变成硬规则
            know = root / "doc/extensions/devops/knowledge"
            (know / "constraints").mkdir(parents=True, exist_ok=True)
            (know / "facts").mkdir(parents=True, exist_ok=True)
            sec_file = know / "constraints" / "sec.md"
            sec_file.write_text(
                "---\nname: sec\nkind: constraints\nform: entries\napplies_when: 对外展示敏感字段\n---\n"
                "| 编号 | 约束 | 强制力 | 命中条件 | 处置 | 验证 |\n|---|---|---|---|---|---|\n"
                "| SC-01 | 脱敏展示 | 红线 | 展示账号 | 掩码处理 | 模型：核对脱敏；例外：仅限脱敏后尾号 |\n",
                encoding="utf8",
            )
            (know / "constraints" / "off.md").write_text(
                "---\nname: off\nkind: constraints\nform: entries\napplies_when: 停用\n---\n"
                "| 编号 | 约束 | 强制力 | 命中条件 | 处置 | 验证 |\n|---|---|---|---|---|---|\n"
                "| OF-01 | 停用项 | 建议 | 无 | 无 | 人工：核对 |\n",
                encoding="utf8",
            )
            facts_file = know / "facts" / "api.md"
            facts_file.write_text(
                "---\nname: api\nkind: facts\nform: facets\napplies_when: 查模块接口\n---\n## 入口\n仅事实。\n",
                encoding="utf8",
            )
            (know / "manifest.yaml").write_text(
                "entries:\n"
                "  - path: constraints/sec.md\n    enabled: true\n"
                "  - path: constraints/off.md\n    enabled: false\n"
                "  - path: facts/api.md\n    enabled: true\n",
                encoding="utf8",
            )
            r1 = subprocess.run(["node", "--input-type=module", "-e", probe, policy_url, str(root)],
                                cwd=root, capture_output=True, text=True, encoding="utf8", check=True)
            res1 = json.loads(r1.stdout)
            self.assertEqual("success", res1["status"], res1)
            self.assertIn("knowledge/manifest.yaml", res1["rule_refs"])
            self.assertIn("knowledge/constraints/sec.md", res1["rule_refs"])
            self.assertNotIn("knowledge/constraints/off.md", res1["rule_refs"])
            self.assertNotIn("knowledge/facts/api.md", res1["rule_refs"])

            # 3) 经候选 Framework 实际解析路径与摘要：受限角色可直接读到规则和末尾例外，单改启用规约即让原规则摘要失效，改非规约不影响
            fw_harness = root / "framework" / "harness"
            if (fw_harness / "node_modules" / "ts-node").is_dir():
                digest_probe = (
                    "const fs = require('fs'); const path = require('path'); const crypto = require('crypto');\n"
                    "const [root, refsJson] = process.argv.slice(1);\n"
                    "const refs = JSON.parse(refsJson);\n"
                    "const bindingRoot = path.join(root, 'doc/extensions/devops');\n"
                    "const resolved = refs.map(ref => {\n"
                    "  const file = ref.split('#', 1)[0];\n"
                    "  const abs = path.resolve(bindingRoot, file);\n"
                    "  const rel = path.relative(root, abs).replace(/\\\\/g, '/');\n"
                    "  const buf = fs.readFileSync(abs);\n"
                    "  return { path: rel, sha256: crypto.createHash('sha256').update(buf).digest('hex'), hasException: buf.toString('utf8').includes('例外：仅限脱敏后尾号') };\n"
                    "});\n"
                    "process.stdout.write(JSON.stringify(resolved));\n"
                )
                d_before = json.loads(subprocess.run(
                    ["node", "-e", digest_probe, str(root), json.dumps(res1["rule_refs"])],
                    cwd=root, capture_output=True, text=True, encoding="utf8", check=True,
                ).stdout)
                sec_entry = next(x for x in d_before if x["path"].endswith("knowledge/constraints/sec.md"))
                self.assertTrue(sec_entry["hasException"], d_before)
                # 改不适用 facts：rule_refs 摘要不变
                facts_file.write_text(facts_file.read_text(encoding="utf8") + "\n补充事实。\n", encoding="utf8")
                d_after_fact = json.loads(subprocess.run(
                    ["node", "-e", digest_probe, str(root), json.dumps(res1["rule_refs"])],
                    cwd=root, capture_output=True, text=True, encoding="utf8", check=True,
                ).stdout)
                self.assertEqual(d_before, d_after_fact)
                # 改启用规约条件：摘要立即变化（宿主 publicationDecisionInput / publicationDraftBasis 判旧判词失效）
                sec_file.write_text(sec_file.read_text(encoding="utf8").replace("仅限脱敏后尾号", "禁止任何明文展示"), encoding="utf8")
                d_after_rule = json.loads(subprocess.run(
                    ["node", "-e", digest_probe, str(root), json.dumps(res1["rule_refs"])],
                    cwd=root, capture_output=True, text=True, encoding="utf8", check=True,
                ).stdout)
                sec_after = next(x for x in d_after_rule if x["path"].endswith("knowledge/constraints/sec.md"))
                self.assertNotEqual(sec_entry["sha256"], sec_after["sha256"])
