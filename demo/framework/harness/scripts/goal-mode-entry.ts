import * as path from 'path';
import * as fs from 'fs';
import * as os from 'os';
import { adapterModelBinding, dshManagedPreflightFailure, independentVerifierSelection, launchModelPin } from './utils/adapter-model';
import { resolveInvokeHardCliFailure } from './utils/agent-invoke';
import { warnRetiredModelAlternatives } from './utils/framework-local-config';
import { readSessionExecution,acceptedSessionReport,acceptSessionExecution,normalizeSessionReport,inspectSessionExecutionBeforeRuntime,sessionRunMaterialPath,sessionReportInputPath,executionRequestForInvoke,observeSessionExecution,stopBoundExecution,sessionExecutionDeadlineMs,capturePhaseBinding,phaseBindingStarted,uncommittedSessionReport,type HandoffReference,type IssuedSessionExecution,type SessionExecutionReport } from './utils/session-execution-handoff';
import * as YAML from 'yaml';
import minimist from 'minimist';
import type {
InSessionPhaseRequestContext,
InSessionRoundOptions,
InSessionRoundResult,
GoalModeInSessionOptions,
} from './utils/goal-phase-runtime';
import { GoalPhaseRuntime,bindGuardianOrKill,launchGoalSessionDetach,resolveManifestIdentityBaseline } from './goal-phase-runtime';
import { CONSTRUCTION_AUTHOR, CONSTRUCTION_VERIFIER } from './utils/work-unit-construction';
import { readHandoffRequest, writeHandoffRequest, yieldRuntimeHandoff } from './utils/goal-handoff';
import { DESIGN_COMPARISON_PHASE, REQUEST_EXPECTATIONS_PHASE } from './utils/independent-request-observations';
import { readWorkUnitCompletion } from './utils/work-unit-completion';
import { AttendedGoalPhaseExecutor,DetachedGoalPhaseExecutor,createWorkUnitExecutionContext,observeWorkUnitProviderSession,workUnitExecutionInputs,workUnitExecutionRole } from './utils/goal-phase-executor';
import { loadEventsJsonl,loadAuthoritativeEvents,readSupersededAncestorRuns,resolveEffectiveRunEnd } from './utils/goal-runner-phase';
import { resolveHeadlessInvokePlan,resolveSessionBinary,extractProviderFinalText,readInvokeFinalText } from './utils/agent-invoke';
import { invocationCompleted,invocationEndFacts,managedDshPreflightDetail } from './utils/invocation-completion';
import { reconcileGuardianOwnership } from './utils/goal-containment-reconcile';
import { defaultProcessProbe } from './utils/device-session';
import { RUN_LOCK_NAME,tryAcquireLock,releaseLock,touchLock,readLockRecord,isLockStale,isPidAlive } from './utils/goal-run-lock';
import { projectCanonicalLifecycle } from './utils/goal-canonical-lifecycle';
import {
readRunControl,
ensureRunControl,
releaseRunOwner,
resumeIssuedSessionOwner,
renewSessionLease,
} from './utils/goal-run-control';
import { buildGoalManifestFromInput, loadGoalManifestFromRun, loadGoalManifestDefinition, loadGoalRunManifestFromRun, isInitialDesignManifest, isRepeatedRequirement, type InitialDesignGoalManifest, resolveRequirementInput, RUN_ADAPTER_PROVENANCES, type GoalManifest, type GoalRunManifest, type GoalBudget, type UnattendedContract, computeManifestIdentityFields, parseUserDeadlineAt, diffManifestIdentityFields, hasBuildInstallVerificationPhase, verificationInstallSwitchPresent, type AdapterModelPin, type RunAdapterProvenance } from './utils/goal-manifest';
import { assertGoalRunAttachable, createGoalRun, type RunContinuationDecision } from './utils/goal-run-creation';
import { loadLocalConfig } from './utils/framework-local-config';
import { relFeaturesDir } from '../config';
import { preparePhaseExtensionInputs } from './utils/extension-runtime';
import { assembleKnowledge,renderKnowledge } from './utils/knowledge-context';
import { readBoundInput } from './utils/capability-resolution';
import { loadGoalCapability,routeGoalCapability } from './utils/goal-adapter-capability';
import { assertGoalDeliveryCliOptions, designDeliveryNextStep, designSourceFrontDoorResult, explicitRequestVerificationPhases, prepareDesignDeliverySource, DesignDeliveryPreparationRequired } from './utils/design-delivery-entry';
import { CompactBlueprintOwnershipConflict } from './check-component-blueprint';
import { designPublicationSummary } from './utils/design-publication';
import { findInitialDesignRun,assertOriginalDeliveryEndpoint,assertExistingCompactRequestBlueprint,InitialDesignBirthBusy,prepareInitialDesignRun,projectInitialDesignDelivery,readDeliveredInitialDesign,initialDesignRequestOptions,readInitialDesignWriteEvents,resolveInitialDesignWriteRecovery } from './utils/initial-design-delivery';
import { unresolvedPhaseWrites } from './utils/phase-write-boundary';
import { applyManifestCliOverrides, validateManifestCliOverrides, resolveFinalModelPin } from './utils/goal-manifest-cli';
import { assertCanonicalDeliveryChild,originalDeliveryForManifest,readOriginalDeliveryRuns,resolveOriginalDeliveryExecution } from './utils/delivery-origin';
import { readRequestIntake,type RequestIntake } from './utils/request-intake';
import { DEFAULT_GOAL_WAIT_TIMEOUT_MS,goalStatusWaitCommand } from './utils/goal-status-wait';
export type { GoalModeInSessionOptions } from './utils/goal-phase-runtime';
export { deriveInSessionFingerprint } from './utils/goal-phase-runtime';

/** Host bridge: lifecycle progression is owned by GoalPhaseRuntime. */
export async function runGoalModeInSession(
  options: GoalModeInSessionOptions,
): Promise<InSessionRoundResult> {
  // Compatibility callers used to pre-acquire the session fence. Release it before entering
  // the canonical runtime, which owns acquisition, progression and terminal release itself.
  try { releaseRunOwner(options.runDir, options.token); } catch { /* already released */ }
  return runGoalModeHostBridge({
    projectRoot: options.projectRoot,
    frameworkRoot: options.frameworkRoot,
    feature: options.manifest.feature,
    runId: options.manifest.run_id,
    adapter: options.adapter,
    runMode: 'attended',
    executePhase: options.executePhase,
    authorization: options.authorization,
    leaseMs: options.leaseMs,
    onRound: options.onRound,
  });
}
export interface PrepareGoalModeRunOptions {
  externalRequest?: Awaited<ReturnType<typeof prepareDesignDeliverySource>>;
  projectRoot: string;
  frameworkRoot: string;
  feature: string;
  runId?: string;
  supersede?: string[];
  adapter: string;
  adapterSource?: RunAdapterProvenance;
  requirement: string;
  /** plan c4e8a1f7 T2：--requirement-file 来源列表（goal-mode-entry 与 goal-runner 同源解析） */
  requirementSourceFiles?: string[];
  sessionRef?: string;
  userDeadlineAt?: string;
  startPhase?: string;
  endPhase?: string;
  forceFresh?: boolean;
  budgetOverride?: boolean;
  autonomyAuthorized?: boolean;
  requestedResults?: string[];
  requestedPhases?: string[];
  verificationOnly?: boolean;
  verifyBuiltCandidateWithInstall?: true;
  budget?: GoalBudget;
  unattended?: UnattendedContract;
  adapterModelPin?: AdapterModelPin;
  modelOverride?: boolean;
  deliveryOrigin?: GoalManifest['delivery_origin'];
  dependencyPolicy?: GoalManifest['dependency_policy'];
  minimumAssurance?: GoalManifest['minimum_assurance'];
  preAuthorizedMutations?: GoalManifest['pre_authorized_mutations'];
}

/** harness/scripts → framework root；standalone 与 consumer 的目录层级一致。 */
export function defaultGoalModeFrameworkRoot(scriptDir = __dirname): string {
  return path.resolve(scriptDir, '..', '..');
}

