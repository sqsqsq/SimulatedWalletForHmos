"""跨进程共享的重夹具：同一种准备状态整轮只造一次，之后各轮在输入不变时直接复用。

全量并行时每个 worker 是独立进程，进程内缓存让同一份准入蓝图、登记好的 Story 被造了 worker 数那么多遍。
这里把造好的目录放在系统临时目录下，键是输入内容的摘要（夹具、开发版扩展、造状态的脚本与 Framework 版本）：
输入变了键就变，旧目录不再被用到，完成两天后自行清掉。一个进程在造时别的进程等它造完再复制，不各造一份。

造出来的目录只能含工程内相对路径：复制到别处照样成立；`framework` 是链接，复制时跳过、复制后重接。
"""
from __future__ import annotations

import hashlib
import os
import shutil
import tempfile
import time
from pathlib import Path
from typing import Callable

REPO_ROOT = Path(__file__).resolve().parents[2]
ROOT = Path(tempfile.gettempdir()) / "story-test-state"
#: 等别的进程造同一份状态的上限（秒）；超过说明它死在半路，锁作废重造
WAIT = 600


def _files(path: Path):
    if path.is_file():
        yield path
        return
    for p in sorted(path.rglob("*")):
        if p.is_file() and not ({"__pycache__", "node_modules", "framework"} & set(p.relative_to(path).parts)):
            yield p


def digest(*inputs: Path | str) -> str:
    """输入的内容摘要：目录按相对路径与字节，字符串原样。"""
    h = hashlib.sha256()
    for item in inputs:
        if isinstance(item, Path):
            for p in _files(item):
                h.update(p.relative_to(item if item.is_dir() else item.parent).as_posix().encode())
                h.update(p.read_bytes())
        else:
            h.update(str(item).encode())
    return h.hexdigest()[:20]


def framework_version() -> str:
    """被测 Framework 的身份：离线显式候选覆盖时按候选清单摘要隔离，否则按登记固定发布树与本地补丁计算。"""
    import sys  # noqa: PLC0415
    sys.path.insert(0, str(REPO_ROOT / "test" / "scripts"))
    from design_fixture import offline_framework_override  # noqa: PLC0415
    ov = offline_framework_override()
    if ov is not None:
        return digest(f"override:{ov['manifest_sha256']}:{ov.get('source_commit') or ''}:{ov.get('version') or ''}")
    return digest(REPO_ROOT / "test" / "config" / "framework-under-test.json",
                  REPO_ROOT / "test" / "fixtures" / "framework-local")


#: 造状态时一定参与的输入：开发版扩展与造状态的脚本
COMMON = (REPO_ROOT / "extensions", REPO_ROOT / "test" / "scripts" / "design_fixture.py")


def _prune() -> None:
    """收掉两天前完成的缓存，按目录里 `.ready` 的完成时间判断。

    构建中的目录、锁和没有 `.ready` 的目录归各自的构建者：构建目录常整份复制自旧文件、根目录修改时间很旧，按它判断会删掉别人正在用的输入。"""
    if not ROOT.is_dir():
        return
    stale = time.time() - 2 * 86400
    for d in ROOT.iterdir():
        try:
            if (d / ".ready").stat().st_mtime < stale:
                shutil.rmtree(d, ignore_errors=True)
        except OSError:
            pass


def _drop_lock(lock: Path) -> None:
    """删锁。Windows 上锁已被别的进程删掉、还在删除待定时，再删会报 PermissionError：它已经在消失，不当错误。"""
    try:
        lock.unlink(missing_ok=True)
    except PermissionError:
        pass


def shared_tree(name: str, key: str, build: Callable[[Path], None]) -> Path:
    """`name-key` 这份状态的目录：没有就由第一个到的进程在临时位置造好再改名，其余进程等它就绪。

    Windows 上锁文件被持锁进程删除、又有别的进程正拿着它的句柄（例如等待者读它的修改时间）时，文件处于删除待定：
    这时独占创建报 PermissionError、读修改时间可能 FileNotFoundError，都表示锁还在被占用或正在消失，与已存在同样处理，接着等。"""
    ROOT.mkdir(parents=True, exist_ok=True)
    final = ROOT / f"{name}-{key}"
    if (final / ".ready").is_file():
        return final
    lock = ROOT / f"{name}-{key}.lock"
    deadline = time.time() + WAIT
    while True:
        try:
            fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except (FileExistsError, PermissionError):
            if (final / ".ready").is_file():
                return final
            try:
                held_for = time.time() - lock.stat().st_mtime
            except (FileNotFoundError, PermissionError):
                held_for = 0.0
            if time.time() > deadline or held_for > WAIT:
                _drop_lock(lock)
                deadline = time.time() + WAIT
            time.sleep(0.2)
            continue
        os.close(fd)
        break
    try:
        if not (final / ".ready").is_file():
            _prune()
            work = ROOT / f"{name}-{key}.building-{os.getpid()}"
            shutil.rmtree(work, ignore_errors=True)
            build(work)
            (work / ".ready").write_text("", encoding="utf-8")
            for attempt in range(15):
                shutil.rmtree(final, ignore_errors=True)
                try:
                    os.replace(work, final)
                    break
                except PermissionError:
                    if (final / ".ready").is_file():
                        shutil.rmtree(work, ignore_errors=True)
                        break
                    if attempt == 14:
                        raise
                    time.sleep(0.2)
        return final
    finally:
        _drop_lock(lock)


def copy_tree(base: Path, target: Path) -> None:
    """把共享状态复制到用例自己的目录：跳过 framework 链接与就绪标记，复制后由调用方重接 Framework。"""
    shutil.copytree(base, target, dirs_exist_ok=True,
                    ignore=lambda d, names: ["framework", ".ready"] if Path(d) == base else [])
