"""发布动作走真实绑定，独立读回与新写入资格分开验证。"""
import hashlib
import json
import shutil
import subprocess
import os
import end_target
import tempfile
import unittest
from pathlib import Path

from test_knowledge_task import consumer, native, REPO_ROOT
from test_s03_story_and_svg import CLI, DRAFT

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
            doc_sha = hashlib.sha256(story.read_bytes()).hexdigest()
            comp_base = hashlib.sha256(json.dumps([doc_sha, []], separators=(",", ":")).encode("utf8")).hexdigest()
            payload = dict(
                locator="AR17",
                subject_id="AR17",
                request_file=request.relative_to(root).as_posix(),
                basis={"kind":"compact","sha256":"c"*64,"design":{"revision":1,"sha256":"d"*64,"review_sha256":"e"*64}},
                document={"path":story.relative_to(root).as_posix(),"sha256":doc_sha},
                attachments=[],
                baseline={"revision":"1","sha256":"b"*64},
            )
            op_id = hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf8")).hexdigest()
            # 启用 story-policy 使新写走到原生独审校验（未启用时则先返回 policy_required）
            self._set_binding(root, "story-policy", True)
            def action(recover):
                return native(root, """
                  const api=utils('design-extension-action');
                  const [action]=api.resolveDesignExtensionBindings(projectRoot,'component-design.after_design_completion@1',
                    'devops',frameworkRoot).filter(b=>b.kind==='action' && b.enabled);
                  api.runDesignExtensionAction(projectRoot,action,{project_root:projectRoot,...JSON.parse(args[0])},
                    {frameworkRoot}).then(res=>console.log(JSON.stringify(res)));
                """,json.dumps(dict(payload,output_root="doc/features/AR17",operation_id=op_id,
                                    receipt_path=receipt.relative_to(root).as_posix(),
                                    recover_only=recover)))
            self.assertEqual("write_state_unknown", action(True)["reason"])
            self.assertEqual("review_required",action(False)["reason"])
            self.assertFalse(receipt.exists())
            self.assertFalse((feature/".backups").exists())
            story.write_text("人改稿 v2",encoding="utf8")
            self.assertEqual("not_written",action(True)["reason"])
            history = feature/"AR/story-src/publish.json"
            item={"pending":True}
            doc={"schema":1,"feature":"AR17","archive":{"id":"archive-1","seq":1,"operation_id":op_id,"payload":payload,
                                                         "items":{"AR-design.md":item}}}
            history.write_text(json.dumps(doc),encoding="utf8")
            self.assertEqual("write_state_unknown",action(False)["reason"])
            self.assertEqual("write_state_unknown",action(True)["reason"])
            self.assertFalse(receipt.exists())
            item.clear()
            item["readback"]={"revision":"2","sha256":doc_sha}
            history.write_text(json.dumps(doc),encoding="utf8")
            # R02: 缺全范围 composite_readback 且远端不可核时，不得用正文+空数组臆拼全范围
            self.assertEqual("write_state_unknown",action(True)["reason"])
            doc["archive"]["composite_readback"]={"revision":"2","sha256":comp_base,"document":{"sha256":doc_sha},"attachments":[]}
            history.write_text(json.dumps(doc),encoding="utf8")
            before=history.read_bytes()
            self.assertEqual("success",action(True)["status"])
            written_receipt = json.loads(receipt.read_bytes())
            self.assertEqual(op_id, written_receipt["operation_id"])
            self.assertEqual(doc_sha, written_receipt["expected_document_sha256"])
            self.assertEqual(comp_base, written_receipt["readback"]["sha256"])
            readback = native(root, """
              const accept = internal('utils/design-publication','readReceipt');
              const pending = JSON.parse(args[0]);
              const right = accept(projectRoot, pending);
              pending.payload.basis.design.revision++;
              console.log(JSON.stringify([right,accept(projectRoot,pending)]));
            """, json.dumps({"payload":payload,"receipt":receipt.relative_to(root).as_posix(),"plugin":"devops"}))
            self.assertEqual([{"revision":"2","sha256":comp_base},None],readback)
            self.assertEqual(before,history.read_bytes())
            self.assertEqual("人改稿 v2",story.read_text(encoding="utf8"))

    def _set_binding(self, root, binding, enabled):
        harness = root / "framework" / "harness"
        ts_reg = str(harness / "node_modules" / "ts-node" / "register" / "transpile-only")
        cmd = "enable" if enabled else "disable"
        proc = subprocess.run(
            ["node", "-r", ts_reg, str(harness / "scripts" / "extension.ts"),
             cmd, "--project-root", str(root), "--ability", "devops", "--binding", binding],
            cwd=str(harness), capture_output=True, text=True, encoding="utf8", timeout=60,
        )
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)

    def _setup_system_repo(self, ticket, body_text=b"Remote Original A"):
        from ext_workspace import git_init_excluding_framework
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name) / "proj"
        consumer(root)
        shutil.copytree(ADAPTERS, root/"doc/extensions/devops/adapters")
        git_init_excluding_framework(root)
        sys_dir = Path(temp.name) / "system"
        tdir = sys_dir / ticket
        tdir.mkdir(parents=True)
        (tdir/"design.md").write_bytes(body_text)
        body_sha = hashlib.sha256(body_text).hexdigest()
        (tdir/"detail.json").write_text(json.dumps({
            "reqNo": ticket, "type": "AR", "title": f"{ticket} 标题",
            "sources": {"design.md": {"revision": "v1", "sha256": body_sha}},
        }), encoding="utf8")
        home = Path(temp.name) / "host"
        session = home / "projects" / "offline.jsonl"
        session.parent.mkdir(parents=True)
        msgs = [
            ("m_archive_0", f"按特别简单流程处理 {ticket}，请写业务 Story 并归档到需求系统。"),
            ("m_archive_1", f"按特别简单流程处理 {ticket} 批次二，请写业务 Story 并归档到需求系统。"),
            ("m_archive_2", f"按特别简单流程处理 {ticket} 批次三，请写业务 Story 并归档到需求系统。"),
            ("m_archive_3", f"按特别简单流程处理 {ticket} 批次四，请写业务 Story 并归档到需求系统。"),
            ("m_local_0", f"按特别简单流程处理 {ticket} 仅本地，只需本地交付业务 Story，不要归档。"),
            ("m_local_1", f"按特别简单流程处理 {ticket} 独审本地，只需本地交付业务 Story，不要归档。"),
            ("m_local_2", f"按特别简单流程处理 {ticket} 独审本地二，只需本地交付业务 Story，不要归档。"),
        ]
        session.write_text(
            "\n".join(json.dumps({
                "type": "user", "uuid": uid, "sessionId": "offline", "cwd": str(root),
                "timestamp": "2026-12-01T12:00:00Z", "message": {"role": "user", "content": text},
            }, ensure_ascii=False) for uid, text in msgs) + "\n",
            encoding="utf8",
        )
        return root, sys_dir, tdir, home, session

    def _confirm_ar(self, root, ticket, session_ref, env):
        cli = root / "doc/extensions/devops/base/skills/story/scripts/core/story-cli.mjs"
        p_init = subprocess.run(
            [
                "node", str(cli), "import", "--feature", ticket, "--session-ref", session_ref,
                "--data", json.dumps({"operation": "inventory"}), "--json",
            ],
            cwd=root, env=env, capture_output=True, text=True, encoding="utf8", timeout=80,
        )
        self.assertEqual(0, p_init.returncode, p_init.stdout + p_init.stderr)
        handoff = json.loads(p_init.stdout)["confirmation_handoff"]
        p_imp = subprocess.run(
            [
                "node", str(cli), *handoff["next_import_args"],
                "--data", json.dumps({"decision": {"basis": "reply", "choice": "no_supplement", "quote": "现有材料就是全部"}}, ensure_ascii=False),
            ],
            cwd=root, env=env, capture_output=True, text=True, encoding="utf8", timeout=80,
        )
        self.assertEqual(0, p_imp.returncode, p_imp.stdout + p_imp.stderr)

    def test_s13_managed_archive_e2e_attachments_conflict_and_policy_guard(self):
        from test_figure_view import svg
        root, sys_dir, tdir, home, session = self._setup_system_repo("AR17", b"Remote Original A")
        env = {**os.environ, "STORY_REQUIREMENT_SYSTEM_DIR": str(sys_dir), "CLAUDE_CONFIG_DIR": str(home)}
        svg1 = svg()
        svg2 = svg().replace("400", "420")
        svg_local = svg().replace("400", "440")

        def run_managed(uid, enable_policy, extra_rogue=False, mutate_remote=False):
            self._set_binding(root, "story-policy", enable_policy)
            self._confirm_ar(root, "AR17", f"{session}#{uid}", env)
            script = r"""
              const auto = utils('automatic-request');
              const pub = utils('design-publication');
              const wb = utils('phase-write-boundary');
              const cfg = JSON.parse(args[0]);
              (async () => {
                const prep = await auto.prepareDesignRequestWithSource({
                  projectRoot, frameworkRoot, blueprintId: 'AR17',
                  sessionRef: cfg.session + '#' + cfg.uid,
                  fixedScale: 'trivial',
                  designIntent: { user_id: cfg.uid, publication: 'archive', archive_locator: 'AR17', source: { plugin_id: 'devops', locator: 'AR17' } },
                });
                const rf = path.relative(projectRoot, prep.requestFile).split(path.sep).join('/');
                const runtimeDir = path.join(projectRoot, 'doc', 'reports', 'rt-' + cfg.uid);
                let authorCalls = 0, reviewCalls = 0;
                const makeInv = (role, output, guard) => {
                  const id = `${role}-${Date.now()}-${Math.random().toString(16).slice(2,6)}`;
                  const rdir = path.join(runtimeDir, 'phases', role, id);
                  fs.mkdirSync(rdir, { recursive: true });
                  const rep = path.join(rdir, 'report.md');
                  fs.writeFileSync(rep, output, 'utf8');
                  const postSnapshot = wb.capturePhaseInvocationSnapshot(guard.resolution, guard.options);
                  return {
                    ok: true, started: true, output, invokeId: id, providerSessionId: `sess-${role}`,
                    reportRef: path.relative(projectRoot, rep).split(path.sep).join('/'),
                    preSnapshot: guard.pre, postSnapshot,
                  };
                };
                let writtenPaths = null;
                const author = async (_instr, guard) => {
                  authorCalls++;
                  const outRoot = path.resolve(projectRoot, guard.storyScope.outputRoot);
                  const pubDir = path.join(outRoot, 'AR', 'figures', 'publish');
                  const locDir = path.join(outRoot, 'AR', 'figures', 'local');
                  const srcDir = path.join(outRoot, 'AR', 'story-src', 'figures');
                  fs.mkdirSync(pubDir, { recursive: true });
                  fs.mkdirSync(locDir, { recursive: true });
                  fs.mkdirSync(srcDir, { recursive: true });
                  fs.writeFileSync(path.join(pubDir, 'f1.svg'), cfg.svg1, 'utf8');
                  fs.writeFileSync(path.join(pubDir, 'f2.svg'), cfg.svg2, 'utf8');
                  fs.writeFileSync(path.join(locDir, 'l1.svg'), cfg.svgLocal, 'utf8');
                  fs.writeFileSync(path.join(srcDir, 'f1.svg'), cfg.svg1, 'utf8');
                  fs.writeFileSync(path.join(srcDir, 'f2.svg'), cfg.svg2, 'utf8');
                  fs.writeFileSync(path.join(srcDir, 'l1.svg'), cfg.svgLocal, 'utf8');
                  const storyFile = path.resolve(projectRoot, guard.storyScope.document);
                  fs.mkdirSync(path.dirname(storyFile), { recursive: true });
                  const body = cfg.draft + '\n\n![f1](figures/publish/f1.svg)\n![f2](figures/publish/f2.svg)\n![l1](figures/local/l1.svg)\n';
                  fs.writeFileSync(storyFile, body, 'utf8');
                  if (cfg.extraRogue) {
                    const attDir = path.join(outRoot, 'AR', 'attachments');
                    fs.mkdirSync(attDir, { recursive: true });
                    fs.writeFileSync(path.join(attDir, 'rogue.txt'), 'unapproved', 'utf8');
                  }
                  if (cfg.mutateRemote) {
                    fs.writeFileSync(path.join(cfg.tdir, 'design.md'), 'Remote Modified Externally', 'utf8');
                  }
                  const rel = p => path.relative(projectRoot, p).split(path.sep).join('/');
                  writtenPaths = {
                    doc: guard.storyScope.document,
                    f1: rel(path.join(pubDir, 'f1.svg')), f2: rel(path.join(pubDir, 'f2.svg')), l1: rel(path.join(locDir, 'l1.svg')),
                    s1: rel(path.join(srcDir, 'f1.svg')), s2: rel(path.join(srcDir, 'f2.svg')), sl1: rel(path.join(srcDir, 'l1.svg')),
                  };
                  const out = JSON.stringify({
                    status: 'ready',
                    document: writtenPaths.doc,
                    resources: [writtenPaths.f1, writtenPaths.f2, writtenPaths.l1],
                    editor_sources: [
                      { resource: writtenPaths.f1, source: writtenPaths.s1 },
                      { resource: writtenPaths.f2, source: writtenPaths.s2 },
                      { resource: writtenPaths.l1, source: writtenPaths.sl1 },
                    ],
                    view_paths: [writtenPaths.f1, writtenPaths.f2],
                  });
                  return makeInv('design-publication-author', out, guard);
                };
                const verifier = async (_instr, guard) => {
                  reviewCalls++;
                  const obs = [
                    { subject: writtenPaths.doc + '#mermaid-1', basis: 'source', evidence: [writtenPaths.doc + '#mermaid-1'], finding: '核对内联 Mermaid 流程源：主路径 A 指向 B 符合正文；无显示要求，未实看渲染画面。' },
                    { subject: writtenPaths.f1, basis: 'source', evidence: [writtenPaths.f1, writtenPaths.s1], finding: '核对发布图 f1.svg 与同版图源：流程节点与正文一致；无显示要求，未实看渲染画面。' },
                    { subject: writtenPaths.f2, basis: 'source', evidence: [writtenPaths.f2, writtenPaths.s2], finding: '核对发布图 f2.svg 与同版图源：分支条件与正文一致；无显示要求，未实看渲染画面。' },
                    { subject: writtenPaths.l1, basis: 'source', evidence: [writtenPaths.l1, writtenPaths.sl1], finding: '核对本地图 l1.svg 与同版图源：补充视图与正文一致；无显示要求，未实看渲染画面。' },
                  ];
                  return makeInv('design-publication-verifier', JSON.stringify({ status: 'ready', findings: [], observations: obs }), guard);
                };
                const res = await pub.deliverDesignPublication(
                  { projectRoot, frameworkRoot, blueprintId: 'AR17', requestFile: rf },
                  'direct', author, runtimeDir, verifier,
                );
                const res2 = res.status === 'archived'
                  ? await pub.deliverDesignPublication({ projectRoot, frameworkRoot, blueprintId: 'AR17', requestFile: rf }, 'direct', author, runtimeDir, verifier)
                  : null;
                console.log(JSON.stringify({ res, res2, authorCalls, reviewCalls, requestFile: rf }));
              })();
            """
            harness = root / "framework" / "harness"
            proc = subprocess.run(
                ["node", "-r", "ts-node/register/transpile-only", "-e",
                 "const [projectRoot, ...args] = process.argv.slice(1);"
                 "const frameworkRoot = projectRoot + '/framework';"
                 "const fs = require('node:fs'), path = require('node:path');"
                 "const utils = name => require('./scripts/utils/' + name + '.ts');\n" + script,
                 str(root), json.dumps({
                     "uid": uid, "session": str(session), "extraRogue": extra_rogue, "mutateRemote": mutate_remote,
                     "draft": DRAFT, "svg1": svg1, "svg2": svg2, "svgLocal": svg_local, "tdir": str(tdir),
                 })],
                cwd=str(harness), env=env, capture_output=True, text=True, encoding="utf8", timeout=80,
            )
            self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
            return json.loads(proc.stdout.strip().splitlines()[-1])

        # (a) 缺 story-policy：拒绝归档且远端不变
        no_pol = run_managed("m_archive_0", False)
        self.assertEqual("waiting", no_pol["res"]["status"])
        self.assertIn("policy_required", str(no_pol["res"]))
        self.assertEqual(b"Remote Original A", (tdir/"design.md").read_bytes())

        # (b) AR/attachments/ 含未获准文件：写前拒绝且远端不变
        rogue = run_managed("m_archive_1", True, extra_rogue=True)
        self.assertEqual("waiting", rogue["res"]["status"])
        self.assertIn("unapproved_attachment", str(rogue["res"]))
        self.assertEqual(b"Remote Original A", (tdir/"design.md").read_bytes())

        # (c) 远端基线被第三方改写：返回 version_conflict 且保留双方
        conflict = run_managed("m_archive_2", True, mutate_remote=True)
        self.assertEqual("waiting", conflict["res"]["status"])
        self.assertIn("version_conflict", str(conflict["res"]))
        self.assertEqual(b"Remote Modified Externally", (tdir/"design.md").read_bytes())

        # (d) 恢复远端回原基线，正常受管归档：2 张发布图上传、第 3 张本地图不传、写前备份、原生回执有效、重入零重写
        (tdir/"design.md").write_bytes(b"Remote Original A")
        ok_run = run_managed("m_archive_3", True)
        self.assertEqual("archived", ok_run["res"]["status"], ok_run)
        self.assertEqual("archived", ok_run["res2"]["status"])
        self.assertEqual(1, ok_run["authorCalls"])
        self.assertEqual(1, ok_run["reviewCalls"])
        self.assertEqual(svg1.encode("utf8"), (tdir/"attachments/f1.svg").read_bytes())
        self.assertEqual(svg2.encode("utf8"), (tdir/"attachments/f2.svg").read_bytes())
        self.assertFalse((tdir/"attachments/l1.svg").exists())
        self.assertIn("![f1](attachments/f1.svg)", (tdir/"design.md").read_text(encoding="utf8"))
        self.assertNotIn("figures/publish/f1.svg", (tdir/"design.md").read_text(encoding="utf8"))

    def test_s13_standalone_archive_succeeds_for_reviewed_local_draft_and_rejects_unreviewed(self):
        from test_figure_view import svg
        root, sys_dir, tdir, home, session = self._setup_system_repo("AR18", b"Remote Original A")
        env = {**os.environ, "STORY_REQUIREMENT_SYSTEM_DIR": str(sys_dir), "CLAUDE_CONFIG_DIR": str(home)}
        svg1 = svg()
        svg2 = svg().replace("400", "430")
        svg_local = svg().replace("400", "460")

        def build_local_draft(uid, enable_policy):
            self._set_binding(root, "story-policy", enable_policy)
            self._confirm_ar(root, "AR18", f"{session}#{uid}", env)
            script = r"""
              const auto = utils('automatic-request');
              const pub = utils('design-publication');
              const wb = utils('phase-write-boundary');
              const cfg = JSON.parse(args[0]);
              (async () => {
                const prep = await auto.prepareDesignRequestWithSource({
                  projectRoot, frameworkRoot, blueprintId: 'AR18',
                  sessionRef: cfg.session + '#' + cfg.uid,
                  fixedScale: 'trivial',
                  designIntent: { user_id: cfg.uid, publication: 'local', source: { plugin_id: 'devops', locator: 'AR18' } },
                });
                const rf = path.relative(projectRoot, prep.requestFile).split(path.sep).join('/');
                const runtimeDir = path.join(projectRoot, 'doc', 'reports', 'rt-' + cfg.uid);
                const makeInv = (role, output, guard) => {
                  const id = `${role}-${Date.now()}-${Math.random().toString(16).slice(2,6)}`;
                  const rdir = path.join(runtimeDir, 'phases', role, id); fs.mkdirSync(rdir, { recursive: true });
                  const rep = path.join(rdir, 'report.md'); fs.writeFileSync(rep, output, 'utf8');
                  const postSnapshot = wb.capturePhaseInvocationSnapshot(guard.resolution, guard.options);
                  return {
                    ok: true, started: true, output, invokeId: id, providerSessionId: `sess-${role}`,
                    reportRef: path.relative(projectRoot, rep).split(path.sep).join('/'),
                    preSnapshot: guard.pre, postSnapshot,
                  };
                };
                let writtenLocal = null;
                const author = async (_i, guard) => {
                  const outRoot = path.resolve(projectRoot, guard.storyScope.outputRoot);
                  const pubDir = path.join(outRoot, 'AR', 'figures', 'publish');
                  const locDir = path.join(outRoot, 'AR', 'figures', 'local');
                  const srcDir = path.join(outRoot, 'AR', 'story-src', 'figures');
                  fs.mkdirSync(pubDir, { recursive: true }); fs.mkdirSync(locDir, { recursive: true }); fs.mkdirSync(srcDir, { recursive: true });
                  fs.writeFileSync(path.join(pubDir, 'f1.svg'), cfg.svg1, 'utf8');
                  fs.writeFileSync(path.join(pubDir, 'f2.svg'), cfg.svg2, 'utf8');
                  fs.writeFileSync(path.join(locDir, 'l1.svg'), cfg.svgLocal, 'utf8');
                  fs.writeFileSync(path.join(srcDir, 'f1.svg'), cfg.svg1, 'utf8');
                  fs.writeFileSync(path.join(srcDir, 'f2.svg'), cfg.svg2, 'utf8');
                  fs.writeFileSync(path.join(srcDir, 'l1.svg'), cfg.svgLocal, 'utf8');
                  const storyFile = path.resolve(projectRoot, guard.storyScope.document);
                  fs.mkdirSync(path.dirname(storyFile), { recursive: true });
                  fs.writeFileSync(storyFile, cfg.draft + '\n\n![f1](figures/publish/f1.svg)\n![f2](figures/publish/f2.svg)\n![l1](figures/local/l1.svg)\n', 'utf8');
                  const rel = p => path.relative(projectRoot, p).split(path.sep).join('/');
                  writtenLocal = {
                    doc: guard.storyScope.document,
                    f1: rel(path.join(pubDir, 'f1.svg')), f2: rel(path.join(pubDir, 'f2.svg')), l1: rel(path.join(locDir, 'l1.svg')),
                    s1: rel(path.join(srcDir, 'f1.svg')), s2: rel(path.join(srcDir, 'f2.svg')), sl1: rel(path.join(srcDir, 'l1.svg')),
                  };
                  return makeInv('design-publication-author', JSON.stringify({
                    status: 'ready', document: writtenLocal.doc,
                    resources: [writtenLocal.f1, writtenLocal.f2, writtenLocal.l1],
                    editor_sources: [
                      { resource: writtenLocal.f1, source: writtenLocal.s1 },
                      { resource: writtenLocal.f2, source: writtenLocal.s2 },
                      { resource: writtenLocal.l1, source: writtenLocal.sl1 },
                    ],
                    view_paths: [writtenLocal.f1, writtenLocal.f2],
                  }), guard);
                };
                const verifier = async (_i, guard) => makeInv('design-publication-verifier', JSON.stringify({
                  status: 'ready', findings: [],
                  observations: [
                    { subject: writtenLocal.doc + '#mermaid-1', basis: 'source', evidence: [writtenLocal.doc + '#mermaid-1'], finding: '核对内联 Mermaid 源：A 到 B 方向正确；无显示要求，未实看渲染画面。' },
                    { subject: writtenLocal.f1, basis: 'source', evidence: [writtenLocal.f1, writtenLocal.s1], finding: '核对 f1.svg 与同版图源：主路与正文一致；无显示要求，未实看渲染画面。' },
                    { subject: writtenLocal.f2, basis: 'source', evidence: [writtenLocal.f2, writtenLocal.s2], finding: '核对 f2.svg 与同版图源：次路径与正文一致；无显示要求，未实看渲染画面。' },
                    { subject: writtenLocal.l1, basis: 'source', evidence: [writtenLocal.l1, writtenLocal.sl1], finding: '核对 l1.svg 与同版图源：本地视图与正文一致；无显示要求，未实看渲染画面。' },
                  ],
                }), guard);
                const res = await pub.deliverDesignPublication({ projectRoot, frameworkRoot, blueprintId: 'AR18', requestFile: rf }, 'direct', author, runtimeDir, verifier);
                console.log(JSON.stringify({
                  res, requestFile: rf,
                  pubFile: path.relative(projectRoot, path.join(path.dirname(prep.requestFile), 'publication.json')).split(path.sep).join('/'),
                }));
              })();
            """
            harness = root / "framework" / "harness"
            proc = subprocess.run(
                ["node", "-r", "ts-node/register/transpile-only", "-e",
                 "const [projectRoot, ...args] = process.argv.slice(1);"
                 "const frameworkRoot = projectRoot + '/framework';"
                 "const fs = require('node:fs'), path = require('node:path');"
                 "const utils = name => require('./scripts/utils/' + name + '.ts');\n" + script,
                 str(root), json.dumps({"uid": uid, "session": str(session), "draft": DRAFT, "svg1": svg1, "svg2": svg2, "svgLocal": svg_local})],
                cwd=str(harness), env=env, capture_output=True, text=True, encoding="utf8", timeout=80,
            )
            self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
            return json.loads(proc.stdout.strip().splitlines()[-1])

        # 1) 未审但 local/complete 的稿（未启用 story-policy）：独立归档必须拒绝
        unrev = build_local_draft("m_local_0", False)
        self.assertEqual("local", unrev["res"]["status"], unrev)
        proc_unrev = subprocess.run(
            ["node", CLI, "publish", "--feature", "AR18", "--archive", "--request-file", unrev["requestFile"], "--json"],
            cwd=root, env=env, capture_output=True, text=True, encoding="utf8", timeout=80,
        )
        self.assertNotEqual(0, proc_unrev.returncode)
        self.assertEqual("review_required", json.loads(proc_unrev.stdout)["reason"])
        self.assertEqual(b"Remote Original A", (tdir/"design.md").read_bytes())

        # 2) 已独审的本地稿 + 含未引用发布图的对照稿（在首次上传前从同一远端原件建立）
        rev = build_local_draft("m_local_1", True)
        self.assertEqual("local", rev["res"]["status"])

        def build_with_unreferenced_pub_fig():
            self._set_binding(root, "story-policy", True)
            self._confirm_ar(root, "AR18", f"{session}#m_local_2", env)
            script = r"""
              const auto = utils('automatic-request');
              const pub = utils('design-publication');
              const wb = utils('phase-write-boundary');
              const cfg = JSON.parse(args[0]);
              (async () => {
                const prep = await auto.prepareDesignRequestWithSource({
                  projectRoot, frameworkRoot, blueprintId: 'AR18',
                  sessionRef: cfg.session + '#m_local_2',
                  fixedScale: 'trivial',
                  designIntent: { user_id: 'm_local_2', publication: 'local', source: { plugin_id: 'devops', locator: 'AR18' } },
                });
                const rf = path.relative(projectRoot, prep.requestFile).split(path.sep).join('/');
                const runtimeDir = path.join(projectRoot, 'doc', 'reports', 'rt-unref');
                const makeInv = (role, output, guard) => {
                  const id = `${role}-${Date.now()}-${Math.random().toString(16).slice(2,6)}`;
                  const rdir = path.join(runtimeDir, 'phases', role, id); fs.mkdirSync(rdir, { recursive: true });
                  const rep = path.join(rdir, 'report.md'); fs.writeFileSync(rep, output, 'utf8');
                  const postSnapshot = wb.capturePhaseInvocationSnapshot(guard.resolution, guard.options);
                  return { ok: true, started: true, output, invokeId: id, providerSessionId: `sess-${role}`,
                    reportRef: path.relative(projectRoot, rep).split(path.sep).join('/'),
                    preSnapshot: guard.pre, postSnapshot };
                };
                let writtenUnref = null;
                const author = async (_i, guard) => {
                  const outRoot = path.resolve(projectRoot, guard.storyScope.outputRoot);
                  const pubDir = path.join(outRoot, 'AR', 'figures', 'publish');
                  const srcDir = path.join(outRoot, 'AR', 'story-src', 'figures');
                  fs.mkdirSync(pubDir, { recursive: true });
                  fs.mkdirSync(srcDir, { recursive: true });
                  fs.writeFileSync(path.join(pubDir, 'f1.svg'), cfg.svg1, 'utf8');
                  fs.writeFileSync(path.join(pubDir, 'unref-old.svg'), cfg.svg2, 'utf8');
                  fs.writeFileSync(path.join(srcDir, 'f1.svg'), cfg.svg1, 'utf8');
                  fs.writeFileSync(path.join(srcDir, 'unref-old.svg'), cfg.svg2, 'utf8');
                  const storyFile = path.resolve(projectRoot, guard.storyScope.document);
                  fs.mkdirSync(path.dirname(storyFile), { recursive: true });
                  fs.writeFileSync(storyFile, cfg.draft + '\n\n![f1](figures/publish/f1.svg)\n', 'utf8');
                  const rel = p => path.relative(projectRoot, p).split(path.sep).join('/');
                  writtenUnref = {
                    doc: guard.storyScope.document,
                    f1: rel(path.join(pubDir, 'f1.svg')), unref: rel(path.join(pubDir, 'unref-old.svg')),
                    s1: rel(path.join(srcDir, 'f1.svg')), sunref: rel(path.join(srcDir, 'unref-old.svg')),
                  };
                  return makeInv('design-publication-author', JSON.stringify({
                    status: 'ready', document: writtenUnref.doc,
                    resources: [writtenUnref.f1, writtenUnref.unref],
                    editor_sources: [
                      { resource: writtenUnref.f1, source: writtenUnref.s1 },
                      { resource: writtenUnref.unref, source: writtenUnref.sunref },
                    ],
                    view_paths: [writtenUnref.f1],
                  }), guard);
                };
                const verifier = async (_i, guard) => makeInv('design-publication-verifier', JSON.stringify({
                  status: 'ready', findings: [],
                  observations: [
                    { subject: writtenUnref.doc + '#mermaid-1', basis: 'source', evidence: [writtenUnref.doc + '#mermaid-1'], finding: '核对内联 Mermaid 源：A 到 B 方向正确；无显示要求，未实看渲染画面。' },
                    { subject: writtenUnref.f1, basis: 'source', evidence: [writtenUnref.f1, writtenUnref.s1], finding: '核对 f1.svg 与同版图源：正文引用与图义一致；无显示要求，未实看渲染画面。' },
                    { subject: writtenUnref.unref, basis: 'source', evidence: [writtenUnref.unref, writtenUnref.sunref], finding: '核对 unref-old.svg 与同版图源：图源有效但正文未引用；无显示要求，未实看渲染画面。' },
                  ],
                }), guard);
                await pub.deliverDesignPublication({ projectRoot, frameworkRoot, blueprintId: 'AR18', requestFile: rf }, 'direct', author, runtimeDir, verifier);
                console.log(JSON.stringify({ requestFile: rf }));
              })();
            """
            p = subprocess.run(
                ["node", "-r", "ts-node/register/transpile-only", "-e",
                 "const [projectRoot, ...args] = process.argv.slice(1);"
                 "const frameworkRoot = projectRoot + '/framework';"
                 "const fs = require('node:fs'), path = require('node:path');"
                 "const utils = name => require('./scripts/utils/' + name + '.ts');\n" + script,
                 str(root), json.dumps({"session": str(session), "draft": DRAFT, "svg1": svg1, "svg2": svg2})],
                cwd=str(root / "framework" / "harness"), env=env, capture_output=True, text=True, encoding="utf8", timeout=80,
            )
            self.assertEqual(0, p.returncode, p.stdout + p.stderr)
            return json.loads(p.stdout.strip().splitlines()[-1])["requestFile"]

        unref_rf = build_with_unreferenced_pub_fig()
        proc_unref = subprocess.run(
            ["node", CLI, "publish", "--feature", "AR18", "--archive", "--request-file", unref_rf, "--json"],
            cwd=root, env=env, capture_output=True, text=True, encoding="utf8", timeout=80,
        )
        self.assertNotEqual(0, proc_unref.returncode)
        self.assertEqual("unapproved_attachment", json.loads(proc_unref.stdout)["reason"], proc_unref.stdout)

        req_bytes = (root/rev["requestFile"]).read_bytes()
        pub_bytes = (root/rev["pubFile"]).read_bytes()
        proc_ok = subprocess.run(
            ["node", CLI, "publish", "--feature", "AR18", "--archive", "--request-file", rev["requestFile"], "--json"],
            cwd=root, env=env, capture_output=True, text=True, encoding="utf8", timeout=80,
        )
        self.assertEqual(0, proc_ok.returncode, proc_ok.stdout + proc_ok.stderr)
        out = json.loads(proc_ok.stdout)
        self.assertTrue(out["ok"])
        self.assertEqual("standalone_archive", out["mode"])
        self.assertTrue(out["verified"])
        self.assertEqual(svg1.encode("utf8"), (tdir/"attachments/f1.svg").read_bytes())
        self.assertEqual(svg2.encode("utf8"), (tdir/"attachments/f2.svg").read_bytes())
        self.assertFalse((tdir/"attachments/l1.svg").exists())
        self.assertEqual(req_bytes, (root/rev["requestFile"]).read_bytes())
        self.assertEqual(pub_bytes, (root/rev["pubFile"]).read_bytes())
        # 幂等重跑不再重复写
        proc_again = subprocess.run(
            ["node", CLI, "publish", "--feature", "AR18", "--archive", "--request-file", rev["requestFile"], "--json"],
            cwd=root, env=env, capture_output=True, text=True, encoding="utf8", timeout=80,
        )
        self.assertEqual(0, proc_again.returncode, proc_again.stdout + proc_again.stderr)
        self.assertTrue(json.loads(proc_again.stdout).get("reused"))

        # 3) 审后改正文或同名换图：必须被拒
        story_abs = root / rev["res"]["document"]
        orig_story = story_abs.read_bytes()
        story_abs.write_bytes(orig_story + b"\npost-review edit\n")
        proc_edited = subprocess.run(
            ["node", CLI, "publish", "--feature", "AR18", "--archive", "--request-file", rev["requestFile"], "--json"],
            cwd=root, env=env, capture_output=True, text=True, encoding="utf8", timeout=80,
        )
        self.assertNotEqual(0, proc_edited.returncode)
        self.assertEqual("review_required", json.loads(proc_edited.stdout)["reason"])
        story_abs.write_bytes(orig_story)

        f1_abs = story_abs.parent / "figures" / "publish" / "f1.svg"
        orig_f1 = f1_abs.read_bytes()
        f1_abs.write_text(svg1.replace("400", "499"), encoding="utf8")
        proc_swapped = subprocess.run(
            ["node", CLI, "publish", "--feature", "AR18", "--archive", "--request-file", rev["requestFile"], "--json"],
            cwd=root, env=env, capture_output=True, text=True, encoding="utf8", timeout=80,
        )
        self.assertNotEqual(0, proc_swapped.returncode)
        self.assertEqual("review_required", json.loads(proc_swapped.stdout)["reason"])
        f1_abs.write_bytes(orig_f1)

        # 4) R01: --request-file 指向 AR18 但命令授权目标是 AR99，必须在访问渠道前以 request_target_mismatch 拒绝
        proc_wrong_target = subprocess.run(
            ["node", CLI, "publish", "--feature", "AR99", "--archive", "--request-file", rev["requestFile"], "--json"],
            cwd=root, env=env, capture_output=True, text=True, encoding="utf8", timeout=80,
        )
        self.assertNotEqual(0, proc_wrong_target.returncode)
        wrong_out = json.loads(proc_wrong_target.stdout)
        self.assertEqual("request_target_mismatch", wrong_out.get("error", {}).get("rule") or wrong_out.get("reason"))
        self.assertFalse((sys_dir / "AR99").exists())

        # 5) R02: AR/figures/publish/ 审后新增旧图也被拦下
        stale_fig = story_abs.parent / "figures" / "publish" / "stale.svg"
        stale_fig.write_text(svg1, encoding="utf8")
        proc_stale = subprocess.run(
            ["node", CLI, "publish", "--feature", "AR18", "--archive", "--request-file", rev["requestFile"], "--json"],
            cwd=root, env=env, capture_output=True, text=True, encoding="utf8", timeout=80,
        )
        self.assertNotEqual(0, proc_stale.returncode)
        stale_fig.unlink()

        # 6) R01/R02: 远端在审稿后发生第三方改稿 -> version_conflict；错误 selection_sha256 -> selection_mismatch；
        # 显式 --selection-sha256 + --confirm-remote 才允许覆盖，且读回使用渠道实证 reference_evidence
        (tdir / "design.md").write_bytes(b"Third-Party Remote Edit V2")
        proc_drift = subprocess.run(
            ["node", CLI, "publish", "--feature", "AR18", "--archive", "--request-file", rev["requestFile"], "--json"],
            cwd=root, env=env, capture_output=True, text=True, encoding="utf8", timeout=80,
        )
        self.assertNotEqual(0, proc_drift.returncode)
        drift_out = json.loads(proc_drift.stdout)
        self.assertEqual("version_conflict", drift_out["reason"])
        self.assertEqual(b"Third-Party Remote Edit V2", (tdir / "design.md").read_bytes())

        st_proc = subprocess.run(
            ["node", CLI, "publish", "--feature", "AR18", "--status", "--request-file", rev["requestFile"], "--json"],
            cwd=root, env=env, capture_output=True, text=True, encoding="utf8", timeout=80,
        )
        self.assertEqual(0, st_proc.returncode, st_proc.stdout + st_proc.stderr)
        st_out = json.loads(st_proc.stdout)
        sel_sha = st_out["candidates"][0]["selection_sha256"]
        self.assertRegex(sel_sha, r"^[0-9a-f]{64}$")
        proc_bad_sel = subprocess.run(
            ["node", CLI, "publish", "--feature", "AR18", "--archive", "--request-file", rev["requestFile"],
             "--selection-sha256", "0" * 64, "--json"],
            cwd=root, env=env, capture_output=True, text=True, encoding="utf8", timeout=80,
        )
        self.assertNotEqual(0, proc_bad_sel.returncode)
        self.assertEqual("selection_mismatch", json.loads(proc_bad_sel.stdout)["reason"])

        # R01: 含受管附件时仅传 --sha256 而不传 --selection-sha256 必须拒绝（selection_required）
        story_sha_hex = hashlib.sha256(orig_story).hexdigest()
        proc_only_sha = subprocess.run(
            ["node", CLI, "publish", "--feature", "AR18", "--archive", "--request-file", rev["requestFile"],
             "--sha256", story_sha_hex, "--json"],
            cwd=root, env=env, capture_output=True, text=True, encoding="utf8", timeout=80,
        )
        self.assertNotEqual(0, proc_only_sha.returncode)
        self.assertEqual("selection_required", json.loads(proc_only_sha.stdout)["reason"], proc_only_sha.stdout)

        # R01: 显式 --confirm-remote 指向另一版本即使远端回到旧基线也不得放行覆盖
        stale_confirm = {"revision": "sha256:" + ("1" * 64), "sha256": "1" * 64}
        proc_bad_confirm = subprocess.run(
            ["node", CLI, "publish", "--feature", "AR18", "--archive", "--request-file", rev["requestFile"],
             "--selection-sha256", sel_sha, "--confirm-remote", json.dumps(stale_confirm), "--json"],
            cwd=root, env=env, capture_output=True, text=True, encoding="utf8", timeout=80,
        )
        self.assertNotEqual(0, proc_bad_confirm.returncode)
        self.assertEqual("version_conflict", json.loads(proc_bad_confirm.stdout)["reason"], proc_bad_confirm.stdout)

        proc_confirm = subprocess.run(
            ["node", CLI, "publish", "--feature", "AR18", "--archive", "--request-file", rev["requestFile"],
             "--selection-sha256", sel_sha, "--confirm-remote", json.dumps(drift_out["remote_version"]), "--json"],
            cwd=root, env=env, capture_output=True, text=True, encoding="utf8", timeout=80,
        )
        self.assertEqual(0, proc_confirm.returncode, proc_confirm.stdout + proc_confirm.stderr)
        confirm_out = json.loads(proc_confirm.stdout)
        self.assertTrue(confirm_out["ok"])
        ref_ev = confirm_out["readback"].get("reference_evidence", "")
        self.assertTrue(ref_ev and "resolved" in ref_ev and "attachments/f1.svg" in ref_ev, confirm_out["readback"])

        # R07: end_target.story_submitted 逐件核对附件，远端删掉 f2.svg 时即使正文一致也必须报错
        with unittest.mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": str(home)}):
            obs_sub = end_target.observe_native(
                root, "", (), feature="AR18", publication_requests=(rev["requestFile"],), story_initiated=True,
            )
        pub_sub = obs_sub.get("story_publication")
        self.assertEqual([], end_target.story_submitted(root, "doc/features", "AR18", sys_dir, story_build=CLI, native_publication=pub_sub))
        f2_remote = tdir / "attachments" / "f2.svg"
        f2_bytes = f2_remote.read_bytes()
        f2_remote.unlink()
        missing_att = end_target.story_submitted(root, "doc/features", "AR18", sys_dir, story_build=CLI, native_publication=pub_sub)
        self.assertTrue(any("f2.svg" in m for m in missing_att), missing_att)
        f2_remote.write_bytes(f2_bytes)

        # 7) R03: 直接稿的实际 output_root 对 status / view / publish --restore 贯通，恢复不改本地稿
        p_st_cli = subprocess.run(
            ["node", CLI, "status", "--feature", "AR18", "--request-file", rev["requestFile"], "--json"],
            cwd=root, env=env, capture_output=True, text=True, encoding="utf8", timeout=80,
        )
        self.assertEqual(0, p_st_cli.returncode, p_st_cli.stdout + p_st_cli.stderr)
        st_cli = json.loads(p_st_cli.stdout)
        self.assertTrue(st_cli["story"])
        self.assertEqual(rev["res"]["document"], st_cli["story_path"])

        p_view_cli = subprocess.run(
            ["node", CLI, "view", "--feature", "AR18", "--request-file", rev["requestFile"], "--mode", "status", "--json"],
            cwd=root, env=env, capture_output=True, text=True, encoding="utf8", timeout=80,
        )
        self.assertEqual(0, p_view_cli.returncode, p_view_cli.stdout + p_view_cli.stderr)
        self.assertEqual(st_cli["output_root"], json.loads(p_view_cli.stdout)["feature_dir"])

        p_restore = subprocess.run(
            ["node", CLI, "publish", "--feature", "AR18", "--restore", "--request-file", rev["requestFile"],
             "--archive-id", confirm_out["archive_id"], "--json"],
            cwd=root, env=env, capture_output=True, text=True, encoding="utf8", timeout=80,
        )
        self.assertEqual(0, p_restore.returncode, p_restore.stdout + p_restore.stderr)
        self.assertEqual(b"Third-Party Remote Edit V2", (tdir / "design.md").read_bytes())
        self.assertEqual(orig_story, story_abs.read_bytes())

        # 8) R16: 缺少渠道适配器时 archive-story.mjs 返回 adapter_missing，不误报 write_state_unknown
        adapter_file = root / "doc/extensions/devops/adapters/scripts/archive.js"
        adapter_backup = adapter_file.read_bytes()
        adapter_file.unlink()
        try:
            p_missing = subprocess.run(
                ["node", "doc/extensions/devops/base/hooks/blueprint/archive-story.mjs"],
                cwd=root, env=env,
                input=json.dumps({
                    "project_root": str(root), "output_root": st_cli["output_root"],
                    "receipt_path": str(Path(rev["requestFile"]).parent / "missing.receipt.json").replace("\\", "/"),
                    "recover_only": False, "locator": "AR18", "subject_id": "AR18",
                    "request_file": rev["requestFile"],
                    "basis": {"kind": "trivial", "sha256": "a" * 64},
                    "document": {"path": rev["res"]["document"], "sha256": hashlib.sha256(orig_story).hexdigest()},
                    "attachments": [],
                    "baseline": {"revision": "r1", "sha256": "b" * 64},
                }),
                capture_output=True, text=True, encoding="utf8", timeout=80,
            )
            self.assertEqual(0, p_missing.returncode, p_missing.stderr)
            self.assertEqual("adapter_missing", json.loads(p_missing.stdout)["reason"])
        finally:
            adapter_file.write_bytes(adapter_backup)

    def test_s16_public_publication_status_ref_evidence_error_and_blueprint_admission(self):
        """S16：蓝图准入三态区分、#fragment 整文件摘要、引用证据异常不吞错与 [text][ref] 识别、M-5 公开 --publication-status 接线与换图阻断。"""
        from test_figure_view import svg
        from test_knowledge_task import BLUEPRINT
        import yaml

        root, sys_dir, tdir, home, session = self._setup_system_repo("AR19", b"Remote Original S16")
        env = {**os.environ, "STORY_REQUIREMENT_SYSTEM_DIR": str(sys_dir), "CLAUDE_CONFIG_DIR": str(home)}
        svg1 = svg()
        self._set_binding(root, "story-policy", True)
        self._confirm_ar(root, "AR19", f"{session}#m_local_1", env)

        # 1) 建立带 [图1][fig1] 引用式链接的已审本地稿
        harness = root / "framework" / "harness"
        build_script = r"""
          const auto = utils('automatic-request');
          const pub = utils('design-publication');
          const wb = utils('phase-write-boundary');
          const cfg = JSON.parse(args[0]);
          (async () => {
            const prep = await auto.prepareDesignRequestWithSource({
              projectRoot, frameworkRoot, blueprintId: 'AR19',
              sessionRef: cfg.session + '#m_local_1',
              fixedScale: 'trivial',
              designIntent: { user_id: 'm_local_1', publication: 'local', source: { plugin_id: 'devops', locator: 'AR19' } },
            });
            const rf = path.relative(projectRoot, prep.requestFile).split(path.sep).join('/');
            const runtimeDir = path.join(projectRoot, 'doc', 'reports', 'rt-s16');
            const makeInv = (role, output, guard) => {
              const id = `${role}-${Date.now()}-${Math.random().toString(16).slice(2,6)}`;
              const rdir = path.join(runtimeDir, 'phases', role, id); fs.mkdirSync(rdir, { recursive: true });
              const rep = path.join(rdir, 'report.md'); fs.writeFileSync(rep, output, 'utf8');
              const postSnapshot = wb.capturePhaseInvocationSnapshot(guard.resolution, guard.options);
              return { ok: true, started: true, output, invokeId: id, providerSessionId: `sess-${role}`,
                reportRef: path.relative(projectRoot, rep).split(path.sep).join('/'),
                preSnapshot: guard.pre, postSnapshot };
            };
            let w = null;
            const author = async (_i, guard) => {
              const outRoot = path.resolve(projectRoot, guard.storyScope.outputRoot);
              const pubDir = path.join(outRoot, 'AR', 'figures', 'publish');
              const srcDir = path.join(outRoot, 'AR', 'story-src', 'figures');
              fs.mkdirSync(pubDir, { recursive: true }); fs.mkdirSync(srcDir, { recursive: true });
              fs.writeFileSync(path.join(pubDir, 'f1.svg'), cfg.svg1, 'utf8');
              fs.writeFileSync(path.join(srcDir, 'f1.svg'), cfg.svg1, 'utf8');
              const storyFile = path.resolve(projectRoot, guard.storyScope.document);
              fs.mkdirSync(path.dirname(storyFile), { recursive: true });
              fs.writeFileSync(storyFile, cfg.draft + '\n\n参考图如下：![主流程][fig1]\n\n[fig1]: figures/publish/f1.svg\n', 'utf8');
              const rel = p => path.relative(projectRoot, p).split(path.sep).join('/');
              w = { doc: guard.storyScope.document, f1: rel(path.join(pubDir, 'f1.svg')), s1: rel(path.join(srcDir, 'f1.svg')) };
              return makeInv('design-publication-author', JSON.stringify({
                status: 'ready', document: w.doc,
                resources: [w.f1],
                editor_sources: [{ resource: w.f1, source: w.s1 }],
                view_paths: [w.f1],
              }), guard);
            };
            const verifier = async (_i, guard) => makeInv('design-publication-verifier', JSON.stringify({
              status: 'ready', findings: [],
              observations: [
                { subject: w.doc + '#mermaid-1', basis: 'source', evidence: [w.doc + '#mermaid-1'], finding: '核对 Mermaid 源正确。' },
                { subject: w.f1, basis: 'source', evidence: [w.f1, w.s1], finding: '核对 f1.svg 与同版图源正确。' },
              ],
            }), guard);
            const res = await pub.deliverDesignPublication({ projectRoot, frameworkRoot, blueprintId: 'AR19', requestFile: rf }, 'direct', author, runtimeDir, verifier);
            console.log(JSON.stringify({ res, requestFile: rf, f1: w.f1, doc: w.doc }));
          })();
        """
        p_build = subprocess.run(
            ["node", "-r", "ts-node/register/transpile-only", "-e",
             "const [projectRoot, ...args] = process.argv.slice(1);"
             "const frameworkRoot = projectRoot + '/framework';"
             "const fs = require('node:fs'), path = require('node:path');"
             "const utils = name => require('./scripts/utils/' + name + '.ts');\n" + build_script,
             str(root), json.dumps({"session": str(session), "draft": DRAFT, "svg1": svg1})],
            cwd=str(harness), env=env, capture_output=True, text=True, encoding="utf8", timeout=80,
        )
        self.assertEqual(0, p_build.returncode, p_build.stdout + p_build.stderr)
        built = json.loads(p_build.stdout.strip().splitlines()[-1])
        self.assertEqual("local", built["res"]["status"], built)
        rf = built["requestFile"]
        doc_abs = root / built["doc"]
        f1_abs = root / built["f1"]

        # 2) M-5 公开 --publication-status 同版通过 & [text][ref] 引用式资源被 storyRequiresArchiveReferenceEvidence 准确识别
        fa_url = (root / "doc/extensions/devops/base/hooks/shared/framework-access.mjs").resolve().as_uri()
        p_ok_probe = subprocess.run(
            ["node", "--input-type=module", "-e",
             "const fa = await import(process.argv[1]);"
             "const root = process.argv[2], rf = process.argv[3];"
             "const m = fa.readManagedDesignRequest(root, { blueprintId: 'AR19', requestFile: rf });"
             "const ps = fa.readPublicPublicationStatus(root, { requestFile: rf, blueprintId: 'AR19', fresh: true });"
             "console.log(JSON.stringify({ reqRef: m.requires_reference_evidence, refErr: m.reference_evidence_error, ps }));",
             fa_url, str(root), rf],
            cwd=root, env=env, capture_output=True, text=True, encoding="utf8", timeout=60,
        )
        self.assertEqual(0, p_ok_probe.returncode, p_ok_probe.stdout + p_ok_probe.stderr)
        ok_probe = json.loads(p_ok_probe.stdout)
        self.assertTrue(ok_probe["reqRef"], "引用式链接 [主流程][fig1] 必须被识别为需要引用证据")
        self.assertIsNone(ok_probe["refErr"])
        self.assertTrue(ok_probe["ps"]["ok"], ok_probe["ps"])
        self.assertTrue(ok_probe["ps"]["publication"]["review"]["required"])
        self.assertTrue(ok_probe["ps"]["publication"]["review"]["current"])
        self.assertTrue(ok_probe["ps"]["publication"]["complete"])

        p_chk_ok = subprocess.run(
            ["node", CLI, "check", "--feature", "AR19", "--request-file", rf, "--json"],
            cwd=root, env=env, capture_output=True, text=True, encoding="utf8", timeout=80,
        )
        chk_ok = json.loads(p_chk_ok.stdout)
        self.assertTrue(chk_ok["host_review_verified"], chk_ok)
        self.assertTrue(chk_ok["host_accepted"], chk_ok)

        # 3) 同名图换版（历史 review.verdict 仍为 ready 但 review.current 变为 false）-> 独立归档阻断、check 标未通过
        orig_f1 = f1_abs.read_bytes()
        f1_abs.write_text(svg1.replace("400", "460"), encoding="utf8")
        try:
            p_pub_chg = subprocess.run(
                ["node", CLI, "publish", "--feature", "AR19", "--archive", "--request-file", rf, "--json"],
                cwd=root, env=env, capture_output=True, text=True, encoding="utf8", timeout=80,
            )
            self.assertNotEqual(0, p_pub_chg.returncode, p_pub_chg.stdout)
            pub_chg = json.loads(p_pub_chg.stdout)
            self.assertEqual("review_required", pub_chg["reason"], pub_chg)
            self.assertEqual(b"Remote Original S16", (tdir / "design.md").read_bytes(), "换图未重审严禁外写远端")

            p_chk_chg = subprocess.run(
                ["node", CLI, "check", "--feature", "AR19", "--request-file", rf, "--json"],
                cwd=root, env=env, capture_output=True, text=True, encoding="utf8", timeout=80,
            )
            chk_chg = json.loads(p_chk_chg.stdout)
            self.assertEqual("ready", chk_chg["host_review_status"], chk_chg)
            self.assertFalse(chk_chg["host_review_verified"], chk_chg)
        finally:
            f1_abs.write_bytes(orig_f1)

        # 4) 归档前篡改磁盘 AR/story.md 触发 storyRequiresArchiveReferenceEvidence 异常 -> 返回 null + error（严禁吞错为 false）且阻断归档
        orig_doc = doc_abs.read_bytes()
        doc_abs.write_bytes(orig_doc + b"\n# tampered before archive\n")
        try:
            p_err_probe = subprocess.run(
                ["node", "--input-type=module", "-e",
                 "const fa = await import(process.argv[1]);"
                 "const m = fa.readManagedDesignRequest(process.argv[2], { blueprintId: 'AR19', requestFile: process.argv[3] });"
                 "console.log(JSON.stringify({ reqRef: m.requires_reference_evidence, refErr: m.reference_evidence_error }));",
                 fa_url, str(root), rf],
                cwd=root, env=env, capture_output=True, text=True, encoding="utf8", timeout=60,
            )
            self.assertEqual(0, p_err_probe.returncode, p_err_probe.stderr)
            err_probe = json.loads(p_err_probe.stdout)
            self.assertIsNone(err_probe["reqRef"], "异常绝不可吞错成 false")
            self.assertTrue(err_probe["refErr"], err_probe)

            p_pub_tamper = subprocess.run(
                ["node", CLI, "publish", "--feature", "AR19", "--archive", "--request-file", rf, "--json"],
                cwd=root, env=env, capture_output=True, text=True, encoding="utf8", timeout=80,
            )
            self.assertNotEqual(0, p_pub_tamper.returncode)
            self.assertIn(json.loads(p_pub_tamper.stdout)["reason"], ("review_required", "reference_evidence_unverified"))
            self.assertEqual(b"Remote Original S16", (tdir / "design.md").read_bytes())
        finally:
            doc_abs.write_bytes(orig_doc)

        # 5) 损坏 request.json -> readPublicPublicationStatus 返回 ok:false, status:'FAIL'
        req_abs = root / rf
        orig_req = req_abs.read_bytes()
        req_abs.write_text("{corrupt-json", encoding="utf8")
        try:
            p_fail_ps = subprocess.run(
                ["node", "--input-type=module", "-e",
                 "const fa = await import(process.argv[1]);"
                 "console.log(JSON.stringify(fa.readPublicPublicationStatus(process.argv[2], { requestFile: process.argv[3], fresh: true })));",
                 fa_url, str(root), rf],
                cwd=root, env=env, capture_output=True, text=True, encoding="utf8", timeout=60,
            )
            self.assertEqual(0, p_fail_ps.returncode, p_fail_ps.stderr)
            fail_ps = json.loads(p_fail_ps.stdout)
            self.assertFalse(fail_ps["ok"], fail_ps)
            self.assertEqual("FAIL", fail_ps["status"], fail_ps)
        finally:
            req_abs.write_bytes(orig_req)

        # 6) readBlueprint 三态准入（已准入完整蓝图=true、未评审完整蓝图=false、合法短蓝图=null 且 delivery 不误判 not_admitted）与 #fragment 整文件摘要
        note_abs = root / "doc/s16-frag-note.md"
        note_bytes = "# 外部规约\n\n关键条款：单日限额 200 元。\n".encode("utf8")
        note_abs.write_bytes(note_bytes)
        note_sha = "sha256:" + hashlib.sha256(note_bytes).hexdigest()

        bp_path = root / "doc/features" / BLUEPRINT / "blueprint/component-blueprint.yaml"
        bp_orig_text = bp_path.read_text(encoding="utf8")

        # 补齐 module-catalog 并以宿主原生指纹计算一份真实零 BLOCKER 已准入完整蓝图（保留原未对齐夹具用于反证假 pass）
        shutil.copy2(REPO_ROOT / "demo/doc/module-catalog.yaml", root / "doc/module-catalog.yaml")
        p_fp = subprocess.run(
            ["node", "-r", "ts-node/register/transpile-only", "-e",
             "const [projectRoot, bpId] = process.argv.slice(1);"
             "const check = require('./scripts/check-component-blueprint.ts');"
             "const fs = require('node:fs'), path = require('node:path'), YAML = require('yaml');"
             "const bpFile = path.join(projectRoot, 'doc/features', bpId, 'blueprint/component-blueprint.yaml');"
             "const res = check.checkCanonicalComponentBlueprint(projectRoot, bpId, {});"
             "const fpIssue = (res.issues || []).find(i => i.id === 'blueprint_source_fingerprint_mismatch');"
             "const m = fpIssue && String(fpIssue.message || '').match(/computed=(sha256:[0-9a-f]{64})/);"
             "const bp = YAML.parse(fs.readFileSync(bpFile, 'utf8'));"
             "if (m) bp.source_fingerprint = m[1];"
             "fs.writeFileSync(bpFile, YAML.stringify(bp), 'utf8');"
             "console.log(JSON.stringify({ updated: Boolean(m), fp: bp.source_fingerprint }));",
             str(root), BLUEPRINT],
            cwd=str(harness), env=env, capture_output=True, text=True, encoding="utf8", timeout=60,
        )
        self.assertEqual(0, p_fp.returncode, p_fp.stdout + p_fp.stderr)

        # 构造一份移除 review_summary.admission 的未评审完整蓝图，并附含合法/缺失 #fragment 的工程文件引用核整文件摘要
        unrev_bp = yaml.safe_load(bp_orig_text)
        unrev_bp["blueprint_id"] = "bp-unreviewed"
        unrev_bp.get("review_summary", {}).pop("admission", None)
        unrev_bp.setdefault("discovery", {}).setdefault("conflicts", []).append({
            "sources": ["doc/s16-frag-note.md#关键条款", "doc/s16-frag-note.md#不存在片段"],
        })
        unrev_bp_path = root / "doc/features/bp-unreviewed/blueprint/component-blueprint.yaml"
        unrev_bp_path.parent.mkdir(parents=True, exist_ok=True)
        unrev_bp_path.write_text(yaml.safe_dump(unrev_bp, allow_unicode=True, sort_keys=False), encoding="utf8")

        p_bp_probe = subprocess.run(
            ["node", "--input-type=module", "-e",
             "const fa = await import(process.argv[1]);"
             "const root = process.argv[2], bpId = process.argv[3];"
             "const fullOk = fa.readBlueprint(root, bpId, 'delivery');"
             "const fullUnrev = fa.readBlueprint(root, 'bp-unreviewed', 'delivery');"
             "const pf = fullUnrev.source_index.projectFiles.find(x => x.path === 'doc/s16-frag-note.md');"
             "const badFrag = fullUnrev.source_index.problems.some(p => p.includes('#不存在片段'));"
             "console.log(JSON.stringify({"
             "  fullOk: { status: fullOk.status, admitted: fullOk.admitted, blocking: fullOk.blocking_issues, adm: fullOk.admission_status },"
             "  fullUnrev: { status: fullUnrev.status, admitted: fullUnrev.admitted, blocking: fullUnrev.blocking_issues, adm: fullUnrev.admission_status },"
             "  pf, badFrag"
             "}));",
             fa_url, str(root), BLUEPRINT],
            cwd=root, env=env, capture_output=True, text=True, encoding="utf8", timeout=60,
        )
        self.assertEqual(0, p_bp_probe.returncode, p_bp_probe.stdout + p_bp_probe.stderr)
        bp_probe = json.loads(p_bp_probe.stdout)
        self.assertEqual({"status": "ok", "admitted": True, "blocking": 0, "adm": "pass"}, bp_probe["fullOk"])
        self.assertEqual("not_admitted", bp_probe["fullUnrev"]["status"])
        self.assertIs(False, bp_probe["fullUnrev"]["admitted"])
        self.assertGreater(bp_probe["fullUnrev"]["blocking"], 0)
        self.assertIsNotNone(bp_probe["pf"], bp_probe)
        self.assertEqual(note_sha, bp_probe["pf"]["sha256"], "#fragment 必须返回整文件 sha256 而非片段哈希")
        self.assertTrue(bp_probe["badFrag"], "缺失 #fragment 必须记录解析失败问题")

        # 6b) 合法小型/短蓝图（compact-blueprint.yaml，无 review_summary.admission）-> admitted===null, delivery 不误判 not_admitted, story-cli status 不谎报 design_admitted=true
        compact_sess = home / "projects/compact-s16.jsonl"
        compact_sess.write_text(json.dumps({
            "type": "user", "uuid": "c1", "sessionId": "compact-s16", "cwd": str(root),
            "timestamp": "2026-12-22T10:00:00Z",
            "message": {"role": "user", "content": "修改标题文案为空时兜底默认标题，按小型档执行"},
        }, ensure_ascii=False) + "\n", encoding="utf8")
        p_compact = subprocess.run(
            ["node", "-r", "ts-node/register/transpile-only", "-e",
             "const [projectRoot, sessPath, faUrl] = process.argv.slice(1);"
             "const frameworkRoot = projectRoot + '/framework';"
             "const fs = require('node:fs'), path = require('node:path'), YAML = require('yaml');"
             "const utils = n => require('./scripts/utils/' + n + '.ts');"
             "(async () => {"
             "  const feat = 'compact-s16';"
             "  const prep = await utils('automatic-request').prepareDesignRequestWithSource({"
             "    projectRoot, frameworkRoot, blueprintId: feat, sessionRef: sessPath + '#c1',"
             "    designIntent: { user_id: 'c1', publication: 'local' }"
             "  });"
             "  if (prep.originGap) throw new Error(prep.originGap);"
             "  const reqRel = path.relative(projectRoot, prep.requestFile).split(path.sep).join('/');"
             "  const bp = YAML.parse(fs.readFileSync(path.join(frameworkRoot, 'harness/schemas/examples/compact-blueprint.yaml'), 'utf8'));"
             "  bp.blueprint_id = feat;"
             "  const item = prep.currentScopeItems[0];"
             "  bp.discovery.inputs.current_scope_items = prep.currentScopeItems;"
             "  bp.discovery.requirement_traceability[0].item_id = item.item_id;"
             "  bp.design_views[0].nodes[0].provenance.source_ref = item.source_ref;"
             "  bp.source_fingerprint = utils('blueprint-discovery').fingerprintBlueprintSources(bp);"
             "  const bpFile = path.join(projectRoot, 'doc/features', feat, 'blueprint/component-blueprint.yaml');"
             "  fs.mkdirSync(path.dirname(bpFile), { recursive: true });"
             "  fs.writeFileSync(bpFile, YAML.stringify(bp), 'utf8');"
             "  const fa = await import(faUrl);"
             "  const res = fa.readBlueprint(projectRoot, feat, 'delivery', null, { requestFile: reqRel });"
             "  console.log(JSON.stringify({ reqRel, status: res.status, admitted: res.admitted, blocking: res.blocking_issues, adm: res.admission_status, issues: res.issues }));"
             "})().catch(e => { console.error(e); process.exitCode = 1; });",
             str(root), str(compact_sess), fa_url],
            cwd=str(harness), env=env, capture_output=True, text=True, encoding="utf8", timeout=80,
        )
        self.assertEqual(0, p_compact.returncode, p_compact.stdout + p_compact.stderr)
        comp_out = json.loads(p_compact.stdout.strip().splitlines()[-1])
        self.assertEqual("ok", comp_out["status"], comp_out)
        self.assertIsNone(comp_out["admitted"], "合法短蓝图无 review_summary.admission 时 admitted 必须为 null")
        self.assertEqual(0, comp_out["blocking"])
        self.assertIsNone(comp_out["adm"])

        p_st_comp = subprocess.run(
            ["node", CLI, "status", "--feature", "compact-s16", "--request-file", comp_out["reqRel"], "--json"],
            cwd=root, env=env, capture_output=True, text=True, encoding="utf8", timeout=60,
        )
        self.assertEqual(0, p_st_comp.returncode, p_st_comp.stdout + p_st_comp.stderr)
        st_comp = json.loads(p_st_comp.stdout)
        self.assertIsNot(True, st_comp.get("design_admitted"), f"短蓝图 status 不得谎报 design_admitted=true：{st_comp}")

    def test_s23_decision_tracing_removed_branch_swapped_figure_and_omitted_constraint(self):
        """S23：同一决定在原件/蓝图/人读稿/图源三对照——移除分支与错换图退回作者修订，蓝图漏登适用约束上交原责任方（needs_owner）。"""
        from ext_workspace import git_init_excluding_framework
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "proj"
            consumer(root)
            git_init_excluding_framework(root)
            self._set_binding(root, "story-policy", True)
            home = Path(tmp) / "host"
            session = home / "projects/s23-trace.jsonl"
            session.parent.mkdir(parents=True)
            session.write_text(
                "\n".join(json.dumps({
                    "type": "user", "uuid": uid, "sessionId": "s23-trace", "cwd": str(root),
                    "timestamp": f"2026-12-24T03:0{idx}:00Z",
                    "message": {"role": "user", "content": msg},
                }, ensure_ascii=False) for idx, (uid, msg) in enumerate((
                    ("u_branch", "按特别简单流程处理 AR23101，交本地 Story：取消分支必须停在原页并保留草稿。"),
                    ("u_fig", "按特别简单流程处理 AR23102，交本地 Story：流程图需与正文一致。"),
                    ("u_owner", "按特别简单流程处理 AR23103，交本地 Story：按项目安全约束决定脱敏范围。"),
                ))) + "\n",
                encoding="utf8",
            )
            with patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": str(home)}):
                res = native(root, r"""
                  const api = utils("automatic-request");
                  const pub = utils("design-publication");
                  const pwb = utils("phase-write-boundary");
                  const runtimeDir = path.join(projectRoot, "doc/reports/s23-rt");
                  const writeRep = (role, id, obj) => {
                    const p = path.join(runtimeDir, "phases", role, id, "report.md");
                    fs.mkdirSync(path.dirname(p), { recursive: true });
                    const txt = typeof obj === "string" ? obj : JSON.stringify(obj);
                    fs.writeFileSync(p, txt, "utf8");
                    return path.relative(projectRoot, p).split(path.sep).join("/");
                  };
                  (async () => {
                    // 1) 移除一个分支：初稿缺“取消分支”，独审退回作者（needs_revision / counterexample），作者补齐后独审放行 local（不找原责任方）
                    const p1 = await api.prepareDesignRequestWithSource({
                      projectRoot, frameworkRoot, blueprintId: "AR23101", sessionRef: args[0] + "#u_branch",
                      designIntent: { user_id: "u_branch", publication: "local" },
                    });
                    const rf1 = path.relative(projectRoot, p1.requestFile).split(path.sep).join("/");
                    let a1 = 0, v1 = 0;
                    const resBranch = await pub.deliverDesignPublication(
                      { projectRoot, frameworkRoot, blueprintId: "AR23101", requestFile: rf1 },
                      "direct",
                      async (_ins, g) => {
                        a1++;
                        const docAbs = path.join(projectRoot, g.resolution.domains[0].path);
                        fs.mkdirSync(path.dirname(docAbs), { recursive: true });
                        fs.writeFileSync(docAbs, a1 === 1 ? args[1] : args[1] + "\n取消分支：停留原页并保留草稿。\n", "utf8");
                        const out = '{"status":"ready"}';
                        return { ok: true, started: true, invokeId: "b-a" + a1, providerSessionId: "s-a1",
                          reportRef: writeRep("design-publication-author", "b-a" + a1, out), output: out,
                          preSnapshot: g.pre, postSnapshot: pwb.capturePhaseInvocationSnapshot(g.resolution, g.options) };
                      },
                      runtimeDir,
                      async (_ins, g) => {
                        v1++;
                        const docRel = g.storyScope.document;
                        const text = fs.readFileSync(path.join(projectRoot, docRel), "utf8");
                        const hasCancel = text.includes("取消分支");
                        const verdict = hasCancel
                          ? { status: "ready", findings: [], observations: [{ subject: docRel + "#mermaid-1", basis: "source", evidence: [docRel + "#mermaid-1"], finding: "核对图源分支与取消路径一致；无视觉能力，未目视。" }] }
                          : { status: "needs_owner", findings: [{ kind: "counterexample", problem: "第5章移除取消分支，与原话不符", evidence: [docRel + "#5"], close_condition: "补齐取消分支去向" }] };
                        const out = JSON.stringify(verdict);
                        return { ok: true, started: true, invokeId: "b-v" + v1, providerSessionId: "s-v1",
                          reportRef: writeRep("design-publication-verifier", "b-v" + v1, out), output: out,
                          preSnapshot: g.pre, postSnapshot: pwb.capturePhaseInvocationSnapshot(g.resolution, g.options) };
                      },
                    );

                    // 2) 替换一张不匹配图源的图：独审检出图源与正文矛盾并退作者改图后通过
                    const p2 = await api.prepareDesignRequestWithSource({
                      projectRoot, frameworkRoot, blueprintId: "AR23102", sessionRef: args[0] + "#u_fig",
                      designIntent: { user_id: "u_fig", publication: "local" },
                    });
                    const rf2 = path.relative(projectRoot, p2.requestFile).split(path.sep).join("/");
                    let a2 = 0, v2 = 0;
                    const resFig = await pub.deliverDesignPublication(
                      { projectRoot, frameworkRoot, blueprintId: "AR23102", requestFile: rf2 },
                      "direct",
                      async (_ins, g) => {
                        a2++;
                        const docAbs = path.join(projectRoot, g.resolution.domains[0].path);
                        fs.mkdirSync(path.dirname(docAbs), { recursive: true });
                        const body = a2 === 1 ? args[1].replace("A[返回首页] --> B[刷新余额]", "X[错误入口] --> WRONG[无关结果]") : args[1];
                        fs.writeFileSync(docAbs, body, "utf8");
                        const out = '{"status":"ready"}';
                        return { ok: true, started: true, invokeId: "f-a" + a2, providerSessionId: "s-a2",
                          reportRef: writeRep("design-publication-author", "f-a" + a2, out), output: out,
                          preSnapshot: g.pre, postSnapshot: pwb.capturePhaseInvocationSnapshot(g.resolution, g.options) };
                      },
                      runtimeDir,
                      async (_ins, g) => {
                        v2++;
                        const docRel = g.storyScope.document;
                        const text = fs.readFileSync(path.join(projectRoot, docRel), "utf8");
                        const wrongFig = text.includes("WRONG[无关结果]");
                        const verdict = wrongFig
                          ? { status: "needs_owner", findings: [{ kind: "counterexample", problem: "图源被替换为无关流向 WRONG[无关结果]", evidence: [docRel + "#mermaid-1"], close_condition: "恢复与正文一致的 A[返回首页] --> B[刷新余额] 图源" }] }
                          : { status: "ready", findings: [], observations: [{ subject: docRel + "#mermaid-1", basis: "source", evidence: [docRel + "#mermaid-1"], finding: "核对图源 A[返回首页] --> B[刷新余额] 与正文一致；无视觉能力，未目视。" }] };
                        const out = JSON.stringify(verdict);
                        return { ok: true, started: true, invokeId: "f-v" + v2, providerSessionId: "s-v2",
                          reportRef: writeRep("design-publication-verifier", "f-v" + v2, out), output: out,
                          preSnapshot: g.pre, postSnapshot: pwb.capturePhaseInvocationSnapshot(g.resolution, g.options) };
                      },
                    );

                    // 3) 蓝图/原决定漏登适用安全约束：独审交回 needs_owner，作者严禁自行编造工程事实而同步上交原责任方
                    const p3 = await api.prepareDesignRequestWithSource({
                      projectRoot, frameworkRoot, blueprintId: "AR23103", sessionRef: args[0] + "#u_owner",
                      designIntent: { user_id: "u_owner", publication: "local" },
                    });
                    const rf3 = path.relative(projectRoot, p3.requestFile).split(path.sep).join("/");
                    let a3 = 0, v3 = 0;
                    const resOwner = await pub.deliverDesignPublication(
                      { projectRoot, frameworkRoot, blueprintId: "AR23103", requestFile: rf3 },
                      "direct",
                      async (_ins, g) => {
                        a3++;
                        const docAbs = path.join(projectRoot, g.resolution.domains[0].path);
                        if (a3 === 1) {
                          fs.mkdirSync(path.dirname(docAbs), { recursive: true });
                          fs.writeFileSync(docAbs, args[1], "utf8");
                          const out = '{"status":"ready"}';
                          return { ok: true, started: true, invokeId: "o-a1", providerSessionId: "s-a3",
                            reportRef: writeRep("design-publication-author", "o-a1", out), output: out,
                            preSnapshot: g.pre, postSnapshot: pwb.capturePhaseInvocationSnapshot(g.resolution, g.options) };
                        }
                        const esc = {
                          status: "needs_owner",
                          findings: [{ kind: "counterexample", problem: "原设计与蓝图未裁定适用约束 SEC-01 脱敏范围，作者无权自定", evidence: [g.storyScope.document], close_condition: "由原责任方补裁脱敏范围" }],
                        };
                        const out = JSON.stringify(esc);
                        return { ok: true, started: true, invokeId: "o-a2", providerSessionId: "s-a3",
                          reportRef: writeRep("design-publication-author", "o-a2", out), output: out,
                          preSnapshot: g.pre, postSnapshot: pwb.capturePhaseInvocationSnapshot(g.resolution, g.options) };
                      },
                      runtimeDir,
                      async (_ins, g) => {
                        v3++;
                        const out = JSON.stringify({
                          status: "needs_owner",
                          findings: [{ kind: "counterexample", problem: "原请求未载明适用约束 SEC-01 脱敏范围，需原责任方裁定", evidence: [g.storyScope.document], close_condition: "原责任方补充正式脱敏决定" }],
                        });
                        return { ok: true, started: true, invokeId: "o-v" + v3, providerSessionId: "s-v3",
                          reportRef: writeRep("design-publication-verifier", "o-v" + v3, out), output: out,
                          preSnapshot: g.pre, postSnapshot: pwb.capturePhaseInvocationSnapshot(g.resolution, g.options) };
                      },
                    );

                    console.log(JSON.stringify({ resBranch, a1, v1, resFig, a2, v2, resOwner, a3, v3 }));
                  })().catch(e => { console.error(e); process.exitCode = 1; });
                """, str(session), DRAFT)

                self.assertEqual("local", res["resBranch"]["status"], res["resBranch"])
                self.assertEqual((2, 2), (res["a1"], res["v1"]), "移除分支应由独审退回作者修订一次后直接放行")
                self.assertEqual("local", res["resFig"]["status"], res["resFig"])
                self.assertEqual((2, 2), (res["a2"], res["v2"]), "错换图源应退回作者改图后直接放行")
                self.assertEqual("needs_owner", res["resOwner"]["status"], res["resOwner"])
                self.assertTrue(res["resOwner"].get("feedback_invoke_id"), res["resOwner"])
                self.assertTrue(any("SEC-01" in str(f.get("problem")) for f in res["resOwner"].get("findings") or []), res["resOwner"])


