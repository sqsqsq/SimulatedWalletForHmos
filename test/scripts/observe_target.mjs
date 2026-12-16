/**
 * 用例终点的原生事实 —— 只读，给 `end_target.py` 判终点用。
 *
 * 读的是被测工程里装好的扩展（`doc/extensions/hooks/shared/framework-access.mjs`）：蓝图读取与准入、评审投影、活动施工单位，
 * 再经它加载原生模块逐施工单位取设计可施工判定与当前权威执行范围：
 * - 逐 CU 复用原生 `readFeatureFrozenScope → currentFeatureScopeTransfer → resolveEffectiveScopeSource` 取当前权威，
 *   不从 `goal-runs/` 目录名猜最新，也不用进程级全局 `MAISON_GOAL_RUN_ID` 覆盖已冻结或其他 CU；
 * - 阶段在有效 `phase_chain` 里或该权威 run 已有真实 `phase_verdict`（本次执行）：核原生报告目录里的同身份 summary
 *   （feature、phase 及 run_id 与本次权威一致）、closure_status=closed 与回执完整，综合真实 `phase_verdict` 判 verdict；
 *   `--settle` 时按 `recomputePhaseEvidenceStaleness` 核阶段物证仍当前有效；
 * - 无本次执行时：本阶段拥有的义务——必需义务由 `satisfied_by` 承接时，用 `executionScopeEvidenceIssues` 核承接证据仍成立；
 *   全部不适用时如实记为不适用。
 * 不调会写文件的原生入口（如 `deriveDesignPreparationReadiness` 会先原位升版施工单位的蓝图引用、check-receipt 会写回执）。
 *
 * 用法：node observe_target.mjs <工程根> <蓝图 id> <逗号分隔的阶段，可为空> [--settle] [--story-initiated] [--feature <id>] [--expected-results <列表>]
 */
import * as crypto from 'node:crypto';
import * as fs from 'node:fs';
import { pathToFileURL } from 'node:url';
import * as path from 'node:path';

const rawArgs = process.argv.slice(2);
const [root, blueprintId, phaseList = ''] = rawArgs;
let settle = false;
let storyInitiated = false;
let targetFeature = '';
const explicitExpectedResults = [];
for (let i = 3; i < rawArgs.length; i += 1) {
  if (rawArgs[i] === '--settle') settle = true;
  else if (rawArgs[i] === '--story-initiated') storyInitiated = true;
  else if (rawArgs[i] === '--expected-results') {
    for (const part of String(rawArgs[i + 1] ?? '').split(',')) {
      const clean = part.trim();
      if (clean) explicitExpectedResults.push(clean);
    }
    i += 1;
  }
  else if (rawArgs[i] === '--feature') { targetFeature = rawArgs[i + 1] ?? ''; i += 1; }
}
const phases = phaseList.split(',').map(s => s.trim()).filter(Boolean);
const accessPath = [
  path.join(root, 'doc', 'extensions', 'devops', 'base', 'hooks', 'shared', 'framework-access.mjs'),
  path.join(root, 'doc', 'extensions', 'base', 'hooks', 'shared', 'framework-access.mjs'),
  path.join(root, 'doc', 'extensions', 'hooks', 'shared', 'framework-access.mjs'),
].find(p => fs.existsSync(p)) ?? path.join(root, 'doc', 'extensions', 'base', 'hooks', 'shared', 'framework-access.mjs');
const access = await import(pathToFileURL(accessPath).href);

const issueText = (issues) => (issues ?? []).map(i => `${i.code ?? i.id ?? '问题'}：${i.message ?? ''}`);
const out = { blueprint_id: blueprintId, blueprint: null, units: [], standalone_scope: null,
  work_remaining: null, work_remaining_reasons: [], problems: [] };

const read = blueprintId
  ? access.readBlueprint(root, blueprintId, 'draft')
  : { status: 'missing', admitted: false, projection: null, canonical_path: null, issues: [] };
out.blueprint = { status: read.status, admitted: Boolean(read.admitted), projection: read.projection?.status ?? null,
  canonical_path: read.canonical_path ?? null, issues: issueText(read.issues) };

/**
 * 一个阶段的收口证据（只读，fail-safe）：沿 900c `check-receipt.ts` 与 `phase-closure-finalizer.ts` 核当前机器提交——
 * 原生报告目录里的 summary 身份显式吻合（feature、phase、run_id）、closure_status=closed 且机器回执状态未失败
 * （receipt_status 缺省或为 passed）；phase-completion-receipt.md 是提交后的尽力人读投影，不作为 closure 开关。
 * verdict 只记录，完成不等于通过。半写入、旧 run 串用或读不出按未完成。
 */
function completionEvidence(featureId, phase, runId) {
  const res = { summary: false, closure: false, verdict: null, verifier_request: null, verifier_report: null, verifier_subject_id: null };
  try {
    const dir = access.phaseReportsDir(root, featureId, phase);
    const file = dir.dir ? path.join(dir.dir, 'summary.json') : null;
    if (file && fs.existsSync(file)) {
      const doc = JSON.parse(fs.readFileSync(file, 'utf-8'));
      const runMatches = runId ? doc.run_id === runId : !doc.run_id;
      res.summary = doc.phase === phase && doc.feature === featureId && runMatches;
      if (typeof doc.verdict === 'string') res.verdict = doc.verdict;
      const receiptOk = doc.receipt_status === undefined || doc.receipt_status === 'passed';
      res.closure = doc.closure_status === 'closed' && receiptOk;
      if (typeof doc.verifier_request === 'string') res.verifier_request = doc.verifier_request;
      if (typeof doc.verifier_report === 'string') res.verifier_report = doc.verifier_report;
      if (typeof doc.verifier_subject_id === 'string') res.verifier_subject_id = doc.verifier_subject_id;
    }
  } catch {
    res.summary = false; res.closure = false; res.verdict = null;
  }
  return { ...res, missing: [...(res.summary ? [] : ['summary']), ...(res.closure ? [] : ['closure_status'])] };
}

const PHASE_DOC = { spec: 'spec.md', plan: 'plan.md' };

function phaseOwnedArtifacts(native, phase) {
  const names = new Set();
  const resolveKeys = {};
  const manifestMod = native.module('scripts/utils/phase-evidence-manifest.ts');
  for (const list of [
    manifestMod.PHASE_OUTPUT_FILES_BY_PHASE?.[phase],
    manifestMod.PHASE_OPTIONAL_OUTPUT_FILES_BY_PHASE?.[phase],
    manifestMod.PHASE_OPTIONAL_OUTPUT_RELPATHS_BY_PHASE?.[phase],
  ]) {
    for (const rel of list ?? []) {
      const norm = String(rel).replace(/\\/g, '/');
      const name = path.posix.basename(norm);
      names.add(name);
      if (norm !== name) resolveKeys[name] = norm;
    }
  }
  return { names, resolveKeys };
}

