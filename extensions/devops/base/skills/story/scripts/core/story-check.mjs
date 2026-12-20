import * as fs from 'node:fs';
import * as path from 'node:path';
import { resolveAuthorizedPath } from '../../../../hooks/shared/paths.mjs';
import { parseDocument, storySections, placeholderProblems, pendingChapters } from './story-doc.mjs';
import { validateDraftFigureSources } from './figures.mjs';

export function markdownLinks(line) {
  const s = String(line ?? ''), links = [], bad = [];
  let i = 0;
  while ((i = s.indexOf('](', i)) >= 0) {
    const open = s.lastIndexOf('[', i);
    let j = i + 2, target = null;
    if (s[j] === '<') {
      const close = s.indexOf('>', j);
      if (close > j && s[close + 1] === ')') { target = s.slice(j + 1, close); j = close + 2; }
    } else {
      let depth = 0, k = j;
      for (; k < s.length; k++) {
        const c = s[k];
        if (c === '\\') { k++; continue; }
        if (/\s/.test(c)) break;
        if (c === '(') depth++;
        else if (c === ')') { if (!depth) break; depth--; }
      }
      if (s[k] === ')' && k > j) { target = s.slice(j, k); j = k + 1; }
    }
    const from = open >= 0 && s[open - 1] === '!' ? open - 1 : Math.max(open, 0);
    if (target === null) { bad.push({ start: from, text: s.slice(from, i + 30) }); i += 2; continue; }
    links.push({ start: from, end: j, text: s.slice(open + 1, i), target: target.replace(/\\([|()])/g, '$1'), image: s[from] === '!' });
    i = j;
  }
  return { links, bad };
}

export function imageLinks(line) {
  const { links, bad } = markdownLinks(line);
  const decoded = t => { try { return decodeURIComponent(t.split(/[?#]/)[0]) || null; } catch { return null; } };
  const images = links.filter(l => l.image).map(l => ({
    alt: l.text, target: l.target, external: /^(https?:|data:)/i.test(l.target), path: decoded(l.target),
  }));
  return { images, bad: bad.filter(b => b.text.startsWith('!')) };
}

export function markdownTarget(file) {
  const s = String(file ?? '').replace(/[%#?<>]/g, c => `%${c.charCodeAt(0).toString(16).toUpperCase()}`);
  return /[\s()]/.test(s) ? `<${s}>` : s;
}

function escapeRegex(s) {
  return String(s).replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
}

function visibleAcceptanceText(sectionText) {
  const doc = parseDocument(sectionText ?? '');
  const unfenced = doc.lines.filter((_, i) => !doc.fenced.has(i)).join('\n');
  // 去掉 HTML 注释中的不可见文本，仅在读者可见的正文内容中核对验收编号
  return unfenced.replace(/<!--[\s\S]*?-->/g, '');
}

function acceptanceSectionContainsId(sectionText, id) {
  const visible = visibleAcceptanceText(sectionText);
  const pattern = new RegExp(`(?<![A-Za-z0-9_-])${escapeRegex(id)}(?![A-Za-z0-9_-])`);
  return pattern.test(visible);
}

function storyCheck(document, chapters, assets = [], applicableIds = []) {
  const parsed = typeof document === 'string' ? parseDocument(document) : document;
  const sections = storySections(parsed.text);
  if (!Array.isArray(applicableIds) || applicableIds.some(id => typeof id !== 'string' || !id.trim())) throw new Error('验收编号须来自本单有效依据');
  const problems = placeholderProblems(parsed.text);
  const seenTags = new Set();
  const matchedChapters = new Map();
  // 按合同十章顺位逐一消费各节：有章标则核对是否与本位一致且不重复，缺章标按顺位绑定，不复用同一节填多个章
  for (const [index, chapter] of chapters.entries()) {
    const section = sections[index] ?? null;
    if (!section) {
      problems.push(`第 ${index + 1} 章（${chapter.title}）缺失`);
      continue;
    }
    if (section.chapterId) {
      if (seenTags.has(section.chapterId)) {
        problems.push(`章节标记重复：${section.chapterId}`);
      }
      seenTags.add(section.chapterId);
      if (section.chapterId !== chapter.id) {
        problems.push(`第 ${index + 1} 章顺位应为 ${chapter.id}（${chapter.title}），但实际标记为 ${section.chapterId}`);
      }
    }
    matchedChapters.set(chapter.id, section);
    if (!section.text.replace(/<!--[\s\S]*?-->/g, '').trim()) {
      problems.push(`${chapter.title}（${section.title}）缺少正文`);
    }
  }
  if (sections.length !== chapters.length) problems.push(`章节数量与合同不符（期望 ${chapters.length} 章，读到 ${sections.length} 章）`);
  for (const title of pendingChapters(parsed.text)) problems.push('尚未写完：' + title);
  for (const fence of parsed.fences) if (!fence.closed) problems.push('未闭合的围栏，第 ' + (fence.from + 1) + ' 行');
  for (const asset of assets) if (!asset.ok) problems.push(asset.problem || '图片不可读：' + asset.path);
  const accDef = chapters.find(c => c.acceptance === true);
  const acceptance = accDef ? matchedChapters.get(accDef.id) ?? null : null;
  for (const id of applicableIds) {
    if (!acceptance || !acceptanceSectionContainsId(acceptance.text, id)) {
      problems.push('验收未列正式编号 ' + id);
    }
  }
  return { ok: !problems.length, structure_ok: !problems.length, problems };
}

export function checkFile(paths, applicableIds, display) {
  const contract = JSON.parse(fs.readFileSync(new URL('../../contracts/story-chapters.json', import.meta.url), 'utf8'));
  const doc = parseDocument(fs.readFileSync(paths.storyPath, 'utf8'), contract.chapters);
  const images = [];
  doc.lines.forEach((line, i) => {
    if (doc.fenced.has(i)) return;
    const links = imageLinks(line);
    for (const bad of links.bad) images.push({ problem: '第 ' + (i + 1) + ' 行图片引用损坏：' + bad.text });
    for (const img of links.images) {
      const abs = img.path && path.resolve(path.dirname(paths.storyPath), img.path);
      const stat = abs && !img.external && fs.statSync(resolveAuthorizedPath(paths.root,[paths.root],abs), {throwIfNoEntry:false});
      images.push({path: img.target, ok: !!stat && stat.isFile() && stat.size > 0});
    }
  });
  const structure = display(paths.featureRoot,doc.text);
  for (const problem of structure.problems) images.push({problem});
  const figureCheck = validateDraftFigureSources(paths.featureRoot, doc.text);
  for (const problem of figureCheck.problems) {
    if (!images.some(it => it.problem === problem)) images.push({ problem });
  }
  const result = storyCheck(structure.text===doc.text ? doc : parseDocument(structure.text,contract.chapters),
    contract.chapters, images, applicableIds);
  return { ...result, feature: paths.feature, acceptance_checked: applicableIds.length > 0,
    acceptance_gap: applicableIds.length === 0 ? '未提供本单正式验收编号集合，结构检查不自建验收分母' : null,
    review_verified: false, review_status: 'unobserved_local_check', decide_story: 'not_provided',
    visual_review: '仅核结构与本地引用，图面未实看' };
}
