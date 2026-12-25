import { maskNonVisibleLines } from '../../../../hooks/shared/markdown-links.mjs';
import * as fs from 'node:fs';
const CLOSING = /^[ \t]*(?:`{3,}|~{3,})[ \t\r]*$/;
const CHAPTER_TAG = /^<!-- story-build:chapter ([0-9A-Za-z][\w-]*) -->\s*$/;
const NUMBER_PREFIX = /^(?:\d+(?:\.\d+)+|\d+\.)\s*/;
export const FIGURE_MARK = /^<!-- story-figure:([A-Za-z0-9][\w-]*):(begin|end)(?:\s+alt="([^"]*)")? -->$/;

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
  const visibleLines = maskNonVisibleLines(lines, fenced, { maskInlineCode: false });
  const headings = [], tables = [];
  let table = null;
  lines.forEach((line, i) => {
    if (fenced.has(i)) { table = null; return; }
    const vis = visibleLines[i];
    const t = vis.trim();
    if (!t) { table = null; return; }
    const h = /^(#{1,6})\s+(.+?)\s*$/.exec(t);
    if (h) { headings.push({ level: h[1].length, raw: h[2].trim(), name: normalizeHeading(h[2]), at: i }); table = null; return; }
    if (!t.startsWith('|')) { table = null; return; }
    if (table) { if (!isSeparatorRow(t)) table.rows.push(tableCells(t)); return; }
    if (!fenced.has(i + 1) && isSeparatorRow(visibleLines[i + 1])) { table = { header: tableCells(t), rows: [], line: i }; tables.push(table); }
  });
  return { text: String(text ?? ''), lines, visibleLines, fenced, fences, headings, tables };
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
    const [, id, side, altAttr] = m;
    if (side === 'begin') {
      if (open) problems.push(`第 ${open.from + 1} 行的${noun} ${open.id} 没有结束标记就又开了 ${id}`);
      open = { id, from: i, ...(altAttr !== undefined ? { markAlt: altAttr } : {}) };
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

function normalizeHeading(title) {
  return String(title ?? '').trim().replace(NUMBER_PREFIX, '').trim();
}

export function storySections(storyText) {
  const doc = parseDocument(storyText), h2s = doc.headings.filter(h => h.level === 2);
  return h2s.map((h, k) => {
    let chapterId = null;
    for (let j = h.at - 1; j >= 0; j -= 1) {
      const t = doc.lines[j].trim();
      if (!t) continue;
      const m = CHAPTER_TAG.exec(t);
      if (m) chapterId = m[1];
      break;
    }
    return {
      chapterId,
      title: h.name, raw: h.raw, at: h.at,
      text: doc.lines.slice(h.at + 1, h2s[k + 1]?.at ?? doc.lines.length).filter(l => !CHAPTER_TAG.test(l)).join('\n'),
    };
  });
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
  const doc = parseDocument(text);
  const masked = maskNonVisibleLines(doc.lines, doc.fenced, { maskInlineCode: true });
  masked.forEach((line, i) => {
    if (doc.fenced.has(i)) return;
    const hit = /\{\{[^}]*\}\}/.exec(line);
    if (!hit) return;
    out.push(`${at ? at(i + 1) : `${where}第 ${i + 1} 行`}：还留着模板占位符「${hit[0]}」——\`{{…}}\` 是模板留给作者写的位置，留着按没写完判`);
  });
  return out;
}

let _headingCounters = null;
function loadHeadingCounters(explicit = null) {
  if (Array.isArray(explicit)) return explicit;
  if (_headingCounters !== null) return _headingCounters;
  try {
    const raw = JSON.parse(fs.readFileSync(new URL('../../contracts/story-chapters.json', import.meta.url), 'utf8').replace(/^\uFEFF/, ''));
    _headingCounters = Array.isArray(raw?.heading_counters) ? raw.heading_counters : [];
  } catch {
    _headingCounters = [];
  }
  return _headingCounters;
}

