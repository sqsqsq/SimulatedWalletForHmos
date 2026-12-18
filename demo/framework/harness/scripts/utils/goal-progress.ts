/**
 * Goal progress projection — derive progress.json / progress.md from events.jsonl + manifest + locks.
 */

import * as fs from 'fs';
import * as os from 'os';
import * as path from 'path';
// M5A §4.3：逻辑 featureId → 物理相对路径唯一 SSOT（锁/run 路径必须经它展开）
import { featureRelativePath } from './feature-identity';
import { isDryReportDir, type GoalManifest } from './goal-manifest';
import { inspectGoalRunCreationFiles, applyScopeRevisions, eventsWithScopeRevocations } from './goal-run-creation';
import { validateExecutionScope, effectiveScopeView } from './execution-scope';
import {
  LEGACY_FEATURE_PHASE_ORDER,
  resolveFeatureTrack,
  workflowFeaturePhases,
} from './runtime-policy';
import { loadFeatureTrackDecl } from './feature-track';
import {
  phaseInvocationStart,
  invocationOutputLogPath,
  countAgentInvokeStarts,
  filterAuthoritativeEvents,
  readSupersededAncestorRuns,
  loadEventsJsonl,
  partitionExecutionSessions,
  resolveEffectiveRunEnd,
  resolveWallClockStartMs,
  type GoalRunEvent,
} from './goal-runner-phase';
import {
  FEATURE_LOCK_NAME,
  isLockStale,
  isPidAlive,
  readLockRecord,
  RUN_LOCK_NAME,
  STALE_LOCK_MS,
  type LockRecord,
} from './goal-run-lock';
import {
  resolveAutoChain,
  type FeaturePhase,
  type GoalRunStatus,
} from './phase-transition-policy';
import { normalizePhaseId } from './phase-alias';
import { assessFeature } from './feature-assessment';
import { renderCurrentDisposition, type CurrentDisposition } from './check-disposition';
import type { WorkflowSpec } from '../../workflow-loader';
import { reduceRunState, type RecoveryDiagnostic } from './run-state-reducer';
import { findUnclosedGuardianBounds } from './goal-containment-reconcile';
import { defaultProcessProbe } from './device-session';
import type { Disposition, WaitKind } from './adjudication';

export const PROGRESS_SCHEMA_VERSION = '1.0';
export const LOCK_HEARTBEAT_MS = 60_000;
/** Freshness degrade when generated_at older than this (2–3× heartbeat). */
export const FRESHNESS_STALE_MS = LOCK_HEARTBEAT_MS * 3;
/** Soft stall window — quiet but lock fresh. */
export const SOFT_STALL_MS = 10 * 60 * 1000;

/**
 * Absolute dead-man factor. A live runner heartbeats every ~60s (LOCK_HEARTBEAT_MS),
 * so silence beyond DEAD_MAN_FACTOR×phaseTimeout means the runner is gone, not slow.
 * Lock-independent backstop so a killed-and-lock-cleaned run never projects as RUNNING.
 */
export const DEAD_MAN_FACTOR = 1.5;
export const SNAPSHOT_THROTTLE_MS = 4_000;

export type ProgressRunStatus =
  | 'PENDING'
  | 'RUNNING'
  | 'STALLED'
  | 'WAITING_EXTERNAL'
  | 'CHAIN_SLICE_COMPLETED'
  | 'AWAITING_HUMAN_REVIEW'
  | 'DEFERRED_CAPABILITY_MISSING'
  | 'COMPLETED' // legacy 事件读取兼容（旧 run）；新 run 写 CHAIN_SLICE_COMPLETED
  | 'DEFERRED'
  | 'PARTIAL'
  | 'HALTED'
  | 'INTERRUPTED'
  | 'UNKNOWN';

export type ProgressPhaseStatus =
  | 'NOT_STARTED'
  | 'PROMPT_READY'
  | 'AGENT_RUNNING'
  | 'AGENT_DONE'
  | 'HARNESS_RUNNING'
  | 'PASSED'
  | 'DEFERRED'
  | 'FAILED'
  | 'RETRYING'
  | 'HALTED';

export type LivenessState =
  | 'ACTIVE'
  | 'QUIET'
  | 'ATTENTION'
  | 'SUSPECTED_STALL'
  | 'STALLED'
  | 'ORPHAN_SUSPECTED'
  | 'DONE';

export type PercentKind = 'estimated' | 'indeterminate';

export interface GoalProgressSnapshot {
  schema_version: string;
  run_id: string;
  feature: string;
  status: ProgressRunStatus;
  status_reason: string | null;
  /**
   * plan d6b1a8e3 t5⓪-b：**裁决轴**投影（与 `status` 的 liveness 轴正交，刻意不合并——
   * 合并成一个大枚举会得到两轴笛卡尔积状态机）。由单一 run-state reducer 折叠事件里
   * 已落盘的 `run_disposition` 得出，**不读 halt_reason 自行判类**。
   * monitor / supervisor 只消费本字段，不再各自从事件类型推导。
   */
  run_disposition: Disposition;
  run_wait_kind?: WaitKind;
  recovery?: RecoveryDiagnostic;
  generated_at: string;
  source: {
    events_path: string;
    events_count: number;
    last_event_at: string | null;
    last_event_type: string | null;
  };
  chain: {
    phases: FeaturePhase[];
    current_phase: FeaturePhase | null;
    current_index: number;
    total: number;
    estimated_percent: number | null;
    percent_kind: PercentKind;
  };
  phase: {
    name: FeaturePhase | null;
    status: ProgressPhaseStatus;
    attempt: number;
    started_at: string | null;
    elapsed_ms: number | null;
    substep: 'agent_invoke' | 'harness' | 'prompt' | 'verdict' | null;
    recovered?: boolean;
  };
  liveness: {
    state: LivenessState;
    last_activity_at: string | null;
    seconds_since_activity: number | null;
    /**
     * plan e6b3f8d2 t4：**工作面**停滞时长（now − agent-output.log mtime），毫秒。
     * 刻意与 `seconds_since_activity` 分立——后者是**控制面**口径，含 runner 自写
     * heartbeat，agent 一字不吐它也恒新鲜（立项事故：i3 输出 65 分钟零变化，
     * 活性却一路 ACTIVE）。仅在“未闭合 invoke + 输出未变 + streaming”三合取成立时
     * 有值；其余为 null，避免把 buffered/unknown/已闭合 invoke 误报成输出停滞。
     */
    agent_output_stalled_ms: number | null;
    signals: {
      feature_lock_heartbeat: 'fresh' | 'stale' | 'missing';
      runner_lock: 'present' | 'missing';
      agent_output_log: 'updated' | 'unchanged' | 'missing';
      child_process: 'unknown' | 'alive' | 'dead';
      lingering_pipe: boolean;
    };
  };
  invocation?: { label: string | null; invoke_id: string | null; started_at: string | null; ended_at: string | null };
  current_disposition?: CurrentDisposition;
  activity?: { calls: number; active_ms: number };
  /** Historical limits are read-only; new runs do not produce this field. */
  budget?: {
    turns_used: number;
    turns_limit: number;
    wall_elapsed_ms: number;
    wall_limit_ms: number;
    phase_timeout_ms: number;
  };
  artifacts: {
    agent_output_log: string | null;
    summary_path: string | null;
    goal_report_path: string | null;
    progress_path: string | null;
  };
  recent_events: Array<{ ts: string; type: string; phase?: string }>;
  next_action: string;
  /**
   * plan c6a9e4d2 t3：guardian 接管**只读投影**——报告**全部**未闭合 invoke 的绑定
   * guardian 及各自存活性（P0-1 review：只聚合最后一个会漏报更早孤儿）。goal-status/
   * monitor 只读消费它（识别绑定/存活性），**绝不据其回收**；回收只发生在 goal-runner
   * resume 对账 / goal-supervise 的受控 force 决策里。
   * alive=null 表示无法探测（非 win32 / 探针不可用）。
   */
  guardian?: {
    unclosed_bounds: number;
    any_alive: boolean | null;
    bounds: Array<{
      pid: number;
      token: string;
      invoke_id: string;
      phase: string;
      alive: boolean | null;
    }>;
  };
  phases_summary: Array<{
    phase: FeaturePhase;
    status: ProgressPhaseStatus;
    attempts: number;
    duration_ms: number | null;
    evidence: string | null;
  }>;
}

