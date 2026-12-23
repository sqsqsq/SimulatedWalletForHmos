/**
 * Agent headless invoke — structured spawn for claude -p / codex exec / cursor-agent -p.
 */

import * as fs from 'fs';
import * as path from 'path';
import { execFile, spawn, type ChildProcess } from 'child_process';
import crossSpawn from 'cross-spawn';
import { loadFrameworkConfig } from '../../config';
import type { UnattendedContract } from './goal-manifest';
import { readOpaqueRequestBuildInputs } from './request-execution-inputs';
import type { GoalCapabilitySpec } from './goal-adapter-capability';
import {
  formatHeadlessBinaryIssue,
  headlessBinarySpawnable,
  resolveHeadlessBinary,
  shouldUseCrossSpawn,
  type ResolvedHeadlessBinary,
} from './headless-binary-resolve';
import { codexTerminalFailureStatus } from './goal-headless-sentinel';
import { MAISON_GOAL_HEADLESS_ENV, MAISON_GOAL_MODEL_PIN_ENV, applyGoalModelPinEnv } from './phase-state';
import { deleteEnvKeyCaseInsensitive, sanitizeSpawnEnv, stripTrustAnchorEnv } from './process-integrity';
import { createDshUsageCapture, deriveInvokeUsage, type AgentInvokeUsage, type UsageCaptureMethod } from './usage-capture';
import { extractClaudeFinalResultText, extractCursorFinalResultText, parseEnvelopeLine } from './claude-envelope';
import { parseAdapterModelBinding, assertModelReplay, dshForegroundPatchArgs, dshModelHome, dshManagedPreflightFailure, openCodeModelHome, verifyOpenCodeModelConfig, verifyNativeModelCatalogue, nativeOpenCodeModelMismatch, assertClaudeModelRoute, modelMismatch, observedMainModel, verifyDshModelConfig, nativeDshModelMismatch, nativeCodexSessionFile, nativeCodexModelMismatch } from './adapter-model';
import { realProjectPath } from './project-relative-path';
import { sha256File } from './evidence-bytes';
import type { HandoffReference } from './session-execution-handoff';
import {
  createCodexTerminalScanner,
  extractCodexAgentMessageText,
  extractDshFinalText,
  extractOpenCodeFinalText,
  extractProviderSessionId,
  extractProviderFinalText,
  isProviderToolResult,
  resolveTerminalEventParser,
  type CodexTerminalScanner,
  type TerminalEventParser,
} from './codex-terminal-events';
export { readProviderSessionId, extractProviderSessionId, extractProviderFinalText } from './codex-terminal-events';

export interface InvokeTemplateVars {
  PROMPT_FILE: string;
  PROMPT: string;
  SKILL_PATH: string;
  PROJECT_ROOT: string;
  FRAMEWORK_ROOT: string;
  FEATURE: string;
  PHASE: string;
}

/**
 * Tokenize templates with this sentinel, then swap for real prompt as a single argv element.
 * Argv-inline path is for CUSTOM external adapters only (planFromTemplate). Known structured
 * adapters (claude/codex/cursor) deliver the prompt via stdin instead — a multi-line prompt as an
 * argv element is truncated at the first newline by cmd.exe on Windows .cmd shims. A custom
 * headless_invoke that embeds {{PROMPT}} and runs through a .cmd on Windows can still hit this.
 */
export const PROMPT_ARGV_SENTINEL = '__MAISON_GOAL_PROMPT_ARGV__';

const KNOWN_STRUCTURED_ADAPTERS = new Set(['claude', 'codeagent', 'codex', 'cursor', 'chrys', 'opencode', 'deepseek-harness']);

/** Cursor headless CLI candidates (official name first). */
export const CURSOR_HEADLESS_BINARY_CANDIDATES = ['cursor-agent', 'agent'] as const;
export const CLAUDE_HEADLESS_BINARY_CANDIDATES = ['claude'] as const;
/** codeagent（Claude Code 内核 fork，plan c7a9e2f4）：CLI=codeagentcli，argv 与 claude -p 等价（2026-07-29 宿主实证）。 */
export const CODEAGENT_HEADLESS_BINARY_CANDIDATES = ['codeagentcli'] as const;
export const CODEX_HEADLESS_BINARY_CANDIDATES = ['codex'] as const;
export const CHRYS_HEADLESS_BINARY_CANDIDATES = ['chrys'] as const;
export const OPENCODE_HEADLESS_BINARY_CANDIDATES = ['opencode'] as const;
export const DEEPSEEK_HARNESS_BINARY_CANDIDATES = ['dsh'] as const;

export const STRUCTURED_BINARY_CANDIDATES: Record<string, readonly string[]> = {
  cursor: CURSOR_HEADLESS_BINARY_CANDIDATES,
  claude: CLAUDE_HEADLESS_BINARY_CANDIDATES,
  codeagent: CODEAGENT_HEADLESS_BINARY_CANDIDATES,
  codex: CODEX_HEADLESS_BINARY_CANDIDATES,
  chrys: CHRYS_HEADLESS_BINARY_CANDIDATES,
  opencode: OPENCODE_HEADLESS_BINARY_CANDIDATES,
  'deepseek-harness': DEEPSEEK_HARNESS_BINARY_CANDIDATES,
};

/**
 * No native stdout/stderr growth for this window interrupts an uncompleted invocation.
 * The default remains twice the 45min coding build limit. Public tool overrides extend
 * the window below; active output still refreshes it rather than spending an author budget.
 */
export const DEFAULT_AGENT_OUTPUT_IDLE_MS = 90 * 60 * 1000;

export function resolveAgentOutputIdleMs(projectRoot: string): number {
  try {
    const toolchain = loadFrameworkConfig(projectRoot).toolchain;
    const toolTimeoutMs = Math.max(toolchain?.hvigor?.timeoutMs ?? 0, toolchain?.hmosDevice?.aaTestTimeoutMs ?? 0);
    // Retain 45min for the other checks/reporting: above the known 43.1min regression wall time,
    // not a claim that it bounds every tool's silence. Defaults 45min/15min still fit the 90min floor.
    return Math.max(DEFAULT_AGENT_OUTPUT_IDLE_MS, toolTimeoutMs + DEFAULT_AGENT_OUTPUT_IDLE_MS / 2);
  } catch {
    return DEFAULT_AGENT_OUTPUT_IDLE_MS;
  }
}

/**
 * t4 完成观测：命中后等待自然退出的宽限。
 * 给足一个正常收尾的窗口（agent 可能正在写最后一行日志），又不至于把"已完成"拖长——
 * 实际生效值再取 min(该值, deadlineMs - now)。
 */
export const DEFAULT_COMPLETION_GRACE_MS = 5_000;

/** Grace after child `exit` before forcing resolve when `close` never arrives (lingering pipe). */
export const DEFAULT_CHILD_SETTLE_GRACE_MS = 3_000;

/** Hard deadline after kill requested when neither `exit` nor `close` arrives. */
export const DEFAULT_FORCE_SETTLE_AFTER_KILL_MS = 5_000;

/** Max wait for killProcessTree — kill is best-effort observability after this. */
export const DEFAULT_KILL_PROCESS_TREE_WAIT_MS = 10_000;

/** Max wait to drain in-flight kill after child settled — invoke must not hang here. */
export const DEFAULT_KILL_INFLIGHT_DRAIN_MS = 1_000;

/**
 * P0-4（plan d9b4f7e2 rev5/rev6）：wall 硬预算验收用的 kill grace——由真实 termination
 * 契约**四常量同源派生**（settle grace / force settle / tree-kill wait / inflight drain，
 * 缺一不可），取串行最坏情形的保守上界。**禁止在 goal-timeout.ts 等处另造脱钩常量**：
 * 验收不等式"进程总时长 ≤ wall 限 + resolveKillGraceMs()"只有在 grace 与实际 kill/settle
 * 参数同源时才是真上界（bounded Windows kill 落地为前提，见 killProcessTree）。
 */
export function resolveKillGraceMs(): number {
  return (
    DEFAULT_CHILD_SETTLE_GRACE_MS +
    DEFAULT_FORCE_SETTLE_AFTER_KILL_MS +
    DEFAULT_KILL_PROCESS_TREE_WAIT_MS +
    DEFAULT_KILL_INFLIGHT_DRAIN_MS
  );
}

/** Race promise against timeout; on timeout return fallback (kill path must never block settle). */
export async function awaitPromiseWithTimeout<T>(
  promise: Promise<T>,
  timeoutMs: number,
  fallback: T,
): Promise<T> {
  let timer: ReturnType<typeof setTimeout> | undefined;
  try {
    return await Promise.race([
      promise,
      new Promise<T>((resolve) => {
        timer = setTimeout(() => resolve(fallback), timeoutMs);
      }),
    ]);
  } finally {
    if (timer) clearTimeout(timer);
  }
}

/** When streaming to outputLogPath, retain at most this much in memory for invoke result. */
export const INVOKE_OUTPUT_MEMORY_CAP = 64 * 1024;

export interface ChildSettledResult {
  exitCode: number;
  signal: string | null;
  lingering_pipe: boolean;
  /**
   * plan d7f3a9c4 t4：child spawn race 的结构化事实（binary preflight 通过后 spawn 仍失败）。
   * 与 resolvedBinary 短路路径（invokeAgentHeadless）产出**同一种**事实——不靠 stderr 猜
   * spawn failure。
   */
  spawn_error?: { code?: string; message: string };
}

export interface AwaitChildSettledOptions {
  graceMs?: number;
  forceSettleAfterKillMs?: number;
  outputStream?: fs.WriteStream | null;
}

/** Normalize Node exit code — keep AgentInvokeResult.exitCode as number (null signal exit → 1). */
export function normalizeChildExitCode(code: number | null, sig: NodeJS.Signals | null): number {
  if (code === 0) return 0;
  if (code !== null && code !== undefined) return code;
  return 1;
}

export interface ChildSettleWaiter {
  promise: Promise<ChildSettledResult>;
  /** Arm hard deadline after timeout/silent kill when exit/close may never arrive. */
  armForceSettleAfterKill: () => void;
  /** t4：进程是否已 settle——完成观测的 grace 到点后据此决定还要不要 tree-kill。 */
  isSettled: () => boolean;
}

/**
 * Wait for child process settlement — exit is termination truth; close flushes stdio.
 * When close never fires (inherited pipe held by detached helper), grace then destroy + resolve.
 */
export function createChildSettleWaiter(
  child: ChildProcess,
  opts: AwaitChildSettledOptions = {},
): ChildSettleWaiter {
  const graceMs = opts.graceMs ?? DEFAULT_CHILD_SETTLE_GRACE_MS;
  const forceSettleAfterKillMs = opts.forceSettleAfterKillMs ?? DEFAULT_FORCE_SETTLE_AFTER_KILL_MS;

  let settled = false;
  let exitCode = 1;
  let signal: string | null = null;
  let spawnError: { code?: string; message: string } | undefined;
  let graceTimer: ReturnType<typeof setTimeout> | null = null;
  let forceKillTimer: ReturnType<typeof setTimeout> | null = null;
  let resolveFn!: (r: ChildSettledResult) => void;

  const promise = new Promise<ChildSettledResult>((resolve) => {
    resolveFn = resolve;
  });

  const finalize = async (lingering_pipe: boolean): Promise<void> => {
    if (settled) return;
    settled = true;
    if (graceTimer) clearTimeout(graceTimer);
    if (forceKillTimer) clearTimeout(forceKillTimer);
    if (opts.outputStream) {
      await new Promise<void>((r) => opts.outputStream!.end(() => r()));
    }
    child.stdout?.destroy();
    child.stderr?.destroy();
    resolveFn({
      exitCode,
      signal,
      lingering_pipe,
      ...(spawnError ? { spawn_error: spawnError } : {}),
    });
  };

  const armForceSettleAfterKill = (): void => {
    if (settled || forceKillTimer) return;
    forceKillTimer = setTimeout(() => {
      void finalize(true);
    }, forceSettleAfterKillMs);
  };

  // plan d7f3a9c4 t4：不再丢弃 spawn 错误对象——结构化保留 {code, message}（resolvedBinary
  // 短路与真实 child error 同构，见 invokeAgentHeadless）。spawn race 是 t4 新增硬失败之一。
  child.on('error', (err) => {
    const e = err as NodeJS.ErrnoException;
    spawnError = { code: e.code, message: e.message };
    exitCode = 1;
    void finalize(false);
  });

  child.on('exit', (code, sig) => {
    exitCode = normalizeChildExitCode(code, sig);
    signal = sig;
    if (settled) return;
    graceTimer = setTimeout(() => {
      void finalize(true);
    }, graceMs);
  });

  child.on('close', (code, sig) => {
    if (!settled && code !== null) {
      exitCode = normalizeChildExitCode(code, sig);
    }
    if (sig) signal = sig;
    void finalize(false);
  });

  return { promise, armForceSettleAfterKill, isSettled: () => settled };
}

export function renderInvokeTemplate(template: string, vars: InvokeTemplateVars): string {
  let out = template;
  for (const [k, v] of Object.entries(vars)) {
    out = out.split(`{{${k}}}`).join(v);
  }
  return out;
}

/** Normalize legacy bash $(cat {{PROMPT_FILE}}) templates to {{PROMPT}}. */
export function normalizeHeadlessTemplate(template: string): string {
  return template
    .replace(/"\$\(cat\s+\{\{PROMPT_FILE\}\}\)"/g, '{{PROMPT}}')
    .replace(/\$\(cat\s+\{\{PROMPT_FILE\}\}\)/g, '{{PROMPT}}')
    .replace(/"\$\(cat\s+[^"]+\)"/g, '{{PROMPT}}');
}

/**
 * t3a（f7a3d9c2）：结构化事件/分流日志路径——与 agent-output.log 同目录。
 * attestation（t3b）绑定 agent-events.jsonl，不绑混合人读日志。
 */
export function agentEventsLogPath(outputLogPath: string): string {
  return path.join(path.dirname(outputLogPath), 'agent-events.jsonl');
}

export function agentStderrLogPath(outputLogPath: string): string {
  return path.join(path.dirname(outputLogPath), 'agent-stderr.log');
}

