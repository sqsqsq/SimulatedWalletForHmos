# -*- coding: utf-8 -*-
"""为 budget_report.py 提供交付范围分类和有效行计量。

预算用途见 AGENTS.md §5，计量与复核档位见 doc/release/维护操作.md §4。
报告的行为回归见 test_budget_report.py。
"""
import ast
import re
import unittest
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[2]

EXT = REPO / "extensions"
BUDGET = REPO / "test" / "regression" / "mechanism-budget.yaml"


def classify(path: Path) -> str | None:
    """按维护操作 §4 的计量范围对开发源文件分类。"""
    try:
        rel = path.relative_to(EXT).as_posix()
    except ValueError:
        return None
    return classify_rel(rel)


def canonical_rel(rel: str) -> str:
    """将 2.0.8 `devops/base/` 与 2.0.6 `base/` 布局下的机制路径映射回逻辑相对名，供搬迁对比与统一分类；旧路径保持原样。"""
    if rel in ("devops/manifest.yaml", "devops/base/package-manifest.yaml", "base/package-manifest.yaml"):
        return "manifest.yaml"
    if rel.startswith("devops/base/"):
        return rel[len("devops/base/"):]
    if rel.startswith("base/"):
        return rel[len("base/"):]
    return rel


def classify_rel(rel: str) -> str | None:
    """同 classify，入参是相对 extensions/ 的 posix 路径——读 git 快照时没有盘上路径。"""
    if is_excluded_rel(rel):
        return None
    logical = canonical_rel(rel)
    suf = Path(logical).suffix
    if suf in (".mjs", ".js"):
        return "hooks_mjs" if logical.startswith("hooks/") else "scripts_mjs"
    if suf == ".py":
        return "scripts_py"
    if suf == ".md":
        return "prompts_md"
    if suf in (".json", ".yaml", ".yml"):
        return "data"
    return None


def is_excluded_rel(rel: str) -> bool:
    """维护契约明确排除的交付子树和工作件路径；其他未知后缀由覆盖检查报出。"""
    path = Path(rel)
    if rel.startswith((
        "knowledge/",
        "adapters/",
        "skills/story/scripts/adapters/",
        "base/examples/knowledge/",
        "base/adapters/",
        "base/skills/story/scripts/adapters/",
        "devops/knowledge/",
        "devops/adapters/",
        "devops/base/examples/knowledge/",
        "devops/base/adapters/",
        "devops/base/skills/story/scripts/adapters/",
    )):
        return True
    if rel in (
        "skills/story-adaptation/reference/upgrade-changes.md",
        "base/skills/story-adaptation/reference/upgrade-changes.md",
        "devops/base/skills/story-adaptation/reference/upgrade-changes.md",
        "devops/adaptation.yaml",
        "devops/knowledge-review.md",
    ):
        return True
    if "node_modules" in path.parts or "__pycache__" in path.parts or rel.startswith(("adapt/", "base/adapt/", "devops/adapt/", "devops/base/adapt/")):
        return True
    # 点开头的目录或文件（如 .gitignore、.adapt-* 工作件）不计入机制行
    if any(seg.startswith(".") for seg in rel.split("/")):
        return True
    return False


def effective_rows(suffix: str, text: str) -> list[str]:
    """有效行本身（计数与差分共用这一个算法）：逐类剥注释，去空行与行尾 \\r。

    各类文件的注释形态不同，逐类剥：
      · `.mjs` —— `//` 起头的行与 `/* */` 块；
      · `.py`  —— `#` 起头的行与三引号 docstring；
      · `.yaml`—— `#` 起头的行；
      · `.json`—— 说明键（键名以 `_` 开头或以 `note` 结尾）；
      · `.md`  —— 提示词正文本身就是内容，只去空行。
    """
    if suffix in (".mjs", ".js"):
        text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
        rows = [ln for ln in text.split("\n") if not ln.lstrip().startswith("//")]
    elif suffix == ".py":
        rows = _python_code_rows(text)
    elif suffix in (".yaml", ".yml"):
        rows = [ln for ln in text.split("\n") if not ln.lstrip().startswith("#")]
    elif suffix == ".json":
        rows = [ln for ln in text.split("\n")
                if not re.match(r'\s*"(?:_[^"]*|[^"]*note)"\s*:', ln)]
    else:
        rows = text.split("\n")
    return [ln.rstrip("\r") for ln in rows if ln.strip()]


def _python_code_rows(text: str) -> list[str]:
    """去掉 `#` 行与 docstring。docstring 用 ast 定位，靠猜引号会把普通字符串也剥掉。"""
    rows = text.split("\n")
    drop: set[int] = set()
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return [ln for ln in rows if not ln.lstrip().startswith("#")]
    for node in ast.walk(tree):
        if not isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            continue
        body = getattr(node, "body", None) or []
        first = body[0] if body else None
        if (isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant)
                and isinstance(first.value.value, str)):
            drop.update(range(first.lineno - 1, (first.end_lineno or first.lineno)))
    return [ln for i, ln in enumerate(rows)
            if i not in drop and not ln.lstrip().startswith("#")]


class MechanismBudget(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.budget = yaml.safe_load(BUDGET.read_text(encoding="utf-8"))

if __name__ == "__main__":
    unittest.main()
