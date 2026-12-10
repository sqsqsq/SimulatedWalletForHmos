#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""失效形态全量回归（G1）。

台账：``test/regression/failure-modes.yaml``。

回归分两段，缺一不可：

1. **夹具自检** —— 所有 ``status != retired`` 的形态都跑：反夹具必须被判 FAIL、
   正夹具必须被判 PASS。自检不过说明 checker 本身失效，比漏检更危险，整体判 FAIL。
2. **真实目标** —— 仅 ``status == fixed`` 的形态跑；``pending_capability``（目标能力
   尚未建）报 SKIP 并计数，不算失败。能力交付后把 status 改 fixed 即自动生效。
3. **责任已委派** —— ``responsibility`` 写成 ``verifier`` 或 ``behavior_test`` 的形态
   两步都不跑：它的发现者不是脚本了。回归里单列一档报出来，「这一条现在靠谁守」
   因此在每次输出里都看得见，而不是从台账里消失。

用法::

    python test/scripts/check_failure_modes.py                # 默认目标集
    python test/scripts/check_failure_modes.py --feature AR90006 --feature ISSUE-206
    python test/scripts/check_failure_modes.py --feature-root <dir>
    python test/scripts/check_failure_modes.py --self-check   # 只跑夹具自检
    python test/scripts/check_failure_modes.py --list         # 列台账

退出码：0 全部通过；1 有 FAIL；2 台账/夹具本身不可用。

口径声明（G3：计数必须带口径）：
- 「扫描机制层」= 扩展根下除 ``knowledge/`` 外的文件；代码类形态只扫 ``.mjs/.yaml/.json``
  （``.md`` 是给模型看的写作指令，允许出现形态示例）；文本类形态另注明。
- 「主叙事」= story 成品中第一个 ``## 附录`` 之前的部分；附录内的工程范围表述合法（坑 #17）。
- 「复述」规范化见 :func:`normalize`，规范化保留标识符字符。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import sys
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from pathlib import Path
from typing import Callable, Iterable

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
import design_fixture  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parents[2]
LEDGER = REPO_ROOT / "test" / "regression" / "failure-modes.yaml"
DEFAULT_EXTENSION_DIR = REPO_ROOT / "extensions"
#: 缺省的消费工程：维护仓里的 demo。开发版集成检查显式给装好开发源的工程（--project-root）。
DEFAULT_PROJECT_ROOT = REPO_ROOT / "demo"
#: 本次检查的消费工程（main 按 --project-root 设定）。执行真实脚本用它里面装好的扩展：
#: 扩展的脚本只在消费工程里跑得起来（YAML 读取借工程的 framework harness），开发源只做静态扫描。
PROJECT_ROOT = DEFAULT_PROJECT_ROOT


def executor_ext() -> Path:
    """执行器所在的扩展目录：消费工程里装的那一份。"""
    return installed_extension(PROJECT_ROOT)


def _mech_root(root: Path) -> Path:
    """机制包根：2.0 布局为 root/devops/base，2.0.6 历史布局为 root/base，旧扁平夹具返回 root。"""
    if (root / "devops" / "manifest.yaml").is_file() and (root / "devops" / "base").is_dir():
        return root / "devops" / "base"
    return root / "base" if (root / "base" / "package-manifest.yaml").is_file() else root


def executor_base() -> Path:
    """消费工程里装好的机制包目录（ext/base，旧版回退 ext）。"""
    return _mech_root(executor_ext())


def installed_extension(project_root: Path) -> Path:
    """消费工程里扩展的安装位：按它 framework.config.json 的 paths.extension_dir。"""
    config = project_root / "framework.config.json"
    rel = "doc/extensions"
    if config.is_file():
        rel = json.loads(config.read_text(encoding="utf-8")).get("paths", {}).get("extension_dir") or rel
    return project_root / rel


#: CLI 测试回流的需求产物（维护仓 doc/features）；其下 archive/ 是历轮起跑前归档，按批次分目录
RETURNED_FEATURES_DIR = REPO_ROOT / "doc" / "features"


def historical_samples(root: Path | None = None) -> list[Path]:
    """--historical 的样本：回流根下的需求目录（archive 除外），加 archive 下每个批次的需求目录；不往下递归。"""
    root = RETURNED_FEATURES_DIR if root is None else root
    samples: list[Path] = []
    if not root.is_dir():
        return samples
    for entry in sorted(root.iterdir()):
        if not entry.is_dir():
            continue
        if entry.name.casefold() == "archive":
            for batch in sorted(p for p in entry.iterdir() if p.is_dir()):
                samples.extend(p for p in sorted(batch.iterdir()) if p.is_dir())
        else:
            samples.append(entry)
    return samples

# --------------------------------------------------------------------------- #
# 通用工具
# --------------------------------------------------------------------------- #

#: 条目编号形态：两到八个大写字母 + 连字符 + 两位数字（如 SEC-01）。
ENTRY_ID_RE = re.compile(r"\b[A-Z]{2,8}-\d{2}\b")

#: 规范化时删除的标点。**刻意不含** ``. - _ /``——它们是标识符的一部分，
#: 笼统"去标点"会把 ``data_models.X.field`` 折叠成一团（坑 #16）。
_DROP_PUNCT = "，。；：、“”‘’《》〈〉！？…—～·「」『』（）()【】[]{}<>,;:!?\"'`|"
_DROP_TABLE = {ord(ch): None for ch in _DROP_PUNCT}
_WS_RE = re.compile(r"\s+")


def read_text(path: Path) -> str:
    """读文本；坏编码不静默吞（坑 #32：解析失败必须响亮）。"""
    return path.read_text(encoding="utf-8", errors="replace")


def split_lines(text: str) -> list[str]:
    """一律 ``\\r?\\n`` 分行（坑 #37）。"""
    return re.split(r"\r?\n", text)


def normalize(text: str) -> str:
    """复述判定的规范化：去空白、去句读，保留标识符与运算字符。

    这是 B1-14「机械部分唯一可实施」的规范化规则，改它就是改判据。
    """
    return _WS_RE.sub("", text).translate(_DROP_TABLE)


def similarity(a: str, b: str) -> float:
    """字符级相似度，**只用于排序提示**，不参与任何 PASS/FAIL（坑 #28）。"""
    return SequenceMatcher(None, normalize(a), normalize(b)).ratio()


def iter_files(root: Path, suffixes: tuple[str, ...], exclude_dirs: tuple[str, ...] = ()) -> list[Path]:
    out: list[Path] = []
    if not root.exists():
        return out
    for p in sorted(root.rglob("*")):
        if not p.is_file() or p.suffix not in suffixes:
            continue
        rel = p.relative_to(root).as_posix()
        if any(rel == d or rel.startswith(d + "/") for d in exclude_dirs):
            continue
        if "node_modules" in rel or "__pycache__" in rel:
            continue
        # 点开头的目录是工作件（adapt 的 `.adapt-<版本>/` 就是一例），不随包交付，
        # 与预算门同一口径；扫进去会把扫描自己写的清单当成机制层报出来
        if any(part.startswith(".") for part in p.relative_to(root).parts[:-1]):
            continue
        out.append(p)
    return out


def md_table_rows(text: str, header_contains: Iterable[str]) -> list[tuple[int, list[str]]]:
    """抽出表头包含全部给定词的 Markdown 表的数据行。

    返回 ``[(行号, 单元格列表)]``。表头按**列名**定位，不按列序（坑：列序会漂）。
    """
    want = [w for w in header_contains]
    rows: list[tuple[int, list[str]]] = []
    lines = split_lines(text)
    in_table = False
    for idx, line in enumerate(lines, start=1):
        stripped = line.strip()
        if not stripped.startswith("|"):
            in_table = False
            continue
        cells = [c.strip() for c in stripped.strip("|").split("|")]
        joined = " ".join(cells)
        if not in_table:
            if all(w in joined for w in want):
                in_table = True
            continue
        if set(joined.replace(" ", "")) <= set("-:|"):
            continue
        rows.append((idx, cells))
    return rows


def header_index(text: str, header_contains: Iterable[str]) -> list[str] | None:
    """返回匹配表的表头单元格，用于按列名取值。"""
    want = list(header_contains)
    for line in split_lines(text):
        stripped = line.strip()
        if not stripped.startswith("|"):
            continue
        cells = [c.strip() for c in stripped.strip("|").split("|")]
        if all(w in " ".join(cells) for w in want):
            return cells
    return None


def cell(cells: list[str], headers: list[str], name: str) -> str:
    for i, h in enumerate(headers):
        if name in h and i < len(cells):
            return cells[i]
    return ""


#: 附录那一行标题：`## 附录`、`## 10. 附录`、`### 附录：规约符合性` 都算。
#: 章编号由 `number` 机器铺，成文的归档件带的正是带编号那种——不认它的话，
#: 整份 story 会被当成主叙事，附录里的规约表与材料清单于是被判成泄漏。
APPENDIX_HEADING = re.compile(r"^#{1,3}\s*(?:[0-9]+[.、)]\s*)?附录")


def split_main_and_appendix(text: str) -> tuple[str, str]:
    """按第一个附录标题切主叙事与附录（M10/P07/P08 的作用域口径）。"""
    lines = split_lines(text)
    for i, line in enumerate(lines):
        if APPENDIX_HEADING.match(line.strip()):
            return "\n".join(lines[:i]), "\n".join(lines[i:])
    return text, ""


# --------------------------------------------------------------------------- #
# 结果模型
# --------------------------------------------------------------------------- #


@dataclass
class Outcome:
    ok: bool
    evidence: str = ""
    #: checker 自己没跑起来（夹具装配或执行出错）：测试基础设施失败，不算判出了形态
    infra: bool = False


@dataclass
class Ctx:
    """checker 运行上下文。

    ``knowledge_root`` 让夹具能自带 ``_knowledge/`` 规约片段，从而在不依赖真实
    知识目录的情况下验证复述类 checker。
    """

    knowledge_root: Path | None = None
    extension_root: Path | None = None
    #: 消费工程根（含 framework.config.json）：真实目标取 --project-root，夹具取夹具自己
    project_root: Path | None = None
    label: str = ""


@dataclass
class ModeResult:
    mode_id: str
    stage: str  # self_check | real_target
    target: str
    status: str  # PASS | FAIL | SKIP
    evidence: str = ""


CHECKERS: dict[str, Callable[[Path, Ctx], Outcome]] = {}


def checker(fn: Callable[[Path, Ctx], Outcome]) -> Callable[[Path, Ctx], Outcome]:
    CHECKERS[fn.__name__] = fn
    return fn


def load_constraint_entries(knowledge_root: Path | None) -> list[dict]:
    """从知识目录派生规约条目（编号 / 约束 / 处置 / 落法附注）。

    派生为空是**响亮**的：调用方据此报证据不足，而不是拿空集当通过（G7）。
    """
    entries: list[dict] = []
    if knowledge_root is None or not knowledge_root.exists():
        return entries
    for path in sorted(knowledge_root.rglob("*.md")):
        text = read_text(path)
        headers = header_index(text, ["编号", "约束"])
        if not headers:
            continue
        notes = ""
        m = re.search(r"^#+\s*落法附注\s*$", text, flags=re.MULTILINE)
        if m:
            notes = text[m.end():]
        for _, cells in md_table_rows(text, ["编号", "约束"]):
            entry_id = cell(cells, headers, "编号")
            if not ENTRY_ID_RE.fullmatch(entry_id.strip()):
                continue
            entries.append(
                {
                    "id": entry_id.strip(),
                    "constraint": cell(cells, headers, "约束"),
                    "handling": cell(cells, headers, "处置"),
                    "notes": notes,
                    "file": path.name,
                }
            )
    return entries


def sources_for(entry_id: str, entries: list[dict]) -> list[str]:
    out: list[str] = []
    for e in entries:
        if e["id"] == entry_id:
            out.extend([e["constraint"], e["handling"]])
            if e["notes"]:
                out.append(e["notes"])
    return [s for s in out if s]


# --------------------------------------------------------------------------- #
# 机制层 checker（target=mechanism，root = 扩展根或夹具目录）
# --------------------------------------------------------------------------- #

CODE_SUFFIXES = (".mjs", ".js", ".py", ".yaml", ".yml", ".json")
TEXT_SUFFIXES = (".md",)
ALL_SUFFIXES = CODE_SUFFIXES + TEXT_SUFFIXES
#: 不属于机制层、机制层判据不适用的目录。
#: - ``knowledge``：知识层，它的域前缀、条目编号、路径本来就是内容。
#: - ``adapt``：``story adapt`` 在目标工程就地生成的工作目录（两棵树清单、备份、方案、
#:   安装记录）。它按定义会照录目标工程的知识标识、层名与绝对路径，扫它等于把运行产物
#:   当交付件判；SKILL 明写「包不交付它」，机制类文件也不会落在这里。
NON_MECHANISM_DIRS = ("knowledge", "devops/knowledge", "_knowledge", "adapt", "examples", "base/examples", "devops/base/examples", "adapters", "devops/adapters")


#: 占位前缀：刻意表示「任意域」的示例编号，不是硬编码（`XXX-01` 这类）。
PLACEHOLDER_PREFIX_RE = re.compile(r"^(X{2,}|N{2,}|A{2,}|YYY|ZZZ)$")


def activation_names(root: Path) -> dict:
    """从 2.0 业务知识清单（``devops/knowledge/manifest.yaml``）派生「真实存在的知识标识」集合。

    这是判「硬编码」与「悬空引用」的基准：**能在清单里查到的就是真实标识**，
    机制层写它就是把知识内容抄了一份；**查不到却长得像的**是死判据，更糟。

    自己也从清单派生——写死一份清单来查「有没有写死清单」，那就滑稽了。
    """
    know_root = root / "devops" / "knowledge"
    manifest = know_root / "manifest.yaml"
    if not manifest.is_file() and (root / "devops" / "manifest.yaml").is_file():
        cand = executor_ext() / "devops" / "knowledge"
        if (cand / "manifest.yaml").is_file():
            know_root = cand
            manifest = cand / "manifest.yaml"
    if not manifest.is_file():
        return {"entries": set(), "prefixes": set(), "slugs": set(), "paths": set(), "derived": False}
    try:
        data = yaml.safe_load(read_text(manifest)) or {}
    except yaml.YAMLError:
        return {"entries": set(), "prefixes": set(), "slugs": set(), "paths": set(), "derived": False}
    import posixpath
    listed = data.get("entries") or []
    slugs, entries, prefixes, paths = set(), set(), set(), set()
    for item in listed:
        if isinstance(item, dict) and item.get("enabled") is False:
            continue
        rel = (item.get("path", "") if isinstance(item, dict) else str(item)).replace("\\", "/").lstrip("./")
        if not rel:
            continue
        norm_rel = posixpath.normpath(rel).lstrip("./")
        paths.add(norm_rel)
        slug = norm_rel.rsplit("/", 1)[-1].removesuffix(".md")
        if slug.lower() not in ("readme", "index"):
            slugs.add(slug)
        f = know_root / norm_rel
        if not f.exists():
            continue
        text = read_text(f)
        headers = header_index(text, ["编号", "约束"])
        if not headers:
            continue
        for _, cells in md_table_rows(text, ["编号", "约束"]):
            eid = cell(cells, headers, "编号").strip()
            if ENTRY_ID_RE.fullmatch(eid):
                entries.add(eid)
                prefixes.add(eid.split("-")[0])
    return {"entries": entries, "prefixes": prefixes, "slugs": slugs, "paths": paths, "derived": bool(slugs)}


@checker
def m01_hardcoded_domain_prefix(root: Path, ctx: Ctx) -> Outcome:
    """机制层不得出现真实知识标识的字面（域/条目/文件名应运行期派生）。

    口径（G3）：

    - **扫描面**：机制层（扩展根下除 ``knowledge/`` 外）的**代码与 Markdown 全部**。
      早先只扫代码、放过 ``.md``（理由是「写作指令允许出现形态示例」），结果 16 处硬编码里
      有 10 处藏在 ``.md`` 中全部逃检——注入件恰恰是模型直接读到的东西，它写死了域名，
      新增一个域时模型就照着旧清单干活。
    - **计**：能在激活清单里查到的**真实条目编号**与**知识文件 slug**；
    - **不计**：① 占位形态（``XXX-01``——刻意表示任意域，正是不硬编码的写法）；
      ② 注释/说明中作为**反例**出现的（同行含「不写」「禁止」「反例」「改为」等否定词）；
      ③ 清单派生不出来时不判（报证据不足，不拿空集当通过）。
    """
    names = activation_names(root)
    if not names["derived"]:
        return Outcome(True, "激活清单派生不出知识标识（证据不足，不判）")

    negation = re.compile(r"不写|不得|禁止|反例|改为|改用|换成|已退役|不是|别写")
    hits = []
    for path in iter_files(root, ALL_SUFFIXES, NON_MECHANISM_DIRS):
        rel = path.relative_to(root).as_posix()
        if rel in ("manifest.yaml", "devops/manifest.yaml"):
            continue   # 激活清单**就是**登记文件名的地方，它不是「抄了一份」
        for n, line in enumerate(split_lines(read_text(path)), start=1):
            if negation.search(line):
                continue
            for m in ENTRY_ID_RE.finditer(line):
                if PLACEHOLDER_PREFIX_RE.match(m.group(0).split("-")[0]):
                    continue
                if m.group(0) in names["entries"]:
                    hits.append(f"{rel}:{n} 条目编号 `{m.group(0)}`")
            for slug in names["slugs"]:
                if re.search(rf"\b{re.escape(slug)}\b", line):
                    hits.append(f"{rel}:{n} 知识文件名 `{slug}`")
                    break
    if hits:
        return Outcome(False, "机制层写死了知识标识：" + "；".join(hits[:6]))
    return Outcome(
        True,
        f"机制层零知识标识字面（基准：{len(names['entries'])} 条目 / {len(names['slugs'])} 文件）",
    )


