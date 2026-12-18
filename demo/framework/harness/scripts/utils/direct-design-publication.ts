import * as fs from 'fs';
import * as path from 'path';
import { randomUUID } from 'crypto';
import { loadFrameworkConfig } from '../../config';
import { loadGoalCapability } from './goal-adapter-capability';
import { adapterModelBinding, assertModelReplay, launchDesignPublicationModelPin } from './adapter-model';
import { effectiveHeadlessUnattended } from './goal-manifest';
import { prepareDesignRequest, readDesignGoalOrigin } from './automatic-request';
import { invokeAgentHeadless, resolveHeadlessInvokePlan } from './agent-invoke';
import { invocationCompleted } from './invocation-completion';
import { capturePhaseInvocationSnapshot } from './phase-write-boundary';
import { acceptedSessionReport, phaseBindingCapture, managedWriteRequestEnv, readSessionExecution, writePhaseExecutionRequestMaterial } from './session-execution-handoff';
import { releaseLock, tryAcquireLock } from './goal-run-lock';
import { realProjectPath } from './project-relative-path';
import { DESIGN_PUBLICATION_AUTHOR, deliverDesignPublication, type DesignPublicationRequest } from './design-publication';
import type { WorkUnitExecutionContext } from './goal-phase-executor';

const { nativeStore } = require('../../../agents/shared/native-request.cjs') as { nativeStore(file: string): string };

function nativeAdapter(sessionRef: string): string {
  if (sessionRef.startsWith('opencode:')) return 'opencode';
  const store = nativeStore(sessionRef.slice(0, sessionRef.lastIndexOf('#')));
  return store === 'dsh' ? 'deepseek-harness' : store;
}

export async function deliverDirectDesignPublication(input: DesignPublicationRequest, argv: Record<string, unknown>) {
  const { projectRoot, frameworkRoot, blueprintId } = input;
  const requestFile = realProjectPath(projectRoot, input.requestFile, '原设计请求');
  const initial = fs.existsSync(requestFile) ? JSON.parse(fs.readFileSync(requestFile, 'utf8')) : undefined;
  const origin = typeof initial?.origin_request === 'string' ? readDesignGoalOrigin(projectRoot, initial.origin_request).manifest : undefined;
  const originDir = origin && path.resolve(projectRoot, origin.report_dir);
  const lockPath = originDir && path.join(originDir, '.runner.lock');
  const lock = lockPath && tryAcquireLock(lockPath, { run_id: origin?.run_id });
  if (lockPath && !lock) throw new Error('原 Goal 正在处理本单。请沿原 Goal 查看或继续当前工作。');
  const runtimeDir = path.join(path.dirname(requestFile), 'publication-author');
  try {
    const pending = originDir && readSessionExecution(originDir);
    if (originDir && pending && !acceptedSessionReport(originDir, pending)) throw new Error('原 Goal 仍有已签发的执行请求。请先沿原 Goal 交回该请求。');
    return await deliverDesignPublication(input, 'direct', async (instruction, guard, deadline) => {
    const prepared = prepareDesignRequest({ ...input, sessionRef: undefined, readonly: true });
    const adapter = origin?.adapter ?? (prepared.intake ? nativeAdapter(prepared.intake.session_ref) : loadFrameworkConfig(projectRoot).agent_adapter);
    if (typeof argv.adapter === 'string' && argv.adapter !== adapter) throw new Error('指定的 adapter 与本单真实原生会话或受管执行绑定不同。');
    const loaded = loadGoalCapability(frameworkRoot, adapter);
    if (!loaded.valid || !loaded.capability) throw new Error('当前宿主 adapter 无法运行独立业务写作：' + loaded.issues.join('；'));
    const pin = launchDesignPublicationModelPin(argv, adapter, projectRoot, { blueprintId, requestFile }, origin?.adapter_model_pin);
    assertModelReplay(pin, projectRoot, process.env, deadline ? Date.parse(deadline) : Infinity);
    const model = adapterModelBinding(pin);
    const authority = effectiveHeadlessUnattended(origin?.unattended);
    const phase = DESIGN_PUBLICATION_AUTHOR;
    const runId = 'publication-' + randomUUID();
    const invokeId = phase + '-' + randomUUID();
    const dir = path.join(runtimeDir, 'phases', phase, invokeId);
    fs.mkdirSync(dir, { recursive: true });
    const promptFile = path.join(dir, 'prompt.md');
    fs.writeFileSync(promptFile, instruction, 'utf8');
    const context: WorkUnitExecutionContext = { runId, feature: blueprintId, workflowId: 'component-design', track: 'full',
      chain: [phase], phase, attemptId: invokeId, owner: { run_id: runId, owner_id: runId, epoch: 1, kind: 'process' },
      projectRoot, frameworkRoot, runDir: runtimeDir, reportDir: path.relative(projectRoot, runtimeDir).replace(/\\/g, '/'),
      adapter, adapterModel: model, user_deadline_at: deadline, authority, instruction, executionRole: 'author',
      runtimeFacts: { receiptRequired: false, resume: true, successor: false }, childEnv: {} };
    const boundary = { ...guard.resolution, feature: blueprintId, phaseOrder: [], domains: guard.resolution.domains ?? [],
      diagnostics: [], unresolvedSourcePhases: [] };
    const original = writePhaseExecutionRequestMaterial({ context, invokeId, purpose: phase, issuedAt: new Date().toISOString(),
      gateTimeoutMs: 0, cleanupReserveMs: 0, preSnapshot: guard.pre, writeBoundary: boundary, snapshotOptions: guard.options });
    const binding = phaseBindingCapture(context, original);
    const plan = resolveHeadlessInvokePlan(adapter, loaded.capability, authority, instruction, { PROMPT: instruction, PROMPT_FILE: promptFile,
      PROJECT_ROOT: projectRoot, FRAMEWORK_ROOT: frameworkRoot, FEATURE: blueprintId, PHASE: phase,
      SKILL_PATH: path.join(frameworkRoot, 'skills', 'project', 'component-design', 'SKILL.md') }, model);
    const result = await invokeAgentHeadless(plan, projectRoot, { authorization: authority, executionRole: 'author', userDeadlineAt: deadline,
      signal: input.signal, extraEnv: managedWriteRequestEnv(runtimeDir, original), beforeSpawn: binding.beforeSpawn,
      outputLogPath: path.join(dir, 'agent-output.log'), toolEventCapture: loaded.capability.tool_event_provenance,
      usageCapture: loaded.capability.usage_capture, containment: { runId, invokeId } });
    const post = capturePhaseInvocationSnapshot(boundary, guard.options);
    return { started: true, ok: invocationCompleted(result),
      detail: result.stderr.startsWith('provider_authorization_unsupported:') ? result.stderr : '独立业务写作交回',
      invokeId, preSnapshot: guard.pre, postSnapshot: post };
    }, runtimeDir);
  } finally { if (lockPath && lock) releaseLock(lockPath, lock.ownerId); }
}
