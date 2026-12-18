// ============================================================================
// init-task-planner.ts — readonly probe → InitTaskPlan DAG (SSOT)
// ============================================================================

import * as path from 'path';

import {
  loadFrameworkConfigWithSources,
  type FrameworkConfigWithSources,
} from '../../config';
import {
  runInitProbe,
  type Inspection,
  inspectionsForInit034Prompt,
  type InitMode,
} from '../check-init';
import type { FrameworkPackageIdentity } from './framework-integrity';
import { detectLegacySkillBridgePresence } from './legacy-skill-bridge-cleanup';
import {
  resolveMaterializedAdaptersFromContext,
  resolveMaterializedAdaptersForCleanup,
  resolveProjectMaterializedAdapters,
} from './materialized-adapters-resolve';
import {
  buildAdapterCatalogOrThrow,
  type AdapterCatalogEntry,
} from './adapter-catalog';
import { resolveProbeFrameworkRoot } from '../../repo-layout';
import { normalizeTargetRel } from './init-sync-telemetry';

export { resolveProjectMaterializedAdapters } from './materialized-adapters-resolve';
export type { MaterializedAdaptersContext } from './materialized-adapters-resolve';

export type TaskScope = 'project' | 'personal';
export type TaskStatus = 'satisfied' | 'needed' | 'drift' | 'skippable';
export type TaskDefaultAction = 'run' | 'skip' | 'prompt';

export interface InitTask {
  id: string;
  title: string;
  category: string;
  scope: TaskScope;
  deps: string[];
  status: TaskStatus;
  default_action: TaskDefaultAction;
  skippable: boolean;
  allowed_actions: Array<'run' | 'skip' | 'overwrite' | 'keep'>;
  decision_class?: string;
  params?: Record<string, unknown>;
  inspection_index?: number;
  target_path?: string;
}

export type { AdapterCatalogEntry } from './adapter-catalog';

export interface InitTaskPlan {
  schema_version: '1.0';
  scope: TaskScope;
  mode: InitMode;
  generated_at: string;
  tasks: InitTask[];
  /** project scope 运行时由 probe 填充；type 可选避免破坏手写 plan fixture */
  adapter_catalog?: AdapterCatalogEntry[];
  /** t7（f3a8c6d2）：framework 发布包身份（S1 探测输出携带；可选避免破坏手写 fixture） */
  framework_identity?: FrameworkPackageIdentity;
  /**
   * t3（plan a7c3f9e2）：product 认可诊断（S1 列出当前值 / 确认状态 / 全部候选）。
   * 由 probe 尽力填充（候选解析失败或缺 profile 支持时省略）；多候选且未确认 →
   * S2 以 `init.product_selection` 征求用户确认。
   */
  product_selection?: InitProductSelectionDiagnostic;
}

export interface InitProductSelectionDiagnostic {
  current_value: string | null;
  confirmation_status: 'confirmed' | 'unconfirmed' | 'no_preferred';
  candidates: string[];
}

function inspectionToStatus(ins: Inspection): TaskStatus {
  if (ins.status === 'MISSING') return 'needed';
  if (ins.index === 1 && ins.config_user_required_gap) return 'needed';
  if (ins.status === 'EMPTY') return 'satisfied';
  return 'drift';
}

function ensureConfigTaskFields(ins: Inspection): Pick<
  InitTask,
  'status' | 'default_action' | 'skippable' | 'allowed_actions' | 'decision_class'
> {
  if (ins.config_user_required_gap) {
    return {
      status: 'needed',
      default_action: 'prompt',
      skippable: false,
      allowed_actions: ['overwrite'],
      decision_class: 'init.task_decision',
    };
  }
  return {
    status: ins.status === 'MISSING' ? 'needed' : ins.status === 'POPULATED' ? 'drift' : 'satisfied',
    default_action: ins.status === 'MISSING' ? 'run' : ins.status === 'POPULATED' ? 'prompt' : 'skip',
    skippable: ins.status !== 'MISSING',
    allowed_actions: ins.status === 'POPULATED' ? ['overwrite', 'keep'] : ['run', 'skip'],
    decision_class: ins.status === 'POPULATED' ? 'init.task_decision' : undefined,
  };
}

