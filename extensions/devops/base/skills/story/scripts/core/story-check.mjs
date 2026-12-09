/**
 * Story 全篇/章内确定性检查、归档件语言/路径/图片红线、以及成文阶段首屏续行卡。
 */
import * as crypto from 'node:crypto';
import * as fs from 'node:fs';
import * as path from 'node:path';
import { activeKnowledge } from '../../../../hooks/shared/knowledge.mjs';
import { baseRoot, relDisplay } from '../../../../hooks/shared/paths.mjs';
import {
  DIAGRAM_LANGS, EMPTY_SECTION_TEXT, ZONE_BEGIN, appendixBasisProblems, appendixChapter,
  appendixStructureProblems, appendixZoneProblems, authoredText, chapterStructureProblems, headingEnd,
  headingNumberProblems, isUnwrittenChapter, norm, normalizeHeading, parseChapter, parseDocument,
  pendingChapters, placeholderProblems, storySections, tableCells, zonesByLine,
} from './story-doc.mjs';
import {
  canonicalStoryBytes, chapterImageProblems, diagramsOf, diagramTopic, imageProblems, strayReadingLinks,
} from './figures.mjs';
import {
  activeKnowledgeEntries, CommandFailure, fail, ledgerDigestProblems, readJson, readText,
  requireLedgers, shellArg, strayFileProblems,
} from './story/context.mjs';
import { deliveryNextSteps, deliveryProblems } from './story/delivery.mjs';
import { recheckItems, recheckRows } from './story/recheck.mjs';
import {
  adoptedUpstreamTexts, materialListProblems, redactMaterialLinks, relFromFeature, sourceProblems, upstreamDocs,
} from './story/sources.mjs';
import { readWritingPlan, sectionGuidance, selectedStructure, carryTargets } from './story/writing-plan.mjs';
import { basisDriftProblems, designSource } from './materials.mjs';

const escapeRe = s => s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');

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

const GENERIC_PATH_ALTS = [
  String.raw`\bdoc\/(?:extensions|features)\/[\w./-]+`,
  String.raw`\bframework\/[\w./-]+`,
  String.raw`\b(?:RR|SR|AR)\/[\w.-]+\.\w+`,
];
function readCfg(projectRoot) {
  if (!projectRoot) return {};
  const p = path.join(projectRoot, 'framework.config.json');
  if (!fs.existsSync(p)) return {};
  try { return JSON.parse(fs.readFileSync(p, 'utf-8')); }
  catch (e) { console.error(`[language] framework.config.json 解析失败：${e.message}——所有从它派生的形态判据将退回通用段`); return {}; }
}
function localPathRe(projectRoot) {
  const layers = readCfg(projectRoot)?.architecture?.outer_layers;
  const ids = Array.isArray(layers) ? layers.map(l => l?.id).filter(id => typeof id === 'string' && id.trim()) : [];
  return new RegExp(`(?:${[...(ids.length ? [String.raw`\b(?:${ids.map(escapeRe).join('|')})\/[\w./-]+`] : []), ...GENERIC_PATH_ALTS].join('|')})`, 'g');
}
function scanLocalPaths(text, projectRoot) {
  const re = localPathRe(projectRoot), hits = [];
  text.split(/\r?\n/).forEach((line, i) => {
    for (const m of line.matchAll(re)) hits.push({ line: i + 1, path: m[0], text: line.trim().slice(0, 100) });
  });
  return hits;
}