export interface ProjectProgressInput {
  /** undefined refreshes acceptance; null projects progress before any acceptance observation. */
  currentDisposition?: CurrentDisposition | null;
  frameworkRoot?: string;
  projectRoot: string;
  manifest: GoalManifest;
  events: GoalRunEvent[];
  workflow: WorkflowSpec;
  featureLock?: LockRecord | null;
  runnerLock?: LockRecord | null;
  nowMs?: number;
  /** When projecting for goal-status with live lock probe. */
  liveProbe?: boolean;
  /**
   * e9d4b7a3 t4（二轮 review P1）：预算 lineage 折叠所需的 featuresDir，**必传**——
   * 不接受反向推导（旧实现从 report_dir 反推会多带 feature 段，in-session 路径
   * 折叠错到 `.../feat-a/feat-a/goal-runs`；真实来源是 cfg.paths.features_dir）。
   */
  featuresDir: string;
}

interface PhaseSpan {
  phase: FeaturePhase;
  attempt: number;
  started_at: string | null;
  ended_at: string | null;
  status: ProgressPhaseStatus;
  substep: GoalProgressSnapshot['phase']['substep'];
  recovered: boolean;
  ended: boolean;
  deferred: boolean;
  halted: boolean;
  invocation?: InvocationView;
}

interface InvocationView {
  start: GoalRunEvent;
  phase: string | undefined;
  end?: GoalRunEvent;
  handoff?: GoalRunEvent;
  boundAtMs?: number;
}

/** Read-only pairing; anonymous historical ends still close the most recent start. */
function buildInvocationViews(events: GoalRunEvent[], chain?: FeaturePhase[]): InvocationView[] {
  const views: InvocationView[] = [];
  let open: InvocationView | null = null;
  const reset = (phases?: string[]): void => {
    for (let i = views.length - 1; i >= 0; i--) {
      if (!phases || phases.includes(views[i].phase ?? '')) views.splice(i, 1);
    }
    if (open && !views.includes(open)) open = null;
  };
  for (let idx = 0; idx < events.length; idx++) {
    const event = events[idx];
    if (event.type === 'resume') {
      reset();
    } else if (event.type === 'phase_backtrack_requested' || event.type === 'phase_invalidated') {
      const backtrack = event as { from_phase?: string; invalidated_phases?: string[] };
      reset([...(backtrack.invalidated_phases ?? []), backtrack.from_phase ?? event.phase ?? '']);
    } else if (event.type === 'agent_invoke_start') {
      const owner = (event as { chain_phase?: string }).chain_phase;
      const view: InvocationView = { start: event,
        phase: owner && (!chain || chain.includes(owner)) ? owner : event.phase };
      views.push(view);
      open = view;
    } else if (event.type === 'phase_start' && event.handoff_request) {
      if (open && event.invoke_id && open.start.invoke_id === event.invoke_id) {
        open.handoff = event;
        delete open.boundAtMs;
      }
    } else if (open?.handoff && event.invoke_id && open.start.invoke_id === event.invoke_id) {
      const { handoff } = open;
      const pid = (event as { pid?: unknown }).pid;
      if (event.type === 'agent_process_bound' && event.phase === handoff.phase
        && typeof pid === 'number' && Number.isInteger(pid) && pid > 0
        && typeof handoff.owner_id === 'string' && handoff.owner_id === event.owner_id
        && Number.isInteger(handoff.owner_epoch) && handoff.owner_epoch === event.owner_epoch
        && Number.isFinite(Date.parse(event.ts ?? ''))) open.boundAtMs = Date.parse(event.ts!);
      if (event.type === 'agent_process_settled') delete open.boundAtMs;
    }
    if (event.type === 'agent_invoke_end' || event.type === 'agent_invoke_recovered') {
      if (open && !(open.start.invoke_id && event.invoke_id && open.start.invoke_id !== event.invoke_id)) {
        open.end = event;
        open = null;
      }
    } else if (event.type === 'phase_verdict' && event.recovered === true) {
      if (open) open.end = event;
      open = null;
    }
  }
  return views;
}

const TERMINAL_RUN_STATUSES = new Set<ProgressRunStatus>([
  'CHAIN_SLICE_COMPLETED',
  'AWAITING_HUMAN_REVIEW',
  'DEFERRED_CAPABILITY_MISSING',
  'COMPLETED', // legacy
  'DEFERRED',
  'PARTIAL',
  'HALTED',
  'INTERRUPTED',
]);

function relPath(projectRoot: string, abs: string): string {
  return path.relative(projectRoot, abs).replace(/\\/g, '/');
}

export function resolveChainFromEvents(
  events: GoalRunEvent[],
  fallbackChain: FeaturePhase[],
  allowedPhases: readonly string[] = LEGACY_FEATURE_PHASE_ORDER,
): FeaturePhase[] {
  for (const e of events) {
    if (e.type === 'run_start' && Array.isArray((e as { chain?: unknown }).chain)) {
      const raw = (e as { chain: string[] }).chain;
      const filtered = raw
        .map((p) => normalizePhaseId(p, p))
        .filter((p): p is FeaturePhase => allowedPhases.includes(p));
      if (filtered.length > 0) return filtered;
    }
  }
  return fallbackChain;
}

function countPhaseAttempts(events: GoalRunEvent[], phase: FeaturePhase): number {
  let n = 0;
  for (const e of events) {
    if (e.type === 'agent_invoke_start' && e.phase === phase) n++;
  }
  return Math.max(n, 1);
}

function buildPhaseSpans(events: GoalRunEvent[], chain: FeaturePhase[], invocations: InvocationView[]): PhaseSpan[] {
  const invocationByEvent = new Map<GoalRunEvent, InvocationView>();
  for (const view of invocations) {
    invocationByEvent.set(view.start, view);
    if (view.end) invocationByEvent.set(view.end, view);
  }
  const spans: PhaseSpan[] = chain.map((phase) => ({
    phase,
    attempt: 0,
    started_at: null,
    ended_at: null,
    status: 'NOT_STARTED' as ProgressPhaseStatus,
    substep: null,
    recovered: false,
    ended: false,
    deferred: false,
    halted: false,
  }));

  const spanByPhase = new Map(chain.map((p, i) => [p, i]));
  const resetSpan = (j: number): void => {
    spans[j] = {
      phase: chain[j],
      attempt: 0,
      started_at: null,
      ended_at: null,
      status: 'NOT_STARTED',
      substep: null,
      recovered: false,
      ended: false,
      deferred: false,
      halted: false,
    };
  };

  for (let i = 0; i < events.length; i++) {
    const e = events[i];

    if (e.type === 'resume') {
      const startIndex = Math.max(0, Math.min(e.start_index ?? 0, spans.length));
      for (let j = startIndex; j < spans.length; j++) resetSpan(j);
      continue;
    }
    // plan c4e7a9b2 §3.5：回退失效的阶段与来源阶段重置（同 resume）——否则 `ended` 锁存让重跑的
    // phase_start 被挡、当前阶段停在来源阶段。
    if (e.type === 'phase_backtrack_requested' || e.type === 'phase_invalidated') {
      const b = e as { from_phase?: string; invalidated_phases?: string[] };
      for (const p of [...(b.invalidated_phases ?? []), b.from_phase ?? e.phase]) {
        const j = spanByPhase.get(p as FeaturePhase);
        if (j !== undefined) resetSpan(j);
      }
      continue;
    }

    const invocation = invocationByEvent.get(e);
    const phase = (invocation?.phase ?? e.phase) as FeaturePhase | undefined;
    if (!phase || !spanByPhase.has(phase)) continue;
    const idx = spanByPhase.get(phase)!;
    const span = spans[idx];

    if (e.type === 'phase_start' && e.driver !== 'session') {
      const original = phaseInvocationStart(events.slice(0, i + 1), phase);
      const handoff = original?.invoke_id && events.some(event => event.type === 'phase_start' && event.handoff_request && event.invoke_id === original.invoke_id);
      span.started_at = (handoff ? original?.ts : e.ts) ?? span.started_at;
      span.attempt = (e as { attempt?: number }).attempt ?? countPhaseAttempts(events, phase);
      if (!span.ended) span.status = 'PROMPT_READY';
    }
    if (e.type === 'prompt_written' && !span.ended) {
      span.status = 'PROMPT_READY';
      span.substep = 'prompt';
    }
    if (e.type === 'agent_invoke_start' && invocation && !span.ended && (e.phase === phase || span.started_at !== null)) {
      if (e.phase === phase) {
        span.attempt = countPhaseAttempts(events.slice(0, i + 1), phase);
        span.started_at = invocation.handoff ? e.ts ?? span.started_at : span.started_at ?? e.ts ?? null;
      }
      span.invocation = invocation;
      span.status = 'AGENT_RUNNING';
      span.substep = 'agent_invoke';
    }
    if (e.type === 'agent_invoke_end' && invocation && span.invocation === invocation && !span.ended) {
      span.status = 'AGENT_DONE';
      span.substep = 'agent_invoke';
    }
    if (e.type === 'harness_start' && !span.ended) {
      span.status = 'HARNESS_RUNNING';
      span.substep = 'harness';
    }
    if (e.type === 'harness_end' && !span.ended) {
      span.substep = 'harness';
    }
    if (e.type === 'phase_verdict') {
      span.recovered = e.recovered === true;
      if (
        e.action === 'advance' ||
        e.action === 'defer_external_and_continue_if_allowed' ||
        e.action === 'defer_external_and_halt'
      ) {
        span.ended = true;
        span.ended_at = e.ts ?? span.ended_at;
        if (e.action === 'advance') {
          span.status = 'PASSED';
        } else {
          span.status = 'DEFERRED';
          span.deferred = true;
        }
        span.substep = 'verdict';
      } else if (e.action === 'retry') {
        span.status = 'RETRYING';
        span.substep = null;
      } else if (e.action === 'halt') {
        span.ended = true;
        span.ended_at = e.ts ?? span.ended_at;
        span.status = 'HALTED';
        span.halted = true;
        span.substep = 'verdict';
      } else if (e.verdict === 'FAIL') {
        span.status = 'FAILED';
      }
    }
    if (e.type === 'agent_invoke_recovered') {
      span.recovered = true;
    }
    // plan e7c2a4d8 T4a（codex 二轮 P1-4）：phase_halt 覆盖同 phase 在先的
    // provisional verdict——「harness PASS → runner 拦截 halt」时面板不得撕裂成
    // 「ut PASSED · 当前 testing · run HALTED」；current phase 固定为 halt 发生 phase。
    if (e.type === 'phase_halt') {
      span.ended = true;
      span.ended_at = e.ts ?? span.ended_at;
      span.status = 'HALTED';
      span.halted = true;
      span.deferred = false;
      span.substep = 'verdict';
    }
  }

  // Mark prior phases as PASSED when later phases started
  let lastActive = -1;
  for (let i = 0; i < spans.length; i++) {
    if (spans[i].started_at || spans[i].ended || spans[i].status !== 'NOT_STARTED') {
      lastActive = i;
    }
  }
  for (let i = 0; i < lastActive; i++) {
    if (!spans[i].ended && spans[i].status !== 'HALTED') {
      spans[i].ended = true;
      spans[i].ended_at = spans[i].ended_at ?? spans[i + 1]?.started_at ?? null;
      spans[i].status = spans[i].deferred ? 'DEFERRED' : 'PASSED';
    }
  }

  const effectiveRunEnd = resolveEffectiveRunEnd(events);
  if (effectiveRunEnd?.ts) {
    for (const span of spans) {
      if (span.ended && !span.ended_at) span.ended_at = effectiveRunEnd.ts;
    }
  }

  return spans;
}

