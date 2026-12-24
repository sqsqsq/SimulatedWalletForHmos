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
        """8.2：story-policy 按真实成文意图（含可免但明确要稿）绑定清单及全部启用三类知识，零启用仍绑清单，损坏回 waiting。"""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            link_framework(root)
            shutil.copytree(installed_package() / "doc/extensions", root / "doc/extensions")
            git_init_excluding_framework(root)
            policy_url = (root / "doc/extensions/devops/base/hooks/blueprint/story-policy.mjs").resolve().as_uri()
            probe = (
                "const [url, projectRoot, subjectId, scale, intentPub] = process.argv.slice(1);\n"
                "const { default: evalPolicy } = await import(url);\n"
                "const res = await evalPolicy({ project_root: projectRoot, subject_id: subjectId, scale, intent: { publication: intentPub } });\n"
                "process.stdout.write(JSON.stringify(res));\n"
            )
            def eval_policy(subject_id="AR90001", scale="medium", intent_pub="unspecified"):
                proc = subprocess.run(
                    ["node", "--input-type=module", "-e", probe, policy_url, str(root), subject_id, scale, intent_pub],
                    cwd=root, capture_output=True, text=True, encoding="utf8", check=True,
                )
                return json.loads(proc.stdout)

            # 1) 无知识清单的合法项目：正常通过，仅返回基础 2 条 rule_refs，不凭空失败
            res0 = eval_policy()
            self.assertEqual("success", res0["status"], res0)
            self.assertTrue(res0["required"])
            self.assertEqual([
                "base/skills/story/contracts/story-chapters.json#publication",
                "base/skills/story/reference/svg.md",
            ], res0["rule_refs"])

            # 2) 零启用清单也交 knowledge/manifest.yaml（以便后续启用某项时触发换版）
            know = root / "doc/extensions/devops/knowledge"
            (know / "constraints").mkdir(parents=True, exist_ok=True)
            (know / "facts").mkdir(parents=True, exist_ok=True)
            (know / "patterns").mkdir(parents=True, exist_ok=True)
            (know / "manifest.yaml").write_text("entries: []\n", encoding="utf8")
            res_zero = eval_policy("ISSUE-1", "small", "local")
            self.assertEqual("success", res_zero["status"], res_zero)
            self.assertFalse(res_zero["required"])
            self.assertTrue(res_zero["review_required"])
            self.assertIn("knowledge/manifest.yaml", res_zero["rule_refs"])

            # 真免稿（非必交 + unspecified / none）：不带入项目知识清单
            res_exempt = eval_policy("ISSUE-1", "small", "unspecified")
            self.assertEqual("success", res_exempt["status"], res_exempt)
            self.assertFalse(res_exempt["required"])
            self.assertFalse(res_exempt["review_required"])
            self.assertNotIn("knowledge/manifest.yaml", res_exempt["rule_refs"])
            res_none = eval_policy("ISSUE-1", "small", "none")
            self.assertEqual("success", res_none["status"], res_none)
            self.assertNotIn("knowledge/manifest.yaml", res_none["rule_refs"])

            # 3) 配置启用 constraints / facts / patterns 与停用项：
            #    实际要稿（必交或明确 local/archive）稳定排序带入清单与全部启用三类知识，停用项不带入
            sec_file = know / "constraints" / "sec.md"
            sec_file.write_text(
                "---\nname: sec\nkind: constraints\nform: entries\napplies_when: 对外展示敏感字段\n---\n"
                "| 编号 | 约束 | 强制力 | 命中条件 | 处置 | 验证 |\n|---|---|---|---|---|---|\n"
                "| SC-01 | 脱敏展示 | 红线 | 展示账号 | 掩码处理 | 模型：核对脱敏；例外：仅限脱敏后尾号 |\n",
                encoding="utf8",
            )
            off_file = know / "constraints" / "off.md"
            off_file.write_text(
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
            pat_file = know / "patterns" / "sync.md"
            pat_file.write_text(
                "---\nname: sync\nkind: patterns\nform: halves\napplies_when: 异步回查\nroles: [client, server]\n---\n"
                "# 上篇 · 场景\n## 入口\n说明。\n# 下篇 · 落实\n## 实现\n落点。\n",
                encoding="utf8",
            )
            (know / "manifest.yaml").write_text(
                "entries:\n"
                "  - path: patterns/sync.md\n    enabled: true\n"
                "  - path: constraints/sec.md\n    enabled: true\n"
                "  - path: constraints/off.md\n    enabled: false\n"
                "  - path: facts/api.md\n    enabled: true\n",
                encoding="utf8",
            )
            res1 = eval_policy("AR90001", "medium", "unspecified")
            self.assertEqual("success", res1["status"], res1)
            expected_refs = [
                "base/skills/story/contracts/story-chapters.json#publication",
                "base/skills/story/reference/svg.md",
                "knowledge/manifest.yaml",
                "knowledge/constraints/sec.md",
                "knowledge/facts/api.md",
                "knowledge/patterns/sync.md",
            ]
            self.assertEqual(expected_refs, res1["rule_refs"])
            self.assertNotIn("knowledge/constraints/off.md", res1["rule_refs"])

            # 非必交但明确 local / archive 走同一规则引用路径
            res_local = eval_policy("ISSUE-1", "small", "local")
            res_archive = eval_policy("ISSUE-1", "trivial", "archive")
            self.assertEqual(expected_refs, res_local["rule_refs"])
            self.assertEqual(expected_refs, res_archive["rule_refs"])

            # 4) 经候选 Framework 实际解析路径与摘要：改启用 facts/patterns/constraints 均使摘要失效，改停用项不影响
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
                def digest_refs(refs):
                    return json.loads(subprocess.run(
                        ["node", "-e", digest_probe, str(root), json.dumps(refs)],
                        cwd=root, capture_output=True, text=True, encoding="utf8", check=True,
                    ).stdout)
                d_before = digest_refs(res1["rule_refs"])
                sec_entry = next(x for x in d_before if x["path"].endswith("knowledge/constraints/sec.md"))
                fact_entry = next(x for x in d_before if x["path"].endswith("knowledge/facts/api.md"))
                self.assertTrue(sec_entry["hasException"], d_before)
                # 改停用项：rule_refs 摘要不变
                off_file.write_text(off_file.read_text(encoding="utf8") + "\n补充停用。\n", encoding="utf8")
                self.assertEqual(d_before, digest_refs(res1["rule_refs"]))
                # 改启用 facts：摘要变化
                facts_file.write_text(facts_file.read_text(encoding="utf8") + "\n补充事实。\n", encoding="utf8")
                d_after_fact = digest_refs(res1["rule_refs"])
                self.assertNotEqual(fact_entry["sha256"], next(x for x in d_after_fact if x["path"].endswith("knowledge/facts/api.md"))["sha256"])
                # 改启用 constraints：摘要变化
                sec_file.write_text(sec_file.read_text(encoding="utf8").replace("仅限脱敏后尾号", "禁止任何明文展示"), encoding="utf8")
                d_after_rule = digest_refs(res1["rule_refs"])
                self.assertNotEqual(sec_entry["sha256"], next(x for x in d_after_rule if x["path"].endswith("knowledge/constraints/sec.md"))["sha256"])

            # 5) 启用项损坏或清单解析错误：必须返回 waiting 并给出位置，不能当空清单放行
            pat_file.write_text("---\nkind: broken\n---\n", encoding="utf8")
            res_broken_entry = eval_policy("ISSUE-1", "small", "local")
            self.assertEqual("waiting", res_broken_entry["status"], res_broken_entry)
            self.assertEqual("policy_reference_unreadable", res_broken_entry["reason"])
            self.assertIn("patterns/sync.md", res_broken_entry["unlock_condition"])

            (know / "manifest.yaml").write_text("entries:\n  - path: ../escape.md\n    enabled: true\n", encoding="utf8")
            res_broken_manifest = eval_policy("AR90001", "medium", "unspecified")
            self.assertEqual("waiting", res_broken_manifest["status"], res_broken_manifest)
            self.assertEqual("policy_reference_unreadable", res_broken_manifest["reason"])
            self.assertIn("manifest.yaml", res_broken_manifest["unlock_condition"])

    def test_s24_starter_limit_three_controls_and_d9_clean_tree(self):
        """S24：空仓起草四项需收敛（halves 不按标题硬切）、无游标但已有存量人改不误拦、已有游标升级不误拦；交付树零 D9 违规与零 .pyc。"""
        four_rules = (
            "---\nname: four-rules\nkind: constraints\nform: entries\napplies_when: 测试首装上限\n---\n\n"
            "# 规约\n\n## 条目\n\n"
            "| 编号 | 约束 | 强制力 | 命中条件 | 处置 | 验证 |\n|---|---|---|---|---|---|\n"
            "| TR-01 | 规则一 | 红线 | 条件一 | 动作一 | 模型：核一 |\n"
            "| TR-02 | 规则二 | 基线 | 条件二 | 动作二 | 模型：核二 |\n"
            "| TR-03 | 规则三 | 基线 | 条件三 | 动作三 | 模型：核三 |\n"
            "| TR-04 | 规则四 | 建议 | 条件四 | 动作四 | 模型：核四 |\n"
        )
        four_facets = (
            "---\nname: four-facets\nkind: facts\nform: facets\napplies_when: 测试分面上限\n---\n\n"
            "# 事实\n\n## 1. 面一\n内容\n## 2. 面二\n内容\n## 3. 面三\n内容\n## 4. 面四\n内容\n"
        )
        rich_halves = (
            "---\nname: rich-pattern\nkind: patterns\nform: halves\nroles: [A, B]\napplies_when: 编排\n---\n\n"
            "# 上篇 · 选型\n## 1. 问题\n正文\n## 2. 不该用\n正文\n"
            "# 下篇 · 落地\n## 3. 角色\n正文\n## 4. 骨架\n正文\n## 5. 约定\n正文\n## 6. 反模式\n正文\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo"
            root.mkdir()
            link_framework(root)
            shutil.copytree(installed_package() / "doc/extensions", root / "doc/extensions")
            (root / "framework.config.json").write_text(json.dumps({
                "schema_version": "2.0", "project_name": "S24Starter", "profile": "hmos-app", "workflow": "full",
                "materialized_adapters": ["deepseek-harness"],
                "paths": {"extension_dir": "doc/extensions", "features_dir": "doc/features"},
            }), encoding="utf8")
            git_init_excluding_framework(root)
            subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=root, check=True, capture_output=True)
            subprocess.run(["git", "config", "user.name", "Test"], cwd=root, check=True, capture_output=True)
            subprocess.run(["git", "add", "framework.config.json"], cwd=root, check=True, capture_output=True)
            subprocess.run(["git", "commit", "-m", "empty knowledge baseline"], cwd=root, check=True, capture_output=True)
            # 先以空知识目录建基线 HEAD
            folder = root / KNOWLEDGE
            folder.mkdir(parents=True, exist_ok=True)
            manifest = folder / "manifest.yaml"
            scan = root / "doc/extensions/devops/base/skills/story-adaptation/scripts/adapt-scan.mjs"

            def run_status():
                p = subprocess.run(["node", str(scan), "--status", "--target", str(root)], cwd=root, capture_output=True, text=True, encoding="utf8")
                self.assertTrue(p.stdout.strip(), p.stderr)
                return json.loads(p.stdout)

            # 对照 1：空仓基线新起草四项 -> 仅 constraints(4) 与 facts×facets(4) 被报告，patterns×halves（6 个 H2）不误切
            (folder / "four-rules.md").write_text(four_rules, encoding="utf8")
            (folder / "four-facets.md").write_text(four_facets, encoding="utf8")
            (folder / "rich-pattern.md").write_text(rich_halves, encoding="utf8")
            manifest.write_text(
                "entries:\n"
                "  - {path: four-rules.md, enabled: true}\n"
                "  - {path: four-facets.md, enabled: true}\n"
                "  - {path: rich-pattern.md, enabled: true}\n",
                encoding="utf8",
            )
            st1 = run_status()
            sl1 = st1["knowledge"]["starter_limit"]
            self.assertTrue(sl1["applies"], sl1)
            self.assertEqual("empty_git_baseline", sl1["basis"])
            exceeded_files = {x["file"] for x in sl1["exceeded"]}
            self.assertEqual({"devops/knowledge/four-rules.md", "devops/knowledge/four-facets.md"}, exceeded_files)
            self.assertNotIn("devops/knowledge/rich-pattern.md", exceeded_files, "halves 不按章节/标题数硬切")
            self.assertTrue(any("首装起步收敛" in a for a in st1["next_actions"]), st1["next_actions"])

            # 对照 2：无 adapted_for 游标但知识已在基线中存在（模拟无游标成熟仓/人改）-> 不适用起步上限，零误报
            subprocess.run(["git", "add", "doc/extensions/devops/knowledge"], cwd=root, check=True, capture_output=True)
            subprocess.run(["git", "commit", "-m", "existing human knowledge without cursor"], cwd=root, check=True, capture_output=True)
            st2 = run_status()
            sl2 = st2["knowledge"]["starter_limit"]
            self.assertFalse(sl2["applies"], sl2)
            self.assertEqual("preexisting_knowledge_in_baseline", sl2["basis"])
            self.assertEqual([], sl2["exceeded"])

            # 对照 3：已有游标 adapted_for 的升级 -> 不适用起步上限，零误报
            manifest.write_text(
                'adapted_for: "2.0.10-rc.10"\n'
                "entries:\n"
                "  - {path: four-rules.md, enabled: true}\n"
                "  - {path: four-facets.md, enabled: true}\n"
                "  - {path: rich-pattern.md, enabled: true}\n",
                encoding="utf8",
            )
            st3 = run_status()
            sl3 = st3["knowledge"]["starter_limit"]
            self.assertFalse(sl3["applies"], sl3)
            self.assertEqual("already_adapted", sl3["basis"])
            self.assertEqual([], sl3["exceeded"])

            # D9 交付树洁净核查：按实际发布集合与新装产物核零 .pyc，并核零退役专名/历史比较/死参数/私有检视直载
            from ext_workspace import DEV_EXT, DEV_SOURCE
            import publish_to_demo
            release_files = publish_to_demo.enumerate_source(DEV_SOURCE / "devops")
            self.assertEqual([], [r for r in release_files if r.endswith((".pyc", ".pyo"))], "实际发布文件集不得携带 .pyc")
            self.assertEqual([], list((root / "doc" / "extensions" / "devops").rglob("*.pyc")), "原生安装产物不得携带 .pyc")
            forbidden_tokens = (
                "RETIRED_COMMANDS", "RETIRED_FLAGS", "OLD_MSG", "OLD_CONTRACT",
                "allowHistorical", "USAGE_LOCK_WAIT_MS", "extension-inspect.ts",
                "inspectInstanceExtensions", "需上游提供带身份",
                "story-reading", "story-flow.json", "legacy_2x_flow_unsupported",
                "原版本收口", "属于旧运行", "不补造已退阶段文件",
            )
            for rel in release_files:
                p = DEV_EXT / rel
                if not p.is_file() or p.suffix.lower() not in (".mjs", ".js", ".py", ".md", ".yaml", ".json"):
                    continue
                txt = p.read_text(encoding="utf8")
                for tok in forbidden_tokens:
                    self.assertNotIn(tok, txt, f"交付树 {rel} 仍含 D9 禁用痕迹：{tok}")
