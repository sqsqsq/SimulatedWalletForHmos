# -*- coding: utf-8 -*-
"""机制层当前规模检查；超限处置按AGENTS.md §5。

**数的是代码行，注释与空行不计**。配额限的是机制的规模，不是文字的长短——把注释算进配额，
省下来的只会是解释，而解释正是下一个维护者判断「这条判据还该不该在」的依据。

它不按步骤拦中间态：需求进行中只核「没超过方案自己声明的峰值 interim_ceiling」；需求完成
（requirement.status = closed）时核「回到完成后上限 target 以内」。语义代理标识不分进行中与完成——
那是方向不是规模，任何时候都不得增长。新增预算的 R 分级由 test/scripts/budget_report.py 只报告不拦，
不能将这里的总量比例当成维护规约的 100%/125%/150% 的新增实现比例。
"""
import ast
import re
import unittest
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[2]

# 在实际报错时送达项目准则；不改变当前测量算法或阈值。
REMINDER = (
    "\n\n【预算用于防走偏，不用于裁剪正常功能】按 AGENTS.md §5，核重复实现、补丁叠加、旧机制未退与功能干扰；"
    "同时核方案是否错误、遗漏或不够直接。不要删能力、测试或说明凑数，也不要只抬预算换绿。"
    "记录实际新增、退出与差额，按本项目维护分级规则交对应角色复核。"
    "本测试只查总量；新增实现的 G/X 与 R 分级用 test/scripts/budget_report.py 查，不得用总量比例代替新增实现比例。"
)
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
        return None
    if rel in (
        "skills/story-adaptation/reference/upgrade-changes.md",
        "base/skills/story-adaptation/reference/upgrade-changes.md",
        "devops/base/skills/story-adaptation/reference/upgrade-changes.md",
        "devops/adaptation.yaml",
        "devops/knowledge-review.md",
    ):
        return None
    if "node_modules" in path.parts or "__pycache__" in path.parts or rel.startswith(("adapt/", "base/adapt/", "devops/adapt/", "devops/base/adapt/")):
        return None
    # 点开头的目录或文件（如 .gitignore、.adapt-* 工作件）不计入机制行
    if any(seg.startswith(".") for seg in rel.split("/")):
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


def code_lines(path: Path) -> int:
    """这个文件有多少行**代码**——注释与空行不算。

    配额限的是机制的规模，不是文字的长短。把注释算进去，省下来的只会是解释，
    而解释正是下一个维护者判断「这条判据还该不该在」的依据。

    各类文件的注释形态不同，逐类剥：
      · `.mjs` —— `//` 起头的行与 `/* */` 块；
      · `.py`  —— `#` 起头的行与三引号 docstring；
      · `.yaml`—— `#` 起头的行；
      · `.json`—— 说明键（键名以 `_` 开头或以 `note` 结尾）；
      · `.md`  —— 提示词正文本身就是内容，只去空行。
    """
    return len(effective_rows(path.suffix, path.read_text(encoding="utf-8", errors="replace")))


def effective_rows(suffix: str, text: str) -> list[str]:
    """有效行本身（计数与差分共用这一个算法）：按 code_lines 说明逐类剥注释，去空行与行尾 \\r。"""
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


def measure() -> tuple[dict[str, int], dict[str, list[Path]]]:
    lines: dict[str, int] = {}
    files: dict[str, list[Path]] = {}
    for p in sorted(EXT.rglob("*")):
        if not p.is_file():
            continue
        cat = classify(p)
        if cat is None:
            continue
        lines[cat] = lines.get(cat, 0) + code_lines(p)
        files.setdefault(cat, []).append(p)
    return lines, files


class CountingScope(unittest.TestCase):
    def test_installer_is_delivery_but_knowledge_adapters_and_changelog_are_not(self):
        for rel, expected in (
            ("skills/story-adaptation/scripts/adapt-scan.mjs", "scripts_mjs"),
            ("skills/story-adaptation/SKILL.md", "prompts_md"),
            ("skills/story-adaptation/reference/knowledge-adaptation.md", "prompts_md"),
            ("skills/story-adaptation/reference/upgrade-changes.md", None),
            ("knowledge/facts/project.md", None),
            ("skills/story/scripts/adapters/adapter.py", None),
            ("skills/story/scripts/adapters/config.yaml", None),
            ("skills/story/scripts/core/helper.js", "scripts_mjs"),
            ("base/package-manifest.yaml", "data"),
            ("base/hooks/spec/post_check.mjs", "hooks_mjs"),
            ("base/skills/story-adaptation/scripts/adapt-scan.mjs", "scripts_mjs"),
            ("base/skills/story/scripts/core/story_flow.py", "scripts_py"),
            ("base/skills/story/SKILL.md", "prompts_md"),
            ("base/rules/spec-rules.overlay.yaml", "data"),
            ("base/.gitignore", None),
            ("base/examples/knowledge/facts/project.md", None),
            ("base/skills/story-adaptation/reference/upgrade-changes.md", None),
            ("adapters/story.js", None),
            ("base/adapters/story.js", None),
            ("base/skills/story/scripts/adapters/story.js", None),
        ):
            with self.subTest(rel=rel):
                self.assertEqual(expected, classify(EXT / rel))

    def test_maintenance_and_runtime_are_outside_delivery_budget(self):
        for path in (
            REPO / "test/scripts/publish_to_demo.py",
            REPO / "test/tests/sample.py",
            REPO / "AGENTS.md",
            EXT / "node_modules/package/index.js",
            EXT / ".adapt-1.9.8/notes.md",
            EXT / "adapt/notes.md",
        ):
            with self.subTest(path=path):
                self.assertIsNone(classify(path))