/** Prefer pure stdout originals; the mixed log is needed only when the memory tail may be truncated. */
export function readInvokeFinalText(
  stdout: string,
  outputLogPath: string,
  adapterName?: string,
  decodeStdout?: HeadlessInvokePlan['decodeStdout'],
): string | null {
  const events = agentEventsLogPath(outputLogPath);
  const raw = fs.existsSync(events) ? fs.readFileSync(events, 'utf8')
    : stdout.length >= INVOKE_OUTPUT_MEMORY_CAP && fs.existsSync(outputLogPath) ? fs.readFileSync(outputLogPath, 'utf8') : stdout;
  return decodeStdout ? decodeStdout(raw) : extractProviderFinalText(raw, adapterName);
}

export interface HeadlessInvokePlan {
  /** Text delivered by the selected native stdout format. A plain-text transport needs no decoder. */
  decodeStdout?: (raw: string) => string | null;
  /** Native readonly intent set by the visual plan builder, not a generic verifier request. */
  readonlyInvocation?: true;
  /** Native DSH composition selected by the original request's signed authorization. */
  managedExecutionOnly?: true;
  /** Projection of the responsibility's frozen pin, never an independent selection. */
  modelBinding?: string;
  argv: string[];
  /** Pass prompt via stdin (generic pipe adapters only). */
  useStdin?: boolean;
  stdin?: string;
  /** Resolved binary metadata for preflight / spawn. */
  resolvedBinary?: ResolvedHeadlessBinary | null;
  /** Windows .cmd shim — use cross-spawn instead of spawnSync. */
  useCrossSpawn?: boolean;
  /** Human-readable label for logs / dry-run. */
  label: string;
  /**
   * 生成本 plan 的 adapter 名（plan c7a9e2f4 #5b）：诊断信息（binary 不可执行时的候选提示）
   * 优先取此字段，argv[0] 子串猜测仅作 custom headless_invoke 的兜底——
   * codeagentcli 不含任何旧子串，纯猜测会误报成 cursor。
   */
  adapterName?: string;
}

/** Native continuation changes transport only; it never declares business completion. */
export function withProviderSession(plan: HeadlessInvokePlan, providerSessionId?: string): HeadlessInvokePlan {
  if (!providerSessionId) return plan;
  if (providerSessionId.trim() !== providerSessionId || !/^[a-zA-Z0-9][a-zA-Z0-9_.:-]*$/.test(providerSessionId)) {
    throw new Error('provider_session_id_invalid');
  }
  const argv = [...plan.argv];
  if (plan.adapterName === 'codex') {
    const execIndex = argv.indexOf('exec');
    if (execIndex < 0) throw new Error('provider_session_resume_unsupported: codex exec missing');
    // resume has no --sandbox flag; pass the current sandbox through this invocation's config.
    const sandboxIndex = argv.findIndex(argument => argument === '--sandbox' || argument === '-s');
    if (sandboxIndex >= 0) {
      const mode = argv[sandboxIndex + 1];
      argv.splice(sandboxIndex, 2);
      argv.splice(argv.indexOf('exec'), 0, '-c', `sandbox_mode="${mode}"`);
    }
    argv.splice(argv.indexOf('exec') + 1, 0, 'resume');
    argv.push(providerSessionId, '-');
  } else if (plan.adapterName === 'claude') {
    argv.push('--resume', providerSessionId);
  } else if (plan.adapterName === 'deepseek-harness') {
    argv.push('--session-id', providerSessionId);
    // The default preset only seeds new sessions. Reapply the current boundary on native adoption.
    if (plan.readonlyInvocation && !plan.managedExecutionOnly) argv.push('--permission-mode', 'read-only', '--approval-policy', 'never');
  } else if (plan.adapterName === 'opencode') {
    argv.push('--session', providerSessionId);
  } else {
    throw new Error(`provider_session_resume_unsupported: ${plan.adapterName ?? 'custom'}`);
  }
  return { ...plan, argv, label: `${plan.label} [resume ${providerSessionId}]` };
}

/** Shared by main work and independent roles, after permission and native-session composition. */
export function withFrozenModelArguments(plan: HeadlessInvokePlan): HeadlessInvokePlan {
  const pin = parseAdapterModelBinding(plan.adapterName ?? 'generic', plan.modelBinding);
  if (!pin || pin.adapter === 'deepseek-harness') return plan;
  const argv = [...plan.argv], modelFlag = pin.adapter === 'opencode' ? '-m' : '--model';
  const modelAt = argv.findIndex(arg => arg === modelFlag);
  const native = modelAt >= 0 || pin.adapter === 'codex' && argv.includes('exec') || pin.adapter === 'opencode' && argv.includes('run');
  if (!native) return plan;
  const option = (key: string, value: string): void => {
    const at = argv.indexOf(key); if (at >= 0) argv[at + 1] = value; else argv.push(key, value);
  };
  const config = (key: string, value: string): void => {
    const at = argv.findIndex((arg, index) => arg === '-c' && argv[index + 1]?.startsWith(`${key}=`));
    const setting = `${key}=${JSON.stringify(value)}`;
    if (at >= 0) argv[at + 1] = setting; else argv.push('-c', setting);
  };
  option(modelFlag, pin.value);
  if (pin.adapter === 'codex') {
    if (pin.provider) config('model_provider', pin.provider);
    if (pin.reasoning_effort) config('model_reasoning_effort', pin.reasoning_effort);
  } else if (pin.reasoning_effort) option(pin.adapter === 'opencode' ? '--variant' : '--effort', pin.reasoning_effort);
  return { ...plan, argv };
}

export function supportsProviderSessionResume(adapterName: string): boolean {
  return ['codex', 'claude', 'deepseek-harness', 'opencode'].includes(adapterName);
}

export function providerSessionRebuildReason(adapterName: string, options: {
  previousAuthorization?: UnattendedContract;
  authorization?: UnattendedContract;
  instructionsChanged?: boolean;
}): string | undefined {
  if (!supportsProviderSessionResume(adapterName)) return 'provider_session_resume_unsupported';
  const key = (value: UnattendedContract | undefined): string => JSON.stringify(value && {
    write_mode: value.write_mode, approval_mode: value.approval_mode,
    ...(value.managed_execution_only === true ? { managed_execution_only: true } : {}),
    ...(value.allowed_tools === undefined ? {} : { allowed_tools: [...value.allowed_tools].sort() }),
  });
  if (key(options.previousAuthorization) !== key(options.authorization)) return 'provider_session_authorization_changed';
  if (adapterName === 'claude' && options.instructionsChanged) return 'provider_session_system_prompt_snapshot';
  return undefined;
}

export const DSH_CONTEXT_WINDOW_REBUILD_REASON = 'provider_session_context_window_exceeded';

export function isRecoverableProviderSessionReason(reason: unknown): boolean {
  return reason === 'provider_session_not_found' || reason === 'provider_session_id_conflict'
    || reason === 'provider_session_resume_not_accepted' || reason === DSH_CONTEXT_WINDOW_REBUILD_REASON;
}

/** Exact native provider failures; authentication and service failures never match. */
export function providerSessionUnavailableReason(
  adapterName: string | undefined, id: string, stdout: string, stderr: string, observedSessionId?: string,
): string | undefined {
  if (adapterName === 'codex' && stderr.split(/\r?\n/).some(line => line.trim()
    === `Error: thread/resume: thread/resume failed: no rollout found for thread id ${id} (code -32600)`)) {
    return 'provider_session_not_found';
  }
  if (adapterName === 'deepseek-harness' && observedSessionId && observedSessionId !== id) return undefined;
  // The stream scanner saw the initial envelope even when bounded stdout retains only the end.
  let dshSession = observedSessionId === id;
  let dshFinal = false;
  let dshOverflow = false;
  for (const line of stdout.split(/\r?\n/)) {
    const record = parseEnvelopeLine(line);
    if (adapterName === 'claude' && record?.type === 'result' && record.is_error === true
      && Array.isArray(record.errors) && record.errors.includes(`No conversation found with session ID: ${id}`)) {
      return 'provider_session_not_found';
    }
    if (adapterName === 'deepseek-harness' && record?.type === 'error'
      && record.message === `session "${id}" does not exist; omit --session-id to start a new Session`) {
      return 'provider_session_not_found';
    }
    if (adapterName !== 'deepseek-harness') continue;
    if (record?.type === 'session') {
      if (record.sessionId !== id) return undefined;
      dshSession = true;
    }
    const terminal = record?.reason as { kind?: unknown; error?: { code?: unknown } } | undefined;
    if (record?.type === 'final') {
      if (dshFinal) return undefined;
      dshFinal = true;
      dshOverflow = record.sessionId === id && terminal?.kind === 'error' && terminal.error?.code === 'CONTEXT_WINDOW_EXCEEDED'
        && typeof record.text === 'string' && !record.text.trim();
    }
  }
  if (dshSession && dshOverflow) return DSH_CONTEXT_WINDOW_REBUILD_REASON;
  return undefined;
}

export function supportsNativeReadonlyInvocation(adapter?: string): boolean {
  return adapter === 'codex' || adapter === 'claude' || adapter === 'deepseek-harness';
}

/** Bind DSH's native read-only patch before the launcher hands arguments through to the app. */
export function withNativeReadonlyPlan(plan: HeadlessInvokePlan, frameworkRoot: string, readonly: boolean): HeadlessInvokePlan {
  if (!readonly || plan.adapterName !== 'deepseek-harness' || plan.readonlyInvocation) return plan;
  const json = plan.argv.indexOf('--json');
  const at = json < 0 ? plan.argv.length : json;
  return { ...plan, readonlyInvocation: true, argv: [...plan.argv.slice(0, at), '--patch',
    path.resolve(frameworkRoot, 'agents/deepseek-harness/visual-readonly-patch.yaml'), ...plan.argv.slice(at)] };
}

export function withVerifierImageInputs(plan: HeadlessInvokePlan, projectRoot: string,
  imageInputs: readonly HandoffReference[] = []): HeadlessInvokePlan {
  const flag = plan.adapterName === 'codex' ? '--image' : plan.adapterName === 'opencode' ? '--file' : undefined;
  if (!flag || !imageInputs.length) return plan;
  const images = imageInputs.flatMap(ref => {
    try {
      const file = realProjectPath(projectRoot, ref.path, '独立验收图片');
      return sha256File(file) === ref.sha256 ? [flag, file] : [];
    } catch { return []; }
  });
  return { ...plan, argv: [...plan.argv, ...images] };
}

export function withInvocationAuthorization(plan: HeadlessInvokePlan, options: AgentInvokeOptions): HeadlessInvokePlan {
  const managed = options.authorization?.managed_execution_only === true;
  if (managed && plan.adapterName !== 'deepseek-harness') {
    throw new Error('provider_authorization_unsupported: 受管执行限定需要已验证的 DSH 后台组合');
  }
  const readonly = plan.adapterName === 'deepseek-harness' ? plan.readonlyInvocation === true
    : options.readonlyInvocation === true && supportsNativeReadonlyInvocation(plan.adapterName);
  if (plan.adapterName && !readonly) {
    const support = assertAdapterHeadlessFullPermission(plan.adapterName);
    if (!support.ok) throw new Error(support.reason);
  }
  if (options.readonlyInvocation && !readonly) throw new Error(`provider_authorization_unsupported: ${plan.adapterName ?? 'custom'} readonly invocation`);
  if (!options.authorization && !readonly) return plan;
  const argv = [...plan.argv];
  const authority = options.authorization;
  const fullAccess = !readonly && authority?.write_mode === 'full-access';
  if (!readonly && authority?.approval_mode !== 'never') {
    throw new Error('provider_authorization_unsupported: headless requires explicit non-interactive authorization');
  }
  if (plan.adapterName === 'codex') {
    const execIndex = argv.indexOf('exec');
    if (execIndex < 0) throw new Error('provider_authorization_unsupported: codex exec missing');
    const sandbox = readonly ? 'read-only' : fullAccess ? 'danger-full-access' : 'workspace-write';
    const sandboxIndex = argv.findIndex(argument => argument === '--sandbox' || argument === '-s');
    if (sandboxIndex < 0) argv.splice(execIndex + 1, 0, '--sandbox', sandbox);
    else argv[sandboxIndex + 1] = sandbox;
    const approvalIndex = argv.findIndex(argument => argument === '--ask-for-approval' || argument === '-a');
    if (approvalIndex >= 0) argv[approvalIndex + 1] = 'never';
    else argv.splice(argv.indexOf('exec'), 0, '--ask-for-approval', 'never');
    if (authority?.allowed_tools !== undefined) throw new Error('provider_authorization_unsupported: codex tool allowlist');
  } else if (plan.adapterName === 'claude') {
    if (!readonly && !fullAccess && (!authority?.allowed_tools
      || authority.allowed_tools.some(tool => !['Read', 'Glob', 'Grep'].includes(tool)))) {
      throw new Error('provider_authorization_unsupported: Claude has no verified workspace filesystem sandbox');
    }
    const bypass = argv.indexOf('--dangerously-skip-permissions');
    if (bypass >= 0) argv.splice(bypass, 1);
    if (fullAccess) argv.push('--dangerously-skip-permissions');
    else argv.push('--permission-mode', 'dontAsk');
    if (readonly) argv.push('--tools', 'Read,Glob,Grep', '--strict-mcp-config', '--mcp-config', '{"mcpServers":{}}');
    else if (authority?.allowed_tools) argv.push('--tools', authority.allowed_tools.join(','),
      '--strict-mcp-config', '--mcp-config', '{"mcpServers":{}}');
  } else if (plan.adapterName === 'deepseek-harness') {
    const patch = path.resolve(__dirname, '../../../agents/deepseek-harness/visual-readonly-patch.yaml');
    const lastPatch = argv.lastIndexOf('--patch');
    const json = argv.indexOf('--json');
    if (readonly && (lastPatch < 0 || json >= 0 && lastPatch >= json || path.resolve(argv[lastPatch + 1] ?? '') !== patch
      || argv.slice(lastPatch + 2, json < 0 ? undefined : json).some(argument => argument.startsWith('--patch=')))) {
      throw new Error('provider_authorization_unsupported: deepseek-harness visual readonly patch must be last');
    }
    if ((readonly || managed) && argv.some(argument => /^--(?:session-id|permission-mode|approval-policy|add-dir)(?:=|$)/.test(argument))) {
      throw new Error(`provider_authorization_unsupported: deepseek-harness ${readonly ? 'readonly' : 'managed'} invocation owns session and permission options`);
    }
    if (!readonly && !fullAccess && !managed || authority?.allowed_tools !== undefined) {
      throw new Error('provider_authorization_unsupported: deepseek-harness requires a verified permission patch');
    }
    if (managed) {
      if (argv[1] !== '--profile' || argv[2] !== 'headless' || json !== argv.length - 1) {
        throw new Error('provider_authorization_unsupported: 受管执行限定需要标准 DSH headless 启动参数');
      }
      const pin = parseAdapterModelBinding('deepseek-harness', plan.modelBinding);
      const foreground = pin ? dshForegroundPatchArgs(pin) : [];
      if (!pin || foreground.some((argument, index) => argv[3 + index] !== argument)) {
        throw new Error('provider_authorization_unsupported: 受管执行限定需要准确的 DSH 前台模型来源');
      }
      const subagentPatch = path.resolve(__dirname, '../../../agents/deepseek-harness/managed-subagent-model-patch.yaml');
      // The native headless profile already loads its own patch. A different source
      // can insert the same settings ID again, so disable it on both sides of that layer.
      if (foreground.length) argv.splice(3, 0, '--patch', subagentPatch);
      argv.splice(argv.indexOf('--json'), 0,
        ...(!readonly ? ['--patch', path.resolve(__dirname, '../../../agents/deepseek-harness/managed-author-patch.yaml')] : []),
        '--patch', subagentPatch,
        '--patch', path.resolve(__dirname, '../../../agents/deepseek-harness/managed-read-patch.yaml'));
      argv.push('--permission-mode', readonly ? 'read-only' : 'workspace-write', '--approval-policy', 'never');
      return { ...plan, argv, managedExecutionOnly: true };
    }
  } else if (readonly || !fullAccess || authority?.allowed_tools !== undefined) {
    throw new Error(`provider_authorization_unsupported: ${plan.adapterName ?? 'custom'}`);
  }
  return { ...plan, argv };
}

