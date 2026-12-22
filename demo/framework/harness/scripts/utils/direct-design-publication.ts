import * as fs from 'fs';
import * as path from 'path';
import { createHash, randomUUID } from 'crypto';
import { loadFrameworkConfig } from '../../config';
import { loadGoalCapability } from './goal-adapter-capability';
import { loadLocalConfig } from './framework-local-config';
import { adapterModelBinding, assertModelReplay, dshManagedPreflightFailure, independentVerifierSelection, launchDesignPublicationModelPin, parseAdapterModelBinding } from './adapter-model';
import { effectiveHeadlessUnattended } from './goal-manifest';
import { prepareDesignRequest, readDesignGoalOrigin } from './automatic-request';
import { agentEventsLogPath, invokeAgentHeadless, isRecoverableProviderSessionReason, providerSessionRebuildReason, readInvokeFinalText,
  readProviderSessionId, resolveHeadlessInvokePlan, supportsNativeReadonlyInvocation, withNativeReadonlyPlan, withVerifierImageInputs } from './agent-invoke';
import { invocationCompleted, managedDshPreflightDetail } from './invocation-completion';
import { capturePhaseInvocationSnapshot, completedInvocationWritePaths, phaseWriteWindows } from './phase-write-boundary';
import { cleanReadonlyWriteWindow, hasReadonlySnapshotScope, phaseBindingCapture, managedWriteRequestEnv, readHandoffMaterial,
  writePhaseExecutionRequestMaterial, type SessionExecutionRequest } from './session-execution-handoff';
import { realProjectPath } from './project-relative-path';
import { DESIGN_PUBLICATION_AUTHOR, DESIGN_PUBLICATION_VERIFIER, deliverDesignPublication, publicationInvocationGuard, publicationInvocationMatches,
  readPublicationFeedback, reusablePublicationHandback, submitPublicationResponse,
  type DesignPublicationRequest, type DesignPublicationResult, type PublicationExecutor, type PublicationInvocationGuard,
  type PublicationInvocationOutcome } from './design-publication';
import type { WorkUnitExecutionContext } from './goal-phase-executor';
import { independentNativeFinal } from './independent-request-observations';
import { stableStringify } from './evidence-bytes';
import { storyReviewAccessForInvocation, storyReviewCapability } from './story-review-access';

const { nativeStore } = require('../../../agents/shared/native-request.cjs') as { nativeStore(file: string): string };

function nativeAdapter(sessionRef: string): string {
  if (sessionRef.startsWith('opencode:')) return 'opencode';
  const store = nativeStore(sessionRef.slice(0, sessionRef.lastIndexOf('#')));
  return store === 'dsh' ? 'deepseek-harness' : store;
}

type PublicationPhase = typeof DESIGN_PUBLICATION_AUTHOR | typeof DESIGN_PUBLICATION_VERIFIER;
type DirectInvocation = { request: SessionExecutionRequest; outcome: PublicationInvocationOutcome; providerSessionId?: string; rebuildReason?: string };
const same = (a: string, b: string) => path.relative(a, b) === '';
const relative = (root: string, file: string) => path.relative(root, file).replace(/\\/g, '/');
const equal = (a: unknown, b: unknown) => stableStringify(a) === stableStringify(b);

