"""保护测试域 2.x 金样的登记身份、权威来源和正式图源接线。

指纹取 SHA-256 前 16 位。结构检查与人工审定、真实产品交付各自留证。
"""
from __future__ import annotations

import hashlib
import re
import shutil
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.parse import unquote, urlsplit
from zipfile import ZipFile

import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
GOLDEN = REPO_ROOT / "test" / "golden"

REGISTRY = {
    "auto-topup/.backups/local/AR/AR-AR90006-v1.md": "e3c9a0c6933f8917",
    "auto-topup/.backups/local/AR/design-聚合-v1.md": "0f10c2d9c38dfee2",
    "auto-topup/.backups/local/RR/RR-RR90006-v1.md": "e90230c22fec374c",
    "auto-topup/.backups/local/RR/prd-聚合-v1.md": "5edf9c05315dedad",
    "auto-topup/.backups/local/RR/prd-聚合-v2.md": "64c14a0b7366561f",
    "auto-topup/.backups/local/RR/交通卡自动充值-v1.md": "a736ba2f6424549e",
    "auto-topup/.backups/local/RR/交通卡自动充值-v2-v1.md": "f6f4b404bfc6cb89",
    "auto-topup/.backups/local/SR/SR-SR90006-v1.md": "d8a0e00cddf1ca0e",
    "auto-topup/.backups/local/SR/design-聚合-v1.md": "b95e7ef0c185565a",
    "auto-topup/.backups/local/inbox/fetch-20261204-045418/AR-design.e3c9a0c6933f8917.md": "e3c9a0c6933f8917",
    "auto-topup/.backups/local/inbox/fetch-20261204-045418/RR-prd.e90230c22fec374c.md": "e90230c22fec374c",
    "auto-topup/.backups/local/inbox/fetch-20261204-045418/SR-design.d8a0e00cddf1ca0e.md": "d8a0e00cddf1ca0e",
    "auto-topup/.backups/local/inbox/交通卡自动充值-v2.6ea136a4df8d63a9.docx": "6ea136a4df8d63a9",
    "auto-topup/.backups/local/inbox/交通卡自动充值.97b1ea3707be41a3.docx": "97b1ea3707be41a3",
    "auto-topup/AR/design.md": "0f10c2d9c38dfee2",
    "auto-topup/AR/figures/fig-2be7f8c1.svg": "9e04a3adaa72a7f7",
    "auto-topup/AR/figures/fig-3094aa14.svg": "225ff68ccb664c6c",
    "auto-topup/AR/figures/fig-69379e1e.svg": "bf05418f9dca3f58",
    "auto-topup/AR/figures/fig-6ed7dcfd.svg": "8accaac546a35db2",
    "auto-topup/AR/figures/fig-716dd528.svg": "f315f1e92a5135ef",
    "auto-topup/AR/figures/fig-81153db7.svg": "e3f125a552fa08db",
    "auto-topup/AR/figures/fig-f13a02b4.svg": "24d53fd8f951d610",
    "auto-topup/AR/story-src/answers/人工答复-v2.md": "8b372ae1d7547710",
    "auto-topup/AR/story-src/figures/fig-2be7f8c1.mmd": "14052b9dd75c1b58",
    "auto-topup/AR/story-src/figures/fig-3094aa14.mmd": "e1c6faaf6db80775",
    "auto-topup/AR/story-src/figures/fig-63ff0dd7.mmd": "1561a233535b34a2",
    "auto-topup/AR/story-src/figures/fig-69379e1e.mmd": "3a4b00440a4a71b7",
    "auto-topup/AR/story-src/figures/fig-6ed7dcfd.mmd": "33eb00a66d19b6c5",
    "auto-topup/AR/story-src/figures/fig-716dd528.mmd": "dcd50473368348f2",
    "auto-topup/AR/story-src/figures/fig-81153db7.mmd": "e49065bf6cc0ff06",
    "auto-topup/AR/story-src/figures/fig-f13a02b4.mmd": "d396ac2e52177f75",
    "auto-topup/AR/story-src/meetings/交通卡澄清会记录-0903/23fdc64d/corrections.json": "cc8b91cc6bf88ffd",
    "auto-topup/AR/story-src/meetings/交通卡澄清会记录-0903/23fdc64d/evidence.md": "a1378da38cb61d5f",
    "auto-topup/AR/story-src/meetings/交通卡澄清会记录-0903/23fdc64d/original.docx": "23fdc64db20cedfa",
    "auto-topup/AR/story-src/meetings/交通卡澄清会记录-0903/23fdc64d/raw.md": "b14a6e304ac548c8",
    "auto-topup/AR/story-src/meetings/交通卡澄清会记录-0903/23fdc64d/source.json": "5428011a68fa07ce",
    "auto-topup/AR/story.md": "ae8cb3c3961c4eb1",
    "auto-topup/README.md": "d67d279ce06c5140",
    "auto-topup/RR/prd.md": "d58d149d989d7f92",
    "auto-topup/SR/design.md": "b95e7ef0c185565a",
    "auto-topup/blueprint/component-blueprint.review.md": "24c0e5bb89cd2ee1",
    "auto-topup/blueprint/component-blueprint.yaml": "9202603306166fb1",
    "auto-topup/blueprint/contracts/mappings.yaml": "404f8d38b9748c04",
    "auto-topup/blueprint/contracts/se-interfaces.yaml": "e7e1193262334fa7",
    "auto-topup/blueprint/questioning/2073735579b1cdf1/reply.md": "aa84e431d70a98d9",
    "auto-topup/blueprint/questioning/6e896cb172147063/reply.md": "faef0493944471fe",
    "auto-topup/blueprint/questioning/bd6c96357b7ce2f8/reply.md": "ebe0ffcf9fdc73fd",
    "auto-topup/blueprint/questioning/ceaa9be51e5f3136/reply.md": "58d12ce2778d96a7",
    "auto-topup/blueprint/questioning/ee6efdd15a47a6f7/reply-relations.md": "531463669e965678",
    "auto-topup/blueprint/questioning/ee6efdd15a47a6f7/reply.md": "4a44ff1641d97a84",
    "auto-topup/blueprint/requirement-source-materialization.json": "f7c3a6b7b1afb249",
    "auto-topup/cu-auto-topup/acceptance.yaml": "8bb3b9c0fe8ca7b9",
    "auto-topup/cu-auto-topup/change-unit.yaml": "68935b0efbf1474b",
    "auto-topup/cu-auto-topup/contracts.yaml": "da628c3594958639",
    "auto-topup/cu-auto-topup/plan/plan.md": "0649dd5e6943b058",
    "auto-topup/cu-auto-topup/spec/spec.md": "554d81c138f55eb3",
    "auto-topup/update/AR/figures/fig-2be7f8c1.svg": "9e04a3adaa72a7f7",
    "auto-topup/update/AR/figures/fig-3094aa14.svg": "225ff68ccb664c6c",
    "auto-topup/update/AR/figures/fig-69379e1e.svg": "bf05418f9dca3f58",
    "auto-topup/update/AR/figures/fig-6ed7dcfd.svg": "8accaac546a35db2",
    "auto-topup/update/AR/figures/fig-716dd528.svg": "f315f1e92a5135ef",
    "auto-topup/update/AR/figures/fig-7b4a0921.svg": "1b13e877b276e580",
    "auto-topup/update/AR/figures/fig-81153db7.svg": "e3f125a552fa08db",
    "auto-topup/update/AR/figures/fig-f13a02b4.svg": "24d53fd8f951d610",
    "auto-topup/update/AR/story-src/figures/fig-2be7f8c1.mmd": "14052b9dd75c1b58",
    "auto-topup/update/AR/story-src/figures/fig-3094aa14.mmd": "e1c6faaf6db80775",
    "auto-topup/update/AR/story-src/figures/fig-63ff0dd7.mmd": "1561a233535b34a2",
    "auto-topup/update/AR/story-src/figures/fig-69379e1e.mmd": "3a4b00440a4a71b7",
    "auto-topup/update/AR/story-src/figures/fig-6ed7dcfd.mmd": "33eb00a66d19b6c5",
    "auto-topup/update/AR/story-src/figures/fig-716dd528.mmd": "dcd50473368348f2",
    "auto-topup/update/AR/story-src/figures/fig-7b4a0921.mmd": "6bf5fe46dd73d729",
    "auto-topup/update/AR/story-src/figures/fig-81153db7.mmd": "e49065bf6cc0ff06",
    "auto-topup/update/AR/story-src/figures/fig-f13a02b4.mmd": "d396ac2e52177f75",
    "auto-topup/update/AR/story.md": "7ab0d24f6a622e94",
    "auto-topup/update/blueprint/component-blueprint.review.md": "ac14a0f796e77bf9",
    "auto-topup/update/blueprint/component-blueprint.yaml": "7d7df48d90615971",
    "auto-topup/update/human-edit.md": "f5789cbbcaa67e14",
    "auto-topup/update/inputs/review-feedback.md": "aced894972bfeb8f",
    "auto-topup/update/inputs/交通卡自动充值-v2.docx": "6ea136a4df8d63a9",
    "auto-topup/ux-reference/detail-entry.png": "e55267f8f86040fb",
    "auto-topup/ux-reference/disabled-state.png": "51b5534e0f41475b",
    "auto-topup/ux-reference/manage-page.png": "82f43d7097857bee",
    "auto-topup/ux-reference/signup-page.png": "21deaebf784a3fd0",
    "auto-topup/ux-reference/verify-page.png": "d8c0f6d92aadeb69",
    "car-key-sharing/AR/figures/fig-01f48b7f.svg": "362eadd7c14791f2",
    "car-key-sharing/AR/figures/fig-102a9e1d.svg": "2e32aa5a0a9fe683",
    "car-key-sharing/AR/figures/fig-3e34f2ce.svg": "7fe21046cb4ff884",
    "car-key-sharing/AR/figures/fig-48514840.svg": "c3c1b57be6fea7d9",
    "car-key-sharing/AR/figures/fig-c54ec4f7.svg": "9c9869f34b880265",
    "car-key-sharing/AR/figures/fig-cc15f9d1.svg": "9b0a26b3e271d491",
    "car-key-sharing/AR/figures/fig-daa41ae0.svg": "49319736b52c60f4",
    "car-key-sharing/AR/figures/fig-revoke-delivery.svg": "ebd522ce0ca07f54",
    "car-key-sharing/AR/story-src/answers/人工答复-v1.json": "2d15fc609f0c7301",
    "car-key-sharing/AR/story-src/answers/人工答复-v1.md": "fcf6c9b958f90336",
    "car-key-sharing/AR/story-src/answers/人工答复-v2.json": "49cc0f2d377bd06e",
    "car-key-sharing/AR/story-src/answers/人工答复-v2.md": "809ae311110c77c9",
    "car-key-sharing/AR/story-src/figures/fig-01f48b7f.mmd": "ec16d49496257431",
    "car-key-sharing/AR/story-src/figures/fig-102a9e1d.mmd": "761294c3e606fc9b",
    "car-key-sharing/AR/story-src/figures/fig-3e34f2ce.mmd": "c29559ea9d467577",
    "car-key-sharing/AR/story-src/figures/fig-48514840.mmd": "dea74169b647d3d4",
    "car-key-sharing/AR/story-src/figures/fig-88da0368.mmd": "6131c7aecfac132a",
    "car-key-sharing/AR/story-src/figures/fig-c54ec4f7.mmd": "5d29dbb5c27d67d6",
    "car-key-sharing/AR/story-src/figures/fig-cc15f9d1.mmd": "0d52dc14173d3ff1",
    "car-key-sharing/AR/story-src/figures/fig-daa41ae0.mmd": "e512021ee9379659",
    "car-key-sharing/AR/story-src/figures/fig-revoke-delivery.mmd": "2f4a7668e469783d",
    "car-key-sharing/AR/story.md": "e2c43413acb3242c",
    "car-key-sharing/README.md": "4465e7ce4a8310bc",
    "car-key-sharing/blueprint/component-blueprint.review.md": "9998e3960e20cff7",
    "car-key-sharing/blueprint/component-blueprint.yaml": "2401833c885a3017",
    "car-key-sharing/blueprint/contracts/mappings.yaml": "c368905951932053",
    "car-key-sharing/blueprint/contracts/se-interfaces.yaml": "813b9f924db0fa24",
    "car-key-sharing/blueprint/scope-items.json": "7156a0866f1b1597",
    "car-key-sharing/cu-key-sharing/acceptance.yaml": "ee04e2e4dc183751",
    "car-key-sharing/cu-key-sharing/change-unit.yaml": "c11d3bdd7a4c324c",
    "car-key-sharing/cu-key-sharing/contracts.yaml": "fe0ed49402011f18",
    "car-key-sharing/cu-key-sharing/plan/plan.md": "06e6ade9b973689f",
    "car-key-sharing/cu-key-sharing/spec/spec.md": "20c1cc214e62e05f",
    "car-key-sharing/cu-key-sharing/use-cases.yaml": "786a8667aa382a72",
    "car-key-sharing/sources/accept-ux.md": "e8c29196d1bdc27f",
    "car-key-sharing/sources/design.md": "68ff916dff8a6b00",
    "car-key-sharing/sources/prd.md": "f995d7da7ce8682d",
    "car-key-sharing/ux-reference/accept-page.png": "1346085815ac904a",
    "car-key-sharing/ux-reference/key-card-detail.png": "addfac5527cca5be",
    "car-key-sharing/ux-reference/share-manage.png": "4964785b9cd2268e",
    "car-key-sharing/ux-reference/share-setup.png": "dd866e4c5b9f27a7",
}
#: 正本目录里除登记文件外只有入口说明
ENTRY = "README.md"

