/**
 * 全篇 check 的调度与归组 —— 这一份 story 能不能交出去。
 *
 * 这里只做三件事：把全篇读一遍（章序、大标题、验收编号这类**跨章才判得了**的事）、
 * 按职责去各模块要问题、把问题按判据类分组打印。逐域的判据一条也不在这里实现：
 * 附录的归附录、图片的归图片、来源的归来源、章内的归 chapter——同一个错由两处判，
 * 作者会收到两条说法不同的报错。
 */
import { chapterProblems } from './chapter.mjs';
import { carryTargets, readWritingPlan, selectedStructure } from './writing-plan.mjs';
import {
  appendixBasisProblems, appendixChapter, appendixStructureProblems, appendixZoneProblems,
} from './appendix.mjs';
import { basisDriftProblems } from './design-source.mjs';
import {
  activeKnowledgeEntries, CommandFailure, fail, ledgerDigestProblems, readText, requireLedgers,
  strayFileProblems,
} from './context.mjs';
import { deliveryNextSteps, deliveryProblems } from './delivery.mjs';
import {
  headingNumberProblems, isUnwrittenChapter, normalizeHeading, parseChapter, pendingChapters, placeholderProblems,
  storySections, tableCells, zonesByLine,
} from './document.mjs';
import { canonicalStoryBytes, strayReadingLinks } from './figure-view.mjs';
import { imageProblems } from './images.mjs';
import { materialListProblems, redactMaterialLinks, sourceProblems } from './sources.mjs';
import {
  formatHits, scanLanguageRedline, scanLocalPaths,
} from './language.mjs';

function groupedProblems(problems, marks) {
  // 第一个戳之前也可能有报错（判据类之外的前置校验），给它一个兜底类，
  // 这样下面一个循环就覆盖全部，不会有谁掉出去。
  const bounds = [{ from: 0, label: '其它' }]
    .concat(marks.filter(m => m.from < problems.length));
  const out = [];
  for (let i = 0; i < bounds.length; i += 1) {
    const from = bounds[i].from;
    const to = i + 1 < bounds.length ? bounds[i + 1].from : problems.length;
    if (to <= from) continue;                       // 这一类这次没报错
    out.push({ label: bounds[i].label, items: problems.slice(from, to) });
  }
  return out;
}

/**
 * 全篇确定性判据算一遍，不打印、不退出：`check` 打印它，独立审查准备前要它先过。
 *
 * `registration` 为假时不核「登记之后改过没有」：准备审查的正是登记之后改过、要重新审查的那一份。
 *
 * @returns {{problems: string[], marks: {from: number, label: string}[], notes: string[], chapters: number}}
 */
