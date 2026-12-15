/**
 * Story 全篇/章内确定性检查、归档件语言/路径/图片红线、以及成文阶段首屏续行卡。
 */
import * as crypto from 'node:crypto';
import * as fs from 'node:fs';
import * as path from 'node:path';
import { relDisplay } from '../../../../hooks/shared/paths.mjs';
import {
  EMPTY_SECTION_TEXT, appendixChapter,
  appendixStructureProblems, appendixZoneProblems, authoredText, chapterStructureProblems,
  headingNumberProblems, isUnwrittenChapter, norm, normalizeHeading, parseChapter,
  pendingChapters, storySections, tableCells, zonesByLine, placeholderProblems,
} from './story-doc.mjs';
import {
  canonicalStoryBytes, chapterImageProblems, imageProblems, strayReadingLinks,
} from './figures.mjs';
import {
  CommandFailure, fail, loadStateForFeature, resolveProjectPaths,
} from './next-driver.mjs';
import { checkStoryReview, computeReviewIdentity, isRegistrationCurrent } from './review.mjs';
import {
  basisDriftProblems, materialListProblems,
  redactMaterialLinks, sourceProblems,
} from './materials.mjs';

const AR_ROOT_FILES = ['design.md', 'story.md'];

function strayFileProblems(ctx) {
  const arDir = path.join(ctx.featureRoot, 'AR');
  if (!fs.existsSync(arDir)) return [];
  return fs.readdirSync(arDir, { withFileTypes: true })
    .filter(e => e.isFile() && !AR_ROOT_FILES.includes(e.name) && e.name !== ctx.contract.local_reading_entry)
    .map(e => `AR/${e.name} 不该在这一层——AR 根下的独立文件按白名单判，只有交付文档与单据身份（${AR_ROOT_FILES.join('、')}），辅助件的落点是 AR/story-src/；目录不受这条限制`);
}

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