CASES = ("auto-topup", "car-key-sharing")
DOCUMENTS = {
    "auto-topup": (
        "AR/story.md",
        "update/AR/story.md",
        "cu-auto-topup/spec/spec.md",
        "cu-auto-topup/plan/plan.md",
    ),
    "car-key-sharing": (
        "AR/story.md",
        "cu-key-sharing/spec/spec.md",
        "cu-key-sharing/plan/plan.md",
    ),
}
UX_PROTOTYPES = {
    "auto-topup": {"detail-entry.png", "signup-page.png", "verify-page.png", "manage-page.png", "disabled-state.png"},
    "car-key-sharing": {"share-setup.png", "share-manage.png", "accept-page.png", "key-card-detail.png"},
}
TEXT_SUFFIXES = {".md", ".mmd", ".svg", ".yaml", ".json"}
SVG_NS = "{http://www.w3.org/2000/svg}"


def canonical_bytes(path: Path) -> bytes:
    data = path.read_bytes()
    if path.suffix in TEXT_SUFFIXES:
        data = data.replace(b"\r\n", b"\n")
    return data


def digest(path: Path) -> str:
    return hashlib.sha256(canonical_bytes(path)).hexdigest()[:16]


def lf(path: Path) -> str:
    return path.read_bytes().decode("utf-8").replace("\r\n", "\n")


