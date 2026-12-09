/**
 * Story 文档结构解析、十章骨架铺设、编号对齐、章节合同校验与附录机器区投影。
 */
import * as crypto from 'node:crypto';
import * as fs from 'node:fs';
import * as path from 'node:path';
import { fail } from './story/context.mjs';
import { imageLinks } from './story-check.mjs';
import { blueprintAddresses, blueprintKnowledge } from '../../../../hooks/shared/knowledge-application.mjs';
import { designStatPoints } from '../../../../hooks/shared/stat-points.mjs';
import { designSource } from './materials.mjs';
import { latestOf } from './story/sources.mjs';

export function norm(s) {
  return String(s ?? '').replace(/[\s，。、；：!?！？（）()「」【】]/g, '');
}

export const DIAGRAM_LANGS = new Set(['mermaid', 'plantuml', 'puml', 'dot', 'graphviz']);
export const DIAGRAM_SYNTAXES = Object.fromEntries([
  ['flowchart', '流程图', 'graph'], ['sequenceDiagram', '时序图'], ['stateDiagram', '状态图', 'stateDiagram-v2'],
  ['classDiagram', '类图'], ['erDiagram', '实体关系图'], ['journey', '旅程图'], ['gantt', '甘特图'], ['mindmap', '思维导图'],
].map(([key, name, ...alias]) => [key, { name, heads: [key, ...alias] }]));

const CLOSING = /^[ \t]*(?:`{3,}|~{3,})[ \t]*$/;
const CHAPTER_TAG = /^<!-- story-build:chapter ([0-9A-Za-z][\w-]*) -->\s*$/;
const ZONE_MARK = /^<!-- story-build:(begin|end)\b/;
const ADDRESS = /\b(?:blueprint|view|relation|decision|gap|contract):[^\s`'"，、；。）)]+/g;
const RULE_LINE = /^(?:\*[ \t]*){3,}$|^(?:-[ \t]*){3,}$|^(?:_[ \t]*){3,}$/;
const NUMBER_PREFIX = /^(?:\d+(?:\.\d+)+|\d+\.)\s*/;
const BARE_NUMBER_PREFIX = /^(\d{1,2})\s+(?=\S)/;
const FIGURE_PREFIX = /^图\s*\d+\s*(?:[·・]\s*)?/;
const DIGEST_IN_MARK = /sha256:([0-9a-f]{16})\s*-->\s*$/;

export const FIGURE_MARK = /^<!-- story-figure:([A-Za-z0-9][\w-]*):(begin|end) -->$/;
export const EMPTY_SECTION_TEXT = '本需求不涉及。';
export const ZONE_BEGIN = '<!-- story-build:begin ';
export const ZONE_END = '<!-- story-build:end -->';
export const chapterTag = id => `<!-- story-build:chapter ${id} -->`;

let _pendingMark = null;
function pendingMarkText() {
  if (_pendingMark !== null) return _pendingMark;
  const url = new URL('../../contracts/story-chapters.json', import.meta.url);
  try {
    _pendingMark = String(JSON.parse(fs.readFileSync(url, 'utf-8').replace(/^\uFEFF/, '')).pending_mark);
    return _pendingMark;
  } catch (err) {
    throw new Error(`章节合同读不出来（${err.message}）：待写记号 pending_mark 登记在那里`);
  }
}

export const pendingMark = title => `<!-- ${pendingMarkText()}：${title} -->`;

export function tableCells(line) {
  return String(line ?? '').trim().replace(/^\|/, '').replace(/(?<!\\)\|$/, '').split(/(?<!\\)\|/).map(c => c.trim());
}

export function cellByHeader(cells, headers, keyword) {
  const i = (headers ?? []).findIndex(h => h.includes(keyword));
  return i >= 0 && i < cells.length ? cells[i].replace(/[`*]/g, '').trim() : '';
}

function isSeparatorRow(line) {
  const t = String(line ?? '').trim();
  return t.startsWith('|') && tableCells(t).every(c => /^:?-+:?$/.test(c));
}

export function fenceRanges(lines) {
  const out = [];
  let open = null;
  lines.forEach((line, i) => {
    const fence = line.match(/^[ \t]*(`{3,}|~{3,})[ \t]*(\w*)/);
    if (!fence) return;
    const mark = fence[1];
    if (!open) { open = { lang: fence[2].toLowerCase(), mark, from: i, to: lines.length - 1, closed: false }; return; }
    if (mark[0] === open.mark[0] && mark.length >= open.mark.length && CLOSING.test(line)) {
      open.to = i; open.closed = true; out.push(open); open = null;
    }
  });
  if (open) out.push(open);
  return out;
}

function firstStatement(lines, fence) {
  const end = fence.closed ? fence.to : fence.to + 1;
  for (let i = fence.from + 1; i < end && i < lines.length; i++) {
    const line = lines[i].trim();
    if (line && !line.startsWith('%%')) return line;
  }
  return '';
}

function maskOf(lines, ranges) {
  const mask = new Set();
  for (const f of ranges) for (let i = f.from; i <= f.to && i < lines.length; i++) mask.add(i);
  return mask;
}

