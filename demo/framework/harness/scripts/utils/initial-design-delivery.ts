import * as fs from 'fs';
import { rebindTaskModel, freezeModelPin } from './adapter-model';
import * as path from 'path';
import * as YAML from 'yaml';
import { createHash, randomUUID } from 'crypto';
import { sha256File, stableStringify } from './evidence-bytes';
import { asRecord, asRecords, ComponentBlueprintResolutionError, blueprintAuthorContent, renderBlueprintFieldResponsibilities, type BlueprintRecord, type BlueprintIssue } from './component-blueprint-model';
import { loadFrameworkConfig, relFeaturesDir, featureFilePath, featurePhaseReportsDir } from '../../config';
import { resolveWorkflowSpec } from '../../workflow-loader';
import { featurePhasesFromWorkflow } from './phase-transition-policy';
import { completedDesignRunEnd, prepareDesignRequest, readDesignGoalOrigin, type PreparedDesignRequest } from './automatic-request';
import { compactPublicationBound, readPublicationCompletion } from './design-publication';
import { nativeFixedScale, readRequestIntake, type RequestIntake } from './request-intake';
import { describePhaseWriteConflicts, hasConfirmedPhaseWriteViolation, hasSignedPhaseInputDrift, readPhaseRecoveryFile, unresolvedPhaseWrites } from './phase-write-boundary';
import { blueprintReviewPath, inspectBlueprintReview, materializeBlueprintReview } from './blueprint-review-materialization';
import { realProjectPath } from './project-relative-path';
import { namedStepReportDir } from './standalone-report-dir';
import { buildInitialDesignGoalManifest, isInitialDesignManifest, isRepeatedRequirement, deriveSuccessorRequirement,
  loadGoalRunManifestFromRun, type GoalManifest, type InitialDesignGoalManifest, type GoalBudget,
  type UnattendedContract, type AdapterModelPin, type RunAdapterProvenance } from './goal-manifest';
import { assertGoalRunAttachable, createGoalRun, decideRunContinuation, buildSupersedeAuditEvent, type RunContinuationDecision } from './goal-run-creation';
import { ensureRunControl } from './goal-run-control';
import { FEATURE_LOCK_NAME, readLockRecord, isLockStale, tryAcquireLock, releaseLock } from './goal-run-lock';
import { componentBlueprintPath, loadCanonicalBlueprint } from './component-blueprint-path';
import { requestContentMergeIssues, validateComponentBlueprint } from './component-blueprint-validator';
import { enumerateCanonicalChangeUnits, asChangeUnitArtifact, deriveChangeUnitFeatureId, changeUnitPath } from './change-unit-path';
import { blueprintDeclaredAcceptanceIssues, diagnoseBlueprintSkillAuthority, diagnoseDesignAuthority } from './blueprint-skill-projection';
import { resolveProbeFrameworkRoot } from '../../repo-layout';
import { deriveChangeUnitReadySet, type ChangeUnitReadySet } from './change-unit-ready-set';
import { readChangeUnitDesignOwnership } from './change-unit-design-gate';
import { deriveChangeUnitProgressionDecision, inspectActiveChangeUnitRuns } from './change-unit-progress-loop';
import { profileHasDesignLens } from './blueprint-provider-boundary';
import { filterAuthoritativeEvents, loadAuthoritativeEvents, loadEventsJsonlStrict, resolveEffectiveRunEnd, type GoalRunEvent } from './goal-runner-phase';
import { acceptedSessionReport, handbackInvocationCompleted, readExecutionRequestOriginal, readHandoffMaterial, readSessionExecution, sessionReportInputPath, type SessionExecutionReport } from './session-execution-handoff';
import { findUnclosedGuardianBounds, unclosedAgentInvokeCount } from './goal-containment-reconcile';
import { currentDesignPublication, deliveryDesignHalt, readChildDesignRepairResults, readOriginalDeliveryActivity, readOriginalDeliveryRuns, resolveOriginalDeliveryExecution, currentOriginalDelivery, type DeliveryRunFacts } from './delivery-origin';
import { attachedQuestioningBlockers, independentQuestioningBlockers, questioningValidationIssues, questioningOriginalRef, publishedQuestioningRef, type QuestioningOriginalRef } from './blueprint-questioning';
import { extractProviderFinalText } from './codex-terminal-events';
import { invocationCompleted } from './invocation-completion';
import { assessDesignQuestioning, renderDesignAuthorityBoundary, writeBackAdmission, refreshBlueprintFingerprints, latestUsableDesignQuestioning, publishedDesignQuestioning, publishBlueprintQuestioning } from './design-repair-unattended';
import { prepareBlueprintDesignDraft, prepareBlueprintSourceItems } from './blueprint-discovery';
import { readCurrentDispositionInput } from './current-disposition-input';
import { currentReadySetForProjection, readWorkUnitCompletion, readWorkUnitExpectations, readWorkUnitOwnedRuns, type WorkUnitCompletion } from './work-unit-completion';
import type { IndependentDesignComparison } from './independent-request-observations';
import { isBlockingCheck, isRequiredCheckGap, resolveCurrentDisposition, type CurrentDisposition, type CurrentDispositionProblem } from './check-disposition';
import { resolveBlockerActionability } from './goal-failure-classifier';
import type { CheckResult } from './types';
import type { WorkUnitToolObservation } from './work-unit-tools';
import { loadCanonicalComponentClosure } from './component-closure-path';
import { validateComponentClosure } from './component-closure-validator';
import { prepareDesignExtensions, renderDesignExtensionPreparation } from './design-extension-preparation';
import { ChangeUnitCandidateRejected } from './change-unit-provider-boundary';
import { constructionWriteChain } from './design-questioning-construction';
import { blueprintIdentityIssues } from './blueprint-addressing';

export function initialDesignRevisionBound(projectRoot: string, blueprintId: string, revision: unknown,
  units = enumerateCanonicalChangeUnits(projectRoot, blueprintId)): boolean {
  return revision !== undefined && units.some(unit => asRecord(unit.changeUnit.component_blueprint_ref)?.revision === revision);
}

/** The caller places this existing writer outside the native invocation's attribution window. */
export function prepareInitialDesignDraft(input: {
  projectRoot: string; blueprintId: string; sourceRefs: readonly string[]; observedAt: string; sourceRef?: string;
  requestSourceItems?: PreparedDesignRequest['currentScopeItems'];
  replacedSourceItems?: PreparedDesignRequest['replacedSourceItems'];
  beforeBlueprint?: string;
  architecture?: import('../../config').ArchitectureDsl | null;
}): { blueprintPath: string; blueprint?: BlueprintRecord; written: boolean } {
  const blueprintPath = componentBlueprintPath(input.projectRoot, input.blueprintId);
  const before = fs.existsSync(blueprintPath) ? fs.readFileSync(blueprintPath, 'utf8') : '';
  let original: BlueprintRecord | undefined;
  if (before) {
    try { original = asRecord(YAML.parse(before)); } catch { return { blueprintPath, written: false }; }
    if (!original) return { blueprintPath, written: false };
  }
  let earlier = original;
  if (input.beforeBlueprint !== undefined) {
    try { earlier = asRecord(YAML.parse(input.beforeBlueprint)); } catch { earlier = undefined; }
  }
  if ([original?.revision, earlier?.revision].some(revision => revision !== undefined
    && initialDesignRevisionBound(input.projectRoot, input.blueprintId, revision))) return { blueprintPath, blueprint: original, written: false };
  const declaredScope = asRecords(asRecord(asRecord(original?.discovery)?.inputs)?.current_scope_items);
  const blueprint = prepareBlueprintDesignDraft(original, { blueprintId: input.blueprintId,
    sourceRef: input.sourceRef ?? input.sourceRefs[0], observedAt: input.observedAt,
    // Existing scope items are authored business coverage. A run's request is context, not another requirement item.
    currentScopeItems: input.requestSourceItems ?? (declaredScope.length ? [] : prepareBlueprintSourceItems(input.projectRoot, input.sourceRefs, input.observedAt)),
    preserveScopeItems: input.requestSourceItems !== undefined, replacedScopeItems: input.replacedSourceItems });
  if (input.beforeBlueprint !== undefined) {
    if (earlier?.blueprint_id === input.blueprintId) {
      for (const key of ['component_id', 'blueprint_id', 'revision']) if (earlier[key] !== undefined) blueprint[key] = earlier[key];
    }
  }
  const review = asRecord(blueprint.review_summary);
  if (review) delete review.questioning;
  refreshBlueprintFingerprints(blueprint);
  writeBackAdmission(blueprint, { projectRoot: input.projectRoot, canonicalPath: blueprintPath, architecture: input.architecture });
  if (original && stableStringify(original) === stableStringify(blueprint)) return { blueprintPath, blueprint, written: false };
  const text = YAML.stringify(blueprint);
  if (text === before) return { blueprintPath, blueprint, written: false };
  fs.mkdirSync(path.dirname(blueprintPath), { recursive: true });
  fs.writeFileSync(blueprintPath, text);
  return { blueprintPath, blueprint, written: true };
}

export interface InitialDesignRunInput {
  sourceRequestFile?: string;
  projectRoot: string; frameworkRoot: string; feature: string; adapter: string; requirement: string;
  sessionRef?: string;
  requirementSourceFiles?: string[]; runId?: string; adapterSource?: RunAdapterProvenance;
  userDeadlineAt?: string;
  supersede?: string[];
  requestedResults?: string[]; requestedPhases?: string[]; startPhase?: string; endPhase?: string;
  verifyBuiltCandidateWithInstall?: true;
  budget?: GoalBudget; unattended?: UnattendedContract; adapterModelPin?: AdapterModelPin; modelOverride?: boolean;
  dependencyPolicy?: GoalManifest['dependency_policy']; minimumAssurance?: GoalManifest['minimum_assurance'];
  preAuthorizedMutations?: GoalManifest['pre_authorized_mutations'];
}

/** Definitions name available checks; work authorization comes from the original request and canonical unit. */
export function initialDesignPhasePolicy(projectRoot: string, frameworkRoot: string, manifest: InitialDesignGoalManifest): { domain: string[]; explicit: string[] } {
  const explicit = [...manifest.initial_design.requested_phases];
  const domain = featurePhasesFromWorkflow(resolveWorkflowSpec(projectRoot, { frameworkRoot }));
  const outside = explicit.filter(phase => !domain.includes(phase as typeof domain[number]));
  if (outside.length) throw new Error(`[initial-design] explicit actions outside request domain: ${outside.join(', ')}`);
  return { domain, explicit };
}

export function initialDesignVerificationOnly(manifest: InitialDesignGoalManifest): boolean {
  const phases = manifest.initial_design.requested_phases;
  return phases.length > 0 && phases.every(phase => ['review', 'ut', 'testing'].includes(phase));
}

export function assertOriginalDeliveryEndpoint(manifest: InitialDesignGoalManifest, verificationPhases: readonly string[], verifyBuilt?: true,
  managedExecutionOnly?: true): void {
  const original = initialDesignVerificationOnly(manifest) ? [...new Set(manifest.initial_design.requested_phases)].sort() : [];
  const requested = [...new Set(verificationPhases)].sort();
  if (JSON.stringify(requested) !== JSON.stringify(original) || verifyBuilt && !manifest.initial_design.verify_built_candidate_with_install) {
    throw new Error('当前目标已有不同交付终点或核验范围。请明确更正该请求，或使用新的请求身份。');
  }
  if (managedExecutionOnly && !manifest.unattended?.managed_execution_only) {
    throw new Error('当前目标的原请求未限定受管执行。请明确更正该请求，或使用新的请求身份。');
  }
}

/** A comes from the same candidate that the strict birth parser consumes, never from a derived chain. */
export function initialDesignScopeActionIssues(projectRoot: string, feature: string, policy: ReturnType<typeof initialDesignPhasePolicy>): string[] {
  const input = asRecord(YAML.parse(fs.readFileSync(featureFilePath(projectRoot, feature, 'feature.yaml'), 'utf8')));
  const actions = asRecord(asRecord(input?.execution_scope)?.request)?.requested_phases;
  if (!Array.isArray(actions) || actions.some(phase => typeof phase !== 'string')) return ['scope候选缺少明确动作A，请用原prepare-scope命令整份重生成。'];
  const missing = policy.explicit.filter(phase => !actions.includes(phase));
  const outside = actions.filter(phase => !policy.domain.includes(phase));
  return [...(missing.length ? [`scope动作A漏掉原请求明确动作E：${missing.join(', ')}；不得通过新出生取消原请求。`] : []),
    ...(outside.length ? [`scope动作A越出原请求域D：${outside.join(', ')}。`] : [])];
}

export class InitialDesignBirthBusy extends Error {
  constructor() { super('[initial-design] 原请求正在创建；等待真实出生后接回同一 run。'); }
}

export function assertNewCompactRequestBlueprint(input: { projectRoot: string; frameworkRoot: string; feature: string;
  sessionRef?: string; intake?: RequestIntake }): void {
  let intake = input.intake;
  if (!intake && input.sessionRef) try { intake = readRequestIntake(input); }
  catch { /* The ordinary source preparation path still owns unresolved intake. */ }
  if (intake?.policy.blueprint !== 'compact' || intake.control.exempt) return;
  const { assertNewCompactBlueprintName } = require('../check-component-blueprint') as typeof import('../check-component-blueprint');
  assertNewCompactBlueprintName(input.projectRoot, input.feature);
}

/** An already created successor can present the same new-cycle conflict at its original entry. */
export function assertExistingCompactRequestBlueprint(projectRoot: string, frameworkRoot: string, manifest: InitialDesignGoalManifest,
  prepared?: PreparedDesignRequest): void {
  if (!manifest.successor_of || initialDesignVerificationOnly(manifest)) return;
  const events = loadAuthoritativeEvents(path.resolve(projectRoot, manifest.report_dir, 'events.jsonl'));
  if (!events.some(event => event.type === 'supersede' && 'delivery_cycle_boundary' in event && event.delivery_cycle_boundary === manifest.successor_of)) return;
  const source = prepared ?? readInitialDesignSource(projectRoot, frameworkRoot, manifest);
  if (source?.intake && !source.originGap) assertNewCompactRequestBlueprint({ projectRoot, frameworkRoot, feature: manifest.feature, intake: source.intake });
}

