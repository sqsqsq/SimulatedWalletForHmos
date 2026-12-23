// ============================================================================
// init-task-executor.ts — InitTaskPlan 确定性任务执行（Side effects 仅在此）
// ============================================================================

import * as fs from 'fs';
import * as path from 'path';
import { spawnSync } from 'child_process';
import { isDeepStrictEqual } from 'util';

import { clearFrameworkConfigCache, loadFrameworkConfigWithSources, type FrameworkConfig } from '../../config';
import { __testing as checkInitTesting } from '../check-init';
import { detectScan } from '../detect-deveco';
import { ensurePersonalSetup } from './personal-setup-gate';
import { resolveAllPersonalPrerequisites } from './phase-personal-prerequisites';
import { prepareConfigWriteForTask, readExistingConfigFromDisk } from './config-builder';
import {
  applyConfirmFields,
  applyMigrations,
  mergeBackfillFields,
  detectMissingBackfillFields,
  detectPendingMigrations,
  buildLocalFromProjectLegacy,
  resolveProfileNameFromRaw,
} from './config-field-merger';
import { updateLocalConfig } from './framework-local-config';
import type { FrameworkLocalConfig } from './framework-local-config';
import type { InitTask, InitTaskPlan } from './init-task-planner';
import type { TaskDecision } from '../init-orchestrate';
import { applyLegacySkillBridgeCleanup, type BackupSession } from './legacy-skill-bridge-cleanup';
import { computeHooksConfigFileUpsert } from './hooks-config-upsert';
import { resolveMaterializedAdaptersForCleanup } from './materialized-adapters-resolve';
import type { CleanupEffects, CleanupResult } from './init-sync-telemetry';
import { detectRepoLayout } from '../../repo-layout';
import { materializeInlineSkillMarkdown, renderBridgeSkillStubMarkdown } from './materialize-agent-bundle-skills';
import { mergeEntry, renderEntry } from './managed-entry';
import { resolveSkillPath } from './resolve-skill-path';
import { legacyRenderEnvToTemplateVars } from './template-renderer';
import {
  aggregateFileEffects,
  buildOwnedByTaskSet,
  formatBundleSyncMessage,
  normalizeTargetRel,
  type FileEffects,
  type InitTaskExecutionResult,
  type SyncTemplateResult,
} from './init-sync-telemetry';

export type { FileEffects, InitTaskExecutionResult, SyncTemplateResult } from './init-sync-telemetry';
export { buildOwnedByTaskSet } from './init-sync-telemetry';

const {
  loadRawFrameworkConfig,
  loadAdapter,
  buildRenderEnv,
  renderTemplate,
  compareTextArtifact,
  unifiedDiffSummary,
  applyDeprecatedArtifactsCleanup,
  applyInitMechanismSync,
  applyGenericAdapterBundle,
  resolveBundleForInitInspect,
} = checkInitTesting;

export interface InitExecutionContext {
  projectRoot: string;
  harnessRoot: string;
  plan: InitTaskPlan;
  /** 项目 init 物化/渲染用的 adapter（非 personal active） */
  adapterName?: string;
  materializedAdapters?: string[];
  /** 用户已同意换成新版的冲突文件（工程根相对路径），替换前先备份 */
  overwritePaths?: string[];
  /** personal setup */
  activeAdapter?: string;
  devecoInstallPath?: string;
  confirmAnswers?: Record<string, boolean>;
  /** CREATE 模式 ensure-config：整文件 JSON（由 Skill 在 S2 收集后注入） */
  configWritePayload?: Record<string, unknown>;
  /** 文档内容（Skill S2 注入）。模块清单和术语表不给就写空的；架构说明和术语种子不给就不能写 */
  docWritePayload?: {
    architecture_md?: string;
    module_catalog?: string;
    glossary_yaml?: string;
    glossary_seed?: string;
  };
}

/** 模块清单和术语表空着也能用，由框架直接给；架构说明和术语种子要有真实内容才写，不塞占位文档。 */
export const EMPTY_DOC: Readonly<Record<string, string>> = {
  'ensure-catalog': 'schema_version: "1.0"\nmodules: []',
  'ensure-glossary': 'schema_version: "1.0"\nterms: []',
};

function configPath(projectRoot: string): string {
  return path.join(projectRoot, 'framework.config.json');
}

/** Design publication uses the same validated config payload, backup and write path as init. */
export function publishArchitectureRevision(projectRoot: string, architecture: Record<string, unknown>): void {
  const prepared = prepareConfigWriteForTask({ projectRoot, configWritePayload: { architecture } }, 'overwrite');
  writePreparedConfig(projectRoot, prepared);
}

/** 内容没变就不写，也不留一份没有意义的备份。 */
function writePreparedConfig(projectRoot: string, prepared: Record<string, unknown>): boolean {
  const cfgP = configPath(projectRoot);
  if (fs.existsSync(cfgP)) {
    if (isDeepStrictEqual(readExistingConfigFromDisk(projectRoot), JSON.parse(JSON.stringify(prepared)))) return false;
    backupFile(projectRoot, 'framework.config.json');
  }
  fs.writeFileSync(cfgP, `${JSON.stringify(prepared, null, 2)}\n`, 'utf-8');
  clearFrameworkConfigCache();
  return true;
}