const CAMEL_CASE_RE = /\b[a-z]{2,}[a-z0-9]*(?:[A-Z][a-z0-9]+)+\b/g;
const SNAKE_CASE_RE = /\b[a-z][a-z0-9]*(?:_[a-z0-9]+){2,}\b/g;
const INLINE_CODE_RE = /`([^`\n]+)`/g;
const isCodeLikeInline = (inner) => {
  const s = String(inner ?? '').trim();
  return Boolean(s) && (/\b[a-z]{2,}[a-z0-9]*(?:[A-Z][a-z0-9]+)+\b/.test(s)
    || /\b[A-Z][a-z0-9]+(?:[A-Z][a-z0-9]+|[A-Z]+(?=[A-Z][a-z])){2,}\b/.test(s)
    || /\b[A-Za-z][A-Za-z0-9]*_[A-Za-z0-9_]+\b/.test(s)
    || /[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*|::[A-Za-z_][A-Za-z0-9_]*|\([^)]*\))/.test(s)
    || /(?=[A-Za-z0-9_./-]*[A-Za-z])(?:[A-Za-z0-9_-]+\/){2,}[A-Za-z0-9_.-]+/.test(s)
    || /[A-Za-z_][A-Za-z0-9_-]*\/[A-Za-z0-9_.-]+\.[A-Za-z]{2,5}\b/.test(s));
};
const DOC_COORDINATE_HEAD = { re: /\b(?:spec|SR|RR|PRD|AR)\s*§\s*[\d.]*/g, hint: '文档坐标指向不随归档的文件或会随重编号漂移的章节号，评审人拿到的只有归档件，打不开它' };
const FRAMEWORK_ARTIFACT_NAMES = ['acceptance', 'spec', 'impact', 'review'];
function docCoordinateForms(projectRoot) {
  let kNames = [];
  if (projectRoot) {
    try {
      const k = activeKnowledge(projectRoot);
      kNames = [...k.constraints, ...k.patterns, ...k.facts].map(x => x.file.split('/').pop().replace(/\.md$/, ''));
    } catch (e) { console.error(`[language] 知识文件名派生失败，文件名形态退回为任意 .md 与框架产物名：${e.message}`); }
  }
  const names = [...new Set([...kNames, ...FRAMEWORK_ARTIFACT_NAMES])];
  return [
    DOC_COORDINATE_HEAD,
    { re: /\b[a-z][a-z0-9-]*:[A-Z]{2,10}-\d{2}\b/g, hint: '按仓内文件名加编号判：编号只在附录的规约表里合法，正文用中文规约名' },
    { re: new RegExp(String.raw`\b(?:[\w-]+\.md|(?:${names.map(escapeRe).join('|')})\.(?:ya?ml|json))\b`, 'g'), hint: '按文档文件名判：这些文件不随归档，评审人拿到的只有归档件，打不开它' },
    { re: /§\s*\d[\d.]*/g, hint: '按章节号判：章节号随重编号漂移，归档件里指不回原处' },
  ];
}
const FORMS = {
  repo_identifier: { label: '工程标识', hint: '主叙事给评审人读，工程标识只在附录合法：反引号里的代码标识符、驼峰与下划线形态的词都按工程标识判' },
  rule_id: { label: '规约编号', hint: '主叙事给评审人读，规约编号只在附录的规约表里合法' },
  doc_coordinate: { label: '文档坐标', hint: DOC_COORDINATE_HEAD.hint },
};
function commentLines(lines) {
  const out = new Set();
  let open = false;
  lines.forEach((line, i) => {
    if (open || line.includes('<!--')) out.add(i);
    if (line.includes('<!--')) open = !line.slice(line.lastIndexOf('<!--')).includes('-->');
    else if (open && line.includes('-->')) open = false;
  });
  return out;
}
function scanLanguageRedline(text, opts = {}) {
  const scopes = new Map();
  for (const decl of opts.kinds ?? []) {
    const kind = typeof decl === 'string' ? decl : decl?.kind;
    if (!FORMS[kind]) throw new Error(`章节合同 language_redline.kinds 里的「${kind}」不是认得的红线类别（${Object.keys(FORMS).join(' / ')}）`);
    scopes.set(kind, (typeof decl === 'object' && decl.scope) || 'non_appendix');
  }
  const ruleIds = (opts.ruleIds ?? []).filter(id => typeof id === 'string' && id.trim());
  const coordForms = scopes.has('doc_coordinate') ? docCoordinateForms(opts.projectRoot) : [];
  const doc = parseDocument(text), comments = commentLines(doc.lines);
  const appendix = opts.appendixTitle ? doc.headings.find(h => h.level === 2 && h.name === normalizeHeading(opts.appendixTitle)) : null;
  const appendixEnd = appendix ? headingEnd(doc, appendix) : -1;
  const out = [];
  doc.lines.forEach((raw, i) => {
    if (doc.fenced.has(i) || comments.has(i)) return;
    const inAppendix = Boolean(appendix && i > appendix.at && i < appendixEnd), found = new Map();
    const add = (kind, hit, hint = FORMS[kind].hint, why = '') => {
      const sc = scopes.get(kind);
      if (!sc || (inAppendix && sc !== 'all')) return;
      const f = found.get(kind) ?? { hits: [], hint, whys: new Set() };
      if (!f.hits.some(x => x.includes(hit))) f.hits.push(hit);
      if (why) f.whys.add(why);
      found.set(kind, f);
    };
    for (const m of raw.matchAll(INLINE_CODE_RE)) if (isCodeLikeInline(m[1])) add('repo_identifier', m[1], undefined, '写在反引号里');
    const outside = raw.replace(INLINE_CODE_RE, ' ');
    for (const re of [CAMEL_CASE_RE, SNAKE_CASE_RE]) for (const m of outside.matchAll(re)) add('repo_identifier', m[0], undefined, '驼峰或下划线形态');
    for (const id of ruleIds) if (raw.includes(id)) add('rule_id', id);
    for (const { re, hint } of coordForms) for (const m of raw.matchAll(re)) add('doc_coordinate', m[0].trim(), hint);
    for (const [kind, f] of found) out.push({ line: i + 1, kind, label: FORMS[kind].label, hits: f.hits, hint: f.hint, why: [...f.whys].join('、'), text: raw.trim().slice(0, 100) });
  });
  return out;
}
function scanBrokenImages(text, baseDir) {
  const hits = [];
  String(text ?? '').split(/\r?\n/).forEach((line, i) => {
    for (const img of imageLinks(line).images) {
      if (!img.external && (img.path === null || !fs.existsSync(path.resolve(baseDir, img.path)))) hits.push({ line: i + 1, path: img.target });
    }
  });
  return hits;
}
const formatHits = hits => hits.map(h => `第 ${h.line} 行：含仓内路径「${h.path}」（${h.text}）——评审人手上没有这个仓，仓内路径在归档件里打不开`);

function withoutDiagramBodies(view) {
  const lines = view.text.split(/\r?\n/);
  for (const f of view.fences ?? []) if (DIAGRAM_LANGS.has(f.lang)) for (let i = f.from; i <= f.to && i < lines.length; i++) lines[i] = '';
  return lines.join('\n');
}
function chapterRedlineProblems(ctx, text, scan, line) {
  const redline = ctx.contract.language_redline ?? {};
  if (!Array.isArray(redline.kinds) || !redline.kinds.length) return [];
  return scanLanguageRedline(scan, {
    kinds: redline.kinds, appendixTitle: appendixChapter(ctx.contract)?.title,
    ruleIds: activeKnowledgeEntries(ctx).map(e => e.id), projectRoot: ctx.projectRoot,
  }).map(h => `${line(h.line)}：${h.label}「${h.hits.join('」「')}」${h.why || ''}——${h.hint}`);
}

function chapterProblems(ctx, chapter, candidateBody, getView = null, where = null, { languageOnly = false } = {}) {
  const out = [], body = String(candidateBody ?? ''), at = where ?? (n => `「${chapter.title}」第 ${n} 行`);
  const bodyLines = body.split(/\r?\n/), zones = zonesByLine(bodyLines), line = n => at(n - 1);
  const text = [`## ${chapter.title}`, ...bodyLines.map((l, i) => (zones.has(i) ? '' : l))].join('\n');
  const scan = redactMaterialLinks(text, ctx);
  if (languageOnly) return chapterRedlineProblems(ctx, text, scan, line);
  const authored = authoredText(body);
  if (!norm(authored) || norm(authored) === norm(EMPTY_SECTION_TEXT)) {
    return [`「${chapter.title}」：${norm(authored) ? `只写了通用空句「${EMPTY_SECTION_TEXT}」` : '只有标题没有正文'}——不涉及的章也在原位写明本需求不适用的具体依据，不能交空章或无依据空句`];
  }
  const view = getView ? getView() : parseChapter(body);
  for (const f of view.fences ?? []) {
    if (!f.closed) out.push(`${at(f.from + 1)}：围栏没有闭合——同种标记、不短于开启标记、标记之后到行末只有空白，才算关上；没关上时之后的正文都算在围栏里`);
  }
  out.push(...placeholderProblems(body, '', at));
  if (pendingChapters(body).length) out.push(`「${chapter.title}」：还带着待写 marker——它是骨架给这一章留的记号，带着它的章按「还没写」计`);
  if (!chapter.reason || chapter.appendix) out.push(...chapterStructureProblems(chapter, view));
  const seen = new Set();
  for (const s of view.sections ?? []) {
    if (seen.has(s.name)) out.push(`「${chapter.title}」：有两个「${s.raw}」小节——小节按标题名认，同名的两节读者分不清哪一节讲哪件事`);
    seen.add(s.name);
    if (!(view.fences ?? []).some(f => f.from > s.from && f.from < s.to) && !s.body.some(l => l.trim())) {
      out.push(`「${chapter.title}」：「${s.raw}」小节下面没有正文也没有图——只有标题的小节读者读不到内容`);
    }
  }
  const upstream = ctx.idShapes?.drop?.length ? adoptedUpstreamTexts(ctx) : [];
  const fromUpstream = id => upstream.some(t => new RegExp(`(?<![A-Za-z0-9-])${escapeRe(id)}(?![A-Za-z0-9])`).test(t));
  for (const re of ctx.idShapes?.drop ?? []) {
    const hits = [...withoutDiagramBodies(view).matchAll(re)].map(m => m[0]).filter(id => !fromUpstream(id));
    if (hits.length) out.push(`「${chapter.title}」：出现了仓内工作编号 ${[...new Set(hits)].slice(0, 6).join('、')}——编号形态按章节合同 id_shapes 判（图的围栏里不判），评审人手上没有这些编号的对照`);
  }
  for (const h of scanBrokenImages(body, path.dirname(ctx.storyPath))) {
    out.push(`${at(h.line)}：图片引用「${h.path}」按 AR/story.md 所在目录解析不到文件——归档件里的图按这个相对路径打开`);
  }
  out.push(...chapterImageProblems(ctx, text, line));
  for (const h of scanLocalPaths(scan, ctx.projectRoot)) {
    out.push(`${line(h.line)}：含仓内路径「${h.path}」——评审人手上没有这个仓，仓内路径在归档件里打不开；材料清单里的原文链接是唯一允许的位置`);
  }
  out.push(...chapterRedlineProblems(ctx, text, scan, line));
  return out;
}