function attachResolvedBinary(
  argv: string[],
  candidates: readonly string[],
  label: string,
  preResolved?: ResolvedHeadlessBinary | null,
): HeadlessInvokePlan {
  // plan c4e8a1f7 T1a：session 级解析结果优先——probe/canary/formal invoke 同一绝对路径；
  // 未注入时才现场解析（兼容既有单测/直调方）。
  const resolved = preResolved ?? resolveHeadlessBinary([...candidates]);
  const cmd = resolved?.path ?? argv[0];
  const finalArgv = [cmd, ...argv.slice(1)];
  return {
    argv: finalArgv,
    resolvedBinary: resolved,
    useCrossSpawn: shouldUseCrossSpawn(resolved),
    label,
  };
}

// Windows 铁律：prompt 不进 argv。claude 无 .exe 只有 claude.cmd → 必经 cmd.exe，
// 命令行遇换行即截断（实测多行 prompt 只剩 2 字符），故 prompt 一律走 stdin（见 defaultHeadlessInvokePlan）。
// binary 参数化（plan c7a9e2f4）：codeagent（codeagentcli）与 claude argv 逐 flag 等价
//（-p / --output-format stream-json --verbose 均 2026-07-29 宿主实证可用），复用全套。
//
// plan a8e5c3f9 t1：headless 全权限契约——用户主动启动 Goal/headless 即授权
// non-interactive + no approval prompt + full execution，adapter 只翻译不降级：
// · --dangerously-skip-permissions 取代 --permission-mode dontAsk/acceptEdits
//   （dontAsk=「不询问、未批准即拒绝」并非 bypass——宿主实锤：prompt 要求自跑 harness，
//   npx 未预批准 → permission_denied，agent 只能盲猜退出烧 retry）；
// · --allowedTools 整体移除：它是审批清单，bypass 下无审批意义，保留只会延续错误抽象
//   （manifest 的 allowed_tools 字段 deprecated/ignored，不再影响任何执行面）。
// · 本函数不再读取 unattended 权限字段——argv 结构上不可能随 manifest 摇摆。
// （--dangerously-skip-permissions 于 claude CLI 2026-08-17 本机探针确认存在；
//   codeagentcli 旗标等价性沿 c7a9e2f4 宿主实证结论，最终以宿主实测为准。）
function claudeArgv(
  binary: string,
  modelPin?: string,
): string[] {
  const argv = [binary, '-p', '--dangerously-skip-permissions'];
  // Claude 内核恒输出 NDJSON 终态流；已有 structured_events 工具审计继续消费其中的
  // tool_use/Read 验读记录，t3b runner attestation 的证据源）。2026-07-11 宿主实采样本
  // 确认事件形状；agent-output.log 仍为混合人读投影（三文件分流见 spawnHeadlessAsync），
  // 断流哨兵已适配结构化信封（goal-headless-sentinel parseClaudeStreamJsonApiError）。
  argv.push('--output-format', 'stream-json', '--verbose');
  // plan d7f3a9c4 t1：显式模型钉回放（claude 与 codeagent 共用本函数，仅 binary 不同）。
  if (modelPin !== undefined) {
    argv.push('--model', modelPin);
  }
  return argv;
}

function codexArgv(modelPin?: string): string[] {
  // 事故修复（plan c9f4e7a2 t2）：`--ask-for-approval` 是 **codex 顶层旗标**，必须放在
  // `exec` 之前。0.138.0 实测：`codex -a never exec --help` 成功；
  // `codex exec -a never --help` → `unexpected argument '-a' found`。
  // plan a8e5c3f9 t2：headless 全权限固定化——恒 approval never + danger-full-access，
  // 不再读取 manifest 的 write_mode/approval_mode 决定 argv（任意旧 unattended 输入
  // 最终 argv 相同）。
  const argv = ['codex', '--ask-for-approval', 'never', 'exec'];
  // plan d7f3a9c4 t1：显式模型钉回放——`--model` 置于 `exec` 与 `--sandbox` 之间
  // （位置随 c9 t2 修正后形态：exec --model <v> --sandbox <m>）。取消数据裸值陷阱：
  // 不使用 `-c model=<raw>`。
  if (modelPin !== undefined) {
    argv.push('--model', modelPin);
  }
  argv.push('--sandbox', 'danger-full-access');
  // plan e6b3f8d2 t1：terminal 收口——`--json` 让 exec 把事件按 JSONL 打到 stdout
  //（本机 codex-cli 0.149.0 实证，`--json` 置于既有旗标之后不影响 c9f4e7a2/d7f3a9c4
  // 已验证的 `exec [--model <v>] --sandbox <m>` 顺序）。**由 codexArgv 独立追加**：
  // 它与 `tool_event_provenance` 无关（那是「工具调用证据可审计」能力，codex 仍为 none），
  // 不得靠工具证据字段触发，也不因此签发 verified critic 回执。
  // 收口消费方=codex-terminal-events.createCodexTerminalScanner。
  argv.push('--json');
  // prompt 走 stdin（codex exec 读 stdin：实测 stderr "Reading prompt from stdin..."），不进 argv。
  return argv;
}

/**
 * Cursor headless — prompt via stdin (NOT argv: cursor-agent is a Windows .cmd shim,
 * argv prompt gets truncated at the first newline by cmd.exe). -p includes write/shell.
 * plan a8e5c3f9 t3：headless 恒 --force --trust（全权限契约，不再随旧 approval_mode 摇摆）。
 */
export function cursorHeadlessPlan(
  prompt: string,
  resolved: ResolvedHeadlessBinary | null,
  modelPin?: string,
): HeadlessInvokePlan {
  const binary = resolved?.path ?? 'cursor-agent';
  const argv = [binary, '-p', '--force', '--trust', '--output-format', 'stream-json'];
  // plan d7f3a9c4 t1：显式模型钉回放——`--model <v>`。
  if (modelPin !== undefined) {
    argv.push('--model', modelPin);
  }
  const base = path.basename(binary);
  return {
    decodeStdout: extractCursorFinalResultText,
    argv,
    useStdin: true,
    stdin: prompt,
    resolvedBinary: resolved,
    useCrossSpawn: shouldUseCrossSpawn(resolved),
    label: `${base} -p …`,
  };
}

function genericStdinPlan(prompt: string): HeadlessInvokePlan {
  return {
    argv: ['agent-cli', '-'],
    useStdin: true,
    stdin: prompt,
    label: 'agent-cli - (stdin)',
  };
}

/**
 * plan a8e5c3f9 t5：headless 全权限支持性判定（内建 adapter 由框架维护映射）。
 * · claude：bypass 旗标已固化且**宿主实跑验收通过**（2026-08-17：
 *   `claude -p --output-format stream-json --verbose --dangerously-skip-permissions`
 *   真实执行 `npx ts-node --version` 成功，permission_denials=[]——正是 cb1583 事故里
 *   被 dontAsk 拒绝的命令类型）；
 * · codex/cursor/opencode：bypass 旗标已固化在本文件 argv 构造中；
 * · codeagent：argv 与 claude 共用（claudeArgv，binary=codeagentcli）。用户已裁决放行
 *   （plan c4e8a1f7 T1b）：既有 --dangerously-skip-permissions / stdin / stream-json /
 *   Read parser 链全部复用，真实 CLI flag 风险由统一 hard-CLI 早停承接（不预猜签名）；
 *   宿主 smoke 记录 `codeagentcli --help`/version 后跑最短 Goal-mode。
 * · chrys：非交互全权限（bypass）参数**至今未经宿主核实**（adapter.yaml 自注「待核实」，
 *   2026-08-17 本机 PATH 无 chrys 可探）——契约要求 non-interactive + no approval +
 *   full execution，核实前不得宣称支持 Goal/headless 却以未知/残权限静默启动；
 * · 其余名字视为 custom adapter：external_runner.headless_invoke 即提供方契约
 *  （声明=断言该命令为 non-interactive full-permission 启动命令），Maison 不猜旗标、
 *   不加白名单、不新增 attestation schema。
 */
export function assertAdapterHeadlessFullPermission(
  adapterName: string,
): { ok: true } | { ok: false; reason: string } {
  if (adapterName === 'chrys') {
    return {
      ok: false,
      reason:
        'adapter_headless_permission_unsupported: chrys 的非交互全权限（bypass）CLI 参数未经核实。' +
        'Maison headless 契约=non-interactive + no approval prompt + full execution，' +
        '不得以未知/残权限静默启动。请在宿主运行 `chrys run --help` 核实等价旗标后接入' +
        '（agent-invoke.ts + agents/chrys/adapter.yaml），或改用 claude/codex/cursor/opencode/codeagent。',
    };
  }
  return { ok: true };
}

/** Chrys headless — file prompt when PROMPT_FILE set; positional fallback for preflight. */
function chrysArgv(vars: InvokeTemplateVars, promptContent: string): string[] {
  const argv = ['chrys', 'run'];
  if (vars.PROMPT_FILE?.trim()) {
    argv.push('--task', vars.PROMPT_FILE);
  } else {
    argv.push(promptContent);
  }
  argv.push('-C', vars.PROJECT_ROOT, '--agent', 'Code', '--json');
  return argv;
}

function chrysHeadlessPlan(
  vars: InvokeTemplateVars,
  promptContent: string,
  resolvedBinary?: ResolvedHeadlessBinary | null,
): HeadlessInvokePlan {
  const argv = chrysArgv(vars, promptContent);
  return attachResolvedBinary(argv, CHRYS_HEADLESS_BINARY_CANDIDATES, 'chrys run …', resolvedBinary);
}

/**
 * OpenCode headless — stdin prompt; must not use attachResolvedBinary (drops useStdin/stdin).
 */
export function opencodeHeadlessPlan(
  vars: InvokeTemplateVars,
  promptContent: string,
  modelPin?: string,
  resolvedBinary?: ResolvedHeadlessBinary | null,
): HeadlessInvokePlan {
  const pin = parseAdapterModelBinding('opencode', modelPin);
  const resolved = resolvedBinary ?? resolveHeadlessBinary([...OPENCODE_HEADLESS_BINARY_CANDIDATES]);
  const binary = resolved?.path ?? 'opencode';
  const argv = [binary, 'run', '--auto', '--format', 'json', '--dir', vars.PROJECT_ROOT];
  // plan d7f3a9c4 t1：显式模型钉回放——opencode 用 `-m <v>`（非 --model）。
  if (modelPin !== undefined) {
    argv.push('-m', pin!.value);
  }
  if (pin?.reasoning_effort) argv.push('--variant', pin.reasoning_effort);
  const base = path.basename(binary);
  return {
    decodeStdout: extractOpenCodeFinalText,
    argv,
    useStdin: true,
    stdin: promptContent,
    resolvedBinary: resolved,
    useCrossSpawn: shouldUseCrossSpawn(resolved),
    label: `${base} run --auto --format json --dir … (stdin)`,
  };
}

/** Tokenize a simple command line; respects double-quoted segments. */
export function tokenizeInvokeCommand(command: string): string[] {
  const args: string[] = [];
  let cur = '';
  let inQuote = false;
  for (let i = 0; i < command.length; i++) {
    const c = command[i];
    if (c === '"') {
      inQuote = !inQuote;
      continue;
    }
    if (!inQuote && /\s/.test(c)) {
      if (cur.length > 0) {
        args.push(cur);
        cur = '';
      }
      continue;
    }
    cur += c;
  }
  if (cur.length > 0) args.push(cur);
  return args;
}

/** Replace sentinel tokens in argv with the full prompt string (single element). */
export function injectPromptIntoArgv(argv: string[], promptContent: string): string[] {
  return argv.map((a) => (a === PROMPT_ARGV_SENTINEL ? promptContent : a));
}

function planFromTemplate(
  template: string,
  promptContent: string,
  vars: Omit<InvokeTemplateVars, 'PROMPT'>,
): HeadlessInvokePlan {
  const normalized = normalizeHeadlessTemplate(template);
  const shellPreview = renderInvokeTemplate(normalized, {
    ...vars,
    PROMPT: promptContent,
  });
  if (shellPreview.includes('| agent-cli -') || shellPreview.trim().endsWith('| agent-cli -')) {
    return genericStdinPlan(promptContent);
  }
  const tokenized = renderInvokeTemplate(normalized, {
    ...vars,
    PROMPT: PROMPT_ARGV_SENTINEL,
  });
  const argv = injectPromptIntoArgv(tokenizeInvokeCommand(tokenized), promptContent);
  const label =
    argv[0] === 'claude' ||
    argv[0] === 'codeagentcli' ||
    argv[0] === 'codex' ||
    argv[0] === 'cursor' ||
    argv[0] === 'cursor-agent' ||
    argv[0] === 'agent'
      ? `${argv.slice(0, 3).join(' ')} …`
      : `${argv[0]} …`;
  return { argv, label };
}