function chapterProblems(ctx, chapter, candidateBody, getView = null, where = null) {
  const out = [], body = String(candidateBody ?? ''), at = where ?? (n => `「${chapter.title}」第 ${n} 行`);
  const bodyLines = body.split(/\r?\n/), zones = zonesByLine(bodyLines), line = n => at(n - 1);
  const text = [`## ${chapter.title}`, ...bodyLines.map((l, i) => (zones.has(i) ? '' : l))].join('\n');
  const scan = redactMaterialLinks(text, ctx);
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
  for (const t of view.tables ?? []) {
    if (zones.has(t.line)) continue;
    const hasData = (t.rows ?? []).some(r => r.some(c => {
      const v = String(c ?? '').replace(/<!--[\s\S]*?-->/g, '').trim();
      return Boolean(v) && !/^[—\-]+$/.test(v);
    }));
    if (!hasData) {
      out.push(`${at(t.line + 1)}：这张表只写了表头（${t.header.join(' | ')}），没有数据行——有实际内容时按表头逐行填写，不需要这张表时删去空表或改写为适用说明`);
    }
  }
  for (const h of scanBrokenImages(body, path.dirname(ctx.storyPath))) {
    out.push(`${at(h.line)}：图片引用「${h.path}」按 AR/story.md 所在目录解析不到文件——归档件里的图按这个相对路径打开`);
  }
  out.push(...chapterImageProblems(ctx, text, line));
  for (const h of scanLocalPaths(scan, ctx.projectRoot)) {
    out.push(`${line(h.line)}：含仓内路径「${h.path}」——评审人手上没有这个仓，仓内路径在归档件里打不开；材料清单里的原文链接是唯一允许的位置`);
  }
  return out;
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

export function storyCheck(ctx, { registration = true, numbered = false, draft = false, skipNativeZones = false } = {}) {
  const stateLoad = loadStateForFeature({
    ...resolveProjectPaths(ctx.projectRoot, ctx.args.feature),
    statePath: path.join(ctx.srcDir, 'state.json'),
    legacyFlowPath: ctx.flowPath,
    ...(ctx.featureRoot ? { stateRel: relDisplay(ctx.projectRoot, path.join(ctx.srcDir, 'state.json')), legacyFlowRel: relDisplay(ctx.projectRoot, ctx.flowPath) } : {}),
  });
  const problems = [], marks = [], notes = [], mark = label => marks.push({ from: problems.length, label });
  const canon = canonicalStoryBytes(ctx.featureRoot);
  if (canon.problems.length) fail(`读 story 之前要先还原正式形态（图块按源的 Mermaid），还原不了：\n  ${canon.problems.join('\n  ')}`);
  const storyText = canon.text === null ? null : canon.text.replace(/^\uFEFF/, '');
  if (storyText === null) fail(`读不到 ${ctx.storyPath}`);

  const sections = storySections(storyText), sectionText = new Map(sections.map(s2 => [s2.title, s2.text]));
  const isUnwritten = ch => Boolean(draft && ch && isUnwrittenChapter(sectionText.get(ch.title) ?? '', { appendix: Boolean(ch.appendix) }));
  const parsed = new Map(), viewOf = t => (parsed.has(t) ? parsed.get(t) : parsed.set(t, parseChapter(sectionText.get(t) ?? '')).get(t));
  const titles = sections.map(s2 => s2.title), want = (ctx.contract.chapters ?? []).map(c => c.title);

  if (true) {
    mark('⓪a 声明的来源都在');
    { const out = sourceProblems(ctx); problems.push(...out.problems); notes.push(...out.notes); }

    mark('⓪b 台账没在登记之后被换过');
    if (registration) {
      if (!stateLoad.ok) problems.push(`${stateLoad.error?.path ?? 'AR/story-src/state.json'}：${stateLoad.error?.observed || stateLoad.error?.rule || '状态文件无效'}`);
      else if (stateLoad.state?.story?.story_sha256) {
        const stRaw = stateLoad.state;
        if (canon.bytes) {
          const curHex = crypto.createHash('sha256').update(Buffer.from((canon.text ?? canon.bytes.toString('utf8')).replace(/^\uFEFF/, '').replace(/\r\n/g, '\n'), 'utf8')).digest('hex');
          const exp = String(stRaw.story.story_sha256);
          if (exp !== curHex && exp !== `sha256:${curHex}`) {
            problems.push('AR/story.md 在成文登记之后改过（与登记记下的指纹不同）——改完先 `story-cli review --prepare` 定稿复审并重新登记');
          }
        }
        problems.push(...basisDriftProblems(ctx));
      }
    }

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
  const pathHits = authored(scanLocalPaths(storyForPaths, ctx.projectRoot), '仓内路径', h => h.path);
  if (pathHits.length) problems.push(`story.md 出现仓内路径 ${pathHits.length} 处：${formatHits(pathHits)}`);

  const appendix = appendixChapter(ctx.contract);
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

  mark('⑪ 章内判据（直接在 AR/story.md 修正已写章节，再运行 `story-cli project` 与 `check`）');
  for (const ch of ctx.contract.chapters ?? []) {
    const text = sectionText.get(ch.title);
    if (text === undefined || isUnwritten(ch)) continue;
    const head = sections.find(s2 => s2.title === ch.title)?.at ?? 0;
    problems.push(...chapterProblems(ctx, ch, text, () => viewOf(ch.title), n => `story.md「${ch.title}」第 ${head + 1 + n} 行`));
  }
  const preamble = storyText.split(/\r?\n##\s/)[0];
  problems.push(...placeholderProblems(preamble, 'story.md 大标题一段'));
  if (pendingChapters(preamble).length) problems.push('story.md 大标题一段：还带着待写 marker——正文之前不能留待写记号');

  mark('⑫ 附录结构');
  if (!appendix || !isUnwritten(appendix)) {
    problems.push(...appendixStructureProblems(ctx, sections, viewOf));
  }
  mark('⑫b 机器区与真源一致');
  if (!skipNativeZones) problems.push(...appendixZoneProblems(ctx, storyText));
  mark('⑫c 材料清单');
  if (!appendix || !isUnwritten(appendix)) {
    const out = materialListProblems(ctx, storyText); problems.push(...out.problems); notes.push(...out.notes);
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
    const stateLoad = loadStateForFeature({
      ...resolveProjectPaths(ctx.projectRoot, ctx.args.feature),
      statePath: path.join(ctx.srcDir, 'state.json'),
      legacyFlowPath: ctx.flowPath,
      ...(ctx.featureRoot ? { stateRel: relDisplay(ctx.projectRoot, path.join(ctx.srcDir, 'state.json')), legacyFlowRel: relDisplay(ctx.projectRoot, ctx.flowPath) } : {}),
    });
    if (!stateLoad.ok) {
      marks.push({ from: problems.length, label: '⑭ 交付门' });
      problems.push(`${stateLoad.error?.path ?? 'AR/story-src/state.json'}：${stateLoad.error?.observed || stateLoad.error?.rule || '状态文件无效'}`);
    } else {
      const st = stateLoad.state;
      const paths = resolveProjectPaths(ctx.projectRoot, ctx.args.feature);
      const id = computeReviewIdentity(ctx.projectRoot, ctx.args.feature);
      const rev = checkStoryReview(ctx.projectRoot, ctx.args.feature, id);
      if (!st?.story?.registered_at || !st?.story?.story_sha256) {
        marks.push({ from: problems.length, label: '⑭ 交付门' });
        problems.push('尚未登记当前正式 Story（AR/story-src/state.json 缺有效 story 登记）');
      } else if (!rev.deliverable) {
        marks.push({ from: problems.length, label: '⑭ 交付门' });
        problems.push(...rev.problems);
      } else if (!isRegistrationCurrent(paths, st, id, rev)) {
        marks.push({ from: problems.length, label: '⑭ 交付门' });
        problems.push('当前正式稿、蓝图、图资产或审查身份与最近一次正式登记不一致，请重审后重新运行 publish --register');
      }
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
  if (ctx.args.deliver) {
    const canon = canonicalStoryBytes(ctx.featureRoot);
    const svgActive = Boolean(canon && !canon.problems.length && canon.bytes && !fs.readFileSync(ctx.storyPath).equals(canon.bytes));
    const remote = String(ctx.args.feature ?? '').startsWith('AR');
    process.stdout.write(svgActive
      ? `\n[story-cli check] SVG 阅读视图激活：先 \`story-cli view --mode mermaid\` 再经 \`story-cli dispatch\` / \`next\` 核定当前归属并制备短 CU 请求（${remote ? '系统' : '本地'}需求）。\n`
      : `\n[story-cli check] 交付门通过（${remote ? '系统' : '本地'}需求）；已有运行或请求先取当前持有者的下一动作，否则经 \`story-cli dispatch\` 制备 \`cu-requirement.md\` 后走原生 \`goal-mode-entry.ts --prepare-scope\`（或相应 \`--prepare-run\` / \`--freeze-scope\`）。\n`);
  }
}
