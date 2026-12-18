// ============================================================================
// instance-skill-bridge — 按登记插件生成 Skill 跳板与 slash
// ============================================================================

import * as fs from 'fs';
import * as path from 'path';
import * as YAML from 'yaml';
import { loadFrameworkConfig, loadFrameworkConfigWithSources } from '../../config';
import { resolveGenericBundlePathsFromPaths } from './agent-bundle-paths';
import { posixRelativeFromSkillStubTo } from './materialize-agent-bundle-skills';
import { isClaudeKernelAdapter, type ExtensionManualSkill } from './types';
import { extensionTrackedTextEol, ordinaryFile, ordinaryPath, relativeExtensionPath, removeExtensionFile, writeExtensionFileAtomic, type ObserveExtensionWrite } from './extension-files';

const MAX_BRIDGE_ID_LENGTH = 120;

export interface ExtensionSkillScanRow {
  pluginId: string;
  sourceSlug: string;
  skillMdAbs: string;
  /** POSIX 路径，相对于实例工程根 */
  skillMdRepoRel: string;
}

export interface ResolvedBridgeTarget {
  pluginId: string;
  sourceSlug: string;
  bridgeId: string;
  conflict: boolean;
  skillMdRepoRel: string;
}

export function sanitizeBridgeSlug(slug: string): string {
  const s = slug
    .trim()
    .replace(/[^a-zA-Z0-9_-]+/g, '-')
    .replace(/^-+|-+$/g, '')
    .slice(0, MAX_BRIDGE_ID_LENGTH);
  return s.length > 0 ? s : 'skill';
}

export function loadReservedBridgeIds(frameworkDir: string): Set<string> {
  const reserved = new Set<string>();
  const sharedBridge = path.join(
    frameworkDir,
    'agents',
    'shared',
    'agent-bundle',
    'templates',
    'skills-bridge',
  );
  if (fs.existsSync(sharedBridge)) {
    for (const ent of fs.readdirSync(sharedBridge, { withFileTypes: true })) {
      if (ent.isDirectory()) {
        reserved.add(ent.name);
      }
    }
  }
  const claudeCmds = path.join(frameworkDir, 'agents', 'claude', 'templates', 'commands');
  if (fs.existsSync(claudeCmds)) {
    for (const fn of fs.readdirSync(claudeCmds)) {
      if (fn.toLowerCase().endsWith('.md')) {
        reserved.add(fn.replace(/\.md$/i, ''));
      }
    }
  }
  return reserved;
}

export function extensionSkillRows(projectRoot: string, skills: readonly ExtensionManualSkill[]): ExtensionSkillScanRow[] {
  return skills.map(({ pluginId, skillId, absPath }) => ({
    pluginId, sourceSlug: skillId, skillMdAbs: absPath,
    skillMdRepoRel: path.relative(projectRoot, absPath).replace(/\\/g, '/'),
  })).sort((a, b) => a.sourceSlug.localeCompare(b.sourceSlug) || a.pluginId.localeCompare(b.pluginId));
}

export function resolveBridgeTargets(
  rows: ExtensionSkillScanRow[],
  reserved: Set<string>,
): { targets: ResolvedBridgeTarget[]; warnings: string[] } {
  const warnings: string[] = [];
  const used = new Map([...reserved].map(id => [id.toLowerCase(), '框架预留入口']));
  const targets: ResolvedBridgeTarget[] = [];

  for (const row of rows) {
    const base = sanitizeBridgeSlug(row.sourceSlug);
    let bridgeId = base;
    let conflict = false;
    const occupied = used.get(bridgeId.toLowerCase());
    if (occupied) {
      conflict = true;
      const alternative = sanitizeBridgeSlug(`ext-${base}`);
      bridgeId = alternative;
      let i = 2;
      while (used.has(bridgeId.toLowerCase())) {
        const suffix = `-${i}`;
        bridgeId = alternative.slice(0, MAX_BRIDGE_ID_LENGTH - suffix.length) + suffix;
        i++;
      }
      warnings.push(
        `[instance-skill-bridge] 插件 "${row.pluginId}" 的 Skill "${row.sourceSlug}" 与 ${occupied} 冲突，已改用 bridge id "${bridgeId}"。`,
      );
    }
    used.set(bridgeId.toLowerCase(), '插件 ' + row.pluginId);
    targets.push({
      pluginId: row.pluginId,
      sourceSlug: row.sourceSlug,
      bridgeId,
      conflict,
      skillMdRepoRel: row.skillMdRepoRel,
    });
  }
  return { targets, warnings };
}