/** Built-in hardened plans when adapter omits headless_invoke. */
export function defaultHeadlessInvokePlan(
  adapterName: string,
  unattended: UnattendedContract,
  promptContent: string,
  modelPin?: string,
  // plan c4e8a1f7 T1a：session 级 resolved binary 注入（probe/canary/formal invoke 同身份）
  resolvedBinary?: ResolvedHeadlessBinary | null,
): HeadlessInvokePlan {
  const modelBinding = modelPin;
  const pin = parseAdapterModelBinding(adapterName, modelBinding);
  modelPin = pin?.value;
  if (adapterName === 'deepseek-harness') {
    const plan = attachResolvedBinary(
      ['dsh', '--profile', 'headless', ...(pin ? dshForegroundPatchArgs(pin) : []), '--patch',
        path.resolve(__dirname, '../../../agents/deepseek-harness/headless-patch.yaml'), '--json'],
      DEEPSEEK_HARNESS_BINARY_CANDIDATES,
      'dsh --profile headless --patch … (stdin)', resolvedBinary,
    );
    return { ...plan, decodeStdout: extractDshFinalText, adapterName, modelBinding, useStdin: true, stdin: promptContent };
  }
  if (adapterName === 'claude') {
    const argv = claudeArgv('claude', modelPin);
    if (pin?.reasoning_effort) argv.push('--effort', pin.reasoning_effort);
    const plan = attachResolvedBinary(argv, CLAUDE_HEADLESS_BINARY_CANDIDATES, 'claude -p …', resolvedBinary);
    return { ...plan, decodeStdout: extractClaudeFinalResultText, adapterName, modelBinding, useStdin: true, stdin: promptContent };
  }
  // codeagent（plan c7a9e2f4）：Claude Code 内核 fork，argv 全套复用（仅二进制名不同）；
  // prompt 走 stdin 同款铁律（codeagentcli 亦为 Windows cmd shim，实证 stdin 喂 prompt 可用）。
  if (adapterName === 'codeagent') {
    const argv = claudeArgv('codeagentcli', modelPin);
    if (pin?.reasoning_effort) argv.push('--effort', pin.reasoning_effort);
    const plan = attachResolvedBinary(argv, CODEAGENT_HEADLESS_BINARY_CANDIDATES, 'codeagentcli -p …', resolvedBinary);
    return { ...plan, decodeStdout: extractClaudeFinalResultText, adapterName, modelBinding, useStdin: true, stdin: promptContent };
  }
  if (adapterName === 'codex') {
    const argv = codexArgv(modelPin);
    if (pin?.provider) argv.push('-c', `model_provider=${JSON.stringify(pin.provider)}`);
    if (pin?.reasoning_effort) argv.push('-c', `model_reasoning_effort=${JSON.stringify(pin.reasoning_effort)}`);
    const plan = attachResolvedBinary(argv, CODEX_HEADLESS_BINARY_CANDIDATES, 'codex exec …', resolvedBinary);
    return { ...plan, decodeStdout: extractCodexAgentMessageText, adapterName, modelBinding, useStdin: true, stdin: promptContent };
  }
  if (adapterName === 'cursor') {
    const resolved = resolvedBinary ?? resolveHeadlessBinary([...CURSOR_HEADLESS_BINARY_CANDIDATES]);
    return { ...cursorHeadlessPlan(promptContent, resolved, modelPin), adapterName, modelBinding };
  }
  if (adapterName === 'chrys') {
    const plan = chrysHeadlessPlan(
      {
        PROMPT_FILE: '',
        PROMPT: promptContent,
        SKILL_PATH: '',
        PROJECT_ROOT: '.',
        FRAMEWORK_ROOT: '',
        FEATURE: '',
        PHASE: '',
      },
      promptContent,
      resolvedBinary,
    );
    return { ...plan, adapterName, modelBinding };
  }
  if (adapterName === 'opencode') {
    const plan = opencodeHeadlessPlan(
      {
        PROMPT_FILE: '',
        PROMPT: promptContent,
        SKILL_PATH: '',
        PROJECT_ROOT: '.',
        FRAMEWORK_ROOT: '',
        FEATURE: '',
        PHASE: '',
      },
      promptContent,
      modelBinding,
      resolvedBinary,
    );
    return { ...plan, adapterName, modelBinding };
  }
  return { ...genericStdinPlan(promptContent), adapterName, modelBinding };
}

/** @deprecated Use defaultHeadlessInvokePlan; kept for unit tests comparing flags. */
export function defaultHeadlessInvoke(adapterName: string, unattended: UnattendedContract): string {
  const plan = defaultHeadlessInvokePlan(adapterName, unattended, '{{PROMPT}}');
  return plan.label;
}

export function resolveHeadlessInvokePlan(
  adapterName: string,
  capability: GoalCapabilitySpec,
  unattended: UnattendedContract,
  promptContent: string,
  vars: InvokeTemplateVars,
  modelPin?: string,
  // plan c4e8a1f7 T1a：session 级 resolved binary 注入（内建 adapter argv[0] 使用同一绝对路径）
  resolvedBinary?: ResolvedHeadlessBinary | null,
): HeadlessInvokePlan {
  if (adapterName === 'chrys') {
    return { ...chrysHeadlessPlan(vars, promptContent, resolvedBinary), adapterName, modelBinding: modelPin };
  }
  if (adapterName === 'opencode') {
    return { ...opencodeHeadlessPlan(vars, promptContent, modelPin, resolvedBinary), adapterName, modelBinding: modelPin };
  }
  if (KNOWN_STRUCTURED_ADAPTERS.has(adapterName)) {
    // d7f3a9c4 t1：显式模型钉随 modelPin 回放；c4e8a1f7 T1a：session binary 复用。
    return defaultHeadlessInvokePlan(
      adapterName, unattended, promptContent, modelPin, resolvedBinary,
    );
  }
  const custom = capability.external_runner?.headless_invoke?.trim();
  if (custom) {
    const { PROMPT: _drop, ...rest } = vars;
    return { ...planFromTemplate(custom, promptContent, rest), adapterName, modelBinding: modelPin };
  }
  return defaultHeadlessInvokePlan(adapterName, unattended, promptContent);
}

/** Preflight: same resolution semantics as invokeAgentHeadless. */
export function validateHeadlessBinaryForPlan(
  adapterName: string,
  plan: HeadlessInvokePlan,
): { ok: true } | { ok: false; message: string } {
  const candidates = STRUCTURED_BINARY_CANDIDATES[adapterName];
  if (!candidates) return { ok: true };

  const resolved = plan.resolvedBinary ?? resolveHeadlessBinary([...candidates]);
  const issue = formatHeadlessBinaryIssue(adapterName, [...candidates], resolved);
  if (issue) return { ok: false, message: issue };
  if (!headlessBinarySpawnable(resolved)) {
    return { ok: false, message: issue || `${adapterName} 无头 CLI 不可 spawn` };
  }
  return { ok: true };
}

/** @deprecated Use resolveHeadlessInvokePlan */
export function resolveHeadlessCommand(
  adapterName: string,
  capability: GoalCapabilitySpec,
  unattended: UnattendedContract,
  vars: InvokeTemplateVars,
): string {
  const plan = resolveHeadlessInvokePlan(
    adapterName,
    capability,
    unattended,
    vars.PROMPT || '',
    vars,
  );
  return plan.label;
}

export interface KillTreeResult {
  kill_attempted: boolean;
  kill_exit_code: number | null;
  kill_error: string | null;
}

/** P1-7：adapter 版本探测结果缓存（每进程/每 binary 一次——版本探测自己不许卡 attempt）。 */
const adapterVersionCache = new Map<string, string>();

/**
 * P1-7（plan d9b4f7e2）：adapter CLI 版本**运行时探测**（`<binary> --version`，短超时、
 * 缓存、失败记 'unknown' 不阻塞）。版本随宿主环境漂移，**不硬编码进 adapter.yaml**
 * （静态能力如 output_delivery 才进 schema）。结果由 goal-runner 写入 adapter_probe
 * 事件供排障（如"哪个版本的 chrys 输出恒缓冲"这类归因）。
 */
/** probeAdapterVersion 的测试接缝（仅单测注入）。 */
export interface ProbeAdapterVersionTestSeams {
  spawnImpl?: typeof spawn;
  killTreeImpl?: (pid: number) => Promise<KillTreeResult>;
  /** 跳过缓存（单测隔离用）。 */
  noCache?: boolean;
}

export async function probeAdapterVersion(
  binary: string,
  timeoutMs = 5_000,
  testSeams?: ProbeAdapterVersionTestSeams,
): Promise<string> {
  const key = binary.trim();
  if (!key) return 'unknown';
  const cached = testSeams?.noCache ? undefined : adapterVersionCache.get(key);
  if (cached) return cached;
  const version = await new Promise<string>((resolve) => {
    let settled = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const finish = (v: string): void => {
      if (settled) return;
      settled = true;
      if (timer) clearTimeout(timer);
      resolve(v);
    };
    let child: ChildProcess;
    try {
      // plan c4e8a1f7 T1a：probe 必须吃 session 解析出的**绝对路径**（含 .cmd shim）。
      // win32 下 .cmd/.bat 经 cross-spawn（免 shell 解析、路径含空格也安全）；
      // 其余走注入的 spawnImpl（shell 仅作遗留兜底——绝对路径裸名不再依赖 PATH）。
      const isWin = process.platform === 'win32';
      const isCmdShim = isWin && /\.(cmd|bat)$/i.test(key);
      const spawnImpl =
        isCmdShim
          ? (testSeams?.spawnImpl ?? crossSpawn as unknown as typeof spawn)
          : (testSeams?.spawnImpl ?? spawn);
      child = spawnImpl(key, ['--version'], {
        shell: isWin && !isCmdShim ? true : false,
        windowsHide: true,
        stdio: ['ignore', 'pipe', 'pipe'],
      });
    } catch {
      finish('unknown');
      return;
    }
    let out = '';
    child.stdout?.on('data', (c: Buffer | string) => {
      out += String(c);
    });
    child.on('error', () => finish('unknown'));
    child.on('close', (code) => {
      const line = out.split(/\r?\n/).find((l) => l.trim());
      finish(code === 0 && line ? line.trim().slice(0, 120) : 'unknown');
    });
    timer = setTimeout(() => {
      // 复审修复（codex P2）：win32 下 shell:true 时 child.kill 只杀 shell 壳，CLI 孙进程
      // 可能存活并持有 stdio 阻止根进程退出——改用 bounded killProcessTree（taskkill /T
      // 全树、helper 自身有界）+ 销毁 stdio/监听（与 bounded taskkill 同套收尾）。
      if (child.pid) {
        void (testSeams?.killTreeImpl ?? killProcessTree)(child.pid);
      } else {
        try {
          child.kill('SIGKILL');
        } catch {
          /* already dead */
        }
      }
      try {
        child.stdout?.destroy();
        child.stderr?.destroy();
      } catch {
        /* stdio 可能已关 */
      }
      child.removeAllListeners();
      child.unref();
      finish('unknown');
    }, timeoutMs);
    // 注意：不 unref timer——它是 resolve 兜底路径（同 killProcessTree 的教训）。
  });
  if (!testSeams?.noCache) {
    adapterVersionCache.set(key, version);
  }
  return version;
}

/** killProcessTree 的测试接缝（仅单测注入；生产调用一律走默认值）。 */
export interface KillProcessTreeTestSeams {
  /** 替换 taskkill 执行器（stub "永不退出的 helper" 场景）。 */
  execFileImpl?: typeof execFile;
  /** 替换有界等待上限（默认 DEFAULT_KILL_PROCESS_TREE_WAIT_MS，测试缩短避免 10s 等待）。 */
  waitMs?: number;
  /** 非 win32 平台强制走 win32 分支（bounded taskkill 逻辑的跨平台单测）。 */
  forceWin32?: boolean;
}

/** Kill entire child process tree (Windows taskkill /T, POSIX process group). */
export async function killProcessTree(
  pid: number,
  testSeams?: KillProcessTreeTestSeams,
): Promise<KillTreeResult> {
  if (!pid || pid <= 0) {
    return { kill_attempted: false, kill_exit_code: null, kill_error: null };
  }

  try {
    if (process.platform === 'win32' || testSeams?.forceWin32) {
      // P0-4 rev5/rev6（plan d9b4f7e2）：taskkill 有界化。旧实现 spawnSync 阻塞 event loop
      // ——外围 timeout 中断不了卡死的 taskkill，agent/harness 两条 hard wall 全部失界。
      // 现改异步 execFile（shell:false，路径/参数不过 cmd 解析）+ helper 自身有界等待；
      // 超时后**主动结束 helper 并销毁 stdio/监听**（存活 helper 持有 pipe/handle 仍会
      // 阻止 Node 退出，"放弃等待"不够）→ 返回 kill_process_tree_timeout（kill 转
      // best-effort 观测，与 DEFAULT_KILL_PROCESS_TREE_WAIT_MS 注释既有语义一致）。
      return await new Promise<KillTreeResult>((resolve) => {
        let settled = false;
        let timer: ReturnType<typeof setTimeout> | undefined;
        const finish = (r: KillTreeResult): void => {
          if (settled) return;
          settled = true;
          if (timer) clearTimeout(timer);
          resolve(r);
        };
        const execFileImpl = testSeams?.execFileImpl ?? execFile;
        let helper: ChildProcess;
        try {
          helper = execFileImpl(
            'taskkill.exe',
            ['/PID', String(pid), '/T', '/F'],
            { shell: false, windowsHide: true },
            (error, stdout, stderr) => {
              const code = (error as { code?: number | string } | null)?.code;
              const exit = error ? (typeof code === 'number' ? code : 1) : 0;
              const err = error
                ? String(stderr || stdout || error.message).trim().slice(0, 500) || null
                : null;
              finish({ kill_attempted: true, kill_exit_code: exit, kill_error: err });
            },
          );
        } catch (e) {
          finish({ kill_attempted: true, kill_exit_code: 1, kill_error: (e as Error).message });
          return;
        }
        timer = setTimeout(() => {
          try {
            helper.kill('SIGKILL');
          } catch {
            /* helper 可能已死 */
          }
          try {
            helper.stdout?.destroy();
            helper.stderr?.destroy();
            helper.stdin?.destroy();
          } catch {
            /* stdio 可能已关 */
          }
          helper.removeAllListeners();
          helper.unref();
          finish({
            kill_attempted: true,
            kill_exit_code: null,
            kill_error: 'kill_process_tree_timeout',
          });
        }, testSeams?.waitMs ?? DEFAULT_KILL_PROCESS_TREE_WAIT_MS);
        // 注意：本 timer **不得 unref**——它是 promise resolve 的唯一兜底路径；unref 后
        // 事件循环若只剩它，Node 会在 timer 到点前静默退出（code 0），await 方永久悬挂。
        // timer 本身有界（≤10s）且 finish 会 clearTimeout，不构成进程滞留风险。
      });
    }

    try {
      process.kill(-pid, 'SIGTERM');
    } catch {
      try {
        process.kill(pid, 'SIGTERM');
      } catch (e) {
        return {
          kill_attempted: true,
          kill_exit_code: 1,
          kill_error: (e as Error).message,
        };
      }
    }

    await new Promise((r) => setTimeout(r, 2000));
    try {
      process.kill(-pid, 0);
      try {
        process.kill(-pid, 'SIGKILL');
      } catch {
        process.kill(pid, 'SIGKILL');
      }
    } catch {
      /* already dead */
    }
    return { kill_attempted: true, kill_exit_code: 0, kill_error: null };
  } catch (e) {
    return {
      kill_attempted: true,
      kill_exit_code: 1,
      kill_error: (e as Error).message,
    };
  }
}

