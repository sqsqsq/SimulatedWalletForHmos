/**
 * Story 的独立审查 —— 准备这一次的审查对象与任务，接收并核独立读者自己写入报告文件的完整报告。
 *
 * - **准备**：写审查任务，按审查对象算材料键，定这一次唯一的报告文件，生成派审载体 `dispatch.md`（Story 路径与分段行区间、材料键、
 *   后读任务、最近一份原报告与报告位置）。没有原报告时请读者先分段读成品；有原报告时载体写明这是全篇复核（或补正上一份报告）。
 *   载体把报告文件分配为读者这一次唯一可写的位置，其余材料、旧报告、prepared 与 dispatch 只读；读者在完成调用前以同一正文
 *   保存完整报告，最终回复仍给同一份。父作者只在读者这次独立调用已结束、且拿到的最终回复与报告文件是一份完整正文时重跑准备：
 *   开头三行合格、材料键是派审时那一份，就记成最近一次可消费的报告（`last_received`：材料键、报告位置与原样字节摘要）；
 *   不合格的报告留在原处，不覆盖它，下一份报告另起位置。接收器不读宿主会话，调用结束与 final 是否完整由父作者按工具说明判断。
 *   最近可消费的报告就是当前材料键且结论是 pass / warn 时直接复用，不再派审。
 * - **核结果**：显式 check、登记、交付门与状态共用这一份判定，只读：审的是不是现在这份、报告是不是原样、读者写的结论。
 *
 * | 结果 | 含义 |
 * |---|---|
 * | pass / warn | 可以登记交付；warn 的建议在原样报告里 |
 * | fail | 读者结论 fail；或最近一份可消费报告判了 fail，之后还没有新的可消费报告（已知必修未复核） |
 * | rereview_pending | 已有前报但正式稿已变更或旧报告需重派，本次无可用读者：保留前报且不标为未审，阻断登记、交付与收口 |
 * | unreviewed | 首次无前报且准备时没有可用的独立读者：如实记为未审，准备时把审查状态写进 Story 交付章；不是业务完成、设计准入或发布质量结论 |
 * | report_missing | 还没准备，或读者没有写入报告文件 |
 * | report_unreceived | 报告在，开头三行合格，还没经准备接收 |
 * | report_invalid | 报告开头三行不合格，或接收之后原件被改、不在了 |
 * | subject_stale | 当前材料与准备时不同，或报告写的材料键不是这一份 |
 * | input_invalid | 审查对象不全，或准备记录、派审载体对不上 |
 *
 * 脚本只核开头三行与原样；审查做没做够、发现与结论是否相称由独立读者负责，脚本不从正文推结论，也不判复核范围。
 */
import * as crypto from 'node:crypto';
import * as fs from 'node:fs';
import * as path from 'node:path';
import { readerReviewTask } from '../../../../../hooks/shared/reader-review-task.mjs';
import { readJson, readText, replaceFile } from './context.mjs';
import { chapterSpan, headingEnd, normalizeHeading, parseDocument, storySections, zoneBlock, zoneSpan } from './document.mjs';
import { TASK, materialKey, reviewObject, withTaskRow } from './review-object.mjs';
import { designSource } from './design-source.mjs';
import { CONCLUSIONS } from './review-report-contract.mjs';
import { canonicalStoryBytes, formalFigures, reviewCheck } from './figure-view.mjs';

const reply = n => `review-original.${n}.md`;
const sha256 = data => crypto.createHash('sha256').update(data).digest('hex');
const CHAPTER_ANCHOR = /^<!--\s*story-build:chapter\s+/;
const FIGURE_ID = /^[A-Za-z0-9][\w-]*$/;

/** 实际交给读者打开的磁盘 AR/story.md 两段物理行区间（§1 与 §2–4）：与当前视图（Mermaid 或已审 SVG）一致，1-based 闭区间。 */
function readingRanges(ctx) {
  const raw = readText(ctx.storyPath), text = raw?.replace(/^\uFEFF/, '') ?? '';
  const lines = text.split(/\r?\n/), sections = text ? storySections(text) : [];
  if (!sections.length) return { ch1: null, ch2to4: null };
  const chapters = ctx.contract?.chapters ?? [];
  const findAt = (def, fallback) => {
    const hit = def ? sections.findIndex(s => normalizeHeading(s.title) === normalizeHeading(def.title)) : -1;
    return hit >= 0 ? hit : (fallback < sections.length ? fallback : -1);
  };
  const span = (fromIdx, nextIdx) => {
    if (fromIdx < 0 || fromIdx >= sections.length) return null;
    const sec = sections[fromIdx];
    let end = nextIdx >= 0 && nextIdx < sections.length ? sections[nextIdx].at : lines.length;
    while (end > sec.at + 1 && (!lines[end - 1].trim() || CHAPTER_ANCHOR.test(lines[end - 1].trim()))) end -= 1;
    return { start: sec.at + 1, end: Math.max(sec.at + 1, end), title: sec.raw };
  };
  const p1 = findAt(chapters[0], 0), p2 = findAt(chapters[1], p1 + 1), p5 = p2 >= 0 ? findAt(chapters[4], p2 + 3) : -1;
  return { ch1: span(p1, p1 + 1), ch2to4: span(p2, p5 >= 0 ? p5 : sections.length) };
}

