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
from unittest import mock

from ext_workspace import MaterialTalk, git_init_excluding_framework, host_data, host_reply, managed_story, as_candidate, policy_review, real_host_reads, set_binding, use_host_replies
from test_figure_view import svg
from test_knowledge_task import consumer, native, REPO_ROOT
from test_s03_story_and_svg import CLI, DRAFT



class NativePublication(unittest.TestCase):
    def test_verified_receipt_and_pending_recovery(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            consumer(root, installed=True)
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
            # 归档默认关闭，这里核归档动作本身，显式启用
            set_binding(root, "story-archive-action")
            managed_story(root, "AR17", story, request_file=payload["request_file"], locator="AR17",
                          publication={"review": {"required": True, "verdict": None, "current": False}})
            platform = root/"system/AR17"
            env = {"STORY_REQUIREMENT_SYSTEM_DIR": str(root/"system")}
            def action(recover):
                with mock.patch.dict(os.environ, env):
                    return native(root, """
                  const api=utils('design-extension-action');
                  const [action]=api.resolveDesignExtensionBindings(projectRoot,'external_write',
                    'devops',frameworkRoot).filter(b=>b.kind==='action' && b.enabled);
                  api.runDesignExtensionAction(projectRoot,action,{project_root:projectRoot,...JSON.parse(args[0])},
                    {frameworkRoot}).then(res=>console.log(JSON.stringify(res)));
                    """,json.dumps(dict(payload,output_root="doc/features/AR17",operation_id=op_id,
                                        receipt_path=receipt.relative_to(root).as_posix(), attachment_uses=[],
                                        expected_references=[], requires_reference_evidence=False, recover_only=recover)))
            self.assertEqual("write_state_unknown", action(True)["reason"])
            self.assertEqual("review_required",action(False)["reason"])
            self.assertFalse(receipt.exists())
            self.assertFalse((feature/".backups").exists())
            story.write_text("人改稿 v2",encoding="utf8")
            self.assertEqual("not_written",action(True)["reason"])
            history = feature/"AR/story-src/publish.json"
            sent={"local_path":payload["document"]["path"],"local_path_base":"project_root","local_sha256":doc_sha,"remote_path":"design.md","expected_remote_sha256":"b"*64}
            item={**sent,"pending":True}
            doc={"schema":1,"feature":"AR17","archive":{"id":"archive-1","seq":1,"operation_id":op_id,"payload":payload,
                                                         "items":{"AR-design.md":item}}}
            history.write_text(json.dumps(doc),encoding="utf8")
            self.assertEqual("write_state_unknown",action(False)["reason"])
            self.assertEqual("write_state_unknown",action(True)["reason"])
            self.assertFalse(receipt.exists())
            item.pop("pending")
            item["readback"]={"sha256":doc_sha,"at":"2026-12-01T00:00:00Z"}
            doc["archive"]["composite_readback"]={"revision":"2","sha256":comp_base,"document":{"sha256":doc_sha},"attachments":[]}
            history.write_text(json.dumps(doc),encoding="utf8")
            # 以前读回过只说明当时；平台现在读不到，就还是不知道
            self.assertEqual("write_state_unknown",action(True)["reason"])
            self.assertFalse(receipt.exists())
            platform.mkdir(parents=True)
            (platform/"design.md").write_text(DRAFT,encoding="utf8")
            (platform/"detail.json").write_text(json.dumps({"reqNo":"AR17","type":"AR","sources":{"design.md":{"revision":"2","sha256":doc_sha}}}),encoding="utf8")
            self.assertEqual("success",action(True)["status"])
            written_receipt = json.loads(receipt.read_bytes())
            self.assertEqual(op_id, written_receipt["operation_id"])
            self.assertEqual(doc_sha, written_receipt["expected_document_sha256"])
            self.assertEqual(comp_base, written_receipt["readback"]["sha256"])
            readback = native(root, """
              const accept = utils('publication-archive').readArchiveReceipt;
              const pending = JSON.parse(args[0]);
              const right = accept(projectRoot, pending);
              pending.payload.basis.design.revision++;
              console.log(JSON.stringify([right,accept(projectRoot,pending)]));
            """, json.dumps({"payload":payload,"receipt":receipt.relative_to(root).as_posix(),"plugin":"devops"}))
            self.assertEqual([{"revision":"2","sha256":comp_base},None],readback)
            self.assertEqual("人改稿 v2",story.read_text(encoding="utf8"))

    def _setup_system_repo(self, ticket, body_text=b"Remote Original A"):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name) / "proj"
        consumer(root, installed=True)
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
            ("m_archive_2", f"按特别简单流程处理 {ticket} 批次三，请写业务 Story 并归档到需求系统。"),
            ("m_archive_3", f"按特别简单流程处理 {ticket} 批次四，请写业务 Story 并归档到需求系统。"),
            ("m_local_0", f"按特别简单流程处理 {ticket} 仅本地，只需本地交付业务 Story，不要归档。"),
            ("m_local_1", f"按特别简单流程处理 {ticket} 独审本地，只需本地交付业务 Story，不要归档。"),
        ]
        session.write_text(
            "\n".join(json.dumps({
                "type": "user", "uuid": uid, "sessionId": "offline", "cwd": str(root),
                "timestamp": "2026-12-01T12:00:00Z", "message": {"role": "user", "content": text},
            }, ensure_ascii=False) for uid, text in msgs) + "\n",
            encoding="utf8",
        )
        return root, sys_dir, tdir, home, session

    #: 真实宿主的受理、取材、成文、独审与归档，状态也由它自己的公开读口回答。
    #: 取材动作收到的 `interaction` 是用例注入的，这里没有真实会话可核：只验证取材以后的各步，不证明“提问、答复、核实、交给取材”已经贯通。
    #: 本地增强图与稿内那张图同号。它留在本地，正文不引用
    LOCAL = "fig-20719227.svg"
    CHAIN = r"""
      const cfg = JSON.parse(args[0]), id = cfg.ticket, act = utils('design-extension-action'), real = act.runDesignExtensionAction;
      act.runDesignExtensionAction = (root, binding, payload, options) => {
        if (payload.material_dir) return real(root, binding, { ...payload, interaction: cfg.fact }, options);
        return real(root, binding, payload, options);
      };
      const pub = utils('design-publication'), wb = utils('phase-write-boundary');
      let made = null;
      (async () => {
        const prep = await utils('automatic-request').prepareDesignRequestWithSource({
          projectRoot, frameworkRoot, blueprintId: id, sessionRef: cfg.session + '#' + cfg.uid, fixedScale: 'trivial',
          designIntent: { user_id: cfg.uid, publication: cfg.publication, ...(cfg.publication === 'archive' ? { archive_locator: id } : {}), source: { plugin_id: 'devops', locator: id } },
        });
        const rel = p => path.relative(projectRoot, p).split(path.sep).join('/'), requestFile = rel(prep.requestFile);
        const runtimeDir = path.join(projectRoot, 'doc', 'reports', 'rt-' + cfg.uid);
        const calls = { author: 0, review: 0 }, told = {};
        const reply = (role, value, guard) => {
          const invokeId = `${role}-${Date.now()}-${Math.random().toString(16).slice(2, 6)}`, dir = path.join(runtimeDir, 'phases', role, invokeId);
          fs.mkdirSync(dir, { recursive: true });
          const report = path.join(dir, 'report.md'), output = JSON.stringify(value);
          fs.writeFileSync(report, output, 'utf8');
          return { ok: true, started: true, output, invokeId, providerSessionId: `sess-${role}`, reportRef: rel(report),
            preSnapshot: guard.pre, postSnapshot: wb.capturePhaseInvocationSnapshot(guard.resolution, guard.options) };
        };
        const author = async (instr, guard) => {
          calls.author += 1; told.author = instr;
          const out = path.join(projectRoot, guard.publicationScope.outputRoot, 'AR'), at = f => rel(path.join(out, f));
          for (const [file, body] of Object.entries({ ...cfg.files, 'story.md': cfg.draft })) {
            fs.mkdirSync(path.dirname(path.join(out, file)), { recursive: true });
            fs.writeFileSync(path.join(out, file), body, 'utf8');
          }
          if (cfg.remote_edit) fs.writeFileSync(cfg.remote_edit, 'Remote Modified Externally', 'utf8');
          const figures = Object.keys(cfg.files).filter(f => f.startsWith('figures/'));
          made = { document: guard.publicationScope.document, resources: figures.map(at), editor_sources: figures.map(f => ({ resource: at(f), source: at('story-src/figures/' + path.basename(f)) })) };
          return reply('design-publication-author', { status: 'ready', ...made, view_paths: made.resources.filter(f => f.includes('/publish/')) }, guard);
        };
        const verifier = async (instr, guard) => {
          calls.review += 1; told.review = instr;
          const seen = (subject, evidence) => ({ subject, basis: 'source', evidence, finding: `核对 ${subject} 与图源：方向与条件和正文一致；无显示要求，未实看渲染画面。` });
          const drawn = instr.match(/[^\s"`（）]+story\.md#fig-\w+/)[0];  // 稿内图的定位由插件解析给出，随审读指令一起到
          const observations = [seen(drawn, [drawn, ...cfg.cite]), ...(made?.editor_sources ?? []).map(e => seen(e.resource, [e.resource, e.source]))];
          return reply('design-publication-verifier', cfg.reject && calls.review === 1 ? { status: 'needs_owner', observations,
            findings: [{ kind: 'counterexample', problem: cfg.reject, evidence: [guard.publicationScope.document, ...cfg.cite], close_condition: '按这条规约改正文' }] }
            : { status: 'ready', findings: [], observations }, guard);
        };
        const deliver = () => pub.deliverDesignPublication({ projectRoot, frameworkRoot, blueprintId: id, requestFile }, 'direct', author, runtimeDir, verifier);
        const res = await deliver(), again = res.status === 'archived' ? await deliver() : null;
        console.log(JSON.stringify({ res, again, calls, told, delivery: require('./extension-read.cjs').read(projectRoot, { kind: 'delivery', request_file: requestFile }) }));
      })().catch(e => { console.error(e); process.exitCode = 1; });
    """

    def _chain(self, system, ticket, uid, *, policy, publication, files, body, remote_edit=None, cite=(), reject=None):
        """一张单走完受管链，返回宿主结论与它自己的 `delivery` 回件。"""
        root, sys_dir, tdir, home, session = system
        env = {"STORY_REQUIREMENT_SYSTEM_DIR": str(sys_dir), "CLAUDE_CONFIG_DIR": str(home)}
        policy_review(root, policy)
        talk = self.talk = getattr(self, "talk", None) or MaterialTalk(root, ticket, env=env)
        use_host_replies(root, interaction=talk.told)
        if talk.take().get("confirmation_handoff"):
            talk.answer()
        cfg = {"ticket": ticket, "uid": uid, "session": str(session), "policy": policy, "publication": publication, "files": files, "draft": DRAFT + body,
               "remote_edit": remote_edit and str(remote_edit), "fact": talk.fact, "cite": list(cite), "reject": reject}
        real_host_reads(root)
        with mock.patch.dict(os.environ, env):
            out = native(root, self.CHAIN, json.dumps(cfg))
        self.assertEqual("ok", out["delivery"]["status"], out["delivery"])
        return out, out["delivery"]["data"]

    def test_s13_managed_archive_e2e_attachments_conflict_and_policy_guard(self):
        system = self._setup_system_repo("AR17", b"Remote Original A")
        root, _, tdir, _, _ = system
        set_binding(root, "story-archive-action")
        one, two, local = svg(), svg().replace("400", "420"), svg().replace("400", "440")
        files = {"figures/publish/f1.svg": one, "figures/publish/f2.svg": two, f"figures/local/{self.LOCAL}": local,
                 "story-src/figures/f1.svg": one, "story-src/figures/f2.svg": two, f"story-src/figures/{self.LOCAL}": local}
        body = "\n\n![f1](figures/publish/f1.svg)\n![f2](figures/publish/f2.svg)\n"

        def reset():
            (tdir/"design.md").write_bytes(b"Remote Original A")
            shutil.rmtree(tdir/"attachments", ignore_errors=True)

        def run_managed(uid, policy, **over):
            return self._chain(system, "AR17", uid, policy=policy, publication="archive", files=files, body=body, **over)[0]

        # (a) 没有启用附加检查、本单也不要求独审：照常归档
        plain = run_managed("m_archive_0", False)
        self.assertEqual("archived", plain["res"]["status"], plain)
        self.assertEqual(0, plain["calls"]["review"])
        self.assertEqual({"f1.svg", "f2.svg"}, {p.name for p in (tdir/"attachments").iterdir()})
        reset()

        # (c) 远端基线被第三方改写：返回 version_conflict 且保留双方
        conflict = run_managed("m_archive_2", True, remote_edit=tdir/"design.md")
        self.assertEqual("waiting", conflict["res"]["status"])
        self.assertIn("version_conflict", str(conflict["res"]))
        self.assertEqual(b"Remote Modified Externally", (tdir/"design.md").read_bytes())

        # (d) 冲突还没核清，另起一张请求不能抢写同一目标。远端恢复后沿原请求续办：先核清那次一件都没发出，再归档，
        #     不重写稿也不重审。2 张发布图上传、第 3 张本地图不传、原生回执有效、重入零重写
        reset()
        other = run_managed("m_archive_3", True)
        self.assertIn("未核清的外写", str(other["res"].get("reason")), other)
        self.assertEqual(b"Remote Original A", (tdir/"design.md").read_bytes())
        ok_run = run_managed("m_archive_2", True)
        self.assertEqual("archived", ok_run["res"]["status"], ok_run)
        self.assertEqual("archived", ok_run["again"]["status"])
        self.assertEqual({"author": 0, "review": 0}, ok_run["calls"])
        self.assertEqual(one.encode("utf8"), (tdir/"attachments/f1.svg").read_bytes())
        self.assertEqual(two.encode("utf8"), (tdir/"attachments/f2.svg").read_bytes())
        self.assertFalse((tdir/"attachments"/self.LOCAL).exists())
        self.assertIn("![f1](attachments/f1.svg)", (tdir/"design.md").read_text(encoding="utf8"))
        self.assertNotIn("figures/publish/f1.svg", (tdir/"design.md").read_text(encoding="utf8"))

    def test_a_knowledge_change_goes_to_the_reader_first_once_the_sources_are_narrowed(self):
        """要求独审的单把出处收到政策原件以后：知识变了先由原独立读者判断，不先重派作者；读者能引用签入的条目，引不了没签入的。
        全量出处作对照。这里只证宿主怎样派人，读者自己能不能查出漏掉的条款要由真实读者来证。"""
        full = "const knowledge = publishes ? knowledgeRuleRefs(projectRoot)"
        for narrowed in (False, True):
            with self.subTest(narrowed=narrowed):
                self.talk = None
                system = self._setup_system_repo("AR19")
                root, plugin = system[0], system[0] / "doc/extensions/devops"
                script = plugin / "adapters/hooks/story-policy.mjs"
                source = script.read_text(encoding="utf-8")
                self.assertEqual(1, source.count(full))
                if narrowed:
                    script.write_text(source.replace(full, "const knowledge = publishes && !policy.review_required_when_published ? knowledgeRuleRefs(projectRoot)"), encoding="utf-8")
                rules = "doc/extensions/devops/adapters/knowledge/constraints"

                def deliver(body="", **kw):
                    return self._chain(system, "AR19", "m_local_1", policy=True, publication="local", files={}, body=body, **kw)[0]

                def change(name, text):
                    with (root / rules / name).open("a", encoding="utf-8") as file:
                        file.write(f"\n{text}\n")

                first = deliver(cite=[f"{rules}/observability.md"])
                self.assertEqual(("local", {"author": 1, "review": 1}), (first["res"]["status"], first["calls"]), first["res"])
                for role, told in first["told"].items():  # 稿件没提到的条目，作者和读者也都拿得到原件位置
                    for original in (f"{rules}/security-privacy.md", "doc/extensions/devops/knowledge/facts/event-tracking.md"):
                        self.assertIn(original, told, role)
                self.assertEqual({"author": 0, "review": 0}, deliver()["calls"], "什么都没变就不再派人")
                # 无关条款变了：收窄后稿件保留，只由读者重判一次
                change("resource-usage.md", "无关的一句补充。")
                again = deliver("\n补一句。\n")
                self.assertEqual(("local", {"author": 0 if narrowed else 1, "review": 1}), (again["res"]["status"], again["calls"]), again["res"])
                if not narrowed:
                    continue
                # 命中的条款多了一条例外：读者据这条退回，作者改过再核
                change("observability.md", "例外：失败次数须单列。")
                touched = deliver("\n失败次数单列。\n", cite=[f"{rules}/observability.md"], reject="失败次数没有单列")
                self.assertEqual(("local", {"author": 1, "review": 2}), (touched["res"]["status"], touched["calls"]), touched["res"])
                # 没登记的件没有签入，读者拿它作依据不算数
                (root / rules / "draft-only.md").write_text("未登记的一条\n", encoding="utf-8")
                change("resource-usage.md", "再补一句。")
                stray = deliver(cite=[f"{rules}/draft-only.md"])
                self.assertEqual("waiting", stray["res"]["status"], stray["res"])
                self.assertIn("draft-only.md", str(stray["res"]["findings"]))

    def test_s13_standalone_archive_follows_what_this_request_requires(self):
        system = self._setup_system_repo("AR18", b"Remote Original A")
        root, sys_dir, tdir, home, _ = system
        set_binding(root, "story-archive-action")
        env = {**os.environ, "STORY_REQUIREMENT_SYSTEM_DIR": str(sys_dir), "CLAUDE_CONFIG_DIR": str(home)}
        one, two, local = svg(), svg().replace("400", "430"), svg().replace("400", "460")
        figures = lambda **rows: {f"{at}/{Path(name).name}": text for name, text in rows.items() for at in (Path("figures", name).parent.as_posix(), "story-src/figures")}  # noqa: E731

        def cli(command, *args, feature="AR18", ok=True):
            proc = subprocess.run(["node", CLI, command, "--feature", feature, *args, "--json"], cwd=root, env=env, capture_output=True, text=True, encoding="utf8", timeout=80)
            self.assertEqual(ok, proc.returncode == 0, proc.stdout + proc.stderr)
            return json.loads(proc.stdout)

        rows = {}

        def answers(data, **publication):
            """宿主现在对这张请求的回答，连同这张单以前的请求。静态回件不会跟着文件变，改了稿就由用例说清宿主会怎样答。"""
            row = {**data, "publication": {**data["publication"], **publication}}
            rows[row["request_file"]] = {k: row[k] for k in host_data("requests")["items"][0]}
            use_host_replies(root, requests=list(rows.values()),
                             delivery=[{"when": {"request_file": row["request_file"]}, "reply": host_reply("delivery", row)}])
            return ["--request-file", row["request_file"]]

        # 1) 未审的稿：本单要求独审就不发；不要求时照常归档
        three = figures(**{"publish/f1.svg": one, "publish/f2.svg": two, f"local/{self.LOCAL}": local})
        body = "\n\n![f1](figures/publish/f1.svg)\n![f2](figures/publish/f2.svg)\n"
        out, data = self._chain(system, "AR18", "m_local_0", policy=False, publication="local", files=three, body=body)
        self.assertEqual("local", out["res"]["status"], out)
        self.assertEqual("review_required", cli("publish", "--archive", *answers(data, review={"required": True, "verdict": None, "current": False}), ok=False)["reason"])
        self.assertEqual(b"Remote Original A", (tdir/"design.md").read_bytes())
        self.assertTrue(cli("publish", "--archive", *answers(data))["verified"])
        cli("publish", "--restore")
        self.assertEqual(b"Remote Original A", (tdir/"design.md").read_bytes())

        # 2) 已独审的稿
        out, data = self._chain(system, "AR18", "m_local_1", policy=True, publication="local", files=three, body=body)
        self.assertEqual("local", out["res"]["status"], out)

        private = [root/data["request_file"], (root/data["request_file"]).with_name("publication.json")]
        before = [p.read_bytes() for p in private]
        # 读口仍是宿主自己的：审后改过正文它就不认，改回来照发
        story, own = root / data["publication"]["document"]["path"], ["--request-file", data["request_file"]]
        kept = story.read_bytes()
        story.write_bytes(kept + b"\n<!-- later edit -->\n")
        self.assertEqual("review_required", cli("publish", "--archive", *own, ok=False)["reason"])
        story.write_bytes(kept)
        sent = cli("publish", "--archive", *own)
        self.assertEqual((True, "standalone_archive", True), (sent["ok"], sent["mode"], sent["verified"]), sent)
        self.assertEqual([one.encode("utf8"), two.encode("utf8")], [(tdir/"attachments"/f).read_bytes() for f in ("f1.svg", "f2.svg")])
        self.assertFalse((tdir/"attachments"/self.LOCAL).exists())
        self.assertEqual(before, [p.read_bytes() for p in private], "独立归档改了原请求的状态")
        # 幂等重跑不再重复写。往下要造出宿主各种回答，改用固定回件
        request = answers(data)
        self.assertTrue(cli("publish", "--archive", *request).get("reused"))

        # 3) 审后改正文或同名换图：宿主说现稿不是已审那一版，就不发
        self.assertEqual("review_required", cli("publish", "--archive", *answers(
            data, local_current=False, review={"required": True, "verdict": "ready", "current": False}), ok=False)["reason"])
        #    查询以后才换的字节，发送前按本次授权的摘要再核一遍
        story, request = root / data["publication"]["document"]["path"], answers(data)
        for file, reason in ((story, "document_changed"), (story.parent/"figures/publish/f1.svg", "attachment_changed")):
            kept = file.read_bytes()
            file.write_bytes(kept + b"\n<!-- later edit -->\n")
            self.assertEqual(reason, cli("publish", "--archive", *request, ok=False)["reason"])
            file.write_bytes(kept)

        # 4) 原请求是 AR18 的，命令却指向 AR99：访问渠道前就拒绝
        wrong = cli("publish", "--archive", *request, feature="AR99", ok=False)
        self.assertEqual("request_target_mismatch", wrong.get("error", {}).get("rule") or wrong.get("reason"))
        self.assertFalse((sys_dir / "AR99").exists())

        # 5) 发布目录里多出来的旧图不传，也不挡住
        extra = story.parent / "figures" / "publish" / "stale.svg"
        extra.write_text(one, encoding="utf8")
        self.assertTrue(cli("publish", "--archive", *request).get("reused"))
        self.assertFalse((tdir/"attachments/stale.svg").exists())
        extra.unlink()

        # 6) 远端被第三方改过就停；只有认准集合与那一版远端的确认才放行，读回带渠道的引用证据
        (tdir / "design.md").write_bytes(b"Third-Party Remote Edit V2")
        drift = cli("publish", "--archive", *request, ok=False)
        self.assertEqual("version_conflict", drift["reason"])
        self.assertEqual(b"Third-Party Remote Edit V2", (tdir / "design.md").read_bytes())
        chosen = cli("publish", "--status", *request)["selection_sha256"]
        self.assertRegex(chosen, r"^[0-9a-f]{64}$")
        self.assertEqual("selection_mismatch", cli("publish", "--archive", *request, "--selection-sha256", "0" * 64, ok=False)["reason"])
        self.assertEqual("selection_required", cli("publish", "--archive", *request, "--sha256", data["publication"]["document"]["sha256"], ok=False)["reason"])
        stale_confirm = {"revision": "sha256:" + ("1" * 64), "sha256": "1" * 64}
        self.assertEqual("version_conflict", cli("publish", "--archive", *request, "--selection-sha256", chosen, "--confirm-remote", json.dumps(stale_confirm), ok=False)["reason"])
        confirmed = cli("publish", "--archive", *request, "--selection-sha256", chosen, "--confirm-remote", json.dumps(drift["remote_version"]))
        evidence = confirmed["readback"].get("reference_evidence", "")
        self.assertTrue("resolved" in evidence and "attachments/f1.svg" in evidence, confirmed["readback"])

        # 7) 观察器逐件核附件：远端少一张时，正文一致也要报
        with mock.patch.dict(os.environ, as_candidate(root)):
            seen = end_target.observe_native(root, "", (), feature="AR18", publication_requests=(data["request_file"],))["story_publication"]
        submitted = lambda: end_target.story_submitted(root, "doc/features", "AR18", sys_dir, story_build=CLI, native_publication=seen)  # noqa: E731
        self.assertEqual([], submitted())
        remote_two = tdir / "attachments" / "f2.svg"
        kept = remote_two.read_bytes()
        remote_two.unlink()
        self.assertTrue(any("f2.svg" in m for m in submitted()), submitted())
        remote_two.write_bytes(kept)

        # 8) 原请求的实际输出根对 status、view、恢复一致；恢复只动远端正文，不改本地稿
        status = cli("status", *request)
        self.assertEqual((True, data["publication"]["document"]["path"]), (status["story"], status["story_path"]))
        self.assertEqual(status["output_root"], cli("view", *request, "--mode", "status")["feature_dir"])
        mine = story.read_bytes()
        cli("publish", "--restore", *request, "--archive-id", confirmed["archive_id"])
        self.assertEqual(b"Third-Party Remote Edit V2", (tdir / "design.md").read_bytes())
        self.assertEqual(mine, story.read_bytes())

        # 9) 缺渠道脚本时直说缺什么，不报成写入状态未知
        (root / "doc/extensions/devops/adapters/scripts/archive.js").unlink()
        missing = subprocess.run(["node", "doc/extensions/devops/base/hooks/blueprint/archive-story.mjs"], cwd=root, env=env, input=json.dumps({
            "project_root": str(root), "output_root": status["output_root"], "receipt_path": Path(data["request_file"]).with_name("missing.receipt.json").as_posix(),
            "recover_only": False, "locator": "AR18", "subject_id": "AR18", "request_file": data["request_file"], "basis": {"kind": "trivial", "sha256": "a" * 64},
            "document": data["publication"]["document"], "attachments": [], "attachment_uses": [], "expected_references": [], "requires_reference_evidence": False, "baseline": {"revision": "r1", "sha256": "b" * 64},
        }), capture_output=True, text=True, encoding="utf8", timeout=80)
        self.assertEqual(0, missing.returncode, missing.stderr)
        self.assertEqual("adapter_missing", json.loads(missing.stdout)["reason"])


