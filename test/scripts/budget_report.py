"""机制预算统计入口。用途见 AGENTS.md §5，计量与复核档位见 doc/release/维护操作.md §4。

用法（仓根）：
  python test/scripts/budget_report.py [--base <ref>] [--to <ref>|worktree] [--package <包 id>]
                                       [--depth N] [--out <目录>]
--base 缺省取台账 release.baseline_ref；--to 缺省 worktree（含未提交改动，identity 里列出）。
--out 给了就写 budget-report.json 与 budget-report.md，否则只打印 Markdown 摘要。
--estimate-total 可对照某次方案的原总量估算，台账数字照常展示。

报告字段：
  identity  对象身份：两端 SHA、工作区改动、计量/交付文件数与摘要
  totals    两端有效行，按类型、模块、文件
  endpoint  base→to 逐文件一次差分的 G/X，用于整版投入对照
  series    base→to 每个改了 extensions 的 first-parent 提交（工作区作最后一段）相邻差分
  invested  series 之和；churn = invested − endpoint——包的 R 用包起点以来的 invested
  peak      series 各点（含两端）按类型与总量各自的最大值及发生点
  package   包起点→to 的 invested 与 endpoint；X 再分「退出上一正式版保留行 / 退出本版新增行」
  applicability  base 是否在 to 的 first-parent 链上。不在（例如 base 是合并进来的第二父链）时逐提交序列会混入别的历史：
            endpoint 照算，series/invested/churn/peak 置 null 并列出未执行的检查；包起点不在链上则包统计前置不成立
  control   整版 G 与控制数、各类型实测与台账、包 R 分级与确认、责任项实测与预测
  review    本次按唯一锚点归属的差分、步骤原估与首次真实验证节点，以及本轮起点至当前的累计端点差分
G 是新增或改写的有效行，X 是删除或被改写的有效行；relocated 是 G 里同文件删掉又原样（忽略首尾空白）加回的行，即移动或改缩进。
有效行算法与计量范围取 test/tests/test_mechanism_budget.py，这里不另写。
"""
from __future__ import annotations

import argparse
import difflib
import fnmatch
import hashlib
import io
import json
import re
import subprocess
import sys
import tarfile
from collections.abc import Iterable
from functools import cached_property
from pathlib import Path

import yaml

TOOL_REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(TOOL_REPO / "test" / "tests"))
import test_mechanism_budget as meter  # noqa: E402

CATS = ("prompts_md", "hooks_mjs", "scripts_mjs", "scripts_py", "data")
WORKTREE = "worktree"
LEDGER = Path("test/regression/mechanism-budget.yaml")
#: 维护操作 §4.3：上界（含）→ 复核档位与分工
BANDS = ((100, "≤100%", "按方案实现并正常评审"),
         (125, "100–125%", "实施者自查并记录差额与原因"),
         (150, "125–150%", "照常实施，交回时由设计者复核实现与方案"),
         (None, ">150%", "照常实施，交回时由有权裁定者整体复核实现与方案"))


class ReportError(Exception):
    pass


class ActiveReviewError(ReportError):
    """当前分步复核台账配置有误。"""


def git(repo: Path, *args: str, binary: bool = False):
    r = subprocess.run(["git", *args], cwd=repo, capture_output=True)
    if r.returncode:
        raise ReportError(f"git {' '.join(args)} 失败：{r.stderr.decode('utf-8', 'replace').strip()}")
    return r.stdout if binary else r.stdout.decode("utf-8", "replace")


class Snapshot:
    """一个对象（提交或工作区）的 extensions：rel → 字节；有效行按需取。"""

    def __init__(self, label: str, files: dict[str, bytes]):
        self.label, self.files, self._rows = label, files, {}

    @cached_property
    def counted_files(self) -> list[str]:
        counted, unknown = [], []
        for rel in sorted(self.files):
            category = meter.classify_rel(rel)
            if category in CATS:
                counted.append(rel)
            elif category is not None or not meter.is_excluded_rel(rel):
                unknown.append(f"extensions/{rel}")
        if unknown:
            raise ReportError(f"{self.label} 的交付文件未归入已知计量类型：{', '.join(unknown)}")
        return counted

    def counted(self) -> list[str]:
        return self.counted_files

    def rows(self, rel: str) -> list[str]:
        if rel not in self._rows:
            data = self.files.get(rel)
            if data is None:
                self._rows[rel] = []
            else:
                suffix = Path(rel).suffix
                if suffix in meter.JS_SUFFIXES:
                    raise ReportError(f"快照 {self.label} 的 JS/MJS 文件未批量准备有效行：extensions/{rel}")
                self._rows[rel] = meter.effective_rows(suffix, data.decode("utf-8", "replace"))
        return self._rows[rel]


def prepare_js_rows(snapshots: Iterable[Snapshot], harness_pkg: Path | None = None) -> None:
    """对一批快照中尚未准备的计量 JS/MJS 源码去重后一次交 Node/Acorn 剥块注释并缓存行表。"""
    seen_snaps: set[int] = set()
    unique_texts: list[str] = []
    targets: dict[str, list[tuple[Snapshot, str]]] = {}
    for snap in snapshots:
        sid = id(snap)
        if sid in seen_snaps:
            continue
        seen_snaps.add(sid)
        for rel in snap.counted():
            if Path(rel).suffix not in meter.JS_SUFFIXES or rel in snap._rows:
                continue
            raw = snap.files.get(rel)
            if raw is None:
                snap._rows[rel] = []
                continue
            text = raw.decode("utf-8", "replace").replace("\r\n", "\n")
            if text not in targets:
                unique_texts.append(text)
                targets[text] = []
            targets[text].append((snap, rel))
    if not unique_texts:
        return
    try:
        stripped = meter.strip_js_block_comments_batch(unique_texts, harness_pkg=harness_pkg)
    except meter.JsCommentStripError as exc:
        if exc.kind == "parse_error" and isinstance(exc.index, int) and 0 <= exc.index < len(unique_texts):
            refs = ", ".join(f"{s.label}:extensions/{r}" for s, r in targets[unique_texts[exc.index]][:5])
            raise ReportError(f"Acorn 解析 JS/MJS 失败（{refs}）：{exc}") from exc
        raise ReportError(f"JS/MJS 语法计量不可用（{exc.kind}）：{exc}") from exc
    for src, clean in zip(unique_texts, stripped):
        rows = meter.effective_rows(".mjs", clean)
        for snap, rel in targets[src]:
            snap._rows[rel] = list(rows)


