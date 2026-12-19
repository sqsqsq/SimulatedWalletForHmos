/**
 * 用例终点的原生事实 —— 只读，给 `end_target.py` 判终点用（Maison 3.1 口径）。
 *
 * 只使用当次隔离工程内的固定包只读接口（`<root>/framework/harness`）：
 * 1. 先核 `<root>/framework/harness/package.json` 与 `scripts/goal-status.ts` 存在且可读，缺身份或不可读时报告不可核，
 *    不从维护仓、最近目录或产品私有状态拼答案；
 * 2. 原单运行从本单 `<feature>/goal-runs/<run_id>` 读取原生 `goal-status --json` 同源投影（`projectInitialDesignDelivery`
 *    或 `buildLiveGoalStatusSnapshot` + `assessFeature`），只投影已有字段（`kind / status / complete / completion_target /
 *    next_action / issues / publication / current_disposition`），不假设宿主投影带 `work_unit_summary`；
 * 3. 另沿实际被接受的目标引用只读核查蓝图准入、活动施工单位原件与工作单元完成/验证原件；
 * 4. 脱离旧 S1–S6 `PHASE_DOC`（`spec.md` / `plan.md`）和 `AR/story-src/state.json` 交付门，作者方法至多识别
 *    `coding` / `ut` / `testing`。全程零写盘。
 *
 * 用法：node observe_target.mjs <工程根> <蓝图 id，可为空> <逗号分隔阶段，可为空> [--settle] [--feature <id>] [--run-id <id>] [--expected-results <列表>]
 */
import * as fs from 'node:fs';
import { createRequire } from 'node:module';
import * as path from 'node:path';
import { pathToFileURL } from 'node:url';

const AUTHOR_METHODS = new Set(['coding', 'ut', 'testing']);
const LEGACY_PHASES = new Set(['spec', 'plan', 'review']);

const rawArgs = process.argv.slice(2);
const [rootArg = '', blueprintId = '', phaseList = ''] = rawArgs;
const root = path.resolve(rootArg || '.');
let settle = false;
let targetFeature = '';
let explicitRunId = '';
for (let i = 3; i < rawArgs.length; i += 1) {
  if (rawArgs[i] === '--settle') settle = true;
  else if (rawArgs[i] === '--feature') { targetFeature = String(rawArgs[i + 1] ?? '').trim(); i += 1; }
  else if (rawArgs[i] === '--run-id') { explicitRunId = String(rawArgs[i + 1] ?? '').trim(); i += 1; }
  else if (rawArgs[i] === '--expected-results') { i += 1; }
  else if (rawArgs[i] === '--story-initiated') { /* 兼容旧调用参数，3.1 不再依赖 state.json 硬门 */ }
}

const requestedPhases = phaseList.split(',').map(s => s.trim()).filter(Boolean);
const legacyPhases = requestedPhases.filter(p => LEGACY_PHASES.has(p));
const phases = requestedPhases.filter(p => AUTHOR_METHODS.has(p));
const feature = targetFeature || blueprintId;

const out = {
  framework_verified: false,
  framework_root: null,
  feature,
  blueprint_id: blueprintId,
  run_id: null,
  run_id_source: null,
  delivery_projection: null,
  blueprint: null,
  units: [],
  standalone_scope: null,
  materials: null,
  work_remaining: null,
  work_remaining_reasons: [],
  ...(legacyPhases.length ? { legacy_phases: legacyPhases } : {}),
  problems: [],
};

if (legacyPhases.length) {
  out.problems.push(`检测到已退场的旧阶段参数（${legacyPhases.join(', ')}）：Maison 3.1 观测不再依赖 spec/plan/review 阶段文档`);
}

function readConfigSafe(projectRoot) {
  try {
    return JSON.parse(fs.readFileSync(path.join(projectRoot, 'framework.config.json'), 'utf8'));
  } catch {
    return {};
  }
}

