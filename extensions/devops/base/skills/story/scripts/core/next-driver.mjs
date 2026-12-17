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
import {
  checkComponentClosureReadOnly, compareOwnerRequest, currentDisposition, cuProgression, inspectCompletedCuCarrier,
  inspectScopeCandidate, loadNative, phaseActionState, phaseEvidence,
  readBlueprint, readFeature, verifyCuDeliverables, verifyReusedScope,
} from '../../../../hooks/shared/framework-access.mjs';
import { inspectStoryQualificationReadOnly, isAdmittedBlueprintCurrentOrEquivalent, storyReceiveCommand, summarizeAuthoringInputs } from './review.mjs';
import { evaluateMaterialReadiness } from './materials.mjs';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const INBOX_README_TEMPLATE = path.join(path.resolve(__dirname, '..', '..'), 'templates', 'inbox-readme.md');
const VALID_FEATURE_RE = /^[A-Za-z0-9][A-Za-z0-9._:-]*$/;
const S6_ROUTING_SENTENCE = '/story init 发起本单开发。登记后按真实依赖继续施工、验证与收尾。已有请求或运行时，先取当前持有者的下一动作。影响业务结果的歧义或缺少实际许可时，向有权人澄清。';
const S6_DECIDE_GUIDANCE = '先从本单目的和验收确定这次实际工作与应交结果。点名的稿件逐件传入，用户可见影响按真实依据提交。已有运行先续原任务。';
export const LAUNCH_PIN_FLAGS = [
  '--frontend-request-file', '--frontend-session-id', '--frontend-request-id',
  '--adapter-model', '--adapter-provider', '--adapter-reasoning', '--adapter-model-config',
  '--session-ref',
];

function quoteCliToken(value) {
  const s = String(value ?? '');
  return /^[A-Za-z0-9_./:@+-]+$/.test(s) ? s : JSON.stringify(s);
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
  return evaluateMaterialReadiness(paths, state, matData);
}

