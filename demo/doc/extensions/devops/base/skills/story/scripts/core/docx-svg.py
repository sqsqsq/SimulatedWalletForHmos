#!/usr/bin/env python3
"""Unidirectional DOCX-to-Markdown converter and SVG structural checker (stdlib only)."""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import math
import re
import sys
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif", ".svg"}

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
R, A, V = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}", "{http://schemas.openxmlformats.org/drawingml/2006/main}", "{urn:schemas-microsoft-com:vml}"
REL_NS, SVG_NS = "{http://schemas.openxmlformats.org/package/2006/relationships}", "{http://www.w3.org/2000/svg}"
UNWRAP = {f"{W}{t}" for t in ("ins", "moveTo", "smartTag", "customXml", "fldSimple", "hyperlink", "bdo", "dir", "sdtContent")}
SKIP = {f"{W}{t}" for t in ("pPr", "rPr", "sectPr", "tblPr", "tblGrid", "trPr", "tcPr", "sdtPr", "sdtEndPr", "bookmarkStart", "bookmarkEnd", "commentRangeStart", "commentRangeEnd", "permStart", "permEnd", "del", "moveFrom", "moveFromRangeStart", "moveFromRangeEnd", "moveToRangeStart", "moveToRangeEnd")}
CONTENT = {f"{W}t", f"{W}drawing", f"{W}pict", f"{W}object"}
CSS_URL = re.compile(r"""url\(\s*(?:"([^"]*)"|'([^']*)'|([^)'"]*?))\s*\)""", re.I)
CSS_IMP = re.compile(r"""@import\s+(?:"([^"]*)"|'([^']*)')""", re.I)
md_tgt = lambda p: f"<{s}>" if re.search(r"[\s()]", s := re.sub(r"[%#?<>]", lambda m: f"%{ord(m.group()):02X}", p)) else s


def _walk(node: ET.Element, want: set[str], gaps: set[str]):
    for ch in node:
        if ch.tag in want: yield ch
        elif ch.tag == f"{W}sdt":
            if (c := ch.find(f"{W}sdtContent")) is not None: yield from _walk(c, want, gaps)
        elif ch.tag in UNWRAP: yield from _walk(ch, want, gaps)
        elif ch.tag not in SKIP and any(n.tag in CONTENT for n in ch.iter()): gaps.add(ch.tag.split("}")[-1])


def _run_text(run: ET.Element, rels: dict[str, str], aref: str,
              fn_refs: list[str] | None = None, en_refs: list[str] | None = None) -> str:
    pts = []
    for n in run:
        if n.tag == f"{W}t": pts.append(n.text or "")
        elif n.tag in (f"{W}br", f"{W}cr"): pts.append("\n")
        elif n.tag == f"{W}tab": pts.append("\t")
        elif n.tag == f"{W}noBreakHyphen": pts.append("-")
        elif n.tag == f"{W}footnoteReference":
            fid = n.get(f"{W}id", "").strip()
            if fid:
                if fn_refs is not None:
                    fn_refs.append(fid)
                pts.append(f"[^fn-{fid}]")
        elif n.tag == f"{W}endnoteReference":
            eid = n.get(f"{W}id", "").strip()
            if eid:
                if en_refs is not None:
                    en_refs.append(eid)
                pts.append(f"[^en-{eid}]")
        elif n.tag in (f"{W}drawing", f"{W}pict", f"{W}object"):
            ids = [rels.get(b.get(f"{R}embed", "")) for b in n.iter(f"{A}blip")] + [rels.get(d.get(f"{R}id", "")) for d in n.iter(f"{V}imagedata")]
            pts.extend(f"![{nm}]({md_tgt(f'{aref}/{nm}')})" for nm in ids if nm)
    txt, rpr = "".join(pts), run.find(f"{W}rPr")
    if not txt.strip() or "\n" in txt or rpr is None: return txt
    if rpr.find(f"{W}b") is not None: txt = f"**{txt}**"
    return f"*{txt}*" if rpr.find(f"{W}i") is not None else txt


def _blocks(node: ET.Element, styles: dict[str, str], rels: dict[str, str], aref: str, gaps: set[str],
            fn_refs: list[str] | None = None, en_refs: list[str] | None = None) -> list[str]:
    out = []
    for it in _walk(node, {f"{W}p", f"{W}tbl"}, gaps):
        if it.tag == f"{W}p":
            txt = "".join(_run_text(r, rels, aref, fn_refs, en_refs) for r in _walk(it, {f"{W}r"}, gaps)).strip()
            if not txt: continue
            ppr = it.find(f"{W}pPr")
            st = ppr.find(f"{W}pStyle") if ppr is not None else None
            val = st.get(f"{W}val", "") if st is not None else ""
            hm = next((m for c in (val, styles.get(val, "")) if (m := re.match(r"^(?:Heading|heading|标题)\s*([1-6])$", c.strip()))), None)
            ol = ppr.find(f"{W}outlineLvl") if ppr is not None else None
            lvl = int(hm.group(1)) if hm else (min(int(ol.get(f"{W}val", "0")) + 1, 6) if ol is not None and ol.get(f"{W}val", "").isdigit() else 0)
            if lvl: out.append(f"{'#' * lvl} " + " ".join(t for t in txt.split("\n") if t.strip()))
            elif ppr is not None and ppr.find(f"{W}numPr") is not None:
                il = ppr.find(f"{W}numPr/{W}ilvl")
                out.append(f"{'  ' * (int(il.get(f'{W}val', '0')) if il is not None else 0)}- {txt}")
            else: out.append(txt)
        else:
            rows = [["<br>".join(c for c in (re.sub(r"^\s*(?:#{1,6}\s+|-\s+)", "", ln).replace("|", "\\|").strip()
                                             for b in _blocks(tc, styles, rels, aref, gaps, fn_refs, en_refs) for ln in b.split("\n")) if c)
                     for tc in _walk(tr, {f"{W}tc"}, gaps)] for tr in _walk(it, {f"{W}tr"}, gaps)]
            if rows := [r for r in rows if r]:
                w = max(len(r) for r in rows)
                rows = [r + [""] * (w - len(r)) for r in rows]
                out.append("\n".join(["| " + " | ".join(rows[0]) + " |", "|" + "---|" * w] + ["| " + " | ".join(r) + " |" for r in rows[1:]]))
    return out


def _extract_notes_map(zf: zipfile.ZipFile, member: str, tag: str) -> dict[str, str] | None:
    if member not in zf.namelist():
        return None
    try:
        root = ET.fromstring(zf.read(member))
    except (KeyError, ET.ParseError):
        return None
    mapping: dict[str, str] = {}
    for item in root.findall(f"{W}{tag}"):
        if item.get(f"{W}type", "") in ("separator", "continuationSeparator"):
            continue
        nid = item.get(f"{W}id", "").strip()
        if not nid:
            continue
        parts = []
        for p in item.findall(f"{W}p"):
            line = "".join((t.text or "") for t in p.iter(f"{W}t")).strip()
            if line:
                parts.append(line)
        body = " ".join(parts).strip()
        if body:
            mapping[nid] = body
    return mapping


def _extract_comments(zf: zipfile.ZipFile) -> list[str]:
    if "word/comments.xml" not in zf.namelist():
        return []
    try:
        root = ET.fromstring(zf.read("word/comments.xml"))
    except (KeyError, ET.ParseError):
        return []
    notes = []
    for cm in root.findall(f"{W}comment"):
        cid = cm.get(f"{W}id", "").strip()
        author = cm.get(f"{W}author", "").strip()
        date = cm.get(f"{W}date", "").strip()
        parts = []
        for p in cm.findall(f"{W}p"):
            line = "".join((t.text or "") for t in p.iter(f"{W}t")).strip()
            if line:
                parts.append(line)
        body = " ".join(parts).strip()
        if body:
            meta = " ".join(x for x in (f"#{cid}" if cid else "", author, date) if x)
            notes.append(f"- [{meta}] {body}" if meta else f"- {body}")
    return notes


def docx_to_markdown(path: Path, aref: str) -> tuple[str, dict[str, bytes]]:
    try:
        with zipfile.ZipFile(path) as zf:
            body = ET.fromstring(zf.read("word/document.xml")).find(f"{W}body")
            rels = {rel.get("Id", ""): rel.get("Target", "").split("/")[-1]
                    for rel in (ET.fromstring(zf.read("word/_rels/document.xml.rels")).findall(f"{REL_NS}Relationship")
                                if "word/_rels/document.xml.rels" in zf.namelist() else []) if "media/" in rel.get("Target", "")}
            blobs = {n.split("/")[-1]: zf.read(n) for n in zf.namelist() if n.startswith("word/media/")}
            styles = {st.get(f"{W}styleId", ""): st.find(f"{W}name").get(f"{W}val", "")
                      for st in (ET.fromstring(zf.read("word/styles.xml")).findall(f"{W}style") if "word/styles.xml" in zf.namelist() else [])
                      if st.find(f"{W}name") is not None}
            comments = _extract_comments(zf)
            footnotes_map = _extract_notes_map(zf, "word/footnotes.xml", "footnote")
            endnotes_map = _extract_notes_map(zf, "word/endnotes.xml", "endnote")
    except (zipfile.BadZipFile, KeyError, ET.ParseError, OSError) as exc:
        raise ValueError(f"「{path.name}」无法解析（{type(exc).__name__}）") from exc
    if body is None: raise ValueError(f"「{path.name}」正文缺失")
    gaps: set[str] = set()
    fn_refs: list[str] = []
    en_refs: list[str] = []
    blocks = _blocks(body, styles, rels, aref, gaps, fn_refs, en_refs)
    fn_lines: list[str] = []
    for fid in dict.fromkeys(fn_refs):
        if footnotes_map is None or fid not in footnotes_map:
            gaps.add(f"footnote:{fid}")
        else:
            fn_lines.append(f"- [^fn-{fid}] {footnotes_map[fid]}")
    en_lines: list[str] = []
    for eid in dict.fromkeys(en_refs):
        if endnotes_map is None or eid not in endnotes_map:
            gaps.add(f"endnote:{eid}")
        else:
            en_lines.append(f"- [^en-{eid}] {endnotes_map[eid]}")
    if gaps: raise ValueError(f"「{path.name}」含无法转换结构或缺失引用：{'、'.join(sorted(gaps))}")
    if fn_lines:
        blocks.append("## 脚注\n\n" + "\n".join(fn_lines))
    if en_lines:
        blocks.append("## 尾注\n\n" + "\n".join(en_lines))
    if comments:
        blocks.append("## 批注\n\n" + "\n".join(comments))
    return "\n\n".join(blocks), {n: blobs[n] for n in sorted({v for v in rels.values() if v in blobs})}


def preview_file(p: Path) -> dict:
    if not p.is_file():
        raise ValueError(f"「{p}」不存在")
    ext = p.suffix.lower()
    if ext == ".docx":
        txt, blobs = docx_to_markdown(p, ".")
        return {"ok": True, "file": p.name, "kind": "docx", "text": txt, "images": sorted(blobs)}
    raw = p.read_bytes()
    if ext in IMAGE_EXTS:
        return {"ok": True, "file": p.name, "kind": "image", "bytes": len(raw),
                "sha256": hashlib.sha256(raw).hexdigest(), "images": [p.name]}
    if b"\x00" in raw:
        raise ValueError(f"「{p.name}」包含 NUL 二进制字节，不是可读 UTF-8 文本")
    try:
        txt = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ValueError(f"「{p.name}」包含无效 UTF-8 字节，无法作为文本预览（{exc.reason}）") from exc
    return {"ok": True, "file": p.name, "kind": "text", "text": txt, "images": []}


def _svg_refs(root: ET.Element) -> list[str]:
    first = lambda m: next((g for g in m.groups() if g is not None), "").strip()
    refs = []
    for el in root.iter():
        for k in ("href", "{http://www.w3.org/1999/xlink}href"):
            if k in el.attrib: refs.append(el.attrib[k].strip())
        for k, v in el.attrib.items():
            if k not in ("href", "{http://www.w3.org/1999/xlink}href"):
                refs.extend(first(m) for m in CSS_URL.finditer(v))
        if el.tag in (f"{SVG_NS}style", "style"):
            css = "".join(el.itertext())
            refs.extend(first(m) for pat in (CSS_URL, CSS_IMP) for m in pat.finditer(css))
    return refs


def _ar_root_for_svg(svg: Path) -> Path:
    cur = svg.parent.resolve()
    for _ in range(4):
        if cur.name == "AR":
            return cur
        if cur.parent == cur:
            break
        cur = cur.parent
    return svg.parent.parent.resolve()


def check_svg(svg: Path, fid: str | None = None) -> tuple[list[str], list[str], Path]:
    out = [f"文件名 {svg.name} 与正式图 ID {fid} 不一致：增强阅读 SVG 按 <ID>.svg 认"] if fid and svg.stem != fid else []
    base = _ar_root_for_svg(svg)
    try: root = ET.parse(svg).getroot()
    except (ET.ParseError, OSError) as exc: return [], out + [f"不是合法 XML（{exc}）"], base
    if root.tag != f"{SVG_NS}svg":
        hint = "缺 SVG 命名空间（xmlns=\"http://www.w3.org/2000/svg\"），按图片打开时不渲染" if root.tag == "svg" else "不是 svg"
        return [], out + [f"根元素是 {root.tag}，{hint}"], base
    for elem in root.iter():
        local_tag = elem.tag.split("}", 1)[-1].lower()
        if local_tag in ("script", "foreignobject", "iframe", "object", "embed"):
            out.append(f"SVG 含禁止的 <{local_tag}> 元素")
            break
        for attr in elem.attrib:
            attr_name = attr.split("}", 1)[-1].lower()
            if attr_name.startswith("on"):
                out.append(f"SVG 含禁止的事件属性「{attr_name}」")
                break
    try: nums = [float(x) for x in (root.get("viewBox") or "").replace(",", " ").split()]
    except ValueError: nums = []
    if len(nums) != 4 or not all(math.isfinite(n) for n in nums) or nums[2] <= 0 or nums[3] <= 0:
        out.append(f"viewBox「{root.get('viewBox') or '（缺）'}」要是四个有限数、宽高为正：缩放与裁切按它算")
    deps, seen = [], set()
    q = [(svg.parent, r) for r in _svg_refs(root)]
    first = lambda m: next((g for g in m.groups() if g is not None), "").strip()
    while q:
        at, ref = q.pop(0)
        if not ref or ref.startswith(("#", "data:")): continue
        if re.match(r"^[a-z][a-z0-9+.-]*:", ref, re.I) or ref.startswith(("/", "\\")):
            out.append(f"引用「{ref}」不是本地相对路径：增强阅读 SVG 只用内嵌或 AR/ 下的本地资源"); continue
        tgt = (at / ref.split("#", 1)[0]).resolve()
        if not tgt.is_relative_to(base) or not tgt.is_file():
            out.append(f"引用「{ref}」{'逃出了 AR/ 目录' if not tgt.is_relative_to(base) else '读不到'}"); continue
        if (rel := tgt.relative_to(base).as_posix()) in seen: continue
        seen.add(rel); deps.append(rel)
        if tgt.suffix.lower() == ".css":
            css = tgt.read_text(encoding="utf-8", errors="replace")
            q.extend((tgt.parent, first(m)) for pat in (CSS_URL, CSS_IMP) for m in pat.finditer(css))
        elif tgt.suffix.lower() == ".svg":
            try: q.extend((tgt.parent, r) for r in _svg_refs(ET.parse(tgt).getroot()))
            except ET.ParseError as exc: out.append(f"嵌套的「{ref}」不是合法 XML（{exc}），它的依赖确定不了")
    return deps, out, base


def main() -> int:
    ap = argparse.ArgumentParser(description="DOCX→Markdown 与 SVG 安检")
    for flg in ("--preview", "--convert", "--out-md", "--asset-dir", "--check-svg", "--id"): ap.add_argument(flg, default=None)
    ap.add_argument("--asset-ref", default=".")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    for s in (sys.stdout, sys.stderr):
        try: s.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError): pass
    try:
        if args.preview:
            print(json.dumps(preview_file(Path(args.preview)), ensure_ascii=False))
            return 0
        if args.convert:
            txt, blobs = docx_to_markdown(Path(args.convert), args.asset_ref)
            if args.asset_dir:
                Path(args.asset_dir).mkdir(parents=True, exist_ok=True)
                for nm, data in blobs.items(): (Path(args.asset_dir) / nm).write_bytes(data)
            if args.out_md:
                Path(args.out_md).parent.mkdir(parents=True, exist_ok=True); Path(args.out_md).write_text(txt, encoding="utf-8", newline="\n")
                print(json.dumps({"ok": True, "out_md": args.out_md, "images": sorted(blobs)}, ensure_ascii=False))
            else:
                print(json.dumps({"ok": True, "text": txt, "media_base64": {k: base64.b64encode(v).decode("ascii") for k, v in blobs.items()}}, ensure_ascii=False))
            return 0
        if args.check_svg:
            svg = Path(args.check_svg)
            if not svg.is_file():
                print(json.dumps({"ok": False, "error": f"读不到 {svg}"}) if args.json else f"读不到 {svg}")
                return 2
            deps, probs, base_dir = check_svg(svg, args.id)
            if args.json:
                print(json.dumps({"ok": not probs, "problems": probs, "deps": deps, "base": str(base_dir)}, ensure_ascii=False))
            else:
                print("\n".join(probs) if probs else "结构检查通过（文字可读、与图源一致与增强效果仍要实际显示与独立审查）")
            return 1 if probs else 0
    except ValueError as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False))
        return 1
    ap.print_help(); return 2


if __name__ == "__main__": sys.exit(main())