function buildProjectTasks(
  inspections: Inspection[],
  mode: InitMode,
  materializedAdapters: string[],
  adapterName: string,
): InitTask[] {
  const tasks: InitTask[] = [];
  const add = (t: InitTask) => tasks.push(t);

  const ins1 = inspections.find(i => i.index === 1);
  if (ins1) {
    const cfgFields = ensureConfigTaskFields(ins1);
    add({
      id: 'ensure-config',
      title: 'framework.config.json',
      category: 'config',
      scope: 'project',
      deps: [],
      ...cfgFields,
      inspection_index: 1,
      target_path: ins1.target_path,
    });
  }

  if (mode === 'update' && ins1) {
    if ((ins1.missing_keys?.length ?? 0) > 0) {
      add({
        id: 'backfill-config',
        title: '字段级补缺 merge-framework-config',
        category: 'config',
        scope: 'project',
        deps: ['ensure-config'],
        status: 'needed',
        default_action: 'run',
        skippable: true,
        allowed_actions: ['run', 'skip'],
      });
    }
    if ((ins1.migration_keys?.length ?? 0) > 0) {
      add({
        id: 'migrate-config',
        title: 'config 迁移规则（含 personal 外迁）',
        category: 'config',
        scope: 'project',
        deps: ['ensure-config'],
        status: 'needed',
        default_action: 'run',
        skippable: false,
        allowed_actions: ['run'],
      });
    }
    if ((ins1.confirm_keys?.length ?? 0) > 0) {
      add({
        id: 'confirm-fields',
        title: '行为级 confirm 字段',
        category: 'config',
        scope: 'project',
        deps: ['ensure-config'],
        status: 'needed',
        default_action: 'prompt',
        skippable: true,
        allowed_actions: ['run', 'skip'],
        decision_class: 'init.task_decision',
      });
    }
  }

  for (const ins of inspections.filter(i => i.index === 2)) {
    add({
      id: `materialize-adapter-file:${normalizeTargetRel(ins.target_path)}`,
      title: ins.target_path,
      category: 'adapter-entry',
      scope: 'project',
      deps: ['ensure-config'],
      status: inspectionToStatus(ins),
      default_action: ins.status === 'POPULATED' ? 'prompt' : ins.status === 'MISSING' ? 'run' : 'skip',
      skippable: ins.status !== 'MISSING',
      allowed_actions: ins.status === 'POPULATED' ? ['overwrite', 'keep'] : ['run', 'skip'],
      decision_class: ins.status === 'POPULATED' ? 'init.task_decision' : undefined,
      inspection_index: 2,
      target_path: ins.target_path,
      params: { adapter: adapterName },
    });
  }

  for (const ins of inspections.filter(i => i.index === 3)) {
    const policy = ins.update_policy ?? 'prompt_if_changed';
    if (policy === 'auto_overwrite') {
      add({
        id: `sync-auto-overwrite:${normalizeTargetRel(ins.target_path)}`,
        title: ins.target_path,
        category: 'adapter-template-sync',
        scope: 'project',
        deps: ['ensure-config'],
        status: inspectionToStatus(ins),
        default_action: 'run',
        skippable: false,
        allowed_actions: ['run'],
        inspection_index: 3,
        target_path: ins.target_path,
        params: { adapter: adapterName, update_policy: 'auto_overwrite' },
      });
    } else {
      add({
        id: `materialize-adapter-file:${normalizeTargetRel(ins.target_path)}`,
        title: ins.target_path,
        category: 'adapter-template',
        scope: 'project',
        deps: ['ensure-config'],
        status: inspectionToStatus(ins),
        default_action: ins.status === 'POPULATED' ? 'prompt' : ins.status === 'MISSING' ? 'run' : 'skip',
        skippable: ins.status !== 'MISSING',
        allowed_actions: ins.status === 'POPULATED' ? ['overwrite', 'keep'] : ['run', 'skip'],
        decision_class: ins.status === 'POPULATED' ? 'init.task_decision' : undefined,
        inspection_index: 3,
        target_path: ins.target_path,
        params: { adapter: adapterName },
      });
    }
  }

  for (const task of buildMaterializeAdapterTasks(materializedAdapters)) {
    add(task);
  }

  const docIndices = [4, 5, 6, 7, 8];
  for (const idx of docIndices) {
    const ins = inspections.find(i => i.index === idx);
    if (!ins) continue;
    const idMap: Record<number, string> = {
      4: 'write-architecture',
      5: 'ensure-catalog',
      6: 'ensure-glossary',
      7: 'ensure-glossary-seed',
      8: 'ensure-features-dir',
    };
    add({
      id: idMap[idx]!,
      title: ins.target_path,
      category: 'docs',
      scope: 'project',
      deps: ['ensure-config'],
      status: inspectionToStatus(ins),
      default_action: ins.status === 'MISSING' ? 'run' : 'skip',
      skippable: true,
      allowed_actions: ['run', 'skip'],
      inspection_index: idx,
      target_path: ins.target_path,
    });
  }

  add({
    id: 'cleanup-deprecated',
    title: 'deprecated adapter artifacts backup_delete',
    category: 'mechanism',
    scope: 'project',
    deps: ['ensure-config'],
    status: mode === 'update' ? 'needed' : 'satisfied',
    default_action: mode === 'update' ? 'run' : 'skip',
    skippable: true,
    allowed_actions: ['run', 'skip'],
  });

  const ins9 = inspections.find(i => i.index === 9);
  add({
    id: 'harness-install',
    title: 'framework/harness npm install',
    category: 'mechanism',
    scope: 'project',
    deps: [],
    status: ins9?.status === 'MISSING' ? 'needed' : 'satisfied',
    default_action: ins9?.status === 'MISSING' ? 'run' : 'skip',
    skippable: true,
    allowed_actions: ['run', 'skip'],
    inspection_index: 9,
  });

  add({
    id: 'run-global-phases',
    title: 'catalog / glossary / docs 全局 phase',
    category: 'verify',
    scope: 'project',
    deps: ['harness-install', 'ensure-config'],
    status: 'needed',
    default_action: 'run',
    skippable: false,
    allowed_actions: ['run'],
  });

  return tasks;
}

