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
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from run_layout import bound_blueprint

HERE = Path(__file__).resolve().parent
KINDS = ("story", "blueprint", "design_handoff", "phase")
PHASES = ("spec", "plan", "coding", "review", "ut", "testing")
DELIVERIES = ("local", "submitted")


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
                   story_initiated: bool = False) -> dict:
    """蓝图、活动施工单位与各阶段的原生事实（只读）。`settle` 时另核执行过的阶段物证仍新鲜（认定到达用，较重）。
    起不来时如实报，不伪造「没有施工单位」。"""
    tmp_path: Path | None = None
    extra: list[str] = []
    try:
        if user_choice_evidence is not None:
            with tempfile.NamedTemporaryFile("w", suffix=".json", encoding="utf-8", delete=False) as tf:
                json.dump(user_choice_evidence, tf, ensure_ascii=False)
                tmp_path = Path(tf.name)
            extra.extend(["--user-choice-evidence", str(tmp_path)])
        if feature:
            extra.extend(["--feature", feature])
        if story_initiated:
            extra.append("--story-initiated")
        proc = subprocess.run(["node", str(HERE / "observe_target.mjs"), str(root), blueprint, ",".join(phases),
                               *(["--settle"] if settle else []),
                               *(["--story-plan"] if story_plan else []),
                               *extra],
                              capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=600)
    finally:
        if tmp_path is not None:
            tmp_path.unlink(missing_ok=True)
    if proc.returncode != 0:
        return {"blueprint_id": blueprint, "blueprint": None, "units": [],
                "problems": [f"原生观测没跑成（退出码 {proc.returncode}）：{proc.stderr.strip()[-600:]}"]}
    return json.loads(proc.stdout)


def blueprint_of(root: Path, features_dir: str, feature: str, case: dict | None = None) -> str | None:
    """需求关联的蓝图：Case 显式给的优先，其次是需求流程契约里的设计关联。"""
    explicit = str((case or {}).get("blueprint_id") or "").strip()
    return explicit or bound_blueprint(root / features_dir, feature)


def story_delivery(root: Path, features_dir: str, feature: str, story_build: str) -> tuple[bool, list[str]]:
    """需求交付：登记过成文，且只读交付门通过。门禁的原话就是缺口。"""
    flow = root / features_dir / feature / "AR" / "story-src" / "story-flow.json"
    try:
        status = json.loads(flow.read_text(encoding="utf-8")).get("status")
    except (OSError, ValueError):
        return False, ["需求流程契约还没有或读不出（AR/story-src/story-flow.json）"]
    if status not in ("story_written", "archived"):
        return False, [f"需求还没登记成文（流程状态 {status or '未知'}）"]
    proc = subprocess.run(["node", str(root / story_build), "check", "--deliver", "--feature", feature,
                           "--project-root", str(root)],
                          capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=600, cwd=str(root))
    if proc.returncode == 0:
        return True, []
    said = [line.strip() for line in (proc.stdout + proc.stderr).splitlines() if line.strip()]
    return False, said[:8] or [f"交付门没通过（退出码 {proc.returncode}）"]


def short_digest(data: bytes) -> str:
    """与流程契约发布记录同一口径（`flow/state.py` 的 short_digest）。"""
    return "sha256:" + hashlib.sha256(data).hexdigest()[:16]


def system_requirement(feature: str) -> bool:
    """与发布合同（`flow/state.py::system_requirement`）一致：只有 AR 开头的需求挂在需求系统上。"""
    return str(feature).startswith("AR")


