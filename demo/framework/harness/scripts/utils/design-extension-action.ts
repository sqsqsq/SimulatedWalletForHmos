import { spawn } from 'child_process';
import { createHash } from 'crypto';
import * as fs from 'fs';
import * as path from 'path';
import { isDeepStrictEqual } from 'util';
import { DESIGN_PUBLICATION_TIMING, DESIGN_SOURCE_TIMING, STORY_PUBLICATION_REQUIREMENT_TIMING, STORY_LOCAL_TOOL_TIMING, STORY_REVIEW_TIMING,
  STORY_VALIDATE_TIMING, storyValidationInputFile, loadInstanceExtensions } from '../../extension-loader';
import { killProcessTree } from './agent-invoke';
import { relativeExtensionPath } from './extension-files';
import { ExtensionWriteBusyError, pendingExtensionUpgrades, prepareExtensionPlugins, withExtensionWrite } from './extension-lifecycle';
import { registerExtensionActionUse } from './extension-requests';
import type { ExtensionBinding } from './types';

export { DESIGN_PUBLICATION_TIMING, DESIGN_SOURCE_TIMING, STORY_PUBLICATION_REQUIREMENT_TIMING, STORY_LOCAL_TOOL_TIMING, STORY_REVIEW_TIMING, STORY_VALIDATE_TIMING };
type DesignExtensionTiming = typeof DESIGN_SOURCE_TIMING | typeof DESIGN_PUBLICATION_TIMING | typeof STORY_PUBLICATION_REQUIREMENT_TIMING
  | typeof STORY_LOCAL_TOOL_TIMING | typeof STORY_VALIDATE_TIMING | typeof STORY_REVIEW_TIMING;
type Unavailable = { status: 'waiting' | 'failed'; reason: string; unlock_condition: string; remote_version?: unknown };
export type DesignExtensionActionResult = ({ status: 'success' } & Record<string, unknown>) | Unavailable;

const frameworkDir = path.resolve(__dirname, '../../..');
const actionRunner = path.join(frameworkDir, 'harness', 'scripts', 'hook-runner.mjs');
const defaultIoTimeoutMs = 30 * 60_000;
const maxResultBytes = 64 * 1024;

export function resolveDesignExtensionBindings(
  projectRoot: string, at: DesignExtensionTiming, pluginId?: string, frameworkRoot = frameworkDir,
): ExtensionBinding[] {
  const bundle = loadInstanceExtensions(projectRoot, undefined, { frameworkRoot });
  const pending = pendingExtensionUpgrades(bundle);
  return bundle.bindings.filter(binding => binding.at === at && (pluginId === undefined || binding.ability === pluginId))
    .map(binding => {
      const reason = pending.get(binding.ability);
      return reason ? { ...binding, enabled: false, reason } : binding;
    });
}

type StoryValidationInput = { path: string; sha256: string };

/** Read the actual dependencies whenever the publication coordinator signs or rechecks the scope. */
export function storyValidationInputs(projectRoot: string, binding: ExtensionBinding): StoryValidationInput[] {
  if (binding.at !== STORY_VALIDATE_TIMING) throw new Error('仅 Story 正式专业校验可解析 validation_inputs');
  if (binding.issue) throw new Error(binding.issue);
  return (binding.validationInputs ?? []).map(relative => {
    const file = storyValidationInputFile(binding.rootDir, relative);
    return { path: relativeExtensionPath(fs.realpathSync(projectRoot), file), sha256: createHash('sha256').update(fs.readFileSync(file)).digest('hex') };
  });
}

function unavailable(reason: string, unlock_condition: string): Unavailable {
  return { status: 'waiting', reason, unlock_condition };
}

function parseActionResult(body: Buffer[]): DesignExtensionActionResult {
  try {
    const data = JSON.parse(Buffer.concat(body).toString('utf8'));
    if (data && typeof data === 'object' && !Array.isArray(data)) {
      if (data.status === 'success') return data;
      if ((data.status === 'waiting' || data.status === 'failed') && typeof data.reason === 'string'
        && /^[a-z][a-z0-9_-]{0,63}$/.test(data.reason)
        && typeof data.unlock_condition === 'string' && data.unlock_condition.trim()
        && data.unlock_condition.length <= 500 && !/[\x00-\x1f\x7f]/.test(data.unlock_condition)) {
        return { status: data.status, reason: data.reason, unlock_condition: data.unlock_condition,
          ...(data.reason === 'version_conflict' && data.remote_version ? { remote_version: data.remote_version } : {}) };
      }
    }
  } catch { /* Keep the raw provider output outside reports and author prompts. */ }
  return unavailable('invalid_action_result', '请扩展维护方修复脚本的脱敏结果后继续原请求。');
}

interface ActionOptions {
  deadline?: string;
  signal?: AbortSignal;
  timeoutMs?: number;
  frameworkRoot?: string;
  expectedSha256?: string;
  expectedValidationInputs?: readonly StoryValidationInput[];
}

function actionEnvironment(binding: ExtensionBinding): NodeJS.ProcessEnv {
  const local = binding.at === STORY_PUBLICATION_REQUIREMENT_TIMING || binding.at === STORY_LOCAL_TOOL_TIMING || binding.at === STORY_VALIDATE_TIMING;
  if (!local) return { ...process.env, MAISON_EXTENSION_ROOT: binding.rootDir };
  // Local business tools need the system's executable lookup and scratch location,
  // but must not inherit platform tokens, transport controls or Node preloads.
  const system = new Set(['PATH', 'PATHEXT', 'SYSTEMROOT', 'WINDIR', 'COMSPEC', 'SYSTEMDRIVE',
    'TMP', 'TEMP', 'TMPDIR', 'LANG', 'LC_ALL', 'LC_CTYPE', 'TZ']);
  return { ...Object.fromEntries(Object.entries(process.env).filter(([key]) => system.has(key.toUpperCase()))),
    MAISON_EXTENSION_ROOT: binding.rootDir };
}

