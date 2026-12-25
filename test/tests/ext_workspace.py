"""离线夹具的 framework 依赖：临时工程根下接一条指向真实 `yaml` 包的链接。

扩展的 YAML 读取器（`hooks/shared/yaml.mjs`）借 framework harness 的 `yaml` 包：从自己的位置向上找
`framework.config.json` 定工程根，再从 `<根>/framework/harness` 取包。把扩展拷进临时根再起 node 的
套件，临时根下没有 harness，第一次解析会按设计抛错。这里不复制 node_modules、不在测试里退回别的读法，
只给临时根一条指向真实 `yaml` 包的 junction（Windows）或符号链接；`TemporaryDirectory` 清理时链接本身
被删，真实目录不动。

**只链接 yaml 包这一个目录**，不把整个 `framework/harness` 链过去：有的套件会往临时根的
`framework/harness/…` 放替身（比如 ts-node 的替身 runner、空的 check-receipt.ts），整目录链接会让
它们写进真实的 harness。

开发源 `extensions/` 不在任何消费工程里，扩展脚本在那里原地跑不起来（YAML 读取找不到工程根）。
要执行扩展的套件用 `DEV_EXT`：本进程第一次导入时把开发源（含未提交的改动）组成完整包，加上项目知识放进一个临时消费工程的
`doc/extensions`，接好 yaml，进程退出时删掉。核发行内容用 `BASE_PACKAGE`、`FULL_PACKAGE`；只读开发源本身的检查仍读 `extensions/`。
"""
from __future__ import annotations

import atexit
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

import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
HARNESS = REPO_ROOT / "demo" / "framework" / "harness"
DEV_SOURCE = REPO_ROOT / "extensions"
#: 模拟企业层：`enterprise.yaml` 与 `adapters/` 合入基础包即完整包
ENTERPRISE_SOURCE = REPO_ROOT / "test" / "fixtures" / "demo-extension"
#: 拆分后的项目知识：「已适配工程」用的就是它
PROJECT_KNOWLEDGE = ENTERPRISE_SOURCE / "knowledge"

sys.path.insert(0, str(REPO_ROOT / "test" / "scripts"))
import publish_to_demo  # noqa: E402
from design_fixture import (  # noqa: E402,F401  接 Framework 的做法与失效形态运行器共用一份
    ensure_framework, framework_identity_key, framework_under_test,
    installed_package_matches_framework, overlay_framework, project_root_of)
import design_fixture  # noqa: E402

#: 固定的宿主只读回件，见 `use_host_replies`
HOST_READ = REPO_ROOT / "test" / "fixtures" / "host-read"
#: 当前用例用过固定宿主回件时记为 `fixture`。形状取自对方工作区，没有经过正式候选。conftest 逐条记入结果，不与真实接入相加
HOST_KINDS: set[str] = set()
HOST_SHAPE = json.loads((HOST_READ / "shape.json").read_text(encoding="utf-8"))
#: 被测 Framework 自己带公开读口时才能核真实回件
HOST_READS_PUBLICLY = (framework_under_test() / "harness" / "extension-read.cjs").is_file()
AWAITING_HOST = "等待候选：被测 Framework 还没有公开只读接口，装不进这版插件"
HOST_VERSION = json.loads((framework_under_test() / "package.json").read_text(encoding="utf-8"))["version"]


def _fits(shape, value, where):
    """回件字段、类型和空值要与取样形状一致，多写少写都算错。"""
    if shape == "any":
        return
    if isinstance(shape, str) and "|" in shape:
        assert (value is None and shape.endswith("?")) or value in shape.rstrip("?").split("|"), f"{where} 只能是 {shape}：{value!r}"
        return
    if isinstance(shape, dict) and set(shape) == {"nullable"}:
        if value is not None:
            _fits(shape["nullable"], value, where)
    elif isinstance(shape, dict):
        assert isinstance(value, dict), f"{where} 应为对象"
        names = {k.rstrip("?"): k for k in shape}
        extra, lost = set(value) - set(names), {n for n, k in names.items() if not k.endswith("?")} - set(value)
        assert not extra and not lost, f"{where} 多出 {sorted(extra)}，缺少 {sorted(lost)}"
        for name in value:
            _fits(shape[names[name]], value[name], f"{where}.{name}")
    elif isinstance(shape, list):
        assert isinstance(value, list), f"{where} 应为列表"
        for i, item in enumerate(value):
            _fits(shape[0], item, f"{where}[{i}]")
    else:
        kinds = {"string": str, "boolean": bool, "number": (int, float)}
        assert (value is None and shape.endswith("?")) or isinstance(value, kinds[shape.rstrip("?")]), f"{where} 应为 {shape}：{value!r}"


