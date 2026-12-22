import * as fs from 'fs';
import * as path from 'path';
import * as YAML from 'yaml';
import type {
  HarnessResolvedProfile,
  ProfileCapabilitySpec,
  CapabilitySeverityKeyword,
  ExtensionBinding,
  ExtensionBindingTiming,
  ExtensionBundle,
  ExtensionPlugin,
  ExtensionValidationError,
  ExtensionMcpAction,
  ExtensionStoryWritePath,
} from './scripts/utils/types';
import { normalizeCapabilityKey, normalizeCapabilitiesMap } from './scripts/utils/capability-alias';
import { ordinaryFile, ordinaryPath } from './scripts/utils/extension-files';
import { normalizePhaseId } from './scripts/utils/phase-alias';
import { isInsideProjectRoot, realProjectPath, validateProjectRelativePath } from './scripts/utils/project-relative-path';
import { loadFrameworkConfig } from './config';
import { listWorkflowPhases, resolveWorkflowSpec } from './workflow-loader';
import { workflowFeaturePhases } from './scripts/utils/runtime-policy';
import { isExtensionActivationOutput, parseExtensionActivation, type ExtensionActivationStep } from './scripts/utils/extension-activation-contract';

export type { ExtensionBundle } from './scripts/utils/types';

const SEVERITY_SET = new Set<CapabilitySeverityKeyword>(['BLOCKER', 'SKIP', 'WARN', 'MAJOR', 'MINOR']);
const ACTION_SEVERITY_SET = new Set(['MAJOR', 'BLOCKER']);
const SAFE_ID = /^[a-z][a-z0-9_-]*$/;
const SHA256 = /^[a-f0-9]{64}$/;
const SAFE_SKILL = /^[a-zA-Z0-9_-]+$/;
export const EXTENSION_LOCAL_DIRECTORIES: readonly string[] = ['node_modules', '.npm-cache'];
export const DESIGN_SOURCE_TIMING = 'component-design.before_source_binding@1';
export const DESIGN_PUBLICATION_TIMING = 'component-design.after_design_completion@1';
export const STORY_PUBLICATION_REQUIREMENT_TIMING = 'story.publication_requirement@1';
export const STORY_LOCAL_TOOL_TIMING = 'story.local_tool@1';
export const STORY_VALIDATE_TIMING = 'story.validate@1';
export const STORY_REVIEW_TIMING = 'story.review@1';
const FRAMEWORK_ROOT = path.resolve(__dirname, '..');

function isDesignPlatformTiming(at: string): boolean {
  return at === DESIGN_SOURCE_TIMING || at === DESIGN_PUBLICATION_TIMING || at === STORY_PUBLICATION_REQUIREMENT_TIMING
    || at === STORY_LOCAL_TOOL_TIMING || at === STORY_VALIDATE_TIMING || at === STORY_REVIEW_TIMING;
}

type TimingResource = NonNullable<ExtensionBinding['resource']>;
export interface ExtensionTiming {
  id: string;
  scope: 'project' | 'feature' | 'harness';
  description: string;
  resources: TimingResource[];
  consumer?: string;
  consumers?: Partial<Record<TimingResource, string>>;
  event?: string;
  retired?: true;
}

export function readExtensionTimings(frameworkRoot = FRAMEWORK_ROOT): Map<string, ExtensionTiming> {
  const file = path.join(frameworkRoot, 'specs', 'lifecycle-hooks-schema.yaml');
  const schema = YAML.parse(fs.readFileSync(file, 'utf8')) as {
    schema_version?: string;
    hook_events: Array<{ id: string; version: number; description: string }>;
    hook_contributions: Pick<ExtensionTiming, 'scope' | 'resources' | 'consumers'>;
    contribution_timings: ExtensionTiming[];
  };
  const invalid = () => new Error(`无法读取时点协议 ${file}（需要完整的 lifecycle-hooks schema_version 1.0）`);
  if (schema?.schema_version !== '1.0' || !Array.isArray(schema.hook_events)
    || !Array.isArray(schema.contribution_timings) || schema.hook_contributions?.scope !== 'harness') throw invalid();
  const resourceTypes = new Set<TimingResource>(['hook_markdown', 'hook_script', 'knowledge_file', 'skill', 'mcp']);
  const timings = new Map<string, ExtensionTiming>();
  const register = (timing: ExtensionTiming) => {
    if (!timing || typeof timing.id !== 'string' || !/^[a-z][a-z0-9_.-]*@[1-9]\d*$/.test(timing.id)
      || timings.has(timing.id) || timing.retired !== undefined && timing.retired !== true || typeof timing.description !== 'string' || !timing.description.trim()
      || !['project', 'feature', 'harness'].includes(timing.scope) || !Array.isArray(timing.resources)
      || !timing.resources.length || timing.resources.some(resource => !resourceTypes.has(resource)
        || typeof (timing.consumers?.[resource] ?? timing.consumer) !== 'string')) throw invalid();
    timings.set(timing.id, timing);
  };
  for (const hook of schema.hook_events) {
    if (!hook || typeof hook.id !== 'string' || !SAFE_ID.test(hook.id) || !Number.isInteger(hook.version) || hook.version < 1) throw invalid();
    const id = `harness.${hook.id}@${hook.version}`;
    register({ ...schema.hook_contributions, id, event: hook.id, description: hook.description });
  }
  for (const timing of schema.contribution_timings) register(timing);
  return timings;
}


