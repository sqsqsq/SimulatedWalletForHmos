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


def _has_local_story(workspace: Path, feature: str) -> bool:
    story_file = workspace / "doc/features" / feature / "AR" / "story.md"
    try:
        return story_file.is_file() and bool(story_file.read_text(encoding="utf-8", errors="replace").strip())
    except OSError:
        return False


def _stage(workspace: Path, feature: str, closure: dict) -> str:
    dp = closure.get("delivery_projection") if isinstance(closure.get("delivery_projection"), dict) else None
    if isinstance(dp, dict):
        kind = str(dp.get("kind") or "")
        if kind == "initial_design_delivery":
            if dp.get("complete") is True and dp.get("status") == "COMPLETED" and dp.get("next_action") == "delivery_completed":
                return "completed"
            stage = str(dp.get("stage") or "")
            if stage in ("construction", "scope"):
                return "construction"
            if stage == "decompose":
                return "design_handoff"
            if stage in ("discovery", "blueprint", "design"):
                return "blueprint"
        elif kind == "goal_run":
            if dp.get("complete") is True and dp.get("status") in ("COMPLETED", "CHAIN_SLICE_COMPLETED"):
                return "completed"
            return "construction"

    if closure.get("target_closed") is True and str(closure.get("end_at") or "") == "delivery":
        return "completed"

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
    fdir = workspace / "doc/features" / feature
    if (fdir / "AR" / "story-src" / "materials.json").is_file() or (fdir / "AR" / "story-src" / "fetched.json").is_file():
        return "source_acquired"
    inbox = fdir / "inbox"
    if inbox.is_dir() and any(
        p.is_file() and not p.name.startswith(".") and p.name.lower() != "readme.md"
        for p in inbox.rglob("*")
    ):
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
    if state.get("story_done_at"):
        result["story_done_at"] = state["story_done_at"]
    elif _has_local_story(workspace, feature):
        result["story_done_at"] = observed
    return result