function buildPersonalTasks(materializedAdapters: string[]): InitTask[] {
  return [
    {
      id: 'assert-active-adapter-materialized',
      title: '只读校验 active adapter 产物已物化',
      category: 'personal',
      scope: 'personal',
      deps: [],
      status: 'needed',
      default_action: 'run',
      skippable: false,
      allowed_actions: ['run'],
    },
    {
      id: 'record-adapter',
      title: '选择 active adapter（framework.local.json）',
      category: 'personal',
      scope: 'personal',
      deps: ['assert-active-adapter-materialized'],
      status: 'needed',
      default_action: 'prompt',
      skippable: false,
      allowed_actions: ['run'],
      decision_class: 'setup.adapter',
      params: { materialized_adapters: materializedAdapters },
    },
    {
      id: 'detect-deveco',
      title: '探测 DevEco 安装路径候选',
      category: 'personal',
      scope: 'personal',
      deps: ['record-adapter'],
      status: 'needed',
      default_action: 'prompt',
      skippable: true,
      allowed_actions: ['run', 'skip'],
      decision_class: 'setup.deveco_path',
    },
    {
      id: 'record-deveco-path',
      title: '记录 DevEco 路径到 framework.local.json',
      category: 'personal',
      scope: 'personal',
      deps: ['detect-deveco'],
      status: 'needed',
      default_action: 'run',
      skippable: true,
      allowed_actions: ['run', 'skip'],
    },
  ];
}

export interface PlanProbeOptions {
  projectRoot: string;
  scope: TaskScope;
  adapter?: string;
}

/** 项目 init 探测/物化 adapter hint：禁止 personal local 覆盖 */
export function resolveProjectInitAdapterHint(
  sources: FrameworkConfigWithSources,
  cliAdapter?: string,
): string {
  const fromCli = cliAdapter?.trim();
  if (fromCli) return fromCli;

  const raw = sources.projectRaw;
  const fromMaterialized = Array.isArray(raw?.materialized_adapters)
    ? raw!.materialized_adapters.filter((a): a is string => typeof a === 'string' && a.trim().length > 0)
    : [];
  if (fromMaterialized.length > 0) return fromMaterialized[0]!.trim();

  const legacy =
    typeof raw?.agent_adapter === 'string' ? raw.agent_adapter.trim() : '';
  if (legacy) return legacy;

  return 'generic';
}

