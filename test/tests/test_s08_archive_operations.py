"""归档、续写与恢复：都走真实入口（归档动作脚本和 story-cli），平台是模拟渠道，断言看实际写入次数和平台字节。"""
import copy
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import end_target
import run_multi_case
from ext_workspace import DEV_SOURCE, action_input, host_data, host_reply, use_host_replies
from test_figure_view import svg
from test_knowledge_task import consumer
from test_s03_story_and_svg import CLI, DRAFT

HOOK = "doc/extensions/devops/base/hooks/blueprint/archive-story.mjs"
EMPTY = "97294f05c3603881a6466e787eb8726dde04588d242bea02914b0f0a8e12bdb2"
BODY = "AR-design.md"
BASE = str(DEV_SOURCE / "devops/base")


def sha(data) -> str:
    return hashlib.sha256(data if isinstance(data, bytes) else data.encode("utf8")).hexdigest()


def canonical(value) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def composite(body, attachments=()) -> str:
    """平台一版的组合摘要，按约定独立算一遍，不借产品里的实现。"""
    return sha(canonical([body, sorted(({"remote_name": n, "sha256": s} for n, s in attachments), key=lambda a: a["remote_name"])]))


class Scene(unittest.TestCase):
    """一张企业单：现稿已正式收件，正文引用一张流程图，用户另外点名了两份说明。平台上原来是 A。"""

    TICKET, HOME = "ARV15", "out"
    #: 在渠道读写平台的唯一一处装上计数和故障。`FAULT` 是 `(real, method, params) => 结果` 的函数。
    PRELOAD = """
      const fs = require('node:fs'), m = require(process.env.T_MCP), real = m.callMcp;
      const fault = process.env.FAULT ? eval(process.env.FAULT) : (next, method, params) => next(method, params);
      const next = async (method, params) => {
        const out = await real('', method, params);
        fs.appendFileSync(process.env.T_LOG, JSON.stringify([method, params.name ?? null]) + '\\n');
        return out;
      };
      m.callMcp = (url, method, params) => fault(next, method, params);
    """
    LOST = "(next, method, p) => next(method, p).then(r => { if (p.name === '%s' && method.startsWith('put')) throw Error('response lost'); return r; })"
    REFUSE = "(next, method, p) => { if (p.name === '%s' && method.startsWith('put')) throw Object.assign(Error('no'), { code: 'refused', reason: 'permission_denied' }); return next(method, p); }"

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "proj"
        consumer(self.root)
        (self.root / "framework.config.json").write_text("{}", encoding="utf8")
        self.system = Path(temp.name) / "system"
        self.page = self.system / self.TICKET / "design.md"
        self.page.parent.mkdir(parents=True)
        self.baseline = self.page_is(b"A", "v1")
        self.home = self.root / self.HOME
        self.request = "doc/reports/request/r1/component-design/request.json"
        (self.root / self.request).parent.mkdir(parents=True)
        (self.root / self.request).touch()
        self.log, preload = Path(temp.name) / "platform.log", Path(temp.name) / "preload.cjs"
        preload.write_text(self.PRELOAD, encoding="utf8")
        self.env = {**os.environ, "STORY_REQUIREMENT_SYSTEM_DIR": str(self.system), "T_LOG": str(self.log),
                    "T_MCP": str(self.root / "doc/extensions/devops/adapters/scripts/mcp.js"), "NODE_OPTIONS": f'--require "{preload.as_posix()}"'}
        flow = svg()
        for rel, text in {"AR/story.md": DRAFT + "\n\n![流程](figures/publish/flow.svg)\n", "AR/figures/publish/flow.svg": flow, "AR/story-src/figures/flow.svg": flow,
                          "AR/attachments/interaction.md": "交互说明\n", "AR/attachments/interface.md": "接口说明\n"}.items():
            self.put(f"{self.HOME}/{rel}", text)
        for name in ("interaction.md", "interface.md"):
            self.put(f"docs/{name}", (self.home / "AR/attachments" / name).read_text("utf8"))
        self.attachments = [self.file(f"{self.HOME}/AR/figures/publish/flow.svg", "flow.svg"), *(self.file(f"{self.HOME}/AR/attachments/{n}", n) for n in ("interaction.md", "interface.md"))]
        self.uses = [{"path": self.attachments[0]["path"], "uses": ["referenced", "required"], "purpose": "正文流程", "basis_refs": ["doc/extensions/devops/base/hooks/knowledge/story-chapters.md"]},
                     *({"path": f"{self.HOME}/AR/attachments/{n}", "uses": ["named"], "purpose": n, "original": self.file(f"docs/{n}"), "basis_refs": ["user_message:12"]} for n in ("interaction.md", "interface.md"))]
        self.answer()

    # ─── 摆场景 ───
    def page_is(self, body, revision=None):
        """平台上的页面现在是这份正文、这个版本。没给版本号时平台按内容算一个。返回这一版的确切版本。"""
        self.page.write_bytes(body)
        doc = sha(body) if body else None
        (self.page.parent / "detail.json").write_text(json.dumps({"reqNo": self.TICKET, "type": "AR", **({"sources": {"design.md": {"revision": revision, "sha256": doc}}} if revision else {})}), encoding="utf8")
        files = self.page.parent / "attachments"
        whole = composite(doc, [(p.name, sha(p.read_bytes())) for p in files.iterdir()] if files.is_dir() else [])
        return {"revision": revision or f"sha256:{whole}", "sha256": whole}

    def put(self, rel, text):
        file = self.root / rel
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes(text if isinstance(text, bytes) else text.encode("utf8"))
        return file

    def file(self, rel, remote_name=None):
        return {"path": rel, **({"remote_name": remote_name} if remote_name else {}), "sha256": sha((self.root / rel).read_bytes())}

    def references(self):
        return [{k: a[k] for k in ("remote_name", "sha256")} for a in self.attachments if a["remote_name"] == "flow.svg"]

    def answer(self, *more_rows, row=None, scheduled=True, also=(), **over):
        """宿主对这张原请求的回答；`more_rows` 是同一目标的其他请求，`also` 是另外几张请求的完整回答。附件清单在有受管待办时说的是原操作，`resources` 始终是现稿的正式资源。"""
        doc = self.file(f"{self.HOME}/AR/story.md")
        formal = [{k: a[k] for k in ("path", "sha256")} for a, u in zip(self.attachments, self.uses) if u["uses"] != ["named"]]
        publication = {"plugin_id": "devops", "mode": "local", "local_current": True, "complete": True, "document": doc, "resources": formal, "attachments": self.attachments, "attachment_uses": self.uses,
                       "expected_references": self.references(), "requires_reference_evidence": bool(self.references()),
                       "editor_sources": [{"resource": f"{self.HOME}/AR/figures/publish/flow.svg", "source": f"{self.HOME}/AR/story-src/figures/flow.svg"}]}
        publication.update(over.pop("publication", {}))
        source = {"plugin_id": "devops", "locator": self.TICKET, "remote_baseline": self.baseline, "material_sources": [], "publication_sources": [], "missing_materials": []}
        data = host_data("delivery", **{**dict(request_file=self.request, subject_id=self.TICKET, locator=self.TICKET, plugin_id="devops", output_root=self.HOME, recorded_document_sha256=doc["sha256"],
                                               publication=publication, request={"complete": True}, external_source=source), **over})
        fields = host_data("requests")["items"][0]
        use_host_replies(self.root, requests=[{**{k: data[k] for k in fields}, **(row or {})}, *({**fields, "locator": self.TICKET, "plugin_id": "devops", **r} for r in more_rows), *({k: other[k] for k in fields} for other in also)],
                         delivery=[{"when": {"request_file": d["request_file"]}, "reply": host_reply("delivery", d)} for d in (data, *also)],
                         extension=[{"when": {}, "reply": host_reply("extension", {"extensionRoot": "doc/extensions", "manifest": {}, "installations": [], "findings": [], "manifestErrors": [],
                                                                                   "rows": [{"bindingId": "story-archive-action", "state": "scheduled" if scheduled else "disabled"}]})}])
        return data

    # ─── 走入口 ───
    def node(self, *args, fault="", caps=None, stdin=None):
        env = {**self.env, "FAULT": fault, **({"STORY_REQUIREMENT_SYSTEM_CAPABILITIES": caps} if caps is not None else {})}
        proc = subprocess.run(["node", *args], cwd=self.root, env=env, input=stdin, capture_output=True, text=True, encoding="utf8", timeout=80)
        self.assertTrue(proc.stdout, proc.stderr)
        return json.loads(proc.stdout)

    def payload(self, **over):
        return {"locator": self.TICKET, "subject_id": self.TICKET, "request_file": self.request, "basis": {"kind": "trivial", "sha256": "b" * 64},
                "document": self.file(f"{self.HOME}/AR/story.md"), "attachments": self.attachments, "baseline": self.baseline, **over}

    def managed(self, payload=None, *, recover=False, fault="", caps=None, malformed=False, **outer):
        payload = payload or self.payload()
        message = {**payload, "project_root": str(self.root), "output_root": self.HOME, "operation_id": sha(canonical(payload)), "recover_only": recover,
                   "receipt_path": str(Path(self.request).with_name("publication.receipt.json")).replace("\\", "/"), "attachment_uses": self.uses,
                   "expected_references": self.references(), "requires_reference_evidence": bool(self.references()), "overwrite_confirmation": None, **outer}
        if not malformed:
            action_input("external_write", message)
        out = self.node(HOOK, fault=fault, caps=caps, stdin=json.dumps(message, ensure_ascii=False))
        if out["status"] == "waiting" and out["reason"] != "invalid_payload":
            self.assertEqual([payload["document"]["path"], *(a["path"] for a in payload["attachments"])], [p["path"] for p in out["parts"]] and sorted(
                (p["path"] for p in out["parts"]), key=[payload["document"]["path"], *(a["path"] for a in payload["attachments"])].index), "逐件结果要列全且只列载荷里的件")
        return out

    def publish(self, *args, **kw):
        return self.node(CLI, "publish", "--feature", self.TICKET, *args, "--json", **kw)

    def archive(self, *args, **kw):
        return self.publish("--archive", "--request-file", self.request, *args, **kw)

    def confirmed(self, version):
        """独立命令的覆盖确认：平台的确切版本，加上用户当时看过的正文和附件。集合摘要按约定独立算一遍。"""
        chosen = [self.TICKET, self.request, self.file(f"{self.HOME}/AR/story.md"), sorted(({k: a[k] for k in ("path", "remote_name", "sha256")} for a in self.attachments), key=lambda a: a["remote_name"])]
        return "--confirm-remote", json.dumps(version), "--selection-sha256", sha(canonical(chosen))

    def overwrite(self, version, **kw):
        """受管入口的覆盖确认：载荷的基线就是用户确认的那一版，操作编号随之重算。"""
        return self.managed(self.payload(baseline=version), overwrite_confirmation={**version, "user_ref": "user_message:m2"}, **kw)

    def record(self, rel=None):
        return json.loads((self.root / (rel or self.HOME) / "AR/story-src/publish.json").read_text("utf8"))["archive"]

    def prove(self, able):
        """渠道现在能不能核出正文里的链接。"""
        script, real, blind = self.root / "doc/extensions/devops/adapters/scripts/archive.js", "...(reference_gaps.length ? { reference_gaps }", "...(true ? { reference_gaps: ['渠道不会核链接'] }"
        text = script.read_text("utf8").replace(blind, real)
        self.assertEqual(1, text.count(real))
        script.write_text(text if able else text.replace(real, blind), encoding="utf8")

    #: 违规渠道：核原操作时顺手补写完成时间，还带着一项别的合法记录
    MARKS = "  Object.assign(op, { completed_at: now(), platform_ticket: 'T-7' });\n  save(root, kind, op);\n"

    def channel(self, code="  save(root, kind, op);\n", then="  return { scope };"):
        """换掉渠道核原操作时存盘的那一步；不给就是正常渠道。"""
        script = self.root / "doc/extensions/devops/adapters/scripts/archive.js"
        parts = re.split(r"(  (?:Object\.assign[^\n]*\n  )?save\(root, kind, op\);\n)(  (?:return \{ scope \}|process\.exit\(9\));)", script.read_text("utf8"))
        self.assertEqual(4, len(parts))
        script.write_text(parts[0] + code + then + parts[3], encoding="utf8")

    # ─── 看结果 ───
    @property
    def writes(self):
        """平台实际执行过的写入，按先后。"""
        rows = [json.loads(line) for line in self.log.read_text("utf8").splitlines()] if self.log.is_file() else []
        return [name for method, name in rows if method.startswith("put")]

    def remote(self, name):
        file = self.page.parent / "attachments" / name
        return file.read_bytes() if file.is_file() else None

    def backups(self):
        return sorted(p.read_bytes() for p in (self.home / ".backups/cloud").glob("*"))

    @staticmethod
    def states(out):
        return {Path(p["path"]).name: p["state"] for p in out["parts"]}

    def attach(self, name, data):
        file = self.page.parent / "attachments" / name
        file.parent.mkdir(exist_ok=True)
        file.write_bytes(data)


class WhatGoesUp(Scene):
    """V13：清单里的件都到，清单外的旧件不传也不挡，点名件不靠正文引用，仅本地图不外传。"""

    def test_everything_listed_arrives_and_leftovers_neither_travel_nor_block(self):
        self.put("out/AR/attachments/old.txt", "旧件")
        self.put("out/AR/figures/publish/unused.svg", svg().replace("400", "410"))
        out = self.managed()
        self.assertEqual("success", out["status"], out)
        self.assertEqual(["design.md", "flow.svg", "interaction.md", "interface.md"], self.writes)
        self.assertEqual([(self.root / a["path"]).read_bytes() for a in self.attachments], [self.remote(a["remote_name"]) for a in self.attachments])
        self.assertEqual({a["remote_name"] for a in self.attachments}, {p.name for p in (self.page.parent / "attachments").iterdir()})
        self.assertIn("](attachments/flow.svg)", self.page.read_text("utf8"))
        receipt = json.loads((self.root / self.request).with_name("publication.receipt.json").read_text("utf8"))
        self.assertEqual({"operation_id", "payload", "expected_document_sha256", "readback"}, set(receipt))
        self.assertEqual(self.payload(), receipt["payload"])
        self.assertEqual((sha(self.page.read_bytes()), composite(sha(self.page.read_bytes()), [(a["remote_name"], a["sha256"]) for a in self.attachments])),
                         (receipt["expected_document_sha256"], receipt["readback"]["sha256"]))
        self.assertIn("attachments/flow.svg@", receipt["readback"]["reference_evidence"])
        self.assertNotIn("interface.md", receipt["readback"]["reference_evidence"], "没有引用的点名件不该算进引用证明")

        # 平台已经是这一版：不再写，也不因为写前版本早就变了而误报冲突
        self.assertEqual("success", self.managed()["status"])
        self.assertEqual(4, len(self.writes))

    def test_what_may_not_travel_is_refused_before_anything_is_sent(self):
        flow, interaction, interface = self.attachments
        same = {**interface, "remote_name": "interaction.md"}
        cases = {
            "duplicate_attachment_name": dict(attachments=[flow, interaction, same]),
            "invalid_attachment_name": dict(attachments=[{**flow, "remote_name": "../flow.svg"}, interaction, interface]),
            "attachment_changed": dict(attachments=[flow, {**interaction, "sha256": "1" * 64}, interface]),
            "document_changed": dict(document={"path": "out/AR/story.md", "sha256": "1" * 64}),
        }
        for reason, over in cases.items():
            with self.subTest(reason):
                self.assertEqual(reason, self.managed(self.payload(**over))["reason"])
        with self.subTest("用途对不上"):
            self.assertEqual("attachment_use_missing", self.managed(attachment_uses=self.uses[:2])["reason"])
        with self.subTest("不知道引用了哪些件"):
            self.assertEqual("references_unknown", self.managed(expected_references=None, requires_reference_evidence=True)["reason"])
        with self.subTest("引用清单自相矛盾"):
            self.assertEqual("invalid_payload", self.managed(requires_reference_evidence=False)["reason"])
            out = self.managed(expected_references=[], requires_reference_evidence=True)
            self.assertEqual("invalid_payload", out["reason"], "正文引用了流程图，清单却说一件都没有引用")
            self.assertIn("flow.svg 正文引用了", out["unlock_condition"])
            for listed, told in (([], "flow.svg 正文引用了"), ([*self.references(), {k: interface[k] for k in ("remote_name", "sha256")}], "interface.md 清单里有")):
                out = self.managed(expected_references=listed, requires_reference_evidence=bool(listed))
                self.assertEqual("invalid_payload", out["reason"], out)
                self.assertIn(told, out["unlock_condition"])
        with self.subTest("点名副本不是原件那一版"):
            self.put("docs/interface.md", "接口说明，又改了\n")
            self.assertEqual("named_copy_mismatch", self.managed()["reason"])
            self.put("docs/interface.md", "接口说明\n")
        with self.subTest("把仅供本地查看的图换个名字上传"):
            self.put("out/AR/figures/local/draft.svg", (self.home / "AR/figures/publish/flow.svg").read_bytes())
            self.assertEqual("local_figure_disallowed", self.managed()["reason"])
            (self.home / "AR/figures/local/draft.svg").unlink()
        with self.subTest("正文里有上传后打不开的链接"):
            self.put("out/AR/story.md", (self.home / "AR/story.md").read_text("utf8") + "\n[旧稿](notes/old.md)\n")
            self.put("out/AR/notes/old.md", "旧稿")
            self.answer()
            out = self.managed()
            self.assertEqual("unresolved_links", out["reason"], out)
            self.assertIn("notes/old.md", out["unlock_condition"])
        self.assertEqual(([], b"A"), (self.writes, self.page.read_bytes()))

    def test_a_proven_empty_reference_set_sends_the_named_files_and_asks_no_link_proof(self):
        self.put("out/AR/story.md", DRAFT)
        self.attachments, self.uses = self.attachments[1:], self.uses[1:]
        self.answer(publication={"editor_sources": []})
        self.assertEqual("success", self.managed()["status"])
        self.assertEqual(["design.md", "interaction.md", "interface.md"], self.writes)

    def only_named(self):
        """正文没有附件链接，只随传两份点名件。"""
        self.put("out/AR/story.md", DRAFT)
        self.attachments, self.uses = self.attachments[1:], self.uses[1:]

    def test_a_provider_may_ask_for_link_proof_even_when_nothing_is_cited(self):
        """引用集合和要不要证明是两件事：确实没有引用、提供方仍要证明，是合法的一单。渠道给不出证明就如实缺着，补上以后只核不重发。"""
        self.only_named()
        strict = dict(expected_references=[], requires_reference_evidence=True)
        self.answer(publication={"editor_sources": [], "expected_references": [], "requires_reference_evidence": True})
        self.prove(False)
        receipt = (self.root / self.request).with_name("publication.receipt.json")
        out = self.managed(**strict)
        self.assertEqual("write_state_unknown", out["reason"], out)
        self.assertIn("渠道不会核链接", out["unlock_condition"])
        self.assertFalse(receipt.exists(), "没有证明却写了回执")
        self.prove(True)
        # 只核的是原操作登记的那一份：这次说的要求不一样，核清了也不替它签收
        out = self.managed(recover=True, expected_references=[], requires_reference_evidence=False)
        self.assertEqual(("not_written", False), (out["reason"], receipt.exists()), out)
        out = self.managed(recover=True, **strict)
        self.assertEqual("success", out["status"], out)
        self.assertTrue(json.loads(receipt.read_text("utf8"))["readback"]["reference_evidence"].strip())
        self.assertEqual(["design.md", "interaction.md", "interface.md"], self.writes)
        again = self.archive()
        self.assertEqual(("success", True, 3), (again["status"], again["reused"], len(self.writes)))

    def test_a_body_the_channel_changed_without_attachments_is_not_sent(self):
        self.put("out/AR/story.md", DRAFT)
        self.attachments, self.uses = [], []
        self.answer(publication={"editor_sources": []})
        script = self.root / "doc/extensions/devops/adapters/scripts/archive.js"
        plain = script.read_text("utf8")
        script.write_text(plain.replace("const body = eachLink(text,", "const body = '页眉' + eachLink(text,"), encoding="utf8")
        self.assertEqual("body_transformed", self.managed()["reason"])
        self.assertEqual([], self.writes)
        script.write_text(plain, encoding="utf8")
        self.assertEqual("success", self.managed()["status"])
        self.assertEqual((self.home / "AR/story.md").read_bytes(), self.page.read_bytes())

    def test_files_named_for_this_upload_only_count_once(self):
        """独立命令临时点名：读原件字节，图兼多种用途只传一次，下次不带就不再传。"""
        self.put("docs/extra.md", "补充说明\n")
        self.put("docs/named.json", json.dumps([{"original": "docs/extra.md", "purpose": "补充说明", "basis_ref": "user_message:20"},
                                               {"original": "out/AR/figures/publish/flow.svg", "purpose": "单独打开", "basis_ref": "user_message:20"}]))
        sheet = self.publish("--status", "--request-file", self.request, "--attachments", "docs/named.json")
        self.assertEqual([None, "flow.svg", "interaction.md", "interface.md", "extra.md"], [w["remote_name"] for w in sheet["will_write"]])
        self.assertEqual("正文流程；单独打开", sheet["will_write"][1]["purpose"])
        self.assertTrue(sheet["ready"], sheet["blocked_by"])
        self.assertEqual([], self.writes, "查现状不该写平台")
        plain = self.publish("--status", "--request-file", self.request)
        self.assertNotEqual(plain["selection_sha256"], sheet["selection_sha256"])
        self.assertEqual("selection_mismatch", self.archive("--selection-sha256", plain["selection_sha256"], "--attachments", "docs/named.json")["reason"])
        self.assertEqual("selection_required", self.archive("--sha256", sheet["document"]["sha256"])["reason"])
        sent = self.node(CLI, *sheet["next_args"], "--json")
        self.assertEqual((True, "success"), (sent["ok"], sent["status"]), sent)
        self.assertEqual("补充说明\n".encode("utf8"), self.remote("extra.md"))
        self.assertEqual(5, len(self.writes))
        self.put("docs/clash.json", json.dumps([{"original": "docs/interface.md", "purpose": "重名", "basis_ref": "user_message:21"}]))
        self.assertEqual("duplicate_attachment_name", self.archive("--attachments", "docs/clash.json")["reason"])

    def test_only_a_formally_received_version_goes_up(self):
        """没有正式收件不补造请求；签收后又改过的说清两版；不要求独审的照常传。"""
        story = self.home / "AR/story.md"
        signed = self.file("out/AR/story.md")["sha256"]
        story.write_bytes(story.read_bytes() + "\n又改了一句\n".encode("utf8"))
        out = self.archive()
        self.assertEqual("document_changed", out["reason"])
        for part in (signed[:12], sha(story.read_bytes())[:12], "两版这次都没有上传"):
            self.assertIn(part, out["unlock_condition"])
        self.answer(publication={"review": {"required": True, "verdict": "ready", "current": False}})
        self.assertEqual("review_required", self.archive()["reason"])
        self.answer(publication={"local_current": False, "reason": "独审依据已经变化"})
        out = self.archive()
        self.assertEqual("document_changed", out["reason"])
        self.assertIn("独审依据已经变化", out["unlock_condition"])
        self.answer(publication={"preview_only": True, "local_current": False})
        self.assertEqual("formal_receipt_required", self.archive()["reason"], "初稿不是正式收件")
        self.answer(publication={"review": {"required": None, "verdict": None, "current": False}})
        self.assertEqual("review_obligation_unknown", self.archive()["reason"])
        self.assertEqual("review_obligation_unknown", self.managed()["reason"])

        # 手写稿：别处有一张字节相同的收件，只列为候选，不拿来顶替
        use_host_replies(self.root, requests=[{**host_data("requests")["items"][0], "request_file": "doc/reports/request/other/component-design/request.json", "subject_id": "OTHER-1",
                                               "output_root": "doc/features/OTHER-1", "origin_feature": self.TICKET, "recorded_document_sha256": sha("手写稿")}])
        self.put(f"doc/features/{self.TICKET}/AR/story.md", "手写稿")
        out = self.publish("--archive")
        self.assertEqual("formal_receipt_required", out["reason"], out)
        self.assertEqual(["OTHER-1"], [c["subject_id"] for c in out["same_bytes"]])
        self.assertEqual([], self.writes)

        self.answer()
        self.assertEqual("success", self.archive()["status"], "不要求独审的稿被多要了一次审读")

    def test_the_channel_must_be_switched_on_and_the_sheet_says_how(self):
        self.answer(scheduled=False)
        out = self.archive()
        self.assertEqual("binding_unavailable", out["reason"])
        self.assertIn("extension.ts enable --ability devops --binding story-archive-action", out["unlock_condition"])
        sheet = self.publish("--status", "--request-file", self.request)
        self.assertEqual((False, ["binding_unavailable"], None), (sheet["ready"], [b["reason"] for b in sheet["blocked_by"]], sheet["next_args"]))
        self.assertEqual([], self.writes)


