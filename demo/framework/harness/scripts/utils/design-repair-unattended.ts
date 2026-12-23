import { featureFilePath } from '../../config';
import { deriveChangeUnitFeatureId } from './change-unit-path';
import { deriveChangeUnitBlockers } from './change-unit-blockers';
import { BLUEPRINT_RECONCILE_LOCK_NAME } from './change-unit-design-preparation';
import { FEATURE_LOCK_NAME } from './goal-run-lock';
import { readHandoffMaterial, sessionEvents, sessionRunMaterialPath, readExecutionRequestOriginal, sessionExecutionForInvoke, acceptedSessionReport, handbackInvocationCompleted, type HandoffReference } from './session-execution-handoff';
import { invocationCompleted } from './invocation-completion';
import { adapterModelBinding } from './adapter-model';
// ============================================================================
// design-repair-unattended.ts — 既有两层锁内的设计候选、独立质询与发布事务。
// 先准备机器身份字段，交付选择由作者明确给出；Q按原件、业务内容与依赖证明复用或补核。
// 原写界与真实检查通过后才原子发布，并交原CU consumer/调和器与恢复探针。
// 未发布候选和调用原件保留供恢复；发布后不回滚，调和/探针失败仍记未恢复。
// ============================================================================

import * as crypto from 'crypto';
import * as fs from 'fs';
import { BlueprintReviewResult, materializeBlueprintReview, summarizeBlueprintReviewResults } from './blueprint-review-materialization';
import * as path from 'path';
import * as YAML from 'yaml';
import { deriveBlueprintAdmission, currentBlueprintSliceId } from './blueprint-admission';
import { evaluateCompletionProgress, compareRelatedInputSnapshots, type CompletionEvaluation, type ArtifactSnapshot } from './goal-failure-classifier';
import { reconcileP1DerivedResults } from './blueprint-reconciliation';
import { describeQuestioningChanges, renderQuestioningResultInstructions, independentQuestioningBlockers, attachedQuestioningBlockers, archiveIndependentQuestioningOutput, questioningOriginalRef, readPublishedBlueprintQuestioning, publishedQuestioningRef, parseIndependentQuestioningOutput, mergeIndependentQuestioningResult, normalizeQuestioningItems, readSignedQuestioningScopes, hasQuestioningCounterexampleSourceRule, requiredQuestioningScopes, selectQuestioningScopes, questioningValidationIssues, renderQuestioningValidationFeedback, repeatedQuestioningValidation, questioningEvidencePath, QUESTIONING_REPAIR_SOURCE_ORDER, QUESTIONING_VALIDATION_REPAIR, type QuestioningDependencyChange, type QuestioningOriginalRef, type PublishedBlueprintQuestioning } from './blueprint-questioning';
import { resolveBlueprintPointer } from './blueprint-addressing';
import { questioningConstructionHandoff, constructionQuestioningEvidence, constructionWriteChain } from './design-questioning-construction';
import { parseYamlCached } from './yaml-read-cache';
import { predecessorQuestioningSources } from './design-questioning-sources';
import { blueprintIdentityIssues, resolveBlueprintTarget } from './blueprint-addressing';
import { blueprintDeclaredAcceptanceIssues, blueprintCandidateAuthorityFindings, blueprintSourceRefFiles, deriveBlueprintCandidateSkillInput, checkAuthoritativeContentAligned,
  type BlueprintProjectionKind, type DesignAuthorityFinding, type DesignRepairClass } from './blueprint-skill-projection';
import {
  HeldFeatureLock,
  acquireBlueprintWriteLocks,
  reconcileHeldBlueprintRefs,
  reviseChangeUnitContent,
  validateProvideConsumerRevisions,
  acceptChangeUnitDecomposition,
  type ChangeUnitContentRevision,
} from './change-unit-design-preparation';
import { changeUnitDirectory, changeUnitPath, enumerateCanonicalChangeUnits, parseChangeUnitFeatureId, loadCanonicalChangeUnit, createChangeUnitRef, asChangeUnitArtifact, resolveChangeUnitRefFromLoaded } from './change-unit-path';
import { LIVENESS_BEACON_FILENAME } from './liveness-beacon';
import { componentBlueprintPath, loadCanonicalBlueprint, resolveComponentBlueprintRefFromLoaded, resolveBlueprintCandidateRefFromLoaded } from './component-blueprint-path';
import type { ChangeUnitArtifact, ChangeUnitRef } from './change-unit-model';
import { assertPendingCandidateAcceptanceReferences, ChangeUnitCandidateRejected, expandChangeUnitCandidate, samePendingCandidateBatch, type ChangeUnitCandidate, type ChangeUnitCandidateInput } from './change-unit-provider-boundary';
import type { ComponentBlueprintRef } from './component-blueprint-model';
import { blueprintIdentityPointers, currentBlueprintIdentity } from './change-unit-blueprint-identity';
import { validateChangeUnitDesign, readChangeUnitDesignOwnership } from './change-unit-design-gate';
import { evaluateChangeUnitCarryForward } from './change-unit-reconciliation';
import { validateChangeUnit } from './change-unit-validator';
import { isComponentId, parseComponentIndex, scanComponentIndex, serializeComponentIndex, type ComponentAsset } from './component-assets';
import { publishArchitectureRevision } from './init-task-executor';
import { clearFrameworkConfigCache, readArchitectureDsl, catalogPath, glossaryPath, architectureMdPath, conventionsPath, componentCatalogPath, componentIndexPath, type ArchitectureDsl } from '../../config';
import { fingerprintBlueprintSources, prepareBlueprintDesignDraft, prepareBlueprintSourceItems } from './blueprint-discovery';
import { blueprintSourceRefs } from './blueprint-provenance';
import { currentScopeItems } from './blueprint-requirement-traceability';
import { headlessLedgerPath } from './headless-assumptions';
import { assembleGoalBrief, renderGoalBrief } from './goal-brief';
import { BlueprintRecord, asRecord, asRecords, asStrings, blueprintAuthorContent, nonEmptyString, renderBlueprintFieldResponsibilities } from './component-blueprint-model';
import { realProjectPath, validateProjectRelativePath } from './project-relative-path';
import { validateComponentClosureKnowledge } from './component-closure-knowledge';
import { blockerIssues, validateComponentBlueprint, validateComponentBlueprintUpstream } from './component-blueprint-validator';
import { probeDesignAuthorityRecovered } from './condition-wait';
import {
  PhaseInvocationChange,
  capturePhaseInvocationSnapshot,
  diffPhaseInvocationSnapshots,
  readPhaseRecoveryFile,
  phaseWriteWindows,
  unchangedPhaseFileSha256,
  affectsInvocationAuthority,
  hasConfirmedPhaseWriteViolation,
  hasRestoredPhaseWriteViolation,
  hasSignedPhaseInputDrift,
  readInvocationWritePaths,
  type PhaseInvocationSnapshot,
  unresolvedPhaseWrites,
} from './phase-write-boundary';
import { stableStringify } from './evidence-bytes';
import { readableIssueEvidence, REPAIR_DECLINE_GATE_PREFIX, verifiedDeclineBasis } from './repair-candidates';
import { isInitialDesignManifest, loadGoalRunManifestFromRun, type InitialDesignGoalManifest } from './goal-manifest';
import { readOriginalDeliveryActivity, type DeliveryRunFacts } from './delivery-origin';
import { workUnitExecutionInputs } from './goal-phase-executor';
import { loadAuthoritativeEvents, readSupersededAncestorRuns, type GoalRunEvent } from './goal-runner-phase';
import { relFeaturesDir } from '../../config';
import { retiredChangeUnitIds } from './component-closure-inputs';
import { readCurrentDispositionInput } from './current-disposition-input';
import { resolveCurrentDisposition } from './check-disposition';
import { createCodexTerminalScanner, readProviderSessionId, resolveTerminalEventParser } from './codex-terminal-events';
import { isInsideProjectRoot } from './project-relative-path';
import type { CheckContext, CheckResult } from './types';
import type { ResolutionDependency } from './capability-resolution';

export const DESIGN_REPAIR_PREAUTH_KEY = 'design_repair.unattended_b1';
/** 子契约文档（发布件内，相对框架根）。 */
export const DESIGN_REPAIR_CONTRACT_DOC = path.join('skills', 'reference', 'design-repair-unattended.md');
/** 质询方标识：与编写方不同；校验器另要求它不等于蓝图的 authored_by。 */
export const DESIGN_REPAIR_QUESTIONING_PROVIDER = 'design-repair-questioning';
/** 链外调用的用途标识——写进 agent_invoke_start / end 的 `phase`，不属于阶段链，阶段读者按 phase 过滤时看不到它们。 */
export type DesignRepairPurpose = 'author' | 'questioning';
export const designRepairInvokeLabel = (purpose: DesignRepairPurpose): string => `design-repair-${purpose}`;

export interface DesignRepairBriefLike {
  class: DesignRepairClass;
  items: DesignAuthorityFinding[];
  candidateFeedback?: string;
  childHalt?: { feature: string; runId: string; eventIndex: number };
}

export function designRepairCandidateIds(items: readonly DesignAuthorityFinding[]): string[] {
  return [...new Set(items.flatMap(item => item.refusal ? [REPAIR_DECLINE_GATE_PREFIX + item.refusal.fingerprint]
    : item.basis.match(/repair_candidate:[a-f0-9]{64}/g) ?? []))];
}

function declineAnswerCandidate(item: BlueprintRecord): string | undefined {
  const ids = [...new Set(asStrings(item.verification_refs).filter(ref => /^repair_candidate:[a-f0-9]{64}$/.test(ref)))];
  return ids.length === 1 ? ids[0] : undefined;
}

// Several signed decline decisions can use one blueprint scope; ordinary scope coverage still counts once.
function declineScopeCoverage(questioning: BlueprintRecord, candidates: ReadonlySet<string>): BlueprintRecord {
  const items = asRecords(questioning.items);
  const declineAnswer = (item: BlueprintRecord): boolean => item.disposition === 'answered_with_evidence'
    && candidates.has(declineAnswerCandidate(item) ?? '');
  const covered = new Set(items.filter(item => !declineAnswer(item)).map(item => `${item.scope_kind}\n${item.scope_ref}`));
  return { ...questioning, items: items.filter(item => {
    if (!declineAnswer(item)) return true;
    const scope = `${item.scope_kind}\n${item.scope_ref}`;
    if (covered.has(scope)) return false;
    covered.add(scope);
    return true;
  }) };
}

interface DeclineQuestioning {
  candidates: ReadonlySet<string>;
  signedMaterial: string;
  verifiedBasis: boolean;
}

function declineAnswerProblem(items: readonly BlueprintRecord[], candidate: string): string | undefined {
  const answers = items.filter(item => declineAnswerCandidate(item) === candidate);
  if (answers.length !== 1) return '缺本轮在 verification_refs 逐条绑定该决定的唯一质询答复';
  const [answer] = answers;
  if (answer.disposition !== 'answered_with_evidence' || !nonEmptyString(answer.answer) || !asStrings(answer.evidence_refs).length) {
    return '缺 answered_with_evidence 裁决或 evidence_refs';
  }
}

function retryableDeclineAnswer(decline: DeclineQuestioning, output: string): boolean {
  if (!decline.verifiedBasis) return false;
  const answers = asRecords(parseIndependentQuestioningOutput(output).items);
  return [...decline.candidates].every(id => !declineAnswerProblem(answers, id));
}

function declineQuestioningIssues(blueprint: BlueprintRecord, result: BlueprintRecord, decline: DeclineQuestioning, projectRoot: string) {
  const issues = questioningValidationIssues(blueprint, result, projectRoot);
  if (!issues.some(problem => problem.id === 'blueprint_questioning_scope_duplicate')) return issues;
  // Decline confirmations may share scope coverage. Each returned row still has its own schema and evidence obligations.
  const duplicates = new Set(questioningValidationIssues(blueprint, declineScopeCoverage(result, decline.candidates), projectRoot)
    .filter(problem => problem.id === 'blueprint_questioning_scope_duplicate').map(problem => problem.scope_ref));
  return issues.filter(problem => problem.id !== 'blueprint_questioning_scope_duplicate' || duplicates.has(problem.scope_ref));
}

/** Recover the signed input of the initial revision that still owns this pending handoff. */
export function readPendingCandidateAcceptanceBasis(runDir: string, blueprint: BlueprintRecord): {
  baseline: BlueprintRecord; original: ChangeUnitCandidate[];
} | undefined {
  const events = sessionEvents(runDir).map(event => asRecord(event)!).reverse();
  const published = events.findIndex(event => event.type === 'design_authority_repair' && event.stage === 'published'
    && event.phase === 'initial-design' && event.blueprint_id === blueprint.blueprint_id && event.new_revision === blueprint.revision);
  if (published < 0) return undefined;
  const attempted = events.slice(published + 1).find(event => event.type === 'design_authority_repair' && event.stage === 'attempted'
    && event.blueprint_id === blueprint.blueprint_id && event.signature === events[published].signature);
  if (!attempted?.handoff_context) return undefined;
  const original = readHandoffMaterial<{ baseline: string; pendingCandidates?: string }>(runDir, attempted.handoff_context as HandoffReference);
  if (!original.pendingCandidates) return undefined;
  return { baseline: YAML.parse(Buffer.from(original.baseline, 'base64').toString('utf8')),
    original: JSON.parse(Buffer.from(original.pendingCandidates, 'base64').toString('utf8')) };
}

/** The transaction target is an existing design identity; its run carrier may be the raw request. */
export function designRepairTarget(projectRoot: string, feature: string): ComponentBlueprintRef | ChangeUnitRef {
  if (feature.startsWith('cu-')) {
    const id = parseChangeUnitFeatureId(feature);
    return createChangeUnitRef(loadCanonicalChangeUnit(projectRoot, id.blueprintId, id.changeUnitId));
  }
  const loaded = loadCanonicalBlueprint(projectRoot, feature);
  return { artifact: 'component-blueprint@1', component_id: String(loaded.blueprint.component_id), blueprint_id: feature,
    ...currentBlueprintIdentity(loaded), target: { kind: 'blueprint', id: feature } };
}

/** Recover the existing publication cut before stale birth bindings can hide it. */
export function pendingPublishedDesignRepair(projectRoot: string, runDir: string): { phase: string; signature: string; brief: DesignRepairBriefLike } | null {
  const events = sessionEvents(runDir);
  const attempted = [...events].reverse().find(event => event.type === 'design_authority_repair'
    && (event as Record<string, unknown>).stage === 'attempted' && (event as Record<string, unknown>).handoff_context) as Record<string, unknown> | undefined;
  if (!attempted) return null;
  const attemptedIndex = events.indexOf(attempted);
  if (events.slice(attemptedIndex + 1).some(event => event.type === 'design_authority_repair'
    && (event as Record<string, unknown>).signature === attempted.signature
    && ((event as Record<string, unknown>).stage === 'failed' || (event as Record<string, unknown>).stage === 'published'
      && !((event as Record<string, unknown>).outcome === 'unrecovered' && (event as Record<string, unknown>).failed_step === 'reconcile')))) return null;
  const original = readHandoffMaterial<{ baseline: string; brief: DesignRepairBriefLike }>(runDir, attempted.handoff_context as HandoffReference);
  if (!original.brief) return null;
  const draft = path.join(runDir, 'design-repair/component-blueprint.yaml');
  const canonical = componentBlueprintPath(projectRoot, String(attempted.blueprint_id));
  if (!fs.existsSync(draft) || !fs.readFileSync(canonical).equals(fs.readFileSync(draft))) return null;
  const before = YAML.parse(Buffer.from(original.baseline, 'base64').toString('utf8')) as BlueprintRecord;
  const current = YAML.parse(fs.readFileSync(canonical, 'utf8')) as BlueprintRecord;
  if (Number(current.revision) !== Number(before.revision) + 1) return null;
  return { phase: String(attempted.phase), signature: String(attempted.signature), brief: original.brief };
}

/** 停机签名：feature + 责任阶段 + 设计 owner 阻断的检查 id 与原因码（不含 run_id、时间、草稿版本——后继借不了这些绕过判重）。 */
export function designRepairSignature(feature: string, phase: string, items: ReadonlyArray<Pick<DesignAuthorityFinding, 'check' | 'codes'> & Partial<Pick<DesignAuthorityFinding, 'artifacts'>>>, inputFingerprint?: string): string {
  const checks = items.map(item => `${/^(coding|ut):/.test(item.check) && item.artifacts?.length
    ? `${item.check.split(':')[0]}:${[...item.artifacts].sort().join(',')}` : item.check}[${[...item.codes].sort().join(',')}]`).sort();
  return crypto.createHash('sha256').update(stableStringify({ feature, phase, checks, ...(inputFingerprint ? { inputFingerprint } : {}) }), 'utf8').digest('hex');
}

/** Existing semantic digest, excluding only the CU audit fields rewritten by this publisher. */
export function designRepairInputFingerprint(projectRoot: string, feature: string): string | undefined {
  try {
    const { identityNeutralDigest } = require('./identity-neutral-digest') as typeof import('./identity-neutral-digest');
    let blueprintId = feature;
    if (feature.startsWith('cu-')) {
      const identity = parseChangeUnitFeatureId(feature); blueprintId = identity.blueprintId;
      const cu = structuredClone(loadCanonicalChangeUnit(projectRoot, identity.blueprintId, identity.changeUnitId).changeUnit);
      const provenance = asRecord(cu.provenance);
      if (provenance) for (const key of ['source_revision', 'observed_at', 'extraction_method']) delete provenance[key];
      const digest = identityNeutralDigest(projectRoot, 'change-unit@1', cu);
      if (digest) return digest;
    }
    const facts = blueprintAuthorContent(loadCanonicalBlueprint(projectRoot, blueprintId).blueprint);
    return crypto.createHash('sha256').update(stableStringify(facts)).digest('hex');
  } catch { return undefined; }
}

/** Compare the actual work files, with the same narrow publication exclusions as design repair. */
export function designWorkSnapshot(files: readonly string[], contents: Record<string, string> = {}): ArtifactSnapshot {
  const out: ArtifactSnapshot = {};
  for (const file of files) {
    try {
      const text = Object.prototype.hasOwnProperty.call(contents, file) ? contents[file] : fs.readFileSync(file, 'utf8');
      let value: unknown;
      try { value = YAML.parse(text); } catch { value = text; }
      const normalize = (input: unknown): unknown => {
        const record = asRecord(input);
        if (!record) return input;
        const copy = structuredClone(record);
        if (copy.artifact === 'component-blueprint@1') {
          return blueprintAuthorContent(copy);
        } else if (copy.artifact === 'change-unit@1') {
          delete copy.revision;
          for (const ref of blueprintIdentityPointers(copy)) {
            if (ref) for (const key of ['revision', 'source_fingerprint', 'artifact_sha256']) delete ref[key];
          }
          const provenance = asRecord(copy.provenance);
          if (provenance) for (const key of ['source_revision', 'observed_at', 'extraction_method']) delete provenance[key];
        }
        return copy;
      };
      // Candidate arrays wrap the exact artifact; business children with matching key names are retained.
      if (Array.isArray(value)) value = value.map(item => {
        const candidate = asRecord(item);
        return candidate && asRecord(candidate.artifact) ? { ...candidate, artifact: normalize(candidate.artifact) } : normalize(item);
      });
      else value = normalize(value);
      out[file] = { exists: true, contentHash: crypto.createHash('sha256').update(stableStringify(value)).digest('hex') };
    } catch (error) {
      if ((error as NodeJS.ErrnoException).code === 'ENOENT') out[file] = { exists: false, contentHash: '' };
      else return {}; // A failed read cannot establish no progress, even on a repeated failure.
    }
  }
  return out;
}

export function designWorkHasNoProgress(input: Parameters<typeof evaluateCompletionProgress>[0]): boolean {
  return evaluateCompletionProgress(input).halt;
}

/** A real clean denial reaches the author; only admission by a pass requires unchanged author candidates. */
export function reusableDesignQuestioning(input: {
  projectRoot: string; blueprintPath: string; blueprint: BlueprintRecord; beforeBlueprint: string; beforeDocument?: BlueprintRecord; output: string;
  providerId: string; completed: boolean; preSnapshot?: ReturnType<typeof capturePhaseInvocationSnapshot>;
  postSnapshot?: ReturnType<typeof capturePhaseInvocationSnapshot>; previous?: BlueprintRecord;
  previousBlueprint?: BlueprintRecord; previousSnapshot?: ReturnType<typeof capturePhaseInvocationSnapshot>; source?: string;
  previousComparison?: QuestioningComparisonBoundary;
  observedSnapshot?: ReturnType<typeof capturePhaseInvocationSnapshot>;
  /** Archived legacy write-in-place output, never a postimage sampled from current files. */
  afterBlueprint?: string;
  additionalInputs?: Readonly<Record<string, string>>;
  signedScopes?: ReturnType<typeof readSignedQuestioningScopes>;
  requireCounterexampleSources?: boolean;
  priorOriginalUnavailable?: boolean;
  signedBoundary?: import('./phase-write-boundary').PhaseWriteBoundaryResolution;
  snapshotOptions?: Parameters<typeof capturePhaseInvocationSnapshot>[1];
}): BlueprintRecord | null {
  if (!input.completed || !input.preSnapshot || input.preSnapshot.failureReason) return null;
  try {
    const before = input.beforeDocument ?? asRecord(YAML.parse(input.beforeBlueprint));
    if (!before) return null;
    if (input.postSnapshot) {
      const diff = diffPhaseInvocationSnapshots(input.preSnapshot, input.postSnapshot);
      if (diff.kind === 'unverifiable' || diff.kind === 'changed' && diff.changes.some(change => {
        if (path.resolve(input.projectRoot, change.path) === path.resolve(input.blueprintPath || componentBlueprintPath(input.projectRoot, String(before.blueprint_id)))) return true;
        return input.signedBoundary && affectsInvocationAuthority(input.signedBoundary, change.path, input.snapshotOptions)
          && path.resolve(input.projectRoot, change.path) !== input.signedBoundary.verifierResultPath;
      })) return null;
    } else {
      if (!input.afterBlueprint) return null;
      const after = asRecord(YAML.parse(input.afterBlueprint));
      const withoutQuestioning = (doc: BlueprintRecord): BlueprintRecord => {
        const copy = structuredClone(doc); const review = asRecord(copy.review_summary); if (review) delete review.questioning; return copy;
      };
      if (!after || stableStringify(before) !== stableStringify(after)
        && (stableStringify(withoutQuestioning(before)) !== stableStringify(withoutQuestioning(after))
          || stableStringify(parseIndependentQuestioningOutput(input.output)) !== stableStringify(asRecord(after.review_summary)?.questioning))) return null;
    }
    if (input.source && path.basename(input.source) === 'questioning-output.json'
      && readPhaseRecoveryFile(input.projectRoot, input.source).bytes?.toString('utf8') !== input.output) return null;
    const parsed = parseIndependentQuestioningOutput(input.output);
    const review = asRecord(before.review_summary) ?? {};
    // Replay the work requested in this original. Today's selector governs the next request.
    const selected = input.signedScopes ? [...input.signedScopes.keys()]
      : assessDesignQuestioning({ projectRoot: input.projectRoot, blueprintPath: input.blueprintPath, blueprint: before,
        beforeDocument: input.previousBlueprint, beforeSnapshot: input.previousSnapshot,
        previous: input.previous, observedSnapshot: input.preSnapshot, ...input.previousComparison }).selectedScopes;
    const readSignedFile = (file: string): string | null | undefined => {
      if (!isInsideProjectRoot(input.projectRoot, file)) return undefined;
      const relative = path.relative(input.projectRoot, file).replace(/\\/g, '/');
      const expected = input.preSnapshot?.entries.find(entry => entry.path === relative && entry.kind === 'file')?.sha256;
      if (!expected) return undefined;
      try {
        const bytes = readPhaseRecoveryFile(input.projectRoot, file).bytes;
        if (bytes && sha256Hex(bytes) === expected) return bytes.toString('utf8');
      } catch { /* The original file remains signed even when the current path cannot be read safely. */ }
      return null;
    };
    const result = mergeIndependentQuestioningResult(before, parsed, input.providerId,
      input.previous ?? (input.priorOriginalUnavailable ? { items: [] } : undefined), selected,
      input.source ? { path: path.relative(input.projectRoot, input.source).replace(/\\/g, '/'),
        sha256: sha256Hex(fs.existsSync(input.source) ? fs.readFileSync(input.source) : Buffer.from(input.output)) } : undefined,
      input.signedScopes, input.requireCounterexampleSources === false ? null : { projectRoot: input.projectRoot, readSignedFile });
    // Preserve the structured return, including an empty answer, for the next exact validation.
    if (attachedQuestioningBlockers(before, result).length) return result;
    if (stableStringify(blueprintAuthorContent(before)) !== stableStringify(blueprintAuthorContent(input.blueprint))
      && selectQuestioningScopes(before, input.blueprint, result, [], input.projectRoot, false).length) return null;
    for (const file of businessKnowledgeFiles(input.projectRoot, input.blueprint)) {
      const relative = path.relative(input.projectRoot, file).replace(/\\/g, '/');
      const expected = input.preSnapshot.entries.find(entry => entry.path === relative && entry.kind === 'file');
      if (!expected) return null;
      const current = input.observedSnapshot
        ? input.observedSnapshot.entries.find(entry => entry.path === relative && entry.kind === 'file')?.sha256
        : fs.existsSync(file) ? sha256Hex(fs.readFileSync(file)) : undefined;
      if (current !== expected.sha256) return null;
    }
    for (const [file, beforeText] of Object.entries(input.additionalInputs ?? {})) {
      if (compareRelatedInputSnapshots(designWorkSnapshot([file], { [file]: beforeText }), designWorkSnapshot([file])) !== 'unchanged') return null;
    }
    return result;
  } catch { return null; }
}

function questioningKnowledgeFiles(projectRoot: string, blueprint: BlueprintRecord): string[] {
  return asStrings(asRecord(asRecord(blueprint.discovery)?.inputs)?.knowledge_assets).filter(file => !/^[A-Za-z][A-Za-z0-9+.-]*:/.test(file)).flatMap(file => {
    try { return [path.resolve(projectRoot, validateProjectRelativePath(projectRoot, file, 'design questioning knowledge input'))]; }
    catch { return []; }
  });
}

/** Existing Q input hashes identify affected files; missing originals are explicit, never guessed as unchanged. */
export type QuestioningDependency = Omit<ResolutionDependency, 'exists'> & {
  exists?: boolean; recorded?: true; state?: 'unknown'; detail?: string; references?: readonly string[];
};
function questioningProcessArtifact(relative: string): string | undefined {
  return /(?:^|\/)goal-runs\/[^/]+\/phases\/(?:initial-design-questioning|design-repair-questioning)\/[^/]+\/(questioning-output\.json|checker-result\.json|blueprint-before\.yaml)$/.exec(relative)?.[1]
    ?? (/(?:^|\/)goal-runs\/[^/]+\/design-repair\/checker-result\.json$/.test(relative) ? 'checker-result.json' : undefined);
}

