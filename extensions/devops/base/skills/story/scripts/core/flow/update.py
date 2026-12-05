"""`/story update` 的文件侧支持 —— **脚本只回答确定的事**。

这一层做三件机械的事：把本次执行前的现场完整留一份、与上次已处理的版本比一遍、
把结果说清楚。取回来的新内容与人补的料一样进收件箱 `inbox/`，走 init 那条材料链——
这里不另开第二个入料口。**变化意味着什么、要改哪里，一概不判**——
那是模型读原文的事（方法在 `phases/update.md`）。

顺序是**先定输入，再检测**：`inputs` 报告上游与本地各有什么（不建任何东西），
模型据此在第一级关卡问人要不要补料；人答完、料登记进本轮，`prepare` 比一遍并开这一轮。
比较结果是交给模型的事实：一个字节没变也照常开轮，变化意味着什么、要不要改由模型读原文判；
没有业务变化时 update-notes 写明比过什么、为什么不用改，照常收口。
**没查到不等于没变**：比较基准缺席、来源读不到，都单列出来说清可查范围，不许混进「无变化」。

落点在 `AR/story-src/updates/<id>/`，它不在材料索引的范围里（材料只认收件箱原件、当前阅读稿、留存的版本与会议原件），
所以本层自己的写入不会把材料版本顶出一个新轮次。

需求目录里的文件按章节合同的 `update_files` 分四类：本扩展写的可改件（editable）、可重生件（regenerate）、
受保护件（protected，没登记的文件也按它）、只改字段的流程契约（field_owned）。快照、恢复与收口都按这一份分类，
受保护件的字节从不改写，流程契约只动它自己的字段。

五个动作：`inputs` 报输入、`prepare` 比一遍并开这一轮、`status` 报现在开着什么、
`close` 收口并留下可比的正文、`restore` 按本轮前后的指纹把本扩展改过的文件退回开轮之前。
"""
from __future__ import annotations

import difflib
import json
import re
import shutil
import subprocess
from datetime import datetime
from pathlib import Path

from materials import importer, registry

import usage
from flow.phase_facts import UPDATES, moment, update_records as _records
from flow.routing import basis_drift, inputs_answer, material_state, next_step
from flow.state import (CONTRACT, CORE_DIR, DESIGN_REFERENCE, FlowError, STORY, STORY_CONTRACT, blueprint_exists, file_sha256,
                        system_requirement, load, log, now, registration_drift, round_gates, save, sync_answers)

#: 本层全部落点的根（`UPDATES`）放在 story-src 下面：它是过程目录，AR 根只留交付件。
#: 除材料正文之外，判「跟上次比变了没有」要看的交付件——**人会直接动的那一份人读件**。
#:
#: 连同材料索引里各来源最新取得的版本（按来源身份比原件摘要）与收件箱（由材料事实回答，
#: 不按文件哈希比）。写作设计与知识判断不在里面：
#: 它们是模型据这几份写出来的中间真源，随交付件的修订而变，是结果不是原因。
#: 盘上没有的跳过，不当成被删（`_scan`）。
PRODUCTS = (STORY,)
#: 这一轮还算开着的状态：恢复留下冲突时轮次照旧开着，等人处理完再恢复或收口。
ACTIVE = ("open", "restore_conflicted")
#: 本轮请求的终点：只取材与澄清（materials），或要同步人读件（documents）。
RESULTS = ("materials", "documents")


def update_files() -> dict[str, list[str]]:
    """章节合同里的 `update_files`：四类文件各自的相对路径模式（`/**` 结尾是整棵子树）。"""
    try:
        sets = json.loads(STORY_CONTRACT.read_text(encoding="utf-8").lstrip("\ufeff"))["update_files"]
        return {k: [str(p) for p in sets[k]] for k in ("editable", "regenerate", "protected", "field_owned")}
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise FlowError(f"{STORY_CONTRACT.name} 的 update_files 读不出来（{exc}）：快照、恢复与收口都按它分文件") from exc


def _matches(rel: str, pattern: str) -> bool:
    return rel.startswith(pattern[:-2]) if pattern.endswith("/**") else rel == pattern


def owner(rel: str, sets: dict[str, list[str]] | None = None) -> str:
    """一个需求目录相对路径归哪一类；没登记的按受保护件。"""
    sets = sets or update_files()
    for kind in ("field_owned", "protected", "editable", "regenerate"):
        if any(_matches(rel, p) for p in sets[kind]):
            return kind
    return "protected"


def _reading_evidence(rel: str) -> bool:
    """同图增强的局部阅读证据（`AR/story-src/figures/<ID>.reading/`）：按当前源重新核，撤回不把旧的「已通过」带回来。"""
    parts = rel.split("/")
    return len(parts) > 4 and parts[:3] == ["AR", "story-src", "figures"] and parts[3].endswith(".reading")


def _owned(feature_root: Path) -> dict[str, str]:
    """盘上本扩展拥有的文件（可改件与可重生件，阅读证据除外）→ 原始字节的 SHA-256。"""
    sets = update_files()
    out = {}
    for path in sorted(feature_root.rglob("*")):
        rel = path.relative_to(feature_root).as_posix()
        if (path.is_file() and not path.is_symlink() and not _reading_evidence(rel)
                and owner(rel, sets) in ("editable", "regenerate")):
            out[rel] = file_sha256(path)
    return out


def _updates_dir(feature_root: Path) -> Path:
    return feature_root / Path(*UPDATES)


#: 现收件箱里的评审用途区（不是第七种需求分类）：系统取材回来的交付回流件与本地评审意见、改稿都落在这里，
#: 由 update 取得并送给本轮修改与独审；材料导入跳过这一子树，不把它报成待归类。
REVIEW_INBOX = ("inbox", "review")


def review_inbox(feature_root: Path) -> Path:
    return feature_root.joinpath(*REVIEW_INBOX)


def _review_batches(feature_root: Path) -> list[Path]:
    """评审用途区里带批次回执的目录：每个系统取材批次一个。"""
    base = review_inbox(feature_root)
    if not base.is_dir():
        return []
    return [p for p in sorted(base.iterdir()) if p.is_dir() and (p / ".receipt.json").is_file()]


def _current_review_batch(feature_root: Path, receipt: dict | None = None) -> Path | None:
    """当次取材的评审批次：从 `fetched.json` 的 `review_out` 或逐件 `saved` 定位，**不按目录排序猜**。

    历史批次仍可按路径回查；prepare 与 close 只认这一次取材实际写下的那一批。
    """
    base = review_inbox(feature_root)
    receipt = receipt if receipt is not None else _receipt(feature_root)
    if not receipt or not base.is_dir():
        return None
    raw = str(receipt.get("review_out") or "").strip()
    if raw:
        path = feature_root / Path(*raw.split("/"))
        if path.is_dir() and path.parent == base:
            return path
    for item in receipt.get("items") or []:
        saved = str(item.get("saved") or "")
        parts = saved.split("/")
        if len(parts) >= 4 and parts[:2] == ["inbox", "review"]:
            path = feature_root / Path(*parts[:3])
            if path.is_dir():
                return path
    return None


#: 只在评审用途区出现的系统件名：回执里有它们就是这一轮的评审输入。
REVIEW_ONLY = {"review-feedback.md", "review.md", "design-review.md"}


def _review_batch_receipts(feature_root: Path) -> tuple[dict[Path, dict], dict[Path, str]]:
    """评审用途区的批次回执：**每个文件只读一次**，供本次 inputs/prepare/close 共用。

    读不出来的历史回执不阻断当前操作：返回它的原因，由调用方把该批次里归属不明的文件单列。
    """
    ok: dict[Path, dict] = {}
    broken: dict[Path, str] = {}
    for batch in _review_batches(feature_root):
        path = batch / ".receipt.json"
        rel = path.relative_to(feature_root).as_posix()
        try:
            payload = json.loads(path.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError) as exc:
            broken[batch] = f"{rel} 读不出来（{exc}）"
            continue
        if not isinstance(payload, dict):
            broken[batch] = f"{rel} 不是对象"
            continue
        ok[batch] = payload
    return ok, broken


def _review_expected(receipt: dict) -> list[dict]:
    """总回执里属于评审用途区的逐件结果：总回执逐件身份是枚举起点。

    系统交付回流正文只在发布过 Story 后才是评审输入；初始 AR 仍作材料，不进评审用途区。
    """
    out = []
    for item in receipt.get("items") or []:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "")
        saved = str(item.get("saved") or "").strip()
        if saved.startswith(f"{'/'.join(REVIEW_INBOX)}/"):
            out.append(item)
        elif name in REVIEW_ONLY:
            out.append(item)
        elif name == "AR-design.md" and receipt.get("delivery_return"):
            out.append(item)
    return out


def _review_inputs(feature_root: Path) -> list[dict]:
    """评审用途区这一轮的输入原件：以**总回执逐件的身份**为枚举起点，逐件核批次内同件、来源与字节。

    - 系统件按 `review_out`/`saved` 定位当次批次；整批目录或回执缺失时，每个本应取得的件仍列名、状态、来源与恢复提示；
    - 总回执明确 absent / failed 的分开说明；缺失或身份不符的件不因只剩本地意见就消失，也不变成可承接；
    - 历史回执一次读一遍：已登记路径不重复当成本地新输入，损坏的历史回执把归属不明的文件单列，不阻断当前批次；
    - 纯本地单没有系统回执时照常枚举本地件。
    """
    base = review_inbox(feature_root)
    receipt = _receipt(feature_root)
    if receipt is None:
        if not base.is_dir():
            return []
        return [_local_review_entry(feature_root, path) for path in
                sorted(p for p in base.rglob("*") if p.is_file() and p.name != ".receipt.json")]
    current = _current_review_batch(feature_root, receipt)
    batches, broken = _review_batch_receipts(feature_root)
    current_rel = current.relative_to(feature_root).as_posix() if current is not None else None
    current_receipt = batches.get(current) if current is not None else None
    if current is not None and current in broken:
        raise FlowError(f"{broken[current]}：当前批次的回执是这一批原件的身份与来源，读不出就核不了；"
                        "从这次取材重新取回该批或恢复回执后再报输入")

    out: list[dict] = []
    # 归集所有有效批次（含当前批次）各自明示登记且落在该批次目录内的系统原件路径；不采信总回执未核落点，防止坏总回执把系统原件漏进本地或冒占独立本地件
    root_real = feature_root.resolve()
    registered: set[str] = set()
    for batch_dir, payload in batches.items():
        b_real = batch_dir.resolve()
        for b_item in payload.get("items") or []:
            if not isinstance(b_item, dict):
                continue
            b_saved = b_item.get("saved")
            if not isinstance(b_saved, str):
                continue
            b_norm = b_saved.strip().replace("\\", "/")
            if not b_norm or b_norm.startswith("/") or ".." in b_norm.split("/") or Path(b_norm).is_absolute():
                continue
            try:
                resolved = (root_real / Path(*b_norm.split("/"))).resolve()
                if resolved.is_relative_to(b_real):
                    registered.add(resolved.relative_to(root_real).as_posix())
            except OSError:
                continue

    for item in _review_expected(receipt):
        name = str(item.get("name") or "")
        raw_saved = item.get("saved")
        saved_bad = raw_saved is not None and not isinstance(raw_saved, str)
        saved = raw_saved.strip() if isinstance(raw_saved, str) else ""
        status = str(item.get("status") or "fetched")
        batch = current_rel or ("/".join(saved.split("/")[:3]) if saved.startswith(f"{'/'.join(REVIEW_INBOX)}/") else None)
        entry = {"path": saved or None, "sha256": None, "origin": item.get("origin"), "system_item": name,
                 "status": status if status in ("failed", "absent") else "fetched",
                 "digest": item.get("digest"), "batch": batch}
        if status == "failed":
            entry["note"] = item.get("note")
        elif status == "absent":
            entry["note"] = item.get("note") or "系统上现在没有这一份"
        elif saved_bad:
            entry.update(status="unreadable", note="总回执的 saved 不是合法字符串：从这次取材批次重新取回或核实")
        elif not saved:
            entry.update(status="missing", note="总回执说已取得，却没记原件落点：从这次取材批次重新取回或核实")
        elif current is None:
            entry.update(status="missing",
                         note=f"总回执指向的批次不在盘上：从 {batch or '该次取材批次'} 重新取回或核实")
        elif current_receipt is None:
            entry.update(status="missing", note=f"批次目录在但回执不在：从 {batch} 重新取回或核实")
        else:
            mate = next((i for i in current_receipt.get("items") or []
                         if isinstance(i, dict) and str(i.get("name") or "") == name), None)
            if mate is None:
                entry.update(status="missing", note=f"批次回执里没有这一件：从 {batch} 重新取回或核实")
            else:
                def _check_side(d: dict, label: str) -> tuple[str | None, str | None, str | None, str | None, str | None, str | None]:
                    for fk in ("saved", "origin", "base_path", "base_source", "status"):
                        if d.get(fk) is not None and not isinstance(d.get(fk), str):
                            return (None, None, None, None, None, f"{label}的 {fk} 不是合法字符串")
                    raw_sha, raw_bsha = d.get("sha256"), d.get("base_sha256")
                    s_val = _norm_sha64(raw_sha) if raw_sha not in (None, "") else ""
                    if raw_sha not in (None, "") and not s_val:
                        return (None, None, None, None, None, f"{label}的 sha256 非法（须为单个 sha256: 前缀或裸 64 位十六进制字符串）")
                    b_val = _norm_sha64(raw_bsha) if raw_bsha not in (None, "") else ""
                    if raw_bsha not in (None, "") and not b_val:
                        return (None, None, None, None, None, f"{label}的 base_sha256 非法（须为单个 sha256: 前缀或裸 64 位十六进制字符串）")
                    c_val = None
                    for ck in ("review_credential", "return_id", "revision_id", "version_id"):
                        v = d.get(ck)
                        if v is not None and not isinstance(v, str):
                            return (None, None, None, None, None, f"{label}的凭据字段 {ck} 不是合法字符串")
                        if isinstance(v, str) and v.strip() and c_val is None:
                            c_val = v.strip()
                    return (s_val or None, c_val, b_val or None, (d.get("base_path") or "").strip() or None, (d.get("base_source") or "").strip() or None, None)

                sha = file_sha256(feature_root / Path(*saved.split("/")))
                want, item_cred, item_bsha, item_bp, item_bs, item_err = _check_side(item, "总回执")
                mate_sha, mate_cred, mate_bsha, mate_bp, mate_bs, mate_err = _check_side(mate, "批次回执")
                r_rel = f"{batch}/.receipt.json" if batch else f"{Path(*saved.split('/')).parent.as_posix()}/.receipt.json"
                r_sha = file_sha256(feature_root / Path(*r_rel.split("/")))
                bad_note = (item_err or mate_err
                            or ("批次回执同件的落点或来源与总回执不一致：核实这次取材"
                                if (mate.get("saved") != saved or (mate.get("origin") or "") != (item.get("origin") or "")) else None)
                            or ("总回执与批次回执的回稿凭据或底稿声明不一致：核实这次取材"
                                if (item_cred != mate_cred or (item_bsha and mate_bsha and item_bsha != mate_bsha)
                                    or (item_bp and mate_bp and item_bp != mate_bp) or (item_bs and mate_bs and item_bs != mate_bs)) else None)
                            or (f"总回执记 {status}，批次回执记 {mate.get('status') or '缺失'}：核实这次取材"
                                if mate.get("status") != status else None)
                            or ("总回执与批次回执的件摘要不一致：核实这次取材"
                                if (want and mate_sha and want != mate_sha) else None))
                if bad_note:
                    entry.update(status="unreadable", receipt=r_rel, receipt_sha256=r_sha, note=bad_note)
                elif sha is None:
                    entry.update(status="missing", receipt=r_rel, receipt_sha256=r_sha, note="批次回执记了原件，但盘上这份原件不在：从该批次恢复原件")
                elif (want and sha != want) or (mate_sha and sha != mate_sha):
                    entry.update(status="unreadable", receipt=r_rel, receipt_sha256=r_sha, note="盘上原件的摘要与回执记的对不上：重新取回或核实")
                else:
                    cred = item_cred if item_cred == mate_cred else None
                    entry.update({k: v for k, v in (("sha256", sha), ("receipt", r_rel), ("receipt_sha256", r_sha),
                                  ("review_credential", cred), ("credential_status", "verified" if cred else "unprovided_by_producer"),
                                  ("base_sha256", item_bsha or mate_bsha), ("base_path", item_bp or mate_bp),
                                  ("base_source", item_bs or mate_bs)) if k in ("sha256", "credential_status") or v})
        out.append(entry)

    if base.is_dir():
        for path in sorted(p for p in base.rglob("*") if p.is_file() and p.name != ".receipt.json"):
            rel = path.relative_to(feature_root).as_posix()
            if rel in registered:
                continue
            owner = next((b for b in broken if path.is_relative_to(b)), None)
            if owner is not None:
                out.append({"path": rel, "sha256": file_sha256(path), "origin": None, "system_item": None,
                            "status": "unclear", "digest": None,
                            "batch": owner.relative_to(feature_root).as_posix(),
                            "note": f"{broken[owner]}：这一件的归属核不了，不当作本地新增"})
                continue
            entry = _local_review_entry(feature_root, path)
            if current_rel and rel.startswith(f"{current_rel}/"):
                entry["note"] = "当次批次回执里没有这一件，按本地件列"
            out.append(entry)
    for batch in sorted(broken):
        if current is not None and batch == current:
            continue
        out.append({"path": None, "sha256": None, "origin": None, "system_item": None,
                    "status": "batch_unreadable", "digest": None,
                    "batch": batch.relative_to(feature_root).as_posix(),
                    "note": broken[batch] + "：该批次文件归属不明（已单列），不阻断已核明的当前批次"})
    return out