function places(ctx) {
  const dir = path.join(ctx.featureRoot, ...TASK.slice(0, -1));
  return { dir, prepared: path.join(dir, 'prepared.json'), dispatch: path.join(dir, 'dispatch.md') };
}

const abs = (ctx, rel) => path.join(ctx.projectRoot, ...String(rel).split('/'));
const relOf = (ctx, file) => path.relative(ctx.projectRoot, file).split(path.sep).join('/');
const bytesOf = (ctx, rel) => { try { return fs.readFileSync(abs(ctx, rel)); } catch { return null; } };

const filled = v => typeof v === 'string' && v.length > 0;
//: 准备记录里 prepare 与 check 实际要用的字段
const PREPARED_FIELDS = [['material_key', filled], ['project_root', filled], ['report_dir', filled], ['report_file', filled]];
//: 旧版审查格式才有的字段：当前版本不读这种记录
const RETIRED_FIELDS = ['review_contexts', 'review_context', 'report_dirs', 'unresolved_fail', 'originals'];

/**
 * 准备记录，prepare 与 check 共用：不存在是首次（`record` 为 null）；在却读不出、不是 JSON 对象、缺必需字段或是旧版格式是输入故障，
 * 给出诊断，不当首次——它记着最近一次可消费的报告。
 *
 * @returns {{record: object|null}|{error: string}}
 */
export function preparedRecord(ctx) {
  const file = places(ctx).prepared;
  if (!fs.existsSync(file)) return { record: null };
  const text = readText(file);
  let record = null;
  try { record = text === null ? null : JSON.parse(text); } catch { record = null; }
  const isObject = Boolean(record) && typeof record === 'object' && !Array.isArray(record);
  const missing = isObject ? PREPARED_FIELDS.filter(([k, ok]) => !ok(record[k])).map(([k]) => k) : [];
  const retired = isObject ? RETIRED_FIELDS.filter(k => k in record) : [];
  if (isObject && !missing.length && !retired.length) return { record };
  const why = text === null ? '读不出' : !isObject ? '不是合法的 JSON 对象'
    : retired.length ? `是旧版审查格式（含 ${retired.join('、')}），当前版本不读它` : `缺 ${missing.join('、')}`;
  return { error: `准备记录 ${relOf(ctx, file)} ${why}：它记着最近一次可消费的独立报告，不能当作首次准备。`
    + '现场保留未动；恢复它的合法原记录后重跑 prepare，没有可靠的原记录交维护者处理' };
}

const visibleBody = (lines) => lines.join('\n').replace(/<!--[\s\S]*?-->/g, '').split(/\r?\n/).map(l => l.trim())
  .filter(l => l && !/^(?:`{3,}|~{3,}|[-*_]{3,}$)/.test(l))
  .map(l => l.replace(/^(?:>\s*)*(?:#+\s*|(?:[-*+]|\d+[.)、])\s+)?/, '').replace(/(\*{1,3}|_{1,3}|~~|`+)/g, '').trim())
  .filter(Boolean).join(' ');

const hasSubstantiveText = (body) => /[a-zA-Z0-9\u4e00-\u9fff]/.test(body) && !/^(?:ok|pass|warn|fail|通过)[。.!！]*$/i.test(body);

/** 首次审查（及其格式补正）须含读者可见的非空 `## 第一章首答` 章节：先剥离 HTML 注释再切章，防止注释内藏标题蒙混过关。 */
function hasFirstAnswer(bodyLines) {
  const doc = parseDocument(bodyLines.join('\n').replace(/<!--[\s\S]*?-->/g, ''));
  const sec = doc.headings.find(h => h.level === 2 && h.name === '第一章首答');
  if (!sec) return false;
  return hasSubstantiveText(visibleBody(doc.lines.slice(sec.at + 1, headingEnd(doc, sec))));
}

/** 从任意报告读取第 2 行 raw conclusion，仅用于在旧版缺字段 fail 报告重派期间保持已知必修阻断，不作签收依据。 */
const rawConclusion = text => new RegExp(`^conclusion: *(${CONCLUSIONS.join('|')}) *$`).exec(String(text).replace(/^\uFEFF/, '').split(/\r?\n/)[1] ?? '')?.[1] ?? null;
const formalFigureIds = ctx => formalFigures(canonicalStoryBytes(ctx.featureRoot).text).map(f => f.id);

function parseEnhanceFigures(line, figureIds = null) {
  const raw = /^enhance_figures: *(.+?) *$/.exec(line)?.[1]?.trim();
  if (!raw) return { problem: '第 3 行要是 `enhance_figures: none` 或逗号分隔的正式图 ID（不能省略、留空或与前两行合并）' };
  if (raw === 'none') return { enhanceFigures: [] };
  const items = raw.split(',').map(s => s.trim()), seen = new Set();
  for (const id of items) {
    if (!id) return { problem: '`enhance_figures` 里不能有空项或多余逗号' };
    if (id === 'none') return { problem: '`enhance_figures` 不能把 `none` 与具体图 ID 混写' };
    if (seen.has(id)) return { problem: `\`enhance_figures\` 重复点名了图 ID「${id}」` };
    seen.add(id);
    if (!FIGURE_ID.test(id)) return { problem: `\`enhance_figures\` 里的「${id}」不是合法图 ID` };
    if (Array.isArray(figureIds) && !figureIds.includes(id)) {
      return { problem: `\`enhance_figures\` 点名的图「${id}」不在当前正文正式图里（当前正式图：${figureIds.join('、') || '无'}）——需新增图请按 MAJOR 退原作者先写回正式稿并 project` };
    }
  }
  return { enhanceFigures: items };
}