function backupFile(projectRoot: string, rel: string): string {
  const stamp = new Date().toISOString().replace(/[:T]/g, '-').replace(/\.\d+Z$/, 'Z');
  const dst = path.join(projectRoot, '.framework-backup', stamp, rel);
  fs.mkdirSync(path.dirname(dst), { recursive: true });
  // 同一秒内再次备份同一个文件时，先存下的才是用户的原件
  if (!fs.existsSync(dst)) fs.copyFileSync(path.join(projectRoot, rel), dst);
  return path.relative(projectRoot, dst).replace(/\\/g, '/');
}

/** 旧配置把个人设置写在项目里，改写前先移到本机文件。本机已有的值才是正在用的，不覆盖。 */
function keepPersonalFields(projectRoot: string, projectConfig: unknown): boolean {
  const legacy = buildLocalFromProjectLegacy(projectConfig);
  if (!legacy) return false;
  const deveco = legacy.toolchain?.devEcoStudio;
  updateLocalConfig(projectRoot, (cur): FrameworkLocalConfig => ({
    ...cur,
    ...(legacy.agent_adapter && !cur.agent_adapter ? { agent_adapter: legacy.agent_adapter } : {}),
    ...(deveco ? { toolchain: { ...cur.toolchain, devEcoStudio: { ...deveco, ...cur.toolchain?.devEcoStudio } } } : {}),
  }));
  return true;
}

function resolvePrimaryAdapter(ctx: InitExecutionContext): string {
  if (ctx.adapterName?.trim()) return ctx.adapterName.trim();
  if (ctx.materializedAdapters?.length) return ctx.materializedAdapters[0]!;
  const sources = loadFrameworkConfigWithSources(ctx.projectRoot);
  const fromProject = Array.isArray(sources.projectRaw?.materialized_adapters)
    ? sources.projectRaw!.materialized_adapters.filter(
        (a): a is string => typeof a === 'string' && a.trim().length > 0,
      )
    : [];
  if (fromProject.length > 0) return fromProject[0]!.trim();
  if (ctx.plan.scope === 'project') {
    const legacy =
      typeof sources.projectRaw?.agent_adapter === 'string'
        ? sources.projectRaw.agent_adapter.trim()
        : '';
    return legacy || 'generic';
  }
  return sources.config.agent_adapter ?? 'generic';
}

/**
 * S3 preflight 用只读校验（第九轮 codex P1：executor throw 只能保证"hooks 任务自身失败"，
 * 完整 plan 里 commands/rules 等前置任务可能已先写盘——不兼容必须在 preflight 拦下，
 * 保证整个工程零写盘；executor throw 保留为第二道防线）。
 * 纯读：加载 adapter 描述符 + 对每个 structured_upsert 目标 dry-run upsert；返回问题清单
 * （空=可安全执行）。adapter/配置解析失败按"无问题"返回——preflight 保持宽容，缺上下文
 * 时由执行器兜底，不额外造阻断面。
 */
export function preflightValidateHooksConfigTargets(
  projectRoot: string,
  ctxLike?: { adapterName?: string; materializedAdapters?: string[] },
): Array<{ adapterName: string; targetRel: string; note: string }> {
  try {
    const pseudoCtx = {
      projectRoot,
      harnessRoot: '',
      plan: { schema_version: '1.0', scope: 'project', mode: 'update', generated_at: '', tasks: [] },
      adapterName: ctxLike?.adapterName,
      materializedAdapters: ctxLike?.materializedAdapters,
    } as InitExecutionContext;
    // 校验实际会写的包。显式项目选择优先于磁盘中升级前的 adapter 列表。
    const names = new Set<string>();
    const add = (n?: string | null) => {
      const t = (n ?? '').trim();
      if (t) names.add(t);
    };
    for (const n of ctxLike?.materializedAdapters ?? []) add(n);
    if (!names.size) {
      add(ctxLike?.adapterName);
      const sources = loadFrameworkConfigWithSources(projectRoot);
      if (Array.isArray(sources.projectRaw?.materialized_adapters)) {
        for (const n of sources.projectRaw!.materialized_adapters) {
          if (typeof n === 'string') add(n);
        }
      }
    }
    if (names.size === 0) add(resolvePrimaryAdapter(pseudoCtx));

    const problems: Array<{ adapterName: string; targetRel: string; note: string }> = [];
    const seenTargets = new Set<string>();
    const frameworkRoot = detectRepoLayout(__dirname).frameworkRoot;
    for (const adapterName of names) {
      let adapter: ReturnType<typeof loadAdapter>;
      try {
        ({ adapter } = loadInspectorEnv(pseudoCtx, adapterName));
      } catch {
        continue; // 单个 adapter 装载失败不影响其余 adapter 的校验（宽容口径不变）
      }
      for (const f of adapter.templateFiles) {
        if (f.kind !== 'structured_upsert') continue;
        const tplAbs = path.join(frameworkRoot, f.templateRel);
        if (!fs.existsSync(tplAbs)) continue; // 模板缺失归 template_files_resolvable
        const targetRel = f.targetRel.replace(/\\/g, '/');
        if (seenTargets.has(targetRel)) continue;
        const tgAbs = path.join(projectRoot, f.targetRel);
        const upsert = computeHooksConfigFileUpsert(tgAbs, fs.readFileSync(tplAbs, 'utf-8'), projectRoot);
        if (upsert.status === 'invalid_json' || upsert.status === 'invalid_schema') {
          seenTargets.add(targetRel);
          problems.push({ adapterName, targetRel, note: upsert.note ?? upsert.status });
        }
      }
    }
    return problems;
  } catch {
    return [];
  }
}