def _local_review_entry(feature_root: Path, path: Path) -> dict:
    """本地放进评审用途区的意见/改稿：按原件列，未读。"""
    return {"path": path.relative_to(feature_root).as_posix(), "sha256": file_sha256(path),
            "origin": None, "system_item": None, "status": "local", "digest": None}


def _review_identity(entry: dict) -> tuple:
    """评审输入身份：系统件按系统项、完整摘要与可独立核验的回稿凭据（不用批次号）；本地件按路径与摘要；回执级问题按批次。"""
    cred = str(entry.get("review_credential") or "").strip()
    if entry.get("system_item"):
        if entry.get("sha256"):
            return ("system", entry["system_item"], entry["sha256"], *([cred] if cred else []))
        return ("system-state", entry["system_item"], entry.get("status"), entry.get("note"))
    if entry.get("path"):
        return ("local", entry["path"], entry.get("sha256"), *([cred] if cred else []))
    return ("batch", entry.get("batch"), entry.get("status"), entry.get("note"))


def _review_new_since(records: list[tuple[str, dict]], review_inputs: list[dict]) -> list[dict]:
    """上次有效收口以来新出现或变过的评审输入；还没有收口过的轮次列全部（这一轮都要读）。"""
    seen = next(({_review_identity(e) for e in rec["review_inputs"]} for _, rec in reversed(records)
                 if rec.get("status") == "closed" and rec.get("kind") != "story_baseline" and rec.get("review_inputs") is not None), set())
    return [e for e in review_inputs if _review_identity(e) not in seen]


_SHA64 = re.compile(r"^(?:sha256:)?([0-9a-fA-F]{64})$")


def _norm_sha64(value) -> str:
    if not isinstance(value, str):
        return ""
    m = _SHA64.match(value.strip())
    return m.group(1).lower() if m else ""


def _resolve_base(feature_root: Path, contract: dict, item: str, want_sha: str, want_path: str, src_note: str) -> tuple[Path, str, str] | None:
    """只凭已核交付谱系（历史/固定发布副本、已证远端恢复备份）解析同系统交付项的共同底稿 B；盘上字节必须与登记摘要一致，拒绝 L 与未登记副本。"""
    has_sha = bool(want_sha if not isinstance(want_sha, str) else want_sha.strip())
    raw_sha, norm_want = _norm_sha64(want_sha), want_path.replace("\\", "/").strip("/")
    if (not has_sha and not norm_want) or (has_sha and not raw_sha):
        return None
    if norm_want and (norm_want in PUBLISHED_LOCAL.values() or Path(*norm_want.split("/")).is_absolute() or ".." in Path(*norm_want.split("/")).parts):
        return None
    archived, restored = contract.get("archived") or {}, contract.get("restored") or {}
    owned: list[tuple[Path, str, str]] = [
        (feature_root / Path(*str(info["path"]).split("/")), f"历史发布版本副本（{n}，{h.get('at', '')}）", sha)
        for h in reversed(archived.get("history") or []) for n, info in (h.get("items") or {}).items()
        if (not item or n == item) and isinstance(info, dict) and info.get("path") and (sha := _norm_sha64(info.get("sha256")))
    ] + [
        (feature_root / Path(*str(info["path"]).split("/")), f"归档固定副本（{info['path']}，发布于 {archived.get('at', '')}）", sha)
        for n, info in (archived.get("fixed_copies") or {}).items()
        if (not item or n == item) and isinstance(info, dict) and info.get("path") and (sha := _norm_sha64(info.get("sha256")))
    ]
    if item == "AR-design.md":
        for p, full in ((archived.get("body_backup"), archived.get("body_backup_sha256")),
                        (restored.get("backup"), restored.get("backup_sha256"))):
            if p and (sha := _norm_sha64(full)):
                owned.append((feature_root / Path(*str(p).split("/")), f"远端备份（{p}）", sha))
    for p, w, reg_sha in owned:
        if not p.is_relative_to(feature_root) or not p.is_file():
            continue
        rel = p.relative_to(feature_root).as_posix()
        if rel in PUBLISHED_LOCAL.values() or (norm_want and rel != norm_want):
            continue
        s = file_sha256(p)
        if not s or s != reg_sha or (raw_sha and s != raw_sha):
            continue
        return p, s, src_note or w
    return None


def _snapshot_comparison_bases(feature_root: Path, contract: dict, entries: list[dict], dest: Path) -> list[dict]:
    """为本轮需三方比较的人稿 H 定位可核身份的共同底稿 B 并固定到 `before/.base/`；未证实保留 unresolved，纯意见不虚构 H/B。"""
    bases = []
    for e in entries:
        item = str(e.get("system_item") or "")
        if not ((item in PUBLISHED_LOCAL and e.get("status") in ("fetched", "same") and e.get("sha256"))
                or e.get("base_sha256") or e.get("base_path")):
            continue
        want_sha, want_path, src_note = str(e.get("base_sha256") or "").strip(), str(e.get("base_path") or "").strip(), str(e.get("base_source") or "").strip()
        hit = _resolve_base(feature_root, contract, item, want_sha, want_path, src_note)
        rel = f".base/{Path(item or str(e.get('path') or 'base')).stem}-{hit[1][:16]}.md" if hit else None
        if hit and rel:
            (dest / rel).parent.mkdir(parents=True, exist_ok=True)
            if not (dest / rel).is_file() or file_sha256(dest / rel) != hit[1]:
                shutil.copyfile(hit[0], dest / rel)
        bases.append({"input_path": e.get("path"), "system_item": e.get("system_item"), "base_path": rel,
                      "base_sha256": hit[1] if hit else None, "status": "resolved" if hit else "unresolved",
                      "provenance": hit[2] if hit else f"未找到 {want_sha[:12] + '…' if want_sha else item} 可证明的共同底稿 B（保留 L 与 H 原件，未证实前不裁定合并）"})
    return bases


