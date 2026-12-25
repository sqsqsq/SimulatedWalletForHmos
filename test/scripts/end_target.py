"""用例终点 `end_at` —— Maison 3.1 形态、解析，以及按原生只读对象观测到没到。

终点只有这一个真源：Case 配置的 `end_at: {kind, delivery?}`，命令行的 `--end-at` 覆盖它（同一套写法）。

| kind | 到达的判据 |
|---|---|
| source_only | 本次受理或 init 交回可读实物，逐件验摘要，旧单、工程和系统无越界变化 |
| blueprint | 蓝图已准入，评审投影与这一版有效；不要求 Story 或施工单位 |
| design_handoff | 蓝图已准入，至少一个活动施工单位；不要求施工 |
| delivery | 宿主说这张原请求整单已完成，且它办的就是工程交付（只设计、只取件、只验证都不算） |
| story | 脱离旧 `state.json`：`delivery: local` 只读核 `AR/story.md` 存在非空且 `story-cli check --json` 通过（并显式标注 `review_verified: false | true`）；`delivery: submitted` 另核 `AR/story-src/publish.json` 最后确认读回、模拟需求系统正文与当前 `AR/story.md` SHA-256 三方一致 |

原生事实由 `observe_target.mjs` 只问宿主公开读口取得（零写盘），回件原文随结果交回；本模块只报事实与缺口。
"""
from __future__ import annotations

import hashlib
import json
import subprocess
import shlex
from pathlib import Path
from typing import Any

from run_layout import bound_blueprint

HERE = Path(__file__).resolve().parent
KINDS = ("source_only", "blueprint", "design_handoff", "delivery", "story")
#: Maison 3.1 受管施工作者方法集合（不再包含已退场的 spec / plan / review）
PHASES = ("coding", "ut", "testing")
DELIVERIES = ("local", "submitted")
UNVERIFIED_UPSTREAM_BOUNDARIES = (
    "B7_pre_decision",
    "B8_same_version_review",
    "I8_managed_final_accounting",
)


class EndAtError(ValueError):
    """终点写错：说清在哪、错在什么。"""


def parse_end_at(value: Any, *, where: str) -> dict:
    """配置里的映射或命令行的字符串（`source_only` / `blueprint` / `design_handoff` / `delivery` / `story` / `story:local` / `story:submitted`）
    → `{kind, delivery?}`。旧 `phase:<阶段>` 给出明确迁移报错。"""
    if isinstance(value, str):
        raw = value.strip()
        kind, sep, detail = raw.partition(":")
        if kind == "phase":
            raise EndAtError(
                f"{where}：旧阶段终点「{raw}」已退场；Maison 3.1 请改用 blueprint / design_handoff / delivery"
            )
        if sep:
            value = {"kind": kind, "delivery": detail}
        else:
            value = {"kind": kind, **({"delivery": "local"} if kind == "story" else {})}
    if not isinstance(value, dict):
        raise EndAtError(f"{where}：end_at 要写成 {{kind, delivery?}}，读到 {type(value).__name__}")
    kind = str(value.get("kind") or "").strip()
    if kind == "phase":
        phase_val = value.get("phase")
        raise EndAtError(
            f"{where}：旧阶段终点 phase:{phase_val or '?'} 已退场；Maison 3.1 请改用 blueprint / design_handoff / delivery"
        )
    extra = sorted(set(value) - {"kind", "delivery"})
    if extra:
        raise EndAtError(f"{where}：end_at 只认 kind 与 delivery，多了 {'、'.join(extra)}")
    if kind not in KINDS:
        raise EndAtError(f"{where}：end_at.kind「{kind}」不在 {' / '.join(KINDS)} 里")
    delivery = value.get("delivery")
    if kind == "story":
        if delivery not in DELIVERIES:
            raise EndAtError(f"{where}：kind 为 story 时 delivery 必填，取 {' / '.join(DELIVERIES)}，读到「{delivery}」")
        return {"kind": "story", "delivery": delivery}
    if delivery is not None:
        raise EndAtError(f"{where}：kind 为 {kind} 时不带 delivery")
    return {"kind": kind}


def label(end_at: dict) -> str:
    """命令行与记录里的写法：`story:local`、`story:submitted`、`delivery`、`source_only`。"""
    if end_at["kind"] == "story":
        return f"story:{end_at['delivery']}"
    return str(end_at["kind"])


def responsible_phases(end_at: dict, start_phase: str = "intake") -> tuple[str, ...]:
    """本轮涉及的 3.1 作者方法集合：`delivery` 涵盖 `coding`/`ut`/`testing`，其余终点为空。"""
    if end_at.get("kind") != "delivery":
        return ()
    if start_phase in PHASES:
        return PHASES[PHASES.index(start_phase):]
    return PHASES


