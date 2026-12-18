import * as path from 'path';
import { featureFilePath } from '../../config';
import { classifyGoalRunsDir } from './goal-runner-phase';
import { filterAuthoritativeEvents, loadEventsJsonl, SUCCESSFUL_RUN_END_STATUSES } from './goal-runner-phase';
import { resolveProbeFrameworkRoot } from '../../repo-layout';
import type { CurrentDisposition } from './check-disposition';
import { SpecLoader } from './spec-loader';
import { ChangeUnitArtifact } from './change-unit-model';
import { readWorkUnitCompletion, type WorkUnitCompletion } from './work-unit-completion';
import {
  deriveChangeUnitFeatureId,
  inspectDerivedFeatureBinding,
} from './change-unit-path';

/** plan b2d7f4e9 §3.5：记录不可信 → INVALID；记录可信但仍有 uncovered / blocking → INCOMPLETE。 */
export type ChangeUnitCompletionState = 'ABSENT' | 'VALID' | 'INCOMPLETE' | 'INVALID';

export interface ChangeUnitCompletionObservation {
  state: ChangeUnitCompletionState;
  featureId: string;
  reasons: string[];
  currentDisposition?: CurrentDisposition;
  workUnit?: WorkUnitCompletion;
}

export interface ChangeUnitCompletionAdapterOptions {
  ownedRuns?: ReadonlyMap<string, string>;
}

function hasSuccessfulTerminalChangeUnitRun(projectRoot: string, featureId: string): boolean {
  const runsDir = featureFilePath(projectRoot, featureId, 'goal-runs');
  for (const runId of classifyGoalRunsDir(runsDir).runs) {
    const events = filterAuthoritativeEvents(loadEventsJsonl(path.join(runsDir, runId, 'events.jsonl')));
    if (events.some(event => event.type === 'run_end' && typeof event.status === 'string' && SUCCESSFUL_RUN_END_STATUSES.has(event.status))) return true;
  }
  return false;
}

export function readCurrentChangeUnitDesign(projectRoot: string, feature: string) {
  return new SpecLoader(projectRoot, undefined, undefined, resolveProbeFrameworkRoot(projectRoot)).loadFeatureSpec(feature);
}

export function observeChangeUnitCompletion(
  projectRoot: string,
  changeUnit: ChangeUnitArtifact,
  options: ChangeUnitCompletionAdapterOptions = {},
): ChangeUnitCompletionObservation {
  const featureId = deriveChangeUnitFeatureId(changeUnit.blueprint_id, changeUnit.change_unit_id);
  const binding = inspectDerivedFeatureBinding(projectRoot, changeUnit.blueprint_id, changeUnit.change_unit_id, changeUnit.component_id);
  if (binding.status === 'conflict') {
    return { state: 'INVALID', featureId, reasons: [binding.reason] };
  }
  const run = options.ownedRuns?.get(featureId);
  if (options.ownedRuns && !run) return { state: 'ABSENT', featureId, reasons: ['当前原请求尚无此 CU 的施工运行。'] };
  try {
    const current = readWorkUnitCompletion(projectRoot, featureId, run);
    if (current) return { state: current.completionEligible ? 'VALID' : 'INCOMPLETE', featureId, reasons: current.reasons,
      currentDisposition: current, workUnit: current };
  } catch (error) {
    return { state: 'INVALID', featureId, reasons: [String(error)] };
  }
  if (options.ownedRuns) return { state: 'ABSENT', featureId, reasons: ['当前原请求的此 CU 尚未产生共同施工证据。'] };
  const corrupt = classifyGoalRunsDir(featureFilePath(projectRoot, featureId, 'goal-runs')).corruptRuns;
  if (corrupt.length) return { state: 'INVALID', featureId, reasons: corrupt.map(run => `${run.runId}: ${run.reason}`) };
  if (hasSuccessfulTerminalChangeUnitRun(projectRoot, featureId)) {
    return { state: 'INCOMPLETE', featureId, reasons: ['已记录终局，当前候选缺可核验的共同施工结果。'] };
  }
  return { state: 'ABSENT', featureId, reasons: ['当前 CU 尚未产生工作单元施工证据。'] };
}