def story_submitted(root: Path, features_dir: str, feature: str, system_dir: Path | None) -> list[str]:
    """当前这一版真实送审了没有：发布记录里这一次交付的每一件都要对上（Story 正文必有，
    设计参考附件在系统要求时必有，否则这一次交了才核）。只读，不替模型上传、不写任何文件。

    复用发布合同的系统身份（仅 AR 开头挂在需求系统上）与取材回执的布尔交付声明
    （`delivery_requirements.design_reference`）：本地非 AR 单、缺/坏取材回执、非布尔声明、
    必交缺附件、可选已交付但附件缺失/陈旧，或系统正文/副本/摘要对不上，都不算送到。
    """
    if not system_requirement(feature):
        return [f"{feature} 是本地需求（只有 AR 开头的需求挂在需求系统上）：送审终点只对系统单成立"]
    feature_root = root / features_dir / feature
    ar = feature_root / "AR"
    try:
        flow_doc = json.loads((ar / "story-src" / "story-flow.json").read_text(encoding="utf-8").lstrip("\ufeff"))
        if not isinstance(flow_doc, dict):
            return [f"流程契约 AR/story-src/story-flow.json 顶层不是 JSON 对象（读到 {type(flow_doc).__name__}）"]
        archived = flow_doc.get("archived") or {}
        if not isinstance(archived, dict):
            return ["流程契约里的发布记录 archived 不是对象：不算送到"]
        story_bytes = (ar / "story.md").read_bytes()
    except (OSError, ValueError) as exc:
        return [f"读不出流程契约或 AR/story.md（{exc}）"]
    if not archived:
        return ["流程契约里没有发布记录：当前这一版还没送审"]
    items = archived.get("items") or []
    if "AR-design.md" not in set(items):
        return [f"发布记录的交付项缺 Story 正文（{items}）：不算送到"]
    design = "design-review.md" in items
    current: dict[str, bytes] = {"Story": story_bytes}
    if design:
        try:
            current["设计参考"] = (feature_root / "blueprint" / "component-blueprint.review.md").read_bytes()
        except OSError as exc:
            return [f"发布记录包含设计参考附件，但读不出 blueprint/component-blueprint.review.md（{exc}）"]
    missing: list[str] = []
    # 复用发布合同（flow/publish.py::_selected）：读取失败与解析后形状校验分开，JSON null / 非对象 / 缺布尔声明均拒判
    try:
        receipt = json.loads((ar / "story-src" / "fetched.json").read_text(encoding="utf-8").lstrip("\ufeff"))
    except (OSError, ValueError) as exc:
        missing.append(f"取材回执 AR/story-src/fetched.json 读不出或损坏（{exc}）：无法核实需求系统交付要求，不算送到")
    else:
        if not isinstance(receipt, dict):
            missing.append(f"取材回执 AR/story-src/fetched.json 顶层不是 JSON 对象（读到 {type(receipt).__name__}）：无法核实需求系统交付要求，不算送到")
        else:
            req = receipt.get("delivery_requirements")
            if not isinstance(req, dict) or not isinstance(req.get("design_reference"), bool):
                missing.append("取材回执缺少合法布尔交付要求声明（delivery_requirements.design_reference）：无法核实是否必交设计参考附件，不算送到")
            elif req["design_reference"] is True and not design:
                missing.append("需求系统要求设计参考附件，发布记录的交付项里没有它：不算送到")
    published = feature_root / ".backups" / "published"
    for name, key, copy in (("Story", "story_digest", "story.md"),
                            *((("设计参考", "design_review_digest", "design-review.md"),) if design else ())):
        if archived.get(key) != short_digest(current[name]):
            missing.append(f"发布记录里的 {name} 是 {archived.get(key)}，当前是 {short_digest(current[name])}：送审的不是当前这一版")
        try:
            same = (published / copy).read_bytes() == current[name]
        except OSError:
            same = False
        if not same:
            missing.append(f"已发布副本 .backups/published/{copy} 不是当前 {name}")
    if missing:
        return missing
    if system_dir is None:
        return ["没有需求系统（STORY_REQUIREMENT_SYSTEM_DIR 未设）：送审终点只对系统单成立"]
    ticket = system_dir / feature
    for name, rel, label in (("Story", "design.md", "正文"),
                             *((("设计参考", "attachments/design-review.md", "设计参考附件"),) if design else ())):
        try:
            remote = (ticket / rel).read_bytes()
        except OSError:
            missing.append(f"需求系统上没有这张单的{label}（{rel}）")
            continue
        if remote != current[name]:
            missing.append(f"需求系统上的{label}（{rel}）与当前 {name} 不同：归档没有送到")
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
    """逐施工单位逐阶段判据：当段交付选择给出 expected_results 时逐阶段对称校验获准正文；
    未传选择证据时保持既有分流（泛用请求走原 `phase_state`，Story→Plan 校验 plan.md 与已签 verifier）。"""
    native_phase = (unit.get("phases") or {}).get(phase) or {}
    state, why = phase_state(phase, native_phase)
    if expected_results is not None:
        target_doc = {"spec": "spec.md", "plan": "plan.md"}.get(phase)
        if not target_doc or target_doc not in {Path(str(x)).name for x in expected_results}:
            return state, why
        extra: list[str] = []
        scope = unit.get("scope") or {}
        requested = list(scope.get("requested_results") or [])
        if not any(Path(str(item)).name == target_doc for item in requested):
            extra.append(f"冻结范围 requested_results 未包含 {target_doc}（当前：{requested}）")
        kind = native_phase.get("kind")
        if kind in ("not_applicable", "not_in_scope"):
            extra.append(f"{phase} 为 {kind}，不能满足显式授权正文 {target_doc}")
        elif kind == "satisfied" and native_phase.get("proof_kind") != "evidence":
            extra.append(f"{phase} 仅有定义输入复用，缺少已核验 {target_doc} 的原生阶段证据与 closure")
        art = native_phase.get("artifact") or {}
        if not (art.get("exists") and art.get("non_empty")):
            extra.append(f"{phase} 正文 {art.get('path') or f'{phase}/{target_doc}'} 缺失或为空")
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
                    extra.append(f"{phase} 复用正文的原生 summary/closure 未通过或未闭合")
        combined = [*why, *extra]
        if combined:
            return "open", combined
        if kind == "satisfied":
            return "reused", []
        if state != "closed":
            return "open", [f"{phase} 结论为 {state}，未作为本请求阶段正式执行并收口"]
        return "closed", []
    if not story_plan:
        return state, why
    if phase == "spec":
        if state == "not_in_scope":
            return "open", ["spec 不在冻结执行链，且没有原生合法复用或明确不适用声明"]
        return state, why
    if phase != "plan":
        return state, why
    extra = []
    scope = unit.get("scope") or {}
    chain = list(scope.get("phase_chain") or [])
    if "plan" not in chain:
        extra.append(f"plan 不在冻结执行链 phase_chain（{chain}）中，未请求可执行 Plan")
    requested = list(scope.get("requested_results") or [])
    if not any(Path(str(item)).name == "plan.md" for item in requested):
        extra.append(f"冻结范围 requested_results 未包含 plan.md（当前：{requested}）")
    art = native_phase.get("artifact") or {}
    if not (art.get("exists") and art.get("non_empty")):
        extra.append(f"Plan 正文 {art.get('path') or 'plan/plan.md'} 缺失或为空")
    if native_phase.get("kind") == "executed":
        verifier = native_phase.get("verifier")
        if not isinstance(verifier, dict) or not verifier.get("ok"):
            extra.append(str((verifier or {}).get("message")
                             or "plan 缺少有效已签阶段 verifier 证据（request/subject/material/PASS 报告）"))
    combined = [*why, *extra]
    if combined:
        return "open", combined
    if state != "closed":
        return "open", [f"plan 结论为 {state}，未作为本请求阶段正式执行并收口"]
    return "closed", []


