import * as fs from 'fs';
import * as path from 'path';
import { ARCHITECTURE_UNCONFIGURED, featureDeviceTestPaths, featureFilePath, featuresDirPath, HYLYRE_DERIVED_PLAN_FILENAME, resolveArchitecture, type ArchitectureDsl } from '../../config';
import { AdmittedModules, componentDependencyPermission, resolveAdmittedModules } from './component-assets';
import { TermFact, terminologyFacts } from './blueprint-discovery';
import {
  BlueprintRecord,
  ComponentBlueprintRef,
  asRecord,
  asRecords,
  asStrings,
  nonEmptyString,
} from './component-blueprint-model';
import { loadCanonicalBlueprint, resolveComponentBlueprintRef, resolveComponentBlueprintRefFromLoaded } from './component-blueprint-path';
import {
  ChangeUnitArtifact,
  ChangeUnitRecord,
  blueprintRefAddress,
  changeUnitRecords,
  changeUnitStrings,
  sameBlueprintTarget,
} from './change-unit-model';
import {
  BLUEPRINT_REF_STALE_ISSUE,
  ChangeUnitResolutionError,
  asChangeUnitArtifact,
  deriveChangeUnitFeatureId,
  loadCanonicalChangeUnit,
  parseChangeUnitFeatureId,
  resolveChangeUnitRef,
} from './change-unit-path';
import { AcceptanceSpec, CheckContext, CheckResult, ContractsSpec } from './types';
import { validateChangeUnitEvolutionSeam } from './change-unit-evolution-seam';
import { validateChangeUnitDesign } from './change-unit-design-gate';
import { validateProjectRelativePath } from './project-relative-path';
import { checkComponentSelections, resolveComponentSelectionProjection } from './component-selection-check';
import { normalizeContractFilePath } from './contract-reference-closure';
import { readProjectStructure } from './project-structure';

type ProjectionPhase = 'plan' | 'coding' | 'review' | 'ut';

/** 施工契约冻结阶段：此时 implementation ref 允许 `planned:` 前缀（尚未落地）。 */
const CONTRACT_FREEZE_PHASES: ReadonlySet<ProjectionPhase> = new Set<ProjectionPhase>(['plan']);

export interface ChangeUnitProjectionIssue {
  id: string;
  message: string;
  route: 'repair_feature_mapping' | 'repair_change_unit' | 'reconcile_blueprint';
  /** plan 9c3d7e1a §3：reconcile_blueprint 路线的结构化原因（缺省 'other'）；取自验证器 issue code。 */
  reason?: 'blueprint_ref_stale';
  /** plan 9c3d7e1a §5.0：canonical CU 未过门时验证器的原始 issue code（分类表按它判）；缺省即本条 issue 的 id。 */
  codes?: string[];
}

export interface ChangeUnitProjectionResult {
  applicable: boolean;
  changeUnit?: ChangeUnitArtifact;
  issues: ChangeUnitProjectionIssue[];
  useCasesRequired: boolean;
  dagRequired: boolean;
  /** 只登记不机检的提示（dsl_other），由 checkChangeUnitFeatureProjection 投为 WARN；不进 issues。 */
  warnings?: string[];
}

export interface DagProjectionLike {
  dag: { use_case?: string; branches?: unknown };
}

const CHANGE_UNIT_ALLOWED_KEYS = new Set([
  'change_unit_ref',
  'predicate_mappings',
  'provide_mappings',
  'design_ref_mappings',
]);

function issue(
  id: string,
  message: string,
  route: ChangeUnitProjectionIssue['route'] = 'repair_feature_mapping',
): ChangeUnitProjectionIssue {
  return { id, message, route };
}

function records(value: unknown): BlueprintRecord[] {
  return Array.isArray(value) ? value.filter((item): item is BlueprintRecord => Boolean(asRecord(item))) : [];
}

function duplicates(values: string[]): string[] {
  const seen = new Set<string>();
  const duplicate = new Set<string>();
  for (const value of values) {
    if (seen.has(value)) duplicate.add(value);
    seen.add(value);
  }
  return [...duplicate].sort();
}

function checkConstructionRefs(
  projectRoot: string,
  refs: string[],
  phase: ProjectionPhase,
  role: 'implementation' | 'test' | 'verification',
  owner: string,
  testing?: ReturnType<typeof featureDeviceTestPaths>,
): ChangeUnitProjectionIssue[] {
  const out: ChangeUnitProjectionIssue[] = [];
  const plannedAllowed = role === 'implementation' ? CONTRACT_FREEZE_PHASES.has(phase) : phase !== 'ut';
  for (const rawRef of refs) {
    const planned = rawRef.startsWith('planned:');
    const ref = planned ? rawRef.slice('planned:'.length) : rawRef;
    if (/^[A-Za-z][A-Za-z0-9+.-]*:/.test(ref)) {
      out.push(issue(
        'change_unit_mapping_ref_unconsumable',
        `${owner} 的 ${role} ref=${rawRef} 是未绑定的命名引用；请使用 project-relative file[#symbol]。`,
      ));
      continue;
    }
    const hash = ref.indexOf('#');
    const pathPart = (hash >= 0 ? ref.slice(0, hash) : ref).trim();
    const symbol = hash >= 0 ? ref.slice(hash + 1).trim() : '';
    if (hash >= 0 && !symbol) {
      out.push(issue('change_unit_mapping_symbol_missing', `${owner} 的 ${role} ref=${rawRef} 缺 #symbol。`));
      continue;
    }
    let normalized: string;
    try {
      normalized = validateProjectRelativePath(projectRoot, pathPart, `${owner}.${role}`);
    } catch (error) {
      out.push(issue('change_unit_mapping_path_invalid', (error as Error).message));
      continue;
    }
    const absolute = path.resolve(projectRoot, normalized);
    if (testing) {
      const basename = path.basename(normalized);
      const isTop = basename === path.basename(testing.topPlan.canonicalPath);
      if (isTop || basename === HYLYRE_DERIVED_PLAN_FILENAME) {
        const canonical = isTop ? testing.topPlan.canonicalPath : testing.stableDerivedPlan;
        const current = isTop ? testing.topPlan.actualPath : canonical;
        if (absolute === canonical || absolute === current) {
          // These obligations are produced by testing after the UT phase. The testing consumer binds the run copy.
          if (planned) continue;
        } else if ((!isTop && planned) || absolute.startsWith(featuresDirPath(projectRoot) + path.sep) || absolute.startsWith(testing.reportsDir + path.sep)) {
          const expected = path.relative(projectRoot, canonical).replace(/\\/g, '/');
          const target = path.relative(projectRoot, path.dirname(testing.topPlan.canonicalPath)).replace(/\\/g, '/');
          out.push(issue('change_unit_mapping_path_invalid', `${owner} 的 ${role} ref=${rawRef} 不属于目标 CU 的测试位置 ${target}；由原写方按实际验证语义重签，例如 planned:${expected}${symbol ? '#' + symbol : ''}。`));
          continue;
        }
      }
    }
    // A frozen planned path becomes checkable through its real file/symbol, not a contract rewrite.
    if (role === 'implementation' || (planned && plannedAllowed)) continue;
    if (!fs.existsSync(absolute) || !fs.statSync(absolute).isFile()) {
      out.push(issue('change_unit_mapping_file_missing', `${owner} 的 ${role} 文件不存在：${normalized}`));
      continue;
    }
    if (symbol) {
      const source = fs.readFileSync(absolute, 'utf8');
      if (!source.includes(symbol)) {
        out.push(issue('change_unit_mapping_symbol_missing', `${owner} 的符号 ${symbol} 不存在于 ${normalized}。`));
      }
    }
  }
  return out;
}

