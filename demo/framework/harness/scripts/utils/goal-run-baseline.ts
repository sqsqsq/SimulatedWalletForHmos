import { loadFrameworkConfig } from '../../config';
import { loadGoalManifestFromRun, type GoalManifest } from './goal-manifest';
import { inspectGoalRunCreation } from './goal-run-creation';
import type { GoalRunEvent } from './goal-runner-phase';

export type GoalRunBaseline =
  | { available: true; baseSha: string; source: 'run_base_sha' }
  | { available: false; reason: string };

/** Goal-mode diff baseline SSOT. Modern runs never fall back to env or legacy coding-base files. */
export function resolveGoalRunBaseline(
  projectRoot: string,
  feature: string,
  runId: string,
  parsed?: { manifest: GoalManifest; events: readonly GoalRunEvent[] },
): GoalRunBaseline {
  let manifest;
  try {
    const cfg = loadFrameworkConfig(projectRoot);
    if (parsed && (parsed.manifest.feature !== feature || parsed.manifest.run_id !== runId)) throw new Error('已解析 manifest 的 feature/run 身份失配');
    manifest = parsed?.manifest ?? loadGoalManifestFromRun(projectRoot, runId, {
      feature,
      featuresDir: cfg.paths.features_dir ?? 'doc/features',
    });
  } catch (error) {
    return { available: false, reason: `goal manifest 缺失或损坏：${(error as Error).message}` };
  }

  const creation = inspectGoalRunCreation(projectRoot, manifest, parsed?.events);
  if (creation.state === 'complete') {
    // D2 §3 问题 9: a run born as [spec] has no manifest.run_base_sha (birth identity field,
    // write-once), so the first coding/ut-bearing scope_revised carries it instead. Read both
    // through one resolver; legacy/env fallback stays forbidden.
    const { resolveRunBaseline, loadAuthoritativeRunEvents } = require('./goal-run-creation') as typeof import('./goal-run-creation');
    const resolved = resolveRunBaseline(manifest, parsed?.events ?? loadAuthoritativeRunEvents(projectRoot, feature, runId));
    if (!resolved.baseSha) {
      return {
        available: false,
        reason: '现代 run（run_created 在场）既无 manifest.run_base_sha 也无携带基线的 scope_revised；禁止回退 legacy/env 基线',
      };
    }
    return { available: true, baseSha: resolved.baseSha, source: 'run_base_sha' };
  }
  return {
    available: false,
    reason: creation.state === 'creation_incomplete' ? `CREATION_INCOMPLETE：${creation.reason}` : 'goal run 出生记录缺失',
  };
}
