/**
 * 统计点 —— 设计里的埋点明细与 plan 原文投递，plan 门禁、作者任务与独立审查共用这一份。
 *
 * 设计侧从施工单位的蓝图读：`story_details` 里 `kind: event`、依据落在本单位设计引用上的明细；
 * 按原生地址核对归属与外部缺口，并原样将明细正文、契约方法说明与 plan.md「埋点」小节并列交给独立审查。
 * 不写死固定表头列名、不做去空白词面配对。
 */
import { headingEnd, parseDocument } from '../../skills/story/scripts/core/story-doc.mjs';
import { entityId } from './contracts.mjs';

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
const formatGapDetail = (g) => `${g.ref}（负责方：${g.owner || '未写'}；解锁条件：${g.unlock || '未写'}${g.impact ? `；影响：${g.impact}` : ''}）`;
const statDetailMeta = (d) => `**${d.title}**（${d.id}；依据 ${d.refs.join('、') || '—'}${d.badRefs?.length ? `；无效归属 ${d.badRefs.join('、')}` : ''}${d.gapDetails?.length ? `；关联缺口 ${d.gapDetails.map(formatGapDetail).join('；')}` : ''}）`;
export const externalGapLines = (items) => (items?.length
  ? ['仅挂蓝图缺口的埋点明细（当前未指向任何施工单位设计节点，暂不按本施工单位端侧义务强制校验；实际埋点归属与端侧义务须由设计负责方与独立审查按缺口信息确认）：',
    ...items.flatMap(d => ['', statDetailMeta(d), '', d.body || '（正文为空）'])]
  : []);

/**
 * 施工单位承接的统计设计：`{ state, why?, details, unresolved, elsewhere, externalGaps, problems }`。
 * 按原生地址类型逐条核实：已解析的本 CU 地址不吞掉同条明细里的无效地址；合法他方与仅挂 gap 的明细分别归类并保留责任依据。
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
    const body = String(d.body ?? '').trim();
    const shapeProblems = body ? [] : [`埋点明细「${d.title ?? d.id}」（${d.id}）正文为空——由设计负责方在蓝图 story_details 补齐`];
    const item = { id: d.id, title: d.title ?? d.id, body, refs, badRefs, gapRefs: gapDetails.map(g => g.ref), gapDetails, problems: shapeProblems };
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
  return { state: 'ready', details: mine, unresolved, elsewhere, externalGaps, problems };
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
    ...want.details.flatMap(d => ['', statDetailMeta(d), '', d.body || '（正文为空）', ...d.problems.map(p => `- 明细缺口：${p}`)]),
    ...(want.externalGaps.length ? ['', ...externalGapLines(want.externalGaps)] : []),
    '', '契约方法说明（没有 plan.md 时，统计点、适用结果与验证方式写在这里）：', ...(methods.length ? methods : ['- （契约方法都没有说明）'])];
}

/** plan.md「宿主扩展（可选）」下的规范「埋点」小节及其直接所属行区间（止于下一任意标题，不吞入历史/说明子节）。 */
export const planEventSection = (doc) => {
  const host = doc.headings.find(h => h.level === 2 && h.name === '宿主扩展（可选）');
  const sub = host && doc.headings.find(h => h.level === 3 && h.at > host.at && h.at < headingEnd(doc, host) && h.name === '埋点');
  return sub ? { from: sub.at, to: doc.headings.find(h => h.at > sub.at)?.at ?? doc.lines.length } : null;
};

const NON_METHOD_EXTS = new Set([
  'ets', 'ts', 'tsx', 'js', 'jsx', 'mjs', 'cjs', 'md', 'yaml', 'yml', 'json', 'json5',
  'png', 'jpg', 'jpeg', 'webp', 'gif', 'svg', 'txt', 'xml', 'html', 'css', 'log', 'csv',
  'pdf', 'docx', 'doc', 'py', 'java', 'kt', 'swift', 'c', 'cpp', 'h', 'hpp', 'sh', 'ps1',
]);
const EXPLICIT_METHOD_RE = /(?<![A-Za-z0-9_./-])([A-Z][A-Za-z0-9_$]*)\.([a-z][A-Za-z0-9_$]*)(?:\(\))?(?![A-Za-z0-9_./-])/g;

/** 取出 plan.md「宿主扩展（可选）·埋点」小节原文及起始行号（供独立审查原样对照，不限定表头列名）。 */
export function planEventSectionRaw(planText) {
  const doc = parseDocument(String(planText ?? '')), sec = planEventSection(doc);
  if (!sec) return { present: false, line: null, text: '', bodyEmpty: true, explicitMethods: [] };
  const bodyLines = doc.lines.slice(sec.from + 1, sec.to).map(l => l.trim()).filter(l => l && !l.startsWith('<!--'));
  const secText = doc.lines.slice(sec.from, sec.to).join('\n').trim();
  const explicitMethods = [];
  const seen = new Set();
  for (const t of parseDocument(secText).tables) {
    const lineNo = sec.from + t.line + 1;
    t.rows.forEach((row, rIdx) => {
      for (const cell of row) {
        const cleaned = String(cell ?? '').replace(/[`*]/g, '');
        for (const m of cleaned.matchAll(EXPLICIT_METHOD_RE)) {
          if (NON_METHOD_EXTS.has(m[2].toLowerCase())) continue;
          const ref = `${m[1]}.${m[2]}`;
          const key = `${lineNo}:${rIdx}:${ref}`;
          if (!seen.has(key)) {
            seen.add(key);
            explicitMethods.push({ ref, line: lineNo + 2 + rIdx });
          }
        }
      }
    });
  }
  return { present: true, line: sec.from + 1, text: secText, bodyEmpty: bodyLines.length === 0, explicitMethods };
}
