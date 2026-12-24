"""使用统计的事实层：一次 collect 从本仓 usage 与 Git 得出逐需求事实与汇总，报告由模型按模板写。

只读两样：一份 usage 字节快照与一个 Git HEAD，所有数字只出自它们；不补记 usage，不读需求目录、运行态与身份件——
最后一步由记录端在交付与提交之前收尾，没有 `doc/features/` 的代码仓同样能统计。需求按 usage 键里的编号与启动身份展示。
Git 归属看 usage 的变更：一笔提交新增了某个节点、或改了某个节点的记录内容，就是这个需求的提交（比的是提交前后的
JSON 对象，不看行数与排版）；merge 只把与每个父提交都不同的那部分算作它自己的改动。一笔提交带了几个需求，
每个需求都计整笔并标「混合提交」，汇总行数按提交哈希去重；人与提交的个数照常去重。事实写进系统临时目录下
本次独有的 `story-stats-*` 目录的 facts.json，同目录的 report.md 由模型写；目标工程里一个文件都不写。

    python stats.py collect --project-root <目标仓>

stdout 一个结果 JSON；失败退出 1 并说清原因。只用标准库与 git。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import sys
import tempfile
from collections import Counter
from datetime import datetime
from pathlib import Path

CONTRACT_FILE = Path(__file__).resolve().parents[2] / "story" / "contracts" / "usage.json"
CONTRACT = json.loads(CONTRACT_FILE.read_text(encoding="utf-8"))
SCHEMA, STEPS, UPDATE = CONTRACT["schema"], CONTRACT["steps"], "story update"
NODE_FIELDS = ("ext", "fw", "agent", "model", "steps")
KEY_RE = re.compile(r"(.+)-(\d{8}T\d{6}\.\d{3}Z)")
UNSUPPORTED_FORMAT_MSG = ("不符合 schema 1 字段合同的使用记录（需求键须为 <主体>-<UTC时间戳>，"
                          "节点仅含 ext/fw/agent/model/steps，步骤行仅含合同允许字段），不自动转换且不改写原文件")


class UsageError(Exception):
    """usage 读取或格式校验失败（stats 保持工程零写入）。"""


def _shape_problems(reqs: dict) -> tuple[bool, list[str]]:
    old, bad = False, []
    is_text = lambda v: v is None or isinstance(v, str)  # noqa: E731
    is_count = lambda v, low: isinstance(v, int) and not isinstance(v, bool) and v >= low  # noqa: E731
    for key, node in reqs.items():
        if not isinstance(node, dict):
            bad.append(f"{key} 不是对象")
            continue
        steps = node.get("steps")
        rows = steps.values() if isinstance(steps, dict) else []
        if not KEY_RE.fullmatch(key) or {"name", "version", "features"} & set(node) \
                or any(isinstance(r, dict) and {"start", "verdict", "completed", "last_result"} & set(r) for r in rows):
            old = True
            continue
        bad += [f"{key} 缺 {f}" for f in NODE_FIELDS if f not in node]
        bad += [f"{key} 有合同外的字段 {f}" for f in node if f not in NODE_FIELDS]
        bad += [f"{key}.{f} 应为文字或 null" for f in ("ext", "fw", "agent", "model") if f in node and not is_text(node[f])]
        if not isinstance(steps, dict):
            bad.append(f"{key}.steps 不是对象")
            continue
        for step, row in steps.items():
            where = f"{key}.steps.{step}"
            allowed = {"spent", "rounds"} if step == UPDATE else {"spent"}
            if step not in STEPS:
                bad.append(f"{key}.steps 有合同外的步骤 {step}")
            elif not isinstance(row, dict) or set(row) - allowed:
                bad.append(f"{where} 只能有 {' / '.join(sorted(allowed))}")
            elif "spent" in row and not is_count(row["spent"], 0):
                bad.append(f"{where}.spent 应为非负整数秒")
            elif "rounds" in row and not is_count(row["rounds"], 1):
                bad.append(f"{where}.rounds 应为正整数")
    return old, bad


def _parse_usage(raw: bytes, name: str) -> dict:
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise UsageError(f"{name} 不是 UTF-8 文本（{exc}）") from exc
    if re.search(r"^(<<<<<<<|=======|>>>>>>>)", text, re.M):
        raise UsageError(f"{name} 里有合并冲突标记：按 Git 正常解决冲突后重跑，同一需求的 spent 不自动相加")
    try:
        data = json.loads(text)
    except ValueError as exc:
        raise UsageError(f"{name} 不是合法 JSON（{exc}）：修好后重跑，不会把它重置成空表") from exc
    if not isinstance(data, dict) or data.get("schema") != SCHEMA or not isinstance(data.get("requirements"), dict):
        raise UsageError(f"{name} 不是 schema {SCHEMA} 的使用记录：不支持的格式不改写")
    old, bad = _shape_problems(data["requirements"])
    if old:
        raise UsageError(f"{name} 是{UNSUPPORTED_FORMAT_MSG}")
    if bad:
        raise UsageError(f"{name} 的节点不合合同（{'；'.join(bad[:5])}{' 等' if len(bad) > 5 else ''}）："
                         f"字段合同见 {CONTRACT_FILE.as_posix()}，修好后重跑，原文件不改写")
    return data


def _snapshot_usage(record: Path) -> tuple[bytes, dict]:
    if not record.exists():
        return b"", {"schema": SCHEMA, "requirements": {}}
    try:
        raw = record.read_bytes()
    except OSError as exc:
        raise UsageError(f"{record.name} 读不出（{exc}）") from exc
    return raw, _parse_usage(raw, record.name)

TEMPLATE = Path(__file__).resolve().parents[1] / "templates" / "report.md"


class StatsError(Exception):
    """统计做不成：原因原样报给 Skill，不出一份看似完整的事实。"""


def git(root: Path, *args: str, ok: bool = False, raw: bool = False) -> str | bytes | None:
    """`raw` 原样返回字节：记录正文交给 usage 自己校验编码，不先替换坏字节。"""
    p = subprocess.run(["git", "-C", str(root), *args], capture_output=True)
    if p.returncode:
        if ok:
            return None
        raise StatsError(f"git {args[0]} 失败（{p.stderr.decode('utf-8', 'replace').strip()[:300]}）：统计要在目标 Git 仓里跑")
    return p.stdout if raw else p.stdout.decode("utf-8", "replace")


class History:
    """HEAD 可达历史里 usage 的每一版节点与每笔提交的变更量；同一提交只读一次。"""

    def __init__(self, root: Path, record: str):
        self.root, self.record, self.nodes, self.stats = root, record, {}, {}
        self.gaps = []
        self.merges = set()

    def at(self, sha: str) -> dict:
        """这一版的节点：这一版确实没有文件是空的；Git 查不了、文件在却读不出或不合合同，报告缺证，不当作空表。"""
        if sha not in self.nodes:
            where = f"提交 {sha[:12]} 的 {self.record}"
            try:
                listed = git(self.root, "ls-tree", "--name-only", sha, "--", self.record)   # 按工程目录解析
                blob = git(self.root, "show", f"{sha}:./{self.record}", raw=True) if listed.strip() else None
            except StatsError as exc:
                raise StatsError(f"{where}查不了：{exc}") from exc
            try:
                self.nodes[sha] = _parse_usage(blob, where)["requirements"] if blob is not None else {}
            except UsageError as exc:
                raise StatsError(f"{exc}——这一版读不出，它之后那笔提交改了哪些需求就算不出；"
                                 "按提交号核对那一版的记录") from exc
        return self.nodes[sha]

    def numstat(self, sha: str) -> tuple[int | None, int | None]:
        """合并提交只归属各父版均无的账本变化，不分摊整笔行数。"""
        if sha in self.merges:
            return None, None
        if sha not in self.stats:
            added = deleted = 0
            for line in (git(self.root, "show", "--numstat", "--format=", sha) or "").splitlines():
                a, d = (line.split("\t") + ["", ""])[:2]
                if a.isdigit() and d.isdigit():
                    added, deleted = added + int(a), deleted + int(d)
            self.stats[sha] = (added, deleted)
        return self.stats[sha]

    def touched(self, head: str) -> list[dict]:
        """改过 usage 的提交，各带它新增或改动的节点键。"""
        out = []
        log = git(self.root, "log", "--full-history", "--format=%H%x1f%P%x1f%an%x1f%ae%x1f%cI", head, "--", self.record)
        for line in log.splitlines():
            sha, parents, name, email, when = line.split("\x1f")
            # 限路径的历史和浅仓都会隐去父边，必须用提交原件区分根与不可达父版。
            header = git(self.root, "cat-file", "-p", sha).split("\n\n",1)[0]
            actual = [row[7:] for row in header.splitlines() if row.startswith("parent ")]
            versions = []
            for ref in [sha,*actual]:
                try:
                    versions.append(self.at(ref))
                except StatsError as exc:
                    self.gaps.append({"sha":ref,"affected":sha,"reason":str(exc)})
            if len(versions)!=len(actual)+1:
                continue
            after, before = versions[0], versions[1:] or [{}]
            keys = sorted(k for k, v in after.items() if all(b.get(k) != v for b in before))
            if keys:
                if len(actual)>1:
                    self.merges.add(sha)
                    self.gaps.append({"sha":sha,"parents":actual,"reason":"合并仅核相对全部父版的独有节点，整笔行数不可分摊"})
                out.append({"sha": sha, "author": name, "email": email.lower(), "committed_at": when, "keys": keys})
        return out


def groups(rows: list[dict], *fields: str) -> list[dict]:
    """按几个字段分组数需求，组按字段值排序。"""
    count = Counter(tuple(r[f] for f in fields) for r in rows)
    return [{**dict(zip(fields, k)), "requirements": n} for k, n in sorted(count.items(), key=lambda kv: [str(v) for v in kv[0]])]


def collect(root: Path) -> dict:
    record = CONTRACT["record"]
    raw, data = _snapshot_usage(root / Path(*record.split("/")))      # 摘要与所有数字出自同一份字节
    git(root, "rev-parse", "--git-dir")
    head = (git(root, "rev-parse", "--verify", "-q", "HEAD", ok=True) or "").strip() or None
    tracked = head is not None and git(root, "cat-file", "-e", f"{head}:./{record}", ok=True) is not None
    history = History(root, record)
    commits = history.touched(head) if head else []
    rows, devs, totals = [], {}, {}
    def counted(entries, field):
        values = [row[field] for row in entries if row[field] is not None]
        return sum(values) if values else None
    for key, node in sorted(data["requirements"].items()):
        number, stamp = KEY_RE.fullmatch(key).groups()
        mine = []
        for c in (c for c in commits if key in c["keys"]):
            added, deleted = history.numstat(c["sha"])
            mine.append({"sha": c["sha"], "author": c["author"], "email": c["email"], "committed_at": c["committed_at"],
                         "added": added, "deleted": deleted, "mixed": len(c["keys"]) > 1})
            devs.setdefault(c["email"], c["author"])
            totals[c["sha"]] = mine[-1]
        gaps = [g for g, miss in (("文件未入库", not tracked), ("无提交", not mine),
                                  ("身份未知", node["agent"] is None and node["model"] is None)) if miss]
        rows.append({"key": key, "number": number, "stamp": stamp,
                     "committers": sorted({(c["author"], c["email"]) for c in mine}), "steps": node["steps"],
                     "agent": node["agent"], "model": node["model"], "ext": node["ext"], "fw": node["fw"],
                     "commits": mine, "added": counted(mine, "added"), "deleted": counted(mine, "deleted"),
                     "gaps": gaps})
    steps = {}
    for step in STEPS:
        done = [r["steps"][step] for r in rows if step in r["steps"]]
        timed = [x["spent"] for x in done if "spent" in x]
        steps[step] = {"completed": len(done), "timed": len(timed), "spent_total": sum(timed),
                       **({"rounds_total": sum(x.get("rounds", 0) for x in done)} if step == UPDATE else {})}
    return {"project": root.name, "collected_at": datetime.now().astimezone().isoformat(timespec="seconds"),
            "head": head, "record": record, "record_tracked": tracked, "usage_sha256": hashlib.sha256(raw).hexdigest(),
            "requirements": rows, "evidence_gaps": history.gaps,
            "summary": {"requirements": len(rows), "developers": [{"author": n, "email": e} for e, n in sorted(devs.items())],
                        "commits": len(totals), "added": counted(totals.values(), "added"),
                        "deleted": counted(totals.values(), "deleted"), "steps": steps,
                        "identities": groups(rows, "agent", "model"), "versions": groups(rows, "ext", "fw")}}


def run(root: Path) -> dict:
    """事实写进本次独有的临时目录（不与别的统计共用，不用锁）；报告由模型按模板写到同目录。"""
    facts = collect(root)
    temp = Path(tempfile.gettempdir()).resolve()
    if temp.is_relative_to(root.resolve()):
        raise StatsError("系统临时目录位于工程内，请改用工程外的临时目录")
    folder = Path(tempfile.mkdtemp(prefix="story-stats-",dir=temp))
    (folder / "facts.json").write_text(json.dumps(facts, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return {"facts": (folder / "facts.json").as_posix(), "report": (folder / "report.md").as_posix(),
            "template": TEMPLATE.as_posix()}


def main() -> int:
    ap = argparse.ArgumentParser(description="使用统计事实（story-stats 内部入口）")
    ap.add_argument("action", choices=["collect"])
    ap.add_argument("--project-root", required=True)
    args = ap.parse_args()
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    try:
        out = run(Path(args.project_root).resolve())
    except OSError as exc:
        print(json.dumps({"ok": False, "error": f"统计事实写不进去（{exc}）：修好目录权限后重跑"}, ensure_ascii=False))
        return 1
    except (StatsError, UsageError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False))
        return 1
    print(json.dumps({"ok": True, **out}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