/** 对称检查 spec / plan 阶段产物（通过原生 artifact resolver 定位，只读计算存在性、非空与 SHA-256）。 */
function singleArtifactEvidence(rootDir, featureId, docName, expected, frameworkRoot, native, resolveKey = docName) {
  try {
    const { resolveFeatureArtifact } = native.module('config.ts');
    const resolved = resolveFeatureArtifact(rootDir, featureId, resolveKey, { frameworkRoot });
    const rel = path.relative(rootDir, resolved.actualPath).replace(/\\/g, '/');
    const exists = Boolean(resolved.exists && fs.existsSync(resolved.actualPath));
    const buf = exists ? fs.readFileSync(resolved.actualPath) : null;
    const nonEmpty = Boolean(buf && buf.toString('utf-8').trim().length > 0);
    const sha256 = buf ? crypto.createHash('sha256').update(buf).digest('hex') : null;
    return { name: docName, path: rel, exists, non_empty: nonEmpty, sha256, expected };
  } catch (e) {
    return { name: docName, path: null, exists: false, non_empty: false, sha256: null, expected, error: String(e?.message ?? e) };
  }
}

function expectedArtifactsForPhase(rootDir, featureId, phase, expectedOutputs, frameworkRoot, native) {
  const { names: owned, resolveKeys } = phaseOwnedArtifacts(native, phase);
  const out = {};
  if (!owned.size || !Array.isArray(expectedOutputs)) return out;
  for (const item of expectedOutputs) {
    const docName = path.posix.basename(String(item).replace(/\\/g, '/'));
    if (owned.has(docName) && !(docName in out)) {
      out[docName] = singleArtifactEvidence(rootDir, featureId, docName, true, frameworkRoot, native, resolveKeys[docName] ?? docName);
    }
  }
  return out;
}

/** 复用原生 readSignedStageVerifier + loadVerifierEvidenceForSubject + readVerifierMaterialOrNull 核当前阶段的已签独核（支持 spec / plan 全部预期产物）。 */
function signedVerifierEvidence(native, featureId, phase, ev, artifacts) {
  try {
    const { readSignedStageVerifier } = native.module('scripts/utils/stage-verifier-execution.ts');
    const { loadVerifierEvidenceForSubject } = native.module('scripts/utils/verifier-evidence.ts');
    const { readVerifierMaterialOrNull, verifierMaterialFileMatchesCurrent } = native.module('scripts/utils/verifier-material.ts');
    const signed = readSignedStageVerifier(
      { projectRoot: native.root, frameworkRoot: native.frameworkRoot, feature: featureId, phase },
      ev.summary ? { verifier_request: ev.verifier_request ?? undefined, verifier_report: ev.verifier_report ?? undefined,
        verifier_subject_id: ev.verifier_subject_id ?? undefined } : undefined,
    );
    if (!signed) {
      return { ok: false, code: 'signed_request_missing_or_invalid',
        message: `${phase} 缺少有效已签 verifier 请求、材料摘要或 prompt 摘要` };
    }
    const loaded = loadVerifierEvidenceForSubject(native.root, featureId, phase, signed.request.subject_id,
      { frameworkRoot: native.frameworkRoot });
    if (!loaded.ok) {
      return { ok: false, code: loaded.code ?? 'report_invalid', subject_id: signed.request.subject_id,
        message: loaded.message ?? `${phase} 的 verifier 报告未通过原生核验` };
    }
    const evidence = loaded.evidence;
    if (evidence.verdict !== 'PASS' || evidence.blocker_count !== 0) {
      return { ok: false, code: 'verdict_not_pass', subject_id: signed.request.subject_id,
        verdict: evidence.verdict, blocker_count: evidence.blocker_count,
        message: `${phase} 的正式 verifier 结论为 ${evidence.verdict}（blocker=${evidence.blocker_count}）` };
    }
    const toCheck = (Array.isArray(artifacts) ? artifacts : [artifacts]).filter(a => a?.expected);
    if (toCheck.length) {
      const material = readVerifierMaterialOrNull(signed.reportsDir, signed.request.subject_id);
      for (const art of toCheck) {
        const matched = (material?.files ?? []).find(f => f.path === art.path);
        const okMatch = Boolean(
          matched && art.sha256 && (
            typeof verifierMaterialFileMatchesCurrent === 'function'
              ? verifierMaterialFileMatchesCurrent({ projectRoot: native.root, feature: featureId, material, file: art.path })
              : matched.sha256 === art.sha256
          ),
        );
        if (!okMatch) {
          return { ok: false, code: 'material_artifact_mismatch', subject_id: signed.request.subject_id,
            message: `${phase} 已签 verifier 材料未绑定当前 ${art.path} 或摘要不一致` };
        }
      }
    }
    return { ok: true, subject_id: signed.request.subject_id, verdict: evidence.verdict,
      blocker_count: evidence.blocker_count, material_sha256: signed.request.material_sha256,
      request: path.relative(native.root, signed.requestPath).replace(/\\/g, '/'), report: signed.reportRel };
  } catch (e) {
    return { ok: false, code: 'verifier_check_error', message: `${phase} 原生 verifier 证据核验失败：${String(e?.message ?? e)}` };
  }
}

function manifestOutputMatches(native, featureId, phase, artifact) {
  if (!artifact?.path || !artifact.sha256) return false;
  const { loadPhaseEvidenceManifest, evidenceEntryMatchesCurrentFile } = native.module('scripts/utils/phase-evidence-manifest.ts');
  const loaded = loadPhaseEvidenceManifest(native.root, featureId, phase);
  if (!loaded?.integrityOk) return false;
  const entry = (loaded.manifest.outputs ?? []).find(o => o.path === artifact.path);
  if (!entry || !entry.exists) return false;
  if (typeof evidenceEntryMatchesCurrentFile === 'function') {
    return Boolean(evidenceEntryMatchesCurrentFile(native.root, entry, featureId));
  }
  return entry.sha256 === artifact.sha256;
}