export function findInitialDesignRun(input: Pick<InitialDesignRunInput, 'projectRoot' | 'feature'> & { requirement?: string; runId?: string },
  birthOwnerId?: string): InitialDesignGoalManifest | null {
  const directory = path.join(input.projectRoot, relFeaturesDir(input.projectRoot), input.feature, 'goal-runs');
  const assertReadable = (): void => {
    const lock = readLockRecord(path.join(directory, FEATURE_LOCK_NAME));
    if (lock && !lock.run_id && lock.ownerId !== birthOwnerId && !isLockStale(lock)) throw new InitialDesignBirthBusy();
  };
  const lookup = (): InitialDesignGoalManifest | null => {
    const ids = input.runId ? [input.runId] : fs.existsSync(directory)
      ? fs.readdirSync(directory, { withFileTypes: true }).filter(item => item.isDirectory() && !item.name.startsWith('.')).map(item => item.name).sort().reverse() : [];
    for (const id of ids) {
      const file = path.join(directory, id, 'manifest.json');
      if (!fs.existsSync(file)) continue;
      const raw: unknown = JSON.parse(fs.readFileSync(file, 'utf8'));
      if (!raw || typeof raw !== 'object' || !('initial_design' in raw)) continue;
      const loaded = loadGoalRunManifestFromRun(input.projectRoot, id, { feature: input.feature });
      if (!isInitialDesignManifest(loaded)) continue;
      const manifest = currentOriginalDelivery(input.projectRoot, loaded);
      if (input.requirement && !isRepeatedRequirement(manifest.requirement, input.requirement)) {
        if (input.runId) throw new Error('[initial-design] request differs from the bound original requirement');
        continue;
      }
      assertGoalRunAttachable(input.projectRoot, manifest);
      return manifest;
    }
    return null;
  };
  assertReadable();
  let manifest: InitialDesignGoalManifest | null;
  try { manifest = lookup(); }
  catch {
    // A publisher can finish between the two reads of manifest and run_created.
    assertReadable();
    manifest = lookup();
  }
  assertReadable();
  return manifest;
}

export function prepareInitialDesignRun(input: InitialDesignRunInput): { manifest: InitialDesignGoalManifest; manifestPath: string; runDir: string; created: boolean; continuation?: RunContinuationDecision } {
  let intake: RequestIntake | undefined;
  if (input.sourceRequestFile) {
    const original = prepareDesignRequest({ ...input, blueprintId: input.feature, requestFile: input.sourceRequestFile, readonly: true });
    if (!original.intake || original.originGap) {
      throw new Error(original.originGap ?? '设计缺少已受理的原用户请求');
    }
    intake = original.intake;
    input = { ...input, requirement: input.requirement.trim() ? input.requirement : original.intake.user.text,
      userDeadlineAt: original.userDeadlineAt };
    if (original.externalSource) {
      const acceptedUserText = (original.intake.user_messages ?? [original.intake.user]).map(user => user.text);
      const results = input.requestedResults?.filter(result => acceptedUserText.some(text => text.includes(result)));
      input = { ...input, requirement: original.intake.user.text, requestedResults: results?.length ? results : undefined };
    }
  }
  if (!input.requirement.trim()) throw new Error('[initial-design] original requirement is required before managing a new design');
  const prior = findInitialDesignRun({ ...input, ...(input.supersede?.length ? { runId: undefined } : {}) });
  const previous = prior ?? findInitialDesignRun({ projectRoot: input.projectRoot, feature: input.feature });
  let targets = [...new Set((input.supersede ?? []).map(id => id.trim()).filter(Boolean))];
  if (targets.length) {
    if (targets.length !== 1) throw new Error('[initial-design] --supersede must identify one original request run');
    const target = loadGoalRunManifestFromRun(input.projectRoot, targets[0], { feature: input.feature });
    if (!isInitialDesignManifest(target) || currentOriginalDelivery(input.projectRoot, target).run_id !== previous?.run_id) {
      throw new Error('[initial-design] --supersede is outside the current original request');
    }
  }
  const rejoin = prior && targets[0] !== prior.run_id ? rebindTaskModel(prior, input.adapterModelPin, input.projectRoot, input.modelOverride === true) : prior;
  if (rejoin && targets[0] !== rejoin.run_id) {
    if (rejoin.adapter !== input.adapter) throw new Error('[initial-design] adapter differs from the bound original request');
    const runDir = path.resolve(input.projectRoot, rejoin.report_dir);
    return { manifest: rejoin, manifestPath: path.join(runDir, 'manifest.json'), runDir, created: false };
  }
  if (!prior && targets.length && targets[0] !== previous?.run_id) targets = [];
  const continuation = previous ? decideRunContinuation({ projectRoot: input.projectRoot, frameworkRoot: input.frameworkRoot, feature: input.feature,
    call: { requirement: input.requirement, requirementSourceFiles: input.requirementSourceFiles, supersede: targets } }) : undefined;
  if (continuation?.kind === 'hold') throw new Error(`[initial-design] ${continuation.guidance}`);
  const source = continuation?.kind === 'successor'
    ? loadGoalRunManifestFromRun(input.projectRoot, continuation.source, { feature: input.feature }) : previous;
  if (source && !isInitialDesignManifest(source)) throw new Error('[initial-design] original request continuation source is a construction run');
  input = { ...input, adapterModelPin: freezeModelPin(input.adapterModelPin?.source === 'frontend' && source?.adapter === input.adapter && source.adapter_model_pin
    ? source.adapter_model_pin : input.adapterModelPin, input.projectRoot) };
  const newCycle = !!source && !!completedDesignRunEnd(loadAuthoritativeEvents(path.resolve(input.projectRoot, source.report_dir, 'events.jsonl')));
  if (source && !newCycle && source.adapter !== input.adapter) throw new Error('[initial-design] 未完成原请求更正须保留原adapter合同；先通过既有入口处理明确的adapter变更。');
  const inheritedRuns = source && !newCycle ? readOriginalDeliveryRuns(input.projectRoot, source) : undefined;
  if (source && !newCycle && inheritedRuns) {
    const live = inheritedRuns.find(run => { const lock = readLockRecord(path.resolve(input.projectRoot, run.manifest.report_dir, '.runner.lock'));
      return lock && !isLockStale(lock); });
    if (live) throw new Error(`[initial-design] 原请求仍有实际执行进程：${live.manifest.feature}/${live.manifest.run_id}；本次更正不并行出生第二作者，原进程停止或完成后重发本次输入。`);
    const execution = resolveOriginalDeliveryExecution(input.projectRoot, source, inheritedRuns);
    if (execution.request && !acceptedSessionReport(execution.runDir, execution.request)) {
      const quote = (value: string) => `'${value.replace(/'/g, "''")}'`;
      throw new Error(`[initial-design] 原请求仍有尚未报告的签发窗口；本次更正尚未出生，不继续已被替换的旧工作。请只报告旧调用实际已发生的结果或真实等待原因，再重发本次更正；原SHA/deadline/预算保持不变。\n`
        + `npx ts-node ${quote(path.join(input.frameworkRoot, 'harness/scripts/goal-mode-entry.ts'))} --project-root ${quote(input.projectRoot)} --framework-root ${quote(input.frameworkRoot)} --feature ${quote(source.feature)} --run-id ${quote(source.run_id)} --adapter ${quote(source.adapter ?? input.adapter)} --run-mode attended --request ${quote(path.resolve(execution.runDir, execution.request.reference.path))} --report-result ${quote('@' + sessionReportInputPath(execution.runDir, execution.request))}`);
    }
  }
  const effectiveInput = source && !newCycle ? { ...source, ...input,
    requirement: deriveSuccessorRequirement(source.requirement, input.requirement) ?? input.requirement,
    requirementSourceFiles: [...new Set([...(source.requirement_source_files ?? []), ...(input.requirementSourceFiles ?? [])])],
    userDeadlineAt: source.user_deadline_at ?? input.userDeadlineAt,
    requestedPhases: input.requestedPhases ?? source.initial_design.requested_phases,
    startPhase: input.startPhase ?? source.start_phase, endPhase: input.endPhase ?? source.end_phase,
    requestedResults: input.requestedResults ?? (isRepeatedRequirement(source.requirement, input.requirement)
      ? source.initial_design.requested_results : [...new Set([...source.initial_design.requested_results, input.requirement])]),
    unattended: source.unattended?.managed_execution_only ? { ...input.unattended ?? source.unattended, managed_execution_only: true as const }
      : input.unattended ?? source.unattended,
    adapterModelPin: input.adapterModelPin ?? (source.adapter === input.adapter ? source.adapter_model_pin : undefined),
    dependencyPolicy: input.dependencyPolicy ?? source.dependency_policy, minimumAssurance: input.minimumAssurance ?? source.minimum_assurance,
    preAuthorizedMutations: input.preAuthorizedMutations ?? source.pre_authorized_mutations } : input;
  const workflow = featurePhasesFromWorkflow(resolveWorkflowSpec(input.projectRoot, { frameworkRoot: input.frameworkRoot }));
  input = effectiveInput;
  const manifest = buildInitialDesignGoalManifest({ feature: input.feature, run_id: input.runId, requirement: input.requirement,
    ...(input.userDeadlineAt ? { user_deadline_at: input.userDeadlineAt } : {}),
    ...(source ? { successor_of: source.run_id } : {}),
    ...(input.requirementSourceFiles?.length ? { requirement_source_files: input.requirementSourceFiles } : {}),
    adapter: input.adapter, ...(input.adapterSource ? { adapter_provenance: input.adapterSource } : {}),
    start_phase: input.startPhase ?? workflow[0], end_phase: input.endPhase ?? workflow.at(-1),
    initial_design: { completion_target: 'feature', requested_results: input.requestedResults ?? [input.requirement], requested_phases: input.requestedPhases ?? [],
      ...(input.sourceRequestFile ? { request_file: input.sourceRequestFile } : {}),
      ...(input.verifyBuiltCandidateWithInstall ? { verify_built_candidate_with_install: true } : {}) },
    unattended: input.unattended ?? { write_mode: 'full-access', approval_mode: 'never' },
    ...(input.adapterModelPin ? { adapter_model_pin: input.adapterModelPin } : {}),
    ...(input.dependencyPolicy ? { dependency_policy: input.dependencyPolicy } : {}),
    ...(input.minimumAssurance ? { minimum_assurance: input.minimumAssurance } : {}),
    ...(input.preAuthorizedMutations ? { pre_authorized_mutations: input.preAuthorizedMutations } : {}),
  }, { projectRoot: input.projectRoot, featuresDir: relFeaturesDir(input.projectRoot) });
  initialDesignPhasePolicy(input.projectRoot, input.frameworkRoot, manifest);
  if (newCycle && !initialDesignVerificationOnly(manifest)) assertNewCompactRequestBlueprint({ ...input, intake });
  if (source) manifest.successor_of = source.run_id;
  const lockPath = featureFilePath(input.projectRoot, input.feature, path.join('goal-runs', FEATURE_LOCK_NAME));
  const birthLock = previous ? null : tryAcquireLock(lockPath, { run_mode: 'authoritative' });
  if (!previous && !birthLock) throw new InitialDesignBirthBusy();
  try {
    if (birthLock && findInitialDesignRun({ projectRoot: input.projectRoot, feature: input.feature }, birthLock.ownerId)) throw new InitialDesignBirthBusy();
    const born = createGoalRun({ projectRoot: input.projectRoot, manifest, chain: [], ...(continuation ? { continuation } : {}) });
    const runDir = path.resolve(input.projectRoot, manifest.report_dir);
    if (source) fs.appendFileSync(born.eventsPath, JSON.stringify({ ...buildSupersedeAuditEvent({ targetRunId: source.run_id, supersedingRunId: manifest.run_id,
      ...(newCycle ? { deliveryCycleBoundary: source.run_id } : {}) }), ts: new Date().toISOString(), run_id: manifest.run_id }) + '\n');
    ensureRunControl(runDir, manifest.run_id);
    if (input.sessionRef) prepareDesignRequest({ ...initialDesignRequestOptions(input.projectRoot, input.frameworkRoot, manifest), sessionRef: input.sessionRef });
    return { manifest, manifestPath: born.manifestPath, runDir, created: true, continuation };
  } finally { if (birthLock) releaseLock(lockPath, birthLock.ownerId); }
}

export interface InitialDesignObservation {
  kind: 'author' | 'questioning' | 'decompose' | 'scope' | 'construction';
  blueprintPath: string; candidatesPath: string; issues: string[];
  blueprintIssues?: readonly BlueprintIssue[];
  disposition?: CurrentDisposition;
  progression?: ReturnType<typeof deriveChangeUnitProgressionDecision>;
  scope?: { feature: string; candidatePath: string; command: string };
  candidateRejection?: { code: string; detail: string };
  questioning?: InitialDesignQuestioning;
  designRepair?: { feature: string; brief: import('./design-repair-unattended').DesignRepairBriefLike };
  request?: { frame: 'trivial' | 'small' | 'medium' | 'single'; prepared: PreparedDesignRequest; implementation?: boolean };
}

type QuestioningHistory = ReturnType<typeof latestUsableDesignQuestioning>;

export interface InitialDesignQuestioning {
  original: QuestioningHistory['original'];
  previous: QuestioningHistory['result'];
  questioningResult: QuestioningHistory['result'];
  questioningReference?: QuestioningOriginalRef;
  questioningCurrent: boolean;
  selectedScopes?: string[];
  affectedDependencies: ReturnType<typeof assessDesignQuestioning>['affectedDependencies'];
  validationIssues: ReturnType<typeof questioningValidationIssues>;
  unavailable: boolean;
}

