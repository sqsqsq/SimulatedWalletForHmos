import * as fs from 'node:fs';
import * as path from 'node:path';
import { resolveAuthorizedPath } from '../../../../hooks/shared/paths.mjs';
import { parseDocument, storySections, placeholderProblems, pendingChapters } from './story-doc.mjs';
import { validateDraftFigureSources, validateDraftFigureSourcesInMemory } from './figures.mjs';
import { sha256Hex } from '../../../../hooks/shared/paths.mjs';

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

function decodeLinkPath(rawTarget) {
  const clean = String(rawTarget ?? '').trim();
  if (!clean || /^(?:https?:|data:|mailto:|#)/i.test(clean)) return { external: true, path: null };
  const filePart = clean.split(/[?#]/, 1)[0];
  if (!filePart) return { external: true, path: null };
  try {
    return { external: false, path: decodeURIComponent(filePart) };
  } catch {
    return { external: false, path: null, invalid: true };
  }
}

/**
 * 纯内存正文结构、编号、图文链接与图源一致性核对（零工作区读盘）。
 * 仅供受管临时自查等只读显式输入场景使用；未传入的引用文件明确记入 unverified_not_in_input。
 */
export function checkStoryInMemory({
  storyText,
  storyPath = 'AR/story.md',
  chapters = null,
  providedFiles = new Map(),
  applicableIds = [],
  editorSources = [],
}) {
  const contractChapters = Array.isArray(chapters)
    ? chapters
    : JSON.parse(fs.readFileSync(new URL('../../contracts/story-chapters.json', import.meta.url), 'utf8')).chapters;
  const normStoryPath = String(storyPath || 'AR/story.md').replace(/\\/g, '/').replace(/^\/+/, '');
  const storyDir = path.posix.dirname(normStoryPath);
  const doc = parseDocument(String(storyText ?? ''), contractChapters);
  const linkProblems = [];
  const checkedLinks = [];
  const unverified = [];
  const seenUnverified = new Set();
  const addUnverified = (entry) => {
    const key = `${entry.kind}:${entry.resolved ?? entry.path}:${entry.target ?? ''}`;
    if (seenUnverified.has(key)) return;
    seenUnverified.add(key);
    unverified.push(entry);
  };

  doc.lines.forEach((line, i) => {
    if (doc.fenced.has(i)) return;
    const parsedLine = markdownLinks(line);
    for (const bad of parsedLine.bad) {
      linkProblems.push(`第 ${i + 1} 行${bad.text.startsWith('!') ? '图片' : ''}引用损坏：${bad.text}`);
    }
    for (const link of parsedLine.links) {
      const dec = decodeLinkPath(link.target);
      if (dec.external) continue;
      if (dec.invalid || !dec.path) {
        linkProblems.push(`第 ${i + 1} 行引用路径无法解码：${link.target}`);
        continue;
      }
      if (path.isAbsolute(dec.path) || /^[A-Za-z]:/.test(dec.path)) {
        linkProblems.push(`第 ${i + 1} 行引用必须为相对路径：${link.target}`);
        continue;
      }
      const joined = storyDir && storyDir !== '.'
        ? path.posix.normalize(`${storyDir}/${dec.path.replace(/\\/g, '/')}`)
        : path.posix.normalize(dec.path.replace(/\\/g, '/'));
      if (!joined || joined === '..' || joined.startsWith('../')) {
        linkProblems.push(`第 ${i + 1} 行引用越出工程根目录：${link.target}`);
        continue;
      }
      if (providedFiles.has(joined)) {
        const bytes = providedFiles.get(joined);
        const buf = Buffer.isBuffer(bytes) ? bytes : Buffer.from(String(bytes ?? ''), 'utf8');
        if (!buf.length) {
          linkProblems.push(`第 ${i + 1} 行引用文件为空：${link.target}（${joined}）`);
        } else {
          checkedLinks.push({
            kind: link.image ? 'image' : 'material',
            line: i + 1,
            target: link.target,
            resolved: joined,
            sha256: sha256Hex(buf),
            ok: true,
          });
        }
      } else {
        addUnverified({
          kind: link.image ? 'image' : 'material',
          line: i + 1,
          target: link.target,
          resolved: joined,
          status: 'unverified_not_in_input',
        });
      }
    }
  });

  const figCheck = validateDraftFigureSourcesInMemory(doc.text, providedFiles, editorSources, storyDir);
  for (const item of figCheck.unverified_not_in_input) addUnverified(item);

  const core = storyCheck(doc, contractChapters, [], applicableIds);
  const allProblems = [...core.problems];
  for (const p of [...linkProblems, ...figCheck.problems]) {
    if (!allProblems.includes(p)) allProblems.push(p);
  }
  return {
    ok: !allProblems.length,
    structure_ok: !allProblems.length,
    problems: allProblems,
    checked_links: checkedLinks,
    unverified_not_in_input: unverified,
    acceptance_checked: applicableIds.length > 0,
    acceptance_gap: applicableIds.length === 0 ? '未提供本单正式验收编号集合，结构检查不自建验收分母' : null,
  };
}

export function checkFile(paths, applicableIds, display) {
  const contract = JSON.parse(fs.readFileSync(new URL('../../contracts/story-chapters.json', import.meta.url), 'utf8'));
  const doc = parseDocument(fs.readFileSync(paths.storyPath, 'utf8'), contract.chapters);
  const images = [];
  const materialLinks = [];
  doc.lines.forEach((line, i) => {
    if (doc.fenced.has(i)) return;
    const links = markdownLinks(line);
    for (const bad of links.bad) {
      images.push({ problem: '第 ' + (i + 1) + (bad.text.startsWith('!') ? ' 行图片引用损坏：' : ' 行链接引用损坏：') + bad.text });
    }
    for (const link of links.links) {
      const dec = decodeLinkPath(link.target);
      if (dec.external) continue;
      if (dec.invalid || !dec.path) {
        images.push({ problem: `第 ${i + 1} 行引用路径无效：${link.target}` });
        continue;
      }
      if (path.isAbsolute(dec.path) || /^[A-Za-z]:/.test(dec.path)) {
        images.push({ problem: `第 ${i + 1} 行引用不得使用绝对路径：${link.target}` });
        continue;
      }
      const abs = path.resolve(path.dirname(paths.storyPath), dec.path);
      let authorizedAbs = null;
      try {
        authorizedAbs = resolveAuthorizedPath(paths.root, [paths.root], abs);
      } catch (err) {
        images.push({ problem: `第 ${i + 1} 行引用越出工程根目录：${link.target}（${err?.message ?? err}）` });
        continue;
      }
      const stat = fs.statSync(authorizedAbs, { throwIfNoEntry: false });
      const ok = Boolean(stat && stat.isFile() && stat.size > 0);
      if (link.image) {
        images.push({ path: link.target, ok });
      } else {
        if (!ok) {
          images.push({ path: link.target, ok: false, problem: `第 ${i + 1} 行普通材料链接不可达或为空：${link.target}` });
        } else {
          materialLinks.push({
            line: i + 1,
            target: link.target,
            resolved: path.relative(paths.root, authorizedAbs).split(path.sep).join('/'),
            sha256: sha256Hex(fs.readFileSync(authorizedAbs)),
          });
        }
      }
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
    checked_material_links: materialLinks,
    review_verified: false, review_status: 'unobserved_local_check', decide_story: 'not_provided',
    visual_review: '仅核结构与本地引用，图面未实看' };
}
