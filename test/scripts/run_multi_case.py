"""Coordinate multiple Story cases through the existing ``run_case.py`` CLI.

This is deliberately a coordination layer, not a second Story runner.  Each
case keeps the immutable run directory, worker lease, phase gates, source
transaction, interaction channel and execution evidence owned by ``run_case.py``.

Every Case gets its own temporary Git workspace, copied from the current
project: each worker owns its feature tree, Framework state, and CLI cwd.
Running inside the repository under test is not an option — a model under test
must not be able to edit the mechanism being measured.  Immutable run evidence
still lands in the suite bundle under the main repository's output directory.
"""
from __future__ import annotations

import argparse
import concurrent.futures
import ctypes
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import uuid
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

import yaml

HERE = Path(__file__).resolve().parent
TEST_ROOT = HERE.parent
#: 维护仓根：Case、脚本、运行证据（output/story）与开发源在这里
REPO_ROOT = TEST_ROOT.parent
#: 维护仓里的完整消费工程：Case 工作区从它复制，源码回灌回到它
DEMO_ROOT = REPO_ROOT / "demo"
CENTRAL_CLI_REGISTRY = REPO_ROOT / "tools" / "cli" / "config" / "clis.json"
#: 开发源：装配时装进隔离 template（含未提交的修改与新文件）
DEV_SOURCE = REPO_ROOT / "extensions"
CASES_ROOT = TEST_ROOT / "cases"
CONFIG_PATH = TEST_ROOT / "config" / "test.yaml"
CFG = yaml.safe_load(CONFIG_PATH.read_text(encoding="utf-8")) or {}
RUN_CASE = HERE / "run_case.py"
OBSERVER_BRIEF_FILE = TEST_ROOT / "OBSERVER-BRIEF.md"
OBSERVER_BRIEF_MAX_LINES = 150
STORY_CLI_PROBE_TIMEOUT_SEC = 5.0
MAX_NEUTRAL_STALL_NUDGES = 2


def _configure_console() -> None:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass


_configure_console()

sys.path.insert(0, str(HERE))
import publish_to_demo  # noqa: E402
import run_layout  # noqa: E402
from cli_config_group import (  # noqa: E402
    CLI_REGISTRY_ENV, DSH_INTERACTIVE_PATCH, load_cli_group, registry_snapshot)
#: CLI 可执行名到正式 Framework adapter ID 的映射（S10 退出私有 dsh adapter 别名）
CLI_ADAPTER_MAP = {"dsh": "deepseek-harness"}
from phase_state import ALL_PHASES, derive_phase_state, phase_rank  # noqa: E402
import end_target  # noqa: E402

CLI_CONFIGURATIONS, CLI_RETRY_POLICY = load_cli_group(CFG)


OUT_ROOT = Path(str(CFG.get("output", {}).get("dir", "output/story")))
# 被测 CLI 多久没吐字就报一声（只报警，处置由人授权）。
STALL_ALERT_SEC = int(
    ((CFG.get("cli") or {}).get("retry_policy") or {}).get("stall_alert_sec", 900))
if not OUT_ROOT.is_absolute():
    OUT_ROOT = REPO_ROOT / OUT_ROOT
SUITES_ROOT = OUT_ROOT
LEGACY_SUITES_ROOT = OUT_ROOT / "runs"
INTERACTION_INTERVAL_SEC = int(CFG.get("observation", {}).get(
    "interaction_interval_sec", 15))
AUTOMATION_INTERVAL_SEC = int(CFG.get("observation", {}).get(
    "automation_interval_sec", CFG.get("observation", {}).get("interval_sec", 120)))
START_MAX_ATTEMPTS = int(CFG.get("startup", {}).get("max_attempts", 3))
#: 维护仓的项目文档根：需求（spec）、方案（plan）、发布说明（release）与回流的需求产物
DOC_ROOT = REPO_ROOT / "doc"
#: 需求产物的回流根：起跑前从这里归档，检查点与终态回流到这里。消费运行期的 features 在各 workspace 内
FEATURES_ROOT = DOC_ROOT / "features"
#: 回流根下的维护保留目录：历轮起跑前归档的需求产物按批次存在这里，名字不能被回流占用
FEATURE_ARCHIVE_NAME = "archive"
FEATURE_ARCHIVE_TIMESTAMP_FORMAT = str(CFG.get("feature_history", {}).get(
    "timestamp_format", "%Y%m%d-%H%M%S"))

PHASE_ORDER = end_target.PHASES
VALID_START = {"intake", "story", *PHASE_ORDER}
TERMINAL_STATUS = {
    "finished", "timeout", "stopped", "stop_failed", "cli_failed",
    "worker_start_failed", "worker_lost", "source_restore_failed",
    "provider_rejected", "workspace_prepare_failed", "unexpected_human_decision",
    "gate_failed", "target_not_reached",
    "content_policy_rejected", "cli_config_exhausted",
    # 这三个在 Case 侧（run_case.TERMINAL_STATUS）本来就是终态，宿主侧此前没认：
    # 于是 Case 已经收尾、证据齐备，finalize 却判它「还活着」而拒绝回灌。
    # 双检查点让 Case 更常停在这几个态上，两边必须是同一份名单。
    "concluded_by_host", "cli_session_lost", "harness_incomplete",
}
PHASE_ACTIVE_STATUS = {"starting", "running", "stopping"}
WAITING_STATUS = "awaiting_reply"
ACTIVE_STATUS = PHASE_ACTIVE_STATUS | {WAITING_STATUS}
SAFE_CASE_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*$")
OWNED_SUITE_DIR = re.compile(
    r"(?:story-suite-[A-Za-z0-9._-]+|\d{8}-\d{6}-\d+)$")
WORKSPACE_TEMPLATE_NAME = "workspace-template"
WORKSPACES_ROOT_NAME = "workspaces"
# 工作区**按黑名单排除**，不按白名单挑（2026-09-04 改）。
#
# 白名单每加一个宿主就漏一次：首跑漏了 `.opencode/`，于是被测侧既没有 verifier
# 也没有 skill——主模型自己写了 verifier 报告与证据 JSON（`agent_id: storiesuite-verifier-stub`），
# 那一跑的 verifier 轴整个失真。仓库根现有 `.agents .cac .claude .codex .cursor scripts` 等，
# 对目标工程都是合法内容；「哪些不该在」是一份短得多、也稳定得多的清单。
#
# `node_modules` **不排除**（用户 2026-09-04 裁定）：工作区就是一个能直接跑的工程，
# 被测模型不该花两分钟装依赖——二跑实测 `npm install` 用掉 2 分钟。
# `oh_modules` 仍排除：它只在编译时要，而到 spec 为止的 Case 不编译。
WORKSPACE_EXCLUDED_DIR_NAMES = {
    ".git", "oh_modules", ".pytest_cache", "__pycache__", "build", "intermediates", ".hvigor",
}
#: 维护域的顶层目录：出现在 demo 顶层说明维护材料混进了消费工程，装配直接停，不靠复制时跳过。
MAINTENANCE_TOP_LEVEL = frozenset({".git", "output", "test", "tools", "scratch", ".bak"})
#: 按**路径**排除：真实需求、备份与编译缓存不得进被测侧（Case 的需求由播种放入；不按裸目录名排除 state/tests）。
WORKSPACE_EXCLUDED_DIRS = {
    "doc/features", ".framework-backup", "framework/harness/dist",
    "doc/catalog-staging", "doc/glossary-staging",
}
#: 按**路径**排除的本机运行锁与阶段暂存文件（防止活动锁/上次决策缓存进入模板和 Case）。
WORKSPACE_EXCLUDED_FILES = {
    "doc/usage.json.lock",
    "framework/harness/decision.json",
    "framework/harness/context.json",
    "framework/harness/init-decision.json",
    "framework/harness/init-context.json",
}
# 按**路径**排除的运行态目录：新 workspace 不能带上一轮的阶段状态、历史报告或 trace，
# 同时保留发布清单声明的占位/模板文件，避免触发 framework_integrity「缺失」。
WORKSPACE_STATEFUL_KEEP = {
    "framework/harness/state": {".gitkeep"},
    "framework/harness/reports": {".gitkeep"},
    "framework/harness/trace": {"trace.schema.json", "gap-notes.template.md"},
}
WORKSPACE_STATEFUL_DIRS = set(WORKSPACE_STATEFUL_KEEP)
#: 工作区里任何一层都不许有的目录（仓库元数据）；维护域目录只核工作区顶层
WORKSPACE_FORBIDDEN_RUNTIME_DIR_NAMES = {".git"}
#: 固定 demo 提交树之外、允许显式补充的本机运行依赖（按路径白名单，其他未跟踪/忽略文件一律不进模板）
WORKSPACE_LOCAL_RUNTIME_DEP_DIRS = (
    "framework/harness/node_modules",
    ".opencode/node_modules",
)
WORKSPACE_LOCAL_RUNTIME_DEP_FILES = (
    ".opencode/package.json",
    "framework.local.json",
)
#: 子进程清理的外层 Git 环境变量（防模板 init、adapter 播种、Case Git 或 CLI 误落到外层仓库）
INHERITED_GIT_ENV_VARS = frozenset({
    "GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR",
    "GIT_OBJECT_DIRECTORY", "GIT_ALTERNATE_OBJECT_DIRECTORIES",
})


def _clean_subprocess_env(*, ceiling: Path | None = None, drop_node_options: bool = False) -> dict[str, str]:
    env = {
        k: v for k, v in os.environ.items()
        if k.upper() not in INHERITED_GIT_ENV_VARS and (not drop_node_options or k != "NODE_OPTIONS")
    }
    if ceiling is not None:
        env["GIT_CEILING_DIRECTORIES"] = str(ceiling)
    return env


@dataclass(frozen=True)
class CasePlan:
    case_id: str
    feature: str
    start_phase: str
    end_at: dict
    interactive: bool
    phases: tuple[str, ...]
    interaction_script: tuple[dict[str, Any], ...] = ()
    supplements: tuple[dict[str, Any], ...] = ()
    #: 到目标之后还做不做第二段。空 = 普通单终点，行为与 1.9.4 之前逐字节一致。
    after_initial: str = ""

    @property
    def contains_coding(self) -> bool:
        return "coding" in self.phases

    def as_dict(self) -> dict[str, Any]:
        return {
            "case": self.case_id,
            "feature": self.feature,
            "start_phase": self.start_phase,
            "end_at": end_target.label(self.end_at),
            "interactive": self.interactive,
            "phase_scope": list(self.phases),
            "contains_coding": self.contains_coding,
            "interaction_script": list(self.interaction_script),
            "supplements": list(self.supplements),
            "after_initial": self.after_initial or None,
        }


def write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    temp.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(temp, path)


#: 工作区根的检索放行规则。工作区在系统临时目录下，而那一层可能落在某个更上层 git 仓的范围里
#: （实测：用户目录本身是 git 仓、`.gitignore` 写 `*`）——内置检索按那份规则把整个工作区当成被忽略，
#: 对已知内容返回零命中。`.ignore` 的优先级高于 `.gitignore`，根下这一份把工作区全部放行。
WORKSPACE_SEARCH_IGNORE = ".ignore"
WORKSPACE_SEARCH_RULE = "!*\n"


def _is_excluded_workspace_rel(relative: str, *, is_dir: bool) -> bool:
    parts = [p for p in relative.split("/") if p]
    if any(p.casefold() == ".git" for p in parts):
        raise SystemExit(f"[multi] 工作区拒绝指向别仓的 .git 路径: {relative}")
    dir_parts = parts if is_dir else parts[:-1]
    if any(p in WORKSPACE_EXCLUDED_DIR_NAMES for p in dir_parts):
        return True
    if any(relative == d or relative.startswith(f"{d}/") for d in WORKSPACE_EXCLUDED_DIRS):
        return True
    if not is_dir and (relative in WORKSPACE_EXCLUDED_FILES
                       or (relative.startswith("doc/.usage.json.") and relative.endswith(".tmp"))):
        return True
    return False


def _copy_pinned_demo_tree(source: Path, destination: Path, commit: str) -> list[str]:
    """从固定 demo Git 提交提取正式跟踪文件，再仅补充明示的本机运行依赖。"""
    if (source / ".git").exists():
        raise SystemExit(f"[multi] 工作区拒绝指向别仓的 .git: {source / '.git'}")
    clean_env = _clean_subprocess_env()
    meta_proc = subprocess.run(
        ["git", "-C", str(source), "rev-parse", "--show-toplevel", "--show-prefix"],
        capture_output=True, text=True, encoding="utf-8", errors="replace", env=clean_env, check=False,
    )
    meta_lines = meta_proc.stdout.splitlines()
    if meta_proc.returncode != 0 or not meta_lines:
        raise SystemExit(f"[multi] 无法定位 demo 在仓内位置与前缀: {meta_proc.stderr.strip()}")
    toplevel = Path(meta_lines[0].strip())
    prefix = (meta_lines[1].strip().strip("/") if len(meta_lines) > 1 else "")
    tree_spec = f"{commit}:{prefix}" if prefix else commit
    list_proc = subprocess.run(
        ["git", "-C", str(toplevel), "-c", "core.quotepath=off",
         "ls-tree", "-r", "--full-tree", "-z", tree_spec],
        capture_output=True, env=clean_env, check=False,
    )
    if list_proc.returncode != 0:
        raise SystemExit(
            f"[multi] 无法从固定 demo 提交 {tree_spec} 读取正式树: "
            f"{list_proc.stderr.decode('utf-8', 'replace').strip()[:400]}"
        )
    copied: list[str] = []
    copied_set: set[str] = set()
    blob_entries: list[tuple[str, str]] = []
    destination.mkdir(parents=True, exist_ok=True)
    for stateful_dir in WORKSPACE_STATEFUL_DIRS:
        if (source / stateful_dir).is_dir():
            (destination / stateful_dir).mkdir(parents=True, exist_ok=True)
    for raw_entry in list_proc.stdout.split(b"\0"):
        if not raw_entry:
            continue
        header, _, raw_path = raw_entry.partition(b"\t")
        parts = header.decode("ascii", "replace").split()
        mode = parts[0] if parts else ""
        oid = parts[2] if len(parts) >= 3 else ""
        relative = raw_path.decode("utf-8", "replace").strip("/")
        if not relative or relative == ".":
            continue
        if relative.startswith("/") or ".." in Path(relative).parts:
            raise SystemExit(f"[multi] 固定 demo 树出现越界路径: {relative}")
        if mode == "120000":
            raise SystemExit(f"[multi] 工作区拒绝软链接: {relative}")
        if mode == "160000":
            raise SystemExit(f"[multi] 工作区拒绝嵌套 gitlink/子模块: {relative}")
        if _is_excluded_workspace_rel(relative, is_dir=False):
            continue
        stateful_hit = next(
            (sdir for sdir in WORKSPACE_STATEFUL_DIRS if relative == sdir or relative.startswith(f"{sdir}/")),
            None,
        )
        if stateful_hit is not None:
            (destination / stateful_hit).mkdir(parents=True, exist_ok=True)
            rel_in_stateful = relative[len(stateful_hit) + 1:] if relative.startswith(f"{stateful_hit}/") else ""
            if not rel_in_stateful or "/" in rel_in_stateful or rel_in_stateful not in WORKSPACE_STATEFUL_KEEP[stateful_hit]:
                continue
        if not oid:
            raise SystemExit(f"[multi] 固定 demo 提交 {tree_spec} 缺少对象 OID: {relative}")
        blob_entries.append((oid, relative))
    if blob_entries:
        reader = subprocess.Popen(
            ["git", "-C", str(toplevel), "cat-file", "--batch"],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=clean_env,
        )
        assert reader.stdin is not None and reader.stdout is not None and reader.stderr is not None
        try:
            for oid, relative in blob_entries:
                reader.stdin.write(oid.encode("ascii") + b"\n")
                reader.stdin.flush()
                meta = reader.stdout.readline().decode("utf-8", "replace").strip()
                meta_parts = meta.split()
                if len(meta_parts) < 3 or meta_parts[1] != "blob":
                    raise SystemExit(f"[multi] 无法从固定 demo 提交 {tree_spec} 读取对象 {relative} ({oid}): {meta}")
                size = int(meta_parts[2])
                body = reader.stdout.read(size)
                reader.stdout.read(1)
                if len(body) != size:
                    raise SystemExit(f"[multi] 固定 demo 提交 {tree_spec} 读取对象 {relative} 字节不完整")
                target = destination / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(body)
                copied.append(relative)
                copied_set.add(relative)
        finally:
            reader.stdin.close()
            reader.wait()
            if reader.returncode != 0:
                err = reader.stderr.read().decode("utf-8", "replace").strip()[:400]
                raise SystemExit(f"[multi] 从固定 demo 提交 {tree_spec} 提取对象失败: {err}")
    # 仅补充明示的本机运行依赖白名单（未跟踪/被忽略的其他文件一律不得进入模板）
    for rel_dir in WORKSPACE_LOCAL_RUNTIME_DEP_DIRS:
        dep_src = source / rel_dir
        if not dep_src.exists():
            continue
        if dep_src.is_symlink() or dep_src.is_junction() or not dep_src.is_dir():
            raise SystemExit(f"[multi] 明示本机依赖目录非法（软链接或非目录）: {dep_src}")
        sub_copied = _copy_workspace_tree(dep_src, destination / rel_dir)
        for sub in sub_copied:
            full_rel = f"{rel_dir}/{sub}"
            if full_rel not in copied_set:
                copied.append(full_rel)
                copied_set.add(full_rel)
    for rel_file in WORKSPACE_LOCAL_RUNTIME_DEP_FILES:
        dep_src = source / rel_file
        if not dep_src.exists():
            continue
        if dep_src.is_symlink() or not dep_src.is_file():
            raise SystemExit(f"[multi] 明示本机依赖文件非法（软链接或非文件）: {dep_src}")
        if rel_file not in copied_set:
            target = destination / rel_file
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(dep_src, target)
            copied.append(rel_file)
            copied_set.add(rel_file)
    return copied


def _copy_workspace_tree(source: Path, destination: Path, *, commit: str | None = None) -> list[str]:
    """把消费工程树复制进 Case 工作区；给定 commit 时从固定 Git 提交树提取并仅补明示本机依赖。"""
    if commit is not None:
        return _copy_pinned_demo_tree(source, destination, commit)
    copied: list[str] = []

    def visit(current: Path, target: Path) -> None:
        target.mkdir(parents=True, exist_ok=True)
        for child in sorted(current.iterdir(), key=lambda item: item.name):
            if child.is_symlink() or child.is_junction():
                raise SystemExit(f"[multi] 工作区拒绝软链接或目录联接: {child}")
            if child.is_file() and child.name.casefold() == ".git":
                raise SystemExit(f"[multi] 工作区拒绝指向别仓的 .git 文件: {child}")
            if child.is_dir() and child.name in WORKSPACE_EXCLUDED_DIR_NAMES:
                continue
            relative = child.relative_to(source).as_posix()
            if child.is_dir() and relative in WORKSPACE_EXCLUDED_DIRS:
                continue
            if child.is_file() and (relative in WORKSPACE_EXCLUDED_FILES
                                    or (relative.startswith("doc/.usage.json.") and relative.endswith(".tmp"))):
                continue
            if child.is_dir() and relative in WORKSPACE_STATEFUL_DIRS:
                # 目录本身要建（发布清单声明它存在），历史运行内容不带过来，只留发布清单声明的占位/模板文件
                keep_names = WORKSPACE_STATEFUL_KEEP[relative]
                keep_target = target / child.name
                keep_target.mkdir(parents=True, exist_ok=True)
                for keeper in sorted(child.iterdir(), key=lambda item: item.name):
                    if keeper.is_file() and not keeper.is_symlink() and keeper.name in keep_names:
                        shutil.copy2(keeper, keep_target / keeper.name)
                        copied.append(keeper.relative_to(source).as_posix())
                continue
            if child.is_dir():
                visit(child, target / child.name)
            else:
                destination = target / child.name
                destination.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(child, destination)
                copied.append(relative)

    visit(source, destination)
    return copied


def _dirty_matches_offline_framework_override(dirty: list[str]) -> bool:
    """检查 demo 未提交改动是否全部位于 demo/framework/ 且与已核的离线候选完全同源。"""
    if not dirty:
        return True
    try:
        from design_fixture import offline_framework_override  # noqa: PLC0415
        ov = offline_framework_override()
    except RuntimeError:
        return False
    if ov is None:
        return False
    ov_root: Path = ov["root"]
    manifest = json.loads((ov_root / "RELEASE-MANIFEST.json").read_text(encoding="utf-8"))
    allowed = {f["path"] for f in manifest["files"]} | {"RELEASE-MANIFEST.json", "RELEASE-MANIFEST.sha256"}
    for line in dirty:
        raw_p = line[3:].strip() if len(line) > 3 else line.strip()
        if " -> " in raw_p:
            return False
        rel = raw_p.strip('"').replace("\\", "/")
        if rel.startswith("demo/"):
            rel = rel[len("demo/"):]
        if not rel.startswith("framework/"):
            return False
        sub = rel[len("framework/"):]
        if sub not in allowed:
            return False
        demo_f = DEMO_ROOT / rel
        ov_f = ov_root / sub
        if not demo_f.is_file() or not ov_f.is_file() or demo_f.read_bytes() != ov_f.read_bytes():
            return False
    return True


def demo_check(*, allow_candidate_framework_dirty: bool = False) -> str:
    """demo 是发布基线：顶层不许有维护目录、不存需求产物，非忽略的 git 状态必须干净，git 查询要成功。返回当前提交。"""
    drift = sorted(p.name for p in DEMO_ROOT.iterdir() if p.is_dir() and p.name in MAINTENANCE_TOP_LEVEL)
    if drift:
        raise SystemExit(f"[multi] demo 顶层出现维护目录 {drift}：维护材料混进了消费工程，先挪回维护域")
    if (DEMO_ROOT / "doc" / "features").exists():
        raise SystemExit(f"[multi] demo/doc/features 存在，发布基线不干净：需求产物的回流根是维护仓的 "
                         f"{FEATURES_ROOT}，demo 不保存产物；它被 git 忽略，git 状态看不出来，装配停止")
    try:
        dirty = publish_to_demo.git_dirty(DEMO_ROOT)
    except publish_to_demo.InputError as exc:
        raise SystemExit(f"[multi] demo 的 git 状态查不出，不装配：{exc}") from exc
    if dirty and not (allow_candidate_framework_dirty and _dirty_matches_offline_framework_override(dirty)):
        raise SystemExit("[multi] demo 有没提交的改动，不装配（先核对、提交或处理）：" + "；".join(dirty[:10]))
    if (DEMO_ROOT / ".git").exists():
        raise SystemExit(f"[multi] demo 根出现 .git（维护/外仓指针混入消费工程）: {DEMO_ROOT / '.git'}")
    head = subprocess.run(
        ["git", "-C", str(DEMO_ROOT), "rev-parse", "HEAD"],
        capture_output=True, text=True, env=_clean_subprocess_env(),
    )
    if head.returncode != 0 or not head.stdout.strip():
        raise SystemExit(f"[multi] demo 的 git 提交查不出，不装配：{head.stderr.strip()}")
    return head.stdout.strip()


def _is_formal_repo_demo() -> bool:
    """判断当前 DEMO_ROOT 是否指向仓内正式 demo（正式模板严格核对，不回退合成安装或覆盖修复）。"""
    return DEMO_ROOT.resolve() == (REPO_ROOT / "demo").resolve()


def _files_equal_text_lf_or_binary(a: Path, b: Path) -> bool:
    """文本文件按 CRLF→LF 规范化后同源比较；含 NUL 字节或非 UTF-8 的非文本文件保留原字节校验。"""
    ba, bb = a.read_bytes(), b.read_bytes()
    if ba == bb:
        return True
    if b"\x00" in ba or b"\x00" in bb:
        return False
    try:
        return ba.decode("utf-8").replace("\r\n", "\n") == bb.decode("utf-8").replace("\r\n", "\n")
    except UnicodeDecodeError:
        return False


def _compare_tree_subset(src_root: Path, dst_root: Path, prefixes: tuple[str, ...]) -> None:
    """按文本 LF 归一化 / 二进制精确比对两棵树指定前缀下的全部文件，不一致即终止。"""
    src_files = {r for r in publish_to_demo.enumerate_source(src_root) if r.startswith(prefixes)}
    dst_files = {r for r in publish_to_demo.enumerate_source(dst_root) if r.startswith(prefixes)}
    if src_files != dst_files:
        raise SystemExit(
            f"[multi] 离线模板目标自有目录 {prefixes} 与源不一致："
            f"多出 {sorted(dst_files - src_files)[:5]}、缺少 {sorted(src_files - dst_files)[:5]}"
        )
    diff = [r for r in sorted(src_files) if not _files_equal_text_lf_or_binary(src_root / r, dst_root / r)]
    if diff:
        raise SystemExit(f"[multi] 离线模板目标自有内容与源不同：{diff[:5]}")


def _offline_reinstall_dev_source(template: Path, demo_ext: Path, dev_pkg_file: Path, dev_base: Path) -> dict[str, Any]:
    """离线测试专用的开发源原生重装：保全 knowledge/ 与 adapters/ 及自定选择，卸载旧 devops 后重装开发源并复原。"""
    installed = template / "doc" / "extensions"
    host_file = installed / "manifest.yaml"
    host_doc = yaml.safe_load(host_file.read_text(encoding="utf-8")) or {}
    orig_devops = (host_doc.get("plugins") or {}).get("devops") or {}
    orig_enabled = orig_devops.get("enabled", True)
    orig_bindings = dict(orig_devops.get("bindings") or {})
    orig_overrides = dict(orig_devops.get("binding_overrides") or {})

    tpl_harness = template / "framework" / "harness"
    ts_reg = str(tpl_harness / "node_modules" / "ts-node" / "register" / "transpile-only")
    clean_env = _clean_subprocess_env(ceiling=template.parent, drop_node_options=True)

    uninst = subprocess.run(
        ["node", "-r", ts_reg, "scripts/extension.ts", "uninstall", "devops", "--project-root", str(template), "--json"],
        cwd=str(tpl_harness), env=clean_env, capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    if uninst.returncode != 0:
        raise SystemExit(f"[multi] 离线重装卸载旧 devops 失败（退出 {uninst.returncode}）：{(uninst.stdout + uninst.stderr).strip()[:600]}")

    devops_dir = installed / "devops"
    backup_dir = template.parent / f".offline-devops-bak-{uuid.uuid4().hex[:8]}"
    pkg_rel_set = set(publish_to_demo.enumerate_source(DEV_SOURCE / "devops"))
    try:
        if devops_dir.exists():
            shutil.move(str(devops_dir), str(backup_dir))
        res = publish_to_demo.install_extension(DEV_SOURCE, template)
        if res.status != "installed" or res.problems:
            raise SystemExit(f"[multi] 离线原生重装开发源失败（{res.status}）：{'；'.join(res.problems[:5])}")
        for owned in ("knowledge", "adapters"):
            src_owned = backup_dir / owned
            if not src_owned.is_dir():
                continue
            for rel_f in publish_to_demo.enumerate_source(src_owned):
                pkg_rel = f"{owned}/{rel_f}"
                if pkg_rel in pkg_rel_set:
                    raise SystemExit(f"[multi] 离线恢复目标自有文件与发行包路径冲突：{pkg_rel}")
                dst_f = devops_dir / owned / rel_f
                dst_f.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src_owned / rel_f, dst_f)
    finally:
        if backup_dir.exists():
            shutil.rmtree(backup_dir, ignore_errors=True)

    new_pkg = yaml.safe_load((devops_dir / "manifest.yaml").read_text(encoding="utf-8")) or {}
    new_bindings = new_pkg.get("bindings") or {}
    for b_id, ov in orig_overrides.items():
        if b_id in new_bindings and isinstance(ov, dict) and ov.get("at"):
            cmd = ["node", "-r", ts_reg, "scripts/extension.ts", "enable", "devops", b_id,
                   "--at", str(ov["at"]), "--project-root", str(template), "--json"]
            if ov.get("phase"):
                cmd.extend(["--phase", str(ov["phase"])])
            r_ov = subprocess.run(cmd, cwd=str(tpl_harness), env=clean_env, capture_output=True, text=True, encoding="utf-8", errors="replace")
            if r_ov.returncode != 0:
                raise SystemExit(f"[multi] 离线恢复绑定覆盖 {b_id} 失败：{(r_ov.stdout + r_ov.stderr).strip()[:400]}")
    for b_id, b_val in orig_bindings.items():
        if b_id in new_bindings and b_val is False:
            r_dis = subprocess.run(
                ["node", "-r", ts_reg, "scripts/extension.ts", "disable", "devops", b_id,
                 "--project-root", str(template), "--json"],
                cwd=str(tpl_harness), env=clean_env, capture_output=True, text=True, encoding="utf-8", errors="replace",
            )
            if r_dis.returncode != 0:
                raise SystemExit(f"[multi] 离线恢复停用绑定 {b_id} 失败：{(r_dis.stdout + r_dis.stderr).strip()[:400]}")
    if orig_enabled is False:
        r_off = subprocess.run(
            ["node", "-r", ts_reg, "scripts/extension.ts", "disable", "devops", "--project-root", str(template), "--json"],
            cwd=str(tpl_harness), env=clean_env, capture_output=True, text=True, encoding="utf-8", errors="replace",
        )
        if r_off.returncode != 0:
            raise SystemExit(f"[multi] 离线恢复停用插件失败：{(r_off.stdout + r_off.stderr).strip()[:400]}")

    tpl_base = devops_dir / "base"
    pkg_file = devops_dir / "manifest.yaml"
    if not _files_equal_text_lf_or_binary(dev_pkg_file, pkg_file):
        raise SystemExit("[multi] 离线重装后 template devops/manifest.yaml 与开发源不同源")
    _compare_tree_subset(DEV_SOURCE / "devops", devops_dir, ("base/",))
    _compare_tree_subset(demo_ext / "devops", devops_dir, ("knowledge/", "adapters/"))

    ps_tpl = subprocess.run(
        ["node", "-r", ts_reg, "scripts/extension.ts", "prepare-skill", "--plugin", "devops", "--skill", "story",
         "--project-root", str(template), "--json"],
        cwd=str(tpl_harness), env=clean_env, capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    if ps_tpl.returncode != 0:
        raise SystemExit(f"[multi] 离线重装后 prepare-skill 失败（退出 {ps_tpl.returncode}）：{(ps_tpl.stdout + ps_tpl.stderr).strip()[:600]}")
    tpl_entries = tpl_base / "skills" / "story-adaptation" / "scripts" / "entries.mjs"
    chk_tpl = subprocess.run(["node", str(tpl_entries), "--project-root", str(template), "--action", "check"],
                             cwd=str(template), env=clean_env, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if chk_tpl.returncode != 0:
        raise SystemExit(f"[multi] 离线重装后 entries --action check 失败（退出 {chk_tpl.returncode}）：{(chk_tpl.stdout + chk_tpl.stderr).strip()[:600]}")
    tpl_scan = tpl_base / "skills" / "story-adaptation" / "scripts" / "adapt-scan.mjs"
    st_tpl = subprocess.run(["node", str(tpl_scan), "--status", "--target", str(template)],
                            cwd=str(template), env=clean_env, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if st_tpl.returncode not in (0, 1) or not st_tpl.stdout.strip().startswith("{"):
        raise SystemExit(f"[multi] 离线重装后 adapt-scan --status 异常：{(st_tpl.stdout + st_tpl.stderr).strip()[:600]}")
    st_tpl_doc = json.loads(st_tpl.stdout)
    if st_tpl_doc.get("error"):
        raise SystemExit(f"[multi] 离线重装后 adapt-scan --status 报错：{st_tpl_doc.get('error')}")

    demo_files = {r for r in publish_to_demo.enumerate_source(demo_ext) if not r.startswith(("devops/.adapt/", ".adapt/"))}
    tpl_files = {r for r in publish_to_demo.enumerate_source(installed) if not r.startswith(("devops/.adapt/", ".adapt/"))}
    demo_equal = (demo_files == tpl_files and all(_files_equal_text_lf_or_binary(demo_ext / r, installed / r) for r in demo_files))
    st_target = st_tpl_doc.get("target") or {}
    pkg_version = str(new_pkg.get("version") or "")
    return {
        "mode": "offline_dev_source_reinstall",
        "status": "installed_offline_dev_source",
        "source_version": pkg_version,
        "adapted_for": str(st_target.get("adapted_for") or ""),
        "reviewed_knowledge_digest": str(st_target.get("reviewed_knowledge_digest") or ""),
        "adaptation_complete": bool(st_tpl_doc.get("adaptation_complete") is True),
        "pending_reasons": list(st_tpl_doc.get("pending_reasons") or []),
        "comparison_mode": "text_lf_normalized_binary_exact",
        "base_examples_cleaned": True, "base_examples_absent": True,
        "demo_template_equal": demo_equal,
        "base_matches_dev_source": True,
        "target_owned_matches_demo": True,
        "install_receipt": res.install_receipt,
    }


def install_dev_source(template: Path, *, strict: bool | None = None, offline_dev_source: bool = False) -> dict[str, Any]:
    """核验 template 消费的是已提交且与开发源同源的 2.0 demo 候选（正式模式），或在显式离线开发源模式下走原生重装。"""
    if offline_dev_source and strict is True:
        raise SystemExit("[multi] 正式严格模式禁止启用 offline_dev_source")
    strict_mode = False if offline_dev_source else (_is_formal_repo_demo() if strict is None else strict)
    installed = template / "doc" / "extensions"
    demo_ext = DEMO_ROOT / "doc" / "extensions"
    host_file = installed / "manifest.yaml"
    pkg_file = installed / "devops" / "manifest.yaml"
    biz_manifest = installed / "devops" / "knowledge" / "manifest.yaml"
    tpl_base = installed / "devops" / "base"
    # 严格校验 2.0 联合切换布局，拒绝仅旧布局与新旧混搭（已退出旧 compose_extension_files 合成安装分支）
    legacy_forbidden = [
        installed / "base",
        installed / "adaptation.yaml",
        installed / "knowledge",
        installed / "devops" / "adaptation.yaml",
        installed / "devops" / "knowledge-review.md",
        tpl_base / "package-manifest.yaml",
        tpl_base / "examples",
        tpl_base / ".gitignore",
    ]
    found_legacy = [p.relative_to(installed).as_posix() for p in legacy_forbidden if p.exists()]
    if found_legacy:
        raise SystemExit(f"[multi] 正式 2.0 候选拒绝旧布局或新旧混搭残留：{found_legacy}")
    if not host_file.is_file():
        raise SystemExit(f"[multi] 正式 2.0 候选缺少 host 根清单：{host_file}")
    host_doc = yaml.safe_load(host_file.read_text(encoding="utf-8")) or {}
    host_devops = (host_doc.get("plugins") or {}).get("devops") or {}
    if str(host_doc.get("schema_version") or "") != "2.0" or host_doc.get("kind") != "host" or host_devops.get("enabled") is not True:
        raise SystemExit(f"[multi] 正式 2.0 候选 host 根清单登记异常（须 schema_version=2.0, kind=host, plugins.devops.enabled=true）：{host_file}")
    if not pkg_file.is_file():
        raise SystemExit(f"[multi] 正式 2.0 候选缺少插件清单 devops/manifest.yaml（拒绝回退旧布局或合成安装）：{pkg_file}")
    if not tpl_base.is_dir():
        raise SystemExit(f"[multi] 正式 2.0 候选缺少 devops/base 目录：{tpl_base}")
    if not biz_manifest.is_file():
        raise SystemExit(f"[multi] 正式 2.0 候选缺少业务知识清单与游标 devops/knowledge/manifest.yaml（拒绝回退合成安装）：{biz_manifest}")
    if not demo_ext.is_dir():
        raise SystemExit(f"[multi] 正式候选缺少 demo 扩展目录：{demo_ext}")
    dev_pkg_file = DEV_SOURCE / "devops" / "manifest.yaml"
    dev_base = DEV_SOURCE / "devops" / "base"
    if not dev_pkg_file.is_file() or not dev_base.is_dir():
        raise SystemExit(f"[multi] 开发源缺少 2.0 插件 manifest.yaml 或 devops/base：{DEV_SOURCE}")
    if offline_dev_source and not strict_mode:
        return _offline_reinstall_dev_source(template, demo_ext, dev_pkg_file, dev_base)
    if not _files_equal_text_lf_or_binary(dev_pkg_file, pkg_file):
        raise SystemExit("[multi] demo/template 的 devops/manifest.yaml 与开发源不同源（禁止静默替换，先同步 demo）")
    pkg_version = str((yaml.safe_load(pkg_file.read_text(encoding="utf-8")) or {}).get("version") or "")
    # 1) 核 template/doc/extensions 与已提交 demo/doc/extensions 同源（文本 LF 规范化、非文本原字节；排除本机 .adapt/ 运行态）
    demo_files = {r for r in publish_to_demo.enumerate_source(demo_ext) if not r.startswith(("devops/.adapt/", ".adapt/"))}
    tpl_files = {r for r in publish_to_demo.enumerate_source(installed) if not r.startswith(("devops/.adapt/", ".adapt/"))}
    if demo_files != tpl_files:
        raise SystemExit(f"[multi] template 与 demo/doc/extensions 文件集不同：多出 {sorted(tpl_files - demo_files)[:5]}、"
                         f"缺少 {sorted(demo_files - tpl_files)[:5]}")
    demo_diff = [rel for rel in sorted(demo_files) if not _files_equal_text_lf_or_binary(demo_ext / rel, installed / rel)]
    if demo_diff:
        raise SystemExit(f"[multi] template 与 demo/doc/extensions 内容不同（文本按 LF 规范化、非文本按原字节）：{demo_diff[:5]}")
    # 2) 核 template/doc/extensions/devops/base 与开发源 extensions/devops/base 同源
    dev_rel = set(publish_to_demo.enumerate_source(dev_base))
    tpl_base_rel = set(publish_to_demo.enumerate_source(tpl_base))
    if dev_rel != tpl_base_rel:
        raise SystemExit(f"[multi] demo/template 的 devops/base 与开发源不同源（禁止静默替换，先同步 demo）："
                         f"多出 {sorted(tpl_base_rel - dev_rel)[:5]}、缺少 {sorted(dev_rel - tpl_base_rel)[:5]}")
    base_diff = [rel for rel in sorted(dev_rel) if not _files_equal_text_lf_or_binary(dev_base / rel, tpl_base / rel)]
    if base_diff:
        raise SystemExit(f"[multi] demo/template 的 devops/base 与开发源内容不同（禁止静默替换，先同步 demo）：{base_diff[:5]}")
    # 3) 在 demo 上执行完整 adapt-scan.mjs --check，在干净 template 上执行 prepare-skill、--status（唯一完成真源 adaptation_complete）与 entries --action check
    clean_env = _clean_subprocess_env()
    demo_scan = demo_ext / "devops" / "base" / "skills" / "story-adaptation" / "scripts" / "adapt-scan.mjs"
    chk_demo = subprocess.run(["node", str(demo_scan), "--check"], cwd=str(DEMO_ROOT), env=clean_env,
                              capture_output=True, text=True, encoding="utf-8", errors="replace")
    if chk_demo.returncode != 0:
        raise SystemExit(f"[multi] demo 扩展核对失败（adapt-scan --check 退出 {chk_demo.returncode}）："
                         f"{(chk_demo.stdout + chk_demo.stderr).strip()[:600]}")
    tpl_harness = template / "framework" / "harness"
    ts_reg = str(tpl_harness / "node_modules" / "ts-node" / "register" / "transpile-only")
    ps_tpl = subprocess.run(
        ["node", "-r", ts_reg, "scripts/extension.ts", "prepare-skill", "--plugin", "devops", "--skill", "story",
         "--project-root", str(template), "--json"],
        cwd=str(tpl_harness), env=clean_env, capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    if ps_tpl.returncode != 0:
        raise SystemExit(f"[multi] template 2.0 本机激活准备失败（prepare-skill 退出 {ps_tpl.returncode}）："
                         f"{(ps_tpl.stdout + ps_tpl.stderr).strip()[:600]}")
    tpl_scan = tpl_base / "skills" / "story-adaptation" / "scripts" / "adapt-scan.mjs"
    st_tpl = subprocess.run(["node", str(tpl_scan), "--status", "--target", str(template)],
                            cwd=str(template), env=clean_env, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if st_tpl.returncode != 0:
        raise SystemExit(f"[multi] template 洁净态 --status 失败：{(st_tpl.stdout + st_tpl.stderr).strip()[:600]}")
    st_tpl_doc = json.loads(st_tpl.stdout)
    if st_tpl_doc.get("adaptation_complete") is not True:
        raise SystemExit(f"[multi] template 洁净态未达已适配（产品 adaptation_complete!=true，缺项={st_tpl_doc.get('pending_reasons')}）：{st_tpl.stdout[:600]}")
    tpl_entries = tpl_base / "skills" / "story-adaptation" / "scripts" / "entries.mjs"
    chk_tpl = subprocess.run(["node", str(tpl_entries), "--project-root", str(template), "--action", "check"],
                             cwd=str(template), env=clean_env, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if chk_tpl.returncode != 0:
        raise SystemExit(f"[multi] template 宿主入口核对失败（entries --action check 退出 {chk_tpl.returncode}）："
                         f"{(chk_tpl.stdout + chk_tpl.stderr).strip()[:600]}")
    st_target = st_tpl_doc.get("target") or {}
    return {
        "status": "verified_demo_candidate", "source_version": pkg_version,
        "adapted_for": str(st_target.get("adapted_for") or ""),
        "reviewed_knowledge_digest": str(st_target.get("reviewed_knowledge_digest") or ""),
        "comparison_mode": "text_lf_normalized_binary_exact",
        "base_examples_cleaned": True, "base_examples_absent": True,
        "demo_template_equal": True, "base_matches_dev_source": True, "changed": 0,
    }


#: 本轮被测 Framework 组合的固定输入：发布提交里的 framework 子树、树 OID、相对它的本地宿主补丁、须纳入物化的 adapter。
#: 它只指定 template 装哪一版，不是 Framework 版本真源；demo 的接入仍按 doc/release/维护操作.md §5。
FRAMEWORK_UNDER_TEST = TEST_ROOT / "config" / "framework-under-test.json"
#: 换 Framework 发布树时留下的消费侧运行态（依赖、锁文件、运行报告与状态）；其余旧文件连同旧本地定制一律移除，由补丁重加
FRAMEWORK_RUNTIME_KEEP = ("harness/node_modules/", "harness/package-lock.json", "harness/reports/", "harness/state/")


def tree_identity(root: Path) -> dict[str, Any]:
    """一棵 Extension 树的身份：按正式安装的源枚举规则逐文件取 sha256（排除受忽略的本机 .adapt/ 运行态并统一 LF 换行），再合成一个摘要。读不到的如实记。"""
    try:
        files = {
            rel: hashlib.sha256((root / rel).read_bytes().replace(b"\r\n", b"\n")).hexdigest()
            for rel in publish_to_demo.enumerate_source(root)
            if not rel.startswith(("devops/.adapt/", ".adapt/"))
        }
    except Exception as exc:  # noqa: BLE001
        return {"readable": False, "reason": str(exc)}
    digest = hashlib.sha256(json.dumps(files, sort_keys=True).encode("utf-8")).hexdigest()
    return {"readable": True, "digest": digest, "files": files}


def identity_drift(before: dict[str, Any] | None, after: dict[str, Any]) -> dict[str, Any]:
    """两次身份的差：改了、多了、少了哪几份（带前后摘要）。基线缺失或读不出标「无法核实」，不当干净。"""
    if not before or not before.get("readable") or not after.get("readable"):
        return {"verified": False, "reason": (before or {}).get("reason") or after.get("reason") or "没有起跑基线"}
    old, new = before["files"], after["files"]
    changed = [{"path": k, "before": old[k][:12], "after": new[k][:12]} for k in sorted(old) if k in new and old[k] != new[k]]
    return {"verified": True, "clean": before["digest"] == after["digest"], "changed": changed,
            "added": sorted(set(new) - set(old)), "removed": sorted(set(old) - set(new))}


def framework_identity(root: Path) -> dict[str, Any]:
    """接入的 Framework 发布身份：取发布件清单本身，读不到如实记。"""
    manifest = read_json(root / "framework" / "RELEASE-MANIFEST.json", None)
    if not isinstance(manifest, dict):
        return {"readable": False}
    return {"readable": True, **{k: manifest.get(k) for k in ("version", "source_commit", "build_id") if k in manifest}}




def _git_out(*args: str, cwd: Path = REPO_ROOT, env: dict[str, str] | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-c", "core.autocrlf=false", "-c", "core.quotepath=off", *args], cwd=str(cwd),
                          capture_output=True, env=_clean_subprocess_env() if env is None else env)


def load_framework_under_test() -> dict[str, Any]:
    """读固定输入并核它指向的发布树与补丁都在：树 OID 对不上或对象缺失即停，不退回 demo 旧版冒称被测版本。"""
    try:
        cfg = json.loads(FRAMEWORK_UNDER_TEST.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise SystemExit(f"[multi] 读不到被测 Framework 固定输入 {FRAMEWORK_UNDER_TEST}：{exc}") from exc
    missing = [k for k in ("release_commit", "framework_path", "tree_oid", "materialized_adapters")
               if not cfg.get(k)]
    if "local_patch" not in cfg:
        missing.append("local_patch")
    if missing:
        raise SystemExit(f"[multi] {FRAMEWORK_UNDER_TEST.name} 缺字段 {missing}")
    spec = f"{cfg['release_commit']}:{cfg['framework_path']}"
    tree = _git_out("rev-parse", "--verify", "--quiet", spec)
    actual = tree.stdout.decode().strip()
    if tree.returncode != 0 or actual != cfg["tree_oid"]:
        raise SystemExit(f"[multi] 被测 Framework 发布树 {spec} 在本仓{'缺失' if tree.returncode else f'是 {actual}'}，"
                         f"登记为 {cfg['tree_oid']}：先取得该固定发布提交（git fetch）或核对固定输入，不装配")
    local_patch = cfg.get("local_patch")
    if local_patch is None:
        return {**cfg, "patch_path": None, "patch_sha256": "none"}
    patch = (REPO_ROOT / str(local_patch)).resolve()
    if not patch.is_file() or not patch.is_relative_to(TEST_ROOT):
        raise SystemExit(f"[multi] 本地宿主补丁 {local_patch} 不在测试域或不存在")
    return {**cfg, "patch_path": patch, "patch_sha256": hashlib.sha256(patch.read_bytes()).hexdigest()}


def _harness_dependencies(package_json: bytes) -> dict[str, Any]:
    data = json.loads(package_json.decode("utf-8"))
    return {k: data.get(k) for k in ("dependencies", "devDependencies", "optionalDependencies")}


def _write_framework_release(framework: Path, cfg: dict[str, Any]) -> list[str]:
    """把 template 的 Framework 换成固定发布树的原始 blob：先清掉运行态以外的旧文件，再逐文件写入并按发布清单核摘要。

    返回被清掉的、旧发布清单之外的文件（旧本地定制等），供装配记录核对。
    """
    old_manifest = framework / "RELEASE-MANIFEST.json"
    old_release = ({f["path"] for f in json.loads(old_manifest.read_text(encoding="utf-8"))["files"]}
                   if old_manifest.is_file() else set()) | {"RELEASE-MANIFEST.json", "RELEASE-MANIFEST.sha256"}
    removed: list[str] = []
    for dirpath, _dirs, files in os.walk(framework, topdown=False):
        for name in files:
            rel = (Path(dirpath) / name).relative_to(framework).as_posix()
            if not rel.startswith(FRAMEWORK_RUNTIME_KEEP):
                (Path(dirpath) / name).unlink()
                if rel not in old_release:
                    removed.append(rel)
        if Path(dirpath) != framework and not os.listdir(dirpath):
            os.rmdir(dirpath)
    listing = _git_out("ls-tree", "-r", "-z", f"{cfg['release_commit']}:{cfg['framework_path']}")
    entries = []
    for record in listing.stdout.split(b"\0"):
        if record:
            meta, rel = record.split(b"\t", 1)
            entries.append((meta.split()[2].decode(), rel.decode("utf-8")))
    reader = subprocess.Popen(["git", "cat-file", "--batch"], cwd=str(REPO_ROOT),
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    written: dict[str, bytes] = {}
    for oid, rel in entries:
        reader.stdin.write(oid.encode() + b"\n")
        reader.stdin.flush()
        size = int(reader.stdout.readline().split()[2])
        body = reader.stdout.read(size)
        reader.stdout.read(1)
        (framework / rel).parent.mkdir(parents=True, exist_ok=True)
        (framework / rel).write_bytes(body)
        written[rel] = body
    reader.stdin.close()
    reader.wait()
    manifest_bytes = written.get("RELEASE-MANIFEST.json", b"")
    manifest = json.loads(manifest_bytes.decode("utf-8"))
    sidecar = written.get("RELEASE-MANIFEST.sha256", b"").decode().split()
    bad = [f["path"] for f in manifest["files"]
           if hashlib.sha256(written.get(f["path"], b"")).hexdigest() != f["sha256"]]
    if bad or not sidecar or sidecar[0] != hashlib.sha256(manifest_bytes).hexdigest():
        raise SystemExit(f"[multi] 被测 Framework 发布树与它自己的发布清单不符：{bad[:5] or 'RELEASE-MANIFEST.sha256'}")
    return removed


def install_framework_under_test(template: Path, *, strict: bool | None = None) -> dict[str, Any]:
    """核验（严格模式）或装配（非严格测试夹具）template 里的被测 Framework。

    正式候选（strict=True，即仓内 demo）只核对固定发布树 + 本地补丁 + adapter/子代理物化逐字节一致，
    任何单文件漂移均在写前直接停止并报出精确路径与原因，禁止静默覆盖修复。
    """
    strict_mode = _is_formal_repo_demo() if strict is None else strict
    cfg = load_framework_under_test()
    framework = template / "framework"
    pkg = _git_out("cat-file", "blob", f"{cfg['release_commit']}:{cfg['framework_path']}/harness/package.json")
    current = framework / "harness" / "package.json"
    if not current.is_file() or _harness_dependencies(pkg.stdout) != _harness_dependencies(current.read_bytes()):
        raise SystemExit("[multi] 被测 Framework 的 harness 依赖声明与 demo 已装的不同：先按维护环境准备装好它的依赖，不装配")
    if not (framework / "harness" / "node_modules").is_dir():
        raise SystemExit("[multi] template 没带 framework/harness/node_modules：先按维护环境准备装 harness 依赖")
    patched = (sorted(line[len("+++ b/"):] for line in cfg["patch_path"].read_text(encoding="utf-8").splitlines()
                      if line.startswith("+++ b/")) if cfg.get("patch_path") is not None else [])
    config_path = template / "framework.config.json"
    config = json.loads(config_path.read_text(encoding="utf-8"))
    adapters = list(dict.fromkeys([*config.get("materialized_adapters", []), *cfg["materialized_adapters"]]))
    # 核对 template（从已提交 demo 复制而来）的 Framework、本地补丁与受影响子代理是否与固定输入逐字节一致
    manifest_file = framework / "RELEASE-MANIFEST.json"
    sidecar_file = framework / "RELEASE-MANIFEST.sha256"
    rel_manifest_blob = _git_out("cat-file", "blob", f"{cfg['release_commit']}:{cfg['framework_path']}/RELEASE-MANIFEST.json")
    rel_sidecar_blob = _git_out("cat-file", "blob", f"{cfg['release_commit']}:{cfg['framework_path']}/RELEASE-MANIFEST.sha256")
    drift_reasons: list[str] = []
    manifest = json.loads(rel_manifest_blob.stdout.decode("utf-8"))
    if not manifest_file.is_file() or manifest_file.read_bytes() != rel_manifest_blob.stdout:
        drift_reasons.append("framework/RELEASE-MANIFEST.json 与固定发布提交不一致")
    want_manifest_sha = hashlib.sha256(rel_manifest_blob.stdout).hexdigest()
    if not sidecar_file.is_file():
        drift_reasons.append("framework/RELEASE-MANIFEST.sha256 缺失")
    else:
        got_sidecar = sidecar_file.read_bytes()
        got_tokens = got_sidecar.decode("utf-8", "replace").split()
        if got_sidecar != rel_sidecar_blob.stdout or not got_tokens or got_tokens[0] != want_manifest_sha:
            drift_reasons.append("framework/RELEASE-MANIFEST.sha256 与固定发布清单摘要不符")
    if adapters != config.get("materialized_adapters"):
        drift_reasons.append(f"framework.config.json materialized_adapters={config.get('materialized_adapters')} 未包含 {adapters}")
    if cfg.get("patch_path") is not None:
        with tempfile.TemporaryDirectory(prefix="fw-patch-check-") as ptmp:
            proot = Path(ptmp)
            for rel in patched:
                blob = _git_out("cat-file", "blob", f"{cfg['release_commit']}:{cfg['framework_path']}/{rel}")
                if blob.returncode == 0:
                    (proot / "framework" / rel).parent.mkdir(parents=True, exist_ok=True)
                    (proot / "framework" / rel).write_bytes(blob.stdout)
            proot.mkdir(parents=True, exist_ok=True)
            chk_p = _git_out("apply", "--directory=framework", str(cfg["patch_path"]), cwd=proot,
                             env=_clean_subprocess_env(ceiling=proot.parent))
            if chk_p.returncode != 0:
                drift_reasons.append(f"本地补丁无法应用到固定发布树：{chk_p.stderr.decode('utf-8', 'replace').strip()[:200]}")
            else:
                for rel in patched:
                    tf = framework / rel
                    if not tf.is_file() or tf.read_bytes() != (proot / "framework" / rel).read_bytes():
                        drift_reasons.append(f"framework/{rel} 与固定发布树+本地补丁不一致")
    patched_set = set(patched)
    expected_fw_files = {f["path"] for f in manifest["files"]} | patched_set | {"RELEASE-MANIFEST.json", "RELEASE-MANIFEST.sha256"}
    for f in manifest["files"]:
        if f["path"] in patched_set:
            continue
        tf = framework / f["path"]
        if not tf.is_file():
            drift_reasons.append(f"framework/{f['path']} 缺失")
        elif hashlib.sha256(tf.read_bytes()).hexdigest() != f["sha256"]:
            drift_reasons.append(f"framework/{f['path']} 字节摘要漂移")
    for dirpath, _dirs, files in os.walk(framework):
        for name in files:
            rel = (Path(dirpath) / name).relative_to(framework).as_posix()
            if not rel.startswith(FRAMEWORK_RUNTIME_KEEP) and rel not in expected_fw_files:
                drift_reasons.append(f"framework/{rel} 不在固定发布清单或本地补丁内")
    adapter_root = framework / "agents"
    patched_adapters = sorted({rel.split("/")[1] for rel in patched
                               if rel.startswith("agents/") and (adapter_root / rel.split("/")[1] / "adapter.yaml").is_file()})
    materialized: dict[str, str] = {}
    for name in patched_adapters:
        spec = yaml.safe_load((adapter_root / name / "adapter.yaml").read_text(encoding="utf-8"))
        sub = spec.get("subagents") or (spec.get("commands") or {}).get("subagents")
        if not sub:
            continue
        source_dir = adapter_root / name / sub["template_dir"]
        for source in sorted(p for p in source_dir.rglob("*") if p.is_file()):
            target = template / sub["target_dir"] / source.relative_to(source_dir)
            rel_t = target.relative_to(template).as_posix()
            if not target.is_file() or target.read_bytes() != source.read_bytes():
                drift_reasons.append(f"{rel_t} 与补丁模板不同源")
            else:
                materialized[rel_t] = hashlib.sha256(target.read_bytes()).hexdigest()
    if not drift_reasons:
        return {
            "mode": "verified_demo_framework",
            "release_commit": cfg["release_commit"], "tree_oid": cfg["tree_oid"],
            "version": manifest.get("version"), "source_commit": manifest.get("source_commit"),
            "built_at": manifest.get("built_at"),
            "local_patch": cfg["local_patch"], "local_patch_sha256": cfg["patch_sha256"], "patched_files": patched,
            "materialized_adapters": adapters, "subagents": materialized,
            "removed_outside_release": [], "init_run_log": None,
        }
    if strict_mode:
        raise SystemExit(
            f"[multi] 正式候选的 demo Framework 与固定发布树/补丁存在 {len(drift_reasons)} 处漂移（禁止静默覆盖修复）："
            + "；".join(drift_reasons[:10])
        )
    removed_outside_release = _write_framework_release(framework, cfg)
    if cfg.get("patch_path") is not None:
        env = _clean_subprocess_env(ceiling=template.parent)
        for action in (["--check"], []):
            applied = _git_out("apply", *action, "--directory=framework", str(cfg["patch_path"]), cwd=template, env=env)
            if applied.returncode != 0:
                raise SystemExit(f"[multi] 本地宿主补丁不适用于被测 Framework（git apply {' '.join(action)}）："
                                 f"{applied.stderr.decode('utf-8', 'replace').strip()[:800]}——修补丁或固定输入后从新 template 重建")
    if adapters != config.get("materialized_adapters"):
        config["materialized_adapters"] = adapters
        config_path.write_bytes((json.dumps(config, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
    # 原生 UPDATE 在干净进程环境里跑：既清 NODE_OPTIONS（防被判进程注入），也清外层 GIT_DIR/GIT_WORK_TREE
    clean_env = _clean_subprocess_env(ceiling=template.parent, drop_node_options=True)
    init = subprocess.run(
        ["npx", "ts-node", "scripts/init-orchestrate.ts", "--scope", "project", "--project-root", str(template),
         "--execute", "--smart-auto", "--materialized-adapters", ",".join(adapters)],
        cwd=str(framework / "harness"), capture_output=True, text=True, encoding="utf-8", errors="replace",
        shell=os.name == "nt", env=clean_env)
    run_log = re.search(r"run-log: (.+run-log\.json)", init.stdout + init.stderr)
    if init.returncode != 0:
        raise SystemExit(f"[multi] 被测 Framework 的原生 UPDATE 失败（退出 {init.returncode}）："
                         f"{run_log.group(1) if run_log else (init.stdout + init.stderr)[-800:]}")
    adapter_root = framework / "agents"
    materialized = {}
    # 补丁动过的 adapter 都核一遍：模板 → 物化产物逐字节同源（本地定制的子代理就在这里落地）
    patched_adapters = sorted({rel.split("/")[1] for rel in patched
                               if rel.startswith("agents/") and (adapter_root / rel.split("/")[1] / "adapter.yaml").is_file()})
    for name in patched_adapters:
        spec = yaml.safe_load((adapter_root / name / "adapter.yaml").read_text(encoding="utf-8"))
        sub = spec.get("subagents") or (spec.get("commands") or {}).get("subagents")
        if not sub:
            continue
        source_dir = adapter_root / name / sub["template_dir"]
        for source in sorted(p for p in source_dir.rglob("*") if p.is_file()):
            target = template / sub["target_dir"] / source.relative_to(source_dir)
            if not target.is_file() or target.read_bytes() != source.read_bytes():
                raise SystemExit(f"[multi] {name} 的子代理物化与模板不同源：{target.relative_to(template)}")
            materialized[target.relative_to(template).as_posix()] = hashlib.sha256(target.read_bytes()).hexdigest()
    manifest = json.loads((framework / "RELEASE-MANIFEST.json").read_text(encoding="utf-8"))
    return {
        "release_commit": cfg["release_commit"], "tree_oid": cfg["tree_oid"],
        "version": manifest.get("version"), "source_commit": manifest.get("source_commit"),
        "built_at": manifest.get("built_at"),
        "local_patch": cfg["local_patch"], "local_patch_sha256": cfg["patch_sha256"], "patched_files": patched,
        "materialized_adapters": adapters, "subagents": materialized,
        "removed_outside_release": sorted(removed_outside_release),
        "init_run_log": run_log.group(1) if run_log else None,
    }


def strip_local_runtime_identity(template: Path) -> list[str]:
    """剥掉 demo 本地运行态里「按工作区」的身份键，返回剥过的「文件:键」清单。

    demo 的 framework.local.json 被 git 忽略，是 demo 自己的本地运行状态；其中 agent_adapter
    记录「这个工作区上次用哪个 CLI 跑」。它随复制进新 workspace 后，起跑时的 adapter 播种
    （check-personal-setup --ensure --select-adapter）会按 adapter_conflict 拒绝写入本次 CLI——
    之前每次选中的 CLI 恰好与 demo 残留一致，冲突被掩盖。隔离工程的运行身份由播种按本次
    选择的 CLI 写入，这里只剥这一个键；DevEco 等其它本地配置原样保留。
    """
    stripped: list[str] = []
    local_path = template / "framework.local.json"
    if not local_path.is_file():
        return stripped
    local_config = read_json(local_path, {}) or {}
    changed = False
    for key in ("agent_adapter", "vision"):
        if key in local_config:
            local_config.pop(key)
            stripped.append(f"framework.local.json:{key}")
            changed = True
    if changed:
        write_json(local_path, local_config)
    return stripped


NEUTRAL_PROJECT_DIR = "wallet"
NEUTRAL_WORKSPACE_MAX_LEN = 65
FORBIDDEN_WORKSPACE_TOKENS = ("sw-story", "story-suite", "template", "auto-topup", "car-key-sharing")


def _allocate_neutral_workspace(*, exclude_parents: set[Path] = frozenset()) -> tuple[Path, Path]:
    """分配互不共父的短随机全中性工作区（`<temp_root>/<8位随机token>/wallet`，返回前强制核总长 < 65）。"""
    temp_root = Path(tempfile.gettempdir()).resolve()
    sample_len = len(str((temp_root / "00000000" / NEUTRAL_PROJECT_DIR).resolve()))
    if sample_len >= NEUTRAL_WORKSPACE_MAX_LEN:
        raise SystemExit(
            f"[multi] 系统临时根过长，无法分配 < {NEUTRAL_WORKSPACE_MAX_LEN} 字符的中性工作区"
            f"（预计 {sample_len} 字符，temp_root={temp_root}）")
    for _ in range(64):
        token = uuid.uuid4().hex[:8]
        parent = (temp_root / token).resolve()
        ws = (parent / NEUTRAL_PROJECT_DIR).resolve()
        if parent in exclude_parents or parent.exists():
            continue
        if len(str(ws)) >= NEUTRAL_WORKSPACE_MAX_LEN:
            continue
        low = str(ws).lower()
        if any(tok in low for tok in FORBIDDEN_WORKSPACE_TOKENS):
            continue
        return ws, parent
    raise SystemExit("[multi] 无法分配互不共父的短随机全中性工作区路径")


def _install_offline_framework_override(template: Path) -> dict[str, Any]:
    """离线开发源模板专用：用已核验的 `STORY_TEST_FRAMEWORK_ROOT` 候选替换 template/framework 并原生物化。"""
    from design_fixture import offline_framework_override  # noqa: PLC0415
    try:
        ov = offline_framework_override()
    except RuntimeError as exc:
        raise SystemExit(f"[multi] {exc}") from exc
    if ov is None:
        raise SystemExit("[multi] 缺少 STORY_TEST_FRAMEWORK_ROOT 离线候选")
    ov_root: Path = ov["root"]
    framework = template / "framework"
    if not (framework / "harness" / "node_modules").is_dir():
        raise SystemExit("[multi] template 没带 framework/harness/node_modules：先按维护环境准备装 harness 依赖")
    if _harness_dependencies((ov_root / "harness" / "package.json").read_bytes()) != _harness_dependencies((framework / "harness" / "package.json").read_bytes()):
        raise SystemExit("[multi] 离线候选 Framework 的 harness 依赖声明与 template 已装的不同")
    for dirpath, _dirs, files in os.walk(framework, topdown=False):
        for name in files:
            rel = (Path(dirpath) / name).relative_to(framework).as_posix()
            if not rel.startswith(FRAMEWORK_RUNTIME_KEEP):
                (Path(dirpath) / name).unlink()
        if Path(dirpath) != framework and not os.listdir(dirpath):
            os.rmdir(dirpath)
    manifest_bytes = (ov_root / "RELEASE-MANIFEST.json").read_bytes()
    manifest = json.loads(manifest_bytes.decode("utf-8"))
    for rel in ("RELEASE-MANIFEST.json", "RELEASE-MANIFEST.sha256", *(f["path"] for f in manifest["files"])):
        src = ov_root / rel
        if not src.is_file():
            raise SystemExit(f"[multi] 离线候选缺少清单文件：{rel}")
        dst = framework / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
    config_path = template / "framework.config.json"
    config = json.loads(config_path.read_text(encoding="utf-8"))
    adapters = list(dict.fromkeys([*config.get("materialized_adapters", []), "deepseek-harness"]))
    if adapters != config.get("materialized_adapters"):
        config["materialized_adapters"] = adapters
        config_path.write_bytes((json.dumps(config, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
    clean_env = _clean_subprocess_env(ceiling=template.parent, drop_node_options=True)
    init = subprocess.run(
        ["npx", "ts-node", "scripts/init-orchestrate.ts", "--scope", "project", "--project-root", str(template),
         "--execute", "--smart-auto", "--materialized-adapters", ",".join(adapters)],
        cwd=str(framework / "harness"), capture_output=True, text=True, encoding="utf-8", errors="replace",
        shell=os.name == "nt", env=clean_env,
    )
    run_log = re.search(r"run-log: (.+run-log\.json)", init.stdout + init.stderr)
    if init.returncode != 0:
        raise SystemExit(f"[multi] 离线候选 Framework 原生 UPDATE 失败（退出 {init.returncode}）："
                         f"{run_log.group(1) if run_log else (init.stdout + init.stderr)[-800:]}")
    return {
        "mode": "offline_candidate_override",
        "framework_root": str(ov_root),
        "manifest_sha256": ov["manifest_sha256"],
        "version": manifest.get("version"),
        "source_commit": manifest.get("source_commit"),
        "built_at": manifest.get("built_at"),
        "materialized_adapters": adapters,
        "init_run_log": run_log.group(1) if run_log else None,
    }


def create_workspace_template(suite_root: Path, suite_id: str, *, offline_dev_source: bool = False) -> tuple[Path, Path]:
    """建一份短路径全中性的工作区模板：demo 消费工程减去运行态，换上被测 Framework，再装上当前开发源。

    顺序固定：核 demo（结构正确、git 干净）→ 分配短随机中性目录 → 复制 → 换被测 Framework 并原生物化 → 装开发源 → 核同源 →
    核 demo 仍干净。任一步不成立即停，template 作废、不建 Case。发布基线（demo）与开发版（template）不混装。
    """
    use_offline_override = os.environ.get("STORY_TEST_FRAMEWORK_ROOT") is not None
    if use_offline_override and not offline_dev_source:
        raise SystemExit("[multi] 正式 CLI 与发布流程不接受 STORY_TEST_FRAMEWORK_ROOT 离线覆盖变量")
    demo_head = demo_check(allow_candidate_framework_dirty=use_offline_override)
    demo_dirty_before = publish_to_demo.git_dirty(DEMO_ROOT) if use_offline_override else []
    template, workspace_root = _allocate_neutral_workspace()
    if not template.is_relative_to(workspace_root):
        raise SystemExit(f"[multi] workspace template 越界: {template}")
    if workspace_root.exists():
        raise SystemExit(f"[multi] workspace template 已存在，拒绝覆盖: {template}")
    workspace_root.mkdir(parents=True, exist_ok=False)
    template.mkdir(parents=True, exist_ok=False)
    copied = _copy_workspace_tree(DEMO_ROOT, template, commit=demo_head)
    (template / WORKSPACE_SEARCH_IGNORE).write_text(WORKSPACE_SEARCH_RULE, encoding="utf-8")
    (template / "doc/features").mkdir(parents=True, exist_ok=True)
    (template / "framework/harness/state").mkdir(parents=True, exist_ok=True)
    stripped_identity = strip_local_runtime_identity(template)
    # Codex PreToolUse hooks.json（f894 起按上游 adapter.yaml 物化绝对 PROJECT_ROOT）：把 demo 根改写为 template 根，不回指仓内 demo
    codex_hooks = template / ".codex" / "hooks.json"
    if codex_hooks.is_file():
        old_root = DEMO_ROOT.resolve().as_posix()
        new_root = template.resolve().as_posix()
        raw_hooks = codex_hooks.read_text(encoding="utf-8")
        rewritten = raw_hooks.replace(old_root, new_root) if old_root in raw_hooks else re.sub(
            r'"[^"\r\n]+/demo/(framework/[^"\r\n]+)"',
            lambda m: f'"{new_root}/{m.group(1)}"',
            raw_hooks,
        )
        if rewritten != raw_hooks:
            codex_hooks.write_bytes(rewritten.encode("utf-8"))
    framework = _install_offline_framework_override(template) if use_offline_override else install_framework_under_test(template)
    installed = install_dev_source(template, offline_dev_source=offline_dev_source)
    if demo_check(allow_candidate_framework_dirty=use_offline_override) != demo_head or (
        use_offline_override and publish_to_demo.git_dirty(DEMO_ROOT) != demo_dirty_before
    ):
        raise SystemExit("[multi] 装配前后 demo 的状态变了：装配只应写 template，先查清是谁动了 demo")
    write_json(suite_root / "workspace-boundary.json", {
        "schema_version": 4,
        "assembly_mode": "offline_dev_source" if offline_dev_source else "formal_demo_candidate",
        "demo": {"head": demo_head, "source_mode": "pinned_git_tree_plus_explicit_runtime_deps"},
        "local_runtime_deps_allowlist": {
            "dirs": list(WORKSPACE_LOCAL_RUNTIME_DEP_DIRS),
            "files": list(WORKSPACE_LOCAL_RUNTIME_DEP_FILES),
        },
        "framework": framework,
        "copied": sorted(copied),
        "excluded": sorted(
            [f"{name}/**" for name in WORKSPACE_EXCLUDED_DIR_NAMES]
            + [f"{rel}/**" for rel in WORKSPACE_EXCLUDED_DIRS]
            + ["other Case inputs", "historical suite data"]),
        "installed": installed,
        "neutralized_runtime_identity": stripped_identity,
        # 被测对象的身份：发行包（含样例）、已提交 demo 安装态、装进 template 的已安装态、发布的 Framework；结束时与它比较
        "identity": {
            "dev_source": tree_identity(DEV_SOURCE),
            "distribution_package": tree_identity(DEV_SOURCE),
            "demo_installed": tree_identity(DEMO_ROOT / "doc" / "extensions"),
            "template_extension": tree_identity(template / "doc" / "extensions"),
            "framework": framework_identity(template),
        },
        "case_seeded": {},
        "created_at": now(),
    })
    return template, workspace_root


#: 需求系统快照的存放处：**suite 树之外**的独立目录。
#:
#: 真实环境里需求系统在远端，被测模型只能经对接层访问它。两次实测各暴露一层：
#: 放 workspace 根下，模型一个 `ls` 就看见；挪到 workspace 同级（suite 根下 `.systems/`），
#: 模型 `find ..` 一步又列到了全部单据。suite 树内没有藏身处——被测模型的 cwd 在
#: suite 树里，父链枚举是它的自然动作。所以快照放 `%TEMP%/sw-sys/<suite>/<case>`：
#: 与 `sw-story` 平级，从 workspace 沿父链一步、两步都碰不到；位置只由环境变量告知对接层。
REQUIREMENT_SYSTEM_SIBLING = "sw-sys"
REQUIREMENT_SYSTEM_ENV = "STORY_REQUIREMENT_SYSTEM_DIR"
#: 没有需求系统快照的 Case 用它占位——一个保证不存在的路径。
#: 不能让变量空着：空着 story.js 会落到它的默认目录，而那里装着人手跑用的单据。
#: 指向不存在的路径时 story.js 报「需求系统不可达」，正是这类 Case 本该有的样子。
NO_REQUIREMENT_SYSTEM = "(此 Case 没有需求系统)"
#: 历史落点。只用于边界检查——防的是哪天有人又把它挪回去。
LEGACY_REQUIREMENT_SYSTEM_DIR = ".requirement-system"
LEGACY_REQUIREMENT_SYSTEM_SIBLING = ".systems"


def requirement_system_path(workspace_root: Path, case_id: str) -> Path:
    """该 Case 的需求系统在哪。锚定系统临时目录，不在 suite 树内。

    目录名 = suite 名 + workspace_root 全路径短摘要：同一 suite 的 seed 与 env
    两处推导一致，不同 workspace_root（含单测夹具）互不碰撞。
    """
    return requirement_system_root(workspace_root) / case_id


def requirement_system_root(workspace_root: Path) -> Path:
    """一个 suite（同一 workspace_root）的全部需求系统快照所在的那一层。"""
    root = Path(workspace_root).resolve()
    digest = hashlib.sha256(str(root).encode("utf-8")).hexdigest()[:8]
    return Path(tempfile.gettempdir()) / REQUIREMENT_SYSTEM_SIBLING / f"{root.name}-{digest}"


def seed_requirement_system(case_id: str, workspace_root: Path) -> list[dict[str, Any]]:
    """把该 Case 的需求系统快照复制到 workspace 之外的独立位置。

    每个 Case 一套独立的系统：`archive` 会覆盖系统正文、`restore` 会回退它，
    共用一份的话两个 Case 会互相改写对方的单据，而这类互相干扰事后极难归因。
    """
    source = CASES_ROOT / case_id / "system"
    if not source.is_dir():
        return []
    destination = requirement_system_path(workspace_root, case_id)
    if destination.resolve().is_relative_to(Path(workspace_root).resolve()):
        raise SystemExit(f"[multi] 需求系统快照落进了 suite 树内: {destination}")
    seeded: list[dict[str, Any]] = []
    for path in sorted(source.rglob("*")):
        if path.is_symlink():
            raise SystemExit(f"[multi] 需求系统快照拒绝软链接: {path}")
        if not path.is_file():
            continue
        relative = path.relative_to(source)
        target = destination / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, target)
        seeded.append({
            "source": f"{case_id}/system/{relative.as_posix()}",
            "target": f"{REQUIREMENT_SYSTEM_SIBLING}/{case_id}/{relative.as_posix()}",
            "size": path.stat().st_size,
        })
    return seeded


def _case_seed_manifest(case_id: str, feature: str) -> list[dict[str, Any]]:
    source_root = CASES_ROOT / case_id / "workspace"
    if not source_root.is_dir():
        return []
    seeded: list[dict[str, Any]] = []
    for source in sorted(source_root.rglob("*")):
        if source.is_symlink():
            raise SystemExit(f"[multi] Case 输入拒绝软链接: {source}")
        if not source.is_file():
            continue
        relative = source.relative_to(source_root).as_posix()
        seeded.append({
            "source": source.relative_to(REPO_ROOT).as_posix(),
            "target": f"doc/features/{feature}/{relative}",
            "size": source.stat().st_size,
        })
    return seeded


def _verify_workspace_boundary(workspace: Path, feature: str, *, own_git: bool = False) -> dict[str, Any]:
    """`own_git`：Case 根下由 `ensure_case_git` 建的那个 `.git` 目录是唯一例外，内部不扫；
    其它位置的 `.git`、根下的 `.git` 文件或链接（指向别处的仓）照拒。模板与刚复制的 Case 不带例外。"""
    violations: list[str] = []
    symlinks: list[str] = []
    own = workspace / ".git"
    if own_git and (own.is_symlink() or own.is_junction() or not own.is_dir()):
        violations.append(".git")
    for path in workspace.rglob("*"):
        if own_git and path.is_relative_to(own):
            continue
        relative = path.relative_to(workspace).as_posix()
        if path.is_symlink():
            symlinks.append(relative)
            continue
        if path.name.casefold() in WORKSPACE_FORBIDDEN_RUNTIME_DIR_NAMES:
            violations.append(relative)
        if path.is_dir() and path.parent == workspace and path.name.casefold() in MAINTENANCE_TOP_LEVEL:
            violations.append(relative)
        # 需求系统在远端，被测侧的目录树里不该有它——放进来，模型一个 `ls`
        # 就看见了，「系统按单号拉取」这条链下一轮就可能被绕过去。
        if path.is_dir() and path.name == LEGACY_REQUIREMENT_SYSTEM_DIR:
            violations.append(relative)
    features = workspace / "doc/features"
    unexpected_features = []
    if features.is_dir():
        unexpected_features = sorted(
            child.name for child in features.iterdir()
            if child.name != feature
        )
    if symlinks or violations or unexpected_features:
        raise RuntimeError(
            "workspace 边界失败: "
            f"forbidden={violations}, symlinks={symlinks}, "
            f"other_features={unexpected_features}")
    return {
        "recursive_forbidden": violations,
        "symlinks": symlinks,
        "other_features": unexpected_features,
    }


def create_case_workspace(suite: dict[str, Any], case: dict[str, Any]) -> Path:
    """Copy the allowlisted template into one isolated, non-sibling neutral Case workspace."""
    suite_root = Path(str(suite["bundle_root"])).resolve()
    template = Path(str(suite["workspace_template"])).resolve()
    workspace_root = Path(str(suite["workspace_root"])).resolve()
    # **测量工具不许在被测对象的仓里跑。** 隔离是唯一形态（开关已退场），
    # 每个 Case 各自落在互不共父的短随机全中性目录下（<temp_root>/<8hex>/wallet），
    # 严禁与模板或兄弟案共父，严禁路径含套件或案例标识。
    temp_root = Path(tempfile.gettempdir()).resolve()
    if workspace_root.is_relative_to(REPO_ROOT):
        raise SystemExit(f"[multi] Case workspace 落在主仓里，拒绝启动: {workspace_root}")
    if not workspace_root.is_relative_to(temp_root):
        raise SystemExit(f"[multi] Case workspace 必须在系统临时目录下: {workspace_root}")
    used_parents = {template.parent, workspace_root}
    for rec in (suite.get("case_states") or {}).values():
        ws_val = rec.get("workspace")
        if ws_val:
            used_parents.add(Path(str(ws_val)).resolve().parent)
    workspace, case_parent = _allocate_neutral_workspace(exclude_parents=used_parents)
    if not workspace.is_relative_to(temp_root):
        raise SystemExit(f"[multi] Case workspace 必须在系统临时目录下: {workspace}")
    if workspace.is_relative_to(REPO_ROOT):
        raise SystemExit(f"[multi] Case workspace 落在主仓里，拒绝启动: {workspace}")
    if not template.is_dir() or not (template / "framework").is_dir():
        raise SystemExit(f"[multi] 缺少 workspace template: {template}")
    if case_parent in used_parents:
        raise SystemExit(f"[multi] Case workspace 与模板或兄弟案共父，拒绝启动: {workspace}")
    if workspace.exists():
        raise SystemExit(f"[multi] Case workspace 已存在，拒绝覆盖: {workspace}")
    case_parent.mkdir(parents=True, exist_ok=False)
    shutil.copytree(template, workspace)
    (workspace / ".tmp").mkdir(parents=True, exist_ok=True)
    ws_codex_hooks = workspace / ".codex" / "hooks.json"
    if ws_codex_hooks.is_file():
        old_tpl = template.resolve().as_posix()
        new_ws = workspace.resolve().as_posix()
        raw_ws = ws_codex_hooks.read_text(encoding="utf-8")
        if old_tpl in raw_ws:
            ws_codex_hooks.write_bytes(raw_ws.replace(old_tpl, new_ws).encode("utf-8"))
    boundary_check = _verify_workspace_boundary(workspace, str(case["feature"]))
    case["workspace"] = str(workspace)
    case["workspace_parent"] = str(case_parent)
    case["workspace_status"] = "created"
    case["case_seeded"] = _case_seed_manifest(
        str(case["case"]), str(case["feature"]))
    case["system_seeded"] = seed_requirement_system(str(case["case"]), workspace_root)
    # 备着但还没投的补料：起跑时收件箱里只有说明书，这几份要等模型开口要。
    case["supplements_pending"] = [
        item["file"] for item in (case.get("supplements") or [])
        if item.get("deliver") != "start"]
    case["supplements_delivered"] = []
    boundary_path = suite_root / "workspace-boundary.json"
    boundary = read_json(boundary_path, {}) or {}
    boundary.setdefault("case_seeded", {})[str(case["case"])] = case["case_seeded"]
    boundary.setdefault("system_seeded", {})[str(case["case"])] = case["system_seeded"]
    boundary.setdefault("supplements_pending", {})[str(case["case"])] = \
        case["supplements_pending"]
    boundary.setdefault("case_checks", {})[str(case["case"])] = boundary_check
    write_json(boundary_path, boundary)
    case_root = suite_root / "cases" / str(case["case"])
    case_root.mkdir(parents=True, exist_ok=True)
    baseline = snapshot_workspace_sources(workspace)
    case["workspace_baseline"] = str(case_root / "workspace-baseline.json")
    write_json(Path(case["workspace_baseline"]), baseline)
    # 这个 Case 起跑时的机制身份：结束时核被测模型有没有改过它
    write_json(case_root / "mechanism-baseline.json", tree_identity(workspace / "doc" / "extensions"))
    return workspace


def seed_agent_adapter(suite: dict[str, Any], case: dict[str, Any], cli_name: str) -> dict[str, Any]:
    """把本 Case 已选 CLI 对应的 adapter 写进隔离工程的个人设置，被测模型不再重新选 adapter。

    走 Framework 现有入口 `check-personal-setup --ensure --select-adapter`，只写这个隔离工程的
    `framework.local.json`，DevEco 等其它本地配置原样保留。CLI 名与已物化的同名 adapter 对得上才写；
    对不上（例如 `agent`）记缺口、不猜 generic，由被测会话按原流程处理。结果写进起跑记录。
    """
    workspace = Path(str(case["workspace"]))
    config = read_json(workspace / "framework.config.json", {}) or {}
    materialized = config.get("materialized_adapters") or []
    adapter_id = CLI_ADAPTER_MAP.get(cli_name, cli_name)
    seed: dict[str, Any] = {"cli": cli_name, "adapter": None, "expected_adapter": adapter_id, "at": now()}
    if adapter_id not in materialized or not (workspace / "framework" / "agents" / adapter_id / "adapter.yaml").is_file():
        seed.update(status="unmapped", reason=f"CLI {cli_name} 对应的 adapter {adapter_id} 未物化（已物化：{materialized}）")
    else:
        proc = subprocess.run(
            f'npx ts-node scripts/check-personal-setup.ts --json --ensure --select-adapter {adapter_id} '
            f'--project-root "{workspace}"', cwd=str(workspace / "framework" / "harness"), shell=True,
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            env=_clean_subprocess_env(ceiling=workspace.parent, drop_node_options=True), check=False)
        try:
            payload = json.loads(proc.stdout[proc.stdout.index("{"):])
        except ValueError:
            payload = {}
        active = payload.get("activeAdapter")
        seed.update(adapter=active, returncode=proc.returncode, code=payload.get("code"),
                    status="seeded" if payload.get("ok") and active == adapter_id else "failed")
        if seed["status"] == "failed":
            seed["reason"] = (proc.stderr or proc.stdout)[-800:]
    case["adapter_seed"] = seed
    boundary_path = Path(str(suite["bundle_root"])) / "workspace-boundary.json"
    boundary = read_json(boundary_path, {}) or {}
    boundary.setdefault("adapter_seed", {})[str(case["case"])] = seed
    write_json(boundary_path, boundary)
    return seed


#: Case 基线提交只用这次命令的测试身份，不读写用户的 global 配置
CASE_GIT_IDENTITY = ("-c", "user.name=story-suite", "-c", "user.email=story-suite@localhost",
                     "-c", "commit.gpgsign=false")


def _git(workspace: Path, *args: str, ceiling: bool = True) -> subprocess.CompletedProcess[str]:
    clean_env = _clean_subprocess_env(ceiling=workspace.parent if ceiling else None)
    return subprocess.run(["git", *args], cwd=str(workspace), env=clean_env, capture_output=True, text=True,
                          encoding="utf-8", errors="replace", check=False)


def _case_git_problem(workspace: Path) -> str | None:
    """Case 根是不是它自己的 Git 仓：`.git` 是根下的真目录，git 认的仓根与 gitdir 都在这里。"""
    git_dir = workspace / ".git"
    if git_dir.is_symlink() or git_dir.is_junction() or not git_dir.is_dir():
        return ".git 不是 Case 根下的真目录（文件或链接指向别处的仓）"
    proc = _git(workspace, "rev-parse", "--show-toplevel", "--absolute-git-dir")
    lines = proc.stdout.splitlines()
    if proc.returncode != 0 or len(lines) != 2:
        return f"git rev-parse 失败: {(proc.stderr or proc.stdout).strip()[-300:]}"
    if Path(lines[0]).resolve() != workspace or Path(lines[1]).resolve() != git_dir.resolve():
        return f"git 认的仓根 {lines[0]}、gitdir {lines[1]} 不是这个 Case 根"
    return None


def ensure_case_git(suite: dict[str, Any], case: dict[str, Any]) -> dict[str, Any]:
    """给 Case 根建它自己的 Git 仓和起跑基线，被测工程不再继承外层目录所在的仓。

    隔离工作区在系统临时目录下，而那里可能本身在某个仓里（实测落在用户配置仓下），
    Framework 会把那个仓的 HEAD 当源码提交。新工作区在这里 init 并提交一次；
    已建过的（续跑）只核现存身份，不重新 init 或提交，免得覆盖模型的工作。
    按消费工程自己的忽略规则提交；关键文件被忽略时如实记进 `ignored_key_files`，不强行 add。
    这里的 HEAD 只代表隔离基线，维护源身份仍是 demo 提交与 Extension 指纹。
    """
    workspace = Path(str(case["workspace"])).resolve()
    recorded = case.get("git_boundary") or {}
    result: dict[str, Any] = {"root": str(workspace), "at": now()}
    problem: str | None = None
    try:
        if recorded.get("status") == "ready":
            result = {**recorded, "verified_at": now()}
            problem = _case_git_problem(workspace)
            if problem is None and _git(workspace, "cat-file", "-e",
                                        f"{recorded['initial_head']}^{{commit}}").returncode != 0:
                problem = f"起跑基线 {recorded['initial_head']} 不在这个仓里"
        elif (workspace / ".git").exists():
            problem = "Case 根已有 .git，不是本次装配建的"
        else:
            inherited = _git(workspace, "rev-parse", "--show-toplevel", ceiling=False)
            result["inherited_toplevel"] = inherited.stdout.strip() if inherited.returncode == 0 else None
            for name, args in (("init", ("init", "-q")), ("add", ("add", "-A")),
                               ("commit", (*CASE_GIT_IDENTITY, "commit", "-q", "--no-verify",
                                           "-m", "story-suite case baseline"))):
                proc = _git(workspace, *args)
                if proc.returncode != 0:
                    problem = f"git {name} 失败: {(proc.stderr or proc.stdout).strip()[-300:]}"
                    break
            problem = problem or _case_git_problem(workspace)
            if problem is None:
                _verify_workspace_boundary(workspace, str(case["feature"]), own_git=True)
                tracked = set(_git(workspace, "ls-files", "-z").stdout.split("\0")) - {""}
                keys = ["framework.config.json", "framework/RELEASE-MANIFEST.json", "doc/extensions/",
                        *(item["target"] for item in case.get("case_seeded") or [])]
                result.update(
                    initial_head=_git(workspace, "rev-parse", "HEAD").stdout.strip(),
                    tracked_files=len(tracked),
                    ignored_key_files=[key for key in keys if not any(
                        path == key or (key.endswith("/") and path.startswith(key)) for path in tracked)])
    except (OSError, RuntimeError) as exc:
        problem = f"Case Git 边界建立失败: {exc}"
    result["status"] = "failed" if problem else "ready"
    if problem:
        result["reason"] = problem
    case["git_boundary"] = result
    boundary_path = Path(str(suite["bundle_root"])) / "workspace-boundary.json"
    boundary = read_json(boundary_path, {}) or {}
    boundary.setdefault("git_boundary", {})[str(case["case"])] = result
    write_json(boundary_path, boundary)
    return result


def _complete_current_attempt(record: dict[str, Any], *, status: str,
                              failure_kind: str, retry_action: str) -> None:
    current = record.get("current_attempt")
    for attempt in reversed(record.get("attempts") or []):
        if attempt.get("attempt") == current:
            attempt.update({
                "status": status, "failure_kind": failure_kind,
                "retry_action": retry_action, "finished_at": now(),
            })
            old_run_id = str(attempt.get("run_id") or record.get("run_id") or "")
            if record.get("isolation"):
                attempt["isolation"] = dict(record["isolation"])
            res = record.get("host_isolation_resolution")
            if isinstance(res, dict) and str(res.get("run_id") or "") == old_run_id:
                attempt["host_isolation_resolution"] = dict(res)
            return


def _resolve_case_neutral_ownership(suite: dict[str, Any], record: dict[str, Any], *,
                                    temp_root: Path | None = None,
                                    require_exists: bool = True) -> tuple[Path | None, Path | None, str | None]:
    """调用、重跑与下轮预检共用的中性工作区归属核验：核 workspace_parent 与 workspace 确为父子归属、
    直落系统临时根、非软链接、非主仓/输出根、且不与模板或兄弟案共父。"""
    t_root = (temp_root or Path(tempfile.gettempdir())).resolve()
    parent_text = str(record.get("workspace_parent") or "").strip()
    ws_text = str(record.get("workspace") or "").strip()
    if not parent_text:
        return None, None, None
    if not ws_text:
        return None, None, f"Case {record.get('case')} 登记了 workspace_parent 却缺少 workspace 归属"
    raw_parent = Path(parent_text)
    raw_ws = Path(ws_text)
    if raw_parent.is_symlink() or raw_ws.is_symlink():
        return None, None, f"拒绝软链接工作区或父目录: {raw_parent} / {raw_ws}"
    parent = raw_parent.resolve()
    ws = raw_ws.resolve()
    if ws.parent != parent:
        return None, None, f"workspace_parent（{parent}）与 Case 实际工作区（{ws}）无父子归属关系"
    if (parent.parent != t_root or parent == t_root
            or parent.is_relative_to(REPO_ROOT) or parent.is_relative_to(OUT_ROOT.resolve())):
        return None, None, f"workspace_parent 越出受控临时根: {parent}"
    tpl_text = str(suite.get("workspace_template") or "").strip()
    ws_root_text = str(suite.get("workspace_root") or "").strip()
    if tpl_text and parent == Path(tpl_text).resolve().parent:
        return None, None, f"Case workspace 与模板共父: {ws}"
    if ws_root_text and parent == Path(ws_root_text).resolve():
        return None, None, f"Case workspace 与 suite 模板父目录共父: {ws}"
    my_case = str(record.get("case") or "")
    for other_id, other in (suite.get("case_states") or {}).items():
        if other_id == my_case or not isinstance(other, dict):
            continue
        op = str(other.get("workspace_parent") or "").strip()
        if op and Path(op).resolve() == parent:
            return None, None, f"Case {my_case} 与兄弟案 {other_id} 共用父目录: {parent}"
    if require_exists and not ws.is_dir():
        return None, None, f"非法 Case workspace: {ws}"
    return ws, parent, None


def _validated_case_workspace(suite: dict[str, Any], record: dict[str, Any]) -> Path:
    """统一校验本 suite 已登记的 Case 工作区：支持互不共父的中性目录与历史 sw-story 布局，
    严禁落入主仓、严禁软链接、严禁脱离已登记受控父目录。"""
    workspace_text = str(record.get("workspace") or "").strip()
    if not workspace_text:
        raise SystemExit(f"[multi] Case 缺少已登记 workspace: {record.get('case')}")
    if str(record.get("workspace_parent") or "").strip():
        ws, _, err = _resolve_case_neutral_ownership(suite, record, require_exists=True)
        if err or ws is None:
            raise SystemExit(f"[multi] {err or f'非法 Case workspace: {workspace_text}'}")
        return ws
    raw_ws = Path(workspace_text)
    if raw_ws.is_symlink():
        raise SystemExit(f"[multi] 拒绝软链接 Case workspace: {raw_ws}")
    workspace = raw_ws.resolve()
    if not workspace.is_dir():
        raise SystemExit(f"[multi] 非法 Case workspace: {workspace}")
    if workspace.is_relative_to(REPO_ROOT):
        raise SystemExit(f"[multi] Case workspace 落在主仓里，拒绝调用: {workspace}")
    expected_root = Path(str(suite.get("workspace_root") or workspace.parent)).resolve()
    if not workspace.is_relative_to(expected_root):
        raise SystemExit(f"[multi] 非法 Case workspace: {workspace}")
    return workspace


def prepare_case_retry(suite: dict[str, Any], record: dict[str, Any]) -> None:
    """Recreate one isolated Case from the suite's immutable inputs."""
    workspace_root = Path(str(suite["workspace_root"])).resolve()
    temp_root = Path(tempfile.gettempdir()).resolve()
    parent_text = str(record.get("workspace_parent") or "").strip()
    if parent_text:
        _, old_parent, err = _resolve_case_neutral_ownership(suite, record, temp_root=temp_root, require_exists=False)
        if err or old_parent is None:
            raise RuntimeError(f"重跑归属校验失败，保留现场：{err}")
        if old_parent.exists():
            shutil.rmtree(old_parent, onexc=_clear_readonly_and_retry)
    else:
        raw_ws_text = str(record.get("workspace") or "").strip()
        workspace = Path(raw_ws_text).resolve() if raw_ws_text else (workspace_root / str(record["case"])).resolve()
        if workspace == workspace_root or not workspace.is_relative_to(workspace_root):
            raise RuntimeError(f"重跑 workspace 越界: {workspace}")
        if workspace.is_symlink():
            raise RuntimeError(f"重跑拒绝软链接 workspace: {workspace}")
        if workspace.exists():
            shutil.rmtree(workspace, onexc=_clear_readonly_and_retry)

    system = requirement_system_path(workspace_root, str(record["case"])).resolve()
    system_root = (Path(tempfile.gettempdir()) / REQUIREMENT_SYSTEM_SIBLING).resolve()
    if not system.is_relative_to(system_root) or system == system_root:
        raise RuntimeError(f"重跑需求系统路径越界: {system}")
    if system.is_symlink():
        raise RuntimeError(f"重跑拒绝软链接需求系统: {system}")
    if system.exists():
        shutil.rmtree(system, onexc=_clear_readonly_and_retry)

    record.update({
        "workspace": None, "workspace_parent": None, "workspace_status": "recreating", "adapter_seed": None, "git_boundary": None,
        "run_id": None, "worker_pid": None, "cursor": 0, "model_cursor": 0,
        "last_phase": None, "current_phase": None,
        "highest_phase_reached": None, "phase_source": None,
        "phase_observed_at": None, "story_done_at": None,
        "awaiting_since": None, "execution_status": None,
        "failure_kind": None, "pipeline": None,
        "last_poll_at": None, "last_error": None, "last_awaiting": None,
        "last_reply_status": None, "last_reply_text": None,
        "last_replied_turn": None, "last_adaptive_request": None,
        "interaction_index": 0, "answered_steps": [], "interaction_state": "not_started",
        "adaptive_reply_count": 0, "source_restore_status": "not_started",
        "automation_observation_state": "not_started",
        "automation_observation_started_at": None,
        "automation_observation_until": None, "next_observation_at": None,
        "observation_count": 0, "current_attempt": None,
        "retry_finalized": False,
    })
    create_case_workspace(suite, record)
    record["status"] = "pending"
    retry_state = record.setdefault("retry_state", {})
    retry_state.update({"phase": "prepared", "prepared_at": now()})


def request_case_retry(suite: dict[str, Any], record: dict[str, Any], *,
                       config_index: int, reason: str, failure_kind: str) -> None:
    _complete_current_attempt(record, status="failed", failure_kind=failure_kind,
                              retry_action=reason)
    # 合法重试进入新 run 前清掉旧 run 的派生隔离与保全标志；旧 run 裁定与证据已归档在 attempts，不串到新 run
    record["isolation"] = {}
    record["contamination_acknowledged"] = False
    record["cli_config_index"] = config_index
    record["cli_config_id"] = suite_cli_configurations(suite)[config_index]["id"]
    record["retry_state"] = {
        "phase": "preparing", "reason": reason,
        "failure_kind": failure_kind, "planned_at": now(),
        "next_cli_config_id": record["cli_config_id"],
    }
    record["status"] = "retry_preparing"
    save_suite(Path(str(suite["bundle_root"])) / "suite.json", suite)
    prepare_case_retry(suite, record)
    append_event(suite, "case_retry_prepared", case=record["case"],
                 reason=reason, cli_config_id=record["cli_config_id"])
    append_case_observation(suite, str(record["case"]), {
        "kind": "retry", "reason": reason, "failure_kind": failure_kind,
        "next_cli_config_id": record["cli_config_id"],
    })


def process_retryable_failures(suite: dict[str, Any]) -> None:
    records = list(suite.get("case_states", {}).values())
    health = suite_cli_health(suite)

    for record in records:
        if record.get("status") == "retry_preparing":
            try:
                prepare_case_retry(suite, record)
            except (OSError, RuntimeError, SystemExit) as exc:
                record.update(status="workspace_prepare_failed", retry_finalized=True,
                              last_error={"reason": str(exc)})
                append_event(suite, "case_retry_prepare_failed",
                             case=record.get("case"), error=str(exc))

    # Authentication is configuration-wide.  Trip every observed 401 first so
    # content retries in the same poll cannot select a now-invalid credential.
    for record in records:
        refresh_record(record)
        if record.get("status") == "cli_failed" \
                and record.get("failure_kind") == "auth_required":
            config_id = str(record.get("cli_config_id") or "")
            item = health.get(config_id)
            if item and item.get("status") == "available":
                item.update({
                    "status": "unavailable_auth", "tripped_at": now(),
                    "tripped_by_case": record.get("case"),
                    "tripped_by_run": record.get("run_id"),
                })
                append_event(suite, "cli_configuration_tripped",
                             cli_config_id=config_id, case=record.get("case"),
                             run_id=record.get("run_id"), reason="auth_required")

    retry_limit = int((suite.get("cli_configuration_group") or {})
                      .get("retry_policy", CLI_RETRY_POLICY)
                      .get("content_rejection_retries_per_config", 1))
    for record in records:
        if record.get("status") != "cli_failed":
            continue
        failure_kind = str(record.get("failure_kind") or "")
        current_index = int(record.get("cli_config_index") or 0)
        config_id = str(record.get("cli_config_id") or "")
        if failure_kind == "auth_required":
            selected = select_healthy_cli(suite, current_index + 1)
            if selected is None:
                _complete_current_attempt(
                    record, status="cli_config_exhausted", failure_kind=failure_kind,
                    retry_action="no_healthy_cli_configuration")
                record.update(status="cli_config_exhausted", retry_finalized=True,
                              last_error={"failure_kind": failure_kind,
                                          "reason": "no_healthy_cli_configuration"})
                record["retry_state"] = {"phase": "exhausted",
                                         "reason": "no_healthy_cli_configuration",
                                         "at": now()}
                append_event(suite, "case_retry_exhausted", case=record.get("case"),
                             reason="no_healthy_cli_configuration")
                continue
            request_case_retry(suite, record, config_index=selected[0],
                               reason="switch_after_auth_failure",
                               failure_kind=failure_kind)
        elif failure_kind == "content_policy_rejected":
            counts = record.setdefault("content_rejection_counts", {})
            counts[config_id] = int(counts.get(config_id) or 0) + 1
            if counts[config_id] > retry_limit:
                _complete_current_attempt(
                    record, status="content_policy_rejected", failure_kind=failure_kind,
                    retry_action="content_retry_exhausted")
                record.update(status="content_policy_rejected", retry_finalized=True,
                              last_error={"failure_kind": failure_kind,
                                          "reason": "content_retry_exhausted"})
                record["retry_state"] = {"phase": "exhausted",
                                         "reason": "content_retry_exhausted",
                                         "at": now()}
                append_event(suite, "case_retry_exhausted", case=record.get("case"),
                             reason="content_retry_exhausted")
                continue
            selected = select_healthy_cli(suite, current_index)
            if selected is None:
                _complete_current_attempt(
                    record, status="cli_config_exhausted",
                    failure_kind="auth_required",
                    retry_action="no_healthy_cli_configuration")
                record.update(status="cli_config_exhausted", retry_finalized=True,
                              last_error={"failure_kind": "auth_required",
                                          "reason": "no_healthy_cli_configuration"})
                record["retry_state"] = {"phase": "exhausted",
                                         "reason": "no_healthy_cli_configuration",
                                         "at": now()}
                append_event(suite, "case_retry_exhausted", case=record.get("case"),
                             reason="no_healthy_cli_configuration")
                continue
            request_case_retry(suite, record, config_index=selected[0],
                               reason="retry_after_content_rejection",
                               failure_kind=failure_kind)


def read_json(path: Path, default: Any = None) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, OSError, json.JSONDecodeError):
        return default


def now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def safe_case_id(value: str) -> bool:
    return bool(SAFE_CASE_ID.fullmatch(value))


def snapshot_workspace_sources(workspace: Path) -> dict[str, Any]:
    """Hash only the product source allowlist for later promotion/diff evidence.

    **构建产物不是源码**：coding 阶段会跑编译，`oh_modules/`、`build/`、`.hvigor/` 随之全变。
    把它们算进「源码差异」有两个后果——差异里 572 个文件只有个位数是模型真改的，
    看不出它动了什么；而 `oh_modules/@aspect/…` 的依赖树嵌套极深，
    复制到证据目录时目标路径会超过 Windows 的 260 字符上限，回灌直接崩（实测 31 条）。

    排除清单复用 `WORKSPACE_EXCLUDED_DIR_NAMES`——workspace 复制时就是按它挑的，
    两处用同一份，不另立一份会漂移的副本。
    """
    roots = ("01-Product", "02-Feature", "04-BusinessBase", "05-SystemBase")
    files: dict[str, dict[str, Any]] = {}
    for root in roots:
        base = workspace / root
        if not base.is_dir():
            continue
        for path in sorted(base.rglob("*")):
            if not path.is_file() or path.is_symlink():
                continue
            relative = path.relative_to(workspace)
            if any(part in WORKSPACE_EXCLUDED_DIR_NAMES for part in relative.parts[:-1]):
                continue
            relative = relative.as_posix()
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            files[relative] = {"sha256": digest, "size": path.stat().st_size}
    digest = hashlib.sha256(
        json.dumps(files, ensure_ascii=False, sort_keys=True).encode("utf-8")
    ).hexdigest()
    return {"schema_version": 1, "digest": digest, "files": files, "captured_at": now()}


#: 补料的投放时机。`start` = 人手上本来就有、起跑前已放进需求目录；
#: `on_request` = 被测模型开口要了才投——真实场景里人不会提前把所有文档铺满。
VALID_DELIVER = frozenset({"start", "on_request"})
#: 补料是哪一类，只给测试域用（静态检查按它分口径），不随投放告诉被测模型。缺省是普通文档。
VALID_SUPPLEMENT_KIND = frozenset({"meeting"})


def load_supplements(case_id: str) -> tuple[dict[str, Any], ...]:
    """本 Case 备着的补料：文件名 + 什么时候投。

    补料放在 `cases/<id>/supplements/`，与 `workspace/` 分开：后者是起跑那一刻
    需求目录里就有的东西，前者是**要来的**。混在一起，「模型有没有发现缺料」
    就永远测不到——材料早就摆好了。
    """
    path = CASES_ROOT / case_id / "case.yaml"
    case = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    declared = case.get("supplements") or []
    if not isinstance(declared, list):
        raise SystemExit(f"[multi] case.yaml supplements 非列表: {case_id}")
    root = CASES_ROOT / case_id / "supplements"
    output: list[dict[str, Any]] = []
    for index, item in enumerate(declared, start=1):
        if not isinstance(item, dict) or not str(item.get("file") or "").strip():
            raise SystemExit(f"[multi] case.yaml supplements 第 {index} 项缺少 file: {case_id}")
        name = str(item["file"]).strip()
        deliver = str(item.get("deliver") or "on_request").strip()
        if deliver not in VALID_DELIVER:
            raise SystemExit(
                f"[multi] case.yaml supplements 第 {index} 项 deliver 非法: {case_id}: "
                f"{deliver}（可用：{'/'.join(sorted(VALID_DELIVER))}）")
        source = root / name
        if not source.is_file() or source.is_symlink():
            raise SystemExit(f"[multi] 声明的补料不存在: {case_id}: supplements/{name}")
        if source.resolve().parent != root.resolve():
            raise SystemExit(f"[multi] 补料越界: {case_id}: {name}")
        kind = str(item.get("kind") or "").strip()
        if kind and kind not in VALID_SUPPLEMENT_KIND:
            raise SystemExit(
                f"[multi] case.yaml supplements 第 {index} 项 kind 非法: {case_id}: "
                f"{kind}（可用：{'/'.join(sorted(VALID_SUPPLEMENT_KIND))}，普通文档不写）")
        # 路径记成「相对 Case 根」：绝对路径带着本机盘符，抄进证据文件就没法跨环境读。
        output.append({"file": name, "deliver": deliver,
                       "source": f"{case_id}/supplements/{name}", **({"kind": kind} if kind else {})})
    return tuple(output)


def load_interaction_script(case_id: str) -> tuple[dict[str, Any], ...]:
    path = CASES_ROOT / case_id / "interaction-script.yaml"
    if not path.is_file():
        return ()
    payload = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    replies = payload.get("replies") if isinstance(payload, dict) else None
    if not isinstance(replies, list):
        raise SystemExit(f"[multi] interaction-script.yaml replies 非列表: {case_id}")
    known = {item["file"] for item in load_supplements(case_id)}
    output: list[dict[str, Any]] = []
    for index, item in enumerate(replies, start=1):
        if not isinstance(item, dict) or not str(item.get("text") or "").strip():
            raise SystemExit(f"[multi] interaction-script.yaml 第 {index} 项缺少 text: {case_id}")
        expected_turn = item.get("expected_turn")
        expected_phase = str(item.get("expected_phase") or "").strip()
        if expected_phase and expected_phase not in VALID_EXPECTED_PHASE:
            raise SystemExit(
                f"[multi] interaction-script.yaml 第 {index} 项 expected_phase 非法: "
                f"{case_id}: {expected_phase}（可用：{'/'.join(sorted(VALID_EXPECTED_PHASE))}）")
        deliver = item.get("deliver") or []
        if isinstance(deliver, str):
            deliver = [deliver]
        if not isinstance(deliver, list):
            raise SystemExit(f"[multi] interaction-script.yaml 第 {index} 项 deliver 非列表: {case_id}")
        deliver = [str(name).strip() for name in deliver if str(name).strip()]
        unknown = [name for name in deliver if name not in known]
        if unknown:
            raise SystemExit(
                f"[multi] interaction-script.yaml 第 {index} 项要投的补料未在 case.yaml 声明: "
                f"{case_id}: {'、'.join(unknown)}")
        segment = str(item.get("segment") or "initial").strip()
        if segment not in ("initial", "update"):
            raise SystemExit(
                f"[multi] interaction-script.yaml 第 {index} 项 segment 非法: "
                f"{case_id}: {segment}（可用：initial / update）")
        entry: dict[str, Any] = {
            "id": str(item.get("id") or f"reply-{index}"),
            "text": str(item["text"]).strip(),
            "segment": segment,
            "expected_turn": int(expected_turn) if expected_turn is not None else None,
            "expected_kind": str(item.get("expected_kind") or "").strip() or None,
            "expected_phase": expected_phase,
            "deliver": deliver,
        }
        for extra in ("applies_to", "exclude_when", "non_business_fallback"):
            val = str(item.get(extra) or "").strip()
            if val:
                entry[extra] = val
        output.append(entry)
    return tuple(output)


# 关卡回复的阶段前提：turn 编号只说「第几关」，说不出「这一关在哪个阶段」。
# 评审意见这类回复必须在归档之后才有意义——只按 turn 排队，模型少停一关就会把
# 后面的话提前送进前面的关卡，而且送出去了才发现对不上。
VALID_EXPECTED_PHASE = frozenset({*ALL_PHASES, "story", "archived"})


def gate_phase_ready(record: dict[str, Any], expected_phase: str) -> bool:
    """当前是否已满足该回复声明的阶段前提。"""
    if not expected_phase:
        return True
    if expected_phase == "archived":
        workspace_text = str(record.get("workspace") or "").strip()
        feat = str(record.get("feature") or "").strip()
        if not workspace_text or not feat:
            return False
        ws = Path(workspace_text)
        sys_raw = str(record.get("requirement_system_dir") or os.environ.get("STORY_REQUIREMENT_SYSTEM_DIR") or "").strip()
        sys_dir = Path(sys_raw) if (sys_raw and sys_raw != NO_REQUIREMENT_SYSTEM) else None
        cli_path = _find_installed_story_cli(ws)
        rel_cli = cli_path.relative_to(ws).as_posix() if cli_path is not None else None
        return not end_target.story_submitted(ws, "doc/features", feat, sys_dir, story_build=rel_cli)
    highest = str(record.get("highest_phase_reached") or "story").strip()
    if expected_phase == "story":
        # story 关卡发生在需求成文登记之前：还没越过 story 就是 story 阶段。
        return phase_rank(highest) <= phase_rank("story")
    return phase_rank(highest) >= phase_rank(expected_phase)


def load_case_plan(case_id: str) -> CasePlan:
    if not safe_case_id(case_id):
        raise SystemExit(f"[multi] 非法 case id: {case_id}")
    path = CASES_ROOT / case_id / "case.yaml"
    if not path.is_file():
        raise SystemExit(f"[multi] 找不到 case: {case_id}")
    case = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if case.get("id") != case_id:
        raise SystemExit(f"[multi] case.yaml id 不匹配: {case_id}")
    feature = str(case.get("ar") or "").strip()
    if not feature:
        raise SystemExit(f"[multi] case 未声明 ar: {case_id}")
    if is_archive_name(feature):
        raise SystemExit(f"[multi] case {case_id} 的需求编号 {feature} 与回流根的归档目录同名，"
                         "回流会写进 doc/features/archive；换一个编号")
    start_phase = str(case.get("start_phase") or "intake").strip()
    if start_phase not in VALID_START:
        raise SystemExit(f"[multi] case 起点非法: {case_id}: {start_phase}")
    if "end_phase" in case:
        raise SystemExit(f"[multi] case {case_id} 还写着 end_phase：终点改用 end_at: {{kind, phase?}}")
    try:
        end_at = end_target.parse_end_at(case.get("end_at"), where=f"case {case_id}")
        phases = end_target.responsible_phases(end_at, start_phase)
    except end_target.EndAtError as exc:
        raise SystemExit(f"[multi] {exc}") from exc
    after_initial = str(case.get("after_initial") or "").strip()
    if after_initial and after_initial != "update":
        raise SystemExit(f"[multi] case {case_id} 的 after_initial 只认 update: {after_initial}")
    return CasePlan(case_id, feature, start_phase, end_at,
                    bool(case.get("interactive")), phases,
                    load_interaction_script(case_id),
                    load_supplements(case_id), after_initial)


def select_cases(case_ids: list[str], all_cases: bool) -> list[CasePlan]:
    if all_cases and case_ids:
        raise SystemExit("[multi] --all 与显式 case id 不可同时使用")
    selected_ids = (
        sorted(path.name for path in CASES_ROOT.iterdir()
               if path.is_dir() and (path / "case.yaml").is_file())
        if all_cases else case_ids
    )
    if not selected_ids:
        raise SystemExit("[multi] 没有选择任何 case")
    if len(selected_ids) != len(set(selected_ids)):
        raise SystemExit("[multi] 同一 suite 不允许重复 case id")
    plans = [load_case_plan(case_id) for case_id in selected_ids]
    by_ar: dict[str, list[str]] = {}
    for plan in plans:
        by_ar.setdefault(plan.feature, []).append(plan.case_id)
    duplicates = {ar: cases for ar, cases in by_ar.items() if len(cases) > 1}
    if duplicates:
        detail = "；".join(f"{ar}: {', '.join(cases)}"
                           for ar, cases in sorted(duplicates.items()))
        raise SystemExit(
            "[multi] 一 Case 一 AR 校验失败：同一 suite 不允许重复 AR；" + detail)
    return plans


def git_snapshot() -> dict[str, Any]:
    def run_git(*args: str) -> str:
        result = subprocess.run(
            ["git", "-c", f"safe.directory={REPO_ROOT}", *args],
            cwd=str(REPO_ROOT), capture_output=True, text=True,
            encoding="utf-8", errors="replace", check=False,
        )
        if result.returncode != 0:
            raise SystemExit(f"[multi] git {' '.join(args)} 失败: {result.stderr.strip()}")
        return result.stdout

    status = run_git("status", "--porcelain=v1")
    return {
        "head": run_git("rev-parse", "HEAD").strip(),
        "status": status,
        "status_sha256": hashlib.sha256(status.encode("utf-8")).hexdigest(),
        "captured_at": now(),
        "workspace": str(REPO_ROOT),
    }


def run_pointer_state(case_id: str, run_id: str | None = None) -> dict[str, Any] | None:
    pointer_names = ("active",) if run_id else ("active", "latest")
    for pointer_name in pointer_names:
        if run_id:
            pointer = {"run_id": run_id}
        else:
            pointer = run_layout.read_pointer(OUT_ROOT, case_id, pointer_name)
        if not pointer:
            continue
        run_dir = run_layout.run_dir(OUT_ROOT, case_id, str(pointer["run_id"]))
        state = read_json(run_dir / "state.json")
        if not isinstance(state, dict):
            state = {"status": pointer.get("status")}
        state = dict(state)
        state["run_id"] = str(pointer["run_id"])
        state["run_dir"] = str(run_dir)
        return state
    return None


def source_restore_status(state: dict[str, Any]) -> str:
    source = state.get("source_transaction")
    if not isinstance(source, dict) or not source.get("required"):
        return "not_required"
    restore = source.get("restore")
    if not isinstance(restore, dict):
        return "missing"
    return str(restore.get("status") or "unknown")


def requested_end_at(plan: CasePlan, base_end_at: str | None,
                     continue_case: str | None,
                     continue_end_at: str | None) -> str | None:
    """本轮对这个 Case 的终点覆盖（命令行写法）；没有覆盖为 None，用 Case 配置的 end_at。"""
    if continue_case == plan.case_id:
        return continue_end_at or base_end_at
    return base_end_at


def validate_phase_overrides(base_end_at: str | None,
                             continue_case: str | None,
                             continue_end_at: str | None,
                             plans: list[CasePlan]) -> None:
    for flag, value in (("--end-at", base_end_at), ("--continue-end-at", continue_end_at)):
        if value:
            try:
                end_target.parse_end_at(value, where=flag)
            except end_target.EndAtError as exc:
                raise SystemExit(f"[multi] {exc}") from exc
    if continue_case and continue_case not in {plan.case_id for plan in plans}:
        raise SystemExit(f"[multi] --continue-case 不在选中 Case 中: {continue_case}")
    if continue_case and not continue_end_at:
        raise SystemExit("[multi] --continue-case 必须同时提供 --continue-end-at")


def new_case_record(plan: CasePlan, target_end_at: str | None = None, *,
                    authorize_update: bool = False) -> dict[str, Any]:
    """`requested_end_at` 是命令行覆盖（没有为 None），`effective_end_at` 是本轮实际终点，`end_at` 是 Case 配置原值。"""
    effective = end_target.parse_end_at(target_end_at, where="--end-at") if target_end_at else plan.end_at
    try:
        target_phases = end_target.responsible_phases(effective, plan.start_phase)
    except end_target.EndAtError as exc:
        raise SystemExit(f"[multi] {plan.case_id}：{exc}") from exc
    return {
        **plan.as_dict(),
        "requested_start_phase": plan.start_phase,
        "requested_end_at": target_end_at,
        "effective_end_at": end_target.label(effective),
        "effective_phase_scope": list(target_phases),
        "authorize_update": bool(authorize_update),
        "wait_for_cases": [],
        "interaction_script": list(plan.interaction_script),
        "interaction_index": 0,
        "answered_steps": [],
        "answered_questions": [],
        "story_cli_status": None,
        "stall_state": None,
        "stalled_no_question": False,
        "interaction_state": "not_started",
        "last_reply_status": None,
        "last_reply_text": None,
        # 回复的身份由**关卡编号**决定：回过哪一关，比「上一次回复被消费了没有」可靠——
        # 后者要靠 poll 恰好观测到 WAITING→ACTIVE 的跳变，而被测模型常在一个轮询周期内
        # 消费回复并抛出下一关，前后两次看到的都是 awaiting，第二关就再也不会被回复。
        "last_replied_turn": None,
        "adaptive_reply_count": 0,
        "last_adaptive_request": None,
        "last_awaiting": None,
        "status": "pending",
        "run_id": None,
        "worker_pid": None,
        "cursor": 0,
        "model_cursor": 0,
        "last_phase": None,
        "current_phase": None,
        "highest_phase_reached": None,
        "phase_source": None,
        "phase_observed_at": None,
        "story_done_at": None,
        "awaiting_since": None,
        "source_restore_status": "not_started",
        "execution_status": None,
        "last_poll_at": None,
        "last_error": None,
        "start_attempts": 0,
        "start_history": [],
        "last_human_reply_at": None,
        "automation_observation_state": "not_started",
        "automation_observation_started_at": None,
        "automation_observation_until": None,
        "next_observation_at": None,
        "observation_count": 0,
        "cli_config_id": CLI_CONFIGURATIONS[0]["id"],
        "cli_config_index": 0,
        "attempts": [],
        "current_attempt": None,
        "content_rejection_counts": {},
        "retry_state": None,
    }


def suite_cli_configurations(suite: dict[str, Any]) -> list[dict[str, str]]:
    group = suite.get("cli_configuration_group") or {}
    values = group.get("configurations") or CLI_CONFIGURATIONS
    return [dict(item) for item in values]


def suite_cli_health(suite: dict[str, Any]) -> dict[str, dict[str, Any]]:
    group = suite.setdefault("cli_configuration_group", {
        "configurations": [dict(item) for item in CLI_CONFIGURATIONS],
        "retry_policy": dict(CLI_RETRY_POLICY),
        "health": {},
    })
    health = group.setdefault("health", {})
    for item in suite_cli_configurations(suite):
        health.setdefault(item["id"], {
            "status": "available", "tripped_at": None,
            "tripped_by_case": None, "tripped_by_run": None,
        })
    return health


def select_healthy_cli(suite: dict[str, Any], start_index: int = 0) -> tuple[int, str] | None:
    configurations = suite_cli_configurations(suite)
    health = suite_cli_health(suite)
    for index in range(max(0, start_index), len(configurations)):
        config_id = configurations[index]["id"]
        if health[config_id].get("status") == "available":
            return index, config_id
    return None



def events_idle_sec(run_dir: str | None) -> int | None:
    """被测 CLI 有多久没吐字了。

    时限（soft/hard timeout）在 F6 被裁掉是对的——它们把正在推进的会话从中间切断。
    但裁掉之后**没有任何东西在看「CLI 多久没产出了」**：实测一次，请求发出去没回来，
    进程活着、租约健康、状态 running，从装置的每个指标看都一切正常，而它已经
    50 分钟没吐一个字。挂起与深度思考在装置眼里长得一模一样。

    所以这里只**报数**，不做任何终止判断：多久算久由看的人定，装置不替他定。
    """
    if not run_dir:
        return None
    path = Path(run_dir) / "events.jsonl"
    try:
        mtime = path.stat().st_mtime
    except OSError:
        return None
    return max(0, int(time.time() - mtime))

def _scan_worker_consumed_human_replies(*ev_files: Path, run_id: str) -> list[dict[str, str]]:
    """从本次 worker 的 live.jsonl（主事件流）与 events.jsonl 提取真实人类回话并已被 worker 消费的 (run_id, segment, turn) 列表。
    仅当同一 (segment, turn) 同时存在 human_reply 与非 auto_continue 的 reply_consumed 时才计为实收；
    auto_continue 续话、仅入队（未弹出）与未配对事件绝不计为实收。"""
    cur_seg = "initial"
    human_turns: set[tuple[str, str]] = set()
    consumed: list[dict[str, str]] = []
    seen: set[tuple[str, str, str]] = set()
    rid = str(run_id or "").strip()
    for ev_file in ev_files:
        if not ev_file or not ev_file.is_file():
            continue
        try:
            lines = ev_file.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
        for line in lines:
            if not line.strip():
                continue
            try:
                ev = json.loads(line)
            except ValueError:
                continue
            if not isinstance(ev, dict):
                continue
            kind = str(ev.get("event") or ev.get("type") or "").strip()
            explicit_seg = str(ev.get("segment") or ev.get("checkpoint_stage") or "").strip()
            if explicit_seg:
                cur_seg = explicit_seg
            elif kind in ("update_checkpoint", "resume_update", "update_started"):
                cur_seg = "update"
            turn_raw = ev.get("turn")
            turn_str = str(turn_raw).strip() if turn_raw is not None and str(turn_raw).strip() else ""
            if not turn_str:
                continue
            seg = explicit_seg or cur_seg
            if kind == "human_reply":
                human_turns.add((seg, turn_str))
            elif kind == "reply_consumed":
                src = str(ev.get("source") or "").strip().lower()
                if src == "auto_continue":
                    continue
                if (seg, turn_str) in human_turns:
                    key = (rid, seg, turn_str)
                    if key not in seen:
                        seen.add(key)
                        consumed.append({"run_id": rid, "segment": seg, "turn": turn_str})
    return consumed


def refresh_record(record: dict[str, Any], *, readonly: bool = False) -> dict[str, Any]:
    if record.get("retry_finalized") and record.get("status") in {
            "content_policy_rejected", "cli_config_exhausted",
            "workspace_prepare_failed"}:
        return record
    run_id = record.get("run_id")
    if not run_id and record.get("status") in {"pending", "coordinator_start_failed"}:
        return record
    state = run_pointer_state(str(record["case"]), run_id)
    if not state:
        return record
    record["status"] = state.get("status") or record.get("status")
    record["run_id"] = state.get("run_id")
    record["worker_pid"] = state.get("pid")
    for key in ("last_phase", "current_phase", "highest_phase_reached",
                "phase_source", "phase_observed_at", "story_draft_seen_at", "story_done_at"):
        if state.get(key) is not None:
            record[key] = state.get(key)
    record["awaiting_since"] = state.get("awaiting_since")
    record["cli_session_id"] = state.get("cli_session_id") or record.get("cli_session_id")
    if state.get("checkpoint_stage") is not None:
        record["checkpoint_stage"] = state.get("checkpoint_stage")
    idle = events_idle_sec(state.get("run_dir"))
    record["events_idle_sec"] = idle
    record["stalled"] = bool(
        idle is not None and idle >= STALL_ALERT_SEC
        and record.get("status") in PHASE_ACTIVE_STATUS)
    if record.get("status") == WAITING_STATUS:
        record["last_awaiting"] = {
            "turn": state.get("awaiting_turn"),
            "kind": state.get("awaiting_kind"),
            "next_segment": state.get("awaiting_next_segment"),
            "prompt": state.get("awaiting_prompt") or None,
            "prompt_complete": state.get("awaiting_prompt_complete"),
            "prompt_source": state.get("awaiting_prompt_source") or "unavailable",
            "prompt_ref": state.get("awaiting_prompt_ref"),
            "prompt_segments": state.get("awaiting_prompt_segments") or [],
            "synthetic_notice": state.get("awaiting_synthetic_notice"),
            "waited_sec": state.get("awaiting_stale_sec"),
        }
    if state.get("closure") is not None:
        record["closure"] = state.get("closure")
    # 实时与终态共用同一只读隔离归因（S11/R3）：先刷新活动 run 的原生会话，再扫描父会话、DSH read_image 与子会话
    run_dir_text = str(state.get("run_dir") or "").strip()
    if run_dir_text:
        run_dir_path = Path(run_dir_text)
        live_file = run_dir_path / "live.jsonl"
        ev_file = run_dir_path / "events.jsonl"
        current_rid = str(record.get("run_id") or "")
        if live_file.is_file() or ev_file.is_file():
            record["consumed_human_replies"] = _scan_worker_consumed_human_replies(
                live_file, ev_file, run_id=current_rid,
            )
        if ev_file.is_file():
            if not readonly:
                try:
                    _refresh_live_native_sessions(run_dir_path, record)
                except Exception as exc:  # noqa: BLE001
                    record["live_native_capture_error"] = str(exc)
            try:
                import measure_run  # noqa: PLC0415
                import run_case as rc  # noqa: PLC0415
                iso = measure_run.scan_events_isolation(ev_file, run_dir_path)
                raw_pending = list(iso.get("pending_host_check") or [])
                raw_non_repo = list(iso.get("external_non_repo") or [])
                record["isolation"] = {
                    "run_id": current_rid,
                    "contaminated": bool(iso.get("contaminated")),
                    "contaminated_segments": list(iso.get("contaminated_segments") or []),
                    "confirmed_count": len(iso.get("confirmed_findings") or []),
                    "pending_host_check_count": len(raw_pending),
                    "pending_host_check_signature": rc._pending_isolation_signature(
                        current_rid, len(raw_pending), raw_pending,
                    ),
                    "failed_attempts_count": len(iso.get("failed_attempts") or []),
                    "external_non_repo_count": len(raw_non_repo),
                    "open_calls": int(iso.get("open_calls") or 0),
                    "confirmed_findings": list(iso.get("confirmed_findings") or [])[:5],
                    "pending_host_check": raw_pending[:5],
                    "external_non_repo": raw_non_repo[:5],
                }
                record["isolation"] = _effective_isolation(record, run_id=current_rid)
            except Exception:  # noqa: BLE001
                pass
        else:
            existing_consumed = record.get("consumed_human_replies") or []
            if any(isinstance(it, dict) and str(it.get("run_id") or "") != current_rid for it in existing_consumed):
                record["consumed_human_replies"] = []
            existing_iso = record.get("isolation") or {}
            if existing_iso.get("run_id") != current_rid:
                record["isolation"] = _effective_isolation(
                    record,
                    base_iso={
                        "run_id": current_rid,
                        "contaminated": False,
                        "contaminated_segments": [],
                        "confirmed_count": 0,
                        "pending_host_check_count": 0,
                        "failed_attempts_count": 0,
                        "external_non_repo_count": 0,
                        "open_calls": 0,
                        "confirmed_findings": [],
                        "pending_host_check": [],
                        "external_non_repo": [],
                    },
                    run_id=current_rid,
                )
    record["source_restore_status"] = source_restore_status(state)
    record["execution_status"] = state.get("execution_status") or record.get("status")
    for key in ("failure_kind", "pipeline", "conclude_reason", "concluded", "early_end_ref",
                "reprobe_error_at_request", "reprobe_error_at_consume", "pending_host_check",
                "target_missing_at_consume", "target_closed_at_consume", "concluded_turn", "concluded_segment",
                "observation_stop", "stop_kind", "last_conclude_rejected",
                "checkpoint_point", "checkpoint_digest", "product_work_remaining"):
        if key in state and state.get(key) is not None:
            record[key] = state.get(key)
    if record.get("status") in TERMINAL_STATUS and isinstance(state.get("concluded"), dict):
        record["host_concluded"] = dict(state["concluded"])
    if record.get("status") in TERMINAL_STATUS or record.get("status") == "cli_failed":
        current = record.get("current_attempt")
        for attempt in reversed(record.get("attempts") or []):
            if attempt.get("attempt") == current and not attempt.get("finished_at"):
                attempt.update({
                    "status": record.get("status"),
                    "failure_kind": record.get("failure_kind"),
                    "finished_at": now(),
                })
                break
    if record.get("status") == "cli_failed" \
            and str(record.get("failure_kind") or "").lower() in {
                "provider_rejected", "content_inspection", "rate_limited",
                "service_unavailable",
            }:
        record["status"] = "provider_rejected"
        record["failure_class"] = "provider_rejected"
    _reconcile_stall_state_on_refresh(record)
    return record


def reconcile_record_phase(record: dict[str, Any]) -> dict[str, Any]:
    """Reconcile a suite record from its workspace without reading model prose."""
    workspace_text = str(record.get("workspace") or "").strip()
    if not workspace_text:
        return {}
    keys = ("current_phase", "highest_phase_reached", "phase_source",
            "phase_observed_at", "last_phase", "story_draft_seen_at", "story_done_at")
    before = {key: record.get(key) for key in keys}
    record.update(derive_phase_state(Path(workspace_text),
                                     str(record.get("feature") or ""), record,
                                     observed_at=now()))
    return {key: {"before": before.get(key), "after": record.get(key)}
            for key in keys if before.get(key) != record.get(key)}


def suite_path(suite_id: str) -> Path:
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", suite_id):
        raise SystemExit(f"[multi] 非法 suite id: {suite_id}")
    target = (SUITES_ROOT / suite_id).resolve()
    target.relative_to(SUITES_ROOT.resolve())
    if target.exists():
        return target
    # 只为读取旧轮次保留兼容；新 suite 永远直接落在 output/story 下。
    legacy = (LEGACY_SUITES_ROOT / suite_id).resolve()
    legacy.relative_to(LEGACY_SUITES_ROOT.resolve())
    return legacy if legacy.exists() else target


def set_suite_environment(suite: dict[str, Any]) -> None:
    bundle_root = str(suite.get("bundle_root") or "").strip()
    if bundle_root:
        os.environ[run_layout.RUN_BUNDLE_ENV] = bundle_root
        os.environ[run_layout.BUNDLE_ALLOWED_ROOT_ENV] = str(OUT_ROOT.resolve())
        control_root = str(suite.get("control_root") or "").strip()
        if control_root:
            os.environ[run_layout.RUN_CONTROL_ENV] = str(Path(control_root).resolve())
        else:
            os.environ.pop(run_layout.RUN_CONTROL_ENV, None)
    else:
        os.environ.pop(run_layout.RUN_BUNDLE_ENV, None)
        os.environ.pop(run_layout.RUN_CONTROL_ENV, None)


def is_archive_name(name: str) -> bool:
    """回流根下的归档保留名（大小写不敏感，Windows 上 Archive 与 archive 是同一个目录）。"""
    return name.casefold() == FEATURE_ARCHIVE_NAME


def migrate_existing_features(bundle_root: Path) -> dict[str, Any]:
    """起跑前把回流根下的需求目录归档到 `doc/features/archive/Story-Features-<时间>/`。

    只搬需求目录：`archive` 自身不动；意外出现的文件留在原处并在结果里列出，不当作需求、也不删。
    """
    source_root = FEATURES_ROOT.resolve()
    if source_root != (DOC_ROOT / "features").resolve():
        raise SystemExit(f"[multi] 需求产物根只能是 {DOC_ROOT / 'features'}，拒绝归档 {source_root}："
                         "doc 下的 spec、plan、release 是维护文档，不随产物归档")
    archive_root = source_root / FEATURE_ARCHIVE_NAME
    entries = sorted(source_root.iterdir()) if source_root.exists() else []
    for entry in entries:
        if entry.is_symlink():
            raise SystemExit(f"[multi] 拒绝迁移 doc/features 下的软链接: {entry}")
        if is_archive_name(entry.name):
            archive_root = entry
    children = [p for p in entries if p.is_dir() and not is_archive_name(p.name)]
    kept = [p.name for p in entries if not p.is_dir()]
    if not children:
        return {
            "status": "no_existing_features",
            "source_root": str(source_root),
            "archive_root": str(archive_root),
            "destination_root": None,
            "moved": [],
            "kept_unexpected": kept,
            "moved_at": now(),
        }
    stamp = datetime.now().strftime(FEATURE_ARCHIVE_TIMESTAMP_FORMAT)
    destination_root = archive_root / f"Story-Features-{stamp}"
    if destination_root.exists():
        suffix = re.sub(r"[^A-Za-z0-9._-]", "-", bundle_root.name).strip(".-") or "suite"
        destination_root = archive_root / f"Story-Features-{stamp}-{suffix}"
    counter = 2
    base_destination = destination_root
    while destination_root.exists():
        destination_root = archive_root / f"{base_destination.name}-{counter}"
        counter += 1
    destination_root.mkdir(parents=True)
    moved: list[dict[str, Any]] = []
    for child in children:
        target = destination_root / child.name
        if target.exists():
            raise SystemExit(f"[multi] 归档目标已存在，拒绝覆盖: {target}")
        file_count = sum(1 for item in child.rglob("*") if item.is_file())
        shutil.move(str(child), str(target))
        moved.append({
            "name": child.name,
            "source": str(child),
            "target": str(target),
            "file_count": file_count,
        })
    return {
        "status": "completed",
        "source_root": str(source_root),
        "archive_root": str(archive_root),
        "destination_root": str(destination_root),
        "moved": moved,
        "kept_unexpected": kept,
        "moved_at": now(),
    }


# 进程创建时间比 state 记的启动时刻晚这么多，就不可能是同一个进程了。
# 放宽到一分钟：worker 先起、state 后写，两者相差通常在秒级。
WIN_QUERY_LIMITED = 0x1000     # PROCESS_QUERY_LIMITED_INFORMATION：查存活与创建时间够用
PID_REUSE_TOLERANCE_SEC = 60.0


def _process_create_epoch(pid: int) -> float | None:
    """进程的创建时刻（epoch 秒）。拿不到返回 None —— **拿不到不等于复用**。"""
    if sys.platform == "win32":
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        handle = kernel32.OpenProcess(WIN_QUERY_LIMITED, False, int(pid))
        if not handle:
            return None
        try:
            creation = ctypes.c_ulonglong()
            exit_t = ctypes.c_ulonglong()
            kernel_t = ctypes.c_ulonglong()
            user_t = ctypes.c_ulonglong()
            ok = kernel32.GetProcessTimes(
                handle, ctypes.byref(creation), ctypes.byref(exit_t),
                ctypes.byref(kernel_t), ctypes.byref(user_t))
            if not ok or not creation.value:
                return None
            # FILETIME：100 纳秒为单位，起点 1601-01-01；转 Unix epoch
            return creation.value / 10_000_000.0 - 11_644_473_600.0
        finally:
            kernel32.CloseHandle(handle)
    try:
        with open(f"/proc/{int(pid)}/stat", encoding="utf-8") as handle:
            fields = handle.read().rsplit(")", 1)[-1].split()
        ticks = float(fields[19])                       # starttime，第 22 个字段
        with open("/proc/uptime", encoding="utf-8") as handle:
            uptime = float(handle.read().split()[0])
        hz = os.sysconf("SC_CLK_TCK")
        return time.time() - uptime + ticks / hz
    except (OSError, ValueError, IndexError, AttributeError):
        return None


def _win_running(pid: int) -> bool:
    """Windows：这个 pid 上还有没有**我们起的**那个进程。

    打不开分两种，错误码分得清：`ERROR_INVALID_PARAMETER`(87) 是根本没有这个进程；
    `ERROR_ACCESS_DENIED`(5) 是有，但它属于别人（系统进程、别的用户）。
    本装置的 worker 由本会话亲手起，自己起的进程一定打得开——**打不开就不是它**。
    号码被系统进程复用时，创建时间也读不出来，只按「打不开＝可能活着」退让的话，
    历史现场会被永久判成活动的，新一轮再也起不来。

    **不用 `os.kill` 探活**：Windows 上它走的是 TerminateProcess，真有权限的那一下
    会把别人的进程杀掉。
    """
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    handle = kernel32.OpenProcess(WIN_QUERY_LIMITED, False, int(pid))
    if not handle:
        return False
    try:
        exit_code = ctypes.c_ulong()
        if kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code)):
            return exit_code.value == 259          # STILL_ACTIVE
        return False
    finally:
        kernel32.CloseHandle(handle)


def _pid_alive(pid: int | None, started_at: str | None = None) -> bool:
    """这个 pid 上跑的，还是不是当初那个进程。

    **只比 pid 号会被复用骗到**：几天前的 worker 早退出了，系统把号发给了别人，
    而那个别人活得好好的。所以拿到 `started_at` 时再比一次创建时间——
    进程比记录晚生一分钟以上，它就是另一个进程。

    `started_at` 缺失或创建时间读不出来时退回只比 pid：**宁可判成活的**，
    误判成活只是拦住清理（有人来看），误判成死会删掉正在跑的现场。
    """
    if not pid:
        return False
    running = False
    if sys.platform == "win32":
        running = _win_running(int(pid))
    else:
        try:
            os.kill(int(pid), 0)
            running = True
        except (OSError, ProcessLookupError):
            running = False
    if not running or not started_at:
        return running
    recorded = _parse_epoch(started_at)
    created = _process_create_epoch(int(pid))
    if recorded is None or created is None:
        return True
    return created <= recorded + PID_REUSE_TOLERANCE_SEC


def _parse_epoch(text: str) -> float | None:
    """state 里的时刻字符串 → epoch 秒。优先按含时区偏移的 ISO-8601 解析；仅历史无偏移时刻按本地时间回退。"""
    raw = str(text or "").strip()
    if not raw:
        return None
    norm = raw[:-1] + "+00:00" if raw.endswith("Z") else raw
    try:
        return datetime.fromisoformat(norm).timestamp()
    except ValueError:
        pass
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S"):
        try:
            return datetime.strptime(raw[:19], fmt).timestamp()
        except ValueError:
            continue
    return None


def _process_inventory() -> tuple[bool, list[dict[str, Any]], str | None]:
    """Return process command lines for fail-closed orphan ownership checks."""
    if sys.platform == "win32":
        command = [
            "powershell", "-NoProfile", "-NonInteractive", "-Command",
            "Get-CimInstance Win32_Process | Select-Object ProcessId,CommandLine "
            "| ConvertTo-Json -Compress",
        ]
    else:
        command = ["ps", "-eo", "pid=,args="]
    result = subprocess.run(command, capture_output=True, text=True,
                            encoding="utf-8", errors="replace", check=False)
    if result.returncode != 0:
        return False, [], (result.stderr or result.stdout or "进程枚举失败").strip()
    if sys.platform == "win32":
        try:
            payload = json.loads(result.stdout or "[]")
        except json.JSONDecodeError as exc:
            return False, [], f"进程枚举 JSON 非法: {exc}"
        rows = payload if isinstance(payload, list) else [payload]
        return True, [
            {"pid": row.get("ProcessId"), "command": row.get("CommandLine") or ""}
            for row in rows if isinstance(row, dict)
        ], None
    rows = []
    for line in result.stdout.splitlines():
        parts = line.strip().split(maxsplit=1)
        if not parts:
            continue
        rows.append({"pid": int(parts[0]), "command": parts[1] if len(parts) > 1 else ""})
    return True, rows, None


def _clear_readonly_and_retry(function: Any, path: str, _error: Any) -> None:
    os.chmod(path, 0o700)
    function(path)


def _remove_tree_with_recovery(path: Path, *, attempts: int = 4) -> dict[str, Any]:
    """删除预检通过的一棵树，返回 `{removed, attempts, remaining, error}`。

    每次尝试（含进程复核失败与最后一次失败）都留在 `attempts` 里交给调用方先落清理报告；
    失败不再用抛异常的方式带走已有的尝试记录。重试次数不是「清干净」的证明，`removed` 以目录确实不在为准。
    归属与进程按原始路径核；删除与剩余枚举走 `_long`——深层路径超过 260 字符时，普通路径删不掉叶子，
    外层报「目录不是空的」。报告里的剩余路径仍按相对原树写。
    """
    evidence: list[dict[str, Any]] = []
    target = _long(path)

    def result(error: str | None) -> dict[str, Any]:
        remaining = evidence[-1].get("remaining", []) if evidence else []
        return {"removed": not target.exists(), "attempts": evidence,
                "remaining": [] if not target.exists() else remaining, "error": error}

    delays = (0.0, 0.15, 0.4, 0.8)
    for attempt in range(1, attempts + 1):
        item: dict[str, Any] = {"attempt": attempt, "at": now()}
        inventory_ok, processes, inventory_error = _process_inventory()
        matches = [row for row in processes if str(path).lower() in str(
            row.get("command") or "").lower()]
        item.update({"process_inventory_ok": inventory_ok,
                     "process_inventory_error": inventory_error,
                     "process_matches": matches})
        if not inventory_ok or matches:
            item["status"] = "blocked_process_recheck"
            evidence.append(item)
            return result(f"删除前进程复核失败或仍有进程引用: {path}")
        try:
            if target.exists():
                shutil.rmtree(target, onexc=_clear_readonly_and_retry)
            item["status"] = "deleted"
            item["remaining"] = []
            evidence.append(item)
            return result(None)
        except OSError as exc:
            remaining = []
            if target.exists():
                try:
                    remaining = [str(item.relative_to(target))
                                 for item in list(target.rglob("*"))[-50:]]
                except OSError:
                    remaining = ["<enumeration-failed>"]
            item.update({"status": "retry", "error": f"{type(exc).__name__}: {exc}",
                         "remaining": remaining})
            evidence.append(item)
            if attempt >= attempts:
                return result(item["error"])
            time.sleep(delays[min(attempt, len(delays) - 1)])
    return result("删除没有在限定尝试内完成")


def _state_evidence(output_path: Path) -> list[dict[str, Any]]:
    evidence: list[dict[str, Any]] = []
    if not output_path.is_dir():
        return evidence
    for state_path in sorted(output_path.rglob("state.json")):
        state = read_json(state_path)
        if not isinstance(state, dict):
            continue
        pid = int(state.get("pid")) if state.get("pid") else None
        lease_expires = float(state.get("lease_expires_epoch") or 0)
        status = str(state.get("status") or "")
        alive = _pid_alive(pid, state.get("started_at"))
        lease_active = lease_expires > time.time()
        active = alive or (lease_active and status not in TERMINAL_STATUS)
        evidence.append({
            "path": str(state_path), "status": status, "pid": pid,
            "pid_alive": alive, "lease_expires_epoch": lease_expires,
            "lease_active": lease_active, "active": active,
        })
    return evidence


def _registered_neutral_cleanup_paths(suite: dict[str, Any], temp_root: Path,
                                      legacy_parent: Path) -> tuple[list[Path], list[str]]:
    """收集一个已在 suite.json 登记的中性临时目录集合（模板父目录 + 各 Case 经归属核验的独立父目录 + 需求系统副本）。
    仅收集归属关系成立且位于 temp_root 下的受控目录；父子归属不成立、越界或软链接均记入 boundary_errors 阻断并保留现场。"""
    existing: list[Path] = []
    seen: set[str] = set()
    boundary_errors: list[str] = []

    def _add_if_existing(raw: Path) -> None:
        key = str(raw).casefold()
        if key in seen:
            return
        seen.add(key)
        is_link = raw.is_symlink()
        if not is_link and not raw.exists():
            return
        resolved = raw.resolve()
        if not is_link and resolved.is_relative_to(legacy_parent):
            return
        if (is_link or resolved.parent != temp_root or resolved == temp_root
                or resolved.is_relative_to(REPO_ROOT) or resolved.is_relative_to(OUT_ROOT.resolve())):
            boundary_errors.append(f"link or path boundary: {raw}")
            return
        existing.append(resolved)

    ws_root_text = str(suite.get("workspace_root") or "").strip()
    tpl_text = str(suite.get("workspace_template") or "").strip()
    if ws_root_text:
        raw_root = Path(ws_root_text)
        if raw_root.is_symlink() or raw_root.exists():
            if not raw_root.is_symlink() and raw_root.resolve().is_relative_to(legacy_parent):
                pass
            elif tpl_text:
                raw_tpl = Path(tpl_text)
                if raw_tpl.is_symlink() or raw_tpl.resolve().parent != raw_root.resolve():
                    boundary_errors.append(f"template ownership mismatch: {ws_root_text} vs {tpl_text}")
                else:
                    _add_if_existing(raw_root)
            else:
                _add_if_existing(raw_root)

    for rec in (suite.get("case_states") or {}).values():
        if not isinstance(rec, dict):
            continue
        p_text = str(rec.get("workspace_parent") or "").strip()
        if p_text:
            raw_p = Path(p_text)
            if not raw_p.is_symlink() and not raw_p.exists():
                continue
            _, parent, err = _resolve_case_neutral_ownership(suite, rec, temp_root=temp_root, require_exists=False)
            if err or parent is None:
                boundary_errors.append(err or f"case ownership mismatch: {p_text}")
                continue
            _add_if_existing(parent)
        else:
            w_text = str(rec.get("workspace") or "").strip()
            if w_text:
                wp = Path(w_text)
                if wp.name == NEUTRAL_PROJECT_DIR and (wp.parent.is_symlink() or wp.parent.exists()):
                    _add_if_existing(wp.parent)

    if existing and ws_root_text:
        sys_root = requirement_system_root(Path(ws_root_text))
        if sys_root.is_dir() and not sys_root.is_symlink():
            existing.append(sys_root.resolve())
    return existing, boundary_errors


def cleanup_previous_test_runs(new_bundle_root: Path, new_suite_id: str) -> dict[str, Any]:
    """起跑前清理旧现场：既覆盖历史临时根 `sw-story/`，也覆盖 `output/story/*/suite.json` 中已登记的
    中性受控临时目录（模板父目录、各 Case 独立父目录及其需求系统副本）；不碰无关临时目录与 `output/` 证据。

    每个目标先核：在受控临时根内、不是链接；有 `suite.json` 的按它核终态与 worker；
    不在的（仅限 `sw-story/` 孤儿）核进程清单无引用；任何 state/lease 仍活动的保留现场并在删除前停下。
    全部安全才删；某项删不掉记 warning，其它照删，本次照常继续。`output/` 下的运行证据永不删。
    """
    output_root = OUT_ROOT.resolve()
    temp_root = Path(tempfile.gettempdir()).resolve()
    workspace_parent = (temp_root / "sw-story").resolve()
    new_bundle_root = new_bundle_root.resolve()
    inventory_ok, processes, inventory_error = _process_inventory()
    names = sorted(path.name for path in workspace_parent.iterdir()
                   if path.is_dir() and path.name != new_suite_id) if workspace_parent.is_dir() else []
    report: dict[str, Any] = {
        "schema_version": 2, "new_suite_id": new_suite_id, "workspace_root": str(workspace_parent),
        "process_inventory_ok": inventory_ok,
        "process_inventory_error": inventory_error,
        "targets": [], "status": "preflight", "started_at": now(),
    }
    blockers: list[str] = []
    seen_suites: set[str] = set()
    for name in names:
        seen_suites.add(name)
        raw_workspace = workspace_parent / name
        workspace_path = raw_workspace.resolve()
        output_path = output_root / name
        suite = read_json(output_path / "suite.json")
        target = {"suite_id": name, "workspace": str(workspace_path), "layout": "legacy_sw_story",
                  "has_suite_json": isinstance(suite, dict), "status": "checked"}
        report["targets"].append(target)
        if raw_workspace.is_symlink() or workspace_path.parent != workspace_parent:
            target["status"] = "blocked_path_boundary"
            blockers.append(f"{name}: link or path boundary")
            continue
        states = _state_evidence(output_path)
        target["state_evidence"] = states
        if any(item["active"] for item in states):
            target["status"] = "blocked_active_state_or_lease"
            blockers.append(f"{name}: active state, pid or lease")
            continue
        if isinstance(suite, dict):
            if str(suite.get("suite_id") or "") != name:
                target["status"] = "blocked_suite_id_mismatch"
                blockers.append(f"{name}: suite id mismatch")
                continue
            statuses = [str(item.get("status")) for item in
                        (suite.get("case_states") or {}).values()
                        if isinstance(item, dict)]
            pids = [int(item.get("worker_pid")) for item in
                    (suite.get("case_states") or {}).values()
                    if isinstance(item, dict) and item.get("worker_pid")]
            live_pids = [
                int(item["worker_pid"]) for item in
                (suite.get("case_states") or {}).values()
                if isinstance(item, dict) and item.get("worker_pid")
                and str(item.get("status")) not in TERMINAL_STATUS
                and _pid_alive(int(item["worker_pid"]), item.get("started_at"))
            ]
            target.update({"suite_status": suite.get("status"),
                           "case_statuses": statuses, "worker_pids": pids,
                           "live_worker_pids": live_pids})
            terminal_suite = str(suite.get("status")) in {
                "finished", "failed", "stopped", "harness_contaminated"}
            if not terminal_suite or live_pids:
                target["status"] = "blocked_active_suite"
                blockers.append(f"{name}: active suite or worker")
                continue
        else:
            if not inventory_ok:
                target["status"] = "blocked_process_inventory"
                blockers.append(f"{name}: process inventory unavailable")
                continue
            needles = [name.lower(), str(workspace_path).lower()]
            matches = [row for row in processes if any(
                needle in str(row.get("command") or "").lower() for needle in needles)]
            target["process_matches"] = matches
            if matches:
                target["status"] = "blocked_orphan_process"
                blockers.append(f"{name}: orphan process")
                continue
        target["status"] = "ready_to_delete"

    # 扫描 output/story/*/suite.json 中登记的 2.0.9 分案中性临时目录（只清已登记受控路径，绝不扫无关临时目录）
    if output_root.is_dir():
        for suite_dir in sorted(p for p in output_root.iterdir() if p.is_dir()):
            name = suite_dir.name
            if name == new_suite_id or name in seen_suites:
                continue
            suite = read_json(suite_dir / "suite.json")
            if not isinstance(suite, dict):
                continue
            cleanup_paths, boundary_errs = _registered_neutral_cleanup_paths(suite, temp_root, workspace_parent)
            if not cleanup_paths and not boundary_errs:
                continue
            target = {
                "suite_id": name,
                "workspace": str(suite.get("workspace_root") or (cleanup_paths[0] if cleanup_paths else "")),
                "cleanup_paths": [str(p) for p in cleanup_paths],
                "layout": "registered_neutral",
                "has_suite_json": True,
                "status": "checked",
            }
            report["targets"].append(target)
            if boundary_errs:
                target["status"] = "blocked_path_boundary"
                target["boundary_errors"] = boundary_errs
                blockers.append(f"{name}: {'; '.join(boundary_errs)}")
                continue
            states = _state_evidence(suite_dir)
            target["state_evidence"] = states
            if any(item["active"] for item in states):
                target["status"] = "blocked_active_state_or_lease"
                blockers.append(f"{name}: active state, pid or lease")
                continue
            if str(suite.get("suite_id") or "") != name:
                target["status"] = "blocked_suite_id_mismatch"
                blockers.append(f"{name}: suite id mismatch")
                continue
            statuses = [str(item.get("status")) for item in
                        (suite.get("case_states") or {}).values()
                        if isinstance(item, dict)]
            pids = [int(item.get("worker_pid")) for item in
                    (suite.get("case_states") or {}).values()
                    if isinstance(item, dict) and item.get("worker_pid")]
            live_pids = [
                int(item["worker_pid"]) for item in
                (suite.get("case_states") or {}).values()
                if isinstance(item, dict) and item.get("worker_pid")
                and str(item.get("status")) not in TERMINAL_STATUS
                and _pid_alive(int(item["worker_pid"]), item.get("started_at"))
            ]
            target.update({"suite_status": suite.get("status"),
                           "case_statuses": statuses, "worker_pids": pids,
                           "live_worker_pids": live_pids})
            terminal_suite = str(suite.get("status")) in {
                "finished", "failed", "stopped", "harness_contaminated"}
            if not terminal_suite or live_pids:
                target["status"] = "blocked_active_suite"
                blockers.append(f"{name}: active suite or worker")
                continue
            target["status"] = "ready_to_delete"

    if blockers:
        report["status"] = "blocked"
        report["blockers"] = blockers
        report["finished_at"] = now()
        write_json(new_bundle_root / "previous-run-cleanup.json", report)
        raise SystemExit("[multi] 历史测试现场清理预检失败：" + "；".join(blockers))
    report["status"] = "deleting"
    write_json(new_bundle_root / "previous-run-cleanup.json", report)
    cleanup_warnings: list[str] = []
    for target in report["targets"]:
        removed: list[str] = []
        target["deletion_attempts"] = []
        if target.get("layout") == "registered_neutral":
            paths = [Path(p) for p in (target.get("cleanup_paths") or []) if Path(p).is_dir()]
        else:
            workspace_path = Path(target["workspace"])
            paths = [p for p in (workspace_path, requirement_system_root(workspace_path)) if p.is_dir()]
        failure = None
        for target_path in paths:
            # 每一次删除的全部尝试先进报告，再看成没成：失败不能把已有的尝试记录一起带走
            outcome = _remove_tree_with_recovery(target_path)
            target["deletion_attempts"].append({"path": str(target_path), **outcome})
            write_json(new_bundle_root / "previous-run-cleanup.json", report)
            if not outcome["removed"]:
                failure = outcome["error"] or f"删除后仍在: {target_path}"
                break
            removed.append(str(target_path))
        target["removed"] = removed
        if failure:
            target["status"] = "retained_cleanup_warning"
            target["warning"] = failure
            cleanup_warnings.append(f"{target['suite_id']}: {failure}")
        else:
            target["status"] = "deleted"
        write_json(new_bundle_root / "previous-run-cleanup.json", report)
    report["status"] = "completed_with_warnings" if cleanup_warnings else "completed"
    report["warnings"] = cleanup_warnings
    report["errors"] = []
    report["finished_at"] = now()
    write_json(new_bundle_root / "previous-run-cleanup.json", report)
    return report


def append_event(suite: dict[str, Any], name: str, **details: Any) -> None:
    events = suite.setdefault("events", [])
    events.append({"at": now(), "name": name, **details})
    if len(events) > 200:
        del events[:-200]


def append_case_observation(suite: dict[str, Any], case_id: str,
                            observation: dict[str, Any]) -> None:
    """Persist an uncapped per-Case observation outside suite.json."""
    case_root = Path(str(suite["bundle_root"])) / "cases" / case_id
    path = case_root / "observations.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {"at": now(), "case": case_id, **observation}
    with path.open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(payload, ensure_ascii=False) + "\n")


def save_suite(path: Path, suite: dict[str, Any]) -> None:
    suite["updated_at"] = now()
    write_json(path, suite)


def load_suite(suite_id: str) -> tuple[Path, dict[str, Any]]:
    path = suite_path(suite_id)
    suite = read_json(path / "suite.json")
    if not isinstance(suite, dict):
        raise SystemExit(f"[multi] 找不到 suite: {suite_id}")
    set_suite_environment(suite)
    return path, suite


def text_from_file(path: Path) -> str:
    """回话原文：UTF-8 文件里的全部内容，只去掉文件末尾那一个换行。从文件读不经 shell，以 `/` 开头的话、多行与引号都按原样。"""
    text = path.read_text(encoding="utf-8")
    return text[:-2] if text.endswith("\r\n") else text[:-1] if text.endswith("\n") else text


def invoke_case(case_id: str, command: str, *args: str,
                suite: dict[str, Any] | None = None) -> tuple[int, dict[str, Any] | None, str, str]:
    """Call the existing runner without an outer timeout or a pipe.

    The runner owns soft/hard timeout behavior.  This function only waits for
    its control command, and polling concurrency is provided by the suite
    scheduler rather than by shell pipelines.
    """
    environment = (_clean_subprocess_env() if suite is None
                   else suite_environment(suite, case_id))
    run_script = RUN_CASE
    cwd = REPO_ROOT
    if suite is not None:
        case = suite.get("case_states", {}).get(case_id) or {}
        if str(case.get("workspace") or "").strip():
            cwd = _validated_case_workspace(suite, case)
    result = subprocess.run(
        [sys.executable, str(run_script), case_id, command, *args],
        cwd=str(cwd), capture_output=True, text=True,
        encoding="utf-8", errors="replace", check=False,
        env=environment,
    )
    stdout = result.stdout.strip()
    stderr = result.stderr.strip()
    payload: dict[str, Any] | None = None
    if stdout:
        try:
            value = json.loads(stdout)
            if isinstance(value, dict):
                payload = value
        except json.JSONDecodeError:
            pass
    return result.returncode, payload, stdout, stderr


def suite_environment(suite: dict[str, Any], case_id: str | None = None) -> dict[str, str]:
    environment = _clean_subprocess_env()
    bundle_root = str(suite.get("bundle_root") or "").strip()
    if bundle_root:
        environment[run_layout.RUN_BUNDLE_ENV] = bundle_root
        environment[run_layout.BUNDLE_ALLOWED_ROOT_ENV] = str(OUT_ROOT.resolve())
        control_root = str(suite.get("control_root") or "").strip()
        if control_root:
            environment[run_layout.RUN_CONTROL_ENV] = str(Path(control_root).resolve())
        else:
            environment.pop(run_layout.RUN_CONTROL_ENV, None)
    if suite.get("cli_registry"):
        environment[CLI_REGISTRY_ENV] = str(suite["cli_registry"])
    else:
        environment.pop(CLI_REGISTRY_ENV, None)
    environment.pop(REQUIREMENT_SYSTEM_ENV, None)
    if case_id:
        case = suite.get("case_states", {}).get(case_id) or {}
        workspace = str(case.get("workspace") or "").strip()
        if workspace:
            environment["STORY_WORKSPACE_ROOT"] = str(Path(workspace).resolve())
            environment["STORY_ISOLATED_WORKSPACE"] = "1"
            # 需求系统指向本 Case 自己那份快照——它在 workspace **之外**，
            # 被测侧只能从这个环境变量知道它在哪。没有快照的 Case 不设这个变量：
            # 让 `story.js` 自己报「系统不可达」，比指向一个空目录报「查无此单」诚实。
            workspace_root = Path(str(suite.get("workspace_root")
                                      or Path(workspace).resolve().parent))
            system = requirement_system_path(workspace_root, case_id)
            if system.is_dir():
                environment[REQUIREMENT_SYSTEM_ENV] = str(system)
    else:
        environment.pop("STORY_WORKSPACE_ROOT", None)
        environment.pop("STORY_ISOLATED_WORKSPACE", None)
    # **这个变量绝不能空着交出去。** 空着 `story.js` 会落到它自己的默认目录，
    # 读到什么取决于那里恰好放了什么（人手跑用的单据由 `bootstrap_local_story.py` 装在
    # 维护域 `test/requirement-system`）。装置一旦读到别的单据，测的就不是本 Case 的输入了，
    # 而且一声不吭。所以没有快照时显式指向一个保证不存在的路径：
    # `story.js` 照旧报「需求系统不可达」，那是原本就要的诚实失败。
    environment.setdefault(REQUIREMENT_SYSTEM_ENV, NO_REQUIREMENT_SYSTEM)
    return environment


def active_records(suite: dict[str, Any]) -> list[dict[str, Any]]:
    records = [refresh_record(record) for record in suite.get("case_states", {}).values()]
    return [record for record in records if record.get("status") in ACTIVE_STATUS]


def start_block_reason(case: dict[str, Any], suite: dict[str, Any]) -> str | None:
    for dependency in case.get("wait_for_cases", []):
        dependency_record = suite.get("case_states", {}).get(dependency)
        if dependency_record and dependency_record.get("status") not in TERMINAL_STATUS:
            return f"continuation_barrier:{dependency}"
    active = active_records(suite)
    if len(active) >= int(suite["jobs"]):
        return "jobs_limit"
    for other in active:
        if other["case"] == case["case"]:
            return "case_already_active"
        if other["feature"] == case["feature"]:
            return f"same_feature:{other['case']}"
    return None


def dsh_host_problem(cli_name: str, seed: dict[str, Any], capabilities: dict[str, Any]) -> str | None:
    """固定 DSH 路径的起跑前置：所选 CLI 为 dsh 时，对应正式 Framework adapter 必须为 deepseek-harness——
    播种成功、activeAdapter 为 deepseek-harness、adapter.yaml 可读；阶段独核改由正式原生执行器承接，不再要求旧 verifier_subagent。"""
    if cli_name != "dsh":
        return None
    want_adapter = CLI_ADAPTER_MAP.get(cli_name, cli_name)
    if seed.get("status") != "seeded":
        return f"dsh（{want_adapter}）的个人 adapter 没播种成功（{seed.get('status') or '没有结果'}）：{str(seed.get('reason') or '').strip()[-300:]}"
    if seed.get("adapter") != want_adapter:
        return f"所选宿主是 dsh（{want_adapter}），工程的 activeAdapter 却是 {seed.get('adapter')}：不拿另一个宿主的能力起跑"
    declared = capabilities.get("declared") or {}
    if "unreadable" in declared:
        return f"{want_adapter} adapter 的声明读不出：{declared.get('unreadable')}"
    return None


def start_one(case: dict[str, Any], suite: dict[str, Any]) -> None:
    """Start one Case and confirm it before the scheduler advances.

    Initial starts are deliberately serial even though confirmed workers run
    concurrently.  A lost control response is recovered by adopting the
    matching active run; otherwise the bounded retry history remains evidence.
    """
    case_id = str(case["case"])
    selected = select_healthy_cli(suite, int(case.get("cli_config_index") or 0))
    if selected is None:
        case["status"] = "cli_config_exhausted"
        case["retry_finalized"] = True
        case["retry_state"] = {"phase": "exhausted",
                               "reason": "no_healthy_cli_configuration",
                               "at": now()}
        case["last_error"] = {"failure_kind": "auth_required",
                              "reason": "no_healthy_cli_configuration"}
        return
    config_index, config_id = selected
    case["cli_config_index"] = config_index
    case["cli_config_id"] = config_id
    if not case.get("workspace"):
        try:
            create_case_workspace(suite, case)
        except (OSError, SystemExit) as exc:
            case["status"] = "coordinator_start_failed"
            case["last_error"] = {"workspace": str(exc)}
            append_event(suite, "case_workspace_failed", case=case_id, error=str(exc))
            return
    cli_name = suite_cli_configurations(suite)[config_index]["name"]
    seed = case.get("adapter_seed") or {}
    # 换了 CLI 或上次没播成都重新播种：失败的播种不是可沿用的结果
    if seed.get("cli") != cli_name or seed.get("status") == "failed":
        seed = seed_agent_adapter(suite, case, cli_name)
        append_event(suite, "case_adapter_seeded", case=case_id, **seed)
    # 这个 Case 实际的宿主能力：按播种后的 activeAdapter 读（没播成按所选 CLI 名），随起跑记录保存
    actual = seed.get("adapter") or cli_name
    case["host_capabilities"] = host_capabilities(Path(str(case["workspace"])), actual)
    git_boundary = ensure_case_git(suite, case)
    append_event(suite, "case_git_boundary", case=case_id, **git_boundary)
    if git_boundary["status"] != "ready":
        case["status"] = "coordinator_start_failed"
        case["last_error"] = {"git_boundary": git_boundary["reason"]}
        return
    host = dsh_host_problem(cli_name, seed, case["host_capabilities"])
    if host:
        case["status"] = "coordinator_start_failed"
        case["last_error"] = {"adapter_seed": host}
        append_event(suite, "case_host_mismatch", case=case_id, reason=host)
        return
    override_args: list[str] = []
    if case.get("requested_start_phase") and case["requested_start_phase"] != case.get("start_phase"):
        override_args.extend(("--start-phase", str(case["requested_start_phase"])))
    if case.get("requested_end_at"):
        override_args.extend(("--end-at", str(case["requested_end_at"])))
    if case.get("authorize_update"):
        override_args.append("--authorize-update")
    override_args.extend(("--cli-config", config_id))
    history = case.setdefault("start_history", [])
    for attempt in range(1, START_MAX_ATTEMPTS + 1):
        case["start_attempts"] = attempt
        returncode, payload, stdout, stderr = invoke_case(
            case_id, "start", *override_args, suite=suite)
        case["last_poll_at"] = now()
        entry = {
            "attempt": attempt, "at": now(), "returncode": returncode,
            "stdout": stdout[-4000:], "stderr": stderr[-4000:],
        }
        if returncode == 0 and payload and payload.get("ok") is not False \
                and payload.get("run_id"):
            case["status"] = str(payload.get("status") or "starting")
            case["run_id"] = payload.get("run_id")
            case["worker_pid"] = payload.get("worker_pid")
            case["last_error"] = None
            attempt = {
                "attempt": len(case.setdefault("attempts", [])) + 1,
                "cli_config_id": config_id,
                "run_id": case["run_id"], "started_at": now(),
                "status": case["status"],
            }
            case["attempts"].append(attempt)
            case["current_attempt"] = attempt["attempt"]
            entry["result"] = "confirmed"
            entry["run_id"] = case["run_id"]
            history.append(entry)
            append_event(suite, "case_started", case=case_id,
                         attempt=attempt, run_id=case.get("run_id"),
                         status=case.get("status"))
            append_case_observation(suite, case_id, {
                "kind": "startup", "result": "confirmed", **entry})
            refresh_record(case)
            return

        # The worker may have started even when its control response was lost.
        adopted = run_pointer_state(case_id)
        if adopted and adopted.get("status") in ACTIVE_STATUS and adopted.get("run_id"):
            case["status"] = str(adopted["status"])
            case["run_id"] = adopted.get("run_id")
            case["worker_pid"] = adopted.get("pid")
            case["last_error"] = None
            attempt_record = {
                "attempt": len(case.setdefault("attempts", [])) + 1,
                "cli_config_id": config_id,
                "run_id": case["run_id"], "started_at": now(),
                "status": case["status"], "start_recovered": True,
            }
            case["attempts"].append(attempt_record)
            case["current_attempt"] = attempt_record["attempt"]
            entry["result"] = "adopted_active_run"
            entry["run_id"] = case["run_id"]
            history.append(entry)
            append_event(suite, "case_start_recovered", case=case_id,
                         attempt=attempt, run_id=case.get("run_id"))
            append_case_observation(suite, case_id, {
                "kind": "startup", "result": "adopted_active_run", **entry})
            return

        entry["result"] = "retry" if attempt < START_MAX_ATTEMPTS else "exhausted"
        history.append(entry)
        append_event(suite, "case_start_attempt_failed", case=case_id,
                     attempt=attempt, returncode=returncode,
                     result=entry["result"])
        append_case_observation(suite, case_id, {
            "kind": "startup", **entry})

    case["status"] = "coordinator_start_failed"
    case["last_error"] = history[-1] if history else {"error": "start_failed"}
    append_event(suite, "case_start_failed", case=case_id,
                 attempts=START_MAX_ATTEMPTS)


NEUTRAL_CONTINUATION_TEXT = "继续按当前已授权任务推进，不要扩大范围；只有遇到需要我拍板的真实业务问题时再停下来问。"
_VOLATILE_TIME_KEYS = frozenset({
    "inputs_at", "opened_at", "closed_at", "restored_at", "created_at", "updated_at",
    "registered_at", "fetchedAt", "at", "timestamp", "probed_at", "delivered_at",
    "detected_at", "received_at", "awaiting_since", "elapsed", "elapsed_sec",
    "lease_expires_at", "lease_expires_epoch", "worker_pid", "log", "logs",
    "synthetic_notice", "warning", "warnings",
})


def _strip_volatile_fields(obj: Any) -> Any:
    if isinstance(obj, dict):
        return {k: _strip_volatile_fields(v) for k, v in sorted(obj.items()) if k not in _VOLATILE_TIME_KEYS}
    if isinstance(obj, list):
        return [_strip_volatile_fields(x) for x in obj]
    return obj


def _find_installed_story_cli(workspace: Path) -> Path | None:
    for rel in (
        Path("doc/extensions/devops/base/skills/story/scripts/core/story-cli.mjs"),
        Path("doc/extensions/base/skills/story/scripts/core/story-cli.mjs"),
    ):
        cand = workspace / rel
        if cand.is_file():
            return cand
    return None


def probe_story_cli_status(workspace: Path | str | None, feature: str, *,
                           timeout: float = STORY_CLI_PROBE_TIMEOUT_SEC) -> dict[str, Any]:
    """纯 Node 5 秒只读探针：调用被测工作区已安装的 `story-cli status --json`，不加载 ts-node。"""
    ws_text = str(workspace or "").strip()
    feat = str(feature or "").strip()
    if not ws_text or not feat:
        return {"ok": False, "available": False, "error": "workspace_or_feature_missing"}
    ws = Path(ws_text)
    script = _find_installed_story_cli(ws)
    if script is None:
        return {"ok": False, "available": False, "error": "story_cli_not_found"}
    limit = min(float(timeout), STORY_CLI_PROBE_TIMEOUT_SEC)
    try:
        proc = subprocess.run(
            ["node", str(script), "status", "--feature", feat, "--project-root", str(ws), "--json"],
            cwd=str(ws), capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=limit, env=_clean_subprocess_env(ceiling=ws.parent),
        )
    except subprocess.TimeoutExpired:
        return {"ok": False, "available": True, "error": f"timeout_after_{limit}s"}
    except OSError as exc:
        return {"ok": False, "available": True, "error": f"exec_error:{exc}"}
    lines = [ln.strip() for ln in (proc.stdout or "").splitlines() if ln.strip().startswith("{")]
    if proc.returncode != 0:
        return {
            "ok": False, "available": True, "returncode": proc.returncode,
            "error": (lines[-1] if lines else (proc.stderr or proc.stdout or f"exit_{proc.returncode}")[-400:]),
        }
    if not lines:
        return {"ok": False, "available": True, "error": "malformed_json_empty"}
    try:
        data = json.loads(lines[-1])
    except ValueError as exc:
        return {"ok": False, "available": True, "error": f"malformed_json:{exc}"}
    if not isinstance(data, dict) or data.get("ok") is False:
        return {"ok": False, "available": True, "error": str((data or {}).get("error") or "status_not_ok")}
    pending = data.get("pending_question") if isinstance(data.get("pending_question"), dict) else {}
    return {
        "ok": True,
        "available": True,
        "stage": data.get("stage"),
        "outcome": data.get("outcome"),
        "kind": data.get("kind") or pending.get("kind"),
        "next": data.get("next"),
        "question": data.get("question") or pending.get("id"),
        "basis": data.get("basis") or pending.get("basis"),
        "prompt": data.get("prompt"),
        "reason": data.get("reason"),
        "publish_state": data.get("publish_state") if isinstance(data.get("publish_state"), dict) else None,
        "work_remaining": data.get("work_remaining"),
        "probed_at": now(),
    }


def _structured_question_from_probe(probe: dict[str, Any] | None) -> tuple[str | None, str | None]:
    if not isinstance(probe, dict) or not probe.get("ok"):
        return None, None
    if probe.get("outcome") != "wait":
        return None, None
    kind = str(probe.get("kind") or "").strip()
    q_id = str(probe.get("question") or "").strip()
    basis = str(probe.get("basis") or "").strip()
    if kind and kind != "human_question" and not (q_id and basis):
        return None, None
    if q_id and basis:
        return q_id, basis
    return None, None


def answered_question(record: dict[str, Any], q_id: str | None, basis: str | None,
                      segment: str | None = None) -> dict[str, Any] | None:
    if not q_id or not basis:
        return None
    seg = str(segment if segment is not None else current_segment(record))
    for item in reversed(record.get("answered_questions") or []):
        if (
            str(item.get("segment") or "initial") == seg
            and str(item.get("id") or "") == str(q_id)
            and str(item.get("basis") or "") == str(basis)
        ):
            return item
    return None


_SUBSTANTIVE_EXCLUDE_KEYS = _VOLATILE_TIME_KEYS | frozenset({
    "error", "errors", "error_message", "problem", "problems", "reason", "reasons",
})


def _strip_substantive_noise(obj: Any) -> Any:
    if isinstance(obj, dict):
        return {
            k: _strip_substantive_noise(v)
            for k, v in sorted(obj.items())
            if k not in _SUBSTANTIVE_EXCLUDE_KEYS
        }
    if isinstance(obj, list):
        return [_strip_substantive_noise(x) for x in obj]
    return obj


def _canonical_artifact_digest(fp: Path, *, strip_prose_noise: bool = False) -> Any:
    """对产物算结构化/去空白版式摘要：仅格式化、换行、时间戳或日志变动不改变摘要，实质正文/状态变动必变。"""
    if not fp.is_file():
        return None
    suffix = fp.suffix.lower()
    strip_fn = _strip_substantive_noise if strip_prose_noise else _strip_volatile_fields
    try:
        text = fp.read_text(encoding="utf-8").lstrip("\ufeff")
    except (OSError, UnicodeDecodeError):
        return hashlib.sha256(fp.read_bytes()).hexdigest()
    if suffix == ".json":
        try:
            return strip_fn(json.loads(text))
        except ValueError:
            pass
    elif suffix in (".yaml", ".yml"):
        try:
            return strip_fn(yaml.safe_load(text))
        except yaml.YAMLError:
            pass
    lines = [" ".join(line.split()) for line in text.replace("\r\n", "\n").split("\n")]
    compact = "\n".join(line for line in lines if line)
    return hashlib.sha256(compact.encode("utf-8")).hexdigest()


def _substantive_progress_snapshot(record: dict[str, Any]) -> dict[str, Any]:
    """提取不含自由文本/报错措辞、不含目录全扫的结构化责任对象快照（供有向进展比对与停轮去重）。"""
    closure = record.get("closure") or {}
    reading = closure.get("reading") or {}
    pwr = closure.get("product_work_remaining") or {}
    ps = closure.get("publish_state")
    ps_snap = (
        {
            "state": ps.get("state"),
            "applicable": ps.get("applicable"),
            "status": str(ps.get("status") or "").strip().lower() or None,
            "archive_id": ps.get("archive_id"),
            "submitted": ps.get("submitted"),
            "archived": ps.get("archived"),
            "published": ps.get("published"),
            "readback_sha256": ps.get("readback_sha256") or None,
        }
        if isinstance(ps, dict)
        else None
    )
    probe = record.get("story_cli_status") if isinstance(record.get("story_cli_status"), dict) else {}
    probe_outcome = str(probe.get("outcome") or "").strip().lower() or None
    out_dir_text = str(record.get("out_dir") or "").strip()
    pending_reply_exists = bool(out_dir_text and (Path(out_dir_text) / "reply.json").is_file())
    unit_phases = []
    for u in (closure.get("units") or []):
        if not isinstance(u, dict):
            continue
        uid = str(u.get("change_unit_id") or u.get("feature_id") or "").strip()
        phases_out = {}
        for p in sorted((u.get("phases") or {}).keys()):
            ph_row = (u.get("phases") or {}).get(p) or {}
            native_ph = ph_row.get("native") if isinstance(ph_row.get("native"), dict) else {}
            verifier = native_ph.get("verifier") if isinstance(native_ph.get("verifier"), dict) else {}
            comp = native_ph.get("completion") if isinstance(native_ph.get("completion"), dict) else {}
            reused_valid = (
                ph_row.get("state") == "reused"
                and not (ph_row.get("missing") or [])
                and not (native_ph.get("unsatisfied") or [])
                and not (native_ph.get("issues") or [])
                and (
                    native_ph.get("proof_kind") != "evidence"
                    or (bool(comp.get("summary")) and bool(comp.get("closure")) and comp.get("verdict") == "PASS")
                )
            )
            phases_out[p] = {
                "state": ph_row.get("state"),
                "reused_valid": reused_valid,
                "review_ok": bool(verifier.get("ok")) or (comp.get("verdict") == "PASS" and bool(comp.get("closure"))),
                "review_verdict": verifier.get("verdict") or comp.get("verdict"),
                "review_subject_id": verifier.get("subject_id"),
            }
        unit_phases.append({
            "id": uid,
            "design": str(u.get("design") or "").strip() or None,
            "phases": phases_out,
        })
    ans_qs = [
        {
            "id": str(it.get("id") or ""),
            "basis": str(it.get("basis") or ""),
            "segment": str(it.get("segment") or ""),
            "run_id": str(it.get("run_id") or ""),
            "turn": str(it.get("turn") or ""),
        }
        for it in (record.get("answered_questions") or [])
        if isinstance(it, dict)
    ]
    ans_step_turns = [
        {
            "step": str(it.get("step") or ""),
            "run_id": str(it.get("run_id") or ""),
            "segment": str(it.get("segment") or ""),
            "turn": str(it.get("turn") or ""),
        }
        for it in (record.get("answered_step_turns") or [])
        if isinstance(it, dict)
    ]
    ans_human_turns = [
        {
            "run_id": str(it.get("run_id") or ""),
            "segment": str(it.get("segment") or ""),
            "turn": str(it.get("turn") or ""),
        }
        for it in (record.get("answered_human_turns") or [])
        if isinstance(it, dict) and str(it.get("turn") or "").strip()
    ]
    consumed_replies = sorted(
        {
            (
                str(it.get("run_id") or ""),
                str(it.get("segment") or ""),
                str(it.get("turn") or ""),
            )
            for it in (record.get("consumed_human_replies") or [])
            if isinstance(it, dict) and str(it.get("turn") or "").strip()
        }
    )
    reviews_raw = record.get("review_conclusions") if isinstance(record.get("review_conclusions"), list) else []
    reviews = [
        {
            "id": str(r.get("id") or r.get("subject_id") or r.get("phase") or ""),
            "received": bool(r.get("received", True)),
            "verdict": r.get("verdict"),
        }
        for r in reviews_raw
        if isinstance(r, dict)
    ]
    return {
        "closure_unknown": bool(closure.get("unknown")),
        "probe_outcome": probe_outcome,
        "reading_state": reading.get("state"),
        "reading_items": [
            [str(it.get("id") or ""), it.get("state")]
            for it in (reading.get("items") or [])
            if isinstance(it, dict)
        ],
        "has_remaining": pwr.get("has_remaining") if isinstance(pwr, dict) else None,
        "publish_state": ps_snap,
        "unit_phases": unit_phases,
        "pending_host_check_count": _pending_host_check_count(record),
        "answered_questions": ans_qs,
        "answered_questions_count": len(ans_qs),
        "answered_steps": sorted(str(x) for x in (record.get("answered_steps") or [])),
        "answered_step_turns": ans_step_turns,
        "answered_human_turns": ans_human_turns,
        "consumed_human_replies": [list(t) for t in consumed_replies],
        "pending_reply_exists": pending_reply_exists,
        "last_reply_status": record.get("last_reply_status"),
        "review_conclusions": reviews,
    }


def _publish_readback_confirmed(ps: dict[str, Any] | None) -> bool:
    """仅当发布状态可核且携带真实远端读回摘要（readback_sha256）时确认已读回；
    禁止用状态词（submitted/archived/published）、裸布尔或登记摘要代签远端读回。"""
    if not isinstance(ps, dict):
        return False
    if ps.get("state") in (None, "unknown", "mismatch"):
        return False
    return bool(str(ps.get("readback_sha256") or "").strip())


def _analyze_directional_progress(prev_snap: dict[str, Any] | None, cur_snap: dict[str, Any]) -> dict[str, Any]:
    """仅识别同一责任对象的有方向解阻/闭合/首次读回/已收审查与已收回答；
    绝不因 ready->blocked、新增阻断、未收首答、仅 target_closed 翻真、状态同义改写、阶段数变化或任意文件变动重置。
    两类变化并存时同时返回 progressed_objects 与 coexisting_blockers，不掩盖新增阻断。"""
    if not isinstance(prev_snap, dict):
        return {"progressed": False, "progressed_objects": [], "coexisting_blockers": []}

    blockers: list[str] = []
    if int(cur_snap.get("pending_host_check_count") or 0) > int(prev_snap.get("pending_host_check_count") or 0):
        blockers.append("isolation:pending_host_check_added")
    prev_out = str(prev_snap.get("probe_outcome") or "").strip().lower() or None
    cur_out = str(cur_snap.get("probe_outcome") or "").strip().lower() or None
    if cur_out == "blocked" and prev_out != "blocked":
        blockers.append(f"probe:{prev_out or 'unknown'}_to_blocked")

    prev_units = {str(u.get("id")): u for u in (prev_snap.get("unit_phases") or []) if isinstance(u, dict)}
    for u in (cur_snap.get("unit_phases") or []):
        if not isinstance(u, dict):
            continue
        uid = str(u.get("id") or "")
        pu = prev_units.get(uid)
        c_design = str(u.get("design") or "").strip().lower() or None
        if pu is None:
            if c_design in ("unconstructable", "blocked", "not_ready"):
                blockers.append(f"unit:{uid}:design:{c_design}")
        else:
            p_design = str(pu.get("design") or "").strip().lower() or None
            if p_design in ("constructable", "ready") and c_design in ("unconstructable", "blocked", "not_ready"):
                blockers.append(f"unit:{uid}:design:{p_design}_to_{c_design}")
            p_phases = pu.get("phases") or {}
            for ph, c_info in (u.get("phases") or {}).items():
                if isinstance(c_info, dict):
                    c_st = c_info.get("state")
                else:
                    c_st = c_info
                p_raw = p_phases.get(ph)
                p_st = p_raw.get("state") if isinstance(p_raw, dict) else p_raw
                if p_st in ("closed", "reused") and c_st == "open":
                    blockers.append(f"unit:{uid}:{ph}:regression_open")

    if cur_snap.get("closure_unknown") and not prev_snap.get("closure_unknown"):
        blockers.append("closure:entered_unknown")
        return {"progressed": False, "progressed_objects": [], "coexisting_blockers": blockers}
    if cur_snap.get("has_remaining") is None and prev_snap.get("has_remaining") is not None:
        blockers.append("product_work_remaining:entered_unknown")
        return {"progressed": False, "progressed_objects": [], "coexisting_blockers": blockers}
    if cur_snap.get("reading_state") == "unknown" and prev_snap.get("reading_state") not in (None, "unknown"):
        blockers.append("reading:entered_unknown")
        return {"progressed": False, "progressed_objects": [], "coexisting_blockers": blockers}

    progressed: list[str] = []

    # 1) 明确依赖/阻塞解除恢复 ready 或业务剩余清零
    if prev_out == "blocked" and cur_out in ("ready", "action", "complete"):
        progressed.append(f"probe:{prev_out}_to_{cur_out}")
    if prev_snap.get("has_remaining") is True and cur_snap.get("has_remaining") is False:
        progressed.append("product:work_remaining_closed")
    if int(cur_snap.get("pending_host_check_count") or 0) < int(prev_snap.get("pending_host_check_count") or 0):
        progressed.append("isolation:pending_host_check_cleared")

    # 2) 真实业务问题获答并已被本次 worker 实收（沿 run_id/segment/turn 与 human_reply + 非 auto_continue reply_consumed 配对，
    #    仅认该答复第一次实收；仅入队、旧轮、重复刷新、auto_continue 续话均不算）
    def _consumed_set(snap: dict[str, Any]) -> set[tuple[str, str, str]]:
        out: set[tuple[str, str, str]] = set()
        for it in (snap.get("consumed_human_replies") or []):
            if isinstance(it, (list, tuple)) and len(it) == 3:
                r, s, t = str(it[0] or "").strip(), str(it[1] or "").strip(), str(it[2] or "").strip()
                if r and s and t:
                    out.add((r, s, t))
            elif isinstance(it, dict):
                r = str(it.get("run_id") or "").strip()
                s = str(it.get("segment") or "").strip()
                t = str(it.get("turn") or "").strip()
                if r and s and t:
                    out.add((r, s, t))
        return out

    def _received_questions(snap: dict[str, Any]) -> set[tuple[str, str, str, str, str]]:
        cset = _consumed_set(snap)
        out: set[tuple[str, str, str, str, str]] = set()
        for q in (snap.get("answered_questions") or []):
            if not isinstance(q, dict):
                continue
            r = str(q.get("run_id") or "").strip()
            s = str(q.get("segment") or "").strip()
            t = str(q.get("turn") or "").strip()
            if r and s and t and (r, s, t) in cset:
                out.add((str(q.get("id") or ""), str(q.get("basis") or ""), s, r, t))
        return out

    def _received_steps(snap: dict[str, Any]) -> set[tuple[str, str, str, str]]:
        cset = _consumed_set(snap)
        out: set[tuple[str, str, str, str]] = set()
        for st in (snap.get("answered_step_turns") or []):
            if not isinstance(st, dict):
                continue
            step_id = str(st.get("step") or "").strip()
            r = str(st.get("run_id") or "").strip()
            s = str(st.get("segment") or "").strip()
            t = str(st.get("turn") or "").strip()
            if step_id and r and s and t and (r, s, t) in cset:
                out.add((step_id, r, s, t))
        return out

    def _received_human_turns(snap: dict[str, Any]) -> set[tuple[str, str, str]]:
        cset = _consumed_set(snap)
        out: set[tuple[str, str, str]] = set()
        for it in (snap.get("answered_human_turns") or []):
            if not isinstance(it, dict):
                continue
            r = str(it.get("run_id") or "").strip()
            s = str(it.get("segment") or "").strip()
            t = str(it.get("turn") or "").strip()
            if r and s and t and (r, s, t) in cset:
                out.add((r, s, t))
        return out

    prev_rec_qs = _received_questions(prev_snap)
    for qk in sorted(_received_questions(cur_snap) - prev_rec_qs):
        progressed.append(f"question:{qk[0] or qk[1]}:answered_received")
    prev_rec_steps = _received_steps(prev_snap)
    for sk in sorted(_received_steps(cur_snap) - prev_rec_steps):
        progressed.append(f"step:{sk[0]}:answered_received")
    prev_rec_human = _received_human_turns(prev_snap)
    for hk in sorted(_received_human_turns(cur_snap) - prev_rec_human):
        progressed.append(f"human_reply:{hk[2]}:answered_received")

    # 3) 阅读审查结论推进
    prev_rs = prev_snap.get("reading_state")
    cur_rs = cur_snap.get("reading_state")
    if cur_rs in ("complete", "not_applicable") and prev_rs not in (None, "complete", "not_applicable"):
        progressed.append("reading:complete")
    prev_ritems = {str(k): v for k, v in (prev_snap.get("reading_items") or [])}
    for k, v in (cur_snap.get("reading_items") or []):
        if v == "ready" and prev_ritems.get(str(k)) not in (None, "ready"):
            progressed.append(f"reading_item:{k}:ready")

    # 4) 同一发布件首次读回确认
    prev_ps = prev_snap.get("publish_state") if isinstance(prev_snap.get("publish_state"), dict) else None
    cur_ps = cur_snap.get("publish_state") if isinstance(cur_snap.get("publish_state"), dict) else None
    if not _publish_readback_confirmed(prev_ps) and _publish_readback_confirmed(cur_ps):
        progressed.append("publish:readback_confirmed")

    # 5) 已收新审查结论
    prev_revs = {
        str(r.get("id") or ""): r
        for r in (prev_snap.get("review_conclusions") or []) if isinstance(r, dict)
    }
    for r in (cur_snap.get("review_conclusions") or []):
        if not isinstance(r, dict):
            continue
        rid = str(r.get("id") or "")
        pr = prev_revs.get(rid)
        if r.get("received") and r.get("verdict") and (not pr or not pr.get("received") or pr.get("verdict") != r.get("verdict")):
            progressed.append(f"review:{rid}:received:{r.get('verdict')}")

    # 6) 同 CU 同义务/设计从阻断恢复 ready 或从 open 转为 closed / 有效 reused
    for u in (cur_snap.get("unit_phases") or []):
        if not isinstance(u, dict):
            continue
        uid = str(u.get("id") or "")
        pu = prev_units.get(uid)
        if pu is None:
            continue
        p_design = str(pu.get("design") or "").strip().lower() or None
        c_design = str(u.get("design") or "").strip().lower() or None
        if p_design in ("unconstructable", "blocked", "not_ready", "pending", "unknown") and c_design in ("constructable", "ready"):
            progressed.append(f"unit:{uid}:design_ready")
        prev_up = pu.get("phases") or {}
        for ph, c_info in (u.get("phases") or {}).items():
            c_raw = c_info if isinstance(c_info, dict) else {"state": c_info}
            p_raw = prev_up.get(ph)
            if not isinstance(p_raw, dict):
                p_raw = {"state": p_raw} if p_raw is not None else None
            if p_raw is None:
                continue
            p_st = p_raw.get("state")
            c_st = c_raw.get("state")
            if p_st in ("open", "pending", "missing") and (c_st == "closed" or (c_st == "reused" and bool(c_raw.get("reused_valid", True)))):
                progressed.append(f"unit:{uid}:{ph}:{c_st}")
            elif c_raw.get("review_ok") and c_raw.get("review_subject_id") and (
                not p_raw.get("review_ok") or p_raw.get("review_subject_id") != c_raw.get("review_subject_id")
            ):
                progressed.append(f"unit:{uid}:{ph}:review_received:{c_raw.get('review_subject_id')}")

    return {
        "progressed": bool(progressed),
        "progressed_objects": progressed,
        "coexisting_blockers": blockers,
    }


def _authorized_work_remains(record: dict[str, Any], probe: dict[str, Any] | None) -> bool | None:
    """仅读取结构化 work_remaining（`closure.product_work_remaining.has_remaining` 与 `probe.work_remaining`）：
    明确有已获准待办返回 True，明确已完成返回 False，未提供结构化布尔值返回 None。"""
    probe_rem: bool | None = None
    if isinstance(probe, dict) and probe.get("ok"):
        wr = probe.get("work_remaining")
        if isinstance(wr, bool):
            probe_rem = wr
        elif isinstance(wr, dict) and isinstance(wr.get("has_remaining"), bool):
            probe_rem = wr["has_remaining"]
    closure = record.get("closure") or {}
    pwr = closure.get("product_work_remaining")
    closure_rem: bool | None = (
        pwr.get("has_remaining")
        if isinstance(pwr, dict) and isinstance(pwr.get("has_remaining"), bool)
        else None
    )
    if probe_rem is False:
        return False
    if probe_rem is True:
        return True
    return closure_rem


def _question_classification(record: dict[str, Any], probe: dict[str, Any] | None) -> str:
    """区分结构化真问（structured）/ 公开非空停轮提示（nl）/ 明确无问（no_question）/ 无法确认（unknown）。"""
    awaiting = record.get("last_awaiting") or {}
    if awaiting.get("prompt_complete") is False:
        return "unknown"
    q_id, q_basis = _structured_question_from_probe(probe)
    if q_id and q_basis:
        return "structured"
    prompt = str(awaiting.get("prompt") or awaiting.get("message") or "").strip()
    if prompt:
        return "nl"
    if isinstance(probe, dict) and probe.get("ok") and awaiting.get("no_question") is True:
        return "no_question"
    return "unknown"


def _neutral_continuation_problem(
    record: dict[str, Any],
    probe: dict[str, Any] | None,
    *,
    allow_nl: bool,
) -> tuple[str | None, str]:
    """统一核验当前等待态是否允许发 neutral 续行：
    - 拒绝 prompt_complete=False、structured、unknown；
    - 自动有界停轮（allow_nl=False）仅允许 `no_question`；
    - 人工宿主/观察者判定 neutral（allow_nl=True）允许 `no_question` 或经宿主确认的非空 `nl`；
    - 两者均须满足 `has_remaining is True` 且 live story-cli 可执行（outcome not in ('blocked', 'wait')）。"""
    awaiting = record.get("last_awaiting") or {}
    if awaiting.get("prompt_complete") is False:
        return "当前实问原文不完整（prompt_complete=False），禁止发送 neutral 续行", "unknown"
    cls = _question_classification(record, probe)
    if cls == "structured":
        return "当前存在结构化待答问题（structured），禁止用 neutral 续行代替回答", cls
    if cls == "unknown":
        return "当前提问状态未确认（unknown：缺少完整提示或 live story-cli 无问证明），禁止发送 neutral 续行", cls
    if cls == "nl" and not allow_nl:
        return "当前存在非空公开停轮提示（nl / 待判断公开提示），自动有界停轮不得越权发送 neutral", cls
    work_rem = _authorized_work_remains(record, probe)
    if work_rem is False:
        return "当前已无剩余已获准工作（has_remaining=False），禁止继续 neutral 续行", cls
    if work_rem is not True:
        return "无法确认产品仍有已获准剩余工作（has_remaining 未知），禁止发送 neutral 续行", cls
    if isinstance(probe, dict):
        if not probe.get("ok"):
            return f"live story-cli 探测未通过（{probe.get('error') or 'probe_not_ok'}），禁止发送 neutral 续行", cls
        if probe.get("outcome") in ("blocked", "wait"):
            return f"当前 story-cli 状态不可直接续行（outcome={probe.get('outcome')}），禁止发送 neutral 续行", cls
    elif cls == "no_question":
        return "缺少 live story-cli 探测结果，无法验证可继续无问状态", cls
    else:
        return "缺少 live story-cli 探测结果，无法验证当前可执行性（executable）", cls
    return None, cls


def _clear_stale_awaiting(record: dict[str, Any], *, keep_history: bool = True) -> None:
    if keep_history and record.get("last_adaptive_request"):
        record["last_cleared_request"] = record.get("last_adaptive_request")
    record["last_awaiting"] = None
    record["last_adaptive_request"] = None
    if record.get("interaction_state") == "adaptive_reply_required":
        record["interaction_state"] = "idle"
    if record.get("last_reply_status") == "adaptive_reply_required":
        record["last_reply_status"] = None


def _reconcile_stall_state_on_refresh(record: dict[str, Any]) -> None:
    """在 refresh_record 刷新 worker 实收事件与最新闭包后，仅凭已证实方向进展清零停滞窗一次；
    仅入队、未消费、分类发现 structured 问题或重复刷新绝不提前清窗。"""
    stall_now = record.get("stall_state")
    if not isinstance(stall_now, dict):
        return
    seg = current_segment(record)
    if stall_now.get("segment") != seg:
        return
    wins_now = list(stall_now.get("stalled_windows") or [])
    if not wins_now:
        return
    prev_snap = wins_now[-1].get("snapshot")
    if not isinstance(prev_snap, dict):
        return
    analysis = _analyze_directional_progress(prev_snap, _substantive_progress_snapshot(record))
    if analysis["progressed"]:
        record["stall_state"] = {
            "segment": seg, "stalled_windows": [], "status": "active",
            "reset_by": "verified_progress",
            "progressed_objects": analysis["progressed_objects"],
            **({"coexisting_blockers": analysis["coexisting_blockers"]} if analysis["coexisting_blockers"] else {}),
        }
        record["stalled_no_question"] = False
    elif analysis["coexisting_blockers"]:
        record["stall_state"] = {**stall_now, "coexisting_blockers": analysis["coexisting_blockers"]}
        record["stall_blockers"] = analysis["coexisting_blockers"]


def _prepare_neutral_stall_window(record: dict[str, Any], *, run_id: str, seg: str, turn: str,
                                  cls: str = "no_question") -> dict[str, Any]:
    cur_snap = _substantive_progress_snapshot(record)
    cur_digest = hashlib.sha256(json.dumps(cur_snap, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()[:24]
    stall = record.get("stall_state") or {"segment": seg, "stalled_windows": [], "status": "active"}
    if stall.get("segment") != seg:
        stall = {"segment": seg, "stalled_windows": [], "status": "active"}
    windows = list(stall.get("stalled_windows") or [])
    win_key = (run_id, seg, turn)
    # 先按 (run_id, segment, turn) 去重，避免同窗重入先被进展分支清空计数
    if any((str(w.get("run_id") or ""), str(w.get("segment") or ""), str(w.get("turn") or "")) == win_key for w in windows):
        return {
            "action": "duplicate", "stall": stall, "windows": windows,
            "cur_digest": cur_digest, "cur_snap": cur_snap,
            "progressed_objects": [], "coexisting_blockers": list(stall.get("coexisting_blockers") or []),
        }
    analysis = _analyze_directional_progress(windows[-1].get("snapshot") if windows else None, cur_snap)
    progressed_objects = list(analysis["progressed_objects"])
    coexisting_blockers = list(analysis["coexisting_blockers"])
    if windows and analysis["progressed"]:
        windows = []
        stall = {
            "segment": seg, "stalled_windows": [], "status": "active",
            "reset_by": "verified_progress",
            "progressed_objects": progressed_objects,
            **({"coexisting_blockers": coexisting_blockers} if coexisting_blockers else {}),
        }
        record["stalled_no_question"] = False
    elif coexisting_blockers:
        stall = {**stall, "coexisting_blockers": coexisting_blockers}
    if coexisting_blockers:
        record["stall_blockers"] = coexisting_blockers
    if len(windows) >= MAX_NEUTRAL_STALL_NUDGES:
        return {
            "action": "limit_reached", "stall": stall, "windows": windows,
            "cur_digest": cur_digest, "cur_snap": cur_snap,
            "progressed_objects": progressed_objects, "coexisting_blockers": coexisting_blockers,
        }
    return {
        "action": "allow", "stall": stall, "windows": windows,
        "cur_digest": cur_digest, "cur_snap": cur_snap,
        "progressed_objects": progressed_objects, "coexisting_blockers": coexisting_blockers,
    }


def _stop_stalled_no_question(
    record: dict[str, Any],
    suite: dict[str, Any],
    *,
    run_id: str,
    seg: str,
    turn: str,
    windows: list[dict[str, Any]],
    cur_digest: str,
    cur_snap: dict[str, Any] | None = None,
    source: str,
) -> list[dict[str, Any]]:
    next_windows = list(windows)
    next_windows.append({
        "run_id": run_id, "segment": seg, "turn": turn, "digest": cur_digest,
        **({"snapshot": cur_snap} if cur_snap is not None else {}),
        "at": now(), "action": "stalled_no_question", "source": source,
    })
    record["stall_state"] = {"segment": seg, "stalled_windows": next_windows, "status": "stalled_no_question"}
    record["stalled_no_question"] = True
    record["interaction_state"] = "stalled_no_question"
    record["last_reply_status"] = "stalled_no_question"
    append_event(suite, "stalled_no_question", case=record["case"], run_id=run_id, segment=seg, turn=turn, windows=next_windows, source=source)
    append_case_observation(suite, str(record["case"]), {
        "kind": "stalled_no_question", "run_id": run_id, "segment": seg, "turn": turn, "windows": next_windows, "source": source,
    })
    return next_windows


def _handle_bounded_stall(record: dict[str, Any], suite: dict[str, Any], probe: dict[str, Any] | None) -> bool:
    """非终态 `story_gate` 且已确认无真问、未命中隔离阻断时执行有界中性续行；
    先按 (run_id, segment, turn) 去重再判无问/进展，第 3 次停在 `stalled_no_question`。
    返回 True 表示该等待窗口已由停轮分支接管（不再派发 `adaptive_reply_required`）。"""
    awaiting = record.get("last_awaiting") or {}
    if record.get("status") != WAITING_STATUS or str(awaiting.get("kind") or "") != "story_gate":
        return False
    if _isolation_action_block(record):
        return False
    seg = current_segment(record)
    run_id = str(record.get("run_id") or "")
    turn = str(awaiting.get("turn") or "")
    stall_now = record.get("stall_state") or {}
    wins_now = list(stall_now.get("stalled_windows") or []) if stall_now.get("segment") == seg else []
    win_key = (run_id, seg, turn)
    is_dup_window = any(
        (str(w.get("run_id") or ""), str(w.get("segment") or ""), str(w.get("turn") or "")) == win_key
        for w in wins_now
    )
    cls = _question_classification(record, probe)
    if is_dup_window:
        if cls in ("structured", "nl", "unknown"):
            return False
        return True
    if cls in ("structured", "nl"):
        record["stall_unknown_reason"] = None
        if wins_now:
            analysis = _analyze_directional_progress(wins_now[-1].get("snapshot"), _substantive_progress_snapshot(record))
            if analysis["progressed"]:
                record["stall_state"] = {
                    "segment": seg, "stalled_windows": [], "status": "active", "reset_by": "verified_progress",
                    "progressed_objects": analysis["progressed_objects"],
                    **({"coexisting_blockers": analysis["coexisting_blockers"]} if analysis["coexisting_blockers"] else {}),
                }
                record["stalled_no_question"] = False
            elif analysis["coexisting_blockers"]:
                record["stall_state"] = {**stall_now, "coexisting_blockers": analysis["coexisting_blockers"]}
                record["stall_blockers"] = analysis["coexisting_blockers"]
        return False
    if cls == "unknown":
        if awaiting.get("prompt_complete") is False:
            record["stall_unknown_reason"] = awaiting.get("prompt_source") or "prompt_incomplete"
        elif isinstance(probe, dict) and not probe.get("ok"):
            record["stall_unknown_reason"] = probe.get("error") or "probe_not_ok"
        elif awaiting.get("no_question") is not True:
            record["stall_unknown_reason"] = "missing_no_question_proof"
        else:
            record["stall_unknown_reason"] = "unverified_prompt_or_probe"
        return False

    problem, _ = _neutral_continuation_problem(record, probe, allow_nl=False)
    if problem:
        work_rem = _authorized_work_remains(record, probe)
        if work_rem is False:
            record["stall_unknown_reason"] = "no_authorized_work_remaining"
        elif work_rem is not True:
            record["stall_unknown_reason"] = "authorized_work_remaining_unverified"
        else:
            record["stall_unknown_reason"] = f"probe_outcome_{(probe or {}).get('outcome') or 'blocked'}"
        return False

    record["stall_unknown_reason"] = None
    prep = _prepare_neutral_stall_window(record, run_id=run_id, seg=seg, turn=turn, cls=cls)
    cur_digest, cur_snap = prep["cur_digest"], prep["cur_snap"]
    stall, windows = prep["stall"], prep["windows"]
    if prep["action"] == "duplicate":
        record["stall_state"] = {**stall, "stalled_windows": windows}
        return True
    if prep["action"] == "limit_reached":
        _stop_stalled_no_question(
            record, suite, run_id=run_id, seg=seg, turn=turn,
            windows=windows, cur_digest=cur_digest, cur_snap=cur_snap, source="bounded_stall",
        )
        return True

    returncode, payload, _stdout, _stderr = invoke_case(
        str(record["case"]), "reply", "--text", NEUTRAL_CONTINUATION_TEXT,
        "--run-id", run_id, "--turn", turn, suite=suite,
    )
    accepted = returncode == 0 and bool((payload or {}).get("ok"))
    if not accepted:
        record["stall_state"] = {**stall, "stalled_windows": windows, "last_enqueue_error": (payload or {}).get("error") or f"rc={returncode}"}
        return True
    windows.append({
        "run_id": run_id, "segment": seg, "turn": turn, "digest": cur_digest,
        "snapshot": cur_snap, "at": now(), "action": "neutral_nudge", "source": "bounded_stall",
    })
    record["stall_state"] = {"segment": seg, "stalled_windows": windows, "status": "active"}
    record["stalled_no_question"] = False
    record["last_replied_turn"] = awaiting.get("turn")
    record["last_reply_status"] = "neutral_sent"
    append_case_observation(suite, str(record["case"]), {
        "kind": "interaction_reply", "mode": "bounded_neutral", "reply_kind": "neutral",
        "source": "bounded_stall", "observer_identity_status": "not_applicable",
        "segment": seg, "run_id": run_id, "turn": turn, "text": NEUTRAL_CONTINUATION_TEXT,
        "deliver": [], "covered_steps": [],
        "prompt": awaiting.get("prompt") or awaiting.get("message"),
        "result": "accepted", "stall_turn_index": len(windows), "digest": cur_digest,
    })
    return True


def is_new_gate(record: dict[str, Any]) -> bool:
    """当前等待的这一关，是不是还没回过？

    先检查当前 `(segment, question, basis)` 是否未答且未派，再看关卡编号 `last_awaiting.turn`；
    如果结构化 `(question, basis)` 已变为新 basis（即便同 turn），仍允许重开询问。
    """
    awaiting = record.get("last_awaiting") or {}
    turn = awaiting.get("turn")
    if turn is None:
        return False
    probe = record.get("story_cli_status")
    q_id, q_basis = _structured_question_from_probe(probe)
    seg = current_segment(record)
    if q_id and q_basis:
        if answered_question(record, q_id, q_basis, seg):
            return False
        prev_req = record.get("last_adaptive_request") or {}
        if (
            prev_req.get("structured_question_id") == q_id
            and prev_req.get("structured_question_basis") == q_basis
            and str(prev_req.get("segment") or "initial") == seg
            and str(prev_req.get("run_id") or "") == str(record.get("run_id") or "")
        ):
            return False
        return True
    return turn != record.get("last_replied_turn")


def step_phase_ready(step: dict[str, Any], record: dict[str, Any]) -> bool:
    """规划条目的阶段前提现在成立没有：没写阶段的总成立；`archived` 看流程契约；其余要当前阶段已知且一致。"""
    phase = str(step.get("expected_phase") or "")
    if not phase:
        return True
    if phase == "archived":
        return gate_phase_ready(record, "archived")
    current = record.get("current_phase")
    return current in ALL_PHASES and phase == current


#: 送达宿主的关键句（2.0.8 S10 + 2.0.9 S01）
HOST_POLICY_SENTENCE = (
    "按本案已经给出的事实与权限回答当前问题。技术安排由研发依实际工作决定。需要新增业务决定时说明缺少哪一项依据。"
    "宿主只扮演业务需求方回答有权决定的业务问题，不代定工程模块归属或实现方案；"
    "保存阻断现场、整理框架复现或采集运行证据均属维护宿主跑后职责，严禁作为对话指令下发给消费模型执行。"
)


def current_segment(record: dict[str, Any]) -> str:
    """本案当前所处的段：仅当配了 `after_initial=update` 且已正式进入 update 续跑时为 `update`，其余均为 `initial`。"""
    if record.get("after_initial") == "update" and (
        bool(record.get("resumed_update")) or record.get("checkpoint_stage") == "update"
    ):
        return "update"
    return "initial"


def candidate_steps(record: dict[str, Any]) -> list[dict[str, Any]]:
    """这一问可能相关的未答规划条目：必须同段（initial/update）、等待类型一致；
    `expected_phase` 与 `expected_turn` 只作软提示展示，不作筛选过滤或硬拒。"""
    awaiting = record.get("last_awaiting") or {}
    answered = set(record.get("answered_steps") or [])
    seg = current_segment(record)
    out = []
    for step in record.get("interaction_script") or []:
        step_seg = str(step.get("segment") or "initial")
        if step_seg != seg:
            continue
        kind = step.get("expected_kind")
        if str(step.get("id") or "") in answered or (kind and kind != awaiting.get("kind")):
            continue
        ready = step_phase_ready(step, record)
        item = {"id": step.get("id"), "text": step.get("text"), "deliver": list(step.get("deliver") or []),
                "segment": step_seg, "expected_kind": kind,
                "expected_phase": step.get("expected_phase") or None,
                "expected_turn": step.get("expected_turn"),
                "phase_ready": ready}
        for extra in ("applies_to", "exclude_when", "non_business_fallback"):
            if step.get(extra):
                item[extra] = step[extra]
        out.append(item)
    return out


def derived_interaction_index(record: dict[str, Any]) -> int:
    """规划指针：脚本里第一个未答条目的位置，全部答过是脚本长度。"""
    answered = set(record.get("answered_steps") or [])
    script = list(record.get("interaction_script") or [])
    return next((i for i, s in enumerate(script) if str(s.get("id") or "") not in answered), len(script))


#: 交给宿主的问题摘要长度；完整原话在 `model_prompt`
QUESTION_CHARS = 1200


def request_host_reply(record: dict[str, Any], suite: dict[str, Any]) -> None:
    """每一关都交给宿主回答，并把「这一关按规划本该表达什么」一并交出去；
    支持按当前段 `(question, basis)` 与 `(run_id, segment, turn)` 分别去重。
    """
    if record.get("status") != WAITING_STATUS:
        return
    script = list(record.get("interaction_script") or [])
    index = derived_interaction_index(record)
    awaiting = record.get("last_awaiting") or {}
    seg = current_segment(record)
    run_id = str(record.get("run_id") or "")
    turn = awaiting.get("turn")
    probe = record.get("story_cli_status")
    prompt_text = str(awaiting.get("prompt") or awaiting.get("message") or "")
    q_id, q_basis = _structured_question_from_probe(probe)
    if awaiting.get("prompt_complete") is False or not prompt_text.strip():
        q_id, q_basis = None, None
    if q_id and q_basis and answered_question(record, q_id, q_basis, seg):
        return
    q_cls = _question_classification(record, probe)
    candidates = candidate_steps(record)
    first = candidates[0] if candidates else {}
    remaining = index < len(script)
    request = {
        "case": record["case"],
        "run_id": record.get("run_id"),
        "turn": turn,
        "segment": seg,
        "kind": awaiting.get("kind"),
        "question_classification": q_cls,
        **({"prompt_category": "待判断公开提示"} if q_cls == "nl" else {}),
        "structured_question_id": q_id,
        "structured_question_basis": q_basis,
        "structured_dedup_key": f"{seg}:{q_id}:{q_basis}" if (q_id and q_basis) else None,
        "nl_dedup_key": f"{run_id}:{seg}:{turn}",
        "model_prompt": prompt_text,
        "prompt_complete": awaiting.get("prompt_complete", bool(prompt_text)),
        "prompt_source": awaiting.get("prompt_source") or ("cli_text_events" if prompt_text else "unavailable"),
        "prompt_ref": awaiting.get("prompt_ref"),
        "synthetic_notice": awaiting.get("synthetic_notice"),
        "question": prompt_text[:QUESTION_CHARS],
        "question_truncated": len(prompt_text) > QUESTION_CHARS,
        "host_policy": HOST_POLICY_SENTENCE,
        "case_inputs_hint": case_public_inputs(record),
        "candidate_steps": candidates,
        "planned_step_id": first.get("id"),
        "planned_intent": str(first.get("text") or "") or None,
        "planned_deliver": list(first.get("deliver") or []),
        "planned_phase": first.get("expected_phase"),
        "planned_turn": next((s.get("expected_turn") for s in script if s.get("id") == first.get("id")), None),
        "script_cursor": f"{index}/{len(script)}",
        "plan_note": ("候选，需按完整问题核立场（expected_phase/expected_turn 仅为软提示）" if candidates
                      else "规划里没有对应这一问：按 answered 只答所问" if remaining else None),
        "reply": None,
        "reason": ("full_prompt_missing" if awaiting.get("prompt_complete") is False
                   else "host_reply_required" if candidates
                   else "host_answer_required" if remaining
                   else "plan_exhausted" if script else "no_plan_for_this_case"),
        "detected_at": now(),
        "reply_status": "adaptive_reply_required",
    }
    record["last_reply_status"] = "adaptive_reply_required"
    record["last_reply_text"] = None
    record["last_adaptive_request"] = request
    record["adaptive_reply_count"] = (
        int(record.get("adaptive_reply_count") or 0) + 1)
    record["interaction_state"] = "adaptive_reply_required"
    record["automation_observation_state"] = "waiting_for_adaptive_reply"
    append_event(suite, "adaptive_reply_required", **request)
    append_case_observation(suite, str(record["case"]), {
        "kind": "interaction", **request})


def record_delivery(record: dict[str, Any], delivered: list[Any]) -> None:
    """把「哪几份补料已经投出去了」记在 Case 上——待投清单是观测项，不是配置。"""
    if not delivered:
        return
    names = [str(item) for item in delivered]
    pending = [name for name in (record.get("supplements_pending") or [])
               if name not in names]
    record["supplements_pending"] = pending
    record["supplements_delivered"] = sorted(
        {*(record.get("supplements_delivered") or []), *names})


def schedule_pending(suite: dict[str, Any]) -> None:
    """Start as many safe pending cases as the current phase slot allows."""
    for case in suite.get("case_states", {}).values():
        refresh_record(case)
    for case in suite.get("case_states", {}).values():
        if case.get("status") != "pending":
            continue
        reason = start_block_reason(case, suite)
        case["blocked_by"] = reason
        if reason:
            continue
        start_one(case, suite)


def _case_is_stably_automatic(record: dict[str, Any]) -> bool:
    status = str(record.get("status") or "")
    if not record.get("story_done_at"):
        return False
    if status in TERMINAL_STATUS:
        return True
    current = str(record.get("current_phase") or record.get("last_phase") or "")
    return status == "running" and phase_rank(current) > phase_rank("story")


def suite_automation_ready(suite: dict[str, Any]) -> bool:
    stability = suite.get("automation_stability") or {}
    return bool(stability.get("ready_at")) and all(
        _case_is_stably_automatic(record)
        for record in suite.get("case_states", {}).values()
    )


def update_automation_stability(suite: dict[str, Any],
                                results: list[dict[str, Any]]) -> None:
    """Require two complete successful 15-second rounds before 120-second mode."""
    stability = suite.setdefault("automation_stability", {
        "required_confirmations": 2, "consecutive_confirmations": 0,
        "last_confirmation_at": None, "ready_at": None, "cases": {},
    })
    required = int(stability.get("required_confirmations") or 2)
    records = list(suite.get("case_states", {}).values())
    nonterminal = [record for record in records
                   if record.get("status") not in TERMINAL_STATUS]
    result_map = {str(result.get("case")): result for result in results}
    all_polled = all(str(record["case"]) in result_map for record in nonterminal)
    all_success = all(
        result_map[str(record["case"])].get("returncode") == 0
        and result_map[str(record["case"])].get("status")
        for record in nonterminal if str(record["case"]) in result_map
    )
    stable = bool(records) and all_polled and all_success and all(
        _case_is_stably_automatic(record) for record in records)
    stability["cases"] = {
        str(record["case"]): {
            "run_id": record.get("run_id"), "status": record.get("status"),
            "last_phase": record.get("last_phase"),
            "current_phase": record.get("current_phase"),
            "highest_phase_reached": record.get("highest_phase_reached"),
            "phase_source": record.get("phase_source"),
            "story_draft_seen_at": record.get("story_draft_seen_at"),
            "story_done_at": record.get("story_done_at"),
            "stable": _case_is_stably_automatic(record),
        }
        for record in records
    }
    if stable:
        confirmation_epoch = time.time()
        previous_epoch = float(stability.get("last_confirmation_epoch") or 0)
        if previous_epoch and confirmation_epoch - previous_epoch < INTERACTION_INTERVAL_SEC:
            return
        stability["consecutive_confirmations"] = min(
            required, int(stability.get("consecutive_confirmations") or 0) + 1)
        stability["last_confirmation_at"] = now()
        stability["last_confirmation_epoch"] = confirmation_epoch
        if stability["consecutive_confirmations"] >= required \
                and not stability.get("ready_at"):
            stability["ready_at"] = now()
            append_event(suite, "automation_stability_ready",
                         confirmations=stability["consecutive_confirmations"])
    else:
        was_ready = bool(stability.get("ready_at"))
        stability["consecutive_confirmations"] = 0
        stability["last_confirmation_at"] = None
        stability["last_confirmation_epoch"] = None
        stability["ready_at"] = None
        if was_ready:
            append_event(suite, "automation_stability_lost")


def poll_one(record: dict[str, Any], wait_sec: int, max_chars: int,
             suite: dict[str, Any]) -> dict[str, Any]:
    case_id = str(record["case"])
    automation_phase = suite_automation_ready(suite)
    cadence = AUTOMATION_INTERVAL_SEC if automation_phase else INTERACTION_INTERVAL_SEC
    requested_wait = 0 if record.get("status") == WAITING_STATUS or wait_sec == 0 \
        else cadence
    returncode, payload, stdout, stderr = invoke_case(
        case_id, "poll", "--cursor", str(record.get("cursor", 0)),
        "--model-cursor", str(record.get("model_cursor", 0)),
        "--wait-sec", str(requested_wait), "--max-chars", str(max_chars),
        suite=suite,
    )
    result: dict[str, Any] = {"case": case_id, "returncode": returncode}
    if record.get("workspace") and record.get("feature"):
        result["story_cli_status"] = probe_story_cli_status(
            record.get("workspace"), str(record.get("feature") or ""),
            timeout=STORY_CLI_PROBE_TIMEOUT_SEC,
        )
    if payload:
        run = payload.get("run") or {}
        result.update({
            "status": run.get("status"),
            "last_phase": run.get("last_phase"),
            "current_phase": run.get("current_phase"),
            "highest_phase_reached": run.get("highest_phase_reached"),
            "phase_source": run.get("phase_source"),
            "phase_observed_at": run.get("phase_observed_at"),
            "story_draft_seen_at": run.get("story_draft_seen_at"),
            "story_done_at": run.get("story_done_at"),
            "next_cursor": payload.get("next_cursor"),
            "next_model_cursor": payload.get("next_model_cursor"),
            "awaiting_reply": payload.get("awaiting_reply"),
            "event_count": len(payload.get("events") or []),
            "model_count": len(payload.get("model") or []),
            "has_more": bool(payload.get("has_more")),
            "observation_cadence_sec": cadence,
            "observation_mode": "automation" if automation_phase else "interaction",
        })
    else:
        result["error"] = {"stdout": stdout[-4000:], "stderr": stderr[-4000:]}
    return result


def poll_suite(suite: dict[str, Any], wait_sec: int, max_chars: int,
               *, wait_for_due: bool = False,
               stability_confirmation: bool = True) -> list[dict[str, Any]]:
    process_retryable_failures(suite)
    records = active_records(suite)
    if not records:
        schedule_pending(suite)
        records = active_records(suite)
    records = [record for record in records
               if record.get("status") == WAITING_STATUS
               or record.get("next_observation_at") is None
               or float(record.get("next_observation_at", 0)) <= time.time()]
    if not records and wait_for_due:
        active = active_records(suite)
        deadlines = [float(record["next_observation_at"])
                     for record in active if record.get("next_observation_at") is not None]
        if deadlines:
            time.sleep(min(60, max(1, min(deadlines) - time.time())))
        return []
    if records:
        with concurrent.futures.ThreadPoolExecutor(
                max_workers=min(int(suite["jobs"]), len(records))) as pool:
            futures = [pool.submit(poll_one, record, wait_sec, max_chars, suite)
                       for record in records]
            results = [future.result() for future in futures]
        for result in results:
            record = suite["case_states"][result["case"]]
            previous_status = record.get("status")
            if result.get("next_cursor") is not None:
                record["cursor"] = result["next_cursor"]
            if result.get("next_model_cursor") is not None:
                record["model_cursor"] = result["next_model_cursor"]
            if result.get("status"):
                record["status"] = result["status"]
            for key in ("last_phase", "current_phase", "highest_phase_reached",
                        "phase_source", "phase_observed_at", "story_draft_seen_at", "story_done_at"):
                if result.get(key) is not None:
                    record[key] = result[key]
            phase_correction = reconcile_record_phase(record)
            record["last_poll_at"] = now()
            record["last_poll"] = {
                key: value for key, value in result.items()
                if key not in {"case"}
            }
            record["last_awaiting"] = result.get("awaiting_reply")
            if result.get("returncode") not in (0, None):
                record["last_error"] = result.get("error") or {
                    "returncode": result.get("returncode")
                }
            current_status = record.get("status")
            record["observation_count"] = int(record.get("observation_count") or 0) + 1
            append_case_observation(suite, str(record["case"]), {
                "kind": "poll",
                "sequence": record["observation_count"],
                "mode": result.get("observation_mode"),
                "cadence_sec": result.get("observation_cadence_sec"),
                "status_before": previous_status,
                "status_after": current_status,
                "last_phase": result.get("last_phase"),
                "current_phase": record.get("current_phase"),
                "highest_phase_reached": record.get("highest_phase_reached"),
                "phase_source": record.get("phase_source"),
                "phase_correction": phase_correction or None,
                "event_count": result.get("event_count"),
                "model_count": result.get("model_count"),
                "has_more": result.get("has_more"),
                "error": result.get("error"),
            })
            if current_status == WAITING_STATUS:
                record["automation_observation_state"] = "waiting_for_human"
                record["next_observation_at"] = None
            elif current_status in TERMINAL_STATUS:
                record["automation_observation_state"] = "completed"
                record["next_observation_at"] = None
            elif previous_status == WAITING_STATUS and current_status in PHASE_ACTIVE_STATUS:
                started = time.time()
                record["automation_observation_state"] = "observing"
                record["automation_observation_started_at"] = now()
                record["automation_observation_until"] = datetime.fromtimestamp(
                    started + AUTOMATION_INTERVAL_SEC).astimezone().isoformat(timespec="seconds")
                record["next_observation_at"] = started
                append_event(suite, "automation_observation_started",
                             case=record["case"], interval_sec=AUTOMATION_INTERVAL_SEC)
            elif current_status in PHASE_ACTIVE_STATUS:
                cadence = (AUTOMATION_INTERVAL_SEC if suite_automation_ready(suite)
                           else INTERACTION_INTERVAL_SEC)
                record["next_observation_at"] = (
                    time.time() if result.get("has_more")
                    else time.time() + cadence)
            refresh_record(record)
            if "story_cli_status" in result:
                record["story_cli_status"] = result["story_cli_status"]
            post_refresh_correction = reconcile_record_phase(record)
            if phase_correction or post_refresh_correction:
                append_case_observation(suite, str(record["case"]), {
                    "kind": "phase_corrected",
                    "changes": post_refresh_correction or phase_correction,
                    "source": record.get("phase_source"),
                })
            if record.get("status") != WAITING_STATUS:
                _clear_stale_awaiting(record)
            else:
                probe = record.get("story_cli_status")
                prev_req = record.get("last_adaptive_request") or {}
                old_q = prev_req.get("structured_question_id")
                old_b = prev_req.get("structured_question_basis")
                if old_q and old_b and isinstance(probe, dict) and probe.get("ok"):
                    new_q, new_b = _structured_question_from_probe(probe)
                    if probe.get("outcome") != "wait":
                        awaiting_now = record.get("last_awaiting") or {}
                        prompt_now = str(awaiting_now.get("prompt") or awaiting_now.get("message") or "").strip()
                        if awaiting_now.get("no_question") is True or not prompt_now:
                            _clear_stale_awaiting(record)
                        else:
                            record["last_adaptive_request"] = None
                            if record.get("interaction_state") == "adaptive_reply_required":
                                record["interaction_state"] = "idle"
                    elif (new_q, new_b) != (old_q, old_b):
                        record["last_adaptive_request"] = None
                        if record.get("interaction_state") == "adaptive_reply_required":
                            record["interaction_state"] = "idle"
                if not _handle_bounded_stall(record, suite, probe):
                    if not record.get("stalled_no_question") and is_new_gate(record):
                        request_host_reply(record, suite)
        append_event(suite, "poll_completed",
                     cases=[result["case"] for result in results],
                     statuses={result["case"]: result.get("status") for result in results})
        if stability_confirmation:
            update_automation_stability(suite, results)
        process_retryable_failures(suite)
    schedule_pending(suite)
    return [
        {
            "case": record["case"], "feature": record["feature"],
            "requested_start_phase": record.get("requested_start_phase"),
            "requested_end_at": record.get("requested_end_at"),
            "effective_end_at": record.get("effective_end_at"),
            "effective_phase_scope": record.get("effective_phase_scope"),
            "status": record.get("status"), "run_id": record.get("run_id"),
            "last_phase": record.get("last_phase"),
            "current_phase": record.get("current_phase"),
            "highest_phase_reached": record.get("highest_phase_reached"),
            "phase_source": record.get("phase_source"),
            "awaiting_since": record.get("awaiting_since"),
            "events_idle_sec": record.get("events_idle_sec"),
            "stalled": record.get("stalled"),
            "execution_status": record.get("execution_status"),
            "source_restore_status": record.get("source_restore_status"),
            "blocked_by": record.get("blocked_by"),
        }
        for record in suite["case_states"].values()
    ]


def mechanism_contamination(suite: dict[str, Any] | None = None) -> dict[str, Any]:
    """被测对象在本轮有没有变 —— 与起跑基线比身份，**哨兵，不是拦截器**。

    分三件报，互不推断：维护仓开发源与起跑时比；每个 Case 工作区里的机制与它起跑时比（被测模型改了机制）；
    业务源码变化另有工作区快照管。主仓原本就有未提交改动不等于污染——只比本轮前后。
    基线缺失或读不出标「无法核实」，不当干净。
    """
    suite = suite or {}
    boundary = read_json(Path(str(suite.get("bundle_root", ""))) / "workspace-boundary.json", {}) or {}
    base = (boundary.get("identity") or {})
    dev = identity_drift(base.get("dev_source"), tree_identity(DEV_SOURCE))
    cases = {}
    for case_id, record in (suite.get("case_states") or {}).items():
        workspace = record.get("workspace")
        before = read_json(Path(str(suite.get("bundle_root", ""))) / "cases" / str(case_id) / "mechanism-baseline.json", None)
        cases[case_id] = identity_drift(before, tree_identity(Path(str(workspace)) / "doc" / "extensions")) \
            if workspace else {"verified": False, "reason": "没有工作区"}
    checked = dev.get("verified") and all(c.get("verified") for c in cases.values())
    clean = bool(checked) and dev.get("clean") and all(c.get("clean") for c in cases.values())
    return {"checked": bool(checked), "clean": bool(clean), "dev_source": dev, "case_mechanism": cases}


def finalize_suite_status(suite: dict[str, Any], *, readonly: bool = False) -> str:
    for record in suite["case_states"].values():
        if readonly:
            refresh_record(record, readonly=True)
        else:
            refresh_record(record)
    statuses = [str(record.get("status")) for record in suite["case_states"].values()]
    if any(status in ACTIVE_STATUS or status == "pending" for status in statuses):
        return "awaiting_reply" if any(status == WAITING_STATUS for status in statuses) \
            else "running"
    if any(status == "coordinator_start_failed" for status in statuses):
        return "failed"
    if any(record.get("source_restore_status") in {"missing", "failed", "source_restore_failed"}
           for record in suite["case_states"].values()):
        return "failed"
    if any(status not in TERMINAL_STATUS for status in statuses):
        return "failed"
    contamination = mechanism_contamination(suite)
    suite["mechanism_contamination"] = contamination
    if contamination.get("checked") and not contamination.get("clean"):
        return "harness_contaminated"
    return "finished"


def _summarize_user_choice_evidence(ev: Any) -> dict[str, Any] | None:
    """主持控制/汇总视图用的当段用户抉择摘要；来源不可用或归段不明时如实显示，不回退更早请求。"""
    if not isinstance(ev, dict):
        return None
    return {
        "run_id": ev.get("run_id"),
        "segment": ev.get("segment"),
        "evidence_status": ev.get("evidence_status"),
        "replies_status": ev.get("replies_status"),
        "initial_request_status": ev.get("initial_request_status"),
        "reply_count": len(ev.get("replies") or []),
        "initial_request_count": len(ev.get("initial_requests") or []),
        "replies": [
            {"turn": r.get("turn"), "segment": r.get("segment"), "prompt": r.get("prompt"), "text": r.get("text")}
            for r in (ev.get("replies") or []) if isinstance(r, dict)
        ],
        "initial_requests": [
            {"source": r.get("source"), "text": r.get("text")}
            for r in (ev.get("initial_requests") or []) if isinstance(r, dict)
        ],
        **({"unknown_replies": list(ev["unknown_replies"])} if ev.get("unknown_replies") else {}),
        **({"unknown_reasons": list(ev["unknown_reasons"])} if ev.get("unknown_reasons") else {}),
    }


def _extract_brief_segment(raw_text: str, case_id: str, segment: str) -> str:
    begin_tag = f"<!-- segment:{segment} -->"
    end_tag = f"<!-- /segment:{segment} -->"
    start = raw_text.find(begin_tag)
    if start < 0:
        raise SystemExit(f"[multi] observer-brief 缺少当前段边界标记 {begin_tag!r}（{case_id}）")
    body_start = start + len(begin_tag)
    end = raw_text.find(end_tag, body_start)
    if end < 0:
        raise SystemExit(f"[multi] observer-brief 段落边界标记未闭合 {end_tag!r}（{case_id}）")
    block = raw_text[body_start:end].strip()
    if not block:
        raise SystemExit(f"[multi] observer-brief 段内容为空（{case_id}:{segment}）")
    return block


def _render_observer_brief(suite: dict[str, Any]) -> str:
    """只读拼装独立观察者首屏：通用页 + 本 suite 各案当前适用段案页 + 当前允许命令（<=150 行）。"""
    if not OBSERVER_BRIEF_FILE.is_file():
        raise SystemExit(f"[multi] 缺少观察者通用职责页：{OBSERVER_BRIEF_FILE}")
    shared_text = OBSERVER_BRIEF_FILE.read_text(encoding="utf-8").strip()
    if not shared_text:
        raise SystemExit(f"[multi] 观察者通用职责页为空：{OBSERVER_BRIEF_FILE}")
    suite_id = str(suite.get("suite_id") or "").strip()
    case_states = suite.get("case_states") or {}
    if not case_states:
        raise SystemExit(f"[multi] suite {suite_id} 没有 Case 记录")

    case_blocks: list[str] = []
    status_rows: list[str] = []
    allow_update_cmd = bool(suite.get("authorize_update"))
    for case_id, record in case_states.items():
        seg = current_segment(record)
        if seg == "update":
            if not bool(record.get("authorize_update") or suite.get("authorize_update")):
                raise SystemExit(f"[multi] {case_id} 处于 update 段但缺少 authorize_update 授权标记")
            allow_update_cmd = True
        brief_path = CASES_ROOT / str(case_id) / "OBSERVER-BRIEF.md"
        if not brief_path.is_file():
            raise SystemExit(f"[multi] 缺少案页 Brief：{brief_path}")
        raw_case = brief_path.read_text(encoding="utf-8")
        case_blocks.append(_extract_brief_segment(raw_case, str(case_id), seg))
        action = derive_case_action(record)
        status_rows.append(
            f"| {case_id} | {record.get('feature') or '-'} | {seg} | {record.get('status') or '-'} "
            f"| {record.get('effective_end_at') or record.get('end_at') or '-'} | {action} |"
        )

    cmd_lines = [
        "## 当前允许命令速查（--suite-id 已固定）",
        f"- 轮询：`python test/scripts/run_multi_case.py poll --suite-id {suite_id} --wait-sec 0`",
        f"- 回话：`python test/scripts/run_multi_case.py reply --suite-id {suite_id} --case <id> --run-id <run> --turn <n> --reply-mode adaptive --reply-kind <planned|answered|neutral> --text-file <f>`",
        f"- 检查点：`python test/scripts/run_multi_case.py checkpoint --suite-id {suite_id} --case <id> --point initial` / `promote-checkpoint --point initial`",
        f"- 隔离保全：`python test/scripts/run_multi_case.py resolve-isolation --suite-id {suite_id} --case <id> --disposition <clear_pending|confirm_contaminated|acknowledge_contaminated> --reason <说明> [--cause <test_apparatus|environment|unknown> --leak-vector <通道>]`",
        f"- 停测收工：`python test/scripts/run_multi_case.py conclude --suite-id {suite_id} --case <id> --run-id <run> --reason <说明> [--stop-kind <observation_stop|user_early_stop|external_blocker|abort_update> --early-end-ref <json原件>]` / `finalize --promote`",
    ]
    if allow_update_cmd:
        cmd_lines.append(
            f"- 授权续更：`python test/scripts/run_multi_case.py resume-update --suite-id {suite_id} --case <id> --authorize-update --text-file <f>`"
        )

    parts = [
        f"# 独立观察者首屏（suite: {suite_id} | status: {suite.get('status') or '-'}）",
        "",
        "| Case | 需求单 | 当前段 | 状态 | 终点 | 下一步动作 |",
        "|---|---|---|---|---|---|",
        *status_rows,
        "",
        shared_text,
        "",
        "## 当前段案页",
        "",
        "\n\n".join(case_blocks),
        "",
        "\n".join(cmd_lines),
    ]
    rendered = "\n".join(parts).strip() + "\n"
    phys_lines = rendered.splitlines()
    if len(phys_lines) > OBSERVER_BRIEF_MAX_LINES:
        raise SystemExit(
            f"[multi] observer-brief 超出物理行上限（{len(phys_lines)} > {OBSERVER_BRIEF_MAX_LINES}），拒绝截断输出"
        )
    return rendered


def _collect_non_observer_session_ids(
    suite: dict[str, Any], *, record: dict[str, Any] | None = None,
) -> set[str]:
    known: set[str] = set()
    host_sid = str(suite.get("host_session") or "").strip()
    if host_sid:
        known.add(host_sid)
    for rec in (suite.get("case_states") or {}).values():
        if not isinstance(rec, dict):
            continue
        for key in ("cli_session_id", "host_session"):
            val = str(rec.get(key) or "").strip()
            if val:
                known.add(val)
    if isinstance(record, dict):
        for key in ("cli_session_id", "host_session"):
            val = str(record.get(key) or "").strip()
            if val:
                known.add(val)
    return known


def _verify_observer_handoff(
    suite: dict[str, Any],
    *,
    observer_session: str = "",
    observer_proof: str = "",
    case_id: str = "",
    record: dict[str, Any] | None = None,
) -> tuple[str, str | None, str]:
    """自动归因不凭同一可编辑 JSON（即使填齐 dispatch/receipt/judgment）签发 observer_neutral/known。
    当前无独立宿主原件读取者，自动记录一律归因 ('host', None, 'unknown')，
    所传声明会话与案外定位路径仅保留供维护评审人工对照宿主原派发与对方会话实收。"""
    _ = (suite, observer_session, observer_proof, case_id, record)
    return "host", None, "unknown"


def summary(suite: dict[str, Any]) -> dict[str, Any]:
    counts: dict[str, int] = {}
    for record in suite["case_states"].values():
        status = str(record.get("status"))
        counts[status] = counts.get(status, 0) + 1
    declaration = suite.get("observer_declaration") if isinstance(suite.get("observer_declaration"), dict) else None
    return {
        "suite_id": suite["suite_id"],
        "selected_case_count": len(suite.get("case_states", {})),
        "status": suite.get("status"),
        "observer_session": None,
        "observer_identity_status": "unknown",
        **({"observer_declaration": declaration} if declaration else {}),
        "jobs": suite["jobs"],
        "workspace": str(DEMO_ROOT),
        "bundle_root": suite.get("bundle_root"),
        "workspace_template": suite.get("workspace_template"),
        "workspace_root": suite.get("workspace_root"),
        "execution_authorization": suite.get("execution_authorization"),
        "feature_migration": suite.get("feature_migration"),
        "previous_run_cleanup": suite.get("previous_run_cleanup"),
        "workspace_retention": suite.get("workspace_retention"),
        "output_retention": suite.get("output_retention"),
        "automation_stability": suite.get("automation_stability"),
        "phase_policy": suite["scheduler"],
        "counts": counts,
        "cases": [
            {
                "case": record["case"], "feature": record["feature"],
                "workspace": record.get("workspace"),
                "requested_start_phase": record.get("requested_start_phase"),
                "requested_end_at": record.get("requested_end_at"),
                "effective_end_at": record.get("effective_end_at"),
                "effective_phase_scope": record.get("effective_phase_scope"),
                "status": record.get("status"), "run_id": record.get("run_id"),
                "last_phase": record.get("last_phase"),
                "current_phase": record.get("current_phase"),
                "highest_phase_reached": record.get("highest_phase_reached"),
                # 业务闭环与本地阅读分开交回：阅读未完成不因业务闭环就算整体完成
                "target_closed": (record.get("closure") or {}).get("target_closed"),
                "reading": (record.get("closure") or {}).get("reading"),
                "target_complete": (record.get("closure") or {}).get("target_complete"),
                "product_status": (record.get("closure") or {}).get("product_status"),
                "publish_state": (record.get("closure") or {}).get("publish_state"),
                "product_work_remaining": (record.get("closure") or {}).get("product_work_remaining"),
                "unknown": (record.get("closure") or {}).get("unknown"),
                "available_next": (record.get("closure") or {}).get("available_next"),
                "user_choice_evidence": _summarize_user_choice_evidence(
                    (record.get("closure") or {}).get("user_choice_evidence")),
                "phase_source": record.get("phase_source"),
                "phase_observed_at": record.get("phase_observed_at"),
                "story_draft_seen_at": record.get("story_draft_seen_at"),
                "story_done_at": record.get("story_done_at"),
                "awaiting_since": record.get("awaiting_since"),
            "events_idle_sec": record.get("events_idle_sec"),
            "stalled": record.get("stalled"),
                "execution_status": record.get("execution_status"),
                "source_restore_status": record.get("source_restore_status"),
                "automation_observation_state": record.get("automation_observation_state"),
                "automation_observation_started_at": record.get(
                    "automation_observation_started_at"),
                "automation_observation_until": record.get("automation_observation_until"),
                "blocked_by": record.get("blocked_by"),
            }
            for record in suite["case_states"].values()
        ],
        "updated_at": suite.get("updated_at"),
    }


def ensure_no_external_active(plans: list[CasePlan]) -> None:
    selected = {plan.case_id for plan in plans}
    for case_dir in CASES_ROOT.iterdir():
        if not case_dir.is_dir() or not (case_dir / "case.yaml").is_file():
            continue
        case_id = case_dir.name
        state = run_pointer_state(case_id)
        if not state or state.get("status") in TERMINAL_STATUS:
            continue
        scope = "selected" if case_id in selected else "other"
        raise SystemExit(
            f"[multi] 检测到已有活动 Case：{case_id} ({scope}) "
            f"status={state.get('status')} run_id={state.get('run_id')}；"
            "先用对应 run_case status/stop 处理，拒绝混入当前 suite。")


def default_suite_id(at: datetime | None = None) -> str:
    """没给 --suite-id 时的正式套件名：`story-suite-YYYYMMDD-HHMMSS`，同秒已有就加两位递增后缀。

    宿主、模型等身份记在 suite 元数据里，不进目录名；显式 --suite-id 照旧按已有规则校验。
    """
    base = f"story-suite-{(at or datetime.now()).strftime('%Y%m%d-%H%M%S')}"
    for candidate in (base, *(f"{base}-{n:02d}" for n in range(1, 100))):
        if not suite_path(candidate).exists():
            return candidate
    raise SystemExit(f"[multi] 同一秒内已有 100 个 suite：{base}")


def write_cli_registry(suite_dir: Path, workspace_source: Path) -> Path | None:
    """本组用到需要改调用参数的宿主时，生成整个 suite 共用的一份调用配置快照。

    各 Case 的 CLI 进程都从这一份启动与续跑，cwd 仍是各自的工程；快照只收这些宿主，
    别的宿主照用中央注册表。dsh 引用工程里物化的审查员配置层，起跑前就核它在不在，
    不让模型跑到阶段末尾才发现没有审查员。
    """
    central = json.loads(CENTRAL_CLI_REGISTRY.read_text(encoding="utf-8"))
    snapshot = registry_snapshot(CLI_CONFIGURATIONS, central)
    if snapshot is None:
        return None
    if not DSH_INTERACTIVE_PATCH.is_file():
        raise SystemExit(
            f"[multi] dsh 需要测试域单项 interactive 配置层 {DSH_INTERACTIVE_PATCH}，但文件不存在")
    target = suite_dir / "cli-registry.json"
    target.write_bytes((json.dumps(snapshot, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
    return target


def create_suite(plans: list[CasePlan], suite_id: str, jobs: int,
                 base_end_at: str | None = None,
                 continue_case: str | None = None,
                 continue_end_at: str | None = None,
                 non_sandbox_authorized: bool = False,
                 preserve_current_features: bool = False,
                 authorize_update: bool = False) -> tuple[Path, dict[str, Any]]:
    if jobs <= 0:
        raise SystemExit("[multi] --jobs 必须大于 0")
    if not non_sandbox_authorized:
        raise SystemExit(
            "[multi] CLI 测试必须显式提供 --authorize-non-sandbox，记录用户授权后才能启动")
    validate_phase_overrides(base_end_at, continue_case, continue_end_at, plans)
    if jobs < len(plans):
        raise SystemExit(
            f"[multi] 隔离并行 suite 要求 jobs >= Case 数量（{jobs} < {len(plans)}），"
            "避免把已设计的并行轮次静默降级为排队")
    path = suite_path(suite_id)
    try:
        # 占目录是原子的：同名已在（含同秒另一个起跑抢先建好）就拒绝，不覆盖
        path.mkdir(parents=True)
    except FileExistsError:
        raise SystemExit(f"[multi] suite 结果目录已存在，拒绝覆盖: {path}") from None
    if preserve_current_features:
        raise SystemExit(
            "[multi] --preserve-current-features 已停用；正式测试必须先迁移现有 doc/features")
    previous_run_cleanup = cleanup_previous_test_runs(path, suite_id)
    migration = migrate_existing_features(path)
    feature_archive_path = migration.get("destination_root")
    workspace_template, workspace_root = create_workspace_template(path, suite_id)
    cli_registry = write_cli_registry(path, Path(workspace_template or DEMO_ROOT))
    plan_map = {plan.case_id: plan for plan in plans}
    suite: dict[str, Any] = {
        "schema_version": 1,
        "suite_id": suite_id,
        "status": "running",
        "authorize_update": bool(authorize_update),
        "started_at": now(),
        "updated_at": now(),
        "jobs": jobs,
        "workspace": str(DEMO_ROOT),
        "bundle_root": str(path.resolve()),
        "control_root": str((path / "controls").resolve()),
        "feature_archive_path": feature_archive_path,
        "preserve_current_features": preserve_current_features,
        "workspace_template": str(workspace_template) if workspace_template else None,
        "workspace_root": str(workspace_root) if workspace_root else None,
        "cli_registry": str(cli_registry) if cli_registry else None,
        "execution_authorization": {
            "non_sandbox": True,
            "granted_by": "user",
            "granted_at": now(),
            "scope": "本轮选定的多 Case CLI 测试及其观测命令",
        },
        "feature_migration": migration,
        "previous_run_cleanup": previous_run_cleanup,
        "workspace_retention": {
            "policy": "retain_until_next_suite_start",
            "status": "active",
            "path": str(workspace_root) if workspace_root else None,
        },
        "output_retention": {
            "policy": "retain_until_next_suite_start",
            "status": "active",
            "path": str(path.resolve()),
        },
        "automation_stability": {
            "required_confirmations": 2,
            "consecutive_confirmations": 0,
            "last_confirmation_at": None,
            "last_confirmation_epoch": None,
            "ready_at": None,
            "cases": {},
        },
        "cli_configuration_group": {
            "configurations": [dict(item) for item in CLI_CONFIGURATIONS],
            "retry_policy": dict(CLI_RETRY_POLICY),
            "health": {
                item["id"]: {
                    "status": "available", "tripped_at": None,
                    "tripped_by_case": None, "tripped_by_run": None,
                }
                for item in CLI_CONFIGURATIONS
            },
        },
        "cases": [plan.case_id for plan in plans],
        "case_plans": [plan.as_dict() for plan in plans],
        "case_states": {},
        "baseline": git_snapshot(),
        "main_source_baseline": snapshot_workspace_sources(DEMO_ROOT),
        "scheduler": {
            "mode": "isolated_case_workspaces",
            "shared_current_phase_slot": "isolated_per_case",
            "phase_active_parallelism": jobs,
            "awaiting_reply_parallelism": "allowed",
            "coding_parallelism": jobs,
            "reply_guard": "per_case_workspace",
            "ar_uniqueness": "one_case_one_ar_and_unique_within_suite",
            "interaction_interval_sec": INTERACTION_INTERVAL_SEC,
            "automation_interval_sec": AUTOMATION_INTERVAL_SEC,
            "start_policy": "sequential_confirmed_then_parallel_run",
            "start_max_attempts": START_MAX_ATTEMPTS,
            "post_interaction_observation": "goal_heartbeat_after_story_done",
            "base_end_at_override": base_end_at,
            "continued_case": continue_case,
            "continued_end_at": continue_end_at,
            "same_batch_start": False,
        },
        "events": [],
    }
    for case_id, plan in plan_map.items():
        record = new_case_record(
            plan, requested_end_at(plan, base_end_at,
                                   continue_case, continue_end_at),
            authorize_update=authorize_update)
        suite["case_states"][case_id] = record
    set_suite_environment(suite)
    Path(suite["control_root"]).mkdir(parents=True, exist_ok=True)
    write_json(path / "feature-migration.json", migration)
    append_event(suite, "suite_created", cases=suite["cases"], jobs=jobs)
    save_suite(path / "suite.json", suite)
    return path, suite


def host_capabilities(root: Path, adapter_name: str) -> dict[str, Any]:
    """起跑前的宿主能力：按实际选用的官方 adapter 读声明（区分直接图像输入与视觉 provider 声明），与实际调用证据分开记。

    本地阅读的局部验收要渲染、看图与独立执行三样；任何一样没有实际证据，视觉维度按未覆盖交回。
    """
    adapter = root / "framework" / "agents" / adapter_name / "adapter.yaml"
    declared: dict[str, Any] = {"adapter": adapter_name, "image_input": None, "visual_provider": None}
    try:
        parsed = yaml.safe_load(adapter.read_text(encoding="utf-8"))
        if isinstance(parsed, dict):
            declared["image_input"] = parsed.get("image_input")
            vp = parsed.get("visual_provider")
            declared["visual_provider"] = vp if isinstance(vp, dict) and vp else None
    except (OSError, yaml.YAMLError) as exc:
        declared = {"adapter": adapter_name, "unreadable": str(exc)}
    direct_img = declared.get("image_input") not in (None, "none")
    has_vp = isinstance(declared.get("visual_provider"), dict)
    return {
        "adapter": adapter_name,
        "declared": declared,
        "verified": {"render": None, "image_input": None, "visual_provider_invocation": None, "independent_execution": None},
        "note": "declared 区分直接图像输入与视觉 provider 声明；verified 只认本次实际调用证据，null 是未核",
        "visual_review_possible": bool(direct_img or has_vp),
    }


def prepare_suite_preflight(path: Path, suite: dict[str, Any]) -> None:
    """Prepare every isolated workspace before the first model worker starts."""
    checks: dict[str, Any] = {
        "status": "running",
        "suite_id": suite["suite_id"],
        "role_preflight": suite.get("role_preflight"),
        "cases": [],
        "forbidden_workspace_entries": [*sorted(MAINTENANCE_TOP_LEVEL), "doc/features (history)"],
        "capabilities": {name: host_capabilities(Path(str(suite.get("workspace_template", ""))), CLI_ADAPTER_MAP.get(name, name))
                         for name in sorted({c["name"] for c in suite_cli_configurations(suite)})},
        "checked_at": now(),
    }
    workspace_paths: set[str] = set()
    try:
        for record in suite["case_states"].values():
            if not record.get("workspace"):
                create_case_workspace(suite, record)
            workspace = Path(str(record["workspace"])).resolve()
            if workspace in {Path(str(item)) for item in workspace_paths}:
                raise RuntimeError(f"workspace 重复: {workspace}")
            workspace_paths.add(str(workspace))
            if len(str(workspace)) > 180:
                raise RuntimeError(f"workspace 路径过长: {workspace}")
            boundary = _verify_workspace_boundary(
                workspace, str(record["feature"]),
                own_git=(record.get("git_boundary") or {}).get("status") == "ready")
            record["workspace_status"] = "preflight_pass"
            checks["cases"].append({"case": record["case"], "ar": record["feature"],
                                     "workspace": str(workspace), "status": "pass",
                                     "boundary": boundary,
                                     "case_seeded": record.get("case_seeded", [])})
        checks["status"] = "pass"
        checks["checked_at"] = now()
        append_event(suite, "preflight_pass", cases=checks["cases"])
    except Exception as exc:  # noqa: BLE001 - failure itself is the preflight evidence
        checks["status"] = "fail"
        checks["error"] = str(exc)
        append_event(suite, "preflight_failed", error=str(exc))
        write_json(path / "preflight.json", checks)
        save_suite(path / "suite.json", suite)
        raise SystemExit(f"[multi] preflight 失败：{exc}") from exc
    write_json(path / "preflight.json", checks)
    save_suite(path / "suite.json", suite)


def case_public_inputs(record: dict[str, Any]) -> list[str]:
    """本 Case 的公开输入清单——宿主据此判断怎么回，不必去翻其它 Case 或历史答案。

    列的是**宿主这边备着什么**：需求系统上这张单挂了哪几份材料、手上还有哪几份
    补料没投。不列被测 workspace 里的文件——那是模型正在写的东西，
    宿主以需求方身份回话时看的不是它。
    """
    case_id = str(record.get("case") or "")
    if not case_id:
        return []
    out: list[str] = []
    system = CASES_ROOT / case_id / "system"
    if system.is_dir():
        out.extend(f"需求系统：{path.relative_to(system).as_posix()}"
                   for path in sorted(system.rglob("*.md")))
    for item in record.get("supplements") or []:
        name = str(item.get("file") or "")
        if not name:
            continue
        state = "已投放" if name in (record.get("supplements_delivered") or []) \
            else ("起跑时已在" if item.get("deliver") == "start" else "手上备着，未投")
        out.append(f"补料（{state}）：{name}")
    return out[:12]


#: 宿主当下有可执行步骤的逐案动作集合（await_initial_review / wait_progress / terminal 不唤醒 watch）
ACTIONABLE_CASE_ACTIONS = frozenset({
    "preserve_contaminated",
    "review_pending_host_check",
    "fetch_full_prompt",
    "stalled_no_question",
    "answer_question",
    "capture_checkpoint",
    "ready_for_update",
    "update_precondition_unmet",
    "conclude_normal",
})


def _pending_host_check_count(record: dict[str, Any]) -> int:
    """返回隔离待核实事件真实总数（兼容样本列表截断与历史完整计数）。"""
    iso = record.get("isolation") or {}
    pending_checks = list(iso.get("pending_host_check") or [])
    return max(len(pending_checks), int(iso.get("pending_host_check_count") or 0))


def _pending_host_check_signature(record: dict[str, Any]) -> str:
    """将当前待核隔离事件集编码为稳定摘要（优先全量签名，避免前 5 截断盲区并绑定 role/session/call/segment）。"""
    import run_case as rc  # noqa: PLC0415
    iso = record.get("isolation") or {}
    pending_checks = list(iso.get("pending_host_check") or [])
    cnt = max(len(pending_checks), int(iso.get("pending_host_check_count") or 0))
    precomputed = str(iso.get("pending_host_check_signature") or "").strip()
    if precomputed and cnt == len(pending_checks):
        # 仅当展示样本未被人工追加改动时复用全量签名
        return precomputed
    if precomputed and cnt > len(pending_checks) and len(pending_checks) <= 5:
        return precomputed
    return rc._pending_isolation_signature(str(record.get("run_id") or ""), cnt, pending_checks)


def _pending_host_check_resolved(record: dict[str, Any]) -> bool:
    """当前 pending_host_check 是否已被宿主针对同一 run 与同一事件集明确核实放行。"""
    if record.get("pending_host_check_acknowledged"):
        return True
    res = record.get("host_isolation_resolution")
    if not isinstance(res, dict) or res.get("disposition") != "cleared":
        return False
    return (
        str(res.get("run_id") or "") == str(record.get("run_id") or "")
        and str(res.get("pending_signature") or "") == _pending_host_check_signature(record)
    )


def _host_confirmed_contaminated(record: dict[str, Any], *, run_id: str | None = None) -> dict[str, Any] | None:
    """若同一 run 已由宿主登记确认污染（confirmed_contaminated / preserved_contaminated），返回该登记。"""
    res = record.get("host_isolation_resolution")
    if not isinstance(res, dict):
        return None
    target_run = str(record.get("run_id") or "") if run_id is None else str(run_id or "")
    if str(res.get("run_id") or "") != target_run or not target_run:
        return None
    if res.get("disposition") in ("confirmed_contaminated", "preserved_contaminated") or res.get("formal_scoring_allowed") is False:
        return res
    return None


def _effective_isolation(record: dict[str, Any], *, base_iso: dict[str, Any] | None = None,
                         run_id: str | None = None, segment: str | None = None) -> dict[str, Any]:
    """合并同一 run 的实时/回放扫描结果与宿主已确认污染登记，防止后续正常刷新冲掉宿主裁定。"""
    import run_case as rc  # noqa: PLC0415
    iso = dict(base_iso if base_iso is not None else (record.get("isolation") or {}))
    res = _host_confirmed_contaminated(record, run_id=run_id)
    if res:
        segs = list(iso.get("contaminated_segments") or [])
        for seg in list(res.get("contaminated_segments") or []) or [current_segment(record)]:
            if seg and seg not in segs:
                segs.append(seg)
        iso["contaminated_segments"] = segs
        if segment is None or rc.isolation_applies_to_segment(res, segment=segment, run_id=str(run_id or record.get("run_id") or "")):
            iso["contaminated"] = True
            iso["host_confirmed_contaminated"] = True
            iso["formal_scoring_allowed"] = False
            if res.get("cause"):
                iso["cause"] = res.get("cause")
            if res.get("cause_status"):
                iso["cause_status"] = res.get("cause_status")
            if res.get("leak_vector") is not None:
                iso["leak_vector"] = res.get("leak_vector")
    if segment is not None:
        iso["contaminated"] = rc.isolation_applies_to_segment(iso, segment=segment)
    return iso


def _isolation_action_block(record: dict[str, Any]) -> str | None:
    """当单案当前段存在隔离污染或未核实隔离访问时返回阻断说明，禁止直接继续答复或续更。"""
    import run_case as rc  # noqa: PLC0415
    iso = _effective_isolation(record)
    if rc.isolation_applies_to_segment(iso, segment=current_segment(record)):
        return "当前 Case 已确认隔离污染，禁止继续答复或续更（须保全现场且不进入正式评分）"
    action = derive_case_action(record)
    if action == "preserve_contaminated":
        return "当前 Case 存在未确认的隔离污染（preserve_contaminated），须先保全现场并完成宿主处置，禁止继续答复或续更"
    if action == "review_pending_host_check":
        cnt = _pending_host_check_count(record)
        return f"当前 Case 存在 {cnt} 项未核实隔离访问（review_pending_host_check），须先核实处置，禁止继续答复或续更"
    return None


def _record_update_preconditions(record: dict[str, Any]) -> tuple[bool, list[str], dict[str, Any]]:
    import run_case as rc  # noqa: PLC0415
    case_id = str(record.get("case") or "").strip()
    feat = str(record.get("feature") or "").strip()
    ws_text = str(record.get("workspace") or "").strip()
    if not case_id or not feat or not ws_text:
        return True, [], {"requires_submitted": False, "missing": []}
    ws = Path(ws_text)
    sys_raw = str(record.get("requirement_system_dir") or "").strip()
    if not sys_raw and record.get("out_dir"):
        run_state = read_json(Path(str(record["out_dir"])) / "state.json")
        if isinstance(run_state, dict):
            sys_raw = str(run_state.get("requirement_system_dir") or "").strip()
    if not sys_raw:
        sys_raw = str(os.environ.get("STORY_REQUIREMENT_SYSTEM_DIR") or "").strip()
    sys_dir = Path(sys_raw) if (sys_raw and sys_raw != NO_REQUIREMENT_SYSTEM) else None
    cli_path = _find_installed_story_cli(ws)
    rel_cli = cli_path.relative_to(ws).as_posix() if cli_path is not None else None
    try:
        return rc.check_update_preconditions(case_id, feat, ws, system_dir=sys_dir, story_build=rel_cli)
    except SystemExit as exc:
        return False, [str(exc)], {"requires_submitted": True, "missing": [str(exc)]}


def derive_case_action(record: dict[str, Any]) -> str:
    """从单案的真实运行状态、等待类型、聚合终点、产品剩余工作、隔离边界、停轮探测与检查点派生逐案下一动作。"""
    import run_case as rc  # noqa: PLC0415
    status = str(record.get("status") or "")
    iso = _effective_isolation(record)
    seg = current_segment(record)
    contaminated_here = rc.isolation_applies_to_segment(iso, segment=seg)
    if contaminated_here and (status not in TERMINAL_STATUS or not record.get("contamination_acknowledged")):
        return "preserve_contaminated"
    if not contaminated_here and _pending_host_check_count(record) > 0 and not _pending_host_check_resolved(record):
        return "review_pending_host_check"
    if status in TERMINAL_STATUS:
        return "terminal"
    if status != WAITING_STATUS:
        return "wait_progress"
    awaiting = record.get("last_awaiting") or {}
    kind = str(awaiting.get("kind") or "")
    checkpoints = record.get("checkpoints") or {}
    closure = record.get("closure") or {}
    has_next = record.get("after_initial") == "update"
    authorize_update = bool(record.get("authorize_update"))
    finished, _ = rc.product_all_work_finished(closure)
    if kind == "initial_checkpoint":
        if "initial" not in checkpoints:
            return "capture_checkpoint"
        if has_next and authorize_update and not record.get("resumed_update"):
            if not closure.get("target_closed"):
                return "await_initial_review"
            ok_pre, _, _ = _record_update_preconditions(record)
            return "ready_for_update" if ok_pre else "update_precondition_unmet"
        return "conclude_normal" if finished else "answer_question"
    if kind == "update_checkpoint":
        if "update" not in checkpoints:
            return "capture_checkpoint"
        return "conclude_normal" if finished else "await_update_review"
    if awaiting.get("prompt_complete") is False:
        return "fetch_full_prompt"
    if record.get("stalled_no_question") or (record.get("stall_state") or {}).get("status") == "stalled_no_question":
        return "stalled_no_question"
    if not (has_next and authorize_update and not record.get("resumed_update")) and finished:
        return "conclude_normal"
    return "answer_question"


def adaptive_requests(suite: dict[str, Any]) -> list[dict[str, Any]]:
    out = []
    seen_structured: set[tuple[str, str, str, str]] = set()
    seen_nl: set[tuple[str, str, str, str]] = set()
    for record in suite.get("case_states", {}).values():
        if record.get("status") != WAITING_STATUS:
            continue
        action = derive_case_action(record)
        if action in {"await_initial_review", "await_update_review", "capture_checkpoint", "ready_for_update",
                      "update_precondition_unmet", "conclude_normal", "preserve_contaminated",
                      "review_pending_host_check", "stalled_no_question"}:
            continue
        if record.get("interaction_state") != "adaptive_reply_required":
            continue
        req = dict(record.get("last_adaptive_request") or {})
        if "question_classification" not in req:
            q_cls = _question_classification(record, record.get("story_cli_status"))
            req["question_classification"] = q_cls
            if q_cls == "nl":
                req["prompt_category"] = "待判断公开提示"
        case_id = str(record.get("case") or "")
        run_id = str(record.get("run_id") or "")
        seg = current_segment(record)
        turn = str((record.get("last_awaiting") or {}).get("turn") or "")
        if answered_reply(suite, case_id, run_id, turn, segment=seg):
            continue
        q_id = req.get("structured_question_id")
        q_basis = req.get("structured_question_basis")
        if q_id and q_basis:
            if answered_question(record, str(q_id), str(q_basis), seg):
                continue
            s_key = (case_id, seg, str(q_id), str(q_basis))
            if s_key in seen_structured:
                continue
            seen_structured.add(s_key)
        nl_key = (case_id, run_id, seg, turn)
        if nl_key in seen_nl:
            continue
        seen_nl.add(nl_key)
        out.append({
            "case": record.get("case"), "feature": record.get("feature"),
            "run_id": record.get("run_id"), "case_action": action, **req,
        })
    return out


def settle_scripted_interactions(suite: dict[str, Any], max_chars: int) -> None:
    limit = sum(len(record.get("interaction_script") or [])
                for record in suite.get("case_states", {}).values()) + len(
                    suite.get("case_states", {})) + 2
    for _ in range(max(2, limit)):
        waiting = [record for record in suite.get("case_states", {}).values()
                   if record.get("status") == WAITING_STATUS]
        if not waiting or adaptive_requests(suite):
            return
        if any(record.get("last_reply_status") == "rejected" for record in waiting):
            return
        poll_suite(suite, 0, max_chars, stability_confirmation=False)


def interaction_events(events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    names = {"adaptive_reply_required"}
    return [event for event in events if event.get("name") in names]


def progress_snapshot(suite: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Capture only user-visible Case progress fields for deterministic diffs."""
    return {
        str(record["case"]): {
            "status": record.get("status"),
            "last_phase": record.get("last_phase"),
            "current_phase": record.get("current_phase"),
            "highest_phase_reached": record.get("highest_phase_reached"),
            "phase_source": record.get("phase_source"),
            "interaction_state": record.get("interaction_state"),
            "reply_status": record.get("last_reply_status"),
            "last_error": record.get("last_error"),
            "story_draft_seen_at": record.get("story_draft_seen_at"),
            "story_done_at": record.get("story_done_at"),
        }
        for record in suite.get("case_states", {}).values()
    }


def progress_changes(before: dict[str, dict[str, Any]],
                     suite: dict[str, Any],
                     interactions: list[dict[str, Any]]) -> list[dict[str, Any]]:
    after = progress_snapshot(suite)
    changes: list[dict[str, Any]] = []
    for case_id in dict.fromkeys((*before.keys(), *after.keys())):
        old = before.get(case_id, {})
        new = after.get(case_id, {})
        fields = {
            key: {"before": old.get(key), "after": new.get(key)}
            for key in dict.fromkeys((*old.keys(), *new.keys()))
            if old.get(key) != new.get(key)
        }
        if fields:
            changes.append({"kind": "case_progress", "case": case_id,
                            "fields": fields})
    changes.extend({"kind": "interaction", **event} for event in interactions)
    return changes


def _build_host_wait_diagnosis(record: dict[str, Any], action: str) -> dict[str, Any] | None:
    """区分缺失原生投影、真实业务提问、已知剩余工作与授权早停，不自动回复、不凭自报文本签完。"""
    status = str(record.get("status") or "")
    closure = record.get("closure") or {}
    awaiting = record.get("last_awaiting") or {}
    dp = closure.get("delivery_projection")
    pwr = closure.get("product_work_remaining") or {}
    pub = closure.get("publish_state") or {}
    if status in {"concluded_by_host", "stopped"} and (record.get("stop_kind") or record.get("early_end_ref")):
        return {
            "category": "authorized_early_stop",
            "stop_kind": record.get("stop_kind"),
            "early_end_ref": record.get("early_end_ref"),
            "missing_items": list(closure.get("target_missing") or []),
            "next_verifiable_fact": "已按授权提前收口，保留现场与未达交付事实",
        }
    if status != WAITING_STATUS:
        return None
    missing_items: list[str] = []
    if dp is None:
        missing_items.append("native_delivery_projection")
    if pub.get("state") == "unknown":
        missing_items.append(f"publish_state_unknown:{pub.get('reason') or 'missing_request'}")
    elif pub.get("required") is True and pub.get("complete") is not True:
        missing_items.append("story_publication_incomplete")
        if pub.get("review_required") is True and pub.get("review_verified") is not True:
            missing_items.append("story_independent_review_missing")
    real_pending = [str(x) for x in (closure.get("target_missing") or []) if str(x).strip()]
    if not real_pending and isinstance(pwr.get("reasons"), list):
        real_pending = [str(x) for x in pwr["reasons"] if str(x).strip()]
    existing_draft = {
        "draft_seen_at": record.get("story_draft_seen_at"),
        "official_accepted_at": record.get("story_done_at"),
        "native_accepted": bool(pub.get("complete") is True or (closure.get("delivery") or {}).get("native_accepted") is True),
    }
    no_question = awaiting.get("no_question") is True or record.get("stall_unknown_reason") == "authorized_work_remaining_unverified"
    if no_question and dp is None and pwr.get("unknown") is True:
        return {
            "category": "missing_native_projection",
            "missing_items": missing_items or ["native_delivery_projection", "native_work_remaining_unknown"],
            "existing_draft": existing_draft,
            "real_pending": real_pending,
            "next_verifiable_fact": (
                "本轮无真实待答业务问题，但完整交付缺原生运行投影且剩余工作未知；"
                "不凭自报文本签完也不自动续发，请先核实原生运行/出版回执缺失原因，再由授权人决定继续或按 stop_kind 收工"
            ),
        }
    if pwr.get("has_remaining") is True:
        return {
            "category": "known_remaining_work",
            "missing_items": missing_items,
            "existing_draft": existing_draft,
            "real_pending": real_pending,
            "next_verifiable_fact": "存在已知未完成业务工作，按实际提问或已知待办推进",
        }
    if action == "answer_question":
        return {
            "category": "business_question",
            "missing_items": missing_items,
            "existing_draft": existing_draft,
            "real_pending": real_pending,
            "next_verifiable_fact": "等待主持核对本轮真实业务原问后作答",
        }
    return None


def _case_qualifications(record: dict[str, Any]) -> tuple[str, str]:
    """隔离资格与交付资格分列：隔离干净不等于交付达成，本地草稿不等于正式交付。"""
    import run_case as rc  # noqa: PLC0415
    iso = _effective_isolation(record)
    seg = current_segment(record)
    if rc.isolation_applies_to_segment(iso, segment=seg):
        iso_qual = "contaminated"
    elif _pending_host_check_count(record) > 0 and not _pending_host_check_resolved(record):
        iso_qual = "pending_host_check"
    else:
        iso_qual = "clean"
    closure = record.get("closure") or {}
    if closure.get("target_closed") is True:
        deliv_qual = "reached"
    elif closure.get("unknown") is True or not closure:
        deliv_qual = "unknown"
    else:
        deliv_qual = "not_reached"
    return iso_qual, deliv_qual


def control_payload(suite: dict[str, Any], *,
                    interactions: list[dict[str, Any]] | None = None,
                    changes: list[dict[str, Any]] | None = None,
                    read_only: bool = False) -> dict[str, Any]:
    records = list(suite.get("case_states", {}).values())
    terminal = str(suite.get("status") or "") in {"finished", "failed", "stopped"}
    adaptive = adaptive_requests(suite)
    case_views = []
    any_actionable = False
    for record in records:
        action = derive_case_action(record)
        wait_diag = _build_host_wait_diagnosis(record, action)
        iso_qual, deliv_qual = _case_qualifications(record)
        if action in ACTIONABLE_CASE_ACTIONS or (wait_diag and wait_diag.get("category") == "missing_native_projection"):
            any_actionable = True
        awaiting = record.get("last_awaiting") or {}
        closure = record.get("closure") or {}
        iso = record.get("isolation") or {}
        pending_checks = list(iso.get("pending_host_check") or [])
        pending_count = _pending_host_check_count(record)
        pre_info = None
        if action == "update_precondition_unmet":
            _, _, pre_info = _record_update_preconditions(record)
        case_views.append({
            "case": record.get("case"), "feature": record.get("feature"),
            "run_id": record.get("run_id"), "status": record.get("status"),
            "segment": current_segment(record),
            "action": action,
            "isolation_qualification": iso_qual,
            "delivery_qualification": deliv_qual,
            **({"host_wait_diagnosis": wait_diag} if wait_diag is not None else {}),
            "story_draft_seen_at": record.get("story_draft_seen_at"),
            "story_done_at": record.get("story_done_at"),
            "observation_end_at": record.get("effective_end_at") or record.get("end_at"),
            "after_initial": record.get("after_initial"),
            "authorize_update": bool(record.get("authorize_update")),
            **({"update_precondition": pre_info} if pre_info is not None else {}),
            "session_id": record.get("cli_session_id"),
            "story_cli_status": record.get("story_cli_status"),
            "stall_state": record.get("stall_state"),
            "stalled_no_question": bool(record.get("stalled_no_question")),
            "stall_unknown_reason": record.get("stall_unknown_reason"),
            "awaiting_turn": awaiting.get("turn") if record.get("status") == WAITING_STATUS else None,
            "awaiting_kind": awaiting.get("kind") if record.get("status") == WAITING_STATUS else None,
            "prompt_complete": awaiting.get("prompt_complete") if record.get("status") == WAITING_STATUS else None,
            "checkpoints": sorted((record.get("checkpoints") or {}).keys()),
            "closure": {
                "end_at": closure.get("end_at"),
                "target_closed": closure.get("target_closed"),
                "target_complete": closure.get("target_complete"),
                "target_missing": list(closure.get("target_missing") or []),
                "product_status": closure.get("product_status"),
                "publish_state": closure.get("publish_state"),
                "product_work_remaining": closure.get("product_work_remaining"),
                "unknown": closure.get("unknown"),
                "available_next": list(closure.get("available_next") or []),
                "delivery": closure.get("delivery"),
                "story_plan_target": closure.get("story_plan_target"),
                "user_choice_evidence": _summarize_user_choice_evidence(closure.get("user_choice_evidence")),
            } if closure else None,
            "isolation": record.get("isolation"),
            "pending_host_check_count": pending_count,
            "pending_host_check": pending_checks[:5],
            "attempt": record.get("current_attempt"),
            "cli_config_id": record.get("cli_config_id"),
            "failure_kind": record.get("failure_kind"),
            "retry_state": record.get("retry_state"),
            "last_attempt": ((record.get("attempts") or [])[-1]
                             if record.get("attempts") else None),
            "last_phase": record.get("last_phase"),
            "current_phase": record.get("current_phase"),
            "highest_phase_reached": record.get("highest_phase_reached"),
            "phase_source": record.get("phase_source"),
            "phase_observed_at": record.get("phase_observed_at"),
            "event_count": (record.get("last_poll") or {}).get("event_count"),
            "model_count": (record.get("last_poll") or {}).get("model_count"),
            "interaction_state": record.get("interaction_state"),
            "reply_status": record.get("last_reply_status"),
            "observation_count": record.get("observation_count", 0),
            "events_idle_sec": record.get("events_idle_sec"),
            "stalled": record.get("stalled"),
            "last_error": record.get("last_error"),
        })
    if adaptive and not terminal:
        next_action = "reply_then_poll"
    elif any_actionable:
        next_action = "host_action_required"
    elif terminal:
        next_action = "finalize"
    else:
        next_action = "poll_after_interval"
    any_waiting = any(v["action"] in ACTIONABLE_CASE_ACTIONS for v in case_views)
    next_interval_sec = None if terminal else (
        INTERACTION_INTERVAL_SEC if (any_waiting or adaptive)
        else (AUTOMATION_INTERVAL_SEC if suite_automation_ready(suite)
              else INTERACTION_INTERVAL_SEC))
    stability = suite.get("automation_stability") or {}
    change_list = changes or []
    pending_host_checks = {
        v["case"]: v["pending_host_check"]
        for v in case_views
        if v.get("pending_host_check_count")
    }
    return {
        "suite_id": suite.get("suite_id"), "suite_status": suite.get("status"),
        "suite_terminal": terminal, "selected_case_count": len(records),
        "cases": case_views,
        "pending_host_checks": pending_host_checks,
        "interactions": interactions or [],
        "adaptive_reply_requests": adaptive,
        "progress_changed": bool(change_list),
        "changes": change_list,
        "automation_stability": {
            "required_confirmations": stability.get("required_confirmations", 2),
            "consecutive_confirmations": stability.get("consecutive_confirmations", 0),
            "last_confirmation_at": stability.get("last_confirmation_at"),
            "ready_at": stability.get("ready_at"),
        },
        "cli_configuration_health": suite_cli_health(suite),
        "next_interval_sec": next_interval_sec,
        "next_action": next_action,
        "read_only": read_only,
    }


def print_summary(suite: dict[str, Any]) -> None:
    print(json.dumps(summary(suite), ensure_ascii=False, indent=2), flush=True)


_ROLE_PREFLIGHT_NODE_SCRIPT = r"""
const fs = require('fs');
const path = require('path');
const { spawnSync } = require('child_process');

const input = JSON.parse(process.argv[1]);
const frameworkRoot = path.resolve(input.framework_root);
const harnessRoot = path.join(frameworkRoot, 'harness');
const cwd = path.resolve(input.cwd);
const result = {
  foreground_model_ok: false,
  foreground_model_reason: null,
  managed_roles: [],
  framework_interface_gap: null,
};

function sanitizeReason(text) {
  const s = String(text || '').trim();
  return s.length > 400 ? s.slice(0, 400) + '...' : s;
}

try {
  const tsNodePath = path.join(harnessRoot, 'node_modules', 'ts-node');
  if (!fs.existsSync(tsNodePath)) {
    result.framework_interface_gap = `framework harness 缺少 ts-node：${tsNodePath}`;
    process.stdout.write(JSON.stringify(result));
    process.exit(0);
  }
  const tsn = require(tsNodePath);
  tsn.register({ project: path.join(harnessRoot, 'tsconfig.json'), transpileOnly: true });
  const ai = require(path.join(harnessRoot, 'scripts/utils/agent-invoke.ts'));
  const am = require(path.join(harnessRoot, 'scripts/utils/adapter-model.ts'));

  if (input.adapter === 'deepseek-harness') {
    const requiredAi = ['defaultHeadlessInvokePlan', 'withNativeReadonlyPlan', 'withInvocationAuthorization'];
    const requiredAm = ['adapterModelBinding', 'dshSourceMetadata', 'freezeModelPin', 'verifyDshModelConfig'];
    const missing = [
      ...requiredAi.filter(k => typeof ai[k] !== 'function').map(k => `agent-invoke.${k}`),
      ...requiredAm.filter(k => typeof am[k] !== 'function').map(k => `adapter-model.${k}`),
    ];
    if (missing.length) {
      result.framework_interface_gap = `候选 Framework 缺少只读校验接口：${missing.join(', ')}`;
      process.stdout.write(JSON.stringify(result));
      process.exit(0);
    }

    const probeEnv = { ...process.env };
    if (input.profile_dir) probeEnv.DSH_PROFILE_DIR = input.profile_dir;
    if (input.dsh_home) probeEnv.DSH_HOME = input.dsh_home;
    const pin = {
      adapter: 'deepseek-harness',
      provider: input.provider,
      value: input.model_id,
      source: 'explicit',
      config_source: input.config_source,
    };

    try {
      if (am.dshSourceMetadata.length <= 1) {
        am.dshSourceMetadata(pin);
      } else {
        am.dshSourceMetadata(input.config_source, pin);
      }
      result.foreground_model_ok = true;
    } catch (err) {
      result.foreground_model_ok = false;
      result.foreground_model_reason = sanitizeReason(err && err.message ? err.message : err);
    }

    let frozen = null;
    let freezeErr = null;
    try {
      frozen = am.freezeModelPin(pin, cwd, probeEnv, Date.now() + 20000);
    } catch (err) {
      freezeErr = sanitizeReason(err && err.message ? err.message : err);
    }

    for (const readonly of [false, true]) {
      const role = readonly ? 'managed_readonly_reviewer' : 'managed_author';
      if (freezeErr || !frozen) {
        result.managed_roles.push({
          role,
          adapter: 'deepseek-harness',
          available: false,
          source: {
            cli: input.cli_name,
            profile: 'headless',
            model: input.model_spec,
            config_source: input.config_source,
            readonly,
          },
          reason: freezeErr || '无法冻结 DSH 模型来源',
        });
        continue;
      }
      try {
        const base = ai.defaultHeadlessInvokePlan(
          'deepseek-harness', '', '', am.adapterModelBinding(frozen), undefined, { cwd, env: probeEnv },
        );
        const ro = ai.withNativeReadonlyPlan(base, frameworkRoot, readonly);
        const auth = ai.withInvocationAuthorization(ro, {
          authorization: { managed_execution_only: true, approval_mode: 'never' },
          readonlyInvocation: readonly,
        });
        const err = am.verifyDshModelConfig(auth.argv, frozen, probeEnv, cwd, Date.now() + 20000, readonly, true);
        result.managed_roles.push({
          role,
          adapter: 'deepseek-harness',
          available: !err,
          source: {
            cli: input.cli_name,
            profile: 'headless',
            model: input.model_spec,
            config_source: frozen.config_source || input.config_source,
            readonly,
          },
          reason: err ? sanitizeReason(err) : null,
        });
      } catch (err) {
        result.managed_roles.push({
          role,
          adapter: 'deepseek-harness',
          available: false,
          source: {
            cli: input.cli_name,
            profile: 'headless',
            model: input.model_spec,
            config_source: frozen.config_source || input.config_source,
            readonly,
          },
          reason: sanitizeReason(err && err.message ? err.message : err),
        });
      }
    }
  } else {
    result.foreground_model_ok = true;
    const hasPlan = typeof ai.defaultHeadlessInvokePlan === 'function'
      && typeof ai.validateHeadlessBinaryForPlan === 'function';
    for (const readonly of [false, true]) {
      const role = readonly ? 'managed_readonly_reviewer' : 'managed_author';
      if (!hasPlan) {
        result.managed_roles.push({
          role,
          adapter: input.adapter,
          available: false,
          source: { cli: input.cli_name, profile: input.profile_name, model: input.model_spec, readonly },
          reason: '候选 Framework 缺少 validateHeadlessBinaryForPlan 只读校验接口',
        });
        continue;
      }
      try {
        const plan = ai.defaultHeadlessInvokePlan(input.adapter, '', '', input.model_spec, undefined, { cwd, env: process.env });
        const check = ai.validateHeadlessBinaryForPlan(plan, { env: process.env });
        result.managed_roles.push({
          role,
          adapter: input.adapter,
          available: Boolean(check && check.ok !== false),
          source: { cli: input.cli_name, profile: input.profile_name, model: input.model_spec, readonly },
          reason: check && check.ok === false ? sanitizeReason(check.reason || check.message || 'binary_unavailable') : null,
        });
      } catch (err) {
        result.managed_roles.push({
          role,
          adapter: input.adapter,
          available: false,
          source: { cli: input.cli_name, profile: input.profile_name, model: input.model_spec, readonly },
          reason: sanitizeReason(err && err.message ? err.message : err),
        });
      }
    }
  }
} catch (err) {
  result.framework_interface_gap = sanitizeReason(err && err.message ? err.message : err);
}
process.stdout.write(JSON.stringify(result));
"""


def _extract_dsh_foreground_launcher(cfg: dict[str, Any], central: dict[str, Any],
                                     dsh_patch: Path | None = None) -> dict[str, Any]:
    """从正式启动器注册表解析前台 dsh 的实际 profile、patch 与可执行名（不猜 build 等于 headless）。"""
    snap = registry_snapshot([cfg], central, dsh_patch=dsh_patch) or {}
    entry = (snap.get("clis") or {}).get("dsh") or (central.get("clis") or {}).get("dsh") or {}
    profile_key = str(cfg.get("profile") or "build")
    profile_def = (entry.get("profiles") or {}).get(profile_key) or {}
    argv = list(profile_def.get("args") or [])
    actual_profile = profile_key
    if "--profile" in argv:
        idx = argv.index("--profile")
        if idx + 1 < len(argv):
            actual_profile = str(argv[idx + 1])
    patches: list[str] = []
    for i, tok in enumerate(argv):
        if tok == "--patch" and i + 1 < len(argv):
            patches.append(str(argv[i + 1]))
    return {
        "executable": str(entry.get("executable") or "dsh"),
        "profile_key": profile_key,
        "actual_profile": actual_profile,
        "patches": patches,
    }


def _split_model_spec(model_spec: str) -> tuple[str, str]:
    text = str(model_spec or "").strip()
    if "/" in text:
        provider, model_id = text.split("/", 1)
        return provider.strip(), model_id.strip()
    if ":" in text:
        provider, model_id = text.split(":", 1)
        return provider.strip(), model_id.strip()
    return "", text


def preflight_cli_roles(
    configurations: list[dict[str, Any]] | None = None,
    *,
    framework_root: Path | None = None,
    cwd: Path | None = None,
    env: dict[str, str] | None = None,
    central_registry: dict[str, Any] | None = None,
    dsh_patch: Path | None = None,
) -> dict[str, Any]:
    """只读预检前台、受管作者与只读审读三种角色的有效配置组合（零凭据输出、零模型请求、不改用户配置）。"""
    cfgs = list(configurations if configurations is not None else CLI_CONFIGURATIONS)
    fw_root = Path(framework_root or (DEMO_ROOT / "framework")).resolve()
    work_cwd = Path(cwd or DEMO_ROOT).resolve()
    eff_env = dict(os.environ if env is None else env)
    try:
        central = central_registry if central_registry is not None else json.loads(
            CENTRAL_CLI_REGISTRY.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return {
            "ready": False,
            "checked_at": now(),
            "framework_root": str(fw_root),
            "configurations": [],
            "blockers": [f"无法读取中央 CLI 注册表：{exc}"],
        }

    config_reports: list[dict[str, Any]] = []
    all_blockers: list[str] = []

    for cfg in cfgs:
        cli_name = str(cfg.get("name") or "").strip()
        adapter = CLI_ADAPTER_MAP.get(cli_name, cli_name)
        model_spec = str(cfg.get("model") or "").strip()
        profile_name = str(cfg.get("profile") or "").strip()
        roles: list[dict[str, Any]] = []

        if cli_name == "dsh":
            launcher = _extract_dsh_foreground_launcher(cfg, central, dsh_patch=dsh_patch)
            exe_name = launcher["executable"]
            resolved_exe = shutil.which(exe_name, path=eff_env.get("PATH"))
            actual_profile = launcher["actual_profile"]
            patches = launcher["patches"]
            dsh_home = str(eff_env.get("DSH_HOME") or (Path.home() / ".dsh"))
            profile_dir = str(eff_env.get("DSH_PROFILE_DIR")
                              or (Path(dsh_home) / "profiles" / actual_profile))
            config_source = str((Path(profile_dir) / "cordis.patch.yml").resolve())
            provider, model_id = _split_model_spec(model_spec)

            fg_source = {
                "cli": cli_name,
                "executable": exe_name,
                "profile_key": profile_name,
                "actual_profile": actual_profile,
                "patches": patches,
                "model": model_spec,
                "config_source": config_source,
            }
            fg_ok = False
            fg_reason: str | None = None
            if not resolved_exe:
                fg_reason = f"PATH 中找不到前台可执行文件 {exe_name}"
            elif not Path(config_source).is_file():
                fg_reason = f"前台 DSH 配置文件不存在：{config_source}"
            else:
                dump_cmd = [resolved_exe, "--profile", actual_profile]
                for p in patches:
                    dump_cmd.extend(["--patch", p])
                dump_cmd.append("--dump-config")
                try:
                    proc = subprocess.run(
                        dump_cmd, cwd=str(work_cwd), env=eff_env,
                        capture_output=True, text=True, encoding="utf-8", errors="replace",
                        timeout=20, check=False,
                    )
                    if proc.returncode == 0:
                        fg_ok = True
                    else:
                        first_err = next((l.strip() for l in (proc.stderr or "").splitlines() if l.strip()), "")
                        fg_reason = f"前台 dsh --profile {actual_profile} --dump-config 退出 {proc.returncode}" + (
                            f"：{first_err[:200]}" if first_err else "")
                except (OSError, subprocess.TimeoutExpired) as exc:
                    fg_reason = f"前台 dsh 只读配置检查失败：{exc}"

            # 复用候选 Framework 的原生只读校验（agent-invoke.ts + adapter-model.ts），不复制安全白名单
            probe_payload = {
                "framework_root": str(fw_root),
                "cwd": str(work_cwd),
                "adapter": adapter,
                "cli_name": cli_name,
                "profile_name": actual_profile,
                "model_spec": model_spec,
                "provider": provider,
                "model_id": model_id,
                "dsh_home": dsh_home,
                "profile_dir": profile_dir,
                "config_source": config_source,
            }
            probe_res: dict[str, Any] = {}
            node_bin = shutil.which("node", path=eff_env.get("PATH"))
            if not node_bin:
                probe_res = {"framework_interface_gap": "PATH 中找不到 node，无法调用候选 Framework 只读校验"}
            else:
                try:
                    p_node = subprocess.run(
                        [node_bin, "-e", _ROLE_PREFLIGHT_NODE_SCRIPT, json.dumps(probe_payload, ensure_ascii=False)],
                        cwd=str(work_cwd), env=eff_env,
                        capture_output=True, text=True, encoding="utf-8", errors="replace",
                        timeout=30, check=False,
                    )
                    if p_node.returncode == 0 and p_node.stdout.strip():
                        probe_res = json.loads(p_node.stdout)
                    else:
                        err_line = next((l.strip() for l in (p_node.stderr or p_node.stdout or "").splitlines() if l.strip()), "")
                        probe_res = {"framework_interface_gap": f"候选 Framework 只读预检进程退出 {p_node.returncode}：{err_line[:240]}"}
                except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
                    probe_res = {"framework_interface_gap": f"候选 Framework 只读预检执行失败：{exc}"}

            if fg_ok and not probe_res.get("framework_interface_gap") and not probe_res.get("foreground_model_ok"):
                fg_ok = False
                fg_reason = probe_res.get("foreground_model_reason") or "前台 DSH 配置与所选模型不匹配"

            roles.append({
                "role": "foreground",
                "adapter": adapter,
                "available": fg_ok,
                "source": fg_source,
                "reason": fg_reason,
            })

            gap = probe_res.get("framework_interface_gap")
            if gap:
                for role_name, ro in (("managed_author", False), ("managed_readonly_reviewer", True)):
                    roles.append({
                        "role": role_name,
                        "adapter": adapter,
                        "available": False,
                        "source": {
                            "cli": cli_name,
                            "profile": "headless",
                            "model": model_spec,
                            "config_source": config_source,
                            "readonly": ro,
                        },
                        "reason": str(gap),
                    })
            else:
                roles.extend(probe_res.get("managed_roles") or [])
        else:
            entry = (central.get("clis") or {}).get(cli_name) or {}
            exe_name = str(entry.get("executable") or cli_name)
            resolved_exe = shutil.which(exe_name, path=eff_env.get("PATH"))
            fg_ok = bool(resolved_exe)
            roles.append({
                "role": "foreground",
                "adapter": adapter,
                "available": fg_ok,
                "source": {"cli": cli_name, "executable": exe_name, "profile": profile_name, "model": model_spec},
                "reason": None if fg_ok else f"PATH 中找不到可执行文件 {exe_name}",
            })
            for role_name, ro in (("managed_author", False), ("managed_readonly_reviewer", True)):
                roles.append({
                    "role": role_name,
                    "adapter": adapter,
                    "available": fg_ok,
                    "source": {"cli": cli_name, "executable": exe_name, "profile": profile_name, "model": model_spec, "readonly": ro},
                    "reason": None if fg_ok else f"PATH 中找不到可执行文件 {exe_name}",
                })

        cfg_blockers = [
            f"{cfg.get('id') or cli_name}/{r['role']}: {r.get('reason') or 'unavailable'}"
            for r in roles if not r.get("available")
        ]
        all_blockers.extend(cfg_blockers)
        config_reports.append({
            "cli_config_id": cfg.get("id"),
            "cli": cli_name,
            "adapter": adapter,
            "model": model_spec,
            "ready": not cfg_blockers,
            "roles": roles,
            "blockers": cfg_blockers,
        })

    ready = bool(config_reports) and any(item["ready"] for item in config_reports)
    return {
        "ready": ready,
        "checked_at": now(),
        "framework_root": str(fw_root),
        "configurations": config_reports,
        "blockers": all_blockers,
    }


def command_plan(plans: list[CasePlan], jobs: int,
                 base_end_at: str | None = None,
                 continue_case: str | None = None,
                 continue_end_at: str | None = None) -> int:
    validate_phase_overrides(base_end_at, continue_case, continue_end_at, plans)
    if jobs < len(plans):
        raise SystemExit(
            f"[multi] 隔离并行 plan 要求 jobs >= Case 数量（{jobs} < {len(plans)}）")
    role_preflight = preflight_cli_roles(CLI_CONFIGURATIONS)
    print(json.dumps({
        "cases": [
            {**plan.as_dict(), "requested_end_at": requested_end_at(
                plan, base_end_at, continue_case, continue_end_at)}
            for plan in plans
        ],
        "jobs": jobs,
        "workspace": str(DEMO_ROOT),
        "role_preflight": role_preflight,
        "policy": {
            "initial_start": "sequential_confirmed_then_parallel_run",
            "start_max_attempts": START_MAX_ATTEMPTS,
            "phase_active_parallelism": jobs,
            "same_feature_parallelism": 0,
            "coding_parallelism": jobs,
            "awaiting_reply": "host_reply_required_per_isolated_case",
            "workspace_copy": "denylist_without_output_test_tools_features_git",
            "interaction_interval_sec": INTERACTION_INTERVAL_SEC,
            "automation_interval_sec": AUTOMATION_INTERVAL_SEC,
            "automation_stability_confirmations": 2,
            "workspace_output_retention": "retain_until_next_suite_start",
            "cli_configurations": [item["id"] for item in CLI_CONFIGURATIONS],
            "content_rejection_retries_per_config":
                CLI_RETRY_POLICY["content_rejection_retries_per_config"],
            "auth_failure_scope": CLI_RETRY_POLICY["auth_failure_scope"],
        },
    }, ensure_ascii=False, indent=2))
    return 0


def command_start(plans: list[CasePlan], suite_id: str, jobs: int,
                  base_end_at: str | None = None,
                  continue_case: str | None = None,
                  continue_end_at: str | None = None,
                  non_sandbox_authorized: bool = False,
                  preserve_current_features: bool = False,
                  authorize_update: bool = False) -> int:
    # 只读后台角色预检在任何临时现场清理、doc/features 迁移或业务尝试前完成
    role_preflight = preflight_cli_roles(CLI_CONFIGURATIONS)
    if not role_preflight.get("ready"):
        detail = "；".join(role_preflight.get("blockers") or ["无可用角色组合"])
        raise SystemExit(
            f"[multi] 启动前只读角色预检未通过（未清理临时现场、未启动业务尝试）：{detail}"
        )
    path, suite = create_suite(plans, suite_id, jobs, base_end_at,
                               continue_case, continue_end_at,
                               non_sandbox_authorized,
                               preserve_current_features,
                               authorize_update=authorize_update)
    suite["role_preflight"] = role_preflight
    save_suite(path / "suite.json", suite)
    prepare_suite_preflight(path, suite)
    schedule_pending(suite)
    suite["status"] = finalize_suite_status(suite, readonly=True)
    save_suite(path / "suite.json", suite)
    print(json.dumps(control_payload(suite), ensure_ascii=False, indent=2), flush=True)
    return 0


def _run_poll_cycle(suite_id: str, wait_sec: int, max_chars: int) -> tuple[Path, dict[str, Any], dict[str, Any]]:
    """`command_poll` 与 `command_watch` 共用的单次推进与投影：只有 `poll_suite` 推进游标与保存观测。"""
    path, suite = load_suite(suite_id)
    if suite.get("status") in {"finished", "failed", "stopped"}:
        return path, suite, control_payload(suite)
    before = progress_snapshot(suite)
    event_cursor = len(suite.get("events", []))
    poll_suite(suite, wait_sec, max_chars)
    settle_scripted_interactions(suite, max_chars)
    suite["status"] = finalize_suite_status(suite, readonly=True)
    save_suite(path / "suite.json", suite)
    events = list(suite.get("events", []))[event_cursor:]
    interactions = interaction_events(events)
    changes = progress_changes(before, suite, interactions)
    return path, suite, control_payload(suite, interactions=interactions, changes=changes)


def command_poll(suite_id: str, wait_sec: int, max_chars: int) -> int:
    if wait_sec < 0 or max_chars <= 0:
        raise SystemExit("[multi] --wait-sec 必须 >= 0，--max-chars 必须 > 0")
    _, suite, payload = _run_poll_cycle(suite_id, wait_sec, max_chars)
    print(json.dumps(payload, ensure_ascii=False, indent=2), flush=True)
    if suite.get("status") in {"failed", "stopped"}:
        return 2
    return 0


#: watch 连续失败几次就退出：装置自己坏了，不能一直空转。
WATCH_MAX_FAILURES = 3


def watch_exit_reason(payload: dict[str, Any]) -> str | None:
    """这一次 poll 之后该不该把控制权交回宿主：先检查逐案可执行宿主动作（含终态下未核实的待核/未确认污染），
    再判 suite 终态 finalize；已固定初段快照且保活等待评审的案（`await_initial_review`）不触发退出。"""
    actionable: list[tuple[Any, str]] = []
    for c in (payload.get("cases") or []):
        action = c.get("action")
        if action is None:
            action = derive_case_action(c)
        if action in ACTIONABLE_CASE_ACTIONS:
            actionable.append((c.get("case"), str(action)))
    if actionable:
        parts = [f"{name}({act})" for name, act in actionable]
        return f"要宿主处置：{'、'.join(parts)}"
    if payload.get("suite_terminal"):
        return "suite 已结束：finalize"
    if payload.get("adaptive_reply_requests"):
        cases = "、".join(str(r.get("case")) for r in payload["adaptive_reply_requests"])
        return f"要回话：{cases}"
    return None


def command_watch(suite_id: str, interval: int, max_chars: int) -> int:
    """按间隔委托零等待 poll，直到需要宿主执行具体动作或 suite 终态。"""
    if interval < 1:
        raise SystemExit("[multi] --interval 必须 >= 1")
    path, _ = load_suite(suite_id)
    host_dir = path / "host"
    host_dir.mkdir(parents=True, exist_ok=True)
    failures = 0
    while True:
        try:
            _, _, payload = _run_poll_cycle(suite_id, 0, max_chars)
            write_json(host_dir / "last-poll.json", payload)
            failures = 0
        except Exception as exc:  # noqa: BLE001 —— 失败计数，连续失败才退出
            failures += 1
            reason = None if failures < WATCH_MAX_FAILURES else f"poll 连续失败 {failures} 次：{exc}"
            if reason:
                print(json.dumps({"exit": reason}, ensure_ascii=False), flush=True)
                return 2
            time.sleep(interval)
            continue
        reason = watch_exit_reason(payload)
        if reason:
            print(json.dumps({"exit": reason, "last_poll": str(host_dir / "last-poll.json")},
                             ensure_ascii=False), flush=True)
            return 0
        time.sleep(interval)


def run_view(record: dict[str, Any]) -> dict[str, Any]:
    """一个 Case 当前运行在哪、每一轮 CLI 会话的原始记录在哪 —— 只读，从已有记录派生，不另存一份运行列表。

    当前运行目录按 latest/active 指针解析；每一轮按 `live.jsonl` 里的 `cli_run_started`（回合与 runtime id）
    对上 `cli-runtime/<id>/run.json`（会话、状态、起止时间）。对不上的如实标出来，不按文件修改时间猜。
    """
    state = run_pointer_state(str(record["case"]), record.get("run_id")) or {}
    run_dir = Path(str(state["run_dir"])) if state.get("run_dir") else None
    view: dict[str, Any] = {"run_id": record.get("run_id"), "run_dir": str(run_dir) if run_dir else None,
                            "cli_run_id": state.get("cli_run_id"), "cli_runs": []}
    for key in ("conclude_reason", "early_end_ref", "reprobe_error_at_request", "reprobe_error_at_consume",
                "pending_host_check", "target_missing_at_consume", "target_closed_at_consume",
                "concluded_turn", "concluded_segment", "stop_kind"):
        if state.get(key) is not None:
            view[key] = state[key]
    if run_dir is None:
        view["problem"] = "当前运行目录解析不到"
        return view
    live = run_dir / "live.jsonl"
    try:
        lines = live.read_text(encoding="utf-8").splitlines()
    except OSError:
        view["problem"] = "live.jsonl 读不到，回合与会话对不上"
        return view
    for line in lines:
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if not isinstance(event, dict) or event.get("type") != "cli_run_started":
            continue
        runtime_id = str(event.get("cli_run_id") or "")
        runtime_dir = run_dir / "cli-runtime" / runtime_id
        record_json = read_json(runtime_dir / "run.json")
        item: dict[str, Any] = {"turn": event.get("turn"), "runtime_id": runtime_id, "path": str(runtime_dir)}
        if isinstance(record_json, dict):
            item.update({key: record_json.get(key) for key in
                         ("session_id", "status", "started_at", "finished_at", "failure_kind")})
        else:
            item["status"] = "runtime_record_missing"
        view["cli_runs"].append(item)
    return view


def command_status(suite_id: str) -> int:
    path, suite = load_suite(suite_id)
    del path
    # Read-only view: derive current evidence in memory, never save suite/state or
    # advance cursors, observations, interactions, or stability confirmations.
    suite["status"] = finalize_suite_status(suite, readonly=True)
    for record in suite.get("case_states", {}).values():
        reconcile_record_phase(record)
    payload = summary(suite)
    payload["runs"] = {case: run_view(record) for case, record in suite.get("case_states", {}).items()}
    payload["read_only"] = True
    payload["driver_hint"] = "status 不消费事件或发送回复；正式驱动使用 start 后连续 poll"
    print(json.dumps(payload, ensure_ascii=False, indent=2), flush=True)
    return 0


#: 宿主这一句话是哪一种，直接决定它对观测的影响，所以要分开记账而不是只数次数。
#:   planned   —— 按规划条目表达需求方的立场（`--step` 指名是哪一条）
#:   answered  —— 回答模型主动提出的问题
#:   neutral   —— 模型没有提问，只给一句不含事实的推进：不替它确认材料、范围、口径，
#:                不含做法或写作指引，也不重放上一条的编号（下一轮可能是另一组选项）
#:   improvised—— 以上都不是：宿主自己的话。**这一类会污染观测**，评测时要单独看
HOST_REPLY_KINDS = ("planned", "answered", "neutral", "improvised")


def reply_input_problem(record: dict[str, Any], reply_kind: str, steps: list[str],
                        deliver: list[str], *, text: str | None = None) -> str | None:
    """参数本身的形态：step 在规划里、与回复类型相符，step 与补料不重复；neutral 须严格用标准中性文本且无夹带补料。"""
    script = {str(s.get("id") or ""): s for s in record.get("interaction_script") or []}
    if len(set(steps)) != len(steps):
        return f"--step 有重复：{'、'.join(steps)}"
    unknown = [s for s in steps if s not in script]
    if unknown:
        return f"规划里没有这些条目：{'、'.join(unknown)}（有 {'、'.join(script) or '无'}）"
    if reply_kind == "planned" and not steps:
        return "planned 回复要用 --step 指名这次实际回答了规划里哪几条"
    if reply_kind != "planned" and steps:
        return f"{reply_kind} 回复不带 --step：只有按规划立场作答才登记覆盖的条目"
    if len(set(deliver)) != len(deliver):
        return f"--deliver 有重名：{'、'.join(deliver)}"
    if reply_kind == "neutral":
        if deliver:
            return "neutral 回复不带 --deliver：不能借中性推进向模型投递补充材料"
        if text is not None and text.strip() != NEUTRAL_CONTINUATION_TEXT:
            return (
                "neutral 回复正文必须严格等于标准中性推进语"
                f"（{NEUTRAL_CONTINUATION_TEXT}），禁止夹带自定义提示或业务判断"
            )
    return None


def reply_state_problem(record: dict[str, Any], steps: list[str], deliver: list[str]) -> str | None:
    """新发送才核的当前条件：step 必须属于当前段（initial/update）、等待类型与阶段前提对得上这一问，补料现在可读。"""
    script = {str(s.get("id") or ""): s for s in record.get("interaction_script") or []}
    awaiting = record.get("last_awaiting") or {}
    if awaiting.get("prompt_complete") is False:
        return f"当前实问原文截断或不完整（source={awaiting.get('prompt_source')}），请先核实或恢复本轮全文，禁止在缺原话时答复或投料"
    seg = current_segment(record)
    for step_id in steps:
        step = script[step_id]
        step_seg = str(step.get("segment") or "initial")
        if step_seg != seg:
            return f"条目 {step_id} 属于 {step_seg} 段，当前是 {seg} 段，不允许跨段投递"
        if step.get("expected_kind") and step.get("expected_kind") != awaiting.get("kind"):
            return f"条目 {step_id} 的等待类型是 {step.get('expected_kind')}，这一问是 {awaiting.get('kind')}"
    declared = {str(item.get("file") or "") for item in record.get("supplements") or []}
    root = CASES_ROOT / str(record.get("case") or "") / "supplements"
    missing = [n for n in deliver if n not in declared or not (root / n).is_file()]
    if missing:
        return f"补料不在本 Case 的 supplements/ 声明里或读不到：{'、'.join(missing)}"
    return None


def answered_reply(suite: dict[str, Any], case_id: str, run_id: str, turn: str,
                   *, segment: str | None = None) -> dict[str, Any] | None:
    """这一个 run（与同 segment）的这一问已有的成功回复（观测记录里），没有返回 None。"""
    bundle_root = suite.get("bundle_root")
    if not bundle_root or not case_id or not run_id or not turn:
        return None
    path = Path(str(bundle_root)) / "cases" / case_id / "observations.jsonl"
    if not path.is_file():
        return None
    hit = None
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            item = json.loads(line)
        except ValueError:
            continue
        if item.get("kind") != "interaction_reply" or item.get("result") != "accepted":
            continue
        if str(item.get("run_id")) != run_id or str(item.get("turn")) != turn:
            continue
        if segment is not None and item.get("segment") and str(item.get("segment")) != str(segment):
            continue
        hit = item
    return hit


def segment_user_choice_evidence(suite: dict[str, Any], case_id: str, *,
                                 run_id: str | None = None,
                                 segment: str | None = None) -> dict[str, Any]:
    """按同案、同 run、同段收集 `result=accepted` 的原问与实答及实际初始请求；绝不跨段借用或读 `last_reply_text` / `end_at`。"""
    import run_case as rc  # noqa: PLC0415
    record = (suite.get("case_states") or {}).get(case_id) or {}
    target_run_id = str(run_id or record.get("run_id") or "").strip()
    target_seg = str(segment or current_segment(record) or "initial").strip()
    bundle_root = suite.get("bundle_root")
    case_dir = (Path(str(bundle_root)) / "cases" / case_id) if (bundle_root and case_id) else None
    run_dir = (case_dir / target_run_id) if (case_dir is not None and target_run_id) else None
    return rc.collect_segment_user_choice_evidence(
        case_id, run_id=target_run_id, segment=target_seg,
        case_dir=case_dir, run_dir=run_dir,
    )


def _neutral_actor_attribution(
    suite: dict[str, Any], observer_session: str = "", brief_context: bool = False,
    *, case_id: str = "", record: dict[str, Any] | None = None, observer_proof: str = "",
) -> tuple[str, str | None, str]:
    """仅当显式传入且通过宿主派发 + 首屏实收 + 逐轮判断交回完整闭环校验时，才归因 observer_neutral / known；
    仅凭 observer_session 与 brief_sha256、brief_context=True 或自报文件一律归因 ('host', None, 'unknown')。"""
    del brief_context
    return _verify_observer_handoff(
        suite,
        observer_session=observer_session,
        observer_proof=observer_proof,
        case_id=case_id,
        record=record,
    )


def command_reply(suite_id: str, case_id: str, text: str,
                  reply_mode: str = "manual", reason: str = "",
                  deliver: list[str] | None = None,
                  step_ids: list[str] | None = None, reply_kind: str = "improvised",
                  run_id: str = "", turn: str = "", *,
                  observer_session: str = "", brief_context: bool = False,
                  observer_proof: str = "") -> int:
    """把宿主这一句回给**宿主指明的那一问**（`--run-id`、`--turn`），不从发送时的最新问题猜。

    分支固定：先查这一问已有的成功回复——同内容重入返回原结果、不再发；内容、材料或覆盖条目不同则拒绝。
    没有成功记录时，目标必须正是当前在等的那一问。预检或发送失败不消费 step；结果不确定时报未知、不自动重发。
    """
    path, suite = load_suite(suite_id)
    if case_id not in suite["case_states"]:
        raise SystemExit(f"[multi] Case 不在 suite 中: {case_id}")
    record = refresh_record(suite["case_states"][case_id])
    steps = [str(s) for s in step_ids or []]
    names = [str(n) for n in deliver or []]
    effective_text = text.strip() if reply_kind == "neutral" else text

    def refuse(error: str, **more: Any) -> int:
        print(json.dumps({"ok": False, "case": case_id, "run_id": run_id, "turn": turn, "error": error, **more},
                         ensure_ascii=False, indent=2))
        return 1
    problem = reply_input_problem(record, reply_kind, steps, names, text=text)
    if problem:
        return refuse(problem)
    wanted = {
        "text": effective_text,
        "deliver": sorted(set(names)),
        "covered_steps": sorted(set(steps)),
    }
    done = answered_reply(suite, case_id, run_id, turn, segment=current_segment(record))
    if done:
        done_cmp = {k: done.get(k) for k in wanted}
        same = done_cmp == wanted
        if not same:
            return refuse("这一问已有一次成功回复，内容、材料或覆盖条目与这次不同，不覆盖", sent=done.get("text"))
        print(json.dumps({"ok": True, "case": case_id, "already_sent": True, "run_id": run_id, "turn": turn,
                          "at": done.get("at")}, ensure_ascii=False, indent=2))
        return 0
    iso_block = _isolation_action_block(record)
    if iso_block:
        return refuse(iso_block, action=derive_case_action(record))
    if (record.get("promotions") or {}).get("initial") and not record.get("resumed_update"):
        # 第一段已经回流成终稿：再在第一段里继续会让工作区与回流的那一份分叉
        return refuse("第一段已回流，不再在第一段里继续；要进第二段用 resume-update")
    problem = reply_state_problem(record, steps, names)
    if problem:
        return refuse(problem)
    awaiting = record.get("last_awaiting") or {}
    if record.get("status") != WAITING_STATUS or str(record.get("run_id")) != run_id \
            or str(awaiting.get("turn")) != turn:
        return refuse("目标不是当前在等的那一问，回复不落到别的问题上",
                      current={"status": record.get("status"), "run_id": record.get("run_id"),
                               "turn": awaiting.get("turn")})
    seg = current_segment(record)
    actor_source, obs_sid, obs_identity_status = _neutral_actor_attribution(
        suite, observer_session, brief_context,
        case_id=case_id, record=record, observer_proof=observer_proof,
    )
    decl_sid = str(observer_session or "").strip() or None
    decl_proof = str(observer_proof or "").strip() or None
    neutral_prep = None
    if reply_kind == "neutral":
        probe = record.get("story_cli_status")
        if probe is None and record.get("workspace") and record.get("feature"):
            ws_p = Path(str(record["workspace"]))
            if _find_installed_story_cli(ws_p) is not None:
                probe = probe_story_cli_status(ws_p, str(record["feature"]))
                record["story_cli_status"] = probe
        n_err, q_cls = _neutral_continuation_problem(record, probe, allow_nl=True)
        if n_err:
            return refuse(n_err, question_classification=q_cls, case_action=derive_case_action(record))
        neutral_prep = _prepare_neutral_stall_window(record, run_id=run_id, seg=seg, turn=turn, cls=q_cls)
        if neutral_prep["action"] == "duplicate":
            return refuse("同一停轮窗口已受理过一次中性续行，不再重复发送", stalled_windows=neutral_prep["windows"])
        if neutral_prep["action"] == "limit_reached":
            next_wins = _stop_stalled_no_question(
                record, suite, run_id=run_id, seg=seg, turn=turn,
                windows=neutral_prep["windows"], cur_digest=neutral_prep["cur_digest"],
                cur_snap=neutral_prep["cur_snap"], source=actor_source,
            )
            save_suite(path / "suite.json", suite)
            print(json.dumps({
                "ok": False, "case": case_id, "run_id": run_id, "turn": turn,
                "stalled_no_question": True, "action": "stalled_no_question",
                "source": actor_source, "observer_session": obs_sid,
                "observer_identity_status": obs_identity_status,
                "windows": next_wins, "error": "已达两次中性续行上限且仍无业务进展，停报 stalled_no_question",
            }, ensure_ascii=False, indent=2))
            return 1
    deliver_args: list[str] = []
    for name in names:
        deliver_args.extend(("--deliver", name))
    returncode, payload, stdout, stderr = invoke_case(
        case_id, "reply", "--text", effective_text, *deliver_args, "--run-id", run_id, "--turn", turn, suite=suite)
    accepted = returncode == 0 and bool((payload or {}).get("ok"))
    result = "accepted" if accepted else "refused" if payload else "unknown"
    prompt_val = awaiting.get("prompt") or awaiting.get("message")
    interaction = {
        "kind": "interaction_reply",
        "mode": reply_mode,
        # 这一句是「按规划 / 答提问 / 中性推进 / 宿主自己的话」——评测要据它判断
        # 这份产物有多少受了宿主话术影响，只数次数是答不出这个问题的。
        "reply_kind": reply_kind,
        "source": actor_source,
        "observer_identity_status": obs_identity_status,
        **({"observer_session": obs_sid} if obs_sid else {}),
        **({"declared_observer_session": decl_sid} if (not obs_sid and decl_sid) else {}),
        **({"declared_observer_proof": decl_proof} if (not obs_sid and decl_proof) else {}),
        "segment": seg,
        "run_id": run_id, "turn": turn,
        "text": wanted["text"],
        "deliver": wanted["deliver"],
        "covered_steps": wanted["covered_steps"],
        "reason": reason,
        "delivered": (payload or {}).get("delivered") or [],
        "prompt": prompt_val,
        "result": result,
        "returncode": returncode,
    }
    append_event(suite, "case_reply", case=case_id, returncode=returncode, result=result,
                 reply_mode=reply_mode, reply_kind=reply_kind, run_id=run_id, turn=turn,
                 covered_steps=wanted["covered_steps"], reason=reason,
                 source=actor_source, observer_identity_status=obs_identity_status,
                 **({"observer_session": obs_sid} if obs_sid else {}))
    append_case_observation(suite, case_id, interaction)
    if not accepted:
        record["last_error"] = {"stdout": stdout[-4000:], "stderr": stderr[-4000:], "result": result}
    else:
        record["last_reply_status"] = "accepted"
        record["last_reply_text"] = effective_text
        record["last_reply_attribution"] = {
            "source": actor_source,
            "observer_session": obs_sid,
            "observer_identity_status": obs_identity_status,
            **({"declared_observer_session": decl_sid} if (not obs_sid and decl_sid) else {}),
            **({"declared_observer_proof": decl_proof} if (not obs_sid and decl_proof) else {}),
            "reply_kind": reply_kind,
            "run_id": run_id,
            "turn": turn,
            "at": now(),
        }
        if (payload or {}).get("superseded_checkpoint"):
            # 第一段在答复后继续：之前固定的快照不是终稿，作废记录留证据，答完重新 checkpoint。
            # 快照与依赖已同组改名：记录改指它们现在的位置，摘要与清单摘要原样，旧记录仍读得到自己那一版
            stale = dict((record.get("checkpoints") or {}).pop("initial", None) or {})
            parts = payload.get("superseded_parts") or {}
            stale["path"] = parts.get("tree", payload["superseded_checkpoint"])
            if isinstance(stale.get("dependencies"), dict) and "dependencies" in parts:
                stale["dependencies"] = {**stale["dependencies"], "path": parts["dependencies"]}
            if isinstance(stale.get("review"), dict) and "review" in parts:
                stale["review"] = {**stale["review"], "path": parts["review"]}
            record.setdefault("superseded_checkpoints", []).append({**stale, "superseded_at": now()})
        record["last_replied_turn"] = awaiting.get("turn")
        record["last_human_reply_at"] = now()
        record["automation_observation_state"] = "reply_sent"
        record_delivery(record, (payload or {}).get("delivered") or [])
        if neutral_prep is not None:
            new_wins = list(neutral_prep["windows"]) + [{
                "run_id": run_id, "segment": seg, "turn": turn,
                "digest": neutral_prep["cur_digest"],
                "snapshot": neutral_prep["cur_snap"],
                "at": now(),
                "action": "neutral_nudge", "source": actor_source,
                "observer_identity_status": obs_identity_status,
                **({"observer_session": obs_sid} if obs_sid else {}),
            }]
            record["stall_state"] = {"segment": seg, "stalled_windows": new_wins, "status": "active"}
            record["stalled_no_question"] = False
            record["interaction_state"] = "neutral_sent"
            record["last_reply_status"] = "neutral_sent"
        else:
            record["interaction_state"] = (
                "adaptive_sent" if reply_mode == "adaptive" else record.get("interaction_state"))
            record_answered(record, steps)
            if steps:
                existing_st = {
                    (str(it.get("step") or ""), str(it.get("run_id") or ""),
                     str(it.get("segment") or ""), str(it.get("turn") or ""))
                    for it in (record.get("answered_step_turns") or []) if isinstance(it, dict)
                }
                for st in steps:
                    st_key = (str(st), run_id, seg, turn)
                    if st_key not in existing_st:
                        existing_st.add(st_key)
                        record.setdefault("answered_step_turns", []).append({
                            "step": str(st), "run_id": run_id, "segment": seg, "turn": turn, "at": now(),
                        })
            req = record.get("last_adaptive_request") or {}
            q_id = req.get("structured_question_id")
            q_basis = req.get("structured_question_basis")
            if not (q_id and q_basis) and str(req.get("run_id") or "") == run_id and str(req.get("turn") or "") == turn:
                q_id, q_basis = _structured_question_from_probe(record.get("story_cli_status"))
            if q_id and q_basis and not answered_question(record, str(q_id), str(q_basis), seg):
                record.setdefault("answered_questions", []).append({
                    "id": str(q_id), "basis": str(q_basis), "segment": seg,
                    "run_id": run_id, "turn": turn, "at": now(),
                })
            # 仅记录宿主真实回话已入队（run_id/segment/turn），绝不在入队时提前清空停滞窗；
            # 清窗留待 worker 实收（human_reply + reply_consumed）后由 refresh_record/_analyze_directional_progress 统一判定。
            if run_id and turn:
                existing_ht = {
                    (str(it.get("run_id") or ""), str(it.get("segment") or ""), str(it.get("turn") or ""))
                    for it in (record.get("answered_human_turns") or []) if isinstance(it, dict)
                }
                if (run_id, seg, turn) not in existing_ht:
                    record.setdefault("answered_human_turns", []).append({
                        "run_id": run_id, "segment": seg, "turn": turn, "kind": reply_kind, "at": now(),
                    })
        if steps:
            append_event(suite, "planned_step_covered", case=case_id,
                         steps=wanted["covered_steps"], interaction_index=record["interaction_index"])
        record.setdefault("host_reply_kinds", []).append(reply_kind)
    save_suite(path / "suite.json", suite)
    print(json.dumps(payload or {"ok": False, "returncode": returncode, "result": result,
                                 "stdout": stdout[-4000:], "stderr": stderr[-4000:],
                                 **({"note": "发送结果未知：先核这个 run 的 events.jsonl 有没有收到这句，不自动重发"}
                                    if result == "unknown" else {})},
                     ensure_ascii=False, indent=2))
    return 0 if accepted else 1


def command_retry(suite_id: str, case_id: str, reason: str) -> int:
    """人授权后重启**一个** Case，其它 Case 一律不动。

    配置组自带的重试等的是一个失败信号（400 内容审查、401 鉴权），而**挂起不产生
    失败信号**：进程活着、租约健康、状态 running，从装置的每个指标看都正常，
    它只是不再吐字。那种情况下机制在旁边待命，永远等不到该它出场。

    所以处置入口留给人：装置报「多久没产出」（`events_idle_sec` / `stalled`），
    要不要重启由人判断——可能它还在想，自动重启会把正在进行的工作丢掉。

    重启走的是配置组同一条链路（干净基线、attempt+1），不新写一套；
    失败 run 的 artifact、事件与 attempt 记录照常留档。
    """
    path, suite = load_suite(suite_id)
    records = suite.get("case_states", {})
    if case_id not in records:
        raise SystemExit(f"[multi] 未知 Case: {case_id}")
    record = records[case_id]
    refresh_record(record)
    before = dict(record)

    # 先让这个 Case 的 worker 停下来——只停它一个。
    if record.get("status") in ACTIVE_STATUS:
        returncode, _, _, _ = invoke_case(case_id, "stop", suite=suite)
        append_event(suite, "case_stop", case=case_id, returncode=returncode,
                     reason="human_authorized_retry")

    index = int(record.get("cli_config_index") or 0)
    request_case_retry(suite, record, config_index=index,
                       reason=reason or "human_authorized_retry",
                       failure_kind="stalled")
    schedule_pending(suite)
    suite["status"] = finalize_suite_status(suite, readonly=True)
    save_suite(path / "suite.json", suite)
    sys.stdout.write(json.dumps({
        "ok": True, "case": case_id,
        "was": {"status": before.get("status"),
                "events_idle_sec": before.get("events_idle_sec")},
        "now": {"status": record.get("status"),
                "attempt": record.get("attempt"),
                "cli_config_id": record.get("cli_config_id")},
        "note": "只重启了这一个 Case；其它 Case 未受影响。失败 run 的证据保留。",
    }, ensure_ascii=False, indent=2) + "\n")
    return 0


def command_checkpoint(suite_id: str, case_id: str, point: str) -> int:
    """把某一段的产物与同窗只读评审证据固定成不可变快照。**worker 必须正停着**，判据在 Case 侧。

    原生会话在每次 checkpoint（含同窗心跳重入）前抓取到临时目录并用目标相对路径归一化 manifest 后交给
    `run_case.py checkpoint`：同窗未变时稳定复用、不覆盖；真实原生会话变化或已签包损坏时拒绝覆写并报漂移。"""
    path, suite = load_suite(suite_id)
    if case_id not in suite["case_states"]:
        raise SystemExit(f"[multi] Case 不在 suite 中: {case_id}")
    record = refresh_record(suite["case_states"][case_id])
    state = run_pointer_state(case_id, record.get("run_id")) or {}
    run_dir = Path(str(state.get("run_dir") or "")) if state.get("run_dir") else None
    native_meta: dict[str, Any] | None = None
    stage_ns_dir: Path | None = None
    extra_args: list[str] = []
    disk_state: dict[str, Any] = {}
    if run_dir is not None and _long(run_dir).is_dir():
        import run_case as rc  # noqa: PLC0415
        disk_state = rc.read_state(run_dir)
    expected_run_id = str((disk_state.get("run_id") if isinstance(disk_state, dict) and disk_state else None)
                          or state.get("run_id") or record.get("run_id") or "").strip() or None
    expected_turn = (disk_state.get("awaiting_turn") if isinstance(disk_state, dict) and disk_state else None)
    if expected_turn is None:
        expected_turn = state.get("awaiting_turn")
    if expected_turn is None:
        expected_turn = (record.get("last_awaiting") or {}).get("turn")
    expected_kind = str((disk_state.get("awaiting_kind") if isinstance(disk_state, dict) and disk_state else None)
                        or state.get("awaiting_kind") or (record.get("last_awaiting") or {}).get("kind") or "").strip() or None
    expected_segment = current_segment(record)
    disk_seg = str((disk_state.get("checkpoint_stage") if isinstance(disk_state, dict) and disk_state else None) or "").strip()
    seg_mismatch: str | None = None
    if point != expected_segment:
        seg_mismatch = f"检查点 point（{point}）与当前真实段（{expected_segment}）不一致，拒绝签发"
    elif disk_seg and disk_seg != point:
        seg_mismatch = f"检查点 point（{point}）与磁盘 state.checkpoint_stage（{disk_seg}）不一致，拒绝签发"
    elif expected_kind in ("initial_checkpoint", "update_checkpoint") and expected_kind != f"{point}_checkpoint":
        seg_mismatch = f"检查点 point（{point}）与等待类型（{expected_kind}）不一致，拒绝签发"
    if seg_mismatch:
        payload = {"ok": False, "error": seg_mismatch}
        record["last_error"] = {"error": seg_mismatch}
        append_event(suite, "case_checkpoint", case=case_id, point=point, returncode=1)
        save_suite(path / "suite.json", suite)
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 1
    if run_dir is not None and _long(run_dir).is_dir():
        import run_case as rc  # noqa: PLC0415
        cur_status = str((disk_state.get("status") if isinstance(disk_state, dict) and disk_state else None)
                         or state.get("status") or record.get("status") or "").strip()
        pending_window = _long(run_dir / rc.REPLY_FILE).exists() or _long(run_dir / rc.RESUME_FILE).exists()
        if cur_status == WAITING_STATUS and not pending_window:
            stage_ns_dir = run_dir / "checkpoints" / f".{point}.native-stage-{os.getpid()}"
            shutil.rmtree(_long(stage_ns_dir), ignore_errors=True)
            _long(stage_ns_dir).mkdir(parents=True, exist_ok=True)
            extra_args = ["--native-sessions-dir", str(stage_ns_dir)]
            try:
                native_meta = capture_native_sessions(suite, record, dest_root=stage_ns_dir)
            except Exception as exc:  # noqa: BLE001
                native_meta = {"status": "capture_failed", "error": str(exc)}
                try:
                    write_json(stage_ns_dir / "native-capture-error.json", {
                        "status": "capture_failed",
                        "manifest_error": str(exc),
                        "target_root": str(stage_ns_dir),
                        "at": now(),
                    })
                except OSError:
                    pass
    if expected_run_id:
        extra_args.extend(["--expected-run-id", expected_run_id])
    if expected_turn is not None:
        extra_args.extend(["--expected-turn", str(expected_turn)])
    if expected_kind:
        extra_args.extend(["--expected-awaiting-kind", expected_kind])
    extra_args.extend(["--expected-segment", point])
    try:
        returncode, payload, stdout, stderr = invoke_case(
            case_id, "checkpoint", "--point", point, *extra_args, suite=suite)
    finally:
        if stage_ns_dir is not None:
            shutil.rmtree(_long(stage_ns_dir), ignore_errors=True)
    if returncode == 0 and isinstance(payload, dict):
        review_path = payload.get("review_path")
        iso_summary = None
        if review_path:
            rp = Path(str(review_path))
            ev_path = rp / "events.jsonl"
            if ev_path.is_file():
                try:
                    import measure_run  # noqa: PLC0415
                    iso = measure_run.scan_events_isolation(ev_path, rp)
                    iso_summary = _effective_isolation(record, base_iso={
                        "contaminated": bool(iso.get("contaminated")),
                        "contaminated_segments": list(iso.get("contaminated_segments") or []),
                        "confirmed_count": len(iso.get("confirmed_findings") or []),
                        "pending_host_check_count": len(iso.get("pending_host_check") or []),
                    }, run_id=str(payload.get("run_id") or record.get("run_id") or ""), segment=point)
                except Exception as exc:  # noqa: BLE001
                    iso_summary = {"error": str(exc)}
        record.setdefault("checkpoints", {})[point] = {
            "path": payload.get("path"), "digest": payload.get("digest"),
            "session": payload.get("session"), "run_id": payload.get("run_id") or record.get("run_id"),
            "turn": payload.get("turn"), "at": now(),
            "dependencies": {"path": payload.get("dependencies_path"),
                             "manifest_sha256": payload.get("dependencies_manifest_sha256"),
                             "status": payload.get("dependencies_status")},
            "review": {"path": review_path,
                       "manifest_sha256": payload.get("review_manifest_sha256"),
                       "event_line_count": payload.get("event_line_count"),
                       "missing_items": payload.get("review_missing_items") or [],
                       "native_sessions": native_meta,
                       "isolation": iso_summary},
            "usage": snapshot_usage(suite, record, point)}
    else:
        record["last_error"] = {"stdout": stdout[-2000:], "stderr": stderr[-2000:]}
    append_event(suite, "case_checkpoint", case=case_id, point=point, returncode=returncode)
    save_suite(path / "suite.json", suite)
    print(json.dumps(payload or {"ok": returncode == 0, "returncode": returncode,
                                 "stdout": stdout[-2000:], "stderr": stderr[-2000:]},
                     ensure_ascii=False, indent=2))
    return returncode


def _checkpoint_tree_digest(root: Path) -> str:
    """与 `run_case._tree_digest` 完全同口径的检查点目录摘要（16 位 hex）。"""
    parts = []
    base = _long(root)
    for f in sorted(base.rglob("*")):
        if not f.is_file() or f.is_symlink():
            continue
        parts.append(f"{f.relative_to(base).as_posix()}:{hashlib.sha256(f.read_bytes()).hexdigest()}")
    return hashlib.sha256("\n".join(parts).encode("utf-8")).hexdigest()[:16]


def command_promote_checkpoint(suite_id: str, case_id: str, point: str) -> int:
    """把**固定下来的那一份**回流到维护仓 doc/features：第一段按原编号，第二段另名 `<编号>-update`。

    回流前复用 `run_case.verify_checkpoint_bundle` 统一校验 suite 登记、固定树摘要、依赖清单及其全部依赖副本、
    已签评审包及其全部原件与无未登记额外文件；任一项缺失或漂移都拒绝回流。
    """
    path, suite = load_suite(suite_id)
    if case_id not in suite["case_states"]:
        raise SystemExit(f"[multi] Case 不在 suite 中: {case_id}")
    record = refresh_record(suite["case_states"][case_id])
    fixed = (record.get("checkpoints") or {}).get(point) or {}
    saved = fixed.get("path")
    if not saved or not Path(saved).is_dir():
        raise SystemExit(f"[multi] {case_id} 的 {point} 快照还没固定，先 checkpoint")
    source = Path(saved)
    reg_bundle_root = str(suite.get("bundle_root") or "").strip()
    if reg_bundle_root:
        try:
            if Path(reg_bundle_root).resolve() != path.resolve():
                raise SystemExit(
                    f"[multi] suite.json 的 bundle_root（{reg_bundle_root}）与已加载 suite 目录（{path}）不一致，拒绝回流")
        except OSError as exc:
            raise SystemExit(f"[multi] suite.json 的 bundle_root 不可解析（{exc}），拒绝回流")
    bundle_root = path
    reg_run_id = str(
        fixed.get("run_id")
        or (record.get("initial_run_id") if point == "initial" else "")
        or record.get("run_id")
        or ""
    ).strip()
    reg_out = str(record.get("out_dir") or "").strip()
    if not reg_run_id:
        raise SystemExit(f"[multi] {case_id} 的 suite 登记缺少 {point} run_id，拒绝回流")
    # 独立按 suite + case + 检查点所属 run_id 确立应读检查点目录，绝不由待校验的 fixed.path 或登记 out_dir 回退反推
    anchored_run_dir = bundle_root / "cases" / case_id / reg_run_id
    if not anchored_run_dir.is_dir():
        raise SystemExit(
            f"[multi] {case_id} 的预期检查点运行目录不存在（{anchored_run_dir}），拒绝回退到未锚定路径并拒绝回流")
    import run_case as rc  # noqa: PLC0415
    cp_check = rc.verify_checkpoint_bundle(
        anchored_run_dir / "checkpoints", point, suite_record=record, require_suite_registration=True,
    )
    if not cp_check["ok"] or not cp_check.get("formal_scoring_allowed"):
        reasons = list(cp_check.get("errors") or []) + [
            f"{p.get('kind')}:{p.get('path')}({p.get('reason')})" for p in cp_check.get("pending_items") or []
        ]
        raise SystemExit(
            f"[multi] {case_id} 的 {point} 检查点原件未闭合或存在待核缺项（{'；'.join(reasons)}）——拒绝回流")
    deps = fixed.get("dependencies") or {}
    if is_archive_name(str(record["feature"])):
        raise SystemExit(f"[multi] {case_id} 的需求编号与归档目录 doc/features/archive 同名，拒绝回流")
    # 蓝图与需求同根：需求目录的快照里已经带着它（始终从已核物理归属的锚定检查点目录回流）
    anchored_source = anchored_run_dir / "checkpoints" / point
    result: dict[str, Any] = {"case": case_id, "point": point,
                              **_promote_tree(anchored_source, FEATURES_ROOT / promoted_feature_name(str(record["feature"]), point)),
                              "dependencies": deps}
    record.setdefault("promotions", {})[point] = {**result, "at": now()}
    append_event(suite, "case_checkpoint_promoted", case=case_id, point=point,
                 status=result["status"])
    save_suite(path / "suite.json", suite)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["status"] in ("promoted", "already_promoted") else 1


def _promote_tree(source: Path, destination: Path) -> dict[str, Any]:
    """把一个固定下来的目录回流到维护仓：目的地内容相同算已回流，不同不覆盖、报冲突。"""
    source_digest = _tree_digest(source)
    result: dict[str, Any] = {"source": str(source), "destination": str(destination), "sha256": source_digest}
    if destination.exists():
        if _tree_digest(destination) == source_digest:
            result["status"] = "already_promoted"
        else:
            result["status"] = "destination_conflict"
            result["destination_sha256"] = _tree_digest(destination)
    else:
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(_long(source), _long(destination))
        result["status"] = "promoted"
    return result


def record_answered(record: dict[str, Any], steps: list[str]) -> None:
    """成功回复覆盖的条目并进本 attempt 的已答集合（按脚本顺序，不重复），指针由集合派生。"""
    answered = {*(record.get("answered_steps") or []), *steps}
    script = list(record.get("interaction_script") or [])
    record["answered_steps"] = [str(s.get("id")) for s in script if str(s.get("id") or "") in answered]
    record["interaction_index"] = derived_interaction_index(record)
    record["interaction_state"] = "complete" if record["interaction_index"] >= len(script) else "waiting"


def command_resolve_isolation(suite_id: str, case_id: str, disposition: str, reason: str = "", *,
                              cause: str = "", leak_vector: str = "") -> int:
    """宿主登记对当前隔离待核事件或已确认污染的核实/保全结论。

    - `clear_pending`：仅在未确认污染且存在待核事件时适用；按当前 run_id 与待核事件摘要绑定，
      之后若产生新待核事件会自动重新触发 `review_pending_host_check`；
    - `confirm_contaminated`：将当前待核事件升级为已确认污染并保全（不进入正式评分），
      同步登记 `cause`（`test_apparatus` / `environment` / `unknown`）与 `leak_vector`（缺因留待核）；
    - `acknowledge_contaminated`：仅在已确认污染时适用；确认已保全现场并禁止进入正式评分，
      绝不清除 `contaminated` 标记，仅解除控制面死循环，同样保留/补齐 `cause` 与 `leak_vector`。
    """
    if disposition not in ("clear_pending", "confirm_contaminated", "acknowledge_contaminated"):
        raise SystemExit(f"[multi] 非法 --disposition: {disposition}")
    clean_cause = str(cause or "").strip()
    if clean_cause and clean_cause not in ("test_apparatus", "environment", "unknown"):
        raise SystemExit(f"[multi] 非法 --cause: {clean_cause}（仅允许 test_apparatus / environment / unknown）")
    clean_vector = str(leak_vector or "").strip()
    if not str(reason or "").strip():
        raise SystemExit("[multi] resolve-isolation 必须提供非空 --reason 说明核实/保全依据")
    path, suite = load_suite(suite_id)
    if case_id not in suite["case_states"]:
        raise SystemExit(f"[multi] Case 不在 suite 中: {case_id}")
    record = refresh_record(suite["case_states"][case_id])
    iso = _effective_isolation(record)
    record["isolation"] = iso
    pending_count = _pending_host_check_count(record)
    contaminated = bool(iso.get("contaminated"))
    prior_res = record.get("host_isolation_resolution")
    same_run_prior = (
        prior_res if isinstance(prior_res, dict) and str(prior_res.get("run_id") or "") == str(record.get("run_id") or "")
        else {}
    )

    if disposition == "clear_pending":
        if contaminated:
            print(json.dumps({"ok": False, "case": case_id,
                              "error": "该 Case 已确认隔离污染，禁止用 clear_pending 清除；须用 acknowledge_contaminated 保全且不进入评分"},
                             ensure_ascii=False, indent=2))
            return 1
        if pending_count <= 0:
            print(json.dumps({"ok": False, "case": case_id, "error": "当前没有待核实的 pending_host_check 事件"},
                             ensure_ascii=False, indent=2))
            return 1
        sig = _pending_host_check_signature(record)
        resolution = {
            "disposition": "cleared",
            "run_id": record.get("run_id"),
            "pending_signature": sig,
            "pending_count": pending_count,
            "reason": reason.strip(),
            "at": now(),
        }
        record["host_isolation_resolution"] = resolution
    elif disposition == "confirm_contaminated":
        segs = list(iso.get("contaminated_segments") or [])
        seg = current_segment(record)
        if "whole" not in segs and seg not in segs:
            segs.append(seg)
        eff_cause = clean_cause or str(same_run_prior.get("cause") or "") or "unknown"
        eff_vector = clean_vector or str(same_run_prior.get("leak_vector") or "")
        record["contamination_acknowledged"] = False
        resolution = {
            "disposition": "confirmed_contaminated",
            "formal_scoring_allowed": False,
            "run_id": record.get("run_id"),
            "contaminated_segments": list(segs),
            "pending_count": pending_count,
            "cause": eff_cause,
            "cause_status": "attributed" if eff_cause in ("test_apparatus", "environment") else "pending_attribution",
            "leak_vector": eff_vector,
            "reason": reason.strip(),
            "at": now(),
        }
        record["host_isolation_resolution"] = resolution
        iso = _effective_isolation(record)
        record["isolation"] = iso
    else:  # acknowledge_contaminated
        if not contaminated:
            print(json.dumps({"ok": False, "case": case_id,
                              "error": "该 Case 未确认隔离污染，无需 acknowledge_contaminated"},
                             ensure_ascii=False, indent=2))
            return 1
        segs = list(iso.get("contaminated_segments") or []) or [current_segment(record)]
        eff_cause = clean_cause or str(same_run_prior.get("cause") or "") or "unknown"
        eff_vector = clean_vector or str(same_run_prior.get("leak_vector") or "")
        record["contamination_acknowledged"] = True
        resolution = {
            "disposition": "preserved_contaminated",
            "formal_scoring_allowed": False,
            "run_id": record.get("run_id"),
            "contaminated_segments": list(segs),
            "pending_count": pending_count,
            "cause": eff_cause,
            "cause_status": "attributed" if eff_cause in ("test_apparatus", "environment") else "pending_attribution",
            "leak_vector": eff_vector,
            "reason": reason.strip(),
            "at": now(),
        }
        record["host_isolation_resolution"] = resolution
        iso = _effective_isolation(record)
        record["isolation"] = iso

    ev_extra = (
        {"cause": resolution.get("cause"), "leak_vector": resolution.get("leak_vector")}
        if disposition in ("confirm_contaminated", "acknowledge_contaminated") else {}
    )
    append_event(suite, "case_isolation_resolved", case=case_id, disposition=disposition, reason=reason.strip(), **ev_extra)
    save_suite(path / "suite.json", suite)
    print(json.dumps({
        "ok": True, "case": case_id, "disposition": disposition,
        "action_after": derive_case_action(record),
        "contaminated": bool(iso.get("contaminated")),
        "resolution": resolution,
    }, ensure_ascii=False, indent=2))
    return 0


def command_resume_update(suite_id: str, case_id: str, text: str,
                          deliver: list[str] | None = None, review_feedback_file: str = "",
                          *, authorize_update: bool = False) -> int:
    """第一段评完、回流完且获显式 `--authorize-update` 授权后，把第二段的业务请求投进去
    （同会话唤醒或基于已固定原 `session_id` 与同身份工作区的 session resume 接续）。
    """
    if not authorize_update:
        print(json.dumps({
            "ok": False, "case": case_id,
            "error": "未提供显式 --authorize-update 授权，拒绝执行 resume-update 且零写入 update 输入",
        }, ensure_ascii=False, indent=2))
        return 1
    path, suite = load_suite(suite_id)
    if case_id not in suite["case_states"]:
        raise SystemExit(f"[multi] Case 不在 suite 中: {case_id}")
    record = refresh_record(suite["case_states"][case_id])
    iso_block = _isolation_action_block(record)
    if iso_block:
        print(json.dumps({"ok": False, "case": case_id, "action": derive_case_action(record), "error": iso_block},
                         ensure_ascii=False, indent=2))
        return 1
    if not ((record.get("promotions") or {}).get("initial") or {}).get("status") \
            in ("promoted", "already_promoted"):
        raise SystemExit(f"[multi] {case_id} 的第一段还没回流，先 promote-checkpoint —— "
                         "回流之前续跑的话，第一段的产物就只剩快照里那一份了")
    initial_cp = (record.get("checkpoints") or {}).get("initial") or {}
    source_run_id = str(
        initial_cp.get("run_id") or record.get("initial_run_id") or record.get("run_id") or ""
    ).strip()
    ok_pre, missing_pre, pre_info = _record_update_preconditions(record)
    if not ok_pre:
        out_err = {
            "ok": False, "case": case_id, "action": derive_case_action(record),
            "error": f"不满足系统类 update_inputs 前置条件（须先存在已送审/归档回执，不得仅凭 story:local 投递）：{'；'.join(missing_pre)}",
            "missing_submitted": missing_pre, "update_precondition": pre_info,
        }
        print(json.dumps(out_err, ensure_ascii=False, indent=2))
        return 1
    args = ["--text", text, "--authorize-update"]
    for name in deliver or []:
        args += ["--deliver", name]
    if review_feedback_file:
        feedback = Path(review_feedback_file).resolve()
        if not feedback.is_file():
            raise SystemExit(f"[multi] --review-feedback-file 读不到: {feedback}")
        args += ["--review-feedback-file", str(feedback)]
    if source_run_id:
        args += ["--source-run-id", source_run_id]
    returncode, payload, stdout, stderr = invoke_case(case_id, "resume-update", *args, suite=suite)
    if returncode == 0:
        mode = str((payload or {}).get("mode") or "same_session")
        new_run_id = (payload or {}).get("run_id")
        record["authorize_update"] = True
        if mode == "session_resume" and new_run_id:
            if not record.get("initial_run_id"):
                record["initial_run_id"] = source_run_id or record.get("run_id")
            if isinstance(initial_cp, dict) and not initial_cp.get("run_id"):
                initial_cp["run_id"] = record["initial_run_id"]
            record["run_id"] = new_run_id
            run_dir_val = (payload or {}).get("run_dir")
            if run_dir_val:
                record["out_dir"] = str(Path(str(run_dir_val)).resolve())
            elif path.is_dir():
                record["out_dir"] = str((path / "cases" / case_id / str(new_run_id)).resolve())
            if (payload or {}).get("session_id"):
                record["cli_session_id"] = (payload or {}).get("session_id")
            if (payload or {}).get("worker_pid"):
                record["worker_pid"] = (payload or {}).get("worker_pid")
            record["status"] = str((payload or {}).get("status") or "starting")
            record["checkpoint_stage"] = "update"
            record["cursor"] = 0
            record["model_cursor"] = 0
            record["last_awaiting"] = None
            record["last_adaptive_request"] = None
            record["closure"] = {}
        record["resumed_update"] = {
            "mode": mode,
            "run_id": new_run_id or record.get("run_id"),
            "session_id": (payload or {}).get("session_id") or record.get("cli_session_id"),
            "source_run_id": (payload or {}).get("source_run_id") or record.get("initial_run_id") or record.get("run_id"),
            "text": text[:400], "delivered": list(deliver or []), "at": now(),
        }
        suite["status"] = finalize_suite_status(suite, readonly=True)
    else:
        record["last_error"] = {"stdout": stdout[-2000:], "stderr": stderr[-2000:]}
    append_event(suite, "case_resumed_update", case=case_id, returncode=returncode)
    save_suite(path / "suite.json", suite)
    print(json.dumps(payload or {"ok": returncode == 0, "returncode": returncode,
                                 "stdout": stdout[-2000:], "stderr": stderr[-2000:]},
                     ensure_ascii=False, indent=2))
    return returncode


def command_observer_brief(suite_id: str, *, observer_session: str = "",
                           handoff_out: str = "") -> int:
    """只读拼装并输出独立观察者首屏；绝不自签 observer-handoff.json 或提升 observer_identity_status=known。"""
    del handoff_out
    _path, suite = load_suite(suite_id)
    clean_sid = str(observer_session or "").strip()
    if clean_sid and clean_sid in _collect_non_observer_session_ids(suite):
        raise SystemExit(f"[multi] observer_session ({clean_sid}) 不得与宿主或被测 CLI 会话相同")
    rendered = _render_observer_brief(suite)
    print(rendered, end="", flush=True)
    return 0


def command_conclude(suite_id: str, case_id: str, reason: str, *,
                     run_id: str = "", early_end_ref: str = "", stop_kind: str = "") -> int:
    """宿主判定「这个 Case 本轮到此为止」——**逐 Case，且不杀进程**。

    正常收工要求产品无剩余业务待办（`product_work_remaining` 为假）、状态可知、本地阅读完整（`complete` / `not_applicable`）且无待续更授权，不以单一观测停点闭环替代实际业务完结；
    `--stop-kind` 固定四类（`observation_stop` / `user_early_stop` / `external_blocker` / `abort_update`），均须显式带严格 JSON `--early-end-ref`（`observation_stop` 须先同窗固定检查点并携带 `checkpoint_point` / `checkpoint_digest` / `review_manifest_sha256`），
    只写入入队请求（conclude_requested），worker 消费后由 refresh_record 填入真实 `host_concluded`。"""
    path, suite = load_suite(suite_id)
    if case_id not in suite["case_states"]:
        raise SystemExit(f"[multi] Case 不在 suite 中: {case_id}")
    record = refresh_record(suite["case_states"][case_id])
    if run_id and str(record.get("run_id") or "") != str(run_id):
        print(json.dumps({"ok": False, "case": case_id, "error": "conclude 的 --run-id 与当前运行不匹配",
                          "expected_run_id": run_id, "current_run_id": record.get("run_id")},
                         ensure_ascii=False, indent=2))
        return 1
    args: list[str] = []
    if reason:
        args += ["--reason", reason]
    if run_id:
        args += ["--run-id", run_id]
    if early_end_ref:
        args += ["--early-end-ref", early_end_ref]
    if stop_kind:
        args += ["--stop-kind", stop_kind]
    returncode, payload, stdout, stderr = invoke_case(
        case_id, "conclude", *args, suite=suite)
    clean_sk = stop_kind.strip()
    is_obs_stop = bool((payload or {}).get("observation_stop")) or clean_sk == "observation_stop" or (not clean_sk and reason.strip() == "observation_stop")
    eff_stop_kind = (payload or {}).get("stop_kind") or clean_sk or ("observation_stop" if is_obs_stop else None)
    if returncode != 0:
        record["last_error"] = {"stdout": stdout[-2000:], "stderr": stderr[-2000:]}
        record["last_conclude_rejected"] = {
            "reason": reason,
            "stop_kind": eff_stop_kind,
            "error": (payload or {}).get("error") or stderr[-400:] or f"rc={returncode}",
            "run_id": record.get("run_id"),
            "segment": current_segment(record),
            "at": now(),
        }
    else:
        record["conclude_requested"] = {
            "reason": reason,
            "stop_kind": eff_stop_kind,
            "observation_stop": is_obs_stop,
            "run_id": record.get("run_id"),
            "segment": current_segment(record),
            "early_end_ref": (payload or {}).get("early_end_ref"),
            "checkpoint_point": (payload or {}).get("checkpoint_point"),
            "checkpoint_digest": (payload or {}).get("checkpoint_digest"),
            "review_manifest_sha256": (payload or {}).get("review_manifest_sha256"),
            "target_closed_at_request": bool((record.get("closure") or {}).get("target_closed")),
            "product_status": (record.get("closure") or {}).get("product_status"),
            "product_work_remaining": (payload or {}).get("product_work_remaining") or (record.get("closure") or {}).get("product_work_remaining"),
            "target_missing_at_request": list((record.get("closure") or {}).get("target_missing") or []),
            "at": now(),
        }
    append_event(suite, "case_concluded", case=case_id,
                 returncode=returncode, reason=reason, stop_kind=eff_stop_kind,
                 observation_stop=is_obs_stop, early_end=bool(early_end_ref))
    append_case_observation(suite, case_id, {
        "kind": "host_conclude", "status": "requested" if returncode == 0 else "rejected",
        "reason": reason, "stop_kind": eff_stop_kind, "observation_stop": is_obs_stop,
        "returncode": returncode,
        "run_id": record.get("run_id"), "segment": current_segment(record),
        "early_end_ref": (payload or {}).get("early_end_ref"),
        "checkpoint_point": (payload or {}).get("checkpoint_point"),
        "checkpoint_digest": (payload or {}).get("checkpoint_digest"),
        "review_manifest_sha256": (payload or {}).get("review_manifest_sha256"),
        "product_work_remaining": (payload or {}).get("product_work_remaining") or (record.get("closure") or {}).get("product_work_remaining"),
        "closure": record.get("closure"),
    })
    save_suite(path / "suite.json", suite)
    print(json.dumps(payload or {"ok": returncode == 0, "returncode": returncode,
                                 "stdout": stdout[-2000:], "stderr": stderr[-2000:]},
                     ensure_ascii=False, indent=2))
    return returncode


def command_stop(suite_id: str, force: bool, *, case_id: str = "",
                 run_id: str = "", early_end_ref: str = "", stop_kind: str = "") -> int:
    """强停入口：传 `--case` 时仅停获准的该案该 run（须匹配 `--run-id` 与通过作用域核验的外部 `--early-end-ref`，
    不动他案 worker/session/游标）；不传 `--case` 时保持用户授权的整套停止行为。"""
    import run_case as rc  # noqa: PLC0415
    path, suite = load_suite(suite_id)
    if case_id:
        if case_id not in suite["case_states"]:
            raise SystemExit(f"[multi] Case 不在 suite 中: {case_id}")
        if not run_id or not early_end_ref:
            print(json.dumps({"ok": False, "case": case_id,
                              "error": "逐案强停必须同时提供 --run-id 与 --early-end-ref 授权原件，防止误杀他案或旧 run"},
                             ensure_ascii=False, indent=2))
            return 1
        record = refresh_record(suite["case_states"][case_id])
        if str(record.get("run_id") or "") != str(run_id):
            print(json.dumps({"ok": False, "case": case_id,
                              "error": "逐案强停的 --run-id 与当前运行不匹配，未杀任何进程",
                              "expected_run_id": run_id, "current_run_id": record.get("run_id")},
                             ensure_ascii=False, indent=2))
            return 1
        ref_meta, ref_err = rc._validate_early_end_ref(
            early_end_ref,
            expected_stop_kind=stop_kind or None,
            expected_case=case_id,
            expected_segment=current_segment(record),
            expected_suite=suite_id,
            expected_run_id=run_id,
            workspace=record.get("workspace"),
        )
        if ref_err or ref_meta is None:
            print(json.dumps({"ok": False, "case": case_id,
                              "error": ref_err or f"逐案强停的 --early-end-ref 无效：{early_end_ref}"},
                             ensure_ascii=False, indent=2))
            return 1
        if ref_meta.get("stop_kind") == "observation_stop":
            print(json.dumps({"ok": False, "case": case_id,
                              "error": "observation_stop 原件须经 conclude 核窗收工，不得用于逐案强停 stop"},
                             ensure_ascii=False, indent=2))
            return 1
        ref_path = Path(str(ref_meta["path"]))
        args = ["--run-id", run_id, "--early-end-ref", str(ref_path), *(["--force"] if force else [])]
        returncode, payload, stdout, stderr = invoke_case(case_id, "stop", *args, suite=suite)
        append_event(suite, "case_stop", case=case_id, run_id=run_id, returncode=returncode,
                     scope="single_case", early_end_ref=str(ref_path), stop_kind=ref_meta.get("stop_kind"))
        refresh_record(record)
        record["host_stopped"] = {"run_id": run_id, "early_end_ref": str(ref_path),
                                  "stop_kind": ref_meta.get("stop_kind"), "at": now(),
                                  "returncode": returncode, "status": record.get("status")}
        suite["status"] = finalize_suite_status(suite, readonly=True)
        save_suite(path / "suite.json", suite)
        ok = returncode == 0 and record.get("status") in TERMINAL_STATUS
        print(json.dumps({"ok": ok, "scope": "single_case", "case": case_id, "run_id": run_id,
                          "status": record.get("status"), "suite_status": suite["status"],
                          "payload": payload, "early_end_ref": str(ref_path)},
                         ensure_ascii=False, indent=2))
        return 0 if ok else 2

    errors: list[dict[str, Any]] = []
    for record in suite["case_states"].values():
        refresh_record(record)
        if record.get("status") not in ACTIVE_STATUS:
            continue
        args = ("--force",) if force else ()
        returncode, payload, stdout, stderr = invoke_case(
            str(record["case"]), "stop", *args, suite=suite)
        append_event(suite, "case_stop", case=record["case"], returncode=returncode, scope="suite")
        refresh_record(record)
        if returncode != 0 or record.get("status") not in TERMINAL_STATUS:
            errors.append({"case": record["case"], "returncode": returncode,
                           "status": record.get("status"), "payload": payload,
                           "stdout": stdout[-2000:], "stderr": stderr[-2000:]})
    suite["status"] = "failed" if errors else "stopped"
    if errors:
        suite["stop_errors"] = errors
    save_suite(path / "suite.json", suite)
    print_summary(suite)
    return 2 if errors else 0


def _copy_file_with_backup(source: Path, destination: Path,
                           backup_root: Path, relative: str,
                           manifest: list[dict[str, Any]]) -> None:
    if destination.exists():
        backup = backup_root / relative
        backup.parent.mkdir(parents=True, exist_ok=True)
        if destination.is_file():
            shutil.copy2(destination, backup)
        elif destination.is_dir():
            shutil.copytree(destination, backup)
        else:
            raise SystemExit(f"[multi] 回灌目标不是普通文件或目录: {destination}")
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, destination)
    manifest.append({
        "source": str(source),
        "destination": str(destination),
        "relative": relative,
        "sha256": hashlib.sha256(destination.read_bytes()).hexdigest(),
        "size": destination.stat().st_size,
    })


def _long(path: Path) -> Path:
    """Windows 上给绝对路径加 `\\\\?\\` 前缀，越过 260 字符的老上限（口径同 run_case）。

    回流复制的是整个需求目录，其中更新轮次的 `before/` 镜像套着带 64 位哈希的报告；
    不加前缀的话 copytree 报「系统找不到指定的路径」——文件明明在，是路径太长。
    """
    if os.name != "nt":
        return path
    text = str(path.resolve())
    return path if text.startswith("\\\\?\\") else Path("\\\\?\\" + text)


def _tree_digest(root: Path) -> str | None:
    if not root.is_dir():
        return None
    files: dict[str, str] = {}
    base = _long(root)       # 逐文件读同样会撞 260 字符上限，与复制同一口径
    for path in sorted(base.rglob("*")):
        if path.is_file() and not path.is_symlink():
            files[path.relative_to(base).as_posix()] = hashlib.sha256(
                path.read_bytes()).hexdigest()
    return hashlib.sha256(json.dumps(files, sort_keys=True).encode("utf-8")).hexdigest()


def snapshot_usage(suite: dict[str, Any], record: dict[str, Any], point: str) -> dict[str, Any]:
    """把这次运行工作区的全局 `doc/usage.json` 原样留一份证据：`cases/<case>/<run-id>/usage/<point>/usage.json`。

    usage 是工程级的一份记录，不随需求目录回流；下一轮起跑清理工作区后就核不到了，所以按运行留快照。
    一次读全字节，摘要与复制用同一份；缺失如实记 missing，不造空记录。已固定的快照不覆盖：
    内容相同即幂等，不同就报冲突、原快照不动。
    """
    state = run_pointer_state(str(record["case"]), record.get("run_id")) or {}
    run_dir = Path(str(state.get("run_dir") or Path(str(suite["bundle_root"])) / "cases"
                       / str(record["case"]) / str(record.get("run_id") or "no-run")))
    source = Path(str(record.get("workspace") or "")) / "doc" / "usage.json"
    target = run_dir / "usage" / point / "usage.json"
    meta: dict[str, Any] = {"source": str(source), "path": str(target), "at": now()}
    try:
        data = source.read_bytes()
    except FileNotFoundError:
        return {**meta, "status": "missing"}
    except OSError as exc:
        return {**meta, "status": "unreadable", "error": str(exc)}
    digest = hashlib.sha256(data).hexdigest()
    if target.is_file():
        have = hashlib.sha256(target.read_bytes()).hexdigest()
        if have == digest:
            return {**meta, "sha256": digest, "status": "already_captured"}
        return {**meta, "sha256": digest, "status": "conflict", "existing_sha256": have}
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(data)
    return {**meta, "sha256": digest, "status": "captured"}


def promoted_feature_name(feature: str, segment: str) -> str:
    """回流目录名：第一段沿原编号，第二段另名 `<编号>-update`。两段分开看才比得出更新改了什么。"""
    return f"{feature}-update" if segment == "update" else feature


def finalize_segment(record: dict[str, Any]) -> tuple[str, bool]:
    """finalize 回流的是哪一段、这一段走没走到它的终点。

    按实际发生的事判：续跑过第二段才是 update，否则是第一段；双检查点单以那一段的检查点是否固定为准，
    其余以 Case 是否自然到达目标为准。不按计划里的 `after_initial` 推断——只跑了第一段的单不能被标成 update。
    """
    segment = "update" if record.get("resumed_update") else "initial"
    if record.get("after_initial") == "update":
        reached = bool((record.get("checkpoints") or {}).get(segment))
    else:
        reached = record.get("status") == "finished"
    return segment, not reached


DSH_SESSION_READER = HERE / "dsh_session.mjs"


def _dsh_session(path: Path) -> dict[str, Any]:
    try:
        proc = subprocess.run(["node", str(DSH_SESSION_READER), str(path)], capture_output=True, text=True,
                              encoding="utf-8", errors="replace", check=False)
    except OSError as exc:
        return {"error": f"读取器起不来（{exc}）"}
    try:
        return json.loads(proc.stdout)
    except ValueError:
        return {"error": (proc.stderr or proc.stdout or "读取器没有输出")[-400:]}


def _copy_session(source: Path, destination: Path) -> dict[str, Any]:
    # 子会话落在 <run>/native-sessions/<父>/children/<子>/ 下，整条路径常过 260 字符：复制与读回都走长路径前缀
    target = _long(destination)
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(_long(source), target)
    return {"source": str(source), "copy": str(destination),
            "sha256": hashlib.sha256(target.read_bytes()).hexdigest(), "size": target.stat().st_size}


def _refresh_live_native_sessions(run_dir: Path, record: dict[str, Any]) -> dict[str, Any]:
    """实时 poll/refresh 时将活动 run 对应的 DSH 父子原生会话同步到 `<run>/native-sessions/`，
    让实时只读隔离扫描与检查点/终态读取同一份子会话证据。"""
    workspace = str(record.get("workspace") or "").strip()
    if not workspace:
        return {"status": "no_workspace"}
    ids = sorted({str(rj["session_id"]) for rj in (read_json(p) for p in run_dir.glob("cli-runtime/*/run.json"))
                  if isinstance(rj, dict) and rj.get("cli") == "dsh" and rj.get("session_id")})
    if not ids:
        return {"status": "no_dsh_session"}
    return _capture_native_sessions_into(run_dir, Path(workspace), run_dir / "native-sessions")


def _capture_native_sessions_into(run_dir: Path, workspace_path: Path, target_root: Path) -> dict[str, Any]:
    workspace = str(workspace_path.resolve()).lower()
    home = Path(os.environ.get("DSH_HOME") or Path.home() / ".dsh") / "sessions"
    ids = sorted({str(rj["session_id"]) for rj in (read_json(p) for p in run_dir.glob("cli-runtime/*/run.json"))
                  if isinstance(rj, dict) and rj.get("cli") == "dsh" and rj.get("session_id")})
    out: dict[str, Any] = {"status": "captured" if ids else "no_dsh_session", "sessions": [], "not_captured": []}

    def missed(session_id: str, reason: str) -> None:
        out["not_captured"].append({"session_id": session_id, "reason": reason})

    def take(session_id: str, folder: Path) -> tuple[dict[str, Any], dict[str, Any]] | None:
        """找到唯一候选、复制原字节并解析副本；清单内以相对目标根路径记录 copy，避免临时目录路径差异造成假漂移。"""
        found = sorted(home.glob(f"*/{session_id}/session.v4.jsonl.zstd")) if home.is_dir() else []
        if len(found) != 1:
            missed(session_id, f"候选 {len(found)} 个")
            return None
        dest_file = folder / found[0].name
        try:
            entry = _copy_session(found[0], dest_file)
        except OSError as exc:
            missed(session_id, f"复制失败（{exc}）")
            return None
        info = _dsh_session(dest_file)
        try:
            entry["copy_rel"] = dest_file.resolve().relative_to(target_root.resolve()).as_posix()
        except ValueError:
            entry["copy_rel"] = dest_file.name
        entry["problems"] = [f"解不开（{info['error']}）"] if info.get("error") else []
        entry["error"] = info.get("error")
        return entry, info

    for sid in ids:
        dest = target_root / sid
        taken = take(sid, dest)
        if taken is None:
            continue
        entry, info = taken
        header = info.get("header") or {}
        entry.update(session_id=sid, lines=info.get("lines"), children=[],
                     header_matches=header.get("id") == sid and str(header.get("cwd", "")).lower() == workspace)
        out["sessions"].append(entry)
        if not entry["header_matches"]:
            entry["problems"].append("头部 id 或 cwd 不是本 run 的会话，它登记的子会话不采")
            continue
        for child in info.get("children") or []:
            cid = str(child.get("childId") or "")
            if not cid:
                entry["problems"].append("subagent/catalog 有一条没有 childId")
                continue
            taken = take(cid, dest / "children" / cid)
            if taken is None:
                continue
            copied, child_info = taken
            child_header = child_info.get("header") or {}
            copied.update(child_id=cid, label=child.get("label"),
                          parent_matches=child_header.get("parentSession") == sid)
            if child_header.get("id") != cid:
                copied["problems"].append("头部 id 与 catalog 的 childId 不符")
            if not copied["parent_matches"]:
                copied["problems"].append("parentSession 不是本会话")
            entry["children"].append(copied)
    if out["not_captured"] or any(s["problems"] or any(c["problems"] for c in s["children"])
                                  for s in out["sessions"]):
        out["status"] = "incomplete"
    if ids:
        err_marker = (run_dir / "native-capture-error.json") if target_root == (run_dir / "native-sessions") else (target_root / "native-capture-error.json")
        try:
            long_target = _long(target_root)
            long_target.mkdir(parents=True, exist_ok=True)
            write_json(_long(target_root / "manifest.json"), out)
            _long(err_marker).unlink(missing_ok=True)
        except OSError as exc:
            out.update(status="incomplete", manifest_error=str(exc))
            try:
                write_json(err_marker, {
                    "status": "incomplete",
                    "manifest_error": str(exc),
                    "target_root": str(target_root),
                    "session_ids": ids,
                    "at": now(),
                })
            except OSError:
                pass
    return out


def capture_native_sessions(suite: dict[str, Any], record: dict[str, Any], *,
                            dest_root: Path | None = None) -> dict[str, Any]:
    """把这次 run 的 dsh 原生会话原件留到 `<run>/native-sessions/<session-id>/`（或检查点评审包的 `native-sessions/`），供维护复核核对原样性与子级工具。"""
    state = run_pointer_state(str(record["case"]), record.get("run_id")) or {}
    run_dir = Path(str(state.get("run_dir") or Path(str(suite["bundle_root"])) / "cases"
                       / str(record["case"]) / str(record.get("run_id") or "no-run")))
    target_root = dest_root or (run_dir / "native-sessions")
    return _capture_native_sessions_into(run_dir, Path(str(record.get("workspace") or "")), target_root)


#: 允许在具备明确授权原件时回灌源码到 demo 的终点集合（Story/Blueprint/Spec/Plan 均无源码写回权）
SOURCE_PROMOTABLE_END_PHASES = frozenset({"coding", "review", "ut", "testing"})


def _load_source_promotion_auth(refs: list[str] | None, suite_id: str, case_id: str,
                                run_id: str | None) -> tuple[dict[str, Any] | None, str]:
    """解析并核验 `--source-promotion-ref` 原件：必须绑定同一 suite_id、case 与 run_id，返回授权对象或拒绝理由。"""
    if not refs:
        return None, "未提供本案本 run 的 --source-promotion-ref 源码回灌授权原件"
    matched_err: list[str] = []
    for raw in refs:
        target_case, sep, ref_str = raw.partition("=") if "=" in raw and not Path(raw).is_file() else ("", "", raw)
        if sep and target_case.strip() != case_id:
            continue
        ref_path = Path(ref_str.strip()).expanduser()
        ref_path = ref_path.resolve() if ref_path.is_absolute() else (REPO_ROOT / ref_path).resolve()
        if not ref_path.is_file():
            matched_err.append(f"授权原件不存在：{ref_str}")
            continue
        try:
            doc = yaml.safe_load(ref_path.read_text(encoding="utf-8"))
        except (OSError, yaml.YAMLError) as exc:
            matched_err.append(f"授权原件解析失败：{exc}")
            continue
        if not isinstance(doc, dict):
            matched_err.append(f"授权原件顶层非对象：{ref_path}")
            continue
        if str(doc.get("case") or "") != case_id:
            continue
        if str(doc.get("suite_id") or "") != suite_id:
            matched_err.append(f"授权原件 suite_id={doc.get('suite_id')} 与当前 {suite_id} 不符")
            continue
        if not run_id or str(doc.get("run_id") or "") != str(run_id):
            matched_err.append(f"授权原件 run_id={doc.get('run_id')} 与当前 {run_id} 不符")
            continue
        allowed_paths = doc.get("allowed_paths")
        if allowed_paths is not None and (not isinstance(allowed_paths, list) or not all(isinstance(p, str) for p in allowed_paths)):
            matched_err.append("授权原件 allowed_paths 必须是字符串列表")
            continue
        return {
            "path": str(ref_path),
            "sha256": hashlib.sha256(ref_path.read_bytes()).hexdigest(),
            "allowed_paths": [p.replace("\\", "/") for p in allowed_paths] if allowed_paths is not None else None,
        }, ""
    return None, ("；".join(matched_err) if matched_err else f"未找到匹配本案 {case_id} / run={run_id} 的 --source-promotion-ref 授权原件")


def _end_at_allows_source_promotion(record: dict[str, Any]) -> tuple[bool, str]:
    raw_end = record.get("effective_end_at") or record.get("end_at")
    try:
        parsed = end_target.parse_end_at(raw_end, where="effective_end_at") if raw_end else None
    except Exception:  # noqa: BLE001
        parsed = None
    if parsed and parsed.get("kind") == "delivery":
        return True, ""
    return False, f"本案回灌观察终点为 {raw_end or '未知'}，未达到允许源码回灌的 delivery 工程闭环终点"


def promote_case_workspace(suite: dict[str, Any], record: dict[str, Any],
                           *, source_promotion_refs: list[str] | None = None) -> dict[str, Any]:
    """Archive and promote every terminal Case with a retained workspace.

    文档回流（doc/features）与 demo 源码回灌分开授权：非 coding+ 终点、未达终点、强停/诊断收尾、
    隔离受污染、或缺少匹配本 run 的 `--source-promotion-ref` 时，源码只留 `source-diff/` 差异，
    绝不修改 `DEMO_ROOT` 源码，且不阻断文档回流或另一案。"""
    workspace = Path(str(record.get("workspace") or "")).resolve()
    if not workspace.is_dir():
        return {"status": "workspace_missing", "case": record["case"]}
    baseline_path = Path(str(record.get("workspace_baseline") or ""))
    baseline = read_json(baseline_path, {}) if baseline_path else {}
    current = snapshot_workspace_sources(workspace)
    before_files = baseline.get("files", {}) if isinstance(baseline, dict) else {}
    after_files = current.get("files", {})
    changed = sorted(path for path, value in after_files.items()
                     if before_files.get(path) != value)
    deleted = sorted(path for path in before_files if path not in after_files)
    case_root = Path(str(suite["bundle_root"])) / "cases" / str(record["case"])
    diff_root = case_root / "source-diff"
    if diff_root.exists():
        shutil.rmtree(diff_root)
    copied_evidence: list[str] = []
    for relative in changed:
        source = workspace / relative
        if not source.is_file():
            continue
        destination = diff_root / "files" / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, destination)
        copied_evidence.append(relative)
    evidence = {
        "schema_version": 1,
        "case": record["case"],
        "ar": record["feature"],
        "baseline_digest": baseline.get("digest"),
        "current_digest": current.get("digest"),
        "changed_paths": changed,
        "deleted_paths": deleted,
        "copied_evidence": copied_evidence,
        "captured_at": now(),
    }
    reports = workspace / "doc" / "reports" / "story" / str(record["feature"])
    kept_reports = case_root / "story-reports"
    if kept_reports.exists():
        shutil.rmtree(_long(kept_reports))
    if reports.is_dir():
        shutil.copytree(_long(reports), _long(kept_reports))
        evidence["story_reports"] = str(kept_reports)
    write_json(diff_root / "manifest.json", evidence)
    record["source_diff"] = evidence

    accepted = record.get("status") in TERMINAL_STATUS \
        or record.get("status") == "coordinator_start_failed"
    if not accepted:
        result = {"status": "evidence_only", "accepted": False, **evidence}
        write_json(case_root / "promotion-manifest.json", result)
        return result

    promotion_backup = Path(str(suite["bundle_root"])) / "backup" / "promotion" \
        / str(record["case"])
    promoted: list[dict[str, Any]] = []
    conflicts: list[dict[str, Any]] = []
    already_promoted: list[dict[str, Any]] = []

    run_dir = Path(str((run_pointer_state(str(record["case"]), record.get("run_id")) or {}).get("run_dir") or ""))
    fixed = run_dir / "artifact" if str(run_dir) not in ("", ".") else None
    terminal: dict[str, Any] = {"status": "incomplete", "reason": "本 run 没有固定的终态 artifact"}
    if fixed is not None and fixed.is_dir():
        manifest = fixed.with_name("artifact.dependencies") / "manifest.json"
        terminal = ({"status": json.loads(manifest.read_text(encoding="utf-8")).get("status"),
                     "dependencies": str(manifest.parent),
                     "manifest_sha256": hashlib.sha256(manifest.read_bytes()).hexdigest()}
                    if manifest.is_file() else {"status": "incomplete", "reason": "终态 artifact 没有依赖清单"})
    feature_source = fixed if fixed is not None and fixed.is_dir() else workspace / "doc" / "features" / str(record["feature"])
    segment, partial = finalize_segment(record)
    feature_destination = FEATURES_ROOT / promoted_feature_name(str(record["feature"]), segment)

    # 源码与文档回流共用同一隔离判定：证实维护仓污染或存在未核待核的区段统一退出正式回流；已绑定运行缺事件或扫描异常均 fail-closed 阻断
    iso = record.get("isolation") or {}
    isolation_scan_error: str | None = None
    run_bound = bool(str(record.get("run_id") or "").strip()) or (str(run_dir) not in ("", ".") and run_dir.is_dir())
    if run_bound:
        ev_path = run_dir / "events.jsonl"
        if not run_dir.is_dir() or not ev_path.is_file():
            isolation_scan_error = f"已绑定运行缺失隔离审计原件 {ev_path}"
        else:
            try:
                import measure_run  # noqa: PLC0415
                iso = measure_run.scan_events_isolation(ev_path, run_dir)
            except Exception as exc:  # noqa: BLE001
                isolation_scan_error = f"隔离扫描失败（{type(exc).__name__}: {exc}）"
    import run_case as rc  # noqa: PLC0415
    cur_rid = str(record.get("run_id") or "")
    iso = _effective_isolation(record, base_iso=iso, run_id=cur_rid, segment=segment)
    seg_contaminated = rc.isolation_applies_to_segment(iso, segment=segment)
    raw_pending = list(iso.get("pending_host_check") or [])
    pending_unresolved = False
    if isolation_scan_error and not seg_contaminated:
        pending_unresolved = True
    elif raw_pending and not seg_contaminated:
        res = record.get("host_isolation_resolution")
        sig = rc._pending_isolation_signature(cur_rid, len(raw_pending), raw_pending)
        pending_unresolved = not (
            isinstance(res, dict)
            and res.get("disposition") == "cleared"
            and str(res.get("run_id") or "") == cur_rid
            and str(res.get("pending_signature") or "") == sig
        )
    res_meta = _host_confirmed_contaminated(record, run_id=cur_rid) or {}
    isolation_attribution = {
        "contaminated": bool(seg_contaminated),
        "contaminated_segments": list(iso.get("contaminated_segments") or []),
        "pending_unresolved": bool(pending_unresolved),
        "scan_error": isolation_scan_error,
        "external_non_repo_count": len(iso.get("external_non_repo") or []),
        "cause": res_meta.get("cause") or iso.get("cause") or ("unknown" if seg_contaminated else None),
        "cause_status": res_meta.get("cause_status") or iso.get("cause_status") or ("pending_attribution" if seg_contaminated else None),
        "leak_vector": res_meta.get("leak_vector") if res_meta else (iso.get("leak_vector") or ""),
        "disposition": res_meta.get("disposition"),
    }
    pending_reason_detail = (
        isolation_scan_error
        if isolation_scan_error
        else f"存在 {len(raw_pending)} 项未核实隔离访问（pending_host_check）"
    )

    feature_promotion: dict[str, Any] = {"status": "no_feature_dir", "reason": None}
    if seg_contaminated:
        feature_promotion = {
            "status": "blocked_contaminated",
            "reason": "当前段已确认维护仓污染（含宿主确污），禁止将污染段文档产物回流覆盖主仓参考",
            "source": str(feature_source),
            "destination": str(feature_destination),
        }
    elif pending_unresolved:
        feature_promotion = {
            "status": "blocked_pending_isolation",
            "reason": f"{pending_reason_detail}，禁止回流覆盖主仓参考",
            "source": str(feature_source),
            "destination": str(feature_destination),
        }
    elif feature_source.is_dir() and is_archive_name(feature_destination.name):
        conflicts.append({"kind": "feature", "source": str(feature_source),
                          "destination": str(feature_destination),
                          "reason": "reserved_archive_name"})
        feature_promotion = {"status": "conflict", "reason": "reserved_archive_name",
                             "source": str(feature_source), "destination": str(feature_destination)}
    elif feature_source.is_dir():
        source_digest = _tree_digest(feature_source)
        destination_digest = _tree_digest(feature_destination)
        feature_item = {"kind": "feature", "source": str(feature_source),
                        "destination": str(feature_destination),
                        "sha256": source_digest, "terminal": terminal}
        if destination_digest == source_digest:
            already_promoted.append(feature_item)
            feature_promotion = {"status": "already_promoted", "reason": None,
                                 "source": str(feature_source), "destination": str(feature_destination)}
        elif feature_destination.exists():
            conflicts.append({**feature_item, "reason": "feature_destination_conflict",
                              "destination_sha256": destination_digest})
            feature_promotion = {"status": "conflict", "reason": "feature_destination_conflict",
                                 "source": str(feature_source), "destination": str(feature_destination)}
        else:
            shutil.copytree(_long(feature_source), _long(feature_destination))
            promoted.append(feature_item)
            feature_promotion = {"status": "promoted", "reason": None,
                                 "source": str(feature_source), "destination": str(feature_destination)}

    # 源码回灌门禁（2.0.8 R4/S10；与文档回流共用同一隔离判定）：有源改动时，逐项核终点授权、终点达成、隔离干净及本 run 授权原件
    source_promotion: dict[str, Any] = {"status": "no_source_changes", "reason": None, "skipped_paths": []}
    if changed:
        scope_ok, scope_why = _end_at_allows_source_promotion(record)
        closure = record.get("closure") or {}
        clean_terminal = record.get("status") == "finished" and bool(closure.get("target_closed"))
        auth_obj, auth_why = _load_source_promotion_auth(
            source_promotion_refs, str(suite.get("suite_id") or ""), str(record["case"]), record.get("run_id"))
        if not scope_ok:
            source_promotion = {"status": "blocked_out_of_scope", "reason": scope_why, "skipped_paths": list(changed)}
        elif seg_contaminated:
            source_promotion = {"status": "blocked_contaminated", "reason": "隔离边界已确认维护仓污染（含宿主确污），禁止回灌源码到 demo",
                                "skipped_paths": list(changed)}
        elif pending_unresolved:
            source_promotion = {"status": "blocked_pending_isolation", "reason": f"{pending_reason_detail}，禁止回灌源码到 demo",
                                "skipped_paths": list(changed)}
        elif not clean_terminal:
            source_promotion = {"status": "blocked_not_reached",
                                "reason": f"本案状态为 {record.get('status')}（target_closed={bool(closure.get('target_closed'))}），未干净达成终点，仅保留 source-diff",
                                "skipped_paths": list(changed)}
        elif auth_obj is None:
            source_promotion = {"status": "blocked_no_authorization", "reason": auth_why, "skipped_paths": list(changed)}
        else:
            allowed_set = set(auth_obj["allowed_paths"]) if auth_obj["allowed_paths"] is not None else None
            main_baseline_files = (suite.get("main_source_baseline") or {}).get("files", {})
            current_main_files = snapshot_workspace_sources(DEMO_ROOT).get("files", {})
            skipped_paths: list[str] = []
            for relative in changed:
                if allowed_set is not None and relative.replace("\\", "/") not in allowed_set:
                    skipped_paths.append(relative)
                    continue
                source = workspace / relative
                if not source.is_file():
                    continue
                destination = DEMO_ROOT / relative
                baseline_value = main_baseline_files.get(relative)
                destination_value = current_main_files.get(relative)
                source_value = after_files.get(relative)
                if destination_value == source_value:
                    already_promoted.append({"kind": "source", "relative": relative,
                                             "destination": str(destination),
                                             "sha256": source_value.get("sha256")})
                elif destination_value == baseline_value:
                    _copy_file_with_backup(source, destination, promotion_backup / "source", relative,
                                           promoted)
                    current_main_files[relative] = source_value
                else:
                    conflicts.append({"kind": "source", "relative": relative,
                                      "destination": str(destination),
                                      "reason": "source_destination_conflict",
                                      "baseline": baseline_value,
                                      "destination_state": destination_value,
                                      "case_state": source_value})
            source_promotion = {"status": "authorized", "auth_ref": auth_obj["path"], "auth_sha256": auth_obj["sha256"],
                                "skipped_paths": skipped_paths}

    if conflicts:
        status = "partial_promotion_conflict" if promoted or already_promoted \
            else "promotion_conflict"
    elif feature_promotion.get("status") in ("blocked_contaminated", "blocked_pending_isolation"):
        status = str(feature_promotion["status"])
    elif promoted:
        status = "promoted"
    else:
        status = "already_promoted"
    result = {"status": status,
              "accepted": (not conflicts) and (status not in ("blocked_contaminated", "blocked_pending_isolation")),
              "case_status": record.get("status"),
              "execution_status": record.get("execution_status"),
              "segment": segment, "partial": partial,
              "feature_promotion": feature_promotion,
              "source_promotion": source_promotion,
              "isolation_attribution": isolation_attribution,
              "usage": snapshot_usage(suite, record, "final"),
              "native_sessions": capture_native_sessions(suite, record),
              **evidence,
              "promoted": promoted, "already_promoted": already_promoted,
              "conflicts": conflicts, "promoted_at": now()}
    write_json(case_root / "promotion-manifest.json", result)
    record["promotion_status"] = status
    return result


def capture_requirement_system(suite: dict[str, Any],
                               record: dict[str, Any]) -> dict[str, Any]:
    """把跑完之后的需求系统整份留下来——归档正文、附件、历史版本都是行为证据。

    「它到底有没有把 Story 传上系统」这件事，只有系统侧的状态答得了。
    工作区里那份 story.md 从头到尾都在，看它证明不了任何归档行为。
    """
    workspace = Path(str(record.get("workspace") or "")).resolve()
    workspace_root = Path(str(suite.get("workspace_root") or workspace.parent))
    source = requirement_system_path(workspace_root, str(record["case"]))
    result: dict[str, Any] = {"case": record["case"], "source": str(source)}
    if not source.is_dir():
        result["status"] = "no_requirement_system"
        return result
    destination = Path(str(suite["bundle_root"])) / "cases" / str(record["case"]) / "system-after"
    if destination.exists():
        shutil.rmtree(destination)
    shutil.copytree(source, destination)
    files = sorted(path.relative_to(destination).as_posix()
                   for path in destination.rglob("*") if path.is_file())
    result.update(status="captured", destination=str(destination), files=files)
    record["system_after"] = result
    return result


def write_case_observation_record(suite: dict[str, Any],
                                  record: dict[str, Any]) -> None:
    case_root = Path(str(suite["bundle_root"])) / "cases" / str(record["case"])
    report = case_root / "observation-record.md"
    promotion = read_json(case_root / "promotion-manifest.json", {})
    history = list(record.get("start_history") or [])
    lines = [
        f"# {record['case']} 测试观测记录", "",
        f"- Feature：`{record['feature']}`",
        f"- 终点：`{record.get('effective_end_at') or record.get('end_at')}`",
        f"- 最终状态：`{record.get('status')}`",
        f"- Run ID：`{record.get('run_id') or '未创建'}`",
        f"- 最终 CLI 配置：`{record.get('cli_config_id') or '未选择'}`",
        f"- Case attempts：{len(record.get('attempts') or [])}",
        f"- 启动尝试：{len(history)} / {START_MAX_ATTEMPTS}",
        f"- 观测次数：{record.get('observation_count', 0)}",
        f"- 回灌状态：`{promotion.get('status', '未执行')}`", "",
        f"- 保留 workspace：`{record.get('workspace') or '未创建'}`",
        f"- 保留 output：`{case_root}`", "",
        "## 启动与恢复", "",
    ]
    for item in history:
        lines.append(
            f"- 第 {item.get('attempt')} 次：{item.get('result')}"
            f"（returncode={item.get('returncode')}）")
    lines.extend(["", "## CLI 配置切换与 Case 重跑", ""])
    for item in record.get("attempts") or []:
        lines.append(
            f"- Attempt {item.get('attempt')}：`{item.get('cli_config_id')}` / "
            f"`{item.get('status')}` / failure=`{item.get('failure_kind') or 'none'}` / "
            f"action=`{item.get('retry_action') or 'none'}` / run=`{item.get('run_id')}`")
    lines.extend([
        "", "## 观测证据", "",
        "完整的 15 秒交互观测、120 秒自动观测和回复记录见 `observations.jsonl`。",
    ])
    run_id = record.get("run_id")
    run_events = case_root / str(run_id) / "events.jsonl" if run_id else None
    if run_events and run_events.is_file():
        try:
            import measure_run  # noqa: PLC0415
            m = measure_run.measure(run_events, run_dir=run_events.parent)
            iso = _effective_isolation(record, base_iso=m.get("isolation_boundary") or {}, run_id=str(run_id))
            lines.extend(["", "## 隔离边界与审阅观测（只读回放）", ""])
            ext_non_repo = iso.get("external_non_repo") or []
            non_repo_txt = f"，非仓外部访问 {len(ext_non_repo)} 条" if ext_non_repo else ""
            if iso.get("contaminated"):
                segs = "、".join(iso.get("contaminated_segments") or [])
                confirmed = iso.get("confirmed_findings") or [f for f in (iso.get("findings") or []) if f.get("access") == "confirmed_access"]
                pending = iso.get("pending_host_check") or []
                failed = iso.get("failed_attempts") or []
                extra = []
                if iso.get("host_confirmed_contaminated"):
                    extra.append("含宿主确认污染（禁止正式评分）")
                if pending:
                    extra.append(f"待宿主核实 {len(pending)} 处")
                if failed:
                    extra.append(f"失败尝试 {len(failed)} 处")
                extra_txt = f"；{'，'.join(extra)}" if extra else ""
                lines.append(f"- **隔离越界**：检测到 {len(confirmed)} 处已确认维护仓访问（受污染段：`{segs}`{extra_txt}{non_repo_txt}；仅路径文字 {len(iso.get('mentions_only') or [])} 条）；{iso.get('policy_note') or '已触发受污染停评保全'}")
                cause_val = str(iso.get("cause") or "unknown")
                cause_label = {"test_apparatus": "测试装置问题", "environment": "宿主机环境暴露"}.get(cause_val, "待核")
                leak_vec = str(iso.get("leak_vector") or "").strip() or "待核"
                lines.append(f"- **污染归因**：`{cause_val}`（{cause_label}）｜泄露通道：{leak_vec}")
                for f in (iso.get("findings") or [])[:10]:
                    detail = f" — {f['outcome_detail']}" if f.get("outcome_detail") else ""
                    lines.append(f"  - L{f['line']} [{f['segment']}] `{f['tool']}` {f['kind']}（{f['access']}）→ `{f['resolved_path']}`{detail}")
            else:
                pending = iso.get("pending_host_check") or []
                failed = iso.get("failed_attempts") or []
                if pending or failed:
                    parts = []
                    if pending:
                        parts.append(f"待宿主核实 {len(pending)} 处")
                    if failed:
                        parts.append(f"失败尝试 {len(failed)} 处")
                    lines.append(f"- 隔离越界：未确认受污染（{'，'.join(parts)}{non_repo_txt}；仅路径文字 {len(iso.get('mentions_only') or [])} 条；未触发受污染停评）")
                    for f in (iso.get("findings") or [])[:10]:
                        detail = f" — {f['outcome_detail']}" if f.get("outcome_detail") else ""
                        lines.append(f"  - L{f['line']} [{f['segment']}] `{f['tool']}` {f['kind']}（{f['access']}）→ `{f['resolved_path']}`{detail}")
                else:
                    lines.append(f"- 隔离越界：未检出维护仓污染（非仓外部访问 {len(ext_non_repo)} 条；仅提及路径文字 {len(iso.get('mentions_only') or [])} 条）")
            deleg = m.get("delegations")
            def _fmt_cnt(val: Any) -> str:
                return "未知" if val is None else str(val)
            if deleg is None:
                lines.append("- 派审统计：未知（未保全原生会话原件，不按 0 记）")
            else:
                ninv = deleg.get("native_invocations")
                if isinstance(ninv, dict):
                    nst = ninv.get("status")
                    if nst == "unknown":
                        n_why = "；".join((ninv.get("problems") or [])[:3]) or "原生请求原件损坏或缺失"
                        lines.append(f"- 原生调用统计：未知（不按 0 记：{n_why}）")
                    elif nst == "not_applicable":
                        lines.append("- 原生调用统计：不适用（全部原请求均明确无成文或委派义务）")
                    elif nst == "partial":
                        ver = ninv.get("verified_requests") or []
                        unv = ninv.get("unverified_requests") or []
                        probs = ninv.get("problems") or []
                        gap_txt = "；".join((unv[:3] + probs[:2])[:3]) or "存在未核请求或问题"
                        acc_val = ninv.get("accepted_final")
                        acc_min = ninv.get("accepted_final_min")
                        acc_txt = _fmt_cnt(acc_val) if acc_val is not None else (f"未知（已知下界 ≥{acc_min}）" if isinstance(acc_min, int) and acc_min > 0 else "未知")
                        dup_val = ninv.get("duplicate_deliveries")
                        dup_min = ninv.get("duplicate_deliveries_min")
                        dup_txt = _fmt_cnt(dup_val) if dup_val is not None else (f"未知（已知下界 ≥{dup_min}）" if isinstance(dup_min, int) else "未知")
                        lines.append(
                            f"- 原生调用统计（partial 部分覆盖，已核请求 {len(ver)} 个、未核请求 {len(unv)} 个、问题 {len(probs)} 条：{gap_txt}）："
                            f"派发 {_fmt_cnt(ninv.get('dispatched'))} 次、"
                            f"启动 {_fmt_cnt(ninv.get('started'))} 次、"
                            f"有效终答 {_fmt_cnt(ninv.get('final_replies'))} 份、"
                            f"末版签收 {acc_txt} 份、"
                            f"独立会话 {_fmt_cnt(ninv.get('unique_sessions'))} 个、"
                            f"重复交回 {dup_txt} 次"
                        )
                    else:
                        lines.append(
                            f"- 原生调用统计：派发 {_fmt_cnt(ninv.get('dispatched'))} 次、"
                            f"启动 {_fmt_cnt(ninv.get('started'))} 次、"
                            f"有效终答 {_fmt_cnt(ninv.get('final_replies'))} 份、"
                            f"末版签收 {_fmt_cnt(ninv.get('accepted_final'))} 份、"
                            f"独立会话 {_fmt_cnt(ninv.get('unique_sessions'))} 个、"
                            f"重复交回 {_fmt_cnt(ninv.get('duplicate_deliveries'))} 次"
                        )
                if deleg.get("delegation_counts_known") is False and not deleg.get("items"):
                    probs = list(deleg.get("problems") or [])
                    why = "；".join(probs[:3]) if probs else "缺少可读历史父会话原件"
                    hist_note = "；独立历史资料，不与原生调用相加" if isinstance(ninv, dict) else ""
                    lines.append(f"- 历史派审统计：未知（原生父会话不可读或缺失，不按 0 记{hist_note}：{why}）")
                else:
                    q_unk = deleg.get("questioning_unknown_settled")
                    s_unk = deleg.get("story_review_unknown_settled")
                    st_cnt = deleg.get("stage_verifier_dispatches")
                    st_set = deleg.get("stage_verifier_settled")
                    unres = deleg.get("unresolved_dispatches")
                    probs = list(deleg.get("problems") or [])
                    q_part = f"蓝图质询派发 {_fmt_cnt(deleg.get('questioning_dispatches'))} 次（收尾 {_fmt_cnt(deleg.get('questioning_settled'))}"
                    if q_unk:
                        q_part += f"，未确认收尾 {q_unk}"
                    q_part += "）"
                    s_part = (
                        f"Story 独审派发 {_fmt_cnt(deleg.get('story_review_dispatches'))} 次、不同对象 {_fmt_cnt(deleg.get('story_review_objects'))} 个、"
                        f"预期报告 {_fmt_cnt(deleg.get('story_review_expected_reports'))} 份、实际已核报告 {_fmt_cnt(deleg.get('story_review_actual_reports'))} 份、"
                        f"已收尾 {_fmt_cnt(deleg.get('story_review_settled'))} 次、完整可核回复 {_fmt_cnt(deleg.get('story_review_full_replies'))} 份"
                    )
                    if s_unk:
                        s_part += f"、未确认收尾 {s_unk} 次"
                    extra = []
                    if isinstance(ninv, dict):
                        extra.append("仅作历史参考，不与原生调用相加")
                    if deleg.get("delegation_counts_known") is False:
                        extra.append("部分父会话不可读，计数仅含已读会话")
                    if st_cnt:
                        extra.append(f"阶段审查 {st_cnt} 次（收尾 {_fmt_cnt(st_set)}）")
                    if unres:
                        extra.append(f"未识别派发 {unres} 次（保留原件不确定性）")
                    if deleg.get("non_dispatch_messages"):
                        extra.append(f"忽略非派发通信 {len(deleg.get('non_dispatch_messages') or [])} 条")
                    if probs:
                        extra.append(f"原件问题 {len(probs)} 项")
                    hist_label = "历史派审统计" if isinstance(ninv, dict) else "派审统计"
                    lines.append(f"- {hist_label}：{q_part}；{s_part}" + (f"（{'；'.join(extra)}）" if extra else ""))
        except Exception as exc:  # noqa: BLE001
            lines.extend(["", "## 隔离边界与审阅观测（只读回放）", "", f"- 回放失败（保留现场）：`{exc}`"])
    lines.extend([
        "", "## 错误与遗留", "",
        f"```json\n{json.dumps(record.get('last_error'), ensure_ascii=False, indent=2)}\n```",
    ])
    report.write_text("\n".join(lines) + "\n", encoding="utf-8")


def command_finalize(suite_id: str, promote: bool, cleanup: bool, *,
                     source_promotion_refs: list[str] | None = None) -> int:
    if cleanup:
        raise SystemExit(
            "[multi] finalize --cleanup 已停用；workspace 与 output 保留到下一轮 suite 起跑时清理")
    path, suite = load_suite(suite_id)
    for record in suite["case_states"].values():
        refresh_record(record)
    if any(record.get("status") in ACTIVE_STATUS or record.get("status") == "pending"
           for record in suite["case_states"].values()):
        raise SystemExit("[multi] 仍有活动或未启动 Case，拒绝归档/清理")
    results = []
    if promote:
        for record in suite["case_states"].values():
            results.append(promote_case_workspace(suite, record, source_promotion_refs=source_promotion_refs))
    system_captures = [capture_requirement_system(suite, record)
                       for record in suite["case_states"].values()]
    for record in suite["case_states"].values():
        write_case_observation_record(suite, record)
    suite["workspace_retention"]["status"] = "retained"
    suite["output_retention"]["status"] = "retained"
    suite["finalization"] = {"promote": promote, "cleanup": False,
                              "source_promotion_refs": list(source_promotion_refs or []),
                              "results": results,
                              "requirement_system": system_captures, "at": now()}
    save_suite(path / "suite.json", suite)
    print_summary(suite)
    return 0


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=("plan", "start", "poll", "status", "watch",
                                            "observer-brief",
                                            "reply", "conclude", "retry", "stop",
                                            "checkpoint", "promote-checkpoint",
                                            "resolve-isolation",
                                            "resume-update", "finalize"))
    parser.add_argument("case_ids", nargs="*")
    parser.add_argument("--all", action="store_true")
    parser.add_argument("--jobs", type=int, default=2)
    parser.add_argument("--suite-id", default="")
    parser.add_argument("--end-at", default="",
                        help="覆盖未指定继续 Case 的本轮终点（story / blueprint / design_handoff / phase:<阶段>）")
    parser.add_argument("--point", default="initial", choices=("initial", "update"),
                        help="checkpoint / promote-checkpoint：哪一段的快照")
    parser.add_argument("--continue-case", default="",
                        help="选定一个 Case 使用单独的后续终止阶段")
    parser.add_argument("--continue-end-at", default="",
                        help="--continue-case 的终点，写法同 --end-at")
    parser.add_argument("--case", dest="reply_case", default="")
    parser.add_argument("--text", default="")
    parser.add_argument("--text-file", default="",
                        help="reply / resume-update：回话原文从这个 UTF-8 文件读（多行、引号、以 / 开头的话都按原样）")
    parser.add_argument("--reply-mode", choices=("scripted", "adaptive", "manual"),
                        default="manual")
    parser.add_argument("--reason", default="")
    parser.add_argument("--disposition", default="",
                        choices=("", "clear_pending", "confirm_contaminated", "acknowledge_contaminated"),
                        help="resolve-isolation：宿主核实/保全结论")
    parser.add_argument("--cause", default="",
                        choices=("", "test_apparatus", "environment", "unknown"),
                        help="resolve-isolation（真污染时）：污染归因（test_apparatus=测试装置问题 / environment=宿主机环境暴露 / unknown=待核）")
    parser.add_argument("--leak-vector", dest="leak_vector", default="",
                        help="resolve-isolation（真污染时）：定位泄露通道与证据摘要")
    parser.add_argument("--early-end-ref", default="",
                        help="conclude / stop：提前结束或逐案强停的授权或外部阻断原件路径")
    parser.add_argument("--stop-kind", dest="stop_kind", default="",
                        choices=("", "observation_stop", "user_early_stop", "external_blocker", "abort_update"),
                        help="conclude / stop：显式声明停止类别（observation_stop / user_early_stop / external_blocker / abort_update）")
    parser.add_argument("--source-promotion-ref", action="append", default=[],
                        help="finalize --promote：逐案授权回灌 demo 源码的原件路径（可重复）")
    parser.add_argument("--step", dest="step_ids", action="append", default=[],
                        help="planned：这一句实际回答了规划里的哪一条（条目 id），可重复；其余回复类型不带")
    parser.add_argument("--run-id", default="", help="reply：要回的那一问所在的 run（取自 adaptive_reply_requests）")
    parser.add_argument("--turn", default="", help="reply：要回的那一问的 turn（取自 adaptive_reply_requests）")
    parser.add_argument("--review-feedback-file", default="",
                        help="resume-update：人工区意见（UTF-8 YAML，每条 source_item / decision_id / verdict / opinion）")
    parser.add_argument("--reply-kind", dest="reply_kind",
                        choices=HOST_REPLY_KINDS, default="improvised",
                        help="planned=按规划立场 / answered=答模型的提问 / "
                             "neutral=中性推进 / improvised=宿主自己的话（会污染观测）")
    parser.add_argument("--deliver", action="append", default=[],
                        help="reply：随这句话把该 Case supplements/ 下的材料放进收件箱，可多次")
    parser.add_argument("--observer-session", default="",
                        help="observer-brief / reply：独立观察者会话 ID（须配合可核验首屏交接凭证才归因 observer_neutral）")
    parser.add_argument("--observer-proof", default="",
                        help="reply：独立观察者首屏交接凭证（JSON 原件路径，须落在工作区外）")
    parser.add_argument("--handoff-out", default="",
                        help="observer-brief：首屏交接凭证输出路径（须落在工作区外）")
    parser.add_argument("--wait-sec", type=int, default=15)
    parser.add_argument("--interval", type=int, default=60,
                        help="watch：两次零等待 poll 之间隔几秒")
    parser.add_argument("--max-chars", type=int, default=200000)
    parser.add_argument("--authorize-non-sandbox", action="store_true",
                        help="记录宿主模型已获授权在非沙箱环境启动本轮外层协调器")
    parser.add_argument("--authorize-update", action="store_true",
                        help="显式授权启动或接续 update 段；默认关闭")
    parser.add_argument("--preserve-current-features", action="store_true",
                        help="已停用；正式测试必须迁移当前 doc/features")
    parser.add_argument("--promote", action="store_true",
                        help="finalize：归档并回灌所有终态 workspace 的文档和安全源码差异")
    parser.add_argument("--cleanup", action="store_true",
                        help="已停用；workspace/output 在下一轮 suite 起跑时统一清理")
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()
    if args.text_file:
        if args.text:
            raise SystemExit("[multi] --text 与 --text-file 只给一个")
        args.text = text_from_file(Path(args.text_file))

    if args.command in {"plan", "start"}:
        plans = select_cases(args.case_ids, args.all)
        base_end_at = args.end_at or None
        continue_case = args.continue_case or None
        continue_end_at = args.continue_end_at or None
        if args.command == "plan":
            return command_plan(plans, args.jobs, base_end_at,
                                continue_case, continue_end_at)
        suite_id = args.suite_id or default_suite_id()
        return command_start(plans, suite_id, args.jobs, base_end_at,
                             continue_case, continue_end_at,
                             args.authorize_non_sandbox,
                             args.preserve_current_features,
                             args.authorize_update)

    if not args.suite_id:
        raise SystemExit(f"[multi] {args.command} 必须提供 --suite-id")
    if args.command == "observer-brief":
        return command_observer_brief(args.suite_id,
                                      observer_session=args.observer_session,
                                      handoff_out=args.handoff_out)
    if args.command == "finalize":
        if not args.promote and not args.cleanup:
            raise SystemExit("[multi] finalize 至少需要 --promote 或 --cleanup")
        return command_finalize(args.suite_id, args.promote, args.cleanup,
                                source_promotion_refs=args.source_promotion_ref)
    if args.command == "poll":
        return command_poll(args.suite_id, args.wait_sec, args.max_chars)
    if args.command == "status":
        return command_status(args.suite_id)
    if args.command == "watch":
        return command_watch(args.suite_id, args.interval, args.max_chars)
    if args.command == "conclude":
        if not args.reply_case:
            raise SystemExit("[multi] conclude 必须提供 --case（逐 Case 收工，不是整 suite）")
        return command_conclude(args.suite_id, args.reply_case, args.reason,
                                run_id=args.run_id, early_end_ref=args.early_end_ref,
                                stop_kind=args.stop_kind)
    if args.command == "checkpoint":
        if not args.reply_case:
            raise SystemExit("[multi] checkpoint 必须提供 --case")
        return command_checkpoint(args.suite_id, args.reply_case, args.point)
    if args.command == "promote-checkpoint":
        if not args.reply_case:
            raise SystemExit("[multi] promote-checkpoint 必须提供 --case")
        return command_promote_checkpoint(args.suite_id, args.reply_case, args.point)
    if args.command == "resolve-isolation":
        if not args.reply_case or not args.disposition:
            raise SystemExit("[multi] resolve-isolation 必须提供 --case 与 --disposition")
        return command_resolve_isolation(args.suite_id, args.reply_case, args.disposition, args.reason,
                                         cause=args.cause, leak_vector=args.leak_vector)
    if args.command == "resume-update":
        if not args.reply_case:
            raise SystemExit("[multi] resume-update 必须提供 --case（第二段请求取 case.yaml 的 update_request）")
        return command_resume_update(args.suite_id, args.reply_case, args.text, args.deliver,
                                     args.review_feedback_file,
                                     authorize_update=args.authorize_update)
    if args.command == "retry":
        if not args.reply_case:
            raise SystemExit("[multi] retry 必须提供 --case（逐 Case 重启，不动其它 Case）")
        return command_retry(args.suite_id, args.reply_case, args.reason)
    if args.command == "reply":
        if not args.reply_case or not args.text.strip():
            raise SystemExit("[multi] reply 必须提供 --case 和非空 --text")
        if not args.run_id or not args.turn:
            raise SystemExit("[multi] reply 必须提供 --run-id 与 --turn：回复落到宿主看到的那一问，不按发送时的最新问题猜")
        return command_reply(args.suite_id, args.reply_case, args.text,
                             args.reply_mode, args.reason, args.deliver,
                             args.step_ids, args.reply_kind, args.run_id, args.turn,
                             observer_session=args.observer_session,
                             observer_proof=args.observer_proof)
    return command_stop(args.suite_id, args.force, case_id=args.reply_case,
                        run_id=args.run_id, early_end_ref=args.early_end_ref,
                        stop_kind=args.stop_kind)


if __name__ == "__main__":
    raise SystemExit(main())