class MechanismBudget(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.budget = yaml.safe_load(BUDGET.read_text(encoding="utf-8"))
        cls.lines, cls.files = measure()

    def bound(self, entry: dict) -> tuple[int, str]:
        """进行中看方案声明的峰值；完成后看完成上限。"""
        closed = str(self.budget["requirement"]["status"]).strip() == "closed"
        if closed:
            return int(entry["target"]), "完成后上限 target（需求已 closed）"
        return int(entry["interim_ceiling"]), "方案声明的峰值 interim_ceiling（需求进行中）"

    def test_every_budget_line_is_signed(self):
        """预算是纪律不是数字：每一项都要有人签、有理由，和 drift_allowlist 同一套要求。"""
        entries = dict(self.budget["categories"])
        entries["total"] = self.budget["total"]
        for name, e in entries.items():
            with self.subTest(name):
                self.assertTrue(str(e.get("approved_by") or "").strip(), f"{name} 缺 approved_by")
                self.assertTrue(str(e.get("reason") or "").strip(), f"{name} 缺 reason")
                self.assertIsInstance(e.get("interim_ceiling"), int)
                self.assertIsInstance(e.get("target"), int)
        req = self.budget["requirement"]
        self.assertIn(req.get("status"), ("in_progress", "closed"))
        self.assertTrue(str(req.get("approved_by") or "").strip())
        sp = self.budget["semantic_proxy"]
        self.assertTrue(str(sp.get("approved_by") or "").strip())
        self.assertIsInstance(sp.get("ceiling"), int)

    def test_each_category_is_within_bound(self):
        for name, e in self.budget["categories"].items():
            with self.subTest(name):
                actual = self.lines.get(name, 0)
                limit, why = self.bound(e)
                self.assertLessEqual(actual, limit, f"{name} 现在 {actual} 行，超过{why} {limit}。" + REMINDER)

    def test_total_is_within_bound(self):
        total = sum(self.lines.values())
        limit, why = self.bound(self.budget["total"])
        self.assertLessEqual(total, limit, f"机制层总量 {total} 行，超过{why} {limit}。" + REMINDER)

    def test_semantic_proxy_identifiers_do_not_grow(self):
        """脚本里再出现相似度/复述/最短引文这类词，就是又在用字符串近似语义。

        **只数可执行的那部分**：注释里交代「这条路径为什么退场」正是该写的话
        （`test_writing_flow` 的同类判据是同一口径）。把退场理由一起数进来，
        下一轮就只能靠删掉注释过关——那时代码里没有这些词，而知道它们为什么不该回来的
        那段文字也没了。
        """
        sp = self.budget["semantic_proxy"]
        pat = re.compile(sp["pattern"], re.I)
        hits: dict[str, int] = {}
        for cat in sp["scope"]:
            for p in self.files.get(cat, []):
                code = "\n".join(
                    ln for ln in p.read_text(encoding="utf-8", errors="replace").split("\n")
                    if not ln.lstrip().startswith(("//", "*", "/*", "#")))
                n = len(pat.findall(code))   # 同「只数代码行」那把尺子
                if n:
                    hits[p.relative_to(EXT).as_posix()] = n
        total = sum(hits.values())
        self.assertLessEqual(
            total, sp["ceiling"],
            f"语义代理标识 {total} 处，预算 {sp['ceiling']}：{hits}。"
            "这些词出现在脚本里，说明有人又在用字符串近似「讲清没讲清」——不合入" + REMINDER)

    def test_release_and_packages_are_structured(self):
        """budget_report 的整版对照与包 R 只读这两段：字段齐、签名在、ref 能解析，分母不能藏在注释里。"""
        import subprocess
        rel = self.budget["release"]
        for key in ("id", "baseline_ref", "control_g", "approved_by", "reason"):
            self.assertTrue(str(rel.get(key) or "").strip(), f"release 缺 {key}")
        self.assertIsInstance(rel["control_g"], int)
        refs = [rel["baseline_ref"]]
        for p in self.budget["packages"]:
            with self.subTest(package=p.get("id")):
                for key in ("id", "start_ref", "approved_g", "approved_by"):
                    self.assertTrue(str(p.get(key) or "").strip(), f"package 缺 {key}")
                self.assertIsInstance(p["approved_g"], int)
                for c in p.get("confirmations") or []:
                    self.assertIn(c.get("band"), ("125–150%", ">150%"))
                    self.assertTrue(str(c.get("by") or "").strip())
                refs.append(p["start_ref"])
        for ref in refs:
            r = subprocess.run(["git", "rev-parse", "--verify", f"{ref}^{{commit}}"], cwd=REPO, capture_output=True)
            self.assertEqual(0, r.returncode, f"{ref} 不是本仓提交")

    def test_interim_is_not_below_target(self):
        """峰值不能低于完成上限——否则「进行中」比「完成」还严，说明两个数写反了。"""
        for name, e in self.budget["categories"].items():
            with self.subTest(name):
                self.assertGreaterEqual(e["interim_ceiling"], e["target"])


if __name__ == "__main__":
    unittest.main()
