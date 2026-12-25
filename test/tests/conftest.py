"""测试进程的三件公共设施：node 的转译缓存，进程内执行 node 产品命令的宿主，与跑完之后按类报用时的检测器。

转译缓存：测试起的每个 node 进程都带上 ts-node 转译缓存（见 ts_transpile_cache.cjs），Framework 原生模块不再每个进程重新转译。
缓存按内容取键，放系统临时目录，跨轮复用；删掉它只会让下一轮重新转译。

进程内宿主：测试起的 `node 产品脚本` 与 `node --input-type=module -e` 由本进程的一个 node 宿主在进程内执行
（`node_host_bridge.py`、`node_host.mjs`），Framework 每个测试进程只加载一次；宿主随测试进程起停。类上写 `REAL_CLI = True`
的用例照常起真实进程（进程边界本身的见证），`STORY_TEST_NODE_HOST=0` 时全部走真实进程。

用时检测：每条用例记下用时与它起的子进程数，跑完按节点 call、类合计与墙钟分栏报出；超过类预算的类在末尾点名。
它只报告不判失败——用时随机器负载浮动，判失败会误伤；点名的类按 README「用时预算」处置。
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import time
from collections import Counter, defaultdict
from pathlib import Path

import pytest

_PRELOAD = Path(__file__).with_name("ts_transpile_cache.cjs").resolve()
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
os.environ.setdefault("STORY_TEST_TS_CACHE", str(Path(tempfile.gettempdir()) / "story-ts-transpile-cache-v2"))
os.environ["NODE_OPTIONS"] = " ".join(filter(None, [os.environ.get("NODE_OPTIONS", ""), f'--require "{_PRELOAD.as_posix()}"']))

def _sanitize_inherited_git_config_env() -> None:
    """S39：Windows 上 CPython `mock.patch.dict(os.environ)` 退出时会把空串 `GIT_CONFIG_VALUE_<i>=""` 删除，
    导致成组继承的 `GIT_CONFIG_COUNT` 悬空并让后续 `git init` 退出 128。测试隔离进程成组剥离继承的 `GIT_CONFIG_*`。"""
    if "GIT_CONFIG_COUNT" not in os.environ:
        return
    for key in [k for k in list(os.environ) if k == "GIT_CONFIG_COUNT" or k == "GIT_CONFIG_PARAMETERS"
                or k.startswith("GIT_CONFIG_KEY_") or k.startswith("GIT_CONFIG_VALUE_")]:
        os.environ.pop(key, None)


_sanitize_inherited_git_config_env()

#: 整轮全量的目标用时（秒）
SUITE_BUDGET = 120

_spawns = 0
_real_init = subprocess.Popen.__init__


def _counting_init(self, *args, **kwargs):
    global _spawns
    _spawns += 1
    _real_init(self, *args, **kwargs)


subprocess.Popen.__init__ = _counting_init
_classes: dict[str, list[float]] = defaultdict(lambda: [0.0, 0, 0, 0])
_started = time.time()

import node_host_bridge  # noqa: E402  —— NODE_OPTIONS 定好之后再起宿主：宿主与真实进程带同一份预载

_jobs_at_start = 0
_GUARDED_ENV_VARS = ("STORY_RUN_CONTROL_ROOT", "STORY_RUN_BUNDLE_ROOT", "STORY_RUN_BUNDLE_ALLOWED_ROOT")
_saved_env: dict[str, str | None] = {}
_calls: dict[str, float] = defaultdict(float)
_test_start_ts = 0.0
_node_outcomes: dict[str, str] = {}
_workers: dict[str, dict] = {}
_hosts: Counter = Counter()
_deselected_nodes: list[str] = []


@pytest.hookimpl(trylast=True)
def pytest_collection_modifyitems(items):
    order = os.environ.get("STORY_TEST_SCOPE_ORDER")
    if order:
        scopes = json.loads(order)
        ranks = {scope: index for index, scope in enumerate(scopes)}
        # 沿用 xdist loadscope 的组键及默认组大小顺序，优先派发实际收集到的慢组。
        sizes = Counter(item.nodeid.rsplit("::", 1)[0] for item in items)

        def priority(item):
            scope = item.nodeid.rsplit("::", 1)[0]
            if scope in ranks:
                return 0, ranks[scope]
            return 1, -sizes[scope]

        items.sort(key=priority)


@pytest.hookimpl(tryfirst=True)
def pytest_runtest_setup(item):
    global _spawns, _jobs_at_start, _saved_env, _test_start_ts
    _spawns = 0
    _test_start_ts = time.time()
    _jobs_at_start = node_host_bridge.jobs
    getattr(sys.modules.get("ext_workspace"), "HOST_KINDS", set()).clear()
    node_host_bridge.real_cli = bool(getattr(item.cls, "REAL_CLI", False) or getattr(item.module, "REAL_CLI", False))
    _saved_env = {k: os.environ.get(k) for k in _GUARDED_ENV_VARS}


@pytest.hookimpl(trylast=True)
def pytest_runtest_teardown(item):
    for k, prev in _saved_env.items():
        if prev is None:
            os.environ.pop(k, None)
        else:
            os.environ[k] = prev


def pytest_runtest_makereport(item, call):
    if call.when == "teardown":
        item.user_properties.append(("spawns", _spawns))
        item.user_properties.append(("host_jobs", node_host_bridge.jobs - _jobs_at_start))
        item.user_properties.append(("worker_id", os.environ.get("PYTEST_XDIST_WORKER", "master")))
        item.user_properties.append(("start_ts", round(_test_start_ts, 3)))
        item.user_properties.append(("end_ts", round(time.time(), 3)))
        kinds = getattr(sys.modules.get("ext_workspace"), "HOST_KINDS", ())
        if kinds:
            item.user_properties.append(("host", "fixture"))


def pytest_deselected(items):
    for item in items:
        if item.nodeid not in _deselected_nodes:
            _deselected_nodes.append(item.nodeid)


def pytest_runtest_logreport(report):
    if report.when not in ("setup", "call", "teardown"):
        return
    scope = "::".join(report.nodeid.split("::")[:2])
    row = _classes[scope]
    row[0] += report.duration
    if report.when == "setup" and report.outcome in ("failed", "skipped"):
        _node_outcomes[report.nodeid] = "error" if report.outcome == "failed" else "skipped"
    elif report.when == "call":
        _calls[report.nodeid] += report.duration
        _node_outcomes[report.nodeid] = report.outcome
    elif report.when == "teardown":
        if report.outcome == "failed" and _node_outcomes.get(report.nodeid) in (None, "passed"):
            _node_outcomes[report.nodeid] = "error"
        props = dict(report.user_properties)
        row[1] += 1
        row[2] += props.get("spawns", 0)
        row[3] += props.get("host_jobs", 0)
        if props.get("host"):
            _hosts[props["host"]] += 1
        wid = props.get("worker_id")
        if wid:
            wrec = _workers.setdefault(str(wid), {"tests": 0, "start_ts": None, "end_ts": None, "nodes": []})
            wrec["tests"] += 1
            st, en = props.get("start_ts"), props.get("end_ts")
            if isinstance(st, (int, float)):
                wrec["start_ts"] = st if wrec["start_ts"] is None else min(wrec["start_ts"], st)
            if isinstance(en, (int, float)):
                wrec["end_ts"] = en if wrec["end_ts"] is None else max(wrec["end_ts"], en)
            wrec["nodes"].append(report.nodeid)


def pytest_terminal_summary(terminalreporter):
    if hasattr(terminalreporter.config, "workerinput"):
        return
    if not _classes and not _deselected_nodes:
        return
    wall = time.time() - _started
    dump = os.environ.get("STORY_TEST_TIMING_JSON")
    if dump:      # 给计时拆分用：墙钟、全部类的合计用时、每条用例的 call 用时、实际 worker 区间与未通过/未执行节点
        collected = getattr(terminalreporter, "_numcollected", None)
        if not isinstance(collected, int) or collected <= 0:
            collected = sum(n for _, (_, n, _, _) in _classes.items())
        classes = sorted(_classes.items(), key=lambda kv: -kv[1][0])
        calls = sorted(_calls.items(), key=lambda kv: -kv[1])
        failed_nodes = sorted(k for k, v in _node_outcomes.items() if v in ("failed", "error"))
        skipped_nodes = sorted(k for k, v in _node_outcomes.items() if v == "skipped")
        deselected = list(_deselected_nodes)
        if not deselected:
            deselected = [getattr(item, "nodeid", str(item)) for item in (terminalreporter.stats.get("deselected") or [])]
        Path(dump).write_text(json.dumps({
            "wall": round(wall, 1),
            "collected": collected,
            "classes": [
                {"class": k, "seconds": round(s, 1), "tests": n, "spawns": p, "host_jobs": h}
                for k, (s, n, p, h) in classes
            ],
            "nodes": [{"node": k, "call": round(v, 2), "outcome": _node_outcomes.get(k, "unknown")} for k, v in calls],
            "workers": {k: _workers[k] for k in sorted(_workers)},
            "failed_nodes": failed_nodes,
            "skipped_nodes": skipped_nodes,
            "deselected_nodes": deselected,
            "hosts": dict(_hosts),
        }, ensure_ascii=False, indent=1), encoding="utf-8")
        terminalreporter.section("用时分栏（墙钟 / 类合计 / 节点 call）")
        terminalreporter.write_line(f"墙钟 {wall:.0f}s　类合计 {sum(s for _, (s, _, _, _) in classes):.0f}s"
                                    f"　节点 call 合计 {sum(_calls.values()):.0f}s")
        for k, (s, n, p, _h) in classes[:5]:
            terminalreporter.write_line(f"类合计 {s:6.0f}s  {n:3d} 条  子进程 {p:4d}  {k}")
        for k, v in calls[:5]:
            terminalreporter.write_line(f"节点 call {v:6.1f}s  {k}")
    from verify import CLASS_BUDGET

    slow = sorted(((s, n, p, k) for k, (s, n, p, _h) in _classes.items() if s > CLASS_BUDGET), reverse=True)
    full = len(_classes) > 100
    if not slow and (wall <= SUITE_BUDGET or not full):
        return
    terminalreporter.section("用时预算（test/tests/README.md「用时预算」）")
    if full and wall > SUITE_BUDGET:
        terminalreporter.write_line(f"整轮 {wall:.0f} 秒，超过目标 {SUITE_BUDGET} 秒")
    for s, n, p, k in slow[:12]:
        terminalreporter.write_line(f"{s:6.0f}s  {n:3d} 条  子进程 {p:4d}  {k}")