/** Search only this request's role-specific, actually bound invocation originals. */
function directInvocations(input: DesignPublicationRequest, runtimeDir: string, phase: PublicationPhase): DirectInvocation[] {
  const directory = path.join(runtimeDir, 'phases', phase);
  if (!fs.existsSync(directory)) return [];
  const invocations = fs.readdirSync(directory, { withFileTypes: true }).filter(entry => entry.isDirectory()).flatMap<DirectInvocation>(({ name: invokeId }) => {
    try {
      const dir = path.join(directory, invokeId);
      const requestBytes = fs.readFileSync(path.join(dir, 'request-e1.json'));
      const request = JSON.parse(requestBytes.toString('utf8')) as SessionExecutionRequest;
      const requestSha = createHash('sha256').update(requestBytes).digest('hex');
      const bindingPath = path.join(dir, 'binding-e1.json');
      const binding = fs.existsSync(bindingPath) ? JSON.parse(fs.readFileSync(bindingPath, 'utf8')) : undefined;
      const context = request.context;
      const reportPath = path.join(dir, 'design-result.json');
      const report = fs.existsSync(reportPath) ? JSON.parse(fs.readFileSync(reportPath, 'utf8')) as {
        outcome: PublicationInvocationOutcome; nativeSessionRebuildReason?: string; request_sha256?: string;
      } : undefined;
      const managedDsh = context.adapter === 'deepseek-harness' && context.authority?.managed_execution_only;
      const preflight = managedDsh && report && managedDshPreflightDetail(report.outcome) && report.request_sha256 === requestSha;
      const role = phase === DESIGN_PUBLICATION_AUTHOR ? 'author' : 'verifier';
      if (request.type !== 'phase_execute_request' || request.invoke_id !== invokeId || context.attemptId !== invokeId
        || context.phase !== phase || request.write_boundary?.executionRole !== role || context.feature !== input.blueprintId
        || !same(context.projectRoot, input.projectRoot) || !same(context.runDir, runtimeDir) || !same(context.frameworkRoot, input.frameworkRoot)
        || (binding ? binding.request_sha256 !== requestSha : !preflight)
        || report && report.outcome.invokeId !== invokeId) return [];
      const log = path.join(dir, 'agent-output.log');
      const events = agentEventsLogPath(log);
      const stream = fs.existsSync(events) ? events : log;
      let observed: string | undefined;
      let conflict = false;
      try { observed = readProviderSessionId(stream, context.adapter); }
      catch { conflict = true; }
      const returned = report?.outcome.providerSessionId;
      conflict ||= Boolean(observed && returned && observed !== returned);
      conflict ||= Boolean(preflight && (observed ?? returned) && (observed ?? returned) !== context.provider_session_id);
      const actualSession = conflict ? undefined : observed ?? returned;
      // A failed continuation may have no new native session observation. Its
      // original signed SID can still be resumed after the actual failure clears.
      const continuation = !managedDsh || preflight;
      const providerSessionId = conflict ? undefined : actualSession ?? (continuation ? context.provider_session_id : undefined);
      if (!report) return [{ request, providerSessionId, rebuildReason: conflict ? 'provider_session_id_conflict' : undefined,
        outcome: { started: true, ok: false, invokeId, detail: '原签发调用尚无实际交回报告。' } }];
      const nativeReview = phase !== DESIGN_PUBLICATION_VERIFIER || Boolean(actualSession && fs.existsSync(stream) && report.outcome.output
        && independentNativeFinal(fs.readFileSync(stream, 'utf8'), context.adapter, context.adapterModel, actualSession) === report.outcome.output);
      return [{ request, outcome: { ...report.outcome, ok: report.outcome.ok && !conflict && nativeReview,
        reportRef: relative(input.projectRoot, reportPath), providerSessionId: actualSession },
        providerSessionId, rebuildReason: conflict ? 'provider_session_id_conflict' : report.nativeSessionRebuildReason }];
    } catch { return []; }
  });
  return invocations.sort((a, b) => Date.parse(b.request.issued_at) - Date.parse(a.request.issued_at));
}

function invocationMaterial(instruction: string, guard: PublicationInvocationGuard) {
  return { segments: [...guard.material ?? [instruction]], ...(guard.imageInputs?.length ? { imageInputs: guard.imageInputs } : {}) };
}

