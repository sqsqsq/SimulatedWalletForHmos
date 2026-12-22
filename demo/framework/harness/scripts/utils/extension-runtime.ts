import * as path from 'path';
import * as fs from 'fs';
import { loadInstanceExtensions } from '../../extension-loader';
import { ordinaryFile, relativeExtensionPath } from './extension-files';

import type {
  CheckResult,
  ExtensionBundle,
  ExtensionBinding,
} from './types';
import {
  checkCanonicalComponentBlueprint,
  checkHostSeamMaterials,
  checkMaterializationOnly,
} from '../check-component-blueprint';
import { MATERIALIZATION_ARTIFACT, REVIEW_FEEDBACK_ARTIFACT } from './blueprint-host-seams';
import { pendingExtensionUpgrades, prepareExtensionPlugins } from './extension-lifecycle';
import { DESIGN_PREPARATION_AT, FEATURE_AUTHOR_AT, PROJECT_ENTRY_AT, extensionResourceSha256, validExtensionVerifierKnowledge,
  type ExtensionVerifierKnowledge, type ExtensionVerifierKnowledgeBinding } from './knowledge-context';
import { readOpaqueRequestBuildInputs } from './request-execution-inputs';
import { stableStringify } from './evidence-bytes';
import { collectDeviceScopeIds, collectUnitScopeIds } from './acceptance-layering';
import { resolveWorkflowSpec } from '../../workflow-loader';
import { featurePhasesFromWorkflow } from './phase-transition-policy';
import type { InitialDesignGoalManifest } from './goal-manifest';
import type { BlueprintRecord } from './component-blueprint-model';
import type { AcceptanceSpec } from './types';
import type { PhaseInvocationSnapshot, phaseWriteWindows } from './phase-write-boundary';
import type { SessionExecutionRequest } from './session-execution-handoff';

export { extensionVerifierKnowledgeFiles, renderExtensionVerifierKnowledge, readSignedExtensionVerifierKnowledge } from './knowledge-context';
export type { ExtensionVerifierKnowledge, ExtensionVerifierKnowledgeBinding, ExtensionVerifierKnowledgeSegment } from './knowledge-context';

type ExtensionUse = 'author' | 'check' | 'standalone';

export function preparePhaseExtensionInputs(
  projectRoot: string, frameworkRoot: string, phases: readonly string[], use: ExtensionUse,
): ExtensionBundle {
  const prepared = prepareExtensionPlugins(projectRoot, frameworkRoot, bundle => {
    const selected = new Set(bundle.bindings.filter(binding => binding.selected && !binding.issue
      && binding.phase && phases.includes(binding.phase)
      && (use !== 'standalone' && binding.at === FEATURE_AUTHOR_AT || use === 'check' && binding.hookEvent && !binding.reason?.includes('lifecycle_hooks_enabled')))
      .map(binding => binding.ability));
    for (const plugin of Object.values(bundle.plugins)) {
      if (!plugin.enabled) continue;
      if (phases.some(phase =>
        (use === 'check' || use === 'standalone') && plugin.phaseRuleOverlayPaths[phase] !== undefined
        || phase === 'ut' && plugin.skillAssetAbsPaths['business-ut'] !== undefined
        || phase === 'docs' && use === 'check' && Object.keys(plugin.skillAssetAbsPaths).length > 0
        || use !== 'author' && Object.keys(plugin.capabilities).some(key => (key.startsWith(phase + '.') || phase === 'testing' && key.startsWith('device_test.'))))) {
        selected.add(plugin.id);
      }
    }
    return selected;
  });
  for (const entry of prepared.cleaned) console.warn(`[extension] ${entry.path}：${entry.reason}`);
  return prepared.bundle;
}

