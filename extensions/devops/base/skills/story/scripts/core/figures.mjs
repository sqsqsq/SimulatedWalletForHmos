/**
 * 正式图与同图增强 SVG 视图 + 材料图片身份与落点核对。
 */
import * as fs from 'node:fs';
import * as path from 'node:path';
import { spawnSync } from 'node:child_process';
import { createHash } from 'node:crypto';
import { fileURLToPath } from 'node:url';
import {
  fenceRanges, FIGURE_MARK, markPairs, normalizeHeading, parseDocument, separateMarks,
} from './story-doc.mjs';
import { imageLinks, markdownLinks } from './story-check.mjs';
import { joinPosix, readManifest, registeredPaths, relFromFeature } from './materials.mjs';
import { shellArg } from './next-driver.mjs';
import { baseRoot, readJsonOrNull } from '../../../../hooks/shared/paths.mjs';

function runPython(script, args = []) {
  for (const py of (process.platform === 'win32' ? ['python', 'python3'] : ['python3', 'python'])) {
    const r = spawnSync(py, ['-B', script, ...args], { encoding: 'utf8', maxBuffer: 16 * 1024 * 1024 });
    if (r.error?.code === 'ENOENT') continue;
    return r.error ? { error: r.error.message, stdout: '', output: '' } : { status: r.status, stdout: r.stdout ?? '', output: (r.stderr || r.stdout || '').trim(), ...(r.status ? { error: (r.stderr || r.stdout || `exit ${r.status}`).trim() } : {}) };
  }
  return { error: '找不到 python/python3 可执行文件', stdout: '', output: '' };
}

const CHECKS = ['semantic_fidelity', 'reading_quality'];
const METHOD = 'story-figure-svg/1';
const VERDICTS = ['PASS', 'WARN', 'FAIL', 'UNKNOWN', 'SKIP'];
const DOCX_SVG = path.join(path.dirname(fileURLToPath(import.meta.url)), 'docx-svg.py');
const readingDir = (featureRoot, id) => path.join(featureRoot, 'AR', 'story-src', 'figures', `${id}.reading`);
const shaHex = bytes => createHash('sha256').update(bytes).digest('hex');
const readOr = (file) => { try { return fs.readFileSync(file, 'utf-8'); } catch { return null; } };
const lf = text => (text === null ? null : text.replace(/\r\n/g, '\n'));
const srcPath = (featureRoot, id) => path.join(featureRoot, 'AR', 'story-src', 'figures', `${id}.mmd`);
const assetEntry = (featureRoot, rel) => {
  try { return { path: rel, sha256: shaHex(fs.readFileSync(path.join(featureRoot, ...rel.split('/')))) }; } catch { return null; }
};
const enhanced = (featureRoot, id) => fs.existsSync(path.join(featureRoot, 'AR', 'figures', `${id}.svg`))
  || fs.existsSync(readingDir(featureRoot, id));
const mermaidBody = src => ['```mermaid', ...src.replace(/\r?\n$/, '').split(/\r?\n/), '```'];
const checkedSvg = new Map();

function svgFacts(featureRoot, id) {
  const file = path.join(featureRoot, 'AR', 'figures', `${id}.svg`);
  let bytes;
  try { bytes = fs.readFileSync(file); } catch { return { missing: true }; }
  const key = `${file}\0${shaHex(bytes)}`;
  if (!checkedSvg.has(key)) {
    const r = runPython(DOCX_SVG, ['--check-svg', file, '--id', id, '--json']);
    let facts = null;
    try { facts = JSON.parse(r.stdout ?? ''); } catch { facts = null; }
    checkedSvg.set(key, r.error || !Array.isArray(facts?.problems) ? { error: r.error ?? r.output } : facts);
  }
  return checkedSvg.get(key);
}

export function figureAssetInfo(featureRoot, id) {
  const problems = [];
  const text = lf(readOr(srcPath(featureRoot, id)));
  const src = `AR/story-src/figures/${id}.mmd`;
  if (text === null) problems.push(`图源 ${src} 不在：从备份或真实依据恢复，不从正文或 SVG 反写`);
  const svg = assetEntry(featureRoot, `AR/figures/${id}.svg`);
  if (!svg) problems.push(`增强阅读图 AR/figures/${id}.svg 不在`);
  let resources = [];
  if (svg) {
    const facts = svgFacts(featureRoot, id);
    if (facts.error) problems.push(`本地资源枚举不了（${facts.error}）：依赖确定不了就不发请求`);
    else {
      problems.push(...facts.problems);
      resources = facts.deps.map(d => assetEntry(featureRoot, `AR/${d}`)).filter(Boolean);
    }
  }
  const source = text === null ? null : { path: src, sha256: shaHex(text) };
  const sortedDeps = [...resources].sort((a, b) => (a.path < b.path ? -1 : a.path > b.path ? 1 : 0));
  const treeSha = svg && !problems.length
    ? shaHex(JSON.stringify({ id, svg_sha256: svg.sha256, deps: sortedDeps }))
    : null;
  return {
    ok: problems.length === 0,
    present: Boolean(svg),
    problems,
    inputs: { source, svg, resources },
    contents: { source: text ?? '' },
    svg_path: svg?.path ?? null,
    svg_sha256: svg?.sha256 ?? null,
    deps: sortedDeps,
    tree_sha256: treeSha,
  };
}

const requestBody = (id, inputs, creator = '') => ({
  version: 1, id, method: METHOD, ...(creator ? { creator } : {}), inputs, checks: CHECKS,
});
const requestId = body => shaHex(JSON.stringify(body)).slice(0, 16);
const REQUEST_AGAIN = (id, bind = false) => `\`view --mode review-request --id ${id}${bind ? ' --creator <制作者或制作会话引用>' : ''}\``;