export function formatExtensionSkillSectionMarkdown(
  targets: ResolvedBridgeTarget[],
): string {
  if (targets.length === 0) {
    return '';
  }
  const lines: string[] = [
    '',
    '### 实例扩展 Skill',
    '',
    '调用对应桥接入口先准备本工作区，再读取插件 Skill。',
    '',
    '| 标识 | 插件 | Skill 路径 |',
    '|------|------|-----------|',
  ];
  for (const t of targets) {
    const label = t.conflict ? '`' + t.bridgeId + '`（原名 `' + t.sourceSlug + '`）' : '`' + t.bridgeId + '`';
    lines.push(`| ${label} | ${t.pluginId} | ${t.skillMdRepoRel} |`);
  }
  lines.push('');
  return lines.join('\n');
}

export interface AdapterInstanceBridgeYaml {
  skill_stub_target_dir?: string;
  commands_target_dir?: string;
}

export function parseInstanceSkillBridgeFromAdapter(adapterYamlText: string): AdapterInstanceBridgeYaml | null {
  const doc = YAML.parse(adapterYamlText) as Record<string, unknown>;
  const raw = doc?.instance_skill_bridge;
  if (raw === undefined || raw === null) {
    return parseCommandsOnlyBridge(doc);
  }
  if (typeof raw !== 'object' || Array.isArray(raw)) {
    return null;
  }
  const o = raw as Record<string, unknown>;
  const skill_stub_target_dir =
    typeof o.skill_stub_target_dir === 'string' ? o.skill_stub_target_dir.trim() : undefined;
  const commands_target_dir =
    typeof o.commands_target_dir === 'string' ? o.commands_target_dir.trim() : undefined;
  if (!skill_stub_target_dir && !commands_target_dir) {
    return parseCommandsOnlyBridge(doc);
  }
  return { skill_stub_target_dir, commands_target_dir };
}

function parseCommandsOnlyBridge(doc: Record<string, unknown>): AdapterInstanceBridgeYaml | null {
  const commands = doc?.commands;
  if (!commands || typeof commands !== 'object' || Array.isArray(commands)) {
    return null;
  }
  const commands_target_dir =
    typeof (commands as Record<string, unknown>).target_dir === 'string'
      ? ((commands as Record<string, unknown>).target_dir as string).trim()
      : undefined;
  return commands_target_dir ? { commands_target_dir } : null;
}

export function parseSkillBridgeTargetDir(adapterYamlText: string): string | undefined {
  const doc = YAML.parse(adapterYamlText) as Record<string, unknown>;
  const raw = doc?.skill_bridge;
  if (!raw || typeof raw !== 'object' || Array.isArray(raw)) {
    return undefined;
  }
  const td = (raw as Record<string, unknown>).target_dir;
  return typeof td === 'string' && td.trim() ? td.trim() : undefined;
}

export function parseCommandsTargetDir(adapterYamlText: string): string | undefined {
  const inst = parseInstanceSkillBridgeFromAdapter(adapterYamlText);
  if (inst?.commands_target_dir) {
    return inst.commands_target_dir;
  }
  const doc = YAML.parse(adapterYamlText) as Record<string, unknown>;
  const commands = doc?.commands;
  if (!commands || typeof commands !== 'object' || Array.isArray(commands)) {
    return undefined;
  }
  const td = (commands as Record<string, unknown>).target_dir;
  return typeof td === 'string' && td.trim() ? td.trim() : undefined;
}

/** @deprecated 使用 posixRelativeFromSkillStubTo */
export function posixRelativeFromCursorSkillStubTo(skillMdRepoRelPosix: string): string {
  return posixRelativeFromSkillStubTo('.cursor/skills/placeholder/SKILL.md', skillMdRepoRelPosix);
}

/** `.claude/commands/<bridgeId>.md` → 正文 SKILL.md 的相对链接 */
export function posixRelativeFromClaudeCommandTo(skillMdRepoRelPosix: string): string {
  return `../../${skillMdRepoRelPosix}`;
}

