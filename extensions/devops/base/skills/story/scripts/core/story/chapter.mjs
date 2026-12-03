/**
 * 章内确定性判据与成文首屏接续 —— 直接在 `AR/story.md` 成文、随时 `project` 与 `check --draft` 的唯一共用层。
 *
 * `chapterProblems` 由全篇 `check` 按已写章节调用；`nextSteps` 根据 `AR/story.md` 当前待写章与映射卡
 * 给出首屏前三行 NEXT / INPUT / RESULT。
 */
import * as fs from 'node:fs';
import * as path from 'node:path';
import { chapterStructureProblems } from './chapter-contract.mjs';
import {
  authoredText, DIAGRAM_LANGS, EMPTY_SECTION_TEXT, norm, normalizeHeading,
  parseChapter, pendingChapters, placeholderProblems, zonesByLine,
} from './document.mjs';
import { activeKnowledgeEntries, shellArg } from './context.mjs';
import { designSource } from './design-source.mjs';
import { appendixChapter } from './appendix.mjs';
import { adoptedUpstreamTexts, redactMaterialLinks, relFromFeature, sourceStatus, upstreamDocs } from './sources.mjs';
import { scanBrokenImages, scanLanguageRedline, scanLocalPaths } from './language.mjs';
import { chapterImageProblems, diagramsOf, diagramTopic } from './images.mjs';
import { sectionGuidance } from './writing-plan.mjs';
import { recheckItems, recheckRows } from './recheck.mjs';
import { readingWork } from './figure-view.mjs';
import { baseRoot, relDisplay } from '../../../../../hooks/shared/paths.mjs';

/** 画图围栏内部挖空之后的正文 —— 上游图中的节点名不按仓内工作编号拦截。 */
function withoutDiagramBodies(view) {
  const lines = view.text.split(/\r?\n/);
  for (const f of view.fences ?? []) {
    if (!DIAGRAM_LANGS.has(f.lang)) continue;
    for (let i = f.from; i <= f.to && i < lines.length; i++) lines[i] = '';
  }
  return lines.join('\n');
}

/** 小节这一层一眼看得见的两件事：同名小节出现两处、小节标题下什么都没有。 */
function sectionShapeProblems(title, view) {
  const out = [];
  const seen = new Set();
  for (const s of view.sections ?? []) {
    if (seen.has(s.name)) {
      out.push(`「${title}」：有两个「${s.raw}」小节——小节按标题名认，同名的两节读者分不清哪一节讲哪件事`);
    }
    seen.add(s.name);
    const drawn = (view.fences ?? []).some(f => f.from > s.from && f.from < s.to);
    if (!drawn && !s.body.some(line => line.trim())) {
      out.push(`「${title}」：「${s.raw}」小节下面没有正文也没有图——只有标题的小节读者读不到内容`);
    }
  }
  return out;
}

/**
 * 这一章自己能确定的那几条判据 —— 由全篇 `check`（含 `--draft` 已写章节）调用。
 */
export function chapterProblems(ctx, chapter, candidateBody, getView = null, where = null, lineBody = null) {
  const out = [];
  const body = String(candidateBody ?? '');
  const lines = lineBody === null ? body : String(lineBody);
  const at = where ?? (n => `「${chapter.title}」第 ${n} 行`);
  const authored = authoredText(body);
  if (!norm(authored) || norm(authored) === norm(EMPTY_SECTION_TEXT)) {
    return [`「${chapter.title}」：${norm(authored) ? `只写了通用空句「${EMPTY_SECTION_TEXT}」` : '只有标题没有正文'}——不涉及的章也在原位写明本需求不适用的具体依据，不能交空章或无依据空句`];
  }
  const view = getView ? getView() : parseChapter(body);
  for (const f of (lineBody === null ? view : parseChapter(lines)).fences ?? []) {
    if (f.closed) continue;
    out.push(`${at(f.from + 1)}：围栏没有闭合`
      + '——同种标记、不短于开启标记、标记之后到行末只有空白，才算关上；没关上时之后的正文都算在围栏里');
  }
  out.push(...placeholderProblems(lines, '', at));
  if (pendingChapters(body).length) {
    out.push(`「${chapter.title}」：还带着待写 marker——它是骨架给这一章留的记号，带着它的章按「还没写」计`);
  }
  if (!chapter.reason || chapter.appendix) out.push(...chapterStructureProblems(chapter, view));
  out.push(...sectionShapeProblems(chapter.title, view));
  const upstream = ctx.idShapes?.drop?.length ? adoptedUpstreamTexts(ctx) : [];
  const fromUpstream = id => upstream.some(t => new RegExp(
    `(?<![A-Za-z0-9-])${id.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}(?![A-Za-z0-9])`).test(t));
  for (const re of ctx.idShapes?.drop ?? []) {
    const hits = [...withoutDiagramBodies(view).matchAll(re)].map(m => m[0]).filter(id => !fromUpstream(id));
    if (!hits.length) continue;
    out.push(`「${chapter.title}」：出现了仓内工作编号 ${[...new Set(hits)].slice(0, 6).join('、')}`
      + '——编号形态按章节合同 id_shapes 判（图的围栏里不判），评审人手上没有这些编号的对照');
  }
  for (const h of scanBrokenImages(lines, path.dirname(ctx.storyPath), fs, path)) {
    out.push(`${at(h.line)}：图片引用「${h.path}」按 AR/story.md 所在目录解析不到文件——归档件里的图按这个相对路径打开`);
  }
  out.push(...chapterLineProblems(ctx, chapter, lines, at));
  return out;
}

