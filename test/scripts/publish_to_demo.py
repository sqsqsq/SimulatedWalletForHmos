"""把一份 Story Extension 2.0 插件源装进消费工程：维护者发布 CLI 与测试装配共用入口。

    python test/scripts/publish_to_demo.py --source <插件源目录，如 extensions/devops> --target <消费工程目录> [--dry-run]

2.0 插件布局：`extensions/devops/`（含 `manifest.yaml` 与 `base/`，无 `activation` 与 `install-input.json` 缓存）经
`.extension-install/devops` 进入 Framework 原生 `extension.ts install`；消费工程安装后形成：
  doc/extensions/manifest.yaml                       Framework 宿主根清单（schema_version: "2.0", kind: host）
  doc/extensions/devops/manifest.yaml                受管插件清单（对外仅公布顶层 /story 入口）
  doc/extensions/devops/base/                        受管通用机制包
  doc/extensions/devops/knowledge/manifest.yaml      目标自有业务知识登记、adapted_for 游标与 reviewed_knowledge_digest
  doc/extensions/devops/adapters/scripts/            目标自有（或内网包受管）需求系统对接脚本
  doc/extensions/devops/.adapt/                      本机临时工作目录（仅显式 /story adapt 写入时按需创建并自带 .gitignore=*，不入 Git）

宿主入口由 Framework 原生桥生成器按 `devops/manifest.yaml > provides.skills`（仅 `story`）物化与核验；
安装完成后本入口基于本次新鲜 `install --json` 回执向维护者提供交互/管道选择（`now` / `later` / `cancel`）：
选 `later`/取消/无可验证选择时零业务且零 `.adapt/` 写入；仅选 `now` 时才调原生 `prepare-skill --skill story`、实时 `--status` 与 `--apply`。
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from dataclasses import asdict, dataclass, field
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
DEMO_OVERLAY = REPO_ROOT / "test" / "fixtures" / "demo-extension"
EXTENSION_DIR = "doc/extensions"
BASE_ENTRIES_SCRIPT = "base/skills/story-adaptation/scripts/entries.mjs"
LEGACY_ENTRIES_SCRIPT = "skills/story-adaptation/scripts/entries.mjs"
ENTRIES_SCRIPT = BASE_ENTRIES_SCRIPT
KNOWLEDGE_SKILL_ENTRY = "base/skills/story-knowledge/SKILL.md"

#: 源集合的排除清单（唯一一处）：源根的 adapt/；名称以 .adapt- 起头的；任意层级的这些目录；这些后缀。
EXCLUDED_ROOT_NAMES = frozenset({"adapt"})
EXCLUDED_PREFIX = ".adapt-"
EXCLUDED_DIR_NAMES = frozenset({".git", "node_modules", "__pycache__", ".pytest_cache"})
EXCLUDED_SUFFIXES = frozenset({".pyc", ".pyo"})


@dataclass
class InstallResult:
    status: str
    source_version: str | None
    target: str
    planned: list[str] = field(default_factory=list)
    completed: list[str] = field(default_factory=list)
    failed: list[str] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    install_receipt: dict | None = None
    adapt_followup: dict | None = None


class InputError(Exception):
    def __init__(self, problems: list[str]):
        super().__init__("；".join(problems))
        self.problems = problems


def _excluded(parts: tuple[str, ...], is_dir: bool) -> bool:
    name = parts[-1]
    if name.startswith(EXCLUDED_PREFIX) or (len(parts) == 1 and name in EXCLUDED_ROOT_NAMES):
        return True
    return name in EXCLUDED_DIR_NAMES if is_dir else Path(name).suffix in EXCLUDED_SUFFIXES


def _walk(root: Path, problems: list[str]) -> list[str]:
    """按排除清单遍历实际目录（相对 POSIX 路径、排序）；链接与重解析点报告、不跟随。"""
    out: list[str] = []

    def visit(folder: Path, parts: tuple[str, ...]) -> None:
        for child in sorted(folder.iterdir(), key=lambda p: p.name):
            rel = parts + (child.name,)
            if child.is_symlink() or child.is_junction():
                problems.append(f"源里有链接或重解析点，不跟随：{'/'.join(rel)}")
            elif not _excluded(rel, child.is_dir()):
                if child.is_dir():
                    visit(child, rel)
                elif child.is_file():
                    out.append("/".join(rel))
    if root.is_dir():
        visit(root, ())
    return out


def enumerate_source(source: Path) -> list[str]:
    """源集合：相对源根的 POSIX 路径（排序）。已修改与未跟踪的文件都按当前字节纳入。"""
    problems: list[str] = []
    files = _walk(Path(source), problems)
    seen: dict[str, str] = {}
    for rel in files:
        if rel.casefold() in seen:
            problems.append(f"源里有只差大小写的两个路径：{seen[rel.casefold()]} / {rel}")
        seen[rel.casefold()] = rel
    if problems:
        raise InputError(problems)
    return files


def plugin_manifest_path(source: Path) -> Path | None:
    """定位 2.0 正式插件声明 `devops/manifest.yaml` 或 `manifest.yaml`（须声明 `kind: plugin`）。"""
    source = Path(source)
    for cand in (source / "devops" / "manifest.yaml", source / "manifest.yaml"):
        if cand.is_file():
            try:
                doc = yaml.safe_load(cand.read_text(encoding="utf-8")) or {}
            except yaml.YAMLError:
                doc = {}
            if isinstance(doc, dict) and doc.get("kind") == "plugin":
                return cand
    return None


def package_base_dir(source: Path) -> Path | None:
    """识别 2.0 插件源（`devops/manifest.yaml + devops/base/` 或 `manifest.yaml(plugin) + base/`），返回包内 `base/` 目录。"""
    source = Path(source)
    manifest = plugin_manifest_path(source)
    if manifest is None:
        return None
    base = manifest.parent / "base"
    return base if base.is_dir() else None


def verify_external_base(base: Path) -> None:
    """核验外网无样例 base 包边界：零 examples/、零 base/.gitignore、零 demo knowledge/、零替身 adapters、零临时/独审报告。"""
    problems: list[str] = []
    if (base / "examples").exists():
        problems.append(f"外网 base 包不应含已退出的成品样例目录 examples/：{base / 'examples'}")
    if (base / ".gitignore").exists():
        problems.append(f"外网 base 包不应含已退出的 .gitignore：{base / '.gitignore'}")
    if (base / "knowledge").exists():
        problems.append(f"外网 base 包顶层不应含业务/demo knowledge/：{base / 'knowledge'}")
    if (base / "package-manifest.yaml").exists():
        problems.append(f"2.0 插件包不应含已退出的 1.x package-manifest.yaml：{base / 'package-manifest.yaml'}")
    for rel in enumerate_source(base):
        if "adapters/" in rel or rel == "knowledge-review.md" or "/.adapt/" in f"/{rel}":
            problems.append(f"外网 base 包不应含业务/环境或临时文件：{rel}")
    if problems:
        raise InputError(problems)


def pack_external_base(source: Path, dest_root: Path) -> list[str]:
    """显式按外网无样例发行范围导出 2.0 插件：顶层 `manifest.yaml` + `base/`。"""
    source = Path(source)
    manifest = plugin_manifest_path(source)
    base = package_base_dir(source)
    if manifest is None or base is None:
        raise InputError([f"源缺少 2.0 正式插件清单（kind: plugin）或 base/ 目录（旧 1.x 源已退出）：{source}"])
    if any(p.is_file() for p in (
        source / "base" / "package-manifest.yaml",
        source / "package-manifest.yaml",
        base / "package-manifest.yaml",
        manifest.parent / "package-manifest.yaml",
    )):
        raise InputError([f"检测到混合或旧 1.x package-manifest.yaml 来源，拒绝打包：{source}"])
    verify_external_base(base)
    dest_root = Path(dest_root)
    dest_root.mkdir(parents=True, exist_ok=True)
    dest_base = dest_root / "base"
    if dest_base.exists():
        shutil.rmtree(dest_base)
    files = enumerate_source(base)
    for rel in files:
        dst = dest_base / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(base / rel, dst)
    shutil.copy2(manifest, dest_root / "manifest.yaml")
    return ["manifest.yaml", *(f"base/{r}" for r in files)]


def _install_plugin(source: Path, target: Path, manifest: Path, *, dry_run: bool, enable_new: tuple[str, ...]) -> InstallResult:
    """从同一发行件走 Framework 的原生校验和安装入口。"""
    package = yaml.safe_load(manifest.read_text(encoding="utf-8"))
    version = str(package["version"])
    framework = target / "framework"
    harness = framework / "harness"
    node = ["node", "-r", str(harness / "node_modules/ts-node/register/transpile-only")]
    run_args = dict(cwd=harness, capture_output=True, text=True, encoding="utf-8", errors="replace")
    install_root = target / ".extension-install"
    install_source = install_root / "devops"
    if install_root.is_symlink() or install_root.is_junction() or install_source.is_symlink() or install_source.is_junction():
        raise InputError([f"安装来源不得经过链接或重解析点：{install_source}"])
    with tempfile.TemporaryDirectory(prefix="story-plugin-") as tmp:
        staged_source = Path(tmp) / "devops"
        # 先在系统临时目录完成 2.0 包边界校验与打包；混合来源或非法包在此直接拒绝，目标零写（不建 .extension-install）
        files = pack_external_base(source, staged_source)
        planned = [f"install devops/{rel}" for rel in files]
        if install_source.exists() and (
            not install_source.is_dir() or enumerate_source(install_source) != sorted(files)
            or {path.relative_to(install_source).as_posix() for path in install_source.rglob("*") if path.is_file()} != set(files)
            or any((install_source / file).read_bytes() != (staged_source / file).read_bytes() for file in files)
        ):
            raise InputError([f"已有不同的安装来源，保留原件：{install_source}"])
        created_install_root = not dry_run and not install_root.exists()
        published = not dry_run and not install_source.exists()
        if published:
            install_root.mkdir(exist_ok=True)
            shutil.copytree(staged_source, install_source)
        native_source = install_source if install_source.exists() else staged_source
        try:
            preflight = subprocess.run(
                node + ["-e", "const [projectRoot, frameworkRoot, source] = process.argv.slice(1); "
                        "require('./scripts/utils/extension-lifecycle.ts').preflightExtensionInstall({projectRoot, frameworkRoot, source});"
                        "const old = require('./extension-loader.ts').loadInstanceExtensions(projectRoot);"
                        "const ids = [...Object.keys(old.plugins.devops?.bindings ?? {}),"
                        "...old.bindings.filter(b => b.ability === 'devops').map(b => b.id)];"
                        "process.stdout.write(JSON.stringify(old.plugins.devops ? ids : null));",
                        "--", str(target), str(framework), str(native_source)], **run_args,
            )
            if preflight.returncode:
                problem = preflight.stderr.strip() or f"extension preflight 退出 {preflight.returncode}"
                return InstallResult("preflight_failed", version, str(target), planned, problems=[problem])
            # 安装后原生清单中的 false 无法区分旧停用和新增默认，先保留旧声明集合。
            previous = json.loads(preflight.stdout)
            added = set(package.get("bindings", {})).difference(previous) if previous is not None else set()
            approved = sorted(added.intersection(enable_new))
            planned.extend(f"enable devops/{key}" for key in approved)
            if dry_run:
                return InstallResult("planned", version, str(target), planned)
            proc = subprocess.run(
                node + ["scripts/extension.ts", "install", "--project-root", str(target), "--source", str(native_source), "--json"],
                **run_args,
            )
        finally:
            if published and install_source.exists():
                shutil.rmtree(install_source, ignore_errors=True)
            if created_install_root and install_root.is_dir() and not any(install_root.iterdir()):
                install_root.rmdir()
    try:
        data = json.loads(proc.stdout)
    except json.JSONDecodeError:
        return InstallResult("write_failed", version, str(target), planned,
                             problems=[proc.stderr.strip() or f"extension install 退出 {proc.returncode}"])
    inspection = data["inspection"]
    problems = [issue["message"] for issue in inspection["manifestErrors"]]
    problems.extend(finding["message"] for finding in inspection["findings"]
                    if finding.get("ability") == "devops" and finding["code"].startswith("extension_bridge_"))
    installation = next((item for item in inspection["installations"] if item["ability"] == "devops"), None)
    if installation is None or installation["state"] != "enabled" or installation.get("pendingUpgrade"):
        reason = installation and installation.get("pendingUpgrade")
        problems.append(reason or "devops 未处于已启用状态")
    mutation = data.get("mutation") or {}
    if proc.returncode:
        problems.extend(item["message"] for item in mutation.get("outcomes", []) if item.get("message"))
        if not problems:
            problems.append(proc.stderr.strip() or mutation.get("message") or f"extension install 退出 {proc.returncode}")
    materialization = mutation.get("materialization") or {}
    completed = list(mutation.get("filesWritten", []))
    completed.extend(f"remove {file}" for file in mutation.get("filesRemoved", []))
    completed.extend(materialization.get("entryFilesWritten", []))
    completed.extend(file for bridge in materialization.get("bridges", []) for file in bridge.get("filesWritten", []))

    def scheduled(report: dict) -> set[str]:
        return {r["bindingId"] for r in report["rows"] if r.get("ability") == "devops"
                and r.get("bindingId") and r["state"] == "scheduled"}

    # 每次原生 enable 已物化并复读调度。保留 install 原回执，不能把它当最后一次调度。
    for key in approved:
        if problems:
            break
        if key in scheduled(inspection):
            continue
        activated = subprocess.run(node + ["scripts/extension.ts", "enable", "--project-root", str(target),
                                           "--ability", "devops", "--binding", key, "--json"], **run_args)
        if activated.returncode:
            problems.append(f"{key} 启用失败，核当前选择后按项续办：{activated.stderr or activated.stdout}")
            break
        inspection = json.loads(activated.stdout)["inspection"]
        if key not in scheduled(inspection) or inspection["manifestErrors"]:
            problems.append(f"{key} 未能调度，请检查宿主绑定与物化结果")
            break
        completed.append(f"enable devops/{key}")
    warnings = [f"新增未调度 {key}，获准后执行 extension.ts enable --ability devops --binding {key}"
                for key in sorted(added - scheduled(inspection))]
    status = "write_failed" if problems else "installed"
    return InstallResult(status, version, str(target), planned, completed, problems=problems,
                         warnings=warnings, install_receipt=data)


def _evaluate_live_adapt_state(live_status: dict) -> dict:
    """直接消费产品 `adapt-scan.mjs --status` 给出的 `adaptation_complete`、缺项与下一步，不在维护前台重算。"""
    tgt = live_status.get("target") or {}
    know = live_status.get("knowledge") or {}
    review = know.get("review") or {}
    adapters = tgt.get("adapters") or {}
    pending_k = list(live_status.get("pending_knowledge_registration") or [])
    pending_reasons = list(live_status.get("pending_reasons") or [])
    next_actions = list(live_status.get("next_actions") or [])
    complete = live_status.get("adaptation_complete") is True and not pending_reasons
    know_status = str(know.get("status") or "unknown")
    if complete:
        readiness, label = "already_adapted", "已就绪（当前版本已适配且无待办）"
    elif know_status != "PASS" or pending_k:
        readiness, label = "needs_initial_or_migration", "需建档/迁移知识并完成独立审查"
    else:
        readiness, label = "needs_review_or_adapters", "待独立知识审查/对接核验或记录游标"
    return {
        "complete": complete,
        "readiness": readiness,
        "readiness_label": label,
        "knowledge_status": know_status,
        "knowledge_digest": know.get("digest"),
        "knowledge_files_count": len(know.get("files") or []),
        "review_status": str(review.get("status") or "missing"),
        "review_source": str(review.get("source") or "none"),
        "reviewed_knowledge_digest": tgt.get("reviewed_knowledge_digest"),
        "adapters_status": str(adapters.get("status") or "missing"),
        "adapted_for": tgt.get("adapted_for"),
        "pending_knowledge_registration": pending_k,
        "pending_reasons": pending_reasons,
        "next_actions": next_actions,
    }


def _normalize_user_choice(raw: str) -> str:
    token = raw.strip().lower()
    if token in ("now", "y", "yes", "1", "现在", "现在适配", "立即适配"):
        return "now"
    if token in ("later", "n", "no", "2", "稍后", "以后", "暂不"):
        return "later"
    if token in ("cancel", "c", "q", "quit", "取消"):
        return "cancel"
    return token


def _read_non_tty_line(stdin) -> tuple[str, str]:
    """非 TTY 管道在读前做非阻塞完整行探测：
    - 内存流（无 fileno）或常规文件重定向直接 readline；
    - 管道存在完整行（含换行）或写端已关闭（EOF）时无阻塞读回；
    - 空闲未关闭管道、或仅收到半行无换行且写端仍保持打开时立即返回 non_interactive，绝不阻塞。
    """
    try:
        fd = stdin.fileno()
    except (AttributeError, OSError, ValueError):
        try:
            line = stdin.readline()
        except (OSError, ValueError):
            return "", "non_interactive"
        return (line.strip(), "pipe") if line else ("", "non_interactive")

    if os.name == "nt":
        try:
            import ctypes
            import msvcrt
            import time
            handle = msvcrt.get_osfhandle(fd)
            if ctypes.windll.kernel32.GetFileType(handle) != 3:  # 3 = FILE_TYPE_PIPE
                line = stdin.readline()
                return (line.strip(), "pipe") if line else ("", "non_interactive")
            deadline = time.monotonic() + 0.08
            collected = bytearray()
            while True:
                buf = ctypes.create_string_buffer(4096)
                read_n = ctypes.c_ulong(0)
                avail = ctypes.c_ulong(0)
                ok = ctypes.windll.kernel32.PeekNamedPipe(
                    handle, buf, len(buf), ctypes.byref(read_n), ctypes.byref(avail), None,
                )
                if not ok:
                    text = collected.decode("utf-8", errors="replace").strip()
                    return (text, "pipe") if text else ("", "non_interactive")
                if avail.value > 0:
                    peeked = buf.raw[:read_n.value]
                    nl = peeked.find(b"\n")
                    if nl >= 0:
                        raw = os.read(fd, nl + 1)
                        collected.extend(raw)
                        text = collected.decode("utf-8", errors="replace").strip()
                        return (text, "pipe") if text else ("", "non_interactive")
                    chunk = os.read(fd, min(avail.value, 4096))
                    if chunk:
                        collected.extend(chunk)
                        if len(collected) > 4096:
                            return "", "non_interactive"
                        continue
                if not collected:
                    return "", "non_interactive"
                if time.monotonic() >= deadline:
                    return "", "non_interactive"
                time.sleep(0.01)
        except OSError:
            return "", "non_interactive"

    try:
        import select
        import stat
        import time
        mode = os.fstat(fd).st_mode
        if not (stat.S_ISFIFO(mode) or stat.S_ISSOCK(mode)):
            line = stdin.readline()
            return (line.strip(), "pipe") if line else ("", "non_interactive")
        prev_blocking = os.get_blocking(fd)
        os.set_blocking(fd, False)
        chunks = bytearray()
        deadline = time.monotonic() + 0.08
        try:
            while True:
                rem = max(0.0, deadline - time.monotonic())
                ready, _, _ = select.select([fd], [], [], min(0.02, rem))
                if not ready:
                    if not chunks or time.monotonic() >= deadline:
                        return "", "non_interactive"
                    continue
                try:
                    data = os.read(fd, 4096)
                except BlockingIOError:
                    if time.monotonic() >= deadline:
                        return "", "non_interactive"
                    continue
                if data == b"":
                    text = chunks.decode("utf-8", errors="replace").strip()
                    return (text, "pipe") if text else ("", "non_interactive")
                chunks.extend(data)
                if b"\n" in chunks:
                    line_bytes = bytes(chunks).split(b"\n", 1)[0]
                    return line_bytes.decode("utf-8", errors="replace").strip(), "pipe"
                if time.monotonic() >= deadline:
                    return "", "non_interactive"
        finally:
            try:
                os.set_blocking(fd, prev_blocking)
            except OSError:
                pass
    except (OSError, ValueError):
        return "", "non_interactive"


def _prompt_maintainer_choice(prompt_payload: dict, *, stdin, stderr) -> tuple[str, str, str]:
    """向维护者终端 stderr 展示真实安装后适配提示并从 stdin 读取选择；非交互/EOF/空闲或半行未关闭管道不阻塞。"""
    bridge_note = (
        f"（另有 {prompt_payload['bridge_drifted_count']} 处旧宿主桥漂移，须另行逐路径授权 materialize --overwrite，选择适配不等于覆盖授权）"
        if prompt_payload.get("bridge_drifted_count") else ""
    )
    prompt_text = (
        f"[publish] DevOps 插件 {prompt_payload['plugin_id']}@{prompt_payload['plugin_version']} 已安装并启用"
        f"（来源={prompt_payload.get('source') or ''}）{bridge_note}\n"
        f"[publish] 是否现在进入 Story 适配（/story adapt，入口 {prompt_payload['adapt_skill_id']}）？输入 now（现在适配） / later（稍后） / cancel（取消）："
    )
    if stderr is not None:
        try:
            stderr.write(prompt_text + "\n")
            stderr.flush()
        except OSError:
            pass
    if stdin is None or getattr(stdin, "closed", False):
        return "", "non_interactive", prompt_text
    try:
        is_tty = bool(stdin.isatty())
    except (OSError, ValueError):
        is_tty = False
    if not is_tty:
        raw_choice, src = _read_non_tty_line(stdin)
        return raw_choice, src, prompt_text
    try:
        raw_line = stdin.readline()
    except (EOFError, KeyboardInterrupt):
        return "cancel", "cancelled", prompt_text
    except (OSError, ValueError):
        return "", "non_interactive", prompt_text
    if raw_line == "":
        return "", "eof", prompt_text
    return raw_line.strip(), "tty", prompt_text


def run_post_install_adapt_prompt(
    install_receipt: dict,
    target: Path,
    *,
    choice_provider=None,
    plugin_id: str = "devops",
    skill_id: str = "story",
    expected_version: str | None = None,
    stdin=None,
    stderr=None,
) -> dict:
    """维护者可控前台安装后提示与选择消费入口（S39/S41）：
    仅依据本次新鲜 install --json 回执与 host/plugin 清单核对目标、版本、启用态、无失败或在途升级，
    不依赖 activation 缓存或 install-input.json，也不在选择前扫描业务知识或创建 .adapt/；
    later/取消/无可验证选择零业务写且零 .adapt/ 创建；
    仅选 now 时才调原生 prepare-skill --skill story、实时 --status 与按需 --apply，并以事后实时 --status 判定完成或待续。
    """
    target = Path(target).resolve()
    if not isinstance(install_receipt, dict) or install_receipt.get("action") != "install":
        return {
            "status": "invalid_install_receipt",
            "plugin_id": plugin_id,
            "prompted": False,
            "choice": None,
            "prepare_skill_called": False,
            "apply_called": False,
            "reason": "缺少有效的本次 install 回执",
        }
    inspection = install_receipt.get("inspection") or {}
    mutation = install_receipt.get("mutation") or {}
    bridge_drifted = [
        f for f in inspection.get("findings") or []
        if f.get("ability") == plugin_id and str(f.get("code") or "").startswith("extension_bridge_")
    ]
    manifest_errors = list(inspection.get("manifestErrors") or [])
    if manifest_errors:
        return {
            "status": "install_manifest_errors",
            "plugin_id": plugin_id,
            "prompted": False,
            "choice": None,
            "prepare_skill_called": False,
            "apply_called": False,
            "bridge_drifted": bridge_drifted,
            "manifest_errors": manifest_errors,
        }
    tfw = inspection.get("targetFramework")
    if tfw:
        try:
            tfw_norm = Path(os.path.normcase(os.path.normpath(os.path.abspath(str(tfw)))))
            tgt_norm = Path(os.path.normcase(os.path.normpath(os.path.abspath(str(target)))))
            if tgt_norm != tfw_norm and tgt_norm not in tfw_norm.parents:
                return {
                    "status": "receipt_project_mismatch",
                    "plugin_id": plugin_id,
                    "prompted": False,
                    "choice": None,
                    "prepare_skill_called": False,
                    "apply_called": False,
                    "bridge_drifted": bridge_drifted,
                    "reason": f"安装回执目标框架 {tfw_norm} 不属于当前工程 {tgt_norm}",
                }
        except OSError:
            return {
                "status": "receipt_project_mismatch",
                "plugin_id": plugin_id,
                "prompted": False,
                "choice": None,
                "prepare_skill_called": False,
                "apply_called": False,
                "bridge_drifted": bridge_drifted,
            }

    inst = next((x for x in inspection.get("installations") or [] if x.get("ability") == plugin_id), None)
    outcome = next((x for x in mutation.get("outcomes") or [] if x.get("ability") == plugin_id), None)
    act_block = (outcome or {}).get("activation") or {}
    act_failed = act_block.get("status") == "failed" or any(
        s.get("status") == "failed" for s in (act_block.get("steps") or [])
    )
    if (
        not inst or inst.get("state") != "enabled" or inst.get("pendingUpgrade")
        or not outcome or outcome.get("state") != "enabled" or act_failed
    ):
        return {
            "status": "not_enabled",
            "plugin_id": plugin_id,
            "prompted": False,
            "choice": None,
            "prepare_skill_called": False,
            "apply_called": False,
            "bridge_drifted": bridge_drifted,
            "reason": (inst or {}).get("pendingUpgrade") or act_block.get("failure") or f"{plugin_id} 未处于本次已启用状态",
        }
    inst_version = str(inst.get("version") or "")
    if expected_version and inst_version != str(expected_version):
        return {
            "status": "receipt_version_mismatch",
            "plugin_id": plugin_id,
            "prompted": False,
            "choice": None,
            "prepare_skill_called": False,
            "apply_called": False,
            "bridge_drifted": bridge_drifted,
            "reason": f"回执版本 {inst_version} 与本次安装包版本 {expected_version} 不符",
        }

    cfg_path = target / "framework.config.json"
    if not cfg_path.is_file():
        return {
            "status": "missing_project_config",
            "plugin_id": plugin_id,
            "prompted": False,
            "choice": None,
            "prepare_skill_called": False,
            "apply_called": False,
            "bridge_drifted": bridge_drifted,
        }
    cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
    ext_rel = (cfg.get("paths") or {}).get("extension_dir") or EXTENSION_DIR
    ext_root = target / Path(*ext_rel.split("/"))
    host_manifest_path = ext_root / "manifest.yaml"
    plugin_root = ext_root / plugin_id
    plugin_manifest_file = plugin_root / "manifest.yaml"
    if not host_manifest_path.is_file() or not plugin_manifest_file.is_file():
        return {
            "status": "missing_installed_manifests",
            "plugin_id": plugin_id,
            "prompted": False,
            "choice": None,
            "prepare_skill_called": False,
            "apply_called": False,
            "bridge_drifted": bridge_drifted,
        }
    try:
        host_doc = yaml.safe_load(host_manifest_path.read_text(encoding="utf-8")) or {}
        plug_doc = yaml.safe_load(plugin_manifest_file.read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError) as exc:
        return {
            "status": "invalid_installed_manifests",
            "plugin_id": plugin_id,
            "prompted": False,
            "choice": None,
            "prepare_skill_called": False,
            "apply_called": False,
            "bridge_drifted": bridge_drifted,
            "reason": str(exc),
        }
    host_entry = (host_doc.get("plugins") or {}).get(plugin_id) or {}
    host_enabled = (host_entry.get("enabled") is True) or (host_entry.get("state") == "enabled")
    plug_skills = ((plug_doc.get("provides") or {}).get("skills") or {})
    if (
        not host_enabled or not host_entry.get("source")
        or str(plug_doc.get("version") or "") != inst_version
        or skill_id not in plug_skills
    ):
        return {
            "status": "installed_identity_mismatch",
            "plugin_id": plugin_id,
            "prompted": False,
            "choice": None,
            "prepare_skill_called": False,
            "apply_called": False,
            "bridge_drifted": bridge_drifted,
            "reason": f"host/plugin 实际登记与回执版本 {inst_version} 或声明入口 {skill_id} 不一致",
        }

    prompt_payload = {
        "plugin_id": plugin_id,
        "plugin_version": inst_version,
        "source": str(host_entry.get("source") or ""),
        "adapt_skill_id": skill_id,
        "options": ["now", "later", "cancel"],
        "bridge_drifted_count": len(bridge_drifted),
    }
    prompt_text: str | None = None
    if choice_provider is not None:
        raw_choice = str(choice_provider(prompt_payload) or "")
        choice_source = "callback"
    else:
        raw_choice, choice_source, prompt_text = _prompt_maintainer_choice(
            prompt_payload,
            stdin=sys.stdin if stdin is None else stdin,
            stderr=sys.stderr if stderr is None else stderr,
        )
    if choice_source in ("non_interactive", "eof") and not raw_choice.strip():
        return {
            "status": "non_interactive_pending",
            "plugin_id": plugin_id,
            "prompted": True,
            "prompt_text": prompt_text,
            "prompt": prompt_payload,
            "raw_choice": raw_choice,
            "choice_source": choice_source,
            "choice": None,
            "prepare_skill_called": False,
            "apply_called": False,
            "bridge_drifted": bridge_drifted,
            "next_actions": ["在交互终端重新确认，或于目标工程运行 /story adapt 继续适配"],
        }
    choice = _normalize_user_choice(raw_choice)
    if choice == "cancel" or choice_source == "cancelled":
        return {
            "status": "cancelled_by_user",
            "plugin_id": plugin_id,
            "prompted": True,
            "prompt_text": prompt_text,
            "prompt": prompt_payload,
            "raw_choice": raw_choice,
            "choice_source": choice_source,
            "choice": "cancel",
            "prepare_skill_called": False,
            "apply_called": False,
            "bridge_drifted": bridge_drifted,
            "next_actions": ["插件已保持启用，稍后可随时运行 /story adapt"],
        }
    if choice not in ("now", "later"):
        return {
            "status": "invalid_choice",
            "plugin_id": plugin_id,
            "prompted": True,
            "prompt_text": prompt_text,
            "prompt": prompt_payload,
            "raw_choice": raw_choice,
            "choice_source": choice_source,
            "choice": choice,
            "prepare_skill_called": False,
            "apply_called": False,
            "bridge_drifted": bridge_drifted,
        }
    if choice == "later":
        return {
            "status": "deferred_by_user",
            "plugin_id": plugin_id,
            "prompted": True,
            "prompt_text": prompt_text,
            "prompt": prompt_payload,
            "raw_choice": raw_choice,
            "choice_source": choice_source,
            "choice": "later",
            "prepare_skill_called": False,
            "apply_called": False,
            "bridge_drifted": bridge_drifted,
            "next_actions": ["已保留已装 devops 插件，零业务写入且零 .adapt/ 创建；后续随时执行 /story adapt 继续"],
        }

    harness = target / "framework" / "harness"
    node_ts = ["node", "-r", str(harness / "node_modules/ts-node/register/transpile-only")]
    ps_proc = subprocess.run(
        node_ts + ["scripts/extension.ts", "prepare-skill", "--plugin", plugin_id,
                   "--skill", prompt_payload["adapt_skill_id"], "--project-root", str(target), "--json"],
        cwd=str(harness), capture_output=True, text=True, encoding="utf-8", errors="replace", check=False,
    )
    try:
        ps_data = json.loads(ps_proc.stdout) if ps_proc.stdout.strip().startswith("{") else {"raw": ps_proc.stdout}
    except ValueError:
        ps_data = {"raw": ps_proc.stdout}
    skill_path_str = str(ps_data.get("path") or (ps_data.get("skill") or {}).get("path") or "")
    skill_abs = (target / Path(*skill_path_str.replace("\\", "/").split("/"))) if skill_path_str and not Path(skill_path_str).is_absolute() else (Path(skill_path_str) if skill_path_str else None)
    expected_skill_abs = (plugin_root / "base" / "skills" / prompt_payload["adapt_skill_id"] / "SKILL.md").resolve()
    if ps_proc.returncode != 0 or skill_abs is None or not skill_abs.is_file() or skill_abs.resolve() != expected_skill_abs:
        return {
            "status": "prepare_skill_failed",
            "plugin_id": plugin_id,
            "prompted": True,
            "prompt_text": prompt_text,
            "prompt": prompt_payload,
            "raw_choice": raw_choice,
            "choice_source": choice_source,
            "choice": "now",
            "prepare_skill_called": True,
            "prepare_skill_receipt": ps_data,
            "apply_called": False,
            "bridge_drifted": bridge_drifted,
        }
    skill_head = skill_abs.read_text(encoding="utf-8").splitlines()[:3]

    scan_js = plugin_root / "base" / "skills" / "story-adaptation" / "scripts" / "adapt-scan.mjs"
    st_proc = subprocess.run(
        ["node", str(scan_js), "--status", "--target", str(target)],
        cwd=str(target), capture_output=True, text=True, encoding="utf-8", errors="replace", check=False,
    )
    try:
        live_before = json.loads(st_proc.stdout) if st_proc.stdout.strip().startswith("{") else None
    except ValueError:
        live_before = None
    biz_manifest_exists = (plugin_root / "knowledge" / "manifest.yaml").is_file()
    live_know_fail_with_manifest = biz_manifest_exists and ((live_before or {}).get("knowledge") or {}).get("status") != "PASS"
    live_conflicts = list((live_before or {}).get("knowledge_migration_conflicts") or []) if isinstance(live_before, dict) else []
    if (
        st_proc.returncode not in (0, 1)
        or not isinstance(live_before, dict)
        or live_before.get("mode") != "status"
        or live_before.get("error")
        or live_know_fail_with_manifest
        or live_conflicts
    ):
        return {
            "status": "live_status_failed",
            "plugin_id": plugin_id,
            "prompted": True,
            "prompt_text": prompt_text,
            "prompt": prompt_payload,
            "raw_choice": raw_choice,
            "choice_source": choice_source,
            "choice": "now",
            "prepare_skill_called": True,
            "prepare_skill_path": skill_path_str,
            "prepare_skill_receipt": ps_data,
            "apply_called": False,
            "bridge_drifted": bridge_drifted,
            "live_status_returncode": st_proc.returncode,
            "live_status_error": (
                (live_before or {}).get("error")
                or (f"既有业务知识清单异常：{((live_before or {}).get('knowledge') or {}).get('problems')}" if live_know_fail_with_manifest else None)
                or (f"待迁知识冲突：{live_conflicts}" if live_conflicts else None)
                or st_proc.stderr.strip()
                or st_proc.stdout.strip()
            ),
        }
    live_before_eval = _evaluate_live_adapt_state(live_before)

    apply_proc = subprocess.run(
        ["node", str(scan_js), "--apply", "--target", str(target)],
        cwd=str(target), capture_output=True, text=True, encoding="utf-8", errors="replace", check=False,
    )
    st_after_proc = subprocess.run(
        ["node", str(scan_js), "--status", "--target", str(target)],
        cwd=str(target), capture_output=True, text=True, encoding="utf-8", errors="replace", check=False,
    )
    try:
        live_after = json.loads(st_after_proc.stdout) if st_after_proc.stdout.strip().startswith("{") else None
    except ValueError:
        live_after = None
    if st_after_proc.returncode not in (0, 1) or not isinstance(live_after, dict) or live_after.get("mode") != "status" or live_after.get("error"):
        return {
            "status": "post_apply_status_failed",
            "plugin_id": plugin_id,
            "prompted": True,
            "prompt_text": prompt_text,
            "prompt": prompt_payload,
            "raw_choice": raw_choice,
            "choice_source": choice_source,
            "choice": "now",
            "prepare_skill_called": True,
            "prepare_skill_path": skill_path_str,
            "prepare_skill_receipt": ps_data,
            "skill_head": skill_head,
            "apply_called": True,
            "apply_returncode": apply_proc.returncode,
            "apply_stdout_tail": apply_proc.stdout.splitlines()[-5:],
            "live_status_after_returncode": st_after_proc.returncode,
            "live_status_after": live_after,
            "bridge_drifted": bridge_drifted,
        }
    live_after_eval = _evaluate_live_adapt_state(live_after)
    final_status = "adapted_complete" if (apply_proc.returncode == 0 and live_after_eval["complete"]) else "adapt_pending_followup"
    return {
        "status": final_status,
        "plugin_id": plugin_id,
        "prompted": True,
        "prompt_text": prompt_text,
        "prompt": prompt_payload,
        "raw_choice": raw_choice,
        "choice_source": choice_source,
        "choice": "now",
        "prepare_skill_called": True,
        "prepare_skill_path": skill_path_str,
        "prepare_skill_receipt": ps_data,
        "skill_head": skill_head,
        "apply_called": True,
        "apply_returncode": apply_proc.returncode,
        "apply_stdout_tail": apply_proc.stdout.splitlines()[-5:],
        "live_before_eval": live_before_eval,
        "live_after_eval": live_after_eval,
        "live_status_after": live_after,
        "pending_reasons": live_after_eval["pending_reasons"],
        "next_actions": live_after_eval["next_actions"],
        "bridge_drifted": bridge_drifted,
    }


def install_extension(source: Path, target: Path, *, overlay: Path | None = None, dry_run: bool = False,
                      enable_new: tuple[str, ...] = ()) -> InstallResult:
    """只通过 Framework 原生 `extension.ts install` 安装 2.0 正式插件发行包（旧 1.x 合成/覆盖安装已退出）。"""
    source, target = Path(source).resolve(), Path(target).resolve()
    try:
        if not source.is_dir() or not target.is_dir():
            raise InputError([f"扩展源或目标不是目录：{source} / {target}"])
        if overlay is not None:
            raise InputError(["2.0 插件通过 Framework 原生安装，业务知识与 adapters 由目标工程维护，不能从 overlay 导入"])
        manifest = plugin_manifest_path(source)
        base = package_base_dir(source)
        if manifest is None or base is None:
            raise InputError([f"源缺少 2.0 正式插件清单（kind: plugin）或 base/ 目录（旧 1.x 覆盖安装已退出）：{source}"])
        return _install_plugin(source, target, manifest, dry_run=dry_run, enable_new=enable_new)
    except InputError as exc:
        return InstallResult("preflight_failed", None, str(target), problems=exc.problems)
    except (OSError, yaml.YAMLError) as exc:
        return InstallResult("preflight_failed", None, str(target), problems=[str(exc)])


INHERITED_GIT_ENV_VARS = frozenset({
    "GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR",
    "GIT_OBJECT_DIRECTORY", "GIT_ALTERNATE_OBJECT_DIRECTORIES",
})


def _clean_git_env() -> dict[str, str]:
    return {k: v for k, v in os.environ.items() if k.upper() not in INHERITED_GIT_ENV_VARS}


def git_dirty(target: Path) -> list[str]:
    env = _clean_git_env()
    inside = subprocess.run(["git", "-C", str(target), "rev-parse", "--is-inside-work-tree"],
                            capture_output=True, text=True, env=env)
    if inside.returncode != 0 or inside.stdout.strip() != "true":
        raise InputError([f"查不到目标的 git 状态（rev-parse 退出 {inside.returncode}）：{inside.stderr.strip()}"])
    status = subprocess.run(["git", "-C", str(target), "status", "--porcelain", "-uall", "--", "."],
                            capture_output=True, text=True, encoding="utf-8", errors="replace", env=env)
    if status.returncode != 0:
        raise InputError([f"git 状态查询失败：{status.stderr.strip()}"])
    return [line for line in status.stdout.splitlines() if line.strip()]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="发布：把 Story Extension 源装进 git 里的 demo（template 由装配直接调安装函数）")
    ap.add_argument("--source", required=True, help="扩展源码目录")
    ap.add_argument("--target", required=True, help="消费工程目录")
    ap.add_argument("--overlay", default=None, help="可选业务/demo 知识与 adapters 覆盖目录")
    ap.add_argument("--enable-new-binding", action="append", default=[], metavar="ID",
                    help="升级时获准启用的新增绑定，每项一次。旧选择始终保留")
    ap.add_argument("--dry-run", action="store_true", help="只输出计划，不写目标")
    args = ap.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")
    target = Path(args.target).resolve()
    try:
        dirty = git_dirty(target)
        if dirty:
            raise InputError(["目标有没提交的改动，先核对、提交或处理后再装：" + "；".join(dirty[:10])])
        result = install_extension(Path(args.source), target,
                                   overlay=Path(args.overlay) if args.overlay else None,
                                   dry_run=args.dry_run, enable_new=tuple(args.enable_new_binding))
        if not args.dry_run and result.status == "installed" and result.install_receipt is not None:
            result.adapt_followup = run_post_install_adapt_prompt(
                result.install_receipt,
                target,
                expected_version=result.source_version,
                stdin=sys.stdin,
                stderr=sys.stderr,
            )
    except (InputError, OSError, yaml.YAMLError) as exc:
        problems = exc.problems if isinstance(exc, InputError) else [f"扩展源读不出：{exc}"]
        result = InstallResult("preflight_failed", None, str(target), problems=problems)
    for note in result.warnings:
        print(f"[publish] {note}", file=sys.stderr)
    for problem in result.problems:
        print(f"[publish] {problem}", file=sys.stderr)
    print(json.dumps(asdict(result), ensure_ascii=False, indent=1))
    return {"planned": 0, "installed": 0, "preflight_failed": 2}.get(result.status, 1)


if __name__ == "__main__":
    sys.exit(main())