/** 逐 CU 确定用于 `resolveEffectiveScopeSource` 的 runId：优先本 CU 转交权威，不拿全局 ID 覆盖别的 CU。 */
function resolveUnitRunId(native, featureId, record, envRunId) {
  if (record) return native.currentFeatureScopeTransfer(record)?.run_id || undefined;
  if (!envRunId) return undefined;
  const runDir = path.join(access.featureDir(root, featureId), 'goal-runs', envRunId);
  return fs.existsSync(runDir) ? envRunId : undefined;
}

/** 一个施工单位一个阶段的原生事实。 */
function phaseFacts(native, featureId, _featurePath, scope, phase, runId, events, frozenAt, extraExpectedResults = explicitExpectedResults) {
  const expectedOutputs = [...new Set([...(scope.requested_results ?? []), ...(extraExpectedResults ?? [])])];
  const verdict = events.filter(e => e.type === 'phase_verdict' && e.phase === phase).at(-1);
  const ev = completionEvidence(featureId, phase, runId);
  const { names: owned } = phaseOwnedArtifacts(native, phase);
  let standalone = false;
  if (!scope.phase_chain.includes(phase) && !verdict && !runId && owned.size
      && ev.summary && ev.closure
      && expectedOutputs.some(item => owned.has(path.posix.basename(String(item).replace(/\\/g, '/'))))) {
    const { loadPhaseEvidenceManifest } = native.module('scripts/utils/phase-evidence-manifest.ts');
    const loadedManifest = loadPhaseEvidenceManifest(native.root, featureId, phase);
    const frozenMs = frozenAt ? Date.parse(frozenAt) : NaN;
    const genMs = loadedManifest?.manifest?.generated_at ? Date.parse(loadedManifest.manifest.generated_at) : NaN;
    if (loadedManifest?.integrityOk && (!Number.isFinite(frozenMs) || (Number.isFinite(genMs) && genMs >= frozenMs))) {
      standalone = true;
    }
  }
  if (scope.phase_chain.includes(phase) || verdict || standalone) {
    if (verdict && verdict.verdict !== 'PASS') ev.verdict = verdict.verdict;
    const entry = { kind: 'executed', ...(standalone ? { standalone: true } : {}),
      completion: { summary: ev.summary, closure: ev.closure, verdict: ev.verdict ?? null, missing: ev.missing ?? [] } };
    if (phase === 'spec' || phase === 'plan') {
      const expectedMap = expectedArtifactsForPhase(native.root, featureId, phase, expectedOutputs, native.frameworkRoot, native);
      entry.expected_artifacts = expectedMap;
      entry.artifact = expectedMap[PHASE_DOC[phase]]
        ?? singleArtifactEvidence(native.root, featureId, PHASE_DOC[phase], false, native.frameworkRoot, native);
      const expectedList = Object.values(expectedMap);
      if (expectedList.length) {
        entry.verifier = signedVerifierEvidence(native, featureId, phase, ev, expectedList);
      }
    }
    if ((settle || standalone) && ev.summary && ev.closure) {
      const { recomputePhaseEvidenceStaleness } = native.module('scripts/utils/phase-evidence-manifest.ts');
      const { computeRunRequirementSha } = native.module('scripts/utils/fidelity-shared.ts');
      const reqSha = computeRunRequirementSha(native.root, featureId, runId);
      const [fresh] = recomputePhaseEvidenceStaleness(native.root, featureId, [phase], { frameworkRoot: native.frameworkRoot,
        ...(runId ? { runId } : {}), ...(reqSha != null ? { currentRequirementSha: reqSha } : {}) });
      entry.freshness = { verdict: fresh?.verdict ?? 'missing', changed_paths: fresh?.changed_paths ?? [] };
      const stalePaths = [];
      for (const art of Object.values(entry.expected_artifacts ?? {})) {
        const manifestOk = manifestOutputMatches(native, featureId, phase, art);
        art.manifest_matches = manifestOk;
        if (!manifestOk && art.path) stalePaths.push(art.path);
      }
      if (entry.freshness.verdict === 'fresh' && stalePaths.length) {
        entry.freshness = { verdict: 'stale', changed_paths: stalePaths };
      }
    }
    return entry;
  }
  const ownedObls = scope.obligations.filter(o => o.owner_phase === phase);
  const reused = (scope.reused_phases ?? []).find(r => r.phase === phase);
  const required = ownedObls.filter(o => o.applicability === 'required');
  if (!required.length && !reused) {
    const base = ownedObls.length ? { kind: 'not_applicable', obligations: ownedObls.map(o => o.id) } : { kind: 'not_in_scope' };
    if (phase === 'spec' || phase === 'plan') {
      const expectedMap = expectedArtifactsForPhase(native.root, featureId, phase, expectedOutputs, native.frameworkRoot, native);
      base.expected_artifacts = expectedMap;
      base.artifact = expectedMap[PHASE_DOC[phase]]
        ?? singleArtifactEvidence(native.root, featureId, PHASE_DOC[phase], false, native.frameworkRoot, native);
    }
    return base;
  }
  const ids = new Set([...required.map(o => o.id), ...(reused?.obligation_ids ?? [])]);
  const proofs = [...required.flatMap(o => o.satisfied_by ?? []), ...(reused?.evidence_refs ?? [])];
  const hasEvidenceProof = proofs.some(ref => ref && typeof ref === 'object' && 'evidence_manifest_aggregate' in ref);
  const missingEvidence = required.some(o => !(o.satisfied_by ?? []).some(ref => ref && typeof ref === 'object' && 'evidence_manifest_aggregate' in ref));
  const proofKind = hasEvidenceProof && !missingEvidence ? 'evidence' : 'definition';
  const { executionScopeEvidenceIssues } = native.module('scripts/utils/verify-feature-completion.ts');
  const sat = { kind: 'satisfied', proof_kind: proofKind, obligations: [...ids],
    unsatisfied: required.filter(o => !o.satisfied_by?.length).map(o => o.id),
    issues: executionScopeEvidenceIssues(native.root, featureId, scope, ids, runId) };
  if (phase === 'spec' || phase === 'plan') {
    const expectedMap = expectedArtifactsForPhase(native.root, featureId, phase, expectedOutputs, native.frameworkRoot, native);
    sat.expected_artifacts = expectedMap;
    sat.artifact = expectedMap[PHASE_DOC[phase]]
      ?? singleArtifactEvidence(native.root, featureId, PHASE_DOC[phase], false, native.frameworkRoot, native);
    if (proofKind === 'evidence') {
      const evRunId = proofs.find(ref => ref && typeof ref === 'object' && 'evidence_manifest_aggregate' in ref)?.run_id || undefined;
      const ev = completionEvidence(featureId, phase, evRunId);
      sat.completion = { summary: ev.summary, closure: ev.closure, verdict: ev.verdict ?? null, missing: ev.missing ?? [] };
      sat.verifier = signedVerifierEvidence(native, featureId, phase, ev, Object.values(expectedMap));
      if (settle) {
        for (const art of Object.values(expectedMap)) {
          art.manifest_matches = manifestOutputMatches(native, featureId, phase, art);
        }
      }
    }
  }
  return sat;
}