function findCurrentSpan(spans: PhaseSpan[]): PhaseSpan | null {
  // plan e7c2a4d8 T4a：HALTED 优先——current phase 固定为 halt 发生 phase（面板不得
  // 显示「ut PASSED · 当前 testing · run HALTED」撕裂；后续 span 未真正开跑）。
  for (const s of spans) {
    if (s.halted) return s;
  }
  for (const s of spans) {
    if (!s.ended && s.status !== 'NOT_STARTED') return s;
  }
  for (const s of spans) {
    if (!s.ended) return s;
  }
  return spans.length > 0 ? spans[spans.length - 1] : null;
}

function getAgentOutputStat(
  projectRoot: string,
  reportDir: string,
  phase: FeaturePhase | null,
  invocation?: InvocationView | null,
): { mtimeMs: number | null; bytes: number; rel: string | null } {
  if (!invocation && !phase) {
    return { mtimeMs: null, bytes: 0, rel: null };
  }
  if (invocation?.handoff) {
    const reference = invocation.handoff.handoff_request;
    const boundAtMs = invocation.boundAtMs;
    if (!reference || boundAtMs === undefined || invocation.end) return { mtimeMs: null, bytes: 0, rel: null };
    const runDir = path.resolve(projectRoot, reportDir);
    const signed = path.resolve(runDir, reference.path);
    const directory = path.dirname(signed);
    if (!directory.startsWith(runDir + path.sep)) return { mtimeMs: null, bytes: 0, rel: null };
    const streams = ['agent-events.jsonl', 'agent-output.log', 'agent-stderr.log'].flatMap(name => {
      const file = path.join(directory, name);
      try {
        const stat = fs.lstatSync(file);
        return stat.isFile() && stat.size > 0 && stat.mtimeMs >= boundAtMs
          ? [{ rel: relPath(projectRoot, file), mtimeMs: stat.mtimeMs, bytes: stat.size }] : [];
      } catch { return []; }
    });
    return streams.sort((left, right) => right.mtimeMs - left.mtimeMs || right.bytes - left.bytes)[0]
      ?? { mtimeMs: null, bytes: 0, rel: null };
  }
  if (invocation?.start.command === 'phase_execute_request') return { mtimeMs: null, bytes: 0, rel: null };
  const label = invocation?.start.phase ?? phase;
  if (!label) return { mtimeMs: null, bytes: 0, rel: null };
  const outOfChain = invocation && (invocation.phase !== label || typeof (invocation.start as { chain_phase?: unknown }).chain_phase === 'string');
  if (outOfChain && !invocation.start.invoke_id) return { mtimeMs: null, bytes: 0, rel: null };
  const abs = invocationOutputLogPath(path.resolve(projectRoot, reportDir), label, invocation?.start.invoke_id);
  if (!fs.existsSync(abs)) return { mtimeMs: null, bytes: 0, rel: null };
  const st = fs.statSync(abs);
  return { mtimeMs: st.mtimeMs, bytes: st.size, rel: relPath(projectRoot, abs) };
}

function resolvePhaseEvidence(
  projectRoot: string,
  reportDir: string,
  phase: FeaturePhase,
  span: PhaseSpan,
): string | null {
  const agentLog = getAgentOutputStat(projectRoot, reportDir, phase, span.invocation).rel;
  const harnessSummary = path.join(projectRoot, reportDir, 'phases', phase, 'harness', 'summary.json');
  if (
    span.substep === 'agent_invoke' ||
    span.status === 'AGENT_RUNNING' ||
    span.status === 'AGENT_DONE'
  ) {
    const reference = span.invocation?.end?.handoff_report ?? span.invocation?.handoff?.handoff_request;
    if (reference) return relPath(projectRoot, path.join(projectRoot, reportDir, reference.path));
    return agentLog;
  }
  if (fs.existsSync(harnessSummary)) return relPath(projectRoot, harnessSummary);
  return agentLog;
}

function buildPhasesSummary(
  projectRoot: string,
  reportDir: string,
  spans: PhaseSpan[],
  nowMs: number,
): GoalProgressSnapshot['phases_summary'] {
  return spans.map((s) => {
    const startedMs = s.started_at != null ? new Date(s.started_at).getTime() : NaN;
    const endedMs = s.ended_at != null ? new Date(s.ended_at).getTime() : NaN;
    const duration = !Number.isNaN(startedMs)
      ? (s.ended && !Number.isNaN(endedMs) ? endedMs : nowMs) - startedMs
      : null;
    return {
      phase: s.phase,
      status: s.status,
      attempts: s.attempt,
      duration_ms: duration != null && !Number.isNaN(duration) ? duration : null,
      evidence: resolvePhaseEvidence(projectRoot, reportDir, s.phase, s),
    };
  });
}

function findUnclosedInvoke(
  events: GoalRunEvent[],
): InvocationView | null {
  const views = buildInvocationViews(events);
  const latest = views[views.length - 1];
  return latest && !latest.end ? latest : null;
}

/**
 * A `harness_start` with no matching `harness_end`/`phase_verdict` after it: the
 * orchestrator died mid-verification. `findUnclosedInvoke` cannot see this because the
 * `agent_invoke` was already closed (the 2026-06-25 incident signature).
 */
function findUnclosedHarness(
  events: GoalRunEvent[],
): { event: GoalRunEvent; idx: number } | null {
  let open: { event: GoalRunEvent; idx: number } | null = null;
  for (let i = 0; i < events.length; i++) {
    const e = events[i];
    if (e.type === 'harness_start') {
      open = { event: e, idx: i };
    }
    // harness_end closes it; phase_verdict implies the harness completed and was judged;
    // resume supersedes a dangling start from a prior crash.
    if (e.type === 'harness_end' || e.type === 'phase_verdict' || e.type === 'resume') {
      open = null;
    }
  }
  return open;
}