def snapshot(repo: Path, ref: str, cache: dict) -> Snapshot:
    """读一个对象的 extensions，字节统一成 LF：git archive 按 core.autocrlf 转换换行，工作区也可能是 CRLF，不归一就会把没改的文件当成改了。"""
    if ref in cache:
        return cache[ref]
    files = {}
    if ref == WORKTREE:
        for rel in git(repo, "ls-files", "-co", "--exclude-standard", "-z", "--", "extensions").split("\0"):
            p = repo / rel
            if rel and p.is_file():
                files[rel[len("extensions/"):]] = lf(p.read_bytes())
    else:
        tar = git(repo, "archive", "--format=tar", ref, "extensions", binary=True)
        with tarfile.open(fileobj=io.BytesIO(tar)) as tf:
            for m in tf.getmembers():
                if m.isfile():
                    files[m.name[len("extensions/"):]] = lf(tf.extractfile(m).read())
    cache[ref] = Snapshot(ref, files)
    return cache[ref]


def lf(data: bytes) -> bytes:
    return data.replace(b"\r\n", b"\n")


def module_of(rel: str, depth: int | None) -> str:
    parts = meter.canonical_rel(rel).split("/")[:-1]
    if depth is not None:
        parts = parts[:depth]
    return "/".join(parts) or "(根)"


def group_by_canonical(s: Snapshot) -> dict[str, list[str]]:
    """按逻辑相对名归组计量文件；同一逻辑名出现多个物理路径时保留全部实际路径。"""
    groups: dict[str, list[str]] = {}
    for rel in s.counted():
        groups.setdefault(meter.canonical_rel(rel), []).append(rel)
    return groups


def duplicate_map(s: Snapshot) -> dict[str, list[str]]:
    """同一逻辑职责在快照中同时存活多份物理路径（例如旧坐标与 base/ 副本并存）。"""
    return {k: rels for k, rels in sorted(group_by_canonical(s).items()) if len(rels) > 1}


def file_diff(a: list[str], b: list[str]) -> dict:
    """一个文件两端有效行的差分：G/X、relocated，以及 X 落在旧端的哪些行（供来源拆分）。"""
    g = x = 0
    removed, added, gone = [], [], []
    for op, i1, i2, j1, j2 in difflib.SequenceMatcher(a=a, b=b, autojunk=False).get_opcodes():
        if op == "equal":
            continue
        x += i2 - i1
        g += j2 - j1
        gone.extend(range(i1, i2))
        removed += [ln.strip() for ln in a[i1:i2]]
        added += [ln.strip() for ln in b[j1:j2]]
    pool, relocated = list(removed), 0
    for ln in added:
        if ln in pool:
            pool.remove(ln)
            relocated += 1
    return {"G": g, "X": x, "relocated": relocated, "gone": gone}


def retained_rows(base: Snapshot, start: Snapshot, start_rel: str) -> set[int]:
    """start 里与版本基线逐行对齐（equal）的行号：退出它们算「退出上一正式版保留行」。

    身份对齐规则：
    1. start_rel 与 release 基线同物理路径在场：直接按本物理路径对齐基线行（即使 start 中另存有同逻辑名的副本）；
    2. start_rel 不在 release 基线中：仅当该逻辑文件在 release 基线和 start 中各自恰好只有一份（即确为唯一 1-to-1 搬迁、
       原物理路径未在 start 同时存活）时，才继承原路径的基线行；若原路径与新增副本在 start 同时并存，新增副本的删除全属
       本版新增（X_version_added），不得重复认领原路径的基线来源。
    """
    if start_rel in base.files:
        base_rel = start_rel
    else:
        canon = meter.canonical_rel(start_rel)
        base_cands = group_by_canonical(base).get(canon, [])
        start_cands = group_by_canonical(start).get(canon, [])
        if len(base_cands) == 1 and len(start_cands) == 1 and start_cands[0] == start_rel:
            base_rel = base_cands[0]
        else:
            return set()
    keep = set()
    for op, i1, i2, j1, j2 in difflib.SequenceMatcher(
            a=base.rows(base_rel), b=start.rows(start_rel), autojunk=False).get_opcodes():
        if op == "equal":
            keep.update(range(j1, j2))
    return keep


def zero() -> dict:
    return {"G": 0, "X": 0, "relocated": 0, "files_added": 0, "files_removed": 0, "files_changed": 0}


def add(acc: dict, d: dict) -> None:
    for k, v in d.items():
        if isinstance(v, int):
            acc[k] = acc.get(k, 0) + v


def _match_scope(rel: str, scopes: dict) -> str:
    canon = meter.canonical_rel(rel)
    hit = [n for n, globs in scopes.items() if any(fnmatch.fnmatch(rel, g) or fnmatch.fnmatch(canon, g) for g in globs)]
    return hit[0] if len(hit) == 1 else "(共享)" if hit else "(未归属)"