def _merge(base, over):
    return {**base, **{k: _merge(base[k], v) if isinstance(v, dict) and isinstance(base.get(k), dict) else v for k, v in over.items()}}


def host_data(template, **over):
    """取 `replies/<template>.json` 的正常情形，只改给出的字段。"""
    return _merge(json.loads((HOST_READ / "replies" / f"{template}.json").read_text(encoding="utf-8")), over)


def host_reply(kind, data=None, **over):
    """一份 `ok` 回件，形状先与取样文件对过。"""
    data = host_data(kind, **over) if data is None else data
    _fits(HOST_SHAPE["kinds"][kind], data, kind)
    return {"status": "ok", "data": data}


def action_input(kind, data):
    """宿主交给动作脚本的输入，字段先与取样文件对过。"""
    _fits(HOST_SHAPE["action_input"][kind], data, kind)
    return data


def use_host_replies(root, **replies) -> None:
    """给临时工程接上固定的宿主只读回件，结论一律记为 `host: fixture`，不能当作接入了真实宿主。

    `requests` 是候选行的列表，其余是 `[{"when": 查询字段, "reply": 回件}]`，任何一类也可以直接给一份失败回件。
    没给的类别沿用上次。模块只写进真实目录：`framework/` 是链接时先换成逐项补接的目录，被链接的 Framework 不动。
    """
    root = Path(root)
    framework, harness = root / "framework", root / "framework" / "harness"
    for link in (framework, harness):
        if link.is_symlink() or design_fixture._is_junction(link):
            os.unlink(link) if link.is_symlink() else os.rmdir(link)
    (harness / "node_modules").mkdir(parents=True, exist_ok=True)
    overlay_framework(root)
    if not replies and HOST_READS_PUBLICLY:
        return
    HOST_KINDS.add("fixture")
    shutil.copy2(HOST_READ / "extension-read.cjs", harness / "extension-read.cjs")
    chosen = harness / "host-read.json"
    known = json.loads(chosen.read_text(encoding="utf-8")) if chosen.is_file() else {}
    chosen.write_text(json.dumps({**known, **replies}, ensure_ascii=False), encoding="utf-8")


def use_received_draft(root, feature, story_sha, **publication) -> None:
    """宿主说这份稿已经正式收件，应传的就是这些件；不给就是只有正文。"""
    request, home = f"doc/reports/request/{feature}/component-design/request.json", f"doc/features/{feature}"
    (Path(root) / request).parent.mkdir(parents=True, exist_ok=True)
    (Path(root) / request).touch()
    data = host_data("delivery", request_file=request, subject_id=feature, locator=feature, plugin_id="devops", output_root=home, recorded_document_sha256=story_sha, publication={
        "plugin_id": "devops", "local_current": True, "complete": True, "document": {"path": f"{home}/AR/story.md", "sha256": story_sha}, "resources": [],
        "attachments": [], "attachment_uses": [], "expected_references": [], "requires_reference_evidence": False, "editor_sources": [], **publication})
    use_host_replies(root, requests=[{k: data[k] for k in host_data("requests")["items"][0]}], delivery=[{"when": {"request_file": request}, "reply": host_reply("delivery", data)}])