def registry_problems(root: Path) -> list[str]:
    """登记的文件在不在、指纹对不对，目录里有没有未登记的文件。"""
    problems = []
    for rel, want in REGISTRY.items():
        path = root / rel
        if not path.is_file():
            problems.append(f"{rel}：登记的参照文件不在")
        elif digest(path) != want:
            problems.append(f"{rel}：内容与固定身份不同（登记 {want}，现在 {digest(path)}）")
    actual = {p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file()}
    for rel in sorted(actual - set(REGISTRY) - {ENTRY}):
        problems.append(f"{rel}：正本目录里有未登记的文件")
    return problems


def link_problems(case_root: Path) -> list[str]:
    """核每份金样正文及入口 README 的本地链接。"""
    case = case_root.name
    problems = []
    for rel in ("README.md", *DOCUMENTS[case]):
        doc = case_root / rel
        for link in re.findall(r"\]\(([^)\s]+)\)", lf(doc)):
            target = urlsplit(link.strip("<>"))
            if target.scheme or not target.path:
                continue
            if not (doc.parent / unquote(target.path)).exists():
                problems.append(f"{case}/{rel}：本地链接 {link} 找不到目标")
    return problems


def ux_prototype_problems(case_root: Path) -> list[str]:
    """核读者看到的界面原型和 Case 声明投放的 DOCX 原始图字节。"""
    case = case_root.name
    inputs = REPO_ROOT / "test" / "cases" / case
    config = yaml.safe_load(lf(inputs / "case.yaml"))
    embedded = set()
    for supplement in config["supplements"]:
        path = inputs / "supplements" / supplement["file"]
        if path.suffix == ".docx":
            with ZipFile(path) as docx:
                embedded.update(
                    hashlib.sha256(docx.read(entry)).digest()
                    for entry in docx.namelist()
                    if entry.startswith("word/media/") and not entry.endswith("/")
                )
    problems = []
    selected = UX_PROTOTYPES[case]
    for name in sorted(selected):
        golden = case_root / "ux-reference" / name
        source = inputs / "visual-sources" / name
        if not golden.is_file() or not source.is_file():
            problems.append(f"{case}/ux-reference/{name}：缺金样原型或 Case 同名源")
            continue
        content = golden.read_bytes()
        if content != source.read_bytes() or hashlib.sha256(content).digest() not in embedded:
            problems.append(f"{case}/ux-reference/{name}：原型与实际投放图片不一致")

    for rel in DOCUMENTS[case]:
        story = case_root / rel
        if story.name != "story.md":
            continue
        seen = set()
        prose = re.sub(r"^```[^\n]*\n.*?^```[ \t]*$", "", lf(story), flags=re.M | re.S)
        for link in re.findall(r"!\[[^\]\n]*\]\(([^)\s]+)\)", prose):
            target = story.parent / unquote(urlsplit(link).path)
            if "ux-reference" not in target.parts:
                continue
            name = target.name
            if target.resolve() != (case_root / "ux-reference" / name).resolve():
                problems.append(f"{case}/{rel}：界面原型 {link} 没有指向本案原件")
                continue
            seen.add(name)
        for name in sorted(selected - seen):
            problems.append(f"{case}/{rel}：页面正文未嵌入已采用的界面原型 {name}")
        for name in sorted(seen - selected):
            problems.append(f"{case}/{rel}：页面正文嵌入了未采用的界面原型 {name}")
    return problems


