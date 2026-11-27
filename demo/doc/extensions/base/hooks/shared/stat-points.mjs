/**
 * 统计点 —— 设计里的埋点明细与 plan 的逐点落实，plan 门禁与审查共用这一份。
 *
 * 设计侧从施工单位的蓝图读：`story_details` 里 `kind: event`、依据落在本单位设计引用上的明细，正文里表头含「统计点」
 * 的表逐行是统计点；一条明细是一个指标，缺定义段或点位表的形状缺口随明细一起交给作者与审查。plan 侧从 plan.md 读：表头同时含「统计点」与「责任方法」的表，同一统计点可以有多行结果。
 * 只认这两个列名，不认任何知识文件名、渠道名、结果枚举或编码——那些只在项目知识里。
 */
import { headingEnd, parseDocument } from '../../skills/story/scripts/core/story/document.mjs';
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
    for (const r of t.rows) if (clean(r[at[0]])) out.push({ cells: r, at });
  }
  return out;
}

// 蓝图设计对象稳定地址形态（仅在调用方未传完整蓝图地址集时作为兜底判定）
const NATIVE_ADDRESS = /^(?:view:[^/]+\/(?:node|flow|component):|contract:|relation:|decision:|gap:|blueprint:)\S+/;
// 合法纯外部取数声明（有定义与归属、无本端统计点时不硬造逐点表）
const EXTERNAL_ONLY_RE = /(?:纯外部取数|无本端(?:统计点|埋点|上报点)|本端无(?:统计点|埋点|上报点)|全部(?:由)?外部(?:取数|统计))/;

/**
 * 施工单位承接的统计设计：`{ state, why?, details, unresolved, elsewhere, problems }`。
 * state：`none` 没有蓝图（平铺维护 Feature）、`unresolved` 存在 evidence_refs 无法解析为蓝图设计对象的埋点明细、
 * `missing` 无埋点明细或全部明确归属其他施工单位、`external_only` 合法纯外部取数（无本端点位）、
 * `empty` 本单位有明细但缺统计点表、`ready` 有统计点。`rows` 的第一格是统计点，其余格照原表。
 *
 * @param {{blueprint?: object, scope: Set<string>|null, addresses?: Set<string>|null}} design `featureKnowledge` 的结果
 */
export function designStatPoints(design) {
  if (!design?.blueprint) return { state: 'none', why: '没有蓝图，统计设计不从设计取', details: [], unresolved: [], elsewhere: [], problems: [] };
  const known = design.addresses instanceof Set ? design.addresses : null;
  const valid = r => (known ? known.has(r) : NATIVE_ADDRESS.test(r) || Boolean(design.scope?.has(r)));
  const mine = [], elsewhere = [], unresolved = [];
  for (const d of (design.blueprint.story_details ?? []).filter(x => x?.kind === 'event')) {
    const refs = (Array.isArray(d.evidence_refs) ? d.evidence_refs : []).map(r => String(r ?? '').trim()).filter(Boolean);
    const rows = tableRows(d.body, ['统计点']).map(({ cells, at }) => [cells[at[0]], ...cells.filter((_, i) => i !== at[0])]);
    const lead = indicatorLead(d.body), externalOnly = Boolean(lead && !rows.length && EXTERNAL_ONLY_RE.test(String(d.body ?? '')));
    const item = { id: d.id, title: d.title ?? d.id, body: String(d.body ?? '').trim(), refs, lead, externalOnly, problems: externalOnly ? [] : indicatorShape(d), rows };
    if (!design.scope) { if (refs.length && !refs.some(valid)) unresolved.push(item); mine.push(item); }
    else if (refs.some(r => design.scope.has(r))) mine.push(item);
    else (refs.some(valid) ? elsewhere : unresolved).push(item);
  }
  const problems = unresolved.map(d => `埋点明细「${d.title}」（${d.id}）的 evidence_refs（${d.refs.join('、') || '空'}）无法解析为蓝图设计对象稳定地址——不能当作无本单位埋点义务跳过；由设计负责方在蓝图 story_details[].evidence_refs 补可解析的设计对象地址（材料出处另写正文或 provenance）`);
  if (!mine.length) {
    if (unresolved.length) return { state: 'unresolved', why: problems.join('；'), details: [], unresolved, elsewhere, problems };
    const why = elsewhere.length ? `蓝图 ${design.blueprint.blueprint_id} 的埋点明细均归属其他施工单位（${elsewhere.map(d => d.id).join('、')}），本施工单位无埋点义务` : `蓝图 ${design.blueprint.blueprint_id} 没有落在本施工单位的埋点明细`;
    return { state: 'missing', why, details: [], unresolved: [], elsewhere, problems: [] };
  }
  const state = mine.some(d => d.rows.length) ? 'ready' : mine.every(d => d.externalOnly) ? 'external_only' : 'empty';
  return { state, ...(state === 'external_only' ? { why: `蓝图 ${design.blueprint.blueprint_id} 落在本施工单位的埋点明细均为纯外部取数，无本端统计点，不硬造逐点表` } : {}), details: mine, unresolved, elsewhere, problems };
}