function resolveLockHeartbeatSignal(
  record: LockRecord | null | undefined,
  nowMs: number,
): 'fresh' | 'stale' | 'missing' {
  if (!record) return 'missing';
  const updated = new Date(record.updated_at).getTime();
  if (Number.isNaN(updated)) return 'stale';
  return nowMs - updated <= LOCK_HEARTBEAT_MS * 2 ? 'fresh' : 'stale';
}

export interface LivenessInput {
  events: GoalRunEvent[];
  featureLock: LockRecord | null | undefined;
  runnerLock: LockRecord | null | undefined;
  agentOutputMtimeMs: number | null;
  phaseTimeoutMs: number;
  runEnded: boolean;
  terminalStatus: ProgressRunStatus | null;
  nowMs: number;
  liveProbe: boolean;
  lastLingeringPipe: boolean;
  invocation?: InvocationView | null;
}

/**
 * plan e6b3f8d2 t4：**本 run events** 里 `adapter_probe` 声明的输出交付方式。
 * 刻意读事件而不是现行 `adapter.yaml`——历史 run 不得被今天的声明重新解释
 *（一个 run 的活性判据只能用它自己当时落盘的事实）。缺失即 unknown。
 */
export function resolveRunOutputDelivery(events: GoalRunEvent[]): 'streaming' | 'buffered' | 'unknown' {
  for (let i = events.length - 1; i >= 0; i--) {
    const e = events[i];
    if (e.type !== 'adapter_probe') continue;
    const v = e.output_delivery;
    return v === 'streaming' || v === 'buffered' ? v : 'unknown';
  }
  return 'unknown';
}

export function computeLiveness(input: LivenessInput): GoalProgressSnapshot['liveness'] {
  const { events, featureLock, nowMs, runEnded, terminalStatus } = input;

  if (runEnded || (terminalStatus && TERMINAL_RUN_STATUSES.has(terminalStatus))) {
    return {
      state: 'DONE',
      last_activity_at: events.length > 0 ? (events[events.length - 1].ts ?? null) : null,
      seconds_since_activity: 0,
      agent_output_stalled_ms: null,
      signals: {
        feature_lock_heartbeat: 'missing',
        runner_lock: 'missing',
        agent_output_log: 'missing',
        child_process: 'unknown',
        lingering_pipe: false,
      },
    };
  }

  const activityTypes = new Set([
    'heartbeat',
    'agent_invoke_start',
    'agent_invoke_end',
    'agent_process_bound',
    'agent_process_settled',
    'harness_start',
    'harness_end',
    'phase_verdict',
    'phase_start',
    'prompt_written',
    'run_start',
    'resume',
  ]);

  let lastActivityMs: number | null = null;
  for (let i = events.length - 1; i >= 0; i--) {
    const e = events[i];
    if (e.type && activityTypes.has(e.type) && e.ts) {
      const t = new Date(e.ts).getTime();
      if (!Number.isNaN(t)) {
        lastActivityMs = t;
        break;
      }
    }
  }
  if (input.agentOutputMtimeMs != null) {
    lastActivityMs = Math.max(lastActivityMs ?? 0, input.agentOutputMtimeMs);
  }

  const secondsSince =
    lastActivityMs != null ? Math.round((nowMs - lastActivityMs) / 1000) : null;

  const lockHeartbeat = resolveLockHeartbeatSignal(featureLock, nowMs);
  const runnerPresent = input.runnerLock ? 'present' : 'missing';

  let childProcess: 'unknown' | 'alive' | 'dead' = 'unknown';
  let orphanSuspected = false;
  let runnerUnresponsive = false;

  if (featureLock && input.liveProbe) {
    const sameHost = featureLock.hostname === os.hostname();
    if (sameHost) {
      const alive = isPidAlive(featureLock.pid);
      childProcess = alive ? 'alive' : 'dead';
      if (isLockStale(featureLock, STALE_LOCK_MS, nowMs)) {
        if (!alive) orphanSuspected = true;
        else runnerUnresponsive = true;
      }
    } else if (isLockStale(featureLock, STALE_LOCK_MS, nowMs)) {
      childProcess = 'unknown';
    }
  }

  const unclosed = input.invocation === undefined ? findUnclosedInvoke(events)
    : input.invocation && !input.invocation.end ? input.invocation : null;
  let hardStall = false;
  if (unclosed && unclosed.start.ts) {
    const startMs = new Date(unclosed.start.ts).getTime();
    if (!Number.isNaN(startMs) && nowMs - startMs > input.phaseTimeoutMs) {
      hardStall = true;
    }
  }

  // timed_out / silent_killed on closed invoke — before phase_verdict, unclosed is null.
  const closedAuxiliary = input.invocation?.end && input.invocation.start.phase !== input.invocation.phase;
  for (let i = events.length - 1; i >= 0; i--) {
    const e = events[i];
    if (e.type !== 'agent_invoke_end') continue;
    // 活跃辅助调用仍读自身；闭合后恢复所属正式阶段尚未被 verdict 消费的失败信号。
    if (input.invocation !== undefined && e !== input.invocation?.end
      && (!closedAuxiliary || e.phase !== input.invocation?.phase)) continue;
    // plan 9c3d7e1a §5.5：链外设计修复调用（带用途标识）没有阶段 verdict 跟在后面，不按阶段调用判停滞。
    if (typeof (e as { purpose?: unknown }).purpose === 'string') continue;
    if (!e.timed_out && !e.silent_killed) break;
    const phase = e.phase;
    const verdictAfter = events
      .slice(i + 1)
      .some((ev) => ev.type === 'phase_verdict' && ev.phase === phase);
    if (!verdictAfter) hardStall = true;
    break;
  }

  // harness_start with no harness_end/phase_verdict past the phase timeout → orchestrator
  // died mid-verification (incident: agent_invoke already closed, so findUnclosedInvoke
  // misses it; the dangling harness_start is the only stall signal).
  const unclosedHarness = findUnclosedHarness(events);
  if (unclosedHarness?.event.ts) {
    const hsMs = new Date(unclosedHarness.event.ts).getTime();
    if (!Number.isNaN(hsMs) && nowMs - hsMs > input.phaseTimeoutMs) {
      hardStall = true;
    }
  }

  // Absolute dead-man (lock-independent backstop). A live runner heartbeats ~every 60s, so
  // silence beyond DEAD_MAN_FACTOR×phaseTimeout means the runner is gone — never a slow
  // phase. Guarantees a killed-and-lock-cleaned run cannot project as RUNNING.
  if (secondsSince != null && secondsSince * 1000 > input.phaseTimeoutMs * DEAD_MAN_FACTOR) {
    hardStall = true;
  }

  const outputSignal =
    input.agentOutputMtimeMs == null
      ? 'missing'
      : secondsSince != null && nowMs - input.agentOutputMtimeMs > SOFT_STALL_MS
        ? 'unchanged'
        : 'updated';

  let state: LivenessState = 'ACTIVE';
  if (orphanSuspected) {
    state = 'ORPHAN_SUSPECTED';
  } else if (hardStall || runnerUnresponsive) {
    state = 'STALLED';
  } else if (secondsSince != null && secondsSince * 1000 >= SOFT_STALL_MS) {
    state = lockHeartbeat === 'fresh' ? 'SUSPECTED_STALL' : 'ATTENTION';
  } else if (secondsSince != null && secondsSince * 1000 >= SOFT_STALL_MS / 2) {
    state = 'QUIET';
  }

  // plan e6b3f8d2 t4：**工作面与控制面分离**。控制面（runner heartbeat）恒新鲜会把
  // 「agent 一字不吐」盖成 ACTIVE（立项事故：i3 输出停滞 65 分钟仍报 ACTIVE）。
  // 判据三合取，缺一不降：
  //   ① 存在未闭合 invoke（确实有个 agent 正在跑）；
  //   ② 工作面信号 outputSignal='unchanged'（agent-output.log 超软阈未变）；
  //   ③ 本 run 事件声明 output_delivery='streaming'——**只有流式交付**才能从"日志不长"
  //      推出"agent 没吐字"；buffered/unknown 下日志本就可能整段憋着，据此降级即误报。
  // **只观测不干预**：降级到既有枚举 SUSPECTED_STALL，不触发 kill/恢复，不新增枚举或
  // 第二 reducer；且只从 ACTIVE/QUIET 抬（ORPHAN/STALLED/ATTENTION 是更强的控制面结论）。
  const outputDelivery = resolveRunOutputDelivery(events);
  const outputStallObserved =
    unclosed !== null &&
    outputSignal === 'unchanged' &&
    outputDelivery === 'streaming';
  const agentOutputStalledMs =
    outputStallObserved && input.agentOutputMtimeMs != null
      ? Math.max(0, nowMs - input.agentOutputMtimeMs)
      : null;
  if ((state === 'ACTIVE' || state === 'QUIET') && outputStallObserved) {
    state = 'SUSPECTED_STALL';
  }

  return {
    state,
    last_activity_at:
      lastActivityMs != null ? new Date(lastActivityMs).toISOString() : null,
    seconds_since_activity: secondsSince,
    agent_output_stalled_ms: agentOutputStalledMs,
    signals: {
      feature_lock_heartbeat: lockHeartbeat,
      runner_lock: runnerPresent,
      agent_output_log: outputSignal,
      child_process: childProcess,
      lingering_pipe: input.lastLingeringPipe,
    },
  };
}