def figure_problems(case_root: Path) -> list[str]:
    """核正式 Mermaid、同 ID SVG 原位显示及可恢复图源的接线。"""
    case = case_root.name
    problems = []
    for rel in DOCUMENTS[case]:
        if Path(rel).name != "story.md":
            continue
        stage = (case_root / rel).parent
        story = lf(case_root / rel)
        blocks = re.findall(
            r"<!-- story-figure:([\w-]+):begin -->\n\n*"
            r"(?:```mermaid\n(.*?)```|!\[\1\]\(figures/\1\.svg\))\n\n*"
            r"<!-- story-figure:\1:end -->",
            story,
            re.S,
        )
        block_ids = {figure_id for figure_id, _ in blocks}
        visible_ids = {figure_id for figure_id, body in blocks if not body}
        if "<!-- story-reading:" in story:
            problems.append(f"{case}/{rel}：正文有旧阅读槽")
        if (
            story.count("<!-- story-figure:") != 2 * len(blocks)
            or story.count("```mermaid") != len(blocks) - len(visible_ids)
            or len(re.findall(r"!\[[^\]]*\]\(figures/[^)]+\)", story)) != len(visible_ids)
            or len(block_ids) != len(blocks)
        ):
            problems.append(f"{case}/{rel}：图块形态不合法或 ID 重复")
        sources = stage / "story-src" / "figures"
        for figure_id, body in blocks:
            mmd = sources / f"{figure_id}.mmd"
            if not mmd.is_file() or not lf(mmd).strip():
                problems.append(f"{case}/{rel}：缺可恢复图源 {mmd.name}")
            elif body and body.rstrip("\n") != lf(mmd).rstrip("\n"):
                problems.append(f"{case}/{rel}：图源 {mmd.name} 与正文不同")
            if not body and not (stage / "figures" / f"{figure_id}.svg").is_file():
                problems.append(f"{case}/{rel}：正文增强图 {figure_id}.svg 找不到目标")
        for mmd in sorted(sources.glob("*.mmd")):
            if mmd.stem not in block_ids:
                problems.append(f"{case}/{rel}：图源 {mmd.name} 在正文没有对应图")
        for svg in sorted((stage / "figures").glob("*.svg")):
            svg_rel = svg.relative_to(case_root).as_posix()
            if svg.stem not in block_ids:
                problems.append(f"{case}/{svg_rel}：没有同 ID Mermaid 正式图")
                continue
            if svg.stem not in visible_ids:
                problems.append(f"{case}/{svg_rel}：正文未在同 ID 图块显示增强图")
            try:
                root = ET.parse(svg).getroot()
            except ET.ParseError as exc:
                problems.append(f"{case}/{svg_rel}：XML 无法解析（{exc}）")
                continue
            if root.tag != f"{SVG_NS}svg" or len((root.get("viewBox") or "").split()) != 4:
                problems.append(f"{case}/{svg_rel}：SVG 缺四个 viewBox 参数")
    return problems


