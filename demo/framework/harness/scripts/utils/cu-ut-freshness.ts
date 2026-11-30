import * as fs from 'fs';
import * as path from 'path';
import { featureFilePath, loadFrameworkConfig } from '../../config';
import { tryLoadProfileCodingHost } from '../../profile-host-loader';
import { loadResolvedProfile } from '../../profile-loader';
import { resolveProbeFrameworkRoot } from '../../repo-layout';
import { readRunBoundContracts } from './capability-resolution';
import type { ExecutionScope } from './execution-scope';
import { tryParseCuFeatureId } from './feature-identity';
import { workUnitExecutionRole } from './goal-phase-executor';
import type { GoalRunEvent } from './goal-runner-phase';
import type { IdentityNeutralDigestReaders } from './identity-neutral-digest';
import { invocationCompleted } from './invocation-completion';
import { sha256File } from './phase-evidence-manifest';
import { isInsideProjectRoot, realProjectPath } from './project-relative-path';
import { readRepairDeclineHistory, type ReviewRunHistory } from './repair-candidates';
import { partitionConstructionFiles } from './repair-responsibility';
import { handbackInvocationCompleted, readExecutionRequestOriginal } from './session-execution-handoff';

interface Write {
  path: string;
  pre_sha256?: string | null;
  post_sha256?: string | null;
  preSha256?: string | null;
  postSha256?: string | null;
}

interface EventPosition {
  run: string;
  index: number;
  event: GoalRunEvent;
}

function after(first: EventPosition, second: EventPosition): boolean {
  return first.run === second.run ? first.index > second.index
    : Date.parse(first.event.ts ?? '') > Date.parse(second.event.ts ?? '');
}

function coveredInsideAuthor(projectRoot: string, writes: ReadonlyMap<string, string | null>,
  check: { start: EventPosition; end: GoalRunEvent }): boolean {
  const startedAt = Date.parse(check.start.event.ts ?? '');
  if (!Number.isFinite(startedAt)) return false;
  return [...writes].every(([file, handbackHash]) => {
    if (!handbackHash) return false; // A deletion needs a check after the handback.
    const input = check.end.related_input_snapshot?.[file];
    if (input) return input.exists && input.contentHash === handbackHash;
    try {
      const absolute = realProjectPath(projectRoot, file, 'UT author write');
      const stat = fs.statSync(absolute, { throwIfNoEntry: false });
      if (!stat?.isFile() || stat.mtimeMs >= startedAt) return false;
      // Whole-second timestamp resolution cannot prove the order within that second.
      if (stat.mtimeMs % 1000 === 0 && startedAt - stat.mtimeMs < 1000) return false;
      return sha256File(absolute) === handbackHash;
    } catch { return false; }
  });
}