function isQuestioningPointer(projectRoot: string, blueprint: BlueprintRecord, filePaths: ReadonlySet<string>, ref: string): boolean {
  if (ref.includes('#') || ref.includes('\\') || /:|^\/\//.test(ref)) return false;
  const pointer = ref.startsWith('/') ? ref : '/' + ref;
  if (!resolveBlueprintPointer(blueprint, pointer)) return false;
  const absolute = path.resolve(projectRoot, ref);
  if (path.isAbsolute(ref) && !isInsideProjectRoot(projectRoot, absolute)) return true;
  if (!isInsideProjectRoot(projectRoot, absolute)) return false;
  const relative = path.relative(projectRoot, absolute).replace(/\\/g, '/');
  if (filePaths.has(relative)) return false;
  try { return !fs.statSync(absolute).isFile(); } catch { return true; }
}

function questioningItemFiles(projectRoot: string, blueprint: BlueprintRecord, previous: BlueprintRecord | undefined, filePaths: ReadonlySet<string>): string[] {
  return asRecords(previous?.items).flatMap(item => [...asStrings(item.verification_refs), ...asStrings(item.evidence_refs),
    String(asRecord(item.provenance)?.source_ref ?? '')]).flatMap(ref => {
    if (isQuestioningPointer(projectRoot, blueprint, filePaths, ref)) return [];
    const relative = questioningEvidencePath(ref);
    if (!relative) return [];
    try {
      // A declared external input stays unknown; locating its existing consumer grants no file read authorization.
      const absolute = path.resolve(projectRoot, relative);
      if (path.win32.isAbsolute(relative) && !path.isAbsolute(relative)) return [relative];
      if (!isInsideProjectRoot(projectRoot, absolute)) return [absolute];
      const inside = path.isAbsolute(relative) ? path.relative(projectRoot, relative).replace(/\\/g, '/') : relative;
      const file = path.resolve(projectRoot, validateProjectRelativePath(projectRoot, inside, 'questioning evidence input'));
      return filePaths.has(inside) || [...filePaths].some(member => member.startsWith(inside + '/'))
        || /\.[A-Za-z0-9]+$/.test(relative) || /#|:(?=\d)/.test(ref)
        || fs.lstatSync(file, { throwIfNoEntry: false })?.isDirectory() ? [file] : [];
    } catch { return []; }
  });
}

/** Bind explicit, previously declared run evidence without scanning unrelated run artifacts. */
export function questioningRunInputs(projectRoot: string, blueprint: BlueprintRecord, previous?: BlueprintRecord): string[] {
  return [...new Set(questioningItemFiles(projectRoot, blueprint, previous, new Set()).filter(file => {
    const relative = path.relative(projectRoot, file).replace(/\\/g, '/');
    return isInsideProjectRoot(projectRoot, file) && /(?:^|\/)goal-runs\//.test(relative) && !questioningProcessArtifact(relative);
  }))];
}

function verifiedQuestioningProjection(projectRoot: string, file: string, artifact: string, blueprint: BlueprintRecord): boolean {
  try {
    const text = readPhaseRecoveryFile(projectRoot, file).bytes?.toString('utf8');
    if (!text) return false;
    if (artifact === 'questioning-output.json') {
      const items = asRecords(parseIndependentQuestioningOutput(text).items);
      return items.length > 0 && items.every(item => typeof item.scope_ref === 'string' && typeof item.question === 'string'
        && ['answered_with_evidence', 'decided_with_authority', 'not_applicable'].includes(String(item.disposition)));
    }
    if (artifact === 'blueprint-before.yaml') {
      const before = asRecord(YAML.parse(text));
      return !!before && stableStringify(blueprintAuthorContent(before)) === stableStringify(blueprintAuthorContent(blueprint));
    }
    const report = asRecord(JSON.parse(text));
    const before = ['blueprint-before.yaml', 'component-blueprint.yaml'].find(name => fs.existsSync(path.join(path.dirname(file), name)));
    const beforeBytes = before && readPhaseRecoveryFile(projectRoot, path.join(path.dirname(file), before)).bytes;
    return !!beforeBytes && Array.isArray(report?.issues) && report.blueprint_sha256 === sha256Hex(beforeBytes);
  } catch { return false; }
}

interface QuestioningComparisonBoundary extends Pick<QuestioningOriginal, 'signedBoundary' | 'snapshotOptions'> {
  observedSnapshotBoundary?: QuestioningOriginal['signedBoundary'];
  observedSnapshotOptions?: QuestioningOriginal['snapshotOptions'];
  publishedRepair?: PublishedQuestioningDraft;
  beforeDocument?: BlueprintRecord;
  constructionWrites?: ReturnType<typeof constructionWriteChain>;
}

function questioningComparisonBoundary(original: QuestioningOriginal, runs?: readonly DeliveryRunFacts[], observationTime?: string): QuestioningComparisonBoundary {
  return { signedBoundary: original.signedBoundary, snapshotOptions: original.snapshotOptions,
    constructionWrites: runs && original.startedAt ? constructionWriteChain(runs, original.startedAt, observationTime) : undefined };
}

function changedComponentIndexReferences(projectRoot: string, file: string, currentSha: string, originalSha: string,
  refs: readonly string[], originalSourceHash: (file: string) => string | undefined,
  readUnchanged: (file: string) => Buffer | undefined,
  sourceWritten: (file: string, before?: string, after?: string) => boolean,
  indexWrites: ReturnType<NonNullable<QuestioningComparisonBoundary['constructionWrites']>>, inventoried: boolean): readonly string[] {
  try {
    const bytes = readPhaseRecoveryFile(projectRoot, file).bytes;
    if (!bytes || sha256Hex(bytes) !== currentSha) return refs;
    const index = parseComponentIndex(projectRoot, YAML.parse(bytes.toString('utf8')));
    // A regenerated inventory often changed only because its items record whole-source hashes.
    // Match the reconstructed bytes to the signed digest before using their other fields.
    const candidate = { ...index, components: index.components.filter(asset => originalSourceHash(asset.file)
      || !sourceWritten(asset.file, undefined, asset.source_fingerprint)).map(asset => ({
      ...asset, source_fingerprint: 'sha256:' + originalSourceHash(asset.file),
    })) };
    const writer = indexWrites?.every(write => write.producer === 'component-index');
    const first = indexWrites?.[0]?.preimage;
    const preimage = writer && typeof first === 'string' ? Buffer.from(first, 'base64') : undefined;
    const exactOriginal = preimage && sha256Hex(preimage) === originalSha
      ? parseComponentIndex(projectRoot, YAML.parse(preimage.toString('utf8'))).components
      : sha256Hex(Buffer.from(serializeComponentIndex(candidate))) === originalSha ? candidate.components : undefined;
    let sources: ComponentAsset[] | undefined;
    const fromUnchangedSources = (): ComponentAsset[] => {
      if (!sources) {
        const read = (relative: string): string | null => {
          try { return readUnchanged(path.resolve(projectRoot, relative))?.toString('utf8') ?? null; }
          catch { return null; }
        };
        sources = read('framework.config.json') !== null && read(path.relative(projectRoot, catalogPath(projectRoot))) !== null
          ? scanComponentIndex(projectRoot, read).index.components : [];
      }
      return sources;
    };
    const target = (assets: readonly ComponentAsset[], id: string): ComponentAsset | undefined => {
      const matches = assets.filter(asset => asset.id === id || asset.file + '#' + asset.symbol === id);
      return matches.length === 1 ? matches[0] : undefined;
    };
    const changed = (before?: ComponentAsset, current?: ComponentAsset): boolean => {
      if (before && current && stableStringify(before) === stableStringify(current)) return false;
      const source = current?.file ?? before?.file;
      return !source || !writer || !exactOriginal || !!(before && current && before.file !== current.file)
        || !sourceWritten(source, before?.source_fingerprint, current?.source_fingerprint);
    };
    const inventory = ({ source_fingerprint: _, ...asset }: ComponentAsset) => asset;
    const inventoryChanged = () => !exactOriginal || [...new Set([...exactOriginal, ...index.components].map(asset => asset.id))]
      .some(id => {
        const before = target(exactOriginal, id), current = target(index.components, id);
        return (!before || !current || stableStringify(inventory(before)) !== stableStringify(inventory(current))) && changed(before, current);
      });
    return refs.filter(ref => {
      const separator = ref.indexOf('#');
      if (separator < 0) return !inventoried || inventoryChanged();
      const id = ref.slice(separator + 1);
      if (id === 'components') return inventoryChanged();
      if (!isComponentId(id)) return true;
      const current = target(index.components, id);
      return changed(target(exactOriginal ?? fromUnchangedSources(), id), current);
    });
  } catch { return refs; }
}

export function questioningDependencyChanges(projectRoot: string, blueprint: BlueprintRecord, pre?: ReturnType<typeof capturePhaseInvocationSnapshot>, ownPath?: string,
  observed?: ReturnType<typeof capturePhaseInvocationSnapshot>, previous?: BlueprintRecord,
  boundary?: QuestioningComparisonBoundary): QuestioningDependency[] {
  const beforeFiles = new Map((pre?.failureReason ? [] : pre?.entries ?? []).map(entry => [entry.path, entry]));
  const afterFiles = observed && new Map(observed.entries.map(entry => [entry.path, entry]));
  const filePaths = new Set([...beforeFiles.keys(), ...(afterFiles?.keys() ?? [])]);
  const items = asRecords(previous?.items);
  const originals = new Map(items.flatMap(item => {
    const ref = asRecord(item.review_original);
    return typeof ref?.path === 'string' && typeof ref.sha256 === 'string'
      ? [[path.resolve(projectRoot, ref.path), ref.sha256] as const] : [];
  }));
  const unique = (files: Iterable<string>) => [...new Map([...files].map(file => [questioningEvidencePath(file), file])).values()];
  const authorContent = blueprintAuthorContent(blueprint);
  const authorSources = blueprintSourceRefFiles(projectRoot, authorContent, true, ref => !isQuestioningPointer(projectRoot, blueprint, filePaths, ref));
  const knowledge = questioningKnowledgeFiles(projectRoot, blueprint);
  const files = unique([...authorSources, ...knowledge, ...questioningItemFiles(projectRoot, blueprint, previous, filePaths),
    ...(!observed ? originals.keys() : [])]);
  const relativePath = (file: string) => path.relative(projectRoot, file).replace(/\\/g, '/');
  const unknown = (file: string, detail: string, recorded = false): QuestioningDependency => ({
    path: file, state: 'unknown', sha256: null, role: 'artifact', detail, ...(recorded ? { recorded: true } : {}),
  });
  const physical = (file: string) => {
    try { return fs.lstatSync(file, { throwIfNoEntry: false }); } catch { return undefined; }
  };
  const expandedFiles = [...files];
  const directories = new Set<string>();
  const failedDirectories = new Set<string>();
  const liveMembers = new Map<string, PhaseInvocationSnapshot['entries'][number]>();
  for (const file of files) {
    if (!isInsideProjectRoot(projectRoot, file)) continue;
    const relative = relativePath(file);
    const members = [...filePaths].filter(candidate => candidate.startsWith(relative + '/'));
    const isDirectory = !observed && physical(file)?.isDirectory();
    if (!members.length && !isDirectory) continue;
    directories.add(file);
    expandedFiles.push(...members.map(member => path.resolve(projectRoot, member)));
    if (isDirectory) {
      const guard = boundary?.signedBoundary;
      try {
        realProjectPath(projectRoot, relative, 'questioning evidence directory');
        const inDirectory = (candidate: string) => candidate === relative || candidate.startsWith(relative + '/');
        const immutable = guard?.immutableInputPaths?.map(candidate => relative.startsWith(candidate + '/') ? relative : candidate).filter(inDirectory);
        const snapshot = capturePhaseInvocationSnapshot({ projectRoot, protectedRoots: [relative], executionRole: guard?.executionRole ?? 'verifier',
          immutableInputPaths: immutable, verifierResultPath: guard?.verifierResultPath && inDirectory(guard.verifierResultPath) ? guard.verifierResultPath : undefined },
        { ownedPrefixes: boundary?.snapshotOptions?.ownedPrefixes, runtimeExcluded: boundary?.snapshotOptions?.runtimeExcluded,
          includeFiles: boundary?.snapshotOptions?.includeFiles?.filter(inDirectory), strictRead: true });
        if (snapshot.failureReason) failedDirectories.add(relative);
        else for (const entry of snapshot.entries) {
          liveMembers.set(entry.path, entry);
          expandedFiles.push(path.resolve(projectRoot, entry.path));
        }
      } catch { failedDirectories.add(relative); }
    }
  }
  const snapshotCovers = (relative: string, signed?: QuestioningOriginal['signedBoundary'], opts?: QuestioningOriginal['snapshotOptions']): boolean => {
    if (!signed) return false;
    const contains = (prefix: string) => {
      const normalized = prefix.replace(/\\/g, '/');
      return relative === normalized || relative.startsWith(normalized + '/');
    };
    if (relative.split('/').some(segment => ['.git', '.idea', '.hvigor', 'node_modules', 'oh_modules', 'build', 'dist'].includes(segment))) return false;
    const included = opts?.includeFiles?.some(file => file.replace(/\\/g, '/') === relative) || signed.immutableInputPaths?.some(contains);
    if (included) return true;
    if (opts?.runtimeExcluded?.some(contains)) return false;
    if (/(?:^|\/)(?:goal-runs|context)(?:\/|$)/.test(relative) && !opts?.ownedPrefixes?.some(contains)) return false;
    return !!opts?.wholeProject || signed.protectedRoots.some(contains);
  };
  const canonicalPath = componentBlueprintPath(projectRoot, String(blueprint.blueprint_id));
  const review = path.join(path.dirname(canonicalPath), 'component-blueprint.review.md');
  const publishedRepair = boundary?.publishedRepair;
  const publishedCu = publishedRepair?.changeUnit;
  const entryAt = (entries: typeof beforeFiles, name: string) => {
    const exact = entries.get(name);
    if (exact || process.platform !== 'win32') return exact;
    const matches = [...entries.values()].filter(entry => entry.path.toLowerCase() === name.toLowerCase());
    return matches.length === 1 ? matches[0] : undefined;
  };
  const readUnchanged = (file: string): Buffer | undefined => {
    const name = relativePath(file);
    const original = entryAt(beforeFiles, name), current = afterFiles && entryAt(afterFiles, name);
    if (original?.kind !== 'file' || afterFiles && (current?.kind !== 'file' || current.sha256 !== original.sha256)) return;
    const bytes = readPhaseRecoveryFile(projectRoot, file).bytes;
    if (bytes && sha256Hex(bytes) === original.sha256) return bytes;
  };
  const beforeIdentity = (relative: string): string | null | undefined => {
    const entry = entryAt(beforeFiles, relative);
    if (entry) return entry.kind === 'file' ? entry.sha256 : undefined;
    if (!pre || pre.failureReason || !snapshotCovers(relative, boundary?.signedBoundary, boundary?.snapshotOptions)) return;
    for (let dir = path.posix.dirname(relative); dir !== '.'; dir = path.posix.dirname(dir)) {
      if (entryAt(beforeFiles, dir)?.kind === 'symlink') return;
    }
    return null;
  };
  const observedIdentity = (relative: string): string | null | undefined => {
    if (afterFiles) {
      const entry = entryAt(afterFiles, relative);
      if (entry) return entry.kind === 'file' ? entry.sha256 : undefined;
      return snapshotCovers(relative, boundary?.observedSnapshotBoundary, boundary?.observedSnapshotOptions) ? null : undefined;
    }
    try {
      const file = path.resolve(projectRoot, relative);
      const stat = fs.lstatSync(file, { throwIfNoEntry: false });
      if (!stat) return null;
      const bytes = stat.isFile() && readPhaseRecoveryFile(projectRoot, file).bytes;
      return bytes ? sha256Hex(bytes) : undefined;
    } catch { return undefined; }
  };
  const sourceWritten = (relative: string, beforeFingerprint?: string, afterFingerprint?: string): boolean => {
    const before = beforeIdentity(relative), after = observedIdentity(relative);
    return before !== undefined && after !== undefined
      && (!beforeFingerprint || beforeFingerprint === `sha256:${before}`)
      && (!afterFingerprint || afterFingerprint === `sha256:${after}`)
      && !!boundary?.constructionWrites?.(relative, before, after);
  };
  const canonicalSha = (): string | undefined => {
    if (afterFiles) {
      const canonical = afterFiles.get(relativePath(canonicalPath));
      return canonical?.kind === 'file' ? canonical.sha256 : undefined;
    }
    try {
      const bytes = readPhaseRecoveryFile(projectRoot, canonicalPath).bytes;
      if (bytes && stableStringify(YAML.parse(bytes.toString('utf8'))) === stableStringify(blueprint)) return sha256Hex(bytes);
    } catch { /* The draft keeps ordinary dependency comparison if its current canonical cannot be verified. */ }
  };
  const publishedCuCurrent = publishedCu && (() => {
    let compared: { aligned: boolean; sha?: string } | undefined;
    return () => {
      if (compared) return compared;
      try {
        const bytes = readPhaseRecoveryFile(projectRoot, publishedCu.canonicalPath).bytes;
        if (!bytes) return compared = { aligned: false };
        const sha = sha256Hex(bytes), relative = relativePath(publishedCu.canonicalPath);
        const observedCanonical = afterFiles?.get(relative);
        if (afterFiles && (observedCanonical?.kind !== 'file' || observedCanonical.sha256 !== sha)) return compared = { aligned: false };
        const previousCanonical = beforeFiles.get(relative);
        const aligned = previousCanonical?.kind === 'file' && (previousCanonical.sha256 === publishedCu.beforeCanonicalSha256
          ? changeUnitPublicationContent(asChangeUnitArtifact(YAML.parse(bytes.toString('utf8')))) === publishedCu.content
          : previousCanonical.sha256 === sha);
        return compared = { aligned, sha };
      } catch { return compared = { aligned: false }; }
    };
  })();
  return unique(expandedFiles).flatMap<QuestioningDependency>(file => {
    // Both candidate and canonical references identify the blueprint facts already compared by stable scope.
    if (questioningEvidencePath(file) === questioningEvidencePath(canonicalPath)
      || ownPath && questioningEvidencePath(file) === questioningEvidencePath(ownPath)) return [];
    const relative = relativePath(file);
    const inside = path.isAbsolute(file) && isInsideProjectRoot(projectRoot, file);
    if (!inside) return [unknown(file, '仓外、未读取；存在性及内容未知，不据此判为缺失。')];
    if (failedDirectories.has(relative)) return [unknown(file, '目录成员不能同原签发证据比较。', !!pre)];
    if ([...failedDirectories].some(dir => relative.startsWith(dir + '/'))) return [];
    if (questioningEvidencePath(file) === questioningEvidencePath(review) && fs.existsSync(file)) {
      try {
        const header = asRecord(YAML.parse(/^---\r?\n([\s\S]*?)\r?\n---/.exec(fs.readFileSync(realProjectPath(projectRoot, relative, 'questioning review projection'), 'utf8'))?.[1] ?? ''));
        const source = asRecord(header?.derived_from);
        if (String(header?.projection).startsWith('component-blueprint-review@') && source?.artifact === 'component-blueprint@1'
          && source.blueprint_id === blueprint.blueprint_id && source.component_id === blueprint.component_id) return [];
      } catch { /* Preserve the actual dependency when its projection identity cannot be read. */ }
      // A malformed or unrelated document remains an actual changed input.
    }
    if (observed?.failureReason) return [unknown(file, '现有快照不能证明引用来源。')];
    const original = originals.get(file);
    const old = entryAt(beforeFiles, relative);
    const isPublishedCuDraft = publishedCu?.draftPath === file;
    const signedDraftInput = publishedRepair?.draftInputs.get(file);
    const wasCovered = pre && !pre.failureReason && snapshotCovers(relative, boundary?.signedBoundary, boundary?.snapshotOptions);
    const expected = !observed && original ? original : old?.sha256
      ?? (!wasCovered ? signedDraftInput : undefined);
    const outsideObservation = afterFiles && !entryAt(afterFiles, relative) && boundary?.observedSnapshotBoundary
      && !snapshotCovers(relative, boundary.observedSnapshotBoundary, boundary.observedSnapshotOptions);
    if (outsideObservation && !signedDraftInput && publishedRepair?.draftPath !== file) {
      return [unknown(file, '该引用未纳入当前签发采集，不能据此判为删除。', !!expected)];
    }
    let exists = false, sha256: string | null = null, kind: 'file' | 'symlink' | undefined;
    if (afterFiles && !outsideObservation || liveMembers.has(relative)) {
      const entry = afterFiles && entryAt(afterFiles, relative) || liveMembers.get(relative);
      sha256 = entry?.sha256 ?? null; kind = entry?.kind; exists = !!entry;
    } else {
      try {
        const stat = fs.lstatSync(file, { throwIfNoEntry: false });
        if (stat?.isFile() || stat?.isSymbolicLink()) {
          exists = true;
          kind = stat.isSymbolicLink() ? 'symlink' : 'file';
          const bytes = kind === 'symlink' ? Buffer.from(fs.readlinkSync(path.join(
            realProjectPath(projectRoot, path.dirname(relative), 'questioning evidence link parent'), path.basename(relative))))
            : original ? readPhaseRecoveryFile(projectRoot, file).bytes
              : fs.readFileSync(realProjectPath(projectRoot, relative, 'questioning evidence input'));
          if (bytes) sha256 = sha256Hex(bytes);
        }
      } catch { return [unknown(file, '来源当前不可读取，需按原依据复核。', !!expected)]; }
    }
    if (expected && sha256 === expected && (old ? old.kind === kind : !signedDraftInput || kind === 'file')) {
      const canonicalCu = isPublishedCuDraft && publishedCuCurrent?.();
      if (canonicalCu && !canonicalCu.aligned) return [canonicalCu.sha
        ? { path: file, exists: true, sha256: canonicalCu.sha, role: 'artifact', recorded: true,
          detail: `草稿引用对应的正式 CU 已变化：${relativePath(publishedCu.canonicalPath)}` }
        : unknown(file, `草稿引用对应的正式 CU 无法复核：${relativePath(publishedCu.canonicalPath)}`, true)];
      return [];
    }
    // The verified repair published these same facts to both paths and only the canonical bytes gained the review result.
    if (publishedRepair && file === publishedRepair.draftPath && old?.kind === 'file' && old.sha256 === publishedRepair.beforeSha256
      && kind === 'file' && sha256 && sha256 === canonicalSha()) return [];
    if (publishedCu?.canonicalPath === file && publishedCuCurrent?.().aligned) return [];
    if (file === componentIndexPath(projectRoot) && old?.kind === 'file' && kind === 'file' && sha256) {
      const refs = [...new Set([...blueprintSourceRefs(authorContent, projectRoot), ...blueprintSourceRefs(items, projectRoot)]
        .filter(ref => questioningEvidencePath(ref, projectRoot) === questioningEvidencePath(file)))];
      const registered = asRecords(asRecord(asRecord(blueprint.discovery)?.inputs)?.knowledge_assets);
      const inventoried = knowledge.includes(file) || registered.some(asset => typeof asset.path === 'string'
        && questioningEvidencePath(asset.path, projectRoot) === questioningEvidencePath(file));
      if (refs.length || inventoried) {
        const references = changedComponentIndexReferences(projectRoot, file, sha256, old.sha256, refs, source =>
          beforeIdentity(source) ?? undefined, readUnchanged, sourceWritten,
        boundary?.constructionWrites?.(relative, old.sha256, sha256), inventoried);
        return references.length ? [{ path: file, exists, sha256, role: 'artifact', recorded: true, references }] : [];
      }
    }
    if (boundary?.constructionWrites && file !== componentIndexPath(projectRoot) && !original && !directories.has(file)) {
      const before = beforeIdentity(relative);
      const after = kind === 'file' ? sha256 ?? undefined : !exists ? observedIdentity(relative) : undefined;
      if (before !== undefined && after !== undefined && boundary.constructionWrites(relative, before, after)) return [];
    }
    if (!expected && !exists && directories.has(file)) return [];
    if (!expected && !exists) return wasCovered ? []
      : [unknown(file, '引用未记录为文件，历史采集范围或源位置不能证明。')];
    // A legacy request did not snapshot its own derived Q files. Other run evidence keeps ordinary content comparison.
    const artifact = questioningProcessArtifact(relative);
    if (!expected && artifact && verifiedQuestioningProjection(projectRoot, file, artifact, blueprint)) return [];
    return [{ path: file, exists, sha256, role: 'artifact' as const, ...(expected ? { recorded: true as const } : {}) }];
  });
}

export function assessDesignQuestioning(input: QuestioningComparisonBoundary & {
  projectRoot: string; blueprintPath: string; blueprint: BlueprintRecord;
  beforeSnapshot?: PhaseInvocationSnapshot; previous?: BlueprintRecord; observedSnapshot?: PhaseInvocationSnapshot;
  revisitFindings?: boolean;
}): { selectedScopes: string[]; affectedDependencies: QuestioningDependency[] } {
  const affectedDependencies = questioningDependencyChanges(input.projectRoot, input.blueprint, input.beforeSnapshot, input.blueprintPath,
    input.observedSnapshot, input.previous, input);
  const unverifiable = input.previous && (!input.beforeSnapshot || input.beforeSnapshot.failureReason || input.observedSnapshot?.failureReason);
  const selectedScopes = selectQuestioningScopes(unverifiable ? undefined : input.beforeDocument, input.blueprint, input.previous,
    affectedDependencies.filter(item => item.state !== 'unknown' || item.recorded)
      .flatMap<QuestioningDependencyChange>(item => item.references
        ? item.references.map(reference => ({ reference })) : [item.path]),
    input.projectRoot, input.revisitFindings);
  return { selectedScopes, affectedDependencies };
}

function knowledgeWriterAssets(input: UnattendedDesignRepairInput, blueprint: BlueprintRecord): string[] {
  if (!input.requirement || !input.brief.items.some(item => item.codes.some(code => code.startsWith('component_closure_knowledge_')))) return [];
  return businessKnowledgeFiles(input.projectRoot, blueprint).filter(file => fs.existsSync(file) && fs.lstatSync(file).isFile());
}

function businessKnowledgeFiles(projectRoot: string, blueprint: BlueprintRecord): string[] {
  const declared = questioningKnowledgeFiles(projectRoot, blueprint);
  if (!declared.length) return [];
  const writers = new Set([catalogPath(projectRoot), glossaryPath(projectRoot), architectureMdPath(projectRoot), conventionsPath(projectRoot), componentCatalogPath(projectRoot)].map(file => path.resolve(file)));
  return declared.filter(file => writers.has(file));
}

/** Confirmed candidate IDs and actual author requests own the single rebuttal, independent of the transaction bundle. */
type DesignDeclineRecipient = { runId?: string; invokeId?: string; instruction?: string; workInput?: import('./goal-phase-executor').WorkUnitInput };
export function deriveDesignDeclineFeedback(events: ReadonlyArray<object>, candidates: readonly string[],
  author?: DesignDeclineRecipient | DesignDeclineRecipient[]): { feedback: string; delivered: string[]; pending: string[] } {
  const current = new Set(candidates), declines = new Map<string, { first: number; reason: string }>();
  events.forEach((value, index) => {
    const event = value as Record<string, unknown>;
    if (event.type !== 'design_authority_repair' || event.stage !== 'failed' || event.failed_step !== 'declined'
      || !Array.isArray(event.declined_candidates) || typeof event.reason !== 'string') return;
    for (const id of event.declined_candidates) if (typeof id === 'string' && current.has(id))
      declines.set(id, { first: declines.get(id)?.first ?? index, reason: String(asRecord(event.declined_reasons)?.[id] ?? event.reason) });
  });
  const authors = Array.isArray(author) ? author : author ? [author] : [];
  const recipients = authors.map(actor => ({ actor, at: actor.invokeId ? events.findIndex(value => {
    const event = value as Record<string, unknown>;
    return event.type === 'agent_invoke_start' && event.invoke_id === actor.invokeId && (!actor.runId || event.run_id === actor.runId);
  }) : -1 }));
  const marker = (id: string) => `设计拒修反馈：${id}`;
  const delivered = [...declines].filter(([id, record]) => recipients.some(({ actor, at }) => at > record.first
    && (actor.workInput?.material ? actor.workInput.material.designDeclines?.includes(id) : actor.instruction?.includes(marker(id))))).map(([id]) => id);
  const pending = [...declines].filter(([id]) => !delivered.includes(id));
  const feedback = pending.length ? pending.map(([id, record]) =>
    `${marker(id)}\n设计 owner 经独立质询拒修，权威产物未发布：${record.reason}`).join('\n')
    + '\n原工作单元作者须据理由修自身产物或补真实新事实；同一条只给一轮反驳，旧核实不得重派。' : '';
  return { feedback, delivered, pending: pending.map(([id]) => id) };
}

/** `containmentUnresolved`：子进程收容绑定失败且没能证明它已消失——不是普通失败，由运行时走既有 agent_containment_unresolved 处置。 */
export interface DesignRepairInvokeOutcome { started: boolean; ok: boolean; detail: string; invokeId?: string; output?: string; status?: import('./goal-phase-executor').GoalPhaseExecutorStatus; skipped?: boolean; containmentUnresolved?: boolean; handoff?: boolean; preSnapshot?: ReturnType<typeof capturePhaseInvocationSnapshot>; bindingSnapshot?: ReturnType<typeof capturePhaseInvocationSnapshot>; postSnapshot?: ReturnType<typeof capturePhaseInvocationSnapshot>; storyReviewAccess?: import('./story-review-access').StoryReviewAccess }

/** Locate an original for its before-image; this never grants another execution. */
function repairRoleStart(events: GoalRunEvent[], purpose: DesignRepairPurpose, afterInvokeId?: string | null): GoalRunEvent | undefined {
  const at = events.map(event => event.type === 'design_authority_repair' && 'stage' in event && event.stage === 'attempted').lastIndexOf(true);
  if (afterInvokeId === undefined) return [...events.slice(at + 1)].reverse().find(event => event.type === 'agent_invoke_start' && event.phase === designRepairInvokeLabel(purpose));
  const lower = afterInvokeId === null ? at : events.findIndex(event => event.type === 'agent_invoke_start' && event.invoke_id === afterInvokeId);
  if (lower < at) return undefined;
  return [...events.slice(lower + 1)].reverse().find(event => event.type === 'agent_invoke_start' && event.phase === designRepairInvokeLabel(purpose));
}

/** Same existing invocation material for root, callback and detached role transports. */
export function recordDesignRepairInvocation(runDir: string, purpose: DesignRepairPurpose, invokeId: string, outcome: DesignRepairInvokeOutcome,
  initial?: { phase: 'initial-design-questioning'; blueprintPath: string; projectRoot: string }): void {
  const outputs: Record<string, string> = {};
  const archive = (name: string, file: string): void => {
    if (purpose === 'questioning') {
      try {
        const { bytes } = readPhaseRecoveryFile(initial?.projectRoot ?? runDir, file);
        if (bytes) outputs[name] = bytes.toString('base64');
      } catch { /* Link or unreadable targets are still visible to the signed snapshot check. */ }
    } else if (fs.existsSync(file)) outputs[name] = fs.readFileSync(file).toString('base64');
  };
  if (initial) {
    archive('initial-design-blueprint.yaml', initial.blueprintPath);
  } else {
    for (const name of ['component-blueprint.yaml', 'change-unit.yaml', 'change-unit-candidates.json', 'architecture.json']) {
      archive(name, path.join(runDir, 'design-repair', name));
    }
  }
  const recorded = { ...outcome }; delete recorded.invokeId;
  fs.writeFileSync(path.join(runDir, 'phases', initial?.phase ?? designRepairInvokeLabel(purpose), invokeId, 'design-result.json'),
    JSON.stringify({ outcome: recorded, draft_outputs: outputs }) + '\n', { flag: 'wx' });
}

export function isDesignQuestioningWriteRecovery(event: GoalRunEvent, phase: string, invokeId?: string): boolean {
  return event.type === 'phase_backtrack_requested' && 'reason' in event && event.reason === 'phase_write_violation'
    && event.from_phase === phase && event.to_phase === phase && (!invokeId || event.invoke_id === invokeId);
}

type QuestioningOriginal = {
  invokeId: string; startedAt?: string; blueprintPath?: string; beforeBlueprint: string; beforeSource: string; beforeDocument?: BlueprintRecord; output: string; source: string; completed: boolean; providerId: string;
  preSnapshot?: ReturnType<typeof capturePhaseInvocationSnapshot>; postSnapshot?: ReturnType<typeof capturePhaseInvocationSnapshot>;
  afterBlueprint?: string;
  previous?: BlueprintRecord; previousBlueprint?: BlueprintRecord;
  previousSnapshot?: ReturnType<typeof capturePhaseInvocationSnapshot>; additionalInputs: Record<string, string>;
  previousComparison?: QuestioningComparisonBoundary;
  signedScopes?: ReturnType<typeof readSignedQuestioningScopes>;
  priorOriginalUnavailable?: boolean;
  requireCounterexampleSources: boolean;
  signedBoundary?: import('./phase-write-boundary').PhaseWriteBoundaryResolution;
  snapshotOptions?: Parameters<typeof capturePhaseInvocationSnapshot>[1];
};

interface QuestioningHistory {
  runDir: string;
  events: readonly GoalRunEvent[];
  before(position: number): QuestioningHistory;
  read(start: GoalRunEvent): QuestioningOriginal | null;
}

/** Shares a fixed run history only within one synchronous read of original evidence. */
export function openDesignQuestioningHistory(runDir: string, events: readonly GoalRunEvent[], projectRoot?: string): QuestioningHistory {
  const prefixes = new Map<number, QuestioningHistory>();
  function view(length: number): QuestioningHistory {
    const existing = prefixes.get(length);
    if (existing) return existing;
    const originals = new Map<GoalRunEvent, QuestioningOriginal | null>();
    const current: QuestioningHistory = {
      runDir,
      events: length === events.length ? events : events.slice(0, length),
      before: position => view(position < 0 ? Math.max(0, length + position) : position),
      read(start) {
        if (!originals.has(start)) originals.set(start, loadQuestioningOriginal(runDir, start, current, projectRoot));
        return originals.get(start) ?? null;
      },
    };
    prefixes.set(length, current);
    return current;
  }
  return view(events.length);
}

export function signedDesignQuestioningMaterial(issued: ReturnType<typeof readExecutionRequestOriginal>) {
  return issued && issued.event.handoff_request?.sha256 === issued.reference.sha256 && issued.request.purpose === 'questioning'
    && issued.request.write_boundary?.executionRole === 'verifier' ? issued.request.context.workInput?.material.segments : undefined;
}

export function designQuestioningValidationStall(input: {
  original: QuestioningOriginal; issued: ReturnType<typeof readExecutionRequestOriginal>; blueprint: BlueprintRecord;
  inputs: PhaseInvocationSnapshot; sources: readonly string[]; material: readonly unknown[];
  issues: ReturnType<typeof questioningValidationIssues>; affectedDependencies: readonly QuestioningDependency[];
}): string | undefined {
  const { original, issued, blueprint, inputs, sources, material, issues, affectedDependencies } = input;
  const priorMaterial = signedDesignQuestioningMaterial(issued);
  if (!issued || !priorMaterial || !original.completed || original.invokeId !== issued.request.invoke_id
    || !original.beforeDocument || !original.preSnapshot || original.preSnapshot.failureReason || inputs.failureReason
    || affectedDependencies.some(item => item.state !== 'unknown' || item.recorded)
    || !material.includes(renderQuestioningValidationFeedback(issues))
    || !repeatedQuestioningValidation(issues, priorMaterial, issued.request.context.instruction ?? '')) return;
  const beforeScopes = readSignedQuestioningScopes(priorMaterial), scopes = readSignedQuestioningScopes(material);
  if (!beforeScopes || !scopes || beforeScopes.size !== scopes.size || [...beforeScopes.keys()].some(scope => !scopes.has(scope))
    || blueprint.revision !== original.beforeDocument.revision
    || stableStringify(blueprintAuthorContent(blueprint)) !== stableStringify(blueprintAuthorContent(original.beforeDocument))) return;
  const projectRoot = issued.request.context.projectRoot;
  const relative = (file: string) => path.relative(projectRoot, path.resolve(projectRoot, file)).replace(/\\/g, '/');
  const own = original.blueprintPath && relative(original.blueprintPath);
  const related = (files: readonly string[], snapshot: PhaseInvocationSnapshot) => {
    const selected = [...new Set(files.map(relative).filter(file => file !== own))].sort();
    return { files: selected, entries: snapshot.entries.filter(entry => selected.some(file => entry.path === file || entry.path.startsWith(file + '/'))) };
  };
  if (stableStringify(related(issued.request.snapshot_options?.includeFiles ?? [], original.preSnapshot))
    !== stableStringify(related(sources, inputs))) return;
  return `no_progress_guard: 独立质询已收到具体校验反馈并交回，同一蓝图及相关输入仍出现同组错误。原件：${original.source}\n${renderQuestioningValidationFeedback(issues)}`;
}

/** Project the existing invocation originals; no Q validity record is written. */
function loadQuestioningOriginal(runDir: string, start: GoalRunEvent, history: QuestioningHistory, projectRoot?: string): QuestioningOriginal | null {
  if (!start.invoke_id) return null;
  try {
    if (start.phase !== designRepairInvokeLabel('questioning') && start.phase !== 'initial-design-questioning') return null;
    const initial = start.phase === 'initial-design-questioning';
    const directory = path.join(runDir, 'phases', start.phase, start.invoke_id);
    const events = history.events;
    const session = sessionExecutionForInvoke(runDir, start.invoke_id, events);
    const issued = session ?? readExecutionRequestOriginal(runDir, start.invoke_id, events);
    const accepted = session && acceptedSessionReport(runDir, session, events);
    if (session && !accepted) return null;
    const resultFile = path.join(directory, 'design-result.json');
    let saved: { draft_outputs?: Record<string, string>; outcome?: DesignRepairInvokeOutcome; post_snapshot?: ReturnType<typeof capturePhaseInvocationSnapshot> } = {};
    if (accepted) saved = readHandoffMaterial(runDir, accepted.event.handoff_report!);
    else if (fs.existsSync(resultFile) || !initial) {
      try { saved = JSON.parse(fs.readFileSync(resultFile, 'utf8')) ?? {}; }
      catch (error) { if (!initial) throw error; }
    }
    const outputs = saved.draft_outputs ?? {};
    const beforeFile = path.join(directory, 'blueprint-before.yaml');
    const payloadName = initial ? 'initial-design-blueprint.yaml' : 'component-blueprint.yaml';
    const beforeBlueprint = fs.existsSync(beforeFile) ? fs.readFileSync(beforeFile, 'utf8')
      : outputs[payloadName] ? Buffer.from(outputs[payloadName], 'base64').toString('utf8') : '';
    const doc = asRecord(parseYamlCached(beforeFile, beforeBlueprint));
    const outcome = saved.outcome;
    const ended = accepted?.event ?? [...events].reverse().find(event => event.type === 'agent_invoke_end' && event.invoke_id === start.invoke_id);
    let output = accepted?.report.details ?? outcome?.output
      ?? (fs.existsSync(path.join(directory, 'questioning-output.json')) ? fs.readFileSync(path.join(directory, 'questioning-output.json'), 'utf8') : '');
    let afterBlueprint: string | undefined;
    let previous: BlueprintRecord | undefined;
    let priorOriginalUnavailable = false;
    let priorOriginalRejected = false;
    let missingPredecessor = false;
    const legacyDraft = path.join(directory, 'draft-output.yaml');
    const position = events.findIndex(event => event.type === 'agent_invoke_start' && event.invoke_id === start.invoke_id);
    const refused = hasConfirmedPhaseWriteViolation(events, start.invoke_id);
    if (refused) return null;
    if (initial && !session && issued?.request.context.owner.kind === 'process' && issued.request.purpose === 'questioning'
      && !saved.post_snapshot && !outcome?.postSnapshot && fs.existsSync(beforeFile) && fs.existsSync(legacyDraft)
      && ended && invocationCompleted({ ...ended, exitCode: ended.exit_code })) {
      const pre = issued.request.pre_snapshot;
      const beforeHash = sha256Hex(Buffer.from(beforeBlueprint));
      const own = pre?.entries.filter(entry => entry.kind === 'file' && entry.path.replace(/\\/g, '/').endsWith(`/${issued.request.context.feature}/blueprint/component-blueprint.yaml`)
        && entry.sha256 === beforeHash);
      const stream = (event: GoalRunEvent): string => {
        const dir = path.join(runDir, 'phases', String(event.phase), event.invoke_id!);
        return fs.existsSync(path.join(dir, 'agent-events.jsonl')) ? path.join(dir, 'agent-events.jsonl') : path.join(dir, 'agent-output.log');
      };
      let independent = issued.request.write_boundary?.executionRole === 'verifier';
      if (!independent) {
        const parser = resolveTerminalEventParser(issued.request.context.adapter);
        const scanner = createCodexTerminalScanner({}, parser); scanner.push(fs.readFileSync(stream(start), 'utf8')); scanner.flush();
        const native = scanner.state(), qId = readProviderSessionId(stream(start), issued.request.context.adapter);
        const author = [...events.slice(0, position)].reverse().find(event => event.type === 'agent_invoke_start' && event.phase === 'initial-design-author');
        const authorId = author ? readProviderSessionId(stream(author), issued.request.context.adapter) : undefined;
        independent = !!(native.completionObserved && !native.terminalFailureObserved && qId && (!author || authorId && authorId !== qId));
      }
      if (own?.length === 1 && doc?.blueprint_id === issued.request.context.feature && independent) {
        const text = fs.readFileSync(legacyDraft, 'utf8');
        const questioning = asRecord(asRecord(asRecord(YAML.parse(text))?.review_summary)?.questioning);
        if (output.trim() && (issued.request.write_boundary?.executionRole !== 'verifier' || text === beforeBlueprint)) afterBlueprint = text;
        else if (!output.trim() && issued.request.write_boundary?.executionRole !== 'verifier'
          && questioning?.status === 'complete' && stableStringify(questioning) !== stableStringify(previous)) {
          afterBlueprint = text; previous = questioning; output = JSON.stringify(questioning);
        }
      }
    }
    let previousBlueprint: BlueprintRecord | undefined, previousSnapshot: PhaseInvocationSnapshot | undefined;
    let previousComparison: QuestioningComparisonBoundary | undefined;
    // A reply can carry a full list even though its signed request only replaces selected answers.
    const root = projectRoot ?? issued?.request.write_boundary?.projectRoot;
    const signedMaterial = signedDesignQuestioningMaterial(issued);
    const signedScopes = readSignedQuestioningScopes(signedMaterial);
    let returned: BlueprintRecord[] | undefined;
    try { if (doc) returned = normalizeQuestioningItems(doc, asRecords(parseIndependentQuestioningOutput(output).items), signedScopes); }
    catch { /* Keep the completed malformed return for the original provider's format recovery. */ }
    if (root && doc && returned && [...requiredQuestioningScopes(doc).keys()].some(ref =>
      signedScopes ? !signedScopes.has(ref) : returned.filter(item => item.scope_ref === ref).length !== 1)) {
      const sources = [root === projectRoot ? history.before(position)
        : openDesignQuestioningHistory(runDir, events.slice(0, position), root)];
      let deliveryRuns: DeliveryRunFacts[] | undefined;
      if (issued && (initial || !signedScopes && start.ts)) try {
        const { readOriginalDeliveryRuns } = require('./delivery-origin') as typeof import('./delivery-origin');
        const context = issued.request.context;
        const manifest = loadGoalRunManifestFromRun(root, context.runId, { feature: context.feature });
        if (isInitialDesignManifest(manifest) && (manifest.successor_of || !signedScopes && start.ts)) {
          deliveryRuns = readOriginalDeliveryRuns(root, manifest);
          sources.push(...deliveryRuns.filter(run => isInitialDesignManifest(run.manifest) && run.manifest.run_id !== manifest.run_id)
            .map(run => openDesignQuestioningHistory(path.resolve(root, run.manifest.report_dir), run.events.filter(event =>
              !start.ts || !!event.ts && event.ts < start.ts), root)));
        }
      } catch { /* The local signed originals remain usable without proved delivery-family writes. */ }
      for (const source of sources) {
        const { original: prior, result, unavailable, missingOriginal } = latestQuestioningInHistory(source,
          ['initial-design-questioning', designRepairInvokeLabel('questioning')], root, { stopAtMissingOriginal: !!signedScopes });
        if (missingOriginal) {
          priorOriginalUnavailable = missingPredecessor = true;
          break;
        }
        priorOriginalRejected ||= unavailable;
        if (!prior?.beforeDocument || prior.beforeDocument.blueprint_id !== doc.blueprint_id || !result) continue;
        previous = result; previousBlueprint = prior.beforeDocument; previousSnapshot = prior.preSnapshot;
        priorOriginalUnavailable ||= !!prior.priorOriginalUnavailable;
        if (!signedScopes) previousComparison = {
          ...questioningComparisonBoundary(prior, deliveryRuns, start.ts),
          observedSnapshotBoundary: issued?.request.write_boundary ?? undefined, observedSnapshotOptions: issued?.request.snapshot_options,
        };
        break;
      }
      if (!previous && !missingPredecessor && !priorOriginalRejected) {
        let baseline = doc;
        if (!initial) {
          const attempt = events.slice(0, position).reverse().find(event => event.type === 'design_authority_repair'
            && 'stage' in event && event.stage === 'attempted' && 'handoff_context' in event);
          if (attempt && 'handoff_context' in attempt && attempt.handoff_context) {
            const reference = attempt.handoff_context as HandoffReference;
            const context = readHandoffMaterial<{ baseline: string }>(runDir, reference);
            baseline = asRecord(parseYamlCached(path.resolve(runDir, reference.path), Buffer.from(context.baseline, 'base64').toString('utf8'))) ?? doc;
          }
        }
        const reference = publishedQuestioningRef(baseline);
        if (reference && baseline.blueprint_id === doc.blueprint_id && typeof baseline.blueprint_id === 'string'
          && !reference.path.endsWith(`/${start.invoke_id}/questioning-output.json`)) {
          const issued = readPublishedBlueprintQuestioning(root, baseline, componentBlueprintPath(root, baseline.blueprint_id));
          if (!issued.issues.length) {
            previous = issued.result; previousBlueprint = baseline;
            priorOriginalUnavailable ||= !issued.result;
          } else priorOriginalRejected = true;
        }
      }
    }
    const blueprintPath = initial
      ? root && typeof doc?.blueprint_id === 'string' ? componentBlueprintPath(root, doc.blueprint_id) : undefined
      : path.join(runDir, 'design-repair', 'component-blueprint.yaml');
    return { invokeId: start.invoke_id, startedAt: start.ts, blueprintPath, beforeBlueprint,
      beforeSource: fs.existsSync(beforeFile) ? beforeFile : accepted?.event.handoff_report ? path.resolve(runDir, accepted.event.handoff_report.path) : resultFile,
      ...(doc ? { beforeDocument: doc } : {}), output, source: fs.existsSync(path.join(directory, 'questioning-output.json')) ? path.join(directory, 'questioning-output.json')
      : accepted?.event.handoff_report ? path.resolve(runDir, accepted.event.handoff_report.path)
      : outcome?.output ? resultFile : afterBlueprint ? legacyDraft : resultFile,
      completed: !!ended && !hasSignedPhaseInputDrift(events, start.invoke_id)
        && (issued ? handbackInvocationCompleted(runDir, issued, ended, events) : invocationCompleted({ ...ended, exitCode: ended.exit_code })),
      providerId: initial ? 'initial-design-questioning' : DESIGN_REPAIR_QUESTIONING_PROVIDER,
      preSnapshot: issued?.request.pre_snapshot ?? (initial ? undefined : outcome?.preSnapshot), postSnapshot: saved.post_snapshot ?? outcome?.postSnapshot,
      ...(issued?.request.write_boundary ? { signedBoundary: issued.request.write_boundary, snapshotOptions: issued.request.snapshot_options } : {}),
      ...(afterBlueprint ? { afterBlueprint } : {}), previous, previousBlueprint, previousSnapshot, previousComparison, signedScopes,
      requireCounterexampleSources: hasQuestioningCounterexampleSourceRule(signedMaterial), priorOriginalUnavailable: priorOriginalUnavailable && !priorOriginalRejected,
      additionalInputs: Object.fromEntries(['change-unit.yaml', 'change-unit-candidates.json', 'architecture.json'].filter(name => typeof outputs[name] === 'string')
        .map(name => [path.join(runDir, 'design-repair', name), Buffer.from(outputs[name], 'base64').toString('utf8')])),
    };
  } catch { return null; }
}

function questioningOriginal(runDir: string, start: GoalRunEvent, originalEvents?: readonly GoalRunEvent[], projectRoot?: string): QuestioningOriginal | null {
  try { return openDesignQuestioningHistory(runDir, originalEvents ?? sessionEvents(runDir), projectRoot).read(start); }
  catch { return null; }
}

export { questioningOriginal as readDesignQuestioningOriginal };

export function readPublishedManagedQuestioning(projectRoot: string, file: string, blueprint: BlueprintRecord,
  canonicalPath: string): PublishedBlueprintQuestioning {
  const invocation = path.dirname(file);
  const phase = path.basename(path.dirname(invocation));
  const runDir = path.dirname(path.dirname(path.dirname(invocation)));
  const events = sessionEvents(runDir);
  const start = events.find(event => event.type === 'agent_invoke_start' && event.phase === phase && event.invoke_id === path.basename(invocation));
  const original = start && questioningOriginal(runDir, start, events, projectRoot);
  const before = original?.beforeDocument;
  const beforeFile = original?.blueprintPath;
  const beforeRelative = beforeFile && path.relative(projectRoot, beforeFile).replace(/\\/g, '/');
  const beforeHash = sha256Hex(Buffer.from(original?.beforeBlueprint ?? ''));
  if (!original?.completed || !before || !beforeRelative || path.relative(original.source, file)
    || original.signedBoundary?.executionRole !== 'verifier'
    || !original.preSnapshot?.entries.some(entry => entry.kind === 'file' && entry.path === beforeRelative && entry.sha256 === beforeHash)
    || before.revision !== blueprint.revision
    || stableStringify(blueprintAuthorContent(before)) !== stableStringify(blueprintAuthorContent(blueprint))) {
    throw new Error('原件缺同版设计前像或独立调用签发。');
  }
  const result = reusableDesignQuestioning({ ...original, additionalInputs: {}, observedSnapshot: original.preSnapshot,
    projectRoot, blueprintPath: beforeFile ?? canonicalPath, blueprint: before });
  if (!result) throw new Error('原件未通过调用完成及只读范围核对。');
  const issues = questioningValidationIssues(blueprint, result, projectRoot);
  return { result, issues: original.priorOriginalUnavailable && original.signedScopes
    ? issues.filter(problem => problem.id !== 'blueprint_questioning_coverage_missing' || original.signedScopes!.has(problem.scope_ref ?? ''))
    : issues };
}

interface PublishedQuestioningDraft {
  draftPath: string;
  beforeSha256: string;
  draftInputs: ReadonlyMap<string, string>;
  changeUnit?: { draftPath: string; draftSha256: string; canonicalPath: string; beforeCanonicalSha256: string; content: string };
}

/** Connect an already verified independent answer to its transaction's canonical publication. */
export function publishedDesignQuestioning(runDir: string, events: readonly GoalRunEvent[], original: QuestioningOriginal,
  blueprintPath: string, blueprint: BlueprintRecord, projectRoot: string): PublishedQuestioningDraft | undefined {
  const before = original.beforeDocument;
  if (!original.completed || original.providerId !== DESIGN_REPAIR_QUESTIONING_PROVIDER || !before || !original.preSnapshot
    || original.signedBoundary?.executionRole !== 'verifier' || before.revision !== blueprint.revision
    || stableStringify(blueprintAuthorContent(before)) !== stableStringify(blueprintAuthorContent(blueprint))) return;
  const relative = (file: string) => path.relative(projectRoot, file).replace(/\\/g, '/');
  const canonicalPath = componentBlueprintPath(projectRoot, String(blueprint.blueprint_id));
  if (path.relative(canonicalPath, blueprintPath) !== '') return;
  const invoke = events.findIndex(event => event.type === 'agent_invoke_start' && event.phase === designRepairInvokeLabel('questioning')
    && event.invoke_id === original.invokeId && !!event.handoff_request);
  if (invoke < 0) return;
  const attempted = events.slice(0, invoke).reverse().find(event => event.type === 'design_authority_repair' && 'stage' in event && event.stage === 'attempted');
  if (!attempted || !('signature' in attempted) || !('handoff_context' in attempted) || !attempted.handoff_context
    || !('blueprint_id' in attempted) || attempted.blueprint_id !== blueprint.blueprint_id || !('preauthorization' in attempted)
    || ![DESIGN_REPAIR_PREAUTH_KEY, `${relative(runDir)}/manifest.json#requirement`].includes(String(attempted.preauthorization).replace(/\\/g, '/'))) return;
  const end = events.findIndex((event, index) => index > invoke && event.type === 'agent_invoke_end' && event.invoke_id === original.invokeId);
  if (end < 0) return;
  const next = events.slice(invoke + 1).find(event => event.type === 'agent_invoke_start'
    && [designRepairInvokeLabel('author'), designRepairInvokeLabel('questioning')].includes(String(event.phase))
    || event.type === 'design_authority_repair' && 'stage' in event && ['attempted', 'published'].includes(String(event.stage)));
  if (!next || events.indexOf(next) <= end || next.type !== 'design_authority_repair' || !('stage' in next) || next.stage !== 'published'
    || next.phase !== attempted.phase || !('signature' in next) || next.signature !== attempted.signature
    || !('blueprint_id' in next) || next.blueprint_id !== blueprint.blueprint_id || !('new_revision' in next) || next.new_revision !== blueprint.revision
    || !('admission_after_questioning' in next) || next.admission_after_questioning !== 'pass'
    || !('files' in next) || !asStrings(next.files).some(file => file.replace(/\\/g, '/') === relative(canonicalPath))) return;
  try {
    const context = readHandoffMaterial<{ baseline: string }>(runDir, attempted.handoff_context as HandoffReference);
    const draftPath = path.join(runDir, 'design-repair', path.basename(canonicalPath));
    const beforeSha256 = sha256Hex(Buffer.from(original.beforeBlueprint));
    const recorded = (file: string) => original.preSnapshot!.entries.find(entry => entry.path === relative(file) && entry.kind === 'file')?.sha256;
    if (recorded(draftPath) !== beforeSha256 || recorded(canonicalPath) !== sha256Hex(Buffer.from(context.baseline, 'base64'))) return;
    const draftInputs = new Map<string, string>();
    const proof: PublishedQuestioningDraft = { draftPath, beforeSha256, draftInputs };
    for (const [file, text] of Object.entries(original.additionalInputs)) {
      if (path.dirname(file) !== path.dirname(draftPath)) continue;
      const draftSha256 = recorded(file);
      if (!draftSha256 || draftSha256 !== sha256Hex(Buffer.from(text))) continue;
      draftInputs.set(file, draftSha256);
      if (path.basename(file) !== 'change-unit.yaml') continue;
      const candidate = asChangeUnitArtifact(YAML.parse(text));
      if (candidate.blueprint_id !== blueprint.blueprint_id || candidate.component_id !== blueprint.component_id) continue;
      const canonicalPath = changeUnitPath(projectRoot, candidate.blueprint_id, candidate.change_unit_id);
      const beforeCanonicalSha256 = recorded(canonicalPath);
      if (beforeCanonicalSha256) proof.changeUnit = { draftPath: file, draftSha256, canonicalPath, beforeCanonicalSha256, content: changeUnitPublicationContent(candidate) };
    }
    return proof;
  } catch { /* Missing transaction material cannot prove draft publication. */ }
}

/** Latest completed usable original, with unavailable returns kept out of public business context. */
export function latestUsableDesignQuestioning(runDir: string, phases: readonly string[], projectRoot: string, originalEvents?: readonly GoalRunEvent[]) {
  return latestQuestioningInHistory(openDesignQuestioningHistory(runDir, originalEvents ?? sessionEvents(runDir), projectRoot), phases, projectRoot);
}

function latestQuestioningInHistory(history: QuestioningHistory, phases: readonly string[], projectRoot: string,
  options: { from?: number; accepts?: (original: QuestioningOriginal, result: BlueprintRecord) => boolean; stopAtMissingOriginal?: boolean } = {}): {
  original: QuestioningOriginal | null; result: BlueprintRecord | null; unavailable: boolean; missingOriginal?: boolean;
} {
  let unavailable = false;
  for (const start of history.events.slice(options.from).reverse()) {
    if (start.type !== 'agent_invoke_start' || !phases.includes(String(start.phase))) continue;
    const original = history.read(start);
    if (!original && start.invoke_id && options.stopAtMissingOriginal && !hasConfirmedPhaseWriteViolation(history.events, start.invoke_id)
      && !hasSignedPhaseInputDrift(history.events, start.invoke_id)) {
      const end = [...history.events].reverse().find(event => event.type === 'agent_invoke_end' && event.invoke_id === start.invoke_id);
      const directory = path.join(history.runDir, 'phases', String(start.phase), start.invoke_id);
      if (end && invocationCompleted({ ...end, exitCode: end.exit_code }) && (
        !fs.existsSync(directory)
        || (end.handoff_report ? !fs.existsSync(path.resolve(history.runDir, end.handoff_report.path))
          : !['design-result.json', 'questioning-output.json'].some(name => fs.existsSync(path.join(directory, name))))
        || !!start.handoff_request && !fs.existsSync(path.resolve(history.runDir, start.handoff_request.path)))) {
        // An older answer may have been corrected by this exact predecessor.
        return { original: null, result: null, unavailable, missingOriginal: true };
      }
    }
    if (!original?.completed) continue;
    try {
      const blueprint = original.beforeDocument;
      const result = blueprint && reusableDesignQuestioning({ ...original, additionalInputs: {}, observedSnapshot: original.preSnapshot,
        projectRoot, blueprintPath: original.blueprintPath ?? '', blueprint });
      if (result) {
        if (!options.accepts || options.accepts(original, result)) return { original, result, unavailable };
        continue;
      }
    } catch { /* An unusable return is not a new public Q baseline. */ }
    unavailable = true;
  }
  return { original: null, result: null, unavailable };
}

function publishedQuestioningBaseline(projectRoot: string, canonicalPath: string, canonical: BlueprintRecord, runs?: readonly DeliveryRunFacts[]) {
  if (!runs || asRecord(reviewOf(canonical).admission)?.status !== 'pass') return;
  const canonicalContent = stableStringify(blueprintAuthorContent(canonical));
  for (const run of runs) {
    if (!isInitialDesignManifest(run.manifest)) continue;
    const runDir = path.resolve(projectRoot, run.manifest.report_dir);
    let publishedRepair: PublishedQuestioningDraft | undefined;
    const usable = latestQuestioningInHistory(openDesignQuestioningHistory(runDir, run.events, projectRoot),
      ['initial-design-questioning', designRepairInvokeLabel('questioning')], projectRoot, { accepts: (original, result) => {
        if (result.status !== 'complete' || independentQuestioningBlockers(result).length) return false;
        if (original.providerId === DESIGN_REPAIR_QUESTIONING_PROVIDER) {
          publishedRepair = publishedDesignQuestioning(runDir, run.events, original, canonicalPath, canonical, projectRoot);
          return !!publishedRepair;
        }
        const before = original.beforeDocument;
        return !!before && before.revision === canonical.revision && stableStringify(blueprintAuthorContent(before)) === canonicalContent;
      } });
    if (usable.original) return { ...usable, publishedRepair };
  }
}

export interface DesignRepairInvocationGuard {
  imageInputs?: readonly HandoffReference[];
  storyTools?: import('./goal-phase-executor').StoryToolGrant;
  /** Direct Story tool invocations bind to the existing publication lock owner. */
  storyPublicationOwner?: string;
  pre: ReturnType<typeof capturePhaseInvocationSnapshot>;
  resolution: Parameters<typeof capturePhaseInvocationSnapshot>[0]
    & Pick<Partial<import('./phase-write-boundary').PhaseWriteBoundaryResolution>, 'domains'>;
  options: Parameters<typeof capturePhaseInvocationSnapshot>[1];
  /** Same current facts for the coordinator; never serialized as a second state/protocol. */
  evaluation?: CompletionEvaluation;
  history?: readonly CompletionEvaluation[];
  feedbackDelivered?: boolean;
  material?: readonly unknown[];
}

function priorRepairFeedback(projectRoot: string, runs: readonly { manifest: { report_dir: string }; events: GoalRunEvent[] }[], blueprintId: string): string[] {
  const failed = runs.flatMap(run => run.events.map((event, index) => ({ run, event, index })))
    .filter(item => item.event.type === 'design_authority_repair' && 'blueprint_id' in item.event && item.event.blueprint_id === blueprintId
      && 'stage' in item.event && 'failed_step' in item.event
      && (item.event.stage === 'failed' && item.event.failed_step === 'questioning'
        || item.event.stage === 'published' && 'outcome' in item.event && item.event.outcome === 'unrecovered' && ['probe', 'reconcile'].includes(String(item.event.failed_step))))
    .sort((a, b) => String(a.event.ts).localeCompare(String(b.event.ts))).at(-1);
  if (!failed) return [];
  const runDir = path.resolve(projectRoot, failed.run.manifest.report_dir);
  if ('stage' in failed.event && failed.event.stage === 'published') return [`前次真实发布后的调和/探针仍未恢复：${runDir}/events.jsonl\n${String('reason' in failed.event ? failed.event.reason : '')}`];
  const beforeFailure = failed.run.events.slice(0, failed.index);
  const start = repairRoleStart(beforeFailure, 'questioning');
  if (!start?.invoke_id) return [];
  const issued = sessionExecutionForInvoke(runDir, start.invoke_id);
  const accepted = issued && acceptedSessionReport(runDir, issued);
  const source = accepted?.event.handoff_report ? path.resolve(runDir, accepted.event.handoff_report.path)
    : path.join(runDir, 'phases', designRepairInvokeLabel('questioning'), start.invoke_id, 'design-result.json');
  try {
    const saved = accepted?.event.handoff_report ? readHandoffMaterial<{ draft_outputs?: Record<string, string>; report?: { details?: string }; outcome?: DesignRepairInvokeOutcome }>(runDir, accepted.event.handoff_report)
      : JSON.parse(fs.readFileSync(source, 'utf8')) as { draft_outputs?: Record<string, string>; report?: { details?: string }; outcome?: DesignRepairInvokeOutcome };
    const draft = saved.draft_outputs?.['component-blueprint.yaml'];
    const doc = draft && asRecord(YAML.parse(Buffer.from(draft, 'base64').toString('utf8')));
    const returned = saved.outcome?.output ?? saved.report?.details;
    const denied = returned ? independentQuestioningBlockers(parseIndependentQuestioningOutput(returned)) : [];
    return denied.length ? [`前次同请求事务的真实质询差额（交原作者返修，不沿用旧通过或发布结论）：${source}\n${denied.map(item => `${String(item.scope_ref)}：${String(item.question)}\n${String(item.answer ?? '')}\nverification_refs: ${JSON.stringify(item.verification_refs ?? [])}`).join('\n\n')}`] : [];
  } catch {
    return [`前次质询原件暂不可读：${source}；原失败说明仅作线索：${String('reason' in failed.event ? failed.event.reason : '')}`];
  }
}

export interface UnattendedDesignRepairInput {
  /** Original unattended task, supplied by the runner, not a draft or a new requirement. */
  requirement?: string;
  requestSource?: Pick<import('./automatic-request').PreparedDesignRequest, 'requestFile' | 'intake' | 'externalSource' | 'sourceRefs' | 'materialSources' | 'currentScopeItems' | 'replacedSourceItems'>;
  projectRoot: string;
  frameworkRoot: string;
  feature: string;
  /** Actual canonical design subject when the running request is still anchored before CU construction. */
  designTarget?: ComponentBlueprintRef | ChangeUnitRef;
  phase: string;
  runId: string;
  /** run 目录（工程相对）——草稿与调用日志都在这里，属于本次调用必要的运行时写入。 */
  reportDir: string;
  brief: DesignRepairBriefLike;
  signature: string;
  heldFeatureLock: HeldFeatureLock | null;
  /** 调用期间运行时自己会写的其它路径（本 feature 锁的心跳），工程相对。 */
  runtimeWrites: string[];
  emit: (event: Record<string, unknown>) => void;
  invoke: (purpose: DesignRepairPurpose, prompt: string, guard?: DesignRepairInvocationGuard) => Promise<DesignRepairInvokeOutcome>;
  /** 尝试期间多持的锁登记进运行时的统一放锁（信号处理也经它）；null = 已释放。 */
  registerLockRelease: (release: (() => void) | null) => void;
  /** 开始记录运行时经唯一发射口写出的事件行；返回的函数停止记录并交回记下的行（原顺序）。 */
  recordEventLines: () => () => Array<{ file: string; line: string }>;
  /** Root requests return to the existing P1/P2 readiness reader instead of probing a fictional CU run. */
  recheckReadiness?: (publication: Record<string, unknown>) => { ready: boolean; reason?: string };
  /** Trusted existing force-resume input; never inferred from transport or elapsed time. */
  forceResume?: boolean;
}

export type UnattendedDesignRepairResult =
  | { outcome: 'handoff'; reason: string }
  | { outcome: 'waiting'; step: DesignRepairPurpose; reason: string }
  | { outcome: 'not_dispatched'; reason: string }
  | { outcome: 'failed'; step: string; reason: string; evaluation?: CompletionEvaluation }
  /** 草稿外改动，或必需快照不可验证（`changes` 为空）——两者都走既有违规处置，不降为设计等待。 */
  | { outcome: 'violation'; step: DesignRepairPurpose; reason: string; changes: PhaseInvocationChange[]; preSnapshot: string; postSnapshot: string; recheckCurrentInputs?: true }
  | { outcome: 'published'; recovered: boolean; step?: string; revision: number; reason: string }
  /** 收容未证明消失：不发布、不再启动下一次调用、不挂设计探针。 */
  | { outcome: 'containment_unresolved'; step: DesignRepairPurpose; reason: string };

class AttemptFailure extends Error {
  constructor(
    readonly step: string, message: string,
    readonly violation?: Omit<Extract<UnattendedDesignRepairResult, { outcome: 'violation' }>, 'outcome' | 'reason' | 'step'>,
    readonly containmentUnresolved = false,
  ) { super(message); }
}

class AttemptWaiting extends Error {
  constructor(readonly step: DesignRepairPurpose, message: string) { super(message); }
}

class QuestioningFormatFailure extends AttemptFailure {
  constructor(step: string, message: string, readonly declineRetry = false) { super(step, message); }
}

const canon = (value: unknown): string => stableStringify(value ?? null);

/** Publication audit and blueprint identities are maintained by the existing reconciler. */
function changeUnitPublicationContent(value: ReturnType<typeof asChangeUnitArtifact>): string {
  const copy = structuredClone(value);
  delete (copy as Partial<typeof copy>).revision;
  for (const ref of blueprintIdentityPointers(copy as unknown as Record<string, unknown>)) {
    if (ref) for (const key of ['revision', 'source_fingerprint', 'artifact_sha256']) delete ref[key];
  }
  for (const key of ['extraction_method', 'source_revision', 'observed_at']) delete (copy.provenance as unknown as Record<string, unknown>)[key];
  return canon(copy);
}
const reviewOf = (doc: BlueprintRecord): Record<string, unknown> => asRecord(doc.review_summary) ?? {};

/** 运行时随后覆盖的根 provenance 登记键（与下方登记同一组）。 */
const RUNTIME_PROVENANCE_KEYS = ['source_kind', 'source_ref', 'source_revision', 'observed_at', 'extraction_method'] as const;

const setOrDelete = (record: Record<string, unknown>, key: string, value: unknown): void => {
  if (value === undefined) delete record[key]; else record[key] = structuredClone(value);
};

/** 两份文档不同的位置（点分路径，对象逐键、等长数组逐项下钻；其余整体算一处）。 */
function differingPaths(a: unknown, b: unknown, at = ''): string[] {
  if (canon(a) === canon(b)) return [];
  if (Array.isArray(a) && Array.isArray(b) && a.length === b.length) return a.flatMap((item, i) => differingPaths(item, b[i], `${at}[${i}]`));
  const ra = asRecord(a);
  const rb = asRecord(b);
  if (ra && rb && !Array.isArray(a) && !Array.isArray(b)) {
    return [...new Set([...Object.keys(ra), ...Object.keys(rb)])].flatMap(key => differingPaths(ra[key], rb[key], at ? `${at}.${key}` : key));
  }
  return [at || '(根)'];
}

/**
 * 编写调用的授权边界（plan 9c3d7e1a t6 codex 第五轮）：草稿与基线逐字段比，只允许本次 B1 发现项定位到的字段子树
 * 与运行时随后覆盖的字段（revision、根 provenance 五个登记键、derived_results）不同。
 * 做法：把这些位置在草稿副本里还原成基线值，剩下的差异就是越权的位置。
 */
export function outOfScopePaths(base: BlueprintRecord, draft: BlueprintRecord, blueprintId: string, items: readonly DesignAuthorityFinding[]): string[] {
  const normalized = structuredClone(draft);
  setOrDelete(normalized, 'revision', base.revision);
  setOrDelete(normalized, 'derived_results', base.derived_results);
  const provenance = asRecord(normalized.provenance);
  if (provenance) for (const key of RUNTIME_PROVENANCE_KEYS) setOrDelete(provenance, key, asRecord(base.provenance)?.[key]);
  const targetOf = (doc: BlueprintRecord, target: { kind: string; view_id?: string; id: string }): Record<string, unknown> | undefined => {
    try { return asRecord(resolveBlueprintTarget(doc, target as Parameters<typeof resolveBlueprintTarget>[1])); } catch { return undefined; }
  };
  for (const item of items) {
    for (const location of item.locations ?? []) {
      if (location.blueprint_id !== blueprintId) continue;
      const from = targetOf(base, location.target);
      const to = targetOf(normalized, location.target);
      if (!from || !to) continue;
      const keys = location.field.split('.');
      const leaf = keys.pop()!;
      const parentOf = (node: Record<string, unknown>): Record<string, unknown> | undefined => keys.reduce<Record<string, unknown> | undefined>((at, key) => asRecord(at?.[key]), node);
      const fromParent = parentOf(from);
      const toParent = parentOf(to);
      if (!fromParent || !toParent) continue;
      if (item.codes.includes('authority_content_not_machine_structure')) setOrDelete(toParent, leaf, fromParent[leaf]);
    }
  }
  return differingPaths(base, normalized);
}

const sha256Hex = (bytes: Buffer): string => crypto.createHash('sha256').update(bytes).digest('hex');

/** 蓝图工作区里现有的全部 run 事件文件（本 run、祖先 run 与兄弟 CU 的 run）：判重、预算与会话分段的输入。 */
function workspaceEventFiles(workspace: string): string[] {
  const files: string[] = [];
  const subdirs = (dir: string): string[] => {
    try { return fs.readdirSync(dir, { withFileTypes: true }).filter(entry => entry.isDirectory()).map(entry => path.join(dir, entry.name)); } catch { return []; }
  };
  for (const unit of [workspace, ...subdirs(workspace)]) {
    for (const run of subdirs(path.join(unit, 'goal-runs'))) {
      const file = path.join(run, 'events.jsonl');
      if (fs.existsSync(file)) files.push(file);
    }
  }
  return files.sort();
}

/**
 * 事件文件的整文件期望值核对（调用期间它们唯一合法的写入者是运行时自己）：期望 = 调用前字节 + 运行时本次经发射口写出的行（原顺序）。
 * 实际不等于期望 → 记一条变化（按越界违规处置），并把文件整文件写回期望值——这是运行时自己的记录，写回后会话分段、attempted 与调用
 * 计数都与没被改过一样；不是还原工程文件。
 */
function restoreEventFiles(before: Map<string, Buffer>, written: ReadonlyArray<{ file: string; line: string }>, projectRoot: string): PhaseInvocationChange[] {
  const changes: PhaseInvocationChange[] = [];
  for (const [file, bytes] of before) {
    const expected = Buffer.concat([bytes, ...written.filter(item => path.resolve(item.file) === path.resolve(file)).map(item => Buffer.from(item.line, 'utf8'))]);
    let actual: Buffer | null;
    try { actual = fs.readFileSync(file); } catch { actual = null; }
    if (actual && actual.equals(expected)) continue;
    fs.writeFileSync(file, expected);
    changes.push({ path: path.relative(projectRoot, file).replace(/\\/g, '/'), how: actual ? 'modified' : 'removed', preSha256: sha256Hex(bytes), postSha256: actual ? sha256Hex(actual) : null });
  }
  return changes;
}

/** 草稿外改动的覆盖范围：工程根下全部顶层条目（依赖、缓存、构建目录按快照既有规则排除）。 */
function snapshotRoots(projectRoot: string): string[] {
  return fs.readdirSync(projectRoot).sort();
}

/** 运行时写回准入：只用校验器同源的派生函数；不复用作者对象（YAML 别名可能共享节点），整段换成新对象。 */
export function writeBackAdmission(draft: BlueprintRecord,
  context: import('./component-blueprint-validator').ComponentBlueprintValidationContext & { projectRoot: string; canonicalPath: string },
  result?: BlueprintRecord): ReturnType<typeof deriveBlueprintAdmission> {
  const derived = deriveBlueprintAdmission(draft, validateComponentBlueprintUpstream(draft, { ...context, questioning: { kind: 'draft', result } }));
  const review = reviewOf(draft);
  if (context.requestIntake?.policy.blueprint === 'compact') {
    delete review.admission;
    return derived;
  }
  const sliceId = currentBlueprintSliceId(draft);
  draft.review_summary = {
    ...review,
    admission: {
      status: derived.status,
      root_questions_complete: derived.root_questions_complete,
      ...(sliceId ? { current_slice: { slice_id: sliceId, contracts_ready: derived.contracts_ready, design_refs_ready: derived.design_refs_ready } } : {}),
      blocker_refs: derived.status === 'pass' ? [] : [...new Set(derived.blocker_ids)],
    },
  };
  return derived;
}


export function publishBlueprintQuestioning(blueprint: BlueprintRecord, result: BlueprintRecord, original: QuestioningOriginalRef,
  context: Parameters<typeof writeBackAdmission>[1]): ReturnType<typeof deriveBlueprintAdmission> {
  const review = asRecord(blueprint.review_summary);
  if (review) delete review.questioning;
  const derived = writeBackAdmission(blueprint, context, result);
  if (derived.status === 'pass') {
    const handoff = questioningConstructionHandoff(blueprint, result, context.projectRoot, context.canonicalPath);
    reviewOf(blueprint).questioning = { ...original, ...(handoff.length ? { handoff } : {}) };
  }
  return derived;
}

export function refreshBlueprintFingerprints(draft: BlueprintRecord): void {
  draft.source_fingerprint = fingerprintBlueprintSources(draft);
  draft.decision_fingerprint = `sha256:${sha256Hex(Buffer.from(canon(draft.decisions_and_gaps)))}`;
  if (Array.isArray(draft.derived_results)) draft.derived_results = reconcileP1DerivedResults(asRecords(draft.derived_results), Number(draft.revision), String(draft.source_fingerprint), String(draft.decision_fingerprint));
}

/** The actual repair publication is a stable reason to re-read the design once in the existing comparison.
 * Ordinary author revisions after that comparison do not create a new repair fact. */
export function designRepairPublicationKnowledgeBasis(projectRoot: string, manifest: InitialDesignGoalManifest,
  current: ReturnType<typeof loadCanonicalBlueprint>): { revision: number; artifact_sha256: string } | undefined {
  const events = loadAuthoritativeEvents(path.resolve(projectRoot, manifest.report_dir, 'events.jsonl'));
  for (const event of [...events].reverse()) {
    const row = asRecord(event);
    if (row?.type !== 'design_authority_repair' || row.stage !== 'published' || row.blueprint_id !== manifest.feature
      || typeof row.new_revision !== 'number' || row.new_revision > Number(current.blueprint.revision)
      || typeof row.published_blueprint_sha256 !== 'string' || !/^[a-f0-9]{64}$/.test(row.published_blueprint_sha256)) continue;
    const artifact_sha256 = `sha256:${row.published_blueprint_sha256}`;
    return { revision: row.new_revision, artifact_sha256 };
  }
}

export function renderDesignAuthorityBoundary(purpose: 'author' | 'questioning'): string[] {
  return purpose === 'author' ? [
    '区分用户原文/人工裁决与当前技术施工范围：前者必须遵守，后者可在原需求内经设计修订重签；不把局部要求扩成全局限制。',
    '在原需求和明确限制内修订设计，可补节点、选型、关系和必要架构决定；不降低验收，不伪造人签，不改产品源码。',
  ] : [
    '逐项核对本次修复是否忠于原需求、验收与明确限制；架构配置改动应有对应决定和事实依据，不伪造人类确认。',
    '涉及需求变更、凭据或不可逆外部动作而无授权时给出真实 blocker，不以无人值守放行。',
  ];
}

function authorPrompt(input: UnattendedDesignRepairInput, draftFile: string, canonicalRel: string, draftFiles: readonly string[], transactionTiming: readonly string[], currentCu?: BlueprintRecord, knowledgeAssets: readonly string[] = []): string {
  const unit = currentCu ? asChangeUnitArtifact(currentCu) : undefined;
  const designBlockers = unit?.blockers.filter(blocker => blocker.gate === 'design' && blocker.owner === 'component-design') ?? [];
  const blockerObservations = unit ? deriveChangeUnitBlockers({ ...unit, blockers: designBlockers }, { projectRoot: input.projectRoot }) : [];
  let contract = '';
  try { contract = fs.readFileSync(path.join(input.frameworkRoot, DESIGN_REPAIR_CONTRACT_DOC), 'utf8'); } catch { contract = `（子契约文档 ${DESIGN_REPAIR_CONTRACT_DOC} 读不到：以下规则仍然适用——只做 B1 修复、只依据既有事实、不改决定、不扩范围、不改 revision / provenance、不写 review_summary.admission 与质询结果。）`; }
  return [
    '# 无人值守设计修复 · 编写',
    renderBlueprintFieldResponsibilities(),
    `run ${input.runId} · ${input.feature} · ${input.phase} 的设计权威门报告了${input.requirement ? '原需求内需设计责任方处理的' : 'B1 类'}缺口。按下面的修复简报修订并重签。`,
    '',
    `草稿文件（蓝图候选；完整可写集合如下）：${draftFile}`,
    `本次唯一可写候选集合（列表穷尽；如列有architecture.json，其内容仅为目标architecture对象；内容为 null 表示项目未启用架构约束，只有本设计已裁决采纳架构规则时才换成完整声明，否则保持 null）：\n${draftFiles.map(file => `- ${file}`).join('\n')}`,
    ...(knowledgeAssets.length ? [
      `## 原资产 writer 归位 → P1 owner reconciliation\n当前原请求已批准结论的知识归位差额由原资产 writer 与 P1 owner 按顺序处理；本次额外可写的既有知识资产（列表穷尽）：\n${knowledgeAssets.map(file => `- ${file}`).join('\n')}`,
      '先按各资产原职责和当前内容归位对应已批准稳定结论，再由P1 owner在蓝图候选中补真实、可解析的knowledge_refs。不能新建平行知识文件，不能只插无语义标记、伪造授权或改未涉及的原有结论；架构/职责变化仍须已有语义授权。不能把候选引用写成已完成或自行升CU指针；随后由原design preparation处理。',
    ] : []),
    `canonical 蓝图（只读，禁止写入，发布由框架完成）：${canonicalRel}`,
    ...(input.requestSource ? [`原请求需求原件：${input.requestSource.sourceRefs.join('、')}`,
      `同批辅助材料：${input.requestSource.materialSources?.join('、') || '无'}`] : []),
    ...transactionTiming,
    `只允许修改上述明确列出的候选${knowledgeAssets.length ? '及本次原资产writer明确列出的既有知识资产' : ''}；所有canonical蓝图、canonical Change Unit、需求、契约、产品源码、配置原件和manifest/events/receipt等机器运行记录均只读，不因同名或位于同一工作区取得写权。其它文件改了即判越界写入，本次修复作废。`,
    ...(currentCu ? [
      `当前CU候选身份：${String(currentCu.blueprint_id)}/${String(currentCu.change_unit_id)}。本次明确允许修订该候选的内容，canonical CU仍由原consumer发布。`,
      `当前CU由本设计owner负责的既有设计阻断声明（仅gate=design且owner=component-design）：\n${JSON.stringify(designBlockers, null, 2)}\n现有reader的实际只读观察（不是可回写的状态字段）：\n${JSON.stringify(blockerObservations, null, 2)}`,
      '真实解锁条件在当前候选设计中满足后，可在当前候选中有据修正或移除过时设计阻断，给出来源与依据，经独立质询、原consumer/readiness重新判定。不能伪造探针成功、添加active/resolved字段冒充机器结果，不能关闭尚未满足、其它owner、人工、设备或真实外部条件；不注册新probe，不无依据清空阻断。',
    ] : []),
    '',
    '## 修复简报',
    '在验收原条目保留可单独核对的用户义务、预期结果、生产触发和观察通道；具体测试入口、数据前置、可运行用例和断言由原施工/核验职责落实。设计仍须修正实际的产品交接、证据归属和契约冲突。',
    ...input.brief.items.map(item => `- 检查 ${item.check}［${item.codes.join(', ')}］→ 产物 ${item.artifacts.join('、') || '蓝图'}；${input.requirement ? '定位线索' : '只许改的位置'}：${(item.locations ?? []).map(at => `${at.target.kind}:${at.target.view_id ? `${at.target.view_id}/` : ''}${at.target.id}.${at.field}`).join('、') || (input.requirement ? '按原需求和本条证据定位，不扩大产品目标' : '（未定位：本次不能改蓝图）')}；修法：${item.needs.join('；')}；依据：${item.basis}`),
    ...input.brief.items.flatMap(item => item.refusal ? [`原 ${item.refusal.owner} 提案和独立签发/答复原件（逐项完整读取）：${item.refusal.originals.join('、')}`] : []),
    ...(input.brief.candidateFeedback ? [`同次准入反馈，待接受候选问题交候选写方继续，上述定位定义本次设计任务。\n${input.brief.candidateFeedback}`] : []),
    '提案与目标冲突或事实不成立时可拒修：仅在草稿既有 decisions_and_gaps.decisions 追加 decision_id=依据中的 repair_candidate:<指纹>、rationale="declined: <依据>"。目标冲突用「」引目标原文；事实误判引用当前 `工程相对路径:行号` 与合法做法。独立质询确认后丢弃草稿，将理由交回原阶段；不得伪造发布成功。',
    '',
    '## 子契约',
    contract.trim(),
    ...(input.requirement ? ['', '## 本次有效无人值守授权（优先于旧 B1 限制）', input.requirement,
      renderGoalBrief(assembleGoalBrief(input.projectRoot, input.feature, { runId: input.runId }), { requirementInContext: true }),
      ...renderDesignAuthorityBoundary('author'),
      '设计修改仅落到前述实际准备的候选集合；不修改任何canonical文件。',
      '架构修改须有对应 architecture_impact 决定；项目未启用架构约束时，新增模块、改实际依赖或搬目录都不需要补建分层；保留原需求、显式禁止与数据完整性。需要改变原需求/验收或缺真实授权时保持 blocker，说明具体缺口。',
      '不要手算 revision、指纹或CU引用身份，框架负责重签；检查字段与质询结果不由作者填写。'] : []),
  ].join('\n');
}

function questioningPrompt(input: UnattendedDesignRepairInput, draftFile: string, draft: BlueprintRecord, auxiliaryDrafts: readonly string[], transactionTiming: readonly string[], material: unknown[], knowledgeOriginals: Readonly<Record<string, string>>, runInputs: string[],
  deliveryRuns?: readonly DeliveryRunFacts[], published?: ReturnType<typeof publishedQuestioningBaseline>, decline?: DeclineQuestioning): string {
  const runDir = path.resolve(input.projectRoot, input.reportDir);
  const events = sessionEvents(runDir);
  const knowledgeAttempt = [...events].reverse().find(event => event.type === 'design_authority_repair'
    && 'stage' in event && event.stage === 'attempted' && 'signature' in event && event.signature === input.signature);
  const knowledgeBaseline = asRecord(asRecord(knowledgeAttempt)?.handoff_context);
  const phases = [designRepairInvokeLabel('questioning'), 'initial-design-questioning'];
  const history = openDesignQuestioningHistory(runDir, events, input.projectRoot);
  const inAttempt = knowledgeAttempt && latestQuestioningInHistory(history, phases, input.projectRoot, { from: events.indexOf(knowledgeAttempt) + 1 });
  const usable = inAttempt?.original ? inAttempt : published ?? latestQuestioningInHistory(history, phases, input.projectRoot);
  runInputs.push(...questioningRunInputs(input.projectRoot, draft, usable.result ?? undefined));
  const refusedFindings = input.brief.items.flatMap(item => item.refusal ? [item] : []);
  runInputs.push(...refusedFindings.flatMap(item => item.refusal!.originals.map(file => path.resolve(input.projectRoot, file))));
  const previous = usable.original;
  const declineRetry = decline && previous && signedDesignQuestioningMaterial(readExecutionRequestOriginal(runDir, previous.invokeId, events))
    ?.includes(decline.signedMaterial) && retryableDeclineAnswer(decline, previous.output);
  let validationIssues: ReturnType<typeof questioningValidationIssues> = [];
  if (previous?.beforeDocument && usable.result) {
    if (!decline) validationIssues = questioningValidationIssues(previous.beforeDocument, usable.result, input.projectRoot);
    else if (declineRetry) validationIssues = declineQuestioningIssues(previous.beforeDocument, usable.result, decline, input.projectRoot);
  }
  const validationFeedback = renderQuestioningValidationFeedback(validationIssues);
  const checkerResultPath = path.join(runDir, 'design-repair', 'checker-result.json');
  const currentIssues = validateComponentBlueprintUpstream(draft, { projectRoot: input.projectRoot,
    canonicalPath: componentBlueprintPath(input.projectRoot, String(draft.blueprint_id)), questioning: { kind: 'deferred' } });
  fs.writeFileSync(checkerResultPath, JSON.stringify({ blueprint_sha256: sha256Hex(fs.readFileSync(draftFile)),
    issues: [...currentIssues, ...validationIssues],
    ...(validationFeedback ? { questioning_original: previous!.source } : {}),
  }) + '\n', { encoding: 'utf8' });
  const { selectedScopes, affectedDependencies: changedDependencies } = assessDesignQuestioning({
    projectRoot: input.projectRoot, blueprintPath: draftFile, blueprint: draft, beforeDocument: previous?.beforeDocument,
    beforeSnapshot: previous?.preSnapshot, previous: decline && usable.result ? declineScopeCoverage(usable.result, decline.candidates) : usable.result ?? undefined,
    ...(previous && questioningComparisonBoundary(previous, published ? deliveryRuns : undefined)),
    publishedRepair: usable === published ? published?.publishedRepair : undefined,
  });
  const required = requiredQuestioningScopes(draft);
  const selected = declineRetry ? [...new Set([...selectedScopes, ...validationIssues.flatMap(problem =>
    problem.scope_ref && required.has(problem.scope_ref) ? [problem.scope_ref] : [])])] : selectedScopes;
  let actualDiff: import('./types').ContextFileEntry[] | null = null;
  if (previous?.completed && previous.beforeDocument && usable.result) {
    actualDiff = [{ label: '(actual unpublished design changes)',
      content: describeQuestioningChanges(previous.beforeDocument, draft, previous.beforeSource, draftFile) }];
  }
  const previousOriginal = previous?.completed && previous.output
    ? { label: previous.source, kind: 'path' as const, content: '上轮独立原件；只定向读取本轮范围的结论及来源，未变项由机器保留。' } : undefined;
  const publicContext: import('./types').ContextFileEntry[] = [{
    label: '(independent verification scope)',
    content: actualDiff && previousOriginal
      ? '按上次原件和实际蓝图变化复核受影响的验收、契约与依赖。'
      : '完整核验当前适用材料，注明缺失的原始依据。',
  }, ...(previousOriginal ? [previousOriginal] : []),
  ...(changedDependencies?.length ? [{ label: '(affected contract dependencies)', content: JSON.stringify(changedDependencies, null, 2) }] : []),
  ...(actualDiff ?? []),
  ...auxiliaryDrafts.map(file => ({ label: file, kind: 'path' as const, content: '当前候选；核对受影响的契约与依赖。' }))];
  const constructionEvidence = constructionQuestioningEvidence(input.projectRoot, input.frameworkRoot, String(draft.blueprint_id), deliveryRuns);
  if (constructionEvidence) runInputs.push(...constructionEvidence.files);
  const predecessor = predecessorQuestioningSources(input.projectRoot, String(draft.blueprint_id), draft, input.requirement,
    input.requestSource?.sourceRefs ?? deliveryRuns?.find(run => run.manifest.feature === draft.blueprint_id)?.manifest.requirement_source_files, previous ? 'excerpts' : 'locations');
  if (input.requestSource) runInputs.push(...[...input.requestSource.sourceRefs, ...input.requestSource.materialSources ?? []]
    .map(ref => path.resolve(input.projectRoot, ref.split('#', 1)[0])));
  if (predecessor) runInputs.push(...predecessor.files);
  const parts = [
    '# 蓝图独立质询',
    '你是独立质询方，与蓝图编写方隔离。输入只有：草稿蓝图、下面的结构化证据包，以及蓝图里已登记的外部输入（项目内实际来源、需求与契约引用）。',
    previous ? QUESTIONING_REPAIR_SOURCE_ORDER : '本事务尚无可用的独立质询原件。先核本轮原始需求和相关宿主事实，再对照当前候选及发现。',
    ...(predecessor ? [predecessor.instruction] : []),
    ...(input.requestSource ? [`原请求需求原件：${input.requestSource.sourceRefs.join('、')}`,
      `同批辅助材料：${input.requestSource.materialSources?.join('、') || '无'}`] : []),
    '',
    `草稿文件：${draftFile}。核过来源后读本轮受影响的评审正文、图及直接依赖，核对真实分支终态和恢复责任。`,
    `机器checker由原owner执行；UTF-8结构化结果：${checkerResultPath}。读结果及必要证据，输入过期才重算；不要自行发现命令、重定向、转码或写临时结果。`,
    `当前待发布蓝图草稿revision=${String(draft.revision)}，不是canonical已发布版本。`,
    ...transactionTiming,
    '本事务原消费者的完整发现（按当前候选核实；已实际消除的不继续当缺陷，未核实的不冒充已修）：',
    JSON.stringify(input.brief, null, 2),
    ...(Object.keys(knowledgeOriginals).length ? [
      '## 本事务知识资产的实际改动（原字节来自已归档事务基线）',
      typeof knowledgeBaseline?.path === 'string'
        ? `修改前原字节：${path.resolve(runDir, knowledgeBaseline.path)}#/knowledgeOriginals；原件SHA256=${String(knowledgeBaseline.sha256)}。按下列path键取base64并解码为UTF-8；修改后直接读工程根下同一路径，逐项核对准确前后值，不以hash代替内容。`
        : '当前未定位到本事务归档前值的来源；不得以hash推断修改前内容，按真实来源缺口交回。',
      JSON.stringify(Object.entries(knowledgeOriginals).flatMap(([relative, encoded]) => {
        const before = Buffer.from(encoded, 'base64').toString('utf8');
        const file = path.resolve(input.projectRoot, relative);
        const current = fs.existsSync(file) ? fs.readFileSync(file, 'utf8') : null;
        return current === before ? [] : [{ path: relative, before_sha256: sha256Hex(Buffer.from(before)),
          current_sha256: current === null ? null : sha256Hex(Buffer.from(current)) }];
      }), null, 2),
      '逐条独立核对资产新增/改动仅归位既有 decided_with_authority 结论且含义一致，未涉及条目未被改写；新含义或未有原确认覆盖的决定必须保留真实blocker，回原确认点，不因本次写界而放行。',
    ] : []),
    ...refusedFindings.flatMap(item => [item.basis, `原签发、作者提案和独立答复（逐项完整读取）：${item.refusal!.originals.join('、')}`]),
    '本次实际只读，不写草稿或工程文件。最终只返回既有questioning形状的JSON对象；框架保留本次原件。发布时只在 review_summary.questioning 写入其定位及已采纳的施工提醒。',
    ...(constructionEvidence ? [constructionEvidence.instruction] : []),
    ...renderQuestioningResultInstructions(draft, DESIGN_REPAIR_QUESTIONING_PROVIDER, selected, usable.result ?? undefined),
    ...publicContext.map(entry => `${entry.label}\n${entry.content}`),
    ...(validationFeedback ? [validationFeedback, QUESTIONING_VALIDATION_REPAIR] : []),
    ...(usable.unavailable ? ['上次质询未交回可用对象，请按既有格式返回。'] : []),
    ...(input.requirement ? ['', '## 原始请求与候选一致性', input.requirement,
      renderGoalBrief(assembleGoalBrief(input.projectRoot, input.feature, { runId: input.runId }), { requirementInContext: true }),
      ...(auxiliaryDrafts.length ? [`同时只读本事务实际候选：${auxiliaryDrafts.join('；')}。如列有 architecture.json 且内容为 null，表示项目未启用架构约束。`] : []),
      ...renderDesignAuthorityBoundary('questioning')] : []),
  ];
  const historical = publicContext.map(entry => `${entry.label}\n${entry.content}`);
  material?.push(...parts.filter(part => !historical.includes(part)));
  return parts.join('\n');
}

/**
 * 一次无人值守 B1 修复尝试。调用方负责前提（无人值守、B1、预授权、签名未尝试过）与之后的续跑判断。
 * 取不到锁 → `not_dispatched`，不写 attempted、不调用 adapter。
 */
/** 带授权、改的是架构规则本身的决定。新增或退役模块、改写职责都不需要规则，不能当成启用约束的依据。 */
function decidesArchitectureRules(blueprint: BlueprintRecord | undefined): boolean {
  return asRecords(asRecord(blueprint?.decisions_and_gaps)?.decisions).some(decision => decision.kind === 'architecture_impact'
    && decision.status === 'decided_with_authority' && ['dependency_edge', 'move_module', 'dsl_other'].includes(String(decision.change)));
}

/**
 * 架构候选（design-repair/architecture.json）唯一的存在条件：创建、列出、解析、比较、回放、重试和发布都看它。
 * 事务基线的配置已有约束时从原内容开始；没有时，只有基线蓝图已带授权决定改变架构规则才给出，初值 null 表示仍不启用。
 */
function architectureCandidate(transaction: { baseline: string; config?: string }): { original: unknown } | undefined {
  if (!transaction.config) return undefined;
  const text = (value: string): string => Buffer.from(value, 'base64').toString('utf8');
  const { architecture } = JSON.parse(text(transaction.config)) as { architecture?: unknown };
  if (architecture !== undefined) return { original: architecture };
  return decidesArchitectureRules(asRecord(YAML.parse(text(transaction.baseline)))) ? { original: null } : undefined;
}

/** 候选内容 → 判定用的约束。只有原配置本来没有约束时 null 才成立；其余都须是完整声明。 */
function candidateDsl(candidate: { original: unknown }, value: unknown): ArchitectureDsl | null {
  if (value === null && candidate.original === null) return null;
  try { return readArchitectureDsl(value) ?? null; }
  catch (error) { throw new AttemptFailure('architecture', (error as Error).message); }
}

export async function runUnattendedDesignRepair(input: UnattendedDesignRepairInput): Promise<UnattendedDesignRepairResult> {
  const { projectRoot, frameworkRoot } = input;
  const target = input.designTarget ?? designRepairTarget(projectRoot, input.feature);
  const blueprintId = target.blueprint_id;
  const changeUnitId = target.artifact === 'change-unit@1' ? target.change_unit_id : undefined;
  const canonicalPath = componentBlueprintPath(projectRoot, blueprintId);
  const canonicalRel = path.relative(projectRoot, canonicalPath).replace(/\\/g, '/');
  const compact = !changeUnitId && input.requestSource?.intake?.policy.blueprint === 'compact';
  const context: Parameters<typeof writeBackAdmission>[1] = { projectRoot, canonicalPath,
    ...(compact ? { requestIntake: input.requestSource?.intake, requestSourceItems: input.requestSource?.currentScopeItems,
      requestExternalSource: !!input.requestSource?.externalSource } : {}) };
  const base = {
    type: 'design_authority_repair', phase: input.phase, blueprint_id: blueprintId, action: 'content_repair', signature: input.signature,
    checks: input.brief.items.map(item => ({ check: item.check, codes: item.codes })),
  };
  const allChangeUnits = enumerateCanonicalChangeUnits(projectRoot, blueprintId).map(loaded => String(loaded.changeUnit.change_unit_id));
  const locks = acquireBlueprintWriteLocks(projectRoot, blueprintId, allChangeUnits, input.heldFeatureLock ? [input.heldFeatureLock] : []);
  if ('busy' in locks) return { outcome: 'not_dispatched', reason: `取不到两层锁，未派发（不消耗本签名的修复机会）：${locks.busy}` };
  input.registerLockRelease(locks.release);
  const release = (): void => { locks.release(); input.registerLockRelease(null); };
  let published: { revision: number } | undefined;
  let restoreUnpublishedArchitecture: (() => void) | undefined;
  let reviewDocument: BlueprintReviewResult | undefined;
  const evidence: Record<string, unknown> = {};
  try {
    const runDir = path.join(projectRoot, input.reportDir);
    const manifest = loadGoalRunManifestFromRun(projectRoot, input.runId, { feature: input.feature });
    const family = readOriginalDeliveryActivity(projectRoot, manifest);
    const currentEvents = sessionEvents(runDir);
    const latestRole = [...currentEvents].reverse().find(event => event.type === 'agent_invoke_start'
      && (event.phase === designRepairInvokeLabel('author') || event.phase === designRepairInvokeLabel('questioning')) && event.invoke_id);
    const issuedRole = latestRole?.invoke_id ? sessionExecutionForInvoke(runDir, latestRole.invoke_id) : null;
    const acceptedRole = issuedRole && acceptedSessionReport(runDir, issuedRole);
    const roleEnded = latestRole?.invoke_id && currentEvents.some(event => event.invoke_id === latestRole.invoke_id
      && ['agent_invoke_end', 'agent_process_settled', 'orphan_reclaimed', 'agent_invoke_recovered'].includes(event.type ?? ''));
    const roleRepairEnded = latestRole?.phase === designRepairInvokeLabel('questioning')
      && currentEvents.slice(currentEvents.indexOf(latestRole) + 1).some(event => event.type === 'design_authority_repair'
      && (event as Record<string, unknown>).blueprint_id === blueprintId && (event as Record<string, unknown>).stage === 'failed'
      && (event as Record<string, unknown>).failed_step === 'questioning');
    const recheckQuestioning = latestRole?.invoke_id && latestRole.phase === designRepairInvokeLabel('questioning')
      && !hasConfirmedPhaseWriteViolation(currentEvents, latestRole.invoke_id) && hasSignedPhaseInputDrift(currentEvents, latestRole.invoke_id);
    const roleWriteRejected = latestRole?.invoke_id && (recheckQuestioning || hasConfirmedPhaseWriteViolation(currentEvents, latestRole.invoke_id)
      || !!(acceptedRole?.event as Record<string, unknown> | undefined)?.write_evidence_rejected);
    const restoredAuthor = latestRole?.invoke_id && latestRole.phase === designRepairInvokeLabel('author')
      && hasRestoredPhaseWriteViolation(currentEvents, latestRole.invoke_id) ? latestRole.invoke_id : undefined;
    const draftDir = path.join(runDir, 'design-repair');
    const draftFile = path.join(draftDir, 'component-blueprint.yaml');
    const cuDraftFile = path.join(draftDir, 'change-unit.yaml');
    const batchDraftFile = (isInitialDesignManifest(manifest) && input.requirement) || changeUnitId ? path.join(draftDir, 'change-unit-candidates.json') : undefined;
    const architectureDraftFile = path.join(draftDir, 'architecture.json');
    const lastDesignRound = currentEvents.map(event => event.type === 'agent_invoke_start' && event.phase === designRepairInvokeLabel('author')
      || event.type === 'design_authority_repair' && 'stage' in event && event.stage === 'attempted').lastIndexOf(true);
    let returningToQuestioning = !roleRepairEnded && latestRole?.phase === designRepairInvokeLabel('questioning')
      && currentEvents.indexOf(latestRole) > lastDesignRound
      && (recheckQuestioning || currentEvents.some(event => isDesignQuestioningWriteRecovery(event, designRepairInvokeLabel('questioning'), latestRole.invoke_id)));
    const recordedWrites = sessionEvents(runDir);
    const authority = { feature: input.feature, frameworkRoot, runId: input.runId };
    const writeConflicts = isInitialDesignManifest(manifest)
      ? (() => {
        const { readInitialDesignWriteEvents, resolveInitialDesignWriteRecovery } = require('./initial-design-delivery') as typeof import('./initial-design-delivery');
        return resolveInitialDesignWriteRecovery(projectRoot, manifest, readInitialDesignWriteEvents(projectRoot, manifest, recordedWrites), { authority }).conflicts;
      })()
      : unresolvedPhaseWrites(projectRoot, recordedWrites, authority);
    if (writeConflicts.size) {
      release();
      return { outcome: 'waiting', step: 'author',
        reason: `原设计写入冲突仍待核对：${[...writeConflicts.keys()].join('、')}。保全原件，沿原责任恢复后重验。` };
    }
    const roleRecovered = latestRole?.invoke_id && latestRole.phase === designRepairInvokeLabel('questioning')
      && sessionEvents(runDir).some(event => isDesignQuestioningWriteRecovery(event, designRepairInvokeLabel('questioning'), latestRole.invoke_id));
    const roleIncomplete = !roleRecovered && !roleWriteRejected && acceptedRole && !invocationCompleted({ ...acceptedRole.event,
      status: acceptedRole.event.status ?? acceptedRole.report.status, exitCode: acceptedRole.event.exit_code });
    const roleEndAt = currentEvents.findIndex(event => event.type === 'agent_invoke_end' && event.invoke_id === latestRole?.invoke_id);
    const continuedRole = roleIncomplete && input.forceResume && roleEndAt >= 0
      && roleEndAt < currentEvents.map(event => event.type === 'run_start').lastIndexOf(true);
    if (roleIncomplete && !continuedRole) {
      const purpose = latestRole!.phase === designRepairInvokeLabel('questioning') ? 'questioning' : 'author';
      if (acceptedRole.report.status === 'waiting') throw new AttemptWaiting(purpose, acceptedRole.report.details ?? '原设计调用尚在等待。');
      throw new AttemptFailure(purpose, acceptedRole.report.details ?? acceptedRole.report.status);
    }
    if (issuedRole && (!roleEnded || continuedRole)) {
      const purpose = latestRole!.phase === designRepairInvokeLabel('questioning') ? 'questioning' : 'author';
      const request = issuedRole.request;
      const result = await input.invoke(purpose, request.context.instruction ?? '', request.pre_snapshot && request.write_boundary
        ? { pre: request.pre_snapshot, resolution: request.write_boundary, options: request.snapshot_options ?? {} } : undefined);
      if (result.status === 'waiting') throw new AttemptWaiting(purpose, result.detail);
      if (result.handoff) { release(); return { outcome: 'handoff', reason: '原设计请求仍待实际结果；候选与原快照未改写。' }; }
      if (!result.ok) throw new AttemptFailure(purpose, result.detail);
    }
    const ancestors = family ? [] : readSupersededAncestorRuns({ projectRoot, featuresDir: relFeaturesDir(projectRoot), feature: input.feature, currentEvents });
    const historyRuns = family?.runs ?? [{ manifest, events: currentEvents }, ...ancestors.map(run => ({
      manifest: loadGoalRunManifestFromRun(projectRoot, run.run_id, { feature: input.feature }), events: run.events,
    }))];
    let authorFeedback = priorRepairFeedback(projectRoot, historyRuns, blueprintId);
    let feedbackDelivered = authorFeedback.length > 0;
    const transactionEvents = sessionEvents(runDir);
    let priorAttempt = [...transactionEvents].reverse().find(event => event.type === 'design_authority_repair'
      && (event as Record<string, unknown>).blueprint_id === blueprintId && (event as Record<string, unknown>).stage === 'attempted'
      && !transactionEvents.slice(transactionEvents.indexOf(event) + 1).some(later => later.type === 'design_authority_repair'
        && 'signature' in later && 'signature' in event && later.signature === event.signature && 'stage' in later
        && (later.stage === 'failed' && (later as Record<string, unknown>).failed_step !== 'no_progress_guard'
          || later.stage === 'published' && !((later as Record<string, unknown>).outcome === 'unrecovered'
            && (later as Record<string, unknown>).failed_step === 'reconcile')))) as Record<string, unknown> | undefined;
    const configFile = path.join(projectRoot, 'framework.config.json');
    const pendingCandidatesFile = input.phase === 'initial-design' && !changeUnitId
      ? path.join(path.dirname(canonicalPath), 'change-unit-candidates.json') : undefined;
    let keepRejectedWork = false;
    const latestRepair = [...transactionEvents].reverse().find(event => event.type === 'design_authority_repair'
      && (event as Record<string, unknown>).blueprint_id === blueprintId) as Record<string, unknown> | undefined;
    if (latestRepair?.stage === 'published' && latestRepair.outcome === 'unrecovered'
      && ['reconcile', 'probe'].includes(String(latestRepair.failed_step)) && fs.existsSync(draftFile)
      && fs.readFileSync(draftFile).equals(fs.readFileSync(canonicalPath))) {
      // The published generation stays intact; its rejected CU drafts continue against that real baseline.
      priorAttempt = undefined;
      keepRejectedWork = true;
    }
    if (!priorAttempt && latestRepair?.stage === 'failed'
      && latestRepair.failed_step === 'questioning' && fs.existsSync(draftFile)) try {
      const attempted = [...transactionEvents.slice(0, transactionEvents.indexOf(latestRepair as GoalRunEvent))].reverse().find(event => event.type === 'design_authority_repair'
        && (event as Record<string, unknown>).blueprint_id === blueprintId && (event as Record<string, unknown>).stage === 'attempted') as Record<string, unknown> | undefined;
      const priorTransaction = attempted?.handoff_context
        ? readHandoffMaterial<{ baseline: string; config?: string }>(runDir, attempted.handoff_context as HandoffReference) : undefined;
      const priorBaseline = priorTransaction?.baseline;
      const question = repairRoleStart(transactionEvents, 'questioning');
      const saved = question && questioningOriginal(runDir, question, transactionEvents);
      const current = asRecord(YAML.parse(fs.readFileSync(draftFile, 'utf8')));
      const result = saved && current && reusableDesignQuestioning({ ...saved, projectRoot, blueprintPath: draftFile, blueprint: current });
      const files = [draftFile, ...(priorTransaction && architectureCandidate(priorTransaction) ? [architectureDraftFile] : []), ...(input.requirement ? [...(changeUnitId ? [cuDraftFile] : []), ...(batchDraftFile ? [batchDraftFile] : [])] : [])];
      const reviewed = saved && files.slice(1).every(file => {
        const pre = saved.preSnapshot?.entries.find(entry => entry.kind === 'file' && entry.path === path.relative(projectRoot, file).replace(/\\/g, '/'));
        return !!pre && fs.existsSync(file) && pre.sha256 === sha256Hex(fs.readFileSync(file));
      }) && compareRelatedInputSnapshots(designWorkSnapshot(files,
        { ...saved.additionalInputs, [draftFile]: saved.beforeBlueprint }), designWorkSnapshot(files)) === 'unchanged';
      keepRejectedWork = priorBaseline === fs.readFileSync(canonicalPath).toString('base64') && !!result && !!reviewed
        && (!!input.requirement || outOfScopePaths(YAML.parse(Buffer.from(priorBaseline, 'base64').toString('utf8')), current!, blueprintId, input.brief.items).length === 0);
    } catch { /* Unavailable or unreviewed prior work is rebuilt from the new canonical baseline. */ }
    type OriginalContext = { baseline: string; cu?: string; config?: string; pendingCandidates?: string; knowledgeOriginals?: Record<string, string>; startedAt: string; brief: DesignRepairBriefLike; eventOriginals?: Record<string, string> };
    let original: OriginalContext;
    if (priorAttempt?.handoff_context) original = readHandoffMaterial<OriginalContext>(runDir, priorAttempt.handoff_context as HandoffReference);
    else {
      if (target.artifact === 'change-unit@1') resolveChangeUnitRefFromLoaded(loadCanonicalChangeUnit(projectRoot, blueprintId, target.change_unit_id), target);
      else resolveComponentBlueprintRefFromLoaded(loadCanonicalBlueprint(projectRoot, blueprintId), target);
      original = { baseline: fs.readFileSync(canonicalPath).toString('base64'), brief: input.brief,
        ...(pendingCandidatesFile && fs.existsSync(pendingCandidatesFile) && !allChangeUnits.length
          ? { pendingCandidates: fs.readFileSync(pendingCandidatesFile).toString('base64') } : {}),
        knowledgeOriginals: Object.fromEntries(knowledgeWriterAssets(input, loadCanonicalBlueprint(projectRoot, blueprintId).blueprint)
          .map(file => [path.relative(projectRoot, file).replace(/\\/g, '/'), fs.readFileSync(file).toString('base64')])),
        eventOriginals: Object.fromEntries(workspaceEventFiles(changeUnitDirectory(projectRoot, blueprintId))
          .map(file => [path.relative(projectRoot, file).replace(/\\/g, '/'), fs.readFileSync(file).toString('base64')])),
        ...(input.requirement ? {
          ...(changeUnitId ? { cu: loadCanonicalChangeUnit(projectRoot, blueprintId, changeUnitId).bytes.toString('base64') } : {}),
          ...(!compact ? { config: fs.readFileSync(configFile).toString('base64') } : {}),
        } : {}),
        startedAt: new Date().toISOString() };
      fs.mkdirSync(draftDir, { recursive: true });
      const bytes = JSON.stringify(original, null, 2) + '\n';
      const firstContext = path.join(draftDir, 'original-context.json');
      const file = fs.existsSync(firstContext) ? path.join(draftDir, `original-context.${sha256Hex(Buffer.from(bytes))}.json`) : firstContext;
      fs.writeFileSync(file, bytes, { flag: 'wx' });
      input.emit({ ...base, stage: 'attempted', preauthorization: input.requirement ? `${input.reportDir}/manifest.json#requirement` : DESIGN_REPAIR_PREAUTH_KEY,
        handoff_context: { path: path.relative(runDir, file).replace(/\\/g, '/'), sha256: sha256Hex(Buffer.from(bytes)) } });
    }
    const baseline = Buffer.from(original.baseline, 'base64');
    const architecture = architectureCandidate(original);
    const retryRestoredAuthor = restoredAuthor && priorAttempt && transactionEvents.slice(transactionEvents.indexOf(priorAttempt as GoalRunEvent) + 1)
      .some(event => event.type === 'agent_invoke_start' && event.invoke_id === restoredAuthor);
    if (!priorAttempt || retryRestoredAuthor) {
      // Preserve reviewed work awaiting denial feedback, but rebuild drafts from the transaction baseline after rejecting an author.
      const resetDrafts = retryRestoredAuthor || !keepRejectedWork;
      if (resetDrafts) fs.writeFileSync(draftFile, baseline);
      if (original.cu && (resetDrafts || !fs.existsSync(cuDraftFile))) fs.writeFileSync(cuDraftFile, Buffer.from(original.cu, 'base64'));
      if (batchDraftFile && (resetDrafts || !fs.existsSync(batchDraftFile))) fs.writeFileSync(batchDraftFile, original.pendingCandidates ? Buffer.from(original.pendingCandidates, 'base64') : '[]\n');
      if (!architecture) fs.rmSync(architectureDraftFile, { force: true });
      else if (resetDrafts || !fs.existsSync(architectureDraftFile)) fs.writeFileSync(architectureDraftFile, JSON.stringify(architecture.original, null, 2) + '\n');
    }
    const baseDoc = YAML.parse(baseline.toString('utf8')) as BlueprintRecord;
    const publishedQuestion = publishedQuestioningBaseline(projectRoot, canonicalPath, baseDoc, family?.runs);
    const knowledgeRepair = Boolean(input.requirement) && input.brief.items.some(item => item.codes.some(code => code.startsWith('component_closure_knowledge_')));
    const knowledgeAssets = knowledgeWriterAssets(input, baseDoc);
    if (knowledgeAssets.some(file => !Object.prototype.hasOwnProperty.call(original.knowledgeOriginals ?? {}, path.relative(projectRoot, file).replace(/\\/g, '/')))) {
      throw new AttemptFailure('author', '原知识资产的事务基线原件缺失，不能把当前作者写后的内容当作原确认依据。');
    }
    if (fs.existsSync(draftFile) && fs.readFileSync(canonicalPath).equals(fs.readFileSync(draftFile))
      && Number((YAML.parse(fs.readFileSync(canonicalPath, 'utf8')) as BlueprintRecord).revision) === Number(baseDoc.revision) + 1) {
      published = { revision: Number(baseDoc.revision) + 1 };
    }
    const originalCu = original.cu && changeUnitId ? { canonicalPath: path.join(changeUnitDirectory(projectRoot, blueprintId), changeUnitId, 'change-unit.yaml'),
      bytes: Buffer.from(original.cu, 'base64'), artifactSha256: `sha256:${sha256Hex(Buffer.from(original.cu, 'base64'))}`,
      changeUnit: YAML.parse(Buffer.from(original.cu, 'base64').toString('utf8')) as ReturnType<typeof loadCanonicalChangeUnit>['changeUnit'] } : undefined;
    const configBaseline = original.config ? Buffer.from(original.config, 'base64') : undefined;
    if (batchDraftFile && !fs.existsSync(batchDraftFile)) fs.writeFileSync(batchDraftFile, original.pendingCandidates ? Buffer.from(original.pendingCandidates, 'base64') : '[]\n');
    const pendingInputs: ChangeUnitCandidateInput[] = original.pendingCandidates ? JSON.parse(Buffer.from(original.pendingCandidates, 'base64').toString('utf8')) : [];
    const pendingCandidates = pendingInputs.map(expandChangeUnitCandidate);
    const pendingById = new Map(pendingCandidates.map(candidate => [candidate.artifact.change_unit_id, candidate]));
    const pendingInputById = new Map(pendingInputs.map(candidate => [candidate.artifact.change_unit_id, candidate]));
    const pendingIds = new Set(pendingById.keys());
    const mayEditPending = (id: string) => input.brief.items.some(finding => finding.artifacts.includes(
      path.relative(projectRoot, changeUnitPath(projectRoot, blueprintId, id)).replace(/\\/g, '/')));
    const pendingDecomposition = pendingIds.size > 0 && !allChangeUnits.length && [...pendingIds].every(id => !mayEditPending(id));
    const auxiliaryDrafts = [...(originalCu ? [cuDraftFile] : []), ...(batchDraftFile ? [batchDraftFile] : []), ...(architecture ? [architectureDraftFile] : [])];
    const authorDrafts = [draftFile, ...auxiliaryDrafts];
    const repairWorkFiles = [...authorDrafts, ...knowledgeAssets, ...(original.pendingCandidates && pendingCandidatesFile ? [pendingCandidatesFile] : [])];
    // 没有架构候选就是这份设计明确没有约束，不回头读别处的规则。
    if (configBaseline) context.architecture = architecture ? candidateDsl(architecture, JSON.parse(fs.readFileSync(architectureDraftFile, 'utf8'))) : null;
    let candidateEditsOutsideBrief = false;
    const readBatchCandidates = (): ChangeUnitCandidate[] => {
      if (!batchDraftFile) return [];
      const value: unknown = fs.existsSync(batchDraftFile) ? JSON.parse(fs.readFileSync(batchDraftFile, 'utf8')) : [];
      if (!Array.isArray(value)) throw new AttemptFailure('author', 'change-unit-candidates.json 必须是既有 ChangeUnitCandidate[]');
      if (pendingDecomposition) {
        candidateEditsOutsideBrief ||= !samePendingCandidateBatch(value, pendingInputs);
        return structuredClone(pendingCandidates);
      }
      const seen = new Set<string>();
      const submitted = value.map(item => {
        const row = asRecord(item), artifact = asRecord(row?.artifact);
        if (!row || typeof row.providerId !== 'string' || !row.providerId.trim() || !artifact
          || artifact.blueprint_id !== blueprintId || typeof artifact.change_unit_id !== 'string'
          || !allChangeUnits.includes(artifact.change_unit_id) && !pendingIds.has(artifact.change_unit_id) || seen.has(artifact.change_unit_id)) {
          throw new AttemptFailure('author_scope', '同批候选必须是本设计单元已存在且已锁定的CU，或本事务接回的待接受候选，且不得重复；主CU仍使用change-unit.yaml');
        }
        const id = artifact.change_unit_id;
        seen.add(id);
        const originalPending = pendingById.get(id);
        const loaded = pendingIds.has(id) ? undefined : loadCanonicalChangeUnit(projectRoot, blueprintId, id);
        const normalized = expandChangeUnitCandidate(row as unknown as ChangeUnitCandidateInput);
        const candidate = normalized.artifact;
        if (originalPending && canon(row) !== canon(pendingInputById.get(id)) && canon(normalized) !== canon(originalPending) && !mayEditPending(id)) {
          candidateEditsOutsideBrief = true;
          return structuredClone(originalPending);
        }
        if (artifact.change_unit_id === changeUnitId && (!normalized.construction_mapping
          || changeUnitPublicationContent(candidate) !== changeUnitPublicationContent(asChangeUnitArtifact(YAML.parse(fs.readFileSync(cuDraftFile, 'utf8')))))) {
          throw new AttemptFailure('author_scope', '主CU在批次中只可携带同一cuDraft的construction_mapping，不得重复给出另一套CU内容');
        }
        if (loaded && changeUnitPublicationContent(asChangeUnitArtifact(loaded.changeUnit)) !== changeUnitPublicationContent(candidate)) {
          resolveChangeUnitRefFromLoaded(loaded, { ...createChangeUnitRef(loaded), revision: candidate.revision });
        }
        return normalized;
      });
      return [...submitted, ...pendingCandidates.filter(candidate => !seen.has(candidate.artifact.change_unit_id)).map(candidate => structuredClone(candidate))];
    };
    const prepareCu = (value: ChangeUnitArtifact): ChangeUnitArtifact => {
      const candidate = structuredClone(value);
      const pointers = blueprintIdentityPointers(candidate as unknown as BlueprintRecord);
      const identity = currentBlueprintIdentity(loadCanonicalBlueprint(projectRoot, blueprintId));
      const key = (ref: BlueprintRecord | undefined): string => stableStringify(Object.keys(identity).map(field => ref?.[field]));
      if (pointers.every(ref => ref && key(ref) === key(pointers[0])) && Number(pointers[0]?.revision) <= identity.revision
        && evaluateChangeUnitCarryForward(projectRoot, candidate).allowed) for (const ref of pointers) Object.assign(ref!, identity);
      return candidate;
    };
    const batchWasReviewed = (saved: ReturnType<typeof questioningOriginal>, start?: GoalRunEvent): boolean => {
      if (!batchDraftFile || !readBatchCandidates().length) return true;
      const original = start?.invoke_id ? readExecutionRequestOriginal(runDir, start.invoke_id) : null;
      return typeof saved?.additionalInputs[batchDraftFile] === 'string' && !!original?.request.context.instruction?.replace(/\\/g, '/')
        .includes(path.relative(runDir, batchDraftFile).replace(/\\/g, '/'));
    };
    const sourceRefs = input.requirement ? manifest.requirement_source_files?.length
      ? manifest.requirement_source_files : [`${input.reportDir}/manifest.json#requirement`] : [];
    const prepareDraft = (doc: BlueprintRecord): BlueprintRecord => {
      const declared = currentScopeItems(doc).map(item => item.source_ref);
      const prepared = compact ? structuredClone(doc) : prepareBlueprintDesignDraft(doc, { blueprintId, observedAt: original.startedAt,
        currentScopeItems: input.requestSource?.currentScopeItems ?? prepareBlueprintSourceItems(projectRoot, declared.length ? declared : sourceRefs, original.startedAt),
        preserveScopeItems: !!input.requestSource, replacedScopeItems: input.requestSource?.replacedSourceItems });
      delete asRecord(prepared.review_summary)?.questioning;
      refreshBlueprintFingerprints(prepared);
      writeBackAdmission(prepared, context);
      return prepared;
    };
    const managedExecutionOnly = workUnitExecutionInputs(manifest, 'author', projectRoot).authority?.managed_execution_only === true;
    const transactionTiming = [
      `本事务真实基线：blueprint_id=${String(baseDoc.blueprint_id)}；revision=${String(baseDoc.revision)}；source_fingerprint=${String(baseDoc.source_fingerprint)}；artifact_sha256=sha256:${sha256Hex(baseline)}。`,
      `本次可写的是本事务当前未发布候选，首轮从基线准备，后续承接已生成候选；相对基线只预留同一个revision=${Number(baseDoc.revision) + 1}，身份由框架维护，作者不自行升版。`,
      ...(originalCu ? ['CU候选的component_blueprint_ref、design_refs和touches.design_ref中的revision/source_fingerprint/artifact_sha256在发布前可仍绑定已核基线；作者须显式选择本单元要交付的目标及其选型决定，依赖闭包只作机器校验、不回写design_refs。同版蓝图发布后，才用最终身份统一重绑，再经原CU consumer、调和与readiness严格复验。不得要求作者在发布前伪填未来hash或把候选冒充已可施工。'] : []),
      ...(batchDraftFile ? [`原设计单元如需同步修订当前已报缺口或provide确受影响的消费者，使用 ${batchDraftFile} 的既有 ChangeUnitCandidate[]（每项 {providerId, artifact, construction_mapping?}）。主CU内容仍在change-unit.yaml；若本次缺实际施工/测试映射，可在同数组交回主CU同内容及同形construction_mapping（不含change_unit_ref）。consumer填真实身份后交原writer，不另叫plan转录，不把映射写进蓝图或canonical CU。只提交同蓝图已锁定的CU或已冻结的待接受候选，不造新ID、不删除消费者、不虚构依赖或审批；保原承诺与requires，正式接收方核对整批真实变化并原子接受。${pendingIds.size ? `当前草稿预装待接受候选（${[...pendingIds].join('、')}）。按本次简报所列对象修改；若简报仅授蓝图，直接在蓝图增加真实验收，候选引用由原分解方在发布后补齐，预装候选留原样。` : '初始批次为空，没有获准新增项时保持空数组。'}`] : []),
      ...(pendingDecomposition ? [`本轮待接受候选由原 decompose 持有。${managedExecutionOnly ? '预装候选保持原样。'
        : `作者提交前在 ${frameworkRoot}/harness 运行 npm run check:change-unit -- --project-root ${JSON.stringify(projectRoot)} --blueprint ${JSON.stringify(blueprintId)} --precheck --draft ${JSON.stringify(draftFile)} --candidates ${JSON.stringify(batchDraftFile)} --pending-decomposition --json。预检使用原候选。`
      }decomposition_followup 中的目标由原 decompose 在发布后认领。`] : []),
      '正式接收核对正确blueprint_id、稳定target的存在与语义、契约、原需求和真实内容；上述事务时点不豁免错蓝图、错目标、无依据身份或实际内容缺陷，仍可依据具体证据否定。',
    ];
    // 核对范围：本任务的工作区（蓝图工作区：canonical 蓝图、全部 CU、各 run 的 manifest / run-control）不套用通用的运行时目录排除；
    // 本任务实际引用的输入（蓝图 source_ref 指向的项目内文件）即使在通常排除的目录里也逐个核；只排除调用期间运行时自己会写的路径。
    // 工作区里的事件文件按整文件期望值单独核（restoreEventFiles）。
    const runRel = input.reportDir.replace(/\\/g, '/').replace(/\/+$/, '');
    const immutableInputPaths = [`${runRel}/manifest.json`,
      path.relative(projectRoot, canonicalPath), ...allChangeUnits.map(id => path.relative(projectRoot, changeUnitPath(projectRoot, blueprintId, id)))];
    const workspace = changeUnitDirectory(projectRoot, blueprintId);
    const workspaceOwned = [path.relative(projectRoot, workspace)];
    const owned = [...workspaceOwned, ...knowledgeAssets.map(file => path.relative(projectRoot, file))];
    const eventFiles = workspaceEventFiles(workspace);
    const excluded = [
      `${runRel}/design-repair`, `${runRel}/phases/${designRepairInvokeLabel('author')}`, `${runRel}/phases/${designRepairInvokeLabel('questioning')}`,
      `${runRel}/run-control.json`, `${runRel}/.runner.lock`,
      path.relative(projectRoot, path.join(workspace, BLUEPRINT_RECONCILE_LOCK_NAME)),
      ...allChangeUnits.map(id => path.relative(projectRoot, featureFilePath(projectRoot, deriveChangeUnitFeatureId(blueprintId, id), path.join('goal-runs', FEATURE_LOCK_NAME)))), `${runRel}/session-control.log`, `${runRel}/progress.json`, `${runRel}/progress.md`, `${runRel}/${LIVENESS_BEACON_FILENAME}`, ...input.runtimeWrites,
      ...eventFiles.map(file => path.relative(projectRoot, file)),
    ];
    const relOf = (file: string): string => path.relative(projectRoot, file).replace(/\\/g, '/');
    const baselineRefs = blueprintSourceRefFiles(projectRoot, baseDoc).map(relOf);
    let usedQuestioningInvokeId: string | undefined;
    let usedQuestioningOutput: string | undefined;
    let usedQuestioningResult: BlueprintRecord | undefined;
    let usedQuestioningReference: QuestioningOriginalRef | undefined;
    let usedInvocation: GoalRunEvent | undefined;
    const guarded = async (purpose: DesignRepairPurpose, prompt: string, referenced: readonly string[], afterInvokeId: string | null,
      material: readonly unknown[] = [prompt], decline?: DeclineQuestioning): Promise<ReturnType<typeof capturePhaseInvocationSnapshot> | { handoff: true }> => {
      let validationRetry: Pick<Parameters<typeof designQuestioningValidationStall>[0], 'original' | 'issued' | 'blueprint' | 'issues' | 'affectedDependencies'> | undefined;
      const signedForDecline = (start: GoalRunEvent | undefined, events: GoalRunEvent[]): boolean => {
        if (!decline) return true;
        if (!start?.invoke_id || repairRoleStart(events, 'questioning')?.invoke_id !== start.invoke_id) return false;
        try {
          return signedDesignQuestioningMaterial(readExecutionRequestOriginal(runDir, start.invoke_id, events))?.includes(decline.signedMaterial) === true;
        } catch { return false; }
      };
      if (purpose === 'questioning') {
        const events = sessionEvents(runDir);
        const attempted = events.map(event => event.type === 'design_authority_repair' && 'stage' in event && event.stage === 'attempted').lastIndexOf(true);
        const prior = [...events.slice(attempted + 1)].reverse().find(event => event.type === 'agent_invoke_start' && event.phase === designRepairInvokeLabel('questioning'))
          ?? (!events.slice(attempted + 1).some(event => event.type === 'agent_invoke_start' && event.phase === designRepairInvokeLabel('author'))
            ? [...events.slice(0, attempted)].reverse().find(event => event.type === 'agent_invoke_start' && event.phase === 'initial-design-questioning') : undefined);
        const saved = prior && signedForDecline(prior, events) ? questioningOriginal(runDir, prior) : null;
        const blueprint = asRecord(YAML.parse(fs.readFileSync(draftFile, 'utf8')));
        const reused = saved && blueprint && batchWasReviewed(saved, prior) ? reusableDesignQuestioning({ ...saved, projectRoot, blueprintPath: draftFile, blueprint }) : null;
        const denialHandedBack = reused && independentQuestioningBlockers(reused).length
          && events.slice(events.indexOf(prior!) + 1).some(event => event.type === 'agent_invoke_end' && event.phase === designRepairInvokeLabel('author')
            && invocationCompleted({ ...event, exitCode: event.exit_code }));
        const localIssues = blueprint && reused ? decline ? declineQuestioningIssues(blueprint, reused, decline, projectRoot)
          : questioningValidationIssues(blueprint, reused, projectRoot) : undefined;
        const locallyComplete = localIssues && !localIssues.some(issue => issue.id !== 'blueprint_admission_false_pass');
        const assessment = saved && blueprint && reused && assessDesignQuestioning({ projectRoot, blueprintPath: draftFile,
          blueprint, beforeDocument: saved.beforeDocument, beforeSnapshot: saved.preSnapshot, previous: reused,
          ...questioningComparisonBoundary(saved, publishedQuestion ? family?.runs : undefined), revisitFindings: false });
        const inputsCurrent = assessment && !assessment.selectedScopes.length;
        if (saved && reused && locallyComplete && inputsCurrent && !denialHandedBack) {
          usedQuestioningReference = questioningOriginalRef(projectRoot, saved.source);
          usedQuestioningResult = reused;
          usedQuestioningInvokeId = prior!.invoke_id;
          usedQuestioningOutput = saved.output;
          usedInvocation = prior;
          return saved.preSnapshot!;
        }
        const latestRole = [...events.slice(attempted + 1)].reverse().find(event => event.type === 'agent_invoke_start'
          && (event.phase === designRepairInvokeLabel('author') || event.phase === designRepairInvokeLabel('questioning')));
        const runStartAt = events.map(event => event.type).lastIndexOf('run_start');
        const continued = input.forceResume && runStartAt >= 0 && !events.slice(runStartAt + 1).some(event => event.type === 'agent_invoke_start');
        if (!continued && prior && latestRole === prior && saved?.beforeDocument && blueprint && reused && assessment
          && !locallyComplete && !attachedQuestioningBlockers(saved.beforeDocument, reused).length
          && (!decline || retryableDeclineAnswer(decline, saved.output))) {
          const issued = readExecutionRequestOriginal(runDir, saved.invokeId, events);
          if (issued?.request.context.adapter === (manifest.adapter ?? 'generic')
            && issued.request.context.adapterModel === adapterModelBinding(manifest.adapter_model_pin)) {
            validationRetry = { original: saved, issued, blueprint,
              issues: decline ? declineQuestioningIssues(saved.beforeDocument, reused, decline, projectRoot)
                : questioningValidationIssues(saved.beforeDocument, reused, projectRoot), affectedDependencies: assessment.affectedDependencies };
          }
        }
      }
      const readonlyInputs = purpose === 'questioning' ? new Map(repairWorkFiles.map(file => [file, fs.readFileSync(file)] as const)) : null;
      const originalBlueprintBytes = fs.readFileSync(draftFile);
      const startsBefore = new Set(sessionEvents(runDir).filter(event => event.type === 'agent_invoke_start').map(event => event.invoke_id));
      // 根在调用前后各列一次：调用里新建的顶层条目也要进差集。
      const resolution = { projectRoot, protectedRoots: snapshotRoots(projectRoot),
        executionRole: purpose === 'questioning' ? 'verifier' as const : 'author' as const,
        immutableInputPaths: purpose === 'questioning' ? [...immutableInputPaths, relOf(draftDir)] : immutableInputPaths,
        domains: purpose === 'author' ? [...authorDrafts, ...knowledgeAssets].map(file => ({ owner: designRepairInvokeLabel(purpose),
          kind: 'artifact' as const, match: 'exact' as const, path: relOf(file), source: 'issued design repair draft' })) : [] };
      const snapshotOptions = { ownedPrefixes: purpose === 'author' ? owned : workspaceOwned, runtimeExcluded: excluded,
        includeFiles: purpose === 'questioning' ? [...new Set([...referenced, ...repairWorkFiles.map(relOf)])]
          : referenced.filter(file => !authorDrafts.some(draft => path.resolve(projectRoot, file) === path.resolve(draft))) };
      const capture = (): ReturnType<typeof capturePhaseInvocationSnapshot> => capturePhaseInvocationSnapshot(resolution, snapshotOptions);
      let pre = capture();
      // 调用前就不可验证：还没有派出调用，尝试失败（不发布）；调用后不可验证：可能有越界写入而无从核对，按违规处置。
      if (pre.failureReason) throw new AttemptFailure(purpose, `调用前写归因快照不可核实（不得当作干净继续）：${pre.failureReason}`);
      if (validationRetry) {
        const stall = designQuestioningValidationStall({ ...validationRetry, inputs: pre, sources: snapshotOptions.includeFiles, material });
        if (stall) throw new AttemptWaiting('questioning', stall);
      }
      const eventsBefore = new Map(eventFiles.map(file => [file, fs.readFileSync(file)] as const));
      const stopRecording = input.recordEventLines();
      let written: Array<{ file: string; line: string }> = [];
      let result: DesignRepairInvokeOutcome;
      try {
        const current = readDraft(purpose);
        const roleEvents = sessionEvents(runDir);
        const latestQuestion = repairRoleStart(roleEvents, 'questioning') ?? repairQuestions.at(-1);
        const saved = latestQuestion ? questioningOriginal(runDir, latestQuestion, roleEvents) : null;
        const verified = saved && batchWasReviewed(saved, latestQuestion) && reusableDesignQuestioning({ ...saved, projectRoot, blueprintPath: draftFile, blueprint: current });
        const authorAfterQuestion = latestQuestion && roleEvents.slice(roleEvents.findIndex(event => event.invoke_id === latestQuestion.invoke_id && event.type === 'agent_invoke_start') + 1)
          .some(event => event.type === 'agent_invoke_end' && event.phase === designRepairInvokeLabel('author') && event.invoke_id
            && !hasConfirmedPhaseWriteViolation(roleEvents, event.invoke_id) && invocationCompleted({ ...event, exitCode: event.exit_code }));
        const currentWork = designWorkSnapshot(repairWorkFiles);
        const reviewedCurrentWork = saved && compareRelatedInputSnapshots(designWorkSnapshot(repairWorkFiles,
          { ...saved.additionalInputs, [draftFile]: saved.beforeBlueprint }), currentWork) === 'unchanged';
        const cu = originalCu && fs.existsSync(cuDraftFile) ? asChangeUnitArtifact(YAML.parse(fs.readFileSync(cuDraftFile, 'utf8'))) : undefined;
        const identityIssues = purpose === 'author' ? blueprintIdentityIssues(current) : [];
        const signedPredecessor = identityIssues.length && afterInvokeId
          ? readExecutionRequestOriginal(runDir, afterInvokeId, roleEvents)?.request.context.workInput?.evaluation : undefined;
        result = await input.invoke(purpose, prompt, { pre, resolution, options: snapshotOptions,
          material,
          evaluation: evaluationOf(current, currentWork, !!verified && !authorAfterQuestion && !!reviewedCurrentWork, pre, cu, identityIssues, verified || undefined),
          history: [...comparableHistory, ...(previousEvaluation ? [previousEvaluation] : []), ...(signedPredecessor ? [signedPredecessor] : [])],
          feedbackDelivered: !!signedPredecessor || !!reviewedCurrentWork && (feedbackDelivered || authorFeedback.length > 0) });
      } finally {
        written = stopRecording();
      }
      const after = sessionEvents(runDir);
      const started = result.invokeId ? after.find(event => event.type === 'agent_invoke_start' && event.invoke_id === result.invokeId)
        : [...after].reverse().find(event => event.type === 'agent_invoke_start' && !startsBefore.has(event.invoke_id));
      usedInvocation = started;
      if (started?.invoke_id && !startsBefore.has(started.invoke_id)) {
        const beforeFile = path.join(runDir, 'phases', String(started.phase), started.invoke_id, 'blueprint-before.yaml');
        if (!fs.existsSync(beforeFile)) fs.writeFileSync(beforeFile, originalBlueprintBytes, { flag: 'wx' });
      }
      if (result.handoff) return { handoff: true };
      if (result.preSnapshot) pre = result.preSnapshot;
      if (result.status === 'waiting' && !result.started) throw new AttemptWaiting(purpose, result.detail);
      if (!result.started) throw new AttemptFailure(purpose, `未启动：${result.detail}${purpose === 'author' && afterInvokeId ? '\n' + authorFeedback.join('\n') : ''}`);
      // 收容没能证明子进程已消失：它可能还在写，后面的核对与发布都没有意义——交运行时走既有收容停机。
      if (result.containmentUnresolved) throw new AttemptFailure(purpose, `调用的子进程收容失败且未证明已消失：${result.detail}`, undefined, true);
      const post = result.postSnapshot ?? capture();
      const binding = result.bindingSnapshot ?? null;
      const windows = phaseWriteWindows(pre, binding, post);
      const eventChanges = restoreEventFiles(eventsBefore, written, projectRoot);
      for (const [relative, encoded] of Object.entries(original.eventOriginals ?? {})) {
        const file = path.join(projectRoot, relative);
        const bytes = Buffer.from(encoded, 'base64');
        const current = fs.existsSync(file) ? fs.readFileSync(file) : Buffer.alloc(0);
        if (!current.subarray(0, bytes.length).equals(bytes)) {
          eventChanges.push({ path: relative, how: 'modified', preSha256: sha256Hex(bytes), postSha256: sha256Hex(current) });
          fs.writeFileSync(file, Buffer.concat([bytes, current.subarray(bytes.length)]));
        }
      }
      if (windows.kind === 'unverifiable' && started?.invoke_id) input.emit({ type: 'phase_write_boundary_degraded',
        phase: started.phase, invoke_id: started.invoke_id, detail: windows.reason });
      const snapshotChanges = windows.kind === 'checked' ? [...windows.beforeBinding, ...windows.returned]
        .filter(change => affectsInvocationAuthority(resolution, change.path, snapshotOptions))
        .map(change => ({ ...change, window: windows.beforeBinding.includes(change) ? 'before_binding' : windows.window,
          violation: 'signed_input_drift', authority_confirmed: false })) : [];
      const originalAdapter = manifest.adapter ?? 'generic';
      if (started?.phase && started.invoke_id) {
        const written = readInvocationWritePaths(projectRoot, originalAdapter, path.join(runDir, 'phases', started.phase, started.invoke_id, 'agent-events.jsonl'));
        for (const file of written) {
          if (purpose === 'author' && (authorDrafts.some(draft => path.resolve(projectRoot, file) === path.resolve(draft))
            || knowledgeAssets.some(asset => path.resolve(projectRoot, file) === path.resolve(asset)))) continue;
          const delta = windows.kind === 'checked' ? windows.returned.find(change => change.path === file) : undefined;
          const unchanged = !delta && purpose === 'author' && windows.kind === 'checked' ? unchangedPhaseFileSha256(file, { pre, binding, post }) : undefined;
          snapshotChanges.push({ ...(delta ?? { path: file, how: 'modified', preSha256: unchanged ?? null, postSha256: unchanged ?? null }),
            window: windows.kind === 'checked' ? windows.window : 'unverified', violation: 'outside_authority', authority_confirmed: true });
        }
      }
      const changes = [...snapshotChanges, ...eventChanges];
      if (changes.length) {
        if (started?.invoke_id) input.emit({ type: 'phase_write_violation', run_id: input.runId, phase: started.phase,
          invoke_id: started.invoke_id, pre_snapshot: pre.sha256, post_snapshot: post.sha256,
          violations: snapshotChanges.map(change => ({ path: change.path, violation: change.violation, window: change.window, authority_confirmed: change.authority_confirmed,
            pre_sha256: change.preSha256, post_sha256: change.postSha256 })) });
        const recheckCurrentInputs = !eventChanges.length && (purpose === 'questioning' && snapshotChanges.every(change => !change.authority_confirmed)
          || purpose === 'author' && started?.invoke_id && hasRestoredPhaseWriteViolation(sessionEvents(runDir), started.invoke_id)
            && !unresolvedPhaseWrites(projectRoot, sessionEvents(runDir), authority).size);
        throw new AttemptFailure(purpose, `原签发输入发生变化，保全现场并由对应责任方核对：${changes.map(change => change.path).slice(0, 20).join('、')}`,
          { changes, preSnapshot: pre.sha256, postSnapshot: post.sha256,
            ...(recheckCurrentInputs ? { recheckCurrentInputs: true as const } : {}) });
      }
      if (result.status === 'waiting') throw new AttemptWaiting(purpose, result.detail);
      if (!result.ok) throw new AttemptFailure(purpose, `调用失败：${result.detail}`);
      if (readonlyInputs) {
        if ([...readonlyInputs].some(([file, bytes]) => !fs.existsSync(file) || !fs.readFileSync(file).equals(bytes))) {
          throw new AttemptFailure(purpose, '独立质询的签发输入已变化；结果不回填。');
        }
        const start = usedInvocation;
        if (!start?.invoke_id) throw new AttemptFailure(purpose, '独立质询缺少真实调用标识。');
        if (!signedForDecline(start, after)) throw new AttemptFailure(purpose, '缺针对当前拒修决定及理由签发的独立质询原件。');
        usedQuestioningInvokeId = start.invoke_id;
        usedQuestioningOutput = result.output ?? '';
        try {
          const outputPath = path.join(runDir, 'phases', String(start.phase), start.invoke_id, 'questioning-output.json');
          archiveIndependentQuestioningOutput(draftFile, outputPath, usedQuestioningOutput);
          const doc = readDraft('questioning');
          const saved = questioningOriginal(runDir, start, after, projectRoot);
          const questioning = saved && reusableDesignQuestioning({ ...saved, projectRoot, blueprintPath: draftFile, blueprint: doc });
          if (!questioning) throw new Error('本次独立质询缺少可核的原件与签发前像。');
          usedQuestioningReference = questioningOriginalRef(projectRoot, saved!.source);
          usedQuestioningResult = questioning;
          const errors = decline ? declineQuestioningIssues(doc, questioning, decline, projectRoot)
            : questioningValidationIssues(doc, questioning, projectRoot);
          if (errors.length && !attachedQuestioningBlockers(doc, questioning).length) {
            throw new QuestioningFormatFailure(purpose, errors.map(issue => `${issue.id}@${issue.path}: ${issue.message}`).join('\n'),
              !!decline && retryableDeclineAnswer(decline, usedQuestioningOutput));
          }
        }
        catch (error) {
          if (error instanceof QuestioningFormatFailure) throw error;
          try { parseIndependentQuestioningOutput(result.output ?? ''); }
          catch { throw new QuestioningFormatFailure(purpose, `独立质询原件不可接受：${(error as Error).message}`); }
          throw new AttemptFailure(purpose, `独立质询原件不可接受：${(error as Error).message}`);
        }
      }
      return pre;
    };
    const readDraft = (step: string): BlueprintRecord => {
      try {
        const doc = asRecord(YAML.parse(fs.readFileSync(draftFile, 'utf8')));
        if (!doc) throw new Error('根不是对象');
        return doc;
      } catch (error) { throw new AttemptFailure(step, `草稿读不出来：${(error as Error).message}`); }
    };
    const writeDraft = (doc: BlueprintRecord): void => fs.writeFileSync(draftFile, YAML.stringify(doc));

    const acceptanceKey = sha256Hex(Buffer.from(stableStringify({ requirement: manifest.requirement,
      authority: { write_mode: manifest.unattended?.write_mode, approval_mode: manifest.unattended?.approval_mode,
        allowed_tools: manifest.unattended?.allowed_tools, managed_execution_only: manifest.unattended?.managed_execution_only },
      baseline: blueprintAuthorContent(baseDoc) })));
    const consumerKinds = new Set<BlueprintProjectionKind>(input.phase === 'initial-design'
      ? ['acceptance', 'contracts'] : input.phase === 'spec' ? ['acceptance'] : input.phase === 'plan' ? ['contracts'] : []);
    for (const location of input.brief.items.flatMap(item => item.locations ?? [])) {
      if (/^acceptance(?:\.|$)/.test(location.field)) consumerKinds.add('acceptance');
      if (/^(?:contracts|use_cases)(?:\.|$)/.test(location.field)) consumerKinds.add('contracts');
    }
    const contentChecks = (doc: BlueprintRecord, candidateCu?: ChangeUnitArtifact): CheckResult[] => {
      const currentCu = candidateCu ?? (originalCu ? asChangeUnitArtifact(originalCu.changeUnit)
        : changeUnitId ? asChangeUnitArtifact(loadCanonicalChangeUnit(projectRoot, blueprintId, changeUnitId).changeUnit) : undefined);
      // A root repair must inspect the same existing CU consumers as its final readiness probe.
      const retired = retiredChangeUnitIds(projectRoot, blueprintId);
      const units = new Map((currentCu ? [currentCu] : input.phase === 'initial-design'
        ? enumerateCanonicalChangeUnits(projectRoot, blueprintId).filter(loaded => !retired.has(String(loaded.changeUnit.change_unit_id)))
          .map(loaded => asChangeUnitArtifact(loaded.changeUnit)) : [])
        .map(unit => [unit.change_unit_id, unit]));
      for (const row of readBatchCandidates()) units.set(row.artifact.change_unit_id, row.artifact);
      const checks = [...units.values()].flatMap(unit => {
        const ctx = { projectRoot, frameworkRoot, feature: deriveChangeUnitFeatureId(blueprintId, unit.change_unit_id), phase: input.phase,
          featureSpec: {}, phaseRule: {} } as CheckContext;
        return [...consumerKinds].flatMap(kind => {
          let projection = deriveBlueprintCandidateSkillInput(projectRoot, ctx.feature, frameworkRoot, kind, { blueprint: doc, changeUnit: unit, architecture: context.architecture,
            constructionMapping: readBatchCandidates().find(row => row.artifact.change_unit_id === unit.change_unit_id)?.construction_mapping });
          if (pendingIds.has(unit.change_unit_id) && projection.state === 'invalid') {
            const findings = blueprintCandidateAuthorityFindings(projectRoot, blueprintId, projection);
            if (!findings.length) return [];
            projection = { ...projection, codes: [...new Set(findings.flatMap(finding => finding.codes))],
              detail: findings.map(finding => finding.basis).join('\n'), locations: findings.flatMap(finding => finding.locations ?? []) };
          }
          return checkAuthoritativeContentAligned(ctx, kind, projection);
        });
      });
      const previousUnits = enumerateCanonicalChangeUnits(projectRoot, blueprintId)
        .filter(unit => !retired.has(String(unit.changeUnit.change_unit_id))).map(unit => asChangeUnitArtifact(unit.changeUnit));
      const submitted = [...(currentCu ? [currentCu] : []), ...readBatchCandidates().map(row => row.artifact)]
        .filter(unit => {
          const previous = previousUnits.find(row => row.change_unit_id === unit.change_unit_id);
          return !previous || changeUnitPublicationContent(previous) !== changeUnitPublicationContent(unit);
        });
      try { validateProvideConsumerRevisions(previousUnits, submitted); }
      catch (error) {
        const ctx = { projectRoot, frameworkRoot, feature: input.feature, phase: input.phase, featureSpec: {}, phaseRule: {} } as CheckContext;
        checks.push(...checkAuthoritativeContentAligned(ctx, 'contracts', { state: 'invalid', dependencies: [],
          reason: 'other', codes: ['change_unit_blueprint_reconciliation_required'], detail: String((error as Error).message) }));
      }
      // Before the first decomposition there are no CU candidates to repair; acceptance owns that next boundary.
      const hasUnits = units.size > 0 || enumerateCanonicalChangeUnits(projectRoot, blueprintId)
        .some(unit => !retired.has(String(unit.changeUnit.change_unit_id)));
      const ownership = hasUnits ? readChangeUnitDesignOwnership(projectRoot, blueprintId, [...units.values()], doc)
        .filter(finding => !pendingDecomposition || !finding.claimTargets?.length) : [];
      if (ownership.length) {
        const files = [canonicalPath, ...enumerateCanonicalChangeUnits(projectRoot, blueprintId).map(unit => unit.canonicalPath)];
        const dependencies = files.map(file => ({ path: file, exists: true, sha256: sha256Hex(fs.readFileSync(file)), role: 'artifact' as const }));
        const ctx = { projectRoot, frameworkRoot, feature: input.feature, phase: input.phase, featureSpec: {}, phaseRule: {} } as CheckContext;
        checks.push(...checkAuthoritativeContentAligned(ctx, 'contracts', { state: 'invalid', dependencies,
          reason: 'other', codes: [...new Set(ownership.map(issue => issue.id))], detail: ownership.map(issue => issue.message).join('\n') })
          .map(check => ({ ...check, description: '整批CU对当前蓝图必需设计义务的显式认领', affected_files: files })));
      }
      if (knowledgeRepair) {
        const candidate = { ...loadCanonicalBlueprint(projectRoot, blueprintId), blueprint: doc };
        checks.push(...validateComponentClosureKnowledge(projectRoot, { blueprint: candidate } as Parameters<typeof validateComponentClosureKnowledge>[1]).issues
          .map(issue => ({ id: issue.id, category: 'traceability' as const, severity: issue.severity === 'WARN' ? 'MAJOR' as const : issue.severity, status: 'FAIL' as const,
            description: '原稳定知识归位', details: `${issue.path}: ${issue.message}` })));
      }
      return checks;
    };
    const evaluationOf = (doc: BlueprintRecord, work: ArtifactSnapshot, completed: boolean, pre?: ReturnType<typeof capturePhaseInvocationSnapshot>, candidateCu?: ChangeUnitArtifact,
      identityIssues = blueprintIdentityIssues(doc), questioning?: BlueprintRecord): CompletionEvaluation => {
      const blueprintIssues = identityIssues.length ? identityIssues : [...validateComponentBlueprint(doc, context),
        // Same condition as the design observation: only a design-only delivery answers for device-preparation declarations (plan 0dad87e7 §3.2a).
        ...(input.phase === 'initial-design' && !changeUnitId && !pendingIds.size && input.requestSource?.intake?.design_intent?.design_only === true
          ? blueprintDeclaredAcceptanceIssues(projectRoot, blueprintId, doc) : [])];
      const disposition = resolveCurrentDisposition(readCurrentDispositionInput({ endpoint: 'design', projectRoot, blueprintPath: canonicalPath,
        blueprint: doc, blueprintIssues, checks: identityIssues.length ? [] : contentChecks(doc, candidateCu), phase: 'component-design' }));
      const inputs = { ...work };
      let known = !!pre && !pre.failureReason;
      for (const file of blueprintSourceRefFiles(projectRoot, doc, true)) {
        if (path.resolve(file) === path.resolve(draftFile) || path.resolve(file) === path.resolve(canonicalPath)) continue;
        const relative = relOf(file);
        const entry = pre?.entries.find(item => item.path === relative && item.kind === 'file');
        inputs[`dependency:${relative}`] = entry ? { exists: true, contentHash: entry.sha256 } : { exists: false, contentHash: '' };
      }
      return { acceptanceKey, inputs, disposition, completed: (completed || identityIssues.length > 0) && known, checkFamilies: ['component-design'] };
    };
    let previousEvaluation: CompletionEvaluation | undefined;
    let reviewedBlueprint: BlueprintRecord | undefined;
    let reviewedQuestioning: BlueprintRecord | undefined;
    const comparableHistory: CompletionEvaluation[] = [];
    const starts = sessionEvents(runDir);
    const transactionAt = starts.map(event => event.type === 'design_authority_repair' && 'stage' in event && event.stage === 'attempted').lastIndexOf(true);
    const initialQuestion = [...starts.slice(0, transactionAt)].reverse().find(event => event.type === 'agent_invoke_start' && event.phase === 'initial-design-questioning');
    const repairStarts: GoalRunEvent[] = [];
    let matchingRepair = false;
    for (const event of starts) {
      const repair = event as Record<string, unknown>;
      if (event.type === 'design_authority_repair' && repair.blueprint_id === blueprintId) {
        if (repair.stage === 'published' && !(repair.outcome === 'unrecovered' && repair.failed_step === 'reconcile')) {
          repairStarts.length = 0; matchingRepair = false;
        } else if (repair.stage === 'attempted') {
          try { matchingRepair = !!repair.handoff_context && readHandoffMaterial<OriginalContext>(runDir, repair.handoff_context as HandoffReference).baseline === original.baseline; }
          catch { matchingRepair = false; }
        }
      }
      if (matchingRepair && event.type === 'agent_invoke_start'
        && (event.phase === designRepairInvokeLabel('author') || event.phase === designRepairInvokeLabel('questioning'))) repairStarts.push(event);
    }
    const repairQuestions = repairStarts.filter(event => event.phase === designRepairInvokeLabel('questioning'));
    const priorQuestions = [...(initialQuestion ? [initialQuestion] : []), ...repairQuestions];
    const lastAuthor = [...repairStarts].reverse().find(event => event.phase === designRepairInvokeLabel('author'));
    const authorAt = lastAuthor ? starts.indexOf(lastAuthor) : starts.length;
    for (const start of priorQuestions) {
      const saved = questioningOriginal(runDir, start, starts);
      if (!saved || !batchWasReviewed(saved, start)) continue;
      const priorArchitecture = context.architecture;
      try {
        const originalArchitectureInput = saved.additionalInputs[architectureDraftFile];
        if (architecture) context.architecture = candidateDsl(architecture, originalArchitectureInput ? JSON.parse(originalArchitectureInput) : architecture.original);
        const doc = asRecord(YAML.parse(saved.beforeBlueprint));
        if (!doc) continue;
        const result = reusableDesignQuestioning({ ...saved, additionalInputs: {}, projectRoot, blueprintPath: draftFile, blueprint: doc });
        if (!result) continue;
        writeBackAdmission(doc, context, result);
        const contents = { ...saved.additionalInputs, [draftFile]: YAML.stringify(doc) };
        const historicalCu = contents[cuDraftFile] ? asChangeUnitArtifact(YAML.parse(contents[cuDraftFile])) : undefined;
        const evaluation = evaluationOf(doc, designWorkSnapshot(repairWorkFiles, contents), true, saved.preSnapshot, historicalCu, undefined, result);
        // The current post-author Q is the evaluation under comparison, not its own feedback baseline.
        if (evaluation.completed && starts.indexOf(start) < authorAt) {
          if (previousEvaluation) comparableHistory.push(previousEvaluation);
          previousEvaluation = evaluation;
          reviewedBlueprint = doc;
          reviewedQuestioning = result;
        }
      } catch { /* Missing old originals never become a fabricated comparable result. */ }
      finally { context.architecture = priorArchitecture; }
    }

    const revision = Number(baseDoc.revision) + 1;
    let cuCandidate: ReturnType<typeof asChangeUnitArtifact> | undefined;
    let batchCandidates: ChangeUnitCandidate[] = [];
    let authorInputPreimage: ReturnType<typeof capturePhaseInvocationSnapshot> | undefined;
    let architectureChanged = false;
    let proposedArchitecture: unknown;
    let questioned: BlueprintRecord = baseDoc;
    let text = '';
    let authorPreimage = structuredClone(baseDoc);
    let afterQuestioning: string | null = null;
    const repairEvents = sessionEvents(runDir);
    const roleHistory = repairEvents.slice(transactionAt + 1).filter(event => event.type === 'agent_invoke_start'
      && (event.phase === designRepairInvokeLabel('author') || event.phase === designRepairInvokeLabel('questioning')));
    const lastAuthorAt = roleHistory.map(event => event.phase).lastIndexOf(designRepairInvokeLabel('author'));
    if (lastAuthorAt >= 0) {
      // Reopen the actual round, including an author that followed an independent denial.
      afterQuestioning = [...roleHistory.slice(0, lastAuthorAt)].reverse().find(event => event.phase === designRepairInvokeLabel('questioning'))?.invoke_id ?? null;
    } else {
      const question = roleHistory.at(-1);
      const saved = question ? questioningOriginal(runDir, question) : null;
      const current = readDraft('questioning');
      const verified = saved && reusableDesignQuestioning({ ...saved, projectRoot, blueprintPath: draftFile, blueprint: current });
      if (verified && attachedQuestioningBlockers(current, verified).length) {
        afterQuestioning = question!.invoke_id ?? null;
      }
    }
    const paused = [...repairEvents].reverse().find(event => event.type === 'design_authority_repair' && 'signature' in event && event.signature === input.signature && 'stage' in event && event.stage === 'failed');
    if (paused && 'failed_step' in paused && paused.failed_step === 'no_progress_guard' && 'reason' in paused) {
      authorFeedback.push(String(paused.reason));
      const pausedAt = repairEvents.indexOf(paused);
      const latestQuestion = repairRoleStart(repairEvents.slice(0, pausedAt), 'questioning');
      const continuing = repairEvents.slice(pausedAt + 1).some(event => event.type === 'agent_invoke_start' && event.phase === designRepairInvokeLabel('author'));
      try {
        if (latestQuestion?.invoke_id) {
          const issued = sessionExecutionForInvoke(runDir, latestQuestion.invoke_id);
          const accepted = issued && acceptedSessionReport(runDir, issued);
          const saved = accepted ? readHandoffMaterial<{ draft_outputs: Record<string, string> }>(runDir, accepted.event.handoff_report!)
            : JSON.parse(fs.readFileSync(path.join(runDir, 'phases', designRepairInvokeLabel('questioning'), latestQuestion.invoke_id, 'design-result.json'), 'utf8'));
          if (authorDrafts.every(file => typeof saved.draft_outputs?.[path.basename(file)] === 'string')) {
            const contents = Object.fromEntries(authorDrafts.map(file => [file, Buffer.from(saved.draft_outputs[path.basename(file)], 'base64').toString('utf8')]));
            questioned = YAML.parse(contents[draftFile]) as BlueprintRecord;
            const originalQuestion = questioningOriginal(runDir, latestQuestion, repairEvents);
            const returned = originalQuestion && reusableDesignQuestioning({ ...originalQuestion,
              projectRoot, blueprintPath: draftFile, blueprint: questioned });
            writeBackAdmission(questioned, context, returned ?? undefined);
          }
        }
      } catch { /* Missing original role outputs are an unknown comparison baseline. */ }
      authorPreimage = continuing ? structuredClone(questioned) : readDraft('author');
      if (!continuing) writeDraft(authorPreimage);
      afterQuestioning = repairEvents.slice(0, pausedAt).filter(event => event.type === 'agent_invoke_start' && (event.phase === designRepairInvokeLabel('author') || event.phase === designRepairInvokeLabel('questioning'))).at(-1)?.invoke_id ?? null;
    }
    for (;;) {
      const resumedEvents = sessionEvents(runDir);
      const resumedStart = repairRoleStart(resumedEvents, 'author', afterQuestioning);
      const resumedEnd = resumedStart && [...resumedEvents].reverse().find(event => event.type === 'agent_invoke_end' && event.invoke_id === resumedStart.invoke_id);
      const resumedComplete = resumedEnd && !hasConfirmedPhaseWriteViolation(resumedEvents, resumedStart!.invoke_id!)
        && invocationCompleted({ ...resumedEnd, exitCode: resumedEnd.exit_code });
      let resumedBefore: BlueprintRecord | undefined;
      let resumedOutput: BlueprintRecord | undefined;
      let resumedBeforeBound = false;
      if (resumedStart?.invoke_id && resumedComplete) {
        const request = readExecutionRequestOriginal(runDir, resumedStart.invoke_id);
        const beforeFile = path.join(runDir, 'phases', designRepairInvokeLabel('author'), resumedStart.invoke_id, 'blueprint-before.yaml');
        if (request?.request.context.runDir === runDir && request.request.context.phase === designRepairInvokeLabel('author')
          && request.request.context.instruction && fs.existsSync(beforeFile)) {
          const issued = sessionExecutionForInvoke(runDir, resumedStart.invoke_id);
          const accepted = issued && acceptedSessionReport(runDir, issued);
          const resultFile = path.join(runDir, 'phases', designRepairInvokeLabel('author'), resumedStart.invoke_id, 'design-result.json');
          const saved = accepted?.event.handoff_report
            ? readHandoffMaterial<{ draft_outputs?: Record<string, string> }>(runDir, accepted.event.handoff_report)
            : fs.existsSync(resultFile) ? JSON.parse(fs.readFileSync(resultFile, 'utf8')) as { draft_outputs?: Record<string, string> } : undefined;
          const output = saved?.draft_outputs?.['component-blueprint.yaml'];
          const beforeText = fs.readFileSync(beforeFile, 'utf8');
          resumedBefore = asRecord(YAML.parse(beforeText)) ?? undefined;
          resumedOutput = output ? asRecord(YAML.parse(Buffer.from(output, 'base64').toString('utf8'))) ?? undefined : undefined;
          const beforeInput = request.request.context.workInput?.evaluation?.inputs[draftFile];
          const archivedBefore = designWorkSnapshot([draftFile], { [draftFile]: beforeText })[draftFile];
          resumedBeforeBound = !!accepted && !!beforeInput?.exists && archivedBefore?.contentHash === beforeInput.contentHash;
        }
      }
      const currentDraft = readDraft('author');
      const identityIssues = blueprintIdentityIssues(currentDraft);
      if (identityIssues.length) returningToQuestioning = false;
      authorPreimage = prepareDraft(currentDraft);
      if (!returningToQuestioning) writeDraft(authorPreimage);
      // Re-entry replays prior rounds from their real role archives, never from the author's output as preimage.
      let currentCuInput = originalCu ? asRecord(YAML.parse(fs.readFileSync(cuDraftFile, 'utf8'))) : undefined;
      if (currentCuInput && input.requirement) {
        currentCuInput = prepareCu(asChangeUnitArtifact(currentCuInput)) as unknown as BlueprintRecord;
        if (!returningToQuestioning) fs.writeFileSync(cuDraftFile, YAML.stringify(currentCuInput));
      }
      if (!returningToQuestioning && batchDraftFile && input.requirement) fs.writeFileSync(batchDraftFile, JSON.stringify(readBatchCandidates()
        .map(row => ({ ...row, artifact: prepareCu(row.artifact) })), null, 2) + '\n');
      const currentRefs = [...new Set([...baselineRefs, ...blueprintSourceRefFiles(projectRoot, authorPreimage).map(relOf)])];
      const latestQuestion = repairRoleStart(sessionEvents(runDir), 'questioning');
      const savedQuestion = latestQuestion ? questioningOriginal(runDir, latestQuestion) : null;
      const verifiedQuestion = savedQuestion && batchWasReviewed(savedQuestion, latestQuestion)
        && reusableDesignQuestioning({ ...savedQuestion, projectRoot, blueprintPath: draftFile, blueprint: authorPreimage });
      let supplementQuestioningFormat = false;
      if (savedQuestion?.completed) {
        try { parseIndependentQuestioningOutput(savedQuestion.output); }
        catch { supplementQuestioningFormat = true; }
      }
      // A returned author cannot be judged on the inputs of the independent call it repaired.
      const previousQuestioning = reviewedQuestioning;
      const reviewedInput = reviewedBlueprint ?? resumedBefore;
      const returnedContent = resumedOutput && canon(blueprintAuthorContent(resumedOutput));
      let preparationQuestioning = verifiedQuestion || previousQuestioning;
      if (resumedBeforeBound && reviewedInput && resumedOutput && previousQuestioning?.status === 'complete'
        && returnedContent !== canon(blueprintAuthorContent(reviewedInput))
        && returnedContent === canon(blueprintAuthorContent(currentDraft))
        && !(verifiedQuestion && latestQuestion && resumedStart && resumedEvents.findIndex(event => event.type === 'agent_invoke_start'
          && event.invoke_id === latestQuestion.invoke_id) > resumedEvents.indexOf(resumedStart))) {
        const changed = new Set(selectQuestioningScopes(reviewedInput, resumedOutput, previousQuestioning, [], projectRoot, false));
        const items = asRecords(previousQuestioning.items);
        const remaining = items.filter(item => item.disposition !== 'blocker' || !changed.has(String(item.scope_ref)));
        if (remaining.length !== items.length) preparationQuestioning = { ...previousQuestioning, items: remaining };
      }
      const preparation = structuredClone(authorPreimage);
      writeBackAdmission(preparation, context, preparationQuestioning);
      const preparedDisposition = evaluationOf(preparation, designWorkSnapshot(repairWorkFiles), !!verifiedQuestion, undefined,
        currentCuInput ? asChangeUnitArtifact(currentCuInput) : undefined, undefined, preparationQuestioning).disposition;
      const designDeclarations = currentCuInput ? asChangeUnitArtifact(currentCuInput).blockers.filter(blocker => blocker.gate === 'design'
        && blocker.owner === 'component-design' && blocker.observation === 'machine') : [];
      const activeDesignDeclaration = currentCuInput && deriveChangeUnitBlockers({ ...asChangeUnitArtifact(currentCuInput), blockers: designDeclarations }, { projectRoot })
        .some(observation => observation.active);
      const candidateBlueprint = loadCanonicalBlueprint(projectRoot, blueprintId);
      const resolveCandidateRef = (_root: string, value: unknown) => resolveBlueprintCandidateRefFromLoaded(candidateBlueprint, authorPreimage, value);
      const cuNeedsAuthor = currentCuInput && (validateChangeUnit(currentCuInput, { projectRoot, canonicalPath: originalCu!.canonicalPath, resolveBlueprintRef: resolveCandidateRef }).some(issue => issue.severity === 'BLOCKER')
        || validateChangeUnitDesign(projectRoot, currentCuInput, { resolveBlueprintRef: resolveCandidateRef }).verdict !== 'constructable'
        || activeDesignDeclaration && !verifiedQuestion);
      // A verified finding that triggered this transaction is invisible to the draft's own machine checks:
      // the design owner must receive it once before independent questioning.
      const verifiedTriggerUndelivered = input.brief.items.length > 0
        && !repairRoleStart(sessionEvents(runDir).slice(transactionAt + 1), 'author');
      let preAuthor: ReturnType<typeof capturePhaseInvocationSnapshot>;
      let authorStart: GoalRunEvent | undefined;
      if (!returningToQuestioning && (identityIssues.length > 0 || retryRestoredAuthor
        || preparedDisposition.completionBlocking.some(problem => problem.action === 'repair') || cuNeedsAuthor || verifiedTriggerUndelivered)) {
        const authorBase = authorPrompt(input, draftFile, canonicalRel, authorDrafts, transactionTiming, currentCuInput ?? undefined, knowledgeAssets);
        const authorMaterial = [authorBase,
          ...preparedDisposition.completionBlocking.map(problem => `${problem.id}: ${problem.detail}\n对象与证据：${(problem.evidence ?? []).join('、')}`), ...authorFeedback,
          ...(roleWriteRejected ? [`设计调用 ${latestRole?.invoke_id} 的越界回包已拒收，相关写入冲突已解除。基于当前重建的候选完成本次编写，随后由独立质询重新核验。`] : [])];
        const precedingAuthor = resumedComplete && identityIssues.length ? resumedStart?.invoke_id : undefined;
        const invoked = await guarded('author', authorMaterial.join('\n\n'),
          [...new Set([...currentRefs, ...input.brief.items.flatMap(item => item.refusal?.originals ?? [])])], precedingAuthor ?? afterQuestioning, authorMaterial);
        if ('handoff' in invoked) { release(); return { outcome: 'handoff', reason: 'session execution request committed' }; }
        preAuthor = invoked;
        authorStart = usedInvocation;
        if (!authorStart?.invoke_id) throw new AttemptFailure('author', '缺本轮真实作者调用标识，不能复用其它轮结果。');
        feedbackDelivered = preparedDisposition.completionBlocking.length > 0 || authorFeedback.length > 0;
        const authorBefore = path.join(runDir, 'phases', String(authorStart.phase), authorStart.invoke_id, 'blueprint-before.yaml');
        if (fs.existsSync(authorBefore)) authorPreimage = asRecord(YAML.parse(fs.readFileSync(authorBefore, 'utf8'))) ?? authorPreimage;
      } else {
        preAuthor = capturePhaseInvocationSnapshot({ projectRoot, protectedRoots: snapshotRoots(projectRoot), executionRole: 'author',
          immutableInputPaths }, { ownedPrefixes: owned, runtimeExcluded: excluded, includeFiles: currentRefs });
        if (preAuthor.failureReason) throw new AttemptFailure('author', `机器准备的输入快照不可核实：${preAuthor.failureReason}`);
      }
      const causalAuthorOutput = !authorStart ? resumedOutput : undefined;
      if (!authorStart && resumedBefore && resumedOutput) {
        authorStart = resumedStart;
        authorPreimage = resumedBefore;
        const originalDisposition = evaluationOf(resumedBefore, {}, false).disposition;
        feedbackDelivered = originalDisposition.completionBlocking.some(problem => problem.action === 'repair')
          || !!originalCu && validateChangeUnit(originalCu.changeUnit).some(issue => issue.severity === 'BLOCKER')
          || authorFeedback.length > 0;
      }
      // The current unfinished round keeps its real author/Q cause across transport re-entry.
      const questioningAfter = authorStart?.invoke_id ?? (resumedComplete ? resumedStart?.invoke_id : undefined) ?? afterQuestioning;
      let authored = readDraft('author');
      for (const field of ['questioning'] as const) {
        if (canon(reviewOf(causalAuthorOutput ?? authored)[field]) !== canon(reviewOf(authorPreimage)[field])) throw new AttemptFailure('self_reported', `编写调用改了 review_summary.${field}（独立原件由运行器接收）`);
      }
      const collisions = blueprintIdentityIssues(authored);
      const declineGates = new Set(designRepairCandidateIds(input.brief.items));
      const declined = asRecords(asRecord(authored.decisions_and_gaps)?.decisions).filter(decision =>
        declineGates.has(String(decision.decision_id)) && typeof decision.rationale === 'string' && decision.rationale.startsWith('declined:'));
      const draftRefs = blueprintSourceRefFiles(projectRoot, authored).map(relOf);
      if (!declined.length || collisions.length) {
        const unverified = draftRefs.filter(ref => !currentRefs.includes(ref) && !preAuthor.entries.some(entry => entry.path === ref));
        if (unverified.length) {
          throw new AttemptFailure('author', `编写调用新引用了调用前未核对的输入文件，调用期间是否被改无从核实：${unverified.join('、')}`,
            { changes: [], preSnapshot: preAuthor.sha256, postSnapshot: preAuthor.sha256 });
        }
        const outside = input.requirement
          ? ['artifact', 'component_id', 'blueprint_id'].filter(key => authored[key] !== baseDoc[key])
          : outOfScopePaths(authorPreimage, authored, blueprintId, input.brief.items);
        if (outside.length) {
          throw new AttemptFailure('author_scope', `编写调用改了本次 B1 发现项定位之外的蓝图内容（越权，不发布）：${outside.slice(0, 20).join('、')}${outside.length > 20 ? ` 等 ${outside.length} 处` : ''}`);
        }
      }
      if (collisions.length) {
        afterQuestioning = questioningAfter ?? null;
        continue;
      }
      if (declined.length) {
        const reasons = declined.map(decision => String(decision.rationale)).join('；');
        throw new AttemptFailure('declined', `设计作者已交回有据异议，当前兑现差距仍留在原验收：${reasons}`);
      }
      authored = prepareDraft(authored);
      // ③ 候选不继承原发布结论；旧派生结果按 revision 和指纹失效。
      const review = { ...reviewOf(authored) };
      authored.review_summary = review;
      authored.revision = revision;
      cuCandidate = originalCu ? asChangeUnitArtifact(YAML.parse(fs.readFileSync(cuDraftFile, 'utf8'))) : undefined;
      batchCandidates = readBatchCandidates();
      if (!returningToQuestioning && batchDraftFile && original.pendingCandidates) {
        const submitted = fs.existsSync(batchDraftFile) ? JSON.parse(fs.readFileSync(batchDraftFile, 'utf8')) as unknown[] : [];
        if (submitted.length < batchCandidates.length || candidateEditsOutsideBrief) {
          fs.writeFileSync(batchDraftFile, canon(batchCandidates) === canon(pendingCandidates) ? Buffer.from(original.pendingCandidates, 'base64')
            : JSON.stringify(batchCandidates, null, 2) + '\n');
        }
      }
      architectureChanged = false;
      if (architecture) {
        proposedArchitecture = JSON.parse(fs.readFileSync(architectureDraftFile, 'utf8'));
        context.architecture = candidateDsl(architecture, proposedArchitecture);
        architectureChanged = canon(proposedArchitecture) !== canon(architecture.original);
        const authorized = architecture.original === null ? decidesArchitectureRules(authored)
          : asRecords(asRecord(authored.decisions_and_gaps)?.decisions).some(d => d.kind === 'architecture_impact' && d.status === 'decided_with_authority');
        if (architectureChanged && !authorized) throw new AttemptFailure('architecture', '架构配置变化没有已裁决的 architecture_impact 依据');
      }
      if (configBaseline) refreshBlueprintFingerprints(authored);
      // 派生结论只从基线派生，作者对它的改动不采信（与上方"运行时覆盖"的豁免一致）：旧结论按既有规则标 stale、保留原输入版本。
      if (Array.isArray(baseDoc.derived_results)) {
        authored.derived_results = reconcileP1DerivedResults(asRecords(baseDoc.derived_results), revision, String(authored.source_fingerprint), String(authored.decision_fingerprint));
      } else delete authored.derived_results;
      delete reviewOf(authored).questioning;
      const derived = writeBackAdmission(authored, context);
      evidence.admission_after_validation = derived.status;
      writeDraft(authored);
      questioned = authored;
      text = YAML.stringify(authored);
      const checks = evaluationOf(authored, designWorkSnapshot(repairWorkFiles), true, preAuthor, cuCandidate);
      if (derived.status !== 'pass' || !checks.disposition.completionEligible) {
        throw new AttemptFailure('author', checks.disposition.reasons.join('\n') || '当前设计检查仍有未完项。');
      }
      authorInputPreimage = preAuthor;
      break;
    }
    fs.writeFileSync(draftFile, text);
    // ⑥ 发布：单写者，先复核 canonical 字节仍等于基线（两层锁约束不了所有手工写入者）；rename 成功即发布边界。
    const alreadyPublished = fs.readFileSync(canonicalPath).equals(Buffer.from(text));
    if (!alreadyPublished && !fs.readFileSync(canonicalPath).equals(baseline)) throw new AttemptFailure('publish', 'canonical 蓝图在尝试期间被别处改动，不发布');
    const unitBefore = new Map(allChangeUnits.map(id =>
      [id, sha256Hex(loadCanonicalChangeUnit(projectRoot, blueprintId, id).bytes)]));
    if (architectureChanged && !alreadyPublished) {
      if (!fs.readFileSync(configFile).equals(configBaseline!)) throw new AttemptFailure('publish', '架构配置在尝试期间被别处修改，不发布');
      publishArchitectureRevision(projectRoot, proposedArchitecture as Record<string, unknown>);
      const writtenConfig = fs.readFileSync(configFile);
      restoreUnpublishedArchitecture = () => {
        if (!fs.readFileSync(configFile).equals(writtenConfig)) throw new Error('架构配置又被修改，不能覆盖恢复');
        fs.writeFileSync(configFile, configBaseline!);
        clearFrameworkConfigCache();
      };
    }
    const tmp = `${canonicalPath}.tmp-${process.pid}`;
    try {
      if (!alreadyPublished) { fs.writeFileSync(tmp, text); fs.renameSync(tmp, canonicalPath); }
    } catch (error) {
      fs.rmSync(tmp, { force: true });
      throw new AttemptFailure('publish', `发布写出失败（canonical 保持原字节）：${(error as Error).message}`);
    }
    published = { revision };
    evidence.published_blueprint_sha256 = sha256Hex(Buffer.from(text));
    if (compact && input.requestSource) {
      const { bindDesignRequestBlueprint } = require('./automatic-request') as typeof import('./automatic-request');
      bindDesignRequestBlueprint({ projectRoot, frameworkRoot, blueprintId, requestFile: relOf(input.requestSource.requestFile) });
    }
    // ⑦ 同一锁内调和（CU 指针升到新 revision）。抛错或自行回滚 = 已发布、调和未完成，不回滚发布。
    let reconcileNote: string;
    let reconciled = false;
    try {
      const revisions: ChangeUnitContentRevision[] = [];
      const unchanged: string[] = [];
      const publishedBlueprint = loadCanonicalBlueprint(projectRoot, blueprintId);
      const isBaselinePointer = (ref: BlueprintRecord): boolean => ref.artifact === 'component-blueprint@1' && ref.blueprint_id === blueprintId
        && ref.component_id === baseDoc.component_id && ref.revision === baseDoc.revision && ref.source_fingerprint === baseDoc.source_fingerprint
        && ref.artifact_sha256 === `sha256:${sha256Hex(baseline)}`;
      const bindMapping = (mapping: ChangeUnitCandidate['construction_mapping']): void => {
        for (const row of mapping?.design_ref_mappings ?? []) {
          const ref = row.design_ref;
          if (isBaselinePointer(ref as unknown as BlueprintRecord)) Object.assign(ref, currentBlueprintIdentity(publishedBlueprint));
        }
      };
      const bindPublishedPointers = (candidate: ChangeUnitArtifact, pending = false): void => {
        for (const ref of blueprintIdentityPointers(candidate as unknown as Record<string, unknown>)) {
          if (ref && (!pending || isBaselinePointer(ref))) Object.assign(ref, currentBlueprintIdentity(publishedBlueprint));
        }
      };
      const bindPublishedCu = (candidate: ChangeUnitArtifact): void => {
        bindPublishedPointers(candidate, pendingIds.has(candidate.change_unit_id));
        candidate.provenance.extraction_method += ';design-repair';
        candidate.provenance.source_revision = `revision-${revision}`;
        candidate.provenance.observed_at = original.startedAt;
      };
      if (originalCu && cuCandidate && changeUnitId) {
        bindPublishedCu(cuCandidate);
        const currentCu = loadCanonicalChangeUnit(projectRoot, blueprintId, changeUnitId);
        const pointerOnly = changeUnitPublicationContent(asChangeUnitArtifact(currentCu.changeUnit)) === changeUnitPublicationContent(cuCandidate);
        const cuAlreadyPublished = alreadyPublished && canon(asChangeUnitArtifact(currentCu.changeUnit)) === canon({ ...cuCandidate, revision: currentCu.changeUnit.revision });
        const mapping = batchCandidates.find(row => row.artifact.change_unit_id === changeUnitId)?.construction_mapping;
        bindMapping(mapping);
        if ((cuAlreadyPublished || pointerOnly) && !mapping) unchanged.push(changeUnitId);
        else {
          const unchangedContent = cuAlreadyPublished || pointerOnly;
          const actual = unchangedContent ? structuredClone(asChangeUnitArtifact(currentCu.changeUnit)) : cuCandidate;
          if (unchangedContent) bindPublishedPointers(actual);
          revisions.push({ expectedRef: createChangeUnitRef(unchangedContent ? currentCu : originalCu), candidate: {
            providerId: unchangedContent ? actual.provenance.extraction_method : 'design-repair', artifact: actual, ...(mapping ? { construction_mapping: mapping } : {}) } });
        }
      }
      for (const candidate of batchCandidates) {
        if (candidate.artifact.change_unit_id === changeUnitId) continue;
        bindPublishedCu(candidate.artifact);
        bindMapping(candidate.construction_mapping);
        if (pendingIds.has(candidate.artifact.change_unit_id)) continue;
        const current = loadCanonicalChangeUnit(projectRoot, blueprintId, candidate.artifact.change_unit_id);
        if (changeUnitPublicationContent(asChangeUnitArtifact(current.changeUnit)) === changeUnitPublicationContent(candidate.artifact)) {
          if (!candidate.construction_mapping) { unchanged.push(candidate.artifact.change_unit_id); continue; }
          candidate.artifact = structuredClone(asChangeUnitArtifact(current.changeUnit));
          bindPublishedPointers(candidate.artifact);
          candidate.providerId = candidate.artifact.provenance.extraction_method;
        }
        const relative = path.relative(projectRoot, current.canonicalPath).replace(/\\/g, '/');
        const observed = authorInputPreimage?.entries.find(entry => entry.path === relative && entry.kind === 'file');
        if (!observed || observed.sha256 !== sha256Hex(current.bytes)) throw new Error(`同批消费者 ${candidate.artifact.change_unit_id} 的canonical输入不再匹配本次设计调用前像，保留候选后按原责任重核。`);
        revisions.push({ expectedRef: createChangeUnitRef(current), candidate });
      }
      const pending = batchCandidates.filter(candidate => pendingIds.has(candidate.artifact.change_unit_id));
      let candidateRemainder: string | undefined;
      if (pending.length) {
        const existing = enumerateCanonicalChangeUnits(projectRoot, blueprintId);
        const alreadyAccepted = pending.every(candidate => existing.some(unit => canon(asChangeUnitArtifact(unit.changeUnit)) === canon(candidate.artifact)));
        if (!alreadyAccepted) {
          if (!pendingCandidatesFile || !fs.existsSync(pendingCandidatesFile)
            || !fs.readFileSync(pendingCandidatesFile).equals(Buffer.from(original.pendingCandidates!, 'base64'))) throw new Error('待接受候选已变化；保留当前候选，由原责任方重核，不用旧事务覆盖。');
          try {
            assertPendingCandidateAcceptanceReferences(baseDoc, publishedBlueprint.blueprint, pendingCandidates, pending);
            acceptChangeUnitDecomposition(projectRoot, blueprintId, pending, locks);
          }
          catch (error) {
            if (!(error instanceof ChangeUnitCandidateRejected) || error.designAuthority?.length) throw error;
            // Original bytes stay in the transaction archive; only the original pending input receives current machine bindings.
            if (!fs.existsSync(pendingCandidatesFile)
              || !fs.readFileSync(pendingCandidatesFile).equals(Buffer.from(original.pendingCandidates!, 'base64'))) throw error;
            const rebound = `${pendingCandidatesFile}.rebind-${process.pid}`;
            try {
              fs.writeFileSync(rebound, JSON.stringify(pending, null, 2) + '\n', { flag: 'wx' });
              fs.renameSync(rebound, pendingCandidatesFile);
            } finally { if (fs.existsSync(rebound)) fs.unlinkSync(rebound); }
            candidateRemainder = `蓝图责任已修复；保留原候选交既有decompose处理当前仍有效的候选问题：${error.message}`;
          }
        }
        if (!candidateRemainder && pendingCandidatesFile && fs.existsSync(pendingCandidatesFile)
          && fs.readFileSync(pendingCandidatesFile).equals(Buffer.from(original.pendingCandidates!, 'base64'))) fs.unlinkSync(pendingCandidatesFile);
      }
      if (revisions.length || unchanged.length) {
        const revised = revisions.length ? reviseChangeUnitContent(projectRoot, blueprintId, revisions, {
          heldBlueprintLocks: locks, heldFeatureLocks: input.heldFeatureLock ? [input.heldFeatureLock] : [],
          ...(input.designTarget && (!changeUnitId || deriveChangeUnitFeatureId(blueprintId, changeUnitId) !== input.feature) ? {} : { activeRun: { feature: input.feature, runId: input.runId } }),
        }) : { revised: [], unchanged: [], busy: undefined };
        if (revised.busy) throw new Error(revised.busy);
        reconciled = revised.revised.length > 0 || revised.unchanged.length > 0 || unchanged.length > 0;
        Object.assign(evidence, { revised_change_units: revised.revised.map(row => row.changeUnit.change_unit_id), architecture_changed: architectureChanged });
      }
      const result = reconcileHeldBlueprintRefs(projectRoot, blueprintId, locks);
      reviewDocument = result.reviewDocument;
      const submitted = new Set([...(changeUnitId ? [changeUnitId] : []), ...batchCandidates.map(row => row.artifact.change_unit_id)]);
      const own = result.skipped.find(item => submitted.has(item.change_unit_id));
      reconciled = !result.busy && !own && (!changeUnitId || reconciled || result.bumped.some(item => item.change_unit_id === changeUnitId));
      reconcileNote = result.busy ?? (own ? `本 CU 被调和器跳过：${own.reasons.join('；')}` : reconciled ? '设计发布已交原调和器；各CU的真实差异由P1/P2重评' : '本 CU 未被升版');
      if (candidateRemainder) reconcileNote += `；${candidateRemainder}`;
      const revisedIds = asStrings(evidence.revised_change_units);
      const rebound = new Set([...revisedIds,
        ...result.bumped.map(row => row.change_unit_id)]);
      const reboundChangeUnits = [...rebound].flatMap(id => {
        const before = unitBefore.get(id);
        if (!before) return [];
        return [{
          change_unit_id: id, before_sha256: before,
          after_sha256: sha256Hex(loadCanonicalChangeUnit(projectRoot, blueprintId, id).bytes),
        }];
      });
      Object.assign(evidence, { bumped: result.bumped, skipped: result.skipped, rebound_change_units: reboundChangeUnits });
    } catch (error) {
      reconciled = false;
      reconcileNote = `调和失败：${(error as Error).message}`;
    }
    reviewDocument = summarizeBlueprintReviewResults(reviewDocument, materializeBlueprintReview(projectRoot, blueprintId));
    const audit = (outcome: string): void => {
      if (!input.requirement) return;
      try {
      const ledger = headlessLedgerPath(projectRoot, input.feature, input.phase);
      fs.mkdirSync(path.dirname(ledger), { recursive: true });
      fs.appendFileSync(ledger, JSON.stringify({ decision_id: `design-repair-${input.signature}-${revision}`, run_id: input.runId,
        phase: input.phase, gate_id: input.brief.items[0]?.check ?? 'design_authority', class: 'design_repair',
        decision: `依据原无人值守请求修订蓝图rev${revision}、CU ${changeUnitId}；架构变更=${architectureChanged}；${reconcileNote}；${outcome}。决定：${asRecords(asRecord(questioned.decisions_and_gaps)?.decisions).filter(d => d.kind === 'architecture_impact').map(d => `${d.change}:${d.from ?? d.module ?? ''}→${d.to ?? d.to_layer ?? ''}(${d.rationale ?? ''})`).join('；')}`,
        must_review: false, source: 'goal-runner', ts: new Date().toISOString() }) + '\n');
      } catch (error) { evidence.audit_warning = `自动决议审计写入失败：${(error as Error).message}`; }
    };
    release();
    const common = { ...base, stage: 'published', new_revision: revision,
      files: [canonicalRel, ...(reviewDocument?.writtenPaths ?? []).map(file => path.relative(projectRoot, file).replace(/\\/g, '/'))],
      review_projection_stale: reviewDocument?.status === 'failed' || !!reviewDocument?.sourceGaps.length, review_document: reviewDocument, ...evidence };
    if (!reconciled) {
      const reason = `已发布 rev ${revision}、调和未完成：${reconcileNote}`;
      audit(reason);
      input.emit({ ...common, ...evidence, outcome: 'unrecovered', failed_step: 'reconcile', reason });
      return { outcome: 'published', recovered: false, step: 'reconcile', revision, reason };
    }
    // ⑧ 探针：与停放后的探针同一判定，显式传入本次真实阻断。
    const probe = input.recheckReadiness ? input.recheckReadiness(common)
      : input.designTarget && (!changeUnitId || deriveChangeUnitFeatureId(blueprintId, changeUnitId) !== input.feature) ? { ready: false, reason: '原请求须用既有P1/P2 readiness重评；不存在目标CU的root run身份。' }
      : probeDesignAuthorityRecovered(projectRoot, input.feature, input.phase, input.brief.items.map(item => item.check), input.runId);
    if (!probe.ready) {
      const reason = `已发布 rev ${revision}、探针未通过（记未恢复）：${probe.reason ?? ''}`;
      audit(reason);
      input.emit({ ...common, ...evidence, outcome: 'unrecovered', failed_step: 'probe', reason });
      return { outcome: 'published', recovered: false, step: 'probe', revision, reason };
    }
    const reason = `已发布 rev ${revision} 并调和，${probe.reason ?? '探针就绪'}`;
    audit(reason);
    input.emit({ ...common, ...evidence, outcome: 'recovered', reason });
    return { outcome: 'published', recovered: true, revision, reason };
  } catch (error) {
    if (error instanceof AttemptWaiting) {
      release();
      return { outcome: 'waiting', step: error.step, reason: error.message };
    }
    if (!published) {
      try { restoreUnpublishedArchitecture?.(); }
      catch (restoreError) { evidence.restore_warning = `未发布的架构恢复失败：${(restoreError as Error).message}`; }
    }
    const failure = error instanceof AttemptFailure ? error : new AttemptFailure(published ? 'post_publish' : 'runtime', (error as Error).message);
    if (published) {
      release();
      // 发布之后的意外：不回滚、不落入草稿失败分支。
      const reason = `已发布 rev ${published.revision}、之后失败：${failure.message}`;
      input.emit({ ...base, stage: 'published', new_revision: published.revision,
        files: [canonicalRel, ...(reviewDocument?.writtenPaths ?? []).map(file => path.relative(projectRoot, file).replace(/\\/g, '/'))],
        review_document: reviewDocument, review_projection_stale: !reviewDocument || reviewDocument.status === 'failed' || !!reviewDocument.sourceGaps.length,
        outcome: 'unrecovered', failed_step: failure.step, reason, ...evidence });
      return { outcome: 'published', recovered: false, step: failure.step, revision: published.revision, reason };
    }
    if (failure.violation?.recheckCurrentInputs) {
      release();
      return { outcome: 'violation', step: failure.step as DesignRepairPurpose, reason: failure.message, ...failure.violation };
    }
    const files = failure.violation?.changes.slice(0, 50).map(change => ({ path: change.path, how: change.how, pre_sha256: change.preSha256, post_sha256: change.postSha256 }));
    try {
      input.emit({ ...base, stage: 'failed', failed_step: failure.step, reason: failure.message, ...(files?.length ? { files } : {}), ...evidence });
    } finally { release(); }
    if (failure.containmentUnresolved) return { outcome: 'containment_unresolved', step: failure.step as DesignRepairPurpose, reason: failure.message };
    if (failure.violation) return { outcome: 'violation', step: failure.step as DesignRepairPurpose, reason: failure.message, ...failure.violation };
    return { outcome: 'failed', step: failure.step, reason: failure.message };
  }
}