/** 报告开头三行：`material_key: <64 位>`、`conclusion: pass|warn|fail`、`enhance_figures: none|<ID,...>`，剥离注释与装饰后须有可见正文；首次及其补正另核非空 `## 第一章首答`。 */
function headOf(text, { requireFirstAnswer = false, figureIds = null } = {}) {
  const lines = String(text).replace(/^\uFEFF/, '').split(/\r?\n/), rest = lines.slice(3);
  const [first = '', second = '', third = ''] = lines, key = /^material_key: *([0-9a-f]{64}) *$/.exec(first)?.[1];
  const conclusion = new RegExp(`^conclusion: *(${CONCLUSIONS.join('|')}) *$`).exec(second)?.[1];
  if (!key || !conclusion) {
    return { problem: `报告开头三行要是 \`material_key: <64 位材料键>\`、\`conclusion: ${CONCLUSIONS.join('|')}\` 与 \`enhance_figures: none|<正式图 ID>\`（现在前两行是「${first.slice(0, 80)}」「${second.slice(0, 80)}」）` };
  }
  const ef = parseEnhanceFigures(third, figureIds);
  if (ef.problem) return { problem: `${ef.problem}（现在第 3 行是「${third.slice(0, 80)}」）` };
  if (!hasSubstantiveText(visibleBody(rest))) {
    return { problem: '报告缺少读者可见正文（仅三行头、纯注释或裸结论回显）——请交回原独立读者写入完整正文并在最终回复原样返回' };
  }
  if (requireFirstAnswer && !hasFirstAnswer(rest)) {
    return { problem: '首次审查（或更换隔离读者 / 格式补正）报告缺少非空的 `## 第一章首答` 章节——请交回独立读者补写非空 `## 第一章首答` 并在完整报告中一并写入' };
  }
  return { key, conclusion, enhanceFigures: ef.enhanceFigures };
}

/** 最近一次可消费报告的原件还是接收时那份字节：不是时给出原因。 */
function lastProblem(ctx, last) {
  const bytes = last ? bytesOf(ctx, last.report_file) : null;
  if (!last || (bytes && sha256(bytes) === last.report_sha256)) return null;
  return `最近接收的原报告 ${last.report_file} ${bytes ? '接收之后被改过' : '不在了'}：它是独立读者写入的原件，恢复原样；`
    + '恢复不了就保留现场，重新 prepare 交独立读者另写一份新报告';
}

/** 最近一次可消费报告的头解析与 rawFail 状态；原件不是接收时那份时为 null。 */
function lastHeadOf(ctx, last, figureIds = null) {
  const bytes = last && !lastProblem(ctx, last) ? bytesOf(ctx, last.report_file) : null;
  if (!bytes) return null;
  const text = bytes.toString('utf-8');
  return { text, head: headOf(text, { figureIds }), rawFail: rawConclusion(text) === 'fail' };
}

/**
 * 接收上一次准备给出的报告：开头三行合格、材料键是派审时那一份，就成为最近一次可消费的报告；不合格的留在原处、
 * 不更新最近报告，原因随下一次派审交回读者。调用方只在读者这次独立调用已结束、且最终回复与报告文件是一份完整正文时
 * 重跑准备，不以中途存在的文件为准；接收器不读宿主会话，结束与完整性由调用方按工具说明判断。
 */
function receive(ctx, was, figureIds = null, askedMode = null) {
  const last = was?.last_received ?? null;
  if (!was || was.reused || last?.report_file === was.report_file) return { last, invalid: null };
  const bytes = bytesOf(ctx, was.report_file);
  if (bytes === null) return { last, invalid: null };
  const text = bytes.toString('utf-8');
  const readerMode = askedMode ?? was.reader_mode ?? null;
  const requireFirstAnswer = !last || readerMode === 'replace';
  const head = headOf(text, { requireFirstAnswer, figureIds: was.formal_figure_ids ?? figureIds });
  const problem = head.problem
    ?? (head.key !== was.material_key ? `报告写的材料键 ${head.key.slice(0, 16)}… 不是派审时的 ${was.material_key.slice(0, 16)}…` : null);
  if (problem) return { last, invalid: { material_key: was.material_key, report_file: was.report_file, problem } };
  return { last: { material_key: was.material_key, report_file: was.report_file, report_sha256: sha256(bytes) }, invalid: null };
}

/**
 * 审查对象与它的材料键：任务先按对象生成（任务也是对象的一部分），对象核验通过才落盘任务，再补上任务那一行算键。
 * 对象不全（含比较依据缺件、摘要不符）时返回它的 problems，不写任务、不换掉盘上原来那一份有效载体。
 */
