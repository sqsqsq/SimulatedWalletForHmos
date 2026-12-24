import * as fs from 'fs';
import * as path from 'path';

import { loadInstanceExtensions, readExtensionTimings, type ExtensionTiming } from '../../extension-loader';
import { loadFrameworkConfigWithSources } from '../../config';
import {
  bridgeMaterializeCommand,
  inspectInstanceSkillBridge,
  materializedExtensionAdapters,
} from './instance-skill-bridge';
import { inspectExtensionProduce } from './extension-runtime';
import { inspectExtensionActivation, type ExtensionActivationResult } from './extension-activation';
import { extensionActivationContext, pendingExtensionUpgrades } from './extension-lifecycle';
import { extensionRequestsUsingAbility } from './extension-requests';
import { isInsideProjectRoot } from './project-relative-path';
import type { ExtensionStoryWritePath, ExtensionValidationError } from './types';

/** `unverified` replaces `scheduled` in a read-only inspection while the plugin's readiness is unverified. */
export type ExtensionStrength = 'available' | 'scheduled' | 'evidenced' | 'unverified';

export interface ExtensionInspectRow {
  type: string;
  source: string;
  timing: string;
  consumer: string;
  state: ExtensionStrength;
  status: string;
  ability?: string;
  pluginId?: string;
  skillId?: string;
  skillPath?: string;
  bindingId?: string;
  at?: string;
  phase?: string;
  document?: string;
  writePaths?: ExtensionStoryWritePath[];
  validationInputs?: string[];
  packageSource?: string;
}

export interface ExtensionReconciliationFinding {
  code: string;
  message: string;
  path?: string;
  ability?: string;
  pluginId?: string;
  adapter?: string;
  overwriteAllowed?: boolean;
  suggestion?: string;
}

interface InspectedInstallation {
  ability: string;
  source?: string;
  version?: string;
  state: 'installed' | 'enabled' | 'failed' | 'pending_cleanup' | 'unverified';
  bindingOverrides?: Record<string, unknown>;
  activation?: ExtensionActivationResult;
  pendingCleanup?: ReturnType<typeof extensionRequestsUsingAbility>;
  pendingUpgrade?: string;
}

export interface ExtensionInspection {
  schemaVersion: '1.0';
  extensionRoot: string | null;
  manifest: string | null;
  targetFramework: string;
  timings: Array<ExtensionTiming & { phaseRequired: boolean }>;
  timingCatalogError?: string;
  installations: InspectedInstallation[];
  rows: ExtensionInspectRow[];
  findings: ExtensionReconciliationFinding[];
  manifestErrors: ExtensionValidationError[];
  overwriteCommand?: string;
}

export interface ExtensionInspectOptions {
  toolVisibility?: Record<string, boolean>;
  ability?: string;
  /** Never runs plugin programs or removes expired locks. What only a program could confirm stays `unverified`. */
  readonly?: boolean;
}

function rel(root: string, target: string): string {
  return path.relative(root, target).replace(/\\/g, '/');
}