function loadIsolatedNative(projectRoot) {
  const frameworkRoot = path.join(projectRoot, 'framework');
  const harness = path.join(frameworkRoot, 'harness');
  const pkgPath = path.join(harness, 'package.json');
  const goalStatusPath = path.join(harness, 'scripts', 'goal-status.ts');
  if (!fs.existsSync(pkgPath) || !fs.existsSync(goalStatusPath)) {
    throw new Error(`被测隔离工程缺少固定包只读接口（${path.relative(projectRoot, goalStatusPath).replace(/\\/g, '/')}）`);
  }
  const accessCandidates = [
    path.join(projectRoot, 'doc', 'extensions', 'devops', 'base', 'hooks', 'shared', 'framework-access.mjs'),
    path.join(projectRoot, 'doc', 'extensions', 'base', 'hooks', 'shared', 'framework-access.mjs'),
  ];
  const accessPath = accessCandidates.find(p => fs.existsSync(p)) ?? null;
  const req = createRequire(pkgPath);
  req('ts-node').register({ project: path.join(harness, 'tsconfig.json'), transpileOnly: true });
  return {
    root: projectRoot,
    frameworkRoot,
    harness,
    accessPath,
    module: rel => req(path.join(harness, ...rel.split('/'))),
  };
}

function inspectMaterialsReadOnly(projectRoot, featuresDirRel, featureId) {
  if (!featureId) {
    return {
      has_batch: false, inbox_files: [], materials_json: false, fetched_json: false,
      has_blueprint: false, has_goal_runs: false, has_state_json: false, has_publish_json: false,
    };
  }
  const fDir = path.join(projectRoot, ...featuresDirRel.split(/[\\/]/).filter(Boolean), featureId);
  const inboxDir = path.join(fDir, 'inbox');
  const inboxFiles = [];
  const walkInbox = (dir) => {
    if (!fs.existsSync(dir)) return;
    for (const ent of fs.readdirSync(dir, { withFileTypes: true })) {
      if (ent.name.startsWith('.')) continue;
      const full = path.join(dir, ent.name);
      if (ent.isDirectory()) {
        if (dir === inboxDir && ent.name === 'review') continue;
        walkInbox(full);
      } else if (ent.isFile() && ent.name.toLowerCase() !== 'readme.md') {
        inboxFiles.push(path.relative(inboxDir, full).replace(/\\/g, '/'));
      }
    }
  };
  walkInbox(inboxDir);
  const materialsJson = fs.existsSync(path.join(fDir, 'AR', 'story-src', 'materials.json'));
  const fetchedJson = fs.existsSync(path.join(fDir, 'AR', 'story-src', 'fetched.json'));
  const materialsDir = path.join(fDir, 'materials');
  let batchFiles = [];
  if (fs.existsSync(materialsDir) && fs.statSync(materialsDir).isDirectory()) {
    const walkMat = (dir) => {
      for (const ent of fs.readdirSync(dir, { withFileTypes: true })) {
        if (ent.name.startsWith('.')) continue;
        const full = path.join(dir, ent.name);
        if (ent.isDirectory()) walkMat(full);
        else if (ent.isFile()) batchFiles.push(path.relative(materialsDir, full).replace(/\\/g, '/'));
      }
    };
    walkMat(materialsDir);
  }
  const bpFile = path.join(fDir, 'blueprint', 'component-blueprint.yaml');
  const goalRunsDir = path.join(fDir, 'goal-runs');
  let hasGoalRuns = false;
  if (fs.existsSync(goalRunsDir) && fs.statSync(goalRunsDir).isDirectory()) {
    hasGoalRuns = fs.readdirSync(goalRunsDir, { withFileTypes: true }).some(e => e.isDirectory());
  }
  return {
    has_batch: inboxFiles.length > 0 || batchFiles.length > 0 || materialsJson || fetchedJson,
    inbox_files: inboxFiles.sort(),
    batch_files: batchFiles.sort(),
    materials_json: materialsJson,
    fetched_json: fetchedJson,
    has_blueprint: fs.existsSync(bpFile),
    has_goal_runs: hasGoalRuns,
    has_state_json: fs.existsSync(path.join(fDir, 'AR', 'story-src', 'state.json')),
    has_publish_json: fs.existsSync(path.join(fDir, 'AR', 'story-src', 'publish.json')),
  };
}

function projectWorkUnitResults(results) {
  if (!Array.isArray(results)) return undefined;
  return results.map(r => ({
    status: r?.status ?? 'unknown',
    ...(r?.expectation_number !== undefined ? { expectation_number: r.expectation_number } : {}),
    ...(typeof r?.actual === 'string' ? { actual: r.actual } : {}),
    evidence: Array.isArray(r?.evidence) ? r.evidence : [],
    ...(r?.expectation?.source_ref ? { source_ref: r.expectation.source_ref } : {}),
  }));
}

