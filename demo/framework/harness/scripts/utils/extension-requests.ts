import { createHash, randomUUID } from 'crypto';
import * as fs from 'fs';
import * as path from 'path';

import { loadFrameworkConfig } from '../../config';
import { readInvokeFinalText } from './agent-invoke';
import { classifyGoalRunsDir } from './goal-runner-phase';
import { assertFencedOwner, readRunControl } from './goal-run-control';
import { FEATURE_LOCK_NAME, isLockStale, readLockRecord, releaseLock, RUN_LOCK_NAME, tryAcquireLock, type LockRecord } from './goal-run-lock';
import { ordinaryFile, relativeExtensionPath, type ExtensionFileChange, type ObserveExtensionWrite } from './extension-files';
import { invocationOutputLogPath, loadAuthoritativeEvents, resolveEffectiveRunEnd, type GoalRunEvent } from './goal-runner-phase';
import { realProjectPath } from './project-relative-path';
import { readPhaseRecoveryFile } from './phase-write-boundary';
import { workUnitMayWritePath } from './repair-responsibility';
import { acceptedSessionReport, readExecutionRequestOriginal, readSessionWriteWindows, type IssuedSessionExecution } from './session-execution-handoff';
import { isExtensionKnowledgeVerifierPhase, observesVerifierExtensionManagement, readSignedExtensionVerifierKnowledge } from './knowledge-context';


type Data = Record<string, unknown>;

function record(value: unknown): Data {
  return value && typeof value === 'object' && !Array.isArray(value) ? value as Data : {};
}

function directories(root: string): string[] {
  if (!fs.existsSync(root)) return [];
  return fs.readdirSync(root, { withFileTypes: true })
    .filter(item => item.isDirectory() && !item.name.startsWith('.'))
    .map(item => path.join(root, item.name));
}

const AUTHOR_PHASES = new Set(['initial-design-author', 'work-unit-author']);

function signedExtensionBindings(phase: string, segments: readonly unknown[]): Data[] {
  if (isExtensionKnowledgeVerifierPhase(phase)) {
    try { return readSignedExtensionVerifierKnowledge(segments)?.bindings.filter(item => item.selected && item.enabled).map(item => ({ ...item })) ?? []; }
    catch { return []; }
  }
  if (!AUTHOR_PHASES.has(phase)) return [];
  return segments.flatMap(segment => {
    const data = record(segment);
    const design = record(data.extension_preparation);
    const rows = phase === 'work-unit-author' ? data.extension_feature_bindings
      : design.at === 'component-design.before_discovery@1' ? design.bindings : undefined;
    return [...Array.isArray(rows) ? rows.map(record) : [],
      ...Array.isArray(data.extension_feature_assets) ? data.extension_feature_assets.map(record) : []];
  });
}

function bindingPaths(binding: Data): Array<{ path: string; skill: boolean }> {
  return [
    ...(typeof binding.path === 'string' ? [{ path: binding.path,
      skill: binding.delivery === 'action' && path.posix.basename(binding.path) === 'SKILL.md' }] : []),
    ...(typeof binding.plugin_manifest === 'string' ? [{ path: binding.plugin_manifest, skill: false }] : []),
  ];
}

export function signedExtensionResourcePaths(phase: string, segments: readonly unknown[]): string[] {
  return [...new Set(signedExtensionBindings(phase, segments).flatMap(binding =>
    bindingPaths(binding).map(item => item.path)))];
}

interface ExtensionRequestReference {
  requestId: string;
  runId: string;
  requestFile: string;
}

interface AuthorRequest extends ExtensionRequestReference {
  runDir: string;
  events: GoalRunEvent[];
  issued: IssuedSessionExecution;
  bindings: Data[];
  settled: boolean;
  resources: Array<{ path: string; skill: boolean }>;
}

type InactiveReason = '运行已结束（run_end）' | '运行锁已失效或已释放' | '原签发 owner 已失活或被接替';

export interface InactiveExtensionRequest extends ExtensionRequestReference {
  reason: InactiveReason;
}