type LoadOptions = {
  frameworkRoot?: string;
  manifestRaw?: unknown;
  excludedPlugins?: ReadonlyMap<string, string>;
};

const dict = <T>(): Record<string, T> => Object.create(null) as Record<string, T>;
const has = (record: object, key: string): boolean => Object.prototype.hasOwnProperty.call(record, key);
const own = <T>(record: Record<string, T>, key: string): T | undefined => has(record, key) ? record[key] : undefined;
const isRecord = (value: unknown): value is Record<string, unknown> => Boolean(value) && typeof value === 'object' && !Array.isArray(value);
const unknownKeys = (value: Record<string, unknown>, allowed: readonly string[]): string[] =>
  Object.keys(value).filter(key => !allowed.includes(key));
const optionalString = (value: unknown): string | undefined => typeof value === 'string' && value.trim() ? value.trim() : undefined;

function emptyBundle(rootDir: string | null): ExtensionBundle {
  return {
    rootDir,
    manifestPath: null,
    manifestVersion: null,
    manifestUsable: true,
    bindings: [],
    activations: dict(),
    plugins: dict(),
    featurePhases: [],
    manualSkills: [],
    extensionCapabilities: dict(),
    phaseRuleOverlayPaths: dict(),
    skillAssetAbsPaths: dict(),
    errors: [],
  };
}

function diagnostic(code: string, message: string, file?: string): ExtensionValidationError {
  return { severity: 'MAJOR', code, message, path: file };
}

function safeResolve(root: string, relative: string): string {
  return realProjectPath(root, relative.trim(), 'extension 引用');
}

function existingFile(root: string, relative: string): string {
  const abs = safeResolve(root, relative);
  if (!fs.statSync(abs, { throwIfNoEntry: false })?.isFile()) throw new Error(`引用文件不可用：${relative}`);
  return abs;
}

export function isExtensionLocalPath(relative: string, steps: readonly ExtensionActivationStep[]): boolean {
  return relative.split('/').some(part => EXTENSION_LOCAL_DIRECTORIES.includes(process.platform === 'win32' ? part.toLowerCase() : part))
    || isExtensionActivationOutput(steps.filter(step => step.scope === 'local'), relative);
}

export function resolveExtensionSkills(
  root: string, id: string, raw: unknown, steps: readonly ExtensionActivationStep[],
  importedFile?: (relative: string) => boolean,
): { skills: ExtensionPlugin['skills']; errors: ExtensionValidationError[] } {
  const skills: ExtensionPlugin['skills'] = [];
  const errors: ExtensionValidationError[] = [];
  const fail = (code: string, message: string) => {
    errors.push({ ...diagnostic(code, `${id}：${message}`, path.join(root, 'manifest.yaml')), ability: id });
  };
  if (raw !== undefined && !isRecord(raw)) fail('provides_skills', 'provides.skills 必须是 Skill ID 到包内 SKILL.md 的映射');
  else if (isRecord(raw)) for (const [skillId, value] of Object.entries(raw)) {
    const declaration = `provides.skills.${skillId}${typeof value === 'string' ? ` = ${JSON.stringify(value)}` : ''}`;
    try {
      if (!SAFE_SKILL.test(skillId)) throw new Error('非法 Skill ID');
      if (typeof value !== 'string' || !value.trim()) throw new Error('须声明 SKILL.md 路径');
      if (!/(^|\/)SKILL\.md$/.test(value)) throw new Error('必须指向 SKILL.md');
      const relative = path.posix.normalize(validateProjectRelativePath(root, value, 'Skill 路径'));
      if (relative.split('/').some(part => part.toLowerCase() === '.git') || isExtensionLocalPath(relative, steps)) {
        throw new Error('引用位于不会随包导入的路径');
      }
      if (importedFile) {
        if (!importedFile(relative)) throw new Error('引用文件缺失或不随包导入');
      } else {
        const file = ordinaryFile(root, relative);
        const stat = fs.lstatSync(file, { throwIfNoEntry: false });
        if (!stat?.isFile() || stat.nlink !== 1) throw new Error('引用必须是存在的单链接普通文件');
        fs.closeSync(fs.openSync(file, 'r'));
      }
      skills.push({ pluginId: id, skillId, absPath: path.resolve(root, relative) });
    } catch (error) {
      fail('skill_missing', `${declaration}：${(error as Error).message}`);
    }
  }
  return { skills, errors };
}