/** Create the persisted manifest/control skeleton for a fresh attended run. */
export function prepareGoalModeRun(options: PrepareGoalModeRunOptions): {
  manifest: GoalRunManifest;
  manifestPath: string;
  runDir: string;
  /** plan 4e6fb3b6 §7：本次 prepare 走了哪条路（新开 = 新出生；重新接入 = 返回既有 run，宿主照常以它的 run id 附着）。 */
  continuation: RunContinuationDecision;
} {
  if (options.deliveryOrigin) {
    assertCanonicalDeliveryChild(options.projectRoot, options.feature, options.deliveryOrigin);
    const origin = loadGoalRunManifestFromRun(options.projectRoot, options.deliveryOrigin.run_id, { feature: options.deliveryOrigin.feature });
    if (!isInitialDesignManifest(origin)) throw new Error('[goal-mode-entry] delivery origin is not an original design request');
    assertGoalRunAttachable(options.projectRoot, origin);
    if (origin.requirement !== options.requirement || origin.adapter !== options.adapter) throw new Error('[goal-mode-entry] child cannot replace original requirement or adapter');
    options = { ...options, requirementSourceFiles: origin.requirement_source_files, userDeadlineAt: origin.user_deadline_at, unattended: origin.unattended,
      adapterSource: typeof origin.adapter_provenance === 'string' && (RUN_ADAPTER_PROVENANCES as readonly string[]).includes(origin.adapter_provenance) ? origin.adapter_provenance as RunAdapterProvenance : undefined,
      adapterModelPin: origin.adapter_model_pin, modelOverride: true,
      dependencyPolicy: origin.dependency_policy, minimumAssurance: origin.minimum_assurance, preAuthorizedMutations: origin.pre_authorized_mutations };
    const child = buildGoalManifestFromInput({
      ...origin, initial_design: undefined, feature: options.feature, run_id: options.runId, report_dir: undefined,
      adapter: options.adapter, requirement: options.requirement, delivery_origin: options.deliveryOrigin,
      start_phase: CONSTRUCTION_AUTHOR, end_phase: CONSTRUCTION_AUTHOR, chain_override: [CONSTRUCTION_AUTHOR],
    }, { projectRoot: options.projectRoot, featuresDir: relFeaturesDir(options.projectRoot) });
    const existing = path.resolve(options.projectRoot, child.report_dir, 'manifest.json');
    if (fs.existsSync(existing)) {
      const manifest = loadGoalRunManifestFromRun(options.projectRoot, child.run_id, { feature: child.feature });
      if (isInitialDesignManifest(manifest) || manifest.delivery_origin?.feature !== origin.feature
        || manifest.delivery_origin.run_id !== origin.run_id || manifest.requirement !== origin.requirement || manifest.adapter !== origin.adapter) {
        throw new Error('[goal-mode-entry] existing CU run belongs to a different original request');
      }
      assertGoalRunAttachable(options.projectRoot, manifest);
      const runDir = path.dirname(existing);
      ensureRunControl(runDir, child.run_id);
      const started = loadAuthoritativeEvents(path.join(runDir, 'events.jsonl')).some(event => event.type === 'run_start');
      return { manifest, manifestPath: existing, runDir, continuation: { kind: 'rejoin', explicit: true,
        runId: child.run_id, started, reason: '接回原请求已存在的正式变更单元运行' } };
    }
    const continuation: RunContinuationDecision = { kind: 'fresh', explicit: false, reason: '正式变更单元承接原需求的准入与交付责任' };
    const { manifestPath } = createGoalRun({ projectRoot: options.projectRoot, frameworkRoot: options.frameworkRoot,
      manifest: child, chain: [CONSTRUCTION_AUTHOR], continuation });
    const runDir = path.resolve(options.projectRoot, child.report_dir);
    ensureRunControl(runDir, child.run_id);
    return { manifest: child, manifestPath, runDir, continuation };
  }
  const feature = options.feature.trim();
  const adapter = options.adapter.trim();
  const requirement = options.deliveryOrigin ? options.requirement : options.requirement.trim();
  if (!feature || !adapter || !requirement.trim()) {
    throw new Error('--prepare-run requires --feature, --adapter, and --requirement');
  }
  const checks = explicitRequestVerificationPhases(options);
  if (options.verificationOnly && !checks.length) throw new Error('只核验现有对象须选明 review、ut 或 testing。');
  if (options.verifyBuiltCandidateWithInstall && (!options.verificationOnly || !hasBuildInstallVerificationPhase(checks))) {
    throw new Error('--verify-built-candidate-with-install 要求新的正式 ut 或 testing 独立核验请求。');
  }
  if (!options.verificationOnly && checks.length) {
    throw new Error('[goal-mode-entry] 单项核验使用原 request 入口准备，不复用完整交付 run。');
  }
  const initial = findInitialDesignRun({ projectRoot: options.projectRoot, feature });
  if (initial && !options.supersede?.length) {
    assertOriginalDeliveryEndpoint(initial, options.verificationOnly ? checks : [], options.verifyBuiltCandidateWithInstall,
      options.unattended?.managed_execution_only);
  }
  const next = initial ? null : designDeliveryNextStep({ ...options, feature });
  if (next && next.type !== 'design_preparation_required') throw new DesignDeliveryPreparationRequired(next);
  if (!initial && !next) throw new Error('[goal-mode-entry] 请从原始需求发起新版交付，或使用具名专项入口。');
  const prepared = prepareInitialDesignRun({ ...options, feature, ...(options.verificationOnly ? { requestedPhases: checks } : {}),
    sessionRef: (next?.materials.session_ref ?? options.sessionRef?.trim()) || undefined,
    ...(options.externalRequest?.intake && !options.externalRequest.originRequest
      ? { sourceRequestFile: path.relative(options.projectRoot, options.externalRequest.requestFile).replace(/\\/g, '/') } : {}) });
  const continuation: RunContinuationDecision = prepared.created
    ? prepared.continuation ?? { kind: 'fresh', explicit: false, reason: '原始请求进入共同交付' }
    : { kind: 'rejoin', explicit: false, runId: prepared.manifest.run_id, started: true, reason: '接回同一原始请求的交付' };
  return { ...prepared, continuation };
}

export interface GoalModeHostBridgeOptions {
  sessionRef?: string;
  sessionHandoff?: import('./goal-phase-runtime').GoalPhaseRuntimeLaunchOptions['sessionHandoff'];
  overrideManifest?: boolean;
  onScopeRevision?: import('./goal-phase-runtime').GoalPhaseRuntimeLaunchOptions['onScopeRevision'];
  projectRoot: string;
  frameworkRoot: string;
  feature: string;
  runId: string;
  adapter: string;
  runMode?: string;
  executePhase: InSessionRoundOptions['executePhase'];
  authorization?: InSessionRoundOptions['authorization'];
  leaseMs?: number;
  forceTakeover?: boolean;
  onRound?: (result: InSessionRoundResult) => void;
}

/**
 * `differs` 时逐条列出差异字段（磁盘候选 vs 本次生成）——只做呈现，不改写任何文件。
 * 扁平路径比较，避免让用户对着两段 YAML 自己找。
 */
export function describeCandidateDifference(disk: unknown, generated: unknown): string[] {
  const flatten = (value: unknown, prefix: string, out: Map<string, string>): void => {
    if (value && typeof value === 'object' && !Array.isArray(value)) {
      for (const [key, child] of Object.entries(value as Record<string, unknown>)) flatten(child, prefix ? `${prefix}.${key}` : key, out);
      return;
    }
    out.set(prefix || '(root)', JSON.stringify(value));
  };
  const left = new Map<string, string>();
  const right = new Map<string, string>();
  flatten(disk, '', left);
  flatten(generated, '', right);
  const lines: string[] = [];
  for (const [key, value] of right) {
    const had = left.get(key);
    if (had === undefined) lines.push(`${key}: 磁盘候选缺少（本次生成=${value}）`);
    else if (had !== value) lines.push(`${key}: 磁盘=${had} ≠ 本次生成=${value}`);
  }
  for (const key of left.keys()) if (!right.has(key)) lines.push(`${key}: 仅磁盘候选有（本次生成已不含）`);
  return lines.slice(0, 20);
}

export function assertAttendedRunMode(runMode: string | undefined): void {
  if (runMode?.trim() !== 'attended') {
    throw new Error('[goal-mode-entry] attended attach requires --run-mode attended');
  }
}

export function buildPhaseExecuteRequest(
  context: InSessionPhaseRequestContext,
  recommendation: unknown,
): {
  type: 'phase_execute_request'; run_id: string; phase: string; attempt_id: string;
  owner_id: string; owner_epoch: number; recommendation: unknown;
} {
  return {
    type: 'phase_execute_request',
    run_id: context.runId,
    phase: context.phase,
    attempt_id: context.attemptId,
    owner_id: context.ownerId,
    owner_epoch: context.ownerEpoch,
    recommendation,
  };
}

/**
 * Host-facing production bridge: resolves the persisted run, acquires a fenced
 * session epoch, and invokes the canonical in-session loop. Hosts provide only
 * the adapter's isolated phase callback; they never construct tokens or loops.
 */
export async function runGoalModeHostBridge(
  options: GoalModeHostBridgeOptions,
): Promise<InSessionRoundResult> {
  // Caller declaration is only a startup assertion. It is deliberately not persisted as mode state.
  assertAttendedRunMode(options.runMode);
  let manifest = loadGoalManifestFromRun(options.projectRoot, options.runId, {
    feature: options.feature,
    featuresDir: relFeaturesDir(options.projectRoot),
  });
  // 出生契约必须在 owner CAS 前成立；attach 永不补造 run_created。
  assertGoalRunAttachable(options.projectRoot, manifest);
  const callerAdapter = options.adapter.trim();
  if (!callerAdapter || callerAdapter !== manifest.adapter) {
    throw new Error(
      `[goal-mode-entry] attach adapter mismatch: caller=${callerAdapter || '<empty>'}, manifest=${manifest.adapter}`,
    );
  }
  const adapter = manifest.adapter;
  const attendedRoute = routeGoalCapability(
    loadGoalCapability(options.frameworkRoot, adapter),
    'attended',
  );
  if (attendedRoute.kind !== 'in_session') {
    throw new Error(`[goal-mode-entry] attended capability route 非法：${attendedRoute.reason}`);
  }
  let runDir = path.resolve(options.projectRoot, ...manifest.report_dir.split('/'));
  const hasExecutionStart = loadEventsJsonl(path.join(runDir, 'events.jsonl'))
    .some((event) => event.type === 'run_start');
  const executor = new AttendedGoalPhaseExecutor(async (context) => {
    const outcome = await options.executePhase(
      context.phase,
      { action: 'run_phase', phase: context.phase, instruction: context.instruction ?? '' },
      {
        runId: context.runId,
        phase: context.phase,
        attemptId: context.attemptId,
        ownerId: context.owner.owner_id,
        ownerEpoch: context.owner.epoch,
      },
    );
    return outcome;
  });
  const runtime = new GoalPhaseRuntime({
    onScopeRevision: options.onScopeRevision,
    sessionHandoff: options.sessionHandoff,
    args: [
      hasExecutionStart ? '--resume' : '--attach-created', manifest.run_id,
      '--feature', manifest.feature,
      '--adapter', adapter,
      '--foreground-ok',
      '--runtime-executor', 'attended',
      '--runtime-owner', 'session',
      '--project-root', options.projectRoot,
      '--framework-root', options.frameworkRoot,
      ...(options.sessionRef ? ['--session-ref', options.sessionRef] : []),
      ...(options.forceTakeover ? ['--force-resume'] : []),
      ...(options.overrideManifest ? ['--override-manifest'] : []),
    ],
    ownerKind: 'session',
    executor,
    authorization: options.authorization ?? { mode: 'goal_mode' },
    ...(options.leaseMs !== undefined ? { leaseMs: options.leaseMs } : {}),
  });
  const priorEventCount = loadEventsJsonl(path.join(runDir, 'events.jsonl')).length;
  const invocationStartedAt = new Date().toISOString();
  const exitCode = await runtime.run();
  const changedRun = runtime.lastRunId && runtime.lastRunId !== manifest.run_id;
  if (runtime.lastRunId && runtime.lastRunId !== manifest.run_id) {
    manifest = loadGoalManifestFromRun(options.projectRoot, runtime.lastRunId, { feature: options.feature });
    runDir = path.resolve(options.projectRoot, manifest.report_dir);
  }

  const rawEvents = loadEventsJsonl(path.join(runDir, 'events.jsonl'));
  const currentEvents = changedRun
    ? rawEvents.filter(event => typeof event.ts === 'string' && event.ts >= invocationStartedAt)
    : rawEvents.slice(priorEventCount);
  const canonical = projectCanonicalLifecycle(currentEvents);
  const lastVerdict = [...canonical].reverse().find((event) => event.type === 'phase_verdict');
  const lastHalt = [...canonical].reverse().find((event) => event.type === 'phase_halt');
  const rawHalt = [...currentEvents].reverse().find(event => event.type === 'phase_halt') as Record<string, unknown> | undefined;
  const haltDetail = [rawHalt?.detail, rawHalt?.halt_guidance].find(value => typeof value === 'string' && value.trim()) as string | undefined;
  const lastEnd = [...currentEvents].reverse().find(event => event.type === 'run_end') as Record<string, unknown> | undefined;
  const completed = exitCode === 0 && (lastEnd?.status === 'CHAIN_SLICE_COMPLETED'
    || !currentEvents.length && [...rawEvents].reverse().find(event => event.type === 'run_end')?.status === 'CHAIN_SLICE_COMPLETED');
  const waiting = lastHalt?.type === 'phase_halt' && lastHalt.halt_reason === 'executor_waiting'
    && (!lastEnd || lastEnd.halt_reason === 'executor_waiting');
  const terminalFailure = !waiting && (lastEnd?.status === 'HALTED' || lastEnd?.status === 'INTERRUPTED');
  const terminalDetail = [lastEnd?.error, haltDetail, lastEnd?.halt_reason, lastEnd?.reason]
    .find((value): value is string => typeof value === 'string' && !!value.trim())?.slice(0, 1200);
  const phase = lastVerdict?.type === 'phase_verdict'
    ? lastVerdict.phase
    : lastHalt?.type === 'phase_halt'
      ? lastHalt.phase
      : manifest.start_phase;
  const outcome = terminalFailure
    ? { status: 'failed' as const, phase, details: terminalDetail }
    : lastVerdict?.type === 'phase_verdict'
    ? {
        status: lastVerdict.verdict === 'PASS' ? 'passed' as const : 'failed' as const,
        phase,
        details: lastVerdict.halt_reason,
      }
    : lastHalt?.type === 'phase_halt'
      ? { status: 'waiting' as const, phase, details: haltDetail?.slice(0, 1200) ?? lastHalt.halt_reason }
      : undefined;
  const result: InSessionRoundResult = {
    run_id: manifest.run_id,
    exit_code: exitCode,
    status: completed
      ? 'reconciled'
      : waiting
        ? 'waiting'
        : exitCode === 0
          ? 'executed'
          : 'fused',
    assessment: null,
    outcome,
    ...(exitCode !== 0 ? { waiting_item: terminalDetail ?? lastHalt?.halt_reason ?? 'runtime halted' } : {}),
    ...(exitCode !== 0 && (lastEnd || rawHalt) ? { recovery: {
      reason: String(lastEnd?.halt_reason ?? lastEnd?.reason ?? rawHalt?.halt_reason ?? '') || undefined,
      ...(rawHalt?.probe ? { probe: rawHalt.probe } : {}),
      guidance: terminalDetail,
    } } : {}),
    status_line: `feature=${manifest.feature} | phase=${phase} | runtime=canonical | exit=${exitCode}${terminalFailure ? ` | ${lastEnd?.status}: ${terminalDetail ?? ''}` : ''}`,
  };
  options.onRound?.(result);
  return result;
}

