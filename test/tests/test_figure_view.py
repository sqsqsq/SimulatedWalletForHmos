"""内嵌图解析、受权同图切换、读回与原件保全。"""
import json
import hashlib
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from ext_workspace import managed_story, use_host_replies
from test_knowledge_task import consumer, native
from test_s03_story_and_svg import CLI, DRAFT, invoke


def svg(extra=""):
    return f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 400 200"><text x="10" y="20">提交</text>{extra}</svg>\n'


def bound_svg(mmd_path, extra=""):
    norm = mmd_path.read_text(encoding="utf8").replace("\r\n", "\n").encode("utf8")
    digest = hashlib.sha256(norm).hexdigest()
    return f'<!-- story-figure-source-sha256:{digest} -->\n' + svg(extra)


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
            picture.write_text(bound_svg(mirror),encoding="utf8")
            view("svg")
            self.assertIn(picture.name,file.read_text(encoding="utf8"))
            before=file.read_bytes()
            self.assertTrue(invoke(root,"check","--feature","VIEW")["structure_ok"])
            self.assertEqual(before,file.read_bytes())
            view("mermaid")
            self.assertIn("返回首页",file.read_text(encoding="utf8"))
            self.assertFalse(list(ar.rglob("*.cmd")))
            picture.write_text(svg('<image href="missing.png"/>'),encoding="utf8")
            self.assertFalse(view("status")["items"][0]["display_ready"])
            self.assertTrue(view("svg")["kept"])
            self.assertIn("返回首页",file.read_text(encoding="utf8"))

    def test_first_enhancement_from_status_and_back(self):
        for features in ("doc/features","work/my features"):
            with self.subTest(features=features),tempfile.TemporaryDirectory() as tmp:
                root=Path(tmp)
                consumer(root)
                config=root/"framework.config.json"
                cfg=json.loads(config.read_bytes())
                cfg["paths"]["features_dir"]=features
                config.write_text(json.dumps(cfg),encoding="utf8")
                home=root/features/"VIEW"
                story=home/"AR/story.md"
                story.parent.mkdir(parents=True)
                fence=DRAFT[DRAFT.index("~~~mermaid"):DRAFT.index("## 6.")]
                tail=("\r\n手工说明  \n"+fence.replace("\n","\r\n")+"末行不补换行").encode()
                original=DRAFT.encode()+tail
                story.write_bytes(original)

                def view(mode,*args,ok=True):
                    return invoke(root,"view","--feature","VIEW","--mode",mode,*args,ok=ok)
                def update(action,*args,data=None,ok=True):
                    extra=["--data",json.dumps(data)] if data is not None else []
                    return invoke(root,"update","--feature","VIEW","--update-id","one","--action",action,*args,*extra,ok=ok)
                status=view("status")
                self.assertTrue(status["applicable"] and status["complete"],status)
                first,other=status["figures"]
                self.assertNotEqual(first["id"],other["id"])
                self.assertTrue(first["line"]<other["line"])
                self.assertEqual("inline",first["state"])
                self.assertFalse(first["display_ready"])
                self.assertIn(first["id"],str(view("toggle")["kept"]))
                self.assertEqual(original,story.read_bytes())
                self.assertEqual([story],list(story.parent.rglob("*")))
                selected=["--id",first["id"]]
                paths=first["paths"]
                files={ref:root/status["feature_dir"]/ref for ref in paths.values()}
                live=[files[paths["source"]],files[paths["svg"]]]
                self.assertEqual(story,files[paths["story"]])
                before=update("inputs","--request","只改善第一张图",data={"targets":list(files)})
                self.assertEqual(hashlib.sha256(original).hexdigest(),before["before"][paths["story"]])
                self.assertIsNone(before["before"][paths["source"]])
                self.assertIsNone(before["before"][paths["svg"]])
                cand_rel=before["candidates"]["AR/story.md"]
                cand=home/cand_rel
                mirror,art=(home/before["candidates"][paths[k]] for k in ("source","svg"))
                cand_opt=["--candidate",cand_rel]
                view("prepare","--id",*cand_opt,ok=False)
                self.assertEqual(original,story.read_bytes())
                prepared=view("prepare",*selected,*cand_opt)
                self.assertEqual({cand_rel,before["candidates"][paths["source"]]},{item["rel"] for item in prepared["writes"]})
                self.assertEqual(original,story.read_bytes(),"更新轮次 view --candidate 不得提前覆写现场正文")
                self.assertFalse(any(p.exists() for p in live))
                self.assertEqual(fence.splitlines()[1:-1],mirror.read_text(encoding="utf8").splitlines())
                again=view("status",*cand_opt)
                self.assertEqual(before["candidates"],{ref:again["figures"][0]["paths"][k] for k,ref in paths.items()})
                self.assertEqual(other["id"],again["figures"][1]["id"])
                self.assertTrue(again["complete"])
                self.assertEqual("no-svg",again["figures"][0]["state"])
                self.assertTrue(cand.read_bytes().endswith(tail))
                self.assertFalse((home/other["paths"]["source"]).exists())
                art.parent.mkdir(parents=True,exist_ok=True)
                art.write_text(bound_svg(mirror),encoding="utf8")
                self.assertTrue(view("status",*cand_opt)["figures"][0]["display_ready"])
                view("toggle",*selected,*cand_opt)
                self.assertIn(art.name,cand.read_text(encoding="utf8"))
                view("mermaid",*selected,*cand_opt)
                cand.write_bytes(cand.read_bytes().replace(b"flowchart LR",b"flowchart TD",1))
                drift=cand.read_bytes()
                self.assertFalse(view("status",*cand_opt)["complete"])
                self.assertFalse(view("status",*cand_opt)["figures"][0]["display_ready"])
                view("svg",*selected,*cand_opt,ok=False)
                self.assertEqual(drift,cand.read_bytes())
                self.assertIn(b"flowchart LR",mirror.read_bytes())
                view("prepare",*selected,*cand_opt,ok=False)
                self.assertIn(b"flowchart LR",mirror.read_bytes())
                view("prepare",*selected,"--sync","story",*cand_opt)
                self.assertIn(b"flowchart TD",mirror.read_bytes())
                art.write_text(bound_svg(mirror).replace("400 200","200 400"),encoding="utf8")
                view("svg",*selected,*cand_opt)
                self.assertTrue(cand.read_bytes().endswith(tail))
                self.assertIn(art.name,cand.read_text(encoding="utf8"))
                # 没合入不能关闭；合入时图源、成图和正文一起写并当场结案，之后能逐字节撤回
                self.assertEqual("open",update("close",data={},ok=False)["status"])
                self.assertFalse(any(p.exists() for p in live))
                applied=update("apply")
                self.assertEqual((set(files),"closed"),(set(applied["applied_files"]),applied["status"]),applied)
                self.assertTrue(story.read_bytes().endswith(tail))
                self.assertIn(art.name,story.read_text(encoding="utf8"))
                self.assertEqual("restored",update("restore")["status"])
                self.assertEqual(original,story.read_bytes())
                self.assertFalse(any(p.exists() for p in live))
                mirror,art=live
                mirror.write_bytes(b"human work")
                clash=view("status")
                self.assertEqual("source-conflict",clash["figures"][0]["state"])
                view("prepare",*selected,ok=False)
                self.assertEqual(b"human work",mirror.read_bytes())
                story.write_bytes(original.replace(b"flowchart LR",b"flowchart BT"))
                view("prepare",*selected,ok=False)
                self.assertFalse(art.exists())

    def test_changing_a_live_figure_asks_who_owns_the_draft_first(self):
        """看图入口改现稿，和 `update` 问同一个归属；不是本轮候选的路径不能当候选；候选里照常改，现稿不动。"""
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            consumer(root)
            home = root / "doc/features/VIEW"
            story = home / "AR/story.md"
            story.parent.mkdir(parents=True)
            story.write_text(DRAFT, encoding="utf8")
            run = lambda *args, ok=True: invoke(root, *args, "--feature", "VIEW", ok=ok)
            view = lambda mode, *args, ok=True: run("view", "--mode", mode, *args, ok=ok)
            files = lambda: {p.relative_to(home).as_posix(): p.read_bytes() for p in home.rglob("*") if p.is_file()}
            figure, = view("status")["figures"]
            round_ = run("update", "--update-id", "one", "--action", "inputs", "--request", "改善图", "--data", json.dumps({"targets": list(figure["paths"].values())}))
            cand = round_["candidates"]["AR/story.md"]
            (home / "AR/story-src/updates/none/candidates").mkdir(parents=True)
            (home / "AR/story-src/updates/none/candidates/story.md").write_text(DRAFT, encoding="utf8")
            working = {"publication": {"complete": False}, "request": {"complete": False, "next_action": "resume_publication"}}
            before = files()
            for name, reason in (("在办", "owned_by_request"), ("查不清", "owner_unverified")):
                with self.subTest(name):
                    managed_story(root, "VIEW", story, **working)
                    if name == "查不清":
                        use_host_replies(root, requests={"status": "unavailable", "reason": "索引读不了", "recovery": "重跑查询"})
                    for mode in ("prepare", "mermaid", "svg", "toggle"):
                        out = view(mode, ok=False)
                        self.assertEqual(reason, out.get("reason") or out["error"]["rule"], out)
                    for fake in ("AR/story.md", "AR/story-src/updates/none/candidates/story.md", "AR/story-src/updates/../candidates/story.md", "AR/story-src/updates/one/candidates/../../../../story.md"):
                        self.assertEqual("invalid_candidate", view("prepare", "--candidate", fake, ok=False)["error"]["rule"], fake)
                    self.assertEqual(before, files())
                    # 真候选照常准备，写的都在候选目录里
                    wrote = view("prepare", "--candidate", cand)["writes"]
                    self.assertEqual({cand, round_["candidates"][figure["paths"]["source"]]}, {w["rel"] for w in wrote})
                    self.assertEqual(before, {k: v for k, v in files().items() if k in before and k != cand} | {cand: before[cand]})
                    for rel in (w["rel"] for w in wrote):
                        (home / rel).write_bytes(before[rel]) if rel in before else (home / rel).unlink()
            # 办完了：签入的图照常在现稿上切换，没签入的位置不读也不写，指去开一轮
            managed_story(root, "VIEW", story)
            out = view("prepare", ok=False)
            self.assertIn("targets", out["problems"][0])
            self.assertEqual(before, files())
            use_host_replies(root, requests=[], delivery=[])
            view("prepare")
            mirror = home / figure["paths"]["source"]
            picture = home / figure["paths"]["svg"]
            picture.parent.mkdir(parents=True, exist_ok=True)
            picture.write_text(bound_svg(mirror), encoding="utf8")
            row = lambda p: {"path": p.relative_to(root).as_posix(), "sha256": hashlib.sha256(p.read_bytes()).hexdigest()}
            managed_story(root, "VIEW", story, publication={"resources": [row(picture)], "editor_sources": [{"resource": row(picture)["path"], "source": row(mirror)["path"]}]})
            self.assertTrue(view("status")["figures"][0]["display_ready"])
            self.assertTrue(view("svg")["changed"])
            self.assertIn(picture.name, story.read_text(encoding="utf8"))
            self.assertTrue(view("mermaid")["changed"])

    def test_s10_managed_write_paths_story_tool_and_rejection_boundaries(self):
        """S10：受管 6 写域与 story-local-tool 渲染/复制、应传集分离（publish+attachments vs local）及各类拒收边界。"""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            consumer(root, installed=True)
            feat = "FIG-S10"
            froot = root / "doc/features" / feat
            src_fig = froot / "AR/story-src/figures"
            src_fig.mkdir(parents=True, exist_ok=True)
            proto_in = root / "proto.png"
            proto_bytes = b"\x89PNG\r\n\x1a\n" + b"proto-payload-s10"
            proto_in.write_bytes(proto_bytes)

            f1 = src_fig / "flow-1.svg"
            f2 = src_fig / "flow-2.svg"
            floc = src_fig / "local-only.svg"
            fbad = src_fig / "bad-script.svg"
            f1.write_text(svg('<rect x="0" y="0" width="20" height="20"/>'), encoding="utf8")
            f2.write_text(svg('<circle cx="10" cy="10" r="8"/>'), encoding="utf8")
            floc.write_text(svg('<line x1="0" y1="0" x2="10" y2="10"/>'), encoding="utf8")
            fbad.write_text(svg('<script>alert(1)</script>'), encoding="utf8")

            # 1) 无本地 sharp 时请求 PNG：必须返回 renderer_unavailable 且不生成占位 PNG
            no_sharp = native(root, r"""
              const url = require('node:url').pathToFileURL(path.join(projectRoot, 'doc/extensions/devops/base/hooks/blueprint/story-tool.mjs'));
              import(url).then(async ({ default: tool }) => {
                const feat = args[0];
                const allowed = [
                  { path: `doc/features/${feat}/AR/figures/publish`, match: 'prefix' },
                  { path: `doc/features/${feat}/AR/story-src/views`, match: 'prefix' },
                  { path: `doc/features/${feat}/AR/figures/local`, match: 'prefix' },
                  { path: `doc/features/${feat}/AR/attachments`, match: 'prefix' },
                ];
                const base = { project_root: projectRoot, output_root: `doc/features/${feat}`, allowed_writes: allowed };
                const noRenderer = await tool({ ...base, input: [`doc/features/${feat}/AR/story-src/figures/flow-1.svg`],
                  output: [`doc/features/${feat}/AR/figures/publish/flow-1.svg`, `doc/features/${feat}/AR/story-src/views/flow-1.png`] });
                const badSvg = await tool({ ...base, input: [`doc/features/${feat}/AR/story-src/figures/bad-script.svg`],
                  output: [`doc/features/${feat}/AR/figures/publish/bad.svg`] });
                const crossFeat = await tool({ ...base, input: [`doc/features/${feat}/AR/story-src/figures/flow-1.svg`],
                  output: ['doc/features/OTHER/AR/figures/publish/flow-1.svg'] });
                console.log(JSON.stringify({ noRenderer, badSvg, crossFeat }));
              });
            """, feat)
            self.assertEqual("waiting", no_sharp["noRenderer"]["status"])
            self.assertEqual("renderer_unavailable", no_sharp["noRenderer"]["reason"])
            self.assertFalse((froot / "AR/story-src/views/flow-1.png").exists(), "无渲染器不得写占位 PNG")
            self.assertEqual("waiting", no_sharp["badSvg"]["status"])
            self.assertEqual("invalid_svg_source", no_sharp["badSvg"]["reason"])
            self.assertEqual("waiting", no_sharp["crossFeat"]["status"])
            self.assertEqual("output_outside_scope", no_sharp["crossFeat"]["reason"])

            # 2) 在隔离目标工程根安装本地 sharp 模块：story-tool 经 createRequire 解析生成真实 PNG + 复制 publish/local/attachments
            sharp_dir = root / "node_modules/sharp"
            sharp_dir.mkdir(parents=True, exist_ok=True)
            (root / "package.json").write_text('{"name":"s10-target"}\n', encoding="utf8")
            (sharp_dir / "package.json").write_text('{"name":"sharp","version":"0.33.0","main":"index.js"}\n', encoding="utf8")
            (sharp_dir / "index.js").write_text(
                "module.exports = function sharp(buf) {\n"
                "  return {\n"
                "    png() { return { async toBuffer() { return Buffer.concat([Buffer.from([0x89,0x50,0x4e,0x47,0x0d,0x0a,0x1a,0x0a]), Buffer.from(String(buf.length))]); } }; },\n"
                "    async metadata() { return { width: 400, height: 200 }; }\n"
                "  };\n"
                "};\n"
                "module.exports.versions = { sharp: '0.33.0' };\n",
                encoding="utf8",
            )

            delivered = native(root, r"""
              const toolUrl = require('node:url').pathToFileURL(path.join(projectRoot, 'doc/extensions/devops/base/hooks/blueprint/story-tool.mjs'));
              const checkUrl = require('node:url').pathToFileURL(path.join(projectRoot, 'doc/extensions/devops/base/skills/story/scripts/core/story-check.mjs'));
              const artifacts = utils('publication-artifacts');
              const author = bundle.bindings.find(b => b.enabled && b.id === 'story-write-knowledge');
              (async () => {
                const { default: tool } = await import(toolUrl);
                const { describeStory, readStoryInputs } = await import(checkUrl);
                const relations = (storyPath, editorSources) => {
                  const problems = describeStory({ storyPath, editorSources, ...readStoryInputs(projectRoot, { storyPath, outputRoot: `doc/features/${args[0]}` }) }).findings.map(f => f.problem);
                  return { ok: !problems.length, problems };
                };
                const feat = args[0];
                const outRoot = path.join(projectRoot, 'doc/features', feat);
                const scope = artifacts.resolvePublicationWriteScope(projectRoot, outRoot, author, 'design-publication-author', [author.absPath], [], [], []);
                const allowed = scope.domains.map(d => ({ path: d.path, match: d.match }));
                const common = { project_root: projectRoot, output_root: scope.outputRoot, allowed_writes: allowed };

                const r1 = await tool({ ...common, input: [`doc/features/${feat}/AR/story-src/figures/flow-1.svg`],
                  output: [`doc/features/${feat}/AR/figures/publish/flow-1.svg`, `doc/features/${feat}/AR/story-src/views/flow-1.png`] });
                const r2 = await tool({ ...common, input: [`doc/features/${feat}/AR/story-src/figures/flow-2.svg`],
                  output: [`doc/features/${feat}/AR/figures/publish/flow-2.svg`, `doc/features/${feat}/AR/story-src/views/flow-2.png`] });
                const r3 = await tool({ ...common, input: [`doc/features/${feat}/AR/story-src/figures/local-only.svg`],
                  output: [`doc/features/${feat}/AR/figures/local/local-only.svg`] });
                const r4 = await tool({ ...common, input: ['proto.png'], output: [`doc/features/${feat}/AR/attachments/proto.png`] });

                const storyBody = args[1]
                  + "\n![flow-1](figures/publish/flow-1.svg)\n![flow-2](figures/publish/flow-2.svg)\n![proto](attachments/proto.png)\n";
                fs.writeFileSync(path.join(projectRoot, scope.document), storyBody, 'utf8');

                const ready = {
                  document: scope.document,
                  resources: [
                    `doc/features/${feat}/AR/figures/publish/flow-1.svg`,
                    `doc/features/${feat}/AR/figures/publish/flow-2.svg`,
                    `doc/features/${feat}/AR/figures/local/local-only.svg`,
                    `doc/features/${feat}/AR/attachments/proto.png`,
                  ],
                  editor_sources: [
                    { resource: `doc/features/${feat}/AR/figures/publish/flow-1.svg`, source: `doc/features/${feat}/AR/story-src/figures/flow-1.svg` },
                    { resource: `doc/features/${feat}/AR/figures/publish/flow-2.svg`, source: `doc/features/${feat}/AR/story-src/figures/flow-2.svg` },
                    { resource: `doc/features/${feat}/AR/figures/local/local-only.svg`, source: `doc/features/${feat}/AR/story-src/figures/local-only.svg` },
                  ],
                  view_paths: [`doc/features/${feat}/AR/story-src/views/flow-1.png`, `doc/features/${feat}/AR/story-src/views/flow-2.png`],
                };
                const draft = artifacts.collectPublicationDraft(scope, 'basis-s10', ready, 'inv-1');
                const archiveItems = draft.resources.filter(r => r.remote_name);
                const srcOk = relations(scope.document, ready.editor_sources);
                const badPngSrc = relations(scope.document, [
                  { resource: ready.resources[0], source: ready.view_paths[0] }
                ]);
                const badFrag = relations(scope.document, [
                  { resource: ready.resources[0], source: `${scope.document}#no-such-block` }
                ]);

                // 缺编辑源必须被 collectPublicationDraft 拒收
                let missingEditorErr = null;
                try { artifacts.collectPublicationDraft(scope, 'basis-s10', { ...ready, editor_sources: ready.editor_sources.slice(0, 1) }); }
                catch (e) { missingEditorErr = e.message; }

                // 目录里多出来的同名旧件不进应传集；作者把两件同名的都列上才拒收
                fs.writeFileSync(path.join(outRoot, 'AR/attachments/flow-1.svg'), '<svg/>', 'utf8');
                const leftover = artifacts.collectPublicationDraft(scope, 'basis-s10', ready).resources.filter(r => r.remote_name).map(r => r.path);
                let dupRemoteErr = null;
                try { artifacts.collectPublicationDraft(scope, 'basis-s10', { ...ready, resources: [...ready.resources, `doc/features/${feat}/AR/attachments/flow-1.svg`] }); }
                catch (e) { dupRemoteErr = e.message; }

                console.log(JSON.stringify({ leftover, r1, r2, r3, r4, archiveItems, srcOk, badPngSrc, badFrag, missingEditorErr, dupRemoteErr }));
              })();
            """, feat, DRAFT)

            self.assertEqual("success", delivered["r1"]["status"])
            self.assertEqual("success", delivered["r2"]["status"])
            self.assertEqual("success", delivered["r3"]["status"])
            self.assertEqual("success", delivered["r4"]["status"])
            self.assertEqual(proto_bytes, (froot / "AR/attachments/proto.png").read_bytes())
            # 应传集只包含 publish/ 与 attachments/，不包含 local/
            remote_names = [item["remote_name"] for item in delivered["archiveItems"]]
            self.assertEqual({"flow-1.svg", "flow-2.svg", "proto.png"}, set(remote_names))
            self.assertTrue(delivered["srcOk"]["ok"], delivered["srcOk"])
            self.assertIn("显示副本或 PNG 不得反充编辑源", str(delivered["badPngSrc"]["problems"]))
            self.assertIn("内嵌编辑源片段不存在", str(delivered["badFrag"]["problems"]))
            self.assertIn("编辑源", delivered["missingEditorErr"] or "")
            self.assertEqual({f"doc/features/{feat}/AR/{f}" for f in ("figures/publish/flow-1.svg", "figures/publish/flow-2.svg", "attachments/proto.png")}, set(delivered["leftover"]))
            self.assertIn("名称重复", delivered["dupRemoteErr"] or "")

    def test_rework_r04_r15_source_binding_stale_mirror_and_exact_cli_write(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            consumer(root)
            feat = "R04FIG"
            froot = root / "doc/features" / feat
            story = froot / "AR/story.md"
            story.parent.mkdir(parents=True, exist_ok=True)
            story.write_text(DRAFT, encoding="utf8")

            # 1) 登记正式图并用 story-tool.mjs 二输入模式写入带源摘要的 SVG
            invoke(root, "view", "--feature", feat, "--mode", "prepare")
            st0 = invoke(root, "view", "--feature", feat, "--mode", "status")
            fid = st0["figures"][0]["id"]
            src_mmd = froot / "AR/story-src/figures" / f"{fid}.mmd"
            self.assertTrue(src_mmd.is_file())
            draft_svg = froot / "AR/story-src/figures" / f"{fid}.svg"
            draft_svg.write_text(svg(), encoding="utf8")
            pub_svg_rel = f"doc/features/{feat}/AR/figures/{fid}.svg"
            tool = root / "doc/extensions/devops/base/hooks/blueprint/story-tool.mjs"
            # CLI --allowed-write 精确文件路径不能越权写同目录兄弟文件
            sibling_rel = f"doc/features/{feat}/AR/figures/sibling.svg"
            bad_write = subprocess.run(
                ["node", str(tool), "--project-root", str(root), "--action", "write-figure",
                 "--input", str(draft_svg.relative_to(root).as_posix()),
                 "--input", str(src_mmd.relative_to(root).as_posix()),
                 "--output", sibling_rel, "--allowed-write", pub_svg_rel],
                cwd=root, capture_output=True, text=True, encoding="utf8", timeout=60,
            )
            self.assertNotEqual(0, bad_write.returncode, bad_write.stdout + bad_write.stderr)
            self.assertFalse((root / sibling_rel).exists())

            # 正常二输入写入同图 SVG（打上 story-figure-source-sha256）
            ok_write = subprocess.run(
                ["node", str(tool), "--project-root", str(root), "--action", "write-figure",
                 "--input", str(draft_svg.relative_to(root).as_posix()),
                 "--input", str(src_mmd.relative_to(root).as_posix()),
                 "--output", pub_svg_rel, "--allowed-write", pub_svg_rel],
                cwd=root, capture_output=True, text=True, encoding="utf8", timeout=60,
            )
            self.assertEqual(0, ok_write.returncode, ok_write.stdout + ok_write.stderr)
            self.assertIn("story-figure-source-sha256:", (root / pub_svg_rel).read_text(encoding="utf8"))

            st_fresh = invoke(root, "view", "--feature", feat, "--mode", "status")
            self.assertTrue(st_fresh["figures"][0]["display_ready"], st_fresh)
            # 修改正文中的 Mermaid 源并 prepare --id 同步镜像后，旧 SVG 立即失效（svg-stale / display_ready=False）
            story.write_text(story.read_text(encoding="utf8").replace("B[刷新余额]", "B[校验额度]\n B --> C[结束]"), encoding="utf8")
            invoke(root, "view", "--feature", feat, "--mode", "prepare", "--id", fid, ok=False)
            invoke(root, "view", "--feature", feat, "--mode", "prepare", "--id", fid, "--sync", "story")
            st_stale = invoke(root, "view", "--feature", feat, "--mode", "status")
            self.assertEqual("svg-stale", st_stale["figures"][0]["state"], st_stale)
            self.assertFalse(st_stale["figures"][0]["display_ready"], st_stale)

            # 2) 正文图块损坏时，普通 prepare --id 拒绝静默用镜像覆写
            damaged_text = story.read_text(encoding="utf8").replace("```mermaid\n", "", 1)
            story.write_text(damaged_text, encoding="utf8")
            before_bytes = story.read_bytes()
            bad_prep = invoke(root, "view", "--feature", feat, "--mode", "prepare", "--id", fid, ok=False)
            self.assertEqual(before_bytes, story.read_bytes(), "普通 prepare 不得静默覆写损坏块")
            self.assertTrue(bad_prep, bad_prep)

            # 3) R15: 缺少源绑定的旧 SVG 保留在盘但标 svg-unbound（不可自动切入）
            story.write_text(DRAFT, encoding="utf8")
            (froot / "AR/figures" / f"{fid}.svg").unlink(missing_ok=True)
            (froot / "AR/story-src/figures" / f"{fid}.mmd").unlink(missing_ok=True)
            invoke(root, "view", "--feature", feat, "--mode", "prepare")
            fid2 = invoke(root, "view", "--feature", feat, "--mode", "status")["figures"][0]["id"]
            unbound_svg = froot / "AR/figures/publish" / f"{fid2}.svg"
            unbound_svg.parent.mkdir(parents=True, exist_ok=True)
            unbound_svg.write_text(svg(), encoding="utf8")
            st_unbound = invoke(root, "view", "--feature", feat, "--mode", "status")
            self.assertEqual("svg-unbound", st_unbound["figures"][0]["state"], st_unbound)
            self.assertFalse(st_unbound["figures"][0]["display_ready"])
            kept_res = invoke(root, "view", "--feature", feat, "--mode", "svg", "--id", fid2)
            self.assertTrue(kept_res["kept"], kept_res)
            self.assertTrue(unbound_svg.is_file(), "旧无绑定图必须保留供对照")

            # 4) R04: 有意义的中文替代文字可被接受并在 svg -> mermaid -> svg 切换间保留
            mmd2 = froot / "AR/story-src/figures" / f"{fid2}.mmd"
            unbound_svg.write_text(bound_svg(mmd2), encoding="utf8")
            invoke(root, "view", "--feature", feat, "--mode", "svg", "--id", fid2)
            story.write_text(
                story.read_text(encoding="utf8").replace(f"![{fid2}](", "![用户办理流程]("),
                encoding="utf8",
            )
            self.assertTrue(invoke(root, "check", "--feature", feat)["structure_ok"])
            invoke(root, "view", "--feature", feat, "--mode", "mermaid", "--id", fid2)
            invoke(root, "view", "--feature", feat, "--mode", "svg", "--id", fid2)
            self.assertIn(f"![用户办理流程](figures/publish/{fid2}.svg)", story.read_text(encoding="utf8"))

            # 5) R15: 跨图片段（flow-a.svg 指到 #flow-b）须被拒绝
            cross_res = native(root, r"""
              const url = require('node:url').pathToFileURL(path.join(projectRoot,
                'doc/extensions/devops/base/skills/story/scripts/core/story-check.mjs'));
              import(url).then(({ describeStory }) => {
                const md = [
                  '<!-- story-figure:flow-a:begin -->', '```mermaid', 'flowchart LR', 'A-->B', '```', '<!-- story-figure:flow-a:end -->',
                  '<!-- story-figure:flow-b:begin -->', '```mermaid', 'flowchart LR', 'C-->D', '```', '<!-- story-figure:flow-b:end -->',
                ].join('\n') + '\n';
                const storyPath = `doc/features/${args[0]}/AR/story.md`;
                const problems = describeStory({ storyText: md, storyPath, editorSources: [{
                  resource: `doc/features/${args[0]}/AR/figures/publish/flow-a.svg`, source: `${storyPath}#flow-b`,
                }] }).findings.map(f => f.problem);
                console.log(JSON.stringify({ ok: !problems.length, problems }));
              });
            """, feat)
            self.assertFalse(cross_res["ok"], cross_res)
            self.assertTrue(any("跨图" in p for p in cross_res["problems"]), cross_res)

            # 6) 7.6 / R15: 已显示的 SVG 变成缺绑定（svg-unbound）后再次请求 --mode svg：保留原正文与原 SVG 不动，不写成 Mermaid 后宣称 kept
            story_before_kept = story.read_text(encoding="utf8")
            self.assertIn(f"![用户办理流程](figures/publish/{fid2}.svg)", story_before_kept)
            unbound_svg.write_text(svg(), encoding="utf8")  # 移除 source-sha256 绑定
            kept_displayed = invoke(root, "view", "--feature", feat, "--mode", "svg", "--id", fid2)
            self.assertTrue(kept_displayed["kept"], kept_displayed)
            self.assertFalse(kept_displayed["changed"], "缺同版依据时不得改写已显示 SVG 的正文块")
            self.assertEqual(story_before_kept, story.read_text(encoding="utf8"), "已显示 SVG 保留原件，不回写成 Mermaid")

            # 7) 7.6 / R02: story-tool 多输出依赖同一输入时先核可生成性，PNG 不可渲染时不落盘半截 SVG
            tool_script = root / "doc/extensions/devops/base/hooks/blueprint/story-tool.mjs"
            src_svg = froot / "AR/story-src/figures/atom.svg"
            src_mmd = froot / "AR/story-src/figures/atom.mmd"
            src_svg.write_text(svg(), encoding="utf8")
            src_mmd.write_text("flowchart LR\nA-->B\n", encoding="utf8")
            out_svg = froot / "AR/figures/publish/atom.svg"
            out_bad = froot / "AR/story-src/views/atom.webp"
            out_svg.unlink(missing_ok=True)
            out_bad.unlink(missing_ok=True)
            p_tool = subprocess.run(
                [
                    "node", str(tool_script),
                    "--project-root", str(root),
                    "--output-root", f"doc/features/{feat}",
                    "--input", f"doc/features/{feat}/AR/story-src/figures/atom.svg",
                    "--input", f"doc/features/{feat}/AR/story-src/figures/atom.mmd",
                    "--output", f"doc/features/{feat}/AR/figures/publish/atom.svg",
                    "--output", f"doc/features/{feat}/AR/story-src/views/atom.webp",
                    "--allowed-write", f"doc/features/{feat}/AR/figures/publish/atom.svg",
                    "--allowed-write", f"doc/features/{feat}/AR/story-src/views/atom.webp",
                ],
                cwd=root, capture_output=True, text=True, encoding="utf8", timeout=30,
            )
            self.assertNotEqual(0, p_tool.returncode)
            self.assertEqual("unsupported_output_format", json.loads(p_tool.stdout)["reason"])
            self.assertFalse(out_svg.exists(), "前置校验失败时不得先落盘第一个 SVG")

    def test_s02_story_tool_paths_native_authorization_matrix(self):
        """S02：通过真实 Maison extensionToolPaths 对照裸路径、真数组、含未签 SR、字符串化数组与用户禁写文件。"""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            consumer(root, installed=True)
            feat = "S02PATH"
            froot = root / "doc/features" / feat
            (froot / "AR/story-src/figures").mkdir(parents=True)
            (froot / "AR/story.md").write_text("# Story\n", encoding="utf8")
            (froot / "AR/story-src/figures/fig1.svg").write_text(svg(), encoding="utf8")
            (froot / "SR").mkdir(parents=True)
            (froot / "SR/unsigned.md").write_text("# Unsigned SR\n", encoding="utf8")
            (froot / "AR/readonly.md").write_text("# Readonly\n", encoding="utf8")

            res = native(root, r"""
              const scopeMod = require(path.join(projectRoot, 'framework/agents/deepseek-harness/managed-read-scope.cjs'));
              const feat = args[0];
              const rootReal = fs.realpathSync.native(projectRoot);
              const storyDoc = `doc/features/${feat}/AR/story.md`;
              const figSrc = `doc/features/${feat}/AR/story-src/figures/fig1.svg`;
              const pubOut = `doc/features/${feat}/AR/figures/publish/fig1.svg`;
              const unsignedSr = `doc/features/${feat}/SR/unsigned.md`;
              const readonlyOut = `doc/features/${feat}/AR/readonly.md`;
              const runDir = path.join(rootReal, 'doc/reports/run-s02');
              const spillDir = path.join(rootReal, 'doc/reports/spill-s02');
              const scope = scopeMod.createScope(rootReal, runDir, spillDir, {});
              const authority = {
                run: runDir,
                request: { context: { phase: 'design-publication-author' } },
                boundary: {
                  projectRoot: rootReal,
                  executionRole: 'author',
                  domains: [
                    { owner: 'design-publication-author', kind: 'artifact', match: 'exact', path: storyDoc },
                    { owner: 'design-publication-author', kind: 'artifact', match: 'prefix', path: `doc/features/${feat}/AR/figures/publish` },
                    { owner: 'design-publication-author', kind: 'artifact', match: 'prefix', path: `doc/features/${feat}/AR/story-src/figures` },
                  ],
                  excluded: [readonlyOut],
                },
                extensionTools: {
                  plugin_id: 'devops',
                  request_file: `doc/features/${feat}/request.json`,
                  output_root: `doc/features/${feat}`,
                  scratch_dir: `doc/features/${feat}/AR/story-src/views`,
                  read_paths: [storyDoc, figSrc],
                  bindings: [{ id: 'story-local-tool', ref: 'base/hooks/blueprint/story-tool.mjs' }],
                },
              };
              const call = (input, output) => scopeMod.extensionToolPaths(rootReal, scope, authority, { binding_id: 'story-local-tool', input, output }) ?? null;
              console.log(JSON.stringify({
                bare: call(figSrc, pubOut),
                realArray: call([figSrc], [pubOut]),
                withUnsignedSr: call([figSrc, unsignedSr], [pubOut]),
                stringifiedArray: call(JSON.stringify([figSrc]), pubOut),
                writeExcluded: call(figSrc, readonlyOut),
              }));
            """, feat)
            self.assertIsNotNone(res["bare"], "合法单文件裸路径应获准")
            self.assertEqual(res["bare"], res["realArray"], "真数组与单文件裸路径等价")
            self.assertIsNone(res["withUnsignedSr"], "包含未签 SR 路径的数组必须被拒")
            self.assertIsNone(res["stringifiedArray"], "把数组序列化为单个字符串必须被拒")
            self.assertIsNone(res["writeExcluded"], "写入用户明示禁写文件必须被拒")

    def test_s05_source_drift_protection_human_mirror_sync_and_stale_svg(self):
        """S05：正文不动仅镜像被人改的 source-drift：普通 prepare 拒覆盖、展示双方差异、核写前摘要防并发改写、显式双向同步且旧 SVG 不沿用。"""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            consumer(root)
            feat = "S05DRIFT"
            froot = root / "doc/features" / feat
            story = froot / "AR/story.md"
            story.parent.mkdir(parents=True)
            story.write_text(DRAFT, encoding="utf8")

            invoke(root, "view", "--feature", feat, "--mode", "prepare")
            st0 = invoke(root, "view", "--feature", feat, "--mode", "status")
            fid = st0["figures"][0]["id"]
            mirror = froot / "AR/story-src/figures" / f"{fid}.mmd"
            pub_svg = froot / "AR/figures/publish" / f"{fid}.svg"
            pub_svg.parent.mkdir(parents=True, exist_ok=True)
            pub_svg.write_text(bound_svg(mirror), encoding="utf8")
            self.assertTrue(invoke(root, "view", "--feature", feat, "--mode", "status")["figures"][0]["display_ready"])

            # 仅人工修改镜像，正文保持不动 -> source-drift
            story_before = story.read_bytes()
            human_mirror = "flowchart LR\n A[返回首页] --> B[人工修订节点]\n"
            mirror.write_text(human_mirror, encoding="utf8")
            st_drift = invoke(root, "view", "--feature", feat, "--mode", "status")
            fig_info = st_drift["figures"][0]
            self.assertEqual("source-drift", fig_info["state"])
            self.assertFalse(fig_info["display_ready"])
            diff = fig_info["drift_diff"]
            self.assertIn("人工修订节点", diff["mirror_source"])
            self.assertIn("刷新余额", diff["story_source"])

            # 普通 prepare 不得静默以正文覆盖人改镜像
            refused = invoke(root, "view", "--feature", feat, "--mode", "prepare", "--id", fid, ok=False)
            self.assertTrue(refused.get("drift_details"), refused)
            self.assertEqual(human_mirror, mirror.read_text(encoding="utf8"), "普通 prepare 必须保护人改镜像")
            self.assertEqual(story_before, story.read_bytes())

            # 写前摘要不匹配时拒绝同步
            stale_sync = invoke(root, "view", "--feature", feat, "--mode", "prepare", "--id", fid,
                                "--sync", "mirror", "--expected-mirror-sha", "0" * 64, ok=False)
            self.assertIn("再次变化", str(stale_sync["problems"]))
            self.assertEqual(story_before, story.read_bytes())

            # 明确选择 --sync mirror 且核前像一致 -> 将人改镜像同步回正文，且旧 SVG 自动标 svg-stale 不可切入
            ok_sync = invoke(root, "view", "--feature", feat, "--mode", "prepare", "--id", fid,
                             "--sync", "mirror", "--expected-story-sha", diff["story_sha256"],
                             "--expected-mirror-sha", diff["mirror_sha256"])
            self.assertTrue(ok_sync["changed"])
            self.assertIn("人工修订节点", story.read_text(encoding="utf8"))
            st_after = invoke(root, "view", "--feature", feat, "--mode", "status")
            self.assertEqual("svg-stale", st_after["figures"][0]["state"])
            self.assertFalse(st_after["figures"][0]["display_ready"])
            kept = invoke(root, "view", "--feature", feat, "--mode", "svg", "--id", fid)
            self.assertTrue(kept["kept"], "旧 SVG 不得被切入正文")