class ReadsStayInsideTheReceipt(Scene):
    """有原请求时，检查、更新和归档都只打开它列出的件。从三个真实入口跑，看进程到底打开过哪些文件。"""

    #: 把进程对工程文件的打开和列目录记下来
    WATCH = """
      const fs = require('node:fs'), out = process.env.T_READS, put = fs.writeFileSync, seen = new Set();
      for (const name of ['readFileSync', 'openSync', 'readdirSync']) {
        const real = fs[name];
        fs[name] = (file, ...rest) => { if (typeof file === 'string' && file !== out) seen.add(file); return real(file, ...rest); };
      }
      require('node:module').syncBuiltinESMExports();
      process.on('exit', () => put(out, JSON.stringify([...seen])));
    """
    UNSIGNED = ("out/AR/notes.md", "docs/合同.md", "out/AR/figures/publish/secret.png")

    def setUp(self):
        super().setUp()
        self.seen, watch = self.log.with_name("reads.json"), self.log.with_name("watch.cjs")
        watch.write_text(self.WATCH, encoding="utf8")
        self.env.update(T_READS=str(self.seen), NODE_OPTIONS=f'{self.env["NODE_OPTIONS"]} --require "{watch.as_posix()}"')
        for rel in self.UNSIGNED:
            self.put(rel, "没有签入\n")
        self.put("docs/制度.md", "签入的来源\n")
        self.put("out/AR/figures/publish/flow.svg", svg().replace("</svg>", '<image href="secret.png" width="1" height="1"/></svg>'))
        self.attachments[0] = self.file("out/AR/figures/publish/flow.svg", "flow.svg")
        self.put("out/AR/story.md", (self.home / "AR/story.md").read_text("utf8") + "\n见[旁注](notes.md)、[合同](../../docs/合同.md)和[制度](../../docs/制度.md)。\n")

    def opened(self):
        return {Path(os.path.relpath(f, self.root)).as_posix() for f in json.loads(self.seen.read_text("utf8")) if Path(f).is_absolute() and Path(f).anchor == self.root.anchor}

    def untouched(self, out):
        self.assertEqual(set(), self.opened() & set(self.UNSIGNED), out)

    def test_each_entry_opens_only_what_the_request_lists(self):
        self.answer(source_refs=["docs/制度.md"])
        run = lambda *args: self.node(CLI, *args, "--feature", self.TICKET, "--request-file", self.request, "--json")
        out = run("check")
        self.untouched(out)
        self.assertIn("docs/制度.md", self.opened())
        self.assertEqual(set(self.UNSIGNED), {u["path"] for u in out["unverified"]}, out)
        self.assertFalse(any("制度" in p or "notes" in p for p in out["problems"]), out)

        out = self.archive()
        self.untouched(out)
        self.assertEqual("unresolved_links", out["reason"], out)
        self.assertEqual([], self.writes)

        opened = run("update", "--action", "inputs", "--update-id", "u1", "--request", "润色")
        self.untouched(opened)
        candidate = self.home / opened["candidates"]["AR/story.md"]
        candidate.write_text(candidate.read_text("utf8").replace("请求失败时提示并允许重试。", "请求失败时提示，并允许重试。"), encoding="utf8")
        out = run("update", "--action", "apply", "--update-id", "u1")
        self.assertEqual("closed", out["status"], out)
        self.untouched(out)
        self.assertEqual(set(self.UNSIGNED), {u["path"] for u in out["unverified"]}, out)
        self.assertFalse([m for m in run("update", "--action", "status")["comparison"]["changed"] if m["kind"] == "figure"])
        self.untouched(out)
        self.assertEqual("restored", run("update", "--action", "restore", "--update-id", "u1")["status"])
        self.untouched(out)

        # 范围里的件不见了是错误，不是“没有核”
        (self.root / "docs/制度.md").unlink()
        self.answer(source_refs=["docs/制度.md"])
        out = run("check")
        self.assertTrue(any("制度.md" in p for p in out["problems"]), out)

        # 请求认得出却没读到它这次交付了什么：不退回按目录读
        use_host_replies(self.root, delivery=[{"when": {}, "reply": {"status": "unavailable", "reason": "记录暂时读不到"}}])
        out = run("check")
        self.untouched(out)
        self.assertNotIn("out/AR/figures/publish/flow.svg", self.opened())
        self.assertEqual(["请求归属未核"], out["unverified_scope"][1:])
        # 没有原请求的本地稿照常按单读，单目录以外仍不读
        use_host_replies(self.root, requests=[], delivery=[])
        self.put("doc/features/LOCAL-9/AR/story.md", DRAFT + "\n见[旁注](notes.md)和[合同](../../../../docs/合同.md)。\n")
        self.put("doc/features/LOCAL-9/AR/notes.md", "旁注\n")
        out = self.node(CLI, "check", "--feature", "LOCAL-9", "--json")
        self.assertTrue(out["ok"], out)
        self.assertEqual((["docs/合同.md"], True, False), ([u["path"] for u in out["unverified"]], "doc/features/LOCAL-9/AR/notes.md" in self.opened(), "docs/合同.md" in self.opened()))

    def test_an_earlier_round_does_not_lend_its_files_to_this_request(self):
        """以前那一轮获准改过的图，这次的请求没有签入就不读，也不说它变没变。看图和 `check` 守同一个范围。"""
        chart, source, secret = "AR/figures/publish/chart.svg", "AR/story-src/figures/plan.mmd", "没有签入的步骤"
        text = (self.home / "AR/story.md").read_text("utf8") + "\n![图表](figures/publish/chart.svg)\n\n<!-- story-figure:plan:begin -->\n\n```mermaid\nflowchart LR\nA-->B\n```\n\n<!-- story-figure:plan:end -->\n"
        self.put("out/AR/story.md", text)
        self.put(f"out/{chart}", svg())
        self.put(f"out/{source}", "flowchart LR\nA-->B\n")
        others = "doc/reports/request/r2/component-design/request.json"
        run = lambda *args, at=self.request: self.node(CLI, *args, "--feature", self.TICKET, "--request-file", at, "--json")
        figures = lambda out: [m for m in out["comparison"]["changed"] if m["kind"] == "figure"]
        self.answer()
        opened = run("update", "--action", "inputs", "--update-id", "old", "--request", "改正文和图表", "--data", json.dumps({"targets": ["AR/story.md", chart]}))
        for rel, old, new in (("AR/story.md", "请求失败时提示并允许重试。", "请求失败时提示，并允许重试。"), (chart, "提交", "提交申请")):
            draft = self.home / opened["candidates"][rel]
            draft.write_text(draft.read_text("utf8").replace(old, new), encoding="utf8")
        done = run("update", "--action", "apply", "--update-id", "old")
        self.assertEqual(("closed", {"AR/story.md", chart}), (done["status"], set(done["ownedAfter"])), done)
        self.put(f"out/{chart}", svg("<text>别人换过</text>"))
        self.put(f"out/{source}", f"flowchart LR\nA-->{secret}\n")

        unsigned = {f"out/{chart}", f"out/{source}"}
        for name, at in (("同一张请求", self.request), ("另一张写同一处的请求", others)):
            with self.subTest(name):
                self.answer(request_file=at)
                delivered = json.loads((self.root / "framework/harness/host-read.json").read_text("utf8"))["delivery"][0]
                use_host_replies(self.root, delivery=[{**delivered, "when": {"request_file": at}}])
                out = run("check", at=at)
                self.assertLessEqual(unsigned, {u["path"] for u in out["unverified"]})
                self.assertEqual(set(), self.opened() & unsigned)
                shutil.rmtree(self.home / "AR/story-src/updates/new", ignore_errors=True)
                for args in (["status"], ["inputs", "--update-id", "new", "--request", "润色"], ["prepare", "--update-id", "new"]):
                    out = run("update", "--action", *args, at=at)
                    self.assertEqual((set(), []), (self.opened() & unsigned, figures(out)), args)
                    self.assertTrue(any(chart in m and "没有读" in m for m in out["comparison"]["missing_evidence"]), out["comparison"]["missing_evidence"])
                for where in ([], ["--candidate", out["candidates"]["AR/story.md"]]):
                    out = run("view", "--mode", "status", *where, at=at)
                    self.assertEqual(set(), self.opened() & unsigned, where)
                    self.assertNotIn(secret, json.dumps(out, ensure_ascii=False))
                    plan = next(f for f in out["figures"] if f["id"] == "plan")
                    self.assertEqual(("unverified", False, False), (plan["state"], plan["display_ready"], "figure_drift" in out), plan)

        self.answer(source_refs=[f"out/{source}"])
        self.assertIn(secret, json.dumps(run("view", "--mode", "status"), ensure_ascii=False), "签入了就照常读、照常比")

    def test_an_unsettled_owner_never_widens_what_is_read(self):
        """几张请求都管着这份稿，或请求索引读不了：各入口都不退回按目录、按链接或按旧记录去读，说清没核什么、怎样恢复，现稿和候选不动。"""
        at = f"doc/features/{self.TICKET}"
        home, text = self.root / at, self.home / "AR/story.md"
        text.write_text(text.read_text("utf8").replace("../../docs/", "../../../../docs/"), encoding="utf8")
        only = json.loads(json.dumps(self.answer(source_refs=["docs/制度.md"])).replace('"out/', f'"{at}/').replace('"out"', f'"{at}"'))
        shutil.move(self.home, home)
        signed = {f"{at}/AR/figures/publish/flow.svg", "docs/制度.md"}
        private = {f"{at}/AR/notes.md", "docs/合同.md", f"{at}/AR/figures/publish/secret.png"}
        def host(*requests):
            both = [{**only, "request_file": f"doc/reports/request/{n}/component-design/request.json"} for n in requests]
            use_host_replies(self.root, requests=[{k: d[k] for k in host_data("requests")["items"][0]} for d in both],
                             delivery=[{"when": {"request_file": d["request_file"]}, "reply": host_reply("delivery", d)} for d in both])
        run = lambda *args, named=False: self.node(CLI, *args, "--feature", self.TICKET, *(["--request-file", self.request] if named else []), "--json")
        update = lambda action, uid=None, **kw: run("update", "--action", action, *(["--update-id", uid, "--request", "润色"] if uid else []), **kw)
        kept = lambda: {p.relative_to(home).as_posix(): p.read_bytes() for p in home.rglob("*") if p.is_file()}
        def closed(out):
            """没签入的一件没开，签入的也因为定不下是哪张而没开，图和附件目录没列过。"""
            self.assertEqual(set(), self.opened() & {*private, *signed, f"{at}/AR/figures/publish", f"{at}/AR/attachments", f"{at}/AR/story-src/figures/flow.svg"}, out)
            return out

        # 只有一张请求时结过一轮；旧记录里还留着当年按目录记下、并没有签入的图
        host("r1")
        first = update("inputs", "old")
        polished = home / first["candidates"]["AR/story.md"]
        polished.write_text(polished.read_text("utf8").replace("请求失败时提示并允许重试。", "请求失败时提示，并允许重试。"), encoding="utf8")
        self.assertEqual("closed", update("apply", "old")["status"])
        journal = home / "AR/story-src/updates/old/record.json"
        record, secret = json.loads(journal.read_text("utf8")), {"id": "x", "path": "AR/figures/publish/secret.png", "sha256": "0" * 64}
        record["closed_figures"].append(secret)
        record["originalAssets"].append(secret)
        journal.write_text(json.dumps(record), encoding="utf8")
        update("status")
        self.assertEqual(set(), self.opened() & private, "唯一一张请求时也不读旧记录里没签入的图")

        for name in ("two", "gone"):
            with self.subTest(name):
                host("r1", "r2")
                if name == "gone":
                    use_host_replies(self.root, requests={"status": "unavailable", "reason": "请求索引读不了", "recovery": "恢复索引后重跑"})
                shutil.rmtree(home / "AR/story-src/updates/new", ignore_errors=True)
                before = kept()
                listed = closed(update("status"))
                self.assertIn({"two": "--request-file", "gone": "查不清"}[name], listed["pending"][0])
                self.assertTrue(any("flow.svg" in m and "没有读" in m for m in listed["comparison"]["missing_evidence"]), listed["comparison"]["missing_evidence"])
                self.assertFalse([m for m in listed["comparison"]["changed"] if m["kind"] == "figure"])
                looked = closed(run("check"))
                if name == "two":
                    self.assertEqual(("ambiguous_request", 2), (looked["error"]["rule"], len(looked["candidates"])))
                else:
                    self.assertIn("请求归属未核", looked["unverified_scope"])
                    self.assertLessEqual({*private, *signed} - {f"{at}/AR/figures/publish/secret.png"}, {u["path"] for u in looked["unverified"]})
                    self.assertEqual("恢复索引后重跑", looked["request_query"]["recovery"])
                self.assertFalse(closed(run("view", "--mode", "status")).get("figures"))
                self.assertIn(closed(self.publish("--status"))["blocked_by"][0]["reason"], ("ambiguous_request", "host_state_unavailable"))
                self.assertFalse(closed(self.publish("--archive"))["ok" if name == "two" else "status"] in (True, "success"))
                self.assertEqual(before, kept(), "只读入口写了盘")

                opened = closed(update("inputs", "new"))
                self.assertEqual(["owner_unverified"], [b["reason"] for b in opened["apply_blocked_by"]])
                draft = home / opened["candidates"]["AR/story.md"]
                draft.write_text(draft.read_text("utf8").replace("提示，并", "提示并"), encoding="utf8")
                closed(update("prepare", "new"))
                blocked = closed(update("apply", "new"))
                self.assertEqual(("apply_blocked", "owner_unverified"), (blocked["status"], blocked["reason"]), blocked)
                self.assertTrue(blocked["recovery"])
                undo = closed(update("restore", "old"))
                self.assertEqual(("restore_blocked", "owner_unverified", ["AR/story.md"]), (undo["status"], undo["reason"], [w["path"] for w in undo["would_restore"]]), undo)
                now = kept()
                self.assertEqual(before, {k: v for k, v in now.items() if k in before})
                self.assertEqual([], self.writes)

        # 指明一张以后：签入的照常读，没签入的和旧记录里的仍不读，原编号接着办得完
        host("r1", "r2")
        out = run("check", named=True)
        self.assertEqual((signed, set()), (self.opened() & signed, self.opened() & private), out)
        self.assertEqual("closed", update("apply", "new", named=True)["status"])
        self.assertEqual(set(), self.opened() & private)
        self.assertEqual("restored", update("restore", "new", named=True)["status"])
        self.assertEqual(set(), self.opened() & private)


