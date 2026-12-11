/**
 * Story 单一状态推进器与只读 status 快速通道（`AR/story-src/state.json` 唯一写入者）。
 * - `readStatus` 严格只读：纯 Node，不加载 ts-node、不写盘、不记 usage；
 * - 遇仅存旧版 `AR/story-src/story-flow.json` 且无 `state.json` 时拒收并提示旧版收口或重新 init；
 * - `driveNext` 幂等建骨架与 `state.json`（schema: 1），每次只输出一张五槽短卡（<= 4096 B、<= 35 行）。
 */
import * as crypto from 'node:crypto';
import * as fs from 'node:fs';
import * as path from 'node:path';
import { fileURLToPath } from 'node:url';
import { featureRoot } from '../../../../hooks/shared/paths.mjs';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const INBOX_README_TEMPLATE = path.join(path.resolve(__dirname, '..', '..'), 'templates', 'inbox-readme.md');
const VALID_FEATURE_RE = /^[A-Za-z0-9][A-Za-z0-9._:-]*$/;

export const sha256Hex = bufOrText => crypto.createHash('sha256').update(bufOrText).digest('hex');

export function canonicalJson(value) {
  if (Array.isArray(value)) return `[${value.map(canonicalJson).join(',')}]`;
  if (value && typeof value === 'object') {
    return `{${Object.keys(value).sort().map(k => `${JSON.stringify(k)}:${canonicalJson(value[k])}`).join(',')}}`;
  }
  return JSON.stringify(value);
}

export const failResult = (filePath, rule, observed, action) => ({ ok: false, error: { path: filePath, rule, observed, action } });

export function atomicWriteJson(filePath, doc) {
  fs.mkdirSync(path.dirname(filePath), { recursive: true });
  const tmp = path.join(path.dirname(filePath), `.${path.basename(filePath)}.${process.pid}.${Date.now()}.tmp`);
  let fd = null;
  try {
    fd = fs.openSync(tmp, 'wx');
    fs.writeSync(fd, `${JSON.stringify(doc, null, 2)}\n`, null, 'utf8');
    fs.fsyncSync(fd);
    fs.closeSync(fd);
    fd = null;
    fs.renameSync(tmp, filePath);
  } finally {
    if (fd !== null) try { fs.closeSync(fd); } catch {}
    try { if (fs.existsSync(tmp)) fs.unlinkSync(tmp); } catch {}
  }
}

export function resolveProjectPaths(projectRoot, feature) {
  const root = path.resolve(projectRoot || '.');
  let featuresDir = 'doc/features', extensionDir = 'doc/extensions', configError = null;
  const cfgPath = path.join(root, 'framework.config.json');
  if (fs.existsSync(cfgPath)) {
    try {
      const cfg = JSON.parse(fs.readFileSync(cfgPath, 'utf8'));
      const clean = s => s.trim().replace(/\\/g, '/').replace(/^\/+|\/+$/g, '');
      if (typeof cfg?.paths?.features_dir === 'string' && cfg.paths.features_dir.trim()) featuresDir = clean(cfg.paths.features_dir);
      if (typeof cfg?.paths?.extension_dir === 'string' && cfg.paths.extension_dir.trim()) extensionDir = clean(cfg.paths.extension_dir);
    } catch (e) { configError = String(e?.message ?? e); }
  }
  const fRel = `${featuresDir}/${feature}`;
  const featureRoot = path.join(root, ...fRel.split('/'));
  const srcDir = path.join(featureRoot, 'AR', 'story-src');
  return {
    root, feature, source: String(feature).startsWith('AR') ? 'system' : 'local', featuresDir, extensionDir,
    cliCommand: `node ${extensionDir}/devops/base/skills/story/scripts/core/story-cli.mjs`,
    configError, featureRel: fRel, featureRoot, srcDir,
    inboxDir: path.join(featureRoot, 'inbox'), inboxReadmePath: path.join(featureRoot, 'inbox', 'README.md'),
    statePath: path.join(srcDir, 'state.json'), stateRel: `${fRel}/AR/story-src/state.json`,
    legacyFlowPath: path.join(srcDir, 'story-flow.json'), legacyFlowRel: `${fRel}/AR/story-src/story-flow.json`,
    materialsPath: path.join(srcDir, 'materials.json'), materialsRel: `${fRel}/AR/story-src/materials.json`,
    fetchedPath: path.join(srcDir, 'fetched.json'), fetchedRel: `${fRel}/AR/story-src/fetched.json`,
    materializationPath: path.join(featureRoot, 'blueprint', 'requirement-source-materialization.json'),
    blueprintPath: path.join(featureRoot, 'blueprint', 'component-blueprint.yaml'),
    reviewProjectionPath: path.join(featureRoot, 'blueprint', 'component-blueprint.review.md'),
    storyPath: path.join(featureRoot, 'AR', 'story.md'), publishPath: path.join(srcDir, 'publish.json'),
  };
}

function readJsonSafe(filePath) {
  if (!fs.existsSync(filePath)) return { exists: false, data: null, error: null };
  try { return { exists: true, data: JSON.parse(fs.readFileSync(filePath, 'utf8').replace(/^\uFEFF/, '')), error: null }; } catch (e) {
    return { exists: true, data: null, error: String(e?.message ?? e) };
  }
}

export function loadStateForFeature(paths) {
  if (!VALID_FEATURE_RE.test(String(paths.feature || ''))) {
    return failResult('feature', 'invalid_feature_id', String(paths.feature || ''), '提供合法需求编号（字母或数字开头，仅含字母数字 . _ : -）');
  }
  if (paths.configError) return failResult('framework.config.json', 'invalid_framework_config', paths.configError, '修复 framework.config.json 后重试');
  const st = readJsonSafe(paths.statePath);
  if (!st.exists && fs.existsSync(paths.legacyFlowPath)) {
    return failResult(paths.legacyFlowRel, 'legacy_2x_flow_unsupported', '检测到旧版 AR/story-src/story-flow.json 且无新 state.json',
      '请在旧版完成收口，或清理旧状态文件后用 story-cli next 重新初始化（原文件已保留）');
  }
  if (st.error) return failResult(paths.stateRel, 'corrupt_state_json', st.error, '恢复合法 AR/story-src/state.json 或重新初始化');
  if (st.exists && (st.data?.schema !== 1 || st.data?.feature !== paths.feature)) {
    return failResult(paths.stateRel, 'invalid_state_schema', `schema=${String(st.data?.schema)} feature=${String(st.data?.feature)}`,
      '确保 AR/story-src/state.json 具有 schema: 1 且 feature 与当前编号一致');
  }
  return { ok: true, exists: st.exists, state: st.data };
}