export function nextSteps(ctx, storyText, result, { warnings = [], plan = null, docs = null } = {}) {
  const left = pendingChapters(storyText), storyRel = relFromFeature(ctx, ctx.storyPath);
  const planExists = Boolean(ctx.templatePath && fs.existsSync(ctx.templatePath));
  const planRel = planExists ? relFromFeature(ctx, ctx.templatePath) : '';
  const contractRel = relDisplay(ctx.projectRoot, path.join(baseRoot(ctx.projectRoot), 'skills', 'story', 'contracts', 'story-chapters.json'));
  const guide = relDisplay(ctx.projectRoot, path.join(baseRoot(ctx.projectRoot), 'skills', 'story', 'phases', 'story-write.md'));
  const flowRel = relDisplay(ctx.projectRoot, path.join(path.dirname(ctx.scriptPath), 'story_flow.py'));
  const src = designSource(ctx);
  const design = src.ref ? `当前设计投影 ${src.projection}（蓝图 ${src.ref.blueprint_id} r${src.ref.revision}，本体 ${src.canonical}）` : `当前设计读不出（${src.problems.join('；')}）`;
  const versions = src.adopted?.own?.versions ?? [];
  const answers = [...new Set([...(src.adopted?.answers ?? src.answers?.files ?? []).map(a => a.path), ...(src.adopted?.own?.answers ?? []).map(a => a.path)].filter(Boolean))];
  const designStr = `${design}；设计采用的材料版本 ${versions.join('、') || '（没有）'}${answers.length ? `；人答 ${answers.join('、')}` : ''}`;
  const originals = (docs ?? sourceStatus(ctx).docs).map(d => d.rel).join('、');
  const rows = [], basis = [], carried = [];
  if (planExists && plan?.problems.length) {
    rows.push(`NEXT: 按需写整篇映射卡 ${planRel}（仅含 \`## 骨架\`，一级章沿合同），并对照共享章节合同 ${contractRel} 各章 guide 确定主载体与是否建表/作图；写完重跑 node ${shellArg(ctx.scriptPath)} skeleton --feature ${shellArg(ctx.args.feature)} --project-root ${shellArg(ctx.projectRoot)}`);
    rows.push(`INPUT: ${planRel}；${designStr}；材料 ${originals}；方法见 ${guide}；章节合同 ${contractRel}`);
  } else if (left.length) {
    const title = left[0], ch = (ctx.contract.chapters ?? []).find(c => normalizeHeading(c.title) === normalizeHeading(title)), chId = ch?.id ?? title;
    const questions = ch?.questions?.length ? `（本章读者问题：${ch.questions.join('；')}）` : '';
    const chGuide = ch?.guide ? `；章级指引：${ch.guide}` : '', boundary = ch?.boundary ? `；完整细则主责：${ch.boundary}` : '';
    const cli = `node ${shellArg(ctx.scriptPath)}`;
    rows.push(`NEXT: 直接在 ${storyRel} 写「${title}」（还剩 ${left.length} 章带待写标记：${left.join('、')}）——按业务关系替换该章的待写标记（不动附录 \`<!-- story-build:... -->\` 机器注释区）${questions}${chGuide}${boundary}；撰写中途随时跑 ${cli} project --feature ${shellArg(ctx.args.feature)} --project-root ${shellArg(ctx.projectRoot)} 同步正式图块编号、附录机器投影与章节序号，并跑 ${cli} check --draft --feature ${shellArg(ctx.args.feature)} --project-root ${shellArg(ctx.projectRoot)} 检查已写章节`);
    rows.push(`INPUT: ${storyRel}；${planExists ? `${planRel} 里「${chId}」的映射与依据；` : ''}${designStr}；材料 ${originals}；方法见 ${guide}；章节合同 ${contractRel}`);
    if (planExists) {
      const g = sectionGuidance(ctx, plan, chId);
      basis.push(`  ${g.header}`, ...(g.basisLines.length ? g.basisLines : [`  本章依据：写作设计「${chId}」没有登记依据——按当前设计与来源写`]), ...g.sections.flatMap(s => s.rechecks.map(r => `  本节待核 ${s.label}：${r}`)));
      const mine = (plan?.carry ?? []).filter(c => c.chapter === chId);
      if (mine.length) {
        const graphs = new Map(upstreamDocs(ctx).flatMap(([label, text, rel]) => diagramsOf(text).map(d => [`${label} ${d.id}`, { label, d, rel }])));
        carried.push('', '本章登记承接的上游图（写进下面这些小节，正文、表或图都可以，原图的关系不能丢）：');
        for (const source of new Set(mine.map(c => c.source))) {
          const gr = graphs.get(source);
          if (!gr) continue;
          const places = mine.filter(c => c.source === source).map(c => [c.at, c.under].filter(Boolean).join(' > ') || '本章开头');
          carried.push('', `- ${source}（${diagramTopic(gr.d)}）→ ${places.join('、')}；原件 ${gr.rel} 第 ${gr.d.at.from}–${gr.d.at.to} 行`, '', '````mermaid', ...gr.d.lines, '````');
        }
      }
    }
  } else {
    const cli = `node ${shellArg(ctx.scriptPath)}`;
    rows.push('NEXT: 十章均已写完——回看：核一级章沿合同、小节标题清晰、图前短导读且图后只补图外例外，沿「条件→行为→中间态→恢复→验收」核齐同一已定条件在正文、图和验收中的落点；'
      + `图一律交正式 Mermaid 给独立首审，处置完跑不带 \`--draft\` 的 \`${cli} check\` 与独立审查准备，审查通过后再跑 python ${shellArg(flowRel)} story --feature ${shellArg(ctx.args.feature)} --project-root ${shellArg(ctx.args.feature ? ctx.projectRoot : ctx.projectRoot)}`);
    rows.push(`INPUT: 回看清单（本输出下方）；当前 ${storyRel} 全文；${planExists ? `写作设计 ${planRel}；` : ''}${designStr}；材料 ${originals}；方法见 ${guide}`);
  }
  rows.push(`RESULT: ${result}`, ...basis);
  for (const w of warnings) rows.push(`  记一笔：${w}`);
  rows.push(...carried);
  if ((!planExists || !plan?.problems.length) && !left.length) rows.push('', ...recheckRows(recheckItems(ctx, plan, storyText)));
  return `${rows.join('\n')}\n`;
}