function stageObject(ctx) {
  const base = reviewObject(ctx.projectRoot, ctx.args.feature, { withTask: false, source: designSource(ctx) });
  if (base.problems.length) return { object: base, key: null };
  const task = path.join(ctx.featureRoot, ...TASK);
  const taskText = `${readerReviewTask(ctx.projectRoot, ctx.args.feature, base)}\n`;
  if (readText(task) !== taskText) fs.writeFileSync(task, taskText, 'utf-8');
  const object = withTaskRow(ctx.projectRoot, ctx.args.feature, base);
  return { object, key: object.problems.length ? null : materialKey(ctx.projectRoot, object.rows) };
}

/** 报告目录里已有报告的编号。 */
function replyNumbers(ctx, reportDir) {
  const dir = abs(ctx, reportDir);
  return fs.existsSync(dir) ? fs.readdirSync(dir).map(f => Number(/^review-original\.(\d+)\.md$/.exec(f)?.[1])).filter(Boolean) : [];
}

/**
 * 准备这一次的审查。调用方已重投附录、编号并过了结构检查。
 * 最近可消费的 pass / warn 正是当前对象时直接复用，不改动审查状态；否则调 `restage` 按本次读者情况重写审查状态，
 * 它返回审查状态有没有变（变了它已重新定稿），变了才重取审查对象；
 * 再给报告位置：同一份材料的报告还没来就沿用原位置，其余另起下一个编号。
 *
 * @param {{reportDir?: string|null, restage: () => boolean}} opts
 */