function checkIdMappings(
  kind: 'predicate' | 'provide',
  definitions: ChangeUnitRecord[],
  mappings: BlueprintRecord[],
  phase: ProjectionPhase,
  projectRoot: string,
  testing: ReturnType<typeof featureDeviceTestPaths>,
): ChangeUnitProjectionIssue[] {
  const key = `${kind}_id`;
  const expected = definitions.map(item => String(item[key] ?? '')).filter(Boolean).sort();
  const actual = mappings.map(item => String(item[key] ?? '')).filter(Boolean);
  const out: ChangeUnitProjectionIssue[] = [];
  const repeated = duplicates(actual);
  if (repeated.length > 0) out.push(issue(`change_unit_${kind}_mapping_duplicate`, `重复 ${key}: ${repeated.join(', ')}`));
  const unknown = [...new Set(actual.filter(id => !expected.includes(id)))].sort();
  if (unknown.length > 0) out.push(issue(`change_unit_${kind}_mapping_unknown`, `未知 ${key}: ${unknown.join(', ')}`));
  const missing = expected.filter(id => !actual.includes(id));
  if (missing.length > 0) out.push(issue(`change_unit_${kind}_mapping_missing`, `缺 ${key}: ${missing.join(', ')}`));
  for (const mapping of mappings) {
    const implementationRefs = asStrings(mapping.implementation_refs);
    const testRefs = asStrings(mapping.test_refs);
    if (implementationRefs.length === 0 || testRefs.length === 0) {
      out.push(issue(`change_unit_${kind}_mapping_incomplete`, `${String(mapping[key])} 必须映射 implementation_refs 与 test_refs。`));
    }
    const owner = `${kind}:${String(mapping[key])}`;
    out.push(...checkConstructionRefs(projectRoot, implementationRefs, phase, 'implementation', owner));
    out.push(...checkConstructionRefs(projectRoot, testRefs, phase, 'test', owner, testing));
    for (const forbidden of ['description', 'purpose', 'verification_refs', 'provide_ids']) {
      if (Object.prototype.hasOwnProperty.call(mapping, forbidden)) {
        out.push(issue('change_unit_definition_copied', `${kind} mapping 不得复制/重定义 ${forbidden}。`));
      }
    }
  }
  return out;
}

function checkDesignMappings(
  cu: ChangeUnitArtifact,
  mappings: BlueprintRecord[],
  phase: ProjectionPhase,
  projectRoot: string,
  testing: ReturnType<typeof featureDeviceTestPaths>,
): ChangeUnitProjectionIssue[] {
  const expected = cu.design_refs;
  const out: ChangeUnitProjectionIssue[] = [];
  const mappedRefs = mappings.map(item => asRecord(item.design_ref) as unknown as ComponentBlueprintRef | undefined);
  for (const expectedRef of expected) {
    const matches = mappedRefs.filter(ref => ref && sameBlueprintTarget(expectedRef, ref));
    if (matches.length === 0) out.push(issue('change_unit_design_mapping_missing', `缺 design_ref mapping: ${blueprintRefAddress(expectedRef)}`));
    if (matches.length > 1) out.push(issue('change_unit_design_mapping_duplicate', `重复 design_ref mapping: ${blueprintRefAddress(expectedRef)}`));
  }
  for (let index = 0; index < mappings.length; index++) {
    const mapping = mappings[index];
    const ref = mappedRefs[index];
    if (!ref || !expected.some(item => sameBlueprintTarget(item, ref))) {
      out.push(issue('change_unit_design_mapping_unknown', `design_ref_mappings[${index}] 不属于 canonical CU。`));
    }
    const implementationRefs = asStrings(mapping.implementation_refs);
    const verificationRefs = asStrings(mapping.verification_refs);
    if (implementationRefs.length === 0 || verificationRefs.length === 0) {
      out.push(issue('change_unit_design_mapping_incomplete', `${ref ? blueprintRefAddress(ref) : index} 缺施工/验证落点。`));
    }
    const owner = `design:${ref ? blueprintRefAddress(ref) : index}`;
    out.push(...checkConstructionRefs(projectRoot, implementationRefs, phase, 'implementation', owner));
    out.push(...checkConstructionRefs(projectRoot, verificationRefs, phase, 'verification', owner, testing));
    for (const forbidden of ['description', 'target_state', 'delta', 'purpose']) {
      if (Object.prototype.hasOwnProperty.call(mapping, forbidden)) {
        out.push(issue('change_unit_definition_copied', `design mapping 不得复制/重定义 ${forbidden}。`));
      }
    }
  }
  return out;
}

