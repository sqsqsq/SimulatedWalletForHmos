/**
 * 统计点 —— 设计里的埋点明细与 plan 的逐点落实，plan 门禁与审查共用这一份。
 *
 * 设计侧从施工单位的蓝图读：`story_details` 里 `kind: event`、依据落在本单位设计引用上的明细，正文里表头含「统计点」
 * 的表逐行是统计点；一条明细是一个指标，缺定义段或点位表的形状缺口随明细一起交给作者与审查。plan 侧从 plan.md 读：表头同时含「统计点」与「责任方法」的表，同一统计点可以有多行结果。
 * 只认这两个列名，不认任何知识文件名、渠道名、结果枚举或编码——那些只在项目知识里。
 */
import { headingEnd, parseDocument } from '../../skills/story/scripts/core/story-doc.mjs';
import { entityId } from './contracts.mjs';

const clean = (s) => String(s ?? '').replace(/[`*]/g, '').trim();
//: 「接口.方法」形态的引用：plan 表里责任方法这么写，契约里按 `interfaces.<接口>.<方法>` 找。
const METHOD_REF = /[A-Za-z_$][\w$]*\.[A-Za-z_$][\w$]*/g;

/** 统计点名比较用的形态：去空白与标记。 */
export const pointKey = (name) => clean(name).replace(/\s+/g, '');

/** 提取列头主列名（去掉全角/半角括号、冒号、破折号及空格短横后的附注），保留附注而不以整格黑名单误拒。 */
const mainHeaderLabel = (h) => clean(h).split(/\s*(?:[（(：:—]|\s+-)/)[0].trim();

/** 表头各职责列的独立下标：按主列名精确匹配且每项职责唯一命中一列，单格混合两职责或重复同职责列返回 null。 */
export function statTableCols(header, words) {
  const labels = (header ?? []).map(mainHeaderLabel);
  const at = words.map((w) => {
    const hits = labels.reduce((acc, l, idx) => (l === w ? [...acc, idx] : acc), []);
    return hits.length === 1 ? hits[0] : -1;
  });
  return at.some(i => i < 0) || new Set(at).size !== words.length ? null : at;
}

/** 扫描 plan.md「埋点」直接所属段中存在结构歧义的表头（主表头合填两职责或同职责重复列），报精确行号与原表头；其余非逐点附表经 extraOut 原样留给独审，永不充抵覆盖。 */
export function planStatTableIssues(planText, extraOut = null) {
  const doc = parseDocument(String(planText ?? ''));
  const sec = planEventSection(doc);
  if (!sec) return [];
  const words = ['统计点', '责任方法'];
  const issues = [];
  for (const t of parseDocument(doc.lines.slice(sec.from, sec.to).join('\n')).tables) {
    const lineNo = sec.from + t.line + 1;
    const rawHeader = `| ${t.header.join(' | ')} |`;
    const labels = t.header.map(mainHeaderLabel);
    if (labels.some(l => l.includes('统计点') && l.includes('责任方法') && !/(?:说明|备注|规范|规则|定义|示例)$/.test(l))) {
      issues.push(`plan.md 第 ${lineNo} 行表头「${rawHeader}」未拆成独立的「统计点」「责任方法」两列（结构歧义${t.rows[0] ? `；原表行如 \`| ${t.rows[0].join(' | ')} |\`` : ''}）——两者须拆成独立列，该表行不计入已覆盖`);
      continue;
    } else if (extraOut && !statTableCols(t.header, words) && !words.some(w => labels.filter(l => l === w).length > 1)) {
      extraOut.push(`- 埋点段附表（第 ${lineNo} 行，未计入正式覆盖，原表供独审核实质矛盾）：\`${rawHeader}\`${t.rows.length ? ` → ${t.rows.map(r => `\`| ${r.join(' | ')} |\``).join('；')}` : ''}`);
    }
    for (const w of words) {
      const hits = labels.filter(l => l === w);
      if (hits.length > 1) {
        issues.push(`plan.md 第 ${lineNo} 行表头「${rawHeader}」出现 ${hits.length} 个「${w}」列（结构歧义）——每项职责保留唯一一列`);
      }
    }
  }
  return issues;
}

