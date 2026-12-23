// ============================================================================
// Project profile loader（framework/profiles/<name>/）
// ============================================================================

import * as fs from 'fs';
import * as path from 'path';
import * as YAML from 'yaml';
import type { FrameworkConfig } from './config';
import type {
  Phase,
  PhaseRuleSpec,
  ProfileYamlStub,
  HarnessResolvedProfile,
  ProfileCapabilitySpec,
  CapabilityKey,
  ExtensionBundle,
} from './scripts/utils/types';
import { applyInstanceExtensions } from './extension-loader';
import { normalizeCapabilitiesMap } from './scripts/utils/capability-alias';
import { normalizePersonalPrerequisitesMap } from './scripts/utils/personal-prerequisite-registry';
import { normalizeCheckId, normalizePhaseId } from './scripts/utils/phase-alias';

export type { CapabilityKey, ProfileCapabilitySpec } from './scripts/utils/types';

const FRAMEWORK_DIR = path.resolve(__dirname, '..');

function profileDir(name: string, frameworkRoot = FRAMEWORK_DIR): string {
  return path.join(frameworkRoot, 'profiles', name);
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return Boolean(value) && typeof value === 'object' && !Array.isArray(value);
}

export function applyDefaults<T>(raw: T, defaults: unknown): T {
  if (raw === undefined || raw === null) {
    return defaults as T;
  }
  if (!isRecord(raw) || !isRecord(defaults)) {
    return raw;
  }
  const out: Record<string, unknown> = { ...defaults };
  for (const [key, value] of Object.entries(raw)) {
    out[key] = applyDefaults(value, defaults[key]);
  }
  return out as T;
}

export function loadProfileConfigDefaults(profileName: string): Record<string, unknown> {
  const name = profileName.trim() || 'hmos-app';
  const filePath = path.join(profileDir(name), 'config-defaults.json');
  if (!fs.existsSync(filePath)) {
    return {};
  }
  try {
    const parsed = JSON.parse(fs.readFileSync(filePath, 'utf-8')) as unknown;
    return isRecord(parsed) ? parsed : {};
  } catch (err) {
    throw new Error(`[profile-loader] config-defaults.json 解析失败 (${filePath}): ${(err as Error).message}`);
  }
}

function normalizeCheckIdMap<T extends Record<string, unknown>>(
  map: T | undefined,
): T | undefined {
  if (!map) return map;
  const out = {} as T;
  for (const [key, value] of Object.entries(map)) {
    (out as Record<string, unknown>)[normalizeCheckId(key)] = value;
  }
  return out;
}

export function mergePhaseRuleSpec(base: PhaseRuleSpec, overlay: Partial<PhaseRuleSpec>): PhaseRuleSpec {
  const overlayNorm: Partial<PhaseRuleSpec> = {
    ...overlay,
    structure_checks: normalizeCheckIdMap(overlay.structure_checks),
    semantic_checks: normalizeCheckIdMap(overlay.semantic_checks),
    traceability_checks: normalizeCheckIdMap(overlay.traceability_checks),
  };
  const merged: PhaseRuleSpec = {
    ...base,
    ...overlayNorm,
    phase: normalizePhaseId(String(overlayNorm.phase ?? base.phase)),
    applies_to: overlay.applies_to !== undefined ? overlay.applies_to : base.applies_to,
    structure_checks: {
      ...(base.structure_checks ?? {}),
      ...(overlayNorm.structure_checks ?? {}),
    },
    semantic_checks: {
      ...(base.semantic_checks ?? {}),
      ...(overlayNorm.semantic_checks ?? {}),
    },
    traceability_checks: {
      ...(base.traceability_checks ?? {}),
      ...(overlayNorm.traceability_checks ?? {}),
    },
    exploration_thresholds: {
      ...(base.exploration_thresholds ?? {}),
      ...(overlay.exploration_thresholds ?? {}),
    },
    exploration_strategy: overlay.exploration_strategy ?? base.exploration_strategy,
  };
  return merged;
}

interface LoadedProfile {
  yaml: ProfileYamlStub;
  capabilities: HarnessResolvedProfile['capabilities'];
  personalPrerequisites: HarnessResolvedProfile['personalPrerequisites'];
}