def compare(a: Snapshot, b: Snapshot, depth: int | None, scopes: dict | None = None,
            origin_base: Snapshot | None = None) -> dict:
    """两端逐文件差分，按类型 / 模块 / 文件 / 责任项汇总；给 origin_base 时再拆 X 的来源。

    单对单跨目录搬迁（如 `hooks/a.mjs` → `base/hooks/a.mjs`、`manifest.yaml` → `base/package-manifest.yaml`）
    按逻辑相对名对齐计算真实内容差分，并在结果中保留实际文件路径与 `moved_from`；
    任一端出现同一逻辑名多份并存时，禁止合掉旧副本，按物理路径各自独立计量并记入 `duplicates`。
    """
    by_cat = {c: zero() for c in CATS}
    by_mod, by_scope, files = {}, {}, {}
    moved: list[dict] = []
    a_groups, b_groups = group_by_canonical(a), group_by_canonical(b)
    duplicates = {k: {"base": a_groups.get(k, []), "to": b_groups.get(k, [])}
                  for k in sorted(set(a_groups) | set(b_groups))
                  if len(a_groups.get(k, [])) > 1 or len(b_groups.get(k, [])) > 1}

    def record(out_rel: str, a_rel: str | None, b_rel: str | None, moved_from: str | None = None) -> None:
        cat = meter.classify_rel(out_rel)
        a_bytes = a.files.get(a_rel) if a_rel is not None else None
        b_bytes = b.files.get(b_rel) if b_rel is not None else None
        if moved_from is None and a_bytes == b_bytes:
            return
        d = {"G": 0, "X": 0, "relocated": 0, "gone": []} if a_bytes == b_bytes else file_diff(
            a.rows(a_rel) if a_rel is not None else [],
            b.rows(b_rel) if b_rel is not None else [],
        )
        if moved_from is not None:
            status = "moved_changed" if (d["G"] or d["X"]) else "moved"
        else:
            status = "added" if a_rel is None else "removed" if b_rel is None else "changed"
        row = {"category": cat, "status": status, "G": d["G"], "X": d["X"], "relocated": d["relocated"],
               "files_added": status == "added", "files_removed": status == "removed",
               "files_changed": status in ("changed", "moved_changed") and bool(d["G"] or d["X"])}
        if moved_from is not None:
            row["moved_from"] = moved_from
            row["canonical"] = meter.canonical_rel(out_rel)
            moved.append({"from": moved_from, "to": out_rel, "canonical": row["canonical"],
                          "category": cat, "G": d["G"], "X": d["X"]})
        if origin_base is not None:
            keep = retained_rows(origin_base, a, a_rel) if a_rel is not None else set()
            row["X_retained"] = sum(1 for i in d["gone"] if i in keep)
            row["X_version_added"] = d["X"] - row["X_retained"]
        row = {k: int(v) if isinstance(v, bool) else v for k, v in row.items()}
        if not (row["G"] or row["X"] or status != "changed"):
            return
        files[out_rel] = row
        add(by_cat[cat], row)
        add(by_mod.setdefault(module_of(out_rel, depth), zero()), row)
        if scopes is not None:
            add(by_scope.setdefault(_match_scope(out_rel, scopes), zero()), row)

    for key in sorted(set(a_groups) | set(b_groups)):
        a_rels, b_rels = a_groups.get(key, []), b_groups.get(key, [])
        if len(a_rels) == 1 and len(b_rels) == 1:
            p_old, p_new = a_rels[0], b_rels[0]
            if p_old == p_new:
                record(p_new, p_old, p_new)
            else:
                record(p_new, p_old, p_new, moved_from=p_old)
        else:
            for rel in sorted(set(a_rels) | set(b_rels)):
                record(rel, rel if rel in a_rels else None, rel if rel in b_rels else None)

    total = zero()
    for c in CATS:
        add(total, by_cat[c])
    out = {"total": total, "by_category": by_cat, "by_module": dict(sorted(by_mod.items())), "files": files}
    if moved:
        out["moved"] = moved
    if duplicates:
        out["duplicates"] = duplicates
    if scopes is not None:
        out["by_scope"] = by_scope
    return out


def sizes(s: Snapshot, depth: int | None) -> dict:
    by_cat, by_mod = {c: 0 for c in CATS}, {}
    for rel in s.counted():
        n = len(s.rows(rel))
        by_cat[meter.classify_rel(rel)] += n
        by_mod[module_of(rel, depth)] = by_mod.get(module_of(rel, depth), 0) + n
    return {"total": sum(by_cat.values()), "by_category": by_cat, "by_module": dict(sorted(by_mod.items()))}


def digest(s: Snapshot, rels: list[str]) -> str:
    h = hashlib.sha256()
    for r in rels:
        h.update(r.encode() + b"\0" + hashlib.sha256(s.files[r]).digest())
    return h.hexdigest()


def resolve(repo: Path, ref: str) -> str:
    return WORKTREE if ref == WORKTREE else git(repo, "rev-parse", "--verify", ref + "^{commit}").strip()


def check_review_keys(document: yaml.Node | None, ledger_path: Path) -> None:
    steps = document
    for name in ("active_review", "steps"):
        if not isinstance(steps, yaml.MappingNode):
            return
        steps = next((value for key, value in reversed(steps.value) if key.value == name), None)
    if not isinstance(steps, yaml.MappingNode):
        return
    scopes = [("active_review.steps", steps)]
    scopes.extend((f"active_review.steps.{key.value}", step) for key, step in steps.value
                  if isinstance(step, yaml.MappingNode))
    for scope, mapping in scopes:
        seen = set()
        for key, _ in mapping.value:
            if not isinstance(key, yaml.ScalarNode):
                continue
            if key.value in seen:
                raise ActiveReviewError(f"{ledger_path}:{key.start_mark.line + 1} 重复定义 {scope}.{key.value}")
            seen.add(key.value)


def load_ledger(repo: Path, ledger_path: Path) -> dict:
    if not ledger_path.is_file():
        return {}
    loader = yaml.SafeLoader(ledger_path.read_text(encoding="utf-8"))
    try:
        document = loader.get_single_node()
        check_review_keys(document, ledger_path)
        ledger = loader.construct_document(document) if document is not None else None
    finally:
        loader.dispose()
    ledger = ledger or {}
    if not isinstance(ledger, dict):
        raise ReportError("预算台账顶层须为映射")
    for step_id, step in (ledger.get("active_review") or {}).get("steps", {}).items():
        field = f"{ledger_path} 的 active_review.steps.{step_id}.first"
        first = step.get("first")
        if not isinstance(first, str) or not first.strip():
            raise ActiveReviewError(f"{field} 须填写首次验证节点")
        if not (repo / first.partition("::")[0]).is_file():
            raise ActiveReviewError(f"{field} 指向不存在的测试文件，{first}")
    return ledger


def verification_endpoints(repo: Path, head: str, base_ref: str | None = None) -> tuple[str, str]:
    if base_ref is not None:
        return resolve(repo, base_ref), WORKTREE
    if git(repo, "status", "--porcelain", "-uall", "--", "extensions"):
        return head, WORKTREE
    _, *parents = git(repo, "rev-list", "--parents", "-1", head).split()
    if not parents:
        raise ReportError(f"HEAD {head} 没有可用的首父提交作为验证计量基线")
    return parents[0], head