function projectDisposition(disp) {
  if (!disp || typeof disp !== 'object') return null;
  const base = {
    completionEligible: Boolean(disp.completionEligible),
    ...(disp.verdict !== undefined ? { verdict: disp.verdict } : {}),
    reasons: Array.isArray(disp.reasons) ? disp.reasons : [],
    ...(typeof disp.candidateSha256 === 'string' ? { candidateSha256: disp.candidateSha256 } : {}),
    ...(typeof disp.verificationComplete === 'boolean' ? { verificationComplete: disp.verificationComplete } : {}),
  };
  if (Array.isArray(disp.workUnitResults)) base.workUnitResults = projectWorkUnitResults(disp.workUnitResults);
  if (Array.isArray(disp.qualityDefects)) base.qualityDefects = disp.qualityDefects;
  if (Array.isArray(disp.qualitySuggestions)) base.qualitySuggestions = disp.qualitySuggestions;
  return base;
}

function observeGoalStatusProjection(native, featuresDirRel, featureId, reqRunId) {
  if (!featureId) return { runId: null, source: null, projection: null, error: null };
  const goalRunsDir = path.join(native.root, ...featuresDirRel.split(/[\\/]/).filter(Boolean), featureId, 'goal-runs');
  if (!fs.existsSync(goalRunsDir) || !fs.statSync(goalRunsDir).isDirectory()) {
    return { runId: null, source: null, projection: null, error: null };
  }
  const { resolveLatestRunId, buildLiveGoalStatusSnapshot } = native.module('scripts/utils/goal-progress.ts');
  const { isInitialDesignManifest, loadGoalRunManifestFromRun } = native.module('scripts/utils/goal-manifest.ts');
  const { projectInitialDesignDelivery } = native.module('scripts/utils/initial-design-delivery.ts');
  const { resolveWorkflowSpec, workflowForExistingRun } = native.module('workflow-loader.ts');
  const { assessFeature, assessmentReasons } = native.module('scripts/utils/feature-assessment.ts');
  const { loadFrameworkConfig } = native.module('config.ts');

  let runId = reqRunId || '';
  let source = reqRunId ? 'explicit' : null;
  if (!runId) {
    runId = resolveLatestRunId(native.root, featuresDirRel, featureId) || '';
    if (runId) source = 'resolved';
  }
  if (!runId) return { runId: null, source: null, projection: null, error: null };

  const manifestFile = path.join(goalRunsDir, runId, 'manifest.json');
  if (!fs.existsSync(manifestFile)) {
    return { runId, source, projection: null, error: `goal-runs/${runId}/manifest.json 不存在` };
  }

  const manifest = loadGoalRunManifestFromRun(native.root, runId, { feature: featureId, featuresDir: featuresDirRel });
  if (isInitialDesignManifest(manifest)) {
    const raw = projectInitialDesignDelivery({ projectRoot: native.root, frameworkRoot: native.frameworkRoot, manifest });
    return {
      runId: raw.run_id ?? runId,
      source,
      error: null,
      projection: {
        kind: raw.kind,
        feature: raw.feature,
        run_id: raw.run_id,
        status: raw.status,
        stage: raw.stage,
        complete: Boolean(raw.complete),
        ...(raw.completion_target !== undefined ? { completion_target: raw.completion_target } : {}),
        next_action: raw.next_action,
        issues: Array.isArray(raw.issues) ? raw.issues : [],
        ...(raw.publication !== undefined ? { publication: raw.publication } : {}),
        ...(raw.halt_reason !== undefined ? { halt_reason: raw.halt_reason } : {}),
        ...(raw.interruption !== undefined ? { interruption: raw.interruption } : {}),
        ...(raw.recovery !== undefined ? { recovery: raw.recovery } : {}),
        current_disposition: projectDisposition(raw.current_disposition),
      },
    };
  }

  const cfg = loadFrameworkConfig(native.root);
  const baseWf = resolveWorkflowSpec(native.root, { config: cfg, frameworkRoot: native.frameworkRoot });
  const wf = workflowForExistingRun(baseWf, manifest, native.frameworkRoot, native.root);
  const snap = buildLiveGoalStatusSnapshot({
    projectRoot: native.root, manifest, workflow: wf, featuresDir: featuresDirRel, feature: featureId, runId,
  });
  let assessed = null;
  let assessErr = null;
  try {
    assessed = assessFeature(native.root, featureId, { frameworkRoot: native.frameworkRoot, runId });
  } catch (e) {
    assessErr = String(e?.message ?? e);
  }
  const reasons = assessed ? (assessmentReasons(assessed) ?? []) : (assessErr ? [assessErr] : []);
  return {
    runId,
    source,
    error: null,
    projection: {
      kind: 'goal_run',
      feature: featureId,
      run_id: runId,
      status: snap.status,
      run_disposition: snap.run_disposition,
      ...(snap.run_wait_kind !== undefined ? { run_wait_kind: snap.run_wait_kind } : {}),
      complete: Boolean(assessed?.complete),
      issues: reasons,
    },
  };
}