export function prepareReview(ctx, { reportDir: asked = null, readerMode: askedMode = null, restage = () => false, finalizeView = null } = {}) {
  const { dir, prepared, dispatch } = places(ctx);
  const before = preparedRecord(ctx);
  if (before.error) return { error: before.error };
  const was = before.record;
  fs.mkdirSync(dir, { recursive: true });
  const { last, invalid } = receive(ctx, was, formalFigureIds(ctx), askedMode);
  // 对象核验在写任务之前：比较依据缺件或对象不全时停下，盘上原来的任务与派审载体不动
  const staged = stageObject(ctx);
  if (staged.object.problems.length) return { error: `审查对象不全：${staged.object.problems.join('；')}` };
  let { object, key } = staged;
  let figIds = formalFigureIds(ctx);
  const lh = lastHeadOf(ctx, last, figIds);
  const hasPrior = Boolean(lh);
  const reusable = Boolean(key) && last?.material_key === key && Boolean(lh && !lh.head.problem && ['pass', 'warn'].includes(lh.head.conclusion));
  if (!reusable && restage({ allowDisclose: !hasPrior })) {
    ({ object, key } = stageObject(ctx));
    figIds = formalFigureIds(ctx);
  }
  if (object.problems.length) return { error: `审查对象不全：${object.problems.join('；')}` };
  const same = was?.material_key === key;
  const want = asked && String(asked).replace(/\\/g, '/').replace(/^\.\//, '').replace(/\/+$/, '');
  if (same && want && want !== was.report_dir) {
    return { error: `报告目录冲突：这一份材料（材料键 ${key.slice(0, 16)}…）的报告目录在首次准备时定为 ${was.report_dir}，`
      + `这次指定的是 ${want}。准备记录与已有报告未改动；去掉 --report-dir 或写 ${was.report_dir} 重跑` };
  }
  const reportDir = same ? was.report_dir : want || `doc/reports/story/${ctx.args.feature}/${key.slice(0, 16)}`;
  const waiting = same && !was.reused && !fs.existsSync(abs(ctx, was.report_file));
  const reportFile = reusable ? last.report_file
    : waiting ? was.report_file : `${reportDir}/${reply(Math.max(0, ...replyNumbers(ctx, reportDir)) + 1)}`;
  const prior = reusable ? null
    : waiting ? { report: was.prior_report ?? null, invalidReport: was.invalid_report ?? null, problem: was.prior_problem ?? null }
      : invalid?.material_key === key
        ? { report: hasPrior ? last.report_file : null, invalidReport: invalid.report_file, problem: invalid.problem }
        : { report: hasPrior ? last.report_file : null, invalidReport: null, problem: null };
  const shown = disclosure(ctx);
  if (typeof finalizeView === 'function') finalizeView();
  const hasAttempt = Boolean(hasPrior || prior?.invalidReport);
  if (askedMode === 'continue' && !hasAttempt && !reusable) return { error: '无前次报告或尝试记录，不能传 `--reader-mode continue`' };
  const readerMode = askedMode ?? (hasAttempt ? (same && ['continue', 'replace'].includes(was?.reader_mode) ? was.reader_mode : 'unspecified') : 'initial');
  const needRanges = !reusable && !shown;
  const { ch1, ch2to4 } = needRanges ? readingRanges(ctx) : { ch1: null, ch2to4: null };
  const knownFail = lh && (lh.head.conclusion === 'fail' || lh.rawFail) ? last.report_file : null;
  const record = { material_key: key, project_root: ctx.projectRoot.split(path.sep).join('/'), report_dir: reportDir,
    report_file: reportFile, reader_mode: readerMode, formal_figure_ids: figIds, ...(reusable ? { reused: true } : {}),
    ...(ch1 ? { chapter_one_range: ch1 } : {}), ...(ch2to4 ? { chapters_2_4_range: ch2to4 } : {}),
    ...(prior?.report ? { prior_report: prior.report } : {}),
    ...(prior?.invalidReport ? { invalid_report: prior.invalidReport } : {}),
    ...(prior?.problem ? { prior_problem: prior.problem } : {}),
    ...(shown ? { disclosure: shown.reason } : {}), ...(last ? { last_received: last } : {}) };
  const task = relOf(ctx, path.join(ctx.featureRoot, ...TASK));
  const dispatchText = dispatchFor(ctx, record, task);
  // 派审载体先落盘，准备记录最后替换：对不上时 check 报 input_invalid，重跑 prepare 即可
  replaceFile(dispatch, dispatchText);
  replaceFile(prepared, `${JSON.stringify(record, null, 2)}\n`);
  return { material_key: key, task, rows: object.rows, report_dir: reportDir, report_file: reportFile, reader_mode: readerMode, reused: reusable,
    disclosure: record.disclosure ?? null, known_fail: knownFail,
    rereview_pending: record.disclosure && hasPrior && !knownFail ? last.report_file : null,
    dispatch_file: relOf(ctx, dispatch), dispatch_text: dispatchText };
}

/**
 * 派审载体：由准备记录确定性生成，主执行者原样作为隔离读者的任务交出。首次先按两段物理行区间限行读 §1 与 §2–4，
 * 再读 §5–10 与任务及必要原件，最后一次性将含三行头与非空 `## 第一章首答` 的完整报告写入唯一报告文件；
 * 有原报告时写明是全篇复核（或补正上一份报告）并给原报告路径与分段行区间（供跨会话新读者沿同一分段首读重读）。
 */
function dispatchFor(ctx, record, task) {
  const story = relOf(ctx, ctx.storyPath);
  const head = ['# Story 独立人读审查 · 派审', '',
    `- 工程根：\`${record.project_root}\``,
    `- 材料键：\`${record.material_key}\``];
  if (record.reused) {
    return `${[...head, `- 审查任务：\`${task}\``, `- 已有通过的报告：\`${record.report_file}\``, '',
      '这份材料已有可复用的审查结论，这一次不派审，直接跑 `story-build review --action check`。'].join('\n')}\n`;
  }
  const last = record.last_received;
  if (record.disclosure) {
    const lh = lastHeadOf(ctx, last, record.formal_figure_ids ?? null);
    const body = lh && (lh.head.conclusion === 'fail' || lh.rawFail)
      ? [`最近一份可消费的独立报告判了 fail（\`${last.report_file}\`），之后还没有新的可消费报告：`
        + '`story-build review --action check` 的结果是 fail（已知必修未复核），不能登记交付；'
        + '有可用的独立读者时以 `--reader task` 重新 `story-build review --action prepare`，按那时生成的载体复核。']
      : lh
        ? [`本稿相对已接收前报（\`${last.report_file}\`）已有变更或前报需按当前协议重派，本次保留前报且未将 Story 标为未审：`
          + '`story-build review --action check` 的结果是 rereview_pending（阻断登记、交付与收口）；'
          + '有可用的独立读者时以 `--reader task` 重新 `story-build review --action prepare`，按那时生成的载体全篇复核。']
        : ['未审披露已写进 Story 交付章。直接跑 `story-build review --action check`（结果是 unreviewed），'
          + '再按已有授权登记与交付；交付说明照实写本版未审。'];
    return `${[...head, '', `本版不派审：${record.disclosure}。`, '', ...body].join('\n')}\n`;
  }
  const bad = record.invalid_report ?? record.prior_report;
  const fresh = !record.prior_problem && !record.prior_report && !record.invalid_report;
  const needRanges = true;
  const computed = needRanges && (!record.chapter_one_range || !record.chapters_2_4_range) ? readingRanges(ctx) : null;
  const ch1 = needRanges ? (record.chapter_one_range ?? computed?.ch1 ?? null) : null;
  const ch2to4 = needRanges ? (record.chapters_2_4_range ?? computed?.ch2to4 ?? null) : null;
  const rangeNote = [
    ch1 ? `第一章「${ch1.title}」第 ${ch1.start}–${ch1.end} 行` : '',
    ch2to4 ? `第二至四章第 ${ch2to4.start}–${ch2to4.end} 行` : '',
  ].filter(Boolean).join('；');
  const out = [...head,
    `- 被审的 Story：\`${story}\`${rangeNote ? `（${rangeNote}，1 起闭区间）` : ''}`,
    `- 本次报告文件：\`${record.report_file}\`（工程相对路径；你这一次唯一可写的文件）`,
    ...(!fresh ? [`- 审查任务：\`${task}\``] : []),
    ...(record.prior_report ? [`- 原报告：\`${record.prior_report}\`（只读）`] : bad ? [`- 原报告：\`${bad}\`（只读）`] : []),
    ...(record.prior_report && record.invalid_report ? [`- 无效尝试报告：\`${record.invalid_report}\`（只读）`] : []), '',
    '你是与作者隔离的独立读者：业务产物、依据、旧报告、prepared 与 dispatch 都只读，只允许写上面分配的本次报告文件。',
    '完成调用之前，用文件写入动作一次性把完整报告保存到本次报告文件（UTF-8，不加前后说明、不改换行），'
      + '然后在最终回复里给出同一份完整报告，不要只给摘要或进度。主执行者不代你转写正文，只在你这次调用结束后读取文件。', ''];
  const ch1Span = ch1 ? `${ch1.start}–${ch1.end}` : '1';
  const ch2to4Span = ch2to4 ? `${ch2to4.start}–${ch2to4.end}` : '…';
  const mode = record.reader_mode;
  const svgNotice = '同图 SVG 增强仅在已点名且需增强时走现有视觉流（采用 UX 与业务原图按需就地核对）';
  const stagedRead = `先限行只读 \`${story}\` 第 ${ch1Span} 行形成 \`## 第一章首答\`，再在 \`${story}\` 第 ${ch2to4Span} 行内依次分章读第 2、3、4 章，按当时所得分别记录第 2 章概念判别、第 3 章范围归属、第 4 章方案取舍及各自当时读不出的地方，`
    + `随后读第 5–10 章、审查任务 \`${task}\`（含正式图目录）与当前蓝图及必要固定原件/人答，另写澄清、纠正和全篇发现`;
  const continueHint = `沿前报 \`${record.prior_report}\` 逐项核销原发现、核当前全篇全文、按蓝图与原件检查实际落点并独立填 \`enhance_figures\`（${svgNotice}）；不按旧影响范围缩小审查范围。`;
  const replaceHint = `按当前全篇从头分段首读：${stagedRead}（须写明本次更换后的自己的非空 \`## 第一章首答\` 与第 2–4 章分章记录；原报告 \`${record.prior_report}\` 与原首答原件只读保留），并逐项核销原报告每项发现、按蓝图与原件检查实际落点、独立填 \`enhance_figures\`（${svgNotice}）；不得只交综合总结，不按旧影响范围缩小审查范围。`;
  const rereviewBody = mode === 'continue'
    ? `**续接原独立读者（continue）**：${continueHint}`
    : mode === 'replace'
      ? `**更换隔离读者（replace）**：${replaceHint}`
      : `同父会话优先**续接原独立读者**：${continueHint}跨父会话恢复、新会话 update 或宿主无法续接原线程而**更换隔离读者**时，${replaceHint}`;
  if (record.prior_problem) {
    const repairContinue = `**续接原读者**：已有有效判断可沿用，补齐缺失部分、三行头与非空 \`## 第一章首答\`，核定当前稿 \`enhance_figures\`（${svgNotice}），写明补正内容后单次全量写盘至 \`${record.report_file}\` 并在最终回复原样返回。`;
    const repairReplace = `**更换隔离读者**：不得沿用无效尝试件 \`${bad}\`，须重做首次分段首读——${stagedRead}，核定 \`enhance_figures\`（${svgNotice}）后单次全量写盘至 \`${record.report_file}\` 并在最终回复原样返回。`;
    out.push('## 补正上一份回复', '', ...(record.prior_report
      ? [`尝试报告 \`${bad}\` 不能接收：${record.prior_problem}。它与前次有效报告 \`${record.prior_report}\` 均留在原处、一字不改；不得仅补齐三行头或格式就声称关闭业务发现。` + rereviewBody]
      : [`上一份报告 \`${bad}\` 不能接收：${record.prior_problem}。它留在原处、一字不改。`, '',
        ...(mode === 'continue' ? [`- ${repairContinue}`] : mode === 'replace' ? [`- ${repairReplace}`] : [`- ${repairContinue}`, `- ${repairReplace}`])]));
  } else if (record.prior_report) {
    out.push('## 复核', '', rereviewBody);
  } else {
    out.push('## 分段首读与全篇首次审查', '',
      '沿一个有后果的业务决定连读触发、权限和权威、动作和中间状态、恢复、可观察验收与上线并回查固定权威，即使后文澄清也保留首读误读与后果；'
        + `${svgNotice}，最后单次全量写盘并原样返回。`, '',
      `- 第一步（限行只读 §1，不看后章）：只读 \`${story}\` 第 ${ch1Span} 行，在脑中形成 \`## 第一章首答\`（受影响者、原处境、本次变化、最早可见结果及读不出的地方，不先写半截文件）。`,
      `- 第二步（限行依次分章只读 §2–4，不先读后文）：在 \`${story}\` 第 ${ch2to4Span} 行内依次分章读第 2、3、4 章，按当时所得分别记录：第 2 章概念判别、第 3 章范围归属、第 4 章方案取舍及各自当时读不出的地方。`,
      `- 第三步（后读 §5–10、任务与原件）：读第 5–10 章、审查任务 \`${task}\`（含正式图目录）与当前蓝图及必要固定原件和人答。`,
      `- 第四步（单次全量写盘）：将三行头、非空 \`## 第一章首答\`、第 2–4 章分章记录及另写的澄清、纠正和全篇发现写入 \`${record.report_file}\` 并在最终回复原样返回。`);
  }
  out.push('', `开头三行与正文章节格式见任务「报告怎么写」（本轮 \`material_key: ${record.material_key}\`）。`);
  return `${out.join('\n')}\n`;
}