class ChannelBoundary(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name)
        consumer(self.root)
        self.ticket="ARX17"
        self.adapter=self.root/"doc/extensions/devops/adapters"
        shutil.copytree(ADAPTERS,self.adapter)
        (self.root/"framework.config.json").write_text("{}",encoding="utf8")
        self.home=self.root/"doc/features"/self.ticket
        self.story=self.home/"AR/story.md"
        self.story.parent.mkdir(parents=True)
        self.story.write_bytes(b"B")
        self.remote=self.root/"system"/self.ticket/"design.md"
        self.remote.parent.mkdir(parents=True)
        self.remote.write_bytes(b"A")
        (self.remote.parent/"detail.json").write_text(json.dumps({"reqNo":self.ticket,"type":"AR"}),encoding="utf8")
        self.env={**os.environ,"STORY_REQUIREMENT_SYSTEM_DIR":str(self.remote.parents[1]),
                  "TEMP":str(self.root),"TMP":str(self.root)}

    def call(self,*args,ok=True):
        proc=subprocess.run(["node",*args],cwd=self.root,env=self.env,
                            capture_output=True,text=True,encoding="utf8",timeout=80)
        if ok!=(proc.returncode==0):
            raise AssertionError(proc.stdout+proc.stderr)
        return json.loads(proc.stdout) if proc.stdout else proc.stderr

    def publish(self,*args,ok=True):
        return self.call(CLI,"publish","--feature",self.ticket,*args,ok=ok)

    def send(self,identity,*,fault="",ok=True):
        # 从适配器已获权的边界核渠道，绝不制造独审回执。
        item={"local_path":"AR/story.md","local_sha256":hashlib.sha256(self.story.read_bytes()).hexdigest(),
              "remote_path":"design.md","expected_remote_sha256":hashlib.sha256(self.remote.read_bytes()).hexdigest()
              if self.remote.exists() else None,"mode":"write"}
        operation={"id":identity,"items":{"AR-design.md":item}}
        return self.call("-e","""
            const dir='./doc/extensions/devops/adapters/scripts/';
            const m=require(dir+'mcp');
        """+fault+"""
            require(dir+'archive').archiveOne(process.argv[2],null,JSON.parse(process.argv[1]))
               .then(out=>console.log(JSON.stringify(out)));
        """,json.dumps(operation),self.ticket,ok=ok)

    def test_archive_restore_original_while_local_moves_on(self):
        self.assertEqual("system",self.call(CLI,"status","--feature",self.ticket)["source"])
        local=self.root/"manual"
        local.mkdir()
        (local/"request.md").write_bytes(b"local material")
        fetched=self.call(CLI,"init",self.ticket,"--source-dir","manual","--json")
        self.assertEqual("local",fetched["mode"])
        self.assertIsNone(fetched["remote_baseline"])
        self.assertEqual("review_required",self.publish("--archive",ok=False)["reason"])
        self.assertEqual(b"A",self.remote.read_bytes())
        sent=self.send("first")
        backup=self.home/sent["backupPath"]
        query=native(self.root,"""
          const url=require("node:url").pathToFileURL(path.join(projectRoot,
            "doc/extensions/devops/base/skills/story/scripts/core/publish.mjs"));
          import(url).then(({readPublishHistory})=>console.log(JSON.stringify([
            readPublishHistory(args[0],{archive_id:"first"}).before,
            readPublishHistory(args[0],{archive_id:"wrong"}).before,
            readPublishHistory(args[0],{target:"design-review.md"}).last_confirmed])));
        """,str(self.home))
        self.assertEqual([{"sha256":hashlib.sha256(b"A").hexdigest(),"path":sent["backupPath"]},None,None],query)
        self.assertEqual(b"A",backup.read_bytes())
        self.assertEqual(b"B",self.remote.read_bytes())
        # 归档 A->B 后不补 .backups/published/story.md 直接 fetchUpstream，应能认回本人回流
        self.assertFalse((self.home/".backups/published/story.md").exists())
        fetch_after_archive = self.call(
            str(self.adapter/"scripts/story.js"), "fetch", self.ticket,
            "--project-root", str(self.root), "--batch-dir", str(self.root/"batch-after-archive"),
        )
        self.assertTrue(fetch_after_archive.get("delivery_return"))
        ar_ret = next(i for i in fetch_after_archive["items"] if i["name"] == "AR-design.md")
        self.assertTrue(ar_ret.get("same_as_archived"))
        def submitted():
            return end_target.story_submitted(self.root,"doc/features",self.ticket,self.remote.parents[1])
        self.assertEqual([],submitted())
        self.story.write_bytes(b"C")
        self.assertTrue(submitted())
        self.assertEqual("review_required",self.publish("--archive",ok=False)["reason"])
        self.assertTrue(self.publish("--restore","--archive-id","first")["verified"])
        self.assertEqual((b"A",b"C"),(self.remote.read_bytes(),self.story.read_bytes()))
        self.assertEqual("restore",self.publish("--status")["last_confirmed"]["kind"])
        # 恢复 A 后再次 fetchUpstream，不得再沿用旧的回流标识
        fetch_after_restore = self.call(
            str(self.adapter/"scripts/story.js"), "fetch", self.ticket,
            "--project-root", str(self.root), "--batch-dir", str(self.root/"batch-after-restore"),
        )
        self.assertNotIn("delivery_return", fetch_after_restore)
        ar_orig = next(i for i in fetch_after_restore["items"] if i["name"] == "AR-design.md")
        self.assertEqual("AR", ar_orig.get("role"))
        self.assertTrue(submitted())
        backup.unlink()
        self.publish("--restore","--archive-id","first",ok=False)
        self.assertEqual(b"A",self.remote.read_bytes())

    def test_reentry_and_conflict_cancellation(self):
        self.send("interrupted",fault="""
          const call=m.callMcp; let sent=false;
          m.callMcp=async (...args)=>{
            if (sent) throw Error("offline");
            const result=await call(...args);
            if(args[1]==="putBody") sent=true;
            return result;
          };
        """,ok=False)
        stamp=self.remote.stat().st_mtime_ns
        self.assertEqual(1,len(self.publish("--status")["pending"]))
        self.story.write_bytes(b"C")
        self.assertTrue(self.publish("--archive")["recovered"])
        self.assertEqual(stamp,self.remote.stat().st_mtime_ns)
        self.assertEqual([b"A"],[p.read_bytes() for p in (self.home/".backups/cloud").glob("*.md")])
        self.remote.write_bytes(b"D")
        conflict=self.publish("--restore",ok=False)
        self.assertEqual(hashlib.sha256(b"D").hexdigest(),conflict["conflict_version"])
        cancel=self.publish("--restore","--cancel-conflict",conflict["conflict_version"])
        self.assertEqual("cancelled",cancel["status"])
        record=self.home/"AR/story-src/publish.json"
        saved=record.read_bytes()
        self.assertEqual(cancel,self.publish("--restore"))
        self.assertEqual(saved,record.read_bytes())
        self.assertEqual(b"D",self.remote.read_bytes())
        self.remote.write_bytes(b"B")
        self.publish("--restore")
        self.assertEqual(b"A",self.remote.read_bytes())
        self.send("not-sent",fault='m.callMcp=()=>{throw Error("offline")};',ok=False)
        self.assertEqual("restore",self.publish("--status")["last_confirmed"]["kind"])

    def test_backup_failure_identical_and_absent(self):
        block=self.home/".backups"
        block.write_bytes(b"local")
        self.send("failed",ok=False)
        self.assertEqual(b"A",self.remote.read_bytes())
        block.unlink()
        self.remote.write_bytes(b"B")
        stamp=self.remote.stat().st_mtime_ns
        self.assertIsNone(self.send("no-change")["backupPath"])
        self.assertEqual(stamp,self.remote.stat().st_mtime_ns)
        self.remote.unlink()
        self.assertIsNone(self.send("fresh")["backupPath"])
        self.assertEqual(b"B",self.remote.read_bytes())
        self.publish("--restore",ok=False)

    def test_feedback_transfers_original_message(self):
        # F5：通用 CLI 不猜测目标脚本名，在解析需求编号前分流并原样交接给目标 adapters/skills/feedback/SKILL.md
        msg='  多行问题\n"原话"  '
        folder=self.adapter/"skills/feedback"
        def submit(ok=True):
            return self.call(CLI,"feedback","--text",msg,ok=ok)
        # 1) 有目标反馈 Skill：返回 handoff、保留原话与 Skill 路径、不提前声称已发送
        handoff=submit()
        self.assertEqual("handoff",handoff["status"])
        self.assertFalse(handoff["sent"])
        self.assertEqual(msg,handoff["message"])
        self.assertTrue(handoff["skill_path"].endswith("adapters/skills/feedback/SKILL.md"))
        # 2) 按目标 Skill 实际调用隔离 mock 脚本：原样保消息且 sent=false
        mock_proc=subprocess.run(
            ["node",str(folder/"record-mock.mjs")],cwd=self.root,env=self.env,
            input=handoff["message"].encode("utf8"),capture_output=True,timeout=30,
        )
        self.assertEqual(0,mock_proc.returncode,mock_proc.stderr.decode("utf8",errors="replace"))
        mock_receipt=json.loads(mock_proc.stdout.decode("utf8"))
        self.assertEqual("mock",mock_receipt["mode"])
        self.assertFalse(mock_receipt["sent"])
        self.assertEqual(msg,json.loads(Path(mock_receipt["saved_to"]).read_bytes())["message"])
        # 3) 只有 Skill 无脚本时仍可交接给目标 Skill
        (folder/"record-mock.mjs").unlink()
        skill_only=submit()
        self.assertEqual("handoff",skill_only["status"])
        self.assertEqual(msg,skill_only["message"])
        # 4) 缺失目标 Skill 时返回 unconfigured，无需单号且未发送
        (folder/"SKILL.md").unlink()
        unconf=submit()
        self.assertEqual("unconfigured",unconf["status"])
        self.assertFalse(unconf["sent"])
        self.assertEqual(msg,unconf["message"])

    def test_put_response_lost_then_recovered_and_restored(self):
        self.send("lost",fault="""
          const call=m.callMcp;
          m.callMcp=async (...args)=>{
            const receipt=await call(...args);
            if(args[1]==="putBody") throw Error("response lost");
            return receipt;
          };
        """,ok=False)
        self.assertEqual(b"B",self.remote.read_bytes())
        original=self.publish("--status")["pending"][0]["items"]["AR-design.md"]
        self.assertNotIn("written_at",original)
        backup=self.home/original["before"]["path"]
        self.assertEqual(b"A",backup.read_bytes())
        self.story.write_bytes(b"C")
        stamp=self.remote.stat().st_mtime_ns
        self.assertTrue(self.publish("--archive")["recovered"])
        self.assertEqual(stamp,self.remote.stat().st_mtime_ns)
        status=self.publish("--status")
        self.assertEqual([],status["pending"])
        self.assertNotIn("written_at",status["last_confirmed"]["items"]["AR-design.md"])
        self.assertEqual(original["before"],status["before"])
        self.assertEqual([backup],list(backup.parent.glob("*.md")))
        self.assertTrue(self.publish("--restore","--archive-id","lost")["verified"])
        self.assertEqual((b"A",b"C"),(self.remote.read_bytes(),self.story.read_bytes()))

    def test_7_6_archive_story_preserves_safe_recovery_adapter_missing_reason(self):
        """7.6 / R16：恢复渠道适配器缺失时保留安全原因与修复环境指引，不坍塌成 write_state_unknown 且不泄密。"""
        archive_hook = self.root / "doc/extensions/devops/base/hooks/blueprint/archive-story.mjs"
        # 先构造一次真实 pending 历史，再移除适配器测试恢复路径
        self.send("rec-miss", fault="""
          const call=m.callMcp;
          m.callMcp=async (...args)=>{
            const receipt=await call(...args);
            if(args[1]==="putBody") throw Error("response lost");
            return receipt;
          };
        """, ok=False)
        pending_op = self.publish("--status")["pending"][0]
        self.assertTrue(pending_op["id"])
        adapter_dir = self.root / "doc/extensions/devops/adapters"
        shutil.rmtree(adapter_dir)
        core_payload = {
            "locator": self.ticket,
            "subject_id": self.ticket,
            "request_file": "doc/reports/request/r1/component-design/request.json",
            "basis": {"kind": "trivial", "sha256": "a" * 64},
            "document": {"path": f"doc/features/{self.ticket}/AR/story.md", "sha256": hashlib.sha256(self.story.read_bytes()).hexdigest()},
            "attachments": [],
            "baseline": {"revision": "r1", "sha256": "b" * 64},
        }
        computed_op_id = hashlib.sha256(
            json.dumps(core_payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf8")
        ).hexdigest()
        (self.root / "doc/reports/request/r1/component-design").mkdir(parents=True, exist_ok=True)
        payload = {
            **core_payload,
            "project_root": str(self.root),
            "output_root": f"doc/features/{self.ticket}",
            "operation_id": computed_op_id,
            "receipt_path": "doc/reports/request/r1/component-design/archive.receipt.json",
            "recover_only": True,
        }
        # 把 pending 记录挂上对应 operation_id 以命中最先恢复分支（同时覆盖 publish.json 与 publish-history/*.json）
        src_dir = self.home / "AR/story-src"
        candidates = list((src_dir / "publish-history").glob("*.json")) if (src_dir / "publish-history").is_dir() else []
        if (src_dir / "publish.json").is_file():
            candidates.append(src_dir / "publish.json")
        patched = False
        for hf in candidates:
            doc = json.loads(hf.read_text(encoding="utf8"))
            if doc.get("archive", {}).get("id") == pending_op["id"]:
                doc["archive"]["operation_id"] = payload["operation_id"]
                hf.write_text(json.dumps(doc), encoding="utf8")
                patched = True
        self.assertTrue(patched, f"未找到 pending_op={pending_op['id']} 对应历史文件: {candidates}")
        proc = subprocess.run(
            ["node", str(archive_hook)],
            cwd=self.root, env=self.env, input=json.dumps(payload),
            capture_output=True, text=True, encoding="utf8", timeout=30,
        )
        self.assertEqual(0, proc.returncode, proc.stderr)
        res = json.loads(proc.stdout)
        self.assertEqual("waiting", res["status"], res)
        self.assertEqual("adapter_missing", res["reason"], res)
        self.assertIn("修复", res["unlock_condition"])
        self.assertIn("原件", res["unlock_condition"])
