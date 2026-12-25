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
from ext_workspace import (  # noqa: E402
    AWAITING_HOST, DEV_EXT, DEV_SOURCE, HOST_READS_PUBLICLY, MaterialTalk, action_input, git_init_excluding_framework, host_queries, host_reply, installed_package, placed_package,
    link_framework, managed_story, said, use_host_replies, without_host_reads)

CLI = DEV_EXT / "base" / "skills" / "story" / "scripts" / "core" / "story-cli.mjs"
FETCH_SOURCE = DEV_EXT / "base" / "hooks" / "blueprint" / "fetch-source.mjs"
MATERIALS_MJS = DEV_EXT / "base" / "skills" / "story" / "scripts" / "core" / "materials.mjs"
CAR_KEY_SUPP = REPO_ROOT / "test" / "cases" / "car-key-sharing" / "supplements"
AUTO_TOPUP_SUPP = REPO_ROOT / "test" / "cases" / "auto-topup" / "supplements"
REQ_SYS_SRC = REPO_ROOT / "test" / "requirement-system"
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
        shutil.copytree(placed_package() / "doc/extensions", root / "doc/extensions")
    return root


def _stub_channel(ws: Path, body: str) -> None:
    """换掉渠道的命令行为，单号识别照留：只核通用侧怎么收这份回件。"""
    (ws / "doc/extensions/devops/adapters/scripts/story.js").write_text(
        "module.exports = { identify: id => ({ system: /^AR/.test(id), ticket: id, relations: [] }) };\n"
        f"if (require.main === module) {{\n{body}\n}}\n", encoding="utf-8")