def verification_delta(repo: Path, base_ref: str | None = None) -> dict:
    """一次离线验证的计量端点，文件键相对 extensions/。

    干净工作树且未显式给基线时用 HEAD 的首父；首父不可用时抛出 ReportError。
    """
    cache = {}
    try:
        head = resolve(repo, "HEAD")
        base, to = verification_endpoints(repo, head, base_ref)
        active = load_ledger(repo, repo / LEDGER).get("active_review")
        base_snap = snapshot(repo, base, cache)
        target = snapshot(repo, to, cache)
        snaps = [base_snap, target]
        if active:
            active_base = resolve(repo, str(active["base"]))
            in_scope = on_first_parent(repo, active_base, base) and on_first_parent(repo, base, head)
            if active_base != base and (in_scope or on_first_parent(repo, active_base, head)):
                snaps.append(snapshot(repo, active_base, cache))
        prepare_js_rows(snaps)
        delta = compare(base_snap, target, depth=None)
        review = active_step_review(repo, active, base, to, head, delta["files"], cache) if active else None
    except (OSError, tarfile.TarError) as exc:
        raise ReportError(f"读取验证计量端点失败：{exc}") from exc

    total = delta["total"]
    report = {"base": base, "to": to, "head": head, "delivery_sha256": digest(target, sorted(target.files)),
              "G": total["G"], "X": total["X"], "net": total["G"] - total["X"],
              "relocated": total["relocated"], "files": delta["files"]}
    if review is not None:
        report["review"] = review
    return report


def on_first_parent(repo: Path, base: str, to: str) -> bool:
    """base 是否就是 to 的 first-parent 链上的一点（to 为工作区时取 HEAD）。"""
    tip = resolve(repo, "HEAD") if to == WORKTREE else to
    return base == tip or base in git(repo, "rev-list", "--first-parent", tip).split()


def review_actual(files: dict, paths: Iterable[str]) -> dict:
    g, x = 0, 0
    for path in paths:
        g += files[path]["G"]
        x += files[path]["X"]
    return {"G": g, "X": x, "net": g - x}


def active_step_review(repo: Path, active: dict, base: str, to: str, tip: str, files: dict, cache: dict) -> dict:
    """用计量文件的实际路径归因；一次搬迁可能触及新旧两个职责。"""
    active_base = resolve(repo, str(active["base"]))
    report = {"source": active["source"], "base": base, "to": to, "active_base": active_base, "steps": {}}
    in_scope = on_first_parent(repo, active_base, base) and on_first_parent(repo, base, tip)
    if active_base != base and (in_scope or on_first_parent(repo, active_base, tip)):
        cumulative = compare(snapshot(repo, active_base, cache), snapshot(repo, to, cache), depth=None)
        if cumulative["files"]:
            g, x = cumulative["total"]["G"], cumulative["total"]["X"]
            report["cumulative"] = {"base": active_base, "to": to, "G": g, "X": x, "net": g - x}
    if not in_scope:
        return {**report, "status": "outside_active_review"}
    if not files:
        return {**report, "status": "no_changes"}

    anchors: dict[str, list[str]] = {}
    unmapped, shared = [], {}
    for path, row in files.items():
        paths = [path, row["moved_from"]] if "moved_from" in row else [path]
        matches = [step_id for step_id, step in active["steps"].items()
                   if any(fnmatch.fnmatchcase(rel, pattern) for pattern in step["paths"] for rel in paths)]
        if not matches:
            unmapped.append(path)
        if len(matches) > 1:
            shared[path] = matches
        for step_id in matches:
            anchors.setdefault(step_id, []).append(path)

    status = "single_step" if len(anchors) == 1 else "multiple_steps" if anchors else "unmapped"
    for step_id, matched in anchors.items():
        step = active["steps"][step_id]
        measured = [path for path in matched if path not in shared]
        actual = review_actual(files, measured)
        estimate = {metric: step[metric] for metric in ("G", "X")}
        estimate["net"] = [estimate["G"][0] - estimate["X"][1], estimate["G"][1] - estimate["X"][0]]
        row = {"first": step["first"], "matched_paths": matched, "measured_paths": measured,
               "actual": actual, "estimate": estimate}
        if measured:
            largest = max(measured, key=lambda path: files[path]["G"] + files[path]["X"])
            row["largest_change"] = {"path": largest, "G": files[largest]["G"], "X": files[largest]["X"]}
        if status == "single_step" and measured:
            row["difference"] = {metric: actual[metric] - min(max(actual[metric], low), high)
                                 for metric, (low, high) in estimate.items()}
        report["steps"][step_id] = row
    return {**report, "status": status, "unmapped_paths": unmapped, "shared_paths": shared,
            "unmapped_actual": review_actual(files, unmapped), "shared_actual": review_actual(files, shared)}


def review_count_text(actual: dict) -> str:
    return f"G{actual['G']}/X{actual['X']}/净{actual['net']:+d}"


def step_review_lines(review: dict) -> list[str]:
    status = review["status"]
    to = review["to"] if review["to"] == WORKTREE else review["to"][:8]
    lines = []
    if cumulative := review.get("cumulative"):
        lines.append(f"本轮累计端点差分（{cumulative['base'][:8]} → {to}）{review_count_text(cumulative)}。")
    if status in ("outside_active_review", "no_changes"):
        message = {"outside_active_review": "比较基线不在本轮实施范围内",
                   "no_changes": "本次无计量变动"}[status]
        return [*lines, f"分步复核未应用（{review['source']}），{message}。"]
    lines.append(f"本次分步复核（{review['source']}，{review['base'][:8]} → {to}），步骤实测只计唯一归属文件。")
    for step_id, step in review["steps"].items():
        estimate, actual = step["estimate"], step["actual"]
        ranges = " / ".join(f"{label} {estimate[key][0]}～{estimate[key][1]}"
                            for key, label in (("G", "G"), ("X", "X"), ("net", "净")))
        measured = f"实测 {review_count_text(actual)}" if step["measured_paths"] else "本次无唯一归属文件"
        lines.append(f"{step_id} 原估 {ranges}，{measured}。命中文件为 {', '.join(step['matched_paths'])}。")
        if "difference" in step:
            d = step["difference"]
            lines.append(f"区间外差额 G{d['G']:+d}/X{d['X']:+d}/净{d['net']:+d}。")
            if d["G"] > 0:
                lines.append("唯一归属文件的新增超过原估，沿主要增量文件核实际消费者和既有实现能否复用。")
            if d["X"] < 0:
                lines.append("唯一归属文件的退出少于原估，核未归属改动、原职责的消费者和旧入口是否已迁移。")
        if "largest_change" in step:
            largest = step["largest_change"]
            lines.append(f"最大增退来源 extensions/{largest['path']} +{largest['G']} -{largest['X']}。")
        lines.append(f"首次真实验证用 `{step['first']}`。")
    if review["unmapped_paths"]:
        lines.append(f"未命中文件 {review_count_text(review['unmapped_actual'])}，"
                     f"涉及 {', '.join(review['unmapped_paths'])}。")
    if review["shared_paths"]:
        lines.append(f"多义文件 {review_count_text(review['shared_actual'])}。")
        for path, steps in review["shared_paths"].items():
            lines.append(f"{path} 同时匹配 {', '.join(steps)}。")
    return lines


