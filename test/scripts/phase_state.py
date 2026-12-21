"""一次运行走到哪了 —— 从 Maison 3.1 原生终点观测只读推出，脱离旧 `AR/story-src/state.json`。

进度依次为：`intake` → `source_acquired` → `blueprint` → `design_handoff` → `construction` → `completed`。
全部只读自 `state["closure"]`（`end_target.observe` 的结果）与原生目录存在性，零写盘。
"""
from __future__ import annotations

import time
from pathlib import Path
from typing import Any

from end_target import PHASES

PHASE_ORDER = PHASES
ALL_PHASES = ("intake", "source_acquired", "blueprint", "design_handoff", "construction", "completed")
_LEGACY_RANK_ALIAS = {
    "story": "source_acquired",
    "spec": "blueprint",
    "plan": "design_handoff",
    "coding": "construction",
    "review": "construction",
    "ut": "construction",
    "testing": "construction",
}


def phase_rank(phase: object) -> int:
    key = str(phase or "").strip()
    mapped = _LEGACY_RANK_ALIAS.get(key, key)
    try:
        return ALL_PHASES.index(mapped)
    except ValueError:
        return -1


def _story_file_candidates(workspace: Path, feature: str, closure: dict[str, Any]) -> list[Path]:
    """实际根优先：先取本次同单原生出版声明的 document / output_root，缺席才回退默认 doc/features/<feature>/AR/story.md。"""
    candidates: list[Path] = []
    for source in (closure.get("delivery"), closure.get("publish_state")):
        if not isinstance(source, dict):
            continue
        doc_rel = source.get("story_path") or source.get("document")
        if isinstance(doc_rel, str) and doc_rel.strip():
            candidates.append(workspace / doc_rel.strip())
        out_root = source.get("output_root")
        if isinstance(out_root, str) and out_root.strip():
            candidates.append(workspace / out_root.strip() / "AR" / "story.md")
    candidates.append(workspace / "doc/features" / feature / "AR" / "story.md")
    seen: set[str] = set()
    unique: list[Path] = []
    for cand in candidates:
        key = str(cand)
        if key not in seen:
            seen.add(key)
            unique.append(cand)
    return unique


def _has_local_story(workspace: Path, feature: str, closure: dict[str, Any] | None = None) -> bool:
    for story_file in _story_file_candidates(workspace, feature, closure or {}):
        try:
            if story_file.is_file() and bool(story_file.read_text(encoding="utf-8", errors="replace").strip()):
                return True
        except OSError:
            continue
    return False


def _has_official_story_receipt(closure: dict[str, Any] | None) -> bool:
    """正式时点只认同一请求、同版原生接收结果（绝不凭本地非空草稿文件写 story_done_at）。"""
    if not isinstance(closure, dict):
        return False
    delivery = closure.get("delivery")
    if isinstance(delivery, dict) and delivery.get("native_accepted") is True:
        if delivery.get("review_required") is True:
            return delivery.get("review_verified") is True
        return True
    pub = closure.get("publish_state")
    if isinstance(pub, dict) and pub.get("state") == "known":
        if pub.get("complete") is True and pub.get("required") is True:
            if pub.get("review_required") is True:
                return pub.get("review_verified") is True
            return True
        if pub.get("status") in ("local", "archived") and pub.get("review_required") is not True:
            return True
    dp = closure.get("delivery_projection")
    if isinstance(dp, dict) and isinstance(dp.get("publication"), dict):
        dp_pub = dp["publication"]
        if dp_pub.get("status") in ("local", "archived") and dp_pub.get("complete", True) is not False:
            return True
    return False


def _stage(workspace: Path, feature: str, closure: dict) -> str:
    endpoint = closure.get("end_at")
    if (endpoint.get("kind") if isinstance(endpoint, dict) else endpoint) == "source_only":
        return "source_acquired" if closure.get("target_closed", closure.get("reached")) else "intake"
    if closure.get("engineering_completed") is True:
        return "completed"
    dp = closure.get("delivery_projection") or {}
    stage = dp.get("stage")
    if stage in ("construction", "scope") or dp.get("kind") == "goal_run":
        return "construction"
    if stage == "decompose":
        return "design_handoff"
    if stage in ("discovery", "blueprint", "design"):
        return "blueprint"

    units = closure.get("units") or []
    if units:
        if any(u.get("design") != "constructable" for u in units):
            return "design_handoff"
        has_work = any(
            (u.get("scope") or {}).get("status") == "frozen"
            or bool(u.get("work_unit_evidence"))
            or bool(u.get("phases"))
            for u in units
        )
        return "construction" if has_work else "design_handoff"

    bp = closure.get("blueprint") if isinstance(closure.get("blueprint"), dict) else {}
    if bp.get("admitted"):
        return "design_handoff"
    if bp.get("status") == "ok" or (workspace / "doc/features" / feature / "blueprint" / "component-blueprint.yaml").is_file():
        return "blueprint"

    mat = closure.get("materials") if isinstance(closure.get("materials"), dict) else {}
    if mat.get("has_batch"):
        return "source_acquired"
    return "intake"


def derive_phase_state(
    workspace: Path,
    feature: str,
    state: dict[str, Any],
    *,
    observed_at: str | None = None,
) -> dict[str, Any]:
    """`current_phase` 是当前 3.1 观测进度，`highest_phase_reached` 是到达过的最远进度（只读，不读旧 state.json）。"""
    observed = observed_at or time.strftime("%Y-%m-%d %H:%M:%S")
    current = _stage(workspace, feature, state.get("closure") or {})
    previous = str(state.get("current_phase") or "")
    prev_highest = str(state.get("highest_phase_reached") or "intake")
    if phase_rank(prev_highest) < 0:
        prev_highest = "intake"
    highest = max([prev_highest, current], key=phase_rank)
    result: dict[str, Any] = {
        "current_phase": current,
        "highest_phase_reached": highest,
        "phase_source": "native_3_1_observation",
        "phase_observed_at": state.get("phase_observed_at") if previous == current and state.get("phase_observed_at") else observed,
        "last_phase": current,
    }
    closure = state.get("closure") or {}
    # 区分「首次观察到非空草稿」与「正式同单原生接收」两个时钟；旧记录已写入的 story_done_at 保留原值。
    if state.get("story_draft_seen_at"):
        result["story_draft_seen_at"] = state["story_draft_seen_at"]
    elif _has_local_story(workspace, feature, closure):
        result["story_draft_seen_at"] = observed

    if state.get("story_done_at"):
        result["story_done_at"] = state["story_done_at"]
    elif _has_official_story_receipt(closure):
        result["story_done_at"] = observed
    return result
