"""阶段报告目录只由原生 `featurePhaseReportsDir` 算：JS 桥（framework-access.phaseReportsDir）按同一组配置
读到原生 `featurePhaseReportsDir` 目录，或按原生行为判不了（报错）。扩展不另存一份目录规则。"""
from __future__ import annotations

import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from ext_workspace import DEV_EXT
from design_fixture import _link_dir, framework_under_test

JS = ("const m = await import(process.argv[1]); const out = process.argv.slice(2).map(r => m.phaseReportsDir(r, 'F1', 'spec'));"
      " process.stdout.write(JSON.stringify(out));")

#: 名称 → (framework.config.json 内容或 None 表示没有这个文件, features_dir)
MATRIX = {
    "没有配置文件": (None, "doc/features"),
    "空配置": ("{}", "doc/features"),
    "字段缺失、自定义需求目录": ('{"paths": {"features_dir": "specs/features"}}', "specs/features"),
    "非空自定义": ('{"paths": {"reports_dir_pattern": "audit/<feature>/<phase>"}}', "doc/features"),
    "显式空串": ('{"paths": {"reports_dir_pattern": ""}}', "doc/features"),
    "显式 null": ('{"paths": {"reports_dir_pattern": null}}', "doc/features"),
    "只有空白": ('{"paths": {"reports_dir_pattern": "   "}}', "doc/features"),
    "paths 为 null": ('{"paths": null}', "doc/features"),
    "配置不是合法 JSON": ("{ 坏了", "doc/features"),
}


class ReportsDirMatchesTheFramework(unittest.TestCase):
    def test_both_bridges_read_the_native_answer(self) -> None:
        source = framework_under_test()
        with tempfile.TemporaryDirectory() as tmp:
            roots = {}
            for name, (config, features) in MATRIX.items():
                root = Path(tmp) / f"p{len(roots)}"
                (root / features / "F1").mkdir(parents=True)
                _link_dir(source, root / "framework")
                if config is not None:
                    (root / "framework.config.json").write_text(config, encoding="utf-8")
                roots[name] = root
            js = subprocess.run(["node", "--input-type=module", "-e", JS,
                                 (DEV_EXT / "base" / "hooks" / "shared" / "framework-access.mjs").as_uri(), *map(str, roots.values())],
                                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300)
            self.assertEqual(0, js.returncode, js.stderr)
            parsed = json.loads(js.stdout)
            for (name, root), (_, features), j in zip(roots.items(), MATRIX.values(), parsed):
                with self.subTest(name):
                    if name == "配置不是合法 JSON":
                        self.assertIn("error", j, f"坏 JSON 配置应报错：{j}")
                    else:
                        self.assertIn("dir", j, f"{name} 解析失败：{j}")
                        norm = j["dir"].replace("\\", "/")
                        expected_suffix = "audit/F1/spec" if name == "非空自定义" else f"{features}/F1/spec/reports"
                        self.assertTrue(norm.endswith(expected_suffix), f"{name}: 期望后缀 {expected_suffix}，实得 {norm}")


if __name__ == "__main__":
    unittest.main()