function bindingTiming(raw: unknown): ExtensionBindingTiming | undefined {
  if (!isRecord(raw) || unknownKeys(raw, ['at', 'phase']).length) return undefined;
  const at = optionalString(raw.at);
  const phase = optionalString(raw.phase);
  if (!at || raw.phase !== undefined && !phase) return undefined;
  return phase ? { at, phase } : { at };
}

export function validateExtensionManifestRoot(
  raw: unknown, manifestPath?: string, expectedKind: 'host' | 'plugin' = 'host',
): ExtensionValidationError[] {
  const fail = (code: string, message: string) => [diagnostic(code, message, manifestPath)];
  if (!isRecord(raw)) return fail('manifest_not_object', 'manifest 根必须是 object');
  if (raw.kind === undefined && raw.plugins === undefined && ['1.0', '1.1', '2.0', '2.1'].includes(String(raw.schema_version))
    && ['name', 'provides', 'installations', 'phase_bindings'].some(field => has(raw, field))) {
    return fail('manifest_legacy_layout', '旧版扩展未加载，请按需手工整理后重新接入。');
  }
  if (raw.schema_version !== '2.0') return fail('manifest_schema_version', 'schema_version 必须为字符串 "2.0"');
  if (raw.kind !== expectedKind) return fail('manifest_kind', `这里必须使用 kind: ${expectedKind} 的清单`);

  const fields = expectedKind === 'host' ? ['schema_version', 'kind', 'plugins']
    : ['schema_version', 'kind', 'name', 'version', 'description', 'framework_compat', 'provides', 'bindings', 'activation'];
  const extra = unknownKeys(raw, fields);
  if (extra.length) return fail('manifest_unknown_field', `manifest 不支持字段：${extra.join(', ')}`);
  if (expectedKind === 'host') return isRecord(raw.plugins) ? [] : fail('plugins_shape', 'plugins 必须是插件 ID 映射');
  if (typeof raw.name !== 'string' || !SAFE_ID.test(raw.name)) return fail('manifest_name', '插件 name 必须是小写 slug');
  if (!optionalString(raw.version)) return fail('manifest_version', '插件 version 必须是非空字符串');
  for (const name of ['description', 'framework_compat']) {
    if (raw[name] !== undefined && !optionalString(raw[name])) return fail('manifest_field', `${name} 必须是非空字符串`);
  }
  for (const name of ['provides', 'bindings', 'activation']) {
    if (raw[name] !== undefined && !isRecord(raw[name])) return fail(`${name}_shape`, `${name} 必须是 object`);
  }
  return [];
}

function readManifest(bundle: ExtensionBundle, root: string, kind: 'host' | 'plugin', options?: LoadOptions, id?: string) {
  const manifestPath = path.join(root, 'manifest.yaml');
  let raw: unknown;
  try {
    raw = options && has(options, 'manifestRaw')
      ? options.manifestRaw : YAML.parse(fs.readFileSync(ordinaryFile(root, 'manifest.yaml'), 'utf8'));
  } catch (error) {
    bundle.errors.push({ ...diagnostic('manifest_yaml_parse', `无法读取清单：${(error as Error).message}`, manifestPath), ability: id });
    return undefined;
  }
  const errors = validateExtensionManifestRoot(raw, manifestPath, kind);
  bundle.errors.push(...errors.map(error => ({ ...error, ability: id })));
  return errors.length ? undefined : raw as Record<string, unknown>;
}

type Registration = Pick<ExtensionPlugin, 'source' | 'enabled' | 'bindings' | 'files' | 'binding_overrides' | 'in_place'>;

export function parseExtensionRegistration(raw: unknown, pluginRoot: string): Registration {
  if (!isRecord(raw) || unknownKeys(raw, ['source', 'enabled', 'bindings', 'binding_overrides', 'files', 'in_place']).length
    || !optionalString(raw.source) || typeof raw.enabled !== 'boolean' || !isRecord(raw.bindings) || !isRecord(raw.files)
    || raw.binding_overrides !== undefined && !isRecord(raw.binding_overrides) || raw.in_place !== undefined && raw.in_place !== true
    || Object.entries(raw.bindings).some(([id, enabled]) => !SAFE_ID.test(id) || typeof enabled !== 'boolean')) {
    throw new Error('登记须包含 source、enabled、bindings 和 files，绑定选择须为 boolean');
  }
  for (const [file, hash] of Object.entries(raw.files)) {
    if (typeof hash !== 'string' || !SHA256.test(hash) || path.posix.normalize(file) !== file
      || file === '.' || file.startsWith('./') || file.includes('\\') || file.endsWith('/')
      || validateProjectRelativePath(pluginRoot, file, 'plugins.files') !== file) {
      throw new Error(`无效的包内文件归属：${file}`);
    }
  }
  return raw as unknown as Registration;
}