export function inspectInstanceExtensions(
  projectRoot: string,
  frameworkDir: string,
  options: ExtensionInspectOptions = {},
): ExtensionInspection {
  const sources = loadFrameworkConfigWithSources(projectRoot);
  const extensionDir = sources.config.paths?.extension_dir ?? 'doc/extensions';
  const bundle = loadInstanceExtensions(projectRoot, extensionDir, { frameworkRoot: frameworkDir });
  const rows: ExtensionInspectRow[] = [];
  const findings: ExtensionReconciliationFinding[] = [];
  const timingCatalog = { targetFramework: frameworkDir, timings: [] as ExtensionInspection['timings'], timingCatalogError: undefined as string | undefined };
  if (!options.ability) {
    try {
      timingCatalog.timings = [...readExtensionTimings(frameworkDir).values()]
        .map(timing => ({ ...timing, phaseRequired: timing.scope !== 'project' }));
    } catch (error) {
      timingCatalog.timingCatalogError = (error as Error).message;
    }
  }
  const installations: InspectedInstallation[] = [];
  const upgrades = pendingExtensionUpgrades(bundle);
  const effective = upgrades.size
    ? loadInstanceExtensions(projectRoot, extensionDir, { frameworkRoot: frameworkDir, excludedPlugins: upgrades })
    : bundle;
  for (const [ability, installation] of Object.entries(bundle.plugins)) {
    if (options.ability && options.ability !== ability) continue;
    const { source, version, enabled } = installation;
    const steps = bundle.activations[ability] ?? [];
    const use = !enabled ? extensionRequestsUsingAbility(projectRoot, ability, undefined, options.readonly) : undefined;
    const pendingCleanup = use?.requestIds.length ? use : undefined;
    const pendingUpgrade = upgrades.get(ability);
    const activation = enabled && !pendingUpgrade && steps.length
      ? inspectExtensionActivation(extensionActivationContext(projectRoot, installation), steps, options.readonly) : undefined;
    const state = pendingCleanup || pendingUpgrade ? 'pending_cleanup' : activation?.failure ? 'failed'
      : activation?.status === 'unverified' ? 'unverified' : enabled ? 'enabled' : 'installed';
    installations.push({ ability, source, version, state, bindingOverrides: installation.binding_overrides,
      activation, pendingCleanup, pendingUpgrade });
    for (const step of activation?.steps ?? []) {
      if (!step.failure) continue;
      findings.push({ code: 'extension_activation_readiness', ability,
        path: rel(projectRoot, installation.manifestPath), message: step.failure });
    }
    for (const skill of installation.skills) rows.push({
      type: 'skill', source: rel(projectRoot, skill.absPath), timing: `/${skill.skillId} 或 AGENTS.md 路由`,
      consumer: '当前 agent adapter', state: 'available', ability,
      status: pendingUpgrade ?? (enabled ? 'declared' : '未启用：插件已停用'),
    });
  }
  // Delivery leaves out everything a plugin contributes when its preparation failed.
  const readyStrength = (ability?: string): ExtensionStrength => {
    const state = installations.find(item => item.ability === ability)?.state;
    return state === 'failed' ? 'available' : state === 'unverified' ? 'unverified' : 'scheduled';
  };
  const contributed = (file = ''): ExtensionStrength =>
    readyStrength(Object.values(effective.plugins).find(plugin => isInsideProjectRoot(plugin.rootDir, file))?.id);
  for (const [id, capability] of Object.entries(effective.extensionCapabilities)) rows.push({
    type: 'capability', source: capability.provider ? rel(projectRoot, capability.provider) : id,
    timing: 'capability resolution', consumer: 'harness capability registry', state: contributed(capability.provider), status: id,
  });
  for (const [skillId, assets] of Object.entries(effective.skillAssetAbsPaths)) {
    for (const [assetKey, file] of Object.entries(assets)) rows.push({
      type: 'skill_asset', source: rel(projectRoot, file), timing: `/${skillId} 执行时`,
      consumer: skillId === 'component-design' && assetKey === 'knowledge'
        ? 'assembleKnowledge → component-design/SKILL.md · P1 discovery 前读取' : `/${skillId} 的已声明 asset 消费者`,
      state: skillId === 'component-design' && assetKey !== 'knowledge' ? 'available' : contributed(file), status: assetKey,
    });
  }
  for (const [phase, file] of Object.entries(effective.phaseRuleOverlayPaths)) rows.push({
    type: 'phase_rules_overlay', source: rel(projectRoot, file), timing: `${phase} 规则合并`,
    consumer: `harness ${phase} checker`, state: contributed(file), status: 'declared',
  });
  // Keyed by the declared action itself, since different plugins may use the same action name.
  const boundActions = new Map<unknown, ExtensionStrength>();
  for (const binding of effective.bindings) {
    const action = binding.action;
    const missingTool = !!action && options.toolVisibility?.[action.id] === false;
    const readiness = installations.find(item => item.ability === binding.ability)?.activation?.failure;
    const state = binding.enabled && !missingTool ? readyStrength(binding.ability) : 'available';
    if (action && state !== 'available') boundActions.set(action, state);
    const identity = `${binding.source} · ${binding.ability}/${binding.id}`;
    const resource = binding.absPath ? rel(projectRoot, binding.absPath) : binding.ref;
    const where = [binding.phase, binding.at, binding.timingDescription].filter(Boolean).join(' · ');
    rows.push({
      type: binding.kind === 'knowledge' ? 'knowledge' : binding.hookEvent && binding.resource?.startsWith('hook_')
        ? 'hook' : binding.resource === 'hook_script' ? 'design_action' : 'binding',
      source: [identity, resource].filter(Boolean).join(' · '), timing: where || '时点未声明',
      consumer: binding.consumer ?? '无已识别消费者', state,
      status: state === 'scheduled' ? 'declared' : state === 'unverified' ? '未核实：就绪须由插件检查程序确认，只读查询未执行' : `未启用：${readiness ?? binding.reason ?? `工具 ${action?.tool} 当前不可见（agent 自报）`}`,
      ability: binding.ability, bindingId: binding.id, at: binding.at, phase: binding.phase, packageSource: binding.source,
      ...(binding.document ? { document: binding.document } : {}),
      ...(binding.writePaths?.length ? { writePaths: binding.writePaths } : {}),
      ...(binding.validationInputs?.length ? { validationInputs: binding.validationInputs } : {}),
    });
  }
  for (const [plugin, action] of Object.values(effective.plugins).flatMap(plugin => Object.values(plugin.mcpActions).map(action => [plugin.id, action] as const))) {
    const existing = action.produceAbsPaths.filter(target => fs.existsSync(target) && fs.statSync(target).isFile());
    const validations = existing.map(target => inspectExtensionProduce(projectRoot, target));
    const seam = validations.find(item => item.seam && item.issues.length === 0)?.seam ?? null;
    const visibility = options.toolVisibility?.[action.id];
    const bound = boundActions.get(action);
    rows.push({
      type: 'mcp_action', source: action.produces.join(', '),
      timing: bound ? 'phase binding 槽位' : 'extension skill 自身流程',
      consumer: seam === 'requirement-source-materialization'
        ? '/component-design · requirement-source-materialization seam'
        : seam === 'blueprint-review-feedback'
          ? '/component-design reconciliation · blueprint-review-feedback seam'
          : 'manifest 声明的下游',
      state: existing.length === action.produceAbsPaths.length && validations.every(item => item.issues.length === 0)
        ? 'evidenced' : bound ?? 'available',
      ability: plugin,
      status: `produces=${existing.length}/${action.produceAbsPaths.length}; invalid=${validations.reduce((sum, item) => sum + item.issues.length, 0)}; tool_visibility=${visibility === undefined ? 'not-reported' : visibility ? 'visible' : 'missing'}; source=agent_self_report; evidence_scope=filesystem_only`,
    });
  }

  for (const adapter of materializedExtensionAdapters(projectRoot)) {
    const { supported, targets, artifacts } = inspectInstanceSkillBridge({
      repoRoot: projectRoot, frameworkDir, agentAdapter: adapter, skills: effective.manualSkills,
    });
    if (!supported) for (const { pluginId, sourceSlug } of targets) {
      findings.push({
        code: 'extension_bridge_adapter_unsupported', adapter, pluginId, ability: pluginId,
        message: `adapter 未声明 extension bridge：${adapter} · ${pluginId}/${sourceSlug}`,
        suggestion: '通过宿主根入口导航读取 Skill，或在项目中接入支持扩展桥的 adapter。',
      });
    }
    for (const artifact of artifacts) {
      const { pluginId, skillId, sourceRel, path: target, state, overwriteAllowed } = artifact;
      rows.push({
        type: 'bridge', source: target, timing: `adapter=${adapter} 物化`, consumer: `/${artifact.bridgeId}`,
        state: 'available', status: state, ability: pluginId, pluginId, skillId, skillPath: sourceRel,
      });
      if (state !== 'present') findings.push({
        code: `extension_bridge_${state}`, message: `扩展 Skill 桥接 ${state}：${target}`,
        path: target, adapter, pluginId, ability: pluginId, overwriteAllowed,
        suggestion: overwriteAllowed
          ? `核对并确认可替换后，从宿主根运行：${bridgeMaterializeCommand(projectRoot, frameworkDir, [target])}`
          : state === 'missing' || state === 'stale' || state === 'orphan'
            ? `从宿主根运行：${bridgeMaterializeCommand(projectRoot, frameworkDir)}`
            : `核对现有文件及其归属，并手工处理 ${target}。`,
      });
    }
  }

  const selectedFindings = options.ability ? findings.filter(item => item.ability === options.ability) : findings;
  const replacements = selectedFindings.flatMap(item => item.overwriteAllowed && item.path ? [item.path] : []);
  return {
    schemaVersion: '1.0', extensionRoot: bundle.rootDir ? rel(projectRoot, bundle.rootDir) : null,
    manifest: bundle.manifestPath ? rel(projectRoot, bundle.manifestPath) : null,
    ...timingCatalog, installations,
    rows: options.ability ? rows.filter(row => row.ability === options.ability) : rows,
    findings: selectedFindings,
    ...(replacements.length ? { overwriteCommand: bridgeMaterializeCommand(projectRoot, frameworkDir, replacements) } : {}),
    manifestErrors: bundle.errors.filter(error => !options.ability || !error.ability || error.ability === options.ability)
      .map(error => ({ ...error, path: error.path ? rel(projectRoot, error.path) : undefined })),
  };
}

