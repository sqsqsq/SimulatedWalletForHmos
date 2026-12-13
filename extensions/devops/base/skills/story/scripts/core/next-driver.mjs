/**
 * Story 单一状态推进器与只读 status 快速通道（`AR/story-src/state.json` 唯一写入者）。
 * - `readStatus` 严格只读：纯 Node，不加载 ts-node、不写盘、不记 usage；
 * - 遇仅存旧版 `AR/story-src/story-flow.json` 且无 `state.json` 时拒收并提示旧版收口或重新 init；
 * - `driveNext` 幂等建骨架与 `state.json`（schema: 1），每次只输出一张五槽任务卡。
 */
import * as crypto from 'node:crypto';
import * as fs from 'node:fs';
import * as path from 'node:path';
import { fileURLToPath } from 'node:url';
import { featureRoot } from '../../../../hooks/shared/paths.mjs';
import { loadNative, readBlueprint, readFeature } from '../../../../hooks/shared/framework-access.mjs';
import { inspectStoryQualificationReadOnly, isAdmittedBlueprintCurrentOrEquivalent, summarizeAuthoringInputs } from './review.mjs';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const STORY_CONTRACT_FILE = path.join(path.resolve(__dirname, '..', '..'), 'contracts', 'story-chapters.json');
const INBOX_README_TEMPLATE = path.join(path.resolve(__dirname, '..', '..'), 'templates', 'inbox-readme.md');
const VALID_FEATURE_RE = /^[A-Za-z0-9][A-Za-z0-9._:-]*$/;

function contractDeliveryOptions(source = 'local') {
  const parsed = JSON.parse(fs.readFileSync(STORY_CONTRACT_FILE, 'utf8'));
  const raw = parsed?.delivery_options;
  if (!Array.isArray(raw) || raw.length === 0) {
    throw new Error(`合同 ${STORY_CONTRACT_FILE} 缺少有效的 delivery_options 数组`);
  }
  return raw.filter(o => o && o.id && (!o.remote_only || source === 'system'));
}

export function sha256Hex(bufOrText) { return crypto.createHash('sha256').update(bufOrText).digest('hex'); }

export function canonicalJson(value) {
  if (Array.isArray(value)) return `[${value.map(canonicalJson).join(',')}]`;
  if (value && typeof value === 'object') {
    return `{${Object.keys(value).sort().map(k => `${JSON.stringify(k)}:${canonicalJson(value[k])}`).join(',')}}`;
  }
  return JSON.stringify(value);
}

export function failResult(filePath, rule, observed, action) { return { ok: false, error: { path: filePath, rule, observed, action } }; }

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