/** The current decision and the next signed request use the same verified original and scope comparison. */
export function readInitialDesignQuestioning(projectRoot: string, manifest: InitialDesignGoalManifest,
  blueprintPath: string, blueprint: BlueprintRecord, runs: readonly DeliveryRunFacts[] = readOriginalDeliveryRuns(projectRoot, manifest)): InitialDesignQuestioning {
  let unavailable = false;
  let usable: (QuestioningHistory & { run: DeliveryRunFacts; publishedRepair?: ReturnType<typeof publishedDesignQuestioning> }) | undefined;
  for (const run of runs.filter(run => isInitialDesignManifest(run.manifest))) {
    const runDir = path.resolve(projectRoot, run.manifest.report_dir);
    const initial = latestUsableDesignQuestioning(runDir, ['initial-design-questioning'], projectRoot, run.events);
    const repair = latestUsableDesignQuestioning(runDir, ['design-repair-questioning'], projectRoot, run.events);
    unavailable ||= initial.unavailable;
    const publishedRepair = repair.result && repair.original
      && !independentQuestioningBlockers(repair.result).length
      ? publishedDesignQuestioning(runDir, run.events, repair.original, blueprintPath, blueprint, projectRoot) : undefined;
    const position = (row: QuestioningHistory) => run.events.findIndex(event => event.type === 'agent_invoke_start' && event.invoke_id === row.original?.invokeId);
    const candidate = publishedRepair && position(repair) > position(initial) ? repair : initial;
    if (candidate.original && candidate.result) {
      usable = { run, ...candidate, publishedRepair };
      break;
    }
  }
  const original = usable?.original ?? null;
  const previous = usable?.result ?? null;
  const before = original?.beforeDocument;
  const denied = !!previous && !!before && attachedQuestioningBlockers(before, previous).length > 0;
  const validationIssues = before && previous ? questioningValidationIssues(before, previous, projectRoot) : [];
  const authorReturned = denied && usable && !initialDesignRevisionBound(projectRoot, manifest.feature, blueprint.revision) && (() => {
    const answer = usable.run.events.find(event => event.type === 'agent_invoke_end' && event.invoke_id === original?.invokeId);
    return runs.some(run => isInitialDesignManifest(run.manifest) && run.events.some(event => event.type === 'agent_invoke_end'
      && event.phase === 'initial-design-author' && String(event.ts) > String(answer?.ts)
      && event.invoke_id && !hasConfirmedPhaseWriteViolation(run.events, event.invoke_id) && !hasSignedPhaseInputDrift(run.events, event.invoke_id)
      && invocationCompleted({ ...event, exitCode: event.exit_code })));
  })();
  const questioningStart = usable?.run.events.find(event => event.type === 'agent_invoke_start' && event.invoke_id === original?.invokeId)?.ts;
  const constructionWrites = !denied && questioningStart && asRecord(asRecord(blueprint.review_summary)?.admission)?.status === 'pass'
    && runs.some(run => !isInitialDesignManifest(run.manifest)) ? constructionWriteChain(runs, questioningStart) : undefined;
  const ambiguous = blueprintIdentityIssues(blueprint).length > 0;
  const assessment = !ambiguous && original && previous ? assessDesignQuestioning({ projectRoot, blueprintPath, blueprint,
    beforeDocument: original.beforeDocument, beforeSnapshot: original.preSnapshot, previous, signedBoundary: original.signedBoundary,
    snapshotOptions: original.snapshotOptions, revisitFindings: !denied, publishedRepair: usable?.publishedRepair, constructionWrites }) : undefined;
  const selectedScopes = assessment?.selectedScopes;
  // A denial is feedback to the author. Ask again once that author has changed its basis.
  const questioningCurrent = !ambiguous && !!previous
    && (denied && !authorReturned || selectedScopes?.length === 0 && (denied || !validationIssues.length));
  const questioningReference = original && questioningCurrent ? questioningOriginalRef(projectRoot, original.source) : undefined;
  return { original, previous, questioningResult: questioningCurrent ? previous : null, questioningReference, questioningCurrent,
    selectedScopes, validationIssues, affectedDependencies: assessment?.affectedDependencies ?? [], unavailable };
}

/** Existing report carrier for this original Goal, independent of later native message ids. */
export function initialDesignRequestOptions(projectRoot: string, frameworkRoot: string, manifest: InitialDesignGoalManifest) {
  const reference = path.relative(projectRoot, path.resolve(projectRoot, manifest.report_dir, 'manifest.json')).replace(/\\/g, '/');
  const reportDir = manifest.initial_design.request_file ? path.posix.dirname(manifest.initial_design.request_file)
    : `doc/reports/request/goal-${createHash('sha256').update(reference).digest('hex').slice(0, 16)}/component-design`;
  return { projectRoot, frameworkRoot, blueprintId: manifest.feature, originRequest: reference, reportDir,
    requestFile: `${reportDir}/request.json` };
}

export function readInitialDesignSource(projectRoot: string, frameworkRoot: string, manifest: InitialDesignGoalManifest): PreparedDesignRequest | undefined {
  const options = initialDesignRequestOptions(projectRoot, frameworkRoot, manifest);
  if (!fs.existsSync(path.resolve(projectRoot, options.requestFile))) return undefined;
  return prepareDesignRequest({ ...options, readonly: true });
}

/** The delivery end seals the request's source boundary. Its current evidence is still checked on every read. */
export function readDeliveredInitialDesign(input: { projectRoot: string; frameworkRoot: string; manifest: InitialDesignGoalManifest; sessionRef?: string }) {
  const { projectRoot, frameworkRoot, manifest, sessionRef } = input;
  const runDir = path.resolve(projectRoot, manifest.report_dir);
  if (!completedDesignRunEnd(loadAuthoritativeEvents(path.join(runDir, 'events.jsonl')))) return;
  const view = projectInitialDesignDelivery(input);
  const detail = [
    deliveredCandidateChanged(runDir, view) && '交付时已通过。之后候选有变化，原结论只适用于交付时的候选。需要重验时，请按新请求处理。',
    view.status !== 'COMPLETED' && view.next_action === 'new_request' && (view.publication?.unlock_condition
      || '交付时的结论和原件仍可查询。当前工程知识依据已变化，需要重验时请按新请求处理。'),
    lateRequestSupplement(projectRoot, frameworkRoot, manifest, sessionRef)
      && '原请求已完成，本次消息未并入。需要更正时，请按新请求处理，只验改动处。',
  ].filter(Boolean).join('\n') || undefined;
  return { view, detail };
}

function deliveredCandidateChanged(runDir: string, view: InitialDesignDeliveryProjection): boolean {
  const current = asRecord(view.current_disposition)?.candidateSha256;
  if (view.status !== 'HALTED' || typeof current !== 'string' || !/^[a-f0-9]{64}$/u.test(current)) return false;
  try {
    // The completed report supplies the earlier candidate for this notice only.
    const report = asRecord(JSON.parse(fs.readFileSync(path.join(runDir, 'goal-report.json'), 'utf8')));
    const delivered = asRecord(report?.current_disposition)?.candidateSha256;
    return report?.kind === view.kind && report.feature === view.feature && report.run_id === view.run_id
      && report.status === 'COMPLETED' && report.complete === true
      && typeof delivered === 'string' && /^[a-f0-9]{64}$/u.test(delivered) && delivered !== current;
  } catch { return false; }
}

function lateRequestSupplement(projectRoot: string, frameworkRoot: string, manifest: InitialDesignGoalManifest, sessionRef?: string): boolean {
  try {
    const intake = readInitialDesignSource(projectRoot, frameworkRoot, manifest)?.intake;
    if (!intake || intake.user_control_verified === false) return false;
    const split = (ref: string) => { const at = ref.lastIndexOf('#'); return at < 0 ? [ref, ''] : [ref.slice(0, at), ref.slice(at + 1)]; };
    const [file] = split(intake.session_ref);
    const [selectedFile, selectedId] = sessionRef ? split(sessionRef) : [file, ''];
    if (path.relative(file, selectedFile) !== '') return false;
    const live = readRequestIntake({ projectRoot, frameworkRoot, previous: intake });
    const admitted = new Set((intake.user_messages ?? [intake.user]).map(user => user.id));
    const latest = (live.user_messages ?? []).filter(user => !admitted.has(user.id) && (!selectedId || user.id === selectedId)).at(-1);
    if (!latest) return false;
    const { isRelatedUserContinuation } = require('./independent-request-observations') as typeof import('./independent-request-observations');
    const { readScopeUserControlSource } = require('./execution-scope') as typeof import('./execution-scope');
    const target = { session_ref: `${file}#${latest.id}`, feature: manifest.feature, run_id: manifest.run_id };
    return isRelatedUserContinuation(live, readScopeUserControlSource(target, { projectRoot, feature: manifest.feature, runId: manifest.run_id }));
  } catch { return false; /* An unreadable or unrelated message cannot change a delivered request. */ }
}

/** An explicit accepted user choice affects only this run's remaining outer work. */
export function readInitialDesignRequest(projectRoot: string, frameworkRoot: string, manifest: InitialDesignGoalManifest): InitialDesignObservation['request'] {
  if (enumerateCanonicalChangeUnits(projectRoot, manifest.feature).length) return undefined;
  const options = initialDesignRequestOptions(projectRoot, frameworkRoot, manifest);
  const origin = readDesignGoalOrigin(projectRoot, options.originRequest);
  const external = readInitialDesignSource(projectRoot, frameworkRoot, manifest);
  const selected = nativeFixedScale([...origin.controls].reverse().find(source => source.fixed)?.fixed) ?? external?.intake?.policy.selected;
  if (selected !== 'small' && selected !== 'trivial') return undefined;
  try {
    const existing = loadCanonicalBlueprint(projectRoot, manifest.feature).blueprint;
    if (asRecord(asRecord(existing.review_summary)?.admission)?.status === 'pass') return undefined;
  } catch { /* Unfinished or absent design is exactly the adjustable outer work. */ }
  return { frame: selected, prepared: external ?? prepareDesignRequest({ ...options, readonly: true }) };
}

export function initialRequestTestWrites(projectRoot: string, frameworkRoot: string, prepared: PreparedDesignRequest): string[] {
  const files: string[] = [];
  // The original request's existing preparation path can add a necessary auxiliary target.
  // Re-read those same parser-validated targets at the next owner window; known blueprint files
  // are not a permanent construction lock and no parallel authorization artifact is introduced.
  const { prepareExplicitRequest } = require('./capability-resolution-entry-input') as typeof import('./capability-resolution-entry-input');
  for (const phase of ['review', 'ut', 'testing']) try {
    const dir = namedStepReportDir(projectRoot, prepared.requestFile, phase), file = path.join(dir, 'request.json');
    if (!fs.existsSync(file)) continue;
    const request = prepareExplicitRequest({ projectRoot, frameworkRoot, phase, requestFile: path.relative(projectRoot, file), reportDir: path.relative(projectRoot, dir), allowPlannedTargets: true });
    if (path.resolve(request.origin_request ?? '') === path.resolve(prepared.requestFile)) files.push(...request.allowed_test_writes);
  } catch { /* An invalid/stale preparation never expands an author's write boundary. */ }
  return [...new Set(files)];
}

export function initialRequestWriteTargets(projectRoot: string, frameworkRoot: string, observed: InitialDesignObservation, testWrites?: string[]): string[] {
  if (!observed.request?.implementation) return [];
  const { requestProtectedPaths } = require('./capability-resolution-entry-input') as typeof import('./capability-resolution-entry-input');
  const protectedPaths = requestProtectedPaths(projectRoot, frameworkRoot);
  const files = [...observed.request.prepared.intake?.targets ?? [], ...testWrites ?? initialRequestTestWrites(projectRoot, frameworkRoot, observed.request.prepared)];
  if (observed.request.frame !== 'trivial') try {
    // Contract files widen the boundary through the same narrow read the managed tool uses, not a zero-BLOCKER design (plan 0dad87e7 §3.2c).
    const { readBlueprintToolContent } = require('./blueprint-skill-projection') as typeof import('./blueprint-skill-projection');
    files.push(...readBlueprintToolContent(loadCanonicalBlueprint(projectRoot, path.basename(path.dirname(path.dirname(observed.blueprintPath))))
      .blueprint).contractFiles);
  } catch { /* Trivial work has no mandatory blueprint; original intake targets still apply. */ }
  return [...new Set(files)].map(file => realProjectPath(projectRoot, file, 'original request target')).filter(file => !protectedPaths.some(directory => {
    const relative = path.relative(directory, file); return relative === '' || !relative.startsWith('..' + path.sep) && relative !== '..' && !path.isAbsolute(relative);
  })).map(file => path.relative(projectRoot, file).replace(/\\/g, '/'));
}

/** A path name or old closure cannot establish coverage of a different frozen request. */
function requestDesignRepair(projectRoot: string, manifest: InitialDesignGoalManifest): InitialDesignObservation['designRepair'] | undefined {
  if (!manifest.successor_of) return;
  const source = loadGoalRunManifestFromRun(projectRoot, manifest.successor_of, { feature: manifest.feature });
  if (isRepeatedRequirement(source.requirement, manifest.requirement ?? '')) return;
  if (!enumerateCanonicalChangeUnits(projectRoot, manifest.feature).length) {
    let existing: BlueprintRecord | undefined;
    try { existing = loadCanonicalBlueprint(projectRoot, manifest.feature).blueprint; }
    catch (error) { if (!(error instanceof ComponentBlueprintResolutionError)) throw error; }
    if (asRecord(asRecord(existing?.review_summary)?.admission)?.status !== 'pass') return;
  }
  const code = `requirement_increment:${createHash('sha256').update(manifest.requirement ?? '').digest('hex')}`;
  const events = loadEventsJsonlStrict(path.resolve(projectRoot, manifest.report_dir, 'events.jsonl')).events;
  const published = events.some(event => event.type === 'design_authority_repair' && 'stage' in event && event.stage === 'published'
    && 'checks' in event && asRecords(event.checks).some(check => check.check === 'initial-design:requirement'
      && Array.isArray(check.codes) && check.codes.includes(code)));
  if (published) return;
  return { feature: manifest.feature, brief: { class: 'B2', items: [{ class: 'B2', check: 'initial-design:requirement', codes: [code],
    artifacts: [path.relative(projectRoot, componentBlueprintPath(projectRoot, manifest.feature))],
    basis: `原请求=${source.requirement}\n本次合并后的完整请求=${manifest.requirement}\n需求来源=${(manifest.requirement_source_files ?? []).join('、')}`,
    needs: ['逐项将新增或更正的实质内容纳入当前交付切片、稳定义务与设计，交回同版设计并由原验收按具体义务核实；仅附加来源路径或沿用旧P3结论不足以完成本次请求。已有成功CU原件保持封卷，新增工作经原consumer提出真实新CU。'] }] } };
}

/** Same write discipline as existing design repair: an author never supplies its own independent verdict. */
export function validateInitialDesignInvocation(purpose: 'author' | 'questioning', before: string, after: string): string | null {
  if (!after) return null;
  try {
    if (purpose === 'questioning') return before === after ? null : '独立质询改写了只读蓝图。';
    const previous = before ? asRecord(YAML.parse(before)) : {};
    const current = asRecord(YAML.parse(after));
    if (!current) return null;
    const beforeRef = asRecord(previous?.review_summary)?.questioning;
    const afterRef = asRecord(current.review_summary)?.questioning;
    return stableStringify(beforeRef ?? null) === stableStringify(afterRef ?? null)
      ? null : '设计作者不得编造或改写独立质询的发布结论。';
  } catch { return purpose === 'questioning' ? '独立质询输入不可解析。' : null; }
}

function writeInitialDesignProjection(projectRoot: string, file: string, before: Buffer, blueprint: BlueprintRecord): { before: string; after: string } | null {
  const after = Buffer.from(YAML.stringify(blueprint));
  const staged = `${file}.tmp-${randomUUID()}`;
  try {
    fs.writeFileSync(staged, after, { flag: 'wx' });
    if (!readPhaseRecoveryFile(projectRoot, file).bytes?.equals(before)) return null;
    fs.renameSync(staged, file);
  } finally { if (fs.existsSync(staged)) fs.unlinkSync(staged); }
  return { before: createHash('sha256').update(before).digest('hex'), after: createHash('sha256').update(after).digest('hex') };
}