export function formatExtensionInspection(inspection: ExtensionInspection): string {
  const lines = [
    `extension_root: ${inspection.extensionRoot ?? '(absent)'}`,
    `manifest: ${inspection.manifest ?? '(absent)'}`,
  ];
  if (inspection.timingCatalogError || inspection.timings.length) {
    lines.push('', `目标发布件 ${inspection.targetFramework}`);
    if (inspection.timingCatalogError) lines.push(`时点清单不可用：${inspection.timingCatalogError}`);
    else lines.push('| 支持时点 | 触发时刻 | 适用范围及阶段 | 消费者 | 允许资源 |', '|---|---|---|---|---|',
      ...inspection.timings.map(timing => `| ${timing.id} | ${timing.description} | ${timing.scope} · ${timing.phaseRequired ? '需要 phase' : '省略 phase'} | ${timing.consumer ?? Object.entries(timing.consumers ?? {}).map(([resource, consumer]) => `${resource}：${consumer}`).join('；')} | ${timing.resources.join(', ')} |`));
  }
  if (inspection.installations.length) {
    lines.push('', '安装状态');
    const states = { installed: '已安装未启用', enabled: '已启用', failed: '启用失败', pending_cleanup: '已停止目标的新调度，待清理',
      unverified: '已启用，就绪未核实（只读查询不执行插件检查程序）' };
    for (const item of inspection.installations) {
      lines.push(`- ${item.ability}${item.version ? ` ${item.version}` : ''}：${states[item.state]}`);
      if (item.activation?.failure) lines.push(`  - 失败：${item.activation.failure}`);
      for (const step of item.activation?.steps ?? []) {
        lines.push(`  - ${step.id} · ${step.status}${step.outputs.length ? ` · 产物 ${step.outputs.join(', ')}` : ''}${step.failure ? ` · ${step.failure}` : ''}`);
      }
      for (const residual of item.activation?.residuals ?? []) {
        lines.push(`  - 残留 ${residual.path} · ${residual.how} · preSha256=${residual.preSha256 ?? '—'}`);
      }
      if (item.pendingUpgrade) lines.push(`  - ${item.pendingUpgrade}`);
      if (item.pendingCleanup) {
        const pending = item.pendingCleanup;
        lines.push(`  - 资源仍被请求 ${pending.requestIds.join(', ')} 占用，交回后重试原操作。`);
        for (const request of pending.inactiveRequests) lines.push(`  - ${request.requestId}：${request.reason}（${request.requestFile}）`);
      }
    }
  }
  lines.push('',
    '| 类型 | 来源 | 生效时机 | 消费者 | 强度 | 状态 |',
    '|---|---|---|---|---|---|',
    ...inspection.rows.map(row => {
      const source = row.pluginId && row.skillId && row.skillPath
        ? `${row.source} · ${row.pluginId}/${row.skillId}（${row.skillPath}）` : row.source;
      const resources = row.writePaths?.map(item => `${item.path} (${item.delivery})`).join('、');
      const validationInputs = row.validationInputs?.join('、');
      return `| ${row.type} | ${source}${row.document ? ` · 正文 ${row.document}` : ''}${resources ? ` · 资源 ${resources}` : ''}${validationInputs ? ` · 校验依赖 ${validationInputs}` : ''} | ${row.timing} | ${row.consumer} | ${row.state} | ${row.status} |`;
    }),
  );
  if (inspection.rows.length === 0) lines.push('| — | — | — | — | — | empty |');
  if (inspection.manifestErrors.length || inspection.findings.length) {
    lines.push('', '对账：');
    for (const item of [...inspection.manifestErrors, ...inspection.findings]) {
      lines.push(`- ${item.code}: ${item.message}${item.path ? ` (${item.path})` : ''}`);
      if ('suggestion' in item && item.suggestion) lines.push(`  ${item.suggestion}`);
    }
  }
  if (inspection.overwriteCommand) lines.push('', `确认这些文件可全部替换后，从宿主根运行：${inspection.overwriteCommand}`);
  return lines.join('\n');
}
