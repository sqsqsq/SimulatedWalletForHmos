/**
 * 章节合同的最小必要结构 —— 必要 H3、必要表、图与映射卡结构的唯一解释。
 *
 * 合同（story-chapters.json）每章给 `structure`：`h3` 是机器要定位的小节，`tables` 是必须出现的表
 * （`anchors` 最低锚列、`at` 所属小节），`diagram: true` 表示这一章要有一张真正的图。
 * 写作设计映射卡里的小节、形式与图由 `writing-plan.selectedStructure` 并进同一个 `structure`，
 * 这里按同一套解释核对。**表的列不由模板定**：固定合同那几张按锚列核，映射卡选的表只核那个位置真有一张表。
 *
 * 边界：**只判，不切文**。围栏、小节、表头由 `document.parseChapter` 解析一次，
 * 这里读它的结果；本模块不读磁盘、不写文件、不输出 stdout，也不导入 story-build 入口。
 */
import {
  ambiguousSection, DIAGRAM_SYNTAXES, hasDiagram, hasList, hasTable, norm,
  normalizeHeading, scopeSpan, sectionBody, subsectionNames, tablesIn,
} from './document.mjs';

//: 映射卡里定的表图缺了时，报错多说这一句：它不是合同要求，改主意就改映射卡。
const PICKED = '——这是写作设计映射卡里定的结构，检查按映射卡核';
//: 映射卡里列的小节缺了时的出口。
const SKELETON_EXITS = '——写作设计映射卡里列了它，检查按映射卡核';

/** 一处选定形式叫什么：给人看的那半句。 */
const formName = (form) => (form.header ? `「${form.name}」（表头 ${form.header.join(' | ')}）`
  : form.kind === 'table' ? '一张表' : `${form.ordered ? '有序' : '无序'}列表`);

/** 形式落在哪个范围：章级、某一节，或某一节下的子节。 */
const formWhere = (ch, form) => `「${ch.title}${form.at ? `·${form.at}` : ''}`
  + `${form.under ? `·${form.under}` : ''}」`;

/**
 * 选定的形式在不在 —— **只核存在，不核内容**。
 *
 * 表格核那个范围里真有一张表，不比列名：列由写章的人按原文定。
 * 列表核范围里有真的列表项，不数条目。叙述不进这里——它没有可机械核的形态。
 * 同一范围固定合同已经要求一张表时，由合同那条报（它连锚列一起核），这里不重复。
 */
function contractCovers(ch, form) {
  return form.kind === 'table' && !form.header && !form.under && requiredTables(ch)
    .some(t => normalizeHeading(t.at ?? '') === normalizeHeading(form.at ?? ''));
}

function formProblem(ch, view, form) {
  const span = scopeSpan(view, form.at ?? '', form.under ?? '');
  if (!span) return null;                 // 那一节/子节缺席由必要 H3、H4 那条报
  if (contractCovers(ch, form)) return null;   // 同范围合同已经要一张表：由它那条连锚列一起报
  if (form.header) {
    return hasTable(view, span, form.header) ? null
      : `${formWhere(ch, form)}缺${formName(form)}——写作设计在这里选了它，表头按合同 named_tables 核，列可以按需要补在后面${PICKED}`;
  }
  if (form.kind === 'table') {
    return hasTable(view, span) ? null
      : `${formWhere(ch, form)}缺${formName(form)}——写作设计在这里选了表格${PICKED}`;
  }
  return hasList(view, span, form.ordered) ? null
    : `${formWhere(ch, form)}缺${formName(form)}——写作设计在这里选了它${PICKED}`;
}

/** 一个图槽位叫什么：点名了类型的说类型，没点名的是任何一种图。 */
const diagramName = (slot) => (slot.syntax
  ? `${DIAGRAM_SYNTAXES[slot.syntax].name}（mermaid 围栏里首个声明是 `
    + `${DIAGRAM_SYNTAXES[slot.syntax].heads.join(' 或 ')}，别的图不能顶替）`
  : '图（画图语言的围栏）');

/** 这一章要定位的必要 H3（给表定范围的那种、附录各节，与写作设计选定的小节）。 */
function requiredH3(ch) {
  return ch?.structure?.h3 ?? [];
}

/** 这一章的必要表。 */
function requiredTables(ch) {
  return ch?.structure?.tables ?? [];
}

/**
 * 这张必要表在不在 —— **作用域内任意一张满足全部锚列就算**。
 *
 * `anchors` 第一组是这张表的主语（认出「他打算用这张表答这件事」），其余各组是这张表
 * 必须有的列；每组内任一说法命中即可，列名换措辞不算缺，加列合法。判的是**同一张表**
 * 满足全部锚列：把凭据散在几张表里，读者要自己拼，那不是凭据。
 *
 * 只认第一张同主语的表就会拦住合法产物：验收章前面先放一张「编号／说明」的对照表、
 * 后面才是完整的验收表，那一章其实是齐的。所以遍历作用域内的全部候选，
 * 一张都不满足时才按最像的那张报缺了哪几列。
 */
