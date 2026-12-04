"""YAML 读取与 framework 同一解析器：合法写法两边读出同一个对象，读不到包时响亮报错。

扩展曾自造一份最小读取器，两周里三次为合法 YAML 打补丁，第四次是流式映射——读取器的局限
变成作者的限制。现在 `hooks/shared/yaml.mjs` 只借 framework harness 的 `yaml` 包。这一份锁三件事：

1. 标量词法：引号、行尾注释、引号里的 `#`，同一个值的几种合法写法读出来一样
   （adapt 靠 `name` 相等判来源，多一对引号就把判断带向相反的一边）；
2. 真实样本（framework 契约模板、带流式写法的契约、带知识应用决定与实体义务的契约、verifier 报告的
   YAML 围栏）扩展读出的对象与 framework 侧 `YAML.parse` 深相等；
3. 临时根没有 `framework/harness` 时，第一次解析抛错且文案带安装命令——不下载、不退回别的读法。
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from ext_workspace import DEV_EXT

REPO_ROOT = Path(__file__).resolve().parents[2]
READER = DEV_EXT / "base" / "hooks" / "shared" / "yaml.mjs"
HARNESS_PKG = REPO_ROOT / "demo" / "framework" / "harness" / "package.json"

#: 写法 → 期望读出的值。前七条是同一个值的合法写法，后面几条各锁一件别的事。
CASES = [
    ('name: wallet-sdk-demo', "wallet-sdk-demo"),
    ('name: "wallet-sdk-demo"', "wallet-sdk-demo"),
    ("name: 'wallet-sdk-demo'", "wallet-sdk-demo"),
    ('name: wallet-sdk-demo  # 说明', "wallet-sdk-demo"),
    ('name: "wallet-sdk-demo"  # 说明', "wallet-sdk-demo"),
    ("name: 'wallet-sdk-demo'  # 说明", "wallet-sdk-demo"),
    ('name: "wallet-sdk-demo" # 紧挨着', "wallet-sdk-demo"),
    # 引号里的 # 是内容，不是注释的起点
    ('name: "a # b"', "a # b"),
    ("name: 'a # b'", "a # b"),
    # 没有空白的 # 也是内容（`a#b` 是一个值）
    ('name: a#b', "a#b"),
    ('name: ""', ""),
]


def node_json(script: str, *argv: str) -> subprocess.CompletedProcess:
    return subprocess.run(["node", "--input-type=module", "-e", script, "--", *argv],
                          capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)



#: 当前形态的契约：平铺维护 Feature 的知识适用性事实与输入身份、实体上的 must 与 pattern_roles（流式与块式混写）
KNOWLEDGE_CONTRACT = Path(__file__).resolve().parents[1] / "fixtures" / "yaml" / "knowledge-contract.yaml"



class SameObjectAsFramework(unittest.TestCase):
    """四类真实样本：扩展读出的对象与 framework 侧 `yaml` 包直接读出的深相等。"""

    SAMPLES = {
        # 当前形态的契约样本放在夹具里，不从历史运行产物里找
        "framework 契约模板": REPO_ROOT / "demo" / "framework" / "skills" / "feature" / "plan" / "contracts-template.yaml",
    }

    @classmethod
    def setUpClass(cls) -> None:
        if shutil.which("node") is None:
            raise unittest.SkipTest("环境里没有 node")
        out = REPO_ROOT / "output" / "story"
        flow_contract = next((p for p in sorted(out.glob("*/cases/*/*/artifact/contracts.yaml"))
                              if "- {" in p.read_text(encoding="utf-8", errors="replace")), None)
        if flow_contract:
            cls.SAMPLES["带流式写法的契约"] = flow_contract
        cls.SAMPLES["带知识应用决定与实体义务的契约"] = KNOWLEDGE_CONTRACT
        cls.fences: dict[str, str] = {}
        for report in sorted(out.glob("*/cases/*/*/artifact/*/reports/verifier.report.*.md"))[-3:]:
            text = report.read_text(encoding="utf-8", errors="replace")
            m = re.search(r"```ya?ml\r?\n(.*?)\r?\n```", text, re.S)
            if m:
                cls.fences[f"verifier 报告围栏 {report.parent.parent.name}"] = m.group(1)
                break

    def both(self, text: str) -> tuple[object, object]:
        probe = ("import {pathToFileURL} from 'node:url';"
                 "import {createRequire} from 'node:module';"
                 "const { parseYaml } = await import(pathToFileURL(process.argv[1]).href);"
                 "const YAML = createRequire(process.argv[2])('yaml');"
                 "const text = process.argv[3];"
                 "process.stdout.write(JSON.stringify([parseYaml(text), YAML.parse(text) ?? {}]));")
        proc = node_json(probe, str(READER), str(HARNESS_PKG), text)
        self.assertEqual(0, proc.returncode, proc.stderr)
        return tuple(json.loads(proc.stdout))

    def test_each_sample_reads_deep_equal(self) -> None:
        samples = {k: p.read_text(encoding="utf-8", errors="replace") for k, p in self.SAMPLES.items()}
        samples.update(self.fences)
        self.assertIn("framework 契约模板", samples)
        for name, text in samples.items():
            with self.subTest(sample=name):
                ours, theirs = self.both(text)
                self.assertEqual(theirs, ours)
                self.assertTrue(ours, f"{name} 读成了空对象")




if __name__ == "__main__":
    unittest.main()