class WhoseReceipt(Scene):
    """收件由谁交付、关联哪张外部单、这次传到哪张单，是三件事。哪样不对都不传，状态和执行说的一样。"""

    def both(self, reason, *args):
        """查现状和真去归档给同一个原因，平台一次都没写。"""
        why = lambda out: out["blocked_by"][0]["reason"] if "blocked_by" in out else out.get("reason") or out["error"]["rule"]  # noqa: E731
        sheet = self.publish("--status", "--request-file", self.request, *args)
        self.assertFalse(sheet.get("ready") or sheet.get("next_args"), sheet)
        self.assertEqual((reason, reason), (why(sheet), why(self.archive(*args))), sheet)
        self.assertEqual(([], b"A"), (self.writes, self.page.read_bytes()))
        return sheet

    def test_the_same_number_from_another_provider_cannot_lend_its_receipt(self):
        self.answer(plugin_id="other-tracker")
        self.both("request_target_mismatch")
        self.assertEqual("request_target_mismatch", self.managed()["reason"])
        for provider in ("other-writer", None):
            with self.subTest(provider=provider):
                self.answer(publication={"plugin_id": provider})
                self.both("publication_provider_mismatch")
        self.assertEqual("success", self.managed()["status"], "受管动作由宿主按归档绑定调用，宿主没写提供方时不拦")

    def test_only_the_same_provider_and_target_can_hold_this_upload_back(self):
        """状态和执行都看同一目标的其他请求；别的提供方恰好同号的待办不相干。"""
        busy = {"request_file": "doc/reports/request/r2/component-design/request.json", "subject_id": "OTHER", "output_root": "elsewhere", "pending_operation_id": "f" * 64}
        self.answer(busy)
        sheet = self.both("managed_archive_pending")
        self.assertEqual(busy["request_file"], sheet["blocked_by"][0]["request_file"])
        self.answer({**busy, "locator": f"local:doc/features/{self.TICKET}/inbox"})
        self.assertEqual(busy["request_file"], self.both("managed_archive_pending")["blocked_by"][0]["request_file"], "写成本地目录的也是同一张单")
        self.answer({**busy, "plugin_id": "other-tracker"})
        sheet = self.publish("--status", "--request-file", self.request)
        self.assertEqual((True, []), (sheet["ready"], sheet["blocked_by"]))
        self.assertEqual("success", self.node(CLI, *sheet["next_args"], "--json")["status"])

    def test_a_folder_names_the_ticket_only_when_it_is_the_tickets_own(self):
        """原请求记的是单目录时，仍是同一张单；是哪张单和让不让联网是两回事，归档目标还得写平台上的单号。"""
        here = f"local:doc/features/{self.TICKET}"
        for locator in (f"{here}/AR", "local:doc/features", "local:doc/features/OTHER", f"local:elsewhere/{self.TICKET}"):
            with self.subTest(locator):
                self.answer(locator=locator)
                self.both("request_target_mismatch")
        self.answer(locator=here)
        sheet = self.publish("--status", "--request-file", self.request)
        self.assertEqual((True, []), (sheet["ready"], sheet["blocked_by"]))
        self.assertEqual("invalid_external_locator", self.managed(self.payload(locator=here))["reason"])
        self.assertEqual([], self.writes)

    def test_a_missing_channel_script_shows_up_before_anyone_tries(self):
        (self.root / "doc/extensions/devops/adapters/scripts/archive.js").unlink()
        self.both("adapter_missing")

    def local(self, **over):
        """本地稿正式核收过，收件时没有关联任何外部单，也没有正式设计。"""
        return self.answer(subject_id="LOCAL-1", locator=None, plugin_id=None, external_source=None, basis={"kind": "sources", "sha256": "c" * 64}, request={"complete": True, "target": "publication"}, **over)

    def test_a_locally_received_draft_goes_to_the_one_target_the_user_named(self):
        self.local()
        signed = {p: p.read_bytes() for p in self.home.rglob("*") if p.is_file()}
        sheet = self.publish("--status", "--request-file", self.request)
        self.assertTrue(sheet["ready"], sheet)
        self.assertIn(self.TICKET, sheet["authorization"])
        self.assertEqual("selection_required", self.archive()["reason"], "目标是这次才给的，要先核对清单")
        out = self.node(CLI, *sheet["next_args"], "--json")
        self.assertEqual("baseline_unknown", out["reason"], "没取过件就不知道平台上原来是什么，不能直接盖")
        self.assertEqual([], self.writes)
        self.assertEqual("selection_required", self.archive("--confirm-remote", json.dumps(out["remote_version"]))["reason"], "覆盖确认要连同看过的那一版正文和附件一起给")
        done = self.node(CLI, *sheet["next_args"], "--confirm-remote", json.dumps(out["remote_version"]), "--json", fault=self.REFUSE % "interface.md")
        self.assertEqual("write_state_unknown", done["reason"], done)

        # 没核清的操作记在目标单名下：另一份没有关联外部单的稿也传这张单时，同样看得见它
        target = self.root / "doc/features" / self.TICKET
        self.assertTrue((target / "AR/story-src/publish.json").is_file())
        self.assertEqual([b"A"], [p.read_bytes() for p in (target / ".backups/cloud").glob("*")])
        self.assertEqual(signed, {p: p.read_bytes() for p in self.home.rglob("*") if p.is_file()}, "正式稿目录被写了东西")
        blocked = self.archive("--selection-sha256", sheet["selection_sha256"])
        self.assertEqual("write_state_unknown", blocked["reason"], blocked)
        self.assertEqual("success", self.node(CLI, *done["next_args"], "--json")["status"])
        self.assertEqual((["design.md", "flow.svg", "interaction.md", "interface.md"], self.payload()["document"]["sha256"]), (self.writes, sheet["document"]["sha256"]))
        self.assertEqual("restored", self.publish("--restore")["status"])
        self.assertEqual(b"A", self.page.read_bytes())

    def test_a_locally_received_draft_that_no_longer_holds_stays_home(self):
        self.page.unlink()
        for name, over in {"正文被改": {}, "审读失效": {"publication": {"review": {"required": True, "verdict": "ready", "current": False}}}, "由别的插件交付": {"publication": {"plugin_id": "other"}},
                           "依据有缺口": {"origin_gap": "应有正式设计却没有"}}.items():
            with self.subTest(name):
                self.local(**over)
                story = self.home / "AR/story.md"
                kept = story.read_bytes()
                if not over:
                    story.write_bytes(kept + "\n改\n".encode("utf8"))
                sheet = self.publish("--status", "--request-file", self.request)
                self.assertFalse(sheet["ready"], sheet)
                self.assertEqual(sheet["blocked_by"][0]["reason"], self.archive("--selection-sha256", sheet["selection_sha256"])["reason"])
                story.write_bytes(kept)
        self.assertEqual([], self.writes)
        # 平台上证实没有这一页时可以首次创建；受管动作也认这种依据
        self.local()
        sheet = self.publish("--status", "--request-file", self.request)
        self.assertEqual("baseline_unknown" if self.page.exists() else "success", self.node(CLI, *sheet["next_args"], "--json")["status"])
        self.assertEqual(4, len(self.writes))

    def test_a_managed_archive_accepts_a_basis_made_of_business_sources(self):
        self.assertEqual("success", self.managed(self.payload(basis={"kind": "sources", "sha256": "c" * 64}))["status"])
        self.assertEqual("invalid_payload", self.managed(self.payload(basis={"kind": "guessed", "sha256": "c" * 64}), malformed=True)["reason"])


class SamePlaceTwoWriters(Scene):
    """V14：同一目标上别人的待办、平台版本和渠道能力，哪样说不清都不写。"""

    OTHER = {"request_file": "doc/reports/request/r2/component-design/request.json", "subject_id": "OTHER", "output_root": "elsewhere"}

    def elsewhere(self, **item):
        """另一个输出目录里留着一次没核清的归档。"""
        op = {"id": "standalone-old", "seq": 1, "baseline_scope": {"target": "exists", "revision": "v0", "document_sha256": sha("Z"), "attachments": []}, "expected_references": [],
              "items": {BODY: {"local_path": "AR/story.md", "local_sha256": sha("OLD"), "remote_path": "design.md", "expected_remote_sha256": sha("Z"), **item}}}
        self.put("elsewhere/AR/story-src/publish.json", json.dumps({"schema": 1, "feature": self.TICKET, "archive": op}))

    def second(self, home="outB"):
        """同一张单的另一张请求：正文和附件字节都一样，有自己的正式收件。以后的动作都以它的身份办，返回原来那张请求的宿主回答。"""
        first = self.answer()
        if home != self.HOME:
            shutil.copytree(self.home / "AR", self.root / home / "AR", ignore=shutil.ignore_patterns("publish.json", "publish-history"))
        move = lambda rows: json.loads(json.dumps(rows).replace(f'"{self.HOME}/', f'"{home}/'))  # noqa: E731
        self.attachments, self.uses = move(self.attachments), move(self.uses)
        self.HOME, self.home, self.request = home, self.root / home, self.OTHER["request_file"]
        self.put(self.request, "")
        self.answer(also=[first])
        return first

    def test_the_same_bytes_from_another_request_are_recorded_as_its_own(self):
        """别的请求刚把同样的字节写到平台：这张请求不重发，但要有自己的记录，状态查得到自己的结果，不借别人的操作号。"""
        done = self.archive()
        self.assertEqual("success", done["status"])
        a = self.request, self.HOME
        self.second()
        ask = lambda request: self.publish("--status", "--request-file", request)  # noqa: E731
        sheet = ask(self.request)
        self.assertEqual((False, None, True), (sheet["matches_readback"], sheet["last_confirmed"], sheet["ready"]), sheet)
        mine = self.node(CLI, *sheet["next_args"], "--json")
        self.assertEqual(("success", False), (mine["status"], mine.get("reused", False)), mine)
        self.assertNotEqual(done["archive_id"], mine["archive_id"])
        op = self.record()
        self.assertEqual((mine["archive_id"], self.request, f"{self.HOME}/AR/story.md"), (op["id"], op["request_file"], op["items"][BODY]["local_path"]))
        sheet = ask(self.request)
        self.assertEqual((True, mine["archive_id"], [done["archive_id"]]), (sheet["matches_readback"], sheet["last_confirmed"]["id"], [r["archive_id"] for r in sheet["restorable"]]), sheet)
        self.assertEqual([], end_target.story_submitted(self.root, "doc/features", self.TICKET, self.system, native_publication={"output_root": self.HOME, "request_file": self.request}))
        again = self.archive()
        self.assertEqual((True, mine["archive_id"]), (again["reused"], again["archive_id"]))
        # 原来那张请求的成功还查得到，也核得清，只是平台后来又由别人写过
        sheet = ask(a[0])
        self.assertEqual((done["archive_id"], done["archive_id"], False), (sheet["last_confirmed"]["id"], self.record(a[1])["id"], sheet["matches_readback"]), sheet)
        self.assertEqual("success", self.publish("--archive", "--archive-id", done["archive_id"], "--recover-only")["status"])
        self.assertEqual((4, []), (len(self.writes), self.backups()))
        self.assertEqual(("restored", b"A"), (self.publish("--restore")["status"], self.page.read_bytes()))

    def test_the_host_asking_for_the_second_request_records_it_too(self):
        """受管入口也一样：回执和记录都是这张请求自己的，平台一次都不多写。"""
        done = self.managed()
        self.assertEqual("success", done["status"], done)
        old = self.record()["id"]
        self.second()
        self.baseline = {k: v for k, v in self.publish("--status", "--request-file", self.request, "--remote")["remote_version"].items() if k != "document_sha256"}
        out = self.managed()
        self.assertEqual(("success", 4), (out["status"], len(self.writes)), out)
        self.assertEqual((self.request, True), (self.record()["payload"]["request_file"], old != self.record()["id"]))
        self.assertTrue(self.publish("--status", "--request-file", self.request)["matches_readback"])

    def test_two_requests_kept_in_one_folder_do_not_lend_each_other_results(self):
        """记录放在同一个目录，也要看是替哪张请求做的。"""
        done = self.archive()
        self.second(self.HOME)
        sheet = self.publish("--status", "--request-file", self.request)
        self.assertFalse(sheet["matches_readback"])
        self.assertIn("doc/reports/request/r1/", "".join(sheet["readback_changes"]))
        mine = self.archive()
        self.assertEqual(("success", False, True), (mine["status"], mine.get("reused", False), mine["archive_id"] != done["archive_id"]), mine)
        self.assertTrue(self.publish("--status", "--request-file", self.request)["matches_readback"])
        self.assertEqual((4, [b"A"]), (len(self.writes), self.backups()))

    def test_a_draft_whose_ticket_has_no_folder_yet_does_not_pick_up_someone_elses_record(self):
        """收件时没有关联外部单的稿，记录放在目标单自己的目录。那里还没有记录时就是没有，不拿别处的顶替，旧记录没写是哪张请求的也一样。"""
        self.assertEqual("success", self.archive()["status"])
        file = self.home / "AR/story-src/publish.json"
        record = json.loads(file.read_text("utf8"))
        del record["archive"]["request_file"]
        file.write_text(json.dumps(record), encoding="utf8")
        first = self.second()
        self.answer(also=[first], subject_id="LOCAL-1", locator=None, plugin_id=None, external_source=None, basis={"kind": "sources", "sha256": "c" * 64}, request={"complete": True, "target": "publication"})
        sheet = self.publish("--status", "--request-file", self.request)
        self.assertEqual((False, None, True), (sheet["matches_readback"], sheet["last_confirmed"], sheet["ready"]), sheet)
        done = self.node(CLI, *sheet["next_args"], "--json")
        self.assertEqual(("success", False, 4), (done["status"], done.get("reused", False), len(self.writes)), done)
        self.assertEqual(done["archive_id"], self.record(f"doc/features/{self.TICKET}")["id"])
        self.assertTrue(self.publish("--status", "--request-file", self.request)["matches_readback"])

    def half(self, home, **over):
        """原请求只写成三件，剩一件说明被拒。之后换成另一张请求来办：它的正式清单里没有那一件。返回那次归档、原请求和它的宿主回答。"""
        request, home_a = self.request, self.HOME
        done = self.archive(fault=self.REFUSE % "interface.md")
        self.assertEqual(("write_state_unknown", 3, "not_written"), (done["reason"], len(self.writes), self.states(done)["interface.md"]), done)
        first = self.second(home)
        self.attachments, self.uses = self.attachments[:2], self.uses[:2]
        self.answer(also=[{**first, **over}])
        return done, request, home_a, first

    def follow(self, out):
        """照回件给的下一步一直做下去，做到没有下一步为止。"""
        steps = []
        while out.get("next_args") and len(steps) < 5:
            out = self.node(CLI, *out["next_args"], "--json")
            steps.append(out)
        return steps

    def test_another_requests_unfinished_upload_is_neither_finished_nor_forgotten(self):
        """别的请求还差一件没传：这张请求查得到是谁的、卡在哪，照回件怎么走、指名补写都传不出那一件；明确回到原请求才补，而且只补那一件。"""
        for name, home in (("两个输出根", "outB"), ("同一输出根", "out")):
            with self.subTest(name):
                done, a, home_a, first = self.half(home)
                b, ref, kept = self.request, done["archive_id"], (self.root / home_a / "AR/story-src/publish.json").read_bytes()
                sheet = self.publish("--status", "--request-file", b)
                self.assertEqual((False, None, None, ref, a), (sheet["ready"], sheet["selection_sha256"], sheet["next_args"], sheet["pending_operation"]["archive_id"], sheet["pending_operation"]["request_file"]), sheet)
                self.assertEqual([("write_state_unknown", a)], [(r["reason"], r["request_file"]) for r in sheet["blocked_by"]])
                self.assertIn(f"--request-file {a}", sheet["blocked_by"][0]["text"])
                self.assertEqual(kept, (self.root / home_a / "AR/story-src/publish.json").read_bytes(), "查现状改了那张请求的记录")
                out = self.archive()
                self.assertEqual(("write_state_unknown", a, None), (out["reason"], out["pending_operation"]["request_file"], out["next_args"]), out)
                now = json.dumps(out["remote_version"])
                rest = f"{home_a}/AR/attachments/interface.md"
                for args in (["--recover-only"], ["--resume-paths", rest, "--confirm-remote", now]):
                    out = self.archive("--archive-id", ref, *args)
                    self.assertEqual(("request_target_mismatch", a, None), (out["reason"], out["request_file"], out["next_args"]), out)
                self.assertEqual((3, None, [b"A"]), (len(self.writes), self.remote("interface.md"), [p.read_bytes() for p in (self.root / home_a / ".backups/cloud").glob("*")]))
                self.assertEqual(ref, self.record(home_a)["id"])
                self.assertTrue(end_target.story_submitted(self.root, "doc/features", self.TICKET, self.system, native_publication={"output_root": home, "request_file": b}))

                # 明确回到原请求：先核，零写入；获准后沿同一个编号只补那一件
                sheet = self.publish("--status", "--request-file", a)
                self.assertEqual(([], a), (sheet["blocked_by"], sheet["pending_operation"]["request_file"]))
                check = self.node(CLI, *sheet["next_args"], "--json")
                self.assertEqual(("write_state_unknown", a, 3), (check["reason"], check["request_file"], len(self.writes)), check)
                steps = self.follow(check)
                self.assertEqual([("success", ref, True)], [(s["status"], s["archive_id"], s["matches_readback"]) for s in steps])
                self.assertEqual(["design.md", "flow.svg", "interaction.md", "interface.md"], self.writes)
                # 原请求办完了，这张请求仍按自己的清单另行归档，不借它的结果
                sheet = self.publish("--status", "--request-file", b)
                self.assertEqual((False, True), (sheet["matches_readback"], sheet["ready"]), sheet)
                self.assertEqual(("success", 4), (self.node(CLI, *sheet["next_args"], "--json")["status"], len(self.writes)))
                self.assertTrue(self.publish("--status", "--request-file", b)["matches_readback"])
            self.doCleanups()
            self.HOME = "out"
            self.setUp()

    def test_a_status_without_a_named_request_names_the_owner_all_the_way(self):
        """没指明请求时，回件里的每一步都写着是替哪张请求办的，接着做的人不会半路换了身份。"""
        done, a, _, first = self.half("outB")
        sheet = self.publish("--status")
        self.assertEqual((a, a), (sheet["pending_operation"]["request_file"], sheet["next_args"][sheet["next_args"].index("--request-file") + 1]), sheet)
        check = self.node(CLI, *sheet["next_args"], "--json")
        self.assertEqual((a, 3), (check["next_args"][check["next_args"].index("--request-file") + 1], len(self.writes)), check)
        # 这份稿唯一对得上的是另一张请求时，等于已经选了它，同样不给别人的下一步
        shutil.copytree(self.home, self.root / "doc/features" / self.TICKET, dirs_exist_ok=True)
        self.HOME, self.home = f"doc/features/{self.TICKET}", self.root / "doc/features" / self.TICKET
        for rows in (self.attachments, self.uses):
            rows[:] = json.loads(json.dumps(rows).replace('"outB/', f'"{self.HOME}/'))
        self.answer(also=[first])
        sheet = self.publish("--status")
        self.assertEqual((self.request, a, None), (sheet["request_file"], sheet["pending_operation"]["request_file"], sheet["next_args"]), sheet)
        # 归档号能唯一定位，单独核它仍然可以
        out = self.publish("--archive", "--archive-id", done["archive_id"], "--recover-only")
        self.assertEqual(("write_state_unknown", a, 3), (out["reason"], out["request_file"], len(self.writes)), out)

    def test_an_unfinished_upload_with_no_known_owner_is_only_checked(self):
        """旧记录没写是替哪张请求做的：待办和证据都留着，按编号核得了，补不了，也不拿现在这张顶替。"""
        done, *_ = self.half("outB")
        file = self.root / "out/AR/story-src/publish.json"
        record = json.loads(file.read_text("utf8"))
        del record["archive"]["request_file"]
        file.write_text(json.dumps(record), encoding="utf8")
        sheet = self.publish("--status", "--request-file", self.request)
        self.assertEqual((False, None, [None]), (sheet["ready"], sheet["pending_operation"]["request_file"], [r["request_file"] for r in sheet["blocked_by"]]), sheet)
        steps = self.follow(sheet)
        self.assertEqual([("write_state_unknown", None)], [(s["reason"], s["next_args"]) for s in steps], "只核一次，不给补写")
        out = self.archive("--archive-id", done["archive_id"], "--resume-paths", "out/AR/attachments/interface.md", "--confirm-remote", json.dumps(steps[0]["remote_version"]))
        self.assertEqual(("write_state_unknown", 3, None), (out["reason"], len(self.writes), self.remote("interface.md")), out)
        self.assertEqual(done["archive_id"], self.record("out")["id"])

    def test_an_unfinished_upload_under_another_provider_does_not_hold_this_one(self):
        """另一个提供方恰好同号的单，它目录里没办完的记录不相干。"""
        done, *_ = self.half("outB", plugin_id="other-tracker")
        sheet = self.publish("--status", "--request-file", self.request)
        self.assertEqual((None, []), (sheet["pending_operation"], sheet["blocked_by"]), sheet)
        self.assertEqual("request_target_mismatch", self.publish("--archive", "--archive-id", done["archive_id"], "--recover-only", "--request-file", "doc/reports/request/r1/component-design/request.json")["error"]["rule"])

    def test_matching_bytes_do_not_stand_in_for_the_second_requests_own_conditions(self):
        """平台上的字节和要传的一模一样，也替代不了这张请求自己的收件、提供方、目标、审读和没核清的旧账。"""
        self.assertEqual("success", self.archive()["status"])
        first = self.second()
        why = lambda out: out.get("reason") or out["error"]["rule"]  # noqa: E731
        cases = {"formal_receipt_required": dict(publication={"preview_only": True, "local_current": False}), "publication_provider_mismatch": dict(publication={"plugin_id": "other"}),
                 "review_required": dict(publication={"review": {"required": True, "verdict": "ready", "current": False}}), "request_target_mismatch": dict(locator="AR999"),
                 "managed_archive_pending": dict(also=[{**first, "pending_operation_id": "f" * 64}])}
        for reason, over in cases.items():
            with self.subTest(reason):
                self.answer(**{"also": [first], **over})
                out = self.archive()
                self.assertEqual((reason, False, 4), (why(out), (self.home / "AR/story-src/publish.json").exists(), len(self.writes)), out)
                self.assertFalse(self.publish("--status", "--request-file", self.request).get("matches_readback"))
        with self.subTest("别处还有一次没了结的写入"):
            self.answer(self.OTHER | {"request_file": "doc/reports/request/r3/component-design/request.json"}, also=[first])
            self.elsewhere(pending=True)
            out = self.archive()
            self.assertEqual(("waiting", "standalone-old", 4), (out["status"], out["pending_operation"]["archive_id"], len(self.writes)), out)

    def test_an_unsettled_write_from_another_request_stops_both_entrances(self):
        self.answer({**self.OTHER, "pending_operation_id": "f" * 64})
        first = self.managed()
        self.assertEqual("write_state_unknown", first["reason"], "渠道里查不到那次操作，不等于它没有发出")
        self.assertIn(self.OTHER["request_file"], first["unlock_condition"])
        self.assertEqual("managed_archive_pending", self.archive()["reason"])
        self.assertEqual([], self.writes)

        self.answer(self.OTHER)
        self.elsewhere(pending=True)
        self.baseline = self.page_is(b"Z", "v1")
        self.answer(self.OTHER)
        for out in (self.managed(), self.archive()):
            self.assertEqual("write_state_unknown", out["reason"], out)
            self.assertEqual("standalone-old", out["pending_operation"]["archive_id"])
        now = {k: v for k, v in self.publish("--status", "--request-file", self.request, "--remote")["remote_version"].items() if k != "document_sha256"}
        for out in (self.archive(*self.confirmed(now)), self.overwrite(now)):
            self.assertEqual("write_state_unknown", out["reason"], "旧操作还没核清，覆盖确认也不能跳过它")
        self.assertEqual([], self.writes)

    def test_a_group_nobody_proved_elsewhere_holds_the_target_too(self):
        """另一个输出目录里的旧操作每件都写成了，只缺引用证明。换个目录、换个入口、确认覆盖都越不过去；证明补上以后它才让开。"""
        self.elsewhere(readback={"sha256": sha("OLD"), "at": "2026-12-01T00:00:00Z"}, written_at="2026-12-01T00:00:00Z")
        doc = json.loads((self.root / "elsewhere/AR/story-src/publish.json").read_text("utf8"))
        doc["archive"]["requires_reference_evidence"] = True
        self.put("elsewhere/AR/story-src/publish.json", json.dumps(doc))
        now = self.baseline = self.page_is(b"OLD", "v1")
        self.answer(self.OTHER)
        sheet = self.publish("--status", "--request-file", self.request)
        self.assertEqual((False, None, "standalone-old"), (sheet["ready"], sheet["selection_sha256"], sheet["pending_operation"]["archive_id"]))
        self.prove(False)
        for out in (self.managed(), self.archive(), self.archive(*self.confirmed(now)), self.overwrite(now)):
            self.assertEqual(("write_state_unknown", "standalone-old"), (out["reason"], out["pending_operation"]["archive_id"]), out)
        self.assertEqual(([], b"OLD"), (self.writes, self.page.read_bytes()))
        self.prove(True)
        self.assertEqual("success", self.managed()["status"])
        self.assertIn("remote-readback", self.record("elsewhere")["composite_readback"]["reference_evidence"])

    def test_a_settled_conflict_is_replaced_only_after_the_user_confirms_this_exact_version(self):
        self.elsewhere(readback={"sha256": sha("OLD"), "at": "2026-12-01T00:00:00Z"}, written_at="2026-12-01T00:00:00Z")
        doc = json.loads((self.root / "elsewhere/AR/story-src/publish.json").read_text("utf8"))
        doc["archive"]["items"]["note.md"] = {"local_path": "AR/note.md", "local_sha256": sha("N"), "remote_path": "note.md", "expected_remote_sha256": None}
        self.put("elsewhere/AR/story-src/publish.json", json.dumps(doc))
        self.page.write_bytes(b"THIRD")
        now = {"revision": f"sha256:{composite(sha('THIRD'))}", "sha256": composite(sha("THIRD"))}
        # 载荷的基线恰好等于第三方改后的那一版，不等于用户同意覆盖它
        self.baseline = now
        self.answer(self.OTHER)
        out = self.managed()
        self.assertEqual(("version_conflict", now), (out["reason"], out["remote_version"]), out)
        self.assertEqual("version_conflict", self.archive()["reason"])
        self.assertEqual("version_conflict", self.archive(*self.confirmed({**now, "revision": "older"}))["reason"])
        self.assertEqual("selection_required", self.archive("--confirm-remote", json.dumps(now))["reason"], "只说平台那一版，没说看过的是本地哪一版")
        self.assertEqual(([], b"THIRD"), (self.writes, self.page.read_bytes()))
        self.assertFalse(list(self.home.glob("AR/story-src/publish.json")))

        # 新的一次一件都没发出去：旧操作没有被取代，待办还在
        self.assertEqual("permission_denied", self.archive(*self.confirmed(now), fault=self.REFUSE % "design.md")["reason"])
        self.assertEqual("standalone-old", self.publish("--status", "--request-file", self.request)["pending_operation"]["archive_id"])
        # 确认之后本地又改过：许可只对看过的那一版有效
        yes, story = self.confirmed(now), self.home / "AR/story.md"
        seen = story.read_bytes()
        story.write_bytes(seen + "\n确认后又改的一句\n".encode("utf8"))
        self.answer(self.OTHER)
        self.assertEqual("selection_mismatch", self.archive(*yes)["reason"])
        story.write_bytes(seen)
        self.answer(self.OTHER)
        self.assertEqual(([], b"THIRD"), (self.writes, self.page.read_bytes()))

        sent = self.archive(*yes)
        self.assertEqual("success", sent["status"], sent)
        self.assertEqual({b"THIRD"}, set(self.backups()), "放行覆盖前没有先备份第三方那一版")
        op = json.loads((self.home / "AR/story-src/publish.json").read_text("utf8"))["archive"]
        self.assertEqual([("standalone-old", now)], [(s["operation_id"], s["confirmed_version"]) for s in op["supersedes"]])
        # 之后不再被那次旧操作挡住
        self.put("out/AR/story.md", (self.home / "AR/story.md").read_text("utf8") + "\n新的一句\n")
        self.answer(self.OTHER)
        self.assertEqual("success", self.archive()["status"])

    def test_a_managed_overwrite_needs_the_confirmation_itself(self):
        """宿主把用户的覆盖确认交给动作后，受管入口才能在旧冲突之后另起一次。"""
        self.elsewhere(readback={"sha256": sha("OLD"), "at": "2026-12-01T00:00:00Z"}, written_at="2026-12-01T00:00:00Z")
        doc = json.loads((self.root / "elsewhere/AR/story-src/publish.json").read_text("utf8"))
        doc["archive"]["items"]["note.md"] = {"local_path": "AR/note.md", "local_sha256": sha("N"), "remote_path": "note.md", "expected_remote_sha256": None}
        self.put("elsewhere/AR/story-src/publish.json", json.dumps(doc))
        self.page.write_bytes(b"THIRD")
        self.baseline = {"revision": f"sha256:{composite(sha('THIRD'))}", "sha256": composite(sha("THIRD"))}
        self.answer(self.OTHER)
        self.assertEqual("version_conflict", self.managed(overwrite_confirmation=None)["reason"])
        self.assertEqual("version_conflict", self.overwrite({**self.baseline, "revision": "7"})["reason"], "确认的是另一版")
        self.assertEqual([], self.writes)
        self.assertEqual("success", self.overwrite(self.baseline)["status"])
        op = json.loads((self.home / "AR/story-src/publish.json").read_text("utf8"))["archive"]
        self.assertEqual("user_message:m2", op["supersedes"][0]["confirmed_by"])

    def test_an_overwrite_permission_covers_one_exact_version_only(self):
        """覆盖许可只对那一个版本有效：载荷的基线就是获准覆盖的那一版，两处矛盾不写；许可不进操作编号；平台再变、本地换过都作废。"""
        old, seen = self.payload(), self.page_is(b"THIRD", "v2")
        yes, payload = {**seen, "user_ref": "user_message:m2"}, self.payload(baseline=seen)
        self.assertEqual("version_conflict", self.managed(old)["reason"])
        self.assertEqual("invalid_payload", self.managed(payload, overwrite_confirmation=seen, malformed=True)["reason"], "没有用户许可的定位")
        for name, contradiction in {"旧基线带新版许可": (old, yes), "许可的版本号不同": (payload, {**yes, "revision": "v1"}), "许可的摘要不同": (payload, {**yes, "sha256": "0" * 64}),
                                    "基线是没有这一页": (self.payload(baseline={"kind": "absent"}), yes)}.items():
            with self.subTest(name):
                out = self.managed(contradiction[0], overwrite_confirmation=contradiction[1])
                self.assertEqual("invalid_payload", out["reason"])
                self.assertIn("不是同一版", out["unlock_condition"])
        story = self.home / "AR/story.md"
        kept = story.read_bytes()
        story.write_bytes(kept + b"\nlater\n")
        self.assertEqual("document_changed", self.managed(payload, overwrite_confirmation=yes)["reason"], "确认之后本地换过版")
        story.write_bytes(kept)
        self.page_is(b"THIRD", "v3")
        self.assertEqual("version_conflict", self.managed(payload, overwrite_confirmation=yes)["reason"], "内容没变，版本又动过")
        self.page_is(b"THIRD", "v2")
        self.env["T_DETAIL"] = str(self.page.parent / "detail.json")
        out = self.managed(payload, overwrite_confirmation=yes, fault=self.BUMP % "putBody")
        self.assertEqual("version_conflict", out["reason"], "核过以后、写之前平台又变了一次")
        self.assertEqual(([], b"THIRD"), (self.writes, self.page.read_bytes()))
        self.page_is(b"THIRD", "v2")
        self.assertEqual("success", self.managed(payload, overwrite_confirmation=yes)["status"])
        self.assertEqual((sha(canonical(payload)), yes), (self.record()["operation_id"], self.record()["overwrite_confirmation"]))
        self.assertEqual({b"THIRD"}, set(self.backups()))

    #: 写的那一刻平台换了版本号，正文字节没变
    BUMP = """(next, method, p) => { if (method === '%s') { const fs = require('node:fs'), f = process.env.T_DETAIL, d = JSON.parse(fs.readFileSync(f, 'utf8'));
      d.sources['design.md'].revision = 'v9'; fs.writeFileSync(f, JSON.stringify(d)); } return next(method, p); }"""

    def test_the_version_counts_even_when_the_bytes_are_the_same(self):
        """正文字节一样、版本号变了：有人动过这一页。首写前核到就停，写的那一刻才变由平台拦下。"""
        self.page_is(b"A", "v2")
        for out in (self.managed(), self.archive()):
            self.assertEqual(("version_conflict", "v2"), (out["reason"], out["remote_version"]["revision"]), out)
        self.page_is(b"A", "v1")
        self.env["T_DETAIL"] = str(self.page.parent / "detail.json")
        for send in (self.managed, self.archive):
            out = send(fault=self.BUMP % "putBody")
            self.assertEqual(("version_conflict", {"not_written"}), (out["reason"], set(self.states(out).values())), out)
            self.assertEqual(([], b"A"), (self.writes, self.page.read_bytes()))
            self.page_is(b"A", "v1")
        self.assertEqual("success", self.managed()["status"])

    def test_a_page_changed_between_two_files_stops_the_rest(self):
        slip = """(next, method, p) => { if (p.name === 'interaction.md' && method === 'putAttachment') require('node:fs').writeFileSync(process.env.T_PAGE, 'THIRD'); return next(method, p); }"""
        self.env["T_PAGE"] = str(self.page)
        out = self.managed(fault=slip)
        self.assertEqual("version_conflict", out["reason"], out)
        self.assertEqual((["design.md", "flow.svg"], b"THIRD", None), (self.writes, self.page.read_bytes(), self.remote("interaction.md")))

    def test_a_managed_conflict_cannot_be_sidestepped_by_the_standalone_command(self):
        self.page.write_bytes(b"THIRD")
        out = self.managed()
        self.assertEqual("version_conflict", out["reason"])
        self.assertIn("正文", out["unlock_condition"])
        self.answer(row={"pending_operation_id": sha(canonical(self.payload()))}, pending_operation_id=sha(canonical(self.payload())), publication={"archive_pending": True})
        again = self.archive(*self.confirmed(out["remote_version"]))
        self.assertEqual("managed_archive_pending", again["reason"], again)
        self.assertEqual(([], b"THIRD"), (self.writes, self.page.read_bytes()))
        # 宿主回来核这次操作时，说得清它没有发出
        self.assertEqual("not_written", self.managed(recover=True)["reason"])

    def test_two_writers_with_the_same_old_version_do_not_both_win(self):
        """另一个入口在读完平台之后、写之前插进来：条件写拦下，后来的那份原样保留。"""
        race = """(next, method, p) => { if (method === 'putBody') require('node:fs').writeFileSync(process.env.T_PAGE, 'THIRD'); return next(method, p); }"""
        self.env["T_PAGE"] = str(self.page)
        out = self.managed(fault=race)
        self.assertEqual("version_conflict", out["reason"], out)
        self.assertEqual({"story.md": "conflict", "flow.svg": "not_written", "interaction.md": "not_written", "interface.md": "not_written"}, self.states(out))
        self.assertEqual(([], b"THIRD"), (self.writes, self.page.read_bytes()))

    def test_unknown_is_never_treated_as_empty(self):
        """平台上什么也没有、有一张空页面、只挂着别的附件、读不到，四种分开办。"""
        for baseline in (None, {}):
            self.assertEqual("invalid_payload", self.managed(self.payload(baseline=baseline))["reason"])
        absent = self.payload(baseline={"kind": "absent"})
        self.page.write_bytes(b"")
        self.assertEqual("version_conflict", self.managed(absent)["reason"], "空页面已经有了，不算不存在")
        self.page.unlink()
        self.attach("other.md", b"other")
        self.assertEqual("version_conflict", self.managed(absent)["reason"], "只挂着别的附件，也不算不存在")
        (self.page.parent / "attachments/other.md").unlink()
        (self.page.parent / "attachments").rmdir()
        detail = self.page.parent / "detail.json"
        detail.write_text(json.dumps({"reqNo": self.TICKET, "type": "AR", "target_unclear": True}), encoding="utf8")
        self.assertEqual("remote_unavailable", self.managed(absent)["reason"])
        detail.write_text(json.dumps({"reqNo": self.TICKET, "type": "AR"}), encoding="utf8")
        self.assertEqual([], self.writes)

        self.assertEqual("conditional_write_unavailable", self.managed(absent, caps="")["reason"])
        self.assertEqual("success", self.managed(absent, caps="atomic_create")["status"], "证实不存在时，原子创建就够首次创建")
        self.assertEqual(4, len(self.writes))

    def test_a_blank_page_with_a_version_can_be_written_first(self):
        blank = self.payload(baseline=self.page_is(b"", "v3"))
        self.assertEqual(EMPTY, blank["baseline"]["sha256"])
        self.assertEqual("version_conflict", self.managed(self.payload(baseline={"revision": "v2", "sha256": EMPTY}))["reason"], "没有字节可比，版本号不同就是变过")
        self.assertEqual("conditional_write_unavailable", self.managed(blank, caps="atomic_create")["reason"])
        self.assertEqual([], self.writes)
        self.assertEqual("success", self.managed(blank)["status"])

    def test_without_conditional_write_nothing_existing_is_touched(self):
        for caps in ("", "atomic_create"):
            with self.subTest(caps=caps):
                self.assertEqual("conditional_write_unavailable", self.managed(caps=caps)["reason"])
                self.assertEqual("conditional_write_unavailable", self.archive(caps=caps)["reason"])
                self.assertEqual("exists", self.publish("--status", "--request-file", self.request, "--remote", caps=caps)["remote_target"], "能力不够也要能查")
        self.assertEqual(([], b"A"), (self.writes, self.page.read_bytes()))