/** 本章正文逐行能判的红线：仓内路径、语言红线、图片身份。 */
function chapterLineProblems(ctx, chapter, body, at) {
  const out = [];
  const zones = zonesByLine(body.split(/\r?\n/));
  const text = [`## ${chapter.title}`, ...body.split(/\r?\n/).map((l, i) => (zones.has(i) ? '' : l))].join('\n');
  const line = n => at(n - 1);
  out.push(...chapterImageProblems(ctx, text, line));
  const scan = redactMaterialLinks(text, ctx);
  for (const h of scanLocalPaths(scan, ctx.projectRoot)) {
    out.push(`${line(h.line)}：含仓内路径「${h.path}」——评审人手上没有这个仓，仓内路径在归档件里打不开；`
      + '材料清单里的原文链接是唯一允许的位置');
  }
  const redline = ctx.contract.language_redline ?? {};
  if (Array.isArray(redline.kinds) && redline.kinds.length) {
    const hits = scanLanguageRedline(scan, { kinds: redline.kinds, appendixTitle: appendixChapter(ctx.contract)?.title,
      ruleIds: activeKnowledgeEntries(ctx).map(e => e.id), projectRoot: ctx.projectRoot });
    for (const h of hits) {
      out.push(`${line(h.line)}：${h.label}「${h.hits.join('」「')}」${h.why ? `${h.why}` : ''}——${h.hint}`);
    }
  }
  return out;
}

/**
 * 首屏接续 —— 前三行固定 NEXT / INPUT / RESULT，直接围绕 `AR/story.md`、`story-build project` 与 `check --draft`。
 */
export function nextSteps(ctx, storyText, result, { warnings = [], plan = null, docs = null } = {}) {
  const left = pendingChapters(storyText);
  const storyRel = relFromFeature(ctx, ctx.storyPath);
  const planRel = relFromFeature(ctx, ctx.templatePath);
  const guide = relDisplay(ctx.projectRoot, path.join(baseRoot(ctx.projectRoot), 'skills', 'story', 'phases', 'story-write.md'));
  const svgRef = relDisplay(ctx.projectRoot, path.join(baseRoot(ctx.projectRoot), 'skills', 'story', 'reference', 'svg.md'));
  const flowRel = relDisplay(ctx.projectRoot, path.join(path.dirname(ctx.scriptPath), 'story_flow.py'));
  const design = designInput(ctx);
  const originals = (docs ?? sourceStatus(ctx).docs).map(d => d.rel).join('、');
  const rows = [];
  const basis = [];
  const carried = [];
  if (plan?.problems.length) {
    rows.push(`NEXT: 先写整篇写作设计 ${planRel}——30–50 行表达与映射卡，一级章沿合同，只登记关键小节的载体/拟增强图、上游图承接与蓝图地址映射（不要求逐章预写）；`
      + '先定读者最易选错的去向，再看现有图表是否已讲清（图表达关系、表答条件、短句或列表补单一事实，同一事实由一个主载体负责），写阅读主线与关键小节映射；写完重跑'
      + ` node ${shellArg(ctx.scriptPath)} skeleton --feature ${shellArg(ctx.args.feature)}`
      + ` --project-root ${shellArg(ctx.projectRoot)}`);
    rows.push(`INPUT: ${planRel}；${design}；材料 ${originals}；需求分析 `
      + `${relFromFeature(ctx, path.join(ctx.srcDir, 'init-analysis.md'))}；方法见 ${guide} 的「四、动笔前：先设计表达」`);
  } else if (left.length) {
    const title = left[0];
    const ch = (ctx.contract.chapters ?? []).find(c => normalizeHeading(c.title) === normalizeHeading(title));
    const chId = ch?.id ?? title;
    const questions = ch?.questions?.length ? `（本章读者问题：${ch.questions.join('；')}）` : '';
    const boundary = ch?.boundary ? `；完整细则主责：${ch.boundary}` : '';
    rows.push(`NEXT: 直接在 ${storyRel} 写「${title}」（还剩 ${left.length} 章带待写标记：${left.join('、')}）——`
      + `按业务关系替换该章的待写标记（不动附录 \`<!-- story-build:... -->\` 机器注释区）${questions}${boundary}；`
      + `撰写中途随时跑 node ${shellArg(ctx.scriptPath)} project --feature ${shellArg(ctx.args.feature)}`
      + ` --project-root ${shellArg(ctx.projectRoot)} 同步正式图块编号、附录机器投影与章节序号，并跑`
      + ` node ${shellArg(ctx.scriptPath)} check --draft --feature ${shellArg(ctx.args.feature)}`
      + ` --project-root ${shellArg(ctx.projectRoot)} 检查已写章节`);
    rows.push(`INPUT: ${storyRel}；${planRel} 里「${chId}」的映射与依据；${design}；材料 ${originals}；方法见 ${guide} 的「五、直接成文与断点续写」`);
    basis.push(...chapterBasis(ctx, plan, chId));
    carried.push(...carryRows(ctx, plan, chId));
  } else {
    const work = readingWork(ctx.featureRoot);
    rows.push('NEXT: 十章均已写完——回看：核一级章沿合同、小节标题清晰可定位、图前短导读且图后只补图外例外、移走其他段重复叙事，沿「条件→行为→中间态→恢复→验收」核齐同一已定条件在受影响的正文、图和验收中的落点，'
      + '并逐条处置下面的回看清单（已有设计明确而稿件漏写的直接改 `AR/story.md`，依据确实互斥或设计缺口回蓝图负责方，附录投影源改在负责的蓝图，映射卡错了同步改映射卡；想再看一次再跑 skeleton）；'
      + `图源写定后逐张按 ${svgRef}「值不值得做」核图义并决定是否制作同图增强 SVG，值得做就在本轮定稿前过独审，原图已清楚就保留（零已开图审工作不等于已判断全部图）`
      + (work.complete ? '' : `（已开始的还没做完：${work.next}）`)
      + `；处置完跑不带 \`--draft\` 的 \`story-build check\` 与定稿准备（\`story-build review --action prepare --reader task|unavailable\`），审查通过后再跑 python ${shellArg(flowRel)} story`
      + ` --feature ${shellArg(ctx.args.feature)} --project-root ${shellArg(ctx.projectRoot)}`);
    rows.push(`INPUT: 回看清单（本输出下方）；当前 ${storyRel} 全文；写作设计 ${planRel}；${design}；材料 ${originals}；来源初筛 `
      + `${relFromFeature(ctx, path.join(ctx.srcDir, 'init-analysis.md'))}；方法见 ${guide} 的「六、回看」`);
  }
  rows.push(`RESULT: ${result}`, ...basis);
  for (const w of warnings) rows.push(`  记一笔：${w}`);
  rows.push(...carried);
  if (!plan?.problems.length && !left.length) rows.push('', ...recheckRows(recheckItems(ctx, plan, storyText)));
  return `${rows.join('\n')}\n`;
}

