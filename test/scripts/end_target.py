"""用例终点 `end_at` —— 形态、解析，以及按原生对象观测到没到。

终点只有这一个真源：Case 配置的 `end_at: {kind, phase?, delivery?}`，命令行的 `--end-at` 覆盖它（同一套写法）。

| kind | 到达的判据 |
|---|---|
| story | 需求已登记成文，只读交付门 `story-build check --deliver` 通过（原生设计有效、依据当前、独立审查可消费）。
`delivery: local` 到此为止；`delivery: submitted` 还要当前这一版已真实归档：发布记录与已发布副本是当前 Story 与 Review，
需求系统上的正文与评审记录附件逐字是这两件。Case 配置必须写 delivery，命令行的 `story` 简写取 local |
| blueprint | 蓝图已准入，评审投影与这一版有效；不要求 Story 或施工单位 |
| design_handoff | 蓝图已准入，至少一个活动施工单位，且每个都被原生判为可施工；不要求施工 |
| phase | 在 design_handoff 之上，每个活动施工单位在终点及之前各阶段：冻结范围要执行的，原生完成证据身份相符、已收口、质量结论 PASS，
认定到达时阶段物证仍新鲜；不执行的，本阶段必需义务由原生承接证据满足（合法复用），或义务全部不适用 |

蓝图与需求同根，身份就是需求标识（需求目录下有 canonical 蓝图时）；直接走 Framework 的 Case 在配置里显式写 `blueprint_id`。
驱动器不从目录名猜。原生事实由 `observe_target.mjs` 只读取得；本模块把它们与磁盘上的完成回执合成结论，只报事实与缺口。
"""
from __future__ import annotations

import hashlib
import json
import re
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from run_layout import bound_blueprint

HERE = Path(__file__).resolve().parent
KINDS = ("story", "blueprint", "design_handoff", "phase")
PHASES = ("spec", "plan", "coding", "review", "ut", "testing")
DELIVERIES = ("local", "submitted")
PHASE_RESULTS: dict[str, tuple[str, ...]] = {
    "spec": ("spec.md", "acceptance.yaml", "ui-spec.yaml", "ref-elements.yaml", "asset-manifest.yaml"),
    "plan": ("plan.md", "contracts.yaml", "use-cases.yaml", "visual-parity.yaml"),
}
RESULT_OWNER_PHASE: dict[str, str] = {
    name: phase for phase, names in PHASE_RESULTS.items() for name in names
}


class EndAtError(ValueError):
    """终点写错：说清在哪、错在什么。"""


def parse_end_at(value: Any, *, where: str) -> dict:
    """配置里的映射或命令行的字符串（`story` / `story:submitted` / `blueprint` / `design_handoff` / `phase:<阶段>`）
    → `{kind, phase?, delivery?}`。"""
    if isinstance(value, str):
        kind, _, detail = value.strip().partition(":")
        key = "delivery" if kind == "story" else "phase"
        value = {"kind": kind, **({key: detail} if detail else {"delivery": "local"} if kind == "story" else {})}
    if not isinstance(value, dict):
        raise EndAtError(f"{where}：end_at 要写成 {{kind, phase?, delivery?}}，读到 {type(value).__name__}")
    extra = sorted(set(value) - {"kind", "phase", "delivery"})
    if extra:
        raise EndAtError(f"{where}：end_at 只认 kind、phase 与 delivery，多了 {'、'.join(extra)}")
    kind = str(value.get("kind") or "").strip()
    if kind not in KINDS:
        raise EndAtError(f"{where}：end_at.kind「{kind}」不在 {' / '.join(KINDS)} 里")
    delivery = value.get("delivery")
    if kind == "story":
        if delivery not in DELIVERIES:
            raise EndAtError(f"{where}：kind 为 story 时 delivery 必填，取 {' / '.join(DELIVERIES)}，读到「{delivery}」")
        if value.get("phase") is not None:
            raise EndAtError(f"{where}：kind 为 story 时不带 phase")
        return {"kind": "story", "delivery": delivery}
    if delivery is not None:
        raise EndAtError(f"{where}：kind 为 {kind} 时不带 delivery")
    phase = value.get("phase")
    if kind == "phase":
        if phase not in PHASES:
            raise EndAtError(f"{where}：kind 为 phase 时 phase 必填，取 {' / '.join(PHASES)}，读到「{phase}」")
        return {"kind": "phase", "phase": phase}
    if phase is not None:
        raise EndAtError(f"{where}：kind 为 {kind} 时不带 phase")
    return {"kind": kind}


def label(end_at: dict) -> str:
    """命令行与记录里的写法：`story:submitted`、`phase:plan`。"""
    if end_at["kind"] == "story":
        return f"story:{end_at['delivery']}"
    return f"phase:{end_at['phase']}" if end_at["kind"] == "phase" else end_at["kind"]


