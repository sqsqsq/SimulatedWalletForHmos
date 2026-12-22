import * as path from 'path';
import { featureFilePath } from '../../config';
import { classifyGoalRunsDir } from './goal-runner-phase';
import { filterAuthoritativeEvents, loadEventsJsonl, resolveEffectiveRunEnd } from './goal-runner-phase';
import { ChangeUnitArtifact } from './change-unit-model';
import {
  deriveChangeUnitFeatureId,
} from './change-unit-path';
import type { ChangeUnitReadySet } from './change-unit-ready-set';
import { selectNextChangeUnit } from './change-unit-selection';
import { deliveryCycleView, supersededRunIds } from './goal-run-creation';

export type ChangeUnitProgressionAction =
  | 'resume_active'
  | 'select_one'
  | 'blocked'
  | 'ready_for_component_closure'
  /**
   * M7：admitted blueprint 但工作区内还没有 canonical CU。这不是故障，而是 P2 设计准备
   * 子流程的合法入口（`change-unit-design-preparation.ts`）。selector 与施工段仍要求
   * ≥1 canonical CU，本 action 不选择任何 CU、不启动 Goal Mode。
   */
  | 'design_preparation_required';

export interface ActiveChangeUnitRun {
  featureId: string;
  runId: string;
}

export interface CorruptChangeUnitRun {
  featureId: string;
  runId: string;
  reason: string;
}

export interface ChangeUnitRunsInspection {
  active: ActiveChangeUnitRun[];
  corrupt: CorruptChangeUnitRun[];
}

export interface ChangeUnitProgressionDecision {
  action: ChangeUnitProgressionAction;
  selected?: ChangeUnitArtifact;
  activeRun?: ActiveChangeUnitRun;
  reasons: string[];
  readySet: ChangeUnitReadySet;
}

export function inspectActiveChangeUnitRuns(
  projectRoot: string,
  units: ChangeUnitArtifact[],
  ownedRuns?: ReadonlyMap<string, string>,
): ChangeUnitRunsInspection {
  const active: ActiveChangeUnitRun[] = [];
  const corrupt: CorruptChangeUnitRun[] = [];
  for (const unit of units) {
    const featureId = deriveChangeUnitFeatureId(unit.blueprint_id, unit.change_unit_id);
    const owned = ownedRuns?.get(featureId);
    if (ownedRuns && !owned) continue;
    const runsDir = featureFilePath(projectRoot, featureId, 'goal-runs');
    const classified = classifyGoalRunsDir(runsDir);
    const retired = supersededRunIds(deliveryCycleView(projectRoot, featureId).siblings, false);
    for (const item of classified.corruptRuns) if (!owned || owned === item.runId) corrupt.push({ featureId, runId: item.runId, reason: item.reason });
    for (const runId of [...classified.runs].reverse()) {
      if (retired.has(runId) || owned && owned !== runId) continue;
      const events = filterAuthoritativeEvents(loadEventsJsonl(path.join(runsDir, runId, 'events.jsonl')));
      if (events.length > 0 && !resolveEffectiveRunEnd(events)) {
        active.push({ featureId, runId });
        break;
      }
    }
  }
  return { active, corrupt };
}

export function deriveChangeUnitProgressionDecision(
  readySet: ChangeUnitReadySet,
  inspection: ChangeUnitRunsInspection,
): ChangeUnitProgressionDecision {
  if (inspection.corrupt.length > 0) {
    return {
      action: 'blocked',
      reasons: inspection.corrupt.map(item =>
        `${item.featureId}: goal-run ${item.runId} 损坏：${item.reason}——人工核查该目录（恢复 manifest 或确认废弃）后重验`),
      readySet,
    };
  }
  const activeRuns = inspection.active;
  if (activeRuns.length > 0) {
    return { action: 'resume_active', activeRun: activeRuns[0], reasons: ['已有 Goal Mode run 未终局。'], readySet };
  }
  // A changed verification basis reopens the original CU's judgment, not its canonical design or construction authority.
  const knowledgeUnit = selectNextChangeUnit(readySet.units.filter(item => item.completion.state === 'INCOMPLETE'
    && item.completion.workUnit?.knowledgeRecheckNeeded
    && item.blockers.every(blocker => blocker.id === 'change_unit_completion_incomplete')
    && readySet.carryForwardById.get(item.changeUnit.change_unit_id)?.allowed).map(item => item.changeUnit));
  if (knowledgeUnit) {
    const completion = readySet.completionById.get(knowledgeUnit.change_unit_id)!;
    const runId = completion.workUnit!.runId;
    return { action: 'resume_active', activeRun: { featureId: completion.featureId, runId },
      reasons: ['原 CU 的工程独立知识依据已变化，沿同一运行重新核验当前候选。'], readySet };
  }
  if (readySet.allCompleted) {
    return { action: 'ready_for_component_closure', reasons: ['所有 CU completion VALID 且历史 targets 当前仍获准；仅交给 P3 评估。'], readySet };
  }
  // M7：0 canonical CU 是设计准备段的合法入口，不是 blocked 故障；selector 仍不选任何 CU。
  if (readySet.units.length === 0) {
    return {
      action: 'design_preparation_required',
      reasons: ['工作区内还没有 canonical change-unit@1：这是 P2 设计准备子流程的合法入口（admitted blueprint + 0 CU），不是推进故障；施工段仍要求至少一个 canonical CU。'],
      readySet,
    };
  }
  const selected = selectNextChangeUnit(readySet.ready);
  if (selected) return { action: 'select_one', selected, reasons: [`priority=${selected.priority}, stable_id=${selected.change_unit_id}`], readySet };
  const reasons = readySet.units.flatMap(item => item.blockers.map(blocker => `${item.changeUnit.change_unit_id}:${blocker.id}:${blocker.message}`));
  if (readySet.silentProgressStall) reasons.push('silent_progress_stall');
  return { action: 'blocked', reasons: reasons.length > 0 ? reasons : ['没有 ready CU，且未达到 component closure handoff。'], readySet };
}