export function mapGoalStatusToProgress(status: GoalRunStatus): ProgressRunStatus {
  return status;
}

export function projectGoalProgress(input: ProjectProgressInput): GoalProgressSnapshot {
  const nowMs = input.nowMs ?? Date.now();
  const { projectRoot, manifest, workflow } = input;
  const reportDir = manifest.report_dir;
  // 实施 round2 P1：普通 run 的投影单点走权威视图——legacy 混写文件里的 dry 段
  //（span/turn/run_start 基点/recent_events）不得进面板真值，修「面板显示旧 dry-run
  // PASSED」原始事故形态；.dry 视图（dry 自己的 progress）保留 raw 事件。
  const isDryView = isDryReportDir(reportDir);
  const partition = isDryView ? null : partitionExecutionSessions(input.events);
  const events = partition ? partition.authoritativeEvents : input.events;
  const eventsPath = relPath(projectRoot, path.join(projectRoot, reportDir, 'events.jsonl'));

  const progressTrack = resolveFeatureTrack(loadFeatureTrackDecl(projectRoot, manifest.feature, manifest.run_id));
  const fallbackChain = manifest.execution_scope?.phase_chain ?? manifest.phase_chain ?? resolveAutoChain(
    workflow,
    manifest.start_phase,
    manifest.end_phase,
    manifest.chain_override,
    progressTrack,
  );
  const allowedPhases = [
    ...new Set([...fallbackChain, ...workflowFeaturePhases(workflow, 'full')]),
  ];
  // D2: the effective scope is the current truth about which phases this run must run — the first
  // `run_start.chain` is the birth projection and must not override it (review M3). Resolved through
  // the same `applyScopeRevisions` every other consumer uses, not a second hand-rolled reader
  // (review 建议 2). A corrupt chain must not blank the progress panel: the runtime is the component
  // that fails on corruption, this one keeps rendering what the events do show.
  let revisedChain: FeaturePhase[] | undefined;
  try {
    if (manifest.execution_scope) {
      const birth = validateExecutionScope(manifest.execution_scope);
      applyScopeRevisions(birth, events, { projectRoot, feature: manifest.feature, runId: manifest.run_id });
      const effective = effectiveScopeView({ birth, events, workflow });
      if (effective !== manifest.execution_scope) {
        revisedChain = effective.phase_chain.map(p => normalizePhaseId(p, p)).filter((p): p is FeaturePhase => allowedPhases.includes(p));
      }
    }
  } catch { revisedChain = undefined; }
  // `!== undefined`, not `?.length`: a legally empty effective chain (everything already reused)
  // must stay empty rather than silently fall back to the birth projection.
  const chain = revisedChain !== undefined ? revisedChain : resolveChainFromEvents(events, fallbackChain, allowedPhases);

  const hasRunStart = events.some((e) => e.type === 'run_start');
  const lastRunEnd = resolveEffectiveRunEnd(events);

  const spanEvents = eventsWithScopeRevocations(manifest.execution_scope, events, {}, { projectRoot, feature: manifest.feature, runId: manifest.run_id });
  const invocations = buildInvocationViews(spanEvents, chain);
  const spans = buildPhaseSpans(spanEvents, chain, invocations);
  const currentSpan = findCurrentSpan(spans);
  const latestInvocation = invocations[invocations.length - 1];
  const invocation = latestInvocation && !latestInvocation.end ? latestInvocation : currentSpan?.invocation ?? null;
  const currentPhase = currentSpan?.phase ?? null;
  const currentIndex = currentPhase ? chain.indexOf(currentPhase) : 0;

  // Activity reads actual authoritative sessions and supersede history, without quota-cycle resets.
  let turnsUsed: number;
  let wallElapsed: number;
  if (!partition) {
    turnsUsed = countAgentInvokeStarts(events);
    wallElapsed = nowMs - resolveWallClockStartMs(events);
  } else {
    const featuresDir = input.featuresDir;
    const ancestors = readSupersededAncestorRuns({
      projectRoot,
      featuresDir,
      feature: input.manifest.feature,
      currentEvents: events,
    });
    const history = ancestors.flatMap(run => run.events).sort((a, b) => String(a.ts ?? '').localeCompare(String(b.ts ?? '')));
    const foldPartition = partitionExecutionSessions([...history, ...events], { liveTailMs: nowMs });
    turnsUsed = foldPartition.totalTurns;
    wallElapsed = foldPartition.priorActiveMs;
  }
  // Only a real invocation/tool grant may bound liveness; old manifest quotas never do.
  const activeHarness = findUnclosedHarness(events)?.event as (GoalRunEvent & { timeout_ms?: number }) | undefined;
  const grantedTimeout = activeHarness?.effective_timeout_ms ?? activeHarness?.timeout_ms ?? invocation?.start.effective_timeout_ms;
  const phaseTimeoutMs = typeof grantedTimeout === 'number' && Number.isFinite(grantedTimeout) && grantedTimeout > 0 ? grantedTimeout : Infinity;
  const currentDisposition = input.currentDisposition === undefined
    ? assessFeature(projectRoot, manifest.feature, { runId: manifest.run_id }).currentDisposition : input.currentDisposition;

  const outputStat = getAgentOutputStat(projectRoot, reportDir, currentPhase, invocation);

  const lastLingeringPipe = (invocation?.end as { lingering_pipe?: boolean } | undefined)?.lingering_pipe === true;

  const liveness = computeLiveness({
    events,
    featureLock: input.featureLock,
    runnerLock: input.runnerLock,
    agentOutputMtimeMs: outputStat.mtimeMs,
    phaseTimeoutMs,
    runEnded: Boolean(lastRunEnd),
    terminalStatus: lastRunEnd?.status as ProgressRunStatus | null,
    nowMs,
    liveProbe: input.liveProbe ?? false,
    lastLingeringPipe,
    invocation,
  });

  // d6 t5⓪-b：裁决轴由单一 reducer 给出（total function——空序列/仅 run_start 亦有值）。
  // 与下面的 liveness 轴各算各的，报告侧同时如实展示两轴。
  const runState = reduceRunState(events as unknown[]);


  let status: ProgressRunStatus = 'PENDING';
  let statusReason: string | null = null;

  if (!hasRunStart) {
    status = 'PENDING';
  } else if (lastRunEnd?.status) {
    status = lastRunEnd.status as ProgressRunStatus;
    const endReason = (lastRunEnd as { reason?: unknown }).reason;
    statusReason = typeof lastRunEnd.halt_reason === 'string' ? lastRunEnd.halt_reason : typeof endReason === 'string' ? endReason : null;
    if (currentDisposition && 'workUnitResults' in currentDisposition && !currentDisposition.completionEligible
      && ['COMPLETED', 'CHAIN_SLICE_COMPLETED'].includes(status)) {
      status = 'PARTIAL';
      statusReason = currentDisposition.reasons[0] ?? null;
    }
  } else if (liveness.state === 'ORPHAN_SUSPECTED') {
    status = 'UNKNOWN';
    statusReason = 'feature_lock_orphan_suspected';
  } else if (liveness.state === 'STALLED') {
    status = 'STALLED';
    statusReason = 'hard_stall_threshold';
  } else {
    const activityUnknown = !input.featureLock && !input.runnerLock
      && (liveness.seconds_since_activity ?? 0) * 1000 >= SOFT_STALL_MS;
    const hasDeferredUpstream = spans.some((s) => s.deferred);
    if (activityUnknown) {
      status = 'UNKNOWN'; statusReason = 'soft_quiet_window';
    } else if (hasDeferredUpstream) {
      status = 'WAITING_EXTERNAL';
      statusReason = 'upstream_deferred';
    } else {
      status = 'RUNNING';
    }
    if (
      !statusReason &&
      (liveness.state === 'SUSPECTED_STALL' || liveness.state === 'ATTENTION')
    ) {
      statusReason = 'soft_quiet_window';
    }
  }
  if (!statusReason && runState.recovery) statusReason = runState.recovery.reason;
  const conditionWait = [...events].reverse().find(e => ['condition_wait_started', 'condition_wait_ready', 'condition_wait_timeout', 'phase_halt', 'run_start', 'run_end'].includes(e.type ?? ''));
  if (liveness.state !== 'ORPHAN_SUSPECTED' && conditionWait?.type === 'condition_wait_started') {
    const reason = (conditionWait as { reason?: unknown }).reason;
    if (typeof reason === 'string') statusReason = reason;
  }

  const percent = currentDisposition?.completionEligible ? 100 : null;
  const kind: PercentKind = currentDisposition?.completionEligible ? 'estimated' : 'indeterminate';

  const lastEvent = events.length > 0 ? events[events.length - 1] : null;
  const recentEvents = events.slice(-5).map((e) => ({
    ts: e.ts ?? '',
    type: e.type ?? '',
    phase: e.phase,
  }));

  const goalReportRel = path.join(reportDir, 'goal-report.json').replace(/\\/g, '/');
  // A terminal run_end only implies a goal-report.json on the *normal* completion path.
  // An INTERRUPTED / abnormal exit writes no report — never point the user at a missing file.
  const goalReportExists = fs.existsSync(path.join(projectRoot, reportDir, 'goal-report.json'));

  // plan d6b1a8e3 t5①（codex 订正）：**next_action 是控制语义，必须由统一投影决定**。
  // 此前 runState 只被复制进快照字段、nextAction 仍按 run_end/substep 独立推导——
  // 那样 reducer 只是展示字段而不是控制真值：WAITING(human) 与 WAITING(external)
  // 没有不同动作、RECOVERY_PENDING 不显示恢复中、TERMINAL 还在劝人 resume。
  // liveness 轴保持正交：它只影响下面的等待细分，不覆盖四态给出的控制结论。
  let nextAction = 'wait';
  if (status === 'PENDING') nextAction = 'await_run_start';
  else if (runState.run_disposition === 'TERMINAL') {
    nextAction = goalReportExists ? 'read_goal_report' : 'inspect_events_terminal';
  } else if (runState.run_disposition === 'RECOVERY_PENDING') {
    nextAction = 'wait_for_framework_recovery';
  } else if (runState.run_disposition === 'WAITING') {
    nextAction = runState.run_wait_kind === 'external'
      ? 'await_external_condition'
      : 'await_human_action';
  } else if (lastRunEnd) nextAction = goalReportExists ? 'read_goal_report' : 'inspect_events_or_resume';
  else if (invocation && !invocation.end) nextAction = 'wait_for_agent_invoke_end';
  else if (currentSpan?.substep === 'harness') nextAction = 'wait_for_harness_end';
  else if (currentSpan?.status === 'RETRYING') nextAction = 'wait_for_retry';
  else nextAction = currentDisposition?.completionEligible ? 'await_completion_publication' : 'continue_work_unit';
  const progressRel = path.join(reportDir, 'progress.json').replace(/\\/g, '/');

  const phaseStartedAt = currentSpan?.started_at ?? null;
  const phaseElapsed =
    phaseStartedAt != null
      ? nowMs - new Date(phaseStartedAt).getTime()
      : null;

  return {
    schema_version: PROGRESS_SCHEMA_VERSION,
    run_id: manifest.run_id,
    feature: manifest.feature,
    status,
    status_reason: statusReason,
    // 裁决轴（正交于上面的 liveness 轴）——supervisor 按 beacon × run_disposition 决策
    run_disposition: runState.run_disposition,
    ...(runState.run_wait_kind ? { run_wait_kind: runState.run_wait_kind } : {}),

    generated_at: new Date(nowMs).toISOString(),
    source: {
      events_path: eventsPath,
      events_count: events.length,
      last_event_at: lastEvent?.ts ?? null,
      last_event_type: lastEvent?.type ?? null,
    },
    chain: {
      phases: chain,
      current_phase: currentPhase,
      current_index: currentIndex >= 0 ? currentIndex : 0,
      total: chain.length,
      estimated_percent: percent,
      percent_kind: kind,
    },
    phase: {
      name: currentPhase,
      status: currentSpan?.status ?? 'NOT_STARTED',
      attempt: currentSpan?.attempt ?? 0,
      started_at: phaseStartedAt,
      elapsed_ms: phaseElapsed != null && !Number.isNaN(phaseElapsed) ? phaseElapsed : null,
      substep: currentSpan?.substep ?? null,
      recovered: currentSpan?.recovered,
    },
    liveness,
    ...(invocation ? { invocation: { label: invocation.start.phase ?? null, invoke_id: invocation.start.invoke_id ?? null,
      started_at: invocation.start.ts ?? null, ended_at: invocation.end?.ts ?? null } } : {}),
    ...(runState.recovery && currentDisposition && (currentDisposition.completionBlocking.some(problem => problem.id === runState.recovery!.reason)
      || currentDisposition.completionBlocking.some(problem => problem.phase === '*' && problem.owner === 'framework' && problem.id === 'required_check_conclusion'))
      ? { recovery: runState.recovery } : {}),
    ...(currentDisposition ? { current_disposition: currentDisposition } : {}),
    activity: { calls: turnsUsed, active_ms: wallElapsed },
    ...(manifest.budget ? { budget: {
      turns_used: turnsUsed, turns_limit: manifest.budget.max_total_turns,
      wall_elapsed_ms: wallElapsed, wall_limit_ms: manifest.budget.wall_clock_minutes * 60_000,
      phase_timeout_ms: typeof grantedTimeout === 'number' ? grantedTimeout : 0,
    } } : {}),
    artifacts: {
      agent_output_log: outputStat.rel,
      summary_path: null,
      goal_report_path: goalReportExists ? goalReportRel : null,
      progress_path: progressRel,
    },
    recent_events: recentEvents,
    next_action: nextAction,
    phases_summary: buildPhasesSummary(projectRoot, reportDir, spans, nowMs),
  };
}

