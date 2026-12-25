"""本地指认不联网，空收件箱不签已取得，外部更新保留需求与评审回执。单号归不归企业系统只由随包企业层判断，换规则、没装和坏掉各有各的结果。"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from ext_workspace import BASE_PACKAGE, DEV_EXT, FULL_PACKAGE, link_harness_yaml

REPO = Path(__file__).resolve().parents[2]
STORY = DEV_EXT / "base" / "skills" / "story"
STORY_JS = REPO / "test/fixtures/demo-extension/adapters/scripts/story.js"
CORE = STORY / "scripts" / "core"

LOCAL = ["ISSUE-206", "local-demo", "myreq", "XAR1", "ar90001"]
SYSTEM = ["AR90006", "AR-not-exist"]


def run_story(*args: str, system: Path) -> tuple[int, dict | None, str]:
    """退出码、stdout 末行 JSON（参数错时没有，为 None）、stderr。"""
    proc = subprocess.run(["node", str(STORY_JS), *args], capture_output=True, text=True,
                          encoding="utf-8", errors="replace", timeout=60,
                          env={**os.environ, "STORY_REQUIREMENT_SYSTEM_DIR": str(system)})
    rows = [l for l in proc.stdout.splitlines() if l.strip().startswith("{")]
    return proc.returncode, (json.loads(rows[-1]) if rows else None), proc.stderr


class BothSidesOfCoreJudgeTheSame(unittest.TestCase):
    def test_a_leftover_detail_file_does_not_make_a_local_requirement_remote(self) -> None:
        """A1：需求目录里留着真实的本地单登记（`AR/detail.json`）仍是本地需求，显式 AR 编号照常走真实需求系统。

        起点都是真实生产者：car-key-sharing Case 放进需求目录的本地单登记、仓内真实的需求系统目录、对接层自己的
        `token.js`。断言落在两侧公开入口的实际结果与副作用上——core 的 `story-cli`（next / status）与对接层的
        `story.js`（fetch）：本地票不发取材动作、零取材回执、需求系统逐字节未动；系统票把系统原件逐字节取回。
        """
        cli = CORE / "story-cli.mjs"
        local_ticket = REPO / "test" / "cases" / "car-key-sharing" / "workspace" / "AR" / "detail.json"
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            link_harness_yaml(root)
            shutil.copytree(FULL_PACKAGE, root / "doc" / "extensions" / "devops")
            system = root / "requirement-system"
            shutil.copytree(REPO / "test" / "requirement-system", system)

            def snapshot(base: Path) -> dict[str, bytes]:
                # 接入的 Framework 不是工程自己的文件，固定回件的查询日志也记在那里
                return {p.relative_to(base).as_posix(): p.read_bytes() for top in sorted(base.iterdir()) if top.name != "framework"
                        for p in sorted([top, *top.rglob("*")]) if p.is_file()}

            def core(*args: str) -> tuple[int, dict, str]:
                p = subprocess.run(["node", str(cli), *args, "--project-root", str(root), "--json"],
                                   capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
                return p.returncode, (json.loads(p.stdout) if p.stdout.strip() else {}), p.stderr

            feat = root / "doc" / "features" / "ISSUE-206"
            (feat / "AR").mkdir(parents=True)
            shutil.copy2(local_ticket, feat / "AR" / "detail.json")
            leftover = (feat / "AR" / "detail.json").read_bytes()
            self.assertEqual("ISSUE-206", json.loads(leftover)["reqNo"])
            system_before = snapshot(system)
            tok = subprocess.run(["node", str(STORY_JS.with_name("token.js"))], capture_output=True, text=True,
                                 encoding="utf-8", errors="replace", timeout=60)
            self.assertEqual(0, tok.returncode, tok.stderr)
            mcp_token = tok.stdout.strip()
            self.assertTrue(mcp_token)

            # 1) core 侧：遗留登记不改来源，story-cli init 走离线本地取材即止，不创建 state.json / blueprint / fetched.json
            code, init_out, err = core("init", "ISSUE-206")
            self.assertEqual(1, code, err)
            self.assertEqual(("local", "source_empty", False), (init_out["mode"], init_out["reason"], init_out["ok"]))
            self.assertIsNone(init_out["remote_baseline"])
            self.assertFalse((feat / "AR" / "story-src" / "state.json").exists(), "init 不得创建 state.json")
            self.assertFalse((feat / "blueprint").exists(), "init 不得创建 blueprint 目录")
            self.assertEqual(leftover, (feat / "AR" / "detail.json").read_bytes(), "遗留登记被改写")
            self.assertFalse((feat / "AR" / "story-src" / "fetched.json").exists(), "本地需求不该有取材回执")

            # 2) 对接层侧：系统可达时也在访问系统之前拒绝本地票，批次目录与取材回执都不产生
            code, out, err = run_story("fetch", "ISSUE-206", "--out", "doc/features/ISSUE-206/inbox/fetch-local",
                                       "--project-root", str(root), system=system)
            self.assertNotEqual(0, code)
            self.assertIsNone(out)
            self.assertIn("本地需求", err)
            self.assertNotIn("查无此单", err)
            self.assertNotIn("需求系统不可达", err)
            self.assertFalse((feat / "inbox" / "fetch-local").exists())
            self.assertFalse((feat / "AR" / "story-src" / "fetched.json").exists())
            self.assertEqual(system_before, snapshot(system), "拒绝本地票时动了需求系统")

            # 3) 显式 AR 编号照常走真实系统：只读 status 判系统且零写盘，已退出的 next 明拒，真实 fetch 把系统原件逐字节取回
            before_status = snapshot(root)
            code, st, err = core("status", "--feature", "AR90006")
            self.assertEqual(0, code, err)
            self.assertEqual("system", st["source"])
            self.assertEqual(before_status, snapshot(root), "只读 status 写了盘")
            code, retired_next, _ = core("next", "--feature", "AR90006")
            self.assertEqual(1, code)
            self.assertEqual("retired_command", retired_next["error"]["rule"])
            code, out, err = run_story("fetch", "AR90006", "--out", "doc/features/AR90006/inbox/fetch-1",
                                       "--project-root", str(root), system=system)
            self.assertEqual(0, code, err)
            self.assertEqual((True, 3, 0, "SR90006", "RR90006"),
                             (out["success"], out["fetched"], out["failed"], out["parentNo"], out["rrNo"]))
            batch = root / "doc" / "features" / "AR90006" / "inbox" / "fetch-1"
            for name, origin in (("AR-design.md", "AR90006/design.md"), ("SR-design.md", "SR90006/design.md"),
                                 ("RR-prd.md", "RR90006/prd.md")):
                self.assertEqual((system / origin).read_bytes(), (batch / name).read_bytes(), name)
            receipt = json.loads((batch / ".receipt.json").read_text(encoding="utf-8"))
            self.assertEqual(("AR90006", "SR90006", "RR90006"), (receipt["reqNo"], receipt["parentNo"], receipt["rrNo"]))
            fetched = json.loads((root / "doc" / "features" / "AR90006" / "AR" / "story-src" / "fetched.json")
                                 .read_text(encoding="utf-8"))
            self.assertIsInstance(fetched["delivery_requirements"]["design_reference"], bool)
            self.assertEqual(leftover, (feat / "AR" / "detail.json").read_bytes())
            self.assertFalse((feat / "AR" / "story-src" / "fetched.json").exists())

            # 4) 系统上查无此单的 AR 编号仍是系统票的失败，不降级成本地
            code, out, err = run_story("fetch", "AR-not-exist", "--out", "doc/features/AR-not-exist/inbox/fetch-1",
                                       "--project-root", str(root), system=system)
            self.assertNotEqual(0, code)
            self.assertFalse(out["success"])
            self.assertIn("查无此单", out["error"])
            self.assertNotIn("本地需求", out["error"])

            # 5) 两侧公开入口对整组编号的识别一致（遗留登记在场）：core 判来源，对接层对每个本地票都在访问系统前拒绝
            ids = LOCAL + SYSTEM
            self.assertEqual(["local"] * len(LOCAL) + ["system"] * len(SYSTEM),
                             [core("status", "--feature", fid)[1]["source"] for fid in ids])
            for fid in LOCAL:
                code, empty, err = core("init", fid)
                self.assertEqual((1, "local", "source_empty"), (code, empty["mode"], empty["reason"]), err)
            adapter_refused = []
            for fid in LOCAL:
                code, out, err = run_story("fetch", fid, "--out", f"doc/features/{fid}/inbox/fetch-probe",
                                           "--project-root", str(root), system=system)
                adapter_refused.append(code != 0 and out is None and "本地需求" in err)
            self.assertEqual([True] * len(LOCAL), adapter_refused)
            self.assertEqual([], sorted(p.relative_to(root).as_posix() for p in root.rglob("fetch-probe")))
            self.assertEqual(system_before, snapshot(system))


class OnlyTheInstalledEnterpriseLayerDecides(unittest.TestCase):
    """`base` 不带任何单号规则：归属、取材去向和成文结论都来自装好的企业层。"""

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def project(self, name: str, package: Path) -> Path:
        ws = self.root / name
        link_harness_yaml(ws)
        shutil.copytree(package, ws / "doc/extensions/devops")
        return ws

    def core(self, ws: Path, *args: str) -> tuple[int, dict]:
        cli = ws / "doc/extensions/devops/base/skills/story/scripts/core/story-cli.mjs"
        p = subprocess.run(["node", str(cli), *args, "--json"], cwd=ws, capture_output=True, text=True, encoding="utf-8", errors="replace",
                           timeout=60, env={**os.environ, "STORY_REQUIREMENT_SYSTEM_DIR": str(REPO / "test/requirement-system")})
        self.assertTrue(p.stdout.strip().startswith("{"), f"命令中途退出，没有回件：{p.stdout}{p.stderr}")
        return p.returncode, json.loads(p.stdout)

    def policy(self, ws: Path, locator: str, *, scale: str = "trivial", subject: str = "") -> dict:
        payload = {"project_root": str(ws), "subject_id": subject, "fixed_scale": scale, "source": {"locator": locator}, "intent": {"publication": "unspecified"}}
        p = subprocess.run(["node", "--input-type=module", "-e", "const m = await import(process.argv[1]); console.log(JSON.stringify(await m.default(JSON.parse(process.argv[2]))));",
                            (ws / "doc/extensions/devops/adapters/hooks/story-policy.mjs").as_uri(), json.dumps(payload)],
                           cwd=ws, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
        self.assertEqual(0, p.returncode, p.stderr)
        return json.loads(p.stdout)

    def test_swapping_only_the_rule_moves_fetching_and_publication(self) -> None:
        """只把 identify() 换成认 REQ- 开头，base 一个字节不动：去系统取的单和必须成文的单都跟着换。"""
        ws = self.project("swapped", FULL_PACKAGE)
        self.assertEqual(["system", "local"], [self.core(ws, "status", "--feature", f)[1]["source"] for f in ("AR90006", "REQ-7")])
        self.assertEqual([True, False], [self.policy(ws, f)["required"] for f in ("AR90006", "REQ-7")])

        story = ws / "doc/extensions/devops/adapters/scripts/story.js"
        text = story.read_text(encoding="utf-8")
        self.assertEqual(1, text.count("/^AR[A-Za-z0-9._-]*$/"))
        story.write_text(text.replace("/^AR[A-Za-z0-9._-]*$/", "/^REQ-[A-Za-z0-9._-]*$/"), encoding="utf-8")
        self.assertEqual(["local", "system"], [self.core(ws, "status", "--feature", f)[1]["source"] for f in ("AR90006", "REQ-7")])
        self.assertEqual([False, True], [self.policy(ws, f)["required"] for f in ("AR90006", "REQ-7")])
        _, was_system = self.core(ws, "init", "AR90006")
        self.assertEqual(("local", "source_empty"), (was_system["mode"], was_system["reason"]), "不再属于企业系统的单号仍去联网")
        _, now_system = self.core(ws, "init", "REQ-7")
        self.assertFalse(now_system["ok"])
        self.assertEqual("source_fetch_failed", now_system["reason"], "REQ-7 没有到企业系统去取（系统里没有这张单，取件应当失败）")
        base = ws / "doc/extensions/devops/base"
        for p in base.rglob("*"):
            if p.is_file():
                self.assertEqual((FULL_PACKAGE / "base" / p.relative_to(base)).read_bytes(), p.read_bytes(), p)

    def test_base_package_never_reaches_an_enterprise_system(self) -> None:
        """基础包遇到企业式单号只当本地单；旁边残留的旧 adapters 一行都不执行，只提示没有使用。"""
        for leftover in (False, True):
            with self.subTest(leftover=leftover):
                ws = self.project(f"base-{leftover}", BASE_PACKAGE)
                loaded = ws / "loaded.txt"
                if leftover:
                    old = ws / "doc/extensions/devops/adapters/scripts"
                    old.mkdir(parents=True)
                    old.joinpath("story.js").write_text(
                        f"require('node:fs').writeFileSync({json.dumps(str(loaded))}, 'x');\nmodule.exports = {{ identify: id => ({{ system: true, ticket: id }}) }};\n", encoding="utf-8")
                _, init = self.core(ws, "init", "AR90006")
                self.assertEqual(("local", "source_empty"), (init["mode"], init["reason"]))
                _, status = self.core(ws, "status", "--feature", "AR90006")
                self.assertEqual("local", status["source"])
                self.assertEqual(leftover, "没有使用" in status.get("source_note", ""), status)
                self.assertEqual(leftover, "没有使用" in json.dumps(init, ensure_ascii=False))

                inbox = ws / "doc/features/LOCAL-1/inbox"
                inbox.mkdir(parents=True)
                (inbox / "note.md").write_text("需求原件", encoding="utf-8")
                code, local = self.core(ws, "init", "LOCAL-1")
                self.assertEqual((0, True, "local"), (code, local["ok"], local["mode"]), local)
                self.assertFalse(loaded.exists(), "残留的旧脚本被执行了")

    def test_broken_enterprise_script_is_not_a_local_ticket(self) -> None:
        """完整包的识别脚本缺失、是旧版、抛错或答非所问：都报企业能力不可用，不降成本地单，命令也不中途退出。"""
        broken = {
            "missing": None,
            "old": "if (process.argv.length < 3) { console.error('用法'); process.exit(1); }\n",
            "throws": "module.exports = { identify() { throw new Error('依赖没装'); } };\n",
            "nonsense": "module.exports = { identify: () => 'yes' };\n",
        }
        for name, body in broken.items():
            with self.subTest(name):
                ws = self.project(f"broken-{name}", FULL_PACKAGE)
                story = ws / "doc/extensions/devops/adapters/scripts/story.js"
                story.unlink() if body is None else story.write_text(body, encoding="utf-8")
                code, init = self.core(ws, "init", "AR90006")
                self.assertNotEqual(0, code)
                self.assertFalse(init["ok"])
                self.assertIn("企业对接当前不可用", json.dumps(init, ensure_ascii=False))
                self.assertFalse((ws / "doc/features/AR90006/materials").exists() and any((ws / "doc/features/AR90006/materials").iterdir()))
                self.assertEqual("unknown", self.core(ws, "status", "--feature", "AR90006")[1]["source"])
                verdict = self.policy(ws, "AR90006")
                self.assertEqual(("waiting", "ticket_unidentified"), (verdict["status"], verdict["reason"]), verdict)
                self.assertNotIn("required", verdict, "判断不了不能给出免交")

                # 材料已在本地时，明示目录就能继续，不经单号识别
                (ws / "given").mkdir()
                (ws / "given/note.md").write_text("需求原件", encoding="utf-8")
                code, given = self.core(ws, "init", "AR90006", "--source-dir", "given")
                self.assertEqual((0, True, "local"), (code, given["ok"], given["mode"]), given)

    def test_local_source_still_gets_a_publication_verdict(self) -> None:
        """来源是本地目录时，按宿主给的单号和规模照样得出结论，不因为没有外部单号就停等。"""
        ws = self.project("policy", FULL_PACKAGE)
        cases = [("local:doc/in", "trivial", "area-picker", False), ("local:doc/in", "medium", "area-picker", True), ("local:doc/in", "trivial", "AR90006", True)]
        for locator, scale, subject, required in cases:
            with self.subTest(scale=scale, subject=subject):
                verdict = self.policy(ws, locator, scale=scale, subject=subject)
                self.assertEqual(("success", required), (verdict["status"], verdict.get("required")), verdict)
        self.assertEqual("scale_unknown", self.policy(ws, "local:doc/in", scale="", subject="area-picker")["reason"])


if __name__ == "__main__":
    unittest.main()