@checker
def m17_dangling_knowledge_reference(root: Path, ctx: Ctx) -> Outcome:
    """机制层引用的知识标识必须在激活清单里真实存在。

    比硬编码更糟的一类：写着 ``TEL-05``、``app-lifecycle-config`` 这种**查无此物**的编号与
    文件名，模型照着它去找判定基准，找不到就只能自己编。实测这类死判据在注入件里存活了
    很久——因为没有任何检查会去核对「这个编号真的有吗」。

    口径（G3）：只判**两类明确的引用**，不做形态猜测（猜测会把脚本名、目录名一并误报）——
    ① 编号：前缀在册（说明它确实指某个已激活的域）而编号查不到；
    ② 显式写出的 ``knowledge/xxx.md`` 路径，其文件不在激活清单。
    占位形态不计。
    """
    names = activation_names(root)
    if not names["derived"]:
        return Outcome(True, "激活清单派生不出知识标识（证据不足，不判）")

    hits = []
    for path in iter_files(root, ALL_SUFFIXES, NON_MECHANISM_DIRS):
        rel = path.relative_to(root).as_posix()
        for n, line in enumerate(split_lines(read_text(path)), start=1):
            # a) 编号：前缀在册说明它确实指某个已激活的域，编号却查不到 = 死判据
            for m in ENTRY_ID_RE.finditer(line):
                eid = m.group(0)
                if PLACEHOLDER_PREFIX_RE.match(eid.split("-")[0]):
                    continue
                if eid.split("-")[0] in names["prefixes"] and eid not in names["entries"]:
                    hits.append(f"{rel}:{n} 编号 `{eid}` 在激活清单里不存在（死判据）")
            # b) 显式的知识文件路径引用：写出来了就必须按完整规范化相对路径真的在册（同名不同目录仍拦截）。
            #    取整个路径，扩展根下 knowledge/ 或 devops/knowledge/ 起头的才是业务知识文件。
            import posixpath
            for pm in re.finditer(r"[\w./-]*knowledge/[\w./-]+\.md", line):
                raw_p = pm.group(0).replace("\\", "/")
                norm_p = raw_p.lstrip("./").removeprefix("doc/extensions/").removeprefix("devops/")
                if not norm_p.startswith("knowledge/"):
                    continue
                rel_under_know = posixpath.normpath(norm_p[len("knowledge/"):]).lstrip("./")
                if rel_under_know == "README.md":
                    continue
                if rel_under_know not in names["paths"]:
                    hits.append(f"{rel}:{n} 知识路径 `{pm.group(0)}` 不在激活清单（规范路径 `{rel_under_know}`）")
    if hits:
        return Outcome(False, "引用了不存在的知识标识：" + "；".join(hits[:6]))
    return Outcome(True, "机制层引用的知识标识全部在册")


@checker
def m18_knowledge_boundary_leak(root: Path, ctx: Ctx) -> Outcome:
    """知识文件越出自己的边界。

    四种形态，全部由激活清单与目录结构派生（AGENTS.md §3「知识不含维护信息，定位只写一处」）：
    ① 项目知识引用在册规约编号（时机与要求归规约）；② 任一知识文件指向机制
    （manifest / hooks 等目录——维护坐标不进知识）；③ 规约携带源码路径；④ 阶段消费矩阵。

    判定不在这里重实现：经 ``run_self_check.mjs`` 调消费工程里装好的真实 ``selfCheck``，退出码与
    问题清单即结论。夹具是自带 ``framework.config.json``（``extension_dir: "."``）的迷你扩展根，把它当
    工程根传入；真实目标用 ``--project-root`` 给的消费工程（扩展根由它的配置解析）。
    """
    runner = REPO_ROOT / "test" / "scripts" / "run_self_check.mjs"
    if not runner.exists():
        return Outcome(False, "缺自检脚本 run_self_check.mjs")
    project_root = ctx.project_root
    if project_root is None or not (project_root / "framework.config.json").is_file():
        return Outcome(False, f"消费工程根下没有 framework.config.json：{project_root}")
    proc = subprocess.run(
        ["node", str(runner), str(project_root), str(executor_ext())],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
        cwd=str(REPO_ROOT),
    )
    if proc.returncode == 2:
        return Outcome(False, f"知识派生失败（不当作通过）：{proc.stderr.strip() or proc.stdout.strip()}")
    problems = [l.strip() for l in split_lines(proc.stdout) if l.strip()]
    if proc.returncode != 0 or problems:
        return Outcome(False, "知识边界泄漏：" + "；".join(problems[:6]))
    return Outcome(True, "全部激活知识文件边界自检 0 问题")


@checker
def m02_test_case_features(root: Path, ctx: Ctx) -> Outcome:
    """机制层不得出现测试数据（反过拟合）。

    消费模型会直接打开脚本读。注释里的测试数据就成了它照着写的样板，
    测出来的是「照抄那一次」而不是「在未知需求上做对」。

    四种形态，词表都从配置与 Case 目录取，不写死：
      · 需求单号（`AR-1234` 这类形态）；
      · 业务特征词（补充文档名、资产目录名——它们会变成路径）；
      · Case 名与 suite 前缀（配置里登记的那些）；
      · 某次运行的计数（「实测 3 处」这类）；
      · 轮次叙述（「两跑的作者都…」「一次真实实跑说明了…」——不带数字也算）；
      · 历史与替代叙述（「早先…」「三态勾选块退场」——讲这段以前怎么样）；
      · 以错误为参照的指路（「不必去读 Y」——正确的位置本身就是答案）。

    「不在 X 下」这一形状不入词表：它同时覆盖规则本身的禁止（`不在归档目录下造副本`），
    机械分不开，归评审按 `AGENTS.md` §3「机制层零测试特征」逐句读。

    后两样与前四样同一类：**非当前信息进了交付面**。它们的家在 `test/`
    的方案、评审与提交说明里，那里正需要说清「为什么改」。

    豁免按语境登记，逐条具名（见 `M02_EXEMPT`）：产品动作本身用这些词、
    合同数据里的业务项。
    """
    case_ids = re.compile(r"\b(AR|SR|RR|DTS|ISSUE)-?\d{3,}\b|\bAC-[A-Z]\d+\b")
    run_counts = re.compile(r"(实测|首跑|上一版|曾经|改动前)[^。；\n]{0,12}?\d")
    # 轮次叙述：不带数字也算。「两跑的作者都…」「一次真实实跑说明了…」都是维护痕迹，
    # 交付面用现在时讲道理就够。`上一轮` 不在列——那是流程概念（round 开出的上一轮）。
    run_narrative = re.compile(r"实跑|首跑|[一二三四五六七八九十两]跑|[两三四]轮(?!次)")
    # 历史与替代叙述：讲这段以前怎么样、什么退场了。只收有区分力的字面——
    # 「旧的」「不在 X 下」这类同时覆盖规则本身的禁止（`不读旧 story`、
    # `不在归档目录下造副本`），机械分不开，那一类归评审按 AGENTS §3「机制层零测试特征」逐句读。
    # 「此前」不入词表：「复核此前提出的问题」讲的是当前运行里的先后，是不是维护历史要按上下文读，归评审。
    history = re.compile(r"早先|原先|曾经|迁移期|不再是|退场")
    # 「不必去读源码」这类：正确的位置本身就是答案，不用拿错误当参照。
    negative_pointer = re.compile(r"不必去|不要去|别去")
    business_words = _case_business_words()
    case_names = _case_and_suite_names()
    numbers = _case_numbers()
    hits = []
    # 知识是目标仓的业务内容，但示例与写法不该照着测试用例写：业务名在知识里出现同样点名。
    knowledge = root / "knowledge"
    for path in (iter_files(knowledge, ALL_SUFFIXES) if knowledge.is_dir() else []):
        rel = path.relative_to(root).as_posix()
        for n, line in enumerate(split_lines(read_text(path)), start=1):
            hit_word = next((w for w in business_words if w in line), None)
            if hit_word:
                hits.append(f"{rel}:{n} 测试数据「{hit_word}」")
    for path in iter_files(root, ALL_SUFFIXES, NON_MECHANISM_DIRS):
        rel = path.relative_to(root).as_posix()
        for n, line in enumerate(split_lines(read_text(path)), start=1):
            m = case_ids.search(line)
            if m:
                hits.append(f"{rel}:{n} `{m.group(0)}`")
                continue
            m = run_counts.search(line)
            if m:
                hits.append(f"{rel}:{n} 运行计数「{m.group(0)}」")
                continue
            m = run_narrative.search(line)
            if m:
                hits.append(f"{rel}:{n} 轮次叙述「{m.group(0)}」——交付面用现在时讲道理，"
                            "不讲哪一跑发生过什么")
                continue
            if not _m02_exempt(rel, line):
                m = history.search(line)
                if m:
                    hits.append(f"{rel}:{n} 历史叙述「{m.group(0)}」——"
                                "只写现在是什么、为什么这样；为什么改写在方案与评审里")
                    continue
                m = negative_pointer.search(line)
                if m:
                    hits.append(f"{rel}:{n} 以错误为参照「{m.group(0)}」——"
                                "直接给出正确的位置或做法，它本身就是答案")
                    continue
            hit_word = next((w for w in business_words if w in line), None) \
                or next((w for w in case_names if w in line), None) \
                or next((w for w in numbers if path.suffix == ".md"
                         and re.search(rf"(?<!\d){re.escape(w)}", line)), None)
            if hit_word:
                hits.append(f"{rel}:{n} 测试数据「{hit_word}」")
    if hits:
        return Outcome(False, "机制层出现测试数据：" + "；".join(hits[:5]))
    return Outcome(True,
                   f"机制层零测试数据（业务词 {len(business_words)}、Case 与 suite 名 {len(case_names)}）")


#: M02 的豁免，逐条具名。词表是兜底，判断归评审——所以豁免也具名，不写成通配。
M02_EXEMPT = (
    # 产品动作本身就叫这个：`/story restore` 恢复到上一版。
    ("skills/story/SKILL.md", "上一版"),
    # adapt 面对的是目标工程里可能真的存在的旧目录。
    ("skills/story-adaptation/SKILL.md", "退场"),
)


def _m02_exempt(rel: str, line: str) -> bool:
    """这一行按语境豁免吗——文件与词一起登记，避免整份文件开天窗。"""
    return any(f in rel and w in line for f, w in M02_EXEMPT)


def _case_and_suite_names() -> list[str]:
    """Case 目录名、`case.yaml` 里的 id 与 suite 前缀——**从配置取，不写死**。

    机制层出现它们，就是它照着某一轮的测试装置写的。
    """
    names: set[str] = set()
    cases_dir = REPO_ROOT / "test" / "cases"
    if cases_dir.is_dir():
        for case_yaml in cases_dir.glob("*/case.yaml"):
            names.add(case_yaml.parent.name)
            try:
                data = yaml.safe_load(read_text(case_yaml)) or {}
            except yaml.YAMLError:
                continue
            if isinstance(data, dict) and data.get("id"):
                names.add(str(data["id"]))
    config = REPO_ROOT / "test" / "config" / "test.yaml"
    if config.is_file():
        try:
            data = yaml.safe_load(read_text(config)) or {}
        except yaml.YAMLError:
            data = {}
        for item in ((data.get("cli") or {}).get("configurations") or []):
            for key in ("id", "model"):
                if isinstance(item, dict) and item.get(key):
                    names.add(str(item[key]))
    names.add("story-suite-")
    return sorted(n for n in names if len(n) >= 6)


def _case_numbers() -> list[str]:
    """用例立场、答案卷与更新输入里的业务数值（数字加单位）：机制层出现同一个数值，就是照着用例写的。"""
    cases_dir = REPO_ROOT / "test" / "cases"
    found: set[str] = set()
    unit = re.compile(r"\d+\s?(?:元|小时|h|分钟|天|次|秒|个月)")
    for case_yaml in cases_dir.glob("*/case.yaml"):
        root = case_yaml.parent
        for f in (case_yaml, root / "interaction-script.yaml", root / "meeting-answer-key.md",
                  *(root / "update-inputs").glob("*.md")):
            if f.is_file():
                found.update(m.group(0) for m in unit.finditer(read_text(f)))
    # 小次数（「3 次」）是日常写法，不是用例特征
    return sorted(w for w in found if not (w.endswith("次") and int(re.match(r"\d+", w).group(0)) < 10))


def _golden_titles(golden: Path | None = None) -> list[str]:
    """金样与候选样稿的业务名：大标题去掉单号与括注。

    几种布局都认：根下的 `story-*.md` 与 `*/README.md`、按 Case 分目录的 `<case>/AR/story.md`，
    以及 2.x 的更新稿 `<case>/update/AR/story.md`（同样兼容其他情景目录）。标题可位于元数据之后。单号按形态去掉（字母开头、可带连字符的编号），不只认 `AR` 前缀。
    """
    golden = golden or REPO_ROOT / "test" / "golden"
    names: set[str] = set()
    for f in [*(f for f in golden.glob("story-*.md") if "说明" not in f.name), *golden.glob("*/README.md"),
              *golden.glob("*/AR/story.md"), *golden.glob("*/*/AR/story.md")]:
        first = next((line for line in split_lines(read_text(f)) if line.startswith("# ")), "")
        if not first:
            continue
        name = re.sub(r"^#\s*(?:[A-Za-z]+-?\d+\s*)?", "", first).split("（")[0].split("：")[0].strip()
        if len(name) >= 4 and re.search(r"[\u4e00-\u9fff]", name):
            names.add(name)
    return sorted(names)


def _case_business_words() -> list[str]:
    """从测试 Case 派生业务特征词；派生不到就只用单号形态（不硬编码业务名）。

    取的是**会变成路径的那些名字**：人给的补充文档（文件名会成为
    `assets/<stem>/` 目录名与导入后的小节名）与工作区里已有的资产目录。
    机制层出现这类词，就是它照着某一轮的测试数据写死了。
    """
    cases_dir = REPO_ROOT / "test" / "cases"
    words: set[str] = set()
    if not cases_dir.exists():
        return []
    for case_yaml in cases_dir.glob("*/case.yaml"):
        try:
            yaml.safe_load(read_text(case_yaml))
        except yaml.YAMLError:
            continue
        case_root = case_yaml.parent
        for material in (*(case_root / "supplements").glob("*"),
                         *(case_root / "workspace" / "inbox").glob("*")):
            stem = material.stem
            if len(stem) >= 4 and not stem.startswith("."):
                words.add(stem)
        for asset_dir in (case_root / "workspace").rglob("assets/*"):
            if asset_dir.is_dir() and len(asset_dir.name) >= 4:
                words.add(asset_dir.name)
    words.update(_golden_titles())
    return sorted(w for w in words if re.search(r"[\u4e00-\u9fff]", w))


@checker
def m03_hardcoded_layer_names(root: Path, ctx: Ctx) -> Outcome:
    """机制层不得写死架构外层目录名（层清单从架构 DSL 派生）。"""
    layer_re = re.compile(r"\b0[1-9]-[A-Z][A-Za-z]{3,}\b")
    hits = []
    for path in iter_files(root, ALL_SUFFIXES, NON_MECHANISM_DIRS):
        for n, line in enumerate(split_lines(read_text(path)), start=1):
            m = layer_re.search(line)
            if m:
                hits.append(f"{path.relative_to(root).as_posix()}:{n} `{m.group(0)}`")
    if hits:
        return Outcome(False, "机制层写死层名：" + "；".join(hits[:5]))
    return Outcome(True, "机制层零层名字面")


@checker
def m04_source_repo_coupling(root: Path, ctx: Ctx) -> Outcome:
    """交付件不得依赖绝对路径、来源仓 git 历史或外部工程路径。"""
    patterns = [
        (re.compile(r"\b[A-Za-z]:[\\/]"), "绝对路径"),
        (re.compile(r"/(home|Users)/[A-Za-z0-9_.-]+/"), "用户目录"),
        (re.compile(r"\bgit\s+(show|log|checkout)\b"), "git 历史引用"),
        (re.compile(r"\bbackup/[A-Za-z0-9._-]+"), "备份分支引用"),
        (re.compile(r"\b[0-9a-f]{40}\b"), "提交 SHA"),
    ]
    hits = []
    for path in iter_files(root, ALL_SUFFIXES, NON_MECHANISM_DIRS):
        rel = path.relative_to(root).as_posix()
        for n, line in enumerate(split_lines(read_text(path)), start=1):
            for pat, why in patterns:
                if pat.search(line):
                    hits.append(f"{rel}:{n} {why}")
                    break
    if hits:
        return Outcome(False, "交付件耦合来源环境：" + "；".join(hits[:5]))
    return Outcome(True, "交付件零来源耦合")


@checker
def m05_crlf_unsafe_split(root: Path, ctx: Ctx) -> Outcome:
    """按 ``\\n`` 切行在 CRLF 文件上静默零命中；一律 ``/\\r?\\n/``。"""
    bad = [
        re.compile(r"""\.split\(\s*['"]\\n['"]\s*\)"""),
        re.compile(r"\.split\(\s*/\\n/"),
    ]
    hits = []
    for path in iter_files(root, (".mjs", ".js"), NON_MECHANISM_DIRS):
        for n, line in enumerate(split_lines(read_text(path)), start=1):
            if any(p.search(line) for p in bad):
                hits.append(f"{path.relative_to(root).as_posix()}:{n}")
    if hits:
        return Outcome(False, "CRLF 不安全分行：" + "；".join(hits[:5]))
    return Outcome(True, "分行一律 CRLF 安全")