/** goal-status 真源：实时重算 liveness + 新鲜度降级。 */
export function buildLiveGoalStatusSnapshot(opts: {
  projectRoot: string;
  manifest: GoalManifest;
  workflow: WorkflowSpec;
  /** e9d4b7a3 t4：必传（cfg.paths.features_dir 派生）——折叠 lineage 与锁路径共用 */
  featuresDir: string;
  feature: string;
  runId: string;
  tailN?: number;
  nowMs?: number;
  /** A reader following a specific run may supply its already-bound current lock. */
  featureLock?: LockRecord | null;
}): GoalProgressSnapshot {
  const eventsPath = path.join(opts.projectRoot, opts.manifest.report_dir, 'events.jsonl');
  const events = loadEventsJsonl(eventsPath);
  const featureLock = opts.featureLock === undefined ? readLockRecord(
    resolveFeatureLockPath(opts.projectRoot, opts.featuresDir, opts.feature),
  ) : opts.featureLock;
  const runnerLock = readLockRecord(
    resolveRunnerLockPath(opts.projectRoot, opts.featuresDir, opts.feature, opts.runId, opts.manifest.report_dir),
  );
  const nowMs = opts.nowMs ?? Date.now();

  let snapshot = projectGoalProgress({
    projectRoot: opts.projectRoot,
    manifest: opts.manifest,
    events,
    workflow: opts.workflow,
    featureLock,
    runnerLock,
    nowMs,
    liveProbe: true,
    featuresDir: opts.featuresDir,
  });
  snapshot = applyFreshnessDegradation(snapshot, {
    liveProbe: true,
    featureLock,
    nowMs,
  });

  // plan c6a9e4d2 t3：guardian 只读投影（**全部**未闭合绑定 + 各自存活性；探针只读，
  // 不杀进程）。非 win32 或探针不可用 → alive=null；any_alive 为聚合三态。
  const guardianBounds = findUnclosedGuardianBounds(events);
  if (guardianBounds.length > 0) {
    const bounds = guardianBounds.map((b) => {
      let alive: boolean | null = null;
      if (process.platform === 'win32') {
        try {
          alive = defaultProcessProbe().identify(b.pid) !== null;
        } catch {
          alive = null;
        }
      }
      return { pid: b.pid, token: b.token, invoke_id: b.invoke_id, phase: b.phase, alive };
    });
    const hasAlive = bounds.some((b) => b.alive === true);
    const hasDead = bounds.some((b) => b.alive === false);
    snapshot = {
      ...snapshot,
      guardian: {
        unclosed_bounds: bounds.length,
        any_alive: hasAlive ? true : hasDead ? false : null,
        bounds,
      },
    };
  }

  if (opts.tailN && opts.tailN > 0) {
    // 实施 round2 P1：tail 与投影同视图（普通 run 权威过滤、dry 视图 raw）——
    // 面板 recent_events 混入 dry 行会与 status/phase 真值脑裂。
    const viewEvents = isDryReportDir(opts.manifest.report_dir)
      ? events
      : filterAuthoritativeEvents(events);
    snapshot = {
      ...snapshot,
      recent_events: viewEvents.slice(-opts.tailN).map((e) => ({
        ts: e.ts ?? '',
        type: e.type ?? '',
        phase: e.phase,
      })),
    };
  }
  return snapshot;
}

