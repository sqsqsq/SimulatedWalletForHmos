"""隔离工程按现有装配合同接入固定版 Maison。"""
from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
DEV_EXT = REPO_ROOT / "extensions" / "devops"


def framework_under_test() -> Path:
    """单测接的被测 Framework：`test/config/framework-under-test.json` 登记的固定发布树，应用同一文件登记的本地宿主补丁；
    harness 依赖借 demo 已装的 `node_modules`（依赖声明与发布树一致才借，不一致就停，不联网装）。

    按固定输入与补丁摘要在系统临时目录建一次，造好再改名，各进程与之后各轮共用；demo 不动。
    """
    import tempfile  # noqa: PLC0415
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import run_multi_case as rmc  # noqa: PLC0415
    cfg = rmc.load_framework_under_test()
    key = hashlib.sha256(f"{cfg['release_commit']}:{cfg['tree_oid']}:{cfg['patch_sha256']}".encode()).hexdigest()[:20]
    base = Path(tempfile.gettempdir()) / "story-framework-under-test"
    final = base / key
    if (final / "framework" / "RELEASE-MANIFEST.json").is_file():
        nm = final / "framework" / "harness" / "node_modules"
        if not (nm / "ts-node").exists():
            if nm.is_symlink() or _is_junction(nm):
                os.rmdir(nm)
            elif nm.exists():
                shutil.rmtree(nm, ignore_errors=True)
            try:
                _link_dir(REPO_ROOT / "demo" / "framework" / "harness" / "node_modules", nm)
            except FileExistsError:
                pass
        return final / "framework"
    demo_harness = REPO_ROOT / "demo" / "framework" / "harness"
    pkg = rmc._git_out("cat-file", "blob", f"{cfg['release_commit']}:{cfg['framework_path']}/harness/package.json")
    if rmc._harness_dependencies(pkg.stdout) != rmc._harness_dependencies((demo_harness / "package.json").read_bytes()):
        raise RuntimeError("被测 Framework 的 harness 依赖声明与 demo 已装的不同：先按维护环境准备装好它的依赖")
    building = base / f"{key}.building-{os.getpid()}"
    shutil.rmtree(building, ignore_errors=True)
    framework = building / "framework"
    framework.mkdir(parents=True)
    rmc._write_framework_release(framework, cfg)
    if cfg.get("patch_path") is not None:
        env = {**os.environ, "GIT_CEILING_DIRECTORIES": str(building.parent)}
        applied = rmc._git_out("apply", "--directory=framework", str(cfg["patch_path"]), cwd=building, env=env)
        if applied.returncode != 0:
            raise RuntimeError(f"本地宿主补丁不适用于被测 Framework：{applied.stderr.decode('utf-8', 'replace')[:600]}")
    _link_dir(demo_harness / "node_modules", framework / "harness" / "node_modules")
    try:
        building.rename(final)
    except OSError:
        if not (final / "framework" / "RELEASE-MANIFEST.json").is_file():
            raise
        shutil.rmtree(building, ignore_errors=True)
    return final / "framework"


def link_framework(root: Path) -> Path:
    """让临时工程根接入被测 Framework（`framework_under_test`）：复制 demo 的 `framework.config.json`（物化哪些宿主由它定），
    `framework/` 整个目录接一条指向它的 junction（Windows）或符号链接。安装与宿主入口物化只读它、
    写在工程根；链接在临时目录清理时被删，demo 不动。已存在的都不动。"""
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    config = root / "framework.config.json"
    if not config.exists():
        shutil.copy2(REPO_ROOT / "demo" / "framework.config.json", config)
    target = root / "framework"
    if not target.exists():
        source = framework_under_test()
        if sys.platform == "win32":
            import _winapi
            _winapi.CreateJunction(str(source), str(target))
        else:
            os.symlink(source, target, target_is_directory=True)
    return target


def _link_dir(source: Path, target: Path) -> None:
    if sys.platform == "win32":
        import _winapi
        _winapi.CreateJunction(str(source), str(target))
    else:
        os.symlink(source, target, target_is_directory=True)


def overlay_framework(root: Path) -> None:
    """`framework/` 已经在（只接了 yaml 包、或放了替身）的临时工程补接被测 Framework 缺的部分：
    `framework/`、`harness/`、`node_modules/` 三层逐项只补缺的——目录接链接、文件复制，已有的一律不动。"""
    def fill(source: Path, target: Path, depth: int) -> None:
        target.mkdir(parents=True, exist_ok=True)
        for item in source.iterdir():
            dest = target / item.name
            if dest.exists() or dest.is_symlink():
                if depth and item.is_dir() and dest.is_dir() and not os.path.islink(dest) and not _is_junction(dest):
                    fill(item, dest, depth - 1)
            elif item.is_dir():
                _link_dir(item, dest)
            else:
                shutil.copy2(item, dest)
    fill(framework_under_test(), Path(root) / "framework", 2)


def _is_junction(path: Path) -> bool:
    return bool(getattr(os.path, "isjunction", lambda p: False)(path))


def project_root_of(feature_root: Path) -> Path:
    """需求目录所在的工程根：有 framework.config.json 的那一层；没有就按默认需求目录 doc/features 往上两层。"""
    for parent in feature_root.resolve().parents:
        if (parent / "framework.config.json").is_file():
            return parent
    return feature_root.resolve().parents[2]


def ensure_framework(root: Path) -> None:
    """交给设计要读 Framework 原生对象：工程没接入的，照 demo 的配置接上它的 Framework。"""
    if not (root / "framework.config.json").is_file():
        shutil.copy2(REPO_ROOT / "demo" / "framework.config.json", root / "framework.config.json")
    if not (root / "framework").exists():
        link_framework(root)
    elif not (root / "framework" / "harness" / "package.json").is_file():
        overlay_framework(root)