export function parseSessionReportResult(value: string, runDir: string, expectedInputPath: string): SessionExecutionReport {
  let text = value;
  if (value.startsWith('@')) {
    const file = sessionRunMaterialPath(runDir, path.resolve(runDir, value.slice(1)));
    if (file !== sessionRunMaterialPath(runDir, expectedInputPath)) throw new Error('[session-handoff] report input is not the current request result file');
    text = fs.readFileSync(file, 'utf8').replace(/^\uFEFF/, '');
  }
  return normalizeSessionReport(JSON.parse(text));
}

function resolveOriginalDeliveryRequest(projectRoot: string, original: InitialDesignGoalManifest, requestPath: string): IssuedSessionExecution {
  const file = path.resolve(requestPath);
  const raw = JSON.parse(fs.readFileSync(file, 'utf8')) as { context?: { feature?: string; runId?: string; runDir?: string } };
  if (!raw.context?.feature || !raw.context.runId) throw new Error('[session-handoff] invalid delivery request');
  const current = loadGoalRunManifestFromRun(projectRoot, raw.context.runId, { feature: raw.context.feature });
  const inDelivery = isInitialDesignManifest(current)
    ? current.feature === original.feature && current.run_id === original.run_id
    : readOriginalDeliveryRuns(projectRoot, original).some(run => run.manifest.feature === current.feature && run.manifest.run_id === current.run_id);
  if (!inDelivery) throw new Error('[session-handoff] request belongs to another original delivery');
  if (!isInitialDesignManifest(current)) assertCanonicalDeliveryChild(projectRoot, current.feature, original);
  const runDir = path.resolve(projectRoot, current.report_dir);
  if (path.resolve(raw.context.runDir ?? '') !== runDir) throw new Error('[session-handoff] delivery request location mismatch');
  const issued = readSessionExecution(runDir, file);
  if (!issued) throw new Error('[session-handoff] request has no signed execution');
  return issued;
}

export function goalHarnessCommand(frameworkRoot: string, script: string, args: string[]): string {
  const quote = (value: string): string => `'${value.replace(/'/g, process.platform === 'win32' ? "''" : "'\\''")}'`;
  const harness = path.join(frameworkRoot, 'harness');
  const argv = [process.execPath, path.join(harness, 'node_modules/ts-node/dist/bin.js'), '--transpile-only', '--project', path.join(harness, 'tsconfig.json'),
    path.join(harness, 'scripts', script), ...args];
  return `${process.platform === 'win32' ? '& ' : ''}${argv.map(quote).join(' ')}`;
}

function goalSessionCommand(options: Pick<GoalModeHostBridgeOptions, 'authorization' | 'overrideManifest' | 'sessionRef'>,
  context: Pick<GoalModeHostBridgeOptions, 'projectRoot' | 'frameworkRoot' | 'feature' | 'runId' | 'adapter'>, ...action: string[]): string {
  return goalHarnessCommand(context.frameworkRoot, 'goal-mode-entry.ts', ['--feature', context.feature, '--run-id', context.runId,
    '--adapter', context.adapter, '--run-mode', 'attended', '--project-root', context.projectRoot, '--framework-root', context.frameworkRoot,
    ...(options.authorization ? ['--authorization-mode', options.authorization.mode,
      ...(options.authorization.through_phase ? ['--through-phase', options.authorization.through_phase] : [])] : []),
    ...(options.authorization?.autonomyAuthorized ? ['--authorize-autonomy'] : []), ...(options.overrideManifest ? ['--override-manifest'] : []),
    ...(options.sessionRef ? ['--session-ref', options.sessionRef] : []), ...action]);
}

function executionActionCommands(options: Pick<GoalModeHostBridgeOptions, 'authorization' | 'overrideManifest' | 'sessionRef'>,
  issued: IssuedSessionExecution, requestAdapter = issued.request.context.adapter): Record<string, string> {
  const context = issued.request.context;
  const request = path.resolve(context.runDir, issued.reference.path);
  return { execute_command: goalSessionCommand(options, context, '--request', request, '--execute-request'),
    observe_command: goalSessionCommand(options, context, '--request', request, '--observe'),
    interrupt_command: goalSessionCommand(options, context, '--request', request, '--interrupt'),
    next_command: goalSessionCommand(options, { ...context, adapter: requestAdapter }, '--next') };
}

function executionClaimStatus(issued: IssuedSessionExecution) {
  const lock = readLockRecord(path.join(issued.request.context.runDir, RUN_LOCK_NAME));
  const running = lock?.run_id === issued.request.context.runId && !isLockStale(lock)
    && (lock.hostname !== os.hostname() || isPidAlive(lock.pid));
  return running ? { status: 'execution_running', status_line: '原请求已有实际执行者，使用 observe_command 观察交回。' }
    : { status: 'execution_required', status_line: '执行原件返回的 execute_command；调用交回后沿原 next_command 继续正式验收。' };
}

const foregroundWaiting = '前台只等待或汇报当前真实状态。受管文件由有写权的专用执行请求处理。';

type GoalTransportChoice = NonNullable<RequestIntake['control']['transport']> & { originalVerified: boolean };

function goalTransportSelection(options: Pick<GoalModeHostBridgeOptions, 'projectRoot' | 'frameworkRoot' | 'sessionRef'>,
  manifest: GoalRunManifest): GoalTransportChoice | undefined {
  let previous: RequestIntake | undefined;
  if (isInitialDesignManifest(manifest)) {
    const carrier = initialDesignRequestOptions(options.projectRoot, options.frameworkRoot, manifest);
    const file = path.resolve(options.projectRoot, carrier.requestFile);
    if (fs.existsSync(file)) try {
      const saved = JSON.parse(fs.readFileSync(file, 'utf8'));
      if (saved.origin_request === carrier.originRequest) previous = saved.intake_context;
    } catch { /* No readable carrier can authenticate a previous choice. */ }
  }
  try {
    const intake = readRequestIntake({ ...options, sessionRef: previous?.session_ref ?? options.sessionRef, previous });
    const namesOriginal = (source: RequestIntake): boolean => !!source.user.text.trim() && isRepeatedRequirement(manifest.requirement, source.user.text)
      || manifest.requirement_source_files?.some(file => source.user.text.includes(file)) === true;
    // The original design carrier links a native user message to this run even when the manifest uses a requirement summary.
    const originalVerified = !!previous || namesOriginal(intake);
    if (previous) {
      try {
        const live = readRequestIntake(options);
        const identifiesRun = live.user.text.includes(manifest.run_id);
        if (live.session_id === intake.session_id && live.user.line > intake.user.line
          && (namesOriginal(live) || identifiesRun) && live.control.transport) {
          return { ...live.control.transport, originalVerified: true };
        }
      } catch { /* The preserved same-request native message still applies. */ }
    }
    if (intake.control.transport) {
      return { ...intake.control.transport, originalVerified };
    }
  } catch { /* Keep the recorded transport when there is no verifiable native request. */ }
  return undefined;
}

function goalDeliveryAuthorization(manifest: GoalRunManifest, authorization: GoalModeHostBridgeOptions['authorization'],
  selection: GoalTransportChoice | undefined): GoalModeHostBridgeOptions['authorization'] {
  const fullDelivery = isInitialDesignManifest(manifest) || manifest.execution_scope?.completion_target === 'feature';
  if (fullDelivery && selection?.mode === 'unattended' && selection.originalVerified
    && (!authorization || authorization.mode === 'goal_mode' && !authorization.through_phase)) {
    return { mode: 'goal_mode', autonomyAuthorized: true };
  }
  return authorization;
}


function requestRuntimeTransport(runDir: string, runId: string, fromEpoch: number, target: 'process' | 'session'): void {
  const current = readHandoffRequest(runDir);
  if (current?.run_id === runId && current.from_epoch === fromEpoch && current.target_owner_kind === target
    && (current.status === 'consumed' || current.status === 'pending' && Date.parse(current.expires_at) > Date.now())) return;
  writeHandoffRequest(runDir, { run_id: runId, from_epoch: fromEpoch, target_owner_kind: target });
}

