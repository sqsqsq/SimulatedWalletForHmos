/** 稿件的唯一解析与检查。`describeStory()` 只看传入的字节，读盘只发生在 `storyReader()`。 */
import * as fs from 'node:fs';
import * as path from 'node:path';
import { relDisplay, readJsonOrNull, resolveAuthorizedPath, sha256Hex } from '../../../../hooks/shared/paths.mjs';
import { markdownLinks, maskNonVisibleLines } from '../../../../hooks/shared/markdown-links.mjs';
import { parseDocument, storySections, placeholderProblems, pendingChapters, renumberStory, slugifyHeading } from './story-doc.mjs';
import { badBlock, checkSvgText, diagramType, displayRequirements, figureBlocks, figureDrift, formalFigures, sameDiagram, svgBinding } from './figures.mjs';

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

/** 十章结构、待写内容、围栏和验收编号。返回问题清单。 */
function storyCheck(parsed, chapters, applicableIds) {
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
  const accDef = chapters.find(c => c.acceptance === true);
  const acceptance = accDef ? matchedChapters.get(accDef.id) ?? null : null;
  for (const id of applicableIds) {
    if (!acceptance || !acceptanceSectionContainsId(acceptance.text, id)) {
      problems.push('验收未列正式编号 ' + id);
    }
  }
  return problems;
}

const filePart = ref => String(ref ?? '').split('#', 1)[0].replace(/\\/g, '/');
const refPath = x => filePart(typeof x === 'string' ? x : x?.path);
const isSvg = p => /\.svg$/i.test(p);
const isBitmap = p => /\.(?:png|jpe?g|webp|gif|bmp)$/i.test(p);
const stem = p => path.posix.parse(p.includes('#') ? p.split('#')[1] : p).name.toLowerCase();
const within = (file, dir) => file.toLowerCase().startsWith(`${dir.toLowerCase()}/`);