export interface AgentInvokeResult {
  model_binding_mismatch?: string;
  exitCode: number;
  stdout: string;
  stderr: string;
  command: string;
  skipped?: boolean;
  pid?: number;
  duration_ms?: number;
  timed_out?: boolean;
  silent_killed?: boolean;
  /**
   * t4：本次 invocation 因**完成证据确定性成立**而收口（非超时、非静默杀、非 agent 失败）。
   * 上层据此走正常 gate 流程，绝不按失败路径重试一个已完成的阶段。
   */
  completion_observed?: boolean;
  /**
   * plan e6b3f8d2 t1：adapter terminal 契约观测到**失败终态**（codex `turn.failed`）。
   * 与 completion_observed **互斥**——failed 恒不置 completion_observed，且最终
   * exitCode===0 时规范化为非零（复用 timedOut 同款），保住 goal-runner-phase
   * `agentFailed = exitCode!==0 && completionObserved!==true` 的失败语义。
   */
  terminal_failure_observed?: boolean;
  /**
   * plan e6b3f8d2 t1：terminal 事件里的**纯诊断**摘要——`turn.failed` 的错误正文与
   * 顶层 `error` 事件（后者非契约终态：error→重试成功→turn.completed 合法）。
   * 进 `agent_invoke_end` 供排障，不参与 settle 判据；`turn.failed` 段的状态码另供 CLI 硬失败
   * 与 codex 瞬时识别（plan 4e6fb3b6 §4），顶层 `error` 段不参与任何判定。
   */
  terminal_error_excerpt?: string;
  signal?: string | null;
  lingering_pipe?: boolean;
  kill_attempted?: boolean;
  kill_exit_code?: number | null;
  kill_error?: string | null;
  /** C-ab-eval：按 adapter 声明采集的用量（采集失败/none → confidence: proxy，token 字段 null） */
  usage?: AgentInvokeUsage;
  /**
   * plan d7f3a9c4 t4：child spawn race 的结构化事实（resolvedBinary 短路与真实 child error
   * 同一种 shape）——金丝雀硬失败分类据此判定，不靠 stderr 猜。
   */
  spawn_error?: { code?: string; message: string };
  provider_session_id?: string;
  interrupted?: boolean;
  nativeSessionRebuildReason?: string;
  readonly_enforced?: boolean;
  readonly_diagnostic?: string;
}

export interface InvokeObservation {
  type: 'provider_session' | 'tool_result' | 'stdout' | 'stderr' | 'terminal';
  provider_session_id?: string;
  chunk?: string;
  completion_observed?: boolean;
  terminal_failure_observed?: boolean;
}

export interface AgentInvokeOptions {
  dryRun?: boolean;
  timeoutMs?: number;
  providerSessionId?: string;
  userDeadlineAt?: string;
  authorization?: UnattendedContract;
  executionRole?: 'author' | 'verifier';
  readonlyInvocation?: boolean;
  signal?: AbortSignal;
  onObservation?: (observation: InvokeObservation) => void;
  /**
   * plan e6b3f8d2 t1：terminal 事件解析器。缺省按 plan.adapterName 解析
   *（codex → codex_turn_jsonl，其余 none）；显式传入仅供单测注入。
   */
  terminalEventParser?: TerminalEventParser;
  outputLogPath?: string;
  /** adapter goal_capability.usage_capture 声明（缺省 none）；结果回填 AgentInvokeResult.usage */
  usageCapture?: UsageCaptureMethod;
  /**
   * t1（f7a3d9c2）：注入给 agent 子进程的额外 env（MAISON_GOAL_RUN_ID/MAISON_GOAL_ATTEMPT
   * ——agent 会话内自跑 harness 与外层 gate 共用同一轮次身份）。
   */
  extraEnv?: Record<string, string>;
  /**
   * t3a（f7a3d9c2）：adapter 声明 structured_events 时启用三文件分流——
   * agent-events.jsonl（仅 stdout，NDJSON 纯净，attestation 绑定对象）+
   * agent-stderr.log（stderr 分流）+ agent-output.log（人读混合投影，既有消费者不动）。
   * stdout/stderr 混写一个流会让 stderr 插行破坏 NDJSON（codex 实锤）。
   */
  toolEventCapture?: 'none' | 'structured_events' | 'session_transcript';
  /** Freeze the original execution input immediately before launching the native process. */
  beforeSpawn?: () => void;
  /** Called when child spawns — register tree-kill for signal handlers. */
  onActiveChild?: (ctx: { pid: number; kill: () => Promise<KillTreeResult> }) => void;
  onChildExit?: () => void;
  /**
   * t2（plan c6a9e4d2）：Windows agent containment 上下文。非空且 win32 时，
   * agent 经 guardian（KILL_ON_JOB_CLOSE Job）启动：spawn 返回的 child.pid 即
   * **guardian** 的 pid，agent 是 Job 成员——kill guardian = 整树团灭。
   * 身份 token（t3）由 guardian argv 显式携带：`<runId>/<invokeId>`。
   */
  containment?: { runId: string; invokeId: string } | null;
  /** 命中后等待自然退出的宽限（默认 5s；实际取 min(该值, deadlineMs-now)） */
  completionGraceMs?: number;
  /**
   * 本次 invocation 的**绝对** deadline（epoch ms）。grace 不得越过它——
   * 否则收口反而把 run 拖过 wall-clock 预算。
   */
  deadlineMs?: number;
}

/**
 * agent 子进程 env（b7e4d2a9 Todo3 顺序钉死，纯函数可测）：
 *   process.env + extraEnv 合并 → 强制 HEADLESS=1（角色位不由调用方覆盖）→
 *   最终 sanitize（NODE_OPTIONS 预加载）+ stripTrustAnchorEnv（HMAC/registry/
 *   checkpoint 路径/GATE 写权限标，大小写不敏感）→ 交 spawn。
 * 旧顺序 strip 在前、extraEnv 在后展开——extraEnv 可回带 GATE/HMAC，也可覆盖
 * HEADLESS 角色位（cursor 丢 env 事故的修复面之一）。
 */
export function buildAgentSpawnEnv(
  baseEnv: NodeJS.ProcessEnv,
  extraEnv?: Record<string, string>,
  adapterName?: string,
  readonlyInvocation = false,
  managedExecutionOnly = false,
): NodeJS.ProcessEnv {
  const merged: NodeJS.ProcessEnv = { ...baseEnv };
  // d9e4b7c1 T1（v12 P2 泛化）：extraEnv 每个键先清大小写变体再写唯一键——父环境存在
  // `Harness_Device_Test_Product` 等 mixed-case 变体时，直接展开会留两个等价 Windows
  // env key，子进程读取哪个是未定义行为（HEADLESS 单键处理的既有教训推广到全部注入键）。
  for (const [k, v] of Object.entries(extraEnv ?? {})) {
    deleteEnvKeyCaseInsensitive(merged, k);
    merged[k] = v;
  }
  if (adapterName === 'opencode') {
    deleteEnvKeyCaseInsensitive(merged, 'OPENCODE_PERMISSION');
    merged.OPENCODE_PERMISSION = extraEnv?.OPENCODE_PERMISSION ?? '{"*":"allow"}';
  }
  if (adapterName === 'deepseek-harness') {
    // 本次用途决定权限；父 shell 和 extraEnv 的残留不能改变档位。
    deleteEnvKeyCaseInsensitive(merged, 'DSH_PERMISSION_MODE');
    merged.DSH_PERMISSION_MODE = readonlyInvocation ? 'read-only' : managedExecutionOnly ? 'workspace-write' : 'danger-full-access';
  }
  // plan d7f3a9c4 t3：model pin 只随 extraEnv 显式带入——无 pin（extraEnv 缺键/空值）时显式
  // 清理父环境残留（含大小写变体），不得让陈旧 pin 漏入 agent 子进程冒充"已钉"。走共享
  // 执行器 applyGoalModelPinEnv（与 gateInjectedEnv / goalIdentity child env 同源）。
  applyGoalModelPinEnv(merged, extraEnv?.[MAISON_GOAL_MODEL_PIN_ENV]);
  // Goal agents never receive a caller-provided diff baseline; manifest.run_base_sha is the SSOT.
  deleteEnvKeyCaseInsensitive(merged, 'HARNESS_DIFF_BASE_REF');
  // 角色位定档前先清大小写变体（extraEnv 注入 `maison_goal_headless=''` 会与大写键并存，
  // Windows 子进程读取哪个是未定义行为）——保证子进程 env 恰有一个大写 HEADLESS='1'。
  deleteEnvKeyCaseInsensitive(merged, MAISON_GOAL_HEADLESS_ENV);
  merged[MAISON_GOAL_HEADLESS_ENV] = '1';
  return stripTrustAnchorEnv(sanitizeSpawnEnv(merged).env).env;
}

function spawnGuardianFailureStub(message: string, code: string): ChildProcess {
  // containment 结构性不可用（powershell/脚本/binary 解析失败）——不 spawn，
  // 返回一个立即失败的桩 child（与 spawn error 同构，调用方按 spawn 失败处理）。
  // eslint-disable-next-line @typescript-eslint/no-var-requires
  const { EventEmitter } = require('events') as typeof import('events');
  const stub = new EventEmitter() as ChildProcess;
  process.nextTick(() => {
    const err = new Error(message) as NodeJS.ErrnoException;
    err.code = code;
    stub.emit('error', err);
  });
  return stub;
}

// win32 + containment 时 child.pid 是 **guardian** 的 pid（agent 为 Job 成员）。
// guardian 自身不产生任何 stdout 消费（stdio 透传 agent），kill guardian =
// 整树团灭（KILL_ON_JOB_CLOSE），与 killProcessTree(pid) 的既有语义兼容。
export function spawnHeadlessChild(
  plan: HeadlessInvokePlan,
  cwd: string,
  opts: Pick<AgentInvokeOptions, 'extraEnv' | 'containment'>,
): ChildProcess {
  const isWin = process.platform === 'win32';
  const stdio: ['pipe' | 'ignore', 'pipe', 'pipe'] = plan.useStdin
    ? ['pipe', 'pipe', 'pipe']
    : ['ignore', 'pipe', 'pipe'];

  // t2（plan c6a9e4d2）：Windows containment 分支——agent 先入 KILL_ON_JOB_CLOSE
  // Job 再执行用户代码（guardian 内部 SUSPENDED → assign → resume，无竞态窗口）。
  // 失败=invoke 失败如实上浮（fail-closed），绝不绕过 containment 放行。
  // 非 Windows / attended / dry-run 零变化（本分支不进）。
  if (isWin && opts.containment) {
    // eslint-disable-next-line @typescript-eslint/no-var-requires
    const containment = require('./agent-containment') as typeof import('./agent-containment');
    const token = `${opts.containment.runId}/${opts.containment.invokeId}`;
    // P1-7/二轮 review：command line 组装/转义收在本层（标准 Windows argv quoting；
    // cmd shim 一律**解包到 direct 目标**，不经 cmd /C——%VAR% 展开在引号内仍生效
    // 且无可靠转义，实测），guardian 只做 CreateProcess(appName, commandLine)。
    const resolved = containment.resolveAgentCommand(plan.argv);
    if ('error' in resolved) {
      return spawnGuardianFailureStub(resolved.error, 'MAISON_GUARDIAN_BINARY_UNRESOLVED');
    }
    const invocation = containment.buildGuardianInvocation(
      {
        argv: plan.argv,
        cwd,
        commandLine: resolved.commandLine,
        appName: resolved.appName,
      },
      process.pid,
      token,
    );
    if ('error' in invocation) {
      return spawnGuardianFailureStub(invocation.error, 'MAISON_GUARDIAN_UNAVAILABLE');
    }
    return spawn(invocation.file, invocation.args, {
      cwd,
      // shim 字面设置同样经过清洗；runner 显式上下文优先，不能在清洗后回带信任锚。
      env: buildAgentSpawnEnv(process.env, { ...resolved.env, ...opts.extraEnv }, plan.adapterName, plan.readonlyInvocation === true, plan.managedExecutionOnly === true),
      stdio,
      shell: false as const,
      windowsHide: true,
    });
  }

  const opts2 = {
    cwd,
    // P0-7①：agent 子进程剥离 NODE_OPTIONS 预加载注入（防经 agent 环境二次传导进工具链）。
    // t10（codex 六轮 P0-2）：信任锚材料不进 agent env。
    // b7e4d2a9 Todo3：合并后统一 strip + HEADLESS 最后定档（见 buildAgentSpawnEnv）。
    env: buildAgentSpawnEnv(process.env, opts.extraEnv, plan.adapterName, plan.readonlyInvocation === true, plan.managedExecutionOnly === true),
    stdio,
    detached: !isWin,
    shell: false as const,
    // plan c6a9e4d2 t4：spawn 卫生——每 invoke 不弹可见控制台窗（0xC000013A
    // 控制台中断类退出的预防面；guardian 分支见上方的 windowsHide）。
    windowsHide: true,
  };

  if (plan.useCrossSpawn) {
    return crossSpawn(plan.argv[0], plan.argv.slice(1), opts2) as ChildProcess;
  }
  return spawn(plan.argv[0], plan.argv.slice(1), opts2);
}