/** 当前设计的位置（同一次读到的投影、蓝图 id 与 revision、canonical）与它采用的材料版本；设计读不出就写缺口。 */
function designInput(ctx) {
  const src = designSource(ctx);
  const design = src.ref ? `当前设计投影 ${src.projection}（蓝图 ${src.ref.blueprint_id} r${src.ref.revision}，本体 ${src.canonical}）`
    : `当前设计读不出（${src.problems.join('；')}）`;
  const versions = src.adopted?.own?.versions ?? [];
  const answers = [...new Set([
    ...(src.adopted?.answers ?? src.answers?.files ?? []).map(a => a.path),
    ...(src.adopted?.own?.answers ?? []).map(a => a.path),
  ].filter(Boolean))];
  return `${design}；设计采用的材料版本 ${versions.join('、') || '（没有）'}${answers.length ? `；人答 ${answers.join('、')}` : ''}`;
}

/** 写作设计里本章各处的依据原文与本轮变动提示。 */
function chapterBasis(ctx, plan, chapterId) {
  const g = sectionGuidance(ctx, plan, chapterId);
  const head = [`  ${g.header}`];
  if (!g.basisLines.length) return [...head, `  本章依据：写作设计「${chapterId}」没有登记依据——按当前设计与来源写，不等于本章不涉及`];
  const extra = g.sections.flatMap(s => s.rechecks.map(r => `  本节待核 ${s.label}：${r}`));
  return [...head, ...g.basisLines, ...extra];
}

/** 写作设计登记由这一章承接的上游图：原图全文、原件位置与要落的小节，同一张只给一次。 */
function carryRows(ctx, plan, chapterId) {
  const mine = (plan?.carry ?? []).filter(c => c.chapter === chapterId);
  if (!mine.length) return [];
  const graphs = new Map(upstreamDocs(ctx).flatMap(([label, text, rel]) => diagramsOf(text).map(d => [`${label} ${d.id}`, { label, d, rel }])));
  const rows = ['', '本章登记承接的上游图（写进下面这些小节，正文、表或图都可以，原图的关系不能丢）：'];
  for (const source of new Set(mine.map(c => c.source))) {
    const g = graphs.get(source);
    if (!g) continue;
    const places = mine.filter(c => c.source === source).map(c => [c.at, c.under].filter(Boolean).join(' > ') || '本章开头');
    rows.push('', `- ${source}（${diagramTopic(g.d)}）→ ${places.join('、')}；原件 ${g.rel} 第 ${g.d.at.from}–${g.d.at.to} 行`,
      '', '````mermaid', ...g.d.lines, '````');
  }
  return rows;
}
