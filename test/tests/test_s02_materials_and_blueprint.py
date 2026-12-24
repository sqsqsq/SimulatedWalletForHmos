"""独立取件与 Maison 来源绑定。宿主用户消息为离线输入，选择、取材、物化及独立预期读取均走固定包。"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile

import yaml
from pathlib import Path
from urllib.parse import unquote

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "test" / "scripts"))
from ext_workspace import DEV_EXT, DEV_SOURCE, link_framework, git_init_excluding_framework, installed_package  # noqa: E402

CLI = DEV_EXT / "base" / "skills" / "story" / "scripts" / "core" / "story-cli.mjs"
FETCH_SOURCE = DEV_EXT / "base" / "hooks" / "blueprint" / "fetch-source.mjs"
MATERIALS_MJS = DEV_EXT / "base" / "skills" / "story" / "scripts" / "core" / "materials.mjs"
CAR_KEY_SUPP = REPO_ROOT / "test" / "cases" / "car-key-sharing" / "supplements"
AUTO_TOPUP_SUPP = REPO_ROOT / "test" / "cases" / "auto-topup" / "supplements"
REQ_SYS_SRC = REPO_ROOT / "test" / "requirement-system"
DEMO_ADAPTERS = REPO_ROOT / "test/fixtures/demo-extension/adapters"
PNG_1X1 = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
)
REASON_RE = re.compile(r"^[a-z][a-z0-9_-]{0,63}$")
SHA64_RE = re.compile(r"^[0-9a-f]{64}$")
CTRL_RE = re.compile(r"[\x00-\x1f\x7f]")


def _run(cmd: list[str], cwd: Path, *, stdin: str | None = None, env: dict[str, str] | None = None) -> subprocess.CompletedProcess:
    full_env = {**os.environ, "PYTHONIOENCODING": "utf-8", **(env or {})}
    return subprocess.run(
        cmd,
        cwd=str(cwd),
        input=stdin,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=120,
        env=full_env,
    )


def _make_workspace(root: Path, *, with_adapters: bool = False) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    link_framework(root)
    if not with_adapters:
        shutil.copytree(DEV_SOURCE / "devops", root / "doc/extensions/devops", dirs_exist_ok=True)
    else:
        shutil.copytree(installed_package() / "doc/extensions", root / "doc/extensions")
        shutil.copytree(DEMO_ADAPTERS, root / "doc" / "extensions" / "devops" / "adapters", dirs_exist_ok=True)
    return root


def _run_hook_fetch(root: Path, payload: dict, *, env: dict[str, str] | None = None) -> tuple[int, dict, str]:
    hook_runner = root / "framework" / "harness" / "scripts" / "hook-runner.mjs"
    fetch_script = root / "doc" / "extensions" / "devops" / "base" / "hooks" / "blueprint" / "fetch-source.mjs"
    proc = _run(["node", str(hook_runner), str(fetch_script)], root, stdin=json.dumps(payload, ensure_ascii=False), env=env)
    data = json.loads(proc.stdout) if proc.stdout.strip().startswith("{") else {}
    return proc.returncode, data, proc.stderr


def _validate_with_maison31(root: Path, materialization_rel: str, blueprint_id: str, component_id: str) -> list[dict]:
    js = (
        "const fs = require('node:fs');"
        "const path = require('node:path');"
        "const [root, matRel, bpId, compId] = process.argv.slice(1);"
        "const seams = require('./scripts/utils/blueprint-host-seams.ts');"
        "const doc = JSON.parse(fs.readFileSync(path.join(root, ...matRel.split('/')), 'utf8'));"
        "const issues = seams.validateRequirementSourceMaterialization(doc, { projectRoot: path.resolve(root), blueprintId: bpId, componentId: compId });"
        "process.stdout.write(JSON.stringify(issues));"
    )
    proc = _run(["node", "-r", "ts-node/register/transpile-only", "-e", js, str(root), materialization_rel, blueprint_id, component_id], root / "framework" / "harness")
    if proc.returncode != 0:
        raise AssertionError(f"Maison 3.1 校验脚本失败：{proc.stdout}{proc.stderr}")
    return json.loads(proc.stdout)


class S03AcquireAndFetchSourceTests(unittest.TestCase):
    def setUp(self) -> None:
        if shutil.which("node") is None:
            self.skipTest("需要 node")
        self._tmp = tempfile.TemporaryDirectory(prefix="s03-mat-")
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)

    def assert_native_sources(self, ws, feature, items, expected_images):
        # 从取件回件只传正文，实际选图和读回均由原生入口完成。
        sources = [item["readable_path"] for item in items]
        heard = _run(["node", "-r", "ts-node/register/transpile-only", "-e", """
          const [projectRoot, feature, ...refs] = process.argv.slice(1);
          const {prepareInitialDesignRun} = require('./scripts/utils/initial-design-delivery');
          const {independentRequestSources} = require('./scripts/utils/independent-request-observations');
          const {manifest} = prepareInitialDesignRun({projectRoot, frameworkRoot:projectRoot+'/framework',
            feature, adapter:'claude', requirement:'请按本单材料开发 ' + feature,
            requirementSourceFiles:refs});
          console.log(JSON.stringify(independentRequestSources(projectRoot, manifest)));
        """, str(ws), feature, *sources], ws / "framework/harness")
        self.assertEqual(0, heard.returncode, heard.stderr)
        seen = json.loads(heard.stdout)
        for source in sources:
            row = next(r for r in seen if r["source_ref"] == source)
            self.assertEqual((ws / source).read_bytes(), row["text"].encode())
        images = [r for r in seen if Path(r["source_ref"]).suffix.lower() in (".png", ".jpg", ".jpeg", ".webp", ".svg")]
        self.assertCountEqual(["sha256:" + hashlib.sha256(raw).hexdigest() for raw in expected_images],
                              [row["sha256"] for row in images])
        self.assertCountEqual([img["path"] for item in items for img in item["assets"]
                               if Path(img["path"]).suffix.lower() in (".png",".jpg",".jpeg",".webp")],
                              [row["source_ref"] for row in images])

    def test_s03_car_key_sharing_local_acquire_docx_media_and_init_stop(self) -> None:
        """S03 §5.1 & §5.4：car-key-sharing（2 份真实 .docx 共 4 张内嵌图）离线取材与 story-cli init ISSUE-206 即止。"""
        ws = _make_workspace(self.root / "car-key-ws", with_adapters=False)
        inbox = ws / "doc" / "features" / "ISSUE-206" / "inbox"
        inbox.mkdir(parents=True, exist_ok=True)
        docx_files = sorted(CAR_KEY_SUPP.glob("*.docx"))
        self.assertEqual(2, len(docx_files), "car-key-sharing 夹具应有 2 份真实 .docx")
        for f in docx_files:
            shutil.copy2(f, inbox / f.name)

        # 1) story-cli init ISSUE-206：只产出本批材料即退出 0，不创建 state.json 或 blueprint/
        cli = ws / "doc" / "extensions" / "devops" / "base" / "skills" / "story" / "scripts" / "core" / "story-cli.mjs"
        p_init = _run(["node", str(cli), "init", "ISSUE-206", "--project-root", str(ws), "--json"], ws)
        self.assertEqual(0, p_init.returncode, p_init.stdout + p_init.stderr)
        init_res = json.loads(p_init.stdout)
        self.assertTrue(init_res["ok"])
        self.assertEqual("local", init_res["mode"])
        self.assertIsNone(init_res["remote_baseline"], "本地取材严禁伪造 remote_baseline")
        self.assertEqual(2, len(init_res["items"]), init_res)
        self.assertEqual(4, len(init_res["images"]), "两份 .docx 合计应抽出 4 张真实内嵌图片")
        self.assertFalse((ws / "doc" / "features" / "ISSUE-206" / "AR" / "story-src" / "state.json").exists())
        self.assertFalse((ws / "doc" / "features" / "ISSUE-206" / "blueprint").exists())

        # 验证每份转换后的可读 .md 均 <= 256 KiB、且文中图片相对链接全部指向真实已落盘图片
        for item in init_res["items"]:
            self.assertEqual("ok", item["status"])
            self.assertLessEqual(item["readable_bytes"], 262144)
            md_abs = ws / item["readable_path"]
            self.assertTrue(md_abs.is_file())
            md_text = md_abs.read_text(encoding="utf-8")
            img_links = re.findall(r"!\[[^\]]*\]\(([^)]+)\)", md_text)
            self.assertEqual(len(item["assets"]), len(img_links), f"{item['origin']} 图片链接数与抽出图片数一致")
            for raw_target in img_links:
                cleaned = unquote(raw_target.strip("<>"))
                resolved_img = (md_abs.parent / cleaned).resolve()
                self.assertTrue(resolved_img.is_file(), f"相对图片链接不可达：{raw_target} -> {resolved_img}")

        # 2) 同名异版不覆盖：往同一 destination 再次 acquire 更新后文件，两版原件与可读稿各自保留
        batch_out = ws / init_res["destination"]
        (inbox / "notes.md").write_text("# v1\n\n第一版说明。\n", encoding="utf-8")
        p_v1 = _run(["node", str(cli), "init", "ISSUE-206", "--out", str(batch_out), "--project-root", str(ws), "--json"], ws)
        self.assertEqual(0, p_v1.returncode, p_v1.stdout + p_v1.stderr)
        v1_path = next(i["readable_path"] for i in json.loads(p_v1.stdout)["items"] if i["origin"] == "notes.md")
        (inbox / "notes.md").write_text("# v2\n\n第二版更新。\n", encoding="utf-8")
        p_v2 = _run(["node", str(cli), "init", "ISSUE-206", "--out", str(batch_out), "--project-root", str(ws), "--json"], ws)
        self.assertEqual(0, p_v2.returncode, p_v2.stdout + p_v2.stderr)
        v2_path = next(i["readable_path"] for i in json.loads(p_v2.stdout)["items"] if i["origin"] == "notes.md")
        self.assertNotEqual(v1_path, v2_path, "同名异版必须分开落盘，不得覆盖前版")
        self.assertIn("第一版说明", (ws / v1_path).read_text(encoding="utf-8"))
        self.assertIn("第二版更新", (ws / v2_path).read_text(encoding="utf-8"))

        with_media = []
        for doc in docx_files:
            with zipfile.ZipFile(doc) as z:
                with_media.extend(z.read(n) for n in z.namelist() if n.startswith("word/media/"))
            row = next(it for it in init_res["items"] if it["origin"] == doc.name)
            self.assertEqual(doc.read_bytes(), (ws / row["original_path"]).read_bytes())
        self.assertCountEqual(with_media, [(ws / a["path"]).read_bytes() for a in init_res["images"]])

        # 仅读取件交回的正文路径。由原生独立预期入口找关联图，不额外塞图片参数。
        git_init_excluding_framework(ws)
        self.assert_native_sources(ws, "ISSUE-206", init_res["items"], with_media)

        # 4) 未知子命令明拒且零写入
        p_next = _run(["node", str(cli), "next", "--feature", "ISSUE-206", "--project-root", str(ws), "--json"], ws)
        self.assertEqual(1, p_next.returncode)
        self.assertEqual("unknown_command", json.loads(p_next.stdout)["error"]["rule"])

    def test_s03_auto_topup_external_fetch_source_and_maison_31_validation(self) -> None:
        """S03 §5.2：auto-topup（AR90006）外部系统快照经原生 hook-runner -> fetch-source.mjs 拉取并通过 Maison 3.1 校验。"""
        ws = _make_workspace(self.root / "auto-topup-ws", with_adapters=True)
        sys_dir = self.root / "req-sys-copy"
        shutil.copytree(REQ_SYS_SRC, sys_dir)
        # 主单和关联单由原生受理读回，评审件只进批次，原系统不写。
        (sys_dir / "AR90006/review-feedback.md").write_text("待评审", encoding="utf8")
        git_init_excluding_framework(ws)
        home = self.root / "host"
        session = home / "projects/offline.jsonl"
        session.parent.mkdir(parents=True)
        quote = "请按需求系统的 AR90006 开发交通卡自动充值，给我一份本地 Story 初稿。"
        session.write_text(json.dumps({"type": "user", "uuid": "input", "sessionId": "offline",
                                       "cwd": str(ws), "timestamp": "2026-12-01T12:00:00Z",
                                       "message": {"role": "user", "content": quote}}) + "\n", encoding="utf8")
        env = {"STORY_REQUIREMENT_SYSTEM_DIR": str(sys_dir), "CLAUDE_CONFIG_DIR": str(home)}
        harness = ws / "framework/harness"
        cli = ws / "doc/extensions/devops/base/skills/story/scripts/core/story-cli.mjs"

        # 返修3：未确认本轮范围前，AR 普通开发请求必须停在 source_selection_required，不直接拉取
        pre_probe = """
        const projectRoot = process.argv[1], frameworkRoot = projectRoot + '/framework';
        const native = name => require('./scripts/utils/' + name + '.ts');
        (async () => {
          const prepared = await native('automatic-request').prepareDesignRequestWithSource({
            projectRoot, frameworkRoot, blueprintId: 'AR90006', sessionRef: process.argv[2] + '#input',
            designIntent: {user_id: 'input', source: { locator: 'AR90006' }, publication: 'local'}
          });
          console.log(JSON.stringify({ waiting: prepared.externalSource?.waiting ?? null, gap: prepared.originGap ?? null }));
        })().catch(err => { console.error(err); process.exitCode = 1; });
        """
        pre_run = _run(["node", "-r", "ts-node/register/transpile-only", "-e", pre_probe, str(ws), str(session)],
                       harness, env=env)
        self.assertEqual(0, pre_run.returncode, pre_run.stdout + pre_run.stderr)
        pre_res = json.loads(pre_run.stdout)
        self.assertEqual("source_selection_required", (pre_res.get("waiting") or {}).get("reason"), pre_res)

        def confirm_ar(target_ws: Path, sess_path: Path) -> None:
            tcli = target_ws / "doc/extensions/devops/base/skills/story/scripts/core/story-cli.mjs"
            sref = f"{sess_path}#input"
            r_in = _run([
                "node", str(tcli), "import", "--feature", "AR90006", "--session-ref", sref,
                "--data", json.dumps({"operation": "inventory"}), "--json",
            ], target_ws, env=env)
            self.assertEqual(0, r_in.returncode, r_in.stdout + r_in.stderr)
            handoff = json.loads(r_in.stdout)["confirmation_handoff"]
            r_im = _run([
                "node", str(tcli), *handoff["next_import_args"],
                "--data", json.dumps({"decision": {"basis": "reply", "choice": "no_supplement", "quote": "现有材料就是全部"}}, ensure_ascii=False),
            ], target_ws, env=env)
            self.assertEqual(0, r_im.returncode, r_im.stdout + r_im.stderr)

        # 完成本轮仅系统件确认后再向本地 inbox 放入未确认的后续补件，验证 fetch-source 绝不混入未确认补件
        confirm_ar(ws, session)
        later_inbox = ws / "doc" / "features" / "AR90006" / "inbox"
        later_inbox.mkdir(parents=True, exist_ok=True)
        for f in AUTO_TOPUP_SUPP.glob("*.docx"):
            shutil.copy2(f, later_inbox / f.name)

        probe = """
        const projectRoot = process.argv[1], frameworkRoot = projectRoot + '/framework';
        const native = name => require('./scripts/utils/' + name + '.ts');
        (async () => {
          const prepared = await native('automatic-request').prepareDesignRequestWithSource({
            projectRoot, frameworkRoot, blueprintId: 'AR90006', sessionRef: process.argv[2] + '#input',
            designIntent: {user_id: 'input', source: { locator: 'AR90006' }, publication: 'local'}
          });
          if (prepared.originGap || !prepared.externalSource?.materialization) throw Error(
            JSON.stringify([prepared.originGap, prepared.externalSource?.waiting]));
          const {manifest} = native('initial-design-delivery').prepareInitialDesignRun({
            projectRoot, frameworkRoot, feature:'AR90006', adapter:'claude', requirement: '',
            sourceRequestFile: require('path').relative(projectRoot, prepared.requestFile).replaceAll('\\\\','/')
          });
          const seen = native('independent-request-observations').independentRequestSources(projectRoot, manifest);
          console.log(JSON.stringify({ ...prepared.externalSource, formal:prepared.formalRequirementItems, seen }));
        })().catch(err => { console.error(err); process.exitCode = 1; });
        """
        run = _run(["node", "-r", "ts-node/register/transpile-only", "-e", probe, str(ws), str(session)],
                   harness, env=env)
        self.assertEqual(0, run.returncode, run.stdout + run.stderr)
        res = json.loads(run.stdout)
        self.assertEqual("devops", res["plugin_id"])
        self.assertFalse((later_inbox / "review").exists())
        reviews = list((ws / res["materialization"]).parent.rglob("review-feedback.md"))
        self.assertEqual(["待评审"], [r.read_text(encoding="utf8") for r in reviews])
        self.assertEqual([], res["formal"])
        self.assertNotIn("remote_baseline", res, "渠道未给本单版本")
        self.assertFalse((ws / "doc/features/AR90006/AR/story-src/fetched.json").exists())

        mat_doc = json.loads((ws / res["materialization"]).read_text(encoding="utf-8"))
        self.assertEqual("requirement-source-materialization@1", mat_doc["artifact"])
        self.assertEqual(3, len(mat_doc["items"]), "应仅含远端 AR90006 / SR90006 / RR90006 三件，不含本地 supplements")
        item_files = {it["source_ref"].split("#")[0] for it in mat_doc["items"]}
        self.assertFalse(any("交通卡" in p for p in item_files), "不得把后续本地补件伪装成远端取材结果")
        self.assertEqual(set(), item_files & set(res.get("material_sources") or []))
        # 校验每件落盘正文与远端系统原件逐字节一致
        by_id = {it["item_id"]: it for it in mat_doc["items"]}
        for item_id, sys_rel in (("ar-AR90006", "AR90006/design.md"), ("sr-SR90006", "SR90006/design.md"), ("rr-RR90006", "RR90006/prd.md")):
            self.assertIn(item_id, by_id)
            expected_bytes = (sys_dir / sys_rel).read_bytes()
            got_bytes = (ws / by_id[item_id]["source_ref"]).read_bytes()
            self.assertEqual(expected_bytes, got_bytes, item_id)
            self.assertEqual(f"sha256:{hashlib.sha256(expected_bytes).hexdigest()}", by_id[item_id]["source_sha256"])

            seen = next(r for r in res["seen"] if r["source_ref"] == by_id[item_id]["source_ref"])
            self.assertEqual(expected_bytes, seen["text"].encode())
            self.assertEqual("unspecified", by_id[item_id]["authority"]["formality"])

        issues = _validate_with_maison31(ws, res["materialization"], "AR90006", "AR90006")
        self.assertEqual([], issues, f"Maison 3.1 来源物化校验失败：{issues}")

        # 另用明确上游分类、版本的独立输入。同一原生入口重取，不能借用上次受理。
        for ticket, body, label in (("AR90006", "design.md", "non_formal_maintenance"),
                                    ("RR90006", "prd.md", "formal_requirement")):
            detail_file = sys_dir / ticket / "detail.json"
            detail = json.loads(detail_file.read_bytes())
            digest = hashlib.sha256((sys_dir / ticket / body).read_bytes()).hexdigest()
            detail["sources"] = {body: {"sha256": digest, "revision": ticket + "-v3",
                                         "authority": {"owner": "甲方", "formality": label}}}
            detail_file.write_text(json.dumps(detail), encoding="utf8")
        original = (sys_dir / "AR90006/design.md").read_bytes()
        doc_sha = hashlib.sha256(original).hexdigest()
        composite_empty = hashlib.sha256(json.dumps([doc_sha, []], separators=(",", ":")).encode("utf-8")).hexdigest()
        baseline = {"revision": "AR90006-v3", "sha256": composite_empty}
        for case in ("version", "same", "missing"):
            new = _make_workspace(self.root / case, with_adapters=True)
            git_init_excluding_framework(new)
            session.write_text(session.read_text(encoding="utf8").replace(json.dumps(str(ws)), json.dumps(str(new))),
                               encoding="utf8")
            ws = new
            if case == "missing":
                (sys_dir / "AR90006/design.md").unlink()
            confirm_ar(ws, session)
            result = _run(["node", "-r", "ts-node/register/transpile-only", "-e", probe, str(ws), str(session)],
                          ws / "framework/harness", env=env)
            self.assertEqual(0, result.returncode, result.stderr)
            accepted = json.loads(result.stdout)
            self.assertEqual(["rr-RR90006"], accepted["formal"])
            records = json.loads((ws / accepted["materialization"]).read_bytes())["items"]
            for rec in records:
                self.assertTrue(any(r.get("text") and r["source_ref"] == rec["source_ref"] for r in accepted["seen"]))
            if case == "missing":
                self.assertNotIn("remote_baseline", accepted)
                self.assertIn("AR", [m["kind"] for m in accepted["missing_materials"]])
            else:
                self.assertEqual(baseline, accepted["remote_baseline"])
                auth = next(r["authority"] for r in records if r["item_id"] == "ar-AR90006")
                self.assertEqual({"owner": "甲方", "formality": "non_formal_maintenance"}, auth)

        # 单独取件不进入 Goal。真实 --prepare-source 结果交主观察入口，原件失效后不得沿用。
        import end_target
        import run_case as rc
        from unittest import mock
        root = _make_workspace(self.root / "only", with_adapters=True)
        git_init_excluding_framework(root)
        (sys_dir / "AR90006/design.md").write_bytes(original)
        session.write_text(json.dumps({"type":"user", "uuid":"input", "sessionId":"offline", "cwd":str(root),
                                      "timestamp":"2026-12-01T12:00:00Z",
                                      "message":{"role":"user", "content":"请只拉取需求系统 AR90006 的材料。"}}) + "\n",
                           encoding="utf8")
        intent = {"user_id":"input","source":{"locator":"AR90006"},"publication":"unspecified","source_only":True}
        cmd = ["node", "-r", "ts-node/register/transpile-only", "scripts/check-component-blueprint.ts",
               "--project-root", str(root), "--blueprint", "AR90006", "--prepare-source", "--session-ref",
               str(session) + "#input", "--design-intent", json.dumps(intent), "--json"]
        before = end_target.acquisition_snapshot(root, "doc/features", sys_dir)
        only = _run(cmd, root / "framework/harness", env=env)
        self.assertEqual(0, only.returncode, only.stderr + only.stdout)
        trace = self.root / "trace"
        trace.mkdir()
        (trace / "events.jsonl").write_text(json.dumps({"type":"tool", "tool_name":"pwsh", "tool_call_id":"acquire",
                                            "tool_input":{"command":subprocess.list2cmdline(cmd)},
                                            "tool_status":"completed", "tool_output":only.stdout}), encoding="utf8")
        with mock.patch.object(rc, "REPO_ROOT", root), mock.patch.dict(os.environ, env):
            def observe():
                return rc.observe_target("AR90006", {"kind":"source_only"}, None, out_dir=trace, before=before)
            actual = observe()
            self.assertTrue(actual["reached"], actual["missing"])
            (root / actual["materials"]["batches"][0]["files"][0]).write_bytes(b"changed")
            self.assertFalse(observe()["reached"])

        # 对接回 same 时只能从指定旧件读，校验的是渠道本次摘要。回件替身只模拟外部提供方。
        adapter = ws / "doc/extensions/devops/adapters/scripts/story.js"
        adapter.write_text("""
            const out = process.argv[process.argv.indexOf('--batch-dir') + 1];
            console.log(JSON.stringify({mode:'fetch', reqNo:'AR90006', success:true, out,
              remote_attachments_complete:true, remote_attachments:[], items:[{
              name:'AR-design.md', role:'AR', ticket:'AR90006', status:'same', saved:'archive/original.md',
              revision:'AR90006-v3', sha256:process.env.REMOTE_SHA
            }]}));
        """, encoding="utf8")
        prev = ws / "doc/features/AR90006/archive/original.md"
        prev.parent.mkdir(parents=True)
        prev.write_bytes(original)
        so_req = ws / "doc/features/AR90006/source-only-req.json"
        so_req.write_text(json.dumps({"intake_context": {"design_intent": {"source_only": True}}}), encoding="utf8")
        payload = {"project_root": str(ws), "plugin_id": "devops", "locator": "AR90006",
                   "request_ref": "doc/features/AR90006/source-only-req.json",
                   "blueprint_id": "AR90006", "component_id": "app", "material_dir": "reuse"}
        reuse = _run_hook_fetch(ws, payload, env={"REMOTE_SHA": doc_sha})[1]
        self.assertEqual(baseline, reuse["remote_baseline"])
        prev.write_bytes(b"local edits")
        payload["material_dir"] = "changed"
        rejected = _run_hook_fetch(ws, payload, env={"REMOTE_SHA": baseline["sha256"]})[1]
        self.assertEqual("waiting", rejected["status"])
        self.assertNotIn("remote_baseline", rejected)
        self.assertEqual(b"local edits", prev.read_bytes())

    def test_s03_fetch_source_waiting_gates_256kib_unreadable_and_empty(self) -> None:
        """S03 §5.3：300 KiB .md、损坏 .docx、空来源与越界 material_dir 均返回合规 waiting，禁止伪报 success。"""
        ws = _make_workspace(self.root / "gates-ws")

        def assert_valid_waiting(res: dict, expected_reason: str) -> None:
            self.assertEqual("waiting", res.get("status"), res)
            self.assertEqual(expected_reason, res.get("reason"), res)
            self.assertRegex(res["reason"], REASON_RE)
            cond = res.get("unlock_condition", "")
            self.assertTrue(cond.strip())
            self.assertLessEqual(len(cond), 500)
            self.assertIsNone(CTRL_RE.search(cond), f"unlock_condition 含控制字符：{cond!r}")
            self.assertNotIn("materialization", res)

        # 1) 300 KiB 纯文本 .md -> waiting / source_too_large（使用单目录外的显式本地参考目录）
        big_inbox = ws / "inputs" / "BIG-300K"
        big_inbox.mkdir(parents=True, exist_ok=True)
        (big_inbox / "oversized-prd.md").write_text("# 超长需求\n" + ("需求条目内容。" * 20000), encoding="utf-8")
        self.assertGreater((big_inbox / "oversized-prd.md").stat().st_size, 262144)
        (ws / "doc" / "features" / "BIG-300K" / "batch-1").mkdir(parents=True, exist_ok=True)
        code, res, err = _run_hook_fetch(ws, {
            "project_root": str(ws), "plugin_id": "devops", "locator": "local:inputs/BIG-300K",
            "request_ref": "doc/features/BIG-300K/request.json",
            "blueprint_id": "BIG-300K", "component_id": "wallet-main",
            "material_dir": "doc/features/BIG-300K/batch-1",
        })
        self.assertEqual(0, code, err)
        assert_valid_waiting(res, "source_too_large")

        # 2) 损坏 .docx -> waiting / source_unreadable（不拼空清单伪报 success）
        bad_inbox = ws / "inputs" / "BAD-DOCX"
        bad_inbox.mkdir(parents=True, exist_ok=True)
        (bad_inbox / "corrupt.docx").write_bytes(b"not-a-valid-zip-docx-binary")
        (ws / "doc" / "features" / "BAD-DOCX" / "batch-1").mkdir(parents=True, exist_ok=True)
        code2, res2, err2 = _run_hook_fetch(ws, {
            "project_root": str(ws), "plugin_id": "devops", "locator": "local:inputs/BAD-DOCX",
            "request_ref": "doc/features/BAD-DOCX/request.json",
            "blueprint_id": "BAD-DOCX", "component_id": "wallet-main",
            "material_dir": "doc/features/BAD-DOCX/batch-1",
        })
        self.assertEqual(0, code2, err2)
        assert_valid_waiting(res2, "source_unreadable")

        # 3) 空来源目录 -> waiting / source_empty
        (ws / "inputs" / "EMPTY-1").mkdir(parents=True, exist_ok=True)
        (ws / "doc" / "features" / "EMPTY-1" / "batch-1").mkdir(parents=True, exist_ok=True)
        code3, res3, err3 = _run_hook_fetch(ws, {
            "project_root": str(ws), "plugin_id": "devops", "locator": "local:inputs/EMPTY-1",
            "request_ref": "doc/features/EMPTY-1/request.json",
            "blueprint_id": "EMPTY-1", "component_id": "wallet-main",
            "material_dir": "doc/features/EMPTY-1/batch-1",
        })
        self.assertEqual(0, code3, err3)
        assert_valid_waiting(res3, "source_empty")

        # 4) 越界 material_dir（逃逸工程根） -> waiting / source_acquisition_error 且零落盘
        code4, res4, err4 = _run_hook_fetch(ws, {
            "project_root": str(ws), "plugin_id": "devops", "locator": "local:inputs/EMPTY-1",
            "request_ref": "doc/features/EMPTY-1/request.json",
            "blueprint_id": "EMPTY-1", "component_id": "wallet-main",
            "material_dir": "../outside-escape",
        })
        self.assertEqual(0, code4, err4)
        assert_valid_waiting(res4, "source_acquisition_error")
        self.assertFalse((self.root / "outside-escape").exists())

        # 同目录 Markdown 和图片同名换版。只取件可交回部分，受管来源缺图须等。
        src = ws / "source"
        dst = ws / "output"
        cli = ws / "doc/extensions/devops/base/skills/story/scripts/core/story-cli.mjs"
        cmd = ["node", str(cli), "init", "LOCAL", "--source-dir", "source", "--out", "output"]
        for key in ("a", "b"):
            folder = src / key
            folder.mkdir(parents=True)
            (folder / "spec.md").write_text("![业务图](<截图 1.png>)\n", encoding="utf8")
            (folder / "截图 1.png").write_bytes(PNG_1X1 + key.encode())

        git_init_excluding_framework(ws)
        nested = src / "a/子 目录/截图 1.png"
        nested.parent.mkdir()
        nested.write_bytes(PNG_1X1 + b"nested")
        (src / "a/spec.md").write_text("![业务图](<截图 1.png>)\n![子图](子%20目录/截图%201.png)\n"
                                       "![再引用](<截图 1.png>)\n", encoding="utf8")
        (src / "a/无关.png").write_bytes(PNG_1X1 + b"unrelated")
        (src / "a/说明.md").write_text("不需要配图。", encoding="utf8")

        def fetch(state):
            result = _run(cmd + ["--json"], ws)
            self.assertEqual(int(state == "unavailable"), result.returncode, result.stdout + result.stderr)
            doc = json.loads(result.stdout)
            self.assertEqual(state, doc["status"])
            return doc

        def by_origin(batch, origin):
            return next(item for item in batch["items"] if item["origin"] == origin)

        def inspect_links(batch, raw):
            record = by_origin(batch, "a/spec.md")
            md = ws / record["readable_path"]
            self.assertEqual((src / "a/spec.md").read_bytes(), (ws / record["original_path"]).read_bytes())
            targets = re.findall(r"!\[[^\]]*\]\(([^)]+)\)", md.read_text(encoding="utf8"))
            files = [(md.parent / unquote(name.strip("<>"))).resolve() for name in targets]
            self.assertEqual([raw, nested.read_bytes(), raw], [file.read_bytes() for file in files])
            self.assertEqual(2, len(set(files)))
            return record

        input_bytes = {p: p.read_bytes() for p in src.rglob("*") if p.is_file()}
        first = fetch("complete")
        self.assertEqual(input_bytes, {p: p.read_bytes() for p in input_bytes})
        v1 = input_bytes[src / "a/截图 1.png"]
        prior = inspect_links(first, v1)
        self.assert_native_sources(ws, "READ-A", [prior], [v1, nested.read_bytes()])
        self.assert_native_sources(ws, "READ-NO-IMAGE", [by_origin(first, "a/说明.md")], [])
        self.assertEqual(first["items"], fetch("complete")["items"])
        (src / "a/无关.png").write_bytes(PNG_1X1 + b"other change")
        self.assertEqual(first["items"], fetch("complete")["items"], "未引用图片变化不改变稿件身份")
        old = {p: p.read_bytes() for p in dst.rglob("*") if p.is_file()}
        v2 = PNG_1X1 + b"changed"
        (src / "a/截图 1.png").write_bytes(v2)
        changed = fetch("complete")
        latest = inspect_links(changed, v2)
        self.assertEqual(prior["original_sha256"], latest["original_sha256"])
        self.assertNotEqual(prior["readable_path"], latest["readable_path"])
        self.assertEqual(by_origin(first, "b/spec.md"), by_origin(changed, "b/spec.md"))
        self.assert_native_sources(ws, "READ-NEW", [latest], [v2, nested.read_bytes()])
        self.assert_native_sources(ws, "READ-OLD", [prior], [v1, nested.read_bytes()])
        inspect_links(first, v1)
        self.assertEqual(old, {p: p.read_bytes() for p in old})
        current = ws / latest["readable_path"]
        extra = current.parent / "manual.png"
        extra.write_bytes(PNG_1X1)
        self.assertIn("其他图片", str(fetch("partial")["missing"]))
        self.assertEqual(extra.read_bytes(), PNG_1X1)
        extra.unlink()
        current.write_text("人工修订", encoding="utf8")
        gap = fetch("partial")
        self.assertIn("已被修改", str(gap["missing"]))
        self.assertEqual("人工修订", current.read_text(encoding="utf8"))
        (src / "a/截图 1.png").unlink()
        shutil.copy2(bad_inbox / "corrupt.docx", src)
        partial = fetch("partial")
        plain = _run(cmd, ws)
        self.assertIn("partial", plain.stdout)
        for gap in partial["missing"]:
            self.assertIn(gap["reason"], plain.stdout)
        self.assertIn("图片缺失", str(partial["missing"]))
        incomplete = by_origin(partial, "a/spec.md")
        self.assertEqual("partial", incomplete["status"])
        self.assert_native_sources(ws, "READ-INCOMPLETE", [incomplete], [nested.read_bytes()])
        payload = {"project_root": str(ws), "plugin_id": "devops", "locator": "local:source",
                   "blueprint_id": "DOC", "component_id": "app", "material_dir": "checked"}
        assert_valid_waiting(_run_hook_fetch(ws, payload)[1], "source_unreadable")
        cmd[5] = str(bad_inbox)
        broken = fetch("unavailable")
        self.assertTrue(broken["missing"])
        self.assertIn("corrupt.docx", _run(cmd, ws).stdout)
        cmd[5] = "absent"
        self.assertEqual("source_empty", fetch("unavailable")["reason"])

        # 仅传可读稿。原图可打开不保证进入独立输入，缺口仅影响依赖该图的判断。
        svg = src / "子图/原型.svg"
        svg.parent.mkdir()
        svg.write_text('<svg xmlns="http://www.w3.org/2000/svg"><rect width="4" height="4"/></svg>', encoding="utf8")
        (src / "mixed.md").write_text("![矢量图](子图/原型.svg)\n![位图](<b/截图 1.png>)", encoding="utf8")
        cmd[5] = "source"
        mixed = fetch("partial")
        item = by_origin(mixed, "mixed.md")
        warnings = [gap for gap in mixed["missing"] if gap["kind"] == "visual_input"]
        self.assertEqual([item["readable_path"]], [gap["document"] for gap in warnings])
        self.assertEqual(svg.read_bytes(), (ws / warnings[0]["path"]).read_bytes())
        self.assert_native_sources(ws, "READ-MIXED", [item], [(src / "b/截图 1.png").read_bytes()])

        # 独立验证通用的含图文档动作，不改变车案的本地来源身份。
        doc = next(CAR_KEY_SUPP.glob("*.docx"))
        shutil.copy2(doc, ws)
        payload.update(locator="local:" + doc.name, material_dir="word")
        material = _run_hook_fetch(ws, payload)[1]
        self.assertEqual("success", material["status"], material)
        self.assertEqual([], _validate_with_maison31(ws, material["materialization"], "DOC", "app"))
        manifest = json.loads((ws / material["materialization"]).read_bytes())
        main = ws / manifest["items"][0]["source_ref"]
        self.assertEqual(".md", main.suffix)
        self.assertLessEqual(main.stat().st_size, 262144)
        self.assertNotIn(manifest["items"][0]["source_ref"], material["material_sources"])
        with zipfile.ZipFile(doc) as z:
            self.assertCountEqual([z.read(n) for n in z.namelist() if n.startswith("word/media/")],
                                  [(ws / name).read_bytes() for name in material["material_sources"]])

    def test_managed_design_reads_this_meeting_without_an_import_index(self):
        from test_knowledge_task import native
        from unittest.mock import patch

        ws=_make_workspace(self.root/"direct-meeting",with_adapters=True)
        folder=ws/"source"
        folder.mkdir()
        original=next(AUTO_TOPUP_SUPP.glob("*澄清会*.docx"))
        shutil.copyfile(original,folder/original.name)
        cli=ws/"doc/extensions/devops/base/skills/story/scripts/core/story-cli.mjs"
        acquired=_run(["node",str(cli),"init","LOCAL","--source-dir","source","--out","received","--json"],ws)
        self.assertEqual(0,acquired.returncode,acquired.stdout)
        ref=json.loads(acquired.stdout)["items"][0]["readable_path"]
        self.assertFalse((ws/"doc/features/LOCAL").exists())
        git_init_excluding_framework(ws)
        home=self.root/"host"
        session=home/"projects/input.jsonl"
        session.parent.mkdir(parents=True)
        session.write_text(json.dumps({"type":"user","uuid":"input","sessionId":"input","cwd":str(ws),
            "timestamp":"2026-12-01T12:00:00Z","message":{"role":"user","content":f"根据 {ref} 的会议原件设计自动充值。"}})+"\n",encoding="utf8")
        with patch.dict(os.environ,{"CLAUDE_CONFIG_DIR":str(home)}):
            actual=native(ws,"""
                const source=utils("automatic-request").prepareDesignRequest({
                  projectRoot,frameworkRoot,blueprintId:"LOCAL",requirementSources:[args[1]],sessionRef:args[0]+"#input"});
                const page=knowledge.assembleKnowledge({projectRoot,frameworkRoot,subject:'component-design',role:'author'},'design-knowledge');
                const guide=page.entries.find(e=>e.kind==='extension');
                console.log(JSON.stringify({gap:source.originGap,materials:source.currentScopeItems,
                  path:guide.path,text:guide.content??read(guide.path)}));
            """,str(session),ref)
        self.assertFalse(actual.get("gap"),actual)
        row=next(i for i in actual["materials"] if i["source_ref"]==ref)
        self.assertEqual("sha256:"+hashlib.sha256((ws/ref).read_bytes()).hexdigest(),row["source_sha256"])
        raw=(ws/ref).read_text(encoding="utf8")
        for location in ("议题一","updateAutoTopupContract","等他们结论","议题二","议题三","导出本期肯定不做"):
            self.assertIn(location,raw)
        link=re.search(r"\]\(([^)]+meeting-read.md)#([^)]+)\)",actual["text"])
        self.assertIsNotNone(link,actual["path"])
        guide=(ws/actual["path"]).parent/link[1]
        self.assertIn("## "+link[2],guide.read_text(encoding="utf8"))
        self.assertFalse((ws/"doc/features/LOCAL/AR/story-src").exists())

    def test_s03_materials_import_and_resolve_adopted_without_state_json(self) -> None:
        """从独立导入、采纳更正、蓝图引用到 status，区分新库存、采用原件和未采纳差异。"""
        ws = _make_workspace(self.root / "adopted-ws")
        fid = "LOCAL-ADOPT"
        inbox = ws / "doc" / "features" / fid / "inbox"
        (inbox / "team-a").mkdir(parents=True, exist_ok=True)
        (inbox / "team-b").mkdir(parents=True, exist_ok=True)
        (inbox / "team-a" / "spec.md").write_text("# A组限额规约\n\n单笔限额 5000。\n", encoding="utf-8")
        (inbox / "team-b" / "spec.md").write_text("# B组限额规约\n\n日累计限额 20000。\n", encoding="utf-8")
        (inbox / "ux-a.png").write_bytes(PNG_1X1 + b"\n<!-- ux-a -->")
        (inbox / ".classify.json").write_text('{"team-a/spec.md":"SR","team-b/spec.md":"SR","ux-a.png":"UX"}', encoding="utf-8")

        cli = ws / "doc" / "extensions" / "devops" / "base" / "skills" / "story" / "scripts" / "core" / "story-cli.mjs"
        p_imp = _run(["node", str(cli), "import", "--feature", fid, "--project-root", str(ws), "--json"], ws)
        self.assertEqual(0, p_imp.returncode, p_imp.stdout + p_imp.stderr)
        self.assertFalse((ws / "doc" / "features" / fid / "AR" / "story-src" / "state.json").exists())

        status = ["node",str(cli),"status","--feature",fid,"--project-root",str(ws),"--json"]
        def query():
            before={p:p.read_bytes() for p in inbox.parent.rglob("*") if p.is_file()}
            proc=_run(status,ws)
            self.assertEqual(0,proc.returncode,proc.stdout+proc.stderr)
            self.assertEqual(before,{p:p.read_bytes() for p in inbox.parent.rglob("*") if p.is_file()})
            return json.loads(proc.stdout)
        self.assertFalse(query().get("meetings"))
        index=ws/json.loads(p_imp.stdout)["inventory_path"]
        self.assertTrue(index.is_file(),index)
        entries={row["id"]:row for row in json.loads(index.read_bytes())["items"]}
        for team in ("team-a","team-b"):
            doc=entries[f"local:{team}/spec.md"]
            self.assertTrue((inbox.parent/doc["reading"]["path"]).is_file())
        asset=entries["local:ux-a.png"]["assets"][0]
        self.assertEqual((inbox/"ux-a.png").read_bytes(),(inbox.parent/asset["path"]).read_bytes())

        # 两个同名会议独立纠偏，新版不替换旧原件及更正。
        mapping = inbox / ".classify.json"
        classes = json.loads(mapping.read_bytes())
        for key, src in zip(("team-a", "team-b"), sorted(CAR_KEY_SUPP.glob("*.docx")), strict=True):
            name = key + "/讨论.docx"
            shutil.copyfile(src, inbox / name)
            classes[name] = "MEETING"
        mapping.write_text(json.dumps(classes), encoding="utf8")
        cmd = ["node", str(cli), "import", "--feature", fid, "--project-root", str(ws), "--json"]
        run = _run(cmd, ws)
        self.assertEqual(0, run.returncode, run.stdout)
        meetings = [inbox.parent / name for name in json.loads(run.stdout)["meetings"]]
        self.assertEqual(2, len(set(meetings)))
        first = meetings[0]
        raw = (first / "raw.md").read_text(encoding="utf8").splitlines()[0]
        corr = first / "corrections.json"
        corr.write_text(json.dumps([{"line": 1, "original": raw, "corrected": "更正原话", "basis": "记录人确认笔误"}]), encoding="utf8")
        run = _run(cmd + ["--meeting-corrections", "--meeting", "讨论.docx"], ws)
        self.assertNotEqual(0, run.returncode)
        run = _run(cmd + ["--meeting-corrections", "--meeting", "team-a/讨论.docx"], ws)
        self.assertEqual(0, run.returncode, run.stdout)
        self.assertIn("更正原话", (first / "evidence.md").read_text(encoding="utf8"))
        corr.write_text(json.dumps([{"line":1,"original":raw,"corrected":"未采纳草稿","basis":"待核"}]),encoding="utf8")
        current=next(m for m in query()["meetings"] if m["id"]=="meeting:team-a/讨论.docx")
        self.assertFalse(current["adopted"])
        self.assertEqual(raw,(ws/current["rawPath"]).read_text(encoding="utf8").splitlines()[0])
        self.assertEqual("更正原话",(ws/current["evidencePath"]).read_text(encoding="utf8").splitlines()[0])
        self.assertEqual([{"line":1,"basis":"记录人确认笔误"}],current["adoptedCorrections"])
        self.assertTrue(current["draftChanged"])
        scope=[{"item_id":"meeting-note","kind":"requirement","source":current["evidencePath"],
                "authority":{"owner":"记录人","formality":"unspecified"}}]
        result=_run(cmd+["--scope",json.dumps(scope)],ws)
        self.assertEqual(0,result.returncode,result.stdout)
        bp=yaml.safe_load((REPO_ROOT/"test/fixtures/blueprint/wallet-balance-refresh/doc/features/wallet-balance-refresh/blueprint/component-blueprint.yaml").read_bytes())
        bp["blueprint_id"]=fid
        bp["discovery"]["inputs"]["current_scope_items"]=json.loads(result.stdout)["current_scope_items"]
        blueprint=inbox.parent/"blueprint/component-blueprint.yaml"
        blueprint.parent.mkdir(exist_ok=True)
        blueprint.write_text(yaml.safe_dump(bp,allow_unicode=True),encoding="utf8")
        kept = {p: p.read_bytes() for p in first.rglob("*") if p.is_file()}
        shutil.copyfile(inbox / "team-b/讨论.docx", inbox / "team-a/讨论.docx")
        run = _run(cmd, ws)
        self.assertEqual(0, run.returncode, run.stdout)
        self.assertEqual(kept, {p: p.read_bytes() for p in kept})
        self.assertNotEqual(first, inbox.parent / json.loads(run.stdout)["meetings"][0])
        view=query()
        chosen=[m for m in view["meetings"] if m["adopted"]]
        self.assertEqual([(current["id"],1,current["evidencePath"])],
                         [(m["id"],m["version"],m["evidencePath"]) for m in chosen],view)
        self.assertFalse(next(m for m in view["meetings"] if m["id"]==current["id"] and m["version"]==2)["adopted"])
        self.assertEqual(kept[first/"original.docx"],(ws/chosen[0]["originalPath"]).read_bytes())
        # 蓝图仍指向更正稿的另一版，不能把本次实际字节交成已核的同版。
        saved=blueprint.read_bytes()
        item=bp["discovery"]["inputs"]["current_scope_items"][0]
        item["source_sha256"]="sha256:"+hashlib.sha256(b"earlier edition").hexdigest()
        blueprint.write_text(yaml.safe_dump(bp,allow_unicode=True),encoding="utf8")
        mismatch=query()
        self.assertTrue(any(g.get("path")==current["evidencePath"] for g in mismatch["adopted_gaps"]))
        self.assertFalse(next(m for m in mismatch["meetings"] if m["adopted"])["evidencePath"])
        blueprint.write_bytes(saved)
        (first/"evidence.md").write_text("擅自改动",encoding="utf8")
        damaged=query()
        self.assertTrue(damaged["adopted_gaps"])
        self.assertFalse(next(m for m in damaged["meetings"] if m["adopted"])["evidencePath"])
        (first/"raw.md").unlink()
        self.assertIn("raw.md",str(query()["adopted_gaps"]))

    def test_s01_candidate_install_first_reading_draft_and_handoff(self) -> None:
        """S01：联验宿主隔离接入、清单双向错配对照、未预填分类的首对真实阅读稿、互换对照、只取件与反馈交接。"""
        import design_fixture
        import publish_to_demo

        # 1) 离线候选宿主选择与无效路径拒回退校验
        ov = design_fixture.offline_framework_override()
        if ov is not None:
            self.assertEqual(ov["root"], design_fixture.framework_under_test().resolve())
            bad_env = {**os.environ, "STORY_TEST_FRAMEWORK_ROOT": str(REPO_ROOT / "demo" / "framework")}
            bad_proc = _run(
                [sys.executable, "-X", "utf8", "-c",
                 "import sys; sys.path.insert(0, 'test/scripts'); import design_fixture; design_fixture.framework_under_test()"],
                REPO_ROOT, env=bad_env,
            )
            self.assertNotEqual(0, bad_proc.returncode, "指向 demo/framework 必须报错且不得静默回退")

            # 2) 原生安装新清单到候选（9 项调度，停用旧归档后 8 项调度，零 manifestErrors）
            inst_root = self.root / "s01-installed"
            link_framework(inst_root)
            res = publish_to_demo.install_extension(DEV_SOURCE, inst_root)
            insp = (res.install_receipt or {}).get("inspection") or {}
            self.assertEqual("installed", res.status, res.problems)
            self.assertEqual([], insp.get("manifestErrors") or [], insp.get("manifestErrors"))
            sched = [r["bindingId"] for r in insp.get("rows", []) if r.get("ability") == "devops" and r.get("state") == "scheduled"]
            declared = (yaml.safe_load((DEV_SOURCE / "devops" / "manifest.yaml").read_text(encoding="utf-8")) or {}).get("bindings") or {}
            expected_sched = [bid for bid, spec in declared.items() if (spec or {}).get("enabled_by_default", True) is not False]
            self.assertEqual(set(expected_sched), set(sched), sched)
            harness = inst_root / "framework" / "harness"
            dis = _run(
                ["node", "-r", str(harness / "node_modules/ts-node/register/transpile-only"),
                 "scripts/extension.ts", "disable", "--project-root", str(inst_root),
                 "--ability", "devops", "--binding", "story-archive-action", "--json"],
                harness,
            )
            self.assertEqual(0, dis.returncode, dis.stdout + dis.stderr)
            dis_insp = json.loads(dis.stdout)["inspection"]
            self.assertEqual([], dis_insp.get("manifestErrors") or [])
            sched_after = [r["bindingId"] for r in dis_insp.get("rows", []) if r.get("ability") == "devops" and r.get("state") == "scheduled"]
            self.assertEqual(set(expected_sched) - {"story-archive-action"}, set(sched_after), sched_after)
            self.assertFalse((inst_root / "doc/extensions/devops/base/skills/story/templates/inbox-readme.md").exists())

            # 3) 错配对照 A：旧清单（document 挂在 story-archive-action）装入新候选必须报 2 处原生 manifestErrors
            old_src = self.root / "old-manifest-src"
            shutil.copytree(DEV_SOURCE / "devops", old_src / "devops")
            old_m = old_src / "devops" / "manifest.yaml"
            old_doc = yaml.safe_load(old_m.read_text(encoding="utf-8"))
            old_doc["bindings"]["story-write-knowledge"].pop("document", None)
            old_doc["bindings"]["story-archive-action"]["document"] = "AR/story.md"
            old_m.write_text(yaml.safe_dump(old_doc, allow_unicode=True, sort_keys=False), encoding="utf-8")
            old_on_new = self.root / "s01-old-on-new"
            link_framework(old_on_new)
            res_a = publish_to_demo.install_extension(old_src, old_on_new)
            self.assertEqual("write_failed", res_a.status)
            errs_a = ((res_a.install_receipt or {}).get("inspection") or {}).get("manifestErrors") or []
            self.assertEqual(2, len(errs_a), errs_a)

            # 4) 错配对照 B：清掉 STORY_TEST_FRAMEWORK_ROOT 按当前固定包安装——旧 3.0 固定包报原生 manifestErrors，已升级至 3.1.0 的固定包应干净安装
            env_old_pin = {k: v for k, v in os.environ.items() if k not in ("STORY_TEST_FRAMEWORK_ROOT", "STORY_TEST_INSTALLED_PACKAGE")}
            new_on_old_script = (
                "import json, sys, tempfile, pathlib;"
                "sys.path.insert(0, 'test/scripts');"
                "import design_fixture, publish_to_demo;"
                "tmp = pathlib.Path(tempfile.mkdtemp(prefix='s01-no-'));"
                "root = tmp / 'p';"
                "design_fixture.link_framework(root);"
                "mf = json.loads((root / 'framework' / 'RELEASE-MANIFEST.json').read_text(encoding='utf-8'));"
                "res = publish_to_demo.install_extension(pathlib.Path('extensions'), root);"
                "print(json.dumps({'version': mf.get('version'), 'status': res.status, 'errors': ((res.install_receipt or {}).get('inspection') or {}).get('manifestErrors') or []}, ensure_ascii=False))"
            )
            p_b = subprocess.run(
                [sys.executable, "-X", "utf8", "-c", new_on_old_script],
                cwd=str(REPO_ROOT), env=env_old_pin, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120,
            )
            self.assertEqual(0, p_b.returncode, p_b.stderr)
            res_b = json.loads(p_b.stdout)
            if str(res_b.get("version", "")).startswith("3.1."):
                self.assertEqual("installed", res_b["status"], res_b)
                self.assertEqual([], res_b["errors"], res_b)
            else:
                self.assertEqual("write_failed", res_b["status"], res_b)
                self.assertGreaterEqual(len(res_b["errors"]), 2, res_b)
                err_ids = {e.get("bindingId") for e in res_b["errors"]}
                self.assertTrue({"story-write-knowledge", "story-archive-action"}.issubset(err_ids), res_b)

            # 5) 拒绝旧框架的 STORY_TEST_INSTALLED_PACKAGE 缓存混用
            stale_pkg = self.root / "stale-pkg"
            (stale_pkg / "doc/extensions").mkdir(parents=True)
            (stale_pkg / "doc/extensions/manifest.yaml").write_text("schema_version: '2.0'\nkind: host\n", encoding="utf-8")
            (stale_pkg / "framework").mkdir(parents=True)
            (stale_pkg / "framework/RELEASE-MANIFEST.json").write_text('{"version":"3.1.0","source_commit":"stale"}', encoding="utf-8")
            stale_env = {**os.environ, "STORY_TEST_INSTALLED_PACKAGE": str(stale_pkg)}
            p_stale = _run(
                [sys.executable, "-X", "utf8", "-c",
                 "import sys; sys.path.insert(0, 'test/tests'); import ext_workspace; ext_workspace.installed_package()"],
                REPO_ROOT, env=stale_env,
            )
            self.assertNotEqual(0, p_stale.returncode, "旧框架的 STORY_TEST_INSTALLED_PACKAGE 必须被拒绝")
        else:
            inst_root = _make_workspace(self.root / "s01-ws", with_adapters=False)

        # 6) 非默认路径配置（extension_dir=pkg, features_dir=work）与实际安装页核对
        ws = self.root / "s01-custom"
        ws.mkdir(parents=True)
        link_framework(ws)
        cfg = json.loads((ws / "framework.config.json").read_text(encoding="utf-8"))
        cfg.setdefault("paths", {})["extension_dir"] = "pkg"
        cfg["paths"]["features_dir"] = "work"
        (ws / "framework.config.json").write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
        shutil.copytree(inst_root / "doc/extensions/devops", ws / "pkg/devops")
        installed_skill = (ws / "pkg/devops/base/skills/story/SKILL.md").read_text(encoding="utf-8")
        self.assertIn("rules/inbox_import.md", installed_skill)
        installed_guide = (ws / "pkg/devops/base/skills/story/rules/inbox_import.md").read_text(encoding="utf-8")
        for cls_name in ("RR", "SR", "AR", "UX", "IMAGES", "MEETING"):
            self.assertIn(f"`{cls_name}`", installed_guide)
        m_example = re.search(r"```json\s*(\{.*?\})\s*```", installed_guide, re.S)
        self.assertIsNotNone(m_example, "实装材料页必须提供可复制的最小 .classify.json 示例")
        self.assertIsInstance(json.loads(m_example.group(1)), dict)

        cli = ws / "pkg/devops/base/skills/story/scripts/core/story-cli.mjs"
        rr_text = "# 用户卡包余额不足自动补齐诉求\n\n用户在余额低于阈值时希望自动完成充值并收到提醒。\n"
        sr_text = "# 网关与清分系统接口时序\n\n钱包服务调用网关鉴权接口，清分中心返回权威入账状态。\n"

        # 7) 正向首对真实阅读稿：不预填 .classify.json，先验未分类失败零写入，再预览并按内容归类导入
        f1 = "K17"
        inbox1 = ws / "work" / f1 / "inbox"
        (inbox1 / "a").mkdir(parents=True)
        (inbox1 / "b").mkdir(parents=True)
        (inbox1 / "a/说明.md").write_text(rr_text, encoding="utf-8")
        (inbox1 / "b/说明.md").write_text(sr_text, encoding="utf-8")
        before_snap = {p: p.read_bytes() for p in (ws / "work" / f1).rglob("*") if p.is_file()}

        p_uncls = _run(["node", str(cli), "import", "--feature", f1, "--json"], ws)
        self.assertNotEqual(0, p_uncls.returncode)
        uncls_data = json.loads(p_uncls.stdout)
        self.assertEqual("import_classification_required", uncls_data["error"]["rule"])
        self.assertEqual("work/K17/inbox/.classify.json", uncls_data["classify_path"])
        self.assertEqual("pkg/devops/base/skills/story/rules/inbox_import.md", uncls_data["guide"])
        self.assertEqual(["a/说明.md", "b/说明.md"], [u["key"] for u in uncls_data["unclassified"]])
        self.assertEqual(before_snap, {p: p.read_bytes() for p in (ws / "work" / f1).rglob("*") if p.is_file()})

        prev_a = _run(["node", str(cli), "import", "--feature", f1, "--preview", "work/K17/inbox/a/说明.md", "--json"], ws)
        prev_b = _run(["node", str(cli), "import", "--feature", f1, "--preview", "work/K17/inbox/b/说明.md", "--json"], ws)
        self.assertEqual(0, prev_a.returncode, prev_a.stdout + prev_a.stderr)
        self.assertEqual(0, prev_b.returncode, prev_b.stdout + prev_b.stderr)
        self.assertIn("余额低于阈值", json.loads(prev_a.stdout)["text"])
        self.assertIn("网关鉴权接口", json.loads(prev_b.stdout)["text"])

        (inbox1 / ".classify.json").write_text(json.dumps({"a/说明.md": "RR", "b/说明.md": "SR"}, ensure_ascii=False), encoding="utf-8")
        p_imp1 = _run(["node", str(cli), "import", "--feature", f1, "--json"], ws)
        self.assertEqual(0, p_imp1.returncode, p_imp1.stdout + p_imp1.stderr)
        imp1 = json.loads(p_imp1.stdout)
        self.assertTrue((ws / imp1["inventory_path"]).is_file())
        prd1 = (ws / "work" / f1 / "RR/prd.md").read_text(encoding="utf-8")
        sr1 = (ws / "work" / f1 / "SR/design.md").read_text(encoding="utf-8")
        self.assertIn("余额低于阈值", prd1)
        self.assertNotIn("网关鉴权接口", prd1)
        self.assertIn("网关鉴权接口", sr1)
        self.assertNotIn("余额低于阈值", sr1)

        # 8) 互换对照：相同中性路径 a/说明.md 与 b/说明.md 互换内容，阅读归属随内容交换
        f2 = "K18"
        inbox2 = ws / "work" / f2 / "inbox"
        (inbox2 / "a").mkdir(parents=True)
        (inbox2 / "b").mkdir(parents=True)
        (inbox2 / "a/说明.md").write_text(sr_text, encoding="utf-8")
        (inbox2 / "b/说明.md").write_text(rr_text, encoding="utf-8")
        (inbox2 / ".classify.json").write_text(json.dumps({"a/说明.md": "SR", "b/说明.md": "RR"}, ensure_ascii=False), encoding="utf-8")
        p_imp2 = _run(["node", str(cli), "import", "--feature", f2, "--json"], ws)
        self.assertEqual(0, p_imp2.returncode, p_imp2.stdout + p_imp2.stderr)
        prd2 = (ws / "work" / f2 / "RR/prd.md").read_text(encoding="utf-8")
        sr2 = (ws / "work" / f2 / "SR/design.md").read_text(encoding="utf-8")
        self.assertIn("## b/说明.md", prd2)
        self.assertIn("余额低于阈值", prd2)
        self.assertIn("## a/说明.md", sr2)
        self.assertIn("网关鉴权接口", sr2)

        # 9) 只取件分流对照：同材料执行 init --json，不得产生分类或阅读稿
        f3 = "K19"
        inbox3 = ws / "work" / f3 / "inbox"
        (inbox3 / "a").mkdir(parents=True)
        (inbox3 / "b").mkdir(parents=True)
        (inbox3 / "a/说明.md").write_text(rr_text, encoding="utf-8")
        (inbox3 / "b/说明.md").write_text(sr_text, encoding="utf-8")
        p_init3 = _run(["node", str(cli), "init", "--json", f3], ws)
        self.assertEqual(0, p_init3.returncode, p_init3.stdout + p_init3.stderr)
        init3 = json.loads(p_init3.stdout)
        self.assertTrue(init3["ok"])
        self.assertEqual(2, len(init3["items"]))
        self.assertFalse((inbox3 / ".classify.json").exists())
        self.assertFalse((ws / "work" / f3 / "RR/prd.md").exists())
        self.assertFalse((ws / "work" / f3 / "SR/design.md").exists())
        self.assertFalse((ws / "work" / f3 / "AR/story-src/materials.json").exists())

        # 10) 回稿混入普通子目录：缺分类失败，指明原件，保留原字节不擅自移动
        (inbox1 / "sub").mkdir(parents=True)
        mixed = inbox1 / "sub/review-notes.md"
        mixed_bytes = "# 评审意见\n\n请把第 3 章改成异步回调。\n".encode("utf-8")
        mixed.write_bytes(mixed_bytes)
        p_mix = _run(["node", str(cli), "import", "--feature", f1, "--json"], ws)
        self.assertNotEqual(0, p_mix.returncode)
        mix_data = json.loads(p_mix.stdout)
        self.assertIn("sub/review-notes.md", [u["key"] for u in mix_data.get("unclassified", [])])
        self.assertEqual(mixed_bytes, mixed.read_bytes())
        self.assertFalse((inbox1 / "review/review-notes.md").exists())

        # 11) 工具反馈无单号分流：仅有目标 Skill 返回 handoff（不再按脚本名猜服务），缺 Skill 返回 unconfigured
        raw_msg = '  --flag 开头的多行工具问题\n"原话保真"  '
        p_fb_none = _run(["node", str(cli), "feedback", "--text", raw_msg], ws)
        self.assertEqual(0, p_fb_none.returncode, p_fb_none.stdout + p_fb_none.stderr)
        fb_none = json.loads(p_fb_none.stdout)
        self.assertEqual("unconfigured", fb_none["status"])
        self.assertFalse(fb_none["sent"])
        self.assertEqual(raw_msg, fb_none["message"])

        fb_skill = ws / "pkg/devops/adapters/skills/feedback/SKILL.md"
        fb_skill.parent.mkdir(parents=True)
        fb_skill.write_text("# 仅目标 Skill\n", encoding="utf-8")
        p_fb_skill = _run(["node", str(cli), "feedback", "--text", raw_msg], ws)
        self.assertEqual(0, p_fb_skill.returncode, p_fb_skill.stdout + p_fb_skill.stderr)
        fb_skill_res = json.loads(p_fb_skill.stdout)
        self.assertEqual("handoff", fb_skill_res["status"])
        self.assertFalse(fb_skill_res["sent"])
        self.assertEqual("pkg/devops/adapters/skills/feedback/SKILL.md", fb_skill_res["skill_path"])
        self.assertEqual(raw_msg, fb_skill_res["message"])

    def test_s02_source_identity_lossless_preview_and_repair(self) -> None:
        """S02：带空格目录身份、二进制拒预览、图片预览、Word 批注无损转换、缺件重建、人改保护与 retire 防改类。"""
        ws = _make_workspace(self.root / "s02-ws", with_adapters=False)
        cli = ws / "doc/extensions/devops/base/skills/story/scripts/core/story-cli.mjs"
        docx_svg = ws / "doc/extensions/devops/base/skills/story/scripts/core/docx-svg.py"

        # 1) 带空格目录：无 --out 拒绝且给出 --source-dir 命令；有 --out 仅目录取件不造假单号；显式单号 + --source-dir 正常
        space_dir = ws / "my docs" / "需求 说明"
        space_dir.mkdir(parents=True)
        (space_dir / "说明 1.md").write_text("# 带空格目录正文\n\n余额告警阈值 50 元。\n", encoding="utf-8")

        p_no_out = _run(["node", str(cli), "init", "my docs/需求 说明", "--json"], ws)
        self.assertNotEqual(0, p_no_out.returncode)
        no_out_data = json.loads(p_no_out.stdout)
        self.assertIn("--source-dir", no_out_data["error"]["observed"])

        p_dir_only = _run(["node", str(cli), "init", "my docs/需求 说明", "--out", "batches/dir-only", "--json"], ws)
        self.assertEqual(0, p_dir_only.returncode, p_dir_only.stdout + p_dir_only.stderr)
        dir_only = json.loads(p_dir_only.stdout)
        self.assertTrue(dir_only["ok"])
        self.assertIsNone(dir_only["resumable_feature"])
        self.assertEqual("my docs/需求 说明", dir_only["locator"])
        self.assertEqual(1, len(dir_only["items"]))
        self.assertIn("余额告警阈值", (ws / dir_only["items"][0]["readable_path"]).read_text(encoding="utf-8"))

        p_named = _run(["node", str(cli), "init", "K20", "--source-dir", "my docs/需求 说明", "--json"], ws)
        self.assertEqual(0, p_named.returncode, p_named.stdout + p_named.stderr)
        named_res = json.loads(p_named.stdout)
        self.assertEqual("K20", named_res["resumable_feature"])

        # 2) 二进制不可解码文件：story-cli --preview 与 docx-svg.py --preview 均须报错，严禁把替换字符当成功
        fid = "S02CASE"
        inbox = ws / "doc/features" / fid / "inbox"
        inbox.mkdir(parents=True)
        bad_bin = inbox / "corrupt.txt"
        bad_bin.write_bytes(b"\xff\xfe\x00\x80bad-binary")
        p_prev_bin = _run(["node", str(cli), "import", "--feature", fid, "--preview", f"doc/features/{fid}/inbox/corrupt.txt", "--json"], ws)
        self.assertNotEqual(0, p_prev_bin.returncode)
        self.assertFalse(json.loads(p_prev_bin.stdout)["ok"])
        p_py_bin = _run([sys.executable, "-X", "utf8", str(docx_svg), "--preview", str(bad_bin)], ws)
        self.assertNotEqual(0, p_py_bin.returncode)
        self.assertFalse(json.loads(p_py_bin.stdout)["ok"])
        self.assertFalse((ws / "doc/features" / fid / "AR/story-src/materials.json").exists(), "预览不得建立登记")
        bad_bin.unlink()

        # 3) 图片预览返回 kind=image 与真实字节摘要，不按文本解码
        img_file = inbox / "screen.png"
        img_file.write_bytes(PNG_1X1)
        p_prev_img = _run(["node", str(cli), "import", "--feature", fid, "--preview", f"doc/features/{fid}/inbox/screen.png", "--json"], ws)
        self.assertEqual(0, p_prev_img.returncode, p_prev_img.stdout + p_prev_img.stderr)
        img_meta = json.loads(p_prev_img.stdout)
        self.assertEqual("image", img_meta["kind"])
        self.assertEqual(hashlib.sha256(PNG_1X1).hexdigest(), img_meta["sha256"])

        # 4) 含批注 .docx 无损转换保留正文与批注
        docx_path = inbox / "spec.docx"
        with zipfile.ZipFile(docx_path, "w") as zf:
            zf.writestr("word/document.xml", (
                '<?xml version="1.0"?>'
                '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                '<w:body><w:p><w:r><w:t>主体条款：单日限额 200 元</w:t></w:r></w:p></w:body></w:document>'
            ))
            zf.writestr("word/comments.xml", (
                '<?xml version="1.0"?>'
                '<w:comments xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                '<w:comment w:id="1" w:author="产品负责人"><w:p><w:r><w:t>灰度阶段先按 100 元控制</w:t></w:r></w:p></w:comment>'
                '</w:comments>'
            ))
        p_prev_docx = _run(["node", str(cli), "import", "--feature", fid, "--preview", f"doc/features/{fid}/inbox/spec.docx", "--json"], ws)
        self.assertEqual(0, p_prev_docx.returncode, p_prev_docx.stdout + p_prev_docx.stderr)
        docx_prev = json.loads(p_prev_docx.stdout)
        self.assertIn("单日限额 200 元", docx_prev["text"])
        self.assertIn("灰度阶段先按 100 元控制", docx_prev["text"])

        # 5) 导入后：原件不变但派生阅读件丢失 -> 只重建缺件且不升版；人工改写阅读稿 -> 进入 held 与 held_details 不覆盖
        (inbox / ".classify.json").write_text(json.dumps({"spec.docx": "RR", "screen.png": "UX"}), encoding="utf-8")
        p_imp1 = _run(["node", str(cli), "import", "--feature", fid, "--json"], ws)
        self.assertEqual(0, p_imp1.returncode, p_imp1.stdout + p_imp1.stderr)
        mat_path = ws / "doc/features" / fid / "AR/story-src/materials.json"
        mat1 = json.loads(mat_path.read_text(encoding="utf-8"))
        spec_item = next(it for it in mat1["items"] if it["id"] == "local:spec.docx")
        reading_file = ws / "doc/features" / fid / spec_item["reading"]["path"]
        saved_reading = reading_file.read_bytes()
        reading_file.unlink()
        self.assertFalse(reading_file.exists())

        # 人工改动聚合稿 RR/prd.md，同时验证缺件重建与人改保留
        prd_file = ws / "doc/features" / fid / "RR/prd.md"
        human_prd = "# 人工补充后的 PRD\n\n保留人工裁决。\n"
        prd_file.write_text(human_prd, encoding="utf-8")
        p_imp2 = _run(["node", str(cli), "import", "--feature", fid, "--json"], ws)
        self.assertEqual(0, p_imp2.returncode, p_imp2.stdout + p_imp2.stderr)
        imp2 = json.loads(p_imp2.stdout)
        self.assertTrue(reading_file.is_file(), "原件未变、阅读件丢失时应只重建缺件")
        self.assertEqual(saved_reading, reading_file.read_bytes())
        reused_spec = next(r for r in imp2["reused"] if r["id"] == "local:spec.docx")
        self.assertEqual(1, reused_spec["version"], "重建缺件不得错误升版")
        self.assertIn(spec_item["reading"]["path"], reused_spec.get("repaired", []))
        self.assertEqual(human_prd, prd_file.read_text(encoding="utf-8"), "人工改动不得被缓存覆盖")
        self.assertIn("RR/prd.md", imp2["held"])
        self.assertTrue(any(d["path"] == "RR/prd.md" and d["human_sha256"] and d["incoming_sha256"] for d in imp2.get("held_details", [])))

        # 6) --retire 移出收件箱后，不抹登记、不许同键强改类别
        p_ret = _run(["node", str(cli), "import", "--feature", fid, "--retire", "spec.docx", "--json"], ws)
        self.assertEqual(0, p_ret.returncode, p_ret.stdout + p_ret.stderr)
        self.assertFalse(docx_path.exists())
        (inbox / "spec.docx").write_bytes((ws / "doc/features" / fid / json.loads(p_ret.stdout)["backup"]).read_bytes())
        (inbox / ".classify.json").write_text(json.dumps({"spec.docx": "SR", "screen.png": "UX"}), encoding="utf-8")
        p_reclass = _run(["node", str(cli), "import", "--feature", fid, "--json"], ws)
        self.assertNotEqual(0, p_reclass.returncode, "--retire 后不得借同键强改类别")
        self.assertIn("已作为 RR 导入", p_reclass.stdout)

        # 7) feature-paths.mjs resolveProjectPaths + resolveAuthorizedPath 将受管 output_root 与单号分开并拦截越界与联接逃逸（resolveBusinessRoot 与 fetchedPath 已退场）
        paths_mjs = (ws / "doc/extensions/devops/base/hooks/shared/feature-paths.mjs").resolve().as_uri()
        probe = (
            "const fp = await import(process.argv[1]);"
            "const root = process.argv[2];"
            "const direct = fp.resolveProjectPaths(root, 'AR1', { outputRoot: 'doc/reports/direct-req-1' });"
            "let escaped = false, junctionEscaped = false;"
            "try { fp.resolveProjectPaths(root, 'AR1', { outputRoot: '../outside' }); } catch { escaped = true; }"
            "try { fp.resolveProjectPaths(root, 'AR1', { outputRoot: 'framework/harness/reports/req-1' }); } catch { junctionEscaped = true; }"
            "console.log(JSON.stringify({ rel: direct.featureRel, hasRetiredFn: 'resolveBusinessRoot' in fp, hasFetched: 'fetchedPath' in direct || 'fetchedRel' in direct, escaped, junctionEscaped }));"
        )
        p_bus = _run(["node", "--input-type=module", "-e", probe, paths_mjs, str(ws)], ws)
        self.assertEqual(0, p_bus.returncode, p_bus.stdout + p_bus.stderr)
        bus = json.loads(p_bus.stdout)
        self.assertEqual("doc/reports/direct-req-1", bus["rel"])
        self.assertFalse(bus["hasRetiredFn"], "零生产调用的 resolveBusinessRoot 必须退场")
        self.assertFalse(bus["hasFetched"], "零消费的 fetchedPath/fetchedRel 必须退场")
        self.assertTrue(bus["escaped"])
        self.assertTrue(bus["junctionEscaped"])

    def test_s03_composite_baseline_oversized_split_and_managed_status(self) -> None:
        """S03：组合远端基线三向对照、超限忠实拆分与非正式维护件降级、纯受管 status 与旧清单隔离。"""
        ws = _make_workspace(self.root / "s03-adv", with_adapters=True)
        git_init_excluding_framework(ws)
        sys_dir = self.root / "s03-req-sys"
        shutil.copytree(REQ_SYS_SRC, sys_dir)
        env = {"STORY_REQUIREMENT_SYSTEM_DIR": str(sys_dir)}

        # 1) 组合远端基线：同正文 + 双附件 -> 换同名附件应变、无权读附件不声称基线
        ar_body = (sys_dir / "AR90006/design.md").read_bytes()
        ar_sha = hashlib.sha256(ar_body).hexdigest()
        detail_file = sys_dir / "AR90006/detail.json"
        detail = json.loads(detail_file.read_bytes())
        detail["sources"] = {"design.md": {"sha256": ar_sha, "revision": "AR90006-v1",
                                           "authority": {"owner": "甲方", "formality": "formal_requirement"}}}
        detail_file.write_text(json.dumps(detail), encoding="utf-8")
        att_dir = sys_dir / "AR90006/attachments"
        att_dir.mkdir(exist_ok=True)
        att_a, att_b1, att_b2 = PNG_1X1 + b"att-a", PNG_1X1 + b"att-b-v1", PNG_1X1 + b"att-b-v2"
        (att_dir / "a.png").write_bytes(att_a)
        (att_dir / "b.png").write_bytes(att_b1)

        def calc_composite(doc_hex: str, pairs: list[tuple[str, bytes]]) -> str:
            norm = sorted([{"remote_name": n, "sha256": hashlib.sha256(b).hexdigest()} for n, b in pairs],
                          key=lambda x: x["remote_name"])
            return hashlib.sha256(json.dumps([doc_hex, norm], separators=(",", ":")).encode("utf-8")).hexdigest()

        batch1 = ws / "doc/features/AR90006/b1"
        batch1.mkdir(parents=True)
        (ws / "doc/features/AR90006/req.json").write_text(
            json.dumps({"intake_context": {"design_intent": {"source_only": True}}}), encoding="utf-8",
        )
        rc1, res1, err1 = _run_hook_fetch(ws, {
            "project_root": str(ws), "plugin_id": "devops", "locator": "AR90006",
            "request_ref": "doc/features/AR90006/req.json", "blueprint_id": "AR90006",
            "component_id": "wallet-main", "material_dir": "doc/features/AR90006/b1",
        }, env=env)
        self.assertEqual(0, rc1, err1)
        self.assertEqual("success", res1["status"], res1)
        want_sha1 = calc_composite(ar_sha, [("b.png", att_b1), ("a.png", att_a)])
        self.assertEqual({"revision": "AR90006-v1", "sha256": want_sha1}, res1["remote_baseline"])

        # 只换同名附件 b.png，正文不变 -> 组合摘要必须变化
        (att_dir / "b.png").write_bytes(att_b2)
        batch2 = ws / "doc/features/AR90006/b2"
        batch2.mkdir(parents=True)
        rc2, res2, err2 = _run_hook_fetch(ws, {
            "project_root": str(ws), "plugin_id": "devops", "locator": "AR90006",
            "request_ref": "doc/features/AR90006/req.json", "blueprint_id": "AR90006",
            "component_id": "wallet-main", "material_dir": "doc/features/AR90006/b2",
        }, env=env)
        self.assertEqual(0, rc2, err2)
        self.assertEqual("success", res2["status"], res2)
        want_sha2 = calc_composite(ar_sha, [("a.png", att_a), ("b.png", att_b2)])
        self.assertEqual(want_sha2, res2["remote_baseline"]["sha256"])
        self.assertNotEqual(want_sha1, want_sha2)

        # 移去读附件权 -> 保留可用材料但不得声称取得 remote_baseline，且交回基线缺口
        detail["attachments_unreadable"] = True
        detail_file.write_text(json.dumps(detail), encoding="utf-8")
        batch3 = ws / "doc/features/AR90006/b3"
        batch3.mkdir(parents=True)
        rc3, res3, err3 = _run_hook_fetch(ws, {
            "project_root": str(ws), "plugin_id": "devops", "locator": "AR90006",
            "request_ref": "doc/features/AR90006/req.json", "blueprint_id": "AR90006",
            "component_id": "wallet-main", "material_dir": "doc/features/AR90006/b3",
        }, env=env)
        self.assertEqual(0, rc3, err3)
        self.assertEqual("success", res3["status"], res3)
        self.assertNotIn("remote_baseline", res3, "无权读附件不得伪造空附件基线")
        self.assertTrue(any(m.get("kind") == "remote_baseline" for m in res3.get("missing_materials", [])), res3)

        # 2) 超限 >256KiB 可按自然标题/段落边界忠实拆分 -> success 且拼接与原文逐字节一致
        split_src = ws / "split-src"
        split_src.mkdir()
        sections = [f"## 第 {i} 节 业务约束\n\n" + (f"条款 {i} 约束正文内容。\n" * 60) + "\n" for i in range(1, 220)]
        full_md = "# 超大但可拆分需求文档\n\n" + "".join(sections)
        self.assertGreater(len(full_md.encode("utf-8")), 262144)
        (split_src / "splittable.md").write_text(full_md, encoding="utf-8")
        split_batch = ws / "doc/features/SPLIT-1/b1"
        split_batch.mkdir(parents=True)
        rc_s, res_s, err_s = _run_hook_fetch(ws, {
            "project_root": str(ws), "plugin_id": "devops", "locator": "local:split-src",
            "request_ref": "doc/features/SPLIT-1/req.json", "blueprint_id": "SPLIT-1",
            "component_id": "wallet-main", "material_dir": "doc/features/SPLIT-1/b1",
        })
        self.assertEqual(0, rc_s, err_s)
        self.assertEqual("success", res_s["status"], res_s)
        mat_s = json.loads((ws / res_s["materialization"]).read_text(encoding="utf-8"))
        self.assertGreaterEqual(len(mat_s["items"]), 2)
        rejoined = "".join((ws / it["source_ref"]).read_text(encoding="utf-8") for it in mat_s["items"])
        self.assertEqual(full_md, rejoined, "分件拼接必须与原可读正文逐字节一致")
        for it in mat_s["items"]:
            self.assertLessEqual((ws / it["source_ref"]).stat().st_size, 262144)

        # 3) 同一不可拆超限件：标记为 non_formal_maintenance 且有主件时降级进 missing_materials；标记 formal/unspecified 时必须阻断
        detail.pop("attachments_unreadable", None)
        huge_line = "# 不可拆超限\n" + ("单行超限数据。" * 20000)
        (sys_dir / "SR90006/design.md").write_text(huge_line, encoding="utf-8")
        sr_sha = hashlib.sha256(huge_line.encode("utf-8")).hexdigest()
        sr_detail_file = sys_dir / "SR90006/detail.json"
        sr_detail = json.loads(sr_detail_file.read_bytes())

        for formality, expect_status in (("formal_requirement", "waiting"), ("unspecified", "waiting"), ("non_formal_maintenance", "success")):
            sr_detail["sources"] = {"design.md": {"sha256": sr_sha, "revision": "SR-v1",
                                                  "authority": {"owner": "维护组", "formality": formality}}}
            sr_detail_file.write_text(json.dumps(sr_detail), encoding="utf-8")
            detail_file.write_text(json.dumps(detail), encoding="utf-8")
            bdir = ws / f"doc/features/AR90006/formality-{formality}"
            bdir.mkdir(parents=True)
            rc_f, res_f, err_f = _run_hook_fetch(ws, {
                "project_root": str(ws), "plugin_id": "devops", "locator": "AR90006",
                "request_ref": "doc/features/AR90006/req.json", "blueprint_id": "AR90006",
                "component_id": "wallet-main", "material_dir": f"doc/features/AR90006/formality-{formality}",
            }, env=env)
            self.assertEqual(0, rc_f, err_f)
            self.assertEqual(expect_status, res_f["status"], (formality, res_f))
            if expect_status == "waiting":
                self.assertEqual("source_too_large", res_f["reason"])
            else:
                self.assertTrue(any("SR-design.md" in str(m.get("kind")) for m in res_f.get("missing_materials", [])), res_f)

        # 4) 纯受管无本地 materials.json 时 story-cli status 仍能读到受管请求，且与独立导入清单不串用
        (sys_dir / "SR90006/design.md").write_text("# 恢复后的 SR 设计\n\n接口说明。\n", encoding="utf-8")
        sr_detail.pop("sources", None)
        sr_detail_file.write_text(json.dumps(sr_detail), encoding="utf-8")
        home = self.root / "s03-host"
        session = home / "projects/s03.jsonl"
        session.parent.mkdir(parents=True)
        session.write_text(json.dumps({
            "type": "user", "uuid": "u1", "sessionId": "s03", "cwd": str(ws),
            "timestamp": "2026-12-19T12:00:00Z",
            "message": {"role": "user", "content": "请只拉取需求系统 AR90006 的材料。"},
        }) + "\n", encoding="utf-8")
        prep_probe = (
            "const [projectRoot, sess] = process.argv.slice(1);"
            "const { prepareDesignRequestWithSource } = require('./scripts/utils/automatic-request.ts');"
            "(async () => {"
            "  const r = await prepareDesignRequestWithSource({"
            "    projectRoot, frameworkRoot: projectRoot + '/framework', blueprintId: 'AR90006',"
            "    sessionRef: sess + '#u1', designIntent: { user_id: 'u1', source: { locator: 'AR90006' }, publication: 'unspecified', source_only: true }"
            "  });"
            "  if (r.originGap || !r.externalSource?.materialization) throw new Error(JSON.stringify(r));"
            "  console.log(JSON.stringify({ requestFile: r.requestFile }));"
            "})().catch(e => { console.error(e); process.exitCode = 1; });"
        )
        p_prep = _run(["node", "-r", "ts-node/register/transpile-only", "-e", prep_probe, str(ws), str(session)],
                      ws / "framework/harness", env={**env, "CLAUDE_CONFIG_DIR": str(home)})
        self.assertEqual(0, p_prep.returncode, p_prep.stdout + p_prep.stderr)
        self.assertFalse((ws / "doc/features/AR90006/AR/story-src/materials.json").exists())

        cli = ws / "doc/extensions/devops/base/skills/story/scripts/core/story-cli.mjs"
        p_st = _run(["node", str(cli), "status", "--feature", "AR90006", "--json"], ws, env={"CLAUDE_CONFIG_DIR": str(home)})
        self.assertEqual(0, p_st.returncode, p_st.stdout + p_st.stderr)
        st = json.loads(p_st.stdout)
        self.assertTrue(st.get("managed", {}).get("requests"), f"无本地 materials.json 时 status 必须返回受管请求：{st}")
        self.assertEqual("AR90006", st["managed"]["requests"][0]["locator"])
        self.assertTrue(st["managed"]["requests"][0]["source_refs"])

    def test_group1_rework_r13_r14_explicit_review_gif_svg_receipt_and_footnotes(self):
        """第一组返修反例（R13/R14）：显式目录包含 review/ 与 gif/svg 图片、篡改系统回执被拒、docx 脚注提取与缺件报错、无个人凭据回退。"""
        ws = _make_workspace(self.root / "g1-r13-r14", with_adapters=True)
        cli = ws / "doc/extensions/devops/base/skills/story/scripts/core/story-cli.mjs"

        # 1) R14: 显式本地目录中的 review/ 子目录不被收件箱规则排除，且 gif / svg 统一按图片留存
        src = ws / "local-pack"
        (src / "review").mkdir(parents=True)
        (src / "review" / "notes.md").write_text("# 评审背景\n\n必须保留的业务条件。\n", encoding="utf-8")
        (src / "anim.gif").write_bytes(b"GIF89a\x01\x00\x01\x00\x80\x00\x00\x00\x00\x00\xff\xff\xff!\xf9\x04\x01\x00\x00\x00\x00,\x00\x00\x00\x00\x01\x00\x01\x00\x00\x02\x02D\x01\x00;")
        (src / "diagram.svg").write_text('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10"><rect width="10" height="10"/></svg>', encoding="utf-8")
        p_init = _run(["node", str(cli), "init", "LOCAL-G1", "--source-dir", "local-pack", "--out", "batch-g1", "--json"], ws)
        self.assertEqual(0, p_init.returncode, p_init.stdout + p_init.stderr)
        res = json.loads(p_init.stdout)
        self.assertIn("review/notes.md", [it["origin"] for it in res["items"]], res)
        img_origins = {im["origin"] for im in res["images"]}
        self.assertTrue({"anim.gif", "diagram.svg"} <= img_origins, res)

        # 独立导入同样将 gif / svg 识别为图片（归 UX），不按非 UTF-8 文本拒绝
        inbox = ws / "doc/features/LOCAL-G1/inbox"
        inbox.mkdir(parents=True)
        shutil.copy2(src / "anim.gif", inbox / "anim.gif")
        shutil.copy2(src / "diagram.svg", inbox / "diagram.svg")
        (inbox / ".classify.json").write_text(json.dumps({"anim.gif": "UX", "diagram.svg": "UX"}), encoding="utf-8")
        p_imp_img = _run(["node", str(cli), "import", "--feature", "LOCAL-G1", "--json"], ws)
        self.assertEqual(0, p_imp_img.returncode, p_imp_img.stdout + p_imp_img.stderr)

        # 2) R14: 篡改 .receipt.json 对应文件字节后，import 必须拒绝，不按旧系统身份采纳
        batch_dir = inbox / "fetch-b1"
        batch_dir.mkdir(parents=True)
        orig_text = "# 系统原件\n\n原内容。\n"
        (batch_dir / "RR-prd.md").write_text("# 人工改过的版本\n\n未核实修改。\n", encoding="utf-8")
        (batch_dir / ".receipt.json").write_text(json.dumps({
            "mode": "fetch", "reqNo": "LOCAL-G1", "fetchedAt": "2026-12-20T00:00:00Z",
            "items": [{
                "name": "RR-prd.md", "role": "RR", "ticket": "RR001", "status": "fetched",
                "saved": "inbox/fetch-b1/RR-prd.md",
                "sha256": hashlib.sha256(orig_text.encode("utf-8")).hexdigest(),
            }],
        }), encoding="utf-8")
        p_tamper = _run(["node", str(cli), "import", "--feature", "LOCAL-G1", "--json"], ws)
        self.assertNotEqual(0, p_tamper.returncode)
        self.assertIn("回执", p_tamper.stdout)

        # 3) R14: docx-svg.py 提取被引用的脚注并保留锚点，缺 footnotes.xml 时明确报错不静默丢失
        docx_svg = ws / "doc/extensions/devops/base/skills/story/scripts/core/docx-svg.py"
        doc_xml = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
            '<w:body><w:p><w:r><w:t>主体规则</w:t></w:r><w:r><w:footnoteReference w:id="1"/></w:r></w:p></w:body>'
            '</w:document>'
        )
        fn_xml = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<w:footnotes xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
            '<w:footnote w:type="separator" w:id="0"><w:p><w:r><w:t>---</w:t></w:r></w:p></w:footnote>'
            '<w:footnote w:id="1"><w:p><w:r><w:t>关键例外条件</w:t></w:r></w:p></w:footnote>'
            '</w:footnotes>'
        )
        ok_docx = ws / "with-fn.docx"
        with zipfile.ZipFile(ok_docx, "w") as zf:
            zf.writestr("word/document.xml", doc_xml)
            zf.writestr("word/footnotes.xml", fn_xml)
        p_fn_ok = _run(["python", "-X", "utf8", str(docx_svg), "--preview", str(ok_docx)], ws)
        self.assertEqual(0, p_fn_ok.returncode, p_fn_ok.stdout + p_fn_ok.stderr)
        fn_out = json.loads(p_fn_ok.stdout)
        self.assertIn("[^fn-1]", fn_out["text"])
        self.assertIn("关键例外条件", fn_out["text"])

        missing_fn_docx = ws / "missing-fn.docx"
        with zipfile.ZipFile(missing_fn_docx, "w") as zf:
            zf.writestr("word/document.xml", doc_xml)
        p_fn_bad = _run(["python", "-X", "utf8", str(docx_svg), "--preview", str(missing_fn_docx)], ws)
        self.assertNotEqual(0, p_fn_bad.returncode)
        self.assertIn("footnote:1", p_fn_bad.stdout)

        # 4) R13: 去掉目标仓 token.js 后，即使 HOME 下存在 .cac.json，也不得回退读取个人配置
        adapters = ws / "doc/extensions/devops/adapters"
        (adapters / "scripts/token.js").unlink()
        fake_home = self.root / "fake-home-r13"
        fake_home.mkdir(parents=True)
        (fake_home / ".cac.json").write_text(json.dumps({"mcpServers": {"requirement-mcp": {"headers": {"X-MCP-Token": "leaked-personal-token"}}}}), encoding="utf-8")
        p_tok = _run(["node", str(cli), "init", "AR90099", "--out", "batch-no-tok", "--json"], ws,
                     env={"HOME": str(fake_home), "USERPROFILE": str(fake_home)})
        self.assertNotEqual(0, p_tok.returncode)
        tok_out = json.loads(p_tok.stdout)
        self.assertEqual("token_missing", tok_out.get("reason"), tok_out)
        self.assertNotIn(".cac.json", tok_out.get("unlock_condition", ""))

        # 5) R03: 仅目录取件缺 --out 时不得用目录名推断单号
        plain_dir = ws / "plain-folder"
        plain_dir.mkdir(parents=True)
        (plain_dir / "note.md").write_text("# 说明\n正文\n", encoding="utf-8")
        p_dir_no_out = _run(["node", str(cli), "init", "plain-folder", "--json"], ws)
        self.assertNotEqual(0, p_dir_no_out.returncode)
        self.assertIn("--out", p_dir_no_out.stdout)

        # 6) R14: 回执角色正确但票据号与关联单不符时，保留差异且不得转 .classify.json 绕过
        bad_ticket_inbox = ws / "doc/features/AR88002/inbox/b1"
        bad_ticket_inbox.mkdir(parents=True)
        sr_body = b"# SR doc\n"
        (bad_ticket_inbox / "SR-design.md").write_bytes(sr_body)
        (bad_ticket_inbox / ".receipt.json").write_text(json.dumps({
            "reqNo": "AR88002", "parentNo": "SR88002", "rrNo": "RR88002",
            "items": [{
                "name": "SR-design.md", "role": "SR", "ticket": "SR99999", "status": "fetched",
                "saved": "inbox/b1/SR-design.md", "sha256": hashlib.sha256(sr_body).hexdigest(),
            }],
        }), encoding="utf-8")
        (ws / "doc/features/AR88002/inbox/.classify.json").write_text(json.dumps({"b1/SR-design.md": "SR"}), encoding="utf-8")
        p_bad_t = _run(["node", str(cli), "import", "--feature", "AR88002", "--json"], ws)
        self.assertNotEqual(0, p_bad_t.returncode)
        self.assertIn("SR88002", p_bad_t.stdout)

    def test_r8_2_materialization_origin_standalone_images_and_split_fidelity(self):
        """8.2：fetch-source 保留 items[].origin（原件摘要与拆片序号、图归属）与顶层 standalone_images，同时通过 Maison 校验且辅助集保持纯图片。"""
        ws = _make_workspace(self.root / "r8-mat-origin", with_adapters=False)
        src_dir = ws / "input-pack"
        src_dir.mkdir(parents=True)
        # 1) 真实 .docx（含内嵌图，原件与转换件摘要不同） + 一张独立未引用图片（standalone_images） + 一份 >256KiB 可拆分的 Markdown
        docx_src = sorted(CAR_KEY_SUPP.glob("*.docx"))[0]
        shutil.copy2(docx_src, src_dir / docx_src.name)
        (src_dir / "solo-proto.png").write_bytes(PNG_1X1)
        big_section = "## 章节\n\n" + ("本段说明业务条件与验收要求。\n" * 600) + "\n"
        big_md = "\n".join(f"# 第 {i} 节\n\n{big_section}" for i in range(1, 20))
        self.assertGreater(len(big_md.encode("utf-8")), 262144)
        (src_dir / "large-spec.md").write_text(big_md, encoding="utf-8")

        mat_dir = "doc/reports/request/R8MAT/external-source/batch-r8"
        rc, out, err = _run_hook_fetch(ws, {
            "project_root": str(ws),
            "plugin_id": "devops",
            "locator": "local:input-pack",
            "blueprint_id": "R8MAT",
            "component_id": "R8MAT",
            "material_dir": mat_dir,
        })
        self.assertEqual(0, rc, err)
        self.assertEqual("success", out.get("status"), out)
        mat_doc = json.loads((ws / out["materialization"]).read_text(encoding="utf-8"))
        # 通过 Maison 3.1.0 真实 schema 与规则校验（扩展字段不丢且不触发 schema 拒绝）
        issues = _validate_with_maison31(ws, out["materialization"], "R8MAT", "R8MAT")
        self.assertEqual([], issues, issues)

        # 辅助集合保持纯图片且与正式 source_ref 交集为空
        item_refs = {it["source_ref"].split("#")[0] for it in mat_doc["items"]}
        aux_sources = out.get("material_sources") or []
        self.assertTrue(aux_sources, out)
        self.assertTrue(item_refs.isdisjoint(set(aux_sources)))
        for s in aux_sources:
            self.assertIn(Path(s).suffix.lower(), {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif", ".svg"}, s)

        # docx 条目：origin.sha256 为原件摘要且与转换后可读稿 source_sha256 不同，保留 origin.images
        docx_item = next(it for it in mat_doc["items"] if it.get("origin", {}).get("name") == docx_src.name)
        self.assertEqual("sha256:" + hashlib.sha256(docx_src.read_bytes()).hexdigest(), docx_item["origin"]["sha256"])
        self.assertNotEqual(docx_item["origin"]["sha256"], docx_item["source_sha256"])
        self.assertEqual(docx_src.stat().st_size, docx_item["origin"]["bytes"])
        self.assertTrue(docx_item["origin"].get("images"), docx_item)

        # 拆片大 Markdown：每个分片均保留同一原件名与原件摘要，part/total_parts 完整且合并还原逐字节一致
        split_items = [it for it in mat_doc["items"] if it.get("origin", {}).get("name") == "large-spec.md"]
        self.assertGreaterEqual(len(split_items), 2, split_items)
        split_items.sort(key=lambda it: it["origin"]["part"])
        self.assertEqual(list(range(1, len(split_items) + 1)), [it["origin"]["part"] for it in split_items])
        self.assertTrue(all(it["origin"]["total_parts"] == len(split_items) for it in split_items))
        merged = "".join((ws / it["source_ref"]).read_text(encoding="utf-8") for it in split_items)
        self.assertEqual(big_md, merged)

        # 顶层 standalone_images 保留独立未引用图片，且也在 material_sources 中
        standalone = mat_doc.get("standalone_images") or []
        self.assertEqual(1, len(standalone), mat_doc)
        self.assertEqual("solo-proto.png", standalone[0]["source"])
        self.assertEqual("sha256:" + hashlib.sha256(PNG_1X1).hexdigest(), standalone[0]["sha256"])
        self.assertIn(standalone[0]["path"], aux_sources)

        # 对照：整批只有图片、无可读正文 -> 返回 waiting (source_empty)，不伪造条目
        only_img_dir = ws / "only-img"
        only_img_dir.mkdir(parents=True)
        (only_img_dir / "only.png").write_bytes(PNG_1X1)
        rc2, out2, err2 = _run_hook_fetch(ws, {
            "project_root": str(ws),
            "plugin_id": "devops",
            "locator": "local:only-img",
            "blueprint_id": "R8IMG",
            "component_id": "R8IMG",
            "material_dir": "doc/reports/request/R8IMG/external-source/batch-empty",
        })
        self.assertEqual(0, rc2, err2)
        self.assertEqual("waiting", out2.get("status"), out2)
        self.assertEqual("source_empty", out2.get("reason"), out2)

    def test_s02_inventory_failfast_retire_meeting_tamper_and_sanitized_errors(self) -> None:
        """S02：只读盘点、导入失败前移零落盘、retire 原子校验、会议篡改拒复用、对接错误脱敏。"""
        ws = _make_workspace(self.root / "s02-protections", with_adapters=True)
        cli = ws / "doc/extensions/devops/base/skills/story/scripts/core/story-cli.mjs"

        # 1) 只读 status inventory：空目录、同名异目录、Word 锁文件忽略、已导入/变更/排除/不可读，且零写盘
        fid = "S02INV"
        inbox = ws / "doc/features" / fid / "inbox"
        (inbox / "a").mkdir(parents=True)
        (inbox / "b").mkdir(parents=True)
        (inbox / "a/spec.md").write_text("# A 规范\n\n条款 A。\n", encoding="utf-8")
        (inbox / "b/spec.md").write_text("# B 规范\n\n条款 B。\n", encoding="utf-8")
        (inbox / "~$draft.docx").write_bytes(b"word-lock-file")
        (inbox / "bin.dat").write_bytes(b"\xff\xfe\x00\x80invalid-utf8")

        def run_status_ro():
            snap = {p: p.read_bytes() for p in (ws / "doc/features" / fid).rglob("*") if p.is_file()}
            p = _run(["node", str(cli), "status", "--feature", fid, "--json"], ws)
            self.assertEqual(0, p.returncode, p.stdout + p.stderr)
            self.assertEqual(snap, {p: p.read_bytes() for p in (ws / "doc/features" / fid).rglob("*") if p.is_file()})
            return json.loads(p.stdout)

        st0 = run_status_ro()
        inv0 = st0["inventory"]
        self.assertTrue(inv0["exists"])
        by_path0 = {it["path"]: it for it in inv0["items"]}
        self.assertNotIn("~$draft.docx", by_path0, "Word 临时锁文件不得进入盘点")
        self.assertEqual("pending", by_path0["a/spec.md"]["state"])
        self.assertEqual("pending", by_path0["b/spec.md"]["state"])
        self.assertEqual("unknown", by_path0["bin.dat"]["state"])

        (inbox / "bin.dat").unlink()
        (inbox / ".classify.json").write_text(json.dumps({"a/spec.md": "RR", "b/spec.md": "SR"}), encoding="utf-8")
        self.assertEqual(0, _run(["node", str(cli), "import", "--feature", fid, "--json"], ws).returncode)
        st1 = run_status_ro()
        by_path1 = {it["path"]: it for it in st1["inventory"]["items"]}
        self.assertEqual("imported", by_path1["a/spec.md"]["state"])
        self.assertEqual("imported", by_path1["b/spec.md"]["state"])

        # 改写已导入原件字节 -> 盘点立刻变为 pending 且保留 previous_sha256 != sha256
        (inbox / "a/spec.md").write_text("# A 规范 v2\n\n修改后条款。\n", encoding="utf-8")
        st2 = run_status_ro()
        a_item = next(it for it in st2["inventory"]["items"] if it["path"] == "a/spec.md")
        self.assertEqual("pending", a_item["state"])
        self.assertNotEqual(a_item["sha256"], a_item["previous_sha256"])

        # 2) importSources 失败前移：首件 TXT + 尾件损坏 Word，及首件 Markdown + 尾件损坏 Word 均零落盘，修正后重试成功
        good_docx = sorted(CAR_KEY_SUPP.glob("*.docx"))[0]
        for case_fid, first_name, first_body in (
            ("FF-TXT", "a.txt", "首件纯文本规则。\n"),
            ("FF-MD", "a.md", "# 首件正文\n\n首件 Markdown 规则。\n"),
        ):
            ff_root = ws / "doc/features" / case_fid
            ff_inbox = ff_root / "inbox"
            ff_inbox.mkdir(parents=True)
            (ff_inbox / first_name).write_text(first_body, encoding="utf-8")
            (ff_inbox / "z.docx").write_bytes(b"corrupt-zip-payload")
            (ff_inbox / ".classify.json").write_text(json.dumps({first_name: "RR", "z.docx": "SR"}), encoding="utf-8")
            before_files = sorted(p.relative_to(ff_root).as_posix() for p in ff_root.rglob("*") if p.is_file())
            p_bad = _run(["node", str(cli), "import", "--feature", case_fid, "--json"], ws)
            self.assertNotEqual(0, p_bad.returncode)
            after_files = sorted(p.relative_to(ff_root).as_posix() for p in ff_root.rglob("*") if p.is_file())
            self.assertEqual(before_files, after_files, f"{case_fid} 尾件损坏不得先落盘首件或新建清单")
            shutil.copy2(good_docx, ff_inbox / "z.docx")
            p_ok = _run(["node", str(cli), "import", "--feature", case_fid, "--json"], ws)
            self.assertEqual(0, p_ok.returncode, p_ok.stdout + p_ok.stderr)

        # 3) retireSource：.classify.json 损坏时零移动原件；正常退件保留其他键并留存历史备份
        ret_fid = "S02RET"
        ret_inbox = ws / "doc/features" / ret_fid / "inbox"
        ret_inbox.mkdir(parents=True)
        (ret_inbox / "old.md").write_text("# 旧稿\n", encoding="utf-8")
        (ret_inbox / "keep.md").write_text("# 保留稿\n", encoding="utf-8")
        (ret_inbox / ".classify.json").write_text("{broken-json", encoding="utf-8")
        p_ret_bad = _run(["node", str(cli), "import", "--feature", ret_fid, "--retire", "old.md", "--json"], ws)
        self.assertNotEqual(0, p_ret_bad.returncode)
        self.assertTrue((ret_inbox / "old.md").is_file(), "归类文件损坏时原件不得被移走")
        self.assertFalse((ws / "doc/features" / ret_fid / ".backups").exists())

        (ret_inbox / ".classify.json").write_text(json.dumps({"old.md": "RR", "keep.md": "SR"}), encoding="utf-8")
        p_ret_ok = _run(["node", str(cli), "import", "--feature", ret_fid, "--retire", "old.md", "--json"], ws)
        self.assertEqual(0, p_ret_ok.returncode, p_ret_ok.stdout + p_ret_ok.stderr)
        self.assertFalse((ret_inbox / "old.md").exists())
        self.assertEqual({"keep.md": "SR"}, json.loads((ret_inbox / ".classify.json").read_text(encoding="utf-8")))

        # 4) saveMeetingVersion：篡改 original.docx / raw.md / media 后拒复用，且缺 raw.md 重建摘要不符也报错
        mt_fid = "S02MTG"
        mt_inbox = ws / "doc/features" / mt_fid / "inbox"
        mt_inbox.mkdir(parents=True)
        shutil.copy2(good_docx, mt_inbox / "meeting.docx")
        (mt_inbox / ".classify.json").write_text(json.dumps({"meeting.docx": "MEETING"}), encoding="utf-8")
        p_m1 = _run(["node", str(cli), "import", "--feature", mt_fid, "--json"], ws)
        self.assertEqual(0, p_m1.returncode, p_m1.stdout + p_m1.stderr)
        mdir = ws / "doc/features" / mt_fid / json.loads(p_m1.stdout)["meetings"][0]
        orig_raw = (mdir / "raw.md").read_bytes()
        (mdir / "raw.md").write_text("擅自篡改会议原文", encoding="utf-8")
        p_m_tamper = _run(["node", str(cli), "import", "--feature", mt_fid, "--json"], ws)
        self.assertNotEqual(0, p_m_tamper.returncode, "会议 raw.md 被篡改时不得原样复用")
        self.assertEqual("擅自篡改会议原文", (mdir / "raw.md").read_text(encoding="utf-8"), "篡改现场须保留不得覆盖")
        # 缺 raw.md 但 source.json 登记摘要与当前重建文本不符 -> 报错且不把旧摘要附到新文本
        (mdir / "raw.md").unlink()
        sjson = json.loads((mdir / "source.json").read_text(encoding="utf-8"))
        sjson["text_sha256"] = "0" * 64
        (mdir / "source.json").write_text(json.dumps(sjson), encoding="utf-8")
        p_m_mismatch = _run(["node", str(cli), "import", "--feature", mt_fid, "--json"], ws)
        self.assertNotEqual(0, p_m_mismatch.returncode)
        self.assertFalse((mdir / "raw.md").exists())

        # 5) 凭据与对接错误脱敏：虚构标识符写入 receipt.error / stderr / row.note，任何出口都不得回显
        sentinel = "SENTINEL_CRED_98765_SECRET"
        fake_abs = r"C:\Users\private-user\secret-token.json"
        adapter = ws / "doc/extensions/devops/adapters/scripts/story.js"
        for mode, script_body, expect_reason in (
            ("token_missing", f"console.error('{sentinel} {fake_abs}'); console.log(JSON.stringify({{reason:'token_missing', error:'Bearer {sentinel} at {fake_abs}'}})); process.exit(1);", "token_missing"),
            ("permission_denied", f"console.error('{sentinel}'); console.log(JSON.stringify({{reason:'permission_denied', error:'{sentinel}'}})); process.exit(1);", "permission_denied"),
            ("parse_fail", f"console.error('{sentinel} {fake_abs}'); console.log('not-json {sentinel}'); process.exit(1);", "source_fetch_failed"),
        ):
            adapter.write_text(script_body, encoding="utf-8")
            p_err = _run(["node", str(cli), "init", "AR90088", "--out", f"err-{mode}", "--json"], ws)
            self.assertNotEqual(0, p_err.returncode)
            out_doc = json.loads(p_err.stdout)
            self.assertEqual(expect_reason, out_doc["reason"], (mode, out_doc))
            self.assertNotIn(sentinel, p_err.stdout)
            self.assertNotIn(fake_abs, p_err.stdout)

    def test_s02_same_turn_three_channel_binding_refresh_local_ticket_and_excluded_image(self) -> None:
        """S02：同轮 init+import(--data)+fetch-source 单次拉取三通道分流、跨会话不复用、确认后换字节拒收、显式刷新、本地单号与排除图报错。"""
        ws = _make_workspace(self.root / "s02-three-channel", with_adapters=True)
        sys_dir = self.root / "s02-req-sys"
        shutil.copytree(REQ_SYS_SRC, sys_dir)
        git_init_excluding_framework(ws)
        cli = ws / "doc/extensions/devops/base/skills/story/scripts/core/story-cli.mjs"

        # 包装 story.js 记录真实系统拉取次数
        count_file = self.root / "fetch-count.txt"
        count_file.write_text("0", encoding="utf-8")
        story_js = ws / "doc/extensions/devops/adapters/scripts/story.js"
        real_js = story_js.with_name("story-real.js")
        story_js.rename(real_js)
        story_js.write_text(
            "const fs = require('node:fs');\n"
            "const { spawnSync } = require('node:child_process');\n"
            "const path = require('node:path');\n"
            f"const cf = {json.dumps(str(count_file))};\n"
            "if (process.argv[2] === 'fetch') fs.writeFileSync(cf, String(Number(fs.readFileSync(cf, 'utf8')) + 1));\n"
            "const r = spawnSync(process.execPath, [path.join(__dirname, 'story-real.js'), ...process.argv.slice(2)], { stdio: 'inherit' });\n"
            "process.exit(r.status ?? 1);\n",
            encoding="utf-8",
        )

        home = self.root / "s02-host"
        session = home / "projects/s02-turn.jsonl"
        session.parent.mkdir(parents=True)
        session_ref = f"{session}#u1"
        session.write_text(json.dumps({
            "type": "user", "uuid": "u1", "sessionId": "s02-turn", "cwd": str(ws),
            "timestamp": "2026-12-21T10:00:00Z",
            "message": {"role": "user", "content": "请按需求系统的 AR90006 开发交通卡自动充值，给我一份本地 Story 初稿。"},
        }) + "\n", encoding="utf-8")
        env = {"STORY_REQUIREMENT_SYSTEM_DIR": str(sys_dir), "CLAUDE_CONFIG_DIR": str(home)}

        # Step 1: 主会话首轮 init --session-ref 拉取一次系统件（count=1）并生成带发起身份的 .batch-receipt.json
        p_init = _run(["node", str(cli), "init", "AR90006", "--session-ref", session_ref, "--json"], ws, env=env)
        self.assertEqual(0, p_init.returncode, p_init.stdout + p_init.stderr)
        init_res = json.loads(p_init.stdout)
        self.assertEqual("1", count_file.read_text(encoding="utf-8"))
        self.assertTrue(init_res.get("batch_receipt_path"), init_res)
        self.assertEqual(session_ref, init_res.get("session_ref"), init_res)

        # Step 2: 用户放入本地补充 Word（含图）、旧草稿（仅取图 IMAGES）、仅出版参考件（publication_only）与排除件
        inbox = ws / "doc/features/AR90006/inbox"
        inbox.mkdir(parents=True, exist_ok=True)
        sup_docx, old_docx = sorted(CAR_KEY_SUPP.glob("*.docx"))[:2]
        shutil.copy2(sup_docx, inbox / "sup.docx")
        shutil.copy2(old_docx, inbox / "old-draft.docx")
        (inbox / "ref-guide.md").write_text("# 仅出版背景参考\n\n仅供业务稿背景阅读。\n", encoding="utf-8")
        (inbox / "skip.md").write_text("# 已排除草稿\n\n绝不进入正式范围。\n", encoding="utf-8")
        (inbox / ".classify.json").write_text(json.dumps({
            "sup.docx": "SR",
            "old-draft.docx": "IMAGES",
            "ref-guide.md": "RR",
            "skip.md": "RR",
        }), encoding="utf-8")

        # 通过自然只读 status --session-ref 取得 confirmation_handoff.next_import_args，且仅传非默认差异 --data（不手填全量 items/sha256）
        p_st = _run(["node", str(cli), "status", "--feature", "AR90006", "--session-ref", session_ref, "--json"], ws, env=env)
        self.assertEqual(0, p_st.returncode, p_st.stdout + p_st.stderr)
        st_res = json.loads(p_st.stdout)
        handoff = st_res.get("confirmation_handoff") or {}
        self.assertTrue(handoff.get("next_import_args"), handoff)
        self.assertEqual(init_res["batch_receipt_path"], handoff.get("receipt_path"), handoff)
        self.assertFalse((ws / "doc/features/AR90006/AR/story-src/materials.json").exists(), "status 必须保持只读")

        diff_data = {
            "decision": {"basis": "reply", "choice": "added", "quote": "材料已放进 inbox，请导入"},
            "overrides": [{"path": "ref-guide.md", "usage": "publication_only"}],
            "excluded": [{"path": "skip.md", "reason": "用户明确排除"}],
        }
        p_imp = _run(["node", str(cli), *handoff["next_import_args"], "--data", json.dumps(diff_data, ensure_ascii=False)], ws, env=env)
        self.assertEqual(0, p_imp.returncode, p_imp.stdout + p_imp.stderr)

        # Step 3: 原生 prepareDesignRequestWithSource 调 fetch-source.mjs：同轮零二次拉取，三通道严格分流且过 Maison 3.1 校验
        probe = """
        const [projectRoot, sessRef, uid] = process.argv.slice(1);
        const frameworkRoot = projectRoot + '/framework';
        const native = name => require('./scripts/utils/' + name + '.ts');
        (async () => {
          const prepared = await native('automatic-request').prepareDesignRequestWithSource({
            projectRoot, frameworkRoot, blueprintId: 'AR90006', sessionRef: sessRef,
            designIntent: { user_id: uid, source: { locator: 'AR90006' }, publication: 'local' }
          });
          if (prepared.originGap || !prepared.externalSource?.materialization) {
            console.log(JSON.stringify({ waiting: prepared.externalSource?.waiting, gap: prepared.originGap }));
            return;
          }
          const reqDoc = JSON.parse(require('fs').readFileSync(prepared.requestFile, 'utf8'));
          const pubVerified = native('design-source-acquisition').verifyExternalPublicationSources(
            { projectRoot, frameworkRoot, requestFile: prepared.requestFile,
              reportDir: require('path').dirname(prepared.requestFile),
              blueprintId: 'AR90006', intake: reqDoc.intake_context },
            prepared.externalSource
          );
          console.log(JSON.stringify({ externalSource: prepared.externalSource, pubVerified, requestFile: prepared.requestFile }));
        })().catch(e => { console.error(e); process.exitCode = 1; });
        """
        r_same = _run(["node", "-r", "ts-node/register/transpile-only", "-e", probe, str(ws), session_ref, "u1"],
                      ws / "framework/harness", env=env)
        self.assertEqual(0, r_same.returncode, r_same.stdout + r_same.stderr)
        same_out = json.loads(r_same.stdout)
        self.assertEqual("1", count_file.read_text(encoding="utf-8"), "同轮可核系统回执不得发起第二次远端拉取")
        ext_src = same_out["externalSource"]
        mat_doc = json.loads((ws / ext_src["materialization"]).read_text(encoding="utf-8"))
        mat_files = {it["source_ref"].split("#")[0] for it in mat_doc["items"]}
        mat_origins = {it.get("origin", {}).get("name") for it in mat_doc["items"]}
        self.assertIn("local-supplements/sup.docx", mat_origins, mat_origins)
        self.assertNotIn("local-supplements/old-draft.docx", mat_origins, "IMAGES 仅取图不得把旧正文放进工程物化清单")
        self.assertNotIn("local-supplements/ref-guide.md", mat_origins, "publication_only 不得进入工程物化清单")
        self.assertNotIn("local-supplements/skip.md", mat_origins, "明确排除件不得进入工程物化清单")
        aux_set = set(ext_src.get("material_sources") or [])
        pub_set = {p["path"] for p in ext_src.get("publication_sources") or []}
        self.assertTrue(aux_set, "sup.docx 与 old-draft.docx 抽出图片均应进入 material_sources")
        self.assertTrue(any(p.endswith("sup.docx") for p in pub_set), pub_set)
        self.assertTrue(any(p.endswith("publication/local/ref-guide.md") for p in pub_set), pub_set)
        self.assertEqual(set(), mat_files & aux_set)
        self.assertEqual(set(), mat_files & pub_set)
        self.assertEqual(set(), aux_set & pub_set)
        self.assertEqual(len(pub_set), len(same_out["pubVerified"]), "publication_sources 须通过 Maison 3.1 校验")

        # Step 4: 跨会话同单号不继承旧确认：普通开发请求严格 waiting(selection_identity_mismatch) 且零回退；source_only 独立拉取(count -> 2)不带旧补件
        session2 = home / "projects/s02-other.jsonl"
        session2.write_text(json.dumps({
            "type": "user", "uuid": "u2", "sessionId": "s02-other", "cwd": str(ws),
            "timestamp": "2026-12-21T11:00:00Z",
            "message": {"role": "user", "content": "请按需求系统的 AR90006 开发交通卡自动充值，给我一份本地 Story 初稿。"},
        }) + "\n", encoding="utf-8")
        other_req = ws / "doc/features/AR90006/other-req.json"
        other_req.write_text(json.dumps({
            "intake_context": {
                "session_ref": f"{session2}#u2",
                "user": {"id": "u2", "text": "请按需求系统的 AR90006 开发"},
                "user_messages": [{"id": "u2", "text": "请按需求系统的 AR90006 开发"}],
            }
        }), encoding="utf-8")
        rc_cross, res_cross, err_cross = _run_hook_fetch(ws, {
            "project_root": str(ws), "plugin_id": "devops", "locator": "AR90006",
            "request_ref": "doc/features/AR90006/other-req.json",
            "blueprint_id": "AR90006", "component_id": "AR90006",
            "material_dir": "doc/features/AR90006/cross-batch",
        }, env=env)
        self.assertEqual(0, rc_cross, err_cross)
        self.assertEqual("waiting", res_cross["status"], res_cross)
        self.assertEqual("selection_identity_mismatch", res_cross["reason"], res_cross)
        self.assertEqual("1", count_file.read_text(encoding="utf-8"), "跨会话不匹配时应停在 waiting，不得悄悄回退宽扫描或重拉")

        # 返修3：ctx.source_only 注入不得绕过会话身份校验，且同会话文件不同消息(#u2)也不得借 user_messages 冒用 #u1
        same_file_other_turn = ws / "doc/features/AR90006/same-file-u2-req.json"
        same_file_other_turn.write_text(json.dumps({
            "intake_context": {
                "session_ref": f"{session}#u2",
                "user": {"id": "u2", "text": "重新开始另一轮开发"},
                "user_messages": [
                    {"id": "u1", "text": "旧轮次"},
                    {"id": "u2", "text": "重新开始另一轮开发"},
                ],
            }
        }), encoding="utf-8")
        rc_s2, res_s2, err_s2 = _run_hook_fetch(ws, {
            "project_root": str(ws), "plugin_id": "devops", "locator": "AR90006",
            "request_ref": "doc/features/AR90006/same-file-u2-req.json",
            "blueprint_id": "AR90006", "component_id": "AR90006",
            "material_dir": "doc/features/AR90006/same-file-u2-batch",
            "source_only": True,
        }, env=env)
        self.assertEqual(0, rc_s2, err_s2)
        self.assertEqual("waiting", res_s2["status"], res_s2)
        self.assertEqual("selection_identity_mismatch", res_s2["reason"], res_s2)
        self.assertEqual("1", count_file.read_text(encoding="utf-8"), "ctx.source_only 注入与同会话不同消息均不得绕过校验或触发拉取")

        # 真实 request.json 的 source_only: true 可跨会话独立拉取最新系统件(count -> 2)不带旧补件
        so_req_cross = ws / "doc/features/AR90006/other-source-only-req.json"
        so_req_cross.write_text(json.dumps({
            "intake_context": {
                "session_ref": f"{session2}#u2",
                "user": {"id": "u2", "text": "请只拉取 AR90006 的最新系统材料"},
                "design_intent": {"source_only": True},
            }
        }), encoding="utf-8")
        rc_so, res_so, err_so = _run_hook_fetch(ws, {
            "project_root": str(ws), "plugin_id": "devops", "locator": "AR90006",
            "request_ref": "doc/features/AR90006/other-source-only-req.json",
            "blueprint_id": "AR90006", "component_id": "AR90006",
            "material_dir": "doc/features/AR90006/cross-source-only",
        }, env=env)
        self.assertEqual(0, rc_so, err_so)
        self.assertEqual("success", res_so["status"], res_so)
        self.assertEqual("2", count_file.read_text(encoding="utf-8"), "真实 request.json source_only 跨会话可独立拉取最新系统件")
        cross_mat = json.loads((ws / res_so["materialization"]).read_text(encoding="utf-8"))
        self.assertFalse(any("sup.docx" in str(it.get("origin", {}).get("name", "")) for it in cross_mat["items"]))

        # Step 5: 返修3——删除刷新关键词词表：无论消息是否含“不要重新拉取”或“请重新拉取”，fetch-source 均不靠猜词重拉；
        # 只有经用户授权走 init --session-ref 取新批 + import --receipt 绑定新回执后，再走同一路装配才送达新版！
        neg_req = ws / "doc/features/AR90006/neg-refresh-req.json"
        neg_req.write_text(json.dumps({
            "intake_context": {
                "session_ref": session_ref,
                "user": {"id": "u1", "text": "请按 AR90006 开发"},
                "user_messages": [
                    {"id": "u1", "text": "请按 AR90006 开发"},
                    {"id": "u1-no-refresh", "text": "不要重新拉取，继续用刚才确认的材料"},
                ],
            }
        }), encoding="utf-8")
        rc_neg, res_neg, err_neg = _run_hook_fetch(ws, {
            "project_root": str(ws), "plugin_id": "devops", "locator": "AR90006",
            "request_ref": "doc/features/AR90006/neg-refresh-req.json",
            "blueprint_id": "AR90006", "component_id": "AR90006",
            "material_dir": "doc/features/AR90006/neg-batch",
        }, env=env)
        self.assertEqual(0, rc_neg, err_neg)
        self.assertEqual("success", res_neg["status"], res_neg)
        self.assertEqual("2", count_file.read_text(encoding="utf-8"), "否定措辞不得误触发二次拉取")

        refresh_req = ws / "doc/features/AR90006/refresh-req.json"
        refresh_req.write_text(json.dumps({
            "intake_context": {
                "session_ref": session_ref,
                "user": {"id": "u1", "text": "请按 AR90006 开发"},
                "user_messages": [
                    {"id": "u1", "text": "请按 AR90006 开发"},
                    {"id": "u1-refresh", "text": "请重新拉取最新来源"},
                ],
            }
        }), encoding="utf-8")
        rc_no_guess, res_no_guess, err_no_guess = _run_hook_fetch(ws, {
            "project_root": str(ws), "plugin_id": "devops", "locator": "AR90006",
            "request_ref": "doc/features/AR90006/refresh-req.json",
            "blueprint_id": "AR90006", "component_id": "AR90006",
            "material_dir": "doc/features/AR90006/no-guess-batch",
        }, env=env)
        self.assertEqual(0, rc_no_guess, err_no_guess)
        self.assertEqual("success", res_no_guess["status"], res_no_guess)
        self.assertEqual("2", count_file.read_text(encoding="utf-8"), "正式 action 不得因历史消息文本私自发起第二次远端拉取")

        # 真实授权刷新：远端 AR 正文换版 -> story-cli init --session-ref 取新批(count -> 3) -> import --receipt 绑定新回执 -> 同一路装配交付新版(count 保持 3)
        new_ar_text = "# AR90006 刷新后新版\n\n新增授权刷新后的自动充值上限校验规则。\n"
        (sys_dir / "AR90006/design.md").write_text(new_ar_text, encoding="utf-8")
        p_ref_init = _run(["node", str(cli), "init", "AR90006", "--session-ref", session_ref, "--json"], ws, env=env)
        self.assertEqual(0, p_ref_init.returncode, p_ref_init.stdout + p_ref_init.stderr)
        ref_init_doc = json.loads(p_ref_init.stdout)
        self.assertEqual("3", count_file.read_text(encoding="utf-8"))
        ref_handoff = ref_init_doc["confirmation_handoff"]
        self.assertEqual(ref_init_doc["batch_receipt_path"], ref_handoff["receipt_path"])
        p_ref_imp = _run(["node", str(cli), *ref_handoff["next_import_args"], "--data", json.dumps(diff_data, ensure_ascii=False)], ws, env=env)
        self.assertEqual(0, p_ref_imp.returncode, p_ref_imp.stdout + p_ref_imp.stderr)

        rc_ref, res_ref, err_ref = _run_hook_fetch(ws, {
            "project_root": str(ws), "plugin_id": "devops", "locator": "AR90006",
            "request_ref": "doc/features/AR90006/refresh-req.json",
            "blueprint_id": "AR90006", "component_id": "AR90006",
            "material_dir": "doc/features/AR90006/refresh-batch",
        }, env=env)
        self.assertEqual(0, rc_ref, err_ref)
        self.assertEqual("success", res_ref["status"], res_ref)
        self.assertEqual("3", count_file.read_text(encoding="utf-8"), "绑定新回执后同一路装配零额外拉取")
        ref_mat = json.loads((ws / res_ref["materialization"]).read_text(encoding="utf-8"))
        ar_ref_item = next(it for it in ref_mat["items"] if it["item_id"] == "ar-AR90006")
        self.assertIn("新增授权刷新后的自动充值上限校验规则", (ws / ar_ref_item["source_ref"]).read_text(encoding="utf-8"))

        # Step 6: 确认后修改本地原件 -> waiting (source_changed_after_confirmation)
        (inbox / "sup.docx").write_bytes((inbox / "sup.docx").read_bytes() + b"tamper")
        same_req = ws / "doc/features/AR90006/same-req.json"
        same_req.write_text(json.dumps({
            "intake_context": {
                "session_ref": session_ref,
                "user": {"id": "u1", "text": "请按 AR90006 开发"},
                "user_messages": [{"id": "u1", "text": "请按 AR90006 开发"}],
            }
        }), encoding="utf-8")
        rc_chg, res_chg, err_chg = _run_hook_fetch(ws, {
            "project_root": str(ws), "plugin_id": "devops", "locator": "AR90006",
            "request_ref": "doc/features/AR90006/same-req.json",
            "blueprint_id": "AR90006", "component_id": "AR90006",
            "material_dir": "doc/features/AR90006/changed-batch",
        }, env=env)
        self.assertEqual(0, rc_chg, err_chg)
        self.assertEqual("waiting", res_chg["status"], res_chg)
        self.assertEqual("source_changed_after_confirmation", res_chg["reason"], res_chg)

        # Step 7: 有效本地单号未确认前返回 waiting(source_selection_required)；自然确认后零远端拉取且排除顶层 inbox/review/；无效单号与 cu- 均明拒
        loc_inbox = ws / "doc/features/ISSUE-206/inbox"
        loc_inbox.mkdir(parents=True)
        (loc_inbox / "spec.md").write_text("# 本地单需求\n\n本地规格正文。\n", encoding="utf-8")
        (loc_inbox / "review").mkdir()
        (loc_inbox / "review/feedback.md").write_text("# 外部评审回稿\n\n不得混入收件箱业务正文。\n", encoding="utf-8")
        (loc_inbox / ".classify.json").write_text(json.dumps({"spec.md": "RR"}), encoding="utf-8")
        loc_sess = f"{session}#loc1"
        loc_req = ws / "doc/features/ISSUE-206/loc-req.json"
        loc_req.write_text(json.dumps({
            "intake_context": {
                "session_ref": loc_sess,
                "user": {"id": "loc1", "text": "按 ISSUE-206 开发"},
                "user_messages": [{"id": "loc1", "text": "按 ISSUE-206 开发"}],
            }
        }), encoding="utf-8")
        rc_loc_pre, res_loc_pre, err_loc_pre = _run_hook_fetch(ws, {
            "project_root": str(ws), "plugin_id": "devops", "locator": "ISSUE-206",
            "request_ref": "doc/features/ISSUE-206/loc-req.json",
            "blueprint_id": "ISSUE-206", "component_id": "ISSUE-206",
            "material_dir": "doc/features/ISSUE-206/local-batch-pre",
        }, env=env)
        self.assertEqual(0, rc_loc_pre, err_loc_pre)
        self.assertEqual("waiting", res_loc_pre["status"], res_loc_pre)
        self.assertEqual("source_selection_required", res_loc_pre["reason"], res_loc_pre)
        self.assertEqual("3", count_file.read_text(encoding="utf-8"), "本地单不得访问远端")

        p_loc_st = _run(["node", str(cli), "status", "--feature", "ISSUE-206", "--session-ref", loc_sess, "--json"], ws, env=env)
        self.assertEqual(0, p_loc_st.returncode, p_loc_st.stdout + p_loc_st.stderr)
        loc_handoff = json.loads(p_loc_st.stdout)["confirmation_handoff"]
        p_loc_imp = _run([
            "node", str(cli), *loc_handoff["next_import_args"],
            "--data", json.dumps({"decision": {"basis": "reply", "choice": "added", "quote": "材料已放进 inbox，请导入"}}, ensure_ascii=False),
        ], ws, env=env)
        self.assertEqual(0, p_loc_imp.returncode, p_loc_imp.stdout + p_loc_imp.stderr)

        rc_loc, res_loc, err_loc = _run_hook_fetch(ws, {
            "project_root": str(ws), "plugin_id": "devops", "locator": "ISSUE-206",
            "request_ref": "doc/features/ISSUE-206/loc-req.json",
            "blueprint_id": "ISSUE-206", "component_id": "ISSUE-206",
            "material_dir": "doc/features/ISSUE-206/local-batch",
        }, env=env)
        self.assertEqual(0, rc_loc, err_loc)
        self.assertEqual("success", res_loc["status"], res_loc)
        self.assertEqual("3", count_file.read_text(encoding="utf-8"), "本地单不得访问远端")
        loc_mat = json.loads((ws / res_loc["materialization"]).read_text(encoding="utf-8"))
        loc_origins = {it.get("origin", {}).get("name") for it in loc_mat["items"]}
        self.assertTrue(any("spec.md" in str(o) for o in loc_origins), loc_origins)
        self.assertFalse(any("feedback.md" in str(o) for o in loc_origins), "本地单 inbox/review 必须继续排除")

        for bad_loc in ("NO-SUCH-999", "cu-AR90006--c1"):
            rc_none, res_none, _ = _run_hook_fetch(ws, {
                "project_root": str(ws), "plugin_id": "devops", "locator": bad_loc,
                "blueprint_id": "NO-SUCH-999", "component_id": "NO-SUCH-999",
                "material_dir": "doc/features/NO-SUCH-999/batch",
            }, env=env)
            self.assertEqual(0, rc_none)
            self.assertEqual("invalid_locator", res_none["reason"], (bad_loc, res_none))

        # Step 8: 明确排除的图片经真实 story-cli import --data 登记，仍被 Story 正文引用 -> resolveAdoptedMaterials 报告 excluded_image_referenced
        ex_fid = "EXIMG-1"
        ex_inbox = ws / "doc/features" / ex_fid / "inbox"
        ex_inbox.mkdir(parents=True)
        (ex_inbox / "old-ui.png").write_bytes(PNG_1X1)
        (ex_inbox / ".classify.json").write_text(json.dumps({"old-ui.png": "UX"}), encoding="utf-8")
        p_ex = _run(["node", str(cli), "import", "--feature", ex_fid, "--json"], ws)
        self.assertEqual(0, p_ex.returncode, p_ex.stdout + p_ex.stderr)
        mat_file = ws / "doc/features" / ex_fid / "AR/story-src/materials.json"
        mat_json = json.loads(mat_file.read_text(encoding="utf-8"))
        img_rel = mat_json["items"][0]["assets"][0]["path"]
        p_ex_sel = _run([
            "node", str(cli), "import", "--feature", ex_fid,
            "--session-ref", "s-ex#u1",
            "--data", json.dumps({
                "decision": {"basis": "reply", "choice": "no_supplement", "quote": "现有材料就是全部，旧版原型图排除"},
                "image_decisions": [{"path": img_rel, "disposition": "excluded", "reason": "旧版原型已作废"}],
            }, ensure_ascii=False),
            "--json",
        ], ws)
        self.assertEqual(0, p_ex_sel.returncode, p_ex_sel.stdout + p_ex_sel.stderr)
        mat_after = json.loads(mat_file.read_text(encoding="utf-8"))
        self.assertEqual(
            [{"path": img_rel, "disposition": "excluded", "reason": "旧版原型已作废"}],
            (mat_after.get("notes") or {}).get("source_selection", {}).get("image_decisions"),
            mat_after.get("notes"),
        )
        story_md = ws / "doc/features" / ex_fid / "AR/story.md"
        story_md.write_text(f"# 故事\n\n![误引旧图](../{img_rel})\n", encoding="utf-8")
        p_ex_st = _run(["node", str(cli), "status", "--feature", ex_fid, "--json"], ws)
        self.assertEqual(0, p_ex_st.returncode, p_ex_st.stdout + p_ex_st.stderr)
        gaps = json.loads(p_ex_st.stdout).get("adopted_gaps") or []
        self.assertTrue(any(g.get("kind") == "excluded_image_referenced" for g in gaps), gaps)

    def test_s02_r01_ar_empty_inbox_system_overrides_all_excluded_and_public_scope_cli(self) -> None:
        """R01/R02：AR 空收件箱自然确认、独立 init 不跨会话复用、全排除与仅出版系统项分流、import --scope 公开 CLI 失败保原件。"""
        ws = _make_workspace(self.root / "s02-r01-edge", with_adapters=True)
        sys_dir = self.root / "s02-r01-sys"
        shutil.copytree(REQ_SYS_SRC, sys_dir)
        git_init_excluding_framework(ws)
        cli = ws / "doc/extensions/devops/base/skills/story/scripts/core/story-cli.mjs"

        count_file = self.root / "r01-fetch-count.txt"
        count_file.write_text("0", encoding="utf-8")
        story_js = ws / "doc/extensions/devops/adapters/scripts/story.js"
        real_js = story_js.with_name("story-real.js")
        story_js.rename(real_js)
        story_js.write_text(
            "const fs = require('node:fs');\n"
            "const { spawnSync } = require('node:child_process');\n"
            "const path = require('node:path');\n"
            f"const cf = {json.dumps(str(count_file))};\n"
            "if (process.argv[2] === 'fetch') fs.writeFileSync(cf, String(Number(fs.readFileSync(cf, 'utf8')) + 1));\n"
            "const r = spawnSync(process.execPath, [path.join(__dirname, 'story-real.js'), ...process.argv.slice(2)], { stdio: 'inherit' });\n"
            "process.exit(r.status ?? 1);\n",
            encoding="utf-8",
        )
        env = {"STORY_REQUIREMENT_SYSTEM_DIR": str(sys_dir)}

        # 1) 独立 init（不带 --session-ref）不得被另一开发会话按 --session-ref 自动复用
        p_standalone = _run(["node", str(cli), "init", "AR90006", "--json"], ws, env=env)
        self.assertEqual(0, p_standalone.returncode, p_standalone.stdout + p_standalone.stderr)
        self.assertEqual("1", count_file.read_text(encoding="utf-8"))
        p_st_miss = _run(["node", str(cli), "status", "--feature", "AR90006", "--session-ref", "sess-a#u1", "--json"], ws, env=env)
        self.assertEqual(0, p_st_miss.returncode, p_st_miss.stdout + p_st_miss.stderr)
        self.assertIsNone(json.loads(p_st_miss.stdout)["confirmation_handoff"]["receipt_path"], "独立 init 回执不得被其他会话自动认领")

        # 2) AR 空收件箱（用户答不补）：init --session-ref -> status -> import（不传 --data 且无本地文件）-> fetch-source 零二次拉取
        sess_empty = "sess-empty#e1"
        p_init2 = _run(["node", str(cli), "init", "AR90006", "--session-ref", sess_empty, "--json"], ws, env=env)
        self.assertEqual(0, p_init2.returncode, p_init2.stdout + p_init2.stderr)
        self.assertEqual("2", count_file.read_text(encoding="utf-8"))
        p_st2 = _run(["node", str(cli), "status", "--feature", "AR90006", "--session-ref", sess_empty, "--json"], ws, env=env)
        self.assertEqual(0, p_st2.returncode, p_st2.stdout + p_st2.stderr)
        handoff2 = json.loads(p_st2.stdout)["confirmation_handoff"]
        self.assertEqual(json.loads(p_init2.stdout)["batch_receipt_path"], handoff2["receipt_path"])
        p_imp2 = _run([
            "node", str(cli), *handoff2["next_import_args"],
            "--data", json.dumps({"decision": {"basis": "reply", "choice": "no_supplement", "quote": "现有材料就是全部"}}, ensure_ascii=False),
        ], ws, env=env)
        self.assertEqual(0, p_imp2.returncode, p_imp2.stdout + p_imp2.stderr)

        req_empty = ws / "doc/features/AR90006/req-empty.json"
        req_empty.write_text(json.dumps({
            "intake_context": {"session_ref": sess_empty, "user": {"id": "e1", "text": "开发 AR90006"}, "user_messages": [{"id": "e1", "text": "开发 AR90006"}]}
        }), encoding="utf-8")
        rc_e, res_e, err_e = _run_hook_fetch(ws, {
            "project_root": str(ws), "plugin_id": "devops", "locator": "AR90006",
            "request_ref": "doc/features/AR90006/req-empty.json",
            "blueprint_id": "AR90006", "component_id": "AR90006",
            "material_dir": "doc/features/AR90006/empty-batch",
        }, env=env)
        self.assertEqual(0, rc_e, err_e)
        self.assertEqual("success", res_e["status"], res_e)
        self.assertEqual("2", count_file.read_text(encoding="utf-8"), "AR 空收件箱确认后不得二次拉取")
        mat_e = json.loads((ws / res_e["materialization"]).read_text(encoding="utf-8"))
        self.assertTrue(mat_e["items"], "系统主件应进入工程物化清单")

        # 3) 全排除：显式 items=[] -> fetch-source 返回 waiting(source_all_excluded)，不回退宽扫描
        p_ex_all = _run([
            "node", str(cli), *handoff2["next_import_args"],
            "--data", json.dumps({
                "decision": {"basis": "reply", "choice": "subset", "quote": "本轮暂不采用任何材料"},
                "items": [],
                "excluded": [{"path": "AR90006", "reason": "本轮暂不采用"}],
            }, ensure_ascii=False),
        ], ws, env=env)
        self.assertEqual(0, p_ex_all.returncode, p_ex_all.stdout + p_ex_all.stderr)
        rc_ex, res_ex, err_ex = _run_hook_fetch(ws, {
            "project_root": str(ws), "plugin_id": "devops", "locator": "AR90006",
            "request_ref": "doc/features/AR90006/req-empty.json",
            "blueprint_id": "AR90006", "component_id": "AR90006",
            "material_dir": "doc/features/AR90006/all-excluded-batch",
        }, env=env)
        self.assertEqual(0, rc_ex, err_ex)
        self.assertEqual("waiting", res_ex["status"], res_ex)
        self.assertEqual("source_all_excluded", res_ex["reason"], res_ex)
        self.assertEqual("2", count_file.read_text(encoding="utf-8"))

        # 4) 系统项改为 publication_only + 本地件作为 engineering -> 分流按项真实 kind 走
        inbox = ws / "doc/features/AR90006/inbox"
        inbox.mkdir(parents=True, exist_ok=True)
        (inbox / "local-eng.md").write_text("# 本地权威规格\n\n以本件作为工程范围。\n", encoding="utf-8")
        (inbox / ".classify.json").write_text(json.dumps({"local-eng.md": "AR"}), encoding="utf-8")
        p_sys_pub = _run([
            "node", str(cli), *handoff2["next_import_args"],
            "--data", json.dumps({
                "decision": {"basis": "reply", "choice": "added", "quote": "已放入本地规格，系统 AR 仅出版查阅"},
                "overrides": [{"path": "system:AR90006", "usage": "publication_only"}],
            }, ensure_ascii=False),
        ], ws, env=env)
        self.assertEqual(0, p_sys_pub.returncode, p_sys_pub.stdout + p_sys_pub.stderr)
        rc_sp, res_sp, err_sp = _run_hook_fetch(ws, {
            "project_root": str(ws), "plugin_id": "devops", "locator": "AR90006",
            "request_ref": "doc/features/AR90006/req-empty.json",
            "blueprint_id": "AR90006", "component_id": "AR90006",
            "material_dir": "doc/features/AR90006/sys-pub-batch",
        }, env=env)
        self.assertEqual(0, rc_sp, err_sp)
        self.assertEqual("success", res_sp["status"], res_sp)
        mat_sp = json.loads((ws / res_sp["materialization"]).read_text(encoding="utf-8"))
        mat_sp_names = [str(it.get("origin", {}).get("name", "")) for it in mat_sp["items"]]
        self.assertTrue(any("local-supplements/local-eng.md" == n for n in mat_sp_names), mat_sp_names)
        self.assertFalse(any("AR-design.md" in n for n in mat_sp_names), mat_sp_names)
        pub_sp = list(res_sp.get("publication_sources") or [])
        self.assertTrue(any("AR-design.md" in p for p in pub_sp), pub_sp)
        sel_sp = json.loads((ws / "doc/features/AR90006/AR/story-src/materials.json").read_text(encoding="utf-8"))["notes"]["source_selection"]["selected_items"]
        sel_kinds = {it["path"]: (it["kind"], it["usage"]) for it in sel_sp}
        self.assertEqual(("system", "publication_only"), sel_kinds.get("AR-design.md"), sel_kinds)
        self.assertEqual(("local", "engineering"), sel_kinds.get("local-eng.md"), sel_kinds)

        # 5) import --scope 走 Maison 公开 CLI 校验：先写合法正式清单，再给非法 scope 验失败保留原件且清临时候选
        good_scope = [{"item_id": "local-eng", "kind": "requirement", "source": "doc/features/AR90006/AR/story-src/upstream.md",
                       "authority": {"owner": "产品", "formality": "unspecified"}}]
        p_sc_ok = _run(["node", str(cli), "import", "--feature", "AR90006", "--component", "wallet-transit", "--scope", json.dumps(good_scope, ensure_ascii=False), "--json"], ws, env=env)
        self.assertEqual(0, p_sc_ok.returncode, p_sc_ok.stdout + p_sc_ok.stderr)
        formal_mat = ws / json.loads(p_sc_ok.stdout)["materialization"]
        self.assertTrue(formal_mat.exists(), formal_mat)

        # 6) 返修3 反例集：
        # 6a) 显式 --receipt 跨会话套用 & 独立 init 回执套用 -> import 与 status 均明拒
        standalone_rec = json.loads(p_standalone.stdout)["batch_receipt_path"]
        empty_rec = json.loads(p_init2.stdout)["batch_receipt_path"]
        for bad_rec, desc in ((empty_rec, "跨会话旧回执"), (standalone_rec, "无身份独立 init 回执")):
            p_bad_imp = _run([
                "node", str(cli), "import", "--feature", "AR90006",
                "--session-ref", "sess-new#n9", "--receipt", bad_rec, "--json",
            ], ws, env=env)
            self.assertNotEqual(0, p_bad_imp.returncode, f"显式传 {desc} 必须被 import 拒绝：{p_bad_imp.stdout}")
            p_bad_st = _run([
                "node", str(cli), "status", "--feature", "AR90006",
                "--session-ref", "sess-new#n9", "--receipt", bad_rec, "--json",
            ], ws, env=env)
            self.assertEqual(0, p_bad_st.returncode, p_bad_st.stdout + p_bad_st.stderr)
            st_ho = json.loads(p_bad_st.stdout)["confirmation_handoff"]
            self.assertIsNone(st_ho.get("receipt_path"), f"{desc} 不得进入 receipt_path：{st_ho}")
            self.assertTrue(st_ho.get("receipt_error"), f"{desc} 须明确报 receipt_error：{st_ho}")

        # 6b) 核 selected_items 系统项版本不再硬写 1（取真实修订或摘要）
        sel_all = json.loads((ws / "doc/features/AR90006/AR/story-src/materials.json").read_text(encoding="utf-8"))["notes"]["source_selection"]["selected_items"]
        sys_entry = next(it for it in sel_all if it["kind"] == "system")
        self.assertNotEqual(1, sys_entry["version"], f"无系统 revision 时不得硬写 1：{sys_entry}")
        self.assertTrue(str(sys_entry["version"]).startswith("sha256:"), sys_entry)

        # 6c) 同名本地件与系统件（AR-design.md）：裸名明拒并给可复用键；按 local:/system: 精确排除互不误伤
        (inbox / "AR-design.md").write_text("# 本地同名 AR 设计\n\n本地独有条款。\n", encoding="utf-8")
        cls_map = json.loads((inbox / ".classify.json").read_text(encoding="utf-8"))
        cls_map["AR-design.md"] = "AR"
        (inbox / ".classify.json").write_text(json.dumps(cls_map, ensure_ascii=False), encoding="utf-8")
        p_amb = _run([
            "node", str(cli), *handoff2["next_import_args"],
            "--data", json.dumps({
                "decision": {"basis": "reply", "choice": "subset", "quote": "排除 AR-design.md"},
                "excluded": ["AR-design.md"],
            }, ensure_ascii=False),
        ], ws, env=env)
        self.assertNotEqual(0, p_amb.returncode, f"同名本地与系统件裸名排除必须报歧义：{p_amb.stdout}")
        self.assertIn("local:AR-design.md", p_amb.stdout)
        self.assertIn("system:AR:AR90006", p_amb.stdout)

        p_dis = _run([
            "node", str(cli), *handoff2["next_import_args"],
            "--data", json.dumps({
                "decision": {"basis": "reply", "choice": "subset", "quote": "仅排除本地 AR-design.md"},
                "excluded": ["local:AR-design.md"],
            }, ensure_ascii=False),
        ], ws, env=env)
        self.assertEqual(0, p_dis.returncode, p_dis.stdout + p_dis.stderr)
        rc_dis, res_dis, err_dis = _run_hook_fetch(ws, {
            "project_root": str(ws), "plugin_id": "devops", "locator": "AR90006",
            "request_ref": "doc/features/AR90006/req-empty.json",
            "blueprint_id": "AR90006", "component_id": "AR90006",
            "material_dir": "doc/features/AR90006/disambig-batch",
        }, env=env)
        self.assertEqual(0, rc_dis, err_dis)
        self.assertEqual("success", res_dis["status"], res_dis)
        mat_dis = json.loads((ws / res_dis["materialization"]).read_text(encoding="utf-8"))
        dis_origins = {it["origin"]["name"] for it in mat_dis["items"]}
        self.assertIn("AR-design.md", dis_origins, "排除 local:AR-design.md 不得误杀系统 AR-design.md")
        self.assertNotIn("local-supplements/AR-design.md", dis_origins)

        # 6d) 两子目录同名图片（dirA/pic.png 与 dirB/pic.png，异字节）在 aux-images 下共存且逐字节校验；
        # 纯文本标 images_only 不进 materialization，只出版单独选定时返回 source_empty
        png_a = PNG_1X1
        png_b = PNG_1X1 + b"\x00extra-b"
        (inbox / "dirA").mkdir(parents=True, exist_ok=True)
        (inbox / "dirB").mkdir(parents=True, exist_ok=True)
        (inbox / "dirA/pic.png").write_bytes(png_a)
        (inbox / "dirB/pic.png").write_bytes(png_b)
        (inbox / "old-text.md").write_text("# 过期纯文本\n\n绝对不可进入工程物化清单。\n", encoding="utf-8")
        cls_map.update({"dirA/pic.png": "UX", "dirB/pic.png": "UX", "old-text.md": "RR"})
        (inbox / ".classify.json").write_text(json.dumps(cls_map, ensure_ascii=False), encoding="utf-8")
        p_imgs = _run([
            "node", str(cli), *handoff2["next_import_args"],
            "--data", json.dumps({
                "decision": {"basis": "reply", "choice": "added", "quote": "已放入两张原型图与旧稿，只取图"},
                "excluded": ["local:AR-design.md"],
                "overrides": [
                    {"path": "dirA/pic.png", "usage": "images_only"},
                    {"path": "dirB/pic.png", "usage": "images_only"},
                    {"path": "old-text.md", "usage": "images_only"},
                ],
            }, ensure_ascii=False),
        ], ws, env=env)
        self.assertEqual(0, p_imgs.returncode, p_imgs.stdout + p_imgs.stderr)
        rc_img, res_img, err_img = _run_hook_fetch(ws, {
            "project_root": str(ws), "plugin_id": "devops", "locator": "AR90006",
            "request_ref": "doc/features/AR90006/req-empty.json",
            "blueprint_id": "AR90006", "component_id": "AR90006",
            "material_dir": "doc/features/AR90006/two-subdir-imgs",
        }, env=env)
        self.assertEqual(0, rc_img, err_img)
        self.assertEqual("success", res_img["status"], res_img)
        mat_img = json.loads((ws / res_img["materialization"]).read_text(encoding="utf-8"))
        self.assertFalse(any("old-text.md" in str(it.get("origin", {}).get("name", "")) for it in mat_img["items"]),
                         "无图纯文本标 images_only 绝不得将正文放进 materialization")
        aux_shas = {hashlib.sha256((ws / p).read_bytes()).hexdigest() for p in res_img.get("material_sources") or []}
        self.assertIn(hashlib.sha256(png_a).hexdigest(), aux_shas, res_img.get("material_sources"))
        self.assertIn(hashlib.sha256(png_b).hexdigest(), aux_shas, res_img.get("material_sources"))
        self.assertTrue(any("old-text.md" in str(m.get("kind")) for m in res_img.get("missing_materials") or []), res_img)

        # 仅出版单选 -> waiting(source_empty)
        p_pub_only = _run([
            "node", str(cli), *handoff2["next_import_args"],
            "--data", json.dumps({
                "decision": {"basis": "reply", "choice": "subset", "quote": "只选本地件作出版查阅"},
                "items": [{"path": "local:local-eng.md", "usage": "publication_only"}],
                "excluded": ["system:AR:AR90006", "system:SR:SR90006", "system:RR:RR90006"],
            }, ensure_ascii=False),
        ], ws, env=env)
        self.assertEqual(0, p_pub_only.returncode, p_pub_only.stdout + p_pub_only.stderr)
        rc_po, res_po, err_po = _run_hook_fetch(ws, {
            "project_root": str(ws), "plugin_id": "devops", "locator": "AR90006",
            "request_ref": "doc/features/AR90006/req-empty.json",
            "blueprint_id": "AR90006", "component_id": "AR90006",
            "material_dir": "doc/features/AR90006/pub-only-batch",
        }, env=env)
        self.assertEqual(0, rc_po, err_po)
        self.assertEqual("waiting", res_po["status"], res_po)
        self.assertEqual("source_empty", res_po["reason"], res_po)

        # 6e) 系统 Word 标 images_only：从系统 .docx 抽出图片进 material_sources，正文绝不泄漏进 materialization
        ws_sysdoc = _make_workspace(self.root / "s02-sys-docx-img", with_adapters=True)
        git_init_excluding_framework(ws_sysdoc)
        docx_with_imgs = sorted(CAR_KEY_SUPP.glob("*.docx"))[0]
        sys_docx_bytes = docx_with_imgs.read_bytes()
        sys_docx_sha = hashlib.sha256(sys_docx_bytes).hexdigest()
        sr_md_bytes = b"# SR90006 \xe6\x9d\x83\xe5\xa8\x81\xe5\xb7\xa5\xe7\xa8\x8b\xe8\xa7\x84\xe6\xa0\xbc\n\n\xe5\xb7\xa5\xe7\xa8\x8b\xe6\xad\xa3\xe6\x96\x87\xe3\x80\x82\n"
        sr_md_sha = hashlib.sha256(sr_md_bytes).hexdigest()
        (ws_sysdoc / "doc/extensions/devops/adapters/scripts/story.js").write_text(
            "const fs = require('node:fs'), path = require('node:path');\n"
            "const out = process.argv[process.argv.indexOf('--batch-dir') + 1];\n"
            f"fs.copyFileSync({json.dumps(str(docx_with_imgs))}, path.join(out, 'AR-proto.docx'));\n"
            f"fs.writeFileSync(path.join(out, 'SR-spec.md'), Buffer.from({json.dumps(sr_md_bytes.hex())}, 'hex'));\n"
            "console.log(JSON.stringify({\n"
            "  mode:'fetch', reqNo:'AR90006', parentNo:'SR90006', success:true, out,\n"
            "  items:[\n"
            f"    {{ name:'AR-proto.docx', role:'AR', ticket:'AR90006', status:'fetched', saved:'AR-proto.docx', revision:'AR-rev-9', sha256:{json.dumps(sys_docx_sha)} }},\n"
            f"    {{ name:'SR-spec.md', role:'SR', ticket:'SR90006', status:'fetched', saved:'SR-spec.md', revision:'SR-rev-2', sha256:{json.dumps(sr_md_sha)} }}\n"
            "  ]\n"
            "}));\n",
            encoding="utf-8",
        )
        sd_cli = ws_sysdoc / "doc/extensions/devops/base/skills/story/scripts/core/story-cli.mjs"
        sd_sess = "sess-sysdoc#d1"
        p_sd_in = _run(["node", str(sd_cli), "init", "AR90006", "--session-ref", sd_sess, "--json"], ws_sysdoc)
        self.assertEqual(0, p_sd_in.returncode, p_sd_in.stdout + p_sd_in.stderr)
        sd_ho = json.loads(p_sd_in.stdout)["confirmation_handoff"]
        p_sd_im = _run([
            "node", str(sd_cli), *sd_ho["next_import_args"],
            "--data", json.dumps({
                "decision": {"basis": "origin", "choice": "subset", "quote": "AR 仅取图，以 SR 为工程正文"},
                "overrides": [{"path": "system:AR:AR90006", "usage": "images_only"}],
            }, ensure_ascii=False),
        ], ws_sysdoc)
        self.assertEqual(0, p_sd_im.returncode, p_sd_im.stdout + p_sd_im.stderr)
        sd_req = ws_sysdoc / "doc/features/AR90006/sd-req.json"
        sd_req.write_text(json.dumps({
            "intake_context": {"session_ref": sd_sess, "user": {"id": "d1", "text": "AR 仅取图，以 SR 为工程正文"}}
        }), encoding="utf-8")
        rc_sd, res_sd, err_sd = _run_hook_fetch(ws_sysdoc, {
            "project_root": str(ws_sysdoc), "plugin_id": "devops", "locator": "AR90006",
            "request_ref": "doc/features/AR90006/sd-req.json",
            "blueprint_id": "AR90006", "component_id": "AR90006",
            "material_dir": "doc/features/AR90006/sysdoc-batch",
        })
        self.assertEqual(0, rc_sd, err_sd)
        self.assertEqual("success", res_sd["status"], res_sd)
        sd_mat = json.loads((ws_sysdoc / res_sd["materialization"]).read_text(encoding="utf-8"))
        sd_origins = [it["origin"]["name"] for it in sd_mat["items"]]
        self.assertEqual(["SR-spec.md"], sd_origins, f"系统 Word 标 images_only 绝不得把正文装进 materialization：{sd_origins}")
        sd_aux = res_sd.get("material_sources") or []
        self.assertTrue(any("aux-images/system/AR-proto.docx/" in p for p in sd_aux), f"系统 Word 图片应抽出进 aux-images：{sd_aux}")
        saved_bytes = formal_mat.read_bytes()

        bad_scope = [{"item_id": "INVALID ID WITH SPACES!", "kind": "requirement", "source": "doc/features/AR90006/AR/story-src/upstream.md",
                      "authority": {"owner": "产品", "formality": "unspecified"}}]
        p_sc_bad = _run(["node", str(cli), "import", "--feature", "AR90006", "--component", "wallet-transit", "--scope", json.dumps(bad_scope, ensure_ascii=False), "--json"], ws, env=env)
        self.assertNotEqual(0, p_sc_bad.returncode, "非法 scope 必须被公开 CLI 校验拒绝")
        self.assertIn("原生来源检查未通过", p_sc_bad.stdout + p_sc_bad.stderr)
        self.assertEqual(saved_bytes, formal_mat.read_bytes(), "校验失败必须保留原正式清单字节不变")
        leftover_temps = list(formal_mat.parent.glob(".*candidate*"))
        self.assertEqual([], leftover_temps, f"失败后不得遗留临时候选文件：{leftover_temps}")

    def test_s13_local_ticket_direct_originals_alias_normalization_and_review_relpaths(self) -> None:
        """S13：无 inbox 本地单起手识别、local: 单目录别名归一（禁联网与绕门）、DIRECT 合选与防合稿回灌、回稿完整相对路径保护。"""
        ws = _make_workspace(self.root / "s13-direct-alias", with_adapters=True)
        sys_dir = self.root / "s13-req-sys"
        shutil.copytree(REQ_SYS_SRC, sys_dir)
        git_init_excluding_framework(ws)
        cli = ws / "doc/extensions/devops/base/skills/story/scripts/core/story-cli.mjs"

        # 包装 story.js 记录真实远端请求次数
        count_file = self.root / "s13-fetch-count.txt"
        count_file.write_text("0", encoding="utf-8")
        story_js = ws / "doc/extensions/devops/adapters/scripts/story.js"
        real_js = story_js.with_name("story-real.js")
        story_js.rename(real_js)
        story_js.write_text(
            "const fs = require('node:fs');\n"
            "const { spawnSync } = require('node:child_process');\n"
            "const path = require('node:path');\n"
            f"const cf = {json.dumps(str(count_file))};\n"
            "if (process.argv[2] === 'fetch') fs.writeFileSync(cf, String(Number(fs.readFileSync(cf, 'utf8')) + 1));\n"
            "const r = spawnSync(process.execPath, [path.join(__dirname, 'story-real.js'), ...process.argv.slice(2)], { stdio: 'inherit' });\n"
            "process.exit(r.status ?? 1);\n",
            encoding="utf-8",
        )
        env = {"STORY_REQUIREMENT_SYSTEM_DIR": str(sys_dir)}

        # 1) 仅有 AR/detail.json + SR/design.md 且无 inbox/ 与 materials.json 的本地单：
        #    fetch-source 必须识别为 local_ticket 并返回 source_selection_required（而非 invalid_locator），零建 inbox/
        fid = "ISSUE-206"
        f_root = ws / "doc/features" / fid
        (f_root / "AR").mkdir(parents=True)
        (f_root / "SR").mkdir(parents=True)
        (f_root / "AR/detail.json").write_text(json.dumps({"id": fid, "title": "车钥匙分享"}), encoding="utf-8")
        direct_body = "# 车钥匙本地技术原件\n\n蓝牙配对超时固定 30 秒。\n"
        (f_root / "SR/design.md").write_text(direct_body, encoding="utf-8")

        sess = "sess-s13#u1"
        req_file = f_root / "req-s13.json"
        req_file.write_text(json.dumps({
            "intake_context": {"session_ref": sess, "user": {"id": "u1", "text": "开发 ISSUE-206"}}
        }), encoding="utf-8")

        rc0, res0, err0 = _run_hook_fetch(ws, {
            "project_root": str(ws), "plugin_id": "devops", "locator": fid,
            "request_ref": f"doc/features/{fid}/req-s13.json",
            "blueprint_id": fid, "component_id": fid,
            "material_dir": f"doc/features/{fid}/batch-0",
        }, env=env)
        self.assertEqual(0, rc0, err0)
        self.assertEqual("waiting", res0.get("status"), res0)
        self.assertEqual("source_selection_required", res0.get("reason"), res0)
        self.assertFalse((f_root / "inbox").exists(), "盘点与等待期不得预建 inbox 目录")

        # 偶然空目录（无 detail.json、无 DIRECT、无 inbox、无 materials.json）仍返回 invalid_locator
        (ws / "doc/features/EMPTY-TRACE").mkdir(parents=True)
        rc_empty, res_empty, _ = _run_hook_fetch(ws, {
            "project_root": str(ws), "plugin_id": "devops", "locator": "EMPTY-TRACE",
            "blueprint_id": "EMPTY-TRACE", "component_id": "EMPTY-TRACE",
            "material_dir": "doc/features/EMPTY-TRACE/batch-0",
        }, env=env)
        self.assertEqual(0, rc_empty)
        self.assertEqual("invalid_locator", res_empty.get("reason"), res_empty)

        # 只读 status 盘点可见 direct_items 且不建 inbox/
        p_st0 = _run(["node", str(cli), "status", "--feature", fid, "--session-ref", sess, "--json"], ws, env=env)
        self.assertEqual(0, p_st0.returncode, p_st0.stdout + p_st0.stderr)
        st0 = json.loads(p_st0.stdout)
        self.assertFalse(st0["inventory"]["exists"])
        self.assertFalse((f_root / "inbox").exists())
        direct_paths = [d["path"] for d in st0["inventory"].get("direct_items", [])]
        self.assertEqual(["SR/design.md"], direct_paths, st0["inventory"])

        # 确认导入（仍无 inbox/）-> selected_items 含 direct:SR/design.md 且不拼 inbox/ -> fetch-source 交付 direct/SR/design.md
        p_imp0 = _run([
            "node", str(cli), "import", "--feature", fid, "--session-ref", sess,
            "--data", json.dumps({"decision": {"basis": "reply", "choice": "no_supplement", "quote": "现有材料就是全部"}}, ensure_ascii=False),
            "--json",
        ], ws, env=env)
        self.assertEqual(0, p_imp0.returncode, p_imp0.stdout + p_imp0.stderr)
        imp0 = json.loads(p_imp0.stdout)
        sel0 = imp0["source_selection"]["selected_items"]
        d_ent = next((it for it in sel0 if it.get("kind") == "direct"), None)
        self.assertIsNotNone(d_ent, sel0)
        self.assertEqual("SR/design.md", d_ent["path"])
        self.assertEqual(f"doc/features/{fid}/SR/design.md", d_ent["original_path"])
        self.assertNotIn("inbox/", d_ent["original_path"])

        rc1, res1, err1 = _run_hook_fetch(ws, {
            "project_root": str(ws), "plugin_id": "devops", "locator": fid,
            "request_ref": f"doc/features/{fid}/req-s13.json",
            "blueprint_id": fid, "component_id": fid,
            "material_dir": f"doc/features/{fid}/batch-1",
        }, env=env)
        self.assertEqual(0, rc1, err1)
        self.assertEqual("success", res1.get("status"), res1)
        mat1 = json.loads((ws / res1["materialization"]).read_text(encoding="utf-8"))
        self.assertEqual(["direct/SR/design.md"], [it["origin"]["name"] for it in mat1["items"]])
        self.assertIn("蓝牙配对超时固定 30 秒", (ws / mat1["items"][0]["source_ref"]).read_text(encoding="utf-8"))

        # 2) local: 单目录别名归一：
        # 2a) 未确认的本地单通过 local:doc/features/ALIAS-1/inbox 别名不得绕过确认门，也不得扫入 inbox/review/
        alias_root = ws / "doc/features/ALIAS-1"
        (alias_root / "inbox/review").mkdir(parents=True)
        (alias_root / "inbox/spec.md").write_text("# 别名本地单\n\n正文内容。\n", encoding="utf-8")
        (alias_root / "inbox/review/fb.md").write_text("# 外部回流\n\n绝不能当需求正文。\n", encoding="utf-8")
        alias_sess = "sess-alias#a1"
        (alias_root / "req-alias.json").write_text(json.dumps({
            "intake_context": {"session_ref": alias_sess, "user": {"id": "a1", "text": "开发 ALIAS-1"}}
        }), encoding="utf-8")
        rc_al0, res_al0, _ = _run_hook_fetch(ws, {
            "project_root": str(ws), "plugin_id": "devops", "locator": "local:doc/features/ALIAS-1/inbox",
            "request_ref": "doc/features/ALIAS-1/req-alias.json",
            "blueprint_id": "ALIAS-1", "component_id": "ALIAS-1",
            "material_dir": "doc/features/ALIAS-1/b0",
        }, env=env)
        self.assertEqual(0, rc_al0)
        self.assertEqual("source_selection_required", res_al0.get("reason"), res_al0)

        # 确认 ALIAS-1 后，外层仍传原生 locator="local:doc/features/ALIAS-1/inbox" 必须能正常匹配 sel.locator="ALIAS-1" 并排除 inbox/review/
        (alias_root / "inbox/.classify.json").write_text(json.dumps({"spec.md": "RR"}), encoding="utf-8")
        p_al_imp = _run([
            "node", str(cli), "import", "--feature", "ALIAS-1", "--session-ref", alias_sess,
            "--data", json.dumps({"decision": {"basis": "reply", "choice": "added", "quote": "已放入 inbox"}}, ensure_ascii=False),
            "--json",
        ], ws, env=env)
        self.assertEqual(0, p_al_imp.returncode, p_al_imp.stdout + p_al_imp.stderr)
        rc_al1, res_al1, err_al1 = _run_hook_fetch(ws, {
            "project_root": str(ws), "plugin_id": "devops", "locator": "local:doc/features/ALIAS-1/inbox",
            "request_ref": "doc/features/ALIAS-1/req-alias.json",
            "blueprint_id": "ALIAS-1", "component_id": "ALIAS-1",
            "material_dir": "doc/features/ALIAS-1/b1",
        }, env=env)
        self.assertEqual(0, rc_al1, err_al1)
        self.assertEqual("success", res_al1.get("status"), res_al1)
        al_mat = json.loads((ws / res_al1["materialization"]).read_text(encoding="utf-8"))
        al_origins = [it["origin"]["name"] for it in al_mat["items"]]
        self.assertEqual(["local-supplements/spec.md"], al_origins)

        # 2b) 显式 local: 目录名像 AR（含 doc/features/AR90006/inbox 与根外 local:AR90006）绝不联网
        (ws / "doc/features/AR90006/inbox").mkdir(parents=True, exist_ok=True)
        (ws / "doc/features/AR90006/inbox/note.md").write_text("# 本地笔记\n\n正文。\n", encoding="utf-8")
        rc_ar_al, res_ar_al, _ = _run_hook_fetch(ws, {
            "project_root": str(ws), "plugin_id": "devops", "locator": "local:doc/features/AR90006/inbox",
            "blueprint_id": "AR90006", "component_id": "AR90006",
            "material_dir": "doc/features/AR90006/b-alias",
        }, env=env)
        self.assertEqual(0, rc_ar_al)
        self.assertEqual("source_selection_required", res_ar_al.get("reason"), res_ar_al)
        self.assertEqual("0", count_file.read_text(encoding="utf-8"), "local: 单目录别名绝不触发远端拉取")

        # 2c) 显式普通参考目录（含目录名像 AR 的单目录外路径）仍直通且零联网
        (ws / "docs/ref-spec").mkdir(parents=True)
        (ws / "docs/ref-spec/guide.md").write_text("# 参考规范\n\n可直读参考。\n", encoding="utf-8")
        (ws / "AR99999").mkdir(parents=True)
        (ws / "AR99999/local-only.md").write_text("# 根外同名 AR 目录\n\n仅本地。\n", encoding="utf-8")
        for ref_loc, b_dir in (("local:docs/ref-spec", "ref-b1"), ("local:AR99999", "ref-b2")):
            rc_ref, res_ref, err_ref = _run_hook_fetch(ws, {
                "project_root": str(ws), "plugin_id": "devops", "locator": ref_loc,
                "blueprint_id": "REF-1", "component_id": "REF-1", "material_dir": b_dir,
            }, env=env)
            self.assertEqual(0, rc_ref, err_ref)
            self.assertEqual("success", res_ref.get("status"), (ref_loc, res_ref))
        self.assertEqual("0", count_file.read_text(encoding="utf-8"), "显式 local: 目录即使像 AR 也绝不联网")

        # 3) 既有 DIRECT 原稿 + 两份新补件同批入选、明确排除 direct:SR/design.md、GEN_MARK 合稿与派生阅读件不回灌、选后篡改原稿触发失配
        inbox = f_root / "inbox"
        inbox.mkdir(parents=True, exist_ok=True)
        (inbox / "sup-a.md").write_text("# 补件 A\n\n补充条款 A。\n", encoding="utf-8")
        (inbox / "sup-b.md").write_text("# 补件 B\n\n补充条款 B。\n", encoding="utf-8")
        (inbox / ".classify.json").write_text(json.dumps({"sup-a.md": "RR", "sup-b.md": "AR"}), encoding="utf-8")
        p_imp_all = _run([
            "node", str(cli), "import", "--feature", fid, "--session-ref", sess,
            "--data", json.dumps({"decision": {"basis": "reply", "choice": "added", "quote": "两份补件已放入"}}, ensure_ascii=False),
            "--json",
        ], ws, env=env)
        self.assertEqual(0, p_imp_all.returncode, p_imp_all.stdout + p_imp_all.stderr)
        rc2, res2, err2 = _run_hook_fetch(ws, {
            "project_root": str(ws), "plugin_id": "devops", "locator": fid,
            "request_ref": f"doc/features/{fid}/req-s13.json",
            "blueprint_id": fid, "component_id": fid,
            "material_dir": f"doc/features/{fid}/batch-2",
        }, env=env)
        self.assertEqual(0, rc2, err2)
        self.assertEqual("success", res2.get("status"), res2)
        mat2 = json.loads((ws / res2["materialization"]).read_text(encoding="utf-8"))
        origins2 = {it["origin"]["name"] for it in mat2["items"]}
        self.assertEqual({"direct/SR/design.md", "local-supplements/sup-a.md", "local-supplements/sup-b.md"}, origins2)

        # 生成的 RR/prd.md 含 GEN_MARK，不得在二次盘点/导入时被认领为 direct:RR/prd.md，拷进 inbox 也必须拦截
        self.assertTrue((f_root / "RR/prd.md").is_file())
        st_after = json.loads(_run(["node", str(cli), "status", "--feature", fid, "--json"], ws, env=env).stdout)
        self.assertEqual(["SR/design.md"], [d["path"] for d in st_after["inventory"].get("direct_items", [])],
                         "含 GEN_MARK 的聚合稿 RR/prd.md 不得进入 direct_items")
        (inbox / "copied-gen.md").write_bytes((f_root / "RR/prd.md").read_bytes())
        (inbox / ".classify.json").write_text(json.dumps({"sup-a.md": "RR", "sup-b.md": "AR", "copied-gen.md": "RR"}), encoding="utf-8")
        p_gen_refeed = _run(["node", str(cli), "import", "--feature", fid, "--session-ref", sess, "--json"], ws, env=env)
        self.assertNotEqual(0, p_gen_refeed.returncode, "插件生成聚合稿拷入 inbox 必须拦截禁止回灌")
        (inbox / "copied-gen.md").unlink()

        # 已登记 .docx 转换阅读派生稿拷入 inbox 同样拦截禁止二次认领回灌
        sample_docx = sorted(CAR_KEY_SUPP.glob("*.docx"))[0]
        shutil.copy2(sample_docx, inbox / "doc-src.docx")
        (inbox / ".classify.json").write_text(json.dumps({"sup-a.md": "RR", "sup-b.md": "AR", "doc-src.docx": "AR"}), encoding="utf-8")
        p_docx_imp = _run([
            "node", str(cli), "import", "--feature", fid, "--session-ref", sess,
            "--data", json.dumps({"decision": {"basis": "reply", "choice": "added", "quote": "已放入 Word"}}, ensure_ascii=False),
            "--json",
        ], ws, env=env)
        self.assertEqual(0, p_docx_imp.returncode, p_docx_imp.stdout + p_docx_imp.stderr)
        mat_now = json.loads((f_root / "AR/story-src/materials.json").read_text(encoding="utf-8"))
        docx_reading_rel = next(it["reading"]["path"] for it in mat_now["items"] if it["id"] == "local:doc-src.docx")
        (inbox / "derived-copy.md").write_bytes((f_root / docx_reading_rel).read_bytes())
        (inbox / ".classify.json").write_text(json.dumps({"sup-a.md": "RR", "sup-b.md": "AR", "doc-src.docx": "AR", "derived-copy.md": "AR"}), encoding="utf-8")
        p_drv_refeed = _run(["node", str(cli), "import", "--feature", fid, "--session-ref", sess, "--json"], ws, env=env)
        self.assertNotEqual(0, p_drv_refeed.returncode, "已登记阅读派生稿拷入 inbox 必须拦截禁止回灌")
        (inbox / "derived-copy.md").unlink()
        (inbox / "doc-src.docx").unlink()

        # 同名 direct 与 local（SR/design.md 与 inbox/SR/design.md）裸名排除报歧义要求显式前缀
        (inbox / "SR").mkdir(parents=True, exist_ok=True)
        (inbox / "SR/design.md").write_text("# 收件箱同名设计\n\n本地补件。\n", encoding="utf-8")
        (inbox / ".classify.json").write_text(json.dumps({"sup-a.md": "RR", "sup-b.md": "AR", "SR/design.md": "SR"}), encoding="utf-8")
        p_bare_amb = _run([
            "node", str(cli), "import", "--feature", fid, "--session-ref", sess,
            "--data", json.dumps({"decision": {"basis": "reply", "choice": "subset", "quote": "排除 SR/design.md"}, "excluded": ["SR/design.md"]}, ensure_ascii=False), "--json",
        ], ws, env=env)
        self.assertNotEqual(0, p_bare_amb.returncode, f"direct 与 local 同名裸键必须报错要求显式前缀：{p_bare_amb.stdout}")
        self.assertIn("direct:SR/design.md", p_bare_amb.stdout)
        self.assertIn("local:SR/design.md", p_bare_amb.stdout)
        (inbox / "SR/design.md").unlink()
        (inbox / ".classify.json").write_text(json.dumps({"sup-a.md": "RR", "sup-b.md": "AR"}), encoding="utf-8")

        # 明确排除 direct:SR/design.md -> 不进入 materialization
        p_ex_dir = _run([
            "node", str(cli), "import", "--feature", fid, "--session-ref", sess,
            "--data", json.dumps({
                "decision": {"basis": "reply", "choice": "subset", "quote": "排除直放旧稿"},
                "excluded": [{"path": "direct:SR/design.md", "reason": "本轮排除旧直放稿"}],
            }, ensure_ascii=False),
            "--json",
        ], ws, env=env)
        self.assertEqual(0, p_ex_dir.returncode, p_ex_dir.stdout + p_ex_dir.stderr)
        rc3, res3, err3 = _run_hook_fetch(ws, {
            "project_root": str(ws), "plugin_id": "devops", "locator": fid,
            "request_ref": f"doc/features/{fid}/req-s13.json",
            "blueprint_id": fid, "component_id": fid,
            "material_dir": f"doc/features/{fid}/batch-3",
        }, env=env)
        self.assertEqual(0, rc3, err3)
        self.assertEqual("success", res3.get("status"), res3)
        mat3 = json.loads((ws / res3["materialization"]).read_text(encoding="utf-8"))
        self.assertEqual({"local-supplements/sup-a.md", "local-supplements/sup-b.md"}, {it["origin"]["name"] for it in mat3["items"]})

        # 重新入选 direct:SR/design.md 后篡改原稿 -> 触发 source_changed_after_confirmation
        p_reinc = _run([
            "node", str(cli), "import", "--feature", fid, "--session-ref", sess,
            "--data", json.dumps({"decision": {"basis": "reply", "choice": "no_supplement", "quote": "保留全部现有材料"}}, ensure_ascii=False),
            "--json",
        ], ws, env=env)
        self.assertEqual(0, p_reinc.returncode, p_reinc.stdout + p_reinc.stderr)
        (f_root / "SR/design.md").write_text(direct_body + "\n擅自修改。\n", encoding="utf-8")
        rc4, res4, err4 = _run_hook_fetch(ws, {
            "project_root": str(ws), "plugin_id": "devops", "locator": fid,
            "request_ref": f"doc/features/{fid}/req-s13.json",
            "blueprint_id": fid, "component_id": fid,
            "material_dir": f"doc/features/{fid}/batch-4",
        }, env=env)
        self.assertEqual(0, rc4, err4)
        self.assertEqual("waiting", res4.get("status"), res4)
        self.assertEqual("source_changed_after_confirmation", res4.get("reason"), res4)

        # 4) 不同子目录同名 review 回稿同时保留完整相对路径，字节冲突写入 missing_materials 告警
        rv_fid = "AR90006"
        rv_root = ws / "doc/features" / rv_fid
        rv_sess = "sess-rv#r1"
        p_rv_init = _run(["node", str(cli), "init", rv_fid, "--session-ref", rv_sess, "--json"], ws, env=env)
        self.assertEqual(0, p_rv_init.returncode, p_rv_init.stdout + p_rv_init.stderr)
        rv_rec_rel = json.loads(p_rv_init.stdout)["batch_receipt_path"]
        rv_rec_abs = ws / rv_rec_rel
        rv_rec = json.loads(rv_rec_abs.read_text(encoding="utf-8"))
        rv_dir_a = rv_root / "inbox/review/team-a"
        rv_dir_b = rv_root / "inbox/review/team-b"
        rv_dir_a.mkdir(parents=True, exist_ok=True)
        rv_dir_b.mkdir(parents=True, exist_ok=True)
        rv_a_bytes = "# A 组评审\n\n建议补充熔断。\n".encode("utf-8")
        rv_b_bytes = "# B 组评审\n\n建议保留手工降级。\n".encode("utf-8")
        rv_dup_bytes = "# 冲突回稿\n\n与 A 组同路径异字节。\n".encode("utf-8")
        (rv_dir_a / "comment.md").write_bytes(rv_a_bytes)
        (rv_dir_b / "comment.md").write_bytes(rv_b_bytes)
        (rv_dir_b / "dup-conflict.md").write_bytes(rv_dup_bytes)
        rv_rec["reviews"] = [
            {"origin": "team-a/comment.md", "path": f"doc/features/{rv_fid}/inbox/review/team-a/comment.md",
             "sha256": hashlib.sha256(rv_a_bytes).hexdigest(), "review": True, "status": "fetched"},
            {"origin": "team-b/comment.md", "path": f"doc/features/{rv_fid}/inbox/review/team-b/comment.md",
             "sha256": hashlib.sha256(rv_b_bytes).hexdigest(), "review": True, "status": "fetched"},
            {"origin": "team-a/comment.md", "path": f"doc/features/{rv_fid}/inbox/review/team-b/dup-conflict.md",
             "sha256": hashlib.sha256(rv_dup_bytes).hexdigest(), "review": True, "status": "fetched"},
        ]
        rv_rec_abs.write_text(json.dumps(rv_rec, ensure_ascii=False, indent=2), encoding="utf-8")
        # 清掉先前放的 inbox/note.md 避免未分类阻断
        if (rv_root / "inbox/note.md").exists():
            (rv_root / "inbox/note.md").unlink()
        p_rv_imp = _run([
            "node", str(cli), "import", "--feature", rv_fid, "--session-ref", rv_sess, "--receipt", rv_rec_rel,
            "--data", json.dumps({"decision": {"basis": "reply", "choice": "no_supplement", "quote": "用现有回执"}}, ensure_ascii=False),
            "--json",
        ], ws, env=env)
        self.assertEqual(0, p_rv_imp.returncode, p_rv_imp.stdout + p_rv_imp.stderr)
        (rv_root / "req-rv.json").write_text(json.dumps({
            "intake_context": {"session_ref": rv_sess, "user": {"id": "r1", "text": "开发 AR90006"}}
        }), encoding="utf-8")
        rc_rv, res_rv, err_rv = _run_hook_fetch(ws, {
            "project_root": str(ws), "plugin_id": "devops", "locator": rv_fid,
            "request_ref": f"doc/features/{rv_fid}/req-rv.json",
            "blueprint_id": rv_fid, "component_id": rv_fid,
            "material_dir": f"doc/features/{rv_fid}/batch-rv",
        }, env=env)
        self.assertEqual(0, rc_rv, err_rv)
        self.assertEqual("success", res_rv.get("status"), res_rv)
        rv_batch = ws / f"doc/features/{rv_fid}/batch-rv"
        self.assertEqual(rv_a_bytes, (rv_batch / "reviews/team-a/comment.md").read_bytes())
        self.assertEqual(rv_b_bytes, (rv_batch / "reviews/team-b/comment.md").read_bytes())
        self.assertTrue(any("team-a/comment.md" in str(m.get("kind", "")) or "team-a/comment.md" in str(m.get("reason", ""))
                            for m in res_rv.get("missing_materials") or []), res_rv)

    def test_s21_origin_self_sign_rejection_inventory_mutex_and_dual_paths(self) -> None:
        """S21：原错自签拦截（无/有 request-file 双写口）、非 AR 零写盘盘点、先空后添与选 2 仍处理待导入件、--retire/--scope 互斥零副作用与入口解耦。"""
        ws = _make_workspace(self.root / "s21-gates", with_adapters=True)
        git_init_excluding_framework(ws)
        cli = ws / "doc/extensions/devops/base/skills/story/scripts/core/story-cli.mjs"

        # 1) BUG-04：SKILL.md 与 story-update-entry.md 清退宿主内部脚本路径 goal-mode-entry.ts，保留公开入口与 --design-intent 样例
        skill_md = (ws / "doc/extensions/devops/base/skills/story/SKILL.md").read_text(encoding="utf-8")
        entry_md = (ws / "doc/extensions/devops/base/hooks/shared/story-update-entry.md").read_text(encoding="utf-8")
        self.assertNotIn("goal-mode-entry.ts", skill_md)
        self.assertNotIn("goal-mode-entry.ts", entry_md)
        self.assertIn("framework/docs/operations/project-entry.md", skill_md)
        self.assertIn("framework/skills/project/goal-mode/SKILL.md", skill_md)
        self.assertIn('--design-intent \'{"user_id":"<起始消息ID>","source":{"locator":"<单号>"},"publication":"unspecified"}\'', skill_md)

        # 2) 非 AR 本地单无 inbox 盘点：严格零写盘（不建 inbox、不写 materials.json 或侧车状态文件）
        fid = "ISSUE-206"
        f_root = ws / "doc/features" / fid
        (f_root / "SR").mkdir(parents=True)
        design_body = "# 车钥匙本地原稿\n\n蓝牙钥匙默认共享有效期 24 小时。\n"
        (f_root / "SR/design.md").write_text(design_body, encoding="utf-8")
        sess = "sess-s21#u1"

        snap_before = {p.relative_to(f_root).as_posix(): p.read_bytes() for p in f_root.rglob("*") if p.is_file()}
        p_inv = _run([
            "node", str(cli), "import", "--feature", fid, "--session-ref", sess,
            "--data", json.dumps({"operation": "inventory"}), "--json",
        ], ws)
        self.assertEqual(0, p_inv.returncode, p_inv.stdout + p_inv.stderr)
        self.assertEqual(snap_before, {p.relative_to(f_root).as_posix(): p.read_bytes() for p in f_root.rglob("*") if p.is_file()})
        self.assertFalse((f_root / "inbox").exists())
        self.assertFalse((f_root / "AR/story-src/materials.json").exists())

        # 3) 035800 原错对偶反例（路径 A：只传 --session-ref、不传 --request-file）
        #    把发起开发原句 "请开发 ISSUE-206 数字车钥匙分享需求。" 填成 origin/use_current 必须被拒绝且零副作用，报错不提示怎样截字过关
        for bad_quote, bad_loc in (
            ("请开发 ISSUE-206 数字车钥匙分享需求。", None),
            ("开发 ISSUE-206", f"local:doc/features/{fid}"),
            ("车", None),
            ("需求", None),
            ("206", None),
            ("ISSUE", None),
        ):
            payload = {"decision": {"basis": "origin", "choice": "use_current", "quote": bad_quote}}
            if bad_loc:
                payload["locator"] = bad_loc
            p_bad = _run([
                "node", str(cli), "import", "--feature", fid, "--session-ref", sess,
                "--data", json.dumps(payload, ensure_ascii=False), "--json",
            ], ws)
            self.assertNotEqual(0, p_bad.returncode, f"裸单号原句不得通过 origin/use_current：{p_bad.stdout}")
            bad_err = json.loads(p_bad.stdout)["error"]["observed"]
            self.assertIn('operation:"inventory"', bad_err)
            self.assertNotIn("去掉单号", bad_err)
            self.assertNotIn("截", bad_err)
            self.assertFalse((f_root / "AR/story-src/materials.json").exists(), "被拒后不得落盘 materials.json")

        # 短数字单号边界不误伤子串：单号 206，引文 "仅用现有 2060 字设计" 放行
        short_root = ws / "doc/features/206"
        (short_root / "SR").mkdir(parents=True)
        (short_root / "SR/design.md").write_text("# 短号单\n内容。\n", encoding="utf-8")
        p_short_ok = _run([
            "node", str(cli), "import", "--feature", "206", "--session-ref", "sess-short#s1",
            "--data", json.dumps({"decision": {"basis": "origin", "choice": "use_current", "quote": "仅用现有 2060 字设计"}}, ensure_ascii=False),
            "--json",
        ], ws)
        self.assertEqual(0, p_short_ok.returncode, p_short_ok.stdout + p_short_ok.stderr)

        # 4) 路径 B：真实 Maison prepareDesignRequestWithSource 生成的 --request-file（intake_context.user.text 为真实起始消息）
        host_home = self.root / "s21-host"
        session_file = host_home / "projects/s21-session.jsonl"
        session_file.parent.mkdir(parents=True, exist_ok=True)
        bare_origin = "请开发 ISSUE-206 数字车钥匙分享需求。"
        origin_all_text = "请开发 ISSUE-206 数字车钥匙分享需求，现有材料就是全部。"
        origin_sub_text = "请开发 ISSUE-206，仅使用 SR/design.md"
        session_file.write_text(
            "\n".join(json.dumps({
                "type": "user", "uuid": uid, "sessionId": "s21-session", "cwd": str(ws),
                "timestamp": f"2026-12-24T01:0{idx}:00Z",
                "message": {"role": "user", "content": txt},
            }, ensure_ascii=False) for idx, (uid, txt) in enumerate((
                ("u1", bare_origin),
                ("u2", origin_all_text),
                ("u3", origin_sub_text),
            ))) + "\n",
            encoding="utf-8",
        )
        host_env = {"CLAUDE_CONFIG_DIR": str(host_home)}

        def _prep_real_req(uid: str, bp_id: str) -> tuple[str, dict]:
            p_prep = _run([
                "node", "-r", "ts-node/register/transpile-only", "-e",
                "const path = require('node:path');"
                "const [projectRoot, bpId, sessionRef, userId] = process.argv.slice(1);"
                "const api = require('./scripts/utils/automatic-request');"
                "api.prepareDesignRequestWithSource({"
                "  projectRoot, frameworkRoot: path.join(projectRoot, 'framework'),"
                "  blueprintId: bpId, sessionRef,"
                "  designIntent: { user_id: userId, source: { locator: bpId }, publication: 'unspecified' },"
                "}).then(res => console.log(JSON.stringify({"
                "  requestFile: path.relative(projectRoot, res.requestFile).split(path.sep).join('/'),"
                "  waitingReason: res.externalSource?.waiting?.reason ?? null,"
                "  unlockCondition: res.externalSource?.waiting?.unlock_condition ?? null,"
                "})));",
                str(ws), bp_id, f"{session_file}#{uid}", uid,
            ], ws / "framework/harness", env=host_env)
            self.assertEqual(0, p_prep.returncode, p_prep.stdout + p_prep.stderr)
            info = json.loads(p_prep.stdout)
            return info["requestFile"], info

        req_rel, prep_info = _prep_real_req("u1", fid)
        self.assertEqual("source_selection_required", prep_info["waitingReason"], prep_info)
        self.assertIn('operation:"inventory"', prep_info["unlockCondition"] or "", prep_info)
        real_sess = f"{session_file}#u1"

        # 4a) 错轮引用（--session-ref 与原请求不一致）-> session_ref_mismatch 零写入
        p_mismatch = _run([
            "node", str(cli), "import", "--feature", fid, "--request-file", req_rel, "--session-ref", "other-sess#x9",
            "--data", json.dumps({"decision": {"basis": "reply", "choice": "no_supplement", "quote": "2"}}, ensure_ascii=False),
            "--json",
        ], ws, env=host_env)
        self.assertNotEqual(0, p_mismatch.returncode)
        self.assertEqual("session_ref_mismatch", json.loads(p_mismatch.stdout)["error"]["rule"], p_mismatch.stdout)

        # 4b) 有原请求时：捏造不在原话中的 origin/use_current、极短单字/两字或单号子串截字、无出处 origin/subset、整句复用原话的 reply 全部拒绝
        for bad_data in (
            {"decision": {"basis": "origin", "choice": "use_current", "quote": "现有材料就是全部"}},
            {"decision": {"basis": "origin", "choice": "use_current", "quote": "车"}},
            {"decision": {"basis": "origin", "choice": "use_current", "quote": "需求"}},
            {"decision": {"basis": "origin", "choice": "use_current", "quote": "206"}},
            {"decision": {"basis": "origin", "choice": "use_current", "quote": "ISSUE"}},
            {"decision": {"basis": "origin", "choice": "subset", "quote": "数字车钥匙分享需求"}, "items": ["direct:SR/design.md"]},
            {"decision": {"basis": "origin", "choice": "subset", "quote": bare_origin}},
            {"decision": {"basis": "reply", "choice": "no_supplement", "quote": "请开发 ISSUE-206 数字车钥匙分享需求"}},
        ):
            p_r = _run([
                "node", str(cli), "import", "--feature", fid, "--request-file", req_rel,
                "--data", json.dumps(bad_data, ensure_ascii=False), "--json",
            ], ws, env=host_env)
            self.assertNotEqual(0, p_r.returncode, f"有原请求时应拒绝代选 {bad_data}：{p_r.stdout}")

        # 4c) 双写口拦截：即使外部手工在 materials.json 塞入不合规 origin/use_current 或整句复用的 reply，fetch-source 同样拒收返回 source_selection_required
        mat_path = f_root / "AR/story-src/materials.json"
        mat_path.parent.mkdir(parents=True, exist_ok=True)
        for bad_sel_dec in (
            {"basis": "origin", "choice": "use_current", "quote": bare_origin},
            {"basis": "reply", "choice": "no_supplement", "quote": bare_origin},
        ):
            mat_path.write_text(json.dumps({
                "schema": 1, "feature": fid, "items": [], "drafts": {},
                "notes": {"source_selection": {
                    "locator": fid, "session_ref": real_sess, "user_id": "u1",
                    "decision": bad_sel_dec,
                    "selected_items": [{"path": "SR/design.md", "kind": "direct", "id": "direct:SR/design.md", "usage": "engineering"}],
                    "excluded": [],
                }},
            }, ensure_ascii=False), encoding="utf-8")
            rc_fs, res_fs, err_fs = _run_hook_fetch(ws, {
                "project_root": str(ws), "plugin_id": "devops", "locator": fid,
                "request_ref": req_rel, "blueprint_id": fid, "component_id": fid,
                "material_dir": f"doc/features/{fid}/b-bad",
            }, env=host_env)
            self.assertEqual(0, rc_fs, err_fs)
            self.assertEqual("waiting", res_fs.get("status"), (bad_sel_dec, res_fs))
            self.assertEqual("source_selection_required", res_fs.get("reason"), (bad_sel_dec, res_fs))
        mat_path.unlink()

        # 4d) 合法短答 "2"（恰在单号 ISSUE-206 内含数字 2）不被误伤；且先空箱盘点后，用户选 2 但箱内已有待导入件时仍正常导入
        inbox = f_root / "inbox"
        inbox.mkdir(parents=True)
        (inbox / "extra-rule.md").write_text("# 待导入补充\n\n离线解锁最多 3 次。\n", encoding="utf-8")
        (inbox / ".classify.json").write_text(json.dumps({"extra-rule.md": "RR"}), encoding="utf-8")
        p_opt2 = _run([
            "node", str(cli), "import", "--feature", fid, "--request-file", req_rel,
            "--data", json.dumps({"decision": {"basis": "reply", "choice": "no_supplement", "quote": "2"}}, ensure_ascii=False),
            "--json",
        ], ws, env=host_env)
        self.assertEqual(0, p_opt2.returncode, p_opt2.stdout + p_opt2.stderr)
        opt2_doc = json.loads(p_opt2.stdout)
        self.assertIn("extra-rule.md", opt2_doc["imported"], "选 2 不补仍必须导入已有待处理件")
        self.assertTrue(opt2_doc["selection_verification"]["origin_text_checked"])
        rc_ok, res_ok, err_ok = _run_hook_fetch(ws, {
            "project_root": str(ws), "plugin_id": "devops", "locator": fid,
            "request_ref": req_rel, "blueprint_id": fid, "component_id": fid,
            "material_dir": f"doc/features/{fid}/b-opt2",
        }, env=host_env)
        self.assertEqual(0, rc_ok, err_ok)
        self.assertEqual("success", res_ok.get("status"), res_ok)
        mat_ok = json.loads((ws / res_ok["materialization"]).read_text(encoding="utf-8"))
        self.assertEqual({"direct/SR/design.md", "local-supplements/extra-rule.md"}, {it["origin"]["name"] for it in mat_ok["items"]})

        # 4e) 首句明示全部（origin/use_current）与首句明示子集（origin/subset）合法放行，夹带未提及件拒绝
        req_all_rel, _ = _prep_real_req("u2", fid)
        p_orig_all = _run([
            "node", str(cli), "import", "--feature", fid, "--request-file", req_all_rel,
            "--data", json.dumps({"decision": {"basis": "origin", "choice": "use_current", "quote": "现有材料就是全部"}}, ensure_ascii=False),
            "--json",
        ], ws, env=host_env)
        self.assertEqual(0, p_orig_all.returncode, p_orig_all.stdout + p_orig_all.stderr)

        req_sub_rel, _ = _prep_real_req("u3", fid)
        p_sub_ok = _run([
            "node", str(cli), "import", "--feature", fid, "--request-file", req_sub_rel,
            "--data", json.dumps({"decision": {"basis": "origin", "choice": "subset", "quote": "仅使用 SR/design.md"}, "items": ["direct:SR/design.md"]}, ensure_ascii=False),
            "--json",
        ], ws, env=host_env)
        self.assertEqual(0, p_sub_ok.returncode, p_sub_ok.stdout + p_sub_ok.stderr)
        p_sub_sneak = _run([
            "node", str(cli), "import", "--feature", fid, "--request-file", req_sub_rel,
            "--data", json.dumps({"decision": {"basis": "origin", "choice": "subset", "quote": "仅使用 SR/design.md"}, "items": ["direct:SR/design.md", "local:extra-rule.md"]}, ensure_ascii=False),
            "--json",
        ], ws, env=host_env)
        self.assertNotEqual(0, p_sub_sneak.returncode, "origin/subset 夹带原话未提及文件必须拒绝")

        # 5) BUG-08：--retire 与 --scope / --meeting-corrections / --preview / --data 互斥，拒绝在前且保留原件不被误撤
        extra_bytes = (inbox / "extra-rule.md").read_bytes()
        scope_arg = json.dumps([{"item_id": "sr-1", "kind": "requirement", "source": f"doc/features/{fid}/SR/design.md", "authority": {"owner": "技术", "formality": "unspecified"}}], ensure_ascii=False)
        for conflict_args in (
            ["--retire", "extra-rule.md", "--scope", scope_arg],
            ["--retire", "extra-rule.md", "--meeting-corrections"],
            ["--scope", scope_arg, "--meeting-corrections"],
            ["--preview", f"doc/features/{fid}/inbox/extra-rule.md", "--retire", "extra-rule.md"],
        ):
            p_conf = _run(["node", str(cli), "import", "--feature", fid, *conflict_args, "--json"], ws)
            self.assertNotEqual(0, p_conf.returncode, f"互斥组合必须拒绝：{conflict_args}")
            self.assertEqual("conflicting_import_operation", json.loads(p_conf.stdout)["error"]["rule"])
            self.assertTrue((inbox / "extra-rule.md").is_file(), "冲突拒绝前不得执行 --retire 误撤文件")
            self.assertEqual(extra_bytes, (inbox / "extra-rule.md").read_bytes())

        # 单独 --scope 保持正式物化职责
        p_scope_ok = _run(["node", str(cli), "import", "--feature", fid, "--scope", scope_arg, "--json"], ws)
        self.assertEqual(0, p_scope_ok.returncode, p_scope_ok.stdout + p_scope_ok.stderr)
        self.assertEqual(1, len(json.loads(p_scope_ok.stdout)["current_scope_items"]))

        # 6) UP-04 对照：导入与物化成功不等于宿主已核定七项规模（未核定规模时 publication_required 为 null/waiting，不得记作免稿；核定 medium 时 publication 切为 local）
        p_pol = _run([
            "node", "-e",
            "import('./doc/extensions/devops/base/hooks/blueprint/story-policy.mjs').then(async m => {"
            "const unk = await m.default({project_root: process.cwd(), subject_id:'ISSUE-206', scale:'unknown', intent:{publication:'unspecified'}});"
            "const med = await m.default({project_root: process.cwd(), subject_id:'ISSUE-206', scale:'medium', intent:{publication:'unspecified'}});"
            "console.log(JSON.stringify({unk, med}));"
            "});",
        ], ws)
        self.assertEqual(0, p_pol.returncode, p_pol.stdout + p_pol.stderr)
        pol_res = json.loads(p_pol.stdout)
        self.assertEqual("waiting", pol_res["unk"]["status"])
        self.assertEqual("scale_unknown", pol_res["unk"]["reason"], "规模未核定必须等待，不得当作免稿")
        self.assertEqual("success", pol_res["med"]["status"])
        self.assertTrue(pol_res["med"]["required"], "核定 medium 应启用本地 Story 义务")


if __name__ == "__main__":
    unittest.main()
