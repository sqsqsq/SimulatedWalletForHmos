"""账本的独立写者与互斥边界。"""
import hashlib
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from test_knowledge_task import consumer,native
from test_s03_story_and_svg import CLI,invoke,DRAFT


class WriteProtection(unittest.TestCase):
    def test_two_requirements_written_at_once_both_survive(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            consumer(root)
            commands=[]
            ledger=root/"doc/usage.json"
            for feature in ("A","B"):
                home=root/"doc/features"/feature
                story=home/"AR/story.md"
                story.parent.mkdir(parents=True)
                story.write_bytes(DRAFT.encode())
                args=["update","--feature",feature,"--update-id","change","--action"]
                invoke(root,*args,"inputs","--request","修订名称","--data",json.dumps(
                    {"actor":{"agent":"host","model":"example"}}))
                story.write_bytes(story.read_bytes()+feature.encode())
                data=json.dumps({"AR/story.md":{"sha256":hashlib.sha256(story.read_bytes()).hexdigest()}})
                commands.append(["node",CLI,*args,"close","--data",data])
            held=ledger.with_name("usage.json.lock.held")
            held.write_bytes(b"")
            stopped=subprocess.run(commands[0],cwd=root,env={**os.environ,"USAGE_LOCK_WAIT_MS":"100"},
                                   capture_output=True,check=True,timeout=40)
            self.assertFalse(json.loads(stopped.stdout)["usage"]["recorded"])
            self.assertFalse(ledger.exists())
            held.unlink()
            procs=[subprocess.Popen(cmd,cwd=root,stdout=subprocess.PIPE,stderr=subprocess.PIPE) for cmd in commands]
            for proc in procs:
                out,err=proc.communicate(timeout=80)
                self.assertEqual(0,proc.returncode,err)
                self.assertTrue(json.loads(out)["usage"]["recorded"],out)
            items=json.loads(ledger.read_bytes())["requirements"]
            self.assertEqual({"A","B"},{k.split("-")[0] for k in items})
            for node in items.values():
                self.assertEqual(("host","example"),(node["agent"],node["model"]))
                self.assertEqual(1,node["steps"]["story update"]["rounds"])
            self.assertFalse(held.exists())

    def test_no_authority_for_managed_or_unfinished_work(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            consumer(root)
            results=native(root,"""
              const url=require("node:url").pathToFileURL(path.join(projectRoot,
                "doc/extensions/devops/base/skills/story/scripts/core/usage.mjs"));
              import(url).then(({recordUsage})=>{
                const items=["spec","plan","review","coding","ut","testing","story","archive","restore",
                  "story update","story update","story update"].map((activity,index)=>{
                  const status=["COMPLETED","waiting","partial"][index%3];
                  try {
                    return recordUsage({root:projectRoot,feature:"REQ"},activity,
                      {feature:"REQ",status,completion_target:"verify",exit_code:0});
                  } catch (error) {return error.constructor.name;}
                });
                console.log(JSON.stringify(items));
              });
            """)
            self.assertEqual(["UsageError"]*12,results)
            self.assertFalse((root/"doc/usage.json").exists())
            self.assertFalse(list((root/"doc/features").rglob(".usage*")))

    def test_s14_usage_entry_toggle_and_independent_version_parsing(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            consumer(root)
            # 1) usage-entry 随 manifest.yaml 登记（共 13 条绑定），停用 usage-entry 不影响更新与工程知识
            harness = root / "framework" / "harness"
            ts_reg = str(harness / "node_modules" / "ts-node" / "register" / "transpile-only")
            dis = subprocess.run(
                ["node", "-r", ts_reg, str(harness / "scripts" / "extension.ts"),
                 "disable", "--project-root", str(root), "--ability", "devops", "--binding", "usage-entry"],
                cwd=str(harness), capture_output=True, text=True, encoding="utf8", timeout=60,
            )
            self.assertEqual(0, dis.returncode, dis.stdout + dis.stderr)
            checked = native(root, r"""
              const url = require("node:url").pathToFileURL(path.join(projectRoot,
                "doc/extensions/devops/base/skills/story-adaptation/scripts/entries.mjs"));
              import(url).then(({ evaluateDevopsEntries }) => {
                const res = evaluateDevopsEntries(projectRoot, null, { purpose: "general" });
                console.log(JSON.stringify({
                  total: res.selected_bindings.length,
                  usage_entry: res.selected_bindings.find(b => b.id === "usage-entry"),
                  update_entry: res.selected_bindings.find(b => b.id === "story-update-entry"),
                  knowledge_entry: res.selected_bindings.find(b => b.id === "project-knowledge-entry"),
                  problems: res.problems,
                }));
              });
            """)
            self.assertEqual(13, checked["total"])
            self.assertFalse(checked["usage_entry"]["selected"])
            self.assertTrue(checked["update_entry"]["selected"] and checked["update_entry"]["scheduled"])
            self.assertTrue(checked["knowledge_entry"]["selected"] and checked["knowledge_entry"]["scheduled"])
            self.assertEqual([], checked["problems"])

            # 2) 拒绝手工耗时/成功/提交人参数，零写入
            for bad_flag in ("--spent", "--duration", "--success", "--author", "--steps"):
                proc = subprocess.run(
                    ["node", CLI, "usage", "--finalize", "--feature", "AR1", "--direct", bad_flag, "12", "--json"],
                    cwd=root, capture_output=True, text=True, encoding="utf8", timeout=40,
                )
                self.assertNotEqual(0, proc.returncode, bad_flag)
                self.assertEqual("forbidden_usage_flag", json.loads(proc.stdout)["error"]["rule"])
            self.assertFalse((root / "doc/usage.json").exists())

            # 3) completedBy / readEnvironmentVersions 独立解析 YAML 与 JSON：坏一个不清空另一个
            manifest = root / "doc/extensions/devops/manifest.yaml"
            orig_mf = manifest.read_bytes()
            manifest.write_text(":::broken_yaml:::\n  [", encoding="utf8")
            broken_ext = native(root, r"""
              const url = require("node:url").pathToFileURL(path.join(projectRoot,
                "doc/extensions/devops/base/skills/story/scripts/core/usage.mjs"));
              import(url).then(({ readEnvironmentVersions }) => {
                console.log(JSON.stringify(readEnvironmentVersions(projectRoot, { agent: "host", model: "m1" })));
              });
            """)
            self.assertIsNone(broken_ext["ext"])
            self.assertEqual("3.1.0", broken_ext["fw"])
            self.assertTrue(any("Extension" in g for g in broken_ext["gaps"]))
            manifest.write_bytes(orig_mf)

    def test_s14_direct_micro_edit_candidate_conflict_and_timing_gap(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            consumer(root)
            ledger = root / "doc/usage.json"
            # 1) 纯验证或失败证据拒绝记账
            bad_ev = root / "verify-only.json"
            bad_ev.write_text(json.dumps({"ok": True, "verification_only": True}), encoding="utf8")
            res_bad = invoke(root, "usage", "--finalize", "--direct", "--feature", "LOCAL-MICRO-1", "--evidence", "verify-only.json", ok=False)
            self.assertEqual("evidence_not_completed", res_bad["reason"])
            self.assertFalse(ledger.exists())

            # 2) 无开工工具事件（仅有用户消息时间）：保完成行且不写 spent、报告 timing_gaps，无 Story 无提交即刻落账
            ev1 = root / "check-1.json"
            ev1.write_text(json.dumps({
                "ok": True, "work_id": "edit-round-1",
                "user_message_at": "2026-12-01T10:00:00Z",
                "targets": ["src/button.ts"],
            }), encoding="utf8")
            first = invoke(root, "usage", "--finalize", "--direct", "--feature", "LOCAL-MICRO-1", "--evidence", "check-1.json", "--agent", "cli", "--model", "neon")
            self.assertTrue(first["recorded"] and first["changed"])
            self.assertTrue(first["timing_gaps"])
            data1 = json.loads(ledger.read_text(encoding="utf8"))
            node1 = data1["requirements"][first["key"]]
            self.assertEqual({}, node1["steps"]["coding"])
            self.assertEqual(("cli", "neon"), (node1["agent"], node1["model"]))

            # 3) 同工号重跑幂等不重计
            again = invoke(root, "usage", "--finalize", "--direct", "--feature", "LOCAL-MICRO-1", "--evidence", "check-1.json")
            self.assertTrue(again["recorded"])
            self.assertFalse(again["changed"])

            # 4) 第二轮带真实配对工具事件（45 秒）：累计真实耗时
            ev2 = root / "check-2.json"
            ev2.write_text(json.dumps({
                "ok": True, "work_id": "edit-round-2",
                "events": [
                    {"type": "tool_start", "id": "t1", "ts": "2026-12-01T10:05:00Z"},
                    {"type": "tool_end", "id": "t1", "ts": "2026-12-01T10:05:45Z"},
                ],
                "targets": ["src/button.ts"],
            }), encoding="utf8")
            second = invoke(root, "usage", "--finalize", "--direct", "--feature", "LOCAL-MICRO-1", "--evidence", "check-2.json")
            self.assertTrue(second["changed"])
            data2 = json.loads(ledger.read_text(encoding="utf8"))
            self.assertEqual({"spent": 45}, data2["requirements"][first["key"]]["steps"]["coding"])

            # 5) 候选保护：明确把 doc/usage.json 作为候选被验输入时停写并保留原字节
            before_bytes = ledger.read_bytes()
            ev3 = root / "check-3.json"
            ev3.write_text(json.dumps({"ok": True, "work_id": "edit-round-3", "targets": ["doc/usage.json"]}), encoding="utf8")
            conflict = invoke(root, "usage", "--finalize", "--direct", "--feature", "LOCAL-MICRO-1", "--evidence", "check-3.json", ok=False)
            self.assertEqual("candidate_conflict", conflict["reason"])
            self.assertEqual(before_bytes, ledger.read_bytes())

    def test_rework_r05_r06_direct_evidence_stable_id_actor_preservation_and_no_second_ledger(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            consumer(root)
            ledger = root / "doc/usage.json"
            # 1) 纯文本编译日志、缺正证 JSON、缺变更目标范围均必须拒收，零写盘
            (root / "build.log").write_text("BUILD SUCCESSFUL\n", encoding="utf8")
            r_txt = invoke(root, "usage", "--finalize", "--direct", "--feature", "R05-DIRECT", "--evidence", "build.log", ok=False)
            self.assertEqual("evidence_unstructured", r_txt["reason"])
            (root / "ambig.json").write_text(json.dumps({"targets": ["src/a.ts"]}), encoding="utf8")
            r_amb = invoke(root, "usage", "--finalize", "--direct", "--feature", "R05-DIRECT", "--evidence", "ambig.json", ok=False)
            self.assertEqual("evidence_not_completed", r_amb["reason"])
            (root / "notarget.json").write_text(json.dumps({"ok": True}), encoding="utf8")
            r_nt = invoke(root, "usage", "--finalize", "--direct", "--feature", "R05-DIRECT", "--evidence", "notarget.json", ok=False)
            self.assertEqual("evidence_missing_targets", r_nt["reason"])
            self.assertFalse(ledger.exists())

            # 2) 无 work_id 时按主体+目标生成稳定身份：同活重编译（文件字节不同、时间戳不同）不得重复计入
            (root / "compile-1.json").write_text(json.dumps({
                "ok": True, "targets": ["src/a.ts"],
                "tool_started_at": "2026-12-02T10:00:00Z", "tool_ended_at": "2026-12-02T10:00:30Z",
                "log_note": "first run",
            }), encoding="utf8")
            first = invoke(root, "usage", "--finalize", "--direct", "--feature", "R05-DIRECT", "--evidence", "compile-1.json", "--agent", "new-agent", "--model", "new-model")
            self.assertTrue(first["recorded"] and first["changed"])
            self.assertFalse((root / "doc/features/R05-DIRECT/AR/story-src/usage-settlements.json").exists(), "不应再写平行耗时账本 usage-settlements.json")
            self.assertTrue((root / "doc/features/R05-DIRECT/AR/story-src/usage-pending.json").is_file())
            before_bytes = ledger.read_bytes()

            (root / "compile-2.json").write_text(json.dumps({
                "ok": True, "targets": ["src/a.ts"],
                "tool_started_at": "2026-12-02T10:02:00Z", "tool_ended_at": "2026-12-02T10:02:40Z",
                "log_note": "second recompile same targets",
            }), encoding="utf8")
            recomp = invoke(root, "usage", "--finalize", "--direct", "--feature", "R05-DIRECT", "--evidence", "compile-2.json")
            self.assertTrue(recomp["recorded"])
            self.assertFalse(recomp["changed"], "同一工作重新编译不得因日志摘要变化而重复记账")
            self.assertEqual(before_bytes, ledger.read_bytes())

            # 3) 较早时点补记或空执行者不得冲掉较新已知的 agent/model
            (root / "earlier-backfill.json").write_text(json.dumps({
                "ok": True, "work_id": "earlier-1", "targets": ["src/b.ts"],
                "tool_started_at": "2026-12-01T08:00:00Z", "tool_ended_at": "2026-12-01T08:00:10Z",
            }), encoding="utf8")
            back = invoke(root, "usage", "--finalize", "--direct", "--feature", "R05-DIRECT", "--evidence", "earlier-backfill.json", "--agent", "old-agent", "--model", "old-model")
            self.assertTrue(back["changed"])
            node = json.loads(ledger.read_text(encoding="utf8"))["requirements"][first["key"]]
            self.assertEqual(("new-agent", "new-model"), (node["agent"], node["model"]), "旧轮补记不得冲掉较新已知身份")
            self.assertEqual({"spent": 40}, node["steps"]["coding"])