function readingRequest(featureRoot, id, { creator = '' } = {}) {
  const dir = readingDir(featureRoot, id);
  const { inputs, contents, problems } = figureAssetInfo(featureRoot, id);
  if (problems.length) return { problems };
  const file = path.join(dir, 'request.json');
  const prev = readJsonOrNull(file);
  const prevValid = prev?.version === 1 && prev?.method === METHOD && (() => {
    const { request_id: cid, ...b } = prev;
    return cid === requestId(b) && JSON.stringify(prev.inputs) === JSON.stringify(inputs);
  })();
  const effectiveCreator = String(creator ?? '').trim() || (prevValid ? String(prev.creator ?? '').trim() : '');
  if (!effectiveCreator) {
    return { problems: ['缺少 SVG 制作者引用（--creator）：请传 `--creator <制作者或制作会话引用>` 以生成绑定请求并供独立图审隔离核对'] };
  }
  const body = requestBody(id, inputs, effectiveCreator);
  const request = { ...body, request_id: requestId(body) };
  const text = `${JSON.stringify(request, null, 2)}\n`;
  const written = !fs.existsSync(file) || fs.readFileSync(file, 'utf-8') !== text;
  if (written) {
    fs.mkdirSync(dir, { recursive: true });
    fs.writeFileSync(file, text, 'utf-8');
  }
  return { problems: [], request, written, contents };
}

function reportProblems(report, requestIdNow, creator = '') {
  const out = { invalid: [], failed: [], open: [] };
  if (report?.request_id !== requestIdNow) out.invalid.push(`它审的是请求 ${report?.request_id ?? '（没写）'}，不是当前的 ${requestIdNow}`);
  const exec = String(report?.executor ?? '').trim();
  if (!exec) out.invalid.push('executor 没写宿主返回的独立执行或会话引用');
  else if (creator && exec.toLowerCase() === creator.toLowerCase()) {
    out.invalid.push(`图审 executor（${exec}）与制作者（${creator}）相同——制作与签收必须隔离，交另一独立执行体或会话重审`);
  }
  for (const key of ['checks', 'blocking_findings', 'advisories', 'unreviewed']) {
    if (!Array.isArray(report?.[key])) out.invalid.push(`${key} 不是列表`);
  }
  if (out.invalid.length) return out;
  const ids = report.checks.map(c => String(c?.id ?? ''));
  const twice = [...new Set(ids.filter((x, i) => ids.indexOf(x) !== i))];
  if (twice.length) out.invalid.push(`必核项 ${twice.join('、')} 写了不止一次`);
  const extra = ids.filter(x => !CHECKS.includes(x));
  if (extra.length) out.invalid.push(`有请求之外的必核项：${extra.join('、')}`);
  const rv = report?.rendered_view;
  const viewed = Boolean(rv?.viewed === true && String(rv.target ?? '').trim() && String(rv.observation ?? '').trim());
  for (const id of CHECKS) {
    const c = report.checks.find(x => String(x?.id ?? '') === id);
    const v = String(c?.verdict ?? '').toUpperCase();
    if (!c) out.open.push(`${id} 没有结论`);
    else if (!VERDICTS.includes(v)) out.invalid.push(`${id} 的结论「${c.verdict}」不在 ${VERDICTS.join(' / ')} 里`);
    else if (!String(c.evidence ?? '').trim()) out.invalid.push(`${id} 没写证据`);
    else if (v === 'FAIL') out.failed.push(id);
    else if (v !== 'PASS' && v !== 'WARN') out.open.push(`${id} 判 ${v}`);
    else if (id === 'reading_quality' && !viewed) out.open.push('reading_quality 缺实际渲染图面查看证据（rendered_view）');
  }
  if (report.blocking_findings.length) out.failed.push(`阻断项 ${report.blocking_findings.length} 条`);
  if (report.unreviewed.length) out.open.push(`未核 ${report.unreviewed.length} 项`);
  return out;
}

function projectRootOf(featureRoot) {
  let d = path.resolve(featureRoot);
  while (!fs.existsSync(path.join(d, 'framework.config.json'))) {
    const u = path.dirname(d);
    if (u === d) return path.resolve(featureRoot, '..', '..', '..');
    d = u;
  }
  return d;
}

function stateFigureReviewState(featureRoot, id, info) {
  const st = readJsonOrNull(path.join(featureRoot, 'AR', 'story-src', 'state.json'));
  if (!st || !Array.isArray(st.reviews)) return null;
  const latest = [...st.reviews].reverse().find(r => (r?.kind === 'figure_review' || r?.kind === 'figure') && r.figure_id === id && !r.superseded);
  if (!latest) return null;
  if (!info.ok || !info.tree_sha256 || (latest.asset_sha256 ?? latest.figure_sha256) !== info.tree_sha256
      || (latest.source_sha256 && latest.source_sha256 !== info.inputs?.source?.sha256)) {
    return { state: 'stale', reason: `图 ${id} 的图源、SVG 或本地引用已变化，请按 current contentKey 重跑 \`story-cli review --prepare --figure ${id}\`` };
  }
  if (!latest.received) {
    return { state: 'no-report', reason: `图 ${id} 已派单 ${latest.task}，待独立读者完成后 \`story-cli review --receive\`` };
  }
  const repPath = path.join(projectRootOf(featureRoot), ...String(latest.report || '').split('/'));
  if (!fs.existsSync(repPath) || shaHex(fs.readFileSync(repPath)) !== latest.received.report_sha256) {
    return { state: 'invalid', reason: `图 ${id} 的独立报告 ${latest.report} 缺失或被修改` };
  }
  if (!['pass', 'warn'].includes(latest.received.conclusion)) {
    return { state: 'failed', reason: `图 ${id} 独立审查判 ${latest.received.conclusion}（见 ${latest.report}）` };
  }
  if (!['rendered_view', 'source_only'].includes(latest.received.visual_verification)) {
    return { state: 'incomplete', reason: `图 ${id} 报告缺少 visual_verification（rendered_view|source_only）` };
  }
  return { state: 'ready', reason: '', visual_verification: latest.received.visual_verification };
}