function runtimeFacts(contracts: ContractsSpec): {
  useCasesRequired: boolean;
  dagComplexity: boolean;
  issues: ChangeUnitProjectionIssue[];
} {
  let ordered = false;
  let recovery = false;
  let sharedConsumers = false;
  let lifecycle = false;
  const issues: ChangeUnitProjectionIssue[] = [];
  for (const state of contracts.state_management ?? []) {
    ordered ||= (state.ordered_steps?.length ?? 0) >= 2;
    recovery ||= Boolean(state.failure_recovery && Object.keys(state.failure_recovery).length > 0);
    sharedConsumers ||= (state.consumers?.length ?? 0) >= 2;
    lifecycle ||= (state.lifecycle_triggers ?? []).some(trigger =>
      ['background', 'scheduled', 'external', 'warm_resume', 'process_recreation', 'account_switch'].includes(trigger),
    );
    const publications = new Set((state.publications ?? []).map(item => `publication:${item.publication_id}`));
    const consumed = new Set<string>();
    for (const consumer of state.consumers ?? []) {
      if (consumer.update_ref) consumed.add(consumer.update_ref);
      if (!consumer.initial_load_ref && !consumer.update_ref) {
        issues.push(issue('change_unit_runtime_orphan_consumer', `consumer:${consumer.consumer_id} 无 initial_load_ref/update_ref。`));
      }
    }
    for (const subscription of state.subscriptions ?? []) {
      if (subscription.publication_ref) consumed.add(subscription.publication_ref);
      if (!subscription.replay_or_snapshot || !subscription.cleanup) {
        issues.push(issue('change_unit_runtime_subscription_lifecycle_missing', `subscription:${subscription.subscription_id} 缺 replay/snapshot 或 cleanup。`));
      }
    }
    for (const mutation of state.mutations ?? []) {
      if (!mutation.publication_ref || !publications.has(mutation.publication_ref)) {
        issues.push(issue('change_unit_runtime_publication_missing', `mutation:${mutation.mutation_id} 的 publication_ref 不可解析。`));
      } else if (!consumed.has(mutation.publication_ref)) {
        issues.push(issue('change_unit_runtime_chain_open', `${mutation.publication_ref} 未继续到受影响 consumer。`));
      }
      if (mutation.kind === 'background' && !mutation.recovery_ref) {
        issues.push(issue('change_unit_runtime_background_recovery_missing', `background mutation:${mutation.mutation_id} 缺 recovery_ref。`));
      }
    }
    for (const publication of publications) {
      if (!consumed.has(publication)) issues.push(issue('change_unit_runtime_orphan_publication', `${publication} 没有 consumer。`));
    }
  }
  return { useCasesRequired: ordered || recovery || sharedConsumers || lifecycle, dagComplexity: ordered || recovery || sharedConsumers, issues };
}

function acceptanceItemHasFlowComplexity(
  item: AcceptanceSpec['criteria'][number] | AcceptanceSpec['boundaries'][number],
): boolean {
  return ('verification_steps' in item ? item.verification_steps?.length ?? 0 : 0) >= 2
    || /retry|recover|compensat|恢复|重试|补偿/i.test(item.description ?? '');
}

function acceptanceNeedsUseCase(acceptance: AcceptanceSpec | undefined): boolean {
  return [...(acceptance?.criteria ?? []), ...(acceptance?.boundaries ?? [])]
    .some(acceptanceItemHasFlowComplexity);
}

function acceptanceNeedsDag(acceptance: AcceptanceSpec | undefined): boolean {
  return [...(acceptance?.criteria ?? []), ...(acceptance?.boundaries ?? [])]
    .some(item => (
      (item.ut_layer === 'unit' || item.ut_layer === 'both')
      && acceptanceItemHasFlowComplexity(item)
    ));
}

function hasUnitScope(acceptance: AcceptanceSpec | undefined): boolean {
  return [...(acceptance?.criteria ?? []), ...(acceptance?.boundaries ?? [])]
    .some(item => item.ut_layer === 'unit' || item.ut_layer === 'both');
}