def chain(repo: Path, base: str, to: str, cache: dict) -> list[str]:
    """base 之后改了 extensions 的 first-parent 提交；to 是工作区且与 HEAD 不同时再加一段。"""
    head = resolve(repo, "HEAD") if to == WORKTREE else to
    refs = [ln for ln in git(repo, "rev-list", "--first-parent", "--reverse", f"{base}..{head}",
                             "--", "extensions").split() if ln]
    if head not in refs and head != base:
        refs.append(head)   # 端点本身没改 extensions 时也作为一点，保证 series 收在 to
    if to == WORKTREE and snapshot(repo, WORKTREE, cache).files != snapshot(repo, head, cache).files:
        refs.append(WORKTREE)
    return refs


def series(repo: Path, base: str, to: str, cache: dict, depth: int | None,
           refs: list[str] | None = None):
    points, steps, prev = [], [], snapshot(repo, base, cache)
    points.append({"at": base, **sizes(prev, depth)})
    for ref in (chain(repo, base, to, cache) if refs is None else refs):
        cur = snapshot(repo, ref, cache)
        d = compare(prev, cur, depth)
        subject = "" if ref == WORKTREE else git(repo, "show", "-s", "--format=%s", ref).strip()
        steps.append({"at": ref, "subject": subject, **{k: d[k] for k in ("total", "by_category", "by_module")}})
        points.append({"at": ref, **sizes(cur, depth)})
        prev = cur
    inv = {"total": zero(), "by_category": {c: zero() for c in CATS}, "by_module": {}}
    for s in steps:
        add(inv["total"], s["total"])
        for c in CATS:
            add(inv["by_category"][c], s["by_category"][c])
        for m, v in s["by_module"].items():
            add(inv["by_module"].setdefault(m, zero()), v)
    peak = {"total": max(points, key=lambda p: p["total"]),
            "by_category": {c: max(points, key=lambda p: p["by_category"][c]) for c in CATS}}
    peak = {"total": {"value": peak["total"]["total"], "at": peak["total"]["at"]},
            "by_category": {c: {"value": p["by_category"][c], "at": p["at"]} for c, p in peak["by_category"].items()}}
    return steps, inv, peak


def churn(inv: dict, end: dict) -> dict:
    return {k: inv["total"][k] - end["total"][k] for k in ("G", "X")}


def band(ratio: float) -> tuple[str, str]:
    for top, name, action in BANDS:
        if top is None or ratio * 100 <= top:
            return name, action
    raise AssertionError


def control(ledger: dict, base_sha: str, to_snap: Snapshot, endpoint: dict, peak: dict,
            pkg: dict | None, repo: Path, depth: int | None) -> dict:
    out = {"note": "机械对照，只报不判；必要性、替代方案与旧路径退出由 reviewer 按 AGENTS §5 判断"}
    ver = ledger.get("release") or {}
    if ver.get("baseline_ref") and resolve(repo, str(ver["baseline_ref"])) == base_sha:
        cap = ver.get("control_g")
        actual = endpoint["total"]["G"]
        out["version"] = {"id": ver.get("id"), "G": actual, "control_g": cap,
                          "delta": difference(actual, cap), "within": cap is None or actual <= cap}
    closed = str((ledger.get("requirement") or {}).get("status")) == "closed"
    now = sizes(to_snap, depth)
    rows = {}
    category_estimates = ledger.get("categories") or {}
    unknown = category_estimates.keys() - set(CATS)
    if unknown:
        raise ReportError(f"台账含未知计量类型：{', '.join(sorted(unknown))}")
    for c, actual in (*now["by_category"].items(), ("total", now["total"])):
        estimate = ledger.get("total") if c == "total" else category_estimates.get(c)
        estimate = estimate or {}
        target, ceiling = estimate.get("target"), estimate.get("interim_ceiling")
        bound = target if closed else ceiling
        peak_value = None if peak is None else (peak["total"] if c == "total" else peak["by_category"][c])["value"]
        rows[c] = {"actual": actual, "interim_ceiling": ceiling, "target": target,
                   "bound_in_force": "target" if closed else "interim_ceiling",
                   "within": bound is None or actual <= bound, "peak": peak_value,
                   "delta_to_bound": difference(actual, bound), "delta_to_target": difference(actual, target),
                   "peak_delta_to_interim_ceiling": difference(peak_value, ceiling)}
    out["categories"] = rows
    if pkg:
        out["package"] = pkg["control"]
    return out


def difference(actual: int | None, estimate: int | None) -> int | None:
    return None if actual is None or estimate is None else actual - estimate


def confirmation_applies(repo: Path, record: dict, bands: tuple, start: str,
                         to: str, cache: dict) -> bool:
    """只复用明确裁定整个包、且绑定当前交付的具名决定。旧账仍作为历史输出。"""
    if (record.get("band") not in bands or record.get("decision") not in ("approved", "rework")
            or record.get("scope") != "package"
            or not all(isinstance(record.get(k), str) and record[k].strip() for k in ("by", "source"))
            or (record["decision"] == "approved" and
                (record.get("pending_confirmation_g", 0) != 0 or record.get("unapproved_overrun_g", 0) != 0))):
        return False
    ref = record.get("at_ref")
    if not ref:
        return False
    if not isinstance(ref, str) or not re.fullmatch(r"[0-9a-fA-F]{40}(?:[0-9a-fA-F]{24})?", ref):
        raise ReportError(f"整包裁定的 at_ref 须为完整提交 SHA：{ref}")
    reviewed = resolve(repo, ref)
    if not on_first_parent(repo, start, reviewed) or not on_first_parent(repo, reviewed, to):
        return False
    return snapshot(repo, reviewed, cache).files == snapshot(repo, to, cache).files