function buildMaterializeAdapterTasks(materializedAdapters: string[]): InitTask[] {
  const seen = new Set<string>();
  const out: InitTask[] = [];
  for (const raw of materializedAdapters) {
    const adapterName = raw.trim();
    if (!adapterName || seen.has(adapterName)) continue;
    seen.add(adapterName);
    out.push({
      id: `materialize-adapter:${adapterName}`,
      title: `同步已选 adapter bundle: ${adapterName}（幂等）`,
      category: 'adapter-bundle',
      scope: 'project',
      deps: ['ensure-config'],
      status: 'needed',
      default_action: 'run',
      skippable: false,
      allowed_actions: ['run'],
      params: { adapter: adapterName },
    });
  }
  return out;
}

/** S2 context / configWritePayload 中的 materialized_adapters（S3 执行 SSOT） */
export function resolveMaterializedAdaptersFromExecutionContext(
  ctx?: Partial<{ materializedAdapters?: string[]; configWritePayload?: Record<string, unknown> }>,
): string[] | undefined {
  return resolveMaterializedAdaptersFromContext(ctx);
}

/** 用 S2 选定的 adapter 清单替换 plan 中的 materialize-adapter:* 任务 */
function applyMaterializedAdaptersToProjectPlan(
  plan: InitTaskPlan,
  materializedAdapters: string[],
): InitTaskPlan {
  if (plan.scope !== 'project') return plan;
  const bundleTasks = buildMaterializeAdapterTasks(materializedAdapters);
  if (bundleTasks.length === 0) return plan;

  const withoutBundle = plan.tasks.filter(t => !t.id.startsWith('materialize-adapter:'));
  const insertBeforeIdx = withoutBundle.findIndex(
    t => t.id.startsWith('write-architecture') || t.id === 'harness-install' || t.category === 'docs',
  );
  const idx = insertBeforeIdx >= 0 ? insertBeforeIdx : withoutBundle.length;
  return {
    ...plan,
    tasks: [
      ...withoutBundle.slice(0, idx),
      ...bundleTasks,
      ...withoutBundle.slice(idx),
    ],
  };
}

function materializeAdapterTaskIds(plan: InitTaskPlan): string[] {
  return plan.tasks
    .filter(t => t.category.startsWith('adapter-'))
    .map(t => t.id);
}

export interface PrepareInitExecutionPlanResult {
  plan: InitTaskPlan;
  /** 只剥离 S1 实际出现且 S3 已无对应写入目标的适配器任务。 */
  staleMaterializeTaskIds: string[];
}

/**
 * S3 执行专用：probe 保持只读；若 context 含 S2 materialized 选择则增强 plan，并返回 stale 物化 task 白名单。
 */
export function prepareInitExecutionPlanWithStaleIds(
  options: PlanProbeOptions,
  executionContext?: Partial<{ materializedAdapters?: string[]; configWritePayload?: Record<string, unknown> }>,
): PrepareInitExecutionPlanResult {
  if (options.scope !== 'project') {
    return { plan: probeInitTaskPlan(options), staleMaterializeTaskIds: [] };
  }

  const adapters = resolveMaterializedAdaptersFromExecutionContext(executionContext);
  if (!adapters?.length) {
    return { plan: probeInitTaskPlan(options), staleMaterializeTaskIds: [] };
  }

  const s1Plan = probeInitTaskPlan(options);
  const hint = options.adapter?.trim();
  const adapter = hint && adapters.includes(hint) ? hint : adapters[0];
  const probedForExec = probeInitTaskPlan({ ...options, adapter });
  const plan = applyMaterializedAdaptersToProjectPlan(probedForExec, adapters);
  const s3Ids = new Set(materializeAdapterTaskIds(plan));
  const staleMaterializeTaskIds = materializeAdapterTaskIds(s1Plan).filter(id => !s3Ids.has(id));

  return { plan, staleMaterializeTaskIds };
}

/**
 * S3 执行专用：probe 保持只读；若 context 含 S2 materialized 选择则增强 plan。
 * 已选择的 adapter 同时约束项目 CREATE 和 UPDATE 的逐文件计划。
 */
export function prepareInitExecutionPlan(
  options: PlanProbeOptions,
  executionContext?: Partial<{ materializedAdapters?: string[]; configWritePayload?: Record<string, unknown> }>,
): InitTaskPlan {
  return prepareInitExecutionPlanWithStaleIds(options, executionContext).plan;
}