def responsible_phases(end_at: dict, start_phase: str = "story") -> tuple[str, ...]:
    """本轮负责走到的原生阶段（每个施工单位都要走）；非 phase 终点没有。"""
    if end_at["kind"] != "phase":
        return ()
    end = PHASES.index(end_at["phase"]) + 1
    start = 0 if start_phase == "story" else PHASES.index(start_phase)
    if start >= end:
        raise EndAtError(f"起点 {start_phase} 在终点 {label(end_at)} 之后")
    return PHASES[start:end]


def is_story_to_plan(end_at: dict, start_phase: str = "story") -> bool:
    """是否是从 Story 起手、授权到可交开发 Plan 的组合终点。"""
    return start_phase == "story" and end_at.get("kind") == "phase" and end_at.get("phase") == "plan"


def observe_native(root: Path, blueprint: str, phases: tuple[str, ...], settle: bool = False,
                   *, story_plan: bool = False,
                   user_choice_evidence: dict | None = None,
                   feature: str | None = None,
                   story_initiated: bool = False,
                   expected_results: list[str] | tuple[str, ...] | None = None) -> dict:
    """蓝图、活动施工单位与各阶段的原生事实（只读）。`settle` 时另核执行过的阶段物证仍新鲜（认定到达用，较重）。
    起不来时如实报，不伪造「没有施工单位」。"""
    extra: list[str] = []
    if feature:
        extra.extend(["--feature", feature])
    if story_initiated:
        extra.append("--story-initiated")
    if expected_results:
        extra.extend(["--expected-results", ",".join(str(x) for x in expected_results if str(x).strip())])
    proc = subprocess.run(["node", str(HERE / "observe_target.mjs"), str(root), blueprint, ",".join(phases),
                           *(["--settle"] if settle else []),
                           *extra],
                          capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=600)
    if proc.returncode != 0:
        return {"blueprint_id": blueprint, "blueprint": None, "units": [],
                "problems": [f"原生观测没跑成（退出码 {proc.returncode}）：{proc.stderr.strip()[-600:]}"]}
    return json.loads(proc.stdout)


def blueprint_of(root: Path, features_dir: str, feature: str, case: dict | None = None) -> str | None:
    """需求关联的蓝图：Case 显式给的优先，其次是需求流程契约里的设计关联。"""
    explicit = str((case or {}).get("blueprint_id") or "").strip()
    return explicit or bound_blueprint(root / features_dir, feature)


def story_delivery(root: Path, features_dir: str, feature: str, story_build: str) -> tuple[bool, list[str]]:
    """需求交付：消费 schema: 1 state.json 的当前登记与只读交付门 `story-cli check --deliver --json`。"""
    state_path = root / features_dir / feature / "AR" / "story-src" / "state.json"
    try:
        st = json.loads(state_path.read_text(encoding="utf-8").lstrip("\ufeff"))
    except (OSError, ValueError):
        return False, ["需求状态还没有或读不出（AR/story-src/state.json）"]
    if not isinstance(st, dict) or st.get("schema") != 1:
        return False, ["AR/story-src/state.json 不是合法的 schema: 1 状态对象"]
    story_reg = st.get("story") or {}
    if not story_reg.get("registered_at") or not story_reg.get("story_sha256"):
        return False, ["需求还没登记成文（state.story 缺 registered_at / story_sha256）"]
    proc = subprocess.run(["node", str(root / story_build), "check", "--deliver", "--json", "--feature", feature,
                           "--project-root", str(root)],
                          capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=600, cwd=str(root))
    rows = [line for line in (proc.stdout or "").splitlines() if line.strip().startswith("{")]
    parsed = None
    if rows:
        try:
            parsed = json.loads(rows[-1])
        except ValueError:
            parsed = None
    if proc.returncode == 0 and isinstance(parsed, dict) and parsed.get("deliverable") is True:
        return True, []
    if isinstance(parsed, dict) and parsed.get("problems"):
        return False, list(parsed["problems"])[:8]
    said = [line.strip() for line in (proc.stdout + proc.stderr).splitlines() if line.strip()]
    return False, said[:8] or [f"交付门没通过或缺少合法 JSON 回执（退出码 {proc.returncode}）"]


def _sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _lf_sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data.decode("utf-8", errors="replace").lstrip("\ufeff").replace("\r\n", "\n").encode("utf-8")).hexdigest()


def system_requirement(feature: str) -> bool:
    """只有 AR 开头的需求挂在需求系统上。"""
    return str(feature).startswith("AR")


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
        "reason": data.get("reason"),
        "publish_state": ps,
        "work_remaining": wr,
    }


#: 产品 `next-driver.evaluateStatus` 的 `outcome` 是同一处评估给出的工作事实：这几个值表示这一段已经做完。
PRODUCT_WORK_DONE = frozenset({"complete", "completed", "done", "closed", "idle", "ready", "ok", "pass"})
#: 这几个值表示还有待执行、待答或受阻的工作。
PRODUCT_WORK_LEFT = frozenset({"action", "wait", "blocked", "pending", "in_progress", "open", "continue"})