/** 派审载体与准备记录还对不对得上：对不上返回原因。 */
function dispatchProblem(ctx, was) {
  const task = relOf(ctx, path.join(ctx.featureRoot, ...TASK));
  if (readText(places(ctx).dispatch) !== dispatchFor(ctx, was, task)) {
    return '派审载体 AR/story-src/review/dispatch.md 不在，或与准备记录对不上';
  }
  return null;
}

/**
 * 本次准备时有没有可用的独立读者，由主执行者按实际工具说明核过后给出（`--reader task|unavailable`）：
 * 没有就如实披露未审，原因写实际缺什么。结论存进 `ctx.disclosure`，首次无前报时 Story 交付章按同一结论写披露。
 *
 * @param {{kind: 'task'|'unavailable', reason?: string}} reader
 */
export function setReader(ctx, reader) {
  ctx.disclosure = reader.kind === 'unavailable' ? { reason: `没有可用的独立读者：${reader.reason}` } : null;
  return ctx.disclosure;
}

/** 要写进交付件的未审披露：准备过程中用本次给出的读者情况，其余时候认准备记录里记下的那一条（已有前报时不写入正文）。 */
function disclosure(ctx) {
  if (ctx.disclosure !== undefined) return ctx.disclosure;
  const was = readJson(places(ctx).prepared, null);
  if (was?.last_received) return null;
  return was?.disclosure ? { reason: was.disclosure } : null;
}