function checkVerticalSlice(
  projectRoot: string,
  cu: ChangeUnitArtifact,
  contracts: ContractsSpec,
  resolveRef = resolveComponentBlueprintRef,
): ChangeUnitProjectionIssue[] {
  const issues: ChangeUnitProjectionIssue[] = [];
  const flowRefs = cu.design_refs.filter(ref => ref.target.kind === 'flow');
  if (flowRefs.length > 0) {
    for (const ref of flowRefs) {
      const mapped = (contracts.state_management ?? []).find(state => state.design_ref && sameBlueprintTarget(ref, state.design_ref));
      if (!mapped) {
        issues.push(issue('change_unit_runtime_state_mapping_missing', `${blueprintRefAddress(ref)} 未映射到 contracts.state_management。`));
        continue;
      }
      try {
        const flow = resolveRef(projectRoot, ref).target as BlueprintRecord;
        if (!nonEmptyString(mapped.owner_ref) || asStrings(mapped.contract_refs).length === 0) {
          issues.push(issue('change_unit_runtime_owner_contract_missing', `${blueprintRefAddress(ref)} 缺真实 owner_ref/contract_refs。`));
        }
        for (const [blueprintField, featureField] of [
          ['mutations', 'mutations'],
          ['publications', 'publications'],
          ['subscriptions', 'subscriptions'],
          ['consumers', 'consumers'],
        ] as const) {
          if (asRecords(flow[blueprintField]).length > 0 && (mapped[featureField]?.length ?? 0) === 0) {
            issues.push(issue(
              'change_unit_runtime_fact_mapping_missing',
              `${blueprintRefAddress(ref)} 的 ${blueprintField} 适用，但 contracts.state_management.${featureField} 未施工映射。`,
            ));
          }
        }
        const mappedRecord = mapped as unknown as BlueprintRecord;
        for (const [field, idField] of [
          ['mutations', 'mutation_id'],
          ['publications', 'publication_id'],
          ['subscriptions', 'subscription_id'],
          ['consumers', 'consumer_id'],
        ] as const) {
          const expectedItems = asRecords(flow[field]);
          const actualItems = asRecords(mappedRecord[field]);
          const expectedIds = new Set(expectedItems.map(item => String(item[idField] ?? '')).filter(Boolean));
          const actualIds = new Set(actualItems.map(item => String(item[idField] ?? '')).filter(Boolean));
          const missing = [...expectedIds].filter(id => !actualIds.has(id));
          const unknown = [...actualIds].filter(id => !expectedIds.has(id));
          if (missing.length > 0 || unknown.length > 0) {
            issues.push(issue(
              'change_unit_runtime_stable_id_mismatch',
              `${blueprintRefAddress(ref)} 的 ${field} 稳定 ID 不一致：missing=${missing.join(',') || '-'}; unknown=${unknown.join(',') || '-'}。`,
            ));
          }
        }
        const expectedOwner = String(asRecord(flow.state_owner)?.ref ?? '');
        if (expectedOwner && mapped.owner_ref !== expectedOwner) {
          issues.push(issue('change_unit_runtime_stable_id_mismatch', `${blueprintRefAddress(ref)} owner_ref 必须为 ${expectedOwner}。`));
        }
        const expectedContracts = new Set([...asStrings(flow.logical_contract_refs), ...asStrings(flow.external_contract_refs)]);
        const actualContracts = new Set(asStrings(mapped.contract_refs));
        if ([...expectedContracts].some(id => !actualContracts.has(id))
          || [...actualContracts].some(id => !expectedContracts.has(id))) {
          issues.push(issue('change_unit_runtime_stable_id_mismatch', `${blueprintRefAddress(ref)} contract_refs 与 P1 flow 不一致。`));
        }
        const expectedMutations = new Map(asRecords(flow.mutations).map(item => [String(item.mutation_id), item]));
        for (const actual of asRecords(mappedRecord.mutations)) {
          const expected = expectedMutations.get(String(actual.mutation_id));
          if (!expected) continue;
          for (const edge of ['publication_ref', 'recovery_ref'] as const) {
            if (nonEmptyString(expected[edge]) && actual[edge] !== expected[edge]) {
              issues.push(issue(
                'change_unit_runtime_propagation_edge_mismatch',
                `mutation:${String(actual.mutation_id)}.${edge} 必须保持 P1 稳定边 ${String(expected[edge])}。`,
              ));
            }
          }
        }
        const expectedConsumers = new Map(asRecords(flow.consumers).map(item => [String(item.consumer_id), item]));
        for (const actual of asRecords(mappedRecord.consumers)) {
          const expected = expectedConsumers.get(String(actual.consumer_id));
          if (!expected) continue;
          for (const edge of ['initial_load_ref', 'update_ref'] as const) {
            if (nonEmptyString(expected[edge]) && actual[edge] !== expected[edge]) {
              issues.push(issue(
                'change_unit_runtime_propagation_edge_mismatch',
                `consumer:${String(actual.consumer_id)}.${edge} 必须保持 P1 稳定边 ${String(expected[edge])}。`,
              ));
            }
          }
        }
        const expectedSubscriptions = new Map(asRecords(flow.subscriptions).map(item => [String(item.subscription_id), item]));
        for (const actual of asRecords(mappedRecord.subscriptions)) {
          const expected = expectedSubscriptions.get(String(actual.subscription_id));
          if (!expected) continue;
          if (nonEmptyString(expected.consumer_ref) && actual.consumer_ref !== expected.consumer_ref) {
            issues.push(issue(
              'change_unit_runtime_propagation_edge_mismatch',
              `subscription:${String(actual.subscription_id)}.consumer_ref 必须保持 P1 稳定边 ${String(expected.consumer_ref)}。`,
            ));
          }
          const consumerId = String(expected.consumer_ref ?? '').replace(/^consumer:/, '');
          const expectedPublication = expectedConsumers.get(consumerId)?.update_ref;
          if (nonEmptyString(expectedPublication) && actual.publication_ref !== expectedPublication) {
            issues.push(issue(
              'change_unit_runtime_propagation_edge_mismatch',
              `subscription:${String(actual.subscription_id)}.publication_ref 必须闭合到 ${String(expectedPublication)}。`,
            ));
          }
        }
      } catch (error) {
        issues.push(issue('change_unit_design_ref_unresolvable', (error as Error).message, 'reconcile_blueprint'));
      }
    }
  }
  for (const ref of cu.design_refs.filter(item => item.target.kind === 'decision')) {
    try {
      const decision = resolveRef(projectRoot, ref).target as BlueprintRecord;
      const providers = cu.requires.flatMap(requirement => {
        try {
          return [asChangeUnitArtifact(loadCanonicalChangeUnit(
            projectRoot,
            cu.blueprint_id,
            requirement.from_change_unit_id,
          ).changeUnit)];
        } catch {
          return [];
        }
      });
      issues.push(...validateChangeUnitEvolutionSeam(cu, ref, decision, providers)
        .map(item => issue(item.id, item.message, 'repair_change_unit')));
    } catch (error) {
      issues.push(issue('change_unit_design_ref_unresolvable', (error as Error).message, 'reconcile_blueprint'));
    }
  }
  return issues;
}

/**
 * M7：Feature 没有 `contracts.yaml.change_unit` sidecar 时的裁决。
 *
 * - 普通 Feature（identity 不以 `cu-` 派生）→ 不适用，零结果，既有行为不变；
 * - 合法 `cu-*` identity 且 canonical CU 存在 → **BLOCKER**：CU-bound Feature 必须有
 *   sidecar 承载机器映射；
 * - 合法 `cu-*` identity 但 canonical CU 不存在 → BLOCKER，回 P1/P2 调和（不静默放行）；
 * - 非法 `cu-*` payload → 按既有 identity 规则 fail-closed（`parseChangeUnitFeatureId` 抛错）。
 */