export function slugifyHeading(text) {
  return String(text ?? '')
    .trim()
    .toLowerCase()
    .replace(/[`*_~]/g, '')
    .replace(/[^\p{L}\p{N}\s-]/gu, '')
    .replace(/\s+/g, '-')
    .replace(/^-+|-+$/g, '');
}

function stripSectionPrefix(raw, counters) {
  const s = String(raw ?? '').trim();
  // 保护自然业务数字开头（如「3种方式」「2.5%费率」「30天有效」「5G」等），仅剥离明确的层次章节编号前缀
  const unitSet = new Set([...counters, '%', '‰', '℃', '年', '月', '日', '小时', '分钟', 'ms', 'px', 'KB', 'MB', 'GB', 'G']);
  const dotted = /^(\d+(?:\.\d+)+)\s+(.+)$/.exec(s);
  if (dotted) return dotted[2].trim();
  const single = /^(\d+)\.\s+(.+)$/.exec(s);
  if (single) return single[2].trim();
  const numLead = /^(\d+(?:\.\d+)?)\s*([^\s\d.,:：、]+)/.exec(s);
  if (numLead && unitSet.has(numLead[2][0])) return s;
  return s;
}

const FIG_PREFIX_RE = /^(图\s*\d+(?:[-.\u2014]\d+)*)\s*([:：\-—]?\s*)(.*)$/;
const CAPTION_WRAP_RE = /^(\*{1,2})?(图\s*\d+(?:[-.\u2014]\d+)*\s*[:：\-—]?\s*.*?)(\1)?$/;
const IMG_LINE_RE = /^(!\[)([^\]]*)(\]\(((?:<[^>]+>|[^)\s]+))(?:\s+[^)]*)?\))(.*)$/;

function classifyStoryImageTarget(rawTarget) {
  const unwrapped = String(rawTarget ?? '').trim().replace(/^<|>$/g, '').trim();
  const clean = unwrapped.split(/[?#]/, 1)[0].replace(/\\/g, '/').replace(/^\.\//, '');
  if (!clean) return 'source';
  if (/^[a-z][a-z0-9+.-]*:/i.test(clean) || clean.startsWith('../')) return 'source';
  if (/^(?:attachments|figures\/original|assets)\//i.test(clean)) return 'source';
  if (/^(?:figures\/(?:publish|local)|story-src\/figures)\//i.test(clean)) return 'business';
  if (/^figures\//i.test(clean)) return 'business';
  return 'source';
}

/**
 * 确定性正文与业务图题编号（纯内存，零写盘，供临时预览、校验与受权更新事务复用）。
 * - 在同一 H2 章内顺序重排 H3–H6 编号；混用按同一父节下的同级兄弟判定；跳级仅报 gaps，绝不虚构空父节；
 * - 整组都没有号：三级是漏号，四到六级下面还有标题或被文内链接指到也是漏号，记 `missing_groups`；其余可能只是段内小标题，不改写，列进 `confirm` 请作者定，`changes` 里 `error` 为假的行是建议写法；
 * - 跳过所有围栏块（含 ASCII text 围栏），保护自然业务数字开头标题；
 * - 按唯一可辨旧锚点映射同步文内 `#anchor` 链接，歧义旧锚点保留不动并记入 ambiguous_links；
 * - 区分自制业务图（Mermaid 与 figures/publish、figures/local 等）与外部/来源原型图（attachments、figures/original、assets、../）；原型图保留原题注、原号与链接，不占业务图序号。
 */
export function renumberStory(storyText, options = {}) {
  const text = String(storyText ?? '');
  const eol = text.includes('\r\n') ? '\r\n' : '\n';
  const counters = loadHeadingCounters(options?.headingCounters ?? null);
  const contractChapters = Array.isArray(options?.chapters) ? options.chapters : null;
  const doc = parseDocument(text, contractChapters ?? []);
  const outLines = [...doc.lines];
  const changes = [];
  const gaps = [];
  const oldSlugCounts = new Map();
  const oldSlugTargets = new Map();
  const headingOps = [];

  for (const h of doc.headings) {
    const slug = slugifyHeading(h.raw);
    if (slug) oldSlugCounts.set(slug, (oldSlugCounts.get(slug) ?? 0) + 1);
  }

  // 1) H2 章节与 H3–H6 层级编号（单趟收集同父兄弟统计；跳级仅报 gaps 不造父节）
  let chapterNum = 0;
  let h2Ordinal = 0;
  const subCounters = [0, 0, 0, 0]; // H3..H6
  let prevDepth = 0; // 0 = at H2 (or before H2), 1 = H3, 2 = H4, 3 = H5, 4 = H6
  const chapterByLine = new Array(doc.lines.length).fill(0);

  const headingByLine = new Map(doc.headings.map(h => [h.at, h]));
  const explicitPrefixRe = /^(\d+(?:\.\d+)+|\d+\.)\s+/;
  const seenExplicitInParent = new Map();
  const siblingStats = new Map();

  for (let i = 0; i < doc.lines.length; i++) {
    const h = headingByLine.get(i);
    if (h) {
      if (h.level === 2) {
        h2Ordinal += 1;
        const mNum = /^(\d+)\.\s+/.exec(h.raw);
        let tagOrder = null;
        if (contractChapters) {
          for (let j = i - 1; j >= 0; j -= 1) {
            const prev = doc.lines[j].trim();
            if (!prev) continue;
            const tm = CHAPTER_TAG.exec(prev);
            if (tm) {
              const idx = contractChapters.findIndex(c => c?.id === tm[1]);
              if (idx >= 0) tagOrder = idx + 1;
            }
            break;
          }
        }
        chapterNum = tagOrder ?? (mNum ? Number(mNum[1]) : (contractChapters ? h2Ordinal : chapterNum + 1));
        subCounters.fill(0);
        prevDepth = 0;
      } else if (h.level >= 3 && h.level <= 6 && chapterNum > 0) {
        const depth = h.level - 2; // 1..4
        if (depth > prevDepth + 1) {
          gaps.push({
            kind: 'heading_level_skip',
            line: i + 1,
            level: h.level,
            expected_max_level: prevDepth + 3,
            heading: h.raw,
            reason: `第 ${i + 1} 行标题「${h.raw}」为 H${h.level}，缺少上级 H${prevDepth + 3} 父节（未自动虚构空父节）`,
          });
        } else {
          const parentKey = `ch${chapterNum}:${subCounters.slice(0, depth - 1).join('.') || 'root'}:H${h.level}`;
          subCounters[depth - 1] += 1;
          for (let d = depth; d < 4; d++) subCounters[d] = 0;
          prevDepth = depth;
          const cleanTitle = stripSectionPrefix(h.raw, counters);
          const hadExplicit = cleanTitle !== h.raw.trim() && explicitPrefixRe.test(h.raw.trim());
          const stat = siblingStats.get(parentKey) ?? { hasNumbered: false, hasUnnumbered: false };
          if (hadExplicit) stat.hasNumbered = true;
          else stat.hasUnnumbered = true;
          siblingStats.set(parentKey, stat);
          const rawPrefix = hadExplicit ? explicitPrefixRe.exec(h.raw.trim())[1].replace(/\.$/, '') : null;
          const dupKey = rawPrefix ? `${parentKey}:${rawPrefix}` : null;
          const isDuplicate = Boolean(dupKey && seenExplicitInParent.has(dupKey));
          if (dupKey) seenExplicitInParent.set(dupKey, i + 1);
          const prefix = [chapterNum, ...subCounters.slice(0, depth)].join('.');
          const nextRaw = `${prefix} ${cleanTitle}`;
          const nextLine = `${'#'.repeat(h.level)} ${nextRaw}`;
          // 刚登记的上一级下面有了更深的标题
          const parent = headingOps.findLast(op => op.depth < depth);
          if (parent && parent.depth === depth - 1) parent.hasChild = true;
          headingOps.push({
            line: i,
            depth,
            oldRaw: h.raw,
            newRaw: nextRaw,
            oldLine: outLines[i],
            newLine: nextLine,
            parentKey,
            hadExplicit,
            isDuplicate,
          });
        }
      }
    }
    chapterByLine[i] = chapterNum;
  }

  const linked = new Set();
  for (const text of maskNonVisibleLines(doc.lines, doc.fenced, { maskInlineCode: true })) {
    for (const m of text.matchAll(/\]\(#([^)\s]+)\)/g)) {
      try { linked.add(decodeURIComponent(m[1]).toLowerCase()); } catch { linked.add(m[1].toLowerCase()); }
    }
  }
  const missing_groups = [], confirm = [], leftAlone = new Set();
  for (const [key, stat] of siblingStats) {
    if (stat.hasNumbered) continue;
    const group = headingOps.filter(op => op.parentKey === key), lines = group.map(op => op.line + 1);
    if (group[0].depth === 1 || group.some(op => op.hasChild || linked.has(slugifyHeading(op.oldRaw)))) missing_groups.push({ lines, first: group[0].newRaw, headings: group.map(op => op.oldRaw) });
    else { leftAlone.add(key); confirm.push({ lines, headings: group.map(op => op.oldRaw), reason: '这组小标题没有编号，请确认是否为独立小节；是就给第一个写上编号再整理一次' }); }
  }

  const anchorMap = new Map();
  const ambiguousAnchors = new Set();
  for (const op of headingOps) {
    if (leftAlone.has(op.parentKey)) {
      changes.push({ line: op.line + 1, kind: 'heading', error: false, error_kind: 'unnumbered_style', before: op.oldLine, after: op.newLine });
      continue;
    }
    const errorKind = op.isDuplicate
      ? 'duplicate_number'
      : (op.hadExplicit ? 'sequence_mismatch' : (siblingStats.get(op.parentKey).hasNumbered ? 'mixed_numbering' : 'missing_group'));
    if (op.newLine !== op.oldLine) {
      outLines[op.line] = op.newLine;
      changes.push({
        line: op.line + 1,
        kind: 'heading',
        error: true,
        error_kind: errorKind,
        before: op.oldLine,
        after: op.newLine,
      });
    }
    const oldSlug = slugifyHeading(op.oldRaw);
    const newSlug = slugifyHeading(op.newRaw);
    if (oldSlug) {
      const list = oldSlugTargets.get(oldSlug) ?? [];
      list.push({ line: op.line + 1, heading: op.newRaw, anchor: newSlug });
      oldSlugTargets.set(oldSlug, list);
    }
    if (oldSlug && newSlug && oldSlug !== newSlug) {
      if ((oldSlugCounts.get(oldSlug) ?? 0) === 1) {
        anchorMap.set(oldSlug, newSlug);
      } else {
        ambiguousAnchors.add(oldSlug);
      }
    }
  }

  // 2) 自制业务图题顺序重排（可见 Mermaid 围栏与自制业务图；外部/原型图保留原题注与原号，不占业务图序号）
  const fenceStartMap = new Map(doc.fences.map(f => [f.from, f]));
  const figureSpans = [];
  for (let i = 0; i < doc.lines.length; i++) {
    const ch = chapterByLine[i];
    if (ch <= 0) continue;
    const fence = fenceStartMap.get(i);
    if (fence) {
      if (fence.lang === 'mermaid') {
        figureSpans.push({ chapter: ch, start: fence.from, end: fence.to, kind: 'mermaid', role: 'business', imgLine: null });
      }
      i = fence.to;
      continue;
    }
    if (doc.fenced.has(i)) continue;
    const visTrimmed = doc.visibleLines[i].trim();
    if (!visTrimmed) continue;
    const imgMatch = IMG_LINE_RE.exec(visTrimmed);
    if (imgMatch) {
      const role = classifyStoryImageTarget(imgMatch[4]);
      figureSpans.push({ chapter: ch, start: i, end: i, kind: 'image', role, imgLine: i });
    }
  }

  const figCountByChapter = new Map();
  const touchedCaptionLines = new Set();
  const findAdjacentCaption = (idx, dir) => {
    let cur = idx + dir;
    while (cur >= 0 && cur < outLines.length) {
      if (doc.fenced.has(cur)) return -1;
      const rawT = outLines[cur].trim();
      const visT = doc.visibleLines[cur].trim();
      if (!rawT || FIGURE_MARK.test(rawT) || !visT) { cur += dir; continue; }
      const m = CAPTION_WRAP_RE.exec(visT);
      if (m && FIG_PREFIX_RE.test(m[2])) return cur;
      return -1;
    }
    return -1;
  };

  // 先锁定所有来源/原型图的相邻原题注，避免被紧邻业务图误认领
  for (const fig of figureSpans) {
    if (fig.role !== 'source') continue;
    const after = findAdjacentCaption(fig.end, 1);
    if (after >= 0) touchedCaptionLines.add(after);
  }

  for (const fig of figureSpans) {
    if (fig.role !== 'business') continue;
    const num = (figCountByChapter.get(fig.chapter) ?? 0) + 1;
    figCountByChapter.set(fig.chapter, num);
    const label = `图 ${fig.chapter}-${num}`;

    if (fig.imgLine !== null) {
      const orig = outLines[fig.imgLine];
      const leadWs = orig.slice(0, orig.length - orig.trimStart().length);
      const m = IMG_LINE_RE.exec(orig.trim());
      if (m) {
        const pm = FIG_PREFIX_RE.exec(m[2].trim());
        if (pm) {
          const rest = pm[3].trim();
          const nextAlt = rest ? `${label} ${rest}` : label;
          const nextLine = `${leadWs}${m[1]}${nextAlt}${m[3]}${m[5]}`;
          if (nextLine !== orig) {
            outLines[fig.imgLine] = nextLine;
            changes.push({ line: fig.imgLine + 1, kind: 'figure_alt', error: true, error_kind: 'figure_numbering_mismatch', before: orig, after: nextLine });
          }
        }
      }
    }

    const capIdx = (() => {
      const after = findAdjacentCaption(fig.end, 1);
      if (after >= 0 && !touchedCaptionLines.has(after)) return after;
      const before = findAdjacentCaption(fig.start, -1);
      if (before >= 0 && !touchedCaptionLines.has(before)) return before;
      return -1;
    })();
    if (capIdx >= 0) {
      touchedCaptionLines.add(capIdx);
      const orig = outLines[capIdx];
      const leadWs = orig.slice(0, orig.length - orig.trimStart().length);
      const wm = CAPTION_WRAP_RE.exec(orig.trim());
      const pm = wm ? FIG_PREFIX_RE.exec(wm[2]) : null;
      if (wm && pm) {
        const wrap = wm[1] ?? '';
        const rest = pm[3].trim();
        const body = rest ? `${label} ${rest}` : label;
        const nextLine = `${leadWs}${wrap}${body}${wrap}`;
        if (nextLine !== orig) {
          outLines[capIdx] = nextLine;
          changes.push({ line: capIdx + 1, kind: 'figure_caption', error: true, error_kind: 'figure_numbering_mismatch', before: orig, after: nextLine });
        }
      }
    }
  }

  // 3) 仅在可见正文（排除围栏、HTML 注释与行内代码）同步唯一可辨文内锚点链接；歧义旧锚点保留不动并报告候选
  const updated_links = [];
  const ambiguous_links = [];
  if (anchorMap.size || ambiguousAnchors.size) {
    const maskedForLinks = maskNonVisibleLines(outLines, doc.fenced, { maskInlineCode: true });
    const linkRe = /(\[[^\]]*\]\(#)([^)\s]+)(\))/g;
    for (let i = 0; i < outLines.length; i++) {
      if (doc.fenced.has(i)) continue;
      const masked = maskedForLinks[i];
      if (!masked.includes('](#')) continue;
      const orig = outLines[i];
      let pos = 0;
      let rebuilt = '';
      let lineChanged = false;
      for (const m of masked.matchAll(linkRe)) {
        const start = m.index;
        const end = start + m[0].length;
        const origPrefix = orig.slice(start, start + m[1].length);
        const origAnchor = orig.slice(start + m[1].length, end - m[3].length);
        const origSuffix = orig.slice(end - m[3].length, end);
        let decodedAnchor = origAnchor;
        try { decodedAnchor = decodeURIComponent(origAnchor); } catch { /* 保留原样 */ }
        const lookup = decodedAnchor.toLowerCase();
        if (ambiguousAnchors.has(lookup)) {
          ambiguous_links.push({
            line: i + 1,
            anchor: origAnchor,
            candidates: oldSlugTargets.get(lookup) ?? [],
            reason: '存在多个同名旧标题锚点，未自动替换，请人工核对目标节',
          });
          continue;
        }
        const replacement = anchorMap.get(lookup);
        if (replacement) {
          rebuilt += orig.slice(pos, start) + origPrefix + replacement + origSuffix;
          pos = end;
          lineChanged = true;
          updated_links.push({ line: i + 1, old_anchor: origAnchor, new_anchor: replacement });
        }
      }
      if (lineChanged) {
        rebuilt += orig.slice(pos);
        outLines[i] = rebuilt;
        changes.push({ line: i + 1, kind: 'internal_link', error: true, error_kind: 'internal_link_outdated', before: orig, after: rebuilt });
      }
    }
  }

  const nextText = outLines.join(eol);
  return {
    text: nextText,
    changed: nextText !== text,
    changes,
    updated_links,
    ambiguous_links,
    gaps,
    missing_groups,
    confirm,
  };
}