/** 审查状态的机器区：只写在 Story 交付章，区名取章节合同；没有未审披露或已有前报不标未审时返回空。 */
export function reviewStatusBlock(ctx) {
  const name = (ctx.contract.chapters ?? []).find(c => c.review_status)?.review_status;
  const shown = disclosure(ctx);
  const rows = shown?.inStory === false ? [] : reviewStatusLines(shown);
  return name && rows.length ? zoneBlock(name, '未审披露（没有可用的独立读者时自动写）', rows) : [];
}

function reviewStatusLines(shown) {
  return shown ? [`本版未经独立审查。原因：${shown.reason}。这是审查事实，不是业务完成、设计准入或发布质量结论；`
    + '有可用的独立读者之后，重新准备审查走正常审查。'] : [];
}

/** 最近一次可消费报告的结论（含点名同图增强的就绪检查），交给登记与交付：结论原样取自读者报告，详情指向原件。 */
function conclusionOf(ctx, last, head) {
  const conclusion = typeof head === 'string' ? head : head.conclusion;
  const enhanceFigures = typeof head === 'string' ? [] : (head.enhanceFigures ?? []);
  if (['pass', 'warn'].includes(conclusion) && enhanceFigures.length) {
    const pending = enhanceFigures.map(id => ({ id, ...reviewCheck(ctx.featureRoot, id) })).filter(x => x.state !== 'ready');
    if (pending.length) {
      return { result: 'figure_pending', story_conclusion: conclusion, enhance_figures: enhanceFigures, pending_figures: pending,
        report_file: last.report_file, material_key: last.material_key,
        detail: `全文结论 ${conclusion}，但点名同图增强尚未就绪：${pending.map(p => `${p.id}（${p.state}：${p.reason}）`).join('；')}——按单图制作与独立图审完成后 \`view --mode svg\`（不重开全文审查）` };
    }
  }
  const detail = conclusion === 'pass' ? `审查通过（原报告 ${last.report_file}）`
    : conclusion === 'warn' ? `审查结论 warn：非阻断建议在原样报告 ${last.report_file} 里，交付说明如实写采纳与保留的理由`
      : `审查结论阻断：发现与修正责任在原样报告 ${last.report_file} 里`;
  return { result: conclusion, detail, report_file: last.report_file, material_key: last.material_key, enhance_figures: enhanceFigures };
}