function readingState(featureRoot, id) {
  const info = figureAssetInfo(featureRoot, id);
  const s1 = stateFigureReviewState(featureRoot, id, info);
  if (s1) return s1;
  const dir = readingDir(featureRoot, id);
  const request = readJsonOrNull(path.join(dir, 'request.json'));
  if (!request) return { state: 'no-request', reason: `还没有验收请求：跑 ${REQUEST_AGAIN(id, true)}，交独立审查` };
  if (request?.version !== 1 || request?.method !== METHOD) {
    return { state: 'invalid', reason: `request.json 是 ${request?.method ?? '认不出的'} 合同，本版是同图增强 ${METHOD}`
      + `：旧补充图的请求与报告不能当这张图的验收，按当前图源与 SVG 跑 ${REQUEST_AGAIN(id, true)} 重新生成请求交独立审查（旧证据留在原处）` };
  }
  const { request_id: claimed, ...body } = request;
  if (claimed !== requestId(body)) {
    return { state: 'invalid', reason: `request.json 的内容与它自己的 request_id 对不上（请求被改过）：跑 ${REQUEST_AGAIN(id, true)} 按当前输入重新生成，交独立审查` };
  }
  const creator = String(request.creator ?? '').trim();
  if (!creator) return { state: 'invalid', reason: `request.json 缺少 SVG 制作者引用（creator）：按当前图源与 SVG 重跑 ${REQUEST_AGAIN(id, true)}` };
  if (!info.ok || claimed !== requestId(requestBody(id, info.inputs, creator))) {
    return { state: 'stale', reason: `请求绑定的图源、SVG 或资源已经变了${info.problems.length ? `（${info.problems.join('；')}）` : ''}：跑 ${REQUEST_AGAIN(id, true)} 生成新请求，交独立审查` };
  }
  const report = readJsonOrNull(path.join(dir, 'report.json'));
  if (!report) {
    return { state: 'no-report', reason: `请求 ${request.request_id} 还没有独立审查报告 report.json：输入没变，跑 ${REQUEST_AGAIN(id)} 取任务（请求不变），交独立审查后把回复原样存下` };
  }
  const bad = reportProblems(report, request.request_id, creator);
  if (bad.invalid.length) return { state: 'invalid', reason: `report.json 不成立：${bad.invalid.join('；')}——请求还有效，向独立审查者取回这一请求的合规原始回复原样存下，不重建输入，作者不改结论` };
  if (bad.failed.length) return { state: 'failed', reason: `独立审查判了不通过：${bad.failed.join('；')}——按意见改 SVG 再生成请求交独立审查；要改的是图的意思时改 .mmd 与它的业务依据，再按新源重做 SVG` };
  if (bad.open.length) return { state: 'incomplete', reason: `独立审查没有核完：${bad.open.join('；')}——仅源码未看图时保持 Mermaid` };
  return { state: 'ready', reason: '' };
}