function* issuedExtensionRequests(projectRoot: string, requested?: string, unsettledOnly = false): Generator<AuthorRequest> {
  const features = realProjectPath(projectRoot, loadFrameworkConfig(projectRoot).paths.features_dir, 'paths.features_dir');
  const ownerDirectories = directories(features).flatMap(workspace => [
    workspace,
    // A canonical CU uses one child of the blueprint workspace as its Feature carrier.
    ...directories(workspace).filter(dir => fs.lstatSync(path.join(dir, 'change-unit.yaml'), { throwIfNoEntry: false })?.isFile()),
  ]);
  for (const directory of ownerDirectories) {
    const runsDir = path.join(directory, 'goal-runs');
    if (!fs.lstatSync(runsDir, { throwIfNoEntry: false })?.isDirectory()) continue;
    const { runs } = classifyGoalRunsDir(runsDir);
    for (const runId of runs) {
      const runDir = path.join(runsDir, runId);
      const events = loadAuthoritativeEvents(path.join(runDir, 'events.jsonl'));
      const finished = new Set(events.filter(event => event.type === 'agent_invoke_end').map(event => event.invoke_id));
      const starts = events.filter(event => event.type === 'agent_invoke_start' && event.invoke_id
        && event.phase && (AUTHOR_PHASES.has(event.phase) || isExtensionKnowledgeVerifierPhase(event.phase)));
      for (const start of starts) {
        const requestId = start.invoke_id!;
        if (unsettledOnly && finished.has(requestId)) continue;
        if (requested && !requested.includes('/') && requested !== requestId && requested !== `${runId}:${requestId}`) continue;
        const issued = readExecutionRequestOriginal(runDir, requestId, events);
        if (!issued || issued.request.invoke_id !== requestId || issued.request.context.runId !== runId
          || issued.request.context.phase !== start.phase) continue;
        if (isExtensionKnowledgeVerifierPhase(issued.request.context.phase) && issued.request.write_boundary?.executionRole !== 'verifier') continue;
        const requestFile = relativeExtensionPath(projectRoot, path.join(runDir, issued.reference.path));
        if (requested && requested !== requestId && requested !== `${runId}:${requestId}` && requested !== requestFile) continue;
        const segments = issued.request.context.workInput?.material.segments ?? [];
        const bindings = signedExtensionBindings(issued.request.context.phase, segments);
        const resources = bindings.flatMap(bindingPaths);
        yield { requestId, requestFile, runId, runDir, events, issued, bindings, resources, settled: finished.has(requestId) };
      }
    }
  }
}

function inactiveReason(request: AuthorRequest): InactiveReason | undefined {
  if (resolveEffectiveRunEnd(request.events)) return '运行已结束（run_end）';
  const { runDir, runId } = request;
  const { owner, reportDir } = request.issued.request.context;
  const control = readRunControl(runDir, runId);
  if (control && (control.owner?.owner_id !== owner.owner_id || control.current_epoch !== owner.epoch
    || (control.owner.state !== 'active' && control.owner.state !== 'quiescing'))) return '原签发 owner 已失活或被接替';

  const runnerLock = readLockRecord(path.join(runDir, RUN_LOCK_NAME));
  const featureLock = readLockRecord(path.join(path.dirname(runDir), FEATURE_LOCK_NAME));
  const locks = [runnerLock, featureLock].filter((lock): lock is LockRecord => lock !== null
    && (lock.run_id === runId || (lock === runnerLock && !lock.run_id)) && lock.run_mode !== 'dry'
    && (!lock.report_dir || lock.report_dir === reportDir) && (lock.epoch === undefined || lock.epoch === owner.epoch));
  if (locks.some(lock => !isLockStale(lock))) return;
  if (locks.length) return '运行锁已失效或已释放';

  // A controller can release its process locks after signing a session execution window.
  if (control?.owner?.kind === 'session' && control.owner.state === 'active'
    && Date.parse(control.owner.lease_expires_at ?? '') > Date.now()) return;
  return '运行锁已失效或已释放';
}

interface ExtensionRequestUsage {
  requestIds: string[];
  inactiveRequests: InactiveExtensionRequest[];
}

const actionLockPrefix = '.manifest.lock.action.';

/** Called while the manifest lock fences the binding check and child launch. */
export function registerExtensionActionUse(pluginRoot: string, ability: string, bindingId: string, pid: number): () => void {
  const file = ordinaryFile(path.dirname(pluginRoot), `${actionLockPrefix}${ability}.${bindingId}.${randomUUID()}`);
  const lock = tryAcquireLock(file, { pid });
  if (!lock) throw new Error('无法登记扩展动作占用');
  return () => releaseLock(file, lock.ownerId);
}

function extensionActionUses(projectRoot: string, ability: string, bindingId?: string, readonly = false): string[] {
  const root = path.join(projectRoot, loadFrameworkConfig(projectRoot).paths.extension_dir ?? 'doc/extensions');
  if (!fs.existsSync(root)) return [];
  const prefix = `${actionLockPrefix}${ability}.${bindingId === undefined ? '' : bindingId + '.'}`;
  return fs.readdirSync(root).flatMap(name => {
    if (!name.startsWith(prefix) || !/\.[a-f0-9-]{36}$/.test(name)) return [];
    const file = ordinaryFile(root, name);
    const lock = readLockRecord(file);
    if (!lock) return [];
    if (isLockStale(lock)) {
      // Each file is written once and never reused by another invocation.
      if (!readonly) releaseLock(file, lock.ownerId);
      return [];
    }
    return [`action:${name.slice(actionLockPrefix.length)}`];
  });
}

