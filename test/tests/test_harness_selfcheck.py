"""测试装置自己的回归：调用点与定义对不对得上。

这一份的由来是一个真实的漏网：`send_scripted_reply` 改名成 `request_host_reply` 时
**调用点漏改**，任何带规划的 Case 进入 `awaiting_reply` 都会 NameError。全部既有单测
都直接调新名字，绕过了 `poll_suite` 那个唯一的生产调用点，于是一条都没响。

装置自己的代码没有编译器守着——Python 要到那一行真的执行才报 NameError，而那一行
只在实跑的某个分支上。所以这里用 AST 静态扫一遍：**每个被调用的裸名都得有出处**。
"""
from __future__ import annotations

import ast
import builtins
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = REPO_ROOT / "test" / "scripts"


def _module_names(tree: ast.Module) -> set[str]:
    """模块级能解析到的名字：import、赋值、函数、类。"""
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            for alias in node.names:
                names.add((alias.asname or alias.name).split(".")[0])
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.add(node.name)
        elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
            names.add(node.id)
        elif isinstance(node, ast.arg):
            names.add(node.arg)
        elif isinstance(node, ast.ExceptHandler) and node.name:
            names.add(node.name)
        elif isinstance(node, (ast.Global, ast.Nonlocal)):
            names.update(node.names)
    return names


class CallSitesResolve(unittest.TestCase):
    """每个被调用的裸名都得有定义——抓「改了名字忘了改调用点」。"""

    def test_every_called_name_has_a_definition(self) -> None:
        known_builtins = set(dir(builtins))
        for path in sorted(SCRIPTS.glob("*.py")):
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            defined = _module_names(tree) | known_builtins
            unresolved = sorted({
                node.func.id
                for node in ast.walk(tree)
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                and node.func.id not in defined
            })
            self.assertEqual([], unresolved,
                             f"{path.name} 调用了没有定义的名字：{unresolved}"
                             "——多半是改名时漏了调用点")


if __name__ == "__main__":
    unittest.main()