def projection_problems(case_root: Path) -> list[str]:
    """核评审投影头声明的蓝图 SHA-256 与 Git 正本 LF 字节相同。"""
    case = case_root.name
    dirs = ("blueprint", "update/blueprint") if case == "auto-topup" else ("blueprint",)
    problems = []
    for directory in dirs:
        blueprint = case_root / directory / "component-blueprint.yaml"
        projection = blueprint.with_name("component-blueprint.review.md")
        pos = f"{case}/{projection.relative_to(case_root).as_posix()}"
        opening, delimiter, _ = lf(projection).partition("\n---\n")
        if not opening.startswith("---\n") or not delimiter:
            problems.append(f"{pos}：缺评审投影元数据")
            continue
        metadata = yaml.safe_load(opening[4:]) or {}
        recorded = (metadata.get("derived_from") or {}).get("artifact_sha256")
        expected = f"sha256:{hashlib.sha256(canonical_bytes(blueprint)).hexdigest()}"
        if recorded != expected:
            problems.append(f"{pos}：蓝图 SHA-256 不符，声明 {recorded}，正本 {expected}")
    return problems


class TheRegisteredSetIsIntact(unittest.TestCase):
    def test_registry_matches_current_files(self) -> None:
        self.assertEqual([], registry_problems(GOLDEN))

    def test_each_case_has_its_documents(self) -> None:
        for case, docs in DOCUMENTS.items():
            for rel in docs:
                with self.subTest(file=f"{case}/{rel}"):
                    self.assertIn(f"{case}/{rel}", REGISTRY)


