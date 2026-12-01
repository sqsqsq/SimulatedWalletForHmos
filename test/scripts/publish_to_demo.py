"""把一份 Story Extension 源装进消费工程：测试装一次性 template，发布时装 demo。

    python test/scripts/publish_to_demo.py --source <扩展源码目录> --target <消费工程目录> [--dry-run]

2.0.6 目录布局：`extensions/base/` 为外网交付机制包（含 `package-manifest.yaml` 与通用机制，不含业务成品样例或 `base/.gitignore`），
测试用 demo 示范知识与替身 adapters 位于 `test/fixtures/demo-extension/`（不进外网 `base/` 包）。
消费工程安装后形成：
  doc/extensions/base/              通用机制包
  doc/extensions/knowledge/         业务/demo 知识（来自 overlay 或源内已有目录）
  doc/extensions/adapters/scripts/  业务/demo 需求系统对接脚本（story.js、token.js 及同组模块）
  doc/extensions/adapters/skills/   业务/demo 可选环境技能（如 feedback/SKILL.md）
  doc/extensions/adaptation.yaml    目标适配状态
  doc/extensions/manifest.yaml      运行时唯一清单（由 base/package-manifest.yaml + 身份 + 业务知识合成）

宿主入口由 `base/skills/story-adaptation/scripts/entries.mjs`（亦挂接 framework-init 的 docs.post_check）按
`base/package-manifest.yaml > provides.skills` 调 Framework 原生桥生成器物化。

2.0 插件源经 `.extension-install/devops` 进入 Framework 原生 install，目标插件、业务知识和 adapters 由各自所有者维护。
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
    node = ["node", "-r", str(harness / "node_modules/ts-node/register")]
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
    return InstallResult(status, version, str(target), planned, completed, problems=problems)


def run_post_install_adapt_prompt(
    install_receipt: dict,
    target: Path,
    *,
    choice_provider,
    plugin_id: str = "devops",
    skill_id: str = "story-adaptation",
) -> dict:
    """可控前台安装后提示与选择消费入口（S37 17:27 口径）：
    从真实 extension.ts install --json 回执识别本次已启用实例与 prepare-adapt 输出、
    重查已装 adapt-scan.mjs --status、向用户展示「现在适配 / 稍后」选择；
    仅当用户选择 now 时在同一会话调用 extension.ts prepare-skill 并执行已装 --apply，
    选择 later 时保留已装插件且零业务写入；桥漂移候选单列，不与业务 adapt 混为一谈。
    """
    target = Path(target).resolve()
    inspection = install_receipt.get("inspection") or {}
    mutation = install_receipt.get("mutation") or {}
    inst = next((x for x in inspection.get("installations") or [] if x.get("ability") == plugin_id), None)
    outcome = next((x for x in mutation.get("outcomes") or [] if x.get("ability") == plugin_id), None)
    bridge_drifted = [
        f for f in inspection.get("findings") or []
        if f.get("ability") == plugin_id and str(f.get("code") or "").startswith("extension_bridge_")
    ]
    if not inst or inst.get("state") != "enabled" or inst.get("pendingUpgrade"):
        return {
            "status": "not_enabled",
            "plugin_id": plugin_id,
            "prompted": False,
            "choice": None,
            "prepare_skill_called": False,
            "apply_called": False,
            "bridge_drifted": bridge_drifted,
            "reason": (inst or {}).get("pendingUpgrade") or f"{plugin_id} 未处于 enabled 状态",
        }
    act_steps = ((outcome or {}).get("activation") or {}).get("steps") or []
    prep_step = next((s for s in act_steps if s.get("id") == "prepare-adapt"), None)
    prep_status = (prep_step or {}).get("status")
    if prep_step is not None and prep_status not in ("applied", "ready"):
        return {
            "status": "prepare_not_ready",
            "plugin_id": plugin_id,
            "prompted": False,
            "choice": None,
            "prepare_skill_called": False,
            "apply_called": False,
            "bridge_drifted": bridge_drifted,
            "prepare_step": prep_step,
        }

    cfg = json.loads((target / "framework.config.json").read_text(encoding="utf-8"))
    ext_rel = (cfg.get("paths") or {}).get("extension_dir") or EXTENSION_DIR
    plugin_root = target / Path(*ext_rel.split("/")) / plugin_id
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
    install_input = json.loads(input_file.read_text(encoding="utf-8"))
    scan_js = plugin_root / "base" / "skills" / "story-adaptation" / "scripts" / "adapt-scan.mjs"
    st_proc = subprocess.run(
        ["node", str(scan_js), "--status", "--target", str(target)],
        cwd=str(target), capture_output=True, text=True, encoding="utf-8", errors="replace", check=False,
    )
    live_status = json.loads(st_proc.stdout) if st_proc.stdout.strip().startswith("{") else {"raw": st_proc.stdout}

    prompt_payload = {
        "plugin_id": plugin_id,
        "plugin_version": install_input.get("plugin_version"),
        "adapt_skill_id": install_input.get("adapt_skill_id") or skill_id,
        "knowledge_state": install_input.get("knowledge_state"),
        "needs_adapt": bool(install_input.get("needs_adapt")),
        "live_adapted_for": (live_status.get("target") or {}).get("adapted_for"),
        "pending_knowledge_registration": install_input.get("pending_knowledge_registration") or [],
        "options": ["now", "later"],
        "bridge_drifted_count": len(bridge_drifted),
    }
    choice = str(choice_provider(prompt_payload) or "").strip().lower()
    if choice not in ("now", "later"):
        return {
            "status": "invalid_choice",
            "plugin_id": plugin_id,
            "prompted": True,
            "prompt": prompt_payload,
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
            "prompt": prompt_payload,
            "choice": "later",
            "prepare_skill_called": False,
            "apply_called": False,
            "bridge_drifted": bridge_drifted,
        }

    harness = target / "framework" / "harness"
    node_ts = ["node", "-r", str(harness / "node_modules/ts-node/register")]
    ps_proc = subprocess.run(
        node_ts + ["scripts/extension.ts", "prepare-skill", "--plugin", plugin_id,
                   "--skill", prompt_payload["adapt_skill_id"], "--project-root", str(target), "--json"],
        cwd=str(harness), capture_output=True, text=True, encoding="utf-8", errors="replace", check=False,
    )
    ps_data = json.loads(ps_proc.stdout) if ps_proc.stdout.strip().startswith("{") else {"raw": ps_proc.stdout}
    skill_path_str = str(ps_data.get("path") or (ps_data.get("skill") or {}).get("path") or "")
    skill_abs = (target / Path(*skill_path_str.replace("\\", "/").split("/"))) if skill_path_str and not Path(skill_path_str).is_absolute() else (Path(skill_path_str) if skill_path_str else None)
    if ps_proc.returncode != 0 or skill_abs is None or not skill_abs.is_file():
        return {
            "status": "prepare_skill_failed",
            "plugin_id": plugin_id,
            "prompted": True,
            "prompt": prompt_payload,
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
    live_after = json.loads(st_after_proc.stdout) if st_after_proc.stdout.strip().startswith("{") else {"raw": st_after_proc.stdout}
    return {
        "status": "continued_in_session" if apply_proc.returncode == 0 else "adapt_pending_followup",
        "plugin_id": plugin_id,
        "prompted": True,
        "prompt": prompt_payload,
        "choice": "now",
        "prepare_skill_called": True,
        "prepare_skill_path": skill_path_str,
        "skill_head": skill_head,
        "apply_called": True,
        "apply_returncode": apply_proc.returncode,
        "apply_stdout_tail": apply_proc.stdout.splitlines()[-5:],
        "live_status_after": live_after,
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
    except (InputError, OSError, yaml.YAMLError) as exc:
        problems = exc.problems if isinstance(exc, InputError) else [f"扩展源读不出：{exc}"]
        result = InstallResult("preflight_failed", None, str(target), problems=problems)
    for problem in result.problems:
        print(f"[publish] {problem}", file=sys.stderr)
    print(json.dumps(asdict(result), ensure_ascii=False, indent=1))
    return {"planned": 0, "installed": 0, "preflight_failed": 2}.get(result.status, 1)


if __name__ == "__main__":
    sys.exit(main())