export function reviewAnswersSubset(state) {
  return (Array.isArray(state?.answers) ? state.answers : []).filter(
    a => a?.stage !== 'S5' && a?.stage !== 'update' && !String(a?.id ?? '').startsWith('update-materials-')
      && a?.id !== 'delivery-target' && a?.id !== 'archive-overwrite' && a?.id !== 'restore-overwrite',
  );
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
    && !inspectStoryQualificationReadOnly(paths, state).regCurrent;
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
  if (pq?.id && pq?.basis && pq.stage !== 'S5' && !(pq.id.startsWith('materials') && gs.basis && pq.basis !== gs.basis)) {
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
  const bpSha = fs.existsSync(paths.blueprintPath) ? `sha256:${sha256Hex(fs.readFileSync(paths.blueprintPath))}` : null;
  const projSha = fs.existsSync(paths.reviewProjectionPath) ? sha256Hex(fs.readFileSync(paths.reviewProjectionPath)) : null;
  const admission = isAdmittedBlueprintCurrentOrEquivalent(paths, state, bpSha, projSha);
  if (opts?._bpCache) {
    opts._bpCache.designRead = admission.designRead ?? null;
    opts._bpCache.bpDoc = admission.parsedBp ?? null;
  }
  if (!admission.admitted) {
    const q = admission.latestBpQ;
    if (admission.pending_questioning) {
      return {
        stage: 'S3', outcome: 'action', next: 'review --receive', evidence,
        ...(q ? {
          q_task: q.task, q_report: q.report, q_provider: q.provider_label ?? null, q_round: q.round_id,
          q_report_present: Boolean(admission.qState?.report_present),
        } : {}),
        ...(admission.reason ? { reason: admission.reason } : {}),
      };
    }
    if (admission.questioning_blocked) {
      return {
        stage: 'S3', outcome: 'action', next: 'review --prepare', evidence,
        questioning_blocked: true,
        ...(q ? { failed_report: q.report, q_merged: q.received?.merged_path ?? null, q_round: q.round_id } : {}),
        ...(admission.reason ? { reason: admission.reason } : {}),
      };
    }
    if (admission.projection_status && admission.projection_status !== 'current') {
      return { stage: 'S3', outcome: 'action', next: 'review --admit', evidence, ...(q ? { q_round: q.round_id } : {}), reason: admission.reason, ...(admission.rebuild_command ? { rebuild_command: admission.rebuild_command } : {}) };
    }
    if (admission.pending_admit) {
      return { stage: 'S3', outcome: 'action', next: 'review --admit', evidence, ...(q ? { q_round: q.round_id, q_task: q.task, q_report: q.report } : {}), ...(admission.reason ? { reason: admission.reason } : {}), ...(admission.rebuild_command ? { rebuild_command: admission.rebuild_command } : {}) };
    }
    return { stage: 'S3', outcome: 'action', next: fs.existsSync(paths.blueprintPath) ? 'review --prepare' : 'next', evidence, ...(q ? { q_round: q.round_id } : {}), ...(admission.reason ? { reason: admission.reason } : {}), ...(admission.rebuild_command ? { rebuild_command: admission.rebuild_command } : {}) };
  }
  const { curStorySha, identity, rev, regCurrent } = inspectStoryQualificationReadOnly(paths, state, { bpSha, projSha, bpDoc: admission.parsedBp, admission });
  if (!regCurrent) {
    if (!fs.existsSync(paths.storyPath)) return { stage: 'S4', outcome: 'action', next: 'project', evidence };
    const storyComplete = typeof opts?.isStoryComplete === 'function'
      ? opts.isStoryComplete(paths)
      : !/<!--\s*待写/.test(fs.readFileSync(paths.storyPath, 'utf8'));
    if (!storyComplete) return { stage: 'S4', outcome: 'action', next: 'check', evidence };
    if (rev?.pending_story_review) {
      return {
        stage: 'S4',
        outcome: 'action',
        next: 'review --receive',
        evidence,
        reason: `存在待收件的最新 Story 独立审查任务 ${rev.pending_story_review.task}，须先执行 review --receive，不得沿用旧通过结论`,
      };
    }
    if (rev?.failed_story_review) {
      const failSr = rev.failed_story_review;
      return {
        stage: 'S4',
        outcome: 'action',
        next: 'check',
        edit_target: 'AR/story.md',
        evidence,
        failed_report: failSr.report,
        reason: `当前版 Story 独立审查未通过（r${failSr.round_id}，blocker=${failSr.blocker_count}，报告 ${failSr.report}）；请按报告修订 AR/story.md（若属蓝图设计事实错误，按 story-write.md 交回设计负责方）后执行 project 与 check（若确需不改稿重审同版，请显式执行 review --prepare --new）`,
      };
    }
    if (rev?.pending_figures?.length) {
      const needFig = rev.pending_figures[0];
      const pendingFig = rev.pending_figure_reviews?.[needFig];
      if (pendingFig) {
        return {
          stage: 'S4',
          outcome: 'action',
          next: 'review --receive',
          evidence,
          reason: `单图 ${needFig} 存在待收件独立复核任务 ${pendingFig.task}，须先执行 review --receive`,
        };
      }
      const failFig = rev.failed_figure_reviews?.[needFig];
      if (failFig) {
        const figCheck = identity?.figureAssets?.[needFig]?.check;
        const svgDiags = figCheck && !figCheck.ok ? (figCheck.issues ?? []) : [];
        return {
          stage: 'S4',
          outcome: 'action',
          next: 'next',
          edit_target: `AR/figures/${needFig}.svg`,
          figure_id: needFig,
          evidence,
          failed_report: failFig.report,
          ...(svgDiags.length ? { svg_diagnostics: svgDiags } : {}),
          reason: `单图 ${needFig} 独立复核未通过（r${failFig.round_id}，blocker=${failFig.blocker_count}，报告 ${failFig.report}）；请先修订 AR/figures/${needFig}.svg（若图义有误回 AR/story.md 改 Mermaid 并 project）${svgDiags.length ? `，并先修复 SVG 结构检查问题：${svgDiags.join('；')}` : ''}；改好后运行 next 推进重派（若确需原图重审，请显式加 --new）`,
        };
      }
      return {
        stage: 'S4',
        outcome: 'action',
        next: identity?.figureAssets?.[needFig]?.present ? `review --prepare --figure ${needFig}` : `make-svg --figure ${needFig}`,
        evidence,
      };
    }
    return { stage: 'S4', outcome: 'action', next: rev?.deliverable ? 'publish --register' : 'review --prepare', evidence };
  }
  if (pq?.id && pq?.basis && pq.stage === 'S5') {
    return {
      stage: 'S5', outcome: 'wait', kind: 'human_question', question: pq.id, basis: pq.basis,
      ...(pq.question ? { prompt: pq.question } : {}),
      ...(Array.isArray(pq.conflicts) ? { conflicts: pq.conflicts } : {}),
      ...(Array.isArray(pq.options) ? { options: pq.options } : {}), next: 'decide', evidence,
    };
  }
  const target = state.delivery?.target;
  if (!target) return { stage: 'S5', outcome: 'action', next: 'decide', evidence };
  if (target === 'restored') return { stage: 'S5', outcome: 'action', next: 'publish --archive', evidence };
  if (target === 'pause' || (target === 'submit' && state.delivery?.completed_at && state.delivery?.story_sha256 === curStorySha)) {
    return { stage: 'S5', outcome: 'complete', next: 'done', evidence };
  }
  if (target === 'submit') return { stage: 'S5', outcome: 'action', next: 'publish --archive', evidence };
  if (['design_handoff', 'spec_plan', 'full_impl', 'implement'].includes(target)) {
    return { stage: 'S6', outcome: 'action', next: 'next', delivery_target: target, evidence };
  }
  return { stage: 'S6', outcome: 'action', next: 'next', delivery_target: target, evidence };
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
    ...(d.failed_report ? { failed_report: d.failed_report } : {}),
    ...(d.edit_target ? { edit_target: d.edit_target } : {}),
    ...(d.figure_id ? { figure_id: d.figure_id } : {}),
    ...(d.svg_diagnostics ? { svg_diagnostics: d.svg_diagnostics } : {}),
    ...(d.q_task ? { q_task: d.q_task, q_report: d.q_report, q_provider: d.q_provider } : {}),
    ...(d.q_round !== undefined ? { q_round: d.q_round } : {}),
    ...(d.q_report_present !== undefined ? { q_report_present: d.q_report_present } : {}),
    ...(d.questioning_blocked ? { questioning_blocked: true } : {}),
    ...(d.q_merged ? { q_merged: d.q_merged } : {}),
    ...(d.rebuild_command ? { rebuild_command: d.rebuild_command } : {}),
  };
}