function completionEvidence(native, featureId, phase, runId) {
  const res = { summary: false, closure: false, verdict: null };
  try {
    const { featurePhaseReportsDir } = native.module('config.ts');
    const dir = featurePhaseReportsDir(native.root, featureId, phase);
    const file = dir ? path.join(dir, 'summary.json') : null;
    if (file && fs.existsSync(file)) {
      const doc = JSON.parse(fs.readFileSync(file, 'utf8'));
      const runMatches = runId ? doc.run_id === runId : !doc.run_id;
      res.summary = doc.phase === phase && doc.feature === featureId && runMatches;
      if (typeof doc.verdict === 'string') res.verdict = doc.verdict;
      const receiptOk = doc.receipt_status === undefined || doc.receipt_status === 'passed';
      res.closure = doc.closure_status === 'closed' && receiptOk;
    }
  } catch {
    res.summary = false; res.closure = false; res.verdict = null;
  }
  return { ...res, missing: [...(res.summary ? [] : ['summary']), ...(res.closure ? [] : ['closure_status'])] };
}

function phaseFacts31(native, featureId, scope, phase, runId, events) {
  const verdict = events.filter(e => e.type === 'phase_verdict' && e.phase === phase).at(-1);
  const ev = completionEvidence(native, featureId, phase, runId);
  if (scope.phase_chain.includes(phase) || verdict) {
    if (verdict && verdict.verdict !== 'PASS') ev.verdict = verdict.verdict;
    const entry = {
      kind: 'executed',
      completion: { summary: ev.summary, closure: ev.closure, verdict: ev.verdict ?? null, missing: ev.missing },
    };
    if (settle && ev.summary && ev.closure) {
      const { recomputePhaseEvidenceStaleness } = native.module('scripts/utils/phase-evidence-manifest.ts');
      const { computeRunRequirementSha } = native.module('scripts/utils/fidelity-shared.ts');
      const reqSha = computeRunRequirementSha(native.root, featureId, runId);
      const [fresh] = recomputePhaseEvidenceStaleness(native.root, featureId, [phase], {
        frameworkRoot: native.frameworkRoot,
        ...(runId ? { runId } : {}),
        ...(reqSha != null ? { currentRequirementSha: reqSha } : {}),
      });
      entry.freshness = { verdict: fresh?.verdict ?? 'missing', changed_paths: fresh?.changed_paths ?? [] };
    }
    return entry;
  }
  const ownedObls = (scope.obligations ?? []).filter(o => o.owner_phase === phase);
  const reused = (scope.reused_phases ?? []).find(r => r.phase === phase);
  const required = ownedObls.filter(o => o.applicability === 'required');
  if (!required.length && !reused) {
    return ownedObls.length ? { kind: 'not_applicable', obligations: ownedObls.map(o => o.id) } : { kind: 'not_in_scope' };
  }
  const ids = new Set([...required.map(o => o.id), ...(reused?.obligation_ids ?? [])]);
  const { executionScopeEvidenceIssues } = native.module('scripts/utils/verify-feature-completion.ts');
  return {
    kind: 'satisfied',
    obligations: [...ids],
    unsatisfied: required.filter(o => !o.satisfied_by?.length).map(o => o.id),
    issues: executionScopeEvidenceIssues(native.root, featureId, scope, ids, runId),
  };
}

