import * as fs from 'node:fs';
import * as path from 'node:path';
import { resolveAuthorizedPath, sha256Hex } from '../../../../hooks/shared/paths.mjs';
import { markdownLinks, markdownTarget, maskNonVisibleLines } from '../../../../hooks/shared/markdown-links.mjs';
import { parseDocument, storySections, placeholderProblems, pendingChapters } from './story-doc.mjs';
import { validateDraftFigureSources, validateDraftFigureSourcesInMemory } from './figures.mjs';

const normPosix = p => String(p ?? '').replace(/\\/g, '/').replace(/^\/+|\/+$/g, '');
const comparablePath = p => (process.platform === 'win32' ? p.toLowerCase() : p);
const withinPosixDir = (fileRel, dirRel) => {
  const f = comparablePath(normPosix(fileRel));
  const d = comparablePath(normPosix(dirRel));
  if (!d || d === '.') return Boolean(f && !f.startsWith('..'));
  return f === d || f.startsWith(`${d}/`);
};

function shortHexSha(sha) {
  const clean = String(sha ?? '').replace(/^sha256:/i, '').trim().toLowerCase();
  return /^[0-9a-f]{64}$/.test(clean) ? clean : '';
}

function textMentionsSha(text, sha) {
  const clean = String(sha ?? '').replace(/^sha256:/i, '').trim().toLowerCase();
  return Boolean(clean.length >= 12 && String(text ?? '').toLowerCase().includes(clean.slice(0, 12)));
}