/** Only unresolved author-window writes in this CU's lineage can require another UT. */
export function readCuUtFreshness(input: {
  projectRoot: string; frameworkRoot?: string; feature: string; runId?: string; executionScope?: ExecutionScope;
  authorityReaders?: IdentityNeutralDigestReaders; readHistory?: () => ReviewRunHistory;
}): { files: string[]; snapshotUnverified: boolean; dispatch: boolean } | undefined {
  const { projectRoot, feature, runId } = input;
  if (!runId || !tryParseCuFeatureId(feature)) return;
  const runs = input.readHistory?.() ?? readRepairDeclineHistory(projectRoot, feature, runId);
  const windows: Array<{ end: EventPosition; writes: Map<string, string | null>; snapshotUnverified: boolean }> = [];
  const published: Array<{ start: EventPosition; end: GoalRunEvent }> = [];
  const formalReturns: EventPosition[] = [];
  for (const { run_id: run, events } of runs) {
    const runDir = featureFilePath(projectRoot, feature, `goal-runs/${run}`);
    const checks = new Map<string, EventPosition>();
    const managed: Array<{ start: EventPosition; end: GoalRunEvent; index: number }> = [];
    const authors = new Map<string, {
      start: EventPosition; end?: EventPosition; observed?: EventPosition;
      writes: Map<string, string | null>; snapshotUnverified: boolean;
    }>();
    for (const [index, event] of events.entries()) {
      const invoke = event.invoke_id;
      if (!invoke) continue;
      const position = { run, index, event };
      if (event.type === 'agent_invoke_start' && event.phase && !event.phase.startsWith('initial-design-')
        && !event.phase.startsWith('design-repair-')
        && workUnitExecutionRole({ phase: event.phase }, (event as { purpose?: string }).purpose) === 'author') {
        authors.set(invoke, { start: position, writes: new Map(), snapshotUnverified: false });
      } else if (event.type === 'harness_start' && event.phase === 'ut') {
        checks.set(invoke, position);
      } else if (event.type === 'harness_end' && event.phase === 'ut') {
        const start = checks.get(invoke);
        if (!start || event.timed_out !== false) continue;
        if (!event.author_tool_invoke_id && run === runId) formalReturns.push(start);
        if ((event.verdict !== 'PASS' && event.verdict !== 'FAIL') || !event.related_input_snapshot) continue;
        if (!event.author_tool_invoke_id) published.push({ start, end: event });
        else if (event.author_tool_evidence_sha256 && event.author_tool_invoke_id === start.event.author_tool_invoke_id) {
          managed.push({ start, end: event, index });
        }
      } else {
        const author = authors.get(invoke);
        if (!author || event.phase !== author.start.event.phase) continue;
        if (event.type === 'agent_invoke_end') author.end = position;
        else if (event.type === 'phase_write_boundary_degraded') {
          author.snapshotUnverified = true;
          author.observed = position;
        } else if (event.type === 'phase_write_observed') {
          const observed = event as { owned?: Write[]; observations?: Write[] };
          for (const write of [...observed.owned ?? [], ...observed.observations ?? []]) {
            const pre = write.pre_sha256 === undefined ? write.preSha256 : write.pre_sha256;
            const post = write.post_sha256 === undefined ? write.postSha256 : write.post_sha256;
            if (typeof write.path === 'string' && pre !== undefined && post !== undefined && pre !== post) {
              author.writes.set(write.path, post);
              author.observed = position;
            }
          }
        }
      }
    }
    for (const check of managed) {
      const invoke = check.end.author_tool_invoke_id!;
      const author = authors.get(invoke);
      if (!author?.end || author.start.index >= check.start.index || author.end.index <= check.index) continue;
      const original = author.start.event.handoff_request ? readExecutionRequestOriginal(runDir, invoke, events) : null;
      const end = author.end.event;
      if (original ? handbackInvocationCompleted(runDir, original, end, events)
        : !author.start.event.handoff_request && invocationCompleted({ ...end, exitCode: end.exit_code })) published.push(check);
    }
    for (const author of authors.values()) if (author.observed) {
      const end = author.end && after(author.end, author.observed) ? author.end : author.observed;
      windows.push({ end, writes: author.writes, snapshotUnverified: author.snapshotUnverified });
    }
  }
  const candidates = windows.filter(window => !published.some(check => after(check.start, window.end)));
  if (!candidates.length) return;
  const frameworkRoot = input.frameworkRoot ?? resolveProbeFrameworkRoot(projectRoot);
  const profile = loadResolvedProfile(projectRoot, loadFrameworkConfig(projectRoot), frameworkRoot);
  if (profile.phasesDisabled.has('ut')) return;
  let contracts: ReturnType<typeof readRunBoundContracts>;
  try { contracts = readRunBoundContracts(projectRoot, frameworkRoot, feature, runId, input.authorityReaders, input.executionScope); }
  catch { return; } // The construction-input gate owns an unavailable module binding.
  const modules = (contracts.modules ?? []).map(module => path.resolve(projectRoot, module.package_path));
  const suffixes = (tryLoadProfileCodingHost(profile.profileDir)?.sourceFileSuffixes ?? []).map(suffix =>
    suffix.startsWith('.') ? suffix : '.' + suffix);
  const candidatesInModules = [...new Set(candidates.flatMap(window => [...window.writes.keys()]))]
    .filter(file => suffixes.some(suffix => file.endsWith(suffix))
      && modules.some(module => isInsideProjectRoot(module, path.resolve(projectRoot, file))));
  const sources = new Set(partitionConstructionFiles(projectRoot, profile.profileDir, { ...contracts, files: candidatesInModules }).implementation);
  const pending = candidates.flatMap(window => {
    const writes = new Map([...window.writes].filter(([file]) => sources.has(file)));
    if (!window.snapshotUnverified && (!writes.size || published.some(check => check.start.run === window.end.run
      && check.end.author_tool_invoke_id === window.end.event.invoke_id
      && coveredInsideAuthor(projectRoot, writes, check)))) return [];
    return [{ ...window, writes }];
  });
  if (!pending.length) return;
  return {
    files: [...new Set(pending.flatMap(window => [...window.writes.keys()]))].sort(),
    snapshotUnverified: pending.some(window => window.snapshotUnverified),
    // Once a formal check answered this window, further attempts depend on the ordinary input comparison.
    dispatch: pending.some(window => !formalReturns.some(start => after(start, window.end))),
  };
}
