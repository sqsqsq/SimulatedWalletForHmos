import * as fs from 'fs';
import * as path from 'path';
import { createHash } from 'crypto';
import * as YAML from 'yaml';
import { asRecord } from './component-blueprint-model';
import { stableStringify } from './evidence-bytes';
import { projectRootDriveSpellings, realProjectPath } from './project-relative-path';
import { STORY_VALIDATE_TIMING, resolveDesignExtensionBindings, storyValidationInputs } from './design-extension-action';
import type { ExtensionBinding } from './types';
import type { StoryDraft, StoryFile } from './story-publication-artifacts';
import type { PublicationFinding } from './story-publication-review';

export type StoryValidationChoice = { plugin: string; binding: string };
export type StoryValidationAcceptance = { kind: 'none' | 'bound' | 'from_sources'; ids: string[] };
export interface StoryValidationResult {
  status: 'pass' | 'findings';
  checked: string[];
  applicable_acceptance_ids: string[];
  evidence_refs: string[];
  findings: PublicationFinding[];
  no_applicable_reason?: string;
  scope_reason?: string;
}
export interface StoryValidationState {
  adopted: StoryValidationChoice;
  result?: { scope_sha256: string; implementation: ReturnType<typeof storyValidationImplementation>; validation: StoryValidationResult };
}

const hash = (bytes: Buffer | string) => createHash('sha256').update(bytes).digest('hex');
const relative = (root: string, file: string) => path.relative(root, file).replace(/\\/g, '/');
const nonempty = (value: unknown): value is string => typeof value === 'string' && !!value.trim();
const strings = (value: unknown): value is string[] => Array.isArray(value) && value.every(nonempty) && new Set(value).size === value.length;

export function selectStoryValidation(root: string, frameworkRoot: string, plugin: string, prior?: StoryValidationState) {
  const selected = resolveDesignExtensionBindings(root, STORY_VALIDATE_TIMING, plugin, frameworkRoot).filter(binding => binding.selected);
  if (selected.length > 1) throw new Error('本单同一提供方有多个已采用 Story 专业校验，请确定唯一绑定。');
  const binding = selected[0];
  if (!binding) {
    if (prior) throw new Error(`本单已采用 Story 专业校验 ${prior.adopted.plugin}:${prior.adopted.binding} 目前不可用。`);
    return undefined;
  }
  return { binding, adopted: { plugin: binding.ability, binding: binding.id } };
}

export function storyValidationImplementation(root: string, binding: ExtensionBinding) {
  if (!binding.enabled || binding.kind !== 'action' || binding.resource !== 'hook_script' || !binding.absPath) {
    throw new Error(`本单已采用 Story 专业校验不可用：${binding.ability}:${binding.id} ${binding.reason ?? ''}`);
  }
  const manifest = asRecord(YAML.parse(fs.readFileSync(path.join(binding.rootDir, 'manifest.yaml'), 'utf8')));
  if (!nonempty(manifest?.version)) throw new Error('Story 专业校验提供方版本不可核实。');
  return { plugin: binding.ability, binding: binding.id, version: manifest.version, ref: binding.ref,
    script: { path: relative(root, binding.absPath), sha256: hash(fs.readFileSync(binding.absPath)) },
    validation_inputs: storyValidationInputs(root, binding) };
}

export function storyArtifactMaterial(root: string, draft: StoryDraft) {
  const views = [...new Set(draft.view_paths)].sort().map(file => {
    try { return { path: file, sha256: hash(fs.readFileSync(realProjectPath(root, file, 'Story 查看入口'))) }; }
    catch { return { path: file, sha256: null }; }
  });
  const actualViews = views.filter((view): view is StoryFile => view.sha256 !== null);
  return { document: draft.document, resources: draft.resources, editor_sources: draft.editor_sources, views, actualViews };
}

interface ValidationMaterial {
  project_root: string;
  plugin_id: string;
  request_file: string;
  basis: unknown;
  rule_refs: StoryFile[];
  sources: StoryFile[];
  acceptance: StoryValidationAcceptance;
  current_scope_items?: unknown;
}