class WholeOperation(Scene):
    """逐件都写成不等于整组核清：缺整组读回或引用证明时，原操作、编号、备份和待办都留着，谁也不能冲销，也不重发。"""

    OFFLINE = "(next, method, p) => method === 'getScope' ? Promise.reject(Error('offline')) : next(method, p)"
    #: 写完就断线：发送前读得到平台，发出任何一件之后整组就读不到了
    CUT = "(next, method, p) => { globalThis.sent ||= method.startsWith('put'); return globalThis.sent && method === 'getScope' ? Promise.reject(Error('cut')) : next(method, p); }"

    def walk(self, entrance, cited, finish):
        self.put("out/AR/story.md", (self.home / "AR/story.md").read_text("utf8") if cited else DRAFT)
        self.attachments, self.uses = (self.attachments[:1], self.uses[:1]) if cited else ([], [])
        signed = {"expected_references": self.references(), "requires_reference_evidence": True, **({} if cited else {"editor_sources": []})}
        proof = {k: signed[k] for k in ("expected_references", "requires_reference_evidence")}
        self.answer(publication=signed)
        managed, names = entrance == "managed", ["design.md", *(["flow.svg"] if cited else [])]
        old = self.payload()
        first = self.managed(old, fault=self.CUT, **proof) if managed else self.archive(fault=self.CUT)
        self.assertEqual("write_state_unknown", first["reason"], first)
        ref = self.record()["id"]
        check = lambda **kw: self.managed(old, recover=True, **proof, **kw) if managed else self.publish("--archive", "--archive-id", ref, "--recover-only", **kw)  # noqa: E731
        overwrite = lambda now, **kw: self.overwrite(now, **proof, **kw) if managed else self.archive(*self.confirmed(now), **kw)  # noqa: E731
        receipts = lambda: list((self.root / self.request).parent.glob("*.receipt.json"))  # noqa: E731

        def held(out, *, parts="confirmed"):
            """原操作没核清：只有那几次写入，编号、备份和待办都在，没有回执；状态不联网，也不给新写的选择和命令。"""
            self.assertEqual("write_state_unknown", out["reason"], out)
            seen = out.get("pending_operation", out)
            self.assertEqual({parts}, {p["state"] for p in seen["parts"]}, out)
            self.assertEqual((names, [b"A"], ref, []), (self.writes, self.backups(), self.record()["id"], receipts()))
            self.assertNotIn("supersedes", self.record())
            before = self.log.read_text("utf8")
            sheet = self.publish("--status", "--request-file", self.request)
            self.assertEqual((False, None, ref, before), (sheet["ready"], sheet["selection_sha256"], sheet["pending_operation"]["archive_id"], self.log.read_text("utf8")), sheet)
            self.assertFalse(sheet["matches_readback"])
            self.assertEqual(None if managed else ["publish", "--feature", self.TICKET, "--archive", "--archive-id", ref, "--request-file", self.request, "--recover-only"], sheet["next_args"])

        held(check(fault=self.OFFLINE), parts="unknown")
        self.prove(False)
        out = check()
        held(out)
        self.assertIn("渠道不会核链接", out["unlock_condition"])
        now = out["remote_version"]
        held(overwrite(now))
        # 改过的稿另行授权，也要等旧的核清
        story = self.home / "AR/story.md"
        kept = story.read_bytes()
        story.write_bytes(kept + "\n第二版\n".encode("utf8"))
        self.answer(publication={**signed, "document": self.file("out/AR/story.md")})
        held(self.managed(**proof) if managed else self.archive())
        story.write_bytes(kept)
        self.answer(publication=signed)

        self.prove(True)
        done = check() if finish == "check" else overwrite(now)
        self.assertEqual("success", done["status"], done)
        files = [self.home / "AR/story-src/publish.json", *(self.home / "AR/story-src/publish-history").glob("*.json")]
        kept = {op["id"]: op for op in (json.loads(f.read_text("utf8")).get("archive") for f in files) if op and op.get("status") != "not_written"}
        # 受管入口换了编号来确认，这个编号也有自己的记录，以后按它核得到；原来那条照旧办完，一件都不重发
        renamed = managed and finish != "check"
        self.assertEqual((names, [b"A"], {ref, self.record()["id"]}, renamed), (self.writes, self.backups(), set(kept), self.record()["id"] != ref))
        if renamed:
            self.assertEqual(sha(canonical(self.payload(baseline=now))), self.record()["operation_id"])
        for op in kept.values():
            self.assertIn("remote-readback", op["composite_readback"]["reference_evidence"], "先记下的不完整读回挡住了后来的证明")
        self.assertEqual(1 if managed else 0, len(receipts()))
        # 证明又拿不到了也不要紧：这个确切版本已经核清过。再确认一次同版同集合，仍不重发
        self.prove(False)
        self.assertEqual("success", (check() if finish == "check" else overwrite(now))["status"])
        self.assertEqual(names, self.writes)
        sheet = self.publish("--status", "--request-file", self.request)
        self.assertEqual((True, None, [], True), (sheet["ready"], sheet["pending_operation"], sheet["pending"], sheet["matches_readback"]), sheet)

    def test_managed_with_nothing_cited_is_finished_by_checking_again(self):
        self.walk("managed", False, "check")

    def test_managed_with_a_cited_file_is_finished_when_the_same_version_is_confirmed(self):
        self.walk("managed", True, "confirm")

    def test_standalone_with_nothing_cited_is_finished_when_the_same_version_is_confirmed(self):
        self.walk("standalone", False, "confirm")

    def test_standalone_with_a_cited_file_is_finished_by_checking_again(self):
        self.walk("standalone", True, "check")

    def test_an_upload_an_older_channel_finished_stays_finished(self):
        """早先的渠道逐件读回以后只写 `completed_at`，没有整组读回，也不登记引用范围。那时办完的不重开，也不冒充已核的基线。"""
        self.put("out/AR/story.md", DRAFT)
        listed, self.attachments, self.uses = (self.attachments[1:], self.uses[1:]), [], []
        plain = dict(publication={"editor_sources": []})
        self.answer(**plain)
        ours, record = self.file("out/AR/story.md")["sha256"], self.home / "AR/story-src/publish.json"
        done = {"id": "pub-1", "completed_at": "2026-12-09T08:00:00Z", "items": {"AR-design.md": {
            "local_path": "AR/story.md", "local_sha256": ours, "remote_path": "design.md", "expected_remote_sha256": sha(b"A"), "written_at": "2026-12-09T07:59:00Z", "readback": {"sha256": ours, "at": "2026-12-09T07:59:30Z"}}}}
        back = {"archive_id": "pub-1", "id": "back-1", "completed_at": "2026-12-09T09:00:00Z", "items": {"AR-design.md": {
            "backup": {"path": ".backups/cloud/old.md", "sha256": sha(b"A")}, "expected_remote_sha256": ours, "observed_remote_sha256": ours, "written_at": "2026-12-09T08:59:00Z", "readback": {"sha256": sha(b"A"), "at": "2026-12-09T08:59:30Z"}}}}

        def sheet(**ops):
            record.parent.mkdir(parents=True, exist_ok=True)
            record.write_text(json.dumps({"schema": 1, "feature": self.TICKET, **ops}), encoding="utf8")
            return self.publish("--status", "--request-file", self.request)

        for name, ops, same in (("归档", {"archive": done}, True), ("归档后又恢复", {"archive": done, "restore": back}, False)):
            with self.subTest(name):
                out = sheet(**ops)
                self.assertEqual((True, [], None, same), (out["ready"], out["pending"], out["pending_operation"], out["matches_readback"]), out)
        with self.subTest("那时只传了正文，现在另有两件正式附件"):
            self.answer(publication={"editor_sources": [], "attachments": listed[0], "attachment_uses": listed[1]})
            out = sheet(archive=done)
            self.assertEqual((True, [], False), (out["ready"], out["pending"], out["matches_readback"]), "当时办完的不重开，也不替没传过的件作证")
            self.assertIn("interface.md", "".join(out["readback_changes"]))
            self.answer(**plain)
        for name, archive in (("没有记完成", {k: v for k, v in done.items() if k != "completed_at"}), ("登记过引用范围，整组读回却没留下", {**done, "expected_references": []})):
            with self.subTest(name):
                out = sheet(archive=archive)
                self.assertEqual((False, ["pub-1"]), (out["ready"], [op["id"] for op in out["pending"]]), out)

        # 新写不被它挡住，但它说不清平台是哪一版：要用户看过现在这一版
        sheet(archive=done, restore=back)
        self.answer(external_source=None, **plain)
        asked = self.archive()
        self.assertEqual(("baseline_unknown", []), (asked["reason"], self.writes), asked)
        self.assertEqual("success", self.archive(*self.confirmed(asked["remote_version"]))["status"])
        self.assertNotIn("supersedes", self.record())

    def aged(self, *, completed=False):
        """把刚归档成的记录改成早先渠道留下的样子：没有登记引用范围、用途和写前范围，也没有整组读回。"""
        file = self.home / "AR/story-src/publish.json"
        doc = json.loads(file.read_text("utf8"))
        for name in ("expected_references", "requires_reference_evidence", "evidence_requested", "attachment_uses", "formal", "baseline_scope", "composite_readback"):
            doc["archive"].pop(name, None)
        self.assertNotIn("completed_at", doc["archive"], "现在的渠道不写它，才分得出哪些是当时办完的")
        file.write_text(json.dumps({**doc, "archive": {**doc["archive"], **({"completed_at": "2026-12-09T08:00:00Z"} if completed else {})}}), encoding="utf8")
        return doc["archive"]["id"]

    def test_checking_an_old_unfinished_upload_does_not_finish_it(self):
        """没办完、也没登记引用范围的旧归档：核多少次都只补逐件读回，不变成已完成，不给下一次覆盖当基线。撤回它本身仍可以。"""
        for name, cited in (("没有附件", False), ("正文引用了图", True)):
            with self.subTest(name):
                if not cited:
                    self.put("out/AR/story.md", DRAFT)
                    self.attachments, self.uses = [], []
                    self.answer(publication={"editor_sources": []})
                self.assertEqual("success", self.archive()["status"])
                ref, count, story = self.aged(), len(self.writes), self.home / "AR/story.md"
                kept = story.read_bytes()

                def held():
                    sheet = self.publish("--status", "--request-file", self.request)
                    self.assertEqual((False, [ref], False, None), (sheet["ready"], [op["id"] for op in sheet["pending"]], sheet["matches_readback"], sheet["selection_sha256"]), sheet)
                    self.assertEqual([], [k for k in ("completed_at", "composite_readback") if k in self.record()])

                held()
                for _ in range(2):
                    out = self.publish("--archive", "--archive-id", ref, "--recover-only")
                    self.assertEqual(("write_state_unknown", {"confirmed"}), (out["reason"], set(self.states(out).values())), out)
                    self.assertIn("没有记录", out["unlock_condition"])
                    held()
                story.write_bytes(kept + "\n第二版\n".encode("utf8"))
                self.answer(**({} if cited else {"publication": {"editor_sources": []}}))
                for again in (self.archive(), self.archive(*self.confirmed(out["remote_version"]))):
                    self.assertEqual(("write_state_unknown", ref, count), (again["reason"], again["pending_operation"]["archive_id"], len(self.writes)), again)
                held()
                self.assertEqual("restored", self.publish("--restore")["status"])
                self.assertEqual(([], b"A"), (self.publish("--status", "--request-file", self.request)["pending"], self.page.read_bytes()))
            self.doCleanups()
            self.setUp()

    def test_checking_an_old_finished_upload_neither_reopens_it_nor_supplies_a_baseline(self):
        self.assertEqual("success", self.archive()["status"])
        ref = self.aged(completed=True)
        out = self.publish("--archive", "--archive-id", ref, "--recover-only")
        self.assertEqual("success", out["status"], out)
        self.assertIn("链接这次没有核", out["note"])
        sheet = self.publish("--status", "--request-file", self.request)
        self.assertEqual((True, [], True), (sheet["ready"], sheet["pending"], sheet["matches_readback"]), sheet)
        # 渠道补核时改写完成时间：当次报错，当年的时间和结论都还在
        self.channel(self.MARKS)
        out = self.publish("--archive", "--archive-id", ref, "--recover-only")
        self.assertEqual("write_state_unknown", out["reason"], out)
        self.assertIn("completed_at", out["unlock_condition"])
        self.assertEqual("2026-12-09T08:00:00Z", self.record()["completed_at"])
        self.channel()
        self.assertEqual("success", self.publish("--archive", "--archive-id", ref, "--recover-only")["status"])
        self.assertEqual([], self.publish("--status", "--request-file", self.request)["pending"])
        story, count = self.home / "AR/story.md", len(self.writes)
        story.write_bytes(story.read_bytes() + "\n第二版\n".encode("utf8"))
        self.answer()
        asked = self.archive()
        self.assertEqual(("baseline_unknown", count), (asked["reason"], len(self.writes)), "核过一次不等于用户看过平台现在这一版")
        self.assertEqual("success", self.archive(*self.confirmed(asked["remote_version"]))["status"])

    def test_the_request_that_kept_the_references_can_still_finish_an_old_upload(self):
        """旧操作没登记引用范围，原请求的待办里有：按那个范围核，记进原操作，核不出链接就一直没办完。渠道自己记的“办完”不算数。"""
        old = self.payload()
        self.assertEqual("success", self.managed(old)["status"])
        ref, count = self.aged(), len(self.writes)
        (self.root / self.request).with_name("publication.receipt.json").unlink()
        status = lambda: self.publish("--status", "--request-file", self.request)  # noqa: E731
        out = self.managed(old, recover=True, expected_references=None, requires_reference_evidence=True)
        self.assertEqual("write_state_unknown", out["reason"], out)
        self.prove(False)
        out = self.managed(old, recover=True)
        self.assertEqual("write_state_unknown", out["reason"], out)
        self.assertIn("渠道不会核链接", out["unlock_condition"])
        self.assertEqual((False, [ref], False), (status()["ready"], [op["id"] for op in status()["pending"]], status()["matches_readback"]))
        self.prove(True)
        self.assertEqual("success", self.managed(old, recover=True)["status"])
        self.assertEqual((self.references(), []), (self.record()["expected_references"], status()["pending"]))
        self.assertEqual(count, len(self.writes))

        # 违规渠道连整组读回一起写了：这一轮的结论不采用，换回正常渠道再核才算
        self.aged()
        self.channel(self.MARKS)
        out = self.managed(old, recover=True)
        self.assertEqual("write_state_unknown", out["reason"], out)
        self.assertIn("completed_at", out["unlock_condition"])
        self.assertEqual((False, [ref], False), (status()["ready"], [op["id"] for op in status()["pending"]], status()["matches_readback"]))
        self.channel()
        self.assertEqual("success", self.managed(old, recover=True)["status"])
        self.assertEqual(([], count), (status()["pending"], len(self.writes)))

    def test_a_channel_that_writes_the_finish_time_while_checking_finishes_nothing(self):
        """没办完的旧归档，渠道补核时违规写下 `completed_at` 还存了盘。当次报错；换回正常渠道、另起进程、换稿、确认覆盖、
        换入口都仍是待办，平台一次都不多写。拿到原请求的引用范围，或用户决定恢复，原来的两条出路照旧。"""
        for entrance, dies in (("standalone", False), ("standalone", True), ("managed", False)):
            with self.subTest(entrance, dies=dies):
                managed, old, story = entrance == "managed", self.payload(), self.home / "AR/story.md"
                self.assertEqual("success", (self.managed(old) if managed else self.archive())["status"])
                receipt = (self.root / self.request).with_name("publication.receipt.json")
                receipt.unlink(missing_ok=True)
                ref, names, was, draft = self.aged(), self.writes, self.record(), story.read_bytes()
                check = (lambda: self.managed(old, recover=True, expected_references=None, requires_reference_evidence=True)) if managed else (
                    lambda: self.publish("--archive", "--archive-id", ref, "--recover-only"))

                def held():
                    sheet, now = self.publish("--status", "--request-file", self.request), self.record()
                    self.assertEqual((False, [ref], False, None), (sheet["ready"], [op["id"] for op in sheet["pending"]], sheet["matches_readback"], sheet["selection_sha256"]), sheet)
                    self.assertEqual((ref, was["items"], names, [b"A"], False, False), (now["id"], now["items"], self.writes, self.backups(), receipt.exists(), "composite_readback" in now))

                self.channel(self.MARKS, **({"then": "  process.exit(9);"} if dies else {}))
                if dies:
                    with self.assertRaises(AssertionError):
                        check()
                else:
                    out = check()
                    self.assertEqual(("write_state_unknown", {"confirmed"}), (out["reason"], set(self.states(out).values())), out)
                    self.assertIn("completed_at", out["unlock_condition"])
                    self.assertIn("修复渠道脚本", out["unlock_condition"])
                    self.assertNotIn("completed_at", self.record())
                self.channel()
                held()
                self.assertEqual("T-7", self.record()["platform_ticket"], "撤回标记时把渠道别的记录也冲掉了")
                for _ in range(2):
                    out = check()
                    self.assertEqual("write_state_unknown", out["reason"], out)
                    held()
                self.assertNotIn("completed_at", self.record())
                story.write_bytes(draft + "\n第二版\n".encode("utf8"))
                self.answer()
                for again in (self.archive(), self.archive(*self.confirmed(out["remote_version"])), self.managed(), self.overwrite(out["remote_version"])):
                    self.assertEqual(("write_state_unknown", ref), (again["reason"], again["pending_operation"]["archive_id"]), again)
                held()
                if managed:
                    story.write_bytes(draft)
                    self.answer()
                    self.assertEqual("success", self.managed(old, recover=True)["status"])
                    self.assertEqual((ref, self.references(), names, True), (self.record()["id"], self.record()["expected_references"], self.writes, receipt.exists()))
                else:
                    self.assertEqual(("restored", b"A"), (self.publish("--restore")["status"], self.page.read_bytes()))
                self.assertEqual([], self.publish("--status", "--request-file", self.request)["pending"])
            self.doCleanups()
            self.setUp()

    def test_taking_back_the_very_upload_does_not_wait_for_its_link_proof(self):
        """各件写成了什么已经清楚，撤回的又正是这一次：不必等它的链接证明。平台上是什么都不知道时仍不撤。"""
        self.prove(False)
        self.assertEqual("write_state_unknown", self.archive()["reason"])
        count, ref = len(self.writes), self.record()["id"]
        self.assertEqual("remote_unavailable", self.publish("--restore", fault=self.OFFLINE)["reason"])
        self.assertEqual(count, len(self.writes))
        self.assertEqual("restored", self.publish("--restore")["status"])
        self.assertEqual((b"A", count + 1), (self.page.read_bytes(), len(self.writes)))
        restore = json.loads((self.home / "AR/story-src/publish.json").read_text("utf8"))["restore"]
        self.assertEqual([(ref, "restore")], [(s["operation_id"], s["confirmed_by"]) for s in restore["supersedes"]])
        self.assertEqual([], self.publish("--status", "--request-file", self.request)["pending"])