export function computeMaterialBasisFromDoc(mat) {
  if (!mat) return null;
  if (mat.schema === 1 && Array.isArray(mat.items)) {
    const adopted = mat.items.filter(i => i.kind !== 'answer').map(i => [i.id, i.version, i.sha256]);
    return sha256Hex(canonicalJson({ digest: mat.digest ?? '', adopted }));
  }
  return null;
}

export function materialGateState(paths, state, matData = undefined) {
  const mat = matData !== undefined ? matData : readJsonSafe(paths.materialsPath).data;
  const items = Array.isArray(mat?.items) ? mat.items : [];
  const hasMat = Boolean(mat && mat.schema === 1 && items.length);
  const basis = computeMaterialBasisFromDoc(mat);
  const hasSystem = paths.source === 'system' || items.some(i => i.kind === 'system' || (i.adopted?.components ?? []).some(c => String(c).startsWith('system:')));
  const gate = state?.gate, answers = Array.isArray(state?.answers) ? state.answers : [];
  const sameBasis = Boolean(gate?.basis && (basis === null || gate.basis === basis));
  const confirmed = Boolean(gate?.id && gate?.decision && !gate?.pending_supplement
    && answers.some(a => a.id === gate.id && a.basis === gate.basis && a.choice === gate.decision));
  const pendingSupplement = Boolean(!confirmed && sameBasis && gate?.pending_supplement);
  return { mat, hasMat, basis, hasSystem, pendingSupplement, confirmed };
}

function canonicalStoryShaFast(paths) {
  if (!fs.existsSync(paths.storyPath)) return null;
  let text = fs.readFileSync(paths.storyPath, 'utf8').replace(/^\uFEFF/, '').replace(/\r\n/g, '\n');
  text = text.replace(/<!-- story-figure:([A-Za-z0-9][\w-]*):begin -->(\n+)!\[[^\]]*\]\(figures\/\1\.svg\)(\n+)<!-- story-figure:\1:end -->/g, (m, id, sep1, sep2) => {
    const mmd = path.join(paths.srcDir, 'figures', `${id}.mmd`);
    if (!fs.existsSync(mmd)) return m;
    const body = fs.readFileSync(mmd, 'utf8').replace(/^\uFEFF/, '').replace(/\r\n/g, '\n').replace(/\n$/, '');
    return `<!-- story-figure:${id}:begin -->${sep1}\`\`\`mermaid\n${body}\n\`\`\`${sep2}<!-- story-figure:${id}:end -->`;
  });
  return sha256Hex(Buffer.from(text, 'utf8'));
}

const fileShaFast = (root, rel) => {
  if (!rel) return null;
  const abs = path.join(root, ...String(rel).split('/'));
  return fs.existsSync(abs) && fs.statSync(abs).isFile() ? sha256Hex(fs.readFileSync(abs)) : null;
};

export const reviewAnswersSubset = (state) => (Array.isArray(state?.answers) ? state.answers : []).filter(
  a => a?.stage !== 'S5' && a?.stage !== 'update' && !String(a?.id ?? '').startsWith('update-materials-')
    && a?.id !== 'delivery-target' && a?.id !== 'archive-overwrite' && a?.id !== 'restore-overwrite',
);

const nonS5AnswersShaFast = (state) => {
  const answers = reviewAnswersSubset(state);
  return answers.length ? sha256Hex(canonicalJson(answers.map(a => ({ id: a.id, basis: a.basis, choice: a.choice, reply: a.reply })))) : null;
};

function inspectStoryFiguresFast(paths) {
  const ids = [], svgShas = {}, presentSvgIds = [];
  if (!fs.existsSync(paths.storyPath)) return { ids, svgShas, presentSvgIds };
  const text = fs.readFileSync(paths.storyPath, 'utf8').replace(/^\uFEFF/, '').replace(/\r\n/g, '\n');
  const figDir = path.join(paths.featureRoot, 'AR', 'figures');
  for (const m of text.matchAll(/^<!-- story-figure:([A-Za-z0-9][\w-]*):begin -->$/gm)) {
    const fid = m[1];
    if (ids.includes(fid)) continue;
    ids.push(fid);
    const svgAbs = path.join(figDir, `${fid}.svg`);
    const sha = fs.existsSync(svgAbs) && fs.statSync(svgAbs).isFile() ? sha256Hex(fs.readFileSync(svgAbs)) : null;
    svgShas[fid] = sha;
    if (sha) presentSvgIds.push(fid);
  }
  return { ids, svgShas, presentSvgIds };
}

function findCurrentFigureReviewFast(paths, reviews, fid, { svgSha, expectedTextKey = null, expectedSingleKey = null } = {}) {
  if (!svgSha) return null;
  const depsMatch = r => (r.asset_deps ?? []).every(d => fileShaFast(paths.featureRoot, d.path) === d.sha256);
  const fr = [...reviews].reverse().find(r => r.kind === 'figure_review'
    && r.figure_id === fid
    && (!expectedSingleKey || r.contentKey === expectedSingleKey)
    && (!expectedTextKey || r.textKey === expectedTextKey)
    && r.svg_sha256 === svgSha
    && depsMatch(r)
    && r.received);
  if (!fr || fr.received?.conclusion !== 'pass' || (fr.received?.blocker_count ?? 0) > 0) return null;
  if (!fr.report || fileShaFast(paths.root, fr.report) !== fr.received.report_sha256) return null;
  return fr;
}