/** 一段 Markdown 里表头含 `words` 全部独立职责列的表：逐行 `{ cells, at }`，`at` 是各列名所在的列。 */
function tableRows(text, words) {
  const out = [];
  for (const t of parseDocument(String(text ?? '')).tables) {
    const at = statTableCols(t.header, words);
    if (!at) continue;
    for (const r of t.rows) if (clean(r[at[0]])) out.push({ cells: r, at, header: t.header });
  }
  return out;
}

// 蓝图设计对象稳定地址形态（仅在调用方未传完整蓝图地址集时作为兜底判定）
const NATIVE_ADDRESS = /^(?:view:[^/]+\/(?:node|flow|component):|contract:|relation:|decision:|gap:|blueprint:)\S+/;

/** 蓝图登记的缺口（合并 decisions_and_gaps 与 discovery，按 gap_id 去重），可选过滤已关闭项。 */
function blueprintGaps(bp, openOnly = false) {
  const out = new Map();
  for (const g of [...(bp?.decisions_and_gaps?.gaps ?? []), ...(bp?.discovery?.gaps ?? [])]) {
    const id = g?.gap_id ?? g?.id;
    if (!id || out.has(`gap:${id}`) || (openOnly && ['resolved', 'closed'].includes(String(g?.status ?? '').toLowerCase()))) continue;
    out.set(`gap:${id}`, { ref: `gap:${id}`, owner: String(g?.owner ?? '').trim(), unlock: String(g?.unlock_condition ?? g?.summary ?? g?.description ?? g?.question ?? '').trim(), impact: String(g?.impact ?? g?.current_impact ?? '').trim() });
  }
  return out;
}
export const formatGapDetail = (g) => `${g.ref}（负责方：${g.owner || '未写'}；解锁条件：${g.unlock || '未写'}${g.impact ? `；影响：${g.impact}` : ''}）`;
export const statDetailMeta = (d) => `**${d.title}**（${d.id}；依据 ${d.refs.join('、') || '—'}${d.badRefs?.length ? `；无效归属 ${d.badRefs.join('、')}` : ''}${d.gapDetails?.length ? `；关联缺口 ${d.gapDetails.map(formatGapDetail).join('；')}` : ''}）`;
export const externalGapLines = (items) => (items?.length
  ? ['仅挂蓝图缺口的埋点明细（当前未指向任何施工单位设计节点，暂不按本施工单位端侧表强制校验；实际埋点归属与端侧义务须由设计负责方与独立审查按缺口信息确认）：',
    ...items.flatMap(d => ['', statDetailMeta(d), '', d.body || '（正文为空）'])]
  : []);

/**
 * 施工单位承接的统计设计：`{ state, why?, details, unresolved, elsewhere, externalGaps, problems }`。
 * 按原生地址类型逐条核实：已解析的本 CU 地址不吞掉同条明细里的无效地址；合法他方与仅挂 gap 的明细分别归类并保留责任依据（不从 gap 前缀机械推断无义务）。
 */