/**
 * plan c4e8a1f7 T1a：guardian 自有 containment 建立失败 → 投影为既有 spawn_error 事实。
 * 判据（绑定稳定 ASCII marker，不依赖可能乱码的本地化文本、不单凭 exitCode=2）：
 *   exitCode === 2 ∧ stderr 含 `[maison-guardian]` ∧ 含任一稳定 ASCII operation marker
 *   （CreateProcess( / AssignProcessToJobObject / ResumeThread）。
 * 正常收尾 guardian 会透传真实 agent exit code——同样的 2 若来自 agent 自身不得误判。
 */
export const MAISON_GUARDIAN_DIAG_PREFIX = '[maison-guardian]';
export const GUARDIAN_CONTAINMENT_MARKERS: ReadonlyArray<string> = [
  'CreateProcess(',
  'AssignProcessToJobObject',
  'ResumeThread',
] as const;

export function projectGuardianContainmentFailure(
  exitCode: number,
  stderr: string,
): { code: string; message: string } | null {
  if (exitCode !== 2) return null;
  if (!stderr.includes(MAISON_GUARDIAN_DIAG_PREFIX)) return null;
  if (!GUARDIAN_CONTAINMENT_MARKERS.some((m) => stderr.includes(m))) return null;
  const lines = stderr
    .split(/\r?\n/)
    .filter((l) => l.includes(MAISON_GUARDIAN_DIAG_PREFIX))
    .slice(0, 3);
  return {
    code: 'maison_guardian_containment_failed',
    message: lines.join(' | ').slice(0, 500) || 'guardian containment establishment failed',
  };
}

/**
 * plan c4e8a1f7 T1a：session 级 binary 解析（preflight 调用一次，probe/canary/invoke 复用）。
 * 返回 { binary, shadowed }；binary=null 时 shadowed 保留诊断。
 */
export interface SessionResolvedBinary {
  binary: ResolvedHeadlessBinary | null;
  shadowed: string[];
}

export function resolveSessionBinary(
  adapterName: string,
): SessionResolvedBinary {
  const candidates = STRUCTURED_BINARY_CANDIDATES[adapterName] ?? [];
  const resolved = resolveHeadlessBinary([...candidates]);
  return {
    binary: resolved,
    shadowed: resolved?.shadowed ?? [],
  };
}

async function spawnHeadlessAsync(
  plan: HeadlessInvokePlan,
  cwd: string,
  opts: AgentInvokeOptions,
): Promise<AgentInvokeResult> {
  const started = Date.now();
  const nativeModelEnv = buildAgentSpawnEnv(process.env, opts.extraEnv, plan.adapterName, plan.readonlyInvocation === true, plan.managedExecutionOnly === true);
  let codexAfterBytes = 0;
  try {
    const previous = plan.adapterName === 'codex' && opts.providerSessionId ? nativeCodexSessionFile(opts.providerSessionId, nativeModelEnv) : undefined;
    if (previous) codexAfterBytes = fs.statSync(previous).size;
  } catch { /* An unavailable native original supplies no observation, never a new execution gate. */ }
  const nativeModelFiles = new Map<string, string>();
  await new Promise<void>(resolve => setImmediate(resolve));
  if (opts.signal?.aborted || opts.userDeadlineAt && Date.parse(opts.userDeadlineAt) <= Date.now() || opts.deadlineMs !== undefined && opts.deadlineMs <= Date.now()) {
    return { exitCode: 1, stdout: '', stderr: '', command: plan.label, skipped: true,
      ...(opts.signal?.aborted ? { interrupted: true } : { timed_out: true }) };
  }
  const outputIdleMs = resolveAgentOutputIdleMs(cwd);
  opts.beforeSpawn?.();
  const child = spawnHeadlessChild(plan, cwd, opts);
  const pid = child.pid ?? 0;

  let stdout = '';
  let stderr = '';
  const retainInMemory = !opts.outputLogPath;
  const appendCaptured = (target: 'stdout' | 'stderr', chunk: string): void => {
    if (!retainInMemory) {
      const cur = target === 'stdout' ? stdout : stderr;
      const combined = cur + chunk;
      const trimmed =
        combined.length > INVOKE_OUTPUT_MEMORY_CAP
          ? combined.slice(-INVOKE_OUTPUT_MEMORY_CAP)
          : combined;
      if (target === 'stdout') stdout = trimmed;
      else stderr = trimmed;
      return;
    }
    if (target === 'stdout') stdout += chunk;
    else stderr += chunk;
  };
  let timedOut = false;
  let interrupted = false;
  let lastOutputAt = started;
  let providerSessionId: string | undefined;
  let sessionConflict = false;
  let exitCode = 1;
  let signal: string | null = null;
  let killResult: KillTreeResult = {
    kill_attempted: false,
    kill_exit_code: null,
    kill_error: null,
  };

  const outputStream = opts.outputLogPath
    ? fs.createWriteStream(opts.outputLogPath, { flags: 'w', encoding: 'utf-8' })
    : null;

  const terminalParser: TerminalEventParser = opts.terminalEventParser ?? resolveTerminalEventParser(plan.adapterName);
  const protocolAdapter = plan.adapterName ?? (terminalParser === 'codex_turn_jsonl' ? 'codex'
    : terminalParser === 'claude_result_jsonl' ? 'claude' : terminalParser === 'deepseek_run_jsonl' ? 'deepseek-harness' : undefined);
  // Known structured protocols share the existing stdout event log; this does not grant tool audit capability.
  const splitStreams =
    (opts.toolEventCapture === 'structured_events'
      || terminalParser !== 'none' || !!plan.decodeStdout || !!plan.modelBinding || ['codex', 'claude', 'deepseek-harness'].includes(plan.adapterName ?? '')) && opts.outputLogPath
      ? {
          eventsFd: fs.openSync(agentEventsLogPath(opts.outputLogPath), 'w'),
          stderr: fs.createWriteStream(agentStderrLogPath(opts.outputLogPath), { flags: 'w', encoding: 'utf-8' }),
        }
      : null;

  const writeHumanLog = (chunk: string): void => {
    if (outputStream) outputStream.write(chunk);
  };

  // One structured scanner publishes native identity and terminal facts without interpreting model prose.
  let modelBindingMismatch: string | undefined;
  let nativeTurn: unknown;
  const dshUsage = plan.adapterName === 'deepseek-harness' ? createDshUsageCapture() : undefined;
  let nativeWatcher: fs.FSWatcher | undefined, nativeWatchingClosed = false;
  const expectedModel = parseAdapterModelBinding(plan.adapterName ?? 'generic', plan.modelBinding);
  const terminalHooks: { onCompleted?: () => void; onFailed?: () => void } = {};
  const terminalScanner: CodexTerminalScanner | null =
    terminalParser !== 'none' || !!plan.modelBinding || ['codex', 'claude', 'deepseek-harness'].includes(plan.adapterName ?? '')
      ? createCodexTerminalScanner({
          onCompleted: () => terminalHooks.onCompleted?.(),
          onFailed: () => terminalHooks.onFailed?.(),
          onRecord: (record) => {
            dshUsage?.observe(record);
            if (plan.adapterName === 'deepseek-harness' && record.type === 'status' && record.phase === 'turn_start') nativeTurn = record.turn;
            checkNativeModel();
            if (expectedModel && !modelBindingMismatch) {
              modelBindingMismatch = modelMismatch(expectedModel, observedMainModel(plan.adapterName!, record));
              if (modelBindingMismatch) {
                appendCaptured('stderr', `\n${modelBindingMismatch}\n`);
                if (!settleWaiter.isSettled()) { terminalHooks.onFailed?.(); void killTree('terminal_failure'); }
              }
            }
            if (isProviderToolResult(record, plan.adapterName, terminalParser)) opts.onObservation?.({ type: 'tool_result' });
            const id = extractProviderSessionId(record, protocolAdapter);
            if (!id) return;
            if (providerSessionId && providerSessionId !== id || opts.providerSessionId && opts.providerSessionId !== id) {
              sessionConflict = true;
              void killTree('signal');
              return;
            }
            if (!providerSessionId) {
              providerSessionId = id;
              opts.onObservation?.({ type: 'provider_session', provider_session_id: id });
            }
          },
        }, terminalParser)
      : null;

  child.stdout?.setEncoding('utf8');
  child.stdout?.on('data', (s: string) => {
    if (s.length) lastOutputAt = Date.now();
    appendCaptured('stdout', s);
    // Persist the initial identity envelope before publishing its projection to the coordinator.
    if (splitStreams) fs.writeSync(splitStreams.eventsFd, s);
    terminalScanner?.push(s);
    opts.onObservation?.({ type: 'stdout', chunk: s });
    writeHumanLog(s);
  });
  child.stderr?.setEncoding('utf8');
  child.stderr?.on('data', (s: string) => {
    if (s.length) lastOutputAt = Date.now();
    appendCaptured('stderr', s);
    if (splitStreams) splitStreams.stderr.write(s);
    opts.onObservation?.({ type: 'stderr', chunk: s });
    writeHumanLog(s);
  });

  if (plan.useStdin && plan.stdin && child.stdin) {
    child.stdin.write(plan.stdin);
    child.stdin.end();
  }

  let killInFlight: Promise<void> | null = null;
  let killTriggered = false;
  let completionCleanupTriggered = false;
  let outputIdleTimer: NodeJS.Timeout | null = null;

  const settleWaiter = createChildSettleWaiter(child, { outputStream });
  type InvokeClosureObservation = 'none' | 'completion' | 'terminal_failure';
  let closureObservation: InvokeClosureObservation = 'none';

  const killTree = (reason: 'timeout' | 'signal' | 'completion' | 'terminal_failure'): Promise<void> => {
    if (reason === 'signal' && closureObservation === 'completion') return Promise.resolve();
    if (killTriggered && killInFlight) return killInFlight;
    killTriggered = true;
    if (outputIdleTimer) { clearTimeout(outputIdleTimer); outputIdleTimer = null; }
    completionCleanupTriggered = reason === 'completion';
    if (reason === 'timeout') timedOut = true;
    if (reason === 'signal') interrupted = true;
    // reason='completion' 刻意不置任何失败标记：证据已确定性完成，这不是超时也不是
    // agent 失败——归错类会让上层按失败路径重试一个已经完成的阶段。
    // reason='terminal_failure'（plan e6b3f8d2 t1）同理不置 timedOut：失败语义由
    // terminalFailureObserved + exitCode 规范化承载，**不得**冒充超时。
    settleWaiter.armForceSettleAfterKill();
    if (modelBindingMismatch && opts.containment && process.platform === 'win32') {
      // Closing our guardian's handle terminates its Job atomically before slower tree diagnostics.
      try { child.kill('SIGKILL'); } catch { /* Existing bounded tree cleanup remains the fallback. */ }
    }
    killInFlight = (async () => {
      if (pid > 0) {
        killResult = await awaitPromiseWithTimeout(
          killProcessTree(pid),
          DEFAULT_KILL_PROCESS_TREE_WAIT_MS,
          {
            kill_attempted: true,
            kill_exit_code: null,
            kill_error: 'kill_process_tree_timeout',
          },
        );
      }
    })();
    return killInFlight;
  };

  if (pid > 0 && opts.onActiveChild) {
    opts.onActiveChild({
      pid,
      kill: async () => {
        await killTree('signal');
        return killResult;
      },
    });
  }
  const abort = (): void => { void killTree('signal'); };
  opts.signal?.addEventListener('abort', abort, { once: true });
  if (opts.signal?.aborted) abort();
  function checkNativeModel(): void {
    if (!expectedModel || !['deepseek-harness', 'codex', 'opencode'].includes(expectedModel.adapter) || !providerSessionId || modelBindingMismatch) return;
    try {
      modelBindingMismatch = expectedModel.adapter === 'deepseek-harness'
        ? nativeDshModelMismatch(expectedModel, providerSessionId, cwd, nativeModelEnv, nativeTurn, nativeModelFiles)
        : expectedModel.adapter === 'codex' ? nativeCodexModelMismatch(expectedModel, providerSessionId, cwd, nativeModelEnv, codexAfterBytes, nativeModelFiles)
          : nativeOpenCodeModelMismatch(expectedModel, providerSessionId, cwd, started, nativeModelFiles);
      const file = nativeModelFiles.get('file');
      if (file && !nativeWatcher && !nativeWatchingClosed) {
        nativeWatcher = fs.watch(file, checkNativeModel);
        nativeWatcher.on('error', () => { nativeWatcher?.close(); nativeWatcher = undefined; });
      }
    }
    catch { return; /* A frame still being written supplies no comparable record yet. */ }
    if (modelBindingMismatch) {
      appendCaptured('stderr', `\n${modelBindingMismatch}\n`);
      if (!settleWaiter.isSettled()) { terminalHooks.onFailed?.(); void killTree('terminal_failure'); }
    }
  }
  const nativeModelTimer = expectedModel && ['deepseek-harness', 'codex', 'opencode'].includes(expectedModel.adapter) ? setInterval(checkNativeModel, 100) : null;

  // Only the child streams update lastOutputAt; framework leases/heartbeats never extend it.
  // Opaque adapters have the same finite backstop and return unknown, never a product FAIL.
  const armOutputIdle = (): void => {
    if (settleWaiter.isSettled() || killTriggered || closureObservation !== 'none') return;
    const remainingMs = Math.max(0, outputIdleMs - (Date.now() - lastOutputAt));
    outputIdleTimer = setTimeout(() => {
      outputIdleTimer = null;
      if (settleWaiter.isSettled() || killTriggered || closureObservation !== 'none') return;
      if (Date.now() - lastOutputAt < outputIdleMs) { armOutputIdle(); return; }
      const diagnostic = '\n[maison] Native CLI produced no stdout/stderr growth for the hang-protection window; interrupted with results unknown and partial work preserved.\n';
      appendCaptured('stderr', diagnostic);
      writeHumanLog(diagnostic);
      void killTree('signal');
    }, Math.min(remainingMs, 2_147_483_647));
  };
  armOutputIdle();

  // Terminal completion/failure still owns its existing short settlement grace.
  /** R8：completion 命中时取消了 hard timeout —— 用于断言二者互斥 */
  let timeoutCancelledByCompletion = false;

  // hard timeout 的**原到期时刻**。terminal completion 可以暂时取消 timer；若随后收到
  // terminal failure，失败优先并按这个原时刻恢复 wall-clock backstop，不能从失败时刻
  // 重新起算一个完整 timeout（那会悄悄放大预算）。
  const timeoutMs = opts.timeoutMs;
  const userDeadline = opts.userDeadlineAt ? Date.parse(opts.userDeadlineAt) : Infinity;
  const effectiveDeadline = Math.min(timeoutMs && timeoutMs > 0 ? started + timeoutMs : Infinity, userDeadline, opts.deadlineMs ?? Infinity);
  const hardTimeoutAtMs = Number.isFinite(effectiveDeadline) ? effectiveDeadline : null;
  let timeoutTimer: NodeJS.Timeout | null = null;
  const armHardTimeout = (): void => {
    if (hardTimeoutAtMs === null || timeoutTimer || timedOut) return;
    const remainingMs = Math.max(0, hardTimeoutAtMs - Date.now());
    timeoutTimer = setTimeout(() => {
      timeoutTimer = null;
      if (Date.now() < hardTimeoutAtMs) { armHardTimeout(); return; }
      // R8：只有仍由 completion 占有仲裁位时才豁免 hard timeout。terminal failure
      // 会先夺回仲裁位并恢复本 timer，因此不得被旧 completion 洗白。
      if (closureObservation === 'completion') return;
      void killTree('timeout');
    }, Math.min(remainingMs, 2_147_483_647));
  };
  armHardTimeout();

  /**
   * 收口共用原语：宽限内自然退出即最佳，仍存活才 tree-kill 本次 invocation。
   * grace 不得越过绝对 deadline——收口不能反过来把 run 拖过 wall-clock 预算。
   */
  const armSettleGrace = (reason: 'completion' | 'terminal_failure'): void => {
    const graceBudget = opts.completionGraceMs ?? DEFAULT_COMPLETION_GRACE_MS;
    const deadline = Math.min(opts.deadlineMs ?? Infinity, hardTimeoutAtMs ?? Infinity);
    const untilDeadline = Number.isFinite(deadline) ? deadline - Date.now() : graceBudget;
    const grace = Math.max(0, Math.min(graceBudget, untilDeadline));
    setTimeout(() => {
      if (!settleWaiter.isSettled()) void killTree(reason);
    }, grace);
  };

  /**
   * plan e6b3f8d2 t1 review 收口：adapter terminal 终态的**唯一仲裁入口**。
   * `terminal_failure` 优先于任何 completion：
   *   · completion 命中即取消 hard timeout，避免 deadline/grace 竞争制造双真；
   *   · failure 已成立后，completed terminal 都不能再置 completion；
   *   · completion 先成立、随后收到 failure 时，撤销 completion 并按原到期时刻恢复 hard timeout；
    *   · 两路仍复用同一 settle/grace 原语，最终结果强制互斥。
   */
  const observeClosure = (observation: Exclude<InvokeClosureObservation, 'none'>): void => {
    if (outputIdleTimer) { clearTimeout(outputIdleTimer); outputIdleTimer = null; }
    if (observation === 'completion') {
      if (closureObservation !== 'none' || timedOut || interrupted) return;
      closureObservation = 'completion';
      if (timeoutTimer) {
        clearTimeout(timeoutTimer);
        timeoutTimer = null;
        timeoutCancelledByCompletion = true;
      }
      armSettleGrace('completion');
      opts.onObservation?.({ type: 'terminal', completion_observed: true });
      return;
    }

    if (closureObservation === 'terminal_failure') return;
    const supersededCompletion = closureObservation === 'completion';
    closureObservation = 'terminal_failure';
    opts.onObservation?.({ type: 'terminal', terminal_failure_observed: true });
    if (supersededCompletion && timeoutCancelledByCompletion) {
      timeoutCancelledByCompletion = false;
      armHardTimeout();
    }
    // failed 之后进程若拒不退出且 grace kill 也没打死，恢复后的 hard timeout 仍是最后兜底。
    armSettleGrace('terminal_failure');
  };

  const observeCompletion = (): void => observeClosure('completion');
  const observeTerminalFailure = (): void => observeClosure('terminal_failure');

  // terminal 观测钩子在 stdout 监听注册时尚未定义（本函数体全程同步，无 await 间隔，
  // 故实际不会有 chunk 先到）；即便如此，下方仍做一次事实回放，结构上消除竞态。
  terminalHooks.onCompleted = observeCompletion;
  terminalHooks.onFailed = observeTerminalFailure;
  {
    const early = terminalScanner?.state();
    if (early?.completionObserved) observeCompletion();
    if (early?.terminalFailureObserved) observeTerminalFailure();
  }

  const settled = await settleWaiter.promise;
  if (nativeModelTimer) clearInterval(nativeModelTimer);
  nativeWatchingClosed = true; nativeWatcher?.close();
  checkNativeModel();
  if (outputIdleTimer) { clearTimeout(outputIdleTimer); outputIdleTimer = null; }
  opts.signal?.removeEventListener('abort', abort);
  if (splitStreams) {
    fs.closeSync(splitStreams.eventsFd);
    await new Promise<void>((resolve) => splitStreams.stderr.end(resolve));
  }

  // 终局补齐：先摘钩子再 flush——进程已 settle，残片里的终态只补事实，不得再 arm
  // 任何 grace/kill（那会白白吊住 event loop）。timedOut 已成立时不追认 terminal 事实：
  // 被 wall 杀掉的进程吐出的残片不能反过来洗成"正常收口"。
  terminalHooks.onCompleted = undefined;
  terminalHooks.onFailed = undefined;
  terminalScanner?.flush();
  const terminalState = terminalScanner?.state() ?? null;
  if (!timedOut && !interrupted) {
    // flush 可能补出末行终态；此时 child 已 settle，不再 arm grace/timer，只做最终事实仲裁。
    // failure 优先，确保 parser 状态即使同时含两终态也绝不把双真带出 invoke 边界。
    if (terminalState?.terminalFailureObserved) closureObservation = 'terminal_failure';
    else if (terminalState?.completionObserved && closureObservation === 'none') closureObservation = 'completion';
  }

  if (killInFlight) {
    await awaitPromiseWithTimeout(killInFlight, DEFAULT_KILL_INFLIGHT_DRAIN_MS, undefined);
  }

  if (timeoutTimer) clearTimeout(timeoutTimer);

  exitCode = settled.exitCode;
  signal = settled.signal;

  opts.onChildExit?.();

  const duration_ms = Date.now() - started;

  // plan c4e8a1f7 T1a：guardian 自有的 CreateProcess/Assign/Resume 确定性建立失败在
  // agent-invoke 边界投影为同一 spawn_error 事实（消费侧共享 hard-CLI 分类据此早停）。
  // 普通 agent 内容失败（exit 2 无 guardian 诊断）保持原样（不投影、走既有 harness/retry）。
  let spawnError = settled.spawn_error;
  if (!spawnError && opts.containment && process.platform === 'win32') {
    const guardianProjection = projectGuardianContainmentFailure(exitCode, stderr);
    if (guardianProjection) spawnError = guardianProjection;
  }

  // plan e6b3f8d2 t1：terminal 摘要——`turn.failed` 正文 + 顶层 `error` 事件（解析后明文）。
  // 不参与 settle / api_disconnected；例外只有两处，且都只读终态信封：exit≠0 时作为
  // resolveInvokeHardCliFailure 的输入（400 信封 + 实采措辞表 CODEX_400_PERMANENT_KINDS；
  // plan 4e6fb3b6 起 `turn.failed` 段的 401/403 也算），以及 goal-headless-sentinel 的 codex 分支
  // （`turn.failed` 段的 429/5xx 归瞬时重试）。顶层 `error` 段不参与任何判定。
  // stdout 里同一信封是转义形态，命不中；删掉它会让 400 退回门禁误归因。
  const terminalDiagnostics = [
    ...(terminalState?.failureExcerpt ? [`${terminalParser === 'codex_turn_jsonl' ? 'turn.failed' : 'result.failed'}: ${terminalState.failureExcerpt}`] : []),
    ...(terminalState?.errorExcerpts ?? []).map((e) => `error: ${e}`),
  ];
  const terminalErrorExcerpt =
    terminalDiagnostics.length > 0 ? terminalDiagnostics.join(' | ').slice(0, 2000) : undefined;

  // 唯一仲裁态投影为两个历史结果字段；结构上不可能双真。
  const completionObserved = closureObservation === 'completion'
    && !timedOut && !interrupted && !sessionConflict && !modelBindingMismatch
    && (exitCode === 0 || completionCleanupTriggered);
  const terminalFailureObserved = closureObservation === 'terminal_failure' || sessionConflict || !!modelBindingMismatch;

  return {
    // plan e6b3f8d2 t1：terminal 失败终态在 exit 0 时规范化为非零——复用 timedOut 同款，
    // 否则 `agentFailed = exitCode!==0 && completionObserved!==true` 会把失败洗白。
    exitCode: timedOut || interrupted || terminalFailureObserved ? (exitCode === 0 ? 1 : exitCode) : exitCode,
    stdout,
    stderr,
    command: plan.label,
    pid: pid || undefined,
    duration_ms,
    timed_out: timedOut || undefined,
    interrupted: interrupted || undefined,
    ...(providerSessionId && !sessionConflict ? { provider_session_id: providerSessionId } : {}),
    ...(sessionConflict ? { nativeSessionRebuildReason: 'provider_session_id_conflict' } : {}),
    // silent_killed 写侧已删除（plan e6b3f8d2 t1）——字段仍在 interface 上供读侧兼容历史事件。
    completion_observed: completionObserved || undefined,
    terminal_failure_observed: terminalFailureObserved || undefined,
    ...(modelBindingMismatch ? { model_binding_mismatch: modelBindingMismatch } : {}),
    ...(terminalErrorExcerpt ? { terminal_error_excerpt: terminalErrorExcerpt } : {}),
    signal,
    lingering_pipe: settled.lingering_pipe || undefined,
    // plan d7f3a9c4 t4 / c4e8a1f7 T1a：spawn race 与 guardian 建立失败统一结构化事实。
    ...(spawnError ? { spawn_error: spawnError } : {}),
    kill_attempted: killResult.kill_attempted,
    kill_exit_code: killResult.kill_exit_code,
    kill_error: killResult.kill_error,
    // usage 是旁路事实：按声明采集，失败降 proxy，不影响主流程
    usage: dshUsage ? dshUsage.result() : deriveInvokeUsage(opts.usageCapture, stdout, stderr),
  };
}