function extensionRequestUsage(active: AuthorRequest[], inactiveRequests: InactiveExtensionRequest[]): ExtensionRequestUsage {
  const requestIds = active.map(request => active.some(other => request.requestId === other.requestId && request.runId !== other.runId)
    ? request.runId + ':' + request.requestId : request.requestId);
  return { requestIds: [...new Set(requestIds)].sort(), inactiveRequests };
}

export function extensionRequestsUsingAbility(projectRoot: string, ability: string, bindingId?: string, readonly = false): ExtensionRequestUsage {
  const active: AuthorRequest[] = [];
  const inactive: InactiveExtensionRequest[] = [];
  for (const request of issuedExtensionRequests(projectRoot, undefined, true)) {
    if (!request.bindings.some(binding => binding.ability === ability && (bindingId === undefined || binding.id === bindingId))) continue;
    const reason = inactiveReason(request);
    if (reason) inactive.push({ requestId: request.requestId, runId: request.runId, requestFile: request.requestFile, reason });
    else active.push(request);
  }
  const usage = extensionRequestUsage(active, inactive);
  usage.requestIds.push(...extensionActionUses(projectRoot, ability, bindingId, readonly));
  usage.requestIds.sort();
  return usage;
}

export function extensionRequestsUsingResources(projectRoot: string, paths: readonly string[], recursive = false): ExtensionRequestUsage & { paths: string[] } {
  if (!paths.length) return { paths: [], requestIds: [], inactiveRequests: [] };
  const retained = new Set<string>();
  const comparable = (value: string) => process.platform === 'win32' ? value.toLowerCase() : value;
  const files = paths.map(file => ({ file, normalized: comparable(file) }));
  const active: AuthorRequest[] = [];
  const inactive: InactiveExtensionRequest[] = [];
  for (const request of issuedExtensionRequests(projectRoot, undefined, true)) {
    const root = request.issued.request.context.projectRoot;
    const matched = new Set<string>();
    for (const item of request.resources) {
      const resource = comparable(relativeExtensionPath(root, path.resolve(root, item.path)));
      const skill = item.skill ? path.posix.dirname(resource) + '/' : undefined;
      for (const { file, normalized } of files) {
        if (normalized === resource || (skill && normalized.startsWith(skill)) || (recursive && resource.startsWith(normalized + '/'))) matched.add(file);
      }
    }
    if (!matched.size) continue;
    const reason = inactiveReason(request);
    if (reason) inactive.push({ requestId: request.requestId, runId: request.runId, requestFile: request.requestFile, reason });
    else {
      active.push(request);
      for (const file of matched) retained.add(file);
    }
  }
  return { paths: [...retained].sort(), ...extensionRequestUsage(active, inactive) };
}

export function recordExtensionManagementWrites<T>(
  projectRoot: string, work: (observe?: ObserveExtensionWrite) => T,
): T {
  const active = [...issuedExtensionRequests(projectRoot, undefined, true)].filter(actor => {
    const { request } = actor.issued;
    return (request.context.phase === 'initial-design-author' || (request.context.phase === 'work-unit-author'
      && !request.purpose && request.write_boundary?.executionRole === 'author') || request.write_boundary?.executionRole === 'verifier'
      && observesVerifierExtensionManagement(request.context.phase, request.context.workInput?.material.segments ?? [])) && !inactiveReason(actor);
  });
  if (!active.length) return work();
  const produced: ExtensionFileChange[] = [];
  try {
    return work(change => produced.push({ ...change, path: relativeExtensionPath(projectRoot, change.path) }));
  } finally {
    if (produced.length) for (const actor of active) {
      const { owner, feature, phase } = actor.issued.request.context;
      const eventsPath = ordinaryFile(actor.runDir, 'events.jsonl');
      const events = loadAuthoritativeEvents(eventsPath);
      if (events.some(event => event.type === 'agent_invoke_end' && event.invoke_id === actor.requestId)
        || inactiveReason({ ...actor, events })) continue;
      const current = readRunControl(actor.runDir, owner.run_id);
      if (current?.owner?.owner_id !== owner.owner_id || current.current_epoch !== owner.epoch || current.owner.state !== 'active') continue;
      assertFencedOwner(actor.runDir, owner, 'extension_management_observed');
      const observation = {
        ts: new Date().toISOString(), type: 'phase_write_observed', producer: 'extension-management', phase,
        invoke_id: actor.requestId, feature, owner_id: owner.owner_id, owner_epoch: owner.epoch, produced,
      };
      fs.appendFileSync(eventsPath, JSON.stringify(observation) + '\n', 'utf8');
    }
  }
}

