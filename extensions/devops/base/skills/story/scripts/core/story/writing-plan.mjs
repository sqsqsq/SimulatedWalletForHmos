/**
 * 写作设计 —— `AR/story-src/story-template.md` 的协议：空壳、读取、骨架解析与选定结构的唯一解释。
 *
 * 这份文件由作者在蓝图准入、人的原话记下之后写，交付的是**表达设计**：第一次读的人按什么顺序理解
 * 这件事（阅读主线），正文将要有哪些小节、每节解决什么理解问题（`- 答：`/`- 依据：`/`- 待核：`），
 * 以及每处用什么形式承载（`形式：`）与这个形式要表达什么（`- 描述：`）。行首的列表前缀只是排版，
 * 带不带都按同一行读；协议字段之外的说明文字按说明消费，不进结构约束；
 * 作者选定由哪一节承接上游哪张图讲的关系（`- 承接上游图：`，按需写，不要求每张都写）。
 * **内容不在这里定**：表格的列、图里的节点与分支、列表的项目，都由写章的人按原文决定。
 *
 * 脚本在这里只做确定的事：建空壳、指出协议缺了什么、把骨架换成章节合同能消费的结构。
 * 骨架讲得合不合理、正文照没照它把问题答清，归回看与独立审查。
 *
 * skeleton、章提交、全篇 check 与回看清单读同一份解析结果。
 * 本模块不写盘、不输出 stdout；围栏按 document 的规则认，不另写 Markdown 解析。
 */
import { readText } from './context.mjs';
import { designSource } from './design-source.mjs';
import {
  DIAGRAM_SYNTAXES, fenceRanges, headingPath, nativeAddresses, normalizeHeading, placeholderProblems,
} from './document.mjs';
import { diagramsOf } from './images.mjs';
import { relFromFeature, upstreamDocs } from './sources.mjs';
import { loadNative } from '../../../../../hooks/shared/framework-access.mjs';

//: 两个必需的二级标题。协议认名字，不管顺序，也不管前面有没有别的说明。
const PARTS = { story: '阅读主线', skeleton: '骨架' };
//: 形式协议的四个词。它们是协议词，不是业务分类；图种另从 DIAGRAM_SYNTAXES 派生。
const FORMS = {
  表格: { kind: 'table' },
  有序列表: { kind: 'list', ordered: true },
  无序列表: { kind: 'list', ordered: false },
  叙述: { kind: 'prose' },
};
//: 「形式：图」是任一种图；点名图种时写中文名或 mermaid 首个声明都认，点名了正文就只认那一种。
const ANY_DIAGRAM = '图';
//: 附录章在空壳里的那一行：附录各节由合同定，骨架只给作者写的几节记依据；这一行只是说明，删掉也不报缺。
const APPENDIX_NOTE = '附录的接口、数据、规约与材料取舍由你写：按 `#### 技术契约`、`##### 端云接口` 这样的节写 `- 依据：`，'
  + '注明蓝图 revision 与原生地址（如 `contract:<id>`、`view:runtime/flow:<id>`、`decision:<id>`）；其余各节由脚本投影';
//: 列表前缀（- * +）只是排版：一行带不带它，协议上是同一行
const LISTED = /^[-*+]\s+/;
const LINE = {
  form: /^形式[:：]\s*(.*)$/,
  recheck: /^待核[:：]\s*(.+)$/, notApplicable: /^不涉及[:：]\s*(.+)$/, retiredDisplay: /^展示标题[:：]\s*(.*)$/,
  carry: /^承接上游图[:：]\s*(.*)$/,
};

/** 形式清单那句话：四个协议词 + 合同登记的命名表 + 图种，报错与空壳共用一处。 */
const formWords = (named = {}) => `${[...Object.keys(FORMS), ...Object.keys(named)].join(' / ')} / ${ANY_DIAGRAM}`
  + `（任一种图），或点名一种：${Object.values(DIAGRAM_SYNTAXES).map(v => v.name).join('、')}`;