def archive_with_named_original(root, feature, system) -> Path:
    """真归档一次：正文加一份用户点名的附件，平台现版由用户看过再覆盖，记录由产品自己写。返回用户点名的那份原件。"""
    root, home, request = Path(root), f"doc/features/{feature}", f"doc/reports/request/{feature}/component-design/request.json"
    original, copy = root / "docs/interface.md", root / home / "AR/attachments/interface.md"
    for file in (original, copy):
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes("接口说明\n".encode("utf-8"))
    digest = hashlib.sha256(original.read_bytes()).hexdigest()
    if not (root / "framework.config.json").exists():
        (root / "framework.config.json").write_text("{}\n", encoding="utf-8")
    (Path(system) / feature / "detail.json").write_text(json.dumps({"reqNo": feature, "type": "AR"}), encoding="utf-8")
    use_received_draft(root, feature, hashlib.sha256((root / home / "AR/story.md").read_bytes()).hexdigest(),
                       attachments=[{"path": f"{home}/AR/attachments/interface.md", "remote_name": "interface.md", "sha256": digest}],
                       attachment_uses=[{"path": f"{home}/AR/attachments/interface.md", "uses": ["named"], "purpose": "接口说明", "original": {"path": "docs/interface.md", "sha256": digest}, "basis_refs": ["user_message:12"]}])
    use_host_replies(root, extension=[{"when": {}, "reply": host_reply("extension", {"extensionRoot": "doc/extensions", "manifest": {}, "installations": [], "findings": [], "manifestErrors": [],
                                                                                     "rows": [{"bindingId": "story-archive-action", "state": "scheduled"}]})}])

    def cli(*args):
        run = subprocess.run(["node", str(root / "doc/extensions/devops/base/skills/story/scripts/core/story-cli.mjs"), "publish", "--feature", feature, "--request-file", request, *args, "--json"],
                             cwd=root, env={**os.environ, "STORY_REQUIREMENT_SYSTEM_DIR": str(system)}, capture_output=True, text=True, encoding="utf-8", timeout=60)
        return json.loads(run.stdout)
    sheet = cli("--status", "--remote")
    assert sheet.get("remote_version"), sheet
    out = cli("--archive", "--selection-sha256", sheet["selection_sha256"], "--confirm-remote", json.dumps(sheet["remote_version"]))
    assert out["status"] == "success", out
    return original


def host_queries(root, kind=None) -> list[dict]:
    """插件到目前为止发出的宿主查询。"""
    log = Path(root) / "framework" / "harness" / "host-read.log"
    rows = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()] if log.is_file() else []
    return [row for row in rows if kind is None or row["kind"] == kind]


def said(subject, question=None, answer=None, *, commission=None, ref="s1#u1", number=1) -> list[dict]:
    """用户说过的话，作为 `interaction` 的固定回件：发起本单的那句，和给了 `question` 时本题的答复。
    `question` 是展示给用户的原文；答复既能按这段原文取，也能按首次核实返回的定位再取。"""
    commission = commission or f"开发 {subject}"
    rows = [({"basis": "operation"}, {"basis": "operation", "operation_ref": ref, "subject_ref": subject, "subject_named": True, "excerpt": commission}),
            ({"basis": "origin"}, {"basis": "origin", "origin_ref": ref, "subject_ref": subject, "excerpt": commission})]
    if question is not None:
        q, a = f"q{number}", f"a{number}"
        fact = {"basis": "reply", "origin_ref": ref, "subject_ref": subject, "question_ref": q, "reply_ref": a, "question_excerpt": question, "excerpt": answer}
        rows += [({"basis": "reply", "question_ref": question}, fact), ({"basis": "reply", "question_ref": q, "reply_ref": a}, fact)]
    return [{"when": {"subject_ref": subject, **when}, "reply": host_reply("interaction", fact)} for when, fact in rows]