def product_work_remaining_fact(status: dict[str, Any] | None) -> dict[str, Any]:
    """产品同一处评估给出的剩余工作事实：`{known, unknown, has_remaining, reasons, source}`。

    显式 `work_remaining`（及历史别名）优先；没有时只取 `outcome` 这一处评估结论。`next`、`question`、
    `target_closed`、缺项文案与空摘要都不推出待办：产品做完时 `next` 仍是 `done` 这样的动作名，
    把它当待办会让「已做完」永远收不了工。读不出明确结论时保留未知，不新增完成词表或别名。
    """
    if not isinstance(status, dict) or status.get("state") == "unknown" or status.get("unknown"):
        err = str((status or {}).get("error") or "product_status_unavailable")
        return {"known": False, "unknown": True, "has_remaining": None, "reasons": [err],
                "source": "product_status_unknown"}
    wr = status.get("work_remaining")
    reasons: list[str] = []
    has_remaining: bool | None = None
    if isinstance(wr, dict):
        if "has_remaining" in wr:
            has_remaining = bool(wr["has_remaining"])
        elif "remaining" in wr:
            has_remaining = bool(wr["remaining"])
        elif isinstance(wr.get("items"), list):
            has_remaining = bool(wr["items"])
        reasons = [str(x) for x in (wr.get("reasons") or wr.get("items") or []) if str(x).strip()]
        source = "product_work_remaining"
    elif isinstance(wr, list):
        has_remaining = bool(wr)
        reasons = [str(x) for x in wr if str(x).strip()]
        source = "product_work_remaining"
    elif isinstance(wr, bool):
        has_remaining = wr
        source = "product_work_remaining"
    else:
        outcome = str(status.get("outcome") or "").strip().lower()
        source = "product_outcome"
        if outcome in PRODUCT_WORK_DONE:
            has_remaining = False
        elif outcome in PRODUCT_WORK_LEFT:
            has_remaining = True
            reasons = [f"outcome:{outcome}"]
        else:
            return {"known": False, "unknown": True, "has_remaining": None,
                    "reasons": [f"product_outcome_unknown:{outcome or 'missing'}"],
                    "source": "product_outcome_missing"}
    if has_remaining is None:
        return {"known": False, "unknown": True, "has_remaining": None,
                "reasons": reasons or ["product_work_remaining_unknown"], "source": source}
    if has_remaining and not reasons:
        said = status.get("reason") or status.get("outcome") or status.get("next")
        reasons = [str(said)] if str(said or "").strip() else []
    return {"known": True, "unknown": False, "has_remaining": has_remaining,
            "reasons": reasons, "source": source}


def _read_state_publish_projection(root: Path, features_dir: str, feature: str) -> dict[str, Any] | None:
    """只读读取 AR/story-src/state.json 的 publish_state 投影；不读 delivery.published_sha256。"""
    state_path = root / features_dir / feature / "AR" / "story-src" / "state.json"
    try:
        st = json.loads(state_path.read_text(encoding="utf-8").lstrip("\ufeff"))
    except (OSError, ValueError):
        return None
    if not isinstance(st, dict):
        return None
    ps = st.get("publish_state")
    return dict(ps) if isinstance(ps, dict) and ps else None


def _publish_states_conflict(cli_ps: dict[str, Any], state_ps: dict[str, Any]) -> str | None:
    for key in ("status", "archive_id", "registered_story_sha256", "story_sha256", "restored"):
        if key in cli_ps and key in state_ps and cli_ps.get(key) is not None and state_ps.get(key) is not None:
            if cli_ps.get(key) != state_ps.get(key):
                return f"story-cli status 与 state.json 的 publish_state.{key} 不一致（{cli_ps.get(key)!r} != {state_ps.get(key)!r}）"
    return None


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


def _summarize_product_facts(
    root: Path, features_dir: str, feature: str, story_build: str | None,
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any], bool]:
    """合成只读产品状态、publish_state 投影与剩余工作判断。"""
    pstat = story_product_status(root, features_dir, feature, story_build)
    state_ps = _read_state_publish_projection(root, features_dir, feature)
    if pstat.get("state") != "known":
        err = str(pstat.get("error") or "product_status_unavailable")
        ps_out: dict[str, Any] = (
            {"state": "known", **state_ps} if state_ps else {"state": "unknown", "unknown": True, "error": err}
        )
        rem_out = {"known": False, "unknown": True, "has_remaining": None, "reasons": [err]}
        return pstat, ps_out, rem_out, True

    cli_ps = pstat.get("publish_state") if isinstance(pstat.get("publish_state"), dict) and pstat.get("publish_state") else None
    if cli_ps and state_ps:
        conflict = _publish_states_conflict(cli_ps, state_ps)
        if conflict:
            ps_out = {"state": "mismatch", "unknown": True, "error": conflict, "cli": cli_ps, "state_file": state_ps}
        else:
            ps_out = {"state": "known", **cli_ps}
    elif cli_ps:
        ps_out = {"state": "known", **cli_ps}
    elif state_ps:
        ps_out = {"state": "known", **state_ps}
    else:
        ps_out = {"state": "unverified", "missing": True, "status": None}

    wr = pstat.get("work_remaining")
    reasons: list[str] = []
    has_remaining: bool | None = None
    if isinstance(wr, bool):
        has_remaining = wr
    elif isinstance(wr, dict) and isinstance(wr.get("has_remaining"), bool):
        has_remaining = wr["has_remaining"]
        if has_remaining is True:
            reasons = [str(x) for x in (wr.get("reasons") or []) if str(x).strip()]

    if has_remaining is None:
        rem_out = {"known": False, "unknown": True, "has_remaining": None,
                   "reasons": ["product_work_remaining_unknown"]}
        return pstat, ps_out, rem_out, True

    if has_remaining is True and not reasons:
        if pstat.get("question"):
            reasons.append(f"pending_question:{pstat['question']}")
        if pstat.get("next"):
            reasons.append(f"next:{pstat['next']}")
        if pstat.get("reason"):
            reasons.append(str(pstat["reason"]))
        if not reasons:
            reasons = ["product_work_remaining"]
    elif has_remaining is False:
        reasons = []

    rem_out = {"known": True, "unknown": False, "has_remaining": has_remaining, "reasons": reasons}
    return pstat, ps_out, rem_out, False