@checker
def m06_silent_empty_derivation(root: Path, ctx: Ctx) -> Outcome:
    """知识派生模块在派生为空时必须出声（throw），不得返回空集蒙混。

    **认的是「谁把激活清单变成派生值」**，不是文件名：派生实现拆进多个模块
    之后，只认文件名会漏掉真正派生的那几个模块，而门禁照样报通过；而按目录一刀切
    又会把渲染与校验也算进来——它们返回空列表是「没问题」，不是「没派生出来」。

    命令入口不在此列：它的出声方式是非零退出码，不是 throw。

    Python 侧同一类：读 JSON / YAML 时把解析失败（``ValueError`` / ``YAMLError``）接住后
    静默返回空值、``pass`` 或 ``continue``——坏了的文件被当成「没写」，后面每一步都在错的前提上走。
    文件不在（``OSError``）返回空值是另一件事，不在此列。
    """
    parse_fail = re.compile(r"^\s*except\b.*(?:ValueError|JSONDecodeError|YAMLError).*:\s*$")
    swallow = re.compile(r"^\s*(?:return(?:\s+(?:None|\[\]|\{\}|''|\"\"|0|False))?|pass|continue)\s*$")
    parses = re.compile(r"json\.loads?|yaml\.safe_load|parse_yaml")
    for path in iter_files(root, (".py",), NON_MECHANISM_DIRS):
        lines = split_lines(read_text(path))
        for i, line in enumerate(lines[:-1]):
            if not (parse_fail.match(line) and swallow.match(lines[i + 1])):
                continue
            # 往上找到同缩进的 try，看 try 块里读的是不是 JSON / YAML
            indent = len(line) - len(line.lstrip())
            j = i - 1
            while j >= 0 and not (lines[j].strip() == "try:" and len(lines[j]) - len(lines[j].lstrip()) == indent):
                j -= 1
            if j >= 0 and parses.search("\n".join(lines[j:i])):
                return Outcome(False, f"{path.relative_to(root).as_posix()}:{i + 1} 读 JSON/YAML 失败后静默当成没有")
    derives = re.compile(r"knowledgeFiles|activeKnowledge|parseManifest")
    targets = [p for p in iter_files(root, (".mjs",), ())
               if "knowledge" in p.name or "knowledge" in p.parent.name]
    targets = [p for p in targets
               if derives.search(read_text(p)) and "process.argv[1]" not in read_text(p)]
    if not targets:
        return Outcome(True, "无知识派生模块（不适用）")
    for path in targets:
        text = read_text(path)
        if "throw" not in text:
            return Outcome(False, f"{path.name} 无 throw：派生为空时会静默返回")
        if not re.search(r"派生为空|derivation is empty|激活清单", text):
            return Outcome(False, f"{path.name} 缺少派生为空的出声文案")
    return Outcome(True, f"{len(targets)} 个派生模块均在空结果时出声")


@checker
def m07_exact_heading_selector(root: Path, ctx: Ctx) -> Outcome:
    """章节取材须为候选词根数组 + 回落读整篇，禁止精确标题选择器。"""
    contracts = [p for p in iter_files(root, (".json",), ()) if "chapters" in p.name]
    if not contracts:
        return Outcome(True, "无章节合同（不适用）")
    for path in contracts:
        try:
            data = json.loads(read_text(path))
        except json.JSONDecodeError as exc:
            return Outcome(False, f"{path.name} 解析失败：{exc}")
        for ch in data.get("chapters", []):
            for inp in ch.get("inputs", []):
                section = inp.get("section")
                if section is None:
                    continue
                if not isinstance(section, list):
                    return Outcome(
                        False,
                        f"{path.name} 章节 {ch.get('id')} 的 section 不是候选词根数组（精确标题选择器）",
                    )
    return Outcome(True, "章节取材均为候选词根数组")


@checker
def m08_whole_file_sha_lock(root: Path, ctx: Ctx) -> Outcome:
    """模式基线守恒须分正文与元数据，不得整文件 SHA 绑死。"""
    hits = []
    for path in iter_files(root, CODE_SUFFIXES, NON_MECHANISM_DIRS):
        text = read_text(path)
        if "design-patterns" not in text and "pattern" not in path.name:
            continue
        if not re.search(r"sha256|SHA-256", text):
            continue
        if not re.search(r"frontmatter|front_matter|body|正文", text):
            hits.append(path.name)
    if hits:
        return Outcome(False, "模式守恒整文件 SHA 绑死（未分正文/元数据）：" + "、".join(hits))
    return Outcome(True, "模式守恒分正文与元数据")


@checker
def m09_dangling_cross_reference(root: Path, ctx: Ctx) -> Outcome:
    """跨文件相对引用必须真实存在：按文件自身位置解析。"""
    link_re = re.compile(r"\[[^\]]*\]\((\.{1,2}/[^)#\s]+)\)")
    hits = []
    for path in iter_files(root, TEXT_SUFFIXES, NON_MECHANISM_DIRS):
        for n, line in enumerate(split_lines(read_text(path)), start=1):
            for m in link_re.finditer(line):
                target = (path.parent / m.group(1)).resolve()
                if not target.exists():
                    hits.append(f"{path.relative_to(root).as_posix()}:{n} → {m.group(1)}")
    if hits:
        return Outcome(False, "悬空引用：" + "；".join(hits[:5]))
    return Outcome(True, "跨文件引用全部可达")


@checker
def m10_unscoped_identifier_scan(root: Path, ctx: Ctx) -> Outcome:
    """归档件红线扫描必须限定作用域（附录内工程范围表述合法）。"""
    targets = [p for p in iter_files(root, (".mjs", ".js"), ()) if re.search(r"lint|merge|scan|story-check", p.name)]
    if not targets:
        return Outcome(True, "无归档件扫描实现（不适用）")
    for path in targets:
        text = read_text(path)
        if not re.search(r"scanLocalPaths|localPathRe|仓内路径", text):
            continue
        if not re.search(r"EXEMPT|豁免|排除|附录|scope", text, flags=re.IGNORECASE):
            return Outcome(False, f"{path.name} 的仓内标识扫描无作用域排除")
    return Outcome(True, "归档件扫描均有作用域排除")


@checker
def m13_numeric_form_quota(root: Path, ctx: Ctx) -> Outcome:
    """数字计数不得进入写作命令或 PASS 条件（计数只作诊断）。"""
    quota_re = re.compile(r"(至少|不少于|必须有|须有)\s*[0-9一二三四五六七八九十]+\s*(张|个|条|段|处)?\s*(表|图|流程图|列表|小节|段落)")
    hits = []
    for path in iter_files(root, TEXT_SUFFIXES, NON_MECHANISM_DIRS):
        for n, line in enumerate(split_lines(read_text(path)), start=1):
            m = quota_re.search(line)
            if m:
                hits.append(f"{path.relative_to(root).as_posix()}:{n} `{m.group(0)}`")
    if hits:
        return Outcome(False, "写作指令含形式配额：" + "；".join(hits[:5]))
    return Outcome(True, "写作指令零形式配额")


@checker
def _exported_names(text: str):
    """一个模块导出了哪些名字：`export function/const/class X` 与尾部 `export { A, B }`。"""
    for n, line in enumerate(split_lines(text), start=1):
        m = re.match(r"\s*export\s+(?:async\s+)?(?:function|const|class)\s+([A-Za-z_$][\w$]*)", line)
        if m:
            yield m.group(1), n
            continue
        m = re.match(r"\s*export\s*\{([^}]*)\}", line)
        if m:
            for part in m.group(1).split(","):
                name = part.split(" as ")[0].strip()
                if name:
                    yield name, n


def _test_domain_code() -> list[Path]:
    """测试域的代码文件——给测试用的导出是真消费者，不是死代码。"""
    base = REPO_ROOT / "test"
    if not base.exists():
        return []
    out = []
    for p in base.rglob("*"):
        if p.suffix in (".mjs", ".js", ".py") and not any(
                part in {"__pycache__", "design", "output", "fixtures"} for part in p.parts):
            out.append(p)
    return out


@checker
def m16_patch_residue(root: Path, ctx: Ctx) -> Outcome:
    """补丁式修补的残留：死代码、静默降级、跨轮次的临时标记。

    口径（G3）：三类各自可独立判定，**逐类报出**——

    1. **死代码**：``export function X`` 在整个扩展根内零调用方（定义处不计）。
       零调用的导出不只是多余，它守着的数据会成为「从不生效的第二真源」——
       实测出现过一份硬编码的模式清单，被一个从没人调的自检函数守着。
    2. **静默降级**：``catch`` 块里直接 ``return`` 空值且**同块内无任何出声**
       （无 ``console``、无 ``throw``、无 ``problems.push``）。降级本身合法，静默不合法：
       它把「没接上」伪装成「正常路径」。
    3. **跨轮次临时标记**：``TODO`` / ``FIXME`` / ``暂时`` / ``临时`` / ``待迁移``。
       留过一轮的临时方案就是永久方案，只是没人认领。

    **不计**：注释里描述这些反模式本身的行（同行含「不得」「禁止」等否定词）——
    维护契约与本 checker 的说明文字正属此类。
    """
    negation = re.compile(r"不得|禁止|不许|反例|应出声|必须出声|要出声")
    code_files = iter_files(root, (".mjs", ".js"), ())
    blobs = {p: read_text(p) for p in code_files}
    all_code = "\n".join(blobs.values())

    dead, silent, temp = [], [], []

    # 1. 死代码：**零消费者的导出**
    #
    # 判的是「别的文件用不用它」，不是「本文件里调没调」。三处收紧过：
    #   · `export const` 与尾部 `export { A, B }` 也算导出——漏掉它们放过了 24 个；
    #   · 出现在某个 `export { … }` 列表里**不算**被用到——那正是零消费者的藏身处；
    #   · 消费面含测试域：给测试用的导出是真消费者，不该被当成死代码删掉。
    consumer_texts = [(p, t) for p, t in blobs.items()]
    consumer_texts += [(p, read_text(p)) for p in _test_domain_code()]
    for path, text in blobs.items():
        rel = path.relative_to(root).as_posix()
        for name, line_no in _exported_names(text):
            pattern = re.compile(rf"\b{re.escape(name)}\b")
            if any(p != path and pattern.search(t) for p, t in consumer_texts):
                continue
            dead.append(f"{rel}:{line_no} `{name}` 零消费者导出")

    # 2. 静默降级：catch 块内直接 return 且无出声
    for path, text in blobs.items():
        rel = path.relative_to(root).as_posix()
        rows = split_lines(text)
        for i, line in enumerate(rows):
            if not re.search(r"\bcatch\s*(\([^)]*\))?\s*{", line):
                continue
            block = "\n".join(rows[i: i + 6])
            if re.search(r"console\.|throw |problems\.push|fail\(|log\(", block):
                continue
            # 只判返回**空集合**：`return null` 是显式的「没有」信号，调用方被迫判空；
            # `return []` 才是静默——`for...of` 一声不响地跳过，看起来一切正常
            if re.search(r"return\s*(\[\]|{})", block):
                if negation.search(line) or negation.search(rows[max(0, i - 1)]):
                    continue
                silent.append(f"{rel}:{i + 1} catch 内静默返回空值")

    # 3. 跨轮次临时标记。
    # 「临时/暂时」在业务描述里是常用词（「临时改名再还原」「允许临时硬编码」都是被设计的行为），
    # 所以只判它作为**遗留标记**的形态：待办标记，或明说是临时方案/待迁移。
    # 知识层不扫——那里的「临时」是业务规则的一部分，不是代码里欠的债。
    marker = re.compile(r"\bTODO\b|\bFIXME\b|\bXXX:|临时方案|临时措施|临时实现|暂时保留|待迁移|待重构")
    for path in iter_files(root, ALL_SUFFIXES, NON_MECHANISM_DIRS):
        rel = path.relative_to(root).as_posix()
        for n, line in enumerate(split_lines(read_text(path)), start=1):
            if negation.search(line):
                continue
            m = marker.search(line)
            if m:
                temp.append(f"{rel}:{n} `{m.group(0)}`")

    parts = []
    if dead:
        parts.append(f"死代码 {len(dead)} 处：" + "；".join(dead[:4]))
    if silent:
        parts.append(f"静默降级 {len(silent)} 处：" + "；".join(silent[:4]))
    if temp:
        parts.append(f"临时标记 {len(temp)} 处：" + "；".join(temp[:4]))
    if parts:
        return Outcome(False, " | ".join(parts))
    return Outcome(True, f"零死代码 / 零静默降级 / 零临时标记（扫 {len(code_files)} 个代码文件）")


# --------------------------------------------------------------------------- #
# 产物层 checker（target=product，root = feature 根或夹具目录）
# --------------------------------------------------------------------------- #

APPENDIX_HEADERS = ["编号", "命中"]


def _story_path(root: Path) -> Path | None:
    for rel in ("AR/story.md", "story.md"):
        p = root / rel
        if p.exists():
            return p
    return None

def _contracts_path(root: Path) -> Path | None:
    """契约只有一份，在 feature 根下——与 framework 同路径。

    原来这里按「先子目录、后根」两处试。回退看着稳，实际是把「两份真源」
    合法化了：哪一份被读到取决于哪一份先存在，两份不一致时谁也不报错。
    """
    p = root / "contracts.yaml"
    return p if p.exists() else None


def _musts(root: Path) -> list[tuple[str, str]]:
    """契约实体上挂的 must：`(规约编号, 实体路径)`。实体路径按 `interfaces.<接口>.<方法>` 这类形态写。"""
    path = _contracts_path(root)
    if path is None:
        return []
    try:
        data = yaml.safe_load(read_text(path)) or {}
    except yaml.YAMLError as exc:
        raise RuntimeError(f"contracts.yaml 解析失败：{exc}") from exc
    out: list[tuple[str, str]] = []

    def take(owner: str, node) -> None:
        for m in (node.get("must") or []) if isinstance(node, dict) else []:
            if isinstance(m, dict) and str(m.get("rule", "")).strip():
                out.append((str(m["rule"]).strip(), owner))

    for dm in data.get("data_models") or []:
        for f in (dm.get("fields") or []) if isinstance(dm, dict) else []:
            if isinstance(f, dict):
                take(f"data_models.{dm.get('name')}.{f.get('name')}", f)
    for itf in data.get("interfaces") or []:
        for m in (itf.get("methods") or []) if isinstance(itf, dict) else []:
            if isinstance(m, dict):
                take(f"interfaces.{itf.get('class')}.{m.get('name')}", m)
    for c in data.get("components") or []:
        if isinstance(c, dict):
            take(f"components.{c.get('name')}", c)
            for st in c.get("state") or []:
                if isinstance(st, dict):
                    take(f"components.{c.get('name')}.{st.get('name')}", st)
    for f in data.get("files") or []:
        if isinstance(f, dict):
            take(f"files.{f.get('path')}", f)
    for module, cats in (data.get("resource_keys") or {}).items():
        for cat, items in (cats or {}).items() if isinstance(cats, dict) else []:
            for it in items or []:
                if isinstance(it, dict):
                    take(f"resource_keys.{module}.{cat}.{it.get('key')}", it)
    return out


@checker
def p01_appendix_prefix_granularity(root: Path, ctx: Ctx) -> Outcome:
    """附录编号列必须到条目级，不得只写域前缀。"""
    story = _story_path(root)
    if story is None:
        return Outcome(True, "无 story 成品（不适用）")
    text = read_text(story)
    headers = header_index(text, APPENDIX_HEADERS)
    if not headers:
        return Outcome(True, "无规约符合性附录（不适用）")
    bad = []
    for line_no, cells in md_table_rows(text, APPENDIX_HEADERS):
        raw = cell(cells, headers, "编号")
        ids = ENTRY_ID_RE.findall(raw)
        if not ids:
            bad.append(f"{story.name}:{line_no} 编号列「{raw}」未到条目级")
    if bad:
        return Outcome(False, "；".join(bad[:5]))
    return Outcome(True, "附录编号全部到条目级")


@checker
def p07_rule_ids_in_story_body(root: Path, ctx: Ctx) -> Outcome:
    """story 主叙事不得出现规约编号（仓内标识）。

    口径（G3）：**只计**从激活知识派生出的规约域前缀（如 ``SEC-01``）；
    **不计** 验收/场景/决策编号（``AC-10``、``BD-2``、``DEC-001``）——它们是需求自身的
    编号，正文引用合法。派生不到规约前缀时报「证据不足」，不拿空集当通过（G7）。
    """
    story = _story_path(root)
    if story is None:
        return Outcome(True, "无 story 成品（不适用）")
    entries = load_constraint_entries(ctx.knowledge_root)
    prefixes = {e["id"].split("-")[0] for e in entries}
    if not prefixes:
        return Outcome(True, "未派生出规约域前缀（证据不足，不判）")
    main, _ = split_main_and_appendix(read_text(story))
    hits = []
    for n, line in enumerate(split_lines(main), start=1):
        for m in ENTRY_ID_RE.finditer(line):
            if m.group(0).split("-")[0] not in prefixes:
                continue
            hits.append(f"{story.name}:{n} `{m.group(0)}`")
    if hits:
        return Outcome(False, "主叙事出现规约编号：" + "；".join(hits[:5]))
    return Outcome(True, f"主叙事零规约编号（域前缀 {len(prefixes)} 个）")


