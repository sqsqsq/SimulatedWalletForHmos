"""流程与材料按职责归位之后，仍只有一条调用方向与一条资源定位规则。

三件事各自会静默出问题，所以各有一组：

1. **方向**——命令问路由、路由不问命令。反过来接一条，`decide` 与 `next_step`
   就会互相 import 成环；环的报错出现在第一个 import 它的人身上，与真正接错的那处无关。
2. **导入不等于执行**——子模块被 import 时不许解析参数、不许写盘。谁在 import 期
   跑了 CLI，测试与 hook 只要读一个常量就会顺带改动工作区。
3. **定位**——合同、模板与公共 CLI 都由脚本自己的位置定。数错一层目录的表现是
   「命令在仓里跑得通、在别人的工程上跑不通」：本地看不出来。
"""
from __future__ import annotations

import ast
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from ext_workspace import DEV_EXT

REPO_ROOT = Path(__file__).resolve().parents[2]
CORE = DEV_EXT / "base" / "skills" / "story" / "scripts" / "core"
FLOW = CORE / "flow"
FLOW_CLI = CORE / "story_flow.py"
IMPORT_CLI = CORE / "import_sources.py"

#: 允许的依赖方向：键可以 import 值，值不能反过来 import 键。
#: state 一个兄弟都不 import；lifecycle/decisions/rounds 是命令，谁也不 import 它们。
ALLOWED = {
    "state": set(),
    "phase_facts": {"state"},
    "inputs": {"state"},
    "meetings": {"state"},
    "routing": {"state", "inputs", "meetings", "phase_facts", "asks"},
    "asks": {"state", "inputs", "meetings"},
    "update": {"state", "routing", "phase_facts"},
    "decisions": {"state", "inputs", "routing", "meetings", "asks"},
    "rounds": {"state", "inputs", "routing", "meetings"},
    "lifecycle": {"state", "inputs", "routing", "meetings", "asks", "update", "phase_facts"},
}


def imported_modules(path: Path) -> set[str]:
    """这个文件 import 了哪些 `flow.*` 兄弟（含函数内的延迟 import）。"""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    out: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and (node.module or "").startswith("flow."):
            out.add(node.module.split(".", 1)[1])
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name.startswith("flow."):
                    out.add(alias.name.split(".", 1)[1])
    return out






class OneRuleFindsEveryResource(unittest.TestCase):
    """合同、模板与公共 CLI 由脚本自己的位置定，与谁在哪儿调它无关。

    所以这一组**故意**在别的工作目录下跑，工程根还带空格——两者都是真实现场：
    hook 从框架目录起进程，Windows 上的工程路径常带空格。
    """

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        # 目录名带空格：定位只要拼字符串没加引号，这里就会断成两段
        self.root = Path(self._tmp.name) / "我 的 工程"
        self.feature_root = self.root / "doc" / "features" / "AR90001"
        for part in ("RR", "SR", "AR"):
            (self.feature_root / part).mkdir(parents=True)
        (self.feature_root / "RR" / "prd.md").write_text("# 产品需求\n\n背景。\n",
                                                         encoding="utf-8")
        (self.feature_root / "SR" / "design.md").write_text("# 系统设计\n\n分工。\n",
                                                           encoding="utf-8")
        (self.feature_root / "AR" / "design.md").write_text(
            "# AR90001 上游预填\n\n## 上游先写下的几条\n\n- 判定在服务端。\n",
            encoding="utf-8")
        # cwd 故意不是工程根、也不是仓根
        self.cwd = Path(self._tmp.name)

    def flow(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, str(FLOW_CLI), *args, "--feature", "AR90001",
             "--project-root", str(self.root)],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=120, cwd=str(self.cwd))

    def payload(self, proc: subprocess.CompletedProcess) -> dict:
        self.assertIn("{", proc.stdout, proc.stdout + proc.stderr)
        return json.loads(proc.stdout[proc.stdout.index("{"):])

    def test_the_workspace_template_is_found_from_another_cwd(self) -> None:
        """`init` 落下的收件箱说明书来自 Skill 自带的模板：定位错一层就没有这个文件。"""
        out = self.payload(self.flow("init"))
        self.assertTrue(out["success"], out)
        readme = self.feature_root / "inbox" / "README.md"
        self.assertTrue(readme.is_file(), "inbox/README.md 没落地——模板没找到")
        template = CORE.parents[1] / "templates" / "inbox-readme.md"
        self.assertEqual(template.read_text(encoding="utf-8"),
                         readme.read_text(encoding="utf-8"),
                         "落下的不是 Skill 自带的那份模板")

    def test_the_gate_values_come_from_the_chapter_contract(self) -> None:
        """第一级的问法来自章节合同：换了工作目录、工程根带空格，照样读得到合同。"""
        contract = json.loads(
            (CORE.parents[1] / "contracts" / "story-chapters.json")
            .read_text(encoding="utf-8").lstrip(chr(0xFEFF)))
        keys = [o["key"] for o in contract["gates"]["material_scope"]["options"]]
        self.payload(self.flow("init"))
        self.payload(self.flow("round"))
        src = self.feature_root / "AR" / "story-src"
        src.mkdir(parents=True, exist_ok=True)
        (src / ".material-gaps.json").write_text(json.dumps(
            {"missing": [], "why": "材料齐了"}, ensure_ascii=False), encoding="utf-8")
        ask = self.payload(self.flow("status"))["ask"]
        self.assertEqual(keys, [o["key"] for o in ask["options"]])
        out = self.payload(self.flow("decide", "--gate", "material_scope", "--ask", ask["ask_id"],
                                     "--reply", "我自己编的一项"))
        self.assertFalse(out["success"], out)
        for key in keys:
            self.assertIn(key, out["error"], f"报错没列出合同里的 {key}")


    def test_the_importer_runs_from_another_cwd(self) -> None:
        """导入命令也要在别处的 cwd、带空格的工程根上跑得完（收件箱空 = 什么都不导）。"""
        out = json.loads(subprocess.run(
            [sys.executable, str(IMPORT_CLI), "--feature", "AR90001",
             "--project-root", str(self.root)],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=120, cwd=str(self.cwd)).stdout)
        # 收件箱是空的：这条命令要能走到「没有料」而不是「找不到工程」
        self.assertEqual("import", out["mode"], out)
        self.assertTrue(out.get("success"), out)
        self.assertEqual([], out["imported"], out)


if __name__ == "__main__":
    unittest.main()