class MaterialTalk:
    """一张单的材料问答：起点是原请求（`request`）或本次操作（`request=None`），命令走真实 `story-cli`，用户的话由固定回件给出。
    `fact` 是最近一次答复核实的结果，也就是宿主受理后交给取材动作的那一份。"""

    def __init__(self, ws, fid, request="request.json", *, env=None, ref="s1#u1", **row):
        self.ws, self.fid, self.request, self.env, self.ref, self.row = Path(ws), fid, request, env, ref, row
        # 宿主按原请求里记的定位认办理对象，写成 `local:` 单目录的也只认原样
        self.subject = row.get("locator") or fid
        self.start = ["--request-file", request] if request else ["--operation-ref", ref]
        self.asked = self.shown = self.fact = None
        self.turn, self.told = 0, []
        if request:
            (self.ws / request).parent.mkdir(parents=True, exist_ok=True)
            (self.ws / request).touch()
            self.deliver()

    def deliver(self, **over):
        """原请求现在的样子；`external_source` 给出后就是设计者手里的那一批。"""
        data = host_data("delivery", **{"request_file": self.request, "subject_id": self.fid, **self.row, **over})
        use_host_replies(self.ws, requests=[{k: data[k] for k in host_data("requests")["items"][0]}],
                         delivery=[{"when": {"request_file": self.request}, "reply": host_reply("delivery", data)}])

    def cli(self, *args, code=0, env=None):
        cli = self.ws / "doc/extensions/devops/base/skills/story/scripts/core/story-cli.mjs"
        proc = subprocess.run(["node", str(cli), *args, "--json"], cwd=self.ws, capture_output=True, text=True, encoding="utf-8",
                              timeout=120, env={**os.environ, **(self.env or {}), **(env or {})})
        assert proc.returncode == code, f"退出 {proc.returncode}：{proc.stdout}{proc.stderr}"
        return json.loads(proc.stdout)

    def status(self, *args):
        return self.cli("status", "--feature", self.fid, *self.start, *args)

    def show(self, *args):
        """看盘点。有要问的就当作原样展示给了用户，记住问句和当时的盘点摘要。"""
        return self._look(self.status(*args))

    def take(self, *args, **kw):
        """取件并看盘点。"""
        return self._look(self.cli("init", self.fid, *self.start, *args, **kw))

    def _look(self, view):
        handoff = view.get("confirmation_handoff") or {}
        if handoff.get("ask"):
            self.asked, self.shown, self.args = handoff["ask"], handoff["inventory_sha256"], handoff["next_import_args"][:-1]
        return view

    def _from_here(self, rows):
        """一句话只对它自己的那次委托成立：起点换成别的请求或操作，就取不到这份回件。"""
        start = {"request_file": self.request} if self.request else {"operation_ref": self.ref}
        return [row if row["when"]["basis"] == "operation" else {**row, "when": {**row["when"], **start}} for row in rows]

    def answer(self, text="不补了，就这些", data=None, *, confirm=True, code=0, reply=None, env=None):
        """用户答了最近展示的那一句，主会话照回件里的参数导入。`reply` 换成宿主的另一种结论。"""
        self.turn += 1
        rows = self._from_here(said(self.subject, self.asked, text, ref=self.ref, number=self.turn))
        fact = {"status": "ok", "data": rows[-1]["reply"]["data"]}
        if reply:
            rows = rows[:2] + [{**row, "reply": reply} for row in rows[2:]]
        # 按问句原文取到的是最近一次答复，按定位取仍是各自那一次
        self.told = rows + [row for row in self.told if "reply_ref" in row["when"]]
        use_host_replies(self.ws, interaction=self.told)
        done = self.cli(*self.args, *(["--confirm"] if confirm else []), *(["--data", json.dumps(data, ensure_ascii=False)] if data else []), code=code, env=env)
        if done.get("confirmation", {}).get("applied"):
            self.fact = fact
        return done

    def tell(self, text, data=None, *, reply=None, code=0):
        """用户没被问就主动说了一句，主会话照 `status` 给的参数核这句话并导入。`reply` 换成宿主的另一种结论。"""
        args = self.status()["selection"]["amend_args"]
        self.turn += 1
        ref = f"m{self.turn}"
        fact = {"basis": "statement", "origin_ref": self.ref, "subject_ref": self.subject, "message_ref": ref, "excerpt": text}
        self.told = self._from_here([{"when": {"subject_ref": self.subject, "basis": "statement", key: value}, "reply": reply or host_reply("interaction", fact)}
                                     for key, value in (("message_quote", text), ("message_ref", ref))]) + self.told
        use_host_replies(self.ws, interaction=self.told)
        for flag, value in (("--message-quote", text), ("--data", json.dumps(data or {}, ensure_ascii=False))):
            args[args.index(flag) + 1] = value
        done = self.cli(*args, code=code)
        if done.get("confirmation", {}).get("applied"):
            self.fact = {"status": "ok", "data": fact}
        return done

    def settle(self, data=None, **kw):
        """看盘点、问一句、按答复导入。"""
        self.show()
        return self.answer(data=data, **kw)