def observe(root: Path, features_dir: str, feature: str, end_at: dict, *, case: dict | None,
            story_build: str, start_phase: str = "story", settle: bool = True,
            system_dir: Path | None = None,
            user_choice_evidence: dict | None = None) -> dict:
    """终点到了没有：`{end_at, reached, missing, blueprint_id, blueprint, units, delivery?}`。

    `units` 逐个施工单位列身份、设计判定与各阶段结论；有一个没到，整单就没到——不拿其中一个的 PASS 当整单终点。
    阶段终点先用轻量原生事实判；都到了且 `settle` 时再核执行过的阶段物证仍新鲜，才认定到达。
    Story 起手到 `phase:plan` 时，在同一聚合判定中同时核对当前需求的 Story 交付门（本地，不附加远端送审）
    与每个活动施工单位的可交开发 Plan 证据。
    """
    story_plan = is_story_to_plan(end_at, start_phase)
    facts: dict[str, Any] = {"end_at": end_at, "reached": False, "missing": [], "blueprint_id": None,
                             "blueprint": None, "units": []}
    if user_choice_evidence is not None:
        facts["user_choice_evidence"] = user_choice_evidence
    if end_at["kind"] == "story":
        ok, missing = story_delivery(root, features_dir, feature, story_build)
        if ok and end_at["delivery"] == "submitted":
            missing = story_submitted(root, features_dir, feature, system_dir)
        facts.update(reached=not missing, missing=missing, delivery={"ok": ok, "kind": end_at["delivery"]})
        return facts
    story_missing: list[str] = []
    story_ok = False
    raw_story_missing: list[str] = []
    if story_plan:
        story_ok, raw_story_missing = story_delivery(root, features_dir, feature, story_build)
        facts["story_plan_target"] = True
        facts["delivery"] = {"ok": story_ok, "kind": "local", "missing": list(raw_story_missing)}
        if not story_ok:
            story_missing = [f"当前 Story 交付门未通过：{m}" for m in raw_story_missing]
    blueprint = blueprint_of(root, features_dir, feature, case)
    facts["blueprint_id"] = blueprint
    if not blueprint:
        facts["missing"] = ["需求目录下还没有蓝图（blueprint/component-blueprint.yaml），Case 也没显式给 blueprint_id",
                            *story_missing]
        return facts
    phases = responsible_phases(end_at, start_phase) if end_at["kind"] == "phase" else ()
    story_initiated = start_phase == "story"
    ev_kw: dict[str, Any] = {"feature": feature, "story_initiated": story_initiated}
    if user_choice_evidence is not None:
        ev_kw["user_choice_evidence"] = user_choice_evidence
    native = observe_native(root, blueprint, phases, story_plan=story_plan, **ev_kw)
    selection = native.get("delivery_selection")
    if isinstance(selection, dict):
        facts["delivery_selection"] = selection
    selected_id = selection.get("option_id") if isinstance(selection, dict) and selection.get("status") == "determined" else None
    if selected_id == "submit":
        if not story_plan:
            story_ok, raw_story_missing = story_delivery(root, features_dir, feature, story_build)
        sub_missing = story_submitted(root, features_dir, feature, system_dir) if story_ok else []
        facts["delivery"] = {"ok": story_ok and not sub_missing, "kind": "submitted",
                             "missing": [*raw_story_missing, *sub_missing]}
        facts["blueprint"] = native.get("blueprint")
        missing = [*list(native.get("problems") or []),
                   *([f"当前 Story 交付门未通过：{m}" for m in raw_story_missing] if not story_ok else []),
                   *sub_missing]
        facts.update(reached=not missing, missing=missing)
        return facts
    expected_results = (list(selection.get("expected_results") or [])
                        if isinstance(selection, dict) and selection.get("status") == "determined" else None)
    if settle and phases and _all_done(native, phases, story_plan=story_plan, expected_results=expected_results):
        native = observe_native(root, blueprint, phases, settle=True, story_plan=story_plan, **ev_kw)
        if isinstance(native.get("delivery_selection"), dict):
            facts["delivery_selection"] = native["delivery_selection"]
    facts["blueprint"] = native.get("blueprint")
    missing: list[str] = list(native.get("problems") or [])
    if isinstance(selection, dict) and selection.get("status") == "undetermined":
        facts["scope_undetermined"] = True
        missing.append(f"范围未定：{selection.get('reason') or '无法确定唯一交付范围'}")
    elif end_at["kind"] == "phase" and selected_id in ("pause", "design_handoff"):
        missing.append(f"交付选择为「{selection.get('label') or selected_id}」，尚未推进到观察终点 {label(end_at)}")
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
                state, why = unit_phase_state(phase, unit, story_plan=story_plan, expected_results=expected_results)
                row["phases"][phase] = {"state": state, "missing": why, "native": unit["phases"].get(phase)}
                if state == "open":
                    missing.append(f"施工单位 {unit['change_unit_id']} 的 {'；'.join(why)}")
            facts["units"].append(row)
    missing.extend(story_missing)
    facts.update(reached=not missing, missing=missing)
    return facts


def _all_done(native: dict, phases: tuple[str, ...], *, story_plan: bool = False,
              expected_results: list[str] | tuple[str, ...] | None = None) -> bool:
    if (native.get("delivery_selection") or {}).get("status") == "undetermined":
        return False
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