function resultLines(text: string, bindings: Data[]): Data[] {
  const results: Data[] = [];
  for (const line of text.split(/\r?\n/)) {
    const match = /^\s*extension-result:\s*(\{.*\})\s*$/.exec(line);
    if (!match) continue;
    try {
      const item = record(JSON.parse(match[1]));
      if (bindings.some(binding => binding.ability === item.ability && binding.id === item.binding)
        && ['reused', 'generated', 'skipped', 'failed', 'read'].includes(String(item.status))) {
        results.push({
          ability: item.ability, binding: item.binding, status: item.status, evidence: 'author-report',
          ...(typeof item.reason === 'string' ? { reason: item.reason } : {}),
          ...(Array.isArray(item.artifacts) ? { reportedArtifacts: item.artifacts.filter(value => typeof value === 'string') } : {}),
        });
      }
    } catch { /* A malformed result line does not establish participation. */ }
  }
  return results;
}

function* linkedAuthorReports(
  projectRoot: string, request: { issued: IssuedSessionExecution; runDir: string; events: readonly GoalRunEvent[] },
  accepted: NonNullable<ReturnType<typeof acceptedSessionReport>>,
) {
  const { issued, runDir, events } = request;
  const { postSnapshot, report, event } = accepted;
  const boundary = issued.request.write_boundary;
  if (!postSnapshot || !report.details || !boundary || 'write_evidence_rejected' in event) return;
  const windows = readSessionWriteWindows(runDir, issued, postSnapshot, events);
  if (windows?.kind !== 'checked' || windows.window !== 'execution_window') return;
  const returned = new Map(windows.returned.filter(write => (write.how === 'added' || write.how === 'modified')
    && workUnitMayWritePath(boundary, write.path, issued.request.snapshot_options)).map(write => [write.path, write.postSha256]));
  const originalRoot = issued.request.context.projectRoot;

  for (const link of report.details.matchAll(/(?<!!)\[[^\]\r\n]+\]\((?:<([^>\r\n]+)>|([^)\r\n]+))\)/g)) {
    try {
      const ref = decodeURIComponent((link[1] ?? link[2]).trim().split('#', 1)[0]);
      if (!/\.(?:md|txt)$/i.test(ref)) continue;
      const relative = relativeExtensionPath(originalRoot, path.resolve(originalRoot, ref));
      const hash = returned.get(relative);
      if (!hash || !postSnapshot.entries.some(entry => entry.path === relative && entry.kind === 'file' && entry.sha256 === hash)) continue;
      const { bytes } = readPhaseRecoveryFile(projectRoot, path.resolve(projectRoot, relative));
      if (bytes && createHash('sha256').update(bytes).digest('hex') === hash) {
        yield { relative, text: bytes.toString('utf8') };
      }
    } catch { /* Missing, changed or redirected paths do not establish a historical report. */ }
  }
}

export function inspectExtensionRequest(projectRoot: string, request: string, ability?: string): Record<string, unknown> {
  let reference = request.replace(/\\/g, '/').replace(/^\.\//, '');
  if (reference.includes('/')) {
    reference = path.relative(projectRoot, realProjectPath(projectRoot, reference, 'extension --request')).replace(/\\/g, '/');
  }
  const matches = [...issuedExtensionRequests(projectRoot, reference)];
  if (matches.length !== 1) return {
    request,
    message: matches.length > 1
      ? '请求 ID 对应多个记录，请使用签发请求的项目相对路径'
      : '没有可核对的签发请求原件。直接调用的结果请查原会话交回。',
  };
  const [match] = matches;
  const bindings = match.bindings.filter(binding => !ability || binding.ability === ability);
  const accepted = match.settled && acceptedSessionReport(match.runDir, match.issued, match.events);
  const output = !match.settled ? '' : accepted ? accepted.report.details ?? ''
    : readInvokeFinalText('', invocationOutputLogPath(match.runDir, match.issued.request.context.phase, match.requestId),
      match.issued.request.context.adapter) ?? '';
  const results = resultLines(output, bindings);
  const alreadyReported = (ability: unknown, binding: unknown): boolean => results.some(item => item.ability === ability && item.binding === binding);
  if (accepted && bindings.some(binding => !alreadyReported(binding.ability, binding.id))) {
    for (const document of linkedAuthorReports(projectRoot, match, accepted)) {
      for (const result of resultLines(document.text, bindings)) {
        if (!alreadyReported(result.ability, result.binding)) {
          results.push({ ...result, reportPath: document.relative });
        }
      }
    }
  }
  return {
    requestId: match.requestId, runId: match.runId, requestFile: match.requestFile, settled: match.settled,
    bindings, results,
    ...(results.length ? {} : {
      message: bindings.length ? '签发原件可核对，现有交回未提供可核对的扩展结果。' : '签发原件没有该范围的扩展绑定。',
    }),
  };
}