function loadNativeScopeModules(native) {
  const { readFeatureFrozenScope, currentFeatureScopeTransfer } = native.module('scripts/utils/feature-execution-scope.ts');
  const { resolveEffectiveScopeSource, loadAuthoritativeRunEvents, loadFrozenExecutionScope, inspectGoalRunCreation } = native.module('scripts/utils/goal-run-creation.ts');
  return {
    readFeatureFrozenScope,
    currentFeatureScopeTransfer,
    resolveEffectiveScopeSource,
    loadAuthoritativeRunEvents,
    loadFrozenExecutionScope,
    inspectGoalRunCreation,
  };
}

function collectEffectivePhases(scope, extraPhases = []) {
  return [...new Set([
    ...(scope?.phase_chain ?? []),
    ...(scope?.obligations ?? []).map(o => o?.owner_phase).filter(Boolean),
    ...(scope?.reused_phases ?? []).map(r => r?.phase).filter(Boolean),
    ...(extraPhases ?? []),
  ])].filter(Boolean);
}

function assessScopeWorkRemaining(
  nativeObj,
  featureId,
  sourceObj,
  scopeErr,
  eventsList,
  nativePhaseMap,
  { unit = null, reqBinding = null, storyFlowRegistered = false, storyFlowIssue = null, inspectGoalRunCreation = null } = {},
) {
  const reasons = [];
  const targetLabel = unit ? `施工单位 ${unit.change_unit_id}` : `原生请求 ${featureId}`;
  if (unit && String(unit.design?.verdict) !== 'constructable') {
    reasons.push(`${targetLabel} 设计判定为 ${unit.design?.verdict ?? 'unknown'}`);
  }
  if (unit && storyInitiated) {
    if (!storyFlowRegistered) {
      reasons.push(storyFlowIssue || 'Story 尚未登记成文，无法核对已登记 AR/story.md 绑定');
    } else if (reqBinding && reqBinding.ok === false) {
      reasons.push(...(reqBinding.issues ?? ['requirement 绑定校验失败']));
    }
  }
  if (scopeErr) {
    if (reasons.length) return { status: 'open', reasons };
    return { status: 'unknown', reasons: [`${targetLabel} 冻结范围读不出：${scopeErr}`] };
  }
  if (!sourceObj) {
    if (unit) {
      reasons.push(`${targetLabel} 执行范围尚未冻结`);
      return { status: 'open', reasons };
    }
    if (reasons.length) return { status: 'open', reasons };
    return { status: 'unknown', reasons: ['蓝图已准入但无活动施工单位且没有可证独立原生请求'] };
  }
  const scope = sourceObj.scope ?? {};
  const chain = Array.isArray(scope.phase_chain) ? scope.phase_chain : [];
  const reqResults = Array.isArray(scope.requested_results) ? scope.requested_results : [];
  const obls = Array.isArray(scope.obligations) ? scope.obligations : [];
  const reusedPhases = Array.isArray(scope.reused_phases) ? scope.reused_phases : [];
  if (!unit && !chain.length && !reqResults.length && !obls.some(o => o?.applicability === 'required') && !reusedPhases.length) {
    return { status: 'unknown', reasons: ['独立原生范围未声明可执行阶段、必达义务或请求产物'] };
  }
  if (!unit && sourceObj.source === 'run' && sourceObj.run_id) {
    try {
      const { loadGoalManifestFromRun } = nativeObj.module('scripts/utils/goal-manifest.ts');
      const inspectCreation = inspectGoalRunCreation ?? nativeObj.module('scripts/utils/goal-run-creation.ts').inspectGoalRunCreation;
      const manifest = loadGoalManifestFromRun(nativeObj.root, sourceObj.run_id, { feature: featureId });
      const creation = inspectCreation(nativeObj.root, manifest, eventsList);
      if (creation.state !== 'complete') {
        reasons.push(`${targetLabel} 所属 run（${sourceObj.run_id}）原生出生身份非 complete（${creation.state}）`);
      }
    } catch (e) {
      reasons.push(`${targetLabel} 读取 run（${sourceObj.run_id}）出生信息失败：${String(e?.message ?? e)}`);
    }
  }
  if (Array.isArray(scope.unresolved) && scope.unresolved.length) {
    reasons.push(...scope.unresolved.map(u => String(u?.reason ?? u?.code ?? u ?? 'scope_unresolved')));
  }
  for (const ph of chain) {
    const pf = nativePhaseMap[ph];
    if (!pf || pf.kind !== 'executed') {
      reasons.push(`${targetLabel} 阶段 ${ph} 未作为执行链阶段完成（${pf?.kind ?? 'missing'}）`);
      continue;
    }
    if (!pf.completion?.summary || !pf.completion?.closure || pf.completion?.verdict !== 'PASS') {
      reasons.push(`${targetLabel} 阶段 ${ph} 原生完成或质量结论未闭合`);
    }
    if (pf.freshness && pf.freshness.verdict !== 'fresh') {
      reasons.push(`${targetLabel} 阶段 ${ph} 物证不再新鲜（${pf.freshness.verdict}）`);
    }
    for (const art of Object.values(pf.expected_artifacts ?? {})) {
      if (!art?.exists || !art?.non_empty) reasons.push(`${targetLabel} 阶段 ${ph} 产物 ${art?.name ?? ''} 缺失或为空`);
      if (art?.manifest_matches === false) reasons.push(`${targetLabel} 阶段 ${ph} 物证清单与产物不一致`);
    }
    if (pf.verifier && !pf.verifier.ok) {
      reasons.push(pf.verifier.message || `${targetLabel} 阶段 ${ph} verifier 未签名通过`);
    }
  }
  for (const ph of [...new Set([...obls.map(o => o?.owner_phase), ...reusedPhases.map(r => r?.phase)].filter(Boolean))]) {
    if (chain.includes(ph)) continue;
    const pf = nativePhaseMap[ph];
    if (!pf) continue;
    if (pf.kind === 'satisfied') {
      if (pf.unsatisfied?.length) reasons.push(`${targetLabel} 阶段 ${ph} 存在未满足义务：${pf.unsatisfied.join('、')}`);
      if (pf.issues?.length) reasons.push(...pf.issues);
      const { names: ownedNames } = phaseOwnedArtifacts(nativeObj, ph);
      const requestedOwned = reqResults.some(item => ownedNames.has(path.posix.basename(String(item).replace(/\\/g, '/'))));
      if (requestedOwned && pf.proof_kind !== 'evidence') {
        reasons.push(`${targetLabel} 阶段 ${ph} 缺少实际阶段产物证据（proof_kind=${pf.proof_kind}）`);
      }
      if (pf.proof_kind === 'evidence') {
        if (!pf.completion?.summary || !pf.completion?.closure || pf.completion?.verdict !== 'PASS') {
          reasons.push(`${targetLabel} 阶段 ${ph} 复用证据未闭合或未通过`);
        }
        if (pf.verifier && !pf.verifier.ok) {
          reasons.push(pf.verifier.message || `${targetLabel} 阶段 ${ph} 复用 verifier 未签名通过`);
        }
        for (const art of Object.values(pf.expected_artifacts ?? {})) {
          if (!art?.exists || !art?.non_empty) reasons.push(`${targetLabel} 阶段 ${ph} 复用产物 ${art?.name ?? ''} 缺失或为空`);
          if (art?.manifest_matches === false) reasons.push(`${targetLabel} 阶段 ${ph} 复用物证清单不一致`);
        }
      }
    }
  }
  if (!chain.length) {
    try {
      const { verifyReusedExecutionScope } = nativeObj.module('scripts/utils/verify-feature-completion.ts');
      const reusedRes = verifyReusedExecutionScope(nativeObj.root, featureId, scope);
      if (!reusedRes?.complete) {
        reasons.push(...(reusedRes?.reasons?.length ? reusedRes.reasons : [`${targetLabel} 空执行链复用校验证据不全`]));
      }
    } catch (e) {
      return { status: 'unknown', reasons: [`${targetLabel} 无法校验空执行链复用证据：${String(e?.message ?? e)}`] };
    }
  } else if (scope.completion_target === 'feature') {
    try {
      const { assessFeature, assessmentReasons } = nativeObj.module('scripts/utils/feature-assessment.ts');
      const { executionCompletionPhases } = nativeObj.module('scripts/utils/execution-scope.ts');
      const assessed = assessFeature(nativeObj.root, featureId, {
        expectedChain: executionCompletionPhases(scope),
        expectedTrack: 'full',
        frameworkRoot: nativeObj.frameworkRoot,
        scope,
      });
      if (!assessed?.complete) {
        reasons.push(...(assessmentReasons(assessed) ?? [`${targetLabel} feature 级收尾未完成`]));
      }
    } catch (e) {
      return { status: 'unknown', reasons: [`${targetLabel} 无法评估 feature 级收尾：${String(e?.message ?? e)}`] };
    }
  }
  return { status: reasons.length ? 'open' : 'closed', reasons };
}