/** Direct author preparation reopens an unbound design for the next independent answer. */
export function reopenDirectDesignQuestioning(projectRoot: string, blueprintId: string): void {
  const loaded = loadCanonicalBlueprint(projectRoot, blueprintId);
  if (!publishedQuestioningRef(loaded.blueprint) || initialDesignRevisionBound(projectRoot, blueprintId, loaded.blueprint.revision)) return;
  delete asRecord(loaded.blueprint.review_summary)?.questioning;
  writeBackAdmission(loaded.blueprint, { projectRoot, canonicalPath: loaded.canonicalPath });
  if (!writeInitialDesignProjection(projectRoot, loaded.canonicalPath, loaded.bytes, loaded.blueprint)) {
    throw new Error('准备修订期间蓝图已改动，须重新读取当前设计。');
  }
}

/** A bound published revision retains its bytes. Unbound design consumes the verified answer once. */
export function publishInitialDesignQuestioning(projectRoot: string, blueprintId: string, result: BlueprintRecord,
  original: QuestioningOriginalRef, expectedBlueprintSha?: string): boolean | 'stale' {
  const loaded = loadCanonicalBlueprint(projectRoot, blueprintId);
  if (expectedBlueprintSha && loaded.artifactSha256 !== expectedBlueprintSha) return 'stale';
  if (blueprintIdentityIssues(loaded.blueprint).length || initialDesignRevisionBound(projectRoot, blueprintId, loaded.blueprint.revision)) return false;
  const before = stableStringify(loaded.blueprint);
  publishBlueprintQuestioning(loaded.blueprint, result, original, { projectRoot, canonicalPath: loaded.canonicalPath });
  if (stableStringify(loaded.blueprint) === before) return false;
  return writeInitialDesignProjection(projectRoot, loaded.canonicalPath, loaded.bytes, loaded.blueprint) ? true : 'stale';
}

/** Recover an author's independently proven section edit without overwriting the rest of its return. */
export function recoverInitialDesignAuthorQuestioning(input: {
  projectRoot: string; blueprintPath: string; runDir: string; events: readonly GoalRunEvent[]; end: GoalRunEvent;
  before: string; output: string;
}): { path: string; pre_sha256: string; post_sha256: string } | null {
  const { projectRoot, blueprintPath, runDir, events, end } = input;
  const invokeId = end.invoke_id;
  if (!invokeId || end.phase !== 'initial-design-author' || hasConfirmedPhaseWriteViolation(events, invokeId)
    || hasSignedPhaseInputDrift(events, invokeId)) return null;
  const relative = path.relative(projectRoot, blueprintPath).replace(/\\/g, '/');
  const digest = (text: string) => createHash('sha256').update(text).digest('hex');
  const beforeSha = digest(input.before), outputSha = digest(input.output);
  const issued = readExecutionRequestOriginal(runDir, invokeId, events);
  if (!issued?.event.handoff_request || issued.event.handoff_request.sha256 !== issued.reference.sha256
    || issued.request.purpose !== 'author' || issued.request.pre_snapshot?.failureReason
    || !handbackInvocationCompleted(runDir, issued, end, events)
    || !issued.request.pre_snapshot?.entries.some(row => row.kind === 'file' && row.path === relative && row.sha256 === beforeSha)) return null;
  const signedPost = end.handoff_report && readHandoffMaterial<{
    post_snapshot?: { failureReason?: string; entries?: Array<{ kind: string; path: string; sha256: string }> };
    draft_outputs?: Record<string, string>;
  }>(runDir, end.handoff_report);
  const archived = signedPost?.draft_outputs?.['initial-design-blueprint.yaml'];
  const provenPost = signedPost ? !signedPost.post_snapshot?.failureReason && archived && digest(Buffer.from(archived, 'base64').toString('utf8')) === outputSha
    && signedPost.post_snapshot?.entries?.some(row => row.kind === 'file' && row.path === relative && row.sha256 === outputSha)
    : events.some(event => event.type === 'phase_write_observed' && event.invoke_id === invokeId && 'owned' in event
      && asRecords(event.owned).some(row => row.path === relative && row.pre_sha256 === beforeSha && row.post_sha256 === outputSha));
  if (!provenPost) return null;
  const start = events.findIndex(event => event.type === 'agent_invoke_start' && event.invoke_id === invokeId);
  const prior = latestUsableDesignQuestioning(runDir, ['initial-design-questioning'], projectRoot, events.slice(0, start));
  const preimage = asRecord(YAML.parse(input.before));
  const postimage = asRecord(YAML.parse(input.output));
  const priorBlueprint = prior.original?.beforeDocument;
  if (!preimage || !postimage || !priorBlueprint || !prior.result
    || stableStringify(blueprintAuthorContent(priorBlueprint)) !== stableStringify(blueprintAuthorContent(preimage))) return null;
  for (const key of ['blueprint_id', 'component_id', 'revision']) if (preimage[key] !== postimage[key]) return null;
  if (typeof postimage.blueprint_id !== 'string' || initialDesignRevisionBound(projectRoot, postimage.blueprint_id, postimage.revision)) return null;
  const current = readPhaseRecoveryFile(projectRoot, blueprintPath).bytes;
  if (!current) return null;
  const doc = asRecord(YAML.parse(current.toString('utf8')));
  if (!doc || ['blueprint_id', 'component_id', 'revision'].some(key => doc[key] !== postimage[key])
    || stableStringify(blueprintAuthorContent(doc)) !== stableStringify(blueprintAuthorContent(postimage))) return null;
  const unchanged = stableStringify(blueprintAuthorContent(preimage)) === stableStringify(blueprintAuthorContent(postimage));
  const review = asRecord(doc.review_summary);
  const priorReference = asRecord(preimage.review_summary)?.questioning;
  const currentAnswer = stableStringify(review?.questioning ?? null);
  const currentSha = digest(current.toString('utf8'));
  const restored = unchanged ? priorReference : undefined;
  if (currentSha !== outputSha && currentAnswer !== stableStringify(restored ?? null)) return null;
  if (review) {
    if (restored) {
      review.questioning = structuredClone(restored);
      review.admission = structuredClone(asRecord(preimage.review_summary)?.admission);
    } else delete review.questioning;
  }
  refreshBlueprintFingerprints(doc);
  if (!restored) writeBackAdmission(doc, { projectRoot, canonicalPath: blueprintPath });
  if (current.equals(Buffer.from(YAML.stringify(doc)))) return { path: relative, pre_sha256: outputSha, post_sha256: currentSha };
  const written = writeInitialDesignProjection(projectRoot, blueprintPath, current, doc);
  return written && { path: relative, pre_sha256: written.before, post_sha256: written.after };
}

/** Read the first matching author handback from the original delivery, never from the mutable current draft. */
export function readInitialDesignCandidateAuthorBasis(input: {
  projectRoot: string; manifest: InitialDesignGoalManifest; blueprintPath: string; candidatesPath: string;
  blueprintSha256: string; candidatesSha256: string; questionedAt: string;
}): Buffer | undefined {
  const { projectRoot, manifest } = input;
  const blueprint = path.relative(projectRoot, input.blueprintPath).replace(/\\/g, '/');
  const candidates = path.relative(projectRoot, input.candidatesPath).replace(/\\/g, '/');
  const digest = (bytes: Buffer): string => createHash('sha256').update(bytes).digest('hex');
  const fileSha = (snapshot: import('./phase-write-boundary').PhaseInvocationSnapshot | null | undefined, file: string) =>
    snapshot && !snapshot.failureReason ? snapshot.entries.find(entry => entry.kind === 'file' && entry.path === file)?.sha256 : undefined;
  for (const run of readOriginalDeliveryRuns(projectRoot, manifest).filter(run => isInitialDesignManifest(run.manifest))) {
    const runDir = path.resolve(projectRoot, run.manifest.report_dir);
    for (const end of [...run.events].reverse()) {
      if (end.type !== 'agent_invoke_end' || end.phase !== 'initial-design-author' || !end.invoke_id || !end.ts || end.ts > input.questionedAt) continue;
      try {
        const issued = readExecutionRequestOriginal(runDir, end.invoke_id, run.events);
        if (!issued?.event.handoff_request || issued.event.handoff_request.sha256 !== issued.reference.sha256
          || issued.request.purpose !== 'author' || issued.request.context.feature !== manifest.feature
          || issued.request.context.runId !== run.manifest.run_id || issued.request.write_boundary?.executionRole !== 'author'
          || !handbackInvocationCompleted(runDir, issued, end, run.events)) continue;
        const dir = path.join(runDir, path.dirname(issued.reference.path));
        const before = readPhaseRecoveryFile(projectRoot, path.join(dir, 'blueprint-before.yaml')).bytes;
        const pre = issued.request.pre_snapshot;
        if (!before || digest(before) !== fileSha(pre, blueprint)) continue;

        let output: Buffer | null;
        if (end.handoff_report) {
          const accepted = acceptedSessionReport(runDir, issued, run.events);
          if (accepted?.event !== end || fileSha(accepted.postSnapshot, blueprint) !== input.blueprintSha256
            || fileSha(accepted.postSnapshot, candidates) !== input.candidatesSha256) continue;
          const saved = readHandoffMaterial<{ draft_outputs?: Record<string, string> }>(runDir, end.handoff_report);
          const archived = saved.draft_outputs?.['initial-design-blueprint.yaml'];
          output = archived ? Buffer.from(archived, 'base64') : null;
        } else {
          const evidence = asRecord(run.events.find(event => event.type === 'phase_write_observed' && event.phase === end.phase
            && event.invoke_id === end.invoke_id && !('producer' in event)));
          const writes = asRecords(evidence?.owned), observations = asRecords(evidence?.observations);
          const postSha = (file: string) => {
            const beforeSha = fileSha(pre, file);
            const write = writes.find(row => row.path === file);
            if (write) return (write.pre_sha256 ?? undefined) === beforeSha ? write.post_sha256 : undefined;
            return observations.some(row => row.path === file) ? undefined : beforeSha;
          };
          if (postSha(blueprint) !== input.blueprintSha256 || postSha(candidates) !== input.candidatesSha256) continue;
          output = readPhaseRecoveryFile(projectRoot, path.join(dir, 'draft-output.yaml')).bytes;
        }
        if (output && digest(output) === input.blueprintSha256) return output;
      } catch { /* An unavailable original gives the decomposition writer the current identity mismatch. */ }
    }
  }
}

/** Observation only; admission, candidate acceptance and P3 writes remain runtime-owned. */
export function initialDesignCandidateRejection(observed: InitialDesignObservation, error: unknown, rootFeature: string): InitialDesignObservation {
  const findings = error instanceof ChangeUnitCandidateRejected ? error.designAuthority : undefined;
  const { designRepair: _priorRepair, candidateRejection: _priorRejection, ...current } = observed;
  const candidateRejection = error instanceof ChangeUnitCandidateRejected && !findings?.length
    && error.code !== 'change_unit_decomposition_write_failed' ? { code: error.code, detail: error.message } : undefined;
  return { ...current, kind: findings?.length ? 'author' : 'decompose',
    issues: [...current.issues, (error as Error).message],
    ...(candidateRejection ? { candidateRejection } : {}),
    ...(findings?.length ? { designRepair: { feature: rootFeature,
      brief: { class: findings.some(item => item.class === 'B2') ? 'B2' as const : 'B1' as const, items: findings,
        candidateFeedback: (error as Error).message } } } : {}) };
}

type InitialDesignDeliveryReadInput = { projectRoot: string; frameworkRoot?: string; manifest: InitialDesignGoalManifest;
  providerState?: 'available' | 'unavailable' | 'unknown'; questioningCurrent?: boolean; questioningResult?: BlueprintRecord | null;
  questioning?: InitialDesignQuestioning };

export function readInitialDesignDelivery(input: InitialDesignDeliveryReadInput): InitialDesignObservation {
  return readInitialDesignDeliveryFromRead(input);
}