export function phaseExtensionMaterialFiles(bundle: ExtensionBundle | undefined, projectRoot: string, phase: string): string[] {
  if (!bundle?.manifestUsable) return [];
  const files = new Set<string>();
  const add = (ability: string, ...resources: Array<string | undefined>) => {
    for (const file of [bundle.manifestPath, bundle.plugins[ability]?.manifestPath, ...resources]) {
      if (file) files.add(path.relative(projectRoot, file).replace(/\\/g, '/'));
    }
  };
  for (const binding of bundle.bindings) {
    if (binding.enabled && binding.phase === phase) add(binding.ability, binding.absPath, ...binding.action?.produceAbsPaths ?? []);
  }
  for (const plugin of Object.values(bundle.plugins)) {
    const overlay = plugin.phaseRuleOverlayPaths[phase];
    if (overlay && bundle.phaseRuleOverlayPaths[phase] === overlay) add(plugin.id, overlay);
  }
  return [...files].sort();
}

/** The independent index reads the actual host selection without preparing or running plugins. */
export function readExtensionVerifierKnowledge(projectRoot: string, frameworkRoot: string, phases: readonly string[]): ExtensionVerifierKnowledge {
  const view = loadInstanceExtensions(projectRoot, undefined, { frameworkRoot });
  const scope = [...new Set(phases)].sort();
  const common = view.bindings.filter(binding => binding.kind === 'knowledge' && binding.resource === 'knowledge_file'
    && (binding.at === PROJECT_ENTRY_AT || binding.at === DESIGN_PREPARATION_AT
      || binding.at === FEATURE_AUTHOR_AT && !!binding.phase && scope.includes(binding.phase)));
  const root = fs.realpathSync(projectRoot);
  let readPath: (file: string) => string | undefined = () => undefined;
  if (view.manifestPath) {
    try {
      const { createScope } = require('../../../agents/deepseek-harness/managed-read-scope.cjs') as {
        createScope(root: string, run: undefined, spillRoot: string, opaque: unknown): { resolve(file: string): string | undefined };
      };
      const readable = createScope(root, undefined, root, readOpaqueRequestBuildInputs(root, frameworkRoot));
      readPath = file => {
        try {
          const relative = relativeExtensionPath(root, file);
          return readable.resolve(relative) && ordinaryFile(root, relative) ? relative : undefined;
        } catch { return undefined; }
      };
    } catch { /* An unavailable actual read scope is not an authorization grant. */ }
  }
  const readableFile = (file: string): string | undefined => {
    const relative = readPath(file);
    try { return relative && fs.lstatSync(path.resolve(root, relative), { throwIfNoEntry: false })?.isFile() ? relative : undefined; }
    catch { return undefined; }
  };
  const manifest = view.manifestPath && readableFile(view.manifestPath);
  const pending = pendingExtensionUpgrades(view);
  const bindings = common.map((binding): ExtensionVerifierKnowledgeBinding => {
    const plugin = view.plugins[binding.ability];
    const pluginManifest = readableFile(plugin.manifestPath);
    const located = binding.selected && binding.absPath ? readPath(binding.absPath) : undefined;
    const source = binding.selected && binding.enabled && manifest && pluginManifest && !pending.has(binding.ability) && binding.absPath
      ? readableFile(binding.absPath) : undefined;
    const digest = source && extensionResourceSha256(path.resolve(root, source));
    const enabled = !!source && !!digest;
    return { ability: binding.ability, version: plugin.version, id: binding.id, at: binding.at,
      ...(binding.phase ? { phase: binding.phase } : {}), ...(pluginManifest ? { plugin_manifest: pluginManifest } : {}),
      selected: binding.selected, enabled,
      ...(enabled ? { path: source, resource_sha256: digest, ...(binding.summary ? { summary: binding.summary } : {}) }
        : { reason: !binding.selected ? '未启用' : pending.get(binding.ability)
          ?? (located && binding.reason ? binding.reason : binding.enabled ? '本次只读原件不可用' : '已选知识原件未就绪') }) };
  }).sort((a, b) => a.ability.localeCompare(b.ability) || a.id.localeCompare(b.id));
  // Loader diagnostics may name a private path or source. Keep only actual diagnostic identity here.
  const diagnostics = view.errors.map(error => [error.ability, error.bindingId, error.code].filter(Boolean).join(':')).sort();
  return { phases: scope, ...(manifest ? { host_manifest: manifest } : {}),
    host_status: !view.manifestUsable || view.manifestPath && !manifest ? 'unreadable' : view.manifestPath ? 'usable' : 'absent', bindings,
    ...(diagnostics.length ? { diagnostics } : {}) };
}

