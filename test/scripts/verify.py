#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""离线验证的固定入口：按场景跑，参数写在这里，调用方只选场景。

用法（仓根执行）::

    python test/scripts/verify.py affected <测试目标…> [-k <关键词>] [--workers N] [--lane L]
                                                                       # 改一处：按文件或精确 :: 节点跑定向（默认上限 8 worker，可指定附加通道）
    python test/scripts/verify.py affected --changed [--base <ref>] [--workers N]
                                                                       # 改一处：从变更自动选例（工作树或 <ref>..HEAD）
    python test/scripts/verify.py full [--workers N]                    # 全量 test/tests（默认 8 worker）
    python test/scripts/verify.py failure-modes                         # 现建装好开发源的模板，跑失效形态
    python test/scripts/verify.py handback                              # 交回前：全量、失效形态、其余离线检查三条通道同时跑
    python test/scripts/verify.py cases                                 # 多 Case 计划（全部 Case，并行数取 Case 数）
    python test/scripts/verify.py assembly                              # 装配专项：第二次从空目录重建同一组合（触发条件见 TEST §5）
    python test/scripts/verify.py report <运行目录A> <运行目录B> [--json]  # 对比两次运行的 summary.json

每一步的完整输出写到 ``output/verify/<时刻>-<场景>/<步骤>.log``，同时落一份机器可读 ``summary.json``；
控制台按完成先后打印每步的结论行与耗时，最后按固定顺序汇总一次；有一步失败，退出码非 0。
场景与层次的用法见 test/TEST.md §5。

同时跑的前提是各步不写同一处：pytest 与失效形态各用自己的临时目录；跨进程共享的重夹具
（``test/tests/shared_state.py``）有锁，先在临时位置造好再改名。

handback 与 full 由这里（父进程）在计时开始之后准备一次只读的共享前态，交给各通道读，结束时由父进程清掉：

- 正式装配的模板（handback、full、failure-modes）：失效形态与全量里核装配身份的那一组读同一份；
  经 ``STORY_TEST_ASSEMBLY_ROOT`` / ``STORY_TEST_ASSEMBLY_BOUNDARY`` 交给 pytest，旁边的 ``assembly-demo.json`` 记装配前后 demo 的状态。
  第二次从空目录重建（装配专项）从不读它；