async function detachFromGoalMode(options: Parameters<typeof runGoalModeSessionStep>[0], manifest: GoalRunManifest,
  selection: GoalTransportChoice | undefined): Promise<Record<string, unknown> | null> {
  if (manifest.adapter !== options.adapter) throw new Error('[goal-mode-entry] attach adapter mismatch');
  const runDir = path.resolve(options.projectRoot, manifest.report_dir);
  const execution = isInitialDesignManifest(manifest) ? resolveOriginalDeliveryExecution(options.projectRoot, manifest) : undefined;
  const actualRunDir = execution?.runDir ?? runDir;
  const actualRunId = execution?.manifest.run_id ?? manifest.run_id;
  const owner = execution?.control?.owner ?? readRunControl(actualRunDir, actualRunId)?.owner;
  const wait = { run_id: manifest.run_id, feature: manifest.feature,
    wait_command: goalStatusWaitCommand(options.projectRoot, options.frameworkRoot, manifest.feature, manifest.run_id),
    wait_timeout_ms: DEFAULT_GOAL_WAIT_TIMEOUT_MS };
  if (owner?.kind === 'process' && owner.state === 'active'
    && (owner.hostname !== os.hostname() || typeof owner.pid === 'number' && isPidAlive(owner.pid))) {
    if (selection?.originalVerified && selection.mode === 'attended') {
      const route = routeGoalCapability(loadGoalCapability(options.frameworkRoot, options.adapter), 'attended', { requireHandoff: true });
      const detail = route.kind === 'halt' ? route.reason : '当前实际执行者会在下一安全边界保存交回并释放原 owner。';
      if (route.kind !== 'halt') requestRuntimeTransport(actualRunDir, actualRunId, owner.epoch, 'session');
      return { type: 'goal_session_result', status: 'waiting', detail, ...wait, next_command: goalSessionCommand(options, options, '--next') };
    }
    return { type: 'goal_detach_result', detached: true, status: 'execution_running', ...wait, status_line: foregroundWaiting };
  }
  const events = loadAuthoritativeEvents(path.join(runDir, 'events.jsonl'));
  const recentTransport = [...execution?.events ?? events].reverse().find(event => event.type === 'phase_start' && 'driver' in event
    || event.type === 'agent_invoke_start' && event.handoff_request && !!event.command);
  const lastWasDetached = recentTransport?.type === 'agent_invoke_start' ? recentTransport.command !== 'phase_execute_request'
    : recentTransport?.driver === 'detached';
  const transport = selection?.originalVerified ? selection.mode : undefined;
  const mailbox = readHandoffRequest(actualRunDir);
  if (!transport && mailbox?.run_id === actualRunId && mailbox.target_owner_kind === 'session' && mailbox.status === 'consumed') return null;
  if (transport !== 'unattended' && (transport || !lastWasDetached)) return null;
  const lastEnd = resolveEffectiveRunEnd(events);
  if (lastEnd && (isInitialDesignManifest(manifest) ? lastEnd.status === 'COMPLETED' && projectInitialDesignDelivery({ ...options, manifest }).complete
    : ['COMPLETED', 'CHAIN_SLICE_COMPLETED'].includes(String(lastEnd.status)))) {
    return { type: 'goal_detach_result', ...wait, startup: { state: 'terminal', status: lastEnd.status } };
  }
  const cap = loadGoalCapability(options.frameworkRoot, options.adapter);
  const route = routeGoalCapability(cap, 'unattended', { unattendedPreflightOk: true,
    requireHandoff: owner?.kind === 'session' && owner.state === 'active' });
  const oneShotDsh = process.platform === 'win32' && options.adapter === 'deepseek-harness' && !!process.env.DSH_SESSION_ID
    && path.basename(process.env.DSH_PROFILE_DIR ?? '').toLowerCase() === 'headless';
  const resumeCommand = goalSessionCommand(options, options, '--next');
  const waiting = (detail: string) => ({ type: 'goal_detach_result', detached: false, status: 'waiting', ...wait, resume_command: resumeCommand,
    detail: `${detail}；保留原 run 与待领请求，在同 adapter 具备受管可执行器的环境接回。`, status_line: foregroundWaiting });
  const fallback = async (detail: string) => {
    if (!cap.valid || !resolveSessionBinary(options.adapter).binary || !adapterModelBinding(manifest.adapter_model_pin)) return waiting(detail);
    try {
      const step = await runGoalModeSessionStep({ ...options, sessionFallback: true });
      return { ...step, transport_fallback: `${detail}；会话继续使用同一适配器的已签专用命令，推进依赖前台存活。` };
    } catch (error) { return waiting(`${detail}。会话接续条件未满足：${(error as Error).message}`); }
  };
  if (route.kind === 'halt') return fallback(route.reason);
  const authorization = goalDeliveryAuthorization(manifest, options.authorization, selection);
  const args = ['--project-root', options.projectRoot, '--framework-root', options.frameworkRoot, '--feature', manifest.feature,
    '--resume', manifest.run_id, '--detach', '--adopt-session-transport',
    ...(authorization ? ['--authorization-mode', authorization.mode,
      ...(authorization.through_phase ? ['--through-phase', authorization.through_phase] : [])] : []),
    ...(authorization?.autonomyAuthorized ? ['--authorize-autonomy'] : []), ...(options.overrideManifest ? ['--override-manifest'] : [])];
  let receipt: Record<string, unknown>;
  try { receipt = await launchGoalSessionDetach(args); }
  catch (error) { return waiting((error as Error).message); }
  const startup = receipt.startup as { state?: string; detail?: string } | undefined;
  if (startup?.state === 'failed' && startup.detail?.startsWith('child spawn failed:')) return fallback(startup.detail);
  return { ...wait, ...receipt, ...(oneShotDsh && (startup?.state === 'ready' || startup?.state === 'alive_timeout') ? {
    detached: false, requires_foreground: true,
    transport_fallback: '本次由程序执行同一已签请求。当前 Windows DSH headless 结束前台会回收其进程；请保持当前对话并执行 wait_command。',
  } : {}), status_line: foregroundWaiting };
}

