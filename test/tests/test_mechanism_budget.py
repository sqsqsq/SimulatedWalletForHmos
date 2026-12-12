# -*- coding: utf-8 -*-
"""机制层当前规模检查；超限处置按AGENTS.md §5。

**数的是代码行，注释与空行不计**。配额限的是机制的规模，不是文字的长短——把注释算进配额，
省下来的只会是解释，而解释正是下一个维护者判断「这条判据还该不该在」的依据。

预算数字用于方案约束和复核，不把当前规模、分类峰值或完成 target 超线作为测试失败。
语义代理标识不分进行中与完成——那是方向不是规模，任何时候都不得增长。新增预算的 R 分级由
test/scripts/budget_report.py 只报告不拦，
不能将这里的总量比例当成维护规约的 100%/125%/150% 的新增实现比例。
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
    """按 AGENTS.md §5 的交付范围分类；这里只实现范围和有效行算法。"""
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