/** 正文里看得见的本地链接。`path` 是换算后的工程相对路径，写坏的链接只带 `problem`。外部网址和文内锚点不列。 */
function localLinks(doc, storyDir) {
  const out = [];
  maskNonVisibleLines(doc.lines, doc.fenced, { maskInlineCode: true }).forEach((text, i) => {
    const line = i + 1, { links, bad } = markdownLinks(text);
    for (const b of bad) out.push({ line, problem: `第 ${line} 行${b.text.startsWith('!') ? '图片' : '链接'}引用损坏：${b.text}` });
    for (const { target, image, text: label } of links) {
      const [clean, hash] = target.trim().split(/(?=#)/), at = { line, target, image, label };
      if (!clean || clean.startsWith('#') || /^(?:https?:|data:|mailto:)/i.test(clean)) continue;
      let local = null;
      try { local = decodeURIComponent(clean.split('?', 1)[0]).replace(/\\/g, '/'); } catch { /* 下面统一报 */ }
      if (!local) { out.push({ ...at, problem: `第 ${line} 行引用路径无法解码：${target}` }); continue; }
      if (local.startsWith('/') || /^[A-Za-z]:/.test(local)) { out.push({ ...at, problem: `第 ${line} 行引用必须为相对路径：${target}` }); continue; }
      const to = path.posix.normalize(path.posix.join(storyDir, local));
      if (to === '..' || to.startsWith('../')) out.push({ ...at, problem: `第 ${line} 行引用越出工程根目录：${target}` });
      else out.push({ ...at, path: to, hash: hash ?? '' });
    }
  });
  return out;
}

/** 正文里直接写的 `<svg>`，第 n 个。 */
function inlineSvgs(doc) {
  const text = maskNonVisibleLines(doc.lines, doc.fenced, { maskInlineCode: true }).join('\n');
  return [...text.matchAll(/<svg\b[^>]*>[\s\S]*?<\/svg\s*>/gi)].map((m, n) => ({ id: `svg-${n + 1}`, line: text.slice(0, m.index).split(/\r?\n/).length, text: m[0] }));
}

/**
 * 稿件引用了什么、有哪些正式图要看、哪些关系断了。不读盘、不启动进程。
 *
 * - `files` 只含本次给定的字节，键是工程相对路径。没给的引用报缺证，不从旁处补。
 * - `resources` 是本次正式资源；本地检查没有这份清单，传 null，正文显示的图就算正式图。
 * - `outside` 仅本地使用：不在允许读取范围内的目标，列进 `unverified`，不算错误也不算通过。
 */
export function describeStory({
  storyText, storyPath, files = new Map(), resources = null, editorSources = [], viewPaths = [], sources = [], ruleRefs = [],
  userMessages = [], displayRequired = false, outside = new Set(),
}) {
  const doc = parseDocument(storyText), dir = path.posix.dirname(storyPath);
  const listed = resources && new Set(resources.map(refPath)), formal = p => (listed ? listed.has(p) : files.has(p));
  const text = p => (files.has(p) ? files.get(p).toString('utf8') : null);
  const references = [], findings = [], unverified = [], cited = new Set(), shown = new Map(), used = new Set();
  const report = kind => (problem, evidence, close_condition) => findings.push({ kind, problem, evidence: [...new Set(evidence)], close_condition });
  const wrong = report('counterexample'), lacking = report('missing_evidence'), at = line => `${storyPath}#L${line}`;

  for (const link of localLinks(doc, dir)) {
    if (link.problem) { wrong(link.problem, [at(link.line)], '改正这处链接'); continue; }
    const { path: to, line, target, image, label } = link, bytes = files.get(to);
    if (image && bytes?.length && formal(to) && (isSvg(to) || isBitmap(to))) shown.set(to, [...(shown.get(to) ?? []), label, headingBefore(doc, line)]);
    if (cited.has(to)) continue;
    cited.add(to);
    references.push({ from: at(line), to: to + link.hash });
    if (bytes?.length) continue;
    if (bytes) wrong(`第 ${line} 行引用文件为空：${target}（${to}）`, [at(line), to], '换成有内容的文件');
    else if (outside.has(to)) unverified.push({ path: to, line, target });
    else lacking(`第 ${line} 行引用的 ${target} 不在本次交付中，没有核到，读者会看到${image ? '断图' : '断链'}`, [at(line), to], `把链接改为已交付的文件，或补交 ${to}${listed ? ' 并列入 resources' : ''}`);
  }

  // 图块与同号图源
  const { blocks, problems: marks } = figureBlocks(storyText);
  for (const p of marks) wrong(p, [storyPath], '改正图块标记，一个图号只用一处');
  const relations = editorSources ?? [];
  const sourceFor = (svg, id) => {
    const declared = filePart(relations.find(r => filePart(r?.resource) === svg)?.source);
    return declared.endsWith('.mmd') ? declared : `${dir}/story-src/figures/${id}.mmd`;
  };
  const checkBinding = (svg, mmd, id) => {
    const { bound, current } = svgBinding(text(svg), text(mmd));
    if (bound === current) return;
    wrong(bound ? `图块 ${id}：传入显示件 ${svg} 绑定旧源 ${bound.slice(0, 12)}，与 ${mmd}（${current.slice(0, 12)}）不符` : `图块 ${id}：传入显示件 ${svg} 缺少同版图源绑定摘要`,
      [svg, mmd], `用当前 ${mmd} 重新制作这张图`);
  };
  const bindings = new Set();
  for (const b of blocks) {
    const here = at(b.from + 1), shownSvg = b.form === 'svg' ? localLinks(parseDocument(b.body.join('\n')), dir)[0].path : null;
    const mmd = shownSvg ? sourceFor(shownSvg, b.id) : `${dir}/story-src/figures/${b.id}.mmd`;
    if (!b.form) wrong(badBlock(b), [here], '块里只留一个 Mermaid 围栏，或同号 SVG 的单行图片引用');
    else if (!files.has(mmd)) {
      if (outside.has(mmd)) unverified.push({ path: mmd, line: b.from + 1, target: mmd });
      else if (shownSvg) lacking(`图块 ${b.id} 显示的是 SVG，同号图源 ${mmd} 没有交来，无法核是不是同一版`, [here, mmd], `补交 ${mmd}`);
    } else if (b.form === 'mermaid') {
      if (!sameDiagram(b, text(mmd))) wrong(`图块 ${b.id} 正文与传入镜像 ${mmd} 不一致`, [here, mmd], '先看两份内容，定下以哪份为准再同步');
    } else if (files.get(shownSvg)?.length) { bindings.add(shownSvg); checkBinding(shownSvg, mmd, b.id); }
  }

  // 正式图。显示副本不当编辑源
  const mermaids = formalFigures(storyText), svgs = inlineSvgs(doc);
  const figures = [
    ...mermaids.map(f => ({ subject: `${storyPath}#${f.id}`, kind: 'mermaid', type: diagramType(f.source), labels: [headingBefore(doc, f.line)], source: `${dir}/story-src/figures/${f.id}.mmd`, line: f.line })),
    ...svgs.map(f => ({ subject: `${storyPath}#${f.id}`, kind: 'svg', type: null, labels: [headingBefore(doc, f.line)], source: null, line: f.line })),
  ].sort((x, y) => x.line - y.line);
  for (const [file, labels] of shown) figures.push({ subject: file, kind: isSvg(file) ? 'svg' : 'image', type: null, labels, source: sourceFor(file, path.posix.parse(file).name) });
  for (const f of figures) {
    f.labels = [...new Set(f.labels.filter(Boolean))];
    f.type ??= f.source && files.has(f.source) ? diagramType(text(f.source)) : null;
    if (f.kind === 'svg' && shown.has(f.subject) && !bindings.has(f.subject) && files.has(f.source)) checkBinding(f.subject, f.source, path.posix.parse(f.subject).name);
  }

  // 从正文走得到的每个 SVG 都展开它引用的下一层；清单里没被引用的 SVG 同样安检
  for (const { id, line, text: body } of svgs) {
    const { problems, refs } = checkSvgText(`${storyPath}#${id}`, body, dir);
    for (const p of problems) wrong(p, [at(line)], '改正正文里的这段 SVG');
    for (const { ref, to } of refs) follow(`${storyPath}#${id}`, ref, to);
  }
  const queue = [...new Set([...shown.keys(), ...(listed ?? [])])].filter(p => isSvg(p) && files.get(p)?.length);
  for (const svg of queue) {
    const { problems, refs } = checkSvgText(svg, text(svg), dir);
    for (const p of problems) wrong(p, [svg], `修复 ${svg}，或把依赖收进交付范围`);
    for (const { ref, to } of refs) {
      follow(svg, ref, to);
      if (isSvg(to) && files.get(to)?.length && !queue.includes(to)) queue.push(to);
    }
  }
  function follow(from, ref, to) {
    used.add(to);
    if (!listed || from.startsWith(`${storyPath}#`) || listed.has(from)) references.push({ from, to });
    if (files.has(to)) return;
    if (outside.has(to)) unverified.push({ path: to, target: ref });
    else lacking(`SVG 资源 ${from} 引用的相对依赖未随本次交付声明或不可读：${ref}（${to}）`, [from, to], `补交 ${to}`);
  }

  // 编辑源关系
  const seenResources = new Set(), ids = new Set([...mermaids.map(f => f.id), ...blocks.map(b => b.id)]);
  for (const r of relations) {
    const res = filePart(r?.resource), src = String(r?.source ?? '').replace(/\\/g, '/'), [srcFile, fragment] = src.split('#');
    const bad = (problem, close) => wrong(problem, [storyPath, res, srcFile].filter(Boolean), close);
    if (!res || !src) { bad('editor_sources 条目缺少 resource 或 source', '两项都写上'); continue; }
    if (seenResources.has(res)) bad(`editor_sources 重复声明成果：${res}`, '一份成果只留一条');
    seenResources.add(res);
    if (isBitmap(srcFile) || /\/AR\/(?:figures\/(?:publish|local|original)|story-src\/views)\//i.test(`/${srcFile}`)) { bad(`显示副本或 PNG 不得反充编辑源：${src}`, '改为真正能编辑的那份图源'); continue; }
    if (!fragment || srcFile !== storyPath) continue;
    const name = path.posix.parse(res).name;
    if (!ids.has(fragment)) bad(`内嵌编辑源片段不存在：${src}（正文中未找到图块 ${fragment}）`, '改为正文里实有的图号');
    else if (ids.has(name) && fragment !== name) bad(`显示副本 ${res} 的编辑源片段 #${fragment} 与图号 ${name} 跨图不符`, `改为 #${name}`);
  }

  for (const p of listed ?? []) {
    if (!cited.has(p) && !used.has(p) && !ids.has(path.posix.parse(p).name)) wrong(`resources 中的 ${p} 没有被正文引用`, [p], '在正文引用它，或移出 resources');
  }

  const { required, unmet } = displayRequirements(figures, userMessages);
  for (const { name, from } of unmet) lacking(`要求目检${name}，稿件里没有这样的正式图（${from}）`, [storyPath], `补上${name}，或由用户撤回这项要求`);
  if (displayRequired && !figures.length) lacking('规则要求实看图面，稿件里没有正式图', [storyPath, ...ruleRefs.map(refPath)], '补上应有的正式图');
  const views = viewPaths.map(refPath).filter(p => isSvg(p) || isBitmap(p));
  const subjects = figures.map((f) => {
    const requirements = [
      ...required.get(f.subject),
      ...(displayRequired ? [`规则要求实看：${ruleRefs.map(refPath).join('、') || '本单规则'}`] : []),
      ...(f.kind === 'image' ? ['正式交付本身是位图，图义要对着这张图看'] : []),
    ];
    const own = f.subject.includes('#') ? [] : [{ path: f.subject, association: 'object', native_only: f.kind === 'svg' }];
    for (const view of f.kind === 'image' ? [] : views) {
      if (view === f.subject) continue;
      const named = figures.filter(o => stem(o.subject) === stem(view));
      if (!named.length || named.includes(f)) own.push({ path: view, association: named.length === 1 ? 'identified' : 'reported', native_only: isSvg(view) });
    }
    const editor = f.source && files.has(f.source) ? f.source : relations.find(r => filePart(r?.resource) === f.subject)?.source;
    return {
      subject: f.subject, source_refs: [f.subject, ...(editor && filePart(editor) !== f.subject ? [editor] : [])], source_allowed: f.kind !== 'image',
      views: own, display_required: requirements.length > 0, requirements,
    };
  });
  return {
    references, subjects, requires_reference_evidence: [...cited].some(formal), findings,
    unverified, unreferenced_sources: [...new Set(sources.map(refPath))].filter(p => !cited.has(p)),
  };
}

const headingBefore = (doc, line) => doc.headings.findLast(h => h.at < line)?.raw ?? null;

/**
 * 本地检查能读哪些文件。返回的函数按工程相对路径取字节：范围外 `undefined`，不碰盘；范围内没有这个文件 `null`。
 * 有原请求时只认 `delivery` 列出的件，它没读到就给 `{}`，一件都不放宽。没有原请求时是正文同目录的文件、本单的图与附件和已选用的原件。
 * `extra` 是调用方点名的件，`overlay` 是还没落盘的字节，键是工程相对路径，值为 null 表示将要删掉。
 */
export function storyReader(root, { storyPath, outputRoot, extra = [], overlay = new Map(), delivery = null }) {
  const dir = path.posix.dirname(storyPath), { publication: p, external_source: external } = delivery ?? {};
  const selection = delivery ? null : readJsonOrNull(path.join(root, outputRoot, 'AR', 'story-src', 'materials.json'))?.notes?.source_selection;
  const picked = new Set([
    ...extra, p?.document, ...[p?.resources, p?.view_paths, p?.attachments, delivery?.source_refs, delivery?.material_sources, external?.material_sources, external?.publication_sources].flatMap(list => list ?? []),
    ...(p?.editor_sources ?? []).map(e => e.source), ...(selection?.selected_items ?? []).flatMap(s => [s.original_path, s.reading_path, s.readable_path, ...(s.assets ?? [])]),
  ].map(refPath).filter(Boolean));
  const near = file => !delivery && (path.posix.dirname(file) === dir || ['figures', 'attachments', 'story-src/figures', 'story-src/views'].some(d => within(file, `${dir}/${d}`)));
  return (file) => {
    if (overlay.has(file)) return overlay.get(file) || null;
    if (!picked.has(file) && !near(file)) return undefined;
    let abs;
    // 经链接跳出本单的文件等于没有：不读它，由解析按断链报
    try { abs = resolveAuthorizedPath(root, [picked.has(file) ? root : path.join(root, outputRoot)], path.join(root, file)); } catch { return null; }
    return relDisplay(fs.realpathSync(root), abs).toLowerCase() === file.toLowerCase() && fs.statSync(abs, { throwIfNoEntry: false })?.isFile() ? fs.readFileSync(abs) : null;
  };
}

/** 正文、它引用到的文件，和引用了却不在可读范围里的目标 `outside`。链接只在 `storyReader()` 的范围里挑文件，不能扩大范围。 */
export function readStoryInputs(root, { storyText = null, ...scope }) {
  const { storyPath, outputRoot, delivery } = scope, dir = path.posix.dirname(storyPath), read = storyReader(root, scope), files = new Map(), outside = new Set();
  const body = storyText ?? fs.readFileSync(resolveAuthorizedPath(root, [path.join(root, outputRoot)], path.join(root, storyPath)), 'utf8');
  const want = localLinks(parseDocument(body), dir).flatMap(l => (l.path ? [l.path] : []));
  for (const { id } of [...formalFigures(body), ...figureBlocks(body).blocks]) want.push(`${dir}/story-src/figures/${id}.mmd`);
  for (const p of want) if (isSvg(p)) want.push(`${dir}/story-src/figures/${path.posix.parse(p).name}.mmd`);
  for (const s of inlineSvgs(parseDocument(body))) want.push(...checkSvgText(`${storyPath}#${s.id}`, s.text, dir).refs.map(r => r.to));
  for (const { source } of delivery?.publication?.editor_sources ?? []) if (filePart(source) !== storyPath) want.push(filePart(source));
  for (const p of want) {
    if (files.has(p) || outside.has(p)) continue;
    const bytes = read(p);
    if (bytes === undefined) outside.add(p);
    if (!bytes) continue;
    files.set(p, bytes);
    if (isSvg(p)) want.push(...checkSvgText(p, bytes.toString('utf8'), dir).refs.map(r => r.to));
  }
  return { storyText: body, files, outside };
}

/** 编号、图序和文内链接的问题。整组漏号只报一条。 */
function numberingFindings(numbering, storyPath) {
  const out = [], add = (problem, close_condition) => out.push({ kind: 'counterexample', problem, evidence: [storyPath], close_condition });
  for (const gap of numbering.gaps) add(gap.reason, `在 ${storyPath} 第 ${gap.line} 行补齐上级标题层级或调整该标题级别`);
  const labels = { duplicate_number: '同层重复编号', mixed_numbering: '同章混用编号与无编号小节', figure_caption: '图题编号错序', figure_alt: '图题编号错序', internal_link: '可确定同步的文内旧锚点' };
  for (const g of numbering.missing_groups) add(`${storyPath} 第 ${g.lines.join('、')} 行这组小节都没有编号，应从「${g.first}」起编`, '在写作时整理编号后重交');
  for (const c of numbering.changes) {
    if (!c.error || c.error_kind === 'missing_group') continue;
    add(`${storyPath} 第 ${c.line} 行存在${labels[c.error_kind] ?? labels[c.kind] ?? '小节编号错序'}：当前「${c.before.trim()}」，应为「${c.after.trim()}」`, `将 ${storyPath} 第 ${c.line} 行调整为「${c.after.trim()}」并同步受影响的文内锚点后重核`);
  }
  return out;
}

function brokenAnchors(doc, storyPath) {
  const known = new Set(doc.headings.flatMap(h => [slugifyHeading(h.raw), slugifyHeading(h.name)]).filter(Boolean)), out = [];
  maskNonVisibleLines(doc.lines, doc.fenced, { maskInlineCode: true }).forEach((text, i) => {
    for (const link of markdownLinks(text).links) {
      if (link.image || !link.target.startsWith('#')) continue;
      let anchor = link.target.slice(1);
      try { anchor = decodeURIComponent(anchor); } catch { /* 保持原样 */ }
      const slug = slugifyHeading(anchor);
      if (slug && !known.has(slug)) {
        out.push({ kind: 'counterexample', problem: `第 ${i + 1} 行文内锚点引用 #${anchor} 在当前正文中找不到对应标题`, evidence: [`${storyPath}#L${i + 1}`], close_condition: `修正 ${storyPath} 中指向不存在标题的文内锚点链接` });
      }
    }
  });
  return out;
}

/** 一稿全部的确定性检查：结构、编号、锚点、引用、图源和 SVG。只看传入的字节，章节合同须由调用方给出。 */
export function checkStoryInMemory({ chapters, headingCounters = [], applicableIds = [], ...input }) {
  if (!Array.isArray(chapters) || !chapters.length) throw new Error('要给出本次使用的章节合同');
  const { storyText, storyPath, files = new Map() } = input;
  const doc = parseDocument(storyText, chapters), described = describeStory(input), numbering = renumberStory(storyText, { chapters, headingCounters });
  const structure = storyCheck(doc, chapters, applicableIds).map(problem => ({
    kind: 'counterexample', problem, evidence: [storyPath], close_condition: `在当前获准写域内修正 ${storyPath} 以消除该项结构问题`,
  }));
  const findings = [...structure, ...numberingFindings(numbering, storyPath), ...brokenAnchors(doc, storyPath), ...described.findings];
  const links = localLinks(doc, path.posix.dirname(storyPath)).filter(l => l.path);
  const row = l => ({ kind: l.image ? 'image' : 'material', line: l.line, target: l.target, resolved: l.path });
  return {
    ok: !findings.length, structure_ok: !findings.length, problems: findings.map(f => f.problem), findings, described, numbering,
    checked_links: links.filter(l => files.get(l.path)?.length).map(l => ({ ...row(l), sha256: sha256Hex(files.get(l.path)), ok: true })),
    unverified_not_in_input: [
      ...links.filter(l => !files.has(l.path)).map(l => ({ ...row(l), status: 'unverified_not_in_input' })),
      ...figureBlocks(storyText).blocks.map(b => ({ kind: 'figure_source', id: b.id, path: `${path.posix.dirname(storyPath)}/story-src/figures/${b.id}.mmd`, status: 'unverified_not_in_input' })).filter(m => !files.has(m.path)),
    ],
    confirm_headings: numbering.confirm,
    acceptance_checked: applicableIds.length > 0,
    acceptance_gap: applicableIds.length === 0 ? '未提供本单正式验收编号集合，结构检查不自建验收分母' : null,
  };
}

/** 随包的章节合同。只供本地检查和作者工具使用，受管检查用签入的那一份。 */
export const loadChapterContract = () => JSON.parse(fs.readFileSync(new URL('../../contracts/story-chapters.json', import.meta.url), 'utf8').replace(/^\uFEFF/, ''));

/** 检查本单现稿。`delivery` 是原请求这次交付的件，没有原请求时为 null。 */
export function checkFile(paths, applicableIds, delivery = null) {
  if (!Array.isArray(applicableIds) || applicableIds.some(id => typeof id !== 'string' || !id.trim())) throw new Error('验收编号须来自本单有效依据');
  const contract = loadChapterContract(), storyPath = relDisplay(paths.root, paths.storyPath), given = readStoryInputs(paths.root, { storyPath, outputRoot: paths.featureRel, delivery }), at = rel => `${paths.featureRel}/${rel}`;
  const res = checkStoryInMemory({
    chapters: contract.chapters, headingCounters: contract.heading_counters, applicableIds, storyPath, editorSources: delivery?.publication?.editor_sources, ...given,
  });
  return {
    ok: res.ok, structure_ok: res.structure_ok, problems: res.problems, feature: paths.feature,
    acceptance_checked: res.acceptance_checked, acceptance_gap: res.acceptance_gap,
    checked_material_links: res.checked_links.filter(l => l.kind === 'material').map(({ line, target, resolved, sha256 }) => ({ line, target, resolved, sha256 })),
    unverified: res.described.unverified, drifts: figureDrift(given.storyText, rel => (given.outside.has(at(rel)) ? undefined : given.files.get(at(rel)) ?? null)), ...(res.confirm_headings.length ? { confirm_headings: res.confirm_headings } : {}),
    review_verified: false, review_status: 'unobserved_local_check', decide_story: 'not_provided',
    visual_review: '仅核结构与本地引用，图面未实看',
  };
}