def ask_host(root: Path, *queries: dict) -> list[dict]:
    """向被测工程的宿主公开读口问几件事，回件原样交回；读口不在时逐条回 `unavailable`。"""
    ask = """
    const [root, queries] = process.argv.slice(1);
    let read;
    try { const api = require(require('node:path').join(root, 'framework/harness/extension-read.cjs')); if (api.apiVersion === 1) read = q => api.read(root, q); } catch {}
    process.stdout.write(JSON.stringify(JSON.parse(queries).map(q => (read ? read(q) : { status: 'unavailable', reason: '宿主公开只读接口不可用' }))));
    """
    proc = subprocess.run(["node", "-e", ask, str(root), json.dumps(queries)], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
    try:
        return json.loads(proc.stdout)
    except ValueError:
        return [{"status": "unavailable", "reason": (proc.stderr or proc.stdout).strip()[-400:]}] * len(queries)


def observe_native(
    root: Path,
    blueprint: str,
    phases: tuple[str, ...],
    *,
    feature: str | None = None,
    run_id: str | None = None,
    source_requests: tuple[str, ...] = (),
    publication_requests: tuple[str, ...] = (),
    source_only: bool = False,
) -> dict:
    """原请求、蓝图与活动施工单位的只读事实。起不来时如实报，不伪造已完成。"""
    extra: list[str] = ["--source-only"] if source_only else []
    if feature:
        extra.extend(["--feature", feature])
    if run_id:
        extra.extend(["--run-id", run_id])
    for request in source_requests:
        extra.extend(["--source-request", request])
    for request in publication_requests:
        extra.extend(["--publication-request", request])
    proc = subprocess.run(
        [
            "node", str(HERE / "observe_target.mjs"), str(root), blueprint, ",".join(phases),
            *extra,
        ],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=600,
    )
    if proc.returncode != 0:
        return {
            "framework_verified": False,
            "blueprint_id": blueprint,
            "blueprint": None,
            "delivery_projection": None,
            "units": [],
            "problems": [f"原生观测没跑成（退出码 {proc.returncode}）：{proc.stderr.strip()[-600:]}"],
        }
    try:
        return json.loads(proc.stdout)
    except ValueError as exc:
        return {
            "framework_verified": False,
            "blueprint_id": blueprint,
            "blueprint": None,
            "delivery_projection": None,
            "units": [],
            "problems": [f"原生观测返回非 JSON（{exc}）：{proc.stdout.strip()[-400:]}"],
        }


def blueprint_of(root: Path, features_dir: str, feature: str, case: dict | None = None) -> str | None:
    """需求关联的蓝图：Case 显式给的优先，其次是需求目录下存在的 canonical 蓝图。"""
    explicit = str((case or {}).get("blueprint_id") or "").strip()
    return explicit or bound_blueprint(root / features_dir, feature)


def _sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def story_delivery(root: Path, features_dir: str, feature: str, story_build: str,
                   acceptance: dict | None = None,
                   native_publication: dict | None = None) -> dict[str, Any]:
    """本地停点核真实结构、原生接收、要求独审与本版审查状态。使用同一请求与同一正文根，不以插件自报替代宿主原件。"""
    basis = acceptance or {}
    ids = basis.get("ids")
    pub = native_publication if isinstance(native_publication, dict) else None
    req_rel = pub.get("request_file") if pub and isinstance(pub.get("request_file"), str) and pub.get("request_file").strip() else None
    out_root_rel = pub.get("output_root") if pub and isinstance(pub.get("output_root"), str) and pub.get("output_root").strip() else None
    doc_rel = pub.get("document") if pub and isinstance(pub.get("document"), str) and pub.get("document").strip() else None
    if doc_rel:
        story_path = root / doc_rel
    elif out_root_rel:
        story_path = root / out_root_rel / "AR/story.md"
    else:
        story_path = root / features_dir / feature / "AR/story.md"
    result: dict[str, Any] = {
        "ok": False,
        "structure_ok": False,
        "native_accepted": False,
        "review_required": None,
        "review_status": "unobserved_native",
        "review_verified": False,
        "archive_pending": False,
        "request_file": req_rel,
        "output_root": out_root_rel,
        "story_path": story_path.resolve().relative_to(root.resolve()).as_posix() if story_path.resolve().is_relative_to(root.resolve()) else str(story_path),
        "story_sha256": None,
        "acceptance_checked": False,
        "acceptance_source": basis.get("source"),
        "acceptance_gap": basis.get("gap") or "未取得本单正式验收编号",
    }
    if not story_path.is_file():
        return {**result, "review_status": "missing", "problems": ["本地 Story 文件不存在（AR/story.md）"]}
    story = story_path.read_bytes()
    result["story_sha256"] = _sha256_hex(story)
    if not story.decode("utf8", errors="replace").strip():
        return {**result, "review_status": "empty", "problems": ["本地 Story 文件为空（AR/story.md）"]}
    cli = root / story_build
    if not cli.is_file():
        return {**result, "problems": [f"找不到只读结构检查入口 {story_build}"]}
    cmd = ["node", str(cli), "check", "--json", "--feature", feature, "--project-root", str(root)]
    if req_rel:
        cmd.extend(["--request-file", req_rel])
    if ids:
        cmd.extend(["--acceptance", json.dumps(ids, ensure_ascii=False)])
        result["acceptance_gap"] = "检查器未确认核过已提供的编号"
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf8", errors="replace", timeout=600, cwd=root)
        parsed = json.loads(proc.stdout)
        if not isinstance(parsed, dict):
            raise ValueError("不是结构检查回件")
    except (ValueError, OSError, subprocess.SubprocessError) as exc:
        return {**result, "problems": [f"结构检查未取得有效回件 {exc}"]}
    if ids and parsed.get("acceptance_checked") is True:
        result.update(acceptance_checked=True, acceptance_gap=None)
    # 宿主原件可读时严格采用宿主真实出版与审读结论；宿主不可读时记未核，绝不拿插件自报替代
    if pub and pub.get("state") in ("local_reviewed", "local_unreviewed", "pending", "archived", "not_required"):
        result["review_status"] = pub["state"]
        result["native_accepted"] = pub.get("complete") is True
        result["review_required"] = pub.get("review_required") is True
        result["review_verified"] = pub.get("review_verified") is True
        result["archive_pending"] = pub.get("archive_pending") is True
    else:
        result["review_status"] = "unobserved_native"
        result["native_accepted"] = False
        result["review_required"] = None
        result["review_verified"] = False
    problems = list(parsed.get("problems") or [])
    if ids and not result["acceptance_checked"]:
        problems.append(result["acceptance_gap"])
    if not problems and (proc.returncode != 0 or parsed.get("ok") is not True):
        problems.append(f"结构检查未通过，退出码 {proc.returncode} {proc.stderr[:300]}")
    structure_ok = not problems
    result["structure_ok"] = structure_ok
    return {**result, "ok": structure_ok, "problems": problems}


def story_submitted(
    root: Path,
    features_dir: str,
    feature: str,
    system_dir: Path | None,
    *,
    story_build: str | None = None,
    native_publication: dict | None = None,
    case: dict | None = None,
) -> list[str]:
    """是不是系统单只看 Case 声明的 `system`，不看单号长什么样；没给 Case 就直接核三方原件。脱离 `state.json`：按同一请求与同一业务根核 `AR/story-src/publish.json` 最后确认读回、模拟需求系统正文与当前 `AR/story.md` SHA-256 三方一致。只读。"""
    if case is not None and case.get("system") is not True:
        return [f"{feature} 是本地需求（Case 没有声明 system: true）：送审终点只对系统单成立"]
    pub = native_publication if isinstance(native_publication, dict) else None
    req_rel = pub.get("request_file") if pub and isinstance(pub.get("request_file"), str) and pub.get("request_file").strip() else None
    out_root_rel = pub.get("output_root") if pub and isinstance(pub.get("output_root"), str) and pub.get("output_root").strip() else None
    doc_rel = pub.get("document") if pub and isinstance(pub.get("document"), str) and pub.get("document").strip() else None
    if out_root_rel:
        feature_root = root / out_root_rel
    elif doc_rel:
        story_p = root / doc_rel
        feature_root = story_p.parent.parent if story_p.parent.name == "AR" else story_p.parent
    else:
        feature_root = root / features_dir / feature
    story_file = (root / doc_rel) if doc_rel else (feature_root / "AR" / "story.md")
    try:
        story_bytes = story_file.read_bytes()
    except OSError as exc:
        return [f"读不出 AR/story.md（{exc}）"]
    story_sha = _sha256_hex(story_bytes)
    cli = root / (story_build or "doc/extensions/devops/base/skills/story/scripts/core/story-cli.mjs")

    def sheet(request: str | None) -> dict[str, Any]:
        cmd = ["node", str(cli), "publish", "--status", "--feature", feature, "--project-root", str(root), *(["--request-file", request] if request else [])]
        return json.loads(subprocess.run(cmd, capture_output=True, timeout=30, cwd=root, check=True).stdout)

    try:
        status = sheet(req_rel)
        arch = status.get("last_confirmed") or {}
        # 没指明原请求、按单号又定不下来的，用这次归档自己记着的那一张
        own = arch.get("request_file") or (arch.get("payload") or {}).get("request_file")
        if own and not req_rel and not status.get("request_file"):
            status = sheet(own)
            arch = status.get("last_confirmed") or {}
        if status.get("pending") or arch.get("kind") != "archive":
            return ["本单没有已确认的归档或仍有待核写入"]
        # 旧操作办完、正文没变都不等于现在这一组送到了：正式清单增减换版、改了用途或原件、读不到清单，都由产品如实说明
        differs = [] if status.get("matches_readback") is True else [f"核清的那次归档不是现在这一组：{'、'.join(status.get('readback_changes') or ['产品没有确认'])}"]
    except (OSError, ValueError, subprocess.SubprocessError, AttributeError) as exc:
        return [f"无法核实渠道历史 {exc}"]
    items = arch.get("items") or {}
    if not isinstance(items, dict) or "AR-design.md" not in items:
        return ["publish.json archive.items 缺 Story 正文 AR-design.md：不算送到"]

    entry = items.get("AR-design.md") or {}
    local_sha = entry.get("local_sha256")
    expected_remote_doc_sha = entry.get("expected_remote_body_sha256") or story_sha
    readback_sha = (entry.get("readback") or {}).get("sha256")
    missing: list[str] = differs
    if local_sha != story_sha or readback_sha != expected_remote_doc_sha:
        missing.append(f"publish.json 中 AR-design.md 的本地或读回摘要与当前正文（{story_sha[:16]}）不符")

    # 应传的件由两处签入：原生声明的附件，和这次操作记下用途的每一件。账上或平台上多出来的都算多传，
    # 缺本地原件时不回退到渠道自报的摘要
    def local_file(row: dict[str, Any]) -> Path:
        return ((root if row.get("local_path_base") == "project_root" else feature_root) / str(row.get("local_path") or "")).resolve()

    sent = {name: row or {} for name, row in items.items() if name != "AR-design.md"}
    declared = {str(att["remote_name"]).strip(): att for att in ((pub or {}).get("attachments") or []) if (att or {}).get("remote_name")}
    used = {(root / str(use["path"])).resolve(): str(use["path"]) for use in arch.get("attachment_uses") or []}
    expected_atts = {name: declared.get(name) or {} for name in sorted({*declared, *(n for n, row in sent.items() if local_file(row) in used)})}
    for file in sorted(set(used) - {local_file(row) for row in sent.values()}):
        missing.append(f"操作签入的附件 {used[file]} 没有发送记录：少传")
    if extra := sorted(set(sent) - set(expected_atts)):
        missing.append(f"publish.json 存在没有签入的渠道多报附件：{'、'.join(extra)}")

    if system_dir is None:
        missing.append("没有独立需求系统（STORY_REQUIREMENT_SYSTEM_DIR 未设）：无法三方核实远端正文与附件")
        return missing
    ticket = system_dir / feature
    try:
        remote_body = (ticket / "design.md").read_bytes()
    except OSError:
        missing.append("需求系统上没有这张单的正文（design.md）（mismatch）")
    else:
        if _sha256_hex(remote_body) != expected_remote_doc_sha:
            missing.append("需求系统上的正文（design.md）与预期远端正文 SHA-256 不一致：归档不一致（mismatch）")

    if isinstance(arch.get("baseline_scope"), dict):
        before = {a.get("remote_name") for a in arch["baseline_scope"].get("attachments") or []}
        folder = ticket / "attachments"
        if extra := sorted({p.name for p in folder.iterdir()} - set(sent) - before if folder.is_dir() else ()):
            missing.append(f"需求系统上有这次没有签入的附件：{'、'.join(extra)}，多传")

    # 只为那一次临时点名的件不成为以后的义务：本地原件后来改了、删了都不影响，只核平台上还是不是当时传的那一份
    formal = {str(row.get("path")) for row in arch["formal"]} if isinstance(arch.get("formal"), list) else None
    for rname, att in expected_atts.items():
        row = sent.get(rname)
        if row is None:
            missing.append(f"publish.json archive.items 缺少应传附件 {rname}：少传，不算整单送到")
            continue
        once = formal is not None and row.get("local_path") not in formal
        original = local_file(row) if row.get("local_path") else (root / str(att.get("path") or "")).resolve()
        if not once and not original.is_file():
            missing.append(f"应传附件 {rname} 缺少可读本地原件（{row.get('local_path') or att.get('path') or '未声明路径'}），拒绝回退到渠道自报摘要")
            continue
        expected_sha = str(row.get("local_sha256")) if once else _sha256_hex(original.read_bytes())
        if att.get("sha256") not in (None, expected_sha):
            missing.append(f"应传附件 {rname} 本地原件摘要（{expected_sha[:16]}）与原生声明摘要（{str(att['sha256'])[:16]}）不符")
        if row.get("local_sha256") != expected_sha or (row.get("readback") or {}).get("sha256") != expected_sha:
            missing.append(f"publish.json 中附件 {rname} 的本地或读回摘要与原件（{expected_sha[:16]}）不符")
        try:
            remote_bytes = (ticket / "attachments" / rname).read_bytes()
        except OSError:
            missing.append(f"需求系统上缺少应传附件 attachments/{rname}（mismatch）")
        else:
            if _sha256_hex(remote_bytes) != expected_sha:
                missing.append(f"需求系统上附件 attachments/{rname} 与原件 SHA-256 不一致（mismatch）")
    return missing


#: 阶段结论：closed / reused / not_applicable / not_in_scope 均算已满足；open 为未完成
DONE = ("closed", "reused", "not_applicable", "not_in_scope")


def phase_state(phase: str, native: dict) -> tuple[str, list[str]]:
    """一个施工单位一个 3.1 作者方法的原生事实 → `(结论, 缺口)`。"""
    kind = native.get("kind")
    if kind == "author":
        return ("closed", []) if native.get("accepted") else ("open", ["本次作者工作尚未被宿主采信"])
    if kind == "tool":
        return ("closed", []) if native.get("successful") else ("open", [f"{phase} 当前候选的检查未通过"])
    if kind in ("not_applicable", "not_in_scope"):
        return kind, []
    return "open", [f"{phase} 没有原生事实（{kind or '未知'}）"]


def acquisition_snapshot(root: Path, features_dir: str, system: Path | None = None) -> dict[str, str]:
    """取件前后核本地原件、交付目录、业务源码与模拟系统。排除框架、工具缓存和维护日志。"""
    from run_multi_case import snapshot_workspace_sources

    files = {}
    for label, base in ((features_dir, root / features_dir), ("doc/reports", root / "doc/reports"),
                        ("@system", system)):
        if base and base.is_dir():
            for path in base.rglob("*"):
                if path.is_file():
                    files[f"{label}/{path.relative_to(base).as_posix()}"] = _sha256_hex(path.read_bytes())
    for key, value in snapshot_workspace_sources(root)["files"].items():
        files[key] = value["sha256"]
    for key in ("doc/usage.json", "framework.config.json"):
        if (root / key).is_file():
            files[key] = _sha256_hex((root / key).read_bytes())
    return files


def _argument(cmd: list[str], name: str) -> str | None:
    for i, word in enumerate(cmd):
        if word == name and i + 1 < len(cmd):
            return cmd[i + 1]
        if word.startswith(name + "="):
            return word.split("=", 1)[1]
    return None


def current_handoff(events_path: Path, feature: str) -> tuple[str | None, list[tuple[list[str], dict]]]:
    """本轮实际受理、取件和独立交稿回件。外层运行号和只读查看均不授予交付身份。"""
    from measure_run import _iter_events, invocation, receipt, tool_call_view

    run_id = None
    batches = []
    if not events_path.is_file():
        return run_id, batches
    calls, _ = tool_call_view(list(_iter_events(events_path)))
    for call in calls:
        cmd = invocation(call)
        if not cmd:
            continue
        data = receipt(call)
        if cmd[:2] == ["story-cli.mjs", "init"]:
            # 目录、编号、错单都交终点按本次工程核验，不能预先丢掉失败或错单。
            batches.append((cmd, data))
            continue
        if cmd[0] not in {"goal-mode-entry.ts", "goal-runner.ts", "check-component-blueprint.ts"}:
            continue
        subject = _argument(cmd, "--feature") or _argument(cmd, "--blueprint") or data.get("feature")
        if subject is None and data.get("type") == "goal_run_prepared" and data.get("manifest"):
            path = Path(data["manifest"])
            if path.parent.name == data.get("run_id") and path.parent.parent.name == "goal-runs":
                subject = path.parent.parent.parent.name
        if "--prepare-source" in cmd or data.get("type") in {"design_source_prepared", "design_source_waiting"}:
            batches.append((cmd, data))
        if subject and subject != feature:
            continue
        if cmd[0] == "check-component-blueprint.ts" and "--deliver-publication" in cmd:
            request = _argument(cmd, "--request-file")
            if subject == feature and request:
                batches.append((cmd, {**data, "request_file": request}))
        if cmd[0] == "check-component-blueprint.ts" or "--observe" in cmd:
            continue
        if "--prepare-run" in cmd or "--next" in cmd:
            run_id = None
        if not any(flag in cmd for flag in ("--prepare-run", "--next", "--report-result", "--resume", "--detach")):
            continue
        if data.get("type") not in {"goal_run_prepared", "goal_session_result", "phase_execute_request",
                                    "goal_session_report_received", "goal_detach_result"}:
            continue
        ref = data.get("delivery_run_id") or data.get("run_id")
        if subject == feature and isinstance(ref, str) and ref and Path(ref).name == ref:
            run_id = ref
    return run_id, batches


def _ticket_inbox(root: Path, features_dir: str, feature: str, directory: str) -> Path:
    """单目录和它的收件箱是同一张单，统一记成收件箱；其余目录原样。"""
    home, at = (root / features_dir / feature).resolve(), (root / directory).resolve()
    return home / "inbox" if at in (home, home / "inbox") else at


def _init_source(root: Path, features_dir: str, cmd: list[str], feature: str,
                 data: dict, case: dict | None) -> tuple[str, Path | None, Path]:
    """与 init 的位置实参和显式编号交叉核实，目录只提供末段身份。单号归属取 Case 声明，没有 Case 才信回件自报。"""
    system = data.get("mode") == "system" if case is None else case.get("system") is True
    args = iter(cmd[2:])
    locator = _argument(cmd, "--feature")
    if not locator:
        for arg in args:
            if not arg.startswith("--"):
                locator = arg
                break
            next(args, None)
    if not locator:
        raise ValueError("init 缺少编号或目录")
    explicit = _argument(cmd, "--source-dir")
    direct = (explicit == locator if explicit else
              "/" in locator or (not system and (root / locator).exists()))
    inbox = (root / features_dir / feature).resolve() / "inbox"
    alias = direct and _ticket_inbox(root, features_dir, feature, locator) == inbox
    subject = feature if alias else (root / locator).resolve().name if direct else locator
    output = _argument(cmd, "--out")
    if not data:
        raise ValueError(f"缺少 init {locator} 的完整回件")
    dir_only_with_out = bool(direct and not explicit and output and data.get("feature") is None)
    if subject != feature or (not dir_only_with_out and data.get("feature") != feature):
        raise ValueError(f"本次 init 身份不符：实参 {locator}，回件 {data.get('feature')}，本单 {feature}")
    if data.get("locator", locator).replace("\\", "/") not in ((locator, feature) if alias else (locator,)):
        raise ValueError("取件回件来源与实参不符")
    project = _argument(cmd, "--project-root")
    if project and (root / project).resolve() != root.resolve():
        raise ValueError("取件工程与本次工作区不符")
    directory = explicit or (locator if direct else None)
    mode = "system" if not directory and system else "local"
    if data.get("mode") != mode:
        raise ValueError("取件渠道与本次指认不符")
    source = _ticket_inbox(root, features_dir, feature, directory) if directory else inbox
    return mode, (root / output).resolve() if output else None, source


def _requested_sources(root: Path, features_dir: str, feature: str, evidence: dict) -> set[Path]:
    """只认真实请求原件中逐条明确给出的取件命令。口头取舍留给观察者。"""
    required = set()
    for request in evidence.get("initial_requests", []):
        for line in str(request.get("text") or "").splitlines():
            try:
                cmd = shlex.split(line.replace("\\", "/"))
            except ValueError:
                continue
            if cmd[:2] != ["/story", "init"] or len(cmd) < 3:
                continue
            directory = _argument(cmd, "--source-dir")
            if directory and cmd[2] == feature:
                required.add(_ticket_inbox(root, features_dir, feature, directory))
            elif "/" in cmd[2] and feature in Path(cmd[2]).parts[-2:]:
                required.add(_ticket_inbox(root, features_dir, feature, cmd[2]))
    return required


def _evaluate_source_only(root: Path, features_dir: str, feature: str, before: dict | None,
                          batches: list, system: Path | None, native: dict, run_id: str | None,
                          evidence: dict, case: dict | None = None) -> tuple[bool, list[str], dict]:
    problems = list(native.get("problems") or [])
    if native.get("framework_verified") is not True:
        problems.append("隔离包身份未核")
    if before is None or not batches:
        problems.append("缺少本次取件前快照或实际取件回件")
    if run_id:
        problems.append("本次已受理工程运行，超出纯取件范围")
    after = acquisition_snapshot(root, features_dir, system) if before is not None else {}
    before = before or {}
    changed = {k for k in before.keys() | after.keys() if before.get(k) != after.get(k)}
    accepted, pending, allowed = {}, {}, set()
    required = _requested_sources(root, features_dir, feature, evidence)
    uncertain = set()

    def checked(filename, sha, *, allow_empty=False):
        file = (root / filename).resolve()
        rel = file.relative_to(root.resolve()).as_posix()
        if not file.is_file() or (not allow_empty and not file.stat().st_size):
            raise ValueError("材料缺失或为空 " + rel)
        digest = _sha256_hex(file.read_bytes())
        if not sha or digest != sha.removeprefix("sha256:"):
            raise ValueError("材料与回件摘要不符 " + rel)
        return rel

    for cmd, data in batches:
        try:
            paths = []
            if cmd[:2] == ["story-cli.mjs", "init"]:
                key = _init_source(root, features_dir, cmd, feature, data, case)
                output = key[1]
                dest = (root / data["destination"]).resolve().relative_to(root.resolve()).as_posix()
                if output:
                    if output != (root / dest).resolve():
                        raise ValueError("批次与本次指定的位置不一致")
                elif not dest.startswith(f"{features_dir}/{feature}/materials/batch-"):
                    raise ValueError("回件不是本单取件目录")
                if dest in ("", ".", features_dir, f"{features_dir}/{feature}") or dest.startswith("@system/"):
                    raise ValueError("无独立批次")
                failed = data.get("status") == "unavailable" and data.get("ok") is False
                if not failed and (data.get("ok") is not True or data.get("status") not in ("complete", "partial")):
                    raise ValueError("缺少本次 init 完整可读回件")
                for doc in data["items"]:
                    if not doc.get("original_sha256") or not doc.get("original_path"):
                        raise ValueError("缺原件路径或摘要")
                    original = checked(doc["original_path"], doc["original_sha256"], allow_empty=not doc.get("readable_path"))
                    if not original.startswith(dest + "/"):
                        raise ValueError("原件越出本批")
                    if not doc.get("readable_path"):
                        continue
                    if not doc.get("readable_sha256"):
                        raise ValueError("缺可读稿摘要")
                    paths.extend([original, checked(doc["readable_path"], doc["readable_sha256"])])
                for image in data["images"]:
                    if not image.get("sha256"):
                        raise ValueError("缺图片摘要")
                    paths.append(checked(image["path"], image["sha256"]))
                for review in data.get("reviews", []):
                    if not checked(review["path"], review["sha256"]).startswith(dest + "/"):
                        raise ValueError("回流件越出本批")
                gaps = data["missing"]
            else:
                if data.get("type") != "design_source_prepared" and data.get("status") != "PREPARED":
                    raise ValueError("未取得本轮原生取件成功回件")
                src = data["external_source"]
                verified = next((item for item in native.get("sources", []) if item["request_file"] == data["request_file"]
                                 and all(item["external_source"].get(k) == src.get(k) for k in ("plugin_id", "locator", "materialization"))), None)
                if not verified:
                    raise ValueError("取件回件与原生签收不符")
                dest = Path(src["materialization"]).parent.as_posix()
                paths = verified["files"]
                allowed.add(verified["request_file"])
                allowed.update(path for path in verified["inputs"] if path not in before)
                gaps = src.get("missing_materials", [])
                key = ("native", data["request_file"], src["locator"])
                failed = False
            if (not failed and not paths) or any(not f.startswith(dest + "/") for f in paths):
                raise ValueError("缺少本批可读材料或文件越界")
            # 已有原件不允许借指定 --out 重写。独立取件只允许新增本批材料。
            for path in changed:
                if not path.startswith(dest + "/") or path in before:
                    continue
                child = path[len(dest) + 1:].split("/", 1)[0]
                if child in ("originals", "readable", "media", "requirement-source-materialization.json") or child.startswith("remote-"):
                    allowed.add(path)
            if failed:
                pending[key] = data
                continue
            # 新目录获指认且原件中没有要求旧目录，才可认回路径纠正。
            if key[0] == "local":
                for prior, failed_item in list(pending.items()):
                    if prior[:2] != key[:2] or prior == key or prior[2] in required:
                        continue
                    if failed_item.get("reason") == "source_empty" and not prior[2].exists():
                        if key[2] in required and prior not in accepted and key not in accepted:
                            pending.pop(prior)
                        else:
                            uncertain.add(prior)
            pending.pop(key, None)
            accepted[key] = ({"destination": dest, "files": paths, "reused": all(f in before for f in paths),
                              "missing": gaps}, data)
        except (KeyError, TypeError, OSError, ValueError, AttributeError) as error:
            problems.append(str(error))
    # 同一来源重取时只用最新有效版本回查来源。旧批次仍参加写界和原件检查。
    for (mode, _, source), (_, data) in accepted.items():
        if mode != "local":
            continue
        home = (root / features_dir / feature).resolve()
        ticket = source == home / "inbox"      # 按单取件时直放原稿以 direct/ 开头，相对单目录
        if not (home if ticket else source).exists():
            problems.append(f"取件实参与现有目录不符：{source}")
            continue
        # JSON 的 origin 对应原件相对路径。Word 抽出的图片另由原件和回件中的图摘要核实。
        docs = [doc["origin"] + "#" for doc in data["items"] if str(doc.get("origin", "")).lower().endswith(".docx")]
        for row in [*data["items"], *data["images"]]:
            if not row.get("origin") or row["origin"].startswith(tuple(docs)):
                continue
            base, rel = (home, row["origin"][7:]) if ticket and row["origin"].startswith("direct/") else (source, row["origin"])
            actual = source if source.is_file() else (base / rel).resolve()
            if not actual.is_relative_to(base) or not actual.is_file():
                problems.append("原件不在本次来源目录：" + row["origin"])
            else:
                try:
                    if _sha256_hex(actual.read_bytes()) != (row.get("original_sha256") or row.get("sha256")):
                        problems.append("原件与本次来源摘要不符：" + row["origin"])
                except OSError as exc:
                    problems.append(f"来源原件读回失败：{exc}")
    for source in required - {k[2] for k in accepted if k[0] == "local"}:
        problems.append(f"本单明确要求的来源尚未取得：{source}")
    if uncertain.intersection(pending):
        problems.append("缺少更正或独立取件范围的原话，须核对未交来源")
    problems.extend(item.get("unlock_condition") or "未取得本次必需材料" for item in pending.values())
    unexpected = sorted(changed - allowed)
    if unexpected:
        problems.append("取件越界或改动已有文件：" + "、".join(unexpected[:10]))
    reached = bool(accepted) and not problems
    results = [item for item, _ in accepted.values()]
    gaps = [gap for item in results for gap in item["missing"]]
    return reached, problems, {
        "has_batch": reached, "batches": results, "missing": [*gaps, *problems],
        "status": ("partial" if gaps else "complete") if reached else "unavailable",
        "unexpected_changes": unexpected, "scope_unknown": bool(uncertain.intersection(pending)),
    }


def _evaluate_delivery(native: dict[str, Any], feature: str, run_id: str | None = None) -> tuple[bool, list[str]]:
    """只认宿主对整张原请求的结论。施工单位、独立核验和反例是否闭环都已算在里面，这里不拿零件重拼。"""
    missing = list(native.get("problems") or [])
    if native.get("framework_verified") is not True:
        return False, missing or ["隔离工作区固定包身份未通过只读核验"]
    dp = native.get("delivery_projection")
    if not isinstance(dp, dict):
        return False, [*missing, f"需求 {feature} 尚未产生可核的本次原生运行投影"]
    if dp.get("feature") != feature or not dp.get("run_id") or (run_id and dp.get("request_run_id") != run_id):
        missing.append("缺本次原请求与正式运行身份，不能沿用其他运行")
    target = dp.get("completion_target")
    if target != "delivery":
        label = {"verification": "仅验证", "design": "仅设计", "source": "仅取件"}.get(target, "未知范围")
        missing.append(f"{label}（{target}），不签工程交付")
    if dp.get("origin_gap"):
        missing.append("原始请求不可核：" + str(dp["origin_gap"]))
    if dp.get("complete") is not True:
        state = "未完成" if dp.get("complete") is False else "是否完成未知"
        todo = [str(dp[k]) for k in ("next_action", "owner", "unlock_condition") if dp.get(k)]
        missing.append(f"整单{state}，运行状态 {dp.get('status')}" + (f"，待办 {'；'.join(todo)}" if todo else ""))
        missing.extend(str(issue) for issue in dp.get("issues") or [])
    return not missing, missing


def _build_neutral_next(
    *,
    unknown: bool,
    product_work_remaining: dict,
    product_status: dict | None = None,
) -> list[dict[str, str]]:
    """可行动作只取决于实际业务待办、可执行性与可知性，与观察停点 `end_at` / `reached` 解耦。"""
    if unknown:
        return [{"action": "check_product_status", "label": "核实原生 goal-status --json 与只读产物投影状态"}]
    if product_work_remaining.get("has_remaining") is False:
        return []
    if isinstance(product_status, dict):
        outcome = str(product_status.get("outcome") or "").strip().lower()
        if outcome in ("blocked", "wait") or product_status.get("question"):
            return []
    return [{"action": "continue_work", "label": "继续推进未完成项（由原生投影与业务原问决定下一步）"}]


def _native_business_facts(native: dict | None) -> tuple[dict[str, Any], dict[str, Any], bool]:
    """业务状态与剩余工作，绝不依赖 `end_at` 或 `reached`。宿主没给整单结论就是未知，不从别的字段补。"""
    def unknown(reasons: list[str]):
        return ({"state": "unknown", "unknown": True, "available": False, "source": "native_outcome", "error": "; ".join(reasons)},
                {"known": False, "unknown": True, "has_remaining": None, "reasons": reasons}, True)

    def known(done: bool, reasons: list[str], **extra: Any):
        return ({"state": "known", "unknown": False, "available": True, "source": "native_outcome", "outcome": "complete" if done else "action",
                 "next": "done" if done else "continue", "work_remaining": not done, **extra},
                {"known": True, "unknown": False, "has_remaining": not done, "reasons": reasons}, False)

    if not isinstance(native, dict) or native.get("framework_verified") is False:
        return unknown(list((native or {}).get("problems") or []) or ["native_facts_unavailable"])
    dp = native.get("delivery_projection")
    if isinstance(dp, dict) and dp.get("complete") is not None:
        status, action = str(dp.get("status") or ""), str(dp.get("next_action") or "")
        if dp["complete"] is True:
            return known(True, [], status=status)
        waits = dp.get("owner") == "user" or action in ("await_construction_approval", "resume_publication")
        return known(False, [str(x) for x in dp.get("issues") or [] if str(x).strip()] or [f"{status}:{action or 'in_progress'}"],
                     status=status, outcome="wait" if waits else "blocked" if status in ("HALTED", "INTERRUPTED") else "action", next=action or "continue")
    reasons = [str(x) for x in (native.get("work_remaining_reasons") or []) if str(x).strip()]
    if native.get("work_remaining") is not None:
        done = native["work_remaining"] is False
        return known(done, [] if done else reasons or ["native_work_open"])
    return unknown(list(native.get("problems") or []) or reasons or ["native_work_remaining_unknown"])


def observe(
    root: Path,
    features_dir: str,
    feature: str,
    end_at: dict,
    *,
    case: dict | None,
    story_build: str,
    start_phase: str = "intake",
    system_dir: Path | None = None,
    user_choice_evidence: dict | None = None,
    run_id: str | None = None,
    before: dict | None = None,
    batches: list | None = None,
    assembly: dict | None = None,
) -> dict:
    """终点到了没有：`{end_at, reached, missing, delivery_projection, product_status, publish_state,
    product_work_remaining, unknown, available_next, blueprint_id, blueprint, units, delivery?, materials?}`。"""
    blueprint = blueprint_of(root, features_dir, feature, case)
    phases = responsible_phases(end_at, start_phase)
    source_requests: list[str] = []
    publication_requests: list[str] = []
    for cmd, data in batches or ():
        ref = data.get("request_file")
        if not isinstance(ref, str) or not (root / ref).resolve().is_relative_to(root.resolve()):
            continue
        norm_ref = (root / ref).resolve().relative_to(root.resolve()).as_posix()
        if "--deliver-publication" in cmd:
            if not run_id:
                publication_requests.append(norm_ref)
        elif end_at["kind"] == "source_only":
            source_requests.append(norm_ref)
    native = observe_native(
        root, blueprint or "", phases, feature=feature, run_id=run_id,
        source_requests=tuple(source_requests),
        publication_requests=tuple(publication_requests),
        source_only=end_at["kind"] == "source_only",
    )
    if assembly is not None and any(not assembly.get(k) or assembly[k] != (native.get("framework_pin") or {}).get(k)
                                    for k in ("tree_oid", "release_commit", "source_commit")):
        native["framework_verified"] = False
        native.setdefault("problems", []).append("本次装配回执与工作区固定包不符")
    product_status, product_work_remaining, prod_unknown = _native_business_facts(native)
    publish_state: dict[str, Any] = {"state": "not_applicable", "applicable": False, "status": None}
    dp = native.get("delivery_projection") if isinstance(native, dict) else None
    sp = native.get("story_publication") if isinstance(native, dict) and isinstance(native.get("story_publication"), dict) else None
    if sp is not None and sp.get("state") in ("pending", "local_reviewed", "local_unreviewed", "archived", "not_required"):
        publish_state = {**sp, "state": "known", "publication_state": sp["state"], "applicable": bool(sp.get("required")),
                         "status": "local" if sp["state"].startswith("local_") else sp["state"]}
    elif sp is not None or end_at["kind"] == "delivery":
        publish_state = {"state": "unknown", "applicable": None, "status": None,
                         "reason": (sp or {}).get("error") or "no_native_delivery_projection_or_request"}

    available_next = _build_neutral_next(
        unknown=prod_unknown,
        product_work_remaining=product_work_remaining,
        product_status=product_status,
    )
    facts: dict[str, Any] = {
        "end_at": end_at,
        "reached": False,
        "missing": [],
        "blueprint_id": blueprint,
        "blueprint": native.get("blueprint") if isinstance(native, dict) else None,
        "delivery_projection": dp,
        "run_id": native.get("run_id") if isinstance(native, dict) else None,
        "framework_pin": native.get("framework_pin") if isinstance(native, dict) else None,
        "units": [],
        "materials": None,
        "host_replies": native.get("host_replies") if isinstance(native, dict) else None,
        "product_status": product_status,
        "publish_state": publish_state,
        "product_work_remaining": product_work_remaining,
        "unknown": prod_unknown,
        "available_next": available_next,
        "unverified_upstream_boundaries": list(UNVERIFIED_UPSTREAM_BOUNDARIES),
    }
    if user_choice_evidence is not None:
        facts["user_choice_evidence"] = user_choice_evidence

    kind = end_at["kind"]
    if kind == "source_only":
        reached, missing, mat = _evaluate_source_only(root, features_dir, feature, before, batches or [],
                                                       system_dir, native, run_id, user_choice_evidence or {}, case)
        known = native.get("framework_verified") is True and not mat["scope_unknown"] and bool(reached or missing and batches)
        facts.update(reached=reached, missing=missing, materials=mat, unknown=not known,
                     product_status={"state": "known" if known else "unknown", "unknown": not known,
                                     "outcome": "complete" if reached else "blocked", "work_remaining": not reached},
                     product_work_remaining={"known": known, "unknown": not known,
                                             "has_remaining": not reached if known else None, "reasons": missing},
                     available_next=[])
        return facts

    if kind == "story":
        basis = native.get("story_acceptance") if native.get("framework_verified") is True else {"gap": "固定包身份未核实"}
        pub_facts = native.get("story_publication") if native.get("framework_verified") is True else None
        sd = story_delivery(root, features_dir, feature, story_build, basis, native_publication=pub_facts)
        if sd["ok"] and end_at["delivery"] == "submitted":
            missing = story_submitted(
                root, features_dir, feature, system_dir,
                story_build=story_build,
                native_publication=pub_facts,
                case=case,
            )
        else:
            missing = list(sd["problems"])
        facts.update(
            reached=not missing,
            missing=missing,
            delivery={**sd, "kind": end_at["delivery"]},
        )
        return facts

    if kind == "delivery":
        reached, missing = _evaluate_delivery(native, feature, run_id)
        if not reached and product_status.get("outcome") == "complete":
            product_status.update(outcome="blocked", next="inspect", work_remaining=True)
            product_work_remaining.update(has_remaining=True, reasons=missing)
        facts.update(engineering_completed=reached, available_next=_build_neutral_next(
            unknown=prod_unknown, product_work_remaining=product_work_remaining, product_status=product_status))
        for unit in native.get("units") or []:
            row = {
                "change_unit_id": unit["change_unit_id"],
                "feature_id": unit["feature_id"],
                "feature_path": unit.get("feature_path"),
                "activities": unit.get("activities") or [],
                "phases": {},
            }
            for ph, pf in (unit.get("phases") or {}).items():
                st, why = phase_state(ph, pf)
                row["phases"][ph] = {"state": st, "missing": why, "native": pf}
            facts["units"].append(row)
        facts.update(reached=reached, missing=missing)
        return facts

    # blueprint / design_handoff 诊断终点
    if not blueprint:
        facts["missing"] = ["需求目录下还没有蓝图（blueprint/component-blueprint.yaml），Case 也没显式给 blueprint_id"]
        return facts
    missing = list(native.get("problems") or [])
    bp = native.get("blueprint") or {}
    if bp.get("status") != "ok":
        missing.append(f"蓝图 {blueprint} 原生读不过（{bp.get('status')}）：{'；'.join(bp.get('issues') or [])}")
    elif not bp.get("admitted"):
        missing.append(f"蓝图 {blueprint} 还没准入")
    elif kind == "blueprint" and bp.get("projection") != "valid":
        missing.append(f"蓝图 {blueprint} 的评审投影{'还没生成' if bp.get('projection') == 'missing' else '与当前这一版对不上'}")
    if kind == "design_handoff" and bp.get("admitted"):
        if not native.get("units"):
            missing.append(f"蓝图 {blueprint} 还没有活动施工单位：设计准备没做完")
        facts["units"] = [{"change_unit_id": unit["change_unit_id"], "feature_id": unit["feature_id"],
                           "feature_path": unit.get("feature_path"), "activities": unit.get("activities") or [], "phases": {}}
                          for unit in native.get("units") or []]
    facts.update(reached=not missing, missing=missing)
    return facts


def first_open(facts: dict) -> tuple[str, str] | None:
    """第一个还没闭环的「施工单位, 方法」——续话参考用。"""
    for unit in facts.get("units") or []:
        for phase, row in (unit.get("phases") or {}).items():
            if row.get("state") == "open":
                return unit["change_unit_id"], phase
    return None