export async function runGoalModeSessionStep(options: Omit<GoalModeHostBridgeOptions, 'executePhase' | 'sessionHandoff'> & {
  requestPath?: string; report?: SessionExecutionReport; action?: 'execute' | 'observe' | 'interrupt'; sessionFallback?: boolean;
}): Promise<Record<string, unknown>> {
  if (options.action) return runGoalExecutionAction(options);
  assertAttendedRunMode(options.runMode);
  const deliveryManifest = loadGoalRunManifestFromRun(options.projectRoot, options.runId, { feature: options.feature });
  const currentOriginal = originalDeliveryForManifest(options.projectRoot, deliveryManifest);
  if (currentOriginal && (currentOriginal.run_id !== options.runId || currentOriginal.feature !== options.feature)) {
    return runGoalModeSessionStep({ ...options, feature: currentOriginal.feature, runId: currentOriginal.run_id });
  }
  if (!isInitialDesignManifest(deliveryManifest) && deliveryManifest.delivery_origin) {
    return runGoalModeSessionStep({ ...options, feature: deliveryManifest.delivery_origin.feature, runId: deliveryManifest.delivery_origin.run_id });
  }
  if (isInitialDesignManifest(deliveryManifest) && !options.requestPath && !options.report) {
    if (deliveryManifest.adapter !== options.adapter) throw new Error('[goal-mode-entry] attach adapter mismatch');
    const delivered = readDeliveredInitialDesign({ ...options, manifest: deliveryManifest });
    if (delivered) {
      const { view, detail } = delivered;
      const status = view.status === 'COMPLETED' ? 'completed' : 'fused';
      const exitCode = status === 'completed' ? 0 : 1;
      return { type: 'goal_session_result', run_id: deliveryManifest.run_id, exit_code: exitCode,
        report_dir: path.resolve(options.projectRoot, deliveryManifest.report_dir),
        result: { status, ...(detail ? { detail } : {}), completion_target: view.completion_target, exit_code: exitCode,
          issues: view.issues, next_action: view.next_action } };
    }
    try { assertExistingCompactRequestBlueprint(options.projectRoot, options.frameworkRoot, deliveryManifest); }
    catch (error) {
      if (error instanceof CompactBlueprintOwnershipConflict) return error.result;
      throw error;
    }
  }
  const selection = goalTransportSelection(options, deliveryManifest);
  if (!options.report && !options.requestPath && !options.forceTakeover && !options.sessionFallback) {
    const detached = await detachFromGoalMode(options, deliveryManifest, selection);
    if (detached) return detached;
  }
  const authorization = goalDeliveryAuthorization(deliveryManifest, options.authorization, selection);
  // Keep an unrelated directive from becoming an original design carrier during an attach.
  const sessionRef = options.sessionFallback || selection?.mode === 'unattended' && !selection.originalVerified ? undefined : options.sessionRef;
  if (isInitialDesignManifest(deliveryManifest)) {
    const original = deliveryManifest;
    if (original.adapter !== options.adapter) throw new Error('[goal-mode-entry] attach adapter mismatch');
    const runDir = path.resolve(options.projectRoot, original.report_dir);
    const command = (...action: string[]): string => goalSessionCommand(options, options, ...action);
    if (options.requestPath) {
      const request = resolveOriginalDeliveryRequest(options.projectRoot, original, options.requestPath);
      const prelude = inspectSessionExecutionBeforeRuntime({ runDir: request.request.context.runDir, requestPath: options.requestPath,
        report: options.report, forceTakeover: options.forceTakeover });
      if (options.report) {
        const prior = prelude.accepted;
        if (prior && !sessionRef) {
          return { type: 'goal_session_report_received', run_id: original.run_id, delivery_run_id: original.run_id, phase: prior.report.phase,
            status: prior.report.status, duplicate: true, next_command: command('--next'), report: path.resolve(request.request.context.runDir, prior.event.handoff_report!.path) };
        }
      }
    }
    let issued: IssuedSessionExecution | undefined;
    let completedProjection: ReturnType<typeof projectInitialDesignDelivery> | undefined;
    let deliveredDetail: string | undefined;
    const runtime = new GoalPhaseRuntime({ args: ['--feature', original.feature, '--resume', original.run_id,
      '--project-root', options.projectRoot, '--framework-root', options.frameworkRoot, '--runtime-executor', 'attended', '--runtime-owner', 'session', '--foreground-ok',
      ...(sessionRef ? ['--session-ref', sessionRef] : []),
      ...(options.overrideManifest ? ['--override-manifest'] : []), ...(options.forceTakeover ? ['--force-resume'] : [])],
      authorization, leaseMs: options.leaseMs,
      sessionHandoff: { requestPath: options.requestPath, report: options.report ? normalizeSessionReport(options.report) : undefined,
        onRequest: request => { issued = request; },
        onCompletedInitialDesign: (view, detail) => { completedProjection = view; deliveredDetail = detail; } } });
    const controlLog = path.join(runDir, 'session-control.log');
    const savedConsole = { log: console.log, warn: console.warn, error: console.error };
    const log = (...args: unknown[]): void => fs.appendFileSync(controlLog, args.map(arg => typeof arg === 'string' ? arg : JSON.stringify(arg)).join(' ') + '\n');
    let exitCode: number;
    try { console.log = log; console.warn = log; console.error = log; exitCode = await runtime.run(); }
    catch (error) {
      if (error instanceof CompactBlueprintOwnershipConflict) return error.result;
      throw error;
    }
    finally { Object.assign(console, savedConsole); }
    if (issued) return { type: 'phase_execute_request', run_id: issued.request.context.runId, delivery_run_id: original.run_id,
      ...executionActionCommands(options, issued),
      feature: issued.request.context.feature, phase: issued.request.context.phase, attempt_id: issued.request.context.attemptId,
      log: controlLog,
      request: { path: path.resolve(issued.request.context.runDir, issued.reference.path), sha256: issued.reference.sha256 },
      deadline: Number.isFinite(sessionExecutionDeadlineMs(issued.request)) ? new Date(sessionExecutionDeadlineMs(issued.request)).toISOString() : undefined,
      gate_timeout_ms: issued.request.gate_timeout_ms, cleanup_reserve_ms: issued.request.cleanup_reserve_ms,
      ...executionClaimStatus(issued),
      next_command: command('--request', path.resolve(issued.request.context.runDir, issued.reference.path),
        '--report-result', '@' + sessionReportInputPath(issued.request.context.runDir, issued)) };
    const view = completedProjection?.feature === original.feature && completedProjection.run_id === original.run_id
      ? completedProjection : projectInitialDesignDelivery({ projectRoot: options.projectRoot, frameworkRoot: options.frameworkRoot, manifest: original });
    const status = view.status === 'COMPLETED' ? 'completed' : exitCode === 3 || view.recovery?.run_disposition === 'WAITING' ? 'waiting' : 'fused';
    const result = { status, ...(deliveredDetail ? { detail: deliveredDetail } : {}), completion_target: view.completion_target, exit_code: exitCode, halt_reason: view.halt_reason, ...(view.interruption ? { interruption: view.interruption } : {}), recovery: view.recovery,
      issues: view.issues, current: view.current, next_action: view.next_action };
    return { type: 'goal_session_result', run_id: original.run_id, exit_code: status === 'waiting' ? 0 : exitCode, report_dir: runDir, log: controlLog,
      result, ...(view.recovery ? { recovery: view.recovery } : {}), ...(status === 'completed' ? {} : { next_command: command('--next'), status_line: foregroundWaiting }) };
  }
  const manifest = loadGoalManifestFromRun(options.projectRoot, options.runId, { feature: options.feature, featuresDir: relFeaturesDir(options.projectRoot) });
  if (manifest.adapter !== options.adapter) throw new Error('[goal-mode-entry] attach adapter mismatch');
  assertGoalRunAttachable(options.projectRoot, manifest);
  const runDir = path.resolve(options.projectRoot, manifest.report_dir);
  const prelude = inspectSessionExecutionBeforeRuntime({ runDir, requestPath: options.requestPath, report: options.report, forceTakeover: options.forceTakeover });
  const current = prelude.current;
  if (prelude.report) options = { ...options, report: prelude.report };
  const command = (commandRunId: string, ...action: string[]): string => goalSessionCommand(options, { ...options, runId: commandRunId }, ...action);
  const project = (issued: IssuedSessionExecution): Record<string, unknown> => ({
    ...executionActionCommands(options, issued),
    type: 'phase_execute_request', run_id: issued.request.context.runId, phase: issued.request.context.phase, attempt_id: issued.request.context.attemptId,
    request: { path: path.resolve(issued.request.context.runDir, issued.reference.path), sha256: issued.reference.sha256 },
    log: path.join(runDir, 'session-control.log'),
    ...executionClaimStatus(issued),
    deadline: Number.isFinite(sessionExecutionDeadlineMs(issued.request)) ? new Date(sessionExecutionDeadlineMs(issued.request)).toISOString() : undefined,
    gate_timeout_ms: issued.request.gate_timeout_ms, cleanup_reserve_ms: issued.request.cleanup_reserve_ms,
    next_command: command(issued.request.context.runId, '--request', path.resolve(issued.request.context.runDir, issued.reference.path),
      '--report-result', '@' + path.relative(issued.request.context.runDir, sessionReportInputPath(issued.request.context.runDir, issued)).replace(/\\/g, '/')),
  });
  if (current) {
    const accepted = prelude.accepted;
    if (accepted && options.report) {
      return { type: 'goal_session_report_received', run_id: options.runId, phase: accepted.report.phase, status: accepted.report.status, duplicate: true,
        next_command: command(options.runId, '--next'), report: path.resolve(runDir, accepted.event.handoff_report!.path) };
    }
    if (prelude.reusable && !sessionRef) return project(prelude.reusable);
  }
  let issued: IssuedSessionExecution | undefined;
  const controlLog = path.join(runDir, 'session-control.log');
  const logOffset = fs.existsSync(controlLog) ? fs.statSync(controlLog).size : 0;
  const original = { log: console.log, warn: console.warn, error: console.error };
  const log = (...args: unknown[]): void => fs.appendFileSync(controlLog, args.map(arg => typeof arg === 'string' ? arg : JSON.stringify(arg)).join(' ') + '\n');
  console.log = log; console.warn = log; console.error = log;
  const showFatalExit = (code: number): void => {
    if (!code) return;
    let detail = '';
    try { detail = fs.readFileSync(controlLog, 'utf8').trim().split(/\r?\n/).slice(-3).join(' | ').slice(-700); } catch { /* original exit remains authoritative */ }
    original.error(`[goal-mode-entry] exit=${code} ${detail}\nlog=${controlLog}`);
  };
  process.once('exit', showFatalExit);
  let result: InSessionRoundResult;
  try {
    result = await runGoalModeHostBridge({ ...options, authorization, sessionRef,
      executePhase: async () => { throw new Error('nonresident session cannot call an in-process executor'); },
      sessionHandoff: { requestPath: options.requestPath, report: options.report, onRequest: request => { issued = request; } },
    });
  } finally { process.removeListener('exit', showFatalExit); Object.assign(console, original); }
  if (issued) return project(issued);
  const actualRunId = result.run_id ?? options.runId;
  const actualRunDir = actualRunId === options.runId ? runDir : path.resolve(options.projectRoot,
    loadGoalManifestFromRun(options.projectRoot, actualRunId, { feature: options.feature }).report_dir);
  if (result.exit_code && result.status !== 'waiting' && !result.recovery) {
    const detail = fs.readFileSync(controlLog).subarray(logOffset).toString('utf8').trim().split(/\r?\n/).slice(-3).join(' | ').slice(-1200);
    if (detail) { result.waiting_item = detail; result.recovery = { guidance: detail }; }
  }
  return { type: 'goal_session_result', run_id: actualRunId, result, log: controlLog,
    exit_code: result.status === 'waiting' ? 0 : result.exit_code ?? 0,
    report_dir: actualRunDir,
    ...(result.status === 'waiting' || result.status === 'fused' ? { status_line: foregroundWaiting } : {}),
    ...(result.status === 'executed' || result.status === 'waiting' ? { next_command: command(actualRunId, '--next') } : {}),
    ...(result.recovery && (result.status === 'waiting' || result.status === 'fused') ? { recovery: result.recovery } : {}),
    ...(!authorization?.autonomyAuthorized ? { authorization_guidance: '本次按需确认；主 Agent 应先核对已有可信原授权再重传。' } : {}) };
}