export function resolveSkillStubTargetDir(
  repoRoot: string,
  frameworkDir: string,
  agentAdapter: string,
): string | undefined {
  const adapterPath = path.join(frameworkDir, 'agents', agentAdapter, 'adapter.yaml');
  if (!fs.existsSync(adapterPath)) {
    return undefined;
  }
  const adapterText = fs.readFileSync(adapterPath, 'utf8');
  const bridgeCfg = parseInstanceSkillBridgeFromAdapter(adapterText);
  if (bridgeCfg?.skill_stub_target_dir) {
    return bridgeCfg.skill_stub_target_dir;
  }
  const skillBridgeDir = parseSkillBridgeTargetDir(adapterText);
  if (skillBridgeDir) {
    return skillBridgeDir;
  }
  if (agentAdapter === 'generic') {
    try {
      const cfg = loadFrameworkConfig(repoRoot);
      return resolveGenericBundlePathsFromPaths(cfg.paths).skillsDir;
    } catch {
      return undefined;
    }
  }
  return undefined;
}

/** 物化后的内置 skill 入口（相对 projectRoot）；不存在则 exists=false */
export function resolveMaterializedBuiltinSkillEntryRel(
  projectRoot: string,
  frameworkDir: string,
  adapter: string,
  skillId: string,
  commandId: string,
): { rel: string; exists: boolean } | null {
  const name = adapter.trim().toLowerCase();
  // claude-kernel 家族（plan c7a9e2f4 #11）：manifest 驱动——读**本 adapter** 的
  // agents/<name>/adapter.yaml 解析 commands target_dir（claude→.claude/commands，
  // codeagent→.cac/commands），不再写死 claude 目录。默认兜底仅保留 claude 的
  // 历史缺省；codeagent adapter.yaml 恒声明 target_dir，解析不到属异常 → null（不猜）。
  if (isClaudeKernelAdapter(name)) {
    const adapterPath = path.join(frameworkDir, 'agents', name, 'adapter.yaml');
    if (!fs.existsSync(adapterPath)) {
      return null;
    }
    const commandsDir =
      parseCommandsTargetDir(fs.readFileSync(adapterPath, 'utf8'))
      ?? (name === 'claude' ? '.claude/commands' : null);
    if (!commandsDir) {
      return null;
    }
    const rel = path.posix.join(commandsDir.replace(/\\/g, '/'), `${commandId}.md`);
    const abs = path.join(projectRoot, ...rel.split('/'));
    return { rel, exists: fs.existsSync(abs) };
  }
  const stubDir = resolveSkillStubTargetDir(projectRoot, frameworkDir, name);
  if (!stubDir) {
    return null;
  }
  const rel = path.posix.join(stubDir.replace(/\\/g, '/'), skillId, 'SKILL.md');
  const abs = path.join(projectRoot, ...rel.split('/'));
  return { rel, exists: fs.existsSync(abs) };
}