export function storyValidationMaterial(root: string, binding: ExtensionBinding, material: ValidationMaterial, draft: StoryDraft, rule: unknown) {
  const implementation = storyValidationImplementation(root, binding);
  const { document, resources, editor_sources, views, actualViews } = storyArtifactMaterial(root, draft);
  const payload = { ...material, document, resources, editor_sources, view_paths: actualViews, validation_inputs: implementation.validation_inputs };
  const fingerprint = (project_root: string) => hash(stableStringify({ payload: { ...payload, project_root }, implementation, draft_basis: draft.basis, views, rule }));
  const scope_sha256 = fingerprint(payload.project_root);
  const matchesScope = (recorded: string) => recorded === scope_sha256 || projectRootDriveSpellings(payload.project_root).slice(1)
    .some(spelling => fingerprint(spelling) === recorded);
  const input = { ...payload, scope_sha256 };
  const inputFiles = [...new Set([material.request_file, ...material.sources.map(file => file.path),
    ...material.rule_refs.map(file => file.path.split('#', 1)[0]), ...implementation.validation_inputs.map(file => file.path),
    implementation.script.path, document.path, ...resources.map(file => file.path),
    ...editor_sources.map(relation => relation.source.split('#', 1)[0]), ...views.map(file => file.path)])];
  const evidenceFiles = new Set(inputFiles.filter(file => file !== implementation.script.path));
  return { input, inputFiles, evidenceFiles, implementation, scope_sha256, matchesScope };
}

export function parseStoryValidationResult(result: Record<string, unknown>, material: ReturnType<typeof storyValidationMaterial>): StoryValidationResult | undefined {
  const validation = asRecord(result.validation);
  if (result.scope_sha256 !== material.scope_sha256 || !validation
    || (validation.status !== 'pass' && validation.status !== 'findings') || !strings(validation.checked)
    || !strings(validation.applicable_acceptance_ids) || !strings(validation.evidence_refs) || !validation.evidence_refs.length
    || !Array.isArray(validation.findings)) return undefined;
  const { acceptance } = material.input;
  if (acceptance.kind === 'none' && validation.applicable_acceptance_ids.length
    || acceptance.kind === 'bound' && stableStringify([...validation.applicable_acceptance_ids].sort()) !== stableStringify([...acceptance.ids].sort())
    || acceptance.kind === 'from_sources' && !nonempty(validation.scope_reason)
    || !validation.checked.length && (!nonempty(validation.no_applicable_reason) || validation.status !== 'pass')) return undefined;
  const evidence = (refs: string[]) => refs.every(ref => {
    const file = ref.split('#', 1)[0];
    return material.evidenceFiles.has(file) && fs.statSync(realProjectPath(material.input.project_root, file, 'Story 专业校验原件'), { throwIfNoEntry: false })?.isFile();
  });
  if (!evidence(validation.evidence_refs)) return undefined;
  const findings: PublicationFinding[] = [];
  for (const item of validation.findings) {
    const finding = asRecord(item);
    if (!finding || (finding.kind !== 'counterexample' && finding.kind !== 'missing_evidence') || !nonempty(finding.problem)
      || !strings(finding.evidence) || !finding.evidence.length || !evidence(finding.evidence) || !nonempty(finding.close_condition)) return undefined;
    findings.push({ kind: finding.kind, problem: finding.problem, evidence: finding.evidence, close_condition: finding.close_condition });
  }
  if ((validation.status === 'pass') !== (findings.length === 0)) return undefined;
  return { status: validation.status, checked: validation.checked, applicable_acceptance_ids: validation.applicable_acceptance_ids,
    evidence_refs: validation.evidence_refs, findings, ...(nonempty(validation.scope_reason) ? { scope_reason: validation.scope_reason } : {}),
    ...(nonempty(validation.no_applicable_reason) ? { no_applicable_reason: validation.no_applicable_reason } : {}) };
}