/** planned：还没写盘的配置，S1 试算时用它代替磁盘内容。 */
function loadInspectorEnv(ctx: InitExecutionContext, adapterName: string, planned?: Record<string, unknown>) {
  const rawCfg = loadRawFrameworkConfig(ctx.projectRoot, planned);
  const adapter = loadAdapter(adapterName);
  if (adapter.name === 'generic') {
    const bundle = resolveBundleForInitInspect('generic', rawCfg, ctx.projectRoot);
    if (bundle) applyGenericAdapterBundle(adapter, bundle);
  }
  const renderEnv = buildRenderEnv(rawCfg, adapter, ctx.projectRoot);
  return { rawCfg, adapter, renderEnv };
}

function frameworkRootFromCtx(ctx: InitExecutionContext): string {
  return detectRepoLayout(ctx.harnessRoot).frameworkRoot;
}

/** structured_upsert 目标非法时任务必须 failed（第八轮 P1-1），三条写盘路径共用同一防线 */
function throwIfBlocked(results: SyncTemplateResult[]): void {
  const blocked = results.filter(r => r.effect === 'blocked');
  if (blocked.length > 0) {
    throw new Error(
      `hooks_config 目标不可安全合并（framework 不整文件覆盖宿主共享配置），守卫未安装：` +
      blocked.map(b => b.targetRel).join('、') +
      '——请人工修复目标文件（JSON 合法、hooks 为对象、受管 event 为数组）后重跑 init。',
    );
  }
}

/**
 * 第十一轮 codex P2：第二道防线也须整任务零写盘——materialize 批量写盘前先只读
 * dry-run 全部 structured_upsert 目标，有 blocked 直接 fail，不让同任务内 commands/
 * rules 等文件先落盘（preflight 被绕过/直调 executeInitTask 时的兜底）。
 */
function assertStructuredUpsertTargetsMergeable(
  ctx: InitExecutionContext,
  adapter: ReturnType<typeof loadAdapter>,
): void {
  const fwRoot = frameworkRootFromCtx(ctx);
  const blocked: SyncTemplateResult[] = [];
  for (const f of adapter.templateFiles) {
    if (f.kind !== 'structured_upsert') continue;
    const tplAbs = path.join(fwRoot, f.templateRel);
    if (!fs.existsSync(tplAbs)) continue; // 模板缺失由 syncTemplateTarget 报错口径处理
    const tgAbs = path.join(ctx.projectRoot, f.targetRel);
    const upsert = computeHooksConfigFileUpsert(tgAbs, fs.readFileSync(tplAbs, 'utf-8'), ctx.projectRoot);
    if (upsert.status === 'invalid_json' || upsert.status === 'invalid_schema') {
      blocked.push({ targetRel: normalizeTargetRel(f.targetRel), effect: 'blocked' });
    }
  }
  throwIfBlocked(blocked);
}

function syncResultToMessage(result: SyncTemplateResult): string {
  switch (result.effect) {
    case 'created':
    case 'updated':
      return `已写入 ${result.targetRel}${result.backup ? `（原文件备份 ${result.backup}）` : ''}`;
    case 'unchanged':
      return `${result.targetRel} 已对齐，跳过`;
    case 'delegated':
      return `${result.targetRel} 由 per-file 任务管理，跳过`;
    case 'blocked':
      return `${result.targetRel} 目标不可安全合并，已拒绝改写`;
    case 'conflict':
      return `${result.targetRel} 保持原样：${result.reason}`;
    default:
      return result.targetRel;
  }
}

function executionFromSyncResult(result: SyncTemplateResult): InitTaskExecutionResult {
  return {
    message: syncResultToMessage(result),
    file_results: [result],
    file_effects: aggregateFileEffects([result]),
  };
}

/** 换包时留在 .framework-backup 里的旧 framework，新的在前。它们能证明一份旧文件没人改过。 */
function formerFrameworkRoots(projectRoot: string): string[] {
  const dir = path.join(projectRoot, '.framework-backup');
  if (!fs.existsSync(dir)) return [];
  return fs.readdirSync(dir).sort().reverse()
    .map(name => path.join(dir, name, 'framework'))
    .filter(root => fs.existsSync(path.join(root, 'agents')));
}

/** 同一个文件由各份旧 framework 生成时的样子（当时它就在 framework/）；旧包里没有这份模板就略过。 */
function formerContents(projectRoot: string, render: (root: string) => string): string[] {
  return formerFrameworkRoots(projectRoot).flatMap(root => {
    const kept = path.relative(projectRoot, root).split(path.sep).join('/');
    try { return [render(root).split(kept).join('framework')]; } catch { return []; }
  });
}

/**
 * 把一个模板落到工程里。dryRun 只回答会发生什么。
 * 和新版不同、又对不上任何一份旧模板的文件算 conflict：原样保留，除非用户已同意替换（替换前先备份）。
 */
