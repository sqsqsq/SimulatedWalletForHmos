"""组出 DevOps 插件包，或把插件包装进消费工程：维护者发布 CLI 与测试装配共用入口。

    组包：python test/scripts/publish_to_demo.py --source <开发源或基础包> --pack-out <输出目录> [--enterprise <企业目录>]
    安装：python test/scripts/publish_to_demo.py --source <开发源或已组好的包> --target <消费工程目录> [--dry-run]

基础包是 `manifest.yaml` + `base/`；给 `--enterprise` 时组完整包：再带企业目录的 `adapters/`，清单合入同目录的
`enterprise.yaml`（只许 `version`、`bindings`、`indexes`）。输出 `devops-<版本>/` 与包外记录 `devops-<版本>.release.json`。

安装经 `.extension-install/devops` 进入 Framework 原生 `extension.ts install`；消费工程安装后形成：
  doc/extensions/manifest.yaml                       Framework 宿主根清单（schema_version: "2.0", kind: host）
  doc/extensions/devops/manifest.yaml                受管插件清单（对外仅公布顶层 /story 入口）
  doc/extensions/devops/base/                        受管通用机制包
  doc/extensions/devops/knowledge/manifest.yaml      目标自有业务知识登记、adapted_for 游标与 reviewed_knowledge_digest
  doc/extensions/devops/adapters/                    完整包随包受管的企业对接（基础包没有这一层）
  doc/extensions/devops/.adapt/                      本机临时工作目录（仅显式 /story adapt 写入时按需创建并自带 .gitignore=*，不入 Git）

宿主入口由 Framework 原生桥生成器按 `devops/manifest.yaml > provides.skills`（仅 `story`）物化与核验；
安装完成后本入口基于本次新鲜 `install --json` 回执向维护者提供交互/管道选择（`now` / `later` / `cancel`）：
选 `later`/取消/无可验证选择时零业务且零 `.adapt/` 写入；仅选 `now` 时才调原生 `prepare-skill --skill story`、实时 `--status` 与 `--apply`。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from dataclasses import asdict, dataclass, field
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
PLUGIN_NAME = "devops"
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

#: 企业目录里的清单片段：只供组包，不随包交付；只许这三个键
ENTERPRISE_FILE = "enterprise.yaml"
FRAGMENT_KEYS = frozenset({"version", "bindings", "indexes"})
#: 知识索引归哪个绑定：片段的 `indexes` 排在它原有索引之前
INDEX_BINDING = "project-knowledge-entry"
#: 完整包必须带齐的企业件。企业没有知识也要写 `entries: []`，这样「合法空」和「缺件」才分得开
ENTERPRISE_SCRIPT = "adapters/scripts/story.js"
ENTERPRISE_CATALOG = "adapters/knowledge/manifest.yaml"
POLICY_BINDING = "story-policy"
VERSION_RE = re.compile(r"\d+(?:\.\d+)+(?:-rc\.\d+)?")
#: 包里任何位置都不许出现的目录、文件与私有件（按名字认；写进正文的凭据与测试答案仍要逐文件审读）
FORBIDDEN_DIRS = frozenset({".adapt", "examples", "host-read", "golden", "cases", "fixtures"})
REVIEW_GUIDE = "base/skills/story-adaptation/reference/knowledge-review.md"     # 审查做法的说明页，与审查报告同名
FORBIDDEN_FILES = ("knowledge-review.md", ".gitignore", "package-manifest.yaml", "release.json", ENTERPRISE_FILE)
PRIVATE_FILE_RE = re.compile(r"(?:^\.env.*|^credentials.*|.*\.local\..*|.*\.(?:pem|key))$", re.I)
TEMP_FILE_RE = re.compile(r"(?:.*\.(?:tmp|bak|orig|rej|swp)|.*~|^\.DS_Store|^Thumbs\.db)$", re.I)


@dataclass
class InstallResult:
    status: str
    source_version: str | None
    target: str
    planned: list[str] = field(default_factory=list)
    #: `installed` 只表示已装。写了什么、保留了哪些人工改过的入口、装后实际能不能用分三栏，互不推断
    written: list[str] = field(default_factory=list)
    retained: list[str] = field(default_factory=list)
    effective: dict | None = None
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


def package_digest(root: Path, rels: list[str]) -> str:
    """包内容摘要：按相对路径排序，合并「路径 + 文件 SHA-256」。"""
    digest = hashlib.sha256()
    for rel in sorted(rels):
        digest.update(f"{rel}\0{hashlib.sha256((root / rel).read_bytes()).hexdigest()}\n".encode())
    return f"sha256:{digest.hexdigest()}"


def _load_mapping(path: Path) -> dict:
    doc = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(doc, dict):
        raise InputError([f"根节点不是 YAML 映射：{path}"])
    return doc


def _package_refs(manifest: dict) -> tuple[list[tuple[str, str]], list[tuple[str, dict]]]:
    """清单要求随包的文件（谁声明、相对路径）与各绑定的索引条目。"""
    refs = [(f"provides.skills.{k}", v) for k, v in ((manifest.get("provides") or {}).get("skills") or {}).items()]
    indexes: list[tuple[str, dict]] = []
    for key, binding in (manifest.get("bindings") or {}).items():
        refs += [(f"{key}.{name}", binding[name]) for name in ("ref", "describe") if binding.get(name)]
        for name in ("description_inputs", "validation_inputs"):
            refs += [(f"{key}.{name}", rel) for rel in binding.get(name) or []]
        indexes += [(key, item) for item in binding.get("indexes") or []]
    return refs, indexes


def _verify_enterprise_layer(root: Path, present: set[str], refs: list[tuple[str, object]], manifest: dict) -> list[str]:
    """完整包的企业层是否齐全：识别脚本能安静加载、政策绑定指向企业脚本、知识清单在场且格式合法。"""
    problems: list[str] = []
    if not any(isinstance(rel, str) and rel.startswith("adapters/") for _, rel in refs):
        problems.append("完整包清单没有任何绑定或索引指向 adapters/：装上后认不出企业层")
    policy = (manifest.get("bindings") or {}).get(POLICY_BINDING) or {}
    if not str(policy.get("ref") or "").startswith("adapters/"):
        problems.append(f"完整包缺企业政策绑定 {POLICY_BINDING}（ref 须指向 adapters/ 内的脚本）")
    if ENTERPRISE_CATALOG not in present:
        problems.append(f"完整包缺企业知识清单 {ENTERPRISE_CATALOG}：没有企业知识也要写 entries: []")
    else:
        doc = _load_mapping(root / ENTERPRISE_CATALOG)
        entries = doc.get("entries")
        if set(doc) != {"entries"} or not isinstance(entries, list) or not all(
                isinstance(e, dict) and isinstance(e.get("path"), str) and isinstance(e.get("enabled"), bool) for e in entries):
            problems.append(f"{ENTERPRISE_CATALOG} 只许 entries，每项须为 {{path, enabled}}")
        else:
            problems += [f"企业知识清单登记的启用原件不在包内：adapters/knowledge/{e['path']}"
                         for e in entries if e["enabled"] and f"adapters/knowledge/{e['path']}" not in present]
    if ENTERPRISE_SCRIPT not in present:
        problems.append(f"完整包缺企业识别脚本 {ENTERPRISE_SCRIPT}")
        return problems
    # 安装后每次认单号都会加载它：加载本身有输出或退出进程，会打断正在办的命令
    probe = "const m = require(process.argv[1]); process.stdout.write(`identify:${typeof m?.identify}`);"
    try:
        proc = subprocess.run(["node", "-e", probe, str((root / ENTERPRISE_SCRIPT).resolve())], cwd=root,
                              capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30)
        if proc.returncode or proc.stdout != "identify:function" or proc.stderr:
            problems.append(f"{ENTERPRISE_SCRIPT} 须能安静加载并导出 identify()：退出码 {proc.returncode}，"
                            f"输出 {(proc.stdout + proc.stderr).strip()[:200]!r}")
    except subprocess.TimeoutExpired:
        problems.append(f"{ENTERPRISE_SCRIPT} 加载后不退出：加载时不应启动任务或等待输入")
    return problems


def verify_package(root: Path, *, enterprise: bool) -> list[str]:
    """核一份组好的包并返回文件清单：边界、清单引用与私有件。不合格抛 `InputError`，列全部问题。"""
    files = enumerate_source(root)
    manifest = _load_mapping(root / "manifest.yaml")
    problems: list[str] = []
    allowed = {"manifest.yaml", "base", "adapters"} if enterprise else {"manifest.yaml", "base"}
    for child in sorted(root.iterdir()):
        if child.name not in allowed and not _excluded((child.name,), child.is_dir()):
            problems.append(f"包根只许 {'、'.join(sorted(allowed))}：多出 {child.name}")
    for rel in files:
        parts = rel.split("/")
        name = parts[-1]
        if FORBIDDEN_DIRS & set(parts[:-1]) or (parts[0] == "base" and parts[1] in ("knowledge", "adapters")):
            problems.append(f"包里不应有项目资产、测试材料或本机过程件：{rel}")
        elif (name in FORBIDDEN_FILES and rel != REVIEW_GUIDE) or TEMP_FILE_RE.match(name):
            problems.append(f"包里不应有过程件或已退出的文件：{rel}")
        elif PRIVATE_FILE_RE.match(name):
            problems.append(f"包里不应有凭据或私有配置：{rel}")
    present = set(files)
    refs, indexes = _package_refs(manifest)
    for owner, item in indexes:
        rel = item.get("path") if isinstance(item, dict) else None
        if not isinstance(rel, str):
            problems.append(f"{owner} 的索引没有 path：{item}")
        elif rel.startswith("knowledge/"):
            if item.get("optional") is not True:
                problems.append(f"{owner} 的项目索引 {rel} 由宿主适配后产生，须写 optional: true")
        elif item.get("optional") is not True or rel.startswith("adapters/"):
            refs.append((f"{owner}.indexes", rel))
    for owner, rel in refs:
        if not isinstance(rel, str):
            problems.append(f"{owner} 不是包内相对路径：{rel}")
        elif rel.startswith("adapters/") and not enterprise:
            problems.append(f"基础包不能引用企业文件：{owner} → {rel}")
        elif rel not in present:
            problems.append(f"清单要求随包的文件不在包内：{owner} → {rel}")
    for key, binding in (manifest.get("bindings") or {}).items():
        # 宿主会判这样的绑定无效，用户装好以后再启用也不行
        if str(binding.get("at")).startswith("story.") or binding.get("at") == "component-design.after_design_completion@1":
            problems.append(f"{key} 用了宿主已退役的时点 {binding['at']}，交付类绑定一律写 request.delivery@1 和 purpose")
        purpose, on = binding.get("purpose"), binding.get("enabled_by_default") is not False
        if purpose in ("check", "external_write") and on:
            problems.append(f"{key} 是 {purpose}，须写 enabled_by_default: false，由用户明确启用")
        elif purpose == "rule" and on and binding.get("required") is not True:
            problems.append(f"{key} 是默认开启的规则，须同时写 required: true")
    if enterprise:
        problems += _verify_enterprise_layer(root, present, refs, manifest)
    if not VERSION_RE.fullmatch(str(manifest.get("version") or "")):
        problems.append(f"版本号不能解析（须为 数字(.数字)+，可带 -rc.N）：{manifest.get('version')}")
    if problems:
        raise InputError(problems)
    return files


def _copy_files(source: Path, dest: Path, rels: list[str]) -> None:
    for rel in rels:
        (dest / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source / rel, dest / rel)


def pack_external_base(source: Path, dest_root: Path) -> list[str]:
    """组基础包：`manifest.yaml` + `base/`。来源夹带企业层或项目资产时停下，不静默丢弃。"""
    source, dest_root = Path(source), Path(dest_root)
    manifest = plugin_manifest_path(source)
    base = package_base_dir(source)
    if manifest is None or base is None:
        raise InputError([f"源缺少 2.0 正式插件清单（kind: plugin）或 base/ 目录（旧 1.x 源已退出）：{source}"])
    root = manifest.parent
    if (root / "adapters").exists():
        raise InputError([f"来源带有企业层 {root / 'adapters'}：组完整包请用 --source <基础包> --enterprise <企业目录>，"
                          "已组好的完整包直接安装"])
    files = verify_package(root, enterprise=False)
    if (dest_root / "base").exists():
        shutil.rmtree(dest_root / "base")
    _copy_files(root, dest_root, files)
    return files


def pack_full(base_pkg: Path, enterprise_dir: Path, out: Path) -> list[str]:
    """组完整包：基础包 + 企业目录的 `adapters/`，清单合入 `enterprise.yaml`。企业目录里的其他内容不读。"""
    enterprise_dir, out = Path(enterprise_dir), Path(out)
    fragment_file, adapters = enterprise_dir / ENTERPRISE_FILE, enterprise_dir / "adapters"
    if not fragment_file.is_file() or not adapters.is_dir():
        raise InputError([f"企业目录须含 {ENTERPRISE_FILE} 与 adapters/：{enterprise_dir}"])
    fragment = _load_mapping(fragment_file)
    adapter_files = [f"adapters/{rel}" for rel in enumerate_source(adapters)]
    base_manifest = plugin_manifest_path(base_pkg)
    if base_manifest is None:
        raise InputError([f"基础包缺少 2.0 正式插件清单（kind: plugin）：{base_pkg}"])
    manifest = _load_mapping(base_manifest)
    bindings = fragment.get("bindings") or {}
    problems = [f"{ENTERPRISE_FILE} 只许 {'、'.join(sorted(FRAGMENT_KEYS))}：多出 {key}"
                for key in sorted(set(fragment) - FRAGMENT_KEYS)]
    problems += [f"企业绑定与基础清单重复，不能改写通用绑定：{key}" for key in bindings if key in manifest["bindings"]]
    if not VERSION_RE.fullmatch(str(fragment.get("version") or "")):
        problems.append(f"企业片段的版本号不能解析：{fragment.get('version')}")
    elif str(fragment["version"]) == str(manifest["version"]):
        problems.append(f"企业片段与基础包同为 {manifest['version']}：两种包必须不同号")
    if fragment.get("indexes") and INDEX_BINDING not in manifest["bindings"]:
        problems.append(f"基础清单没有 {INDEX_BINDING}，企业索引无处合入")
    if problems:
        raise InputError(problems)
    base_files = pack_external_base(base_pkg, out)
    manifest["version"] = str(fragment["version"])
    manifest["bindings"].update(bindings)
    if fragment.get("indexes"):
        entry = manifest["bindings"][INDEX_BINDING]
        entry["indexes"] = [*fragment["indexes"], *(entry.get("indexes") or [])]
    (out / "manifest.yaml").write_text(
        yaml.safe_dump(manifest, allow_unicode=True, sort_keys=False, width=1000), encoding="utf-8", newline="\n")
    if (out / "adapters").exists():
        shutil.rmtree(out / "adapters")
    _copy_files(enterprise_dir, out, adapter_files)
    files = verify_package(out, enterprise=True)
    missing = sorted({*base_files, *adapter_files} - set(files))
    if missing:
        raise InputError([f"完整包缺件：{rel}" for rel in missing])
    return files


def _source_commit(folder: Path) -> tuple[str | None, bool | None]:
    """来源目录在版本库里的提交与有没有未提交改动；不受版本管理时都为 None。"""
    env = _clean_git_env()

    def git(*args: str) -> subprocess.CompletedProcess:
        return subprocess.run(["git", "-C", str(folder), *args], capture_output=True, text=True, encoding="utf-8", env=env)
    if git("ls-files", "--error-unmatch", ".").returncode != 0:
        return None, None
    return git("rev-parse", "HEAD").stdout.strip() or None, bool(git("status", "--porcelain", "-uall", "--", ".").stdout.strip())


def pack_release(source: Path, out_dir: Path, enterprise_dir: Path | None = None) -> dict:
    """组包并写包外记录。先在临时目录组好核完再移到输出位置；失败时输出目录零变化。"""
    source, out_dir = Path(source).resolve(), Path(out_dir).resolve()
    with tempfile.TemporaryDirectory(prefix="story-pack-") as tmp:
        base_pkg, pkg = Path(tmp) / "base-package", Path(tmp) / "package"
        base_files = pack_external_base(source, base_pkg)
        base_doc = _load_mapping(base_pkg / "manifest.yaml")
        base = {"version": str(base_doc["version"]),
                "content_digest": package_digest(base_pkg, [rel for rel in base_files if rel.startswith("base/")])}
        base["source_commit"], base["dirty"] = _source_commit(plugin_manifest_path(source).parent)
        beside = source.with_name(f"{source.name}.release.json")
        if beside.is_file():
            record = json.loads(beside.read_text(encoding="utf-8"))
            if record.get("content_digest") != package_digest(base_pkg, base_files):
                raise InputError([f"基础包与旁边的记录 {beside.name} 不一致：内容被改过，请取原包"])
            base = record["base"]
        enterprise = None
        if enterprise_dir is None:
            pkg, files = base_pkg, base_files
        else:
            enterprise_dir = Path(enterprise_dir).resolve()
            files = pack_full(base_pkg, enterprise_dir, pkg)
            taken = [ENTERPRISE_FILE, *(rel for rel in files if rel.startswith("adapters/"))]
            enterprise = {"content_digest": package_digest(enterprise_dir, taken),
                          "source_commit": _source_commit(enterprise_dir)[0]}
        version = str(_load_mapping(pkg / "manifest.yaml")["version"])
        record = {"name": PLUGIN_NAME, "version": version, "content_digest": package_digest(pkg, files),
                  "base": base, "enterprise": enterprise}
        target, note = out_dir / f"{PLUGIN_NAME}-{version}", out_dir / f"{PLUGIN_NAME}-{version}.release.json"
        if target.exists() or note.exists():
            known = json.loads(note.read_text(encoding="utf-8")).get("content_digest") if note.is_file() else None
            actual = package_digest(target, enumerate_source(target)) if target.is_dir() else None
            if not known == actual == record["content_digest"]:
                raise InputError([f"{version} 已有不同内容的包或记录：同一版本号只对应一份内容，请换版本号。已有 {target}"])
            return {**json.loads(note.read_text(encoding="utf-8")), "package": str(target)}
        out_dir.mkdir(parents=True, exist_ok=True)
        staged = Path(tempfile.mkdtemp(prefix=".pack-", dir=out_dir))
        try:
            shutil.copytree(pkg, staged / "package")
            (staged / "package").rename(target)
            note.write_text(json.dumps(record, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        except OSError:
            shutil.rmtree(target, ignore_errors=True)
            raise
        finally:
            shutil.rmtree(staged, ignore_errors=True)
    return {**record, "package": str(target)}


def _install_plugin(package_dir: Path, files: list[str], target: Path, *, dry_run: bool,
                    enable_new: tuple[str, ...]) -> InstallResult:
    """把**已组好并核过的包**原样交给 Framework 原生安装；这里不重新组包，否则完整包会丢掉企业层。"""
    package = _load_mapping(package_dir / "manifest.yaml")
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
        _copy_files(package_dir, staged_source, files)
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
    written = list(mutation.get("filesWritten", []))
    written.extend(f"remove {file}" for file in mutation.get("filesRemoved", []))
    written.extend(materialization.get("entryFilesWritten", []))
    written.extend(file for bridge in materialization.get("bridges", []) for file in bridge.get("filesWritten", []))
    retained = list(materialization.get("entryFilesRetained", []))
    retained.extend(finding["path"] for finding in inspection["findings"]
                    if finding.get("ability") == "devops" and finding["code"] == "extension_bridge_drifted")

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
        written.append(f"enable devops/{key}")
    warnings = [f"新增未调度 {key}，获准后执行 extension.ts enable --ability devops --binding {key}"
                for key in sorted(added - scheduled(inspection))]
    status = "write_failed" if problems else "installed"
    if retained:
        warnings.append(f"保留了人工改过的入口，未写入本版内容：{'、'.join(retained)}")
    effective = _effective_entries(target)
    if status == "installed" and effective["problems"]:
        warnings.append(f"已装但未生效（{effective['status']}）：{'；'.join(effective['problems'][:3])}")
    return InstallResult(status, version, str(target), planned, written, retained, effective,
                         problems=problems, warnings=warnings, install_receipt=data)


def _effective_entries(target: Path) -> dict:
    """装后实际状态：只取安装件自己的 `entries.mjs --action check`，不从安装动作的结果推断。"""
    config = json.loads((target / "framework.config.json").read_text(encoding="utf-8"))
    ext = (config.get("paths") or {}).get("extension_dir") or EXTENSION_DIR
    script = target / Path(*ext.split("/")) / PLUGIN_NAME / BASE_ENTRIES_SCRIPT
    if not script.is_file():
        return {"status": "unknown", "problems": [f"安装件里没有 {BASE_ENTRIES_SCRIPT}"]}
    proc = subprocess.run(["node", str(script), "--project-root", str(target), "--action", "check"],
                          cwd=target, capture_output=True, text=True, encoding="utf-8", errors="replace")
    try:
        doc = json.loads(proc.stdout)
    except ValueError:
        return {"status": "unknown", "problems": [proc.stderr.strip() or f"entries 退出 {proc.returncode}"]}
    return {key: doc[key] for key in ("status", "present_bridges", "active_bindings", "problems")}


def _evaluate_live_adapt_state(live_status: dict) -> dict:
    """直接消费产品 `adapt-scan.mjs --status` 给出的 `adaptation_complete`、缺项与下一步，不在维护前台重算。"""
    know = live_status.get("knowledge") or {}
    review = know.get("review") or {}
    registered = know.get("registered") or {}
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
        readiness, label = "needs_review", "待独立知识审查或登记适配结果"
    return {
        "complete": complete,
        "readiness": readiness,
        "readiness_label": label,
        "knowledge_status": know_status,
        "knowledge_digest": know.get("digest"),
        "knowledge_files_count": len(know.get("files") or []),
        "review_status": str(review.get("status") or "missing"),
        "review_source": str(review.get("source") or "none"),
        "reviewed_knowledge_digest": registered.get("reviewed_knowledge_digest"),
        "adapted_for": registered.get("adapted_for"),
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


def install_extension(source: Path, target: Path, *, dry_run: bool = False,
                      enable_new: tuple[str, ...] = ()) -> InstallResult:
    """只通过 Framework 原生 `extension.ts install` 安装。来源带企业层就按完整包核过后直接装，否则先组基础包再装。"""
    source, target = Path(source).resolve(), Path(target).resolve()
    try:
        if not source.is_dir() or not target.is_dir():
            raise InputError([f"扩展源或目标不是目录：{source} / {target}"])
        manifest = plugin_manifest_path(source)
        if manifest is not None and (manifest.parent / "adapters").exists():
            files = verify_package(manifest.parent, enterprise=True)
            return _install_plugin(manifest.parent, files, target, dry_run=dry_run, enable_new=enable_new)
        with tempfile.TemporaryDirectory(prefix="story-pack-") as tmp:
            files = pack_external_base(source, Path(tmp) / PLUGIN_NAME)
            return _install_plugin(Path(tmp) / PLUGIN_NAME, files, target, dry_run=dry_run, enable_new=enable_new)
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
    ap = argparse.ArgumentParser(description="组出 DevOps 插件包，或把插件包装进 git 里的消费工程（template 由装配直接调安装函数）")
    ap.add_argument("--source", required=True, help="开发源或已组好的包")
    ap.add_argument("--target", help="安装：消费工程目录")
    ap.add_argument("--pack-out", metavar="DIR", help="组包：输出目录。给了就只组包，不需要 --target")
    ap.add_argument("--enterprise", metavar="DIR", help=f"组完整包：含 {ENTERPRISE_FILE} 与 adapters/ 的企业目录，只与 --pack-out 同用")
    ap.add_argument("--enable-new-binding", action="append", default=[], metavar="ID",
                    help="升级时获准启用的新增绑定，每项一次。旧选择始终保留")
    ap.add_argument("--dry-run", action="store_true", help="只输出安装计划，不写目标")
    args = ap.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")
    if bool(args.pack_out) == bool(args.target) or (args.enterprise and not args.pack_out):
        ap.error("--pack-out 与 --target 二选一；--enterprise 只与 --pack-out 同用")
    if args.pack_out:
        try:
            print(json.dumps(pack_release(Path(args.source), Path(args.pack_out),
                                          Path(args.enterprise) if args.enterprise else None), ensure_ascii=False, indent=1))
            return 0
        except (InputError, OSError, ValueError, yaml.YAMLError) as exc:
            for problem in exc.problems if isinstance(exc, InputError) else [str(exc)]:
                print(f"[publish] {problem}", file=sys.stderr)
            return 2
    target = Path(args.target).resolve()
    try:
        dirty = git_dirty(target)
        if dirty:
            raise InputError(["目标有没提交的改动，先核对、提交或处理后再装：" + "；".join(dirty[:10])])
        result = install_extension(Path(args.source), target, dry_run=args.dry_run, enable_new=tuple(args.enable_new_binding))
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