def story_submitted(
    root: Path, features_dir: str, feature: str, system_dir: Path | None,
    *, product_status: dict[str, Any] | None = None, story_build: str | None = None,
) -> list[str]:
    """当前这一版真实送审了没有：核产品 `publish_state` 投影并独立比对远端需求系统、publish.json、fetched.json 与已发布副本。只读。"""
    if not system_requirement(feature):
        return [f"{feature} 是本地需求（只有 AR 开头的需求挂在需求系统上）：送审终点只对系统单成立"]
    feature_root = root / features_dir / feature
    ar = feature_root / "AR"
    try:
        st = json.loads((ar / "story-src" / "state.json").read_text(encoding="utf-8").lstrip("\ufeff"))
        if not isinstance(st, dict) or st.get("schema") != 1:
            return ["状态文件 AR/story-src/state.json 缺失或不是 schema: 1 对象"]
        story_reg = st.get("story") or {}
        if not story_reg.get("registered_at") or not story_reg.get("story_sha256"):
            return ["state.json.story 未完成当前版正式登记"]
        story_bytes = (ar / "story.md").read_bytes()
    except (OSError, ValueError) as exc:
        return [f"读不出 AR/story-src/state.json 或 AR/story.md（{exc}）"]
    if story_reg["story_sha256"] not in (_sha256_hex(story_bytes), _lf_sha256_hex(story_bytes)):
        return ["AR/story.md 已于最近一次正式登记后发生变化，请重新登记后发布"]

    pstat = product_status
    if pstat is None and story_build:
        pstat = story_product_status(root, features_dir, feature, story_build)
    if (story_build or pstat is not None) and (
        not isinstance(pstat, dict) or pstat.get("state") != "known" or bool(pstat.get("unknown"))
    ):
        err = (pstat.get("error") if isinstance(pstat, dict) else None) or "story_cli_status_unknown"
        return [f"story-cli status 返回未知（{err}），无法核实当前版本送审/归档状态（未仅凭 state.json 放行）"]
    cli_ps = (pstat or {}).get("publish_state") if isinstance((pstat or {}).get("publish_state"), dict) and (pstat or {}).get("publish_state") else None
    state_ps = st.get("publish_state") if isinstance(st.get("publish_state"), dict) and st.get("publish_state") else None
    if cli_ps and state_ps:
        conflict = _publish_states_conflict(cli_ps, state_ps)
        if conflict:
            return [conflict]
    ps = cli_ps or state_ps
    if ps is None:
        return ["缺少产品发布状态投影（publish_state）：当前版本送审/归档状态未核实"]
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

    ps_sha = ps.get("registered_story_sha256") or ps.get("story_sha256")
    if ps_sha and ps_sha != story_reg["story_sha256"]:
        return ["产品 publish_state 登记摘要与 state.story 不一致：送审的不是当前这一版"]

    try:
        pub = json.loads((ar / "story-src" / "publish.json").read_text(encoding="utf-8").lstrip("\ufeff"))
    except (OSError, ValueError) as exc:
        return [f"产品 publish_state 声称已送审，但缺少或读不出发布回执 AR/story-src/publish.json（{exc}）"]
    if not isinstance(pub, dict) or pub.get("schema") != 1 or not isinstance(pub.get("archive"), dict):
        return ["产品 publish_state 声称已送审，但 AR/story-src/publish.json 格式损坏或缺少 archive 对象"]
    arch = pub["archive"]
    if not arch.get("completed_at"):
        return ["产品 publish_state 声称已送审，但 publish.json archive.completed_at 为空：远端未全部读回确认"]
    if arch.get("registered_story_sha256") != story_reg["story_sha256"]:
        return ["publish.json 登记摘要与 state.story 不一致：送审的不是当前这一版"]
    if ps.get("archive_id") and arch.get("id") and str(ps.get("archive_id")) != str(arch.get("id")):
        return [f"产品 publish_state.archive_id（{ps.get('archive_id')}）与 publish.json（{arch.get('id')}）不一致"]
    rest = pub.get("restore")
    if isinstance(rest, dict) and rest.get("completed_at") and rest.get("archive_id") == arch.get("id"):
        return ["本次归档已执行远端恢复（publish.json restore.completed_at），与 publish_state 冲突或已撤销"]
    items = arch.get("items") or {}
    if not isinstance(items, dict) or "AR-design.md" not in items:
        return ["publish.json archive.items 缺 Story 正文 AR-design.md：不算送到"]
    design = "design-review.md" in items
    current: dict[str, bytes] = {"AR-design.md": story_bytes}
    if design:
        try:
            current["design-review.md"] = (feature_root / "blueprint" / "component-blueprint.review.md").read_bytes()
        except OSError as exc:
            return [f"发布记录包含设计参考附件，但读不出 blueprint/component-blueprint.review.md（{exc}）"]

    missing: list[str] = []
    try:
        receipt = json.loads((ar / "story-src" / "fetched.json").read_text(encoding="utf-8").lstrip("\ufeff"))
    except (OSError, ValueError) as exc:
        missing.append(f"取材回执 AR/story-src/fetched.json 读不出或损坏（{exc}）：无法核实需求系统交付要求，不算送到")
    else:
        if not isinstance(receipt, dict):
            missing.append(f"取材回执 AR/story-src/fetched.json 顶层不是 JSON 对象（读到 {type(receipt).__name__}）：不算送到")
        else:
            req = receipt.get("delivery_requirements")
            if not isinstance(req, dict) or not isinstance(req.get("design_reference"), bool):
                missing.append("取材回执缺少合法布尔交付要求声明（delivery_requirements.design_reference）：不算送到")
            elif req["design_reference"] is True and not design:
                missing.append("需求系统要求设计参考附件，publish.json 交付项里没有它：不算送到")

    published = feature_root / ".backups" / "published"
    for item_key, copy, remote_rel, label in (
        ("AR-design.md", "story.md", "design.md", "Story 正文"),
        *((("design-review.md", "design-review.md", "attachments/design-review.md", "设计参考附件"),) if design else ()),
    ):
        want_sha = _sha256_hex(current[item_key])
        entry = items.get(item_key) or {}
        if entry.get("local_sha256") != want_sha or (entry.get("readback") or {}).get("sha256") != want_sha:
            missing.append(f"publish.json 中 {item_key} 的本地或读回摘要与当前内容（{want_sha[:16]}）不符")
        try:
            same = (published / copy).read_bytes() == current[item_key]
        except OSError:
            same = False
        if not same:
            missing.append(f"已发布副本 .backups/published/{copy} 不是当前 {label}")

    if system_dir is None:
        missing.append("产品 publish_state 声称已送审，但没有独立需求系统（STORY_REQUIREMENT_SYSTEM_DIR 未设）：远端回读缺失（mismatch）")
        return missing
    ticket = system_dir / feature
    for item_key, remote_rel, label in (
        ("AR-design.md", "design.md", "正文"),
        *((("design-review.md", "attachments/design-review.md", "设计参考附件"),) if design else ()),
    ):
        try:
            remote = (ticket / remote_rel).read_bytes()
        except OSError:
            missing.append(f"产品 publish_state 声称已送审，但需求系统上没有这张单的{label}（{remote_rel}）（mismatch）")
            continue
        if remote != current[item_key]:
            missing.append(f"产品 publish_state 声称已送审，但需求系统上的{label}（{remote_rel}）与当前文件不同：归档不一致（mismatch）")
    return missing


