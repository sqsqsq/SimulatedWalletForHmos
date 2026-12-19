"""S03 验收测试：取材即止（story-cli init）、统一 materials.acquire、原生 fetch-source.mjs 与 Maison 3.1 来源物化校验。

覆盖 S03 §5 全部完成条件：
1. car-key-sharing（system:false）：本地 2 份真实 .docx（共 4 张内嵌图片）经 materials.acquire 与 story-cli init ISSUE-206
   严格离线转换，拆出 <=256KiB 可读 .md 与 4 张独立图片，相对链接可打开、不以 .docx 容器大小充数、零 state.json / 蓝图目录、
   同名异版不覆盖；已退出 next 子命令明拒；
2. auto-topup（AR90006）：真实外部系统快照经 Maison 3.1 hook-runner.mjs -> fetch-source.mjs 拉取与物化，通过固定版 Maison 3.1
   validateRequirementSourceMaterialization 零问题校验、materialization.items 与 material_sources 路径严格互斥、
   remote_baseline 含 64 位小写 hex、不混入后续本地 supplements；
3. 300 KiB 纯文本 .md、损坏 .docx、空收件箱与越界 material_dir：均返回合法原生 waiting（reason 匹配 ^[a-z][a-z0-9_-]{0,63}$、
   unlock_condition 单行无控制字符 <=500 UTF-16），严禁截断或拼空清单伪报 success；
4. materials.mjs 的 importSources 与 resolveAdoptedMaterials 保持可用且零 state.json 依赖。
"""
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
from pathlib import Path
from urllib.parse import unquote

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "test" / "scripts"))
from ext_workspace import DEV_EXT, DEV_SOURCE, link_framework  # noqa: E402

