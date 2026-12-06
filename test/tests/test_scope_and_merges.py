# -*- coding: utf-8 -*-
"""两种范围命令与提示词的当前承接者（S13：R6、补审 R2/R3）。

这些判据判的是**实际加载的页面/规则里写了什么**：同一需求用「本次只要 A」与
「要求完整设计 A、B 而先做 A」两条命令时，作者读到的预期必须不同；update 的主动意见
与「先问后记」次序不能互相打架；错误恢复与委派只指向当前 Story、蓝图与原话承担者。
"""
from __future__ import annotations

import unittest
from ext_workspace import DEV_EXT

SKILL = DEV_EXT / "base" / "skills" / "story"


def read(rel: str) -> str:
    return (SKILL / rel).read_text(encoding="utf-8")


def read_ext(rel: str) -> str:
    return (DEV_EXT / "base" / rel).read_text(encoding="utf-8")


class ErrorsAndDelegationPointAtCurrentBearers(unittest.TestCase):
    """补审 R3：错误恢复与委派不再指向已退出的 Story Review / 决策登记，保留的投影与独审仍在。"""

    def test_s42_blueprint_example_is_neutral_and_retired_scope_gate_phrases_are_gone(self) -> None:
        """S42：蓝图作者 story_details 示例中性化并可解析；初析/设计/更新/主入口退出旧 reopen 口令。"""
        author = read_ext("hooks/blueprint/author.md")
        for prefilled in ("detail-balance-cache", "余额缓存有效期", "余额缓存 5 分钟", "切换账号时清空", "flow:balance-cache"):
            self.assertNotIn(prefilled, author, f"hooks/blueprint/author.md 仍残留预填项目结论「{prefilled}」")
        # S42 R3：story_details YAML 示例本身须可被解析且 kind 为单个合法枚举值（不得用竖线拼接）
        import re, yaml
        m = re.search(r"```yaml\s*\n(story_details:[\s\S]*?)\n```", author)
        self.assertIsNotNone(m, "hooks/blueprint/author.md 缺少 story_details YAML 示例")
        parsed = yaml.safe_load(m.group(1))
        self.assertIsInstance(parsed, dict)
        item = parsed["story_details"][0]
        self.assertIn("evidence_refs", item)
        self.assertIn(item["kind"], {"data_policy", "configuration", "event", "special_design"})
        self.assertNotIn("|", str(item["kind"]))
        for rel in ("SKILL.md", "rules/init_analysis.md", "phases/design.md", "phases/update.md"):
            self.assertNotIn("reopen", read(rel), f"{rel} 仍残留已退役口令「reopen」")
        self.assertTrue((SKILL / "scripts/core/story/review-report-contract.mjs").is_file())
        self.assertTrue((SKILL / "scripts/core/story/independent-review.mjs").is_file())


if __name__ == "__main__":
    unittest.main()