export function storyCheck(ctx, { registration = true, numbered = false, draft = false } = {}) {
  // 起步先判台账在不在：删掉一件再跑，后面每一条判据都只是「依据不全」的余波。
  requireLedgers(ctx);
  const problems = [];
  // 判据类的分组戳：只影响输出怎么排，不影响判定。
  const marks = [];
  const mark = (label) => marks.push({ from: problems.length, label });
  // 记一笔但不拦：定稿之后材料继续演化是正常的，读者该知道，但它不是错。
  const notes = [];
  const canon = canonicalStoryBytes(ctx.featureRoot);
  if (canon.problems.length) fail(`读 story 之前要先还原正式形态（图块按源的 Mermaid），还原不了：\n  ${canon.problems.join('\n  ')}`);
  const storyText = canon.text === null ? null : canon.text.replace(/^\uFEFF/, '');
  if (storyText === null) fail(`读不到 ${ctx.storyPath}`);

  const sections = storySections(storyText);
  const sectionText = new Map(sections.map(s2 => [s2.title, s2.text]));
  const isUnwritten = (ch) => Boolean(draft && ch && isUnwrittenChapter(sectionText.get(ch.title) ?? '', { appendix: Boolean(ch.appendix) }));
  const parsed = new Map();
  const viewOf = (title) => {
    if (!parsed.has(title)) parsed.set(title, parseChapter(sectionText.get(title) ?? ''));
    return parsed.get(title);
  };
  const titles = sections.map(s2 => s2.title);
  const want = (ctx.contract.chapters ?? []).map(c => c.title);

  mark('⓪a 声明的来源都在');
  {
    const out = sourceProblems(ctx);
    problems.push(...out.problems);
    notes.push(...out.notes);
  }

  mark('⓪b 台账没在登记之后被换过');
  if (registration) problems.push(...ledgerDigestProblems(ctx), ...basisDriftProblems(ctx));

  mark('⓪c 写作设计');
  const plan = readWritingPlan(ctx);
  if (plan) problems.push(...plan.problems);

  mark('① 章标题与顺序');
  if (titles.join(String.fromCharCode(10)) !== want.join(String.fromCharCode(10))) {
    const missing = want.filter(t => !titles.includes(t));
    const extra = titles.filter(t => !want.includes(t));
    problems.push(`story.md：章节标题与合同不一致：${missing.length ? `缺 ${missing.join('、')}` : ''}`
      + `${extra.length ? ` 多 ${extra.join('、')}` : ''}`
      + `${!missing.length && !extra.length ? '（顺序不对）' : ''}`
      + '——章按章节合同登记的固定十章标题与顺序认');
  }

  mark('①b 大标题带需求编号');
  const h1 = String(storyText).split(/\r?\n/).find(l => /^#\s+\S/.test(l.trim()));
  const h1Text = h1 ? h1.trim().replace(/^#\s+/, '') : '';
  if (!h1Text) {
    problems.push('story.md 第 1 行：没有大标题——归档件的大标题是 `# <需求编号> <需求名称>`');
  } else if (!h1Text.includes(ctx.args.feature)) {
    problems.push(`story.md 大标题：缺需求编号 ${ctx.args.feature}`
      + '——归档件流转出去之后，读者靠这个编号回到需求系统；大标题的形态是 `# <需求编号> <需求名称>`');
  } else if (!h1Text.replace(ctx.args.feature, '').trim()) {
    const h1Msg = 'story.md 大标题：只有需求编号、没有需求名'
      + '——只有编号，读者在需求系统外认不出这是哪件事；名称取自需求详情，本地单是需求方给的名称：'
      + `直接改 AR/story.md 第 1 行，写成 \`# ${ctx.args.feature} <需求名>\``;
    if (draft) notes.push(h1Msg);
    else problems.push(h1Msg);
  }

  mark('①c 定稿标题字面编号');
  if (numbered) {
    problems.push(...headingNumberProblems(storyText, ctx.contract.chapters ?? [], ctx.contract.heading_counters ?? []));
  }

  mark('③ 验收编号落在验收章');
  problems.push(...(ctx.idShapes?.problems ?? []));
  const acceptanceChapter = ctx.contract.chapters.find(c => c.acceptance);
  const acceptanceSec = acceptanceChapter
    ? sections.find(s => normalizeHeading(s.title) === normalizeHeading(acceptanceChapter.title)) : null;
  const keep = ctx.idShapes?.keep ?? [];
  if (!isUnwritten(acceptanceChapter)) {
    if (keep.length && !keep.some(re => [...storyText.matchAll(re)].length)) {
      notes.push(`story.md：没有合同 id_shapes.keep 形态（${keep.map(re => re.source).join('、')}）的验收编号，验收编号全集这一条没有可核对象`
        + '——上游用别的编号写法时，原始验收是否逐条承接由独立审查对照采用的原文判');
    }
    for (const re of keep) {
      const inStory = new Set([...storyText.matchAll(re)].map(m => m[0]));
      if (!inStory.size) continue;
      if (!acceptanceSec) {
        problems.push(`story.md：有验收编号，却没有承担验收的那一章（本需求叫「${acceptanceChapter?.title ?? '验收'}」）`
          + '——验收编号按章节合同 id_shapes 认，出现过的都要落在验收章');
        continue;
      }
      const missed = [...inStory].filter(id => !acceptanceSec.text.includes(id));
      if (missed.length) {
        problems.push(`story.md「${acceptanceSec.title}」：没有出现验收编号 ${missed.join('、')}`
          + '——正文里出现过的验收编号（按章节合同 id_shapes 认）都要在验收章里有');
      }
    }
  }

  mark('④ 图片身份');
  {
    const out = imageProblems(ctx, storyText, { allowUncited: draft });
    problems.push(...out.problems);
    notes.push(...out.notes);
  }

  mark('⑨ 归档件红线');
  const storyForPaths = redactMaterialLinks(storyText, ctx);
  const storyLines = storyText.split(/\r?\n/);
  const zones = zonesByLine(storyLines);
  const zoneHits = [];
  const firstChapter = sections.length ? sections[0].at + 1 : storyLines.length + 1;
  const authored = (hits, what, hitOf) => hits.filter((h) => {
    const zone = zones.get(h.line - 1);
    if (zone) zoneHits.push({ zone, line: h.line, what, hit: hitOf(h) });
    return !zone && h.line < firstChapter;
  });
  const pathHits = authored(scanLocalPaths(storyForPaths, ctx.projectRoot), '仓内路径', h => h.path);
  if (pathHits.length) problems.push(`story.md 出现仓内路径 ${pathHits.length} 处：${formatHits(pathHits, 'local')}`);

  const kEntries = activeKnowledgeEntries(ctx);

  mark('⑩ 语言红线');
  const redline = ctx.contract.language_redline ?? {};
  const appendix = appendixChapter(ctx.contract);
  if (Array.isArray(redline.kinds) && redline.kinds.length) {
    const own = authored(scanLanguageRedline(storyForPaths, { kinds: redline.kinds, appendixTitle: appendix?.title,
      ruleIds: kEntries.map(e => e.id), projectRoot: ctx.projectRoot }), '', h => h);
    const groups = new Map();
    for (const h of own) {
      const key = `${h.kind}|${h.hint}`;
      if (!groups.has(key)) groups.set(key, []);
      groups.get(key).push(h);
    }
    for (const list of groups.values()) {
      const all = list.map(h => `${h.line} 行「${h.hits.join('」「')}」`).join('，');
      const why = [...new Set(list.map(h => h.why).filter(Boolean))].join('、');
      problems.push(`story.md 出现${list[0].label} ${list.length} 处（${all}）${why ? `，${why}` : ''}——${list[0].hint}`);
    }
  }

  mark('⑩b 机器区里的红线（改真源）');
  const byZone = new Map();
  for (const z of zoneHits) {
    const hit = typeof z.hit === 'string' ? { what: z.what, words: [z.hit] }
      : { what: z.hit.label, words: z.hit.hits };
    const raw = storyLines[z.line - 1] ?? '';
    const row = raw.trim().startsWith('|') ? tableCells(raw)[0] : raw.trim().slice(0, 30);
    if (!byZone.has(z.zone.name)) byZone.set(z.zone.name, { source: z.zone.source, items: [] });
    byZone.get(z.zone.name).items.push(`${z.line} 行${hit.what}「${hit.words.join('」「')}」（那一行：${row}）`);
  }
  for (const [name, { source, items }] of byZone) {
    problems.push(`${source}（投影到 story.md 附录「${name}」）：有 ${items.length} 处红线：`
      + `${items.slice(0, 5).join('；')}${items.length > 5 ? ' …' : ''}`
      + '——附录机器区由 `story-build project` 从真源按行投影，问题出在真源里对应的那几行；手改机器区会被下一次投影覆盖');
  }

  mark('⑪ 章内判据（直接在 AR/story.md 修正已写章节，再运行 `story-build project` 与 `check`）');
  for (const ch of ctx.contract.chapters ?? []) {
    const text = sectionText.get(ch.title);
    if (text === undefined) continue;
    if (isUnwritten(ch)) continue;
    const planned = plan ? { ...ch, structure: selectedStructure(plan, ch.id) } : ch;
    const head = sections.find(s2 => s2.title === ch.title)?.at ?? 0;
    problems.push(...chapterProblems(ctx, planned, text, () => viewOf(ch.title),
      n => `story.md「${ch.title}」第 ${head + 1 + n} 行`));
  }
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
    const out = materialListProblems(ctx, storyText);
    problems.push(...out.problems);
    notes.push(...out.notes);
  }

  mark('⑫d 上游图承接');
  const chById = new Map((ctx.contract.chapters ?? []).map(c => [c.id, c]));
  for (const c of plan ? carryTargets(plan, storyText) : []) {
    if (isUnwritten(chById.get(c.chapter))) continue;
    if (c.problem) problems.push(`写作设计登记 ${c.source} 由「${c.where}」承接：${c.problem}——这一节要讲出那张图的关系（正文、表或图都可以），或在写作设计里改登记位置`);
  }

  mark('⑫e 正式稿不带本地阅读图');
  problems.push(...strayReadingLinks(ctx, storyText));

  mark('⑮ AR 根下只有交付文档');
  problems.push(...strayFileProblems(ctx));

  return { problems, marks, notes, chapters: sections.length };
}

export async function cmdCheck(ctx, { registering = Boolean(ctx.args.registering) } = {}) {
  const draft = Boolean(ctx.args.draft);
  if (draft && (ctx.args.deliver || registering)) {
    fail('check：--draft 仅用于撰写中途增量检查，不能与 --deliver 或 --registering 同时使用');
  }
  const { problems, marks, notes, chapters } = storyCheck(ctx, {
    registration: !registering && !draft,
    numbered: Boolean(registering || ctx.args.deliver),
    draft,
  });
  // ⑭ 交付门：只有 `check --deliver` 判。按**动作**分而不按文件在不在推断阶段：
  // 登记前与返修中跑的是普通 check，那时审查还没发生；交付跑 `--deliver`，那时登记与审查该已成立。
  if (ctx.args.deliver) {
    const delivery = await deliveryProblems(ctx);
    marks.push({ from: problems.length, label: '⑭ 交付门' });
    problems.push(...delivery.problems);
    notes.push(...delivery.notes);
  }
  if (ctx.args.json) {
    // 机器调用只读这一次检查的结果：成功状态、完整 notes 与 problems；退出码与人读调用相同。
    // 只有 `publish` 的程序路径读它，普通 check、登记前核与人工 CLI 仍走下面的人读输出，不重跑门禁。
    process.stdout.write(`${JSON.stringify({ ok: problems.length === 0, deliver: Boolean(ctx.args.deliver), chapters,
      notes, problems })}\n`);
    if (problems.length) process.exitCode = 1;
    return;
  }
  if (notes.length) {
    process.stdout.write('[story-build check] 记一笔（不拦）：\n');
    notes.forEach(n => process.stdout.write(`  · ${n}\n`));
  }
  if (problems.length) {
    const groups = groupedProblems(problems, marks);
    process.stderr.write(`[story-build check] ${problems.length} 处未通过，`
      + `分属 ${groups.length} 类：\n`);
    for (const g of groups) {
      process.stderr.write(`  [${g.label}] ${g.items.length} 处\n`);
    }
    process.stderr.write('\n');
    let n = 0;
    for (const g of groups) {
      process.stderr.write(`  [${g.label}]\n`);
      for (const item of g.items) {
        n += 1;
        process.stderr.write(`  ${n}. ${item}\n`);
      }
    }
    throw new CommandFailure('check 未通过');
  }
  process.stdout.write(`[story-build check] 通过：${chapters} 章\n`);
  // 交付门通过 = 这份 story 可以交出去了。往下怎么走按已有授权，没指定就**由人选**，选项由交付门给出。
  if (ctx.args.deliver) process.stdout.write(deliveryNextSteps(ctx));
}