- 按原合同正式安装的包（handback、full）：经 ``STORY_TEST_INSTALLED_PACKAGE`` 交给 worker 只读，要改包的用例先复制。
"""
from __future__ import annotations

import argparse
import ast
import ctypes
import hashlib
import json
import os
import re
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from ctypes import wintypes
from datetime import datetime
from functools import lru_cache
from importlib.metadata import PackageNotFoundError, version
from itertools import tee
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
TESTS = REPO / "test" / "tests"
AFFECTED_MAP = REPO / "test" / "config" / "affected-map.yaml"
FRAMEWORK_PIN = REPO / "test" / "config" / "framework-under-test.json"
#: pytest 的并行参数：loadscope 让同一个类的用例落在同一个 worker，类级夹具只建一次。
#: 2026-12-12 试过 worksteal：一次完整组合 484 秒、类合计 1895 秒；同覆盖的 loadscope 一次 425 秒、类合计 1491 秒。
#: 两次不在同一机器负载下（重型节点自身相差 50–130 秒），没有观察到收益，按方案保留原调度；要定论需在空载机器上交替跑。
PARALLEL = ["-n", "auto", "--dist", "loadscope"]
#: 各通道的固定并发上限：全量 worker 数（full 与 handback 同一个）、失效形态进程数（handback 与 full 已错峰串行，可满核并发）、cli 离线测试 worker 数。
#: 全量 8 个 worker：测试进程内的 node 宿主下 8 worker 比 4 worker 快一倍、内存仍宽裕（2.0.2 F 批实测，用户 2026-11-04 同意固定为 8）
FULL_WORKERS, FAILURE_JOBS, CLI_WORKERS = 8, 8, 1
#: 用时复核依据，pytest 计时检测器与这里的排程提示共用。
CLASS_BUDGET = 45
#: 第二次从空目录重建：装配专项，只在被测 Framework 登记、本地补丁或模板装配代码变了时跑；full 不选它
SECOND_REBUILD = "test/tests/test_verifier_chain_in_workspace.py::ASecondEmptyDirectoryRebuildsTheSameCombination"
#: 两项专项装配：真实工作单元与外部来源，替代已退出的全阶段链。日常 full 不选它们；完整 handback 与升级到 full 的组合照常选。
HEAVY_CHAINS = (
    "test/tests/test_s05_cu_short_request_and_phases.py::WorkUnitInputs",
    "test/tests/test_s02_materials_and_blueprint.py::S03AcquireAndFetchSourceTests::test_s03_auto_topup_external_fetch_source_and_maison_31_validation",
)

_SLOW_RE = re.compile(r"^([\d.]+)s\s+(setup|call|teardown)\s+(\S+)$")
_ESCALATE_RANK = {None: 0, "full": 1, "handback": 2}


def pytest_step(name: str, targets: list[str], extra: list[str] | None = None,
                workers: int | None = None) -> tuple[str, list[str]]:
    parallel = PARALLEL if workers is None else (["-n", str(workers), "--dist", "loadscope"] if workers > 1 else ["-p", "no:xdist"])
    return name, [sys.executable, "-m", "pytest", "-q", "-rs", *targets, *parallel, *(extra or [])]


MANUAL_LANE_CHOICES = ("failure-modes", "assembly", "cli-tests", "cases", "compileall", "validate-clis", "node-check")


def _resolve_affected_target(raw: str) -> tuple[str, str]:
    """解析定向测试目标：仅对首个 `::` 左侧做路径解析，保留类、方法与参数化后缀；返回 (传给 pytest 的目标, 归一去重键)。"""
    file_part, sep, suffix = str(raw).partition("::")
    path = Path(file_part)
    if not path.exists() and (TESTS / file_part).exists():
        path = TESTS / file_part
    if not path.exists():
        raise SystemExit(f"[verify] 找不到测试 {raw}（仓根相对路径或 test/tests 下的文件名）")
    resolved = f"{path}{sep}{suffix}" if sep else str(path)
    return resolved, _normalize_target_token(resolved)


def _resolved_affected_targets(targets: list[str]) -> dict[str, str]:
    resolved = {}
    for raw in targets:
        path, key = _resolve_affected_target(raw)
        resolved.setdefault(key, path)
    return resolved


def _resolve_affected_workers(resolved_targets: list[str], workers: int | None = None) -> int:
    """确定定向跑法的 worker 数：显式传值优先；精确 :: 选例按已知独立文件/类数收窄，其余沿项目离线并发上限。"""
    if workers is not None:
        if workers <= 0:
            raise SystemExit("[verify] --workers 必须为正整数")
        return workers
    if resolved_targets and all("::" in t for t in resolved_targets):
        known_groups = {"::".join(_normalize_target_token(t).split("::")[:2]) for t in resolved_targets}
        return min(FULL_WORKERS, max(1, len(known_groups)))
    return FULL_WORKERS


def affected_steps(targets: list[str], keyword: str | None,
                   workers: int | None = None) -> list[tuple[str, list[str]]]:
    """支持仓根相对路径、test/tests 下文件名及精确 `文件::类::方法[参数]` 节点；自动去重并按已知独立组收窄或复用离线并发上限。"""
    resolved = list(_resolved_affected_targets(targets).values())
    extra = ["--durations", "10"]
    if keyword:
        extra.extend(["-k", keyword])
    eff_workers = _resolve_affected_workers(resolved, workers)
    return [pytest_step("affected", resolved, extra, workers=eff_workers)]


def _registered(node: str) -> str:
    """登记的节点必须真实存在：改名没同步时停下，不让排除或专项装配静默落空。"""
    file, *names = node.split("::")
    source = TESTS.parents[1] / file
    body = ast.parse(source.read_text(encoding="utf-8")).body if source.is_file() else []
    for name in names:
        found = next((n for n in body if getattr(n, "name", None) == name), None)
        if found is None:
            raise SystemExit(f"[verify] 登记的测试节点不存在：{node}（找不到 {name}）")
        body = found.body
    return node


def full_steps(workers: int | None = None, *, complete: bool = False) -> list[tuple[str, list[str]]]:
    """完整组合（handback、升级到 full）取除独立装配外的全部主套件；日常 full 再排除两条重型链。"""
    extra = ["--durations", "10"]
    heavy = [_registered(node) for node in HEAVY_CHAINS]
    for node in (_registered(SECOND_REBUILD), *(() if complete else heavy)):
        extra += ["--deselect", node]
    return [pytest_step("full", [str(TESTS)], extra, workers)]


def assembly_steps() -> list[tuple[str, list[str]]]:
    return [pytest_step("assembly", [_registered(SECOND_REBUILD)], ["--durations", "10"])]


def failure_mode_steps(template: str, jobs: int | None = None) -> list[tuple[str, list[str]]]:
    return [("failure-modes", [sys.executable, str(HERE / "check_failure_modes.py"), "--project-root", template,
                               *(["--jobs", str(jobs)] if jobs else [])])]


def static_lane_steps(name: str) -> list[tuple[str, list[str]]]:
    """返回具名静态/CLI 离线通道步列表（供 other_offline_steps 与 verify.py affected --lane 共用单一真源）。"""
    if name == "cli-tests":
        return [pytest_step("cli-tests", [str(REPO / "test" / "tools" / "cli")], workers=CLI_WORKERS)]
    if name == "compileall":
        return [("compileall", [sys.executable, "-m", "compileall", "-q", "-j", "1", "tools/cli", "test/scripts"])]
    if name == "validate-clis":
        return [("validate-clis", [sys.executable, "-m", "tools.cli.scripts.validate_clis"])]
    if name == "node-check":
        mjs = sorted(str(p) for p in (REPO / "extensions").rglob("*.mjs") if "node_modules" not in p.parts)
        return [("node-check", ["node-check", *mjs])]
    raise ValueError(f"未知静态通道: {name}")


def other_offline_steps() -> list[tuple[str, list[str]]]:
    return [
        *static_lane_steps("cli-tests"),
        *static_lane_steps("compileall"),
        *static_lane_steps("validate-clis"),
        # 每个 .mjs 各跑一次 `node --check`，由 run() 逐个执行
        *static_lane_steps("node-check"),
    ]


def case_steps() -> list[tuple[str, list[str]]]:
    count = sum(1 for p in (REPO / "test" / "cases").iterdir() if (p / "case.yaml").is_file())
    return [("cases", [sys.executable, str(HERE / "run_multi_case.py"), "plan", "--all", "--jobs", str(count)])]


# ---------------------------------------------------------------------------
# 自动影响面：变更收集与规则归属


def _normalize_rel(raw: str) -> str:
    return raw.strip().replace("\\", "/").lstrip("./")


def _parse_name_status_detail(text: str) -> tuple[list[str], dict[str, str]]:
    """解析 `git diff --name-status -M` 输出；返回 (路径列表, 改名映射 old->new)，改名/复制保留新旧路径，删除保留旧路径。"""
    out: list[str] = []
    renames: dict[str, str] = {}
    for line in text.splitlines():
        if not line.strip():
            continue
        parts = line.split("\t")
        if len(parts) < 2:
            continue
        status = parts[0].strip()
        if status.startswith(("R", "C")) and len(parts) >= 3:
            old_p, new_p = _normalize_rel(parts[1]), _normalize_rel(parts[2])
            out.append(old_p)
            out.append(new_p)
            if status.startswith("R"):
                renames[old_p] = new_p
        else:
            out.append(_normalize_rel(parts[1]))
    return out, renames


def _parse_name_status(text: str) -> list[str]:
    return _parse_name_status_detail(text)[0]


def _git_out(args: list[str], cwd: Path | None = None) -> str:
    proc = subprocess.run(["git", "-c", "core.quotepath=false", *args], cwd=cwd or REPO,
                          capture_output=True, text=True, encoding="utf-8", errors="replace")
    if proc.returncode != 0:
        raise SystemExit(f"[verify] git {' '.join(args)} 失败：{proc.stderr.strip() or proc.stdout.strip()}")
    return proc.stdout


def collect_changed_detail(base_ref: str | None = None, cwd: Path | None = None) -> tuple[list[str], dict[str, str]]:
    """收集变更文件与改名映射（仓根相对 POSIX 路径，去重保序）：
    - 未给 base_ref：合并 staged、unstaged、未跟踪文件；改名与删除均保留旧路径。
    - 给定 base_ref：取 <base_ref> 到 HEAD 的差异；改名与删除均保留旧路径。
    """
    paths: list[str] = []
    renames: dict[str, str] = {}
    if base_ref:
        p, r = _parse_name_status_detail(_git_out(["diff", "--name-status", "-M", base_ref, "HEAD"], cwd=cwd))
        paths.extend(p)
        renames.update(r)
    else:
        for args in (["diff", "--cached", "--name-status", "-M"], ["diff", "--name-status", "-M"]):
            p, r = _parse_name_status_detail(_git_out(args, cwd=cwd))
            paths.extend(p)
            renames.update(r)
        untracked = _git_out(["ls-files", "--others", "--exclude-standard"], cwd=cwd)
        paths.extend(_normalize_rel(line) for line in untracked.splitlines() if line.strip())
    seen: set[str] = set()
    ordered: list[str] = []
    for p in paths:
        if p and p not in seen:
            seen.add(p)
            ordered.append(p)
    return ordered, renames


def collect_changed_paths(base_ref: str | None = None, cwd: Path | None = None) -> list[str]:
    return collect_changed_detail(base_ref, cwd=cwd)[0]


def load_affected_map(path: Path | None = None) -> dict:
    map_path = path or AFFECTED_MAP
    data = yaml.safe_load(map_path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not isinstance(data.get("rules"), list):
        raise SystemExit(f"[verify] 影响面映射无效：{map_path}")
    return data


def _path_matches(rel: str, pattern: str) -> bool:
    pat = _normalize_rel(pattern)
    if pat.endswith("/"):
        return rel.startswith(pat)
    return rel == pat


def plan_affected_changes(changed_paths: list[str], map_path: Path | None = None,
                          tests_dir: Path | None = None,
                          renames: dict[str, str] | None = None) -> dict:
    """按影响面映射计算自动选例方案，不执行任何命令。

    删除或改名触及测试时，仅在存在可运行接替者（改名后的现存测试或显式规则命中有效目标）时走定向组合；
    有命中但无有效可执行目标、或规则引用了不存在的测试文件时，记录 invalid_paths 并升级至完整 handback。
    """
    cfg = load_affected_map(map_path)
    tdir = tests_dir or TESTS
    rename_map = {_normalize_rel(k): _normalize_rel(v) for k, v in (renames or {}).items()}
    docs_exempt_cfg = cfg.get("docs_exempt") or []
    rules = cfg.get("rules") or []

    matched_rules: list[dict] = []
    docs_exempt_paths: list[dict] = []
    unknown_paths: list[str] = []
    invalid_paths: list[dict] = []
    selected_tests: list[str] = []
    extra_lanes: list[str] = []
    escalated_to: str | None = None
    escalation_reasons: list[str] = []

    def add_test(name: str) -> None:
        norm = _normalize_rel(name)
        if not norm.startswith("test/tests/"):
            norm = f"test/tests/{norm}"
        if norm not in selected_tests:
            selected_tests.append(norm)

    def add_lane(lane: str) -> None:
        if lane not in extra_lanes:
            extra_lanes.append(lane)

    def bump_escalate(level: str | None, reason: str) -> None:
        nonlocal escalated_to
        if level and _ESCALATE_RANK.get(level, 0) > _ESCALATE_RANK.get(escalated_to, 0):
            escalated_to = level
        if reason and reason not in escalation_reasons:
            escalation_reasons.append(reason)

    for raw in changed_paths:
        rel = _normalize_rel(raw)
        hit = False
        effective_for_path = False

        # 1. test/tests/test_*.py 自改至少选自身；删除或改名时仅在存在可运行接替者时走定向
        is_self_test = rel.startswith("test/tests/test_") and rel.endswith(".py")
        self_deleted_without_successor = False
        if is_self_test:
            hit = True
            if (tdir / Path(rel).name).exists():
                add_test(rel)
                effective_for_path = True
                matched_rules.append({"path": rel, "rule": "self-test", "targets": [rel], "lanes": []})
            else:
                succ = rename_map.get(rel)
                if succ and succ.startswith("test/tests/test_") and succ.endswith(".py") and (tdir / Path(succ).name).exists():
                    add_test(succ)
                    effective_for_path = True
                    matched_rules.append({"path": rel, "rule": "self-test-renamed", "targets": [succ], "lanes": []})
                else:
                    self_deleted_without_successor = True

        # 2. 命中显式规则（可多条取并集）
        for rule in rules:
            if any(_path_matches(rel, p) for p in rule.get("paths") or []):
                hit = True
                r_tests: list[str] = []
                r_missing: list[str] = []
                for t in rule.get("tests") or []:
                    norm = _normalize_rel(t)
                    if not norm.startswith("test/tests/"):
                        norm = f"test/tests/{norm}"
                    if (tdir / Path(norm).name).exists():
                        add_test(norm)
                        r_tests.append(norm)
                    else:
                        r_missing.append(norm)
                r_lanes = list(rule.get("extra_lanes") or [])
                for lane in r_lanes:
                    add_lane(lane)
                esc = rule.get("escalate")
                if esc:
                    bump_escalate(esc, f"{rel} 命中公共/升级规则 {rule['id']}（{rule.get('description', '')}）→ {esc}")
                if r_missing:
                    invalid_paths.append({"path": rel, "rule": rule["id"], "reason": "missing_rule_target", "missing_targets": r_missing})
                    bump_escalate("handback", f"规则 {rule['id']}（{rel}）引用的测试不存在：{', '.join(r_missing)} → 升级至完整 handback")
                if r_tests or r_lanes or esc:
                    effective_for_path = True
                elif not r_missing:
                    invalid_paths.append({"path": rel, "rule": rule["id"], "reason": "matched_without_valid_targets"})
                    bump_escalate("handback", f"{rel} 命中规则 {rule['id']} 但无任何有效可执行目标 → 升级至完整 handback")
                matched_rules.append({"path": rel, "rule": rule["id"], "targets": r_tests, "lanes": r_lanes})

        if self_deleted_without_successor and not effective_for_path:
            invalid_paths.append({"path": rel, "rule": "self-test-deleted", "reason": "deleted_test_without_successor"})
            bump_escalate("handback", f"测试文件 {rel} 已删除且无有效可运行接替者 → 升级至完整 handback")

        if hit:
            continue

        # 3. 纯维护文档免选
        exempt = next((d for d in docs_exempt_cfg if _path_matches(rel, d["prefix"])), None)
        if exempt:
            docs_exempt_paths.append({"path": rel, "prefix": exempt["prefix"], "reason": exempt["reason"]})
            continue

        # 4. 表外未知路径 → 扩大到完整 handback 并点名
        unknown_paths.append(rel)

    if unknown_paths:
        bump_escalate("handback", f"表外未知路径（{len(unknown_paths)} 个）：{', '.join(unknown_paths)} → 升级至完整 handback")

    docs_only = bool(changed_paths) and not matched_rules and not unknown_paths and not invalid_paths and bool(docs_exempt_paths)
    no_changes = not changed_paths
    return {
        "changed_paths": [_normalize_rel(p) for p in changed_paths],
        "matched_rules": matched_rules,
        "docs_exempt_paths": docs_exempt_paths,
        "unknown_paths": unknown_paths,
        "invalid_paths": invalid_paths,
        "selected_files": selected_tests,
        "extra_lanes": extra_lanes,
        "escalated_to": escalated_to,
        "escalation_reasons": escalation_reasons,
        "docs_only": docs_only,
        "no_changes": no_changes,
    }


def _step_result_measurable(step: dict | None) -> bool:
    """这一步是否跑完并留下可用计数。
    收集数须为正整数；通过/失败/跳过/错误四类里出现的须是整数，未出现的类别按零参加求和
    （pytest 的正常回执省略零项，不带 skipped / errors 键）；四类之和等于收集数；退出码 0 或 1。
    不计 subtests。缺收集数、四类计数全缺、计数类型不对、不守恒或中断退出都不算跑完。"""
    if not step:
        return False
    counts = step.get("counts") or {}
    collected = counts.get("collected")
    if not isinstance(collected, int) or collected <= 0:
        return False
    present = [counts[k] for k in ("passed", "failed", "skipped", "errors") if k in counts]
    if not present or any(not isinstance(v, int) for v in present):
        return False
    return sum(present) == collected and step.get("exit_code") in (0, 1)


def _latest_full_denominator(exclude_run: Path | None = None) -> tuple[int | None, str]:
    """从最近的完整 full/handback summary.json 读取可比全量用例分母；没有时返回 (None, 'unknown')。
    只认跑完且计数可用的完整组合：收集中断、计数不可用的结果不当分母。"""
    verify_root = REPO / "output" / "verify"
    if not verify_root.is_dir():
        return None, "unknown"
    candidates = sorted((p for p in verify_root.iterdir() if p.is_dir() and p != exclude_run),
                        key=lambda p: p.name, reverse=True)
    for run_dir in candidates:
        sf = run_dir / "summary.json"
        if not sf.is_file():
            continue
        try:
            data = json.loads(sf.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        for step in data.get("steps") or []:
            if step.get("name") == "full" and step.get("status") in ("passed", "failed"):
                sig = _pytest_argv_signature(step.get("argv"))
                if sig is None or sig["deselect"] != [_normalize_target_token(SECOND_REBUILD)]:
                    continue  # 日常 full 少两条重型链，不能当完整分母
                if not _step_result_measurable(step):
                    continue
                return int(step["counts"]["collected"]), f"output/verify/{run_dir.name}/summary.json"
    return None, "unknown"


# ---------------------------------------------------------------------------
# 共享前态


class Shared:
    """父进程这一轮准备的只读前态：路径交给子进程（环境变量），结束时由父进程清掉。"""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.env: dict[str, str] = {}
        self.template: str | None = None
        self.cleanup: list[Path] = []

    def assembly(self, log_dir: Path) -> str:
        """正式装配的模板：与 Case 起跑同一个装配函数，这一轮只装一次；装配前后 demo 的状态记在边界记录旁边。"""
        with self._lock:
            if self.template is None:
                sys.path.insert(0, str(HERE))
                import run_multi_case  # noqa: PLC0415

                before = demo_state()
                template, workspace = run_multi_case.create_workspace_template(
                    log_dir, f"verify-{log_dir.name}", offline_dev_source=True)
                (log_dir / "assembly-demo.json").write_text(json.dumps({"before": before, "after": demo_state()},
                                                                       ensure_ascii=False), encoding="utf-8")
                self.cleanup.append(workspace)
                self.template = str(template)
                self.env.update(STORY_TEST_ASSEMBLY_ROOT=self.template,
                                STORY_TEST_ASSEMBLY_BOUNDARY=str(log_dir / "workspace-boundary.json"))
            return self.template

    def installed_package(self) -> None:
        """按原合同（demo 的配置）正式安装开发源组出的完整包，worker 只读它。"""
        import tempfile  # noqa: PLC0415
        sys.path.insert(0, str(HERE))
        import publish_to_demo  # noqa: PLC0415
        from design_fixture import installed_package_matches_framework, link_framework  # noqa: PLC0415

        root = Path(tempfile.mkdtemp(prefix="story-installed-")) / "package"
        self.cleanup.append(root.parent)
        link_framework(root)
        packed = publish_to_demo.pack_release(REPO / "extensions", root.parent / "packed", REPO / "test/fixtures/demo-extension")
        result = publish_to_demo.install_extension(Path(packed["package"]), root)
        manifest_errors = ((result.install_receipt or {}).get("inspection") or {}).get("manifestErrors") or []
        if result.status != "installed" or manifest_errors:
            raise RuntimeError(f"开发源装不进共享安装包：{result.status} {result.problems or manifest_errors or result.failed}")
        if not installed_package_matches_framework(root):
            raise RuntimeError(f"共享安装包与当前被测 Framework 不同源：{root}")
        self.env["STORY_TEST_INSTALLED_PACKAGE"] = str(root)

    def clear(self) -> None:
        import shutil  # noqa: PLC0415
        for path in self.cleanup:
            framework = path / "package" / "framework"
            if framework.is_junction() or framework.is_symlink():
                framework.unlink()          # 指向被测 Framework 的链接先拆掉，别顺着它删
            shutil.rmtree(path, ignore_errors=True)
        self.cleanup.clear()
        self.template = None
        self.env.clear()


def demo_state() -> list[str]:
    """demo 的提交与工作区状态：装配只应写模板。"""
    demo = REPO / "demo"
    head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=demo, capture_output=True, text=True).stdout.strip()
    status = subprocess.run(["git", "status", "--porcelain", "-uall", "--", "."], cwd=demo, capture_output=True,
                            text=True, encoding="utf-8").stdout
    return [head, status]


SHARED = Shared()


# ---------------------------------------------------------------------------
# Windows 进程树峰值内存采样（无第三方依赖；不可用时退回 None -> "unknown"）


class _IO_COUNTERS(ctypes.Structure):
    _fields_ = [(n, ctypes.c_uint64) for n in (
        "ReadOperationCount", "WriteOperationCount", "OtherOperationCount",
        "ReadTransferCount", "WriteTransferCount", "OtherTransferCount",
    )]


class _JOBOBJECT_BASIC_LIMIT_INFORMATION(ctypes.Structure):
    _fields_ = [
        ("PerProcessUserTimeLimit", ctypes.c_int64),
        ("PerJobUserTimeLimit", ctypes.c_int64),
        ("LimitFlags", wintypes.DWORD),
        ("MinimumWorkingSetSize", ctypes.c_size_t),
        ("MaximumWorkingSetSize", ctypes.c_size_t),
        ("ActiveProcessLimit", wintypes.DWORD),
        ("Affinity", ctypes.c_size_t),
        ("PriorityClass", wintypes.DWORD),
        ("SchedulingClass", wintypes.DWORD),
    ]


class _JOBOBJECT_EXTENDED_LIMIT_INFORMATION(ctypes.Structure):
    _fields_ = [
        ("BasicLimitInformation", _JOBOBJECT_BASIC_LIMIT_INFORMATION),
        ("IoInfo", _IO_COUNTERS),
        ("ProcessMemoryLimit", ctypes.c_size_t),
        ("JobMemoryLimit", ctypes.c_size_t),
        ("PeakProcessMemoryUsed", ctypes.c_size_t),
        ("PeakJobMemoryUsed", ctypes.c_size_t),
    ]


def _run_with_peak_memory(argv: list[str], cwd: Path, env: dict[str, str]) -> tuple[int, str, float | None]:
    """运行子进程并尽量采样整个进程树的峰值提交内存（MB）；不支持或失败时返回 None。"""
    if sys.platform != "win32":
        proc = subprocess.run(argv, cwd=cwd, capture_output=True, text=True,
                              encoding="utf-8", errors="replace", env=env)
        return proc.returncode, proc.stdout + proc.stderr, None

    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    job = k32.CreateJobObjectW(None, None)
    if not job:
        proc = subprocess.run(argv, cwd=cwd, capture_output=True, text=True,
                              encoding="utf-8", errors="replace", env=env)
        return proc.returncode, proc.stdout + proc.stderr, None

    peak_mb: float | None = None
    try:
        proc = subprocess.Popen(argv, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                text=True, encoding="utf-8", errors="replace", env=env)
        assigned = bool(k32.AssignProcessToJobObject(wintypes.HANDLE(job), wintypes.HANDLE(int(proc._handle))))
        stdout, stderr = proc.communicate()
        if assigned:
            info = _JOBOBJECT_EXTENDED_LIMIT_INFORMATION()
            ret_len = wintypes.DWORD(0)
            # JobObjectExtendedLimitInformation == 9
            ok = k32.QueryInformationJobObject(
                wintypes.HANDLE(job), 9, ctypes.byref(info), ctypes.sizeof(info), ctypes.byref(ret_len)
            )
            if ok and info.PeakJobMemoryUsed > 0:
                peak_mb = round(info.PeakJobMemoryUsed / (1024 * 1024), 1)
        return proc.returncode, (stdout or "") + (stderr or ""), peak_mb
    finally:
        k32.CloseHandle(wintypes.HANDLE(job))


# ---------------------------------------------------------------------------
# 日志解析、候选身份与 summary.json


def parse_pytest_counts(text: str) -> dict:
    """从 pytest 输出提取 passed / failed / skipped / errors / deselected / subtests / duration_s。"""
    for line in reversed([l.strip() for l in text.splitlines() if l.strip()]):
        if any(k in line for k in (" passed", " failed", " error", " skipped", " deselected", " no tests ran")):
            out: dict[str, int | float] = {}
            for key, pattern in (
                ("passed", r"(\d+) passed"),
                ("failed", r"(\d+) failed"),
                ("skipped", r"(\d+) skipped"),
                ("errors", r"(\d+) errors?"),
                ("deselected", r"(\d+) deselected"),
                ("subtests", r"(\d+) subtests? passed"),
                ("duration_s", r"in ([\d.]+)s"),
            ):
                m = re.search(pattern, line)
                if m:
                    out[key] = float(m.group(1)) if key == "duration_s" else int(m.group(1))
            if out:
                return out
    return {}


def parse_slowest(text: str, limit: int = 10) -> list[dict]:
    rows = []
    for line in text.splitlines():
        m = _SLOW_RE.match(line.strip())
        if m:
            rows.append({"seconds": float(m.group(1)), "phase": m.group(2), "test": m.group(3)})
    return rows[:limit]


def parse_failure_modes_counts(text: str) -> dict:
    out: dict[str, int] = {}
    for line in reversed([l.strip() for l in text.splitlines() if l.strip()]):
        if line.startswith("形态 "):
            for key, pat in (("total", r"形态\s+(\d+)"), ("passed", r"PASS\s+(\d+)"),
                             ("failed", r"FAIL\s+(\d+)"), ("skipped", r"SKIP\s+(\d+)"),
                             ("delegated", r"委派\s+(\d+)")):
                m = re.search(pat, line)
                if m:
                    out[key] = int(m.group(1))
            break
    return out


def candidate_identity() -> dict:
    def safe_git(args: list[str], *, strip: bool = True) -> str | None:
        try:
            proc = subprocess.run(["git", "-c", "core.quotepath=false", *args], cwd=REPO, capture_output=True,
                                  text=True, encoding="utf-8", errors="replace")
        except OSError:
            return None
        if proc.returncode != 0:
            return None
        return proc.stdout.strip() if strip else proc.stdout

    head = safe_git(["rev-parse", "HEAD"])
    branch = safe_git(["rev-parse", "--abbrev-ref", "HEAD"])
    ext_tree = safe_git(["rev-parse", "HEAD:extensions"])
    demo_tree = safe_git(["rev-parse", "HEAD:demo"])
    porcelain = safe_git(["status", "--porcelain"], strip=False) or ""
    dirty_lines = [l.rstrip("\r\n") for l in porcelain.splitlines() if l.strip()]
    docs_exempt_cfg = []
    try:
        docs_exempt_cfg = load_affected_map().get("docs_exempt") or []
    except SystemExit:
        docs_exempt_cfg = []
    dirty_tested_paths: list[str] = []
    for line in dirty_lines:
        raw_p = line[3:].strip()
        if " -> " in raw_p:
            raw_p = raw_p.split(" -> ", 1)[1].strip()
        rel_p = _normalize_rel(raw_p.strip('"'))
        if not any(_path_matches(rel_p, d["prefix"]) for d in docs_exempt_cfg):
            dirty_tested_paths.append(rel_p)
    pin = None
    try:
        pin = json.loads(FRAMEWORK_PIN.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        pin = None
    fw_override = None
    if os.environ.get("STORY_TEST_FRAMEWORK_ROOT") is not None:
        try:
            sys.path.insert(0, str(HERE))
            from design_fixture import offline_framework_override  # noqa: PLC0415
            ov = offline_framework_override()
            if ov is not None:
                fw_override = {
                    "root": str(ov["root"]),
                    "version": ov.get("version"),
                    "source_commit": ov.get("source_commit"),
                    "manifest_sha256": ov.get("manifest_sha256"),
                }
        except RuntimeError:
            fw_override = {"error": "invalid_override", "raw": os.environ.get("STORY_TEST_FRAMEWORK_ROOT")}
    return {
        "head": head,
        "branch": branch,
        "extensions_tree": ext_tree,
        "demo_tree": demo_tree,
        "framework_pin": {
            "release_commit": pin.get("release_commit"),
            "tree_oid": pin.get("tree_oid"),
            "local_patch": pin.get("local_patch"),
        } if isinstance(pin, dict) else None,
        **({"framework_override": fw_override} if fw_override is not None else {}),
        "dirty": bool(dirty_lines),
        "dirty_files_count": len(dirty_lines),
        "dirty_tested": bool(dirty_tested_paths),
        "dirty_tested_paths": sorted(dirty_tested_paths)[:20],
    }


def summary(name: str, text: str) -> str:
    """每步的结论行：失效形态取「形态 N 条」那一行，compileall 与 validate_clis、Case 计划各给一句，其余（pytest 的计数行等）取最后一行非空输出。"""
    lines = [l.strip() for l in text.splitlines() if l.strip()]
    if name == "failure-modes":
        return next((l for l in reversed(lines) if l.startswith("形态 ")), lines[-1] if lines else "")
    if name == "compileall":
        return "无编译错误" if not lines else lines[-1]
    if name == "validate-clis":
        try:
            report = json.loads(text)
        except ValueError:
            return lines[-1] if lines else ""
        return f"ok={report.get('ok')}，CLI：{'、'.join(report.get('clis', []))}"
    if name == "cases":
        try:
            plan = json.loads(text)
        except ValueError:
            return lines[-1] if lines else ""
        return f"{len(plan.get('cases', []))} 个 Case 的计划：" + "、".join(c.get("case", "?") for c in plan.get("cases", []))
    return lines[-1] if lines else ""


_PRINT = threading.Lock()
_STEP_RECORDS: dict[str, dict] = {}
_STEP_RECORDS_LOCK = threading.Lock()


def _workers_configured_from_argv(argv: list[str] | None) -> int | str | None:
    if not argv or not (len(argv) >= 3 and argv[1] == "-m" and argv[2] == "pytest"):
        return None
    i = 3
    while i < len(argv):
        tok = str(argv[i])
        if tok == "-n" and i + 1 < len(argv):
            val = str(argv[i + 1])
            return int(val) if val.isdigit() else val
        if tok == "-p" and i + 1 < len(argv) and str(argv[i + 1]) == "no:xdist":
            return 1
        i += 1
    return None


def _scope_history(log_dir: Path, sig: dict) -> dict[str, float]:
    """取最近主套件与其后含相关慢组的最近定向回执。"""
    history: dict[str, float] = {}
    have_affected = False
    try:
        runs = sorted((p for p in log_dir.parent.iterdir() if p.name < log_dir.name
                       and p.name.endswith(("-affected", "-full", "-handback"))), reverse=True)
    except OSError:
        return history

    def selected(scope: str) -> bool:
        key = _normalize_target_token(scope)
        return key not in sig["deselect"] and any(
            t == "test/tests" or t == key or key.startswith((f"{t}::", f"{t}/"))
            or t.startswith((f"{key}::", f"{key}["))
            for t in sig["targets"]
        )

    for previous in runs:
        try:
            if not (previous / "full-classes.json").is_file() and (
                have_affected or not (previous / "affected-classes.json").is_file()
            ):
                continue
            data = json.loads((previous / "summary.json").read_text(encoding="utf-8"))
            step = next((s for s in data.get("steps", []) if s.get("name") in ("affected", "full")), None)
            if not data.get("finished_at") or not _step_result_measurable(step):
                continue
            name = step["name"]
            timing = f"{name}-classes.json"
            if step.get("timing_file") != timing:
                continue
            tdata = json.loads((previous / timing).read_text(encoding="utf-8"))
            elapsed = {
                row["class"]: row["seconds"] for row in tdata.get("classes", [])
                if isinstance(row.get("class"), str) and isinstance(row.get("seconds"), (int, float))
                and selected(row["class"])
            }
        except (OSError, ValueError, TypeError, AttributeError):
            continue
        if name == "affected":
            have_affected = any(seconds > CLASS_BUDGET for seconds in elapsed.values())
            if not have_affected:
                continue
        for scope, seconds in elapsed.items():
            history[scope] = max(history.get(scope, 0), seconds)
        if name == "full":
            break
    return history


def _loadscope_reorder_supported() -> bool:
    try:
        installed = version("pytest-xdist")
    except PackageNotFoundError:
        return False
    major_minor = re.match(r"(\d+)\.(\d+)", installed)
    return bool(major_minor and tuple(map(int, major_minor.groups())) >= (3, 8))


def _parallelism(intervals: dict[str, dict], classes: list[dict], history: dict[str, float],
                 order: list[str]) -> dict:
    spans = {
        worker: row["end_ts"] - row["start_ts"] for worker, row in intervals.items()
        if isinstance(row.get("start_ts"), (int, float))
        and isinstance(row.get("end_ts"), (int, float))
    }
    slowest_worker = None
    slow = [row["class"] for row in classes if row["seconds"] > CLASS_BUDGET]
    if spans:
        worker = max(spans, key=spans.get)
        scopes = {"::".join(node.split("::", 2)[:2]) for node in intervals[worker].get("nodes", [])}
        slowest_worker = {
            "id": worker, "wall_seconds": round(spans[worker], 2),
            "slow_classes": [scope for scope in slow if scope in scopes],
        }
    return {
        "timing_available": bool(spans),
        "slowest_worker": slowest_worker,
        "single_worker": len(intervals) == 1 if intervals else None,
        "new_slow_classes": [s for s in slow if history.get(s, 0) <= CLASS_BUDGET] if history else None,
        "class_budget_s": CLASS_BUDGET,
        "scope_order": order,
    }


def _test_inventory(worker_intervals: dict[str, dict]) -> dict:
    executed = {
        _normalize_target_token(node) for row in worker_intervals.values() for node in row.get("nodes", [])
        if node.startswith("test/tests/")
    }
    if not executed:
        return {"status": "unavailable", "reason": "缺少本仓测试节点回执", "unmapped_nodes": []}
    try:
        path = REPO / "test" / "inventory" / "node-map.yaml"
        data = yaml.load(path.read_text(encoding="utf-8"), Loader=getattr(yaml, "CSafeLoader", yaml.SafeLoader))
        mapped = {_normalize_target_token(node) for node in data["nodes"]}
    except (OSError, ValueError, yaml.YAMLError, TypeError, KeyError) as exc:
        return {"status": "unavailable", "reason": str(exc), "unmapped_nodes": []}
    return {"status": "checked", "unmapped_nodes": sorted(executed - mapped)}


def run(name: str, argv: list[str], log_dir: Path) -> tuple[str, bool, str]:
    with SHARED._lock:
        shared_env = dict(SHARED.env)
    env = {**os.environ, "PYTHONIOENCODING": "utf-8", **shared_env}
    is_pytest = len(argv) >= 3 and argv[1] == "-m" and argv[2] == "pytest"
    sig = _pytest_argv_signature(argv) if is_pytest else None
    configured = _workers_configured_from_argv(argv)
    track_cost = is_pytest and name in ("full", "affected")
    history: dict[str, float] = {}
    scope_order: list[str] = []
    env.pop("STORY_TEST_SCOPE_ORDER", None)
    env.pop("STORY_TEST_TIMING_JSON", None)
    if track_cost and isinstance(configured, int) and configured > 1 and sig:
        history = _scope_history(log_dir, sig)
        order = sorted((s for s in history if history[s] > CLASS_BUDGET), key=lambda s: (-history[s], s))
        if order and _loadscope_reorder_supported():
            scope_order = order
            env["STORY_TEST_SCOPE_ORDER"] = json.dumps(scope_order)
            argv = [*argv, "--no-loadscope-reorder"]
    timing_file: Path | None = None
    if is_pytest and name in ("full", "affected", "assembly", "cli-tests"):
        timing_file = log_dir / f"{name}-classes.json"
        env["STORY_TEST_TIMING_JSON"] = str(timing_file)

    started = time.monotonic()
    exit_code = 0
    peak_mb: float | None = None
    if argv[0] == "node-check":
        problems = []
        for path in argv[1:]:
            proc = subprocess.run(["node", "--check", path], cwd=REPO, capture_output=True, text=True,
                                  encoding="utf-8", errors="replace", env=env)
            if proc.returncode:
                problems.append(f"{path}\n{proc.stderr}")
        text = "\n".join(problems) or f"{len(argv) - 1} 个 .mjs 语法通过"
        ok = not problems
        exit_code = 0 if ok else 1
    else:
        exit_code, text, peak_mb = _run_with_peak_memory(argv, REPO, env)
        ok = exit_code == 0

    wall_s = round(time.monotonic() - started, 2)
    log_file = log_dir / f"{name}.log"
    log_file.write_text(text, encoding="utf-8")
    line = f"[{'通过' if ok else '失败'}] {name}（{wall_s:.0f} 秒）：{summary(name, text)}"
    with _PRINT:
        print(line, flush=True)

    counts = parse_pytest_counts(text) if is_pytest else (
        parse_failure_modes_counts(text) if name == "failure-modes" else {}
    )
    slowest = parse_slowest(text) if is_pytest else []
    slowest_classes: list[dict] = []
    test_files: list[str] = []
    workers_observed: list[str] = []
    worker_intervals: dict[str, dict] = {}
    failed_nodes: list[str] = []
    skipped_nodes: list[str] = []
    deselected_nodes: list[str] = []
    hosts: dict[str, int] = {}
    all_cls: list[dict] = []
    if timing_file and timing_file.is_file():
        try:
            tdata = json.loads(timing_file.read_text(encoding="utf-8"))
            if isinstance(tdata.get("collected"), int) and tdata["collected"] > 0 and "collected" not in counts:
                counts["collected"] = tdata["collected"]
            all_cls = [
                row for row in tdata.get("classes") or []
                if isinstance(row.get("class"), str) and isinstance(row.get("seconds"), (int, float))
            ]
            slowest_classes = all_cls[:10]
            test_files = sorted({
                _normalize_target_token(r["class"].split("::", 1)[0])
                for r in all_cls if isinstance(r.get("class"), str) and "::" in r["class"]
            })
            if isinstance(tdata.get("workers"), dict):
                worker_intervals = tdata["workers"]
                workers_observed = sorted(worker_intervals.keys())
            failed_nodes = list(tdata.get("failed_nodes") or [])
            skipped_nodes = list(tdata.get("skipped_nodes") or [])
            deselected_nodes = list(tdata.get("deselected_nodes") or [])
            hosts = dict(tdata.get("hosts") or {})
        except (OSError, ValueError, AttributeError, TypeError):
            pass

    rec = {
        "name": name,
        "argv": argv,
        "ok": ok,
        "exit_code": exit_code,
        "wall_seconds": wall_s,
        "status": "passed" if ok else "failed",
        "log": log_file.name,
        "counts": counts,
        "slowest": slowest,
        "timing_file": timing_file.name if timing_file and timing_file.is_file() else None,
        "slowest_classes": slowest_classes,
        "test_files": test_files,
        "selected_targets": (sig or {}).get("targets", []),
        "workers_configured": configured,
        "workers_observed": workers_observed,
        "worker_intervals": worker_intervals,
        "failed_nodes": failed_nodes,
        "skipped_nodes": skipped_nodes,
        "deselected_nodes": deselected_nodes,
        "hosts": hosts,
        "peak_rss_mb": peak_mb if peak_mb is not None else "unknown",
        "summary_line": line,
    }
    if hosts:
        with _PRINT:
            print(f"  [宿主回件] {name} {_host_note(hosts)}", flush=True)
    if track_cost:
        cost = rec["parallelism"] = _parallelism(worker_intervals, all_cls, history, scope_order)
        with _PRINT:
            worker = cost["slowest_worker"]
            if worker:
                print(f"  [用时] {name} 实际 {len(workers_observed)} worker（配置 {configured}），"
                      f"最慢 {worker['id']} {worker['wall_seconds']:.1f}s", flush=True)
                if worker["slow_classes"]:
                    print(f"    最慢 worker 的慢组（{len(worker['slow_classes'])} 个）"
                          + "、".join(worker["slow_classes"]), flush=True)
            else:
                print(f"  [用时] {name} 缺少可用 worker 用时回执，查看 {log_file.name}。", flush=True)
            for scope in cost["new_slow_classes"] or []:
                print(f"    [新见慢组] {scope}", flush=True)
    if timing_file and name != "cli-tests":
        inventory = rec["inventory"] = _test_inventory(worker_intervals)
        with _PRINT:
            for node in inventory["unmapped_nodes"]:
                print(f"  [测试清单未映射] {node}", flush=True)
            if inventory["status"] == "unavailable" and workers_observed:
                print(f"  [测试清单不可用] {inventory['reason']}", flush=True)
    with _STEP_RECORDS_LOCK:
        _STEP_RECORDS[name] = rec
    return name, ok, line


def _affected_lanes_from_plan(plan: dict, keyword: str | None, workers: int = FULL_WORKERS,
                              *, manual_workers: int | None = None) -> list[list]:
    """根据影响面计划（自动或手选）构造实际要跑的通道。"""
    template_steps = named("failure-modes", lambda d: failure_mode_steps(checked_root(d)))
    handback_failure = named("failure-modes", lambda d: failure_mode_steps(checked_root(d), FAILURE_JOBS))

    if plan.get("docs_only") or plan.get("no_changes"):
        return []
    if plan.get("escalated_to") == "handback":
        lanes = [[lambda _: full_steps(workers, complete=True)], [handback_failure], [lambda _: other_offline_steps()]]
        if "assembly" in plan.get("extra_lanes", []):
            lanes.append([lambda _: assembly_steps()])
        if "cases" in plan.get("extra_lanes", []):
            lanes.append([lambda _: case_steps()])
        return lanes

    lanes: list[list] = []
    if plan.get("escalated_to") == "full":
        # 升级到 full 的都是公共契约或影响不明的改动：变更命中的慢链不能被 deselect 吞掉，用完整组合。
        lanes.append([lambda _: full_steps(workers, complete=True)])
    elif plan.get("selected_files"):
        selected = list(plan["selected_files"])
        lanes.append([lambda _d, s=selected, mw=manual_workers: affected_steps(s, keyword, workers=mw)])

    extras = plan.get("extra_lanes") or []
    if "failure-modes" in extras:
        lanes.append([handback_failure if plan.get("escalated_to") == "full" else template_steps])
    if "assembly" in extras:
        lanes.append([lambda _: assembly_steps()])
    for lane_name in ("cli-tests", "compileall", "validate-clis", "node-check"):
        if lane_name in extras:
            lanes.append([lambda _, n=lane_name: static_lane_steps(n)])
    if "cases" in extras:
        lanes.append([lambda _: case_steps()])
    return lanes


def _manual_affected_plan(args: argparse.Namespace) -> dict:
    """将手选 targets / --lane 去重归一并组装成与 _affected_lanes_from_plan 共用的计划。"""
    targets = _resolved_affected_targets(getattr(args, "targets", None) or [])
    resolved_tokens = []
    for target in targets:
        file, _, suffix = target.partition("::")
        node, parametrized, _ = suffix.partition("[")
        ancestors = [file] if suffix else []
        parts = node.split("::")
        ancestors.extend(f"{file}::{'::'.join(parts[:i])}" for i in range(1, len(parts)))
        if parametrized:
            ancestors.append(f"{file}::{node}")
        if not any(parent in targets for parent in ancestors):
            resolved_tokens.append(target)
    dedup_lanes: list[str] = []
    for lane in getattr(args, "lanes", None) or []:
        if lane not in dedup_lanes:
            dedup_lanes.append(lane)
    return {
        "changed_paths": [],
        "matched_rules": [],
        "docs_exempt_paths": [],
        "unknown_paths": [],
        "invalid_paths": [],
        "selected_files": resolved_tokens,
        "extra_lanes": dedup_lanes,
        "escalated_to": None,
        "escalation_reasons": [],
        "docs_only": False,
        "no_changes": False,
    }


def _affected_history(exclude: Path | None = None):
    for run_dir in sorted((REPO / "output" / "verify").glob("*-affected"), reverse=True):
        if run_dir == exclude:
            continue
        receipt = run_dir / "summary.json"
        try:
            data = json.loads(receipt.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = None
        yield receipt, data
        if not data or ("--changed" not in data.get("argv", []) and not data.get("selection", {}).get("retry")):
            break


def _test_body_hashes(source: bytes) -> dict:
    """分开记测试方法体与模块其余字节。共享夹具、签名和装饰器都在方法体以外。"""
    tree = ast.parse(source)
    lines = source.splitlines(keepends=True)
    outside = lines.copy()
    bodies = {}
    for owner in [tree, *(n for n in tree.body if isinstance(n, ast.ClassDef))]:
        for method in owner.body:
            if not isinstance(method, (ast.FunctionDef, ast.AsyncFunctionDef)) or not method.name.startswith("test_"):
                continue
            first = method.body[0]
            if first.lineno == method.lineno:  # 单行函数的签名和方法体不可按行独立证明。
                continue
            start = min([first.lineno, *(n.lineno for n in getattr(first, "decorator_list", []))]) - 1
            end = method.end_lineno
            if lines[first.lineno - 1][:first.col_offset].strip():
                continue
            name = f"{owner.name}::{method.name}" if isinstance(owner, ast.ClassDef) else method.name
            if name in bodies:
                return {}
            bodies[name] = hashlib.sha256(b"".join(lines[start:end])).hexdigest()
            outside[start:end] = [b"test body\n", *([b""] * (end - start - 1))]
    return {"outside": hashlib.sha256(b"".join(outside)).hexdigest(), "bodies": bodies}


def _retry_identity(targets: list[str]) -> dict | None:
    """Git 固定干净树，读取在途字节及原选集测试文件。demo 只读 Git 报出的改动。"""
    def git(*args):
        return subprocess.check_output(["git", *args], cwd=REPO, stderr=subprocess.DEVNULL)

    try:
        root = Path(os.fsdecode(git("rev-parse", "--show-toplevel").strip())).resolve()
        if root != REPO.resolve():
            return None
        head = git("rev-parse", "HEAD").decode().strip()
        dirty = git("diff", "--no-ext-diff", "--name-only", "--no-renames", "-z", "HEAD", "--")
        untracked = git("ls-files", "--others", "--exclude-standard", "-z")
        tests = {f"test/tests/{target.split('::', 1)[0]}" for target in targets if target.split('::', 1)[0].endswith(".py")}
        tests = {path for path in tests if (REPO / path).is_file()}
        exempt = [row["prefix"] for row in load_affected_map().get("docs_exempt", [])]
        dirty_paths = {os.fsdecode(p) for p in (dirty + untracked).split(b"\0") if p}
        dirty_paths = {path for path in dirty_paths if not any(_path_matches(path, p) for p in exempt)}
        files = {}
        methods = {}
        for rel in sorted(tests | dirty_paths):
            path = REPO / rel
            if path.is_symlink() or path.is_dir():
                return None
            body = path.read_bytes() if path.is_file() else None
            files[rel] = hashlib.sha256(body).hexdigest() if body is not None else None
            if rel in dirty_paths and body is not None and rel.startswith("test/tests/") and path.match("test_*.py"):
                try:
                    methods[rel] = _test_body_hashes(body)
                except SyntaxError:
                    pass  # 收集失败的源码仍要留身份；没有方法边界时不证明局部修改。
        env = {k: v for k, v in os.environ.items() if k.startswith(("STORY_", "PYTEST_", "NODE_", "PYTHON"))
               or k in ("PATH", "VIRTUAL_ENV")}
        return {"head": head, "files": files, "dirty": sorted(dirty_paths), "methods": methods, "worktree": str(root),
                "environment": hashlib.sha256(json.dumps(env, sort_keys=True).encode()).hexdigest()}
    except (OSError, subprocess.CalledProcessError, SyntaxError, ValueError, SystemExit):
        return None


def _test_methods_at(identity: dict, path: str) -> dict:
    if path in identity["dirty"]:
        return identity["methods"].get(path, {})

    return _committed_test_methods(REPO, identity["head"], path)


@lru_cache(maxsize=128)
def _committed_test_methods(repo: Path, head: str, path: str) -> dict:
    if not (path.startswith("test/tests/") and Path(path).match("test_*.py")):
        return {}
    try:
        source = subprocess.check_output(["git", "show", f"{head}:{path}"], cwd=repo,
                                         stderr=subprocess.DEVNULL)
        return _test_body_hashes(source)
    except (OSError, subprocess.CalledProcessError, SyntaxError):
        return {}


def _same_retry_context(before: dict, after: dict) -> bool:
    return all(before[key] == after[key] for key in ("head", "worktree", "environment"))


def _test_method_changes(before: dict, after: dict) -> set[str] | None:
    """返回唯一可辨认的测试方法体变化。None 表示候选、环境或共享输入有差异。"""
    if not _same_retry_context(before, after):
        return None
    edited = set()
    for path in set(before["dirty"]) | set(after["dirty"]):
        if before["files"].get(path, "clean") == after["files"].get(path, "clean"):
            continue
        old = _test_methods_at(before, path)
        new = _test_methods_at(after, path)
        if not old or not new or old["outside"] != new["outside"] or old["bodies"].keys() != new["bodies"].keys():
            return None
        edited.update(f"{path}::{method}" for method in old["bodies"] if old["bodies"][method] != new["bodies"][method])
    return edited


def _failure_sites(receipt: Path, step: dict) -> tuple:
    if not step.get("log"):
        return ()
    try:
        lines = (receipt.parent / step["log"]).read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return ()
    # 取 pytest 最后一个标出的出错语句及异常类型。动态异常详情和行号都可能随重放改变。
    return tuple(sorted({(match[1].replace("\\", "/"), match[2], statement)
                         for statement, match in _pytest_failure_statements(lines)}))


def _pytest_failure_statements(lines: list[str]):
    statement = ""
    for line in lines:
        if line.startswith(">"):
            statement = line[1:].strip()
        elif statement and (match := re.fullmatch(r"([^\s].*\.py):\d+: ([A-Za-z_][\w.]*)", line)):
            yield statement, match
            statement = ""


def _selects_node(target: str, node: str) -> bool:
    return (target == "test/tests" or target == node or node.startswith(target + "::")
            or node.startswith(target + "[") or node.startswith(target + "/"))


def _passed_nodes(receipt: Path, step: dict) -> set[str]:
    if not _step_result_measurable(step) or not step.get("timing_file"):
        return set()
    try:
        timing = json.loads((receipt.parent / step["timing_file"]).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return set()
    return {row["node"] for row in timing.get("nodes", []) if row.get("outcome") == "passed"} - set(step.get("failed_nodes", []))


def _defer_failure_modes(retry: dict, delivery_sha256: str | None, history) -> str | None:
    """测试失败期间暂缓失效形态。M16 也读取测试源码，旧结果不计入本次覆盖。"""
    current = retry["identity"]
    request = retry["request"]
    if not current or not delivery_sha256 or "failure-modes" not in request["lanes"]:
        return None

    source = None
    for receipt, data in history:
        if not data:
            break
        old = data.get("selection", {}).get("retry", {})
        before = old.get("identity")
        if before and not _same_retry_context(before, current):
            break
        if old.get("request") != request:
            continue
        evidence = receipt.relative_to(REPO).as_posix()
        if source and evidence != source:
            continue
        if (not before or not data.get("finished_at")
                or data.get("budget_delta", {}).get("delivery_sha256") != delivery_sha256):
            break
        changed = {path for path in before["files"].keys() | current["files"].keys()
                   if before["files"].get(path, "clean") != current["files"].get(path, "clean")}
        if any(not re.fullmatch(r"test/tests/test_[^/]+\.py", path) for path in changed):
            break
        steps = _step_map(data)
        pytest = steps.get("affected")
        if not _step_result_measurable(pytest) or pytest.get("status") != "failed" or pytest.get("exit_code") != 1:
            break
        if lane := steps.get("failure-modes"):
            if (lane.get("status") == "passed" and lane.get("exit_code") == 0
                    and lane.get("log") and (receipt.parent / lane["log"]).is_file()):
                return evidence
            break
        source = old.get("deferred_lanes", {}).get("failure-modes")
        if not source:
            break
    return None


def _manual_retry(args: argparse.Namespace, history) -> dict:
    plan = args._manual_plan
    request = {"targets": sorted(plan["selected_files"]), "lanes": sorted(plan["extra_lanes"]), "keyword": args.keyword}
    identity = _retry_identity(request["targets"])
    retry = {"request": request, "identity": identity, "action": "original", "reason": None,
             "repeat_reason": args.repeat_reason}
    if not identity or not request["targets"]:
        return retry

    latest_failure = None
    younger = None
    issues = set()
    passed = set()
    diagnoses = []
    for receipt, data in history:
        old = (data or {}).get("selection", {}).get("retry", {})
        previous = old.get("identity")
        if not previous:
            continue
        if not _same_retry_context(previous, identity):
            break
        edited = _test_method_changes(previous, identity)
        if edited is None:
            continue
        if diagnosis := old.get("diagnosis"):
            diagnoses.append(diagnosis)
        steps = data.get("steps", [])
        step = next((s for s in steps if s["name"] == "affected"), None)
        if not _step_result_measurable(step):
            continue
        passed.update(node for node in _passed_nodes(receipt, step) if node.partition("[")[0] not in edited)
        failed = sorted(set(step.get("failed_nodes") or []))
        counts = step["counts"]
        if (not failed or len(failed) != counts.get("failed", 0) + counts.get("errors", 0)
                or not all(node.startswith("test/tests/") and "::" in node for node in failed)):
            continue  # 收集阶段错误和中断不能可靠地归到执行过的方法。
        methods = {node.partition("[")[0] for node in failed}
        relevant = {node for node in failed if any(_selects_node(target, _normalize_target_token(node))
                                                  for target in request["targets"])}
        if not relevant:
            continue
        if relevant & passed:
            break  # 实际复验通过开启新一轮；未执行的方法或通道不据此签收。
        if latest_failure is None:
            latest_failure = (failed, methods, edited)
            if (old.get("request") == request and not edited - methods
                    and all(s is step or (s.get("status") == "passed" and s.get("exit_code") == 0) for s in steps)):
                nodes = sorted({node for node in failed if node.partition("[")[0] not in edited} | edited)
                if plan["extra_lanes"] or set(map(_normalize_target_token, nodes)) != set(request["targets"]) or args.keyword:
                    retry.update(action="failed_methods", targets=nodes, evidence=receipt.relative_to(REPO).as_posix(),
                                 reason="按上次真实失败复验；改过的方法按其全部参数变体执行。")
        sites = _failure_sites(receipt, step)
        if not sites or len(relevant) != len(failed):
            break
        issue = (tuple(sorted({node.partition("[")[0] for node in relevant})), sites)
        prior_diagnosis = next((d for d in diagnoses if methods & set(d["methods"])), None)
        if younger and issue != younger[0]:
            changed = _test_method_changes(previous, younger[1])
            if not prior_diagnosis and (issue in issues or not changed or not changed & methods):
                break
        issues.add(issue)
        younger = (issue, previous)
        if prior_diagnosis or len(issues) == 3:
            _, methods, edited = latest_failure
            evidence = prior_diagnosis["evidence"] if prior_diagnosis else receipt.relative_to(REPO).as_posix()
            retry.pop("targets", None)
            retry.update(action="diagnosis", evidence=evidence,
                         diagnosis={"methods": sorted(methods), "evidence": evidence},
                         reason=f"连续修正暴露三个不同故障，从 {evidence} 核对受测对象、夹具及断言。"
                                "完成实际修正后先复验失败方法。")
            corrected = sorted(method for method in methods & edited
                               if any(_selects_node(target.partition("[")[0], _normalize_target_token(method))
                                      for target in request["targets"]))
            if corrected:
                retry.update(action="failed_methods", targets=corrected,
                             reason=f"连续故障后只复验本次已改的失败方法。诊断依据 {evidence}。")
            break
    return retry


def _first_path_gate(args: argparse.Namespace, delta: dict, history) -> str | None:
    plan = args._manual_plan
    targets = plan["selected_files"]
    heavy_lane = {"assembly", "failure-modes", "cases", "cli-tests"}.intersection(plan["extra_lanes"])
    exact_method = (len(targets) == 1 and "::" in targets[0]
                    and targets[0].partition("[")[0].rpartition("::")[2].startswith("test_"))
    if not heavy_lane and (not targets or exact_method):
        return None
    if delta.get("status") == "active_review_error":
        return f"先修正预算分步台账，再运行原组合。{delta['reason']}"
    delivery = delta.get("delivery_sha256")
    if delta.get("to") != "worktree" or not delivery:
        return None
    steps = [step for step in (delta.get("review") or {}).get("steps", {}).values()
             if step.get("first") and step.get("measured_paths")]
    required = {_normalize_target_token(step["first"]): step["first"] for step in steps}
    if not required or (not heavy_lane and set(targets) <= required.keys()):
        return None
    selected_files = {target.partition("::")[0] for target in targets}
    if not heavy_lane and all(not Path(path).is_absolute() and ".." not in Path(path).parts and (TESTS / path).exists()
                              for path in selected_files):
        relevant = {}
        for step in steps:
            try:
                impact = plan_affected_changes([f"extensions/{path}" for path in step["measured_paths"]])
            except (OSError, SystemExit, yaml.YAMLError):
                break  # 无法核对影响映射时，沿用本轮登记的首节点。
            first = _normalize_target_token(step["first"])
            affected_files = {_normalize_target_token(path) for path in impact["selected_files"]}
            affected_files.add(first.partition("::")[0])
            if (not impact["selected_files"] or impact["escalated_to"]
                    or any(_selects_node(selected, affected) for selected in selected_files for affected in affected_files)):
                relevant[first] = step["first"]
        else:
            required = relevant
    if not required:
        return None

    identity = args._manual_retry["identity"]
    if not identity:
        return "当前输入身份不可核验。检查 Git 工作树及在途文件能否读取，再运行原组合。"
    missing = set(required)
    seen = set()
    for receipt, data in history:
        previous = (data or {}).get("selection", {}).get("retry", {}).get("identity")
        if previous and not _same_retry_context(previous, identity):
            break
        if not previous or ((data or {}).get("budget_delta") or {}).get("delivery_sha256") != delivery:
            continue
        edited = _test_method_changes(previous, identity)
        if edited is None:
            continue
        checked = next((s for s in data.get("steps", []) if s["name"] == "affected"), None)
        if not checked:
            continue
        failed = {_normalize_target_token(node) for node in checked.get("failed_nodes", [])}
        passed = {_normalize_target_token(node) for node in _passed_nodes(receipt, checked)}
        signature = _pytest_argv_signature(checked.get("argv")) or {}
        for target in required.keys() - seen:
            method = f"test/tests/{target.partition('[')[0]}"
            if method in edited:
                continue
            if any(_selects_node(target, node) for node in failed):
                seen.add(target)
            elif target in passed or (not signature.get("keyword") and not signature.get("deselect")
                                      and not any(_selects_node(target, _normalize_target_token(node))
                                                  for node in checked.get("skipped_nodes", []))
                                      and any(_selects_node(selected, target) for selected in signature.get("targets", []))
                                      and any(_selects_node(target, node) for node in passed)):
                seen.add(target)
                missing.remove(target)
        if seen == required.keys():
            break
    if not missing:
        return None
    nodes = [first for target, first in required.items() if target in missing]
    quoted = [node if re.fullmatch(r"[\w./:-]+", node) else "'" + node.replace("'", "''") + "'" for node in nodes]
    command = "python test/scripts/verify.py affected " + " ".join(quoted)
    return f"当前交付源缺少首路径通过回执。先执行 `{command}`，通过后重跑原组合。"


def scenario(args: argparse.Namespace) -> list[list]:
    """场景 → 通道：不同通道同时跑，同一通道里的步骤组先后跑。

    每组拿日志目录、返回步骤列表，轮到它才求值：失效形态的模板在它那条通道开跑时才建。
    """
    template_steps = named("failure-modes", lambda d: failure_mode_steps(checked_root(d)))
    handback_failure = named("failure-modes", lambda d: failure_mode_steps(checked_root(d), FAILURE_JOBS))
    explicit_workers = getattr(args, "workers", None)
    workers = explicit_workers or FULL_WORKERS
    if args.scenario == "affected":
        if getattr(args, "changed", False):
            plan = getattr(args, "_affected_plan", None)
            if plan is None:
                changed_paths, renames = collect_changed_detail(getattr(args, "base", None))
                plan = plan_affected_changes(changed_paths, renames=renames)
        else:
            plan = getattr(args, "_manual_plan", None) or _manual_affected_plan(args)
        return _affected_lanes_from_plan(plan, getattr(args, "keyword", None),
                                         workers=workers, manual_workers=explicit_workers)
    return {
        "full": [[lambda _: full_steps(workers)]],
        "failure-modes": [[template_steps]],
        "cases": [[lambda _: case_steps()]],
        "assembly": [[lambda _: assembly_steps()]],
        "handback": [[lambda _: full_steps(workers, complete=True)], [handback_failure], [lambda _: other_offline_steps()]],
    }[args.scenario]


def _needs_shared(args_or_scenario) -> bool:
    if isinstance(args_or_scenario, str):
        return args_or_scenario in ("handback", "full")
    if args_or_scenario.scenario in ("handback", "full"):
        return True
    if args_or_scenario.scenario == "affected" and getattr(args_or_scenario, "changed", False):
        plan = getattr(args_or_scenario, "_affected_plan", None) or {}
        return plan.get("escalated_to") in ("full", "handback")
    return False


def awaiting_host():
    """被测 Framework 还装不进这版插件时，返回直接摆好同一份完整包的临时工程；装得进时为 None。"""
    sys.path[:0] = [p for p in (str(TESTS), str(HERE)) if p not in sys.path]
    import ext_workspace  # noqa: PLC0415
    if ext_workspace.HOST_READS_PUBLICLY:
        return None
    print(f"[verify] {ext_workspace.AWAITING_HOST}。安装与装配不在这次证据里", flush=True)
    return str(ext_workspace.DEV_EXT_ROOT.parents[1])


def checked_root(log_dir: Path) -> str:
    """失效形态查哪一份工程：正式装配的模板；还装不了时查直接摆好的完整包，只核包内容，不证明装配。"""
    return awaiting_host() or SHARED.assembly(log_dir)


def prepare_shared(scenario_or_args, log_dir: Path) -> None:
    """通道开跑之前由父进程准备共享前态（在总计时之内）：full 与 handback 都装一次模板与安装包——
    单独跑的全量与交回里的全量拿到同一种前态，两轮能逐条对照。"""
    if _needs_shared(scenario_or_args):
        if scenario_or_args != "handback" and awaiting_host():
            return      # 依赖安装的用例各自按“等待候选”跳过，其余照跑；正式交回不走这条
        SHARED.assembly(log_dir)
        SHARED.installed_package()


def named(label: str, group):
    """给要先准备的步骤组记上名字：准备失败时汇总按这个名字报。"""
    group.label = label
    return group


def run_lane(lane: list, log_dir: Path) -> list[tuple[str, bool, str]]:
    """一条通道的步骤组先后跑。某组的准备（如装模板）抛错时，这一组记为失败并写明原错误与没执行的步骤，
    同一通道后面的组照跑，别的通道的真实结果照常汇总——不让一处准备异常吞掉整份汇总、也不让退出码显得成功。"""
    out = []
    for group in lane:
        started = time.monotonic()
        try:
            steps = group(log_dir)
        except BaseException as exc:  # noqa: BLE001 —— 装配守卫用 SystemExit 中止，同样要记进汇总
            if isinstance(exc, KeyboardInterrupt):
                raise
            label = getattr(group, "label", "准备")
            wall_s = round(time.monotonic() - started, 2)
            text = f"{type(exc).__name__}: {exc}"
            (log_dir / f"{label}.log").write_text(f"准备失败，步骤没有执行。\n{text}\n", encoding="utf-8")
            line = f"[失败] {label}（准备，{wall_s:.0f} 秒）：{text}——这一组没有执行"
            with _PRINT:
                print(line, flush=True)
            with _STEP_RECORDS_LOCK:
                _STEP_RECORDS[label] = {
                    "name": label,
                    "argv": [],
                    "ok": False,
                    "exit_code": 1,
                    "wall_seconds": wall_s,
                    "status": "prep_failed",
                    "log": f"{label}.log",
                    "error": text,
                    "counts": {},
                    "slowest": [],
                    "timing_file": None,
                    "slowest_classes": [],
                    "peak_rss_mb": "unknown",
                    "summary_line": line,
                }
            out.append((label, False, line))
            continue
        out.extend(run(name, cmd, log_dir) for name, cmd in steps)
    return out


# ---------------------------------------------------------------------------
# 跨轮对比 report <dirA> <dirB>


def _resolve_summary_path(raw: str) -> Path:
    p = Path(raw)
    if p.is_file():
        return p
    if (p / "summary.json").is_file():
        return p / "summary.json"
    alt = REPO / "output" / "verify" / raw / "summary.json"
    if alt.is_file():
        return alt
    raise SystemExit(f"[verify] 找不到 summary.json：{raw}")


def _step_map(data: dict) -> dict[str, dict]:
    return {s["name"]: s for s in (data.get("steps") or []) if isinstance(s, dict) and s.get("name")}


def _executed_count(step: dict | None) -> int | None:
    if not step:
        return None
    counts = step.get("counts") or {}
    if isinstance(counts.get("collected"), int) and counts["collected"] > 0:
        return counts["collected"]
    parts = [counts.get(k) for k in ("passed", "failed", "skipped", "errors") if isinstance(counts.get(k), int)]
    return sum(parts) if parts else None


def _normalize_target_token(raw: str) -> str:
    s = str(raw or "").strip().replace("\\", "/")
    for marker in ("/test/tests/", "/test/tools/"):
        if marker in s:
            return s.split(marker, 1)[1] if marker == "/test/tests/" else "test/tools/" + s.split(marker, 1)[1]
    if s.endswith("/test/tests") or s == "test/tests":
        return "test/tests"
    if s.endswith("/test/tools/cli") or s == "test/tools/cli":
        return "test/tools/cli"
    if s.startswith("test/tests/"):
        return s[len("test/tests/"):]
    return s


def _pytest_argv_signature(argv: list[str] | None) -> dict | None:
    """从 pytest argv 提取目标文件/目录、-k 过滤与 --deselect 集合（忽略解释器与并发参数）。"""
    if not argv:
        return None
    if not (len(argv) >= 3 and argv[1] == "-m" and argv[2] == "pytest"):
        return None
    targets: list[str] = []
    deselect: list[str] = []
    keyword: str | None = None
    skip_next = False
    i = 3
    while i < len(argv):
        tok = str(argv[i])
        if skip_next:
            skip_next = False
            i += 1
            continue
        if tok == "-k" and i + 1 < len(argv):
            keyword = str(argv[i + 1])
            i += 2
            continue
        if tok == "--deselect" and i + 1 < len(argv):
            deselect.append(_normalize_target_token(argv[i + 1]))
            i += 2
            continue
        if tok in ("-n", "--dist", "--durations", "-p", "-o", "--rootdir", "-c"):
            skip_next = True
            i += 1
            continue
        if tok.startswith("-"):
            i += 1
            continue
        targets.append(_normalize_target_token(tok))
        i += 1
    if not targets:
        return None
    return {"targets": sorted(set(targets)), "keyword": keyword, "deselect": sorted(set(deselect))}


def _step_covered_files_and_classes(
    step: dict | None, run_dir: Path
) -> tuple[list[str] | None, list[str] | None, dict[str, int] | None]:
    """从 step.test_files 与同目录 timing_file 读取实际覆盖的测试文件、类集合及每类用例数。"""
    if not step:
        return None, None, None
    files: set[str] = set()
    classes: set[str] = set()
    class_counts: dict[str, int] = {}
    if isinstance(step.get("test_files"), list) and step["test_files"]:
        files.update(_normalize_target_token(f) for f in step["test_files"])
    tf = step.get("timing_file")
    if tf:
        p = run_dir / tf
        if p.is_file():
            try:
                tdata = json.loads(p.read_text(encoding="utf-8"))
                for row in tdata.get("classes") or []:
                    cls = row.get("class")
                    if isinstance(cls, str) and cls:
                        norm_cls = _normalize_target_token(cls)
                        classes.add(norm_cls)
                        files.add(_normalize_target_token(cls.split("::", 1)[0]))
                        if isinstance(row.get("tests"), int):
                            class_counts[norm_cls] = row["tests"]
            except (OSError, ValueError):
                pass
    return (
        sorted(files) if files else None,
        sorted(classes) if classes else None,
        class_counts if class_counts else None,
    )


def _validate_coverage_map(
    classes_a: list[str],
    classes_b: list[str],
    counts_a: dict[str, int] | None,
    counts_b: dict[str, int] | None,
    coverage_map: dict[str, list[str]],
) -> tuple[bool, list[str], list[str]]:
    """逐项核实类拆分映射：每个源类须在 A 中、目标类须在 B 中且无重复/遗漏，变换后精确匹配 B，
    有类级用例数时同时核每组与未拆分类的用例数守恒。"""
    if not isinstance(coverage_map, dict) or not coverage_map:
        return False, ["类拆分映射为空或格式无效"], []
    set_a, set_b = set(classes_a), set(classes_b)
    norm_map: dict[str, list[str]] = {}
    errors: list[str] = []
    seen_targets: set[str] = set()
    for raw_src, raw_targets in coverage_map.items():
        src = _normalize_target_token(raw_src)
        if src not in set_a:
            errors.append(f"映射源类不在 A 中：{src}")
            continue
        if not isinstance(raw_targets, list) or not raw_targets:
            errors.append(f"映射目标列表为空：{src}")
            continue
        targets = [_normalize_target_token(t) for t in raw_targets]
        for t in targets:
            if t not in set_b:
                errors.append(f"映射目标类不在 B 中：{src} -> {t}")
            if t in seen_targets:
                errors.append(f"映射目标类重复归属：{t}")
            seen_targets.add(t)
        norm_map[src] = targets
    if errors:
        return False, errors, []
    expected_b = (set_a - set(norm_map.keys())) | seen_targets
    if expected_b != set_b:
        only_exp = sorted(expected_b - set_b)[:6]
        only_b = sorted(set_b - expected_b)[:6]
        return False, [f"映射变换后仍与 B 的实际类集合不符（未对上：A/映射={only_exp}，B 独有={only_b}）"], []
    if counts_a and counts_b:
        for src, targets in norm_map.items():
            if src in counts_a and all(t in counts_b for t in targets):
                if counts_a[src] != sum(counts_b[t] for t in targets):
                    errors.append(f"拆分类用例数不守恒：{src}({counts_a[src]}) != {targets}({sum(counts_b[t] for t in targets)})")
        for cls in sorted(set_a - set(norm_map.keys())):
            if cls in counts_a and cls in counts_b and counts_a[cls] != counts_b[cls]:
                errors.append(f"未拆分类用例数变化：{cls}（A={counts_a[cls]} vs B={counts_b[cls]}）")
    if errors:
        return False, errors, []
    notes = [f"{src} -> {', '.join(targets)}" for src, targets in sorted(norm_map.items())]
    return True, [], notes


#: 实际消费 demo 装配的通道；不在此列的纯测试通道不因 demo_tree 差异失去可比性
DEMO_CONSUMING_LANES = {"full", "assembly", "failure-modes", "cases"}
#: 必须具备类级覆盖身份证据（timing_file）的 pytest 通道
CLASS_TRACKED_STEPS = {"full", "affected", "assembly"}
#: 经显式核实与 demo/ 装配无关的只读测试目标（仅在两次运行证据全部落在此集合或纯无 demo 通道时，demo_tree 差异才可放行；其余一律保守不可比，绝不扫描当前工作区源码猜测）
VERIFIED_DEMO_INDEPENDENT_TARGETS = frozenset({
    "test/tools/cli",
    "test_budget_report.py",
})


def _is_verified_demo_independent(target: str) -> bool:
    norm = _normalize_target_token(target).split("::", 1)[0]
    if not norm:
        return False
    return norm in VERIFIED_DEMO_INDEPENDENT_TARGETS or norm.startswith("test/tools/cli/")


def _runs_consume_demo(
    a: dict,
    b: dict,
    all_names: list[str],
    run_dir_a: Path,
    run_dir_b: Path,
) -> tuple[bool, list[str], bool]:
    """仅据两次运行已保存的输入身份与覆盖证据判定 demo 依赖：
    - 涉及 demo 消费通道直接返回需同 demo_tree；
    - 其余通道（含 affected）须由运行证据给出明确覆盖目标，且全部属于已核实与 demo 无关的目标集合才放行；
    - 任何含直接/间接 demo 依赖（如经 make_project / 共享夹具消费 demo）或未证实无关的目标，一律保守判不可比（不读当前工作区源码猜测）。
    """
    if bool(DEMO_CONSUMING_LANES & set(all_names)) or a.get("scenario") in ("full", "handback", "assembly", "failure-modes", "cases"):
        return True, [], False
    steps_a, steps_b = _step_map(a), _step_map(b)
    targets: set[str] = set()
    for data, steps, run_dir in ((a, steps_a, run_dir_a), (b, steps_b, run_dir_b)):
        for sf in (data.get("selection") or {}).get("selected_files") or []:
            targets.add(_normalize_target_token(sf))
        for name in all_names:
            st = steps.get(name)
            if not st:
                continue
            files, _classes, _counts = _step_covered_files_and_classes(st, run_dir)
            for f in files or []:
                targets.add(f)
            sig = _pytest_argv_signature(st.get("argv"))
            for t in (sig.get("targets") if sig else []) or []:
                targets.add(t)
    if not targets:
        return True, [], True
    unverified_demo_targets = [t for t in sorted(targets) if not _is_verified_demo_independent(t)]
    return bool(unverified_demo_targets), unverified_demo_targets, False


def compare_runs(dir_a: str, dir_b: str, coverage_map: dict[str, list[str]] | None = None) -> dict:
    """比较两次 verify 运行的 summary.json，明确标出范围变化、最慢准备、耗时差与不可比原因。

    除场景、产品树、pin（含 tree_oid/local_patch）、消费 demo 通道的 demo 装配、worker 与数量外，
    还核：通过状态、通道集合、工作区被测输入是否干净、实际选例/argv 目标与类级覆盖身份
    （绝不凭同文件同数量或未校验映射推断类拆分）。
    """
    path_a, path_b = _resolve_summary_path(dir_a), _resolve_summary_path(dir_b)
    a = json.loads(path_a.read_text(encoding="utf-8"))
    b = json.loads(path_b.read_text(encoding="utf-8"))
    run_dir_a, run_dir_b = path_a.parent, path_b.parent

    incomparable: list[str] = []
    coverage_notes: list[str] = []
    if a.get("scenario") != b.get("scenario"):
        incomparable.append(f"场景不同：{a.get('scenario')} vs {b.get('scenario')}")
    if a.get("ok") is not True or b.get("ok") is not True:
        incomparable.append(f"运行含失败或未通过：A ok={a.get('ok')} vs B ok={b.get('ok')}")
    ca, cb = a.get("candidate") or {}, b.get("candidate") or {}
    if ca.get("extensions_tree") != cb.get("extensions_tree"):
        incomparable.append(f"产品 extensions 树不同：{ca.get('extensions_tree')} vs {cb.get('extensions_tree')}")
    fpa, fpb = ca.get("framework_pin") or {}, cb.get("framework_pin") or {}
    foa, fob = ca.get("framework_override"), cb.get("framework_override")
    if (foa is None) != (fob is None):
        incomparable.append(f"离线候选 Framework 覆盖不一致：A={foa} vs B={fob}")
    elif foa is not None and fob is not None:
        if foa.get("manifest_sha256") != fob.get("manifest_sha256") or foa.get("source_commit") != fob.get("source_commit"):
            incomparable.append(f"离线候选 Framework 身份不同：{foa} vs {fob}")
    if fpa.get("release_commit") != fpb.get("release_commit"):
        incomparable.append(f"Framework pin 不同：{fpa.get('release_commit')} vs {fpb.get('release_commit')}")
    else:
        if fpa.get("tree_oid") != fpb.get("tree_oid"):
            incomparable.append(f"Framework tree_oid 不同：{fpa.get('tree_oid')} vs {fpb.get('tree_oid')}")
        if fpa.get("local_patch") != fpb.get("local_patch"):
            incomparable.append(f"Framework local_patch 不同：{fpa.get('local_patch')} vs {fpb.get('local_patch')}")
    steps_a, steps_b = _step_map(a), _step_map(b)
    all_names = list(dict.fromkeys([*steps_a.keys(), *steps_b.keys()]))
    consumes_demo, demo_files, demo_unknown = _runs_consume_demo(a, b, all_names, run_dir_a, run_dir_b)
    if consumes_demo and ca.get("demo_tree") != cb.get("demo_tree"):
        if demo_files:
            incomparable.append(
                f"demo 装配树不同（实际消费 demo 的测试：{', '.join(demo_files[:6])}）：{ca.get('demo_tree')} vs {cb.get('demo_tree')}"
            )
        elif demo_unknown:
            incomparable.append(
                f"demo 装配树不同（缺少可核实的测试文件消费依据，保守不可比）：{ca.get('demo_tree')} vs {cb.get('demo_tree')}"
            )
        else:
            incomparable.append(f"demo 装配树不同：{ca.get('demo_tree')} vs {cb.get('demo_tree')}")
    for label, cand in (("A", ca), ("B", cb)):
        if "dirty_tested" in cand:
            if cand.get("dirty_tested"):
                incomparable.append(f"{label} 存在未提交的被测文件改动：{', '.join(cand.get('dirty_tested_paths') or [])}")
        elif cand.get("dirty") is True:
            incomparable.append(f"{label} 工作区有未提交改动（旧摘要未区分维护文档与被测文件，干净性未证实）")
    wa = (a.get("resources") or {}).get("workers")
    wb = (b.get("resources") or {}).get("workers")
    if wa != wb:
        incomparable.append(f"并发 worker 数不同：{wa} vs {wb}")

    sel_a = sorted(_normalize_target_token(x) for x in ((a.get("selection") or {}).get("selected_files") or []))
    sel_b = sorted(_normalize_target_token(x) for x in ((b.get("selection") or {}).get("selected_files") or []))
    if (sel_a or sel_b) and sel_a != sel_b:
        incomparable.append(f"所选测试集合不同：A={sel_a} vs B={sel_b}")

    step_deltas = []
    pytest_step_names = {"full", "affected", "cli-tests", "assembly"}
    for name in all_names:
        sa, sb = steps_a.get(name), steps_b.get(name)
        if sa is None or sb is None:
            incomparable.append(f"通道缺失：{name} 仅在 {'B' if sa is None else 'A'} 存在")
        cnt_a, cnt_b = _executed_count(sa), _executed_count(sb)
        if sa and sb:
            if sa.get("status") != sb.get("status") or sa.get("status") != "passed":
                incomparable.append(f"{name} 状态异常或不同：{sa.get('status')} vs {sb.get('status')}")
            if cnt_a != cnt_b:
                incomparable.append(f"{name} 覆盖用例数不同：{cnt_a} vs {cnt_b}")
            if name in pytest_step_names:
                sig_a, sig_b = _pytest_argv_signature(sa.get("argv")), _pytest_argv_signature(sb.get("argv"))
                files_a, classes_a, counts_a = _step_covered_files_and_classes(sa, run_dir_a)
                files_b, classes_b, counts_b = _step_covered_files_and_classes(sb, run_dir_b)
                identifiable_a = bool(sig_a or files_a or sel_a)
                identifiable_b = bool(sig_b or files_b or sel_b)
                if not (identifiable_a and identifiable_b):
                    incomparable.append(f"{name} 缺少可识别的覆盖对象（无 argv 目标或覆盖文件清单）")
                elif sig_a and sig_b and sig_a != sig_b:
                    incomparable.append(f"{name} 执行目标或过滤参数不同：A={sig_a} vs B={sig_b}")
                if name in CLASS_TRACKED_STEPS and (classes_a is None or classes_b is None):
                    missing_sides = [lbl for lbl, c in (("A", classes_a), ("B", classes_b)) if c is None]
                    incomparable.append(f"{name} 缺少类级覆盖身份证据（{'/'.join(missing_sides)} 的 timing_file 缺失或未记录 classes）")
                if files_a and files_b:
                    if files_a != files_b:
                        incomparable.append(f"{name} 实际覆盖测试文件集合不同：差集 {sorted(set(files_a) ^ set(files_b))[:8]}")
                    elif classes_a and classes_b:
                        if classes_a == classes_b:
                            if counts_a and counts_b and any(counts_a.get(c) != counts_b.get(c) for c in classes_a if c in counts_a and c in counts_b):
                                diff_c = [f"{c}(A={counts_a[c]} vs B={counts_b[c]})" for c in classes_a
                                          if c in counts_a and c in counts_b and counts_a[c] != counts_b[c]][:6]
                                incomparable.append(f"{name} 同类用例数分布不同：{', '.join(diff_c)}")
                            else:
                                coverage_notes.append(f"{name}: 实际覆盖文件与类集合一致（{len(classes_a)} 类）")
                        elif coverage_map is not None:
                            ok_map, map_errs, map_notes = _validate_coverage_map(classes_a, classes_b, counts_a, counts_b, coverage_map)
                            if ok_map:
                                coverage_notes.append(f"{name}: 已逐项核实类拆分映射（{'; '.join(map_notes)}）")
                            else:
                                incomparable.append(f"{name} 类拆分映射核对失败：{'；'.join(map_errs)}")
                        else:
                            only_a = sorted(set(classes_a) - set(classes_b))[:6]
                            only_b = sorted(set(classes_b) - set(classes_a))[:6]
                            incomparable.append(
                                f"{name} 实际覆盖测试类集合不同且缺少可追溯类拆分映射：A 独有 {only_a}，B 独有 {only_b}"
                            )
        wall_a = sa.get("wall_seconds") if sa else None
        wall_b = sb.get("wall_seconds") if sb else None
        delta_s = round(wall_b - wall_a, 2) if isinstance(wall_a, (int, float)) and isinstance(wall_b, (int, float)) else None
        pct = round((wall_b - wall_a) / wall_a * 100, 1) if delta_s is not None and wall_a else None
        step_deltas.append({
            "name": name,
            "a_status": sa.get("status") if sa else "missing",
            "b_status": sb.get("status") if sb else "missing",
            "a_wall_seconds": wall_a,
            "b_wall_seconds": wall_b,
            "delta_seconds": delta_s,
            "delta_percent": pct,
            "a_count": cnt_a,
            "b_count": cnt_b,
            "a_hosts": (sa or {}).get("hosts") or {},
            "b_hosts": (sb or {}).get("hosts") or {},
            "a_peak_rss_mb": sa.get("peak_rss_mb") if sa else "unknown",
            "b_peak_rss_mb": sb.get("peak_rss_mb") if sb else "unknown",
        })

    wall_a, wall_b = a.get("wall_seconds"), b.get("wall_seconds")
    total_delta = round(wall_b - wall_a, 2) if isinstance(wall_a, (int, float)) and isinstance(wall_b, (int, float)) else None
    total_pct = round((wall_b - wall_a) / wall_a * 100, 1) if total_delta is not None and wall_a else None

    def top_setup(data: dict) -> list[dict]:
        rows = []
        for s in data.get("steps") or []:
            for item in s.get("slowest") or []:
                if item.get("phase") == "setup":
                    rows.append({**item, "step": s.get("name")})
        rows.sort(key=lambda r: -r["seconds"])
        return rows[:5]

    def top_classes(data: dict) -> list[dict]:
        rows = []
        for s in data.get("steps") or []:
            for item in s.get("slowest_classes") or []:
                rows.append({**item, "step": s.get("name")})
        rows.sort(key=lambda r: -r["seconds"])
        return rows[:5]

    return {
        "a": {"run_id": a.get("run_id"), "path": str(path_a), "scenario": a.get("scenario"),
              "wall_seconds": wall_a, "ok": a.get("ok"), "candidate": ca,
              "resources": a.get("resources"), "selection": a.get("selection")},
        "b": {"run_id": b.get("run_id"), "path": str(path_b), "scenario": b.get("scenario"),
              "wall_seconds": wall_b, "ok": b.get("ok"), "candidate": cb,
              "resources": b.get("resources"), "selection": b.get("selection")},
        "comparable": not incomparable,
        "incomparable_reasons": incomparable,
        "coverage_notes": coverage_notes,
        "wall_delta_seconds": total_delta,
        "wall_delta_percent": total_pct,
        "steps": step_deltas,
        "slowest_setup": {"a": top_setup(a), "b": top_setup(b)},
        "slowest_classes": {"a": top_classes(a), "b": top_classes(b)},
    }


def _host_note(hosts: dict) -> str:
    """靠固定回件通过的用例单独计数：它们只证明消费代码，不证明接入了真实宿主。"""
    return f"靠固定回件通过 {hosts.get('fixture', 0)} 条，不算真实接入"


def format_report(diff: dict) -> str:
    a, b = diff["a"], diff["b"]
    lines = [
        f"对比：{a['run_id']} ({a['scenario']}) → {b['run_id']} ({b['scenario']})",
        f"可比性：{'可比' if diff['comparable'] else '不可比（' + '；'.join(diff['incomparable_reasons']) + '）'}",
        f"总墙钟：{a['wall_seconds']}s → {b['wall_seconds']}s（差 {diff['wall_delta_seconds']}s / {diff['wall_delta_percent']}%）",
        f"峰值内存（MB）：{(a.get('resources') or {}).get('peak_rss_mb', 'unknown')} → {(b.get('resources') or {}).get('peak_rss_mb', 'unknown')}",
        "分步变化：",
    ]
    for s in diff["steps"]:
        lines.append(
            f"  - {s['name']}: {s['a_wall_seconds']}s ({s['a_status']}, n={s['a_count']}) → "
            f"{s['b_wall_seconds']}s ({s['b_status']}, n={s['b_count']}), 差 {s['delta_seconds']}s ({s['delta_percent']}%)"
        )
        lines += [f"    {side}：{_host_note(s[key])}" for side, key in (("A", "a_hosts"), ("B", "b_hosts")) if s[key]]
    if diff["slowest_setup"]["a"] or diff["slowest_setup"]["b"]:
        lines.append("最慢准备（setup）：")
        for label in ("a", "b"):
            top = diff["slowest_setup"][label][:3]
            desc = "；".join(f"{r['seconds']}s {r['test']}" for r in top) if top else "无"
            lines.append(f"  - {label.upper()}: {desc}")
    if diff["slowest_classes"]["a"] or diff["slowest_classes"]["b"]:
        lines.append("最慢类：")
        for label in ("a", "b"):
            top = diff["slowest_classes"][label][:3]
            desc = "；".join(f"{r['seconds']}s ({r['tests']}条) {r['class']}" for r in top) if top else "无"
            lines.append(f"  - {label.upper()}: {desc}")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# 主入口


def _write_summary(log_dir: Path, payload: dict) -> Path:
    out = log_dir / "summary.json"
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return out


def _full_selection_facts(steps_records: list[dict]) -> tuple[list[str], bool | None, bool | None]:
    """本轮 full 实际排除了哪些节点；选择上是不是完整组合（只排除独立装配）；结果是否跑完可计量。
    选择完整不等于结果可计量：收集中断的运行不能算完整结果。"""
    rec = next((r for r in steps_records if r["name"] == "full"), None)
    sig = _pytest_argv_signature(rec["argv"]) if rec else None
    if sig is None:
        return [], None, None
    return sig["deselect"], sig["deselect"] == [_normalize_target_token(SECOND_REBUILD)], _step_result_measurable(rec)


def _build_selection_block(args: argparse.Namespace, log_dir: Path, steps_records: list[dict]) -> dict:
    denom, denom_src = _latest_full_denominator(exclude_run=log_dir)
    excluded, selection_complete, measurable = _full_selection_facts(steps_records)
    complete = bool(selection_complete) and measurable is True
    if args.scenario == "affected" and getattr(args, "changed", False):
        plan = getattr(args, "_affected_plan", None) or {}
        selected_count = None
        for r in steps_records:
            if r["name"] in ("affected", "full"):
                selected_count = _executed_count(r)
                break
        ratio = round(selected_count / denom, 4) if isinstance(selected_count, int) and isinstance(denom, int) and denom > 0 else None
        return {
            "mode": "changed_range" if getattr(args, "base", None) else "changed_worktree",
            "base_ref": getattr(args, "base", None),
            **plan,
            "selected_count": selected_count if selected_count is not None else "unknown",
            "full_denominator": denom if denom is not None else "unknown",
            "full_denominator_source": denom_src,
            "selected_ratio": ratio if ratio is not None else "unknown",
            "excluded_nodes": excluded,
            "selection_complete": selection_complete,
            "measurable": measurable,
            "complete": complete,
        }
    if args.scenario == "affected":
        manual_plan = getattr(args, "_manual_plan", None) or {}
        selected_targets = list(manual_plan.get("selected_files") or args.targets)
        extra_lanes = list(manual_plan.get("extra_lanes") or [])
        selected_count = None
        for r in steps_records:
            if r["name"] == "affected":
                selected_count = _executed_count(r)
                break
        ratio = round(selected_count / denom, 4) if isinstance(selected_count, int) and isinstance(denom, int) and denom > 0 else None
        return {
            "mode": "manual",
            "base_ref": None,
            "changed_paths": [],
            "matched_rules": [],
            "docs_exempt_paths": [],
            "unknown_paths": [],
            "selected_files": selected_targets,
            "selected_targets": selected_targets,
            "extra_lanes": extra_lanes,
            "escalated_to": None,
            "escalation_reasons": [],
            "docs_only": False,
            "no_changes": False,
            "selected_count": selected_count if selected_count is not None else "unknown",
            "full_denominator": denom if denom is not None else "unknown",
            "full_denominator_source": denom_src,
            "selected_ratio": ratio if ratio is not None else "unknown",
            "retry": args._manual_retry,
            "requested_coverage_complete": (args._manual_retry["action"] == "original"
                                            and all(s.get("status") == "passed" for s in steps_records)
                                            and bool(steps_records)),
        }
    selected_count = None
    for r in steps_records:
        if r["name"] in ("full", "assembly", "failure-modes"):
            selected_count = _executed_count(r)
            if selected_count is not None:
                break
    self_denom = (selected_count if args.scenario in ("full", "handback") and isinstance(selected_count, int)
                  and complete else None)
    ratio = (1.0 if self_denom is not None else
             (round(selected_count / denom, 4) if isinstance(selected_count, int) and isinstance(denom, int) and denom > 0 else "unknown"))
    return {
        "mode": "scenario",
        "base_ref": None,
        "changed_paths": [],
        "matched_rules": [],
        "docs_exempt_paths": [],
        "unknown_paths": [],
        "selected_files": [],
        "extra_lanes": [],
        "escalated_to": None,
        "escalation_reasons": [],
        "docs_only": False,
        "no_changes": False,
        "selected_count": selected_count if selected_count is not None else "unknown",
        "full_denominator": self_denom if self_denom is not None else (denom if denom is not None else "unknown"),
        "full_denominator_source": "self" if self_denom is not None else denom_src,
        "selected_ratio": ratio,
        "excluded_nodes": excluded,
        "selection_complete": selection_complete,
        "measurable": measurable,
        "complete": complete,
    }


def _summary_workers(args: argparse.Namespace, ordered_steps: list[dict]) -> int | str:
    if args.scenario in ("full", "handback") or (
        args.scenario == "affected" and getattr(args, "changed", False)
        and ((getattr(args, "_affected_plan", None) or {}).get("escalated_to") in ("full", "handback"))
    ):
        return getattr(args, "workers", None) or FULL_WORKERS
    for r in ordered_steps:
        if r.get("name") == "affected" and r.get("workers_configured") is not None:
            return r["workers_configured"]
    if args.scenario == "affected":
        plan = (getattr(args, "_affected_plan", None) if getattr(args, "changed", False)
                else getattr(args, "_manual_plan", None)) or {}
        sel = list(plan.get("selected_files") or [])
        if sel:
            return _resolve_affected_workers(sel, getattr(args, "workers", None))
    return getattr(args, "workers", None) or "auto"


def _budget_delta(base: str | None) -> dict:
    try:
        from budget_report import ActiveReviewError, step_review_lines, verification_delta

        try:
            delta = verification_delta(REPO, base)
        except ActiveReviewError as exc:
            reason = str(exc)
            print(f"[预算] 分步台账无效，{reason}", flush=True)
            return {"status": "active_review_error", "reason": reason}
    except Exception as exc:  # 计量不可用时，验证仍按自身结果退出。
        reason = f"{type(exc).__name__}: {exc}"
        print(f"[预算] 不可用，{reason}", flush=True)
        return {"status": "unavailable", "reason": reason}
    print(f"[预算] 增 {delta['G']}，退 {delta['X']}，净 {delta['net']:+d}，搬移 {delta['relocated']}，"
          f"{delta['base']} → {delta['to']}", flush=True)
    if base is not None:
        print("  [范围] --changed --base 的选例截至 HEAD，预算计量截至当前工作树。", flush=True)
    changes = sorted(delta["files"].items(), key=lambda item: (-item[1]["G"], -item[1]["X"]))
    for path, row in changes[:3]:
        if row["G"] or row["X"] or row["relocated"]:
            print(f"  extensions/{path}  +{row['G']} -{row['X']}，搬移 {row['relocated']}", flush=True)
    if delta["G"] and not delta["X"]:
        print("  [复核] 本次有新增且旧内容退出为零，核新增职责的消费者与既有实现。", flush=True)
    elif delta["G"] or delta["X"]:
        print("  [复核] 核主要增退是否对应职责变化与旧路径退出。", flush=True)
    if "review" in delta:
        for line in step_review_lines(delta["review"]):
            print(f"  [步骤] {line}", flush=True)
    return delta


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="离线验证的固定入口")
    sub = parser.add_subparsers(dest="scenario", required=True)
    affected = sub.add_parser("affected")
    affected.add_argument("targets", nargs="*")
    affected.add_argument("--changed", action="store_true", help="从 Git 变更自动选例")
    affected.add_argument("--base", dest="base", help="与 --changed 合用：取 <ref> 到 HEAD 的变更")
    affected.add_argument("-k", dest="keyword")
    affected.add_argument("--workers", type=int, default=None, help="覆盖定向或升级全量时的 pytest worker 数")
    affected.add_argument("--repeat-reason", help="记录手选复验的具体理由")
    affected.add_argument("--lane", action="append", dest="lanes", choices=MANUAL_LANE_CHOICES, default=[],
                          help="手选附加离线通道（可重复：failure-modes / assembly / cli-tests / cases / compileall / validate-clis / node-check）")
    full_p = sub.add_parser("full")
    full_p.add_argument("--workers", type=int, default=None, help="覆盖默认 worker 数（如内存紧张时传 --workers 2）")
    for name in ("failure-modes", "handback", "cases", "assembly"):
        sp = sub.add_parser(name)
        if name == "handback":
            sp.add_argument("--workers", type=int, default=None, help="覆盖全量 pytest worker 数；<=2 时通道顺序执行以控内存")
    rep = sub.add_parser("report")
    rep.add_argument("run_a")
    rep.add_argument("run_b")
    rep.add_argument("--coverage-map", dest="coverage_map", default=None, help="已核类拆分映射 JSON 文件路径")
    rep.add_argument("--json", action="store_true", dest="as_json")

    args = parser.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8")

    if args.scenario == "report":
        cmap = None
        if args.coverage_map:
            cmap = json.loads(Path(args.coverage_map).read_text(encoding="utf-8"))
        diff = compare_runs(args.run_a, args.run_b, coverage_map=cmap)
        print(json.dumps(diff, ensure_ascii=False, indent=2) if args.as_json else format_report(diff), flush=True)
        return 0

    if os.environ.get("STORY_TEST_FRAMEWORK_ROOT") is not None:
        if args.scenario == "cases":
            raise SystemExit("[verify] 正式 CLI/cases 场景不接受 STORY_TEST_FRAMEWORK_ROOT 离线覆盖变量")
        sys.path.insert(0, str(HERE))
        from design_fixture import offline_framework_override  # noqa: PLC0415
        try:
            ov = offline_framework_override()
        except RuntimeError as exc:
            raise SystemExit(f"[verify] {exc}") from exc
        if ov is not None:
            print(f"[verify] 离线候选 Framework：{ov['root']}（version={ov.get('version')}，"
                  f"source_commit={str(ov.get('source_commit') or '')[:12]}）", flush=True)

    if args.scenario == "affected":
        if args.repeat_reason is not None:
            args.repeat_reason = args.repeat_reason.strip()
            if not args.repeat_reason or args.changed:
                raise SystemExit("[verify] --repeat-reason 需要提供具体理由，只用于手选验证")
        if args.base and not args.changed:
            raise SystemExit("[verify] --base 只能与 --changed 合用")
        if args.changed and args.targets:
            raise SystemExit("[verify] affected --changed 与显式测试目标互斥，不能同时指定")
        if args.changed and getattr(args, "lanes", None):
            raise SystemExit("[verify] affected --changed 与 --lane 互斥（--changed 按影响面自动加通道）")
        if not args.changed and not args.targets and not getattr(args, "lanes", None):
            raise SystemExit("[verify] affected 需要指定测试目标或 --lane，或使用 --changed 自动选例")
        if args.workers is not None and args.workers <= 0:
            raise SystemExit("[verify] --workers 必须为正整数")
        if args.changed:
            changed_paths, renames = collect_changed_detail(args.base)
            args._affected_plan = plan_affected_changes(changed_paths, renames=renames)
        else:
            args._manual_plan = _manual_affected_plan(args)   # 找不到的测试先报，不建日志目录

    started_dt = datetime.now()
    stamp = f"{started_dt:%Y%m%d-%H%M%S}"
    if args.scenario == "affected" and not args.changed:
        stamp += f".{started_dt:%f}"
    log_dir = REPO / "output" / "verify" / f"{stamp}-{args.scenario}"
    log_dir.mkdir(parents=True, exist_ok=True)
    print(f"[verify] {args.scenario}，日志在 {log_dir.relative_to(REPO).as_posix()}", flush=True)

    with _STEP_RECORDS_LOCK:
        _STEP_RECORDS.clear()

    if args.scenario == "affected" and getattr(args, "changed", False):
        plan = args._affected_plan
        print(f"[verify] 变更 {len(plan['changed_paths'])} 个，选例 {len(plan['selected_files'])} 个文件"
              + (f"，升级至 {plan['escalated_to']}" if plan["escalated_to"] else "")
              + (f"，文档免选 {len(plan['docs_exempt_paths'])} 个" if plan["docs_exempt_paths"] else "")
              + (f"，未知路径 {len(plan['unknown_paths'])} 个" if plan["unknown_paths"] else "")
              + (f"，失效路径 {len(plan.get('invalid_paths') or [])} 个" if plan.get("invalid_paths") else ""), flush=True)
        for reason in plan.get("escalation_reasons") or []:
            print(f"  [升级原因] {reason}", flush=True)
        if plan.get("docs_only"):
            print("  [免选依据] 仅变更维护文档，无产品或测试代码改动，本次无需执行测试。", flush=True)
        elif plan.get("no_changes"):
            print("  [免选依据] 未检测到任何变更文件。", flush=True)

    started = time.monotonic()
    budget = {"budget_delta": _budget_delta(getattr(args, "base", None))} if args.scenario in (
        "affected", "full", "handback"
    ) else {}
    blocked = False
    partial = False
    if args.scenario == "affected" and not args.changed:
        retry_history, lane_history, first_history = tee(_affected_history(exclude=log_dir), 3)
        retry = args._manual_retry = _manual_retry(args, retry_history)
        if retry["action"] == "failed_methods":
            args._manual_plan.update(selected_files=retry["targets"], extra_lanes=[])
            args.keyword = None
        elif retry["action"] == "original":
            evidence = _defer_failure_modes(retry, budget["budget_delta"].get("delivery_sha256"), lane_history)
            if evidence:
                args._manual_plan["extra_lanes"].remove("failure-modes")
                retry.update(action="deferred_lanes", deferred_lanes={"failure-modes": evidence},
                             reason=f"失效形态上次实跑通过（{evidence}）。本次先处理 pytest 失败，通过后再跑原组合。")
        if retry["action"] != "diagnosis":
            first_path = _first_path_gate(args, budget["budget_delta"], first_history)
            if first_path:
                retry.update(action="first_path", reason=first_path)
        blocked = retry["action"] in ("diagnosis", "first_path")
        partial = retry["action"] in ("failed_methods", "deferred_lanes")
        if args.repeat_reason:
            print(f"[verify] 复验理由 {args.repeat_reason}", flush=True)
        if retry["action"] == "failed_methods":
            print(f"[verify] 本次只跑 {' '.join(retry['targets'])}。依据 {retry['evidence']}。"
                  "原请求覆盖未完成。", flush=True)
        if retry["reason"]:
            print(f"[verify] {retry['reason']}", flush=True)
    lanes = [] if blocked else scenario(args)
    prep_info = {"ok": True, "wall_seconds": 0.0, "error": None, "log": None}
    results: list[tuple[str, bool, str]] = []
    exit_code = 0

    try:
        try:
            prep_started = time.monotonic()
            if not blocked:
                prepare_shared(args if args.scenario == "affected" and getattr(args, "changed", False) else args.scenario, log_dir)
            prep_info["wall_seconds"] = round(time.monotonic() - prep_started, 2)
        except BaseException as exc:  # noqa: BLE001 —— 装配守卫用 SystemExit 中止，同样要记进汇总
            if isinstance(exc, KeyboardInterrupt):
                raise
            wall_prep = round(time.monotonic() - prep_started, 2)
            err = f"{type(exc).__name__}: {exc}"
            line = f"[失败] 共享前态（准备，{wall_prep:.0f} 秒）：{err}——各通道没有执行"
            (log_dir / "共享前态.log").write_text(f"{line}\n", encoding="utf-8")
            print(line, flush=True)
            prep_info = {"ok": False, "wall_seconds": wall_prep, "error": err, "log": "共享前态.log"}
            exit_code = 1
            not_run_steps = [
                {
                    "name": getattr(group, "label", f"lane-{idx}"),
                    "lane": idx,
                    "argv": [],
                    "ok": False,
                    "exit_code": None,
                    "wall_seconds": 0.0,
                    "status": "not_run",
                    "log": None,
                    "counts": {},
                    "slowest": [],
                    "timing_file": None,
                    "slowest_classes": [],
                    "peak_rss_mb": "unknown",
                    "summary_line": "共享前态准备失败，未执行",
                }
                for idx, lane in enumerate(lanes) for group in lane
            ]
            _write_summary(log_dir, {
                "schema_version": 1,
                "run_id": log_dir.name,
                "scenario": args.scenario,
                "argv": list(argv) if argv is not None else sys.argv[1:],
                "started_at": started_dt.isoformat(timespec="seconds"),
                "finished_at": datetime.now().isoformat(timespec="seconds"),
                "wall_seconds": round(time.monotonic() - started, 2),
                "exit_code": exit_code,
                "ok": False,
                "candidate": candidate_identity(),
                **budget,
                "selection": _build_selection_block(args, log_dir, not_run_steps),
                "preparation": prep_info,
                "steps": not_run_steps,
                "resources": {
                    "workers": _summary_workers(args, not_run_steps),
                    "workers_observed": [],
                    "peak_rss_mb": "unknown",
                    "peak_rss_source": "not_run",
                },
            })
            return exit_code

        if lanes:
            eff_workers = getattr(args, "workers", None) or FULL_WORKERS
            # full（高并发 pytest）与 assembly/failure-modes 错峰执行，避免多条重通道同时叠加峰值内存导致 OOM；
            # full 本身保持满额 workers（默认 8）不降速，其余轻量/辅助通道随后并发收尾（workers<=2 时全串行）。
            if len(lanes) > 1 and (
                args.scenario == "handback"
                or (args.scenario == "affected" and getattr(args, "changed", False)
                    and (args._affected_plan.get("escalated_to") in ("full", "handback")))
            ):
                primary, secondary = lanes[0], lanes[1:]
                results = list(run_lane(primary, log_dir))
                sec_concurrency = 1 if eff_workers <= 2 else len(secondary)
                with ThreadPoolExecutor(max_workers=sec_concurrency) as pool:
                    sec_outputs = list(pool.map(lambda lane: run_lane(lane, log_dir), secondary))
                results.extend(r for lane in sec_outputs for r in lane)
            else:
                lane_concurrency = 1 if eff_workers <= 2 else len(lanes)
                with ThreadPoolExecutor(max_workers=lane_concurrency) as pool:
                    lane_outputs = list(pool.map(lambda lane: run_lane(lane, log_dir), lanes))
                results = [r for lane in lane_outputs for r in lane]
    finally:
        SHARED.clear()

    wall_total = round(time.monotonic() - started, 2)
    if all(ok for _, ok, _ in results):
        exit_code = 2 if blocked or partial else 0
    else:
        exit_code = 1

    if args.scenario == "affected" and not args.changed and not blocked:
        retry = args._manual_retry
        if retry["identity"] and retry["identity"] != _retry_identity(retry["request"]["targets"]):
            retry["identity"] = None  # 测试期间输入发生变化，本回执不能作为下一次缩小范围的依据。

    ordered_steps: list[dict] = []
    with _STEP_RECORDS_LOCK:
        for name, ok, line in results:
            rec = _STEP_RECORDS.get(name) or {
                "name": name, "argv": [], "ok": ok, "exit_code": 0 if ok else 1,
                "wall_seconds": 0.0, "status": "passed" if ok else "failed",
                "log": f"{name}.log", "counts": {}, "slowest": [], "timing_file": None,
                "slowest_classes": [], "peak_rss_mb": "unknown", "summary_line": line,
            }
            ordered_steps.append(rec)

    numeric_rss = [r["peak_rss_mb"] for r in ordered_steps if isinstance(r.get("peak_rss_mb"), (int, float))]
    peak_rss = max(numeric_rss) if numeric_rss else "unknown"
    workers_used = _summary_workers(args, ordered_steps)
    workers_observed = sorted({w for r in ordered_steps for w in (r.get("workers_observed") or [])})
    _write_summary(log_dir, {
        "schema_version": 1,
        "run_id": log_dir.name,
        "scenario": args.scenario,
        "argv": list(argv) if argv is not None else sys.argv[1:],
        "started_at": started_dt.isoformat(timespec="seconds"),
        "finished_at": datetime.now().isoformat(timespec="seconds"),
        "wall_seconds": wall_total,
        "exit_code": exit_code,
        "ok": exit_code == 0,
        "candidate": candidate_identity(),
        **budget,
        "selection": _build_selection_block(args, log_dir, ordered_steps),
        "preparation": prep_info,
        "steps": ordered_steps,
        "resources": {
            "workers": workers_used,
            "workers_observed": workers_observed,
            "peak_rss_mb": peak_rss,
            "peak_rss_source": "win32_job_object_peak_commit_mb" if numeric_rss else "unknown",
        },
    })

    if len(results) > 1:
        print(f"[verify] 汇总（墙钟 {wall_total:.0f} 秒）：", flush=True)
        for _, _, line in results:
            print(f"  {line}", flush=True)
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
