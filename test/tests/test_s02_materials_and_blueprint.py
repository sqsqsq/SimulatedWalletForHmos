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
    access = root / "doc" / "extensions" / "devops" / "base" / "hooks" / "shared" / "framework-access.mjs"
    js = (
        "import * as fs from 'node:fs';"
        "import * as path from 'node:path';"
        "import { pathToFileURL } from 'node:url';"
        "const [root, accessPath, matRel, bpId, compId] = process.argv.slice(1);"
        "const { loadNative } = await import(pathToFileURL(accessPath).href);"
        "const native = loadNative(root);"
        "const seams = native.module('scripts/utils/blueprint-host-seams.ts');"
        "const doc = JSON.parse(fs.readFileSync(path.join(root, ...matRel.split('/')), 'utf8'));"
        "const issues = seams.validateRequirementSourceMaterialization(doc, { projectRoot: native.root, blueprintId: bpId, componentId: compId });"
        "process.stdout.write(JSON.stringify(issues));"
    )
    proc = _run(["node", "--input-type=module", "-e", js, str(root), str(access), materialization_rel, blueprint_id, component_id], root)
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

        # 4) 已退出 next 子命令明拒
        p_next = _run(["node", str(cli), "next", "--feature", "ISSUE-206", "--project-root", str(ws), "--json"], ws)
        self.assertEqual(1, p_next.returncode)
        self.assertEqual("retired_command", json.loads(p_next.stdout)["error"]["rule"])

    def test_s03_auto_topup_external_fetch_source_and_maison_31_validation(self) -> None:
        """S03 §5.2：auto-topup（AR90006）外部系统快照经原生 hook-runner -> fetch-source.mjs 拉取并通过 Maison 3.1 校验。"""
        ws = _make_workspace(self.root / "auto-topup-ws", with_adapters=True)
        sys_dir = self.root / "req-sys-copy"
        shutil.copytree(REQ_SYS_SRC, sys_dir)
        # 在本地 supplements 放文件，验证外部 fetch-source 绝不把后续本地补件混入本次远端快照
        later_inbox = ws / "doc" / "features" / "AR90006" / "inbox"
        later_inbox.mkdir(parents=True, exist_ok=True)
        for f in AUTO_TOPUP_SUPP.glob("*.docx"):
            shutil.copy2(f, later_inbox / f.name)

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
        baseline = {"revision": "AR90006-v3", "sha256": hashlib.sha256(original).hexdigest()}
        for case in ("version", "same", "missing"):
            new = _make_workspace(self.root / case, with_adapters=True)
            git_init_excluding_framework(new)
            session.write_text(session.read_text(encoding="utf8").replace(json.dumps(str(ws)), json.dumps(str(new))),
                               encoding="utf8")
            ws = new
            if case == "missing":
                (sys_dir / "AR90006/design.md").unlink()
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
        intent = {"user_id":"input","source":{"locator":"AR90006"},"publication":"none","source_only":True}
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
            console.log(JSON.stringify({mode:'fetch', reqNo:'AR90006', success:true, out, items:[{
              name:'AR-design.md', role:'AR', ticket:'AR90006', status:'same', saved:'archive/original.md',
              revision:'AR90006-v3', sha256:process.env.REMOTE_SHA
            }]}));
        """, encoding="utf8")
        prev = ws / "doc/features/AR90006/archive/original.md"
        prev.parent.mkdir(parents=True)
        prev.write_bytes(original)
        payload = {"project_root": str(ws), "plugin_id": "devops", "locator": "AR90006",
                   "blueprint_id": "AR90006", "component_id": "app", "material_dir": "reuse"}
        reuse = _run_hook_fetch(ws, payload, env={"REMOTE_SHA": baseline["sha256"]})[1]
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

        # 1) 300 KiB 纯文本 .md -> waiting / source_too_large
        big_inbox = ws / "doc" / "features" / "BIG-300K" / "inbox"
        big_inbox.mkdir(parents=True, exist_ok=True)
        (big_inbox / "oversized-prd.md").write_text("# 超长需求\n" + ("需求条目内容。" * 20000), encoding="utf-8")
        self.assertGreater((big_inbox / "oversized-prd.md").stat().st_size, 262144)
        (ws / "doc" / "features" / "BIG-300K" / "batch-1").mkdir(parents=True, exist_ok=True)
        code, res, err = _run_hook_fetch(ws, {
            "project_root": str(ws), "plugin_id": "devops", "locator": "local:doc/features/BIG-300K/inbox",
            "request_ref": "doc/features/BIG-300K/request.json",
            "blueprint_id": "BIG-300K", "component_id": "wallet-main",
            "material_dir": "doc/features/BIG-300K/batch-1",
        })
        self.assertEqual(0, code, err)
        assert_valid_waiting(res, "source_too_large")

        # 2) 损坏 .docx -> waiting / source_unreadable（不拼空清单伪报 success）
        bad_inbox = ws / "doc" / "features" / "BAD-DOCX" / "inbox"
        bad_inbox.mkdir(parents=True, exist_ok=True)
        (bad_inbox / "corrupt.docx").write_bytes(b"not-a-valid-zip-docx-binary")
        (ws / "doc" / "features" / "BAD-DOCX" / "batch-1").mkdir(parents=True, exist_ok=True)
        code2, res2, err2 = _run_hook_fetch(ws, {
            "project_root": str(ws), "plugin_id": "devops", "locator": "local:doc/features/BAD-DOCX/inbox",
            "request_ref": "doc/features/BAD-DOCX/request.json",
            "blueprint_id": "BAD-DOCX", "component_id": "wallet-main",
            "material_dir": "doc/features/BAD-DOCX/batch-1",
        })
        self.assertEqual(0, code2, err2)
        assert_valid_waiting(res2, "source_unreadable")

        # 3) 空来源目录 -> waiting / source_empty
        (ws / "doc" / "features" / "EMPTY-1" / "inbox").mkdir(parents=True, exist_ok=True)
        (ws / "doc" / "features" / "EMPTY-1" / "batch-1").mkdir(parents=True, exist_ok=True)
        code3, res3, err3 = _run_hook_fetch(ws, {
            "project_root": str(ws), "plugin_id": "devops", "locator": "local:doc/features/EMPTY-1/inbox",
            "request_ref": "doc/features/EMPTY-1/request.json",
            "blueprint_id": "EMPTY-1", "component_id": "wallet-main",
            "material_dir": "doc/features/EMPTY-1/batch-1",
        })
        self.assertEqual(0, code3, err3)
        assert_valid_waiting(res3, "source_empty")

        # 4) 越界 material_dir（逃逸工程根） -> waiting / source_acquisition_error 且零落盘
        code4, res4, err4 = _run_hook_fetch(ws, {
            "project_root": str(ws), "plugin_id": "devops", "locator": "local:doc/features/EMPTY-1/inbox",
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


if __name__ == "__main__":
    unittest.main()
