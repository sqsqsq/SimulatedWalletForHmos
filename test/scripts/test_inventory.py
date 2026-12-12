#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""测试清单视图生成器：按设计目标（评价标准 A–I）重排当前测试节点。

只读仓库 + 写 test/inventory/ 下的三份视图，不执行任何测试。

用法（仓根执行）::

    python test/scripts/test_inventory.py

输入：
- pytest 收集结果（test/tests 当前节点）
- test/inventory/node-map.yaml   每个节点的设计目标组、条款、流程阶段与五件事（真源，人工维护）
- test/inventory/backlog.yaml    待补/待增强清单（可选；裁定后维护）
- test/regression/extension-acceptance.md   条款标题与要求

产出：
- test/inventory/index.html   设计目标 → 条款 → 节点；流程轴；缺口；未映射；待补摘要
- test/inventory/tests.xlsx   节点清单 / 缺口 / 待补清单（可筛选）
- test/inventory/tests.tsv    节点清单（纯文本）

未映射的节点（node-map.yaml 里没有）只列出、不猜；映射里指向已不存在节点的条目列为失效映射。
"""
from __future__ import annotations

import csv
import html
import re
import subprocess
import sys
import zipfile
from collections import Counter, defaultdict
from pathlib import Path
from xml.sax.saxutils import escape

import yaml

REPO = Path(__file__).resolve().parents[2]
INV_DIR = REPO / "test" / "inventory"
MAP = INV_DIR / "node-map.yaml"
BACKLOG = INV_DIR / "backlog.yaml"
ACCEPT = REPO / "test" / "regression" / "extension-acceptance.md"
OUT_HTML = INV_DIR / "index.html"
OUT_XLSX = INV_DIR / "tests.xlsx"
OUT_TSV = INV_DIR / "tests.tsv"

GROUP_ORDER = ["A", "B", "C", "D", "E", "F", "G", "H", "I", "T"]
GROUP_NAME = {
    "A": "取得与澄清", "B": "人读交付", "C": "人工决定", "D": "知识链", "E": "变化与恢复",
    "F": "系统交付", "G": "协作与评价", "H": "安装适配", "I": "使用记录", "T": "测试域自身（不对应验收条款）",
}
FIVE = ["流程位置", "触发场景", "真实入口", "可观察后果", "合法变体"]
COLUMNS = ["节点", "场景", "设计目标组", "条款", "流程阶段", "能力", "看护点", "真实入口", "上游来源",
           "可观察后果", "合法变体", "状态", "耗时印象", "并行风险", "五件事缺项", "备注"]


def short(nid: str) -> str:
    """节点 ID 的统一写法：去掉 test/tests/ 前缀。收集结果与 node-map.yaml 在读取边界各转一次，之后不再混用。"""
    return nid.replace("test/tests/", "")


def collect() -> list[str]:
    proc = subprocess.run([sys.executable, "-m", "pytest", "--collect-only", "-q", "-p", "no:cacheprovider", "test/tests"],
                          cwd=REPO, capture_output=True, text=True, encoding="utf-8", errors="replace")
    nodes = [l.strip() for l in proc.stdout.splitlines() if l.strip().startswith("test/tests/")]
    m = re.search(r"^(\d+) tests? collected\b", proc.stdout, re.M)
    expected = int(m.group(1)) if m else None
    if proc.returncode != 0 or expected is None or expected != len(nodes):
        raise SystemExit(f"收集不完整（退出码 {proc.returncode}，汇总 {expected}，读到 {len(nodes)} 个节点），不更新视图：\n"
                         + proc.stdout[-1500:] + proc.stderr[-1500:])
    return nodes


def clause_catalog() -> dict[str, tuple[str, str]]:
    out: dict[str, tuple[str, str]] = {}
    lines = ACCEPT.read_text(encoding="utf-8").splitlines()
    for i, line in enumerate(lines):
        m = re.match(r"^####\s+([A-I])(\d{1,2})\s+(.*)$", line.strip())
        if not m:
            continue
        body = ""
        for nxt in lines[i + 1:]:
            s = nxt.strip()
            if not s:
                continue
            if s.startswith("#"):
                break
            body = s
            break
        out[f"{m.group(1)}{int(m.group(2))}"] = (m.group(3).strip(), body)
    return out


def missing_five(entry: dict) -> list[str]:
    miss = []
    if not entry.get("stage"):
        miss.append("流程位置")
    if not entry.get("guard"):
        miss.append("触发场景")
    if not entry.get("entry"):
        miss.append("真实入口")
    if not entry.get("consequence"):
        miss.append("可观察后果")
    if not entry.get("legal_variant") or entry.get("legal_variant") == "未记录":
        miss.append("合法变体")
    return miss


def rows_for(nodes: list[str], mapping: dict[str, dict], stage_name: dict[str, str]) -> tuple[list[list[str]], list[str], list[str]]:
    rows, unmapped, stale = [], [], []
    for nid in nodes:
        e = mapping.get(nid)
        if e is None:
            unmapped.append(nid)
            rows.append([nid, "", "未映射", "", "未映射", "", "", "", "", "", "", "未映射", "", "", "、".join(FIVE), "node-map.yaml 里没有这个节点"])
            continue
        rows.append([
            nid, e.get("scenario", ""), f"{e.get('group', '')} {GROUP_NAME.get(e.get('group', ''), '')}", "、".join(e.get("clauses") or []),
            f"{e.get('stage', '')} {stage_name.get(e.get('stage', ''), '')}", e.get("capability", ""), e.get("guard", ""),
            e.get("entry", ""), e.get("upstream", ""), e.get("consequence", ""), e.get("legal_variant", ""),
            e.get("status", ""), e.get("timing", ""), e.get("parallel_risk", ""), "、".join(missing_five(e)), e.get("note", ""),
        ])
    known = set(nodes)
    for nid in mapping:
        if nid not in known:
            stale.append(nid)
    return rows, unmapped, stale


def gaps(nodes: list[str], mapping: dict[str, dict], catalog: dict[str, tuple[str, str]],
         stage_legend: dict[str, dict]) -> list[list[str]]:
    clause_count: Counter[str] = Counter()
    stage_count: Counter[str] = Counter()
    group_count: Counter[str] = Counter()
    for nid in nodes:
        e = mapping.get(nid)
        if not e:
            continue
        for c in e.get("clauses") or []:
            clause_count[c] += 1
        stage_count[e.get("stage", "")] += 1
        group_count[e.get("group", "")] += 1
    out: list[list[str]] = []
    for cid in sorted(clause_count):
        if cid not in catalog:
            out.append(["无效条款编号", cid, f"{clause_count[cid]} 个节点声明了评价标准里没有的条款；核对 node-map.yaml"])
    for cid, (title, _) in catalog.items():
        if clause_count[cid] == 0:
            out.append(["零覆盖条款", f"{cid} {title}", "没有任何节点在 node-map.yaml 里声明服务这条标准；需裁定：离线可测 / 靠实跑取证 / 不测"])
    for sid, meta in stage_legend.items():
        if stage_count[sid] == 0:
            out.append(["无节点阶段", f"{sid} {meta.get('name', '')}", meta.get("goal", "")])
    for g in GROUP_ORDER:
        if group_count[g] <= 1:
            out.append(["薄弱设计目标", f"{g} {GROUP_NAME[g]}", f"只剩 {group_count[g]} 个节点"])
    for sid, meta in stage_legend.items():
        if stage_count[sid] == 1:
            out.append(["薄弱阶段", f"{sid} {meta.get('name', '')}", "只剩 1 个节点"])
    return out


# ---------------------------------------------------------------- xlsx（只用标准库）
def _col(i: int) -> str:
    s = ""
    while i >= 0:
        s = chr(ord("A") + i % 26) + s
        i = i // 26 - 1
    return s


def _xml_text(v: str) -> str:
    v = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", str(v))
    return escape(v)


def write_xlsx(path: Path, sheets: list[tuple[str, list[list[str]]]]) -> None:
    content_types = ["<?xml version=\"1.0\" encoding=\"UTF-8\" standalone=\"yes\"?>",
                     "<Types xmlns=\"http://schemas.openxmlformats.org/package/2006/content-types\">",
                     "<Default Extension=\"rels\" ContentType=\"application/vnd.openxmlformats-package.relationships+xml\"/>",
                     "<Default Extension=\"xml\" ContentType=\"application/xml\"/>",
                     "<Override PartName=\"/xl/workbook.xml\" ContentType=\"application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml\"/>",
                     "<Override PartName=\"/xl/styles.xml\" ContentType=\"application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml\"/>"]
    for i in range(len(sheets)):
        content_types.append(f"<Override PartName=\"/xl/worksheets/sheet{i + 1}.xml\" "
                             "ContentType=\"application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml\"/>")
    content_types.append("</Types>")
    root_rels = ("<?xml version=\"1.0\" encoding=\"UTF-8\" standalone=\"yes\"?>"
                 "<Relationships xmlns=\"http://schemas.openxmlformats.org/package/2006/relationships\">"
                 "<Relationship Id=\"rId1\" Type=\"http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument\" Target=\"xl/workbook.xml\"/>"
                 "</Relationships>")
    wb = ["<?xml version=\"1.0\" encoding=\"UTF-8\" standalone=\"yes\"?>",
          "<workbook xmlns=\"http://schemas.openxmlformats.org/spreadsheetml/2006/main\" "
          "xmlns:r=\"http://schemas.openxmlformats.org/officeDocument/2006/relationships\"><sheets>"]
    wb_rels = ["<?xml version=\"1.0\" encoding=\"UTF-8\" standalone=\"yes\"?>",
               "<Relationships xmlns=\"http://schemas.openxmlformats.org/package/2006/relationships\">"]
    for i, (name, _) in enumerate(sheets):
        wb.append(f"<sheet name=\"{_xml_text(name[:31])}\" sheetId=\"{i + 1}\" r:id=\"rId{i + 1}\"/>")
        wb_rels.append(f"<Relationship Id=\"rId{i + 1}\" Type=\"http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet\" Target=\"worksheets/sheet{i + 1}.xml\"/>")
    wb.append("</sheets></workbook>")
    wb_rels.append(f"<Relationship Id=\"rId{len(sheets) + 1}\" Type=\"http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles\" Target=\"styles.xml\"/>")
    wb_rels.append("</Relationships>")
    styles = ("<?xml version=\"1.0\" encoding=\"UTF-8\" standalone=\"yes\"?>"
              "<styleSheet xmlns=\"http://schemas.openxmlformats.org/spreadsheetml/2006/main\">"
              "<fonts count=\"2\"><font><sz val=\"11\"/><name val=\"Calibri\"/></font><font><b/><sz val=\"11\"/><name val=\"Calibri\"/></font></fonts>"
              "<fills count=\"2\"><fill><patternFill patternType=\"none\"/></fill><fill><patternFill patternType=\"gray125\"/></fill></fills>"
              "<borders count=\"1\"><border><left/><right/><top/><bottom/><diagonal/></border></borders>"
              "<cellStyleXfs count=\"1\"><xf numFmtId=\"0\" fontId=\"0\" fillId=\"0\" borderId=\"0\"/></cellStyleXfs>"
              "<cellXfs count=\"3\">"
              "<xf numFmtId=\"0\" fontId=\"0\" fillId=\"0\" borderId=\"0\" xfId=\"0\"/>"
              "<xf numFmtId=\"0\" fontId=\"1\" fillId=\"0\" borderId=\"0\" xfId=\"0\" applyFont=\"1\" applyAlignment=\"1\"><alignment vertical=\"top\"/></xf>"
              "<xf numFmtId=\"0\" fontId=\"0\" fillId=\"0\" borderId=\"0\" xfId=\"0\" applyAlignment=\"1\"><alignment vertical=\"top\" wrapText=\"1\"/></xf>"
              "</cellXfs>"
              "<cellStyles count=\"1\"><cellStyle name=\"Normal\" xfId=\"0\" builtinId=\"0\"/></cellStyles>"
              "</styleSheet>")
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", "".join(content_types))
        z.writestr("_rels/.rels", root_rels)
        z.writestr("xl/workbook.xml", "".join(wb))
        z.writestr("xl/_rels/workbook.xml.rels", "".join(wb_rels))
        z.writestr("xl/styles.xml", styles)
        for si, (_, rows) in enumerate(sheets):
            ncols = max((len(r) for r in rows), default=1)
            parts = ["<?xml version=\"1.0\" encoding=\"UTF-8\" standalone=\"yes\"?>",
                     "<worksheet xmlns=\"http://schemas.openxmlformats.org/spreadsheetml/2006/main\">",
                     "<sheetViews><sheetView workbookViewId=\"0\">"
                     "<pane ySplit=\"1\" topLeftCell=\"A2\" activePane=\"bottomLeft\" state=\"frozen\"/></sheetView></sheetViews>",
                     "<cols>"]
            for c in range(ncols):
                parts.append(f"<col min=\"{c + 1}\" max=\"{c + 1}\" width=\"28\" customWidth=\"1\"/>")
            parts.append("</cols><sheetData>")
            for ri, row in enumerate(rows, start=1):
                parts.append(f"<row r=\"{ri}\">")
                for ci, cell in enumerate(row):
                    style = 1 if ri == 1 else 2
                    parts.append(f"<c r=\"{_col(ci)}{ri}\" t=\"inlineStr\" s=\"{style}\"><is><t xml:space=\"preserve\">{_xml_text(cell)}</t></is></c>")
                parts.append("</row>")
            parts.append("</sheetData>")
            if rows:
                parts.append(f"<autoFilter ref=\"A1:{_col(ncols - 1)}{len(rows)}\"/>")
            parts.append("</worksheet>")
            z.writestr(f"xl/worksheets/sheet{si + 1}.xml", "".join(parts))


# ---------------------------------------------------------------- html
def write_html(path: Path, nodes: list[str], mapping: dict[str, dict], catalog: dict[str, tuple[str, str]],
               stage_legend: dict[str, dict], gap_rows: list[list[str]], unmapped: list[str], stale: list[str],
               backlog: dict | None, scenarios: dict | None) -> None:
    esc = html.escape
    by_group: dict[str, list[str]] = defaultdict(list)
    for nid in nodes:
        e = mapping.get(nid)
        by_group[e.get("group", "未映射") if e else "未映射"].append(nid)
    stage_count = Counter(mapping[n]["stage"] for n in nodes if n in mapping)
    group_count = {g: len(v) for g, v in by_group.items()}
    h = ["<!doctype html><html lang=\"zh\"><head><meta charset=\"utf-8\"><title>测试清单 · 按设计目标</title>",
         "<style>body{font-family:system-ui,'Microsoft YaHei',sans-serif;margin:24px;color:#1f2328;line-height:1.5}"
         "h1{font-size:22px}h2{font-size:18px;margin-top:28px}h3{font-size:15px;margin-top:18px}h4{font-size:13px;margin:12px 0 4px}"
         "table{border-collapse:collapse;font-size:12px;width:100%;table-layout:fixed}"
         "td,th{border:1px solid #d0d7de;padding:4px 6px;vertical-align:top;overflow-wrap:anywhere;word-break:break-word}"
         "th{background:#f6f8fa}.n{text-align:center;font-weight:600}.s{color:#57606a;font-size:11px}"
         "code{font-size:11px;background:#f6f8fa;padding:0 3px;overflow-wrap:anywhere}"
         ".miss{color:#9a3412}.gap{background:#fff4e5}"
         ".card{border:1px solid #d0d7de;border-radius:6px;padding:8px 10px;margin:8px 0}"
         ".w-node{width:22%}.w-scen{width:6%}.w-stage{width:6%}.w-guard{width:19%}.w-entry{width:14%}.w-cons{width:14%}.w-status{width:12%}.w-miss{width:7%}"
         ".w-key{width:12%}.w-mid{width:26%}.w-wide{width:60%}.w-half{width:50%}.w-num{width:14%}</style></head><body>",
         "<h1>测试清单 · 按设计目标（评价标准 A–I）</h1>",
         f"<p>当前 <b>{len(nodes)}</b> 个节点：已映射 <b>{len(nodes) - len(unmapped)}</b>、未映射 <b>{len(unmapped)}</b>。"
         "本文件由 <code>python test/scripts/test_inventory.py</code> 生成，不要手改；"
         "节点的设计目标、条款、流程阶段与五件事在 <code>test/inventory/node-map.yaml</code>。</p>",
         "<h2>一、设计目标</h2><table><colgroup><col class=\"w-key\"><col class=\"w-wide\"><col class=\"w-num\"><col class=\"w-num\"></colgroup>"
         "<tr><th>组</th><th>设计目标</th><th>节点数</th><th>条款数</th></tr>"]
    for g in GROUP_ORDER + ["未映射"]:
        if g not in by_group:
            continue
        clauses = {c for n in by_group[g] if n in mapping for c in mapping[n].get("clauses") or []}
        h.append(f"<tr><td>{esc(g)}</td><td>{esc(GROUP_NAME.get(g, '未映射'))}</td><td class=\"n\">{group_count[g]}</td>"
                 f"<td class=\"n\">{len(clauses) if g != '未映射' else '—'}</td></tr>")
    h.append("</table>")

    h.append("<h2>二、流程轴</h2><table><colgroup><col class=\"w-key\"><col class=\"w-mid\"><col class=\"w-wide\"><col class=\"w-num\"></colgroup>"
             "<tr><th>阶段</th><th>名称</th><th>这一步要保证什么</th><th>节点数</th></tr>")
    for sid, meta in stage_legend.items():
        h.append(f"<tr><td>{esc(sid)}</td><td>{esc(meta.get('name', ''))}</td><td>{esc(meta.get('goal', ''))}</td>"
                 f"<td class=\"n\">{stage_count.get(sid, 0)}</td></tr>")
    h.append("</table>")

    h.append(f"<h2>三、缺口（{len(gap_rows)}）</h2><table><colgroup><col class=\"w-key\"><col class=\"w-mid\"><col class=\"w-wide\"></colgroup>"
             "<tr><th>类型</th><th>对象</th><th>说明</th></tr>")
    for r in gap_rows:
        h.append(f"<tr class=\"gap\"><td>{esc(r[0])}</td><td>{esc(r[1])}</td><td>{esc(r[2])}</td></tr>")
    h.append("</table>")

    if unmapped or stale:
        h.append("<h2>四、映射对账</h2>")
        if unmapped:
            h.append(f"<h3>未映射（{len(unmapped)}）</h3><ul>" + "".join(f"<li><code>{esc(n)}</code></li>" for n in unmapped) + "</ul>")
        if stale:
            h.append(f"<h3>失效映射（{len(stale)}）</h3><ul>" + "".join(f"<li><code>{esc(n)}</code></li>" for n in stale) + "</ul>")

    if scenarios:
        sc = scenarios.get("scenarios") or []
        h.append(f"<h2>五、流程场景（{len(sc)}）</h2>")
        h.append("<p class=\"s\">顶层设计：DevOps 全流程每一步需要验证的结果。节点列是服务这个场景的现存用例；"
                 "没有节点的就是缺口，见下一节。</p>")
        h.append("<table><colgroup><col class=\"w-key\"><col class=\"w-stage\"><col class=\"w-mid\"><col class=\"w-wide\"><col class=\"w-wide\"><col class=\"w-stage\"><col class=\"w-num\"></colgroup>"
                 "<tr><th>场景</th><th>阶段</th><th>标题</th><th>触发</th><th>期望后果</th><th>层级</th><th>节点数</th></tr>")
        for s in sc:
            h.append(f"<tr><td>{esc(s.get('id', ''))}</td><td>{esc(s.get('stage', ''))}</td><td>{esc(s.get('title', ''))}</td>"
                     f"<td>{esc(s.get('trigger', ''))}</td><td>{esc(s.get('consequence', ''))}</td><td>{esc(s.get('layer', ''))}</td>"
                     f"<td class=\"n\">{len(s.get('nodes') or [])}</td></tr>")
        h.append("</table>")

    if backlog:
        items = backlog.get("items") or []
        h.append(f"<h2>六、缺口与覆盖状态（{len(items)}）</h2>")
        h.append("<p class=\"s\">已验证＝离线已用真实入口核过故障与列出的合法变体；部分＝故障已核、仍有合法变体或另一端未覆盖；"
                 "待验＝取证窗口在产品步骤或要真实运行。未覆盖的合法变体不消项。</p>")
        h.append("<table><colgroup><col class=\"w-key\"><col class=\"w-stage\"><col class=\"w-mid\"><col class=\"w-key\"><col class=\"w-wide\">"
                 "<col class=\"w-wide\"><col class=\"w-wide\"><col class=\"w-stage\"><col class=\"w-mid\"><col class=\"w-mid\"><col class=\"w-wide\"></colgroup>"
                 "<tr><th>场景</th><th>阶段</th><th>标题</th><th>状态</th><th>正常入口与取证窗口</th><th>故障（坏件须揭露）</th>"
                 "<th>期望（合法变体须保持）</th><th>层级</th><th>条款</th><th>覆盖节点</th><th>未覆盖部分</th></tr>")
        for i in items:
            cls = "" if i.get("status") == "已验证" else "gap"
            nodes = "、".join(n.split("::", 1)[1] if "::" in n else n for n in (i.get("nodes") or [])) or "—"
            h.append(f"<tr class=\"{cls}\"><td>{esc(i.get('id', ''))}</td><td>{esc(i.get('stage', ''))}</td><td>{esc(i.get('scenario', ''))}</td>"
                     f"<td>{esc(i.get('status', ''))}</td><td>{esc(i.get('entry', ''))}</td><td>{esc(i.get('fault', ''))}</td>"
                     f"<td>{esc(i.get('expectation', ''))}</td><td>{esc(i.get('layer', ''))}</td><td>{esc('、'.join(i.get('clauses') or []))}</td>"
                     f"<td>{esc(nodes)}</td><td>{esc(i.get('uncovered', ''))}</td></tr>")
        h.append("</table>")

    h.append("<h2>七、逐条款节点</h2>")
    for g in GROUP_ORDER:
        if g not in by_group:
            continue
        h.append(f"<h3>{esc(g)} {esc(GROUP_NAME[g])}（{group_count[g]}）</h3>")
        by_clause: dict[str, list[str]] = defaultdict(list)
        for n in by_group[g]:
            cs = mapping[n].get("clauses") or ["（未声明条款）"]
            for c in cs:
                by_clause[c].append(n)
        for cid in sorted(by_clause, key=lambda c: (c[0], int(c[1:]) if c[1:].isdigit() else 99, c)):
            title, req = catalog.get(cid, (("（未在评价标准里找到）" if cid != "（未声明条款）" else ""), ""))
            h.append(f"<div class=\"card\"><h4>{esc(cid)} {esc(title)}（{len(by_clause[cid])}）</h4>")
            if req:
                h.append(f"<div class=\"s\">标准要求：{esc(req)}</div>")
            h.append("<table><colgroup><col class=\"w-node\"><col class=\"w-scen\"><col class=\"w-stage\"><col class=\"w-guard\"><col class=\"w-entry\">"
                     "<col class=\"w-cons\"><col class=\"w-status\"><col class=\"w-miss\"></colgroup>"
                     "<tr><th>节点</th><th>场景</th><th>阶段</th><th>看护点</th><th>真实入口</th><th>可观察后果</th><th>状态 / 备注</th><th>五件事缺项</th></tr>")
            for n in by_clause[cid]:
                e = mapping[n]
                miss = missing_five(e)
                h.append(f"<tr><td><code>{esc(n)}</code></td><td>{esc(e.get('scenario', ''))}</td>"
                         f"<td>{esc(e.get('stage', ''))}</td><td>{esc(e.get('guard', ''))}</td><td>{esc(e.get('entry', ''))}</td>"
                         f"<td>{esc(e.get('consequence', ''))}</td><td>{esc(e.get('status', ''))}"
                         + (f"<div class=\"s\">{esc(e.get('note', ''))}</div>" if e.get("note") else "")
                         + f"</td><td class=\"{'miss' if miss else 's'}\">{esc('、'.join(miss) or '齐')}</td></tr>")
            h.append("</table></div>")
    h.append("</body></html>")
    path.write_text("\n".join(h) + "\n", encoding="utf-8")


def main() -> int:
    if not MAP.is_file():
        raise SystemExit(f"缺少 {MAP}；先补映射再生成视图")
    doc = yaml.safe_load(MAP.read_text(encoding="utf-8")) or {}
    mapping: dict[str, dict] = {short(k): v for k, v in (doc.get("nodes") or {}).items()}
    stage_legend: dict[str, dict] = doc.get("stage_legend") or {}
    catalog = clause_catalog()
    nodes = [short(n) for n in collect()]
    rows, unmapped, stale = rows_for(nodes, mapping, {k: v.get("name", "") for k, v in stage_legend.items()})
    gap_rows = gaps(nodes, mapping, catalog, stage_legend)
    backlog = yaml.safe_load(BACKLOG.read_text(encoding="utf-8")) if BACKLOG.is_file() else None
    scen_path = INV_DIR / "scenarios.yaml"
    scenarios = yaml.safe_load(scen_path.read_text(encoding="utf-8")) if scen_path.is_file() else None

    with OUT_TSV.open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f, delimiter="\t")
        w.writerow(COLUMNS)
        w.writerows(rows)
    sheets = [("节点清单", [COLUMNS] + rows), ("缺口", [["类型", "对象", "说明"]] + gap_rows)]
    if scenarios:
        sc = scenarios.get("scenarios") or []
        cols = ["id", "stage", "title", "trigger", "consequence", "layer", "nodes"]
        sheets.append(("流程场景", [cols] + [[str(s.get(c, "")) for c in cols] for s in sc]))
    if backlog:
        items = backlog.get("items") or []
        cols = ["id", "stage", "scenario", "status", "entry", "fault", "expectation", "layer", "clauses", "nodes", "uncovered"]
        sheets.append(("缺口与覆盖状态", [cols] + [[str(i.get(c, "")) for c in cols] for i in items]))
    write_xlsx(OUT_XLSX, sheets)
    write_html(OUT_HTML, nodes, mapping, catalog, stage_legend, gap_rows, unmapped, stale, backlog, scenarios)

    print(f"nodes={len(nodes)} mapped={len(nodes) - len(unmapped)} unmapped={len(unmapped)} stale={len(stale)} gaps={len(gap_rows)}")
    for n in unmapped:
        print("  未映射:", n)
    for n in stale:
        print("  失效映射:", n)
    for r in gap_rows:
        print(f"  缺口[{r[0]}] {r[1]}")
    print(f"-> {OUT_HTML.relative_to(REPO)} / {OUT_XLSX.relative_to(REPO)} / {OUT_TSV.relative_to(REPO)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