function extractSvgReferences(raw) {
  const refs = [];
  for (const m of raw.matchAll(/\b(?:xlink:)?href\s*=\s*["']([^"']+)["']/gi)) refs.push(m[1].trim());
  for (const m of raw.matchAll(/<image\b[^>]*\bsrc\s*=\s*["']([^"']+)["']/gi)) refs.push(m[1].trim());
  for (const m of raw.matchAll(/url\(\s*["']?([^"')]+?)["']?\s*\)/gi)) refs.push(m[1].trim());
  for (const m of raw.matchAll(/@import\s+(?:url\(\s*)?["']([^"']+)["']/gi)) refs.push(m[1].trim());
  return refs.filter(Boolean);
}

/**
 * 纯内存 SVG 结构、安全与交付范围引用校验（零外部子进程）：
 * - 允许片内 `#fragment`、合法白名单位图 `data:image/(png|jpeg|jpg|webp|gif);base64,` 与交付范围内声明的同版相对资源；
 * - 硬拒 `<script>`、`on*` 事件、`javascript:`、`data:image/svg+xml`、外链与越界引用。
 */
export function checkSvgInMemory(relPath, text, { storyDir = '', providedFiles = null } = {}) {
  const problems = [];
  const raw = String(text ?? '');
  if (!/<svg\b/i.test(raw)) {
    problems.push(`SVG 资源 ${relPath} 缺少 <svg> 根元素`);
    return problems;
  }
  if (!/xmlns\s*=\s*["']http:\/\/www\.w3\.org\/2000\/svg["']/i.test(raw)) {
    problems.push(`SVG 资源 ${relPath} 缺少标准 SVG 命名空间声明`);
  }
  const vb = /\bviewBox\s*=\s*["']([^"']+)["']/i.exec(raw);
  if (!vb) {
    problems.push(`SVG 资源 ${relPath} 缺少 viewBox 属性`);
  } else {
    const nums = vb[1].trim().split(/[\s,]+/).map(Number);
    if (nums.length !== 4 || nums.some(n => !Number.isFinite(n)) || nums[2] <= 0 || nums[3] <= 0) {
      problems.push(`SVG 资源 ${relPath} 的 viewBox 宽高须为正数`);
    }
  }
  const hasForbiddenElement = /<(?:[a-z_][\w.-]*:)?(?:script|foreignobject|iframe|object|embed)\b/i.test(raw);
  const openTags = raw.match(/<[^!?/][^>]*>/g) ?? [];
  const hasEventAttr = openTags.some(tag => /\s(?:[a-z_][\w.-]*:)?on[a-z]{2,}\s*=/i.test(tag));
  const hasJsSchemeInTag = openTags.some(tag => /\bjavascript\s*:/i.test(tag));
  const styleBlocks = raw.match(/<(?:[a-z_][\w.-]*:)?style\b[^>]*>[\s\S]*?<\/(?:[a-z_][\w.-]*:)?style>/gi) ?? [];
  const hasJsSchemeInStyle = styleBlocks.some(block => /\bjavascript\s*:/i.test(block));
  if (hasForbiddenElement || hasEventAttr || hasJsSchemeInTag || hasJsSchemeInStyle) {
    problems.push(`SVG 资源 ${relPath} 含有禁止的脚本、嵌入容器或事件处理器`);
  }

  const svgDir = path.posix.dirname(normPosix(relPath));
  const seenRefs = new Set();
  for (const ref of extractSvgReferences(raw)) {
    if (seenRefs.has(ref)) continue;
    seenRefs.add(ref);
    if (ref.startsWith('#')) continue;
    if (/^(?:https?:|ftp:|file:|\/\/)/i.test(ref)) {
      problems.push(`SVG 资源 ${relPath} 含有禁止的外部网络或协议引用：${ref}`);
      continue;
    }
    if (/^javascript:/i.test(ref)) {
      problems.push(`SVG 资源 ${relPath} 含有禁止的脚本引用：${ref}`);
      continue;
    }
    if (/^data:/i.test(ref)) {
      if (/^data:\s*image\/(?:png|jpeg|jpg|webp|gif);base64,/i.test(ref)) continue;
      problems.push(`SVG 资源 ${relPath} 含有不受支持的 data URI 引用`);
      continue;
    }
    const filePart = ref.split(/[?#]/, 1)[0];
    let decoded;
    try {
      decoded = decodeURIComponent(filePart);
    } catch {
      problems.push(`SVG 资源 ${relPath} 引用路径无法解码：${ref}`);
      continue;
    }
    if (!decoded || decoded.startsWith('/') || /^[A-Za-z]:/.test(decoded)) {
      problems.push(`SVG 资源 ${relPath} 外部依赖必须为交付范围内相对路径：${ref}`);
      continue;
    }
    const joined = normPosix(path.posix.normalize(svgDir && svgDir !== '.' ? `${svgDir}/${decoded}` : decoded));
    if (!joined || joined === '..' || joined.startsWith('../') || (storyDir && !withinPosixDir(joined, storyDir))) {
      problems.push(`SVG 资源 ${relPath} 引用了越出当前交付范围（${storyDir || 'AR'}）的资源：${ref}（解析为 ${joined}）`);
      continue;
    }
    if (providedFiles && !providedFiles.has(joined)) {
      problems.push(`SVG 资源 ${relPath} 引用的相对依赖未随本次交付声明或不可读：${ref}（${joined}）`);
    }
  }
  return problems;
}

/**
 * 纯内存派生已签物化材料组、签入材料图与出版来源的定位及正文/附录去向账本（零工作区读盘）。
 * 供 story-tool.mjs 与 story-validate.mjs 共用。
 */
export function deriveMaterialLedger({
  storyPath = 'AR/story.md',
  storyText = null,
  materializations = [],
  requests = [],
  providedFiles = new Map(),
} = {}) {
  const normStory = normPosix(storyPath || 'AR/story.md');
  const storyDir = path.posix.dirname(normStory);
  const byComp = new Map();
  for (const [k, v] of providedFiles.entries()) {
    const nk = normPosix(k);
    const buf = Buffer.isBuffer(v) ? v : Buffer.from(String(v ?? ''), 'utf8');
    byComp.set(comparablePath(nk), { rel: nk, bytes: buf, sha256: sha256Hex(buf) });
  }
  const relLink = (targetRel) => {
    const clean = normPosix(String(targetRel ?? '').split('#', 1)[0]);
    if (!clean) return '';
    const r = path.posix.relative(storyDir || '.', clean);
    return markdownTarget(r || path.posix.basename(clean));
  };
  const statusOf = (p) => {
    const clean = normPosix(String(p ?? '').split('#', 1)[0]);
    const hit = clean ? byComp.get(comparablePath(clean)) : null;
    return hit
      ? { path: clean, verified_in_input: true, sha256: hit.sha256, rel_link: relLink(clean), status: `verified_in_input (${hit.sha256.slice(0, 12)})` }
      : { path: clean, verified_in_input: false, sha256: null, rel_link: null, status: 'unverified_not_in_input' };
  };

  let storyRefs = null;
  if (storyText !== null) {
    const doc = parseDocument(String(storyText));
    const sections = storySections(doc.text);
    const appendix = sections.find(s => s.chapterId === '10-appendix') ?? (sections.length === 10 ? sections[9] : null);
    const collect = (rawText) => {
      const sub = parseDocument(String(rawText ?? ''));
      const masked = maskNonVisibleLines(sub.lines, sub.fenced, { maskInlineCode: true });
      const all = new Set();
      const linkedShas = new Set();
      for (let i = 0; i < masked.length; i++) {
        if (sub.fenced.has(i)) continue;
        for (const link of markdownLinks(masked[i]).links) {
          const dec = decodeLinkPath(link.target);
          if (dec.external || dec.invalid || !dec.path || path.isAbsolute(dec.path) || /^[A-Za-z]:/.test(dec.path)) continue;
          const resolved = normPosix(storyDir && storyDir !== '.'
            ? path.posix.normalize(`${storyDir}/${dec.path.replace(/\\/g, '/')}`)
            : path.posix.normalize(dec.path.replace(/\\/g, '/')));
          if (!resolved || resolved === '..' || resolved.startsWith('../')) continue;
          const ck = comparablePath(resolved);
          all.add(ck);
          const provided = byComp.get(ck);
          if (provided) linkedShas.add(provided.sha256);
        }
      }
      const plain = maskNonVisibleLines(sub.lines, sub.fenced, { maskInlineCode: false }).join('\n');
      return { all, linkedShas, plain };
    };
    storyRefs = {
      full: collect(doc.text),
      appendix: appendix ? collect(appendix.text) : { all: new Set(), linkedShas: new Set(), plain: '' },
    };
  }

  const groupsMap = new Map();
  const images = [];
  const seenImages = new Set();
  const pushImage = (img, originGroup, sourceManifestRel) => {
    const clean = normPosix(String(img?.path ?? '').split('#', 1)[0]);
    if (!clean) return;
    const rawSha = img?.sha256 ? String(img.sha256) : '';
    const key = `${comparablePath(clean)}|${rawSha}`;
    if (seenImages.has(key)) return;
    seenImages.add(key);
    const st = statusOf(clean);
    const effSha = rawSha || st.sha256 || null;
    const hexSha = shortHexSha(effSha);
    const entry = {
      source: String(img?.source ?? path.posix.basename(clean)),
      path: clean,
      sha256: effSha,
      has_definite_identity: Boolean(clean && hexSha),
      origin_group: originGroup,
      source_manifest_rel: sourceManifestRel || null,
      verified_in_input: st.verified_in_input,
      rel_link: st.rel_link,
      status: st.status,
    };
    if (storyRefs) {
      const byExactPath = storyRefs.full.all.has(comparablePath(clean));
      const byExactCopySha = Boolean(hexSha && storyRefs.full.linkedShas.has(hexSha));
      const refInStory = byExactPath || byExactCopySha;
      const inAppendix = storyRefs.appendix.all.has(comparablePath(clean))
        || storyRefs.appendix.plain.includes(clean)
        || textMentionsSha(storyRefs.appendix.plain, effSha);
      entry.referenced_in_story = refInStory;
      entry.appendix_noted = inAppendix;
      entry.disposition = refInStory ? 'referenced_in_story' : (inAppendix ? 'appendix_noted' : 'pending_disposition');
    }
    images.push(entry);
  };

  for (const mEntry of materializations) {
    const mat = mEntry?.doc;
    if (!mat || !Array.isArray(mat.items)) continue;
    for (const it of mat.items) {
      const orig = it?.origin ?? {};
      const ref = normPosix(String(it?.source_ref ?? ''));
      const originName = String(orig.name ?? (ref ? path.posix.basename(ref) : it?.item_id ?? ''));
      const originSha = String(orig.sha256 ?? it?.source_sha256 ?? '');
      const gKey = `${originName}|${originSha}`;
      const grp = groupsMap.get(gKey) ?? {
        origin_name: originName,
        origin_sha256: originSha || null,
        source_manifest_rel: mEntry.rel || null,
        revisions: [],
        total_parts: orig.total_parts ? Number(orig.total_parts) : null,
        received_parts: [],
        missing_parts: [],
        readable_refs: [],
        images: [],
      };
      if (it?.source_revision && !grp.revisions.includes(String(it.source_revision))) {
        grp.revisions.push(String(it.source_revision));
      }
      if (ref) {
        const st = statusOf(ref);
        grp.readable_refs.push({
          item_id: String(it?.item_id ?? ''),
          part: orig.part ? Number(orig.part) : null,
          source_sha256: it?.source_sha256 ? String(it.source_sha256) : st.sha256,
          ...st,
        });
        if (orig.part && orig.total_parts) {
          if (st.verified_in_input) grp.received_parts.push(Number(orig.part));
          else grp.missing_parts.push(Number(orig.part));
        }
      }
      for (const img of orig.images ?? []) {
        pushImage(img, originName, mEntry.rel);
        if (img?.path) grp.images.push(normPosix(img.path));
      }
      groupsMap.set(gKey, grp);
    }
    for (const img of Array.isArray(mat.standalone_images) ? mat.standalone_images : []) {
      pushImage(img, 'standalone_images', mEntry.rel);
    }
  }

  const publicationSources = [];
  for (const rEntry of requests) {
    const req = rEntry?.doc;
    for (const ps of req?.external_source?.publication_sources ?? []) {
      const rawPath = typeof ps === 'string' ? ps : ps?.path;
      const clean = normPosix(String(rawPath ?? '').split('#', 1)[0]);
      if (!clean) continue;
      const st = statusOf(clean);
      const sha = (typeof ps === 'object' && ps?.sha256) ? String(ps.sha256) : st.sha256;
      const item = { path: clean, sha256: sha, verified_in_input: st.verified_in_input, rel_link: st.rel_link, status: st.status };
      if (storyRefs) {
        const hexSha = shortHexSha(sha);
        item.referenced_in_story = storyRefs.full.all.has(comparablePath(clean)) || Boolean(hexSha && storyRefs.full.linkedShas.has(hexSha));
        item.appendix_noted = storyRefs.appendix.all.has(comparablePath(clean))
          || storyRefs.appendix.plain.includes(clean)
          || textMentionsSha(storyRefs.appendix.plain, sha);
      }
      publicationSources.push(item);
      if (/\.(?:png|jpe?g|webp|gif|bmp|svg)$/i.test(clean)) {
        pushImage({ source: path.posix.basename(clean), path: clean, sha256: sha }, 'publication_sources', rEntry.rel);
      }
    }
  }

  const groups = [...groupsMap.values()].map((grp) => {
    const out = {
      ...grp,
      tail_missing: Boolean(grp.total_parts && grp.missing_parts.includes(grp.total_parts)),
    };
    if (storyRefs) {
      const linked = grp.readable_refs.some(r => storyRefs.appendix.all.has(comparablePath(r.path)));
      const mentionedWithSha = Boolean(
        grp.origin_name && storyRefs.appendix.plain.includes(grp.origin_name)
        && (textMentionsSha(storyRefs.appendix.plain, grp.origin_sha256)
          || grp.readable_refs.some(r => textMentionsSha(storyRefs.appendix.plain, r.source_sha256))),
      );
      out.appendix_linked = linked;
      out.appendix_accounted = linked || mentionedWithSha;
    }
    return out;
  });

  return {
    groups,
    images,
    publication_sources: publicationSources,
    unaccounted_groups: storyRefs ? groups.filter(g => !g.appendix_accounted).map(g => g.origin_name) : [],
    unaccounted_images: storyRefs ? images.filter(img => img.disposition === 'pending_disposition').map(img => img.path) : [],
  };
}

function escapeRegex(s) {
  return String(s).replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
}

function visibleAcceptanceText(sectionText) {
  const doc = parseDocument(sectionText ?? '');
  return maskNonVisibleLines(doc.lines, doc.fenced, { maskInlineCode: false }).join('\n');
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

  const visibleForLinks = maskNonVisibleLines(doc.lines, doc.fenced, { maskInlineCode: true });
  visibleForLinks.forEach((line, i) => {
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
  const visibleForLinks = maskNonVisibleLines(doc.lines, doc.fenced, { maskInlineCode: true });
  visibleForLinks.forEach((line, i) => {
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
