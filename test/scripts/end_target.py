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


def story_submitted(root: Path, features_dir: str, feature: str, system_dir: Path | None) -> list[str]:
    """当前这一版真实送审了没有（schema: 1 state.json + fetched.json + publish.json + .backups/published + 系统目录）。只读。"""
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

    try:
        pub = json.loads((ar / "story-src" / "publish.json").read_text(encoding="utf-8").lstrip("\ufeff"))
    except (OSError, ValueError) as exc:
        return [f"缺少或读不出发布回执 AR/story-src/publish.json（{exc}）：当前这一版还没送审"]
    if not isinstance(pub, dict) or pub.get("schema") != 1 or not isinstance(pub.get("archive"), dict):
        return ["AR/story-src/publish.json 格式损坏或缺少 archive 对象：不算送到"]
    arch = pub["archive"]
    if not arch.get("completed_at"):
        return ["publish.json archive.completed_at 为空：本次发布未全部读回确认"]
    if arch.get("registered_story_sha256") != story_reg["story_sha256"]:
        return ["publish.json 登记摘要与 state.story 不一致：送审的不是当前这一版"]
    rest = pub.get("restore")
    if isinstance(rest, dict) and rest.get("completed_at") and rest.get("archive_id") == arch.get("id"):
        return ["本次归档已执行远端恢复（publish.json restore.completed_at），不算当前已送审"]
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

    if missing:
        return missing
    if system_dir is None:
        return ["没有需求系统（STORY_REQUIREMENT_SYSTEM_DIR 未设）：送审终点只对系统单成立"]
    ticket = system_dir / feature
    for item_key, remote_rel, label in (
        ("AR-design.md", "design.md", "正文"),
        *((("design-review.md", "attachments/design-review.md", "设计参考附件"),) if design else ()),
    ):
        try:
            remote = (ticket / remote_rel).read_bytes()
        except OSError:
            missing.append(f"需求系统上没有这张单的{label}（{remote_rel}）")
            continue
        if remote != current[item_key]:
            missing.append(f"需求系统上的{label}（{remote_rel}）与当前文件不同：归档没有送到")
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


def _evaluate_authorized_outcome(
    end_at: dict, *, selection: dict | None, native: dict, blueprint: str,
    story_err: list[str], phases: tuple[str, ...], story_plan: bool,
    endpoint_missing: list[str],
) -> dict[str, Any]:
    if not isinstance(selection, dict):
        return {
            "status": "met" if not endpoint_missing else "pending",
            "option_id": "design_handoff" if end_at["kind"] == "design_handoff" else None,
            "label": label(end_at),
            "phases": list(phases),
            "expected_results": [],
            "missing": list(endpoint_missing),
        }
    if selection.get("status") == "undetermined":
        reason = str(selection.get("reason") or "无法确定唯一交付范围")
        return {
            "status": "undetermined",
            "option_id": None,
            "label": None,
            "phases": [],
            "expected_results": [],
            "reason": reason,
            "missing": [f"范围未定：{reason}"],
        }
    opt_id = selection.get("option_id")
    opt_label = selection.get("label") or opt_id
    auth_phases = list(selection.get("phases") or [])
    auth_results = list(selection.get("expected_results") or [])
    auth_missing: list[str] = [*list(native.get("problems") or []), *story_err]
    if opt_id == "pause":
        pass
    else:
        bp = native.get("blueprint") or {}
        units = native.get("units") or []
        auth_missing.extend(_unit_design_and_binding_issues(bp, units, blueprint, include_units=True))
        if opt_id != "design_handoff" and bp.get("status") == "ok" and bp.get("admitted") and auth_phases:
            for unit in units:
                scope = unit.get("scope") or {}
                if scope.get("status") != "frozen":
                    auth_missing.append(
                        f"施工单位 {unit['change_unit_id']} 的执行范围"
                        f"{'还没冻结' if scope.get('status') == 'not_frozen' else '读不出：' + str(scope.get('detail'))}"
                    )
                    continue
                for phase in auth_phases:
                    state, why = unit_phase_state(phase, unit, story_plan=False, expected_results=auth_results)
                    if state == "open":
                        auth_missing.append(f"施工单位 {unit['change_unit_id']} 的 {'；'.join(why)}")
    return {
        "status": "met" if not auth_missing else "pending",
        "option_id": opt_id,
        "label": opt_label,
        "phases": auth_phases,
        "expected_results": auth_results,
        "missing": auth_missing,
    }