/** 声明了就必须读得出来。读不出时说清哪一份、哪里不对，不换成别的平台继续。 */
export function readProfile(name: string, frameworkRoot = FRAMEWORK_DIR): LoadedProfile {
  const label = `profiles/${name}/profile.yaml`;
  const filePath = path.join(profileDir(name, frameworkRoot), 'profile.yaml');
  if (!fs.existsSync(filePath)) {
    const known = profileDirNames(frameworkRoot);
    throw new Error(`[profile-loader] 平台 "${name}" 不可用：当前 framework 里没有 ${label}。`
      + `可用的平台目录：${known.join('、') || '（无）'}。请改正 project_profile.name，或装回提供它的发布件。`);
  }
  let yaml: ProfileYamlStub;
  try {
    yaml = YAML.parse(fs.readFileSync(filePath, 'utf-8')) as ProfileYamlStub;
  } catch (error) {
    throw new Error(`[profile-loader] 平台 "${name}" 不可用：${label} 解析失败：${(error as Error).message}`);
  }
  if (yaml?.name !== name) {
    const clash = typeof yaml?.name === 'string' && fs.existsSync(path.join(profileDir(yaml.name, frameworkRoot), 'profile.yaml'));
    throw new Error(`[profile-loader] 平台 "${name}" 不可用：${label} 的 name 是 "${yaml?.name ?? '（未写）'}"，与目录名不一致`
      + `${clash ? `，并与 profiles/${yaml.name}/ 重名` : ''}`);
  }
  return {
    yaml,
    capabilities: normalizeCapabilitiesMap(yaml.capabilities as Partial<Record<string, ProfileCapabilitySpec>>),
    personalPrerequisites: normalizePersonalPrerequisitesMap(yaml.personal_prerequisites, yaml.name),
  };
}

/** 编译、测试是不是走 DevEco 工具链。DevEco 路径、hvigor 参数和 Product 都只跟它有关，别的平台不该看到。 */
export function usesDevecoToolchain(profile: Pick<LoadedProfile, 'personalPrerequisites'>): boolean {
  return Object.values(profile.personalPrerequisites ?? {}).some(ids => ids?.includes('deveco_toolchain'));
}

function profileDirNames(frameworkRoot: string): string[] {
  const dir = path.join(frameworkRoot, 'profiles');
  return fs.existsSync(dir) ? fs.readdirSync(dir, { withFileTypes: true })
    .filter(entry => entry.isDirectory() && !entry.name.startsWith('.')).map(entry => entry.name).sort() : [];
}

export interface ProfileCatalogEntry {
  name: string;
  display_name: string;
  sub_variants: string[];
  signature_files: string[];
}

/** 包里有哪些平台可选。目录即名单，坏的一份列出原因，不影响其余平台。 */
export function listProfiles(frameworkRoot = FRAMEWORK_DIR): { profiles: ProfileCatalogEntry[]; issues: string[] } {
  const profiles: ProfileCatalogEntry[] = [];
  const issues: string[] = [];
  const strings = (value: unknown): string[] =>
    Array.isArray(value) ? value.filter((item): item is string => typeof item === 'string' && !!item.trim()).map(item => item.trim()) : [];
  for (const name of profileDirNames(frameworkRoot)) {
    try {
      const { yaml } = readProfile(name, frameworkRoot);
      profiles.push({
        name,
        display_name: yaml.display_name?.trim() || name,
        sub_variants: strings((Array.isArray(yaml.sub_variants) ? yaml.sub_variants : []).map(item => isRecord(item) ? item.name : undefined)),
        signature_files: strings(isRecord(yaml.detect) ? yaml.detect.signature_files : undefined),
      });
    } catch (error) { issues.push((error as Error).message); }
  }
  return { profiles, issues };
}

function normalizePhaseDisabled(raw: string[] | undefined): Set<Phase> {
  const set = new Set<Phase>();
  const allow = new Set<Phase>([
    'spec', 'plan',
    'coding',
    'review',
    'ut',
    'testing',
    'catalog',
    'glossary',
    'docs',
    'init',
    'extensions',
    'module-graph',
  ]);
  for (const p of raw ?? []) {
    const canon = normalizePhaseId(p) as Phase;
    if (allow.has(canon)) {
      set.add(canon);
    }
  }
  return set;
}