function renderExtensionBridge(
  ownership: ExtensionBridgeOwnership, targetRel: string, frameworkDir: string, projectRoot: string,
): string {
  const { bridgeId, pluginId, skillId, sourceRel } = ownership;
  const harnessRel = path.relative(projectRoot, path.join(frameworkDir, 'harness')).replace(/\\/g, '/');
  const skillArgument = skillId.startsWith('-') ? `--skill=${skillId}` : `--skill ${skillId}`;
  const command = `npm --prefix "${harnessRel}" run extension -- prepare-skill --plugin ${pluginId} ${skillArgument}`;
  const commandBridge = ownership.kind === 'command';
  const skillRel = posixRelativeFromSkillStubTo(targetRel, sourceRel).replace(/[%?#<>\r\n]/g, encodeURIComponent);
  return [
    '---',
    ...(commandBridge ? [] : [`name: ${bridgeId}`]),
    `description: 实例扩展 Skill：${bridgeId}`,
    ...(commandBridge ? ['argument-hint: optional-args'] : []),
    '---',
    '',
    `# /${bridgeId} 实例扩展`,
    '',
    ...(commandBridge ? ['**用户输入**：$ARGUMENTS', ''] : []),
    '从项目根执行准备命令。',
    '',
    '~~~shell',
    command,
    '~~~',
    '',
    `仅在命令成功后，完整读取 [${sourceRel}](<${skillRel}>) 并按其步骤执行。准备失败时报告命令输出并停止调用此 Skill。`,
    '',
  ].join('\n');
}

export interface EmitInstanceSkillBridgeResult {
  warnings: string[];
  filesWritten: string[];
  filesRemoved: string[];
  driftedFiles: string[];
  untouchedFiles: string[];
  conflicts: InstanceBridgeConflict[];
}

type ExtensionBridgeKind = 'skill_stub' | 'command';

interface ExtensionBridgeOwnership {
  kind: ExtensionBridgeKind;
  adapter?: string;
  bridgeId: string;
  pluginId: string;
  skillId: string;
  sourceRel: string;
}

const OWNERSHIP_PREFIX = '# agent-maison:instance-extension-bridge ';

function withOwnership(body: string, ownership: ExtensionBridgeOwnership): string {
  const lines = body.split('\n');
  lines.splice(1, 0, `${OWNERSHIP_PREFIX}${JSON.stringify(ownership)}`);
  return lines.join('\n');
}

function readOwnership(body: string): ExtensionBridgeOwnership | null {
  const line = body.split(/\r?\n/, 5).find(item => item.startsWith(OWNERSHIP_PREFIX));
  if (!line) return null;
  try {
    const value = JSON.parse(line.slice(OWNERSHIP_PREFIX.length)) as Partial<ExtensionBridgeOwnership>;
    if (
      (value.kind === 'skill_stub' || value.kind === 'command')
      && (value.adapter === undefined || typeof value.adapter === 'string')
      && typeof value.bridgeId === 'string'
      && typeof value.pluginId === 'string' && /^[a-z][a-z0-9_-]*$/.test(value.pluginId)
      && typeof value.skillId === 'string' && /^[a-zA-Z0-9_-]+$/.test(value.skillId)
      && typeof value.sourceRel === 'string'
    ) {
      return value as ExtensionBridgeOwnership;
    }
  } catch {
    // 无法凭损坏的标记证明归属。
  }
  return null;
}

function canonicalOwnedBridge(
  ownership: ExtensionBridgeOwnership,
  targetRel: string,
  frameworkDir: string,
  projectRoot: string,
): string {
  return withOwnership(renderExtensionBridge(ownership, targetRel, frameworkDir, projectRoot), ownership);
}

function directBridgeCandidates(base: string, kind: ExtensionBridgeKind): string[] {
  if (!fs.lstatSync(base, { throwIfNoEntry: false })?.isDirectory()) return [];
  if (kind === 'command') {
    return fs.readdirSync(base, { withFileTypes: true })
      .flatMap(entry => {
        if (!entry.isFile() || !/\.md$/i.test(entry.name)) return [];
        const absolute = path.join(base, entry.name);
        const conventional = absolute.replace(/\.md$/i, '.md');
        if (absolute === conventional || (fs.lstatSync(conventional, { throwIfNoEntry: false })?.isFile()
          && fs.realpathSync.native(conventional) === fs.realpathSync.native(absolute))) return [absolute];
        return [];
      });
  }
  const out: string[] = [];
  for (const entry of fs.readdirSync(base, { withFileTypes: true })) {
    if (!entry.isDirectory()) continue;
    const candidate = path.join(base, entry.name, 'SKILL.md');
    if (fs.lstatSync(candidate, { throwIfNoEntry: false })?.isFile()) out.push(candidate);
  }
  return out;
}

export interface InstanceBridgeArtifactInspection {
  adapter: string;
  bridgeId: string;
  pluginId?: string;
  skillId?: string;
  sourceRel?: string;
  path: string;
  state: 'present' | 'missing' | 'stale' | 'drifted' | 'unowned' | 'orphan' | 'unsafe';
  overwriteAllowed: boolean;
}

interface InstanceBridgeConflict extends Pick<InstanceBridgeArtifactInspection,
  'adapter' | 'pluginId' | 'path' | 'state' | 'overwriteAllowed'> {
  written: boolean;
}

interface InstanceBridgeOptions {
  repoRoot: string;
  frameworkDir: string;
  agentAdapter: string;
  reserved?: Set<string>;
  skills: readonly ExtensionManualSkill[];
}

interface PlannedBridge {
  artifact: InstanceBridgeArtifactInspection;
  currentTarget: boolean;
  write?: { bytes: string; createOnly: boolean };
  remove?: ExtensionBridgeKind;
}

export function materializedExtensionAdapters(projectRoot: string): string[] {
  const raw = loadFrameworkConfigWithSources(projectRoot).projectRaw;
  if (!Array.isArray(raw?.materialized_adapters)) return [];
  return [...new Set(raw.materialized_adapters
    .filter((value): value is string => typeof value === 'string' && /^[a-z0-9_-]+$/.test(value.trim()))
    .map(value => value.trim()))];
}

export function quoteExtensionShellArgument(value: string): string {
  if (/^[a-zA-Z0-9_./-]+$/.test(value)) return value;
  if (/^[\p{L}\p{N} ._:/-]+$/u.test(value)) return `"${value}"`;
  return process.platform === 'win32'
    ? `'${value.replace(/['‘’]/g, '$&$&')}'` : `'${value.replace(/'/g, "'\\''")}'`;
}

export function bridgeMaterializeCommand(projectRoot: string, frameworkDir: string, overwrite: readonly string[] = []): string {
  const harness = relativeExtensionPath(projectRoot, path.join(frameworkDir, 'harness'));
  const args = ['npm', '--prefix', harness, 'run', 'extension', '--', 'materialize'];
  if (harness !== 'framework/harness' && harness !== 'harness') args.push('--project-root', projectRoot.replace(/\\/g, '/'));
  for (const target of new Set(overwrite)) args.push('--overwrite', target.startsWith('-') ? `./${target}` : target);
  return args.map(quoteExtensionShellArgument).join(' ');
}

interface BridgeFileLocation {
  absolute: string;
  relative: string;
  parentForCreate?: string;
}

function bridgeFileLocator(repoRoot: string) {
  const realRoot = fs.realpathSync.native(repoRoot);
  return (relative: string): BridgeFileLocation => {
    const target = ordinaryFile(repoRoot, relative);
    let ancestor = target;
    while (!fs.lstatSync(ancestor, { throwIfNoEntry: false })) {
      const parent = path.dirname(ancestor);
      if (parent === ancestor) throw new Error(`找不到桥接父目录：${relative}`);
      ancestor = parent;
    }
    const realAncestor = fs.realpathSync.native(ancestor);
    const absolute = path.join(realAncestor, path.relative(ancestor, target));
    return {
      absolute, relative: relativeExtensionPath(realRoot, absolute),
      parentForCreate: ancestor === target ? undefined : realAncestor,
    };
  };
}

function assertBridgeWritable({ absolute, parentForCreate }: BridgeFileLocation): void {
  if (!parentForCreate) {
    if (fs.lstatSync(absolute).nlink !== 1) throw new Error('桥接入口为硬链接');
    fs.accessSync(absolute, fs.constants.W_OK);
  }
  fs.accessSync(parentForCreate ?? path.dirname(absolute), fs.constants.W_OK | fs.constants.X_OK);
}

function planInstanceSkillBridge(options: InstanceBridgeOptions, locate = bridgeFileLocator(options.repoRoot)) {
  const { repoRoot, frameworkDir, agentAdapter } = options;
  const warnings: string[] = [];
  const checkoutEol = extensionTrackedTextEol(repoRoot);
  const matches = (relative: string, actual: string, canonical: string) => actual === canonical
    || actual === canonical.replace(/\n/g, '\r\n') && checkoutEol(relative) === 'crlf';
  const adapterPath = path.join(frameworkDir, 'agents', agentAdapter, 'adapter.yaml');
  const bridgeCfg = fs.existsSync(adapterPath)
    ? parseInstanceSkillBridgeFromAdapter(fs.readFileSync(adapterPath, 'utf8')) : null;
  const dirs = [
    { directory: resolveSkillStubTargetDir(repoRoot, frameworkDir, agentAdapter), kind: 'skill_stub' },
    { directory: bridgeCfg?.commands_target_dir, kind: 'command' },
  ] as const;
  const supported = dirs.some(item => item.directory);
  const resolved = resolveBridgeTargets(extensionSkillRows(repoRoot, options.skills), options.reserved ?? loadReservedBridgeIds(frameworkDir));
  if (supported) warnings.push(...resolved.warnings);
  else if (agentAdapter === 'generic') warnings.push('[instance-skill-bridge] generic：未配置 paths.agent_bundle_root，跳过扩展 skill 跳板');

  const bridges = new Map<string, PlannedBridge>();
  const roots: Array<{ base: string; kind: ExtensionBridgeKind }> = [];
  for (const { directory, kind } of dirs) {
    if (!directory) continue;
    const base = path.resolve(repoRoot, directory.replace(/\\/g, '/'));
    let safe = true;
    try { ordinaryPath(repoRoot, directory, 'instance extension bridge'); roots.push({ base, kind }); }
    catch {
      safe = false;
      warnings.push(`[instance-skill-bridge] 保留无法安全清理的目录：${directory}`);
    }
    for (const target of resolved.targets) {
      const abs = kind === 'skill_stub' ? path.join(base, target.bridgeId, 'SKILL.md') : path.join(base, `${target.bridgeId}.md`);
      const targetRel = relativeExtensionPath(repoRoot, abs);
      const ownership = { kind, bridgeId: target.bridgeId, pluginId: target.pluginId, skillId: target.sourceSlug, sourceRel: target.skillMdRepoRel };
      const artifact: InstanceBridgeArtifactInspection = {
        adapter: agentAdapter, bridgeId: target.bridgeId, pluginId: target.pluginId,
        skillId: target.sourceSlug, sourceRel: target.skillMdRepoRel,
        path: targetRel, state: 'unsafe', overwriteAllowed: false,
      };
      const planned: PlannedBridge = { artifact, currentTarget: true };
      if (!safe) {
        bridges.set(targetRel, planned);
        continue;
      }
      let location: BridgeFileLocation;
      let current: string | undefined;
      try {
        location = locate(targetRel);
        artifact.path = location.relative;
        current = location.parentForCreate ? undefined : fs.readFileSync(location.absolute, 'utf8');
      } catch {
        bridges.set(artifact.path, planned);
        continue;
      }
      const relative = artifact.path;
      bridges.set(relative, planned);

      const body = canonicalOwnedBridge(ownership, relative, frameworkDir, repoRoot);
      if (current === undefined) {
        try { assertBridgeWritable(location); } catch { continue; }
        artifact.state = 'missing';
        planned.write = { bytes: body, createOnly: true };
      } else if (matches(relative, current, body)) {
        artifact.state = 'present';
      } else {
        const prior = readOwnership(current);
        if (prior && matches(relative, current, canonicalOwnedBridge(prior, relative, frameworkDir, repoRoot))) {
          artifact.state = prior.kind === kind && prior.bridgeId === target.bridgeId && prior.pluginId === target.pluginId
            && prior.skillId === target.sourceSlug && prior.sourceRel === target.skillMdRepoRel ? 'present' : 'stale';
        } else {
          try { assertBridgeWritable(location); } catch { continue; }
          artifact.state = current.includes(OWNERSHIP_PREFIX) ? 'drifted' : 'unowned';
          artifact.overwriteAllowed = true;
        }
        planned.write = { bytes: checkoutEol(relative) === 'crlf' ? body.replace(/\n/g, '\r\n') : body, createOnly: false };
      }
    }
  }

  for (const { base, kind } of roots) {
    let candidates: string[];
    try { candidates = directBridgeCandidates(base, kind); }
    catch {
      warnings.push(`[instance-skill-bridge] 保留无法安全清理的目录：${relativeExtensionPath(repoRoot, base)}`);
      continue;
    }
    for (const abs of candidates) {
      let location: BridgeFileLocation;
      try { location = locate(relativeExtensionPath(repoRoot, abs)); } catch { continue; }
      const { relative, absolute } = location;
      if (bridges.has(relative)) continue;
      const current = fs.readFileSync(absolute, 'utf8');
      const ownership = readOwnership(current);
      if (ownership ? ownership.kind !== kind : !current.includes(OWNERSHIP_PREFIX)) continue;
      const owned = ownership && matches(relative, current, canonicalOwnedBridge(ownership, relative, frameworkDir, repoRoot));
      const bridgeId = ownership?.bridgeId ?? (kind === 'command' ? path.basename(absolute).replace(/\.md$/i, '') : path.basename(path.dirname(absolute)));
      bridges.set(relative, { currentTarget: false, artifact: {
        adapter: agentAdapter, bridgeId, pluginId: ownership?.pluginId, skillId: ownership?.skillId, sourceRel: ownership?.sourceRel,
        path: relative, state: owned ? 'orphan' : 'drifted', overwriteAllowed: false,
      }, ...(owned ? { remove: kind } : {}) });
    }
  }

  return { supported, targets: resolved.targets, warnings, bridges };
}

export function inspectInstanceSkillBridge(options: InstanceBridgeOptions) {
  const { supported, targets, bridges } = planInstanceSkillBridge(options);
  return { supported, targets, artifacts: [...bridges.values()].map(item => item.artifact).sort((a, b) => a.path.localeCompare(b.path)) };
}

export function inspectInstanceSkillBridgeArtifacts(options: InstanceBridgeOptions): InstanceBridgeArtifactInspection[] {
  return inspectInstanceSkillBridge(options).artifacts;
}

export function planInstanceSkillBridgeWrites(
  options: Omit<InstanceBridgeOptions, 'agentAdapter'> & { adapters: readonly string[] },
  requestedOverwrites: readonly string[] = [],
) {
  const locate = bridgeFileLocator(options.repoRoot);
  const plans = options.adapters.map(adapter => ({ adapter, ...planInstanceSkillBridge({ ...options, agentAdapter: adapter }, locate) }));
  const expected = new Map<string, InstanceBridgeArtifactInspection>();
  for (const { bridges } of plans) for (const { artifact, currentTarget } of bridges.values()) {
    if (currentTarget && (!expected.has(artifact.path) || artifact.state !== 'unsafe')) expected.set(artifact.path, artifact);
  }
  const overwrite = new Set(requestedOverwrites.map(requested => {
    try {
      const location = locate(requested);
      const artifact = expected.get(location.relative);
      if (!artifact || artifact.state === 'unsafe') throw new Error('不是当前可安全物化的扩展桥');
      assertBridgeWritable(location);
      return location.relative;
    } catch (error) {
      throw new Error(`--overwrite ${JSON.stringify(requested)}：${(error as Error).message}`);
    }
  }));
  return (observeWrite?: ObserveExtensionWrite) => {
    const written = new Set<string>();
    const removed = new Set<string>();
    return plans.map(({ adapter, bridges, warnings }) => {
      const result: EmitInstanceSkillBridgeResult = { warnings, filesWritten: [], filesRemoved: [], driftedFiles: [], untouchedFiles: [], conflicts: [] };
      for (const { artifact, currentTarget, write, remove } of bridges.values()) {
        const { path: relative, pluginId, state, overwriteAllowed } = artifact;
        if (!currentTarget && expected.has(relative)) continue;
        if (write && (!overwriteAllowed || overwrite.has(relative))) {
          const location = locate(relative);
          if (!written.has(location.relative)) {
            if (overwriteAllowed) assertBridgeWritable(location);
            writeExtensionFileAtomic(location.absolute, write.bytes, write.createOnly, observeWrite);
            written.add(location.relative);
            result.filesWritten.push(location.relative);
          }
          if (!overwriteAllowed) continue;
        }
        if (remove) {
          if (removed.has(relative)) continue;
          const absolute = ordinaryFile(options.repoRoot, relative);
          removeExtensionFile(absolute, observeWrite);
          if (remove === 'skill_stub' && fs.readdirSync(path.dirname(absolute)).length === 0) fs.rmdirSync(path.dirname(absolute));
          removed.add(relative);
          result.filesRemoved.push(relative);
          continue;
        }
        if (state !== 'unsafe' && state !== 'drifted' && state !== 'unowned') continue;
        const replaced = overwriteAllowed && written.has(relative);
        result.conflicts.push({ adapter, pluginId, path: relative, state, overwriteAllowed, written: replaced });
        if (replaced) continue;
        if (state === 'drifted') result.driftedFiles.push(relative);
        else result.untouchedFiles.push(relative);
        warnings.push(`[instance-skill-bridge] ${overwriteAllowed ? '保留入口冲突' : '保留路径，请手工处理'}：${relative}`);
      }
      return { adapter, ...result };
    });
  };
}

export function emitInstanceSkillBridge(options: InstanceBridgeOptions & { observeWrite?: ObserveExtensionWrite }): EmitInstanceSkillBridgeResult {
  return planInstanceSkillBridgeWrites({ ...options, adapters: [options.agentAdapter] })(options.observeWrite)[0];
}