/**
 * 轻量表达与映射卡空壳（30–50 行）：阅读主线交代首章定位与各章主讲分工，
 * 骨架仅示范并按需登记关键业务小节的载体/拟增强 SVG、上游图承接与蓝图地址映射，不要求预写全部十章。
 */
export function writingPlanShell(contract) {
  const ids = (contract.chapters ?? []).map(c => c.id).join(' / ');
  return [
    '# 表达与映射卡', '',
    `<!-- 30–50 行轻量表达与映射卡（沿合同章序：${ids}），不要求预写全部十章或全部子节：`,
    `写法：\`#### 标题\` / \`##### 标题\`、\`形式：<${formWords(contract.named_tables)}>\`、\`- 描述：…（含是否拟做同图增强 SVG）\`、`,
    '`- 承接上游图：<skeleton 列出的图身份，如 SR §5.1 #1>`、`- 依据：<材料位置或蓝图原生地址如 view:runtime/flow:<id> / contract:<id>>`、',
    '`- 待核：…`（没有就不写）、整章不涉及写 `- 不涉及：<理由>`。',
    '单向可解析核验：已登记小节须在 AR/story.md 存在且有正文；正文允许有依据地增补未登记子节与表图。方法见 story-write.md 第四节 -->', '',
    `## ${PARTS.story}`, '',
    '- **首章定位**：{{受影响者是谁、原处境卡在哪一步、本需求改变什么动作及成功口径}}',
    '- **主讲分工**：{{范围讲跨方边界与排除，业务方案讲选型理由与数据权威，业务流程讲跨角色交接流，功能说明讲单能力规则，异常与恢复讲失败/未知恢复，验收与交付讲可观察通过条件}}',
    '- **依据与未决**：{{核心上游原件与当前蓝图 revision；哪些外部未决限制后文边界}}', '',
    `## ${PARTS.skeleton}`, '',
    '### 04-solution',
    '- 主线：{{关键选型理由、数据/结果权威与备选风险；无额外映射可整章省略}}',
    '- 依据：{{蓝图 decision:<id> 或上游方案来源}}', '',
    '### 05-flow',
    '#### {{核心交接流程小节名}}',
    '形式：时序图',
    '- 描述：{{参与方、调用返回、超时/未知边界及是否拟做同图增强 SVG}}',
    '- 依据：{{蓝图原生地址如 view:runtime/flow:<id>；需承接上游图时另起一行写 - 承接上游图：<来源> <身份>}}',
    '- 待核：{{未决疑点，没有请删掉本行}}', '',
    '### 06-features',
    '#### {{核心能力小节名}}',
    '形式：表格',
    '- 描述：{{前置条件、权限与输入规则对照}}',
    '##### {{需独立定位的子条件或恢复小节，无则删去}}',
    '- 依据：{{蓝图原生地址如 contract:<id>；不涉及的章删去小节改写一行 - 不涉及：<理由>}}', '',
    '### 10-appendix',
    `- ${APPENDIX_NOTE}`, '',
  ].join('\n');
}

/**
 * 读当前写作设计 —— 协议立不立得住，一次报全。
 *
 * 只判协议：两部分在不在、每章有没有骨架、章 ID 与小节层级对不对、形式写法认不认得。
 * 不设骨架的深度、小节数或字数门槛：按字面门槛判，作者只会照着门槛凑。
 *
 * @returns {{text: string|null, chapters: object[], skeletons: Map<string, object>,
 *   structures: object[], rechecks: {chapter, at, text}[], problems: string[]}}
 */
