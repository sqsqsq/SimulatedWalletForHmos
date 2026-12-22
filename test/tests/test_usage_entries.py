"""独立交回复用、坏账恢复和查询隔离。"""
import hashlib
import json
import tempfile
import unittest
from unittest import mock
import run_case
from pathlib import Path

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
            cand1=home/inp1["candidate_path"]
            cand1.write_bytes(cand1.read_bytes().replace("最新余额".encode(),"可用余额".encode(),1))
            update("apply")
            results={"AR/story.md":{"sha256":hashlib.sha256(story.read_bytes()).hexdigest()}}
            for invalid in (b"{oops",b"<<<<<<< merge",b'{"schema":0}',b"\xff"):
                ledger.write_bytes(invalid)
                facts=update("close","--data",json.dumps(results))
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
            self.assertEqual("3.1.0",nodes[key]["fw"])
            self.assertIsNone(nodes[key]["agent"])
            self.assertIsNone(nodes[key]["model"])
            self.assertTrue(use["warnings"])
            self.assertFalse(update("close")["usage"]["changed"])
            update("status")
            self.assertEqual(first,ledger.read_bytes())
            self.assertEqual(b"later manual work",story.read_bytes())
            inp2=update("inputs","--request","补正文",uid="two")
            cand2=home/inp2["candidate_path"]
            cand2.write_bytes(DRAFT.encode())
            update("apply",uid="two")
            results["AR/story.md"]["sha256"]=hashlib.sha256(story.read_bytes()).hexdigest()
            update("close","--data",json.dumps(results),uid="two")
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
                    cand = root/"doc/features/T1"/inp["candidate_path"]
                    cand.write_bytes(cand.read_bytes()+n.encode())
                    call("r"+n,"apply")
                    return call("r"+n,"close","--data",json.dumps(
                        {"AR/story.md":{"sha256":hashlib.sha256(story.read_bytes()).hexdigest()}}))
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

    def test_s14_direct_publication_finalize_reuse_revision_and_unreviewed_guard(self):
        import os, subprocess
        from ext_workspace import git_init_excluding_framework
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "proj"
            consumer(root)
            git_init_excluding_framework(root)
            harness = root / "framework" / "harness"
            ts_reg = str(harness / "node_modules" / "ts-node" / "register" / "transpile-only")
            en = subprocess.run(
                ["node", "-r", ts_reg, str(harness / "scripts" / "extension.ts"),
                 "enable", "--project-root", str(root), "--ability", "devops", "--binding", "story-policy"],
                cwd=str(harness), capture_output=True, text=True, encoding="utf8", timeout=60,
            )
            self.assertEqual(0, en.returncode, en.stdout + en.stderr)
            home = Path(tmp) / "host"
            session = home / "projects" / "offline.jsonl"
            session.parent.mkdir(parents=True)
            msgs = [
                ("u_local", "按特别简单流程处理 AR-S14-PUB，只需本地交付业务 Story，不要归档。"),
                ("u_exempt", "按特别简单流程修复 local-exempt 按钮文案，不要写 Story。"),
            ]
            session.write_text(
                "\n".join(json.dumps({
                    "type": "user", "uuid": uid, "sessionId": "offline", "cwd": str(root),
                    "timestamp": "2026-12-01T12:00:00Z", "message": {"role": "user", "content": text},
                }, ensure_ascii=False) for uid, text in msgs) + "\n",
                encoding="utf8",
            )
            env = {**os.environ, "CLAUDE_CONFIG_DIR": str(home)}
            # 1) 本地稿即止（已过原生独立审读）→ usage --finalize --request-file 记入 story 与 review
            script = r"""
              const auto = utils('automatic-request');
              const pub = utils('design-publication');
              const wb = utils('phase-write-boundary');
              const cfg = JSON.parse(args[0]);
              (async () => {
                const prep = await auto.prepareDesignRequestWithSource({
                  projectRoot, frameworkRoot, blueprintId: 'AR-S14-PUB',
                  sessionRef: cfg.session + '#u_local', fixedScale: 'trivial',
                  designIntent: { user_id: 'u_local', publication: 'local' },
                });
                const rf = path.relative(projectRoot, prep.requestFile).split(path.sep).join('/');
                const rt = path.join(projectRoot, 'doc', 'reports', 'rt-s14');
                const makeInv = (role, output, guard) => {
                  const id = `${role}-1`;
                  const rdir = path.join(rt, 'phases', role, id); fs.mkdirSync(rdir, { recursive: true });
                  const rep = path.join(rdir, 'report.md'); fs.writeFileSync(rep, output, 'utf8');
                  return {
                    ok: true, started: true, output, invokeId: id, providerSessionId: `sess-${role}`,
                    reportRef: path.relative(projectRoot, rep).split(path.sep).join('/'),
                    preSnapshot: guard.pre, postSnapshot: wb.capturePhaseInvocationSnapshot(guard.resolution, guard.options),
                  };
                };
                let docRelS14 = null;
                const author = async (_i, guard) => {
                  docRelS14 = guard.storyScope.document;
                  const storyFile = path.resolve(projectRoot, docRelS14);
                  fs.mkdirSync(path.dirname(storyFile), { recursive: true });
                  fs.writeFileSync(storyFile, cfg.draft, 'utf8');
                  return makeInv('design-publication-author', JSON.stringify({ status: 'ready', document: docRelS14, resources: [], editor_sources: [], view_paths: [] }), guard);
                };
                const verifier = async (_i, guard) => makeInv('design-publication-verifier', JSON.stringify({
                  status: 'ready', findings: [],
                  observations: [{ subject: docRelS14 + '#mermaid-1', basis: 'source', evidence: [docRelS14 + '#mermaid-1'], finding: '核对内联 Mermaid 流程源与正文一致；无显示要求，未实看渲染画面。' }],
                }), guard);
                const res = await pub.deliverDesignPublication({ projectRoot, frameworkRoot, blueprintId: 'AR-S14-PUB', requestFile: rf }, 'direct', author, rt, verifier);

                // 同时准备一份无需成文（required=false）的本地小请求
                const prepEx = await auto.prepareDesignRequestWithSource({
                  projectRoot, frameworkRoot, blueprintId: 'local-exempt',
                  sessionRef: cfg.session + '#u_exempt', fixedScale: 'trivial',
                  designIntent: { user_id: 'u_exempt', publication: 'none' },
                });
                const rfEx = path.relative(projectRoot, prepEx.requestFile).split(path.sep).join('/');
                await pub.prepareDesignPublication({ projectRoot, frameworkRoot, blueprintId: 'local-exempt', requestFile: rfEx });
                console.log(JSON.stringify({ res, rf, rfEx }));
              })();
            """
            run_js = subprocess.run(
                ["node", "-r", "ts-node/register/transpile-only", "-e",
                 "const [projectRoot, ...args] = process.argv.slice(1);"
                 "const frameworkRoot = projectRoot + '/framework';"
                 "const fs = require('node:fs'), path = require('node:path');"
                 "const utils = name => require('./scripts/utils/' + name + '.ts');\n" + script,
                 str(root), json.dumps({"session": str(session), "draft": DRAFT})],
                cwd=str(harness), env=env, capture_output=True, text=True, encoding="utf8", timeout=80,
            )
            self.assertEqual(0, run_js.returncode, run_js.stdout + run_js.stderr)
            info = json.loads(run_js.stdout.strip().splitlines()[-1])
            self.assertEqual("local", info["res"]["status"], info)

            # 首次结算写入 story 与 review
            from test_s03_story_and_svg import CLI
            fin1 = subprocess.run(
                ["node", CLI, "usage", "--finalize", "--request-file", info["rf"], "--json"],
                cwd=root, env=env, capture_output=True, text=True, encoding="utf8", timeout=60,
            )
            self.assertEqual(0, fin1.returncode, fin1.stdout + fin1.stderr)
            out1 = json.loads(fin1.stdout)
            self.assertTrue(out1["recorded"] and out1["changed"])
            ledger = json.loads((root / "doc/usage.json").read_text(encoding="utf8"))
            steps = ledger["requirements"][out1["key"]]["steps"]
            self.assertIn("story", steps)
            self.assertIn("review", steps)

            # 复用同一稿件再次结算：零增量
            before_bytes = (root / "doc/usage.json").read_bytes()
            fin2 = subprocess.run(
                ["node", CLI, "usage", "--finalize", "--request-file", info["rf"], "--json"],
                cwd=root, env=env, capture_output=True, text=True, encoding="utf8", timeout=60,
            )
            self.assertEqual(0, fin2.returncode, fin2.stdout + fin2.stderr)
            self.assertFalse(json.loads(fin2.stdout)["changed"])
            self.assertEqual(before_bytes, (root / "doc/usage.json").read_bytes())

            # required=false 请求：跳过不写账
            fin_ex = subprocess.run(
                ["node", CLI, "usage", "--finalize", "--request-file", info["rfEx"], "--json"],
                cwd=root, env=env, capture_output=True, text=True, encoding="utf8", timeout=60,
            )
            self.assertEqual(0, fin_ex.returncode, fin_ex.stdout + fin_ex.stderr)
            out_ex = json.loads(fin_ex.stdout)
            self.assertFalse(out_ex["changed"])
            self.assertEqual("not_required", out_ex["skipped"])
            self.assertEqual(before_bytes, (root / "doc/usage.json").read_bytes())