/**
 * 合并 overlay：主 profile 目录 + 可选 `sub-variants/<subVariant>/phase-rules-overlays/`
 */
export function loadPhaseRuleWithOverlays(
  phase: Phase,
  base: PhaseRuleSpec,
  resolved: HarnessResolvedProfile,
): PhaseRuleSpec {
  const overlayFile = `${phase}-rules.overlay.yaml`;

  const primaryOverlaysDir =
    resolved.yaml.phase_rules_overlays_dir !== undefined
      ? path.join(resolved.profileDir, String(resolved.yaml.phase_rules_overlays_dir))
      : path.join(resolved.profileDir, 'phase-rules-overlays');

  let merged = base;
  merged = mergeOverlayFromDir(merged, path.join(primaryOverlaysDir, overlayFile));

  const sub = resolved.subVariant?.trim();
  if (sub) {
    const subOverlaysPath = path.join(
      resolved.profileDir,
      'sub-variants',
      sub,
      'phase-rules-overlays',
      overlayFile,
    );
    merged = mergeOverlayFromDir(merged, subOverlaysPath);
  }

  const extOverlay = resolved.extensionBundle?.phaseRuleOverlayPaths?.[phase];
  if (extOverlay) {
    merged = mergeOverlayFromDir(merged, extOverlay);
  }

  return merged;
}

function mergeOverlayFromDir(current: PhaseRuleSpec, overlayPath: string): PhaseRuleSpec {
  if (!fs.existsSync(overlayPath)) {
    return current;
  }
  try {
    const overlayRaw = fs.readFileSync(overlayPath, 'utf-8');
    const overlay = YAML.parse(overlayRaw) as Partial<PhaseRuleSpec>;
    return mergePhaseRuleSpec(current, overlay);
  } catch {
    return current;
  }
}

export function loadResolvedProfile(projectRoot: string, cfg: FrameworkConfig, frameworkRoot = FRAMEWORK_DIR, bundle?: ExtensionBundle): HarnessResolvedProfile {
  const sub = cfg.project_profile.sub_variant?.trim();
  const { yaml, capabilities, personalPrerequisites } = readProfile(cfg.project_profile.name, frameworkRoot);
  const profileDirPath = profileDir(yaml.name, frameworkRoot);

  // C4 exploration-scale：实例级 config.phases_disabled 与 profile 声明取并集（任一侧禁用即禁用）。
  const mergedPhasesDisabled = [...(yaml.phases_disabled ?? []), ...(cfg.phases_disabled ?? [])];

  const base: HarnessResolvedProfile = {
    name: yaml.name,
    subVariant: sub,
    profileDir: profileDirPath,
    yaml,
    phasesDisabled: normalizePhaseDisabled(mergedPhasesDisabled),
    capabilities,
    personalPrerequisites,
  };

  return bundle ? { ...base, capabilities: normalizeCapabilitiesMap({ ...capabilities, ...bundle.extensionCapabilities }), extensionBundle: bundle }
    : applyInstanceExtensions(base, projectRoot, cfg.paths?.extension_dir, { frameworkRoot });
}

export function isPhaseDisabledByProfile(phase: Phase, resolved: HarnessResolvedProfile): boolean {
  return resolved.phasesDisabled.has(phase);
}

/** catalog `format_value_valid` 缺省枚举；宿主 profile 应显式声明自己的合法取值。 */
export const DEFAULT_CATALOG_ALLOWED_MODULE_FORMATS = ['application', 'library', 'service', 'document'] as const;

export function getCatalogAllowedModuleFormats(resolved: HarnessResolvedProfile): string[] {
  const raw = resolved.yaml.catalog_allowed_module_formats;
  if (
    Array.isArray(raw) &&
    raw.length > 0 &&
    raw.every((x): x is string => typeof x === 'string' && x.trim().length > 0)
  ) {
    return raw.map((x) => x.trim());
  }
  return [...DEFAULT_CATALOG_ALLOWED_MODULE_FORMATS];
}