export function designStatPoints(design) {
  if (!design?.blueprint) return { state: 'none', why: '没有蓝图，统计设计不从设计取', details: [], unresolved: [], elsewhere: [], externalGaps: [], problems: [] };
  const known = design.addresses instanceof Set ? design.addresses : null, valid = r => (known ? known.has(r) : NATIVE_ADDRESS.test(r) || Boolean(design.scope?.has(r))), gapsByRef = blueprintGaps(design.blueprint);
  const mine = [], elsewhere = [], externalGaps = [], unresolved = [], problems = [];
  for (const d of (design.blueprint.story_details ?? []).filter(x => x?.kind === 'event')) {
    const refs = (Array.isArray(d.evidence_refs) ? d.evidence_refs : []).map(r => String(r ?? '').trim()).filter(Boolean);
    const badRefs = refs.filter(r => !valid(r)), validRefs = refs.filter(valid);
    const validNonGapRefs = validRefs.filter(r => !r.startsWith('gap:'));
    const gapDetails = validRefs.filter(r => r.startsWith('gap:')).map(r => gapsByRef.get(r) ?? { ref: r, owner: '', unlock: '', impact: '' });
    const rows = tableRows(d.body, ['统计点']).map(({ cells, at }) => [cells[at[0]], ...cells.filter((_, i) => i !== at[0])]);
    const item = { id: d.id, title: d.title ?? d.id, body: String(d.body ?? '').trim(), refs, badRefs, lead: indicatorLead(d.body), gapRefs: gapDetails.map(g => g.ref), gapDetails, problems: indicatorShape(d), rows };
    if (!refs.length || badRefs.length) {
      unresolved.push(item);
      problems.push(`埋点明细「${item.title}」（${item.id}）的 evidence_refs 含无法解析为蓝图设计对象稳定地址的项（${badRefs.join('、') || '空'}）——不能当作无本单位埋点义务跳过，也不能因同条存在其他有效引用而忽略；由设计负责方在蓝图 story_details[].evidence_refs 修正为可解析的原生地址`);
    }
    const gapOnlyRefs = !badRefs.length && validRefs.length > 0 && validNonGapRefs.length === 0;
    if (gapOnlyRefs) {
      externalGaps.push(item);
    } else if (design.scope ? validNonGapRefs.some(r => design.scope.has(r)) : validNonGapRefs.length > 0) {
      mine.push(item);
    } else if (validNonGapRefs.length > 0) {
      elsewhere.push(item);
    }
  }
  if (!mine.length) return unresolved.length
    ? { state: 'unresolved', why: problems.join('；'), details: [], unresolved, elsewhere, externalGaps, problems }
    : { state: 'missing', why: (elsewhere.length || externalGaps.length)
      ? `蓝图 ${design.blueprint.blueprint_id} 的埋点明细${elsewhere.length ? `归属其他施工单位（${elsewhere.map(d => d.id).join('、')}）` : ''}${elsewhere.length && externalGaps.length ? '，另有' : ''}${externalGaps.length ? `仅挂蓝图缺口（${externalGaps.map(d => d.id).join('、')}），尚未指向本施工单位设计节点（实际端侧或外部义务待设计负责方与独立审查结合缺口信息确认）` : '，未落在本施工单位'}`
      : `蓝图 ${design.blueprint.blueprint_id} 没有落在本施工单位的埋点明细`, details: [], unresolved: [], elsewhere, externalGaps, problems: [] };
  return { state: mine.some(d => d.rows.length) ? 'ready' : 'empty', details: mine, unresolved, elsewhere, externalGaps, problems };
}

/** 明细正文里的有效行：去空行与注释行。 */
const bodyLines = (body) => String(body ?? '').split(/\r?\n/).map(l => l.trim()).filter(l => l && !l.startsWith('<!--'));

/** 指标的定义段：第一张表之前的第一行正文；没有为空串。 */
const indicatorLead = (body) => { const lines = bodyLines(body), i = lines.findIndex(l => l.startsWith('|')); return (i < 0 ? lines : lines.slice(0, i))[0] ?? ''; };

/**
 * 一条埋点明细的结构形状：第一张表之前有定义段、有表头含「统计点」的点位表且至少一行。
 * 只报结构事实，不按正文词句（如「纯外部」「不涉及：」）作语义豁免；业务适用性由独立审查核实。
 */
function indicatorShape(detail) {
  const where = `埋点明细「${detail.title ?? detail.id}」（${detail.id}）`, problems = [];
  if (!indicatorLead(detail.body)) problems.push(`${where}缺定义段——第一张表之前的第一行正文按定义段读`);
  if (!tableRows(detail.body, ['统计点']).length) problems.push(`${where}没有统计点——统计点取表头含「统计点」的表里非空的那一格，说明表不算`);
  return problems;
}

