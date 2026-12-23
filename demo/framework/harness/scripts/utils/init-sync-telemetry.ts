// init-sync-telemetry.ts — init 写盘 telemetry 类型与聚合（planner ownership → run-log）

import type { InitTaskPlan } from './init-task-planner';

/** conflict = 和新版模板不同，又没有依据说它没人改过：原样保留，等用户决定。 */
export type SyncTemplateEffect = 'created' | 'updated' | 'unchanged' | 'delegated' | 'blocked' | 'conflict';

export interface SyncTemplateResult {
  targetRel: string;
  effect: SyncTemplateEffect;
  /** conflict / blocked 时说明原因和差异；其它情况可不填。 */
  reason?: string;
  diff?: string;
  /** 换掉了用户同意替换的内容时，原文件的备份位置。 */
  backup?: string;
}

export interface FileEffects {
  created: number;
  updated: number;
  unchanged: number;
  delegated: number;
  /** structured_upsert 目标非法（JSON/schema）拒绝改写（plan e8f5a2c7 G1b 第七轮 P1-2） */
  blocked: number;
  /** 保留原样、等用户决定的文件数；没有就不出现 */
  conflict?: number;
}

export interface CleanupResult {
  path: string;
  backup_path?: string;
  kind: 'deprecated_artifact' | 'legacy_skill_bridge' | 'hook_registration';
  adapter?: string;
  legacy_id?: string;
  /** blocked=本工程内仍有引用，保留脚本；warning=引用指向工程外，已删本地副本待人工核对；failed=异常 */
  status?: 'blocked' | 'failed' | 'warning';
  message?: string;
}

export interface CleanupEffects {
  backup_deleted: number;
  hook_configs_updated?: number;
  blocked?: number;
  warning?: number;
  failed?: number;
}

export interface InitTaskExecutionResult {
  message: string;
  failed?: boolean;
  file_effects?: FileEffects;
  file_results?: SyncTemplateResult[];
  cleanup_results?: CleanupResult[];
  cleanup_effects?: CleanupEffects;
}

export function normalizeTargetRel(targetRel: string): string {
  return targetRel.replace(/\\/g, '/');
}

/** 从 plan 收集 per-file / sync-auto-overwrite 任务的 target_path ownership */
export function buildOwnedByTaskSet(plan: InitTaskPlan): Set<string> {
  const owned = new Set<string>();
  for (const task of plan.tasks) {
    if (
      task.id.startsWith('materialize-adapter-file:') ||
      task.id.startsWith('sync-auto-overwrite:')
    ) {
      const rel = task.target_path ?? task.id.split(':').slice(1).join(':');
      if (rel?.trim()) owned.add(normalizeTargetRel(rel.trim()));
    }
  }
  return owned;
}

export function aggregateFileEffects(results: readonly SyncTemplateResult[]): FileEffects {
  const effects: FileEffects = { created: 0, updated: 0, unchanged: 0, delegated: 0, blocked: 0 };
  for (const r of results) {
    effects[r.effect] = (effects[r.effect] ?? 0) + 1;
  }
  return effects;
}

export function mergeFileEffects(a: FileEffects, b: FileEffects): FileEffects {
  return {
    created: a.created + b.created,
    updated: a.updated + b.updated,
    unchanged: a.unchanged + b.unchanged,
    delegated: a.delegated + b.delegated,
    blocked: (a.blocked ?? 0) + (b.blocked ?? 0),
    ...(a.conflict || b.conflict ? { conflict: (a.conflict ?? 0) + (b.conflict ?? 0) } : {}),
  };
}

export function formatFileEffectsCounts(effects: FileEffects): string {
  const base = `created ${effects.created} / updated ${effects.updated} / unchanged ${effects.unchanged} / delegated ${effects.delegated}`;
  // 第八轮 codex P1-1：blocked 必须可见（structured_upsert 目标非法拒绝改写）
  return base + (effects.blocked ? ` / blocked ${effects.blocked}` : '') + (effects.conflict ? ` / conflict ${effects.conflict}` : '');
}

export function formatBundleSyncMessage(adapterName: string, effects: FileEffects): string {
  return `同步 adapter ${adapterName}：${formatFileEffectsCounts(effects)}`;
}