export function loadInstanceExtensions(projectRoot: string, extensionDirRel?: string, options?: LoadOptions): ExtensionBundle {
  let root: string;
  try {
    const project = fs.realpathSync(projectRoot);
    root = ordinaryPath(project, extensionDirRel ?? loadFrameworkConfig(projectRoot).paths.extension_dir ?? 'doc/extensions', 'paths.extension_dir');
    const framework = path.resolve(options?.frameworkRoot ?? FRAMEWORK_ROOT);
    if (project !== framework && isInsideProjectRoot(framework, root)) throw new Error('paths.extension_dir 必须指向宿主内的独立扩展目录');
    const stat = fs.statSync(root, { throwIfNoEntry: false });
    if (!stat && !(options && has(options, 'manifestRaw'))) return emptyBundle(null);
    if (stat && !stat.isDirectory()) throw new Error('paths.extension_dir 必须指向目录');
  } catch (error) {
    const bundle = emptyBundle(null);
    bundle.manifestUsable = false;
    bundle.errors.push(diagnostic('extension_dir_path', (error as Error).message));
    return bundle;
  }

  const bundle = emptyBundle(root);
  const manifestPath = path.join(root, 'manifest.yaml');
  if (!(options && has(options, 'manifestRaw')) && !fs.lstatSync(manifestPath, { throwIfNoEntry: false })) return bundle;
  bundle.manifestPath = manifestPath;
  const manifest = readManifest(bundle, root, 'host', options);
  if (!manifest) {
    bundle.manifestUsable = false;
    return bundle;
  }
  bundle.manifestVersion = '2.0';
  const plugins = Object.entries(manifest.plugins as Record<string, unknown>);
  if (!plugins.length) return bundle;
  const context = loadContext(projectRoot, options, bundle);
  for (const [id, selection] of plugins) {
    try {
      if (!SAFE_ID.test(id)) throw new Error('插件 ID 须为小写 slug');
      const pluginRoot = path.join(root, id);
      const selected = parseExtensionRegistration(selection, pluginRoot);
      if (!fs.lstatSync(pluginRoot, { throwIfNoEntry: false })?.isDirectory()) throw new Error('已登记插件缺少独立目录');
      const raw = readManifest(bundle, pluginRoot, 'plugin', undefined, id);
      if (raw) readPlugin(bundle, context, pluginRoot, id, raw, selected, options?.excludedPlugins?.get(id));
    } catch (error) {
      bundle.errors.push({ ...diagnostic('plugin_registration', `${id}：${(error as Error).message}`, manifestPath), ability: id });
    }
  }
  return bundle;
}

function loadContext(projectRoot: string, options: LoadOptions | undefined, bundle: ExtensionBundle) {
  const frameworkRoot = options?.frameworkRoot ?? FRAMEWORK_ROOT;
  let harnessPhases = new Set<string>();
  let timings = new Map<string, ExtensionTiming>();
  try {
    const workflow = resolveWorkflowSpec(projectRoot, { frameworkRoot });
    bundle.featurePhases = workflowFeaturePhases(workflow, 'full');
    harnessPhases = new Set(listWorkflowPhases(workflow));
  } catch (error) {
    bundle.errors.push(diagnostic('manifest_workflow_unresolvable', (error as Error).message, bundle.manifestPath ?? undefined));
  }
  try {
    timings = readExtensionTimings(frameworkRoot);
  } catch (error) {
    bundle.errors.push(diagnostic('extension_timings_unavailable', (error as Error).message, bundle.manifestPath ?? undefined));
  }
  return { projectRoot, harnessPhases, timings, hooksEnabled: loadFrameworkConfig(projectRoot).lifecycle_hooks_enabled !== false };
}

function bindingResource(timing: ExtensionTiming | undefined, binding: ExtensionBinding, actions: unknown): TimingResource | undefined {
  if (timing?.event) {
    const ext = path.extname(binding.ref).toLowerCase();
    if (binding.kind === 'knowledge' && ext === '.md') return 'hook_markdown';
    if (binding.kind === 'action' && ext === '.mjs') return 'hook_script';
    return undefined;
  }
  if (binding.kind === 'knowledge') return 'knowledge_file';
  if (binding.kind !== 'action') return undefined;
  if (timing && isDesignPlatformTiming(timing.id)) {
    return path.extname(binding.ref) === '.mjs' ? 'hook_script' : undefined;
  }
  if (isRecord(actions) && has(actions, binding.ref)
    || timing?.resources.includes('mcp') && !timing.resources.includes('skill')) return 'mcp';
  return 'skill';
}