CLI = DEV_EXT / "base" / "skills" / "story" / "scripts" / "core" / "story-cli.mjs"
FETCH_SOURCE = DEV_EXT / "base" / "hooks" / "blueprint" / "fetch-source.mjs"
MATERIALS_MJS = DEV_EXT / "base" / "skills" / "story" / "scripts" / "core" / "materials.mjs"
CAR_KEY_SUPP = REPO_ROOT / "test" / "cases" / "car-key-sharing" / "supplements"
AUTO_TOPUP_SUPP = REPO_ROOT / "test" / "cases" / "auto-topup" / "supplements"
REQ_SYS_SRC = REPO_ROOT / "test" / "requirement-system"
DEMO_ADAPTERS = REPO_ROOT / "demo" / "doc" / "extensions" / "devops" / "adapters"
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
    shutil.copytree(DEV_SOURCE / "devops", root / "doc" / "extensions" / "devops", dirs_exist_ok=True)
    if with_adapters:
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

        # 3) 原生 hook-runner.mjs -> fetch-source.mjs 本地离线取材，并通过 Maison 3.1 校验
        mat_dir = ws / "doc" / "features" / "ISSUE-206" / "external-source-local"
        mat_dir.mkdir(parents=True, exist_ok=True)
        code, res, err = _run_hook_fetch(ws, {
            "project_root": str(ws),
            "plugin_id": "devops",
            "locator": "ISSUE-206",
            "request_ref": "doc/features/ISSUE-206/request.json",
            "blueprint_id": "ISSUE-206",
            "component_id": "wallet-main",
            "material_dir": "doc/features/ISSUE-206/external-source-local",
        })
        self.assertEqual(0, code, err)
        self.assertEqual("success", res["status"], res)
        self.assertNotIn("remote_baseline", res, "本地来源不得返回 remote_baseline")
        self.assertEqual(4, len(res.get("material_sources") or []), res)
        mat_doc = json.loads((ws / res["materialization"]).read_text(encoding="utf-8"))
        item_files = {it["source_ref"].split("#")[0] for it in mat_doc["items"]}
        aux_files = set(res.get("material_sources") or [])
        self.assertEqual(set(), item_files & aux_files, "materialization.items 与 material_sources 路径交集必须为空")
        self.assertFalse(any(p.lower().endswith(".docx") for p in item_files), "原始 .docx 不得直接冒充可读正文")
        issues = _validate_with_maison31(ws, res["materialization"], "ISSUE-206", "wallet-main")
        self.assertEqual([], issues, f"Maison 3.1 来源物化校验失败：{issues}")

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

        mat_dir = ws / "doc" / "features" / "AR90006" / "external-batch-1"
        mat_dir.mkdir(parents=True, exist_ok=True)
        code, res, err = _run_hook_fetch(
            ws,
            {
                "project_root": str(ws),
                "plugin_id": "devops",
                "locator": "AR90006",
                "request_ref": "doc/features/AR90006/request.json",
                "blueprint_id": "AR90006",
                "component_id": "wallet-main",
                "material_dir": "doc/features/AR90006/external-batch-1",
            },
            env={"STORY_REQUIREMENT_SYSTEM_DIR": str(sys_dir)},
        )
        self.assertEqual(0, code, err)
        self.assertEqual("success", res["status"], res)
        self.assertIn("remote_baseline", res, "真实外部拉取必须附带 remote_baseline")
        self.assertTrue(res["remote_baseline"]["revision"])
        self.assertRegex(res["remote_baseline"]["sha256"], SHA64_RE)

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

        issues = _validate_with_maison31(ws, res["materialization"], "AR90006", "wallet-main")
        self.assertEqual([], issues, f"Maison 3.1 来源物化校验失败：{issues}")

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
            "project_root": str(ws), "plugin_id": "devops", "locator": "BIG-300K",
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
            "project_root": str(ws), "plugin_id": "devops", "locator": "BAD-DOCX",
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
            "project_root": str(ws), "plugin_id": "devops", "locator": "EMPTY-1",
            "request_ref": "doc/features/EMPTY-1/request.json",
            "blueprint_id": "EMPTY-1", "component_id": "wallet-main",
            "material_dir": "doc/features/EMPTY-1/batch-1",
        })
        self.assertEqual(0, code3, err3)
        assert_valid_waiting(res3, "source_empty")

        # 4) 越界 material_dir（逃逸工程根） -> waiting / source_acquisition_error 且零落盘
        code4, res4, err4 = _run_hook_fetch(ws, {
            "project_root": str(ws), "plugin_id": "devops", "locator": "EMPTY-1",
            "request_ref": "doc/features/EMPTY-1/request.json",
            "blueprint_id": "EMPTY-1", "component_id": "wallet-main",
            "material_dir": "../outside-escape",
        })
        self.assertEqual(0, code4, err4)
        assert_valid_waiting(res4, "source_acquisition_error")
        self.assertFalse((self.root / "outside-escape").exists())

    def test_s03_materials_import_and_resolve_adopted_without_state_json(self) -> None:
        """S03 §2.3：materials.mjs 解耦 next-driver / review / knowledge-application，importSources 与 resolveAdoptedMaterials 无 state.json 正常工作。"""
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

        mat_uri = (ws / "doc" / "extensions" / "devops" / "base" / "skills" / "story" / "scripts" / "core" / "materials.mjs").resolve().as_uri()
        mat_text = (ws / "doc" / "extensions" / "devops" / "base" / "skills" / "story" / "scripts" / "core" / "materials.mjs").read_text(encoding="utf-8")
        for forbidden in ("./next-driver.mjs", "./review.mjs", "knowledge-application.mjs"):
            self.assertNotIn(forbidden, mat_text, f"materials.mjs 仍依赖已解耦模块：{forbidden}")

        probe = (
            "const [url, root, fid] = process.argv.slice(1);"
            "const { resolveAdoptedMaterials } = await import(url);"
            "const r = resolveAdoptedMaterials(root, fid);"
            "const allIds = [...r.adoptedMaterials, ...r.inventoryMaterials].map(m => m.id);"
            "process.stdout.write(JSON.stringify({ ids: allIds, ux: r.availablePrototypes.map(p => p.relPath) }));"
        )
        p_res = _run(["node", "--input-type=module", "-e", probe, mat_uri, str(ws), fid], ws)
        self.assertEqual(0, p_res.returncode, p_res.stdout + p_res.stderr)
        out = json.loads(p_res.stdout)
        self.assertIn("local:team-a/spec.md", out["ids"])
        self.assertIn("local:team-b/spec.md", out["ids"])
        self.assertTrue(out["ux"], "未采用原型图应出现在 availablePrototypes 库存")


if __name__ == "__main__":
    unittest.main()