/**
 * binary 不可执行时的诊断归属（plan c7a9e2f4 #5b；导出供单测）：
 * 优先取 plan.adapterName（内建 plan 均显式携带）；argv[0] 子串猜测仅兜底
 * custom headless_invoke——codeagentcli 须在 codex/claude 之前判
 *（不含 'claude' 子串，纯猜测时代会误报 cursor）。
 */
export function diagnoseAdapterForBinaryIssue(
  plan: Pick<HeadlessInvokePlan, 'argv' | 'adapterName'>,
): string {
  return plan.adapterName && plan.adapterName in STRUCTURED_BINARY_CANDIDATES ? plan.adapterName
    : plan.argv[0]?.includes('codeagent') ? 'codeagent'
    : plan.argv[0]?.includes('claude') ? 'claude'
    : plan.argv[0]?.includes('codex') ? 'codex'
    : plan.argv[0]?.includes('chrys') ? 'chrys'
    : plan.argv[0]?.includes('opencode') ? 'opencode'
    : 'cursor';
}

export async function invokeAgentHeadless(
  plan: HeadlessInvokePlan,
  cwd: string,
  opts?: AgentInvokeOptions,
): Promise<AgentInvokeResult> {
  const startedAt = Date.now();
  const command = plan.label;
  if (opts?.userDeadlineAt && !Number.isFinite(Date.parse(opts.userDeadlineAt))) {
    return { exitCode: 1, stdout: '', stderr: 'user_deadline_at_invalid', command };
  }
  if (opts?.signal?.aborted || opts?.userDeadlineAt && Date.parse(opts.userDeadlineAt) <= Date.now()) {
    return { exitCode: 1, stdout: '', stderr: '', command,
      ...(opts.signal?.aborted ? { interrupted: true } : { timed_out: true }) };
  }
  const invokeDeadline = Math.min(opts?.userDeadlineAt ? Date.parse(opts.userDeadlineAt) : Infinity,
    opts?.timeoutMs && opts.timeoutMs > 0 ? startedAt + opts.timeoutMs : Infinity, opts?.deadlineMs ?? Infinity);
  const managedDsh = plan.adapterName === 'deepseek-harness' && opts?.authorization?.managed_execution_only === true;
  const managedRole = plan.readonlyInvocation || opts?.readonlyInvocation ? 'verifier' : 'author';
  const managedRejection = async (stderr: string, spawnError?: AgentInvokeResult['spawn_error']): Promise<AgentInvokeResult> => {
    // The DSH metadata subprocess is synchronous. Let pending cancellation events run before reporting its result.
    await new Promise<void>(resolve => setImmediate(resolve));
    if (opts?.signal?.aborted || Date.now() >= invokeDeadline) return { exitCode: 1, stdout: '', stderr: '', command, skipped: true,
      ...(opts?.signal?.aborted ? { interrupted: true } : { timed_out: true }) };
    return { exitCode: 1, stdout: '', stderr, command, skipped: true,
      ...(spawnError ? { spawn_error: { code: spawnError.code, message: stderr } } : {}) };
  };
  try {
    plan = withInvocationAuthorization(plan, opts ?? {});
  } catch (error) {
    if (managedDsh) return managedRejection(dshManagedPreflightFailure(managedRole, error));
    const reason = (error as Error).message;
    return { exitCode: 1, stdout: '', stderr: reason, command, nativeSessionRebuildReason: reason };
  }
  try {
    plan = withProviderSession(plan, opts?.providerSessionId);
  } catch (error) {
    const reason = (error as Error).message;
    return { exitCode: 1, stdout: '', stderr: reason, command,
      nativeSessionRebuildReason: reason };
  }
  if (opts?.dryRun) {
    return { exitCode: 0, stdout: '[dry-run] agent invoke skipped', stderr: '', command, skipped: true };
  }

  if (plan.resolvedBinary && !headlessBinarySpawnable(plan.resolvedBinary)) {
    if (managedDsh) return managedRejection(dshManagedPreflightFailure(managedRole, '原生配置子进程无法启动'),
      { code: 'resolved_binary_unspawnable', message: '' });
    const adapterGuess = diagnoseAdapterForBinaryIssue(plan);
    const candidates = STRUCTURED_BINARY_CANDIDATES[adapterGuess] ?? [...CURSOR_HEADLESS_BINARY_CANDIDATES];
    const stderr = formatHeadlessBinaryIssue(adapterGuess, [...candidates], plan.resolvedBinary);
    // plan d7f3a9c4 t4：resolvedBinary 短路与真实 child error 产出**同一种** spawn_error 结构化
    // 事实（不靠 stderr 猜 spawn failure）——金丝雀硬失败分类据此统一判定。
    return {
      exitCode: 1,
      stdout: '',
      stderr,
      command,
      spawn_error: { code: 'resolved_binary_unspawnable', message: stderr },
    };
  }

  if (plan.adapterName) {
    try {
      const pin = parseAdapterModelBinding(plan.adapterName, plan.modelBinding);
      assertModelReplay(pin, cwd, buildAgentSpawnEnv(process.env, opts?.extraEnv, plan.adapterName, plan.readonlyInvocation === true,
        plan.managedExecutionOnly === true), invokeDeadline);
      plan = withFrozenModelArguments(plan);
      opts = { ...opts, extraEnv: { ...opts?.extraEnv, [MAISON_GOAL_MODEL_PIN_ENV]: plan.modelBinding! } };
      if (['claude', 'codeagent'].includes(pin.adapter) && pin.provider) {
        opts.extraEnv!.CLAUDE_CONFIG_DIR = path.dirname(pin.config_source!);
        if (pin.adapter === 'codeagent') opts.extraEnv!.CODEAGENT3_CONFIG_DIR = path.dirname(pin.config_source!);
        assertClaudeModelRoute(pin, cwd, buildAgentSpawnEnv(process.env, opts.extraEnv, pin.adapter, plan.readonlyInvocation === true));
        opts.extraEnv!.ANTHROPIC_BASE_URL = pin.provider === 'anthropic' ? 'https://api.anthropic.com' : pin.provider;
      }
      if (pin.adapter === 'codex' && pin.config_source) opts.extraEnv!.CODEX_HOME = path.dirname(pin.config_source);
      if (pin.adapter === 'opencode') {
        const ambient = buildAgentSpawnEnv(process.env, opts.extraEnv, pin.adapter, plan.readonlyInvocation === true);
        if (['OPENCODE_CONFIG', 'OPENCODE_CONFIG_CONTENT', 'OPENCODE_CONFIG_DIR'].some(key => ambient[key])) {
          throw new Error('OpenCode 存在未绑定的额外配置层；保留任务，提供可准确回放的原生配置来源后继续。未启动模型请求。');
        }
        const home = openCodeModelHome(pin);
        Object.assign(opts.extraEnv!, { HOME: home, USERPROFILE: home, XDG_CONFIG_HOME: path.join(home, '.config'),
          XDG_DATA_HOME: path.join(home, '.local/share'), XDG_STATE_HOME: path.join(home, '.local/state') });
        const failure = verifyOpenCodeModelConfig(plan.argv[0], pin, buildAgentSpawnEnv(process.env, opts.extraEnv, pin.adapter, plan.readonlyInvocation === true), cwd, invokeDeadline);
        if (failure) throw new Error(failure);
      }
      if (pin.adapter === 'deepseek-harness') {
        opts.extraEnv!.DSH_HOME = dshModelHome(pin);
        const readonly = plan.readonlyInvocation === true;
        const managed = plan.managedExecutionOnly === true;
        if (managed) {
          try {
            deleteEnvKeyCaseInsensitive(opts.extraEnv!, 'MAISON_DSH_OPAQUE_INPUTS');
            opts.extraEnv!.MAISON_DSH_OPAQUE_INPUTS = JSON.stringify(
              readOpaqueRequestBuildInputs(cwd, path.resolve(__dirname, '../../..')));
          } catch {
            throw new Error('provider_authorization_unsupported: 未能核对本项目的受管 DSH 私密输入范围；未启动模型请求');
          }
        }
        const failure = verifyDshModelConfig(plan.argv, pin,
          buildAgentSpawnEnv(process.env, opts.extraEnv, pin.adapter, readonly, managed), cwd, invokeDeadline, readonly, managed);
        if (failure) {
          if (managed) return managedRejection(failure);
          throw new Error(failure);
        }
      } else if (plan.resolvedBinary && ['codex', 'claude', 'codeagent', 'cursor'].includes(pin.adapter)) {
        const failure = await verifyNativeModelCatalogue(plan.argv[0], pin, buildAgentSpawnEnv(process.env, opts.extraEnv, pin.adapter, plan.readonlyInvocation === true), cwd, invokeDeadline, opts.signal);
        if (failure) throw new Error(failure);
      }
    } catch (error) {
      if (opts?.signal?.aborted || Date.now() >= invokeDeadline) return { exitCode: 1, stdout: '', stderr: '', command, skipped: true,
        ...(opts?.signal?.aborted ? { interrupted: true } : { timed_out: true }) };
      const spawnError = (error as { spawn_error?: AgentInvokeResult['spawn_error'] }).spawn_error;
      if (managedDsh) return managedRejection(dshManagedPreflightFailure(managedRole, error), spawnError);
      if (spawnError) return { exitCode: 1, stdout: '', stderr: spawnError.message, command, spawn_error: spawnError };
      return { exitCode: 1, stdout: '', stderr: (error as Error).message, command, skipped: true };
    }
  }


  const result = await spawnHeadlessAsync(plan, cwd, { ...opts, ...(Number.isFinite(invokeDeadline)
    ? { deadlineMs: invokeDeadline, timeoutMs: Math.max(1, invokeDeadline - Date.now()) } : {}) });
  if (opts?.readonlyInvocation || plan.readonlyInvocation) {
    result.readonly_enforced = plan.adapterName === 'deepseek-harness' ? plan.readonlyInvocation === true
      : opts?.readonlyInvocation === true && supportsNativeReadonlyInvocation(plan.adapterName);
    if (!result.readonly_enforced) result.readonly_diagnostic =
      '当前 adapter 未强制原生只读；调用方须以既有调用前后快照核对实际写入，不能据此签发通过。';
  }
  if (opts?.providerSessionId && result.exitCode !== 0 && !result.completion_observed && !result.model_binding_mismatch) {
    const reason = providerSessionUnavailableReason(plan.adapterName, opts.providerSessionId, result.stdout, result.stderr, result.provider_session_id);
    if (reason && (reason !== DSH_CONTEXT_WINDOW_REBUILD_REASON || !result.timed_out && !result.interrupted)) result.nativeSessionRebuildReason = reason;
  }
  return result;
}