function requireSidecarForChangeUnitFeature(
  projectRoot: string,
  feature: string,
): { applicable: boolean; issues: ChangeUnitProjectionIssue[] } {
  if (!feature.startsWith('cu-')) return { applicable: false, issues: [] };
  let parsed: { blueprintId: string; changeUnitId: string };
  try {
    parsed = parseChangeUnitFeatureId(feature);
  } catch (error) {
    return {
      applicable: true,
      issues: [issue('change_unit_feature_identity_invalid', (error as Error).message, 'repair_feature_mapping')],
    };
  }
  try {
    loadCanonicalChangeUnit(projectRoot, parsed.blueprintId, parsed.changeUnitId);
  } catch (error) {
    const code = error instanceof ChangeUnitResolutionError ? error.code : 'change_unit_ref_unresolvable';
    return {
      applicable: true,
      issues: [issue(code, (error as Error).message, 'reconcile_blueprint')],
    };
  }
  return {
    applicable: true,
    issues: [issue(
      'change_unit_contracts_sidecar_missing',
      `Feature ${feature} 由 canonical CU ${parsed.blueprintId}/${parsed.changeUnitId} 派生，必须在 contracts.yaml 提供 change_unit sidecar（change_unit_ref + predicate/provide/design_ref mappings）。`,
      'repair_feature_mapping',
    )],
  };
}

/**
 * plan a3c7e9d1 t2：「可修改模块集合」**只从 CU touches[].design_ref** 经既有 addressing resolver
 * 解析到 development 节点取 `module` 去重（design_refs 只是设计依赖闭包）；resolver 同一 stale 语义，失败即抛。
 */
export function deriveModifiableModules(projectRoot: string, cu: ChangeUnitArtifact, resolveRef: typeof resolveComponentBlueprintRef = resolveComponentBlueprintRef): string[] {
  const modules = new Set<string>();
  for (const touch of cu.touches ?? []) {
    const node = asRecord(resolveRef(projectRoot, touch.design_ref).target);
    if (!nonEmptyString(node?.module)) throw new Error(`${blueprintRefAddress(touch.design_ref)} 缺 module，无法派生可修改模块集合；回 /component-design 补齐。`);
    modules.add(node!.module as string);
  }
  return [...modules].sort();
}

/** Product paths listed by both the current contracts and an exact, admitted CU touch. */
export function acceptedChangeUnitPlannedOutputPaths(projectRoot: string, feature: string, contracts: ContractsSpec): Set<string> {
  const outputs = new Set<string>();
  try {
    const loaded = resolveChangeUnitRef(projectRoot, contracts.change_unit?.change_unit_ref);
    const cu = asChangeUnitArtifact(loaded.changeUnit);
    if (deriveChangeUnitFeatureId(cu.blueprint_id, cu.change_unit_id) !== feature) return outputs;
    const parent = loadCanonicalBlueprint(projectRoot, cu.blueprint_id);
    if (asRecord(asRecord(parent.blueprint.review_summary)?.admission)?.status !== 'pass') return outputs;
    resolveComponentBlueprintRefFromLoaded(parent, cu.component_blueprint_ref);
    const normalize = (file: string) => normalizeContractFilePath(projectRoot, file, 'CU planned output');
    const files = (contracts.files ?? []).map(normalize);
    const structure = readProjectStructure(projectRoot, { hints: contracts.modules });
    const touches = cu.touches.filter(touch => touch.design_ref.target.kind === 'node' && touch.design_ref.target.view_id === 'development');
    const allowedModules = new Set(deriveModifiableModules(projectRoot, { ...cu, touches }, (_root, ref) => resolveComponentBlueprintRefFromLoaded(parent, ref)));
    const packages = new Set([...allowedModules].flatMap(name => structure.locate(name).length === 1 ? structure.locate(name) : []));
    for (const touch of touches) {
      for (const write of touch.write_refs) {
        const raw = write.replace(/^planned:/, '').split('#')[0];
        if (raw.includes(':')) continue;
        const declared = normalize(raw);
        for (const file of files) {
          if ((!structure.modules.length || packages.has(structure.ownerOf(file)?.package_path ?? ''))
            && (file === declared || file.startsWith(declared + '/'))) outputs.add(file);
        }
      }
    }
  } catch { return new Set(); } // Unresolved identity or paths cannot prove output ownership.
  return outputs;
}

const MACHINE_CHECKED_ARCHITECTURE_CHANGES = ['add_module', 'move_module', 'dependency_edge'];
const architectureImpactEndpoints = (decision: BlueprintRecord): string[] =>
  decision.change === 'dependency_edge' ? [String(decision.from), String(decision.to)] : [String(decision.module)];

/**
 * 与本 CU 相关的机检类 architecture_impact 决策（add_module / move_module / dependency_edge）：
 * 在 CU design_refs 中，或模块/端点落在可修改模块（或其所在层）上。施工门（`architectureImpactIssues`）与
 * 身份中立摘要（plan c4e7a9b2 B2 授权边界）共用这一个谓词。
 */
export function relevantArchitectureImpactDecisions(
  projectRoot: string,
  blueprint: BlueprintRecord,
  modifiable: string[],
  designDecisionIds: string[] = [],
  architecture?: ArchitectureDsl | null,
): BlueprintRecord[] {
  const admitted = resolveAdmittedModules(projectRoot, blueprint, architecture);
  const touched = new Set([...modifiable, ...modifiable.map(name => admitted.modules.get(name)).filter((l): l is string => Boolean(l))]);
  return selectRelevantArchitectureImpactDecisions(blueprint, touched, designDecisionIds);
}

/** 施工门、摘要与纯展示共用同一相关性谓词；touched 的层归属仍由原责任方提供。 */
export function selectRelevantArchitectureImpactDecisions(blueprint: BlueprintRecord, touched: ReadonlySet<string>, designDecisionIds: string[]): BlueprintRecord[] {
  return asRecords(asRecord(blueprint.decisions_and_gaps)?.decisions).filter(decision => decision.kind === 'architecture_impact'
    && MACHINE_CHECKED_ARCHITECTURE_CHANGES.includes(String(decision.change ?? ''))
    && (designDecisionIds.includes(String(decision.decision_id ?? '?')) || architectureImpactEndpoints(decision).some(name => touched.has(name))));
}

/**
 * plan a3c7e9d1 t3：与本 CU 相关的 architecture_impact 决策在施工前必须已生效——
 * add_module / move_module / dependency_edge 已裁决（decided_with_authority）且与当前 DSL 一致；
 * dependency_edge 按操作核对当前许可（add 须明确允许、remove 须明确禁止；没有规则或端点不明都不算生效）；
 * dsl_other 只登记，返回 WARN 文案。
 * 相关 = `relevantArchitectureImpactDecisions`。
 */