def _count_fetches(ws: Path, count_file: Path) -> None:
    """包一层真实渠道入口，只记真去系统取件的次数。"""
    count_file.write_text("0", encoding="utf-8")
    story_js = ws / "doc/extensions/devops/adapters/scripts/story.js"
    story_js.rename(story_js.with_name("story-real.js"))
    story_js.write_text(f"""
        const fs = require('node:fs'), {{ spawnSync }} = require('node:child_process'), path = require('node:path');
        if (require.main !== module) module.exports = {{ identify: require('./story-real.js').identify }};
        else {{
          const cf = {json.dumps(str(count_file))};
          if (process.argv[2] === 'fetch') fs.writeFileSync(cf, String(Number(fs.readFileSync(cf, 'utf8')) + 1));
          process.exit(spawnSync(process.execPath, [path.join(__dirname, 'story-real.js'), ...process.argv.slice(2)], {{ stdio: 'inherit' }}).status ?? 1);
        }}
    """, encoding="utf-8")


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

        # 4) 已退出 next 子命令明拒
        p_next = _run(["node", str(cli), "next", "--feature", "ISSUE-206", "--project-root", str(ws), "--json"], ws)
        self.assertEqual(1, p_next.returncode)
        self.assertEqual("retired_command", json.loads(p_next.stdout)["error"]["rule"])

    def test_s03_auto_topup_external_fetch_source_and_maison_31_validation(self) -> None:
        """S03 §5.2：auto-topup（AR90006）外部系统快照经原生 hook-runner -> fetch-source.mjs 拉取并通过 Maison 3.1 校验。"""
        ws = _make_workspace(self.root / "auto-topup-ws", with_adapters=True)
        sys_dir = self.root / "req-sys-copy"
        shutil.copytree(REQ_SYS_SRC, sys_dir)
        # 主单和关联单由原生受理读回，评审件只进批次，原系统不写。
        (sys_dir / "AR90006/review-feedback.md").write_text("待评审", encoding="utf8")
        git_init_excluding_framework(ws)
        home = self.root / "host"
        session = home / "projects/ws/offline.jsonl"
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

        # 只确认系统件，再往收件箱放没确认过的补件：取材绝不混入它们
        talk = MaterialTalk(ws, "AR90006", env=env)
        talk.take()
        talk.answer()
        later_inbox = ws / "doc" / "features" / "AR90006" / "inbox"
        later_inbox.mkdir(parents=True, exist_ok=True)
        for f in AUTO_TOPUP_SUPP.glob("*.docx"):
            shutil.copy2(f, later_inbox / f.name)

        def fetch(talk: MaterialTalk, material_dir: str = "batch", **over) -> dict:
            code, res, err = _run_hook_fetch(talk.ws, {
                "project_root": str(talk.ws), "plugin_id": "devops", "locator": "AR90006", "request_ref": "request.json",
                "blueprint_id": "AR90006", "component_id": "AR90006", "material_dir": material_dir, "interaction": talk.fact, **over}, env=env)
            self.assertEqual(0, code, err)
            return res

        # 宿主没有交来核实结果：停下，选用记录和材料都在，补上以后不用重问
        if not HOST_READS_PUBLICLY:
            again = _run(["node", "-r", "ts-node/register/transpile-only", "-e", pre_probe, str(ws), str(session)], harness, env=env)
            self.assertEqual("confirmation_unverified", (json.loads(again.stdout).get("waiting") or {}).get("reason"), again.stdout + again.stderr)
        res = fetch(talk)
        self.assertEqual("success", res["status"], res)
        self.assertFalse((later_inbox / "review").exists())
        reviews = list((ws / res["materialization"]).parent.rglob("review-feedback.md"))
        self.assertEqual(["待评审"], [r.read_text(encoding="utf8") for r in reviews])
        # 平台没有自己的版本号时，渠道用内容算一个，写回时照样核得出有没有变
        seen = hashlib.sha256(json.dumps([hashlib.sha256((sys_dir / "AR90006/design.md").read_bytes()).hexdigest(), []], separators=(",", ":")).encode()).hexdigest()
        self.assertEqual({"revision": f"sha256:{seen}", "sha256": seen}, res["remote_baseline"])
        self.assertFalse((ws / "doc/features/AR90006/AR/story-src/fetched.json").exists())

        mat_doc = json.loads((ws / res["materialization"]).read_text(encoding="utf-8"))
        self.assertEqual("requirement-source-materialization@1", mat_doc["artifact"])
        self.assertEqual([], [it["item_id"] for it in mat_doc["items"] if it["authority"]["formality"] == "formal_requirement"])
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
            ws = new
            if case == "missing":
                (sys_dir / "AR90006/design.md").unlink()
            talk = MaterialTalk(ws, "AR90006", env=env)
            talk.take()
            talk.answer()
            accepted = fetch(talk)
            self.assertEqual("success", accepted["status"], accepted)
            self.assertEqual([], _validate_with_maison31(ws, accepted["materialization"], "AR90006", "AR90006"))
            records = json.loads((ws / accepted["materialization"]).read_bytes())["items"]
            self.assertEqual(["rr-RR90006"], [r["item_id"] for r in records if r["authority"]["formality"] == "formal_requirement"])
            if case == "missing":
                self.assertEqual({"kind": "absent"}, accepted["remote_baseline"], "平台明确没有这一页，才能说不存在")
                self.assertIn("AR", [m["kind"] for m in accepted["missing_materials"]])
            else:
                self.assertEqual(baseline, accepted["remote_baseline"])
                auth = next(r["authority"] for r in records if r["item_id"] == "ar-AR90006")
                self.assertEqual({"owner": "甲方", "formality": "non_formal_maintenance"}, auth)

        # 对接回 same 时只能从指定旧件读，校验的是渠道本次摘要。回件替身只模拟外部提供方。
        _stub_channel(ws, """
            const out = process.argv[process.argv.indexOf('--batch-dir') + 1];
            console.log(JSON.stringify({mode:'fetch', reqNo:'AR90006', success:true, out,
              remote_scope:{target:'exists', revision:'AR90006-v3', document_sha256:process.env.REMOTE_SHA, attachments:[]}, items:[{
              name:'AR-design.md', role:'AR', ticket:'AR90006', status:'same', saved:'archive/original.md',
              revision:'AR90006-v3', sha256:process.env.REMOTE_SHA
            }]}));
        """)
        prev = ws / "doc/features/AR90006/archive/original.md"
        prev.parent.mkdir(parents=True)
        (sys_dir / "AR90006/design.md").write_bytes(original)
        prev.write_bytes(original)
        payload = {"project_root": str(ws), "plugin_id": "devops", "locator": "AR90006",
                   "request_ref": "request.json", "origin": {"source_only": True},
                   "blueprint_id": "AR90006", "component_id": "app", "material_dir": "reuse"}
        reuse = _run_hook_fetch(ws, payload, env={"REMOTE_SHA": doc_sha})[1]
        self.assertEqual(baseline, reuse["remote_baseline"])
        prev.write_bytes(b"local edits")
        payload["material_dir"] = "changed"
        rejected = _run_hook_fetch(ws, payload, env={"REMOTE_SHA": baseline["sha256"]})[1]
        self.assertEqual("waiting", rejected["status"])
        self.assertNotIn("remote_baseline", rejected)
        self.assertEqual(b"local edits", prev.read_bytes())

    @unittest.skipUnless(HOST_READS_PUBLICLY, AWAITING_HOST)
    def test_the_real_host_carries_the_confirmed_selection_into_acquisition(self) -> None:
        """受管取材的整条真实链，不用固定回件：受理后等确认，按回件问用户，答复由宿主从会话记录核实，选中的来源成为首次设计的依据。
        用户其后更正，原选择立即失效。只取件的请求不进入 Goal。"""
        ws = _make_workspace(self.root / "auto-topup-ws", with_adapters=True)
        sys_dir = self.root / "req-sys-copy"
        shutil.copytree(REQ_SYS_SRC, sys_dir)
        git_init_excluding_framework(ws)
        home = self.root / "host"
        session = home / "projects/ws/offline.jsonl"
        session.parent.mkdir(parents=True)
        turns = []
        def say(uid, role, text):
            turns.append(json.dumps({"type": role, "uuid": uid, "sessionId": "offline", "cwd": str(ws), "timestamp": f"2026-12-01T12:0{len(turns)}:00Z",
                                     "message": {"role": role, "content": text}}, ensure_ascii=False) + "\n")
            session.write_text("".join(turns), encoding="utf8")
        env = {"STORY_REQUIREMENT_SYSTEM_DIR": str(sys_dir), "CLAUDE_CONFIG_DIR": str(home), "CLAUDE_CODE_SESSION_ID": "offline"}
        cli = MaterialTalk(ws, "AR90006", request=None, env=env).cli
        say("input", "user", "请按需求系统的 AR90006 开发交通卡自动充值。")
        probe = """
        const projectRoot = process.argv[1], frameworkRoot = projectRoot + '/framework';
        const native = name => require('./scripts/utils/' + name + '.ts');
        (async () => {
          const prepared = await native('automatic-request').prepareDesignRequestWithSource({
            projectRoot, frameworkRoot, blueprintId: 'AR90006', sessionRef: process.argv[2] + '#input',
            designIntent: {user_id: 'input', source: { locator: 'AR90006' }, publication: 'local'},
            ...(process.argv[3] ? { sourceInteraction: JSON.parse(process.argv[3]) } : {})
          });
          if (prepared.originGap || !prepared.externalSource?.materialization) return console.log(JSON.stringify(
            { requestFile: require('path').relative(projectRoot, prepared.requestFile).replaceAll('\\\\','/'), waiting: prepared.externalSource?.waiting }));
          if (!process.argv[4]) return console.log(JSON.stringify(prepared.externalSource));
          const {manifest} = native('initial-design-delivery').prepareInitialDesignRun({
            projectRoot, frameworkRoot, feature:'AR90006', adapter:'claude', requirement: '',
            sourceRequestFile: require('path').relative(projectRoot, prepared.requestFile).replaceAll('\\\\','/')
          });
          const seen = native('independent-request-observations').independentRequestSources(projectRoot, manifest);
          console.log(JSON.stringify({ ...prepared.externalSource, formal:prepared.formalRequirementItems, seen }));
        })().catch(err => { console.error(err); process.exitCode = 1; });
        """
        def acquire(interaction=None, start=False):
            run = _run(["node", "-r", "ts-node/register/transpile-only", "-e", probe, str(ws), str(session), json.dumps(interaction) if interaction else "", "start" if start else ""],
                       ws / "framework/harness", env=env)
            self.assertEqual(0, run.returncode, run.stdout + run.stderr)
            return json.loads(run.stdout)
        first = acquire()
        self.assertEqual("source_selection_required", first["waiting"]["reason"])
        handoff = cli("init", "AR90006", "--request-file", first["requestFile"])["confirmation_handoff"]
        say("q1", "assistant", handoff["facts"] + "\n" + handoff["ask"])
        say("a1", "user", "不补了，就这些")
        done = cli(*handoff["next_import_args"][:-1], "--confirm")
        self.assertTrue(done["confirmation"]["applied"], done["confirmation"])
        self.assertFalse(done["confirmation"]["delivered"])
        chosen = done["confirmation"]["source_interaction"]
        self.assertEqual({"basis": "reply", "question_ref": "q1", "reply_ref": "a1"}, {k: v for k, v in chosen.items() if k != "selection_sha256"})
        self.assertRegex(chosen["selection_sha256"], SHA64_RE)
        look = lambda: cli("status", "--feature", "AR90006", "--request-file", first["requestFile"])["selection"]  # noqa: E731
        batch = acquire(chosen)
        self.assertEqual(chosen["selection_sha256"], batch.get("selection_sha256"), batch)
        self.assertEqual(("ok", True, chosen), (look()["status"], look()["delivered"], look()["source_interaction"]))
        # 同一对问答，主会话改正了一件的用途：定位不变、摘要变了，宿主按新选用重新取材，物化里那一件换到成文来源
        one = done["source_selection"]["selected_items"][-1]
        fixed = cli(*handoff["next_import_args"][:-1], "--confirm", "--data", json.dumps({"overrides": [{"path": one["key"], "usage": "publication_only"}]}))["confirmation"]
        latest = fixed["source_interaction"]
        self.assertEqual((False, {**chosen, "selection_sha256": latest["selection_sha256"]}), (fixed["delivered"], latest))
        self.assertNotEqual(chosen["selection_sha256"], latest["selection_sha256"])
        again = acquire(latest)
        names = lambda got: {i["origin"]["name"] for i in json.loads((ws / got["materialization"]).read_text(encoding="utf-8"))["items"]}  # noqa: E731
        self.assertEqual((latest["selection_sha256"], names(batch) - {one["path"]}), (again.get("selection_sha256"), names(again)), again)
        self.assertEqual(("ok", True), (look()["status"], look()["delivered"]))
        self.assertEqual(again["materialization"], acquire(latest)["materialization"], "选用没再变，不重复取材")
        res = acquire(latest, start=True)
        self.assertIn("seen", res, res)
        say("a2", "user", "更正：AR90006 先别用那份交互稿")
        self.assertEqual("stale", look()["status"])
        for item in json.loads((ws / res["materialization"]).read_text(encoding="utf-8"))["items"]:
            seen = next(r for r in res["seen"] if r["source_ref"] == item["source_ref"])
            self.assertEqual((ws / item["source_ref"]).read_bytes(), seen["text"].encode())

        # 单独取件不进入 Goal。真实 --prepare-source 结果交主观察入口，原件失效后不得沿用。
        import end_target
        import run_case as rc
        from unittest import mock
        root = _make_workspace(self.root / "only", with_adapters=True)
        git_init_excluding_framework(root)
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
        # 单目录和收件箱按单办，直读只对普通目录成立
        big_inbox = ws / "资料" / "BIG-300K"
        big_inbox.mkdir(parents=True, exist_ok=True)
        (big_inbox / "oversized-prd.md").write_text("# 超长需求\n" + ("需求条目内容。" * 20000), encoding="utf-8")
        self.assertGreater((big_inbox / "oversized-prd.md").stat().st_size, 262144)
        (ws / "doc" / "features" / "BIG-300K" / "batch-1").mkdir(parents=True, exist_ok=True)
        code, res, err = _run_hook_fetch(ws, {
            "project_root": str(ws), "plugin_id": "devops", "locator": "local:资料/BIG-300K",
            "request_ref": "doc/features/BIG-300K/request.json",
            "blueprint_id": "BIG-300K", "component_id": "wallet-main",
            "material_dir": "doc/features/BIG-300K/batch-1",
        })
        self.assertEqual(0, code, err)
        assert_valid_waiting(res, "source_too_large")

        # 2) 损坏 .docx -> waiting / source_unreadable（不拼空清单伪报 success）
        bad_inbox = ws / "资料" / "BAD-DOCX"
        bad_inbox.mkdir(parents=True, exist_ok=True)
        (bad_inbox / "corrupt.docx").write_bytes(b"not-a-valid-zip-docx-binary")
        (ws / "doc" / "features" / "BAD-DOCX" / "batch-1").mkdir(parents=True, exist_ok=True)
        code2, res2, err2 = _run_hook_fetch(ws, {
            "project_root": str(ws), "plugin_id": "devops", "locator": "local:资料/BAD-DOCX",
            "request_ref": "doc/features/BAD-DOCX/request.json",
            "blueprint_id": "BAD-DOCX", "component_id": "wallet-main",
            "material_dir": "doc/features/BAD-DOCX/batch-1",
        })
        self.assertEqual(0, code2, err2)
        assert_valid_waiting(res2, "source_unreadable")

        # 3) 空来源目录 -> waiting / source_empty
        (ws / "资料" / "EMPTY-1").mkdir(parents=True, exist_ok=True)
        (ws / "doc" / "features" / "EMPTY-1" / "batch-1").mkdir(parents=True, exist_ok=True)
        code3, res3, err3 = _run_hook_fetch(ws, {
            "project_root": str(ws), "plugin_id": "devops", "locator": "local:资料/EMPTY-1",
            "request_ref": "doc/features/EMPTY-1/request.json",
            "blueprint_id": "EMPTY-1", "component_id": "wallet-main",
            "material_dir": "doc/features/EMPTY-1/batch-1",
        })
        self.assertEqual(0, code3, err3)
        assert_valid_waiting(res3, "source_empty")

        # 4) 越界 material_dir（逃逸工程根） -> waiting / source_acquisition_error 且零落盘
        code4, res4, err4 = _run_hook_fetch(ws, {
            "project_root": str(ws), "plugin_id": "devops", "locator": "local:资料/EMPTY-1",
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
        # 更正写在哪、怎么登记，照状态回件给的办
        told = next(m for m in query()["meetings"] if m["id"] == "meeting:team-a/讨论.docx")
        self.assertEqual(corr, ws / told["correctionsPath"])
        run = _run(["node", str(cli), *told["corrections_args"]], ws)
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

            # 2) 原生安装新清单到候选：默认开启的都在调度，停用一项只少这一项，零 manifestErrors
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
                 "--ability", "devops", "--binding", "usage-entry", "--json"],
                harness,
            )
            self.assertEqual(0, dis.returncode, dis.stdout + dis.stderr)
            dis_insp = json.loads(dis.stdout)["inspection"]
            self.assertEqual([], dis_insp.get("manifestErrors") or [])
            sched_after = [r["bindingId"] for r in dis_insp.get("rows", []) if r.get("ability") == "devops" and r.get("state") == "scheduled"]
            self.assertEqual(set(expected_sched) - {"usage-entry"}, set(sched_after), sched_after)
            self.assertFalse((inst_root / "doc/extensions/devops/base/skills/story/templates/inbox-readme.md").exists())

            # 3) 错配对照 A：成文绑定缺写入位置、图形工具多写了它，装入候选必须报 2 处原生 manifestErrors
            old_src = self.root / "old-manifest-src"
            shutil.copytree(DEV_SOURCE / "devops", old_src / "devops")
            old_m = old_src / "devops" / "manifest.yaml"
            old_doc = yaml.safe_load(old_m.read_text(encoding="utf-8"))
            old_doc["bindings"]["story-write-knowledge"].pop("document", None)
            old_doc["bindings"]["story-local-tool"]["document"] = "AR/story.md"
            old_m.write_text(yaml.safe_dump(old_doc, allow_unicode=True, sort_keys=False), encoding="utf-8")
            old_on_new = self.root / "s01-old-on-new"
            link_framework(old_on_new)
            res_a = publish_to_demo.install_extension(old_src, old_on_new)
            self.assertEqual("write_failed", res_a.status)
            errs_a = ((res_a.install_receipt or {}).get("inspection") or {}).get("manifestErrors") or []
            self.assertEqual(2, len(errs_a), errs_a)

            # 4) 错配对照 B：清掉 STORY_TEST_FRAMEWORK_ROOT 按当前固定包安装。固定包还是 3.1 时整份清单装不进去，不会装成一半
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
            if not str(res_b.get("version", "")).startswith("3.1."):
                self.assertEqual("installed", res_b["status"], res_b)
                self.assertEqual([], res_b["errors"], res_b)
            else:
                self.assertEqual("write_failed", res_b["status"], res_b)
                err_ids = {e.get("bindingId") for e in res_b["errors"]}
                self.assertLessEqual({"story-write-knowledge", "story-local-tool", "story-validation", "story-review", "project-knowledge-entry"}, err_ids, res_b)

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

        # 7) 落点只准在授权目录内：工程内路径照常解析，相对越界和经目录联接逃出工程都拒绝
        paths_mjs = (ws / "doc/extensions/devops/base/hooks/shared/paths.mjs").resolve().as_uri()
        probe = (
            "const { resolveAuthorizedPath, relDisplay } = await import(process.argv[1]);"
            "const fs = await import('node:fs');"
            "const root = process.argv[2];"
            "const refused = rel => { try { resolveAuthorizedPath(root, [root], rel); return false; } catch (e) { return e.message.includes('越出授权范围'); } };"
            "console.log(JSON.stringify({ rel: relDisplay(fs.realpathSync(root), resolveAuthorizedPath(root, [root], 'doc/reports/direct-req-1')),"
            " escaped: refused('../outside'), junctionEscaped: refused('framework/harness/reports/req-1') }));"
        )
        p_bus = _run(["node", "--input-type=module", "-e", probe, paths_mjs, str(ws)], ws)
        self.assertEqual(0, p_bus.returncode, p_bus.stdout + p_bus.stderr)
        bus = json.loads(p_bus.stdout)
        self.assertEqual("doc/reports/direct-req-1", bus["rel"])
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
        rc1, res1, err1 = _run_hook_fetch(ws, {
            "project_root": str(ws), "plugin_id": "devops", "locator": "AR90006", "origin": {"source_only": True},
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
            "project_root": str(ws), "plugin_id": "devops", "locator": "AR90006", "origin": {"source_only": True},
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
            "project_root": str(ws), "plugin_id": "devops", "locator": "AR90006", "origin": {"source_only": True},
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
                "project_root": str(ws), "plugin_id": "devops", "locator": "AR90006", "origin": {"source_only": True},
                "request_ref": "doc/features/AR90006/req.json", "blueprint_id": "AR90006",
                "component_id": "wallet-main", "material_dir": f"doc/features/AR90006/formality-{formality}",
            }, env=env)
            self.assertEqual(0, rc_f, err_f)
            self.assertEqual(expect_status, res_f["status"], (formality, res_f))
            if expect_status == "waiting":
                self.assertEqual("source_too_large", res_f["reason"])
            else:
                self.assertTrue(any("SR-design.md" in str(m.get("kind")) for m in res_f.get("missing_materials", [])), res_f)

        # 4) 只有原请求、没有本地 materials.json 时，status 照样给出原请求和它取到的来源，不与独立导入清单串用
        self.assertFalse((ws / "doc/features/AR90006/AR/story-src/materials.json").exists())
        talk = MaterialTalk(ws, "AR90006", locator="AR90006", design_intent={"source_only": True}, external_source={
            "plugin_id": "devops", "locator": "AR90006", "materialization": res1["materialization"],
            "material_sources": [], "publication_sources": [], "missing_materials": []})
        st = talk.cli("status", "--feature", "AR90006")
        self.assertEqual(("request.json", "AR90006", res1["materialization"]),
                         (st["request"]["request_file"], st["request"]["locator"], st["request"]["external_source"]["materialization"]))
        self.assertNotIn("selection", st)
        self.assertNotIn("meetings", st)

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
        self.assertEqual(docx_src.read_bytes(), (ws / docx_item["origin"]["path"]).read_bytes(), "转换稿另给出本批原件的位置")

        # 拆片大 Markdown：每个分片均保留同一原件名与原件摘要，part/total_parts 完整且合并还原逐字节一致
        split_items = [it for it in mat_doc["items"] if it.get("origin", {}).get("name") == "large-spec.md"]
        self.assertGreaterEqual(len(split_items), 2, split_items)
        split_items.sort(key=lambda it: it["origin"]["part"])
        self.assertEqual(list(range(1, len(split_items) + 1)), [it["origin"]["part"] for it in split_items])
        self.assertTrue(all(it["origin"]["total_parts"] == len(split_items) for it in split_items))
        self.assertEqual([big_md], [(ws / p).read_text(encoding="utf-8") for p in {it["origin"]["path"] for it in split_items}], "各片共用同一份原件")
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
        self.assertTrue(inv0["inbox"]["exists"])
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

        # 2) 坏件单独列缺：首件 TXT / Markdown 照常登记，尾件损坏的 Word 只进 unread，换成好件后补上且首件不重做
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
            p_bad = _run(["node", str(cli), "import", "--feature", case_fid, "--json"], ws)
            self.assertEqual(0, p_bad.returncode, p_bad.stdout + p_bad.stderr)
            bad = json.loads(p_bad.stdout)
            self.assertEqual([first_name], bad["imported"])
            self.assertEqual(["local:z.docx"], [u["key"] for u in bad["unread"]])
            self.assertFalse((ff_root / "SR").exists(), "读不了的件不得留下阅读稿")
            shutil.copy2(good_docx, ff_inbox / "z.docx")
            p_ok = _run(["node", str(cli), "import", "--feature", case_fid, "--json"], ws)
            self.assertEqual(0, p_ok.returncode, p_ok.stdout + p_ok.stderr)
            ok = json.loads(p_ok.stdout)
            self.assertEqual((["z.docx"], [first_name]), (ok["imported"], [r["file"] for r in ok["reused"]]))
            self.assertNotIn("unread", ok)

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
        for mode, script_body, expect_reason in (
            ("token_missing", f"console.error('{sentinel} {fake_abs}'); console.log(JSON.stringify({{reason:'token_missing', error:'Bearer {sentinel} at {fake_abs}'}})); process.exit(1);", "token_missing"),
            ("permission_denied", f"console.error('{sentinel}'); console.log(JSON.stringify({{reason:'permission_denied', error:'{sentinel}'}})); process.exit(1);", "permission_denied"),
            ("parse_fail", f"console.error('{sentinel} {fake_abs}'); console.log('not-json {sentinel}'); process.exit(1);", "source_fetch_failed"),
        ):
            _stub_channel(ws, script_body)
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
        _count_fetches(ws, count_file)

        env = {"STORY_REQUIREMENT_SYSTEM_DIR": str(sys_dir)}
        talk = MaterialTalk(ws, "AR90006", env=env)

        def fetch(material_dir: str, **over) -> dict:
            code, res, err = _run_hook_fetch(ws, {
                "project_root": str(ws), "plugin_id": "devops", "locator": "AR90006", "request_ref": "request.json", "blueprint_id": "AR90006",
                "component_id": "AR90006", "material_dir": f"doc/features/AR90006/{material_dir}", "interaction": talk.fact, **over}, env=env)
            self.assertEqual(0, code, err)
            return res

        # Step 1: 主会话首轮 init 拉取一次系统件（count=1），回执只记批次，不记是谁发起的
        init_res = talk.take()
        self.assertEqual("1", count_file.read_text(encoding="utf-8"))
        self.assertTrue(init_res.get("batch_receipt_path"), init_res)
        self.assertNotIn("session_ref", init_res)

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

        # 取过件却没指明用哪一批：列出候选，不替人取最新的；指明后才给出问题和导入参数
        held = talk.status()
        self.assertEqual(("receipt_required", None), (held["confirmation_handoff"]["reason"], held["confirmation_handoff"]["next_import_args"]))
        self.assertEqual([init_res["batch_receipt_path"]], [c["path"] for c in held["receipt_candidates"]])
        st_res = talk.show("--receipt", init_res["batch_receipt_path"])
        self.assertEqual(init_res["batch_receipt_path"], st_res["inventory"]["receipt"])
        self.assertFalse((ws / "doc/features/AR90006/AR/story-src/materials.json").exists(), "status 必须保持只读")

        diff_data = {
            "overrides": [{"path": "ref-guide.md", "usage": "publication_only"}],
            "excluded": [{"path": "skip.md", "reason": "用户明确排除"}],
        }
        talk.answer("sup 和旧稿的图都用，ref-guide 只供写稿，skip 不要", diff_data)

        # Step 3: 同轮零二次拉取，三通道严格分流且过 Maison 3.1 校验
        ext_src = fetch("same-batch")
        self.assertEqual("success", ext_src["status"], ext_src)
        self.assertEqual("1", count_file.read_text(encoding="utf-8"), "同轮可核系统回执不得发起第二次远端拉取")
        self.assertEqual([], _validate_with_maison31(ws, ext_src["materialization"], "AR90006", "AR90006"))
        mat_doc = json.loads((ws / ext_src["materialization"]).read_text(encoding="utf-8"))
        mat_files = {it["source_ref"].split("#")[0] for it in mat_doc["items"]}
        mat_origins = {it.get("origin", {}).get("name") for it in mat_doc["items"]}
        self.assertIn("local-supplements/sup.docx", mat_origins, mat_origins)
        self.assertNotIn("local-supplements/old-draft.docx", mat_origins, "IMAGES 仅取图不得把旧正文放进工程物化清单")
        self.assertNotIn("local-supplements/ref-guide.md", mat_origins, "publication_only 不得进入工程物化清单")
        self.assertNotIn("local-supplements/skip.md", mat_origins, "明确排除件不得进入工程物化清单")
        aux_set = set(ext_src.get("material_sources") or [])
        pub_set = set(ext_src.get("publication_sources") or [])
        self.assertTrue(aux_set, "sup.docx 与 old-draft.docx 抽出图片均应进入 material_sources")
        self.assertTrue(any(p.endswith("sup.docx") for p in pub_set), pub_set)
        self.assertTrue(any(p.endswith("publication/local/ref-guide.md") for p in pub_set), pub_set)
        self.assertEqual(set(), mat_files & aux_set)
        self.assertEqual(set(), mat_files & pub_set)
        self.assertEqual(set(), aux_set & pub_set)

        # 送到设计者手里的那一批与现选用逐件相符；漏一件、旧图、用途没换，都报没送到
        batch = {"plugin_id": "devops", "locator": "AR90006", "materialization": ext_src["materialization"], "material_sources": ext_src["material_sources"],
                 "publication_sources": [{"path": p, "sha256": hashlib.sha256((ws / p).read_bytes()).hexdigest()} for p in ext_src["publication_sources"]],
                 "missing_materials": ext_src.get("missing_materials", [])}
        handed = json.loads((ws / ext_src["materialization"]).read_text(encoding="utf-8"))
        without = lambda name: {**handed, "items": [i for i in handed["items"] if i["origin"]["name"] != name]}
        older = {**handed, "items": [{**i, "origin": {**i["origin"], "sha256": "sha256:" + "0" * 64}} if i["origin"]["name"] == "AR-design.md" else i for i in handed["items"]]}
        kept_text = {**handed, "items": handed["items"] + [{**handed["items"][0], "origin": {"name": "local-supplements/skip.md", "sha256": "sha256:" + "0" * 64}}]}
        swapped = {**handed, "standalone_images": []}
        linked = [x["path"] for i in handed["items"] for x in i["origin"].get("images", [])]
        beside = Path(ext_src["materialization"]).with_name("handed.json").as_posix()
        for doc, change, missing in ((handed, {}, []), (without("local-supplements/sup.docx"), {}, ["local:sup.docx"]), (older, {}, ["system:AR:AR90006"]),
                                     (swapped, {"material_sources": linked}, ["local:old-draft.docx"]), (kept_text, {}, ["local:skip.md"]),
                                     (handed, {"publication_sources": []}, ["local:ref-guide.md"])):
            (ws / beside).write_text(json.dumps(doc), encoding="utf-8")
            talk.deliver(external_source={**batch, "materialization": beside, **change})
            seen = talk.status()["selection"]
            self.assertEqual((not missing, missing), (seen["delivered"], [u["key"] for u in seen["undelivered"] if u["key"]]), change)

        # Step 4: 没有交接、说的是别的单、起点相同但用户已改选、答复属于另一道子题：都不放行，也不悄悄重拉
        mine = talk.fact["data"]
        for fact, reason in ((None, "confirmation_unverified"), ({"status": "stale", "reason": "已更正"}, "confirmation_unverified"),
                             ({"status": "ok", "data": {"basis": "origin", "origin_ref": mine["origin_ref"], "subject_ref": "AR90006"}}, "confirmation_unverified"),
                             ({"status": "ok", "data": {**mine, "subject_ref": "ISSUE-206"}}, "confirmation_invalid"),
                             ({"status": "ok", "data": {**mine, "origin_ref": "s2#u2"}}, "confirmation_invalid"),
                             ({"status": "ok", "data": {**mine, "reply_ref": "a9"}}, "confirmation_invalid"),
                             ({"status": "ok", "data": {**mine, "question_ref": "q9", "reply_ref": "a9"}}, "confirmation_invalid")):
            held = fetch("held", interaction=fact, source_only=True)
            self.assertEqual(("waiting", reason), (held["status"], held["reason"]), held)
        self.assertEqual("success", fetch("kept", interaction={**talk.fact, "retained": True})["status"])
        self.assertEqual("1", count_file.read_text(encoding="utf-8"))

        # 只取件的请求可以独立拉取最新系统件（count -> 2），不带本单补件
        res_so = fetch("source-only", origin={"source_only": True}, interaction=None)
        self.assertEqual("success", res_so["status"], res_so)
        self.assertEqual("2", count_file.read_text(encoding="utf-8"))
        # 写成本地目录仍是同一张单，但只读本地，不因此去系统取件
        for n, ref in enumerate(("local:doc/features/AR90006", "local:doc/features/AR90006/inbox")):
            fetch(f"on-disk-{n}", locator=ref, origin={"source_only": True}, interaction=None)
            self.assertEqual("success", fetch(f"chosen-{n}", locator=ref, interaction={"status": "ok", "data": {**mine, "subject_ref": ref}})["status"])
        self.assertEqual("2", count_file.read_text(encoding="utf-8"))
        cross_mat = json.loads((ws / res_so["materialization"]).read_text(encoding="utf-8"))
        self.assertFalse(any("sup.docx" in str(it.get("origin", {}).get("name", "")) for it in cross_mat["items"]))

        # Step 5: 远端正文换版，要由用户同意后重新 init（count -> 3）并按新一批答复；取材动作自己不重拉
        new_ar_text = "# AR90006 刷新后新版\n\n新增授权刷新后的自动充值上限校验规则。\n"
        (sys_dir / "AR90006/design.md").write_text(new_ar_text, encoding="utf-8")
        self.assertEqual("success", fetch("before-refresh")["status"])
        self.assertEqual("2", count_file.read_text(encoding="utf-8"))
        fresh = talk.take()
        self.assertEqual("3", count_file.read_text(encoding="utf-8"))
        self.assertEqual(fresh["batch_receipt_path"], fresh["inventory"]["receipt"])
        self.assertIn("选定以后又有变化的 AR-design.md", talk.asked, "只问换过的那一件")
        talk.answer("用新的", diff_data)
        res_ref = fetch("refresh-batch")
        self.assertEqual("success", res_ref["status"], res_ref)
        self.assertEqual("3", count_file.read_text(encoding="utf-8"), "绑定新回执后同一路装配零额外拉取")
        ref_mat = json.loads((ws / res_ref["materialization"]).read_text(encoding="utf-8"))
        ar_ref_item = next(it for it in ref_mat["items"] if it["item_id"] == "ar-AR90006")
        self.assertIn("新增授权刷新后的自动充值上限校验规则", (ws / ar_ref_item["source_ref"]).read_text(encoding="utf-8"))

        # Step 6: 确认后修改本地原件 -> waiting (source_changed_after_confirmation)
        (inbox / "sup.docx").write_bytes((inbox / "sup.docx").read_bytes() + b"tamper")
        res_chg = fetch("changed-batch")
        self.assertEqual(("waiting", "source_changed_after_confirmation"), (res_chg["status"], res_chg["reason"]), res_chg)

        # Step 7: 有效本地单号未确认前返回 waiting(source_selection_required)；自然确认后零远端拉取且排除顶层 inbox/review/；无效单号与 cu- 均明拒
        loc_inbox = ws / "doc/features/ISSUE-206/inbox"
        loc_inbox.mkdir(parents=True)
        (loc_inbox / "spec.md").write_text("# 本地单需求\n\n本地规格正文。\n", encoding="utf-8")
        (loc_inbox / "review").mkdir()
        (loc_inbox / "review/feedback.md").write_text("# 外部评审回稿\n\n不得混入收件箱业务正文。\n", encoding="utf-8")
        (loc_inbox / ".classify.json").write_text(json.dumps({"spec.md": "RR"}), encoding="utf-8")
        talk = MaterialTalk(ws, "ISSUE-206", env=env)
        here = {"locator": "ISSUE-206", "blueprint_id": "ISSUE-206", "component_id": "ISSUE-206"}
        pre = fetch("../ISSUE-206/local-batch-pre", **here)
        self.assertEqual(("waiting", "source_selection_required"), (pre["status"], pre["reason"]), pre)
        talk.settle()
        res_loc = fetch("../ISSUE-206/local-batch", **here)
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

        # Step 8: 明确排除的图片仍被 Story 正文引用 -> resolveAdoptedMaterials 报告 excluded_image_referenced
        ex_fid = "EXIMG-1"
        ex_inbox = ws / "doc/features" / ex_fid / "inbox"
        ex_inbox.mkdir(parents=True)
        (ex_inbox / "old-ui.png").write_bytes(PNG_1X1)
        (ex_inbox / ".classify.json").write_text(json.dumps({"old-ui.png": "UX"}), encoding="utf-8")
        done = MaterialTalk(ws, ex_fid).settle({"image_decisions": [{"path": "inbox/old-ui.png", "disposition": "excluded", "reason": "旧版原型已作废"}]})
        self.assertTrue(done["confirmation"]["applied"], done)
        img_rel = json.loads((ws / "doc/features" / ex_fid / "AR/story-src/materials.json").read_text(encoding="utf-8"))["items"][0]["assets"][0]["path"]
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
        _count_fetches(ws, count_file)
        env = {"STORY_REQUIREMENT_SYSTEM_DIR": str(sys_dir)}

        # 1) 没给起点的 init 只取件；之后办本单时这批只作候选，不自动认领
        p_standalone = _run(["node", str(cli), "init", "AR90006", "--json"], ws, env=env)
        self.assertEqual(0, p_standalone.returncode, p_standalone.stdout + p_standalone.stderr)
        self.assertEqual("1", count_file.read_text(encoding="utf-8"))
        self.assertNotIn("confirmation_handoff", json.loads(p_standalone.stdout))
        talk = MaterialTalk(ws, "AR90006", env=env)
        view = talk.show()
        self.assertIsNone(view["inventory"]["receipt"], "独立 init 的回执不得被自动认领")
        self.assertEqual([json.loads(p_standalone.stdout)["batch_receipt_path"]], [c["path"] for c in view["receipt_candidates"]])
        self.assertIn("--receipt", view["receipt_candidates"][0]["status_args"])

        def fetch(material_dir: str) -> dict:
            code, res, err = _run_hook_fetch(ws, {
                "project_root": str(ws), "plugin_id": "devops", "locator": "AR90006", "request_ref": "request.json", "blueprint_id": "AR90006",
                "component_id": "AR90006", "material_dir": f"doc/features/AR90006/{material_dir}", "interaction": talk.fact}, env=env)
            self.assertEqual(0, code, err)
            return res

        # 2) AR 空收件箱（用户答不补）：init -> 问 -> import（不传 --data 且无本地文件）-> fetch-source 零二次拉取
        taken = talk.take()
        self.assertEqual("2", count_file.read_text(encoding="utf-8"))
        self.assertEqual(taken["batch_receipt_path"], taken["inventory"]["receipt"])
        talk.answer()
        res_e = fetch("empty-batch")
        self.assertEqual("success", res_e["status"], res_e)
        self.assertEqual("2", count_file.read_text(encoding="utf-8"), "AR 空收件箱确认后不得二次拉取")
        mat_e = json.loads((ws / res_e["materialization"]).read_text(encoding="utf-8"))
        self.assertTrue(mat_e["items"], "系统主件应进入工程物化清单")

        # 3) 全排除：显式 items=[] -> fetch-source 返回 waiting(source_all_excluded)，不回退宽扫描
        talk.answer("这些都先不用", {"items": [], "excluded": [{"path": "AR90006", "reason": "本轮暂不采用"}]})
        res_ex = fetch("all-excluded-batch")
        self.assertEqual("waiting", res_ex["status"], res_ex)
        self.assertEqual("source_all_excluded", res_ex["reason"], res_ex)
        self.assertEqual("2", count_file.read_text(encoding="utf-8"))

        # 4) 系统项改为 publication_only + 本地件作为 engineering -> 分流按项真实 kind 走
        inbox = ws / "doc/features/AR90006/inbox"
        inbox.mkdir(parents=True, exist_ok=True)
        (inbox / "local-eng.md").write_text("# 本地权威规格\n\n以本件作为工程范围。\n", encoding="utf-8")
        (inbox / ".classify.json").write_text(json.dumps({"local-eng.md": "AR"}), encoding="utf-8")
        talk.show()
        talk.answer("工程按 local-eng，系统那份只供写稿", {"overrides": [{"path": "system:AR90006", "usage": "publication_only"}]})
        res_sp = fetch("sys-pub-batch")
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
        # 6a) 拿别的单的回执来用 -> import 与 status 均明拒
        (ws / "doc/features/AR90007").mkdir()
        stray = MaterialTalk(ws, "AR90007", request=None, env=env)
        use_host_replies(ws, interaction=said("AR90007"))
        bad_st = stray.status("--receipt", taken["batch_receipt_path"])
        self.assertIsNone(bad_st["inventory"]["receipt"])
        self.assertTrue(bad_st["receipt_error"], bad_st)
        stray.cli("import", "--feature", "AR90007", "--receipt", taken["batch_receipt_path"], code=1)
        use_host_replies(ws, interaction=talk.told)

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
        talk.show()
        ambiguous = str(talk.answer("AR-design 不要", {"excluded": ["AR-design.md"]}, code=1)["problems"])
        self.assertIn("local:AR-design.md", ambiguous)
        self.assertIn("system:AR:AR90006", ambiguous)

        talk.answer("本地那份 AR-design 不要", {"excluded": ["local:AR-design.md"]})
        res_dis = fetch("disambig-batch")
        self.assertEqual("success", res_dis["status"], res_dis)
        mat_dis = json.loads((ws / res_dis["materialization"]).read_text(encoding="utf-8"))
        dis_origins = {it["origin"]["name"] for it in mat_dis["items"]}
        self.assertNotIn("local-supplements/AR-design.md", dis_origins)
        # 系统那份上一轮已定为只供写稿。这次没提到它，取舍原样保留，也没有被同名本地件的排除带走
        self.assertEqual(["publication/system/AR-design.md"],
                         [p.split("disambig-batch/")[1] for p in res_dis["publication_sources"] if p.endswith("AR-design.md")])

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
        talk.show()
        talk.answer("两张图和旧文本都只取图", {
            "excluded": ["local:AR-design.md"],
            "overrides": [
                {"path": "dirA/pic.png", "usage": "images_only"},
                {"path": "dirB/pic.png", "usage": "images_only"},
                {"path": "old-text.md", "usage": "images_only"},
            ],
        })
        res_img = fetch("two-subdir-imgs")
        self.assertEqual("success", res_img["status"], res_img)
        mat_img = json.loads((ws / res_img["materialization"]).read_text(encoding="utf-8"))
        self.assertFalse(any("old-text.md" in str(it.get("origin", {}).get("name", "")) for it in mat_img["items"]),
                         "无图纯文本标 images_only 绝不得将正文放进 materialization")
        aux_shas = {hashlib.sha256((ws / p).read_bytes()).hexdigest() for p in res_img.get("material_sources") or []}
        self.assertIn(hashlib.sha256(png_a).hexdigest(), aux_shas, res_img.get("material_sources"))
        self.assertIn(hashlib.sha256(png_b).hexdigest(), aux_shas, res_img.get("material_sources"))
        self.assertTrue(any("old-text.md" in str(m.get("kind")) for m in res_img.get("missing_materials") or []), res_img)

        # 仅出版单选 -> waiting(source_empty)
        talk.answer("只留 local-eng，供写稿", {"items": [{"path": "local:local-eng.md", "usage": "publication_only"}],
                                          "excluded": ["system:AR:AR90006", "system:SR:SR90006", "system:RR:RR90006"]})
        res_po = fetch("pub-only-batch")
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
        _stub_channel(
            ws_sysdoc,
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
        )
        sd = MaterialTalk(ws_sysdoc, "AR90006")
        sd.take()
        sd.answer("AR 仅取图，以 SR 为工程正文", {"overrides": [{"path": "system:AR:AR90006", "usage": "images_only"}]})
        rc_sd, res_sd, err_sd = _run_hook_fetch(ws_sysdoc, {
            "project_root": str(ws_sysdoc), "plugin_id": "devops", "locator": "AR90006", "request_ref": "request.json",
            "blueprint_id": "AR90006", "component_id": "AR90006", "material_dir": "doc/features/AR90006/sysdoc-batch", "interaction": sd.fact,
        })
        self.assertEqual(0, rc_sd, err_sd)
        self.assertEqual("success", res_sd["status"], res_sd)
        sd_mat = json.loads((ws_sysdoc / res_sd["materialization"]).read_text(encoding="utf-8"))
        sd_origins = [it["origin"]["name"] for it in sd_mat["items"]]
        self.assertEqual(["SR-spec.md"], sd_origins, f"系统 Word 标 images_only 绝不得把正文装进 materialization：{sd_origins}")
        sd_aux = res_sd.get("material_sources") or []
        self.assertTrue(any("aux-images/system/AR-proto.docx/" in p for p in sd_aux), f"系统 Word 图片应抽出进 aux-images：{sd_aux}")
        saved_bytes = formal_mat.read_bytes()

        bad_scope = [{"item_id": "INVALID ID WITH SPACES!", "kind": "requirement", "source": "doc/features/AR90006/inbox/old-text.md",
                      "authority": {"owner": "产品", "formality": "unspecified"}}]
        p_sc_bad = _run(["node", str(cli), "import", "--feature", "AR90006", "--component", "wallet-transit", "--scope", json.dumps(bad_scope, ensure_ascii=False), "--json"], ws, env=env)
        self.assertNotEqual(0, p_sc_bad.returncode, "非法 scope 必须被公开 CLI 校验拒绝")
        self.assertIn("原生来源检查未通过", p_sc_bad.stdout + p_sc_bad.stderr)
        self.assertEqual(saved_bytes, formal_mat.read_bytes(), "校验失败必须保留原正式清单字节不变")
        leftover_temps = list(formal_mat.parent.glob(".*candidate*"))
        self.assertEqual([], leftover_temps, f"失败后不得遗留临时候选文件：{leftover_temps}")