export function readWritingPlan(ctx) {
  const chapters = ctx.contract.chapters ?? [];
  const plan = { text: null, chapters, named: ctx.contract.named_tables ?? {},
    skeletons: new Map(), structures: [], rechecks: [], carry: [], problems: [] };
  const rel = relFromFeature(ctx, ctx.templatePath);
  const say = (msg) => plan.problems.push(`写作设计 ${rel} ${msg}`);
  const text = readText(ctx.templatePath);
  if (text === null || !text.trim()) {
    say(`${text === null ? '不在' : '是空的'}——空壳由 skeleton 建；阅读主线与关键小节表达映射由作者对照原材料、需求分析里的来源初筛、`
      + '当前蓝图与记下的原话写成，章提交按映射卡单向核对');
    return plan;
  }
  plan.text = text;
  const lines = text.split(/\r?\n/);
  const fenced = new Set(fenceRanges(lines).flatMap(f => lines.slice(f.from, f.to + 1).map((_, k) => f.from + k)));
  const h2 = lines.flatMap((line, at) => {
    const hit = !fenced.has(at) && /^##\s+(.+?)\s*$/.exec(line);
    return hit ? [{ name: normalizeHeading(hit[1]), at }] : [];
  });
  const part = (name) => {
    const hits = h2.filter(h => h.name === name);
    if (hits.length !== 1) {
      say(hits.length ? `有 ${hits.length} 个「## ${name}」——协议按名字认这一部分，只认一个` : `缺「## ${name}」这一部分——协议要阅读主线与骨架两部分`);
      return null;
    }
    const next = h2.find(h => h.at > hits[0].at);
    return { from: hits[0].at + 1, to: next ? next.at : lines.length };
  };
  const story = part(PARTS.story);
  if (story && !lines.slice(story.from, story.to).join('\n').trim()) say(`的「${PARTS.story}」是空的——这一部分按有无正文判`);
  const skeleton = part(PARTS.skeleton);
  if (skeleton) readSkeleton(plan, lines, skeleton, fenced, say);
  if (skeleton) carryProblems(ctx, plan, say);
  if (skeleton) plan.effective = effectiveChapters(plan, say);
  plan.problems.push(...placeholderProblems(text, `写作设计 ${rel} `));
  return plan;
}

/** 作者写下的承接登记对不对得上上游：登记的身份真实，同一位置不重复登记同一张。没登记的图不报——全部上游图照样送独审核相关关系有没有讲到。 */
function carryProblems(ctx, plan, say) {
  const known = new Map();
  for (const [label, text] of upstreamDocs(ctx)) for (const d of diagramsOf(text)) known.set(`${label} ${d.id}`, d);
  const seen = new Set();
  for (const c of plan.carry) {
    const key = `${c.source}|${c.chapter}|${normalizeHeading(c.at)}|${normalizeHeading(c.under)}`;
    if (!known.has(c.source)) say(`的「承接上游图：${c.source}」不是当前上游里的图——图身份按 skeleton 列出的「SR §<节> #<第几张>」写`);
    else if (seen.has(key)) say(`的「承接上游图：${c.source}」在同一位置登记了两次`);
    seen.add(key);
  }
}

/**
 * 本需求的章表：固定按章节合同的十章顺序与章名，不改名、不换序、不省章；
 * 骨架写了 `不涉及` 的章保留在原位并记录理由，供作者简写依据、供审查核对理由。
 *
 * @returns {{id: string, title: string, reason: string|null}[]}
 */
function effectiveChapters(plan) {
  return plan.chapters.map((c) => {
    const sk = plan.skeletons.get(c.id);
    return { ...c, reason: sk?.notApplicable ?? null };
  });
}

/**
 * 成文命令按章节合同的固定十章工作，并附带写作设计里各章的不涉及理由；
 * 写作设计读不了时保持合同默认章表。只在命令入口调一次；不在上下文构造时读写作设计。
 */
export function useEffectiveChapters(ctx) {
  const plan = readWritingPlan(ctx);
  if (plan.effective && !plan.problems.length) {
    ctx.contract = { ...ctx.contract, chapters: plan.effective };
  }
  return plan;
}