def package_report(repo: Path, ledger: dict, pid: str, to: str, base: Snapshot, cache: dict,
                   depth: int | None, refs: list[str] | None = None) -> dict:
    entry = next((p for p in ledger.get("packages") or [] if p.get("id") == pid), None)
    if entry is None:
        raise ReportError(f"台账 packages 里没有 id={pid}")
    start = resolve(repo, str(entry["start_ref"]))
    if not on_first_parent(repo, start, to):
        raise ReportError(f"包 {pid} 的起点 {start[:8]} 不在当前对象的 first-parent 链上，包累计前置不成立：起点须取本线上的提交")
    scopes = entry.get("scopes") or None
    opening, current = snapshot(repo, start, cache), snapshot(repo, to, cache)
    pkg_refs = chain(repo, start, to, cache) if refs is None else refs
    end = compare(opening, current, depth, scopes, origin_base=base)
    steps, inv, _ = series(repo, start, to, cache, depth, refs=pkg_refs)
    check_measurements(sizes(opening, depth), sizes(current, depth), end, inv, label=f"包 {pid} ")
    if scopes:   # 责任项按文件归属，逐段累加
        inv["by_scope"] = compare_scopes_series(repo, start, to, cache, depth, scopes, refs=pkg_refs)
    approved = entry.get("approved_g")
    actual_g = inv["total"]["G"]
    records = entry.get("confirmations") or []
    ctl = {"approved_g": approved, "invested_G": actual_g, "delta_to_approved_g": difference(actual_g, approved),
           "review_status": "not_required", "confirmation_missing": False, "confirmations": [],
           "historical_confirmations": records}
    if approved:
        ratio = actual_g / approved
        name, action = band(ratio)
        need = {"125–150%": ("125–150%", ">150%"), ">150%": (">150%",)}.get(name, ())
        decisions = [c for c in records if confirmation_applies(repo, c, need, start, to, cache)]
        decision = decisions[-1] if decisions else None
        ctl.update({"R": round(ratio, 4), "band": name, "action": action,
                    "confirmation_missing": bool(need) and decision is None})
        if decision:
            ctl["review_decision"] = decision
            ctl["historical_confirmations"] = [c for c in records if c is not decision]
            if decision["decision"] == "approved":
                ctl.update(review_status="confirmed", confirmations=[decision])
            else:
                ctl["review_status"] = "rework"
        elif need:
            ctl["review_status"] = "pending"
        elif ratio > 1:
            ctl["review_status"] = "self_review"
    elif actual_g:
        ctl.update(review_status="unbudgeted",
                   action="原预算没有正分母，R 不适用；新增的职责按 AGENTS §5 由设计者核对")
    pred = entry.get("predicted") or {}
    if pred:
        comparison = {}
        for k, estimate in pred.items():
            actual = inv["by_scope"].get(k, zero()) if k != "total" and scopes else inv["total"]
            comparison[k] = {"predicted": estimate, "invested": actual,
                             "delta": {metric: actual[metric] - estimate[metric] for metric in ("G", "X")
                                       if isinstance(estimate, dict) and metric in estimate}}
        ctl["predicted_vs_actual"] = comparison
    return {"id": pid, "start_ref": start, "approved_g": approved, "endpoint": end, "invested": inv,
            "churn": churn(inv, end), "series": steps, "control": ctl}


def compare_scopes_series(repo, start, to, cache, depth, scopes, refs: list[str] | None = None) -> dict:
    acc, prev = {}, snapshot(repo, start, cache)
    for ref in (chain(repo, start, to, cache) if refs is None else refs):
        cur = snapshot(repo, ref, cache)
        for k, v in compare(prev, cur, depth, scopes)["by_scope"].items():
            add(acc.setdefault(k, zero()), v)
        prev = cur
    return acc