#: 阶段结论：closed（执行并收口）、reused（不执行，义务由原生承接证据满足）、not_applicable（义务全部不适用）、
#: not_in_scope（范围里本阶段没有义务）都算到了；open 是还没到
DONE = ("closed", "reused", "not_applicable", "not_in_scope")


def phase_state(phase: str, native: dict) -> tuple[str, list[str]]:
    """一个施工单位一个阶段的原生事实 → `(结论, 缺口)`。质量结论与是否收口分开看：终点要求收口且通过。"""
    kind = native.get("kind")
    if kind == "executed":
        done = native.get("completion") or {}
        if not done.get("summary"):
            return "open", [f"{phase} 没有身份相符的原生完成证据（summary 的 feature/phase 要与本施工单位一致）"]
        if not done.get("closure"):
            return "open", [f"{phase} 还没正式收口（closure_status 不是 closed）"]
        if done.get("verdict") != "PASS":
            return "open", [f"{phase} 已收口但质量结论是 {done.get('verdict') or '缺失'}"]
        fresh = native.get("freshness")
        if fresh is not None and fresh.get("verdict") != "fresh":
            changed = "、".join(fresh.get("changed_paths") or []) or "无物证清单"
            return "open", [f"{phase} 的阶段物证不再新鲜（{fresh.get('verdict')}：{changed}），旧结论不能沿用"]
        return "closed", []
    if kind == "satisfied":
        why = [f"必需义务 {o} 不在执行链上，也没有承接证据" for o in native.get("unsatisfied") or []]
        why += list(native.get("issues") or [])
        return ("open", why) if why else ("reused", [])
    if kind in ("not_applicable", "not_in_scope"):
        return kind, []
    return "open", [f"{phase} 没有原生事实（{kind or '未知'}）"]