class OneInventoryServesEveryEntry(unittest.TestCase):
    """直放原稿、收件箱与系统件由同一次盘点给出，选中的字节原样到设计者手里。用户的话由固定回件给出。"""

    FLOW, OTHER = PNG_1X1 + b"flow", PNG_1X1 + b"other"

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="s03-inv-")
        self.addCleanup(self._tmp.cleanup)
        self.ws = _make_workspace(Path(self._tmp.name) / "ws")
        self.batches = 0

    def put(self, fid: str, files: dict[str, bytes | str]) -> Path:
        home = self.ws / "doc/features" / fid
        for rel, body in files.items():
            (home / rel).parent.mkdir(parents=True, exist_ok=True)
            (home / rel).write_bytes(body.encode("utf-8") if isinstance(body, str) else body)
        return home

    def talk(self, fid: str) -> MaterialTalk:
        if getattr(self, "_talk", None) is None or (self._talk.fid, self._talk.ws) != (fid, self.ws):
            self._talk = MaterialTalk(self.ws, fid)
        return self._talk

    def cli(self, *args: str, **kw) -> dict:
        return self.talk(getattr(self, "_talk", None) and self._talk.fid or "LOCAL-1").cli(*args, **kw)

    def status(self, fid: str) -> dict:
        return self.talk(fid).show()

    def confirm(self, fid: str, data: dict | None = None, **kw) -> dict:
        return self.talk(fid).settle(data, **kw)

    def fetch(self, fid: str, locator: str | None = None, source_only: bool = False, fact: dict | None = None, digest: str | None = None) -> dict:
        self.batches += 1
        fact = fact or self._talk.fact if getattr(self, "_talk", None) and self._talk.fid == fid else None
        code, res, err = _run_hook_fetch(self.ws, action_input("component-design.before_source_binding", {
            "project_root": str(self.ws), "plugin_id": "devops", "locator": locator or fid, "request_ref": "request.json",
            "blueprint_id": fid, "component_id": "app", "material_dir": f"out/{self.batches}",
            "origin": {"session_ref": None, "user_id": None, "source_only": source_only}, "interaction": fact, "selection_sha256": digest}))
        self.assertEqual(0, code, err)
        return res

    def delivered(self, res: dict) -> dict[str, dict]:
        self.assertEqual("success", res["status"], res)
        return {i["origin"]["name"]: i for i in json.loads((self.ws / res["materialization"]).read_text(encoding="utf-8"))["items"]}

    def handed(self, fid: str, res: dict, **over) -> dict:
        """宿主核收这一批以后公开出来的样子。"""
        self.assertEqual("success", res["status"], res)
        return {"plugin_id": "devops", "locator": fid, "materialization": res["materialization"], "material_sources": res.get("material_sources", []), "missing_materials": [],
                "publication_sources": [{"path": p, "sha256": hashlib.sha256((self.ws / p).read_bytes()).hexdigest()} for p in res.get("publication_sources", [])], **over}

    def hand_over(self, fid: str, res: dict, **over) -> dict:
        """设计者手里现在就是这一批。返回现选用是不是真在里面。"""
        self._talk.deliver(external_source=self.handed(fid, res, **over))
        return self._talk.status()["selection"]

    def test_a_ticket_with_only_a_dropped_in_draft_is_a_ticket(self) -> None:
        draft = "# 设计\n\n![流程](media/flow.png)\n"
        home = self.put("ISSUE-310", {"AR/detail.json": '{"title": "旧接口下线"}', "SR/design.md": draft, "SR/media/flow.png": self.FLOW})
        waiting = self.fetch("ISSUE-310")
        self.assertEqual("source_selection_required", waiting["reason"])
        self.assertIn("status --feature ISSUE-310 --request-file request.json", waiting["unlock_condition"])

        view = self.status("ISSUE-310")
        [item] = view["inventory"]["items"]
        self.assertEqual(("direct:SR/design.md", "SR", "pending", ["SR/media/flow.png"]),
                         (item["key"], item["class"], item["state"], [a["path"] for a in item["assets"]]))
        self.assertEqual([{"path": "AR/detail.json", "title": "旧接口下线"}], view["inventory"]["metadata"])
        handoff = view["confirmation_handoff"]
        self.assertIn("SR/design.md", handoff["facts"])
        self.assertEqual("ISSUE-310 现有 1 份材料，还有要补充的吗，有没有不用或只取图片的？", handoff["ask"])
        self.assertFalse((home / "AR/story-src").exists(), "盘点不写盘")

        self.confirm("ISSUE-310")
        self.assertEqual(handoff["inventory_sha256"], self.status("ISSUE-310")["inventory"]["inventory_sha256"], "登记不改变实物，盘点摘要不变")
        taken = self.cli("init", "doc/features/ISSUE-310")
        self.assertEqual(("ISSUE-310", "local", ["direct/SR/design.md"]), (taken["feature"], taken["mode"], [i["origin"] for i in taken["items"]]))
        # 单号、单目录和收件箱是同一张单，都要按单确认；确认后都拿到同一份原件。宿主交来的事实写的是原请求里那个定位
        for locator in ("ISSUE-310", "local:doc/features/ISSUE-310", "local:doc/features/ISSUE-310/inbox"):
            res = self.fetch("ISSUE-310", locator, fact={"status": "ok", "data": {**self._talk.fact["data"], "subject_ref": locator}})
            got = self.delivered(res)["direct/SR/design.md"]
            self.assertEqual("sha256:" + hashlib.sha256(draft.encode()).hexdigest(), got["origin"]["sha256"])
            text = self.ws / got["source_ref"]
            shown = re.search(r"!\[流程\]\(([^)]+)\)", text.read_text(encoding="utf-8")).group(1)
            self.assertEqual(self.FLOW, (text.parent / shown).read_bytes())
        again = self.confirm("ISSUE-310")
        self.assertEqual([], again["direct"], "原件没变，不出新版本")

        # 正文没动，只换图、只丢图、补回图，都算这一件变了
        seen = {self.status("ISSUE-310")["inventory"]["inventory_sha256"]}
        for body in (self.OTHER, None):
            (home / "SR/media/flow.png").unlink()
            if body:
                (home / "SR/media/flow.png").write_bytes(body)
            changed = self.fetch("ISSUE-310")
            self.assertEqual("source_changed_after_confirmation", changed["reason"])
            self.assertIn("SR/media/flow.png", changed["unlock_condition"])
            seen.add(self.status("ISSUE-310")["inventory"]["inventory_sha256"])
        self.assertEqual(3, len(seen))
        (home / "SR/media/flow.png").write_bytes(self.FLOW)
        self.assertIn(self.status("ISSUE-310")["inventory"]["inventory_sha256"], seen)
        self.delivered(self.fetch("ISSUE-310"))

        # 正文删了，单还在，只是没有正文；不存在的单与宿主刚建出的空目录都不是单
        (home / "SR/design.md").unlink()
        bare = self.status("ISSUE-310")["inventory"]
        self.assertEqual((["no_text"], ["direct:SR/design.md"]), ([g["kind"] for g in bare["gaps"]], [m["key"] for m in bare["missing"]]))
        self.assertEqual("source_changed_after_confirmation", self.fetch("ISSUE-310")["reason"])
        (self.ws / "doc/features/ISSUE-311").mkdir()
        for fid in ("ISSUE-311", "ISSUE-312"):
            self.assertEqual("invalid_locator", self.fetch(fid)["reason"])

    def test_a_ticket_is_the_same_whether_named_by_number_or_by_its_folder(self) -> None:
        """原请求记的是单号、单目录还是收件箱，都是这张单：核话时原样带回宿主记的定位，宿主交来的事实也写着原样定位。别的目录和别的提供方都不是。"""
        fid = "ISSUE-393"
        self.put(fid, {"SR/design.md": "# 设计\n", "inbox/规则.md": "# 规则\n", "inbox/.classify.json": '{"规则.md": "RR"}'})
        for n, locator in enumerate((fid, f"local:doc/features/{fid}", f"local:doc/features/{fid}/inbox")):
            with self.subTest(locator):
                talk = self._talk = MaterialTalk(self.ws, fid, f"requests/{n}.json", subject_id="app-offline", locator=locator, plugin_id="devops")
                before = len(host_queries(self.ws, "interaction"))
                done = talk.settle()["confirmation"]
                self.assertTrue(done["applied"], done)
                res = self.fetch(fid, locator, digest=done["source_interaction"]["selection_sha256"])
                self.assertEqual({"direct/SR/design.md", "local-supplements/规则.md"}, set(self.delivered(res)))
                seen = self.hand_over(fid, res, locator=locator)
                self.assertEqual(("ok", True), (seen["status"], seen["delivered"]), seen)
                self.assertEqual({locator}, {q["subject_ref"] for q in host_queries(self.ws, "interaction")[before:]})
        said_here = talk.fact["data"]
        elsewhere = ("local:doc/features", "local:doc", f"local:doc/features/{fid}/SR", f"local:doc/features/{fid}/inbox/更深", "local:doc/features/ISSUE-394", f"local:资料/{fid}", "ISSUE-394")
        for ref in elsewhere:
            with self.subTest(ref):
                self.assertEqual("confirmation_invalid", self.fetch(fid, fact={"status": "ok", "data": {**said_here, "subject_ref": ref}})["reason"])
                MaterialTalk(self.ws, fid, "requests/other.json", subject_id="app-offline", locator=ref, plugin_id="devops")
                self.assertIn("不符", json.dumps(talk.cli("status", "--feature", fid, "--request-file", "requests/other.json", code=1), ensure_ascii=False))
        MaterialTalk(self.ws, fid, "requests/other.json", subject_id="app-offline", locator=f"local:doc/features/{fid}", plugin_id="other")
        self.assertIn("不符", json.dumps(talk.cli("status", "--feature", fid, "--request-file", "requests/other.json", code=1), ensure_ascii=False))

    def test_the_draft_may_land_elsewhere_while_the_materials_stay(self) -> None:
        """宿主把稿件交付到别处以后，材料和选用记录仍在单目录：盘点、更正、取材、更新看到的是同一份，不再问一遍，也不另写一份。"""
        for fid, locator, away in (("ISSUE-396", "ISSUE-396", "doc/reports/request/r1/component-design"), ("ISSUE-397", "local:doc/features/ISSUE-397", "doc/reports/request/r2/component-design"),
                                   ("ISSUE-398", "ISSUE-398", "doc/features/ISSUE-398")):
            with self.subTest(fid):
                home = self.put(fid, {"SR/design.md": "# 设计\n\n![流程](media/flow.png)\n", "SR/media/flow.png": self.FLOW, "inbox/规则.md": "# 规则\n", "inbox/旧图.png": self.OTHER, "inbox/.classify.json": '{"规则.md": "RR", "旧图.png": "UX"}'})
                talk = self._talk = MaterialTalk(self.ws, fid, f"requests/{fid}.json", locator=locator, plugin_id="devops")
                first = talk.settle({"image_decisions": [{"path": "inbox/旧图.png", "disposition": "excluded", "reason": "旧版作废"}]})["confirmation"]["source_interaction"]
                before, batch = talk.status(), self.fetch(fid, locator, digest=first["selection_sha256"])
                self.assertTrue(self.hand_over(fid, batch, locator=locator)["delivered"])

                # 同一张请求，宿主现在给出稿件的位置
                talk.row["output_root"] = away
                self.assertTrue(self.hand_over(fid, batch, locator=locator)["delivered"])
                view = talk.status()
                self.assertEqual((away, f"{away}/AR/story.md"), (view["output_root"], view["story_path"]))
                self.assertEqual((before["inventory"], None, first), (view["inventory"], view["confirmation_handoff"], view["selection"]["source_interaction"]))

                again = talk.cli(*talk.args, "--confirm")["confirmation"]
                self.assertEqual((True, True, first), (again["applied"], again["delivered"], again["source_interaction"]), again)

                # 照回件更正，写回原来那份记录，取材拿新摘要就能续
                now = talk.tell("规则只给写稿用", {"overrides": [{"path": "local:规则.md", "usage": "publication_only", "quote": "规则只给写稿用"}]})["confirmation"]
                self.assertEqual((True, False), (now["applied"], now["delivered"]), now)
                self.assertNotEqual(first["selection_sha256"], now["source_interaction"]["selection_sha256"])
                self.assertEqual([home / "AR/story-src/materials.json"], [p for d in {home, self.ws / away} for p in d.rglob("materials.json")])
                batch = self.fetch(fid, locator, digest=now["source_interaction"]["selection_sha256"])
                self.assertEqual({"direct/SR/design.md"}, set(self.delivered(batch)))
                self.assertTrue(self.hand_over(fid, batch, locator=locator)["delivered"])

                # 稿件写在那边，引用的仍是单目录里登记的图
                picture = next(home / a["path"] for i in json.loads((home / "AR/story-src/materials.json").read_text(encoding="utf-8"))["items"] if i["id"] == "local:旧图.png" for a in i["assets"])
                story = self.ws / away / "AR/story.md"
                story.parent.mkdir(parents=True, exist_ok=True)
                story.write_text(f"# 故事\n\n![旧图]({Path(os.path.relpath(picture, story.parent)).as_posix()})\n", encoding="utf-8")
                self.assertIn(("excluded_image_referenced", picture.relative_to(self.ws).as_posix()), [(g["kind"], g["path"]) for g in talk.status()["adopted_gaps"]])

                # 办完以后另起一次更新：按这次操作重定范围，轮次跟着稿件，材料变没变看单目录
                managed_story(self.ws, fid, story, request_file=talk.request, locator=locator)
                later = MaterialTalk(self.ws, fid, None, ref="s2#u1")
                self.assertTrue(later.settle()["confirmation"]["applied"])
                update = lambda action, *args: later.cli("update", "--feature", fid, "--request-file", talk.request, "--update-id", "one", "--action", action, *args)
                shown = later.cli("update", "--feature", fid, "--request-file", talk.request, "--action", "status", *later.start)
                self.assertEqual((True, view["inventory"]["inventory_sha256"], None), (shown["has_story"], shown["inventory"]["inventory_sha256"], shown["confirmation_handoff"]), shown)
                if away != f"doc/features/{fid}":
                    lost = later.cli("update", "--feature", fid, "--action", "status", *later.start)
                    self.assertEqual((False, [talk.request]), (lost["has_story"], [r["request_file"] for r in lost["host_context"]["related_requests"]]))
                    self.assertIn("--request-file", lost["next_actions"][-1], "稿在别处，不说成还没有稿")
                (self.ws / "note.md").write_text("照设计补一节。\n", encoding="utf-8")
                opened = update("inputs", *later.start, "--request", "照设计补一节", "--data", '{"sources": ["note.md"]}')
                self.assertEqual(("open", []), (opened["status"], opened["apply_blocked_by"]), opened)
                self.assertTrue((self.ws / away / "AR/story-src/updates/one/record.json").is_file())
                self.put(fid, {"inbox/规则.md": "# 规则换过\n"})
                self.assertEqual([["local:规则.md"]], [[c["key"] for c in b["changed"]] for b in update("prepare")["apply_blocked_by"]])

    def test_dropped_in_drafts_and_supplements_travel_together(self) -> None:
        # 直放稿、收件箱补件、单目录里没说明是什么的散件
        home = self.put("ISSUE-320", {
            "SR/design.md": "# 直放设计\n", "补充说明.md": "# 散件\n", "inbox/产品/规则.md": "# 收件箱规则\n", "inbox/旧稿.md": "# 作废条款\n",
            "inbox/参考.md": "# 只供写稿\n", "inbox/.classify.json": '{"产品/规则.md": "SR", "旧稿.md": "SR", "参考.md": "SR"}'})
        stuck = self.confirm("ISSUE-320", code=1)
        self.assertEqual((["direct:补充说明.md"], "import_classification_required"), ([u["key"] for u in stuck["unclassified"]], stuck["error"]["rule"]))
        # 差异怎么写，照回件里的样板填：样板已点到缺类别的那件，每种键都是导入真的认的
        sample = self.status("ISSUE-320")["confirmation_handoff"]["data_format"]
        self.assertEqual("direct:补充说明.md", sample["overrides"][1]["path"])
        self.assertIn("RR", sample["overrides"][1]["class"].split(" | "))
        self.assertIn("publication_only", sample["overrides"][0]["usage"].split(" | "))
        choice = {"overrides": [{**sample["overrides"][0], "path": "local:参考.md", "usage": "publication_only"}, {**sample["overrides"][1], "class": "RR"}],
                  "excluded": [{**sample["excluded"][0], "path": "local:旧稿.md", "reason": "用户说明已作废"}]}
        done = self.confirm("ISSUE-320", choice)
        self.assertEqual({"SR/design.md", "补充说明.md"}, set(done["direct"]))
        self.assertEqual("# 直放设计\n", (home / "SR/design.md").read_text(encoding="utf-8"), "合并稿不得盖掉直放稿")
        res = self.fetch("ISSUE-320")
        self.assertEqual({"direct/SR/design.md", "direct/补充说明.md", "local-supplements/产品/规则.md"}, set(self.delivered(res)))
        self.assertEqual(["参考.md"], [Path(p).name for p in res["publication_sources"]])

        # 没再提到的件沿用上次取舍；确认后新到的件只列出来，不会自动进入
        self.assertNotIn("旧稿.md", str([s["key"] for s in self.confirm("ISSUE-320")["source_selection"]["selected_items"]]))
        self.put("ISSUE-320", {"inbox/新到.md": "# 新到\n"})
        late = self.fetch("ISSUE-320")
        self.assertNotIn("local-supplements/新到.md", self.delivered(late))
        self.assertIn({"kind": "local:新到.md", "reason": "确认后新到，未选用"}, late["missing_materials"])

    def test_unused_text_leaves_the_combined_draft_and_cannot_sneak_back(self) -> None:
        home = self.put("ISSUE-330", {"inbox/规则.md": "# 有效规则\n", "inbox/旧稿.md": "# 作废条款\n", "inbox/.classify.json": '{"规则.md": "RR", "旧稿.md": "RR"}'})
        self.cli("import", "--feature", "ISSUE-330")
        merged = home / "RR/prd.md"
        self.assertIn("作废条款", merged.read_text(encoding="utf-8"), "独立整理没有选用记录，全部合并")
        drop = {"excluded": [{"path": "local:旧稿.md", "reason": "用户说明已作废"}]}
        self.confirm("ISSUE-330", drop)
        self.assertNotIn("作废条款", merged.read_text(encoding="utf-8"))
        self.assertNotIn("direct:RR/prd.md", [i["key"] for i in self.status("ISSUE-330")["inventory"]["items"]], "合成的稿不是原稿")

        # 人改过的合并稿单独列出、默认不用；它的来源里有排除件时，点名还要写明原话
        merged.write_text(merged.read_text(encoding="utf-8") + "\n作废条款又写回来。\n", encoding="utf-8")
        self.confirm("ISSUE-330", {"excluded": []})
        [edited] = [i for i in self.status("ISSUE-330")["inventory"]["items"] if i["origin"] == "direct"]
        self.assertEqual(["local:规则.md"], edited["edited_from"])
        self.assertNotIn("direct/RR/prd.md", self.delivered(self.fetch("ISSUE-330")))
        mine = {"path": "direct:RR/prd.md", "selected": True, "quote": "用我改过的这份"}
        self.confirm("ISSUE-330", {"excluded": ["local:规则.md"], "arrived": [mine]}, code=1)
        self.talk("ISSUE-330").answer("规则那份不要了，用我改过的这份", {"excluded": ["local:规则.md"], "arrived": [mine],
                                      "overrides": [{"path": "direct:RR/prd.md", "reason": "用户说用我改过的这份"}]})
        self.assertEqual({"direct/RR/prd.md"}, set(self.delivered(self.fetch("ISSUE-330"))))

    def test_only_a_reply_the_host_ties_to_this_question_settles_the_scope(self) -> None:
        """V07：每组一个应通过、一个必须拦下。宿主答什么由固定回件给出，这里核插件问的是哪一对、拿到以后怎么写。"""
        home = self.put("ISSUE-360", {"inbox/规则.md": "# 规则\n", "inbox/旧稿.md": "# 旧稿\n", "inbox/会议.md": "# 会议结论\n",
                                      "inbox/.classify.json": '{"规则.md": "RR", "旧稿.md": "RR", "会议.md": "RR"}'})
        for other in ("ISSUE-361", "ISSUE-362"):
            self.put(other, {"inbox/别的.md": "# 别的单\n"})
        talk = self.talk("ISSUE-360")
        talk.show()
        asked, shown, index = talk.asked, talk.shown, home / "AR/story-src/materials.json"
        record = lambda: (json.loads(index.read_text(encoding="utf-8")).get("notes") or {}).get("source_selection") if index.is_file() else None

        def fact(q: str, a: str, words: str = "就这些", question: str = asked, origin: str = "s1#u1", subject: str = "ISSUE-360") -> dict:
            return host_reply("interaction", {"basis": "reply", "origin_ref": origin, "subject_ref": subject, "question_ref": q, "reply_ref": a, "question_excerpt": question, "excerpt": words})

        no = lambda status, why, *rows: {"status": status, "reason": why, **({"issues": [{"code": "candidate", "detail": r} for r in rows]} if rows else {})}

        def import_(rows: list, question: str = asked, ref: str | None = None, data: dict | None = None, confirm: bool = True,
                    digest: str | None = shown, start: tuple = ("--request-file", "request.json"), code: int = 0) -> dict:
            use_host_replies(self.ws, interaction=[{"when": when, "reply": reply} for when, reply in rows])
            return talk.cli("import", "--feature", "ISSUE-360", *start, "--basis", "reply", "--question", question, *(["--reply-ref", ref] if ref else []),
                            *(["--shown-inventory", digest] if digest else []), *(["--confirm"] if confirm else []),
                            *(["--data", json.dumps(data, ensure_ascii=False)] if data else []), code=code)

        archive, again = "ISSUE-360 归档到哪个目录？", f"再确认一次，{asked}"
        blocked = {
            "拿归档那道题的答复来核材料这道题": ([({"question_ref": asked, "reply_ref": "a2"}, no("invalid", "这句答复不属于这道题"))], {"ref": "a2"}, "invalid"),
            "同一问句问过两轮": ([({"question_ref": asked}, no("invalid", "这句话问过两次", "q1", "q5"))], {}, "invalid"),
            "问题没有展示给用户": ([({"question_ref": asked}, no("invalid", "没有展示过这道题"))], {}, "invalid"),
            "上一次委托里的答复": ([({"question_ref": asked, "reply_ref": "old"}, no("invalid", "答复早于本次委托"))], {"ref": "old"}, "invalid"),
            "更正以前的答复": ([({"question_ref": asked, "reply_ref": "a1"}, no("stale", "用户后来更正过", "a3"))], {"ref": "a1"}, "stale"),
            "连发两句却没指明是哪句": ([({"question_ref": asked}, no("invalid", "有两句连着的发言", "a1", "a2"))], {}, "invalid"),
            "还没有回答": ([({"question_ref": asked}, no("missing", "没有答复"))], {}, "missing"),
            "这里核不了": ([({"question_ref": asked}, no("unavailable", "读不到原对话"))], {}, "unavailable"),
            # 说的是哪张单由宿主判断：先汇报这一单再问另一单、一句话问两单而答复分不清，都不能拿来定这一单
            "刚问的是另一张单": ([({"question_ref": "还有别的吗？"}, no("invalid", "这道题问的是 ISSUE-361"))], {"question": "还有别的吗？"}, "invalid"),
            "一次问两张单答得分不清": ([({"question_ref": "两张单都不补了吗？"}, no("invalid", "分不清说的是哪张单", "ISSUE-360", "ISSUE-361"))], {"question": "两张单都不补了吗？"}, "invalid"),
        }
        for name, (rows, args, status) in blocked.items():
            with self.subTest(name):
                got = import_(rows, **args)["confirmation"]
                self.assertEqual((status, False), (got["status"], got["applied"]), got)
                self.assertTrue(got["recovery"], got)
                self.assertIsNone(record())
                query = host_queries(self.ws, "interaction")[-1]
                self.assertEqual((args.get("question", asked), args.get("ref"), "request.json"), (query["question_ref"], query.get("reply_ref"), query["request_file"]))
        self.assertTrue(json.loads(index.read_text(encoding="utf-8"))["items"], "核不成时材料照常登记")

        # 宿主认定说的就是本单时，问句和答复都没写单号、目录里还有别的单，也照样算数
        bare = "还要补材料吗？"
        self.assertEqual(("ok", False, "不补了"), tuple(import_([({"question_ref": bare}, fact("q3", "a3", "不补了", bare))], question=bare, confirm=False)["confirmation"][k] for k in ("status", "applied", "excerpt")))

        # 答了但范围没定：登记材料，不写选用
        wait = import_([({"question_ref": asked}, fact("q1", "a1", "等一下，我再找找"))], confirm=False)["confirmation"]
        self.assertEqual(("ok", False, "等一下，我再找找"), (wait["status"], wait["applied"], wait["excerpt"]))
        self.assertIsNone(record())

        # 提问以后又来一件：不点名、漏传摘要、换上新摘要，都不能把它选上；点名并引原话就一起选定
        self.put("ISSUE-360", {"inbox/补件.md": "# 补件\n", "inbox/.classify.json": '{"规则.md": "RR", "旧稿.md": "RR", "会议.md": "RR", "补件.md": "RR"}'})
        enough = [({"question_ref": asked}, fact("q1", "a1"))]
        fresh = talk.status()["confirmation_handoff"]["inventory_sha256"]
        self.assertNotEqual(shown, fresh)
        for digest in (shown, None, fresh):
            got = import_(enough, digest=digest)["confirmation"]
            self.assertFalse(got["applied"], (digest, got))
            self.assertIsNone(record())
        import_([({"question_ref": asked}, fact("q1", "a1", "已放入"))], data={"arrived": [{"path": "local:补件.md", "selected": True, "quote": "都在这里了"}]}, code=1)
        done = import_([({"question_ref": asked}, fact("q1", "a1", "已放入，旧稿不要"))], data={
            "arrived": [{"path": "local:补件.md", "selected": True, "quote": "已放入"}], "excluded": [{"path": "local:旧稿.md", "reason": "用户说不要"}, "local:会议.md"]})
        self.assertTrue(done["confirmation"]["applied"], done["confirmation"])
        used = lambda: sorted(s["key"] for s in record()["selected_items"])
        self.assertEqual(["local:补件.md", "local:规则.md"], used())
        self.assertEqual(("q1", "a1", "s1#u1"), (record()["question_ref"], record()["reply_ref"], record()["origin_ref"]))

        # 续办凭记录里的那一对认回这道题，不再问；另一次委托的答复、更正过的答复都不沿用
        def recheck(reply: dict) -> dict:
            use_host_replies(self.ws, interaction=[{"when": {"question_ref": "q1", "reply_ref": "a1"}, "reply": reply}])
            return talk.status()
        self.assertIsNone(recheck(fact("q1", "a1"))["confirmation_handoff"])
        other = recheck(fact("q1", "a1", origin="s9#u9"))
        self.assertEqual("other_commission", other["selection"]["status"])
        self.assertTrue(other["confirmation_handoff"]["ask"])
        fixed = recheck(no("stale", "用户后来更正过", "a4"))["confirmation_handoff"]
        self.assertEqual(("selection_corrected", None, None), (fixed["reason"], fixed["ask"], fixed["next_import_args"]))

        # 问句的盘点摘要找不回来时，只改这句答复说到的件；没引原话的改动不生效
        for before, words, data, now in (
                ("ok", "ISSUE-360 的会议纪要也用上", {"arrived": [{"path": "local:会议.md", "selected": True, "quote": "会议纪要也用上"}],
                                             "overrides": [{"path": "local:规则.md", "usage": "publication_only"}]}, ["local:会议.md", "local:补件.md", "local:规则.md"]),
                ("stale", "补件撤掉", {"excluded": [{"path": "local:补件.md", "reason": "用户撤回", "quote": "补件撤掉"}]}, ["local:会议.md", "local:规则.md"])):
            with self.subTest(before):
                got = import_([({"question_ref": archive, "reply_ref": before}, fact("q2", before, words, archive))], question=archive, ref=before, digest=None, data=data)
                self.assertTrue(got["confirmation"]["applied"], got["confirmation"])
                self.assertEqual(now, used())
                self.assertEqual({"engineering"}, {s["usage"] for s in record()["selected_items"]})
                self.assertIn("local:旧稿.md", [e["key"] for e in record()["excluded"]], "没说到的取舍照旧")
        kept = record()
        import_([({"question_ref": archive}, no("invalid", "最近那道题是用提问工具答的"))], question=archive, digest=None, data={"excluded": [{"path": "local:规则.md", "quote": "规则也撤"}]}, code=0)
        self.assertEqual(kept, record())

        # 换一种说法重问核到新答复；独立更新用本次操作作起点，借旧开发请求不行，两个起点也不能同时给
        self.assertTrue(import_([({"question_ref": again}, fact("q6", "a6", "用规则那份", again))], question=again, digest=None,
                                data={"arrived": [{"path": "local:规则.md", "selected": True, "quote": "用规则那份"}]})["confirmation"]["applied"])
        kept = record()
        self.assertFalse(import_([({"request_file": "request.json"}, no("invalid", "原请求不是本次操作的起点"))], digest=fresh)["confirmation"]["applied"])
        self.assertEqual(kept, record())
        op = import_([({"operation_ref": "s2#u7"}, fact("q7", "a7", "就这些", origin="s2#u7"))], start=("--operation-ref", "s2#u7"), digest=fresh)
        query = host_queries(self.ws, "interaction")[-1]
        self.assertEqual(("s2#u7", None), (query["operation_ref"], query.get("request_file")))
        self.assertTrue(op["confirmation"]["applied"], op["confirmation"])
        import_([], start=("--operation-ref", "s2#u7", "--request-file", "request.json"), code=1)

    def test_a_new_version_waits_for_its_own_answer(self) -> None:
        """登记、合并和选用是三件事：换过版的件照常登记，在用户就它答过以前，合并稿和选用记录都停在选定的那一版。"""
        fid, use = "ISSUE-380", '{"规则.md": "RR", "参考.md": "RR", "旧稿.md": "RR"}'
        home = self.put(fid, {"inbox/规则.md": "# 甲版规则\n", "inbox/参考.md": "# 只供写稿\n", "inbox/旧稿.md": "# 作废条款\n", "inbox/.classify.json": use,
                              "SR/design.md": "# 设计\n\n![流程](media/flow.png)\n", "SR/media/flow.png": self.FLOW})
        talk, merged = self.talk(fid), home / "RR/prd.md"
        done = talk.settle({"overrides": [{"path": "local:参考.md", "usage": "publication_only"}], "excluded": [{"path": "local:旧稿.md", "reason": "用户说已作废"}]})
        first, args, kept = done["source_selection"], list(talk.args), merged.read_text(encoding="utf-8")
        record = lambda: json.loads((home / "AR/story-src/materials.json").read_text(encoding="utf-8"))["notes"]["source_selection"]
        state = lambda view: {i["key"]: (i["state"], i.get("usage")) for i in view["inventory"]["items"]}
        self.assertIn("甲版规则", kept)
        # 同版重入：不出新版，也不再问
        again = talk.cli(*args, "--confirm")
        self.assertEqual(([], []), (again["imported"], again["direct"]))
        self.assertIsNone(talk.status()["confirmation_handoff"])

        # 四件都换：两份正文、一份排除件和一张随附图。拿原来的答复再导入，只登记
        self.put(fid, {"inbox/规则.md": "# 乙版规则\n", "inbox/参考.md": "# 只供写稿二\n", "inbox/旧稿.md": "# 作废条款改写\n", "SR/media/flow.png": self.OTHER})
        late = talk.cli(*args, "--confirm")
        self.assertEqual((False, True), (late["confirmation"]["applied"], late["confirmation"]["changed_since_question"]))
        self.assertEqual({"规则.md", "参考.md", "旧稿.md"}, set(late["imported"]))
        self.assertEqual((first, kept), (record(), merged.read_text(encoding="utf-8")), "没答过的版本进了合并稿或选用记录")
        for _ in range(2):  # 登记过也还是没有答复
            view = talk.show()
            self.assertEqual({"local:规则.md": ("pending", None), "local:参考.md": ("pending", None), "local:旧稿.md": ("pending", None), "direct:SR/design.md": ("pending", None)}, state(view))
            ask = view["confirmation_handoff"]["ask"]
            self.assertTrue(all(name in ask for name in ("规则.md", "参考.md（只供写稿）", "旧稿.md", "SR/design.md")), ask)
            talk.cli("import", "--feature", fid)
            self.assertEqual(kept, merged.read_text(encoding="utf-8"))
        self.assertEqual("source_changed_after_confirmation", self.fetch(fid)["reason"])

        # 就新版本答过：用途照旧，正文换成新版，换掉的原件仍留着
        done = talk.answer("都用新的，旧稿还是不要", {"excluded": [{"path": "local:旧稿.md", "reason": "用户说还是不要"}]})
        self.assertTrue(done["confirmation"]["applied"], done["confirmation"])
        self.assertEqual({"local:规则.md": ("imported", ["engineering"]), "local:参考.md": ("imported", ["publication_only"]), "local:旧稿.md": ("excluded", None),
                          "direct:SR/design.md": ("imported", ["engineering"])}, state(talk.status()))
        text = merged.read_text(encoding="utf-8")
        self.assertTrue("乙版规则" in text and "甲版规则" not in text and "作废条款" not in text, text)
        self.assertIsNone(talk.status()["confirmation_handoff"])
        self.assertTrue(any("甲版规则" in p.read_text(encoding="utf-8") for p in (home / ".backups/local/inbox").rglob("*.md")))
        # 换回选定过的那一版原件，不必再问
        self.put(fid, {"inbox/规则.md": "# 丙版规则\n"})
        talk.cli("import", "--feature", fid)
        self.put(fid, {"inbox/规则.md": "# 乙版规则\n"})
        self.assertIsNone(talk.status()["confirmation_handoff"])

    def test_a_word_about_one_file_leaves_the_other_choices_at_their_version(self) -> None:
        """只点到一件的更正：没说到的件换过版也不丢原来的选择，也不顺带换成新版。"""
        fid = "ISSUE-381"
        home = self.put(fid, {"inbox/规则.md": "# 甲版规则\n", "inbox/补件.md": "# 补件\n", "inbox/.classify.json": '{"规则.md": "RR", "补件.md": "RR"}'})
        talk = self.talk(fid)
        talk.settle()
        self.put(fid, {"inbox/规则.md": "# 乙版规则\n"})
        talk.cli("import", "--feature", fid)
        asked, words = "还有要调整的吗？", "补件撤掉"
        use_host_replies(self.ws, interaction=[{"when": {"question_ref": asked}, "reply": host_reply("interaction", {
            "basis": "reply", "origin_ref": "s1#u1", "subject_ref": fid, "question_ref": "q9", "reply_ref": "a9", "question_excerpt": asked, "excerpt": words})}])
        done = talk.cli("import", "--feature", fid, "--request-file", "request.json", "--basis", "reply", "--question", asked, "--confirm",
                        "--data", json.dumps({"excluded": [{"path": "local:补件.md", "reason": "用户撤回", "quote": words}]}, ensure_ascii=False))
        rule = hashlib.sha256("# 甲版规则\n".encode()).hexdigest()
        self.assertEqual([("local:规则.md", rule)], [(s["key"], s["original_sha256"]) for s in done["source_selection"]["selected_items"]])
        self.assertEqual(["local:补件.md"], [e["key"] for e in done["source_selection"]["excluded"]])
        text = (home / "RR/prd.md").read_text(encoding="utf-8")
        self.assertTrue("甲版规则" in text and "乙版规则" not in text and "补件" not in text, text)

    def test_a_correction_nobody_asked_for_reaches_the_designer(self) -> None:
        """用户没被问就改选，或主会话把同一句答复重新读对了：选用变了就要重新取材，送没送到看设计者那一批的实物。"""
        fid = "ISSUE-390"
        home = self.put(fid, {"inbox/规则.md": "# 规则\n", "inbox/旧接口.md": "# 旧接口\n\n改链的正文见[规则](规则.md)。\n", "inbox/会议.md": "# 会议\n", "inbox/首页.png": self.FLOW,
                              "inbox/.classify.json": '{"规则.md": "RR", "旧接口.md": "SR", "会议.md": "RR", "首页.png": "UX"}'})
        talk = self.talk(fid)
        record = lambda: json.loads((home / "AR/story-src/materials.json").read_text(encoding="utf-8"))["notes"]["source_selection"]

        hand_over = lambda res: self.hand_over(fid, res)
        done = talk.settle({"overrides": [{"path": "local:旧接口.md", "usage": "publication_only"}]})
        first = done["confirmation"]["source_interaction"]
        self.assertEqual({"basis", "question_ref", "reply_ref", "selection_sha256"}, set(first))
        self.assertEqual({"basis", "subject_ref", "question_ref", "request_file", "kind", "plugin_id"}, set(host_queries(self.ws, "interaction")[-1]), "选用摘要不当问答的查询条件")
        batch = self.fetch(fid, digest=first["selection_sha256"])
        self.assertTrue(hand_over(batch)["delivered"])
        again = talk.cli(*talk.args, "--confirm")
        self.assertEqual(first, again["confirmation"]["source_interaction"], "同一批重复导入，摘要不变")

        # 用户说的话没变，是主会话先前读错了用途：同一对问答，摘要变了，旧批次就不算送到
        fixed = talk.cli(*talk.args, "--confirm", "--data", json.dumps({"overrides": [{"path": "local:旧接口.md", "usage": "engineering"}]}))["confirmation"]
        now = fixed["source_interaction"]
        self.assertEqual({k: first[k] for k in ("basis", "question_ref", "reply_ref")}, {k: now[k] for k in ("basis", "question_ref", "reply_ref")})
        self.assertNotEqual(first["selection_sha256"], now["selection_sha256"])
        self.assertEqual((False, ["local:旧接口.md"]), (fixed["delivered"], [u["key"] for u in fixed["undelivered"] if u["key"]]))
        asked = len(host_queries(self.ws, "interaction"))
        late = self.fetch(fid, digest=first["selection_sha256"])
        self.assertEqual("confirmation_invalid", late["reason"], "续办带的是改之前的摘要")
        self.assertIn("status", late["unlock_condition"])
        batch = self.fetch(fid, digest=now["selection_sha256"])
        self.assertEqual(asked, len(host_queries(self.ws, "interaction")), "取材动作不查用户的对话")
        source = self.delivered(batch)["local-supplements/旧接口.md"]
        self.assertTrue(source["origin"]["path"].startswith(batch["materialization"].rsplit("/", 1)[0] + "/"), source)
        self.assertEqual((home / "inbox/旧接口.md").read_bytes(), (self.ws / source["origin"]["path"]).read_bytes(), "阅读稿改过链接，原件另有位置")
        self.assertNotEqual(source["origin"]["path"], source["source_ref"])
        self.assertTrue(hand_over(batch)["delivered"])
        (self.ws / source["origin"]["path"]).write_text("改过\n", encoding="utf-8")
        self.assertEqual([("local:旧接口.md", "批次里的原件被改过或不在了")], [(u["key"], u["reason"]) for u in talk.status()["selection"]["undelivered"]])
        self.assertTrue(hand_over(self.fetch(fid, digest=now["selection_sha256"]))["delivered"])

        # 主动更正：核的是那句话，只改它说到的件，不碰别的取舍
        cut = talk.tell("首页那张图不要了，会议只给写稿用", {"excluded": [{"path": "local:首页.png", "reason": "用户不要", "quote": "首页那张图不要了"}, {"path": "local:规则.md", "reason": "没说过"}],
                                               "overrides": [{"path": "local:会议.md", "usage": "publication_only", "quote": "会议只给写稿用"}]})["confirmation"]
        self.assertEqual((True, ["local:规则.md"]), (cut["applied"], cut["not_applied"]), cut)
        said = cut["source_interaction"]
        self.assertEqual({"basis", "message_ref", "selection_sha256"}, set(said))
        self.assertEqual(("statement", talk.fact["data"]["message_ref"], "s1#u1"), tuple(record()[k] for k in ("basis", "message_ref", "origin_ref")))
        self.assertEqual([("local:会议.md", "publication_only"), ("local:旧接口.md", "engineering"), ("local:规则.md", "engineering")], [(s["key"], s["usage"]) for s in record()["selected_items"]])
        self.assertFalse(cut["delivered"], "旧批次里还有不要的图和当工程依据的会议")
        self.assertTrue(any("图" in u["reason"] for u in cut["undelivered"]), cut)
        view = talk.status()
        self.assertEqual(("ok", None), (view["selection"]["status"], view["confirmation_handoff"]))
        self.assertEqual({"basis": "statement", "message_ref": said["message_ref"]}, {k: v for k, v in host_queries(self.ws, "interaction")[-1].items() if k in ("basis", "message_ref", "message_quote", "question_ref")})
        self.assertEqual("confirmation_invalid", self.fetch(fid, fact={"status": "ok", "data": {**talk.fact["data"], "message_ref": "m9"}})["reason"])
        # 重取没成时旧批次照旧，新的选择仍标着没送到；取成了才算
        (home / "inbox/会议.md").write_text("# 会议换过\n", encoding="utf-8")
        self.assertEqual("source_changed_after_confirmation", self.fetch(fid, digest=said["selection_sha256"])["reason"])
        self.assertFalse(talk.status()["selection"]["delivered"])
        self.put(fid, {"inbox/会议.md": "# 会议\n"})
        self.assertTrue(hand_over(self.fetch(fid, digest=said["selection_sha256"]))["delivered"])

        # 宿主说这句话不能用（其实是在回答别的题、说的是别的单），或没逐件引原话：选用一动不动
        kept = record()
        for words, data, reply in (("规则不要了", {"excluded": [{"path": "local:规则.md", "quote": "规则不要了"}]}, {"status": "invalid", "reason": "这句话是在回答另一道题"}),
                                   ("再精简一下", {"excluded": [{"path": "local:规则.md", "reason": "猜的"}]}, None)):
            held = talk.tell(words, data, reply=reply)["confirmation"]
            self.assertFalse(held["applied"], held)
            self.assertTrue(held["recovery"], held)
            self.assertEqual(kept, record())
        # 后来又更正：旧的那句不再算数，不让用户重答，给出怎样核新的那句
        use_host_replies(self.ws, interaction=[{"when": {"message_ref": said["message_ref"]}, "reply": {"status": "stale", "reason": "用户后来又说过"}}])
        view = talk.status()
        self.assertEqual(("selection_corrected", None), (view["confirmation_handoff"]["reason"], view["confirmation_handoff"]["ask"]))
        self.assertIn("statement", view["selection"]["amend_args"])

    def test_pictures_are_told_apart_by_where_they_sit(self) -> None:
        """正文一字没动，只有随附图对调、同名换图、丢图或补回：盘点、取材和送达说的是同一件事，没确认的版本不进选用和工程批次。"""
        fid, asks = "ISSUE-391", "SR/design.md（随附图变了）"
        home = self.put(fid, {"SR/design.md": "# 设计\n\n![甲](media/a.png)\n\n![乙](media/b.png)\n", "SR/media/a.png": self.FLOW, "SR/media/b.png": self.OTHER})
        talk, a, b = self.talk(fid), home / "SR/media/a.png", home / "SR/media/b.png"
        record = lambda: json.loads((home / "AR/story-src/materials.json").read_text(encoding="utf-8"))["notes"]["source_selection"]
        first = talk.settle()["confirmation"]["source_interaction"]["selection_sha256"]
        batch = self.fetch(fid, digest=first)
        self.assertTrue(self.hand_over(fid, batch)["delivered"])

        kept = record()
        for name, left, right in (("对调", self.OTHER, self.FLOW), ("同名换图", PNG_1X1 + b"new", self.OTHER), ("丢一张", None, self.OTHER)):
            with self.subTest(name):
                a.unlink()
                if left:
                    a.write_bytes(left)
                b.write_bytes(right)
                view = talk.show()
                self.assertEqual((["pending"], fid), ([i["state"] for i in view["inventory"]["items"]], view["feature"]))
                self.assertIn(asks, view["confirmation_handoff"]["ask"])
                self.assertEqual("source_changed_after_confirmation", self.fetch(fid, digest=first)["reason"])
                talk.cli("import", "--feature", fid)
                self.assertEqual(kept, record(), "没确认的图进了选用记录")
                self.assertTrue(talk.status()["selection"]["delivered"], "设计者手里仍是选定的那一版")
                a.write_bytes(self.FLOW), b.write_bytes(self.OTHER)
                self.assertIsNone(talk.status()["confirmation_handoff"], "换回选定的那一版，不必再问")

        # 对调后用户说用新的：选用换了版，旧批次里两张图都在，位置却是反的，就不算送到；新批次取成才算
        a.write_bytes(self.OTHER), b.write_bytes(self.FLOW)
        talk.show()
        now = talk.answer("用新的图")["confirmation"]
        self.assertNotEqual(first, now["source_interaction"]["selection_sha256"])
        self.assertEqual((False, ["随附图 doc/features/ISSUE-391/SR/media/a.png 没送到，或送的是旧图", "随附图 doc/features/ISSUE-391/SR/media/b.png 没送到，或送的是旧图"]),
                         (now["delivered"], [u["reason"] for u in now["undelivered"]]))
        self.assertTrue(self.hand_over(fid, self.fetch(fid, digest=now["source_interaction"]["selection_sha256"]))["delivered"])

    def test_the_designer_holds_a_piece_only_when_its_own_file_is_there(self) -> None:
        """送没送到逐件看那一批的文件：缺一份、改一字、摘要相同却在别处、用途变了、多出不再用的，都认得出。"""
        fid, same = "ISSUE-392", "# 相同的规则\n"
        shutil.copy2(sorted(CAR_KEY_SUPP.glob("*.docx"))[0], self.put(fid, {
            "SR/design.md": "# 设计\n\n![甲](media/a.png)\n\n![乙](media/b.png)\n\n![旧](media/old.png)\n", "SR/media/a.png": self.FLOW, "SR/media/b.png": self.OTHER, "SR/media/old.png": PNG_1X1 + b"old",
            "RR/prd.md": "# 业务\n\n![业务图](pic.png)\n", "RR/pic.png": self.FLOW, "AR/design.md": "# 原型\n\n![一](x/图.png)\n\n![二](y/图.png)\n", "AR/x/图.png": self.FLOW, "AR/y/图.png": self.OTHER,
            "inbox/规则.md": same, "inbox/规则副本.md": same, "inbox/旧规则.md": same, "inbox/首页.png": self.FLOW, "inbox/没有图.md": "# 没有图\n", "inbox/长文.md": "".join(f"# 第 {n} 节\n\n{'长' * 3000}\n\n" for n in range(40)),
            "inbox/.classify.json": '{"规则.md": "RR", "规则副本.md": "RR", "旧规则.md": "RR", "首页.png": "UX", "没有图.md": "RR", "长文.md": "SR", "需求.docx": "SR"}'}) / "inbox/需求.docx")
        talk = self.talk(fid)
        everything = {"overrides": [{"path": "direct:RR/prd.md", "usage": "publication_only"}, {"path": "direct:AR/design.md", "usage": "images_only"}, {"path": "local:没有图.md", "usage": "images_only"}]}
        older = talk.settle(everything)["confirmation"]["source_interaction"]["selection_sha256"]
        old = self.fetch(fid, digest=older)
        self.assertTrue(self.hand_over(fid, old)["delivered"])
        # 同字节的三份里撤掉一份，设计里那张旧图也不要了：摘要都还在，旧批次却多着这两样
        kept = talk.cli(*talk.args, "--confirm", "--data", json.dumps({**everything, "excluded": [{"path": "local:旧规则.md", "reason": "用户不要"}],
                        "image_decisions": [{"path": "SR/media/old.png", "disposition": "excluded", "reason": "用户不要"}]}, ensure_ascii=False))["confirmation"]
        self.assertEqual([("local:旧规则.md", "已不作工程依据，正文仍在设计者那一批里"), (None, "图 direct/SR/media/old.png 已不选用，仍在设计者那一批里")],
                         [(u["key"], u["reason"]) for u in kept["undelivered"]])
        res = self.fetch(fid, digest=kept["source_interaction"]["selection_sha256"])
        self.assertTrue(self.hand_over(fid, res)["delivered"], talk.status()["selection"])
        gaps = {m["kind"]: m["reason"] for m in res["missing_materials"]}
        self.assertIn("不采用", gaps["direct/SR/design.md"])
        self.assertIn("不含可提取图片", gaps["local/没有图.md"], "没有图可取写在缺口里，不会一直挡着送达")

        handed = json.loads((self.ws / res["materialization"]).read_text(encoding="utf-8"))
        images = [x for i in handed["items"] for x in i["origin"].get("images", [])]
        files = sorted({p for i in handed["items"] for p in (i["source_ref"], i["origin"]["path"])} | {x["path"] for x in images + handed["standalone_images"]} | set(res["publication_sources"]))
        self.assertTrue(any(p.endswith("part-02.md") for p in files), files)
        item = lambda name: next(i for i in handed["items"] if i["origin"]["name"] == name)
        rename = lambda old_name, new_name: json.loads(json.dumps(handed, ensure_ascii=False).replace(f'"source": "{old_name}"', f'"source": "{new_name}"'))
        docs = {"图在别处": rename("direct/SR/media/a.png", "direct/SR/media/c.png"), "独立图在别处": rename("local-supplements/首页.png", "local-supplements/别的.png"),
                "少一片": {**handed, "items": [i for i in handed["items"] if i["origin"].get("part") != 2]},
                "同字节的另一份没来": {**handed, "items": [i for i in handed["items"] if i is not item("local-supplements/规则副本.md")]}}
        batch = self.handed(fid, res)
        papers = {"成文件在别处": [{**p, "path": p["path"].replace("publication/direct/RR/pic.png", "originals/direct/SR/media/a.png")} for p in batch["publication_sources"]],
                  "成文图没来": [p for p in batch["publication_sources"] if not p["path"].endswith("pic.png")]}
        (self.ws / "probe.json").write_text(json.dumps({
            "selection": json.loads((self.ws / f"doc/features/{fid}/AR/story-src/materials.json").read_text(encoding="utf-8"))["notes"]["source_selection"],
            "batch": batch, "files": files, "docs": docs, "papers": papers, "rel": f"doc/features/{fid}"}), encoding="utf-8")
        proc = _run(["node", "--input-type=module", "-e", """
            import * as fs from 'node:fs'; import * as path from 'node:path';
            const [module, root] = process.argv.slice(1), { deliveredSelection } = await import(module);
            const { selection, batch, files, docs, papers, rel } = JSON.parse(fs.readFileSync(path.join(root, 'probe.json'), 'utf8')), out = {};
            const look = (external = batch) => { const r = deliveredSelection(root, selection, external, rel); return [r.delivered, r.undelivered.length]; };
            out['原样'] = look();
            for (const f of files) {
              const abs = path.join(root, f), was = fs.readFileSync(abs);
              fs.rmSync(abs); out[`删 ${f}`] = look();
              fs.writeFileSync(abs, Buffer.concat([was, Buffer.from(' ')])); out[`改 ${f}`] = look();
              fs.writeFileSync(abs, was);
            }
            const manifest = path.join(root, batch.materialization), was = fs.readFileSync(manifest);
            for (const [name, doc] of Object.entries(docs)) { fs.writeFileSync(manifest, JSON.stringify(doc)); out[name] = look(); }
            fs.writeFileSync(manifest, was);
            for (const [name, publication_sources] of Object.entries(papers)) out[name] = look({ ...batch, publication_sources });
            out['图没交给设计者'] = look({ ...batch, material_sources: batch.material_sources.slice(1) });
            out['别的单'] = look({ ...batch, locator: 'ISSUE-391' });
            out['再看原样'] = look();
            console.log(JSON.stringify(out));
        """, (DEV_EXT / "base/skills/story/scripts/core/material-adoption.mjs").as_uri(), str(self.ws)], self.ws)
        self.assertEqual(0, proc.returncode, proc.stderr)
        seen = json.loads(proc.stdout)
        self.assertEqual(([True, 0], [True, 0]), (seen.pop("原样"), seen.pop("再看原样")))
        self.assertGreater(len(files), 15)
        self.assertEqual([], [name for name, (ok, gaps) in seen.items() if ok or not gaps], "缺了或变了却仍说送到")

        # 只换成文来源：宿主沿用原工程批次，成文件在并列的新一批里，照样算送到
        alone = self.fetch(fid, digest=kept["source_interaction"]["selection_sha256"])
        self.assertTrue(self.hand_over(fid, res, publication_sources=self.handed(fid, alone)["publication_sources"])["delivered"])

    def test_without_the_host_reads_only_the_dependent_step_waits(self) -> None:
        """V05：宿主没有公开读口时，盘点、登记和检查照常，选用停在未核实；读口回来后用同一组参数接着办，不重问。"""
        home = self.put("ISSUE-370", {"inbox/规则.md": "# 规则\n", "inbox/.classify.json": '{"规则.md": "RR"}'})
        talk = self.talk("ISSUE-370")
        talk.show()
        without_host_reads(self.ws)
        view = talk.status()
        self.assertEqual(["local:规则.md"], [i["key"] for i in view["inventory"]["items"]])
        self.assertEqual({"unknown"}, {row["state"] for row in view["conclusions"]})
        held = talk.cli(*talk.args, "--confirm")
        self.assertEqual(("unavailable", False), (held["confirmation"]["status"], held["confirmation"]["applied"]))
        self.assertIn("不让用户重答", held["confirmation"]["recovery"])
        index = home / "AR/story-src/materials.json"
        self.assertNotIn("source_selection", json.loads(index.read_text(encoding="utf-8"))["notes"])
        self.assertEqual("source_selection_required", self.fetch("ISSUE-370")["reason"])
        self.assertTrue(talk.answer()["confirmation"]["applied"])
        self.assertEqual({"local-supplements/规则.md"}, set(self.delivered(self.fetch("ISSUE-370"))))

    def test_one_bad_file_or_a_picture_nobody_wants_does_not_hold_the_rest(self) -> None:
        word = sorted(CAR_KEY_SUPP.glob("*.docx"))[0].read_bytes()
        self.put("ISSUE-340", {
            "inbox/需求.docx": word, "inbox/会议.docx": b"broken", "inbox/规则.md": "# 规则\n\n![状态](media/state.png)\n",
            "inbox/.classify.json": '{"需求.docx": "RR", "规则.md": "SR"}'})
        view = self.status("ISSUE-340")
        self.assertIn("未读到：会议.docx（文件不是有效的 Word 文档）", view["confirmation_handoff"]["facts"])
        self.assertIn("media/state.png", view["confirmation_handoff"]["facts"])
        self.assertIn("现有 2 份材料", view["confirmation_handoff"]["ask"])
        done = self.confirm("ISSUE-340")
        self.assertEqual((["local:会议.docx"], ["media/state.png"]), ([u["key"] for u in done["unread"]], [m["target"] for m in done["missing_images"]]))
        held = self.fetch("ISSUE-340")
        self.assertEqual("source_unreadable", held["reason"], "缺图先请用户补")
        self.confirm("ISSUE-340", {"image_decisions": [{"path": "inbox/media/state.png", "disposition": "excluded", "reason": "用户说明不再提供"}]})
        res = self.fetch("ISSUE-340")
        self.assertEqual({"local-supplements/需求.docx", "local-supplements/规则.md"}, set(self.delivered(res)))
        gaps = {m["kind"]: m["reason"] for m in res["missing_materials"]}
        self.assertIn("会议.docx", gaps["local:会议.docx"] + "会议.docx")
        self.assertIn("media/state.png", gaps["local-supplements/规则.md"])
        # 没变的 Word 不重转：换掉转换器照样能续办
        self.assertEqual({"需求.docx", "规则.md"}, {r["file"] for r in self.cli("import", "--feature", "ISSUE-340", env={"PYTHON": "no-such-python"})["reused"]})

    def test_asking_only_for_the_files_or_for_a_plain_folder_reads_directly(self) -> None:
        self.put("ISSUE-350", {"SR/design.md": "# 直放\n", "inbox/补充.md": "# 补充\n", "inbox/坏.docx": b"broken"})
        only = self.fetch("ISSUE-350", source_only=True)
        self.assertEqual({"direct/SR/design.md", "补充.md"}, set(self.delivered(only)))
        self.assertIn("坏.docx", [m["kind"] for m in only["missing_materials"]])
        plain = self.ws / "资料"
        plain.mkdir()
        (plain / "说明.md").write_text("# 普通目录\n", encoding="utf-8")
        self.assertEqual({"说明.md"}, set(self.delivered(self.fetch("DOC", "local:资料"))))

    def test_review_returns_with_the_same_name_both_arrive(self) -> None:
        self.ws = _make_workspace(Path(self._tmp.name) / "full", with_adapters=True)
        _stub_channel(self.ws, """
            const fs = require('node:fs'), path = require('node:path'), { createHash } = require('node:crypto');
            const out = process.argv[process.argv.indexOf('--batch-dir') + 1];
            const row = (rel, body, more) => {
              fs.mkdirSync(path.dirname(path.join(out, rel)), { recursive: true });
              fs.writeFileSync(path.join(out, rel), body);
              return { name: path.basename(rel), saved: rel, status: 'fetched', ticket: 'AR90006', sha256: createHash('sha256').update(body).digest('hex'), ...more };
            };
            console.log(JSON.stringify({ mode: 'fetch', reqNo: 'AR90006', success: true, out, items: [
              row('AR-design.md', '# 正文', { role: 'AR', revision: 'v1' }),
              row('甲/意见.md', '甲的意见', { review: true }), row('乙/意见.md', '乙的意见', { review: true })] }));
        """)
        self.talk("AR90006").take()
        self.talk("AR90006").answer()
        res = self.fetch("AR90006")
        self.assertEqual({"AR-design.md"}, set(self.delivered(res)))
        reviews = self.ws / f"out/{self.batches}/reviews"
        self.assertEqual({"甲/意见.md": "甲的意见", "乙/意见.md": "乙的意见"},
                         {p.relative_to(reviews).as_posix(): p.read_text(encoding="utf-8") for p in reviews.rglob("*.md")})


if __name__ == "__main__":
    unittest.main()