class Feedback(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name)
        consumer(self.root)
        self.adapter=self.root/"doc/extensions/devops/adapters"
        (self.root/"framework.config.json").write_text("{}",encoding="utf8")
        self.env={**os.environ,"TEMP":str(self.root),"TMP":str(self.root)}

    def test_feedback_transfers_original_message(self):
        # F5：通用 CLI 不猜测目标脚本名，在解析需求编号前分流并原样交接给目标 adapters/skills/feedback/SKILL.md
        msg='  多行问题\n"原话"  '
        folder=self.adapter/"skills/feedback"
        def submit():
            proc=subprocess.run(["node",CLI,"feedback","--text",msg],cwd=self.root,env=self.env,capture_output=True,text=True,encoding="utf8",timeout=80)
            self.assertEqual(0,proc.returncode,proc.stdout+proc.stderr)
            return json.loads(proc.stdout)
        # 1) 有目标反馈 Skill：返回 handoff、保留原话与 Skill 路径、不提前声称已发送
        handoff=submit()
        self.assertEqual("handoff",handoff["status"])
        self.assertFalse(handoff["sent"])
        self.assertEqual(msg,handoff["message"])
        self.assertTrue(handoff["skill_path"].endswith("adapters/skills/feedback/SKILL.md"))
        # 2) 照交接回件里的 Skill 位置找到脚本运行：说清是模拟，并给出保存位置，不带“已收到”的编号
        mock_proc=subprocess.run(
            ["node",str((self.root/handoff["skill_path"]).parent/"record-mock.mjs")],cwd=self.root,env=self.env,
            input=handoff["message"].encode("utf8"),capture_output=True,timeout=30,
        )
        self.assertEqual(0,mock_proc.returncode,mock_proc.stderr.decode("utf8",errors="replace"))
        mock_receipt=json.loads(mock_proc.stdout.decode("utf8"))
        self.assertEqual("simulated",mock_receipt["status"])
        self.assertNotIn("operation_id",mock_receipt)
        self.assertEqual(msg,json.loads(Path(mock_receipt["saved_to"]).read_bytes())["message"])
        for status in ("simulated","received","failed","unknown"):
            self.assertIn(f"`{status}`",(folder/"SKILL.md").read_text(encoding="utf8"))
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
