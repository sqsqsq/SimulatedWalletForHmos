// ============================================================================
// init-task-planner.ts — readonly probe → InitTaskPlan DAG (SSOT)
// ============================================================================

import * as path from 'path';
import { isDeepStrictEqual } from 'util';

import {
  loadFrameworkConfigWithSources,
  type FrameworkConfigWithSources,
} from '../../config';
import { readProfile, usesDevecoToolchain } from '../../profile-loader';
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
import { prepareConfigWriteForTask, readExistingConfigFromDisk } from './config-builder';
import { mergeFrameworkConfig } from './config-field-merger';
import { initConfigPayload, readInitProjectFacts, type InitProjectChoices, type InitProjectFacts } from './init-project-facts';
import { cleanupRetired, EMPTY_DOC, previewTemplateWrites } from './init-task-executor';
import { resolveAllPersonalPrerequisites } from './phase-personal-prerequisites';
import {
  buildAdapterCatalogOrThrow,
  type AdapterCatalogEntry,
} from './adapter-catalog';
import { resolveProbeFrameworkRoot } from '../../repo-layout';
import { normalizeTargetRel, type SyncTemplateResult } from './init-sync-telemetry';

export { resolveProjectMaterializedAdapters } from './materialized-adapters-resolve';
export type { MaterializedAdaptersContext } from './materialized-adapters-resolve';

export type TaskScope = 'project' | 'personal';
/** satisfied=没有要做的事；needed=要写，且不会盖掉用户内容；drift=已有内容和新版不同，用户没同意前保留。 */
export type TaskStatus = 'satisfied' | 'needed' | 'drift';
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
  /** 写下去会盖掉用户内容，或现在写不了：原因和差异 */
  conflict?: { reason: string; diff?: string };
}

/** 这一轮实际会改动的文件。空数组就是已经和当前 framework 一致。 */
export interface InitChange {
  path: string;
  /** conflict 默认保持原样；remove 先备份再移除 */
  action: 'create' | 'update' | 'conflict' | 'remove';
  reason?: string;
  diff?: string;
}

/** 必须由用户回答的事。没有列出来的都不用问。 */
export interface InitQuestion {
  id: string;
  ask: string;
  options?: string[];
  paths?: string[];
}

export type { AdapterCatalogEntry } from './adapter-catalog';