function storyRegistrationCurrentFast(paths, state, { curStorySha, bpSha, projSha, matDigest, ansSha, figDisk, reviews }) {
  const st = state.story;
  if (!curStorySha || !st?.registered_at || st.story_sha256 !== curStorySha) return false;
  if (st.blueprint_sha256 !== bpSha || st.blueprint_revision !== (state.blueprint?.revision ?? 1)) return false;
  if (st.projection_sha256 && st.projection_sha256 !== projSha) return false;
  if (st.materials_digest && st.materials_digest !== matDigest) return false;
  if (st.answers_sha256 && st.answers_sha256 !== ansSha) return false;
  if (st.baseline?.path && !fs.existsSync(path.join(paths.root, ...String(st.baseline.path).split('/'), 'manifest.json'))) return false;
  const assets = st.figureAssets ?? {};
  const assetIds = Object.keys(assets).sort(), diskIds = [...figDisk.ids].sort();
  if (canonicalJson(assetIds) !== canonicalJson(diskIds)) return false;
  for (const fid of diskIds) {
    const rec = assets[fid], diskSha = figDisk.svgShas[fid];
    if (Boolean(rec?.present) !== Boolean(diskSha)) return false;
    if (diskSha && rec?.svg_sha256 !== diskSha) return false;
    for (const d of rec?.deps ?? []) {
      if (fileShaFast(paths.featureRoot, d.path) !== d.sha256) return false;
    }
  }
  const reqFigs = new Set(figDisk.presentSvgIds);
  if (st.review?.status === 'pass') {
    const curSr = [...reviews].reverse().find(r => r.kind === 'story_review' && r.contentKey === st.textKey && r.received);
    if (!curSr || curSr.received?.conclusion !== 'pass' || (curSr.received?.blocker_count ?? 0) > 0) return false;
    if ((st.review.report ?? null) !== curSr.report) return false;
    if (st.review.report_sha256 && curSr.received.report_sha256 !== st.review.report_sha256) return false;
    if (!curSr.report || fileShaFast(paths.root, curSr.report) !== curSr.received.report_sha256) return false;
    for (const r of reviews) {
      if (r.kind === 'story_review' && r.contentKey === st.textKey && r.received) {
        for (const fid of r.received.enhance_figures ?? []) reqFigs.add(fid);
      }
    }
    const regVisMap = st.review.visual_verification ?? {};
    if (canonicalJson(Object.keys(regVisMap).sort()) !== canonicalJson([...reqFigs].sort())) return false;
    for (const fid of reqFigs) {
      const sk = assets[fid]?.single_key, rv = regVisMap[fid];
      const fr = findCurrentFigureReviewFast(paths, reviews, fid, { svgSha: figDisk.svgShas[fid], expectedSingleKey: sk });
      if (!fr) return false;
      if (!rv || (rv.report && rv.report !== fr.report) || rv.report_sha256 !== fr.received.report_sha256 || rv.visual_verification !== fr.received.visual_verification || (rv.viewed_artifact ?? null) !== (fr.received.viewed_artifact ?? null)) return false;
    }
  } else {
    if (reqFigs.size > 0) return false;
    if (reviews.some(r => r.kind === 'story_review' && r.contentKey === st.textKey && r.received)) return false;
  }
  return true;
}