@checker
def p08_repo_identifier_leak(root: Path, ctx: Ctx) -> Outcome:
    """归档件主叙事不得出现仓内路径或裸机制文件名（附录内合法）。"""
    story = _story_path(root)
    if story is None:
        return Outcome(True, "无 story 成品（不适用）")
    main, _ = split_main_and_appendix(read_text(story))
    patterns = [
        (re.compile(r"\b(doc|src|test|framework)/[A-Za-z0-9_./-]+"), "仓内路径"),
        (re.compile(r"\b[A-Za-z0-9_-]+\.(md|mjs|ets|ts|json|yaml)\b"), "裸文件名"),
    ]
    hits = []
    for n, line in enumerate(split_lines(main), start=1):
        if line.strip().startswith("!["):
            continue  # 图片引用的资源路径合法
        for pat, why in patterns:
            m = pat.search(line)
            if m:
                hits.append(f"{story.name}:{n} {why} `{m.group(0)}`")
                break
    if hits:
        return Outcome(False, "主叙事泄漏仓内标识：" + "；".join(hits[:5]))
    return Outcome(True, "主叙事零仓内标识")


@checker
def p09_decision_double_write(root: Path, ctx: Ctx) -> Outcome:
    """决策值单写：同段决策引用不得堆叠，也不得塞进紧邻括号。"""
    story = _story_path(root)
    if story is None:
        return Outcome(True, "无 story 成品（不适用）")
    text = read_text(story)
    hits = []
    ref = "见《决策与评审记录》"
    for idx, para in enumerate(re.split(r"(?:\r?\n){2,}", text), start=1):
        if para.count(ref) >= 2:
            hits.append(f"第 {idx} 段决策引用 {para.count(ref)} 次（应单写）")
    for n, line in enumerate(split_lines(text), start=1):
        if re.search(r"（\s*" + re.escape(ref), line):
            hits.append(f"{story.name}:{n} 决策引用塞进紧邻括号")
    if hits:
        return Outcome(False, "；".join(hits[:5]))
    return Outcome(True, "决策值单写")


@checker
def p10_duplicate_image_reference(root: Path, ctx: Ctx) -> Outcome:
    """同一张图片全篇只能引用一次。"""
    story = _story_path(root)
    if story is None:
        return Outcome(True, "无 story 成品（不适用）")
    seen: dict[str, list[int]] = {}
    for n, line in enumerate(split_lines(read_text(story)), start=1):
        for m in re.finditer(r"!\[[^\]]*\]\(([^)\s]+)\)", line):
            seen.setdefault(m.group(1), []).append(n)
    dupes = [f"{p}（行 {', '.join(map(str, ns))}）" for p, ns in seen.items() if len(ns) > 1]
    if dupes:
        return Outcome(False, "图片重复引用：" + "；".join(dupes[:5]))
    return Outcome(True, f"{len(seen)} 张图片各引用一次")

@checker
def p12_numeric_index_paragraph(root: Path, ctx: Ctx) -> Outcome:
    """纯编号清单段冒充内容守恒（守恒按名不按号）。"""
    story = _story_path(root)
    if story is None:
        return Outcome(True, "无 story 成品（不适用）")
    hits = []
    idx_re = re.compile(r"\b[A-Z]{1,4}\d{1,3}\b")
    for n, line in enumerate(split_lines(read_text(story)), start=1):
        s = line.strip()
        if s.startswith("|") or s.startswith("!["):
            continue
        ids = idx_re.findall(s)
        if len(ids) < 3:
            continue
        residue = idx_re.sub("", s)
        residue = re.sub(r"[\s、，,和及与:：；;。.\-]+", "", residue)
        if len(residue) <= 6:
            return_hit = f"{story.name}:{n} 纯编号清单段（{len(ids)} 个编号，实质文字 {len(residue)} 字）"
            hits.append(return_hit)
    if hits:
        return Outcome(False, "；".join(hits[:5]))
    return Outcome(True, "无纯编号清单段")


@checker
def p14_image_broken_link(root: Path, ctx: Ctx) -> Outcome:
    """归档件里的图片引用必须解析得到文件。

    形态守恒只数图的条数——数得到「有一张图」，看不出它打不开。评审者拿到的是红叉。
    """
    story = root / "AR" / "story.md"
    if not story.exists():
        return Outcome(True, "无归档件叙事主件（不适用）")
    text = read_text(story)
    broken: list[str] = []
    total = 0
    for idx, line in enumerate(text.splitlines(), start=1):
        for m in re.finditer(r"!\[[^\]]*\]\(([^)\s]+)\)", line):
            ref = m.group(1)
            if re.match(r"^(https?:|data:)", ref, flags=re.IGNORECASE):
                continue
            total += 1
            if not (story.parent / ref).exists():
                broken.append(f"第 {idx} 行「{ref}」")
    if broken:
        return Outcome(False, "图片引用解析不到文件：" + "；".join(broken[:5]))
    return Outcome(True, f"{total} 处图片引用均可解析")


@checker
def p17_landing_md_yaml_mismatch(root: Path, ctx: Ctx) -> Outcome:
    """方案「规约」一节的落点实体与契约里挂着这条 must 的实体是同一件事的两次渲染，不能各写各的。"""
    musts = _musts(root)
    if not musts:
        return Outcome(True, "契约里没有挂 must 的实体（不适用）")
    plan = root / "plan" / "plan.md"
    if not plan.exists():
        return Outcome(True, "无方案正文（不适用）")
    text = read_text(plan)
    headers = header_index(text, ["编号", "落点"])
    if not headers:
        return Outcome(False, "方案正文缺「规约」一节的表（须有编号与落点两列）")
    md: dict[str, str] = {}
    for _, cells in md_table_rows(text, ["编号", "落点"]):
        for rid in ENTRY_ID_RE.findall(cell(cells, headers, "编号")):
            md[rid] = md.get(rid, "") + " " + cell(cells, headers, "落点")
    bad: list[str] = []
    for rid, entity in musts:
        tail = entity.split(".")[-1]
        row = md.get(rid)
        if row is None:
            bad.append(f"{rid}（正文表缺行）")
        elif tail not in row:
            bad.append(f"{rid}（正文「{row.strip()[:20]}」/ 契约「{entity}」）")
    if bad:
        return Outcome(False, "落点两处对不上：" + "；".join(sorted(set(bad))[:5]))
    return Outcome(True, f"{len(musts)} 处 must 的落点两处一致")

# --------------------------------------------------------------------------- #
# adapt（工程适配）
# --------------------------------------------------------------------------- #

ADAPT_SCRIPT = "skills/story-adaptation/scripts/adapt-scan.mjs"


def manifest_hook_phases(root: Path) -> list[str]:
    """扩展登记了哪几个阶段钩子——阶段名的真源是 manifest，不是 ``hooks/`` 的目录长相。"""
    plugin_mf = root / "devops" / "manifest.yaml"
    if plugin_mf.is_file():
        doc = yaml.safe_load(read_text(plugin_mf)) or {}
        if doc.get("kind") == "plugin" and isinstance(doc.get("bindings"), dict):
            phases: list[str] = []
            for b in doc["bindings"].values():
                if isinstance(b, dict) and isinstance(b.get("phase"), str) and b["phase"] not in phases:
                    phases.append(b["phase"])
            return phases
    mf = root / "manifest.yaml"
    if not mf.is_file():
        mf = root / "base" / "package-manifest.yaml"
    text = read_text(mf) if mf.is_file() else ""
    if not text:
        return []
    lines = split_lines(text)
    at = next((i for i, l in enumerate(lines) if re.match(r"^  hooks:\s*$", l)), None)
    if at is None:
        return []
    out = []
    for line in lines[at + 1:]:
        if re.match(r"^  \S", line):
            break
        m = re.match(r"^    (\w+):\s*$", line)
        if m:
            out.append(m.group(1))
    return out


@checker
def a01_adapt_couples_to_mechanism(root: Path, ctx: Ctx) -> Outcome:
    """adapt 的交付件写死了扩展内部结构。

    adapt 只该认**类别边界**——目录、后缀、frontmatter、manifest 段。一旦 Skill 或脚本里
    出现某个 hook 的「阶段目录 + 文件」、某个知识文件名或模式名，机制一改 adapt 就跟着废；
    而「机制大改后能用 adapt 快速适配」正是把它排在机制重构之前的全部理由（B3-10 / KD-10）。

    判定基准全部派生：**阶段名取 manifest 的 ``provides.hooks`` 键**，知识文件名与条目编号
    取激活清单。**派生为空不当作通过**——那说明基准没建起来，不是「零命中」（G7）。

    阶段不取 ``hooks/`` 的子目录名：那里还躺着 ``shared/``，它是公共件而不是某个阶段。
    把它算进阶段，adapt 复用一份公共解析器就成了「耦合某个阶段的实现」——而这条判据
    要防的是「机制的阶段结构一改 adapt 就废」，与共享工具的复用是两件事。
    """
    adapt_dir = _mech_root(root) / "skills" / "story-adaptation"
    if not adapt_dir.exists():
        return Outcome(True, "无 adapt 交付件（能力未建）")
    phases = sorted(manifest_hook_phases(root))
    names = activation_names(root)
    slugs, entries = names["slugs"], names["entries"]
    if not phases and not slugs:
        return Outcome(False, "判定基准派生为空（hooks 阶段目录与激活清单都取不到），不当作通过")
    hits: list[str] = []
    for path in iter_files(adapt_dir, ALL_SUFFIXES):
        rel = path.relative_to(root).as_posix()
        for lineno, line in enumerate(split_lines(read_text(path)), 1):
            for ph in phases:
                if re.search(rf"\bhooks/{re.escape(ph)}/\S", line):
                    hits.append(f"{rel}:{lineno} 写死 hook 路径 `hooks/{ph}/…`")
            for slug in sorted(slugs):
                if slug in line:
                    hits.append(f"{rel}:{lineno} 写死知识文件名 `{slug}`")
            for entry in sorted(entries):
                if re.search(rf"\b{re.escape(entry)}\b", line):
                    hits.append(f"{rel}:{lineno} 写死条目编号 `{entry}`")
    if hits:
        return Outcome(False, "adapt 交付件耦合机制内部：" + "；".join(dict.fromkeys(hits[:6])))
    return Outcome(True, f"adapt 交付件只认类别边界（基准：{len(phases)} 阶段 / {len(slugs)} 知识文件）")


def _git(cwd: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True,
                   encoding="utf-8", errors="replace")


def _link_framework(tree: Path) -> None:
    """让夹具里的一棵工程树接上被查工程的 Framework（Windows 用 junction）；临时目录清理时只删链接本身。"""
    link = tree / "framework"
    if link.exists():
        return
    source = PROJECT_ROOT / "framework"
    if sys.platform == "win32":
        import _winapi
        _winapi.CreateJunction(str(source), str(link))
    else:
        os.symlink(source, link, target_is_directory=True)