/** 登记的承接位置在 story 里的那一节：按章名与小节名逐层精确定位，给出那一节的正文或定位问题。 */
export function carryTargets(plan, storyText, chapterId = null) {
  return (plan?.carry ?? []).filter(c => !chapterId || c.chapter === chapterId).map((c) => {
    const title = (plan.effective ?? plan.chapters).find(x => x.id === c.chapter)?.title ?? c.chapter;
    const names = [title, c.at, c.under].filter(Boolean);
    const hit = headingPath(storyText, names);
    const where = names.join(' > ');
    const problem = hit.problem ?? (hit.body.trim() ? null : '这一节没有正文');
    return { ...c, where, body: hit.body ?? '', problem };
  });
}

/** `形式：` 后面那个词认成什么：认不出返回 null。命名表是带合同表头的表格，选了才核。 */
function parseForm(value, named = {}) {
  if (FORMS[value]) return { ...FORMS[value] };
  if (named[value]) return { kind: 'table', name: value, header: String(named[value]).split('|').map(h => h.trim()) };
  if (value === ANY_DIAGRAM) return { kind: 'diagram' };
  const syntax = Object.keys(DIAGRAM_SYNTAXES)
    .find(key => [DIAGRAM_SYNTAXES[key].name, ...DIAGRAM_SYNTAXES[key].heads].includes(value));
  return syntax ? { kind: 'diagram', syntax } : null;
}

