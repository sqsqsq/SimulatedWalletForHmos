// 只读观察已受理的原请求。仅沿 Maison 的正式接续与所属关系找当前运行。
import { createHash } from 'node:crypto';
import { execFileSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import * as fs from 'node:fs';
import { createRequire } from 'node:module';
import * as path from 'node:path';
import { pathToFileURL } from 'node:url';

const AUTHOR_METHODS = new Set(['coding', 'ut', 'testing']);
const LEGACY_PHASES = new Set(['spec', 'plan', 'review']);

const rawArgs = process.argv.slice(2);
const [rootArg = '', blueprintId = '', phaseList = ''] = rawArgs;
const root = path.resolve(rootArg || '.');
let targetFeature = '';
const sourceRequests = [];
const publicationRequests = [];
let storyInitiated = false;
let explicitRunId = '';
for (let i = 3; i < rawArgs.length; i += 1) {
  if (rawArgs[i] === '--feature') { targetFeature = String(rawArgs[i + 1] ?? '').trim(); i += 1; }
  else if (rawArgs[i] === '--run-id') { explicitRunId = String(rawArgs[i + 1] ?? '').trim(); i += 1; }
  else if (rawArgs[i] === '--source-request') sourceRequests.push(rawArgs[++i]);
  else if (rawArgs[i] === '--publication-request') publicationRequests.push(rawArgs[++i]);
  else if (rawArgs[i] === '--expected-results') { i += 1; }
  else if (rawArgs[i] === '--story-initiated') storyInitiated = true;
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
  // 只读核实隔离安装与固定发布树（或离线显式候选），核验先于加载受检代码。
  const cwd = fileURLToPath(new URL('../../', import.meta.url));
  const overrideRaw = process.env.STORY_TEST_FRAMEWORK_ROOT;
  if (overrideRaw !== undefined) {
    const cleaned = String(overrideRaw).trim();
    if (!cleaned || !path.isAbsolute(cleaned) || !fs.existsSync(cleaned)) {
      throw new Error('离线候选 STORY_TEST_FRAMEWORK_ROOT 无效或不存在');
    }
    const overrideRoot = fs.realpathSync(cleaned);
    const demoRoot = fs.realpathSync(path.join(cwd, 'demo'));
    if (overrideRoot === demoRoot || overrideRoot.startsWith(demoRoot + path.sep)) {
      throw new Error('离线候选 STORY_TEST_FRAMEWORK_ROOT 不得直接指向 demo/');
    }
    const expectedPath = path.join(overrideRoot, 'RELEASE-MANIFEST.json');
    const sidecarPath = path.join(overrideRoot, 'RELEASE-MANIFEST.sha256');
    if (!fs.existsSync(expectedPath) || !fs.existsSync(sidecarPath)) {
      throw new Error('离线候选缺少 RELEASE-MANIFEST.json 或 RELEASE-MANIFEST.sha256');
    }
    const expectedBuf = fs.readFileSync(expectedPath);
    const manifestSha = createHash('sha256').update(expectedBuf).digest('hex');
    const sidecarToken = fs.readFileSync(sidecarPath, 'utf8').trim().split(/\s+/)[0];
    if (!sidecarToken || sidecarToken !== manifestSha) {
      throw new Error('离线候选 RELEASE-MANIFEST.sha256 与发布清单摘要不符');
    }
    const actualManifestBuf = fs.readFileSync(path.join(frameworkRoot, 'RELEASE-MANIFEST.json'));
    if (!expectedBuf.equals(actualManifestBuf)) {
      throw new Error('隔离工程发布清单与离线候选不符');
    }
    const release = JSON.parse(expectedBuf.toString('utf8'));
    for (const entry of (release.files ?? []).filter(row => row.path.startsWith('harness/'))) {
      const actual = createHash('sha256').update(fs.readFileSync(path.join(frameworkRoot, entry.path))).digest('hex');
      if (actual !== entry.sha256) throw new Error('离线候选文件漂移：' + entry.path);
    }
    out.framework_pin = {
      mode: 'offline_candidate_override',
      framework_root: overrideRoot,
      manifest_sha256: manifestSha,
      version: release.version ?? null,
      source_commit: release.source_commit ?? null,
    };
  } else {
    const pin = JSON.parse(fs.readFileSync(path.join(cwd, 'test/config/framework-under-test.json'), 'utf8'));
    const git = (...args) => execFileSync('git', args, { cwd, encoding: 'utf8', windowsHide: true });
    const tree = git('rev-parse', pin.release_commit + ':' + pin.framework_path).trim();
    if (tree !== pin.tree_oid || pin.local_patch) throw new Error('固定发布树或本地补丁与本次受检包不符');
    const expected = git('cat-file', 'blob', tree + ':RELEASE-MANIFEST.json');
    if (expected !== fs.readFileSync(path.join(frameworkRoot, 'RELEASE-MANIFEST.json'), 'utf8')) {
      throw new Error('隔离工程发布清单与固定包不符');
    }
    const release = JSON.parse(expected);
    for (const entry of release.files.filter(row => row.path.startsWith('harness/'))) {
      const actual = createHash('sha256').update(fs.readFileSync(path.join(frameworkRoot, entry.path))).digest('hex');
      if (actual !== entry.sha256) throw new Error('固定包文件漂移：' + entry.path);
    }
    out.framework_pin = { tree_oid: tree, release_commit: pin.release_commit, source_commit: release.source_commit };
  }
  const ext = readConfigSafe(projectRoot).paths?.extension_dir ?? 'doc/extensions';
  const access = path.resolve(projectRoot,ext,'devops/base/hooks/shared/framework-access.mjs');
  const accessPath = fs.existsSync(access) && fs.realpathSync(access).startsWith(fs.realpathSync(projectRoot)+path.sep)
    ? access : null;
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
    run_id: disp.runId,
    completionEligible: disp.completionEligible === true,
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
  if (!featureId || !reqRunId) return { runId: null, source: null, projection: null };
  const projectRoot = native.root, frameworkRoot = native.frameworkRoot;
  const util = name => native.module('scripts/utils/' + name + '.ts');
  const submitted = util('goal-manifest').loadGoalRunManifestFromRun(projectRoot, reqRunId,
    { feature: featureId, featuresDir: featuresDirRel });
  const manifest = util('delivery-origin').originalDeliveryForManifest(projectRoot, submitted) ?? submitted;
  const { run_id: runId, feature } = manifest;
  if (feature !== featureId) throw new Error('受理的原单身份与被测需求不符');
  const events = util('goal-runner-phase').loadAuthoritativeEvents(path.join(projectRoot, manifest.report_dir, 'events.jsonl'));
  const end = util('goal-runner-phase').resolveEffectiveRunEnd(events);
  const start = events.find(e => e.type === 'work_unit_start');
  const initial = util('goal-manifest').isInitialDesignManifest(manifest);
  const work = util('work-unit-completion');
  const owned = initial ? work.readWorkUnitOwnedRuns(projectRoot, manifest) : new Map();
  const input = { projectRoot, frameworkRoot, manifest };
  const design = util('initial-design-delivery');
  const source = initial ? design.readInitialDesignSource(projectRoot, frameworkRoot, manifest) : null;
  if (storyInitiated && initial && source?.intake && !source.originGap)
    storyRequest = {source, options:design.initialDesignRequestOptions(projectRoot,frameworkRoot,manifest)};
  const intent = source?.intake?.design_intent;
  const target = intent?.source_only ? 'source_only' : intent?.design_only ? 'design'
    : initial && design.initialDesignVerificationOnly(manifest) ? 'verification' : end?.completion_target;
  const run = {
    kind: initial ? 'initial_design_delivery' : 'goal_run', feature, run_id: runId,
    request_run_id: reqRunId, completion_target: target,
    run_end: end && { run_id: end.run_id, status: end.status, completion_target: end.completion_target },
    direct: start?.completion_target === 'direct', owned_runs: Object.fromEntries(owned),
    origin_gap: source?.originGap,
  };
  if (initial) {
    const raw = design.projectInitialDesignDelivery(input);
    if (raw.run_id !== runId || raw.feature !== feature) throw new Error('读取期间原生交付身份发生变化');
    return { runId, source: 'original_request', projection: {
      ...run, status: raw.status, stage: raw.stage, complete: raw.complete, next_action: raw.next_action,
      issues: raw.issues, publication: raw.publication, halt_reason: raw.halt_reason,
      interruption: raw.interruption, recovery: raw.recovery, current: raw.current,
      current_disposition: projectDisposition(raw.current_disposition),
    } };
  }
  const { resolveWorkflowSpec, workflowForExistingRun } = native.module('workflow-loader.ts');
  const workflow = workflowForExistingRun(resolveWorkflowSpec(projectRoot, { frameworkRoot }), manifest, frameworkRoot, projectRoot);
  const snap = util('goal-progress').buildLiveGoalStatusSnapshot({ ...input, workflow, featuresDir: featuresDirRel, feature, runId });
  const evidence = work.readWorkUnitCompletion(projectRoot, feature, runId);
  return { runId, source: 'accepted_run', projection: {
    ...run, status: snap.status, run_disposition: snap.run_disposition, run_wait_kind: snap.run_wait_kind,
    complete: evidence?.completionEligible === true, issues: evidence?.reasons ?? [],
    current_disposition: projectDisposition(evidence),
  } };
}

function observeUnit(native, row, runId) {
  if (!runId) return;
  const work = native.module('scripts/utils/work-unit-completion.ts');
  const creation = native.module('scripts/utils/goal-run-creation.ts');
  const events = creation.loadAuthoritativeRunEvents(native.root, row.feature_id, runId);
  const source = creation.resolveEffectiveScopeSource(native.root, row.feature_id, runId);
  const current = work.readWorkUnitCompletion(native.root, row.feature_id, runId);
  row.work_unit_evidence = projectDisposition(current);
  const methods = (source?.scope.phase_chain ?? []).filter(p => AUTHOR_METHODS.has(p));
  row.scope = { status: source ? 'frozen' : 'not_frozen', run_id: runId, phase_chain: methods,
    source: source?.source, completion_target: source?.scope.completion_target,
    requested_results: source?.scope.requested_results ?? [] };
  const checks = current?.candidateSha256
    ? work.readCurrentWorkUnitTools(native.root, row.feature_id, runId, events, current.candidateSha256) : [];
  const author = events.some(e => e.type === 'agent_invoke_start' && e.phase === 'work-unit-author');
  for (const method of new Set([...methods, ...phases])) {
    const tool = checks.filter(t => t.operation === method).at(-1);
    if (tool) row.phases[method] = { kind: 'tool', invoke_id: tool.invoke_id, successful: tool.successful };
    else if (method === 'coding' && author) row.phases[method] = { kind: 'author', accepted: current?.completionEligible === true };
    else row.phases[method] = { kind: methods.includes(method) ? 'unobserved' : 'not_in_scope' };
  }
}

const cfg = readConfigSafe(root);
const featuresDirRel = typeof cfg?.paths?.features_dir === 'string' && cfg.paths.features_dir.trim()
  ? cfg.paths.features_dir.trim() : 'doc/features';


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

// 明确传 --source-request 的仅取件请求才核 source_only 与 publication=unspecified；不再按 storyInitiated 猜测集合归属。
for (const rel of new Set(sourceRequests)) {
  try {
    const requestFile = path.resolve(root, rel);
    const request = JSON.parse(fs.readFileSync(requestFile, 'utf8'));
    const intake = request.intake_context;
    const intent = intake.design_intent;
    if (!intent.source_only || intent.publication !== 'unspecified' || intent.source.locator !== feature
        || request.external_source.user_id !== intent.evidence.user_id) throw new Error('原请求未授权仅取本单');
    const context = { projectRoot: root, frameworkRoot: native.frameworkRoot, requestFile,
      reportDir: path.dirname(requestFile), blueprintId: intent.blueprint_id, intake };
    const material = native.module('scripts/utils/design-source-acquisition.ts').verifyExternalDesignSource(
      context, request.external_source);
    const users = (intake.user_messages ?? [intake.user]).map(user => user.text);
    const inputs = request.requirement_sources.filter(ref => {
      const file = path.resolve(root, ref);
      return path.dirname(file) === context.reportDir && path.basename(file).startsWith('user-')
        && users.includes(fs.readFileSync(file, 'utf8'));
    });
    (out.sources ??= []).push({ request_file: rel, external_source: request.external_source, inputs,
      files: [...material.items.map(row => row.source_ref.split('#')[0]), ...material.materialSources] });
  } catch (error) {
    out.problems.push('原生取件未通过复核：' + error.message);
  }
}

let storyRequest;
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
      const retired = native.module('scripts/utils/component-closure-inputs.ts').retiredChangeUnitIds(native.root, blueprintId);
      const activeUnits = admitted ? cuPath.enumerateCanonicalChangeUnits(native.root, blueprintId)
        .filter(u => !retired.has(u.changeUnit.change_unit_id)).map(u => ({
        change_unit_id: u.changeUnit.change_unit_id,
        feature_id: cuPath.deriveChangeUnitFeatureId(blueprintId, u.changeUnit.change_unit_id),
        path: path.relative(native.root, path.dirname(u.canonicalPath)).replace(/\\/g, '/'),
      })) : [];
      read = {
        status: 'ok', blueprint: checked.blueprint,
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

// 先解析独立/受管成文原请求（与是否存在蓝图解耦），再读原生出版态与验收编号。
function discoverDirectDesignRequests() {
  if (access?.findManagedDesignRequests) {
    try {
      const rows = access.findManagedDesignRequests(root, { feature: blueprintId || feature });
      return [...new Set(rows.map(r => r.request_file).filter(Boolean))];
    } catch {
      return [];
    }
  }
  const reqRoot = path.join(root, 'doc', 'reports', 'request');
  if (!fs.existsSync(reqRoot)) return [];
  const found = [];
  try {
    for (const entry of fs.readdirSync(reqRoot, { withFileTypes: true })) {
      if (!entry.isDirectory()) continue;
      const cand = path.join(reqRoot, entry.name, 'component-design', 'request.json');
      if (!fs.existsSync(cand)) continue;
      try {
        const doc = JSON.parse(fs.readFileSync(cand, 'utf8'));
        const subj = doc?.blueprint?.blueprint_id ?? doc?.intake_context?.design_intent?.blueprint_id
          ?? doc?.external_source?.locator ?? doc?.intake_context?.design_intent?.source?.locator ?? null;
        if (subj && (subj === feature || subj === blueprintId)) {
          found.push(path.relative(root, cand).replace(/\\/g, '/'));
        }
      } catch {}
    }
  } catch {}
  return [...new Set(found)];
}

function resolveStoryRequest({ allowDiscoverDirect = false } = {}) {
  if (storyRequest) return { ok: true, request: storyRequest, source_kind: 'goal_run' };
  if (explicitRunId) {
    return { ok: false, gap: '当前运行缺少可核实的原设计请求' };
  }
  const explicitPubs = [...new Set(publicationRequests)];
  if (explicitPubs.length > 1) {
    return { ok: false, gap: '本次有多份独立交稿请求，无法唯一定位原件' };
  }
  const candidates = explicitPubs.length
    ? explicitPubs
    : (allowDiscoverDirect ? discoverDirectDesignRequests() : []);
  if (!candidates.length) {
    return { ok: false, gap: null };
  }
  if (candidates.length !== 1) {
    return { ok: false, gap: '存在多份同主体独立请求，无法唯一定位原件，请显式指定 --publication-request' };
  }
  const util = name => native.module('scripts/utils/' + name + '.ts');
  const options = {
    projectRoot: root,
    frameworkRoot: native.frameworkRoot,
    blueprintId: blueprintId || feature,
    requestFile: candidates[0],
  };
  const source = util('automatic-request').prepareDesignRequest({ ...options, readonly: true });
  if (!source.intake || source.originGap) {
    return { ok: false, gap: '本次独立交稿的原请求不可核' };
  }
  storyRequest = { options, source };
  return { ok: true, request: storyRequest, source_kind: 'direct_request' };
}

// 短设计只能用本次原请求核准的子集。完整设计读取同单、已准入正式对象的类型化验收。直接微型无蓝图时明确无适用编号。
function storyAcceptance(reqState) {
  const source = storyRequest?.source;
  const bpPolicy = source?.intake?.policy?.blueprint ?? null;
  if ((!blueprintId || read.status === 'missing') && source && (bpPolicy === 'none' || bpPolicy === 'trivial')) {
    return { applicable: false, gap: '直接微型请求无适用蓝图验收编号' };
  }
  if (!blueprintId || blueprintId !== feature || read.status !== 'ok' || read.blueprint?.blueprint_id !== feature) {
    return { gap: reqState?.gap || '没有可核实的同单正式设计' };
  }
  const util = name => native.module('scripts/utils/' + name + '.ts');
  if (explicitRunId && (!storyRequest || out.delivery_projection?.feature !== feature)) {
    return { gap: '当前运行缺少可核实的原设计请求' };
  }
  if (!explicitRunId && publicationRequests.length && !storyRequest) {
    return { gap: reqState?.gap || '本次独立交稿的原请求不可核' };
  }
  if (source?.intake.policy.blueprint === 'compact') {
    const file = source.requestFile;
    const original = fs.readFileSync(file, 'utf8');
    if (!util('design-publication').compactPublicationBound(storyRequest.options)
        || fs.readFileSync(file, 'utf8') !== original) {
      return { gap: '短蓝图缺本单同版验收绑定' };
    }
    return { ids: JSON.parse(original).blueprint.acceptance_ids, source: storyRequest.options.requestFile };
  }
  const bp = read.blueprint;
  if (!read.admitted || bp.review_summary?.admission?.status !== 'pass') return { gap: '完整设计尚未准入' };
  if (source) {
    const scope = util('blueprint-requirement-traceability').currentScopeItems(bp);
    if (!source.currentScopeItems.length || source.currentScopeItems.some(item => !scope.some(entry =>
      entry.item_id === item.item_id && entry.source_ref === item.source_ref && entry.source_sha256 === item.source_sha256))) {
      return { gap: '完整设计和本单当前来源不一致' };
    }
  }
  const { acceptance } = util('blueprint-skill-projection').selectBlueprintRequestContent(bp);
  const ids = new Set(['criteria', 'boundaries', 'performance'].flatMap(key =>
    Array.isArray(acceptance?.[key]) ? acceptance[key].map(item => item.id).filter(id => typeof id === 'string' && id.trim()) : []));
  return ids.size ? { ids: [...ids], source: read.canonical_path } : { gap: '正式设计未列可核的验收编号' };
}

const shouldObserveDirectPub = storyInitiated || publicationRequests.length > 0 || !out.delivery_projection;
if (shouldObserveDirectPub) {
  let reqState = { ok: false, gap: null };
  try { reqState = resolveStoryRequest({ allowDiscoverDirect: !storyInitiated && !publicationRequests.length && !out.delivery_projection }); }
  catch (error) { reqState = { ok: false, gap: '原请求不可核 ' + error.message }; }

  try {
    const util = name => native.module('scripts/utils/' + name + '.ts');
    const pub = util('design-publication');
    if (storyRequest?.options && typeof pub.readPublicationCompletion === 'function') {
      const desc = typeof pub.describeDesignPublication === 'function' ? pub.describeDesignPublication(storyRequest.options) : null;
      const comp = pub.readPublicationCompletion(storyRequest.options);
      const pending = typeof pub.publicationArchivePending === 'function' ? Boolean(pub.publicationArchivePending(storyRequest.options)) : false;
      const reviewRequired = Boolean(desc?.review_required);
      let pubDoc = null;
      try {
        const pubFile = path.join(path.dirname(storyRequest.source.requestFile), 'publication.json');
        if (fs.existsSync(pubFile)) pubDoc = JSON.parse(fs.readFileSync(pubFile, 'utf8'));
      } catch {
        pubDoc = null;
      }
      // 本版独立审读已证必须来自宿主真实审读判词（review.verdict.status === 'ready' 且非 incomplete），不能由 archived 反推，无审读要求时不记已审
      const reviewVerified = Boolean(reviewRequired && comp?.complete && !pubDoc?.review?.incomplete && pubDoc?.review?.verdict?.status === 'ready');
      let state = 'pending';
      if (!comp?.required) state = 'not_required';
      else if (comp.complete && comp.result?.status === 'archived') state = 'archived';
      else if (comp.complete && comp.result?.status === 'local') state = reviewVerified ? 'local_reviewed' : 'local_unreviewed';
      const reqRel = path.relative(root, path.resolve(root, storyRequest.options.requestFile)).replace(/\\/g, '/');
      const acceptedInvocations = [];
      if (comp?.required && comp?.complete) {
        const acceptedAuthorInv = String(pubDoc?.draft?.author_invocation ?? pubDoc?.author?.invoke_id ?? '').trim();
        if (acceptedAuthorInv) {
          acceptedInvocations.push({ role: 'design-publication-author', invoke_id: acceptedAuthorInv });
        }
        const acceptedReviewInv = String(pubDoc?.review?.invoke_id ?? '').trim();
        if (reviewVerified && acceptedReviewInv) {
          acceptedInvocations.push({ role: 'design-publication-verifier', invoke_id: acceptedReviewInv });
        }
      }
      let attachments = [];
      try {
        const artifactsMod = native.module('scripts/utils/story-publication-artifacts.ts');
        if (pubDoc?.draft && typeof artifactsMod?.storyArchiveAttachments === 'function') {
          attachments = artifactsMod.storyArchiveAttachments(pubDoc.draft) ?? [];
        }
      } catch {
        attachments = (pubDoc?.draft?.resources ?? []).filter(r => r?.remote_name && r?.sha256);
      }
      out.story_publication = {
        request_file: reqRel,
        source: reqState.source_kind || 'direct_request',
        state,
        required: Boolean(comp?.required),
        complete: Boolean(comp?.complete),
        authoritative_completion: true,
        review_required: reviewRequired,
        review_verified: reviewVerified,
        archive_pending: pending,
        output_root: desc?.output_root ?? pubDoc?.output_root ?? null,
        document: comp?.result?.document ?? desc?.document ?? pubDoc?.draft?.document?.path ?? null,
        result_status: comp?.result?.status ?? null,
        accepted_invocations: acceptedInvocations,
        attachments: attachments.map(a => ({ path: a.path ?? null, remote_name: a.remote_name, sha256: a.sha256 })),
      };
    } else if (reqState.gap) {
      out.story_publication = { state: 'unreadable', error: reqState.gap };
    } else if (!storyInitiated && !out.delivery_projection) {
      out.story_publication = { state: 'unknown', error: 'missing_native_request' };
    }
  } catch (error) {
    out.story_publication = { state: 'unreadable', error: String(error?.message ?? error) };
  }

  if (storyInitiated) {
    try { out.story_acceptance = storyAcceptance(reqState); }
    catch (error) { out.story_acceptance = { gap: '本单验收依据不可读 ' + error.message }; }
  }
}

if (read.status === 'ok' && read.admitted) {
  const cuPath = native.module('scripts/utils/change-unit-path.ts');
  const gate = native.module('scripts/utils/change-unit-design-gate.ts');
  const { readFeatureFrozenScope, currentFeatureScopeTransfer } = native.module('scripts/utils/feature-execution-scope.ts');

  for (const unit of read.units ?? []) {
    const loaded = cuPath.loadCanonicalChangeUnit(native.root, blueprintId, unit.change_unit_id);
    const design = gate.validateChangeUnitDesign(native.root, loaded.changeUnit);
    const ownedId = out.delivery_projection?.owned_runs?.[unit.feature_id];
    const row = {
      change_unit_id: unit.change_unit_id,
      feature_id: unit.feature_id,
      feature_path: unit.path,
      design: { verdict: String(design.verdict), issues: (design.issues ?? []).map(i => i.id) },
      scope: null,
      work_unit_evidence: null,
      phases: {},
    };
    try {
      const record = !explicitRunId && readFeatureFrozenScope(native.root, unit.feature_id);
      observeUnit(native, row, ownedId ?? (record ? currentFeatureScopeTransfer(record)?.run_id : undefined));
      row.scope ??= { status: 'not_frozen' };
    } catch (error) {
      row.scope = { status: 'invalid', detail: error.message };
      out.problems.push(unit.feature_id + ' 原单关联或验收原件不可核：' + error.message);
    }
    out.units.push(row);
  }
}

// 只有受理投影可以证明整单关闭。无原单时，蓝图只给出已知待办。
if (!out.delivery_projection && read.status === 'ok' && !read.admitted) {
  out.work_remaining = true;
  out.work_remaining_reasons = ['blueprint_not_admitted'];
}
process.stdout.write(JSON.stringify(out));