function syncTemplateTarget(
  ctx: InitExecutionContext,
  env: ReturnType<typeof loadInspectorEnv>,
  targetRel: string,
  options: { ownedByTask?: Set<string>; dryRun?: boolean; overwrite?: boolean } = {},
): SyncTemplateResult {
  const { adapter, rawCfg, renderEnv } = env;
  const norm = normalizeTargetRel(targetRel);
  if (options.ownedByTask?.has(norm)) {
    return { targetRel: norm, effect: 'delegated' };
  }

  const file = adapter.templateFiles.find(f => normalizeTargetRel(f.targetRel) === norm)
    ?? (adapter.entryFile && normalizeTargetRel(adapter.entryFile.targetRel) === norm
      ? adapter.entryFile
      : null);
  if (!file) {
    throw new Error(`adapter 模板列表中未找到 target: ${targetRel}`);
  }
  const fwRoot = frameworkRootFromCtx(ctx);
  const tplAbs = path.join(fwRoot, file.templateRel);
  const tgAbs = path.join(ctx.projectRoot, file.targetRel);
  if (!fs.existsSync(tplAbs)) {
    throw new Error(`模板缺失: ${file.templateRel}`);
  }
  const overwrite = options.overwrite || ctx.overwritePaths?.some(rel => normalizeTargetRel(rel) === norm);
  const write = (content: string, replacesUserContent = false): string | undefined => {
    if (options.dryRun) return undefined;
    const backup = replacesUserContent ? backupFile(ctx.projectRoot, norm) : undefined;
    fs.mkdirSync(path.dirname(tgAbs), { recursive: true });
    fs.writeFileSync(tgAbs, content, 'utf-8');
    return backup;
  };

  // 第十轮 codex P1：materialize-adapter(-file) 任务也经本函数写盘——structured_upsert
  // 目标必须走结构化合并（与 applyInitMechanismSync 同语义），否则 secondary adapter
  // 物化时宿主共享 hooks.json 会被当普通字节整文件覆盖。
  if (file.kind === 'structured_upsert') {
    const upsert = computeHooksConfigFileUpsert(tgAbs, fs.readFileSync(tplAbs, 'utf-8'), ctx.projectRoot);
    if (upsert.status === 'invalid_json' || upsert.status === 'invalid_schema') {
      return { targetRel: norm, effect: 'blocked', reason: upsert.note ?? upsert.status };
    }
    if (upsert.status !== 'unchanged') write(upsert.nextText!);
    return { targetRel: norm, effect: upsert.status };
  }

  const current = fs.existsSync(tgAbs) ? fs.readFileSync(tgAbs, 'utf-8') : undefined;
  if (file.kind === 'rendered') {
    if (!renderEnv) {
      throw new Error('CREATE 模式缺少 renderEnv，无法渲染模板');
    }
    const rendered = renderEntry(fs.readFileSync(tplAbs, 'utf-8'), legacyRenderEnvToTemplateVars(renderEnv));
    const merged = mergeEntry(current, rendered, {
      overwrite,
      former: () => formerContents(ctx.projectRoot, root => renderTemplate(
        fs.readFileSync(path.join(root, file.templateRel), 'utf-8'),
        buildRenderEnv(rawCfg, adapter, ctx.projectRoot, root)!,
      )),
    });
    if (merged.effect === 'conflict') {
      return { targetRel: norm, effect: 'conflict', reason: merged.reason, diff: unifiedDiffSummary(rendered, current!) };
    }
    const backup = merged.effect === 'unchanged' ? undefined : write(merged.content, merged.replaced);
    return { targetRel: norm, effect: merged.effect, ...(backup ? { backup } : {}) };
  }

  const render = (root: string): string => {
    if (file.kind === 'materialized' && file.skillDir) {
      return materializeInlineSkillMarkdown(root, file.skillDir, { projectRoot: ctx.projectRoot, stubTargetRelPosix: norm });
    }
    if (file.origin.includes('skill_bridge') && norm.endsWith('goal-mode/SKILL.md')) {
      return renderBridgeSkillStubMarkdown('goal-mode', norm, resolveSkillPath(root, 'goal-mode').skillMdRepoRel, root);
    }
    return fs.readFileSync(path.join(root, file.templateRel), 'utf-8');
  };
  const wanted = render(fwRoot);
  if (current === undefined) {
    write(wanted);
    return { targetRel: norm, effect: 'created' };
  }
  const same = (content: string): boolean => compareTextArtifact(content, current).kind !== 'content_different';
  if (same(wanted)) {
    return { targetRel: norm, effect: 'unchanged' };
  }
  const untouched = formerContents(ctx.projectRoot, render).some(same);
  if (!untouched && file.update_policy !== 'auto_overwrite' && !overwrite) {
    return { targetRel: norm, effect: 'conflict', reason: '和新版模板不同，也对不上旧模板，可能有人改过', diff: unifiedDiffSummary(wanted, current) };
  }
  const backup = write(wanted, !untouched);
  return { targetRel: norm, effect: 'updated', ...(backup ? { backup } : {}) };
}