function tableProblem(ch, view, slot) {
  const scope = tablesIn(view, slot.at);
  if (scope === null) return null;             // 那一节缺席由必要 H3 那条报，这里不重复
  const groups = (slot.anchors ?? []).map(g => (Array.isArray(g) ? g : [g]));
  if (!groups.length) return null;
  const has = (cols, group) => group.some(a => cols.some(c => c.includes(norm(a))));
  const where = slot.at ? `「${ch.title}·${slot.at}」` : `「${ch.title}」`;
  const candidates = scope.filter(cols => has(cols, groups[0]));
  if (candidates.some(cols => groups.every(g => has(cols, g)))) return null;
  if (!candidates.length) {
    return `${where}缺一张表（表头含「${groups[0][0]}」，`
      + `另外这几列也要有：${groups.slice(1).map(g => g[0]).join('、') || '无'}）——章节合同要求这张表，按锚列认，列名可以换说法`;
  }
  // 有同主语的表但没有一张齐的：按缺得最少的那张说，作者改它就够了
  const best = candidates
    .map(cols => groups.slice(1).filter(g => !has(cols, g)))
    .sort((a, b) => a.length - b.length)[0];
  return `${where}「${groups[0][0]}」那张表缺 ${best.map(g => `「${g[0]}」`).join('、')}`
    + '这几列——列名可以按本需求换说法，但这几件事读者要在同一张表里看到';
}

/**
 * 这一章的必要结构在不在 —— 返回问题串；正文合法的新形式不因本模块受限。
 *
 * 必要 H3 按名字找（先精确再包含）；必要表按锚列认，位置按 `at`；`diagram` 只核这一章
 * 真有一张图。**合同那张图在章里的位置不判**：总览可以在章首那段，也可以在一个「总览」
 * 小节里，按位置推断它是不是总览会拦住合法产物；它讲没讲清整条业务、局部图接不接得回
 * 总览，归语义审查。写作设计选定到某一节的图，只核那一节里有图。
 * 报错带实际 H3/表头与所在章，不只说「形态不对」。
 *
 * @param {object} ch 合同章（可已并入写作设计选定的结构）
 * @param {object} view `document.parseChapter` 的结果（一次解析，各判据共用）
 */
export function chapterStructureProblems(ch, view) {
  const problems = [];
  for (const want of requiredH3(ch)) {
    if (sectionBody(view, want.title) !== null) continue;
    const ambiguous = ambiguousSection(view, want.title);
    problems.push(ambiguous
      ? `「${ch.title}」：「${want.title}」同时像${ambiguous.map(n => `「${n}」`).join('、')}这几节`
        + '——必要小节按标题名认（先精确、再包含），同时包含它的有好几节时认不出是哪一节'
      : `「${ch.title}」缺「${want.title}」这一节${want.selected ? SKELETON_EXITS : '——章节合同要这一节，按标题名认（先精确、再包含）'}`);
  }
  for (const want of ch?.structure?.h4 ?? []) {
    // 先定位父节：全章找同名 H4 的话，甲节缺的那一节会被乙节的同名子节顶替通过
    const subs = subsectionNames(view, want.parent);
    if (subs === null) continue;              // 父节缺席由上面那条报
    if (!subs.has(normalizeHeading(want.title))) {
      problems.push(`「${ch.title}·${want.parent}」缺「${want.title}」这一小节（####）${SKELETON_EXITS}`);
      continue;
    }
    const span = scopeSpan(view, want.parent, want.title);
    if (!span || !view.lines.slice(span.from, span.to).join('\n').trim()) {
      problems.push(`「${ch.title}·${want.parent}」的「${want.title}」这一小节（####）下面没有正文${SKELETON_EXITS}`);
    }
  }
  for (const slot of requiredTables(ch)) {
    const problem = tableProblem(ch, view, slot);
    if (problem) problems.push(problem);
  }
  if (ch?.structure?.diagram && !hasDiagram(view)) {
    problems.push(`「${ch.title}」没有图——章节合同要这一章有一张覆盖主路径与全部分支去向的总览图；`
      + '按画图语言的围栏认，位置不限（章首那段或总览小节），代码围栏不算');
  }
  for (const slot of ch?.structure?.diagrams ?? []) {
    // 与合同那张重合：有没有图由上面那条核；点名了类型的，章里有图之后再核是不是那一种
    if (slot.alsoRequired && (!slot.syntax || !hasDiagram(view))) continue;
    if (hasDiagram(view, slot.at, slot.syntax, slot.under ?? '') !== false) continue;
    problems.push(`「${ch.title}${slot.at ? `·${slot.at}` : ''}${slot.under ? `·${slot.under}` : ''}」`
      + `没有${diagramName(slot)}${PICKED}`);
  }
  for (const form of ch?.structure?.forms ?? []) {
    const problem = formProblem(ch, view, form);
    if (problem) problems.push(problem);
  }
  return problems;
}