export function unchangedRows(text) {
  const lines = String(text ?? '').split(/\r?\n/);
  const idx = lines.findIndex(l => /^#{2,4}\s+.*不变项/.test(l));
  if (idx < 0) return 0;
  const rows = [];
  for (const l of lines.slice(idx + 1)) {
    if (l.startsWith('#')) break;
    if (/^\s*\|.*\|\s*$/.test(l) && !/^\s*\|[\s:|-]+\|\s*$/.test(l)) rows.push(l);
  }
  return Math.max(rows.length - 1, 0);
}

function computeFastBasis(paths, state, matData) {
  const bpSha = fs.existsSync(paths.blueprintPath) ? `sha256:${sha256Hex(fs.readFileSync(paths.blueprintPath))}` : null;
  const projSha = fs.existsSync(paths.reviewProjectionPath) ? sha256Hex(fs.readFileSync(paths.reviewProjectionPath)) : null;
  const reviews = Array.isArray(state.reviews) ? state.reviews : [];
  const curStorySha = canonicalStoryShaFast(paths);
  const matDigest = matData?.digest ?? null, ansSha = nonS5AnswersShaFast(state), figDisk = inspectStoryFiguresFast(paths);
  const regCurrent = storyRegistrationCurrentFast(paths, state, { curStorySha, bpSha, projSha, matDigest, ansSha, figDisk, reviews });
  return { bpSha, projSha, reviews, curStorySha, matDigest, ansSha, figDisk, regCurrent };
}

function deriveOpenUpdateState(paths, state, matData, evidence) {
  const openInfo = state.update.open;
  const rid = openInfo.id || path.basename(path.dirname(openInfo.record || ''));
  const recordRel = openInfo.record || `${paths.featureRel}/AR/story-src/updates/${rid}/record.json`;
  const recRead = readJsonSafe(path.resolve(paths.root, ...recordRel.split('/')));
  const rec = recRead.exists && !recRead.error ? recRead.data : null;
  const beforeRel = rec?.before?.path || `${paths.featureRel}/AR/story-src/updates/${rid}/before`;
  const notesRel = `${paths.featureRel}/AR/story-src/updates/${rid}/update-notes.md`;
  const notesAbs = path.join(paths.root, ...notesRel.split('/'));
  const notesText = fs.existsSync(notesAbs) ? fs.readFileSync(notesAbs, 'utf8') : '';
  const notesReady = Boolean(notesText.trim() && unchangedRows(notesText) >= 1);
  const unresolvedBases = (Array.isArray(rec?.comparison_bases) ? rec.comparison_bases : [])
    .filter(b => b?.status === 'unresolved')
    .map(b => b.system_item || b.path)
    .filter(Boolean);
  const round = {
    id: rec?.id || rid,
    status: rec?.status || (recRead.error ? 'unreadable' : 'missing'),
    record: recordRel,
    before: beforeRel,
    notes: notesText ? notesRel : null,
    requested_result: rec?.requested_result ?? null,
    unresolved_bases: unresolvedBases,
    pending: [],
  };
  if (rec?.status === 'restore_conflicted') {
    round.pending.push('存在撤回冲突（restore_conflicts），先核对开轮原貌并完成 update --action restore');
    return { stage: 'update', outcome: 'action', next: 'update --restore', update_round: round, evidence };
  }
  if (!rec) {
    round.pending.push(`开轮记录 ${recordRel} 不可读（${recRead.error || '文件缺失'}）`);
    return { stage: 'update', outcome: 'action', next: 'update --status', update_round: round, evidence };
  }
  if (unresolvedBases.length) {
    round.pending.push(`comparison_bases 含 unresolved（${unresolvedBases.join('、')}），三方合并须先固定共同底稿或写明保全 L/H 原件`);
  }
  if (!notesReady) {
    round.pending.push(!notesText.trim() ? `缺少或为空：${notesRel}` : `${notesRel} 缺「不变项与理由」表格行`);
  }
  const docNeedsReg = rec.requested_result === 'documents'
    && (fs.existsSync(paths.storyPath) || state.story)
    && !computeFastBasis(paths, state, matData).regCurrent;
  if (docNeedsReg) {
    round.pending.push('requested_result=documents 且当前 Story/蓝图尚待重审并运行 publish --register');
  }
  const blockingNotesOrDoc = !notesReady || docNeedsReg;
  return {
    stage: 'update',
    outcome: 'action',
    next: blockingNotesOrDoc ? 'update --status' : 'update --close',
    update_round: round,
    evidence,
  };
}

function deriveStageState(paths, state, opts = {}) {
  const evidence = [
    ['AR/story-src/state.json', paths.statePath], ['AR/story-src/fetched.json', paths.fetchedPath],
    ['AR/story-src/materials.json', paths.materialsPath], ['blueprint/requirement-source-materialization.json', paths.materializationPath],
    ['blueprint/component-blueprint.yaml', paths.blueprintPath], ['blueprint/component-blueprint.review.md', paths.reviewProjectionPath],
    ['AR/story.md', paths.storyPath], ['AR/story-src/publish.json', paths.publishPath],
  ].filter(([, abs]) => fs.existsSync(abs)).map(([rel]) => rel);
  const fetched = readJsonSafe(paths.fetchedPath), mat = readJsonSafe(paths.materialsPath);
  if (mat.error) return { stage: 'S2', outcome: 'blocked', next: 'import', evidence, reason: `materials.json 解析失败：${mat.error}` };
  if (mat.exists && mat.data && mat.data.schema !== 1) return { stage: 'S2', outcome: 'blocked', next: 'import', evidence, reason: 'AR/story-src/materials.json 为旧版格式，本版不再支持；请在旧版收口或清理旧材料索引后重新 import' };
  if (state?.update?.open) return deriveOpenUpdateState(paths, state, mat.data, evidence);
  if (state?.update?.stage === 'inputs') {
    const pqU = state.pending_question;
    if (pqU?.id && pqU?.stage === 'update') {
      return {
        stage: 'update', outcome: 'wait', kind: 'human_question', question: pqU.id, basis: pqU.basis,
        ...(Array.isArray(pqU.options) ? { options: pqU.options } : {}), next: 'decide', evidence,
      };
    }
    if (state.update.pending_supplement) {
      return { stage: 'update', outcome: 'wait', next: 'import', evidence, reason: 'update 阶段等待补充材料放入 inbox/ 并执行 import（随后重跑 update --action inputs）' };
    }
    if (state.update.confirmed_basis && state.update.confirmed_basis === state.update.inputs_basis) {
      return { stage: 'update', outcome: 'action', next: 'update --prepare', evidence };
    }
    return { stage: 'update', outcome: 'action', next: 'update --inputs', evidence };
  }
  if (!state) return { stage: 'S1', outcome: 'action', next: 'next', evidence };
  const gs = materialGateState(paths, state, mat.data);
  if (!gs.hasMat) return { stage: 'S1', outcome: 'action', next: (paths.source === 'system' && !fetched.exists) ? 'fetch' : 'import', evidence };
  const pq = state.pending_question;
  if (pq?.id && pq?.basis && !(pq.id.startsWith('materials') && gs.basis && pq.basis !== gs.basis)) {
    return {
      stage: pq.stage || 'S2', outcome: 'wait', kind: 'human_question', question: pq.id, basis: pq.basis,
      ...(pq.question ? { prompt: pq.question } : {}),
      ...(Array.isArray(pq.conflicts) ? { conflicts: pq.conflicts } : {}),
      ...(Array.isArray(pq.options) ? { options: pq.options } : {}), next: 'decide', evidence,
    };
  }
  if (gs.pendingSupplement) {
    return { stage: 'S2', outcome: 'wait', next: 'import', evidence, reason: '等待补充材料放入 inbox/ 并执行 import（材料变化后将重新提问确认）' };
  }
  if (!gs.confirmed) return { stage: 'S2', outcome: 'action', next: 'decide', evidence };
  if (gs.hasSystem && !fs.existsSync(paths.materializationPath)) return { stage: 'S2', outcome: 'action', next: 'import --scope', evidence };
  const { bpSha, projSha, reviews, curStorySha, matDigest, ansSha, figDisk, regCurrent } = computeFastBasis(paths, state, mat.data);
  const latestBpQ = [...reviews].reverse().find(r => r.kind === 'blueprint_questioning' && !r.superseded);
  const bpAdmittedMatch = !latestBpQ || Boolean(
    latestBpQ.received && (latestBpQ.received.blocker_count ?? 0) === 0
    && (state.blueprint?.admitted_task_sha256 ? state.blueprint.admitted_task_sha256 === latestBpQ.task_sha256 : state.blueprint?.task_sha256 === latestBpQ.task_sha256)
    && (!state.blueprint?.admitted_round_id || state.blueprint.admitted_round_id === latestBpQ.round_id)
    && (!state.blueprint?.candidate_sha256 || state.blueprint.candidate_sha256 === latestBpQ.candidate_sha256),
  );
  const admitted = Boolean(bpSha && projSha && state.blueprint?.artifact_sha256 === bpSha && state.blueprint?.projection_sha256 === projSha && state.blueprint?.admission?.status === 'pass');
  if (!admitted || !bpAdmittedMatch) {
    if (latestBpQ && !latestBpQ.received) return { stage: 'S3', outcome: 'action', next: 'review --receive', evidence };
    if (latestBpQ && (latestBpQ.received?.blocker_count ?? 0) > 0) {
      return { stage: 'S3', outcome: 'action', next: 'review --prepare', evidence, reason: `最新蓝图质询轮次（r${latestBpQ.round_id}）存在 ${latestBpQ.received.blocker_count} 个阻断项，请退回蓝图设计修改并重派质询；旧正式蓝图与投影保持不变` };
    }
    if (latestBpQ && !bpAdmittedMatch) return { stage: 'S3', outcome: 'action', next: 'review --admit', evidence };
    return { stage: 'S3', outcome: 'action', next: fs.existsSync(paths.blueprintPath) ? 'review --prepare' : 'next', evidence };
  }
  if (!regCurrent) {
    if (!fs.existsSync(paths.storyPath)) return { stage: 'S4', outcome: 'action', next: 'project', evidence };
    const storyComplete = typeof opts?.isStoryComplete === 'function'
      ? opts.isStoryComplete(paths)
      : !/<!--\s*待写/.test(fs.readFileSync(paths.storyPath, 'utf8'));
    if (!storyComplete) return { stage: 'S4', outcome: 'action', next: 'check', evidence };
    const matchesBasis = r => (!r.story_sha256 || r.story_sha256 === curStorySha)
      && (!r.blueprint_sha256 || r.blueprint_sha256 === bpSha)
      && (!r.projection_sha256 || r.projection_sha256 === projSha)
      && (!r.materials_digest || r.materials_digest === matDigest)
      && (!r.answers_sha256 || r.answers_sha256 === ansSha);
    const sr = [...reviews].reverse().find(r => r.kind === 'story_review' && !r.superseded && matchesBasis(r));
    const srReportOk = Boolean(sr?.received?.conclusion === 'pass' && (sr.received?.blocker_count ?? 0) === 0
      && sr.report && fileShaFast(paths.root, sr.report) === sr.received.report_sha256);
    const hasPass = srReportOk;
    const unrev = reviews.find(r => r.kind === 'story_unreviewed' && matchesBasis(r));
    const hasValidUnrev = Boolean(unrev && !reviews.some(r => r.kind === 'story_review' && r.received) && figDisk.presentSvgIds.length === 0);
    const reqSet = new Set(figDisk.presentSvgIds);
    if (srReportOk) {
      for (const r of reviews) {
        if (r.kind === 'story_review' && r.contentKey === sr.contentKey && r.received) {
          for (const fid of r.received.enhance_figures ?? []) reqSet.add(fid);
        }
      }
    }
    const reqList = [...reqSet].sort();
    const needFig = (srReportOk || figDisk.presentSvgIds.length > 0)
      ? reqList.find(fid => !findCurrentFigureReviewFast(paths, reviews, fid, {
        svgSha: figDisk.svgShas[fid], expectedTextKey: srReportOk ? sr.textKey : null,
      }))
      : null;
    if (needFig) {
      return {
        stage: 'S4',
        outcome: 'action',
        next: figDisk.svgShas[needFig] ? `review --prepare --figure ${needFig}` : `make-svg --figure ${needFig}`,
        evidence,
      };
    }
    return { stage: 'S4', outcome: 'action', next: (hasPass || hasValidUnrev) ? 'publish --register' : 'review --prepare', evidence };
  }
  const target = state.delivery?.target;
  if (!target) return { stage: 'S5', outcome: 'action', next: 'decide', evidence };
  if (target === 'restored') return { stage: 'S5', outcome: 'action', next: 'publish --archive', evidence };
  if (target === 'pause' || (target === 'submit' && state.delivery?.completed_at && state.delivery?.story_sha256 === curStorySha)) {
    return { stage: 'S5', outcome: 'complete', next: 'done', evidence };
  }
  if (target === 'submit') return { stage: 'S5', outcome: 'action', next: 'publish --archive', evidence };
  if (target === 'implement') return { stage: 'S6', outcome: 'action', next: 'next', evidence };
  return { stage: 'S6', outcome: 'action', next: 'next', evidence };
}

export function readStatus(projectRoot, feature, opts = {}) {
  const paths = resolveProjectPaths(projectRoot, feature);
  const loaded = loadStateForFeature(paths);
  if (!loaded.ok) return loaded;
  const d = deriveStageState(paths, loaded.state, opts);
  return {
    ok: true, feature: paths.feature, source: paths.source, stage: d.stage, outcome: d.outcome, next: d.next, evidence: d.evidence,
    ...(d.kind === 'human_question' ? {
      kind: 'human_question', question: d.question, basis: d.basis,
      ...(d.prompt ? { prompt: d.prompt } : {}),
      ...(d.conflicts ? { conflicts: d.conflicts } : {}),
      ...(d.options ? { options: d.options } : {}),
    } : {}),
    ...(d.update_round ? { update_round: d.update_round } : {}),
    ...(d.reason ? { reason: d.reason } : {}),
  };
}

const renderCard = (goal, inputs, outputs, exempt, cmd) => {
  const card = ['当前阶段与唯一目标', goal, '', '必读输入', ...inputs, '', '产出与硬条件', ...outputs, '', '合法豁免', exempt, '', '完成后的命令', cmd].join('\n') + '\n';
  if (Buffer.byteLength(card, 'utf8') > 4096 || card.split(/\r?\n/).length > 36) throw new Error('任务卡超出 4KB/35 行限制');
  return card;
};

function buildTaskCard(paths, s) {
  const cli = paths.cliCommand, id = paths.feature;
  if (s.stage === 'S1' && s.next === 'fetch') {
    return renderCard(`S1，为系统单 ${id} 拉取上游材料并导入工作区。`, [`${paths.extensionDir}/devops/base/skills/story/SKILL.md §需求系统 Token`],
      [`运行 \`node ${paths.extensionDir}/devops/adapters/scripts/story.js fetch ${id} <token> --project-root . --out ${paths.featureRel}/inbox/fetch-<时刻>\`。`, `已备好 ${paths.featureRel}/inbox/ 后导入材料索引。`],
      '系统单缺件按 absent 记录，可由用户补充到 inbox/ 后一并导入。', `${cli} import --feature ${id}`);
  }
  if (s.stage === 'S1') {
    return renderCard(`S1，将 ${id} 收件箱中的材料导入索引并生成可读稿。`, [`${paths.featureRel}/inbox/ 中的原件与可选 .classify.json`, `${paths.extensionDir}/devops/base/skills/story/rules/inbox_import.md`],
      [`写入 ${paths.materialsRel}（保留原件与版本摘要，区分同名异目录）。`], '本地需求不请求需求系统或 Token。', `${cli} import --feature ${id}`);
  }
  if (s.stage === 'S2' && s.outcome === 'wait' && s.next === 'import') {
    return renderCard(`S2，等待为 ${id} 补充材料后重新导入。`, [`${paths.materialsRel}（当前选择：需补充材料，材料未变化前不重放推进）`],
      [`把新增或修订材料放入 ${paths.featureRel}/inbox/ 并写好 .classify.json 后导入；仅当内容变化时将发出新一轮材料确认问题。`],
      '暂无新增或取消补件时，须先在收件箱补齐并导入后再重新确认范围。', `${cli} import --feature ${id}`);
  }
  if (s.stage === 'S2' && s.outcome === 'wait') {
    return renderCard(`S2，等待用户对 ${id} 当前材料范围给出真实答复。`, [`${paths.materialsRel} 与本轮提问（question=${s.question}，basis=${s.basis}）`],
      ['把用户原话与选择写入 input JSON，禁止模型代答或推测。'], '需补充材料时先放进 inbox/ 并重跑 import，不强行确认。',
      `${cli} decide --feature ${id} --input ${paths.featureRel}/AR/story-src/answer-input.json`);
  }
  if (s.stage === 'S5' && s.outcome === 'wait') {
    if (s.question === 'archive-overwrite' || s.question === 'restore-overwrite') {
      const actionLabel = s.question === 'archive-overwrite' ? '远端归档覆盖确认' : '远端恢复覆盖确认';
      const nextFollow = s.question === 'archive-overwrite' ? 'publish --archive' : 'publish --restore';
      const itemList = (s.conflicts ?? []).map(c => c?.name).filter(Boolean).join('、') || '远端已有版本或审稿改动';
      const promptOne = String(s.prompt ?? '').replace(/\s+/g, ' ').trim();
      return renderCard(`S5，等待用户确认 ${id} 的${actionLabel}（${s.question}：overwrite / abort）。`,
        [`${paths.stateRel} 待答问题（question=${s.question}，basis=${s.basis}，冲突项：${itemList}）`,
          ...(promptOne ? [`问题原文：${promptOne.slice(0, 240)}`] : [])],
        [`按用户真实答复选 \`overwrite\`（确认覆盖远端）或 \`abort\`（中止并保留远端现稿）写入 input JSON 运行 decide；选 overwrite 后再跑 \`${nextFollow}\`。`],
        '禁止模型代答或未经确认覆盖远端已有方案/评审稿。',
        `${cli} decide --feature ${id} --input ${paths.featureRel}/AR/story-src/answer-input.json`);
    }
    return renderCard(`S5，等待用户确认 ${id} 的当前交付去向（submit / pause / implement）。`, [`${paths.stateRel} 提问（question=${s.question}，basis=${s.basis}）`],
      ['按用户真实回答运行 decide 记录交付去向，禁止模型代答。'], '只交本地 Story 选 pause；已授权送审选 submit；继续施工选 implement。',
      `${cli} decide --feature ${id} --input ${paths.featureRel}/AR/story-src/answer-input.json`);
  }
  if (s.stage === 'S2' && s.next === 'import --scope') {
    return renderCard(`S2，为系统单 ${id} 生成蓝图来源物化信封。`, [`${paths.materialsRel}（当前材料已确认）`, `${paths.extensionDir}/devops/base/skills/story/rules/init_analysis.md`],
      [`准备条目数组 JSON 并执行原生来源校验，写出 ${paths.featureRel}/blueprint/requirement-source-materialization.json。`],
      '按本轮采用的系统/补充来源定位需求条目。', `${cli} import --feature ${id} --scope ${paths.featureRel}/AR/story-src/scope-items.json --component <组件标识>`);
  }
  if (s.stage === 'S2') {
    return renderCard(`S2，完成 ${id} 读会/初析、材料确认与蓝图来源物化。`, [`${paths.materialsRel} 及阅读稿；有会议读 phases/meeting-read.md`, `${paths.extensionDir}/devops/base/skills/story/rules/init_analysis.md`],
      ['材料确认入 state.json，系统/蓝图条目按原生校验生成来源物化。'], '无会议材料跳过读会；已确认同基线材料直接复用。', `${cli} next --feature ${id}`);
  }
  if (s.stage === 'S3') {
    const cmdS3 = ['review --prepare', 'review --receive', 'review --admit'].includes(s.next) ? `${cli} ${s.next} --feature ${id}` : `${cli} next --feature ${id}`;
    return renderCard(s.next === 'review --admit' ? `S3，本轮蓝图质询已通过且无阻断，执行正式准入并刷新投影。`
      : s.reason ? `S3，${s.reason}` : `S3，完成 ${id} 同根组件蓝图设计、独立质询与准入。`,
    [`${paths.extensionDir}/devops/base/hooks/blueprint/author.md`, `${paths.extensionDir}/devops/base/hooks/blueprint/reviewer.md（独审四态与质询规程）`, `${paths.materialsRel} 采用版本与有效人答`],
    [`生成 ${paths.featureRel}/blueprint/component-blueprint.yaml（写操作四态：明确成功/明确拒绝/部分副作用/结果未知），经 review --prepare/--receive/--admit 独立质询并准入刷新投影（修订轮默认沿上次已收回复按受影响范围复派）。`],
    '无外部/持久化写副作用的操作可不挂 operation_outcomes；外部未定记 open_decision；显式 `--full` 才强制全范围复核。',
    cmdS3);
  }
  if (s.stage === 'S4') {
    const bpCanonical = `${paths.featureRel}/blueprint/component-blueprint.yaml（未知/部分生效/恢复者四态章节直接核 canonical 字段）`;
    if (s.next.startsWith('make-svg --figure ')) {
      const fid = s.next.slice('make-svg --figure '.length).trim();
      return renderCard(
        `S4，正式图 ${fid} 尚缺增强 SVG，先按图源制作 ${fid}.svg（未制图前不得派单图复核）。`,
        [`${paths.extensionDir}/devops/base/skills/story/reference/svg.md`, `${paths.featureRel}/AR/story-src/figures/${fid}.mmd`, `${paths.featureRel}/AR/story.md`, bpCanonical, `${paths.featureRel}/blueprint/component-blueprint.review.md（同版蓝图）`],
        [`依据 ${fid}.mmd 与邻接正文制作 ${paths.featureRel}/AR/figures/${fid}.svg 并通过 \`docx-svg.py --check-svg\`；落盘后再派独立单图复核。`],
        '若发现图义有误或无需增强，回 AR/story.md 修订正式 Mermaid 并重新成文审查。',
        `${cli} review --prepare --figure ${fid} --creator <制作者或会话标识> --feature ${id}`,
      );
    }
    const nextCmd = s.next.startsWith('review --prepare --figure ')
      ? `${cli} ${s.next} --creator <制作者或会话标识> --feature ${id}`
      : `${cli} ${s.next} --feature ${id}`;
    const goal = s.next === 'project' ? `S4，在已准入蓝图上先生成 ${id} 十章骨架。`
      : s.next === 'check' ? `S4，直接在 ${paths.featureRel}/AR/story.md 完成全部十章并过正式 check。`
        : s.next.startsWith('review --prepare --figure ') ? `S4，${id} 的增强 SVG 已就绪，请传入真实制作者身份派发独立单图复核。`
          : `S4，完成 ${id} 独立审查与正式登记。`;
    return renderCard(goal,
      [`${paths.extensionDir}/devops/base/skills/story/phases/story-write.md`, `${paths.extensionDir}/devops/base/skills/story/contracts/story-chapters.json（十章读者问题）`, bpCanonical, `${paths.featureRel}/blueprint/component-blueprint.review.md（同版蓝图）`, `${paths.materialsRel}（本单采用材料与原型）与 ${paths.stateRel}（有效人答）`],
      [`按十章读者问题写全 ${paths.featureRel}/AR/story.md 并过 \`check\`；四类复杂关系作候选，满足双判据须先建同 ID 增强 SVG，事实写反先修 Mermaid；再经 \`review --prepare/--receive\` 完成独审与单图复核后 \`publish --register\`。`],
      '清楚简单的图直接保留 Mermaid，无需写豁免；无独立读者时可用 `review --prepare --reader unavailable --reason ...` 披露首稿。',
      nextCmd);
  }
  if (s.stage === 'S5' && s.outcome !== 'complete') {
    const nextCmd = s.next === 'decide' ? `${cli} decide --feature ${id} --input ${paths.featureRel}/AR/story-src/answer-input.json`
      : (paths.source === 'system' ? `${cli} publish --archive --feature ${id}` : `${cli} check --deliver --feature ${id} --json`);
    return renderCard(`S5，处理 ${id} 当前正式 Story 的交付、远端归档或覆盖恢复。`,
      [`${paths.featureRel}/AR/story.md`, `${paths.stateRel}`, ...(paths.source === 'system' ? [`${paths.fetchedRel}`] : [])],
      [paths.source === 'system' ? '确认交付去向后运行 `publish --archive`（逐件写回并读回），或按需 `publish --restore`。' : '本地需求确认只读交付门 `check --deliver` 后停在业务交付终点或进入获授权施工。'],
      '未获远端覆盖授权时停在确认问句；已有局部成功件重试沿同一 archive id 补足。',
      nextCmd);
  }
  if (s.stage === 'update') {
    const nxt = s.next === 'decide' ? `${cli} decide --feature ${id} --input <answer.json>`
      : s.next === 'import' ? `${cli} import --feature ${id}`
        : s.next === 'update --prepare' ? `${cli} update --feature ${id} --action prepare --result <materials|documents>`
          : s.next === 'update --restore' ? `${cli} update --feature ${id} --action restore`
            : s.next === 'update --close' ? `${cli} update --feature ${id} --action close`
              : s.next === 'update --status' ? `${cli} update --feature ${id} --action status`
                : `${cli} update --feature ${id} --action inputs`;
    const r = s.update_round;
    const goal = r
      ? (s.next === 'update --restore' ? `update（${r.id}），存在恢复冲突，核对本地与开轮原貌后完成 restore。`
        : s.next === 'update --close' ? `update（${r.id}），前置合并、不变项表与复核均已就绪，可执行收口（update --action close）。`
          : `update（${r.id}，终点=${r.requested_result || '待定'}），先查明并处置未完项后再收口（禁止直接 close）。`)
      : `update，按阶段状态推进 ${id} 的更新接续（${s.next}）。`;
    const inputs = r
      ? [`${paths.extensionDir}/devops/base/skills/story/phases/update.md（三方合并、不变项表与收口条件）`,
        `${r.record}（本轮记录与 comparison_bases）`, `${r.before}/（开轮只读原貌与共同底稿）`,
        ...(r.notes ? [`${r.notes}（本轮合并笔记）`] : [`${paths.featureRel}/AR/story-src/updates/${r.id}/update-notes.md（待建合并笔记）`])]
      : [`${paths.extensionDir}/devops/base/skills/story/phases/update.md`, paths.stateRel, ...s.evidence.slice(0, 3)];
    const outputs = r?.pending?.length
      ? [`待处置事项：${r.pending.join('；')}。`, `完成上述处置与复核后，再运行 \`${cli} update --feature ${id} --action close\`。`]
      : [`按 phases/update.md 完成取材、三方合并、不变项表与复核（系统单上游用 \`story.js fetch\`；本地单跳过上游取材）。`];
    return renderCard(goal, inputs, outputs, '未完结轮次不跨开新轮；S2/S5 原门不与本轮输入门混用。', nxt);
  }
  if (s.stage === 'S6') {
    return renderCard(`S6，按授权为 ${id} 活动 CU 制备短请求、阶段义务卡并推进原生闭环。`,
      [`${cli} dispatch --feature <cuFID> --phase <phase> --story-feature ${id}（唯一派发入口）`,
        `${paths.extensionDir}/devops/base/hooks/shared/knowledge-task.mjs（裸原生 CU 只读 --read-obligations）`,
        '<cu>/cu-requirement.md（<=3000 B）与 <cu>/context/cu-obligations-<phase>.md（<=4096 B/块）'],
      ['经 check:change-unit 确认就绪 CU 并按原生 requested_phases / requested_results 定首派 `--phase <phase>`（如 Plan-only 直传 `--phase plan`）；',
        '再跑 goal-mode-entry.ts --prepare-scope（与 Spec fidelity-intent-init.ts）、--freeze-scope、harness-runner.ts --phase <p>、按需 --execute-verifier 与 --sync-closure。'],
      '无 CU 时停在设计交接；同源可复用阶段跳过；原生拒绝按实际原因交回。',
      `${cli} dispatch --feature <cuFID> --phase <phase> --story-feature ${id}`);
  }
  if (s.outcome === 'complete') {
    return renderCard(`${id} 已达到当前授权终点（stage=${s.stage}）。`, [s.evidence.join('、') || paths.stateRel], ['交付物与登记/回执已落盘，如需变更走 /story update。'], '未授权后继阶段不启动。', `${cli} status --feature ${id} --json`);
  }
  return renderCard(`${s.stage}，推进 ${id} 的当前门动作（${s.next}）。`, [s.evidence.slice(0, 4).join('、') || paths.stateRel], ['按当前阶段契约产出并核验对应权威对象。'], '仅执行已获授权范围内的阶段。', `${cli} status --feature ${id} --json`);
}

export function driveNext(projectRoot, feature, opts = {}) {
  const paths = resolveProjectPaths(projectRoot, feature);
  const loaded = loadStateForFeature(paths);
  if (!loaded.ok) return loaded;
  let initialized = false;
  if (!loaded.exists) {
    fs.mkdirSync(paths.inboxDir, { recursive: true });
    fs.mkdirSync(paths.srcDir, { recursive: true });
    if (!fs.existsSync(paths.inboxReadmePath) && fs.existsSync(INBOX_README_TEMPLATE)) fs.copyFileSync(INBOX_README_TEMPLATE, paths.inboxReadmePath);
    atomicWriteJson(paths.statePath, { schema: 1, feature: paths.feature });
    initialized = true;
  }
  const status = readStatus(paths.root, paths.feature, opts);
  return status.ok ? { ...status, initialized, card: buildTaskCard(paths, status) } : status;
}

export class CommandFailure extends Error {}

export function fail(msg) {
  process.stderr.write(`[story-cli] ${msg}\n`);
  throw new CommandFailure(msg);
}

export function readText(file) {
  try { return fs.readFileSync(file, 'utf-8').replace(/^\uFEFF/, ''); } catch { return null; }
}

export const isSystemRequirement = feature => String(feature ?? '').startsWith('AR');

export function readJson(file, fallback) {
  const t = readText(file);
  if (t === null) return fallback;
  try { return JSON.parse(t); } catch { return fallback; }
}

export const SHELL = (process.env.SHELL || process.platform !== 'win32') ? 'bash' : 'powershell';

export function shellArg(value) {
  const text = String(value);
  return SHELL === 'powershell' ? `'${text.replace(/'/g, "''")}'` : `'${text.replace(/'/g, "'\\''")}'`;
}

function compileIdShapes(contract) {
  const out = { drop: [], keep: [], problems: [] };
  for (const kind of ['drop', 'keep']) {
    for (const shape of contract?.id_shapes?.[kind] ?? []) {
      try { out[kind].push(new RegExp(shape, 'g')); } catch {
        out.problems.push(`章节合同的 id_shapes.${kind}：「${shape}」不是合法正则——编号形态在建上下文时编译，编译不了的这一条判不了`);
      }
    }
  }
  return out;
}

function defaultProjectRoot() {
  for (let d = path.resolve(__dirname); ; d = path.dirname(d)) {
    if (fs.existsSync(path.join(d, 'framework.config.json'))) return d;
    if (d === path.dirname(d)) return path.join(__dirname, '..', '..', '..', '..', '..', '..', '..');
  }
}

function commonInputs(args) {
  const projectRoot = path.resolve(args.projectRoot ?? defaultProjectRoot());
  const contract = readJson(path.join(__dirname, '..', '..', 'contracts', 'story-chapters.json'), null);
  if (!contract) fail('contracts/story-chapters.json：章节合同读不到或不是合法 JSON——每条命令起手读它，读不出不降级成空');
  return { projectRoot, contract, idShapes: compileIdShapes(contract) };
}

export function requirementContext(projectRoot, featureDir, contract = commonInputs({ projectRoot }).contract) {
  const srcDir = path.join(featureDir, 'AR', 'story-src');
  return {
    projectRoot: path.resolve(projectRoot), contract, featureRoot: featureDir, srcDir, args: { feature: path.basename(featureDir) },
    templatePath: path.join(srcDir, 'story-template.md'),
    storyPath: path.join(featureDir, 'AR', 'story.md'),
    flowPath: path.join(srcDir, 'story-flow.json'),
  };
}

export function createContext(args) {
  if (!args.feature) fail('缺 --feature');
  const { projectRoot, contract, idShapes } = commonInputs(args);
  if (!Array.isArray(contract.chapters) || !contract.chapters.length) {
    fail('contracts/story-chapters.json：chapters 为空或不是数组——章节是所有判据的前提，派生为空按合同损坏报');
  }
  const featureDir = featureRoot(projectRoot, args.feature);
  if (!fs.existsSync(featureDir)) {
    fail(`需求目录 ${featureDir} 不存在（工程根 ${projectRoot}，需求 ${args.feature}）：本命令读写的台账、正文与评审记录都在这个目录下`);
  }
  return { ...requirementContext(projectRoot, featureDir, contract), args, idShapes, scriptPath: path.join(__dirname, 'story-cli.mjs') };
}