/** 这一次审查的结果，只读。显式 check、登记、交付门与状态共用；`previousValid` 仅由 update close 内部只读预览使用。 */
export function reviewResult(ctx, { previousValid = false } = {}) {
  const read = preparedRecord(ctx);
  if (read.error) return { result: 'input_invalid', detail: read.error };
  const was = read.record;
  if (!was) return { result: 'report_missing', detail: '还没准备这一次的审查——先跑 `story-build review --action prepare`' };
  const base = reviewObject(ctx.projectRoot, ctx.args.feature, { withTask: false, source: designSource(ctx), previousValid });
  const object = withTaskRow(ctx.projectRoot, ctx.args.feature, base);
  if (object.problems.length) return { result: 'input_invalid', detail: `审查对象不全：${object.problems.join('；')}` };
  if (materialKey(ctx.projectRoot, object.rows) !== was.material_key) {
    return { result: 'subject_stale', detail: '准备审查之后审查对象变了：重跑 prepare，按新任务与材料键再派审' };
  }
  // 任务依据的来源、视觉裁定与回看清单仍是现在这份：按同一份生成重算，变了就是旧任务
  if (readText(path.join(ctx.featureRoot, ...TASK)) !== `${readerReviewTask(ctx.projectRoot, ctx.args.feature, base)}\n`) {
    return { result: 'subject_stale', detail: '审查任务依据的输入变了（来源、视觉裁定或回看清单）：重跑 prepare，按新任务与材料键再派审' };
  }
  const broken = dispatchProblem(ctx, was);
  if (broken) return { result: 'input_invalid', detail: `${broken}——重跑 \`story-build review --action prepare\`，按新生成的派审载体派审` };
  const last = was.last_received ?? null;
  const altered = lastProblem(ctx, last);
  if (altered) return { result: 'report_invalid', report_file: last.report_file, detail: altered };
  const at = { report_file: was.report_file };
  const roundMeta = { comparison_round: base.comparison?.rid ?? null };
  const figIds = was.formal_figure_ids ?? formalFigureIds(ctx), lh = lastHeadOf(ctx, last, figIds);
  const bytes = bytesOf(ctx, was.report_file);
  if (was.reused || (bytes !== null && last?.report_file === was.report_file)) {
    if (!lh || lh.head.problem) {
      return { result: 'report_invalid', report_file: last.report_file,
        detail: `${lh?.head.problem ?? '已接收报告格式无效'}——重跑 prepare 按当前三行头协议重派复核` };
    }
    return { ...conclusionOf(ctx, last, lh.head), ...roundMeta };
  }
  if (bytes !== null) {
    const text = bytes.toString('utf-8');
    const requireFirstAnswer = !last || was.reader_mode === 'replace';
    const head = headOf(text, { requireFirstAnswer, figureIds: figIds });
    if (head.problem) {
      return { result: 'report_invalid', ...at, detail: `${head.problem}。这份报告留在原处；重跑 prepare，按它这次给出的报告位置`
        + '与新载体交原读者补一份完整报告' };
    }
    if (head.key !== was.material_key) return { result: 'subject_stale', ...at, detail: '报告写的材料键不是这一次准备的：按这一次的派审载体重新派审' };
    return { result: 'report_unreceived', ...at,
      detail: `${was.report_file} 里的报告还没接收：只有读者那次调用已结束、且你拿到的最终回复是与这个文件一致的完整正文，`
        + '才重跑 `story-build review --action prepare` 接收（它给出这次的材料键与报告位置），再 check；'
        + '调用没结束或回复不完整时先等这次调用结束，等不到就接回原读者，让它核齐同一份正文与该文件对应的完整 final；'
        + '拿不到同一份完整正文就如实披露交接未闭合，停在未接收，不接收、也不登记' };
  }
  if (lh && (lh.head.conclusion === 'fail' || lh.rawFail)) {
    return { result: 'fail', ...at, detail: `已知必修未复核：最近一份可消费的独立报告（${last.report_file}）判了 fail，`
      + '之后还没有新的可消费报告——按派审载体交独立读者复核' };
  }
  if (was.prior_problem) {
    return { result: 'report_invalid', report_file: was.invalid_report ?? was.prior_report,
      detail: `${was.prior_problem}（新的派审载体已带原报告与原因，报告位置 ${was.report_file}：按它派审）` };
  }
  if (was.disclosure) {
    if (lh) {
      return { result: 'rereview_pending', ...at, prior_report: last.report_file, material_key: was.material_key,
        detail: `本版待独立复核（保留前报 ${last.report_file}，不得签收或未审放行）：${was.disclosure}——有可用独立读者时以 \`--reader task\` 重跑 prepare 复核` };
    }
    return { result: 'unreviewed', ...at, material_key: was.material_key, detail: `本版未经独立审查：${was.disclosure}` };
  }
  return { result: 'report_missing', ...at, detail: `独立读者的报告不在 ${was.report_file}——按派审载体交读者把完整报告写到那里（读者完成调用前写入，父不代写）` };
}

/**
 * Story 交付章里的审查状态：没有可用独立读者时写未审披露，否则撤掉；在哪一章、区名取章节合同。
 * 准备审查时在算材料键之前调用，披露是被审、被登记的内容；同样的输入重跑不改字节。
 */
export function discloseInStory(ctx) {
  const chapter = (ctx.contract.chapters ?? []).find(c => c.review_status);
  const text = readText(ctx.storyPath);
  const span = chapter && text !== null ? chapterSpan(text, chapter.title) : null;
  if (!span) return;
  const eol = text.includes('\r\n') ? '\r\n' : '\n';
  let lines = text.slice(span.start, span.end).split(/\r?\n/);
  const at = zoneSpan(lines, chapter.review_status);
  if (at) lines = [...lines.slice(0, at.start > 0 && !lines[at.start - 1].trim() ? at.start - 1 : at.start), ...lines.slice(at.end)];
  const block = reviewStatusBlock(ctx);
  if (block.length) {
    let k = lines.length;
    while (k > 0 && !lines[k - 1].trim()) k -= 1;
    lines = [...lines.slice(0, k), '', ...block, ...lines.slice(k)];
  }
  const out = text.slice(0, span.start) + lines.join(eol) + text.slice(span.end);
  if (out !== text) fs.writeFileSync(ctx.storyPath, out, 'utf-8');
}