def without_host_reads(root) -> None:
    """让临时工程像还没有公开读口的宿主。"""
    (Path(root) / "framework" / "harness" / "extension-read.cjs").unlink()


def policy_review(root, required: bool) -> None:
    """企业政策里要不要独审。随包必需规则停用后宿主会停在原处，所以改的是政策内容，不是启停。"""
    file = Path(root) / "doc/extensions/devops/adapters/hooks/story-policy.json"
    file.write_text(json.dumps({**json.loads(file.read_text(encoding="utf-8")), "review_required_when_published": required}, ensure_ascii=False), encoding="utf-8")


def real_host_reads(root) -> None:
    """撤掉固定回件，此后由被测 Framework 自己的公开读口回答。"""
    without_host_reads(root)
    overlay_framework(root)


def as_candidate(root) -> dict[str, str]:
    """把临时工程现在的读口登记进它自己的发布清单，返回观察入口要的环境变量，只在观察那一刻用。逐文件核对因此成立，结论仍来自固定回件。"""
    framework = Path(root) / "framework"
    manifest = framework / "RELEASE-MANIFEST.json"
    doc = json.loads(manifest.read_text(encoding="utf-8"))
    reader = framework / "harness/extension-read.cjs"
    doc["files"] = [f for f in doc["files"] if f["path"] != "harness/extension-read.cjs"]
    if reader.is_file():
        doc["files"].append({"path": "harness/extension-read.cjs", "sha256": hashlib.sha256(reader.read_bytes()).hexdigest()})
    manifest.write_text(json.dumps(doc), encoding="utf-8")
    (framework / "RELEASE-MANIFEST.sha256").write_text(hashlib.sha256(manifest.read_bytes()).hexdigest(), encoding="utf-8")
    return {"STORY_TEST_FRAMEWORK_ROOT": str(framework)}


def link_framework(root) -> Path:
    """接入被测 Framework，并接上默认的固定回件：没有原请求，安装与设计三类核工程里的真实件。"""
    root = Path(root)
    fresh = not (root / "framework").exists()
    target = design_fixture.link_framework(root)
    if fresh:
        use_host_replies(root)
    return target


def managed_story(root, feature, story, *, request_file=None, **over) -> dict:
    """一张已有正式收件的原请求：现稿就是签收的那一版，不要求独审。改动处用 `over` 给出，返回 `delivery` 的数据。"""
    root, story = Path(root), Path(story)
    request_file = request_file or f"doc/reports/request/{feature}/component-design/request.json"
    (root / request_file).parent.mkdir(parents=True, exist_ok=True)
    (root / request_file).touch()
    document = {"path": story.relative_to(root).as_posix(), "sha256": hashlib.sha256(story.read_bytes()).hexdigest()}
    data = _merge(host_data("delivery", request_file=request_file, subject_id=feature, recorded_document_sha256=document["sha256"],
                            output_root=story.parents[1].relative_to(root).as_posix(),
                            publication={"local_current": True, "complete": True, "document": document}, request={"complete": True}), over)
    use_host_replies(root, requests=[{k: data[k] for k in host_data("requests")["items"][0]}],
                     delivery=[{"when": {"request_file": request_file}, "reply": host_reply("delivery", data)}])
    return data