function readInitialDesignDeliveryFromRead(input: InitialDesignDeliveryReadInput, projectedReadySet?: ChangeUnitReadySet): InitialDesignObservation {
  const blueprintPath = componentBlueprintPath(input.projectRoot, input.manifest.feature);
  const candidatesPath = path.join(path.dirname(blueprintPath), 'change-unit-candidates.json');
  const base = { blueprintPath, candidatesPath };
  const frameworkRoot = input.frameworkRoot ?? resolveProbeFrameworkRoot(input.projectRoot);
  const runAvailable = fs.existsSync(path.resolve(input.projectRoot, input.manifest.report_dir, 'manifest.json'));
  const external = runAvailable ? readInitialDesignSource(input.projectRoot, frameworkRoot, input.manifest) : undefined;
  const designOnly = external?.intake?.design_intent?.design_only === true;
  if (external?.originGap) return { ...base, kind: 'author', issues: [external.originGap] };
  if (runAvailable && initialDesignVerificationOnly(input.manifest)) {
    const prepared = external ?? prepareDesignRequest({ ...initialDesignRequestOptions(input.projectRoot, frameworkRoot, input.manifest), readonly: true });
    return { ...base, kind: 'construction', request: { frame: 'single', prepared }, issues: [] };
  }
  const request = runAvailable ? readInitialDesignRequest(input.projectRoot, frameworkRoot, input.manifest) : undefined;
  if (request) {
    if (request.prepared.originGap || !request.prepared.intake) return { ...base, kind: 'author', request,
      issues: [request.prepared.originGap ?? '原用户请求尚未核实；局部能力仍可接续。'] };
    let blueprintIssues: BlueprintIssue[] = [];
    if (request.frame === 'small') try {
      const loaded = loadCanonicalBlueprint(input.projectRoot, input.manifest.feature);
      blueprintIssues = validateComponentBlueprint(loaded.blueprint, { projectRoot: input.projectRoot, canonicalPath: blueprintPath,
        requestIntake: request.prepared.intake, requestSourceItems: request.prepared.currentScopeItems, requestExternalSource: Boolean(external?.externalSource) });
    } catch (error) { return { ...base, kind: 'author', request, issues: [String(error)] }; }
    if (blueprintIssues.some(issue => issue.severity === 'BLOCKER')) return { ...base, kind: 'author', request, blueprintIssues, issues: blueprintIssues.map(issue => issue.message) };
    if (designOnly && request.frame === 'small') return { ...base, kind: 'construction', request, issues: [] };
    return { ...base, kind: 'construction', request: { ...request, implementation: true }, issues: [] };
  }
  if (!fs.existsSync(blueprintPath)) return { ...base, kind: 'author', issues: ['尚无蓝图，按原始需求与真实工程事实完成当前交付切片。'] };
  try {
    const designRepair = runAvailable ? requestDesignRepair(input.projectRoot, input.manifest) : undefined;
    if (designRepair) return { ...base, kind: 'author', designRepair, issues: designRepair.brief.items.map(item => item.basis) };
    const loaded = loadCanonicalBlueprint(input.projectRoot, input.manifest.feature);
    const blueprint = loaded.blueprint;
    const context = { projectRoot: input.projectRoot, canonicalPath: blueprintPath, requestSourceItems: external?.currentScopeItems,
      requestExternalSource: Boolean(external?.externalSource) };
    const units = enumerateCanonicalChangeUnits(input.projectRoot, input.manifest.feature);
    const withoutUnits = !units.length && !fs.existsSync(candidatesPath);
    const blueprintIssues = [...validateComponentBlueprint(blueprint, context),
      // Device-preparation declarations are design-only delivery facts; construction without CUs is judged by the
      // independent expectations and final verification instead (plan 0dad87e7 §3.2a).
      ...(designOnly ? blueprintDeclaredAcceptanceIssues(input.projectRoot, input.manifest.feature, blueprint) : []),
      // Construction reads this design through the request selection, so a merge it cannot settle returns to the author now.
      ...(withoutUnits ? requestContentMergeIssues(blueprint) : [])];
    const disposition = resolveCurrentDisposition(readCurrentDispositionInput({ endpoint: 'design', projectRoot: input.projectRoot,
      blueprintPath, blueprint, blueprintIssues, phase: 'component-design' }));
    const state = { ...base, blueprintIssues, disposition };
    const feedback = blueprintIssues.filter(issue => issue.severity === 'BLOCKER').map(issue => `${issue.id} ${issue.path}: ${issue.message}`);
    if (designOnly) return { ...state, kind: disposition.completionEligible ? 'decompose' : 'author', issues: feedback };
    const ownedRuns = runAvailable ? readWorkUnitOwnedRuns(input.projectRoot, input.manifest) : undefined;
    const artifacts = units.map(item => asChangeUnitArtifact(item.changeUnit));
    const readReadySet = () => projectedReadySet && ownedRuns && currentReadySetForProjection(input.projectRoot, artifacts, ownedRuns, projectedReadySet)
      || deriveChangeUnitReadySet(input.projectRoot, input.manifest.feature, { completion: { ownedRuns } });
    const inspection = inspectActiveChangeUnitRuns(input.projectRoot, artifacts, ownedRuns);
    if (!designOnly && inspection.active.length) {
      const readySet = readReadySet();
      const progression = deriveChangeUnitProgressionDecision(readySet, inspection);
      return { ...state, kind: 'construction', progression, issues: [...feedback, ...progression.reasons] };
    }
    if (initialDesignRevisionBound(input.projectRoot, input.manifest.feature, loaded.blueprint.revision, units)) {
      const items = disposition.completionBlocking.filter(problem => problem.action === 'repair').map(problem => ({
        class: 'B2' as const, check: 'initial-design:blueprint', codes: [problem.id],
        artifacts: [...problem.files ?? []], basis: problem.detail, needs: [...problem.evidence ?? []],
      }));
      if (items.length) return { ...state, kind: 'author', issues: feedback,
        designRepair: { feature: input.manifest.feature, brief: { class: 'B2', items } } };
    }
    if (!units.length) {
      if (!disposition.completionEligible) return { ...state, kind: 'author', issues: feedback };
      if (fs.existsSync(candidatesPath)) return { ...state, kind: 'decompose', issues: [] };
      const prepared = external ?? prepareDesignRequest({ ...initialDesignRequestOptions(input.projectRoot, frameworkRoot, input.manifest), readonly: true });
      return { ...state, kind: 'construction', request: { frame: prepared.intake?.policy.selected === 'medium' ? 'medium' : 'single', prepared, implementation: true }, issues: [] };
    }
    const readySet = readReadySet();
    const progression = deriveChangeUnitProgressionDecision(readySet, inspection);
    const ownershipIssues = readChangeUnitDesignOwnership(input.projectRoot, input.manifest.feature);
    const ownershipFindings = ownershipIssues.map(issue => ({
        check: 'plan:cu:design-basis', class: 'B2' as const, codes: [issue.id],
        artifacts: [path.relative(input.projectRoot, blueprintPath).replace(/\\/g, '/')], basis: issue.message,
        needs: ['原设计作者通过既有CU候选批次为缺失义务选择责任单元；关系/决定/契约和变更目标须明确认领，保留原请求及未变依赖边界。不得让机器补写依赖，也不得降低验收或代写完成原件。'],
      }));
    const deliveryRuns = runAvailable ? readOriginalDeliveryRuns(input.projectRoot, input.manifest) : [];
    const latestChild = (feature: string) => deliveryRuns.filter(run => run.manifest.feature === feature)
      .sort((a, b) => String(a.events.at(-1)?.ts).localeCompare(String(b.events.at(-1)?.ts))).at(-1);
    const designCandidates = readySet.units.filter(item => item.completion.state !== 'VALID').map(candidate => {
      const selected = candidate.changeUnit;
      const feature = deriveChangeUnitFeatureId(selected.blueprint_id, selected.change_unit_id);
      const child = latestChild(feature);
      return { candidate, feature, child, handoff: child && deliveryDesignHalt(child.events) };
    }).sort((a, b) => Number(!!b.handoff) - Number(!!a.handoff));
    for (const { candidate, feature, child, handoff } of designCandidates) {
      const selected = candidate.changeUnit;
      const frameworkRoot = input.frameworkRoot ?? resolveProbeFrameworkRoot(input.projectRoot, __dirname);
      const scoped = handoff?.brief.items.filter(item => item.check === 'construction:local-design') ?? [];
      if (child && handoff && !isInitialDesignManifest(child.manifest) && scoped.length) {
        const resolved = readChildDesignRepairResults(input.projectRoot, child.manifest, deliveryRuns).some(({ result, halt, brief }) =>
          halt === handoff.halt && brief.items.some(item => item.check === 'construction:local-design') && asRecord(result)?.stage === 'published'
          && !!currentDesignPublication(input.projectRoot, feature, asRecord(result)!));
        if (!resolved) return { ...state, kind: 'author', progression, issues: scoped.map(item => item.basis),
          designRepair: { feature, brief: { class: 'B2', items: scoped,
            childHalt: { feature, runId: child.manifest.run_id, eventIndex: handoff.eventIndex } } } };
        if (candidate.blockers.every(blocker => blocker.id === 'change_unit_completion_incomplete')) {
          return { ...state, kind: 'construction', issues: feedback, progression: { action: 'resume_active', readySet,
            activeRun: { featureId: feature, runId: child.manifest.run_id }, reasons: ['已有本单局部设计修订，由原施工作者继续。'] } };
        }
      }
      const phases = new Set(candidate.completion.currentDisposition?.completionBlocking
        .filter(problem => problem.owner === 'external' && problem.action === 'repair').map(problem => problem.source_phase ?? problem.phase));
      // An unfinished CU has no completion record yet; its real handoff still identifies the source to re-diagnose.
      const handedOff = new Set<string>();
      const answered = new Set<string>();
      const published = new Set<string>();
      if (child && !isInitialDesignManifest(child.manifest) && handoff) {
        for (const item of handoff.brief.items) {
          const phase = item.refusal?.phase ?? item.check.split(':')[0];
          if (featurePhasesFromWorkflow(resolveWorkflowSpec(input.projectRoot, { frameworkRoot })).some(family => family === phase)) phases.add(phase);
          if (item.refusal) handedOff.add(item.refusal.fingerprint);
        }
        if (handedOff.size) for (const { result, halt, brief } of readChildDesignRepairResults(input.projectRoot, child.manifest, deliveryRuns)) {
          if (halt !== handoff.halt) continue;
          const returned = asRecord(result)!;
          if (returned.stage === 'published' && (returned.outcome === 'recovered' || returned.failed_step === 'probe')) {
            for (const item of brief.items) if (item.refusal) {
              if (returned.outcome === 'recovered') answered.add(item.refusal.fingerprint);
              else published.add(item.refusal.fingerprint);
            }
          }
          if (returned.stage === 'failed' && Array.isArray(returned.declined_candidates)) {
            for (const id of returned.declined_candidates) answered.add(String(id).replace(/^repair_candidate:/, ''));
          }
        }
      }
      const findings: import('./blueprint-skill-projection').DesignAuthorityFinding[] = [
        ...diagnoseBlueprintSkillAuthority(input.projectRoot, frameworkRoot, feature).findings, ...ownershipFindings,
      ];
      for (const phase of phases) {
        let runId: string | undefined;
        try { runId = JSON.parse(fs.readFileSync(path.join(featurePhaseReportsDir(input.projectRoot, feature, phase, frameworkRoot), 'summary.json'), 'utf8')).run_id; }
        catch { /* The shared diagnosis retains unavailable source facts as unresolved. */ }
        findings.push(...diagnoseDesignAuthority(input.projectRoot, frameworkRoot, feature, phase, child?.manifest.run_id ?? runId).findings
          .filter(item => !item.refusal || handedOff.has(item.refusal.fingerprint) && !answered.has(item.refusal.fingerprint)));
      }
      for (const item of findings) if (item.refusal) published.delete(item.refusal.fingerprint);
      for (const fp of published) answered.add(fp);
      if (child && handedOff.size && [...handedOff].every(fp => answered.has(fp))
        && !findings.some(item => item.refusal)) {
        return { ...state, kind: 'construction', progression: { action: 'resume_active', readySet,
          activeRun: { featureId: feature, runId: child.manifest.run_id }, reasons: ['原根已交回当前子停机所列设计裁定。'] },
          issues: feedback };
      }
      const diagnosis = { findings: [...new Map(findings.map(finding => [stableStringify(finding), finding])).values()] };
      if (diagnosis.findings.length) {
        const cuPath = path.relative(input.projectRoot, changeUnitPath(input.projectRoot, selected.blueprint_id, selected.change_unit_id)).replace(/\\/g, '/');
        const designRepair = { feature: diagnosis.findings.some(item => item.artifacts.includes(cuPath)) ? feature : input.manifest.feature,
          brief: { class: diagnosis.findings.some(item => item.class === 'B2') ? 'B2' as const : 'B1' as const, items: diagnosis.findings,
            ...(child && handoff && diagnosis.findings.some(item => item.refusal)
              ? { childHalt: { feature, runId: child.manifest.run_id, eventIndex: handoff.eventIndex } } : {}) } };
        return { ...state, kind: 'author', designRepair, progression, issues: diagnosis.findings.map(item => item.basis) };
      }
    }
    if (disposition.completionBlocking.length) return { ...state, kind: 'author', issues: feedback };
    if (ownershipFindings.length) return { ...state, kind: 'author', issues: ownershipIssues.map(issue => issue.message),
      designRepair: { feature: input.manifest.feature, brief: { class: 'B2', items: ownershipFindings } } };
    return { ...state, kind: 'construction', progression, issues: progression.reasons };
  } catch (error) {
    if (!(error instanceof ComponentBlueprintResolutionError)) throw error;
    return { ...base, kind: 'author', issues: [(error as Error).message] };
  }
}

export function initialDesignInvocationLabel(observation: InitialDesignObservation): string {
  return observation.scope ? `initial-design-scope-${path.basename(path.dirname(observation.scope.candidatePath))}`
    : observation.kind === 'decompose' ? 'initial-design-decomposition'
    : `initial-design-${observation.kind === 'questioning' ? 'questioning' : 'author'}`;
}

/** The latest public reply of the design author, read from its own original. */
export function latestInitialDesignAuthorReply(projectRoot: string, runs: readonly DeliveryRunFacts[]) {
  const prior = runs.flatMap(run => run.events.flatMap(event =>
    event.type === 'agent_invoke_end' && event.phase === 'initial-design-author' && event.invoke_id ? [{ run, event }] : []))
    .sort((left, right) => String(left.event.ts ?? '').localeCompare(String(right.event.ts ?? ''))).at(-1);
  if (!prior) return;
  const runDir = path.resolve(projectRoot, prior.run.manifest.report_dir);
  const original = path.join(runDir, 'phases', 'initial-design-author', prior.event.invoke_id!, 'agent-output.log');
  try {
    const details = prior.event.handoff_report
      ? readHandoffMaterial<{ report: SessionExecutionReport }>(runDir, prior.event.handoff_report).report.details
      : fs.existsSync(original) ? extractProviderFinalText(fs.readFileSync(original, 'utf8'), prior.run.manifest.adapter ?? 'generic') : undefined;
    return details ? { details, runDir, event: prior.event } : undefined;
  } catch { return undefined; /* An unavailable original supplies no author reply. */ }
}

export function unresolvedDesignCorrectionFeedback(problems: IndependentDesignComparison['imageCorrectionProblems'],
  findings: readonly IndependentDesignComparison['findings'][number][] = []): string[] {
  if (!problems?.length) return [];
  return ['以下原图订正未采信。继续使用随本次签发的现行判据。同编号的设计发现仍待对照原图，不能作为已订正的结论。',
    ...problems.map(({ expectation, source_ref, reason }) => `独立预期 ${expectation}（${source_ref}）${reason}`),
    ...findings.filter(item => problems.some(problem => problem.expectation === item.expectation)).map(item =>
      `独立预期 ${item.expectation} 的待核设计发现 ${item.design_ref}。${item.difference}。对照意见提出的观察条件 ${item.close_condition}。`)];
}

/** Confirm the original author's effective return to the same signed design feedback. */
export function initialDesignComparisonFeedbackDelivered(projectRoot: string, manifest: InitialDesignGoalManifest,
  comparison: IndependentDesignComparison, events?: readonly GoalRunEvent[]): boolean {
  const runDir = path.resolve(projectRoot, manifest.report_dir);
  const records = events ?? loadAuthoritativeEvents(path.join(runDir, 'events.jsonl'));
  return records.some(event => {
    if (event.type !== 'agent_invoke_end' || event.phase !== 'initial-design-author' || !event.invoke_id) return false;
    const issued = readExecutionRequestOriginal(runDir, event.invoke_id, records);
    return !!issued?.request.context.workInput?.material.segments.some(segment => {
      const feedback = asRecord(segment);
      return feedback?.comparison_invoke_id === comparison.invokeId
        && (!comparison.knowledgeFindings?.length || stableStringify(feedback.knowledge_findings) === stableStringify(comparison.knowledgeFindings));
    }) && handbackInvocationCompleted(runDir, issued, event, records);
  });
}