export async function deliverDirectDesignPublication(input: DesignPublicationRequest, argv: Record<string, unknown>): Promise<DesignPublicationResult> {
  const { projectRoot, frameworkRoot, blueprintId } = input;
  const requestFile = realProjectPath(projectRoot, input.requestFile, '原设计请求');
  const initial = fs.existsSync(requestFile) ? JSON.parse(fs.readFileSync(requestFile, 'utf8')) : undefined;
  const origin = typeof initial?.origin_request === 'string' ? readDesignGoalOrigin(projectRoot, initial.origin_request).manifest : undefined;
  if (origin) {
    if (input.publicationResponse) await submitPublicationResponse(input, input.publicationResponse, { pendingOwner: true });
    const feedback = readPublicationFeedback(input);
    const { goalHarnessCommand } = require('../goal-mode-entry') as typeof import('../goal-mode-entry');
    return { status: feedback ? 'needs_owner' : 'waiting', reason: '本单已经归属原 Goal。', unlock_condition: '由原 Goal 的执行者处理本单未了交付。',
      request_file: relative(projectRoot, requestFile), ...(feedback ? { feedback_invoke_id: feedback.feedback_invoke_id, findings: feedback.findings } : {}),
      next_command: goalHarnessCommand(frameworkRoot, 'goal-mode-entry.ts', ['--project-root', projectRoot, '--framework-root', frameworkRoot,
        '--feature', origin.feature, '--run-id', origin.run_id, '--adapter', origin.adapter ?? loadFrameworkConfig(projectRoot).agent_adapter, '--run-mode', 'attended', '--next']) };
  }
  const runtimeDir = path.join(path.dirname(requestFile), 'publication-author');
  const executor = (phase: PublicationPhase): PublicationExecutor => async (instruction, baseGuard, deadline) => {
    const verifier = phase === DESIGN_PUBLICATION_VERIFIER;
    const executionRole = verifier ? 'verifier' : 'author';
    const expired = () => !!deadline && !(Date.parse(deadline) > Date.now());
    if (expired() || input.signal?.aborted) return { started: false, ok: false, status: 'waiting', detail: '原请求已到硬截止或已取消。' };
    const prepared = prepareDesignRequest({ ...input, sessionRef: undefined, readonly: true });
    const authorAdapter = prepared.intake ? nativeAdapter(prepared.intake.session_ref) : loadFrameworkConfig(projectRoot).agent_adapter;
    if (typeof argv.adapter === 'string' && argv.adapter !== authorAdapter) throw new Error('指定的 adapter 与本单真实原生会话或受管执行绑定不同。');
    const authors = directInvocations(input, runtimeDir, DESIGN_PUBLICATION_AUTHOR);
    const readers = directInvocations(input, runtimeDir, DESIGN_PUBLICATION_VERIFIER);
    const sameRole = verifier ? readers : authors;
    const otherRoleSessions = new Set((verifier ? authors : readers).flatMap(item => item.providerSessionId ? [item.providerSessionId] : []));
    const latest = sameRole[0];
    const material = invocationMaterial(instruction, baseGuard);
    const matching = latest && publicationInvocationMatches(latest.request, baseGuard)
      && equal(material.segments, latest.request.context.workInput?.material.segments)
      && equal(material.imageInputs ?? [], latest.request.context.workInput?.material.imageInputs ?? []);
    if (matching && (!latest.providerSessionId || !otherRoleSessions.has(latest.providerSessionId))
      && reusablePublicationHandback(latest.outcome, baseGuard)) return latest.outcome;
    const previous = matching || !baseGuard.resumeInvocationId ? latest
      : sameRole.find(item => item.request.invoke_id === baseGuard.resumeInvocationId);
    // The author's frozen model is also the default for a first independent reader.
    const frozenAuthor = authors[0]?.request.context;
    let adapter = authorAdapter;
    let pin: ReturnType<typeof launchDesignPublicationModelPin>;
    const preflightFailure = (error: unknown): PublicationInvocationOutcome => ({ started: false, ok: false, skipped: true, status: 'waiting',
      detail: dshManagedPreflightFailure(executionRole, error) });
    try {
      const authorPin = launchDesignPublicationModelPin(argv, authorAdapter, projectRoot, { blueprintId, requestFile },
        frozenAuthor ? parseAdapterModelBinding(frozenAuthor.adapter, frozenAuthor.adapterModel) : undefined);
      if (verifier) {
        const previousReader = previous?.request.context ?? latest?.request.context;
        adapter = previousReader?.adapter ?? loadLocalConfig(projectRoot)?.independent_verifier?.adapter ?? authorAdapter;
        ({ adapter, pin } = independentVerifierSelection(projectRoot,
          { adapter: authorAdapter, adapter_model_pin: authorPin, user_deadline_at: deadline }, previousReader));
      } else pin = authorPin;
      assertModelReplay(pin, projectRoot, process.env, deadline ? Date.parse(deadline) : Infinity);
    } catch (error) {
      if (adapter === 'deepseek-harness') return preflightFailure(error);
      throw error;
    }
    const loaded = loadGoalCapability(frameworkRoot, adapter);
    if (!loaded.valid || !loaded.capability) throw new Error('当前宿主 adapter 无法运行本单专业调用：' + loaded.issues.join('；'));
    const model = adapterModelBinding(pin);
    const authority = { ...effectiveHeadlessUnattended(undefined), ...(adapter === 'deepseek-harness' ? { managed_execution_only: true as const } : {}) };
    const priorContext = previous?.request.context;
    const rebuild = priorContext && providerSessionRebuildReason(adapter, { previousAuthorization: priorContext.authority, authorization: authority });
    const priorSession = previous && previous.providerSessionId && priorContext?.adapter === adapter && priorContext.adapterModel === model
      && !rebuild && !isRecoverableProviderSessionReason(previous.rebuildReason)
      && !otherRoleSessions.has(previous.providerSessionId) ? previous.providerSessionId : undefined;

    const invoke = async (providerSessionId?: string) => {
      const runId = 'publication-' + randomUUID();
      const invokeId = phase + '-' + randomUUID();
      const dir = path.join(runtimeDir, 'phases', phase, invokeId);
      const guard = publicationInvocationGuard(baseGuard, dir);
      const text = guard.storyTools?.scratch_dir ? `${instruction}\n\n本调用核准的临时位置：${guard.storyTools.scratch_dir}。` : instruction;
      fs.mkdirSync(dir, { recursive: true });
      const promptFile = path.join(dir, 'prompt.md');
      fs.writeFileSync(promptFile, text, 'utf8');
      const context: WorkUnitExecutionContext = { runId, feature: blueprintId, workflowId: 'component-design', track: 'full',
        chain: [phase], phase, attemptId: invokeId, owner: { run_id: runId, owner_id: guard.storyPublicationOwner ?? runId, epoch: 1, kind: 'process' },
        projectRoot, frameworkRoot, runDir: runtimeDir, reportDir: relative(projectRoot, runtimeDir),
        adapter, adapterModel: model, user_deadline_at: deadline, authority, instruction: text, executionRole,
        ...(providerSessionId ? { provider_session_id: providerSessionId } : {}),
        workInput: { material: { purpose: phase, ...material, ...(guard.storyTools ? { storyTools: guard.storyTools } : {}) } },
        runtimeFacts: { receiptRequired: false, resume: true, successor: false }, childEnv: {} };
      const boundary = { ...guard.resolution, feature: blueprintId, phaseOrder: [], domains: guard.resolution.domains ?? [],
        diagnostics: [], unresolvedSourcePhases: [] };
      const original = writePhaseExecutionRequestMaterial({ context, invokeId, purpose: phase, issuedAt: new Date().toISOString(),
        gateTimeoutMs: 0, cleanupReserveMs: 0, preSnapshot: guard.pre, writeBoundary: boundary, snapshotOptions: guard.options });
      const binding = phaseBindingCapture(context, original);
      const readonly = verifier && (supportsNativeReadonlyInvocation(adapter) || !hasReadonlySnapshotScope(original.request));
      const log = path.join(dir, 'agent-output.log');
      let actualPlan: ReturnType<typeof resolveHeadlessInvokePlan> | undefined;
      const invokeNative = async () => {
        let plan: ReturnType<typeof resolveHeadlessInvokePlan>;
        try {
          const nativePlan = resolveHeadlessInvokePlan(adapter, loaded.capability!, authority, text, { PROMPT: text, PROMPT_FILE: promptFile,
            PROJECT_ROOT: projectRoot, FRAMEWORK_ROOT: frameworkRoot, FEATURE: blueprintId, PHASE: phase,
            SKILL_PATH: path.join(frameworkRoot, 'skills', 'project', 'component-design', 'SKILL.md') }, model);
          plan = withNativeReadonlyPlan(verifier ? withVerifierImageInputs(nativePlan, projectRoot, guard.imageInputs) : nativePlan, frameworkRoot, readonly);
          actualPlan = plan;
        } catch (error) {
          if (adapter !== 'deepseek-harness') throw error;
          return { exitCode: 1, stdout: '', stderr: dshManagedPreflightFailure(executionRole, error), command: 'dsh', skipped: true };
        }
        return invokeAgentHeadless(plan, projectRoot, { authorization: authority, executionRole, readonlyInvocation: readonly,
          providerSessionId, userDeadlineAt: deadline, signal: input.signal, extraEnv: managedWriteRequestEnv(runtimeDir, original),
          beforeSpawn: binding.beforeSpawn, outputLogPath: log, toolEventCapture: loaded.capability!.tool_event_provenance,
          usageCapture: loaded.capability!.usage_capture, containment: { runId, invokeId } });
      };
      const result: Awaited<ReturnType<typeof invokeAgentHeadless>> = await invokeNative();
      const post = capturePhaseInvocationSnapshot(boundary, guard.options);
      const reference = binding.fields().binding_snapshot;
      const bound = reference ? readHandoffMaterial<{ request_sha256: string; snapshot: typeof guard.pre }>(runtimeDir, reference) : undefined;
      const bindingSnapshot = bound?.request_sha256 === original.reference.sha256 ? bound.snapshot : undefined;
      const cleanWindow = cleanReadonlyWriteWindow(phaseWriteWindows(guard.pre, bindingSnapshot ?? null, post));
      const audit = agentEventsLogPath(log);
      const raw = fs.existsSync(audit) ? fs.readFileSync(audit, 'utf8') : result.stdout;
      const session = result.provider_session_id;
      const roleSessionValid = !session || !otherRoleSessions.has(session);
      const output = verifier ? session && roleSessionValid ? independentNativeFinal(raw, adapter, model, session) : undefined
        : readInvokeFinalText(result.stdout, log, adapter) ?? '';
      const verified = !verifier || !!output && !!bindingSnapshot && cleanWindow
        && (result.readonly_enforced === true || !readonly && hasReadonlySnapshotScope(original.request))
        && completedInvocationWritePaths(projectRoot, adapter, raw).size === 0;
      const report = path.join(dir, 'design-result.json');
      const preflight = managedDshPreflightDetail(result);
      const storyReviewAccess = verifier && verified && roleSessionValid && invocationCompleted(result)
        ? storyReviewAccessForInvocation(original.request, session, raw, actualPlan?.argv) : undefined;
      const outcome: PublicationInvocationOutcome = { started: !result.skipped, ok: invocationCompleted(result) && verified && roleSessionValid,
        ...(result.skipped ? { skipped: true, status: 'waiting' as const } : {}),
        detail: !roleSessionValid ? '本单专业写作和独立审读不能共用原生会话。'
          : preflight ?? (result.interrupted || result.timed_out ? '本单原请求已取消或到硬截止；保留实际成果。'
          : result.stderr.startsWith('provider_authorization_unsupported:') ? result.stderr
          : verifier && !verified ? '本单独立审读缺少准确原生结论、独立身份或有效只读交回。'
            : verifier ? '独立业务稿审读交回' : '专用业务写作交回'),
        output: result.skipped ? undefined : output, invokeId, preSnapshot: guard.pre, bindingSnapshot, postSnapshot: post,
        ...(storyReviewAccess ? { storyReviewAccess } : {}),
        ...(session ? { providerSessionId: session } : {}), reportRef: relative(projectRoot, report) };
      fs.writeFileSync(report, JSON.stringify({ outcome, nativeSessionRebuildReason: result.nativeSessionRebuildReason,
        ...(preflight ? { request_sha256: original.reference.sha256 } : {}) }) + '\n', { flag: 'wx' });
      return { outcome, rebuildReason: result.interrupted || result.timed_out ? undefined : result.nativeSessionRebuildReason, cleanWindow };
    };
    const returned = await invoke(priorSession);
    if (!returned.outcome.ok && !returned.outcome.skipped && priorSession && returned.cleanWindow && !expired() && !input.signal?.aborted
      && isRecoverableProviderSessionReason(returned.rebuildReason)) return (await invoke()).outcome;
    return returned.outcome;
  };
  const reviewCapability = () => {
    const reader = directInvocations(input, runtimeDir, DESIGN_PUBLICATION_VERIFIER)[0]?.request.context;
    return reader && storyReviewCapability(reader.adapter, reader.adapterModel);
  };
  return await deliverDesignPublication({ ...input, reviewRestart: true, reviewCapability }, input.beforeConstruction ? 'construction' : 'direct', executor(DESIGN_PUBLICATION_AUTHOR),
    runtimeDir, executor(DESIGN_PUBLICATION_VERIFIER));
}