def link_harness_yaml(root: Path) -> Path:
    """让临时工程根像一个接入了 framework 的工程：`framework.config.json`（缺则写空配置，扩展对空配置
    一律取默认路径）、指向被测 Framework 真实 `yaml` 包的 `framework/harness/node_modules/yaml` 链接，并补接
    Framework 缺的部分（阶段钩子按原生身份找施工单位目录）；已存在的都不动。返回 yaml 链接路径。"""
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    config = root / "framework.config.json"
    if not config.exists():
        config.write_text("{}\n", encoding="utf-8")
    target = root / "framework" / "harness" / "node_modules" / "yaml"
    if not target.exists():
        target.parent.mkdir(parents=True, exist_ok=True)
        source = framework_under_test() / "harness" / "node_modules" / "yaml"
        if sys.platform == "win32":
            import _winapi
            _winapi.CreateJunction(str(source), str(target))
        else:
            os.symlink(source, target, target_is_directory=True)
    use_host_replies(root)
    return target


#: 宿主入口所在：各宿主的 Skill 跳板目录与两份入口文件
HOST_ENTRIES = (".agents", ".cac", ".claude", ".codex", ".cursor", ".dsh", ".opencode", "AGENTS.md", "CLAUDE.md")


def copy_host_entries(source_root: Path, target_root: Path) -> None:
    """把一个工程的宿主入口（各宿主目录与 AGENTS.md / CLAUDE.md）原样复制到另一个工程。"""
    for name in HOST_ENTRIES:
        src = Path(source_root) / name
        if src.is_dir():
            shutil.copytree(src, Path(target_root) / name, dirs_exist_ok=True)
        elif src.is_file():
            shutil.copy2(src, Path(target_root) / name)


def git_init_excluding_framework(root: Path) -> None:
    """在临时工程里建 git 仓，并让它不看 `framework/`：那是指向 demo 的链接，git 会跟进去收录整个 Framework。"""
    subprocess.run(["git", "-C", str(root), "init", "-q"], check=True, capture_output=True)
    exclude = Path(root) / ".git" / "info" / "exclude"
    exclude.parent.mkdir(parents=True, exist_ok=True)
    exclude.write_text("/framework/\n", encoding="utf-8")


def set_binding(root: Path, binding: str, enabled: bool = True) -> None:
    """在用例里显式启停一项绑定。安装默认值不够用时才用，用过它的用例不能再当默认值的证据。"""
    harness = Path(root) / "framework" / "harness"
    proc = subprocess.run(
        ["node", "-r", str(harness / "node_modules/ts-node/register/transpile-only.js"), str(harness / "scripts/extension.ts"),
         "enable" if enabled else "disable", "--project-root", str(root), "--ability", "devops", "--binding", binding],
        cwd=harness, capture_output=True, text=True, encoding="utf-8", timeout=120,
    )
    if proc.returncode:
        raise RuntimeError(f"{binding} 启停失败：{proc.stdout}{proc.stderr}")


def _stage_packages() -> tuple[Path, Path, Path]:
    """从开发源组出两种包，再按完整包加夹具的项目知识与 demo 的宿主选择，暂存成一个消费工程的扩展目录。

    只做单测暂存：不装宿主入口，也不证明安装正确——那些归 publish_to_demo 与 S37/S42 端到端测试。
    返回 `(基础包, 完整包, 扩展根)`。
    """
    root = Path(tempfile.mkdtemp(prefix="story-dev-ext-"))
    atexit.register(shutil.rmtree, root, True)
    base_package, full_package, ext_root = root / "base-package", root / "full-package", root / "consumer" / "doc" / "extensions"
    publish_to_demo.pack_external_base(DEV_SOURCE, base_package)
    publish_to_demo.pack_full(base_package, ENTERPRISE_SOURCE, full_package)
    shutil.copytree(full_package, ext_root / "devops")
    shutil.copytree(PROJECT_KNOWLEDGE, ext_root / "devops" / "knowledge")
    shutil.copy2(REPO_ROOT / "demo" / "doc" / "extensions" / "manifest.yaml", ext_root / "manifest.yaml")
    link_harness_yaml(root / "consumer")
    return base_package, full_package, ext_root