class TheRegistryCheckNamesWhatChanged(unittest.TestCase):
    """在临时副本上改，正式正本不动；每种改动在副本原有结论之外只多报出那一个路径。"""

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "golden"
        shutil.copytree(GOLDEN, self.root)
        self.before = registry_problems(self.root)

    def assert_named(self, rel: str) -> None:
        problems = [p for p in registry_problems(self.root) if p not in self.before]
        self.assertEqual(1, len(problems), problems)
        self.assertIn(rel, problems[0])

    def test_a_missing_file(self) -> None:
        story = self.root / "auto-topup/AR/story.md"
        story.write_bytes(story.read_bytes() + b"\n")
        png = self.root / "car-key-sharing/ux-reference/share-setup.png"
        png.write_bytes(png.read_bytes() + b"\0")
        drifted = [p for p in registry_problems(self.root) if p not in self.before]
        self.assertEqual(2, len(drifted), drifted)
        self.assertTrue(any("auto-topup/AR/story.md" in p for p in drifted), drifted)
        self.assertTrue(any("car-key-sharing/ux-reference/share-setup.png" in p for p in drifted), drifted)
        (self.root / "car-key-sharing/cu-key-sharing/plan/plan.md").unlink()
        all_problems = [p for p in registry_problems(self.root) if p not in self.before]
        self.assertEqual(3, len(all_problems), all_problems)
        self.assertTrue(any("car-key-sharing/cu-key-sharing/plan/plan.md" in p for p in all_problems), all_problems)

    def test_an_unregistered_file(self) -> None:
        (self.root / "auto-topup/AR/story-副本.md").write_bytes(b"# copy\n")
        self.assert_named("auto-topup/AR/story-副本.md")

    def test_line_endings_are_not_a_change(self) -> None:
        story = self.root / "auto-topup/update/AR/story.md"
        story.write_bytes(story.read_bytes().replace(b"\n", b"\r\n"))
        self.assertEqual(self.before, registry_problems(self.root))