def build(repo: Path, ledger_path: Path, base_ref: str | None, to_ref: str, pid: str | None,
          depth: int | None, estimate_total: int | None = None) -> dict:
    if estimate_total is not None and estimate_total < 0:
        raise ReportError("--estimate-total 须为非负整数")
    ledger = load_ledger(repo, ledger_path)
    default_worktree_review = base_ref is None and to_ref == WORKTREE
    base_ref = base_ref or (ledger.get("release") or {}).get("baseline_ref")
    if not base_ref:
        raise ReportError("没有 --base，台账也没有 release.baseline_ref")
    cache: dict = {}
    base, to = resolve(repo, str(base_ref)), resolve(repo, to_ref)
    head = resolve(repo, "HEAD")
    linear = on_first_parent(repo, base, to)
    a, b = snapshot(repo, base, cache), snapshot(repo, to, cache)
    if to == WORKTREE:
        snapshot(repo, head, cache)
    main_refs: list[str] | None = None
    if linear:
        main_refs = chain(repo, base, to, cache)
        for ref in main_refs:
            snapshot(repo, ref, cache)
    pkg_refs: list[str] | None = None
    if pid:
        entry = next((p for p in ledger.get("packages") or [] if p.get("id") == pid), None)
        if entry is None:
            raise ReportError(f"台账 packages 里没有 id={pid}")
        pkg_start = resolve(repo, str(entry["start_ref"]))
        if not on_first_parent(repo, pkg_start, to):
            raise ReportError(f"包 {pid} 的起点 {pkg_start[:8]} 不在当前对象的 first-parent 链上，包累计前置不成立：起点须取本线上的提交")
        snapshot(repo, pkg_start, cache)
        pkg_refs = chain(repo, pkg_start, to, cache)
        for ref in pkg_refs:
            snapshot(repo, ref, cache)
    active = ledger.get("active_review")
    step_pair: tuple[str, str] | None = None
    if active:
        step_base, step_to = verification_endpoints(repo, head) if default_worktree_review else (base, to)
        step_pair = (step_base, step_to)
        snapshot(repo, step_base, cache)
        snapshot(repo, step_to, cache)
        active_base = resolve(repo, str(active["base"]))
        step_tip = head if step_to == WORKTREE else step_to
        in_scope = on_first_parent(repo, active_base, step_base) and on_first_parent(repo, step_base, step_tip)
        if active_base != step_base and (in_scope or on_first_parent(repo, active_base, step_tip)):
            snapshot(repo, active_base, cache)
    prepare_js_rows(cache.values())

    endpoint = compare(a, b, depth)
    steps, inv, peak = series(repo, base, to, cache, depth, refs=main_refs) if linear else (None, None, None)
    applicability = {"first_parent": linear, "reason": None, "not_executed": []}
    if not linear:
        applicability["reason"] = (f"基线 {base[:8]} 不在当前对象的 first-parent 链上：逐提交序列会混入另一条父链的历史，"
                                   "只采用 endpoint")
        applicability["not_executed"] = ["series/invested/churn/peak", "invested 守恒检查", "control 各类型 peak"]
    dirty = []
    if to == WORKTREE:
        h = snapshot(repo, head, cache)
        dirty = sorted(r for r in set(b.files) | set(h.files) if b.files.get(r) != h.files.get(r))
    counted, delivered = b.counted(), sorted(b.files)
    identity = {
        "base": base, "to": to, "head": head,
        "uncommitted": [f"extensions/{r}" for r in dirty],
        "uncommitted_counted": [f"extensions/{r}" for r in dirty if meter.classify_rel(r)],
        "counted_files": {"total": len(counted), "by_category": {
            c: sum(1 for r in counted if meter.classify_rel(r) == c) for c in CATS}, "sha256": digest(b, counted)},
        "delivered_files": {"total": len(delivered), "sha256": digest(b, delivered)},
        "excluded_files": len(delivered) - len(counted),
    }
    dups = duplicate_map(b)
    if dups:
        identity["duplicate_counted"] = dups
    totals = {"base": sizes(a, depth), "to": sizes(b, depth)}
    totals["net"] = totals["to"]["total"] - totals["base"]["total"]
    pkg = package_report(repo, ledger, pid, to, a, cache, depth, refs=pkg_refs) if pid else None
    report = {"identity": identity, "totals": totals, "endpoint": endpoint, "applicability": applicability,
              "series": steps, "invested": inv, "churn": churn(inv, endpoint) if inv else None, "peak": peak}
    if active and step_pair is not None:
        step_base, step_to = step_pair
        step_files = (endpoint["files"] if (step_base, step_to) == (base, to)
                      else compare(snapshot(repo, step_base, cache), snapshot(repo, step_to, cache), depth)["files"])
        report["review"] = active_step_review(repo, active, step_base, step_to,
                                              head if step_to == WORKTREE else step_to, step_files, cache)
    if pkg:
        report["package"] = pkg
    report["control"] = control(ledger, base, b, endpoint, peak, pkg, repo, depth)
    if estimate_total is not None:
        actual = totals["to"]["total"]
        report["control"]["estimate_total"] = {
            "actual": actual, "estimate": estimate_total, "delta": actual - estimate_total}
    if dups:
        report["control"]["duplicate_counted"] = dups
    check(report)
    return report


def check(r: dict) -> None:
    check_measurements(r["totals"]["base"], r["totals"]["to"], r["endpoint"], r["invested"])


def check_measurements(base: dict, current: dict, endpoint: dict, invested: dict | None, label: str = "") -> None:
    """每个计量对象均满足 基线 + G − X = 当前，且各分项加总等于合计。"""
    groups = ("by_category", "by_module")
    for name, point in (("base", base), ("to", current)):
        for group in groups:
            if sum(point[group].values()) != point["total"]:
                raise ReportError(f"{label}totals.{name}.{group} 行数之和不等于合计")
    for name, measurement in (("endpoint", endpoint), ("invested", invested)):
        if measurement is None:
            continue
        totals = measurement["total"]
        if base["total"] + totals["G"] - totals["X"] != current["total"]:
            raise ReportError(f"{label}{name} 的 G/X 与两端总量不守恒")
        parts = (*groups, "files") if name == "endpoint" else groups
        for part in parts:
            rows = measurement[part]
            for metric in ("G", "X"):
                if sum(v[metric] for v in rows.values()) != totals[metric]:
                    raise ReportError(f"{label}{name}.{part}.{metric} 之和不等于合计")
        for group in groups:
            rows = measurement[group]
            before, after = base[group], current[group]
            for key in sorted(before.keys() | after.keys() | rows.keys()):
                counts = rows.get(key) or {"G": 0, "X": 0}
                if before.get(key, 0) + counts["G"] - counts["X"] != after.get(key, 0):
                    raise ReportError(f"{label}{name}.{group}.{key} G/X 与两端行数不守恒")