function verifierKnowledgeBasis(knowledge: ExtensionVerifierKnowledge) {
  const rows = knowledge.bindings.filter(binding => binding.selected).map(({ ability, version, id, at, phase, enabled, path, resource_sha256 }) =>
    ({ ability, version, id, at, phase, enabled, path, resource_sha256 }));
  return { unreadable: knowledge.host_status === 'unreadable',
    bindings: rows.sort((a, b) => a.ability.localeCompare(b.ability) || a.id.localeCompare(b.id)) };
}

export function sameExtensionVerifierKnowledge(issued: ExtensionVerifierKnowledge | undefined, current: ExtensionVerifierKnowledge): boolean {
  if (!validExtensionVerifierKnowledge(current)) return false;
  if (issued === undefined) return current.host_status !== 'unreadable' && !current.bindings.some(binding => binding.selected);
  return validExtensionVerifierKnowledge(issued) && stableStringify(verifierKnowledgeBasis(issued)) === stableStringify(verifierKnowledgeBasis(current));
}

export function currentExtensionVerifierMaterial(projectRoot: string, frameworkRoot: string, issued: ExtensionVerifierKnowledge): boolean {
  return sameExtensionVerifierKnowledge(issued, readExtensionVerifierKnowledge(projectRoot, frameworkRoot, issued.phases));
}

/** A rejected return may be reissued when the observed difference is only the signed knowledge input.
 * Neither the old return nor the unknown writer gains authority from this classification. */
export function onlyExtensionVerifierKnowledgeDrift(request: SessionExecutionRequest,
  windows: ReturnType<typeof phaseWriteWindows> | null, post: PhaseInvocationSnapshot,
  violations: readonly { path: unknown; violation: unknown; authority_confirmed?: unknown }[]): boolean {
  const { projectRoot, frameworkRoot, phase } = request.context;
  const pre = request.pre_snapshot;
  if (request.write_boundary?.executionRole !== 'verifier' || !request.snapshot_options?.wholeProject || !request.snapshot_options.strictRead
    || !pre || pre.failureReason || post.failureReason || windows?.kind !== 'checked' || !violations.length
    || (phase !== 'initial-design-comparison' && phase !== 'work-unit-verifier')) return false;
  try {
    const { readSignedExtensionVerifierKnowledge } = require('./knowledge-context') as typeof import('./knowledge-context');
    const issued = readSignedExtensionVerifierKnowledge(request.context.workInput?.material.segments ?? []);
    if (!issued) return false;
    const changes = [...windows.beforeBinding, ...windows.returned];
    const changedPaths = new Set(changes.map(change => change.path));
    if (!changes.length || changes.some(change => change.how !== 'modified' || !change.preSha256 || !change.postSha256)
      || violations.some(row => typeof row.path !== 'string' || !changedPaths.has(row.path)
        || row.authority_confirmed !== false || row.violation !== 'signed_input_drift')
      || [...changedPaths].some(file => !violations.some(row => row.path === file))) return false;
    const signedFiles = new Map(issued.bindings.flatMap(row => row.selected && row.enabled && row.path && row.resource_sha256
      ? [[row.path, row.resource_sha256] as const] : []));
    const current = readExtensionVerifierKnowledge(projectRoot, frameworkRoot, issued.phases);
    if (sameExtensionVerifierKnowledge(issued, current)) return false;
    const currentFiles = new Map(current.bindings.flatMap(row => row.selected && row.enabled && row.path && row.resource_sha256
      ? [[row.path, row.resource_sha256] as const] : []));
    return [...changedPaths].every(file => {
      const before = pre.entries.find(entry => entry.path === file && entry.kind === 'file')?.sha256;
      const after = post.entries.find(entry => entry.path === file && entry.kind === 'file')?.sha256;
      return !!before && !!after && before !== after && signedFiles.get(file) === before && currentFiles.get(file) === after;
    });
  } catch { return false; }
}

