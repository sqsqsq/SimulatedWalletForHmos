import { featureFilePath } from '../../config';
import type { ExecutionScope } from './execution-scope';
import type { IdentityNeutralDigestReaders } from './identity-neutral-digest';
import { classifyGoalRunsDir } from './goal-runner-phase';
import { tryParseCuFeatureId } from './feature-identity';
import { asChangeUnitArtifact, inspectDerivedFeatureBinding, loadCanonicalChangeUnit } from './change-unit-path';
import { resolveCurrentDisposition, type CurrentDisposition } from './check-disposition';
import { resolveProbeFrameworkRoot } from '../../repo-layout';
import { readWorkUnitCompletion } from './work-unit-completion';

export type ObligationGapClass = 'binding' | 'evidence' | 'result' | 'unknown';

export interface AssessedObligation {
  id: string;
  kind: string;
  owner_phase: string;
  applicability: string;
  status: 'covered' | 'uncovered';
  class?: ObligationGapClass;
  reason?: string;
}

export interface FeatureAssessment {
  record:
    | { state: 'absent' }
    | { state: 'ok' | 'broken'; run_id: string | null; generated_at: string | null; reasons: string[] };
  obligations: AssessedObligation[];
  blocking: string[];
  complete: boolean;
  currentDisposition?: CurrentDisposition;
}

export interface AssessFeatureOptions {
  authorityReaders?: IdentityNeutralDigestReaders;
  /** 消费方独立解析的 track / 链（legacy 1.1 记录据此对账；1.2 记录按自身出生范围对账）。 */
  expectedTrack?: string;
  expectedChain?: string[];
  frameworkRoot?: string;
  runId?: string;
  /** 本次合法范围；省略 = Feature 当前有效范围（记录的 run 范围，或 feature 冻结记录的有效范围）。 */
  scope?: ExecutionScope;
  /**
   * 本次最终需求的血缘哈希（`computeRequirementShaFromText`）：阶段结果按它判 requirement lineage。
   * 省略 = 记录 run 的需求（`computeRunRequirementSha`）。record 恒按历史 run 核验，不受它影响。
   */
  requirementSha?: string;
}

/** Verify the canonical unit and the mappings derived from its current design. */
export function changeUnitBindingIssues(projectRoot: string, feature: string, checkMappings: boolean): string[] {
  const identity = tryParseCuFeatureId(feature);
  if (!identity) return [];
  let canonical: ReturnType<typeof loadCanonicalChangeUnit> | undefined;
  try { canonical = loadCanonicalChangeUnit(projectRoot, identity.blueprintId, identity.changeUnitId); } catch { canonical = undefined; }
  const cu = canonical ? asChangeUnitArtifact(canonical.changeUnit) : undefined;
  const binding = inspectDerivedFeatureBinding(projectRoot, identity.blueprintId, identity.changeUnitId, cu?.component_id);
  if (binding.status === 'conflict') return [`CU 绑定冲突：${binding.reason}`];
  if (binding.status !== 'matched') return [];
  if (!canonical || !cu) return ['CU 绑定失配：canonical CU 不可加载'];
  if (!checkMappings) return [];
  const { resolveChangeUnitConstructionInputs } = require('./blueprint-skill-projection') as typeof import('./blueprint-skill-projection');
  const current = resolveChangeUnitConstructionInputs(projectRoot, feature, resolveProbeFrameworkRoot(projectRoot));
  return current.gap ? [`CU 映射不完整：${current.gap}`] : [];
}

export function assessFeature(projectRoot: string, feature: string, opts: AssessFeatureOptions): FeatureAssessment {
  const blocking: string[] = [];
  let record: FeatureAssessment['record'] = { state: 'absent' };
  let current: ReturnType<typeof readWorkUnitCompletion>;
  try {
    current = readWorkUnitCompletion(projectRoot, feature, opts.runId);
  } catch (error) {
    const reason = `无法读取当前工作单元的核验原件：${String(error)}`;
    blocking.push(reason);
    record = { state: 'broken', run_id: opts.runId ?? null, generated_at: null, reasons: [reason] };
  }
  if (current) {
    return {
      record: { state: 'ok', run_id: current.runId, generated_at: null, reasons: [] },
      obligations: current.workUnitResults.map(item => ({
        id: `${item.expectation.source_ref} · ${item.expectation.action}`,
        kind: 'observable_result', owner_phase: 'construction', applicability: 'required',
        status: item.status === 'satisfied' ? 'covered' : 'uncovered', reason: item.actual,
        ...(item.status !== 'satisfied' ? { class: item.status === 'counterexample' ? 'result' : 'evidence' } : {}),
      })),
      blocking: current.completionBlocking.map(problem => problem.detail),
      complete: current.completionEligible,
      currentDisposition: current,
    };
  }
  const damages = classifyGoalRunsDir(featureFilePath(projectRoot, feature, 'goal-runs')).corruptRuns;
  for (const item of damages) {
    if (!opts.runId || opts.runId === item.runId) blocking.push(`goal-run ${item.runId} 损坏：${item.reason}`);
  }
  if (!blocking.length) blocking.push('当前请求还没有可核验的工作单元结果。');
  const currentDisposition = resolveCurrentDisposition({ endpoint: 'feature-completion', phases: [], additionalProblems: blocking.map(detail => ({
    phase: 'construction', id: 'required_check_conclusion', action: 'verify', affects: 'completion',
    severity: 'BLOCKER', detail,
  })) });
  return { record, obligations: [], blocking, currentDisposition, complete: false };
}

/** 人读理由：记录不可信原因 + uncovered 清单 + blocking（消费方展示与 CU INCOMPLETE 的 legal blocker 共用）。 */
export function assessmentReasons(a: FeatureAssessment): string[] {
  return [
    ...(a.record.state === 'absent' ? ['无可核验的当前工作单元结果'] : a.record.reasons.map(r => `[record] ${r}`)),
    ...a.obligations.filter(o => o.status === 'uncovered').map(o => `${o.id}（${o.owner_phase || '-'}/${o.class}）：${o.reason}`),
    ...a.blocking,
  ];
}