function observeUnitCompletion(native, featuresDirRel, unit) {
  const goalRunsDir = path.join(native.root, ...featuresDirRel.split(/[\\/]/).filter(Boolean),
    ...native.module('scripts/utils/feature-identity.js').featureRelativePath(unit.feature_id).split(/[\\/]/), 'goal-runs');
  if (!fs.existsSync(goalRunsDir) || !fs.statSync(goalRunsDir).isDirectory()) return null;
  try {
    const { resolveLatestRunId } = native.module('scripts/utils/goal-progress.ts');
    const runId = resolveLatestRunId(native.root, featuresDirRel, unit.feature_id);
    if (!runId) return null;
    const { readWorkUnitCompletion } = native.module('scripts/utils/work-unit-completion.ts');
    if (typeof readWorkUnitCompletion === 'function') {
      const comp = readWorkUnitCompletion(native.root, unit.feature_id, runId);
      if (comp) return { run_id: runId, ...projectDisposition(comp) };
    }
  } catch (e) {
    return { error: String(e?.message ?? e) };
  }
  return null;
}

const cfg = readConfigSafe(root);
const featuresDirRel = typeof cfg?.paths?.features_dir === 'string' && cfg.paths.features_dir.trim()
  ? cfg.paths.features_dir.trim() : 'doc/features';
out.materials = inspectMaterialsReadOnly(root, featuresDirRel, feature);

let native = null;
try {
  native = loadIsolatedNative(root);
  out.framework_verified = true;
  out.framework_root = path.relative(root, native.frameworkRoot).replace(/\\/g, '/') || 'framework';
} catch (e) {
  out.problems.push(String(e?.message ?? e));
  process.stdout.write(JSON.stringify(out));
  process.exit(0);
}

// 1. 原生 goal-status 投影（只读）
try {
  const gs = observeGoalStatusProjection(native, featuresDirRel, feature, explicitRunId);
  out.run_id = gs.runId;
  out.run_id_source = gs.source;
  out.delivery_projection = gs.projection;
  if (gs.error) out.problems.push(gs.error);
} catch (e) {
  out.problems.push(`读取原生 goal-status 投影失败：${String(e?.message ?? e)}`);
}

// 2. 蓝图与活动施工单位原件（只读）
let access = null;
if (native.accessPath) {
  try {
    access = await import(pathToFileURL(native.accessPath).href);
  } catch {
    access = null;
  }
}

let read = { status: 'missing', admitted: false, projection: null, canonical_path: null, issues: [], units: [] };
if (blueprintId) {
  if (access?.readBlueprint) {
    read = access.readBlueprint(root, blueprintId, 'draft');
  } else {
    try {
      const bpPaths = native.module('scripts/utils/component-blueprint-path.ts');
      const bpCheck = native.module('scripts/check-component-blueprint.ts');
      const bpRev = native.module('scripts/utils/blueprint-review-materialization.ts');
      const cuPath = native.module('scripts/utils/change-unit-path.ts');
      const checked = bpCheck.checkCanonicalComponentBlueprint(native.root, blueprintId);
      const admitted = !(checked.issues ?? []).some(i => i?.severity === 'BLOCKER');
      let projStatus = 'missing';
      try {
        const revPath = bpPaths.componentBlueprintReviewPath(native.root, blueprintId);
        if (fs.existsSync(revPath)) {
          const src = bpRev.loadBlueprintReviewSource(native.root, blueprintId);
          const diffs = bpRev.blueprintReviewDifferences(fs.readFileSync(revPath, 'utf8'), src);
          projStatus = diffs.length === 0 ? 'valid' : 'stale';
        }
      } catch { projStatus = 'invalid'; }
      const activeUnits = admitted ? (cuPath.enumerateCanonicalChangeUnits(native.root, blueprintId) ?? []).filter(u => u?.changeUnit?.status !== 'retired').map(u => ({
        change_unit_id: u.changeUnit.change_unit_id,
        feature_id: `${blueprintId}--${u.changeUnit.change_unit_id}`,
        path: path.relative(native.root, path.dirname(u.canonicalPath)).replace(/\\/g, '/'),
      })) : [];
      read = {
        status: 'ok',
        admitted,
        projection: { status: projStatus },
        canonical_path: path.relative(native.root, checked.canonicalPath).replace(/\\/g, '/'),
        issues: checked.issues ?? [],
        units: activeUnits,
      };
    } catch (e) {
      read = {
        status: e?.code === 'component_blueprint_missing' ? 'missing' : 'invalid',
        admitted: false, projection: null, canonical_path: null,
        issues: [{ code: e?.code ?? 'error', message: String(e?.message ?? e) }],
        units: [],
      };
    }
  }
}