/** S1 用：按将要写入的配置，把所选客户端的每个文件都算一遍，不落盘。共用同一个入口文件的客户端只算一次。 */
export function previewTemplateWrites(
  ctx: InitExecutionContext,
  adapters: readonly string[],
  config: Record<string, unknown>,
): Map<string, SyncTemplateResult> {
  const results = new Map<string, SyncTemplateResult>();
  for (const name of adapters) {
    const env = loadInspectorEnv(ctx, name, config);
    for (const file of [env.adapter.entryFile, ...env.adapter.templateFiles]) {
      const rel = file && normalizeTargetRel(file.targetRel);
      if (rel && !results.has(rel)) results.set(rel, syncTemplateTarget(ctx, env, rel, { dryRun: true }));
    }
  }
  return results;
}

/** 移除新版不再使用的入口和脚本，先备份。dryRun 只列出会动哪些，不写盘。 */
export function cleanupRetired(
  projectRoot: string,
  config: FrameworkConfig,
  adapters: readonly string[],
  backupSession: BackupSession,
  dryRun = false,
): CleanupResult[] {
  const results: CleanupResult[] = [];
  for (const name of adapters) {
    try {
      const { cleaned, blocked, warnings } = applyDeprecatedArtifactsCleanup(
        projectRoot, loadAdapter(name), 'update',
        { backupSession, dryRun, targetRoot: name === 'generic' ? config.paths.agent_bundle_root : undefined },
      );
      for (const item of cleaned) {
        results.push({
          path: item.path, backup_path: item.backup_path ?? undefined,
          kind: item.action === 'remove_hook_registration' ? 'hook_registration' : 'deprecated_artifact',
          adapter: name,
        });
      }
      for (const item of blocked) {
        results.push({ path: item.path, kind: 'deprecated_artifact', adapter: name, status: 'blocked', message: item.reason });
      }
      for (const item of warnings) {
        results.push({ path: item.path, kind: 'deprecated_artifact', adapter: name, status: 'warning', message: item.reason });
      }
    } catch (e) {
      results.push({ path: name, kind: 'deprecated_artifact', adapter: name, status: 'failed', message: (e as Error).message });
    }
    // 一个 adapter 的注册配置损坏，不妨碍其旧跳板或其他 adapter 的安全清理。
    try {
      results.push(...applyLegacySkillBridgeCleanup({
        projectRoot, materializedAdapters: [name], mode: 'update', config, backupSession, dryRun,
      }).cleaned);
    } catch (e) {
      results.push({ path: name, kind: 'legacy_skill_bridge', adapter: name, status: 'failed', message: (e as Error).message });
    }
  }
  return results;
}

/** 只做 passes 点名的那几步。补缺时顺手做了迁移，个人设置就会从项目配置里消失却没写进个人配置。 */
function writeConfigMerge(
  projectRoot: string,
  confirmAnswers: Record<string, boolean>,
  passes: { backfill?: boolean; migration?: boolean; confirm?: boolean },
): string {
  const cfgP = configPath(projectRoot);
  if (!fs.existsSync(cfgP)) {
    throw new Error('framework.config.json 不存在，无法 merge');
  }
  const raw = JSON.parse(fs.readFileSync(cfgP, 'utf-8'));
  const profileName = resolveProfileNameFromRaw(raw);
  const { merged: filled, report: backfillReport } = passes.backfill
    ? mergeBackfillFields(raw, profileName) : { merged: raw, report: { appliedFields: [] } };
  const { merged: migrated, report: migrationReport } = passes.migration
    ? applyMigrations(filled) : { merged: filled, report: { appliedMigrations: [] } };
  const { merged, report: confirmReport } = passes.confirm
    ? applyConfirmFields(migrated, confirmAnswers) : { merged: migrated, report: { appliedFields: [] } };
  const mergedText = `${JSON.stringify(merged, null, 2)}\n`;
  const onDisk = fs.readFileSync(cfgP, 'utf-8');
  if (onDisk === mergedText) {
    return 'config 已与 merge 结果一致，跳过写入';
  }
  const parts: string[] = [];
  if (passes.backfill) parts.push(`backfill=${backfillReport.appliedFields.length}`);
  if (passes.migration) parts.push(`migration=${migrationReport.appliedMigrations.length}`);
  if (passes.confirm) parts.push(`confirm=${confirmReport.appliedFields.length}`);
  const backupRel = backupFile(projectRoot, 'framework.config.json');
  fs.writeFileSync(cfgP, mergedText, 'utf-8');
  clearFrameworkConfigCache();
  return `已 merge 写回 framework.config.json（${parts.join(', ')}；备份 ${backupRel}）`;
}

function runHarnessInstall(harnessRoot: string): string {
  const r = spawnSync('npm', ['install'], {
    windowsHide: true,
    cwd: harnessRoot,
    shell: true,
    encoding: 'utf-8',
  });
  if (r.status !== 0) {
    throw new Error(`npm install 失败（exit ${r.status}）: ${r.stderr || r.stdout}`);
  }
  return 'framework/harness npm install 完成';
}