class LinksAndFiguresResolve(unittest.TestCase):
    def test_the_registered_set_has_no_reference_problems(self) -> None:
        for case in CASES:
            with self.subTest(case=case):
                root = GOLDEN / case
                self.assertEqual(
                    [],
                    link_problems(root) + ux_prototype_problems(root) + figure_problems(root) + projection_problems(root),
                )


class TheReferenceChecksNameWhatBroke(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "golden"
        shutil.copytree(GOLDEN, self.root)

    def test_a_missing_reference_image_is_named(self) -> None:
        case = self.root / "auto-topup"
        before = link_problems(case)
        svg = next((case / "AR/figures").glob("*.svg"))
        svg.unlink()
        problems = [problem for problem in link_problems(case) if problem not in before]
        self.assertTrue(problems)
        self.assertTrue(all(svg.name in problem for problem in problems), problems)

    def test_an_existing_prototype_hidden_from_the_reader_is_named(self) -> None:
        case = self.root / "auto-topup"
        story = case / "update/AR/story.md"
        source = lf(story)
        updated = re.sub(r"!\[([^\]]*)\](?=\([^)]*ux-reference/manage-page\.png\))", r"[\1]", source)
        self.assertNotEqual(source, updated, "测试原型必须从续更正文可见")
        story.write_text(updated, encoding="utf-8")
        self.assertEqual(
            ["auto-topup/update/AR/story.md：页面正文未嵌入已采用的界面原型 manage-page.png"],
            ux_prototype_problems(case),
        )

    def test_a_missing_source_for_a_visible_figure_is_named(self) -> None:
        case = self.root / "car-key-sharing"
        svg = next((case / "AR/figures").glob("*.svg"))
        mmd = case / "AR/story-src/figures" / f"{svg.stem}.mmd"
        mmd.unlink()
        self.assertEqual(
            [f"car-key-sharing/AR/story.md：缺可恢复图源 {mmd.name}"],
            figure_problems(case),
        )

    def test_an_existing_svg_hidden_from_the_reader_is_named(self) -> None:
        case = self.root / "car-key-sharing"
        story = case / "AR/story.md"
        svg = next((case / "AR/figures").glob("*.svg"))
        rel = svg.relative_to(case).as_posix()
        source = lf(case / "AR/story-src/figures" / f"{svg.stem}.mmd").rstrip("\n")
        embed = f"![{svg.stem}](figures/{svg.name})"
        story.write_text(lf(story).replace(embed, f"```mermaid\n{source}\n```"), encoding="utf-8")
        self.assertEqual(
            [f"car-key-sharing/{rel}：正文未在同 ID 图块显示增强图"],
            figure_problems(case),
        )

    def test_a_projection_of_an_older_blueprint_is_named(self) -> None:
        case = self.root / "auto-topup"
        blueprint = case / "update/blueprint/component-blueprint.yaml"
        blueprint.write_bytes(blueprint.read_bytes() + b"\n")
        problems = projection_problems(case)
        self.assertEqual(1, len(problems), problems)
        self.assertIn("auto-topup/update/blueprint/component-blueprint.review.md", problems[0])

    def test_an_svg_without_a_matching_source_is_named(self) -> None:
        case = self.root / "auto-topup"
        figures = case / "AR/figures"
        shutil.copy(next(figures.glob("*.svg")), figures / "extra.svg")
        self.assertEqual(
            ["auto-topup/AR/figures/extra.svg：没有同 ID Mermaid 正式图"],
            figure_problems(case),
        )


if __name__ == "__main__":
    sys.exit(0 if unittest.main(exit=False).result.wasSuccessful() else 1)