/** 纯只读探测：不调用 mechanism sync / deprecated cleanup；不读写宿主 SCM 配置 */
export function probeInitTaskPlan(options: PlanProbeOptions): InitTaskPlan {
  const { projectRoot, scope } = options;
  const cfgSources = loadFrameworkConfigWithSources(projectRoot);
  const adapterHint =
    scope === 'personal'
      ? options.adapter?.trim() ||
        cfgSources.config.agent_adapter ||
        (typeof cfgSources.projectRaw?.agent_adapter === 'string'
          ? cfgSources.projectRaw.agent_adapter.trim()
          : '') ||
        'generic'
      : resolveProjectInitAdapterHint(cfgSources, options.adapter);

  const probe = runInitProbe({ projectRoot, adapterHint });
  const { mode, inspections, framework_identity } = probe;

  const materialized =
    scope === 'personal'
      ? cfgSources.config.materialized_adapters?.length
        ? cfgSources.config.materialized_adapters
        : [adapterHint]
      : resolveProjectMaterializedAdapters(cfgSources, adapterHint);

  const probeFrameworkRoot = resolveProbeFrameworkRoot(projectRoot, path.join(__dirname, '..', '..'));
  let tasks =
    scope === 'personal'
      ? buildPersonalTasks(materialized)
      : buildProjectTasks(inspections, mode, materialized, adapterHint);

  if (scope === 'project' && mode === 'update') {
    const cleanupAdapters = resolveMaterializedAdaptersForCleanup(
      { materializedAdapters: materialized }, cfgSources.config, cfgSources, probeFrameworkRoot,
    );
    const presence = detectLegacySkillBridgePresence(projectRoot, cfgSources.config, cleanupAdapters);
    const hints = [
      ...(presence.count > 0 ? [`发现 ${presence.count} 处，S3 将 backup_delete`] : []),
      ...(presence.skipped.length > 0 ? [`${presence.skipped.length} 处路径无法探测，S3 将报告清理异常`] : []),
    ];
    if (hints.length > 0) {
      tasks = tasks.map(t =>
        t.id === 'cleanup-deprecated'
          ? { ...t, title: `deprecated + 遗留 skill 跳板 cleanup（${hints.join('；')}）` }
          : t,
      );
    }
  }

  const plan: InitTaskPlan = {
    schema_version: '1.0',
    scope,
    mode,
    generated_at: new Date().toISOString(),
    tasks,
    framework_identity,
  };

  if (scope === 'project') {
    plan.adapter_catalog = buildAdapterCatalogOrThrow(probeFrameworkRoot);
    plan.product_selection = probeProductSelectionDiagnostic(projectRoot);
  }

  return plan;
}

/**
 * t3（plan a7c3f9e2）：product 认可诊断（尽力而为——candidates 解析/profile 支持缺失时
 * 返回 null，由调用方省略该字段，不得阻塞 init 流程）。
 */
export function probeProductSelectionDiagnostic(projectRoot: string): InitProductSelectionDiagnostic | undefined {
  let candidates: string[];
  try {
    // eslint-disable-next-line @typescript-eslint/no-require-imports
    const runner = require('./hvigor-runner') as { listAvailableProducts?: (root: string) => string[] };
    if (typeof runner.listAvailableProducts !== 'function') return undefined;
    candidates = runner.listAvailableProducts(projectRoot);
  } catch {
    return undefined;
  }
  let currentValue: string | null = null;
  let confirmationStatus: InitProductSelectionDiagnostic['confirmation_status'] = 'no_preferred';
  try {
    const cfg = loadFrameworkConfigWithSources(projectRoot);
    const pref = cfg.config.toolchain?.preferredProduct;
    currentValue = typeof pref === 'string' && pref.trim() ? pref.trim() : null;
    if (currentValue) {
      // eslint-disable-next-line @typescript-eslint/no-require-imports
      const { loadLocalConfig } = require('./framework-local-config') as {
        loadLocalConfig: (root: string) => { toolchain?: { productSelection?: { confirmed?: { value?: string } } } } | null;
      };
      const confirmed = loadLocalConfig(projectRoot)?.toolchain?.productSelection?.confirmed;
      confirmationStatus = confirmed?.value === currentValue ? 'confirmed' : 'unconfirmed';
    }
  } catch {
    confirmationStatus = 'no_preferred';
  }
  return {
    current_value: currentValue,
    confirmation_status: confirmationStatus,
    candidates,
  };
}

export function planTasksNeedingPrompt(plan: InitTaskPlan): InitTask[] {
  return plan.tasks.filter(t => t.default_action === 'prompt' || t.status === 'drift');
}

export { inspectionsForInit034Prompt };