class StillTheSameSet(Scene):
    """平台上核清的那一次，是不是现在要传的这一组：状态查询、只核原操作和验收观察给同一个答案。查询不联网，也不写文件。"""

    HOME = f"doc/features/{Scene.TICKET}"

    def seen(self, *named):
        files, log = {p: p.read_bytes() for p in self.home.rglob("*") if p.is_file()}, self.log.read_text("utf8")
        sheet = self.publish("--status", "--request-file", self.request, *named)
        self.assertEqual((files, log), ({p: p.read_bytes() for p in self.home.rglob("*") if p.is_file()}, self.log.read_text("utf8")), "查现状写了文件或访问了平台")
        same = (sheet["matches_readback"], sheet["readback_changes"])
        self.assertEqual(same[0], not same[1], sheet)
        if not self.record().get("operation_id"):
            out = self.publish("--archive", "--archive-id", self.record()["id"], "--recover-only", *named)
            self.assertEqual(("success", *same), (out["status"], out["matches_readback"], out["readback_changes"]), out)
        if not named:
            told = end_target.story_submitted(self.root, "doc/features", self.TICKET, self.system, native_publication={"output_root": self.HOME, "request_file": self.request})
            self.assertEqual(same[0], not told, told)
        return same[0], "；".join(same[1])

    def moves_on(self):
        """续更会不会真的投下去。只拦最后派发的那一步，`archived` 前提和更新前置都照常走真实产品查询，两处要一致。"""
        record = {"case": "auto-topup", "feature": self.TICKET, "workspace": str(self.root), "requirement_system_dir": str(self.system), "promotions": {"initial": {"status": "promoted"}}}
        ready = run_multi_case.gate_phase_ready(record, "archived")
        with mock.patch.multiple(run_multi_case, load_suite=lambda _: (self.root, {"case_states": {"auto-topup": record}}), refresh_record=lambda r: r, append_event=mock.DEFAULT,
                                 save_suite=mock.DEFAULT, invoke_case=mock.Mock(return_value=(0, {}, "", ""))), mock.patch("builtins.print"):
            code, sent = run_multi_case.command_resume_update("s", "auto-topup", "更新", authorize_update=True), run_multi_case.invoke_case.call_count
        self.assertEqual((0, 1) if ready else (1, 0), (code, sent), "前提说的和实际投递不一致")
        return ready

    def lists(self):
        """现在的正式附件各改一个条件。正文和平台上的件都没动。"""
        flow, one, two = self.attachments
        self.put("docs/moved/interface.md", "接口说明\n")
        self.put(f"{self.HOME}/AR/attachments/extra.md", "平台必交\n")
        self.put(f"{self.HOME}/AR/attachments/renamed.md", "接口说明\n")
        use = self.uses
        return {
            "撤下一件": ([flow, one], use[:2], "interface.md 已不在"),
            "多出一件": ([*self.attachments, self.file(f"{self.HOME}/AR/attachments/extra.md", "extra.md")], [*use, {"path": f"{self.HOME}/AR/attachments/extra.md", "uses": ["required"], "purpose": "平台必交", "basis_refs": ["policy"]}], "extra.md 是后来加进"),
            "换版": ([flow, one, {**two, "sha256": "9" * 64}], use, "interface.md 换过版"),
            "改用途": (self.attachments, [*use[:2], {**use[2], "purpose": "只供内部查看"}], "用途或远端名称变了"),
            "改远端名称": ([flow, one, {**two, "remote_name": "api.md"}], use, "用途或远端名称变了"),
            "换成同样内容的另一份点名原件": (self.attachments, [*use[:2], {**use[2], "original": self.file("docs/moved/interface.md")}], "原件换了"),
            "换成同样内容的另一个文件": ([flow, one, {**two, "path": f"{self.HOME}/AR/attachments/renamed.md"}], [*use[:2], {**use[2], "path": f"{self.HOME}/AR/attachments/renamed.md"}], "renamed.md 是后来加进"),
        }

    def walk(self, send):
        self.assertEqual("success", send()["status"])
        self.assertEqual((True, ""), self.seen())
        for name, (attachments, uses, told) in self.lists().items():
            with self.subTest(name):
                self.answer(publication={"attachments": attachments, "attachment_uses": uses})
                same, why = self.seen()
                self.assertFalse(same)
                self.assertIn(told, why)
        with self.subTest("读不到现在的正式清单"):
            use_host_replies(self.root, delivery={"status": "unavailable", "reason": "索引读不了", "recovery": "重跑查询"})
            self.assertFalse(self.seen()[0])
        with self.subTest("正文换过"):
            story = self.home / "AR/story.md"
            kept = story.read_bytes()
            story.write_bytes(kept + b"\nmore\n")
            self.answer()
            self.assertIn("正文", self.seen()[1])
            story.write_bytes(kept)
        self.answer()
        self.assertEqual((True, ""), self.seen())
        # 观察器没拿到原请求时，用这次归档自己记着的那一张，结论不变
        told = lambda: end_target.story_submitted(self.root, "doc/features", self.TICKET, self.system, native_publication={"output_root": self.HOME})  # noqa: E731
        self.assertEqual([], told())
        self.answer(publication={"attachments": self.attachments[:2], "attachment_uses": self.uses[:2]})
        self.assertIn("不是现在这一组", "".join(told()))

    def test_an_upload_of_our_own_is_compared_both_ways(self):
        self.walk(self.archive)

    def test_an_upload_the_host_asked_for_is_compared_both_ways(self):
        self.walk(self.managed)

    def test_a_named_original_that_no_longer_matches_is_not_delivered(self):
        """点名原件换了、删了，上传用的副本和平台上那份都没动：现在应传的已经不是传过的那一版。渠道关着、许可没了只挡再写，不改已经送到的事实。"""
        self.assertEqual("success", self.archive()["status"])
        for name in ("interaction.md", "interface.md"):
            (self.root / "docs" / name).unlink()
        why = self.seen()[1]
        for name in ("docs/interaction.md 不在了", "docs/interface.md 不在了"):
            self.assertIn(name, why, "几件都对不上要逐件写出")
        for entrance in ("archive", "managed"):
            self.doCleanups()
            self.setUp()
            with self.subTest(entrance):
                source = self.root / "docs/interface.md"
                kept = source.read_bytes()
                self.assertEqual("success", getattr(self, entrance)()["status"])
                for name, spoil in {"换版": lambda: source.write_bytes("接口说明，又改了\n".encode("utf8")), "删除": source.unlink}.items():
                    spoil()
                    # 渠道一关，不能写的原因只剩渠道，件对不对得上仍要如实说
                    self.answer(scheduled=name == "换版")
                    self.assertIn("interface.md 与用户给的原件不是同一份", self.seen()[1])
                    self.assertFalse(self.moves_on())
                source.write_bytes(kept)
                for held in (dict(scheduled=False), dict(publication={"review": {"required": True, "verdict": "ready", "current": False}}), dict(origin_gap="原件缺失"), {}):
                    self.answer(**held)
                    self.assertEqual((True, ""), self.seen(), held)
                    self.assertEqual(not held, self.publish("--status", "--request-file", self.request)["ready"])
                self.assertEqual((True, 4), (self.moves_on(), len(self.writes)))

    def test_naming_files_that_cannot_be_read_is_never_reported_as_delivered(self):
        """这次点名的清单读不出、有一条不成立：说不清应传哪几件，不能只按读到的那部分判断，也不给只含一部分的核对摘要。"""
        self.assertEqual("success", self.archive()["status"])
        self.put("docs/extra.md", "补充说明\n")
        row = lambda original, name, **over: {"original": original, "remote_name": name, "purpose": "补充说明", "basis_ref": "user_message:20", **over}  # noqa: E731
        good, named = row("docs/extra.md", "zz.md"), ("--attachments", "docs/named.json")
        copy = row(f"{self.HOME}/AR/attachments/interface.md", None)
        rows = lambda *items: json.dumps(items)  # noqa: E731

        def told(*names):
            same, why = self.seen(*named)
            self.assertFalse(same)
            for name in names:
                self.assertIn(name, why)
            sheet = self.publish("--status", "--request-file", self.request, *named)
            self.assertEqual((False, None, []), (sheet["ready"], sheet["selection_sha256"], sheet["will_write"]), sheet)
            self.assertEqual("invalid_named_attachment", self.archive(*named)["reason"])
        told("docs/named.json")
        for text, names in {"{坏": ["docs/named.json"], '{"original": "docs/extra.md"}': ["要是一个列表"], rows(row("docs/gone.md", "a.md")): ["docs/gone.md"],
                            rows(good, row("docs/gone.md", "a.md"), row("docs/also-gone.md", "b.md")): ["docs/gone.md", "docs/also-gone.md", "docs/extra.md"],
                            rows(good, row("docs/extra.md", "zz.md", purpose="")): ["purpose"], rows(good, None): ["original"], rows(good, row("../outside.md", "o.md")): ["outside"]}.items():
            with self.subTest(text):
                self.put("docs/named.json", text)
                told(*names)
        self.assertEqual(((True, ""), True, 4), (self.seen(), self.moves_on(), len(self.writes)))
        # 有效的那件真的传过以后，同一份清单里混着读不到的，仍不算
        self.put("docs/named.json", rows(good))
        self.assertEqual("success", self.archive(*named)["status"])
        self.assertEqual((True, ""), self.seen(*named))
        self.put("docs/named.json", rows(good, row("docs/gone.md", "a.md")))
        told("docs/gone.md")
        # 把上传用的副本自己点成原件，盖不过它原来登记的那份原件
        self.put("docs/named.json", rows(copy))
        self.assertEqual((True, ""), self.seen(*named))
        self.put("docs/interface.md", "接口说明，又改了\n")
        self.assertIn("interface.md 与用户给的原件不是同一份", self.seen(*named)[1])
        self.assertEqual("named_copy_mismatch", self.archive(*named)["reason"])
        self.assertEqual(5, len(self.writes))

    def test_a_design_review_that_fell_behind_the_design_is_not_the_present_set(self):
        """设计评审附件是正式设计的人读稿。设计换了版，平台上那份就不再是对应的一版。"""
        self.put(f"{self.HOME}/AR/attachments/design-review.md", "设计评审\n")
        view = self.file(f"{self.HOME}/AR/attachments/design-review.md", "design-review.md")
        self.attachments, self.uses = [*self.attachments, view], [*self.uses, {"path": view["path"], "uses": ["required"], "purpose": "设计评审", "basis_refs": ["policy"]}]
        basis = lambda sha256: {"kind": "full", "sha256": "b" * 64, "design": {"path": "doc/design.json", "sha256": "d" * 64, "review_sha256": sha256}}  # noqa: E731
        self.answer(basis=basis(view["sha256"]))
        self.assertEqual("success", self.archive()["status"])
        self.assertEqual((True, ""), self.seen())
        self.answer(basis=basis("e" * 64))
        self.assertIn("不是同一版", self.seen()[1])

    def test_a_file_named_for_one_upload_counts_only_when_it_is_named_again(self):
        """本次临时点名的件没传过就不是同一组；传过以后，再点它或不点它都还是同一组，平台上的那一份不动。"""
        self.assertEqual("success", self.archive()["status"])
        self.put("docs/extra.md", "补充说明\n")
        self.put("docs/named.json", json.dumps([{"original": "docs/extra.md", "remote_name": "zz.md", "purpose": "补充说明", "basis_ref": "user_message:20"}]))
        named = ("--attachments", "docs/named.json")
        same, why = self.seen(*named)
        self.assertFalse(same)
        self.assertIn("docs/extra.md", why)
        self.assertEqual((True, ""), self.seen())
        self.assertEqual("success", self.archive(*named)["status"])
        self.assertEqual((True, ""), self.seen(*named))
        self.assertEqual((True, ""), self.seen())
        self.put("docs/extra.md", "补充说明，又改了\n")
        self.assertFalse(self.seen(*named)[0], "点的还是这个文件，字节已经不是传过的那一版")
        # 不再点它，本地那份后来改了、删了都不碍事；平台上那份被人换掉仍看得出来
        self.assertEqual((True, ""), self.seen())
        (self.root / "docs/extra.md").unlink()
        self.assertEqual(((True, ""), True), (self.seen(), self.moves_on()))
        self.attach("zz.md", "别人换的\n".encode("utf8"))
        self.assertFalse(self.moves_on())
        self.attach("zz.md", "补充说明\n".encode("utf8"))
        self.assertEqual("补充说明\n".encode("utf8"), self.remote("zz.md"))
        self.assertEqual(5, len(self.writes))

    def test_sending_the_present_set_again_is_remembered_even_when_nothing_has_to_be_written(self):
        """只改用途再改回来：字节都在平台上，每次都不重发，但要记下现在这一组，状态才说得准。更早那次内容相同，也不能拿来当现在的结果。"""
        _, other, _ = self.lists()["改用途"]
        ids = []
        for step, uses in (("甲", self.uses), ("乙", other), ("又回到甲", self.uses), ("还是甲", self.uses)):
            with self.subTest(step):
                self.answer(publication={"attachment_uses": uses})
                again = step == "还是甲"
                sheet = self.publish("--status", "--request-file", self.request)
                self.assertEqual((again, True), (sheet["matches_readback"], sheet["ready"]), sheet)
                out = self.node(CLI, *sheet["next_args"], "--json")
                self.assertEqual(("success", again), (out["status"], out.get("reused", False)), out)
                self.assertEqual((ids[-1] if again else self.record()["id"], uses), (out["archive_id"], self.record()["attachment_uses"]))
                self.assertEqual((True, ""), self.seen())
                ids.append(out["archive_id"])
                sheet = self.publish("--status", "--request-file", self.request)
                self.assertEqual((ids[-1], [], None, [ids[0]]), (sheet["last_confirmed"]["id"], sheet["pending"], sheet["pending_operation"], [r["archive_id"] for r in sheet["restorable"]]))
                self.assertEqual((4, [b"A"]), (len(self.writes), self.backups()))
        self.assertEqual((3, True), (len(set(ids)), self.moves_on()))
        old = self.publish("--archive", "--archive-id", ids[0], "--recover-only")
        self.assertEqual(("success", False), (old["status"], old["matches_readback"]), "最早那次照样核得清，但它不是现在的结果")
        self.assertEqual((4, ids[2]), (len(self.writes), self.record()["id"]))
        self.assertEqual(("restored", b"A"), (self.publish("--restore")["status"], self.page.read_bytes()))

    def test_going_back_to_an_earlier_draft_is_written_again(self):
        """正文或附件真的换过再换回来，平台上已经不是从前那一版：照常写，不拿从前那次顶替。平台被别人改过时照常报冲突。"""
        story, note, source = self.home / "AR/story.md", self.home / "AR/attachments/interface.md", self.root / "docs/interface.md"
        first = {file: file.read_bytes() for file in (story, note, source)}

        def send(files, writes):
            for file, data in files.items():
                file.write_bytes(data)
            self.attachments[2] = self.file(f"{self.HOME}/AR/attachments/interface.md", "interface.md")
            self.uses[2]["original"] = self.file("docs/interface.md")
            self.answer()
            before = len(self.writes)
            out = self.archive()
            self.assertEqual(("success", False, writes), (out["status"], out.get("reused", False), self.writes[before:]), out)
            self.assertEqual((True, ""), self.seen())
        send({}, ["design.md", "flow.svg", "interaction.md", "interface.md"])
        send({story: first[story] + "\n第二版\n".encode("utf8")}, ["design.md"])
        send({story: first[story]}, ["design.md"])
        send({note: b"v2\n", source: b"v2\n"}, ["interface.md"])
        send({note: first[note], source: first[source]}, ["interface.md"])
        self.assertIn(b"A", self.backups())
        self.assertTrue(self.archive()["reused"])
        self.page_is(first[story], "someone-else")
        count = len(self.writes)
        self.assertEqual(("version_conflict", count), (self.archive()["reason"], len(self.writes)))

    def test_a_confirmed_new_version_with_the_same_bytes_is_recorded_once(self):
        """平台上字节没变、版本号变了：有人动过这一页，先报冲突。用户确认这一版以后不重发，但要记下新版本，下次才不用再问一遍。"""
        first = self.archive()["archive_id"]
        self.page_is(self.page.read_bytes(), "v9")
        out = self.archive()
        self.assertEqual(("version_conflict", "v9"), (out["reason"], out["remote_version"]["revision"]), out)
        done = self.archive(*self.confirmed(out["remote_version"]))
        self.assertEqual(("success", False), (done["status"], done.get("reused", False)), done)
        self.assertEqual(("v9", True), (self.record()["composite_readback"]["revision"], first != self.record()["id"]))
        self.assertEqual(((True, ""), True, 4), (self.seen(), self.archive()["reused"], len(self.writes)))

    def test_a_later_upload_from_another_draft_is_not_the_present_set(self):
        """同一张单后来又由另一份稿写过：这份稿以前核清的那次不能再说成平台上的现状。"""
        self.assertEqual("success", self.archive()["status"])
        record = json.loads((self.home / "AR/story-src/publish.json").read_text("utf8"))
        body = record["archive"]["items"][BODY]
        body.update(local_sha256=sha("other"), expected_remote_body_sha256=sha("other"), readback={"sha256": sha("other"), "at": "2099-01-01T00:00:00Z"})
        done = record["archive"]["composite_readback"]
        done["document"] = {"sha256": sha("other")}
        record["archive"]["id"] = "standalone-other"
        self.put("elsewhere/AR/story-src/publish.json", json.dumps(record))
        self.answer(SamePlaceTwoWriters.OTHER)
        sheet = self.publish("--status", "--request-file", self.request)
        self.assertFalse(sheet["matches_readback"], sheet)