#: 本次组出的基础包与完整包（发行形态，不含项目知识与宿主选择），以及完整包加项目资产后的临时消费工程扩展根
BASE_PACKAGE, FULL_PACKAGE, DEV_EXT_ROOT = _stage_packages()
DEV_EXT = DEV_EXT_ROOT / "devops"
#: 开发源机制包目录（`<DEV_EXT>/base`）
DEV_BASE = DEV_EXT / "base"
#: 那个临时消费工程的根：按消费相对路径（`doc/extensions/...`）起脚本、读文件时的工作目录
DEV_ROOT = DEV_EXT_ROOT.parents[1]


def placed_package() -> Path:
    """把组好的完整包直接摆进临时工程，登记按清单的默认启停写，返回工程根。

    不经宿主安装，也不证明装得上。只核插件自己的逻辑、固定宿主回件和模拟渠道的用例用它，被测 Framework 是哪一版都能跑。
    要宿主真正装载、调度或执行绑定的用例用 `installed_package`。
    """
    root = DEV_ROOT.parent / "placed"
    ext = root / "doc" / "extensions"
    if not ext.is_dir():
        shutil.copytree(FULL_PACKAGE, ext / "devops")
        bindings = yaml.safe_load((FULL_PACKAGE / "manifest.yaml").read_text(encoding="utf-8"))["bindings"]
        files = {p.relative_to(FULL_PACKAGE).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(FULL_PACKAGE.rglob("*")) if p.is_file()}
        (ext / "manifest.yaml").write_text(yaml.safe_dump({"schema_version": "2.0", "kind": "host", "plugins": {"devops": {
            "source": ".extension-install/devops", "enabled": True, "bindings": {k: b.get("enabled_by_default", True) for k, b in bindings.items()}, "files": files}}},
            allow_unicode=True, sort_keys=False), encoding="utf-8")
    return root


_INSTALLED: Path | None = None
_INSTALLED_KEY: str | None = None


def installed_package() -> Path:
    """用正式安装动作把完整包装进一个接入了被测 Framework 的临时消费工程（扩展与各宿主入口都到位），返回工程根。
    装好即止：没有项目知识，绑定启停是安装写下的默认值。基础包的安装由 `test_publish_to_demo.py` 核。

    adapt 按运行态执行：它的包是装好了的工程，从包里的脚本起跑。交回与全量时父进程已按同一合同装好一份
    （`STORY_TEST_INSTALLED_PACKAGE`），worker 只读它；要改包的用例先复制。否则每个进程建一次。
    共享安装包必须与当前被测 Framework（含 `STORY_TEST_FRAMEWORK_ROOT` 离线选择）严格同源，拒绝复用旧包或旧链接。
    """
    global _INSTALLED, _INSTALLED_KEY
    if not HOST_READS_PUBLICLY:
        raise unittest.SkipTest(AWAITING_HOST)
    key = framework_identity_key()
    shared = os.environ.get("STORY_TEST_INSTALLED_PACKAGE")
    if shared:
        shared_path = Path(shared)
        if not installed_package_matches_framework(shared_path):
            raise RuntimeError(
                f"STORY_TEST_INSTALLED_PACKAGE 与当前被测 Framework 不同源，拒绝复用旧安装包：{shared}"
            )
        _INSTALLED = shared_path
        _INSTALLED_KEY = key
        return _INSTALLED
    if _INSTALLED is not None and (_INSTALLED_KEY != key or not installed_package_matches_framework(_INSTALLED)):
        _INSTALLED = None
        _INSTALLED_KEY = None
    if _INSTALLED is None:
        root = Path(tempfile.mkdtemp(prefix="story-installed-")) / "package"
        atexit.register(shutil.rmtree, root.parent, True)
        design_fixture.link_framework(root)
        result = publish_to_demo.install_extension(FULL_PACKAGE, root)
        manifest_errors = ((result.install_receipt or {}).get("inspection") or {}).get("manifestErrors") or []
        if result.status != "installed" or manifest_errors:
            raise RuntimeError(f"开发源装不进临时工程：{result.status} {result.problems or manifest_errors or result.failed}")
        if not installed_package_matches_framework(root):
            raise RuntimeError(f"临时安装工程与当前被测 Framework 不同源：{root}")
        _INSTALLED = root
        _INSTALLED_KEY = key
    return _INSTALLED