/** Thin physical transport for an existing request. The ordinary runtime still owns all decisions. */
async function runGoalExecutionAction(options: Parameters<typeof runGoalModeSessionStep>[0]): Promise<Record<string, unknown>> {
  const selected = loadGoalRunManifestFromRun(options.projectRoot, options.runId, { feature: options.feature });
  const runDir = path.resolve(options.projectRoot, selected.report_dir);
  const issued = isInitialDesignManifest(selected) && options.requestPath
    ? resolveOriginalDeliveryRequest(options.projectRoot, selected, options.requestPath)
    : executionRequestForInvoke(runDir, options.requestPath
      ? (JSON.parse(fs.readFileSync(sessionRunMaterialPath(runDir, options.requestPath), 'utf8')) as { invoke_id: string }).invoke_id : undefined);
  if (!issued && options.action === 'observe') return { type: 'goal_session_result', run_id: selected.run_id,
    current: readWorkUnitCompletion(options.projectRoot, selected.feature, selected.run_id) };
  if (!issued) throw new Error('[goal-mode-entry] no issued execution request');
  const actualRunDir = issued.request.context.runDir;
  if (options.requestPath && sessionRunMaterialPath(actualRunDir, options.requestPath) !== sessionRunMaterialPath(actualRunDir, path.resolve(actualRunDir, issued.reference.path))) throw new Error('[goal-mode-entry] execution request is not current');
  if (issued.request.context.adapter !== options.adapter && (options.action !== 'observe' || options.requestPath)) {
    throw new Error('[goal-mode-entry] execution adapter mismatch');
  }
  const view = () => ({ type: 'goal_session_result', run_id: issued.request.context.runId,
    observation: observeSessionExecution(actualRunDir, issued) });
  if (options.action === 'observe') return { ...view(), current: readWorkUnitCompletion(options.projectRoot, selected.feature, selected.run_id) };
  const emit = (event: Record<string, unknown>) => fs.appendFileSync(path.join(actualRunDir, 'events.jsonl'), JSON.stringify({ ts: new Date().toISOString(), ...event }) + '\n');
  if (options.action === 'interrupt') {
    const stopped = stopBoundExecution(actualRunDir, issued, emit);
    if (!stopped.stopped && !stopped.completed) throw new Error(stopped.detail);
    return { ...view(), interrupted: stopped.stopped && !stopped.completed, detail: stopped.detail };
  }
  const accepted = acceptedSessionReport(actualRunDir, issued);
  if (accepted) return { ...view(), duplicate: true, status: accepted.event.status ?? accepted.report.status };
  const currentManifest = loadGoalRunManifestFromRun(options.projectRoot, issued.request.context.runId, { feature: issued.request.context.feature });
  const origin = originalDeliveryForManifest(options.projectRoot, currentManifest);
  const signed = issued.request.context;
  const independent = [CONSTRUCTION_VERIFIER, DESIGN_COMPARISON_PHASE, REQUEST_EXPECTATIONS_PHASE, 'design-publication-verifier'].includes(signed.phase);
  const modelBinding = adapterModelBinding(independent
    ? independentVerifierSelection(options.projectRoot, origin ?? currentManifest, signed).pin
    : (origin ?? currentManifest).adapter_model_pin);
  const started = loadAuthoritativeEvents(path.join(actualRunDir, 'events.jsonl')).some(event => event.type === 'agent_process_bound' && event.invoke_id === issued.request.invoke_id)
    || phaseBindingStarted(actualRunDir, issued) || ['agent-events.jsonl', 'agent-output.log'].some(name => fs.existsSync(path.join(actualRunDir, path.dirname(issued.reference.path), name)));
  if ((!modelBinding || modelBinding !== issued.request.context.adapterModel) && !started) return { ...view(), status: 'waiting',
    detail: signed.adapter === 'deepseek-harness' && signed.authority?.managed_execution_only
      ? dshManagedPreflightFailure(workUnitExecutionRole(signed, issued.request.purpose), '旧请求的模型绑定缺失或已失效')
      : '旧请求的模型绑定缺失或已失效；保留已接受成果，通过原任务授权入口补绑并重新签发未执行请求。未启动模型请求。' };
  const original = issued.request.context;
  if (original.owner.kind !== 'session') throw new Error('[goal-mode-entry] a process owner already executes its request');
  const lockPath = path.join(actualRunDir, RUN_LOCK_NAME);
  const lock = tryAcquireLock(lockPath, { run_id: original.runId, epoch: original.owner.epoch, report_dir: original.reportDir, run_mode: 'authoritative' });
  if (!lock) return { ...view(), status: 'execution_running' };
  const resultPath = sessionReportInputPath(actualRunDir, issued);
  let report: SessionExecutionReport | undefined;
  let acceptedResult: ReturnType<typeof acceptSessionExecution> | undefined;
  try {
    const received = acceptedSessionReport(actualRunDir, issued);
    if (received) return { ...view(), duplicate: true, status: received.event.status ?? received.report.status };
    if (readSessionExecution(actualRunDir)?.reference.sha256 !== issued.reference.sha256) throw new Error('[session-handoff] request is not current');
    resumeIssuedSessionOwner(actualRunDir, original.owner);
    renewSessionLease(actualRunDir, original.owner, 60_000);
    if (fs.existsSync(resultPath)) report = normalizeSessionReport(JSON.parse(fs.readFileSync(resultPath, 'utf8')));
    else report = uncommittedSessionReport(actualRunDir, issued) ?? undefined;
    if (!report) {
      const events = loadAuthoritativeEvents(path.join(actualRunDir, 'events.jsonl'));
      const own = events.filter(event => event.invoke_id === issued.request.invoke_id);
      if (own.some(event => event.type === 'agent_process_bound' || event.type === 'agent_process_settled')) {
        const settled = [...own].reverse().find(event => event.type === 'agent_process_settled') as Record<string, any> | undefined;
        if (!settled) {
          const reconciled = reconcileGuardianOwnership(own, defaultProcessProbe());
          if (reconciled.kind === 'outcomes' && reconciled.items.some(item => item.kind === 'guardian_alive_matching'))
            return { ...view(), status: 'execution_running', detail: '原绑定执行仍在运行，沿原请求观察。' };
          if (reconciled.kind !== 'outcomes' || !reconciled.items.length
            || reconciled.items.some(item => item.kind === 'guardian_identity_unverifiable' && !item.identity_mismatch))
            return { ...view(), status: 'waiting', detail: '原绑定身份不可核实，保留原请求并等待原执行或收容对账。' };
          for (const event of own.filter(event => event.type === 'agent_process_bound')) emit({ type: 'orphan_reclaimed', phase: original.phase, invoke_id: issued.request.invoke_id, run_id: original.runId, pid: (event as Record<string, unknown>).pid, method: 'existing_identity_reconciliation' });
        }
        const completed = !!settled && invocationCompleted({ ...settled, exitCode: settled.exit_code });
        const raw = path.join(actualRunDir, path.dirname(issued.reference.path), 'agent-events.jsonl');
        report = { status: completed ? 'passed' : settled?.status === 'waiting' || settled?.interrupted === true ? 'waiting' : 'failed', phase: original.phase,
          details: completed && fs.existsSync(raw)
            ? extractProviderFinalText(fs.readFileSync(raw, 'utf8'), original.adapter, 'final') ?? '原生调用已完成，继续正式核验。'
            : (settled && managedDshPreflightDetail(settled)) ?? '上次原生执行已停止；沿原结束事实保留失败或未完成，不从裸终态文本签通过，也不重复启动作者。' };
      } else {
        const directory = path.resolve(actualRunDir, path.dirname(issued.reference.path));
        if (phaseBindingStarted(actualRunDir, issued) || ['agent-output.log', 'agent-events.jsonl'].some(name => fs.existsSync(path.join(directory, name)))) return { ...view(), status: 'waiting',
          detail: '已有原始执行流但没有可核实绑定；先确认旧执行停止，不重复启动作者。' };
        const manifest = loadGoalRunManifestFromRun(options.projectRoot, original.runId, { feature: original.feature });
        const baseline = resolveManifestIdentityBaseline(events);
        if (baseline && diffManifestIdentityFields(baseline, computeManifestIdentityFields(manifest)).length) throw new Error('[goal-mode-entry] manifest_identity_drift; reconcile through --next before execution');
        const writeHistory = isInitialDesignManifest(manifest) ? readInitialDesignWriteEvents(options.projectRoot, manifest, events)
          : [...readSupersededAncestorRuns({ projectRoot: options.projectRoot, featuresDir: relFeaturesDir(options.projectRoot), feature: manifest.feature,
              seedTargets: manifest.successor_of ? [manifest.successor_of] : [], currentEvents: events }).flatMap(run => run.events), ...events];
        const authority = { feature: manifest.feature, frameworkRoot: options.frameworkRoot, runId: manifest.run_id };
        const recovery = isInitialDesignManifest(manifest) ? resolveInitialDesignWriteRecovery(options.projectRoot, manifest, writeHistory, { authority }) : undefined;
        const conflicts = recovery?.conflicts ?? unresolvedPhaseWrites(options.projectRoot, writeHistory, authority);
        if (conflicts.size && !(original.instruction?.includes('## Restore only your previous unauthorized writes')
          && [...conflicts].every(([file, conflict]) => conflict.restorable && conflict.start?.phase !== CONSTRUCTION_AUTHOR
            && original.instruction!.includes(`${file}: pre_sha256=${conflict.before ?? 'missing'}`)))) {
          return { ...view(), status: 'waiting', status_line: foregroundWaiting,
            detail: `原交回的写界冲突仍需对应责任方核对：${[...conflicts.keys()].join('、')}` };
        }
        const current = workUnitExecutionInputs(manifest, issued.request.purpose, options.projectRoot, original);
        if (current.authority?.managed_execution_only !== original.authority?.managed_execution_only) return { ...view(), status: 'waiting',
          detail: '原执行请求的受管限定与当前授权不同。请沿原请求重新签发，未启动模型请求。' };
        const input = { ...original, ...current, authority: original.authority ?? current.authority };
        const observed = observeWorkUnitProviderSession(input);
        if ('status' in observed) return { ...view(), status: 'waiting', detail: observed.details,
          ...(observed.provider_session_id ? { provider_session_id: observed.provider_session_id } : {}) };
        const context = createWorkUnitExecutionContext(input, independent && original.provider_session_id
          ? { ...observed, provider_session_id: original.provider_session_id } : observed);
        const capability = loadGoalCapability(context.frameworkRoot, context.adapter);
        if (!capability.valid || !capability.capability) throw new Error(capability.issues.join('; '));
        const promptFile = path.join(directory, 'execution-prompt.md');
        fs.writeFileSync(promptFile, context.instruction ?? '', 'utf8');
        const heartbeat = setInterval(() => { try { touchLock(lockPath, lock.ownerId); renewSessionLease(actualRunDir, context.owner, 60_000); } catch { /* Fence changes prevent the result from being accepted. */ } }, 30_000);
        let bindingError: string | undefined, bindingStillAlive = false;
        let bindingSnapshot: HandoffReference | undefined;
        try {
          const result = await new GoalPhaseRuntime().executeExecutor(context, new DetachedGoalPhaseExecutor(() => ({
            plan: resolveHeadlessInvokePlan(context.adapter, capability.capability!, manifest.unattended, context.instruction ?? '', {
              PROMPT: context.instruction ?? '', PROMPT_FILE: promptFile, PROJECT_ROOT: context.projectRoot, FRAMEWORK_ROOT: context.frameworkRoot,
              FEATURE: context.feature, PHASE: context.phase, SKILL_PATH: '',
            }, context.adapterModel), cwd: context.projectRoot,
            options: { outputLogPath: path.join(directory, 'agent-output.log'), extraEnv: { ...context.childEnv },
              usageCapture: capability.capability!.usage_capture, toolEventCapture: capability.capability!.tool_event_provenance,
              ...(process.platform === 'win32' ? { containment: { runId: context.runId, invokeId: issued.request.invoke_id } } : {}),
              beforeSpawn: () => { bindingSnapshot = capturePhaseBinding(actualRunDir, issued); },
              onActiveChild: ({ pid }) => {
                const token = `${context.runId}/${issued.request.invoke_id}`;
                const bound = process.platform === 'win32' ? bindGuardianOrKill(pid, token) : null;
                if (bound && !bound.ok) { bindingError = bound.error; bindingStillAlive = bound.stillAlive; return; }
                emit({ type: 'agent_process_bound', run_id: context.runId, phase: context.phase, invoke_id: issued.request.invoke_id,
                  owner_id: context.owner.owner_id, owner_epoch: context.owner.epoch, pid, token,
                  ...(bound?.ok ? { started_at_ms: bound.identity.startedAtMs, executable: bound.identity.executable } : {}),
                  ...(bindingSnapshot ? { binding_snapshot: bindingSnapshot } : {}) });
              },
            } })));
          if (bindingStillAlive) throw new Error(bindingError);
          emit({ type: 'agent_process_settled', run_id: context.runId, phase: context.phase, invoke_id: issued.request.invoke_id,
            status: result.status, ...invocationEndFacts(result), kill_attempted: result.kill_attempted });
          const hardFailure = resolveInvokeHardCliFailure(result);
          report = { status: bindingError ? 'failed' : hardFailure ? 'waiting' : result.status, phase: context.phase,
            details: bindingError ?? hardFailure ?? result.details
              ?? readInvokeFinalText(result.stdout, path.join(directory, 'agent-output.log'), context.adapter)
              ?? `native exit=${result.exitCode}` };
        } finally { clearInterval(heartbeat); }
      }
      fs.writeFileSync(resultPath, JSON.stringify(report) + '\n');
    }
    const settled = [...loadAuthoritativeEvents(path.join(actualRunDir, 'events.jsonl'))].reverse().find(event => event.type === 'agent_process_settled'
      && event.invoke_id === issued.request.invoke_id) as Record<string, any> | undefined;
    if (report?.status === 'passed' && settled && !invocationCompleted({ ...settled, exitCode: settled.exit_code })) {
      report = { ...report, status: settled.interrupted === true || settled.status === 'waiting' ? 'waiting' : 'failed' };
      fs.writeFileSync(resultPath, JSON.stringify(report) + '\n');
    }
    acceptedResult = acceptSessionExecution({ runDir: actualRunDir, issued, report: report!, emit });
  } finally { releaseLock(lockPath, lock.ownerId); }
  const commands = executionActionCommands(options, issued, (origin ?? currentManifest).adapter ?? original.adapter);
  const acceptedStatus = acceptedSessionReport(actualRunDir, issued)?.event.status ?? report!.status;
  return { type: 'goal_session_report_received', run_id: original.runId, status: acceptedStatus, duplicate: acceptedResult!.duplicate,
    next_command: commands.next_command, observation: observeSessionExecution(actualRunDir, issued) };
}