export function formatGoalStatusJson(snapshot: GoalProgressSnapshot): string {
  return JSON.stringify(snapshot, null, 2);
}

function formatAgentOutputStall(liveness: GoalProgressSnapshot['liveness']): string | null {
  if (
    liveness.agent_output_stalled_ms == null ||
    liveness.agent_output_stalled_ms < SOFT_STALL_MS
  ) {
    return null;
  }
  return (
    `agent 输出已停滞 ${Math.floor(liveness.agent_output_stalled_ms / 60000)} 分钟` +
    '（工作面口径：now − agent-output.log mtime；控制面 heartbeat 不计入）'
  );
}

export function formatGoalStatusText(
  snapshot: GoalProgressSnapshot,
  feature: string,
  runId: string,
): string {
  const pct =
    snapshot.chain.percent_kind === 'indeterminate'
      ? '未定'
      : `${snapshot.chain.estimated_percent ?? 0}%`;
  const outputStall = formatAgentOutputStall(snapshot.liveness);
  return [
    `Goal ${feature} · run ${runId} · ${snapshot.status}`,
    ...(snapshot.invocation ? [`Native call: ${snapshot.invocation.label ?? 'unknown'} (${snapshot.invocation.invoke_id ?? 'anonymous'}), ${snapshot.invocation.ended_at ? 'ended' : 'running'}`] : []),
    `Current: ${snapshot.phase.name ?? '—'} / ${snapshot.phase.status} (${snapshot.phase.substep ?? '—'})`,
    ...(snapshot.status_reason ? [`Reason: ${snapshot.status_reason}`] : []),
    `Liveness: ${snapshot.liveness.state} · progress ${pct}`,
    ...(outputStall ? [outputStall] : []),
    `Activity: calls ${snapshot.activity?.calls ?? snapshot.budget?.turns_used ?? 0}, active ${Math.round((snapshot.activity?.active_ms ?? snapshot.budget?.wall_elapsed_ms ?? 0) / 60000)}m`,
    ...(snapshot.budget ? [`Historical limits (read only): turns ${snapshot.budget.turns_used}/${snapshot.budget.turns_limit}, wall ${Math.round(snapshot.budget.wall_elapsed_ms / 60000)}m/${Math.round(snapshot.budget.wall_limit_ms / 60000)}m`] : []),
    ...(snapshot.current_disposition ? [`Current completion: ${snapshot.current_disposition.completionEligible ? 'eligible' : 'incomplete'}`, renderCurrentDisposition(snapshot.current_disposition)] : []),
  ].join('\n');
}

export interface StatusWatchOptions {
  render: () => void;
  intervalMs?: number;
  maxTicks?: number;
  setIntervalFn?: typeof setInterval;
  clearIntervalFn?: typeof clearInterval;
}

/** Watch loop with optional maxTicks (testable without hanging). */
export async function runStatusWatchLoop(opts: StatusWatchOptions): Promise<void> {
  const intervalMs = opts.intervalMs ?? 2000;
  const maxTicks = opts.maxTicks ?? 0;
  const setIntervalFn = opts.setIntervalFn ?? setInterval;
  const clearIntervalFn = opts.clearIntervalFn ?? clearInterval;
  let ticks = 0;

  const tick = (): void => {
    opts.render();
    ticks += 1;
  };

  tick();
  if (maxTicks > 0 && ticks >= maxTicks) return;

  await new Promise<void>((resolve) => {
    const timer = setIntervalFn(() => {
      tick();
      if (maxTicks > 0 && ticks >= maxTicks) {
        clearIntervalFn(timer);
        resolve();
      }
    }, intervalMs);
  });
}

export function applyFreshnessDegradation(
  snapshot: GoalProgressSnapshot,
  opts: { liveProbe: boolean; featureLock?: LockRecord | null; nowMs?: number },
): GoalProgressSnapshot {
  if (TERMINAL_RUN_STATUSES.has(snapshot.status)) return snapshot;

  const degraded = observeProgressFreshness(snapshot.generated_at, opts);
  if (!degraded) return snapshot;
  const { liveness, ...status } = degraded;
  return { ...snapshot, ...status, ...(liveness ? { liveness: { ...snapshot.liveness, state: liveness } } : {}) };
}

/** Shared observation only: the timestamp must come from the runner, never the reader's own refresh. */
export function observeProgressFreshness(
  generatedAt: string | null | undefined,
  opts: { liveProbe: boolean; featureLock?: LockRecord | null; nowMs?: number },
): { status: 'UNKNOWN' | 'RUNNING'; status_reason: string; liveness?: LivenessState } | null {
  const nowMs = opts.nowMs ?? Date.now();
  const generatedMs = generatedAt ? Date.parse(generatedAt) : NaN;
  if (Number.isNaN(generatedMs)) return { status: 'UNKNOWN', status_reason: 'invalid_generated_at' };

  if (nowMs - generatedMs <= FRESHNESS_STALE_MS) return null;

  if (!opts.liveProbe) {
    return {
      status: 'UNKNOWN',
      status_reason: 'snapshot_stale_no_live_probe',
    };
  }

  const lock = opts.featureLock;
  if (!lock) {
    return {
      status: 'UNKNOWN',
      status_reason: 'snapshot_stale_no_lock',
    };
  }

  const sameHost = lock.hostname === os.hostname();
  if (!sameHost) {
    return {
      status: 'UNKNOWN',
      status_reason: 'snapshot_stale_cross_host',
    };
  }

  const alive = isPidAlive(lock.pid);
  if (!alive) {
    return {
      status: 'UNKNOWN',
      status_reason: 'orphan_suspected_stale_snapshot',
      liveness: 'ORPHAN_SUSPECTED',
    };
  }

  return {
    status: 'RUNNING',
    status_reason: 'snapshot_stale_runner_alive',
    liveness: 'SUSPECTED_STALL',
  };
}