function groupedProblems(problems, marks) {
  const bounds = [{ from: 0, label: '其它' }].concat(marks.filter(m => m.from < problems.length));
  const out = [];
  for (let i = 0; i < bounds.length; i += 1) {
    const from = bounds[i].from, to = i + 1 < bounds.length ? bounds[i + 1].from : problems.length;
    if (to > from) out.push({ label: bounds[i].label, items: problems.slice(from, to) });
  }
  return out;
}

export function storyCheck(ctx, { registration = true, numbered = false, draft = false, languageOnly = false } = {}) {
  const hasState = Boolean(ctx.srcDir && fs.existsSync(path.join(ctx.srcDir, 'state.json')));
  const hasFlow = Boolean(ctx.flowPath && fs.existsSync(ctx.flowPath));
  const hasTemplate = Boolean(ctx.templatePath && fs.existsSync(ctx.templatePath));
  if (!languageOnly && registration && hasFlow && !hasState && !hasTemplate) requireLedgers(ctx);
  const problems = [], marks = [], notes = [], mark = label => marks.push({ from: problems.length, label });
  const canon = canonicalStoryBytes(ctx.featureRoot);
  if (canon.problems.length) fail(`读 story 之前要先还原正式形态（图块按源的 Mermaid），还原不了：\n  ${canon.problems.join('\n  ')}`);
  const storyText = canon.text === null ? null : canon.text.replace(/^\uFEFF/, '');
  if (storyText === null) fail(`读不到 ${ctx.storyPath}`);

  const sections = storySections(storyText), sectionText = new Map(sections.map(s2 => [s2.title, s2.text]));
  const isUnwritten = ch => Boolean(draft && ch && isUnwrittenChapter(sectionText.get(ch.title) ?? '', { appendix: Boolean(ch.appendix) }));
  const parsed = new Map(), viewOf = t => (parsed.has(t) ? parsed.get(t) : parsed.set(t, parseChapter(sectionText.get(t) ?? '')).get(t));
  const titles = sections.map(s2 => s2.title), want = (ctx.contract.chapters ?? []).map(c => c.title);
  let plan = null;

  if (!languageOnly) {
    mark('⓪a 声明的来源都在');
    { const out = sourceProblems(ctx); problems.push(...out.problems); notes.push(...out.notes); }

    mark('⓪b 台账没在登记之后被换过');
    if (registration) {
      if (hasFlow) problems.push(...ledgerDigestProblems(ctx), ...basisDriftProblems(ctx));
      else if (hasState) {
        const stRaw = readJson(path.join(ctx.srcDir, 'state.json'), null);
        if (stRaw?.story?.story_sha256) {
          if (canon.bytes) {
            const curHex = crypto.createHash('sha256').update(canon.bytes).digest('hex');
            const exp = String(stRaw.story.story_sha256);
            if (exp !== curHex && exp !== `sha256:${curHex}`) {
              problems.push('AR/story.md 在成文登记之后改过（与登记记下的指纹不同）——改完先 `story-cli review --prepare` 定稿复审并重新登记');
            }
          }
          problems.push(...basisDriftProblems(ctx));
        }
      }
    }

    mark('⓪c 写作设计');
    plan = hasTemplate || (registration && hasFlow && !hasState) ? readWritingPlan(ctx) : null;
    if (plan) problems.push(...plan.problems);

    mark('① 章标题与顺序');
    if (titles.join('\n') !== want.join('\n')) {
      const missing = want.filter(t => !titles.includes(t)), extra = titles.filter(t => !want.includes(t));
      problems.push(`story.md：章节标题与合同不一致：${missing.length ? `缺 ${missing.join('、')}` : ''}${extra.length ? ` 多 ${extra.join('、')}` : ''}${!missing.length && !extra.length ? '（顺序不对）' : ''}——章按章节合同登记的固定十章标题与顺序认`);
    }

    mark('①b 大标题带需求编号');
    const h1 = String(storyText).split(/\r?\n/).find(l => /^#\s+\S/.test(l.trim())), h1Text = h1 ? h1.trim().replace(/^#\s+/, '') : '';
    if (!h1Text) problems.push('story.md 第 1 行：没有大标题——归档件的大标题是 `# <需求编号> <需求名称>`');
    else if (!h1Text.includes(ctx.args.feature)) problems.push(`story.md 大标题：缺需求编号 ${ctx.args.feature}——归档件流转出去之后，读者靠这个编号回到需求系统；大标题的形态是 \`# <需求编号> <需求名称>\``);
    else if (!h1Text.replace(ctx.args.feature, '').trim()) {
      const h1Msg = `story.md 大标题：只有需求编号、没有需求名——只有编号，读者在需求系统外认不出这是哪件事；直接改 AR/story.md 第 1 行，写成 \`# ${ctx.args.feature} <需求名>\``;
      (draft ? notes : problems).push(h1Msg);
    }

    mark('①c 定稿标题字面编号');
    if (numbered) problems.push(...headingNumberProblems(storyText, ctx.contract.chapters ?? [], ctx.contract.heading_counters ?? []));

    mark('③ 验收编号落在验收章');
    problems.push(...(ctx.idShapes?.problems ?? []));
    const accCh = ctx.contract.chapters.find(c => c.acceptance);
    const accSec = accCh ? sections.find(s => normalizeHeading(s.title) === normalizeHeading(accCh.title)) : null;
    const keep = ctx.idShapes?.keep ?? [];
    if (!isUnwritten(accCh)) {
      if (keep.length && !keep.some(re => [...storyText.matchAll(re)].length)) {
        notes.push(`story.md：没有合同 id_shapes.keep 形态（${keep.map(re => re.source).join('、')}）的验收编号，验收编号全集这一条没有可核对象——上游用别的编号写法时，原始验收是否逐条承接由独立审查对照采用的原文判`);
      }
      for (const re of keep) {
        const inStory = new Set([...storyText.matchAll(re)].map(m => m[0]));
        if (!inStory.size) continue;
        if (!accSec) { problems.push(`story.md：有验收编号，却没有承担验收的那一章（本需求叫「${accCh?.title ?? '验收'}」）——验收编号按章节合同 id_shapes 认，出现过的都要落在验收章`); continue; }
        const missed = [...inStory].filter(id => !accSec.text.includes(id));
        if (missed.length) problems.push(`story.md「${accSec.title}」：没有出现验收编号 ${missed.join('、')}——正文里出现过的验收编号（按章节合同 id_shapes 认）都要在验收章里有`);
      }
    }

    mark('④ 图片身份');
    { const out = imageProblems(ctx, storyText, { allowUncited: draft }); problems.push(...out.problems); notes.push(...out.notes); }
  }

  mark('⑨ 归档件红线');
  const storyForPaths = redactMaterialLinks(storyText, ctx), storyLines = storyText.split(/\r?\n/);
  const zones = zonesByLine(storyLines), zoneHits = [], firstChapter = sections.length ? sections[0].at + 1 : storyLines.length + 1;
  const authored = (hits, what, hitOf) => hits.filter((h) => { const z = zones.get(h.line - 1); if (z) zoneHits.push({ zone: z, line: h.line, what, hit: hitOf(h) }); return !z && h.line < firstChapter; });
  if (!languageOnly) {
    const pathHits = authored(scanLocalPaths(storyForPaths, ctx.projectRoot), '仓内路径', h => h.path);
    if (pathHits.length) problems.push(`story.md 出现仓内路径 ${pathHits.length} 处：${formatHits(pathHits)}`);
  }

  const kEntries = activeKnowledgeEntries(ctx), redline = ctx.contract.language_redline ?? {}, appendix = appendixChapter(ctx.contract);
  mark('⑩ 语言红线');
  if (Array.isArray(redline.kinds) && redline.kinds.length) {
    const own = authored(scanLanguageRedline(storyForPaths, { kinds: redline.kinds, appendixTitle: appendix?.title, ruleIds: kEntries.map(e => e.id), projectRoot: ctx.projectRoot }), '', h => h);
    const groups = new Map();
    for (const h of own) { const key = `${h.kind}|${h.hint}`; if (!groups.has(key)) groups.set(key, []); groups.get(key).push(h); }
    for (const list of groups.values()) {
      const all = list.map(h => `${h.line} 行「${h.hits.join('」「')}」`).join('，');
      const why = [...new Set(list.map(h => h.why).filter(Boolean))].join('、');
      problems.push(`story.md 出现${list[0].label} ${list.length} 处（${all}）${why ? `，${why}` : ''}——${list[0].hint}`);
    }
  }

  if (!languageOnly) {
    mark('⑩b 机器区里的红线（改真源）');
    const byZone = new Map();
    for (const z of zoneHits) {
      const hit = typeof z.hit === 'string' ? { what: z.what, words: [z.hit] } : { what: z.hit.label, words: z.hit.hits };
      const raw = storyLines[z.line - 1] ?? '', row = raw.trim().startsWith('|') ? tableCells(raw)[0] : raw.trim().slice(0, 30);
      if (!byZone.has(z.zone.name)) byZone.set(z.zone.name, { source: z.zone.source, items: [] });
      byZone.get(z.zone.name).items.push(`${z.line} 行${hit.what}「${hit.words.join('」「')}」（那一行：${row}）`);
    }
    for (const [name, { source, items }] of byZone) {
      problems.push(`${source}（投影到 story.md 附录「${name}」）：有 ${items.length} 处红线：${items.slice(0, 5).join('；')}${items.length > 5 ? ' …' : ''}——附录机器区由 \`story-cli project\` 从真源按行投影，问题出在真源里对应的那几行；手改机器区会被下一次投影覆盖`);
    }
  }

  mark('⑪ 章内判据（直接在 AR/story.md 修正已写章节，再运行 `story-cli project` 与 `check`）');
  for (const ch of ctx.contract.chapters ?? []) {
    const text = sectionText.get(ch.title);
    if (text === undefined || isUnwritten(ch)) continue;
    const planned = plan ? { ...ch, structure: selectedStructure(plan, ch.id) } : ch;
    const head = sections.find(s2 => s2.title === ch.title)?.at ?? 0;
    problems.push(...chapterProblems(ctx, planned, text, () => viewOf(ch.title), n => `story.md「${ch.title}」第 ${head + 1 + n} 行`, { languageOnly }));
  }
  if (languageOnly) return { problems, marks, notes, chapters: sections.length };
  const preamble = storyText.split(/\r?\n##\s/)[0];
  problems.push(...placeholderProblems(preamble, 'story.md 大标题一段'));
  if (pendingChapters(preamble).length) problems.push('story.md 大标题一段：还带着待写 marker——正文之前不能留待写记号');

  mark('⑫ 附录结构');
  if (!appendix || !isUnwritten(appendix)) {
    problems.push(...appendixStructureProblems(ctx, sections, viewOf));
    if (plan) problems.push(...appendixBasisProblems(ctx, plan));
  }
  mark('⑫b 机器区与真源一致');
  problems.push(...appendixZoneProblems(ctx, storyText));
  mark('⑫c 材料清单');
  if (!appendix || !isUnwritten(appendix)) {
    const out = materialListProblems(ctx, storyText); problems.push(...out.problems); notes.push(...out.notes);
  }
  mark('⑫d 上游图承接');
  const chById = new Map((ctx.contract.chapters ?? []).map(c => [c.id, c]));
  for (const c of plan ? carryTargets(plan, storyText) : []) {
    if (!isUnwritten(chById.get(c.chapter)) && c.problem) {
      problems.push(`写作设计登记 ${c.source} 由「${c.where}」承接：${c.problem}——这一节要讲出那张图的关系（正文、表或图都可以），或在写作设计里改登记位置`);
    }
  }
  mark('⑫e 正式稿不带本地阅读图');
  problems.push(...strayReadingLinks(ctx, storyText));
  mark('⑮ AR 根下只有交付文档');
  problems.push(...strayFileProblems(ctx));
  return { problems, marks, notes, chapters: sections.length };
}

export async function cmdCheck(ctx, { registering = Boolean(ctx.args.registering) } = {}) {
  const draft = Boolean(ctx.args.draft);
  if (draft && (ctx.args.deliver || registering)) fail('check：--draft 仅用于撰写中途增量检查，不能与 --deliver 或 --registering 同时使用');
  const { problems, marks, notes, chapters } = storyCheck(ctx, {
    registration: !registering && !draft, numbered: Boolean(registering || ctx.args.deliver), draft,
  });
  if (ctx.args.deliver) {
    const hasFlow = Boolean(ctx.flowPath && fs.existsSync(ctx.flowPath));
    const hasState = Boolean(ctx.srcDir && fs.existsSync(path.join(ctx.srcDir, 'state.json')));
    if (!hasFlow && hasState) {
      const st = readJson(path.join(ctx.srcDir, 'state.json'), null);
      if (!st?.story?.registered_at || !st?.story?.story_sha256) {
        marks.push({ from: problems.length, label: '⑭ 交付门' });
        problems.push('尚未登记当前正式 Story（AR/story-src/state.json 缺有效 story 登记）');
      }
    } else {
      const delivery = await deliveryProblems(ctx);
      marks.push({ from: problems.length, label: '⑭ 交付门' });
      problems.push(...delivery.problems); notes.push(...delivery.notes);
    }
  }
  if (ctx.args.json) {
    process.stdout.write(`${JSON.stringify({ ok: problems.length === 0, deliver: Boolean(ctx.args.deliver), chapters, notes, problems })}\n`);
    if (problems.length) process.exitCode = 1;
    return;
  }
  if (notes.length) { process.stdout.write('[story check] 记一笔（不拦）：\n'); notes.forEach(n => process.stdout.write(`  · ${n}\n`)); }
  if (problems.length) {
    const groups = groupedProblems(problems, marks);
    process.stderr.write(`[story check] ${problems.length} 处未通过，分属 ${groups.length} 类：\n`);
    for (const g of groups) process.stderr.write(`  [${g.label}] ${g.items.length} 处\n`);
    process.stderr.write('\n');
    let n = 0;
    for (const g of groups) {
      process.stderr.write(`  [${g.label}]\n`);
      for (const item of g.items) process.stderr.write(`  ${++n}. ${item}\n`);
    }
    throw new CommandFailure('check 未通过');
  }
  process.stdout.write(`[story check] 通过：${chapters} 章\n`);
  if (ctx.args.deliver) process.stdout.write(deliveryNextSteps(ctx));
}