const fencedMermaid = (text) => {
  const tick = '`'.repeat(Math.max(3, ...[...text.matchAll(/`+/g)].map(m => m[0].length + 1)));
  return [`${tick}mermaid`, text.trim(), tick];
};

function reviewTask(projectRoot, featureRoot, { request, contents }) {
  const fromRoot = p => path.relative(projectRoot, path.join(featureRoot, ...p.split('/'))).split(path.sep).join('/');
  const { inputs, id } = request;
  return [
    `增强阅读图验收请求 ${request.request_id}（正式图 ${id}）。作者：交给宿主可承载自足只读任务的独立隔离执行体同步调用一次，`
      + '把下面【交给审查者】一段原样作为完整任务交出，不附你的结论，取最终回复后按【作者收尾】做。'
      + '不指定阶段专用角色，也不把只收阶段请求的入口当作图审；不伪造请求、不轮询催收、不另拟报告格式。'
      + '宿主没有能隔离读源并原样返回完整回复的独立执行体时，如实报「独立审查入口缺失」，请求与已做的图保留。',
    '【交给审查者】',
    `工程根：${projectRoot}；下面的路径都相对工程根。请求文件：${fromRoot(`AR/story-src/figures/${id}.reading/request.json`)}`,
    `这是正式图 ${id} 的增强阅读 SVG：同一张图、同样的事实，只把布局、分组、角色或层次、标注与连线做得更清楚，不追加业务关系。它在 Story 里与 Mermaid 同一位置切换显示，位置由脚本核，不用你判。`,
    `图源（这张图唯一的语义真源）：${fromRoot(inputs.source.path)}`, ...fencedMermaid(contents.source),
    `审查者自己打开读源码并尝试渲染或查看图面：${[inputs.svg, ...inputs.resources].map(x => fromRoot(x.path)).join('、')}。核图里实际的文字、图元与连线，不拿 title、metadata 或作者说法代替；必要的事实只在嵌入位图或转曲路径里、或当前只有源码而无法实际渲染看图时，如实写进 unreviewed，不猜图面效果。`,
    '逐项给结论（PASS / WARN / FAIL / UNKNOWN / SKIP）与证据（源码语义与实际图面分签）：',
    '- semantic_fidelity（源码语义保真）：读 SVG 源码与图源逐项对——参与方与节点、文字、连线的起止与方向、先后、条件与分支去向、等待与失败责任、状态迁移的触发与终态。少了、多了、方向错、漏异常、把动作画成状态变化都判 FAIL；与源同义是本来要求，不以「与 Mermaid 重复」拒绝；',
    '- reading_quality（实际图面阅读结论）：对照同 ID 正式 Mermaid 与增强 SVG 的实际图面，指出哪项关系、分组、标注、方向或读序更易辨认（在 rendered_view.observation 如实记录所见，重叠、标签脱离连线或读序混乱按影响判 WARN 或 FAIL 并写明位置；任一图面未见时如实说明）。只有源码而未实际渲染/看图时，禁止以源码推论签 PASS/WARN，须在 reading_quality 给 UNKNOWN 或 SKIP、在 unreviewed 标明未渲染图面，且 rendered_view.viewed 填 false。',
    `把报告作为你的最终回复返回，只返回这一个 JSON，只读核对、不写业务仓文件（允许使用宿主已有合法只读看图或渲染显示方式查看当前 SVG）：{"request_id": "${request.request_id}", "executor": "", "rendered_view": {"viewed": false, "target": "", "observation": ""}, "checks": [{"id","verdict","evidence"}], "blocking_findings": [], "advisories": [], "unreviewed": []}`,
    '【作者收尾】',
    `1. 把审查者返回的 JSON 原样存为 ${fromRoot(`AR/story-src/figures/${id}.reading/report.json`)}，只把 executor 填成宿主返回的这次审查执行或会话引用（须与制作者隔离，同制作者/同会话回件将被拒收），其余一字不改；`,
    `2. 跑 \`node ${shellArg(path.join(baseRoot(projectRoot), 'skills', 'story', 'scripts', 'core', 'story-cli.mjs'))} view --mode review-check --id ${id} --feature ${shellArg(path.basename(featureRoot))} --project-root ${shellArg(projectRoot)}\` 核对。`,
  ];
}

export const VIEW_MODES = ['prepare', 'mermaid', 'svg', 'toggle', 'status', 'review-request', 'review-check'];
const ID_RE = /^[A-Za-z0-9][\w-]*$/;
const OLD_SLOT = /^<!-- story-reading:[A-Za-z0-9][\w-]*:(begin|end) -->$/;
const RECOVER = 'AR/story.md 里的正式 Mermaid 围栏是图义的唯一编辑位置，AR/story-src/figures/<ID>.mmd 是只读派生镜像；'
  + '当前为 SVG 视图时先跑 `story-cli view --mode mermaid` 切回正式 Mermaid 形态，直接修改 AR/story.md 后跑 `story-cli project` 同步图源；'
  + '管理块结构坏了而边界还认得出、备份 .mmd 还在时，跑 `story-cli view --mode prepare --id <ID>` 从备份重建这一块';

const rowsOf = x => Array.from({ length: x.to - x.from + 1 }, (_, k) => x.from + k);
const refLine = id => `![${id}](figures/${id}.svg)`;

function formOf(block) {
  const b = block.body;
  const fences = fenceRanges(b);
  if (b[0] === '```mermaid' && b[b.length - 1] === '```' && fences.length === 1
      && fences[0].closed && fences[0].from === 0 && fences[0].to === b.length - 1) return 'mermaid';
  if (b.length === 1 && b[0].trim() === refLine(block.id)) return 'svg';
  return null;
}

function inspect(featureRoot, rawOverride = undefined) {
  const raw = rawOverride !== undefined ? rawOverride : readOr(path.join(featureRoot, 'AR', 'story.md'));
  if (raw === null) return { raw };
  const lines = raw.split(/\r?\n/);
  const { spans: blocks, problems } = markPairs(lines, FIGURE_MARK, '图块');
  const fenced = new Set(fenceRanges(lines).flatMap(rowsOf));
  const old = lines.findIndex((l, i) => !fenced.has(i) && OLD_SLOT.test(l.trim()));
  if (old >= 0) {
    problems.push(`第 ${old + 1} 行是旧版的补充阅读槽：本版的增强阅读是正式图的同图 SVG，不再有阅读槽——`
      + '用旧版 `view --mode mermaid` 收起后在旧版收口，或从 init 重起');
  }
  for (const b of blocks) {
    b.form = formOf(b);
    b.src = lf(readOr(srcPath(featureRoot, b.id)));
    const at = `图块 ${b.id}（第 ${b.from + 1}–${b.to + 1} 行）`;
    b.problem = b.src === null ? `${at} 的源 AR/story-src/figures/${b.id}.mmd 不在：从备份或真实依据恢复源`
      : b.form ? null : `${at} 里不是一个 Mermaid 围栏，也不是 ${refLine(b.id)} 这一行`;
  }
  return { raw, lines, blocks, problems };
}

export function formalFigures(storyText) {
  if (!storyText) return [];
  return markPairs(String(storyText).split(/\r?\n/), FIGURE_MARK, '图块').spans.flatMap((b) => {
    const source = formOf(b) === 'mermaid' ? b.body.slice(1, -1).join('\n').trim() : '';
    return source ? [{ id: b.id, line: b.from + 1, source }] : [];
  });
}

export function canonicalStoryBytes(featureRoot) {
  const storyPath = path.join(featureRoot, 'AR', 'story.md');
  let buf;
  try { buf = fs.readFileSync(storyPath); } catch { return { bytes: null, text: null, problems: [] }; }
  const raw = buf.toString('utf-8'), norm = raw.replace(/^\uFEFF/, '').replace(/\r\n/g, '\n');
  if (!/<!-- story-(figure|reading):/.test(norm)) return { bytes: Buffer.from(norm, 'utf-8'), text: norm, problems: [] };
  const v = inspect(featureRoot, raw);
  const broken = [...v.problems, ...v.blocks.filter(b => b.problem).map(b => b.problem)];
  if (broken.length) return { bytes: null, text: null, problems: broken.map(p => `AR/story.md：${p}——${RECOVER}`) };
  const svgBlocks = v.blocks.filter(b => b.form === 'svg');
  if (!svgBlocks.length) return { bytes: Buffer.from(norm, 'utf-8'), text: norm, problems: [] };
  let next = [...v.lines];
  for (const b of svgBlocks.sort((a, c) => c.from - a.from)) {
    next.splice(b.from + 1, b.to - b.from - 1, ...mermaidBody(b.src));
  }
  const after = separateMarks(next).join('\n');
  return { bytes: Buffer.from(after, 'utf-8'), text: after, problems: [] };
}

function svgGap(featureRoot, id) {
  const facts = svgFacts(featureRoot, id);
  if (facts.missing) return { state: 'no-svg', reason: `还没有增强阅读图 AR/figures/${id}.svg：按 reference/svg.md 依 ${id}.mmd 制作` };
  return facts.error || facts.problems.length ? {
    state: 'svg-invalid',
    reason: facts.error ? `结构检查跑不起来（${facts.error}）` : `结构检查没过：${facts.problems.join('；')}`,
  } : null;
}

function evidenceGap(featureRoot, id) {
  const r = svgGap(featureRoot, id) ?? readingState(featureRoot, id);
  return r.state === 'ready' ? null : r;
}

export function switchView(featureRoot, mode, { id = '' } = {}) {
  const storyPath = path.join(featureRoot, 'AR', 'story.md');
  const out = { changed: false, problems: [], notes: [], kept: [], counts: { mermaid: 0, svg: 0 } };
  const v = inspect(featureRoot);
  if (v.raw === null) {
    if (mode !== 'mermaid') out.problems.push('AR/story.md 不在：视图作用在成文的 story 上');
    return out;
  }
  const eol = v.raw.includes('\r\n') ? '\r\n' : '\n';
  if (id && !ID_RE.test(id)) out.problems.push(`--id ${id} 不是合法的 ID（字母或数字开头，只含字母、数字、-、_）`);
  else if (id && !v.blocks.some(b => b.id === id)) out.problems.push(`没有 ID 为 ${id} 的图块`);
  const broken = [...v.problems, ...v.blocks.filter(b => b.problem && !(mode === 'prepare' && id === b.id && b.src !== null)).map(b => b.problem)];
  out.problems.push(...broken.map(p => `AR/story.md：${p}——${RECOVER}`));
  if (out.problems.length) return out;
  if (mode === 'toggle') {
    if (!v.blocks.length) return { ...out, notes: ['story 里没有正式图：不需要 SVG'] };
    return switchView(featureRoot, v.blocks.some(b => b.form === 'svg' && (!id || b.id === id)) ? 'mermaid' : 'svg', { id });
  }

  let next = [...v.lines];
  const replace = [], writes = [];
  const body = (b, rows) => replace.push({ from: b.from + 1, to: b.to - 1, rows });
  const mine = v.blocks.filter(b => !id || b.id === id);
  const syncBlock = (b, msg) => {
    if (b.form !== 'mermaid' || mermaidBody(b.src).join('\n') === b.body.join('\n')) return false;
    const srcText = `${b.body.slice(1, -1).join('\n')}\n`;
    writes.push([srcPath(featureRoot, b.id), srcText]);
    b.src = srcText;
    out.notes.push(msg);
    return true;
  };
  if (mode === 'prepare' && id) {
    const b = mine[0];
    if (b.problem) {
      body(b, mermaidBody(b.src));
      out.notes.push(`${id}：已从备份镜像 ${id}.mmd 重建这一块`);
    } else if (b.form === 'mermaid') {
      if (!syncBlock(b, `${id}：图块完整，已保留正文 Mermaid 并同步派生镜像 ${id}.mmd（已有同图 SVG 需重新审查）`)) {
        out.notes.push(`${id}：图块完整且与派生镜像一致，未覆盖正文`);
      }
    } else {
      out.notes.push(`${id}：图块当前为完整 SVG 阅读视图，未覆盖正文——如需切回 Mermaid 请跑 view --mode mermaid --id ${id}`);
    }
  } else if (mode === 'prepare') {
    for (const b of v.blocks) syncBlock(b, `${b.id}：正文 Mermaid 已更新，已同步派生镜像 ${b.id}.mmd（已有同图 SVG 需重新审查）`);
    const managed = new Set(v.blocks.flatMap(rowsOf));
    const used = new Set(v.blocks.map(x => x.id));
    for (const f of fenceRanges(v.lines)) {
      if (f.lang !== 'mermaid' || !f.closed || managed.has(f.from)) continue;
      const inner = v.lines.slice(f.from + 1, f.to).join('\n');
      let fid = `fig-${createHash('sha256').update(inner).digest('hex').slice(0, 8)}`;
      for (let k = 2; used.has(fid); k += 1) fid = `${fid.replace(/-\d+$/, '')}-${k}`;
      used.add(fid);
      const have = lf(readOr(srcPath(featureRoot, fid)));
      if (have !== null && have !== `${inner}\n`) {
        out.problems.push(`AR/story.md：第 ${f.from + 1} 行的图要建的源 ${fid}.mmd 已在且内容不同——不覆盖已有的源，先查明它属于哪张图`);
        continue;
      }
      replace.push({ from: f.from, to: f.to, rows: [`<!-- story-figure:${fid}:begin -->`, ...mermaidBody(`${inner}\n`), `<!-- story-figure:${fid}:end -->`] });
      writes.push([srcPath(featureRoot, fid), `${inner}\n`]);
    }
    if (out.problems.length) return out;
  } else if (mode === 'mermaid') {
    for (const b of mine) {
      if (b.form === 'svg') body(b, mermaidBody(b.src));
      else syncBlock(b, `${b.id}：正文 Mermaid 与派生镜像 ${b.id}.mmd 不同，已按正文同步镜像（保留正文改动，已有同图 SVG 需重新审查）`);
    }
  } else if (mode === 'svg') {
    for (const b of mine) {
      if (syncBlock(b, `${b.id}：正文 Mermaid 已更新，已同步派生镜像 ${b.id}.mmd（旧 SVG 已随源失效，未切换）`)) {
        const [file, text] = writes.pop();
        fs.mkdirSync(path.dirname(file), { recursive: true });
        if (readOr(file) !== text) fs.writeFileSync(file, text, 'utf-8');
      }
    }
    for (const b of mine) {
      if (b.form !== 'svg' && !enhanced(featureRoot, b.id)) continue;
      const gap = evidenceGap(featureRoot, b.id);
      if (!gap) { if (b.form !== 'svg') body(b, [refLine(b.id)]); continue; }
      out.kept.push({ id: b.id, reason: gap.reason });
      out.notes.push(`${b.id}：${gap.reason}${b.form === 'svg' ? '，已收回 Mermaid' : '，保持 Mermaid'}`);
      if (b.form === 'svg') body(b, mermaidBody(b.src));
    }
  }
  for (const r of replace.sort((a, b) => b.from - a.from)) next.splice(r.from, r.to - r.from + 1, ...r.rows);
  if (mode === 'prepare' || replace.length) next = separateMarks(next);
  for (const [file, text] of writes) {
    fs.mkdirSync(path.dirname(file), { recursive: true });
    if (readOr(file) !== text) fs.writeFileSync(file, text, 'utf-8');
  }
  const after = next.join(eol);
  if (after !== v.raw) { fs.writeFileSync(storyPath, after, 'utf-8'); out.changed = true; }
  for (const b of markPairs(next, FIGURE_MARK, '图块').spans) {
    const form = formOf(b);
    if (form) out.counts[form] += 1;
  }
  return out;
}

export function readingWork(featureRoot, rawOverride = undefined) {
  const v = inspect(featureRoot, rawOverride);
  if (v.raw === null) return { applicable: false, complete: true, items: [], figures: [], active_svg_ids: [], problems: [], next: null };
  const problems = [...v.problems, ...v.blocks.filter(b => b.problem).map(b => b.problem)];
  const figures = v.blocks.map(b => ({ id: b.id, form: b.form, line: b.from + 1 }));
  const activeSvgIds = figures.filter(f => f.form === 'svg').map(f => f.id);
  if (!v.blocks.length && !problems.length) return { applicable: false, complete: true, items: [], figures: [], active_svg_ids: [], problems: [], next: null };
  const items = v.blocks.filter(b => enhanced(featureRoot, b.id)).map((b) => {
    const gap = b.problem ? { state: 'blocked', reason: '图块结构或源有问题，先修（见 problems）' } : evidenceGap(featureRoot, b.id);
    return { id: b.id, line: b.from + 1, form: b.form, state: gap?.state ?? 'ready', reason: gap?.reason ?? '' };
  });
  const complete = !problems.length && items.every(i => i.state === 'ready');
  const rows = [...problems, ...items.filter(i => i.state !== 'ready').map(i => `${i.id}：${i.reason}`)];
  return {
    applicable: true, complete, items, figures, active_svg_ids: activeSvgIds, problems,
    next: complete ? null : `做完已开始的同图增强：${rows.join('；')}——按上面给的动作做（缺件的按 \`reference/svg.md\` 依同 ID 的 .mmd 补齐、交独立审查，改过的按它的恢复表），\`view --mode review-check\` 通过后 \`view --mode svg\``,
  };
}

export function svgFigureIds(featureRoot) {
  const v = inspect(featureRoot);
  if (v.raw === null || v.problems.length) return [];
  return v.blocks.filter(b => !b.problem && b.form === 'svg').map(b => b.id);
}

function figureOf(featureRoot, id) {
  const v = inspect(featureRoot);
  if (v.raw === null) return { problems: ['AR/story.md 不在'] };
  const b = v.blocks.find(x => x.id === id);
  if (!b) return { problems: [`story 里没有 ID 为 ${id} 的正式图块——增强阅读只做已有正式图的同图 SVG`] };
  return { problems: [...v.problems, ...(b.problem ? [b.problem] : [])] };
}

export function reviewRequest(projectRoot, featureRoot, id, { creator = '' } = {}) {
  const c = figureOf(featureRoot, id);
  if (c.problems.length) return c;
  const gap = svgGap(featureRoot, id);
  if (gap) return { problems: [gap.reason] };
  const r = readingRequest(featureRoot, id, { creator });
  return r.problems.length ? r : { ...r, task: reviewTask(projectRoot, featureRoot, r) };
}

export function reviewCheck(featureRoot, id) {
  const c = figureOf(featureRoot, id);
  return c.problems.length ? { state: 'invalid', reason: c.problems.join('；') } : evidenceGap(featureRoot, id) ?? { state: 'ready', reason: '' };
}

export function strayReadingLinks(ctx, storyText) {
  const lines = String(storyText ?? '').split(/\r?\n/);
  const skip = new Set([...fenceRanges(lines).flatMap(rowsOf), ...markPairs(lines, FIGURE_MARK, '图块').spans.flatMap(rowsOf)]);
  const registered = new Set(registeredPaths(ctx));
  const problems = [];
  lines.forEach((line, i) => {
    if (skip.has(i)) return;
    const def = /^\s*\[[^\]]+\]:\s*<?([^\s>]+)>?/.exec(line);
    const targets = [...markdownLinks(line).links.map(l => l.target), ...(def ? [def[1]] : [])];
    for (const t of targets) {
      const rel = joinPosix('AR', t.split(/[#?]/)[0]);
      if (rel.startsWith('AR/figures/') && !registered.has(rel)) {
        problems.push(`story.md 第 ${i + 1} 行在正式图块之外引用了本地阅读资产 ${rel}——增强阅读 SVG 只在同 ID 的正式图块里由视图切换显示，上传只交正式 Markdown`);
      }
    }
  });
  return problems;
}

const LAUNCHER_MARK = 'story-reading-launcher';
const LAUNCHER = [
  '@echo off',
  'chcp 65001 >nul',
  `rem ${LAUNCHER_MARK}: generated by story-cli; double-click to switch figures between Mermaid and reviewed SVG`,
  'node -e "const p=require(\'path\'),fs=require(\'fs\'),cp=require(\'child_process\');'
    + 'const ar=p.resolve(process.argv[1]);let d=ar;'
    + 'while(!fs.existsSync(p.join(d,\'framework.config.json\'))){const u=p.dirname(d);if(u===d){console.error(\'找不到 framework.config.json：入口要放在接入了 framework 的工程里\');process.exit(2)}d=u}'
    + 'let c;try{c=JSON.parse(fs.readFileSync(p.join(d,\'framework.config.json\'),\'utf8\')).paths??{}}catch(e){console.error(\'framework.config.json 读不出：\'+e.message);process.exit(2)}'
    + 'const f=p.dirname(ar);if(p.resolve(d,c.features_dir??\'doc/features\')!==p.dirname(f)){console.error(\'这个需求不在工程配置的需求目录下：\'+f);process.exit(2)}'
    + 'const s=p.join(d,c.extension_dir??\'doc/extensions\',\'devops\',\'base\',\'skills\',\'story\',\'scripts\',\'core\',\'story-cli.mjs\');'
    + 'const r=cp.spawnSync(process.execPath,[s,\'view\',\'--mode\',\'toggle\',\'--feature\',p.basename(f),\'--project-root\',d],{stdio:\'inherit\'});'
    + 'process.exit(r.status??2)" "%~dp0."',
  'pause',
];

export function writeLauncher(featureRoot, name) {
  if (!name) return null;
  const file = path.join(featureRoot, 'AR', name);
  const body = LAUNCHER.join('\r\n') + '\r\n';
  const have = readOr(file);
  if (have === body) return null;
  if (have !== null && !have.includes(LAUNCHER_MARK)) return `AR/${name} 已存在且不是本机制生成的，保留不动——一键切换入口没有写`;
  fs.writeFileSync(file, body, 'utf-8');
  return null;
}

export function ensureMermaid(featureRoot) {
  const raw = readOr(path.join(featureRoot, 'AR', 'story.md'));
  if (raw === null || !/<!-- story-(figure|reading):/.test(raw)) return { changed: false, problems: [], notes: [] };
  return switchView(featureRoot, 'mermaid');
}

export function diagramsOf(text) {
  const doc = parseDocument(text), seq = new Map(), out = [];
  for (const fence of doc.fences.filter(f => f.lang === 'mermaid')) {
    const heading = doc.headings.filter(h => h.level >= 2 && h.level <= 4 && h.at < fence.from).pop();
    const title = heading?.raw ?? '';
    const num = title.match(/^(\d+(?:[.．]\d+)*)[.．]?\s*/);
    const section = num ? num[1].replace(/．/g, '.') : normalizeHeading(title);
    const body = doc.lines.slice(fence.from + 1, fence.closed ? fence.to : fence.to + 1);
    const index = (seq.get(section) ?? 0) + 1;
    seq.set(section, index);
    out.push({ section, index, title, id: `§${section} #${index}`, at: { from: fence.from + 1, to: fence.to + 1 }, lines: body });
  }
  return out;
}

export function diagramTopic(d) {
  const nodes = [...d.lines.join('\n').matchAll(/[[({]([^\])}|]{1,20})[\])}]/g)].map(m => m[1].trim()).filter(Boolean);
  const uniq = [...new Set(nodes)].slice(0, 4);
  return uniq.length ? `${d.title}：${uniq.join(' → ')}` : d.title;
}

export function imagesIn(manifest) {
  const fix = '——这份清单由 `story-cli import` 生成';
  if (manifest === null || typeof manifest !== 'object') return { images: [], gap: `AR/story-src/materials.json：读不出材料清单${fix}` };
  if (manifest.schema === 1 && Array.isArray(manifest.items)) {
    const bySha = new Map(), notes = manifest.notes ?? {};
    for (const it of manifest.items) {
      if (it.kind === 'answer') continue;
      for (const a of it.assets ?? []) {
        if (!bySha.has(a.sha256)) bySha.set(a.sha256, new Set());
        bySha.get(a.sha256).add(a.path);
      }
    }
    return { images: [...bySha.entries()].map(([sha, ps]) => ({ kind: 'image', sha256: sha, paths: [...ps].sort(), ...(notes[sha] ?? {}) })), gap: null };
  }
  if (!Array.isArray(manifest.materials)) return { images: [], gap: `AR/story-src/materials.json：没有 \`materials\` 数组${fix}` };
  const images = manifest.materials.filter(m => String(m?.kind ?? '').includes('image'));
  const bad = images.filter(m => !Array.isArray(m.paths) || !m.paths.length || m.paths.some(rel => typeof rel !== 'string' || !rel.trim()));
  if (bad.length) return { images: [], gap: `AR/story-src/materials.json：有 ${bad.length} 条图片记录的 \`paths\` 形状不对（要一个非空的字符串数组）${fix}` };
  return { images, gap: null };
}

export function readablePaths(featureRoot, paths) {
  return (Array.isArray(paths) ? paths : []).filter((rel) => {
    if (typeof rel !== 'string' || !rel.trim()) return false;
    const abs = path.join(featureRoot, ...rel.split('/'));
    try { if (!fs.statSync(abs).isFile()) return false; fs.accessSync(abs, fs.constants.R_OK); return true; }
    catch (err) { if (err?.code) return false; throw err; }
  });
}

function materialImages(ctx) {
  const data = readManifest(ctx);
  if (data === null) return null;
  const { images, gap } = imagesIn(data === 'broken' ? null : data);
  return gap ? { gap } : images;
}

export function chapterImageProblems(ctx, text, where) {
  const problems = [], registered = materialImages(ctx);
  const usable = Array.isArray(registered) && registered.length ? registered : null;
  const storyDir = usable ? path.dirname(relFromFeature(ctx, ctx.storyPath)) : '';
  const byPath = new Map();
  (usable ?? []).forEach((m, i) => m.paths.forEach(rel => byPath.set(rel, i)));
  String(text ?? '').split(/\r?\n/).forEach((line, i) => {
    const { images, bad } = imageLinks(line);
    for (const b of bad) problems.push(`${where(i + 1)}：图片链接写法解析不了（${b.text}）——带空格或括号的路径写成 \`![说明](<路径>)\``);
    for (const { alt, target: src, external, path: ref } of images) {
      if (!alt.trim()) problems.push(`${where(i + 1)}：图片 ${src} 没有 alt 文本——alt 是评审人看不到图时读到的那句话`);
      if (!usable || external || ref === null) continue;
      const idx = byPath.get(joinPosix(storyDir, ref));
      if (idx === undefined) {
        const named = rel => path.posix.basename(rel).replace(/\.[0-9a-f]{16}(\.[^.]+)$/, '$1');
        const same = [...byPath.keys()].filter(rel => named(rel) === named(ref)).map(rel => path.posix.relative(storyDir, rel));
        problems.push(`${where(i + 1)}：图片「${src}」不在材料的图片登记里——story 里的图按登记的引用认`
          + `（相对 ${storyDir}/ 解析）${same.length ? `，同名的登记引用是 \`${same.join('`、`')}\`` : ''}`
          + '；副本与改名后的文件没有登记，说不出是哪一轮、哪一份材料');
        continue;
      }
      const declined = String(usable[idx].unused ?? '').trim();
      if (declined) {
        problems.push(`${where(i + 1)}：图片「${src}」在材料里登记着不用的理由（${declined}）——`
          + '登记的去向与正文的引用说的是两件事，图的去向以材料清单里的登记为准'
          + '（登记由 `story-cli import --caption-image <路径> --used / --unused` 写入）');
      }
    }
  });
  return problems;
}

export function imageProblems(ctx, storyText, { allowUncited = false } = {}) {
  const problems = [], notes = [], seen = new Map();
  for (const img of String(storyText).split(/\r?\n/).flatMap(line => imageLinks(line).images)) {
    if (seen.has(img.target)) problems.push(`story.md：图片 ${img.target} 被引用了不止一次——同一张图只在一处引，那一处说清它画的是什么`);
    seen.set(img.target, img);
  }
  const registered = materialImages(ctx);
  if (registered?.gap) { problems.push(`${registered.gap}；图片引用无从核对身份`); return { problems, notes }; }
  if (!registered) { notes.push('AR/story-src/materials.json：不在，图片身份与落点判据未执行——这份清单由 `story-cli import` 生成'); return { problems, notes }; }
  const storyDir = path.dirname(relFromFeature(ctx, ctx.storyPath));
  const byPath = new Map();
  registered.forEach((m, i) => m.paths.forEach(rel => byPath.set(rel, i)));
  const usedBy = new Map();
  for (const { target: src, external, path: ref } of seen.values()) {
    if (external || ref === null) continue;
    const idx = byPath.get(joinPosix(storyDir, ref));
    if (idx === undefined) continue;
    if (!usedBy.has(idx)) usedBy.set(idx, []);
    usedBy.get(idx).push(src);
  }
  for (const [idx, srcs] of usedBy) {
    if (srcs.length < 2) continue;
    problems.push(`story.md：同一张图被两个路径引用：${srcs.join('、')}（材料里登记为 ${registered[idx].paths.join('、')}）——图按材料登记的内容认，同一张图只在一处引`);
  }
  if (!allowUncited) {
    for (const [i, m] of registered.map((m2, i2) => [i2, m2])) {
      if (usedBy.has(i) || String(m.unused ?? '').trim()) continue;
      problems.push(`AR/story-src/materials.json 登记的图「${m.paths[0]}」${m.caption ? `（${m.caption}）` : ''}`
        + '：在 story 里没被引用，也没登记为什么不用——每张登记的图按有没有去处判：讲它的那一章有引用，或材料清单里有不用的理由'
        + `（登记由 \`story-cli import --feature ${ctx.args?.feature ?? '<名>'} --caption-image `
        + path.relative(ctx.projectRoot, path.join(ctx.featureRoot, m.paths[0])).split(path.sep).join('/')
        + ' --unused "<理由>"` 写入，图的路径相对工程根）');
    }
  }
  return { problems, notes };
}
