#!/usr/bin/env ts-node
import { goalStatusWaitCommand,DEFAULT_GOAL_WAIT_TIMEOUT_MS } from './utils/goal-status-wait';
import { adapterModelBinding,dshManagedPreflightFailure,freezeModelPin,independentVerifierSelection,launchModelPin,modelMismatchInEvents,rebindTaskModel } from './utils/adapter-model';
import { isDesignQuestioningWriteRecovery } from './utils/design-repair-unattended';
import { issueSessionExecution, writePhaseExecutionRequestMaterial, resignSessionExecution, readSessionExecution, inspectSessionExecutionBeforeRuntime, executionRequestForInvoke, readExecutionRequestOriginal, sessionExecutionForInvoke, readHandoffMaterial, acceptedSessionReport, handbackInvocationCompleted, acceptSessionExecution, readPhaseBinding, type IssuedSessionExecution, type SessionExecutionReport } from './utils/session-execution-handoff';
import { cleanReadonlyWriteWindow, hasReadonlySnapshotScope, readIndependentProcessOutcome, rejectedExtensionVerifierKnowledgeDrift, sessionExecutionTransportInstructionSuffix, sessionToolEventsLogPath, verifiedReadonlyReturn } from './utils/session-execution-handoff';
import { managedDshPreflightSession, observeWorkUnitProviderSession, rebuildWorkUnitExecutionContext, workUnitFeedbackDelivered, type WorkUnitInput } from './utils/goal-phase-executor';
import { launchStandaloneRequestWorker, spawnIndependentWorker } from './utils/goal-worker-launch';
import { phaseBindingCapture } from './utils/session-execution-handoff';
import { invocationCompleted,invocationEndFacts,invocationWaitingDetail,managedDshPreflightDetail } from './utils/invocation-completion';
import { storyReviewAccessForInvocation, storyReviewCapability } from './utils/story-review-access';

function recoverableProviderSessionFailure(context: WorkUnitExecutionContext, result: Pick<GoalPhaseExecutorResult, 'nativeSessionRebuildReason'>): boolean {
  return !!context.provider_session_id && isRecoverableProviderSessionReason(result.nativeSessionRebuildReason);
}
/** Fixed transport backoff for model-API drops/429 (P0-D schedule); a tool-level retry, not a configurable work quota. */
const TRANSIENT_API_BACKOFF_MS = [5_000, 15_000, 45_000] as const;

function latestProviderSessionCanRebuild(runDir: string, events: readonly GoalRunEvent[]): boolean {
  const end = [...events].reverse().find(event => event.type === 'agent_invoke_end');
  const original = end?.invoke_id ? executionRequestForInvoke(runDir, end.invoke_id) : null;
  const reason = end && (end as Record<string, unknown>).nativeSessionRebuildReason;
  return !!original && typeof reason === 'string' && recoverableProviderSessionFailure(original.request.context, { nativeSessionRebuildReason: reason });
}
function explicitUserContinuation(forceResume: boolean, events: readonly GoalRunEvent[]): boolean {
  if (!forceResume) return false;
  const restart = events.map(event => event.type === 'supervisor_restart').lastIndexOf(true);
  return restart < 0 || events.slice(restart + 1).some(event => event.type === 'run_start' || event.type === 'resume');
}

import { resumeIssuedSessionOwner } from './utils/goal-run-control';
import { resolveTaskAutomationPolicy } from './utils/runtime-policy';
import { signedExtensionResourcePaths } from './utils/extension-requests';
import { bindExtensionAuthorMaterials,captureExtensionAuthorSelection,publishExtensionAuthorRequest,publishExtensionVerifierRequest } from './utils/extension-author-issuance';
import { validateProjectRelativePath,isInsideProjectRoot } from './utils/project-relative-path';
import type { GoalRunEvent } from './utils/goal-runner-phase';
import { executionCompletionPhases, type ExecutionScope } from './utils/execution-scope';
import { featureFilePath } from '../config';
import { assertGoalDeliveryCliOptions, designDeliveryNextStep, designSourceFrontDoorResult, explicitRequestVerificationPhases, isRequestVerificationPhase, prepareDesignDeliverySource } from './utils/design-delivery-entry';
import { CompactBlueprintOwnershipConflict } from './check-component-blueprint';
import { prepareDesignRequestWithSource,publicationAcquisitionRequired,readDesignGoalOrigin,type PreparedDesignRequest } from './utils/automatic-request';
// ============================================================================
// Goal work-unit runtime — current obligations with fenced native sessions
// ============================================================================
// Usage (from repo root or instance root):
//   cd framework/harness && npx ts-node scripts/goal-runner.ts \
//     --feature <f> --requirement "..." --adapter claude \
//     [--start spec] [--end testing] [--dry-run] [--resume <run-id> --feature <f>]
// ============================================================================

import * as fs from 'fs';
import * as path from 'path';
import * as YAML from 'yaml';
import { randomUUID } from 'crypto';
import { findInitialDesignRun,initialDesignVerificationOnly,assertOriginalDeliveryEndpoint,assertExistingCompactRequestBlueprint,assertNewCompactRequestBlueprint,prepareInitialDesignRun,readInitialDesignDelivery,readInitialDesignCompletionDisposition,readInitialDesignWriteEvents,resolveInitialDesignWriteRecovery,projectInitialDesignDelivery,readDeliveredInitialDesign,independentCallFailure,writeInitialDesignGoalReport,initialDesignAuthorInstruction,initialDesignInvocationLabel,validateInitialDesignInvocation,prepareInitialDesignDraft,initialDesignRequestOptions,readInitialDesignRequest,readInitialDesignSource,initialRequestTestWrites,initialRequestWriteTargets,initialDesignCandidateRejection,initialDesignRevisionBound,unresolvedDesignCorrectionFeedback,initialDesignComparisonFeedbackDelivered,type InitialDesignObservation,type InitialDesignDeliveryProjection } from './utils/initial-design-delivery';
import { compactPublicationBound,DESIGN_PUBLICATION_AUTHOR,DESIGN_PUBLICATION_VERIFIER,deliverDesignPublication,describeDesignPublication,prepareDesignPublication,publicationArchivePending,publicationConstructionReleased,publicationInvocationGuard,publicationInvocationMatches,reusablePublicationHandback,readPublicationFeedback,submitPublicationResponse,type DesignPublicationResult,type PublicationExecutor,type PublicationFeedback,type PublicationResponse } from './utils/design-publication';
import {
currentDesignPublication,deliveryDesignHalt,readOriginalDeliveryActivity,readOriginalDeliveryRuns,originalDeliveryForManifest,resolveOriginalDeliveryExecution,
type DeliveryExternalWait
} from './utils/delivery-origin';
import { writeCanonicalComponentClosure } from './check-component-closure';
import { isInitialDesignManifest,loadGoalRunManifestFromRun,hasBuildInstallVerificationPhase,verificationInstallSwitchPresent,type InitialDesignGoalManifest,type GoalRunManifest } from './utils/goal-manifest';
import { loadCanonicalBlueprint,componentBlueprintPath } from './utils/component-blueprint-path';
import { stableAddressIndex } from './utils/blueprint-addressing';
import { asRecord, asRecords } from './utils/component-blueprint-model';
import { blueprintReviewPath,materializeBlueprintReview,verifiedBlueprintReviewPreimage } from './utils/blueprint-review-materialization';
import {
REQUEST_EXPECTATIONS_PHASE,DESIGN_COMPARISON_PHASE,independentRequestSources,independentExpectationsInstruction,independentExpectationProblems,
independentComparisonMaterial,independentNativeFinal,readIndependentRequestExpectations,readIndependentDesignComparison,requestImageInputs,requestSourceFiles,
continuationSourceBindings,isRelatedUserContinuation,initialDesignComparisonKnowledgePending,type RequestSource
} from './utils/independent-request-observations';
import { bindDesignRequestBlueprint } from './utils/automatic-request';
import { acceptChangeUnitDecomposition,deriveDesignPreparationReadiness } from './utils/change-unit-design-preparation';
import { matchesAcceptedChangeUnitCandidate,rebindQuestionedChangeUnitCandidates,type ChangeUnitCandidateInput } from './utils/change-unit-provider-boundary';
import { deriveChangeUnitBlockers } from './utils/change-unit-blockers';
import { spawn } from 'child_process';
import minimist from 'minimist';
import { loadFrameworkConfig, componentIndexPath, featurePhaseReportsDir, featureDir, featureArtifactPath, receiptDirPath, relFeatureFile, relFeaturesDir } from '../config';
import { detectRepoLayout,type RepoLayout } from '../repo-layout';
// M5A §4.3：逻辑 featureId → 物理相对路径唯一 SSOT（goal-runs 等路径必须经它展开）
import { featureRelativePath,tryParseCuFeatureId } from './utils/feature-identity';
import { CONSTRUCTION_AUTHOR, CONSTRUCTION_VERIFIER, publicationOwnerResponse, readConstructionPublicationResponse, readConstructionPublicationVerification, runWorkUnitConstruction, type WorkUnitDesignFeedback } from './utils/work-unit-construction';
import { currentWorkUnitFiles, issuedToolOutputs, requestedUnitTestWrites, runWorkUnitTool, unitTestModules, workUnitToolCurrent, type WorkUnitToolOperation } from './utils/work-unit-tools';
import { namedStepReportDir } from './utils/standalone-report-dir';
import { releasedToolTargets, readReplyObject, readWorkUnitCompletion, readWorkUnitConstructionEvidence, readWorkUnitExpectations, readWorkUnitOwnedRuns, workUnitDeviceScreenshots,
  workUnitKnowledgeBasePhases, workUnitKnowledgePhases, type WorkUnitCompletion } from './utils/work-unit-completion';
import type { ChangeUnitReadySet } from './utils/change-unit-ready-set';
import { STEPS_FILE_CONTRACT } from './utils/adhoc-derive-helpers';
// d9e4b7c1 T2：device_test 缺陷进回修环——evidence schema/路径、权威 trace 二次核验、根/级联三分
import {
decide,
NO_AUTHORITY,
runDispositionFields,withRunDisposition
} from './utils/adjudication';
import { assessLivenessBeacon,readLivenessBeacon,writeLivenessBeacon } from './utils/liveness-beacon';
// plan a7c3e9d2：作者前置输入 formatter（文件路径 / 函数名 / 签名 / 标题与主干 extension-runtime.ts 对齐）
import { preparePhaseExtensionInputs, readExtensionVerifierKnowledge, renderExtensionVerifierKnowledge, onlyExtensionVerifierKnowledgeDrift } from './utils/extension-runtime';
import { assembleKnowledge, FEATURE_AUTHOR_AT, featureExtensionBindingSegment, renderKnowledge, isExtensionKnowledgeVerifierPhase,
  observesVerifierExtensionManagement, readSignedExtensionVerifierKnowledge, extensionVerifierKnowledgeFiles } from './utils/knowledge-context';
import { readRunBoundContracts } from './utils/capability-resolution';
import { SpecLoader } from './utils/spec-loader';
import { runCapabilityPreflight,emitHarnessPreflightGap } from './utils/capability-preflight';
import type { HarnessResolvedProfile } from './utils/types';
import { resolveWorkflowSpec } from '../workflow-loader';
import { loadLocalConfig as loadFrameworkLocalConfig,warnRetiredModelAlternatives } from './utils/framework-local-config';
import { designRepairInvokeLabel, designRepairSignature, designRepairInputFingerprint, designRepairTarget, designWorkSnapshot, recordDesignRepairInvocation, DESIGN_REPAIR_CONTRACT_DOC, runUnattendedDesignRepair, type DesignRepairInvokeOutcome, type DesignRepairPurpose, type DesignRepairInvocationGuard, type DesignRepairBriefLike, type UnattendedDesignRepairResult } from './utils/design-repair-unattended';
import { type FeaturePhase, type GoalRunStatus, type HarnessVerdict } from './utils/phase-transition-policy';
import { stableStringify } from './utils/evidence-bytes';
import { asChangeUnitArtifact, deriveChangeUnitFeatureId, enumerateCanonicalChangeUnits, loadCanonicalChangeUnit } from './utils/change-unit-path';
import { blueprintRefAddress } from './utils/change-unit-model';
import { deliveryToolExclusions, isProductTarget, namedRequestPaths, readInstalledVerificationTarget, readBuiltCandidateInstallationGrant, type RequestIntake } from './utils/request-intake';
import { phaseRequiresDevice } from './utils/phase-device-requirement';
import type { ToolSubject } from './utils/work-unit-tools';
import { requestBuildInputRoots } from './utils/request-execution-inputs';
import { readProjectStructure } from './utils/project-structure';
import { limitToScope, requestedScope } from './utils/diff-scope';
import { parseScope, type StatedModules } from './utils/scope-parser';
import { collectDeviceScopeIds, collectUnitScopeIds } from './utils/acceptance-layering';
import { BlueprintContentError, selectBlueprintRequestContent, selectBlueprintSkillContent } from './utils/blueprint-skill-projection';
import type { AcceptanceSpec } from './utils/types';
import { diagnoseDesignAuthority,diagnoseBlueprintSkillAuthority,blueprintSourceRefFiles } from './utils/blueprint-skill-projection';
import { requiredSummaryCheckGaps,renderCurrentDisposition,type CurrentDisposition } from './utils/check-disposition';
import { LEGACY_FEATURE_PHASE_ORDER } from './utils/runtime-policy';
import { assertSupportedGoalRunHistory, computeManifestIdentityFields, diffManifestIdentityFields, loadGoalManifestFile, loadGoalManifestDefinition, newRunId, resolveGoalReportDir, resolveRawRunInput, resolveRequirementInput, type RawRunInput, overrideAuthorizedIdentityFields, parseUserDeadlineAt, writeGoalManifest, type GoalManifest, RUN_ADAPTER_PROVENANCES, type RunAdapterProvenance } from './utils/goal-manifest';
import { assertGoalRunAttachable, decideRunContinuation, deliveryCycleView, resolveEffectiveScopeSource, evaluateFreshRunContinuation, loadEffectiveExecutionScope, inspectGoalRunCreationFiles, normalizeRelatedPath, readRecordedRelatedHashes, type ContinuationCallFacts, type RunContinuationDecision } from './utils/goal-run-creation';

// openspec device-readiness-and-completion t3：设备就绪门（独立异步门，排在 capability
// gate 之后、agent_invoke_start 之前；未 READY 不调 agent）
import { runDeviceReadinessGate } from './utils/device-readiness-gate';
import {
type ConditionProbeResult
} from './utils/condition-wait';
import { defaultProcessProbe } from './utils/device-session';
import {
generateGoalReportJson,
writeGoalReport,
type GoalPhaseOutcome,
} from './utils/goal-report-generator';
import { DSH_CONTEXT_WINDOW_REBUILD_REASON, invokeAgentHeadless, agentEventsLogPath, isRecoverableProviderSessionReason, providerSessionRebuildReason,
  providerSessionUnavailableReason, readInvokeFinalText, resolveHeadlessInvokePlan, supportsNativeReadonlyInvocation, supportsProviderSessionResume } from './utils/agent-invoke';
import {
createWorkUnitExecutionContext,
workUnitExecutionInputs,
workUnitExecutionRole,DetachedGoalPhaseExecutor,
validateWorkUnitExecutionContext,
type GoalPhaseExecutor,
type GoalPhaseExecutorResult,
type WorkUnitExecutionContext,
type WorkUnitExecutionControls
} from './utils/goal-phase-executor';
import { createHash } from 'crypto';
import {
resolveInvokeHardCliFailure
} from './utils/agent-invoke';
import { readExecutionActivity, filterAuthoritativeEvents, loadAuthoritativeEvents, invocationOutputLogPath, loadEventsJsonl, resolveEffectiveRunEnd, rebuildOutcomesFromEvents, loadEventsJsonlStrict, phaseInvocationStart } from './utils/goal-runner-phase';
import { awaitGuardianGone, identifyWithRetry, pidExists, reconcileGuardianOwnership, terminateGuardianProcessOnly } from './utils/goal-containment-reconcile';
import { isGoalHeadlessEnv, MAISON_GOAL_MODEL_PIN_ENV } from './utils/phase-state';
import { REPAIR_DECLINE_GATE_PREFIX, type RepairCandidate } from './utils/repair-candidates';
import { CONSTRUCTION_PRODUCT_DOMAIN_SOURCE, agentInstructionFiles, isAgentInstructionPath, resolveRepairResponsibility, repairResponsibilityContext, workUnitExtensionControlRoot } from './utils/repair-responsibility';
import { loadGoalCapability } from './utils/goal-adapter-capability';
import type { GoalExecutionAuthorization } from './utils/goal-phase-runtime';
import { reconcileRunAdapter } from './utils/goal-preflight';
import {
FEATURE_LOCK_NAME,
RUN_LOCK_NAME,
formatLockBlocker,
isLockStale,
isPidAlive,
readLockRecord,
releaseLock,
setLockEpoch,
touchLock,
tryAcquireLock,
type LockRecord,
} from './utils/goal-run-lock';
import { acceptRuntimeHandoff, waitingForOtherHandoffOwner, yieldRuntimeHandoff } from './utils/goal-handoff';
import {
assertFencedOwner,
casAcquireRunOwner,
ensureRunControl,
forceTakeoverRunOwner,
markExpiredSessionOrphaned,
readRunControl,
releaseRunOwner,
renewSessionLease,
type RunFenceToken,
type RunOwnerKind,
} from './utils/goal-run-control';
import { applyManifestCliOverrides, validateManifestCliOverrides, normalizeAdapterModelCliValue, resolveFinalModelPin, type ManifestCliArgv } from './utils/goal-manifest-cli';
import {
loadProgressContext,
projectGoalProgress,
shouldThrottleSnapshot,
writeProgressSnapshotAtomic,
type ProgressWriterState,
} from './utils/goal-progress';
import {
compareRelatedInputSnapshots,
buildEffectiveBlockerSignature,evaluateCompletionProgress,nativeCompileDiagnosticRefs,dispositionFacts,problemIdentity,type CompletionEvaluation,
snapshotArtifacts,
type ArtifactSnapshot,
type FailureKind
} from './utils/goal-failure-classifier';
import { capturePhaseInvocationSnapshot, classifyPhaseInvocationChanges, phaseWriteWindows, invocationWriteConflicts, hasConfirmedPhaseWriteViolation, hasRestoredPhaseWriteViolation, hasSignedPhaseInputDrift, readInvocationWritePaths, readPhaseRecoveryFile, resolvePhasePathOwnership, unresolvedPhaseWrites, type PhaseWriteBoundaryResolution } from './utils/phase-write-boundary';
// plan f4c8d2b7 t6：ut 阶段 prompt 注入机器产物格式契约（路径解析自 skill-assets SSOT）
import { renderUtFormatContractLines } from './utils/ut-template-paths';

/**
 * A single result the user asked to have delivered, without naming files, writes the product layer minus protected
 * paths; a CU, a verification-only or design-only request and one that names its files keep the original boundary
 * (plan 0dad87e7 §3.3).
 */
export function releasesProductLayer(input: { unit: boolean; original: boolean; verifyOnly: boolean; phases: readonly string[];
  intake?: { design_intent?: { design_only?: boolean }; control?: { exempt?: boolean }; explicit_targets?: readonly unknown[]; targets?: readonly unknown[] } }): boolean {
  const { intake } = input;
  return !input.unit && input.original && !input.verifyOnly && !intake?.design_intent?.design_only && !intake?.control?.exempt
    && (!input.phases.length || input.phases.includes('coding')) && !intake?.explicit_targets?.length && !intake?.targets?.length;
}

/** The construction author's write domains; a declared product layer is a directory before its first file exists. */
export function constructionAuthorDomains(projectRoot: string, owner: string, targets: readonly string[], layerDirs: readonly string[],
  testWrites: ReadonlyArray<{ path: string; match: 'exact' | 'prefix' }>, requirementsRoot?: string): PhaseWriteBoundaryResolution['domains'] {
  return [...targets.map(file => ({ owner, kind: 'source' as const, path: file,
    match: layerDirs.includes(file) || fs.statSync(path.resolve(projectRoot, file), { throwIfNoEntry: false })?.isDirectory() ? 'prefix' as const : 'exact' as const,
    source: CONSTRUCTION_PRODUCT_DOMAIN_SOURCE, ...(requirementsRoot ? { excludedPrefixes: [requirementsRoot] } : {}) })),
  ...testWrites.map(item => ({ owner, kind: 'source' as const, path: item.path, match: item.match, source: 'requested unit tests' })),
  // The ad-hoc device tool's staging directory holds the author's self-check steps and scratch: workspace, never a product change.
  { owner, kind: 'phase_workspace' as const, path: path.posix.dirname(STEPS_FILE_CONTRACT.recommended_write_path), match: 'prefix' as const,
    source: 'ad-hoc device self-check workspace' }];
}

function workUnitControlPaths(projectRoot: string): string[] {
  const configuredBundle = loadFrameworkConfig(projectRoot).paths.agent_bundle_root;
  return ['.git', '.codex', '.cursor', '.claude', '.cac', '.opencode', '.dsh', '.agents', '.mcp.json', '.npmrc', '.ohpmrc', '.netrc',
    ...agentInstructionFiles, ...(configuredBundle ? [configuredBundle] : [])];
}

/** File instructions stay independent of module corrections. */
function authorRequestPaths(projectRoot: string, text: string) {
  const named = [...namedRequestPaths(projectRoot, text)];
  return { excluded: named.filter(([, item]) => item.write === 'excluded').map(([file]) => file),
    only: named.filter(([, item]) => item.write === 'only').map(([file]) => file) };
}

/** Only explicitly written, valid lists in a user's direct correction can replace earlier lists. */
function correctedModuleLists(text: string, parsed: ReturnType<typeof parseScope>): Partial<StatedModules> | undefined {
  if (!/^[ \t]*(?:请\s*)?(?:明确\s*)?(?:(?:更正|纠正|修正|调整|修改|变更|更新)\s*(?:原请求|本请求|本单|本次|Scope|模块范围)|(?:Scope|模块范围)\s*(?:更正|改为|调整|更新))/iu.test(text)
    || !parsed.rawYaml || parsed.error?.kind === 'invalid_yaml') return undefined;
  const declared = asRecord(YAML.parse(parsed.rawYaml));
  if (!declared) return undefined;
  const result: Partial<StatedModules> = {};
  for (const field of ['in_scope_modules', 'out_of_scope_modules'] as const) {
    if (!Object.prototype.hasOwnProperty.call(declared, field)) continue;
    const value = declared[field];
    if (!Array.isArray(value) || !value.every(name => typeof name === 'string' && name.trim())) return undefined;
    result[field] = value.map(name => name.trim());
  }
  return Object.keys(result).length ? result : undefined;
}

/** The two writers consume the same actual original sources and accepted native module corrections. */
function authorModuleScopes(projectRoot: string, frameworkRoot: string, blueprintId: string,
  requirement: string, request?: PreparedDesignRequest, original?: InitialDesignGoalManifest, sources?: readonly RequestSource[]) {
  const intake = request?.intake?.user_control_verified !== false ? request?.intake : undefined;
  const nativeRef = (id: string) => `native:${intake?.session_id}#${id}`;
  const nativeOriginal = intake && { source_ref: nativeRef(intake.user.id), text: intake.user.text };
  const originalSources = sources?.filter(source => !source.continuation)
    ?? [ ...(nativeOriginal ? [nativeOriginal] : []),
      ...(!nativeOriginal || stableStringify(requestedScope(requirement)) !== stableStringify(requestedScope(nativeOriginal.text))
        ? [{ source_ref: 'manifest', text: requirement }] : []) ];
  let sameRequest: StatedModules[] = [];
  const independent: StatedModules[] = [];
  for (const source of originalSources) {
    const stated = source.text && requestedScope(source.text);
    if (!stated) continue;
    (nativeOriginal && source.source_ref === nativeOriginal.source_ref && source.text === nativeOriginal.text ? sameRequest : independent).push(stated);
  }
  const messages = intake?.user_messages?.filter(message => message.id !== intake.user.id) ?? [];
  const nativePrefix = intake && `native:${intake.session_id}#`;
  const currentIds = new Set(messages.map(message => message.id));
  const historical = (sources ?? []).flatMap(source => {
    if (!source.continuation || !source.text || !nativePrefix || !source.source_ref.startsWith(nativePrefix)) return [];
    const id = source.source_ref.slice(nativePrefix.length);
    return currentIds.has(id) ? [] : [{ id, text: source.text, historical: true as const }];
  });
  const scopeMessages = [...historical, ...messages.map(message => ({ ...message, historical: false as const }))]
    .map(message => ({ ...message, parsed: parseScope(message.text) }))
    .filter(message => message.parsed.stated || message.parsed.rawYaml !== undefined);
  if (scopeMessages.length && intake) {
    // A live native read can see a new message before the request has accepted it. Match only the saved
    // request's actual user messages or a verified source already accepted in the original Goal's history.
    let retained: RequestIntake | undefined;
    try { retained = JSON.parse(fs.readFileSync(request!.requestFile, 'utf8')).intake_context; }
    catch { /* A missing accepted carrier cannot enlarge the original Scope. */ }
    const saved = retained && retained.session_id === intake.session_id && retained.session_ref === intake.session_ref
      && retained.user.id === intake.user.id && retained.user.text === intake.user.text ? retained.user_messages ?? [] : [];
    const controls = original ? readDesignGoalOrigin(projectRoot, initialDesignRequestOptions(projectRoot, frameworkRoot, original).originRequest).controls : [];
    const session = (ref: string) => ref.slice(0, ref.lastIndexOf('#'));
    for (const message of scopeMessages) {
      const accepted = message.historical ? controls.some(control => session(control.session_ref) === session(intake.session_ref)
        && control.user.id === message.id && control.user.text === message.text && !control.fixed && !control.excluded.length && !control.included.length)
        : saved.some(user => user.id === message.id && user.text === message.text)
        || controls.some(control => control.user.id === message.id && control.user.text === message.text && isRelatedUserContinuation(intake, control));
      if (!accepted) {
        // A previously accepted historical source may still constrain the request, even if its original
        // relation cannot currently be verified sufficiently to authorize replacement of another list.
        if (message.historical && message.parsed.stated) independent.push(message.parsed.stated);
        continue;
      }
      const correction = correctedModuleLists(message.text, message.parsed);
      if (correction) {
        // Replace only the fields the same actual user explicitly corrected. Other restrictions,
        // including those in other originals, still constrain this request.
        sameRequest = sameRequest.map(scope => ({ in_scope_modules: correction.in_scope_modules !== undefined ? undefined : scope.in_scope_modules,
          out_of_scope_modules: correction.out_of_scope_modules !== undefined ? [] : scope.out_of_scope_modules }))
          .filter(scope => scope.in_scope_modules !== undefined || scope.out_of_scope_modules.length);
        sameRequest.push({ ...correction, out_of_scope_modules: correction.out_of_scope_modules ?? [] });
      } else if (message.parsed.stated) sameRequest.push(message.parsed.stated);
    }
  }
  for (const source of sources ?? []) {
    if (!source.continuation || !source.text || nativePrefix && source.source_ref.startsWith(nativePrefix)) continue;
    const stated = requestedScope(source.text);
    if (stated) independent.push(stated);
  }
  const stated = [...independent, ...sameRequest];
  if (!stated.length) return [];
  let hints: Array<{ name?: string; package_path?: string }> = [];
  try {
    hints = asRecords(selectBlueprintRequestContent(loadCanonicalBlueprint(projectRoot, blueprintId).blueprint,
      () => { /* Unreadable design content names no place. */ }).contracts?.modules);
  } catch { /* The physical project is still available. */ }
  const structure = readProjectStructure(projectRoot, { frameworkRoot, hints });
  return stated.map(scope => limitToScope(structure, scope));
}

interface BacktrackProcessLocations {
  feature: string; frameworkRoot?: string; phaseOrder?: readonly string[]; targetPhase?: string;
}

function createBacktrackProcessPredicate(projectRoot: string, locations?: BacktrackProcessLocations): (rel: string) => boolean {
  if (!locations) return () => false;
  const { feature, frameworkRoot, targetPhase } = locations;
  const phases = locations.phaseOrder?.length ? locations.phaseOrder : LEGACY_FEATURE_PHASE_ORDER;
  const reportRoots = [...new Set(phases.map(phase => path.resolve(featurePhaseReportsDir(projectRoot, feature, phase, frameworkRoot))))];
  const runtimeRoots = [path.join(featureDir(projectRoot, feature), 'goal-runs'),
    path.join(featureDir(projectRoot, feature), 'device-testing', 'device-screenshots')].map(root => path.resolve(root));
  const notes = new Set(phases.map(phase => path.resolve(receiptDirPath(projectRoot, feature, phase), 'notes.md')));
  const within = (abs: string, root: string): boolean => abs === root || abs.startsWith(`${root}${path.sep}`);
  const testingReports = targetPhase === 'testing' ? path.resolve(featurePhaseReportsDir(projectRoot, feature, 'testing', frameworkRoot)) : null;
  return rel => {
    const abs = path.resolve(projectRoot, rel);
    // 待修派生计划是既有testing输入；只有实际testing报告位置下的该产物例外。
    if (testingReports && within(abs, testingReports) && path.basename(abs) === 'test-plan.hylyre.md') return false;
    return notes.has(abs) || [...reportRoots, ...runtimeRoots].some(root => within(abs, root));
  };
}

/** 仅回退进展的目录摘要排除过程输出；通用快照及其它熔断保留原语义。 */
export function snapshotBacktrackRelatedInputs(projectRoot: string, paths: string[], locations?: BacktrackProcessLocations): ArtifactSnapshot {
  return snapshotArtifacts(projectRoot, paths, createBacktrackProcessPredicate(projectRoot, locations));
}

/** 只读进展输入；不补进候选files、不改变既有fp或证据引用。 */
export function resolveBacktrackRelatedInputs(input: {
  projectRoot: string; frameworkRoot: string; feature: string; runId?: string;
  candidates: readonly RepairCandidate[]; targetPhase: string; track?: 'full'; boundary: PhaseWriteBoundaryResolution | null;
  responsibility?: import('./utils/repair-responsibility').RepairResponsibilityContext;
}): string[] {
  const isProcessPath = createBacktrackProcessPredicate(input.projectRoot, { feature: input.feature,
    frameworkRoot: input.frameworkRoot, phaseOrder: input.boundary?.phaseOrder, targetPhase: input.targetPhase });
  const normalize = (value: unknown): string | null => {
    const rel = normalizeRelatedPath(input.projectRoot, value);
    if (!rel || isProcessPath(rel)) return null;
    return rel;
  };
  if (!input.candidates.length) return [];
  const related = new Set<string>();
  let contractFiles: string[] | null = null;
  let responsibility = input.responsibility;
  for (const candidate of input.candidates) {
    if (candidate.files.length) {
      if (candidate.files.some(file => !normalizeRelatedPath(input.projectRoot, file))) return [];
      const explicit = candidate.files.map(normalize);
      // 历史files里的已知过程引用不改身份，过滤后无真实目标时仍走原owner scope。
      for (const file of explicit) if (file) related.add(file);
      if (explicit.some(file => !!file)) continue;
    }
    // 每个无源码映射的候选各自走原owner scope，不把组内其它候选的A当成它的B。
    try { responsibility ??= repairResponsibilityContext({ projectRoot: input.projectRoot, frameworkRoot: input.frameworkRoot, feature: input.feature, runId: input.runId, contracts: input.boundary ?? undefined }); }
    catch { return []; }
    const ownerPhase = resolveRepairResponsibility({ ...responsibility, target: candidate }).owner;
    if (!input.boundary || input.boundary.unresolvedSourcePhases.includes(String(ownerPhase))) return [];
    try {
      if (contractFiles === null) {
        const contracts = input.runId && resolveEffectiveScopeSource(input.projectRoot, input.feature, input.runId)?.scope
          ? readRunBoundContracts(input.projectRoot, input.frameworkRoot, input.feature, input.runId)
          : new SpecLoader(input.projectRoot, undefined, undefined, input.frameworkRoot).loadFeatureSpec(input.feature).contracts;
        contractFiles = contracts?.files ?? [];
      }
      const fallback = contractFiles.map(normalize).filter((p): p is string => !!p).filter(p => {
        const owner = resolvePhasePathOwnership(input.boundary!, p);
        return owner.owner === ownerPhase && owner.roles.some(role => role.kind === 'source');
      });
      if (!fallback.length) return [];
      for (const file of fallback) related.add(file);
    } catch { return []; }
  }
  return [...related].sort();
}

export function compareBacktrackRelatedInputs(input: {
  projectRoot: string; feature: string; runId: string; events: readonly GoalRunEvent[];
  previous: GoalRunEvent | undefined; current: ArtifactSnapshot;
}): 'changed' | 'unchanged' | 'unknown' {
  if (!input.previous) return 'unknown';
  const direct = compareRelatedInputSnapshots(input.previous.related_input_snapshot, input.current);
  if (direct !== 'unknown') return direct;
  const endMs = Date.parse(input.previous.ts ?? '');
  if (!Number.isFinite(endMs) || Object.keys(input.current).length === 0) return 'unknown';
  const raw = input.previous.related_input_snapshot;
  const currentKeys = Object.keys(input.current).sort();
  const candidateRows = (input.previous as { candidates?: unknown }).candidates;
  if (candidateRows !== undefined && !Array.isArray(candidateRows)) return 'unknown';
  const priorCandidates = (candidateRows ?? []) as Array<{ files?: unknown }>;
  const hasOriginalKeys = raw && typeof raw === 'object' && !Array.isArray(raw) && Object.keys(raw).length;
  if (!hasOriginalKeys && priorCandidates.some(candidate => !candidate || !Array.isArray(candidate.files) || !candidate.files.length)) return 'unknown';
  const oldKeys = raw && typeof raw === 'object' && !Array.isArray(raw) && Object.keys(raw).length
    ? Object.keys(raw).sort()
    : [...new Set([
      ...priorCandidates
        .flatMap(candidate => Array.isArray(candidate.files) ? candidate.files : []),
      ...(Array.isArray((input.previous as { files?: unknown }).files) ? (input.previous as { files: unknown[] }).files : []),
    ].map(file => normalizeRelatedPath(input.projectRoot, file)).filter((key): key is string => !!key))].sort();
  // 已有原集合不能用本轮新增/删减的key重构；旧记录无集合也不能从当前集合猜。
  if (!oldKeys.length || oldKeys.join('\0') !== currentKeys.join('\0')) return 'unknown';
  const start = phaseInvocationStart(input.events, String(input.previous!.to_phase), endMs);
  const startMs = Date.parse(start?.ts ?? '');
  if (!Number.isFinite(startMs)) return 'unknown';
  const baseline = readRecordedRelatedHashes(input.projectRoot, input.feature, new Set(Object.keys(input.current)), input.events,
    { startMs, endMs, runId: input.runId });
  const supplemented: ArtifactSnapshot = {};
  for (const key of Object.keys(input.current)) {
    const entry = raw?.[key];
    if (entry && compareRelatedInputSnapshots({ [key]: entry }, { [key]: input.current[key] }) !== 'unknown') {
      supplemented[key] = entry;
    } else if (baseline.has(key)) {
      const sha = baseline.get(key);
      supplemented[key] = { exists: sha !== null, contentHash: sha ?? '' };
    }
  }
  return compareRelatedInputSnapshots(supplemented, input.current);
}

function phaseSkillPath(frameworkRoot: string, phase: FeaturePhase): string {
  const { phaseContractIndex, loadFeatureContracts } = require('./utils/skill-contract') as typeof import('./utils/skill-contract');
  const entry = phaseContractIndex(loadFeatureContracts(frameworkRoot)).get(phase);
  if (!entry) throw new Error('phase has no Skill contract: ' + phase);
  return path.join(path.dirname(entry.contract.source_path), entry.contract.skill_doc);
}

const LOCK_HEARTBEAT_MS = 60_000;

export interface SummaryJson {
  blocking_skips?: Array<{ id?: string; blocking_class?: string; details_excerpt?: string; suggestion?: string }>;
  run_id?: string;
  verdict?: HarnessVerdict;
  blocking_class?: string;
  failure_kind?: string;
  receipt_status?: string;
  closure_status?: string;
  closure_commit?: {
    schema_version?: string;
    committed_at?: string;
    receipt_path?: string;
    evidence_manifest_path?: string;
  };
  next_action?: string;
  /** D2（plan 3a7f9c12）：诊断请求的两个路径——失败回喂据此给出可执行动作。 */
  verifier_request?: string;
  verifier_subject_id?: string;
  report_validity?: 'PASS' | 'FAIL' | 'UNVERIFIED';
  verifier_report?: string;
  blockers?: Array<{
    repair_owner?: string;
    device_setup?: import('./utils/device-unlock-helper').DeviceSetupObservation;
    id?: string;
    blocking_class?: string;
    classification?: string;
    details_excerpt?: string;
    affected_files?: string[];
    suggestion?: string;
  }>;
  repair_candidates?: RepairCandidate[];
  readiness_signals?: Array<{ id: string; message: string; status?: string }>;
  verifier_closure?: import('./utils/types').HarnessRunSummary['verifier_closure'];
}

/** Active agent tree-kill registered for SIGINT/SIGTERM orphan cleanup. */
let activeAgentKill: (() => Promise<void>) | null = null;
let activeExecutionControls: WorkUnitExecutionControls | undefined;
/** Active harness-runner tree-kill (runHarnessPhase async spawn). */
let activeHarnessKill: (() => Promise<void>) | null = null;
let featureLock: { path: string; ownerId: string; interval?: NodeJS.Timeout } | null = null;
let runLock: { path: string; ownerId: string } | null = null;
let runControl: { dir: string; token: RunFenceToken } | null = null;
let preserveSessionOwner = false;
let runtimeSessionLogs = false;
/** plan 9c3d7e1a §5.5：无人值守修复尝试期间多持的锁（蓝图锁 + 兄弟 feature 锁）；统一放锁与信号处理都经 releaseAllLocks 放掉。 */
let designRepairLockRelease: (() => void) | null = null;


/** Runtime substep for heartbeat / progress projection. */
let progressSubstep: 'agent_invoke' | 'harness' | 'prompt' | 'verdict' | null = null;
let progressPhase: FeaturePhase | null = null;
let progressHeartbeatHook: (() => void) | null = null;

/** Set once the manifest is loaded; lets signal/exit handlers locate events.jsonl. */
let terminalEventCtx: {
  reportDir: string; projectRoot: string; frameworkRoot?: string;
  /** T1①：优雅收口要生成报告，须知道 run 身份 */
  runId: string; feature: string;
  /** codex 第九批 P1：报告阶段视图从 events 重建（不写空表抹掉 resume 进度）——须知道链 */
  chain: FeaturePhase[]; workflowChain: string[];
} | null = null;
/** True once any run_end (normal or interrupted) is written — keeps terminal event idempotent. */
let runConcluded = false;

/** minimist ParsedArgs → ManifestCliArgv（避免 TS2559 索引签名不兼容）。 */
function toManifestCliArgv(argv: minimist.ParsedArgs): ManifestCliArgv {
  return {
    manifest: typeof argv.manifest === 'string' ? argv.manifest : undefined,
    start: typeof argv.start === 'string' ? argv.start : undefined,
    end: typeof argv.end === 'string' ? argv.end : undefined,
    adapter: typeof argv.adapter === 'string' ? argv.adapter : undefined,
    requirement: typeof argv.requirement === 'string' ? argv.requirement : undefined,
    'user-deadline-at': typeof argv['user-deadline-at'] === 'string' ? argv['user-deadline-at'] : undefined,
    'override-start': Boolean(argv['override-start']),
    'override-end': Boolean(argv['override-end']),
    'override-manifest': Boolean(argv['override-manifest']),
  };
}

/** Same file loader and authorized overrides as fresh manifest birth; no run is written. */
function resolveDesignDeliveryRequest(argv: minimist.ParsedArgs, projectRoot: string) {
  const requirement = resolveRequirementInput({ requirement: argv.requirement, requirementFile: argv['requirement-file'], projectRoot });
  const cli = toManifestCliArgv(argv);
  if (requirement.text !== undefined) cli.requirement = requirement.text;
  if (requirement.sources.length) cli.requirement_source_files = requirement.sources;
  const check = validateManifestCliOverrides(cli);
  if (!check.ok) throw new Error(check.message);
  const source = { sessionRef: argv['session-ref'] as string | undefined, externalSourceTransport: argv['external-source'] as string | undefined,
    designIntent: argv['design-intent'] as string | undefined, verificationOnly: argv['completion-target'] === 'verification',
    ...(argv['verify-built-candidate-with-install'] ? { verifyBuiltCandidateWithInstall: true as const } : {}) };
  const requestedPhases = argv['requested-phases'] === undefined ? undefined
    : [argv['requested-phases']].flat().flatMap(value => String(value).split(',')).map(value => value.trim()).filter(Boolean);
  if (!argv.manifest) return { ...source, startPhase: cli.start, endPhase: cli.end, requirement: requirement.text, requirementSourceFiles: requirement.sources,
    requestedPhases, deadline: parseUserDeadlineAt(argv['user-deadline-at']), unattended: undefined };
  const definition = loadGoalManifestDefinition(String(argv.manifest), projectRoot);
  if (requestedPhases && definition.requestedPhases && JSON.stringify(requestedPhases) !== JSON.stringify(definition.requestedPhases)) {
    throw new Error('[goal-runner] --requested-phases differs from --manifest');
  }
  const manifest = definition.manifest;
  applyManifestCliOverrides(manifest, cli);
  return { ...source, startPhase: cli.start ? manifest.start_phase : definition.startPhase,
    endPhase: cli.end ? manifest.end_phase : definition.endPhase, requirement: manifest.requirement, requirementSourceFiles: manifest.requirement_source_files,
    requestedPhases: requestedPhases ?? definition.requestedPhases, requestedResults: definition.requestedResults, deadline: manifest.user_deadline_at,
    unattended: manifest.unattended };
}

async function runGoalRequestVerification(projectRoot: string, frameworkRoot: string, argv: minimist.ParsedArgs,
  phases: string[], deadline?: string, signal?: AbortSignal): Promise<number> {
  const { runExplicitRequest } = await import('./utils/request-phase');
  const detached = argv.detach && !argv['detached-child'];
  const prepared: Array<{ phase: string; requestFile: string; reportDir: string; requestSha256: string }> = [];
  let exitCode = 0;
  for (const phase of phases) {
    if (signal?.aborted) return 130;
    if (deadline && Date.parse(deadline) <= Date.now()) {
      console.error('用户明示时限已到，本次剩余专项未执行。');
      return 3;
    }
    const reportDir = argv['report-dir'] && phases.length > 1 ? path.join(String(argv['report-dir']), phase) : argv['report-dir'];
    const code = await runExplicitRequest({ projectRoot, frameworkRoot, args: {
      phase, 'prepare-request': detached, 'session-ref': argv['session-ref'], 'request-file': argv['request-file'], 'report-dir': reportDir,
      target: argv.target, 'test-target': argv['test-target'], 'allow-test-write': argv['allow-test-write'], cases: argv.cases, 'test-plan': argv['test-plan'],
    }, ...(detached ? { onPrepared: result => {
      prepared.push({ phase, requestFile: result.requestFile, reportDir: result.reportDir, requestSha256: result.request_sha256 });
    } } : {}) });
    if (code !== 0) exitCode = code;
  }
  if (!detached || exitCode !== 0) return exitCode;

  const requests = prepared.map(({ phase, requestFile, reportDir, requestSha256 }) => {
    // The worker log is unique to this launch; a previous summary can still be present in the request directory.
    const log = path.join(reportDir, `verification-${randomUUID()}.log`);
    const startedAt = new Date().toISOString();
    const fd = fs.openSync(log, 'wx');
    try {
      const pid = launchStandaloneRequestWorker(path.join(frameworkRoot, 'harness', 'harness-runner.ts'), [
        '--project-root', projectRoot, '--framework-root', frameworkRoot, '--phase', phase,
        '--request-file', path.relative(projectRoot, requestFile), '--report-dir', path.relative(projectRoot, reportDir),
      ], fd, error => console.error(error.message));
      return { phase, pid: pid ?? null, started_at: startedAt, request_sha256: requestSha256,
        report_dir: reportDir, summary: path.join(reportDir, 'summary.json'), log };
    } finally { fs.closeSync(fd); }
  });
  console.log(JSON.stringify({ type: 'request_verification_detached', requests }));
  return requests.every(request => request.pid !== null) ? 0 : 1;
}

function resolveDesignLaunchModel(argv: minimist.ParsedArgs, projectRoot: string, source?: GoalRunManifest) {
  const { effectiveAdapter: adapter } = reconcileRunAdapter({ projectRoot, requestedAdapter: argv.adapter ?? source?.adapter,
    override: Boolean(argv['override-adapter']), adapterSource: argv['adapter-source'] });
  const resolved = resolveFinalModelPin({ cliValue: normalizeAdapterModelCliValue(argv['adapter-model']),
    cliPin: launchModelPin(argv, adapter, projectRoot, source?.adapter_model_pin), effectiveAdapter: adapter,
    originalAdapter: source?.adapter, manifestPin: source?.adapter_model_pin, isResume: false, hasManifestFlag: !!argv.manifest,
    isSuccessor: false, overrideManifest: Boolean(argv['override-manifest']), overrideAdapter: Boolean(argv['override-adapter']) });
  if (!resolved.ok) throw new Error(resolved.message);
  return { adapter, pin: resolved.pin };
}

function guardNestedGoalRunner(): boolean {
  if (isGoalHeadlessEnv() && process.env.MAISON_GOAL_ALLOW_NESTED !== '1') {
    console.error(
      '[goal-runner] BLOCKER: nested goal-runner from headless agent (MAISON_GOAL_HEADLESS=1). ' +
        'Phase agents must not invoke goal-runner / --resume / --manifest.',
    );
    return true;
  }
  return false;
}

/**
 * Decide how to treat the launch's survival posture. A real (non-dry-run) unattended run
 * (`approval_mode=never`) started in the FOREGROUND — no `--detach`, and not the OS-detached
 * child — is session-bound: the host reaps it when the agent turn/session ends (the 2026-06
 * incident, where `is_background` left a "running" corpse). Block it unless `--foreground-ok`
 * is given (manual / short / deliberately-foreground run). The OS-detached child and dry-runs
 * are always fine.
 */
export function evaluateForegroundSurvival(opts: {
  detachedChild: boolean;
  dryRun: boolean;
  foregroundOk: boolean;
  approvalMode: string | undefined;
}): 'ok' | 'warn' | 'block' {
  if (opts.detachedChild || opts.dryRun) return 'ok';
  if (opts.approvalMode !== 'never') return 'ok';
  return opts.foregroundOk ? 'warn' : 'block';
}

/** codex 第九批收尾 P3：进程级幂等——`main()` 可被程序化多次调用（driver/测试），
 * 重复注册会累积 SIGINT/SIGTERM/SIGBREAK handler（全量 unit 已触发
 * MaxListenersExceededWarning）。布尔守卫即可，不引入新生命周期机制。 */
let signalHandlersInstalled = false;

function setupSignalHandlers(): void {
  if (signalHandlersInstalled) return;
  signalHandlersInstalled = true;
  const handler = (signal: NodeJS.Signals): void => {
    if (activeExecutionControls?.cancel) {
      activeExecutionControls.cancel(`signal:${signal}`);
      process.exitCode = 130;
      return;
    }
    // Synchronous + first: a host kill may not grant async time, so the terminal event
    // must land (appendFileSync) before the async tree-kills below.
    writeTerminalEvent(`signal:${signal}`);
    void (async () => {
      if (activeAgentKill) {
        try {
          await activeAgentKill();
        } catch {
          /* best-effort */
        }
      }
      if (activeHarnessKill) {
        try {
          await activeHarnessKill();
        } catch {
          /* best-effort */
        }
      }
      releaseAllLocks();
      process.exit(130);
    })();
  };
  process.on('SIGINT', handler);
  process.on('SIGTERM', handler);
  // Windows: SIGTERM is delivered as an uncatchable terminate; SIGBREAK (Ctrl-Break /
  // console close) is the catchable signal that actually fires there.
  process.on('SIGBREAK', handler);
}

function releaseAllLocks(): void {
  if (designRepairLockRelease) {
    try { designRepairLockRelease(); } catch { /* best-effort */ }
    designRepairLockRelease = null;
  }
  if (runControl && !preserveSessionOwner) {
    try { releaseRunOwner(runControl.dir, runControl.token, { allowQuiescing: true }); }
    catch { /* stale owner or already released */ }
  }
  if (featureLock?.interval) clearInterval(featureLock.interval);
  if (featureLock) releaseLock(featureLock.path, featureLock.ownerId);
  if (runLock) releaseLock(runLock.path, runLock.ownerId);
  featureLock = null;
  runLock = null;
  runControl = null;
  preserveSessionOwner = false;
  runtimeSessionLogs = false;
}

function assertGoalBoundary(boundary: string): void {
  if (runControl) assertFencedOwner(runControl.dir, runControl.token, boundary);
}

/** plan e7c2a4d8 T1b：dry-run 期所有事件全量携 dry_run:true（.dry 隔离外的双保险——
 * legacy 混写文件的会话过滤依赖它）。main 在解析 dry 形态后设置。 */
let appendEventBaseFields: Record<string, unknown> = {};
export function setAppendEventBaseFields(fields: Record<string, unknown>): void {
  appendEventBaseFields = fields;
}

/**
 * plan 9c3d7e1a §5.5：链外设计修复调用期间，运行时经唯一发射口写出的每一行事件（文件绝对路径、原样字节）——
 * 调用结束后据此重建 events.jsonl 的期望值（调用前字节 + 本次运行时写出的行，原顺序）。不录时为 null。
 */
let eventLineRecorder: ((file: string, line: string) => void) | null = null;

function appendEvent(reportDir: string, projectRoot: string, event: Record<string, unknown>): void {
  assertGoalBoundary('event_append');
  const abs = path.join(projectRoot, reportDir, 'events.jsonl');
  fs.mkdirSync(path.dirname(abs), { recursive: true });
  const line = JSON.stringify({ ts: new Date().toISOString(), ...appendEventBaseFields, ...event }) + '\n';
  fs.appendFileSync(abs, line, 'utf-8');
  eventLineRecorder?.(abs, line);
}

/**
 * Write a terminal `run_end{status:INTERRUPTED}` on any abnormal exit (catchable signal /
 * crash / process exit) so an interrupted run is never silent — projection then shows
 * INTERRUPTED instead of a frozen RUNNING. Idempotent: a normal run_end sets `runConcluded`
 * and suppresses this; multiple exit hooks firing only write once. Best-effort and never
 * throws (exit paths must not blow up).
 */
function writeTerminalEvent(reason: string): void {
  if (runConcluded || !terminalEventCtx) return;
  runConcluded = true;
  try {
    appendEvent(terminalEventCtx.reportDir, terminalEventCtx.projectRoot, {
      type: 'run_end',
      status: 'INTERRUPTED',
      reason,
    });
  } catch {
    /* best-effort */
  }
}

/**
 * T1①（e5d8a2c4）：**一切 terminal 出口必须经正常收口**——run_end 事件 + 报告落盘，
 * 禁 throw 逃逸出 `main()`。
 *
 * 在案实锤（宿主 run1/6a969a 与 fa0663 三连）：runChain 内裸 throw 逃逸，CLI 外层
 * catch 只补一条裸 `run_end{INTERRUPTED}`——**报告不生成**、退出方式与崩溃无异；
 * driver 直调 `main()` 时连那条兜底事件都没有（棘轮单测钉过这个形态）。
 *
 * 返回 false＝run 身份尚未建立（manifest 解析前的异常），只能照旧抛给 CLI。
 * 报告阶段视图**从 events 重建**（codex 第九批 P1：初版写空表会把 resume run 已有的
 * 真实进度抹掉——events 是权威来源，就该从 events 折叠，而不是"不可信所以清空"）。
 */
function concludeInterruptedRun(err: unknown): boolean {
  if (runConcluded || !terminalEventCtx) return false;
  const ctx = terminalEventCtx;
  runConcluded = true;
  const message = ((err as Error)?.message ?? String(err)).slice(0, 2000);
  try {
    appendEvent(ctx.reportDir, ctx.projectRoot, {
      type: 'run_end',
      status: 'INTERRUPTED',
      reason: 'uncaught_exception',
      error: message,
    });
  } catch { /* best-effort：事件写不进也要试着写报告 */ }
  try {
    const evs = loadAuthoritativeEvents(
      path.join(ctx.projectRoot, ctx.reportDir, 'events.jsonl'));
    const outcomes = enrichOutcomesWithProjection(
      rebuildOutcomesFromEvents(evs, ctx.chain) as GoalPhaseOutcome[],
      evs as unknown as Array<Record<string, unknown>>,
    );
    const report = generateGoalReportJson(ctx.runId, ctx.feature, 'INTERRUPTED', outcomes);
    writeGoalReport(ctx.projectRoot, ctx.reportDir, report, { workflowChain: ctx.workflowChain, frameworkRoot: ctx.frameworkRoot });
  } catch { /* best-effort */ }
  return true;
}

/**
 * codex 第九批 P1：启动期 BLOCKER（run 身份已建立、run_start 已落，但在进入链执行前
 * 被参数/前置校验拒绝）也必须优雅收口——此前直接 `return 1`/`process.exit(1)`，
 * events 只有 run_start 没有 run_end，投影成僵尸 RUNNING。
 */
function concludeStartupBlocker(reason: string, detail: string): void {
  if (runConcluded || !terminalEventCtx) return;
  const ctx = terminalEventCtx;
  runConcluded = true;
  try {
    // codex 第九批收尾 P1：run_end 必须经统一投影——裸 HALTED 会被 reducer 退回
    // run_start 的 RESUME_READY，supervisor 把需要人修参数的 run 重新拉起
    appendEvent(ctx.reportDir, ctx.projectRoot, withRunDisposition({
      type: 'run_end', status: 'HALTED', halt_reason: reason, error: detail.slice(0, 1000),
    }) as Parameters<typeof appendEvent>[2]);
  } catch { /* best-effort */ }
  try {
    const report = generateGoalReportJson(ctx.runId, ctx.feature, 'HALTED', []);
    writeGoalReport(ctx.projectRoot, ctx.reportDir, report, { workflowChain: ctx.workflowChain, frameworkRoot: ctx.frameworkRoot });
  } catch { /* best-effort */ }
}

function readPhaseSummary(
  projectRoot: string,
  feature: string,
  phase: FeaturePhase,
): {
  summary: SummaryJson | null;
  summaryPath: string | null;
  summaryAbsPath: string | null;
  reportDir: string | null;
} {
  const dir = featurePhaseReportsDir(projectRoot, feature, phase);
  const summaryPath = path.join(dir, 'summary.json');
  if (!fs.existsSync(summaryPath)) {
    return { summary: null, summaryPath: null, summaryAbsPath: null, reportDir: dir };
  }
  try {
    const summary = JSON.parse(fs.readFileSync(summaryPath, 'utf-8')) as SummaryJson;
    const rel = path.relative(projectRoot, summaryPath).replace(/\\/g, '/');
    const relDir = path.relative(projectRoot, dir).replace(/\\/g, '/');
    return { summary, summaryPath: rel, summaryAbsPath: summaryPath, reportDir: relDir };
  } catch {
    return { summary: null, summaryPath: null, summaryAbsPath: null, reportDir: dir };
  }
}

function extractBlockingMeta(summary: SummaryJson | null): {
  blocking_class?: string;
  failure_kind?: string;
} {
  if (!summary) return {};
  if (!summary.blockers?.length && requiredSummaryCheckGaps(summary).some(check => check.blocking_class === 'framework_internal')) {
    return { blocking_class: 'framework_internal', failure_kind: 'framework_bug' };
  }
  if (summary.blocking_class || summary.failure_kind) {
    return { blocking_class: summary.blocking_class, failure_kind: summary.failure_kind };
  }
  const b = summary.blockers?.[0];
  if (!b) return {};
  return { blocking_class: b.blocking_class, failure_kind: b.classification };
}

/**
 * Current-attempt event/signature projection. A legacy-only summary becomes a null
 * decisionSummary before this boundary; without an independent runtime failure fact it
 * therefore contributes no meta, synthetic timeout signature, or new event kind.
 */
export function buildCurrentAttemptFailureProjection(input: {
  decisionSummary: SummaryJson | null;
  failureKind: FailureKind;
  phase: string;
  hasRuntimeFailureEvidence: boolean;
  currentProblems?: readonly import('./utils/check-disposition').CurrentDispositionProblem[];
}): {
  hasEvidence: boolean;
  blockingMeta: { blocking_class?: string; failure_kind?: string };
  blockerSignature: string;
  failureKindForEvent?: FailureKind;
} {
  // plan 2f8a6d40 D1：**有 summary ≠ 有失败**。收紧前 `decisionSummary !== null` 单独成立，
  // 于是 `PASS + blockers:[] + advance_blocked=closure_open + retry` 这一支（宿主 run
  // 20260905T103028Z-79d3fd 第 85 行）被 catch-all 打上 code_regression——closure 未闭环
  // 是工作流状态，与产品代码无关。现在 summary 只有**自己表达了失败**（verdict 非 PASS，
  // 或 blockers 非空）才算失败事实；`hasRuntimeFailureEvidence`（超时/agent 失败/非零退出/
  // closure 定稿错误/可信缺陷等）逐字不动，仍单独充分。
  const summaryStatesFailure =
    input.decisionSummary !== null &&
    (input.decisionSummary.verdict !== 'PASS' || (input.decisionSummary.blockers ?? []).length > 0);
  const hasEvidence = summaryStatesFailure || input.hasRuntimeFailureEvidence || !!input.currentProblems?.length;
  const signature = hasEvidence ? buildEffectiveBlockerSignature(input.decisionSummary, input.failureKind, input.phase) : '';
  return {
    hasEvidence,
    blockingMeta: extractBlockingMeta(input.decisionSummary),
    blockerSignature: [...new Set([signature, ...(input.currentProblems ?? []).map(problem => problem.id)].filter(Boolean))].sort().join('|'),
    ...(hasEvidence ? { failureKindForEvent: input.failureKind } : {}),
  };
}

/** 仅渲染既有补核停机事实；不参与 no-progress/预算裁决。 */
export function buildVerificationNoProgressGuidance(input: {
  phase: string;
  subjectId?: string;
  request?: string;
  problems: readonly import('./utils/check-disposition').CurrentDispositionProblem[];
  diagnostics?: readonly string[];
}): string[] | undefined {
  const current = input.problems.filter(problem => problem.phase === input.phase || problem.owner === input.phase);
  const pending = current.filter(problem => problem.action === 'verify' && problem.id.startsWith('open_finding:'));
  if (!pending.length || current.some(problem => problem.action === 'repair' || problem.action === 'wait')) return undefined;
  return [
    `当前阶段 ${input.phase} 同一 subject ${input.subjectId ?? '（见当前 summary）'} 补核仍有具体缺口，未完成。`,
    ...pending.map(problem => `- ${problem.id}：${problem.detail}；责任方=${problem.owner ?? problem.phase}`),
    ...(input.diagnostics ?? []).map(detail => `- 核实诊断：${detail}`),
    `原 verifier request：${input.request ?? '见当前 summary.verifier_request；先恢复该请求的有效定位。'}`,
    '下一步：由原 verifier 按当前 request 补齐上述具体缺口；取得真实新材料或有效核实结论后重新发起同一请求，按新的当前处置继续。补核期间不重派产品作者，不无变化重核或手改证据/需求。',
  ];
}

/**
 * t3-min invoke 前能力 gate（v5 可测抽取——codex 第四轮 P1：宿主行为不宜仅靠代码结构推断）：
 * 真实链 runCapabilityPreflight（profile 前置解析→ensure 门→probe 深检）+ 机读
 * HARNESS_PREFLIGHT 落盘 + phase_halt 事件。缺口=返回 halted outcome（调用方 push 后
 * break——不产生 agent_invoke_start、不烧 agent 轮次）；齐备=null（调用方继续 invoke）。
 * emitEvent 注入：主循环传 appendEvent 闭包；单测传事件收集器断言序列。
 */
export function runInvokeCapabilityGate(opts: {
  projectRoot: string;
  phase: string;
  retries: number;
  resolvedProfile: HarnessResolvedProfile;
  emitEvent: (event: Record<string, unknown>) => void;
}): { outcome: GoalPhaseOutcome } | null {
  const capGap = runCapabilityPreflight(opts.projectRoot, opts.phase, opts.resolvedProfile);
  if (capGap.ok) return null;
  // t3-min v2（cursor MAJOR）：goal 路径同样落盘机读 HARNESS_PREFLIGHT（报告引导按它处置）。
  emitHarnessPreflightGap(opts.projectRoot, opts.phase, capGap);
  opts.emitEvent({
    type: 'phase_halt',
    phase: opts.phase,
    halt_reason: 'await_human_capability_gap',
    probe: 'capability_preflight_ready',
    verdict: 'FAIL',
  });
  console.error(
    `\n===== await_human_capability_gap =====\n[${capGap.code}] ${capGap.message}\n` +
      `${capGap.guidance_install}\n${capGap.guidance_stop}\n` +
      '环境修好后 --resume 继续（配置/SDK/DevEco 变更会自动解除；其余先跑 --ensure 人工 reprobe）；' +
      '环境没修直接 resume 会再次在此拦截。\n',
  );
  // t3-min v2（codex P1）：halt_reason/guidance 进 outcome——goal-report 人读阶梯才可达。
  return {
    outcome: {
      phase: opts.phase,
      verdict: 'FAIL',
      halted: true,
      retries: opts.retries,
      halt_reason: 'await_human_capability_gap',
      probe: 'capability_preflight_ready',
      halt_guidance: `[${capGap.code}] ${capGap.guidance_install} ${capGap.guidance_stop}`,
    },
  };
}

/**
 * run_end 终态 halt_reason 语义（v5 可测抽取）：取最后一个 halted outcome 的原因——
 * 消费方（goal-status/报告）无需回扫 phase_halt 事件即可分类终态。
 */
export function resolveLastHaltReason(outcomes: GoalPhaseOutcome[]): string | undefined {
  return [...outcomes].reverse().find(o => o.halted && o.halt_reason)?.halt_reason;
}

// ===========================================================================
// 测试缝（plan d8c5f3a7 review 修正：runner 级集成测试）
// ---------------------------------------------------------------------------
// review 实锤：此前所有新增防线都只有**纯函数单测**，"污染轮不 spawn gate"「证据
// quarantine」「事务提交」「provenance 断链」这些**时序与副作用**断言一条都没有——
// 而它们恰恰是本 plan 的核心（2026-07-24 事故的成因就是时序错了）。
// 仓内既有先例（__testing_setDigestReadFile / __testing_setDetectScanForEnsure）：
// 注入点只在测试里被替换，生产路径零行为差异。
// ===========================================================================

/**
 * A delivery closes out an archive only when its accepted user asked to publish. A request without a native intake (such as
 * a Goal started from its manifest requirement) carries no publication intent and completes without it (plan 0dad87e7).
 */
export function closeoutPublication<T>(plan: { mode: string; reason?: string } | undefined, publish: () => T): (() => T) | undefined {
  return plan && (plan.mode !== 'none' || plan.reason) ? publish : undefined;
}

function isPublicationPhase(phase: unknown): boolean {
  return phase === DESIGN_PUBLICATION_AUTHOR || phase === DESIGN_PUBLICATION_VERIFIER;
}

function publicationVerifierHasAuthorSession(events: readonly GoalRunEvent[], session: string | undefined): boolean {
  return !!session && events.some(event => event.type === 'agent_invoke_end' && event.provider_session_id === session
    && (event.phase === DESIGN_PUBLICATION_AUTHOR || event.phase === CONSTRUCTION_AUTHOR || event.phase === 'initial-design-author'
      || event.phase === 'design-repair-author' || ('purpose' in event && event.purpose === 'author')));
}

function publicationRoleSessionConflict(events: readonly GoalRunEvent[], phase: unknown, session: string | undefined): boolean {
  if (phase === DESIGN_PUBLICATION_VERIFIER) return publicationVerifierHasAuthorSession(events, session);
  return phase === DESIGN_PUBLICATION_AUTHOR && !!session && events.some(event => event.type === 'agent_invoke_end'
    && event.phase === DESIGN_PUBLICATION_VERIFIER && event.provider_session_id === session);
}

/** Prefer the actual canonical owner of a cited CU. Otherwise use its existing signed source domains. */
function publicationUnitTarget(projectRoot: string, manifest: InitialDesignGoalManifest, feedback: PublicationFeedback): string | undefined {
  const units = enumerateCanonicalChangeUnits(projectRoot, manifest.feature);
  const readScopes = () => {
    const owned = readWorkUnitOwnedRuns(projectRoot, manifest);
    return readOriginalDeliveryRuns(projectRoot, manifest).filter(run => owned.get(run.manifest.feature) === run.manifest.run_id).map(run => {
      const author = [...run.events].reverse().find(event => event.type === 'agent_invoke_start' && event.phase === CONSTRUCTION_AUTHOR && event.invoke_id);
      const issued = author && readExecutionRequestOriginal(path.resolve(projectRoot, run.manifest.report_dir), author.invoke_id, run.events);
      return { feature: run.manifest.feature, domains: issued?.request.write_boundary?.domains ?? [] };
    });
  };
  let scopes: ReturnType<typeof readScopes> | undefined;
  const targets = feedback.findings.map(finding => {
    const references = finding.evidence.map(ref => path.resolve(projectRoot, ref.split('#', 1)[0]));
    const canonical = units.filter(unit => references.some(file => path.relative(unit.canonicalPath, file) === ''));
    if (canonical.length) return canonical.length === 1 ? deriveChangeUnitFeatureId(manifest.feature, String(canonical[0].changeUnit.change_unit_id)) : undefined;
    scopes ??= readScopes();
    const candidates = scopes.filter(scope => scope.domains.some(domain => domain.kind === 'source' && references.some(file => {
      const relative = path.relative(path.resolve(projectRoot, domain.path), file);
      return relative === '' || domain.match === 'prefix' && !relative.startsWith('..') && !path.isAbsolute(relative);
    })));
    return candidates.length === 1 ? candidates[0].feature : undefined;
  });
  return targets[0] && targets.every(target => target === targets[0]) ? targets[0] : undefined;
}

function publicationCitesFormalDesign(projectRoot: string, manifest: InitialDesignGoalManifest, feedback: PublicationFeedback): boolean {
  const references = feedback.findings.flatMap(finding => finding.evidence).map(ref => path.resolve(projectRoot, ref.split('#', 1)[0]));
  if (!references.some(file => [componentBlueprintPath(projectRoot, manifest.feature), blueprintReviewPath(projectRoot, manifest.feature)]
    .some(design => path.relative(design, file) === ''))) return false;
  const runDir = path.resolve(projectRoot, manifest.report_dir);
  const events = loadAuthoritativeEvents(path.join(runDir, 'events.jsonl'));
  const previous = [...events].reverse().find(event => event.type === 'agent_invoke_start' && event.phase === CONSTRUCTION_AUTHOR && event.invoke_id);
  const issued = previous && readExecutionRequestOriginal(runDir, previous.invoke_id, events);
  return !issued?.request.write_boundary?.domains.some(domain => domain.kind === 'source' && references.some(file => {
    const relative = path.relative(path.resolve(projectRoot, domain.path), file);
    return relative === '' || domain.match === 'prefix' && !relative.startsWith('..') && !path.isAbsolute(relative);
  }));
}

/** agent 调用注入（测试用；null=走真实 invokeAgentHeadless） */
type InvokeAgentFn = typeof invokeAgentHeadless;
let injectedInvokeAgent: InvokeAgentFn | null = null;
export function __testing_setInvokeAgent(fn: InvokeAgentFn | null): void {
  injectedInvokeAgent = fn;
}

// 【已删除 · runner-owned-machine-facts 裁剪（codex 定案）】scopeAnchorEnv（b3e8d4c7 t4
// 的 plan 快照锚跨进程注入）：ui-scope-gate 的白名单校验源已改为 plan closure 的
// phase-evidence-manifest（跨 run 稳定、schema/aggregate 与实际条目核对），不再消费快照锚 env。

/** gate harness 注入（测试用；**spy 它有没有被调用**是"污染轮不 spawn"的核心断言） */
type HarnessPhaseResult = { exitCode: number; timedOut: boolean; outputTail?: string; waitingDetail?: string; currentCheckObserved?: boolean };
type RunHarnessFn = (
  projectRoot: string, frameworkRoot: string, phase: FeaturePhase, feature: string,
  dryRun: boolean, manifest?: GoalManifest,
  roundIdentity?: { runId: string; attemptId: string }, timeoutMs?: number,
  // d9e4b7c1 T2（v13 缝扩展）：gate 注入 env（设备元组/冻结配置/强装 flag）——不扩缝则
  // "设备身份透传到 gate"是测试盲区（假绿）
  deviceTargetEnv?: Record<string, string>,
  reportReconcileOnly?: boolean,
) => Promise<HarnessPhaseResult>;
let injectedRunHarness: RunHarnessFn | null = null;
export function __testing_setRunHarnessPhase(fn: RunHarnessFn | null): void {
  injectedRunHarness = fn;
}

/**
 * repo layout 注入（测试用）。
 * `detectRepoLayout(__dirname)` 按**脚本自身位置**推 projectRoot——进程内测试因此永远
 * 解析到框架源仓而非临时宿主，集成测试无从下手。注入后可指向 tmp host。
 */
let injectedLayout: RepoLayout | null = null;
export function __testing_setRepoLayout(l: RepoLayout | null): void {
  injectedLayout = l;
}

type ResolveWorkflowFn = typeof resolveWorkflowSpec;
let injectedWorkflowResolver: ResolveWorkflowFn | null = null;
export function __testing_setWorkflowResolver(fn: ResolveWorkflowFn | null): void {
  injectedWorkflowResolver = fn;
}

/**
 * 设备就绪门注入（测试用）。
 *
 * 就绪门会真的跑 `hdc list targets` / 唤醒 / 探锁屏——在临时宿主里必然无设备，
 * 使所有 ut/testing 链路被判 BLOCKED。注入后可模拟 READY/BLOCKED/AMBIGUOUS 三态，
 * 从而在集成层验证"未 READY 不产生 agent_invoke_start"这条核心契约。
 */
type DeviceGateFn = typeof runDeviceReadinessGate;
let injectedDeviceGate: DeviceGateFn | null = null;
export function __testing_setDeviceReadinessGate(fn: DeviceGateFn | null): void {
  injectedDeviceGate = fn;
}

/**
 * invoke 前 capability gate 注入（测试用；e5d8a2c4 步骤 1）。
 *
 * 为什么需要它：capability gate 排在设备就绪门**之前**，而设备类 capability 的
 * provider 恰是设备工具链（hdc/hvigor）——临时宿主必然缺，于是"注入设备门造
 * WAITING 停放"的场景根本走不到设备门。桩掉 capability gate（返回 null=无缺口）
 * 是唯一薄解；这不改变两门的真实顺序与语义。
 */
type InvokeCapabilityGateFn = typeof runInvokeCapabilityGate;
let injectedCapabilityGate: InvokeCapabilityGateFn | null = null;
export function __testing_setInvokeCapabilityGate(fn: InvokeCapabilityGateFn | null): void {
  injectedCapabilityGate = fn;
}

/**
 * plan b0e0621c §3.2：运行时 owner 心跳定时器的间隔（测试用；null = 生产缺省 LOCK_HEARTBEAT_MS）。
 * 只改间隔，定时器回调（刷新锁、心跳事件、beacon、进度快照）不变；生产代码不调用本缝。
 */
let injectedLockHeartbeatMs: number | null = null;
export function __testing_setLockHeartbeatMs(ms: number | null): void {
  injectedLockHeartbeatMs = ms;
}
/** 运行时 owner 的心跳间隔：测试缝未安装时即生产缺省 LOCK_HEARTBEAT_MS。 */
export function lockHeartbeatIntervalMs(): number {
  return injectedLockHeartbeatMs ?? LOCK_HEARTBEAT_MS;
}

/** 一次性清空所有测试注入（测试 finally 调用，防串味） */
export function __testing_resetGoalRunnerSeams(): void {
  injectedLockHeartbeatMs = null;
  injectedInvokeAgent = null;
  injectedRunHarness = null;
  injectedLayout = null;
  injectedWorkflowResolver = null;
  injectedDeviceGate = null;
  injectedCapabilityGate = null;
  injectedDetachSpawn = null;
}

/**
 * e9d4b7a3 t1（review1 阻断修复）：backtrack_target_absent 的责任与授权交接指引——
 * 单点生成，phase_halt 事件 / outcome / console 三处消费同一文案（b3f7d9a2 硬学习：
 * 同一文案契约须枚举全部承载处含测试断言）。检测器只保证文案要素在场。
 */

/**
 * plan c6a9e4d2 t3：guardian 绑定核验——身份四元组完整（含 executable 绝对路径）且命令行含身份 token；
 * 不成立即同步团灭并用独立通道复验消失（fail-closed），`stillAlive` = 未证明消失。阶段调用与链外设计修复调用共用。
 */
export function bindGuardianOrKill(pid: number, guardianToken: string):
  | { ok: true; identity: NonNullable<ReturnType<typeof identifyWithRetry>> }
  | { ok: false; error: string; stillAlive: boolean } {
  const identity = identifyWithRetry(pid, defaultProcessProbe());
  const executableOk = typeof identity?.executable === 'string'
    && identity.executable.trim().length > 0
    && /^[a-zA-Z]:[\\/]/.test(identity.executable.trim());
  const fail = (error: string): { ok: false; error: string; stillAlive: boolean } => {
    terminateGuardianProcessOnly(pid);
    const gone = awaitGuardianGone(pid);
    return { ok: false, error, stillAlive: !gone };
  };
  if (!identity?.commandLine || !executableOk) {
    return fail(`guardian(pid=${pid}) 身份不可得/命令行不可读/可执行文件非绝对路径——` +
      'Windows containment 绑定失败，立即团灭并复验消失（fail-closed）');
  }
  if (!identity.commandLine.includes(guardianToken)) {
    return fail(`guardian(pid=${pid}) 命令行不含身份 token「${guardianToken}」——` +
      '绑定失败，立即团灭并复验消失（fail-closed）');
  }
  return { ok: true, identity };
}

export function testingEvidenceGaps(disposition: CurrentDisposition): CurrentDisposition['completionBlocking'] {
  return disposition.completionBlocking.filter(problem => problem.owner === 'testing' && problem.action === 'verify'
    && ['unverifiable_must_fix', 'runtime_step_evidence', 'runtime_step_evidence_identity'].includes(problem.id));
}

/** 把 gate 的真实末尾错误压缩成可直接回喂下一轮的有界文本。 */
export function formatHarnessFailureTail(raw: string | undefined, maxChars = 3_000): string | undefined {
  if (!raw?.trim()) return undefined;
  const clean = raw
    .replace(/\u001b\[[0-9;]*m/g, '')
    .split(/\r?\n/)
    .map((line) => line.trimEnd())
    .filter((line) => line.trim().length > 0)
    .join('\n');
  return clean ? clean.slice(-maxChars) : undefined;
}

/**
 * P1-B：收集"超时可续作"的 partial 产物（项目相对路径）。
 * 仅列已落盘者：各 phase 的主产物 + context-exploration.md（探索缓存，最值得复用）。
 * coding 的源码在工作树天然持久，不在此列。
 */
const TIMEOUT_RESUMABLE_ARTIFACT_BY_PHASE: Record<FeaturePhase, string[]> = {
  spec: ['spec.md'],
  plan: ['plan.md'],
  coding: [],
  review: ['review-report.md'],
  ut: [],
  testing: ['test-report.md'],
};




export function collectTimeoutResumableArtifacts(
  projectRoot: string,
  feature: string,
  phase: FeaturePhase,
  sinceMs = 0,
): string[] {
  const out: string[] = [];
  const toRel = (abs: string): string => path.relative(projectRoot, abs).replace(/\\/g, '/');
  // mtime 守卫：只复用本 run 起始之后产出的产物，过滤跨 run/feature 的陈旧报告，
  // 避免把旧结论当作"本次 partial work"回喂（codex P2）。
  const freshEnough = (abs: string): boolean => {
    try {
      return fs.statSync(abs).mtimeMs >= sinceMs;
    } catch {
      return false;
    }
  };
  for (const fileName of TIMEOUT_RESUMABLE_ARTIFACT_BY_PHASE[phase] ?? []) {
    try {
      const abs = featureArtifactPath(projectRoot, feature, fileName);
      if (fs.existsSync(abs) && freshEnough(abs)) out.push(toRel(abs));
    } catch {
      /* 路径解析失败不阻断主流程 */
    }
  }
  try {
    const ce = path.join(receiptDirPath(projectRoot, feature, phase), 'context-exploration.md');
    if (fs.existsSync(ce) && freshEnough(ce)) out.push(toRel(ce));
  } catch {
    /* ignore */
  }
  return out;
}

export function resolveFrozenManifestHash(
  priorEvents: ReadonlyArray<{ type?: string; manifest_hash?: unknown }>,
  currentHash: string | null,
): string | null {
  for (const e of priorEvents) {
    if (e.type === 'run_start' && typeof e.manifest_hash === 'string' && e.manifest_hash) {
      return e.manifest_hash;
    }
  }
  return currentHash;
}

/**
 * T2 5a 收口刀（codex P1-1）：manifest **出生基线**解析——只认仓内 events，不认场外缓存。
 *
 * fold 语义（与 resolveFrozenManifestHash 同构，"首个 run_start
 * 说了算"）：首个 `run_start.manifest_identity_fields` 为出生基线；其后每条
 * `manifest_identity_rebase.to_fields`（授权 rebase 的审计事件）把基线前进到新值——
 * override rebase 过一次后，后续 resume 不再复报同一漂移。
 *
 * 无 run_start / 旧 schema 缺该字段 → null（无基线，按当前身份继续）；刻意不回落
 * 场外缓存，避免同一身份出现第二真源。
 */
export function resolveManifestIdentityBaseline(
  priorEvents: ReadonlyArray<{ type?: string; manifest_identity_fields?: unknown; to_fields?: unknown }>,
): Record<string, string> | null {
  const created = priorEvents.filter((event) => event.type === 'run_created');
  if (created.length > 1) {
    throw new Error('run_created 出生事件重复，无法确定唯一出生基线（creation_incomplete）。');
  }
  let baseline: Record<string, string> | null = null;
  const modernBirth = created[0];
  if (modernBirth) {
    if (!modernBirth.manifest_identity_fields || typeof modernBirth.manifest_identity_fields !== 'object') {
      throw new Error('run_created 缺少 manifest_identity_fields，无法恢复出生基线（creation_incomplete）。');
    }
    baseline = modernBirth.manifest_identity_fields as Record<string, string>;
  }
  for (const e of priorEvents) {
    if (!modernBirth && e.type === 'run_start' && baseline === null
        && e.manifest_identity_fields && typeof e.manifest_identity_fields === 'object') {
      baseline = e.manifest_identity_fields as Record<string, string>;
    } else if (e.type === 'manifest_identity_rebase'
        && e.to_fields && typeof e.to_fields === 'object') {
      const rebased = e.to_fields as Record<string, string>;
      if (modernBirth && baseline?.run_base_sha !== rebased.run_base_sha) {
        throw new Error('manifest_identity_rebase 试图改写 run_base_sha（baseline_corruption_or_tampering）。');
      }
      baseline = rebased;
    }
  }
  return baseline;
}

/**
 * manifest 身份漂移决策（锁内、副作用前调用）——纯函数抽出供真路径测试。
 * 基线信任规则（T2 5a 收口刀改版）：
 *   - 基线=events 出生基线（resolveManifestIdentityBaseline）；null → 无基线，当前身份即
 *     effective（场外缓存的存在与否**不得**出现在本决策的输入里）；
 *   - 字段级授权：changed ⊆ (override 旗标授权集 ∪ fidelity transition 验真授权集) 才 rebase；
 *     未授权漂移 halt（真冲突：出生意图与当前 manifest 不一致且无人授权）。
 *   - legacy checkpoint 聚合迁移分支已随 checkpoint 基线一并退役（events 无 legacy 形态问题）。
 */
export function resolveManifestDriftDecision(args: {
  currentFields: Record<string, string>;
  currentHash: string;
  /** events 出生基线（null=无基线，见 resolveManifestIdentityBaseline） */
  birthFields: Record<string, string> | null;
  overrides: { 'override-manifest': boolean; 'override-start': boolean; 'override-end': boolean };
}): {
  currentFields: Record<string, string>;
  effectiveHash: string;
  rebaseApplied: boolean;
  rebaseAuthorizedBy: string | null;
  /** 顶层字段级变更清单；无漂移时为空数组，供授权审计。 */
  changedFields: string[];
  halt: {
    message: string;
    changedFields: string[];
    authorized: string[] | 'all';
    classification?: 'baseline_corruption_or_tampering';
  } | null;
} {
  const base = {
    currentFields: args.currentFields,
    effectiveHash: args.currentHash,
    rebaseApplied: false,
    rebaseAuthorizedBy: null as string | null,
    changedFields: [] as string[],
    halt: null as {
      message: string;
      changedFields: string[];
      authorized: string[] | 'all';
      classification?: 'baseline_corruption_or_tampering';
    } | null,
  };
  if (args.birthFields === null) return base;
  const changed = diffManifestIdentityFields(args.birthFields, args.currentFields);
  if (changed.length === 0) return base;
  if (changed.includes('run_base_sha')) {
    return {
      ...base,
      changedFields: changed,
      halt: {
        message:
          'manifest.run_base_sha 与 run_created 出生基线不一致——该字段不可由 override/rebase 改写，' +
          '按 baseline_corruption_or_tampering 拒绝继续。',
        changedFields: changed,
        authorized: [],
        classification: 'baseline_corruption_or_tampering',
      },
    };
  }
  const auth = overrideAuthorizedIdentityFields({
    'override-manifest': args.overrides['override-manifest'],
    'override-start': args.overrides['override-start'],
    'override-end': args.overrides['override-end'],
  });
  const authAll = auth === 'all';
  const authSet = authAll
    ? null
    : auth;
  const authList = authAll ? ('all' as const) : [...authSet!].sort();
  const authorized = authAll || changed.every(f => authSet!.has(f));
  if (!authorized) {
    return {
      ...base,
      changedFields: changed,
      halt: {
        message:
          `manifest 身份字段在停机窗口漂移且未被对应 override 授权（变更字段：${changed.join('、')}；` +
          `授权字段：${authAll ? 'all' : (authList as string[]).join('、') || '无'}）——resume 拒绝继续（fail-closed）。` +
          '合法变更：--override-manifest（需求、来源或明示用户截止）/ --override-start/--override-end（对应字段）。',
        changedFields: changed,
        authorized: authList,
      },
    };
  }
  return {
    ...base,
    changedFields: changed,
    rebaseApplied: true,
    rebaseAuthorizedBy: authAll ? 'override-manifest' : [...(authSet ?? [])].sort().join(','),
  };
}

// ---------------------------------------------------------------------------
// feature 级 head（七轮 P0-3 起，收口后语义）：vision 账本是 feature 级共享文件，
// per-run checkpoint 只是同 run resume 的恢复缓存；head 是**跨 run 连续性观察锚**
// （无签名纯内容快照）——每次 fresh run/resume 先验，失配/损坏=自动 discontinuity
// 重建（记录断裂、撤销连续性主张），合法写点后单调 generation 更新。
// ---------------------------------------------------------------------------


/**
 * plan d6b1a8e3 t5④（codex 订正）：把**生产端已落盘的真实投影**回填进 outcome。
 *
 * 为什么不在 report 端算：报告只有 halt_reason 与中性上下文，按它重新 decide() 会丢掉
 * runner 当时掌握的结构事实（回退预算 / 截断链 / 重复 drift 指纹），把 TERMINAL 重算成
 * RECOVERY_PENDING——「运行器说本 run 已无法恢复、报告说正在自动恢复」。
 *
 * 为什么不逐个 outcomes.push 补：halt push 点有十几处，逐个补必漏；而事件写盘层
 * （withRunDisposition）已对**每一条** phase_halt 落了投影，取同 phase 最后一条即权威值。
 */
export function enrichOutcomesWithProjection<T extends { phase: unknown; halted?: boolean }>(
  outcomes: readonly T[],
  events: ReadonlyArray<Record<string, unknown>>,
): T[] {
  const byPhase = new Map<string, { run_disposition?: unknown; run_wait_kind?: unknown; probe?: unknown }>();
  // codex 第九批 P0：**有序覆盖语义**（与 rebuildOutcomesFromEvents 同规则）——
  // 后来的 phase_verdict{advance/defer} 清除该 phase 的旧 halt 投影。否则
  // 「ut WAITING 停放 → resume 重跑 PASS」会产出"ut PASS + run_disposition=WAITING"
  // 的自相矛盾报告，且下一次 resume 又把已成功的 ut 重新入队（纯函数回放实证）。
  const CLEARING_ACTIONS = new Set([
    'advance', 'defer_external_and_continue_if_allowed', 'defer_external_and_halt',
  ]);
  for (const e of events) {
    if (e?.type === 'phase_verdict' && (CLEARING_ACTIONS.has(String(e.action))
      || e.verdict === 'PASS' && e.harness_exit === 0 && e.stale_summary !== true)) {
      byPhase.delete(String(e.phase));
      continue;
    }
    if (e?.type !== 'phase_halt') continue;
    if (typeof e.run_disposition !== 'string') continue;
    // plan 4e6fb3b6 §5.2：停机事件上的探针随处置字段一起进 outcome（责任阶段即 outcome.phase），
    // run_end 由此同源复制，supervisor 才能在 run_end 成为来源事件时照样唤醒。
    byPhase.set(String(e.phase), { run_disposition: e.run_disposition, run_wait_kind: e.run_wait_kind, probe: e.probe });
  }
  return outcomes.map((o) => {
    const proj = byPhase.get(String(o.phase));
    if (!proj) return o;
    return {
      ...o,
      run_disposition: proj.run_disposition,
      ...(typeof proj.run_wait_kind === 'string' ? { run_wait_kind: proj.run_wait_kind } : {}),
      ...(typeof proj.probe === 'string' && proj.probe ? { probe: proj.probe } : {}),
    };
  });
}

/**
 * b3e8d4c7 t5②：scope 自动回退后交给 plan 的**未受信上下文**。
 *
 * 措辞纪律（比内容更重要）：这是 runner 在陈述**已观察到的事实**，**不是**「这些文件
 * 已获批准，请加进去」。scope 该不该扩由 plan 阶段及其既有 harness 独立裁决——把它写成
 * 指令就等于让下游给自己授权，正是本 plan 要堵的那件事。
 */
interface PhaseWriteRecoveryPromptContext {
  targetPhase: string;
  sourcePhase: string;
  files: string[];
  preimages?: Record<string, string | null>;
  afterReport?: boolean;
}

function buildPhaseWriteRecoveryContextBlock(ctx: PhaseWriteRecoveryPromptContext): string {
  if (ctx.sourcePhase === ctx.targetPhase && ctx.preimages) return [
    '', '## Restore only your previous unauthorized writes',
    '恢复本次调用自己造成的越界改动到以下调用前hash；保留此前dirty字节，不扩大业务写权。不得blind git restore、覆盖HEAD或删除整目录。',
    '缺少可信前像、无法还原时如实说明具体文件与缺口，不猜造原字节；已经合法完成的其它工作保留。',
    ...Object.entries(ctx.preimages).map(([file, hash]) => `${file}: pre_sha256=${hash ?? 'missing (only this newly created file may be removed)'}`), '',
  ].join('\n');
  return [
    '',
    '## Why this phase is running again (UNTRUSTED observation — not an authorization)',
    '',
    ctx.afterReport ? `Inputs changed after the prior report was archived; the original post-snapshot remains unchanged. Recheck them at ${ctx.targetPhase}; the later writer is not attributed to the earlier author.`
      : `The previous ${ctx.sourcePhase} invocation changed artifacts owned by this ${ctx.targetPhase} phase.`,
    'The bytes were preserved only as untrusted input; the previous evidence was invalidated.',
    'Re-evaluate the affected artifacts independently and let this phase\'s normal gates decide whether they are valid:',
    '',
    '```text',
    ...ctx.files,
    '```',
    '',
  ].join('\n');
}

/**
 * 作者前置知识：原生索引、任务候选与 extension 同源装配，保留旧导出名供调用者兼容。
 * extension 诊断与有效输入同时保留；原生知识继续可读，不新增 goal 门禁。
 */
type FeatureExtensionContext = {
  frameworkRoot: string; feature: string; runId?: string; requirement?: string;
  contracts?: import('./utils/types').ContractsSpec;
};

function prepareExtensionInputsForPhase(projectRoot: string, phase: string, context?: FeatureExtensionContext,
  prepared?: import('./utils/types').ExtensionBundle) {
  const frameworkRoot = context?.frameworkRoot ?? detectRepoLayout(__dirname).frameworkRoot;
  const bundle = prepared ?? preparePhaseExtensionInputs(projectRoot, frameworkRoot, [phase], 'author');
  if (bundle && bundle.errors.length > 0) {
    const brief = bundle.errors.slice(0, 3).map(e => `${e.code}: ${e.message}`).join('；');
    console.warn(
      `[goal-runner] ⚠ extension 作者前置输入诊断：${brief}；运行 harness-runner.ts --phase extensions 修复。`,
    );
  }
  let contracts = context?.contracts;
  if (context && !contracts) {
    try { contracts = readRunBoundContracts(projectRoot, context.frameworkRoot, context.feature, context.runId); }
    catch { /* 未有施工契约的作者仍从需求和原生索引发现；原输入门禁负责契约缺失。 */ }
  }
  const knowledge = assembleKnowledge({ projectRoot, frameworkRoot, phase,
    subject: 'feature', role: 'author', requirement: context?.requirement, contracts, extensionBundle: bundle });
  const ut = phase === 'ut' ? '\n\n' + renderUtFormatContractLines(projectRoot, undefined, bundle.skillAssetAbsPaths).join('\n') : '';
  return { instruction: renderKnowledge(knowledge) + ut, bindings: featureExtensionBindingSegment(bundle, phase, projectRoot, knowledge) };
}

export function extensionInputsForPhase(projectRoot: string, phase: string, context?: FeatureExtensionContext): string {
  return prepareExtensionInputsForPhase(projectRoot, phase, context).instruction;
}

function prepareWorkUnitExtensions(projectRoot: string, methods: readonly string[], context: FeatureExtensionContext) {
  const prepared = preparePhaseExtensionInputs(projectRoot, context.frameworkRoot, methods, 'author');
  const authorBundle = { ...prepared, bindings: prepared.bindings.filter(binding => binding.at === FEATURE_AUTHOR_AT) };
  const inputs = methods.map(method => prepareExtensionInputsForPhase(projectRoot, method, context, authorBundle));
  const assets = methods.includes('ut') ? Object.values(prepared.plugins).flatMap(plugin =>
    Object.entries(plugin.skillAssetAbsPaths['business-ut'] ?? {}).flatMap(([id, file]) =>
      prepared.skillAssetAbsPaths['business-ut']?.[id] === file ? [{
        source: plugin.source, ability: plugin.id, id, path: path.relative(projectRoot, file).split(path.sep).join('/'),
        plugin_manifest: path.relative(projectRoot, plugin.manifestPath).split(path.sep).join('/'),
      }] : [])) : [];
  const instructions = [...new Set(inputs.map(input => input.instruction).filter(Boolean))];
  return {
    instructions: instructions.length ? [
      "Before writing this work unit's artifacts, read the knowledge inputs below that apply to this work unit.",
      '采用已选扩展资源时沿当前工作单元的真实授权。外部发送、敏感或不可逆动作由有权方确认。',
      ...instructions,
    ] : [],
    segments: [...inputs.flatMap(input => input.bindings ? [input.bindings] : []),
      ...(assets.length ? [{ extension_feature_assets: assets }] : [])],
  };
}

export function phaseInvocationCommands(projectRoot: string, frameworkRoot: string, feature: string, phase: string,
  attended?: { runId: string; attemptId: string; ownerId: string; ownerEpoch: number }): string[] {
  const quote = (value: string): string => process.platform === 'win32'
    ? `'${value.replace(/'/g, "''")}'` : `'${value.replace(/'/g, "'\\''")}'`;
  const args = ['npx ts-node', quote(path.join(frameworkRoot, 'harness', 'harness-runner.ts')), '--project-root', quote(projectRoot),
    '--phase', quote(phase), '--feature', quote(feature)];
  if (attended) args.push('--goal-run-id', quote(attended.runId), '--goal-attempt-id', quote(attended.attemptId),
    '--goal-owner-id', quote(attended.ownerId), '--goal-owner-epoch', String(attended.ownerEpoch));
  return [`${args.join(' ')} --summary`, `${args.join(' ')} --sync-closure`];
}

/**
 * Detect an orphaned-but-incomplete prior run for a feature: feature.lock is stale
 * (dead owner pid / heartbeat TTL) AND its run never reached a COMPLETED terminal
 * status. Returns the run to resume, or null when starting fresh is safe (no lock /
 * live runner / prior run already COMPLETED / run unidentifiable).
 */
export function resolveOrphanedIncompleteRun(
  featureRunsDirAbs: string,
  projectRootAbs?: string,
): { runId: string; reason: string; runMode: 'authoritative' | 'dry' | 'unknown' } | null {
  const featureLockPath = path.join(featureRunsDirAbs, FEATURE_LOCK_NAME);
  const existing = readLockRecord(featureLockPath);
  if (!existing) return null; // clean
  if (!isLockStale(existing)) return null; // live runner → acquireGoalLocks will BLOCK
  const runId = existing.run_id;
  if (!runId) return null; // unidentifiable owner → fall through (steal stale lock)
  // plan e7c2a4d8 T1b''/v23 P1-①：orphan 按 lock 的 run_mode/report_dir 定位与分流。
  // 新 writer 恒写两字段；legacy 记录（宿主升级现场）默认 goal-runs/<run_id>，再以
  // events 会话判别三态（仅 dry / 有 authoritative / 无法判断——不猜）。
  if (existing.run_mode === 'dry') {
    // stale dry orphan：不提示 resume（dry 无 resume 语义），真实 run 按既有
    // stale-lock 流程直接接管（acquireGoalLocks 会偷 stale 锁）。
    return null;
  }
  const eventsAbs =
    existing.report_dir && projectRootAbs
      ? path.join(projectRootAbs, ...existing.report_dir.split('/'), 'events.jsonl')
      : path.join(featureRunsDirAbs, runId, 'events.jsonl');
  const creation = inspectGoalRunCreationFiles(
    path.join(path.dirname(eventsAbs), 'manifest.json'),
    eventsAbs,
  );
  if (creation.state === 'creation_incomplete' || creation.state === 'absent') {
    // 创建残留不是已启动占位者：不引导 resume，也不阻止同 feature 重新创建。
    return null;
  }
  const events = loadEventsJsonl(eventsAbs); // T1c：orphan 分类须读 raw（自行判别 dry 会话）
  if (existing.run_mode === undefined && creation.state !== 'complete') {
    // legacy 三态判别（v23 P1-①）：run_start 会话形态。
    const starts = events.filter((e) => e.type === 'run_start');
    if (starts.length === 0) {
      return { runId, reason: 'legacy lock 无法判别 run 形态（events 缺失/无 run_start）', runMode: 'unknown' };
    }
    if (starts.every((e) => (e as { dry_run?: unknown }).dry_run === true)) {
      return null; // 仅 dry session → 按 stale dry orphan 处置
    }
  }
  const end = resolveEffectiveRunEnd(events);
  if (
    end?.status === 'COMPLETED' || // legacy
    end?.status === 'CHAIN_SLICE_COMPLETED'
  ) {
    return null; // prior run finished; only a leftover lock
  }
  const reason = isPidAlive(existing.pid) ? 'lock 心跳超时（owner 未释放）' : 'owner 进程已退出';
  return { runId, reason, runMode: 'authoritative' };
}

/**
 * Fresh-start guard: refuse to spin up a brand-new run_id when an orphaned-but-
 * incomplete run already exists for this feature; guide `--resume` instead.
 * `--force` overrides (steal + fresh). No-op for `--resume`.
 */
function guardOrphanedFeatureRun(
  projectRoot: string,
  featuresDir: string,
  feature: string,
  force: boolean,
): boolean {
  if (force) return false;
  const featureRunsDirAbs = path.join(projectRoot, featuresDir, featureRelativePath(feature), 'goal-runs');
  const orphan = resolveOrphanedIncompleteRun(featureRunsDirAbs, projectRoot);
  if (!orphan) return false;
  if (orphan.runMode === 'unknown') {
    // v23 P1-①：无法判别形态——不猜、不给 resume 指引，人工处置。
    console.error(
      `[goal-runner] BLOCKER: feature "${feature}" 有形态无法判别的孤儿 lock（run "${orphan.runId}"，` +
        `${orphan.reason}）。请人工核查 goal-runs/${orphan.runId}/ 后处置；确认放弃加 --force。`,
    );
    return true;
  }
  console.error(
    `[goal-runner] BLOCKER: feature "${feature}" 有未完成的 goal-run "${orphan.runId}"` +
      `（疑似孤儿：${orphan.reason}）。\n` +
      `  续跑既有 run（推荐）: --resume ${orphan.runId} --feature ${feature} [--force-resume]\n` +
      `  确认放弃该 run 改起全新 run: 本次命令加 --force`,
  );
  return true;
}

function acquireGoalLocks(
  projectRoot: string,
  featuresDir: string,
  feature: string,
  run: {
    runId: string;
    reportDir: string;
    runMode: 'authoritative' | 'dry';
    explicitTakeover?: boolean;
    ownerKind?: RunOwnerKind;
    leaseMs?: number;
    sessionRequest?: IssuedSessionExecution;
    resumeSessionToken?: RunFenceToken;
  },
): void {
  const { runId, reportDir, runMode } = run;
  const featureRunsDir = path.join(projectRoot, featuresDir, featureRelativePath(feature), 'goal-runs');
  const featureLockPath = path.join(featureRunsDir, FEATURE_LOCK_NAME);
  // plan e7c2a4d8 T1b''：per-run lock 从 canonical manifest.report_dir 派生
  //（dry 落 goal-runs/.dry/<run_id>/）；feature 串行锁继续共享（同 feature 串行）。
  const runLockPath = path.join(projectRoot, ...reportDir.split('/'), RUN_LOCK_NAME);

  const fRecord = tryAcquireLock(featureLockPath, {
    run_id: runId, run_mode: runMode, report_dir: reportDir,
  });
  if (!fRecord) {
    const existing = readLockRecord(featureLockPath);
    throw new Error(formatLockBlocker(featureLockPath, existing));
  }

  const runDir = path.dirname(runLockPath);
  let existingControl = ensureRunControl(runDir, runId);
  existingControl = markExpiredSessionOrphaned(runDir, runId);
  const ownerKind = run.ownerKind ?? 'process';
  const leaseMs = Math.max(1, Math.trunc(run.leaseMs ?? 60_000));
  const ownerInput = {
    kind: ownerKind,
    owner_id: fRecord.ownerId,
    ...(ownerKind === 'session' ? { lease_ms: leaseMs } : {}),
  };
  const resumeSessionToken = run.resumeSessionToken ?? run.sessionRequest?.request.context.owner;
  const acquiredControl = resumeSessionToken
    ? { ok: true as const, control: resumeIssuedSessionOwner(runDir, resumeSessionToken), token: resumeSessionToken }
    : run.explicitTakeover && existingControl.owner?.state === 'orphaned_session'
      ? { ok: true as const, ...forceTakeoverRunOwner(
          runDir, runId, existingControl.current_epoch, ownerInput,
        ) }
      : casAcquireRunOwner(runDir, runId, existingControl.current_epoch, ownerInput);
  if (!acquiredControl.ok) {
    releaseLock(featureLockPath, fRecord.ownerId);
    console.error('[goal-runner] BLOCKER: run-control owner busy or epoch changed');
    throw new Error('[goal-runner] BLOCKER: run-control owner busy or epoch changed');
  }
  setLockEpoch(featureLockPath, fRecord.ownerId, acquiredControl.token.epoch);
  const rRecord = tryAcquireLock(runLockPath, {
    run_id: runId, run_mode: runMode, report_dir: reportDir, ownerId: fRecord.ownerId,
    epoch: acquiredControl.token.epoch,
  });
  if (!rRecord) {
    if (!resumeSessionToken) releaseRunOwner(runDir, acquiredControl.token);
    releaseLock(featureLockPath, fRecord.ownerId);
    const existing = readLockRecord(runLockPath);
    throw new Error(formatLockBlocker(runLockPath, existing));
  }

  runControl = { dir: runDir, token: acquiredControl.token };
  const heartbeatMs = ownerKind === 'session'
    ? Math.max(250, Math.min(LOCK_HEARTBEAT_MS, Math.trunc(leaseMs / 3)))
    : lockHeartbeatIntervalMs();
  featureLock = {
    path: featureLockPath,
    ownerId: fRecord.ownerId,
    interval: setInterval(() => {
      touchLock(featureLockPath, fRecord.ownerId);
      try {
        if (ownerKind === 'session' && runControl) {
          renewSessionLease(runControl.dir, runControl.token, leaseMs);
        }
        progressHeartbeatHook?.();
      } catch (err) {
        console.warn(
          `[goal-runner] owner/progress heartbeat failed (non-fatal): ${(err as Error).message}`,
        );
      }
    }, heartbeatMs),
  };
  runLock = { path: runLockPath, ownerId: rRecord.ownerId };
  // plan a4f7e2b1 t1（codex 订正）：**取锁后立即写一次 beacon**，不等 60s 首次心跳。
  // 否则新 run 启动到首次心跳之间 beacon 为 absent，supervisor 按「无可信证据即 stale」
  // 会去 --resume 一个**还活着**的 run：虽被 owner lock 拦下，但 supervisor_restart
  // 已记账，白白吃掉一次重启预算。定时器此后只负责刷新。
  try {
    writeLivenessBeacon({ projectRoot, reportDir: run.reportDir, runId: run.runId });
  } catch { /* 非致命：写不成按 stale 处置，方向保守 */ }
}

function emitMilestone(line: string): void {
  console.log(line);
}

function setupProgressHooks(
  manifest: GoalManifest,
  projectRoot: string,
  frameworkRoot: string,
  featuresDir: string,
  workflow: ReturnType<typeof resolveWorkflowSpec>,
  writerState: ProgressWriterState,
): (force?: boolean, writeMd?: boolean, currentDisposition?: import('./utils/check-disposition').CurrentDisposition) => void {
  let observedDisposition: CurrentDisposition | null = null;
  const flushProgress = (force = false, writeMd = false, currentDisposition?: CurrentDisposition | null): void => {
    if (currentDisposition) observedDisposition = currentDisposition;
    try {
      assertGoalBoundary('progress_write');
      const now = Date.now();
      if (!force && shouldThrottleSnapshot(writerState, now)) return;
      const ctx = loadProgressContext(projectRoot, manifest, featuresDir);
      const snapshot = projectGoalProgress({
        projectRoot,
        frameworkRoot,
        currentDisposition,
        manifest,
        events: ctx.events,
        workflow,
        featureLock: ctx.featureLock,
        runnerLock: ctx.runnerLock,
        nowMs: now,
        liveProbe: false,
        // e9d4b7a3 t4：progress.json 与 runner 熔断同一折叠入口（supersede lineage）
        featuresDir,
      });
      observedDisposition = snapshot.current_disposition ?? null;
      writeProgressSnapshotAtomic(projectRoot, manifest.report_dir, snapshot, writeMd);
      writerState.lastWriteMs = now;
    } catch (err) {
      console.warn(
        `[goal-runner] progress snapshot failed (non-fatal): ${(err as Error).message}`,
      );
    }
  };

  const writeHeartbeat = (): void => {
    if (!progressPhase) return;
    try {
      const currentEvents = loadAuthoritativeEvents(path.join(projectRoot, manifest.report_dir, 'events.jsonl'));
      const currentInvoke = [...currentEvents].reverse().find(event => event.type === 'agent_invoke_start' && event.phase === progressPhase);
      const outputLog = invocationOutputLogPath(path.resolve(projectRoot, manifest.report_dir), progressPhase, currentInvoke?.invoke_id);
      let agentOutputMtime: string | null = null;
      let agentOutputBytes = 0;
      if (fs.existsSync(outputLog)) {
        const st = fs.statSync(outputLog);
        agentOutputMtime = new Date(st.mtimeMs).toISOString();
        agentOutputBytes = st.size;
      }
      const lockRec = featureLock ? readLockRecord(featureLock.path) : null;
      const eventsPath = path.join(projectRoot, manifest.report_dir, 'events.jsonl');
      const events = loadAuthoritativeEvents(eventsPath);
      // e9d4b7a3 t4：heartbeat 与 runner 熔断/progress.json 同源——先沿 supersede 链折叠，
      // 再 resolveResumedBudget（旧实现 countAgentInvokeStarts(当前 run) → supersede 链
      // 下显示 5/30 假象，宿主看不到余量撞墙）。
      const activity = readOriginalDeliveryActivity(projectRoot, manifest) ?? readExecutionActivity(events);
      appendEvent(manifest.report_dir, projectRoot, {
        type: 'heartbeat',
        phase: progressPhase,
        substep: progressSubstep,
        elapsed_ms: activity.active_ms,
        turns_used: activity.calls,
        lock_updated_at: lockRec?.updated_at ?? null,
        agent_output_mtime: agentOutputMtime,
        agent_output_bytes: agentOutputBytes,
      });
      // plan a4f7e2b1 t1：随心跳刷新 liveness beacon。**写侧唯一归属 run 自己**——
      // 探针只读不写。刷新失败不致命（beacon 缺失按 stale 处理，方向保守）。
      try {
        writeLivenessBeacon({
          projectRoot, reportDir: manifest.report_dir, runId: manifest.run_id,
        });
      } catch { /* 非致命：缺 beacon 会被判 stale，不会被误判存活 */ }
      // Heartbeats refresh observation only; acceptance is recomputed at work/stage boundaries.
      flushProgress(false, false, observedDisposition);
    } catch (err) {
      console.warn(
        `[goal-runner] progress heartbeat failed (non-fatal): ${(err as Error).message}`,
      );
    }
  };

  progressHeartbeatHook = writeHeartbeat;

  return flushProgress;
}

export function buildAgentWarn(invoke: {
  exitCode: number;
  timed_out?: boolean;
  silent_killed?: boolean;
  completion_observed?: boolean;
  duration_ms?: number;
}): string | undefined {
  if (invoke.exitCode === 0 && !invoke.timed_out && !invoke.silent_killed) return undefined;
  // plan b7d2e9f4 §3.4：完成后被宽限清理 kill 的非零退出码只是噪声；timeout / silent_killed / 真实失败照报。
  if (invoke.completion_observed && !invoke.timed_out && !invoke.silent_killed) return undefined;
  const parts: string[] = [];
  if (invoke.timed_out) parts.push('timed_out');
  if (invoke.silent_killed) parts.push('silent_killed');
  if (invoke.exitCode !== 0) parts.push(`exit=${invoke.exitCode}`);
  if (invoke.duration_ms != null) parts.push(`${invoke.duration_ms}ms`);
  return `agent observability: ${parts.join(', ')} (harness gate used fresh summary)`;
}

/**
 * Build the argv for the detached child: strip `--detach`, add `--detached-child`,
 * and (for a fresh run) thread the pre-generated `--run-id` so the child's manifest
 * matches the run_id the launcher already printed. Resume already carries its id.
 */
export function buildDetachedChildArgv(
  rawArgs: string[],
  runId: string,
  opts: { resume: boolean },
): string[] {
  const out: string[] = [];
  let authorized = false;
  for (let i = 0; i < rawArgs.length; i++) {
    const a = rawArgs[i];
    if (a === '--detach') continue;
    if (a === '--run-id') {
      i++; // drop any pre-existing --run-id + its value; we re-add canonically
      continue;
    }
    if (a === '--authorize-autonomy') { authorized = true; out.push(a); continue; }
    out.push(a);
  }
  out.push('--detached-child');
  if (!opts.resume) out.push('--run-id', runId);
  // plan 6fd6c8c1 §4.3.2：父进程已把 `--detach` 归一为无人值守授权；子进程不能再从
  // 剥离后的 argv 猜，也不能靠 --detached-child 自我授权。用既有非持久参数透传原输入；
  // supervisor 的 `--resume … --detach` 同样走这条入口，重启不丢授权。
  if (!authorized && !rawArgs.includes('--adopt-session-transport')) out.push('--authorize-autonomy');
  return out;
}

/**
 * `--detach` launcher: spawn the real run as an independent background process and
 * return immediately. Critical Windows semantics (see chrys shell-tool host):
 *  - child stdio → log file, NEVER the parent's inherited stdout/stderr pipe, so a
 *    blocking host (chrys `communicate()`) sees EOF and the launcher "completes";
 *  - launcher exits 0 fast → host's clean-exit path does not tree-kill the child.
 */
export type DetachedStartupResult =
  | { state: 'ready'; event: 'run_start' | 'execution_attached' }
  | { state: 'terminal'; status: string }
  | { state: 'alive_timeout'; detail: string }
  | { state: 'failed'; detail: string };

export async function waitForDetachedStartup(input: {
  projectRoot: string;
  reportDirRel: string;
  runId: string;
  baselineEventCount: number;
  childExitCode: () => number | null;
  childAlive?: () => boolean;
  childError?: () => string | undefined;
  adoptedExecution?: () => boolean;
  timeoutMs?: number;
  pollMs?: number;
}): Promise<DetachedStartupResult> {
  const deadline = Date.now() + Math.min(30_000, Math.max(1, input.timeoutMs ?? 10_000));
  const pollMs = Math.max(1, input.pollMs ?? 50);
  const runDir = path.resolve(input.projectRoot, ...input.reportDirRel.split('/'));
  const eventsPath = path.join(runDir, 'events.jsonl');
  const manifestPath = path.join(runDir, 'manifest.json');
  const progressPath = path.join(runDir, 'progress.json');
  const logPath = path.join(runDir, 'detach.log');
  const logTail = (): string => {
    try { return fs.readFileSync(logPath, 'utf8').slice(-400).replace(/\s+/g, ' ').trim(); } catch { return ''; }
  };
  while (true) {
    const spawnError = input.childError?.();
    if (spawnError) return { state: 'failed', detail: `child spawn failed: ${spawnError}` };
    let manifestMatches = false;
    try {
      const manifest = JSON.parse(fs.readFileSync(manifestPath, 'utf8')) as { run_id?: unknown };
      manifestMatches = manifest.run_id === input.runId;
    } catch { /* child may not have published manifest yet */ }
    const events = fs.existsSync(eventsPath) ? loadEventsJsonl(eventsPath).slice(input.baselineEventCount) : [];
    const terminal = [...events].reverse().find(event => event.type === 'run_end');
    if (manifestMatches && terminal) return { state: 'terminal', status: String(terminal.status ?? 'unknown') };
    if (manifestMatches && events.some(event => event.type === 'run_start')) return { state: 'ready', event: 'run_start' };
    if (manifestMatches && input.adoptedExecution?.()) return { state: 'ready', event: 'execution_attached' };
    const exitCode = input.childExitCode();
    if (exitCode !== null) {
      return { state: 'failed', detail: `child exited before authoritative run_start (exit=${exitCode})${logTail() ? `: ${logTail()}` : ''}` };
    }
    // Read the authoritative facts once after a delayed poll before declaring the window elapsed.
    if (Date.now() >= deadline) break;
    await new Promise<void>(resolve => setTimeout(resolve, pollMs));
  }
  const beacon = assessLivenessBeacon({
    beacon: readLivenessBeacon(input.projectRoot, input.reportDirRel),
    runId: input.runId,
  });
  let progress = '';
  try {
    const snapshot = JSON.parse(fs.readFileSync(progressPath, 'utf8')) as { run_id?: unknown; status?: unknown; next_action?: unknown };
    if (snapshot.run_id === input.runId) progress = `; status=${String(snapshot.status ?? 'unknown')}; next=${String(snapshot.next_action ?? 'unknown')}`;
  } catch { /* optional projection */ }
  if ((input.childAlive?.() ?? input.childExitCode() === null) || beacon.state === 'alive') {
    return { state: 'alive_timeout', detail: `child still active but authoritative run_start not observed within startup window${progress}` };
  }
  return { state: 'failed', detail: `child exited during startup confirmation${logTail() ? `: ${logTail()}` : ''}` };
}

function normalizeSupersedeTargets(value: unknown): string[] {
  const values = Array.isArray(value) ? value : value === undefined ? [] : [value];
  return values
    .filter((item): item is string => typeof item === 'string' && item.trim().length > 0)
    .map(item => item.trim());
}

/**
 * plan 4e6fb3b6 §7.3：前台与 detach 共用的接续决策取数——本次调用事实（显式需求、显式型号、既有预算授权）交给
 * 同一个 decideRunContinuation；显式旗标由调用方先判，这里只算"去掉显式旗标后的"决策。
 */
function decideLaunchContinuation(
  argv: minimist.ParsedArgs,
  projectRoot: string,
  feature: string,
  opts: { plain: true; frameworkRoot?: string; requirementSources?: string[]; attended?: boolean; runProbe?: (probe: string, phase: string) => ConditionProbeResult },
): RunContinuationDecision {
  let model: string | undefined;
  try { model = normalizeAdapterModelCliValue(argv['adapter-model']); } catch { model = undefined; /* 非法值由既有校验报错 */ }
  const requirement = !argv.resume && typeof argv.requirement === 'string' && argv.requirement.trim() ? argv.requirement : undefined;
  const call: ContinuationCallFacts = {
    ...(requirement ? { requirement, ...(opts.requirementSources?.length ? { requirementSourceFiles: opts.requirementSources } : {}) } : {}),
    ...(model ? { model, ...(['adapter-provider', 'adapter-reasoning', 'adapter-model-config'].some(key => argv[key] !== undefined) ? {
      adapterModelPin: { adapter: String(argv.adapter ?? 'generic'), value: model,
        ...(argv['adapter-provider'] !== undefined ? { provider: String(argv['adapter-provider']) } : {}),
        ...(argv['adapter-reasoning'] !== undefined ? { reasoning_effort: String(argv['adapter-reasoning']) } : {}),
        ...(argv['adapter-model-config'] !== undefined ? { config_source: path.resolve(projectRoot, String(argv['adapter-model-config'])) } : {}) }
    } : {}) } : {}),
    ...(opts.attended ? { attended: true } : {}),
  };
  const runProbe = opts.runProbe;
  return decideRunContinuation({ projectRoot, frameworkRoot: opts.frameworkRoot, feature, call, ...(runProbe ? { runProbe: (_dir: string, probe: string, phase?: string) => runProbe(probe, phase ?? '') } : {}) });
}

/**
 * plan 9c3d7e1a §5.3：显式 `--resume <run>`（supervisor 拉起 / 操作者手工）也经同一恢复判断——去掉显式旗标后的接续决策若是
 * "停机所挂探针已就绪、冻结绑定已失效，从该 run 起后继"，本次调用就按起后继走，不在原 run 上继续。其余情况 `--resume` 照原样。
 */
function resumeTurnsIntoSuccessor(argv: minimist.ParsedArgs, decision: RunContinuationDecision | null): boolean {
  return Boolean(argv.resume) && !argv.force && !normalizeSupersedeTargets(argv.supersede).length
    && decision?.kind === 'successor' && decision.change === 'external_condition_ready' && decision.targets.includes(String(argv.resume).trim());
}

/**
 * plan a2f7c9e4 §3.7：返修诊断材料按调用方的**原始**参数判合法——没有 `--resume` 的 fresh 调用才拒绝。detach 子进程的参数
 * 已由父进程按同一恢复判断改写（起后继时去掉了 `--resume`），子进程不再按改写后的参数重判。这是正常内部调用链的约定
 * （`--detached-child` 由父进程传入），不是不可伪造的保证；外部手填该旗标最多让 fresh 调用读到材料并在后来出现返修窗口时注入，
 * 不改变需求、身份、授权或预算。
 * 材料只读一次进提示词，不参与接续决策、不碰冻结绑定检查。未提供返回 null；用法或读取错误抛出（调用方 exit 2）。
 */
function readRepairNotes(argv: minimist.ParsedArgs, projectRoot: string): { file: string; text: string } | null {
  const raw = typeof argv['repair-notes'] === 'string' ? argv['repair-notes'].trim() : '';
  if (!raw) return null;
  if (!argv.resume && !argv['detached-child'] && !argv['attach-created']) {
    throw new Error('--repair-notes 只随 --resume 生效（返修诊断材料不是需求；要改需求请用 --requirement-file 开新 run）。');
  }
  const file = path.resolve(projectRoot, raw);
  try {
    return { file: path.relative(projectRoot, file).replace(/\\/g, '/'), text: fs.readFileSync(file, 'utf-8').trim() };
  } catch (error) {
    throw new Error(`--repair-notes 读取失败：${(error as Error).message}`);
  }
}

/** 测试缝：detach 的子进程 spawn（缺省 child_process.spawn）；接线用例据此在进程内跑子进程那一半。 */
let injectedDetachSpawn: typeof spawn | null = null;
export function __testing_setDetachSpawn(fn: typeof spawn | null): void {
  injectedDetachSpawn = fn;
}

/** runProbe：与前台同一测试缝（GoalPhaseRuntimeLaunchOptions.conditionWait.runProbe）；生产 CLI 不传，取共享的真实探针。 */
async function runDetachLauncher(argv: minimist.ParsedArgs, runProbe?: (probe: string, phase: string) => ConditionProbeResult,
  rawArgs = process.argv.slice(2), layout = resolveRuntimeLayout({}, argv), controls?: WorkUnitExecutionControls,
  emitReceipt: (value: Record<string, unknown>) => void = value => console.log(JSON.stringify(value))): Promise<number> {
  const projectRoot = layout.projectRoot;
  const cfg = loadFrameworkConfig(projectRoot);
  const featuresDir = (cfg.paths.features_dir ?? 'doc/features').replace(/\\/g, '/');
  // plan a2f7c9e4 §3.7：材料合法性按原始参数在入口判（与前台同一函数、同一退出码），不建日志目录、不起子进程
  try {
    readRepairNotes(argv, projectRoot);
  } catch (error) {
    console.error(`[goal-runner] BLOCKER: ${(error as Error).message}`);
    return 2;
  }

  // plan e7c2a4d8 T1b（codex 六轮 P1-③）：parent 与 main 共用 resolveRawRunInput——
  // feature 仅在 manifest 时不再提前拒绝；CLI↔manifest 冲突 fail-closed；dry 派生
  // 同一 .dry 路径，parent/child 身份不分裂。
  let raw: RawRunInput;
  try {
    raw = resolveRawRunInput(argv as unknown as Record<string, unknown>, projectRoot);
  } catch (e) {
    console.error(`[goal-runner] BLOCKER: ${(e as Error).message}`);
    return 1;
  }
  const feature = raw.feature;
  assertGoalDeliveryCliOptions(argv);
  const designRequest = !raw.isResume ? resolveDesignDeliveryRequest(argv, projectRoot) : null;
  let originalDesign = !raw.dryRun ? findInitialDesignRun({ projectRoot, feature,
    ...(designRequest?.requirement ? { requirement: designRequest.requirement } : {}),
    ...(raw.isResume && raw.runId ? { runId: raw.runId } : {}) }) : null;
  let externalRequest;
  if (designRequest && !raw.dryRun && !originalDesign) {
    const existingControls = activeExecutionControls;
    activeExecutionControls = controls ?? existingControls;
    try {
      externalRequest = await prepareDesignDeliverySource({
        projectRoot, frameworkRoot: layout.frameworkRoot, feature, ...designRequest, signal: controls?.signal,
      });
    } finally { activeExecutionControls = existingControls; }
  }
  if (externalRequest?.originRequest) originalDesign = readDesignGoalOrigin(projectRoot, externalRequest.originRequest).manifest;
  const sourceWait = !externalRequest?.originRequest ? designSourceFrontDoorResult(projectRoot, externalRequest) : undefined;
  if (sourceWait) console.log(JSON.stringify(sourceWait, null, 2));
  if (controls?.signal?.aborted) return 130;
  if (sourceWait) return 0;
  if (designRequest && (raw.dryRun || designRequest.sessionRef || externalRequest)) {
    const entry = designDeliveryNextStep({ projectRoot, frameworkRoot: layout.frameworkRoot, feature, ...designRequest, externalRequest });
    if (entry && (raw.dryRun || entry.type !== 'design_preparation_required')) { console.log(JSON.stringify(entry, null, 2)); return 0; }
  }
  if (!raw.dryRun && originalDesign) assertExistingCompactRequestBlueprint(projectRoot, layout.frameworkRoot, originalDesign);
  else if (!raw.dryRun && designRequest && !designRequest.verificationOnly
    && !explicitRequestVerificationPhases({ projectRoot, frameworkRoot: layout.frameworkRoot, ...designRequest }).length) {
    assertNewCompactRequestBlueprint({ projectRoot, frameworkRoot: layout.frameworkRoot, feature,
      sessionRef: designRequest.sessionRef, intake: externalRequest?.intake });
  }
  let isResume = raw.isResume;
  const supersedeTargets = normalizeSupersedeTargets(argv.supersede);
  let runId = raw.runId ?? (originalDesign && !supersedeTargets.includes(originalDesign.run_id) ? originalDesign.run_id : newRunId());
  let launchArgs = [...rawArgs];
  if (externalRequest?.intake && !designRequest?.sessionRef) launchArgs.push('--session-ref', externalRequest.intake.session_ref);
  let sourceManifest = originalDesign ?? (raw.isResume && raw.runId ? loadGoalRunManifestFromRun(projectRoot, raw.runId, { feature })
    : argv.manifest ? loadGoalManifestFile(String(argv.manifest), projectRoot) : undefined);
  if (isResume && !raw.dryRun && !argv['adopt-session-transport'] && sourceManifest && !argv['force-resume']) {
    const actual = originalDeliveryForManifest(projectRoot, sourceManifest) ?? sourceManifest;
    const execution = isInitialDesignManifest(actual) ? resolveOriginalDeliveryExecution(projectRoot, actual) : undefined;
    const runDir = execution?.runDir ?? path.resolve(projectRoot, actual.report_dir);
    const pending = execution?.request ?? readSessionExecution(runDir);
    const owner = readRunControl(runDir, pending?.request.context.runId ?? actual.run_id)?.owner;
    if (pending && owner?.kind === 'session' && owner.owner_id === pending.request.context.owner.owner_id && owner.state !== 'released') {
      argv['adopt-session-transport'] = true;
      launchArgs.push('--adopt-session-transport', '--authorize-autonomy');
    }
  }
  const launchAdapter = reconcileRunAdapter({ projectRoot, requestedAdapter: argv.adapter ? String(argv.adapter) : sourceManifest?.adapter,
    override: Boolean(argv['override-adapter']), adapterSource: argv['adapter-source'] ? String(argv['adapter-source']) : undefined }).effectiveAdapter;
  let capturedPin = launchModelPin(argv, launchAdapter, projectRoot, sourceManifest?.adapter_model_pin);
  // plan 9c3d7e1a §5.3：supervisor 只负责拉起 `--resume`；原 run 继续还是起后继由这里与子进程用同一判断决定。
  if (isResume && !raw.dryRun && !argv['adopt-session-transport']) {
    let recovery: RunContinuationDecision | null = null;
    try { recovery = decideLaunchContinuation(argv, projectRoot, feature, { plain: true, frameworkRoot: layout.frameworkRoot, ...(runProbe ? { runProbe } : {}) }); } catch { recovery = null; /* 判断不了就照原样恢复，由恢复守卫把关 */ }
    if (resumeTurnsIntoSuccessor(argv, recovery)) {
      console.log(`[goal-runner] --resume ${String(argv.resume)}：${recovery!.reason}——改为起后继并承接它`);
      const resumeAt = launchArgs.indexOf('--resume');
      launchArgs = launchArgs.filter((arg, index) => arg !== '--force-resume' && !arg.startsWith('--resume=') && (resumeAt < 0 || (index !== resumeAt && index !== resumeAt + 1)));
      delete argv.resume;
      isResume = false;
      runId = newRunId();
    }
  }

  // plan 4e6fb3b6 §7.3：与前台同一个接续决策，在孤儿守卫与接续守卫之前执行。保持停止 = 不起子进程、不新建 run；
  // 重新接入 = 打印并等待那个既有 run（子进程按同一决策改写为恢复或附着）；新开与起后继照常给新 run id。
  const explicitContinuation = isResume || supersedeTargets.length > 0 || Boolean(argv.force);
  if (!explicitContinuation && !raw.dryRun && !originalDesign) {
    let decision: RunContinuationDecision;
    try {
      const requirement = resolveRequirementInput({
        requirement: argv.requirement,
        requirementFile: argv['requirement-file'],
        projectRoot,
      });
      decision = decideLaunchContinuation(
        { ...argv, ...(requirement.text !== undefined ? { requirement: requirement.text } : {}) } as minimist.ParsedArgs,
        projectRoot, feature, { plain: true, frameworkRoot: layout.frameworkRoot, requirementSources: requirement.sources, ...(runProbe ? { runProbe } : {}) },
      );
    } catch (error) {
      console.error(`[goal-runner] BLOCKER: ${(error as Error).message}`);
      return 1;
    }
    if (decision.kind === 'hold') {
      console.error(`[goal-runner] ${decision.guidance}`);
      return 1;
    }
    if (decision.kind === 'rejoin') {
      if (raw.runId && raw.runId !== decision.runId) {
        console.error(`[goal-runner] BLOCKER: 本次请求指定了新 run ${raw.runId}，但同一任务的未终局 run ${decision.runId} 应重新接入（${decision.reason}）`);
        return 1;
      }
      runId = decision.runId;
      sourceManifest = loadGoalRunManifestFromRun(projectRoot, decision.runId, { feature });
    } else if (decision.kind === 'successor') {
      sourceManifest = loadGoalRunManifestFromRun(projectRoot, decision.source, { feature });
    }
  }
  const reportDirRel = resolveGoalReportDir({ featuresDir, feature, runId, dryRun: raw.dryRun });

  // Same orphan guard as the foreground path — refuse a stillborn new run_id when an
  // orphaned-but-incomplete run exists (so --detach doesn't print run_id then die).
  // dry-run 隔离命名空间，不受真实 run 孤儿阻挡。显式旗标的调用照现状执行（其余已由接续决策消费）。
  if (!isResume && !raw.dryRun && explicitContinuation) {
    if (guardOrphanedFeatureRun(projectRoot, featuresDir, feature, Boolean(argv.force))) return 1;
    try {
      const requirement = resolveRequirementInput({
        requirement: argv.requirement,
        requirementFile: argv['requirement-file'],
        projectRoot,
      });
      const continuation = evaluateFreshRunContinuation({
        projectRoot,
        manifest: {
          feature,
          run_id: runId,
          report_dir: reportDirRel,
          requirement: requirement.text,
          ...(requirement.sources.length > 0 ? { requirement_source_files: requirement.sources } : {}),
          ...(supersedeTargets[0] ? { successor_of: supersedeTargets[0] } : {}),
        },
        forceFresh: Boolean(argv.force),
      });
      if (!continuation.allowed) {
        console.error(`[goal-runner] BLOCKER: ${continuation.reason}`);
        return 1;
      }
    } catch (error) {
      console.error(`[goal-runner] BLOCKER: ${(error as Error).message}`);
      return 1;
    }
  }
  capturedPin = capturedPin?.source === 'frontend' && sourceManifest?.adapter_model_pin ? undefined : freezeModelPin(capturedPin, projectRoot);
  if (capturedPin) launchArgs.push('--captured-model-pin', JSON.stringify(capturedPin));
  const reportDirAbs = path.join(projectRoot, ...reportDirRel.split('/'));
  fs.mkdirSync(reportDirAbs, { recursive: true });
  const logPathAbs = path.join(reportDirAbs, 'detach.log');
  const logFd = fs.openSync(logPathAbs, 'a');
  const eventsPathAbs = path.join(reportDirAbs, 'events.jsonl');
  const baselineEventCount = fs.existsSync(eventsPathAbs) ? loadEventsJsonl(eventsPathAbs).length : 0;

  const childArgs = buildDetachedChildArgv(launchArgs, runId, { resume: isResume });
  const preloadPath = resolveDetachedPreloadPath();
  const launchedAt = new Date().toISOString();
  let spawnError: string | undefined;
  let child: ReturnType<typeof spawn> | undefined;
  try {
    child = spawnIndependentWorker(__filename, childArgs, logFd, injectedDetachSpawn ?? undefined, preloadPath);
    child.once('error', error => { spawnError = error.message; });
    child.unref();
  } catch (error) {
    spawnError = (error as Error).message;
  } finally { fs.closeSync(logFd); }
  const childPid = child?.pid;

  const startup = await waitForDetachedStartup({
    projectRoot,
    reportDirRel,
    runId,
    baselineEventCount,
    childExitCode: () => child?.exitCode ?? null,
    childAlive: () => !!childPid && pidExists(childPid),
    childError: () => spawnError,
    ...(argv['adopt-session-transport'] && sourceManifest ? { adoptedExecution: () => {
      const run = isInitialDesignManifest(sourceManifest)
        ? resolveOriginalDeliveryExecution(projectRoot, sourceManifest) : { runDir: reportDirAbs };
      const lock = readLockRecord(path.join(run.runDir, RUN_LOCK_NAME));
      return lock?.pid === childPid && !!childPid && pidExists(childPid);
    } } : {}),
  });

  emitReceipt({
      detached: true,
      run_id: runId,
      feature,
      report_dir: reportDirRel,
      log: path.relative(projectRoot, logPathAbs).replace(/\\/g, '/'),
      pid: childPid ?? null,
      startup,
      started_at: launchedAt,
      wait_command: goalStatusWaitCommand(projectRoot, layout.frameworkRoot, feature, runId),
      wait_timeout_ms: DEFAULT_GOAL_WAIT_TIMEOUT_MS,
  });
  return startup.state === 'failed' ? 1 : 0;
}

/** Route an already-created original run through the same detached launcher as the public CLI. */
export async function launchGoalSessionDetach(args: string[]): Promise<Record<string, unknown>> {
  let receipt: Record<string, unknown> = {};
  const argv = parseGoalRuntimeArgs(args);
  const exitCode = await runDetachLauncher(argv, undefined, args, resolveRuntimeLayout({}, argv), undefined, value => { receipt = value; });
  return { type: 'goal_detach_result', ...receipt, exit_code: exitCode };
}

/** Resolve in the framework process; the detached child may start from a dependency-free consumer cwd. */
export function resolveDetachedPreloadPath(): string {
  return require.resolve('ts-node/register/transpile-only');
}

export interface GoalPhaseRuntimeLaunchOptions {
  /** Nonresident transport only; phase policy and progression remain in this runtime. */
  sessionHandoff?: { requestPath?: string; report?: SessionExecutionReport; onRequest: (request: IssuedSessionExecution) => void;
    onCompletedInitialDesign?: (view: InitialDesignDeliveryProjection, detail?: string) => void };
  /** Fault-injection seam for the run-internal revision cut; not a runtime mode. */
  onScopeRevision?: (boundary: 'applied') => void;
  /** Explicit argv for embedded callers; CLI callers omit it. */
  args?: readonly string[];
  /** Explicit layout keeps host bridges and fixture runs independent from process.cwd(). */
  layout?: RepoLayout;
  /** Owner identity changes fencing/handoff posture only; lifecycle policy remains shared. */
  ownerKind?: RunOwnerKind;
  /** Optional transport injection. The runtime remains the sole lifecycle owner. */
  executor?: GoalPhaseExecutor;
  /** The completion coordinator observes native facts and cancels this owner-bound invocation. */
  executionControls?: WorkUnitExecutionControls;
  /** Existing attended authorization contract, enforced by the runtime at phase boundaries. */
  authorization?: GoalExecutionAuthorization;
  /** Session owner lease duration; ignored for process owners. */
  leaseMs?: number;
  /** Maximum number of phase boundaries this invocation may start. */
  /**
   * 进程内有界等待。缺省上限 15 分钟、间隔 30 秒；嵌入调用方可缩短等待。
   * 带探针停机沿用共享真实探针，测试可替换。
   */
  conditionWait?: {
    maxWaitMs?: number;
    pollMs?: number;
    runProbe?: (probe: string, phase: string) => ConditionProbeResult;
  };
}

function withExecutionControls(options: GoalPhaseRuntimeLaunchOptions): GoalPhaseRuntimeLaunchOptions {
  if (options.executionControls?.cancel) return options;
  const controller = new AbortController();
  const external = options.executionControls;
  if (external?.signal?.aborted) controller.abort(external.signal.reason);
  else external?.signal?.addEventListener('abort', () => controller.abort(external.signal!.reason), { once: true });
  return { ...options, executionControls: { ...external, signal: controller.signal,
    cancel: reason => controller.abort(reason),
    onObservation: view => { external?.onObservation?.(view); progressHeartbeatHook?.(); },
  } };
}

/**
 * The single production phase lifecycle. Both attended and detached callers enter main();
 * only the supplied executor transport and fenced owner kind differ.
 */
function resolveRuntimeLayout(options: GoalPhaseRuntimeLaunchOptions, argv: minimist.ParsedArgs): RepoLayout {
  const detected = options.layout ?? injectedLayout ?? detectRepoLayout(__dirname);
  return { ...detected,
    projectRoot: argv['project-root'] ? path.resolve(String(argv['project-root'])) : detected.projectRoot,
    frameworkRoot: argv['framework-root'] ? path.resolve(String(argv['framework-root'])) : detected.frameworkRoot,
  };
}

/** Only the halt immediately caused by this session's successful design publication may relaunch. */
export function designRepairNeedsContinuation(events: readonly GoalRunEvent[], chain: readonly string[]): boolean {
  const records = events as ReadonlyArray<GoalRunEvent & { stage?: string; outcome?: string }>;
  const end = [...records].reverse().find(event => event.type === 'run_end');
  if (end?.status !== 'HALTED' || end.halt_reason !== 'execution_scope_unresolved') return false;
  const startAt = records.map(event => event.type).lastIndexOf('run_start');
  const repair = [...records].reverse().find(event => event.type === 'design_authority_repair' && event.stage === 'published');
  const halt = [...records].reverse().find(event => event.type === 'phase_halt');
  if (!repair || repair.outcome !== 'recovered' || !halt || halt.phase !== repair.phase
    || halt.halt_reason !== 'execution_scope_unresolved') return false;
  const repairAt = records.lastIndexOf(repair), haltAt = records.lastIndexOf(halt);
  return repairAt > startAt && haltAt > repairAt
    && !records.slice(repairAt + 1, haltAt).some(event => event.type === 'agent_invoke_start' && chain.includes(String(event.phase)));
}

export function parseGoalRuntimeArgs(args: readonly string[]): minimist.ParsedArgs {
  return minimist([...args], {
    string: [
      'feature', 'requirement', 'adapter', 'adapter-source', 'start', 'end', 'resume', 'manifest',
      'run-id', 'supersede', 'rebaseline-to', 'attach-created',
      'user-deadline-at',
      // Internal host-bridge inputs. They select transport/owner and explicit repo layout;
      // none of them grant policy authority or alter lifecycle adjudication.
      'runtime-executor', 'runtime-owner', 'project-root', 'framework-root', 'authorization-mode', 'through-phase',
      // plan f9c2e6b4 t4：多行/长需求的推荐入口（与 --requirement 互斥）。
      // fresh 读取内容并冻结进 manifest；resume 只认已冻结值，不重读源文件。
      'requirement-file', 'session-ref', 'external-source', 'design-intent',
      'completion-target', 'requested-phases', 'request-file', 'report-dir', 'target', 'test-target', 'allow-test-write', 'cases', 'test-plan',
      // plan a5f9c3e2 t3①：vision lineage 处置的**唯一输入入口**（continue|reset）。
      // 是 recovery intent 不是授权——旗标可被模型拼出，故不进 AuthorityFacts。
      // plan d7f3a9c4 t1：显式模型钉（仅 headless runner 链路；in-session attended
      // 由宿主会话自跑不适用）。
      'adapter-model', 'adapter-provider', 'adapter-reasoning', 'adapter-model-config', 'frontend-request-file', 'frontend-session-id', 'frontend-request-id', 'captured-model-pin',
      // plan ab072691 t1④：只读视觉 provider 的显式身份（**成对必填**）。
      // 与 --adapter-model 对仗但独立：那是 primary 执行身份，这是第二个「只看图」endpoint。
      // plan a2f7c9e4 §3.7：随 --resume 给的返修诊断材料（驱动方假设，非需求）；只进返修窗口提示词，
      // 不进 manifest、需求哈希或接续决策。
      'repair-notes',
    ],
    boolean: [
      'help', 'dry-run', 'force-resume', 'override-start', 'override-end', 'override-manifest',
      'override-adapter',
      'detach', 'detached-child', 'adopt-session-transport', 'force', 'foreground-ok',
      // plan 6fd6c8c1 §4.3.2：后台入口转换后的共同授权输入（非持久；不写 manifest）。
      'authorize-autonomy',
      'verify-built-candidate-with-install',
    ],
    alias: { f: 'feature', h: 'help' },
  });
}

/** Preserve the current process's explicit launch posture; continuation grants none. */
export function inheritRunProcessArgs(argv: Record<string, unknown>): string[] {
  return [...(argv['foreground-ok'] === true ? ['--foreground-ok'] : []), ...(argv['detached-child'] === true ? ['--detached-child'] : []),
    ...(argv['adopt-session-transport'] === true ? ['--adopt-session-transport'] : []),
    ...(typeof argv['authorization-mode'] === 'string' ? ['--authorization-mode', argv['authorization-mode']] : []),
    ...(typeof argv['through-phase'] === 'string' ? ['--through-phase', argv['through-phase']] : []),
    ...(argv['authorize-autonomy'] === true ? ['--authorize-autonomy'] : [])];
}

function resolveEntryAuthorization(options: GoalPhaseRuntimeLaunchOptions, argv: Record<string, unknown>) {
  const mode = argv['authorization-mode'];
  if (!options.authorization && argv['adopt-session-transport'] && (mode === 'manual' || mode === 'batch_authorized' || mode === 'goal_mode')) {
    return { mode, autonomyAuthorized: argv['authorize-autonomy'] === true,
      ...(typeof argv['through-phase'] === 'string' ? { through_phase: argv['through-phase'] } : {}) };
  }
  return options.authorization ?? (argv['authorize-autonomy'] === true ? { mode: 'goal_mode' as const, autonomyAuthorized: true } : undefined);
}


function latestAcceptedExecutionUnconsumed(events: GoalRunEvent[], issued: IssuedSessionExecution): boolean {
  const last = [...events].reverse().find(event => ['run_start', 'run_end', 'agent_invoke_end'].includes(event.type ?? ''));
  return last?.type === 'agent_invoke_end' && last.invoke_id === issued.request.invoke_id && last.handoff_report?.request_sha256 === issued.reference.sha256;
}

function isAcceptedContextOverflow(runDir: string, issued: IssuedSessionExecution, events: GoalRunEvent[]): boolean {
  const accepted = acceptedSessionReport(runDir, issued, events);
  const context = issued.request.context;
  const end = accepted?.event as (GoalRunEvent & Pick<GoalPhaseExecutorResult, 'nativeSessionRebuildReason'>) | undefined;
  if (!end || end.status !== 'failed' || !context.provider_session_id || end.provider_session_id !== context.provider_session_id
    || end.nativeSessionRebuildReason !== DSH_CONTEXT_WINDOW_REBUILD_REASON || invocationCompleted({ ...end, exitCode: end.exit_code })
    || end.timed_out || end.interrupted || hasConfirmedPhaseWriteViolation(events, issued.request.invoke_id)
    || hasSignedPhaseInputDrift(events, issued.request.invoke_id)) return false;
  const native = sessionToolEventsLogPath(runDir, issued);
  return !!native && providerSessionUnavailableReason(context.adapter, context.provider_session_id,
    fs.readFileSync(native, 'utf8'), '') === DSH_CONTEXT_WINDOW_REBUILD_REASON;
}

function liveFeatureLock(projectRoot: string, feature: string): LockRecord | null {
  const record = readLockRecord(featureFilePath(projectRoot, feature, path.join('goal-runs', FEATURE_LOCK_NAME)));
  return record && !isLockStale(record) ? record : null;
}

function recoverRuntimeGuardians(priorEvents: GoalRunEvent[], runId: string, forceResume: boolean, emit: (event: Record<string, unknown>) => void,
  stop: (reason: string, detail: string) => void, observeReclaimed?: (invokeId: string, phase: string) => void): number {
  const manifest = { run_id: runId };
  const goalEvents = { emit };
  const concludeStartupBlocker = stop;
      const reconcile = reconcileGuardianOwnership(priorEvents.filter(event => !event.work_unit_evidence_tool), defaultProcessProbe());
      if (reconcile.kind === 'legacy_run') {
        const msg =
          '[goal-runner] BLOCKER: 本 run 存在未闭合 agent invoke 记录但没有任何 Job 绑定事件\n'
          + '  （agent_process_bound）——旧版 run 的遗留进程无法按 guardian 身份契约接管。\n'
          + `  原因：${reconcile.reason}`;
        if (forceResume) {
          // P1-4 review：人工清理后以 --force-resume 显式确认（可审计指令）。
          goalEvents.emit({
            type: 'legacy_run_override',
            run_id: manifest.run_id,
            reason: 'operator acknowledged legacy run via --force-resume',
          });
          console.warn(
            `[goal-runner] ⚠ 旧版 run 经 --force-resume 显式确认放行（${reconcile.unclosedInvokes}`
            + ' 个未闭合 invoke 无 Job 绑定——请已按提示人工清理残留 CLI 进程）',
          );
        } else {
          console.error(`${msg}\n处置：人工核查进程树后清理残留 CLI 后代后，`
            + '以 --force-resume 显式确认（可审计）后 resume——不猜测、不自动回收、'
            + 'supervisor 不代其确认。');
          concludeStartupBlocker('legacy_run_requires_manual_cleanup', msg);
          return 1;
        }
      } else if (reconcile.kind === 'outcomes') {
        for (const item of reconcile.items) {
          if (item.kind === 'guardian_gone') {
            observeReclaimed?.(item.bound.invoke_id, item.bound.phase);
            goalEvents.emit({
              type: 'orphan_reclaimed',
              run_id: manifest.run_id,
              invoke_id: item.bound.invoke_id,
              pid: item.bound.pid,
              method: 'guardian_gone',
            });
            console.log(
              `[goal-runner] 接管对账：guardian(pid=${item.bound.pid}) 已不存在——`
              + '依唯一持柄契约判定 Job 已关闭，无需回收',
            );
          } else if (item.kind === 'guardian_alive_matching') {
            const pid = item.bound.pid;
            const killed = terminateGuardianProcessOnly(pid);
            if (!killed || !awaitGuardianGone(pid)) {
              const msg =
                `[goal-runner] BLOCKER: guardian(pid=${pid}) 身份严格匹配（token=` +
                `${item.bound.token}）但无法终止——拒绝续跑（真冲突，勿自动覆盖）。\n`
                + '  处置：人工核查该 guardian 终止失败原因（权限/句柄占用）后重试。';
              console.error(msg);
              concludeStartupBlocker('guardian_termination_failed', msg);
              return 1;
            }
            observeReclaimed?.(item.bound.invoke_id, item.bound.phase);
            goalEvents.emit({
              type: 'orphan_reclaimed',
              run_id: manifest.run_id,
              invoke_id: item.bound.invoke_id,
              pid,
              method: 'terminate_job_owner',
            });
            console.log(
              `[goal-runner] 接管对账：已终止匹配 guardian(pid=${pid})，Job 关闭团灭其全部后代`
              + '（孤儿已回收）',
            );
          } else {
            console.warn(`[goal-runner] ⚠ 接管对账：${item.reason}（不杀、不阻断）`);
          }
        }
      }
  return 0;
}

/** Capture the old work-unit author before the next invocation can change its returned bytes. */
export function observeReclaimedConstructionWrites(projectRoot: string, manifest: GoalRunManifest, events: GoalRunEvent[], invokeId: string,
  phase: string, emit: (event: Record<string, unknown>) => void): void {
  if ((!manifest.delivery_origin && !isInitialDesignManifest(manifest)) || phase !== CONSTRUCTION_AUTHOR
    || events.some(event => event.invoke_id === invokeId && (event.type === 'phase_write_violation'
      || event.type === 'phase_write_observed' && !('producer' in event) || event.type === 'agent_invoke_end'))) return;
  const runDir = path.resolve(projectRoot, manifest.report_dir);
  const recovered: Record<string, unknown>[] = [];
  try {
    const original = readExecutionRequestOriginal(runDir, invokeId, events);
    if (!original?.event.handoff_request) return;
    const { request } = original;
    const { context, pre_snapshot: pre, write_boundary: boundary, snapshot_options: options } = request;
    if (request.purpose && request.purpose !== CONSTRUCTION_AUTHOR
      || !pre || pre.failureReason || boundary?.executionRole !== 'author' || boundary.feature !== manifest.feature
      || context.phase !== phase || context.runId !== manifest.run_id || context.feature !== manifest.feature || context.owner.kind !== 'process'
      || path.relative(projectRoot, context.projectRoot) || path.relative(runDir, context.runDir)) return;
    const binding = readPhaseBinding(runDir, original, events);
    if (!binding || binding.failureReason) return;
    const post = capturePhaseInvocationSnapshot(boundary, options);
    const invocation = { projectRoot, phase, invokeId, events, owner: context.owner } as const;
    const windows = phaseWriteWindows(pre, binding, post, invocation);
    if (windows.kind !== 'checked' || post.failureReason) return;
    const disturbed = new Set(windows.beforeBinding.map(change => change.path));
    const links = new Set([...binding.entries, ...post.entries].filter(entry => entry.kind === 'symlink').map(entry => entry.path));
    const eligible = windows.returned.filter(change => !disturbed.has(change.path) && !links.has(change.path));
    const writes = classifyPhaseInvocationChanges(boundary, phase, eligible, invocation);
    const conflicts = invocationWriteConflicts(boundary, windows, options,
      readInvocationWritePaths(projectRoot, context.adapter, path.join(runDir, path.dirname(original.reference.path), 'agent-events.jsonl')),
      { ...invocation, snapshots: { pre, binding, post } });
    const snapshot = { phase, invoke_id: invokeId, pre_snapshot: pre.sha256, post_snapshot: post.sha256 };
    if (conflicts.length) recovered.push({ type: 'phase_write_violation', ...snapshot, violations: conflicts.map(write => ({
      path: write.path, how: write.how, window: write.window, owner: write.owner, roles: write.roles,
      violation: write.violation, authority_confirmed: write.authority_confirmed, pre_sha256: write.preSha256, post_sha256: write.postSha256,
    })) });
    const owned = writes.allowed.map(write => ({ path: write.path, how: write.how, owner: write.owner,
      pre_sha256: write.preSha256, post_sha256: write.postSha256, roles: write.roles }));
    if (owned.length) recovered.push({ type: 'phase_write_observed', ...snapshot,
      owned: conflicts.length ? [] : owned, observations: conflicts.length ? owned : [], observed_count: owned.length });
  } catch { /* Unknown request or snapshot evidence leaves the ordinary dependency comparison in charge. */ }
  for (const event of recovered) emit(event);
}

function rejectsResumeRequirementFile(argv: minimist.ParsedArgs): boolean {
  if (argv.resume && Object.prototype.hasOwnProperty.call(argv, 'requirement-file')) {
    console.error('[goal-runner] BLOCKER: --requirement-file 仅在 fresh run 生效——resume 只认 manifest ' +
      '中已冻结的 requirement。若确要换需求，请开新 run。');
    return true;
  }
  return false;
}

function rejectsContinuationRequestedPhases(argv: minimist.ParsedArgs): boolean {
  if (!(argv.resume || argv['attach-created']) || argv['requested-phases'] === undefined) return false;
  console.error('[goal-runner] BLOCKER: --requested-phases 仅用于新请求。续跑沿原请求的阶段授权，专项核验须单独发起。');
  return true;
}

/** Design evaluations signed into the issued author originals, oldest first; a new process starts from these (plan 0dad87e7 §3.1). */
export function issuedDesignEvaluations(runDir: string, records: readonly GoalRunEvent[], acceptanceKey: string, family: string): CompletionEvaluation[] {
  return records.filter(event => event.type === 'agent_invoke_start' && (event as { purpose?: string }).purpose === 'author' && event.invoke_id)
    .flatMap(event => { const value = executionRequestForInvoke(runDir, event.invoke_id!)?.request.context.workInput?.evaluation;
      return value?.acceptanceKey === acceptanceKey && value.checkFamilies?.includes(family) ? [value] : []; });
}

export class GoalPhaseRuntime {
  private readonly options: GoalPhaseRuntimeLaunchOptions;
  constructor(options: GoalPhaseRuntimeLaunchOptions = {}, private readonly deliveryParent?: InitialDesignGoalManifest) { this.options = withExecutionControls(options); }

  lastRunId?: string;
  private acceptedSessionInvokeId?: string;

  /** The coordinator decides whether work goes back; transport only refuses an expired grant or a live writer (plan 0dad87e7 §3.1). */
  prepareExecutionContext(context: WorkUnitExecutionContext): WorkUnitExecutionContext | GoalPhaseExecutorResult {
    if (context.user_deadline_at && Date.parse(context.user_deadline_at) <= Date.now() || this.options.executionControls?.signal?.aborted) {
      return { status: 'waiting', phase: context.phase, exitCode: 1, stdout: '', stderr: '', command: 'phase_execute_request', skipped: true,
        details: context.user_deadline_at && Date.parse(context.user_deadline_at) <= Date.now()
          ? '用户明示时限已到；保留成果，不登记或派发新调用，时限未重置。' : '当前请求已取消；保留成果，不登记或派发新调用。' };
    }
    const observed = observeWorkUnitProviderSession(context);
    if ('status' in observed) return observed;
    return createWorkUnitExecutionContext(context, observed);
  }

  async run(): Promise<number> {
    const options = this.options;
    const args = options.args ?? process.argv.slice(2);
    const argv = parseGoalRuntimeArgs(args);
    if (argv.help) {
      console.log(`Goal runner
  npx ts-node scripts/goal-runner.ts --feature <request-id> --requirement-file <project-relative-file> --adapter <adapter> --detach
  npx ts-node scripts/goal-runner.ts --feature <request-id> --resume <run-id> --detach
  Use --dry-run to show the proposed work. For attended execution use goal-mode-entry --prepare-run and --next.
  To verify an existing candidate, use --completion-target verification --requested-phases review[,ut,testing].
  For testing a fresh build, --verify-built-candidate-with-install requires explicit permission from the original request.
  Use --user-deadline-at <UTC-time> to set the request deadline.`);
      return 0;
    }
    if (rejectsResumeRequirementFile(argv) || rejectsContinuationRequestedPhases(argv)) return 2;
    if (verificationInstallSwitchPresent(args) && (!argv['verify-built-candidate-with-install'] || argv.resume
      || argv['attach-created'] || argv['completion-target'] !== 'verification')) {
      throw new Error('--verify-built-candidate-with-install 只用于首次明确授权的正式独立核验；续接不能变更原设备授权。');
    }
    if (guardNestedGoalRunner()) return 1;
    const attended = Boolean(options.executor || options.sessionHandoff);
    if ((argv['runtime-executor'] && argv['runtime-executor'] !== (attended ? 'attended' : 'detached'))
      || (argv['runtime-owner'] && argv['runtime-owner'] !== (attended ? 'session' : 'process'))
      || (argv['attach-created'] && argv.resume)) {
      throw new Error('[goal-runner] runtime owner, executor or attach/resume options are inconsistent');
    }
    const layout = resolveRuntimeLayout(options, argv);
    const { projectRoot, frameworkRoot } = layout;
    warnRetiredModelAlternatives(loadFrameworkLocalConfig(projectRoot));
    const priorRunId = argv.resume ?? argv['attach-created'];
    const launch = resolveRawRunInput(argv, projectRoot);
    const { feature } = launch;
    if (typeof priorRunId === 'string') {
      assertGoalDeliveryCliOptions(argv);
      const located = loadGoalRunManifestFromRun(projectRoot, priorRunId, { feature });
      const original = originalDeliveryForManifest(projectRoot, located) ?? located;
      if (!isInitialDesignManifest(original)) {
        assertSupportedGoalRunHistory(projectRoot, original);
        throw new Error('[goal-runner] 此运行没有新版的原始请求，请从原始来源新发起。');
      }
      if (argv['dry-run']) {
        console.log(JSON.stringify(projectInitialDesignDelivery({ projectRoot, frameworkRoot, manifest: original }), null, 2));
        return 0;
      }
      if (argv.detach && !argv['detached-child']) {
        return runDetachLauncher(argv, options.conditionWait?.runProbe, [...args], layout, options.executionControls);
      }
      if (argv['detached-child'] && argv['adopt-session-transport']) {
        const { adoptGoalSessionExecution } = await import('./goal-mode-entry');
        if (await adoptGoalSessionExecution({ projectRoot, frameworkRoot }, original) === 'waiting') return 3;
      }
      return this.runInitialDesign(original, projectRoot, frameworkRoot, argv);
    }
    const request = resolveDesignDeliveryRequest(argv, projectRoot);
    const phases = explicitRequestVerificationPhases({ projectRoot, frameworkRoot, ...request });
    if (request.verificationOnly && !phases.length) throw new Error('只核验现有对象须选明 review、ut 或 testing。');
    if (request.verifyBuiltCandidateWithInstall && !hasBuildInstallVerificationPhase(phases)) {
      throw new Error('--verify-built-candidate-with-install 要求 ut 或 testing 核验。');
    }
    if (phases.length && !request.verificationOnly) {
      if (argv['dry-run']) {
        console.log(JSON.stringify({ type: 'request_verification_preview', phases }));
        return 0;
      }
      return runGoalRequestVerification(projectRoot, frameworkRoot, argv, phases, request.deadline, options.executionControls?.signal);
    }
    assertGoalDeliveryCliOptions(argv);
    const existing = findInitialDesignRun({ projectRoot, feature, requirement: request.requirement });
    const supersede = normalizeSupersedeTargets(argv.supersede);
    if (existing && !supersede.length) assertOriginalDeliveryEndpoint(existing, request.verificationOnly ? phases : [],
      request.verifyBuiltCandidateWithInstall, request.unattended?.managed_execution_only);
    if (argv.detach && !argv['detached-child'] && !argv['dry-run']) {
      return runDetachLauncher(argv, options.conditionWait?.runProbe, [...args], layout, options.executionControls);
    }
    if (existing && !supersede.length && !argv['dry-run']) {
      return this.runInitialDesign(originalDeliveryForManifest(projectRoot, existing) ?? existing, projectRoot, frameworkRoot, argv);
    }
    const externalRequest = argv['dry-run'] ? undefined : await prepareDesignDeliverySource({ projectRoot, frameworkRoot, feature, ...request,
      signal: options.executionControls?.signal });
    if (externalRequest?.originRequest && !supersede.length) {
      const linked = readDesignGoalOrigin(projectRoot, externalRequest.originRequest).manifest;
      const original = originalDeliveryForManifest(projectRoot, linked) ?? linked;
      assertOriginalDeliveryEndpoint(original, request.verificationOnly ? phases : [], request.verifyBuiltCandidateWithInstall,
        request.unattended?.managed_execution_only);
      return this.runInitialDesign(original, projectRoot, frameworkRoot, argv);
    }
    const sourceWait = designSourceFrontDoorResult(projectRoot, externalRequest);
    if (sourceWait) {
      console.log(JSON.stringify(sourceWait, null, 2));
      return 0;
    }
    const prior = findInitialDesignRun({ projectRoot, feature });
    const next = designDeliveryNextStep({ projectRoot, frameworkRoot, feature, ...request, externalRequest });
    if (next?.type === 'direct_change') {
      console.log(JSON.stringify(next, null, 2));
      return 0;
    }
    if (!prior && !next) throw new Error('[goal-runner] 请从原始需求发起新版交付，或使用具名专项入口。');
    const requirement = request.requirement ?? externalRequest?.intake?.user.text ?? '';
    if (!requirement.trim()) throw new Error('[goal-runner] 请通过 --requirement-file 或 --requirement 提供原始需求。');
    const source = argv.manifest ? loadGoalManifestFile(String(argv.manifest), projectRoot) : prior ?? undefined;
    const { adapter, pin } = resolveDesignLaunchModel(argv, projectRoot, source);
    if (argv['dry-run']) {
      const adapter_model_pin = freezeModelPin(pin, projectRoot);
      console.log(JSON.stringify({ ...next, adapter, ...(adapter_model_pin ? { adapter_model_pin } : {}) }, null, 2));
      return 0;
    }
    const prepared = prepareInitialDesignRun({ projectRoot, frameworkRoot, feature, adapter, requirement,
      sessionRef: (next?.materials.session_ref ?? request.sessionRef?.trim()) || undefined,
      requirementSourceFiles: request.requirementSourceFiles, userDeadlineAt: externalRequest?.userDeadlineAt ?? request.deadline,
      ...(externalRequest?.intake ? { sourceRequestFile: path.relative(projectRoot, externalRequest.requestFile).replace(/\\/g, '/'),
        sessionRef: externalRequest.intake.session_ref } : {}),
      runId: launch.runId && (!supersede.includes(launch.runId) || argv['run-id'] !== undefined) ? launch.runId : undefined, supersede,
      startPhase: request.startPhase, endPhase: request.endPhase, requestedPhases: request.verificationOnly ? phases : request.requestedPhases,
      verifyBuiltCandidateWithInstall: request.verifyBuiltCandidateWithInstall,
      requestedResults: 'requestedResults' in request ? request.requestedResults : undefined,
      unattended: source?.unattended, adapterModelPin: pin,
      adapterSource: source?.adapter_provenance && (RUN_ADAPTER_PROVENANCES as readonly string[]).includes(source.adapter_provenance)
        ? source.adapter_provenance as RunAdapterProvenance : argv.adapter ? 'user_explicit' : 'entry_declared',
      dependencyPolicy: source?.dependency_policy, minimumAssurance: source?.minimum_assurance, preAuthorizedMutations: source?.pre_authorized_mutations,
    });
    return this.runInitialDesign(prepared.manifest, projectRoot, frameworkRoot, argv);
  }

  /** Initial P1/P2 work is a segment of this runtime, using its existing execution transports. */
  private async runInitialDesign(manifest: InitialDesignGoalManifest, projectRoot: string, frameworkRoot: string, argv: minimist.ParsedArgs): Promise<number> {
    projectRoot = fs.realpathSync(projectRoot);
    this.lastRunId = manifest.run_id;
    assertGoalRunAttachable(projectRoot, manifest);
    if (guardNestedGoalRunner()) return 1;
    const explicitSessionRef = typeof argv['session-ref'] === 'string' ? argv['session-ref'].trim() : undefined;
    const returnDelivered = () => {
      const delivered = readDeliveredInitialDesign({ projectRoot, frameworkRoot, manifest, sessionRef: explicitSessionRef });
      if (!delivered) return;
      this.options.sessionHandoff?.onCompletedInitialDesign?.(delivered.view, delivered.detail);
      if (delivered.detail) console.log(delivered.detail);
      for (const issue of delivered.view.issues) console.log(issue);
      runConcluded = true;
      return delivered.view.status === 'COMPLETED' ? 0 : 1;
    };
    const delivered = returnDelivered();
    if (delivered !== undefined) return delivered;
    assertExistingCompactRequestBlueprint(projectRoot, frameworkRoot, manifest);
    manifest = rebindTaskModel(manifest, launchModelPin(argv, manifest.adapter!, projectRoot, manifest.adapter_model_pin) ?? (argv.manifest ? loadGoalManifestFile(String(argv.manifest), projectRoot).adapter_model_pin : undefined), projectRoot, Boolean(argv['override-manifest']));
    const requestedDeadline = argv['user-deadline-at'] === undefined ? undefined : parseUserDeadlineAt(argv['user-deadline-at']);
    if (requestedDeadline !== undefined && requestedDeadline !== manifest.user_deadline_at && !argv['override-manifest']) {
      throw new Error('原请求截止不会因resume重置；明确调整原root截止须同时提供 --user-deadline-at 与 --override-manifest。');
    }
    const runDir = path.resolve(projectRoot, manifest.report_dir);
    const eventsPath = path.join(runDir, 'events.jsonl');
    const history = (): GoalRunEvent[] => loadEventsJsonlStrict(eventsPath).events;
    let completedProjection: InitialDesignDeliveryProjection | undefined;
    const appendDesignEvent = (event: Record<string, unknown>): void => {
      const line = JSON.stringify({ ...event, ts: new Date().toISOString(), run_id: manifest.run_id }) + '\n';
      fs.appendFileSync(eventsPath, line);
      eventLineRecorder?.(eventsPath, line);
      if (event.type === 'run_end') runConcluded = true;
    };
    const refreshDesignProgress = (currentCompletion?: WorkUnitCompletion, currentReadySet?: ChangeUnitReadySet): InitialDesignDeliveryProjection | undefined => {
      let snapshot: InitialDesignDeliveryProjection | undefined;
      try {
        snapshot = projectInitialDesignDelivery({ projectRoot, frameworkRoot, manifest, currentCompletion, currentReadySet });
        writeProgressSnapshotAtomic(projectRoot, manifest.report_dir, snapshot);
      }
      catch { /* A progress projection never replaces authoritative events or blocks recovery. */ }
      return snapshot;
    };
    const emit = (event: Record<string, unknown>, currentCompletion?: WorkUnitCompletion, currentReadySet?: ChangeUnitReadySet): InitialDesignDeliveryProjection | undefined => {
      appendDesignEvent(event);
      const snapshot = refreshDesignProgress(currentCompletion, currentReadySet);
      if (event.type === 'run_end') completedProjection = event.status === 'COMPLETED' && snapshot?.status === 'COMPLETED' ? snapshot : undefined;
      return snapshot;
    };
    if (enumerateCanonicalChangeUnits(projectRoot, manifest.feature).some(unit =>
      liveFeatureLock(projectRoot, deriveChangeUnitFeatureId(manifest.feature, String(unit.changeUnit.change_unit_id))))) {
      runConcluded = true;
      return 3;
    }
    setupSignalHandlers();
    const transport = this.options.sessionHandoff || this.options.executor ? 'session' : 'process';
    const lockPath = path.join(runDir, '.runner.lock');
    const lock = tryAcquireLock(lockPath, { run_id: manifest.run_id, run_mode: 'authoritative', report_dir: manifest.report_dir });
    if (!lock) return 3;
    try {
      const deliveredBeforeStart = returnDelivered();
      if (deliveredBeforeStart !== undefined) {
        releaseLock(lockPath, lock.ownerId);
        return deliveredBeforeStart;
      }
    } catch (error) {
      releaseLock(lockPath, lock.ownerId);
      throw error;
    }
    terminalEventCtx = { projectRoot, frameworkRoot, reportDir: manifest.report_dir, runId: manifest.run_id, feature: manifest.feature, chain: [], workflowChain: [] };
    runConcluded = false;
    const previousExecutionControls = activeExecutionControls;
    activeExecutionControls = this.options.executionControls;
    let token: RunFenceToken | undefined;
    let preserveOwner = false;
    const expectationCancellation = new AbortController();
    let expectationWork: Promise<DesignRepairInvokeOutcome | undefined> | undefined;
    const conclude = (reason: string, rawDetail: string, disposition?: Record<string, unknown>): number => {
      const failure = independentCallFailure(history(), manifest.adapter);
      const detail = failure ? `${rawDetail}\n第一手原因：${failure.summary}` : rawDetail;
      const snapshot = emit({ type: 'run_end', status: 'HALTED', halt_reason: reason, error: detail, halt_guidance: detail,
        ...runDispositionFields(decide({ incident: reason, phase: 'initial-design', detail }, NO_AUTHORITY,
          { orchestration: 'goal', owner_kind: transport, can_prompt_now: transport === 'session', invocation: argv.resume ? 'resume' : 'fresh' })), ...disposition });
      let report: unknown;
      try { report = snapshot ?? projectInitialDesignDelivery({ projectRoot, frameworkRoot, manifest }); }
      catch { report = { run_id: manifest.run_id, feature: manifest.feature, status: 'HALTED', halt_reason: reason, detail }; }
      writeInitialDesignGoalReport(projectRoot, runDir, report);
      return 1;
    };
    const repairStop = (result: UnattendedDesignRepairResult): number => {
      if (result.reason.startsWith('no_progress_guard:')) return conclude('no_progress_guard', result.reason);
      return conclude(result.outcome === 'containment_unresolved' ? 'agent_containment_unresolved'
        : result.outcome === 'violation' ? 'unauthorized_source_mutation'
        : result.outcome === 'waiting' ? 'executor_waiting'
        : 'execution_scope_unresolved', result.reason, result.outcome === 'waiting' ? { run_disposition: 'WAITING', run_wait_kind: 'external' } : undefined);
    };
    const continueRepair = (result: UnattendedDesignRepairResult, brief?: DesignRepairBriefLike): boolean => {
      if (result.outcome === 'violation' && result.changes.length) return history().some(event => event.type === 'phase_write_violation'
        && (event as Record<string, unknown>).pre_snapshot === result.preSnapshot && (event as Record<string, unknown>).post_snapshot === result.postSnapshot);
      if (result.outcome === 'published' && !result.recovered && result.step === 'reconcile') return true;
      if (result.outcome === 'published' && !result.recovered && result.step === 'probe') {
        const observed = readInitialDesignDelivery({ projectRoot, frameworkRoot, manifest });
        return !!observed.designRepair || !!brief?.childHalt && observed.progression?.action === 'resume_active'
          && observed.progression.activeRun?.runId === brief.childHalt.runId
          && observed.progression.activeRun?.featureId === brief.childHalt.feature;
      }
      if (result.outcome !== 'failed') return false;
      if (result.step === 'declined' && brief?.childHalt) return true;
      if (result.evaluation?.completed && result.evaluation.disposition.completionBlocking.some(problem => problem.action === 'repair')) return true;
      return latestProviderSessionCanRebuild(runDir, history());
    };
    const automaticDesignRepair = resolveTaskAutomationPolicy({ fullDelivery: true,
      autonomyAuthorized: resolveEntryAuthorization(this.options, argv)?.autonomyAuthorized }).automaticDesignRepair;
    const exposeRequest = (issued: IssuedSessionExecution): number => {
      preserveOwner = true; this.options.sessionHandoff?.onRequest(issued); runConcluded = true; return 3;
    };
    const rootAwaitsItsReport = (): boolean => {
      if (!token || transport !== 'session') return false;
      const owner = readRunControl(runDir, manifest.run_id)?.owner;
      if (owner?.state !== 'active' || owner.owner_id !== token.owner_id || owner.epoch !== token.epoch) return false;
      const issued = readSessionExecution(runDir);
      return !!issued && issued.request.context.owner.owner_id === token.owner_id && issued.request.context.owner.epoch === token.epoch
        && !acceptedSessionReport(runDir, issued);
    };
    const requestOptions = initialDesignRequestOptions(projectRoot, frameworkRoot, manifest);
    const publicationRequest = { ...requestOptions, deadline: manifest.user_deadline_at, signal: this.options.executionControls?.signal };
    const previousPublicationWait = asRecord(asRecord(resolveEffectiveRunEnd(history()))?.publication);
    const publicationReviewRestart = previousPublicationWait?.status === 'waiting' && typeof previousPublicationWait.feedback_invoke_id === 'string'
      ? previousPublicationWait.feedback_invoke_id : undefined;
    const requestFile = path.resolve(projectRoot, requestOptions.requestFile);
    try {
      if (explicitSessionRef) {
        const { readScopeUserControlSource, readAcceptedScopeUserControlSource } = require('./utils/execution-scope') as typeof import('./utils/execution-scope');
        const source = readScopeUserControlSource({ session_ref: explicitSessionRef, feature: manifest.feature, run_id: manifest.run_id }, { projectRoot, feature: manifest.feature, runId: manifest.run_id });
        const already = history().some(event => {
          const prior = (event as unknown as Record<string, unknown>).user_control;
          if (event.type !== 'run_start' || !prior) return false;
          const accepted = readAcceptedScopeUserControlSource(prior as never, { feature: manifest.feature, runId: manifest.run_id });
          return accepted?.session_ref === source.session_ref && accepted.user?.sha256 === source.user?.sha256;
        });
        const scopeControl = source.fixed || source.excluded.length || source.included.length;
        if (!already && (scopeControl || isRelatedUserContinuation(readInitialDesignSource(projectRoot, frameworkRoot, manifest)?.intake, source))) {
          emit({ type: 'run_start', session_started_at: new Date().toISOString(), manifest_identity_fields: computeManifestIdentityFields(manifest), phase_chain: [], user_control: source });
        }
      }
      const existingIntake = fs.existsSync(requestFile) && asRecord(JSON.parse(fs.readFileSync(requestFile, 'utf8')))?.intake_context;
      const hasIssuedExpectations = history().some(event => event.type === 'agent_invoke_start' && event.phase === REQUEST_EXPECTATIONS_PHASE);
      const initialSessionRef = !existingIntake && !hasIssuedExpectations ? explicitSessionRef : undefined;
      if (existingIntake || initialSessionRef || initialDesignVerificationOnly(manifest)) {
        const { prepareDesignRequest } = require('./utils/automatic-request') as typeof import('./utils/automatic-request');
        prepareDesignRequest({ ...requestOptions, ...(initialSessionRef ? { sessionRef: initialSessionRef } : {}) });
      }
      const supplied = this.options.sessionHandoff?.requestPath;
      const ownRequest = supplied && !path.relative(runDir, path.resolve(supplied)).startsWith('..') && !path.isAbsolute(path.relative(runDir, path.resolve(supplied)));
      const prelude = inspectSessionExecutionBeforeRuntime({ runDir, ...(ownRequest ? { requestPath: supplied, report: this.options.sessionHandoff?.report } : {}),
        forceTakeover: Boolean(argv['force-resume']) });
      let current = prelude.current;
      if (prelude.reusable) return exposeRequest(prelude.reusable);
      if (current && (argv['adopt-session-transport'] || isPublicationPhase(current.request.context.phase))
        && latestAcceptedExecutionUnconsumed(history(), current)) {
        this.acceptedSessionInvokeId = current.request.invoke_id;
      }
      if (current && !acceptedSessionReport(runDir, current) && argv['force-resume'] && !this.options.sessionHandoff?.report) {
        const currentControl = readRunControl(runDir, manifest.run_id);
        if (currentControl?.owner?.state === 'released' || currentControl?.owner?.state === 'orphaned_session') {
          const acquired = forceTakeoverRunOwner(runDir, manifest.run_id, currentControl.current_epoch,
            { kind: 'session', owner_id: randomUUID(), lease_ms: this.options.leaseMs ?? 60_000 });
          current = resignSessionExecution(runDir, current, acquired.token, emit);
          const resumed = inspectSessionExecutionBeforeRuntime({ runDir });
          if (resumed.reusable) return exposeRequest(resumed.reusable);
        }
      }
      if (current && !acceptedSessionReport(runDir, current)) {
        const reportsThisRequest = this.options.sessionHandoff?.requestPath && path.resolve(this.options.sessionHandoff.requestPath) === path.resolve(runDir, current.reference.path);
        resumeIssuedSessionOwner(runDir, current.request.context.owner);
        const accepted = acceptSessionExecution({ runDir, issued: current,
          report: reportsThisRequest && this.options.sessionHandoff?.report ? this.options.sessionHandoff.report : { status: 'failed', phase: current.request.context.phase, details: 'execution deadline expired' }, emit });
        if (!accepted.duplicate) this.acceptedSessionInvokeId = current.request.invoke_id;
        if (accepted.timedOut) releaseRunOwner(runDir, current.request.context.owner);
      }
      if (waitingForOtherHandoffOwner(runDir, manifest.run_id, transport)) { runConcluded = true; return 3; }
      const control = ensureRunControl(runDir, manifest.run_id);
      if (current && control.owner?.state === 'active' && current.request.context.owner.owner_id === control.owner.owner_id && current.request.context.owner.epoch === control.current_epoch) {
        token = current.request.context.owner;
      } else {
        const ownerInput: Parameters<typeof casAcquireRunOwner>[3] = {
          kind: transport, owner_id: randomUUID(), ...(transport === 'session' ? { lease_ms: this.options.leaseMs ?? 60_000 } : { pid: process.pid }),
        };
        const acquired = argv['force-resume']
          ? { ok: true as const, ...forceTakeoverRunOwner(runDir, manifest.run_id, control.current_epoch, ownerInput) }
          : casAcquireRunOwner(runDir, manifest.run_id, control.current_epoch, ownerInput);
        if (!acquired.ok) throw new Error('[initial-design] active owner or expired request requires the original owner recovery');
        token = acquired.token;
      }
      if (!acceptRuntimeHandoff(runDir, token, transport, emit)) { runConcluded = true; return 3; }
      const sessionStart = Date.now();
      if (requestedDeadline !== undefined) manifest.user_deadline_at = requestedDeadline;
      const baseline = resolveManifestIdentityBaseline(history());
      const currentFields = computeManifestIdentityFields(manifest);
      const changed = baseline ? diffManifestIdentityFields(baseline, currentFields) : [];
      if (changed.length) {
        const authorized = overrideAuthorizedIdentityFields({ 'override-manifest': Boolean(argv['override-manifest']),
          'override-start': Boolean(argv['override-start']), 'override-end': Boolean(argv['override-end']) });
        if (authorized !== 'all' && changed.some(field => !authorized.has(field))) return conclude('manifest_identity_drift', `原始请求身份漂移：${changed.join(', ')}`);
        writeGoalManifest(manifest, projectRoot);
        emit({ type: 'manifest_identity_rebase', to_fields: currentFields, changed_fields: changed, authorized_by: '--override-manifest' });
      }
      try { writeLivenessBeacon({ projectRoot, reportDir: manifest.report_dir, runId: manifest.run_id }); }
      catch { /* Same conservative liveness writer as normal runs; no synthetic process identity. */ }
      const previousEnd = resolveEffectiveRunEnd(history());
      let resumeDesignWork = explicitUserContinuation(Boolean(argv['force-resume']), history());
      let retryIndependentExpectations = resumeDesignWork;
      let previousDesignEvaluation: CompletionEvaluation | null = null;
      const designEvaluations: CompletionEvaluation[] = [];
      let processAuthorWait: { phase: string; detail: string } | undefined;
      let interruptedAuthor: { failure: string; work: ReturnType<typeof designWorkSnapshot>; repeated: boolean; detail: string } | undefined;
      const independentDesignPhase = (phase: unknown) => phase === REQUEST_EXPECTATIONS_PHASE || phase === DESIGN_COMPARISON_PHASE;
      const askIndependent = async (label: string, instruction: string, files: string[], extra: unknown[] = [],
        providerSessionId?: string, parallel = false, handback?: string, imageInputs?: DesignRepairInvocationGuard['imageInputs']) => {
        const events = history();
        const material = [instruction, ...extra, ...(handback ? [handback] : [])];
        const basis = stableStringify(material);
        const priorAttempts = [...events].reverse().filter(event => event.type === 'agent_invoke_start' && event.phase === label && event.invoke_id);
        // An earlier request cannot consume a renewed version after an intervening comparison.
        const attempted = (label === DESIGN_COMPARISON_PHASE ? priorAttempts.slice(0, 1) : priorAttempts).find(event => {
          if (!event.invoke_id) return false;
          const request = readExecutionRequestOriginal(runDir, event.invoke_id, events)?.request;
          return stableStringify(request?.context.workInput?.material.segments) === basis;
        });
        if (attempted) {
          const end = events.find(event => event.invoke_id === attempted.invoke_id
            && ['agent_invoke_end', 'agent_process_settled', 'agent_invoke_recovered', 'orphan_reclaimed'].includes(event.type ?? ''));
          if (!end || !resumeDesignWork || events.indexOf(end) >= events.map(event => event.type === 'run_start').lastIndexOf(true)) return;
        }
        assertFencedOwner(runDir, token!, label);
        const resolution = { projectRoot, executionRole: 'verifier' as const,
          immutableInputPaths: files, protectedRoots: parallel ? [] : fs.readdirSync(projectRoot).filter(name => name !== '.git') };
        const options = { ownedPrefixes: [manifest.report_dir], runtimeExcluded: [manifest.report_dir],
          ...(!parallel ? { wholeProject: true, strictRead: true } : {}),
          includeFiles: files.filter(file => isInsideProjectRoot(projectRoot, file)) };
        const pre = capturePhaseInvocationSnapshot(resolution, options);
        if (pre.failureReason) return;
        return this.invokeDesignOwner(manifest, projectRoot, frameworkRoot, token!, 'questioning', handback ? `${instruction}

${handback}` : instruction,
          { pre, resolution, options, imageInputs, material }, emit, resumeDesignWork, undefined, label, providerSessionId,
          parallel ? expectationCancellation.signal : undefined);
      };
      emit({ type: 'run_start', session_started_at: new Date(sessionStart).toISOString(), manifest_identity_fields: computeManifestIdentityFields(manifest), phase_chain: [] });
      const source = readInitialDesignSource(projectRoot, frameworkRoot, manifest);
      let external = source;
      if (source?.originGap || source?.publicationMaterialGap && publicationAcquisitionRequired(source)) {
        const existingControls = activeExecutionControls;
        activeExecutionControls = this.options.executionControls;
        try {
          external = await prepareDesignRequestWithSource({ ...requestOptions, deadline: manifest.user_deadline_at,
            signal: this.options.executionControls?.signal });
        } finally { activeExecutionControls = existingControls; }
      }
      const sourceWait = designSourceFrontDoorResult(projectRoot, external);
      if (sourceWait) return conclude('executor_waiting', sourceWait.reason, { run_disposition: 'WAITING',
        run_wait_kind: external?.originGap || external?.publicationMaterialGap ? 'external' : 'human' });
      assertExistingCompactRequestBlueprint(projectRoot, frameworkRoot, manifest, external);
      await prepareDesignPublication(publicationRequest);
      const publicationPlan = describeDesignPublication(publicationRequest);
      const designOnly = publicationPlan?.design_only === true;
      if (publicationPlan && !publicationPlan.bindings_ready) {
        console.log(`[initial-design] 本单出版等待所需绑定：${publicationPlan.reason}。设计仍按当前材料推进。续办：${publicationPlan.command}`);
      }
      if (publicationPlan) console.log('[initial-design] ' + publicationPlan.summary);
      if (transport === 'process' && process.platform === 'win32' && recoverRuntimeGuardians(history(), manifest.run_id,
        Boolean(argv['force-resume']), emit, conclude,
        (invokeId, phase) => observeReclaimedConstructionWrites(projectRoot, manifest, history(), invokeId, phase, emit))) return 1;
      const inheritedWriteEvents = readInitialDesignWriteEvents(projectRoot, manifest, []);
      const writeHistory = (events = history()) => [...inheritedWriteEvents, ...events];
      let extensionSelectionRetries = 0;
      currentDesignWork: for (;;) {
        const state = { blueprintPath: componentBlueprintPath(projectRoot, manifest.feature) };
        const prior = history();
        const latest = [...prior].reverse().find(event => event.type === 'agent_invoke_end' && !isPublicationPhase(event.phase) && !independentDesignPhase(event.phase));
        const latestPurpose = latest && 'purpose' in latest ? latest.purpose : undefined;
        const deadlineReached = manifest.user_deadline_at && Date.parse(manifest.user_deadline_at) <= Date.now();
        if (deadlineReached || this.options.executionControls?.signal?.aborted) return conclude('executor_waiting', deadlineReached
          ? '用户明示时限已到；成果与未完项保留，时限未重置。' : '当前请求已取消；成果与未完项保留。');
        if (!expectationWork && yieldRuntimeHandoff(runDir, token!, frameworkRoot, manifest.adapter ?? 'generic', emit)) {
          runConcluded = true;
          return 3;
        }
        const { conflicts, review } = resolveInitialDesignWriteRecovery(projectRoot, manifest, writeHistory(), { emit });
        // A work-unit author's confirmed write cannot give the design author a restoration window.
        const writeReview = [...conflicts].filter(([, conflict]) => !conflict.restorable || conflict.start?.phase === CONSTRUCTION_AUTHOR)
          .map(([file]) => file);
        if (writeReview.length) return conclude('unauthorized_source_mutation',
          `仍有受保护文件待有权责任方核对并恢复，已保留施工成果：${writeReview.join('、')}`);
        const restoration = new Map([...conflicts].filter(([, conflict]) => conflict.restorable).map(([file, conflict]) => [file, conflict.before]));
        const designEvents = history();
        const activeAttempt = [...designEvents].reverse().find(event => event.type === 'design_authority_repair'
          && 'stage' in event && event.stage === 'attempted' && 'handoff_context' in event
          && !designEvents.slice(designEvents.indexOf(event) + 1).some(later => later.type === 'design_authority_repair'
            && 'signature' in later && 'signature' in event && later.signature === event.signature && 'stage' in later
            && (later.stage === 'failed' && (later as Record<string, unknown>).failed_step !== 'no_progress_guard' || later.stage === 'published'
              && !('outcome' in later && later.outcome === 'unrecovered' && 'failed_step' in later && later.failed_step === 'reconcile'))));
        if (activeAttempt && 'handoff_context' in activeAttempt && 'signature' in activeAttempt
          && !restoration.size) {
          if (!automaticDesignRepair) return conclude('execution_scope_unresolved', '原设计事务仍未完成；需要恢复本请求已有的自动修复授权后继续，不扩大授权。');
          const original = readHandoffMaterial<{ baseline: string; cu?: string; brief: DesignRepairBriefLike }>(runDir, activeAttempt.handoff_context as import('./utils/session-execution-handoff').HandoffReference);
          const cu = original.cu ? asRecord(YAML.parse(Buffer.from(original.cu, 'base64').toString('utf8'))) : null;
          const blueprint = asRecord(YAML.parse(Buffer.from(original.baseline, 'base64').toString('utf8')));
          if (typeof blueprint?.blueprint_id !== 'string' || cu && (typeof cu.blueprint_id !== 'string' || typeof cu.change_unit_id !== 'string')) return conclude('framework_bug', '原设计事务缺少可恢复的真实设计身份。');
          const target = cu ? deriveChangeUnitFeatureId(String(cu.blueprint_id), String(cu.change_unit_id)) : blueprint.blueprint_id;
          const repaired = await this.repairInitialDesignOwner(manifest, projectRoot, frameworkRoot, token!, target, original.brief, emit, String(activeAttempt.signature), resumeDesignWork);
          resumeDesignWork = false;
          if (repaired.outcome === 'handoff') { preserveOwner = true; runConcluded = true; return 3; }
          if (repaired.outcome === 'published') {
            if (!repaired.recovered && !continueRepair(repaired, original.brief)) return repairStop(repaired);
            continue;
          }
          if (continueRepair(repaired, original.brief)) continue;
          return repairStop(repaired);
        }
        const handback = latest;
        let authoredBlueprint: Buffer | undefined;
        if (handback?.phase === 'initial-design-author' && handback.invoke_id
          && !hasConfirmedPhaseWriteViolation(designEvents, handback.invoke_id)) {
          const invocationDir = path.join(runDir, 'phases', handback.phase, handback.invoke_id);
          const beforeFile = path.join(invocationDir, 'blueprint-before.yaml');
          const outputFile = path.join(invocationDir, 'draft-output.yaml');
          if (fs.existsSync(beforeFile)) {
            const before = fs.readFileSync(beforeFile, 'utf8');
            const saved = handback.handoff_report ? readHandoffMaterial<{ draft_outputs?: Record<string, string> }>(runDir, handback.handoff_report) : undefined;
            const original = saved?.draft_outputs?.['initial-design-blueprint.yaml'];
            const output = original ? Buffer.from(original, 'base64').toString('utf8') : fs.existsSync(outputFile) ? fs.readFileSync(outputFile, 'utf8') : '';
            const issued = readExecutionRequestOriginal(runDir, handback.invoke_id, designEvents);
            const completed = issued && handbackInvocationCompleted(runDir, issued, handback, designEvents);
            const violation = validateInitialDesignInvocation('author', before, output);
            if (violation) return conclude('unauthorized_source_mutation', violation);
            if (completed && output) authoredBlueprint = Buffer.from(output);
            if (!restoration.size && !readInitialDesignRequest(projectRoot, frameworkRoot, manifest) && output && completed
              && fs.existsSync(state.blueprintPath) && fs.readFileSync(state.blueprintPath, 'utf8') === output) {
              prepareInitialDesignDraft({ projectRoot, blueprintId: manifest.feature,
                sourceRefs: external?.sourceRefs ?? (manifest.requirement_source_files?.length ? manifest.requirement_source_files
                  : [path.relative(projectRoot, path.join(runDir, 'manifest.json')).split(path.sep).join('/') + '#requirement']),
                requestSourceItems: external?.currentScopeItems, replacedSourceItems: external?.replacedSourceItems,
                observedAt: new Date(sessionStart).toISOString(), beforeBlueprint: before });
            }
          }
        }
        const received = current && current.request.invoke_id === this.acceptedSessionInvokeId ? acceptedSessionReport(runDir, current) : undefined;
        const acceptedWaitingDetail = received && !isPublicationPhase(current?.request.context.phase) && !independentDesignPhase(current?.request.context.phase) && invocationWaitingDetail(received.report);
        const authorWaiting = acceptedWaitingDetail && latestPurpose === 'author' && latest?.phase
          ? { phase: latest.phase, detail: acceptedWaitingDetail } : processAuthorWait;
        processAuthorWait = undefined;
        if (acceptedWaitingDetail && !authorWaiting && !readInitialDesignRequest(projectRoot, frameworkRoot, manifest)) return conclude('execution_scope_unresolved', acceptedWaitingDetail);
        const requestContext = readInitialDesignRequest(projectRoot, frameworkRoot, manifest);
        let requestPreparationIssue: string | undefined;
        if (requestContext?.frame === 'small' && fs.existsSync(state.blueprintPath) && !requestContext.prepared.originGap) {
          const { prepareCanonicalBlueprintSource } = require('./check-component-blueprint') as typeof import('./check-component-blueprint');
          const { createDesignPreparationWrite } = require('./utils/automatic-request') as typeof import('./utils/automatic-request');
          const transaction = createDesignPreparationWrite();
          try {
            prepareCanonicalBlueprintSource(projectRoot, manifest.feature, { requestIntake: requestContext.prepared.intake,
              requestSourceItems: requestContext.prepared.currentScopeItems, requestExternalSource: !!requestContext.prepared.externalSource,
              replacedSourceItems: requestContext.prepared.replacedSourceItems }, { requestFile: requestContext.prepared.requestFile, write: transaction.write });
            const draft = YAML.parse(fs.readFileSync(state.blueprintPath, 'utf8'));
            if (asRecord(draft.review_summary)?.admission) { delete draft.review_summary.admission; transaction.write(state.blueprintPath, YAML.stringify(draft)); }
            transaction.commit();
          } catch (error) {
            if (error instanceof CompactBlueprintOwnershipConflict) throw error;
            requestPreparationIssue = `原请求来源准备尚未完成：${String(error)}`;
          } finally { transaction.rollback(); }
        }
        let observed = readInitialDesignDelivery({ projectRoot, frameworkRoot, manifest });
        if (expectationWork) {
          const result = await expectationWork;
          expectationWork = undefined;
          if (result?.containmentUnresolved) return conclude('agent_containment_unresolved', result.detail);
          if (yieldRuntimeHandoff(runDir, token!, frameworkRoot, manifest.adapter ?? 'generic', emit)) { runConcluded = true; return 3; }
          if (result?.ok && result.invokeId && independentExpectationProblems(projectRoot, manifest)?.invokeId === result.invokeId) {
            retryIndependentExpectations = false;
            continue currentDesignWork;
          }
        } else if (!restoration.size && requestContext?.frame !== 'trivial' && !readIndependentRequestExpectations(projectRoot, manifest)) {
          let sources: ReturnType<typeof independentRequestSources> | undefined;
          try { sources = independentRequestSources(projectRoot, manifest); } catch { /* Design can use available source facts. */ }
          if (sources?.length) {
            const files = requestSourceFiles(projectRoot, sources);
            // Compare the actual readback gap before asking the same independent party again.
            const rejected = retryIndependentExpectations ? undefined : independentExpectationProblems(projectRoot, manifest);
            if (rejected?.repeated) return conclude('executor_waiting', `独立预期重交后仍有相同缺口：${rejected.problems.join('；')}`);
            const parallel = !rejected && transport === 'process' && observed.kind === 'author' && !observed.designRepair
              && supportsNativeReadonlyInvocation(manifest.adapter) && !loadFrameworkLocalConfig(projectRoot)?.independent_verifier
              && !prior.some(event => event.type === 'agent_invoke_start' && event.phase === REQUEST_EXPECTATIONS_PHASE);
            const userSources = continuationSourceBindings(sources);
            const managedDsh = manifest.adapter === 'deepseek-harness'
              && workUnitExecutionInputs(manifest, undefined, projectRoot).authority?.managed_execution_only;
            const retryOriginal = rejected && path.join(runDir, 'phases', REQUEST_EXPECTATIONS_PHASE, rejected.invokeId,
              managedDsh ? 'design-result.json' : 'agent-events.jsonl');
            const work = askIndependent(REQUEST_EXPECTATIONS_PHASE, independentExpectationsInstruction(sources), files,
              userSources.length ? [{ user_sources: userSources }] : [], rejected?.providerSessionId, parallel,
              rejected && `上次交回不能读回：${rejected.problems.join('；')}。可见交回 ${retryOriginal}${managedDsh ? '#/outcome/output' : ''}。请在本会话重交完整 JSON，source_ref 使用上方给定的来源。`, requestImageInputs(sources));
            // A failed independent call is visible the moment it returns; parallel design work keeps going.
            if (parallel) expectationWork = work.then(result => {
              const failure = result && !result.ok ? independentCallFailure(history(), manifest.adapter) : undefined;
              if (failure) console.error(`[initial-design] ${failure.summary}`);
              return result;
            }, error => {
              console.error(`[initial-design] 独立预期调用未能交回：${(error as Error).message}`);
              return undefined;
            });
            else {
              const result = await work;
              if (result?.handoff) { preserveOwner = true; runConcluded = true; return 3; }
              if (result?.containmentUnresolved) return conclude('agent_containment_unresolved', result.detail);
              if (result?.ok && result.invokeId && independentExpectationProblems(projectRoot, manifest)?.invokeId === result.invokeId) {
                retryIndependentExpectations = false;
                continue currentDesignWork;
              }
            }
          }
        }
        if (requestPreparationIssue && observed.request) {
          const feedback: InitialDesignObservation = { ...observed, kind: 'author',
            request: { ...observed.request, implementation: false },
            issues: [...new Set([...observed.issues, requestPreparationIssue])] };
          observed = { ...feedback, disposition: readInitialDesignCompletionDisposition({ projectRoot, frameworkRoot, manifest, observation: feedback }) };
        }

        if (restoration.size) observed = { ...observed, kind: 'author', progression: undefined, designRepair: undefined,
          issues: [...observed.issues, buildPhaseWriteRecoveryContextBlock({ sourcePhase: 'initial-design-author', targetPhase: 'initial-design-author', files: [...restoration.keys()], preimages: Object.fromEntries(restoration) })] };
        if (!restoration.size && observed.progression?.action === 'blocked') {
          const units = enumerateCanonicalChangeUnits(projectRoot, manifest.feature);
          for (const unit of units) {
            const feature = deriveChangeUnitFeatureId(manifest.feature, String(unit.changeUnit.change_unit_id));
            const diagnosis = diagnoseDesignAuthority(projectRoot, frameworkRoot, feature, 'plan');
            const findings = [...diagnosis.findings];
            const currentUnit = observed.progression?.action === 'blocked' ? observed.progression.readySet.units.find(item =>
              item.changeUnit.change_unit_id === unit.changeUnit.change_unit_id && item.completion.state !== 'VALID') : undefined;
            if (currentUnit) {
              const declarations = currentUnit.changeUnit.blockers.filter(blocker => blocker.gate === 'design'
                && blocker.owner === 'component-design' && blocker.observation === 'machine');
              const active = deriveChangeUnitBlockers({ ...currentUnit.changeUnit, blockers: declarations }, { projectRoot }).filter(item => item.active);
              if (active.length) {
                const published = loadCanonicalBlueprint(projectRoot, manifest.feature);
                for (const observation of active) {
                  const declaration = declarations.find(item => item.blocker_id === observation.blockerId)!;
                  const blockerCode = `${feature}:${declaration.blocker_id}`;
                  const retained = [...history()].reverse().find(event => event.type === 'design_authority_repair'
                    && 'stage' in event && event.stage === 'published' && 'new_revision' in event && event.new_revision === published.blueprint.revision
                    && 'checks' in event && Array.isArray(event.checks) && event.checks.some(check => {
                      const row = asRecord(check);
                      return row?.check === 'plan:cu:design-basis' && Array.isArray(row.codes) && row.codes.includes(blockerCode);
                    }));
                  if (retained) {
                    const reason = `设计方已在rev${String(published.blueprint.revision)}核实并保留此声明：${declaration.blocker_id}；仍按真实probe/解除条件等待，不重复派修。`;
                    if (!observed.progression!.reasons.includes(reason)) observed.progression!.reasons.push(reason);
                    continue;
                  }
                  findings.push({ class: 'B2', check: 'plan:cu:design-basis', codes: [blockerCode],
                    artifacts: [path.relative(projectRoot, unit.canonicalPath).replace(/\\/g, '/'), path.relative(projectRoot, published.canonicalPath).replace(/\\/g, '/')],
                    basis: `当前已发布蓝图revision=${String(published.blueprint.revision)}、artifact_sha256=${published.artifactSha256}；canonical CU revision=${String(unit.changeUnit.revision)}。\n当前authority诊断（空finding不代表此设计声明已解除）：${JSON.stringify(diagnosis)}\n原设计声明及真实probe观察：${JSON.stringify({ declaration, observation })}`,
                    needs: ['由当前CU设计owner依据当前已发布设计、原声明source_refs和unlock_condition核实是否已满足；过时声明仅在候选中有据修正或移除，经独立质询、原consumer与readiness重新判定。不得伪造探针成功、写active/resolved或删除仍真实的限制；外部、人工、设备、execution及其它owner条件不授清理权，无法在原授权内满足时如实等待。'],
                  });
                }
              }
            }
            if (!findings.length) continue;
            if (!automaticDesignRepair) return conclude('execution_scope_unresolved', `设计责任在${feature}；需恢复原请求的自动设计修复授权。${findings.map(item => item.basis).join('\n')}`);
            const brief: DesignRepairBriefLike = { class: findings.some(item => item.class === 'B2') ? 'B2' : 'B1', items: findings };
            const repaired = await this.repairInitialDesignOwner(manifest, projectRoot, frameworkRoot, token!, feature, brief, emit, undefined, resumeDesignWork);
            resumeDesignWork = false;
            if (repaired.outcome === 'handoff') { preserveOwner = true; runConcluded = true; return 3; }
            if (repaired.outcome !== 'published') {
              if (continueRepair(repaired)) continue currentDesignWork;
              return repairStop(repaired);
            }
            if (!repaired.recovered && !continueRepair(repaired)) return repairStop(repaired);
            observed = readInitialDesignDelivery({ projectRoot, frameworkRoot, manifest });
            break;
          }
        }
        if (!designOnly && !observed.request && !observed.candidateRejection && (observed.kind === 'decompose' || observed.kind === 'construction') && fs.existsSync(observed.candidatesPath)) {
          try {
            const bytes = readPhaseRecoveryFile(projectRoot, observed.candidatesPath).bytes;
            if (!bytes) continue;
            const decoded: unknown = JSON.parse(bytes.toString('utf8'));
            if (!Array.isArray(decoded)) throw new Error('候选文件须为 ChangeUnitCandidate[]。');
            let candidates = decoded as ChangeUnitCandidateInput[];
            // A request with one result keeps its original execution identity.
            if (candidates.length < 2 && !enumerateCanonicalChangeUnits(projectRoot, manifest.feature).length) {
              if (fs.readFileSync(observed.candidatesPath).equals(bytes)) fs.unlinkSync(observed.candidatesPath);
              continue;
            }
            const accepted = candidates.length > 0 && candidates.every(candidate => matchesAcceptedChangeUnitCandidate(projectRoot, candidate));
            if (!accepted) {
              const currentBlueprint = loadCanonicalBlueprint(projectRoot, manifest.feature);
              if (authoredBlueprint && candidates.some(candidate => candidate.artifact?.component_blueprint_ref?.artifact_sha256 !== currentBlueprint.artifactSha256)) {
                candidates = rebindQuestionedChangeUnitCandidates(authoredBlueprint, currentBlueprint, candidates);
              }
              const published = acceptChangeUnitDecomposition(projectRoot, manifest.feature, candidates);
              console.log('[initial-design] CU accepted ' + JSON.stringify({
                ts: new Date().toISOString(), run_id: manifest.run_id, blueprint_id: manifest.feature,
                change_units: published.accepted.map(unit => ({ change_unit_id: unit.changeUnit.change_unit_id,
                  revision: unit.changeUnit.revision, artifact_sha256: unit.artifactSha256 })),
              }));
            }
            try {
              if (fs.readFileSync(observed.candidatesPath).equals(bytes)) fs.unlinkSync(observed.candidatesPath);
            } catch { /* Accepted canonical facts are authoritative; cleanup is advisory. */ }
            if (!accepted) continue;
          } catch (error) {
            const feedback = initialDesignCandidateRejection(observed, error, manifest.feature);
            observed = { ...feedback, disposition: readInitialDesignCompletionDisposition({ projectRoot, frameworkRoot, manifest, observation: feedback }) };
          }
        }
        let designComparisonReturned = false;
        let comparisonForFeedback: ReturnType<typeof readIndependentDesignComparison>;
        if (!restoration.size && (observed.kind === 'decompose' || observed.kind === 'construction') && observed.request?.frame !== 'trivial'
          && !initialDesignVerificationOnly(manifest)) {
          if (!fs.existsSync(requestFile)) {
            const { prepareDesignRequest } = require('./utils/automatic-request') as typeof import('./utils/automatic-request');
            prepareDesignRequest(requestOptions);
            observed = readInitialDesignDelivery({ projectRoot, frameworkRoot, manifest });
          }
          const previousAuthor = observed.kind === 'construction' && observed.request && [...history()].reverse().find(event =>
            event.type === 'agent_invoke_start' && (event.phase === 'initial-design-author'
              || event.phase === CONSTRUCTION_AUTHOR || event.phase === CONSTRUCTION_VERIFIER));
          const activeComparison = observed.progression?.activeRun ? readIndependentDesignComparison(projectRoot, manifest) : undefined;
          const resumedComparison = activeComparison?.knowledgeCurrent === false ? activeComparison
            : previousAuthor && previousAuthor.phase !== 'initial-design-author'
              ? activeComparison ?? readIndependentDesignComparison(projectRoot, manifest) : undefined;
          // The original occupied CU first receives its in-flight return. Its own knowledge is checked at that role's
          // ordinary readback; the root renews its design comparison before the next unoccupied decision/closure.
          const deferKnowledgeRecheck = !!observed.progression?.activeRun && !!resumedComparison && !resumedComparison.pendingUserSources?.length;
          const review = resumedComparison && (resumedComparison.knowledgeCurrent !== false || deferKnowledgeRecheck) && !resumedComparison.pendingUserSources?.length
            ? undefined : materializeBlueprintReview(projectRoot, manifest.feature, {}, { requireTrustedSources: true });
          if (review?.status === 'failed') {
            const detail = `重建八章稿 ${review.path} 失败：${review.reason}。请核对用于生成的原始材料与蓝图，修正可改的设计内容后交回。`;
            const records = history();
            const last = [...records].reverse().find(event => event.type === 'agent_invoke_end' && event.phase === 'initial-design-author' && event.invoke_id);
            const issued = last?.invoke_id && readExecutionRequestOriginal(runDir, last.invoke_id, records);
            if (last && issued && !resumeDesignWork && issued.request.context.instruction?.includes(detail)
              && handbackInvocationCompleted(runDir, issued, last, records)) return conclude('executor_waiting', detail);
            observed = { ...observed, kind: 'author', issues: [...observed.issues, detail],
              request: observed.request && { ...observed.request, implementation: false } };
          } else if (observed.request?.frame === 'small') bindDesignRequestBlueprint({ projectRoot, frameworkRoot,
            requestFile: path.relative(projectRoot, observed.request.prepared.requestFile).split(path.sep).join('/'), blueprintId: manifest.feature });
          const priorComparison = review?.status === 'failed' ? undefined
            : review ? readIndependentDesignComparison(projectRoot, manifest) : resumedComparison;
          if (review?.status !== 'failed' && (!priorComparison || priorComparison.knowledgeCurrent === false && !deferKnowledgeRecheck || priorComparison.pendingUserSources?.length)) {
            const expectations = readIndependentRequestExpectations(projectRoot, manifest);
            const comparison = expectations && independentComparisonMaterial(projectRoot, manifest, expectations, priorComparison?.corrections, frameworkRoot);
            if (comparison && expectations) {
              const files = requestSourceFiles(projectRoot, expectations.sources);
              const rejected = priorComparison?.correctionProblems;
              const handback = [
                ...(priorComparison?.knowledgeCurrent === false ? ['工程知识或正式设计修复的当前依据已变化，请按原始用户来源及这次签发的实际原件重核设计。明确复核此前受影响的实际差距及关闭条件，保留已经有据的用户订正。',
                  ...priorComparison.findings.map(item => `独立预期 ${item.expectation} · ${item.design_ref} · ${item.difference} · ${item.close_condition}`)] : []),
                ...(rejected?.length ? ['上次裁决订正未采信。请按具体原因重交受影响编号的订正，保留其它已有效结论。', ...rejected] : []),
                ...priorComparison?.findingProblems ?? [],
                ...unresolvedDesignCorrectionFeedback(priorComparison?.imageCorrectionProblems, priorComparison?.findings),
              ].join('\n') || undefined;
              const result = await askIndependent(DESIGN_COMPARISON_PHASE, comparison.instruction,
                [comparison.blueprint.canonicalPath, comparison.review.path, ...files,
                  ...extensionVerifierKnowledgeFiles(comparison.knowledge).map(file => path.resolve(projectRoot, file))],
                [comparison.basis, { extension_verifier_knowledge: comparison.knowledge }],
                priorComparison?.providerSessionId ?? expectations.providerSessionId, false, handback, requestImageInputs(expectations.sources));
              if (result?.handoff) { preserveOwner = true; runConcluded = true; return 3; }
              if (result?.containmentUnresolved) return conclude('agent_containment_unresolved', result.detail);
              if (result?.extensionSelectionChanged) continue currentDesignWork;
              designComparisonReturned = result?.ok === true;
            }
          }
          comparisonForFeedback = designComparisonReturned ? readIndependentDesignComparison(projectRoot, manifest) : priorComparison;
          for (const problem of comparisonForFeedback?.findingProblems ?? []) console.warn(`[initial-design] ${problem}`);
          if (!deferKnowledgeRecheck && observed.kind !== 'author' && (comparisonForFeedback?.knowledgeCurrent === false
            || !comparisonForFeedback && initialDesignComparisonKnowledgePending(projectRoot, frameworkRoot, manifest))) {
            if (designComparisonReturned) continue currentDesignWork;
            return conclude('executor_waiting', '当前工程知识依据尚未取得有效的独立设计对照。');
          }
        }
        if ((observed.kind === 'decompose' || observed.kind === 'construction') && !restoration.size) {
          const comparison = comparisonForFeedback ?? (designOnly ? readIndependentDesignComparison(projectRoot, manifest) : undefined);
          if (designOnly && comparison?.pendingUserSources?.length) {
            // A synchronous return can leave a new reason. Try that material before the existing issuance check stops an unchanged retry.
            if (designComparisonReturned) continue currentDesignWork;
            return conclude('executor_waiting', comparison.correctionProblems?.join('\n')
              || `独立设计对照尚缺原请求用户补充的判断：${comparison.pendingUserSources.join('、')}`);
          }
          if (comparison && comparison.knowledgeCurrent !== false && (designOnly && comparison.findings.length
            || !observed.progression?.activeRun && comparison.knowledgeFindings?.length)) {
            const delivered = initialDesignComparisonFeedbackDelivered(projectRoot, manifest, comparison, history());
            if (!delivered) observed = { ...observed, kind: 'author',
              request: observed.request && { ...observed.request, implementation: false },
              issues: [...observed.issues, '请处理本单独立对照发现或随原件交回有据异议。'] };
          }
        }
        const archiveMayWait = publicationPlan?.construction_independent_of_publication === true && !publicationPlan.construction_waits_for_approval;
        // The native return is recorded immediately, but Story readiness is decided only after the coordinator persists its handback.
        const publicationEmit = (event: Record<string, unknown>) => {
          if (isPublicationPhase(event.phase) && (event.type === 'agent_invoke_end' || event.type === 'agent_process_settled')) appendDesignEvent(event);
          else emit(event);
        };
        const publicationExecutor = (label: typeof DESIGN_PUBLICATION_AUTHOR | typeof DESIGN_PUBLICATION_VERIFIER, signal: AbortSignal): PublicationExecutor => async (instruction, guard) => {
          const events = history();
          const independent = label === DESIGN_PUBLICATION_VERIFIER;
          const last = [...events].reverse().find(event => event.type === 'agent_invoke_end' && event.phase === label);
          const written = last?.invoke_id && readExecutionRequestOriginal(runDir, last.invoke_id, events);
          const previousContext = written ? written.request.context : undefined;
          const resumed = guard.resumeInvocationId ? events.find(event => event.type === 'agent_invoke_end' && event.phase === label && event.invoke_id === guard.resumeInvocationId) : last;
          const resumedContext = resumed?.invoke_id && readExecutionRequestOriginal(runDir, resumed.invoke_id, events)?.request.context;
          const resumedSession = resumedContext && resumed && (managedDshPreflightDetail(resumed)
            ? managedDshPreflightSession(resumedContext, resumed, events) : resumed.provider_session_id);
          const previousProviderSession = resumedContext && resumedSession && resumedContext.phase === label
            && resumedContext.runId === manifest.run_id && resumedContext.feature === manifest.feature
            && (independent || resumedContext.adapter === manifest.adapter && resumedContext.adapterModel === adapterModelBinding(manifest.adapter_model_pin))
            && !providerSessionRebuildReason(resumedContext.adapter, { previousAuthorization: resumedContext.authority,
              authorization: workUnitExecutionInputs(manifest, independent ? 'questioning' : 'author', projectRoot, resumedContext).authority })
            && !(resumed as Record<string, unknown>).model_binding_mismatch
            && !isRecoverableProviderSessionReason((resumed as Record<string, unknown>).nativeSessionRebuildReason)
            && !publicationRoleSessionConflict(events, label, resumedSession)
            ? resumedSession : undefined;
          const withReport = (outcome: DesignRepairInvokeOutcome) => {
            if (!outcome.invokeId) return outcome;
            const records = history();
            const returned = [...records].reverse().find(event => event.type === 'agent_invoke_end' && event.phase === label && event.invoke_id === outcome.invokeId);
            const report = returned?.handoff_report?.path ?? `phases/${label}/${outcome.invokeId}/design-result.json`;
            const absolute = path.resolve(runDir, report);
            const providerSessionId = returned?.provider_session_id;
            const roleConflict = publicationRoleSessionConflict(records, label, providerSessionId);
            return { ...outcome, ...(roleConflict ? { ok: false, detail: independent ? '独立 Story 审读实际使用了原作者会话，不能采信。'
              : 'Story 作者实际使用了独立审读会话，不能采信。' } : {}),
              ...(fs.existsSync(absolute) ? { reportRef: path.relative(projectRoot, absolute).replace(/\\/g, '/') } : {}), providerSessionId };
          };
          if (written && last && handbackInvocationCompleted(runDir, written, last, events)
            && (!independent || verifiedReadonlyReturn(runDir, written, last, events))
            && previousContext?.workInput?.material.segments[0] === instruction && publicationInvocationMatches(written.request, guard)) {
            const resultFile = path.join(runDir, path.dirname(written.reference.path), 'design-result.json');
            const outcome = independent ? readIndependentProcessOutcome(runDir, written, last)
              : fs.existsSync(resultFile) ? (JSON.parse(fs.readFileSync(resultFile, 'utf8')) as { outcome: DesignRepairInvokeOutcome }).outcome : undefined;
            const returned = outcome && withReport(outcome);
            if (returned && reusablePublicationHandback(returned, guard)) return returned;
          }
          const outcome = await this.invokeDesignOwner(manifest, projectRoot, frameworkRoot, token!, independent ? 'questioning' : 'author',
            instruction, guard, publicationEmit, true, current?.request.context.phase === label ? this.acceptedSessionInvokeId : undefined, label, previousProviderSession, signal);
          return withReport(outcome);
        };
        const runPublication = async (stage: 'construction' | 'closeout' | 'direct'): Promise<number | DesignPublicationResult | undefined> => {
          assertFencedOwner(runDir, token!, 'design_publication');
            const cancellation = new AbortController();
            const signal = publicationRequest.signal ? AbortSignal.any([publicationRequest.signal, cancellation.signal]) : cancellation.signal;
            const reviewCapability = () => {
              const events = history();
              const end = [...events].reverse().find(event => event.type === 'agent_invoke_end' && event.phase === DESIGN_PUBLICATION_VERIFIER);
              const reader = end?.invoke_id ? readExecutionRequestOriginal(runDir, end.invoke_id, events)?.request.context : undefined;
              return reader && storyReviewCapability(reader.adapter, reader.adapterModel);
            };
           const work = deliverDesignPublication({ ...publicationRequest, signal, reviewRestart: publicationReviewRestart, reviewCapability }, stage,
              publicationExecutor(DESIGN_PUBLICATION_AUTHOR, signal), runDir, publicationExecutor(DESIGN_PUBLICATION_VERIFIER, signal));
            const cancel = async () => { cancellation.abort(); await work; };
            activeHarnessKill = cancel;
            const publication = await work.finally(() => { if (activeHarnessKill === cancel) activeHarnessKill = null; });
            if (publication.status === 'handoff') { preserveOwner = true; runConcluded = true; return 3; }
            if (publication.status === 'waiting' && stage === 'construction' && archiveMayWait && !signal.aborted
              && !(manifest.user_deadline_at && Date.parse(manifest.user_deadline_at) <= Date.now())) {
              refreshDesignProgress();
              console.log('[initial-design] 归档待核，继续原用户已授权施工。 ' + JSON.stringify(publication));
              return;
            }
            if (publication.status === 'waiting') {
              if (publication.wait_kind === 'external' && publication.reason?.startsWith('provider_authorization_unsupported: DSH 受管执行')) {
                const { goalHarnessCommand } = require('./goal-mode-entry') as typeof import('./goal-mode-entry');
                const roots = ['--project-root', projectRoot, '--framework-root', frameworkRoot, '--feature', manifest.feature];
                publication.next_command = transport === 'session'
                  ? goalHarnessCommand(frameworkRoot, 'goal-mode-entry.ts', [...roots, '--run-id', manifest.run_id, '--adapter', manifest.adapter ?? 'generic', '--run-mode', 'attended', '--next'])
                  : goalHarnessCommand(frameworkRoot, 'goal-runner.ts', [...roots, '--resume', manifest.run_id, '--detach']);
              }
              return conclude(publication.reason?.startsWith('no_progress_guard:') ? 'no_progress_guard' : 'executor_waiting',
                `${stage === 'closeout' ? '设计和已完成的施工保留，归档项待续办。' : '正式设计保留，待交付条件满足后继续原请求。'} ${publication.reason} ${publication.unlock_condition}`
                  + (publication.next_command ? '\n' + publication.next_command : ''),
                { run_disposition: 'WAITING', run_wait_kind: publication.wait_kind, publication });
            }
            if (publication.status === 'archived' || publication.status === 'local' || stage === 'direct' && publication.status === 'skipped') {
              console.log('[initial-design] design publication ' + JSON.stringify(publication));
              if (stage === 'direct') {
                if (initialDesignComparisonKnowledgePending(projectRoot, frameworkRoot, manifest)) return publication;
                emit({ type: 'run_end', status: 'COMPLETED', completion_target: 'design', publication,
                  detail: publication.status === 'skipped' ? '正式设计已按原请求交付。' : '正式设计和本单业务稿已按原请求交付。' });
                return 0;
              }
            }
            // Nonterminal handback is now real and may dispatch an out-of-process original owner next. Terminal callers refresh on run_end.
            if (publication.status === 'needs_owner' || stage === 'construction') refreshDesignProgress();
            return publication;
        };
        const publicationFeedback = !restoration.size ? readPublicationFeedback(publicationRequest, { includeAnswered: true }) : undefined;
        const ownerAnswered = !!publicationFeedback?.response && !publicationFeedback.response_pending_owner;
        const beforeReleasedConstruction = !!publicationFeedback && !!publicationPlan
          && (publicationPlan.construction_waits_for_approval || publicationPlan.mode === 'archive' && !archiveMayWait && !publicationConstructionReleased(publicationRequest))
          && !readOriginalDeliveryRuns(projectRoot, manifest).some(run => run.events.some(event => event.type === 'work_unit_start'));
        const publicationTarget = publicationFeedback && !observed.request && !designOnly
          ? publicationUnitTarget(projectRoot, manifest, publicationFeedback) : undefined;
        const referredRun = publicationFeedback && !ownerAnswered ? observed.request ? manifest.feature : publicationTarget : undefined;
        const referred = referredRun ? readOriginalDeliveryRuns(projectRoot, manifest).find(run => run.manifest.feature === referredRun
          && (referredRun === manifest.feature ? run.manifest.run_id === manifest.run_id : readWorkUnitOwnedRuns(projectRoot, manifest).get(referredRun) === run.manifest.run_id)) : undefined;
        const referral = referred && publicationFeedback ? readConstructionPublicationResponse(projectRoot, path.resolve(projectRoot, referred.manifest.report_dir), referred.events, publicationFeedback) : undefined;
        const publicationEngineering = !!publicationFeedback && !designOnly && !beforeReleasedConstruction
          && !referral?.designRequired && (!!publicationTarget || !!observed.request && (ownerAnswered || !publicationCitesFormalDesign(projectRoot, manifest, publicationFeedback)));
        if (publicationFeedback && !ownerAnswered && !publicationEngineering) {
          const result = await this.continuePublicationDesign(manifest, projectRoot, frameworkRoot, token!, emit, publicationFeedback,
            automaticDesignRepair, conclude, continueRepair, repairStop, referral?.designRequired ? referral : undefined);
          if (result !== undefined) {
            if (result === 3) { preserveOwner = rootAwaitsItsReport(); runConcluded = true; }
            return result;
          }
          continue currentDesignWork;
        }
        if (!publicationEngineering && !restoration.size && publicationPlan && (observed.kind === 'construction' || observed.kind === 'decompose' && designOnly)) {
          const publishes = publicationPlan.mode !== 'none';
          if (observed.request?.frame === 'trivial' && designOnly) return conclude('execution_scope_unresolved',
            '原请求固定为特别简单，同时明确要求正式设计。请在原请求确认适用正式设计或撤回正式设计要求。',
            { run_disposition: 'WAITING', run_wait_kind: 'human' });
          if (!designOnly && publicationPlan.construction_waits_for_approval) {
            const result = await runPublication('construction');
            if (typeof result === 'number') return result;
            if (result?.status === 'needs_owner') continue currentDesignWork;
          }
          const short = observed.request?.frame === 'small';
          const constructionReleased = publishes && publicationConstructionReleased(publicationRequest);
          if (short && (designOnly || publishes && !constructionReleased) && !compactPublicationBound(publicationRequest)) {
            observed = { ...observed, kind: 'author', request: { ...observed.request!, implementation: false },
              issues: [...observed.issues, '先完成本单短蓝图与正式验收条目绑定。'] };
          } else if (designOnly || publicationPlan.mode === 'archive' && !archiveMayWait && observed.progression?.action !== 'ready_for_component_closure') {
            const shortComplete = !designOnly && short && readInitialDesignCompletionDisposition({ projectRoot, frameworkRoot, manifest, observation: observed }).completionEligible;
            if (designOnly || shortComplete || !constructionReleased && !(archiveMayWait && publicationArchivePending(publicationRequest))) {
              const result = await runPublication(designOnly ? 'direct' : shortComplete ? 'closeout' : 'construction');
              if (typeof result === 'number') return result;
              if (result?.status === 'needs_owner') continue currentDesignWork;
              if (designOnly && initialDesignComparisonKnowledgePending(projectRoot, frameworkRoot, manifest)) continue currentDesignWork;
            }
          }
        }
        if (observed.kind === 'construction') {
          if (observed.request) {
            const result = await this.continueRequestConstruction(manifest, projectRoot, frameworkRoot, argv, observed, token!, emit, conclude,
              closeoutPublication(publicationPlan, () => runPublication('closeout')));
            if (typeof result === 'number') {
              if (result === 3) preserveOwner = rootAwaitsItsReport();
              return result;
            }
            // Re-enter the normal design loop, including write recovery, before issuing the repair.
            continue currentDesignWork;
          } else {
            const action = observed.progression?.action;
            if (!restoration.size && automaticDesignRepair && (action === 'blocked' || action === 'ready_for_component_closure')) {
              const comparison = readIndependentDesignComparison(projectRoot, manifest);
              const expectations = comparison && readIndependentRequestExpectations(projectRoot, manifest);
              const missing = new Set(comparison?.ownership.filter(item => item.owner === 'unassigned').map(item => item.expectation));
              const items = expectations ? (comparison?.findings ?? []).filter(item => missing.has(item.expectation)).map(item => {
                const expected = expectations.items[item.expectation];
                return { class: 'B2' as const, check: 'plan:cu:design-basis', codes: ['unassigned_request_expectation'],
                  artifacts: [observed.blueprintPath], basis: `${expected.source_ref} · ${expected.initial_state} · ${expected.action} · ${expected.expected_result}\n${item.design_ref} · ${item.difference}`,
                  needs: [item.close_condition] };
              }) : [];
              if (items.length) {
                const signature = designRepairSignature(manifest.feature, 'initial-design', items, designRepairInputFingerprint(projectRoot, manifest.feature));
                const delivered = history().some(event => event.type === 'design_authority_repair' && 'signature' in event && event.signature === signature);
                if (!delivered) {
                  const repaired = await this.repairInitialDesignOwner(manifest, projectRoot, frameworkRoot, token!, manifest.feature,
                    { class: 'B2', items }, emit, signature);
                  if (repaired.outcome === 'handoff') { preserveOwner = true; runConcluded = true; return 3; }
                  if (repaired.outcome === 'published') continue currentDesignWork;
                  if (repaired.outcome === 'violation' || repaired.outcome === 'containment_unresolved') return repairStop(repaired);
                }
              }
            }
            const next = await this.continueInitialDesignConstruction(manifest, projectRoot, frameworkRoot, argv, observed, token!, emit, conclude, () => {
              if (token) { releaseRunOwner(runDir, token); token = undefined; }
            }, () => { releaseLock(lockPath, lock.ownerId); }, undefined,
            closeoutPublication(publicationPlan, () => runPublication('closeout')), publicationFeedback && publicationTarget ? { feedback: publicationFeedback, feature: publicationTarget } : undefined);
            if (typeof next === 'number') {
              if (next === 3) preserveOwner = rootAwaitsItsReport();
              return next;
            }
            if (next === observed && (observed.progression || readPublicationFeedback(publicationRequest))) continue currentDesignWork;
            observed = next;
          }
        }
        if (observed.designRepair) {
          if (!automaticDesignRepair) return conclude('execution_scope_unresolved', `当前设计权威需要原责任方修复；需恢复原请求的自动设计修复授权。${observed.issues.join('\n')}`);
          const repaired = await this.repairInitialDesignOwner(manifest, projectRoot, frameworkRoot, token!, observed.designRepair.feature, observed.designRepair.brief, emit, undefined, resumeDesignWork);
          resumeDesignWork = false;
          if (repaired.outcome === 'handoff') { preserveOwner = true; runConcluded = true; return 3; }
          if (repaired.outcome === 'published') {
            if (!repaired.recovered && !continueRepair(repaired, observed.designRepair.brief)) return repairStop(repaired);
            continue;
          }
          if (continueRepair(repaired, observed.designRepair.brief)) continue;
          return repairStop(repaired);
        }
        const label = initialDesignInvocationLabel(observed);
        if (!observed.request && authorWaiting?.phase === label) return conclude('execution_scope_unresolved', authorWaiting.detail);
        const spent = readOriginalDeliveryActivity(projectRoot, manifest)!;
        const purpose = 'author' as const;
        const previousEvaluation: CompletionEvaluation | null = previousDesignEvaluation;
        const evaluationCount = designEvaluations.length;
        if (observed.kind === 'author' && !observed.request && !restoration.size) prepareInitialDesignDraft({ projectRoot, blueprintId: manifest.feature,
          sourceRefs: external?.sourceRefs ?? (manifest.requirement_source_files?.length ? manifest.requirement_source_files
            : [path.relative(projectRoot, path.join(runDir, 'manifest.json')).replace(/\\/g, '/') + '#requirement']),
          requestSourceItems: external?.currentScopeItems,
          replacedSourceItems: external?.replacedSourceItems,
          observedAt: new Date(sessionStart).toISOString() });
        const workBaseFiles = [observed.blueprintPath, observed.candidatesPath, ...(observed.scope ? [observed.scope.candidatePath] : []),
          ...(observed.request ? [observed.request.prepared.requestFile, ...['review', 'ut', 'testing'].map(phase => path.join(namedStepReportDir(projectRoot, observed.request!.prepared.requestFile, phase), 'request.json')),
            ...initialRequestWriteTargets(projectRoot, frameworkRoot, observed).map(file => path.resolve(projectRoot, file))] : [])];
        // Directory dependencies have their own signed questioning comparison. This snapshot compares files.
        const comparableSources = (blueprint: unknown) => blueprintSourceRefFiles(projectRoot, blueprint, true)
          .filter(file => !fs.statSync(file, { throwIfNoEntry: false })?.isDirectory());
        const workFiles = [...workBaseFiles];
        try { workFiles.push(...comparableSources(YAML.parse(fs.readFileSync(observed.blueprintPath, 'utf8')))); }
        catch { /* The actual design reader retains unreadable inputs as unknown. */ }
        const workNow = designWorkSnapshot([...new Set(workFiles)]);
        if (label === 'initial-design-author' && !restoration.size && !resumeDesignWork && interruptedAuthor?.repeated
          && compareRelatedInputSnapshots(interruptedAuthor.work, workNow) === 'unchanged') {
          return conclude('executor_waiting', interruptedAuthor.detail);
        }
        let currentDesignEvaluation: CompletionEvaluation | undefined;
        if (observed.disposition) {
          const acceptanceKey = createHash('sha256').update(stableStringify({ requirement: manifest.requirement,
            ...(observed.request ? { request_frame: observed.request.frame } : {}),
            authority: manifest.unattended && { write_mode: manifest.unattended.write_mode, approval_mode: manifest.unattended.approval_mode,
              allowed_tools: manifest.unattended.allowed_tools, managed_execution_only: manifest.unattended.managed_execution_only } })).digest('hex');
          const records = history() as Array<GoalRunEvent & { purpose?: string }>;
          const family = observed.request ? 'request' : 'component-design';
          // Every design family reads its previous evaluation back from the issued author originals, so the
          // no-improvement guard holds across processes (plan 0dad87e7 §3.1).
          if (!previousDesignEvaluation) {
            const prior = issuedDesignEvaluations(runDir, records, acceptanceKey, family);
            designEvaluations.push(...prior.slice(0, -1)); previousDesignEvaluation = prior.at(-1) ?? null;
          }
          const returned = [...records].reverse().find(event => event.type === 'agent_invoke_end'
            && event.purpose === 'author' && String(event.phase).startsWith('initial-design-') && invocationCompleted({ ...event, exitCode: event.exit_code }));
          const priorReturnConsumed = returned && records.slice(records.indexOf(returned) + 1).some(event =>
            event.type === 'agent_invoke_start' && event.purpose === 'author' || event.type === 'run_end' && event.halt_reason === 'no_progress_guard');
          const returnedContext = returned?.invoke_id ? executionRequestForInvoke(runDir, returned.invoke_id)?.request.context : undefined;
          if (observed.blueprintIssues?.some(issue => issue.id === 'blueprint_address_duplicate' && issue.evidence?.length)
            && returned?.invoke_id && !hasConfirmedPhaseWriteViolation(records, returned.invoke_id)
            && !hasSignedPhaseInputDrift(records, returned.invoke_id) && returnedContext?.workInput?.evaluation?.completed) {
            previousDesignEvaluation = returnedContext.workInput.evaluation;
          }
          const deliveredProblems = previousDesignEvaluation?.disposition.completionBlocking ?? [];
          const designFeedbackDelivered = !!returnedContext && !priorReturnConsumed && deliveredProblems.length > 0
            && (workUnitFeedbackDelivered(returnedContext, { ...previousDesignEvaluation!.disposition, problems: deliveredProblems })
              ?? deliveredProblems.every(problem => returnedContext.instruction?.includes(renderCurrentDisposition({
                ...previousDesignEvaluation!.disposition, problems: [problem] }))));
          const evaluation: CompletionEvaluation = { acceptanceKey,
            inputs: workNow, disposition: observed.disposition, checkFamilies: [family],
            completed: !observed.disposition.completionBlocking.some(problem => problem.action === 'verify' || problem.action === 'wait') };
          currentDesignEvaluation = evaluation;
          if (previousEnd?.halt_reason === 'no_progress_guard' && !argv['force-resume'] && evaluation.completed
            && previousDesignEvaluation && compareRelatedInputSnapshots(previousDesignEvaluation.inputs, evaluation.inputs) === 'unchanged'
            && observed.disposition.completionBlocking.some(problem => problem.action === 'repair')) {
            return conclude('no_progress_guard', `当前设计检查仍覆盖同一业务输入，保留原暂停；重读旧交回不产生新机会。\n${renderCurrentDisposition(observed.disposition)}`);
          }
          const progress = evaluateCompletionProgress({ previous: previousDesignEvaluation, current: evaluation, history: designEvaluations,
            feedbackDelivered: designFeedbackDelivered, authorReturned: !!returned && !priorReturnConsumed });
          if (!resumeDesignWork && progress.halt) return conclude('no_progress_guard', `实际相关改动后，已完成的当前设计检查仍无验收改善；成果及全部未完项保留。\n${renderCurrentDisposition(observed.disposition)}`);
          if (!progress.reused && progress.evaluation === evaluation) { if (previousDesignEvaluation) designEvaluations.push(previousDesignEvaluation); previousDesignEvaluation = evaluation; }
        }
        const explicitlyContinued = resumeDesignWork;
        resumeDesignWork = false;
        const invokeId = `${label}-i${spent.calls + 1}`;
        const invocationDir = path.join(runDir, 'phases', label, invokeId);
        const segments: unknown[] = [];
        const extensionSelection = label === 'initial-design-author' && purpose === 'author'
          ? captureExtensionAuthorSelection(projectRoot, frameworkRoot) : undefined;
        const prompt = initialDesignAuthorInstruction({ projectRoot, frameworkRoot, manifest, observation: observed, autonomyAuthorized: automaticDesignRepair, designOnly,
          deliveryRuns: 'runs' in spent ? spent.runs : undefined, material: segments })
          + (observed.disposition ? `\n当前全部未完项（方法不是写权限；原授权及未恢复写入仍有效）：\n${renderCurrentDisposition(observed.disposition)}` : '');
        if (restoration.size) segments.push({ restoration: Object.fromEntries(restoration) });
        bindExtensionAuthorMaterials(extensionSelection, signedExtensionResourcePaths(label, segments), segments);
        const promptFile = path.join(invocationDir, 'prompt.md');
        const beforeBlueprint = fs.existsSync(observed.blueprintPath) ? fs.readFileSync(observed.blueprintPath, 'utf8') : '';
        const blueprintRelative = path.relative(projectRoot, observed.blueprintPath).replace(/\\/g, '/');
        let boundBlueprint = false;
        if (label === 'initial-design-author' && !restoration.has(blueprintRelative) && beforeBlueprint) {
          try { boundBlueprint = initialDesignRevisionBound(projectRoot, manifest.feature, asRecord(YAML.parse(beforeBlueprint))?.revision); }
          catch (error) { if (!(error instanceof YAML.YAMLParseError)) throw error; }
        }
        const userPaths = authorRequestPaths(projectRoot, (observed.request?.prepared.intake?.user_messages ?? []).map(message => message.text)
          .concat(manifest.requirement ?? '').join('\n'));
        let originalFiles = (manifest.requirement_source_files ?? []).map(file => file.split('#', 1)[0]);
        let scopeSources: RequestSource[] | undefined;
        try {
          scopeSources = independentRequestSources(projectRoot, manifest);
          originalFiles = [...new Set([...originalFiles, ...requestSourceFiles(projectRoot, scopeSources)])];
        } catch { /* Explicitly recorded sources still remain protected if broader intake cannot currently be read. */ }
        const scopes = authorModuleScopes(projectRoot, frameworkRoot, path.basename(path.dirname(path.dirname(observed.blueprintPath))),
          manifest.requirement ?? '', observed.request?.prepared, manifest, scopeSources);
        userPaths.excluded.push(...scopes.flatMap(scope => scope.excludedPrefixes.map(dir => dir.replace(/\/$/, ''))));
        const resolution = { projectRoot, executionRole: workUnitExecutionRole({ phase: label }, purpose),
          extensionControlRoot: workUnitExtensionControlRoot(projectRoot),
          immutableInputPaths: [...signedExtensionResourcePaths(label, segments),
            ...workUnitControlPaths(projectRoot), ...originalFiles,
            ...(boundBlueprint ? [blueprintRelative] : [])],
          ...(label === 'initial-design-author' && purpose === 'author' ? { observeNewPaths: !userPaths.only.length && !scopes.some(scope => scope.bounded),
            observedWritePaths: [blueprintReviewPath(projectRoot, manifest.feature)], excludedWritePaths: userPaths.excluded } : {}),
          protectedRoots: fs.readdirSync(projectRoot).filter(name => name !== '.git') };
        const requestTargets = initialRequestWriteTargets(projectRoot, frameworkRoot, observed)
          .filter(file => scopes.every(scope => scope.allows(file)));
        const snapshotOptions = { ownedPrefixes: [path.relative(projectRoot,
          observed.scope?.candidatePath ?? (observed.kind === 'decompose' ? observed.candidatesPath : path.dirname(observed.blueprintPath))).split(path.sep).join('/'),
          ...(observed.request ? [path.relative(projectRoot, observed.request.prepared.reportDir).split(path.sep).join('/'), ...requestTargets] : [])],
          runtimeExcluded: [manifest.report_dir], includeFiles: manifest.requirement_source_files ?? [] };
        const writeBoundary = { ...resolution, feature: manifest.feature, phaseOrder: [],
          domains: observed.request ? snapshotOptions.ownedPrefixes.map(owned => ({ owner: label,
            kind: requestTargets.includes(owned) ? 'source' as const : 'artifact' as const,
            match: requestTargets.includes(owned) ? 'exact' as const : 'prefix' as const,
            path: owned, source: `original request:${path.relative(projectRoot, observed.request!.prepared.requestFile).replace(/\\/g, '/')}` })) : [],
          diagnostics: [], unresolvedSourcePhases: [] };
        const pre = capturePhaseInvocationSnapshot(resolution, snapshotOptions);
        if (pre.failureReason) return conclude('framework_bug', pre.failureReason);
        const timeoutMs = 0;
        if (!token) throw new Error('[initial-design] no original author window after CU handoff');
        const childEnv: Record<string, string> = { MAISON_GOAL_RUN_ID: manifest.run_id, MAISON_GOAL_ATTEMPT: invokeId, MAISON_GOAL_ATTEMPT_PHASE: label,
          ...(manifest.adapter_model_pin ? { [MAISON_GOAL_MODEL_PIN_ENV]: adapterModelBinding(manifest.adapter_model_pin)! } : {}) };
        const prepared = this.prepareExecutionContext({ ...workUnitExecutionInputs(manifest, purpose, projectRoot), runId: manifest.run_id, feature: manifest.feature, workflowId: 'obligation-driven', track: 'full',
          chain: [label], phase: label, attemptId: invokeId, owner: { ...token, kind: transport }, projectRoot, frameworkRoot,
          runDir, reportDir: manifest.report_dir, adapter: manifest.adapter ?? 'generic', adapterModel: adapterModelBinding(manifest.adapter_model_pin),
          instruction: prompt, workInput: { material: { purpose, segments }, evaluation: currentDesignEvaluation },
          runtimeFacts: { receiptRequired: false, resume: !!argv.resume, successor: false,
            ...(observed.request?.prepared.intake?.baseline.base ? { runBaseSha: observed.request.prepared.intake.baseline.base } : {}) }, childEnv });
        if ('status' in prepared) {
          const detail = prepared.details ?? '等待原设计调用的真实交回。';
          return conclude('executor_waiting', observed.kind === 'decompose' && observed.issues.length > 1
            ? [detail, ...observed.issues.slice(1)].join('\n') : detail);
        }
        const context = prepared;
        const instruction = context.instruction ?? prompt;
        try {
          if (fs.existsSync(invocationDir)) {
            const actualRun = fs.realpathSync(runDir), actualDir = fs.realpathSync(invocationDir);
            const expectedDir = path.resolve(actualRun, path.relative(runDir, invocationDir));
            const files = fs.readdirSync(invocationDir);
            if (!actualDir.startsWith(actualRun + path.sep) || path.relative(expectedDir, actualDir) !== ''
              || history().some(event => event.invoke_id === invokeId)
              || files.some(file => !(['prompt.md', 'blueprint-before.yaml', 'checker-result.json'].includes(file) || /^request-e[1-9]\d*\.json$/u.test(file))
                || !fs.lstatSync(path.join(invocationDir, file)).isFile())) {
              return conclude('execution_scope_unresolved', `设计候选 ${invokeId} 存在已启动或不可核实的原件；保留该目录与原请求，先沿真实调用/工具事实恢复，不覆盖旧guard。`);
            }
            // Only abandoned machine preparation with no invocation/request/tool facts is disposable.
            for (const file of files) fs.unlinkSync(path.join(invocationDir, file));
          }
          fs.mkdirSync(invocationDir, { recursive: true });
          fs.writeFileSync(promptFile, instruction);
          fs.writeFileSync(path.join(invocationDir, 'blueprint-before.yaml'), beforeBlueprint, { flag: 'wx' });
        } catch (error) {
          return conclude('execution_scope_unresolved', `设计调用准备原件暂不可写：${(error as Error).message}；保留当前成果，恢复该目录访问后明确继续，不覆盖已有调用原件。`);
        }
        const capability = loadGoalCapability(frameworkRoot, manifest.adapter ?? 'generic');
        let headlessPlan: ReturnType<typeof resolveHeadlessInvokePlan> | undefined;
        if (!this.options.executor && !this.options.sessionHandoff) {
          try {
            if (!capability.valid || !capability.capability) throw new Error(capability.issues.join('; '));
            headlessPlan = resolveHeadlessInvokePlan(manifest.adapter ?? 'generic', capability.capability, manifest.unattended, instruction,
              { PROMPT: instruction, PROMPT_FILE: promptFile, PROJECT_ROOT: projectRoot, FRAMEWORK_ROOT: frameworkRoot, FEATURE: manifest.feature, PHASE: label, SKILL_PATH: path.join(frameworkRoot, 'skills/project/component-design/SKILL.md') }, adapterModelBinding(manifest.adapter_model_pin));
          } catch (error) { return conclude('adapter_cli_hard_failure', (error as Error).message); }
        }
        const invocationOwner = token;
        const publish = () => {
          const issuedAt = new Date().toISOString();
          const materialInput = { context, invokeId, purpose, issuedAt, timeoutMs, gateTimeoutMs: 0, cleanupReserveMs: 0,
            preSnapshot: pre, writeBoundary, snapshotOptions };
          const original = !this.options.sessionHandoff ? writePhaseExecutionRequestMaterial(materialInput) : undefined;
          const emitInvocation = extensionSelection ? appendDesignEvent : emit;
          emitInvocation({ type: 'agent_invoke_start', ts: issuedAt, phase: label, purpose, invoke_id: invokeId,
            owner_id: invocationOwner.owner_id, owner_epoch: invocationOwner.epoch,
            ...(original ? { handoff_request: original.reference, attempt_id: context.attemptId } : {}),
            command: transport === 'session' ? 'phase_execute_request' : 'headless', effective_timeout_ms: timeoutMs });
          const issued = this.options.sessionHandoff ? issueSessionExecution({ ...materialInput, emit: emitInvocation }) : undefined;
          return { original, issued };
        };
        const publication = extensionSelection ? await publishExtensionAuthorRequest(extensionSelection, publish, {
          signal: this.options.executionControls?.signal, deadline: context.user_deadline_at, selectionChanges: extensionSelectionRetries,
          assertOwner: () => assertFencedOwner(context.runDir, context.owner, 'extension_author_issue'),
        })
          : { kind: 'issued' as const, value: publish() };
        if (publication.kind === 'changed') {
          extensionSelectionRetries = Math.min(extensionSelectionRetries + 1, 4);
          previousDesignEvaluation = previousEvaluation;
          designEvaluations.length = evaluationCount;
          resumeDesignWork = explicitlyContinued;
          continue currentDesignWork;
        }
        if (publication.kind === 'stopped') return conclude('executor_waiting', publication.detail);
        extensionSelectionRetries = 0;
        if (extensionSelection) refreshDesignProgress();
        const { original, issued } = publication.value;
        if (issued) return exposeRequest(issued);
        let containmentError: string | undefined;
        let containmentStillAlive = false;
        let childExited = false;
        const binding = phaseBindingCapture(context, original);
        const executor = this.options.executor ?? new DetachedGoalPhaseExecutor(() => {
          if (!headlessPlan || !capability.capability) throw new Error('initial design headless capability was not resolved');
          return { plan: headlessPlan,
            cwd: projectRoot, options: { outputLogPath: path.join(invocationDir, 'agent-output.log'),
              extraEnv: childEnv, usageCapture: capability.capability.usage_capture, toolEventCapture: capability.capability.tool_event_provenance,
              ...(process.platform === 'win32' ? { containment: { runId: manifest.run_id, invokeId } } : {}),
              beforeSpawn: binding.beforeSpawn,
              onActiveChild: ({ pid, kill }) => {
                activeAgentKill = async () => { await kill(); };
                const token = `${manifest.run_id}/${invokeId}`;
                const bound = process.platform === 'win32' ? bindGuardianOrKill(pid, token) : null;
                if (bound && !bound.ok) { containmentError = bound.error; containmentStillAlive = bound.stillAlive; return; }
                emit({ type: 'agent_process_bound', run_id: manifest.run_id, phase: label, invoke_id: invokeId, pid, token,
                  ...(bound?.ok ? { started_at_ms: bound.identity.startedAtMs, executable: bound.identity.executable } : {}), ...binding.fields() });
              }, onChildExit: () => { childExited = true; activeAgentKill = null; } } };
        }, injectedInvokeAgent ?? invokeAgentHeadless);
        const result = await this.executeExecutor(context, executor);
        activeAgentKill = null;
        if (containmentError && containmentStillAlive) return conclude('agent_containment_unresolved', containmentError);
        const returnedBlueprint = fs.existsSync(observed.blueprintPath) ? fs.readFileSync(observed.blueprintPath) : null;
        if (returnedBlueprint) fs.writeFileSync(path.join(invocationDir, 'draft-output.yaml'), returnedBlueprint, { flag: 'wx' });
        const recordEnd = (rejection?: string): void => { emit({ ...invocationEndFacts(result), type: 'agent_invoke_end', phase: label, purpose, invoke_id: invokeId, status: result.status, exit_code: result.exitCode,
          command: result.command,
          duration_ms: result.duration_ms, provider_session_id: result.provider_session_id, interrupted: result.interrupted, nativeSessionRebuildReason: result.nativeSessionRebuildReason, readonly_enforced: result.readonly_enforced, readonly_diagnostic: result.readonly_diagnostic, completion_observed: result.completion_observed, terminal_failure_observed: result.terminal_failure_observed, timed_out: result.timed_out,
          silent_killed: result.silent_killed, skipped: result.skipped, kill_attempted: result.kill_attempted, terminal_error_excerpt: result.terminal_error_excerpt, ...(result.spawn_error ? { spawn_error: result.spawn_error } : {}),
          ...(rejection ? { status: 'failed', exit_code: 1, write_evidence_rejected: rejection } : {}) }); };
        if (childExited && !containmentError) emit({ type: 'agent_process_settled', run_id: manifest.run_id, phase: label, invoke_id: invokeId, exit_code: result.exitCode, timed_out: result.timed_out });
        const hardCli = resolveInvokeHardCliFailure(result);
        if (hardCli || containmentError) { recordEnd(); return conclude('adapter_cli_hard_failure', hardCli ?? containmentError!); }
        const post = capturePhaseInvocationSnapshot(resolution, snapshotOptions);
        const writeEvents = history();
        const bindingSnapshot = original ? readPhaseBinding(runDir, original, writeEvents) : null;
        const authorPhase = label === 'initial-design-author' && purpose === 'author';
        const windows = phaseWriteWindows(pre, bindingSnapshot, post,
          authorPhase ? { projectRoot, events: writeEvents, invokeId, owner: context.owner, phase: label } : undefined);
        if (windows.kind === 'unverifiable') emit({ type: 'phase_write_boundary_degraded', phase: label, invoke_id: invokeId, detail: windows.reason });
        const returnedChanges = windows.kind === 'checked' ? windows.returned : [];
        const violations = invocationWriteConflicts(writeBoundary, windows, snapshotOptions,
          readInvocationWritePaths(projectRoot, context.adapter, agentEventsLogPath(path.join(invocationDir, 'agent-output.log'))),
          { phase: label, events: writeEvents, invokeId, snapshots: authorPhase ? { pre, binding: bindingSnapshot, post } : undefined });
        if (violations.length) {
          emit({ type: 'phase_write_violation', phase: label, invoke_id: invokeId, pre_snapshot: pre.sha256, post_snapshot: post.sha256,
            violations: violations.map(change => ({ path: change.path, violation: change.violation, window: change.window, authority_confirmed: change.authority_confirmed,
              pre_sha256: change.preSha256, post_sha256: change.postSha256 })) });
          recordEnd(`原交回的写界不成立：${[...new Set(violations.map(change => change.path))].join('、')}`);
          continue;
        }
        recordEnd();
        const written = classifyPhaseInvocationChanges(writeBoundary, label, returnedChanges, { events: writeEvents, invokeId });
        if (purpose === 'author' && returnedChanges.length) emit({ type: 'phase_write_observed', phase: label, invoke_id: invokeId,
          pre_snapshot: pre.sha256, post_snapshot: post.sha256,
          owned: written.allowed.map(change => ({ ...change, pre_sha256: change.preSha256, post_sha256: change.postSha256 })),
          observations: written.observed.map(change => ({ ...change, pre_sha256: change.preSha256, post_sha256: change.postSha256 })),
          observed_count: written.observed.length });
        if (recoverableProviderSessionFailure(context, result)) {
          interruptedAuthor = undefined;
          continue;
        }
        if (authorPhase && result.status === 'failed' && result.interrupted) {
          const cause = result.terminal_error_excerpt?.trim() || result.stderr.trim() || result.details?.trim();
          const failure = stableStringify([result.exitCode, result.signal, cause]);
          const unchanged = compareRelatedInputSnapshots(workNow, designWorkSnapshot([...new Set(workFiles)])) === 'unchanged';
          const repeated = unchanged && interruptedAuthor?.failure === failure
            && compareRelatedInputSnapshots(interruptedAuthor.work, workNow) === 'unchanged';
          interruptedAuthor = { failure, work: workNow, repeated,
            detail: `原设计作者反复中断，相关工作没有实质变化。调用 ${invokeId}（exit=${result.exitCode}）${cause ? `：${cause}` : ''}` };
        } else interruptedAuthor = undefined;
        const waitingDetail = invocationWaitingDetail(result);
        if (waitingDetail) {
          if (observed.request) return conclude('execution_scope_unresolved', waitingDetail);
          processAuthorWait = { phase: label, detail: waitingDetail };
        }
      }
    } catch (error) {
      if (error instanceof CompactBlueprintOwnershipConflict) { runConcluded = true; throw error; }
      if (token) {
        try { assertFencedOwner(runDir, token, 'initial_design_failure'); }
        catch {
          token = undefined;
          runConcluded = true;
          throw error;
        }
      }
      const snapshot = emit({ type: 'run_end', status: 'INTERRUPTED', error: (error as Error).message });
      // The report is best effort; failing to write it never replaces the runner's own error.
      try { writeInitialDesignGoalReport(projectRoot, runDir, snapshot ?? projectInitialDesignDelivery({ projectRoot, frameworkRoot, manifest })); }
      catch { /* events.jsonl keeps the first-hand error */ }
      throw error;
    } finally {
      try {
        if (expectationWork) {
          expectationCancellation.abort();
          await expectationWork;
        }
        if (token && !preserveOwner) {
          releaseRunOwner(runDir, token, { allowQuiescing: true });
          const current = completedProjection?.current;
          // A completed root can show its idle owner until release. Other current work needs a fresh bridge read.
          if (completedProjection && (!current || current.feature === manifest.feature && current.run_id === manifest.run_id
            && current.phase === undefined && current.deadline === undefined)) {
            const { current: _finished, ...released } = completedProjection;
            this.options.sessionHandoff?.onCompletedInitialDesign?.(released);
          }
        }
      } finally {
        activeExecutionControls = previousExecutionControls;
        releaseLock(lockPath, lock.ownerId);
      }
    }
  }

  private async repairInitialDesignOwner(manifest: InitialDesignGoalManifest, projectRoot: string, frameworkRoot: string,
    token: RunFenceToken, designFeature: string, brief: DesignRepairBriefLike, emit: (event: Record<string, unknown>) => void,
    priorSignature?: string, forceResume = false): Promise<UnattendedDesignRepairResult> {
    const runDir = path.resolve(projectRoot, manifest.report_dir);
    if (!this.options.executor && !this.options.sessionHandoff) {
      try {
        const cap = loadGoalCapability(frameworkRoot, manifest.adapter ?? 'generic');
        if (!cap.valid || !cap.capability) throw new Error(cap.issues.join('; '));
        resolveHeadlessInvokePlan(manifest.adapter ?? 'generic', cap.capability, manifest.unattended, '',
          { PROMPT: '', PROMPT_FILE: path.join(runDir, 'design-repair', 'author-prompt.md'), PROJECT_ROOT: projectRoot,
            FRAMEWORK_ROOT: frameworkRoot, FEATURE: manifest.feature, PHASE: 'design-repair-author', SKILL_PATH: path.join(frameworkRoot, DESIGN_REPAIR_CONTRACT_DOC) }, adapterModelBinding(manifest.adapter_model_pin));
      } catch (error) { return { outcome: 'not_dispatched', reason: `原设计责任方运输能力不可用，未派发/未记尝试；恢复该能力后重发同一请求：${(error as Error).message}` }; }
    }
    const signature = priorSignature ?? designRepairSignature(designFeature, 'initial-design', brief.items, designRepairInputFingerprint(projectRoot, designFeature));
    const events = loadEventsJsonlStrict(path.join(runDir, 'events.jsonl')).events;
    const continuationBoundary = events.map(event => event.type === 'run_start').lastIndexOf(true);

    return runUnattendedDesignRepair({ projectRoot, frameworkRoot, feature: manifest.feature, designTarget: designRepairTarget(projectRoot, designFeature), phase: 'initial-design',
      runId: manifest.run_id, reportDir: manifest.report_dir, requirement: manifest.requirement, brief, signature, forceResume,
      requestSource: readInitialDesignSource(projectRoot, frameworkRoot, manifest),
      heldFeatureLock: null, runtimeWrites: [manifest.report_dir], emit,
      invoke: (purpose, prompt, guard) => {
        const current = loadAuthoritativeEvents(path.join(runDir, 'events.jsonl'));
        const explicitlyContinued = forceResume && continuationBoundary >= 0
          && !current.slice(continuationBoundary + 1).some(event => event.type === 'agent_invoke_start');
        return this.invokeDesignOwner(manifest, projectRoot, frameworkRoot, token, purpose, prompt, guard, emit, explicitlyContinued);
      },
      registerLockRelease: release => { designRepairLockRelease = release; },
      recordEventLines: () => { const lines: Array<{ file: string; line: string }> = []; const previous = eventLineRecorder;
        eventLineRecorder = (file, line) => { previous?.(file, line); lines.push({ file, line }); };
        return () => { eventLineRecorder = previous; return lines; }; },
      recheckReadiness: publication => {
        if (brief.childHalt) {
          const child = readOriginalDeliveryRuns(projectRoot, manifest).find(run =>
            run.manifest.feature === brief.childHalt?.feature && run.manifest.run_id === brief.childHalt.runId);
          if (!child) return { ready: false, reason: '原根不能核对本次设计裁定所对应的 CU 停机。' };
          if (!currentDesignPublication(projectRoot, child.manifest.feature, publication)) return { ready: false,
            reason: '当前 canonical 设计或原 CU 未命中本次发布的调和结果。' };
          if (brief.items.every(item => item.check === 'construction:local-design')) return {
            ready: true, reason: '实际发布已承接本单元的局部技术决定，原施工作者按当前设计继续。',
          };
          const selected = brief.items.flatMap(item => item.refusal ? [item.refusal] : []);
          for (const phase of new Set(selected.map(item => item.phase))) {
            const current = diagnoseDesignAuthority(projectRoot, frameworkRoot, child.manifest.feature, phase, child.manifest.run_id);
            // The transferred signed opinion describes the pre-publication design. Review checks it again on return.
            const pending = current.findings.filter(item => !item.refusal);
            if (current.unevaluable || pending.length) return { ready: false,
              reason: current.unevaluable ?? `当前设计阻断仍未解除：${pending.map(item => item.check).join('、')}` };
          }
          const authority = diagnoseBlueprintSkillAuthority(projectRoot, frameworkRoot, child.manifest.feature);
          if (authority.unevaluable || authority.findings.length) return { ready: false,
            reason: authority.unevaluable ?? authority.findings.map(item => item.basis).join('；') };
          return { ready: true, reason: '本次设计裁定所指 CU 的权威与原阻断已重评，由原消费者接回新依据。' };
        }
        const current = readInitialDesignDelivery({ projectRoot, frameworkRoot, manifest });
        if (current.kind === 'construction' && current.request?.frame === 'small') return { ready: true, reason: '原短蓝图已按当前来源校验并重绑。' };
        if ((current.kind === 'decompose' || current.request?.implementation === true) && !current.designRepair) return {
          ready: true, reason: '当前蓝图已准入，原设计责任已解除，继续原请求已有施工。',
        };
        const ready = deriveDesignPreparationReadiness(projectRoot, manifest.feature);
        return { ready: ready.ready, reason: ready.ready ? '原始请求的真实P1/P2 readiness已重派生'
          : JSON.stringify({ units: ready.perUnit, ownership: ready.ownershipIssues }) }; },
    });
  }

  private async continuePublicationDesign(manifest: InitialDesignGoalManifest, projectRoot: string, frameworkRoot: string,
    token: RunFenceToken, emit: (event: Record<string, unknown>) => void, feedback: PublicationFeedback, automaticDesignRepair: boolean,
    stop: (reason: string, detail: string, disposition?: Record<string, unknown>) => number,
    continueRepair: (result: UnattendedDesignRepairResult, brief?: DesignRepairBriefLike) => boolean,
    repairStop: (result: UnattendedDesignRepairResult) => number,
    referral?: NonNullable<ReturnType<typeof readConstructionPublicationResponse>>): Promise<number | undefined> {
    const runDir = path.resolve(projectRoot, manifest.report_dir);
    const history = () => loadAuthoritativeEvents(path.join(runDir, 'events.jsonl'));
    const label = 'initial-design-author';
    const blueprint = componentBlueprintPath(projectRoot, manifest.feature);
    const formal = fs.existsSync(blueprint);
    const original = initialDesignRequestOptions(projectRoot, frameworkRoot, manifest);
    const issuedReturns = () => {
      const events = history();
      return events.flatMap(event => {
        if (event.type !== 'agent_invoke_end' || event.phase !== label || !event.invoke_id) return [];
        const issued = readExecutionRequestOriginal(runDir, event.invoke_id, events);
        if (!issued || !handbackInvocationCompleted(runDir, issued, event, events) || !issued.request.context.workInput?.material.segments.some(segment => {
          const signed = asRecord(asRecord(segment)?.publication_feedback);
          return signed?.feedback_invoke_id === feedback.feedback_invoke_id && (!feedback.response_pending_owner || signed.response_pending_owner
            && stableStringify(signed.response) === stableStringify(feedback.response)
            && stableStringify(signed.response_evidence) === stableStringify(feedback.response_evidence));
        })) return [];
        const report = acceptedSessionReport(runDir, issued, events)?.report.details;
        const file = path.join(runDir, path.dirname(issued.reference.path), 'design-result.json');
        const stored = report === undefined && fs.existsSync(file) ? (JSON.parse(fs.readFileSync(file, 'utf8')) as { outcome?: DesignRepairInvokeOutcome }).outcome : undefined;
        const output = report ?? (stored?.ok && stored.invokeId === issued.request.invoke_id ? stored.output : undefined);
        return [{ event, output, response: publicationOwnerResponse(projectRoot, output, feedback) }];
      });
    };
    let returned = issuedReturns().at(-1);
    if (!returned?.response) {
      const instruction = [`你是原请求 ${manifest.feature} 的${formal ? '正式设计责任方' : '原请求负责人'}，核对本单 Story 交回的实际问题。`,
        `原用户要求 ${manifest.requirement}，原请求 ${original.requestFile}${formal ? `，现行正式设计 ${blueprint}` : ''}。`,
        '本次先查明事实和归属，沿现有授权处理。可以补原件、说明读法或确认真实设计错误；本次调查没有施工或直接修改已发布设计的写权。需正式设计修订时，先在同一返回中提供可核查的实际责任与原因，已有正式设计修订事务会处理。',
        JSON.stringify(feedback),
        ...(feedback.response_pending_owner ? ['随附前台答复仅供调查，实际核查原件后请由原有权设计责任方交回具体处理说明。'] : []),
        ...(referral ? [`原施工作者先行核对的实际答复和正式责任：${JSON.stringify(referral)}`] : []),
        '返回 JSON，publication_response 为 {feedback_invoke_id, explanation, evidence_refs:[项目相对原件路径#位置]}。只有确实必须修订正式设计时才同时回 cannot_continue:[{responsibility:"local_design",design_ref:"实际设计位置",attempted:"已核实际原件",reason:"真实冲突及必要修订"}]；有据解释不需要修订。确实缺权限或材料时交具体续办条件。',
        ...(returned?.output ? [`先前交回未能核到完整实际说明或证据：${returned.output}`] : [])].join('\n\n');
      const events = history();
      const previous = [...events].reverse().find(event => event.type === 'agent_invoke_end' && event.phase === label && event.provider_session_id);
      const immutableInputPaths = [original.requestFile, path.join(path.dirname(original.requestFile), 'publication.json'),
        ...(feedback.report_ref ? [feedback.report_ref] : []), ...(formal ? [blueprint] : [])];
      const resolution = { projectRoot, executionRole: 'author' as const, immutableInputPaths,
        protectedRoots: fs.readdirSync(projectRoot).filter(name => name !== '.git'), domains: [] };
      const options = { wholeProject: true, strictRead: true, ownedPrefixes: [manifest.report_dir], runtimeExcluded: [manifest.report_dir], includeFiles: immutableInputPaths };
      const pre = capturePhaseInvocationSnapshot(resolution, options);
      if (pre.failureReason) return stop('executor_waiting', pre.failureReason);
      const result = await this.invokeDesignOwner(manifest, projectRoot, frameworkRoot, token, 'author', instruction,
        { pre, resolution, options, material: [instruction, { publication_feedback: feedback }] }, emit, true, undefined, label, previous?.provider_session_id);
      if (result.handoff) return 3;
      if (!result.ok) return stop('executor_waiting', result.detail);
      const fresh = issuedReturns().at(-1);
      if (!fresh?.response) return stop('no_progress_guard', `原设计责任方未交具体说明及可核原件，保留未完成事项。${JSON.stringify(feedback.findings)}\n${result.output ?? result.detail}`);
      returned = fresh;
    }
    const response = returned.response!;
    const raw = readReplyObject(returned.output).value;
    const repair = Array.isArray(raw?.cannot_continue) ? raw.cannot_continue.map(asRecord).find(row => row?.responsibility === 'local_design' && typeof row.design_ref === 'string' && typeof row.reason === 'string') : undefined;
    if (repair) {
      if (!automaticDesignRepair || !fs.existsSync(blueprint)) return stop('execution_scope_unresolved', `原正式设计仍待有权责任方修订：${repair.reason}`, { run_disposition: 'WAITING', run_wait_kind: 'human' });
      const signature = createHash('sha256').update(stableStringify({ feedback: feedback.feedback_invoke_id, repair })).digest('hex');
      const published = history().some(event => event.type === 'design_authority_repair' && 'signature' in event && event.signature === signature
        && 'stage' in event && event.stage === 'published' && !('outcome' in event && event.outcome === 'unrecovered'));
      if (!published) {
        const brief: DesignRepairBriefLike = { class: 'B2', items: [{ class: 'B2', check: 'construction:local-design', codes: [],
          artifacts: [blueprint], basis: `${response.explanation}\n${String(repair.design_ref)}: ${String(repair.reason)}\n${response.evidence_refs.join('\n')}`,
          needs: feedback.findings.map(finding => finding.close_condition) }] };
        const repaired = await this.repairInitialDesignOwner(manifest, projectRoot, frameworkRoot, token, manifest.feature, brief, emit, signature);
        if (repaired.outcome === 'handoff') return 3;
        if (repaired.outcome !== 'published' || !repaired.recovered) {
          if (continueRepair(repaired, brief)) return;
          return repairStop(repaired);
        }
      }
      response.evidence_refs = [...new Set([...response.evidence_refs, path.relative(projectRoot, blueprint).replace(/\\/g, '/')])];
      response.explanation += '\n已由原正式设计责任方完成并核验此修订事务，按当前正式设计原件继续。';
    }
    await submitPublicationResponse(original, response);
  }

  /** The existing design transaction uses the same fenced request/result transport at the raw-request anchor. */
  async invokeDesignOwner(manifest: GoalRunManifest, projectRoot: string, frameworkRoot: string,
    token: RunFenceToken, purpose: DesignRepairPurpose, text: string, guard: DesignRepairInvocationGuard | undefined,
    emit: (event: Record<string, unknown>) => void, explicitlyContinued = false,
    acceptedInvokeId = this.acceptedSessionInvokeId, labelOverride?: string, providerSessionId?: string,
    backgroundSignal?: AbortSignal, extension?: { selection: NonNullable<ReturnType<typeof captureExtensionAuthorSelection>>; changes: number }
  ): Promise<DesignRepairInvokeOutcome & { extensionSelectionChanged?: true }> {
    const runDir = path.resolve(projectRoot, manifest.report_dir);
    const label = labelOverride ?? designRepairInvokeLabel(purpose);
    const construction = label === CONSTRUCTION_AUTHOR || label === CONSTRUCTION_VERIFIER;
    const story = isPublicationPhase(label);
    const originalStoryGuard = story ? guard : undefined;
    const originalStoryInstruction = text;
    const publicationInquiry = label === 'initial-design-author' && guard?.material?.some(segment => !!asRecord(segment)?.publication_feedback);
    const independentDesign = label === REQUEST_EXPECTATIONS_PHASE || label === DESIGN_COMPARISON_PHASE || label === DESIGN_PUBLICATION_VERIFIER;
    const requestPurpose = construction ? label : purpose;
    const knowledge = purpose === 'questioning' && isExtensionKnowledgeVerifierPhase(label)
      ? readSignedExtensionVerifierKnowledge(guard?.material ?? []) : undefined;
    const knowledgeChanged = (segments: readonly unknown[] | undefined) => {
      if (!knowledge) return false;
      const { sameExtensionVerifierKnowledge } = require('./utils/extension-runtime') as typeof import('./utils/extension-runtime');
      try { return !sameExtensionVerifierKnowledge(readSignedExtensionVerifierKnowledge(segments ?? []), knowledge); }
      catch { return false; }
    };
    const sameVerifierAction = (segments: readonly unknown[] | undefined) => {
      if (!segments || !guard?.material) return false;
      if (label !== CONSTRUCTION_VERIFIER) return stableStringify(segments) === stableStringify(guard.material);
      // Construction signs the base prompt and the actual work material before appending transport instructions.
      // Knowledge currentness is checked separately; it cannot identify an action or replace its tool evidence.
      const previous = asRecord(segments.at(-1));
      const next = asRecord(guard.material.at(-1));
      if (!previous || !next) return false;
      const { extension_verifier_knowledge: _previousKnowledge, ...previousWork } = previous;
      const { extension_verifier_knowledge: _nextKnowledge, ...nextWork } = next;
      return stableStringify(segments.slice(0, -1)) === stableStringify(guard.material.slice(0, -1))
        && stableStringify(previousWork) === stableStringify(nextWork);
    };
    const mayResignKnowledge = (deadline: string | undefined) => !this.options.executionControls?.signal?.aborted
      && !backgroundSignal?.aborted && (!deadline || Date.now() < Date.parse(deadline));
    const attended = (construction || story) && this.options.sessionHandoff ? readSessionExecution(runDir) : null;
    const attendedEvents = attended?.request.context.phase === label ? loadAuthoritativeEvents(path.join(runDir, 'events.jsonl')) : [];
    const attendedResult = attendedEvents.length && attended ? acceptedSessionReport(runDir, attended, attendedEvents) : null;
    const overflow = attendedResult && attended && isAcceptedContextOverflow(runDir, attended, attendedEvents) ? attended : undefined;
    const sameAttendedAction = (issued: IssuedSessionExecution) => label !== CONSTRUCTION_VERIFIER
      || sameVerifierAction(issued.request.context.workInput?.material.segments);
    const retryTicket = overflow && sameAttendedAction(overflow) && !knowledgeChanged(overflow.request.context.workInput?.material.segments) ? overflow : undefined;
    if (overflow && acceptedInvokeId === overflow.request.invoke_id) {
      this.acceptedSessionInvokeId = undefined;
      acceptedInvokeId = undefined;
    }
    if (attendedResult && attended && sameAttendedAction(attended) && attendedResult.event.status !== 'passed' && !attended.request.context.provider_session_id
      && !knowledgeChanged(attended.request.context.workInput?.material.segments)) {
      const start = attendedEvents.findIndex(event => event.type === 'agent_invoke_start' && event.invoke_id === attended.request.invoke_id);
      const prior = [...attendedEvents.slice(0, Math.max(0, start))].reverse()
        .find(event => event.type === 'agent_invoke_end' && event.phase === label && event.invoke_id);
      const previous = prior?.invoke_id && sessionExecutionForInvoke(runDir, prior.invoke_id, attendedEvents);
      if (previous && isAcceptedContextOverflow(runDir, previous, attendedEvents)) {
        const old = previous.request.context;
        const fresh = attended.request.context;
        if (old.adapterModel === fresh.adapterModel && stableStringify(old.authority) === stableStringify(fresh.authority)
          && stableStringify(old.workInput) === stableStringify(fresh.workInput)) {
          return { started: true, ok: false, status: attendedResult.event.status === 'waiting' ? 'waiting' : 'failed', invokeId: attended.request.invoke_id,
            detail: attendedResult.report.details ?? '重建后的原生调用失败，交回与现有成果已保留。' };
        }
      }
    }
    if (acceptedInvokeId) {
      const events = loadAuthoritativeEvents(path.join(runDir, 'events.jsonl'));
      const rejected = purpose === 'questioning' ? events.some(event => isDesignQuestioningWriteRecovery(event, label, acceptedInvokeId))
        : hasRestoredPhaseWriteViolation(events, acceptedInvokeId);
      if (rejected) {
        if (this.acceptedSessionInvokeId === acceptedInvokeId) this.acceptedSessionInvokeId = undefined;
        acceptedInvokeId = undefined;
      }
    }
    if (acceptedInvokeId && guard) {
      try {
      const issued = sessionExecutionForInvoke(runDir, acceptedInvokeId);
      const received = issued && acceptedSessionReport(runDir, issued);
      const request = issued?.request;
      const targets = (paths: readonly string[] | undefined) => [...paths ?? []].map(file => path.resolve(projectRoot, file)).sort();
       if (request && received && (construction || story || guard.options?.ownedPrefixes?.length) && request.purpose === requestPurpose && request.context.phase === label
        && request.context.runId === manifest.run_id && request.context.feature === manifest.feature
        && path.resolve(request.context.projectRoot) === path.resolve(projectRoot) && path.resolve(request.context.runDir) === runDir
         && (!labelOverride || (label === CONSTRUCTION_VERIFIER || knowledge
           ? sameVerifierAction(request.context.workInput?.material.segments) : request.context.workInput?.material.segments[0] === text))
         && (!story || publicationInvocationMatches(request, guard))
        && request.context.owner.run_id === token.run_id && (request.context.owner.owner_id === token.owner_id && request.context.owner.epoch === token.epoch
          || this.options.args?.includes('--adopt-session-transport') && request.context.owner.kind === 'session' && request.context.owner.epoch + 1 === token.epoch)
        && stableStringify(targets(request.snapshot_options?.ownedPrefixes)) === stableStringify(targets(guard.options?.ownedPrefixes))) {
        if (this.acceptedSessionInvokeId === acceptedInvokeId) this.acceptedSessionInvokeId = undefined;
        const saved = received.event.handoff_report
          ? readHandoffMaterial<{ post_snapshot?: ReturnType<typeof capturePhaseInvocationSnapshot> }>(runDir, received.event.handoff_report) : undefined;
        if (!request.pre_snapshot || !saved?.post_snapshot) return { started: false, ok: false, status: 'waiting', invokeId: request.invoke_id,
          detail: '本次原设计调用已交回但前/后像原件缺失；恢复该准确请求的归档后继续，不另派作者或猜测写入。' };
        const events = loadAuthoritativeEvents(path.join(runDir, 'events.jsonl'));
         const readonly = !independentDesign && label !== CONSTRUCTION_VERIFIER || verifiedReadonlyReturn(runDir, issued!, received.event, events);
         const authorSession = label === DESIGN_PUBLICATION_VERIFIER && publicationVerifierHasAuthorSession(events, received.event.provider_session_id);
         const completed = readonly && !authorSession && handbackInvocationCompleted(runDir, issued!, received.event, events);
         const status = authorSession || received.event.status === 'failed' && !completed ? 'failed' : received.report.status;
         const preflight = status === 'waiting' && managedDshPreflightDetail({ ...received.event, detail: received.report.details });
         const recheckKnowledge = !completed && !authorSession && !preflight && mayResignKnowledge(request.context.user_deadline_at)
           && rejectedExtensionVerifierKnowledgeDrift(runDir, issued!, received.event, received.report, saved.post_snapshot, events);
         let storyReviewAccess: DesignRepairInvokeOutcome['storyReviewAccess'];
         if (label === DESIGN_PUBLICATION_VERIFIER && completed) {
           let raw = '';
           try {
             const log = sessionToolEventsLogPath(runDir, issued!);
             if (log) raw = fs.readFileSync(log, 'utf8');
           } catch { /* Without the exact archived native stream only the independent report can support a viewing claim. */ }
           storyReviewAccess = storyReviewAccessForInvocation(request, received.event.provider_session_id, raw);
         }
        return { started: true, ok: completed,
           invokeId: request.invoke_id, status, detail: authorSession ? '独立 Story 审读实际使用了原作者会话，不能采信。'
             : preflight || (readonly ? received.report.details ?? status : '独立交回缺少无写入的当前前后像，不能采信。'),
           ...(recheckKnowledge ? { extensionSelectionChanged: true as const } : {}),
          ...(storyReviewAccess ? { storyReviewAccess } : {}),
          ...(preflight ? { skipped: true } : {}), output: preflight ? undefined : received.report.details ?? '', preSnapshot: request.pre_snapshot, postSnapshot: saved.post_snapshot,
          bindingSnapshot: readPhaseBinding(runDir, issued!, events) ?? undefined };
      }
      // A verifier return already consumed by the work-unit reader must never answer a later selection or final check.
      if (request?.context.phase === CONSTRUCTION_VERIFIER && this.acceptedSessionInvokeId === acceptedInvokeId) {
        this.acceptedSessionInvokeId = undefined;
      }
      } catch (error) {
        return { started: false, ok: false, status: 'waiting', invokeId: acceptedInvokeId,
          detail: `本次原设计调用 ${acceptedInvokeId} 的交回归档不可核实：${(error as Error).message}。保留草稿与原件，恢复准确归档后继续，不另派作者。` };
      }
    }
    if (guard?.evaluation) {
      const history = loadEventsJsonlStrict(path.join(runDir, 'events.jsonl')).events;
      const returned = [...history].reverse().find(event => event.type === 'agent_invoke_end' && 'purpose' in event && event.purpose === 'author'
        && event.invoke_id && !hasConfirmedPhaseWriteViolation(history, event.invoke_id)
        && invocationCompleted({ ...event, exitCode: event.exit_code }));
      const delivered = returned?.invoke_id ? executionRequestForInvoke(runDir, returned.invoke_id)?.request.context : undefined;
      const prior = guard.history?.at(-1);
      const feedback = prior?.disposition.completionBlocking ?? [];
      const progress = evaluateCompletionProgress({ previous: guard.history?.at(-1), current: guard.evaluation,
        history: guard.history, feedbackDelivered: guard.feedbackDelivered === true && feedback.length > 0
          && !!delivered && (workUnitFeedbackDelivered(delivered, { ...prior!.disposition, problems: feedback })
            ?? feedback.every(problem => delivered.instruction?.includes(renderCurrentDisposition({ ...prior!.disposition, problems: [problem] })))), authorReturned: !!returned });
      if (progress.halt && !explicitlyContinued) return { started: false, ok: false, status: 'waiting',
        detail: `no_progress_guard: 当前设计反馈已交付且作者真实交回，独立完成检查仍无改善；保全候选与原件，相关条件变化或用户明确继续后接回。\n${renderCurrentDisposition(guard.evaluation.disposition)}` };
      text += `\n当前全部未完项与真实依据：\n${renderCurrentDisposition(guard.evaluation.disposition)}`;
    }

    const events = loadAuthoritativeEvents(path.join(runDir, 'events.jsonl'));
    let adapter = manifest.adapter ?? 'generic';
    let pin = manifest.adapter_model_pin;
    if (independentDesign || label === CONSTRUCTION_VERIFIER) {
      const previousEnd = providerSessionId && [...events].reverse().find(event => event.type === 'agent_invoke_end'
        && event.provider_session_id === providerSessionId && event.phase === (label === DESIGN_PUBLICATION_VERIFIER ? label : REQUEST_EXPECTATIONS_PHASE));
      const previous = previousEnd || [...events].reverse().find(event => event.type === 'agent_invoke_start' && event.phase === label);
      let previousActor = previous?.invoke_id ? readExecutionRequestOriginal(runDir, previous.invoke_id, events)?.request.context : undefined;
      if (!previousActor && label === CONSTRUCTION_VERIFIER) {
        const source = originalDeliveryForManifest(projectRoot, manifest);
        const observations = source && readIndependentRequestExpectations(projectRoot, source);
        if (source && observations) previousActor = readExecutionRequestOriginal(path.resolve(projectRoot, source.report_dir), observations.invokeId)?.request.context;
      }
      let selectedAdapter = previousActor?.adapter ?? adapter;
      try {
        if (!previousActor) selectedAdapter = loadFrameworkLocalConfig(projectRoot)?.independent_verifier?.adapter ?? adapter;
        ({ adapter, pin } = independentVerifierSelection(projectRoot, manifest, previousActor));
      }
      catch (error) {
        const managed = selectedAdapter === 'deepseek-harness' && (story || manifest.unattended?.managed_execution_only);
        return { started: false, ok: false, status: 'waiting', ...(managed ? { skipped: true } : {}),
          detail: managed ? dshManagedPreflightFailure('verifier', error) : (error as Error).message };
      }
    }
    const activity = readOriginalDeliveryActivity(projectRoot, manifest) ?? readExecutionActivity(events);
    const timeoutMs = 0;
    const invokeId = `${label}-i${activity.calls + 1}`;
    const dir = path.join(runDir, 'phases', label, invokeId);
    if (label === DESIGN_PUBLICATION_AUTHOR && guard) guard = publicationInvocationGuard(guard, dir);
    const invocationText = guard?.storyTools?.scratch_dir ? `${text}\n\n本调用核准的临时位置：${guard.storyTools.scratch_dir}。` : text;
    const promptFile = path.join(dir, 'prompt.md');
    const kind = this.options.sessionHandoff || this.options.executor ? 'session' : 'process';
    const childEnv: Record<string, string> = { MAISON_GOAL_RUN_ID: manifest.run_id, MAISON_GOAL_ATTEMPT: invokeId, MAISON_GOAL_ATTEMPT_PHASE: label,
      ...(pin ? { [MAISON_GOAL_MODEL_PIN_ENV]: adapterModelBinding(pin)! } : {}) };
    if (backgroundSignal?.aborted) return { started: false, ok: false, status: 'waiting', detail: '原请求已取消；保留成果，不派发新调用。' };
    const executionInputs = workUnitExecutionInputs(manifest, requestPurpose, projectRoot, { phase: label, adapter });
    let prepared = this.prepareExecutionContext({ ...executionInputs, runId: manifest.run_id, feature: manifest.feature, workflowId: 'obligation-driven', track: 'full', chain: [label], phase: label,
      attemptId: invokeId, owner: { ...token, kind }, projectRoot, frameworkRoot, runDir, reportDir: manifest.report_dir,
       adapter, adapterModel: adapterModelBinding(pin), instruction: invocationText,
       workInput: { material: { purpose: requestPurpose, ...(guard?.imageInputs?.length ? { imageInputs: guard.imageInputs } : {}),
          ...(guard?.storyTools ? { storyTools: guard.storyTools } : {}),
         segments: [...guard?.material ?? [text], ...(guard?.evaluation ? [{
        acceptanceKey: guard.evaluation.acceptanceKey, inputs: guard.evaluation.inputs,
        disposition: dispositionFacts(guard.evaluation.disposition) }] : [])] }, evaluation: guard?.evaluation },
      runtimeFacts: { receiptRequired: false, resume: true, successor: false }, childEnv });
    if ('status' in prepared) return { started: false, ok: false, status: 'waiting', detail: prepared.details ?? '等待原设计调用的真实交回。' };
    if (retryTicket) {
      const request = retryTicket.request;
      const old = request.context;
      const pre = attendedResult?.postSnapshot;
      if (!guard || !pre || !request.write_boundary || old.owner.owner_id !== token.owner_id || old.owner.epoch !== token.epoch
        || old.adapter !== prepared.adapter || old.adapterModel !== prepared.adapterModel || old.user_deadline_at !== prepared.user_deadline_at
        || stableStringify(old.authority) !== stableStringify(prepared.authority)
        || label === CONSTRUCTION_VERIFIER && stableStringify(old.workInput) !== stableStringify(prepared.workInput)
        || (story && originalStoryGuard ? !publicationInvocationMatches(request, originalStoryGuard)
            : stableStringify(request.write_boundary.domains) !== stableStringify(guard.resolution.domains))) {
        return { started: false, ok: false, status: 'waiting', detail: '原失败票的模型、授权或当前工作材料已变化；保留原结果，等待核对原授权。' };
      }
      const suffix = sessionExecutionTransportInstructionSuffix(old, request.invoke_id);
      const originalText = old.instruction?.endsWith(suffix) ? old.instruction.slice(0, -suffix.length) : old.instruction;
      if (pre.failureReason) return { started: false, ok: false, status: 'waiting', detail: pre.failureReason };
      guard = story ? { ...guard, pre } : { ...guard, pre, resolution: request.write_boundary, options: request.snapshot_options };
      prepared = rebuildWorkUnitExecutionContext(story ? prepared : { ...prepared, workInput: old.workInput, instruction: originalText }, DSH_CONTEXT_WINDOW_REBUILD_REASON);
    }
    const resumeIndependent = !retryTicket && providerSessionId && supportsProviderSessionResume(prepared.adapter);
    const context = resumeIndependent ? { ...prepared, provider_session_id: providerSessionId } : prepared;
    text = context.instruction ?? text;
    fs.mkdirSync(dir, { recursive: true });
    fs.writeFileSync(promptFile, text);
    const boundary = guard ? { ...guard.resolution, executionRole: workUnitExecutionRole(context, requestPurpose),
      extensionControlRoot: workUnitExtensionControlRoot(projectRoot),
      feature: manifest.feature, phaseOrder: [], domains: guard.resolution.domains ?? [], diagnostics: [], unresolvedSourcePhases: [] } : null;
    const publish = () => {
      const issuedAt = new Date().toISOString();
      const payload = { context, invokeId, purpose: requestPurpose, issuedAt, timeoutMs,
        gateTimeoutMs: 0, cleanupReserveMs: 0, preSnapshot: guard?.pre ?? null, writeBoundary: boundary, snapshotOptions: guard?.options };
      const original = !this.options.sessionHandoff ? writePhaseExecutionRequestMaterial(payload) : undefined;
      emit({ type: 'agent_invoke_start', ts: issuedAt, phase: label, purpose: requestPurpose, invoke_id: invokeId, owner_id: token.owner_id, owner_epoch: token.epoch,
        ...(original ? { handoff_request: original.reference, attempt_id: context.attemptId } : {}),
        command: kind === 'session' ? 'phase_execute_request' : 'headless', effective_timeout_ms: timeoutMs });
      const issued = this.options.sessionHandoff ? issueSessionExecution({ ...payload, emit }) : undefined;
      return { original, issued };
    };
    const extensionControls = { signal: this.options.executionControls?.signal, deadline: context.user_deadline_at, selectionChanges: extension?.changes ?? 0,
      assertOwner: () => assertFencedOwner(runDir, token, 'extension_author_issue') };
    const publication = extension ? await publishExtensionAuthorRequest(extension.selection, publish, extensionControls)
      : knowledge ? await publishExtensionVerifierRequest(projectRoot, frameworkRoot, knowledge, publish, extensionControls)
        : { kind: 'issued' as const, value: publish() };
    if (publication.kind === 'changed') return { started: false, ok: false, extensionSelectionChanged: true, detail: '已选扩展材料已变化。' };
    if (publication.kind === 'stopped') return { started: false, ok: false, detail: publication.detail };
    const { original, issued } = publication.value;
    if (issued && this.options.sessionHandoff) {
      this.options.sessionHandoff.onRequest(issued);
      return { started: true, ok: false, handoff: true, detail: '原design owner真实请求已签发' };
    }
    const capability = loadGoalCapability(frameworkRoot, context.adapter);
    let containmentError: string | undefined; let containmentAlive = false; let childExited = false;
    let backgroundKill: (() => Promise<void>) | undefined;
    const binding = phaseBindingCapture(context, original);
    const executor = this.options.executor ?? new DetachedGoalPhaseExecutor(() => {
      if (!capability.valid || !capability.capability) throw new Error(capability.issues.join('; '));
      return { plan: resolveHeadlessInvokePlan(context.adapter, capability.capability,
        story && context.adapter === 'deepseek-harness' ? context.authority! : manifest.unattended, text,
        { PROMPT: text, PROMPT_FILE: promptFile, PROJECT_ROOT: projectRoot, FRAMEWORK_ROOT: frameworkRoot, FEATURE: manifest.feature, PHASE: label, SKILL_PATH: path.join(frameworkRoot, 'skills/reference/design-repair-unattended.md') }, context.adapterModel),
        cwd: projectRoot, options: { outputLogPath: path.join(dir, 'agent-output.log'), extraEnv: childEnv,
          ...(process.platform === 'win32' ? { containment: { runId: manifest.run_id, invokeId } } : {}),
          usageCapture: capability.capability.usage_capture, toolEventCapture: capability.capability.tool_event_provenance,
          beforeSpawn: binding.beforeSpawn,
          onActiveChild: ({ pid, kill }) => {
            if (backgroundSignal && !story) {
              backgroundKill = async () => { await kill(); };
              activeHarnessKill = backgroundKill;
            } else activeAgentKill = async () => { await kill(); };
            const token = `${manifest.run_id}/${invokeId}`;
            const ownership = process.platform === 'win32' ? bindGuardianOrKill(pid, token) : null;
            if (ownership && !ownership.ok) { containmentError = ownership.error; containmentAlive = ownership.stillAlive; return; }
            emit({ type: 'agent_process_bound', run_id: manifest.run_id, phase: label, invoke_id: invokeId, pid, token,
              ...(ownership?.ok ? { started_at_ms: ownership.identity.startedAtMs, executable: ownership.identity.executable } : {}), ...binding.fields() });
          }, onChildExit: () => {
            childExited = true;
            if (backgroundSignal && !story) { if (activeHarnessKill === backgroundKill) activeHarnessKill = null; }
            else activeAgentKill = null;
          } } };
    }, injectedInvokeAgent ?? invokeAgentHeadless);
    if (kind === 'session') renewSessionLease(runDir, token, this.options.leaseMs ?? 60_000);
    const controls = backgroundSignal ? { ...this.options.executionControls, signal: this.options.executionControls?.signal
      ? AbortSignal.any([this.options.executionControls.signal, backgroundSignal]) : backgroundSignal } : this.options.executionControls;
    const result = await this.executeExecutor(context, executor, controls);
    if (!backgroundSignal || story) activeAgentKill = null;
    if (containmentError && containmentAlive) return { started: true, ok: false, containmentUnresolved: true, detail: containmentError };
    const post = guard ? capturePhaseInvocationSnapshot(guard.resolution, guard.options) : undefined;
    const endEvent = { ...invocationEndFacts(result), type: 'agent_invoke_end', phase: label, purpose: requestPurpose, invoke_id: invokeId, status: result.status, exit_code: result.exitCode, command: result.command,
      duration_ms: result.duration_ms, timed_out: result.timed_out, provider_session_id: result.provider_session_id, interrupted: result.interrupted, nativeSessionRebuildReason: result.nativeSessionRebuildReason, readonly_enforced: result.readonly_enforced, readonly_diagnostic: result.readonly_diagnostic, completion_observed: result.completion_observed, terminal_failure_observed: result.terminal_failure_observed,
      silent_killed: result.silent_killed, skipped: result.skipped, kill_attempted: result.kill_attempted,
      terminal_error_excerpt: result.terminal_error_excerpt, ...(result.spawn_error ? { spawn_error: result.spawn_error } : {}) };
    const constructionAuthor = label === CONSTRUCTION_AUTHOR;
    const independent = independentDesign || label === CONSTRUCTION_VERIFIER;
    const recordSettlement = () => {
      if (childExited && !containmentError) emit({ type: 'agent_process_settled', run_id: manifest.run_id, phase: label, invoke_id: invokeId, exit_code: result.exitCode });
    };
    if (!independent && !constructionAuthor) emit(endEvent);
    if (!constructionAuthor) recordSettlement();
    const audit = path.join(dir, 'agent-events.jsonl');
    const authorSession = label === DESIGN_PUBLICATION_VERIFIER && publicationVerifierHasAuthorSession(loadAuthoritativeEvents(path.join(runDir, 'events.jsonl')), result.provider_session_id);
    const nativeAnswer = independentDesign && result.provider_session_id && !authorSession
      ? independentNativeFinal(fs.existsSync(audit) ? fs.readFileSync(audit, 'utf8') : result.stdout, context.adapter, context.adapterModel, result.provider_session_id)
      : undefined;
    const hardCli = resolveInvokeHardCliFailure(result);
    const preflight = managedDshPreflightDetail(result);
    const storyReviewAccess = label === DESIGN_PUBLICATION_VERIFIER && original && nativeAnswer && invocationCompleted(result)
      ? (executor instanceof DetachedGoalPhaseExecutor ? result.storyReviewAccess : undefined)
        ?? storyReviewAccessForInvocation(original.request, result.provider_session_id, fs.existsSync(audit) ? fs.readFileSync(audit, 'utf8') : result.stdout)
      : undefined;
    const outcome: DesignRepairInvokeOutcome = { started: true, invokeId,
      ok: invocationCompleted(result) && !containmentError && !hardCli && (!independentDesign || !!nativeAnswer), status: authorSession ? 'failed' : result.status,
      ...(preflight ? { skipped: true } : {}),
      ...(storyReviewAccess ? { storyReviewAccess } : {}),
      ...(!result.skipped && (purpose === 'questioning' || construction || story || publicationInquiry) ? { output: independentDesign ? nativeAnswer ?? undefined
        : label === DESIGN_PUBLICATION_AUTHOR ? readInvokeFinalText(result.stdout, path.join(dir, 'agent-output.log'), context.adapter) ?? result.details ?? ''
          : result.details ?? readInvokeFinalText(result.stdout, path.join(dir, 'agent-output.log'), context.adapter) ?? '' } : {}),
      detail: authorSession ? '独立 Story 审读实际使用了原作者会话，不能采信。' : containmentError ?? hardCli ?? result.details ?? `exit=${result.exitCode}`, preSnapshot: guard?.pre, postSnapshot: post,
      bindingSnapshot: original ? readPhaseBinding(runDir, original, loadAuthoritativeEvents(path.join(runDir, 'events.jsonl'))) ?? undefined : undefined };
    let writeWindowRejected = false;
    let recheckKnowledge = false;
    if (labelOverride && guard && boundary && post) {
      const events = loadAuthoritativeEvents(path.join(runDir, 'events.jsonl'));
      const snapshots = { pre: guard.pre, binding: outcome.bindingSnapshot ?? null, post };
      const windows = phaseWriteWindows(snapshots.pre, snapshots.binding, snapshots.post,
        constructionAuthor || boundary.executionRole === 'verifier' && observesVerifierExtensionManagement(label, guard.material ?? [])
          ? { projectRoot, phase: label, events, invokeId, owner: context.owner } : undefined);
      const violations = invocationWriteConflicts(boundary, windows, guard.options,
        readInvocationWritePaths(projectRoot, context.adapter, agentEventsLogPath(path.join(dir, 'agent-output.log'))),
        { phase: label, events, invokeId, ...(constructionAuthor ? { snapshots } : {}) });
      if (violations.length) {
        recheckKnowledge = independent && outcome.ok && result.exitCode === 0 && mayResignKnowledge(context.user_deadline_at)
          && !!original && onlyExtensionVerifierKnowledgeDrift(original.request, windows, post, violations);
        writeWindowRejected = true;
        outcome.ok = false;
        outcome.detail = '专用写作的签发输入或写界发生变化。';
        emit({ type: 'phase_write_violation', phase: label, invoke_id: invokeId,
          pre_snapshot: guard.pre.sha256, post_snapshot: post.sha256,
          violations: violations.map(item => ({ path: item.path, how: item.how, violation: item.violation, window: item.window,
            authority_confirmed: item.authority_confirmed, pre_sha256: item.preSha256, post_sha256: item.postSha256, owner: item.owner, roles: item.roles })) });
      }
      if (independent && !preflight && result.readonly_enforced !== true && (!hasReadonlySnapshotScope(original?.request) || !cleanReadonlyWriteWindow(windows))) {
        writeWindowRejected = true;
        outcome.ok = false;
        outcome.detail = windows.kind === 'unverifiable' ? windows.reason : '独立交回缺少无写入的当前前后像，不能采信。';
      }
      if (constructionAuthor && windows.kind === 'checked') {
        const writes = classifyPhaseInvocationChanges(boundary, label, windows.returned, { events, invokeId });
        emit({ type: 'phase_write_observed', phase: label, invoke_id: invokeId,
          pre_snapshot: guard.pre.sha256, post_snapshot: post.sha256, observed_count: writes.allowed.length,
          owned: violations.length ? [] : writes.allowed.map(write => ({ ...write, pre_sha256: write.preSha256, post_sha256: write.postSha256 })),
          observations: [...writes.observed, ...violations.length ? writes.allowed : []]
            .map(write => ({ ...write, pre_sha256: write.preSha256, post_sha256: write.postSha256 })) });
      }
      const resultBytes = JSON.stringify({ outcome }) + '\n';
      fs.writeFileSync(path.join(dir, 'design-result.json'), resultBytes, independent ? { flag: 'wx' } : undefined);
      if (independent) emit({ ...endEvent, independent_output_sha256: 'sha256:' + createHash('sha256').update(resultBytes).digest('hex') });
    } else recordDesignRepairInvocation(runDir, purpose, invokeId, outcome);
    if (constructionAuthor) {
      emit(endEvent);
      recordSettlement();
    }
    if ((construction || independentDesign || story) && !hardCli && !containmentError && !writeWindowRejected && !outcome.ok
      && !result.interrupted && !result.timed_out && recoverableProviderSessionFailure(context, result)) {
      const overflow = result.nativeSessionRebuildReason === DSH_CONTEXT_WINDOW_REBUILD_REASON;
      // The next write window starts at the work that actually survived the failed native session.
      const retryGuard = story && originalStoryGuard && post ? { ...originalStoryGuard, pre: post }
        : overflow && guard && post ? { ...guard, pre: post } : guard;
      const retryText = story ? originalStoryInstruction : overflow && !constructionAuthor ? rebuildWorkUnitExecutionContext(context, DSH_CONTEXT_WINDOW_REBUILD_REASON).instruction ?? text : text;
      return this.invokeDesignOwner(manifest, projectRoot, frameworkRoot, token, purpose, retryText, retryGuard, emit, true, undefined, label,
        undefined, backgroundSignal, extension);
    }
    return recheckKnowledge ? { ...outcome, extensionSelectionChanged: true } : outcome;
  }

  async constructWorkUnit(manifest: GoalRunManifest, projectRoot: string, frameworkRoot: string, token: RunFenceToken,
    emit: (event: Record<string, unknown>) => void, observation?: InitialDesignObservation, combination = false, force = false,
    publicationContext?: { feedback: PublicationFeedback; response?: PublicationResponse }) {
    const runDir = path.resolve(projectRoot, manifest.report_dir);
    const history = () => loadAuthoritativeEvents(path.join(runDir, 'events.jsonl'));
    const original = originalDeliveryForManifest(projectRoot, manifest) ?? (isInitialDesignManifest(manifest) ? manifest : undefined);
    const request = observation?.request?.prepared ?? (original ? readInitialDesignSource(projectRoot, frameworkRoot, original) : undefined);
    const pendingPublication = original && readPublicationFeedback(initialDesignRequestOptions(projectRoot, frameworkRoot, original), { includeAnswered: true });
    const publicationFeedback = publicationContext && pendingPublication?.feedback_invoke_id === publicationContext.feedback.feedback_invoke_id
      ? pendingPublication : !publicationContext && !combination && observation?.request ? pendingPublication : undefined;
    const identity = tryParseCuFeatureId(manifest.feature);
    const unit = identity ? loadCanonicalChangeUnit(projectRoot, identity.blueprintId, identity.changeUnitId) : undefined;
    const rootName = original?.feature ?? identity?.blueprintId ?? manifest.feature;
    const independent = original && readIndependentRequestExpectations(projectRoot, original);
    const sources = independent?.sources;
    const sourcePaths = sources ? requestSourceFiles(projectRoot, sources)
      : [...new Set([...(original ?? manifest).requirement_source_files ?? [], ...request?.sourceRefs ?? [], ...request?.materialSources ?? []])];
    const unitArtifact = unit ? asChangeUnitArtifact(unit.changeUnit) : undefined;
    const source = sources ? `用户原始来源（文字、参考图路径和缺失项）：\n${JSON.stringify(sources)}` : [`原始用户要求：\n${(original ?? manifest).requirement ?? ''}`,
      `来源原件 ${sourcePaths.join('、')}；真实用户裁决 ${request?.intake?.user_messages?.map(message => JSON.stringify(message)).join('\n') ?? ''}`,
      ...(request?.requestFile ? [`原请求材料 ${request.requestFile}`] : [])].join('\n');
    const readBlueprint = () => {
      try { return loadCanonicalBlueprint(projectRoot, rootName); } catch { return undefined; }
    };
    const blueprint = observation?.request?.frame === 'trivial' ? undefined : readBlueprint();
    const design = [blueprint ? `查阅当前蓝图 ${blueprint.canonicalPath} 和八章稿 ${blueprintReviewPath(projectRoot, rootName)}，按用户承诺核对设计。` : '',
      ...(unitArtifact ? [`当前正式 CU：${JSON.stringify(unitArtifact)}。按本单元约定处理；原请求完整内容只用于理解。`] : []),
    ].join('\n');
    const rel = (file: string) => path.relative(projectRoot, path.resolve(projectRoot, file)).replace(/\\/g, '/');
    const unitRoots = unitArtifact ? unitArtifact.touches.flatMap(touch => touch.write_refs
      .map(ref => ref.replace(/^planned:/, '').split('#', 1)[0]).filter(file => file && !file.includes(':'))) : [];
    const scope = !original && manifest.execution_scope
      ? loadEffectiveExecutionScope(projectRoot, manifest.feature, manifest.run_id, frameworkRoot) ?? manifest.execution_scope : undefined;
    const phases = original?.initial_design.requested_phases ?? scope?.phase_chain ?? manifest.phase_chain ?? [];
    const userTexts = sources?.flatMap(source => !source.continuation && source.text ? [source.text] : []);
    const userText = userTexts?.join('\n') ?? (original ?? manifest).requirement ?? '';
    const userPaths = authorRequestPaths(projectRoot, userText);
    const continuationText = sources?.flatMap(source => source.continuation && source.text ? [source.text] : []).join('\n');
    if (continuationText) userPaths.excluded.push(...authorRequestPaths(projectRoot, continuationText).excluded);
    const requestScopes = authorModuleScopes(projectRoot, frameworkRoot, rootName, (original ?? manifest).requirement ?? '', request, original, sources);
    userPaths.excluded.push(...requestScopes.flatMap(scope => scope.excludedPrefixes.map(dir => dir.replace(/\/$/, ''))));
    // A verification-only queue can belong to a delivery whose implementation is already satisfied or temporarily blocked.
    const completionPhases = scope ? executionCompletionPhases(scope) : phases;
    const verifyOnly = combination || (completionPhases.length > 0
      && completionPhases.every(phase => phase === 'compile' || isRequestVerificationPhase(phase))
      && !scope?.obligations.some(duty => duty.kind === 'implementation' && duty.applicability === 'required'));
    const restricted = new Set(deliveryToolExclusions((original ?? manifest).requirement ?? '', request?.intake, !verifyOnly || combination));
    const originalVerification = !!original && !combination && initialDesignVerificationOnly(original);
    const wantsBuilt = originalVerification && original.initial_design.verify_built_candidate_with_install === true;
    const buildGrant = wantsBuilt ? readBuiltCandidateInstallationGrant(request?.intake?.user.text ?? original.requirement ?? '', phases,
      original.requirement) : undefined;
    const verifyInstalled = originalVerification && !wantsBuilt && phases.includes('testing');
    const installedTarget = verifyInstalled ? readInstalledVerificationTarget([original.requirement ?? '', ...userTexts ?? []]) : undefined;
    const repairAuthorized = !verifyOnly;
    const intake = request?.intake;
    const structure = readProjectStructure(projectRoot, { frameworkRoot });
    const productRoots = requestBuildInputRoots(projectRoot, frameworkRoot, structure).map(rel);
    // Exclusions on their own are paths the user ruled out; only what a Scope opens also bounds everything else.
    const comparable = (file: string) => process.platform === 'win32' ? file.toLowerCase() : file;
    const pathWithin = (file: string, parent: string) => comparable(file) === comparable(parent) || comparable(file).startsWith(comparable(parent) + '/');
    const intersections = (left: string[], right: string[]) => [...new Set(left.flatMap(file => right.flatMap(limit => pathWithin(file, limit) ? [file]
      : pathWithin(limit, file) ? [limit] : [])))];
    const boundedScopes = requestScopes.filter(scope => scope.bounded);
    const scoped = boundedScopes.length > 0;
    const sourceDirs = scoped ? boundedScopes.map(scope => scope.allowedPrefixes.map(rel)).reduce(intersections) : structure.sourceRoots.map(rel);
    const unmapped = [...new Set(boundedScopes.flatMap(scope => scope.unmapped))];
    if (scoped && (unmapped.length || !sourceDirs.length)) {
      const places = unmapped.map(name => `${name}（${structure.locate(name).join('、') || '未找到'}）`).join('；');
      return { status: 'wait' as const, detail: `原请求的 Scope 限定了模块，但${places ? `${places} 在工程中没有唯一位置` : '其声明不可读或没有留下可改的模块'}。请更正 Scope，或在设计契约、模块卡写明 package_path 后重派；此前不放开其它目录。` };
    }
    // What the build reads participates in the candidate without opening writing authority.
    const deliveryRoots = productRoots.filter(file => file !== 'framework.config.json');
    const positiveTargets = (intake?.targets ?? []).map(rel).filter(file => !userPaths.excluded.some(excluded => pathWithin(file, excluded)));
    const explicitlyNamed = [...new Set([...intake?.explicit_targets ?? [], ...positiveTargets, ...userPaths.only].map(rel))];
    const wholeDelivery = releasesProductLayer({ unit: !!unit, original: !!original, verifyOnly, phases,
      intake: { ...intake, targets: explicitlyNamed } });
    const released = wholeDelivery && !scoped;
    const unrestrictedDelivery = released ? { requirementsRoot: relFeaturesDir(projectRoot), currentRequirement: rel(featureDir(projectRoot, manifest.feature)) } : undefined;
    const previous = unit && history().find(event => event.type === 'agent_invoke_start' && event.phase === CONSTRUCTION_AUTHOR && !!event.invoke_id);
    const allocated = previous && readExecutionRequestOriginal(runDir, previous.invoke_id)?.request.write_boundary?.domains
      .filter(domain => domain.kind === 'source' && domain.source === 'current authorized work unit').map(domain => domain.path);
    const scopedUnit = allocated ?? unitRoots.map(rel).filter(file => productRoots.some(root => pathWithin(file, root))
      || isProductTarget(projectRoot, frameworkRoot, file, explicitlyNamed, structure));
    const explicitTestWrites = !unit && !verifyOnly && request ? initialRequestTestWrites(projectRoot, frameworkRoot, request).map(rel) : [];
    const requested = unit ? scopedUnit : verifyOnly ? explicitlyNamed.length ? explicitlyNamed : sourceDirs
      : released ? [...sourceDirs, ...deliveryRoots] : wholeDelivery ? sourceDirs
        : observation ? initialRequestWriteTargets(projectRoot, frameworkRoot, observation, explicitTestWrites) : [...positiveTargets, ...sourceDirs];
    const limits = userPaths.only.length ? userPaths.only : explicitlyNamed.length ? explicitlyNamed : scoped ? sourceDirs : [];
    const namedTargets = [...requested.map(rel), ...unit ? [] : userPaths.only];
    const authorized = limits.length ? intersections(namedTargets, limits) : namedTargets;
    const targetFiles = [...new Set(scoped ? intersections(authorized, sourceDirs) : authorized)];
    if (requestScopes.length && unit && !verifyOnly && scopedUnit.length && !targetFiles.some(file => !userPaths.excluded.some(excluded => pathWithin(file, excluded)))) {
      return { status: 'wait' as const, detail: `当前 CU 登记的改动位置（${unitRoots.join('、')}）都不在原请求 Scope 许可的模块内。请修订 CU，或更正 Scope 后重派。` };
    }
    const direct = !verifyOnly && observation?.request?.frame === 'trivial';
    const execution = workUnitExecutionInputs(manifest, undefined, projectRoot);
    const currentProjection = () => {
      const current = direct ? undefined : readBlueprint();
      const currentUnit = identity && loadCanonicalChangeUnit(projectRoot, identity.blueprintId, identity.changeUnitId);
      return current && (currentUnit ? selectBlueprintSkillContent(current.blueprint, asChangeUnitArtifact(currentUnit.changeUnit))
        : selectBlueprintRequestContent(current.blueprint));
    };
    const { loadResolvedProfile, isPhaseDisabledByProfile } = require('../profile-loader') as typeof import('../profile-loader');
    const { isCapabilitySkipped, requestDeviceCaseStartGuidance, supportsRequestDeviceTests } = require('../capability-registry') as typeof import('../capability-registry');
    const profile = () => loadResolvedProfile(projectRoot, loadFrameworkConfig(projectRoot), frameworkRoot);
    const requiresDeviceUt = originalVerification && phases.includes('ut') && phaseRequiresDevice('ut', profile());
    const buildsForDeviceUt = requiresDeviceUt && buildGrant?.testModulesAuthorized;
    const hasCompiler = (!verifyOnly || combination || buildGrant?.permitsBuild)
      && !isCapabilitySkipped(profile(), 'coding.compile');
    const resolvedProfile = profile();
    const deviceAvailable = !isPhaseDisabledByProfile('testing', resolvedProfile) && supportsRequestDeviceTests(resolvedProfile);
    const allowedTools: WorkUnitToolOperation['operation'][] = (['compile', 'ut', 'testing'] as const).filter(tool => !restricted.has(tool)
      && (!verifyOnly || combination || phases.includes(tool) || tool === 'compile' && (phases.includes('testing') || buildsForDeviceUt))
      && (tool !== 'compile' || hasCompiler || phases.includes('compile'))
      && (tool !== 'testing' || deviceAvailable && (phases.includes('testing') || !direct && !!original && !!request?.requestFile)));
    const requiredTools = () => {
      const acceptance = currentProjection()?.acceptance as AcceptanceSpec | undefined;
      return (['compile', 'ut', 'testing'] as const).filter(tool => !restricted.has(tool) && (phases.includes(tool)
        || allowedTools.includes(tool) && (tool === 'compile' && (!verifyOnly || buildGrant?.permitsBuild)
          || tool === 'ut' && !!acceptance && collectUnitScopeIds(acceptance).length > 0
          || tool === 'testing' && !!acceptance && collectDeviceScopeIds(acceptance).length > 0)));
    };
    const { expectations, numbers, missing } = readWorkUnitExpectations(projectRoot, manifest.feature, manifest.run_id);
    if (!direct && !expectations.length) {
      return { status: 'wait' as const, detail: missing.join('；') || '原始请求的独立业务预期尚不可读。' };
    }
    const comparison = original && readIndependentDesignComparison(projectRoot, original);
    const comparisonFindings = comparison?.findings.filter(finding => numbers.includes(finding.expectation)) ?? [];
    const disputedDesign = comparison?.imageCorrectionProblems?.filter(problem => numbers.includes(problem.expectation));
    const designFeedback = comparisonFindings.filter(finding => !disputedDesign?.some(problem => problem.expectation === finding.expectation)).map(finding =>
      `${finding.design_ref} ${finding.difference}；可观察关闭条件 ${finding.close_condition}`);
    const designKnowledgeForAuthor = () => {
      if (!original || verifyOnly || direct || !comparison?.knowledgeFindings?.length) return undefined;
      const current = readIndependentDesignComparison(projectRoot, original);
      if (!current?.knowledgeCurrent || !current.knowledgeFindings.length) return undefined;
      const units = unitArtifact ? enumerateCanonicalChangeUnits(projectRoot, rootName).map(item => asChangeUnitArtifact(item.changeUnit)) : [];
      const findings = current.knowledgeFindings.filter(finding => {
        if (!unitArtifact) return !combination;
        const owning = units.filter(candidate => candidate.design_refs.some(ref => blueprintRefAddress(ref) === finding.design_ref));
        return owning.length === 1 && owning[0].change_unit_id === unitArtifact.change_unit_id;
      });
      return findings.length ? { comparison_invoke_id: current.invokeId, knowledge_findings: findings } : undefined;
    };
    const derivedWrites = [...(blueprint ? [rel(blueprint.canonicalPath), rel(blueprintReviewPath(projectRoot, rootName))] : []),
      ...(unit ? [rel(unit.canonicalPath)] : [])];
    const otherRunOriginals = released ? deliveryCycleView(projectRoot, manifest.feature, manifest.run_id).siblings.flatMap(run =>
      issuedToolOutputs(projectRoot, manifest.feature, run.runId, filterAuthoritativeEvents(run.events))) : [];
    const protectedPaths = [path.relative(projectRoot, frameworkRoot).replace(/\\/g, '/'), ...sourcePaths.map(file => rel(file.split('#')[0])),
      ...workUnitControlPaths(projectRoot), ...userPaths.excluded, ...otherRunOriginals, ...(released ? [rel(componentIndexPath(projectRoot))] : []),
      ...(request?.requestFile ? [rel(request.requestFile), ...(publicationFeedback ? [rel(path.join(path.dirname(request.requestFile), 'publication.json'))] : [])] : []),
      ...(publicationFeedback?.report_ref ? [publicationFeedback.report_ref] : [])].filter(value => value && value !== '.' && value !== '..' && !value.startsWith('../') && !path.isAbsolute(value));
    const writeTargets = targetFiles.filter(file => file && !file.startsWith('../') && !isAgentInstructionPath(file)
      && ![...protectedPaths, ...derivedWrites].some(protectedPath => pathWithin(file, protectedPath)));
    const isTest = (file: string) => /\.(?:test|spec)\.(?:[cm]?[jt]sx?|ets)$/i.test(file);
    // One module list for what the author may write and what may run, planned files included.
    let testModules: string[] | undefined;
    const unitModules = () => testModules ??= unitTestModules(projectRoot, frameworkRoot, writeTargets);
    const canTest = (file: string) => {
      try {
        const normalized = validateProjectRelativePath(projectRoot, file, 'unit test target');
        if (!isTest(normalized) || !fs.statSync(path.resolve(projectRoot, normalized), { throwIfNoEntry: false })?.isFile()) return false;
        if (writeTargets.some(target => pathWithin(normalized, target))) return true;
        return unitModules().some(module => pathWithin(normalized, module));
      } catch { return false; }
    };
    // A request that asks for UT gives the author its test files (user ruling 2026-12-08); derived per launch, outside the authority basis.
    // A released single result already holds its test locations inside the product layer.
    const mandatory = requiredTools();
    const testWrites = (released || verifyOnly || !mandatory.includes('ut') ? [] : explicitTestWrites.length
      ? explicitTestWrites.filter(file => !userPaths.only.length || userPaths.only.some(limit => pathWithin(file, limit))).map(file => ({ path: file, match: 'exact' as const }))
      : userPaths.only.length ? [] : requestedUnitTestWrites(projectRoot, frameworkRoot, unitModules(), isTest, mandatory))
      .filter(item => !protectedPaths.some(protectedPath => pathWithin(item.path, protectedPath)) && (!scoped || sourceDirs.some(dir => pathWithin(item.path, dir))));
    const testOnly = /(?:只|仅)(?:需|允许)?\s*(?:运行|执行|跑|测试|核验|验证)|\b(?:only\s+(?:run|execute|test|verify)|(?:run|execute|test|verify)\s+only)\b/iu;
    const testOnlyClauses = userText.split(/[。！？；;!?\r\n]/u).flatMap(clause => {
      const limit = testOnly.exec(clause);
      return limit ? [clause.slice(limit.index + limit[0].length)] : [];
    });
    const fixedTests = [...new Set([
      ...testOnlyClauses.flatMap(clause => [...namedRequestPaths(projectRoot, clause)]
        .filter(([, item]) => item.role === 'mentioned' && !item.write).map(([file]) => file)),
      ...originalVerification ? intake?.explicit_targets ?? [] : [],
    ].filter(isTest))];
    const namedTests = fixedTests.length ? fixedTests : (intake?.targets ?? []).filter(isTest);
    // Tools check what this candidate actually changed, or the released layer when its author changed nothing.
    const toolTargets = (tool: WorkUnitToolOperation) => releasedToolTargets(projectRoot, history(), tool, writeTargets);
    const authorAuthority = workUnitExecutionInputs(manifest, CONSTRUCTION_AUTHOR, projectRoot).authority;
    const managedExecutionOnly = authorAuthority?.managed_execution_only === true;
    // The author may run UT on its own tests through the same request entry the tools use; those reports only serve the
    // author's iteration, sit outside the candidate and are not observed as its writes (plan 0dad87e7 §6.1).
    const authorReports = mandatory.includes('ut') && request?.requestFile
      ? rel(path.join(namedStepReportDir(projectRoot, request.requestFile, 'ut'), `author-${manifest.run_id}`)) : undefined;
    const authorUtCommand = !managedExecutionOnly && authorReports ? `需要即席自查 UT 时，在本会话进入 ${JSON.stringify(path.join(frameworkRoot, 'harness'))} 目录后运行：npx ts-node harness-runner.ts --project-root ${JSON.stringify(projectRoot)} --request-file ${JSON.stringify(rel(request!.requestFile))} --phase ut --target <本次改动的源文件> --test-target <单测文件> --report-dir ${authorReports}/<序号>。该即席输出用于迭代。` : undefined;
    let deviceStepGuide = allowedTools.includes('testing') ? requestDeviceCaseStartGuidance(resolvedProfile) : undefined;
    if (allowedTools.includes('testing')) try {
      // The profile's device-testing references reach the verifier through the same skill knowledge channel as authors.
      const knowledge = assembleKnowledge({ projectRoot, frameworkRoot, skill: 'device-testing', role: 'verifier', subject: 'request' });
      const entries = knowledge.entries.filter(entry => entry.kind === 'profile-reference' && entry.path.includes('/device-testing/'));
      if (entries.length) deviceStepGuide = [deviceStepGuide,
        `设备步骤按当前 profile 真机测试参考写：\n${renderKnowledge({ entries, notices: [], extensionInstructions: '' }, false)}`].filter(Boolean).join('\n');
    } catch { /* Without readable references the verifier still has the step check's own reasons. */ }
    if (verifyInstalled) deviceStepGuide = [installedTarget
      ? `原请求只核验已安装包 ${installedTarget.bundle}${installedTarget.device ? `，设备 ${installedTarget.device}` : ''}${installedTarget.excludedDevices?.length ? `，排除设备 ${installedTarget.excludedDevices.join('、')}` : ''}。`
      : '原请求缺少可核验的已安装包身份。报告此项缺证，不能改用工程默认包。', deviceStepGuide].filter(Boolean).join('\n');
    if (wantsBuilt) deviceStepGuide = [buildGrant?.target
      ? `获准构建并覆盖安装当前候选 ${buildGrant.target.bundle}，仅核验。先用本单编译原件绑定完整 HAP。`
      : buildGrant?.detail, deviceStepGuide].filter(Boolean).join('\n');
    const installProvider = resolvedProfile.capabilities['device_test.install']?.provider;
    const authorTestingNeedsCompile = !originalVerification && !!installProvider && installProvider !== 'none'
      && !isCapabilitySkipped(resolvedProfile, 'device_test.install');
    const hasDeviceCheck = allowedTools.includes('testing') || allowedTools.includes('ut') && phaseRequiresDevice('ut', resolvedProfile);
    const selfCheck = !direct && !verifyOnly && allowedTools.length ? [
      '可选正式自查。在交回 JSON 的 tools 中列出仍需实跑的操作。框架在当时的候选上执行，带原件路径续回本会话供你查看，之后也供独立方核对。候选改动后需要按新候选验。无需自查时省略 tools。',
      ...(allowedTools.includes('compile') ? ['编译写 {"operation":"compile"}。'] : []),
      ...(allowedTools.includes('ut') ? ['UT 写 {"operation":"ut","test_targets":["项目相对单测路径"]}。原请求限定目标时，从获准文件中选择本次实际执行的文件。引用可定位、能分出对错的用例结果。'] : []),
      ...(allowedTools.includes('testing') ? ['真机写 {"operation":"testing","device_plan":[{"id":"TC-1","name":"用例名","precondition":"前置条件","steps":[{"一步":"一个对象"}],"expected":"可判定的预期"}]}。也可用 test_plan 指定现有计划，无蓝图时可附 cases 指定原用例。框架取最后一个操作前后的画面；纯观察用例取末屏。', deviceStepGuide] : []),
    ].filter(Boolean).join('\n') : '';
    const authorityBasis = stableStringify({ roles: authorAuthority,
      targets: [...writeTargets].sort(), excluded: [...restricted, ...userPaths.excluded].sort(), verifyOnly, repairAuthorized });
    const designRefs = unit && blueprint ? Object.fromEntries([...stableAddressIndex(blueprint.blueprint)].map(([ref, row]) =>
      [ref, createHash('sha256').update(stableStringify(row)).digest('hex')])) : undefined;
    const events = history();
    const retryAfter = explicitUserContinuation(force || this.options.args?.includes('--force-resume') === true, events)
      ? [...events].reverse().find(event => event.type === 'run_start')?.ts : undefined;
    const authorMethods = ['coding', ...mandatory.filter(tool => tool !== 'compile')];
    const verifierKnowledgeBasePhases = workUnitKnowledgeBasePhases(phases, verifyOnly, combination);
    const extensionContext: FeatureExtensionContext = { frameworkRoot, feature: manifest.feature, runId: manifest.run_id,
      requirement: (original ?? manifest).requirement, contracts: currentProjection()?.contracts as import('./utils/types').ContractsSpec | undefined };
    return runWorkUnitConstruction({
      projectRoot, frameworkRoot, runDir, feature: manifest.feature, runId: manifest.run_id, source, design,
      writeScope: [released
        ? `按原始需求改交付所需页面、路由、资源、测试和工程配置。当前授权范围 ${writeTargets.join('、')}。原始来源、框架、权限配置与正式记录受保护。`
        : `当前授权范围 ${writeTargets.join('、')}。${testWrites.length ? `本请求的单测可写 ${testWrites.map(item => item.match === 'prefix' ? `${item.path}/ 下的文件` : item.path).join('、')}。` : ''}原始来源、用户排除路径、权限配置和正式记录受保护。`,
        ...(derivedWrites.length ? ['可在原授权内修改蓝图和 CU 的派生文字。八章稿沿现有投影从蓝图再生。文稿变动只作记录。按原授权和独立判据交付产品，CU 文稿不扩大写权。'] : []),
        ...(managedExecutionOnly ? ['本请求只通过受管能力执行命令。当前会话不提供普通终端或即席命令。'] : []),
        ...(hasDeviceCheck ? ['应用安装、设备 UT 和应用级真机检查各按原授权的对象和操作范围执行。设备就绪和策略内恢复由受管入口处理。检查失败不授予设备维护权限。'] : []),
        ...(authorUtCommand ? [authorUtCommand] : []),
        ...(selfCheck ? [selfCheck] : []),
        ...(designFeedback.length ? [unit ? '独立设计对照中的本单事项及其关闭条件随施工核对。'
          : '独立设计对照中的本单事项按最终候选上的可观察行为关闭。涉及派生设计文字的调整可在授权内修订并在实现里落实。需要说明调整及原因时，沿现有 local_design 交回。', ...designFeedback] : [])].join('\n'),
      allowAuthor: !verifyOnly && !!writeTargets.length, allowRepair: repairAuthorized && !!writeTargets.length, verifyOnly: verifyOnly && !combination, direct, combination,
      ...(publicationFeedback ? { publicationFeedback, publicationResponse: publicationContext?.response
        ?? (!publicationFeedback.response_pending_owner ? publicationFeedback.response : undefined) } : {}),
      managedExecutionOnly,
      authorityBasis, designRefs, retryAfter, canTest, ownsDerivedDesign: !unit, deviceStepGuide, testTargetsFixed: fixedTests.length > 0,
      testTargets: namedTests,
      requestedTools: requiredTools, verifierKnowledgeBasePhases, allowedTools, authorTestingNeedsCompile, installedTestingBundle: verifyInstalled ? installedTarget?.bundle ?? null : undefined,
      deadline: execution.user_deadline_at, signal: this.options.executionControls?.signal,
      history, emit, yieldAtBoundary: () => yieldRuntimeHandoff(runDir, token, frameworkRoot, manifest.adapter ?? 'generic', emit),
      invoke: async (label, prompt, material, session) => {
        const writes = unresolvedPhaseWrites(projectRoot, history(), { feature: manifest.feature, frameworkRoot, runId: manifest.run_id });
        if (writes.size) return { started: false, ok: false, detail: `原调用写界冲突仍待恢复 ${[...writes.keys()].join('、')}。` };
        const author = label === CONSTRUCTION_AUTHOR;
        const issuedNumbers = material.expectation_numbers ?? numbers;
        const scopedDesignProblems = disputedDesign?.length ? readWorkUnitExpectations(projectRoot, manifest.feature, manifest.run_id)
          .designCorrectionProblems.filter(problem => issuedNumbers.includes(problem.expectation)) : undefined;
        // Author resource inputs come only from the signed user material. Tool
        // observations stay in the independent verification's evidence scope.
        const managedDshAuthor = author && managedExecutionOnly && manifest.adapter === 'deepseek-harness';
        let imageSources = sources;
        if (!imageSources && managedDshAuthor && original) {
          try { imageSources = independentRequestSources(projectRoot, original); }
          catch { /* Keep the original construction path when an image source cannot be signed. */ }
        }
        const userImageInputs = requestImageInputs(imageSources ?? []);
        const imageInputs = author ? (managedDshAuthor ? userImageInputs : [])
          : [...userImageInputs, ...('tools' in material ? material.tools.flatMap(tool =>
            workUnitToolCurrent(projectRoot, frameworkRoot, tool, false) ? [...workUnitDeviceScreenshots(projectRoot, tool, true).values()].map(({ path, sha256 }) => ({ path, sha256 })) : []) : [])];
        const runtimeExcluded = [manifest.report_dir, ...(author && authorReports ? [authorReports] : [])];
        for (let changes = 0; ; changes = Math.min(changes + 1, 4)) {
          const selection = author ? captureExtensionAuthorSelection(projectRoot, frameworkRoot) : undefined;
          const extension = author ? prepareWorkUnitExtensions(projectRoot, authorMethods, extensionContext) : undefined;
          const knowledge = !author && 'tools' in material ? readExtensionVerifierKnowledge(projectRoot, frameworkRoot,
            workUnitKnowledgePhases(verifierKnowledgeBasePhases, material)) : undefined;
          const authorKnowledgeFeedback = author ? designKnowledgeForAuthor() : undefined;
          const invocationMaterial = { ...material, ...(knowledge ? { extension_verifier_knowledge: knowledge } : {}), ...authorKnowledgeFeedback };
          const instruction = [prompt, ...comparison?.findingProblems ?? [], ...unresolvedDesignCorrectionFeedback(scopedDesignProblems, comparisonFindings),
            ...extension?.instructions ?? [], ...(knowledge ? [renderExtensionVerifierKnowledge(knowledge)] : []),
            ...(knowledge?.bindings.some(binding => binding.enabled) ? ['已签启用的工程知识可在 evidence 中引用原件的实际行号（#Lx-Ly）、逐字内容或 JSON Pointer，作为判断依据。产品判词还需当前候选源码或受管实跑原件的实际事实；扩展清单只供定位选择及来源。'] : []),
            ...(authorKnowledgeFeedback ? [`原设计独立方给出实际工程知识差距（按原有权责编修或有据回应，原用户编号不变）：\n${JSON.stringify(authorKnowledgeFeedback)}`] : [])].join('\n\n');
          const segments: unknown[] = [prompt, ...extension?.segments ?? [], invocationMaterial];
          const resources = author ? signedExtensionResourcePaths(label, segments) : knowledge ? extensionVerifierKnowledgeFiles(knowledge) : [];
          if (author && resources.length && !selection) {
            if (!captureExtensionAuthorSelection(projectRoot, frameworkRoot)) {
              return { started: false, ok: false, detail: '当前已选扩展的管理版本暂不可核实。' };
            }
            continue;
          }
          if (author) bindExtensionAuthorMaterials(selection, resources, segments);
          const immutableInputPaths = [...new Set([...protectedPaths, ...issuedToolOutputs(projectRoot, manifest.feature, manifest.run_id, history()), ...resources])];
          const resolution = {
            projectRoot, feature: manifest.feature, phaseOrder: [], diagnostics: [], unresolvedSourcePhases: [],
            executionRole: author ? 'author' as const : 'verifier' as const,
            protectedRoots: fs.readdirSync(projectRoot).filter(name => name !== '.git'), immutableInputPaths,
            ...(author ? { observeNewPaths: !limits.length, observedWritePaths: derivedWrites,
              excludedWritePaths: [manifest.report_dir, relFeatureFile(projectRoot, manifest.feature, 'goal-runs')],
              unrestrictedDelivery } : {}),
            domains: author ? constructionAuthorDomains(projectRoot, label, writeTargets, sourceDirs, testWrites, unrestrictedDelivery?.requirementsRoot) : [],
          };
          const snapshotOptions = { wholeProject: true, runtimeExcluded, includeFiles: immutableInputPaths, strictRead: true };
          const pre = capturePhaseInvocationSnapshot(resolution, snapshotOptions);
          if (pre.failureReason) return { started: false, ok: false, detail: pre.failureReason };
          if (author && blueprint && !unit && !direct && !verifyOnly) {
            const review = verifiedBlueprintReviewPreimage(projectRoot, rootName, pre);
            if (review) segments.splice(-1, 0, { blueprint_review_preimage: review });
          }
          const outcome = await this.invokeDesignOwner(manifest, projectRoot, frameworkRoot, token, author ? 'author' : 'questioning',
            instruction, { resolution, options: snapshotOptions, pre, material: segments, imageInputs }, emit, true, undefined, label,
            session, undefined, selection ? { selection, changes } : undefined);
          if (!outcome.extensionSelectionChanged) return outcome;
        }
      },
      runTool: (tool, candidate, invokeId, candidateInputs, compileForTesting, explicitSelection, freshObservation) => {
        assertFencedOwner(runDir, token, 'current_work_tool');
        const gap = (detail: string) => Promise.resolve({ operation: tool.operation, invoke_id: invokeId, successful: false, executed: false, evidence: [], detail });
        if (!allowedTools.includes(tool.operation)) return gap(tool.operation === 'testing' && !deviceAvailable && !restricted.has('testing') && phases.includes('testing')
          ? '当前 profile 未提供可执行的真机能力，原请求的设备核验仍缺证。' : '该操作不在本次核验范围。');
        const deviceUt = tool.operation === 'ut' && requiresDeviceUt;
        let pinnedInstalled;
        let sourceInstallTarget;
        if (originalVerification && (tool.operation === 'testing' || deviceUt)) {
          if (deviceUt && (!buildGrant?.target || !buildGrant.testModulesAuthorized)) {
            return gap('原用户未授权在核验对象上安装测试模块；设备 UT 缺证。');
          }
          const target = verifyInstalled ? installedTarget : buildGrant?.target;
          if (!target) return gap(buildGrant?.detail ?? '原请求未给出可可靠绑定的已安装对象，本次未触发设备操作。');
          const previous = history().filter(event => event.type === 'harness_start' && event.work_unit_evidence_tool)
            .map(event => 'work_unit_subject' in event ? event.work_unit_subject as ToolSubject : undefined)
            .map(subject => verifyInstalled ? subject?.installed_target : subject?.source_install_target)
            .find(saved => saved?.device);
          if (previous && (previous.bundle !== target.bundle || target.device && previous.device !== target.device)) {
            return gap('已有真机运行已绑定其它对象或设备，原核验不能切换目标。');
          }
          const { selectDeviceExecutionTarget } = require('./utils/device-readiness-gate') as typeof import('./utils/device-readiness-gate');
          const fixed = previous?.device ?? target.device;
          const selection = selectDeviceExecutionTarget({ projectRoot, sessionId: 'verification-' + manifest.run_id,
            env: { ...process.env, HARNESS_HDC_TARGET: fixed } });
          const device = selection?.target.serial;
          if (!device || fixed && device !== fixed || target.excludedDevices?.includes(device)) {
            return gap('无法唯一定位获准设备，本次不改投设备或替换安装。');
          }
          if (verifyInstalled) pinnedInstalled = { ...target, device };
          else sourceInstallTarget = { ...target, device, ...(buildGrant?.testModulesAuthorized ? { testModulesAuthorized: true as const } : {}) };
        }
        const outsideTests = tool.test_targets?.filter(file => !canTest(file));
        if (tool.operation === 'ut' && outsideTests?.length) return Promise.resolve({ operation: tool.operation, invoke_id: invokeId,
          successful: false, executed: false, evidence: [], detail: `本单元无法启动范围外或不可读的单测 ${outsideTests.join('、')}。` });
        return runWorkUnitTool({ projectRoot, frameworkRoot, runDir, runId: manifest.run_id, feature: manifest.feature,
          installedTarget: pinnedInstalled, sourceInstallTarget,
          originRequest: request?.requestFile && !direct ? rel(request.requestFile) : undefined,
          targets: released ? toolTargets(tool) : writeTargets, allowed: allowedTools, tool, candidate, candidateInputs, invokeId, compileForTesting, explicitSelection, freshObservation,
          deadline: execution.user_deadline_at, signal: this.options.executionControls?.signal, retryAfter, history,
          emit: event => emit({ ...event, owner_id: token.owner_id, owner_epoch: token.epoch }) });
      },
    });
  }

  private async continueRequestConstruction(manifest: InitialDesignGoalManifest, projectRoot: string, frameworkRoot: string,
    argv: minimist.ParsedArgs, observation: InitialDesignObservation, token: RunFenceToken,
    emit: (event: Record<string, unknown>, currentCompletion?: WorkUnitCompletion) => InitialDesignDeliveryProjection | undefined,
    stop: (reason: string, detail: string, disposition?: Record<string, unknown>) => number,
    finalizePublication?: () => Promise<number | DesignPublicationResult | undefined>): Promise<number | InitialDesignObservation> {
    const result = await this.constructWorkUnit(manifest, projectRoot, frameworkRoot, token, emit, observation, false, Boolean(argv['force-resume']))
      .catch(error => {
        if (!(error instanceof BlueprintContentError) || error.code !== 'authority_content_conflict') throw error;
        const current = readInitialDesignDelivery({ projectRoot, frameworkRoot, manifest });
        if (current.kind !== 'author' || !current.blueprintIssues?.some(issue => issue.message.includes(error.message))) throw error;
        return current;
      });
    if ('kind' in result) return result;
    if (result.status === 'handoff' || result.status === 'transferred') { runConcluded = true; return 3; }
    if ('publicationDesignNeeded' in result && result.publicationDesignNeeded) return observation;
    // A single result's author revises derived design itself (plan 0dad87e7 §4.1); only CU children return design work.
    if (result.status === 'wait') return stop(result.noProgress ? 'no_progress_guard' : 'executor_waiting', result.detail,
      { run_disposition: 'WAITING', run_wait_kind: result.waitKind ?? 'external' });
    if (initialDesignComparisonKnowledgePending(projectRoot, frameworkRoot, manifest)) return observation;
    if ('publicationResponse' in result && result.publicationResponse) {
      await submitPublicationResponse(initialDesignRequestOptions(projectRoot, frameworkRoot, manifest), result.publicationResponse);
    }
    const publishing = result.status !== 'verified' && !!finalizePublication;
    const engineeringKnowledgePending = () => readWorkUnitCompletion(projectRoot, manifest.feature, manifest.run_id)?.knowledgeRecheckNeeded === true;
    if (publishing && engineeringKnowledgePending()) return observation;
    const pendingPublication = result.status === 'verified' ? undefined : await finalizePublication?.();
    if (typeof pendingPublication === 'number') return pendingPublication;
    if (pendingPublication?.status === 'needs_owner') return observation;
    if (initialDesignComparisonKnowledgePending(projectRoot, frameworkRoot, manifest)) return observation;
    const afterPublication = publishing ? readWorkUnitCompletion(projectRoot, manifest.feature, manifest.run_id) : undefined;
    if (afterPublication?.knowledgeRecheckNeeded) return observation;
    const view = emit({ type: 'run_end', status: 'COMPLETED', completion_target: result.status === 'verified' ? 'verification' : 'request', detail: result.detail,
      ...(pendingPublication ? { publication: pendingPublication } : {}) }, afterPublication);
    if (view) writeInitialDesignGoalReport(projectRoot, path.resolve(projectRoot, manifest.report_dir), view);
    return 0;
  }

  private constructionDesignBrief(projectRoot: string, feature: string, feedback: WorkUnitDesignFeedback[]): DesignRepairBriefLike {
    const identity = tryParseCuFeatureId(feature);
    const blueprint = componentBlueprintPath(projectRoot, identity?.blueprintId ?? feature);
    const artifacts = [path.relative(projectRoot, blueprint).replace(/\\/g, '/')];
    if (identity) artifacts.push(path.relative(projectRoot, loadCanonicalChangeUnit(projectRoot, identity.blueprintId, identity.changeUnitId).canonicalPath).replace(/\\/g, '/'));
    return { class: 'B2', items: feedback.map(({ result, ref, attempted, reason }) => ({
      class: 'B2', check: 'construction:local-design', codes: [ref], artifacts,
      basis: [ref, result.expectation.source_ref, result.expectation.initial_state, result.expectation.action, result.expectation.expected_result,
        result.actual, ...result.evidence, attempted, reason].filter(Boolean).join('\n'),
      needs: [result.expectation.close_condition, '仅在本单当前授权与正式设计归属内修订必要技术决定。保留原始承诺、共享授权和其它单元责任。'],
    })) };
  }

  private async runCanonicalChild(child: GoalManifest, projectRoot: string, frameworkRoot: string,
    handoff: GoalPhaseRuntimeLaunchOptions['sessionHandoff'], force: boolean, publicationFeedback?: PublicationFeedback): Promise<number> {
    const runDir = path.resolve(projectRoot, child.report_dir);
    const history = () => loadAuthoritativeEvents(path.join(runDir, 'events.jsonl'));
    const prelude = handoff && inspectSessionExecutionBeforeRuntime({ runDir, requestPath: handoff.requestPath,
      report: handoff.report, forceTakeover: force });
    if (prelude?.reusable) { handoff!.onRequest(prelude.reusable); return 3; }
    const kind = handoff || this.options.executor ? 'session' : 'process';
    if (waitingForOtherHandoffOwner(runDir, child.run_id, kind)) { runConcluded = true; return 3; }
    const pending = prelude?.current && !prelude.accepted ? prelude.current : undefined;
    const pendingOwner = pending && readRunControl(runDir, child.run_id)?.owner;
    const resumeOwner = !!pendingOwner && pendingOwner.state !== 'released';
    acquireGoalLocks(projectRoot, relFeaturesDir(projectRoot), child.feature, {
      runId: child.run_id, reportDir: child.report_dir, runMode: 'authoritative', ownerKind: kind,
      explicitTakeover: force, ...(pending && resumeOwner ? { sessionRequest: pending } : {}), leaseMs: this.options.leaseMs,
    });
    const token = runControl!.token;
    const emit = (event: Record<string, unknown>) => appendEvent(child.report_dir, projectRoot, { ...event,
      run_id: child.run_id, owner_id: token.owner_id, owner_epoch: token.epoch });
    try {
      if (!acceptRuntimeHandoff(runDir, token, kind, emit)) { runConcluded = true; return 3; }
      if (pending && !resumeOwner) {
        handoff!.onRequest(resignSessionExecution(runDir, pending, token, emit));
        preserveSessionOwner = true;
        return 3;
      }
      if (pending) acceptSessionExecution({ runDir, issued: pending, emit, report: prelude?.report
        ?? { phase: pending.request.context.phase, status: 'failed', details: '原有执行时限已到。' } });
      if (kind === 'process' && process.platform === 'win32' && recoverRuntimeGuardians(history(), child.run_id, force, emit,
        (reason, detail) => emit({ type: 'run_end', status: 'HALTED', halt_reason: reason, error: detail }),
        (invokeId, phase) => observeReclaimedConstructionWrites(projectRoot, child, history(), invokeId, phase, emit))) return 1;
      emit({ type: 'run_start', session_started_at: new Date().toISOString(), manifest_identity_fields: computeManifestIdentityFields(child),
        phase_chain: [CONSTRUCTION_AUTHOR] });
      const runtime = new GoalPhaseRuntime({ ...this.options, sessionHandoff: handoff }, this.deliveryParent);
      const outcome = await runtime.constructWorkUnit(child, projectRoot, frameworkRoot, token, emit, undefined, false, force,
        publicationFeedback ? { feedback: publicationFeedback } : undefined);
      if (outcome.status === 'transferred') { runConcluded = true; return 3; }
      if (outcome.status === 'handoff') {
        preserveSessionOwner = true;
        return 3;
      }
      const status: GoalRunStatus = outcome.status === 'wait' ? 'HALTED' : 'CHAIN_SLICE_COMPLETED';
      if (outcome.design?.length) emit({ type: 'phase_halt', phase: CONSTRUCTION_AUTHOR,
        halt_reason: 'execution_scope_unresolved', design_authority: this.constructionDesignBrief(projectRoot, child.feature, outcome.design) });
      emit({ type: 'run_end', status, ...(outcome.status === 'wait' ? {
        halt_reason: outcome.design?.length ? 'execution_scope_unresolved' : outcome.noProgress ? 'no_progress_guard' : 'executor_waiting',
        error: outcome.detail, run_disposition: 'WAITING', run_wait_kind: 'external',
      } : { detail: outcome.detail, ...(outcome.status === 'verified' ? { completion_target: 'verification' } : {}) }) });
      return outcome.status === 'wait' ? 1 : 0;
    } finally { releaseAllLocks(); }
  }

  private async continueInitialDesignConstruction(manifest: InitialDesignGoalManifest, projectRoot: string, frameworkRoot: string, argv: minimist.ParsedArgs, observation: InitialDesignObservation, originalToken: RunFenceToken,
    emit: (event: Record<string, unknown>, currentCompletion?: WorkUnitCompletion, currentReadySet?: ChangeUnitReadySet) => InitialDesignDeliveryProjection | undefined,
    stop: (reason: string, detail: string, disposition?: Record<string, unknown>) => number,
    releaseOriginal: () => void, releaseController: () => void, externalChildWait?: DeliveryExternalWait,
    finalizePublication?: () => Promise<number | DesignPublicationResult | undefined>,
    publicationContext?: { feedback: PublicationFeedback; feature: string }): Promise<number | InitialDesignObservation> {
    const decision = observation.progression;
    if (!decision) return observation;
    const publicationRun = publicationContext && readOriginalDeliveryRuns(projectRoot, manifest).find(run =>
      run.manifest.feature === publicationContext.feature && run.manifest.run_id === readWorkUnitOwnedRuns(projectRoot, manifest).get(publicationContext.feature));
    const publicationReturn = publicationRun && publicationContext && readConstructionPublicationResponse(projectRoot,
      path.resolve(projectRoot, publicationRun.manifest.report_dir), publicationRun.events, publicationContext.feedback);
    const childResponse = publicationReturn?.response ?? (publicationContext?.feedback.response_pending_owner ? undefined : publicationContext?.feedback.response);
    const childCompletion = publicationRun && childResponse && readWorkUnitCompletion(projectRoot, publicationRun.manifest.feature, publicationRun.manifest.run_id);
    const childVerification = publicationRun && publicationContext && childResponse && readConstructionPublicationVerification(
      path.resolve(projectRoot, publicationRun.manifest.report_dir), publicationRun.events, publicationContext.feedback, childResponse,
      childCompletion?.candidateSha256, publicationReturn?.index);
    const publicationResponse = childResponse && childVerification && publicationRun!.events.slice(childVerification.index + 1).some(event =>
      event.type === 'run_end' && event.status === 'CHAIN_SLICE_COMPLETED') && childCompletion?.completionEligible ? childResponse : undefined;
    if (decision.action === 'ready_for_component_closure' && (!publicationContext || publicationResponse)) {
      const { expectations: combined, numbers: combinationNumbers } = readWorkUnitExpectations(projectRoot, manifest.feature, manifest.run_id);
      const publicationRecheck = !!publicationContext && !!publicationResponse && combined.length > 0;
      // The combination dispatch needs the current judgments; the formal assembly is checked below.
      const previous = !publicationRecheck && combined.length ? readWorkUnitConstructionEvidence(projectRoot, manifest.feature, manifest.run_id) : undefined;
      const observedResults = previous?.workUnitResults ?? [];
      const knowledgeRecheck = previous?.knowledgeRecheckNumbers?.some(number => combinationNumbers.includes(number));
      if (publicationRecheck || knowledgeRecheck || combined.some(expectation => !observedResults.some(result => result.status === 'satisfied'
        && stableStringify(result.expectation) === stableStringify(expectation)))) {
        const outcome = await this.constructWorkUnit(manifest, projectRoot, frameworkRoot, originalToken, emit, undefined, true, false,
          publicationContext && publicationResponse ? { feedback: publicationContext.feedback, response: publicationResponse } : undefined);
        if (outcome.status === 'handoff' || outcome.status === 'transferred') { runConcluded = true; return 3; }
        if (outcome.status === 'wait') return stop('executor_waiting', outcome.detail, { run_disposition: 'WAITING', run_wait_kind: 'external' });
      }
      if (initialDesignComparisonKnowledgePending(projectRoot, frameworkRoot, manifest)) return observation;
      let closure: ReturnType<typeof writeCanonicalComponentClosure>;
      try {
        assertFencedOwner(path.resolve(projectRoot, manifest.report_dir), originalToken, 'component_closure_writer');
        closure = writeCanonicalComponentClosure(projectRoot, manifest.feature);
      } catch (error) { return stop('executor_waiting', `正式组装工具尚未交回可核验原件：${(error as Error).message}`,
        { run_disposition: 'WAITING', run_wait_kind: 'external' }); }
      // The closure writer already re-read and validated the canonical assembly for the same run.
      const closureDisposition = closure.currentDisposition;
      const currentCompletion = closureDisposition && 'runId' in closureDisposition && closureDisposition.runId === manifest.run_id
        && 'workUnitResults' in closureDisposition ? closureDisposition as WorkUnitCompletion : undefined;
      const current = readInitialDesignCompletionDisposition({ projectRoot, frameworkRoot, manifest, currentCompletion });
      const closed = ['PASS', 'PASS_WITH_DEGRADATION'].includes(closure.closure.verdict)
        && closure.currentDisposition?.completionEligible !== false && !closure.issues.some(issue => issue.severity === 'BLOCKER');
      if (asRecord(current)?.knowledgeRecheckNeeded === true) return observation;
      if (!current.completionEligible || !closed) {
        const knowledge = closure.issues.filter(issue => issue.severity === 'BLOCKER' && issue.id.startsWith('component_closure_knowledge_'));
        if (knowledge.length) return { ...observation, issues: current.reasons, designRepair: { feature: manifest.feature,
          brief: { class: 'B1', items: knowledge.map(issue => ({ check: 'component-closure', codes: [issue.id], class: 'B1',
            artifacts: [path.relative(projectRoot, observation.blueprintPath).replace(/\\/g, '/')],
            basis: `${issue.path}: ${issue.message}\n当前责任与真实差额：${renderCurrentDisposition(current)}`,
            needs: ['原资产writer在原请求授权内先归位既有知识资产；P1 owner再补真实knowledge_refs，经原design preparation升CU指针后重跑closure。保留已批准结论与原验收，不新增决定，不写正式完成或组装原件。'] })) } } };
        return stop('executor_waiting', [renderCurrentDisposition(current), closure.currentDisposition && renderCurrentDisposition(closure.currentDisposition),
          ...closure.issues.map(issue => issue.message)].filter(Boolean).join('\n'), { run_disposition: 'WAITING', run_wait_kind: 'external' });
      }
      if (publicationResponse) await submitPublicationResponse(initialDesignRequestOptions(projectRoot, frameworkRoot, manifest), publicationResponse);
      const pendingPublication = await finalizePublication?.();
      if (typeof pendingPublication === 'number') return pendingPublication;
      if (pendingPublication?.status === 'needs_owner') return observation;
      if (finalizePublication && initialDesignComparisonKnowledgePending(projectRoot, frameworkRoot, manifest)) return observation;
      let afterPublicationReadySet: ChangeUnitReadySet | undefined;
      const afterPublication = pendingPublication && pendingPublication.status !== 'skipped'
        ? readWorkUnitCompletion(projectRoot, manifest.feature, manifest.run_id, undefined, readySet => { afterPublicationReadySet = readySet; }) : undefined;
      if (afterPublication?.knowledgeRecheckNeeded) return observation;
      const snapshot = emit({ type: 'run_end', status: 'COMPLETED', detail: '全部适用CU与正式组装原件已由同一当前完成事实核验。',
        ...(pendingPublication ? { publication: pendingPublication } : {}) }, afterPublication, afterPublicationReadySet);
      const report = snapshot ?? projectInitialDesignDelivery({ projectRoot, frameworkRoot, manifest });
      writeInitialDesignGoalReport(projectRoot, path.resolve(projectRoot, manifest.report_dir), report);
      return 0;
    }
    const resumePublication = publicationContext && !publicationResponse
      && (!decision.activeRun || decision.activeRun.featureId === publicationContext.feature);
    if (!resumePublication && decision.action !== 'resume_active' && (decision.action !== 'select_one' || !decision.selected)) {
      return stop('execution_scope_unresolved', decision.reasons.join('\n'));
    }
    if (resumePublication && !publicationRun) return stop('execution_scope_unresolved', '原 Story 反馈所指的 CU 尚无可核对的原请求施工 run。');
    const feature = resumePublication ? publicationContext.feature : decision.activeRun?.featureId ?? deriveChangeUnitFeatureId(manifest.feature, decision.selected!.change_unit_id);
    const related = readOriginalDeliveryRuns(projectRoot, manifest).filter(run => run.manifest.feature === feature);
    const existing = resumePublication ? publicationRun : decision.activeRun ? related.find(run => run.manifest.run_id === decision.activeRun!.runId) : related.at(-1);
    if ((resumePublication || decision.activeRun) && !existing) throw new Error('[initial-design] active CU belongs to another original request');
    const prepared = existing ? existing.manifest : (await import('./goal-mode-entry')).prepareGoalModeRun({
      projectRoot, frameworkRoot, feature, adapter: manifest.adapter ?? 'generic', requirement: manifest.requirement ?? '',
      deliveryOrigin: { feature: manifest.feature, run_id: manifest.run_id },
    }).manifest;
    if (isInitialDesignManifest(prepared)) throw new Error('[initial-design] canonical CU unexpectedly entered initial design');
    const child = rebindTaskModel(prepared, manifest.adapter_model_pin, projectRoot, true);
    if (liveFeatureLock(projectRoot, feature)) { runConcluded = true; return 3; }
    const childRunDir = path.resolve(projectRoot, child.report_dir);
    const reportPath = this.options.sessionHandoff?.requestPath;
    const relativeReport = reportPath ? path.relative(childRunDir, path.resolve(reportPath)) : '..';
    const handoff = this.options.sessionHandoff ? { ...this.options.sessionHandoff,
      ...(relativeReport.startsWith('..') || path.isAbsolute(relativeReport) ? { requestPath: undefined, report: undefined } : {}) } : undefined;
    releaseOriginal();
    let childCode: number;
    try { childCode = await this.runCanonicalChild(child, projectRoot, frameworkRoot, handoff, Boolean(argv['force-resume']), resumePublication ? publicationContext.feedback : undefined); }
    finally { releaseController(); }
    const executedChild = { feature, runId: child.run_id };
    if (childCode === 0 && !readWorkUnitCompletion(projectRoot, feature, child.run_id)?.completionEligible) childCode = 1;
    if (childCode === 0) return new GoalPhaseRuntime({ ...this.options, args: ['--feature', manifest.feature, '--resume', manifest.run_id, '--project-root', projectRoot, '--framework-root', frameworkRoot,
      ...inheritRunProcessArgs(argv)] }).run();
    if (childCode !== 3) {
      const family = readOriginalDeliveryActivity(projectRoot, manifest)!;
      const child = family.runs.find(run => run.manifest.feature === executedChild?.feature && run.manifest.run_id === executedChild.runId);
      if (child && resumePublication && publicationContext && readConstructionPublicationResponse(projectRoot,
        path.resolve(projectRoot, child.manifest.report_dir), child.events, publicationContext.feedback)?.designRequired) {
        return new GoalPhaseRuntime({ ...this.options, args: ['--feature', manifest.feature, '--resume', manifest.run_id,
          '--project-root', projectRoot, '--framework-root', frameworkRoot, ...inheritRunProcessArgs(argv)] }).run();
      }
      const end = child && resolveEffectiveRunEnd(child.events);
      const designFeedback = child && deliveryDesignHalt(child.events);
      if (designFeedback && readInitialDesignDelivery({ projectRoot, frameworkRoot, manifest }).designRepair) {
        // The original design request re-acquires its own fence and native author session.
        // A CU author never becomes a root designer by changing its invocation label.
        return new GoalPhaseRuntime({ ...this.options, args: ['--feature', manifest.feature, '--resume', manifest.run_id,
          '--project-root', projectRoot, '--framework-root', frameworkRoot, ...inheritRunProcessArgs(argv)] }).run();
      }
      return stop(end?.halt_reason ?? 'execution_scope_unresolved', end && 'error' in end && typeof end.error === 'string'
        ? end.error : '当前CU未完成，沿同一原始请求和该CU正式记录恢复。', {
        ...(end && 'recovery' in end ? { recovery: end.recovery } : {}),
        ...(end && 'run_disposition' in end ? { run_disposition: end.run_disposition } : {}),
        ...(end && 'run_wait_kind' in end ? { run_wait_kind: end.run_wait_kind } : {}),
        ...(end && 'halt_guidance' in end ? { halt_guidance: end.halt_guidance } : {}),
      });
    }
    return childCode;
  }

  async executeExecutor(
    context: WorkUnitExecutionContext,
    executor: GoalPhaseExecutor,
    controls: WorkUnitExecutionControls | undefined = this.options.executionControls,
  ): Promise<GoalPhaseExecutorResult> {
    setupSignalHandlers();
    validateWorkUnitExecutionContext(context);
    if (context.owner.owner_id !== 'dry-run') {
      assertFencedOwner(context.runDir, context.owner, 'runtime_pre_executor');
    }
    const observedControls = controls;
    const ownsControl = !activeExecutionControls;
    if (ownsControl) activeExecutionControls = observedControls;
    let result: GoalPhaseExecutorResult;
    const leaseMs = this.options.leaseMs ?? 60_000;
    const leaseHeartbeat = context.owner.kind === 'session' && !(featureLock && runControl?.dir === context.runDir)
      ? setInterval(() => {
        try { renewSessionLease(context.runDir, context.owner, leaseMs); }
        catch { observedControls?.cancel?.('原owner租约/写权无法续接，保留原调用并停止写入。'); }
      }, Math.max(250, Math.trunc(leaseMs / 3))) : null;
    try { result = await executor.execute(context, observedControls); }
    finally {
      if (leaseHeartbeat) clearInterval(leaseHeartbeat);
      if (ownsControl && activeExecutionControls === observedControls) activeExecutionControls = undefined;
    }
    if (context.owner.owner_id !== 'dry-run') {
      assertFencedOwner(context.runDir, context.owner, 'runtime_post_executor');
      const original = executionRequestForInvoke(context.runDir, context.attemptId)
        ?? executionRequestForInvoke(context.runDir, `${context.phase}-${context.attemptId}`);
      const rawPath = original ? path.resolve(context.runDir, path.dirname(original.reference.path), 'agent-events.jsonl') : undefined;
      const mismatch = result.model_binding_mismatch ?? modelMismatchInEvents(context.adapter, context.adapterModel,
        rawPath && fs.existsSync(rawPath) ? fs.readFileSync(rawPath, 'utf8') : result.stdout);
      if (mismatch) {
        appendEvent(context.reportDir, context.projectRoot, { type: 'pin_verify_mismatch', phase: context.phase,
          invoke_id: original?.request.context.attemptId === context.attemptId ? original.request.invoke_id : context.attemptId,
          adapter: context.adapter, pin: context.adapterModel, observed: mismatch });
        result = { ...result, status: 'waiting', exitCode: 1, completion_observed: false, terminal_failure_observed: true,
          model_binding_mismatch: mismatch, nativeSessionRebuildReason: undefined, details: mismatch + '；保留成果，等待恢复任务授权路由。' };
      }
    }
    const reason = controls?.signal?.reason;
    return typeof reason === 'string' && reason.startsWith('no_progress_guard:') ? { ...result, details: reason } : result;
  }
}

/**
 * 主入口。**导出供 runner 级集成测试直接调用**（配合 __testing_set* 注入缝）——
 * 生产路径仍由文件尾的 require.main 分支驱动，行为不变。
 */
export function main(options: GoalPhaseRuntimeLaunchOptions = {}): Promise<number> {
  return new GoalPhaseRuntime(options).run();
}

// 仅作为 CLI 入口直接执行时自跑 main()；被单测 import（buildPhasePrompt /
// 阶段运行时辅助函数）时不触发 CLI，避免解析 process.argv 与 process.exit。
export function runGoalPhaseRuntimeProcessCli(): void {
  process.on('exit', () => {
    // Backstop for any JS-observable exit (crash, process.exit) that didn't already
    // conclude — no-op once a run_end (normal or interrupted) was written.
    writeTerminalEvent('process_exit');
    releaseAllLocks();
  });

  void new GoalPhaseRuntime().run()
    .then((code) => {
      process.exit(code);
    })
    .catch((err) => {
      if (err instanceof CompactBlueprintOwnershipConflict) console.log(JSON.stringify(err.result, null, 2));
      else console.error((err as Error)?.message ?? err);
      writeTerminalEvent('uncaught_exception');
      releaseAllLocks();
      process.exit(1);
    });
}

if (require.main === module) {
  runGoalPhaseRuntimeProcessCli();
}