/** 明细正文里的有效行：去空行与注释行。 */
const bodyLines = (body) => String(body ?? '').split(/\r?\n/).map(l => l.trim()).filter(l => l && !l.startsWith('<!--'));

/** 指标的定义段：第一张表之前的第一行正文；没有为空串。 */
function indicatorLead(body) {
  const lines = bodyLines(body);
  const first = lines.findIndex(l => l.startsWith('|'));
  return (first < 0 ? lines : lines.slice(0, first))[0] ?? '';
}

/**
 * 一条埋点明细就是一个指标，它的形状：第一张表之前有定义段，有表头含「统计点」的点位表且至少一行；
 * 说明表不算点位，统计点列不必在第一列。正文以「不涉及：<依据>」起头的不判。只核结构，不核指标名、统计点名与结果写法。
 */
function indicatorShape(detail) {
  const where = `埋点明细「${detail.title ?? detail.id}」（${detail.id}）`;
  if (/^(本需求)?不涉及[:：]\s*\S/.test(bodyLines(detail.body)[0] ?? '')) return [];
  const problems = [];
  if (!indicatorLead(detail.body)) problems.push(`${where}缺定义段——第一张表之前的第一行正文按定义段读`);
  if (!tableRows(detail.body, ['统计点']).length) {
    problems.push(`${where}没有统计点——统计点取表头含「统计点」的表里非空的那一格，说明表不算`);
  }
  return problems;
}

const list = (x) => (Array.isArray(x) ? x : []);
const value = (v) => (typeof v === 'string' ? v : JSON.stringify(v));

/**
 * 埋点在施工单位的落实处并列送到作者与审查者，都是原文：蓝图埋点明细的完整正文与它的身份、依据地址，
 * 契约里各方法的说明，验收的完整条目（各字段照录，含验证字段）。
 * 没有 plan.md 时统计点、适用结果与验证方式就写在方法说明（`interfaces[].methods[].description`）与验收里；
 * 哪些相关、对不对得上由作者与审查逐点判，这里只并列。没有落在本单位的埋点明细时为空。
 */
export function statDelivery(design, contracts, acceptance) {
  const want = designStatPoints(design);
  if (want.state === 'none' || want.state === 'missing') return [];
  if (want.state === 'unresolved') return ['埋点明细归属解析失败（阻塞，不能当作无埋点义务跳过）：', ...want.problems.map(p => `- ${p}`)];
  const methods = list(contracts?.interfaces).flatMap(i => list(i?.methods).filter(m => String(m?.description ?? '').trim())
    .map(m => `- \`interfaces.${entityId('interfaces', i)}.${m.name}\`：${String(m.description).trim()}`));
  const cases = ['criteria', 'boundaries', 'performance'].flatMap(k => list(acceptance?.[k]).flatMap(c =>
    [`- ${k} \`${c?.id ?? '（没写 id）'}\``, ...Object.entries(c ?? {}).filter(([key]) => key !== 'id')
      .map(([key, v]) => `  - ${key}：${value(v)}`)]));
  return ['埋点明细（蓝图 story_details 里的 event，落在本施工单位；正文照录）：',
    ...(want.state === 'external_only' ? [`- 说明：${want.why}`] : []),
    ...want.problems.map(p => `- 归属缺口：${p}`),
    ...want.details.flatMap(d => ['', `**${d.title}**（${d.id}；依据 ${d.refs.join('、') || '—'}）`, '', d.body || '（正文为空）',
      ...d.problems.map(p => `- 形状缺口：${p}——设计负责方在蓝图里补齐`)]),
    '', '契约方法说明（没有 plan.md 时，统计点、适用结果与验证方式写在这里）：',
    ...(methods.length ? methods : ['- （契约方法都没有说明）']),
    '', '验收条目（完整字段）：', ...(cases.length ? cases : ['- （没有验收条目）'])];
}

/** plan.md「宿主扩展（可选）」下的规范「埋点」小节及其直接所属行区间（止于下一任意标题，不吞入历史/说明子节）。 */
export const planEventSection = (doc) => {
  const host = doc.headings.find(h => h.level === 2 && h.name === '宿主扩展（可选）');
  const sub = host && doc.headings.find(h => h.level === 3 && h.at > host.at && h.at < headingEnd(doc, host) && h.name === '埋点');
  return sub ? { from: sub.at, to: doc.headings.find(h => h.at > sub.at)?.at ?? doc.lines.length } : null;
};

/** 完整 plan.md 里「宿主扩展（可选）·埋点」直接所属的逐点落实行；缺该职责段时不回捞全文或历史段。 */
export function planStatRows(planText) {
  const doc = parseDocument(String(planText ?? ''));
  const sec = planEventSection(doc);
  return sec ? tableRows(doc.lines.slice(sec.from, sec.to).join('\n'), ['统计点', '责任方法']).map(({ cells, at }) => ({ point: clean(cells[at[0]]), methods: clean(cells[at[1]]).match(METHOD_REF) ?? [], cells })) : [];
}