function storyRelativePath(projectRoot: string, value: unknown, label: string): string {
  const raw = optionalString(value);
  if (!raw || /[:\x00-\x1f\x7f]/.test(raw)) throw new Error(`${label} 须为本单输出根相对路径`);
  const normalized = path.posix.normalize(validateProjectRelativePath(projectRoot, raw, label));
  if (normalized === '.') throw new Error(`${label} 不得指向整个本单输出根`);
  return normalized;
}

function storyWritePaths(projectRoot: string, document: string, raw: unknown): ExtensionStoryWritePath[] {
  if (!Array.isArray(raw)) throw new Error('write_paths 须为本单资源声明数组');
  const result: ExtensionStoryWritePath[] = [];
  const comparable = (value: string) => process.platform === 'win32' ? value.toLowerCase() : value;
  const within = (file: string, parent: string) => comparable(file) === comparable(parent)
    || comparable(file).startsWith(comparable(parent) + '/');
  for (const entry of raw) {
    if (!isRecord(entry) || unknownKeys(entry, ['path', 'match', 'purpose', 'delivery', 'required', 'editor_source_required', 'remote_name']).length
      || (entry.match !== 'exact' && entry.match !== 'directory')
      || !optionalString(entry.purpose) || (entry.delivery !== undefined && entry.delivery !== 'production' && entry.delivery !== 'local' && entry.delivery !== 'archive')
      || (entry.required !== undefined && (typeof entry.required !== 'boolean' || entry.delivery === 'production'))
      || (entry.editor_source_required !== undefined && (entry.editor_source_required !== true || entry.delivery === 'production'))
      || (entry.remote_name !== undefined && (entry.delivery !== 'archive' || entry.match !== 'exact'))) {
      throw new Error('write_paths 项须声明 path、match、purpose 及适用的 delivery、required、editor_source_required、remote_name');
    }
    const target = storyRelativePath(projectRoot, entry.path, 'write_paths.path');
    if (within(target, document) || within(document, target) || result.some(item => within(target, item.path) || within(item.path, target))) {
      throw new Error(`Story 正文及资源声明不得重叠：${target}`);
    }
    const delivery = (entry.delivery ?? 'local') as ExtensionStoryWritePath['delivery'];
    const remote_name = entry.remote_name === undefined ? undefined : storyRelativePath(projectRoot, entry.remote_name, 'write_paths.remote_name');
    if (remote_name !== undefined && result.some(item => item.remote_name === remote_name)) {
      throw new Error(`Story 归档资源的 remote_name 不得重复：${remote_name}`);
    }
    result.push({ path: target, match: entry.match, purpose: optionalString(entry.purpose)!, delivery,
      ...(entry.required !== undefined ? { required: entry.required as boolean } : {}),
      ...(entry.editor_source_required === true ? { editor_source_required: true } : {}),
      ...(remote_name !== undefined ? { remote_name } : {}) });
  }
  return result;
}

/** A formal validator can only depend on exact, readable, single-link package files. */
export function storyValidationInputFile(rootDir: string, value: string): string {
  if (typeof value !== 'string' || !value.trim() || value !== value.trim() || /[:*?\[\]{}\x00-\x1f\x7f]/.test(value)) {
    throw new Error('validation_inputs 须声明包根相对的确切文件路径');
  }
  const relative = validateProjectRelativePath(rootDir, value, 'validation_inputs');
  if (relative.split('/').some(part => part.toLowerCase() === '.git')) {
    throw new Error(`validation_inputs 不得引用 Git 管理资料：${value}`);
  }
  const file = ordinaryFile(rootDir, relative);
  const stat = fs.lstatSync(file, { throwIfNoEntry: false });
  if (!stat?.isFile() || stat.nlink !== 1) throw new Error(`validation_inputs 引用须为存在的单链接普通文件：${value}`);
  fs.closeSync(fs.openSync(file, 'r'));
  return file;
}