const list = (x) => (Array.isArray(x) ? x : []);
const value = (v) => (typeof v === 'string' ? v : JSON.stringify(v));
const nonEmpty = (v) => v !== undefined && v !== null && v !== '' && (!Array.isArray(v) || v.length > 0);

/** 统一渲染验收条目（criteria、boundaries 与存在时的 performance；过滤空字段）。 */
export function formatAcceptanceEntries(acceptance) {
  return ['criteria', 'boundaries', 'performance'].flatMap(k => list(acceptance?.[k]).flatMap(c => [
    `- ${k} \`${c?.id ?? '（没写 id）'}\``,
    ...Object.entries(c ?? {}).filter(([key, v]) => key !== 'id' && nonEmpty(v)).map(([key, v]) => `  - ${key}：${value(v)}`),
  ]));
}

/**
 * 埋点在施工单位的落实处并列送到作者与审查者，都是原文：蓝图埋点明细的完整正文与它的身份、依据地址、关联 gap，
 * 以及契约里各方法的说明。
 */
export function statDelivery(design, contracts) {
  const want = designStatPoints(design);
  if (want.state === 'none') return [];
  if (want.state === 'missing' && !want.problems.length) return externalGapLines(want.externalGaps);
  if (want.state === 'unresolved') return ['埋点明细归属解析失败（阻塞，不能当作无埋点义务跳过）：', ...want.problems.map(p => `- ${p}`), ...(want.externalGaps.length ? ['', ...externalGapLines(want.externalGaps)] : [])];
  const methods = list(contracts?.interfaces).flatMap(i => list(i?.methods).filter(m => String(m?.description ?? '').trim()).map(m => `- \`interfaces.${entityId('interfaces', i)}.${m.name}\`：${String(m.description).trim()}`));
  return ['埋点明细（蓝图 story_details 里的 event，落在本施工单位；正文照录；本端观察什么、谁能结算、哪些部分尚未定，请指回本轮设计；遇到无法解析的承担对象，指出对应明细）：',
    ...want.problems.map(p => `- **归属缺口**：${p}`),
    ...want.details.flatMap(d => ['', statDetailMeta(d), '', d.body || '（正文为空）', ...d.problems.map(p => `- 形状缺口：${p}——设计负责方在蓝图里补齐（若属外部结算无本端点位，须由独立审查核实归属与未决边界）`)]),
    ...(want.externalGaps.length ? ['', ...externalGapLines(want.externalGaps)] : []),
    '', '契约方法说明（没有 plan.md 时，统计点、适用结果与验证方式写在这里）：', ...(methods.length ? methods : ['- （契约方法都没有说明）'])];
}

/** plan.md「宿主扩展（可选）」下的规范「埋点」小节及其直接所属行区间（止于下一任意标题，不吞入历史/说明子节）。 */
export const planEventSection = (doc) => {
  const host = doc.headings.find(h => h.level === 2 && h.name === '宿主扩展（可选）');
  const sub = host && doc.headings.find(h => h.level === 3 && h.at > host.at && h.at < headingEnd(doc, host) && h.name === '埋点');
  return sub ? { from: sub.at, to: doc.headings.find(h => h.at > sub.at)?.at ?? doc.lines.length } : null;
};

/** 完整 plan.md 里「宿主扩展（可选）·埋点」直接所属的逐点落实行；缺该职责段时不回捞全文或历史段。 */
export function planStatRows(planText) {
  const doc = parseDocument(String(planText ?? '')), sec = planEventSection(doc);
  return sec ? tableRows(doc.lines.slice(sec.from, sec.to).join('\n'), ['统计点', '责任方法']).map(({ cells, at, header }) => {
    const rc = statTableCols(header, ['结果'])?.[0];
    return { point: clean(cells[at[0]]), methods: clean(cells[at[1]]).match(METHOD_REF) ?? [], result: rc !== undefined ? clean(cells[rc]) : null, cells };
  }) : [];
}