/** Scope known to the original design, rather than all phases exposed by the workflow or plugins. */
export function designVerifierKnowledgePhases(projectRoot: string, frameworkRoot: string,
  manifest: InitialDesignGoalManifest, blueprint?: BlueprintRecord): string[] {
  const phases = new Set(['coding', 'review', ...manifest.initial_design.requested_phases]);
  if (blueprint) {
    const { selectBlueprintRequestContent } = require('./blueprint-skill-projection') as typeof import('./blueprint-skill-projection');
    // Different CUs may have local identifiers or contracts which cannot be merged as a single-result request.
    // Determine actual check channels per design target; the original design checker owns merge conflicts.
    const { selected } = selectBlueprintRequestContent(blueprint, () => undefined);
    for (const { target } of selected) {
      const acceptance = target.acceptance as AcceptanceSpec | undefined;
      if (acceptance && collectUnitScopeIds(acceptance).length) phases.add('ut');
      if (acceptance && collectDeviceScopeIds(acceptance).length) phases.add('testing');
    }
  }
  const domain = new Set<string>(featurePhasesFromWorkflow(resolveWorkflowSpec(projectRoot, { frameworkRoot })));
  return [...phases].filter(phase => domain.has(phase)).sort();
}

export function checkExtensionManifest(bundle: ExtensionBundle | undefined): CheckResult[] {
  if (!bundle) return [];
  if (bundle.manifestUsable) return bundle.errors.filter(error => error.code === 'plugin_unavailable').map(error => ({
    id: `extension_prepare_${error.ability}`, category: 'structure', description: error.message,
    severity: 'MINOR', status: 'WARN', details: [error.path, error.message].filter(Boolean).join(' · '),
  }));
  if (bundle.errors.every(error => error.code === 'manifest_legacy_layout')) return bundle.errors.map(error => ({
    id: 'extension_legacy_layout',
    category: 'structure', description: error.message, severity: 'MINOR', status: 'WARN',
    details: [error.path, error.message].filter(Boolean).join(' · '),
  }));
  return bundle.errors.map((error, index) => ({
    id: `extension_manifest_${error.code}_${index}`,
    category: 'structure',
    description: `实例扩展 manifest/路径合法：${error.code}`,
    severity: 'BLOCKER',
    status: 'FAIL',
    details: [error.message, error.path ?? '', bundle.manifestPath ?? ''].filter(Boolean).join('\n'),
    suggestion: '运行 /extension inspect，修复同一 manifest 诊断后重跑当前 phase。',
  }));
}

export function inspectExtensionProduce(
  projectRoot: string,
  target: string,
): { seam: string | null; issues: Array<{ id: string; message: string }> } {
  let value: unknown;
  try {
    value = JSON.parse(fs.readFileSync(target, 'utf8'));
  } catch {
    return { seam: null, issues: [] };
  }
  const artifact = value && typeof value === 'object' && !Array.isArray(value)
    ? String((value as Record<string, unknown>).artifact ?? '')
    : '';
  if (artifact === MATERIALIZATION_ARTIFACT) {
    const blueprintId = String((value as Record<string, unknown>).blueprint_id ?? '');
    return {
      seam: 'requirement-source-materialization',
      issues: checkMaterializationOnly(projectRoot, blueprintId, target).issues
        .filter(item => item.severity === 'BLOCKER')
        .map(item => ({ id: item.id, message: item.message })),
    };
  }
  if (artifact === REVIEW_FEEDBACK_ARTIFACT) {
    try {
      const blueprintId = String((value as Record<string, unknown>).blueprint_id ?? '');
      const loaded = checkCanonicalComponentBlueprint(projectRoot, blueprintId);
      const seam = checkHostSeamMaterials(projectRoot, loaded, { feedback: target });
      return {
        seam: 'blueprint-review-feedback',
        issues: [...loaded.issues, ...seam.issues]
          .filter(item => item.severity === 'BLOCKER')
          .map(item => ({ id: item.id, message: item.message })),
      };
    } catch (error) {
      return { seam: 'blueprint-review-feedback', issues: [{ id: 'component_blueprint_check_failed', message: (error as Error).message }] };
    }
  }
  return { seam: null, issues: [] };
}