def unit_phase_state(phase: str, unit: dict, *, story_plan: bool = False,
                     expected_results: list[str] | tuple[str, ...] | None = None) -> tuple[str, list[str]]:
    """逐施工单位逐阶段判据：当获准/原生请求给出具体产物名时逐阶段校验正文与已签独核；
    无明确文件要求（如结构化交付 expected_results=[] 且 scope 未点名文件）时按原生事实判定，不强造 plan.md。"""
    native_phase = (unit.get("phases") or {}).get(phase) or {}
    state, why = phase_state(phase, native_phase)
    owned_names = set(PHASE_RESULTS.get(phase, ()))
    scope = unit.get("scope") or {}
    requested = list(scope.get("requested_results") or [])
    requested_names = {Path(str(item).replace("\\", "/")).name for item in requested}
    explicit_docs = list(dict.fromkeys(
        Path(str(x).replace("\\", "/")).name
        for x in (expected_results or ())
        if Path(str(x).replace("\\", "/")).name in owned_names
    ))
    native_docs = [doc for doc in dict.fromkeys(requested_names) if doc in owned_names]
    target_docs = explicit_docs if (expected_results is not None and len(expected_results) > 0) else native_docs
    if not target_docs:
        return state, why

    extra: list[str] = []
    for target_doc in target_docs:
        if target_doc not in requested_names:
            extra.append(f"冻结范围 requested_results 未包含 {target_doc}（当前：{requested}）")
    kind = native_phase.get("kind")
    if kind in ("not_applicable", "not_in_scope"):
        extra.append(f"{phase} 为 {kind}，不能满足显式授权产物 {'、'.join(target_docs)}")
    elif kind == "satisfied" and native_phase.get("proof_kind") != "evidence":
        extra.append(f"{phase} 仅有定义输入复用，缺少已核验 {'、'.join(target_docs)} 的原生阶段证据与 closure")
    exp_map = native_phase.get("expected_artifacts") or {}
    for target_doc in target_docs:
        art = exp_map.get(target_doc)
        if art is None and target_doc in ("spec.md", "plan.md"):
            art = native_phase.get("artifact")
        art = art or {}
        if not (art.get("exists") and art.get("non_empty")):
            extra.append(f"{phase} 产物 {art.get('path') or f'{phase}/{target_doc}'} 缺失或为空")
        if art.get("material_matches") is False:
            extra.append(f"{phase} 已签 verifier 材料与当前 {target_doc} 不一致")
        if art.get("manifest_matches") is False:
            extra.append(f"{phase} 阶段物证清单与当前 {target_doc} 不一致")
    if kind == "executed" or (kind == "satisfied" and native_phase.get("proof_kind") == "evidence"):
        verifier = native_phase.get("verifier")
        if not isinstance(verifier, dict) or not verifier.get("ok"):
            extra.append(str((verifier or {}).get("message")
                             or f"{phase} 缺少有效已签阶段 verifier 证据（request/subject/material/PASS 报告）"))
        if kind == "satisfied":
            comp = native_phase.get("completion") or {}
            if not comp.get("summary") or not comp.get("closure") or comp.get("verdict") != "PASS":
                extra.append(f"{phase} 复用产物的原生 summary/closure 未通过或未闭合")
    combined = [*why, *extra]
    if combined:
        return "open", combined
    if kind == "satisfied":
        return "reused", []
    if state != "closed":
        return "open", [f"{phase} 结论为 {state}，未作为本请求阶段正式执行并收口"]
    return "closed", []


def _unit_design_and_binding_issues(bp: dict, units: list[dict], blueprint: str, *, include_units: bool = True) -> list[str]:
    issues: list[str] = []
    if bp.get("status") != "ok":
        issues.append(f"蓝图 {blueprint} 原生读不过（{bp.get('status')}）：{'；'.join(bp.get('issues') or [])}")
        return issues
    if not bp.get("admitted"):
        issues.append(f"蓝图 {blueprint} 还没准入")
        return issues
    if not include_units:
        return issues
    if not units:
        issues.append(f"蓝图 {blueprint} 还没有活动施工单位：设计准备没做完")
        return issues
    for unit in units:
        if (unit.get("design") or {}).get("verdict") != "constructable":
            design = unit.get("design") or {}
            issues.append(f"施工单位 {unit['change_unit_id']} 设计判定为 {design.get('verdict')}"
                          f"（{'、'.join(design.get('issues') or []) or '无细项'}）")
        req_binding = unit.get("requirement_binding")
        if isinstance(req_binding, dict) and req_binding.get("ok") is False:
            for msg in req_binding.get("issues") or ["requirement 绑定校验失败"]:
                issues.append(f"施工单位 {unit['change_unit_id']} 的 {msg}")
    return issues