def _build_available_next(end_at: dict, *, reached: bool, authorized_outcome: dict) -> list[dict[str, str]]:
    if reached:
        return []
    status = authorized_outcome.get("status")
    if status == "undetermined":
        return [
            {"action": "clarify_delivery_decision", "label": "经 reply 明确交付范围裁定"},
        ]
    opt_id = authorized_outcome.get("option_id")
    opt_label = authorized_outcome.get("label") or opt_id or label(end_at)
    if status == "met":
        if opt_id in ("submit", "pause", "design_handoff"):
            return [
                {"action": "advance_to_end_at", "label": f"当前已完成「{opt_label}」，如仍需到达 {label(end_at)} 可按需选定方案继续推进"},
                {"action": "conclude_by_host", "label": f"已兑现当前交付选择「{opt_label}」，可由宿主收工"},
            ]
        return [
            {"action": "advance_to_end_at", "label": f"当前已兑现授权阶段 {authorized_outcome.get('phases') or []}，如仍需到达 {label(end_at)} 可继续推进剩余阶段"},
            {"action": "conclude_by_host", "label": f"已兑现当前授权成果「{opt_label}」，可由宿主收工"},
        ]
    if opt_id == "submit":
        return [
            {"action": "complete_submit", "label": "补齐 Story 交付门与需求系统送审读回"},
            {"action": "advance_to_end_at", "label": f"或按需选定方案推进到 {label(end_at)}"},
        ]
    return [
        {"action": "continue_authorized_work", "label": f"补齐当前缺项以兑现「{opt_label}」"},
    ]


def _installed_delivery_options(root: Path) -> list[dict] | None:
    for rel in (
        Path("doc/extensions/devops/base/skills/story/contracts/story-chapters.json"),
        Path("doc/extensions/base/skills/story/contracts/story-chapters.json"),
    ):
        p = root / rel
        if p.is_file():
            try:
                opts = json.loads(p.read_text(encoding="utf-8")).get("delivery_options")
                if isinstance(opts, list) and opts:
                    return [o for o in opts if isinstance(o, dict)]
            except (OSError, UnicodeDecodeError, ValueError):
                return None
    return None


def _prompt_menu_mismatch(prompt_text: Any, opt: dict, all_options: list[dict],
                          prod_ans_options: Any = None) -> str | None:
    """当提示文本明确列出多个合同选项且不含登记选择时，判定提示与登记来源不一致（如 turn 4 展示两项却登记第三项）。"""
    opt_id = str(opt.get("id") or "").strip()
    opt_label = str(opt.get("label") or "").strip()
    if isinstance(prod_ans_options, list) and prod_ans_options:
        keys = {str(o.get("key") if isinstance(o, dict) else o).strip() for o in prod_ans_options if o}
        if keys and opt_id not in keys:
            return f"产品答案选项 {sorted(keys)} 与登记「{opt_id}」不一致"
    if isinstance(prompt_text, str) and prompt_text.strip():
        shown = [
            str(o.get("label") or o.get("id") or "")
            for o in all_options
            if isinstance(o, dict) and (
                (o.get("label") and str(o["label"]) in prompt_text)
                or (o.get("id") and re.search(rf"(?<![A-Za-z0-9_]){re.escape(str(o['id']))}(?![A-Za-z0-9_])", prompt_text))
            )
        ]
        if len(shown) >= 2:
            has_selected = (opt_label and opt_label in prompt_text) or (
                opt_id and re.search(rf"(?<![A-Za-z0-9_]){re.escape(opt_id)}(?![A-Za-z0-9_])", prompt_text) is not None
            )
            if not has_selected:
                return f"提示展示选项 {'/'.join(shown)} 与登记选择「{opt_label or opt_id}」不一致"
    return None


