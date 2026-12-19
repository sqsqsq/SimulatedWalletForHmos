"""用例终点 `end_at` —— Maison 3.1 形态、解析，以及按原生只读对象观测到没到。

终点只有这一个真源：Case 配置的 `end_at: {kind, delivery?}`，命令行的 `--end-at` 覆盖它（同一套写法）。

| kind | 到达的判据 |
|---|---|
| source_only | 本次受理或 init 交回可读实物，逐件验摘要，旧单、工程和系统无越界变化 |
| blueprint | 蓝图已准入，评审投影与这一版有效；不要求 Story 或施工单位 |
| design_handoff | 蓝图已准入，至少一个活动施工单位，且每个都被原生判为可施工；不要求施工 |
| delivery | 仅认同次原请求的 Maison 3.1 正式工程交付：初始设计投影 `complete=true`、`status=COMPLETED`、`next_action=delivery_completed`（排除只设计、只验、受阻和旧候选），对应工作单元和组合结论均有实际验收原件且无 counterexample / missing_evidence / 阻断质量缺陷；无蓝图/无拆分时按真实适用范围核（不签 B7、B8 或受管 I8） |
| story | 脱离旧 `state.json`：`delivery: local` 只读核 `AR/story.md` 存在非空且 `story-cli check --json` 通过（并显式标注 `review_verified: false | true`）；`delivery: submitted` 另核 `AR/story-src/publish.json` 最后确认读回、模拟需求系统正文与当前 `AR/story.md` SHA-256 三方一致 |

原生事实由 `observe_target.mjs` 只读取得（零写盘）；本模块只报事实与缺口。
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


def observe_native(
    root: Path,
    blueprint: str,
    phases: tuple[str, ...],
    settle: bool = False,
    *,
    feature: str | None = None,
    run_id: str | None = None,
    source_requests: tuple[str, ...] = (),
    story_initiated: bool = False,
    expected_results: list[str] | tuple[str, ...] | None = None,
) -> dict:
    """蓝图、原生 goal-status 投影与活动施工单位的只读事实。起不来时如实报，不伪造已完成。"""
    extra: list[str] = []
    if feature:
        extra.extend(["--feature", feature])
    if run_id:
        extra.extend(["--run-id", run_id])
    for request in source_requests:
        extra.extend(["--source-request", request])
    if story_initiated:
        extra.append("--story-initiated")
    if expected_results:
        extra.extend(["--expected-results", ",".join(str(x) for x in expected_results if str(x).strip())])
    proc = subprocess.run(
        [
            "node", str(HERE / "observe_target.mjs"), str(root), blueprint, ",".join(phases),
            *(["--settle"] if settle else []),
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


def _lf_sha256_hex(data: bytes) -> str:
    return hashlib.sha256(
        data.decode("utf-8", errors="replace").lstrip("\ufeff").replace("\r\n", "\n").encode("utf-8")
    ).hexdigest()


def system_requirement(feature: str) -> bool:
    """只有 AR 开头的需求挂在需求系统上。"""
    return str(feature).startswith("AR")


def story_delivery(root: Path, features_dir: str, feature: str, story_build: str) -> dict[str, Any]:
    """脱离旧 `state.json`：只读核 `AR/story.md` 存在非空及 SHA-256，并调用只读 `story-cli check --json`。

    返回 `{ok, review_status, review_verified, story_sha256, problems}`。
    """
    story_path = root / features_dir / feature / "AR" / "story.md"
    if not story_path.is_file():
        return {
            "ok": False,
            "review_status": "missing",
            "review_verified": False,
            "story_sha256": None,
            "problems": ["本地 Story 文件不存在（AR/story.md）"],
        }
    story_bytes = story_path.read_bytes()
    if not story_bytes.decode("utf-8", errors="replace").strip():
        return {
            "ok": False,
            "review_status": "empty",
            "review_verified": False,
            "story_sha256": _sha256_hex(story_bytes),
            "problems": ["本地 Story 文件为空（AR/story.md）"],
        }
    story_sha = _sha256_hex(story_bytes)
    cli_path = root / story_build
    if not cli_path.is_file():
        return {
            "ok": False,
            "review_status": "unverified_local_draft",
            "review_verified": False,
            "story_sha256": story_sha,
            "problems": [f"找不到只读结构检查入口：{story_build}"],
        }
    proc = subprocess.run(
        ["node", str(cli_path), "check", "--json", "--feature", feature, "--project-root", str(root)],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=600, cwd=str(root),
    )
    rows = [line for line in (proc.stdout or "").splitlines() if line.strip().startswith("{")]
    parsed = None
    if rows:
        try:
            parsed = json.loads(rows[-1])
        except ValueError:
            parsed = None
    review_verified = bool(isinstance(parsed, dict) and parsed.get("review_verified") is True)
    review_status = (
        str(parsed.get("review_status"))
        if isinstance(parsed, dict) and parsed.get("review_status")
        else ("verified" if review_verified else "unverified_local_draft")
    )
    if proc.returncode == 0 and isinstance(parsed, dict) and parsed.get("ok") is True:
        return {
            "ok": True,
            "review_status": review_status,
            "review_verified": review_verified,
            "story_sha256": story_sha,
            "problems": [],
        }
    if isinstance(parsed, dict) and parsed.get("problems"):
        return {
            "ok": False,
            "review_status": review_status,
            "review_verified": review_verified,
            "story_sha256": story_sha,
            "problems": list(parsed["problems"])[:8],
        }
    said = [line.strip() for line in (proc.stdout + proc.stderr).splitlines() if line.strip()]
    return {
        "ok": False,
        "review_status": review_status,
        "review_verified": review_verified,
        "story_sha256": story_sha,
        "problems": said[:8] or [f"story-cli check 没通过或缺少合法 JSON 回执（退出码 {proc.returncode}）"],
    }


def _unpack_story_delivery(result: Any) -> dict[str, Any]:
    """兼容旧单测对 `story_delivery` 打桩返回 `(bool, list[str])` 与现行 dict 返回。"""
    if isinstance(result, dict):
        return {
            "ok": bool(result.get("ok")),
            "review_status": str(result.get("review_status") or "unverified_local_draft"),
            "review_verified": bool(result.get("review_verified")),
            "story_sha256": result.get("story_sha256"),
            "problems": list(result.get("problems") or []),
        }
    ok, probs = result
    return {
        "ok": bool(ok),
        "review_status": "unverified_local_draft",
        "review_verified": False,
        "story_sha256": None,
        "problems": list(probs or []),
    }


def story_product_status(root: Path, features_dir: str, feature: str, story_build: str | None) -> dict[str, Any]:
    """只读读取产品 `story-cli status --json`：不可得或损坏时显式标 unknown，不从旧字段补造状态。"""
    sb = str(story_build or "").strip()
    cli = (root / sb) if sb else None
    if cli is None or not cli.is_file():
        return {"state": "unknown", "unknown": True, "available": False, "error": "story_cli_not_found"}
    try:
        proc = subprocess.run(
            ["node", str(cli), "status", "--feature", feature, "--project-root", str(root), "--json"],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30, cwd=str(root),
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return {"state": "unknown", "unknown": True, "available": True, "error": f"status_exec_error:{exc}"}
    rows = [line.strip() for line in (proc.stdout or "").splitlines() if line.strip().startswith("{")]
    if proc.returncode != 0 or not rows:
        said = (rows[-1] if rows else (proc.stderr or proc.stdout or f"exit_{proc.returncode}")[-400:])
        return {"state": "unknown", "unknown": True, "available": True, "returncode": proc.returncode,
                "error": said or "malformed_status_output"}
    try:
        data = json.loads(rows[-1])
    except ValueError as exc:
        return {"state": "unknown", "unknown": True, "available": True, "error": f"malformed_json:{exc}"}
    if not isinstance(data, dict) or data.get("ok") is False:
        return {"state": "unknown", "unknown": True, "available": True,
                "error": str((data or {}).get("error") or "status_not_ok")}
    pending = data.get("pending_question") if isinstance(data.get("pending_question"), dict) else {}
    wr = data.get("work_remaining")
    ps = data.get("publish_state") if isinstance(data.get("publish_state"), dict) else None
    return {
        "state": "known",
        "unknown": False,
        "available": True,
        "stage": data.get("stage"),
        "outcome": data.get("outcome"),
        "kind": data.get("kind") or pending.get("kind"),
        "next": data.get("next"),
        "reason": data.get("reason"),
        "question": data.get("question") or pending.get("id"),
        "basis": data.get("basis") or pending.get("basis"),
        "publish_state": ps,
        "work_remaining": wr,
    }


def _publish_state_claims_submitted(ps: dict[str, Any]) -> tuple[bool, str | None]:
    ps_status = str(ps.get("status") or "").strip().lower()
    restored_flag = bool(ps.get("restored")) or ps_status == "restored"
    if restored_flag:
        return False, "产品 publish_state 显示本次归档已恢复（restored），不算当前已送审"
    if ps_status in ("submitted", "published", "archived") or ps.get("submitted") is True or ps.get("archived") is True or ps.get("published") is True:
        return True, None
    if ps_status:
        return False, f"产品 publish_state 显示当前未送审（status={ps_status}）"
    if ps.get("submitted") is False or ps.get("archived") is False or ps.get("published") is False:
        return False, "产品 publish_state 显示当前未送审"
    return False, "缺少有效的 publish_state 状态声明：当前版本送审/归档状态未核实"


def story_submitted(
    root: Path,
    features_dir: str,
    feature: str,
    system_dir: Path | None,
    *,
    product_status: dict[str, Any] | None = None,
    story_build: str | None = None,
) -> list[str]:
    """脱离 `state.json`：核 `AR/story-src/publish.json` 最后确认读回、模拟需求系统正文与当前 `AR/story.md` SHA-256 三方一致。只读。"""
    if not system_requirement(feature):
        return [f"{feature} 是本地需求（只有 AR 开头的需求挂在需求系统上）：送审终点只对系统单成立"]
    feature_root = root / features_dir / feature
    ar = feature_root / "AR"
    try:
        story_bytes = (ar / "story.md").read_bytes()
    except OSError as exc:
        return [f"读不出 AR/story.md（{exc}）"]
    story_sha = _sha256_hex(story_bytes)
    story_lf_sha = _lf_sha256_hex(story_bytes)
    valid_shas = {story_sha, story_lf_sha}

    if product_status is not None:
        if not isinstance(product_status, dict) or product_status.get("state") != "known" or bool(product_status.get("unknown")):
            err = (product_status.get("error") if isinstance(product_status, dict) else None) or "story_cli_status_unknown"
            return [f"story-cli status 返回未知（{err}），无法核实当前版本送审/归档状态"]
        ps = product_status.get("publish_state") if isinstance(product_status.get("publish_state"), dict) else None
        if ps is not None:
            claims_submitted, ps_reason = _publish_state_claims_submitted(ps)
            if not claims_submitted:
                if system_dir is not None:
                    remote_design = system_dir / feature / "design.md"
                    try:
                        if remote_design.is_file() and remote_design.read_bytes() == story_bytes:
                            return [f"{ps_reason}，但远端需求系统已存在匹配正文（mismatch）"]
                    except OSError:
                        pass
                return [ps_reason or "产品 publish_state 未确认已送审"]

    try:
        pub = json.loads((ar / "story-src" / "publish.json").read_text(encoding="utf-8").lstrip("\ufeff"))
    except (OSError, ValueError) as exc:
        return [f"缺少或读不出发布回执 AR/story-src/publish.json（{exc}）"]
    if not isinstance(pub, dict) or pub.get("schema") != 1 or not isinstance(pub.get("archive"), dict):
        return ["AR/story-src/publish.json 格式损坏或缺少 archive 对象"]
    arch = pub["archive"]
    if not arch.get("completed_at"):
        return ["publish.json archive.completed_at 为空：远端未全部读回确认"]
    rest = pub.get("restore")
    if isinstance(rest, dict) and rest.get("completed_at") and rest.get("archive_id") == arch.get("id"):
        return ["本次归档已执行远端恢复（publish.json restore.completed_at），当前未处于已归档态"]
    items = arch.get("items") or {}
    if not isinstance(items, dict) or "AR-design.md" not in items:
        return ["publish.json archive.items 缺 Story 正文 AR-design.md：不算送到"]

    entry = items.get("AR-design.md") or {}
    local_sha = entry.get("local_sha256")
    readback_sha = (entry.get("readback") or {}).get("sha256")
    missing: list[str] = []
    if local_sha not in valid_shas or readback_sha not in valid_shas:
        missing.append(f"publish.json 中 AR-design.md 的本地或读回摘要与当前 AR/story.md（{story_sha[:16]}）不符")

    design = "design-review.md" in items
    if design:
        proj_path = feature_root / "blueprint" / "component-blueprint.review.md"
        try:
            proj_bytes = proj_path.read_bytes()
        except OSError as exc:
            missing.append(f"发布记录包含设计参考附件，但读不出 blueprint/component-blueprint.review.md（{exc}）")
            proj_bytes = None
        if proj_bytes is not None:
            proj_sha = _sha256_hex(proj_bytes)
            d_entry = items.get("design-review.md") or {}
            if d_entry.get("local_sha256") != proj_sha or (d_entry.get("readback") or {}).get("sha256") != proj_sha:
                missing.append(f"publish.json 中 design-review.md 的本地或读回摘要与当前投影（{proj_sha[:16]}）不符")

    if system_dir is None:
        missing.append("没有独立需求系统（STORY_REQUIREMENT_SYSTEM_DIR 未设）：无法三方核实远端正文")
        return missing
    ticket = system_dir / feature
    try:
        remote_body = (ticket / "design.md").read_bytes()
    except OSError:
        missing.append("需求系统上没有这张单的正文（design.md）（mismatch）")
    else:
        if _sha256_hex(remote_body) not in valid_shas:
            missing.append("需求系统上的正文（design.md）与当前 AR/story.md SHA-256 不一致：归档不一致（mismatch）")
    return missing


#: 阶段结论：closed / reused / not_applicable / not_in_scope 均算已满足；open 为未完成
DONE = ("closed", "reused", "not_applicable", "not_in_scope")


def phase_state(phase: str, native: dict) -> tuple[str, list[str]]:
    """一个施工单位一个 3.1 作者方法的原生事实 → `(结论, 缺口)`。"""
    kind = native.get("kind")
    if kind == "author":
        return ("closed", []) if native.get("accepted") else ("open", ["本次作者工作尚未通过工作单元验收"])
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
    """同一 Case 本轮的实际受理与取件回件。外层运行号和只读查看均不授予交付身份。"""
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


def _init_source(root: Path, features_dir: str, cmd: list[str], feature: str,
                 data: dict) -> tuple[str, Path | None, Path]:
    """与 init 的位置实参和显式编号交叉核实，目录只提供末段身份。"""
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
              "/" in locator or (not locator.startswith("AR") and (root / locator).exists()))
    subject = (root / locator).resolve().name if direct else locator
    if not data:
        raise ValueError(f"缺少 init {locator} 的完整回件")
    if subject != feature or data.get("feature") != feature:
        raise ValueError(f"本次 init 身份不符：实参 {locator}，回件 {data.get('feature')}，本单 {feature}")
    if data.get("locator", locator).replace("\\", "/") != locator:
        raise ValueError("取件回件来源与实参不符")
    project = _argument(cmd, "--project-root")
    if project and (root / project).resolve() != root.resolve():
        raise ValueError("取件工程与本次工作区不符")
    directory = explicit or (locator if direct else None)
    mode = "system" if not directory and feature.startswith("AR") else "local"
    if data.get("mode") != mode:
        raise ValueError("取件渠道与本次指认不符")
    source = (root / directory if directory else root / features_dir / feature / "inbox").resolve()
    output = _argument(cmd, "--out")
    return mode, (root / output).resolve() if output else None, source


def _requested_sources(root: Path, feature: str, evidence: dict) -> set[Path]:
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
                required.add((root / directory).resolve())
            elif "/" in cmd[2] and Path(cmd[2]).name == feature:
                required.add((root / cmd[2]).resolve())
    return required


def _evaluate_source_only(root: Path, features_dir: str, feature: str, before: dict | None,
                          batches: list, system: Path | None, native: dict, run_id: str | None,
                          evidence: dict) -> tuple[bool, list[str], dict]:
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
    required = _requested_sources(root, feature, evidence)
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
                key = _init_source(root, features_dir, cmd, feature, data)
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
                verified = next((item for item in native.get("sources", [])
                                 if item["request_file"] == data["request_file"] and item["external_source"] == src), None)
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
        if not source.exists():
            problems.append(f"取件实参与现有目录不符：{source}")
            continue
        # JSON 的 origin 对应原件相对路径。Word 抽出的图片另由原件和回件中的图摘要核实。
        docs = [doc["origin"] + "#" for doc in data["items"] if str(doc.get("origin", "")).lower().endswith(".docx")]
        for row in [*data["items"], *data["images"]]:
            if not row.get("origin") or row["origin"].startswith(tuple(docs)):
                continue
            actual = source if source.is_file() else (source / row["origin"]).resolve()
            if not actual.is_relative_to(source) or not actual.is_file():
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


def _check_work_unit_results(label_prefix: str, disp: dict[str, Any] | None, run_id: str | None, *,
                             parent: bool = False, direct: bool = False) -> list[str]:
    """核查工作单元或整单 current_disposition 的实际验收原件与独核结果。"""
    if not isinstance(disp, dict):
        return [f"{label_prefix}缺少原生 current_disposition 核验原件"]
    issues: list[str] = []
    if disp.get("completionEligible") is not True:
        reasons = [str(r) for r in (disp.get("reasons") or []) if str(r).strip()]
        issues.append(f"{label_prefix}未通过原生完成准入（completionEligible=false）：{'；'.join(reasons) or '无细项'}")
    results = disp.get("workUnitResults")
    if not run_id or disp.get("run_id") != run_id:
        issues.append(label_prefix + " 缺少原单关联的当前工作单元")
    if not parent and (not disp.get("candidateSha256") or disp.get("verificationComplete") is not True):
        issues.append(label_prefix + " 缺当前候选或适用验收结论")
    if not isinstance(results, list):
        issues.append(label_prefix + " 缺少 workUnitResults 验收原件")
    else:
        if not results and not direct:
            issues.append(f"{label_prefix}的 workUnitResults 为空：缺少独立验收原件")
        for idx, item in enumerate(results, start=1):
            st = str((item or {}).get("status") or "unknown")
            num = (item or {}).get("expectation_number", idx)
            if st == "counterexample":
                actual = str((item or {}).get("actual") or "").strip()
                issues.append(f"{label_prefix} work-unit-verifier 存在反例（#{num} counterexample）：{actual or '未闭环'}")
            elif st == "missing_evidence":
                actual = str((item or {}).get("actual") or "").strip()
                issues.append(f"{label_prefix}缺少独立验收证据（#{num} missing_evidence）：{actual or '未取证'}")
            elif st == "satisfied" and (not item.get("actual") or not item.get("evidence")):
                issues.append(f"{label_prefix}验收项 #{num} 没有实际结果或证据")
            elif st != "satisfied":
                issues.append(f"{label_prefix}验收项 #{num} 状态为 {st}（未达到 satisfied）")
    defects = disp.get("qualityDefects")
    if isinstance(defects, list) and defects:
        open_defects = [d for d in defects if not (isinstance(d, dict) and d.get("held") is True)]
        if open_defects:
            locs = [str(d.get("location") or d.get("counterexample") or "defect") for d in open_defects[:3] if isinstance(d, dict)]
            issues.append(f"{label_prefix}存在未关闭的独立质量缺陷（{len(open_defects)} 项）：{'；'.join(locs)}")
    return issues


def _evaluate_delivery(native: dict[str, Any], feature: str, run_id: str | None = None) -> tuple[bool, list[str]]:
    """原单投影已经合入适用的组装结论。无组合承诺时父单没有独立的候选摘要。"""
    missing = list(native.get("problems") or [])
    if native.get("framework_verified") is not True:
        return False, missing or ["隔离工作区固定包身份未通过只读核验"]
    dp = native.get("delivery_projection")
    if not isinstance(dp, dict):
        return False, [*missing, f"需求 {feature} 尚未产生可核的本次原生运行投影"]
    current = dp.get("run_id")
    if (not run_id or dp.get("request_run_id") != run_id or not current
            or current != native.get("run_id") or dp.get("feature") != feature):
        missing.append("缺本次原请求与正式运行身份，不能沿用其他运行")
    end = dp.get("run_end") or {}
    target = dp.get("completion_target") or end.get("completion_target")
    if end.get("completion_target") in ("design", "verification", "source_only"):
        target = end["completion_target"]
    if target not in (None, "feature", "request", "direct"):
        label = {"verification": "仅验证", "design": "仅设计", "source_only": "仅取件"}.get(target, "其他")
        missing.append(f"{label} completion_target={target}，不签工程交付")
    if dp.get("origin_gap"):
        missing.append("原始请求不可核：" + str(dp["origin_gap"]))
    if end.get("run_id") != current or end.get("status") != "COMPLETED":
        missing.append("本单缺少有效的工程 run_end")
    if dp.get("status") != "COMPLETED" or dp.get("complete") is not True or dp.get("current"):
        missing.append(f"原生交付状态为 {dp.get('status')}，未完成或仍在执行")
    if dp.get("kind") == "initial_design_delivery":
        if dp.get("next_action") != "delivery_completed":
            missing.append(f"原单仍待后续动作 {dp.get('next_action')}")
    elif dp.get("kind") != "goal_run":
        missing.append("缺少原生交付类别")
    missing.extend(str(issue) for issue in dp.get("issues") or [])
    units = native.get("units") or []
    owned = dp.get("owned_runs") or {}
    bp = native.get("blueprint") or {}
    if bp.get("status") not in (None, "missing") and not bp.get("admitted"):
        missing.append("蓝图尚未准入")
    if owned and not units:
        missing.append("已绑定施工单元但缺少当前设计与验收原件")
    missing.extend(_check_work_unit_results("原单", dp.get("current_disposition"), current,
                                            parent=bool(units), direct=dp.get("direct") is True))
    for unit in units:
        label = "施工单位 " + str(unit.get("change_unit_id"))
        if (unit.get("design") or {}).get("verdict") != "constructable":
            missing.append(label + " 设计未准入")
        missing.extend(_check_work_unit_results(label, unit.get("work_unit_evidence"), owned.get(unit["feature_id"])))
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
    """从原生 3.1 观测投影提取业务状态与剩余工作，绝不依赖 `end_at` 或 `reached`。"""
    if not isinstance(native, dict) or native.get("framework_verified") is False:
        err = "; ".join(native.get("problems") or []) if isinstance(native, dict) else "native_facts_unavailable"
        return (
            {"state": "unknown", "unknown": True, "available": False, "source": "native_outcome", "error": err or "native_facts_unavailable"},
            {"known": False, "unknown": True, "has_remaining": None, "reasons": [err or "native_facts_unavailable"]},
            True,
        )
    dp = native.get("delivery_projection")
    if isinstance(dp, dict):
        status = str(dp.get("status") or "")
        next_action = str(dp.get("next_action") or "")
        complete = bool(dp.get("complete")) and status == "COMPLETED"
        if dp.get("kind") == "initial_design_delivery":
            complete = complete and next_action == "delivery_completed"
        if complete:
            return (
                {"state": "known", "unknown": False, "available": True, "source": "native_goal_status",
                 "status": status, "stage": dp.get("stage"), "outcome": "complete", "next": "done", "work_remaining": False},
                {"known": True, "unknown": False, "has_remaining": False, "reasons": []},
                False,
            )
        outcome = "blocked" if status in ("HALTED", "INTERRUPTED") else ("wait" if next_action in ("resume_publication",) else "action")
        reasons = [str(x) for x in (dp.get("issues") or []) if str(x).strip()] or [f"{status}:{next_action or 'in_progress'}"]
        return (
            {"state": "known", "unknown": False, "available": True, "source": "native_goal_status",
             "status": status, "stage": dp.get("stage"), "outcome": outcome, "next": next_action or "continue", "work_remaining": True},
            {"known": True, "unknown": False, "has_remaining": True, "reasons": reasons},
            False,
        )
    wr = native.get("work_remaining")
    wr_reasons = [str(x) for x in (native.get("work_remaining_reasons") or []) if str(x).strip()]
    if wr is False:
        return (
            {"state": "known", "unknown": False, "available": True, "source": "native_outcome",
             "outcome": "complete", "next": "done", "work_remaining": False},
            {"known": True, "unknown": False, "has_remaining": False, "reasons": []},
            False,
        )
    if wr is True:
        return (
            {"state": "known", "unknown": False, "available": True, "source": "native_outcome",
             "outcome": "action", "next": "continue", "work_remaining": True},
            {"known": True, "unknown": False, "has_remaining": True, "reasons": wr_reasons or ["native_work_open"]},
            False,
        )
    errs = list(native.get("problems") or []) or wr_reasons or ["native_work_remaining_unknown"]
    return (
        {"state": "unknown", "unknown": True, "available": False, "source": "native_outcome", "error": "; ".join(errs)},
        {"known": False, "unknown": True, "has_remaining": None, "reasons": errs},
        True,
    )


def observe(
    root: Path,
    features_dir: str,
    feature: str,
    end_at: dict,
    *,
    case: dict | None,
    story_build: str,
    start_phase: str = "intake",
    settle: bool = True,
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
    requests = tuple(data["request_file"] for _, data in batches or [] if isinstance(data.get("request_file"), str)
                     and (root / data["request_file"]).resolve().is_relative_to(root.resolve()))
    native = observe_native(
        root, blueprint or "", phases, settle=settle, feature=feature, run_id=run_id,
        source_requests=requests if end_at["kind"] == "source_only" else (),
    )
    if assembly is not None and any(not assembly.get(k) or assembly[k] != (native.get("framework_pin") or {}).get(k)
                                    for k in ("tree_oid", "release_commit", "source_commit")):
        native["framework_verified"] = False
        native.setdefault("problems", []).append("本次装配回执与工作区固定包不符")
    product_status, product_work_remaining, prod_unknown = _native_business_facts(native)
    publish_state: dict[str, Any] = {"state": "not_applicable", "applicable": False, "status": None}
    dp = native.get("delivery_projection") if isinstance(native, dict) else None
    if isinstance(dp, dict) and isinstance(dp.get("publication"), dict):
        publish_state = {"state": "known", "applicable": True, **dp["publication"]}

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
        "materials": native.get("materials") if isinstance(native, dict) else None,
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
                                                       system_dir, native, run_id, user_choice_evidence or {})
        known = native.get("framework_verified") is True and not mat["scope_unknown"] and bool(reached or missing and batches)
        facts.update(reached=reached, missing=missing, materials=mat, unknown=not known,
                     product_status={"state": "known" if known else "unknown", "unknown": not known,
                                     "outcome": "complete" if reached else "blocked", "work_remaining": not reached},
                     product_work_remaining={"known": known, "unknown": not known,
                                             "has_remaining": not reached if known else None, "reasons": missing},
                     available_next=[])
        return facts

    if kind == "story":
        sd = _unpack_story_delivery(story_delivery(root, features_dir, feature, story_build))
        if sd["ok"] and end_at["delivery"] == "submitted":
            missing = story_submitted(
                root, features_dir, feature, system_dir,
                product_status=None, story_build=story_build,
            )
        else:
            missing = list(sd["problems"])
        facts.update(
            reached=not missing,
            missing=missing,
            delivery={
                "ok": sd["ok"],
                "kind": end_at["delivery"],
                "review_status": sd["review_status"],
                "review_verified": sd["review_verified"],
                "story_sha256": sd["story_sha256"],
            },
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
            scope = unit.get("scope") or {}
            row = {
                "change_unit_id": unit["change_unit_id"],
                "feature_id": unit["feature_id"],
                "feature_path": unit.get("feature_path"),
                "design": (unit.get("design") or {}).get("verdict"),
                "work_unit_evidence": unit.get("work_unit_evidence"),
                "scope": scope,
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
        for unit in native.get("units") or []:
            verdict = (unit.get("design") or {}).get("verdict")
            row = {
                "change_unit_id": unit["change_unit_id"],
                "feature_id": unit["feature_id"],
                "feature_path": unit.get("feature_path"),
                "design": verdict,
                "scope": unit.get("scope"),
                "phases": {},
            }
            if verdict != "constructable":
                missing.append(
                    f"施工单位 {unit['change_unit_id']} 设计判定为 {verdict}"
                    f"（{'、'.join((unit.get('design') or {}).get('issues') or []) or '无细项'}）"
                )
            facts["units"].append(row)
    facts.update(reached=not missing, missing=missing)
    return facts


def first_open(facts: dict) -> tuple[str, str] | None:
    """第一个还没闭环的「施工单位, 方法」——续话参考用。"""
    for unit in facts.get("units") or []:
        for phase, row in (unit.get("phases") or {}).items():
            if row.get("state") == "open":
                return unit["change_unit_id"], phase
    return None