def _build_neutral_next(end_at: dict, *, reached: bool, unknown: bool, product_work_remaining: dict, ok_story: bool = True) -> list[dict[str, str]]:
    if unknown:
        return [{"action": "check_product_status", "label": "核实只读 story-cli status --json 与产物投影状态"}]
    if reached:
        return []
    if end_at["kind"] == "story" and ok_story and end_at.get("delivery") == "submitted":
        return [{"action": "continue_work", "label": "补齐当前送审回执或需求系统远端读回"}]
    return [{"action": "continue_work", "label": "继续推进未完成项（由产品状态与业务原问决定下一步）"}]


def observe(root: Path, features_dir: str, feature: str, end_at: dict, *, case: dict | None,
            story_build: str, start_phase: str = "story", settle: bool = True,
            system_dir: Path | None = None,
            user_choice_evidence: dict | None = None) -> dict:
    """终点到了没有：`{end_at, reached, missing, product_status, publish_state, product_work_remaining, unknown, available_next, blueprint_id, blueprint, units, delivery?}`。

    `units` 逐个施工单位列身份、设计判定与各阶段结论；有一个没到，整单就没到——不拿其中一个的 PASS 当整单终点。
    阶段终点先用轻量原生事实判；都到了且 `settle` 时再核执行过的阶段物证仍新鲜，才认定到达。
    Story 起手观察时，在聚合判定中同步衔接当前需求的 Story 交付门（本地，不附加远端送审）与施工单位证据，并只读采集 `story-cli status --json`。
    """
    story_initiated = start_phase == "story"
    story_plan = is_story_to_plan(end_at, start_phase)
    state_json_path = root / features_dir / feature / "AR" / "story-src" / "state.json"
    native_without_story = (start_phase != "story" and not state_json_path.is_file())
    if native_without_story:
        product_status: dict[str, Any] = {
            "state": "unknown", "unknown": True, "available": False, "source": "native_outcome",
        }
        publish_state: dict[str, Any] = {"state": "not_applicable", "applicable": False, "status": None}
        product_work_remaining: dict[str, Any] = {
            "known": False, "unknown": True, "has_remaining": None, "reasons": ["native_outcome_pending"],
        }
        prod_unknown = True
    else:
        product_status, publish_state, product_work_remaining, prod_unknown = _summarize_product_facts(
            root, features_dir, feature, story_build,
        )

    def _finalize_native_without_story(reached_val: bool, missing_list: list[str], native_doc: dict | None = None) -> None:
        nonlocal product_status, product_work_remaining, prod_unknown
        if not native_without_story:
            return
        native_probs = list((native_doc or {}).get("problems") or [])
        if end_at["kind"] == "story" or native_probs:
            errs = native_probs or ["story_state_missing"]
            product_status = {
                "state": "unknown", "unknown": True, "available": False, "source": "native_outcome",
                "stage": label(end_at), "error": "; ".join(errs),
            }
            product_work_remaining = {"known": False, "unknown": True, "has_remaining": None, "reasons": errs}
            prod_unknown = True
        elif reached_val:
            product_status = {
                "state": "known", "unknown": False, "available": True, "source": "native_outcome",
                "stage": label(end_at), "outcome": "complete", "next": "done", "work_remaining": False,
            }
            product_work_remaining = {"known": True, "unknown": False, "has_remaining": False, "reasons": []}
            prod_unknown = False
        else:
            product_status = {
                "state": "known", "unknown": False, "available": True, "source": "native_outcome",
                "stage": label(end_at), "outcome": "action", "next": "continue", "work_remaining": True,
            }
            product_work_remaining = {
                "known": True, "unknown": False, "has_remaining": True, "reasons": list(missing_list),
            }
            prod_unknown = False
        facts["product_status"] = product_status
        facts["publish_state"] = publish_state
        facts["product_work_remaining"] = product_work_remaining
        facts["unknown"] = prod_unknown

    facts: dict[str, Any] = {
        "end_at": end_at,
        "reached": False,
        "missing": [],
        "blueprint_id": None,
        "blueprint": None,
        "units": [],
        "product_status": product_status,
        "publish_state": publish_state,
        "product_work_remaining": product_work_remaining,
        "unknown": prod_unknown,
    }
    if user_choice_evidence is not None:
        facts["user_choice_evidence"] = user_choice_evidence
    if end_at["kind"] == "story":
        ok, local_missing = story_delivery(root, features_dir, feature, story_build)
        missing = (
            story_submitted(root, features_dir, feature, system_dir, product_status=product_status, story_build=story_build)
            if (ok and end_at["delivery"] == "submitted")
            else list(local_missing)
        )
        reached = not missing
        _finalize_native_without_story(reached, missing)
        nxt = _build_neutral_next(
            end_at, reached=reached, unknown=prod_unknown,
            product_work_remaining=product_work_remaining, ok_story=ok,
        )
        facts.update(
            reached=reached, missing=missing,
            delivery={"ok": ok, "kind": end_at["delivery"]},
            available_next=nxt,
        )
        return facts
    story_missing: list[str] = []
    story_ok = False
    if story_initiated:
        story_ok, raw_story_missing = story_delivery(root, features_dir, feature, story_build)
        if story_plan:
            facts["story_plan_target"] = True
        facts["delivery"] = {"ok": story_ok, "kind": "local", "missing": list(raw_story_missing)}
        if not story_ok and end_at["kind"] != "blueprint":
            story_missing = [f"当前 Story 交付门未通过：{m}" for m in raw_story_missing]
    blueprint = blueprint_of(root, features_dir, feature, case)
    facts["blueprint_id"] = blueprint
    if not blueprint:
        missing = [
            "需求目录下还没有蓝图（blueprint/component-blueprint.yaml），Case 也没显式给 blueprint_id",
            *story_missing,
        ]
        _finalize_native_without_story(False, missing)
        facts["missing"] = missing
        facts["available_next"] = _build_neutral_next(
            end_at, reached=False, unknown=prod_unknown, product_work_remaining=product_work_remaining,
        )
        return facts
    phases = responsible_phases(end_at, start_phase) if end_at["kind"] == "phase" else ()
    ev_kw: dict[str, Any] = {
        "feature": feature,
        "story_initiated": story_initiated,
    }
    native = observe_native(root, blueprint, phases, **ev_kw)
    if settle and phases and _all_done(native, phases):
        native = observe_native(root, blueprint, phases, settle=True, **ev_kw)
    facts["blueprint"] = native.get("blueprint")
    missing = list(native.get("problems") or [])
    bp = native.get("blueprint") or {}
    if bp.get("status") != "ok":
        missing.append(f"蓝图 {blueprint} 原生读不过（{bp.get('status')}）：{'；'.join(bp.get('issues') or [])}")
    elif not bp.get("admitted"):
        missing.append(f"蓝图 {blueprint} 还没准入")
    elif end_at["kind"] == "blueprint" and bp.get("projection") != "valid":
        missing.append(f"蓝图 {blueprint} 的评审投影{'还没生成' if bp.get('projection') == 'missing' else '与当前这一版对不上'}")
    if end_at["kind"] != "blueprint" and bp.get("admitted"):
        if not native.get("units"):
            missing.append(f"蓝图 {blueprint} 还没有活动施工单位：设计准备没做完")
        for unit in native.get("units") or []:
            row = {"change_unit_id": unit["change_unit_id"], "feature_id": unit["feature_id"],
                   "feature_path": unit.get("feature_path"), "design": unit["design"]["verdict"], "phases": {}}
            if unit["design"]["verdict"] != "constructable":
                missing.append(f"施工单位 {unit['change_unit_id']} 设计判定为 {unit['design']['verdict']}"
                               f"（{'、'.join(unit['design']['issues']) or '无细项'}）")
            req_binding = unit.get("requirement_binding")
            if isinstance(req_binding, dict):
                row["requirement_binding"] = req_binding
                if req_binding.get("ok") is False:
                    for msg in req_binding.get("issues") or ["requirement 绑定校验失败"]:
                        missing.append(f"施工单位 {unit['change_unit_id']} 的 {msg}")
            scope = unit.get("scope") or {}
            if phases and scope.get("status") != "frozen":
                missing.append(f"施工单位 {unit['change_unit_id']} 的执行范围"
                               f"{'还没冻结' if scope.get('status') == 'not_frozen' else '读不出：' + str(scope.get('detail'))}")
            for phase in phases if scope.get("status") == "frozen" else ():
                state, why = unit_phase_state(phase, unit, story_plan=story_plan)
                row["phases"][phase] = {"state": state, "missing": why, "native": unit["phases"].get(phase)}
                if state == "open":
                    missing.append(f"施工单位 {unit['change_unit_id']} 的 {'；'.join(why)}")
            facts["units"].append(row)
    missing.extend(story_missing)
    reached = not missing
    _finalize_native_without_story(reached, missing, native)
    facts.update(
        reached=reached,
        missing=missing,
        available_next=_build_neutral_next(
            end_at, reached=reached, unknown=prod_unknown, product_work_remaining=product_work_remaining,
        ),
    )
    return facts


def _all_done(native: dict, phases: tuple[str, ...], *, story_plan: bool = False,
              expected_results: list[str] | tuple[str, ...] | None = None) -> bool:
    units = native.get("units") or []
    return bool(units) and all((u.get("scope") or {}).get("status") == "frozen"
                               and all(unit_phase_state(p, u, story_plan=story_plan, expected_results=expected_results)[0] in DONE for p in phases)
                               for u in units)


def first_open(facts: dict) -> tuple[str, str] | None:
    """第一个还没闭环的「施工单位, 阶段」——续话要指名它。"""
    for unit in facts.get("units") or []:
        for phase, row in unit["phases"].items():
            if row["state"] == "open":
                return unit["change_unit_id"], phase
    return None