class SameNumberAnotherUse(Scene):
    """受管归档的操作编号只由七个字段算出，不含用途。编号没变而用途变了，也要登记这一次的用途；字节都在平台上就一件不重发。"""

    HOME = StillTheSameSet.HOME
    seen, moves_on = StillTheSameSet.seen, StillTheSameSet.moves_on

    def setUp(self):
        self.__dict__.pop("answer", None)
        super().setUp()
        self.first, self.turn = self.payload(), (None, None)

    def change(self, index=1, **over):
        """现在的用途，只改其中一件的这几项。"""
        uses = copy.deepcopy(self.uses)
        uses[index].update(over)
        return uses

    @property
    def receipts(self):
        """这张请求名下的回执，各自的原始字节。"""
        return {p: p.read_bytes() for p in (self.root / self.request).parent.glob("*.receipt.json")}

    @property
    def slip(self):
        """宿主给最近这一次登记的回执位置。"""
        return self.turn[1]

    def send(self, uses, payload=None, **kw):
        """宿主按这份用途派一次。没给载荷就用最初那七个字段，编号始终不变。
        回执位置照 Maison 的分配：换了一次登记而同号的回执已在，另给 `-2`、`-3`；同一次登记的核旧、补写和重入沿用原位置。已有的回执谁也不许改。"""
        payload = payload or self.first
        self.uses = uses
        self.answer()
        asks = {"expected_references": self.references(), "requires_reference_evidence": bool(self.references()), **kw}
        key = canonical([payload, [{k: v for k, v in u.items() if k != "basis_refs"} for u in uses], asks["expected_references"], asks["requires_reference_evidence"]])
        if key != self.turn[0]:
            stem = f"publication-{sha(canonical(payload))[:24]}"
            self.turn = key, next(p for n in range(1, 20) if not (p := (self.root / self.request).with_name(f"{stem}{'' if n == 1 else f'-{n}'}.receipt.json")).exists())
        before = self.receipts
        out = self.managed(payload, receipt_path=self.slip.relative_to(self.root).as_posix(), **kw)
        self.assertEqual(before, {p: b for p, b in self.receipts.items() if p in before}, "以前的回执被改写了")
        self.assertEqual(set(before) | ({self.slip} if out["status"] == "success" else set()), set(self.receipts), out)
        return out

    def plain(self, converted=False):
        """正文没有引用，只随传两份点名件。要不要证明由 `ask()` 定，宿主公开的要求跟着变。`converted` 时渠道还会改动正文，本来就要证明。"""
        self.put(f"{self.HOME}/AR/story.md", DRAFT)
        self.attachments, self.uses, self.strict, real = self.attachments[1:], self.uses[1:], False, self.answer
        self.first = self.payload()
        self.answer = lambda: real(publication={"editor_sources": [], "expected_references": [], "requires_reference_evidence": self.strict})
        if converted:
            script = self.root / "doc/extensions/devops/adapters/scripts/archive.js"
            text = script.read_text("utf8")
            self.assertEqual((1, 1), (text.count("const body = eachLink(text"), text.count("  return { body, sha256")))
            script.write_text(text.replace("const body = eachLink(text", "let body = eachLink(text").replace("  return { body, sha256", "  body += '\\n平台页脚\\n';\n  return { body, sha256"), encoding="utf8")

    def ask(self, strict, **kw):
        self.strict = strict
        return self.send(self.uses, expected_references=[], requires_reference_evidence=strict, **kw)

    def wants(self, strict):
        """正式要求变了，还没有办理。返回现状怎么说，以及续更放不放行。"""
        self.strict = strict
        self.answer()
        return self.seen(), self.moves_on()

    def kept(self):
        """这张单留下的归档，按先后：记录编号、操作编号、第二件的用途。"""
        files = [self.home / "AR/story-src/publish.json", *(self.home / "AR/story-src/publish-history").glob("*.json")]
        ops = sorted((json.loads(f.read_text("utf8"))["archive"] for f in files), key=lambda op: op["seq"])
        return [(op["id"], op["operation_id"], op["attachment_uses"][1]["purpose"]) for op in ops if op.get("status") != "not_written"]

    def test_a_use_changed_and_changed_back_is_the_one_on_record_each_time(self):
        """甲、乙、甲、甲：两种都走，一种下一次的基线是实际读回的版本，一种七个字段全程一样。"""
        for fixed in (False, True):
            with self.subTest(fixed=fixed):
                a, base, numbers = self.uses, self.baseline, []
                b = self.change(purpose="供联调时核对接口")
                for step, uses in enumerate((a, b, a, a)):
                    payload = self.payload(baseline=base)
                    numbers.append(sha(canonical(payload)))
                    out = self.send(uses, payload)
                    self.assertEqual("success", out["status"], out)
                    op = self.record()
                    self.assertEqual((uses, numbers[-1], payload), (op["attachment_uses"], op["operation_id"], op["payload"]))
                    self.assertEqual((numbers[-1], payload), tuple(json.loads(self.slip.read_text("utf8"))[k] for k in ("operation_id", "payload")))
                    self.assertEqual(((True, ""), 4, [b"A"]), (self.seen(), len(self.writes), self.backups()), f"第 {step + 1} 步")
                    if not fixed:
                        base = {k: op["composite_readback"][k] for k in ("revision", "sha256")}
                self.assertTrue(self.moves_on())
                self.assertEqual({1} if fixed else {2}, {len(set(numbers))}, numbers)
                rows = self.kept()
                self.assertEqual([a[1]["purpose"], b[1]["purpose"], a[1]["purpose"]], [use for *_, use in rows], "每次用途各留一份，第四次没有重复登记")
                self.assertEqual(3, len({ref for ref, *_ in rows}))
                self.assertEqual(numbers[:3], [number for _, number, _ in rows])
                self.assertEqual(3, len(self.receipts), "每次登记各有自己的回执，第四次沿用第三次的")
                self.assertEqual(("restored", b"A"), (self.publish("--restore")["status"], self.page.read_bytes()), "最初的备份还能用")
            self.doCleanups()
            self.setUp()

    def test_what_makes_it_another_use_and_what_does_not(self):
        """角色、说明、点名原件变了要另记；只换依据引用、完全没变的不另记，新旧依据都留着。"""
        self.assertEqual("success", self.send(self.uses)["status"])
        whole = (self.home / "AR/story-src/publish.json").read_bytes()
        self.assertEqual("success", self.send(self.uses)["status"])
        self.assertEqual(whole, (self.home / "AR/story-src/publish.json").read_bytes(), "没有变化时重复登记了")
        self.put("docs/copy/interaction.md", (self.root / "docs/interaction.md").read_bytes())
        for name, count, over in (("只换依据引用", 1, {"basis_refs": ["user_message:30"]}), ("只改说明，依据照旧", 2, {"purpose": "供联调时核对接口"}), ("改角色", 3, {"uses": ["named", "required"]}),
                                  ("换成另一份同样字节的原件", 4, {"original": self.file("docs/copy/interaction.md")})):
            with self.subTest(name):
                self.assertEqual("success", self.send(self.change(**over))["status"])
                self.assertEqual((count, (True, ""), 4), (len(self.kept()), self.seen(), len(self.writes)))
                if count == 1:
                    self.assertEqual(["user_message:12", "user_message:30"], self.record()["attachment_uses"][1]["basis_refs"])
        with self.subTest("设计依据换了，编号随之不同"):
            now = self.record()["composite_readback"]
            other = self.payload(basis={"kind": "trivial", "sha256": "c" * 64}, baseline={k: now[k] for k in ("revision", "sha256")})
            self.assertEqual("success", self.send(self.uses, other)["status"])
            self.assertEqual((5, 2, (True, ""), 4), (len(self.kept()), len({number for _, number, _ in self.kept()}), self.seen(), len(self.writes)))
            lost = self.slip
            lost.unlink()
            for payload in (self.first, other):
                self.assertEqual("success", self.send(self.uses, payload, recover=True)["status"], "两个编号各自查得到、核得清")
            self.assertEqual((lost, True), (self.slip, lost.exists()), "回执丢了，凭这个编号的记录补回来")
            self.first = other
        with self.subTest("引用清单说得和正文不一样"):
            for refs, reason in (([], "invalid_payload"), (None, "references_unknown")):
                self.assertEqual(reason, self.send(self.uses, expected_references=refs, requires_reference_evidence=refs is None)["reason"])
            self.assertEqual((5, 4), (len(self.kept()), len(self.writes)))

    def test_a_raised_proof_requirement_holds_until_it_is_registered_and_proven(self):
        """正式要求从不要证明变成要证明：没登记、没核清以前，现状、只核和续更都不放行；渠道给不出证明就照实等着，一件也不重发。"""
        self.plain()
        self.assertEqual("success", self.ask(False)["status"])
        self.assertNotIn("reference_evidence", self.record()["composite_readback"])
        self.assertEqual(((True, ""), True), self.wants(False))
        (same, told), moves = self.wants(True)
        self.assertEqual((False, False), (same, moves))
        self.assertIn("现在要求证明", told)
        self.assertTrue(self.publish("--status", "--request-file", self.request)["ready"], "能不能办理是另一回事")
        record = (self.home / "AR/story-src/publish.json").read_bytes()
        out = self.ask(True, recover=True)
        self.assertEqual("not_written", out["reason"], out)
        self.assertEqual((record, 1, (same, told), False), ((self.home / "AR/story-src/publish.json").read_bytes(), len(self.kept()), *self.wants(True)), "只核不登记，也不改变现状")
        self.prove(False)
        out = self.ask(True)
        self.assertEqual(("write_state_unknown", {"confirmed"}), (out["reason"], set(self.states(out).values())), out)
        sheet = self.publish("--status", "--request-file", self.request)
        self.assertEqual((False, False, self.record()["id"]), (sheet["matches_readback"], sheet["ready"], sheet["pending_operation"]["archive_id"]))
        self.assertFalse(self.wants(True)[1])
        self.assertEqual("write_state_unknown", self.ask(False)["reason"], "上一次还没核清，换回去也要等")
        self.prove(True)
        self.assertEqual("success", self.ask(True, recover=True)["status"])
        self.assertIn("remote-readback", json.loads(self.slip.read_text("utf8"))["readback"]["reference_evidence"])
        self.assertEqual(((True, ""), True), self.wants(True))
        self.assertEqual((2, 2, 3, [b"A"]), (len(self.kept()), len(self.receipts), len(self.writes), self.backups()))
        mine, had = self.slip, self.receipts
        old = next(p for p in had if p != mine)
        self.turn = self.turn[0], old
        self.assertEqual("write_state_unknown", self.ask(True, recover=True)["reason"], "给的位置上是另一次登记的回执：不改写，也不拿它签收")
        self.assertEqual(had, self.receipts)

    def test_every_change_of_the_proof_requirement_gets_its_own_registration(self):
        """不要、要、不要：三次各登记一条，核得更严的那次不能顶替。渠道转换过正文、本来就要证明的也一样。同样的要求再办不多记。"""
        for converted in (False, True):
            with self.subTest(converted=converted):
                self.plain(converted)
                for n, strict in enumerate((False, True, False), 1):
                    if n > 1:
                        self.assertEqual((False, False), (self.wants(strict)[0][0], self.wants(strict)[1]))
                        record = (self.home / "AR/story-src/publish.json").read_bytes()
                        out = self.ask(strict, recover=True)
                        self.assertEqual(("not_written", record, n - 1), (out["reason"], (self.home / "AR/story-src/publish.json").read_bytes(), len(self.receipts)), out)
                    self.prove(strict or converted)
                    for again in range(2):
                        self.assertEqual("success", self.ask(strict)["status"])
                        self.assertEqual((n, n, 3, [b"A"]), (len(self.kept()), len(self.receipts), len(self.writes), self.backups()), again)
                    self.assertEqual((strict, strict or converted), (self.record()["evidence_requested"], self.record()["requires_reference_evidence"]))
                    self.assertEqual(strict or converted, "reference_evidence" in json.loads(self.slip.read_text("utf8"))["readback"])
                    self.assertEqual(((True, ""), True), self.wants(strict))
                self.assertEqual((3, 1), (len({ref for ref, *_ in self.kept()}), len({number for _, number, _ in self.kept()})))
                self.uses[0]["basis_refs"] = ["user_message:30"]
                self.assertEqual(("success", 3), (self.ask(False)["status"], len(self.kept())), "只换依据引用不另记")
            self.doCleanups()
            self.setUp()

    def test_a_changed_proof_requirement_is_not_mixed_into_an_unfinished_upload(self):
        """还差一件时证明要求变了：发送以前就停，已写成的照实报，一件不补。按原来的要求只补那一件，再为新要求另记一次。"""
        for was in (False, True):
            with self.subTest(was=was):
                self.plain()
                first = self.ask(was, fault=self.REFUSE % "interface.md")
                left = {"story.md": "confirmed", "interaction.md": "confirmed", "interface.md": "not_written"}
                self.assertEqual(("write_state_unknown", left, 2), (first["reason"], self.states(first), len(self.writes)))
                rest, ref = dict(resume_paths=[f"{self.HOME}/AR/attachments/interface.md"], resume_baseline=first["remote_version"]), self.record()["id"]
                out = self.ask(not was, **rest)
                self.assertEqual(("formal_attachments_changed", left, first["remote_version"]), (out["reason"], self.states(out), out["remote_version"]), out)
                self.assertEqual((2, None, [ref], was, [b"A"], {}), (len(self.writes), self.remote("interface.md"), [r for r, *_ in self.kept()], self.record()["evidence_requested"], self.backups(), self.receipts))
                self.assertEqual("success", self.ask(was, **rest)["status"])
                self.assertEqual(["design.md", "interaction.md", "interface.md"], self.writes)
                self.assertEqual("success", self.ask(not was)["status"])
                self.assertEqual((2, 2, 3, ((True, ""), True)), (len(self.kept()), len(self.receipts), len(self.writes), self.wants(not was)))
            self.doCleanups()
            self.setUp()
        with self.subTest("其实都写成了，只是当时没读到"):
            self.plain()
            self.ask(False, fault=WholeOperation.CUT)
            out = self.ask(True, resume_paths=[f"{self.HOME}/AR/attachments/interface.md"], resume_baseline=self.baseline)
            self.assertEqual(("formal_attachments_changed", {"confirmed"}, 3, {}), (out["reason"], set(self.states(out).values()), len(self.writes), self.receipts), out)

    def test_a_record_that_never_kept_the_request_s_own_requirement(self):
        """旧记录只有合计的证明要求：合计说得准就照它比；渠道转换过正文的说不准，不拿来判定变过。"""
        for converted in (False, True):
            with self.subTest(converted=converted):
                self.plain(converted)
                self.assertEqual("success", self.ask(True)["status"])
                file = self.home / "AR/story-src/publish.json"
                record = json.loads(file.read_text("utf8"))
                del record["archive"]["evidence_requested"]
                file.write_text(json.dumps(record), encoding="utf8")
                self.assertEqual([True, converted], [self.wants(strict)[0][0] for strict in (True, False)])
            self.doCleanups()
            self.setUp()

    def test_checking_the_old_upload_never_signs_for_a_new_use(self):
        """只核原操作：核得清，但给出的是另一份用途时不算成功，不改登记，也不留下能替新用途签收的回执。"""
        a, b = self.uses, self.change(purpose="供联调时核对接口")
        self.assertEqual("success", self.send(a)["status"])
        for count, (one, other) in enumerate(((a, b), (b, a)), 1):
            self.slip.unlink()
            self.assertEqual("success", self.send(one, recover=True)["status"], "登记过的，回执丢了照样补回来")
            record, had = (self.home / "AR/story-src/publish.json").read_bytes(), self.receipts
            out = self.send(other, recover=True)
            self.assertEqual(("not_written", {"not_written"}), (out["reason"], set(self.states(out).values())), out)
            self.assertIn("用途", out["unlock_condition"])
            self.assertEqual((record, had, count), ((self.home / "AR/story-src/publish.json").read_bytes(), self.receipts, len(had)))
            self.assertEqual("success", self.send(other)["status"], "获准后按新的一次办理")
        self.assertEqual((3, 3, 4), (len(self.kept()), len(self.receipts), len(self.writes)))

    def test_a_new_use_is_not_mixed_into_an_unfinished_upload(self):
        """原操作还差一件：新用途不能借补写混进去。按原来的用途补完，再为新用途另记一次。"""
        a, b = self.uses, self.change(purpose="供联调时核对接口")
        first = self.send(a, fault=self.REFUSE % "interface.md")
        self.assertEqual(("write_state_unknown", "not_written"), (first["reason"], self.states(first)["interface.md"]))
        rest = dict(resume_paths=[f"{self.HOME}/AR/attachments/interface.md"], resume_baseline=first["remote_version"])
        for name, reason, kw in (("新办", "write_state_unknown", {}), ("只核", "write_state_unknown", {"recover": True}), ("补写", "formal_attachments_changed", rest)):
            with self.subTest(name):
                out = self.send(b, **kw)
                self.assertEqual((reason, 3, None), (out["reason"], len(self.writes), self.remote("interface.md")), out)
                self.assertIn("用途", out["unlock_condition"])
                self.assertEqual([a[1]["purpose"]], [use for *_, use in self.kept()])
        self.assertEqual("success", self.send(a, **rest, expected_references=None)["status"], "这次没说引用了哪些件，照原操作登记的补")
        self.assertEqual("success", self.send(b)["status"])
        self.assertEqual(([a[1]["purpose"], b[1]["purpose"]], 4, [b"A"]), ([use for *_, use in self.kept()], len(self.writes), self.backups()))
        self.assertEqual((True, ""), self.seen())

    def test_a_registration_cut_short_is_picked_up_where_it_stopped(self):
        """登记新用途时断在不同地方：登记过的沿原操作核清，没登记的不冒充，都不重发，也不多记一份。"""
        a, b = self.uses, self.change(purpose="供联调时核对接口")
        #: 第几次读平台现状时断线；读单件时断线
        nth = "(next, method, p) => { if (method === 'getScope') globalThis.n = (globalThis.n ?? 0) + 1; return method === 'getScope' && globalThis.n === %d ? Promise.reject(Error('cut')) : next(method, p); }"
        once = "(next, method, p) => { if (method === 'getBody') globalThis.n = (globalThis.n ?? 0) + 1; return method === 'getBody' && globalThis.n === 3 ? Promise.reject(Error('cut')) : next(method, p); }"
        for name, fault, registered in (("登记以前", nth % 2, None), ("准备好了还没核任何一件", once, None), ("每件都核过，整组还没核", nth % 3, "write_state_unknown"), ("登记完了，回执没写出来", "", "success")):
            with self.subTest(name):
                self.assertEqual("success", self.send(a)["status"])
                out = self.send(b, fault=fault)
                self.assertEqual("success" if registered == "success" else "waiting", out["status"], out)
                if registered == "success":
                    self.slip.unlink()
                self.assertFalse(self.slip.exists(), "上一次的回执在，这一次的还没有")
                self.assertEqual(registered == "success", self.seen()[0])
                back = self.send(b, recover=True)
                if registered:
                    self.assertEqual("success", back["status"], back)
                else:
                    self.assertEqual("not_written", back["reason"], back)
                    self.assertFalse(self.seen()[0])
                    self.assertEqual("success", self.send(b)["status"])
                self.assertEqual((True, 2), (self.slip.exists(), len(self.receipts)))
                self.assertEqual(([a[1]["purpose"], b[1]["purpose"]], 4, [b"A"], (True, "")), ([use for *_, use in self.kept()], len(self.writes), self.backups(), self.seen()))
            self.doCleanups()
            self.setUp()

    def test_a_new_use_still_needs_everything_a_new_upload_needs(self):
        """换用途不是覆盖许可：平台被别人动过、审读失效、渠道关了都停，原来那次的结果不受影响。"""
        a, b = self.uses, self.change(purpose="供联调时核对接口")
        with self.subTest("第一次是确认覆盖的"):
            yes = dict(overwrite_confirmation={**self.baseline, "user_ref": "user_message:m2"})
            self.assertEqual("success", self.send(a, **yes)["status"])
            self.assertEqual("success", self.send(b, **yes)["status"])
            self.assertNotIn("overwrite_confirmation", self.record(), "换用途用不着覆盖许可，也不沿用")
        self.doCleanups()
        self.setUp()
        a, b = self.uses, self.change(purpose="供联调时核对接口")
        self.assertEqual("success", self.send(a)["status"])
        body, real = self.page.read_bytes(), self.answer
        for name, reason, over in (("审读失效", "review_required", {"publication": {"review": {"required": True, "verdict": "ready", "current": False}}}), ("渠道关了", "binding_unavailable", {"scheduled": False})):
            with self.subTest(name):
                self.answer = lambda **kw: real(**{**kw, **over})  # noqa: B023
                self.assertEqual(reason, self.send(b)["reason"])
                self.assertEqual("success", self.send(a)["status"], "没有变化的重入照常成功")
        self.answer = real
        for name, change in (("别人改了正文", b"theirs"), ("字节没变，版本变了", body)):
            with self.subTest(name):
                self.page_is(change, "v9")
                self.assertEqual("version_conflict", self.send(b)["reason"])
                self.assertEqual("version_conflict", self.send(b, self.payload(baseline=self.baseline), overwrite_confirmation={**self.baseline, "user_ref": "user_message:1"})["reason"], "早先的确认不管现在这一版")
        self.assertEqual(([a[1]["purpose"]], 4, body), ([use for *_, use in self.kept()], len(self.writes), self.page.read_bytes()))