export function architectureImpactIssues(
  projectRoot: string,
  blueprint: BlueprintRecord,
  modifiable: string[],
  designDecisionIds: string[] = [],
  architecture?: ArchitectureDsl | null,
): { issues: ChangeUnitProjectionIssue[]; warnings: string[] } {
  const issues: ChangeUnitProjectionIssue[] = [];
  const warnings: string[] = [];
  const admitted = resolveAdmittedModules(projectRoot, blueprint, architecture);
  const dsl = resolveArchitecture(projectRoot, architecture);
  const layers = new Set(dsl?.outer_layers.map(layer => layer.id));
  const fail = (id: string, message: string) => issues.push(issue('cu_architecture_impact_not_effective', `decision:${id} ${message}`, 'reconcile_blueprint'));
  for (const decision of asRecords(asRecord(blueprint.decisions_and_gaps)?.decisions)) {
    if (decision.kind === 'architecture_impact' && decision.change === 'dsl_other') {
      warnings.push(`decision:${String(decision.decision_id ?? '?')} dsl_other（${asStrings(decision.affected_items).join('、')}）不机检：请人工核对该 DSL 变更已经权威批准并经 framework-init 获准路径落盘。`);
    }
  }
  for (const decision of relevantArchitectureImpactDecisions(projectRoot, blueprint, modifiable, designDecisionIds, architecture)) {
    const id = String(decision.decision_id ?? '?');
    const change = String(decision.change ?? '');
    const endpoints = architectureImpactEndpoints(decision);
    if (decision.status !== 'decided_with_authority') {
      fail(id, `status=${String(decision.status)}：架构影响未裁决（open_decision），当前 CU 不得施工；回 /component-design 取得权威裁决。`);
      continue;
    }
    if (change === 'add_module' && dsl && !layers.has(String(decision.layer))) fail(id, `layer=${String(decision.layer)} 不在当前 DSL outer_layers。`);
    if (change === 'move_module' && !dsl) fail(id, `move_module 无从生效：${ARCHITECTURE_UNCONFIGURED}；只搬目录时改用源/目标引用和修改范围表达，确要约定逻辑层先采纳完整的架构约束。`);
    else if (change === 'move_module' && (!layers.has(String(decision.from_layer)) || !layers.has(String(decision.to_layer)))) fail(id, 'from_layer/to_layer 不在当前 DSL outer_layers。');
    if (change !== 'dependency_edge') continue;
    if (!dsl) {
      fail(id, `${endpoints[0]} → ${endpoints[1]} 的许可变更无从生效：${ARCHITECTURE_UNCONFIGURED}。dependency_edge 只表达规则变化；只增删实际 import 时去掉这条决策，按源码、模块声明和构建核对；确要立规则先由设计责任方采纳完整的架构约束。`);
      continue;
    }
    const unresolved = endpoints.filter(name => !admitted.modules.has(name) && !layers.has(name));
    if (unresolved.length > 0) { fail(id, `端点无法解析为获准模块或外层 id：${unresolved.join('、')}。`); continue; }
    const { state, reason } = componentDependencyPermission(projectRoot, endpoints[0], endpoints[1], admitted.declared, architecture);
    if (state === 'unresolved') fail(id, `${endpoints[0]} → ${endpoints[1]} 的许可无法判定：${reason}；先补齐归属，不得当作已允许或已禁止。`);
    if (decision.direction === 'add' && state === 'forbidden') fail(id, `${endpoints[0]} → ${endpoints[1]} 当前 DSL 不允许；先经 设计 owner 的正式 DSL 修订通道（无人值守原需求内自动修订）改 DSL，plan 不是 DSL writer。`);
    if (decision.direction === 'remove' && state === 'allowed') fail(id, `${endpoints[0]} → ${endpoints[1]} 已批准删除但当前 DSL 仍允许（删除未生效）；先经 framework-init 获准路径改 DSL。`);
  }
  return { issues, warnings };
}

export interface ChangeUnitBlueprintScope {
  changeUnit: ChangeUnitArtifact;
  blueprint: BlueprintRecord;
  modifiable: string[];
  terms: TermFact[];
  admitted: AdmittedModules;
}

/**
 * 叙述路径（spec.md / plan.md required）的 CU-bound 投影源：普通 Feature 返回 null（既有门禁原样）；
 * `cu-` identity 时返回蓝图派生的可修改模块集合 / 术语事实 / 获准模块；解析失败（含 stale）抛错。
 */
export function loadChangeUnitBlueprintScope(projectRoot: string, feature: string): ChangeUnitBlueprintScope | null {
  if (!feature.startsWith('cu-')) return null;
  const identity = parseChangeUnitFeatureId(feature);
  const changeUnit = asChangeUnitArtifact(loadCanonicalChangeUnit(projectRoot, identity.blueprintId, identity.changeUnitId).changeUnit);
  const blueprint = resolveComponentBlueprintRef(projectRoot, changeUnit.component_blueprint_ref).blueprint;
  return {
    changeUnit,
    blueprint,
    modifiable: deriveModifiableModules(projectRoot, changeUnit),
    terms: terminologyFacts(blueprint, projectRoot),
    admitted: resolveAdmittedModules(projectRoot, blueprint),
  };
}

/**
 * ID-only 映射完整性（predicate / provide / design_ref ↔ canonical CU）。只比对 canonical CU 与
 * contracts 映射，不经精确引用解析器——plan b2d7f4e9 §3.1 的 Feature↔CU 绑定核对复用它。
 */
export function changeUnitMappingIssues(
  projectRoot: string,
  section: Record<string, unknown>,
  cu: ChangeUnitArtifact,
  phase: ProjectionPhase,
): ChangeUnitProjectionIssue[] {
  const testing = featureDeviceTestPaths(projectRoot, deriveChangeUnitFeatureId(cu.blueprint_id, cu.change_unit_id));
  return [
    ...checkIdMappings('predicate', cu.target_predicates as unknown as ChangeUnitRecord[], records(section.predicate_mappings), phase, projectRoot, testing),
    ...checkIdMappings('provide', cu.provides as unknown as ChangeUnitRecord[], records(section.provide_mappings), phase, projectRoot, testing),
    ...checkDesignMappings(cu, records(section.design_ref_mappings), phase, projectRoot, testing),
  ];
}

