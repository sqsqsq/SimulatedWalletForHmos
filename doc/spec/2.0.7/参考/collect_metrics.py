#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""从 output/verify 的既有日志重建离线测试的耗时与范围读数（一次性分析用，不是仓内固定工具）。

用法（仓根执行）::

    python doc/spec/2.0.7/参考/collect_metrics.py --json <输出>

归档位置：``doc/spec/2.0.7/参考/``，与《离线测试耗时与范围分析-20261126》配套；不是仓内固定工具。

数据都来自 ``verify.py`` 已经写下的东西：目录名给场景与起跑时刻，日志给 pytest 计数、
``--durations`` 的慢例与失效形态结论，文件的最后修改时间给结束时刻。不改测试、不启动用例。
日志里的中文可能因控制台编码而损坏，所以只解析 ASCII 数字与英文关键字。
"""
from __future__ import annotations

import argparse
import json
import re
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

REPO = Path(__file__).resolve().parents[4]
VERIFY = REPO / "output" / "verify"
NAME_RE = re.compile(r"^(\d{8})-(\d{6})-(.+)$")
SLOW_RE = re.compile(r"^([\d.]+)s (setup|call|teardown)\s+(\S+)$")
FAIL_RE = re.compile(r"FAIL (\d+)")
DELEGATED_RE = re.compile(r"\b(\d+)\b")


def summary_of(text: str) -> dict:
    """pytest 的末行计数：passed / failed / skipped / errors / 用时。"""
    for line in reversed([l.strip() for l in text.splitlines() if l.strip()]):
        if " passed" in line or " failed" in line or " error" in line:
            out = {}
            for key, pattern in (("passed", r"(\d+) passed"), ("failed", r"(\d+) failed"),
                                 ("skipped", r"(\d+) skipped"), ("errors", r"(\d+) errors?"),
                                 ("duration_s", r"in ([\d.]+)s")):
                m = re.search(pattern, line)
                if m:
                    out[key] = float(m.group(1)) if key == "duration_s" else int(m.group(1))
            if out:
                return out
    return {}


def slowest_of(text: str) -> list[dict]:
    rows = []
    for line in text.splitlines():
        m = SLOW_RE.match(line.strip())
        if m:
            rows.append({"seconds": float(m.group(1)), "phase": m.group(2), "test": m.group(3)})
    return rows[:10]


def read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def run_row(d: Path) -> dict:
    m = NAME_RE.match(d.name)
    if not m:
        return {}
    start = datetime.strptime(m.group(1) + m.group(2), "%Y%m%d%H%M%S")
    files = [f for f in d.rglob("*") if f.is_file()]
    # 用目录创建时刻（与文件 mtime 同一时钟）到最后一个文件的写入算墙钟；
    # 早期目录名与文件时间可能带时区偏移，不用目录名当起点。
    stamps = [datetime.fromtimestamp(f.stat().st_mtime) for f in files]
    begin = datetime.fromtimestamp(d.stat().st_ctime)
    wall = round((max(stamps) - begin).total_seconds() / 60, 1) if stamps and max(stamps) >= begin else 0.0
    scenario = m.group(3)
    row = {"dir": d.name, "scenario": scenario, "start": start.isoformat(timespec="seconds"),
           "wall_min": wall, "pytest": {}, "slowest": []}
    if scenario in ("full", "handback"):
        text = read(d / "full.log")
        row["pytest"] = summary_of(text)
        row["slowest"] = slowest_of(text)
    elif scenario == "affected":
        row["pytest"] = summary_of(read(d / "affected.log"))
    elif scenario == "failure-modes":
        text = read(d / "failure-modes.log")
        fails = FAIL_RE.findall(text)
        row["failure_modes_fail"] = int(fails[-1]) if fails else None
    return row


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", dest="out")
    args = ap.parse_args()
    rows = [r for r in (run_row(d) for d in VERIFY.iterdir() if d.is_dir()) if r]
    rows.sort(key=lambda r: r["start"])

    by_scenario = Counter(r["scenario"] for r in rows)
    minutes = defaultdict(float)
    for r in rows:
        minutes[r["scenario"]] += r["wall_min"]
    handbacks = [r for r in rows if r["scenario"] == "handback"]
    fulls = [r for r in rows if r["scenario"] == "full"]
    affected = [r for r in rows if r["scenario"] == "affected"]
    per_day = defaultdict(lambda: {"handback": 0, "handback_min": 0.0, "affected": 0, "full": 0})
    for r in rows:
        day = r["start"][:10].replace("-", "")
        bucket = per_day[day]
        if r["scenario"] in bucket:
            bucket[r["scenario"]] += 1
        if r["scenario"] == "handback":
            bucket["handback_min"] += r["wall_min"]

    report = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "source": "output/verify 的既有日志；耗时含机器负载，不是受控基准",
        "scenario_counts": dict(by_scenario),
        "scenario_minutes": {k: round(v, 0) for k, v in minutes.items()},
        "last_affected": affected[-1]["start"] if affected else None,
        "recent_handbacks": [{k: r[k] for k in ("dir", "start", "wall_min")} | {"full": r["pytest"]}
                             for r in handbacks[-12:]],
        "full_history": [{k: r[k] for k in ("dir", "start")} | {"full": r["pytest"]} for r in fulls[-10:]],
        "days": {day: {**v, "handback_min": round(v["handback_min"], 0)}
                 for day, v in sorted(per_day.items())[-10:]},
        "slowest_in_latest_full": handbacks[-1]["slowest"] if handbacks else [],
    }
    if args.out:
        Path(args.out).write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")

    print(f"场景分布：{dict(by_scenario)}")
    print(f"最近一次 affected：{report['last_affected']}")
    print("\n最近 handback：")
    for r in report["recent_handbacks"]:
        f = r["full"]
        print(f"  {r['dir']}  墙钟 {r['wall_min']:>5} 分钟  full {f.get('duration_s', '?')}s / {f.get('passed', '?')} 例")
    print("\n最近 10 天按天：")
    for day, v in report["days"].items():
        print(f"  {day}  handback {v['handback']} 次/{v['handback_min']} 分钟  affected {v['affected']} 次  full {v['full']} 次")
    print("\n最新 full 的最慢 10 条：")
    for r in report["slowest_in_latest_full"]:
        print(f"  {r['seconds']:>7.2f}s {r['phase']:<8} {r['test']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())