export function initialDesignAuthorInstruction(input: { projectRoot: string; frameworkRoot: string; manifest: InitialDesignGoalManifest; observation: InitialDesignObservation; autonomyAuthorized: boolean; designOnly?: boolean; deliveryRuns?: readonly DeliveryRunFacts[]; material?: unknown[]; checkerResultPath?: string; questioningInputs?: string[] }): string {
  const { manifest, observation, frameworkRoot, projectRoot } = input;
  const request = observation.request;
  const external = readInitialDesignSource(projectRoot, frameworkRoot, manifest);
  const prepared = request?.prepared ?? external;
  const sourceRefs = prepared?.sourceRefs ?? manifest.requirement_source_files;
  const { applyExpectationCorrections, readIndependentRequestExpectations, readIndependentDesignComparison } =
    require('./independent-request-observations') as typeof import('./independent-request-observations');
  const expectations = readIndependentRequestExpectations(projectRoot, manifest);
  const comparison = readIndependentDesignComparison(projectRoot, manifest, undefined, frameworkRoot);
  const items = [...expectations?.items ?? []];
  applyExpectationCorrections(items, items.map((_item, number) => number), comparison?.corrections ?? [], new Set());
  const correctionProblems = comparison?.imageCorrectionProblems;
  const knowledgeFindings = comparison?.knowledgeCurrent && comparison.knowledgeFindings?.length
    && !initialDesignComparisonFeedbackDelivered(projectRoot, manifest, comparison) ? comparison.knowledgeFindings : undefined;
  let boundKnowledgeFeedback = false;
  if (knowledgeFindings?.length) try {
    const blueprint = loadCanonicalBlueprint(projectRoot, manifest.feature).blueprint;
    boundKnowledgeFeedback = initialDesignRevisionBound(projectRoot, manifest.feature, blueprint.revision);
  } catch { /* Actual design readiness remains the canonical reader's responsibility. */ }
  const evidence = expectations && { expectations: items, interpretations: expectations.interpretations,
    ...(comparison?.corrections?.length ? { corrections: comparison.corrections } : {}),
    ...(comparison ? { findings: comparison.knowledgeCurrent === false ? [] : comparison.findings.filter(item => !correctionProblems?.some(problem => problem.expectation === item.expectation)),
      ...(knowledgeFindings ? { knowledge_findings: knowledgeFindings } : {}),
      comparison_invoke_id: comparison.invokeId } : {}) };
  const designPreparation = observation.kind === 'author' && request?.frame !== 'trivial'
    ? prepareDesignExtensions({ projectRoot, frameworkRoot, blueprintId: manifest.feature, requirement: manifest.requirement,
      requirementSources: sourceRefs, materialSources: external?.materialSources, externalSource: external?.externalSource, preparedRequest: prepared,
      ...(prepared ? { requestFile: path.relative(projectRoot, prepared.requestFile).split(path.sep).join('/') } : {}) }) : undefined;
  const bound = designPreparation?.extension_preparation;
  const participation = bound && (bound.bindings.length || bound.skipped.length) ? bound : undefined;
  if (participation && designPreparation) input.material?.push({ extension_preparation: participation, knowledge: designPreparation.knowledge });
  if (evidence) input.material?.push(evidence);
  const scope = observation.scope;
  const managedExecutionOnly = manifest.unattended?.managed_execution_only === true;
  if (request?.frame === 'trivial') return [
    `原始正式需求：${manifest.requirement}`,
    '本请求沿特别简单入口执行。用原来源和真实写界处理本请求，按已授权范围运行适用的编译、架构和专项验证。',
    ...observation.issues,
  ].join('\n\n');
  const compact = request?.frame === 'small';
  const canSplit = !input.designOnly && !compact && !scope && !boundKnowledgeFeedback;
  const appLens = profileHasDesignLens(loadFrameworkConfig(projectRoot).project_profile.name);
  const designInstructions = boundKnowledgeFeedback ? [
    `正式 CU 已绑定当前蓝图 ${observation.blueprintPath}。查阅该版设计和对应知识原件，交回实际差距、有据异议或需要现有设计修复责任方处理的具体设计位置与关闭条件。原绑定版本和已准入 CU 的写界仍有效。`,
  ] : [
    `实际读 ${path.join(frameworkRoot, 'skills/project/component-design/SKILL.md')} 和 ${path.join(frameworkRoot, 'harness/schemas/app-component-blueprint.schema.json')}。`,
    `蓝图写 ${observation.blueprintPath}。保留同版机器设计的来源、目标、实际决策、契约与验收。按真实影响面说明八章的内容，确实未知处写出真实缺口。`,
    '来源尚有多种有据读法时，在现有设计取舍写明采用的读法、依据和仍成立的其它读法。沿当前编号判据保留共同要求，暂选的设计不改变验收范围。原请求有真实裁决时，按已订正判据更新相关取舍。',
    '在适用验收写清触发、先后步骤及可观察结果。涉及持久化或顺序时，说明如何触发真实读回并逐步检查结果。',
    compact ? '短蓝图用开发视图内的 typed acceptance、contracts 和适用用例，明确实际文件；机器写来源身份和同版八章稿。'
      : '按适用的逻辑、运行、开发、场景和部署视图保存可观察行为及共享事实，明确文件、责任、失败恢复和取证方式。机器准入和八章稿由运行器维护。',
    ...(!appLens ? ['使用通用视图和实际工程的事实；当前 profile 无 App 专用 lens，省略 app_lens 及 app-design-lens provider。'] : []),
    ...(prepared && compact && !managedExecutionOnly ? [`校验与派生：npm run check:component-blueprint -- --project-root ${JSON.stringify(projectRoot)} --blueprint ${JSON.stringify(manifest.feature)} --request-file ${JSON.stringify(path.relative(projectRoot, prepared.requestFile).split(path.sep).join('/'))} --prepare-source --json`] : []),
    renderBlueprintFieldResponsibilities(),
    '如需说明预计安排，写清施工和实际适用的编译、审查及测试。',
  ];
  const splitInstructions = [
    `只有确实存在多个可独立交付及验收的结果时才写 ${observation.candidatesPath}。每个候选以 purpose、design_refs 和 target_predicates 指向可单独观察的结果，provides、requires 与 verification_refs 记录实际依赖及验证，safe_intermediate_state 说明可独立合入的状态。一个结果直接交回本请求。`,
    '已验证的分批、消费关系或独立交付边界才支持拆分。多个页面、实现层或测试项本身不构成独立结果。',
    '候选为 JSON 数组 [{providerId,artifact,construction_mapping}]。component_blueprint_ref 锁定同版蓝图，design_refs 以真实 target、implementation_refs、verification_refs 交回；construction_mapping 写实有的 predicate_mappings 与 provide_mappings。',
    // Shown only once a candidates file exists (decompose); a single result needs no split precheck (plan 0dad87e7 §7).
    ...(!managedExecutionOnly && fs.existsSync(observation.candidatesPath) ? [`只读预检：npm run check:change-unit -- --project-root ${JSON.stringify(projectRoot)} --blueprint ${JSON.stringify(manifest.feature)} --precheck --candidates ${JSON.stringify(observation.candidatesPath)} --json`] : []),
  ];
  const prior = latestInitialDesignAuthorReply(projectRoot, input.deliveryRuns ?? []);
  const previousReply = prior && `原作者公开交回（${prior.event.timed_out ? '超时' : String(prior.event.status)}，${path.join(prior.runDir, 'events.jsonl')}）：\n${prior.details}`;
  return [
    `原始正式需求：
${manifest.requirement}`,
    `来源：${(sourceRefs ?? []).join('、') || `${manifest.report_dir}/manifest.json#requirement`}。`,
    ...(external?.componentId ? [`沿用已绑定 component_id=${external.componentId}。`] : []),
    ...(external?.materialSources?.length ? [`已归属本请求的取材原件：${external.materialSources.join('、')}。`] : []),
    ...(input.designOnly ? ['原用户授权到设计交付为止。交回蓝图及适用设计验收。'] : []),
    ...(input.autonomyAuthorized ? ['本次控制入口已核实可信原请求的原范围自主完整交付授权。', ...renderDesignAuthorityBoundary('author')] : []),
    ...(scope ? [`只准备已准入 CU ${scope.feature} 的施工范围，实际执行原准备命令：
${scope.command}`,
      '明确授权动作继续有效。按真实工程对象核对作用范围和适用验证，保留候选与原请求关系。']
      : [...(observation.kind === 'author' ? designInstructions : []), ...(canSplit ? splitInstructions : [])]),
    ...(evidence ? [`独立方从原来源取得的现行预期与设计差距。interpretations 记录首次读法，按已订正的现行预期施工。
${JSON.stringify(evidence, null, 2)}`] : []),
    ...(knowledgeFindings?.length ? [
      'knowledge_findings 是已签发工程原件支持的无编号差距。实际查阅所指原件，在原授权和当前设计责任内处理或提交有据异议。已绑定正式 CU 的蓝图通过既有设计修复权限办理；本次普通作者不可覆写绑定版本。',
    ] : []),
    ...comparison?.findingProblems ?? [],
    ...unresolvedDesignCorrectionFeedback(correctionProblems, comparison?.findings),
    ...(designPreparation && (participation || external?.externalSource || designPreparation.knowledge.entries.length || designPreparation.knowledge.notices.length)
      ? [renderDesignExtensionPreparation(designPreparation)] : []),
    ...(previousReply ? [previousReply] : []),
    `当前工作仅可写 ${scope?.candidatePath ?? (observation.kind === 'decompose' ? observation.candidatesPath : path.dirname(observation.blueprintPath))}。保留原来源、运行原件、机器结论和真实授权。`,
    ...observation.issues,
  ].join('\n\n');
}

export interface InitialDesignDeliveryProjection {
  kind: 'initial_design_delivery'; feature: string; run_id: string;
  status: 'RUNNING' | 'HALTED' | 'INTERRUPTED' | 'COMPLETED';
  stage: 'author' | 'questioning' | 'decompose' | 'construction';
  complete: boolean;
  halt_reason?: string;
  /** The runner itself failed; one sentence carrying its first-hand error, shown wherever the stop reason is. */
  interruption?: string;
  recovery?: Record<string, unknown>;
  publication?: import('./design-publication').DesignPublicationResult;
  current?: { feature: string; run_id?: string; phase?: string; deadline?: string };
  issues: string[];
  activity: { calls: number; active_ms: number };
  last_invocation?: { invoke_id: string; phase?: string; call_status: string; result_usable: boolean | null;
    questioning?: { blockers: number; open_decisions: number; source: string } };
  current_disposition: CurrentDisposition;
  completion_target?: 'verification';
  next_action: string;
  /** Read-only cursor across this request's original and origin-bound run events. */
  event_count: number;
  /** First-hand cause of an independent call that failed and has not since returned usable work. */
  independent_failure?: IndependentCallFailure;
}

export interface IndependentCallFailure { phase: string; invoke_id: string; exit_code?: number; cause: string; summary: string; /** Run-relative directory of the call's own request and events, when issued from a written original. */ original?: string }

const INDEPENDENT_ROLES: Readonly<Record<string, string>> = {
  'initial-design-expectations': '独立预期', 'initial-design-comparison': '独立设计对照', 'work-unit-verifier': '独立候选核验',
};

/** Read from the call's own end event: phase, invoke_id, exit and its diagnostic, plus who has actually written so far. */
export function independentCallFailure(events: readonly GoalRunEvent[], adapter?: string): IndependentCallFailure | undefined {
  const ends = events.filter(event => event.type === 'agent_invoke_end' && event.invoke_id && INDEPENDENT_ROLES[String(event.phase)]);
  // Only a call that actually failed; a waiting or interrupted call is not a failure yet.
  const failed = [...ends].reverse().find(event => event.status === 'failed');
  if (!failed || ends.slice(ends.indexOf(failed) + 1).some(event => event.phase === failed.phase && event.status === 'passed')) return;
  const record = failed as Record<string, unknown>;
  const exit = typeof record.exit_code === 'number' ? record.exit_code : undefined;
  const cause = String(record.terminal_error_excerpt ?? record.spawn_error ?? (record.timed_out ? '调用超时' : `退出码 ${exit ?? '未知'}`));
  const designReturned = events.some(event => event.type === 'agent_invoke_end' && event.phase === 'initial-design-author' && event.status === 'passed');
  const constructionStarted = events.some(event => event.type === 'agent_invoke_start' && event.phase === 'work-unit-author');
  const request = events.find(event => event.type === 'agent_invoke_start' && event.invoke_id === failed.invoke_id)?.handoff_request?.path;
  return { phase: String(failed.phase), invoke_id: failed.invoke_id!, ...(exit === undefined ? {} : { exit_code: exit }), cause,
    ...(request ? { original: path.posix.dirname(request) } : {}),
    summary: `${adapter ? `${adapter} ` : ''}${INDEPENDENT_ROLES[String(failed.phase)]}调用失败（${failed.invoke_id}，退出码 ${exit ?? '未知'}）：${cause}；`
      + `${designReturned ? '设计稿已交回' : '设计稿尚未交回'}，${constructionStarted ? '施工作者已启动' : '施工作者尚未启动'}` };
}

type WaitingCause = { step: string; detail: string; owner: string; original?: string };
type InitialDesignPresentation = { verification: boolean; wait?: {
  causes: WaitingCause[];
  next: string;
} };
const toolName = { compile: '编译', ut: 'UT', testing: '真机' } as const;

function waitingToolCause(projectRoot: string, tool: WorkUnitToolObservation): WaitingCause {
  const ref = tool.evidence.find(item => /\/(?:script-report|compile-report)\.json$/.test(item.path));
  let checks: CheckResult[] = [];
  let original: string | undefined;
  if (ref) try {
    const file = realProjectPath(projectRoot, ref.path, '本轮工具原件');
    if (sha256File(file) === ref.sha256) {
      original = ref.path;
      const report = JSON.parse(fs.readFileSync(file, 'utf8')) as { checks?: CheckResult[] };
      checks = report.checks ?? [];
    }
  } catch { /* The signed tool return can still explain why it didn't execute. */ }
  const gaps = checks.filter(check => isBlockingCheck(check) || isRequiredCheckGap(check));
  const check = gaps.find(item => item.id === 'request_execution_inputs_changed') ?? gaps[0];
  const detail = check?.id === 'request_execution_inputs_changed' ? '执行期间输入绑定发生变化，需对当前候选补证。'
    : check?.details.split(/\r?\n/, 1)[0].replace(/; inspect .+$/, '')
    ?? tool.detail.split('；原件 ', 1)[0];
  const action = check && resolveBlockerActionability({ id: check.id, classification: check.failure_kind,
    actionability: check.actionability, blocking_class: check.blocking_class });
  const owner = action === 'framework_blocked' ? '框架维护方'
    : action === 'human_only' || !check && /未授权|安装授权/.test(detail) ? '原授权方'
    : check?.failure_kind === 'device_blocked' || !check && /获准设备/.test(detail) ? '设备维护方'
    : action === 'toolchain_blocked' ? '执行环境负责人' : '独立核验方';
  return { step: toolName[tool.operation], detail, owner, original };
}