if (read.status === 'ok' && read.admitted) {
  // 活动施工单位由扩展读蓝图时给出（原生枚举、去掉退役的）；这里补原生设计判定与执行范围上的阶段事实
  const native = access.loadNative(root);
  const cuPath = native.module('scripts/utils/change-unit-path.ts');
  const gate = native.module('scripts/utils/change-unit-design-gate.ts');
  const scopeMods = loadNativeScopeModules(native);
  const { readFeatureFrozenScope, currentFeatureScopeTransfer, resolveEffectiveScopeSource, loadAuthoritativeRunEvents, loadFrozenExecutionScope, inspectGoalRunCreation } = scopeMods;
  const helper = { currentFeatureScopeTransfer };
  const envRunId = process.env.MAISON_GOAL_RUN_ID?.trim() || undefined;

  let storyFlowRegistered = false;
  let storyFlowIssue = null;
  let expectedStoryRel = null;
  let expectedStoryBuf = null;
  let expectedStorySha = null;
  let registeredStorySha = null;
  if (storyInitiated) {
    const { relFeaturesDir } = native.module('config.ts');
    const { featureRelativePath } = native.module('scripts/utils/feature-identity.js');
    const featuresRel = relFeaturesDir(native.root);
    const featureName = targetFeature || blueprintId;
    const featureRel = featureRelativePath(featureName);
    expectedStoryRel = `${featuresRel}/${featureRel}/AR/story.md`.replace(/\\/g, '/');
    const stateFile = path.join(native.root, featuresRel, featureRel, 'AR', 'story-src', 'state.json');
    if (!fs.existsSync(stateFile)) {
      storyFlowIssue = `Story 尚未登记成文（缺少 ${featuresRel}/${featureRel}/AR/story-src/state.json），无法核对已登记 AR/story.md 绑定`;
    } else {
      try {
        const stDoc = JSON.parse(fs.readFileSync(stateFile, 'utf-8').replace(/^\ufeff/, ''));
        if (stDoc?.schema === 1 && stDoc.story?.registered_at && stDoc.story?.story_sha256) {
          storyFlowRegistered = true;
          registeredStorySha = String(stDoc.story.story_sha256).replace(/^sha256:/, '');
          const storyAbs = path.join(native.root, expectedStoryRel);
          if (fs.existsSync(storyAbs)) {
            expectedStoryBuf = fs.readFileSync(storyAbs);
            expectedStorySha = crypto.createHash('sha256').update(expectedStoryBuf).digest('hex');
            if (registeredStorySha !== expectedStorySha) {
              storyFlowIssue = `AR/story.md 当前字节摘要（${expectedStorySha}）与 state.story.story_sha256（${registeredStorySha}）不一致，需回 S4 重新登记`;
            }
          }
        } else {
          storyFlowIssue = `Story 尚未登记成文（state.story 缺 registered_at 或 story_sha256），无法核对已登记 AR/story.md 绑定`;
        }
      } catch {
        storyFlowIssue = `Story 状态文件 ${featuresRel}/${featureRel}/AR/story-src/state.json 无法解析，无法核对已登记 AR/story.md 绑定`;
      }
    }
    if ((!storyFlowRegistered || storyFlowIssue) && storyFlowIssue) {
      out.problems.push(storyFlowIssue);
    } else if (storyFlowRegistered && !expectedStorySha) {
      out.problems.push(`已登记 Story 文件缺失或不可读（${expectedStoryRel}）`);
    }
  }

  function inspectShortCuRequest(unit, relPath, reqBuf) {
    const unitRel = String(unit.path).replace(/\\/g, '/').replace(/\/+$/, '');
    const norm = String(relPath).replace(/\\/g, '/');
    const escapedUnit = unitRel.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
    const isShortFile = norm === `${unitRel}/cu-requirement.md`
      || new RegExp(`^${escapedUnit}/context/[0-9a-f]{64}/cu-requirement\\.md$`).test(norm);
    if (!isShortFile) {
      return [`CU 冻结 requirement 绑定路径（${norm}）不是当前 CU 短请求（${unitRel}/cu-requirement.md 或 ${unitRel}/context/<sha>/cu-requirement.md）`];
    }
    const problems = [];
    if (reqBuf.byteLength > 3000) problems.push(`CU 短请求 ${norm} 字节数 ${reqBuf.byteLength} 超出 3000 B 上限`);
    const txt = reqBuf.toString('utf8');
    if (out.blueprint?.revision != null && !txt.includes(`blueprint_revision: ${out.blueprint.revision}`)) {
      problems.push(`CU 短请求 ${norm} 未绑定当前蓝图 revision ${out.blueprint.revision}`);
    }
    if (out.blueprint?.sha256 && !txt.includes(`blueprint_sha256: ${out.blueprint.sha256}`)) {
      problems.push(`CU 短请求 ${norm} 未绑定当前蓝图 sha256 ${out.blueprint.sha256}`);
    }
    if (storyInitiated) {
      if (!txt.includes('story_binding: registered')) problems.push(`CU 短请求 ${norm} 缺少 story_binding: registered`);
      if (expectedStoryRel && !txt.includes(`story_path: ${expectedStoryRel}`)) problems.push(`CU 短请求 ${norm} 未绑定 ${expectedStoryRel}`);
      if (expectedStorySha && !txt.includes(`story_sha256: sha256:${expectedStorySha}`)) {
        problems.push(`CU 短请求 ${norm} 的 story_sha256 与当前已登记 ${expectedStoryRel}（sha256:${expectedStorySha}）不一致`);
      }
    } else {
      if (!txt.includes('story_binding: none')) problems.push(`无 Story CU 短请求 ${norm} 须显式声明 story_binding: none`);
      if (/^\s*-\s*story_sha256\s*:/m.test(txt)) problems.push(`无 Story CU 短请求 ${norm} 不得伪造 story_sha256`);
    }
    const uxMatches = [...txt.matchAll(/^\s*path:\s*([^\r\n]+\.(?:png|jpe?g|webp|gif))\s*$/gim)];
    for (const m of uxMatches) {
      const uxRel = m[1].trim().replace(/^['"]|['"]$/g, '');
      if (!fs.existsSync(path.resolve(native.root, uxRel))) {
        problems.push(`CU 短请求 ${norm} 声明的 UX 原型路径盘上不存在：${uxRel}`);
      }
    }
    return problems;
  }

  function verifyUnitRequirementBinding(unit, source, record, events) {
    const reqIssues = [];
    let boundPaths = [];
    let boundSha256s = [];
    let proofLevel = null;
    let runReqSha = null;
    let expectedReqContentSha = null;
    if (storyInitiated && !storyFlowRegistered) {
      reqIssues.push(storyFlowIssue || 'Story 尚未登记成文，无法核对已登记 AR/story.md 绑定');
    } else if (storyInitiated && (!expectedStorySha || !expectedStoryBuf)) {
      reqIssues.push(`已登记 Story 文件缺失或不可读（${expectedStoryRel}）`);
    } else if (storyInitiated && storyFlowIssue) {
      reqIssues.push(storyFlowIssue);
    } else if (source?.source === 'feature' || !source) {
      try {
        const { featureRequirementBinding, featureScopeCandidateFingerprint } = native.module('scripts/utils/feature-track.ts');
        if (record && featureScopeCandidateFingerprint(native.root, unit.feature_id) !== record.candidate_fingerprint) {
          reqIssues.push('CU 候选与冻结范围指纹不一致，无法核实 requirement 绑定');
        } else {
          const binding = featureRequirementBinding(native.root, unit.feature_id);
          const deps = Array.isArray(binding.dependencies) ? binding.dependencies : [];
          boundPaths = deps.map(d => path.relative(native.root, path.resolve(native.root, d.path)).replace(/\\/g, '/'));
          boundSha256s = deps.map(d => d.sha256 ?? null);
          if (!deps.length) {
            reqIssues.push('CU 冻结 requirement 绑定为空');
          } else {
            let allShortOk = true;
            for (const d of deps) {
              const rel = path.relative(native.root, path.resolve(native.root, d.path)).replace(/\\/g, '/');
              const abs = path.resolve(native.root, d.path);
              if (!d.exists || !fs.existsSync(abs)) {
                reqIssues.push(`CU 冻结 requirement 文件缺失：${rel}`);
                allShortOk = false;
                continue;
              }
              const buf = fs.readFileSync(abs);
              const actualSha = crypto.createHash('sha256').update(buf).digest('hex');
              if (d.sha256 !== actualSha) {
                reqIssues.push(`CU 冻结 requirement 绑定摘要与磁盘 ${rel} 真实字节不一致`);
                allShortOk = false;
              }
              const shortErrs = inspectShortCuRequest(unit, rel, buf);
              if (shortErrs.length) {
                reqIssues.push(...shortErrs);
                allShortOk = false;
              }
            }
            if (allShortOk) proofLevel = 'exact_bytes';
          }
          if (Array.isArray(binding.source_refs) && binding.source_refs.length
              && binding.source_refs.some(r => !boundPaths.includes(String(r).replace(/\\/g, '/')))) {
            reqIssues.push(`CU requirement source_refs（${binding.source_refs.join(', ')}）与冻结短请求绑定（${boundPaths.join(', ')}）不一致`);
          }
        }
      } catch (e) {
        reqIssues.push(`CU 缺少可核验的冻结 requirement 绑定：${String(e?.message ?? e)}`);
      }
    } else if (source.source === 'run') {
      try {
        const { loadGoalManifestFromRun } = native.module('scripts/utils/goal-manifest.ts');
        const { executionScopeFingerprint } = native.module('scripts/utils/execution-scope.ts');
        const { computeRunRequirementSha, computeRequirementShaFromText } = native.module('scripts/utils/fidelity-shared.ts');
        const manifest = loadGoalManifestFromRun(native.root, source.run_id, { feature: unit.feature_id });
        const creation = inspectGoalRunCreation(native.root, manifest, events);
        if (creation.state !== 'complete') {
          reqIssues.push(`CU 所属 run（${source.run_id}）原生出生身份非 complete（${creation.state}${creation.reason ? '：' + creation.reason : ''}）`);
        } else {
          const birthScope = loadFrozenExecutionScope(native.root, unit.feature_id, source.run_id);
          const transfer = record?.transfers?.find(t => t.run_id === source.run_id);
          if (!birthScope) {
            reqIssues.push(`CU 所属 run（${source.run_id}）缺少原生冻结 execution_scope`);
          } else if (transfer && transfer.scope_fingerprint !== executionScopeFingerprint(birthScope)) {
            reqIssues.push(`CU 所属 run（${source.run_id}）出生范围指纹与转交记录不一致`);
          }
        }
        boundPaths = Array.isArray(manifest.requirement_source_files)
          ? manifest.requirement_source_files.map(s => String(s).replace(/\\/g, '/')) : [];
        if (boundPaths.length !== 1) {
          reqIssues.push(`CU 所属 run（${source.run_id}）requirement_source_files 应指向唯一 CU 短请求（当前：${boundPaths.join(', ') || '空'}）`);
        } else if (typeof manifest.requirement !== 'string') {
          proofLevel = 'mismatch';
          reqIssues.push(`CU 所属 run（${source.run_id}）缺少 requirement 文本`);
        } else {
          const boundAbs = path.resolve(native.root, boundPaths[0]);
          if (!fs.existsSync(boundAbs)) {
            reqIssues.push(`CU 所属 run（${source.run_id}）绑定的短请求文件不存在：${boundPaths[0]}`);
          } else {
            const diskBuf = fs.readFileSync(boundAbs);
            const diskSha = crypto.createHash('sha256').update(diskBuf).digest('hex');
            const manifestReqBuf = Buffer.from(manifest.requirement, 'utf-8');
            const manifestReqSha = crypto.createHash('sha256').update(manifestReqBuf).digest('hex');
            boundSha256s = [manifestReqSha];
            runReqSha = computeRunRequirementSha(native.root, unit.feature_id, source.run_id);
            expectedReqContentSha = computeRequirementShaFromText(native.root, unit.feature_id, diskBuf.toString('utf-8'));
            const shortErrs = inspectShortCuRequest(unit, boundPaths[0], diskBuf);
            reqIssues.push(...shortErrs);
            if (!shortErrs.length && manifestReqBuf.equals(diskBuf) && manifestReqSha === diskSha
                && runReqSha && runReqSha === expectedReqContentSha) {
              proofLevel = 'exact_bytes';
            } else if (!shortErrs.length
                && manifest.requirement.replace(/^\ufeff/, '').trim() === diskBuf.toString('utf-8').replace(/^\ufeff/, '').trim()) {
              proofLevel = 'normalized_text_only';
              reqIssues.push(
                `CU 所属 run（${source.run_id}）冻结 requirement 仅在归一化文本层一致（存在首尾空白或 BOM 差异，可证层次：normalized_text_only），与磁盘短请求 ${boundPaths[0]} 物理字节不相等（${manifestReqSha} vs ${diskSha}），严格拒收`,
              );
            } else if (!shortErrs.length) {
              proofLevel = 'mismatch';
              reqIssues.push(`CU 所属 run（${source.run_id}）冻结 requirement 原字节或血缘摘要与磁盘短请求 ${boundPaths[0]} 不一致`);
            }
          }
        }
      } catch (e) {
        reqIssues.push(`读取 CU 所属 run（${source.run_id}）requirement 绑定失败：${String(e?.message ?? e)}`);
      }
    }
    return {
      ok: reqIssues.length === 0,
      expected_path: storyInitiated ? expectedStoryRel : `${unit.path}/cu-requirement.md`,
      expected_sha256: expectedStorySha,
      bound_paths: boundPaths,
      ...(boundSha256s.length ? { bound_sha256s: boundSha256s } : {}),
      ...(proofLevel ? { proof_level: proofLevel } : {}),
      ...(runReqSha ? { run_requirement_sha256: runReqSha } : {}),
      ...(expectedReqContentSha ? { expected_requirement_sha256: expectedReqContentSha } : {}),
      issues: reqIssues,
    };
  }

  const unitStatuses = [];
  const allWorkReasons = [];
  for (const unit of read.units ?? []) {
    const loaded = cuPath.loadCanonicalChangeUnit(native.root, blueprintId, unit.change_unit_id);
    const design = gate.validateChangeUnitDesign(native.root, loaded.changeUnit);
    const row = { change_unit_id: unit.change_unit_id, feature_id: unit.feature_id, feature_path: unit.path,
      design: { verdict: String(design.verdict), issues: (design.issues ?? []).map(i => i.id) }, scope: null, phases: {} };
    let source;
    let record = null;
    let events = [];
    let frozenAt = null;
    let scopeErr = null;
    try {
      record = readFeatureFrozenScope(native.root, unit.feature_id);
      frozenAt = record?.frozen_at ?? null;
      const runId = resolveUnitRunId(helper, unit.feature_id, record, envRunId);
      source = resolveEffectiveScopeSource(native.root, unit.feature_id, runId);
      if (source?.run_id) events = loadAuthoritativeRunEvents(native.root, unit.feature_id, source.run_id);
    } catch (e) {
      scopeErr = String(e?.message ?? e);
      row.scope = { status: 'invalid', detail: scopeErr };
    }
    let reqBinding = null;
    const nativePhasesMap = {};
    if (source && !row.scope) {
      row.scope = { status: 'frozen', source: source.source, ...(source.run_id ? { run_id: source.run_id } : {}),
        completion_target: source.scope.completion_target ?? null,
        phase_chain: source.scope.phase_chain,
        requested_results: Array.isArray(source.scope.requested_results) ? [...source.scope.requested_results] : [] };
      if (storyInitiated) {
        reqBinding = verifyUnitRequirementBinding(unit, source, record, events);
        row.requirement_binding = reqBinding;
        if (!reqBinding.ok) row.issues = reqBinding.issues;
      }
      const nativeOnlyPhases = collectEffectivePhases(source.scope, []);
      for (const phase of nativeOnlyPhases) {
        nativePhasesMap[phase] = phaseFacts(native, unit.feature_id, unit.path, source.scope, phase, source.run_id ?? undefined, events, frozenAt, []);
      }
      const unionPhases = collectEffectivePhases(source.scope, phases);
      for (const phase of unionPhases) {
        row.phases[phase] = (!explicitExpectedResults.length && nativePhasesMap[phase])
          ? nativePhasesMap[phase]
          : phaseFacts(native, unit.feature_id, unit.path, source.scope, phase, source.run_id ?? undefined, events, frozenAt, explicitExpectedResults);
      }
    } else if (!row.scope) {
      row.scope = { status: 'not_frozen' };
      if (storyInitiated) {
        let hasPreparedBasis = false;
        try {
          native.module('scripts/utils/feature-track.ts').featureRequirementBinding(native.root, unit.feature_id);
          hasPreparedBasis = true;
        } catch {
          hasPreparedBasis = false;
        }
        if (hasPreparedBasis || !storyFlowRegistered || !expectedStorySha) {
          reqBinding = verifyUnitRequirementBinding(unit, source, record, events);
          row.requirement_binding = reqBinding;
          if (!reqBinding.ok) row.issues = reqBinding.issues;
        }
      }
    }
    const unitWork = assessScopeWorkRemaining(native, unit.feature_id, source, scopeErr, events, nativePhasesMap,
      { unit: { ...unit, design: row.design }, reqBinding, storyFlowRegistered, storyFlowIssue, inspectGoalRunCreation });
    row.native_work_remaining = unitWork.status === 'open' ? true : unitWork.status === 'closed' ? false : null;
    row.native_work_remaining_reasons = unitWork.reasons;
    unitStatuses.push(unitWork.status);
    allWorkReasons.push(...unitWork.reasons);
    out.units.push(row);
  }

  if ((read.units ?? []).length > 0) {
    if (unitStatuses.includes('open')) out.work_remaining = true;
    else if (unitStatuses.includes('unknown')) out.work_remaining = null;
    else out.work_remaining = false;
    out.work_remaining_reasons = allWorkReasons;
  } else {
    const standaloneFeature = targetFeature || blueprintId;
    const stRes = observeStandalone(native, scopeMods, standaloneFeature, envRunId);
    out.standalone_scope = stRes.standalone_scope;
    out.work_remaining = stRes.work_remaining;
    out.work_remaining_reasons = stRes.work_remaining_reasons;
  }
} else {
  let handledStandalone = false;
  if (!storyInitiated && targetFeature) {
    const native = access.loadNative(root);
    const scopeMods = loadNativeScopeModules(native);
    const envRunId = process.env.MAISON_GOAL_RUN_ID?.trim() || undefined;
    const stRes = observeStandalone(native, scopeMods, targetFeature, envRunId);
    if (stRes.standalone_scope?.status === 'frozen') {
      out.standalone_scope = stRes.standalone_scope;
      out.work_remaining = stRes.work_remaining;
      out.work_remaining_reasons = stRes.work_remaining_reasons;
      handledStandalone = true;
    } else if (stRes.standalone_scope?.status === 'invalid') {
      out.standalone_scope = stRes.standalone_scope;
      out.work_remaining = null;
      out.work_remaining_reasons = stRes.work_remaining_reasons;
      handledStandalone = true;
    } else if (!blueprintId) {
      out.standalone_scope = stRes.standalone_scope;
      out.work_remaining = stRes.work_remaining;
      out.work_remaining_reasons = stRes.work_remaining_reasons;
      handledStandalone = true;
    }
  }
  if (!handledStandalone) {
    if (read.status === 'ok' && !read.admitted) {
      out.work_remaining = true;
      out.work_remaining_reasons = ['blueprint_not_admitted'];
    } else {
      out.work_remaining = null;
      out.work_remaining_reasons = out.blueprint?.issues?.length ? out.blueprint.issues : [`blueprint_${read.status ?? 'unknown'}`];
    }
  }
}
process.stdout.write(JSON.stringify(out));

function observeStandalone(native, scopeMods, standaloneFeature, envRunId) {
  const {
    readFeatureFrozenScope,
    currentFeatureScopeTransfer,
    resolveEffectiveScopeSource,
    loadAuthoritativeRunEvents,
    inspectGoalRunCreation,
  } = scopeMods;
  const helper = { currentFeatureScopeTransfer };
  let stRecord = null;
  let stSource = null;
  let stEvents = [];
  let stFrozenAt = null;
  let stErr = null;
  try {
    stRecord = readFeatureFrozenScope(native.root, standaloneFeature);
    stFrozenAt = stRecord?.frozen_at ?? null;
    const runId = resolveUnitRunId(helper, standaloneFeature, stRecord, envRunId);
    stSource = resolveEffectiveScopeSource(native.root, standaloneFeature, runId);
    if (stSource?.run_id) stEvents = loadAuthoritativeRunEvents(native.root, standaloneFeature, stSource.run_id);
  } catch (e) {
    stErr = String(e?.message ?? e);
  }
  const stNativePhases = {};
  const stCoveragePhases = {};
  let standaloneScope;
  if (stSource && !stErr) {
    for (const phase of collectEffectivePhases(stSource.scope, [])) {
      stNativePhases[phase] = phaseFacts(native, standaloneFeature, standaloneFeature, stSource.scope, phase, stSource.run_id ?? undefined, stEvents, stFrozenAt, []);
    }
    for (const phase of collectEffectivePhases(stSource.scope, phases)) {
      stCoveragePhases[phase] = (!explicitExpectedResults.length && stNativePhases[phase])
        ? stNativePhases[phase]
        : phaseFacts(native, standaloneFeature, standaloneFeature, stSource.scope, phase, stSource.run_id ?? undefined, stEvents, stFrozenAt, explicitExpectedResults);
    }
    standaloneScope = {
      feature_id: standaloneFeature,
      status: 'frozen',
      source: stSource.source,
      ...(stSource.run_id ? { run_id: stSource.run_id } : {}),
      completion_target: stSource.scope.completion_target ?? null,
      phase_chain: stSource.scope.phase_chain,
      requested_results: Array.isArray(stSource.scope.requested_results) ? [...stSource.scope.requested_results] : [],
      phases: stCoveragePhases,
    };
  } else if (stErr) {
    standaloneScope = { feature_id: standaloneFeature, status: 'invalid', detail: stErr };
  } else {
    standaloneScope = { feature_id: standaloneFeature, status: 'not_frozen' };
  }
  const stWork = assessScopeWorkRemaining(native, standaloneFeature, stSource, stErr, stEvents, stNativePhases,
    { inspectGoalRunCreation });
  return {
    standalone_scope: standaloneScope,
    work_remaining: stWork.status === 'open' ? true : stWork.status === 'closed' ? false : null,
    work_remaining_reasons: stWork.reasons,
  };
}