/** 硬失败分类所需的最小 invoke 事实（AgentInvokeResult 子集 + spawn_error）。 */
export interface InvokeHardCliFailureFacts {
  exitCode: number;
  timed_out?: boolean;
  silent_killed?: boolean;
  skipped?: boolean;
  stdout: string;
  stderr: string;
  spawn_error?: { code?: string; message: string };
  /**
   * codex `turn.failed` / 顶层 `error` 事件的**解析后**正文（agent-invoke 边界产出）。
   * stdout 里同一信封是 JSON 字符串转义形态（`\"status\":400`），签名只能在这里命中。
   */
  terminal_error_excerpt?: string;
}

/**
 * CLI/config 参数不兼容的 stderr 显式枚举签名（plan ④ 正则纪律）：
 *  - 行首锚定（`^`）——`^error:` / `^Usage:` 单独出现会误判认证/额度/模型服务错误；
 *  - 只认签名关键字本身，`Usage:` 仅作辅助特征、**不能单独触发**；
 *  - 逐行限长（防 10KB 长行回溯灾难），禁 `[^\n]*` 前缀，禁全文 stringify。
 */
const HARD_CLI_STDERR_SIGNATURES: ReadonlyArray<RegExp> = [
  // error: unknown argument '--foo' / error: unexpected argument '--foo' found / error: unrecognized option '--foo'
  // `^[ \t]*` 只放行行首空白缩进（仍锚定行首，不是任意前缀——禁 `[^\n]*`）。
  /^[ \t]*(?:error:\s*)?(?:unknown argument|unexpected argument|unrecognized option)/i,
  // error: Error loading config ... / Error loading config: ...
  /^[ \t]*(?:error:\s*)?Error loading config/i,
];

/** stderr 单行参与签名匹配的最大长度（超过即截断——只保留行首签名区）。 */
const HARD_CLI_LINE_CAP = 1024;

/**
 * plan c4e8a1f7 T1a：已恢复的 Codex 结构化模型兼容 400 信封精确签名（脱敏 fixture）：
 *   {"type":"error","status":400,"error":{"type":"invalid_request_error",
 *    "message":"The 'gpt-5.6-luna' model requires a newer version of Codex. ..."}}
 * 判据=签名键值同时在场（stdout/stderr 皆扫）。生产判据**不维护 model→CLI 版本静态表**；
 * 只对实际调用返回的精确结构化永久错误 fail-fast，普通非零退出仍走原行为。
 */
const CODEX_400_ENVELOPE_SIGNATURES: ReadonlyArray<RegExp> = [
  /"type"\s*:\s*"error"/,
  /"status"\s*:\s*400/,
  /"type"\s*:\s*"invalid_request_error"/,
];

/**
 * 400 信封内的永久错误措辞 → 定性文案。每条对应一份宿主实采样本，不做泛化：
 *  - requires a newer version of Codex：c4e8a1f7 事故（CLI 过旧）；
 *  - model is not supported：2026-09-26 宿主 run 0457a6（`~/.codex/config.toml` 默认
 *    模型在 ChatGPT 账号下不可用，run 未钉 --adapter-model）。
 */
const CODEX_400_PERMANENT_KINDS: ReadonlyArray<{ re: RegExp; label: string }> = [
  {
    re: /requires a newer version of Codex/i,
    label: 'Codex 模型兼容硬错误：当前 Codex CLI 版本过低，模型要求更新版本（status=400 + invalid_request_error + requires a newer version of Codex）——升级 Codex CLI 后重跑，非内容失败。',
  },
  {
    re: /model is not supported/i,
    label: 'Codex 模型不可用硬错误：本次生效的模型（--adapter-model 钉值，未钉时为 adapter 用户配置的默认模型）不被当前 Codex 账号/CLI 支持（status=400 + invalid_request_error + model is not supported）——用 --adapter-model <可用模型> 钉一个可用模型后重跑，非内容失败。',
  },
];

function matchCodex400Permanent(allOutput: string): { label: string; line: string } | null {
  // 防御：只扫前 64KB（真实 400 信封体很小，签名在头部）。
  const bounded = allOutput.length > HARD_CLI_LINE_CAP * 64
    ? allOutput.slice(0, HARD_CLI_LINE_CAP * 64)
    : allOutput;
  if (!CODEX_400_ENVELOPE_SIGNATURES.every((re) => re.test(bounded))) return null;
  for (const kind of CODEX_400_PERMANENT_KINDS) {
    if (!kind.re.test(bounded)) continue;
    const line = bounded.split(/\r?\n/).find((l) => kind.re.test(l.slice(0, HARD_CLI_LINE_CAP))) ?? '';
    return { label: kind.label, line: line.trim().slice(0, 500) };
  }
  return null;
}

/** 400 信封 + 实采措辞表的命中（resolveInvokeHardCliFailure ③ 与 isModelUnsupportedFailure 共用同一判定）。 */
function codexModel400Hit(facts: InvokeHardCliFailureFacts): { label: string; line: string } | null {
  return matchCodex400Permanent(`${facts.terminal_error_excerpt ?? ''}\n${facts.stderr}\n${facts.stdout}`);
}

export function resolveInvokeHardCliFailure(
  facts: InvokeHardCliFailureFacts,
): string | null {
  if (facts.skipped) return null;
  if (facts.timed_out || facts.silent_killed) return null;
  // ① child spawn race / guardian 建立失败：结构化事实在场即硬失败（不靠 stderr 猜）。
  if (facts.spawn_error) {
    const isGuardian =
      facts.spawn_error.code === 'maison_guardian_containment_failed' ||
      (facts.stderr || '').includes('[maison-guardian]');
    return isGuardian
      ? `guardian containment 建立失败（${facts.spawn_error.message}）`
      : `child spawn error（${facts.spawn_error.code ?? 'spawn'}）：${facts.spawn_error.message}`;
  }
  // ③ Codex 结构化模型兼容 400（先于②判——它是 CLI 兼容类硬错误，run 必停机）。
  // 解析后的 terminal 正文排最前：stdout 里的同一信封是转义形态，签名命不中。
  if (facts.exitCode !== 0) {
    if (facts.stderr.split(/\r?\n/).some(line => /^dsh: MISSING_CREDENTIAL:/.test(line))) {
      return 'DSH 缺少凭据（MISSING_CREDENTIAL）：请在同一 DSH_HOME 的 DSH 模型设置中保存所选模型来源要求的密钥后重跑；'
        + '也可配置到启动 Goal 的环境或 DSH_HOME/.env 后重跑。保存凭据优先于环境；'
        + 'DSH 工具 shell 会过滤 KEY 类变量，不能假设主会话环境凭据会继承。不要输出密钥；这是外部配置错误，不是内容失败。';
    }
    const hit = codexModel400Hit(facts);
    if (hit) return hit.line ? `${hit.label}原文：${hit.line}` : hit.label;
    // plan 4e6fb3b6 §4：同一信封的 401/403（认证失败/无权限）同属外部硬失败——重试同一调用不会变；
    // 只认 turn.failed 终态段（terminal 契约），429/5xx 归瞬时（goal-headless-sentinel），400 仍走上面。
    // 没有真实 401/403 样本：按 400 真实信封形状加状态码识别，形态不同则落回既有路径。
    const status = codexTerminalFailureStatus(facts.terminal_error_excerpt);
    if (status === 401 || status === 403) {
      return `Codex 认证/权限硬错误（status=${status}）：当前 Codex 登录状态或账号权限不允许本次调用——`
        + `重新登录或换有权限的账号后重跑，非内容失败。原文：${facts.terminal_error_excerpt!.slice(0, 500)}`;
    }
  }
  // ② CLI/config 参数不兼容——必要条件缺一不可。
  if (facts.exitCode === 0) return null;
  const lines = facts.stderr.split(/\r?\n/);
  for (const line of lines) {
    const capped = line.slice(0, HARD_CLI_LINE_CAP);
    for (const sig of HARD_CLI_STDERR_SIGNATURES) {
      if (sig.test(capped)) {
        return `CLI/config 参数不兼容：${capped.trim().slice(0, 300)}`;
      }
    }
  }
  return null;
}