/** Human-readable view of the same terminal and tool records. The detailed answer stays in the original report. */
export function readInitialDesignPresentation(projectRoot: string, feature: string, runId: string,
  candidate?: string, runEvents?: readonly GoalRunEvent[]): InitialDesignPresentation | undefined {
  try {
    const manifest = loadGoalRunManifestFromRun(projectRoot, runId, { feature });
    if (!isInitialDesignManifest(manifest)) return;
    const verification = initialDesignVerificationOnly(manifest);
    const runDir = path.resolve(projectRoot, manifest.report_dir);
    const events = runEvents ?? loadAuthoritativeEvents(path.join(runDir, 'events.jsonl'));
    const end = resolveEffectiveRunEnd([...events]);
    if (end?.halt_reason !== 'executor_waiting' || end.status !== 'HALTED') return { verification };
    const raw = asRecord(end)?.error ?? asRecord(end)?.halt_guidance;
    const text = typeof raw === 'string' ? raw : '';
    const detail = text.split(/\r?\n/, 1)[0].trim();
    const deadline = manifest.user_deadline_at && Date.parse(manifest.user_deadline_at) <= Date.now();
    // These are terminal controls emitted by the runner, even when it reports executor_waiting.
    if (/^(?:(?:当前|原)请求已取消|(?:原用户|用户明示)时限已到)/.test(detail) || deadline) {
      return { verification, wait: { causes: [{ step: '运行', detail: deadline ? '原请求时限已到，已有结果仍可查看。' : detail, owner: '' }],
        next: '查看原运行报告及保留的结果。' } };
    }
    const session = readSessionExecution(runDir);
    const pendingTool = events.find(event => event.type === 'harness_start' && event.invoke_id
      && !events.some(other => other.type === 'harness_end' && other.invoke_id === event.invoke_id));
    if (pendingTool || findUnclosedGuardianBounds(events).length || unclosedAgentInvokeCount(events)
      || session && !acceptedSessionReport(runDir, session, events)
      || /^(?:原工具已发起|原工具的退出尚未确认|等待原设计调用)/.test(detail)) {
      const waiting = /^(?:原工具已发起|原工具的退出尚未确认|等待原设计调用)/.test(detail) ? detail : '尚未确认原调用已交回或退出。';
      return { verification, wait: { causes: [{ step: '原调用', detail: waiting, owner: '' }],
        next: '观察原运行，并核对原进程交回或退出的原件。' } };
    }
    if (verification && candidate && end.run_wait_kind === 'human' && detail.startsWith('独立核验未完成，')) {
      return { verification, wait: { causes: [{ step: '核验授权', detail: '现有授权内的核验结果已保留。需补充的条件见逐项缺证和关闭条件。', owner: '原授权方' }],
        next: '由原授权方核对缺证及所需权限。' } };
    }
    const published = candidate && [...events].reverse().find(event => event.type === 'work_unit_evidence'
      && event.candidate_sha256 === candidate && !!event.invoke_id);
    // A tool refused before spawn still appears in the verifier's signed inputs. Reached tools use their own end facts.
    const tools = new Map<WorkUnitToolObservation['operation'], { tool: WorkUnitToolObservation; at: number }>();
    const ends = new Map<string, number>();
    for (const [at, event] of events.entries()) {
      if (candidate && event.type === 'harness_end' && event.candidate_sha256 === candidate && event.work_unit_tool_result) {
        tools.set(event.work_unit_tool_result.operation, { tool: event.work_unit_tool_result, at });
        ends.set(event.work_unit_tool_result.invoke_id, at);
      }
    }
    if (published) try {
      const publishedAt = events.indexOf(published);
      const original = readExecutionRequestOriginal(runDir, published.invoke_id, events);
      const material = original && asRecord(original.request.context.workInput?.material.segments.at(-1));
      if (material && material.candidate_sha256 === candidate && Array.isArray(material.tools)) {
        for (const tool of material.tools as WorkUnitToolObservation[]) {
          const at = ends.get(tool.invoke_id) ?? publishedAt;
          if (at > (tools.get(tool.operation)?.at ?? -1)) tools.set(tool.operation, { tool, at });
        }
      }
    } catch { /* Leave the failed original linked through the run report. */ }
    const causes = [...tools.values()].flatMap(({ tool }) => !tool.successful && !tool.conclusive_failure ? [waitingToolCause(projectRoot, tool)] : []);
    const external = end.run_wait_kind === 'external' && causes.length > 0 && !causes.some(cause => cause.owner === '原授权方');
    if (!causes.length) {
      causes.push({ step: verification ? '独立核验' : '当前交付',
        detail: detail && !/[\r\n]/.test(text) ? detail : '仍缺当前候选的可复核结论，具体条件见原运行报告。',
        owner: verification ? '独立核验方' : '', original: undefined });
    }
    const next = '确认外部条件已恢复、原调用已结束后，按运行指引对原运行显式续作。';
    return { verification, wait: { causes, next: external ? next : '核对原运行报告中的停止原因和续接条件。' } };
  } catch { return undefined; }
}

function unchangedContinuationLines(projectRoot: string, feature: string, runId: string): string[] {
  const confirmed = (unit: string, id: string) => readWorkUnitExpectations(projectRoot, unit, id).continuationImpacts
    .filter(impact => !impact.affected_expectations.length).map(impact => impact.source_ref);
  const references = confirmed(feature, runId);
  if (!references.length) return [];
  try {
    const manifest = loadGoalRunManifestFromRun(projectRoot, runId, { feature });
    if (!isInitialDesignManifest(manifest)) return [];
    // A correction in an owned CU can supersede the design comparison for that message.
    const scopes = [...readWorkUnitOwnedRuns(projectRoot, manifest)].map(([unit, id]) => confirmed(unit, id));
    return references.filter(reference => scopes.every(scope => scope.includes(reference)))
      .map(reference => `独立设计对照确认后续消息不影响任何承诺。消息位置 \`${reference}\`。`);
  } catch { return []; }
}

/** One rendering for status text and goal-report.md. */
export function initialDesignDeliveryLines(delivery: InitialDesignDeliveryProjection, projectRoot?: string): string[] {
  const candidate = 'candidateSha256' in delivery.current_disposition ? delivery.current_disposition.candidateSha256 : undefined;
  const show = projectRoot && readInitialDesignPresentation(projectRoot, delivery.feature, delivery.run_id, typeof candidate === 'string' ? candidate : undefined);
  const wait = show ? show.wait : undefined;
  const role = show && show.verification ? '独立核验' : delivery.stage;
  const next = wait?.next ?? (show && ['HALTED', 'INTERRUPTED'].includes(delivery.status) ? '在原运行报告核对停止原因及后续条件。'
    : show && show.verification && delivery.next_action === 'construction' ? '继续独立核验原请求' : delivery.next_action);
  const results = 'workUnitResults' in delivery.current_disposition ? asRecords(delivery.current_disposition.workUnitResults) : [];
  const count = (status: string) => results.filter(item => item.status === status).length;
  return [
    `Goal ${delivery.feature} · run ${delivery.run_id}`,
    delivery.interruption ? `状态：运行器异常中断；交付完成：${delivery.complete}`
      : `状态：${delivery.completion_target === 'verification' ? '核验已完成' : delivery.status}；当前职责：${role}；`
        + (show && show.verification ? `核验完成：${delivery.completion_target === 'verification'}` : `交付完成：${delivery.complete}`),
    (wait || delivery.completion_target === 'verification') && results.length
      ? `独立结论：满足 ${count('satisfied')} 项，反例 ${count('counterexample')} 项，缺证 ${count('missing_evidence')} 项` : null,
    ...(projectRoot ? unchangedContinuationLines(projectRoot, delivery.feature, delivery.run_id) : []),
    delivery.independent_failure ? `独立调用失败：${delivery.independent_failure.summary}${delivery.independent_failure.original ? `；原件 ${delivery.independent_failure.original}/` : ''}` : null,
    delivery.current ? `当前执行：${JSON.stringify(delivery.current)}` : null,
    `累计调用：${delivery.activity.calls}；活跃时间：${delivery.activity.active_ms}ms`,
    delivery.last_invocation ? `最近调用：${delivery.last_invocation.invoke_id}；调用交回=${delivery.last_invocation.call_status}；结果可消费=${delivery.last_invocation.result_usable ?? '未核'}` : null,
    delivery.last_invocation?.questioning ? `独立质询：${delivery.last_invocation.questioning.blockers} blocker；${delivery.last_invocation.questioning.open_decisions} open_decision；来源=${delivery.last_invocation.questioning.source}` : null,
    `下一步：${next}`,
    delivery.interruption || wait ? null : `下一责任方：${show && show.verification ? '独立核验方'
      : [...new Set(delivery.current_disposition.completionBlocking.map(problem => problem.owner))].join('、') || delivery.stage}`,
    delivery.halt_reason ? `停止原因：${delivery.halt_reason}` : null,
    delivery.interruption ? `停止原因：${delivery.interruption}` : null,
    ...(wait ? wait.causes.map(cause => `${cause.step}待补：${cause.detail}${cause.owner ? `；负责方 ${cause.owner}` : ''}${cause.original ? `；原件 ${cause.original}` : ''}`)
      : [delivery.recovery ? `恢复信息：${JSON.stringify(delivery.recovery)}` : null]),
    ...(wait ? ['逐项独立结论及关闭条件见需求首页和原运行报告。'] : delivery.issues.map(issue => `待处理：${issue}`)),
  ].filter((line): line is string => !!line);
}

/** Write goal-report.json and its same-source Markdown, then rebuild the requirement home page. */
export function writeInitialDesignGoalReport(projectRoot: string, runDir: string, report: unknown): void {
  fs.writeFileSync(path.join(runDir, 'goal-report.json'), JSON.stringify(report, null, 2) + '\n');
  const record = asRecord(report);
  const lines = record?.kind === 'initial_design_delivery' ? initialDesignDeliveryLines(report as InitialDesignDeliveryProjection, projectRoot)
    : Object.entries(record ?? {}).map(([key, value]) => `${key}：${typeof value === 'string' ? value : JSON.stringify(value)}`);
  if (record?.kind === 'initial_design_delivery') {
    const disposition = asRecord(record.current_disposition);
    for (const row of asRecords(disposition?.workUnitResults)) {
      const status = row.status === 'satisfied' ? '满足' : row.status === 'counterexample' ? '反例' : '缺证';
      const number = typeof row.expectation_number === 'number' ? ` ${row.expectation_number}` : '';
      const refs = Array.isArray(row.evidence) ? row.evidence.filter((item): item is string => typeof item === 'string') : [];
      if (typeof row.actual === 'string') lines.push(`独立预期${number}（${status}）${row.actual}${refs.length ? `。原件 ${refs.join('、')}` : ''}`);
    }
  }
  try {
    const { constructionAuthorityNotes, constructionDesignAdjustments } = require('./work-unit-construction') as typeof import('./work-unit-construction');
    const events = loadAuthoritativeEvents(path.join(runDir, 'events.jsonl'));
    lines.push(...constructionDesignAdjustments(runDir, events).map(item =>
      `施工中的派生调整：${item.design_ref}：${item.change}${item.reason ? `（${item.reason}）` : ''}（来自作者交回 ${item.invoke_id}）`),
    ...constructionAuthorityNotes(runDir, events).map(item => `作者授权说明：${item.attempted}；${item.reason}（来自作者交回 ${item.invoke_id}）`));
  } catch { /* The report keeps its delivery lines when author returns are unreadable. */ }
  fs.writeFileSync(path.join(runDir, 'goal-report.md'),
    `# Goal 报告\n\n${lines.map(line => `- ${line.replace(/\n/g, ' ')}`).join('\n')}\n\n原始数据：[goal-report.json](goal-report.json)\n`);
  if (typeof record?.feature === 'string') {
    const { refreshRequirementHome } = require('./requirement-home') as typeof import('./requirement-home');
    refreshRequirementHome(projectRoot, record.feature);
  }
}

export function readInitialDesignWriteEvents(projectRoot: string, manifest: InitialDesignGoalManifest, current?: readonly GoalRunEvent[]): GoalRunEvent[] {
  const prior = manifest.successor_of && fs.existsSync(path.resolve(projectRoot, manifest.report_dir, 'manifest.json')) ? readOriginalDeliveryRuns(projectRoot, manifest)
    .filter(run => isInitialDesignManifest(run.manifest) && run.manifest.run_id !== manifest.run_id)
    .flatMap(run => run.events).sort((a, b) => String(a.ts).localeCompare(String(b.ts))) : [];
  return [...prior, ...current ?? loadAuthoritativeEvents(path.resolve(projectRoot, manifest.report_dir, 'events.jsonl'))];
}

export function resolveInitialDesignWriteRecovery(projectRoot: string, manifest: InitialDesignGoalManifest, events: readonly GoalRunEvent[],
  options: { emit?: (event: Record<string, unknown>) => void; forQuestioning?: boolean; authority?: Parameters<typeof unresolvedPhaseWrites>[2] } = {}) {
  const conflicts = unresolvedPhaseWrites(projectRoot, events, options.authority);
  const target = blueprintReviewPath(projectRoot, manifest.feature);
  const review = path.relative(projectRoot, target).replace(/\\/g, '/');
  const violation = conflicts.get(review);
  if (!violation) return { conflicts };
  conflicts.delete(review);
  if (conflicts.size) return { conflicts, review: { file: review, violation } };
  let produced: Record<string, unknown> | undefined;
  try {
    const before = readPhaseRecoveryFile(projectRoot, target).bytes;
    let inspected = inspectBlueprintReview(projectRoot, manifest.feature);
    if (options.emit && ['missing', 'stale'].includes(inspected.status) && !inspected.hasSourceErrors
      && (options.forQuestioning || !inspected.sourceGaps?.length)) {
      const materialized = materializeBlueprintReview(projectRoot, manifest.feature, {}, { requireTrustedSources: true });
      if (materialized.status === 'failed') return { conflicts, review: { file: review, violation, reason: materialized.reason } };
      inspected = inspectBlueprintReview(projectRoot, manifest.feature);
    }
    if (inspected.status !== 'current' || inspected.sourceGaps?.length) return { conflicts, review: { file: review, violation,
      readableForQuestioning: inspected.status === 'current' && !inspected.hasSourceErrors,
      reason: inspected.reason ?? (inspected.sourceGaps?.join('；') || inspected.status) } };
    if (options.emit) {
      const after = readPhaseRecoveryFile(projectRoot, target).bytes;
      if (!after) return { conflicts, review: { file: review, violation, reason: '展示文件在重建后缺失' } };
      const hash = (bytes: Buffer) => createHash('sha256').update(bytes).digest('hex');
      produced = { path: review, pre_sha256: before ? hash(before) : null, post_sha256: hash(after),
        recovered_pre_sha256: violation.before, recovered_observed_at: violation.observedAt };
    }
  } catch (error) {
    return { conflicts, review: { file: review, violation, reason: (error as Error).message } };
  }
  if (produced) options.emit?.({ type: 'phase_write_observed', phase: 'initial-design', producer: 'blueprint-review',
    feature: manifest.feature, produced: [produced] });
  return { conflicts };
}