function runGlobalPhases(harnessRoot: string, projectRoot: string): string {
  const phases = ['catalog', 'glossary', 'docs'];
  const notes: string[] = [];
  for (const phase of phases) {
    const r = spawnSync(
      'npx',
      ['ts-node', 'harness-runner.ts', '--phase', phase, '--feature', '_global'],
      {
        windowsHide: true,
        cwd: harnessRoot,
        shell: true,
        encoding: 'utf-8',
        env: { ...process.env, HARNESS_INIT_INTERNAL_GLOBAL_RUN: '1' },
      },
    );
    if (r.status !== 0) {
      const tail = `${r.stdout ?? ''}\n${r.stderr ?? ''}`.split(/\r?\n/).filter(line => line.trim()).slice(-12).join('\n');
      throw new Error(`全局 phase ${phase} 失败（exit ${r.status}）${tail ? `：\n${tail}` : ''}`);
    }
    notes.push(phase);
  }
  return `全局 phase 完成: ${notes.join(', ')}（projectRoot=${projectRoot}）`;
}

function assertAdapterMaterialized(projectRoot: string, adapterName: string): string {
  const adapter = loadAdapter(adapterName);
  if (!adapter.entryFile) {
    throw new Error(`adapter ${adapterName} 无 entryFile 定义`);
  }
  const entryAbs = path.join(projectRoot, adapter.entryFile.targetRel);
  if (!fs.existsSync(entryAbs)) {
    throw new Error(
      `adapter ${adapterName} 入口产物未物化（缺 ${adapter.entryFile.targetRel}）；请先跑项目级 framework-init`,
    );
  }
  return `只读校验通过：${adapter.entryFile.targetRel} 存在`;
}