export interface InitTaskPlan {
  schema_version: '1.0';
  scope: TaskScope;
  mode: InitMode;
  generated_at: string;
  /** project scope：平台、工程名及其依据，本轮客户端，要问的和要写的。可选以免破坏手写 plan fixture */
  project_profile?: InitProjectFacts['project_profile'];
  project_name?: InitProjectFacts['project_name'];
  materialized_adapters?: string[];
  questions?: InitQuestion[];
  changes?: InitChange[];
  tasks: InitTask[];
  profile_catalog?: InitProjectFacts['profile_catalog'];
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

/** 将要写入的配置，以及它和磁盘的关系。issue = 现在写不了的原因。 */
interface PlannedConfig {
  effective?: Record<string, unknown>;
  changed: boolean;
  issue?: string;
}

function planConfig(projectRoot: string, existing: Record<string, unknown> | undefined, payload: Record<string, unknown> | undefined): PlannedConfig {
  if (!payload) return { changed: !existing };
  try {
    const prepared = prepareConfigWriteForTask({ projectRoot, configWritePayload: payload }, 'overwrite');
    return { effective: mergeFrameworkConfig(existing ? payload : prepared).merged, changed: !isDeepStrictEqual(payload, existing) };
  } catch (error) {
    return { changed: true, issue: (error as Error).message };
  }
}

function ensureConfigTaskFields(mode: InitMode, config: PlannedConfig): Pick<
  InitTask,
  'status' | 'default_action' | 'skippable' | 'allowed_actions' | 'decision_class' | 'conflict'
> {
  if (config.issue && mode === 'update') {
    return {
      status: 'needed',
      default_action: 'prompt',
      skippable: false,
      allowed_actions: ['overwrite'],
      decision_class: 'init.task_decision',
      conflict: { reason: config.issue },
    };
  }
  return {
    status: config.changed ? 'needed' : 'satisfied',
    default_action: config.changed ? 'run' : 'skip',
    skippable: mode === 'update',
    allowed_actions: mode === 'update' ? ['overwrite', 'keep'] : ['run', 'skip'],
  };
}

function buildProjectTasks(
  inspections: Inspection[],
  mode: InitMode,
  materializedAdapters: string[],
  adapterName: string,
  config: PlannedConfig,
): InitTask[] {
  const tasks: InitTask[] = [];
  const add = (t: InitTask) => tasks.push(t);

  const ins1 = inspections.find(i => i.index === 1);
  if (ins1) {
    const cfgFields = ensureConfigTaskFields(mode, config);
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

  // 排在入口之前：入口会写明这些资料在不在，先建好就不用下一次再刷新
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
      // 架构说明和术语种子没有真实内容就不写，等具体任务用到再补
      default_action: ins.status === 'MISSING' && (idx === 8 || EMPTY_DOC[idMap[idx]!]) ? 'run' : 'skip',
      skippable: true,
      allowed_actions: ['run', 'skip'],
      inspection_index: idx,
      target_path: ins.target_path,
    });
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

function buildPersonalTasks(materializedAdapters: string[], needsDeveco: boolean): InitTask[] {
  const tasks: InitTask[] = [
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
  return needsDeveco ? tasks : tasks.filter(task => !task.id.includes('deveco'));
}

export interface PlanProbeOptions extends InitProjectChoices {
  projectRoot: string;
  scope: TaskScope;
  adapter?: string;
  /** 这次明确选定的客户端；不给就沿用项目配置里的清单 */
  materializedAdapters?: string[];
  /** 用户已同意换成新版的冲突文件 */
  overwritePaths?: string[];
  /** S2 已经定下的配置内容；给了就按它试算 */
  configWritePayload?: Record<string, unknown>;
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
  const configWritePayload = executionContext?.configWritePayload;
  if (!adapters?.length && !configWritePayload) {
    return { plan: probeInitTaskPlan(options), staleMaterializeTaskIds: [] };
  }

  const s1Plan = probeInitTaskPlan(options);
  const plan = probeInitTaskPlan({
    ...options,
    ...(adapters?.length ? { materializedAdapters: adapters } : {}),
    ...(configWritePayload ? { configWritePayload } : {}),
  });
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

/** 把试算结果落到对应任务上：没有差异就跳过，能安全写的直接写，会盖掉用户内容的留给用户决定。 */
function withPreview(task: InitTask, preview: Map<string, SyncTemplateResult>): InitTask {
  const result = task.target_path ? preview.get(normalizeTargetRel(task.target_path)) : undefined;
  if (!result) return task;
  const { decision_class: _asked, ...rest } = task;
  const mechanism = task.category === 'adapter-template-sync';
  if (result.effect === 'unchanged') return { ...rest, status: 'satisfied', default_action: mechanism ? 'run' : 'skip' };
  if (result.effect === 'created' || result.effect === 'updated') return { ...rest, status: 'needed', default_action: 'run' };
  return {
    ...task, status: 'drift', default_action: mechanism ? 'run' : 'prompt',
    conflict: { reason: result.reason ?? result.effect, ...(result.diff ? { diff: result.diff } : {}) },
  };
}

function describeChanges(
  tasks: InitTask[],
  preview: Map<string, SyncTemplateResult>,
  config: PlannedConfig,
  inspection: Inspection | undefined,
): InitChange[] {
  const cfg = tasks.find(task => task.id === 'ensure-config');
  const merges = [
    ...(inspection?.missing_keys?.length ? [`补缺 ${inspection.missing_keys.join('、')}`] : []),
    ...(inspection?.migration_keys?.length ? [`迁移 ${inspection.migration_keys.join('、')}`] : []),
  ];
  const changes: InitChange[] = [];
  if (config.issue) changes.push({ path: 'framework.config.json', action: 'conflict', reason: config.issue });
  else if (config.changed || merges.length) {
    changes.push({ path: 'framework.config.json', action: cfg?.skippable ? 'update' : 'create', ...(merges.length ? { reason: merges.join('；') } : {}) });
  }
  for (const [rel, result] of preview) {
    if (result.effect === 'unchanged' || result.effect === 'delegated') continue;
    changes.push({
      path: rel,
      action: result.effect === 'created' ? 'create' : result.effect === 'updated' ? 'update' : 'conflict',
      ...(result.reason ? { reason: result.reason } : {}),
      ...(result.diff ? { diff: result.diff } : {}),
    });
  }
  for (const task of tasks) {
    if (task.category === 'docs' && task.default_action === 'run' && task.target_path) changes.push({ path: task.target_path, action: 'create' });
  }
  return changes;
}

/** 纯只读探测：不调用 mechanism sync / deprecated cleanup；不读写宿主 SCM 配置 */
export function probeInitTaskPlan(options: PlanProbeOptions): InitTaskPlan {
  const { projectRoot, scope } = options;
  const existing = readExistingConfigFromDisk(projectRoot); // 配置读不成就停在这里，不当成新工程
  const probeFrameworkRoot = resolveProbeFrameworkRoot(projectRoot, path.join(__dirname, '..', '..'));
  const facts = scope === 'project' ? readInitProjectFacts(projectRoot, probeFrameworkRoot, existing, options) : undefined;
  const cfgSources = loadFrameworkConfigWithSources(projectRoot);
  const chosen = options.materializedAdapters?.length ? [...new Set(options.materializedAdapters)] : undefined;
  const hint = options.adapter?.trim();
  const adapterHint =
    scope === 'personal'
      ? hint ||
        cfgSources.config.agent_adapter ||
        (typeof cfgSources.projectRaw?.agent_adapter === 'string'
          ? cfgSources.projectRaw.agent_adapter.trim()
          : '') ||
        'generic'
      : chosen
        ? hint && chosen.includes(hint) ? hint : chosen[0]!
        : resolveProjectInitAdapterHint(cfgSources, options.adapter);

  const probe = runInitProbe({ projectRoot, adapterHint });
  const { mode, inspections, framework_identity } = probe;
  const base = { schema_version: '1.0' as const, scope, mode, generated_at: new Date().toISOString() };

  if (!facts) {
    const materialized = cfgSources.config.materialized_adapters?.length ? cfgSources.config.materialized_adapters : [adapterHint];
    return {
      ...base,
      tasks: buildPersonalTasks(materialized, resolveAllPersonalPrerequisites(projectRoot).has('deveco_toolchain')),
      framework_identity,
    };
  }

  const adapterCatalog = buildAdapterCatalogOrThrow(probeFrameworkRoot);
  const materialized = chosen ?? resolveProjectMaterializedAdapters(cfgSources, adapterHint);
  const unknown = (chosen ?? []).filter(name => !adapterCatalog.some(entry => entry.value === name));
  if (unknown.length) throw new Error(`没有这个客户端：${unknown.join('、')}。可选：${adapterCatalog.map(entry => entry.value).join('、')}`);

  const payload = options.configWritePayload ?? initConfigPayload(existing, facts, chosen ?? (existing ? [] : materialized));
  const questions: InitQuestion[] = [];
  if (!payload) {
    questions.push({
      id: 'init.project_profile', ask: `这个工程用哪个平台？${facts.project_profile.reason}。`,
      options: facts.profile_catalog.profiles.map(entry => `${entry.name}：${entry.display_name}`),
    });
  }
  const recorded = resolveMaterializedAdaptersFromContext({ configWritePayload: payload }) ?? (typeof existing?.agent_adapter === 'string' && existing.agent_adapter.trim());
  if (!chosen && (!existing || !recorded) && !options.configWritePayload) {
    questions.push({
      id: 'init.materialized_adapters', ask: '要给哪些客户端生成团队入口？可以多选。',
      options: adapterCatalog.map(entry => entry.value),
    });
  }

  const config = planConfig(projectRoot, existing, payload);
  let tasks = buildProjectTasks(inspections, mode, materialized, adapterHint, config);
  // 平台或客户端还没定时列不出准确的写入范围，答完再探测一次
  let changes: InitChange[] = [];
  if (questions.length === 0) {
    const preview = config.effective ? previewTemplateWrites({
      projectRoot, harnessRoot: path.join(probeFrameworkRoot, 'harness'), plan: { ...base, tasks },
      overwritePaths: options.overwritePaths,
    }, materialized, config.effective) : new Map<string, SyncTemplateResult>();
    const stray = config.effective ? (options.overwritePaths ?? []).filter(rel => !preview.has(normalizeTargetRel(rel))) : [];
    if (stray.length) throw new Error(`--overwrite 里的路径不归初始化管理：${stray.join('、')}。只能写 changes 里列为 conflict 的文件。`);
    tasks = tasks.map(task => withPreview(task, preview));
    changes = describeChanges(tasks, preview, config, inspections.find(ins => ins.index === 1));
    const conflicts = [...preview.values()].filter(result => result.effect === 'conflict').map(result => result.targetRel);
    if (conflicts.length) {
      questions.push({
        id: 'init.task_decision', paths: conflicts,
        ask: '这些文件和新版模板不同，也分不清有没有人改过。默认保持原样；要换成新版的，替换前会先备份。',
        options: ['保持原样', '备份后换成新版'],
      });
    }
  }

  if (mode === 'update') {
    const cleanupAdapters = resolveMaterializedAdaptersForCleanup(
      { materializedAdapters: materialized }, cfgSources.config, cfgSources, probeFrameworkRoot,
    );
    if (questions.every(question => question.id === 'init.task_decision')) {
      for (const item of cleanupRetired(projectRoot, cfgSources.config, cleanupAdapters, { stamp: '' }, true)) {
        if (item.status || changes.some(change => change.path === item.path)) continue;
        changes.push(item.kind === 'hook_registration'
          ? { path: item.path, action: 'update', reason: '移除退役脚本的注册，其余配置不动' }
          : { path: item.path, action: 'remove', reason: '新版不再使用' });
      }
    }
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

  const productSelection = facts.project_profile.name ? probeProductSelectionDiagnostic(projectRoot, facts.project_profile.name) : undefined;
  return {
    ...base,
    project_profile: facts.project_profile,
    project_name: facts.project_name,
    ...(questions.some(question => question.id === 'init.materialized_adapters') ? {} : { materialized_adapters: materialized }),
    questions,
    changes,
    tasks,
    framework_identity,
    profile_catalog: facts.profile_catalog,
    adapter_catalog: adapterCatalog,
    ...(productSelection ? { product_selection: productSelection } : {}),
  };
}

/**
 * t3（plan a7c3f9e2）：product 认可诊断（尽力而为——candidates 解析/profile 支持缺失时
 * 返回 null，由调用方省略该字段，不得阻塞 init 流程）。
 */
export function probeProductSelectionDiagnostic(projectRoot: string, profileName?: string): InitProductSelectionDiagnostic | undefined {
  let candidates: string[];
  try {
    // Product 只属于 DevEco 工具链；别的平台不列，免得出现一个无关的选择
    const needsProduct = profileName ? usesDevecoToolchain(readProfile(profileName))
      : resolveAllPersonalPrerequisites(projectRoot).has('deveco_toolchain');
    if (!needsProduct) return undefined;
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
  return plan.tasks.filter(t => t.default_action === 'prompt');
}

export { inspectionsForInit034Prompt };