class HalfWritten(Scene):
    """V15：发了一半以后，先核、再只补没发的；别人改过和没读到分开说。"""

    def test_five_steps_four_writes_one_backup(self):
        """交互说明丢了回执：只核一次，再凭确切版本补接口说明。全程平台写入 4 次，备份一份。"""
        out = self.managed(fault=self.LOST % "interaction.md")
        self.assertEqual("write_state_unknown", out["reason"], out)
        self.assertEqual(3, len(self.writes))
        # 能读到平台时当场核清；读不到就如实记为不知道
        offline = "(next, method, p) => method === 'getScope' ? Promise.reject(Error('offline')) : next(method, p)"
        blind = self.managed(recover=True, fault=offline)
        self.assertEqual(("write_state_unknown", None), (blind["reason"], blind["remote_version"]))
        self.assertEqual({"story.md": "unknown", "flow.svg": "unknown", "interaction.md": "unknown", "interface.md": "not_written"}, self.states(blind))

        checked = self.managed(recover=True)
        self.assertEqual("write_state_unknown", checked["reason"], "部分成功绝不能说成一件没发")
        self.assertEqual({"story.md": "confirmed", "flow.svg": "confirmed", "interaction.md": "confirmed", "interface.md": "not_written"}, self.states(checked))
        self.assertEqual(3, len(self.writes), "核原操作写了平台")
        self.assertEqual("write_state_unknown", self.managed()["reason"], "没有补写许可，不自己接着写")
        self.assertEqual(3, len(self.writes))

        rest, at = ["out/AR/attachments/interface.md"], checked["remote_version"]
        for wrong in (dict(resume_paths=rest), dict(resume_paths=rest, resume_baseline=at, recover=True)):
            self.assertEqual("invalid_payload", self.managed(**wrong)["reason"])
        for wrong in (dict(resume_paths=rest, resume_baseline={**at, "revision": "other"}), dict(resume_paths=rest, resume_baseline={**at, "sha256": "0" * 64}),
                      dict(resume_paths=["out/AR/attachments/interaction.md"], resume_baseline=at)):
            self.assertEqual("write_state_unknown", self.managed(**wrong)["reason"])
        self.assertEqual("conditional_write_unavailable", self.managed(resume_paths=rest, resume_baseline=at, caps="atomic_create")["reason"])
        self.assertEqual(3, len(self.writes))

        done = self.managed(resume_paths=rest, resume_baseline=at)
        self.assertEqual("success", done["status"], done)
        self.assertEqual(["design.md", "flow.svg", "interaction.md", "interface.md"], self.writes)
        self.assertEqual([b"A"], self.backups())
        op = json.loads((self.home / "AR/story-src/publish.json").read_text("utf8"))["archive"]
        self.assertEqual([(rest, at)], [(r["paths"], r["baseline"]) for r in op["resumes"]])

    def test_finishing_the_rest_needs_the_same_standing_as_the_first_write(self):
        """补剩余件也是写平台：渠道关了、审读失效、正式稿失效、点名原件换过、收件归了别人，两个入口都不补。旧结果仍可以核。"""
        rest = ["out/AR/attachments/interface.md"]
        for entrance in ("managed", "standalone"):
            with self.subTest(entrance):
                send = self.managed if entrance == "managed" else self.archive
                first = send(fault=self.REFUSE % "interface.md")
                at, count = first["remote_version"], len(self.writes)
                self.assertEqual({"story.md": "confirmed", "flow.svg": "confirmed", "interaction.md": "confirmed", "interface.md": "not_written"}, self.states(first))
                resume = (lambda: self.managed(resume_paths=rest, resume_baseline=at)) if entrance == "managed" else (lambda: self.node(CLI, *first["next_args"], "--json"))
                check = (lambda: self.managed(recover=True)) if entrance == "managed" else (lambda: self.publish("--archive", "--archive-id", first["archive_id"], "--recover-only"))
                cases = {"binding_unavailable": dict(scheduled=False), "review_required": dict(publication={"review": {"required": True, "verdict": "ready", "current": False}}),
                         "document_changed": dict(publication={"local_current": False}), "publication_provider_mismatch": dict(publication={"plugin_id": "other"}), "origin_gap": dict(origin_gap="原件缺失")}
                for reason, over in cases.items():
                    self.answer(**over)
                    out = resume()
                    self.assertEqual((reason, count), (out["reason"], len(self.writes)), out)
                    self.assertEqual("confirmed", self.states(out)["story.md"], "停下的续写仍要说清哪些已经写成")
                    self.assertEqual("write_state_unknown", check()["reason"], "只核旧结果不需要这些条件")
                self.answer()
                self.put("docs/interface.md", "接口说明，又改了\n")
                self.assertEqual(("named_copy_mismatch", count, None), (resume()["reason"], len(self.writes), self.remote("interface.md")))
                self.put("docs/interface.md", "接口说明\n")
                self.assertEqual("success", resume()["status"])
                self.assertEqual((count + 1, [b"A"]), (len(self.writes), self.backups()))
            self.doCleanups()
            self.setUp()

    def test_a_file_taken_off_the_formal_list_is_not_sent_by_the_rest(self):
        """补剩余件之前，原操作里的正式附件要仍是现在正式随传的那一组。撤下、换版、改用途、换原件、多出一件都不补；旧结果照常可核。"""
        extra = "out/AR/attachments/extra.md"
        self.put(extra, "平台必交\n")
        self.put("docs/moved/interface.md", "接口说明\n")
        attachments, uses = self.attachments, self.uses
        first = self.archive(fault=self.REFUSE % "interface.md")
        count = len(self.writes)
        other = [*uses[:2], {**uses[2], "purpose": "只供内部查看"}]
        swapped = [*uses[:2], {**uses[2], "original": self.file("docs/moved/interface.md")}]
        more = ([*attachments, self.file(extra, "extra.md")], [*uses, {"path": extra, "uses": ["required"], "purpose": "平台必交", "basis_refs": ["story-policy.json"]}])
        told = {"撤下没发的": "interface.md 已不在", "撤下已发的": "flow.svg 已不在", "换了用途": "用途", "换成同样内容的另一份原件": "原件换了", "多出一件必交的": "extra.md 是后来加进"}
        for name, listed in {"撤下没发的": (attachments[:2], uses[:2]), "撤下已发的": (attachments[1:], uses[1:]), "换了用途": (attachments, other),
                             "换成同样内容的另一份原件": (attachments, swapped), "多出一件必交的": more}.items():
            with self.subTest(name):
                self.answer(publication={"attachments": listed[0], "attachment_uses": listed[1], **({"expected_references": [], "requires_reference_evidence": False} if name == "撤下已发的" else {})})
                out = self.node(CLI, *first["next_args"], "--json")
                self.assertEqual(("formal_attachments_changed", count, None), (out["reason"], len(self.writes), self.remote("interface.md")), out)
                self.assertIn(told[name], out["unlock_condition"])
                self.assertEqual("write_state_unknown", self.publish("--archive", "--archive-id", first["archive_id"], "--recover-only")["reason"])
        self.answer(publication={"attachments": [*attachments[:2], {**attachments[2], "sha256": "9" * 64}]})
        self.assertEqual(("formal_attachments_changed", count), (self.node(CLI, *first["next_args"], "--json")["reason"], len(self.writes)), "正式清单换到了另一版")
        self.answer()
        kept = self.home / "AR/story-src/publish.json"
        saved = kept.read_bytes()
        kept.write_text(json.dumps({**json.loads(saved), "archive": {k: v for k, v in self.record().items() if k != "formal"}}), encoding="utf8")
        self.assertEqual(("formal_attachments_unknown", count), (self.node(CLI, *first["next_args"], "--json")["reason"], len(self.writes)), "记录里没有当时的正式清单")
        kept.write_bytes(saved)
        self.assertEqual("success", self.node(CLI, *first["next_args"], "--json")["status"])
        self.assertEqual((count + 1, "接口说明\n".encode("utf8")), (len(self.writes), self.remote("interface.md")))
        # 原来那一次办完了，正式附件又多出一件：旧结果可以核，不说成现在这一组也到了
        whole = lambda: (self.publish("--status", "--request-file", self.request)["matches_readback"], self.publish("--archive", "--archive-id", first["archive_id"], "--recover-only"))  # noqa: E731
        matched, done = whole()
        self.assertEqual((True, "success", False), (matched, done["status"], "note" in done), done)
        self.answer(publication={"attachments": more[0], "attachment_uses": more[1]})
        matched, done = whole()
        self.assertEqual((False, "success"), (matched, done["status"]), done)
        self.assertIn("extra.md 是后来加进", done["note"])

    def test_the_host_list_during_its_own_pending_upload_does_not_vouch_for_the_draft(self):
        """受管待办期间宿主交回的附件清单说的是原操作。现稿已经不带的正式资源，不能拿那份清单当证明再补上去。"""
        rest = ["out/AR/figures/publish/flow.svg", *(f"out/AR/attachments/{n}" for n in ("interaction.md", "interface.md"))]
        at, busy = self.managed(fault=self.REFUSE % "flow.svg")["remote_version"], dict(row={"pending_operation_id": sha(canonical(self.payload()))}, pending_operation_id=sha(canonical(self.payload())))
        self.put("out/AR/attachments/extra.md", "平台必交\n")
        kept, extra = {k: self.attachments[0][k] for k in ("path", "sha256")}, self.file("out/AR/attachments/extra.md")
        for resources, told in (([], "已不在正式附件里"), ([{"path": rest[0], "sha256": "9" * 64}], "换过版"), ([kept, extra], "extra.md 是后来加进")):
            self.answer(**busy, publication={"archive_pending": True, "resources": resources})
            out = self.managed(resume_paths=rest, resume_baseline=at)
            self.assertEqual(("formal_attachments_changed", ["design.md"]), (out["reason"], self.writes), out)
            self.assertIn(told, out["unlock_condition"])
        # 只在本地用的增强图也在正式资源里，它不随稿归档，多出来不影响补传
        self.put("out/AR/figures/local/big.svg", svg().replace("400", "440"))
        self.answer(**busy, publication={"archive_pending": True, "resources": [kept, self.file("out/AR/figures/local/big.svg")]})
        self.assertEqual("success", self.managed(resume_paths=rest, resume_baseline=at)["status"])

    def test_a_file_named_only_for_that_upload_is_still_finished(self):
        """只为那一次临时点名的件本来就不在正式清单里，续写按原件核；同一张图又正式又点名，只传一次。"""
        self.put("docs/extra.md", "补充说明\n")
        self.put("docs/named.json", json.dumps([{"original": "docs/extra.md", "remote_name": "zz.md", "purpose": "补充说明", "basis_ref": "user_message:20"},
                                               {"original": "out/AR/figures/publish/flow.svg", "purpose": "单独打开", "basis_ref": "user_message:20"}]))
        first = self.archive("--attachments", "docs/named.json", fault=self.REFUSE % "zz.md")
        self.assertEqual("not_written", self.states(first)["extra.md"], first)
        self.put("docs/extra.md", "补充说明，又改了\n")
        self.assertEqual("attachment_changed", self.node(CLI, *first["next_args"], "--json")["reason"])
        self.put("docs/extra.md", "补充说明\n")
        self.assertEqual("success", self.node(CLI, *first["next_args"], "--json")["status"])
        self.assertEqual(["design.md", "flow.svg", "interaction.md", "interface.md", "zz.md"], self.writes)

    def test_someone_else_changing_a_sent_file_is_a_conflict_not_an_unknown(self):
        self.managed(fault=self.REFUSE % "interface.md")
        self.attach("flow.svg", b"other")
        out = self.managed(recover=True)
        self.assertEqual("version_conflict", out["reason"], out)
        self.assertEqual({"story.md": "confirmed", "flow.svg": "conflict", "interaction.md": "confirmed", "interface.md": "not_written"}, self.states(out))
        self.assertIn("flow.svg", out["unlock_condition"])
        names = {p.name: sha(p.read_bytes()) for p in (self.page.parent / "attachments").iterdir()}
        self.assertEqual(composite(sha(self.page.read_bytes()), names.items()), out["remote_version"]["sha256"])
        again = self.managed(resume_paths=["out/AR/attachments/interface.md"], resume_baseline=out["remote_version"])
        self.assertEqual(("version_conflict", 3), (again["reason"], len(self.writes)))

    def test_a_change_beside_our_files_stops_the_rest(self):
        """发过的件都还在，平台上却多了一件不是本次写的：剩下的不补。"""
        self.managed(fault=self.REFUSE % "interface.md")
        self.attach("stranger.md", b"stranger")
        out = self.managed(recover=True)
        self.assertEqual("version_conflict", out["reason"], out)
        self.assertIn("stranger.md", out["unlock_condition"])

    def test_a_refusal_says_why_and_a_rejected_first_file_counts_as_not_written(self):
        out = self.managed(fault=self.REFUSE % "design.md")
        self.assertEqual(("permission_denied", {"not_written"}), (out["reason"], set(self.states(out).values())), out)
        self.assertEqual("not_written", self.managed(recover=True)["reason"])
        self.assertEqual([], self.writes)
        # 一件没发过的旧操作，换了基线仍可以首写
        self.assertEqual("success", self.managed()["status"])

    def test_a_real_permission_failure_and_a_failed_backup_write_nothing(self):
        self.page.chmod(stat.S_IREAD)
        self.addCleanup(self.page.chmod, stat.S_IREAD | stat.S_IWRITE)
        self.assertEqual("permission_denied", self.managed()["reason"])
        self.page.chmod(stat.S_IREAD | stat.S_IWRITE)
        shelf = self.home / ".backups"
        for file in sorted(shelf.rglob("*"), reverse=True):
            file.unlink() if file.is_file() else file.rmdir()
        shelf.rmdir()
        shelf.write_bytes(b"in the way")
        out = self.managed()
        self.assertEqual(("backup_failed", {"not_written"}), (out["reason"], set(self.states(out).values())), out)
        self.assertEqual(([], b"A"), (self.writes, self.page.read_bytes()))

    def test_a_missing_channel_script_is_named_and_the_old_operation_stays(self):
        self.managed(fault=self.LOST % "design.md")
        self.managed(fault=self.REFUSE % "flow.svg")
        script = self.root / "doc/extensions/devops/adapters/scripts/archive.js"
        script.unlink()
        out = self.managed(recover=True)
        self.assertEqual("adapter_missing", out["reason"], out)
        self.assertEqual("unknown", self.states(out)["story.md"], "渠道脚本缺了，不等于没有发出")
        self.assertIn("不重发", out["unlock_condition"])
        script.write_text("throw Error('broken');", encoding="utf8")
        self.assertEqual("adapter_load_failed", self.managed(recover=True)["reason"])

    def test_no_record_is_not_proof_that_nothing_was_sent(self):
        out = self.managed(recover=True)
        self.assertEqual(("write_state_unknown", {"unknown"}), (out["reason"], set(self.states(out).values())))
        self.put("out/AR/story-src/publish.json", "{broken")
        out = self.managed()
        self.assertEqual(("write_state_unknown", {"unknown"}), (out["reason"], set(self.states(out).values())))
        self.assertEqual([], self.writes)

    def test_an_old_operation_is_judged_by_the_references_it_kept(self):
        """先发成、丢了整组读回；之后稿里多了一张图。旧操作只按它当时的引用核。"""
        offline = "(next, method, p) => { globalThis.sent ||= p.name === 'interface.md' && method === 'putAttachment'; return globalThis.sent && method === 'getScope' ? Promise.reject(Error('offline')) : next(method, p); }"
        old = self.payload()
        self.assertEqual("write_state_unknown", self.managed(fault=offline)["reason"])
        extra = svg().replace("400", "420")
        self.put("out/AR/figures/publish/more.svg", extra)
        self.put("out/AR/story.md", (self.home / "AR/story.md").read_text("utf8") + "\n![新图](figures/publish/more.svg)\n")
        out = self.managed(old, recover=True, expected_references=[*self.references(), {"remote_name": "more.svg", "sha256": sha(extra)}])
        self.assertEqual("success", out["status"], out)

        record = self.home / "AR/story-src/publish.json"
        doc = json.loads(record.read_text("utf8"))
        del doc["archive"]["expected_references"], doc["archive"]["composite_readback"]
        record.write_text(json.dumps(doc), encoding="utf8")
        (self.root / self.request).with_name("publication.receipt.json").unlink()
        out = self.managed(old, recover=True, expected_references=None, requires_reference_evidence=True)
        self.assertEqual("write_state_unknown", out["reason"])
        self.assertIn("没有记录", out["unlock_condition"])
        self.assertEqual("success", self.managed(old, recover=True)["status"], "宿主随原待办传来的引用可以用")
        self.assertEqual(4, len(self.writes))

    def test_the_standalone_command_walks_the_same_two_steps(self):
        out = self.archive(fault=self.LOST % "interaction.md")
        self.assertEqual("write_state_unknown", out["reason"])
        for _ in range(3):
            if not out.get("next_args"):
                break
            out = self.node(CLI, *out["next_args"], "--json")
        self.assertEqual("success", out["status"], out)
        self.assertEqual((["design.md", "flow.svg", "interaction.md", "interface.md"], [b"A"]), (self.writes, self.backups()))


