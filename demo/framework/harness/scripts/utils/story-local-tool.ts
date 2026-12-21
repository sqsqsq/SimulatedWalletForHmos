import * as fs from 'fs';
import * as path from 'path';
import { isInsideProjectRoot, realProjectPath } from './project-relative-path';
import { assertFencedOwner, readRunControl } from './goal-run-control';
import { isLockStale, readLockRecord } from './goal-run-lock';
import { loadAuthoritativeEvents } from './goal-runner-phase';
import { readExecutionRequestOriginal, type SessionExecutionRequest } from './session-execution-handoff';
import type { StoryToolGrant } from './goal-phase-executor';
import { resolveDesignExtensionBindings, runDesignExtensionAction, STORY_LOCAL_TOOL_TIMING, type DesignExtensionActionResult } from './design-extension-action';

interface SignedStoryAuthority {
  run: string;
  file: string;
  request: SessionExecutionRequest;
  boundary: NonNullable<SessionExecutionRequest['write_boundary']>;
  writeOptions?: SessionExecutionRequest['snapshot_options'];
  storyTools: StoryToolGrant;
}

interface ToolPaths { input: string[]; output: string[] }
const scopeModule = () => require('../../../agents/deepseek-harness/managed-read-scope.cjs') as {
  trustedRun(root: string, reference?: string): SignedStoryAuthority | undefined;
  isStoryAuthor(authority?: SignedStoryAuthority): boolean;
  createScope(root: string, run: string, spillRoot: string, opaque: unknown): unknown;
  storyToolPaths(root: string, scope: unknown, authority: SignedStoryAuthority, args: unknown): ToolPaths | undefined;
};
const same = (a: string, b: string) => path.relative(a, b) === '';
const denied = () => ({ status: 'waiting' as const, reason: 'story_tool_not_authorized', unlock_condition: '核实当前原请求的 Story 工具签发及实际文件路径后继续。' });
const invalidResult = () => ({ status: 'waiting' as const, reason: 'invalid_story_tool_result', unlock_condition: '请扩展维护方核对本次工具返回的实际输出文件，再续办原请求。' });

function assertCurrentStoryInvocation(root: string, authority: SignedStoryAuthority, requestSha: string): void {
  const { request, run, file, storyTools, boundary } = authority;
  const { context, invoke_id } = request;
  const { owner } = context;
  const expected = path.join(run, 'phases', 'design-publication-author', invoke_id, `request-e${owner.epoch}.json`);
  if (request.type !== 'phase_execute_request' || context.adapter !== 'deepseek-harness' || context.attemptId !== invoke_id
    || context.runId !== owner.run_id || !same(file, expected) || !same(root, boundary.projectRoot)) throw new Error('invalid Story invocation');
  const control = readRunControl(run, context.runId);
  if (control) {
    assertFencedOwner(run, owner, 'story_tool');
    const events = loadAuthoritativeEvents(path.join(run, 'events.jsonl'));
    const current = readExecutionRequestOriginal(run, undefined, events);
    if (!current || current.request.invoke_id !== invoke_id || current.reference.sha256 !== requestSha
      || !same(path.resolve(run, current.reference.path), file) || events.some(event => event.invoke_id === invoke_id
        && (event.type === 'agent_invoke_end' || event.type === 'agent_process_settled'))) throw new Error('inactive Story invocation');
  } else {
    // A direct publication uses its existing publication lock, without a Goal
    // run-control file. Its native start is bound to the exact signed original.
    const requestFile = realProjectPath(root, storyTools.request_file, 'Story 原请求');
    const lock = readLockRecord(path.join(path.dirname(requestFile), 'publication.json.lock'));
    const binding = JSON.parse(fs.readFileSync(path.join(path.dirname(file), `binding-e${owner.epoch}.json`), 'utf8'));
    if (context.workflowId !== 'component-design' || owner.kind !== 'process' || owner.epoch !== 1
      || !same(run, path.join(path.dirname(requestFile), 'publication-author')) || !lock || lock.ownerId !== owner.owner_id
      || isLockStale(lock) || binding.request_sha256 !== requestSha) throw new Error('inactive direct Story invocation');
  }
}