function readPlugin(
  bundle: ExtensionBundle, context: ReturnType<typeof loadContext>, rootDir: string, id: string, raw: Record<string, unknown>,
  selection: Registration, unavailable?: string,
): void {
  const manifestPath = path.join(rootDir, 'manifest.yaml');
  const error = (code: string, message: string, binding?: ExtensionBinding) => {
    bundle.errors.push({ ...diagnostic(code, `${id}：${message}`, manifestPath), source: selection.source,
      ability: id, ...(binding ? { bindingId: binding.id, at: binding.at } : {}) });
  };
  if (raw.name !== id) {
    error('plugin_identity', `目录和已登记 ID 必须与提供方 name ${String(raw.name)} 一致`);
    return;
  }
  const plugin: ExtensionPlugin = {
    ...selection, id, rootDir, manifestPath, version: raw.version as string, skills: [],
    mcpActions: dict(), capabilities: dict(), phaseRuleOverlayPaths: dict(), skillAssetAbsPaths: dict(),
  };
  bundle.plugins[id] = plugin;

  const provides = (raw.provides ?? {}) as Record<string, unknown>;
  const extra = unknownKeys(provides, ['skills', 'mcp_actions', 'capabilities', 'phase_rules_overlays', 'skill_assets']);
  if (extra.length) error('provides_unknown_field', `provides 不支持字段：${extra.join(', ')}`);
  if (raw.activation !== undefined) {
    try {
      bundle.activations[id] = parseExtensionActivation(id, raw.activation);
    } catch (err) {
      unavailable = (err as Error).message;
      error('activation_steps', unavailable);
    }
  }
  const steps = bundle.activations[id] ?? [];
  const relativeRef = (absolute: string) => path.relative(rootDir, absolute).replace(/\\/g, '/');
  const localSteps = steps.filter(step => step.scope === 'local');
  const generated = (relative: string) => isExtensionActivationOutput(steps, relativeRef(safeResolve(rootDir, relative)));
  if (!selection.enabled) unavailable = '插件已停用';
  if (unavailable && selection.enabled) error('plugin_unavailable', unavailable);

  const resolvedSkills = resolveExtensionSkills(rootDir, id, provides.skills, steps);
  plugin.skills = resolvedSkills.skills;
  bundle.errors.push(...resolvedSkills.errors.map(issue => ({ ...issue, source: selection.source })));

  const readMap = (value: unknown, key: string, read: (key: string, entry: unknown) => void) => {
    if (value === undefined) return;
    if (!isRecord(value)) { error('provides_' + key, `${key} 必须是 object`); return; }
    for (const [name, entry] of Object.entries(value)) {
      try { read(name, entry); } catch (err) { error(key + '_entry', `${name}：${(err as Error).message}`); }
    }
  };
  readMap(provides.mcp_actions, 'mcp_actions', (name, entry) => {
    if (!SAFE_ID.test(name) || !isRecord(entry) || unknownKeys(entry, ['tool', 'required', 'severity', 'produces', 'usage']).length) {
      throw new Error('MCP 动作声明格式非法');
    }
    const tool = optionalString(entry.tool);
    const usage = optionalString(entry.usage);
    const severity = entry.severity ?? 'MAJOR';
    if (!tool || !usage || typeof entry.required !== 'boolean' || !ACTION_SEVERITY_SET.has(String(severity))
      || !Array.isArray(entry.produces) || !entry.produces.length || !entry.produces.every(item => optionalString(item))) {
      throw new Error('须包含 tool、usage、required、produces，severity 仅支持 MAJOR 或 BLOCKER');
    }
    const produces = (entry.produces as string[]).map(item => item.trim());
    plugin.mcpActions[name] = { id: name, tool, usage, required: entry.required, severity: severity as 'MAJOR' | 'BLOCKER',
      produces, produceAbsPaths: produces.map(item => realProjectPath(context.projectRoot, item, 'mcp_actions.produces')) };
  });

  const contributionPath = (relative: string): string => generated(relative) ? safeResolve(rootDir, relative) : existingFile(rootDir, relative);
  readMap(provides.capabilities, 'capabilities', (name, entry) => {
    if (!name.trim() || !isRecord(entry) || unknownKeys(entry, ['provider', 'severity']).length
      || typeof entry.provider !== 'string' || !SEVERITY_SET.has(entry.severity as CapabilitySeverityKeyword)) {
      throw new Error('能力须含有效 provider 和 severity');
    }
    plugin.capabilities[normalizeCapabilityKey(name)] = {
      provider: contributionPath(entry.provider), severity: entry.severity as CapabilitySeverityKeyword,
    };
  });
  readMap(provides.phase_rules_overlays, 'phase_rules_overlays', (phase, relative) => {
    const canonical = normalizePhaseId(phase, phase as 'spec');
    if (!context.harnessPhases.has(canonical) || typeof relative !== 'string') throw new Error('阶段或路径非法');
    plugin.phaseRuleOverlayPaths[canonical] = contributionPath(relative);
  });
  readMap(provides.skill_assets, 'skill_assets', (skillId, assets) => {
    if (!SAFE_SKILL.test(skillId) || !isRecord(assets)) throw new Error('Skill 资产须是名称到路径的映射');
    readMap(assets, 'skill_assets', (key, relative) => {
      if (!SAFE_SKILL.test(key) || typeof relative !== 'string' || skillId === 'component-design' && key === 'knowledge') {
        throw new Error('Skill 资产声明非法，设计知识使用 knowledge 绑定');
      }
      const file = safeResolve(rootDir, relative);
      if (!fs.existsSync(file) && !generated(relative)) throw new Error(`引用路径不可用：${relative}`);
      (plugin.skillAssetAbsPaths[skillId] ??= dict())[key] = file;
    });
  });

  const bindings = (raw.bindings ?? {}) as Record<string, unknown>;
  for (const [bindingId, value] of Object.entries(bindings)) {
    const data = isRecord(value) ? value : {};
    const at = optionalString(data.at) ?? '';
    const phase = optionalString(data.phase);
    const ref = optionalString(data.ref) ?? '';
    const kind = data.kind === 'knowledge' || data.kind === 'action' ? data.kind : undefined;
    const summary = optionalString(data.summary);
    const document = optionalString(data.document);
    const selected = selection.enabled && own(selection.bindings, bindingId) === true;
    const binding: ExtensionBinding = { source: selection.source, ability: id, id: bindingId, at, phase, ref, kind, summary, rootDir, selected, enabled: false };
    const overrides = selection.binding_overrides;
    const override = overrides ? own(overrides, bindingId) : undefined;
    if (override !== undefined) {
      binding.override = bindingTiming(override);
      if (binding.override) {
        binding.at = binding.override.at;
        binding.phase = binding.override.phase;
      }
    }
    const timing = context.timings.get(binding.at);
    const resource = binding.resource = bindingResource(context.timings.get(at), binding, provides.mcp_actions);
    binding.hookEvent = timing?.event;
    binding.timingDescription = timing?.description;
    binding.consumer = (resource && timing?.consumers?.[resource]) || timing?.consumer;
    const action = resource === 'mcp' ? own(plugin.mcpActions, ref) : undefined;
    const declaredAction = resource === 'mcp' && isRecord(provides.mcp_actions) ? own(provides.mcp_actions, ref) : undefined;
    binding.action = action;
    if (data.required === true || isRecord(declaredAction) && declaredAction.required === true) {
      binding.required = true;
      binding.severity = isRecord(declaredAction) && declaredAction.severity === 'BLOCKER' ? 'BLOCKER' : 'MAJOR';
    }

    let code = 'extension_binding_invalid';
    try {
      if (!SAFE_ID.test(bindingId) || !at || !kind || !ref
        || unknownKeys(data, ['at', 'kind', 'ref', 'phase', 'enabled_by_default', 'required', 'summary', 'document', 'write_paths', 'validation_inputs']).length
        || data.phase !== undefined && !phase || data.summary !== undefined && (!summary || kind !== 'knowledge')
        || data.required !== undefined && typeof data.required !== 'boolean'
        || data.enabled_by_default !== undefined && typeof data.enabled_by_default !== 'boolean') {
        throw new Error('绑定须含合法 ID、at、kind、ref 和适用的 phase');
      }
      if (override !== undefined && !binding.override) throw new Error('宿主时点覆盖须含 at 和适用的 phase');
      if (at !== binding.at && (isDesignPlatformTiming(at) || isDesignPlatformTiming(binding.at))) {
        throw new Error('设计取材与 Story 专用绑定只能由各自的原时点消费');
      }
      if (at === STORY_PUBLICATION_REQUIREMENT_TIMING && data.enabled_by_default === true) {
        throw new Error('Story 成文规则须由宿主显式启用');
      }
      if (at === STORY_VALIDATE_TIMING && data.enabled_by_default === true) {
        throw new Error('Story 正式专业校验须由宿主显式启用');
      }
      if (data.validation_inputs !== undefined) {
        if (at !== STORY_VALIDATE_TIMING || !Array.isArray(data.validation_inputs)) {
          throw new Error('仅 Story 正式专业校验可声明 validation_inputs 文件路径数组');
        }
        binding.validationInputs = [...new Set(data.validation_inputs.map(value => relativeRef(storyValidationInputFile(rootDir, value))))];
      }
      if (at === DESIGN_PUBLICATION_TIMING && kind === 'knowledge') {
        if (!document || !/\.md$/i.test(document)) {
          throw new Error('Story 写作知识须声明本单输出根相对的 Markdown 正文 document');
        }
        binding.document = storyRelativePath(context.projectRoot, document, 'document');
        if (data.write_paths !== undefined) binding.writePaths = storyWritePaths(context.projectRoot, binding.document, data.write_paths);
      } else if (data.document !== undefined || data.write_paths !== undefined) {
        throw new Error('仅 Story 写作知识可声明 document 和 write_paths');
      }
      if (!timing) {
        code = 'extension_binding_unknown_timing';
        throw new Error(`未知时点或版本：${binding.at}`);
      }
      const phases = timing.scope === 'feature' ? bundle.featurePhases : [...context.harnessPhases];
      if (timing.scope === 'project' ? binding.phase !== undefined : !binding.phase || !phases.includes(binding.phase)) {
        throw new Error(`时点 ${binding.at} 的 phase 不可用：${binding.phase ?? '未声明'}`);
      }
      if (!resource || !timing.resources.includes(resource)) throw new Error(`时点 ${binding.at} 不支持 ${kind}:${ref}`);
      if (resource === 'mcp') {
        if (!action) throw new Error(`缺少有效 provides.mcp_actions.${ref} 声明`);
      } else if (resource === 'skill') {
        binding.absPath = plugin.skills.find(item => item.skillId === ref)?.absPath;
        if (!binding.absPath) throw new Error(`缺少已声明的 Skill：${ref}`);
      } else {
        const platformTiming = isDesignPlatformTiming(binding.at);
        if (platformTiming && kind === 'knowledge' && !/\.md$/i.test(ref)) {
          throw new Error('Story 专用知识须引用包内的 Markdown 说明');
        }
        binding.absPath = platformTiming ? ordinaryFile(rootDir, ref) : safeResolve(rootDir, ref);
        const declaredOutput = relativeRef(binding.absPath);
        if (platformTiming && (fs.lstatSync(binding.absPath, { throwIfNoEntry: false })?.nlink ?? 0) > 1) {
          throw new Error('设计取材与 Story 专用资源不接受硬链接');
        }
        if (isExtensionActivationOutput(localSteps, declaredOutput)) binding.localOutput = true;
        if (binding.at === 'project.entry@1' && binding.localOutput) throw new Error('项目入口索引只能引用随仓知识');
        if (!fs.statSync(binding.absPath, { throwIfNoEntry: false })?.isFile()) {
          if (!isExtensionActivationOutput(steps, declaredOutput)) throw new Error(`引用文件不可用：${ref}`);
          binding.pendingGenerated = true;
        }
      }
    } catch (err) {
      binding.issue = (err as Error).message;
      error(override !== undefined ? 'installation_binding_override' : code, `${bindingId} (${binding.at})：${binding.issue}`, binding);
    }
    binding.reason = unavailable ?? binding.issue ?? (timing?.retired ? '时点已退役，仅供检视'
      : !selected ? '绑定未启用'
      : binding.hookEvent && !context.hooksEnabled ? 'lifecycle_hooks_enabled 已关闭'
      : binding.pendingGenerated ? '引用文件待准备步骤生成' : undefined);
    binding.enabled = !binding.reason;
    bundle.bindings.push(binding);
  }
  for (const bindingId of new Set([...Object.keys(selection.bindings), ...Object.keys(selection.binding_overrides ?? {})])) {
    if (!has(bindings, bindingId)) error('installation_binding_selection', `宿主选择找不到绑定 ${bindingId}`);
  }
  if (unavailable) return;

  bundle.manualSkills.push(...plugin.skills);
  for (const map of ['capabilities', 'phaseRuleOverlayPaths'] as const) {
    const output = map === 'capabilities' ? bundle.extensionCapabilities : bundle.phaseRuleOverlayPaths;
    for (const key of Object.keys(plugin[map])) {
      const previous = Object.values(bundle.plugins).find(other => other.id !== id && output[key] !== undefined
        && other[map][key] === output[key]);
      if (previous) error('plugin_contribution_conflict', `${map}.${key} 同时由 ${previous.id} 提供，当前使用 ${id}`);
    }
    if (map === 'capabilities') Object.assign(bundle.extensionCapabilities, plugin.capabilities);
    else Object.assign(bundle.phaseRuleOverlayPaths, plugin.phaseRuleOverlayPaths);
  }
  for (const [skillId, assets] of Object.entries(plugin.skillAssetAbsPaths)) {
    const existing = bundle.skillAssetAbsPaths[skillId] ??= dict();
    for (const [key, file] of Object.entries(assets)) {
      const previous = Object.values(bundle.plugins).find(other => other.id !== id && existing[key] !== undefined
        && other.skillAssetAbsPaths[skillId]?.[key] === existing[key]);
      if (previous) error('plugin_contribution_conflict', `skill_assets.${skillId}.${key} 同时由 ${previous.id} 提供，当前使用 ${id}`);
      existing[key] = file;
    }
  }
}

export function applyInstanceExtensions(
  resolved: HarnessResolvedProfile, projectRoot: string, extensionDirRel?: string, options?: LoadOptions,
): HarnessResolvedProfile {
  const bundle = loadInstanceExtensions(projectRoot, extensionDirRel, options);
  return {
    ...resolved,
    capabilities: normalizeCapabilitiesMap({ ...resolved.capabilities, ...bundle.extensionCapabilities }),
    extensionBundle: bundle,
  };
}