class PuttingItBack(Scene):
    """V16：恢复只动平台正文，写前同样要核版本；图文对不上时说出来。"""

    def test_restore_brings_back_the_body_and_reports_figures_that_no_longer_match(self):
        self.page.write_text("旧稿 ![流程](attachments/flow.svg) ![图二](attachments/gone.svg)", encoding="utf8")
        old = self.page.read_bytes()
        self.attach("flow.svg", b"old flow")
        self.baseline = self.page_is(old, "v1")
        self.answer()
        self.assertEqual("success", self.managed()["status"])
        attached = {p.name: p.read_bytes() for p in (self.page.parent / "attachments").iterdir()}
        story = self.home / "AR/story.md"
        story.write_bytes(b"C")
        before = len(self.writes)
        self.assertEqual("conditional_write_unavailable", self.publish("--restore", caps="atomic_create")["reason"])
        out = self.publish("--restore")
        self.assertEqual(("restored", True), (out["status"], out["verified"]), out)
        self.assertEqual((old, b"C", attached, before + 1), (self.page.read_bytes(), story.read_bytes(), {p.name: p.read_bytes() for p in (self.page.parent / "attachments").iterdir()}, len(self.writes)))
        self.assertEqual(["flow.svg"], [r["remote_name"] for r in out["references"]["stale"]])
        self.assertEqual(b"old flow", (self.home / out["references"]["stale"][0]["backup"]).read_bytes())
        self.assertEqual(["gone.svg"], [r["remote_name"] for r in out["references"]["missing"]])
        self.assertIn("flow.svg", out["message"])

        # 恢复之后再归档：平台现在的样子由恢复解释得清，不算别人改的
        story.write_bytes((DRAFT + "\n\n![流程](figures/publish/flow.svg)\n第二版\n").encode("utf8"))
        self.answer()
        self.assertEqual("success", self.archive()["status"])

    def test_a_closed_channel_stops_a_restore_but_a_changed_draft_does_not(self):
        """恢复也写平台，要渠道现在开着；不要求本地稿重新审过，也不要求它没改过。"""
        self.assertEqual("success", self.archive()["status"])
        ours, count = self.page.read_bytes(), len(self.writes)
        (self.home / "AR/story.md").write_bytes(b"C")
        stale = {"local_current": False, "review": {"required": True, "verdict": "ready", "current": False}}
        self.answer(scheduled=False, publication=stale)
        self.assertEqual("binding_unavailable", self.publish("--restore")["reason"])
        self.page.write_bytes(b"THIRD")
        self.assertEqual("binding_unavailable", self.publish("--restore")["reason"])
        self.page.write_bytes(ours)
        self.assertEqual((ours, count), (self.page.read_bytes(), len(self.writes)))
        self.answer(publication=stale)
        self.assertEqual("restored", self.publish("--restore")["status"])
        self.assertEqual((b"A", count + 1), (self.page.read_bytes(), len(self.writes)))

    def test_several_archives_ask_which_one_and_a_foreign_version_is_backed_up_first(self):
        self.assertEqual("success", self.archive()["status"])
        self.put("out/AR/story.md", (self.home / "AR/story.md").read_text("utf8") + "\n第二版\n")
        self.answer()
        self.assertEqual("success", self.archive()["status"])
        count, now = len(self.writes), self.page.read_bytes()
        out = self.publish("--restore")
        self.assertEqual(("ambiguous_archive", 2), (out["reason"], len(out["candidates"])))
        self.assertEqual((count, now), (len(self.writes), self.page.read_bytes()))

        first = next(c["archive_id"] for c in out["candidates"] if c["before_sha256"] == sha("A"))
        self.page.write_bytes(b"THIRD")
        conflict = self.publish("--restore", "--archive-id", first)
        self.assertEqual(("version_conflict", count), (conflict["reason"], len(self.writes)))
        self.assertEqual("version_conflict", self.publish("--restore", "--archive-id", first, "--confirm-remote", json.dumps({**conflict["remote_version"], "revision": "older"}))["reason"])
        done = self.publish("--restore", "--archive-id", first, "--confirm-remote", json.dumps(conflict["remote_version"]))
        self.assertEqual("restored", done["status"], done)
        self.assertEqual(b"A", self.page.read_bytes())
        self.assertIn(b"THIRD", self.backups(), "恢复盖掉了第三方正文却没有留底")

    def test_a_declined_restore_is_remembered_and_an_already_restored_page_is_only_read(self):
        self.assertEqual("success", self.archive()["status"])
        ours, count = self.page.read_bytes(), len(self.writes)
        self.page.write_bytes(b"THIRD")
        conflict = self.publish("--restore")
        self.assertEqual(sha("THIRD"), conflict["conflict_version"])
        self.assertEqual("version_conflict", self.publish("--restore", "--cancel-conflict", "0" * 64)["reason"], "取消的是另一个版本")
        cancel = self.publish("--restore", "--cancel-conflict", conflict["conflict_version"])
        self.assertEqual("cancelled", cancel["status"])
        record = self.home / "AR/story-src/publish.json"
        saved = record.read_bytes()
        self.assertEqual("cancelled", self.publish("--restore")["status"], "同一版已经决定不恢复，不再追问")
        self.assertEqual((saved, b"THIRD", count), (record.read_bytes(), self.page.read_bytes(), len(self.writes)))
        self.page.write_bytes(ours)
        self.assertEqual("restored", self.publish("--restore")["status"], "平台换了版本，以前的取消不再管用")
        self.assertEqual((b"A", count + 1), (self.page.read_bytes(), len(self.writes)))
        self.assertEqual("restored", self.publish("--restore")["status"])
        self.assertEqual(count + 1, len(self.writes), "平台已经是要恢复的那一版，不该再写")

    def test_a_missing_backup_is_not_replaced_by_the_local_draft(self):
        self.assertEqual("success", self.archive()["status"])
        now, count = self.page.read_bytes(), len(self.writes)
        next((self.home / ".backups/cloud").glob("design-*")).unlink()
        self.assertEqual("backup_unusable", self.publish("--restore")["reason"])
        self.assertEqual((now, count), (self.page.read_bytes(), len(self.writes)))

    def test_the_sheet_keeps_the_old_operation_and_the_current_draft_apart(self):
        self.managed(fault=self.REFUSE % "interface.md")
        self.put("out/AR/story.md", (self.home / "AR/story.md").read_text("utf8") + "\n新稿\n")
        self.answer(row={"pending_operation_id": sha("x")}, pending_operation_id=sha("x"), publication={"archive_pending": True})
        files = {p: p.read_bytes() for p in self.home.rglob("*") if p.is_file()}
        sheet = self.publish("--status", "--request-file", self.request)
        self.assertEqual((False, None, None), (sheet["ready"], sheet["selection_sha256"], sheet["next_args"]))
        notes = {p["remote_name"]: (p["state"], p["note"]) for p in sheet["pending_operation"]["parts"]}
        self.assertEqual(("not_written", "没有发出"), notes["interface.md"])
        self.assertTrue(re.match("上次读回于 .+，本次未核", notes["flow.svg"][1]), notes)
        self.assertEqual("out", sheet["pending_operation"]["output_root"])
        self.assertEqual(sha((self.home / "AR/story.md").read_bytes()), sheet["document"]["sha256"])
        self.assertEqual(files, {p: p.read_bytes() for p in self.home.rglob("*") if p.is_file()}, "查现状写了文件")


class KnowingOurOwnDraft(Scene):
    """取材时平台上的正文是上游材料，还是以前归档上去的稿，由归档记录说明。"""

    def fetched(self, batch):
        return self.node(CLI, "init", self.TICKET, "--out", f"doc/features/{self.TICKET}/inbox/{batch}", "--json")

    def test_the_body_we_delivered_comes_back_as_a_return_not_as_material(self):
        role = lambda out: [i["role"] for i in out["items"]]  # noqa: E731
        first = self.fetched("b1")
        self.assertEqual((["AR"], []), (role(first), first["reviews"]))
        # 写到一半也算发出过
        self.managed(fault=self.REFUSE % "flow.svg")
        half = self.fetched("b2")
        self.assertEqual(([], ["AR-design.md"]), (role(half), [r["origin"] for r in half["reviews"]]))
        self.assertEqual(self.page.read_bytes(), (self.root / half["reviews"][0]["path"]).read_bytes())

        record = self.home / "AR/story-src/publish.json"
        kept = record.read_bytes()
        record.write_text("{broken", encoding="utf8")
        broken = self.fetched("b3")
        self.assertEqual("publish_history_unreadable", broken["reason"], broken)
        record.write_bytes(kept)

        at = self.managed(recover=True)["remote_version"]
        rest = [a["path"] for a in self.attachments]
        self.assertEqual("success", self.managed(resume_paths=rest, resume_baseline=at)["status"])
        self.assertEqual([], role(self.fetched("b4")))
        self.assertEqual([], end_target.story_submitted(self.root, "doc/features", self.TICKET, self.system, native_publication={"output_root": "out", "request_file": self.request}))
        self.assertEqual("restored", self.publish("--restore")["status"])
        self.assertEqual(["AR"], role(self.fetched("b5")), "恢复之后平台上又是上游原件")


class SharedArithmetic(unittest.TestCase):
    def test_both_sides_compute_the_same_operation_id_and_scope(self):
        """与宿主约定的样本：操作编号、整组摘要、空目标，以及一次归档三个时刻的平台样子。"""
        script = """
          const at = m => import('file:///' + process.argv[1].replaceAll('\\\\', '/') + m);
          Promise.all([at('/hooks/shared/paths.mjs'), at('/skills/story/scripts/core/publish-history.mjs')]).then(([p, { scopeAfter }]) => {
            const c = n => String(n).repeat(64), P = JSON.parse(process.argv[2]), id = v => p.sha256Hex(p.canonicalJson(v));
            const item = (remote_path, sha256, done) => ({ remote_path, ...(done ? { readback: { sha256 } } : {}) });
            const op = n => ({ baseline_scope: { document_sha256: c('a'), attachments: [] }, items: { 'AR-design.md': item('design.md', c('f'), n > 0),
              'interface.md': item('interface.md', c(2), n > 1), 'flow.svg': item('flow.svg', c('d'), n > 0), 'interaction.md': item('interaction.md', c(1), n > 0) } });
            console.log(JSON.stringify([id(P), id({ ...P, attachments: [{ ...P.attachments[0], sha256: c(9) }] }),
              p.computeRemoteBaselineSha256(c('f'), [{ remote_name: 'a.svg', sha256: c('d') }]), p.computeRemoteBaselineSha256(null, []), p.computeRemoteBaselineSha256('nope', []),
              ...[0, 1, 2].map(n => scopeAfter(op(n)).sha256), scopeAfter({ items: {} })]));
          });
        """
        sample = {"locator": "DEMO-1", "subject_id": "example", "request_file": "doc/reports/example/request.json", "basis": {"kind": "trivial", "sha256": "b" * 64},
                  "document": {"path": "out/AR/story.md", "sha256": "c" * 64}, "attachments": [{"path": "out/AR/figures/publish/a.svg", "remote_name": "a.svg", "sha256": "d" * 64}],
                  "baseline": {"revision": "v7", "sha256": "e" * 64}}
        proc = subprocess.run(["node", "-e", script, BASE, json.dumps(sample)], capture_output=True, text=True, encoding="utf8", timeout=60)
        self.assertEqual(0, proc.returncode, proc.stderr)
        self.assertEqual(["495584df454655f8a65df28933b34db214e7fb9e7d2f49aabc503fa90c71b726", "20622f8a317fad112673ce1053eb698e6e1e0d7d9d2d10c995873235f5cc4995",
                          "4b7ddd27ea23538bb7331cec37e911779081aaf52c36c5fd9338f564129fe9b8", EMPTY, None, "6330069d3ee992171e860e935cb1ed6e33e4f7ec6b229e0e01847a21f9b82ebd",
                          "b461fbdbdaab8fbf94cca9412cb9ee27363ed5ad3e63c42aa7804c3612052b88", "d064f79ee9112f79088ce2dc206e412972298e7d85ef9a1d51fc918147ad6614", None], json.loads(proc.stdout))

    def test_a_part_is_judged_by_what_was_read_this_time(self):
        """逐件状态的全部情形。`observed` 没有就是没读到，以前的读回不能顶替。"""
        rows = [({}, None, "not_written"), ({}, "B", "not_written"), ({}, "X", "conflict"), ({"pending": True}, None, "unknown"), ({"pending": True}, "B", "unknown"),
                ({"pending": True}, "N", "confirmed"), ({"pending": True}, "X", "conflict"), ({"written_at": "t"}, "B", "unknown"), ({"readback": {"sha256": "N"}}, None, "unknown"),
                ({"readback": {"sha256": "N"}}, "N", "confirmed"), ({"readback": {"sha256": "N"}}, "B", "conflict")]
        script = "import('file:///' + process.argv[1].replaceAll('\\\\', '/') + '/skills/story/scripts/core/publish-history.mjs').then(({ partState }) => console.log(JSON.stringify(JSON.parse(process.argv[2]).map(([i, s]) => partState({ expected_remote_sha256: 'B', local_sha256: 'N', ...i }, s === null ? undefined : { sha256: s })))))"
        proc = subprocess.run(["node", "-e", script, BASE, json.dumps([r[:2] for r in rows])], capture_output=True, text=True, encoding="utf8", timeout=60)
        self.assertEqual([r[2] for r in rows], json.loads(proc.stdout), proc.stderr)


del Scene


if __name__ == "__main__":
    unittest.main()
