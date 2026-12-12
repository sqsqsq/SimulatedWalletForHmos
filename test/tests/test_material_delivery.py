"""材料按真实体验投放：起跑时收件箱是空的，补料等人开口要才到。

此前四个 Case 把全部材料（含收件箱里的 docx、含图片）在起跑前整棵铺进需求目录。
于是「模型会不会发现材料不够、会不会开口要」这件事从来没被测到——材料一直都够。

现在分三处：`system/` 是需求系统上挂着的单据（`story.js` 去拉），`workspace/` 是起跑
那一刻需求目录里就有的东西，`supplements/` 是人手上备着、**要来的**那几份。
这里判 KM-5：起跑时收件箱只有说明书；脚本条目声明的补料随那句回话一起到达；
`reply --deliver` 在宿主实时回话时同样能投。
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path, PurePosixPath
from unittest import mock
from urllib.parse import unquote
from ext_workspace import DEV_EXT
from flow_steps import ensure_framework

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = REPO_ROOT / "test" / "scripts"
sys.path.insert(0, str(REPO_ROOT))
STORY_CLI = DEV_EXT / "base" / "skills" / "story" / "scripts" / "core" / "story-cli.mjs"
STORY_CHECK_MJS = DEV_EXT / "base" / "skills" / "story" / "scripts" / "core" / "story-check.mjs"
sys.path.insert(0, str(SCRIPTS))
import run_multi_case  # noqa: E402


def _load(name: str, filename: str):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / filename)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


rc = _load("story_run_case_delivery", "run_case.py")

FEATURE = "AR70011"


if __name__ == "__main__":
    unittest.main()


class SupplementForImagesOnlyLeavesTheTextAlone(unittest.TestCase):
    """补料是为了补图时，正文不采用。

    「原稿放进去了，图在里面」——人要的是图。原稿归 IMAGES 时导入只取图，它的正文不作阅读稿，
    已有的定稿仍是这类来源唯一的正文。
    """

    TEXT = "# 定稿\n\n这是系统上的正文，补图不该动它。\n"

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.feature_root = self.root / "doc" / "features" / "IM90002"
        self.inbox = self.feature_root / "inbox"
        self.inbox.mkdir(parents=True)
        (self.inbox / "prd.md").write_text(self.TEXT, encoding="utf-8")
        (self.inbox / ".classify.json").write_text('{"prd.md": "RR"}', encoding="utf-8")
        self.assertEqual(0, self.run_import().returncode)

    def write_docx(self, name: str = "原稿.docx") -> Path:
        """最小 docx：一段正文 + 一张内嵌图。"""
        path = self.inbox / name
        document = (
            '<?xml version="1.0"?>'
            '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
            ' xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
            '<w:body><w:p><w:r><w:t>草稿正文，比定稿旧</w:t></w:r></w:p>'
            '<w:p><w:r><w:drawing><a:blip xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"'
            ' r:embed="rId1"/></w:drawing></w:r></w:p></w:body></w:document>'
        )
        rels = (
            '<?xml version="1.0"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/'
            'relationships/image" Target="media/image1.png"/></Relationships>'
        )
        with zipfile.ZipFile(path, "w") as zf:
            zf.writestr("word/document.xml", document)
            zf.writestr("word/_rels/document.xml.rels", rels)
            zf.writestr("word/media/image1.png", b"\x89PNG\r\n\x1a\nfigure")
        return path

    def classify(self, cls: str) -> None:
        cfile = self.inbox / ".classify.json"
        existing = json.loads(cfile.read_text(encoding="utf-8")) if cfile.is_file() else {}
        cfile.write_text(json.dumps({**existing, "原稿.docx": cls}, ensure_ascii=False), encoding="utf-8")

    def run_import(self) -> subprocess.CompletedProcess:
        return subprocess.run(
            ["node", str(STORY_CLI), "import", "--feature", "IM90002", "--project-root", str(self.root), "--json"],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=90)

    def manifest(self) -> dict:
        return json.loads((self.feature_root / "AR" / "story-src" / "materials.json").read_text(encoding="utf-8"))

    def readable_docs(self) -> list[str]:
        return sorted(it["reading"]["path"] for it in self.manifest()["items"] if it.get("reading") and it["reading"].get("path"))

    def test_the_text_is_not_adopted_the_figure_lands_and_version_moves(self) -> None:
        """只抽图（IMAGES）不采用正文，只抽图落地并推动材料版本号前进。"""
        self.write_docx()
        self.classify("IMAGES")
        before = self.manifest()["digest"]
        proc = self.run_import()
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        self.assertNotEqual(before, self.manifest()["digest"], "只抽图没有形成新材料版本")
        self.assertFalse([d for d in self.readable_docs() if "原稿" in d and d.endswith(".md")], "补图那一档把原稿正文也当成了阅读稿")
        self.assertFalse(list((self.feature_root / ".backups" / "local").glob("*/原稿-v1.md")))
        self.assertNotIn("草稿正文", (self.feature_root / "RR" / "prd.md").read_text(encoding="utf-8"), "补图那一档的正文并进了当前阅读稿")
        self.assertTrue(list(self.feature_root.glob("assets/原稿.*/*.png")),
                        "图没抽出来——这一档抽图是它唯一要做的事")

    def test_a_text_class_takes_the_text(self) -> None:
        """反样本：归 RR 就是要采用正文——这一档不是把正文转换废掉。"""
        self.write_docx()
        self.classify("RR")
        self.assertEqual(0, self.run_import().returncode)
        self.assertIn(".backups/local/RR/原稿-v1.md", self.readable_docs())
        self.assertIn("草稿正文", (self.feature_root / ".backups/local/RR/原稿-v1.md").read_text(encoding="utf-8"))
        self.assertIn("草稿正文", (self.feature_root / "RR" / "prd.md").read_text(encoding="utf-8"))

    def test_a_docx_without_figures_is_refused_in_that_class(self) -> None:
        """没有图却归了只抽图——那是归类错了，不能静默丢掉正文。"""
        path = self.inbox / "原稿.docx"
        with zipfile.ZipFile(path, "w") as zf:
            zf.writestr("word/document.xml",
                        '<?xml version="1.0"?><w:document xmlns:w="http://schemas.'
                        'openxmlformats.org/wordprocessingml/2006/main"><w:body>'
                        '<w:p><w:r><w:t>只有字</w:t></w:r></w:p></w:body></w:document>')
        self.classify("IMAGES")
        proc = self.run_import()
        self.assertNotEqual(0, proc.returncode)
        self.assertIn("没有图", proc.stdout + proc.stderr)


class MarkdownKeepsItsPictures(unittest.TestCase):
    """Markdown 原件按它在收件箱里的位置引用图与别的文档：原件字节不动，阅读稿的链接改指导入后对方给人读的那一份。

    目标按 `markdownLinks` 的完整读法：尖括号包起来的可含空格与括号，不包的括号成对。A 链到 B、B 链到图，
    沿着 A 的阅读稿读下去，B 的阅读稿与它的图都在；设计采用 A 时，B 的版本与图一起进入采用集合。
    """

    TEXT = ("# 说明\n\n![流程](<images/流程 (修订).png>)\n\n![旧版](images/flow(v2).png)\n\n"
            "[外部](https://example.com/a.png) [本节](#说明)\n\n见 [附录](附录.md#口径)\n")
    APPENDIX = "# 附录\n\n## 口径\n\n![口径图](images/口径.png)\n"
    PICTURES = ("流程 (修订).png", "flow(v2).png", "口径.png")

    ADOPTED = """
    const [access, root, feature, ref] = process.argv.slice(1);
    const BLUEPRINT = JSON.stringify({ blueprint_id: feature, discovery: { inputs: { current_scope_items: [] },
      facts: [{ fact_id: 'fact-intro', provenance: { source_kind: 'requirement_material', source_ref: ref, evidence_strength: 'observed' } }] } });
    const fs = await import('node:fs');
    const path = await import('node:path');
    const file = path.join(root, 'doc', 'features', feature, 'blueprint', 'component-blueprint.yaml');
    if (fs.existsSync(file)) throw new Error(`${file} 已有蓝图，探针不覆盖`);
    fs.mkdirSync(path.dirname(file), { recursive: true });
    fs.writeFileSync(file, BLUEPRINT);
    const { readBlueprint } = await import(access);
    const read = readBlueprint(root, feature, 'draft', feature);
    fs.rmSync(file);
    if (!fs.readdirSync(path.dirname(file)).length) fs.rmdirSync(path.dirname(file));
    if (read.status !== 'ok') throw new Error(`蓝图读不过：${JSON.stringify(read.issues)}`);
    const out = read.source_index;
    process.stdout.write(JSON.stringify({ problems: out.problems, files: out.requirements[0].files.map(f => f.path) }));
    """

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.feature_root = self.root / "doc" / "features" / "MD90001"
        self.inbox = self.feature_root / "inbox"
        (self.inbox / "docs" / "images").mkdir(parents=True)

    def put(self, files: dict[str, bytes | str], classify: dict[str, str]) -> None:
        for rel, body in files.items():
            (self.inbox / rel).parent.mkdir(parents=True, exist_ok=True)
            data = body.encode("utf-8") if isinstance(body, str) else body
            (self.inbox / rel).write_bytes(data)
        cfile = self.inbox / ".classify.json"
        existing = json.loads(cfile.read_text(encoding="utf-8")) if cfile.is_file() else {}
        cfile.write_text(json.dumps({**existing, **classify}, ensure_ascii=False), encoding="utf-8")

    def run_import(self) -> subprocess.CompletedProcess:
        return subprocess.run(
            ["node", str(STORY_CLI), "import", "--feature", "MD90001", "--project-root", str(self.root), "--json"],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=90)

    def manifest(self) -> dict:
        return json.loads((self.feature_root / "AR" / "story-src" / "materials.json").read_text(encoding="utf-8"))

    def follow(self, reading: Path) -> dict[str, Path]:
        """阅读稿里每个本地链接按链接写法解析到的文件（用产品的同一读法 story-check.mjs:markdownLinks）。"""
        js = (
            "const fs = await import('node:fs');"
            "const { markdownLinks } = await import(process.argv[1]);"
            "const lines = fs.readFileSync(process.argv[2], 'utf8').split(/\\r?\\n/);"
            "process.stdout.write(JSON.stringify(lines.flatMap(l => markdownLinks(l).links.map(x => x.target))));"
        )
        proc = subprocess.run(
            ["node", "--input-type=module", "-e", js, STORY_CHECK_MJS.as_uri(), str(reading)],
            capture_output=True, text=True, encoding="utf-8", check=True, timeout=60,
        )
        out = {}
        for target in json.loads(proc.stdout):
            if re.match(r"^[a-z]+:", target) or target.startswith("#"):
                continue
            out[target] = (reading.parent / unquote(re.split(r"[?#]", target)[0])).resolve()
        return out

    @staticmethod
    def shown(name: str) -> str:
        """导入后按内容起名的图（`<主名>.<16 位摘要><后缀>`）还原成原件名。"""
        return re.sub(r"\.[0-9a-f]{16}(\.[^.]+)$", r"\1", name)

    def reading_of(self, source_id: str) -> Path:
        it = next(s for s in self.manifest()["items"] if s["id"] == source_id)
        return self.feature_root / it["reading"]["path"]

    def read_through(self, reading: Path) -> dict[str, bytes]:
        """沿阅读稿的本地链接把目标内容真读出来：解析不到文件就读不到，不拿文件存在当读到。"""
        out = {}
        for target, file in self.follow(reading).items():
            try:
                out[target] = file.read_bytes()
            except OSError as exc:
                self.fail(f"{reading.name} 的链接 {target} 读不出内容：{exc}")
        return out

    def version_count(self) -> int:
        return sum(len(s.get("history") or []) + 1 for s in self.manifest()["items"])

    def backup_count(self) -> int:
        return len([p for p in (self.feature_root / ".backups").rglob("*") if p.is_file()])

    def test_a_new_picture_reaches_the_top_of_the_reading_chain(self) -> None:
        """同一包再交一次，只有附录的图换了：这一次的说明沿阅读链读到的是这一次的附录与新图；
        上一次的版本原样留着，仍读到旧图；没换的两张图复用。

        起点是真实 `story-cli import`。人读这一侧沿阅读稿与聚合稿的本地链接把内容读出来核——链接打得开、读到的就是这一次的字节，
        不拿文件存在当读到；设计采用读的是同一批文件的当前版本；远侧批次包里两份正文互引，导入后沿阅读稿也读得通。
        """
        def pic(name: str) -> bytes:
            return b"\x89PNG\r\n\x1a\n" + name.encode("utf-8")

        files = {"docs/说明.md": self.TEXT, "docs/附录.md": self.APPENDIX,
                 **{f"docs/images/{n}": pic(n) for n in self.PICTURES}}
        classify = {rel: ("UX" if "/images/" in rel else "RR") for rel in files}
        self.put(files, classify)
        proc = self.run_import()
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        old_intro = self.reading_of("local:docs/说明.md")
        self.assertEqual(self.TEXT.encode("utf-8"), (self.inbox / "docs" / "说明.md").read_bytes(), "原件字节被改了")
        links = self.follow(old_intro)
        self.assertEqual(3, len(links), f"本地链接没认全：{list(links)}")
        first_read = self.read_through(old_intro)
        self.assertEqual({self.shown(PurePosixPath(t).name): data for t, data in first_read.items() if t.endswith(".png")},
                         {n: pic(n) for n in self.PICTURES if n != "口径.png"}, "说明阅读稿里的图读到的不是原件字节")
        text = old_intro.read_text(encoding="utf-8")
        self.assertIn("https://example.com/a.png", text, "外部链接被改写")
        self.assertIn("](#说明)", text, "文内锚点被改写")
        init_appendix = next(f for t, f in links.items() if "附录" in unquote(t))
        self.assertEqual(self.reading_of("local:docs/附录.md").resolve(), init_appendix, "说明链到的不是附录给人读的那一份")
        [(target, init_picture)] = self.follow(init_appendix).items()
        self.assertEqual(pic("口径.png"), init_picture.read_bytes(), f"附录阅读稿的图 {target} 读到的不是原件字节")
        self.assertIn("## 口径", init_appendix.read_text(encoding="utf-8"), "沿说明读到的不是附录正文")

        # 换图前原样重投：同一份原稿与图片复用原始版本，不开新版本
        versions_before, backups_before = self.version_count(), self.backup_count()
        self.put(files, classify)
        again = self.run_import()
        self.assertEqual(0, again.returncode, again.stdout + again.stderr)
        self.assertEqual([], json.loads(again.stdout)["imported"], "原样重交的整包开了新版本")
        self.assertEqual((versions_before, backups_before, old_intro),
                         (self.version_count(), self.backup_count(), self.reading_of("local:docs/说明.md")))

        # 只有附录的图真换了：这一次的版本沿阅读链读到新图，上一次的版本原样留着
        new_picture = b"\x89PNG\r\n\x1a\n" + "口径 第二版".encode("utf-8")
        changed = {**files, "docs/images/口径.png": new_picture}
        self.put(changed, classify)
        proc = self.run_import()
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        out = json.loads(proc.stdout)
        self.assertEqual(3, len(out["imported"]), f"该出新版本的没出全：{out['imported']}")
        self.assertEqual({"docs/images/流程 (修订).png", "docs/images/flow(v2).png"}, {r["file"] for r in out["reused"]})

        intro = self.reading_of("local:docs/说明.md")
        self.assertNotEqual(old_intro, intro, "说明还停在上一次的版本")
        appendix = next(f for target, f in self.follow(intro).items() if "附录" in unquote(target))
        self.assertEqual(self.reading_of("local:docs/附录.md").resolve(), appendix, "说明链到的不是这一次的附录")
        [(_, picture)] = self.follow(appendix).items()
        self.assertEqual(new_picture, picture.read_bytes(), "沿阅读链读到的不是这一次的图")

        old_appendix = next(f for target, f in self.follow(old_intro).items() if "附录" in unquote(target))
        [(_, old_picture)] = self.follow(old_appendix).items()
        self.assertEqual(pic("口径.png"), old_picture.read_bytes(), "上一次的版本被改写了")

        # 人读聚合稿（当前 RR 阅读稿）里的正文引用也指到这一次的附录与新图
        draft = self.feature_root / "RR" / "prd.md"
        draft_read = self.read_through(draft)
        self.assertEqual({self.shown(PurePosixPath(t).name): data for t, data in draft_read.items() if t.endswith(".png")},
                         {**{n: pic(n) for n in self.PICTURES if n != "口径.png"}, "口径.png": new_picture},
                         "聚合稿正文引用的不是这一次的图")
        self.assertEqual([appendix.read_bytes()], [data for t, data in draft_read.items() if not t.endswith(".png")],
                         "聚合稿正文引用的不是这一次的附录")
        self.assertEqual((self.TEXT.encode("utf-8"), new_picture),
                         ((self.inbox / "docs" / "说明.md").read_bytes(), (self.inbox / "docs" / "images" / "口径.png").read_bytes()),
                         "收件箱里的原件被改了")

        # 多级图链更新后重复投递并加文内自链接，文件与版本数量不增长
        versions_before, backups_before = self.version_count(), self.backup_count()
        self.put(changed, classify)
        repeat_proc = self.run_import()
        self.assertEqual(0, repeat_proc.returncode, repeat_proc.stdout + repeat_proc.stderr)
        self.assertEqual([], json.loads(repeat_proc.stdout)["imported"], "原样重交的整包开了新版本")
        self.assertEqual((versions_before, backups_before), (self.version_count(), self.backup_count()))

        files_self = {**changed, "docs/说明.md": self.TEXT + "\n回到[本节](说明.md#说明)\n"}
        self.put(files_self, classify)
        self.assertEqual(0, self.run_import().returncode)
        versions_after_self, backups_after_self = self.version_count(), self.backup_count()
        self.put(files_self, classify)
        self_repeat = self.run_import()
        self.assertEqual(0, self_repeat.returncode, self_repeat.stdout + self_repeat.stderr)
        self.assertEqual([], json.loads(self_repeat.stdout)["imported"], "原样重交的自链文档多出了一版")
        self.assertEqual((versions_after_self, backups_after_self), (self.version_count(), self.backup_count()))

        # 设计采用：说明的当前版本连同它链到的附录版本与图一起进采用集合，每一份都读得开
        ensure_framework(self.root)
        access = (DEV_EXT / "base" / "hooks" / "shared" / "framework-access.mjs").resolve().as_uri()
        ref = f"doc/features/MD90001/{self.reading_of('local:docs/说明.md').relative_to(self.feature_root).as_posix()}"
        proc = subprocess.run(["node", "--input-type=module", "-e", self.ADOPTED, access, str(self.root), "MD90001", ref],
                              capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
        self.assertEqual(0, proc.returncode, proc.stderr)
        got = json.loads(proc.stdout)
        self.assertEqual([], got["problems"])
        adopted = [self.root / p for p in got["files"]]
        self.assertEqual([], [str(p) for p in adopted if not p.is_file()], "采用集合里有读不到的文件")
        names = {self.shown(p.name) for p in adopted}
        self.assertTrue(set(self.PICTURES) <= names, f"采用集合缺图：{sorted(names)}")
        self.assertIn(self.reading_of("local:docs/说明.md").name, names, "采用的说明不是当前版本")
        self.assertIn(self.reading_of("local:docs/附录.md").name, names)
        self.assertIn("附录.md", names)
        adopted_pictures = set()
        for p in adopted:
            if p.suffix == ".md" and "/.backups/local/RR/" in p.as_posix():
                adopted_pictures |= {data for t, data in self.read_through(p).items() if t.endswith(".png")}
        self.assertEqual({pic(n) for n in self.PICTURES if n != "口径.png"} | {new_picture}, adopted_pictures,
                         "沿采用版本读到的图不是这一次的图")

        # 远侧批次包：需求系统取回的一包里两份正文互相引用，导入后沿阅读稿读到的就是同包那一份的当前阅读稿
        batch = "fetch-20261211-000000"
        remote = {
            f"{batch}/SR-design.md": "# 系统设计\n\n## 范围\n\n按 [产品需求](RR-prd.md#口径) 实现，回到 [本节](SR-design.md#范围)。\n",
            f"{batch}/RR-prd.md": "# 产品需求\n\n## 口径\n\n按这个口径做。\n",
        }
        tickets = {f"{batch}/SR-design.md": ("SR90001", "SR", "系统设计正文"), f"{batch}/RR-prd.md": ("RR90001", "RR", "产品需求正文")}
        items = []
        for rel, body in remote.items():
            ticket, role, label = tickets[rel]
            sha = hashlib.sha256(body.encode("utf-8")).hexdigest()
            items.append({"name": rel.split("/")[-1], "label": label, "ticket": ticket, "role": role, "title": label, "status": "fetched",
                          "saved": f"inbox/{rel}", "digest": f"sha256:{sha[:16]}", "sha256": sha, "origin": f"{ticket}/{rel.split('/')[-1]}",
                          "bytes": len(body.encode("utf-8"))})
        receipt = {"mode": "fetch", "reqNo": "MD90001", "parentNo": "SR90001", "rrNo": "RR90001", "fetchedAt": "2026-12-11T00:00:00Z",
                   "delivery_requirements": {"design_reference": False}, "items": items}
        self.put({**remote, f"{batch}/.receipt.json": json.dumps(receipt, ensure_ascii=False, indent=2)}, classify)
        proc = self.run_import()
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        sr, rr = self.reading_of("system:SR:SR90001"), self.reading_of("system:RR:RR90001")
        remote_read = self.read_through(sr)
        self.assertEqual(2, len(remote_read), f"远侧包里同文引用没认全：{list(remote_read)}")
        self.assertEqual({sr.read_bytes(), rr.read_bytes()}, set(remote_read.values()), "远侧包里同文引用读到的不是同包正文的当前阅读稿")
        self.assertEqual([False, False], ["inbox" in t for t in remote_read], "阅读稿链到了收件箱的当前位置")
        self.assertIn("按这个口径做。", rr.read_text(encoding="utf-8"))
        self.assertEqual(remote[f"{batch}/SR-design.md"].encode("utf-8"), (self.inbox / batch / "SR-design.md").read_bytes(), "远侧原件字节被改了")

        # 原件身份：登记的原件摘要就是留存原件的字节，登记的阅读稿摘要就是阅读稿的字节
        for it in self.manifest()["items"]:
            original = self.feature_root / it["source"]["path"]
            self.assertEqual(it["source"]["sha256"], hashlib.sha256(original.read_bytes()).hexdigest(),
                             f"{it['id']} 登记的原件摘要不是留存原件的字节")
            if it.get("reading"):
                self.assertEqual(it["reading"]["sha256"], hashlib.sha256((self.feature_root / it["reading"]["path"]).read_bytes()).hexdigest(),
                                 f"{it['id']} 登记的阅读稿摘要不是阅读稿的字节")

    def test_a_missing_local_picture_refuses_the_batch(self) -> None:
        self.put({"docs/新.md": "![缺](<images/缺 (1).png>)\n"}, {"docs/新.md": "RR"})
        proc = self.run_import()
        self.assertNotEqual(0, proc.returncode)
        self.assertIn("images/缺 (1).png", proc.stdout + proc.stderr)
        self.assertTrue((self.inbox / "docs" / "新.md").is_file(), "整批没导却把原件移出了收件箱")
        self.assertFalse(list((self.feature_root / ".backups").rglob("新*")), "缺图还落了版本")