def _resolve_delivery_selection(root: Path, features_dir: str, feature: str,
                                user_choice_evidence: dict | None) -> dict | None:
    """统一交付选择真源：只认产品 `state.json` 的 `delivery-target` 回答（与当次 basis/选项核对）或未经操作篡改的正式授权，不把主持单方标注或初稿文本当产品已确认选择。"""
    def fail(source: str, reason: str, **extra: Any) -> dict:
        return {
            "status": "undetermined", "option_id": None, "label": None,
            "phases": [], "expected_results": [], "source": source, "reason": reason, **extra,
        }

    if isinstance(user_choice_evidence, dict) and user_choice_evidence.get("replies_status") == "unknown":
        return fail("none", "同段答复存在归属未知项，范围未定")

    options = _installed_delivery_options(root)
    if not options:
        return fail("none", "未找到已安装的交付选项合同") if user_choice_evidence is not None else None
    remote = system_requirement(feature)
    active = [o for o in options if remote or not o.get("remote_only")]

    # 1) 读取产品权威 state.json（以 answers['delivery-target'] 为先，拒绝恢复态 'restored' 或无凭覆盖）
    st: dict[str, Any] | None = None
    state_path = root / features_dir / feature / "AR" / "story-src" / "state.json"
    if state_path.is_file():
        try:
            loaded = json.loads(state_path.read_text(encoding="utf-8").lstrip("\ufeff"))
            if isinstance(loaded, dict):
                st = loaded
        except (OSError, UnicodeDecodeError, ValueError):
            st = None
    prod_ans = None
    prod_choice = ""
    prod_del = st.get("delivery") if isinstance(st, dict) and isinstance(st.get("delivery"), dict) else None
    if isinstance(st, dict):
        prod_ans = next(
            (a for a in reversed(st.get("answers") or [])
             if isinstance(a, dict) and a.get("id") == "delivery-target"),
            None,
        )
        ans_choice = str((prod_ans or {}).get("choice") or "").strip()
        del_target = str((prod_del or {}).get("target") or (prod_del or {}).get("decision") or "").strip()
        if del_target == "restored":
            del_target = ""
        if ans_choice and del_target and ans_choice != del_target:
            return fail("product_state", f"来源不一致：产品问答登记「{ans_choice}」与 st.delivery「{del_target}」冲突")
        story_sha = (st.get("story") or {}).get("story_sha256") if isinstance(st.get("story"), dict) else None
        expected_basis = (
            hashlib.sha256(json.dumps({
                "feature": feature,
                "source": "system" if remote else "local",
                "story_sha256": story_sha,
                "option_ids": [o["id"] for o in active],
            }, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")).hexdigest()
            if story_sha else None
        )
        if prod_ans and prod_ans.get("basis") and expected_basis and str(prod_ans.get("basis")) != expected_basis:
            return fail("product_state", f"产品交付问答基线已失效（basis={prod_ans.get('basis')} != {expected_basis}）")
        if prod_del and story_sha:
            del_sha = prod_del.get("story_sha256")
            del_basis = prod_del.get("basis")
            if del_sha and str(del_sha) != str(story_sha):
                return fail("product_state", f"产品交付登记 story_sha256 已失效（{del_sha} != {story_sha}）")
            if del_basis and expected_basis and str(del_basis) != expected_basis:
                return fail("product_state", f"产品交付登记基线已失效（basis={del_basis} != {expected_basis}）")
        prod_choice = ans_choice or del_target

    hdd = (user_choice_evidence.get("host_delivery_decision")
           if isinstance(user_choice_evidence, dict) and isinstance(user_choice_evidence.get("host_delivery_decision"), dict)
           else None)
    replies = (user_choice_evidence.get("replies")
               if isinstance(user_choice_evidence, dict) and isinstance(user_choice_evidence.get("replies"), list)
               else [])

    if prod_choice:
        opt = next((o for o in active if o.get("id") == prod_choice), None)
        if opt is None:
            return fail("product_state", f"产品交付选择「{prod_choice}」不在当前可用合同选项中")
        if hdd is not None:
            if hdd.get("status") == "undetermined":
                return fail("product_state",
                            f"来源不一致：产品已登记「{opt.get('label') or opt['id']}」，但主持登记为未定（{hdd.get('reason') or ''}）")
            hdd_opt = str(hdd.get("option_id") or "").strip()
            if hdd_opt and hdd_opt != opt["id"]:
                return fail("product_state",
                            f"来源不一致：产品已登记「{opt['id']}」，但主持登记为「{hdd_opt}」")
            mismatch = _prompt_menu_mismatch(
                hdd.get("prompt"), opt, options,
                prod_ans.get("options") if isinstance(prod_ans, dict) else None,
            )
            if mismatch:
                return fail("host_delivery_decision", f"来源不一致：{mismatch}",
                            **({k: hdd[k] for k in ("prompt", "text") if hdd.get(k) is not None}))
        elif isinstance(prod_ans, dict) and isinstance(prod_ans.get("options"), list):
            mismatch = _prompt_menu_mismatch(None, opt, options, prod_ans.get("options"))
            if mismatch:
                return fail("product_state", f"来源不一致：{mismatch}")
        return {
            "status": "determined",
            "option_id": opt["id"],
            "label": opt.get("label"),
            "phases": list(opt.get("phases") or []),
            "expected_results": list(opt.get("expected_results") or []),
            "source": "product_state",
        }

    if user_choice_evidence is None:
        return None

    if hdd is not None:
        verbatim: dict[str, Any] = {}
        if hdd.get("prompt") is not None:
            verbatim["prompt"] = hdd["prompt"]
        if hdd.get("text") is not None:
            verbatim["text"] = str(hdd["text"])
        if hdd.get("status") == "undetermined":
            return fail(str(hdd.get("source") or "host_delivery_decision"),
                        str(hdd.get("reason") or "主持核定交付范围未定"), **verbatim)
        opt = next((o for o in active if o.get("id") == hdd.get("option_id")), None)
        if opt is None:
            return fail("host_delivery_decision",
                        f"主持交付裁定 option_id「{hdd.get('option_id') or ''}」不在当前可用合同选项中", **verbatim)
        mismatch = _prompt_menu_mismatch(hdd.get("prompt"), opt, options)
        if mismatch:
            return fail("host_delivery_decision", f"来源不一致：{mismatch}", **verbatim)
        return fail("host_delivery_decision",
                    f"仅主持标注「{opt.get('label') or opt['id']}」，产品尚未收到并登记交付选择",
                    **verbatim)

    single_init = (
        user_choice_evidence["initial_requests"][0]
        if user_choice_evidence.get("initial_request_status") == "ok"
        and isinstance(user_choice_evidence.get("initial_requests"), list)
        and len(user_choice_evidence["initial_requests"]) == 1
        and isinstance(user_choice_evidence["initial_requests"][0], dict)
        else None
    )
    last_reply = next((r for r in reversed(replies) if isinstance(r, dict)), None)
    if last_reply is not None:
        src, raw_prompt, raw_text, why = "reply", last_reply.get("prompt"), last_reply.get("text"), "缺少产品交付登记，不能从答复正文自动认定交付选择"
    elif single_init is not None:
        src, raw_prompt, raw_text, why = "initial_request", None, single_init.get("text"), "缺少产品交付登记，初始请求文本不替代产品问答确认"
    else:
        src, raw_prompt, raw_text, why = "none", None, None, "缺少可核实的产品交付登记或交付选择证据"
    extra: dict[str, Any] = {}
    if raw_prompt is not None:
        extra["prompt"] = raw_prompt
    if raw_text is not None:
        extra["text"] = str(raw_text)
    return fail(src, why, **extra)


def _submit_outcome(
    root: Path, features_dir: str, feature: str, story_build: str, system_dir: Path | None,
    *, story_ok: bool, raw_story_missing: list[str], selection: dict | None,
    native_problems: list[str] = (),
) -> tuple[dict, dict, list[str]]:
    if story_ok is False and not raw_story_missing:
        story_ok, raw_story_missing = story_delivery(root, features_dir, feature, story_build)
    sub_missing = story_submitted(root, features_dir, feature, system_dir) if story_ok else []
    delivery = {"ok": story_ok and not sub_missing, "kind": "submitted",
                "missing": [*raw_story_missing, *sub_missing]}
    submit_missing = [*native_problems,
                      *([f"当前 Story 交付门未通过：{m}" for m in raw_story_missing] if not story_ok else []),
                      *sub_missing]
    auth = {
        "status": "met" if not submit_missing else "pending",
        "option_id": "submit",
        "label": (selection.get("label") if isinstance(selection, dict) else None) or "送审",
        "phases": [],
        "expected_results": [],
        "missing": submit_missing,
    }
    return delivery, auth, submit_missing


def observe(root: Path, features_dir: str, feature: str, end_at: dict, *, case: dict | None,
            story_build: str, start_phase: str = "story", settle: bool = True,
            system_dir: Path | None = None,
            user_choice_evidence: dict | None = None) -> dict:
    """终点到了没有：`{end_at, reached, missing, authorized_outcome, available_next, blueprint_id, blueprint, units, delivery?}`。

    `units` 逐个施工单位列身份、设计判定与各阶段结论；有一个没到，整单就没到——不拿其中一个的 PASS 当整单终点。
    阶段终点先用轻量原生事实判；都到了且 `settle` 时再核执行过的阶段物证仍新鲜，才认定到达。
    Story 起手观察时，在聚合判定中同步衔接当前需求的 Story 交付门（本地，不附加远端送审）与施工单位证据。
    """
    story_initiated = start_phase == "story"
    story_plan = is_story_to_plan(end_at, start_phase)
    facts: dict[str, Any] = {"end_at": end_at, "reached": False, "missing": [], "blueprint_id": None,
                             "blueprint": None, "units": []}
    if user_choice_evidence is not None:
        facts["user_choice_evidence"] = user_choice_evidence
    if end_at["kind"] == "story":
        ok, local_missing = story_delivery(root, features_dir, feature, story_build)
        missing = story_submitted(root, features_dir, feature, system_dir) if (ok and end_at["delivery"] == "submitted") else list(local_missing)
        reached = not missing
        selection = _resolve_delivery_selection(root, features_dir, feature, user_choice_evidence)
        has_host_override = isinstance(user_choice_evidence, dict) and isinstance(user_choice_evidence.get("host_delivery_decision"), dict)
        selected_id = selection.get("option_id") if isinstance(selection, dict) and selection.get("status") == "determined" else None
        if isinstance(selection, dict):
            facts["delivery_selection"] = selection
        if isinstance(selection, dict) and selection.get("status") == "undetermined" and (
            has_host_override or (not reached and isinstance(user_choice_evidence, dict) and user_choice_evidence.get("replies_status") == "unknown")
        ):
            facts["scope_undetermined"] = True
            reason = str(selection.get("reason") or "无法确定唯一交付范围")
            auth = {
                "status": "undetermined", "option_id": None, "label": None,
                "phases": [], "expected_results": [], "reason": reason,
                "missing": [f"范围未定：{reason}"],
            }
        elif selected_id == "submit":
            _, auth, _ = _submit_outcome(
                root, features_dir, feature, story_build, system_dir,
                story_ok=ok, raw_story_missing=list(local_missing) if not ok else [], selection=selection,
            )
        elif selected_id == "pause":
            auth = {
                "status": "met" if ok else "pending",
                "option_id": "pause",
                "label": selection.get("label") or "暂不推进",
                "phases": [], "expected_results": [],
                "missing": [] if ok else [f"当前 Story 交付门未通过：{m}" for m in local_missing],
            }
        elif selected_id not in (None, "submit", "pause"):
            bp = blueprint_of(root, features_dir, feature, case)
            facts["blueprint_id"] = bp
            auth_phases = tuple(selection.get("phases") or ())
            story_err_here = [f"当前 Story 交付门未通过：{m}" for m in local_missing] if not ok else []
            if not bp:
                auth = {
                    "status": "pending", "option_id": selected_id,
                    "label": selection.get("label") or selected_id,
                    "phases": list(auth_phases), "expected_results": list(selection.get("expected_results") or []),
                    "missing": ["需求目录下还没有蓝图（blueprint/component-blueprint.yaml），Case 也没显式给 blueprint_id", *story_err_here],
                }
            else:
                ev_kw_story: dict[str, Any] = {"feature": feature, "story_initiated": story_initiated, "expected_results": list(selection.get("expected_results") or [])}
                native_s = observe_native(root, bp, auth_phases, settle=False, **ev_kw_story)
                auth_results = list(selection.get("expected_results") or [])
                if settle and auth_phases and _all_done(native_s, auth_phases, expected_results=auth_results):
                    native_s = observe_native(root, bp, auth_phases, settle=True, **ev_kw_story)
                facts["blueprint"] = native_s.get("blueprint")
                auth = _evaluate_authorized_outcome(
                    end_at, selection=selection, native=native_s, blueprint=bp,
                    story_err=story_err_here, phases=auth_phases, story_plan=False, endpoint_missing=missing,
                )
        else:
            auth = {
                "status": "met" if reached else "pending",
                "option_id": "submit" if end_at["delivery"] == "submitted" else None,
                "label": label(end_at),
                "phases": [],
                "expected_results": [],
                "missing": list(missing),
            }
        if reached and auth.get("status") == "met":
            nxt = []
        elif isinstance(selection, dict) and (has_host_override or selected_id is not None):
            nxt = _build_available_next(end_at, reached=False, authorized_outcome=auth)
        else:
            nxt = [] if reached else (
                [{"action": "submit_story", "label": "完成需求送审并核对需求系统读回"}]
                if ok and end_at["delivery"] == "submitted"
                else [{"action": "complete_story_delivery", "label": "完成 Story 成文、审查登记与交付门校验"}]
            )
        facts.update(reached=reached, missing=missing, delivery={"ok": ok, "kind": end_at["delivery"]},
                     authorized_outcome=auth, available_next=nxt)
        return facts
    story_err: list[str] = []
    story_missing: list[str] = []
    story_ok = False
    raw_story_missing: list[str] = []
    if story_initiated:
        story_ok, raw_story_missing = story_delivery(root, features_dir, feature, story_build)
        if story_plan:
            facts["story_plan_target"] = True
        facts["delivery"] = {"ok": story_ok, "kind": "local", "missing": list(raw_story_missing)}
        if not story_ok:
            story_err = [f"当前 Story 交付门未通过：{m}" for m in raw_story_missing]
            if end_at["kind"] != "blueprint":
                story_missing = list(story_err)
    blueprint = blueprint_of(root, features_dir, feature, case)
    facts["blueprint_id"] = blueprint
    selection = _resolve_delivery_selection(root, features_dir, feature, user_choice_evidence)
    if isinstance(selection, dict):
        facts["delivery_selection"] = selection
    selected_id = selection.get("option_id") if isinstance(selection, dict) and selection.get("status") == "determined" else None
    if not blueprint:
        if selected_id == "submit":
            if not story_initiated:
                story_ok, raw_story_missing = story_delivery(root, features_dir, feature, story_build)
            delivery, auth, submit_missing = _submit_outcome(
                root, features_dir, feature, story_build, system_dir,
                story_ok=story_ok, raw_story_missing=raw_story_missing, selection=selection,
            )
            facts["delivery"] = delivery
            endpoint_missing = [
                f"仅完成交付选择「{auth['label']}」，尚未推进到观察终点 {label(end_at)}",
                *submit_missing,
            ]
            facts["authorized_outcome"] = auth
            facts["available_next"] = _build_available_next(end_at, reached=False, authorized_outcome=auth)
            facts.update(reached=False, missing=endpoint_missing)
            return facts
        if isinstance(selection, dict) and selection.get("status") == "undetermined":
            facts["scope_undetermined"] = True
            reason = str(selection.get("reason") or "无法确定唯一交付范围")
            missing = [f"范围未定：{reason}", *story_missing]
            auth = {
                "status": "undetermined", "option_id": None, "label": None,
                "phases": [], "expected_results": [], "reason": reason,
                "missing": [f"范围未定：{reason}"],
            }
        elif selected_id == "pause":
            pause_label = selection.get("label") or "暂不推进"
            missing = [f"交付选择为「{pause_label}」，尚未推进到观察终点 {label(end_at)}", *story_missing]
            auth = {
                "status": "met" if not story_err else "pending",
                "option_id": "pause", "label": pause_label,
                "phases": [], "expected_results": [], "missing": list(story_err),
            }
        else:
            missing = ["需求目录下还没有蓝图（blueprint/component-blueprint.yaml），Case 也没显式给 blueprint_id",
                       *story_missing]
            auth = {
                "status": "pending",
                "option_id": selected_id,
                "label": (selection.get("label") if isinstance(selection, dict) else None) or label(end_at),
                "phases": list(selection.get("phases") or []) if isinstance(selection, dict) else [],
                "expected_results": list(selection.get("expected_results") or []) if isinstance(selection, dict) else [],
                "missing": list(missing),
            }
        facts["missing"] = missing
        facts["authorized_outcome"] = auth
        facts["available_next"] = _build_available_next(end_at, reached=False, authorized_outcome=auth)
        return facts
    phases = responsible_phases(end_at, start_phase) if end_at["kind"] == "phase" else ()
    expected_results = (list(selection.get("expected_results") or [])
                        if isinstance(selection, dict) and selection.get("status") == "determined" else None)
    auth_phases_for_obs = (
        tuple(dict.fromkeys([*phases, *(selection.get("phases") or [])]))
        if isinstance(selection, dict) and selection.get("status") == "determined" and selection.get("phases")
        and selected_id not in ("submit", "pause", "design_handoff")
        else phases
    )
    ev_kw: dict[str, Any] = {
        "feature": feature,
        "story_initiated": story_initiated,
        **({"expected_results": expected_results} if expected_results else {}),
    }
    native = observe_native(root, blueprint, auth_phases_for_obs, **ev_kw)
    if selected_id == "submit":
        if not story_initiated:
            story_ok, raw_story_missing = story_delivery(root, features_dir, feature, story_build)
        delivery, auth, submit_missing = _submit_outcome(
            root, features_dir, feature, story_build, system_dir,
            story_ok=story_ok, raw_story_missing=raw_story_missing, selection=selection,
            native_problems=list(native.get("problems") or []),
        )
        facts["delivery"] = delivery
        facts["blueprint"] = native.get("blueprint")
        # end_at["kind"] 在此分支必为 blueprint / design_handoff / phase，仅选择送审绝不算到达这些观察终点
        endpoint_missing = [
            f"仅完成交付选择「{auth['label']}」，尚未推进到观察终点 {label(end_at)}",
            *submit_missing,
        ]
        facts["authorized_outcome"] = auth
        facts["available_next"] = _build_available_next(end_at, reached=False, authorized_outcome=auth)
        facts.update(reached=False, missing=endpoint_missing)
        return facts
    auth_phases = (
        tuple(selection.get("phases") or ())
        if isinstance(selection, dict) and selection.get("status") == "determined"
        else ()
    )
    if settle and not (isinstance(selection, dict) and selection.get("status") == "undetermined") and (
        (phases and _all_done(native, phases, expected_results=expected_results))
        or (auth_phases and _all_done(native, auth_phases, expected_results=expected_results))
    ):
        native = observe_native(root, blueprint, auth_phases_for_obs, settle=True, **ev_kw)
    facts["blueprint"] = native.get("blueprint")
    missing: list[str] = list(native.get("problems") or [])
    if isinstance(selection, dict) and selection.get("status") == "undetermined":
        facts["scope_undetermined"] = True
        missing.append(f"范围未定：{selection.get('reason') or '无法确定唯一交付范围'}")
    elif end_at["kind"] == "phase" and selected_id in ("pause", "design_handoff"):
        missing.append(f"交付选择为「{selection.get('label') or selected_id}」，尚未推进到观察终点 {label(end_at)}")
    elif end_at["kind"] == "phase" and isinstance(selection, dict) and selection.get("status") == "determined":
        # 修订 15：授权比较只看观察终点阶段是否属于本次已登记的选择，不再用整个负责阶段链减授权列表。
        # 先行阶段的执行、合法复用、无义务或不适用仍由下面逐 CU 的 unit_phase_state 核，任何真实欠项照常记未到。
        sel_phases = list(selection.get("phases") or [])
        if end_at["phase"] not in sel_phases:
            missing.append(f"已授权阶段 {sel_phases} 尚未覆盖观察终点 {label(end_at)}"
                           f"（目标阶段 {end_at['phase']} 不属于本次选择）")
    elif end_at["kind"] == "design_handoff" and selected_id == "pause":
        missing.append(f"交付选择为「{selection.get('label') or '暂不推进'}」，尚未推进到观察终点 {label(end_at)}")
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
    reached = not missing
    auth = _evaluate_authorized_outcome(
        end_at, selection=selection, native=native, blueprint=blueprint,
        story_err=story_err, phases=phases, story_plan=story_plan, endpoint_missing=missing,
    )
    facts["authorized_outcome"] = auth
    facts["available_next"] = _build_available_next(end_at, reached=reached, authorized_outcome=auth)
    facts.update(reached=reached, missing=missing)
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