export async function runSignedStoryTool(bindingId: string, rawPaths: unknown, signal: AbortSignal): Promise<DesignExtensionActionResult> {
  try {
    if (!/^[a-z][a-z0-9_-]*$/.test(bindingId) || !rawPaths || typeof rawPaths !== 'object' || Array.isArray(rawPaths)) return denied();
    if (Object.keys(rawPaths).some(key => key !== 'input' && key !== 'output')) return denied();
    const root = fs.realpathSync(process.cwd());
    const frameworkRoot = fs.realpathSync(path.resolve(__dirname, '../../..'));
    const { trustedRun, isStoryAuthor, createScope, storyToolPaths } = scopeModule();
    const authority = trustedRun(root, process.env.MAISON_MANAGED_WRITE_REQUEST);
    if (!authority || !isStoryAuthor(authority) || !authority.storyTools || !same(frameworkRoot, fs.realpathSync(authority.request.context.frameworkRoot))) return denied();
    const { request, file, storyTools, boundary } = authority;
    const deadline = request.context.user_deadline_at;
    const reference = JSON.parse(process.env.MAISON_MANAGED_WRITE_REQUEST!);
    assertCurrentStoryInvocation(root, authority, reference.sha256);
    const grant = storyTools.bindings.find(binding => binding.id === bindingId);
    if (!grant || !/^[a-f0-9]{64}$/.test(grant.sha256) || !Array.isArray(storyTools.read_paths) || !storyTools.scratch_dir) return denied();
    const scratch = realProjectPath(root, storyTools.scratch_dir, 'Story 工具临时位置');
    const outputRoot = realProjectPath(root, storyTools.output_root, 'Story 输出根');
    const document = realProjectPath(root, storyTools.document, 'Story 正文');
    if (!same(scratch, path.join(path.dirname(file), 'scratch')) || same(outputRoot, document) || !isInsideProjectRoot(outputRoot, document)) return denied();
    const scope = createScope(root, authority.run, scratch, JSON.parse(process.env.MAISON_DSH_OPAQUE_INPUTS || '{}'));
    const args = { ...(rawPaths as Record<string, unknown>), binding_id: bindingId };
    const paths = storyToolPaths(root, scope, authority, args);
    if (!paths) return denied();
    const binding = resolveDesignExtensionBindings(root, STORY_LOCAL_TOOL_TIMING, storyTools.plugin_id, frameworkRoot)
      .find(item => item.id === bindingId && item.ref === grant.ref && item.enabled);
    if (!binding?.absPath) return denied();
    const result = await runDesignExtensionAction(root, binding, { ...paths, project_root: root, request_file: storyTools.request_file,
      output_root: storyTools.output_root, document: storyTools.document,
      allowed_writes: boundary.domains.map(domain => ({ path: domain.path, match: domain.match,
        ...(domain.excludedPrefixes?.length ? { excludedPrefixes: domain.excludedPrefixes } : {}) })),
      scratch_dir: storyTools.scratch_dir, ...(deadline ? { deadline } : {}) }, { frameworkRoot, deadline, signal, expectedSha256: grant.sha256 });
    if (result.status !== 'success') return result;
    if (!Array.isArray(result.outputs) || result.outputs.length !== paths.output.length || !result.outputs.every(output => typeof output === 'string')
      || (result.observations !== undefined && (!Array.isArray(result.observations) || !result.observations.every(value => typeof value === 'string')))) return invalidResult();
    const returned = storyToolPaths(root, scope, authority, { binding_id: bindingId, input: [], output: result.outputs });
    if (!returned || paths.output.some(output => !returned.output.some(actual => same(path.resolve(root, actual), path.resolve(root, output)))
      || !fs.lstatSync(path.resolve(root, output), { throwIfNoEntry: false })?.isFile())) return invalidResult();
    return { status: 'success', outputs: paths.output, ...(result.observations ? { observations: result.observations } : {}) };
  } catch { return denied(); }
}

/** This is a private branch of check-component-blueprint, called by the native Story tool. */
export async function runStoryToolCli(argv: string[]): Promise<void> {
  const cancellation = new AbortController();
  const stop = () => cancellation.abort();
  const signals = ['SIGINT', 'SIGTERM', 'SIGBREAK'] as const;
  signals.forEach(signal => process.once(signal, stop));
  process.stdin.once('end', stop);
  process.stdin.resume();
  try {
    let result: DesignExtensionActionResult = denied();
    if (argv.length === 4 && argv[0] === '--story-tool' && argv[2] === '--tool-input') {
      try { result = await runSignedStoryTool(argv[1], JSON.parse(argv[3]), cancellation.signal); } catch { /* Invalid tool input remains denied. */ }
    }
    process.stdout.write(JSON.stringify(result));
  } finally {
    signals.forEach(signal => process.removeListener(signal, stop));
    process.stdin.removeListener('end', stop);
    process.stdin.destroy();
  }
}