export function generateProgressMarkdown(snapshot: GoalProgressSnapshot): string {
  const outputStall = formatAgentOutputStall(snapshot.liveness);
  const lines: string[] = [
    `# Goal Progress - ${snapshot.feature}`,
    '',
    `- Run ID: ${snapshot.run_id}`,
    `- Status: ${snapshot.status}`,
    ...(snapshot.status_reason ? [`- Reason: ${snapshot.status_reason}`] : []),
    `- Current: ${snapshot.phase.name ?? '—'} / ${snapshot.phase.status}`,
    `- Liveness: ${snapshot.liveness.state}${
      snapshot.liveness.seconds_since_activity != null
        ? `, last activity ${snapshot.liveness.seconds_since_activity}s ago`
        : ''
    }`,
    // plan e6b3f8d2 t4：工作面口径单列。**不复用 seconds_since_activity**——那条含
    // runner 自写 heartbeat，会把"agent 早不吐字了"读成"刚刚还活着"。
    ...(outputStall ? [`- ${outputStall}`] : []),
    `- Activity: calls ${snapshot.activity?.calls ?? snapshot.budget?.turns_used ?? 0}, active ${Math.round((snapshot.activity?.active_ms ?? snapshot.budget?.wall_elapsed_ms ?? 0) / 60000)}m`,
    ...(snapshot.budget ? [`- Historical limits (read only): turns ${snapshot.budget.turns_used}/${snapshot.budget.turns_limit}, wall ${Math.round(snapshot.budget.wall_elapsed_ms / 60000)}m/${Math.round(snapshot.budget.wall_limit_ms / 60000)}m`] : []),
    ...(snapshot.current_disposition ? [`- Current completion: ${snapshot.current_disposition.completionEligible ? 'eligible' : 'incomplete'}`, renderCurrentDisposition(snapshot.current_disposition)] : []),
    '',
    '## Phases',
    '',
    '| Phase | Status | Attempts | Duration | Evidence |',
    '|-------|--------|----------|----------|----------|',
  ];

  for (const row of snapshot.phases_summary) {
    const dur =
      row.duration_ms != null ? `${Math.round(row.duration_ms / 60000)}m` : '—';
    const evidence = row.evidence ?? '—';
    lines.push(
      `| ${row.phase} | ${row.status} | ${row.attempts || '—'} | ${dur} | ${evidence} |`,
    );
  }

  if (snapshot.recovery) {
    const r = snapshot.recovery;
    lines.push(
      '',
      '## Recovery',
      '',
      `- Reason: ${r.reason}`,
      `- Action: ${r.action}`,
      `- Current / owner target: ${r.current_phase ?? '—'} / ${r.target_phase ?? r.owner_phase ?? '—'}`,
      `- Gap: ${r.gap_kind ?? '—'}`,
      `- Backtracks observed: ${r.backtracks_used ?? '—'} (historical event observation only)`,
      `- Fingerprint: ${r.fingerprint ?? '—'}`,
    );
    for (const item of r.changed_paths.slice(0, 20)) {
      lines.push(
        `- ${item.path}${item.owner ? ` owner=${item.owner}` : ''}` +
        `${item.pre_sha256 || item.post_sha256 ? ` pre=${item.pre_sha256 ?? 'missing'} post=${item.post_sha256 ?? 'missing'}` : ''}`,
      );
    }
  }

  lines.push('', '## Recent Activity', '');
  for (const e of snapshot.recent_events) {
    lines.push(`- ${e.ts} ${e.type}${e.phase ? ` ${e.phase}` : ''}`);
  }

  if (snapshot.status_reason) {
    lines.push('', `> ${snapshot.status_reason}`);
  }

  return lines.join('\n') + '\n';
}

export const RENAME_MAX_ATTEMPTS = 3;
export const RENAME_BACKOFF_MS = 80;

export type RenameSyncFn = (from: string, to: string) => void;

export interface AtomicRenameOptions {
  renameFn?: RenameSyncFn;
  maxAttempts?: number;
  backoffMs?: number;
  /** Injectable for tests; default brief sync spin. */
  sleepMs?: (ms: number) => void;
}

function defaultSleepMs(ms: number): void {
  const deadline = Date.now() + ms;
  while (Date.now() < deadline) {
    /* intentional brief spin — <100ms */
  }
}

/** tmp→target rename with EPERM/EACCES retry (testable via renameFn injection). */
export function atomicRenameWithRetry(
  from: string,
  to: string,
  opts: AtomicRenameOptions = {},
): boolean {
  const rename = opts.renameFn ?? fs.renameSync.bind(fs);
  const maxAttempts = opts.maxAttempts ?? RENAME_MAX_ATTEMPTS;
  const backoffMs = opts.backoffMs ?? RENAME_BACKOFF_MS;
  const sleep = opts.sleepMs ?? defaultSleepMs;

  for (let attempt = 0; attempt < maxAttempts; attempt++) {
    try {
      rename(from, to);
      return true;
    } catch (e) {
      const code = (e as NodeJS.ErrnoException).code;
      if ((code === 'EPERM' || code === 'EACCES') && attempt < maxAttempts - 1) {
        sleep(backoffMs);
        continue;
      }
      return false;
    }
  }
  return false;
}

export function writeProgressSnapshotAtomic(
  projectRoot: string,
  reportDir: string,
  snapshot: GoalProgressSnapshot | import('./initial-design-delivery').InitialDesignDeliveryProjection,
  writeMd = false,
): void {
  const base = path.join(projectRoot, reportDir);
  fs.mkdirSync(base, { recursive: true });
  const jsonPath = path.join(base, 'progress.json');
  const tmpPath = `${jsonPath}.${process.pid}.tmp`;
  const payload = JSON.stringify(snapshot, null, 2) + '\n';
  fs.writeFileSync(tmpPath, payload, 'utf-8');

  const renamed = atomicRenameWithRetry(tmpPath, jsonPath);
  if (!renamed) {
    try {
      fs.unlinkSync(tmpPath);
    } catch {
      /* skip */
    }
    return;
  }

  if (writeMd) {
    const mdPath = path.join(base, 'progress.md');
    const markdown = 'kind' in snapshot
      ? `# ${snapshot.feature}\n\n${snapshot.status}\n\n${snapshot.current?.phase ?? snapshot.stage}\n\n${snapshot.next_action}\n\n${snapshot.issues.join('\n')}\n`
      : generateProgressMarkdown(snapshot);
    fs.writeFileSync(mdPath, markdown, 'utf-8');
  }
}

export interface ProgressWriterState {
  lastWriteMs: number;
}

export function shouldThrottleSnapshot(state: ProgressWriterState, nowMs: number): boolean {
  return nowMs - state.lastWriteMs < SNAPSHOT_THROTTLE_MS;
}

export function resolveFeatureLockPath(
  projectRoot: string,
  featuresDir: string,
  feature: string,
): string {
  return path.join(projectRoot, featuresDir, featureRelativePath(feature), 'goal-runs', FEATURE_LOCK_NAME);
}

export function resolveRunnerLockPath(
  projectRoot: string,
  featuresDir: string,
  feature: string,
  runId: string,
  /** plan e7c2a4d8 T1b''（v22 P0-2）：per-run lock 从 canonical manifest.report_dir
   * 派生（dry 落 goal-runs/.dry/<run_id>）；未提供时按普通目录（legacy 调用面）。 */
  reportDir?: string,
): string {
  if (reportDir) {
    return path.join(projectRoot, ...reportDir.replace(/\\/g, '/').split('/'), RUN_LOCK_NAME);
  }
  return path.join(projectRoot, featuresDir, featureRelativePath(feature), 'goal-runs', runId, RUN_LOCK_NAME);
}

export function loadProgressContext(
  projectRoot: string,
  manifest: GoalManifest,
  featuresDir: string,
): {
  events: GoalRunEvent[];
  featureLock: LockRecord | null;
  runnerLock: LockRecord | null;
} {
  const eventsPath = path.join(projectRoot, manifest.report_dir, 'events.jsonl');
  const events = loadEventsJsonl(eventsPath);
  const featureLock = readLockRecord(
    resolveFeatureLockPath(projectRoot, featuresDir, manifest.feature),
  );
  const runnerLock = readLockRecord(
    resolveRunnerLockPath(projectRoot, featuresDir, manifest.feature, manifest.run_id, manifest.report_dir),
  );
  return { events, featureLock, runnerLock };
}

export function resolveLatestRunId(
  projectRoot: string,
  featuresDir: string,
  feature: string,
): string | null {
  const runsDir = path.join(projectRoot, featuresDir, featureRelativePath(feature), 'goal-runs');
  if (!fs.existsSync(runsDir)) return null;

  let best: { runId: string; ts: number } | null = null;
  for (const ent of fs.readdirSync(runsDir, { withFileTypes: true })) {
    if (!ent.isDirectory()) continue;
    if (ent.name.startsWith('.')) continue;
    const manifestPath = path.join(runsDir, ent.name, 'manifest.json');
    const eventsPath = path.join(runsDir, ent.name, 'events.jsonl');
    const creation = inspectGoalRunCreationFiles(manifestPath, eventsPath);
    if (creation.state !== 'complete' && creation.state !== 'legacy') continue;
    let ts = 0;
    if (fs.existsSync(eventsPath)) {
      const events = loadEventsJsonl(eventsPath);
      for (const e of events) {
        if ((e.type === 'run_created' || e.type === 'run_start') && e.ts) {
          const t = new Date(e.ts).getTime();
          if (!Number.isNaN(t)) ts = Math.max(ts, t);
        }
      }
    }
    if (ts === 0 && fs.existsSync(manifestPath)) {
      try {
        const m = JSON.parse(fs.readFileSync(manifestPath, 'utf-8')) as { created_at?: string };
        if (m.created_at) {
          const t = new Date(m.created_at).getTime();
          if (!Number.isNaN(t)) ts = t;
        }
      } catch {
        /* skip */
      }
    }
    if (!best || ts > best.ts) best = { runId: ent.name, ts };
  }
  return best?.runId ?? null;
}

export { STALE_LOCK_MS, isLockStale, isPidAlive };