function invokeAction(
  binding: ExtensionBinding & { absPath: string }, input: unknown, timeoutMs: number, signal: AbortSignal | undefined, timeout: Unavailable,
): Promise<DesignExtensionActionResult> {
  const stdin = JSON.stringify(input);
  const child = spawn(process.execPath, [actionRunner, binding.absPath], {
    cwd: binding.rootDir, windowsHide: true, shell: false, detached: process.platform !== 'win32',
    stdio: ['pipe', 'pipe', 'ignore'],
    env: actionEnvironment(binding),
  });
  const cancelled = unavailable('action_cancelled', '按原请求的取消处置结束本次调用。');
  const failed = unavailable('action_process_failed', '请扩展维护方检查宿主适配器后继续原请求。');
  return new Promise(resolve => {
    let bytes = 0;
    const chunks: Buffer[] = [];
    let stopping = false;
    let release: (() => void) | undefined;
    const finish = (result: DesignExtensionActionResult) => {
      clearTimeout(timer);
      signal?.removeEventListener('abort', cancel);
      resolve(result);
    };
    const stop = async (result: Unavailable) => {
      if (stopping) return;
      stopping = true;
      if (child.pid) {
        const stopped = await killProcessTree(child.pid);
        if (stopped.kill_error) child.kill('SIGKILL');
      }
      child.stdout.destroy();
      child.stdin.destroy();
      finish(result);
    };
    const cancel = () => { void stop(cancelled); };
    const timer = setTimeout(() => { void stop(timeout); }, timeoutMs);
    signal?.addEventListener('abort', cancel, { once: true });
    child.on('error', () => { if (!stopping) finish(failed); });
    child.on('close', code => {
      release?.();
      if (!stopping) finish(code === 0 ? parseActionResult(chunks) : failed);
    });
    child.stdout.on('data', (chunk: Buffer) => {
      if (stopping) return;
      bytes += chunk.length;
      if (bytes > maxResultBytes) {
        void stop(unavailable('action_result_too_large', '请扩展维护方缩减返回内容，正文应留在项目内文件中。'));
      } else chunks.push(chunk);
    });
    child.stdin.on('error', () => { /* Use the exit result when a provider closes stdin early. */ });
    try {
      if (child.pid) release = registerExtensionActionUse(binding.rootDir, binding.ability, binding.id, child.pid);
    } catch {
      void stop(failed);
      return;
    }
    child.stdin.end(stdin);
    if (signal?.aborted) cancel();
  });
}

export async function runDesignExtensionAction(
  projectRoot: string, binding: ExtensionBinding, input: unknown, options: ActionOptions = {},
): Promise<DesignExtensionActionResult> {
  const { deadline, signal, frameworkRoot = frameworkDir } = options;
  const ioTimeout = options.timeoutMs ?? defaultIoTimeoutMs;
  const remaining = () => deadline === undefined ? Infinity : Date.parse(deadline) - Date.now();
  const due = unavailable('request_deadline', '原请求硬截止已到，请按原请求的截止处置结束。');
  if (signal?.aborted) return unavailable('action_cancelled', '按原请求的取消处置结束本次调用。');
  if (!(remaining() > 0)) return due;
  const { at, id, ability } = binding;
  const notReady = unavailable('binding_unavailable', '请在宿主扩展管理中检查此绑定及其运行资源，再续办原请求。');
  if ((at !== DESIGN_SOURCE_TIMING && at !== DESIGN_PUBLICATION_TIMING && at !== STORY_PUBLICATION_REQUIREMENT_TIMING
    && at !== STORY_LOCAL_TOOL_TIMING && at !== STORY_VALIDATE_TIMING) || !binding.enabled
    || binding.resource !== 'hook_script' || !binding.absPath) return notReady;
  try {
    const initial = loadInstanceExtensions(projectRoot, undefined, { frameworkRoot });
    if (initial.activations[ability]?.length) {
      const prepared = prepareExtensionPlugins(projectRoot, frameworkRoot, () => [ability]);
      if (!prepared.bundle.bindings.some(current => current.ability === ability && current.id === id && current.enabled)) {
        return notReady;
      }
    }
    return await withExtensionWrite(projectRoot, frameworkRoot, () => {
      const current = resolveDesignExtensionBindings(projectRoot, at, ability, frameworkRoot).find(item => item.id === id);
      if (!current?.enabled || !current.absPath || current.resource !== 'hook_script'
        || current.ref !== binding.ref || current.document !== binding.document) {
        return notReady;
      }
      if (options.expectedSha256 !== undefined && createHash('sha256').update(fs.readFileSync(current.absPath)).digest('hex') !== options.expectedSha256) return notReady;
      if (at === STORY_VALIDATE_TIMING && (!isDeepStrictEqual(current.validationInputs ?? [], binding.validationInputs ?? [])
        || options.expectedValidationInputs !== undefined && !isDeepStrictEqual(storyValidationInputs(projectRoot, current), options.expectedValidationInputs))) return notReady;
      const left = remaining();
      if (signal?.aborted) return unavailable('action_cancelled', '按原请求的取消处置结束本次调用。');
      if (!(left > 0)) return due;
      return invokeAction({ ...current, absPath: current.absPath }, input, Math.min(left, ioTimeout), signal,
        left <= ioTimeout ? due : unavailable('action_timeout', '请检查宿主平台可用性，再续办原请求。'));
    });
  } catch (error) {
    return error instanceof ExtensionWriteBusyError
      ? unavailable('extension_management_busy', '待当前宿主扩展管理操作结束后继续原请求。')
      : notReady;
  }
}