/** The detached process transports an already signed session call under its original fence. */
export async function adoptGoalSessionExecution(options: Pick<GoalModeHostBridgeOptions, 'projectRoot' | 'frameworkRoot'>,
  manifest: GoalRunManifest): Promise<'continue' | 'waiting'> {
  const execution = isInitialDesignManifest(manifest) ? resolveOriginalDeliveryExecution(options.projectRoot, manifest) : undefined;
  const runDir = execution?.runDir ?? path.resolve(options.projectRoot, manifest.report_dir);
  const issued = execution?.request ?? readSessionExecution(runDir);
  if (!issued) return 'continue';
  const context = issued.request.context;
  const control = readRunControl(runDir, context.runId);
  if (control?.owner?.kind !== 'session' || control.current_epoch !== context.owner.epoch || control.owner.owner_id !== context.owner.owner_id
    || control.owner.state === 'released') return 'continue';
  const actualAdapter = (execution?.manifest ?? manifest).adapter ?? context.adapter;
  const route = routeGoalCapability(loadGoalCapability(options.frameworkRoot, actualAdapter), 'unattended',
    { requireHandoff: true, unattendedPreflightOk: true });
  if (route.kind === 'halt') { console.error('[goal-mode-entry] ' + route.reason); return 'waiting'; }
  requestRuntimeTransport(runDir, context.runId, context.owner.epoch, 'process');
  const optionsFor = { ...options, feature: context.feature, runId: context.runId, adapter: context.adapter,
    runMode: 'attended', action: 'execute' as const, requestPath: path.resolve(runDir, issued.reference.path) };
  const lockPath = path.join(runDir, RUN_LOCK_NAME);
  while (!acceptedSessionReport(runDir, issued)) {
    const result = await runGoalExecutionAction(optionsFor);
    if (result.status === 'execution_running') {
      await new Promise(resolve => setTimeout(resolve, 1_000));
      continue;
    }
    if (!acceptedSessionReport(runDir, issued)) {
      console.error(`[goal-mode-entry] ${String(result.detail ?? '已有签发仍在等待真实交回，保持原 owner。')}`);
      return 'waiting';
    }
  }
  const lock = tryAcquireLock(lockPath, { run_id: context.runId, epoch: context.owner.epoch, report_dir: context.reportDir, run_mode: 'authoritative' });
  if (!lock) return 'waiting';
  try {
    const latest = readRunControl(runDir, context.runId);
    if (latest?.owner?.owner_id === context.owner.owner_id && latest.current_epoch === context.owner.epoch
      && latest.owner.state !== 'released') {
      if (readSessionExecution(runDir)?.reference.sha256 !== issued.reference.sha256 || !acceptedSessionReport(runDir, issued)) return 'waiting';
      resumeIssuedSessionOwner(runDir, context.owner);
      const emit = (event: Record<string, unknown>) => fs.appendFileSync(path.join(runDir, 'events.jsonl'),
        JSON.stringify({ ts: new Date().toISOString(), run_id: context.runId, ...event }) + '\n');
      if (!yieldRuntimeHandoff(runDir, context.owner, options.frameworkRoot, actualAdapter, emit)) return 'waiting';
      releaseRunOwner(runDir, context.owner, { allowQuiescing: true });
    }
  } finally { releaseLock(lockPath, lock.ownerId); }
  return 'continue';
}