export function validateChangeUnitFeatureProjection(
  projectRoot: string,
  feature: string,
  contracts: ContractsSpec | undefined,
  acceptance: AcceptanceSpec | undefined,
  useCasesPresent: boolean,
  phase: ProjectionPhase,
  dags: DagProjectionLike[] = [],
  options: { changeUnitOverride?: ChangeUnitArtifact; designOnly?: boolean; resolveBlueprintRef?: typeof resolveComponentBlueprintRef; architecture?: ArchitectureDsl | null } = {},
): ChangeUnitProjectionResult {
  const section = asRecord(contracts?.change_unit);
  if (!section && !options.designOnly) {
    // M7：缺 sidecar 时"不适用"只对**普通 Feature**成立。Feature identity 以 `cu-` 派生
    // 时它归属某份蓝图，缺 `contracts.yaml.change_unit` 就是缺机器映射真源，不能静默放行。
    return { ...requireSidecarForChangeUnitFeature(projectRoot, feature), useCasesRequired: false, dagRequired: false };
  }
  const issues: ChangeUnitProjectionIssue[] = [];
  for (const key of Object.keys(section ?? {})) {
    if (!CHANGE_UNIT_ALLOWED_KEYS.has(key)) issues.push(issue('change_unit_projection_unknown_field', `contracts.change_unit.${key} 不属于 ID-only 投影。`));
  }
  for (const forbidden of ['runtime_flow_slices', 'use_cases_required', 'dag_required']) {
    if (contracts && Object.prototype.hasOwnProperty.call(contracts, forbidden)) {
      issues.push(issue('change_unit_parallel_runtime_authority', `contracts.${forbidden} 不得成为第二运行时/派生义务真源。`));
    }
  }
  let cu: ChangeUnitArtifact | undefined = options.changeUnitOverride;
  if (!cu) {
    try {
      const loaded = resolveChangeUnitRef(projectRoot, section?.change_unit_ref);
      cu = asChangeUnitArtifact(loaded.changeUnit);
    } catch (error) {
      const code = error instanceof ChangeUnitResolutionError ? error.code : 'change_unit_ref_unresolvable';
      // 路线直接取验证器 issue 的 route：canonical CU 的 BLOCKER 全是 reconcile_blueprint（指针过期）才回设计 owner，其余仍是映射修复。
      const blockers = error instanceof ChangeUnitResolutionError ? error.issues ?? [] : [];
      const reconcile = blockers.length > 0 && blockers.every(item => item.route === 'reconcile_blueprint');
      issues.push({
        ...issue(code, (error as Error).message, reconcile ? 'reconcile_blueprint' : 'repair_feature_mapping'),
        ...(reconcile && blockers.every(item => item.id === BLUEPRINT_REF_STALE_ISSUE) ? { reason: 'blueprint_ref_stale' as const } : {}),
        ...(blockers.length ? { codes: blockers.map(item => item.id) } : {}),
      });
      return { applicable: true, issues, useCasesRequired: false, dagRequired: false };
    }
  }
  const expectedFeature = deriveChangeUnitFeatureId(cu.blueprint_id, cu.change_unit_id);
  if (feature !== expectedFeature) {
    issues.push(issue('change_unit_feature_identity_mismatch', `Feature=${feature}，canonical 派生 identity=${expectedFeature}。`));
  }
  const design = validateChangeUnitDesign(projectRoot, cu as unknown as ChangeUnitRecord, { resolveBlueprintRef: options.resolveBlueprintRef });
  issues.push(...design.issues.map(item => issue(
    item.id,
    item.message,
    item.route === 'reconcile_blueprint' ? 'reconcile_blueprint' : 'repair_change_unit',
  )));
  for (const forbidden of ['purpose', 'target_predicates', 'provides', 'design_refs', 'verification_refs']) {
    if (Object.prototype.hasOwnProperty.call(section ?? {}, forbidden)) {
      issues.push(issue('change_unit_definition_copied', `contracts.change_unit 不得复制 canonical ${forbidden}。`));
    }
  }
  if (!options.designOnly) {
    const componentProjection = resolveComponentSelectionProjection(projectRoot, contracts!, cu, options.resolveBlueprintRef);
    contracts = componentProjection.contracts;
    issues.push(...changeUnitMappingIssues(projectRoot, asRecord(contracts.change_unit)!, cu, phase));
    issues.push(...componentProjection.findings
      .map(finding => issue('component_asset_projection', finding.message, finding.route)));
  }
  const warnings: string[] = [];
  try {
    const modifiable = deriveModifiableModules(projectRoot, cu, options.resolveBlueprintRef);
    const outside = [...new Set((contracts!.modules ?? []).map(item => item.name))].filter(name => !modifiable.includes(name)).sort();
    if (outside.length > 0) {
      warnings.push(`实际计划涉及预测 touches 之外的模块：${outside.join(', ')}。review 须核实必要性、公共契约兼容与影响；真实架构变化仍回设计责任方。`);
    }
    const designDecisionIds = cu.design_refs.filter(ref => ref.target.kind === 'decision').map(ref => ref.target.id);
    const architecture = architectureImpactIssues(projectRoot, (options.resolveBlueprintRef ?? resolveComponentBlueprintRef)(projectRoot, cu.component_blueprint_ref).blueprint, modifiable, designDecisionIds, options.architecture);
    issues.push(...architecture.issues);
    warnings.push(...architecture.warnings);
  } catch (error) {
    issues.push(issue('cu_scope_matches_blueprint', `无法从蓝图派生可修改模块集合：${(error as Error).message}`, 'reconcile_blueprint'));
  }
  const runtime = runtimeFacts(contracts!);
  issues.push(...runtime.issues);
  issues.push(...checkVerticalSlice(projectRoot, cu, contracts!, options.resolveBlueprintRef));
  const useCasesRequired = runtime.useCasesRequired || acceptanceNeedsUseCase(acceptance);
  const dagRequired = acceptanceNeedsDag(acceptance) || (hasUnitScope(acceptance) && runtime.dagComplexity);
  if (useCasesRequired && !useCasesPresent) {
    issues.push(issue('change_unit_use_cases_required', '机械派生事实要求 use-cases.yaml，但产物缺失。'));
  }
  if (dagRequired && dags.length === 0 && phase === 'ut') {
    issues.push(issue('change_unit_dag_required', 'unit/both 复杂流要求 ephemeral DAG，但未找到 DAG。'));
  }
  if (dagRequired && dags.length > 0 && useCasesPresent) {
    for (const dag of dags) {
      if (!nonEmptyString(dag.dag.use_case) || !Array.isArray(dag.dag.branches) || dag.dag.branches.length === 0) {
        issues.push(issue('change_unit_dag_use_case_link_missing', '复杂流 DAG 必须链接 use_case 与 branches。'));
      }
    }
  }
  return { applicable: true, changeUnit: cu, issues, useCasesRequired, dagRequired, warnings };
}