/** `## 骨架` 这一部分：逐行归到章与小节，缺口一次报全，再把形式交给 `addPick`。 */
function readSkeleton(plan, lines, range, fenced, say) {
  const known = new Map(plan.chapters.map(c => [c.id, c]));
  const orderIndex = new Map(plan.chapters.map((c, i) => [c.id, i]));
  const blank = () => ({ notes: [], forms: [], sections: [] });
  const same = (list, title) => list.some(s => normalizeHeading(s.title) === normalizeHeading(title));
  let ch = null, parent = null, node = null, lastOrder = -1, lastId = '';
  const where = () => `「### ${ch.id}${node ? `·${node.title}` : ''}」`;
  for (let at = range.from; at < range.to; at++) {
    const line = fenced.has(at) ? '' : lines[at].trim();
    if (!line) continue;
    const head = /^(#{3,5})\s+(.+?)\s*$/.exec(line);
    if (head?.[1].length === 3) {
      const id = head[2];
      ch = null; parent = null; node = null;
      if (!known.has(id)) say(`的「### ${id}」不是章节合同里的章 ID（${[...known.keys()].join('、')}）——骨架按合同章 ID 分章`);
      else if (plan.skeletons.has(id)) say(`的「### ${id}」出现了两次——一章一段骨架`);
      else {
        const idx = orderIndex.get(id);
        if (idx < lastOrder) {
          say(`的「### ${id}」排在「### ${lastId}」之后，违反固定十章顺序——骨架须按章节合同顺序排列（${plan.chapters.map(c => c.id).join(' → ')}），不得换序`);
        } else {
          lastOrder = idx;
          lastId = id;
        }
        plan.skeletons.set(id, (ch = { id, ...blank(), notApplicable: null }));
      }
      continue;
    }
    if (!ch) continue;              // 第一个章 ID 之前的说明，或认不出的章 ID 下面的行（那条已报）
    if (head) {
      const section = { title: head[2], ...blank() };
      // 重名只在同一个父节下算重名：两个 #### 各自的 ##### 同名是两处不同的位置
      const peers = head[1].length === 4 ? ch.sections : (parent?.sections ?? []);
      if (head[1].length === 5 && !parent) {
        say(`的「### ${ch.id}」里「##### ${section.title}」前面没有 #### 小节——##### 按它上面最近的 #### 归属`);
        node = null;
        continue;
      }
      if (same(peers, section.title)) {
        say(`的「### ${ch.id}」里「${section.title}」重复——小节按名字认，同一父节下同名的两节认不开`);
      }
      (head[1].length === 4 ? ch.sections : parent.sections).push(section);
      if (head[1].length === 4) parent = section;
      node = section;
      continue;
    }
    const target = node ?? ch;
    const body = line.replace(LISTED, '');
    let m;
    if ((m = LINE.form.exec(body))) {
      const value = m[1].trim();
      const form = value ? parseForm(value, plan.named) : null;
      if (!form) say(`${where()}的「形式：${value || '（空）'}」不认识——认得的形式是 ${formWords(plan.named)}`);
      else target.forms.push(form);
    } else {
      const note = body.trim();
      target.notes.push(note);
      const carried = LINE.carry.exec(note);
      if (carried) {
        const source = carried[1].trim();
        if (!source) say(`${where()}的「- 承接上游图：」没写图身份`);
        else plan.carry.push({ source, chapter: ch.id, at: node ? (node === parent ? node.title : parent.title) : '',
          under: node && node !== parent ? node.title : '' });
      }
      const open = LINE.recheck.exec(note);
      if (open) plan.rechecks.push({ chapter: ch.id, at: node?.title ?? '', text: open[1].trim() });
      const skip = !node && LINE.notApplicable.exec(note);
      if (skip) ch.notApplicable = skip[1].trim();
      const shown = !node && LINE.retiredDisplay.exec(note);
      if (shown) say(`的「### ${ch.id}」写了已退出的「展示标题：${shown[1].trim()}」——Story 固定十章名与章序由章节合同定，不得改名、换序或省章`);
    }
  }
  if (!plan.skeletons.size) {
    say(`的「## ${PARTS.skeleton}」没有登记任何章——按合同章序至少登记需要明示载体、上游图承接或蓝图地址映射的关键章`);
  }
  for (const sk of plan.skeletons.values()) {
    const listed = sk.sections.length + sk.forms.length;
    if (!listed && !sk.notes.length && !known.get(sk.id).appendix) {
      say(`的「### ${sk.id}」没有骨架——已列出的章按小节、形式或说明行判，不涉及的章写一行 - 不涉及：<理由>，无需登记的章可直接省略`);
    }
    if (sk.notApplicable !== null && listed) say(`的「### ${sk.id}」写了不涉及，却还留着小节或形式——两个声明冲突，章提交无法按骨架核这一章`);
    const contractCh = known.get(sk.id);
    const subs = contractCh.subsections ?? [];
    for (const s of contractCh.appendix ? sk.sections : []) {
      if (!same(subs.map(title => ({ title })), s.title)) {
        say(`的「### ${sk.id}」里「#### ${s.title}」不在附录里——附录只有合同那几节（${subs.join('、')}）`);
      }
    }
    const each = (n, at, under) => n.forms.forEach(form => addPick(plan, {
      chapter: sk.id, at, ...(under ? { under } : {}), ...form,
    }));
    each(sk, '', '');
    for (const s of sk.sections) {
      each(s, s.title, '');
      s.sections.forEach(c => each(c, s.title, c.title));
    }
  }
}

/**
 * 写作设计每一处（章、`####` 小节、`#####` 子节，按原文顺序）的依据：`依据：` 开头的原文行照录，`refs` 是其中写到的
 * 原生地址（与附录依据核对共用 `nativeAddresses`），没写地址为空；没有依据行的位置两者都空，不拿上一章或父节补。
 * 章作者按原文读依据，施工单位只按 refs 取这一处的已定表达。
 *
 * @returns {{chapter: string, at: string, under: string, basis: string[], refs: string[]}[]}
 */
export function basisSections(plan) {
  const out = [];
  const take = (chapter, at, under, notes) => {
    const basis = notes.filter(n => /^依据[:：]/.test(n));
    out.push({ chapter, at, under, basis, refs: nativeAddresses(basis.join('\n')) });
  };
  for (const sk of plan?.skeletons?.values() ?? []) {
    take(sk.id, '', '', sk.notes);
    for (const s of sk.sections) {
      take(sk.id, s.title, '', s.notes);
      for (const c of s.sections) take(sk.id, s.title, c.title, c.notes);
    }
  }
  return out;
}

/**
 * 这一章当前小节指引与本轮采用依据 —— `chapterBasis`、保留草稿 `starts` 共用同一份渲染。
 *
 * 按 `(chapter, at, under)` 三级定位，输出当前写作设计、本轮采用材料与人答及可解析地址核对；
 * 失效的机器地址与待核提示照常标出，草稿文件只读不动。
 */
export function sectionGuidance(ctx, plan, chapterId) {
  const sk = plan?.skeletons?.get(chapterId);
  const src = designSource(ctx);
  const known = src.blueprint && loadNative(ctx.projectRoot).module('scripts/utils/blueprint-addressing.ts').stableAddressIndex(src.blueprint);
  const rev = src.ref ? `${src.ref.blueprint_id} r${src.ref.revision}` : '（蓝图未读出）';
  const adoptedVers = src.adopted?.own?.versions ?? [];
  const adoptedFiles = [...new Set((src.adopted?.own?.files ?? []).map(f => f.path).filter(Boolean))];
  const answers = [...new Set([
    ...(src.adopted?.answers ?? src.answers?.files ?? []).map(a => a.path),
    ...(src.adopted?.own?.answers ?? []).map(a => a.path),
  ].filter(Boolean))];
  const header = `本轮依据：蓝图 ${rev}；采用版本 ${adoptedVers.join('、') || '（无）'}`
    + `${adoptedFiles.length ? `；采用原件 ${adoptedFiles.join('、')}` : ''}`
    + `${answers.length ? `；人答 ${answers.join('、')}` : ''}`;
  const nodes = [];
  if (sk) {
    nodes.push({ at: '', under: '', notes: sk.notes });
    for (const s of sk.sections) {
      nodes.push({ at: s.title, under: '', notes: s.notes });
      for (const c of s.sections) nodes.push({ at: s.title, under: c.title, notes: c.notes });
    }
  }
  const sections = [];
  for (const n of nodes) {
    const label = [n.at, n.under].filter(Boolean).join(' / ') || '（整章）';
    const basis = n.notes.filter(x => /^依据[:：]/.test(x));
    const rechecks = n.notes.filter(x => /^待核[:：]/.test(x));
    const refs = nativeAddresses(basis.join('\n'));
    const staleRefs = known ? refs.filter(r => !known.has(r)) : [];
    const basisLine = basis.length
      ? `  本章依据 ${label}：${basis.join(' ')}`
        + (!refs.length ? '（未登记机器关联）' : staleRefs.map(r => `（地址 ${r} 在当前蓝图里没有——回写作设计核对）`).join(''))
      : null;
    const alerts = [
      ...staleRefs.map(r => `地址 ${r} 在当前蓝图 ${rev} 里不存在`),
      ...(basis.length && !refs.length ? ['自然语言依据未绑定机器地址，对照本轮实际原件与答复原话复核'] : []),
      ...rechecks,
    ];
    if (n.notes.length || alerts.length) sections.push({ at: n.at, under: n.under, label, notes: n.notes, basis, refs, staleRefs, rechecks, basisLine, alerts });
  }
  const basisLines = sections.filter(s => s.basisLine).map(s => s.basisLine);
  const lines = sections.length ? [header, ...sections.map((s) => {
    const parts = [];
    if (s.notes.length) parts.push(`骨架说明：${s.notes.join('；')}`);
    if (s.alerts.length) parts.push(`待核：${s.alerts.join('；')}`);
    return `  - ${s.label}：${parts.join('｜')}`;
  })] : [header];
  return { header, sections, basisLines, lines };
}

/**
 * 登记一项形式：同位置同形式合并，只留一份要求。
 *
 * 同一位置写了通用图与具名图时留具名的那项——它更具体，缺口只报一次；
 * 两种不同的具名图是两项要求，各自都要有。挂在 `#####` 小节下的形式记在它的 `####` 里（`at`），
 * `under` 说它在那一节的哪个子节。
 */
function addPick(plan, pick) {
  const same = (a, b) => normalizeHeading(a ?? '') === normalizeHeading(b ?? '');
  const twins = plan.structures.filter(s => s.chapter === pick.chapter && same(s.at, pick.at)
    && same(s.under, pick.under) && s.kind === pick.kind);
  if (pick.kind === 'diagram') {
    if (twins.some(t => (t.syntax ?? '') === (pick.syntax ?? ''))) return;
    if (!pick.syntax && twins.length) return;                    // 已有具名图，通用图被它接替
    const generic = twins.find(t => !t.syntax);
    if (generic) {
      generic.syntax = pick.syntax;                              // 具名的接替先写的通用图
      return;
    }
  } else if (twins.some(t => t.ordered === pick.ordered)) {
    return;
  }
  plan.structures.push(pick);
}

/**
 * 这一章要核、要打底的结构 = 合同的最小必要结构 ∪ 写作设计选定的形式。
 *
 * 骨架的 `####` 小节进 `h3`、`#####` 进 `h4`（都要在正文里），`skeleton` 原样带上给草稿铺说明行。
 * **表的列由写章的人定**：模板选表格只要求那个位置真有一张表，列按原文决定；
 * 合同自带的必要表照旧按锚列核（那是既有交付合同，不是模板提前定列）。
 * 图记位置与点名的类型；与合同那张章级图重合时记 `alsoRequired`，有没有图由合同那条核。
 * 叙述只进草稿指引，不进存在性检查。
 * **重合不等于没选**：骨架来的项一律带 `selected`，报错与补结构起点据它认出「这是作者定的」。
 */
export function selectedStructure(plan, chapterId) {
  const ch = (plan?.chapters ?? []).find(c => c.id === chapterId);
  const base = ch?.structure ?? {};
  const skeleton = plan?.skeletons?.get(chapterId);
  const picks = (plan?.structures ?? []).filter(s => s.chapter === chapterId);
  if (!skeleton && !picks.length) return base;
  const h3 = [...(base.h3 ?? [])];
  const addH3 = (title) => {
    if (title && !h3.some(h => normalizeHeading(h.title) === normalizeHeading(title))) {
      h3.push({ title, selected: true });
    }
  };
  (skeleton?.sections ?? []).forEach(s => addH3(s.title));
  const h4 = (skeleton?.sections ?? []).flatMap(s => s.sections.map(c => ({ title: c.title, parent: s.title })));
  const diagrams = [];
  const forms = [];
  for (const pick of picks) {
    addH3(pick.at);
    const place = { at: pick.at, ...(pick.under ? { under: pick.under } : {}) };
    if (pick.kind === 'diagram') {
      diagrams.push({ ...place,
        selected: true,
        ...(pick.syntax ? { syntax: pick.syntax } : {}),
        ...(!pick.at && base.diagram ? { alsoRequired: true } : {}) });
    } else if (pick.kind !== 'prose') {
      forms.push({ ...place, kind: pick.kind, selected: true,
        ...(pick.kind === 'list' ? { ordered: pick.ordered } : {}),
        ...(pick.header ? { name: pick.name, header: pick.header } : {}) });
    }
  }
  const key = (d) => `${normalizeHeading(d.at)}|${normalizeHeading(d.under ?? '')}`;
  const typed = new Set(diagrams.filter(d => d.syntax).map(key));
  return { ...base, h3, h4, skeleton, forms,
    diagrams: diagrams.filter(d => d.syntax || !typed.has(key(d))) };
}
