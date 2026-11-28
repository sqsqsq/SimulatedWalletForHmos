"""render_case_visuals.py — 读取两活动 Case 已有的可编辑 HTML 设计稿并渲染 PNG 源图（S12/S31）。

`test/cases/<case>/visual-sources/*.html` 是各页面视觉内容的唯一真源；
本脚本只读已有 `.html` 并按视口尺寸渲染 `.png`，不重写或覆盖任何 `.html` 源文件。
"""
from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
CASES = HERE.parent / "cases"

CHROME_CANDIDATES = (
    Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe"),
    Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"),
)

DEFAULT_VIEWPORT: tuple[int, int] = (460, 720)

VIEWPORTS: dict[str, dict[str, tuple[int, int]]] = {
    "car-key-sharing": {
        "share-setup": (460, 720),
        "share-manage": (460, 720),
        "accept-page": (460, 620),
        "key-card-detail": (460, 560),
    },
    "auto-topup": {
        "detail-entry": (460, 580),
        "signup-page": (460, 560),
        "verify-page": (460, 540),
        "manage-page": (460, 620),
        "disabled-state": (460, 500),
        "signup-page-v0.1": (460, 440),
        "signup-page-small": (420, 540),
        "competitor-ref": (800, 280),
        "ops-console": (800, 400),
        "balance-alert": (460, 420),
    },
}


def _find_browser() -> Path:
    for cand in CHROME_CANDIDATES:
        if cand.is_file():
            return cand
    for name in ("chrome", "msedge", "chromium"):
        found = shutil.which(name)
        if found:
            return Path(found)
    raise SystemExit("找不到 Chrome 或 Edge 可执行文件，无法渲染高保真设计稿 PNG")


def render_html_to_png(
    html_path: Path,
    png_path: Path,
    *,
    width: int,
    height: int,
    browser: Path | None = None,
) -> Path:
    if not html_path.is_file():
        raise SystemExit(f"找不到可编辑 HTML 图源: {html_path}")
    exe = browser or _find_browser()
    png_path.unlink(missing_ok=True)
    cmd = [
        str(exe),
        "--headless=new",
        "--disable-gpu",
        "--hide-scrollbars",
        "--force-device-scale-factor=2",
        f"--window-size={width},{height}",
        f"--screenshot={png_path.resolve()}",
        html_path.resolve().as_uri(),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=60, check=False)
    if proc.returncode != 0 or not png_path.is_file() or png_path.stat().st_size == 0:
        raise SystemExit(f"渲染失败 {html_path.name}: rc={proc.returncode} {proc.stderr[-300:]}")
    return png_path


def render_case(case_id: str, names: list[str] | None = None) -> list[Path]:
    if case_id not in VIEWPORTS:
        raise SystemExit(f"未知目标: {case_id}")
    browser = _find_browser()
    src_dir = CASES / case_id / "visual-sources"
    if not src_dir.is_dir():
        raise SystemExit(f"找不到 visual-sources 目录: {src_dir}")
    case_viewports = VIEWPORTS[case_id]
    targets = names or list(case_viewports.keys())
    rendered: list[Path] = []
    for name in targets:
        html_path = src_dir / f"{name}.html"
        png_path = src_dir / f"{name}.png"
        width, height = case_viewports.get(name, DEFAULT_VIEWPORT)
        render_html_to_png(html_path, png_path, width=width, height=height, browser=browser)
        rendered.append(png_path)
        print(f"[visual] {png_path.relative_to(CASES.parent)} ({png_path.stat().st_size} bytes)")
    return rendered


def main() -> None:
    targets = sys.argv[1:] or ["car-key-sharing", "auto-topup"]
    for t in targets:
        render_case(t)


if __name__ == "__main__":
    main()
