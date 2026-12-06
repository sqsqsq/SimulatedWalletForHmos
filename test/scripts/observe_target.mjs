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
 * 用法：node observe_target.mjs <工程根> <蓝图 id> <逗号分隔的阶段，可为空> [--settle]
 */
import * as crypto from 'node:crypto';
import * as fs from 'node:fs';
import { pathToFileURL } from 'node:url';
import * as path from 'node:path';

const rawArgs = process.argv.slice(2);
const [root, blueprintId, phaseList = ''] = rawArgs;
let settle = false;
let storyPlan = false;
let evidenceFile = null;
let targetFeature = '';
for (let i = 3; i < rawArgs.length; i += 1) {
  if (rawArgs[i] === '--settle') settle = true;
  else if (rawArgs[i] === '--story-plan') storyPlan = true;
  else if (rawArgs[i] === '--user-choice-evidence') { evidenceFile = rawArgs[i + 1] ?? null; i += 1; }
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
const out = { blueprint_id: blueprintId, blueprint: null, units: [], problems: [] };

function resolveDeliverySelection(evidence, options, { remote = false } = {}) {
  if (evidence == null) return null;
  const fail = (source, reason) => ({ status: 'undetermined', option_id: null, label: null, phases: [], expected_results: [], source, reason });
  if (evidence.replies_status === 'unknown') return fail('none', '同段答复存在归属未知项，范围未定');
  const active = options.filter(o => remote || !o.remote_only);
  const isGate = p => {
    const t = String(p ?? '');
    const hits = options.filter(o => t.includes(o.label)).length;
    return /交付选择|交付门|停等表/.test(t) || hits >= 2 || (/(?:后续目标|往哪走|接下来|选定)/.test(t) && hits >= 1);
  };
  const gate = (Array.isArray(evidence.replies) ? evidence.replies : []).filter(r => isGate(r?.prompt));
  const [src, text, why] = gate.length ? ['reply', gate[gate.length - 1]?.text, '交付门答复无法唯一映射到交付选项']
    : evidence.initial_request_status === 'ok' && evidence.initial_requests?.length === 1 ? ['initial_request', evidence.initial_requests[0]?.text, '初始请求未明确唯一交付范围']
    : ['none', null, '缺少可核实的交付选择或初始请求证据'];
  if (text === null) return fail(src, why);
  const cleaned = String(text).replace(/(?:不生成|不做|不用|不要|无需|非|不走|不进|不进入)\s*[A-Za-z0-9_.\u4e00-\u9fa5-]+/g, '');
  const hits = active.filter(o => cleaned.includes(o.label) || (o.id === 'submit' && /只?送审|仅送审|送审归档/.test(cleaned)));
  if (hits.length > 1) return fail(src, why);
  if (hits.length === 1) return { status: 'determined', option_id: hits[0].id, label: hits[0].label, phases: [...(hits[0].phases ?? [])], expected_results: [...(hits[0].expected_results ?? [])], source: src };
  const typed = /typed[- ]?only|只要(?:原生)?机器(?:阶段)?结果|不要正文/i.test(cleaned);
  const spec = /(?:只要|只做|仅|授权)\s*spec(?:\.md)?|\bspec\.md\b/i.test(cleaned);
  const plan = /(?:只要|只做|仅|授权)\s*plan(?:\.md)?|\bplan\.md\b/i.test(cleaned);
  if (/双正文|Spec\s*[与和及+]\s*Plan/i.test(cleaned) || (spec && plan)) return { status: 'determined', option_id: 'spec_plan', label: '实现方案', phases: ['spec', 'plan'], expected_results: typed ? [] : ['spec.md', 'plan.md'], source: src };
  if (spec || plan) return { status: 'determined', option_id: spec ? 'spec_only' : 'plan_only', label: spec ? '只要 Spec' : '只要 Plan', phases: [spec ? 'spec' : 'plan'], expected_results: typed ? [] : [spec ? 'spec.md' : 'plan.md'], source: src };
  return fail(src, why);
}

if (evidenceFile) {
  const contractPath = [
    path.join(root, 'doc', 'extensions', 'devops', 'base', 'skills', 'story', 'contracts', 'story-chapters.json'),
    path.join(root, 'doc', 'extensions', 'base', 'skills', 'story', 'contracts', 'story-chapters.json'),
  ].find(p => fs.existsSync(p));
  const ctxPath = [
    path.join(root, 'doc', 'extensions', 'devops', 'base', 'skills', 'story', 'scripts', 'core', 'story', 'context.mjs'),
    path.join(root, 'doc', 'extensions', 'base', 'skills', 'story', 'scripts', 'core', 'story', 'context.mjs'),
  ].find(p => fs.existsSync(p));
  try {
    const evidence = JSON.parse(fs.readFileSync(evidenceFile, 'utf-8'));
    const options = contractPath ? JSON.parse(fs.readFileSync(contractPath, 'utf-8')).delivery_options : null;
    if (!Array.isArray(options) || !options.length || !ctxPath) {
      out.problems.push('未找到已安装的 story-chapters.json(delivery_options) 或 context.mjs，无法消费 user_choice_evidence');
      out.delivery_selection = { status: 'undetermined', option_id: null, label: null, phases: [], expected_results: [], source: 'none', reason: '未找到已安装的交付选项合同' };
    } else {
      const ctxMod = await import(pathToFileURL(ctxPath).href);
      const remote = ctxMod.isSystemRequirement(targetFeature || evidence?.feature || blueprintId);
      out.delivery_selection = resolveDeliverySelection(evidence, options, { remote });
    }
  } catch (e) {
    out.problems.push(`读取或解析交付选择证据失败：${String(e?.message ?? e)}`);
    out.delivery_selection = { status: 'undetermined', option_id: null, label: null, phases: [], expected_results: [], source: 'none', reason: String(e?.message ?? e) };
  }
}

const read = access.readBlueprint(root, blueprintId, 'draft');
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

/** 对称检查 spec / plan 阶段正文产物（通过原生 artifact resolver 定位，只读计算存在性、非空与 SHA-256）。 */
function artifactEvidence(rootDir, _dir, featureId, phase, expectedOutputs, frameworkRoot, native) {
  const docName = PHASE_DOC[phase];
  if (!docName) return null;
  const expected = Array.isArray(expectedOutputs) && expectedOutputs.some(item => path.posix.basename(String(item)) === docName);
  try {
    const { resolveFeatureArtifact } = native.module('config.ts');
    const resolved = resolveFeatureArtifact(rootDir, featureId, docName, { frameworkRoot });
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

/** 复用原生 readSignedStageVerifier + loadVerifierEvidenceForSubject + readVerifierMaterialOrNull 核当前阶段的已签独核（支持 spec / plan）。 */
function signedVerifierEvidence(native, featureId, phase, ev, artifact) {
  try {
    const { readSignedStageVerifier } = native.module('scripts/utils/stage-verifier-execution.ts');
    const { loadVerifierEvidenceForSubject } = native.module('scripts/utils/verifier-evidence.ts');
    const { readVerifierMaterialOrNull } = native.module('scripts/utils/verifier-material.ts');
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
    if (artifact?.expected) {
      const material = readVerifierMaterialOrNull(signed.reportsDir, signed.request.subject_id);
      const matched = (material?.files ?? []).find(f => f.path === artifact.path);
      if (!matched || !artifact.sha256 || matched.sha256 !== artifact.sha256) {
        return { ok: false, code: 'material_artifact_mismatch', subject_id: signed.request.subject_id,
          message: `${phase} 已签 verifier 材料未绑定当前 ${artifact.path} 或摘要不一致` };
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
  const { loadPhaseEvidenceManifest } = native.module('scripts/utils/phase-evidence-manifest.ts');
  const loaded = loadPhaseEvidenceManifest(native.root, featureId, phase);
  if (!loaded?.integrityOk) return false;
  const entry = (loaded.manifest.outputs ?? []).find(o => o.path === artifact.path);
  return Boolean(entry && entry.exists && entry.sha256 === artifact.sha256);
}

/** 逐 CU 确定用于 `resolveEffectiveScopeSource` 的 runId：优先本 CU 转交权威，不拿全局 ID 覆盖别的 CU。 */
function resolveUnitRunId(native, featureId, record, envRunId) {
  if (record) return native.currentFeatureScopeTransfer(record)?.run_id || undefined;
  if (!envRunId) return undefined;
  const runDir = path.join(access.featureDir(root, featureId), 'goal-runs', envRunId);
  return fs.existsSync(runDir) ? envRunId : undefined;
}

/** 一个施工单位一个阶段的原生事实。 */
function phaseFacts(native, featureId, featurePath, scope, phase, runId, events, frozenAt) {
  const expectedOutputs = out.delivery_selection
    ? (out.delivery_selection.status === 'determined' ? out.delivery_selection.expected_results : [])
    : [...(scope.requested_results ?? []), ...(storyPlan && phase === 'plan' ? ['plan.md'] : [])];
  const verdict = events.filter(e => e.type === 'phase_verdict' && e.phase === phase).at(-1);
  const ev = completionEvidence(featureId, phase, runId);
  let standalone = false;
  if (!scope.phase_chain.includes(phase) && !verdict && !runId && (phase === 'spec' || phase === 'plan')
      && ev.summary && ev.closure && expectedOutputs.some(item => path.posix.basename(String(item)) === PHASE_DOC[phase])) {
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
      entry.artifact = artifactEvidence(native.root, featurePath, featureId, phase, expectedOutputs, native.frameworkRoot, native);
      if (storyPlan || evidenceFile || entry.artifact?.expected) {
        entry.verifier = signedVerifierEvidence(native, featureId, phase, ev, entry.artifact);
      }
    }
    if ((settle || standalone) && ev.summary && ev.closure) {
      const { recomputePhaseEvidenceStaleness } = native.module('scripts/utils/phase-evidence-manifest.ts');
      const { computeRunRequirementSha } = native.module('scripts/utils/fidelity-shared.ts');
      const reqSha = computeRunRequirementSha(native.root, featureId, runId);
      const [fresh] = recomputePhaseEvidenceStaleness(native.root, featureId, [phase], { frameworkRoot: native.frameworkRoot,
        ...(runId ? { runId } : {}), ...(reqSha != null ? { currentRequirementSha: reqSha } : {}) });
      entry.freshness = { verdict: fresh?.verdict ?? 'missing', changed_paths: fresh?.changed_paths ?? [] };
      if (entry.artifact?.expected) {
        const manifestOk = manifestOutputMatches(native, featureId, phase, entry.artifact);
        entry.artifact.manifest_matches = manifestOk;
        if (entry.freshness.verdict === 'fresh' && !manifestOk) {
          entry.freshness = { verdict: 'stale', changed_paths: [entry.artifact.path] };
        }
      }
    }
    return entry;
  }
  const owned = scope.obligations.filter(o => o.owner_phase === phase);
  const reused = (scope.reused_phases ?? []).find(r => r.phase === phase);
  const required = owned.filter(o => o.applicability === 'required');
  if (!required.length && !reused) {
    const base = owned.length ? { kind: 'not_applicable', obligations: owned.map(o => o.id) } : { kind: 'not_in_scope' };
    if (phase === 'spec' || phase === 'plan') {
      base.artifact = artifactEvidence(native.root, featurePath, featureId, phase, expectedOutputs, native.frameworkRoot, native);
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
    sat.artifact = artifactEvidence(native.root, featurePath, featureId, phase, expectedOutputs, native.frameworkRoot, native);
    if (proofKind === 'evidence') {
      const evRunId = proofs.find(ref => ref && typeof ref === 'object' && 'evidence_manifest_aggregate' in ref)?.run_id || undefined;
      const ev = completionEvidence(featureId, phase, evRunId);
      sat.completion = { summary: ev.summary, closure: ev.closure, verdict: ev.verdict ?? null, missing: ev.missing ?? [] };
      sat.verifier = signedVerifierEvidence(native, featureId, phase, ev, sat.artifact);
      if (settle && sat.artifact?.expected) {
        sat.artifact.manifest_matches = manifestOutputMatches(native, featureId, phase, sat.artifact);
      }
    }
  }
  return sat;
}

if (read.status === 'ok' && read.admitted) {
  // 活动施工单位由扩展读蓝图时给出（原生枚举、去掉退役的）；这里补原生设计判定与执行范围上的阶段事实
  const native = access.loadNative(root);
  const cuPath = native.module('scripts/utils/change-unit-path.ts');
  const gate = native.module('scripts/utils/change-unit-design-gate.ts');
  const { readFeatureFrozenScope, currentFeatureScopeTransfer } = native.module('scripts/utils/feature-execution-scope.ts');
  const { resolveEffectiveScopeSource, loadAuthoritativeRunEvents } = native.module('scripts/utils/goal-run-creation.ts');
  const helper = { currentFeatureScopeTransfer };
  const envRunId = process.env.MAISON_GOAL_RUN_ID?.trim() || undefined;
  for (const unit of read.units ?? []) {
    const loaded = cuPath.loadCanonicalChangeUnit(native.root, blueprintId, unit.change_unit_id);
    const design = gate.validateChangeUnitDesign(native.root, loaded.changeUnit);
    const row = { change_unit_id: unit.change_unit_id, feature_id: unit.feature_id, feature_path: unit.path,
      design: { verdict: String(design.verdict), issues: (design.issues ?? []).map(i => i.id) }, scope: null, phases: {} };
    if (phases.length) {
      let source;
      let events = [];
      let frozenAt = null;
      try {
        const record = readFeatureFrozenScope(native.root, unit.feature_id);
        frozenAt = record?.frozen_at ?? null;
        const runId = resolveUnitRunId(helper, unit.feature_id, record, envRunId);
        source = resolveEffectiveScopeSource(native.root, unit.feature_id, runId);
        if (source?.run_id) events = loadAuthoritativeRunEvents(native.root, unit.feature_id, source.run_id);
      } catch (e) {
        row.scope = { status: 'invalid', detail: String(e?.message ?? e) };
      }
      if (source && !row.scope) {
        row.scope = { status: 'frozen', source: source.source, ...(source.run_id ? { run_id: source.run_id } : {}),
          phase_chain: source.scope.phase_chain,
          requested_results: Array.isArray(source.scope.requested_results) ? [...source.scope.requested_results] : [] };
        for (const phase of phases) {
          row.phases[phase] = phaseFacts(native, unit.feature_id, unit.path, source.scope, phase, source.run_id ?? undefined, events, frozenAt);
        }
      } else if (!row.scope) {
        row.scope = { status: 'not_frozen' };
      }
    }
    out.units.push(row);
  }
}
process.stdout.write(JSON.stringify(out));