function initialDesignWriteProblems(projectRoot: string, manifest: InitialDesignGoalManifest): CurrentDispositionProblem[] {
  const { conflicts, review } = resolveInitialDesignWriteRecovery(projectRoot, manifest, readInitialDesignWriteEvents(projectRoot, manifest));
  if (review) conflicts.set(review.file, { ...review.violation, restorable: false });
  return describePhaseWriteConflicts(conflicts).map(problem => review && problem.files?.includes(review.file)
    ? { ...problem, detail: `框架将在可信来源恢复后重建评审展示：${review.file}${review.reason ? `；${review.reason}` : ''}。` } : problem);
}

/** Root completion consumes the same design, CU and formal assembly facts as their own endpoints. */
type InitialDesignCompletionInput = { projectRoot: string; frameworkRoot: string; manifest: InitialDesignGoalManifest; observation?: InitialDesignObservation;
  currentCompletion?: WorkUnitCompletion };

function initialDesignComparisonProblem(input: InitialDesignCompletionInput): CurrentDispositionProblem[] {
  const { initialDesignComparisonKnowledgePending } = require('./independent-request-observations') as typeof import('./independent-request-observations');
  return initialDesignComparisonKnowledgePending(input.projectRoot, input.frameworkRoot, input.manifest) ? [{
    phase: 'component-design', owner: 'component-design', id: 'required_check_conclusion', action: 'verify', affects: 'completion', severity: 'BLOCKER',
    detail: '当前工程知识依据尚未取得有效的独立设计对照。',
  }] : [];
}

export function readInitialDesignCompletionDisposition(input: InitialDesignCompletionInput): CurrentDisposition {
  const writes = [...initialDesignWriteProblems(input.projectRoot, input.manifest), ...initialDesignComparisonProblem(input)];
  const current = input.currentCompletion?.runId === input.manifest.run_id ? input.currentCompletion
    : readWorkUnitCompletion(input.projectRoot, input.manifest.feature, input.manifest.run_id);
  return initialDesignDispositionFromRead(input, writes, current);
}

function initialDesignDispositionFromRead(input: InitialDesignCompletionInput, writes: CurrentDispositionProblem[],
  current: ReturnType<typeof readWorkUnitCompletion>): CurrentDisposition {
  if (current) return writes.length ? { ...current, ...resolveCurrentDisposition({ endpoint: 'request', phases: [],
    additionalProblems: [...writes, ...current.problems] }) } : current;
  const observed = input.observation ?? readInitialDesignDelivery(input);
  if (observed.request) {
    const ready = observed.kind === 'construction';
    return resolveCurrentDisposition({ endpoint: 'request', phases: [], additionalProblems: [...writes, {
      phase: ready ? 'construction' : 'component-design', owner: ready ? 'construction' : 'component-design',
      id: ready ? 'required_check_conclusion' : 'execution_scope', action: ready ? 'verify' : 'repair', affects: 'completion', severity: 'BLOCKER',
      detail: ready ? '当前工作单元尚未取得同候选施工证据。' : observed.issues.join('；'),
    }] });
  }
  const problems: CurrentDispositionProblem[] = [...writes, ...(observed.disposition?.problems ?? [])];
  if (!observed.disposition) problems.push(...resolveCurrentDisposition(readCurrentDispositionInput({ endpoint: 'design', projectRoot: input.projectRoot,
    blueprintPath: observed.blueprintPath, blueprint: undefined, blueprintIssues: observed.blueprintIssues ?? [], phase: 'component-design' })).problems);
  const rejection = observed.candidateRejection;
  if (['author', 'decompose', 'scope'].includes(observed.kind) && (rejection || !observed.disposition?.completionBlocking.length)) problems.push({
    phase: 'component-design', id: 'execution_scope', action: 'repair', affects: 'completion', severity: 'BLOCKER', owner: 'component-design',
    detail: observed.issues.join('；') || '原请求的设计/CU工作尚未交回。',
    files: [path.relative(input.projectRoot, rejection ? observed.candidatesPath : observed.blueprintPath).replace(/\\/g, '/')],
    ...(rejection ? { evidence: [rejection.code, 'sha256:' + createHash('sha256').update(rejection.detail).digest('hex')] } : {}) });
  const ready = observed.progression?.readySet;
  for (const unit of ready?.units ?? []) {
    const feature = deriveChangeUnitFeatureId(unit.changeUnit.blueprint_id, unit.changeUnit.change_unit_id);
    const current = unit.completion.currentDisposition;
    if (current) problems.push(...current.problems.map(problem => ({ ...problem, detail: `${feature}：${problem.detail}` })));
    if (unit.completion.state !== 'VALID' && !current?.completionBlocking.length) problems.push({ phase: 'construction', id: 'required_check_conclusion',
      action: 'verify', affects: 'completion', severity: 'BLOCKER', owner: feature, detail: `${feature} completion=${unit.completion.state}：${unit.completion.reasons.join('；')}` });
  }
  if (ready?.allCompleted) {
    try {
      const original = loadCanonicalComponentClosure(input.projectRoot, input.manifest.feature);
      const closure = validateComponentClosure(original.closure, input.projectRoot, input.manifest.feature);
      if (!closure.currentDisposition) throw new Error(closure.issues.map(issue => issue.message).join('；') || '缺当前组装核验结论');
      problems.push(...closure.currentDisposition.problems);
    } catch (error) {
      problems.push({ phase: 'component-closure', id: 'required_check_conclusion', action: 'verify', affects: 'completion', severity: 'BLOCKER', owner: 'component-closure',
        detail: `原请求的正式组装原件尚不可核验：${String(error)}` });
    }
  }
  return resolveCurrentDisposition({ endpoint: 'request', phases: [], additionalProblems: problems });
}

/** One original-request projection for status/monitor/assess; none of those consumers schedule work. */
export function projectInitialDesignDelivery(input: { projectRoot: string; frameworkRoot: string; manifest: InitialDesignGoalManifest;
  currentCompletion?: WorkUnitCompletion; currentReadySet?: ChangeUnitReadySet }): InitialDesignDeliveryProjection {
  const { projectRoot } = input;
  const manifest = currentOriginalDelivery(projectRoot, input.manifest);
  const runDir = path.resolve(projectRoot, manifest.report_dir);
  const events = loadEventsJsonlStrict(path.join(runDir, 'events.jsonl'));
  if (events.corruptLines.length) throw new Error('[initial-design] corrupt original request events');
  const sealedEnd = completedDesignRunEnd(filterAuthoritativeEvents(events.events));
  const end = sealedEnd ?? resolveEffectiveRunEnd(events.events);
  const designEnd = asRecord(end)?.completion_target === 'design';
  const source = designEnd ? readInitialDesignSource(projectRoot, input.frameworkRoot, manifest) : undefined;
  const designOnly = source?.intake?.design_intent?.design_only === true && !source.originGap;
  // Derive the authoritative engineering facts first. Reuse its current readiness only for this progress projection.
  const currentCompletion = input.currentCompletion?.runId === manifest.run_id ? input.currentCompletion : undefined;
  let projectedReadySet = currentCompletion && input.currentReadySet;
  const current = designOnly ? undefined : currentCompletion ?? readWorkUnitCompletion(projectRoot, manifest.feature, manifest.run_id, undefined,
    readySet => { projectedReadySet = readySet; });
  const observed = readInitialDesignDeliveryFromRead({ projectRoot, frameworkRoot: input.frameworkRoot, manifest }, projectedReadySet);
  const comparisonProblems = initialDesignComparisonProblem({ ...input, manifest, observation: observed });
  const writeProblems = [...initialDesignWriteProblems(projectRoot, manifest), ...comparisonProblems];
  const designReady = designOnly && (observed.kind === 'decompose' && observed.disposition?.completionEligible
    || observed.kind === 'construction' && observed.request?.frame === 'small'
      && compactPublicationBound(initialDesignRequestOptions(projectRoot, input.frameworkRoot, manifest)));
  const currentDisposition = designReady
    ? resolveCurrentDisposition({ endpoint: 'request', phases: [],
      additionalProblems: [...writeProblems, ...(!observed.request ? observed.disposition?.problems ?? [] : [])] })
    : initialDesignDispositionFromRead({ ...input, manifest, observation: observed }, writeProblems, current);
  const disposition = end && 'run_disposition' in end && typeof end.run_disposition === 'string' ? end.run_disposition : undefined;
  const waitKind = end && 'run_wait_kind' in end && typeof end.run_wait_kind === 'string' ? end.run_wait_kind : undefined;
  const activity = readOriginalDeliveryActivity(projectRoot, manifest)!;
  const execution = resolveOriginalDeliveryExecution(projectRoot, manifest, activity.runs);
  const pending = execution.request && !acceptedSessionReport(execution.runDir, execution.request) ? execution.request : undefined;
  const active = observed.progression?.activeRun;
  const currentInvoke = [...execution.events].reverse().find(event => event.type === 'agent_invoke_start'
    && !execution.events.some(end => end.type === 'agent_invoke_end' && end.invoke_id === event.invoke_id));
  const currentPhase = pending?.request.context.phase ?? currentInvoke?.phase;
  const lastEnd = [...execution.events].reverse().find(event => event.type === 'agent_invoke_end' && event.invoke_id);
  let lastInvocation: InitialDesignDeliveryProjection['last_invocation'];
  if (lastEnd?.invoke_id) {
    lastInvocation = { invoke_id: lastEnd.invoke_id, ...(lastEnd.phase ? { phase: String(lastEnd.phase) } : {}),
      call_status: String(lastEnd.status ?? 'unknown'), result_usable: null };
    if (String(lastEnd.phase).includes('questioning')) {
      const usable = latestUsableDesignQuestioning(execution.runDir, [String(lastEnd.phase)], projectRoot, execution.events);
      const matches = usable.original?.invokeId === lastEnd.invoke_id;
      lastInvocation.result_usable = matches && !!usable.result;
      if (matches && usable.result && usable.original) {
        const items = asRecords(usable.result.items);
        lastInvocation.questioning = { blockers: items.filter(item => item.disposition === 'blocker').length,
          open_decisions: items.filter(item => item.disposition === 'open_decision').length,
          source: path.relative(projectRoot, usable.original.source).replace(/\\/g, '/') };
      }
    }
  }
  const executing = !!pending || !!currentInvoke || execution.control?.owner?.state === 'active';
  const engineeringComplete = currentDisposition.completionEligible && ('workUnitResults' in currentDisposition || end?.status === 'COMPLETED')
    && (!designEnd || designReady);
  const previousPublication = (end as { publication?: InitialDesignDeliveryProjection['publication'] } | undefined)?.publication;
  const publicationCompletion = !(sealedEnd && !previousPublication) && (engineeringComplete || previousPublication || !executing && end?.status === 'HALTED')
    ? readPublicationCompletion(initialDesignRequestOptions(projectRoot, input.frameworkRoot, manifest)) : undefined;
  const complete = engineeringComplete && (!publicationCompletion?.required || publicationCompletion.complete);
  const verificationEnd = end?.status === 'COMPLETED' && asRecord(end)?.completion_target === 'verification';
  const verificationEnded = verificationEnd && 'verificationComplete' in currentDisposition && currentDisposition.verificationComplete === true;
  const sealedPublicationChanged = !!sealedEnd && !!publicationCompletion?.required && !publicationCompletion.complete;
  const sealedKnowledgeChanged = !!sealedEnd && (comparisonProblems.length > 0 || current?.knowledgeRecheckNeeded === true);
  const activePublication = publicationCompletion?.result ?? previousPublication;
  const publication = sealedPublicationChanged ? {
    ...activePublication, status: 'waiting' as const,
    reason: publicationCompletion?.result?.reason ?? '原请求已交付，当前出版原件或同版结论已变化。',
    unlock_condition: '原交付事实仍可查询。恢复原交付原件可核对原结论的当前适用性；需要交付新版本时，请按新请求办理。',
    next_command: undefined,
  } : activePublication;
  const stage = observed.kind === 'scope' || complete || verificationEnd ? 'construction'
    : comparisonProblems.length && ['construction', 'decompose'].includes(observed.kind) ? 'questioning' : observed.kind;
  const failure = complete ? undefined : independentCallFailure(events.events, manifest.adapter);
  // An unsuperseded runner crash keeps its own status; its first-hand error is the stop reason.
  const interrupted = !complete && !verificationEnded && end?.status === 'INTERRUPTED';
  const crash = asRecord(end)?.error;
  const interruption = interrupted ? `运行器异常中断${typeof crash === 'string' && crash ? `：${crash}` : ''}` : undefined;
  return { kind: 'initial_design_delivery', feature: manifest.feature, run_id: manifest.run_id,
    status: complete || verificationEnded ? 'COMPLETED' : interrupted ? 'INTERRUPTED' : sealedEnd || end?.status === 'HALTED' ? 'HALTED' : 'RUNNING', stage, complete,
    ...(verificationEnded ? { completion_target: 'verification' as const } : {}),
    ...(typeof end?.halt_reason === 'string' ? { halt_reason: end.halt_reason } : {}),
    ...(interruption ? { interruption } : {}),
    ...(end && 'recovery' in end && end.recovery && typeof end.recovery === 'object' ? { recovery: end.recovery as Record<string, unknown> }
      : end && disposition ? { recovery: { run_disposition: disposition,
        ...(waitKind ? { run_wait_kind: waitKind } : {}),
        ...('halt_guidance' in end ? { halt_guidance: end.halt_guidance } : 'error' in end ? { halt_guidance: end.error } : {}) } } : {}),
    ...(executing ? { current: { feature: execution.manifest.feature, run_id: execution.manifest.run_id,
      ...(currentPhase ? { phase: String(currentPhase) } : {}), ...(pending?.request.context.user_deadline_at ? { deadline: pending.request.context.user_deadline_at } : {}) } } : {}),
    issues: currentDisposition.reasons,
    current_disposition: currentDisposition,
    activity: { calls: activity.calls, active_ms: activity.active_ms },
    ...(lastInvocation ? { last_invocation: lastInvocation } : {}),
    ...(publication ? { publication } : {}),
    next_action: verificationEnded ? 'verification_completed' : complete ? 'delivery_completed' : sealedPublicationChanged || sealedKnowledgeChanged ? 'new_request' : interrupted ? 'inspect_interruption' : pending ? 'execute_signed_request'
      : publication?.status === 'waiting' || publication?.status === 'needs_owner' ? 'resume_publication' : active ? 'resume_active' : stage,
    event_count: activity.events.length,
    ...(failure ? { independent_failure: failure } : {}),
  };
}
