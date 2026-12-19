"""用例终点 `end_at` —— Maison 3.1 形态、解析，以及按原生只读对象观测到没到。

终点只有这一个真源：Case 配置的 `end_at: {kind, delivery?}`，命令行的 `--end-at` 覆盖它（同一套写法）。

| kind | 到达的判据 |
|---|---|
| source_only | 材料批次已落盘（inbox / materials / fetched.json / materials.json），且不存在蓝图准入、工作单元施工、旧阶段 state.json 或远端上传副作用 |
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
    story_initiated: bool = False,
    expected_results: list[str] | tuple[str, ...] | None = None,
) -> dict:
    """蓝图、原生 goal-status 投影与活动施工单位的只读事实。起不来时如实报，不伪造已完成。"""
    extra: list[str] = []
    if feature:
        extra.extend(["--feature", feature])
    if run_id:
        extra.extend(["--run-id", run_id])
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
    if kind == "executed":
        done = native.get("completion") or {}
        if not done.get("summary"):
            return "open", [f"{phase} 没有身份相符的原生完成证据"]
        if not done.get("closure"):
            return "open", [f"{phase} 还没正式收口（closure_status 不是 closed）"]
        if done.get("verdict") != "PASS":
            return "open", [f"{phase} 已收口但质量结论是 {done.get('verdict') or '缺失'}"]
        fresh = native.get("freshness")
        if fresh is not None and fresh.get("verdict") != "fresh":
            changed = "、".join(fresh.get("changed_paths") or []) or "无物证清单"
            return "open", [f"{phase} 的阶段物证不再新鲜（{fresh.get('verdict')}：{changed}）"]
        return "closed", []
    if kind == "satisfied":
        why = [f"必需义务 {o} 不在执行链上，也没有承接证据" for o in native.get("unsatisfied") or []]
        why += list(native.get("issues") or [])
        return ("open", why) if why else ("reused", [])
    if kind in ("not_applicable", "not_in_scope"):
        return kind, []
    return "open", [f"{phase} 没有原生事实（{kind or '未知'}）"]


def _evaluate_source_only(root: Path, features_dir: str, feature: str, native: dict | None) -> tuple[bool, list[str], dict[str, Any]]:
    """纯取材终点：材料批次已落盘，且零蓝图准入、零工作单元施工、零旧 state.json、零远端上传副作用。"""
    mat = (native or {}).get("materials")
    if not isinstance(mat, dict):
        fdir = root / features_dir / feature
        inbox = fdir / "inbox"
        inbox_files = [
            p.relative_to(inbox).as_posix()
            for p in inbox.rglob("*")
            if p.is_file() and not p.name.startswith(".") and p.name.lower() != "readme.md"
            and "review" not in p.relative_to(inbox).parts[:1]
        ] if inbox.is_dir() else []
        mat_dir = fdir / "materials"
        batch_files = [
            p.relative_to(mat_dir).as_posix()
            for p in mat_dir.rglob("*")
            if p.is_file() and not p.name.startswith(".")
        ] if mat_dir.is_dir() else []
        mat = {
            "has_batch": bool(inbox_files or batch_files or (fdir / "AR/story-src/materials.json").is_file() or (fdir / "AR/story-src/fetched.json").is_file()),
            "inbox_files": sorted(inbox_files),
            "batch_files": sorted(batch_files),
            "materials_json": (fdir / "AR/story-src/materials.json").is_file(),
            "fetched_json": (fdir / "AR/story-src/fetched.json").is_file(),
            "has_blueprint": (fdir / "blueprint/component-blueprint.yaml").is_file(),
            "has_goal_runs": (fdir / "goal-runs").is_dir() and any(p.is_dir() for p in (fdir / "goal-runs").iterdir()),
            "has_state_json": (fdir / "AR/story-src/state.json").is_file(),
            "has_publish_json": (fdir / "AR/story-src/publish.json").is_file(),
        }
    missing: list[str] = []
    if not mat.get("has_batch"):
        missing.append("尚未发现落盘的材料批次（inbox/、materials/、fetched.json 或 materials.json 均为空）")
    if mat.get("has_blueprint"):
        missing.append("纯取材终点不应产生蓝图副作用（已出现 blueprint/component-blueprint.yaml）")
    if mat.get("has_goal_runs"):
        missing.append("纯取材终点不应产生施工/设计运行副作用（已出现 goal-runs/）")
    if mat.get("has_state_json"):
        missing.append("纯取材终点不应创建旧阶段状态（已出现 AR/story-src/state.json）")
    if mat.get("has_publish_json"):
        missing.append("纯取材终点不应触发远端上传副作用（已出现 AR/story-src/publish.json）")
    return not missing, missing, mat


def _check_work_unit_results(label_prefix: str, disp: dict[str, Any] | None) -> list[str]:
    """核查工作单元或整单 current_disposition 的实际验收原件与独核结果。"""
    if not isinstance(disp, dict):
        return [f"{label_prefix}缺少原生 current_disposition 核验原件"]
    issues: list[str] = []
    if disp.get("completionEligible") is not True:
        reasons = [str(r) for r in (disp.get("reasons") or []) if str(r).strip()]
        issues.append(f"{label_prefix}未通过原生完成准入（completionEligible=false）：{'；'.join(reasons) or '无细项'}")
    results = disp.get("workUnitResults")
    if isinstance(results, list):
        if len(results) == 0:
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
            elif st != "satisfied":
                issues.append(f"{label_prefix}验收项 #{num} 状态为 {st}（未达到 satisfied）")
    defects = disp.get("qualityDefects")
    if isinstance(defects, list) and defects:
        open_defects = [d for d in defects if not (isinstance(d, dict) and d.get("held") is True)]
        if open_defects:
            locs = [str(d.get("location") or d.get("counterexample") or "defect") for d in open_defects[:3] if isinstance(d, dict)]
            issues.append(f"{label_prefix}存在未关闭的独立质量缺陷（{len(open_defects)} 项）：{'；'.join(locs)}")
    return issues


def _evaluate_delivery(native: dict[str, Any], feature: str) -> tuple[bool, list[str]]:
    """3.1 工程闭环终点：只认同次原请求的正式工程交付，排除只设计、只验、受阻、等待与未过独核。"""
    missing = list(native.get("problems") or [])
    if native.get("framework_verified") is False:
        return False, missing or ["隔离工作区固定包身份未通过只读核验"]

    dp = native.get("delivery_projection")
    if not isinstance(dp, dict):
        return False, [*missing, f"需求 {feature} 尚未产生 Maison 3.1 原生运行投影（goal-runs 缺失或尚未受理）"]

    dp_feature = str(dp.get("feature") or "")
    if dp_feature and dp_feature != feature:
        missing.append(f"原生投影归属 feature={dp_feature} 与本单 {feature} 不一致")

    kind = str(dp.get("kind") or "")
    if kind == "initial_design_delivery":
        target = dp.get("completion_target")
        if target == "verification":
            missing.append("当前运行为仅验证终点（completion_target=verification），不算正式工程交付")
        elif target == "design":
            missing.append("当前运行为仅设计终点（completion_target=design），尚未完成工程施工交付")
        status = str(dp.get("status") or "")
        if status != "COMPLETED":
            missing.append(f"原生初始设计交付状态为 {status or 'UNKNOWN'}（非 COMPLETED）")
        if dp.get("complete") is not True:
            missing.append("原生初始设计交付投影 complete != true")
        next_action = str(dp.get("next_action") or "")
        if next_action and next_action != "delivery_completed":
            missing.append(f"原生交付仍待后续动作（next_action={next_action}），退出码 0 亦可能是等待/恢复")
        for iss in dp.get("issues") or []:
            if str(iss).strip():
                missing.append(f"原生交付缺口：{iss}")
        disp = dp.get("current_disposition")
        missing.extend(_check_work_unit_results("原单", disp))
        # 若有蓝图及活动施工单位，逐个关联核查其设计与工作单元验收原件
        bp = native.get("blueprint") or {}
        if bp.get("status") == "ok" and not bp.get("admitted"):
            missing.append(f"蓝图 {native.get('blueprint_id') or feature} 尚未准入")
        for unit in native.get("units") or []:
            cid = unit.get("change_unit_id") or unit.get("feature_id") or "CU"
            verdict = (unit.get("design") or {}).get("verdict")
            if verdict != "constructable":
                missing.append(f"施工单位 {cid} 设计判定为 {verdict}")
            wue = unit.get("work_unit_evidence")
            if isinstance(wue, dict):
                if wue.get("error"):
                    missing.append(f"施工单位 {cid} 工作单元原件不可读：{wue['error']}")
                else:
                    missing.extend(_check_work_unit_results(f"施工单位 {cid} ", wue))
    elif kind == "goal_run":
        status = str(dp.get("status") or "")
        if status not in ("COMPLETED", "CHAIN_SLICE_COMPLETED"):
            missing.append(f"原生运行状态为 {status or 'UNKNOWN'}（未完成）")
        if dp.get("complete") is not True:
            missing.append("原生 feature 完成评估未通过（complete != true）")
        for iss in dp.get("issues") or []:
            if str(iss).strip():
                missing.append(f"原生运行缺口：{iss}")
    else:
        missing.append(f"无法识别的原生交付投影类型：{kind or '缺失'}")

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
        complete = bool(dp.get("complete")) and status in ("COMPLETED", "CHAIN_SLICE_COMPLETED")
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
) -> dict:
    """终点到了没有：`{end_at, reached, missing, delivery_projection, product_status, publish_state,
    product_work_remaining, unknown, available_next, blueprint_id, blueprint, units, delivery?, materials?}`。"""
    blueprint = blueprint_of(root, features_dir, feature, case)
    phases = responsible_phases(end_at, start_phase)
    native = observe_native(
        root, blueprint or "", phases, settle=settle, feature=feature, run_id=run_id,
    )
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
        reached, missing, mat = _evaluate_source_only(root, features_dir, feature, native)
        facts.update(reached=reached, missing=missing, materials=mat)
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
        reached, missing = _evaluate_delivery(native, feature)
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