function actionProduceChecks(
  binding: ExtensionBinding,
  projectRoot: string,
): CheckResult[] {
  const results: CheckResult[] = [];
  const action = binding.action!;
  for (let index = 0; index < action.produceAbsPaths.length; index++) {
    const target = action.produceAbsPaths[index]!;
    const targetRel = action.produces[index]!;
    const id = `extension_produces_${binding.phase}_${binding.at.split('@')[0].split('.').pop()}_${binding.ability}_${binding.id}_${index}`;
    if (!fs.existsSync(target) || !fs.statSync(target).isFile()) {
      results.push({
        id, category: 'structure', description: `extension action ${binding.ability}/${action.id} 产物存在`,
        severity: binding.required ? binding.severity ?? 'MAJOR' : 'MINOR',
        status: binding.required ? 'FAIL' : 'SKIP',
        details: `missing=${targetRel}; required=${!!binding.required}`,
        suggestion: `按 manifest usage 调用宿主工具 ${action.tool} 并生成 ${targetRel}。`,
      });
      continue;
    }
    const m7 = inspectExtensionProduce(projectRoot, target);
    if (m7.issues.length > 0) {
      results.push({
        id, category: 'structure', description: `extension action ${binding.ability}/${action.id} 的 ${m7.seam} 产物通过既有接缝校验`,
        severity: 'BLOCKER', status: 'FAIL',
        details: `${targetRel}\n${m7.issues.map(issue => `${issue.id}: ${issue.message}`).join('\n')}`,
        suggestion: '按 check:component-blueprint 的既有诊断修正接缝文件。',
      });
      continue;
    }
    results.push({
      id, category: 'structure',
      description: `extension action ${binding.ability}/${action.id} 产物可用${m7.seam ? `（${m7.seam}）` : ''}`,
      severity: 'MINOR', status: 'PASS', details: targetRel,
    });
  }
  return results;
}

export function checkExtensionBindingProduces(args: {
  bundle: ExtensionBundle | undefined;
  projectRoot: string;
  phase: string;
  at: string;
}): CheckResult[] {
  const { bundle, projectRoot, phase, at } = args;
  if (!bundle || !bundle.manifestUsable) return [];
  const candidates = bundle.bindings.filter(binding => binding.phase === phase && binding.at === at);
  const unavailable = bundle.bindings.filter(binding => binding.phase === phase && binding.selected && binding.required && !binding.enabled
    && (binding.at === at || at === FEATURE_AUTHOR_AT && binding.at.startsWith('harness.') && !binding.reason?.includes('lifecycle_hooks_enabled')));
  const checks: CheckResult[] = unavailable.map(binding => ({
    id: `extension_required_binding_${binding.ability}_${binding.id}`,
    category: 'structure', description: `实例扩展所需绑定 ${binding.ability}/${binding.id} 可用`,
    severity: binding.severity ?? 'MAJOR', status: 'FAIL',
    details: `${binding.source} · ${binding.at} · ${binding.ref}: ${binding.reason}`,
    suggestion: '运行 /extension inspect 查看此绑定的缺口。',
  }));
  for (const binding of candidates) {
    if (binding.enabled && binding.action) checks.push(...actionProduceChecks(binding, projectRoot));
  }
  return checks;
}
