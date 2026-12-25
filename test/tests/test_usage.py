"""账本的独立写者与互斥边界。"""
import hashlib
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from ext_workspace import HOST_VERSION, host_data, host_reply, managed_story, use_host_replies
from test_knowledge_task import consumer,native
from test_s03_story_and_svg import CLI,invoke,DRAFT


class WriteProtection(unittest.TestCase):
    def test_two_requirements_written_at_once_both_survive(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            consumer(root)
            commands=[]
            ledger=root/"doc/usage.json"
            held=ledger.with_name("usage.json.lock.held")
            for feature in ("A","B"):
                home=root/"doc/features"/feature
                story=home/"AR/story.md"
                story.parent.mkdir(parents=True)
                story.write_bytes(DRAFT.encode())
                args=["update","--feature",feature,"--update-id","change","--action"]
                inp=invoke(root,*args,"inputs","--request","修订名称","--data",json.dumps(
                    {"actor":{"agent":"host","model":"example"}}))
                cand=home/inp["candidates"]["AR/story.md"]
                cand.write_bytes(cand.read_bytes()+feature.encode())
                commands.append(["node",CLI,*args,"close"])
                # 账本被占着：稿照样合入结案，账没记上，之后用原编号只补账
                held.parent.mkdir(exist_ok=True)
                held.write_bytes(b"")
                stopped=subprocess.run(["node",CLI,*args,"apply"],cwd=root,env={**os.environ,"USAGE_LOCK_WAIT_MS":"100"},
                                       capture_output=True,check=True,timeout=40)
                self.assertEqual(("closed",False),(json.loads(stopped.stdout)["status"],json.loads(stopped.stdout)["usage"]["recorded"]))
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

    def test_s14_the_usage_entry_can_be_turned_off_alone(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            consumer(root, installed=True)
            # usage-entry 随 manifest.yaml 登记（共 13 条绑定），停用 usage-entry 不影响更新与工程知识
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
            self.assertEqual(14, checked["total"])
            self.assertFalse(checked["usage_entry"]["selected"])
            self.assertTrue(checked["update_entry"]["selected"] and checked["update_entry"]["scheduled"])
            self.assertTrue(checked["knowledge_entry"]["selected"] and checked["knowledge_entry"]["scheduled"])
            self.assertEqual([], checked["problems"])

    def test_s14_hand_written_figures_are_refused_and_versions_are_read_one_by_one(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            consumer(root)
            # 1) 拒绝手工耗时/成功/提交人参数，零写入
            for bad_flag in ("--spent", "--duration", "--success", "--author", "--steps"):
                proc = subprocess.run(
                    ["node", CLI, "usage", "--finalize", "--feature", "AR1", "--direct", bad_flag, "12", "--json"],
                    cwd=root, capture_output=True, text=True, encoding="utf8", timeout=40,
                )
                self.assertNotEqual(0, proc.returncode, bad_flag)
                self.assertEqual("forbidden_usage_flag", json.loads(proc.stdout)["error"]["rule"])
            self.assertFalse((root / "doc/usage.json").exists())

            # 2) completedBy / readEnvironmentVersions 独立解析 YAML 与 JSON：坏一个不清空另一个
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
            self.assertEqual(HOST_VERSION, broken_ext["fw"])
            self.assertTrue(any("Extension" in g for g in broken_ext["gaps"]))
            manifest.write_bytes(orig_mf)

    def test_a_direct_edit_is_recorded_only_from_what_the_host_accepted(self):
        """V17：没有运行的微改只认宿主给出的完成事实。换一份报告、换成原请求来查都是同一条，再改一次才是第二条；查不清就不记并写明范围。"""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            consumer(root)
            ledger = root / "doc/usage.json"
            button = root / "src/button.ts"
            button.parent.mkdir()
            sha = lambda data: hashlib.sha256(data).hexdigest()
            dumps = lambda value: json.dumps(value, separators=(",", ":"), ensure_ascii=False)

            def edited(text, query, *, request_file=None, feature=None, checked=("src/button.ts",), ended=None, agent="cli", **over):
                """宿主核过报告以后给出的一条工作：改了哪些文件由宿主说，起止时间它给不出。"""
                button.write_text(text, encoding="utf8")
                files = [{"path": "src/button.ts", "sha256": sha(button.read_bytes())}]
                work = host_data("activity", feature=feature, subject_ref=sha(dumps([[f["path"], f["sha256"]] for f in files]).encode()),
                                 ended_at=ended, actor={"agent": agent, "model": "neon"}, framework_version="3.2.0", plugin_version="3.0.0")
                data = {"feature": feature, "request_file": request_file, "status": "DIRECT" if request_file else "INDEPENDENT", "candidate_inputs": list(checked),
                        "created_at": "2026-12-01T10:00:00Z", "activities": [work], "report": {"path": "r.json", "sha256": "e" * 64, "producer": "compile", "completed_at": None, "changed_files": files}, **over}
                return {"when": query, "reply": host_reply("activities", **data)}

            def settle(rows, *args, ok=True):
                use_host_replies(root, activities=rows)
                return invoke(root, "usage", "--finalize", *args, ok=ok)

            direct = ("--direct", "--feature", "DEMO-1", "--evidence")
            # 手拼的 JSON、纯日志、只核没改的报告，插件都不打开，由宿主说它算不算证据
            for name, status in (("plain.json", "invalid"), ("build.log", "invalid"), ("gone.json", "missing"), ("changed-since.json", "stale")):
                (root / name).write_text(json.dumps({"ok": True, "targets": ["src/button.ts"], "execution": {"durationMs": 45000}}), encoding="utf8")
                no = settle([{"when": {}, "reply": {"status": status, "reason": "报告不能证明这次改动"}}], *direct, name, ok=False)
                self.assertEqual(("completion_evidence_unavailable", False), (no["reason"], no["changed"]), no)
                self.assertTrue(no["unrecorded"] and no["unlock_condition"], no)
            lost = {"status": "unavailable", "reason": "有几处记录对不上", "issues": [{"code": "ownership_unverified", "detail": "doc/reports/a"}]}
            self.assertEqual("ownership_unverified", settle([{"when": {}, "reply": lost}], *direct, "r.json", ok=False)["reason"])
            row = edited("v1", {"report_file": "r.json"})
            self.assertEqual("missing_identity", settle([row], "--direct", "--evidence", "r.json", ok=False)["reason"])
            torn = json.loads(json.dumps(row))
            torn["reply"]["data"]["activities"][0]["subject_ref"] = "0" * 64
            self.assertEqual("activities_inconsistent", settle([torn], *direct, "r.json", ok=False)["reason"])
            self.assertEqual("candidate_conflict", settle([row], *direct, "r.json", "--candidate", "doc/usage.json", ok=False)["reason"])
            timeless = edited("v1", {"report_file": "r.json"}, created_at=None)
            self.assertEqual("missing_origin_timestamp", settle([timeless], *direct, "r.json", ok=False)["reason"])
            self.assertFalse(ledger.exists())
            self.assertFalse(list((root / "doc/features").rglob(".usage-id")), "没有原始时间时不得按结算时刻开户")

            first = settle([row], *direct, "r.json")
            node = lambda: json.loads(ledger.read_text(encoding="utf8"))["requirements"][first["key"]]
            self.assertTrue(first["changed"] and first["timing_gaps"], first)
            self.assertEqual("DEMO-1-20261201T100000.000Z", first["key"])
            self.assertEqual({"ext": "3.0.0", "fw": "3.2.0", "agent": "cli", "model": "neon", "steps": {"coding": {}}}, node())
            before = ledger.read_bytes()
            request = "doc/reports/request/q/ut/request.json"
            for same, args in ((edited("v1", {"report_file": "other.json"}), (*direct, "other.json")),
                               (edited("v1", {"report_file": "r.json"}, request_file=request, feature="DEMO-1"), (*direct, "r.json")),
                               (edited("v1", {"request_file": request}, request_file=request, feature="DEMO-1"), ("--request-file", request))):
                self.assertFalse(settle([same], *args)["changed"], args)
                self.assertEqual(before, ledger.read_bytes())
            self.assertTrue(settle([edited("v2", {"report_file": "r.json"}, ended="2026-12-01T12:00:00Z", agent="newer")], *direct, "r.json")["changed"])
            late = edited("v0", {"report_file": "r.json"}, ended="2026-12-01T11:00:00Z", agent="older")
            self.assertTrue(settle([late], *direct, "r.json")["changed"])
            self.assertEqual("newer", node()["agent"], "补记较早的一次不得盖掉较新的执行者")

            # 旧版按检查范围、另一种编码、报告阶段记过的键，只要字节相同就认得出是同一次
            spare = root / "src/other.ts"
            spare.write_text("other", encoding="utf8")
            row = edited("v5", {"report_file": "r.json"}, checked=("src/button.ts", "src/other.ts"))
            files = [{"path": p, "sha256": sha((root / p).read_bytes())} for p in ("src/button.ts", "src/other.ts")]
            former = sha(json.dumps({"change": sha(dumps(files).encode()), "request_file": None}, separators=(",", ":"), sort_keys=True).encode())[:16]
            marker = root / "doc/features/DEMO-1/AR/story-src/usage-pending.json"
            state = json.loads(marker.read_text(encoding="utf8"))
            marker.write_text(json.dumps({**state, "confirmed_ids": [*state["confirmed_ids"], f"direct:DEMO-1:ut:{former}"]}), encoding="utf8")
            before = ledger.read_bytes()
            self.assertFalse(settle([row], *direct, "r.json")["changed"])
            self.assertEqual(before, ledger.read_bytes())

            # 归某次运行、还在办、只有请求没有完成事实，都不另记一笔
            taken = edited("v6", {"report_file": "r.json"}, request_file=request, feature="DEMO-1", run_id="run-1")
            self.assertEqual("owned_by_request", settle([taken], *direct, "r.json", ok=False)["reason"])
            managed_story(root, "DEMO-1", self.story(root, "DEMO-1"), request_file=request, owner_run={"feature": "DEMO-1", "run_id": "run-1"},
                          request={"complete": False, "next_action": "resume_active"})
            busy = settle([edited("v7", {"report_file": "r.json"})], *direct, "r.json", ok=False)
            self.assertEqual(("owned_by_request", request, "resume_active"), (busy["reason"], busy["request_file"], busy["next_action"]), busy)
            bare = {"when": {}, "reply": host_reply("activities", feature="DEMO-1", request_file=request)}
            self.assertEqual("completion_evidence_unavailable", settle([bare], "--request-file", request, ok=False)["reason"])
            self.assertEqual(before, ledger.read_bytes())

    @staticmethod
    def story(root, feature):
        story = root / "doc/features" / feature / "AR/story.md"
        story.parent.mkdir(parents=True, exist_ok=True)
        story.write_text(DRAFT, encoding="utf8")
        return story

    def test_the_ledger_adds_up_exactly_what_the_host_reported(self):
        """V17：合计用秒表区间在测试侧另算。回件少给一项就少一项，分不清的列为未核，不拿预期值补上。"""
        at = lambda second: None if second is None else f"2026-12-03T10:{second // 60:02d}:{second % 60:02d}.000Z"
        ms = lambda second: 1796292000000 + second * 1000

        def act(role, start, end, subject="cand-1", call=None, **more):
            return host_data("activity", role=role, subject_ref=subject, invoke_id=call, started_at=at(start), ended_at=at(end),
                             actor={"agent": "cli", "model": "neon"}, framework_version="3.2.0", plugin_version="3.0.0", **more)

        code, check = act("work", 0, 40, call="a1"), act("verify", 40, 100, call="v1")
        unit, fix = act("tool", 90, 110, call="u1", operation="ut"), act("work", 140, 155, "cand-2", "a2")
        orphan = act("work", None, None, "cand-2", timing_gap="两次调用写了同一个文件，分不清归属")
        table = {
            "四项都在": ([code, check, unit, fix], 125, 0),
            "返修缺起点": ([code, check, unit, {**fix, "started_at": None}], 110, 1),
            "写入归属核不清": ([orphan, check, unit], 70, 1),
            "没有给返修前的核验和 UT": ([orphan], 0, 1),
            "UT 完全落在核验里": ([code, check, act("tool", 60, 80, call="u2", operation="ut"), fix], 115, 1),
            "父子运行各报一次": ([code, check, unit, fix, code, check], 125, 0),
            "只有开始没有结束": ([code, act("verify", 40, None, call="v9")], 40, 1),
        }
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            consumer(root)
            ledger = root / "doc/usage.json"

            def settle(feature, rows, run="r1", ok=True, request=None, **over):
                rows = [{**row, "feature": feature, "run_id": run} for row in rows]
                spans = [(row["started_at"], row["ended_at"]) for row in rows if row["role"] in ("work", "verify") and row["started_at"] and row["ended_at"]]
                clock = lambda text: ms(int(text[14:16]) * 60 + int(text[17:19]))
                use_host_replies(root, activities=[{"when": {}, "reply": host_reply("activities", **{
                    "feature": feature, "run_id": run, "request_file": request, "status": "COMPLETED", "created_at": at(0), "activities": rows,
                    "parent_intervals": [{"run_id": run, "start_ms": clock(a), "end_ms": clock(b)} for a, b in spans] if run else [], **over})}])
                return invoke(root, "usage", "--finalize", *(["--feature", feature, "--run-id", run] if run else ["--request-file", request]), ok=ok)

            for n, (name, (rows, total, gaps)) in enumerate(table.items()):
                with self.subTest(name):
                    # 改同一个文件还是不同文件，只影响宿主怎样归属，不影响合计
                    for files in (["src/a.ts"], ["src/a.ts", "src/b.ts"]):
                        feature = f"SUM-{n}-{len(files)}"
                        done = settle(feature, rows, candidate_inputs=files)
                        got = json.loads(ledger.read_text(encoding="utf8"))["requirements"][done["key"]]["steps"]
                        expected, seen, masks = {}, set(), set()
                        second = lambda text: int(text[14:16]) * 60 + int(text[17:19])
                        for row in rows:
                            if row["role"] in ("work", "verify") and row["started_at"] and row["ended_at"]:
                                masks |= set(range(second(row["started_at"]), second(row["ended_at"])))
                        for row in rows:
                            step = {"work": "coding", "verify": "review"}.get(row["role"]) or row["operation"]
                            cell = expected.setdefault(step, {})
                            if row["invoke_id"] in seen or not (row["started_at"] and row["ended_at"]):
                                continue
                            seen.add(row["invoke_id"])
                            span = set(range(second(row["started_at"]), second(row["ended_at"]))) - (masks if row["role"] == "tool" else set())
                            if span:
                                cell["spent"] = cell.get("spent", 0) + len(span)
                        self.assertEqual(expected, got)
                        self.assertEqual(total, sum(cell.get("spent", 0) for cell in got.values()))
                        self.assertEqual(gaps, len(done["timing_gaps"]), done["timing_gaps"])
                        before = ledger.read_bytes()
                        self.assertFalse(settle(feature, rows, candidate_inputs=files)["changed"], "同一回件再收一次")
                        self.assertEqual(before, ledger.read_bytes())

            def unchanged(*args, **kw):
                before = ledger.read_bytes()
                out = settle(*args, **kw)
                self.assertFalse(out["changed"], out)
                self.assertEqual(before, ledger.read_bytes())
                return out

            # 先直办、后转入运行的设计只算一次，新活动带不带调用号都一样
            design = act("design", 0, 30, "rev-1")
            self.assertTrue(settle("DESIGN", [design], run=None, request="doc/reports/request/d/component-design/request.json")["changed"])
            unchanged("DESIGN", [design])
            unchanged("DESIGN", [{**design, "invoke_id": "d1"}])

            # 旧核验没有调用号，之后同一候选又核验一次并迟报，中间已记过更晚的成文
            old, late = act("verify", 0, 60), act("verify", 240, 300, call="v2")
            story = act("publication_author", 500, 600, "d" * 64, "p1")
            self.assertTrue(settle("LATE", [old])["changed"])
            self.assertTrue(settle("LATE", [story])["changed"])
            doubt = unchanged("LATE", [late])
            self.assertEqual([("invoke:r1:v2", "review:LATE:r1:cand-1", "review")], [(u["id"], u["former"], u["step"]) for u in doubt["unverified"]])
            unchanged("LATE", [{**old, "invoke_id": "v0"}])
            both = settle("LATE", [old, late])
            self.assertEqual(["invoke:r1:v2"], [row["id"] for row in both["added"]])

            for reason, over in {"verification_only": {"verification_only": True}, "child_runs_unreadable": {"child_read_error": "r1/child"}}.items():
                self.assertEqual(reason, unchanged("SKIP", [code], ok=False, **over)["reason"])
            # 只有建议、没有被采信的结论时，宿主不列活动
            self.assertEqual("no_accepted_activities", unchanged("SKIP", [], ok=False)["reason"])

    def test_paths_come_only_from_a_unit_the_host_recognises(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            consumer(root)
            got = native(root, r"""
              const ids = utils("change-unit-path"), names = require("./scripts/utils/feature-identity.js"), blueprint = "wallet-balance-refresh";
              const real = names.encodeCuFeatureId(blueprint, ids.enumerateCanonicalChangeUnits(projectRoot, blueprint)[0].changeUnit.change_unit_id);
              const ghost = names.encodeCuFeatureId(blueprint, "cu-nonexistent-ghost");
              import(require("node:url").pathToFileURL(path.join(projectRoot, "doc/extensions/devops/base/hooks/shared/feature-paths.mjs"))).then(({ resolveProjectPaths }) => {
                const at = id => { try { return resolveProjectPaths(projectRoot, id).featureRel; } catch (error) { return { refused: error.message }; } };
                console.log(JSON.stringify({ real: at(real), expected: `doc/features/${names.featureRelativePath(real)}`, ghost: at(ghost) }));
              });
            """)
            self.assertEqual(got["expected"], got["real"], got)
            self.assertTrue(got["ghost"]["refused"], "不存在的施工单元要在读写之前报错")

    def test_s07_update_completion_preserved_when_start_missing_and_unattributable_rejected(self):
        """S07：已关闭且由既有 .usage-id 唯一归属的更新缺起点时保留完成与轮次、耗时未取得；缺身份又缺起点则拒猜钟；stats 分开表达完成与计时缺失。"""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            consumer(root)
            ledger = root / "doc/usage.json"
            home = root / "doc/features/AR90701"
            story = home / "AR/story.md"
            story.parent.mkdir(parents=True)
            story.write_text(DRAFT + "\n旧限额 200。\n", encoding="utf8")

            # 1) 预先存在可信 .usage-id（例如由原需求起单建立），但更新记录缺失 started_at
            (home / ".usage-id").write_text("20261210T090000.000Z\n", encoding="utf8")
            rec_dir = home / "AR/story-src/updates/u-nostart"
            rec_dir.mkdir(parents=True)
            rec_file = rec_dir / "record.json"
            rec_file.write_text(json.dumps({
                "feature": "AR90701",
                "update_id": "u-nostart",
                "input": {"request": "补记缺起点更新", "targets": ["AR/story.md"], "sources": [], "opinions": [], "base": None, "actor": {"agent": "cli", "model": None}},
                "started_at": None,
                "status": "closed",
                "closed_at": "2026-12-10T09:15:00.000Z",
                "pending": [],
                "completed_by": {"agent": "cli", "model": None, "ext": "2.0.10-rc.5", "fw": "3.1.0", "gaps": []},
                "before": {}, "ownedAfter": {"AR/story.md": {"sha256": "0" * 64, "bytes": ""}}, "originalAssets": [], "reviewed": None, "incoming": {}, "decisions": [],
            }, ensure_ascii=False), encoding="utf8")

            res = native(root, r"""
              const uUrl = require("node:url").pathToFileURL(path.join(projectRoot, "doc/extensions/devops/base/skills/story/scripts/core/usage.mjs"));
              const pUrl = require("node:url").pathToFileURL(path.join(projectRoot, "doc/extensions/devops/base/hooks/shared/feature-paths.mjs"));
              Promise.all([import(uUrl), import(pUrl)]).then(([{ recordUsage }, { resolveProjectPaths }]) => {
                const paths = resolveProjectPaths(projectRoot, "AR90701");
                const r1 = recordUsage(paths, "story update", {
                  feature: "AR90701", update_id: "u-nostart", status: "closed", closed_at: "2026-12-10T09:15:00.000Z",
                });
                // 重入幂等：轮次不重复累加
                const r2 = recordUsage(paths, "story update", {
                  feature: "AR90701", update_id: "u-nostart", status: "closed", closed_at: "2026-12-10T09:15:00.000Z",
                });
                console.log(JSON.stringify({ r1, r2 }));
              });
            """)
            self.assertTrue(res["r1"]["recorded"] and res["r1"]["changed"], res["r1"])
            self.assertTrue(res["r1"]["timing_missing"], res["r1"])
            self.assertEqual("AR90701-20261210T090000.000Z", res["r1"]["key"])
            self.assertFalse(res["r2"]["changed"], "重入补记不得重复计数")
            node = json.loads(ledger.read_text(encoding="utf8"))["requirements"]["AR90701-20261210T090000.000Z"]
            self.assertEqual({"rounds": 1}, node["steps"]["story update"], "缺起点时只保留 rounds=1，绝不填 spent=0")

            # 2) 反例：既无 .usage-id 又缺 started_at -> 无法归属，拒绝猜钟，账本不变
            before_bytes = ledger.read_bytes()
            home2 = root / "doc/features/AR90702"
            rec2 = home2 / "AR/story-src/updates/u-noid/record.json"
            rec2.parent.mkdir(parents=True)
            rec2.write_text(json.dumps({
                "feature": "AR90702", "update_id": "u-noid",
                "input": {"request": "无身份更新", "targets": ["AR/story.md"], "sources": [], "opinions": [], "base": None, "actor": None},
                "started_at": None, "status": "closed", "closed_at": "2026-12-10T09:20:00.000Z", "pending": [],
                "before": {}, "ownedAfter": {"AR/story.md": {"sha256": "0" * 64, "bytes": ""}}, "originalAssets": [], "reviewed": None, "incoming": {}, "decisions": [],
            }, ensure_ascii=False), encoding="utf8")
            denied = native(root, r"""
              const uUrl = require("node:url").pathToFileURL(path.join(projectRoot, "doc/extensions/devops/base/skills/story/scripts/core/usage.mjs"));
              const pUrl = require("node:url").pathToFileURL(path.join(projectRoot, "doc/extensions/devops/base/hooks/shared/feature-paths.mjs"));
              Promise.all([import(uUrl), import(pUrl)]).then(([{ recordUsage }, { resolveProjectPaths }]) => {
                try {
                  recordUsage(resolveProjectPaths(projectRoot, "AR90702"), "story update", {
                    feature: "AR90702", update_id: "u-noid", status: "closed", closed_at: "2026-12-10T09:20:00.000Z",
                  });
                  console.log(JSON.stringify({ ok: true }));
                } catch (e) {
                  console.log(JSON.stringify({ ok: false, reason: e.reason ?? null, message: e.message }));
                }
              });
            """)
            self.assertFalse(denied["ok"])
            self.assertEqual("missing_origin_timestamp", denied["reason"])
            self.assertEqual(before_bytes, ledger.read_bytes())

            # 3) stats.py collect 分别表达 completed=1, timed=0, rounds_total=1
            subprocess.run(["git", "init", "-q"], cwd=root, check=True)
            subprocess.run(["git", "add", "doc/usage.json"], cwd=root, check=True)
            subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "usage"], cwd=root, check=True)
            stats_py = root / "doc/extensions/devops/base/skills/story-stats/scripts/stats.py"
            p_st = subprocess.run(["python", "-X", "utf8", str(stats_py), "collect", "--project-root", str(root)],
                                  cwd=root, capture_output=True, text=True, encoding="utf8", check=True)
            st_out = json.loads(p_st.stdout)
            facts = json.loads(Path(st_out["facts"]).read_text(encoding="utf8"))
            upd_stats = facts["summary"]["steps"]["story update"]
            self.assertEqual({"completed": 1, "timed": 0, "spent_total": 0, "rounds_total": 1}, upd_stats)
