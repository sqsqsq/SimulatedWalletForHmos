"""把一份 Story Extension 2.0 插件源装进消费工程：维护者发布 CLI 与测试装配共用入口。

    python test/scripts/publish_to_demo.py --source <插件源目录，如 extensions/devops> --target <消费工程目录> [--dry-run]

2.0 插件布局：`extensions/devops/`（含 `manifest.yaml` 与 `base/`）经 `.extension-install/devops` 进入 Framework 原生
`extension.ts install`；消费工程安装后形成：
  doc/extensions/manifest.yaml                       Framework 宿主根清单（schema_version: "2.0", kind: host）
  doc/extensions/.gitignore                          由插件 activation.steps[prepare-adapt].outputs=[.adapt] 自动写入 /devops/.adapt
  doc/extensions/devops/manifest.yaml                受管插件清单
  doc/extensions/devops/base/                        受管通用机制包
  doc/extensions/devops/knowledge/manifest.yaml      目标自有业务知识登记、adapted_for 游标与 reviewed_knowledge_digest
  doc/extensions/devops/adapters/scripts/            目标自有（或内网包受管）需求系统对接脚本
  doc/extensions/devops/.adapt/                      本机临时工作目录（install-input.json 与一次性 knowledge-review.md，不入 Git）

宿主入口由 Framework 原生桥生成器按 `devops/manifest.yaml > provides.skills` 物化与核验；
安装完成后本入口基于本次新鲜 `install --json` 回执与实时 `adapt-scan.mjs --status` 提供交互/管道选择（`now` / `later` / `cancel`）。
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
    """定位 2.0 插件声明 `devops/manifest.yaml` / `manifest.yaml`（kind: plugin）；历史 1.1 源回退 `package-manifest.yaml`。"""
    source = Path(source)
    for cand in (source / "devops" / "manifest.yaml", source / "manifest.yaml"):
        if cand.is_file():
            try:
                doc = yaml.safe_load(cand.read_text(encoding="utf-8")) or {}
            except yaml.YAMLError:
                doc = {}
            if isinstance(doc, dict) and doc.get("kind") == "plugin":
                return cand
    for cand in (source / "devops" / "base" / "package-manifest.yaml", source / "base" / "package-manifest.yaml", source / "package-manifest.yaml"):
        if cand.is_file():
            return cand
    return None


def package_base_dir(source: Path) -> Path | None:
    """识别 2.0.8 `devops/manifest.yaml + devops/base/`、`manifest.yaml(plugin) + base/` 与历史 1.1 `base/package-manifest.yaml`，返回包内 `base/` 目录。"""
    source = Path(source)
    if (source / "devops" / "manifest.yaml").is_file() and (source / "devops" / "base").is_dir():
        return source / "devops" / "base"
    if (source / "manifest.yaml").is_file() and (source / "base").is_dir():
        try:
            doc = yaml.safe_load((source / "manifest.yaml").read_text(encoding="utf-8")) or {}
        except yaml.YAMLError:
            doc = {}
        if isinstance(doc, dict) and doc.get("kind") == "plugin":
            return source / "base"
    if (source / "devops" / "base" / "package-manifest.yaml").is_file():
        return source / "devops" / "base"
    if (source / "base" / "package-manifest.yaml").is_file():
        return source / "base"
    if (source / "package-manifest.yaml").is_file():
        return source
    return None


def verify_external_base(base: Path) -> None:
    """核验外网无样例 base 包边界：零 examples/、零 base/.gitignore、零 demo knowledge/、零替身 adapters、零临时/独审报告。"""
    problems: list[str] = []
    if (base / "examples").exists():
        problems.append(f"外网 base 包不应含已退出的成品样例目录 examples/：{base / 'examples'}")
    if (base / ".gitignore").exists():
        problems.append(f"外网 base 包不应含已退出的 .gitignore：{base / '.gitignore'}")
    if (base / "knowledge").exists():
        problems.append(f"外网 base 包顶层不应含业务/demo knowledge/：{base / 'knowledge'}")
    for rel in enumerate_source(base):
        if "adapters/" in rel or rel == "knowledge-review.md" or "/.adapt/" in f"/{rel}":
            problems.append(f"外网 base 包不应含业务/环境或临时文件：{rel}")
    if problems:
        raise InputError(problems)


def pack_external_base(source: Path, dest_root: Path) -> list[str]:
    """显式按外网无样例发行范围导出：2.0 插件导出顶层 `manifest.yaml` + `base/`；历史 1.1 源导出 `base/`。"""
    base = package_base_dir(source)
    manifest = plugin_manifest_path(source)
    if base is None or manifest is None:
        raise InputError([f"源缺少插件 manifest.yaml 或历史 base/package-manifest.yaml：{source}"])
    verify_external_base(base)
    dest_root = Path(dest_root)
    dest_root.mkdir(parents=True, exist_ok=True)
    is_v2_plugin = manifest.name == "manifest.yaml"
    dest_base = dest_root / "base"
    if dest_base.exists():
        shutil.rmtree(dest_base)
    files = enumerate_source(base)
    for rel in files:
        dst = dest_base / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(base / rel, dst)
    if is_v2_plugin:
        shutil.copy2(manifest, dest_root / "manifest.yaml")
        return ["manifest.yaml", *(f"base/{r}" for r in files)]
    return files


def import_external_base(source: Path, target: Path, *, prepare_init: bool = True) -> dict:
    """发行导入入口：先在隔离暂存区核新包与目标写面/旧清单/桥归属（零写入），全过后再解包 base/ 并预置根清单。"""
    target = Path(target).resolve()
    cfg_path = target / "framework.config.json"
    if not cfg_path.is_file():
        return {"files": [], "prepared": False, "returncode": 2, "stdout": "",
                "stderr": f"[import] 找不到 {cfg_path}：空仓首次接入请先执行 framework-init CREATE 或按最小根清单登记 docs.post_check"}
    cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
    ext_dir = (cfg.get("paths") or {}).get("extension_dir") or EXTENSION_DIR
    ext_root = target / ext_dir
    with tempfile.TemporaryDirectory(prefix="story-import-stage-") as td:
        stage_root = Path(td)
        try:
            files = pack_external_base(source, stage_root)
        except InputError as exc:
            return {"files": [], "prepared": False, "returncode": 2, "stdout": "", "stderr": f"[import] {exc}"}
        staged_base = stage_root / "base"
        # 1) 写前核统一交由暂存区新版 adapt-scan.mjs 执行：
        #    prepare_init=True 走完整 --prepare-init --dry-run；
        #    prepare_init=False 且目标已有 base/ 时走 --check-base，同样不能绕过 Git 写面与旧 base/examples 文件保护。
        existing_base = ext_root / "base"
        staged_scan = staged_base / "skills" / "story-adaptation" / "scripts" / "adapt-scan.mjs"
        if prepare_init:
            shutil.copy2(cfg_path, stage_root / "framework.config.json")
            fw_src = target / "framework"
            fw_dst = stage_root / "framework"
            if fw_src.is_dir() and not fw_dst.exists():
                import os
                if os.name == "nt":
                    subprocess.run(["cmd", "/c", "mklink", "/J", str(fw_dst), str(fw_src)], check=True, capture_output=True)
                else:
                    fw_dst.symlink_to(fw_src, target_is_directory=True)
            pre = subprocess.run(
                ["node", str(staged_scan), "--prepare-init", "--target", str(target),
                 "--source-base", str(staged_base), "--dry-run"],
                cwd=str(target), capture_output=True, text=True, encoding="utf-8", errors="replace",
            )
            if pre.returncode != 0:
                return {"files": [], "prepared": False, "returncode": pre.returncode,
                        "stdout": pre.stdout, "stderr": pre.stderr}
        elif existing_base.exists() or existing_base.is_symlink():
            pre = subprocess.run(
                ["node", str(staged_scan), "--check-base", "--target", str(target),
                 "--source-base", str(staged_base)],
                cwd=str(target), capture_output=True, text=True, encoding="utf-8", errors="replace",
            )
            if pre.returncode != 0:
                return {"files": [], "prepared": False, "returncode": pre.returncode,
                        "stdout": pre.stdout, "stderr": pre.stderr}
        # 3) 写前核全部通过后再写入目标 base/ 与原位根清单
        pack_external_base(stage_root, ext_root)
    if not prepare_init:
        return {"files": files, "prepared": False, "returncode": 0, "stdout": "", "stderr": ""}
    scan = ext_root / "base" / "skills" / "story-adaptation" / "scripts" / "adapt-scan.mjs"
    proc = subprocess.run(["node", str(scan), "--prepare-init"], cwd=str(target),
                          capture_output=True, text=True, encoding="utf-8", errors="replace")
    return {"files": files, "prepared": proc.returncode == 0, "returncode": proc.returncode,
            "stdout": proc.stdout, "stderr": proc.stderr}


def _yaml_str(value: str) -> str:
    import re
    s = str(value)
    return s if re.fullmatch(r"[A-Za-z0-9_./-]+", s) and s not in {"true", "false", "null"} else json.dumps(s, ensure_ascii=False)


def compose_root_manifest(pkg_manifest_text: str, *, name: str, description: str, knowledge_items: list) -> str:
    """与 `adapt-scan.mjs::composeManifest` 同构：把 `base/package-manifest.yaml` 合成为运行时唯一根 `manifest.yaml`。"""
    pkg = yaml.safe_load(pkg_manifest_text) or {}
    provides = pkg.get("provides") or {}
    entry = provides.get("knowledge_entry") or {}
    biz = []
    for item in knowledge_items:
        p = item.strip() if isinstance(item, str) else str((item or {}).get("path", "")).strip()
        if p and p != KNOWLEDGE_SKILL_ENTRY:
            biz.append(item)
    out = [
        f'schema_version: {json.dumps(str(pkg.get("schema_version", "1.1")), ensure_ascii=False)}',
        f"name: {name}",
        f'version: {json.dumps(str(pkg.get("version", "")), ensure_ascii=False)}',
        f"description: {description}",
        "provides:",
    ]
    if provides.get("skill_assets"):
        out.append("  skill_assets:")
        for sid, assets in provides["skill_assets"].items():
            out.append(f"    {sid}:")
            for k, v in (assets or {}).items():
                out.append(f"      {k}: {v}")
    out.append("  knowledge:")
    if entry.get("path"):
        out.append(f"    - path: {entry['path']}")
        out.append(f"      summary: {entry['summary']}")
        out.append(f"      audience: [{', '.join(entry.get('audience') or [])}]")
    for item in biz:
        if isinstance(item, str):
            out.append(f"    - {item.strip()}")
        elif isinstance(item, dict):
            out.append(f"    - path: {str(item['path']).strip()}")
            if "summary" in item:
                out.append(f"      summary: {_yaml_str(item['summary'])}")
            aud = item.get("audience")
            if isinstance(aud, list):
                out.append(f"      audience: [{', '.join(aud)}]")
            elif aud:
                out.append(f"      audience: {aud}")
    if provides.get("hooks"):
        out.append("  hooks:")
        for phase, events in provides["hooks"].items():
            out.append(f"    {phase}:")
            for ev, paths in (events or {}).items():
                out.append(f"      {ev}:")
                for p in paths or []:
                    out.append(f"        - {p}")
    if provides.get("phase_rules_overlays"):
        out.append("  phase_rules_overlays:")
        for phase, p in provides["phase_rules_overlays"].items():
            out.append(f"    {phase}: {p}")
    if pkg.get("phase_bindings"):
        out.append("phase_bindings:")
        for phase, slots in pkg["phase_bindings"].items():
            out.append(f"  {phase}:")
            for slot, items in (slots or {}).items():
                out.append(f"    {slot}:")
                for b in items or []:
                    out.append(f"      - {{kind: {b['kind']}, ref: {b['ref']}}}")
    return "\n".join(out) + "\n"


def _entries(script: Path, target: Path, *args: str) -> tuple[int, dict]:
    proc = subprocess.run(["node", str(script), "--project-root", str(target), *args],
                          capture_output=True, text=True, encoding="utf-8", errors="replace")
    try:
        return proc.returncode, json.loads(proc.stdout)
    except json.JSONDecodeError:
        return proc.returncode, {"error": proc.stderr.strip() or f"entries.mjs 退出 {proc.returncode}、无输出"}


def compose_extension_files(
    source: Path,
    *,
    overlay: Path | None = None,
    identity: tuple[str, str] = ("wallet-sdk-demo", "实例扩展包（story 需求流程 + 三类知识 + 生命周期钩子）"),
) -> tuple[dict[str, bytes], str | None, list[str], Path]:
    """把 `extensions/devops/`（2.0 插件源）或历史 1.1 `base/` 组装成目标文件映射。"""
    source = Path(source).resolve()
    base = package_base_dir(source)
    manifest_file = plugin_manifest_path(source)
    if base is None or manifest_file is None:
        # 兼容旧扁平夹具源
        files = enumerate_source(source)
        manifest = yaml.safe_load((source / "manifest.yaml").read_text(encoding="utf-8")) or {}
        version = str(manifest.get("version")) if manifest.get("version") is not None else None
        skills = [s for s in (manifest.get("provides") or {}).get("skills") or [] if isinstance(s, str)]
        return {rel: (source / rel).read_bytes() for rel in files}, version, skills, source / LEGACY_ENTRIES_SCRIPT

    pkg_text = manifest_file.read_text(encoding="utf-8")
    pkg = yaml.safe_load(pkg_text) or {}
    version = str(pkg.get("version")) if pkg.get("version") is not None else None
    declared_skills = (pkg.get("provides") or {}).get("skills")
    mapped: dict[str, bytes] = {}
    if manifest_file.name == "manifest.yaml":
        # 2.0 插件提供方：映射为 devops/manifest.yaml + devops/base/...（无 1.1 根清单合成）
        if not isinstance(declared_skills, dict):
            raise InputError([f"{manifest_file} 的 provides.skills 必须是 Skill ID 到包内 SKILL.md 的映射"])
        mapped["devops/manifest.yaml"] = manifest_file.read_bytes()
        for rel in enumerate_source(base):
            mapped[f"devops/base/{rel}"] = (base / rel).read_bytes()
        return mapped, version, list(declared_skills), base / "skills/story-adaptation/scripts/entries.mjs"

    skills = [s for s in declared_skills or [] if isinstance(s, str)]
    for rel in enumerate_source(base):
        mapped[f"base/{rel}"] = (base / rel).read_bytes()

    ov = Path(overlay).resolve() if overlay is not None else (DEMO_OVERLAY if DEMO_OVERLAY.is_dir() else None)
    # 源内自带非 base 文件（如测试改写的根 manifest/knowledge）优先，其余从 demo overlay 补齐
    if source != base:
        base_prefix = f"{base.relative_to(source).as_posix()}/"
        for rel in enumerate_source(source):
            if not rel.startswith(base_prefix):
                mapped[rel] = (source / rel).read_bytes()
    if ov and ov.is_dir():
        for rel in enumerate_source(ov):
            if rel not in mapped:
                mapped[rel] = (ov / rel).read_bytes()

    if "manifest.yaml" not in mapped:
        knowledge_items = sorted(p for p in mapped if p.startswith("knowledge/") and p.endswith(".md"))
        mapped["manifest.yaml"] = compose_root_manifest(
            pkg_text, name=identity[0], description=identity[1], knowledge_items=knowledge_items
        ).encode("utf-8")
    return mapped, version, skills, base / "skills/story-adaptation/scripts/entries.mjs"


def _plan(source: Path, target: Path, *, overlay: Path | None = None) -> tuple[list[tuple[str, bytes]], str | None, list[str], str]:
    problems: list[str] = []
    if not source.is_dir() or not target.is_dir():
        raise InputError([f"扩展源或目标不是目录：{source} / {target}"])
    mapped: dict[str, bytes] = {}
    version, skills, entries_script = None, [], source / BASE_ENTRIES_SCRIPT
    try:
        mapped, version, skills, entries_script = compose_extension_files(source, overlay=overlay)
    except (InputError, OSError, yaml.YAMLError) as exc:
        problems += exc.problems if isinstance(exc, InputError) else [f"扩展源读不出：{exc}"]
    writes = [(f"{EXTENSION_DIR}/{rel}", data) for rel, data in sorted(mapped.items())]
    installed_entries_rel = BASE_ENTRIES_SCRIPT if f"base/skills/story-adaptation/scripts/entries.mjs" in mapped else LEGACY_ENTRIES_SCRIPT
    if not problems:
        with tempfile.TemporaryDirectory(prefix="story-stage-") as tmp:
            stage = Path(tmp)
            for rel, data in mapped.items():
                dst = stage / rel
                dst.parent.mkdir(parents=True, exist_ok=True)
                dst.write_bytes(data)
            code, plan = _entries(entries_script, target, "--action", "plan", "--skills", ",".join(skills),
                                  "--candidate", str(stage))
        if "error" in plan:
            problems.append(f"宿主入口核不了：{plan['error']}")
        problems += plan.get("problems", [])
        problems += [f"宿主入口冲突：{c}" for c in plan.get("conflicts", [])]
        retire = plan.get("retire", [])
    else:
        retire = []
    if problems:
        raise InputError(problems)
    return writes, version, retire, installed_entries_rel


def _install_plugin(source: Path, target: Path, manifest: Path, *, dry_run: bool) -> InstallResult:
    """从同一发行件走 Framework 的原生校验和安装入口。"""
    version = str(yaml.safe_load(manifest.read_text(encoding="utf-8"))["version"])
    framework = target / "framework"
    harness = framework / "harness"
    node = ["node", "-r", str(harness / "node_modules/ts-node/register/transpile-only")]
    run_args = dict(cwd=harness, capture_output=True, text=True, encoding="utf-8", errors="replace")
    install_root = target / ".extension-install"
    install_source = install_root / "devops"
    if install_root.is_symlink() or install_root.is_junction() or install_source.is_symlink() or install_source.is_junction():
        raise InputError([f"安装来源不得经过链接或重解析点：{install_source}"])
    if not dry_run:
        install_root.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="story-plugin-", dir=None if dry_run else install_root) as tmp:
        staged_source = Path(tmp) / "devops"
        files = pack_external_base(source, staged_source)
        planned = [f"install devops/{rel}" for rel in files]
        if install_source.exists() and (
            not install_source.is_dir() or enumerate_source(install_source) != sorted(files)
            or {path.relative_to(install_source).as_posix() for path in install_source.rglob("*") if path.is_file()} != set(files)
            or any((install_source / file).read_bytes() != (staged_source / file).read_bytes() for file in files)
        ):
            raise InputError([f"已有不同的安装来源，保留原件：{install_source}"])
        published = not dry_run and not install_source.exists()
        if published:
            staged_source.rename(install_source)
        native_source = install_source if install_source.exists() else staged_source
        try:
            preflight = subprocess.run(
                node + ["-e", "const [projectRoot, frameworkRoot, source] = process.argv.slice(1); "
                        "require('./scripts/utils/extension-lifecycle.ts').preflightExtensionInstall({projectRoot, frameworkRoot, source});",
                        "--", str(target), str(framework), str(native_source)], **run_args,
            )
            if preflight.returncode:
                problem = preflight.stderr.strip() or f"extension preflight 退出 {preflight.returncode}"
                return InstallResult("preflight_failed", version, str(target), planned, problems=[problem])
            if dry_run:
                return InstallResult("planned", version, str(target), planned)
            proc = subprocess.run(
                node + ["scripts/extension.ts", "install", "--project-root", str(target), "--source", str(native_source), "--json"],
                **run_args,
            )
        finally:
            if published:
                install_source.rename(staged_source)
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
    status = "write_failed" if problems else "installed"
    return InstallResult(status, version, str(target), planned, completed, problems=problems, install_receipt=data)


def _evaluate_live_adapt_state(live_status: dict, plugin_version: str) -> dict:
    """从已装 adapt-scan.mjs --status 真实输出判定当前业务适配完成态或具体待办项。"""
    tgt = live_status.get("target") or {}
    know = live_status.get("knowledge") or {}
    review = know.get("review") or {}
    adapters = tgt.get("adapters") or {}
    items = live_status.get("items") or {}
    pending_k = list(live_status.get("pending_knowledge_registration") or [])
    conflicts_k = list(live_status.get("knowledge_migration_conflicts") or [])
    know_status = str(know.get("status") or "unknown")
    know_digest = know.get("digest")
    review_status = str(review.get("status") or "missing")
    review_source = str(review.get("source") or "none")
    adapters_status = str(adapters.get("status") or "missing")
    adapted_for = tgt.get("adapted_for")
    persisted_digest = tgt.get("reviewed_knowledge_digest")
    pending_reasons: list[str] = []
    next_actions: list[str] = []
    if know_status != "PASS":
        pending_reasons.append(f"knowledge_check:{know_status}")
        next_actions.append("补齐或修正 devops/knowledge/ 私有知识清单与知识正文并重跑 --check")
    if conflicts_k:
        pending_reasons.append(f"knowledge_migration_conflicts:{len(conflicts_k)}")
        next_actions.append("先解决外层旧知识与 devops/knowledge 的冲突项")
    if pending_k:
        pending_reasons.append(f"pending_knowledge_registration:{len(pending_k)}")
        next_actions.append("登记或显式停用待迁旧知识，再重新独立审查")
    if review_status != "valid":
        pending_reasons.append(f"knowledge_review:{review_status}")
        next_actions.append("按 story-adaptation/reference/knowledge-review.md 完成独立知识审查并落盘 devops/.adapt/knowledge-review.md")
    if adapters_status not in ("ok", "present", "ready", "stand_in"):
        pending_reasons.append(f"adapters:{adapters_status}")
        next_actions.append("补齐 devops/adapters/scripts/{story.js,token.js} 环境对接脚本")
    if adapted_for != plugin_version:
        pending_reasons.append(f"adapted_for:{adapted_for}!={plugin_version}")
        next_actions.append("完成知识审查与对接核验后执行 adapt-scan.mjs --mark-adapted 写入当前版本游标与持久摘要")
    elif know_digest and persisted_digest != know_digest:
        pending_reasons.append(f"reviewed_knowledge_digest:{persisted_digest}!={know_digest}")
        next_actions.append("完成当前知识独立审查后执行 adapt-scan.mjs --mark-adapted 更新 reviewed_knowledge_digest")
    if any(items.values()):
        pending_reasons.append("pending_upgrade_topics")
        next_actions.append("核对晚于当前游标的升级演进主题")
    if not pending_reasons:
        readiness = "already_adapted"
        label = "已就绪（当前版本已适配且无待办）"
    elif know_status != "PASS" or pending_k:
        readiness = "needs_initial_or_migration"
        label = "需建档/迁移知识并完成独立审查"
    else:
        readiness = "needs_review_or_adapters"
        label = "待独立知识审查/对接核验或记录游标"
    return {
        "complete": not pending_reasons,
        "readiness": readiness,
        "readiness_label": label,
        "knowledge_status": know_status,
        "knowledge_digest": know_digest,
        "knowledge_files_count": len(know.get("files") or []),
        "review_status": review_status,
        "review_source": review_source,
        "reviewed_knowledge_digest": persisted_digest,
        "adapters_status": adapters_status,
        "adapted_for": adapted_for,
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
        f"[publish] DevOps 插件 {prompt_payload['plugin_id']}@{prompt_payload['plugin_version']} 已安装并启用；"
        f"当前实时状态：{prompt_payload['readiness_label']}（知识={prompt_payload['live_knowledge_status']}，"
        f"独审={prompt_payload['live_review_status']}，对接={prompt_payload['live_adapters_status']}，"
        f"游标={prompt_payload['live_adapted_for']}，待登记={len(prompt_payload['pending_knowledge_registration'])}）{bridge_note}\n"
        f"[publish] 是否现在进入 Story 适配（{prompt_payload['adapt_skill_id']}）？输入 now（现在适配） / later（稍后） / cancel（取消）："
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
    skill_id: str = "story-adaptation",
    expected_version: str | None = None,
    stdin=None,
    stderr=None,
) -> dict:
    """维护者可控前台安装后提示与选择消费入口（S37/S39）：
    严格校验本次新鲜 install --json 回执、目标工程身份、host 登记、版本、启用态与 prepare-adapt 步骤输出，
    在展示选择前实时重跑已装 adapt-scan.mjs --status；
    支持真实交互终端（stderr 提示 + stdin 读取）与回调；
    later/取消/非交互零业务写；now 调用原生 prepare-skill 与已装 --apply，并以事后实时 --status 判定完成或待续。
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
    if not inst or inst.get("state") != "enabled" or inst.get("pendingUpgrade") or not outcome or outcome.get("state") != "enabled":
        return {
            "status": "not_enabled",
            "plugin_id": plugin_id,
            "prompted": False,
            "choice": None,
            "prepare_skill_called": False,
            "apply_called": False,
            "bridge_drifted": bridge_drifted,
            "reason": (inst or {}).get("pendingUpgrade") or f"{plugin_id} 未处于本次已启用状态",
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

    act_steps = ((outcome.get("activation") or {}).get("steps") or [])
    prep_step = next((s for s in act_steps if s.get("id") == "prepare-adapt"), None)
    prep_outputs = [str(x).replace("\\", "/").rstrip("/") for x in ((prep_step or {}).get("outputs") or [])]
    if prep_step is None or prep_step.get("status") not in ("applied", "ready") or ".adapt" not in prep_outputs:
        return {
            "status": "prepare_not_ready",
            "plugin_id": plugin_id,
            "prompted": False,
            "choice": None,
            "prepare_skill_called": False,
            "apply_called": False,
            "bridge_drifted": bridge_drifted,
            "prepare_step": prep_step,
            "reason": "本次安装回执缺少就绪的 prepare-adapt 步骤或 .adapt 目录输出声明",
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
    if not host_enabled or not host_entry.get("source") or str(plug_doc.get("version") or "") != inst_version:
        return {
            "status": "installed_identity_mismatch",
            "plugin_id": plugin_id,
            "prompted": False,
            "choice": None,
            "prepare_skill_called": False,
            "apply_called": False,
            "bridge_drifted": bridge_drifted,
            "reason": f"host/plugin 实际登记与回执版本 {inst_version} 不一致",
        }

    input_file = plugin_root / ".adapt" / "install-input.json"
    if not input_file.is_file():
        return {
            "status": "missing_install_input",
            "plugin_id": plugin_id,
            "prompted": False,
            "choice": None,
            "prepare_skill_called": False,
            "apply_called": False,
            "bridge_drifted": bridge_drifted,
        }
    try:
        install_input = json.loads(input_file.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return {
            "status": "invalid_install_input",
            "plugin_id": plugin_id,
            "prompted": False,
            "choice": None,
            "prepare_skill_called": False,
            "apply_called": False,
            "bridge_drifted": bridge_drifted,
            "reason": str(exc),
        }
    ext_rel_norm = ext_rel.replace("\\", "/").strip("/")
    expected_refs = {
        "host_manifest": f"{ext_rel_norm}/manifest.yaml",
        "plugin_manifest": f"{ext_rel_norm}/{plugin_id}/manifest.yaml",
        "knowledge_manifest": f"{ext_rel_norm}/{plugin_id}/knowledge/manifest.yaml",
        "knowledge_review": f"{ext_rel_norm}/{plugin_id}/.adapt/knowledge-review.md",
    }
    ev_refs = install_input.get("evidence_refs") if isinstance(install_input, dict) else None
    refs_ok = (
        isinstance(ev_refs, dict)
        and all(str(ev_refs.get(k) or "").replace("\\", "/") == v for k, v in expected_refs.items())
    )
    if (
        not isinstance(install_input, dict)
        or str(install_input.get("plugin_id") or "") != plugin_id
        or str(install_input.get("plugin_version") or "") != inst_version
        or str(install_input.get("adapt_skill_id") or "") != skill_id
        or not refs_ok
    ):
        return {
            "status": "install_input_identity_mismatch",
            "plugin_id": plugin_id,
            "prompted": False,
            "choice": None,
            "prepare_skill_called": False,
            "apply_called": False,
            "bridge_drifted": bridge_drifted,
            "reason": (
                f".adapt/install-input.json 身份与本实例不匹配"
                f"（plugin_id={install_input.get('plugin_id') if isinstance(install_input, dict) else None}, "
                f"plugin_version={install_input.get('plugin_version') if isinstance(install_input, dict) else None}, "
                f"adapt_skill_id={install_input.get('adapt_skill_id') if isinstance(install_input, dict) else None}, "
                f"refs_ok={refs_ok}）"
            ),
        }

    scan_js = plugin_root / "base" / "skills" / "story-adaptation" / "scripts" / "adapt-scan.mjs"
    st_proc = subprocess.run(
        ["node", str(scan_js), "--status", "--target", str(target)],
        cwd=str(target), capture_output=True, text=True, encoding="utf-8", errors="replace", check=False,
    )
    try:
        live_status = json.loads(st_proc.stdout) if st_proc.stdout.strip().startswith("{") else None
    except ValueError:
        live_status = None
    biz_manifest_exists = (plugin_root / "knowledge" / "manifest.yaml").is_file()
    live_know_fail_with_manifest = biz_manifest_exists and ((live_status or {}).get("knowledge") or {}).get("status") != "PASS"
    live_conflicts = list((live_status or {}).get("knowledge_migration_conflicts") or []) if isinstance(live_status, dict) else []
    if (
        st_proc.returncode not in (0, 1)
        or not isinstance(live_status, dict)
        or live_status.get("mode") != "status"
        or live_status.get("error")
        or live_know_fail_with_manifest
        or live_conflicts
    ):
        return {
            "status": "live_status_failed",
            "plugin_id": plugin_id,
            "prompted": False,
            "choice": None,
            "prepare_skill_called": False,
            "apply_called": False,
            "bridge_drifted": bridge_drifted,
            "live_status_returncode": st_proc.returncode,
            "live_status_error": (
                (live_status or {}).get("error")
                or (f"既有业务知识清单异常：{((live_status or {}).get('knowledge') or {}).get('problems')}" if live_know_fail_with_manifest else None)
                or (f"待迁知识冲突：{live_conflicts}" if live_conflicts else None)
                or st_proc.stderr.strip()
                or st_proc.stdout.strip()
            ),
        }

    live_before_eval = _evaluate_live_adapt_state(live_status, inst_version)
    prompt_payload = {
        "plugin_id": plugin_id,
        "plugin_version": inst_version,
        "adapt_skill_id": skill_id,
        "knowledge_state": install_input.get("knowledge_state"),
        "install_snapshot_needs_adapt": bool(install_input.get("needs_adapt")),
        "needs_adapt": not live_before_eval["complete"],
        "readiness": live_before_eval["readiness"],
        "readiness_label": live_before_eval["readiness_label"],
        "live_knowledge_status": live_before_eval["knowledge_status"],
        "live_review_status": live_before_eval["review_status"],
        "live_review_source": live_before_eval["review_source"],
        "live_reviewed_knowledge_digest": live_before_eval["reviewed_knowledge_digest"],
        "live_adapters_status": live_before_eval["adapters_status"],
        "live_adapted_for": live_before_eval["adapted_for"],
        "pending_knowledge_registration": list(live_before_eval["pending_knowledge_registration"]),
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
            "next_actions": ["已保留已装 devops 插件，零业务写入；后续随时执行 /story adapt 继续"],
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
    live_after_eval = _evaluate_live_adapt_state(live_after, inst_version)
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
        "live_after_eval": live_after_eval,
        "live_status_after": live_after,
        "pending_reasons": live_after_eval["pending_reasons"],
        "next_actions": live_after_eval["next_actions"],
        "bridge_drifted": bridge_drifted,
    }


def install_extension(source: Path, target: Path, *, overlay: Path | None = None, dry_run: bool = False) -> InstallResult:
    """安装插件发行包，或用原安装流程装配历史夹具。"""
    source, target = Path(source).resolve(), Path(target).resolve()
    try:
        manifest = plugin_manifest_path(source)
        if manifest is not None and manifest.name == "manifest.yaml":
            if overlay is not None:
                raise InputError(["2.0 插件通过 Framework 原生安装，业务知识与 adapters 由目标工程维护，不能从 overlay 导入"])
            return _install_plugin(source, target, manifest, dry_run=dry_run)
        writes, version, retire, entries_rel = _plan(source, target, overlay=overlay)
    except InputError as exc:
        return InstallResult("preflight_failed", None, str(target), problems=exc.problems)
    except (OSError, yaml.YAMLError) as exc:
        return InstallResult("preflight_failed", None, str(target), problems=[str(exc)])
    planned = [f"replace {EXTENSION_DIR}/", *(rel for rel, _ in writes),
               *(f"retire {rel}" for rel in retire), "materialize host entries"]
    if dry_run:
        return InstallResult("planned", version, str(target), planned=planned)
    completed: list[str] = []
    try:
        if (target / EXTENSION_DIR).exists():
            shutil.rmtree(target / EXTENSION_DIR)
    except OSError as exc:
        return InstallResult("write_failed", version, str(target), planned, completed,
                             [f"{EXTENSION_DIR}/"], [f"删除旧的 {EXTENSION_DIR} 失败：{exc}"])
    completed.append(f"{EXTENSION_DIR}/")
    for rel, data in writes:
        dst = target / rel
        try:
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_bytes(data)
        except OSError as exc:
            return InstallResult("write_failed", version, str(target), planned, completed,
                                 [rel], [f"写 {rel} 失败：{exc}"])
        completed.append(rel)
    code, result = _entries(target / EXTENSION_DIR / entries_rel, target,
                            "--action", "materialize", "--retire", ",".join(retire))
    completed += result.get("written", []) + [f"remove {rel}" for rel in result.get("removed", [])]
    problems = ([result["error"]] if "error" in result else []) + result.get("problems", [])
    if code != 0 or problems:
        return InstallResult("write_failed", version, str(target), planned, completed,
                             ["materialize host entries"], problems, result.get("warnings", []))
    return InstallResult("installed", version, str(target), planned, completed, warnings=result.get("warnings", []))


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
                                   dry_run=args.dry_run)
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
    for problem in result.problems:
        print(f"[publish] {problem}", file=sys.stderr)
    print(json.dumps(asdict(result), ensure_ascii=False, indent=1))
    return {"planned": 0, "installed": 0, "preflight_failed": 2}.get(result.status, 1)


if __name__ == "__main__":
    sys.exit(main())