async function main(): Promise<void> {
  const argv = minimist(process.argv.slice(2), {
    string: [
      'project-root', 'framework-root', 'feature', 'run-id', 'adapter', 'requirement', 'start', 'end',
      'authorization-mode', 'through-phase', 'run-mode', 'adapter-source', 'request', 'report-result',
      'completion-target', 'requested-results', 'requested-phases', 'target', 'test-target', 'allow-test-write', 'report-dir', 'cases', 'test-plan',
      // f9c2e6b4 t4：与 goal-runner 同名同义，共用同一读取函数（相对路径按 projectRoot 解析）
      'requirement-file', 'manifest', 'supersede', 'session-ref',
      'user-deadline-at', 'design-intent', 'external-source', 'adapter-model', 'adapter-provider', 'adapter-reasoning', 'adapter-model-config', 'frontend-request-file', 'frontend-session-id', 'frontend-request-id',
    ],
    boolean: ['force', 'force-takeover', 'prepare-run', 'prepare-scope', 'help', 'next', 'authorize-autonomy', 'override-manifest', 'override-start', 'override-end', 'execute-request', 'observe', 'interrupt', 'verify-built-candidate-with-install'],
  });
  if (argv.help) {
    console.log(
      'Usage: goal-mode-entry.ts --feature <f> --run-id <id> --adapter <name> ' +
      '--run-mode attended [--project-root <root>] [--framework-root <framework>] [--force-takeover]\n' +
      'Fresh attended run: add --prepare-run --requirement "<text>" (optionally --design-intent <json>, --external-source <plugin-id>:<locator>, --run-id/--start/--end; --force records an operator override).\n' +
      'Original request continuation: --prepare-run --supersede <current-run-id> preserves the audited request, real results and explicit user deadline.\n' +
      'Fresh delivery enters the original-request runtime through --prepare-run. Use goal-runner --dry-run to preview it.\n' +
      'An explicit review/UT/testing-only --prepare-run prepares the standalone request and returns its exact execution arguments. Pass the native --session-ref or explicit --target/--test-target.\n' +
      'For independent verification of an existing candidate, add --completion-target verification and select review, ut or testing.\n' +
      'For verification of a new build, --verify-built-candidate-with-install also needs the original user\'s explicit permission for the build and replacement.\n' +
      'Run from the selected project framework/harness; --requirement-file paths are relative to --project-root.\n' +
      'Long / multi-line requirement: use --requirement-file <path> (mutually exclusive with --requirement).\n' +
      'Explicit user deadline: --user-deadline-at <UTC timestamp>; no default deadline is inferred, and continuation never resets it.\n' +
      'Verified unattended instructions authorize automatic design repair within the same full delivery, including session fallback. Optional --authorize-autonomy passes trusted explicit autonomy and leaves transport to the original user choice.\n' +
      'Protocol: --next returns a saved request and execute_command/observe_command/interrupt_command. Use --execute-request --request <saved path> for the dedicated native executor; --observe/--interrupt use that exact request and owner binding. The main conversation does not perform business edits. Legacy --report-result @<run-relative JSON file> --request <saved path> consumes a result (inline JSON remains supported). Only the current request result input file may be written by the executor. --override-manifest is a trusted launch input.',
    );
    return;
  }
  const projectRoot = path.resolve(String(argv['project-root'] ?? process.cwd()));
  warnRetiredModelAlternatives(loadLocalConfig(projectRoot));
  const frameworkRoot = path.resolve(String(argv['framework-root'] ?? defaultGoalModeFrameworkRoot()));
  const inputDefinition = argv.manifest && argv['prepare-run'] ? loadGoalManifestDefinition(String(argv.manifest), projectRoot) : undefined;
  const inputManifest = inputDefinition?.manifest;
  if (argv.manifest && !argv['prepare-run']) throw new Error('[goal-mode-entry] --manifest is a prepare-run input; subsequent controls use the returned run identity');
  const suppliedRequirement = resolveRequirementInput({ requirement: argv.requirement, requirementFile: argv['requirement-file'], projectRoot });
  if (inputManifest) {
    const overrides = { manifest: String(argv.manifest), adapter: typeof argv.adapter === 'string' ? argv.adapter : undefined,
      start: typeof argv.start === 'string' ? argv.start : undefined, end: typeof argv.end === 'string' ? argv.end : undefined,
      requirement: suppliedRequirement.text, requirement_source_files: suppliedRequirement.sources,
      'user-deadline-at': typeof argv['user-deadline-at'] === 'string' ? argv['user-deadline-at'] : undefined,
      'override-manifest': Boolean(argv['override-manifest']), 'override-start': Boolean(argv['override-start']), 'override-end': Boolean(argv['override-end']) };
    const validation = validateManifestCliOverrides(overrides);
    if (!validation.ok) throw new Error(validation.message);
    applyManifestCliOverrides(inputManifest, overrides);
    if (argv.feature && argv.feature !== inputManifest.feature) throw new Error('[goal-mode-entry] --feature differs from --manifest');
  }
  const feature = String(argv.feature ?? inputManifest?.feature ?? '').trim();
  const runId = String(argv['run-id'] ?? '').trim();
  const adapter = String(argv.adapter ?? inputManifest?.adapter ?? '').trim();
  const runMode = String(argv['run-mode'] ?? '').trim();
  const prepareRun = Boolean(argv['prepare-run']);
  if (verificationInstallSwitchPresent(process.argv.slice(2))
    && (!argv['verify-built-candidate-with-install'] || !prepareRun || argv['completion-target'] !== 'verification')) {
    throw new Error('--verify-built-candidate-with-install 只用于首次明确授权的正式独立核验；续接不能变更原设备授权。');
  }
  if (argv['prepare-scope']) throw new Error('--prepare-scope 已退役。完整请求用 --prepare-run，预览用 goal-runner --dry-run，具名专项用 --prepare-run --requested-phases <review|ut|testing>。');
  if (!prepareRun && (argv['design-intent'] !== undefined || argv['external-source'] !== undefined)) {
    throw new Error('--design-intent 和 --external-source 只用于原请求新开的 --prepare-run。');
  }
  if (!prepareRun && argv['requested-phases'] !== undefined) {
    throw new Error('--requested-phases 只用于 --prepare-run。续跑沿原请求的授权，变更核验范围须更正请求。');
  }
  if (!prepareRun && argv.next) assertGoalDeliveryCliOptions(argv);
  assertAttendedRunMode(runMode || undefined);
  const adapterSourceRaw = String(argv['adapter-source'] ?? '').trim();
  const adapterSources = new Set<string>(RUN_ADAPTER_PROVENANCES);
  if (adapterSourceRaw && !adapterSources.has(adapterSourceRaw)) {
    throw new Error(`--adapter-source 非法：${adapterSourceRaw}`);
  }
  if (prepareRun) {
    const cliPhases = argv['requested-phases'] === undefined ? undefined : [argv['requested-phases']].flat().flatMap(value => String(value).split(',')).map(value => value.trim()).filter(Boolean);
    if (cliPhases && inputDefinition?.requestedPhases && JSON.stringify(cliPhases) !== JSON.stringify(inputDefinition.requestedPhases)) {
      throw new Error('[goal-mode-entry] --requested-phases differs from --manifest');
    }
    const requestedPhases = cliPhases ?? inputDefinition?.requestedPhases;
    const bounds = { startPhase: inputDefinition?.startPhase ?? (typeof argv.start === 'string' ? argv.start : undefined),
      endPhase: inputDefinition?.endPhase ?? (typeof argv.end === 'string' ? argv.end : undefined) };
    const verificationOnly = argv['completion-target'] === 'verification';
    const verification = !verificationOnly && feature
      ? explicitRequestVerificationPhases({ projectRoot, frameworkRoot, requestedPhases, ...bounds }) : [];
    if (verification.length) {
      const { runExplicitRequest } = await import('./utils/request-phase');
      const requests: Record<string, unknown>[] = [];
      const harness = path.join(frameworkRoot, 'harness');
      const root = fs.realpathSync(projectRoot);
      for (const phase of verification) {
        const reportDir = argv['report-dir'] && verification.length > 1 ? path.join(String(argv['report-dir']), phase) : argv['report-dir'];
        const code = await runExplicitRequest({ projectRoot, frameworkRoot, args: { phase, 'prepare-request': true,
          'session-ref': argv['session-ref'], target: argv.target, 'test-target': argv['test-target'],
          'allow-test-write': argv['allow-test-write'], 'report-dir': reportDir, cases: argv.cases, 'test-plan': argv['test-plan'] },
        onPrepared(result) {
          requests.push({ ...result, execution: { command: process.execPath, cwd: harness,
            args: [path.join(harness, 'node_modules', 'ts-node', 'dist', 'bin.js'), path.join(harness, 'harness-runner.ts'),
              '--project-root', root, '--framework-root', frameworkRoot, '--phase', phase,
              '--request-file', path.relative(root, result.requestFile), '--report-dir', path.relative(root, result.reportDir)] } });
        } });
        if (code !== 0) { process.exitCode = code; return; }
      }
      console.log(JSON.stringify({ type: 'request_verification_prepared', requests }, null, 2));
      return;
    }
    assertGoalDeliveryCliOptions(argv);
    const model = resolveFinalModelPin({ cliPin: launchModelPin(argv, adapter, projectRoot, inputManifest?.adapter_model_pin),
      manifestPin: inputManifest?.adapter_model_pin, effectiveAdapter: adapter, originalAdapter: inputManifest?.adapter,
      isResume: false, hasManifestFlag: !!inputManifest, isSuccessor: Boolean(argv.supersede),
      overrideManifest: Boolean(argv['override-manifest']), overrideAdapter: Boolean(argv['override-adapter']) });
    if (!model.ok) throw new Error(model.message);
    const prepareOptions: PrepareGoalModeRunOptions = {
      projectRoot,
      frameworkRoot,
      sessionRef: argv['session-ref'],
      feature,
      runId: runId || undefined,
      adapter,
      adapterModelPin: model.pin, modelOverride: Boolean(argv['override-manifest']),
      ...(inputManifest ? { unattended: inputManifest.unattended,
        dependencyPolicy: inputManifest.dependency_policy, minimumAssurance: inputManifest.minimum_assurance, preAuthorizedMutations: inputManifest.pre_authorized_mutations,
        ...(inputManifest.adapter_provenance && (RUN_ADAPTER_PROVENANCES as readonly string[]).includes(inputManifest.adapter_provenance) ? { adapterSource: inputManifest.adapter_provenance as RunAdapterProvenance } : {}) } : {}),
      ...(adapterSourceRaw
        ? { adapterSource: adapterSourceRaw as RunAdapterProvenance }
        : {}),
      // f9c2e6b4 t4：两个启动入口**共用** resolveRequirementInput——互斥判定、相对路径
      // 口径、空文件处置只有一份实现，不写两遍（codex 开工原则②）。
      // plan c4e8a1f7 T2：来源列表一并透传（frozen requirement 的 provenance）。
      ...(() => {
        const resolved = resolveRequirementInput({
          requirement: argv.requirement,
          requirementFile: argv['requirement-file'],
          projectRoot,
        });
        return {
          requirement: inputManifest?.requirement ?? resolved.text ?? '',
          ...(inputManifest?.requirement_source_files?.length ? { requirementSourceFiles: inputManifest.requirement_source_files }
            : resolved.sources.length > 0 ? { requirementSourceFiles: resolved.sources } : {}),
        };
      })(),
      ...bounds, requestedPhases, verificationOnly,
      ...(argv['verify-built-candidate-with-install'] ? { verifyBuiltCandidateWithInstall: true as const } : {}),
      requestedResults: inputDefinition?.requestedResults,
      userDeadlineAt: inputManifest?.user_deadline_at ?? (typeof argv['user-deadline-at'] === 'string' ? argv['user-deadline-at'] : undefined),
      forceFresh: Boolean(argv.force),
      supersede: (Array.isArray(argv.supersede) ? argv.supersede : argv.supersede ? [argv.supersede] : []).map(String),
      autonomyAuthorized: Boolean(argv['authorize-autonomy']),
    };
    const afterInitialBirth = async <T>(operation: () => T): Promise<T> => {
      const until = Date.now() + 10_000;
      for (;;) {
        try { return operation(); }
        catch (error) {
          if (!(error instanceof InitialDesignBirthBusy) || Date.now() >= until) throw error;
          await new Promise(resolve => setTimeout(resolve, 50));
        }
      }
    };
    const existingDesign = await afterInitialBirth(() => findInitialDesignRun({ projectRoot, feature, requirement: prepareOptions.requirement }));
    if (!existingDesign || prepareOptions.supersede?.length) {
      const sourceCancellation = new AbortController();
      const cancelSource = () => sourceCancellation.abort();
      const signals = ['SIGINT', 'SIGTERM', 'SIGBREAK'] as const;
      signals.forEach(signal => process.once(signal, cancelSource));
      const externalRequest = await prepareDesignDeliverySource({ ...prepareOptions, externalSourceTransport: argv['external-source'], designIntent: argv['design-intent'],
        deadline: parseUserDeadlineAt(prepareOptions.userDeadlineAt), signal: sourceCancellation.signal })
        .finally(() => signals.forEach(signal => process.removeListener(signal, cancelSource)));
      if (sourceCancellation.signal.aborted) { process.exitCode = 130; return; }
      const frontDoor = !externalRequest?.originRequest ? designSourceFrontDoorResult(projectRoot, externalRequest) : undefined;
      if (frontDoor) { console.log(JSON.stringify(frontDoor, null, 2)); return; }
      if (externalRequest?.intake) {
        prepareOptions.externalRequest = externalRequest;
        prepareOptions.sessionRef = externalRequest.intake?.session_ref;
        if (externalRequest.externalSource || !prepareOptions.requirement.trim()) {
          prepareOptions.requirement = externalRequest.intake.user.text;
        }
        prepareOptions.userDeadlineAt = externalRequest.userDeadlineAt;
      }
    }
    const prepared = await afterInitialBirth(() => prepareGoalModeRun(prepareOptions));
    const launch = { projectRoot, frameworkRoot, feature: prepared.manifest.feature, runId: prepared.manifest.run_id,
      adapter, runMode, sessionRef: prepareOptions.sessionRef, overrideManifest: Boolean(argv['override-manifest']),
      authorization: { mode: 'goal_mode' as const, autonomyAuthorized: Boolean(argv['authorize-autonomy']) } };
    const detached = await detachFromGoalMode(launch, prepared.manifest, goalTransportSelection(launch, prepared.manifest));
    if (detached) {
      console.log(JSON.stringify(detached));
      if (typeof detached.exit_code === 'number') process.exitCode = detached.exit_code;
      return;
    }
    console.log(JSON.stringify({
      type: 'goal_run_prepared',
      run_id: prepared.manifest.run_id,
      manifest: prepared.manifestPath,
      run_dir: prepared.runDir,
      // plan 4e6fb3b6 §7：fresh = 新出生；rejoin = 同一任务的未终局 run，附着它继续（条件是否解除由原检查判断）
      continuation: prepared.continuation.kind,
      publication: designPublicationSummary(prepareOptions.externalRequest),
      next: 'rerun with --next and this run id; re-pass any still-valid explicit launch authorization',
    }));
    return;
  }
  if (!feature || !runId || !adapter) {
    throw new Error('--feature, --run-id, and --adapter are required');
  }
  const mode = String(argv['authorization-mode'] ?? 'goal_mode');
  if (!['manual', 'batch_authorized', 'goal_mode'].includes(mode)) {
    throw new Error(`authorization mode 非法：${mode}`);
  }
  const actions = [argv['execute-request'] ? 'execute' : '', argv.observe ? 'observe' : '', argv.interrupt ? 'interrupt' : ''].filter(Boolean);
  if (actions.length > 1 || actions.length && (argv.next || argv['report-result'])) throw new Error('choose one execution control action');
  if (!actions.length && Boolean(argv.next) === (typeof argv['report-result'] === 'string')) throw new Error('choose exactly one of --next or --report-result <JSON>');
  if (argv['report-result'] && !argv.request) throw new Error('--report-result requires --request');
  let report: SessionExecutionReport | undefined;
  if (typeof argv['report-result'] === 'string') {
    const selected = loadGoalRunManifestFromRun(projectRoot, runId, { feature, featuresDir: relFeaturesDir(projectRoot) });
    const bound = isInitialDesignManifest(selected) ? resolveOriginalDeliveryRequest(projectRoot, selected, path.resolve(String(argv.request))) : null;
    const reportRunDir = bound?.request.context.runDir ?? path.resolve(projectRoot, selected.report_dir);
    const issued = bound ?? readSessionExecution(reportRunDir, path.resolve(String(argv.request)));
    if (!issued) throw new Error('[session-handoff] report has no signed request');
    report = parseSessionReportResult(argv['report-result'], reportRunDir, sessionReportInputPath(reportRunDir, issued));
  }
  const result = await runGoalModeSessionStep({ projectRoot, frameworkRoot, feature, runId, adapter, runMode,
    sessionRef: argv['session-ref'],
    ...(actions[0] ? { action: actions[0] as 'execute' | 'observe' | 'interrupt' } : {}),
    forceTakeover: Boolean(argv['force-takeover']), overrideManifest: Boolean(argv['override-manifest']),
    authorization: { mode: mode as 'manual' | 'batch_authorized' | 'goal_mode', autonomyAuthorized: Boolean(argv['authorize-autonomy']),
      ...(argv['through-phase'] ? { through_phase: String(argv['through-phase']) } : {}) },
    ...(argv.request ? { requestPath: path.resolve(String(argv.request)) } : {}), ...(report ? { report } : {}),
  });
  console.log(JSON.stringify(result));
  if (typeof result.exit_code === 'number') process.exitCode = result.exit_code;

}

if (require.main === module) {
  void main().catch((error) => {
    if (error instanceof CompactBlueprintOwnershipConflict) {
      console.log(JSON.stringify(error.result, null, 2));
      process.exitCode = error.result.exit_code;
      return;
    }
    if (error instanceof DesignDeliveryPreparationRequired) {
      console.log(JSON.stringify(error.result, null, 2));
      return;
    }
    console.error(`[goal-mode-entry] ${(error as Error).message}`);
    process.exitCode = 1;
  });
}