def markdown(r: dict) -> str:
    i, t, e, inv = r["identity"], r["totals"], r["endpoint"], r["invested"]
    sh = lambda s: s if s == WORKTREE else s[:8]  # noqa: E731
    na = {"G": "—", "X": "—"}
    cell = lambda pk: "—" if pk is None else f"{pk['value']}（{sh(pk['at'])}）"  # noqa: E731
    lines = [f"# 机制预算统计 {sh(i['base'])} → {sh(i['to'])}", "",
             f"- 计量文件 {i['counted_files']['total']}（摘要 {i['counted_files']['sha256'][:12]}），"
             f"交付文件 {i['delivered_files']['total']}（摘要 {i['delivered_files']['sha256'][:12]}），HEAD {i['head'][:8]}",
             f"- 未提交的计量文件：{', '.join(i['uncommitted_counted']) or '无'}", "",
             "## 按类型", "",
             "| 类型 | 基线 | 当前 | 净增 | endpoint G | 其中 relocated | endpoint X | 新增/删除文件 | invested G | invested X | peak（发生点） |",
             "|---|---:|---:|---:|---:|---:|---:|---|---:|---:|---|"]
    for c in CATS:
        ec = e["by_category"][c]
        ic, pk = (inv["by_category"][c], r["peak"]["by_category"][c]) if inv else (na, None)
        lines.append(f"| {c} | {t['base']['by_category'][c]} | {t['to']['by_category'][c]} | "
                     f"{t['to']['by_category'][c] - t['base']['by_category'][c]} | {ec['G']} | {ec['relocated']} | {ec['X']} | "
                     f"{ec['files_added']}/{ec['files_removed']} | {ic['G']} | {ic['X']} | {cell(pk)} |")
    et = e["total"]
    it, pk = (inv["total"], r["peak"]["total"]) if inv else (na, None)
    lines += [f"| **合计** | {t['base']['total']} | {t['to']['total']} | {t['net']} | {et['G']} | {et['relocated']} | "
              f"{et['X']} | {et['files_added']}/{et['files_removed']} | {it['G']} | {it['X']} | {cell(pk)} |",
              "", (f"churn（invested − endpoint）：G{r['churn']['G']} / X{r['churn']['X']}；series {len(r['series'])} 段。" if inv else
                   f"series/invested/churn/peak 不适用：{r['applicability']['reason']}；未执行：{'、'.join(r['applicability']['not_executed'])}。"), "",
              "## 按模块（endpoint）", "", "| 模块 | 当前 | G | X | relocated |", "|---|---:|---:|---:|---:|"]
    for m, v in e["by_module"].items():
        lines.append(f"| {m} | {t['to']['by_module'].get(m, 0)} | {v['G']} | {v['X']} | {v['relocated']} |")
    if e.get("moved"):
        lines += ["", "## 搬迁文件（实际地址与移动来源）", "", "| 实际地址 | 移动来源 | 类型 | G | X |", "|---|---|---|---:|---:|"]
        for mv in e["moved"]:
            lines.append(f"| {mv['to']} | {mv['from']} | {mv['category']} | {mv['G']} | {mv['X']} |")
    if i.get("duplicate_counted") or e.get("duplicates"):
        dups = i.get("duplicate_counted") or {k: v["to"] for k, v in (e.get("duplicates") or {}).items()}
        lines += ["", "## 重复并存（旧新副本分别计量）", ""]
        for canon, paths in dups.items():
            lines.append(f"- `{canon}`：{', '.join(paths)}")
    c = r["control"]
    if "review" in r:
        lines += ["", "## 实施中分步复核", ""]
        lines.extend(f"- {line}" for line in step_review_lines(r["review"]))
    lines += ["", "## 预算对照", "",
              "差额供交回时定位改动。预算项已放行或未触发具名复核时，实际发现的质量缺陷仍按其评审处理。", ""]

    def shown(value: int | None) -> str:
        return "—" if value is None else str(value)

    def delta(value: int | None) -> str:
        return "—" if value is None else f"{value:+}"

    if "version" in c:
        v = c["version"]
        lines += [f"整版 {v['id']} endpoint G 实测 {v['G']}，台账控制数 {shown(v['control_g'])}，差额 {delta(v['delta'])}。", ""]
    lines += ["| 类型 | 实测 | 在途估计 | 期末估计 | 实测−在途或期末参照 | 实测−期末估计 | 实测峰值 | 峰值−在途估计 |",
              "|---|---:|---:|---:|---:|---:|---:|---:|"]
    for k, v in c["categories"].items():
        lines.append(f"| {k} | {v['actual']} | {shown(v['interim_ceiling'])} | {shown(v['target'])} | "
                     f"{delta(v['delta_to_bound'])} | {delta(v['delta_to_target'])} | "
                     f"{shown(v['peak'])} | {delta(v['peak_delta_to_interim_ceiling'])} |")
    if "estimate_total" in c:
        est = c["estimate_total"]
        lines += ["", f"总量实测 {est['actual']}，方案原估 {est['estimate']}，差额 {delta(est['delta'])}。"]
    if "package" in r:
        p, pc = r["package"], r["package"]["control"]
        pe = p["endpoint"]["total"]
        lines += ["", f"- 包 {p['id']}（起点 {p['start_ref'][:8]}）累计 invested G{pc['invested_G']}"
                  f"，原批准 G {shown(pc['approved_g'])}，差额 {delta(pc['delta_to_approved_g'])}。"
                  f"端点 G{pe['G']}/X{pe['X']}（退出保留行 {pe.get('X_retained', 0)}、退出本版新增行 {pe.get('X_version_added', 0)}）。"]
        if "R" in pc:
            lines.append(f"- R={pc['R']:.1%}，{pc['band']}。{pc['action']}。")
        elif "action" in pc:
            lines.append(f"- {pc['action']}。")
        if pc["review_status"] == "pending":
            lines.append("- 交回状态为**待设计者复核**。")
        elif pc["review_status"] == "confirmed":
            lines.append("- 当前交付已有具名预算裁定。")
        elif pc["review_status"] == "rework":
            lines.append("- 交回裁定为**按设计者所列问题返修**。")
        if "review_decision" in pc:
            decision = pc["review_decision"]
            lines.append(f"- {decision['by']} 在 {sh(decision['at_ref'])} 的裁定依据见 `{decision['source']}`。")
        for scope, row in pc.get("predicted_vs_actual", {}).items():
            for metric, amount in row["delta"].items():
                lines.append(f"- {scope} {metric} 原估 {row['predicted'][metric]}，"
                             f"实测 {row['invested'][metric]}，差额 {delta(amount)}。")
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--repo", default=str(TOOL_REPO))
    ap.add_argument("--ledger", help="缺省 <repo>/test/regression/mechanism-budget.yaml")
    ap.add_argument("--base")
    ap.add_argument("--to", default=WORKTREE)
    ap.add_argument("--package")
    ap.add_argument("--depth", type=int)
    ap.add_argument("--estimate-total", type=int, help="额外对照方案的原总量估算")
    ap.add_argument("--out")
    a = ap.parse_args(argv)
    repo = Path(a.repo).resolve()
    ledger = Path(a.ledger) if a.ledger else repo / LEDGER
    try:
        report = build(repo, ledger, a.base, a.to, a.package, a.depth, a.estimate_total)
    except ReportError as exc:
        print(f"[budget_report] {exc}", file=sys.stderr)
        return 2
    md = markdown(report)
    if a.out:
        out = Path(a.out)
        out.mkdir(parents=True, exist_ok=True)
        (out / "budget-report.json").write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
        (out / "budget-report.md").write_text(md, encoding="utf-8")
    sys.stdout.reconfigure(encoding="utf-8")
    print(md)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