const issueText = (issues) => (issues ?? []).map(i => `${i.code ?? i.id ?? '问题'}：${i.message ?? ''}`);
out.blueprint = {
  status: read.status,
  admitted: Boolean(read.admitted),
  projection: read.projection?.status ?? null,
  canonical_path: read.canonical_path ?? null,
  issues: issueText(read.issues),
};

if (read.status === 'ok' && read.admitted) {
  const cuPath = native.module('scripts/utils/change-unit-path.ts');
  const gate = native.module('scripts/utils/change-unit-design-gate.ts');
  const { readFeatureFrozenScope, currentFeatureScopeTransfer } = native.module('scripts/utils/feature-execution-scope.ts');
  const { resolveEffectiveScopeSource, loadAuthoritativeRunEvents } = native.module('scripts/utils/goal-run-creation.ts');

  for (const unit of read.units ?? []) {
    const loaded = cuPath.loadCanonicalChangeUnit(native.root, blueprintId, unit.change_unit_id);
    const design = gate.validateChangeUnitDesign(native.root, loaded.changeUnit);
    const row = {
      change_unit_id: unit.change_unit_id,
      feature_id: unit.feature_id,
      feature_path: unit.path,
      design: { verdict: String(design.verdict), issues: (design.issues ?? []).map(i => i.id) },
      scope: null,
      work_unit_evidence: observeUnitCompletion(native, featuresDirRel, unit),
      phases: {},
    };
    let source = null;
    let events = [];
    try {
      const record = readFeatureFrozenScope(native.root, unit.feature_id);
      const unitRunId = record ? (currentFeatureScopeTransfer(record)?.run_id || undefined) : undefined;
      source = resolveEffectiveScopeSource(native.root, unit.feature_id, unitRunId);
      if (source?.run_id) events = loadAuthoritativeRunEvents(native.root, unit.feature_id, source.run_id);
    } catch (e) {
      row.scope = { status: 'invalid', detail: String(e?.message ?? e) };
    }
    if (source && !row.scope) {
      row.scope = {
        status: 'frozen',
        source: source.source,
        ...(source.run_id ? { run_id: source.run_id } : {}),
        completion_target: source.scope.completion_target ?? null,
        phase_chain: (source.scope.phase_chain ?? []).filter(p => AUTHOR_METHODS.has(p)),
        requested_results: Array.isArray(source.scope.requested_results) ? [...source.scope.requested_results] : [],
      };
      const effectiveMethods = [...new Set([...row.scope.phase_chain, ...phases])].filter(p => AUTHOR_METHODS.has(p));
      for (const method of effectiveMethods) {
        row.phases[method] = phaseFacts31(native, unit.feature_id, source.scope, method, source.run_id ?? undefined, events);
      }
    } else if (!row.scope) {
      row.scope = { status: 'not_frozen' };
    }
    out.units.push(row);
  }
}

// 3. 合成只读 work_remaining（仅据原生投影与蓝图/单元事实，不依赖 end_at）
if (out.delivery_projection) {
  const dp = out.delivery_projection;
  if (dp.kind === 'initial_design_delivery') {
    const completeDelivery = dp.complete === true && dp.status === 'COMPLETED' && dp.next_action === 'delivery_completed';
    out.work_remaining = !completeDelivery;
    out.work_remaining_reasons = completeDelivery ? [] : (dp.issues?.length ? dp.issues : [`initial_design_${dp.status}_${dp.next_action}`]);
  } else {
    out.work_remaining = !dp.complete;
    out.work_remaining_reasons = dp.complete ? [] : (dp.issues?.length ? dp.issues : [`goal_run_${dp.status}`]);
  }
} else if (read.status === 'ok' && !read.admitted) {
  out.work_remaining = true;
  out.work_remaining_reasons = ['blueprint_not_admitted'];
} else if (read.status === 'ok' && read.admitted) {
  const unitIssues = out.units.filter(u => u.design?.verdict !== 'constructable' || u.work_unit_evidence?.completionEligible !== true);
  out.work_remaining = out.units.length === 0 ? true : unitIssues.length > 0;
  out.work_remaining_reasons = out.units.length === 0
    ? ['no_active_change_units']
    : unitIssues.map(u => `${u.change_unit_id}: ${u.design?.verdict !== 'constructable' ? 'design_not_constructable' : 'work_unit_incomplete'}`);
} else {
  out.work_remaining = null;
  out.work_remaining_reasons = out.problems.length ? out.problems : ['no_native_delivery_record'];
}

process.stdout.write(JSON.stringify(out));