export function parseDocument(text) {
  const lines = String(text ?? '').split(/\r?\n/);
  const fences = fenceRanges(lines).map(f => ({ ...f, head: firstStatement(lines, f) }));
  const fenced = maskOf(lines, fences);
  const headings = [], tables = [];
  let table = null;
  lines.forEach((line, i) => {
    if (fenced.has(i)) { table = null; return; }
    const t = line.trim();
    const h = /^(#{1,6})\s+(.+?)\s*$/.exec(t);
    if (h) { headings.push({ level: h[1].length, raw: h[2].trim(), name: normalizeHeading(h[2]), at: i }); table = null; return; }
    if (!t.startsWith('|')) { table = null; return; }
    if (table) { if (!isSeparatorRow(t)) table.rows.push(tableCells(t)); return; }
    if (!fenced.has(i + 1) && isSeparatorRow(lines[i + 1])) { table = { header: tableCells(t), rows: [], line: i }; tables.push(table); }
  });
  return { text: String(text ?? ''), lines, fenced, fences, headings, tables };
}

export function headingEnd(doc, heading) {
  const next = (doc?.headings ?? []).find(h => h.at > heading.at && h.level <= heading.level);
  return next ? next.at : (doc?.lines ?? []).length;
}

function findByName(items, name, { exact: only = false } = {}) {
  const want = normalizeHeading(name), list = items ?? [];
  const exact = list.filter(x => x.name === want);
  if (exact.length === 1) return { hit: exact[0], ambiguous: null };
  if (exact.length > 1) return { hit: null, ambiguous: exact.map(x => x.raw ?? x.name) };
  if (only) return { hit: null, ambiguous: null };
  const loose = list.filter(x => x.name.includes(want));
  if (loose.length === 1) return { hit: loose[0], ambiguous: null };
  return { hit: null, ambiguous: loose.length > 1 ? loose.map(x => x.raw ?? x.name) : null };
}

export function nativeAddresses(text) {
  return [...new Set([...String(text ?? '').matchAll(ADDRESS)].map(m => m[0]))];
}

export function storySpan(storyText, chapterTitle, at = '', under = '') {
  const doc = parseDocument(storyText);
  let node = null;
  for (const [level, name] of [[2, chapterTitle], [3, at], [4, under]]) {
    if (!name) break;
    const end = node ? headingEnd(doc, node) : doc.lines.length;
    const peers = doc.headings.filter(h => h.level === level && (!node || (h.at > node.at && h.at < end)));
    const same = peers.filter(h => h.name === normalizeHeading(name));
    if (same.length > 1) return { ambiguous: same.map(h => h.raw) };
    const { hit, ambiguous } = level === 2 ? { hit: same[0] ?? null, ambiguous: null } : findByName(peers, name);
    if (!hit) return ambiguous ? { ambiguous } : null;
    node = hit;
  }
  return { start: node.at, end: headingEnd(doc, node) };
}

export function headingPath(text, names) {
  const doc = parseDocument(text);
  let scope = { level: 0, at: -1, end: doc.lines.length };
  for (const name of names) {
    const want = normalizeHeading(name);
    const hits = doc.headings.filter(h => h.at > scope.at && h.at < scope.end && h.level > scope.level && h.name === want);
    const level = Math.min(...hits.map(h => h.level));
    const top = hits.filter(h => h.level === level);
    if (top.length !== 1) return { problem: top.length ? `「${name}」有 ${top.length} 处同名` : `找不到「${name}」` };
    scope = { level, at: top[0].at, end: headingEnd(doc, top[0]) };
  }
  return { from: scope.at + 1, to: scope.end, body: doc.lines.slice(scope.at + 1, scope.end).join('\n') };
}

export function markPairs(lines, mark, noun) {
  const fenced = maskOf(lines, fenceRanges(lines));
  const spans = [], problems = [];
  let open = null;
  lines.forEach((line, i) => {
    const m = !fenced.has(i) && mark.exec(line.trim());
    if (!m) return;
    const [, id, side] = m;
    if (side === 'begin') {
      if (open) problems.push(`第 ${open.from + 1} 行的${noun} ${open.id} 没有结束标记就又开了 ${id}`);
      open = { id, from: i };
    } else if (!open || open.id !== id) {
      problems.push(`第 ${i + 1} 行是${noun} ${id} 的结束标记，前面没有对应的开始标记`);
    } else {
      spans.push({ ...open, to: i, body: zoneBody(lines, { start: open.from, end: i + 1 }) });
      open = null;
    }
  });
  if (open) problems.push(`第 ${open.from + 1} 行的${noun} ${open.id} 没有结束标记`);
  const seen = new Set();
  for (const s of spans) {
    if (seen.has(s.id.toLowerCase())) problems.push(`${noun} ${s.id} 出现了不止一次——ID 是它在文档里的身份，一个 ID 一处`);
    seen.add(s.id.toLowerCase());
  }
  return { spans, problems };
}

export function separateMarks(lines) {
  const fenced = maskOf(lines, fenceRanges(lines));
  const markOf = (line, i) => (fenced.has(i) ? null : FIGURE_MARK.test(line.trim()) || ZONE_MARK.test(line.trim()));
  const out = [];
  lines.forEach((line, i) => {
    const m = markOf(line, i), prev = out[out.length - 1], next = lines[i + 1];
    if (m && prev !== undefined && prev.trim()) out.push('');
    out.push(line);
    if (m && next !== undefined && next.trim() && !markOf(next, i + 1)) out.push('');
  });
  return out;
}

function tablesWithin(doc, from, to) {
  return (doc?.tables ?? []).filter(t => t.line >= from && t.line < to);
}

export function parseChapter(text) {
  const doc = parseDocument(text), h3s = doc.headings.filter(h => h.level === 3);
  const sections = h3s.map((h, k) => {
    const to = h3s[k + 1]?.at ?? doc.lines.length;
    return {
      raw: h.raw, name: h.name, from: h.at, to,
      body: doc.lines.slice(h.at + 1, to).filter((_, j) => !doc.fenced.has(h.at + 1 + j)),
      subs: doc.headings.filter(x => x.level === 4 && x.at > h.at && x.at < to).map(x => ({ raw: x.raw, name: x.name, at: x.at })),
    };
  });
  const tables = doc.tables.map(t => ({ header: t.header.map(c => norm(c.replace(/[`*]/g, ''))), line: t.line }));
  return { text: doc.text, lines: doc.lines, fenced: doc.fenced, fences: doc.fences, sections, tables };
}

const sectionNames = view => (view?.sections ?? []).map(s => ({ raw: s.raw, name: s.name }));
function scopeSpan(view, at = '', under = '') {
  if (!at) return { from: 0, to: (view?.lines ?? []).length };
  const { hit } = findByName(view?.sections, at);
  if (!hit) return null;
  if (!under) return { from: hit.from + 1, to: hit.to };
  const subs = hit.subs ?? [], sub = findByName(subs, under).hit;
  if (!sub) return null;
  const k = subs.indexOf(sub);
  return { from: sub.at + 1, to: subs[k + 1]?.at ?? hit.to };
}
const scopeLines = (view, span) => (view?.lines ?? []).slice(span.from, span.to).filter((_, k) => !view.fenced.has(span.from + k));
function sectionBody(view, name) { const s = name ? scopeSpan(view, name) : null; return s ? scopeLines(view, s).join('\n') : null; }
const tablesInSpan = (view, span) => (view?.tables ?? []).filter(t => t.line >= span.from && t.line < span.to);
function tablesIn(view, name) {
  if (!name) return (view?.tables ?? []).map(t => t.header);
  const s = scopeSpan(view, name);
  return s ? tablesInSpan(view, s).map(t => t.header) : null;
}
function hasTable(view, span, header = null) {
  const want = header ? header.map(c => norm(c)) : null;
  return tablesInSpan(view, span).some(t => !want || want.every((c, i) => t.header[i] === c));
}
function hasList(view, span, ordered = false) {
  const re = ordered ? /^\s{0,3}\d+[.)]\s+(.+)$/ : /^\s{0,3}[-+*]\s+(.+)$/;
  return scopeLines(view, span).some(line => !RULE_LINE.test(line.trim()) && (() => { const m = re.exec(line); return !!m && /[^\s\-|]/.test(m[1]); })());
}
function hasDiagram(view, name = '', syntax = '', under = '') {
  const drawn = (view?.fences ?? []).filter(f => DIAGRAM_LANGS.has(f.lang)
    && (!syntax || (f.lang === 'mermaid' && (DIAGRAM_SYNTAXES[syntax]?.heads ?? []).includes(String(f.head ?? '').split(/\s/)[0]))));
  if (!name) return drawn.length > 0;
  const span = scopeSpan(view, name, under);
  return span ? drawn.some(f => f.from >= span.from && f.from < span.to) : null;
}
const ambiguousSection = (view, name) => findByName(view?.sections, name).ambiguous;
function subsectionNames(view, parent) {
  const { hit } = findByName(view?.sections, parent);
  return hit ? new Set((hit.subs ?? []).map(x => x.name)) : null;
}

export function normalizeHeading(title) {
  return String(title ?? '').trim().replace(NUMBER_PREFIX, '').trim();
}

function takeAuthorNumber(name, expected, counters) {
  const hit = BARE_NUMBER_PREFIX.exec(name);
  if (!hit || Number(hit[1]) !== expected) return null;
  const rest = name.slice(hit[0].length);
  return counters.some(c => rest.startsWith(c)) ? null : rest;
}

export function renumberStory(text, chapters = [], counters = []) {
  const order = new Map();
  (chapters ?? []).forEach((c, i) => { const n = normalizeHeading(c?.title ?? ''); if (n) order.set(n, i + 1); });
  let chapterNo = 0, figure = 0, seq = [], authored = [];
  const lines = String(text ?? '').split(/\r?\n/);
  const fenced = maskOf(lines, fenceRanges(lines));
  return lines.map((raw, at) => {
    if (fenced.has(at)) return raw;
    const head = /^(#{2,})\s+(.+?)\s*$/.exec(raw);
    if (head) {
      const depth = head[1].length - 3, name = normalizeHeading(head[2]);
      if (depth < 0) { chapterNo = order.get(name) ?? 0; seq = []; authored = []; return chapterNo ? `## ${chapterNo}. ${name}` : raw; }
      if (!chapterNo || depth > seq.length) return raw;
      seq = [...seq.slice(0, depth), (seq[depth] ?? 0) + 1];
      authored = authored.slice(0, depth + 1);
      const stripped = takeAuthorNumber(name, (authored[depth] ?? 0) + 1, counters);
      if (stripped !== null) authored[depth] = (authored[depth] ?? 0) + 1;
      return `${head[1]} ${[chapterNo, ...seq].join('.')} ${stripped ?? name}`;
    }
    return raw.replace(/!\[([^\]]*)\]/g, (whole, alt) => {
      figure += 1;
      const title = String(alt).replace(FIGURE_PREFIX, '').trim();
      return `![${title ? `图 ${figure} · ${title}` : `图 ${figure}`}]`;
    });
  }).join('\n');
}

export function headingNumberProblems(storyText, chapters = [], counters = []) {
  const before = String(storyText ?? '').split(/\r?\n/), after = renumberStory(storyText, chapters, counters).split(/\r?\n/);
  const fenced = maskOf(before, fenceRanges(before)), known = new Set((chapters ?? []).map(c => normalizeHeading(c?.title ?? '')).filter(Boolean));
  let inChapter = false, seqLen = 0;
  const out = [];
  for (let i = 0; i < before.length; i += 1) {
    const head = !fenced.has(i) && /^(#{2,})\s+(.+?)\s*$/.exec(before[i]);
    if (!head) continue;
    const depth = head[1].length - 3;
    if (depth < 0) { const n = normalizeHeading(head[2]); inChapter = known.has(n) ? n : ''; seqLen = 0; }
    else if (inChapter && depth > seqLen) { out.push(`story.md 第 ${i + 1} 行「${inChapter}」标题层级跳级：实际「${before[i]}」缺少上一级（${'#'.repeat(seqLen + 3)}）标题——请补齐父级标题或调整层级，不能跳过父级直接写 ${head[1]}`); continue; }
    else if (inChapter) seqLen = depth + 1;
    if (before[i] !== after[i]) out.push(`story.md 第 ${i + 1} 行标题缺号或号序不符：实际「${before[i]}」，应为「${after[i]}」——定稿编号由 \`story-cli review --prepare\`（或 \`story-cli project\`）统一铺设`);
  }
  return out;
}

export function storySections(storyText) {
  const doc = parseDocument(storyText), h2s = doc.headings.filter(h => h.level === 2);
  return h2s.map((h, k) => ({
    title: h.name, raw: h.raw, at: h.at,
    text: doc.lines.slice(h.at + 1, h2s[k + 1]?.at ?? doc.lines.length).filter(l => !CHAPTER_TAG.test(l)).join('\n'),
  }));
}

export function subsectionSpan(storyText, chapterTitle, name) {
  const span = storySpan(storyText, chapterTitle, name);
  return span && !span.ambiguous ? { start: span.start + 1, end: span.end } : null;
}

export function chapterSpan(storyText, title) {
  const text = String(storyText ?? ''), lines = text.split(/\r?\n/);
  let offset = 0;
  const offsets = lines.map((line) => { const cur = offset; offset += line.length + (text.startsWith('\r\n', offset + line.length) ? 2 : 1); return cur; });
  const doc = parseDocument(text), h2s = doc.headings.filter(h => h.level === 2);
  const k = h2s.findIndex(h => h.name === normalizeHeading(title));
  if (k < 0) return null;
  let endAt = h2s[k + 1]?.at ?? -1;
  if (endAt >= 0) {
    let j = endAt - 1;
    while (j >= 0 && !doc.lines[j].trim()) j -= 1;
    if (j >= 0 && !doc.fenced.has(j) && CHAPTER_TAG.test(doc.lines[j])) endAt = j;
  }
  return { start: offsets[h2s[k].at], end: endAt >= 0 ? offsets[endAt] : text.length };
}

function pendingMarksIn(text) {
  const doc = parseDocument(text), out = [];
  const re = new RegExp(`<!--\\s*${pendingMarkText().replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}(?:\\s*[:：]\\s*([^>]*?))?\\s*-->`, 'g');
  doc.lines.forEach((line, i) => {
    if (doc.fenced.has(i)) return;
    for (const m of line.matchAll(re)) out.push((m[1] ?? '').trim());
  });
  return out;
}

export function pendingChapters(storyText) {
  const secs = storySections(storyText);
  return secs.length ? secs.filter(s => pendingMarksIn(s.text).length).map(s => s.title) : pendingMarksIn(storyText);
}

export function isUnwrittenChapter(sectionText, { appendix = false } = {}) {
  if (!pendingMarksIn(sectionText).length) return false;
  const doc = parseDocument(authoredText(sectionText));
  return doc.lines.every((line, i) => {
    if (doc.fenced.has(i)) return false;
    const stripped = line.trim().replace(/<!--[\s\S]*?-->/g, '').trim();
    return !stripped || (appendix && /^#{3,4}\s+\S/.test(stripped));
  });
}

export function placeholderProblems(text, where = '', at = null) {
  const out = [];
  String(text ?? '').split(/\r?\n/).forEach((line, i) => {
    const hit = /\{\{[^}]*\}\}/.exec(line);
    if (!hit) return;
    out.push(`${at ? at(i + 1) : `${where}第 ${i + 1} 行`}：还留着模板占位符「${hit[0]}」——\`{{…}}\` 是模板留给作者写的位置，留着按没写完判`);
  });
  return out;
}

const zoneLine = (line) => {
  const l = String(line ?? '').replace(/\s+$/, '');
  const h = /^(#{1,6})\s+(.+)$/.exec(l);
  return h ? `${h[1]} ${normalizeHeading(h[2])}` : l;
};
const projectionDigest = text => crypto.createHash('sha256')
  .update((Array.isArray(text) ? text.join('\n') : String(text)).replace(/\s+$/, '').split(/\r?\n/).map(zoneLine).join('\n'))
  .digest('hex').slice(0, 16);

export const zoneBlock = (name, source, rows) => [`${ZONE_BEGIN}${name} · 由${source}生成，改它请改真源 · sha256:${projectionDigest(rows)} -->`, ...rows, ZONE_END];
function zoneBody(lines, at) {
  let from = at.start + 1, to = at.end - 1;
  while (from < to && !lines[from].trim()) from += 1;
  while (to > from && !lines[to - 1].trim()) to -= 1;
  return lines.slice(from, to);
}
function zoneHandEdited(lines, at) {
  const body = zoneBody(lines, at), recorded = DIGEST_IN_MARK.exec(String(lines[at.start] ?? ''))?.[1] ?? null;
  return recorded && projectionDigest(body) === recorded ? null : body;
}
export function zonesByLine(lines) {
  const out = new Map();
  let zone = null;
  (lines ?? []).forEach((line, i) => {
    if (line.startsWith(ZONE_BEGIN)) {
      const [name, from] = line.slice(ZONE_BEGIN.length).split(' · ');
      zone = { name: name.trim(), source: (/^由(.+?)生成/.exec(from ?? '') ?? [])[1] ?? '真源' };
      return;
    }
    if (line.trim() === ZONE_END) { zone = null; return; }
    if (zone) out.set(i, zone);
  });
  return out;
}
export function authoredText(text) {
  const out = [];
  let inside = false;
  for (const line of String(text ?? '').split(/\r?\n/)) {
    if (line.startsWith(ZONE_BEGIN)) inside = true;
    else if (inside && line.trim() === ZONE_END) inside = false;
    else if (!inside) out.push(line);
  }
  return out.join('\n');
}
export function zoneSpan(lines, name) {
  const at = lines.findIndex(l => l.startsWith(`${ZONE_BEGIN}${name} `));
  if (at < 0) return null;
  const end = lines.findIndex((l, i) => i > at && l.trim() === ZONE_END);
  return end < 0 ? null : { start: at, end: end + 1 };
}

// --------------------------------------------------------------------------
// 章节合同校验与附录投影
// --------------------------------------------------------------------------
const PICKED = '——这是写作设计映射卡里定的结构，检查按映射卡核';
const SKELETON_EXITS = '——写作设计映射卡里列了它，检查按映射卡核';

export function chapterStructureProblems(ch, view) {
  const problems = [], tables = ch?.structure?.tables ?? [];
  const covers = f => f.kind === 'table' && !f.header && !f.under && tables.some(t => normalizeHeading(t.at ?? '') === normalizeHeading(f.at ?? ''));
  for (const want of ch?.structure?.h3 ?? []) {
    if (sectionBody(view, want.title) !== null) continue;
    const amb = ambiguousSection(view, want.title);
    problems.push(amb
      ? `「${ch.title}」：「${want.title}」同时像${amb.map(n => `「${n}」`).join('、')}这几节——必要小节按标题名认（先精确、再包含），同时包含它的有好几节时认不出是哪一节`
      : `「${ch.title}」缺「${want.title}」这一节${want.selected ? SKELETON_EXITS : '——章节合同要这一节，按标题名认（先精确、再包含）'}`);
  }
  for (const want of ch?.structure?.h4 ?? []) {
    const subs = subsectionNames(view, want.parent);
    if (subs === null) continue;
    if (!subs.has(normalizeHeading(want.title))) { problems.push(`「${ch.title}·${want.parent}」缺「${want.title}」这一小节（####）${SKELETON_EXITS}`); continue; }
    const span = scopeSpan(view, want.parent, want.title);
    if (!span || !view.lines.slice(span.from, span.to).join('\n').trim()) problems.push(`「${ch.title}·${want.parent}」的「${want.title}」这一小节（####）下面没有正文${SKELETON_EXITS}`);
  }
  for (const slot of tables) {
    const scope = tablesIn(view, slot.at);
    if (scope === null) continue;
    const groups = (slot.anchors ?? []).map(g => (Array.isArray(g) ? g : [g]));
    if (!groups.length) continue;
    const has = (cols, g) => g.some(a => cols.some(c => c.includes(norm(a))));
    const where = slot.at ? `「${ch.title}·${slot.at}」` : `「${ch.title}」`;
    const cands = scope.filter(cols => has(cols, groups[0]));
    if (cands.some(cols => groups.every(g => has(cols, g)))) continue;
    if (!cands.length) {
      problems.push(`${where}缺一张表（表头含「${groups[0][0]}」，另外这几列也要有：${groups.slice(1).map(g => g[0]).join('、') || '无'}）——章节合同要求这张表，按锚列认，列名可以换说法`);
    } else {
      const best = cands.map(cols => groups.slice(1).filter(g => !has(cols, g))).sort((a, b) => a.length - b.length)[0];
      problems.push(`${where}「${groups[0][0]}」那张表缺 ${best.map(g => `「${g[0]}」`).join('、')}这几列——列名可以按本需求换说法，但这几件事读者要在同一张表里看到`);
    }
  }
  if (ch?.structure?.diagram && !hasDiagram(view)) {
    problems.push(`「${ch.title}」没有图——章节合同要这一章有一张覆盖主路径与全部分支去向的总览图；按画图语言的围栏认，位置不限（章首那段或总览小节），代码围栏不算`);
  }
  for (const slot of ch?.structure?.diagrams ?? []) {
    if (slot.alsoRequired && (!slot.syntax || !hasDiagram(view))) continue;
    if (hasDiagram(view, slot.at, slot.syntax, slot.under ?? '') !== false) continue;
    const dName = slot.syntax ? `${DIAGRAM_SYNTAXES[slot.syntax].name}（mermaid 围栏里首个声明是 ${DIAGRAM_SYNTAXES[slot.syntax].heads.join(' 或 ')}，别的图不能顶替）` : '图（画图语言的围栏）';
    problems.push(`「${ch.title}${slot.at ? `·${slot.at}` : ''}${slot.under ? `·${slot.under}` : ''}」没有${dName}${PICKED}`);
  }
  for (const f of ch?.structure?.forms ?? []) {
    const span = scopeSpan(view, f.at ?? '', f.under ?? '');
    if (!span || covers(f)) continue;
    const fName = f.header ? `「${f.name}」（表头 ${f.header.join(' | ')}）` : f.kind === 'table' ? '一张表' : `${f.ordered ? '有序' : '无序'}列表`;
    const fWhere = `「${ch.title}${f.at ? `·${f.at}` : ''}${f.under ? `·${f.under}` : ''}」`;
    if (f.header && !hasTable(view, span, f.header)) problems.push(`${fWhere}缺${fName}——写作设计在这里选了它，表头按合同 named_tables 核，列可以按需要补在后面${PICKED}`);
    else if (f.kind === 'table' && !f.header && !hasTable(view, span)) problems.push(`${fWhere}缺${fName}——写作设计在这里选了表格${PICKED}`);
    else if (f.kind !== 'table' && !hasList(view, span, f.ordered)) problems.push(`${fWhere}缺${fName}——写作设计在这里选了它${PICKED}`);
  }
  return problems;
}

function detailBlocks(blueprint, kind, level) {
  const out = [];
  for (const d of (blueprint.story_details ?? []).filter(x => x?.kind === kind)) {
    if (out.length) out.push('');
    out.push(level ? `${'#'.repeat(level)} ${d.title ?? d.id}` : `**${d.title ?? d.id}**`, '', ...String(d.body ?? '').trim().split(/\r?\n/), '', `（${d.id}；${(d.evidence_refs ?? []).join('、') || '—'}）`);
  }
  return out;
}
const READERS = { details: { rows: (s, def) => detailBlocks(s.blueprint, def.detail_kind, def.title_level), source: '蓝图 story_details' } };

export const appendixChapter = contract => (contract.chapters ?? []).find(c => c.appendix) ?? null;
const projectionOf = contract => appendixChapter(contract)?.projection?.sections ?? {};
const visibleLines = text => String(text ?? '').replace(/<!--[\s\S]*?-->/g, '').split(/\r?\n/).map(l => l.trim());
const hasSubstantiveProse = text => visibleLines(text)
  .map(l => (l && !l.startsWith('#') ? l.replace(/^(?:>\s*)*(?:(?:[-*+]|\d+[.)、])\s+)?/, '').replace(/\{\{[^}]*\}\}/g, '').replace(/^(?:本需求)?不涉及[。，,.:：；;!\s]*$/, '').trim() : ''))
  .some(body => Boolean(body) && /[a-zA-Z0-9\u4e00-\u9fff]/.test(body));
export const materialSubsectionName = contract => (appendixChapter(contract)?.subsections ?? []).find(n => n.includes('材料')) ?? null;

function appendixZones(ctx, source, gaps = []) {
  const revision = source.ref ? `${source.ref.blueprint_id} r${source.ref.revision}` : '', out = [];
  const add = (zone, section, h4, def) => {
    const reader = READERS[def.reader];
    if (!reader) fail(`章节合同附录章 projection：「${zone}」登记的读取器 ${def.reader} 不存在（可用：${Object.keys(READERS).join('、')}）`);
    out.push({ zone, section, h4, source: `${reader.source}（${revision}）`, rows: reader.rows(source, def, zone, gaps, ctx) });
  };
  for (const [section, def] of Object.entries(projectionOf(ctx.contract))) {
    if (def.reader) add(section, section, null, def);
    for (const h4 of (def.h4 ?? []).filter(h => h.reader)) add(h4.zone ?? `${section}·${h4.title}`, section, h4.title, h4);
  }
  return out;
}

function appendixSourceProblems(ctx) {
  const source = designSource(ctx);
  if (source.problems.length) return source.problems;
  const { problems, addresses } = blueprintKnowledge(ctx.projectRoot, source.blueprint);
  const stat = designStatPoints({ blueprint: source.blueprint, scope: null, addresses });
  const gaps = [];
  appendixZones(ctx, source, gaps);
  return [...problems.map(p => `${p}——知识的适用性与共同验收在设计时写进蓝图（实体上的 must、pattern_roles 与 acceptance），附录·规约按它写；由设计职责在 component-design 里修订`),
    ...stat.problems.map(p => `${p}——由设计负责方在蓝图修正后再投影`), ...gaps];
}

export function appendixBasisProblems(ctx, plan) {
  const appendix = appendixChapter(ctx.contract), skeleton = appendix ? plan?.skeletons?.get(appendix.id) : null, source = designSource(ctx);
  if (!skeleton || !source.blueprint) return [];
  const known = blueprintAddresses(ctx.projectRoot, source.blueprint);
  const nodes = [skeleton, ...skeleton.sections.flatMap(s => [s, ...s.sections])];
  return nodes.flatMap(n => n.notes.filter(note => /^依据[:：]/.test(note)).flatMap(note => nativeAddresses(note).map(ref => ({ at: n.title ?? appendix.id, ref }))))
    .filter(c => !known.has(c.ref)).map(c => `写作设计「${c.at}」的依据引用了 ${c.ref}，当前蓝图 ${source.ref?.blueprint_id} r${source.ref?.revision} 里没有这个对象——依据写当前蓝图里实际的原生地址`);
}

export const designGaps = ctx => appendixSourceProblems(ctx);

export function projectAppendix(ctx, storyText) {
  const appendix = appendixChapter(ctx.contract);
  if (!appendix) return { text: storyText, zones: 0 };
  const span = chapterSpan(storyText, appendix.title);
  if (!span) return { text: storyText, zones: 0 };
  const badSource = appendixSourceProblems(ctx);
  if (badSource.length) fail(`附录的机器区投不出来，${path.basename(ctx.storyPath)} 未改动：\n${badSource.map((b, k) => `  ${k + 1}. ${b}`).join('\n')}`);
  const zones = appendixZones(ctx, designSource(ctx));
  let lines = storyText.slice(span.start, span.end).split(/\r?\n/), count = 0;
  const want = new Set(zones.map(z => z.zone));
  const stale = [...new Set(lines.filter(l => l.startsWith(ZONE_BEGIN)).map(l => l.slice(ZONE_BEGIN.length).split(' · ')[0].trim()).filter(n => !want.has(n)))];
  if (stale.length) fail(`附录里有本版章节合同不再投影的机器区（${stale.join('、')}），${path.basename(ctx.storyPath)} 未改动：这份 Story 来自旧版本，在旧版本里收口，或用本版重新 \`/story init\` 起单`);
  for (const z of zones) {
    const at0 = zoneSpan(lines, z.zone);
    if (!z.rows.length) { if (at0) lines = [...lines.slice(0, at0.start), ...lines.slice(at0.end)]; continue; }
    const block = zoneBlock(z.zone, z.source, z.rows);
    if (at0 && zoneHandEdited(lines, at0)) {
      fail(`附录「${z.zone}」的机器区：盘上内容与起始标记记下的摘要对不上，有人手改过——机器区由 \`story-cli project\` 从 ${z.source} 投影，发现手改就停下不盖；内容以真源为准，这一段连同首尾两行标记不在时投影重新写出`);
    }
    count += 1;
    if (at0) { lines = [...lines.slice(0, at0.start), ...block, ...lines.slice(at0.end)]; continue; }
    const doc = parseDocument(lines.join('\n')), { hit } = findByName(doc.headings.filter(h => h.level === 3), z.section);
    if (!hit) { count -= 1; continue; }
    const end = headingEnd(doc, hit), h4 = z.h4 ? findByName(doc.headings.filter(h => h.level === 4 && h.at > hit.at && h.at < end), z.h4).hit : null;
    if (h4) lines = [...lines.slice(0, h4.at + 1), '', ...block, ...lines.slice(h4.at + 1)];
    else lines = [...lines.slice(0, end), ...(z.h4 ? [`#### ${z.h4}`, ''] : []), ...block, '', ...lines.slice(end)];
  }
  return { text: storyText.slice(0, span.start) + separateMarks(lines).join('\n') + storyText.slice(span.end), zones: count };
}

export function scaffoldStory(ctx) {
  if (fs.existsSync(ctx.storyPath)) return { created: false, text: fs.readFileSync(ctx.storyPath, 'utf-8').replace(/^\uFEFF/, '') };
  const title = String(latestOf(ctx, 'AR').find(v => v.kind === 'system')?.origin?.title ?? '').trim();
  const body = [`# ${path.basename(ctx.featureRoot)}${title ? ` ${title}` : ''}`, ''];
  for (const ch of ctx.contract.chapters ?? []) {
    body.push(chapterTag(ch.id), `## ${ch.title}`, '', pendingMark(ch.title), '');
    if (ch.appendix) {
      for (const name of ch.subsections ?? []) {
        const def = ch.projection?.sections?.[name];
        body.push(`### ${name}`, '');
        for (const h4 of def?.h4 ?? []) body.push(`#### ${h4.title}`, '');
      }
    }
  }
  const seeded = projectAppendix(ctx, `${body.join('\n').trimEnd()}\n`).text;
  fs.mkdirSync(path.dirname(ctx.storyPath), { recursive: true });
  fs.writeFileSync(ctx.storyPath, seeded, 'utf-8');
  return { created: true, text: seeded };
}

export function appendixStructureProblems(ctx, sections, viewOf) {
  const problems = [], def = appendixChapter(ctx.contract), sec = def ? sections.find(s => s.title === def.title) : null;
  const wantSubs = (def?.subsections ?? []).map(normalizeHeading);
  if (!sec || !wantSubs.length) return problems;
  for (const sub of sectionNames(viewOf(sec.title))) {
    if (!wantSubs.includes(sub.name)) problems.push(`「${def.title}·${sub.raw}」：不是合同约定的节——${def.title}的节由章节合同登记：${wantSubs.join('、')}；工程细节各有落点，叙述归正文章`);
  }
  for (const want of wantSubs) {
    const body = sectionBody(viewOf(sec.title), want);
    if (body === null) { problems.push(`「${def.title}」：缺「${want}」这一节——附录按合同逐节核，留标题并按三条出处写明已定义务、待决/外部归属或有据不适用`); continue; }
    const all = body.split(/\r?\n/).map(l => l.trim()), sdef = Object.entries(projectionOf(ctx.contract)).find(([k]) => normalizeHeading(k) === want)?.[1];
    const authored = !sdef || !sdef.reader && (!(sdef.h4 ?? []).length || (sdef.h4 ?? []).some(h => !h.reader));
    const zoned = all.some(l => l.startsWith(ZONE_BEGIN)), written = visibleLines(body).some(l => l && !l.startsWith('#'));
    if (authored ? !written && !zoned : !zoned && !hasSubstantiveProse(body)) {
      problems.push(`「${def.title}·${want}」：${authored ? '没有内容' : '没有机器区，也没有有效正文说明'}`
        + (authored ? '——这一节由作者按蓝图写，段落、表或列表都可以；本需求不涉及时写一行具体依据'
          : '——这一节由 `story-cli project` 从蓝图投影；蓝图无投影时写清本需求不涉及的具体依据，或按当前蓝图缺口写明已定部分、待定事项与影响（不能用空节、列表或裸「不涉及」前缀顶替）；业务适用性由独立审查核实'));
    }
    const h4 = (sdef?.h4 ?? []).map(h => h.title), have = all.filter(l => /^####\s/.test(l)).map(l => normalizeHeading(l.replace(/^####\s+/, '')));
    for (const name of h4.filter(n => !have.includes(n))) {
      problems.push(`「${def.title}·${want}」：下面缺「${name}」小节${have.length ? `（现在的小节是「${have.join('」「')}」）` : ''}——这一节的小节按章节合同登记的节名认：${h4.join('、')}，机器区投在同名小节下`);
    }
  }
  const dump = viewOf(sec.title).fences.find(f => f.lang && f.lang !== 'mermaid');
  if (dump) problems.push(`「${def.title}」：有 ${dump.lang} 围栏块——${def.title}按登记处判，mermaid 之外的围栏块都不收`);
  const inApp = sec.text.split(/\r?\n/).flatMap(line => imageLinks(line).images).map(i => i.target);
  if (inApp.length) problems.push(`「${def.title}」：有 ${inApp.length} 张图（${inApp.slice(0, 3).join('、')}${inApp.length > 3 ? '…' : ''}）——图放在讲它的那句话所在的章；${def.title}是查阅件，不放图`);
  return problems;
}

function zonesOnDisk(lines, problems, chapterTitle) {
  const out = new Map();
  let open = null;
  lines.forEach((line, i) => {
    if (line.startsWith(ZONE_BEGIN)) {
      const name = line.slice(ZONE_BEGIN.length).split(' · ')[0].trim();
      if (open) { problems.push(`「${chapterTitle}」第 ${i + 1} 行：又开了一个机器区（${name}），而第 ${open.start + 1} 行的（${open.name}）还没关上——机器区按起始、结束标记成对认，嵌套的里层认不成区；机器区的内容由 \`story-cli project\` 从真源投影`); return; }
      open = { name, start: i }; return;
    }
    if (line.trim() !== ZONE_END) return;
    if (!open) { problems.push(`「${chapterTitle}」第 ${i + 1} 行：结束标记前面没有起始标记——机器区按起始、结束标记成对认，孤立的结束标记指不到任何一段投影`); return; }
    if (out.has(open.name)) problems.push(`「${chapterTitle}·${open.name}」：在盘上有两段机器区——投影只认第一段，第二段不随真源更新`);
    else out.set(open.name, { start: open.start, end: i + 1 });
    open = null;
  });
  if (open) problems.push(`「${chapterTitle}·${open.name}」：机器区只有起始标记，没有结束标记——首尾两行标记是投影的定位点，缺一行整段认不出来；机器区的内容由 \`story-cli project\` 从真源投影`);
  return out;
}

function firstDiff(have, want) {
  const a = have.map(zoneLine), b = want.map(zoneLine);
  for (let i = 0; i < Math.max(a.length, b.length); i++) {
    if (i >= a.length) return { why: '少了行', at: i, have: null, want: b[i] };
    if (i >= b.length) return { why: '多了行', at: i, have: a[i], want: null };
    if (a[i] !== b[i]) return { why: '这一行不一样', at: i, have: a[i], want: b[i] };
  }
  return null;
}

const cut = s => (String(s).length > 60 ? `${String(s).slice(0, 60)}…` : String(s));

export function appendixZoneProblems(ctx, storyText) {
  const problems = [], appendix = appendixChapter(ctx.contract);
  if (!appendix) return problems;
  const span = chapterSpan(storyText, appendix.title);
  if (!span) return problems;
  const lines = storyText.slice(span.start, span.end).split(/\r?\n/), badSource = appendixSourceProblems(ctx);
  if (badSource.length) return [...problems, ...badSource];
  const onDisk = zonesOnDisk(lines, problems, appendix.title), zones = appendixZones(ctx, designSource(ctx));
  for (const z of zones) {
    const at = onDisk.get(z.zone);
    if (!z.rows.length) {
      if (at) problems.push(`「${appendix.title}·${z.zone}」：还留着机器区，而${z.source}那一节已经没有内容——机器区由 \`story-cli project\` 从真源投影，真源为空时投影删掉这一区`);
      continue;
    }
    if (!at) { problems.push(`「${appendix.title}·${z.zone}」：缺机器区——机器区由 \`story-cli project\` 从 ${z.source} 投影；机器标记之外的目的句与说明归作者，投影不碰`); continue; }
    const diff = firstDiff(zoneBody(lines, at), z.rows);
    if (diff) {
      problems.push(`「${appendix.title}·${z.zone}」的机器区与${z.source}对不上（${diff.why}${diff.at === null ? '' : `，第 ${diff.at + 1} 行`}）：`
        + `${diff.have === null ? '' : `盘上是「${cut(diff.have)}」，`}${diff.want === null ? '' : `${z.source}投出来是「${cut(diff.want)}」`}`
        + `——机器区从 ${z.source} 投影，内容以真源为准，手改会被下一次投影覆盖：改真源后运行 \`story-cli project\` 重投并全篇检查`);
    }
  }
  const known = new Set(zones.map(z => z.zone));
  for (const name of onDisk.keys()) {
    if (!known.has(name)) problems.push(`「${appendix.title}」：机器区「${name}」不在本版章节合同的投影登记里（登记的是 ${zones.map(z => z.zone).join('、')}）——旧版本的 Story 在旧版本里收口，或用本版重新 \`/story init\` 起单；手写的标记删掉，内容写在机器标记之外`);
  }
  return problems;
}

export function recheckRows(srcDir, plan, storyText) {
  const emptyCell = /^(?:[-—–]+|无)?$/;
  let analysisRaw = '';
  try { analysisRaw = fs.readFileSync(path.join(srcDir, 'init-analysis.md'), 'utf-8'); } catch { analysisRaw = ''; }
  const analysis = parseDocument(analysisRaw);
  const sec6 = analysis.headings.find(h => h.level >= 2 && h.level <= 4 && h.raw.startsWith('⑥'));
  const doubts = sec6 ? tablesWithin(analysis, sec6.at + 1, headingEnd(analysis, sec6)).flatMap((t) => {
    const col = t.header.findIndex(c => c.includes('还要核实'));
    return col < 0 ? [] : t.rows.filter(r => !emptyCell.test(r[col] ?? '')).map(r => ({ kind: '初筛疑点', where: r[0], text: r[col], hint: '讲清、回设计登记为未决，或有依据地判不适用' }));
  }) : [];
  const skel = (plan?.rechecks ?? []).map(r => ({ kind: '骨架待核', where: r.at ? `${r.chapter}·${r.at}` : r.chapter, text: r.text, hint: '在正文或当前设计里有去向' }));
  const figs = storySections(storyText).flatMap((sec) => {
    const view = parseChapter(sec.text);
    return view.fences.filter(f => DIAGRAM_LANGS.has(f.lang)).map((f) => {
      const at = view.sections.find(s => f.from > s.from && f.from < s.to);
      return { kind: '图', where: at ? `${sec.title}·${at.name}` : sec.title, text: '', hint: '图前短导读与图后图外例外在不在，图前声称覆盖的去向图里有没有' };
    });
  });
  const items = [...doubts, ...skel, ...figs];
  return [
    '回看清单（先拿有效的原材料与当前决定核关键关系：条件、行为、责任、结果、例外与未决，在受影响的位置是不是一致；核的是当前蓝图的评审投影、当前的 story.md（含附录投影区），有会议材料时还有 doc-refresh.md 与它引的原话。再用这张清单定位疑点——它帮你找问题，不是只审这几条：每一条问这句话材料里有吗、材料给的靠得住吗（拿它去撞更晚的输入、材料之间、工程事实、规约与材料自己声明的目标）；有问题回它的真源改，没问题不改，不写「已核对」）：',
    ...(items.length ? items.map((it, k) => `${k + 1}. [${it.kind}] ${it.where}${it.text ? `：${it.text}` : ''}——${it.hint}`) : ['（没有初筛疑点、骨架待核与图，这一张是空的）']),
  ];
}