/** 执行单个任务；action 已由 orchestrate resolve */
export function executeInitTask(
  task: InitTask,
  action: TaskDecision['action'],
  ctx: InitExecutionContext,
): InitTaskExecutionResult {
  const adapterName = typeof task.params?.adapter === 'string' ? task.params.adapter : resolvePrimaryAdapter(ctx);

  switch (task.id) {
    case 'ensure-config': {
      if (!ctx.configWritePayload) {
        throw new Error(
          'ensure-config：context.configWritePayload 缺失；须由 Skill S2 注入 JSON，或在 S2 决策 skip/keep',
        );
      }
      const cfgP = configPath(ctx.projectRoot);
      if (fs.existsSync(cfgP) && action !== 'overwrite') {
        return { message: 'framework.config.json 已存在，未 overwrite' };
      }
      let toWrite: Record<string, unknown>;
      try {
        toWrite = prepareConfigWriteForTask(
          { projectRoot: ctx.projectRoot, configWritePayload: ctx.configWritePayload },
          action,
        );
      } catch (e) {
        throw new Error(`ensure-config：config 校验失败：${(e as Error).message}`);
      }
      keepPersonalFields(ctx.projectRoot, readExistingConfigFromDisk(ctx.projectRoot));
      return { message: writePreparedConfig(ctx.projectRoot, toWrite) ? '已写入 framework.config.json' : 'framework.config.json 内容没有变化，未改动' };
    }
    case 'backfill-config': {
      const raw = JSON.parse(fs.readFileSync(configPath(ctx.projectRoot), 'utf-8'));
      const profileName = resolveProfileNameFromRaw(raw);
      if (detectMissingBackfillFields(raw, profileName).length === 0) {
        return { message: '无 backfill 字段缺失' };
      }
      return {
        message: writeConfigMerge(ctx.projectRoot, ctx.confirmAnswers ?? {}, {
          backfill: true,
          migration: false,
          confirm: false,
        }),
      };
    }
    case 'migrate-config': {
      const raw = JSON.parse(fs.readFileSync(configPath(ctx.projectRoot), 'utf-8'));
      if (detectPendingMigrations(raw).length === 0) {
        return { message: '无 pending migration' };
      }
      const moved = keepPersonalFields(ctx.projectRoot, raw);
      const mergeMsg = writeConfigMerge(ctx.projectRoot, ctx.confirmAnswers ?? {}, {
        backfill: true,
        migration: true,
        confirm: false,
      });
      return { message: moved ? `${mergeMsg}；已外迁 personal 字段到 framework.local.json` : mergeMsg };
    }
    case 'confirm-fields':
      return {
        message: writeConfigMerge(ctx.projectRoot, ctx.confirmAnswers ?? {}, {
          backfill: false,
          migration: false,
          confirm: true,
        }),
      };
    case 'cleanup-deprecated': {
      const mode = ctx.plan.mode;
      if (mode !== 'update') {
        return { message: 'CREATE 跳过遗留跳板清理' };
      }

      const sources = loadFrameworkConfigWithSources(ctx.projectRoot);
      const config = sources.config;
      const adapters = resolveMaterializedAdaptersForCleanup(ctx, config, sources, path.resolve(ctx.harnessRoot, '..'));
      const backupSession: BackupSession = {
        stamp: new Date().toISOString().replace(/[-:]/g, '').replace(/\.\d+Z$/, 'Z'),
      };

      const cleanupResults = cleanupRetired(ctx.projectRoot, config, adapters, backupSession);
      const backupRelDir = backupSession.backupRelDir ?? null;
      const issues = cleanupResults.filter(item => item.status);
      const successes = cleanupResults.filter(item => !item.status);
      const total = successes.length;
      const hookConfigs = successes.filter(item => item.kind === 'hook_registration').length;
      const countOf = (status: NonNullable<CleanupResult['status']>) =>
        issues.filter(i => i.status === status).length;
      const cleanupEffects: CleanupEffects = {
        backup_deleted: total - hookConfigs,
        ...(issues.length ? { blocked: countOf('blocked'), warning: countOf('warning'),
          failed: countOf('failed') } : {}),
        ...(hookConfigs ? { hook_configs_updated: hookConfigs } : {}),
      };

      return {
        // blocked（工程内仍有引用，脚本已保留）与 warning（工程外引用，已删本地副本）都是
        // 如实记录的部分结果，不是任务失败；failed 只留给 catch 到的异常。
        failed: countOf('failed') > 0,
        message: (total
          ? `cleanup backup_delete ${total - hookConfigs} 项${hookConfigs ? `，更新 hook 注册 ${hookConfigs} 份` : ''}${backupRelDir ? `（备份 ${backupRelDir}）` : ''}`
          : issues.length ? '退役清理有未完成项' : '无 deprecated / 遗留跳板需清理')
          + (issues.length ? '；' + issues.map(i => i.adapter + ': ' + i.status + ' ' + i.message).join('；') : ''),
        ...(cleanupResults.length > 0 ? { cleanup_results: cleanupResults, cleanup_effects: cleanupEffects } : {}),
      };
    }
    case 'harness-install':
      return { message: runHarnessInstall(ctx.harnessRoot) };
    case 'run-global-phases':
      return { message: runGlobalPhases(ctx.harnessRoot, ctx.projectRoot) };
    case 'assert-active-adapter-materialized': {
      const active = ctx.activeAdapter?.trim();
      if (!active) throw new Error('assert-active-adapter-materialized 需要 executionContext.activeAdapter');
      const materialized =
        ctx.materializedAdapters ??
        loadFrameworkConfigWithSources(ctx.projectRoot).config.materialized_adapters ??
        [];
      if (materialized.length > 0 && !materialized.includes(active)) {
        throw new Error(
          `active adapter "${active}" 不在 materialized_adapters [${materialized.join(', ')}]`,
        );
      }
      return { message: assertAdapterMaterialized(ctx.projectRoot, active) };
    }
    case 'record-adapter': {
      const active = ctx.activeAdapter?.trim();
      if (!active) throw new Error('record-adapter 需要 executionContext.activeAdapter');
      updateLocalConfig(ctx.projectRoot, (cur) => ({ ...cur, agent_adapter: active }));

      const prereqs = resolveAllPersonalPrerequisites(ctx.projectRoot);
      const ensureResult = ensurePersonalSetup(ctx.projectRoot, { requiredPrerequisites: prereqs });

      let message = `已写入 framework.local.json agent_adapter=${active}`;
      if (ensureResult.ok) {
        if (
          ensureResult.ensured === 'auto_detect_deveco'
          || ensureResult.ensured === 'auto_single_adapter_and_deveco'
        ) {
          message += '；已自动补写 DevEco installPath';
        }
      } else if (ensureResult.code === 'deveco_toolchain_missing') {
        message += '；DevEco 工具链未自动探测到（best-effort；阶段入口仍会校验 DevEco）';
      } else {
        throw new Error(`record-adapter 后 personal setup 未就绪：${ensureResult.message}`);
      }

      return { message };
    }
    case 'detect-deveco': {
      const report = detectScan();
      if (report.recommended?.status === 'ok' && report.recommended.installPath) {
        return {
          message: `探测候选 ok: ${report.recommended.installPath}（${report.candidates.length} 个候选）`,
        };
      }
      return {
        message: `未找到完整安装（${report.candidates.length} 个候选）；setup 可选跳过或修正本机安装后重跑`,
      };
    }
    case 'record-deveco-path': {
      if (!ctx.devecoInstallPath?.trim()) {
        return { message: '未提供 devecoInstallPath，跳过写入 local' };
      }
      updateLocalConfig(ctx.projectRoot, (cur) => ({
        ...cur,
        toolchain: {
          ...cur.toolchain,
          devEcoStudio: {
            ...cur.toolchain?.devEcoStudio,
            installPath: ctx.devecoInstallPath!.trim(),
          },
        },
      }));
      return { message: '已写入 framework.local.json toolchain.devEcoStudio.installPath' };
    }
    default:
      break;
  }

  if (task.id.startsWith('sync-auto-overwrite:')) {
    const targetRel = normalizeTargetRel(task.id.slice('sync-auto-overwrite:'.length));
    const { adapter } = loadInspectorEnv(ctx, adapterName);
    const { results, syncedFiles, backupRelDir } = applyInitMechanismSync(ctx.projectRoot, adapter, {
      includeTargets: new Set([targetRel]),
    });
    // 第八轮 codex P1-1：blocked（structured_upsert 目标非法，拒绝改写）必须让任务 failed
    // ——原实现返回"已对齐"成功文案，init 假宣成功而守卫实际未安装。
    throwIfBlocked(results);
    return {
      message: syncedFiles
        ? `mechanism sync ${syncedFiles} 个 auto_overwrite 文件${backupRelDir ? `（备份 ${backupRelDir}）` : ''}`
        : 'auto_overwrite 模板已对齐',
      file_results: results,
      file_effects: aggregateFileEffects(results),
    };
  }

  if (task.id.startsWith('materialize-adapter-file:')) {
    const targetRel = task.id.slice('materialize-adapter-file:'.length);
    const result = syncTemplateTarget(ctx, loadInspectorEnv(ctx, adapterName), targetRel, { overwrite: action === 'overwrite' });
    throwIfBlocked([result]);
    return executionFromSyncResult(result);
  }

  if (task.id.startsWith('materialize-adapter:')) {
    const name = task.id.slice('materialize-adapter:'.length);
    const env = loadInspectorEnv(ctx, name);
    const { adapter } = env;
    // 批量写盘前先验 structured_upsert 目标可合并——blocked 时整任务零写盘（第十一轮 P2）
    assertStructuredUpsertTargetsMergeable(ctx, adapter);
    const ownedByTask = buildOwnedByTaskSet(ctx.plan);
    const fileResults: SyncTemplateResult[] = [];

    if (adapter.entryFile) {
      fileResults.push(
        syncTemplateTarget(ctx, env, adapter.entryFile.targetRel, { ownedByTask }),
      );
    }
    // D8（plan 7b2e9d4c）：auto_overwrite 文件改走 applyInitMechanismSync——已存在且内容不同时
    // 先备份到 .framework-backup/<stamp>/ 再覆盖，与首位 adapter 的 sync-auto-overwrite:<target>
    // 逐文件任务同一条写盘链。此前次位 adapter（宿主里 codex 就是次位）没有逐文件任务，整包
    // 物化直接 syncTemplateTarget 覆盖宿主手写文件、无备份。ownedByTask 语义两条链一致。
    for (const f of adapter.templateFiles) {
      if (f.update_policy === 'auto_overwrite' && f.kind !== 'materialized') continue;
      fileResults.push(syncTemplateTarget(ctx, env, f.targetRel, { ownedByTask }));
    }
    const mechanism = applyInitMechanismSync(ctx.projectRoot, adapter, { ownedByTask });
    fileResults.push(...mechanism.results);
    throwIfBlocked(fileResults);

    const fileEffects = aggregateFileEffects(fileResults);
    return {
      message:
        formatBundleSyncMessage(name, fileEffects) +
        (mechanism.backupRelDir ? `（备份 ${mechanism.backupRelDir}）` : ''),
      file_effects: fileEffects,
      file_results: fileResults,
    };
  }

  if (
    task.id === 'write-architecture' ||
    task.id === 'ensure-catalog' ||
    task.id === 'ensure-glossary' ||
    task.id === 'ensure-glossary-seed' ||
    task.id === 'ensure-features-dir'
  ) {
    // [内容字段, 配置里的路径字段, 默认位置]
    const docs: Record<string, [keyof NonNullable<InitExecutionContext['docWritePayload']>, string, string]> = {
      'write-architecture': ['architecture_md', 'architecture_md', 'doc/architecture.md'],
      'ensure-catalog': ['module_catalog', 'module_catalog', 'doc/module-catalog.yaml'],
      'ensure-glossary': ['glossary_yaml', 'glossary', 'doc/glossary.yaml'],
      'ensure-glossary-seed': ['glossary_seed', 'glossary_seed', 'doc/glossary-seed.txt'],
    };
    // 目录可能就是这一轮改的，以已写好的配置为准，不用 S1 时的位置
    const paths = loadRawFrameworkConfig(ctx.projectRoot).raw?.paths as Record<string, unknown> | undefined;
    const configured = (key: string): string | undefined => typeof paths?.[key] === 'string' ? paths[key] as string : undefined;
    if (task.id === 'ensure-features-dir') {
      const featuresRel = configured('features_dir') ?? 'doc/features';
      const featuresAbs = path.join(ctx.projectRoot, featuresRel);
      if (!fs.existsSync(featuresAbs)) {
        fs.mkdirSync(featuresAbs, { recursive: true });
        return { message: `已创建 ${featuresRel}/` };
      }
      return { message: `${featuresRel}/ 已存在，跳过` };
    }
    const [key, pathKey, fallback] = docs[task.id]!;
    const planned = task.target_path ?? fallback;
    const rel = configured(pathKey) ?? planned;
    const abs = path.join(ctx.projectRoot, rel);
    const provided = ctx.docWritePayload?.[key]?.trim();
    const exists = fs.existsSync(abs);
    // 空骨架只用来新建；S1 没看过的位置已有文件，说明用户还不知道会替换它
    if (exists && (!provided || normalizeTargetRel(rel) !== normalizeTargetRel(planned))) {
      return { message: `${rel} 已有内容，保留不动` };
    }
    const content = provided || EMPTY_DOC[task.id];
    if (!content) {
      throw new Error(
        `${task.id}：context.docWritePayload.${key} 缺失；须由 Skill S2 注入内容，或在 S2 决策 skip`,
      );
    }
    const backup = exists ? backupFile(ctx.projectRoot, rel) : undefined;
    fs.mkdirSync(path.dirname(abs), { recursive: true });
    fs.writeFileSync(abs, content.endsWith('\n') ? content : `${content}\n`, 'utf-8');
    return { message: `已写入 ${rel}${backup ? `（原文件备份到 ${backup}）` : ''}` };
  }

  return { message: `任务已登记（无 executor 实现：${task.title}）` };
}