const renderCard = (goal, inputs, outputs, exempt, cmd) =>
  ['当前阶段与唯一目标', goal, '', '必读输入', ...inputs, '', '产出与硬条件', ...outputs, '', '合法豁免', exempt, '', '完成后的命令', cmd].join('\n') + '\n';

function buildTaskCard(paths, s, bpCache = null) {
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
      ['把四字段 JSON（`{"id":"<question>","basis":"<basis>","choice":"<选项key>","reply":"<用户逐字原话>"}`）写入 input JSON，禁止模型代答或推测。'], '需补充材料时先放进 inbox/ 并重跑 import，不强行确认。',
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
        [`按用户真实答复将四字段 JSON（\`{"id":"${s.question}","basis":"${s.basis}","choice":"overwrite|abort","reply":"<用户逐字原话>"}\`）写入 input JSON 运行 decide；选 overwrite 后再跑 \`${nextFollow}\`。`],
        '禁止模型代答或未经确认覆盖远端已有方案/评审稿。',
        `${cli} decide --feature ${id} --input ${paths.featureRel}/AR/story-src/answer-input.json`);
    }
    const opts = Array.isArray(s.options) && s.options.length
      ? s.options
      : contractDeliveryOptions(paths.source).map(o => ({ key: o.id, label: `${o.label}：${o.desc}` }));
    const keysLine = opts.map(o => o.key).join(' / ');
    const optDetails = opts.map(o => `${o.key}=${o.label}`).join('；');
    return renderCard(`S5，等待用户确认 ${id} 的当前交付去向（${keysLine}）。`,
      [`${paths.stateRel} 提问（question=${s.question}，basis=${s.basis}）`, `可选去向：${optDetails}`],
      [`按用户真实回答将四字段 JSON（\`{"id":"${s.question}","basis":"${s.basis}","choice":"<选项key>","reply":"<用户逐字原话>"}\`）写入 input JSON 运行 decide，禁止模型代答。`],
      `仅允许选择本次实际给出的选项之一（${keysLine}）。`,
      `${cli} decide --feature ${id} --input ${paths.featureRel}/AR/story-src/answer-input.json`);
  }
  if (s.stage === 'S2' && s.next === 'import --scope') {
    return renderCard(`S2，为系统单 ${id} 生成蓝图来源物化信封。`, [`${paths.materialsRel}（当前材料已确认）`, `${paths.extensionDir}/devops/base/skills/story/rules/inbox_import.md`],
      [`准备条目数组 JSON 并执行原生来源校验，写出 ${paths.featureRel}/blueprint/requirement-source-materialization.json。`],
      '按本轮采用的系统/补充来源定位需求条目。', `${cli} import --feature ${id} --scope ${paths.featureRel}/AR/story-src/scope-items.json --component <组件标识>`);
  }
  if (s.stage === 'S2') {
    return renderCard(`S2，完成 ${id} 读会/取材定界、材料确认与蓝图来源物化。`, [`${paths.materialsRel} 及阅读稿；有会议读 phases/meeting-read.md`, `${paths.extensionDir}/devops/base/skills/story/rules/inbox_import.md`],
      ['材料确认入 state.json，系统/蓝图条目按原生校验生成来源物化。'], '无会议材料跳过读会；已确认同基线材料直接复用。', `${cli} next --feature ${id}`);
  }
  if (s.stage === 'S3') {
    const cmdS3 = s.rebuild_command ? s.rebuild_command
      : s.next === 'review --receive'
        ? `${cli} review --feature ${id} --target blueprint --receive --task ${s.q_task || '<任务md路径>'} --provider ${s.q_provider || '<本轮独立提供者>'} --completion '<HOST_COMPLETION_JSON>' --receipt '<RAW_RECEIPT_JSON>'`
        : (['review --prepare', 'review --admit'].includes(s.next) ? `${cli} ${s.next} --feature ${id}` : `${cli} next --feature ${id}`);
    const s3Inputs = s.next === 'review --receive'
      ? [
        ...(s.q_task ? [`待收质询任务：${s.q_task}（报告：${s.q_report}，盘面报告：${s.q_report_present ? '已落盘待核' : '尚未写入'}，provider：${s.q_provider || '<本轮独立提供者>'}）`] : []),
        `${paths.extensionDir}/devops/base/hooks/blueprint/reviewer.md（独审四态与质询规程）`,
        `${paths.materialsRel} 采用版本与有效人答`,
      ]
      : s.next === 'review --admit'
        ? [
          ...(s.q_task ? [`已通过质询任务：${s.q_task}（报告：${s.q_report}）`] : []),
          `${paths.featureRel}/blueprint/component-blueprint.yaml（与 r${s.q_round ?? '?'} 已收候选一致）`,
        ]
        : s.questioning_blocked
          ? [
            ...(s.failed_report ? [`上轮质询报告：${s.failed_report}`] : []),
            ...(s.q_merged ? [`上轮累计质询结论：${s.q_merged}`] : []),
            `${paths.extensionDir}/devops/base/hooks/blueprint/author.md`,
            `${paths.extensionDir}/devops/base/hooks/blueprint/reviewer.md（独审四态与质询规程）`,
            `${paths.materialsRel} 采用版本与有效人答`,
          ]
          : [
            `原生 /component-design 入口（知识取材命令：\`node ${paths.extensionDir}/devops/base/hooks/shared/knowledge-task.mjs --project-root . --blueprint ${id} --action discovery --audience author\` 与 \`--action design --audience author\`）`,
            `${paths.extensionDir}/devops/base/hooks/blueprint/author.md`,
            `${paths.extensionDir}/devops/base/hooks/blueprint/reviewer.md（独审四态与质询规程）`,
            `${paths.materialsRel} 采用版本与有效人答`,
          ];
    const s3Outputs = s.next === 'review --receive'
      ? ['当前已有待收蓝图质询任务（禁止重复派发）；确认已派不再重派，确认未派才按原任务派一次，状态不明先核宿主本次调用；文件出现不等于已终止，无文件也不代表未派；收到真实终止与回执后执行下面的接收命令（含 blocker 也要先 `review --receive`，随后按结果修订或 `--admit`）；仅确已撤回且无合法可收报告（或前件已损坏）时才用 `review --target blueprint --prepare --new --task <p> --completion <j> --reason <说明>` 保留原件替代失效轮。']
      : s.next === 'review --admit'
        ? ['工作稿与已通过零阻断的质询候选一致，直接执行正式准入刷新正式蓝图与投影（不重派、不重收）。']
        : [`生成 ${paths.featureRel}/blueprint/component-blueprint.yaml（写操作四态：明确成功/明确拒绝/部分副作用/结果未知），经 review --prepare/--receive/--admit 独立质询并准入刷新投影（修订轮默认沿上次已收回复按受影响范围复派）。`];
    return renderCard(s.reason ? `S3，${s.reason}`
      : s.next === 'review --admit' ? `S3，本轮蓝图质询已通过且无阻断，执行正式准入并刷新投影。`
        : `S3，完成 ${id} 同根组件蓝图设计、独立质询与准入。`,
    s3Inputs,
    s3Outputs,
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
    if (s.figure_id && s.edit_target === `AR/figures/${s.figure_id}.svg`) {
      const fid = s.figure_id;
      const svgDiags = Array.isArray(s.svg_diagnostics) ? s.svg_diagnostics : [];
      return renderCard(
        `S4，${s.reason || `单图 ${fid} 独立复核未通过，请先按复核报告修订 ${paths.featureRel}/AR/figures/${fid}.svg`}`,
        [s.failed_report || `${paths.featureRel}/AR/story-src/reviews/`, `${paths.featureRel}/AR/figures/${fid}.svg`, `${paths.featureRel}/AR/story-src/figures/${fid}.mmd`, `${paths.featureRel}/AR/story.md`, `${paths.extensionDir}/devops/base/skills/story/reference/svg.md`, bpCanonical],
        [
          ...(svgDiags.length ? [`当前 SVG 结构诊断未通过（请一并修复）：${svgDiags.join('；')}`] : []),
          `依据未通过复核报告修订 ${paths.featureRel}/AR/figures/${fid}.svg 并通过 \`docx-svg.py --check-svg\`；若图义有误回 ${paths.featureRel}/AR/story.md 改正式 Mermaid 并 \`project\`，改好后由 \`next\` 推进重派。`,
        ],
        `仅当未改图而确有理由复查同版资产时，显式运行 \`${cli} review --prepare --figure ${fid} --new --creator <制作者或会话标识> --feature ${id}\`。`,
        `${cli} next --feature ${id}`,
      );
    }
    const stForCard = readJsonSafe(paths.statePath).data;
    const summary = summarizeAuthoringInputs(paths, stForCard, bpCache?.bpDoc ?? null, bpCache?.designRead ?? null);
    if (s.edit_target === 'AR/story.md') {
      return renderCard(
        `S4，${s.reason || `${id} 当前版 Story 独立审查未通过，请先按报告修订正文`}`,
        [s.failed_report || `${paths.featureRel}/AR/story-src/reviews/`, `${paths.featureRel}/AR/story.md`, `${paths.extensionDir}/devops/base/skills/story/phases/story-write.md`, bpCanonical, `${paths.featureRel}/blueprint/component-blueprint.review.md（同版蓝图）`, ...summary.cardLines],
        [`逐条处理未通过报告的阻断与开放发现，修订 ${paths.featureRel}/AR/story.md 并通过 \`project\` 与 \`check\`（若发现蓝图设计事实有误，按 \`story-write.md\` 交回设计负责方）；改稿后 \`next\` 将清除旧阻断路由至 \`review --prepare\`。`],
        `仅当未改稿而确有理由重审同版正文时，显式运行 \`${cli} review --prepare --new --feature ${id}\`。`,
        `${cli} check --feature ${id}`,
      );
    }
    const nextCmd = s.next.startsWith('review --prepare --figure ')
      ? `${cli} ${s.next} --creator <制作者或会话标识> --feature ${id}`
      : s.next === 'review --receive'
        ? `${cli} review --receive --task <任务md路径> --completion <json> --receipt <json> --feature ${id}`
        : `${cli} ${s.next} --feature ${id}`;
    const goal = s.next === 'project' ? `S4，在已准入蓝图上先生成 ${id} 十章骨架。`
      : s.next === 'check' ? `S4，直接在 ${paths.featureRel}/AR/story.md 完成全部十章并过正式 check。`
        : s.next === 'review --receive' && s.reason ? `S4，${s.reason}`
          : s.next.startsWith('review --prepare --figure ') ? `S4，${id} 的增强 SVG 已就绪，请传入真实制作者身份派发独立单图复核。`
            : `S4，完成 ${id} 独立审查与正式登记。`;
    return renderCard(goal,
      [`${paths.extensionDir}/devops/base/skills/story/phases/story-write.md`, `${paths.extensionDir}/devops/base/skills/story/contracts/story-chapters.json（十章读者问题）`, bpCanonical, `${paths.featureRel}/blueprint/component-blueprint.review.md（同版蓝图）`, ...summary.cardLines],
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
function buildS6TaskCard(paths, s, bpCache = null) {
  const cli = paths.cliCommand, id = paths.feature;
  const stForCard = readJsonSafe(paths.statePath).data ?? {};
  const target = stForCard.delivery?.target || s.delivery_target || '';
  const bpId = stForCard.blueprint?.blueprint_id || id;
  let bpRead = bpCache?.designRead && bpCache.designRead.blueprint_ref?.blueprint_id === bpId ? bpCache.designRead : null;
  if (!bpRead) {
    try { bpRead = readBlueprint(paths.root, bpId, 'delivery'); } catch { bpRead = null; }
  }
  let prepEntry = null;
  try {
    prepEntry = loadNative(paths.root).module('scripts/utils/change-unit-design-preparation.ts').evaluateDesignPreparationEntry(paths.root, bpId);
  } catch { prepEntry = null; }
  const units = Array.isArray(bpRead?.units) ? bpRead.units : [];
  const cuLines = units.length
    ? units.map(u => `- ${u.feature_id}（目录：${u.path || '待建'}）`)
    : ['- 当前蓝图暂无已接受活动 CU（0 CU）'];
  const optMeta = contractDeliveryOptions(paths.source).find(o => o.id === target);
  const storyRel = `${paths.featureRel}/AR/story.md`;
  const reqOriginRel = fs.existsSync(paths.storyPath) ? storyRel : '<requirement-file>';

  if (target === 'design_handoff') {
    const pendingPrep = prepEntry && prepEntry.canEnter === false;
    return renderCard(
      `S6（design_handoff），为 ${id} 核对设计交接与活动 CU 准备状态（仅交接，不进入阶段创作）。`,
      [`${paths.featureRel}/blueprint/component-blueprint.yaml（已准入蓝图）`, ...cuLines],
      [
        pendingPrep
          ? `原生设计准备门反馈：${(prepEntry.reasons ?? []).join('；') || '待接受 CU 候选'}；请先经 \`check:change-unit --readiness\` / \`--accept-candidates\` 完成接收。`
          : (units.length ? '当前活动 CU 已就绪；止于设计交接终点，不启动 spec/plan/coding 创作。' : '当前无活动 CU，只报真实设计交接结果，不自动开跑阶段。'),
      ],
      'design_handoff 止于设计交接，禁止进入阶段正文或编码。',
      pendingPrep
        ? `npm run check:change-unit -- --project-root ${paths.root} --blueprint ${bpId} --readiness --json`
        : `${cli} status --feature ${id} --json`,
    );
  }

  const probePhase = target === 'spec_plan' ? 'plan' : 'spec';
  const cuStates = units.map(u => {
    try { return { unit: u, resolved: readFeature(paths.root, u.feature_id, probePhase) }; } catch { return { unit: u, resolved: null }; }
  });

  if (target === 'spec_plan') {
    const first = cuStates[0] ?? null;
    const cuFid = first ? first.unit.feature_id : '<cuFID>';
    const fRes = first?.resolved;
    const frozen = fRes?.scope === 'frozen';
    const nextCmd = !units.length
      ? `npm run check:change-unit -- --project-root ${paths.root} --blueprint ${bpId} --readiness --json`
      : frozen
        ? (fRes.scope_owner === 'run'
          ? `${cli} status --feature ${id} --json`
          : `npx ts-node scripts/harness-runner.ts --phase plan --feature ${cuFid}`)
        : `${cli} dispatch --feature ${cuFid} --phase plan --story-feature ${id}`;
    return renderCard(
      `S6（spec_plan），沿用已准入设计为 ${id} 补齐可交开发的方案（phases=["plan"]，expected_results=[]，不开启编码）。`,
      [
        `${cli} dispatch --feature <cuFID> --phase plan --story-feature ${id}（唯一制备入口，--phase <phase>）`,
        `${paths.extensionDir}/devops/base/hooks/shared/knowledge-task.mjs（裸原生 CU 只读 --read-obligations）`,
        ...cuLines,
      ],
      [
        !units.length
          ? '当前无已接受活动 CU：先查 `check:change-unit --readiness`；零 CU 或缺验收时退回设计/验收负责方，不强行补造双稿。'
          : frozen
            ? `CU \`${cuFid}\` 范围已冻结（owner=${fRes.scope_owner ?? 'feature'}，phase_chain=${JSON.stringify(fRes.phase_chain ?? [])}，required_outputs=${JSON.stringify(fRes.required_outputs ?? [])}）；按已有原生 disposition/NEXT 完成 \`plan\` 后交可消费的契约、验收、用例与责任位置。`
            : `先 run \`${cli} dispatch --feature ${cuFid} --phase plan --story-feature ${id}\` 制备短请求与义务卡；再在 \`framework/harness\` 执行公开准备 \`npx ts-node scripts/goal-mode-entry.ts --prepare-scope --completion-target request --requested-phases plan --requested-results plan --feature ${cuFid} --requirement-file ${reqOriginRel}\`（\`plan\` 为阶段 ID，非文件名；再经 \`--freeze-scope\` 与 \`harness-runner.ts --phase plan\` 收口，不进入 coding）。`,
      ],
      '无 CU 或原生缺验收/范围被拒时停在交回；只交结构化有效结果时无需伪造 Plan Markdown。',
      nextCmd,
    );
  }

  const ceilingDesc = optMeta?.phases?.length ? optMeta.phases.join(' → ') : '按原生授权范围';
  const legacyNote = target === 'implement'
    ? '历史 `implement` 选项仅沿既有已授原生范围继续，不自动扩成编码、两份正文或新授权。'
    : `能力上限 ${ceilingDesc}（以原生 requested_phases / requested_results 为准，不把上限当成无条件全跑）。`;
  const firstFid = cuStates[0]?.unit?.feature_id ?? '<cuFID>';
  return renderCard(`S6，按授权为 ${id} 活动 CU 制备短请求、阶段义务卡并推进原生闭环。`,
    [`${cli} dispatch --feature <cuFID> --phase <phase> --story-feature ${id}（唯一派发入口）`,
      `${paths.extensionDir}/devops/base/hooks/shared/knowledge-task.mjs（裸原生 CU 只读 --read-obligations）`,
      '<cu>/cu-requirement.md（<=3000 B）与 <cu>/context/cu-obligations-<phase>.md（<=4096 B/块）',
      ...cuLines],
    [legacyNote,
      '经 check:change-unit 确认就绪 CU 并按原生 requested_phases / requested_results 定首派 `--phase <phase>`；',
      '再跑 goal-mode-entry.ts --prepare-scope、--freeze-scope、harness-runner.ts --phase <phase>、按需 --execute-verifier 与 --sync-closure。'],
    '无 CU 时停在设计交接；同源可复用阶段跳过；原生拒绝按实际原因交回。',
    `${cli} dispatch --feature ${firstFid} --phase <phase> --story-feature ${id}`);
}

  if (s.stage === 'S6') return buildS6TaskCard(paths, s, bpCache);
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
  const bpCache = { designRead: null, bpDoc: null };
  const status = readStatus(paths.root, paths.feature, { ...opts, _bpCache: bpCache });
  return status.ok ? { ...status, initialized, card: buildTaskCard(paths, status, bpCache) } : status;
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
