import { catalogPath, loadFrameworkConfig } from '../../config';
import { loadResolvedProfile } from '../../profile-loader';
import { asRecord, asRecords, asStrings, type BlueprintRecord } from './component-blueprint-model';
import { loadCanonicalBlueprint, resolveComponentBlueprintRef, resolveComponentBlueprintRefFromLoaded } from './component-blueprint-path';
import { asChangeUnitArtifact, loadCanonicalChangeUnit } from './change-unit-path';
import type { ChangeUnitArtifact } from './change-unit-model';
import { deriveModifiableModules } from './change-unit-feature-projection';
import { tryParseCuFeatureId } from './feature-identity';
import { projectImplementationModules } from './diff-scope';
import { loadCatalog } from './catalog-parser';
import { resolveContractFileReferences } from './contract-reference-closure';
import type { ContractsSpec } from './types';

export type CuModuleProjection = (contracts: BlueprintRecord) => unknown[] | undefined;

/** Deterministic copies never replace an authored value, including an explicit invalid one. */
export function completeModuleFields(module: BlueprintRecord, inferred: BlueprintRecord): void {
  for (const field of ['name', 'layer', 'format', 'change_type', 'package_path']) {
    if (module[field] === undefined && inferred[field] !== undefined) module[field] = inferred[field];
  }
}

/** Complete module metadata only where frozen construction paths identify an authorized real module. */
export function resolveCuConstructionModules(projectRoot: string, frameworkRoot: string, contracts: BlueprintRecord, cu: ChangeUnitArtifact,
  resolveRef: typeof resolveComponentBlueprintRef, depend?: (file: string) => void): unknown[] | undefined {
  const originalModules = contracts.modules;
  if (originalModules !== undefined && !Array.isArray(originalModules)) return; // The original schema reports malformed declarations.
  const files = new Set(resolveContractFileReferences(projectRoot, contracts as unknown as ContractsSpec).planned_files);
  for (const rows of Object.values(asRecord(contracts.change_unit) ?? {})) for (const row of asRecords(rows)) {
    for (const key of ['implementation_refs', 'test_refs', 'verification_refs']) for (const ref of asStrings(row[key])) {
      files.add(ref.replace(/^planned:/, '').split('#')[0].replace(/\\/g, '/'));
    }
  }
  const paths = [...files];
  const modules = projectImplementationModules(projectRoot).filter(module =>
    paths.some(file => file.startsWith(module.package_path + '/')));
  if (!modules.length) return originalModules; // Flat software inputs have no module contract to manufacture.
  const profile = loadResolvedProfile(projectRoot, loadFrameworkConfig(projectRoot), frameworkRoot);
  if (profile.phasesDisabled.has('coding') && profile.phasesDisabled.has('ut')) return originalModules;
  const result = structuredClone(originalModules ?? []);
  const declared = asRecords(result);
  const allowed = new Set(deriveModifiableModules(projectRoot, cu, resolveRef));
  const catalog = loadCatalog(projectRoot);
  depend?.(catalogPath(projectRoot));
  for (const name of new Set(modules.map(module => module.name))) {
    if (!allowed.has(name)) continue; // The existing CU write-domain check owns unauthorized paths.
    const candidates = modules.filter(module => module.name === name);
    const current = declared.filter(module => module.name === name
      || module.name === undefined && candidates.some(candidate => module.package_path === candidate.package_path));
    const cards = catalog.ok ? catalog.catalog.modules.filter(module => module.name === name) : [];
    const missing = (why: string): never => { throw Object.assign(new Error(
      `plan: contracts.modules 的 ${name} 无法确定：${why}；原契约写方须在同次候选补明 name/layer/format/change_type/package_path，保持本 CU 的已授权文件范围。`), { code: 'authority_construction_content_incomplete' }); };
    if (candidates.length !== 1 || current.length > 1 || cards.length > 1) missing(`模块归属不唯一（${candidates.map(module => module.package_path).join(', ')}）`);
    const module = candidates[0], existing = current[0], card = cards[0];
    if (existing && existing.package_path !== undefined && existing.package_path !== module.package_path) missing(`已有 package_path=${String(existing.package_path)} 与冻结路径所在 ${module.package_path} 错配；不得静默覆盖`);
    if (existing) {
      if (card && (existing.layer !== undefined && existing.layer !== card.layer
        || existing.format !== undefined && card.format && String(existing.format).toUpperCase() !== card.format.toUpperCase())) missing('已有声明与当前模块画像不一致；由原写方核对');
      completeModuleFields(existing, { name, layer: card?.layer, format: card?.format, change_type: 'modify', package_path: module.package_path });
      continue;
    }
    if (!card?.layer || !card.format) missing(`缺少当前模块画像的 layer/format（实际路径 ${module.package_path}）`);
    if (!module.package_path.startsWith(card.layer + '/')) missing(`模块画像 layer=${card.layer} 与实际路径 ${module.package_path} 不一致`);
    result.push({ name, layer: card.layer, format: card.format, change_type: 'modify', package_path: module.package_path });
  }
  return result.length || originalModules !== undefined ? result : undefined;
}

/** Materialized CU contracts use the same frozen paths and ownership as candidate projection. */
export function resolveBoundCuModules(projectRoot: string, frameworkRoot: string, feature: string, contracts: BlueprintRecord): unknown[] | undefined {
  const id = tryParseCuFeatureId(feature);
  if (!id || !asRecord(contracts.change_unit)) return undefined;
  const loaded = loadCanonicalChangeUnit(projectRoot, id.blueprintId, id.changeUnitId);
  const blueprint = loadCanonicalBlueprint(projectRoot, id.blueprintId);
  return resolveCuConstructionModules(projectRoot, frameworkRoot, contracts, asChangeUnitArtifact(loaded.changeUnit),
    (_root, ref) => resolveComponentBlueprintRefFromLoaded(blueprint, ref));
}
