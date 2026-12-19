import { canonicalJson, isSystemRequirement, sha256Hex } from '../../../../hooks/shared/paths.mjs';
import * as fs from 'node:fs';
export function norm(s) {
  return String(s ?? '').replace(/[\s，。、；：!?！？（）()「」【】]/g, '');
}

const DIAGRAM_LANGS = new Set(['mermaid', 'plantuml', 'puml', 'dot', 'graphviz']);
const DIAGRAM_SYNTAXES = Object.fromEntries([
  ['flowchart', '流程图', 'graph'], ['sequenceDiagram', '时序图'], ['stateDiagram', '状态图', 'stateDiagram-v2'],
  ['classDiagram', '类图'], ['erDiagram', '实体关系图'], ['journey', '旅程图'], ['gantt', '甘特图'], ['mindmap', '思维导图'],
].map(([key, name, ...alias]) => [key, { name, heads: [key, ...alias] }]));

const CLOSING = /^[ \t]*(?:`{3,}|~{3,})[ \t]*$/;
const CHAPTER_TAG = /^<!-- story-build:chapter ([0-9A-Za-z][\w-]*) -->\s*$/;
const ZONE_MARK = /^<!-- story-build:(begin|end)\b/;
const NUMBER_PREFIX = /^(?:\d+(?:\.\d+)+|\d+\.)\s*/;
export const FIGURE_MARK = /^<!-- story-figure:([A-Za-z0-9][\w-]*):(begin|end) -->$/;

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

function tableCells(line) {
  return String(line ?? '').trim().replace(/^\|/, '').replace(/(?<!\\)\|$/, '').split(/(?<!\\)\|/).map(c => c.trim());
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

export function parseDocument(text, chapters = []) {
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

function zoneBody(lines, at) {
  let from = at.start + 1, to = at.end - 1;
  while (from < to && !lines[from].trim()) from += 1;
  while (to > from && !lines[to - 1].trim()) to -= 1;
  return lines.slice(from, to);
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
  const tables = doc.tables.map(t => ({ header: t.header.map(c => norm(c.replace(/[`*]/g, ''))), rows: t.rows, line: t.line }));
  return { text: doc.text, lines: doc.lines, fenced: doc.fenced, fences: doc.fences, sections, tables };
}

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
function hasDiagram(view, name = '', syntax = '', under = '') {
  const drawn = (view?.fences ?? []).filter(f => DIAGRAM_LANGS.has(f.lang)
    && (!syntax || (f.lang === 'mermaid' && (DIAGRAM_SYNTAXES[syntax]?.heads ?? []).includes(String(f.head ?? '').split(/\s/)[0]))));
  if (!name) return drawn.length > 0;
  const span = scopeSpan(view, name, under);
  return span ? drawn.some(f => f.from >= span.from && f.from < span.to) : null;
}
const ambiguousSection = (view, name) => findByName(view?.sections, name).ambiguous;

function normalizeHeading(title) {
  return String(title ?? '').trim().replace(NUMBER_PREFIX, '').trim();
}

export function storySections(storyText) {
  const doc = parseDocument(storyText), h2s = doc.headings.filter(h => h.level === 2);
  return h2s.map((h, k) => ({
    title: h.name, raw: h.raw, at: h.at,
    text: doc.lines.slice(h.at + 1, h2s[k + 1]?.at ?? doc.lines.length).filter(l => !CHAPTER_TAG.test(l)).join('\n'),
  }));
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

export function placeholderProblems(text, where = '', at = null) {
  const out = [];
  String(text ?? '').split(/\r?\n/).forEach((line, i) => {
    const hit = /\{\{[^}]*\}\}/.exec(line);
    if (!hit) return;
    out.push(`${at ? at(i + 1) : `${where}第 ${i + 1} 行`}：还留着模板占位符「${hit[0]}」——\`{{…}}\` 是模板留给作者写的位置，留着按没写完判`);
  });
  return out;
}

export function chapterStructureProblems(ch, view) {
  const problems = [], tables = ch?.structure?.tables ?? [];
  for (const want of ch?.structure?.h3 ?? []) {
    if (sectionBody(view, want.title) !== null) continue;
    const amb = ambiguousSection(view, want.title);
    problems.push(amb
      ? `「${ch.title}」：「${want.title}」同时像${amb.map(n => `「${n}」`).join('、')}这几节——必要小节按标题名认（先精确、再包含），同时包含它的有好几节时认不出是哪一节`
      : `「${ch.title}」缺「${want.title}」这一节——章节合同要这一节，按标题名认（先精确、再包含）`);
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
  return problems;
}

/** 用实际字节与有序依据标识同一版。嵌入图已经包含在正文中。 */
export function describeEdition({storyBytes, figureAssets, basisIdentity}) {
  if (!storyBytes?.length || !Array.isArray(figureAssets) || !basisIdentity || !Object.keys(basisIdentity).length)
    throw new Error('缺正文、实图列表或有效依据身份，不能认定版次');
  const digest = value => sha256Hex(canonicalJson(value));
  const figures = figureAssets.map(({id, path, bytes, sha256, view_sha256}) => {
    const hash = bytes?.length ? sha256Hex(bytes) : sha256;
    if (!id || !path || !/^[a-f0-9]{64}$/.test(hash)) throw new Error('图源缺件或摘要无效 ' + path);
    return {id, path, sha256:hash, ...(view_sha256 ? {view_sha256} : {})};
  }).sort((a,b) => a.path.localeCompare(b.path) || a.id.localeCompare(b.id));
  const edition = {story_sha256:sha256Hex(storyBytes), figures_digest:digest(figures), basis_digest:digest(basisIdentity)};
  return {...edition, figures, edition_id:digest(edition)};
}

/** 仅供原请求确认后的意图调用，绝不由文件是否存在反推委托。 */
export function decideStory(originalId, scale, intent) {
  if (typeof originalId!=='string' || !/^[A-Za-z0-9][A-Za-z0-9_.-]*$/.test(originalId) || !['micro','small','medium','complex'].includes(scale)
      || !['unspecified','local_story','archive','exclude','write'].includes(intent))
    return {status:'missing_input'};
  const answer = {escalate_scale:false};
  if (intent === 'archive') return {...answer,should_write:false,route:'standalone_archive'};
  if (intent === 'local_story') return {...answer,should_write:true,stop_at:'local_story'};
  const required = isSystemRequirement(originalId) || ['medium','complex'].includes(scale);
  if (intent === 'exclude' && required) return {status:'conflict'};
  if (required || intent === 'write') return {...answer,should_write:true};
  return {...answer,should_write:false,reason:'scale_exempt'};
}