def _install_clean_20_target(tmp: Path, pkg_src: Path) -> Path:
    """用原生 extension.ts init + install 搭建合法已装 2.0 目标（含知识、对接与使用记录），用于验证 adapt --check 区分力。"""
    target = tmp / "target-20"
    target.mkdir(parents=True, exist_ok=True)
    _link_framework(target)
    (target / "framework.config.json").write_text(
        json.dumps({
            "schema_version": "2.0", "project_name": "A02Probe", "profile": "hmos-app", "workflow": "full",
            "materialized_adapters": ["opencode"],
            "paths": {"extension_dir": "doc/extensions", "features_dir": "doc/features"},
        }, indent=2) + "\n",
        encoding="utf-8",
    )
    _git(target, "init", "-q", "-b", "main")
    (target / ".git" / "info" / "exclude").write_text("/framework/\n", encoding="utf-8")
    _git(target, "config", "core.autocrlf", "false")
    _git(target, "add", "framework.config.json")
    _git(target, "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "init")
    harness = target / "framework" / "harness"
    ts_reg = str(harness / "node_modules" / "ts-node" / "register" / "transpile-only")
    env = {k: v for k, v in os.environ.items() if k != "NODE_OPTIONS"}
    for cmd in (
        ["node", "-r", ts_reg, "scripts/extension.ts", "init", "--project-root", str(target), "--json"],
        ["node", "-r", ts_reg, "scripts/extension.ts", "install", "--source", str(pkg_src), "--project-root", str(target), "--json"],
    ):
        p = subprocess.run(cmd, cwd=str(harness), capture_output=True, text=True, encoding="utf-8", errors="replace", env=env)
        if p.returncode != 0:
            raise RuntimeError(f"原生安装失败（{' '.join(cmd[:5])}）：{(p.stdout + p.stderr).strip()[:300]}")
    ext = target / "doc" / "extensions"
    kdir = ext / "devops" / "knowledge"
    (kdir / "facts").mkdir(parents=True, exist_ok=True)
    (kdir / "facts" / "sample.md").write_text(
        "---\nname: 样例事实\nkind: facts\nform: facets\napplies_when: 任何需求查模块归属\n---\n\n## 部件职责\n\n样例说明。\n",
        encoding="utf-8",
    )
    (kdir / "manifest.yaml").write_text("entries:\n  - {path: facts/sample.md, enabled: true}\n", encoding="utf-8")
    ad = ext / "devops" / "adapters" / "scripts"
    ad.mkdir(parents=True, exist_ok=True)
    (ad / "story.js").write_text("module.exports = {};\n", encoding="utf-8")
    (ad / "token.js").write_text("module.exports = {};\n", encoding="utf-8")
    scan = ext / "devops" / "base" / "skills" / "story-adaptation" / "scripts" / "adapt-scan.mjs"
    p_app = subprocess.run(["node", str(scan), "--apply", "--target", str(target)],
                           cwd=str(target), capture_output=True, text=True, encoding="utf-8", errors="replace", env=env)
    if p_app.returncode != 0:
        raise RuntimeError(f"2.0 目标 --apply 失败：{(p_app.stdout + p_app.stderr).strip()[:300]}")
    return target


@checker
def a02_adapt_check_blind(root: Path, ctx: Ctx) -> Outcome:
    """适配后的核对判不出已知违规（核对形同虚设）。"""
    import shutil, tempfile

    if not (executor_base() / ADAPT_SCRIPT).exists():
        return Outcome(True, "无 adapt 辅助脚本（能力未建）")

    pkg_src = REPO_ROOT / "extensions" / "devops"
    if not (pkg_src / "manifest.yaml").is_file():
        return Outcome(False, f"缺 2.0 插件源目录：{pkg_src}")

    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        try:
            target = _install_clean_20_target(tmp, pkg_src)
        except RuntimeError as exc:
            return Outcome(False, f"合法已装 2.0 初态准备失败：{exc}")
        scan = target / "doc" / "extensions" / "devops" / "base" / "skills" / "story-adaptation" / "scripts" / "adapt-scan.mjs"
        env = {k: v for k, v in os.environ.items() if k != "NODE_OPTIONS"}

        if (root / "target").exists():
            # 夹具自检：good 无 after/ 必须放行；bad 的 after/ 施加单点违规（如扩展根残留旧机制文件）必须被目标规则拒绝
            after = root / "after"
            if after.exists():
                for src in sorted(after.rglob("*")):
                    if not src.is_file():
                        continue
                    rel_p = src.relative_to(after).as_posix()
                    if rel_p == "doc/extensions/manifest.yaml" or rel_p.startswith(".claude/"):
                        continue
                    dst = target / Path(*rel_p.split("/"))
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    dst.write_bytes(src.read_bytes())
            proc = subprocess.run(["node", str(scan), "--check", "--target", str(target)],
                                  cwd=str(target), capture_output=True, text=True, encoding="utf-8", errors="replace", env=env)
            out = (proc.stdout + proc.stderr).strip()
            return Outcome(proc.returncode == 0, out[:400] if proc.returncode else "核对通过")

        # 真实目标：同一合法已装 2.0 初态先验干净放行，再验单点漂移（删除业务知识清单）由目标规则拒绝
        p_clean = subprocess.run(["node", str(scan), "--check", "--target", str(target)],
                                 cwd=str(target), capture_output=True, text=True, encoding="utf-8", errors="replace", env=env)
        if p_clean.returncode != 0:
            return Outcome(False, f"合法已装 2.0 初态 --check 未放行：{(p_clean.stdout + p_clean.stderr).strip()[:300]}")
        (target / "doc" / "extensions" / "devops" / "knowledge" / "manifest.yaml").unlink()
        p_drift = subprocess.run(["node", str(scan), "--check", "--target", str(target)],
                                 cwd=str(target), capture_output=True, text=True, encoding="utf-8", errors="replace", env=env)
        drift_out = (p_drift.stdout + p_drift.stderr).strip()
        if p_drift.returncode == 0:
            return Outcome(False, "删除 devops/knowledge/manifest.yaml 后 --check 仍判通过——核对失效")
        if "devops/knowledge/manifest.yaml" not in drift_out:
            return Outcome(False, f"--check 非零但未命中目标规则（期望指出 devops/knowledge/manifest.yaml）：{drift_out[:240]}")
        return Outcome(True, "已装 2.0 干净目标核对通过，单点漂移被目标规则拒绝：" + drift_out.splitlines()[0][:160])


# --------------------------------------------------------------------------- #
# 批次 3 子批 A：作者面通道
# --------------------------------------------------------------------------- #

@checker
def a03_author_channel_broken(root: Path, ctx: Ctx) -> Outcome:
    """给阶段作者的要求写在了只有 verifier 读得到的地方。

    本条守能确定检查的作者与独立质询通道：2.0 原生绑定通过 `component-design.before_discovery@1` 与
    `feature.before_phase_work@1`（`kind: knowledge`）将对应 `author.md` 送达作者上下文；
    `hooks/**/*.md` 只能是 `author.md` 或 `reviewer.md`，且至少一个阶段有 `author.md`。
    判定基准派生自 `hooks/` 的阶段目录，不写死阶段名。
    """
    hooks_dir = _mech_root(root) / "hooks"
    if not hooks_dir.exists():
        return Outcome(True, "无 hooks 目录")
    phases = sorted(p.name for p in hooks_dir.iterdir() if p.is_dir() and p.name != "shared")
    if not phases:
        return Outcome(False, "判定基准派生为空（hooks/ 下没有阶段目录），不当作通过")
    hits = [f"{md.relative_to(root).as_posix()} 是给作者的文本却放在 hooks 里——它只进 ai-prompt，作者读不到"
            for md in sorted(hooks_dir.rglob("*.md")) if md.name not in ("author.md", "reviewer.md")]
    if hits:
        return Outcome(False, "；".join(hits[:6]))
    covered = [p for p in phases if (hooks_dir / p / "author.md").exists()]
    if not covered:
        return Outcome(False, f"{len(phases)} 个阶段一个 author.md 都没有——作者面通道不存在")
    return Outcome(True, f"hooks 下只有作者页与审查页；{len(covered)}/{len(phases)} 个阶段有 author.md")


@checker
def a05_author_knowledge_unbound(root: Path, ctx: Ctx) -> Outcome:
    """作者动笔前的知识要求没挂到 Feature 阶段前。

    作者进阶段时能自动拿到的，是 Framework 按 `feature.before_phase_work@1`（`kind: knowledge`）直绑的 `ref`。
    挂漏一个阶段、错挂 `kind` 或指向不存在的文件，那个阶段的作者就收不到知识约束。每个登记了钩子的 Feature 阶段，
    `feature.before_phase_work@1` 都要挂着 `kind: knowledge` 且 `ref` 真实存在的文件。
    """
    manifest = root / "manifest.yaml"
    is_pkg = False
    plugin_root = root
    if (root / "devops" / "manifest.yaml").is_file():
        manifest = root / "devops" / "manifest.yaml"
        plugin_root = root / "devops"
        is_pkg = True
    elif not manifest.is_file() and (root / "base" / "package-manifest.yaml").is_file():
        manifest = root / "base" / "package-manifest.yaml"
        is_pkg = True
    if not manifest.is_file():
        return Outcome(False, f"没有 manifest.yaml：{manifest}")
    doc = yaml.safe_load(read_text(manifest)) or {}
    if doc.get("kind") == "plugin" and isinstance(doc.get("bindings"), dict):
        bindings = [b for b in doc["bindings"].values() if isinstance(b, dict)]
        phases = list(dict.fromkeys(
            str(b["phase"]) for b in bindings
            if str(b.get("at") or "").startswith("harness.") and b.get("phase") and b.get("phase") != "docs"
        ))
        if not phases:
            return Outcome(True, "没有登记钩子的 Feature 阶段（该形态未启用）")
        missing_20: list[str] = []
        for phase in phases:
            slot = [b for b in bindings if b.get("at") == "feature.before_phase_work@1" and b.get("phase") == phase]
            ok_know = any(
                b.get("kind") == "knowledge" and isinstance(b.get("ref"), str)
                and (plugin_root / Path(*str(b["ref"]).split("/"))).is_file()
                for b in slot
            )
            if not ok_know:
                refs = [f"{b.get('kind')}:{b.get('ref')}" for b in slot]
                missing_20.append(f"{phase}（挂的绑定：{refs or '无'}）")
        if missing_20:
            return Outcome(False, "这些阶段在 feature.before_phase_work@1 没挂上可用的 kind: knowledge 入口：" + "；".join(missing_20))
        return Outcome(True, f"{len(phases)} 个阶段都在 feature.before_phase_work@1 挂着有效的 kind: knowledge 入口")
    provides = doc.get("provides") or {}
    declared_skills = set(provides.get("skills") or [])
    declared_knowledge = {
        (k.get("path") if isinstance(k, dict) else str(k))
        for k in (provides.get("knowledge") or [])
    }
    ke = provides.get("knowledge_entry")
    if isinstance(ke, dict) and ke.get("path"):
        declared_knowledge.add(str(ke["path"]))
    phases = [ph for ph in (provides.get("hooks") or {}).keys() if ph != "docs"]
    if not phases:
        return Outcome(True, "没有登记钩子的 Feature 阶段（该形态未启用）")
    missing: list[str] = []
    mech = _mech_root(root)
    for phase in phases:
        slot = ((doc.get("phase_bindings") or {}).get(phase) or {}).get("before_phase_work") or []
        ok_skill = any(
            isinstance(b, dict) and b.get("kind") == "skill" and b.get("ref") in declared_skills
            and (mech / "skills" / str(b.get("ref")) / "SKILL.md").is_file()
            for b in slot
        )
        ok_know = any(
            isinstance(b, dict) and b.get("kind") == "knowledge" and str(b.get("ref")) in declared_knowledge
            and ((root / str(b.get("ref"))).is_file() or (is_pkg and (mech / str(b.get("ref")).removeprefix("base/")).is_file()))
            for b in slot
        )
        if not (ok_skill or ok_know):
            refs = [f"{b.get('kind')}:{b.get('ref')}" for b in slot if isinstance(b, dict)]
            missing.append(f"{phase}（挂的绑定：{refs or '无'}）")
    if missing:
        return Outcome(False, "这些阶段动笔前没挂上可用的知识 Skill：" + "；".join(missing))
    return Outcome(True, f"{len(phases)} 个阶段动笔前都挂着已声明的知识 Skill")


# --------------------------------------------------------------------------- #
# 批次 3 子批 B：探针区分力与引文核实
# --------------------------------------------------------------------------- #


def _run_node(root: Path, name: str, script: str) -> tuple[dict | None, str]:
    """在夹具目录里跑一段 ESM，取最后一行 JSON。

    直接调**扩展里真实的执行器**，不在 checker 里重实现判定——重实现出来的是
    「我以为它这么判」，与真实链路上跑的那个可以悄悄分叉（同 A02 / M18 的做法）。
    """
    tmp = root / name
    try:
        tmp.write_text(script, encoding="utf-8")
        # 显式 utf-8：Windows 上 text=True 走 GBK，探针文案里的中文会让 stdout 解码失败、
        # 悄悄变成 None——「跑了没输出」与「判据没过」就此同形。
        r = subprocess.run(["node", str(tmp)], capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=60)
    except Exception as e:  # noqa: BLE001
        return None, f"跑不起来：{e}"
    finally:
        try:
            tmp.unlink()
        except OSError:
            pass
    if r.returncode != 0:
        return None, f"退出码 {r.returncode}：{(r.stderr or '').strip()[:200]}"
    out = (r.stdout or "").strip().splitlines()
    if not out:
        return None, "没有输出"
    try:
        return json.loads(out[-1]), ""
    except Exception:  # noqa: BLE001
        return None, f"输出不是 JSON：{out[-1][:160]}"


def _ext_file(root: Path, rel: str) -> Path | None:
    """夹具里没有就用消费工程里装的真实扩展——夹具只放源码片段，执行器始终是真的那一份。"""
    for base in (root, root / "base", executor_base(), executor_ext()):
        p = base / rel
        if p.exists():
            return p
    return None


@checker
def b01_probe_no_discrimination(root: Path, ctx: Ctx) -> Outcome:
    """探针对已知违规没有区分力——恒真探针换了个写法。

    基线的 coding 探针是 ``\\b名\\b`` 跨文件文本存在性：不分声明/调用/注释，
    末段是容器名时恒真。实测一条明晃晃的违规（方向性布局参数写成 left/right）被它放行，
    因为它查的是「组件名在不在」，而组件名当然在。

    本条调**真实的探针执行器**，用两个形态验判别力：
      ① ``absent_regex`` 要报出不该出现的写法；
      ② ``referenced_outside_definition`` 要判出零调用的角色类，
         且**不被另一个文件注释里的提及骗过**（实施中真的踩过这一下）。
    """
    probes = _ext_file(root, "hooks/shared/probes.mjs")
    if probes is None:
        return Outcome(False, "找不到探针执行器 probes.mjs——判定基准不存在，不当作通过")
    files = sorted(p.name for p in root.glob("*.ets"))
    if not files:
        return Outcome(True, "夹具里没有源码片段（该形态未启用）")

    script = "\n".join([
        f"import {{ runProbe }} from {json.dumps(probes.resolve().as_uri())};",
        f"const files = {json.dumps(files)};",
        f"const root = {json.dumps(str(root.resolve()))};",
        # r-string：`\b` 在普通字符串里是退格符，会被悄悄吃掉（坑 #36 的又一次）
        r"const a = runProbe({kind:'absent_regex',pattern:String.raw`\b(left|right)\s*:`,"
        r"count:null,raw:''}, {projectRoot: root, files, entityName:'Sheet', entityKind:'components'});",
        "const b = runProbe({kind:'referenced_outside_definition',pattern:'',count:null,raw:''},"
        " {projectRoot: root, files, entityName:'Orphan', entityKind:'files'});",
        "console.log(JSON.stringify({absent: a, ref: b}));",
    ])
    out, err = _run_node(root, "_probe_check.mjs", script)
    if out is None:
        return Outcome(False, f"探针执行器{err}")

    # checker 只如实判「这份源码有没有违规」，**不去猜自己在跑哪个夹具**——
    # 正反由框架的 self_check 核对（反夹具必 FAIL、正夹具必 PASS）。
    # 让 checker 按夹具名分支，等于把判定和期望写在同一处，两边一起错也发现不了。
    bad = []
    if not out["absent"]["ok"]:
        bad.append(f"方向性写法：{out['absent']['detail'][:90]}")
    if not out["ref"]["ok"]:
        bad.append(f"角色引用：{out['ref']['detail'][:90]}")
    if bad:
        return Outcome(False, "；".join(bad))
    return Outcome(True, f"两个探针都放行（扫 {out['absent']['scanned']} 个文件）")

def _story_build_in(root: Path, extra_verdict: str | None, feature: str = "REQ-DEMO") -> tuple[int, str]:
    build = _ext_file(root, "skills/story/scripts/core/story-build.mjs")
    if build is None:
        build = executor_base() / "skills" / "story" / "scripts" / "core" / "story-build.mjs"

    # 先让材料清单就位：图片身份与材料清单集合这两条判据都问它，没有清单它们只会
    # 说「未执行」——而夹具自检要的是**判据真的跑过**，跳过等于放过。
    flow = _ext_file(root, "skills/story/scripts/core/story_flow.py")
    if flow is None:
        flow = executor_base() / "skills" / "story" / "scripts" / "core" / "story_flow.py"
    subprocess.run(
        [sys.executable, str(flow), "round", "--feature", feature,
         "--project-root", str(root)],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
    # 成文按已准入的蓝图写：夹具里没有同根蓝图的，用真实流程命令走完关卡、放一份准入蓝图，附录按它重投
    access = _ext_file(root, "hooks/shared/framework-access.mjs") or executor_base() / "hooks" / "shared" / "framework-access.mjs"
    story_src = root / "doc" / "features" / feature / "AR" / "story-src"
    if not (story_src / "story-flow.json").is_file() or not (story_src.parents[1] / "blueprint" / "component-blueprint.yaml").is_file():
        (story_src / "story-flow.json").unlink(missing_ok=True)
        # 夹具可以写明设计里就是哪几条知识适用性判断（`_design.json`，不补判）；没写就每一域判定不涉及
        judged = root / "_design.json"
        judgements = None if not judged.is_file() else [
            design_fixture.pattern_judgement(d["file"], d["outcome"], d["rationale"])
            if "file" in d else design_fixture.rule_judgement(d["unit"], d["outcome"], d["rationale"])
            for d in json.loads(judged.read_text(encoding="utf-8"))["knowledge_judgements"]]
        design_fixture.prepare_designed(root, feature, flow_script=flow, build_script=build, access=access,
                                        judgements=judgements,
                                        design={"exact": True} if judgements is not None else None,
                                        project_must_pass=False)

    def run(cmd: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            ["node", str(build), cmd, "--feature", feature, "--project-root", str(root)],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)

    # 写作设计：S 夹具判的是正文形态，不是设计——缺了就放底样那份最小设计，
    # 让 check 走到被测的那一条，而不是先停在「写作设计不在」。
    plan = story_src / "story-template.md"
    if not plan.exists():
        shutil.copy2(FORM_BASE / "doc" / "features" / "REQ-DEMO" / "AR" / "story-src"
                     / "story-template.md", plan)

    r = run("check")
    return r.returncode, ((r.stderr or "") + (r.stdout or "")).strip()


_NORM_RE = re.compile(r"[\s，。、；：!?！？（）()「」【】｜|*`>-]")


def _norm(text: str) -> str:
    return _NORM_RE.sub("", str(text or ""))

def _blueprint_knowledge_rule(root: Path, feature: str = "REQ-DEMO") -> tuple[list[str] | None, str]:
    """R02 独立直连原生 `framework-access.mjs` 与 `knowledge-application.mjs`，不经 `STORY_RULES` / `story/context.mjs`。"""
    hooks = executor_base() / "hooks" / "shared"
    probe = (
        "import path from 'node:path';"
        "import { pathToFileURL } from 'node:url';"
        "const [hooks, root, feature] = process.argv.slice(1);"
        "const { readBlueprint } = await import(pathToFileURL(path.join(hooks, 'framework-access.mjs')).href);"
        "const { blueprintKnowledge } = await import(pathToFileURL(path.join(hooks, 'knowledge-application.mjs')).href);"
        "const read = readBlueprint(root, feature, 'draft');"
        "if (read.status !== 'ok') throw new Error(`夹具蓝图读不过：${read.status}`);"
        "process.stdout.write(JSON.stringify(blueprintKnowledge(root, read.blueprint).problems));"
    )
    r = subprocess.run(["node", "--input-type=module", "-e", probe, str(hooks), str(root), feature],
                       capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
    if r.returncode != 0:
        return None, f"退出码 {r.returncode}：{(r.stderr or '').strip()[-300:]}"
    try:
        return json.loads(r.stdout), ""
    except json.JSONDecodeError:
        return None, f"输出不是 JSON：{(r.stdout or '')[:160]}"


@checker
def r02_knowledge_row_missing(root: Path, ctx: Ctx) -> Outcome:
    """相关规约域有一条在设计里没有判断——逐条判定又丢了，附录·规约也就少了那一行。

    判断在蓝图的规约适用性事实里（相关域逐条）；漏判的那一条要被点名，交回设计职责。
    夹具的 `_design.json` 写明设计里就是哪几条判断（不补判）：按它在副本上装一份同根蓝图，直接调真实的 `blueprintKnowledge`。
    """
    judged = root / "_design.json"
    if not judged.is_file():
        return Outcome(True, "夹具没有设计判断（该形态未启用）")
    judgements = [design_fixture.pattern_judgement(d["file"], d["outcome"], d["rationale"])
                  if "file" in d else design_fixture.rule_judgement(d["unit"], d["outcome"], d["rationale"])
                  for d in json.loads(judged.read_text(encoding="utf-8"))["knowledge_judgements"]]
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp) / root.name
        shutil.copytree(root, work)
        access = executor_base() / "hooks" / "shared" / "framework-access.mjs"
        try:
            design_fixture.install_blueprint(work, "REQ-DEMO", access, judgements=judgements, exact=True,
                                             consume=False, projection=False)
        except Exception as exc:  # noqa: BLE001 —— 前态装不上不是判出了形态
            return Outcome(False, f"装不上夹具蓝图：{str(exc)[:200]}", infra=True)
        got, err = _blueprint_knowledge_rule(work, "REQ-DEMO")
    if got is None:
        return Outcome(False, f"判据没跑成：{err}", infra=True)
    return _rule_outcome(got, ("相关域没有逐条判断",), "相关规约域在设计里逐条有判断", "漏判被点名")


#: story 专属要求的说法——它们出现在**非** story 需求的门禁回话里，就是作者面泄漏。
_STORY_ONLY_WORDS = ("story", "三份产物", "叙事件", "技术契约", "归档件", "三级关卡")


def _spec_post_check(root: Path) -> tuple[bool, str] | None:
    """跑真实的 spec post_check，回 (ok, message)；跑不起来回 None。

    **在副本上跑**：检查器不改夹具。
    """
    script = (
        "import {pathToFileURL} from 'node:url';"
        "const hook=(await import(pathToFileURL(process.argv[1]).href)).default;"
        "const r=await hook({phase:'spec',feature:process.argv[3],projectRoot:process.argv[2]});"
        "console.log(JSON.stringify({ok:r.ok!==false,message:r.message??''}));")
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp) / root.name
        shutil.copytree(root, work)
        _link_framework(work)  # 门禁经原生身份定位 Feature，要接上被查工程的 Framework
        hook = _ext_file(work, "hooks/spec/post_check.mjs")
        if hook is None:
            hook = executor_base() / "hooks" / "spec" / "post_check.mjs"
        # 平铺 Feature 的契约记这一轮的知识输入身份：它随激活知识变，夹具不存；按作者的做法由产品生成、原样写进副本
        contracts = work / "doc" / "features" / "REQ-DEMO" / "contracts.yaml"
        if contracts.is_file() and "knowledge_facts:" in (text := contracts.read_text(encoding="utf-8")) \
                and "knowledge_context:" not in text:
            context = design_fixture.knowledge_context(work, hook.parent.parent / "shared" / "framework-access.mjs")
            contracts.write_text(text + "knowledge_context: " + json.dumps(context, ensure_ascii=False) + "\n", encoding="utf-8")
        proc = subprocess.run(
            ["node", "--input-type=module", "-e", script, "--",
             str(hook), str(work), "REQ-DEMO"],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
    if proc.returncode != 0 or not proc.stdout.strip():
        return None
    data = json.loads(proc.stdout.strip().splitlines()[-1])
    return bool(data["ok"]), str(data["message"])


@checker
def w01_non_story_invisible(root: Path, ctx: Ctx) -> Outcome:
    """不走 /story 的需求被 story 专属要求拦住——扩展对它该是隐形的。

    2.0 起 spec 门禁不再承担 Story：它只核设计里的知识判断、验收承接与验收标准一致，对所有需求一样；
    平铺维护 Feature 的判断写在它契约的 `knowledge_applications`。

    这一条守的是**它别退回去**：判断写全、验收承接了的普通需求跑 spec 门禁要能过，
    而且回话里不能提 story 专属的那几样——作者读到「三份产物」「技术契约」，
    就会去写他根本不需要写的东西。反夹具走了 /story，只作对照，不属本条判的对象。
    """
    spec = root / "doc" / "features" / "REQ-DEMO" / "spec" / "spec.md"
    if not spec.exists():
        return Outcome(True, "夹具里没有规格件（该形态未启用）")
    result = _spec_post_check(root)
    if result is None:
        return Outcome(False, "spec post_check 跑不起来")
    ok, message = result
    story_src = root / "doc" / "features" / "REQ-DEMO" / "AR" / "story-src"
    has_flow = (story_src / "state.json").exists() or (story_src / "story-flow.json").exists()
    if has_flow:
        # 有流程契约 = 走了 /story：不是本条判的对象，按反例计
        return Outcome(False, "夹具走了 /story：本条只判不走 /story 的需求")
    if not ok:
        return Outcome(False, f"非 story 需求被拦住了：{message[:220]}")
    leaked = [w for w in _STORY_ONLY_WORDS if w in message.lower()]
    if leaked:
        return Outcome(False, f"门禁回话里提了 story 专属要求 {leaked}——对这个需求它们不存在")
    return Outcome(True, "非 story 需求判断写全即通过，回话里没有 story 专属要求")

#: 局部规则直接调装好的执行器扩展里的真实判据函数，输入是夹具本身——不为每个正反例走一遍整需求准备。
#: 反例要命中本判据：没执行、读不出或只出了别的诊断都按执行失败报（infra），不当作判出了形态。
STORY_RULES = """
import fs from 'node:fs';
import path from 'node:path';
import { pathToFileURL } from 'node:url';
const [core, hooks, root, feature, op, a, b] = process.argv.slice(1);
const mod = async (base, rel) => import(pathToFileURL(path.join(base, rel)).href);
const { requirementContext } = await mod(core, 'story/context.mjs');
const { storySections, parseChapter, chapterStructureProblems, appendixStructureProblems } = await mod(core, 'story-doc.mjs');
const { storyCheck } = await mod(core, 'story-check.mjs');
const { chapterImageProblems, imageProblems } = await mod(core, 'figures.mjs');
const ctx = requirementContext(root, path.join(root, 'doc', 'features', feature));
let out;
if (op === 'chapter') {
  const ch = ctx.contract.chapters.find(c => c.title === a);
  if (!ch) throw new Error(`章节合同里没有「${a}」`);
  out = chapterStructureProblems(ch, parseChapter(fs.readFileSync(b, 'utf8')));
} else if (op === 'knowledge') {
  const { readBlueprint } = await mod(hooks, 'framework-access.mjs');
  const { blueprintKnowledge } = await mod(hooks, 'knowledge-application.mjs');
  const read = readBlueprint(root, feature, 'draft');
  if (read.status !== 'ok') throw new Error(`夹具蓝图读不过：${read.status}`);
  out = blueprintKnowledge(root, read.blueprint).problems;
} else if (op === 'language') {
  out = storyCheck(ctx, { registration: false, draft: true, languageOnly: true }).problems;
} else {
  const text = fs.readFileSync(ctx.storyPath, 'utf8');
  const sections = storySections(text);
  const views = new Map();
  const viewOf = t => (views.has(t) ? views.get(t) : views.set(t, parseChapter(sections.find(s => s.title === t)?.text ?? '')).get(t));
  if (op === 'appendix') {
    out = appendixStructureProblems(ctx, sections, viewOf);
  } else if (op === 'chapter-images') {
    out = sections.flatMap(s => chapterImageProblems(ctx, s.text, n => `「${s.title}」第 ${n} 行`));
  } else if (op === 'images') {
    const r = imageProblems(ctx, text);
    out = [...r.problems, ...r.notes.map(n => `未执行：${n}`)];
  } else throw new Error(`没有这个动作：${op}`);
}
process.stdout.write(JSON.stringify(out));
"""


def _story_rule(root: Path, op: str, *args: str) -> tuple[list[str] | None, str]:
    """在夹具上直接调一条真实判据，回它报的问题串；跑不起来回 (None, 原因)。"""
    ext = executor_base()
    core, hooks = ext / "skills" / "story" / "scripts" / "core", ext / "hooks" / "shared"
    r = subprocess.run(["node", "--input-type=module", "-e", STORY_RULES, str(core), str(hooks), str(root), "REQ-DEMO", op, *args],
                       capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
    if r.returncode != 0:
        return None, f"退出码 {r.returncode}：{(r.stderr or '').strip()[-300:]}"
    try:
        return json.loads(r.stdout), ""
    except json.JSONDecodeError:
        return None, f"输出不是 JSON：{(r.stdout or '')[:160]}"


def _rule_outcome(problems: list[str], markers: tuple[str, ...], ok: str, hit: str) -> Outcome:
    """判据的结论：命中本判据的诊断 → 判出了形态；只有别的诊断 → 没命中本判据，按执行失败报；没有诊断 → 放行。"""
    target = [x for x in problems if any(m in x for m in markers)]
    if target:
        return Outcome(False, f"{hit}：{target[0][:200]}")
    if problems:
        return Outcome(False, f"没命中本判据，另有诊断：{problems[0][:200]}", infra=True)
    return Outcome(True, ok)


def _story_case(root: Path, op: str, markers: tuple[str, ...], ok: str, hit: str) -> Outcome:
    if not (root / "doc" / "features" / "REQ-DEMO" / "AR" / "story.md").exists():
        return Outcome(True, "夹具里没有 story（该形态未启用）")
    got, err = _story_rule(root, op)
    if got is None:
        return Outcome(False, f"判据没跑成：{err}", infra=True)
    return _rule_outcome(got, markers, ok, hit)


@checker
def s05_main_text_identifier(root: Path, ctx: Ctx) -> Outcome:
    """工程标识、规约编号出现在主叙事里——打断了面向人的阅读。

    它们不是不该在归档件里：评审者要查接口名、要核规约判断，查得到才行。
    问题在于位置——读者顺着正文读下来，每隔两行撞见一个 camelCase 就得停下来
    判断「这是我要懂的东西吗」。附录是它们的唯一落点，主叙事写中文业务名。

    判据不是「报了错」而是**点名了是哪一类、在哪一行**：两类要各自点名，只出一类说明反例没命中预期的那一条。
    """
    out = _story_case(root, "language", ("出现工程标识", "出现规约编号", "工程标识「", "规约编号「"), "主叙事零工程标识、零规约编号", "语言红线被点名")
    if out.ok or out.infra:
        return out
    got, _ = _story_rule(root, "language")
    has_repo = any("工程标识" in x for x in got or [])
    has_rule = any("规约编号" in x for x in got or [])
    if not (has_repo and has_rule):
        return Outcome(False, f"语言红线未同时点名工程标识与规约编号：{(got or [''])[0][:200]}", infra=True)
    return Outcome(False, "两类语言红线各自被点名：" + "；".join(x for x in got if ("工程标识" in x or "规约编号" in x))[:300])


@checker
def s06_appendix_dump(root: Path, ctx: Ctx) -> Outcome:
    """附录长出合同之外的小节、材料原文成段搬进围栏块——附录成了倾倒区。

    附录是全篇唯一允许出现工程标识的地方，于是它天然最容易变成倾倒区。
    判的是结构不是内容——约定之外的小节、非 mermaid 的围栏块、空节，三样都不该有。
    """
    return _story_case(root, "appendix", ("不是合同约定的节", "围栏块", "没有内容", "没有机器区"),
                       "附录只有约定的几节，节内是表和列表", "附录的倾倒被点名")


@checker
def s10_image_path_copied(root: Path, ctx: Ctx) -> Outcome:
    """图片被复制进归档目录、改个名再引用——副本没人维护，改名后认不出是原来那张。

    实测链条：材料抽图落在素材目录（机制内）→ 模型复制一份进界面参考目录（合理）
    → **又复制第三份进归档目录并改名**，story 按裸文件名引用。
    """
    return _story_case(root, "chapter-images", ("不在材料的图片登记里",),
                       "图片引的是登记里那张图的既有落盘位置", "归档目录下的副本引用被点名")


@checker
def s11_image_two_names(root: Path, ctx: Ctx) -> Outcome:
    """同一张图被两个路径引用，story 里当成两张不同的图各引一次。

    实测：两个文件的内容完全相同，story 分别称它们为「管理页」与「管理页布局参考」，
    后一张没有任何说明段——读者以为看漏了什么，其实是同一张图。判据要真的执行过（不是「材料清单不在、未执行」）。
    """
    return _story_case(root, "images", ("同一张图被两个路径引用",), "同一张图只引一次", "同图两名被点名")


@checker
def s01_diagram_degraded(root: Path, ctx: Ctx) -> Outcome:
    """流程图压成「A → B → C」箭头文字：这一章一张图也没有。

    判的是**这一章有没有真正的图**，不是图在第几行：总览放在章首那段或一个总览小节里
    都合法，按位置推断它是不是总览会拦住合法产物；它讲没讲清整条业务归语义审查。
    """
    return _chapter_case(
        "业务流程",
        "主路径：进入页面 → 查询资格 → 风险确认 → 提交 → 查询结果。\n\n"
        "### 主路径\n\n1. 进入页面查询资格。\n2. 确认风险后提交。",
        "一次挂失从卡包进入，到看到真实结果结束：\n\n"
        "```mermaid\nflowchart TD\n  A[进入页面] --> B[查询资格]\n  B --> C[风险确认]\n"
        "  C --> D[提交]\n  D --> E[查询冻结结果]\n```\n\n"
        "### 主路径\n\n1. 进入页面查询资格。\n2. 确认风险后提交。",
        "没有图")


@checker
def s14_acceptance_bulleted(root: Path, ctx: Ctx) -> Outcome:
    """验收写成 bullet——编号与通过条件挤在一行文字里，没法逐条比对。"""
    return _chapter_case(
        "验收",
        "### 主流程\n\n"
        "- AC-R1：正常用户完成提交，只创建一次申请。\n"
        "- AC-1：未确认时提交不可用。",
        "### 主流程\n\n"
        "| 编号 | 可观察的通过条件 |\n|---|---|\n"
        "| AC-R1 | 正常用户完成提交，只创建一次申请。 |\n"
        "| AC-1 | 未确认时提交不可用，确认后可进入提交中。 |",
        "缺一张表")


#: 章级形态的工程底样：有章节合同与激活知识即可，章正文由各形态给正反两段
FORM_BASE = (REPO_ROOT / "test" / "fixtures" / "failure-modes"
             / "R01-verdict-echo" / "good")


def _chapter_case(chapter: str, bad: str, good: str, needle: str) -> Outcome:
    """章级必要结构：直接调 `chapterStructureProblems`，反例必须报出这一条，正例这一章不报。两头都验。"""
    outs = {}
    with tempfile.TemporaryDirectory() as tmp:
        for kind, body in (("bad", bad), ("good", good)):
            path = Path(tmp) / f"{kind}.md"
            path.write_text(body, encoding="utf-8")
            got, err = _story_rule(FORM_BASE, "chapter", chapter, str(path))
            if got is None:
                return Outcome(False, f"判据没跑成：{err}", infra=True)
            outs[kind] = got
    if not any(needle in x for x in outs["bad"]):
        return Outcome(False, f"反例没被点名（找「{needle}」）：{outs['bad'][:2]}", infra=True)
    if outs["good"]:
        return Outcome(False, f"正例被章级结构判据拦下：{outs['good'][:2]}", infra=True)
    return Outcome(True, "反例被点名、正例放行")


@checker
def s17_image_new_dir(root: Path, ctx: Ctx) -> Outcome:
    """同名图片被复制进新建的目录——按文件名比对的判据一路放行。

    实测一轮：模型自建了一个图片目录再复制一份，全树因此有五份同一张图。
    判据按登记的引用认，同名的登记引用要点出来，作者才知道该改指哪一份。
    """
    return _story_case(root, "chapter-images", ("同名的登记引用是",), "图片引的是既有落盘位置", "新目录里的副本引用被点名")


@checker
def s18_appendix_image(root: Path, ctx: Ctx) -> Outcome:
    """图整批迁进附录——正文的承接句留在原地，读者手边没有图。

    这一条与图守恒合围，把图逼回它讲的那一章。
    """
    return _story_case(root, "appendix", ("张图（",), "图在它讲的那一章", "附录里的图被点名")


_REF_RE = re.compile(r"([\w./-]+\.md)\)?[`]?「([^」]{2,20})」")
_SENT_SPLIT = re.compile(r"[。；\n]")


def _sentences(text: str) -> list[str]:
    """一段规则正文里可比的句子：去掉表格竖线与标记，规范化后够长的才算。"""
    out = []
    for raw in _SENT_SPLIT.split(text):
        line = raw.strip().strip("|").replace("|", " ")
        if line.startswith("#") or line.startswith("<!--"):
            continue
        norm = normalize(line)
        if len(norm) >= 18:
            out.append(norm)
    return out


def _prose(text: str) -> str:
    """Markdown 正文：去掉围栏代码块。代码块里是数据与命令的样例，样例标识在多处复用不是规则重复。"""
    out, fence = [], None
    for line in split_lines(text):
        m = re.match(r"^\s*(`{3,}|~{3,})", line)
        if m:
            mark = m.group(1)
            if fence is None:
                fence = mark
            elif mark[0] == fence[0] and len(mark) >= len(fence):
                fence = None
            continue
        if fence is None:
            out.append(line)
    return "\n".join(out)


def _section(text: str, name: str) -> str | None:
    """标题含 `name` 的那一节正文（到同级或更高级标题为止）。"""
    lines = split_lines(text)
    for i, l in enumerate(lines):
        m = re.match(r"^(#{1,6})\s+(.*)$", l)
        if m and name in m.group(2):
            level = len(m.group(1))
            body = []
            for l2 in lines[i + 1:]:
                m2 = re.match(r"^(#{1,6})\s", l2)
                if m2 and len(m2.group(1)) <= level:
                    break
                body.append(l2)
            return "\n".join(body)
    return None


@checker
def m19_rule_defined_twice(root: Path, ctx: Ctx) -> Outcome:
    """同一条规则在两处写正文。

    规则只在一处定义：别的文档用「<文件>「<节名>」」指过去，不再抄一遍。被指向的那一节就是定义处；
    它里面的规则句在别的交付文件里又原样出现，两处迟早只改到一处。
    比的是 Markdown 正文：围栏代码块里的数据与命令样例不算规则句，样例标识在多处复用不报。
    只证明覆盖内的机械重复，不代替语义上的单一真源审查。
    """
    files = iter_files(root, ALL_SUFFIXES, NON_MECHANISM_DIRS)
    texts = {p: (_prose(read_text(p)) if p.suffix == ".md" else read_text(p)) for p in files}
    defined: dict[str, tuple[Path, str]] = {}
    for text in texts.values():
        for rel, name in _REF_RE.findall(text):
            target = next((p for p in files if p.as_posix().endswith("/" + rel.lstrip("./"))
                           or p.name == rel), None)
            if target is None:
                continue
            body = _section(texts[target], name)
            for sent in _sentences(body or ""):
                defined.setdefault(sent, (target, name))
    hits = []
    for path, text in texts.items():
        norm = normalize(text.replace("|", " "))
        for sent, (target, name) in defined.items():
            if path != target and sent in norm:
                hits.append(f"{path.relative_to(root).as_posix()} 重写了 "
                            f"{target.relative_to(root).as_posix()}「{name}」里的规则：{sent[:30]}…")
    if hits:
        return Outcome(False, "同一规则多处定义：" + "；".join(sorted(set(hits))[:4]))
    return Outcome(True, f"{len(defined)} 句被引用的规则各只在定义处出现")


def _knowledge_structure_words(root: Path) -> set[str]:
    """从知识目录派生：知识名、角色名、节名与表头列名。"""
    words: set[str] = set()
    kdir = root / "knowledge" if (root / "knowledge").is_dir() else executor_ext() / "knowledge"
    for path in iter_files(kdir, (".md",)) if kdir.is_dir() else []:
        text = read_text(path)
        fm = re.match(r"^---\n(.*?)\n---", text, flags=re.S)
        if fm:
            data = yaml.safe_load(fm.group(1)) or {}
            words.add(str(data.get("name") or ""))
            words.update(str(r) for r in (data.get("roles") or []))
        for m in re.finditer(r"^##+\s+(.+?)\s*$", text, flags=re.M):
            words.add(re.sub(r"^\d+(\.\d+)*\.?\s*", "", m.group(1).split(" — ")[0]).strip())
        for line in split_lines(text):
            if line.startswith("|") and not set(line) <= set("|-: "):
                words.update(c.strip().strip("`") for c in line.strip("|").split("|"))
                break
    return {w for w in words if len(w) >= 4 and not w.isdigit()}


@checker
def m20_mechanism_writes_knowledge_structure(root: Path, ctx: Ctx) -> Outcome:
    """机制写死某份知识的结构：节名、角色名、表头列名或知识名出现在机制文件里。

    机制只引用协议与产物模板（Story 章节合同）定义的结构名；某份知识换了节名或列名，机制一个字不动也照常工作。
    词表从知识目录现场派生，减去协议与模板里出现的词。
    """
    words = _knowledge_structure_words(root)
    if not words:
        return Outcome(True, "无知识目录（不适用）")
    allowed = "\n".join(read_text(p) for p in iter_files(root, ALL_SUFFIXES)
                         if p.name in ("protocol.md", "story-chapters.json") or "templates" in p.parts)
    words = {w for w in words if w not in allowed}
    hits = []
    for path in iter_files(root, ALL_SUFFIXES, NON_MECHANISM_DIRS):
        # manifest 登记知识清单是它的职责；协议与模板定义结构名
        if path.name in ("protocol.md", "manifest.yaml", "story-chapters.json") or "templates" in path.parts:
            continue
        text = read_text(path)
        hits += [f"{path.relative_to(root).as_posix()}「{w}」" for w in sorted(words) if w in text]
    if hits:
        return Outcome(False, "机制写死知识结构：" + "；".join(hits[:5]))
    return Outcome(True, f"机制零知识结构词（派生 {len(words)} 个）")


@checker
def m21_environment_hardcoded(root: Path, ctx: Ctx) -> Outcome:
    """机制写死运行环境或来源仓：命令围栏标死某个 shell，或写出包自己的仓名。

    命令按宿主 shell 输出，围栏不标具体 shell；来源仓的判断看 manifest 的属性，不看名字。
    """
    fence = re.compile(r"```(powershell|pwsh|bash|sh|zsh|cmd|bat)\b")
    manifest = root / "manifest.yaml"
    name = None
    if manifest.is_file():
        try:
            name = str((yaml.safe_load(read_text(manifest)) or {}).get("name") or "") or None
        except yaml.YAMLError:
            return Outcome(False, "manifest.yaml 读不出来")
    hits = []
    for path in iter_files(root, ALL_SUFFIXES, NON_MECHANISM_DIRS):
        if path == manifest:
            continue
        for n, line in enumerate(split_lines(read_text(path)), start=1):
            if fence.search(line):
                hits.append(f"{path.relative_to(root).as_posix()}:{n} 围栏写死 shell")
            elif name and name in line:
                hits.append(f"{path.relative_to(root).as_posix()}:{n} 写出来源仓名「{name}」")
    if hits:
        return Outcome(False, "环境或来源仓写死：" + "；".join(hits[:5]))
    return Outcome(True, "命令围栏不标 shell，机制不写来源仓名")


#: 验证资产的名字。机制层提到它们，就是判据在照着某一份样本长——
#: 而样本是用来检验机制的，被检验的东西反过来指向检验它的东西，这条链就闭合成了自证。
VERIFICATION_ASSET_WORDS = ("金样", "golden", "fixtures", "夹具目录", "narrative-variants")


def maintenance_path_hits(line: str) -> list[str]:
    """一行里指向维护域的路径：从维护仓根的 ``test/`` 起头、下一段是维护域里实际存在的条目。

    按路径边界认：``test/`` 前面不能紧跟路径字符（字母、数字、``.``、``-``、``/``），所以
    ``docs/latest/``、``src/test/`` 这类别处的目录不算；下一段从维护域目录实读，不写词表。
    """
    names = sorted((p.name for p in (REPO_ROOT / "test").iterdir()), key=len, reverse=True)
    pattern = re.compile(r"(?<![\w./-])test/(?:" + "|".join(re.escape(n) for n in names) + r")(?![\w.-])")
    return [m.group(0) for m in pattern.finditer(line)]


@checker
def g02_mechanism_points_at_assets(root: Path, ctx: Ctx) -> Outcome:
    """机制层指向验证资产（金样、夹具、测试目录）。

    样本与夹具是用来检验机制的。机制层一旦提到金样或夹具，判据就从「形态规则」滑成了
    「照着那一份写」，换个业务域立刻不成立，而台账还是全绿。

    与 M02 分工：M02 判的是业务字面（单号、业务名），这条判的是**指向验证资产本身**。
    """
    def scan(lines):
        out = []
        for rel, n, line in lines:
            word = next((w for w in VERIFICATION_ASSET_WORDS if w in line), None)
            paths = maintenance_path_hits(line)
            if word or paths:
                out.append(f"{rel}:{n} 「{word or paths[0]}」")
        return out

    # 正反例内建：判项本身也要证明它抓得住、也不误伤——不然「零命中」可能只是它在空转
    sample = [("<样本>", 1, "写之前先照着金样那一份的第四章排布"),
              ("<样本>", 2, "按 test/cases/sample/case.yaml 的样子写"),
              ("<样本>", 3, "本章按合同的形态规则写就"),
              ("<样本>", 4, "Read docs/latest/reference.md before using the API."),
              ("<样本>", 5, "单测放在 entry/src/test/ 下")]
    caught = [c.split(":")[1].split(" ")[0] for c in scan(sample)]
    if caught != ["1", "2"]:
        return Outcome(False, f"判项正反例不对（命中第 {caught} 条，应为第 1、2 条）——它在空转或误伤")

    hits = scan((path.relative_to(root).as_posix(), n, line)
                for path in iter_files(root, ALL_SUFFIXES, NON_MECHANISM_DIRS)
                for n, line in enumerate(split_lines(read_text(path)), start=1))
    if hits:
        return Outcome(False, "机制层指向了验证资产：" + "；".join(hits[:5]))
    return Outcome(True, f"机制层不指向任何验证资产（词表 {len(VERIFICATION_ASSET_WORDS)} 项，反例可命中）")

_CHAIN_LINK = re.compile(r"\]\(([^)\s]+)\)")
_CHAIN_SCRIPT = re.compile(r"`((?:<ext>/)?[A-Za-z0-9_./-]+\.(?:mjs|py|js))`")
_CHAIN_OWNED = ("scripts/", "doc/extensions/", "<ext>/")


def _chain_files(root: Path):
    """作者必读链：主 agent 的阶段须知、子 agent 的作业书、Skill 正文。"""
    m = _mech_root(root)
    yield from m.glob("hooks/*/author.md")
    yield from m.glob("**/phases/*.md")
    for p in m.glob("**/SKILL.md"):
        if "examples" not in p.parts:
            yield p


def _chain_resolves(root: Path, src: Path, ref: str) -> bool:
    """相对写法逐级向上试：`rules/x.md` 写在 `skills/story/phases/` 里指的是 skill 根下那份。"""
    ref = ref.split("#")[0]
    if not ref:
        return True
    if ref.startswith("<ext>/"):
        ref = "doc/extensions/" + ref[len("<ext>/"):]
    cands = [root / ref]
    if ref.startswith("doc/extensions/devops/adapters/"):
        return True  # 2.0 业务侧对接实现归目标仓，不随通用机制包交付
    if ref.startswith("doc/extensions/adapters/"):
        return not (root / "devops" / "base").is_dir()  # 2.0 布局不再放行旧 1.x adapters 路径
    if ref.startswith("doc/extensions/"):
        tail = ref[len("doc/extensions/"):]
        if (root / "devops" / "base").is_dir():
            # 2.0 插件布局严格要求 doc/extensions/devops/...，不再静默放行旧 1.x doc/extensions/base/ 路径
            if tail.startswith("devops/base/"):
                cands.append(_mech_root(root) / tail[len("devops/base/"):])
            elif tail.startswith("devops/"):
                cands.append(root / tail)
        else:
            cands.extend([root / tail, _mech_root(root) / tail.removeprefix("base/")])
    cur = src.parent
    while True:
        cands.append(cur / ref)
        if cur == root:
            break
        cur = cur.parent
    return any(c.exists() for c in cands)


@checker
def r03_author_chain_dangling(root: Path, ctx: Ctx) -> Outcome:
    """作者必读链指向已删文件——模型照着链去读，读到的是 404。

    机制退场时最容易漏的不是代码而是**指路的那句话**：文件删了，指向它的作业书还在，
    下一个模型仍会去读、读不到就自己编一套。判的是 Markdown 链接（作者写它就是让人去读的）
    与脚本路径；工作区产物路径（`AR/story.md` 这类，在扩展包里本就不存在）与
    **历史版本结构签名**（adapt 用来识别旧版目标仓的文件名，故意不在本包里）不在判定面内。
    """
    hits = []
    for src in sorted(set(_chain_files(root))):
        for n, line in enumerate(split_lines(read_text(src)), start=1):
            refs = [r for r in _CHAIN_LINK.findall(line)
                    if not r.startswith(("http", "mailto:", "#"))]
            refs += [r for r in _CHAIN_SCRIPT.findall(line) if r.startswith(_CHAIN_OWNED)]
            for ref in refs:
                if not _chain_resolves(root, src, ref):
                    hits.append(f"{src.relative_to(root).as_posix()}:{n} → {ref}")
    if hits:
        return Outcome(False, "作者必读链指向不存在的文件：" + "；".join(hits[:5]))
    return Outcome(True, "作者必读链的引用全部落地")


@checker
def r04_flow_status_after_s5(root: Path, ctx: Ctx) -> Outcome:
    """需求级流程状态与登记幂等（schema: 1 state.json + story-cli.mjs 全链）。"""
    ext_root = executor_ext()
    cli_js = executor_base() / "skills/story/scripts/core/story-cli.mjs"
    access = executor_base() / "hooks/shared/framework-access.mjs"
    with tempfile.TemporaryDirectory() as tmp:
        # 1. S01/S02：未初始化 & human_question 只读与两次查询零写盘
        s01_work = Path(tmp) / "s01"
        s01_work.mkdir(parents=True, exist_ok=True)
        for fid, expected_src in (("LOCAL-17", "local"), ("AR99001", "system")):
            r1 = subprocess.run(["node", str(cli_js), "status", "--feature", fid, "--project-root", str(s01_work), "--json"],
                                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30)
            r2 = subprocess.run(["node", str(cli_js), "status", "--feature", fid, "--project-root", str(s01_work), "--json"],
                                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30)
            if r1.returncode != 0 or r2.returncode != 0 or r1.stdout != r2.stdout:
                return Outcome(False, f"S01 story-cli status（{fid}）未初始化查询失败或两次结果不等")
            parsed_s = json.loads(r1.stdout)
            if parsed_s.get("source") != expected_src or list(s01_work.iterdir()):
                return Outcome(False, f"S01 story-cli status（{fid}）source={parsed_s.get('source')} 或产生磁盘写入")

        design_fixture.ensure_framework(s01_work)
        ext_copy = s01_work / "doc" / "extensions"
        if not ext_copy.exists():
            shutil.copytree(ext_root, ext_copy, ignore=shutil.ignore_patterns("__pycache__", ".pytest_cache"))
        local_cli = ext_copy / "devops" / "base" / "skills" / "story" / "scripts" / "core" / "story-cli.mjs"
        local_access = ext_copy / "devops" / "base" / "hooks" / "shared" / "framework-access.mjs"
        feature = "LOCAL-17"
        feat_root = s01_work / "doc" / "features" / feature
        (feat_root / "inbox" / "RR").mkdir(parents=True, exist_ok=True)
        (feat_root / "inbox" / "RR" / "prd.md").write_text("# 产品需求\n\n幂等测试场景：客户提交申请后系统受理并反馈结果。\n", encoding="utf-8")
        (feat_root / "inbox" / ".classify.json").write_text('{"RR/prd.md":"RR"}', encoding="utf-8")
        for sub_args in (["next"], ["import"], ["next"]):
            subprocess.run(["node", str(local_cli), *sub_args, "--feature", feature, "--project-root", str(s01_work), "--json"],
                           capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60, check=True)
        s02_snap = {p.relative_to(s01_work).as_posix(): p.read_bytes() for p in s01_work.rglob("*") if p.is_file()}
        st_a = subprocess.run(["node", str(local_cli), "status", "--feature", feature, "--project-root", str(s01_work), "--json"],
                              capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30)
        st_b = subprocess.run(["node", str(local_cli), "status", "--feature", feature, "--project-root", str(s01_work), "--json"],
                              capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30)
        s02_snap_after = {p.relative_to(s01_work).as_posix(): p.read_bytes() for p in s01_work.rglob("*") if p.is_file()}
        if st_a.returncode != 0 or st_a.stdout != st_b.stdout or s02_snap != s02_snap_after:
            return Outcome(False, "S02 story-cli status（human_question）两次查询结果不等或发生写入")
        st_a_doc = json.loads(st_a.stdout)
        if st_a_doc.get("kind") != "human_question":
            return Outcome(False, f"S02 pending_question 未返回 kind=human_question：{st_a.stdout[:160]}")

        # 2. S02->S04 完整链路：decide -> admitted blueprint -> project -> check -> review -> publish --register
        ans_path = feat_root / "AR" / "story-src" / "answer-input.json"
        ans_path.write_text(json.dumps({
            "id": st_a_doc["question"], "basis": st_a_doc["basis"],
            "choice": "confirm_scope", "reply": "材料齐备，按已给产品需求完成业务评审稿。",
        }, ensure_ascii=False), encoding="utf-8")
        subprocess.run(["node", str(local_cli), "decide", "--feature", feature, "--input", str(ans_path),
                        "--project-root", str(s01_work), "--json"], capture_output=True, text=True, check=True, timeout=60)
        design_fixture.install_blueprint(s01_work, feature, local_access if local_access.is_file() else access)
        bp_yaml = feat_root / "blueprint" / "component-blueprint.yaml"
        bp_rev = feat_root / "blueprint" / "component-blueprint.review.md"
        state_path = feat_root / "AR" / "story-src" / "state.json"
        st_doc = json.loads(state_path.read_text(encoding="utf-8"))
        st_doc["blueprint"] = {
            "revision": yaml.safe_load(bp_yaml.read_text(encoding="utf-8")).get("revision", 1),
            "artifact_sha256": f"sha256:{hashlib.sha256(bp_yaml.read_bytes()).hexdigest()}",
            "projection_sha256": hashlib.sha256(bp_rev.read_bytes()).hexdigest(),
            "admission": {"status": "pass"},
        }
        state_path.write_text(json.dumps(st_doc, ensure_ascii=False, indent=2), encoding="utf-8")

        def cli(*cmd: str) -> subprocess.CompletedProcess:
            return subprocess.run(["node", str(local_cli), *cmd, "--feature", feature, "--project-root", str(s01_work), "--json"],
                                  capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)

        if cli("project").returncode != 0:
            return Outcome(False, "story-cli project 初始化十章骨架失败", infra=True)
        story_file = feat_root / "AR" / "story.md"
        story_txt = story_file.read_text(encoding="utf-8")
        story_txt = re.sub(rf"^#\s+{re.escape(feature)}\s*$", f"# {feature} 申请受理核验", story_txt, count=1, flags=re.M)
        mat_doc = json.loads((feat_root / "AR" / "story-src" / "materials.json").read_text(encoding="utf-8"))
        rr_it = next(it for it in mat_doc["items"] if it["class"] == "RR")
        story_txt = re.sub(r"<!--\s*待写：([^>]+?)\s*-->",
                           lambda m: (f"客户提交申请时进入{m.group(1)}处理，按已定规则完成审核与结果反馈。\n\n"
                                      "| 编号 | 场景与前置 | 触发动作 | 通过条件 | 预期结果 | 观察对象 | 负责方 |\n|---|---|---|---|---|---|---|\n"
                                      "| AC-1 | 已填申请单 | 客户提交申请 | 页面展示受理回执且后台落库 | 展示受理回执 | 受理结果页 | 钱包客户端与服务端 |\n"
                                      if m.group(1).strip() == "验收"
                                      else ("" if m.group(1).strip() == "附录"
                                            else ("### 业务流程总览\n\n客户提交申请时进入业务流程处理：\n\n"
                                                  "```mermaid\nsequenceDiagram\n    Caller->>Service: 提交申请\n    Service-->>Caller: 返回受理回执\n```\n"
                                                  if m.group(1).strip() == "业务流程"
                                                  else ("### 交付物\n\n| 交付物 | 给谁 | 做什么用 |\n|---|---|---|\n| 申请受理说明 | 评审人 | 核对申请受理业务行为与验收 |\n"
                                                        if m.group(1).strip() == "交付与上线"
                                                        else f"客户提交申请时进入{m.group(1)}阶段，由受理服务检查必填参数、更新状态并在完成后通知调用方。")))),
                           story_txt)
        story_txt = story_txt.replace("#### 10.1.1 端云接口\n", "#### 10.1.1 端云接口\n\n按蓝图沿用既有限额受理接口。\n")
        story_txt = story_txt.replace("#### 10.1.2 数据与存储\n", "#### 10.1.2 数据与存储\n\n沿用本地申请状态字段。\n")
        story_txt = story_txt.replace("### 10.2 规约\n", "### 10.2 规约\n\n按蓝图要求落实输入校验与异常处理。\n")
        story_txt = story_txt.replace("### 10.3 埋点\n", "### 10.3 埋点\n\n不涉及新增埋点事件。\n")
        story_txt = story_txt.replace(
            "### 10.4 材料清单",
            f"### 10.4 材料清单\n\n| 材料 | 来源 | 贡献 |\n|---|---|---|\n| [产品需求](<../{rr_it['reading']['path']}>) | [原件](<../{rr_it['source']['path']}>) | 采用申请受理流程 |\n",
        )
        story_txt = re.sub(
            r"<!--\s*待画：正式图[^>]*-->",
            "<!-- story-figure:FLOW-1:begin -->\n```mermaid\nsequenceDiagram\n    Caller->>Service: 提交申请\n    Service-->>Caller: 返回受理回执\n```\n<!-- story-figure:FLOW-1:end -->",
            story_txt,
        )
        story_file.write_text(story_txt, encoding="utf-8")
        if cli("project").returncode != 0 or cli("check").returncode != 0:
            return Outcome(False, f"story-cli check 未通过：{cli('check').stdout[:200]}", infra=True)
        prep = cli("review", "--prepare", "--reader", "task")
        if prep.returncode != 0:
            return Outcome(False, f"review --prepare 失败：{(prep.stdout + prep.stderr)[:200]}", infra=True)
        prep_doc = json.loads(prep.stdout)
        rep_abs = s01_work / prep_doc["report"]
        rep_abs.parent.mkdir(parents=True, exist_ok=True)
        rep_abs.write_text(f"content_key: {prep_doc['contentKey']}\nconclusion: pass\nenhance_figures: none\n\n## 第一章首答\n目标与边界清晰。\n", encoding="utf-8")
        rep_sha = hashlib.sha256(rep_abs.read_bytes()).hexdigest()
        recv = cli("review", "--receive", "--task", prep_doc["task"],
                   "--completion", json.dumps({"invocation": "r04-call-1", "state": "completed"}),
                   "--receipt", json.dumps({"status": "ok", "report_path": rep_abs.name, "sha256": rep_sha, "blocker_count": 0}),
                   "--executor", "r04-reviewer")
        if recv.returncode != 0:
            return Outcome(False, f"review --receive 失败：{(recv.stdout + recv.stderr)[:200]}", infra=True)
        reg1 = cli("publish", "--register")
        if reg1.returncode != 0:
            return Outcome(False, f"首次 publish --register 失败：{(reg1.stdout + reg1.stderr)[:200]}")

        tree = lambda: {p.relative_to(s01_work).as_posix(): p.read_bytes() for p in (s01_work / "doc" / "features").rglob("*") if p.is_file()}
        settled = tree()
        w1, w2 = cli("status"), cli("status")
        if w1.returncode != 0 or w1.stdout != w2.stdout or tree() != settled:
            return Outcome(False, "登记成文之后连查两次 status 结果不一致或产生额外写入")
        w_doc = json.loads(w1.stdout)
        if w_doc.get("stage") != "S5":
            return Outcome(False, f"登记成文后 stage={w_doc.get('stage')}，期望 S5")

        reg2 = cli("publish", "--register")
        reg2_doc = json.loads(reg2.stdout) if reg2.returncode == 0 else {}
        if reg2.returncode != 0 or reg2_doc.get("idempotent") is not True or tree() != settled:
            return Outcome(False, "同件重复 publish --register 未保持幂等或修改了登记时刻/文件")

        base_rel = json.loads(reg1.stdout)["story"]["baseline"]["path"]
        orig_base_bytes = (s01_work / base_rel / "story.md").read_bytes()
        story_file.write_text(story_txt + "\n补充变更记录用于验证失鲜回退。\n", encoding="utf-8")
        st_stale = cli("status")
        st_stale_doc = json.loads(st_stale.stdout) if st_stale.returncode == 0 else {}
        if st_stale.returncode != 0 or st_stale_doc.get("stage") != "S4":
            return Outcome(False, f"改源后 status 应退回 S4，实际 {st_stale_doc.get('stage')}")
        if (s01_work / base_rel / "story.md").read_bytes() != orig_base_bytes:
            return Outcome(False, "改源后原登记基线被覆写")
    return Outcome(True, "S01/S02 只读与 S04 登记幂等、同件复核及改源失鲜/基线保全全链成立")


def _norm(text: str) -> str:
    """同文比对的规范化：只去空白与强调符，不做同义归并。"""
    return re.sub(r"[\s`*　]", "", str(text or ""))


# --------------------------------------------------------------------------- #
# 运行
# --------------------------------------------------------------------------- #


@dataclass
class Report:
    results: list[ModeResult] = field(default_factory=list)

    def add(self, r: ModeResult) -> None:
        self.results.append(r)

    @property
    def failed(self) -> list[ModeResult]:
        return [r for r in self.results if r.status == "FAIL"]

    @property
    def skipped(self) -> list[ModeResult]:
        return [r for r in self.results if r.status == "SKIP"]


#: 发现者不是脚本时它是谁。缺省 script —— 不写这个字段的形态照旧跑 checker。
#:
#: - ``verifier`` / ``behavior_test``：判据挪给另一个执行体；
#: - ``observed``：不挪给谁，就在真实运行的结果里看。这一档必须写 ``observed_by``——
#:   不写清「谁在什么时候看什么」，「由真实结果兜底」就只是一句话。
DELEGATES = ("observed", "verifier", "behavior_test")


def delegated_to(mode: dict) -> str:
    """这一条的发现者是不是已经换人了。

    换人要有人签字（reason + approved_by）：把一条形态从脚本手里拿走，等于承认
    「机械发现者缺席、由别的东西兜底」，那是需要有人负责的决定，不是改个字段。
    """
    who = str(mode.get("responsibility", "")).strip()
    return who if who in DELEGATES else ""


def load_ledger() -> list[dict]:
    if not LEDGER.exists():
        print(f"[FATAL] 台账不存在：{LEDGER}", file=sys.stderr)
        raise SystemExit(2)
    data = yaml.safe_load(read_text(LEDGER)) or {}
    modes = data.get("modes") or []
    if not modes:
        print("[FATAL] 台账为空——派生为空必须出声，不当作通过", file=sys.stderr)
        raise SystemExit(2)
    return modes


def run_checker(name: str, root: Path, ctx: Ctx) -> Outcome:
    fn = CHECKERS.get(name)
    if fn is None:
        return Outcome(False, f"checker `{name}` 未实现")
    try:
        return fn(root, ctx)
    except Exception as exc:  # noqa: BLE001 —— 解析失败必须响亮，不静默当通过
        return Outcome(False, f"checker 执行异常：{type(exc).__name__}: {exc}", infra=True)


def fixture_ctx(fixture: Path, mode: dict) -> Ctx:
    knowledge = fixture / "_knowledge"
    return Ctx(
        knowledge_root=knowledge if knowledge.exists() else None,
        extension_root=fixture if mode["target"] == "mechanism" else None,
        project_root=fixture,
        label=fixture.name,
    )


def features_dir(project_root: Path) -> Path:
    """消费工程的需求目录：按它 framework.config.json 的 paths.features_dir。"""
    config = project_root / "framework.config.json"
    rel = "doc/features"
    if config.is_file():
        rel = json.loads(config.read_text(encoding="utf-8")).get("paths", {}).get("features_dir") or rel
    return project_root / rel


def self_check_jobs(mode: dict) -> list:
    """一条形态的夹具自检拆成单项：台账缺项立即给结果（ModeResult），能跑的给任务（`("self", mode, 哪一份夹具)`）。

    ``self_check: internal`` 的形态例外：它的正反例内建在 checker 的数据里
    （每条样本各带预期），外部 bad/good 目录对它没有意义——那种形态跑一次 checker
    本身，checker 内部逐条比对预期并把偏离项报出来。
    """
    if str(mode.get("self_check", "")).strip() == "internal":
        return [("self", mode, "internal")]
    out: list = []
    for kind in ("bad_fixture", "good_fixture"):
        rel = mode.get(kind)
        if not rel:
            out.append(ModeResult(mode["id"], "self_check", kind, "FAIL", f"台账缺 {kind}"))
        elif not (REPO_ROOT / rel).exists():
            out.append(ModeResult(mode["id"], "self_check", rel, "FAIL", "夹具目录不存在"))
        else:
            out.append(("self", mode, kind))
    return out


def self_check_one(mode: dict, kind: str) -> ModeResult:
    """一份夹具的自检：反夹具必 FAIL、正夹具必 PASS；internal 跑一次 checker 看它自己的逐分支预期。"""
    if kind == "internal":
        outcome = run_checker(mode["checker"], executor_ext(), Ctx(
            knowledge_root=executor_ext() / "knowledge",
            extension_root=executor_ext(),
            project_root=PROJECT_ROOT,
        ))
        return ModeResult(mode["id"], "self_check", "internal（逐分支预期）",
                          "PASS" if outcome.ok else "FAIL", outcome.evidence)
    expect_ok = kind == "good_fixture"
    path = REPO_ROOT / mode[kind]
    outcome = run_checker(mode["checker"], path, fixture_ctx(path, mode))
    # 装配或执行出错不是「判出了形态」：反夹具也不因此算拦住
    ok = outcome.ok is expect_ok and not outcome.infra
    return ModeResult(
        mode["id"], "self_check", kind, "PASS" if ok else "FAIL",
        outcome.evidence if ok
        else f"期望 {'PASS' if expect_ok else 'FAIL'}，实际 {'PASS' if outcome.ok else 'FAIL'}：{outcome.evidence}",
    )


def run_job(job: tuple) -> ModeResult:
    """进程池里跑的一项：一份夹具的自检，或一个真实目标的检查。"""
    if job[0] == "self":
        _, mode, kind = job
        return self_check_one(mode, kind)
    _, mode, label, root, ctx = job
    outcome = run_checker(mode["checker"], root, ctx)
    return ModeResult(mode["id"], "real_target", label, "PASS" if outcome.ok else "FAIL", outcome.evidence)


def _init_worker(project_root: Path) -> None:
    """子进程按本次的消费工程定执行器位置（主进程在 main 里设的全局，子进程要重设）。"""
    global PROJECT_ROOT
    PROJECT_ROOT = project_root


def real_targets(mode: dict, feature_roots: list[Path], extension_root: Path,
                 project_root: Path) -> list[tuple[str, Path, Ctx]]:
    if mode["target"] == "mechanism":
        return [
            (
                extension_root.relative_to(REPO_ROOT).as_posix()
                if extension_root.is_relative_to(REPO_ROOT)
                else str(extension_root),
                extension_root,
                Ctx(knowledge_root=extension_root / "knowledge", extension_root=extension_root,
                    project_root=project_root),
            )
        ]
    out = []
    for fr in feature_roots:
        out.append((fr.name, fr, Ctx(knowledge_root=extension_root / "knowledge",
                                     project_root=project_root)))
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="失效形态全量回归（G1）")
    ap.add_argument("--feature", action="append", default=[], help="feature 名（可多次）")
    ap.add_argument("--feature-root", action="append", default=[], help="feature 根目录（可多次）")
    ap.add_argument("--extension-dir", default=str(DEFAULT_EXTENSION_DIR),
                    help="源码静态扫描的扩展源（缺省开发源 extensions）")
    ap.add_argument("--project-root", default=str(DEFAULT_PROJECT_ROOT),
                    help="消费工程根（缺省 demo）：知识自检与 --feature 都按它的配置解析；"
                    "开发版集成检查给装好开发源的工程")
    ap.add_argument("--self-check", action="store_true", help="只跑夹具自检")
    ap.add_argument("--list", action="store_true", help="列出台账")
    ap.add_argument("--quiet", action="store_true", help="只打印失败与汇总")
    ap.add_argument("--jobs", type=int, default=min(32, os.cpu_count() or 1),
                    help="并行进程数（缺省取 CPU 核数，最多 32）；1 为串行，排障时用。"
                    "各项检查只写自己的临时目录，结果按台账顺序输出，与串行一致")
    ap.add_argument(
        "--historical",
        action="store_true",
        help="观察档：对实施前基线样本跑产物类 checker。这些样本本就含历史缺陷，"
        "检出是预期结果（等同于额外的反夹具），**不参与 PASS/FAIL**。",
    )
    args = ap.parse_args(argv)

    modes = load_ledger()

    if args.list:
        print(f"{'id':42} {'target':10} {'status':20} checker")
        for m in modes:
            print(f"{m['id']:42} {m['target']:10} {m['status']:20} {m['checker']}")
        return 0

    extension_root = Path(args.extension_dir)
    if not extension_root.is_absolute():
        extension_root = REPO_ROOT / extension_root
    project_root = Path(args.project_root)
    if not project_root.is_absolute():
        project_root = REPO_ROOT / project_root
    global PROJECT_ROOT
    PROJECT_ROOT = project_root

    feature_roots: list[Path] = []
    for name in args.feature:
        feature_roots.append(features_dir(project_root) / name)
    for raw in args.feature_root:
        feature_roots.append(Path(raw))
    feature_roots = [p for p in feature_roots if p.exists()]

    report = Report()
    #: 按台账顺序排好的结果位：ModeResult 是立即结果，元组是要跑的检查
    slots: list = []
    print("=" * 78)
    print("失效形态全量回归（口径：夹具自检必须正反判定正确；真实目标只跑 status=fixed）")
    print(f"台账 {LEDGER.relative_to(REPO_ROOT).as_posix()}：{len(modes)} 条")
    print(f"扩展根 {extension_root}")
    print(f"消费工程 {project_root}（执行器取其中装的扩展：{executor_ext()}）")
    print(
        f"产物目标 {len(feature_roots)} 个："
        + (", ".join(p.name for p in feature_roots) or "（无——产物类形态须用 --feature 指定新产物）")
    )
    print("=" * 78)

    for mode in modes:
        if mode["status"] == "retired":
            if not mode.get("reason") or not mode.get("approved_by"):
                slots.append(ModeResult(mode["id"], "ledger", "-", "FAIL", "retired 缺 reason/approved_by"))
            continue
        who = delegated_to(mode)
        if who:
            missing = [k for k in ("reason", "approved_by") if not mode.get(k)]
            if who == "observed" and not mode.get("observed_by"):
                missing.append("observed_by")
            if missing:
                slots.append(ModeResult(mode["id"], "ledger", "-", "FAIL",
                                        f"责任委派缺 {'/'.join(missing)}——换发现者要有人签字，"
                                        "observed 还要写清真实运行里谁看什么"))
            else:
                slots.append(ModeResult(mode["id"], "delegated", who, "SKIP", mode["reason"]))
            continue
        slots.extend(self_check_jobs(mode))

    if not args.self_check:
        for mode in modes:
            if delegated_to(mode):
                continue
            if mode["status"] != "fixed":
                if mode["status"] == "pending_capability":
                    slots.append(
                        ModeResult(mode["id"], "real_target", "-", "SKIP", "目标能力尚未建（非回归失败）")
                    )
                continue
            for label, root, ctx in real_targets(mode, feature_roots, extension_root, project_root):
                slots.append(("real", mode, label, root, ctx))

    jobs = [x for x in slots if isinstance(x, tuple)]
    if args.jobs > 1 and len(jobs) > 1:
        with ProcessPoolExecutor(max_workers=args.jobs, initializer=_init_worker,
                                 initargs=(project_root,)) as pool:
            done = iter(list(pool.map(run_job, jobs)))
    else:
        done = iter([run_job(j) for j in jobs])
    for slot in slots:
        report.add(next(done) if isinstance(slot, tuple) else slot)

    historical_rows: list[tuple[str, str, bool, str]] = []
    if args.historical:
        samples = historical_samples()
        for mode in modes:
            if mode["status"] == "retired" or mode["target"] != "product":
                continue
            for sample in samples:
                outcome = run_checker(
                    mode["checker"], sample, Ctx(knowledge_root=extension_root / "knowledge",
                                                 project_root=project_root)
                )
                label = sample.relative_to(RETURNED_FEATURES_DIR).as_posix()
                historical_rows.append((mode["id"], label, outcome.ok, outcome.evidence))

    by_mode: dict[str, list[ModeResult]] = {}
    for r in report.results:
        by_mode.setdefault(r.mode_id, []).append(r)
    for mode_id, results in by_mode.items():
        worst = "FAIL" if any(r.status == "FAIL" for r in results) else (
            "SKIP" if all(r.status == "SKIP" for r in results) else "PASS"
        )
        if args.quiet and worst == "PASS":
            continue
        print(f"\n[{worst}] {mode_id}")
        for r in results:
            if args.quiet and r.status == "PASS":
                continue
            print(f"    {r.status:5} {r.stage:12} {r.target:24} {r.evidence}")

    if args.historical:
        detected = [r for r in historical_rows if not r[2]]
        print("\n" + "-" * 78)
        print(
            f"历史样本观察档（实施前基线，不参与 PASS/FAIL）：{len(historical_rows)} 次检查，"
            f"检出 {len(detected)} 处历史缺陷"
        )
        for mode_id, sample, _, evidence in detected:
            print(f"    检出 {mode_id:42} {sample:12} {evidence[:100]}")
        print("-" * 78)

    total = len(by_mode)
    failed = {r.mode_id for r in report.failed}
    delegated = {mid for mid, rs in by_mode.items()
                 if mid not in failed and any(r.stage == "delegated" for r in rs)}
    skipped_only = {
        mid for mid, rs in by_mode.items()
        if mid not in failed and mid not in delegated and all(r.status == "SKIP" for r in rs)
    }
    print("\n" + "=" * 78)
    print(
        f"形态 {total} 条：FAIL {len(failed)}，SKIP(能力未建) {len(skipped_only)}，"
        f"委派 {len(delegated)}，PASS {total - len(failed) - len(skipped_only) - len(delegated)}"
    )
    if delegated:
        print("责任已委派（发现者不是脚本）：" + "、".join(sorted(delegated)))
    if failed:
        print("失败形态：" + "、".join(sorted(failed)))
    print("=" * 78)
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