export function checkChangeUnitFeatureProjection(
  ctx: CheckContext,
  phase: ProjectionPhase,
  dags: DagProjectionLike[] = [],
): CheckResult[] {
  const componentChecks = ['plan', 'coding', 'review'].includes(phase) ? checkComponentSelections(ctx) : [];
  const contractsInput = ctx.resolvedInputs?.values.contracts;
  // A consumer with unavailable frozen inputs cannot report an absent sidecar from a missing projection.
  if (contractsInput && contractsInput.state !== 'resolved' && phase !== 'plan' && !ctx.featureSpec.contracts) return componentChecks;
  const result = validateChangeUnitFeatureProjection(
    ctx.projectRoot,
    ctx.feature,
    ctx.featureSpec.contracts,
    ctx.featureSpec.acceptance,
    Boolean(ctx.featureSpec.useCases),
    phase,
    dags,
  );
  if (!result.applicable) return componentChecks;
  const implementationNotes: string[] = [];
  if (!CONTRACT_FREEZE_PHASES.has(phase)) {
    const section = asRecord(ctx.featureSpec.contracts?.change_unit);
    const refs = [...new Set(['predicate_mappings', 'provide_mappings', 'design_ref_mappings']
      .flatMap(key => records(section?.[key]).flatMap(row => asStrings(row.implementation_refs))))];
    for (const raw of refs) {
      const ref = raw.startsWith('planned:') ? raw.slice(8) : raw;
      const [file, symbol] = ref.split('#');
      try {
        const safe = validateProjectRelativePath(ctx.projectRoot, file, 'implementation hint');
        const absolute = path.join(ctx.projectRoot, safe);
        if (!fs.existsSync(absolute) || !fs.statSync(absolute).isFile()
          || symbol && !fs.readFileSync(absolute, 'utf8').includes(symbol)) implementationNotes.push(raw);
      } catch { /* Invalid references already belong to the structural check above. */ }
    }
  }
  // plan c4e7a9b2 A1：plan 责任阶段门——手写 contracts 与当前设计权威对齐。不放进 validateChangeUnitFeatureProjection：
  // 投影自己（deriveBlueprintSkillInput）调用它，放进去会自递归。惰性 require 同理避开模块环。
  /* eslint-disable-next-line @typescript-eslint/no-require-imports */
  const authority = phase === 'plan' ? (require('./blueprint-skill-projection') as typeof import('./blueprint-skill-projection')).checkAuthoritativeContentAligned(ctx, 'contracts') : [];
  const dslWarnings: CheckResult[] = (result.warnings ?? []).map(details => ({
    id: 'cu_architecture_dsl_other', category: 'traceability' as const, description: 'architecture_impact dsl_other 只登记不机检',
    severity: 'MAJOR' as const, status: 'WARN' as const, details,
  }));
  if (result.issues.length > 0) {
    return [...componentChecks, ...dslWarnings, ...authority, ...result.issues.map(item => ({
      id: item.id,
      category: 'traceability' as const,
      description: 'Change Unit → Feature ID-only 施工投影',
      severity: 'BLOCKER' as const,
      status: 'FAIL' as const,
      details: item.message,
      ...(item.id === 'component_asset_projection' ? {
        affected_files: [path.relative(ctx.projectRoot, featureFilePath(ctx.projectRoot, ctx.feature, 'contracts.yaml')).replace(/\\/g, '/')],
      } : {}),
      ...(phase === 'ut' && item.id === 'change_unit_use_cases_required' ? {
        repair_owner: 'plan' as const,
        affected_files: [path.relative(ctx.projectRoot, featureFilePath(ctx.projectRoot, ctx.feature, 'contracts.yaml')).replace(/\\/g, '/')],
      } : {}),
      // Both canonical blueprint and CU definition issues use the existing design-owner recovery.
      ...(item.route === 'reconcile_blueprint' || item.route === 'repair_change_unit' ? { repair_owner: 'external' as const, structured: { kind: 'design_authority', reason: item.reason ?? 'other', codes: item.codes ?? [item.id] } } : {}),
      suggestion: item.route === 'reconcile_blueprint'
        ? '停止 Feature 补模，返回 P1 调和 canonical blueprint。'
        : item.route === 'repair_change_unit'
          ? '修正 canonical CU 定义并重新绑定 Feature。'
          : item.id === 'component_asset_projection'
            ? '在 contracts.change_unit.design_ref_mappings 修正组件映射，并按已引用 decision 对齐 resolution/component_ref；保留上游施工契约的组件理由。若选型结论本身需要改变，回原设计 owner 裁定，不在 plan 自行换选。'
            : '修正 contracts.change_unit ID-only 映射或既有 state_management 施工事实。',
    }))];
  }
  return [...componentChecks, ...dslWarnings, ...authority, {
    id: 'change_unit_feature_projection',
    category: 'traceability',
    description: 'Change Unit → Feature ID-only 施工投影',
    severity: implementationNotes.length ? 'MAJOR' : 'BLOCKER',
    status: implementationNotes.length ? 'WARN' : 'PASS',
    details: `canonical CU 映射完整；use_cases_required=${result.useCasesRequired}，dag_required=${result.dagRequired}。实现引用仅作定位，不证明行为完成。` + (implementationNotes.length ? '\n以下私有实现定位未确认，review/UT须按实际源码核实，不要求凑预测名字：' + implementationNotes.join('、') : ''),
    affected_files: [featureFilePath(ctx.projectRoot, ctx.feature, 'contracts.yaml')],
  }];
}