def _refresh_unresolved_bases(feature_root: Path, contract: dict, root: Path, rec: dict) -> None:
    """prepare 重入时用开轮后人答补证共同底稿 B：仅从 reply/note 取证据（排除所指 H 路径），同轮冲突保留 unresolved，已固定 B 不可改写并单报冲突。"""
    bases, answers = rec.get("comparison_bases") or [], [*(rec.get("answers") or []), *([inputs_answer(contract)] if inputs_answer(contract) else [])]
    if not answers or not bases:
        return
    item_counts = {k: sum(1 for x in bases if str(x.get("system_item") or "") == k) for k in {str(x.get("system_item") or "") for x in bases} if k}
    changed = False
    for b in bases:
        item, inp = str(b.get("system_item") or ""), str(b.get("input_path") or "")
        other_inps = [str(x.get("input_path") or "") for x in bases if x is not b and x.get("input_path")]
        other_items = [k for k in PUBLISHED_LOCAL if k != item]
        hits, raw_claims = [], set()
        for a in (x for x in answers if isinstance(x, dict)):
            a_inp, a_item = str(a.get("input_path") or "").strip(), str(a.get("system_item") or "").strip()
            qtxt, rtxt = str(a.get("question") or ""), str(a.get("reply") or a.get("note") or "")
            if a_inp and a_inp != inp:
                continue
            if not a_inp and a_item and (a_item != item or (item_counts.get(item, 0) > 1 and (not inp or inp not in f"{qtxt} {rtxt}"))):
                continue
            if not a_inp and not a_item:
                in_reply = (bool(inp) and inp in rtxt) or (bool(item) and item_counts.get(item, 0) == 1 and item in rtxt)
                scope = rtxt if (in_reply or len(bases) > 1) else f"{qtxt} {rtxt}"
                self_hit = in_reply or (bool(inp) and inp in scope) or (bool(item) and item_counts.get(item, 0) == 1 and item in scope)
                if not self_hit or any(o in scope for o in other_inps) or any(o in scope for o in other_items):
                    continue
            shas = ([s] if a.get("base_sha256") and (s := _norm_sha64(a["base_sha256"])) else []) + [
                m.lower() for m in re.findall(r"(?<![a-zA-Z0-9:])(?:sha256:)?([0-9a-fA-F]{64})(?![0-9a-fA-F])", rtxt)]
            paths = ([str(a["base_path"]).replace("\\", "/").strip("/")] if a.get("base_path") else []) + [
                p.replace("\\", "/").strip("/") for p in re.findall(r"((?:\.backups|AR|inbox)/[^\s,，。;；)）\"'`]+\.md)", rtxt)
                if p.replace("\\", "/").strip("/") != inp]
            claims = ([(shas[0], paths[0])] if len(shas) == 1 and len(paths) == 1
                      else [(s, "") for s in dict.fromkeys(shas)] + [("", p) for p in dict.fromkeys(paths)])
            src = f"开轮后人答补证（{a.get('ask_id') or 'update'}/{a.get('item_id') or 'reply'}）"
            for w_sha, w_path in claims:
                raw_claims.add((w_sha, w_path))
                if (hit := _resolve_base(feature_root, contract, item, w_sha, w_path, src)):
                    hits.append(hit)
        if b.get("status") == "resolved":
            extra = sorted({h[1][:12] for h in hits if h[1] != b.get("base_sha256")})
            if extra and b.get("conflict_note") != (note := f"同轮另收到冲突底稿补证（{', '.join(extra)}），已保留原固定 B（{str(b.get('base_sha256') or '')[:12]}）未改写"):
                b["conflict_note"], changed = note, True
            continue
        uniq = {h[1] for h in hits}
        if len(uniq) > 1 or (len(hits) == 1 and len(raw_claims) > 1):
            note = "同轮补证存在冲突底稿证据，保留 L/H 与 unresolved，待人确认唯一交付底稿 B"
            if b.get("provenance") != note:
                b["provenance"], changed = note, True
        elif len(uniq) == 1:
            hit = hits[0]
            rel = f".base/{Path(item or inp or 'base').stem}-{hit[1][:16]}.md"
            dst = root / "before" / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(hit[0], dst)
            b.update(base_path=rel, base_sha256=hit[1], status="resolved", provenance=hit[2])
            changed = True
    if changed:
        (root / "record.json").write_text(json.dumps(rec, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _snapshot_review_inputs(feature_root: Path, entries: list[dict], dest: Path) -> int:
    """把这一轮的评审输入原件与它的批次回执复制进本轮 before/：恢复不撤人的原件，收口后仍能回看当时收到的是哪一份。

    失败件没有原件，但它的批次回执要留下——发布时据 before 的回执核「同一系统件、同一完整摘要」。
    """
    paths = {str(e["path"]) for e in entries if e.get("path")}
    for entry in entries:
        batch = entry.get("batch")
        if batch:
            paths.add(f"{batch}/.receipt.json")
        elif entry.get("path"):
            paths.add(f"{Path(*str(entry['path']).split('/')).parent.as_posix()}/.receipt.json")
    copied = 0
    for rel in sorted(paths):
        src = feature_root / Path(*rel.split("/"))
        if src.is_file():
            (dest / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, dest / rel)
            copied += 1
    return copied


def _scan(feature_root: Path) -> tuple[dict[str, str], dict[str, str]]:
    """当前这一轮要盯的东西 → 指纹。**读不到的单列，不当成不存在。**

    上游材料按来源身份比：键是 `source:<来源>`，值是它最新取得版本的原件摘要——同一来源取得了新版本就是变了，
    新来源是新增，旧来源都在索引里留着不算删除。当前阅读稿与直接原文（`current:<路径>`）、交付件按路径比文件摘要。
    「文件不在」与「文件在但读不出来」是两件事：读不到的那几份**带着 key 单独返回**，`_compare` 把它们从「删除」里摘出去。
    """
    seen: dict[str, str] = {}
    unreadable: dict[str, str] = {}
    try:
        manifest = registry.build(feature_root)
    except registry.MaterialError as exc:
        raise FlowError(f"{exc}——材料索引算不出来就说不出上游变没变") from exc
    for v in registry.current(manifest["sources"]):
        if v["kind"] != "answer":
            seen[f"source:{v['source_id']}"] = v["original"]["sha256"]
    # 当前阅读稿与直接原文按盘上字节比：人直接改了它也是变化，不因登记还没跟上就算没变
    for rel in sorted({*manifest.get("drafts", {}), *importer.DIRECT}):
        if (feature_root / rel).is_file():
            seen[f"current:{rel}"] = registry.file_digest(feature_root / rel) or ""
    for rel in (Path(*p) for p in PRODUCTS):
        path = feature_root / rel
        key = rel.as_posix()
        if not path.exists():
            continue
        try:
            seen[key] = registry.file_digest(path) or ""
        except OSError as exc:
            unreadable[key] = str(exc)
    return seen, unreadable


def _baseline(records: list[tuple[str, dict]]) -> dict[str, str] | None:
    """上次已处理的版本。没有就是没有——**首次不能判「历史没变过」**。

    只认 closed：open 的那一条说明上一轮没走完，它的清单是「开始时的样子」，
    拿它当基准会把上一轮自己改的东西算成这一轮的新变化。
    """
    for _, rec in reversed(records):
        if rec.get("status") == "closed" and isinstance(rec.get("files"), dict):
            return {str(k): str(v) for k, v in rec["files"].items()}
    return None


def _compare(current: dict[str, str], base: dict[str, str] | None,
             unreadable: dict[str, str]) -> dict:
    """与基准比：新增 / 修改 / 删除。基准缺席时**如实说不知道**，不报「无变化」。

    读不到的那几份不进任何一类：它们上次在、这次没读出来，**那不是删除**，
    是这一轮对它们判不了。混进 `removed` 的话，模型会拿着「上游删了它」去删下游功能。
    """
    if base is None:
        return {"complete": False, "added": [], "modified": [], "removed": [],
                "unknown": sorted(current)}
    return {"complete": True,
            "added": sorted(k for k in current if k not in base),
            "modified": sorted(k for k in current if k in base and current[k] != base[k]),
            "removed": sorted(k for k in base if k not in current and k not in unreadable),
            "unknown": []}


def _mirror(feature_root: Path, owned: dict[str, str], dest: Path) -> int:
    """本次执行前本扩展拥有的那几份的原字节，恢复据它写回。**先存够再往下走**：存不下就别开始。

    受保护件不进镜像：恢复从不改写它们。流程契约另存一份，只给收口核「开轮时的登记状态」用。
    """
    for rel in [*owned, "/".join(CONTRACT)]:
        src = feature_root / rel
        if src.is_file():
            (dest / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, dest / rel)
    return len(owned)


def _write_diffs(feature_root: Path, base_dir: Path | None, changed: list[str], dest: Path) -> int:
    """能取到正文的，写一份逐行差异。取不到旧正文就只留清单——**不编差异**。

    旧正文的来源是上一条 closed 记录的 `after/`；没有它时，这一轮只能说「这几份变了」，
    说不出「变成什么」。那是事实，写成一句比伪造一段 diff 有用。
    """
    if base_dir is None or not base_dir.is_dir():
        return 0
    written = 0
    for rel in changed:
        old = base_dir / rel
        new = feature_root / rel
        if not old.is_file() or not new.is_file():
            continue
        a = old.read_text(encoding="utf-8", errors="replace").splitlines(keepends=True)
        b = new.read_text(encoding="utf-8", errors="replace").splitlines(keepends=True)
        text = "".join(difflib.unified_diff(a, b, fromfile=f"上次/{rel}", tofile=f"现在/{rel}"))
        if not text.strip():
            continue
        out = dest / (rel.replace("/", "__") + ".diff")
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text, encoding="utf-8")
        written += 1
    return written

def _contract(feature_root: Path) -> dict:
    contract = load(feature_root)
    if contract is None:
        raise FlowError("这个单没走过 /story：先跑 `story_flow.py init`，"
                        "update 更新的是已经存在的产物")
    return contract


def _resume(records: list[tuple[str, dict]]) -> dict | None:
    """上一轮还开着：**不新建镜像**——新的会把旧的恢复依据盖掉。"""
    for rid, rec in reversed(records):
        if rec.get("status") in ACTIVE:
            return {"comparison": "resume", "update": rid,
                    "notes": f"AR/story-src/updates/{rid}/update-notes.md",
                    "action": f"上一次 update（{rid}）还开着：先读它的 update-notes 与 before/ "
                              "接着做完，或按它的记录还原现场。不新建这一轮的镜像。"}
    return None


def _collect(feature_root: Path, contract: dict, records: list[tuple[str, dict]]) -> dict:
    """输入一次收齐：交付件与上游正文对上次的差异、读不到的、收件箱的材料事实、上次以来新导入的原件。

    `inputs` 与 `prepare` 读的是同一份——两处各收一遍，迟早一处说有变化、一处说没有。
    材料事实就是 init 的第一级关卡用的那两个（`material_state`），不另算一套。
    """
    current, unreadable = _scan(feature_root)
    diff = _compare(current, _baseline(records), unreadable)
    rounds = contract.get("rounds") or []
    last = rounds[-1] if rounds else {}
    state = material_state(feature_root, last)
    review_inputs = _review_inputs(feature_root)
    # 没登记过材料基准不算「变了」：那是轮次自己缺指纹，由流程契约的判据报
    registered = bool((last.get("materials") or {}).get("digest"))
    return {"current": current, "unreadable": unreadable, "diff": diff,
            "changed": diff["added"] + diff["modified"] + diff["removed"],
            "superseded_hint": _superseded_hint(feature_root, state["pending"]),
            "pending": state["pending"], "materials_changed": registered and state["changed"],
            "imported": _imported_since(feature_root, records),
            "review_inputs": review_inputs, "review_new": _review_new_since(records, review_inputs)}


def _sources(feature_root: Path) -> list[dict]:
    """已导入的来源版本（来源、版本号、原件摘要、类、目录），取自材料索引；收口时记下，下次据它找新导入的。

    读不出索引就报，不当成「没有新料」：那会让人以为上次以来什么都没导入。
    """
    try:
        manifest = registry.read(feature_root)
    except registry.MaterialError as exc:
        raise FlowError(f"{exc}——读不出材料索引就说不出上次以来导入了哪些版本") from exc
    return [{"source_id": s["source_id"], "version": v["version"], "sha256": v["original"]["sha256"],
             "class": s.get("class"), "dir": v.get("dir")}
            for s in manifest.get("sources") or [] if s.get("kind") != "answer" for v in s.get("versions") or []]


def _imported_since(feature_root: Path, records: list[tuple[str, dict]]) -> list[dict]:
    """上一次收口以来新导入的来源版本，**含只取图的**：是不是带来了业务变化由模型读原件判。
    还没有收口过的轮次就没有版本清单可比，不列——比较本身已报「没有上次已处理的版本」，由模型通读现有来源。"""
    closed = _latest(records, "closed")
    if not closed:
        return []
    seen = {(s.get("source_id"), s.get("version")) for s in (closed[1].get("sources") or [])}
    return [s for s in _sources(feature_root) if (s["source_id"], s["version"]) not in seen]


def _superseded_hint(feature_root: Path, pending: list[str]) -> list[dict]:
    """收件箱里的新件可能取代的已有来源：同类的来源。**只列，不判**——是不是新版由你读了定。

    放在同一位置的改版导入后自动成为同一来源的新版本；换了位置或名字的件是新来源，旧来源留在索引里可查，
    设计依据哪一版由设计采用决定，不靠移走旧原件。新件还没归类时列出全部已有来源。
    """
    try:
        manifest = registry.build(feature_root)
    except registry.MaterialError as exc:
        raise FlowError(f"{exc}：修正后再跑") from exc
    classes = {i["path"]: i.get("class") for i in manifest.get("inbox", [])}
    known = [(s["source_id"], s.get("class")) for s in manifest.get("sources", []) if s.get("kind") != "answer"]
    out = []
    for new in pending:
        cls = classes.get(new)
        olds = sorted(sid for sid, c in known if cls is None or c == cls)
        if olds:
            out.append({"new": new, "same_class": olds,
                        "note": f"若 {new} 是其中某个来源的新版，读了在影响分析里写明；设计改依据哪一版由设计修订决定"})
    return out


RECEIPT = ("AR", "story-src", "fetched.json")


def _receipt(feature_root: Path) -> dict | None:
    """最近一次取材的回执。**原样转交**：取到没有、与本地是否相同由对接层写明，这里不判。"""
    path = feature_root / Path(*RECEIPT)
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8").lstrip("\ufeff"))
    except ValueError as exc:
        raise FlowError(f"{'/'.join(RECEIPT)} 读不出来（{exc}）：重跑取材，它会重写回执") from exc


def _fetched_this_round(feature_root: Path, contract: dict,
                        records: list[tuple[str, dict]]) -> bool:
    """这一轮取过上游没有：回执里的取材时刻晚于上一轮 update 收口（或成文登记）的那一刻。"""
    path = feature_root / Path(*RECEIPT)
    if not path.is_file():
        return False
    at = str((_receipt(feature_root) or {}).get("fetchedAt") or "")
    try:
        fetched = datetime.fromisoformat(at.replace("Z", "+00:00"))
    except ValueError:
        fetched = None
    if fetched is None or fetched.tzinfo is None:
        raise FlowError(f"{'/'.join(RECEIPT)} 的取材时刻 fetchedAt 不是带时区的 ISO 8601 时刻（{at or '缺失'}）："
                        "对接层按合同写回执，重跑取材")
    closed = _latest(records, "closed")
    stamp = (closed[1].get("closed_at") if closed else None) or contract.get("story_written_at")
    return not stamp or fetched >= datetime.fromisoformat(stamp)


def cmd_update_inputs(feature_root: Path, feature: str, project_root: Path) -> dict:
    """输入阶段：**报告，不建任何东西**。人还没说要不要补料，现在比出来的不是最终的变化。

    在流程契约上记一笔 `update.stage = inputs`：路由据它把这一次停在第一级关卡——
    与 init 同一个关卡、同一份侧车、同一条 `decide`，问的是这一次要不要补料。
    """
    contract = _contract(feature_root)
    records = _records(feature_root)
    resumed = _resume(records)
    if resumed:
        return {**resumed, "paths": _paths(project_root, feature_root)}
    system = system_requirement(feature)
    if system and not _fetched_this_round(feature_root, contract, records):
        # 系统上的评审回稿与改版正文只能经取材进来：没取就比，比出来的是上一次的世界
        raise FlowError("系统需求这一轮还没取上游：先按 SKILL「更新」② 取上游，落点用 "
                        "`update --action status` 返回的 paths，取完再报输入")
    facts = _collect(feature_root, contract, records)
    contract["update"] = {**(contract.get("update") or {}), "stage": "inputs", "inputs_at": now(),
                          "inputs_from": len(round_gates(contract))}
    save(feature_root, contract)
    review_inputs = _review_states(facts["review_inputs"])
    review_new = _review_states(facts["review_new"])
    hints = _review_gap_hint(facts["review_inputs"])
    listed = "、".join(f"{e.get('system_item') or e.get('path')}（{e['state']}）" for e in review_inputs)
    return {"stage": "inputs", "paths": _paths(project_root, feature_root), "changed": facts["changed"], "unreadable": facts["unreadable"],
            "baseline": facts["diff"]["complete"], "pending": facts["pending"],
            "superseded_hint": facts["superseded_hint"],
            "materials_changed": facts["materials_changed"], "imported": facts["imported"],
            "review_inputs": review_inputs, "review_new": review_new,
            "upstream": _receipt(feature_root) if system else None,
            "action": ("`upstream` 是最近一次取材的回执，展示它的时刻；本次取材成功与否以那次取材自己的结果为准。"
                       if system else "本地需求没有上游；")
                      + (f"评审用途区的原件：{listed}——逐件读原件、在 notes 记去向；缺失或摘要不符的先补回原件或重新取材。"
                         + (f"缺件去向：{hints}。" if hints else "") if review_inputs else "")
                      + "`review_inputs` 是评审用途区已取得/失败/系统上没有/缺原件/摘要不符/未读的件，逐件读原件、在 notes 记去向。"
                      "按 `rules/init_analysis.md` S2a 盘点手上的料，缺口写进 `.material-gaps.json`，"
                      "跑 `status` 取问法，问人这一次要不要补料，**停等**。人答了 → `decide` 记原话 → "
                      "收件箱有新原件先导入 → `round` 登记到本轮 → `update --action prepare --result <materials|documents>`"}


def _set_result(root: Path, rec: dict, result: str) -> None:
    """续做中的一轮换终点：取材可以升成要同步人读件，反过来不行——已有人读件受影响就是 documents。"""
    was = rec.get("requested_result")
    if result == was:
        return
    if was == "documents":
        raise FlowError("这一轮登记的请求是 documents（要同步人读件），只能从 materials 改为 documents：终点由人的请求与受影响的已有结果定")
    rec["requested_result"] = result
    (root / "record.json").write_text(json.dumps(rec, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _carry_start(feature_root: Path, feature: str, rid: str, rec: dict) -> str | None:
    """把 begin 暂存的开始时刻移进这一轮 record：record 已有就只清暂存；没有就读暂存、写进 record 存盘成功后再清。
    读不出或写不进都保留暂存、返回原因——下一次 prepare 或收口照原值再移，不换成重试那一刻；业务照常继续。"""
    try:
        if not rec.get("started_at"):
            started = usage.update_start(feature_root, feature)
            if not started:
                return None                 # 本来就没有 begin：这一轮的计时缺口，不拿开轮时刻补
            (_updates_dir(feature_root) / rid / "record.json").write_text(
                json.dumps({**rec, "started_at": started}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            rec["started_at"] = started
        usage.drop_update_start(feature_root, feature)
    except (usage.UsageError, FlowError, OSError) as exc:
        return f"这一轮 update 的开始时刻还没移进记录（{exc}）：暂存保留着，下一次 prepare 或收口时照原值再移"
    return None


def cmd_update_prepare(feature_root: Path, feature: str, result: str | None) -> dict:
    """输入定了之后比一遍、开这一轮、该留的留下、该说的说清楚。

    `result` 是这一轮请求的终点，照人的请求记：只取材与澄清、没有已有人读件受影响的是 materials，
    其余是 documents。

    `comparison` 直说比出来的是哪一种：

    - `resume`   上一轮还开着。**不新建镜像**——新的会把旧的恢复依据盖掉；
    - `unchanged` 上游来源与交付件都没变、也没有新导入的版本：照常开轮，要不要改由模型按原文与人的这次要求判；
    - `incomplete` 比较基准缺席或来源读不到：说清可查与不可查的范围，交模型判当前一致性；
    - `changed`  有变化：本轮镜像留着不动，差异与位置交给模型。

    **返回的全是机械事实**：哪些来源与文件跟上次不一样、新导入了哪些版本、镜像在哪。
    这些事实不表示任何业务结论——「变化意味着什么」由模型读原文回答。
    """
    contract = _contract(feature_root)
    update = contract.get("update") or {}
    if update.get("stage") == "inputs":
        answer = inputs_answer(contract)
        if not answer or answer.get("outcome") != "accepted":
            raise FlowError("输入阶段还没问过人要不要补料：按 `status` 的下一步在第一级关卡停一次，"
                            "人答了、料登记进本轮，再跑 prepare")
    if result not in RESULTS:
        raise FlowError("prepare 要带 --result materials|documents：按人这次的请求记本轮终点——只取材与澄清、"
                        "没有已有人读件受影响的是 materials，其余是 documents")
    records = _records(feature_root)
    resumed = _resume(records)
    if resumed:
        rid, rec = _latest(records, None, ACTIVE)
        _set_result(_updates_dir(feature_root) / rid, rec, result)
        _refresh_unresolved_bases(feature_root, contract, _updates_dir(feature_root) / rid, rec)
        gap = _carry_start(feature_root, feature, rid, rec)
        return {**resumed, "requested_result": rec.get("requested_result"),
                "comparison_bases": rec.get("comparison_bases") or [],
                **({"usage_error": gap} if gap else {})}

    facts = _collect(feature_root, contract, records)
    if facts["pending"]:
        raise FlowError("来源收件箱里还有没导入的件，先导入、`round` 登记到本轮，再 prepare："
                        + "、".join(facts["pending"]))
    current, unreadable, diff, changed = (facts["current"], facts["unreadable"],
                                          facts["diff"], facts["changed"])
    pending, imported = facts["pending"], facts["imported"]
    review_inputs, review_new = facts["review_inputs"], facts["review_new"]

    # id 用时间是为了人一眼看得出先后；撞名就加序号，**不把「同一秒跑了两次」做成失败**。
    stem = now().replace("-", "").replace(":", "").replace("T", "-")[:15]
    rid, n = stem, 1
    while (_updates_dir(feature_root) / rid).exists():
        n += 1
        rid = f"{stem}-{n}"
    root = _updates_dir(feature_root) / rid
    before = root / "before"
    before.mkdir(parents=True)
    owned = _owned(feature_root)
    mirrored = _mirror(feature_root, owned, before)
    snapshotted = _snapshot_review_inputs(feature_root, review_inputs, before)
    comparison_bases = _snapshot_comparison_bases(feature_root, contract, review_inputs, before)

    base_dir = None
    for prev_id, rec in reversed(records):
        if rec.get("status") == "closed":
            cand = _updates_dir(feature_root) / prev_id / "after"
            base_dir = cand if cand.is_dir() else None
            break
    diffs = _write_diffs(feature_root, base_dir, diff["added"] + diff["modified"], root / "diff")

    prev_closed = _last_valid_closed(records)
    contract["update"] = {"open": rid, "opened_at": now(), **({"last_closed": prev_closed} if prev_closed else {})}
    save(feature_root, contract)
    # 这一笔是本层自己的记号（路由据它改去向）。镜像里那份一起更新：
    # 不同步的话，每次 restore 都会把流程契约报成「有人在这之后改过」，
    # 而改它的正是我们自己——真正的冲突会被这条噪声埋掉。
    shutil.copyfile(feature_root / Path(*CONTRACT), before / Path(*CONTRACT))
    record = {"id": rid, "opened_at": now(), "status": "open", "requested_result": result,
              "owned_before": owned, "owned_after": None,
              "files": current, "unreadable": unreadable, "comparison": diff, "sources": _sources(feature_root),
              "review_inputs": review_inputs,
              "review_new_count": len(review_new),
              "comparison_bases": comparison_bases,
              "materials": {"pending": pending, "changed": facts["materials_changed"],
                            "imported": imported},
              "mirror": {"path": f"AR/story-src/updates/{rid}/before", "files": mirrored,
                         "review_inputs": snapshotted}}
    (root / "record.json").write_text(json.dumps(record, ensure_ascii=False, indent=2) + "\n",
                                      encoding="utf-8")
    # 这一轮的工作起点由 update 开头的 begin 暂存，开轮时移进 record（opened_at 仍是开轮这一刻）
    gap = _carry_start(feature_root, feature, rid, record)

    material = bool(pending or facts["materials_changed"] or imported)
    kind = ("changed" if (changed or material or review_new)
            else "incomplete" if (not diff["complete"] or unreadable) else "unchanged")
    lines = []
    if changed:
        lines.append("变了的：" + "、".join(changed))
    if facts["materials_changed"]:
        lines.append("材料指纹与本轮登记的对不上：先 `round` 登记到本轮")
    if review_inputs:
        lines.append("评审用途区的原件（已取得/失败/系统上没有/缺原件/摘要或身份不符/未读）：" + "、".join(
            f"{e.get('path') or e.get('system_item')}（{_review_states([e])[0]['state']}）" for e in review_inputs)
            + "——逐件读原件，在 update-notes 记「输入原件位置→处理/理由→Story 位置或原生目标」")
    hint = _review_gap_hint(review_inputs)
    if hint:
        lines.append("缺件去向：" + hint)
    if review_new:
        lines.append(f"本次新到或变过的评审输入 {len(review_new)} 件：原样保在只读 before/，首次改写 Story 前按 update 输入阶段三方方法核共同底稿与两边变化")
    if not diff["complete"]:
        lines.append("没有上次已处理的版本可比：这一轮说不出「原来怎么写」，"
                     "按当前材料与产物核一致性，别补造历史")
    if unreadable:
        lines.append("读不到：" + "、".join(f"{k}（{why}）" for k, why in unreadable.items())
                     + "——这是缺口，不是「没有变化」，更不是「它被删了」")
    if imported:
        lines.append("上次以来新导入的来源版本：" + "、".join(f"{s['dir']}（{s['class']}）" for s in imported)
                     + "——读原件判它带没带来业务变化；只取图的原件正文不作依据")
    if kind == "unchanged":
        lines.append("与上次已处理的版本逐份比过没有变化：按原文与人这次的要求判要不要改，"
                     "没有业务变化时 update-notes 写明比过什么、为什么不用改，照常收口")
    log(f"update {rid}：镜像 {mirrored} 份、评审输入 {snapshotted} 份、差异 {diffs} 份")
    return {"comparison": kind, "update": rid, "requested_result": result, "changed": changed, "pending": pending,
            "imported": imported, "superseded_hint": facts["superseded_hint"],
            "review_inputs": _review_states(review_inputs),
            "comparison_bases": comparison_bases,
            "unreadable": unreadable, "baseline": diff["complete"], "diffs": diffs,
            "mirror": record["mirror"]["path"],
            "action": "；".join(lines) + f"。原貌留在 AR/story-src/updates/{rid}/before/，"
                      "处置方法见 phases/update.md", **({"usage_error": gap} if gap else {})}


# ---------------------------------------------------------------------------
# 施工事实：需求关联的蓝图有哪些施工单位，各阶段有没有产物、闭没闭环。**只读报告**：施工归 Framework，
# update 不推进、不因它挡收口。
#
# 施工单位由原生读蓝图时列出（身份、原生目录与各阶段报告目录，同一次调用）；阶段读 harness 自己写在报告目录里的
# `summary.json`——它是只读投影，不是我们的账。读不出来就说读不出来：闭没闭环这件事不许猜，猜错的方向是「以为闭了」。
PHASES = ("spec", "plan", "coding", "review", "ut", "testing")


def _unit_facts(feature_root: Path, project_root: Path | None = None) -> list[dict]:
    """需求还没有蓝图时为空列表；蓝图读不过时报原生问题。蓝图与需求同根，标识就是需求标识。"""
    if not blueprint_exists(feature_root):
        return []
    blueprint = feature_root.name
    from flow import native  # noqa: PLC0415 —— 施工单位由原生读蓝图时列出
    project_root = project_root or native.project_root_of(feature_root)
    read = native.call(project_root, "blueprint", "--blueprint", str(blueprint), "--purpose", "draft", "--summary",
                       "--report-phases", ",".join(PHASES))
    if read.get("status") != "ok":
        return [{"blueprint_id": blueprint, "readable": False, "why": native.issues_text(read) or read.get("status")}]
    out = []
    for u in read.get("units") or []:
        phases = _phase_facts(u.get("phase_reports") or [], _evidence(project_root, u["feature_id"]))
        disposition = _disposition(project_root, u["feature_id"], [x["phase"] for x in phases if x.get("readable")])
        out.append({"change_unit_id": u["change_unit_id"], "feature_id": u["feature_id"], "path": u["path"],
                    "phases": _current(phases, disposition), "disposition": disposition})
    return out


def _disposition(project_root: Path, feature_id: str, chain: list[str]) -> dict:
    """施工单位已有阶段此刻的原生当前处置：阻断完成、阻断发布与可披露各列一份，普通完成与发布资格照原生给。
    还没有阶段时为空集合；读不出记 unknown，不当作可以完成。"""
    if not chain:
        return {"status": "ok", "completion_eligible": None, "release_ready": None,
                "completion_blocking": [], "release_blocking": [], "disclosed": []}
    from flow import native  # noqa: PLC0415
    got = native.call(project_root, "disposition", "--feature", feature_id, "--phases", ",".join(chain))
    if got.get("status") != "ok":
        return {"status": "unknown", "why": native.issues_text(got) or got.get("status")}
    keep = ("status", "completion_eligible", "release_ready", "completion_blocking", "release_blocking", "disclosed")
    return {k: got.get(k) for k in keep}


def _current(phases: list[dict], disposition: dict) -> list[dict]:
    """每阶段这一刻算不算完成：历史闭环、证据新鲜、且原生当前处置里没有落在它身上的完成阻断。
    历史 closure 原样保留；处置读不出时一律不算当前。"""
    out = []
    for x in phases:
        if not x.get("readable"):
            out.append(x)
            continue
        blocking = [{"id": b["id"], "action": b["action"], "detail": b["detail"]}
                    for b in disposition.get("completion_blocking") or [] if x["phase"] in (b.get("phase"), b.get("owner"))]
        known = disposition.get("status") == "ok"
        out.append({**x, "blocking": blocking,
                    "current": x["current"] and known and not blocking})
    return out


def _evidence(project_root: Path, feature_id: str) -> dict[str, str]:
    """施工单位各阶段的原生证据此刻是否仍有效（按阶段顺序重算，上游不新鲜传染下游）；读不出整体记为 unknown。"""
    from flow import native  # noqa: PLC0415
    got = native.call(project_root, "phase-evidence", "--feature", feature_id, "--phases", ",".join(PHASES))
    if got.get("status") != "ok":
        return {p: "unknown" for p in PHASES}
    return {r.get("phase"): str(r.get("verdict")) for r in got.get("results") or []}


def _phase_facts(reports: list[dict], evidence: dict[str, str]) -> list[dict]:
    """每阶段按原生报告目录读 summary；目录解析不了是读不出，还没生成的阶段不列。
    `current` 先按闭环且原生证据此刻新鲜给出，再由 `_current` 并上原生当前处置：历史闭环保留，证据变了或当前还有必修、
    待核的不算这一轮的完成，交回里照实列出。"""
    out = []
    for r in reports:
        phase = r["phase"]
        if r.get("error"):
            out.append({"phase": phase, "readable": False, "why": f"报告目录解析不了：{r['error']}"})
            continue
        summary = Path(r["dir"]) / "summary.json"
        if not summary.is_file():
            continue
        try:
            data = json.loads(summary.read_text(encoding="utf-8").lstrip("\ufeff"))
        except (OSError, ValueError) as exc:
            out.append({"phase": phase, "readable": False, "why": str(exc)})
            continue
        fresh = evidence.get(phase, "unknown")
        out.append({"phase": phase, "readable": True, "closure": data.get("closure_status"),
                    "verdict": data.get("verdict"), "subject": data.get("verifier_subject_id"), "evidence": fresh,
                    "current": data.get("closure_status") == "closed" and fresh == "fresh"})
    return out


def _phase_open(p: dict) -> bool:
    """阶段自身的问题：读不出、没闭环、原生证据此刻不新鲜，或原生当前完成阻断落在这个阶段上。"""
    return p.get("readable") is False or p.get("closure") != "closed" or p.get("evidence") != "fresh" or bool(p.get("blocking"))


def _disposed(items: list[dict] | None) -> list[dict]:
    return [{k: b.get(k) for k in ("id", "phase", "owner", "action", "detail")} for b in items or []]


def stale_units(units: list[dict]) -> list[dict]:
    """施工单位此刻要交代的事，阶段与单位分列。历史闭环保留在 units 里；蓝图读不出时施工影响未知，照实列出。

    - `phases`：有自身问题的阶段，`from` 是最早的那一个；
    - `unit`：原生当前处置里不落在已列阶段上的完成阻断（如 `phase='*'` 的单位级阻断）、只限制发布的阻断与可披露事项；
    - `disposition_unknown`：处置读不出的原因——此刻不能当作已完成，也不据此认定哪个阶段要重做。"""
    out = []
    for u in units:
        if u.get("readable") is False:
            out.append({"blueprint_id": u.get("blueprint_id"), "why": u.get("why"), "phases": []})
            continue
        phases = u.get("phases") or []
        old = [p for p in phases if _phase_open(p)]
        d = u.get("disposition") or {}
        listed = {p["phase"] for p in phases}
        unit = {"completion_blocking": _disposed([b for b in d.get("completion_blocking") or []
                                                  if not {b.get("phase"), b.get("owner")} & listed]),
                "release_blocking": _disposed(d.get("release_blocking")),
                "disclosed": _disposed(d.get("disclosed"))}
        unit = {k: v for k, v in unit.items() if v}
        unknown = d.get("why") if d.get("status") == "unknown" else None
        if not (old or unit or unknown):
            continue
        out.append({"change_unit_id": u["change_unit_id"], "feature_id": u["feature_id"],
                    **({"from": old[0]["phase"]} if old else {}),
                    "phases": [{"phase": p["phase"], "evidence": p.get("evidence"), "closure": p.get("closure"),
                                "blocking": p.get("blocking") or [],
                                **({"why": p["why"]} if p.get("readable") is False else {})} for p in old],
                    **({"unit": unit} if unit else {}),
                    **({"disposition_unknown": unknown} if unknown else {})})
    return out


def stale_text(stale: list[dict]) -> str:
    """受影响 CU 与接手动作：阶段问题、单位完成阻断、发布限制、披露事项、处置读不出各说各的去处，不称可以沿用旧 Plan。"""
    if not stale:
        return ""
    def todo(items: list[dict]) -> str:
        return "、".join(f"{b['id']}（{b['action']}{'，负责方 ' + b['owner'] if b.get('owner') else ''}）" for b in items)

    def phase(p: dict) -> str:
        extra = f"，当前要处理 {todo(p['blocking'])}" if p.get("blocking") else ""
        return f"{p['phase']}（证据 {p.get('evidence') or '读不出'}{extra}）"

    labels = (("completion_blocking", "单位完成受阻"), ("release_blocking", "只限制发布"), ("disclosed", "交付时要披露"))
    rows, kinds = [], set()
    for s in stale:
        if "change_unit_id" not in s:
            rows.append(f"蓝图 {s['blueprint_id']} 读不出（{s['why']}），施工单位受不受影响未知")
            kinds.add("phases")
            continue
        unit = s.get("unit") or {}
        parts = [f"阶段 {'、'.join(phase(p) for p in s['phases'])}"] if s["phases"] else []
        parts += [f"{label}：{todo(unit[key])}" for key, label in labels if unit.get(key)]
        if s.get("disposition_unknown"):
            parts.append(f"当前处置读不出（{s['disposition_unknown']}）")
        rows.append(f"{s['change_unit_id']}（{s['feature_id']}）：" + "；".join(parts))
        kinds.update(key for key, _ in labels if unit.get(key))
        if s["phases"]:
            kinds.add("phases")
        if s.get("disposition_unknown"):
            kinds.add("unknown")
    follow = {"phases": "有阶段问题的，本轮授权到 Plan 就从最早未完成的阶段重新取原生输入、落实变更并闭环到 Plan 才算同步，"
                        "没有施工授权的交施工负责人从这些阶段接手，不沿用旧 Plan",
              "completion_blocking": "单位完成阻断按原生给的负责方与动作处理，不重做没受影响的业务阶段",
              "release_blocking": "发布阻断只限制发布，普通完成照原生结论",
              "disclosed": "披露事项在交付时照实写明，不当作缺陷",
              "unknown": "处置读不出的单位此刻不能当作已完成，读取恢复后再判，不据此重做阶段"}
    return ("施工单位此刻还有要交代的事（历史闭环保留）：" + "；".join(rows) + "。"
            + "；".join(text for key, text in follow.items() if key in kinds) + "。")


def _paths(project_root: Path, feature_root: Path) -> dict:
    """本需求的本地位置（绝对路径）：人补料放进来源收件箱，系统取材落到收件箱下这一次的批次目录；
    人的评审意见与被改 Story 放现收件箱的评审用途区，由 update 取得（材料导入不读它）。"""
    inbox = importer.inbox_of(feature_root)
    return {"project_root": project_root.resolve().as_posix(),
            "feature_root": feature_root.resolve().as_posix(),
            "inbox": inbox.resolve().as_posix(),
            "review_inbox": review_inbox(feature_root).resolve().as_posix(),
            "fetch_batch": (inbox / f"fetch-{datetime.now().strftime('%Y%m%d-%H%M%S')}").resolve().as_posix()}


def _review_states(entries: list[dict]) -> list[dict]:
    """评审输入给人看的逐件事实：已取得 / 失败 / 系统上没有 / 缺原件 / 摘要不符 / 归属不明 / 未读，各带来源与去向。"""
    label = {"fetched": "已取得", "same": "已取得", "failed": "失败", "absent": "系统上没有",
             "missing": "缺原件", "unreadable": "摘要或身份不符", "local": "未读",
             "unclear": "归属不明", "batch_unreadable": "回执损坏"}
    return [{**e, "state": label.get(str(e.get("status")), "未读")} for e in entries]


def _review_gap_hint(entries: list[dict]) -> str:
    """缺件与身份不符的逐件去向：缺哪一件、从哪个批次重新取回或核实。都核明时返回空串。"""
    rows = []
    for e in entries:
        if str(e.get("status")) not in ("missing", "unreadable", "unclear", "batch_unreadable"):
            continue
        what = e.get("system_item") or e.get("path") or "该批次文件"
        where = e.get("batch") or "本次取材批次"
        rows.append(f"缺 {what}：从 {where} 重新取回或核实")
    return "；".join(rows)


def _latest(records: list[tuple[str, dict]], status: str | None = None,
            among: tuple[str, ...] = ()) -> tuple[str, dict] | None:
    for rid, rec in reversed(records):
        if (status is None and not among) or rec.get("status") == status or rec.get("status") in among:
            return rid, rec
    return None


def cmd_update_status(feature_root: Path, feature: str, project_root: Path) -> dict:
    """现在有没有开着的更新、上一次做到哪、说明在哪。**只报事实，不判对错。**"""
    records = _records(feature_root)
    openest = _latest(records, None, ACTIVE)
    closed = _latest(records, "closed")
    units = _unit_facts(feature_root, project_root)
    out = {"rounds": len(records), "units": units, "stale_units": stale_units(units),
           "stage": ((load(feature_root) or {}).get("update") or {}).get("stage"),
           "paths": _paths(project_root, feature_root)}
    if openest:
        rid, rec = openest
        notes = _updates_dir(feature_root) / rid / "update-notes.md"
        out.update(open=rid, opened_at=rec.get("opened_at"), requested_result=rec.get("requested_result"),
                   restore_conflicts=rec.get("restore_conflicts") or [],
                   notes=f"AR/story-src/updates/{rid}/update-notes.md" if notes.is_file() else None,
                   action=(f"更新 {rid} 还开着。"
                           + (f"上次恢复留下 {len(rec['restore_conflicts'])} 份冲突，处理完再恢复或收口。"
                              if rec.get("status") == "restore_conflicted" else "")
                           + ("说明在 update-notes.md，接着做完或 restore 还原现场。"
                              if notes.is_file()
                              else "还没有 update-notes.md——close 要绑定它，先把本轮判断写下来。")))
        return out
    out.update(open=None,
               last_closed=closed[0] if closed else None,
               action=("没有开着的更新。" + ("上一次已收口，可以起新的一轮。" if closed
                                             else "这个单还没有做过 update。")))
    return out


#: 本轮设计评审反馈的落点（blueprint-review-feedback@1），相对本轮目录；还没有开着的更新时，
#: 首次问答的反馈落在本轮 init 的问法答复目录（`AR/story-src/answers/`），不要求先伪造一次 update。
FEEDBACK = "design-feedback.json"
ANSWERS_FEEDBACK = ("AR", "story-src", "answers", FEEDBACK)


def _feedback_observed(feature_root: Path, fb: dict) -> list[dict]:
    """每条反馈现在的观察：候选资格照提交时记下的，当前蓝图里来源精确指向它的决定照原生读。

    有相关决定不等于接受：负责方的实际回复记在本轮 update-notes，接受与否由模型读它与当前设计判；这里一律是「待确认」。
    """
    from flow import native  # noqa: PLC0415 —— 只有这一步读原生蓝图
    ids = [item["feedback_id"] for item in fb.get("items", [])]
    out = native.call(native.project_root_of(feature_root), "feedback-related", "--blueprint", fb["blueprint_id"],
                      "--ref", fb["ref"], stdin=ids)
    related = out.get("related") or {}
    return [{**item, "state": "待确认", "related_decisions": related.get(item["feedback_id"], [])} for item in fb.get("items", [])]


def _feedback_file(feature_root: Path, records: list[tuple[str, dict]]) -> tuple[str | None, dict | None, Path, str]:
    """这一轮的反馈文件：开着 update 时在本轮目录，首次问答时在 init 轮的答复目录。返回轮次、记录、绝对路径与展示路径。"""
    active = _latest(records, None, ACTIVE)
    if active:
        rid, rec = active
        return rid, rec, _updates_dir(feature_root) / rid / FEEDBACK, f"AR/story-src/updates/{rid}/{FEEDBACK}"
    return None, None, feature_root.joinpath(*ANSWERS_FEEDBACK), "/".join(ANSWERS_FEEDBACK)


def _evidence_ref_problem(project_root: Path, feature_root: Path, ref: object, fid: str) -> str | None:
    """事实补充等条目的 evidence_refs 指回真实原件：需求目录或工程根内的相对路径要读得到，稳定地址由原生解析。"""
    text = str(ref or "").strip()
    if not text:
        return None
    raw = text.split("#", 1)[0]
    if raw.startswith(("blueprint:", "view:", "node:", "relation:", "flow:", "decision:", "contract:", "gap:", "evidence:")):
        return None
    path = Path(raw)
    if path.is_absolute() or ".." in path.parts:
        return f"{fid} 的 evidence_refs「{text}」不是工程内的相对路径"
    if (feature_root / path).is_file() or (project_root / path).is_file():
        return None
    return (f"{fid} 的 evidence_refs「{text}」读不到：事实补充要指回真实原件——"
            "本轮评审用途区的原件，或设计问答记下的原话原件")


#: 质询轮的原件：同轮候选、任务与独立回复。它们只证明技术判断，不承担人的授权。
QUESTIONING_FILES = {"candidate.yaml", "task.md", "reply.md"}
#: 原生地址前缀：不是可读原件，由原生解析。
NATIVE_REFS = ("blueprint:", "view:", "node:", "relation:", "flow:", "decision:", "contract:", "gap:", "evidence:")


def _ref_path(feature_root: Path, project_root: Path, ref: object) -> tuple[str | None, str | None]:
    """一条引用归一成需求目录相对路径：需求相对与工程相对指到同一实际路径；`#片段`只留给读者定位。"""
    text = str(ref or "").strip()
    if not text:
        return None, "是空白"
    raw = text.split("#", 1)[0].strip()
    if not raw:
        return None, "只有片段、没有原件路径"
    if raw.startswith(NATIVE_REFS):
        return None, "是原生地址，不是可读原件"
    path = Path(raw)
    if path.is_absolute() or ".." in path.parts:
        return None, "不是本需求内的相对路径"
    if (feature_root / path).is_file():
        return path.as_posix(), None
    full = project_root / path
    if full.is_file():
        try:
            return full.resolve().relative_to(feature_root.resolve()).as_posix(), None
        except ValueError:
            return None, "越出本需求的来源集合（引用的不是本需求目录内的原件）"
    parts = path.parts
    if len(parts) > 3 and parts[0] == "doc" and parts[1] == "features" and parts[2] == feature_root.name:
        return Path(*parts[3:]).as_posix(), None
    return path.as_posix(), None


def _evidence_sources(feature_root: Path, rec: dict | None) -> dict:
    """本次反馈核出处要用的来源集合，**一次取齐**：材料索引登记行 + 本轮 prepare 固定的评审输入。

    init 还没有开过 update，用这次实际取得的评审输入（`_review_inputs` 按当次批次回执核）。
    材料索引读不出不影响读评审输入，但设计问答原话与正式来源的身份核不了，把原因记下来照实报。
    登记行一次算好两种视图：文件行（角色、摘要、聚合 components 与会换版的 reference）与每版登记的
    实际原件（`<来源>@<版本>` → original）；后者是聚合 component 唯一的取证对象。`resolved` 收这一轮
    实际核到的稳定落点，供反馈记录给 owner 复查。
    """
    rows: dict[str, dict] = {}
    originals: dict[tuple[str, int], dict] = {}
    index_error = None
    try:
        manifest = registry.read(feature_root)
    except registry.MaterialError as exc:
        index_error = str(exc)
    else:
        rows = {str(r["path"]): r for r in manifest.get("files") or [] if r.get("path")}
        originals = {(str(s.get("source_id")), v["version"]): dict(v["original"])
                     for s in manifest.get("sources") or [] for v in s.get("versions") or []
                     if isinstance(v, dict) and isinstance(v.get("version"), int) and isinstance(v.get("original"), dict)}
    if rec is not None:
        before = str((rec.get("mirror") or {}).get("path") or "") or None
        entries = rec.get("review_inputs") or []
    else:
        before = None
        entries = _review_inputs(feature_root)
    return {"rows": rows, "originals": originals, "index_error": index_error, "before": before,
            "rec": rec, "resolved": {}, "review": {str(e["path"]): e for e in entries if e.get("path")}}


def _review_ref(feature_root: Path, rel: str, entry: dict,
                sources: dict) -> tuple[str | None, str | None]:
    """本轮 prepare 固定的评审输入：所引路径与完整摘要对得上，且能由本轮 before 原件（系统件另加批次回执）证出同一身份。

    核过记下稳定落点：本轮 before/ 里那一份是 owner 可复查的位置，不依赖随后还会变的收件箱位置；
    prepare 时就没有原件/回执，与随后把它移走，都会在那里分别报出来。
    """
    status = str(entry.get("status") or "")
    if status not in ("fetched", "same", "local"):
        return None, f"在本轮评审输入里的状态是「{status or '缺失'}」，不是已取得、可核的原件"
    sha = str(entry.get("sha256") or "")
    if not sha:
        return None, "在本轮评审输入里没有可核摘要"
    if file_sha256(feature_root / Path(*rel.split("/"))) != sha:
        return None, ("的字节与本轮 prepare 固定时的不一致（摘要漂移）：引用本轮 before/ 里的快照，"
                      "或按当前这一份重新 prepare 再引用")
    rec, place = sources.get("rec"), rel
    if rec is not None:
        why = _before_evidence_problem(feature_root, rec, entry)
        if why:
            return None, why
        mirror = str((rec.get("mirror") or {}).get("path") or "")
        place = rel if rel.startswith(f"{mirror}/") else f"{mirror}/{entry['path']}"
    sources["resolved"][rel] = {"path": place, "sha256": sha}
    return "review", None


def _component_ok(feature_root: Path, component: str, sources: dict) -> bool:
    """聚合稿的一个 component（`<来源>@<版本>`）追到**那一版登记的实际原件**并按完整摘要核过。

    同版其它文件（阅读件、会换版的当前位置）不能代签这一版的原件。
    """
    source_id, _, version = str(component).rpartition("@")
    original = sources.get("originals", {}).get((source_id, int(version))) if version.isdigit() else None
    return bool(original and original.get("path") and original.get("sha256")
                and file_sha256(feature_root / Path(*str(original["path"]).split("/"))) == str(original["sha256"]))


def _registered_ref(feature_root: Path, rel: str, row: dict,
                    sources: dict) -> tuple[str | None, str | None]:
    """材料索引登记行：来源身份、稳定版本行与原件摘要；可变别名落到稳定行，聚合稿追 components。

    可变别名要同时核三件事：别名当前位置的字节与它在索引里的登记一致、索引里的 reference 指向稳定行、
    **稳定文件自身**的字节与稳定行登记一致——只比登记值的话，稳定原件被移走也看不出来。
    """
    have = file_sha256(feature_root / Path(*rel.split("/")))
    if have is None:
        return None, "读不到"
    reference = row.get("reference")
    if isinstance(reference, dict) and reference.get("path"):
        stable = sources["rows"].get(str(reference["path"]))
        if stable is None:
            return None, "是会换版的当前位置，但对应的稳定版本行不在材料索引里：先用 `round` 修好来源登记"
        want = str(stable.get("sha256") or "")
        if have != str(row.get("sha256") or "") or str(reference.get("sha256") or "") != want:
            return None, ("的字节与材料索引登记的当前位置不一致（摘要漂移），或所指稳定版本摘要与稳定行登记值不符："
                          "找回原件，或按实际内容重新导入；后者先用 `round` 修好来源登记")
        located = file_sha256(feature_root / Path(*str(stable.get("path")).split("/")))
        if located is None or located != want:
            return None, (f"所指的稳定版本 {stable.get('path')} "
                          f"{'不在盘上' if located is None else '字节与登记不一致（摘要漂移）'}：找回稳定原件，"
                          "或按实际内容重新导入——只有当前位置的字节核不了这一版的原件")
        row, rel, have = stable, str(stable.get("path")), located
    elif have != str(row.get("sha256") or ""):
        return None, "的字节与材料索引登记的不一致（摘要漂移）：找回原件，或按实际内容重新导入"
    if str(row.get("kind")) == "answer" and str(row.get("role") or "") in ("answer_record", "answer"):
        return "answer", None
    if str(row.get("kind")) == "meeting":
        # 会议阅读稿沿已有同源关系回到原件：同源的会议原件在、字节对得上，身份才成立
        original = next((r for r in sources["rows"].values()
                         if r.get("source_id") == row.get("source_id")
                         and r.get("version") == row.get("version") and r.get("role") == "original"), None)
        if original is None:
            return None, "是会议阅读件，但同源的会议原件不在材料索引里"
        path = Path(*str(original.get("path")).split("/"))
        if file_sha256(feature_root / path) != str(original.get("sha256") or ""):
            return None, f"同源的会议原件 {original.get('path')} 字节与登记不一致（摘要漂移）"
        return "formal", None
    if row.get("components"):
        broken = [c for c in row["components"] if not _component_ok(feature_root, str(c), sources)]
        if broken:
            return None, f"是聚合稿，但合成的版本 {'、'.join(broken)} 追不到该版本登记的原件"
    return "formal", None


def _ref_role(feature_root: Path, project_root: Path, ref: object,
              sources: dict) -> tuple[str | None, str | None]:
    """一条引用的原件身份：answer/review/formal 是可能载有人签的原件；technical 只能作技术佐证。

    核到身份时把这一次的稳定落点记进 `sources["resolved"]`，供反馈记录给 owner 复查；身份不成立时不记。
    """
    rel, why = _ref_path(feature_root, project_root, ref)
    if rel is None:
        return None, why
    entry = sources["review"].get(rel)
    if entry is not None:
        return _review_ref(feature_root, rel, entry, sources)
    before = sources["before"]
    if before and rel.startswith(f"{before}/"):
        inner = rel[len(before) + 1:]
        entry = sources["review"].get(inner)
        if entry is None:
            return None, "是本轮快照路径，但指不回本轮评审输入里的原件"
        return _review_ref(feature_root, rel, entry, sources)
    row = sources["rows"].get(rel)
    if row is not None:
        role, why = _registered_ref(feature_root, rel, row, sources)
        if role:
            land = row.get("reference") if isinstance(row.get("reference"), dict) else row
            sources["resolved"][rel] = {"path": str(land.get("path") or ""), "sha256": str(land.get("sha256") or "")}
        return role, why
    if not (feature_root / Path(*rel.split("/"))).is_file():
        return None, "读不到"
    # 可读但没有来源身份：作者稿、质询回复、蓝图、机器报告与普通工程文件只能作技术佐证
    if "questioning" in Path(rel).parts and Path(rel).name in QUESTIONING_FILES:
        return "technical", "是同轮质询原件，只能随附为技术依据"
    return "technical", "是可读文件，但不是材料索引登记的原件或本轮评审输入，承担不了人的答复"


def _ruling_evidence_problems(project_root: Path, feature_root: Path, refs: list, fid: str,
                              sources: dict) -> list[str]:
    """有权裁决的出处必须落到可能载有人签的原件：人答导出、本轮评审输入，或材料索引登记的原件。

    作者稿与质询回复只能随附为技术依据，不能单独承担人的授权；多条引用允许人的原件与技术佐证并存。
    具体那句话是否支持 owner、target、revision、期限与承诺由蓝图负责方对原件核定，脚本不猜说话人。
    """
    if not refs:
        return [f"{fid} 是有权裁决却没有引用任何原话或原件：把可追到人的原话（已导出人答、实际取得的批注/改稿/转述，"
                "或材料索引登记的原件、会议原件）写进 evidence_refs；没有出处的裁决不进入调和候选"]
    problems, human, technical = [], 0, []
    for ref in refs:
        role, why = _ref_role(feature_root, project_root, ref, sources)
        if role is None:
            problems.append(f"{fid} 的 evidence_refs「{ref}」{why}：权威裁决必须有可读取、可追溯到人的原话原件，"
                            "这一条不具备该裁决资格")
        elif role == "technical":
            technical.append(f"「{ref}」{why}")
        else:
            human += 1
    if not problems and not human:
        if sources.get("index_error"):
            problems.append(f"{fid} 的裁决出处核不了：材料索引读不出（{sources['index_error']}）——"
                            "先跑 `round` 修好来源登记，再引用已取得的人答或含决定的来源原件")
        else:
            problems.append(f"{fid} 的裁决只引了技术或上下文佐证：" + "；".join(technical)
                            + "。作者稿、质询回复、蓝图、机器报告与普通工程文件只能随附为技术依据，不能代替人的答复——"
                            "请引用已取得的人答（`AR/story-src/answers/` 导出的原话）或含决定的来源原件"
                            "（材料索引登记的原件、会议原件、本轮评审输入），或按实际性质提交 opinion/suggestion/fact_supplement")
    return problems

def cmd_update_feedback(feature_root: Path, project_root: Path, questioning_candidate: str | None = None) -> dict:
    """把评审人对设计的反馈交给蓝图负责方：核本轮反馈文件的候选资格，记下结果。

    输入是本轮 Story 批注/改稿/追加/转述或已记下的原话；文件按原生 `blueprint-review-feedback@1` 写，字段即原生字段：
    批次 `artifact/blueprint_id/component_id/source_revision/items`，条目 `feedback_id/kind/source_revision/target_ref/body`，
    事实带 `evidence_refs`，授权裁决带真实的 `authority` 与明确的 `decision`。target_ref 与版本只在这份原生传输件里维护：
    目标已有的用它的稳定地址，新问题还没有 gap 时指向现有 `blueprint:<id>` 并说明受影响范围，由 owner 形成真正的新 gap。
    被评的版本是成文登记记下的蓝图版本；首次反馈带第 7 块给的质询候选路径，由原生按同轮候选核当前目标与版本，
    不能按目录排序猜，也不能把旧稿意见改成当前版本号。
    """
    records = _records(feature_root)
    rid, rec, path, shown = _feedback_file(feature_root, records)
    if not path.is_file():
        raise FlowError(f"还没有 {FEEDBACK}：把评审人对设计的反馈写成 blueprint-review-feedback@1，"
                        f"落点 {shown}，写法见 phases/update.md「设计反馈」")
    raw = path.read_bytes()
    try:
        doc = json.loads(raw.decode("utf-8").lstrip("\ufeff"))
    except ValueError as exc:
        raise FlowError(f"{FEEDBACK} 不是合法 JSON（{exc}）") from exc
    contract = load(feature_root) or {}
    blueprint = feature_root.name if blueprint_exists(feature_root) else None
    if not blueprint:
        raise FlowError("这张单还没有同根蓝图：设计反馈评的是原生蓝图，设计没开始就没有可评的对象")
    candidate = str(questioning_candidate or "").strip()
    reviewed = ((contract.get("story_basis") or {}).get("blueprint_ref") or {}).get("revision")
    digest = file_sha256(path)
    state = (rec.get("design_feedback") if rec is not None else contract.get("design_feedback")) or {}
    # 文件没改就不重判；不具备资格的那一次只留下诊断——修好候选/证据后重跑要重新核原件
    recheck = (state.get("digest") != digest or not state.get("eligible")
               or str(state.get("questioning_candidate") or "") != candidate)
    if recheck:
        if reviewed is None and not candidate:
            raise FlowError("这张单还没有成文登记：首次反馈要带质询任务第 7 块给的工程相对候选路径——"
                            "跑 `update --action feedback --questioning-candidate <候选路径>`。"
                            "按第 7 块把同轮 candidate.yaml、task.md、reply.md 补取后重试；"
                            "不能只凭盘上一份 draft 或按目录排序确认被评对象")
        args = ["--questioning-candidate", candidate] if candidate else []
        from flow import native  # noqa: PLC0415 —— 资格只由原生判
        out = native.call(project_root, "feedback", "--blueprint", blueprint, *args, stdin=doc)
        questioning = out.get("questioning") or None
        problems: list[str] = []
        items: list[dict] = []
        if reviewed is None:
            if not questioning or not questioning.get("revision"):
                # 候选不成立：本次不设被评版本、不进入候选；修复原件后重跑会重新核
                fb = {"path": shown, "ref": path.relative_to(project_root).as_posix(), "digest": digest,
                      "blueprint_id": blueprint, "source_revision": doc.get("source_revision"),
                      "reviewed_revision": None, "questioning_candidate": candidate, "items": [],
                      "problems": [], "native_issues": out.get("issues", []), "candidates": None,
                      "eligible": False}
                state = fb
                _store_feedback(feature_root, rec, rid, contract, fb)
                out_observed = _feedback_observed(feature_root, state)
                return _feedback_result(rid, shown, state, out_observed)
            reviewed = int(questioning["revision"])
        if doc.get("source_revision") != reviewed:
            problems.append(f"source_revision 应是被评的蓝图版本 {reviewed}（写的是 {doc.get('source_revision')}）。"
                            "反馈不能把旧输入改成当前版本号来通过：仍适用的旧意见由负责方按当前目标形成一个新版本的新反馈，"
                            "并引用旧原件")
        declared = doc.get("items") if isinstance(doc.get("items"), list) else []
        # 出处来源一次取齐：材料索引的登记行 + 本轮 prepare 固定的评审输入（init 用本次实际取得的）
        sources = (_evidence_sources(feature_root, rec)
                   if any(isinstance(i, dict) and str(i.get("kind")) == "authoritative_ruling" for i in declared)
                   else None)
        for item in doc.get("items") or []:
            fid = str(item.get("feedback_id") or "")
            refs = item.get("evidence_refs") or []
            if isinstance(refs, str):
                refs = [refs]
            items.append({"feedback_id": fid, "kind": item.get("kind"), "source_revision": item.get("source_revision"),
                          "target_ref": item.get("target_ref"), "evidence_refs": refs})
            if item.get("kind") == "authoritative_ruling":
                problems.extend(_ruling_evidence_problems(project_root, feature_root, refs, fid, sources or {}))
                resolved = [{"ref": str(ref), **sources["resolved"][rel]} for ref in refs
                            if (rel := _ref_path(feature_root, project_root, ref)[0]) in (sources or {}).get("resolved", {})]
                if resolved:            # 这一次核到的稳定落点随记录留下，别名换版后仍指得回当时那一份原件
                    items[-1]["evidence_resolved"] = resolved
            else:
                problems.extend(p for p in (_evidence_ref_problem(project_root, feature_root, r, fid)
                                            for r in refs) if p)
        eligible = not problems and out.get("status") == "ok"
        fb = {"path": shown, "ref": path.relative_to(project_root).as_posix(), "digest": digest,
              "blueprint_id": blueprint, "source_revision": doc.get("source_revision"), "reviewed_revision": reviewed,
              "questioning_candidate": candidate, "items": items, "problems": problems,
              "native_issues": out.get("issues", []),
              # 可提交的候选只在这一次真的够格时给出；阻断反馈同时提示可提交会把两件事混成一个
              "candidates": out.get("candidates") if eligible else None,
              "eligible": eligible}
        if questioning:
            fb["questioning"] = questioning
        state = fb
        _store_feedback(feature_root, rec, rid, contract, fb)
    observed = _feedback_observed(feature_root, state)
    return _feedback_result(rid, shown, state, observed)


def _store_feedback(feature_root: Path, rec: dict | None, rid: str | None, contract: dict, fb: dict) -> None:
    """候选资格按提交时记下：开着 update 时在本轮记录，首次问答时在流程契约。"""
    if rec is not None:
        rec["design_feedback"] = fb
        (_updates_dir(feature_root) / rid / "record.json").write_text(
            json.dumps(rec, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    else:
        contract["design_feedback"] = fb
        save(feature_root, contract)


def _feedback_result(rid: str | None, shown: str, state: dict, observed: list[dict]) -> dict:
    """反馈动作的返回：资格、原生问题与逐条观察；下一步按 init / update 各自的落点给。"""
    issues = [f"{i.get('code') or i.get('id')} {i.get('message', '')}" for i in state.get("native_issues") or []]
    init = rid is None
    return {"update": rid, "where": shown, "feedback": observed, "eligible": state["eligible"],
            "problems": state["problems"], "native_issues": state["native_issues"],
            "candidates": state["candidates"], "source_revision": state["source_revision"],
            "reviewed_revision": state["reviewed_revision"],
            **({"questioning": state["questioning"]} if state.get("questioning") else {}),
            "action": (
                ("反馈够格进入调和，交蓝图负责方在 component-design 里处理。候选资格不等于接受："
                 "把本次质询原件（candidate/task/reply）、这份反馈与负责方据此形成的蓝图 revision 作为本轮设计依据保留，"
                 "负责方的回复原话与是否采纳由当前设计与分析按原件说明，不写成已接受。"
                 if init else
                 "反馈够格进入调和，交蓝图负责方在 component-design 里处理。候选资格不等于接受：负责方的回复原文记进本轮 "
                 "update-notes，结合当前蓝图判结果，没有明确结论就保持待确认。")
                if state["eligible"] else
                "反馈有问题，改好这一份 design-feedback.json 再跑：" + "；".join(
                    state["problems"] + issues[:8]))}


def _register_design_projection(feature_root: Path, rec: dict) -> None:
    """实际承接的设计附件在本轮 review_inputs 行随成文登记记下这次只读投影的字节摘要。

    条件同时成立才记：这一件在本轮输入快照里、是系统件、原件与摘要可核；当前原生 `readProjection`
    返回 valid，且投影本身就是本轮审查对象（审查对象在读蓝图有效时一律带原生评审投影）。
    投影仍归蓝图保护、不进可撤回文件；本函数只记身份，不改投影字节。
    """
    entries = [e for e in rec.get("review_inputs") or []
               if e.get("system_item") == "design-review.md" and e.get("path")
               and e.get("status") in ("fetched", "same") and e.get("sha256")]
    if not entries or not blueprint_exists(feature_root):
        return
    from flow import native  # noqa: PLC0415 —— 只读原生投影状态
    try:
        read = native.call(native.project_root_of(feature_root), "blueprint", "--blueprint", feature_root.name,
                           "--purpose", "draft")
    except FlowError:
        return
    projection = read.get("projection") or {}
    if read.get("status") != "ok" or projection.get("status") != "valid" or not projection.get("path"):
        return
    root = native.project_root_of(feature_root)
    path = str(projection["path"])
    if not path.endswith("/blueprint/component-blueprint.review.md"):
        return                              # 原生投影不是本单的设计参考文件：没有可登记的只读身份
    sha = file_sha256(root / Path(*path.split("/")))
    if sha is None:
        return
    local_rel = "/".join(DESIGN_REFERENCE)
    for entry in entries:
        entry["projection"] = {"path": local_rel, "sha256": sha, "project_path": path}


def record_owned_after(feature_root: Path) -> str | None:
    """这一轮的完成点：记下本扩展拥有的文件此刻的指纹，恢复据它认「本轮留下的就是这一版」。

    没有开着的一轮返回 None。前后两边都列全：开轮时有、现在没有的记 null。
    **只答哪些文件可撤回**：承接身份（本轮登记键与设计参考投影）只由成文登记成功时写入，
    收口更新恢复镜像不产生或重写它们。
    """
    records = _records(feature_root)
    active = _latest(records, None, ACTIVE)
    if not active:
        return None
    rid, rec = active
    now_owned = _owned(feature_root)
    rec["owned_after"] = {rel: now_owned.get(rel) for rel in sorted({*(rec.get("owned_before") or {}), *now_owned})}
    (_updates_dir(feature_root) / rid / "record.json").write_text(
        json.dumps(rec, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return rid


def record_story_registration(feature_root: Path, review: dict | None) -> str | None:
    """成文登记成功时把这一轮的承接身份写进既有 open 记录：只关联这次已核的登记键与设计参考投影。

    登记键取 `story-build registration-check` 的 `review.material_key`（复用统计对象身份，覆盖本轮
    before、notes、输入与 Story）；实际纳入本轮的设计参考在此时记只读投影 SHA。重复登记等义，
    登记失败不会被调用；没有开着的一轮就只记完成点。不另建第二份登记表。
    """
    rid = record_owned_after(feature_root)
    if rid is None:
        return None
    active = _latest(_records(feature_root), None, ACTIVE)
    if not active:
        return rid
    _, rec = active
    key = str((review or {}).get("material_key") or "") or None
    rec["registered_material_key"] = key
    rec["registered_review"] = {"result": (review or {}).get("result"), "material_key": key}
    _register_design_projection(feature_root, rec)
    (_updates_dir(feature_root) / rid / "record.json").write_text(
        json.dumps(rec, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return rid


#: 逐件发布基线取自主体的本地件：系统交付项 → 需求目录相对路径
PUBLISHED_LOCAL = {"AR-design.md": "/".join(STORY), "design-review.md": "blueprint/component-blueprint.review.md"}


def _pending_carries(feature_root: Path, rec: dict) -> list[dict]:
    """prepare 快照里待承接的系统交付件：已由前轮有效 documents 承接且同摘要/同凭据的不重复列待承接。"""
    def _unsettled(e: dict) -> bool:
        if not (e.get("system_item") in PUBLISHED_LOCAL and e.get("path") and e.get("status") in ("fetched", "same") and e.get("sha256")):
            return False
        proof = _carried_proof(feature_root, str(e["system_item"]), allow_open=True)
        return not (proof and proof[2].get("sha256") == e["sha256"] and str(proof[2].get("review_credential") or "") == str(e.get("review_credential") or ""))
    return [e for e in rec.get("review_inputs") or [] if _unsettled(e)]


def _current_review(feature_root: Path, project_root: Path, previous_valid: bool = False) -> dict:
    """当前 Story 的审查结果（只读）：`previous_valid` 仅用于 close 内部只读预览开轮前有效比较轮。"""
    node = shutil.which("node")
    if node is None:
        raise FlowError("找不到 node：收口前核「这份评审输入有没有随当前 Story 登记」要跑 story-build review --action check")
    cmd = [node, str(CORE_DIR / "story-build.mjs"), "review", "--action", "check",
           "--feature", feature_root.name, "--project-root", str(project_root), *(["--previous-valid"] if previous_valid else [])]
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", check=False)
    rows = [line for line in (proc.stdout or "").splitlines() if line.startswith("{")]
    try:
        out = json.loads(rows[-1]) if rows else None
    except ValueError:
        out = None
    if proc.returncode not in (0, 1) or not isinstance(out, dict):
        raise FlowError(f"核当前 Story 的审查结果没有正常返回（退出码 {proc.returncode}），无法确认本轮登记："
                        "这是运行环境或工具问题，不是业务稿的问题；修好后重跑收口。原始输出：\n"
                        + "\n".join(x.strip() for x in (proc.stdout, proc.stderr) if x and x.strip()))
    return out


def _strict_cred(d: dict) -> tuple[bool, str | None]:
    """严格提取回稿凭据：任一凭据键出现非字符串即拒收，与 review-object.mjs 同口径。"""
    val = None
    for k in ("review_credential", "return_id", "revision_id", "version_id"):
        v = d.get(k)
        if v is None:
            continue
        if not isinstance(v, str):
            return False, None
        if val is None and v.strip():
            val = v.strip()
    return True, val


def _before_evidence_detail(feature_root: Path, rec: dict, entry: dict, *, original_sha: str | None = None) -> tuple[bool, str]:
    """以本轮 before/ 的原件与固定批次回执核同一系统件、严格 UTF-8、完整 64 位摘要、字段类型与回稿凭据（与 review-object.mjs 同口径）。"""
    mirror, path, item = str((rec.get("mirror") or {}).get("path") or ""), entry.get("path"), entry.get("system_item")
    sha, r_want = _norm_sha64(entry.get("sha256")), _norm_sha64(entry.get("receipt_sha256"))
    want_ok, want_cred = _strict_cred(entry)
    if not mirror or not isinstance(path, str) or not path or not isinstance(item, str) or not item or not sha or not r_want or not want_ok:
        return False, "批次回执字段或摘要不完整"
    before = feature_root / Path(*mirror.split("/"))
    r_rel = str(entry.get("receipt") or f"{entry.get('batch') or Path(*path.split('/')).parent.as_posix()}/.receipt.json")
    receipt = before / Path(*r_rel.split("/"))
    orig_sha = original_sha if original_sha is not None else file_sha256(before / Path(*path.split("/")))
    if not before.is_dir() or orig_sha != sha or file_sha256(receipt) != r_want:
        return False, "批次回执缺失或与固定摘要不一致"
    try:
        doc = json.loads(receipt.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeDecodeError, ValueError) as exc:
        return False, f"批次回执解析失败（{exc}）"
    if not isinstance(doc, dict) or not isinstance(doc.get("items"), list):
        return False, "批次回执结构无效（缺少 items 列表）"
    for i in doc["items"]:
        if (isinstance(i, dict) and isinstance(i.get("saved"), str) and i["saved"] == path
                and isinstance(i.get("name"), str) and i["name"] == item and _norm_sha64(i.get("sha256")) == sha):
            ic_ok, ic_val = _strict_cred(i)
            if ic_ok and ic_val == want_cred:
                return True, ""
    return False, "批次回执中未匹配到同一系统件、完整摘要与回稿凭据"


def _before_evidence(feature_root: Path, rec: dict, entry: dict) -> bool:
    return _before_evidence_detail(feature_root, rec, entry)[0]


def _before_evidence_problem(feature_root: Path, rec: dict, entry: dict) -> str | None:
    """本轮 before/ 的原件（系统件另加批次回执）能否证出这一件：核过 None。

    核不过时按「原件是否还在」与「回执对不对得上」分别报原因：prepare 时就缺原件、随后把快照移走，
    和原件在但批次回执缺失或摘要不合，是两种缺口。本地件没有系统回执，before 原件就是它这一轮的身份。
    """
    mirror = str((rec.get("mirror") or {}).get("path") or "")
    path = str(entry.get("path") or "")
    original = feature_root / Path(*mirror.split("/")) / Path(*path.split("/"))
    orig_sha = file_sha256(original) if mirror else None
    if not mirror or orig_sha != _norm_sha64(entry.get("sha256")):
        return f"本轮 before/ 里找不到与 prepare 固定摘要一致的这一件原件（{mirror or '没有快照'}/{path}）：prepare 时就缺了原件，或随后把快照移走/改动了，评审输入的身份核不了"
    if entry.get("system_item"):
        ok, detail = _before_evidence_detail(feature_root, rec, entry, original_sha=orig_sha)
        if not ok:
            return f"本轮 before/ 里这一件的原件在，但{detail}（{mirror}/{path}）：系统件的身份核不了"
    return None


def _carried_proof(feature_root: Path, name: str, allow_open: bool = False) -> tuple[str, str, dict] | None:
    """最近有效 documents 承接轮（跳过无变化复用与成文基准，不让较新 materials 轮顶替）的逐件证明。"""
    contract, local_rel = load(feature_root) or {}, PUBLISHED_LOCAL.get(name)
    if (not allow_open and (contract.get("update") or {}).get("open")) or local_rel is None:
        return None
    current_sha = file_sha256(feature_root / Path(*local_rel.split("/")))
    closed_rounds = [(rid, rec) for rid, rec in _records(feature_root)
                     if rec.get("status") == "closed" and rec.get("requested_result") == "documents"
                     and rec.get("kind") != "story_baseline" and rec.get("no_change_reused") is not True]
    if current_sha is None or not closed_rounds:
        return None
    rid, rec = closed_rounds[-1]
    reviewed = rec.get("registered_review") or {}
    events = [at for at in (moment((contract.get("archived") or {}).get("at")),
                            moment((contract.get("archived") or {}).get("restored_at")),
                            moment((contract.get("restored") or {}).get("at"))) if at]
    closed = moment(rec.get("closed_at"))
    entry = next((e for e in rec.get("review_inputs") or []
                  if e.get("system_item") == name and e.get("status") in ("fetched", "same")
                  and e.get("digest") and e.get("path")), None)
    if (not str(rec.get("registered_material_key") or "") or str(reviewed.get("result") or "") not in ("pass", "warn")
            or closed is None or (events and closed <= max(events)) or not entry
            or ((rec.get("owned_after") or {}).get(local_rel) != current_sha and name != "design-review.md")
            or not _before_evidence(feature_root, rec, entry)
            or file_sha256(feature_root / Path(*str(entry["path"]).split("/"))) != _norm_sha64(entry.get("sha256"))):
        return None
    if name == "design-review.md":
        proj = entry.get("projection") or {}
        if not proj.get("sha256") or proj.get("path") != str(local_rel) or current_sha != proj["sha256"]:
            return None
    return str(entry["digest"]), f"update {rid} 已承接受件（{entry.get('path')}）", entry


def carried_external(feature_root: Path, name: str) -> tuple[str, str] | None:
    """最近有效 documents 承接轮的逐件外部摘要与来源。"""
    proof = _carried_proof(feature_root, name, allow_open=False)
    return (proof[0], proof[1]) if proof is not None else None


def materials_since_registration(feature_root: Path, contract: dict) -> str | None:
    """成文登记之后材料有没有再变：登记时记下的材料索引摘要不等于现在的，返回原因；没变返回 None。

    本轮来的新材料无论设计采用与否，都要经过一次按当前材料的成文登记（作者据它判断采不采用、Story 要不要改），
    documents 收口才算这一轮承接了它。采用关系与需求条目的变化由成文依据里的设计采用来源另核。
    """
    try:
        live = registry.build(feature_root)
    except registry.MaterialError as exc:
        raise FlowError(str(exc)) from exc
    if live.get("digest") != (contract.get("story_basis") or {}).get("materials_digest"):
        return "成文登记之后材料又变了，登记的还是变化之前的那一版"
    return None


def cmd_update_close(feature_root: Path, feature: str, project_root: Path) -> dict:
    """收口这一轮：**绑定说明、记下此刻的文件摘要、留一份可比的正文**。

    共同条件：说明与不变项表在、人的原话归进本轮记录、没有未处理的恢复冲突。
    materials 终点另要已有人读件没被这一轮改过；documents 终点另要 story 按当前内容与当前设计登记过——
    登记本身核过结构与可消费的独立审查。**Framework 施工进展只读报告**，不挡收口。
    """
    records = _records(feature_root)
    openest = _latest(records, None, ACTIVE)
    if not openest:
        raise FlowError("没有开着的更新可以收口：先跑 `story_flow.py update` 起一轮")
    rid, rec = openest
    root = _updates_dir(feature_root) / rid
    if rec.get("status") == "restore_conflicted":
        raise FlowError(f"{rid} 的恢复还留着 {len(rec.get('restore_conflicts') or [])} 份冲突，不收口："
                        "逐份定好要哪一版（当前、开轮之前或本轮登记的那一版）后再跑 restore，没有冲突了再收口")
    notes = root / "update-notes.md"
    if not notes.is_file() or not notes.read_text(encoding="utf-8").strip():
        raise FlowError(
            f"{rid} 还没有写 update-notes.md（或它是空的），不收口。"
            "五段：当前依据、变化与影响、决定与修订、不变项与理由（一张表）、核对与剩余——"
            f"落点 AR/story-src/updates/{rid}/update-notes.md")
    text = notes.read_text(encoding="utf-8")
    if not unchanged_rows(text):
        raise FlowError(
            f"{rid} 的 update-notes.md 缺「不变项与理由」表，不收口：列出这次变化牵到却不用改的"
            "重要内容，每行写不变项与为什么不用改——防的是优化一处、损坏另一处")

    contract = load(feature_root) or {}
    result = rec.get("requested_result")
    before = rec.get("owned_before") or {}
    touched = [rel for rel in ("/".join(p) for p in PRODUCTS)
               if file_sha256(feature_root / rel) != before.get(rel)]
    if result == "materials" and touched:
        raise FlowError(f"这一轮登记的请求是 materials，却改了已有人读件 {'、'.join(touched)}，不收口："
                        "已有 Story 受影响的是 documents——`update --action prepare --result documents` 改记终点，按 documents 收口")
    if result == "documents" and contract.get("status") == "story_written":
        stale = materials_since_registration(feature_root, contract)
        if stale:
            raise FlowError(f"{stale}，不收口：按新材料判断设计要不要同步（采用的来源在蓝图需求条目里改）、Story 要不要改，"
                            "`story-build review --action prepare` 定稿并重新独立审查，再跑 `story_flow.py story` 重新登记")
    fig_err = lambda r: FlowError(f"当前独立审查不可消费（figure_pending：{r.get('detail', '')}），不能收口：仅完成点名图 SVG 与独立图审并 `view --mode svg`，再运行 `story_flow.py story` 登记后收口")
    if result == "documents" and (feature_root / Path(*STORY)).is_file():
        registered_before = (load(root / "before") or {}).get("status") == "story_written"
        if contract.get("status") != "story_written":
            if registered_before or touched:
                raise FlowError("story 这一轮改过或登记作废了，还没按当前内容重新登记，不收口：先 `story-build review --action prepare` 定稿（重投附录、编号、全篇 check）并重新独立审查，审查通过后跑 `story_flow.py story` 重新登记")
        else:
            drift = registration_drift(feature_root, contract) + basis_drift(feature_root, contract)
            if drift:
                if (feature_root / "AR" / "story-src" / "review" / "prepared.json").is_file() and (rev_d := _current_review(feature_root, project_root)).get("result") == "figure_pending": raise fig_err(rev_d)
                raise FlowError(f"story 与当前依据不同步（needs_sync：{'、'.join(drift)}），不收口：新设计已接受而稿未同步的，按当前蓝图改稿，`story-build review --action prepare` 定稿并重新独立审查，审查通过后跑 `story_flow.py story` 重新登记")

    # 收口前核本轮登记：有 Story、documents 且含待承接系统交付件时，本轮登记键要与当前可消费的报告键一致，
    # 且已登记的本地 Story 仍是现在这一份；缺登记或键已变都不由 close 补发承接资格。
    pending_carries = _pending_carries(feature_root, rec) if result == "documents" and (feature_root / Path(*STORY)).is_file() else []
    if pending_carries:
        key = str(rec.get("registered_material_key") or "")
        registered = (rec.get("owned_after") or {}).get("/".join(STORY))
        current_story = file_sha256(feature_root / Path(*STORY))
        review = _current_review(feature_root, project_root)
        consumable = str(review.get("result") or "") in ("pass", "warn", "unreviewed") and str(review.get("material_key") or "")
        why = ""
        if not key:
            why = "（本轮没有成文登记记下的登记键）"
        elif not consumable:
            if str(review.get("result") or "") == "figure_pending": raise fig_err(review)
            why = f"（当前审查结果 {review.get('result')} 不可消费：按本轮原件和说明复核后再登记）"
        elif str(review.get("material_key")) != key:
            why = "（当前可消费的报告键与登记时的不一致：改过 notes 或输入后要重新运行 story 登记）"
        elif not registered or registered != current_story:
            why = "（当前 Story 不是本轮登记的那一版：重新定稿、复核并登记）"
        if why:
            raise FlowError("这份评审输入还没随当前 Story 登记。按本轮原件和说明定稿、复核，再运行 story 登记后收口" + why)

    # 真正无变化复用：Story/材料/蓝图均未变、无待承接或新评审输入且本轮未另做登记时，须核对前轮有效成文登记键并用 --previous-valid 只读预检
    no_change_reused, reused_key = False, None
    comp, mats = rec.get("comparison") or {}, rec.get("materials") or {}
    prev_key = str(contract.get("review_material_key") or "") or next(
        (str(r.get("registered_material_key") or r.get("reused_material_key") or "")
         for _, r in reversed(records) if r.get("status") == "closed" and r.get("kind") != "story_baseline"
         and (r.get("registered_material_key") or r.get("reused_material_key"))), "")
    if (result == "documents" and (feature_root / Path(*STORY)).is_file() and contract.get("status") == "story_written"
            and not touched and not rec.get("registered_material_key") and not pending_carries and not rec.get("review_new_count")
            and not rec.get("answers") and comp.get("complete") is True
            and not any(comp.get(k) for k in ("added", "modified", "removed"))
            and not mats.get("imported") and not mats.get("changed") and not rec.get("unreadable")
            and (prev_key or (feature_root / "AR" / "story-src" / "review" / "prepared.json").is_file() or rec.get("review_inputs"))):
        if not prev_key:
            raise FlowError("前轮审查未绑定有效成文登记键，不能无变化复用：按当前依据运行 `story_flow.py story` 完成登记后再收口")
        preview = _current_review(feature_root, project_root, previous_valid=True)
        if str(preview.get("result") or "") == "figure_pending": raise fig_err(preview)
        if str(preview.get("result") or "") not in ("pass", "warn", "unreviewed") or str(preview.get("material_key") or "") != prev_key:
            raise FlowError(f"无变化复用的前轮审查预检未通过（{preview.get('result')}：{preview.get('detail', '')}，或材料键与前次登记键不一致），不能沿用原登记：按当前依据重新 `story-build review --action prepare` 并运行 `story_flow.py story` 登记后再收口")
        no_change_reused, reused_key = True, prev_key
    elif (result == "documents" and (feature_root / Path(*STORY)).is_file() and contract.get("status") == "story_written"
          and not pending_carries and ((feature_root / "AR" / "story-src" / "review" / "prepared.json").is_file() or contract.get("review_material_key"))):
        cur_rev = _current_review(feature_root, project_root)
        reg_key = str(rec.get("registered_material_key") or contract.get("review_material_key") or "")
        if cur_rev.get("result") == "figure_pending": raise fig_err(cur_rev)
        if str(cur_rev.get("result") or "") not in ("pass", "warn", "unreviewed") or (reg_key and str(cur_rev.get("material_key") or "") != reg_key):
            raise FlowError(f"当前独立审查不可消费（{cur_rev.get('result')}：{cur_rev.get('detail', '')}），不能收口：按当前依据重新 `story-build review --action prepare` 复核并运行 `story_flow.py story` 登记后再收口")

    record_owned_after(feature_root)
    rec = dict(_records(feature_root))[rid]
    feedback = _feedback_observed(feature_root, rec["design_feedback"]) if rec.get("design_feedback") else None
    current, unreadable = _scan(feature_root)
    # **收口只承接 prepare 固定下来的那一份输入快照**：prepare 之后才到、之后才变的稿，
    # 以及当时就失败/缺原件的项，都不因为这一次收口变成已处理；它们留在评审用途区，走下一次 update 承接。
    carried = rec.get("review_inputs") or []
    carried_ids = {_review_identity(e) for e in carried}
    not_carried = [e for e in _review_inputs(feature_root) if _review_identity(e) not in carried_ids]
    # `after/` 是**给下一轮比的正文**，不是交付目录的副本：只留这一轮盯着的那几份。
    kept = _keep(feature_root, current, root / "after")
    units = _unit_facts(feature_root, project_root)
    stale = stale_units(units)
    contract = load(feature_root) or {}
    gap = _carry_start(feature_root, feature, rid, rec)      # 开轮时没移成的开始时刻，收口前再移一次
    # 人在这一轮的原话随轮次留档：无变化复用时保留 update.last_closed 指向前一个有效比较轮
    prev_closed = _last_valid_closed(records)
    rec.update(status="closed", closed_at=now(), files=current, unreadable=unreadable,
               sources=_sources(feature_root),
               review_inputs=carried,
               notes=f"AR/story-src/updates/{rid}/update-notes.md",
               after={"path": f"AR/story-src/updates/{rid}/after", "files": kept},
               units=units, stale_units=stale,
               **({"no_change_reused": True, "reused_material_key": reused_key} if no_change_reused else {}))
    contract["update"] = ({"open": None, **({"last_closed": prev_closed} if prev_closed else {})}
                          if no_change_reused else {"open": None, "last_closed": rid})
    save(feature_root, contract)
    (root / "record.json").write_text(json.dumps(rec, ensure_ascii=False, indent=2) + "\n",
                                      encoding="utf-8")
    log(f"update {rid} 收口：比较正文留了 {kept} 份" + ("（无变化复用原登记）" if no_change_reused else ""))
    answers_gap = sync_answers(feature_root, "本轮的收口")
    # 收口成立不回滚；本轮还有没做完的工作（如已开始的同图增强）由同一路由说出来，不以 closed 结束整个任务。
    # 算不出来不遮住已写盘的收口（同 cmd_story），命令照常成功、使用记录照常收尾
    try:
        step, follow = next_step(feature_root, contract)
    except FlowError as exc:
        step, follow = "status", f"暂时算不出来（{exc}），修好后跑 `story_flow.py status` 取"
    return {"update": rid, "status": "closed", "requested_result": result, "compared_next_time": kept,
            **({"no_change_reused": True, "reused_material_key": reused_key, "reused_last_closed": prev_closed} if no_change_reused else {}),
            **({"usage_error": gap} if gap else {}), **({"answers_error": answers_gap} if answers_gap else {}),
            "unreadable": unreadable, "units": units, "stale_units": stale, "design_feedback": feedback,
            "review_inputs": _review_states(carried),
            "review_inputs_not_carried": _review_states(not_carried), "next": step,
            "action": f"{rid} 已收口。"
                      + ("核对无业务变化，沿用原成文登记与最近有效比较轮；" if no_change_reused else "下一轮以此刻的内容为基准；")
                      + "本轮的原貌仍在 before/。"
                      + ("本轮终点是取材与澄清：还没有设计或成文，按需求进展接着走。" if result == "materials" else "")
                      + (f"设计反馈 {len(feedback)} 条交蓝图负责方，接受与否待确认（负责方回复记在 update-notes）；施工授权另由人给。"
                         if feedback else "")
                      + (f"prepare 之后才到或才变、以及当时就失败/缺原件的评审输入 {len(not_carried)} 件，"
                         "本轮不当作已处理；它们留在评审用途区，走下一次 update 承接。"
                         if not_carried else "")
                      + ("有读不到的文件，它们这一轮没能记进基准，下一轮仍会被单列。"
                         if unreadable else "") + stale_text(stale) + f"下一步：{follow}"}


#: 「不变项与理由」那一节：标题里有「不变项」，下面至少一行表格数据。
UNCHANGED_HEAD = re.compile(r"^#{2,4}\s+.*不变项")
TABLE_ROW = re.compile(r"^\s*\|.*\|\s*$")
TABLE_RULE = re.compile(r"^\s*\|[\s:|-]+\|\s*$")


def unchanged_rows(text: str) -> int:
    """update-notes 里「不变项与理由」表的数据行数。"""
    lines = text.replace("\r\n", "\n").split("\n")
    at = next((i for i, line in enumerate(lines) if UNCHANGED_HEAD.match(line)), None)
    if at is None:
        return 0
    rows = []
    for line in lines[at + 1:]:
        if line.startswith("#"):
            break
        if TABLE_ROW.match(line) and not TABLE_RULE.match(line):
            rows.append(line)
    return max(len(rows) - 1, 0)          # 第一行是表头


def _keep(feature_root: Path, current: dict[str, str], after: Path) -> int:
    """把这一轮盯着的那几份正文留到 `after/`，给下一轮比。"""
    kept = 0
    for key in current:
        src = feature_root / key
        if src.is_file():
            (after / key).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, after / key)
            kept += 1
    return kept


def record_baseline(feature_root: Path) -> str | None:
    """成文登记时留第一份比较基准：之后第一次 update 也比得出「原来怎么写」。

    还没有任何 update 记录时写；重新登记时，旧的成文基准换成这一份。
    已经 update 过的，基准是上一轮收口留下的那一份。
    """
    records = _records(feature_root)
    if any(r.get("kind") != "story_baseline" for _, r in records):
        return None
    for rid, _ in records:
        shutil.rmtree(_updates_dir(feature_root) / rid)
    rid = now().replace("-", "").replace(":", "").replace("T", "-")[:15] + "-story"
    root = _updates_dir(feature_root) / rid
    current, unreadable = _scan(feature_root)
    kept = _keep(feature_root, current, root / "after")
    record = {"id": rid, "kind": "story_baseline", "status": "closed", "closed_at": now(),
              "files": current, "unreadable": unreadable, "sources": _sources(feature_root),
              "after": {"path": f"AR/story-src/updates/{rid}/after", "files": kept}}
    (root / "record.json").write_text(json.dumps(record, ensure_ascii=False, indent=2) + "\n",
                                      encoding="utf-8")
    return rid


def _last_valid_closed(records: list[tuple[str, dict]]) -> str | None:
    """最近一次仍有效的已收口变更轮：撤回轮、成文基准与无变化复用历史不进比较依据。

    审查对象与 Plan 审查按它取同一份最近有效依据；还没有这类记录时返回 None（首次 init 不加比较依据）。
    """
    for rid, rec in reversed(records):
        if rec.get("status") == "closed" and rec.get("kind") != "story_baseline" and rec.get("no_change_reused") is not True:
            return rid
    return None


def cmd_update_restore(feature_root: Path) -> dict:
    """把本扩展在这一轮改过的文件退回开轮之前。**先保住现在，再按指纹一份份判。**

    只动可改件与可重生件：受保护件与流程契约的其余字段一个字节不动。逐份按开轮时（before）、
    本轮完成点（after）与现在（current）的指纹判：

    - current 等于 before：本来就是开轮时的样子，不动；
    - 本轮完成点登记过它、current 仍是那一版：退回 before（开轮时没有的删掉）；
    - 其余（后来又改过、本轮没到完成点）：保留 current，列成冲突并给出可比的版本。

    人的意见不随撤回退掉：本轮收到的评审输入原件在 before/ 里，收件箱里的原件与改稿也不在可撤回的文件里。

    有冲突时轮次照旧开着（`restore_conflicted`），人定好之后再跑一次，只处理满足条件的那几份。
    """
    records = _records(feature_root)
    target = _latest(records, None, ACTIVE)
    if not target:
        raise FlowError("没有开着的更新可以还原：还原撤回的是正在进行的这一轮；已收口的轮次起新一轮 update 来改")
    rid, rec = target
    root = _updates_dir(feature_root) / rid
    before_dir = root / "before"
    if not before_dir.is_dir():
        raise FlowError(f"{rid} 没有留下 before/，还原不了。"
                        "它应当在起手时建好；目录被移走的话，这一轮只能按当前内容继续")
    before = rec.get("owned_before") or {}
    after = rec.get("owned_after")
    current = _owned(feature_root)
    keys = sorted({*before, *current, *(after or {})})

    # 先把现在与开轮时不同的那几份原样存进这一轮的记录目录（按轮次可定位）；存不下就不往下走
    saved = root / f"restore-{now().replace('-', '').replace(':', '').replace('T', '-')[:15]}"
    copy = saved.relative_to(feature_root).as_posix()
    for rel in (k for k in keys if current.get(k) is not None and current.get(k) != before.get(k)):
        src = feature_root / rel
        if src.is_file():
            (saved / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, saved / rel)

    conflicts, restored, removed = [], [], []
    # 材料索引是来源版本的登记（原件与留存都是受保护件、不随撤回退掉）：不退回旧索引，撤回之后按登记与盘上现状重算
    index = "/".join(registry.MANIFEST)
    keys = [k for k in keys if k != index]
    for rel in keys:
        was, now_sha = before.get(rel), current.get(rel)
        if now_sha == was:
            continue
        if after is not None and rel in after and now_sha == after[rel]:
            if was is None:
                (feature_root / rel).unlink()
                removed.append(rel)
                continue
            src = before_dir / rel
            if src.is_file() and file_sha256(src) == was:
                shutil.copyfile(src, feature_root / rel)
                restored.append(rel)
                continue
        conflicts.append({"file": rel, "before": f"AR/story-src/updates/{rid}/before/{rel}" if was else None,
                          "current": f"{copy}/{rel}" if now_sha else None,
                          "why": ("本轮没到完成点，改动没有登记的那一版可比" if after is None or rel not in after
                                  else "本轮完成点之后又改过")})

    contract = load(feature_root) or {}
    rec.update(status="restore_conflicted" if conflicts else "restored", restored_at=now(),
               restore_conflicts=conflicts, restore_copy=copy)
    if not conflicts:
        # 撤回的这一轮不成为比较依据：审查对象接着用最近一次仍有效的 closed 轮（与开轮前同一份依据）
        update = {"open": None, "last_restored": rid}
        previous = _last_valid_closed(records)
        if previous:
            update["last_closed"] = previous
        contract["update"] = update
        if contract.get("review_round") == rid:
            prior_reg = next(((r_id, r) for r_id, r in reversed(records) if r_id != rid and r.get("status") == "closed"
                              and r.get("kind") != "story_baseline" and r.get("no_change_reused") is not True
                              and r.get("registered_material_key")), None)
            if prior_reg:
                contract["review_round"], contract["review_material_key"] = prior_reg[0], prior_reg[1]["registered_material_key"]
            else:
                contract.pop("review_round", None)
                contract.pop("review_material_key", None)
        save(feature_root, contract)
    (root / "record.json").write_text(json.dumps(rec, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    answers_gap = sync_answers(feature_root, "本轮的撤回") if not conflicts else None
    drift = (registration_drift(feature_root, contract) + basis_drift(feature_root, contract)
             if contract.get("status") == "story_written" else [])
    log(f"update {rid} 还原：退回 {len(restored)} 份、删掉 {len(removed)} 份、冲突 {len(conflicts)} 份")
    return {"update": rid, "status": rec["status"], "restored": restored, "removed": removed,
            "conflicts": conflicts, "restore_copy": rec["restore_copy"], "needs_sync": drift,
            **({"answers_error": answers_gap} if answers_gap else {}),
            "action": (f"有 {len(conflicts)} 份不满足退回条件，保留现状、这一轮照旧开着：逐份定好要哪一版后再跑 restore。"
                       if conflicts else f"本扩展在 {rid} 改过的文件已退回开轮之前，轮次关闭。")
                      + (f"成文登记与当前依据不一致（{'、'.join(drift)}）：登记保留原样，交付前按当前依据重新定稿登记。"
                         if drift else "")}