export function reviewAnswersSubset(state) {
  return (Array.isArray(state?.answers) ? state.answers : []).filter(
    a => a?.stage !== 'S5' && a?.stage !== 'update' && !String(a?.id ?? '').startsWith('update-materials-')
      && a?.id !== 'archive-overwrite' && a?.id !== 'restore-overwrite',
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
  const pqBase = state?.pending_question;
  if (pqBase?.id && (pqBase.id.startsWith('update-base-') || pqBase.kind === 'base_confirmation') && pqBase.round_id === round.id) {
    return {
      stage: 'update', outcome: 'wait', kind: 'human_question', question: pqBase.id, basis: pqBase.basis,
      ...(pqBase.question ? { prompt: pqBase.question } : {}),
      ...(Array.isArray(pqBase.options) ? { options: pqBase.options } : {}),
      ...(Array.isArray(pqBase.candidates) ? { candidates: pqBase.candidates } : {}),
      update_round: round, next: 'decide', evidence,
    };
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

function inspectParentInitialDesignRun(paths, opts = {}) {
  try {
    const native = loadNative(paths.root);
    const { findInitialDesignRun, projectInitialDesignDelivery } = native.module('scripts/utils/initial-design-delivery.ts');
    const { isRepeatedRequirement, resolveRequirementInput } = native.module('scripts/utils/goal-manifest.ts');
    // R6.3 Rev16: 先按现有父单持有者定位 run（不以新需求过滤掉既有父单 run A），再对照显式需求/来源判断是否异源
    const manifest = findInitialDesignRun({
      projectRoot: native.root,
      feature: paths.feature,
      ...(opts.runId ? { runId: opts.runId } : {}),
    });
    if (!manifest) return { found: false, manifest: null, projection: null, error: null };
    const projection = projectInitialDesignDelivery({
      projectRoot: native.root,
      frameworkRoot: native.frameworkRoot,
      manifest,
    });
    let requirementMismatch = false;
    const mismatchReasons = [];
    if (opts.requirement || opts.requirementFile) {
      let resolvedReq = opts.requirement || undefined;
      let resolvedSources = [];
      let resolveErr = null;
      if (!resolvedReq && opts.requirementFile) {
        try {
          const inp = resolveRequirementInput({ projectRoot: native.root, requirementFile: opts.requirementFile });
          resolvedReq = inp.text;
          resolvedSources = Array.isArray(inp.sources) ? inp.sources : [];
        } catch (e) {
          resolveErr = String(e?.message ?? e);
        }
      }
      if (resolveErr) {
        requirementMismatch = true;
        mismatchReasons.push(`传入的来源文件 ${opts.requirementFile} 读取失败：${resolveErr}`);
      } else {
        if (resolvedReq && manifest.requirement && !isRepeatedRequirement(manifest.requirement, resolvedReq)) {
          requirementMismatch = true;
          mismatchReasons.push(`传入的需求正文与父单整单运行 ${manifest.run_id} 绑定的原需求不一致`);
        }
        const boundSourceFiles = Array.isArray(manifest.requirement_source_files) ? manifest.requirement_source_files : [];
        if (opts.requirementFile && boundSourceFiles.length) {
          const normP = p => path.relative(native.root, path.isAbsolute(p) ? p : path.resolve(native.root, p)).split(path.sep).join('/');
          const boundSet = new Set(boundSourceFiles.map(normP));
          const reqNorm = normP(opts.requirementFile);
          const srcNorms = resolvedSources.map(normP);
          if (!boundSet.has(reqNorm) && !srcNorms.some(s => boundSet.has(s))) {
            requirementMismatch = true;
            mismatchReasons.push(`传入的来源文件 ${reqNorm} 不在父单整单运行 ${manifest.run_id} 已绑定来源中（${[...boundSet].join('、')}）`);
          }
        } else if (opts.requirementFile && !boundSourceFiles.length && manifest.requirement) {
          requirementMismatch = true;
          mismatchReasons.push(`父单整单运行 ${manifest.run_id} 绑定的是内联需求（无 requirement_source_files），与显式来源文件 ${opts.requirementFile} 不一致`);
        } else if (opts.requirement && boundSourceFiles.length) {
          requirementMismatch = true;
          mismatchReasons.push(`父单整单运行 ${manifest.run_id} 已绑定来源文件（${boundSourceFiles.join('、')}），与显式内联需求来源不一致`);
        }
      }
    }
    const candChk = opts.candidateCheck ?? {};
    const explicitUx = Array.isArray(candChk.uxPaths) ? candChk.uxPaths.map(s => String(s ?? '').trim()).filter(Boolean) : [];
    if (explicitUx.length) {
      const normP = p => path.posix.normalize(path.relative(native.root, path.isAbsolute(p) ? p : path.resolve(native.root, p)).replace(/\\/g, '/'));
      const boundSet = new Set((manifest.requirement_source_files ?? []).map(normP));
      const reqBody = String(manifest.requirement ?? '');
      const unmatched = explicitUx.filter(rawUx => {
        const uxNorm = normP(rawUx);
        return !boundSet.has(uxNorm) && !reqBody.includes(uxNorm) && !reqBody.includes(rawUx.replace(/\\/g, '/'));
      });
      if (unmatched.length) {
        requirementMismatch = true;
        mismatchReasons.push(`显式 --ux（${unmatched.join('、')}）不在父单整单运行 ${manifest.run_id} 已绑定来源中`);
      }
    }
    const initDesign = manifest.initial_design ?? null;
    if (candChk.completionTarget && initDesign?.completion_target && candChk.completionTarget !== initDesign.completion_target) {
      requirementMismatch = true;
      mismatchReasons.push(`显式 --completion-target（${candChk.completionTarget}）与父单整单运行 ${manifest.run_id} 目标（${initDesign.completion_target}）不一致`);
    }
    if (Array.isArray(candChk.expectedPhases) && candChk.expectedPhases.length) {
      if (Array.isArray(initDesign?.requested_phases)) {
        const exp = [...new Set(candChk.expectedPhases.map(String))];
        const act = [...new Set(initDesign.requested_phases.map(String))];
        if (exp.length !== act.length || exp.some(x => !act.includes(x))) {
          requirementMismatch = true;
          mismatchReasons.push(`显式 --requested-phases（${exp.join(',')}）与父单整单运行 ${manifest.run_id} 原请求阶段（${act.join(',')}）不一致`);
        }
      } else {
        requirementMismatch = true;
        mismatchReasons.push(`父单整单运行 ${manifest.run_id} 未记录可核的 requested_phases，无法核实显式阶段变化`);
      }
    }
    if (Array.isArray(candChk.expectedResults) && candChk.expectedResults.length) {
      if (Array.isArray(initDesign?.requested_results)) {
        const exp = [...new Set(candChk.expectedResults.map(String))];
        const act = [...new Set(initDesign.requested_results.map(String))];
        if (exp.length !== act.length || exp.some(x => !act.includes(x))) {
          requirementMismatch = true;
          mismatchReasons.push(`显式 --requested-results（${exp.join(',')}）与父单整单运行 ${manifest.run_id} 原请求结果（${act.join(',')}）不一致`);
        }
      } else {
        requirementMismatch = true;
        mismatchReasons.push(`父单整单运行 ${manifest.run_id} 未记录可核的 requested_results，无法核实显式结果变化`);
      }
    }
    if (candChk.impactBehaviorChange !== null && candChk.impactBehaviorChange !== undefined) {
      requirementMismatch = true;
      mismatchReasons.push(`父单整单运行 ${manifest.run_id} 未承载可核的 CU 影响判断，显式 --impact-behavior-change=${Boolean(candChk.impactBehaviorChange)} 须交回父单持有者核实或修订`);
    }
    return {
      found: true, manifest, projection,
      requirement_mismatch: requirementMismatch,
      mismatch_reasons: mismatchReasons,
      error: null,
    };
  } catch (e) {
    return { found: false, manifest: null, projection: null, error: String(e?.message ?? e) };
  }
}

function formatParentRunCommands(feature, parentRun) {
  const m = parentRun.manifest;
  const adapter = String(m?.adapter ?? '').trim();
  const nextCmd = adapter
    ? `npx ts-node --transpile-only --project framework/harness/tsconfig.json framework/harness/scripts/goal-mode-entry.ts --project-root . --run-mode attended --feature ${feature} --run-id ${m.run_id} --adapter ${quoteCliToken(adapter)} --next`
    : null;
  const statusCmd = `npx ts-node --transpile-only --project framework/harness/tsconfig.json framework/harness/scripts/goal-status.ts --project-root . --feature ${feature} --run-id ${m.run_id}`;
  return {
    run_id: m.run_id,
    adapter: adapter || null,
    parent_run: { feature, run_id: m.run_id, adapter: adapter || null, projection: parentRun.projection },
    next_public_command: nextCmd,
    status_command: statusCmd,
  };
}

function buildUnitBrief(root, bpId, u, bpRead) {
  try {
    const native = loadNative(root);
    const { loadCanonicalChangeUnit } = native.module('scripts/utils/change-unit-path.ts');
    const { selectBlueprintSkillContent } = native.module('scripts/utils/blueprint-skill-projection.ts');
    const unit = loadCanonicalChangeUnit(native.root, bpId, u.change_unit_id).changeUnit;
    const bp = bpRead?.blueprint ?? null;
    const bundle = bp ? selectBlueprintSkillContent(bp, unit) : null;
    const selAcc = (bundle?.selected ?? []).map(s => s?.target?.acceptance).filter(Boolean);
    const acIds = [...new Set([
      ...(bundle?.acceptance?.criteria ?? []),
      ...(bundle?.acceptance?.boundaries ?? []),
      ...selAcc.flatMap(a => [...(a?.criteria ?? []), ...(a?.boundaries ?? [])]),
    ].map(x => x?.id).filter(Boolean))];
    const bpNonGoals = Array.isArray(bp?.review_summary?.non_goals)
      ? bp.review_summary.non_goals.map(g => String(g ?? '').replace(/\s+/g, ' ').trim()).filter(Boolean)
      : [];
    return {
      change_unit_id: u.change_unit_id,
      feature_id: u.feature_id,
      purpose: unit?.purpose ?? '',
      non_goals: bpNonGoals,
      touches: (unit?.touches ?? []).map(t => ({
        owner: t?.owner ?? null,
        write_refs: Array.isArray(t?.write_refs) ? t.write_refs : [],
        design_ref: t?.design_ref?.target ? `${t.design_ref.target.kind}:${t.design_ref.target.id}` : null,
      })),
      design_refs: (unit?.design_refs ?? []).map(r => (typeof r === 'string' ? r : `${r?.target?.kind}:${r?.target?.id}`)),
      acceptance_ids: acIds,
      blueprint_path: bpRead?.canonical_path ?? null,
    };
  } catch {
    return {
      change_unit_id: u.change_unit_id,
      feature_id: u.feature_id,
      purpose: '',
      non_goals: [],
      touches: [],
      design_refs: (u.design_refs ?? []).map(r => (typeof r === 'string' ? r : `${r?.target?.kind}:${r?.target?.id}`)),
      acceptance_ids: [],
      blueprint_path: bpRead?.canonical_path ?? null,
    };
  }
}

function loadRunBoundAdapter(root, feature, runId) {
  try {
    const native = loadNative(root);
    const { loadGoalManifestFromRun } = native.module('scripts/utils/goal-manifest.ts');
    const m = loadGoalManifestFromRun(native.root, runId, { feature });
    const adapter = String(m?.adapter ?? '').trim();
    return { ok: Boolean(adapter), adapter: adapter || null, manifest: m, error: adapter ? null : `run ${runId} 的 manifest 缺少 adapter 绑定` };
  } catch (e) {
    return { ok: false, adapter: null, manifest: null, error: `run ${runId} manifest 读取失败：${String(e?.message ?? e)}` };
  }
}

function collectPhaseRequiredOutputs(root, cuFid, phases, { goalRunId = null, phaseProducers = {}, cache = {}, noCache = false } = {}) {
  const out = {};
  for (const ph of phases) {
    if (cache[ph] !== undefined) {
      out[ph] = cache[ph].required_outputs ?? null;
      continue;
    }
    const prodRun = phaseProducers?.[ph] && 'run_id' in phaseProducers[ph] ? phaseProducers[ph].run_id : goalRunId;
    const pr = readFeature(root, cuFid, ph, { ...(prodRun ? { goalRunId: prodRun } : {}), ...(noCache ? { noCache: true } : {}) });
    out[ph] = Array.isArray(pr?.required_outputs) ? pr.required_outputs : null;
  }
  return out;
}

function inspectCuOwnerState(paths, bpId, u, prog, opts = {}) {
  const cuFid = u.feature_id;
  const activeRunIdByCu = opts._activeRunIdByCu ?? new Map((prog.active_runs ?? []).map(r => [r.featureId, r.runId]));
  const readyIds = opts._readyIds ?? new Set((prog.ready ?? []).map(x => x.feature_id));
  const comp = prog.completion_by_id?.[u.change_unit_id] ?? null;
  const activeRunId = activeRunIdByCu.get(cuFid) ?? null;

  let transferRunId = null;
  try {
    const native = loadNative(paths.root);
    const { readFeatureFrozenScope } = native.module('scripts/utils/feature-execution-scope.ts');
    const frozenRec = readFeatureFrozenScope(native.root, cuFid);
    const latestTransfer = Array.isArray(frozenRec?.transfers) && frozenRec.transfers.length ? frozenRec.transfers.at(-1) : null;
    if (latestTransfer?.run_id) transferRunId = String(latestTransfer.run_id);
  } catch (e) {
    return { unit: u, state: 'blocked', outcome: 'blocked', next: 'fix', owner: 'host', reason: `CU ${cuFid} 冻结转交记录不可读：${String(e?.message ?? e)}` };
  }
  if (transferRunId && activeRunId && transferRunId !== activeRunId) {
    return {
      unit: u, state: 'blocked', outcome: 'blocked', next: 'fix', owner: 'host',
      reason: `CU ${cuFid} 冻结转交指向 run ${transferRunId}，与当前活跃 run ${activeRunId} 冲突`,
    };
  }

  // 1) 原生 VALID 完成载体（已结束运行不在 active_runs 时，沿 inspectCompletionRecord 取得真实 run_id、scope 与每阶段生产者）
  if (comp?.state === 'VALID') {
    const carrier = inspectCompletedCuCarrier(paths.root, cuFid, comp);
    const completedRunId = carrier.run_id ?? activeRunId ?? transferRunId ?? null;
    const boundRun = completedRunId ? loadRunBoundAdapter(paths.root, cuFid, completedRunId) : null;
    const ownerCheck = compareOwnerRequest(paths.root, cuFid, {
      ...(opts.candidateCheck ?? {}),
      effectiveRunId: completedRunId,
      boundRun: boundRun?.ok ? boundRun : null,
      boundRequirementPath: null,
    });
    const navFields = completedRunId && boundRun?.ok ? {
      run_id: completedRunId,
      status_command: `npx ts-node --transpile-only --project framework/harness/tsconfig.json framework/harness/scripts/goal-status.ts --project-root . --feature ${cuFid} --run-id ${completedRunId}`,
      navigation_command: `npx ts-node --transpile-only --project framework/harness/tsconfig.json framework/harness/scripts/goal-mode-entry.ts --project-root . --run-mode attended --feature ${cuFid} --run-id ${completedRunId} --adapter ${quoteCliToken(boundRun.adapter)} --next`,
    } : {};
    if (ownerCheck.mismatch) {
      return {
        unit: u, completion: comp, ...navFields, state: 'blocked', outcome: 'blocked', next: 'fix',
        owner: carrier.scope_source === 'run' ? 'run' : 'feature',
        explicit_change_mismatch: true,
        ...(ownerCheck.unverifiable ? { owner_request_unverifiable: true } : {}),
        mismatch_reasons: ownerCheck.reasons,
        reason: `CU ${cuFid} 原范围已完成，但本次显式请求与已完成持有者不一致或无法核证（${ownerCheck.reasons.join('；')}），禁止静默答复已完成`,
      };
    }
    if (!carrier.ok) {
      return {
        unit: u, completion: comp, ...navFields, state: 'blocked', outcome: 'blocked', next: 'fix', owner: 'design',
        reason: `CU ${cuFid} 完成记录核验未通过：${carrier.reasons.join('；')}`,
      };
    }
    const scope = carrier.scope ?? {};
    const chain = Array.isArray(scope.phase_chain) ? scope.phase_chain : Object.keys(carrier.phase_producers);
    const reusedPhases = (Array.isArray(scope.reused_phases) ? scope.reused_phases : [])
      .map(r => (typeof r === 'string' ? r : r?.phase)).filter(Boolean);
    const reqOutputsByPhase = collectPhaseRequiredOutputs(paths.root, cuFid, chain, {
      goalRunId: completedRunId, phaseProducers: carrier.phase_producers, noCache: Boolean(opts.noCache),
    });
    const deliv = verifyCuDeliverables(paths.root, cuFid, {
      goalRunId: completedRunId ?? undefined,
      requestedResults: Array.isArray(scope.requested_results) ? scope.requested_results : [],
      completionTarget: scope.completion_target ?? 'feature',
      phaseChain: chain,
      reusedPhases,
      requiredOutputsByPhase: reqOutputsByPhase,
      phaseProducers: carrier.phase_producers,
    });
    const baseOut = {
      unit: u, completion: comp,
      resolved: { scope: 'frozen', scope_owner: carrier.scope_source ?? (completedRunId ? 'run' : 'feature'), run_id: completedRunId, completion_target: scope.completion_target ?? 'feature' },
      scope_owner: carrier.scope_source ?? (completedRunId ? 'run' : 'feature'),
      run_id: completedRunId,
      openable_artifacts: deliv.openable_artifacts,
      verified_artifacts: deliv.verified_artifacts,
      phase_closures: deliv.phase_closures,
      ...(deliv.business_results.length ? { business_results: deliv.business_results } : {}),
      ...(deliv.pending_receipt_projections.length ? { pending_receipt_projections: deliv.pending_receipt_projections } : {}),
    };
    if (deliv.ok) return { ...baseOut, state: 'satisfied', completion_target: scope.completion_target ?? 'feature' };
    return {
      ...baseOut, phase: deliv.deficits[0]?.phase ?? null, state: 'blocked', outcome: 'blocked', next: 'fix',
      owner: deliv.deficits[0]?.owner || 'design',
      deficits: deliv.deficits,
      reason: deliv.deficits.map(d => d.reason).join('；'),
    };
  }

  const effectiveRunId = activeRunId || transferRunId || undefined;
  let boundRun = null;
  if (effectiveRunId) {
    boundRun = loadRunBoundAdapter(paths.root, cuFid, effectiveRunId);
    if (!boundRun.ok) {
      return { unit: u, state: 'blocked', outcome: 'blocked', next: 'fix', owner: 'host', run_id: effectiveRunId, reason: `CU ${cuFid} ${boundRun.error}` };
    }
  }

  const probePhase = opts.explicitPhase || 'plan';
  const fRes = readFeature(paths.root, cuFid, probePhase, {
    ...(effectiveRunId ? { goalRunId: effectiveRunId } : {}),
    ...(opts.noCache ? { noCache: true } : {}),
  });
  let cuEntry = { unit: u, resolved: fRes, completion: comp, candidate: null, state: 'pending', phase: probePhase };

  if (!fRes || fRes.status === 'invalid' || fRes.status === 'stale') {
    const msg = (fRes?.issues ?? []).map(i => i?.message).filter(Boolean).join('；') || fRes?.error || fRes?.status || 'readFeature 失败';
    return { ...cuEntry, state: 'blocked', outcome: 'blocked', next: 'fix', owner: 'design', reason: `CU ${cuFid} 原生读取失败（${fRes?.status ?? 'invalid'}：${msg}）` };
  }
  const hasOwner = Boolean(fRes.scope === 'frozen' || effectiveRunId);
  const ownerCheck = hasOwner
    ? compareOwnerRequest(paths.root, cuFid, {
      ...(opts.candidateCheck ?? {}),
      effectiveRunId: effectiveRunId ?? null,
      boundRun,
      boundRequirementPath: fRes.requirement_path ?? null,
    })
    : { has_explicit_request: false, mismatch: false, unverifiable: false, reasons: [] };
  const ownerMismatchReasons = ownerCheck.reasons ?? [];
  const runNavFields = (fRes.scope_owner === 'run' || effectiveRunId) && boundRun?.ok ? {
    run_id: fRes.run_id ?? effectiveRunId ?? null,
    status_command: `npx ts-node --transpile-only --project framework/harness/tsconfig.json framework/harness/scripts/goal-status.ts --project-root . --feature ${cuFid} --run-id ${fRes.run_id ?? effectiveRunId}`,
    navigation_command: `npx ts-node --transpile-only --project framework/harness/tsconfig.json framework/harness/scripts/goal-mode-entry.ts --project-root . --run-mode attended --feature ${cuFid} --run-id ${fRes.run_id ?? effectiveRunId} --adapter ${quoteCliToken(boundRun.adapter)} --next`,
  } : {};

  if (fRes.scope === 'frozen') {
    if (ownerMismatchReasons.length) {
      return {
        ...cuEntry, ...runNavFields, state: 'blocked', outcome: 'blocked', next: 'fix',
        owner: fRes.scope_owner === 'run' ? 'run' : 'feature',
        run_id: fRes.run_id ?? effectiveRunId ?? null,
        explicit_change_mismatch: true,
        ...(ownerCheck.unverifiable ? { owner_request_unverifiable: true } : {}),
        mismatch_reasons: ownerMismatchReasons,
        reason: `CU ${cuFid} 已冻结（owner=${fRes.scope_owner ?? 'feature'}），但本次显式请求与现有冻结持有者不一致或无法核证（${ownerMismatchReasons.join('；')}），禁止静默沿用旧范围`,
      };
    }
    const chain = Array.isArray(fRes.phase_chain) ? fRes.phase_chain : [];
    const runId = fRes.run_id ?? effectiveRunId ?? null;
    const isStandaloneRequest = fRes.completion_target === 'request';
    if (!chain.length) {
      const reused = verifyReusedScope(paths.root, cuFid, { goalRunId: runId ?? undefined });
      const reusedPhases = (Array.isArray(reused.reused_phases) ? reused.reused_phases : [])
        .map(r => (typeof r === 'string' ? r : r?.phase)).filter(Boolean);
      const deliv = verifyCuDeliverables(paths.root, cuFid, {
        goalRunId: runId ?? undefined,
        requestedResults: reused.requested_results ?? fRes.requested_results ?? [],
        completionTarget: reused.completion_target ?? fRes.completion_target ?? 'request',
        phaseChain: [],
        reusedPhases,
      });
      const shared = {
        reused, openable_artifacts: deliv.openable_artifacts, verified_artifacts: deliv.verified_artifacts,
        phase_closures: deliv.phase_closures,
        ...(deliv.business_results.length ? { business_results: deliv.business_results } : {}),
        ...(deliv.pending_receipt_projections.length ? { pending_receipt_projections: deliv.pending_receipt_projections } : {}),
      };
      if (reused.complete && deliv.ok) {
        return { ...cuEntry, ...shared, state: 'satisfied', completion_target: reused.completion_target ?? fRes.completion_target ?? 'request', request_scope_only: isStandaloneRequest };
      }
      const reasons = [...(reused.complete ? [] : (reused.reasons?.length ? reused.reasons : ['作用域为空链但尚未满足原生复用义务'])), ...deliv.deficits.map(d => d.reason)];
      return { ...cuEntry, ...shared, phase: deliv.deficits[0]?.phase ?? null, state: 'blocked', outcome: 'blocked', next: 'fix', owner: deliv.deficits[0]?.owner || 'design', deficits: deliv.deficits, reason: reasons.join('；') };
    }
    // 有活跃 run 时直接交还原生 goal-mode-entry --next，不再由本地二次排阶段
    if (fRes.scope_owner === 'run' || runId) {
      const runInfo = boundRun ?? loadRunBoundAdapter(paths.root, cuFid, runId);
      if (!runInfo.ok) {
        return { ...cuEntry, state: 'blocked', outcome: 'blocked', next: 'fix', owner: 'host', run_id: runId, reason: `CU ${cuFid} ${runInfo.error}` };
      }
      return {
        ...cuEntry, phase: opts.explicitPhase && chain.includes(opts.explicitPhase) ? opts.explicitPhase : chain[0],
        state: 'action', outcome: 'action', next: 'goal-mode-entry --next',
        scope_owner: 'run', run_id: runId, adapter: runInfo.adapter,
        next_public_command: `npx ts-node --transpile-only --project framework/harness/tsconfig.json framework/harness/scripts/goal-mode-entry.ts --project-root . --run-mode attended --feature ${cuFid} --run-id ${runId} --adapter ${quoteCliToken(runInfo.adapter)} --next`,
        status_command: `npx ts-node --transpile-only --project framework/harness/tsconfig.json framework/harness/scripts/goal-status.ts --project-root . --feature ${cuFid} --run-id ${runId}`,
      };
    }
    // 独立 Feature 冻结载体（无 run）：读取原生 disposition 与证据保鲜，决定当前阶段动作或独立请求完工
    const reusedPhases = (Array.isArray(fRes.reused_phases) ? fRes.reused_phases : [])
      .map(r => (typeof r === 'string' ? r : r?.phase)).filter(Boolean);
    const fullChain = [...new Set([...reusedPhases, ...chain])];
    const disp = currentDisposition(paths.root, cuFid, fullChain);
    const ev = phaseEvidence(paths.root, cuFid, chain);
    if (disp.status !== 'ok') {
      const msg = (disp.issues ?? []).map(i => i?.message).filter(Boolean).join('；') || disp.status;
      return { ...cuEntry, state: 'blocked', outcome: 'blocked', next: 'fix', owner: 'host', reason: `CU ${cuFid} 当前处置读取失败：${msg}` };
    }
    const blocking = disp.completion_blocking ?? [];
    const targetPhase = chain.find(ph => blocking.some(b => b.phase === ph))
      ?? chain.find(ph => {
        const r = (ev?.results ?? []).find(x => x?.phase === ph);
        return !r || r.verdict !== 'fresh';
      })
      ?? null;
    const blockingItem = targetPhase ? (blocking.find(b => b.phase === targetPhase) ?? blocking[0] ?? null) : null;
    const chosenPhase = (opts.explicitPhase && chain.includes(opts.explicitPhase)) ? opts.explicitPhase : (targetPhase || chain[0]);
    const targetRes = chosenPhase === probePhase ? fRes : readFeature(paths.root, cuFid, chosenPhase, { ...(opts.noCache ? { noCache: true } : {}) });
    const chainFresh = Boolean(ev?.status === 'ok' && Array.isArray(ev.results) && chain.every(ph => ev.results.find(x => x?.phase === ph)?.verdict === 'fresh'));
    const dispOk = disp.completion_eligible && !blocking.length && chainFresh;
    if (dispOk && isStandaloneRequest) {
      const reqOutputsByPhase = collectPhaseRequiredOutputs(paths.root, cuFid, chain, {
        cache: { [probePhase]: fRes, [chosenPhase]: targetRes }, noCache: Boolean(opts.noCache),
      });
      const deliv = verifyCuDeliverables(paths.root, cuFid, {
        requestedResults: fRes.requested_results ?? [],
        completionTarget: 'request',
        phaseChain: chain,
        reusedPhases,
        requiredOutputsByPhase: reqOutputsByPhase,
      });
      const shared = {
        resolved: targetRes, phase: chosenPhase, disposition: disp,
        openable_artifacts: deliv.openable_artifacts, verified_artifacts: deliv.verified_artifacts,
        phase_closures: deliv.phase_closures,
        ...(deliv.business_results.length ? { business_results: deliv.business_results } : {}),
        ...(deliv.pending_receipt_projections.length ? { pending_receipt_projections: deliv.pending_receipt_projections } : {}),
      };
      if (deliv.ok) return { ...cuEntry, ...shared, state: 'satisfied', completion_target: 'request', request_scope_only: true };
      return {
        ...cuEntry, ...shared, phase: deliv.deficits[0]?.phase ?? chosenPhase, state: 'blocked', outcome: 'blocked', next: 'fix',
        owner: deliv.deficits[0]?.owner || 'design', deficits: deliv.deficits,
        reason: deliv.deficits.map(d => d.reason).join('；'),
      };
    }
    const st = phaseActionState(paths.root, cuFid, chosenPhase);
    const cmd = (st.summary_verdict === 'PASS' && st.verifier_ok && st.verifier_verdict === 'PASS')
      ? `npx ts-node framework/harness/harness-runner.ts --sync-closure --phase ${chosenPhase} --feature ${cuFid}`
      : (st.summary_verdict === 'PASS' && st.has_verifier_request)
        ? `npx ts-node framework/harness/harness-runner.ts --execute-verifier --phase ${chosenPhase} --feature ${cuFid}${st.adapter ? ` --adapter ${quoteCliToken(st.adapter)}` : ''}`
        : `npx ts-node framework/harness/harness-runner.ts --phase ${chosenPhase} --feature ${cuFid}`;
    return {
      ...cuEntry, resolved: targetRes, phase: chosenPhase, disposition: disp,
      state: 'action', outcome: 'action', next: 'harness-runner',
      scope_owner: fRes.scope_owner ?? 'feature',
      next_public_command: cmd,
      reason: blockingItem?.detail || (dispOk && !isStandaloneRequest
        ? `CU ${cuFid} 完整开发范围尚无原生 VALID feature-completion 凭证，不得仅凭局部阶段新鲜判整单完成`
        : `CU ${cuFid} 已冻结（owner=${fRes.scope_owner ?? 'feature'}），待推进 ${chosenPhase}`),
    };
  }

  if (effectiveRunId && boundRun?.ok) {
    if (ownerMismatchReasons.length) {
      return {
        ...cuEntry, ...runNavFields, state: 'blocked', outcome: 'blocked', next: 'fix',
        owner: 'run', run_id: effectiveRunId,
        explicit_change_mismatch: true,
        ...(ownerCheck.unverifiable ? { owner_request_unverifiable: true } : {}),
        mismatch_reasons: ownerMismatchReasons,
        reason: `CU ${cuFid} 已有原生运行（run_id=${effectiveRunId}），但本次显式请求与该运行不一致或无法核证（${ownerMismatchReasons.join('；')}），禁止静默沿用旧运行`,
      };
    }
    return {
      ...cuEntry, state: 'action', outcome: 'action', next: 'goal-mode-entry --next',
      scope_owner: 'run', run_id: effectiveRunId, adapter: boundRun.adapter,
      next_public_command: `npx ts-node --transpile-only --project framework/harness/tsconfig.json framework/harness/scripts/goal-mode-entry.ts --project-root . --run-mode attended --feature ${cuFid} --run-id ${effectiveRunId} --adapter ${quoteCliToken(boundRun.adapter)} --next`,
      status_command: `npx ts-node --transpile-only --project framework/harness/tsconfig.json framework/harness/scripts/goal-status.ts --project-root . --feature ${cuFid} --run-id ${effectiveRunId}`,
    };
  }

  if (readyIds.has(cuFid)) {
    const cand = inspectScopeCandidate(paths.root, cuFid, opts.candidateCheck ?? {});
    cuEntry = { ...cuEntry, candidate: cand };
    if (cand.exists) {
      if (cand.matches_authorization && !(cand.unresolved?.length)) {
        if (cand.completion_target === 'feature' && cand.phase_chain?.length > 0) {
          return {
            ...cuEntry, phase: cand.phase_chain[0],
            state: 'action', outcome: 'action', next: 'prepare-run',
            scope_owner: null, requirement_path: cand.requirement_path,
            next_public_command: null,
            reason: `CU ${cuFid} 完整开发候选（feature.yaml，链=${cand.phase_chain.join(',')}）已匹配就绪；由前台传入真实 --adapter 与启动来源后执行 --prepare-run --run-mode attended 出生运行`,
          };
        }
        if (cand.completion_target === 'request') {
          return {
            ...cuEntry, phase: cand.phase_chain?.[0] || probePhase,
            state: 'action', outcome: 'action', next: 'freeze-scope',
            scope_owner: 'feature', requirement_path: cand.requirement_path,
            next_public_command: `node ${paths.extensionDir}/devops/base/hooks/shared/knowledge-task.mjs --project-root . --feature ${cuFid} --freeze-scope`,
            reason: `CU ${cuFid} 独立请求候选（completion_target=request）已在 feature.yaml 准备就绪，待执行冻结（--freeze-scope）`,
          };
        }
        return {
          ...cuEntry, state: 'blocked', outcome: 'blocked', next: 'fix', owner: 'design',
          reason: `CU ${cuFid} 候选作用域为空链（phase_chain=[]），不能创建运行；请先核对复用证据或修订候选`,
        };
      }
      return {
        ...cuEntry, state: 'blocked', outcome: 'blocked', next: 'fix', owner: 'design',
        reason: cand.mismatch_reasons?.join('；') || `CU ${cuFid} 候选作用域未通过当前授权核验`,
      };
    }
    const brief = buildUnitBrief(paths.root, bpId, u, prog.blueprint);
    return {
      ...cuEntry, phase: null,
      state: 'action', outcome: 'action', next: 'prepare-scope-input',
      unit_brief: brief,
      guidance: S6_DECIDE_GUIDANCE,
      next_public_command: null,
      reason: `CU ${cuFid} 已接收且就绪，尚无候选作用域；${S6_DECIDE_GUIDANCE}`,
    };
  }

  return {
    ...cuEntry, state: 'blocked', outcome: 'blocked', next: 'fix', owner: 'design',
    reason: (prog.decision?.reasons ?? []).join('；') || `CU ${cuFid} 尚未满足就绪前提`,
  };
}

export function inspectCuDeliveryTarget(projectRoot, parentFeature, cuFid, opts = {}) {
  const paths = resolveProjectPaths(projectRoot, parentFeature);
  const parentRun = inspectParentInitialDesignRun(paths, opts);
  if (parentRun.error) {
    return { ok: false, blocked: true, owner: 'host', reason: `父单 ${parentFeature} 原生整单运行检查失败：${parentRun.error}` };
  }
  if (parentRun.found) {
    const pr = formatParentRunCommands(parentFeature, parentRun);
    if (parentRun.requirement_mismatch) {
      return {
        ok: false, blocked: true, owner: 'initial_design_run',
        parent_run_active: true, requirement_mismatch: true,
        mismatch_reasons: parentRun.mismatch_reasons,
        parent_run: pr.parent_run,
        scope_owner: 'initial_design_run', run_id: pr.run_id,
        next_public_command: null,
        status_command: pr.status_command,
        reason: `父单 ${parentFeature} 已有整单原生运行（run_id=${pr.run_id}），但本次显式需求/来源与该运行不一致（${(parentRun.mismatch_reasons ?? []).join('；')}）；须交回父单整单运行持有者修订或收口，禁止绕过父单另开 CU`,
      };
    }
    return {
      ok: true, parent_run_active: true,
      parent_run: pr.parent_run,
      scope_owner: 'initial_design_run', run_id: pr.run_id,
      next_public_command: pr.next_public_command,
      status_command: pr.status_command,
      reason: `父单 ${parentFeature} 已有整单原生运行（run_id=${pr.run_id}），先续父单原生入口，不另开 CU 准备`,
    };
  }
  const stLoad = loadStateForFeature(paths);
  const bpId = stLoad?.state?.blueprint?.blueprint_id || parentFeature;
  const prog = cuProgression(paths.root, bpId);
  if (prog.status !== 'ok') {
    return { ok: false, blocked: true, owner: prog.owner || 'design', reason: `蓝图 ${bpId} 读取或 CU 准备校验失败（${prog.status}：${prog.error}）`, progression: prog };
  }
  if (prog.corrupt_runs?.length) {
    return { ok: false, blocked: true, owner: 'host', reason: prog.decision?.reasons?.join('；') || '存在损坏的 goal-run 目录', progression: prog };
  }
  const unit = prog.units.find(u => u.feature_id === cuFid || u.change_unit_id === cuFid);
  if (!unit) {
    return { ok: false, blocked: true, owner: 'design', reason: `蓝图 ${bpId} 的活动 CU 中找不到 ${cuFid}`, progression: prog };
  }
  const entry = inspectCuOwnerState(paths, bpId, unit, prog, opts);
  return { ok: entry.state !== 'blocked', parent_run_active: false, progression: prog, entry };
}

function inspectS6Delivery(paths, state, curStorySha = null, _bpCache = null, opts = {}) {
  void curStorySha; void _bpCache;
  const evidence = [
    ['AR/story-src/state.json', paths.statePath],
    ['AR/story.md', paths.storyPath],
    ['AR/story-src/publish.json', paths.publishPath],
  ].filter(([, abs]) => fs.existsSync(abs)).map(([rel]) => rel);
  const pubState = typeof opts?.getPublishState === 'function' ? opts.getPublishState(paths, state) : (opts?.publishState ?? null);

  // 1) 父单整单原生运行优先（消费 projectInitialDesignDelivery）
  const parentRun = inspectParentInitialDesignRun(paths, opts);
  if (parentRun.error) {
    return {
      stage: 'S6', outcome: 'blocked', next: 'fix', owner: 'host',
      reason: `父单 ${paths.feature} 整单运行读取失败：${parentRun.error}`,
      ...(pubState ? { publish_state: pubState } : {}),
      evidence,
    };
  }
  if (parentRun.found) {
    const pr = formatParentRunCommands(paths.feature, parentRun);
    if (parentRun.requirement_mismatch) {
      return {
        stage: 'S6', outcome: 'blocked', next: 'fix', owner: 'initial_design_run',
        scope_owner: 'initial_design_run', current_run_id: pr.run_id,
        requirement_mismatch: true, mismatch_reasons: parentRun.mismatch_reasons,
        parent_run: pr.parent_run, next_public_command: null, status_command: pr.status_command,
        reason: `父单 ${paths.feature} 已有整单原生运行（run_id=${pr.run_id}），但本次显式请求与该运行不一致（${(parentRun.mismatch_reasons ?? []).join('；')}）`,
        ...(pubState ? { publish_state: pubState } : {}),
        evidence,
      };
    }
    if (parentRun.projection?.status === 'COMPLETED') {
      return {
        stage: 'S6', outcome: 'complete', next: 'done',
        scope_owner: 'initial_design_run', current_run_id: pr.run_id,
        parent_run: pr.parent_run, status_command: pr.status_command,
        reason: `父单 ${paths.feature} 整单原生运行（run_id=${pr.run_id}）已完成终局`,
        ...(pubState ? { publish_state: pubState } : {}),
        evidence,
      };
    }
    return {
      stage: 'S6', outcome: pr.adapter ? 'action' : 'blocked',
      next: pr.adapter ? 'goal-mode-entry --next' : 'fix',
      scope_owner: 'initial_design_run',
      current_run_id: pr.run_id,
      parent_run: pr.parent_run,
      next_public_command: pr.next_public_command,
      status_command: pr.status_command,
      reason: pr.adapter
        ? `父单 ${paths.feature} 已有整单原生运行（run_id=${pr.run_id}），先交整单原生入口继续（不另开 CU 准备）`
        : `父单 ${paths.feature} 整单运行 ${pr.run_id} 缺少 adapter 绑定`,
      ...(pubState ? { publish_state: pubState } : {}),
      evidence,
    };
  }

  // 2) 无父单：直接消费 Maison 原生 cuProgression（deriveChangeUnitProgressionDecision），撤本地二次排序
  const bpId = state?.blueprint?.blueprint_id || paths.feature;
  const prog = cuProgression(paths.root, bpId);
  if (prog.status !== 'ok') {
    return {
      stage: 'S6', outcome: 'blocked', next: 'fix',
      owner: prog.owner || 'design',
      reason: `蓝图 ${bpId} 读取或 CU 准备校验失败（${prog.status}：${prog.error}）`,
      ...(pubState ? { publish_state: pubState } : {}),
      progression: prog, evidence,
    };
  }
  const decisionAction = prog.decision?.action ?? 'blocked';
  if (prog.corrupt_runs?.length || decisionAction === 'blocked') {
    return {
      stage: 'S6', outcome: 'blocked', next: 'fix',
      owner: prog.corrupt_runs?.length ? 'host' : 'design',
      reason: prog.decision?.reasons?.join('；') || '原生进度推进受阻，无就绪 CU',
      ...(pubState ? { publish_state: pubState } : {}),
      progression: prog, evidence,
    };
  }
  if (!prog.units.length || decisionAction === 'design_preparation_required') {
    return {
      stage: 'S6', outcome: 'action', next: 'check:change-unit',
      owner: 'design',
      reason: (prog.decision?.reasons ?? prog.prep_entry?.reasons ?? []).join('；') || '当前蓝图尚无已接受活动 CU，先查 check-change-unit --readiness',
      next_public_command: `npx ts-node framework/harness/scripts/check-change-unit.ts --project-root . --blueprint ${bpId} --readiness --json`,
      ...(pubState ? { publish_state: pubState } : {}),
      progression: prog, evidence,
    };
  }

  const activeRunIdByCu = new Map((prog.active_runs ?? []).map(r => [r.featureId, r.runId]));
  const readyIds = new Set((prog.ready ?? []).map(u => u.feature_id));
  const cuOpts = { ...opts, _activeRunIdByCu: activeRunIdByCu, _readyIds: readyIds };
  const unitByFid = new Map(prog.units.map(u => [u.feature_id, u]));

  const summarizeCuStates = (list) => {
    const closuresMap = {};
    for (const c of list) {
      if (c.phase_closures && Object.keys(c.phase_closures).length) closuresMap[c.unit.feature_id] = c.phase_closures;
    }
    return {
      openable: [...new Set(list.flatMap(c => c.openable_artifacts ?? []))],
      closuresMap,
      pendingReceipts: list.flatMap(c => (c.pending_receipt_projections ?? []).map(p => ({ feature_id: c.unit.feature_id, ...p }))),
      blockedCus: list.filter(c => c.state === 'blocked').map(c => ({ feature_id: c.unit.feature_id, owner: c.owner || 'design', reason: c.reason || '受阻' })),
    };
  };

  const emitAction = (chosen, list) => {
    const { openable, closuresMap, pendingReceipts, blockedCus } = summarizeCuStates(list);
    return {
      stage: 'S6', outcome: chosen.outcome, next: chosen.next,
      current_cu: chosen.unit.feature_id, current_phase: chosen.phase,
      scope_owner: chosen.scope_owner ?? chosen.resolved?.scope_owner ?? null,
      current_run_id: chosen.run_id ?? chosen.resolved?.run_id ?? null,
      next_public_command: chosen.next_public_command ?? null,
      ...(chosen.status_command ? { status_command: chosen.status_command } : {}),
      ...(chosen.unit_brief ? { unit_brief: chosen.unit_brief } : {}),
      ...(chosen.guidance ? { guidance: chosen.guidance } : {}),
      ...(chosen.reason ? { reason: chosen.reason } : {}),
      ...(chosen.deficits?.length ? { deficits: chosen.deficits } : {}),
      ...(openable.length ? { openable_artifacts: openable } : {}),
      ...(Object.keys(closuresMap).length ? { phase_closures: closuresMap } : {}),
      ...(pendingReceipts.length ? { pending_receipt_projections: pendingReceipts } : {}),
      ...(blockedCus.length ? { blocked_cus: blockedCus } : {}),
      ...(pubState ? { publish_state: pubState } : {}),
      current_cu_state: chosen, cu_states: list, progression: prog, evidence,
    };
  };

  const emitBlocked = (firstBlk, list) => {
    const { openable, closuresMap, pendingReceipts, blockedCus } = summarizeCuStates(list);
    const allDeficits = list.flatMap(c => (c.deficits ?? []).map(d => ({ feature_id: c.unit.feature_id, ...d })));
    return {
      stage: 'S6', outcome: 'blocked', next: 'fix',
      owner: firstBlk?.owner || 'design',
      current_cu: firstBlk?.unit?.feature_id ?? null,
      current_phase: firstBlk?.phase ?? null,
      reason: blockedCus.map(b => `${b.feature_id}：${b.reason}`).join('；') || firstBlk?.reason || '当前 CU 受阻',
      blocked_cus: blockedCus,
      ...(allDeficits.length ? { deficits: allDeficits } : {}),
      ...(openable.length ? { openable_artifacts: openable } : {}),
      ...(Object.keys(closuresMap).length ? { phase_closures: closuresMap } : {}),
      ...(pendingReceipts.length ? { pending_receipt_projections: pendingReceipts } : {}),
      ...(pubState ? { publish_state: pubState } : {}),
      current_cu_state: firstBlk, cu_states: list, progression: prog, evidence,
    };
  };

  // 2a) 原生要求续办唯一活跃运行：绝不跳过活跃运行改选其他 CU
  if (decisionAction === 'resume_active' && prog.decision?.active_run?.featureId) {
    const activeUnit = unitByFid.get(prog.decision.active_run.featureId) ?? prog.units[0];
    const st = inspectCuOwnerState(paths, bpId, activeUnit, prog, cuOpts);
    return st.state === 'action' ? emitAction(st, [st]) : emitBlocked(st, [st]);
  }

  // 2b) 原生确认全部 CU 完成（allCompleted === true）-> 逐单元核实完成原件与点名产物 -> 组件关闭
  if (decisionAction === 'ready_for_component_closure' && prog.all_completed) {
    const cuStates = prog.units.map(u => inspectCuOwnerState(paths, bpId, u, prog, cuOpts));
    const firstBlk = cuStates.find(c => c.state !== 'satisfied');
    if (firstBlk) return emitBlocked(firstBlk, cuStates);
    const { openable, closuresMap, pendingReceipts } = summarizeCuStates(cuStates);
    const componentClosure = checkComponentClosureReadOnly(paths.root, bpId);
    if (componentClosure.status === 'needs_write') {
      return {
        stage: 'S6', outcome: 'action', next: 'check-component-closure',
        next_public_command: componentClosure.write_command,
        component_closure: componentClosure,
        reason: `全部 ${cuStates.length} 个活动 CU 已达原生 VALID 完成，需由有权主会话执行原生组件级关闭投影（check-component-closure.ts --write）`,
        ...(openable.length ? { openable_artifacts: openable } : {}),
        ...(Object.keys(closuresMap).length ? { phase_closures: closuresMap } : {}),
        ...(pendingReceipts.length ? { pending_receipt_projections: pendingReceipts } : {}),
        ...(pubState ? { publish_state: pubState } : {}),
        cu_states: cuStates, progression: prog, evidence,
      };
    }
    if (componentClosure.status !== 'closed') {
      return {
        stage: 'S6', outcome: 'blocked', next: 'fix', owner: 'design',
        component_closure: componentClosure,
        reason: `组件级关闭未通过（verdict=${componentClosure.verdict ?? 'unknown'}）：${(componentClosure.issues ?? []).map(i => i?.message || i?.id).filter(Boolean).join('；')}`,
        ...(openable.length ? { openable_artifacts: openable } : {}),
        ...(Object.keys(closuresMap).length ? { phase_closures: closuresMap } : {}),
        ...(pendingReceipts.length ? { pending_receipt_projections: pendingReceipts } : {}),
        ...(pubState ? { publish_state: pubState } : {}),
        cu_states: cuStates, progression: prog, evidence,
      };
    }
    return {
      stage: 'S6', outcome: 'complete', next: 'done',
      completion_target: 'feature',
      reason: `全部 ${cuStates.length} 个活动 CU 已完成施工、验证与组件级收尾${componentClosure?.degraded ? '（组件关闭含原生已披露降级）' : ''}`,
      ...(openable.length ? { openable_artifacts: openable } : {}),
      ...(Object.keys(closuresMap).length ? { phase_closures: closuresMap } : {}),
      ...(pendingReceipts.length ? { pending_receipt_projections: pendingReceipts } : {}),
      component_closure: componentClosure,
      ...(pubState ? { publish_state: pubState } : {}),
      cu_states: cuStates, progression: prog, evidence,
    };
  }

  // 2c) 原生 select_one：沿 Maison 选出的 CU 办理；仅当某 CU 已满足独立 request 范围（无 feature completion）时顺次核查剩余原生 ready CU
  const selectedFid = prog.decision?.selected?.feature_id ?? null;
  const readyOrder = [
    ...(selectedFid && unitByFid.has(selectedFid) ? [unitByFid.get(selectedFid)] : []),
    ...(prog.ready ?? []).map(r => unitByFid.get(r.feature_id)).filter(u => u && u.feature_id !== selectedFid),
  ];
  const cuStates = [];
  for (const u of readyOrder) {
    const st = inspectCuOwnerState(paths, bpId, u, prog, cuOpts);
    cuStates.push(st);
    if (st.state === 'action') return emitAction(st, cuStates);
    if (st.state === 'blocked') return emitBlocked(st, cuStates);
    // st.state === 'satisfied' on a standalone request (completion_target === 'request') -> continue checking next native ready unit
  }
  // 全部原生 ready CU 均满足独立请求（completion_target=request），且剩余单元若存在均为已 VALID
  const remainingUnits = prog.units.filter(u => !cuStates.some(c => c.unit.feature_id === u.feature_id));
  for (const u of remainingUnits) cuStates.push(inspectCuOwnerState(paths, bpId, u, prog, cuOpts));
  const firstNotSatisfied = cuStates.find(c => c.state !== 'satisfied');
  if (firstNotSatisfied) return emitBlocked(firstNotSatisfied, cuStates);
  const { openable, closuresMap, pendingReceipts } = summarizeCuStates(cuStates);
  return {
    stage: 'S6', outcome: 'complete', next: 'done',
    completion_target: 'request',
    request_scope_only: true,
    reason: `当前 ${cuStates.length} 个单元的独立请求（completion_target=request）已按点名范围交齐（不含完整开发与组件级关闭）`,
    ...(openable.length ? { openable_artifacts: openable } : {}),
    ...(Object.keys(closuresMap).length ? { phase_closures: closuresMap } : {}),
    ...(pendingReceipts.length ? { pending_receipt_projections: pendingReceipts } : {}),
    ...(pubState ? { publish_state: pubState } : {}),
    cu_states: cuStates, progression: prog, evidence,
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
  const pqAny = state?.pending_question;
  if (pqAny?.id && pqAny?.basis && pqAny.stage === 'S5') {
    return {
      stage: 'S5', outcome: 'wait', kind: 'human_question', question: pqAny.id, basis: pqAny.basis,
      ...(pqAny.question ? { prompt: pqAny.question } : {}),
      ...(Array.isArray(pqAny.conflicts) ? { conflicts: pqAny.conflicts } : {}),
      ...(Array.isArray(pqAny.selected) ? { selected: pqAny.selected } : {}),
      ...(pqAny.with_design_reference ? { with_design_reference: true } : {}),
      ...(pqAny.source_archive_id ? { source_archive_id: pqAny.source_archive_id } : {}),
      ...(pqAny.explicit_archive_id ? { explicit_archive_id: pqAny.explicit_archive_id } : {}),
      ...(Array.isArray(pqAny.options) ? { options: pqAny.options } : {}), next: 'decide', evidence,
    };
  }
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
  if (opts?._s2Cache) {
    opts._s2Cache.mat = mat.data;
    opts._s2Cache.state = state;
    opts._s2Cache.basis = gs.basis;
    opts._s2Cache.invData = gs.invOk ? gs.invData : null;
  }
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
  if (!gs.confirmed) {
    const invRel = `${paths.featureRel}/AR/story-src/.material-gaps.json`;
    if (!gs.invOk) {
      return {
        stage: 'S2', outcome: 'action', next: 'inventory',
        basis: gs.basis, inventory_state: gs.invState, inventory_path: invRel,
        ...(gs.invError ? { inventory_error: gs.invError } : {}),
        ...(gs.changedSources?.length ? { changed_sources: gs.changedSources } : {}),
        evidence,
      };
    }
    return {
      stage: 'S2', outcome: 'action', next: 'decide',
      basis: gs.basis, inventory_state: gs.invState, inventory_path: invRel,
      ...(gs.changedSources?.length ? { changed_sources: gs.changedSources } : {}),
      evidence,
    };
  }
  if (gs.pendingMeetings?.length) {
    const docRefreshRel = `${paths.featureRel}/AR/story-src/doc-refresh.md`;
    return {
      stage: 'S2', outcome: 'action', next: 'read-meeting',
      basis: gs.basis,
      doc_refresh_path: docRefreshRel,
      pending_meetings: gs.pendingMeetings,
      meeting_additions: gs.pendingMeetings,
      evidence,
    };
  }
  if (gs.materializationStatus === 'corrupt' || (gs.hasSystem && (gs.materializationStatus === 'missing' || gs.staleScopeItems?.length)) || (!gs.hasSystem && gs.allStaleScopeItems?.length)) {
    const staleList = gs.hasSystem ? (gs.staleScopeItems ?? []) : (gs.allStaleScopeItems ?? []);
    return {
      stage: 'S2', outcome: 'action', next: 'import --scope', evidence,
      materialization_status: gs.materializationStatus,
      ...(gs.materializationError ? {
        materialization_error: gs.materializationError,
        reason: `来源物化文件已损坏（${gs.materializationError}），请修复或重新执行 import --scope`,
      } : staleList.length ? {
        stale_scope_items: staleList,
        reason: `现有来源物化包含已换版或已退役条目（${staleList.map(x => `${x.item_id}:${x.source_id}@v${x.materialized_version}`).join('、')}），请按当前版本和读会决定重新定界受影响条目`,
      } : {}),
    };
  }
  const bpSha = fs.existsSync(paths.blueprintPath) ? `sha256:${sha256Hex(fs.readFileSync(paths.blueprintPath))}` : null;
  const projSha = fs.existsSync(paths.reviewProjectionPath) ? sha256Hex(fs.readFileSync(paths.reviewProjectionPath)) : null;
  const admission = isAdmittedBlueprintCurrentOrEquivalent(paths, state, bpSha, projSha);
  if (opts?._bpCache) {
    opts._bpCache.designRead = admission.designRead ?? null;
    opts._bpCache.bpDoc = admission.parsedBp ?? null;
  }
  if (!admission.admitted) {
    const q = admission.latestBpQ;
    const qState = admission.qState;
    if (qState?.next_action === 'recover_or_replace') {
      return {
        stage: 'S3', outcome: 'action', next: 'review --prepare --new', evidence,
        q_action: 'recover_or_replace', q_integrity_ok: Boolean(qState.integrity_ok), q_integrity_problems: qState.integrity_problems ?? [],
        q_report_receivable: false,
        replace_command: qState.replace_command,
        ...(q ? {
          q_task: q.task, q_report: q.report, q_provider: q.provider_label ?? null, q_round: q.round_id,
          q_report_present: Boolean(qState.report_present),
        } : {}),
        ...(admission.reason ? { reason: admission.reason } : {}),
      };
    }
    if (qState?.next_action === 'wait_or_dispatch') {
      return {
        stage: 'S3', outcome: 'action', next: 'review --prepare', evidence,
        q_action: 'wait_or_dispatch', q_integrity_ok: true, q_report_receivable: false,
        replace_command: qState.replace_command,
        ...(qState.invocation_check_guidance ? { invocation_check_guidance: qState.invocation_check_guidance } : {}),
        ...(q ? {
          q_task: q.task, q_report: q.report, q_provider: q.provider_label ?? null, q_round: q.round_id,
          q_report_present: false,
        } : {}),
        ...(admission.reason ? { reason: admission.reason } : {}),
      };
    }
    if (qState?.next_action === 'receive') {
      return {
        stage: 'S3', outcome: 'action', next: 'review --receive', evidence,
        q_action: 'receive', q_integrity_ok: true, q_report_receivable: true,
        ...(q ? {
          q_task: q.task, q_report: q.report, q_provider: q.provider_label ?? null, q_round: q.round_id,
          q_report_present: Boolean(qState.report_present),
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
  const { curStorySha, identity, rev, regCurrent, adoptedGaps = [] } = inspectStoryQualificationReadOnly(paths, state, { bpSha, projSha, bpDoc: admission.parsedBp, admission });
  if (!regCurrent) {
    if (adoptedGaps.length) {
      const firstReturn = adoptedGaps[0]?.return_to || 'story';
      return {
        stage: 'S4',
        outcome: 'blocked',
        next: firstReturn === 'design' ? 'review --prepare' : 'import',
        adopted_gaps: adoptedGaps,
        evidence,
        reason: `必要采用来源存在缺口（禁止进入 project 写入）：${adoptedGaps.map(g => `${g.reason}（责任=${g.return_to || 'story'}）`).join('；')}`,
      };
    }
    if (!fs.existsSync(paths.storyPath)) return { stage: 'S4', outcome: 'action', next: 'project', evidence };
    const storyComplete = typeof opts?.isStoryComplete === 'function'
      ? opts.isStoryComplete(paths)
      : !/<!--\s*待写/.test(fs.readFileSync(paths.storyPath, 'utf8'));
    if (!storyComplete) return { stage: 'S4', outcome: 'action', next: 'check', evidence };
    const s4WithdrawCmd = (task, figId = null) => `${paths.cliCommand} review --feature ${paths.feature} --prepare --target story`
      + `${figId ? ` --figure ${figId} --creator <制作者或会话标识>` : ''}`
      + ` --new --task ${task} --completion '{"invocation":"<原调用标识>","state":"<completed|cancelled|failed|aborted>"}' --reason "<事实说明>"`;
    if (rev?.pending_story_review) {
      const pendingSr = rev.pending_story_review;
      if (pendingSr.report_receivable) {
        return {
          stage: 'S4',
          outcome: 'action',
          next: 'review --receive',
          review_task: pendingSr.task,
          review_report: pendingSr.report,
          report_status: pendingSr.report_status,
          report_receivable: true,
          next_public_command: storyReceiveCommand(paths, pendingSr.task, pendingSr.report),
          evidence,
          reason: `存在可收件的最新 Story 独立审查任务 ${pendingSr.task}（报告 ${pendingSr.report} 已就绪），请凭真实终止与短回执执行 review --receive（含实质 fail 亦须先收件）`,
        };
      }
      return {
        stage: 'S4',
        outcome: 'action',
        next: 'review --prepare',
        review_task: pendingSr.task,
        review_report: pendingSr.report,
        report_status: pendingSr.report_status || 'missing',
        report_receivable: false,
        invocation_check_guidance: `原任务 ${pendingSr.task} 尚未产出可收终稿（当前报告状态=${pendingSr.report_status || 'missing'}）：请原派发者先核实原调用是否从未派过、仍在运行或已终止；未派过时按原任务发一次，运行中先等待，确认已终止且无终稿时再执行 \`${s4WithdrawCmd(pendingSr.task)}\` 显式替代。`,
        evidence,
        reason: `存在待处置的最新 Story 独立审查任务 ${pendingSr.task}（报告 ${pendingSr.report} 状态=${pendingSr.report_status || 'missing'}，尚未取得可收终稿），请先核实原调用状态，不得直接执行必败的 review --receive`,
      };
    }
    if (rev?.stale_pending_story_review) {
      const staleSr = rev.stale_pending_story_review;
      if (staleSr.report_receivable) {
        return {
          stage: 'S4',
          outcome: 'action',
          next: 'review --receive',
          review_task: staleSr.task,
          review_report: staleSr.report,
          report_status: staleSr.report_status,
          report_receivable: true,
          stale_pending_story_review: staleSr,
          next_public_command: storyReceiveCommand(paths, staleSr.task, staleSr.report),
          evidence,
          reason: `旧待收 Story 独立审查任务 ${staleSr.task} 已有完整可收终稿（正文或依据已变更），须先执行 review --receive 保存原结论，再对当前稿 --prepare`,
        };
      }
      return {
        stage: 'S4',
        outcome: 'action',
        next: 'review --prepare',
        review_task: staleSr.task,
        review_report: staleSr.report,
        report_status: staleSr.report_status || 'missing',
        report_receivable: false,
        stale_pending_story_review: staleSr,
        invocation_check_guidance: `旧待收任务 ${staleSr.task} 对应旧稿/旧依据且当前正文或依据已变（报告状态=${staleSr.report_status || 'missing'}）：请先向原派发会话核实该调用是否仍在运行或已终止；确认已终止后再执行 \`${s4WithdrawCmd(staleSr.task)}\`。`,
        evidence,
        reason: `原待收 Story 独立审查任务 ${staleSr.task} 对应旧稿，正文或依据已变更；请先核实原调用再以 --new 显式撤回替代`,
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
      const staleFig = rev.stale_pending_figure_reviews?.[needFig];
      if (staleFig) {
        if (staleFig.report_receivable) {
          return {
            stage: 'S4',
            outcome: 'action',
            next: 'review --receive',
            figure_id: needFig,
            review_task: staleFig.task,
            review_report: staleFig.report,
            report_status: staleFig.report_status,
            report_receivable: true,
            stale_pending_figure_review: staleFig,
            next_public_command: storyReceiveCommand(paths, staleFig.task, staleFig.report),
            evidence,
            reason: `单图 ${needFig} 存在已可收件的旧复核任务 ${staleFig.task}，须先执行 review --receive 保存原结论后再核当前资产`,
          };
        }
        return {
          stage: 'S4',
          outcome: 'action',
          next: `review --prepare --figure ${needFig}`,
          figure_id: needFig,
          review_task: staleFig.task,
          review_report: staleFig.report,
          report_status: staleFig.report_status || 'missing',
          report_receivable: false,
          stale_pending_figure_review: staleFig,
          invocation_check_guidance: `单图 ${needFig} 存在对应旧资产的未收复核任务 ${staleFig.task}（报告状态=${staleFig.report_status || 'missing'}）：请先核实原调用状态；确认已终止且无需收件后执行 \`${s4WithdrawCmd(staleFig.task, needFig)}\` 处置，再核验当前资产。`,
          evidence,
          reason: `单图 ${needFig} 存在对应旧资产的未收复核任务 ${staleFig.task}，须先核实原调用并处置后才能核验或复用当前资产`,
        };
      }
      const pendingFig = rev.pending_figure_reviews?.[needFig];
      if (pendingFig) {
        if (pendingFig.report_receivable) {
          return {
            stage: 'S4',
            outcome: 'action',
            next: 'review --receive',
            figure_id: needFig,
            review_task: pendingFig.task,
            review_report: pendingFig.report,
            report_status: pendingFig.report_status,
            report_receivable: true,
            next_public_command: storyReceiveCommand(paths, pendingFig.task, pendingFig.report),
            evidence,
            reason: `单图 ${needFig} 存在可收件独立复核任务 ${pendingFig.task}（报告 ${pendingFig.report} 已就绪），请凭真实终止与短回执执行 review --receive`,
          };
        }
        return {
          stage: 'S4',
          outcome: 'action',
          next: `review --prepare --figure ${needFig}`,
          figure_id: needFig,
          review_task: pendingFig.task,
          review_report: pendingFig.report,
          report_status: pendingFig.report_status || 'missing',
          report_receivable: false,
          invocation_check_guidance: `单图 ${needFig} 原任务 ${pendingFig.task} 尚未产出可收终稿（报告状态=${pendingFig.report_status || 'missing'}）：请先核实原调用是否未派、运行中或已终止；确认已终止且无终稿时再执行 \`${s4WithdrawCmd(pendingFig.task, needFig)}\` 显式替代。`,
          evidence,
          reason: `单图 ${needFig} 存在待处置独立复核任务 ${pendingFig.task}（报告状态=${pendingFig.report_status || 'missing'}，尚未取得可收终稿），请先核实原调用状态`,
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
  return inspectS6Delivery(paths, state, curStorySha, opts?._bpCache ?? null, opts);
}

function evaluateStatus(paths, state, opts = {}) {
  const d = deriveStageState(paths, state, opts);
  const pubState = d.publish_state ?? (typeof opts?.getPublishState === 'function' ? opts.getPublishState(paths, state) : (opts?.publishState ?? null));
  const workRemaining = d.outcome === 'complete'
    ? false
    : (d.outcome === 'action' || d.outcome === 'wait' || d.outcome === 'blocked')
      ? true
      : null;
  const summary = {
    ok: true, feature: paths.feature, source: paths.source, stage: d.stage, outcome: d.outcome, work_remaining: workRemaining, next: d.next, evidence: d.evidence,
    ...(d.kind === 'human_question' ? {
      kind: 'human_question', question: d.question, basis: d.basis,
      ...(d.prompt ? { prompt: d.prompt } : {}),
      ...(d.conflicts ? { conflicts: d.conflicts } : {}),
      ...(d.selected ? { selected: d.selected } : {}),
      ...(d.with_design_reference ? { with_design_reference: true } : {}),
      ...(d.source_archive_id ? { source_archive_id: d.source_archive_id } : {}),
      ...(d.explicit_archive_id ? { explicit_archive_id: d.explicit_archive_id } : {}),
      ...(d.options ? { options: d.options } : {}),
    } : {}),
    ...(d.update_round ? { update_round: d.update_round } : {}),
    ...(d.reason ? { reason: d.reason } : {}),
    ...(Array.isArray(d.adopted_gaps) && d.adopted_gaps.length ? { adopted_gaps: d.adopted_gaps } : {}),
    ...(d.failed_report ? { failed_report: d.failed_report } : {}),
    ...(d.edit_target ? { edit_target: d.edit_target } : {}),
    ...(d.review_task ? { review_task: d.review_task } : {}),
    ...(d.review_report ? { review_report: d.review_report } : {}),
    ...(d.report_status !== undefined ? { report_status: d.report_status } : {}),
    ...(d.report_receivable !== undefined ? { report_receivable: d.report_receivable } : {}),
    ...(d.invocation_check_guidance ? { invocation_check_guidance: d.invocation_check_guidance } : {}),
    ...(d.stale_pending_story_review ? { stale_pending_story_review: d.stale_pending_story_review } : {}),
    ...(d.stale_pending_figure_review ? { stale_pending_figure_review: d.stale_pending_figure_review } : {}),
    ...(d.figure_id ? { figure_id: d.figure_id } : {}),
    ...(d.svg_diagnostics ? { svg_diagnostics: d.svg_diagnostics } : {}),
    ...(d.q_task ? { q_task: d.q_task, q_report: d.q_report, q_provider: d.q_provider } : {}),
    ...(d.q_round !== undefined ? { q_round: d.q_round } : {}),
    ...(d.q_report_present !== undefined ? { q_report_present: d.q_report_present } : {}),
    ...(d.q_action ? { q_action: d.q_action } : {}),
    ...(d.q_integrity_ok !== undefined ? { q_integrity_ok: d.q_integrity_ok } : {}),
    ...(d.q_integrity_problems?.length ? { q_integrity_problems: d.q_integrity_problems } : {}),
    ...(d.q_report_receivable !== undefined ? { q_report_receivable: d.q_report_receivable } : {}),
    ...(d.replace_command ? { replace_command: d.replace_command } : {}),
    ...(d.questioning_blocked ? { questioning_blocked: true } : {}),
    ...(d.q_merged ? { q_merged: d.q_merged } : {}),
    ...(d.rebuild_command ? { rebuild_command: d.rebuild_command } : {}),
    ...(d.basis && !d.question ? { basis: d.basis } : {}),
    ...(d.inventory_state ? { inventory_state: d.inventory_state, inventory_path: d.inventory_path } : {}),
    ...(d.doc_refresh_path ? { doc_refresh_path: d.doc_refresh_path } : {}),
    ...(d.pending_meetings?.length ? { pending_meetings: d.pending_meetings } : {}),
    ...(d.meeting_additions?.length ? { meeting_additions: d.meeting_additions } : {}),
    ...(d.changed_sources?.length ? { changed_sources: d.changed_sources } : {}),
    ...(d.stale_scope_items?.length ? { stale_scope_items: d.stale_scope_items } : {}),
    ...(d.current_cu ? { current_cu: d.current_cu } : {}),
    ...(d.current_phase ? { current_phase: d.current_phase } : {}),
    ...(d.scope_owner ? { scope_owner: d.scope_owner } : {}),
    ...(d.current_run_id ? { current_run_id: d.current_run_id } : {}),
    ...(d.parent_run ? { parent_run: { feature: d.parent_run.feature, run_id: d.parent_run.run_id, adapter: d.parent_run.adapter } } : {}),
    ...(d.unit_brief ? { unit_brief: d.unit_brief } : {}),
    ...(d.guidance ? { guidance: d.guidance } : {}),
    ...(d.blocked_cus ? { blocked_cus: d.blocked_cus } : {}),
    ...(d.status_command ? { status_command: d.status_command } : {}),
    ...(d.next_public_command ? { next_public_command: d.next_public_command } : {}),
    ...(d.openable_artifacts ? { openable_artifacts: d.openable_artifacts } : {}),
    ...(d.phase_closures ? { phase_closures: d.phase_closures } : {}),
    ...(d.pending_receipt_projections?.length ? { pending_receipt_projections: d.pending_receipt_projections } : {}),
    ...(d.deficits?.length ? { deficits: d.deficits } : {}),
    ...(d.component_closure ? { component_closure: d.component_closure } : {}),
    ...(d.completion_target ? { completion_target: d.completion_target } : {}),
    ...(d.request_scope_only ? { request_scope_only: true } : {}),
    ...(pubState ? { publish_state: pubState } : {}),
  };
  return { derived: d, summary };
}

export function readStatus(projectRoot, feature, opts = {}) {
  const paths = resolveProjectPaths(projectRoot, feature);
  const loaded = loadStateForFeature(paths);
  if (!loaded.ok) return loaded;
  return evaluateStatus(paths, loaded.state, opts).summary;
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
    const optList = (Array.isArray(s.options) ? s.options : [])
      .map(o => (typeof o === 'string' ? `\`${o}\`` : `\`${o?.key ?? o?.choice ?? o?.value ?? ''}\`（${o?.label ?? o?.description ?? ''}）`))
      .filter(Boolean);
    return renderCard(`S2，等待用户对 ${id} 当前材料范围给出真实答复。`,
      [
        `${paths.materialsRel} 与本轮提问（question=${s.question}，basis=${s.basis}）`,
        ...(s.prompt ? [`本轮原题：${s.prompt}`] : []),
        ...(optList.length ? [`可选 choice 与说明：${optList.join('；')}`] : []),
      ],
      ['把四字段 JSON（`{"id":"<question>","basis":"<basis>","choice":"<选项key>","reply":"<用户逐字原话>"}`）写入 input JSON，禁止模型代答或推测。'], '需补充材料时先放进 inbox/ 并重跑 import，不强行确认。',
      `${cli} decide --feature ${id} --input ${paths.featureRel}/AR/story-src/answer-input.json`);
  }
  if (s.stage === 'S5' && s.outcome === 'wait') {
    const isRestore = s.question === 'restore-overwrite';
    const actionLabel = isRestore ? '远端恢复覆盖确认' : '远端归档覆盖确认';
    const restoreTargetId = s.source_archive_id || s.explicit_archive_id || null;
    const nextFollow = isRestore
      ? `publish --restore${restoreTargetId ? ` --archive-id ${restoreTargetId}` : ''}`
      : `publish --archive${s.with_design_reference ? ' --with-design-reference' : ''}`;
    const conflictLines = (s.conflicts ?? []).map(c => (
      `${c.name}（远端 E=${String(c.E ?? 'absent').slice(0, 16)}，基线 B=${String(c.B ?? '无').slice(0, 16)}，目标 L=${String(c.L ?? '').slice(0, 16)}）`
    ));
    const itemList = conflictLines.join('；') || '远端已有版本或审稿改动';
    const promptOne = String(s.prompt ?? '').replace(/\s+/g, ' ').trim();
    return renderCard(`S5，等待用户确认 ${id} 的${actionLabel}（${s.question}：overwrite / abort）。`,
      [`${paths.stateRel} 待答问题（question=${s.question}，basis=${s.basis}${s.source_archive_id ? `，前像出处=${s.source_archive_id}` : ''}${s.selected?.length ? `，选件=${s.selected.join('、')}` : ''}）`,
        `逐件比较：${itemList}`,
        ...(promptOne ? [`问题原文：${promptOne}`] : [])],
      [`按用户真实答复将四字段 JSON（\`{"id":"${s.question}","basis":"${s.basis}","choice":"overwrite|abort","reply":"<用户逐字原话>"}\`）写入 input JSON 运行 decide；选 overwrite 后按原选件/目标继续运行 \`${cli} ${nextFollow} --feature ${id}\`（失败后先核已写未核与已核件）。`],
      '禁止模型代答或未经确认覆盖远端已有方案/评审稿；普通开发未主动请求 /story archive 时不产生远端写入。',
      `${cli} decide --feature ${id} --input ${paths.featureRel}/AR/story-src/answer-input.json`);
  }
  if (s.stage === 'S2' && s.next === 'read-meeting') {
    const docRefreshRel = s.doc_refresh_path || `${paths.featureRel}/AR/story-src/doc-refresh.md`;
    const meetings = s.pending_meetings ?? s.meeting_additions ?? [];
    const meetLines = meetings.map(m => {
      const ref = m.stable_ref || `${m.id}@v${m.version ?? 1}`;
      const locs = [
        m.reading_path ? `raw=${paths.featureRel}/${m.reading_path}` : null,
        m.evidence_path ? `纠偏依据=${paths.featureRel}/${m.evidence_path}` : null,
        m.source_path ? `原件=${paths.featureRel}/${m.source_path}` : null,
      ].filter(Boolean).join('，');
      return `${ref}${locs ? `（${locs}）` : ''}`;
    });
    return renderCard(
      `S2，先打开这次新增或换版的会议。按原话分别写定本端行动、已排除、外方负责但仍约束本端、尚未定四类去向。写完当前版本和出处再定影响范围。`,
      [
        ...meetLines.map(ln => `待读会议：${ln}`),
        `读会规程：${paths.extensionDir}/devops/base/skills/story/phases/meeting-read.md`,
        `归档去向：${docRefreshRel}`,
      ],
      [
        `在 \`${docRefreshRel}\` 保留仍有效的旧判断，更新本次变化的话题并写清当前会议稳定版本（${meetings.map(m => m.stable_ref || `${m.id}@v${m.version ?? 1}`).join('、')}）与 raw 行段出处。`,
      ],
      '无新增或换版会议，或当前版本已写入 doc-refresh.md 时直接进入定界，不重复读会。',
      `${cli} next --feature ${id}`,
    );
  }
  if (s.stage === 'S2' && s.next === 'inventory') {
    const invRel = s.inventory_path || `${paths.featureRel}/AR/story-src/.material-gaps.json`;
    const changedDesc = (s.changed_sources ?? []).map(c => `${c.id}（${c.change === 'removed' ? `已移除原 v${c.previous_version}` : c.change === 'added' ? `新增 ${c.class || '业务源'} v${c.current_version ?? 1}` : `v${c.previous_version}→v${c.current_version}`}）`).join('、');
    const stateDesc = s.inventory_state === 'missing' ? '尚未写出盘点记录'
      : s.inventory_state === 'stale' ? '盘点记录 basis 已过期'
        : s.inventory_state === 'corrupt' ? `盘点记录 JSON 损坏（${s.inventory_error || '解析失败'}）`
          : '盘点记录缺少合法 missing 数组';
    return renderCard(
      `S2，先核对 ${id} 本轮已导入材料并写出盘点结果（${stateDesc}；未盘点前不签发确认题）。`,
      [
        `${paths.materialsRel} 与对应阅读稿（当前 basis=${s.basis}）`,
        ...(changedDesc ? [`已确认原件发生变更：${changedDesc}（请核受影响业务承诺）`] : []),
        `有会议原件先读 ${paths.extensionDir}/devops/base/skills/story/phases/meeting-read.md；材料规程见 ${paths.extensionDir}/devops/base/skills/story/rules/inbox_import.md`,
      ],
      [
        `将本轮盘点 JSON 写入 \`${invRel}\`：\`{"basis":"${s.basis}","missing":[],"why":""}\`（有缺口则填 missing 列表与 why；如已确认原件仅属同义补充且未改业务承诺，可标 \`"same_business_commitment":true,"confirmed_basis":"<原确认basis>"\`）。`,
      ],
      '盘点无缺后由 next 按本轮 basis 签发材料确认题；禁止跳过盘点直接确认。',
      `${cli} next --feature ${id}`,
    );
  }
  if (s.stage === 'S2' && s.next === 'import --scope') {
    const staleDesc = (s.stale_scope_items ?? []).map(x => `${x.item_id}（原 ${x.source_id}@v${x.materialized_version}，${x.change === 'retired_or_removed' ? '已退役或移除' : `现为 v${x.current_version}`}）`).join('、');
    return renderCard(
      staleDesc ? `S2，重做系统单 ${id} 受换版或退役影响的蓝图来源物化条目（${staleDesc}）。` : `S2，为系统单 ${id} 生成蓝图来源物化信封。`,
      [
        `${paths.materialsRel}（当前材料已确认）`,
        ...(staleDesc ? [`已失效的物化条目：${staleDesc}`] : []),
        `${paths.extensionDir}/devops/base/skills/story/rules/inbox_import.md`,
      ],
      [`保持未失效条目的 ID、原件与权威，按有效决定迁移、补入或排除受影响条目后写出 ${paths.featureRel}/blueprint/requirement-source-materialization.json。`],
      '确有依据的固定历史版本可继续采用；未采用库存加入不重写物化。',
      `${cli} import --feature ${id} --scope ${paths.featureRel}/AR/story-src/scope-items.json --component <组件标识>`);
  }
  if (s.stage === 'S2') {
    return renderCard(`S2，完成 ${id} 读会/取材定界、材料确认与蓝图来源物化。`, [`${paths.materialsRel} 及阅读稿；有会议读 phases/meeting-read.md`, `${paths.extensionDir}/devops/base/skills/story/rules/inbox_import.md`],
      ['材料确认入 state.json，系统/蓝图条目按原生校验生成来源物化。'], '无会议材料跳过读会；已确认同基线材料直接复用。', `${cli} next --feature ${id}`);
  }
  if (s.stage === 'S3') {
    const cmdS3 = s.rebuild_command ? s.rebuild_command
      : s.next === 'review --prepare --new' && s.replace_command ? s.replace_command
        : s.next === 'review --receive'
          ? `${cli} review --feature ${id} --target blueprint --receive --task ${s.q_task || '<任务md路径>'} --provider ${s.q_provider || '<本轮独立提供者>'} --completion '<HOST_COMPLETION_JSON>' --receipt '<RAW_RECEIPT_JSON>'`
          : (['review --prepare', 'review --admit'].includes(s.next) ? `${cli} ${s.next} --feature ${id}` : `${cli} next --feature ${id}`);
    const s3Inputs = s.next === 'review --prepare --new'
      ? [
        ...(s.q_task ? [`待处置质询任务：${s.q_task}（报告：${s.q_report}，盘面报告：${s.q_report_present ? (s.q_integrity_ok ? '在盘但违反原生报告合同不可直接收件' : '在盘但任务原件损坏不可直接收件') : '尚未写入'}，provider：${s.q_provider || '<本轮独立提供者>'}）`] : []),
        ...(Array.isArray(s.q_integrity_problems) ? s.q_integrity_problems.map(p => `不匹配项：${p}`) : []),
        `${paths.extensionDir}/devops/base/hooks/blueprint/reviewer.md（独审四态与质询规程）`,
      ]
      : s.q_action === 'wait_or_dispatch'
        ? [
          ...(s.q_task ? [`待执行或待回件的质询任务：${s.q_task}（预期报告：${s.q_report}，当前尚未落盘，provider：${s.q_provider || '<本轮独立提供者>'}）`] : []),
          ...(s.invocation_check_guidance ? [s.invocation_check_guidance] : []),
          `${paths.extensionDir}/devops/base/hooks/blueprint/reviewer.md（独审四态与质询规程）`,
        ]
      : s.next === 'review --receive'
      ? [
        ...(s.q_task ? [`待收质询任务：${s.q_task}（报告：${s.q_report}，盘面报告：${s.q_report_present ? (s.q_report_receivable ? '已落盘且结构可收' : '已落盘待核') : '尚未写入'}，provider：${s.q_provider || '<本轮独立提供者>'}）`] : []),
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
    const s3Outputs = s.next === 'review --prepare --new'
      ? ['当前待收质询任务原件已损坏，无法直接执行 review --receive：先恢复原任务/候选/累计原字节再回到收件，或确已终止且无法恢复时执行下方 --prepare --new 命令保留原件并显式替代该失效轮。']
      : s.next === 'review --receive'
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
    if (s.outcome === 'blocked' && Array.isArray(s.adopted_gaps) && s.adopted_gaps.length) {
      return renderCard(
        `S4，${s.reason || `${id} 采用来源存在缺口，当前阻断且不写入正文`}`,
        [`${paths.materialsRel}`, `${paths.featureRel}/blueprint/component-blueprint.yaml`, ...s.adopted_gaps.map(g => `来源缺口（${g.kind}，责任=${g.return_to || 'story'}）：${g.reason}`)],
        ['按责任位置恢复缺失/损坏原件或补齐本单正式采用行，核实无误后再重新检查进入成文。'],
        '仅缺备选库存不阻断；本单明确无适用材料可继续。',
        `${cli} ${s.next || 'import'} --feature ${id}`,
      );
    }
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
        ? (s.next_public_command || (s.review_task
          ? storyReceiveCommand(paths, s.review_task, s.review_report || 'reply.md')
          : `${cli} review --receive --feature ${id} --task <实际待收task路径> --completion '{"invocation":"<调用标识>","state":"completed"}' --receipt '{"status":"ok","report_path":"reply.md","sha256":"<64位小写hex>","blocker_count":<整数>}' --executor <独立读者或会话标识>`))
        : `${cli} ${s.next} --feature ${id}`;
    if (s.review_task) {
      const pendingGoal = s.reason ? `S4，${s.reason}` : `S4，处置待收审查任务 ${s.review_task}。`;
      const pendingInputs = [
        `待处置审查任务：${s.review_task}${s.review_report ? `（报告：${s.review_report}${s.report_status ? `，状态=${s.report_status}` : ''}）` : ''}`,
        ...(s.invocation_check_guidance ? [`调用核实与处置指引：${s.invocation_check_guidance}`] : []),
      ];
      const pendingOutputs = s.report_receivable
        ? ['任务返回后，先用本任务、原始终止回执和报告接收结论，再按报告决定改哪里。否决也交回。先保留并接收真实结论。只因阅读过程失效且没有实质否决时，说明依据并重做独读。有实质否决先按原件处理。']
        : [s.invocation_check_guidance || `原任务 ${s.review_task} 尚未取得可收终稿：先向原派发会话核实原调用是否未派、运行中或已终止，未取得真实终止与完整终稿前不执行 review --receive。`];
      return renderCard(
        pendingGoal,
        pendingInputs,
        pendingOutputs,
        '待处置审查任务未收件或未有据撤回前，不覆盖原任务、不重派、不直接登记。',
        s.report_receivable ? nextCmd : `${cli} status --feature ${id} --json`,
      );
    }
    const goal = s.next === 'project' ? `S4，在已准入蓝图上先生成 ${id} 十章骨架。`
      : s.next === 'check' ? `S4，直接在 ${paths.featureRel}/AR/story.md 完成全部十章并过正式 check。`
        : s.next.startsWith('review --prepare --figure ') ? `S4，${id} 的增强 SVG 已就绪，请传入真实制作者身份派发独立单图复核。`
          : `S4，完成 ${id} 独立审查与正式登记。`;
    return renderCard(goal,
      [`${paths.extensionDir}/devops/base/skills/story/phases/story-write.md`, `${paths.extensionDir}/devops/base/skills/story/contracts/story-chapters.json（十章读者问题与成文起点）`, bpCanonical, `${paths.featureRel}/blueprint/component-blueprint.review.md（同版蓝图）`, ...summary.cardLines],
      [
        `按十章合同与读者问题直接在 ${paths.featureRel}/AR/story.md` + ' 写全正文并过 `check`；从读者要做的动作写起，沿正式图走查确认难追且重排有益时制作同 ID 增强 SVG，事实写反回 `AR/story.md` 改正式 Mermaid；任务返回后，先用本任务、原始终止回执和报告接收结论，再按报告决定改哪里。否决也交回。先保留并接收真实结论。只因阅读过程失效且没有实质否决时，说明依据并重做独读。有实质否决先按原件处理。完成独审与单图复核后 `publish --register`。',
      ],
      '能追清的正式图直接保留 Mermaid；无独立读者时可用 `review --prepare --reader unavailable --reason ...` 披露首稿。',
      nextCmd);
  }
  if (s.stage === 'update') {
    if (s.outcome === 'wait' && s.question?.startsWith('update-base-')) {
      const optList = (Array.isArray(s.options) ? s.options : [])
        .map(o => `\`${o.key ?? o}\`（${o.label ?? ''}）`).join('；');
      return renderCard(
        `update（${s.update_round?.id || '?'}），等待有权人确认评审件共同底稿 B（question=${s.question}）。`,
        [`${paths.stateRel} 待答问题（question=${s.question}，basis=${s.basis}）`,
          ...(s.prompt ? [`问题原文：${s.prompt}`] : []),
          ...(optList ? [`可核候选与选项：${optList}`] : [])],
        [`按用户真实答复写入四字段 JSON 运行 \`decide\`（选具体 candidate_ref 或 \`none\`），随后运行 \`${cli} update --feature ${id} --action prepare --result ${s.update_round?.requested_result || '<materials|documents>'}\` 固定 B。`],
        '无证明不虚构 B；选 none 保留 L/H 原件为未决。',
        `${cli} decide --feature ${id} --input ${paths.featureRel}/AR/story-src/answer-input.json`,
      );
    }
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
function buildS6TaskCard(paths, s) {
  const cli = paths.cliCommand, id = paths.feature;
  const routingSentence = S6_ROUTING_SENTENCE;
  if (s.parent_run) {
    return renderCard(
      `S6，${routingSentence} 父单 \`${id}\` 已有整单原生运行（run_id=${s.parent_run.run_id}）。`,
      [`${paths.featureRel}/blueprint/component-blueprint.yaml`, ...(s.status_command ? [`原生状态查询：\`${s.status_command}\``] : [])],
      [`已有整单原生运行持有者（run_id=${s.parent_run.run_id}，adapter=${s.parent_run.adapter || '缺失'}）；先按整单原生入口继续，不另开 CU 准备。`],
      '子运行继承整单请求与 adapter；未建子任务时不投影到各 CU。',
      s.next_public_command || `${cli} status --feature ${id} --json`,
    );
  }
  const units = Array.isArray(s.progression?.units) ? s.progression.units : [];
  const stateByFid = new Map((s.cu_states ?? []).map(c => [c.unit?.feature_id, c]));
  const cuLines = units.length
    ? units.map(u => {
      const st = stateByFid.get(u.feature_id);
      const tag = st ? ` [${st.state}${st.phase ? `:${st.phase}` : ''}${st.state === 'blocked' && st.reason ? ` (${st.reason})` : ''}]` : '';
      return `- ${u.feature_id}${tag}`;
    })
    : ['- 当前蓝图暂无已接受活动 CU（0 CU）'];

  if (s.outcome === 'complete') {
    const artLine = Array.isArray(s.openable_artifacts) && s.openable_artifacts.length
      ? [`可直接打开查看的交付产物：${s.openable_artifacts.join('、')}`]
      : [s.request_scope_only ? '独立请求已按点名范围交齐。' : '所有活动 CU 已完成施工、验证与组件级收尾，可核对各自归档产出。'];
    const recLine = Array.isArray(s.pending_receipt_projections) && s.pending_receipt_projections.length
      ? [`人读回执投影待补（不撤销已提交原生闭环）：${s.pending_receipt_projections.map(p => `${p.phase}:${p.receipt_path}（${p.status}）`).join('、')}`]
      : [];
    const compLine = s.component_closure
      ? [`组件级关闭：${s.component_closure.verdict}（${s.component_closure.canonical_path}）`]
      : [];
    return renderCard(
      `S6，${s.reason || (s.request_scope_only ? `${id} 独立请求已完成点名范围交付` : `${id} 全部活动施工单位已完成施工、验证与收尾`)}（${routingSentence}）`,
      [`${paths.featureRel}/blueprint/component-blueprint.yaml`, ...cuLines],
      [...artLine, ...compLine, ...recLine],
      '不越权写远端；远端归档仅由用户主动发起 `/story archive <AR>`。',
      `${cli} status --feature ${id} --json`,
    );
  }
  if (s.next === 'check-component-closure') {
    return renderCard(
      `S6，${s.reason || `${id} 待执行原生组件级关闭`}（${routingSentence}）`,
      [`${paths.featureRel}/blueprint/component-blueprint.yaml`, ...cuLines],
      [
        ...(s.openable_artifacts?.length ? [`已核实的交付产物：${s.openable_artifacts.join('、')}`] : []),
        '按原生 `check-component-closure.ts --write` 生成并核验组件关闭结果，保留原生已披露降级。',
      ],
      '未核过组件关闭时不提前返回 done。',
      s.next_public_command || `npx ts-node framework/harness/scripts/check-component-closure.ts --project-root . --blueprint ${id} --write --json`,
    );
  }
  if (s.outcome === 'blocked') {
    return renderCard(
      `S6 阻断：${s.reason || '存在原生阻断，需回责任方处理'}`,
      [`${paths.featureRel}/blueprint/component-blueprint.yaml`, ...cuLines],
      [
        `责任方：${s.owner || 'design'}；须先修复上述原生或复用缺口，不得强行推进施工。`,
        ...(s.openable_artifacts?.length ? [`其余仍有效的已核产物：${s.openable_artifacts.join('、')}`] : []),
      ],
      '作用域未通过原生核验时不新建 run，不假报完成。',
      `${cli} status --feature ${id} --json`,
    );
  }
  if (s.next === 'check:change-unit') {
    return renderCard(
      `S6，${s.reason || `为 ${id} 核对设计交接与活动 CU 准备状态`}（${routingSentence}）`,
      [`${paths.featureRel}/blueprint/component-blueprint.yaml`, ...cuLines],
      ['按原生 `check-change-unit.ts` 完成准备门与候选接收；若属合法无 CU 需求止于设计交接，不可造假 CU。'],
      '无已接受 CU 时止于原生准备核对。',
      s.next_public_command || `npx ts-node framework/harness/scripts/check-change-unit.ts --project-root . --blueprint ${id} --readiness --json`,
    );
  }
  const cur = s.current_cu_state ?? null;
  const cuFid = s.current_cu || '';
  const fRes = cur?.resolved ?? null;
  const curPhase = s.current_phase || '';
  if (s.next === 'prepare-scope-input') {
    const b = s.unit_brief ?? {};
    const briefLines = [
      `当前就绪 CU：${cuFid}`,
      ...(b.purpose ? [`目的：${b.purpose}`] : []),
      ...(b.non_goals?.length ? [`非目标：${b.non_goals.join('；')}`] : []),
      ...(b.touches?.length ? [`工程触点：${b.touches.flatMap(t => (t.write_refs?.length ? t.write_refs : [t.design_ref || t.owner])).filter(Boolean).join('、')}`] : []),
      ...(b.design_refs?.length ? [`设计对象：${b.design_refs.join('、')}`] : []),
      ...(b.acceptance_ids?.length ? [`验收编号：${b.acceptance_ids.join('、')}`] : []),
      ...(b.blueprint_path ? [`蓝图原件：${b.blueprint_path}`] : []),
      `${paths.featureRel}/AR/story.md（已登记 Story 原件）`,
      ...cuLines,
    ];
    return renderCard(
      `S6，${routingSentence} 当前就绪 CU \`${cuFid}\` 尚未准备候选范围。`,
      briefLines,
      [
        S6_DECIDE_GUIDANCE,
        `研发主会话按实际工作与逐项应交结果调用 \`${cli} dispatch --feature ${cuFid} --story-feature ${id} --prepare-only --requested-phases <阶段逗号列表> --requested-results <逐项结果>\`（涉及用户可见行为影响判断时一并传入 \`--impact-behavior-change\` / \`--impact-reason\` / \`--impact-basis\`）。`,
      ],
      '已有候选、冻结或运行时不再索取本组首次参数。',
      `${cli} status --feature ${id} --json`,
    );
  }
  if (s.next === 'prepare-run') {
    const pinHint = LAUNCH_PIN_FLAGS.map(f => `\`${f}\``).join(' / ');
    return renderCard(
      `S6，${routingSentence} CU \`${cuFid}\` 候选作用域已就绪，待以真实宿主绑定创建 attended 运行。`,
      [`${paths.featureRel}/blueprint/component-blueprint.yaml`, ...(cur?.requirement_path ? [`已绑定请求原件：${cur.requirement_path}`] : []), ...cuLines],
      [`由当前前台显式传入 \`--adapter\` 与适用的原生启动锁定参数（支持 ${pinHint}）调用 \`${cli} dispatch --feature ${cuFid} --story-feature ${id} --prepare-only\` 获取可执行 \`--prepare-run --run-mode attended\` 命令。`],
      '已有候选不再重制短请求，不凭业务内容推断模型。',
      `${cli} status --feature ${id} --json`,
    );
  }
  const nextCmd = s.next_public_command || `${cli} status --feature ${id} --json`;
  const goalDesc = `S6，${routingSentence} 当前 CU \`${cuFid}\`${curPhase ? `（当前动作/阶段：${curPhase}）` : ''}。`;
  const inputs = [
    ...(cur?.scope_owner === 'run' && s.status_command ? [`原生 run 状态查询：\`${s.status_command}\``] : []),
    `${paths.extensionDir}/devops/base/hooks/shared/knowledge-task.mjs（裸原生 CU 只读 --read-obligations）`,
    ...cuLines,
  ];
  const outputs = cur?.scope_owner === 'run'
    ? [`CU \`${cuFid}\` 已有活跃 run（run_id=${s.current_run_id}）；沿原生 \`goal-mode-entry.ts --next\` 继续当前 run，禁止跳回 Story 状态。`]
    : fRes?.scope === 'frozen'
      ? [`CU \`${cuFid}\` 已冻结（owner=${fRes.scope_owner ?? 'feature'}，phase_chain=${JSON.stringify(fRes.phase_chain ?? [])}，requested_results=${JSON.stringify(fRes.requested_results ?? [])}）；沿当前原生 \`harness-runner.ts\` 执行 \`${curPhase}\` 后按 \`--execute-verifier\` / \`--sync-closure\` 闭环，该 CU 交齐后再推进下一 CU。`]
      : [`CU \`${cuFid}\` 独立候选已就绪（\`feature.yaml\`）；执行下方冻结命令（\`--freeze-scope\`）后进入当前阶段推进，禁止重复 \`--prepare-scope\`。`];
  return renderCard(
    goalDesc,
    inputs,
    outputs,
    '同源可复用阶段跳过；空链有有效工程结果时直接计完成，缺请求产物时按真实缺口停止交回。',
    nextCmd,
  );
}

  if (s.stage === 'S6') return buildS6TaskCard(paths, s);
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
  let curState = loaded.state;
  if (!loaded.exists) {
    fs.mkdirSync(paths.inboxDir, { recursive: true });
    fs.mkdirSync(paths.srcDir, { recursive: true });
    if (!fs.existsSync(paths.inboxReadmePath) && fs.existsSync(INBOX_README_TEMPLATE)) fs.copyFileSync(INBOX_README_TEMPLATE, paths.inboxReadmePath);
    curState = { schema: 1, feature: paths.feature };
    atomicWriteJson(paths.statePath, curState);
    initialized = true;
  }
  const bpCache = { designRead: null, bpDoc: null };
  const evaluated = evaluateStatus(paths, curState, { ...opts, _bpCache: bpCache });
  return { ...evaluated.summary, initialized, card: buildTaskCard(paths, evaluated.derived, bpCache) };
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
  for (const kind of ['keep']) {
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
