import * as fs from 'fs';
import * as path from 'path';
import * as crypto from 'crypto';
import * as YAML from 'yaml';
import { resolveFeatureArtifact, loadFrameworkConfig, featureFilePath, type ArchitectureDsl } from '../../config';
import { loadWorkflowSpec } from '../../workflow-loader';
import { loadEffectiveExecutionScope, resolveEffectiveScopeSource } from './goal-run-creation';
import { resolveExecutionScope, findSubtractedRequiredObligations, readScopeRevisionUserControl, applyScopeUserControl, type ExecutionScope, type ExecutionScopeInput } from './execution-scope';
import { readScopeAcceptance, collectResolvedScopeFacts, resolveChangeUnitImpactFacts, recomputeDefinitionFacts, featureTrackDeclPath } from './feature-track';
import { loadGoalManifestFromRun } from './goal-manifest';
import { asRecord, asRecords, asStrings, getId, issue, type BlueprintIssue, type BlueprintRecord } from './component-blueprint-model';
import { resolveBlueprintTarget, stableAddressIndex } from './blueprint-addressing';
import type { ComponentBlueprintRef } from './component-blueprint-model';
import type { ChangeUnitArtifact, StoredChangeUnitConstructionMapping } from './change-unit-model';
import { componentBlueprintPath, currentComponentBlueprintRef, loadCanonicalBlueprint, resolveComponentBlueprintRef, resolveComponentBlueprintRefFromLoaded, resolveBlueprintCandidateRefFromLoaded, validateComponentBlueprintRefShape } from './component-blueprint-path';
import { parseChangeUnitFeatureId, loadCanonicalChangeUnit, asChangeUnitArtifact, changeUnitPath, BLUEPRINT_REF_STALE_ISSUE } from './change-unit-path';
import { validateChangeUnitDesign } from './change-unit-design-gate';
import { blueprintRefAddress } from './change-unit-model';
import { currentScopeItems, requirementTraceability, resolveCurrentScopeSource } from './blueprint-requirement-traceability';
import { validateChangeUnit } from './change-unit-validator';
import { checkChangeUnitFeatureProjection, validateChangeUnitFeatureProjection, changeUnitMappingIssues, relevantArchitectureImpactDecisions } from './change-unit-feature-projection';
import { completeModuleFields, resolveCuConstructionModules } from './cu-construction-modules';
import { projectComponentSelections, resolveComponentSelectionProjection } from './component-selection-check';
import { resolveContractFileReferences, findUnplannedContractFileReferences, CONTRACT_FILE_REFERENCE_FIELDS } from './contract-reference-closure';
import { acceptanceLinkedUseCaseFailure, acceptanceUnitDeviceFocusConflict, checkAcceptanceContent, checkAcceptanceUtLayerComplete, checkAcceptanceDeviceFocusPresent, checkAcceptanceLinkedUseCases, extractAcceptanceIdRefs } from './check-acceptance';
import { isInsideProjectRoot, existingProjectPathSpelling, inferLegacyProjectRoot, realProjectPath, resolveDependencyPath } from './project-relative-path';
import { blueprintEvidencePath, blueprintSourceReferences, hasAuthoritativeBlueprintSource, isDeclaredBlueprintFile, isOwnBlueprintSource } from './blueprint-provenance';
import { evaluateAcceptanceFlowStructure, isP0DeviceInteractive, projectAcceptanceFlows, type AcceptanceCriterion } from './p0-semantic-gates';
import { SpecLoader, normalizeUseCasePortCalls } from './spec-loader';
import { inspectTypedConstructionContent } from './design-content-checks';
import { checkUseCaseSpecSchema } from './design-content-checks';
import type { AcceptanceSpec, CheckContext, CheckResult, ContractsSpec } from './types';
import { readBoundInput, type ResolutionDependency, type InputBinding } from './capability-resolution';
import { resolveCheckDisposition } from './check-disposition';
import { createIdentityNeutralDigestReaders, identityNeutralDigest, type IdentityNeutralDigestReaders } from './identity-neutral-digest';
import { checkRequirementQuote } from './request-intake';
import { classifyGoalRunsDir } from './goal-runner-phase';
import { ArtifactSchemaError, resolveArtifactContent } from './artifact-content';
import { blueprintMethodProjection, isBlueprintMethodRef, type BlueprintMethodIssue } from './blueprint-method-projection';

export type BlueprintProjectionKind = 'acceptance' | 'contracts';
/** Author-produced temporary mapping; canonical identity is filled by the accepting writer. */
export type ChangeUnitConstructionMapping = Omit<NonNullable<ContractsSpec['change_unit']>, 'change_unit_ref'>;

function compactConstructionMapping(raw: unknown, cu: ChangeUnitArtifact, sharedDesign = false): StoredChangeUnitConstructionMapping {
  const source = asRecord(raw);
  if (!source) return {};
  const keys = ['predicate_mappings', 'provide_mappings', 'design_ref_mappings'] as const;
  const compact = Object.fromEntries(keys.filter(key => source[key] !== undefined).map(key => [key, structuredClone(source[key])]));
  if (!Array.isArray(compact.design_ref_mappings)) return compact as StoredChangeUnitConstructionMapping;
  compact.design_ref_mappings = compact.design_ref_mappings.flatMap((value: unknown) => {
    const row = asRecord(value);
    if (!row) return [value]; // The shared typed content validator reports malformed rows.
    const ref = asRecord(row.design_ref);
    if (!ref || ref.artifact && (ref.blueprint_id !== cu.blueprint_id || ref.component_id !== cu.component_id)) {
      throw new Error('施工映射指向其它蓝图或缺少设计目标。');
    }
    const target = ref.target ?? ref;
    if (!cu.design_refs.some(item => canonical(item.target) === canonical(target))) {
      if (sharedDesign) return [];
      throw new Error('施工映射指向本单元未选择的设计目标。');
    }
    return [{ ...row, design_ref: target }];
  });
  return compact as StoredChangeUnitConstructionMapping;
}

function declaredConstructionMappings(cu: ChangeUnitArtifact, selected: BlueprintContentTarget[]): StoredChangeUnitConstructionMapping[] {
  const explicit = selected.flatMap(({ target }) => {
    const mapping = asRecord(asRecord(target.contracts)?.change_unit);
    if (!mapping) return [];
    const identity = asRecord(mapping.change_unit_ref);
    if (identity && (identity.change_unit_id !== cu.change_unit_id || identity.blueprint_id !== cu.blueprint_id)) return [];
    const matches = (key: 'predicate' | 'provide', expected: string[]): boolean => {
      const actual = asRecords(mapping[`${key}_mappings`]).map(row => row[`${key}_id`]);
      return actual.length === expected.length && expected.every(id => actual.includes(id));
    };
    return matches('predicate', cu.target_predicates.map(row => row.predicate_id))
      && matches('provide', cu.provides.map(row => row.provide_id)) ? [compactConstructionMapping(mapping, cu, true)] : [];
  });
  return [...new Map(explicit.map(item => [canonical(item), item])).values()];
}

/** Keep candidate mappings that the selected canonical design cannot reproduce. */
export function retainChangeUnitConstructionMapping(cu: ChangeUnitArtifact, blueprint: BlueprintRecord,
  authored?: ChangeUnitConstructionMapping): void {
  const mapping = authored ?? cu.construction_mapping;
  if (!mapping) return;
  const declared = declaredConstructionMappings(cu, selectBlueprintSkillContent(blueprint, cu).selected);
  const compact = compactConstructionMapping(mapping, cu);
  const retained = Object.fromEntries(Object.entries(compact).filter(([key, value]) => declared.length !== 1
    || canonical(declared[0][key as keyof ChangeUnitConstructionMapping]) !== canonical(value)));
  if (Object.keys(retained).length) cu.construction_mapping = retained;
  else delete cu.construction_mapping;
}

function constructionMapping(cu: ChangeUnitArtifact, sha: string, selected: BlueprintContentTarget[],
  authored?: ChangeUnitConstructionMapping): ContractsSpec['change_unit'] | undefined {
  const declared = declaredConstructionMappings(cu, selected);
  const stored = authored ?? cu.construction_mapping;
  if (declared.length > 1 && !stored) throw new Error('设计来源含多个 CU 映射，原作者须明确本单元的实际落点。');
  if (!stored && !declared.length) return undefined;
  const raw: BlueprintRecord = { ...(declared.length === 1 ? declared[0] : {}), ...compactConstructionMapping(stored, cu) };
  for (const row of asRecords(raw.design_ref_mappings)) {
    row.design_ref = structuredClone(cu.design_refs.find(ref => canonical(ref.target) === canonical(row.design_ref)));
  }
  return { ...raw, change_unit_ref: { artifact: 'change-unit@1', component_id: cu.component_id, blueprint_id: cu.blueprint_id,
    change_unit_id: cu.change_unit_id, revision: cu.revision, artifact_sha256: sha } } as ContractsSpec['change_unit'];
}

/** Read-only construction inputs shared by readiness, scope preparation and the original writer. */
export function resolveChangeUnitConstructionInputs(projectRoot: string, feature: string, frameworkRoot: string): {
  contracts?: ContractsSpec; acceptance?: AcceptanceSpec; useCasesPresent: boolean; gap?: string;
} {
  const projected = deriveBlueprintSkillInput(projectRoot, feature, frameworkRoot, 'contracts');
  if (projected.state !== 'resolved') return { useCasesPresent: false, gap: projected.detail ?? '设计未给出可消费的施工映射' };
  const contracts = projected.value as ContractsSpec;
  const acceptance = projected.artifacts?.['acceptance@1'] as AcceptanceSpec | undefined;
  const useCasesPresent = !!projected.artifacts?.['use-cases@1'];
  // The projection has already validated the current targets and mapping using its in-memory CU.
  if (!contracts.change_unit) return { useCasesPresent, gap: '当前 CU 缺少可消费的施工映射。' };
  return { contracts, acceptance, useCasesPresent };
}
/** plan 9c3d7e1a §3：invalid 的结构化原因——取自 validateChangeUnit 的 issue code，不解析 detail 文本。 */
export type DesignAuthorityInvalidReason = 'blueprint_ref_stale' | 'other';
/**
 * B1 原因码在蓝图里的位置：哪份蓝图、哪个 design_ref 目标、目标下的哪个字段（点分路径）。
 * `authority_content_not_machine_structure` → acceptance / contracts / use_cases。
 */
export interface DesignAuthorityLocation { blueprint_id: string; target: { kind: string; view_id?: string; id: string }; field: string }
export interface BlueprintSkillProjection {
  state: 'resolved' | 'absent' | 'invalid';
  dependencies: ResolutionDependency[];
  detail?: string;
  /** 仅 invalid：BLOCKER 只有 `change_unit_blueprint_ref_stale` 时为 'blueprint_ref_stale'，其余 'other'。 */
  reason?: DesignAuthorityInvalidReason;
  /** 仅 invalid（plan 9c3d7e1a §5.0）：失败处的 issue code——验证器 / 解析器 / 设计门的既有 code，或投影自身抛错点的 code；分类表按它判 B1 / B2。 */
  codes?: string[];
  /** 仅 invalid（plan 9c3d7e1a t6 codex 第五轮）：B1 原因码在蓝图里的位置——修复只许改这些位置。 */
  locations?: DesignAuthorityLocation[];
  failures?: Array<{ codes: string[]; detail: string; locations: DesignAuthorityLocation[]; candidateOwned?: boolean }>;
  value?: AcceptanceSpec | ContractsSpec;
  artifacts?: Record<string, unknown>;
}

/** Publish new design facts through P2's existing report field, never mutate the born scope. */
export function designScopeRevisionChecks(ctx: CheckContext, checks: CheckResult[]): CheckResult[] {
  const subject = ctx.factsContext?.subject;
  // D1 §6.4：无 run 不再直接放弃修订提议——feature 载体也要能发布新设计事实。
  // 身份位按载体二分：run 载体取 `run_id`，feature 载体（`{ feature }`）走统一入口的 feature 分支。
  // plan f7045213 第二批：已登记为披露的账本与形状类失败（探索过程的自报数字与格式，不是设计事实的依据）
  // 不挡发布；其余任何 FAIL（不分级别）保持原判据——这里不整体改成谓词。
  if (!subject || !('feature' in subject) || !ctx.resolvedInputs || checks.some(check => check.status === 'FAIL' && resolveCheckDisposition(check).action !== 'disclose')) return [];
  const runId = 'run_id' in subject ? subject.run_id : undefined;
  if ('run_id' in subject && !runId) return [];
  const scope = loadEffectiveExecutionScope(ctx.projectRoot, ctx.feature, runId, ctx.frameworkRoot);
  // plan a9f3c7d2 第二笔（R5）：request 终点原先被整个排除在定义事实修订之外，于是单职责 spec/plan
  // 即使产出合法 acceptance/contracts、检查全 PASS，出生时的 unknown 也永远关不掉，run 恒判
  // `execution_scope_unresolved`。两种终点都进；下面三处按 completion_target 二分，feature 分支一字不变。
  if (!scope) return [];
  const kind = ctx.phase === 'spec' ? 'acceptance-context' : 'design-context';
  const inputId = ctx.phase === 'spec' ? 'acceptance' : 'contracts';
  const resolved = ctx.resolvedInputs.values[inputId];
  if (resolved?.state !== 'resolved') return [];
  const legacyRoot = inferLegacyProjectRoot(ctx.projectRoot, scope);
  const located = (binding: InputBinding, includeRawHash = true): string => canonical({ ...binding, dependencies: binding.dependencies.map(dependency => {
    const { sha256, ...identity } = dependency;
    return { ...identity, ...(includeRawHash ? { sha256 } : {}), path: resolveDependencyPath(ctx.projectRoot, dependency.path, legacyRoot) };
  }) });
  if (scope.obligations.some(obligation => obligation.kind === kind && obligation.basis.some(binding => {
    if (located(binding) === located(resolved.binding)) return true;
    if (located(binding, false) !== located(resolved.binding, false)) return false;
    try {
      // Only raw bytes drifted; the original binding reader still has to prove the same parsed authority.
      readBoundInput({ projectRoot: ctx.projectRoot, frameworkRoot: ctx.frameworkRoot, feature: ctx.feature, phase: ctx.phase,
        track: 'full', inputContext: ctx.resolvedInputs!.context }, binding, legacyRoot);
      return true;
    } catch { return false; }
  }))) return [];
  const remaining = [...new Set(scope.obligations.filter(obligation => obligation.applicability === 'required' && !obligation.satisfied_by?.length && obligation.owner_phase !== ctx.phase).map(obligation => obligation.owner_phase))];
  // 请求动作按终点二分：feature 终点仍是「除本阶段外还剩哪些责任阶段」；request 终点是单职责请求，
  // 请求动作**就是它自己**——结构上不可能新增阶段（`feature-track.ts` 另有一道 fail-closed 校验兜底）。
  const requestedPhases = scope.completion_target === 'feature' ? remaining : [ctx.phase];
  if (!requestedPhases.length) return [];
  const facts = scope.obligations.filter(obligation => ctx.phase !== 'spec' || obligation.applicability !== 'unknown' || !['unit-evidence:pending', 'device-evidence:pending', 'unit-evidence:acceptance', 'device-evidence:acceptance'].includes(obligation.id)).map(obligation => {
    if (obligation.kind !== kind) return structuredClone(obligation);
    const basis = obligation.basis.filter(binding => !(binding.source.kind === 'artifact'
      ? binding.source.artifact === `${inputId}@1`
      : binding.source.provider_id === `derive.blueprint-${inputId}`));
    return { ...obligation, applicability: 'required' as const, reason: `${ctx.phase} produced validated design content`, basis: [...basis, resolved.binding], satisfied_by: [resolved.binding] };
  });
  if (!facts.some(fact => fact.kind === kind)) facts.push({ id: `${kind}:design-output`, kind, owner_phase: ctx.phase, applicability: 'required', reason: `${ctx.phase} produced validated design content`, basis: [resolved.binding], satisfied_by: [resolved.binding] });
  if (ctx.phase === 'spec') {
    for (const fact of facts.filter(fact => fact.kind === 'unit-evidence' || fact.kind === 'device-evidence')) {
      fact.basis = [...fact.basis.filter(binding => binding.input_id !== 'acceptance'), resolved.binding];
    }
  }
  const proposal: ExecutionScopeInput = { request: { completion_target: scope.completion_target, requested_results: scope.requested_results, requested_phases: requestedPhases,
    // D0.1: inherit the sourced impact judgement — dropping it sends device back to `unknown`
    // on every revision, so a legal zero-device scope would regress one step each time.
    ...(scope.request_impact ? { impact: scope.request_impact } : {}) },
    facts, contract_fingerprints: [], control_edges: scope.control_edges };
  const workflow = loadWorkflowSpec(ctx.frameworkRoot, loadFrameworkConfig(ctx.projectRoot).active_workflow ?? 'spec-driven');
  const events = runId ? (() => {
    const { loadEventsJsonlStrict } = require('./goal-runner-phase') as typeof import('./goal-runner-phase');
    const manifest = loadGoalManifestFromRun(ctx.projectRoot, runId, { feature: ctx.feature });
    const loaded = loadEventsJsonlStrict(path.resolve(ctx.projectRoot, manifest.report_dir, 'events.jsonl'));
    return loaded.missing || loaded.corruptLines.length ? [] : loaded.events;
  })() : [];
  const control = readScopeRevisionUserControl(scope, proposal, runId ? { projectRoot: ctx.projectRoot, feature: ctx.feature, runId, events } : undefined);
  if (control.source) proposal.request.user_control = control.source;
  // Preserve this producer's validated binding; re-read other definitions rather
  // than carrying an obsolete input proof across the unit's concurrent edits.
  // Existing requested implementation facts are shared objects; this filtered view does not create new obligations.
  recomputeDefinitionFacts({ ...proposal, facts: proposal.facts.filter(fact => fact.kind !== kind) },
    { projectRoot: ctx.projectRoot, feature: ctx.feature, frameworkRoot: ctx.frameworkRoot }, workflow, true);
  const factsContext = {
    projectRoot: ctx.projectRoot, feature: ctx.feature, frameworkRoot: ctx.frameworkRoot, ...(runId ? { currentRunId: runId } : {}),
    // requirement source (checker-side revision budget): the run's frozen manifest.requirement —
    // this checker only runs inside a real run, so the manifest is always the authority here.
      // requirement source：run 载体取冻结 manifest；feature 载体没有 run manifest，
      // 需求文本留空（provenance 比对由出生冻结时做过，这里不编一份，见批次 2 教训 #15）。
    requirement: runId ? loadGoalManifestFromRun(ctx.projectRoot, runId, { feature: ctx.feature }).requirement : undefined,
    impactInherited: true,
  };
  // Budget the same prospective basis as the runtime without changing the stored producer proposal.
  const sourceBudget = { ...proposal, request: { ...proposal.request } };
  let verifiedFacts = resolveChangeUnitImpactFacts(sourceBudget, factsContext);
  let reopened = false;
  for (const fact of proposal.facts) {
    if (fact.kind === kind || !['acceptance-context', 'design-context'].includes(fact.kind) || !fact.satisfied_by) continue;
    const stale = new Set(verifiedFacts.satisfied_by.filter(entry => entry.obligation_id === fact.id && !entry.ok).map(entry => entry.ref_index));
    const kept = fact.satisfied_by.filter((ref, index) => !('input_id' in ref) || !stale.has(index));
    if (kept.length === fact.satisfied_by.length) continue;
    if (kept.length) fact.satisfied_by = kept; else delete fact.satisfied_by;
    reopened = true;
  }
  if (reopened) verifiedFacts = collectResolvedScopeFacts(sourceBudget,
    sourceBudget.request.impact === proposal.request.impact ? factsContext : { ...factsContext, impactInherited: false });
  // Reading the new proposal still uses the strict binding reader. Dropping a
  // stale proof reopens its owner; it never declares the other definition done.
  const acceptance = ctx.phase === 'spec' && ctx.featureSpec.acceptance
    ? { value: ctx.featureSpec.acceptance, binding: resolved.binding }
    : readScopeAcceptance(ctx.projectRoot, proposal, { feature: ctx.feature, frameworkRoot: ctx.frameworkRoot });
  const next = applyScopeUserControl(resolveExecutionScope(sourceBudget, workflow, acceptance, verifiedFacts), workflow, control);
  if (findSubtractedRequiredObligations(scope, next, control.allowedSubtractions).length) {
    return [{ id: 'design_scope_facts', category: 'structure', severity: 'BLOCKER', status: 'FAIL', description: '设计修订不得静默删除冻结义务', details: '新验收与既有 required 义务冲突；返回 scope owner 澄清，不缩减本 run 责任', suggestion: '回到 scope owner 澄清验收变化，保留已冻结义务；正式需求变化沿既有 correction/successor 处理。' }];
  }
  // feature 终点：空链＝没有可交接的下一步，不必发提案（既有语义）。
  // request 终点：空链**正是**「本阶段定义义务已满足、没有下一步」——这条修订必须发出去，
  // 否则出生时的 unknown 关不掉，单职责请求永远到不了成功终局。
  if (!next.phase_chain.length && scope.completion_target === 'feature') return [];
  return [{ id: 'design_scope_facts', category: 'structure', severity: 'MINOR', status: 'PASS', description: '新设计事实交由既有 P2 边界重签', details: `${ctx.phase}: ${inputId} 已产生新的真实绑定`, scope_revision_input: proposal }];
}
const digest = (file: string): string => crypto.createHash('sha256').update(fs.readFileSync(file)).digest('hex');
export function checkTypedConstructionContent(ctx: CheckContext): CheckResult[] {
  const contracts = ctx.featureSpec.contracts;
  const issues: string[] = [];
  const content = inspectTypedConstructionContent(contracts);
  const consumerError = content.find(issue => issue.consumerError)?.consumerError;
  if (consumerError) throw new TypeError(consumerError); // 保留原消费异常与归因；蓝图只读诊断仍可 WARN。
  issues.push(...content.map(issue => issue.message));
  return [{ id: 'construction_content_complete', description: '施工类型、签名与用例引用完整', category: 'structure', severity: 'BLOCKER', status: issues.length ? 'FAIL' : 'PASS', details: issues.join('; ') || '施工内容完整' }, ...checkAcceptanceLinkedUseCases(ctx), ...(ctx.featureSpec.useCases ? checkUseCaseSpecSchema(ctx) : [])];
}
function canonical(value: unknown): string {
  const sort = (v: unknown): unknown => Array.isArray(v) ? v.map(sort) : v && typeof v === 'object' ? Object.fromEntries(Object.entries(v).sort(([a], [b]) => a.localeCompare(b)).map(([k, x]) => [k, sort(x)])) : v;
  return JSON.stringify(sort(value));
}
export function projectionContentEqual(left: unknown, right: unknown): boolean { return canonical(left) === canonical(right); }

export const BLUEPRINT_PROJECTION_FILES: Readonly<Record<string, string>> = { 'acceptance@1': 'acceptance.yaml', 'contracts@1': 'contracts.yaml', 'use-cases@1': 'use-cases.yaml' };

/** 投影合并与 A1 对齐共用的记录身份（plan c4e7a9b2 §3.1）：`[module, file, holder, id ?? name ?? class ?? data]`。 */
export function projectionRowIdentity(row: unknown): string | undefined {
  const record = asRecord(row);
  const id = record?.id ?? record?.name ?? record?.class ?? record?.data;
  return id === undefined ? undefined : canonical([record?.module, record?.file, record?.holder, id]);
}

export interface BlueprintContentTarget { ref: ComponentBlueprintRef; target: BlueprintRecord }
export interface BlueprintContentLocation { ref: Pick<ComponentBlueprintRef, 'blueprint_id' | 'target'>; target: BlueprintRecord }
export class BlueprintContentError extends Error {
  constructor(public readonly code: string, message: string, public readonly locations: DesignAuthorityLocation[] = []) { super(message); }
}

function methodContentError(issue: BlueprintMethodIssue): never {
  throw new BlueprintContentError('authority_content_conflict', issue.message, issue.locations);
}

/** Prove only defects that cannot be resolved by selecting a different CU projection. */
export function blueprintDeclaredAcceptanceIssues(projectRoot: string, feature: string, blueprint: BlueprintRecord): BlueprintIssue[] {
  let targets: Map<string, BlueprintRecord>;
  try { targets = stableAddressIndex(blueprint); }
  catch { return []; } // The canonical validator owns ambiguous design identities.
  const criteria: BlueprintRecord[] = [];
  const boundaries: BlueprintRecord[] = [];
  const cases: BlueprintRecord[] = [];
  const chains = new Map<string, unknown>();
  const ambiguousChains = new Set<string>();
  const descriptions = new Set<string>();
  const unbound = new Map<string, { row: BlueprintRecord; addresses: string[] }>();
  for (const [address, target] of targets) {
    const acceptance = asRecord(target.acceptance);
    const localCriteria = asRecords(acceptance?.criteria);
    const localBoundaries = asRecords(acceptance?.boundaries);
    for (const row of [...localCriteria, ...localBoundaries]) {
      if (typeof row.id !== 'string' || typeof row.ut_layer !== 'string') continue;
      const conflict = acceptanceUnitDeviceFocusConflict(row.id, row.ut_layer, row.device_focus);
      if (conflict) descriptions.add(`${address}: ${conflict}`);
    }
    for (const row of localCriteria) {
      if (typeof row.id !== 'string' || typeof row.ut_layer !== 'string' || row.checkpoint === undefined
        || row.requirement_ref !== undefined || !isP0DeviceInteractive(row as unknown as AcceptanceCriterion)) continue;
      const key = canonical(row);
      const occurrences = unbound.get(key) ?? { row, addresses: [] };
      occurrences.addresses.push(address);
      unbound.set(key, occurrences);
    }
    criteria.push(...localCriteria);
    boundaries.push(...localBoundaries);
    cases.push(...asRecords(asRecord(target.use_cases)?.use_cases));
    for (const [id, flow] of Object.entries(asRecord(acceptance?.flows) ?? {})) {
      if (chains.has(id) && canonical(chains.get(id)) !== canonical(flow)) ambiguousChains.add(id);
      else chains.set(id, flow);
    }
  }
  const traced = requirementTraceability(blueprint);
  const inputs = currentScopeItems(blueprint);
  for (const { row, addresses } of unbound.values()) {
    // Exact mirrors may be selected together. Only the actual CU projection can choose the source for that selection.
    const derivable = addresses.some(address => {
      try { return !!deriveAcceptanceRequirementRef(projectRoot, row, new Set([address]), traced, inputs); }
      catch { return false; }
    });
    if (!derivable) descriptions.add(`${addresses.join('、')}: ${row.id} 缺可派生的 requirement_ref{source_path,snippet}`);
  }
  const useCases = new Map<string, { branches: Array<{ id: string }> }>();
  for (const row of cases) if (typeof row.id === 'string') {
    const flow = useCases.get(row.id) ?? { branches: [] };
    flow.branches.push(...asRecords(row.branches).flatMap(branch => typeof branch.id === 'string' ? [{ id: branch.id }] : []));
    useCases.set(row.id, flow);
  }
  for (const row of [...criteria, ...boundaries]) {
    if (!useCases.size || typeof row.id !== 'string' || typeof row.ut_layer !== 'string' || typeof row.linked_flow !== 'string') continue;
    const failure = acceptanceLinkedUseCaseFailure({ id: row.id, ut_layer: row.ut_layer, linked_flow: row.linked_flow,
      linked_branch: typeof row.linked_branch === 'string' ? row.linked_branch : undefined }, id => useCases.get(id));
    if (failure) descriptions.add(failure);
  }
  const p0 = evaluateAcceptanceFlowStructure(projectRoot, {
    criteria: [...new Map(criteria.filter(row => typeof row.id === 'string' && typeof row.ut_layer === 'string')
      .map(row => [canonical(row), row])).values()],
    flows: Object.fromEntries([...chains].filter(([id]) => !ambiguousChains.has(id))),
  }, 'blueprint');
  for (const check of p0) if (check.status === 'FAIL' && check.details) descriptions.add(check.details);
  return [...descriptions].map(detail => issue('blueprint_content_incomplete', '$.design_views', detail));
}

function deriveAcceptanceRequirementRef(projectRoot: string, row: BlueprintRecord, addressed: ReadonlySet<string>,
  traced: ReturnType<typeof requirementTraceability>, inputs: ReturnType<typeof currentScopeItems>): AcceptanceCriterion['requirement_ref'] {
  const ids = new Set(traced.filter(trace => trace.blueprint_refs.some(ref => addressed.has(ref))).map(trace => trace.item_id));
  const sources = [...new Set(inputs.filter(item => item.kind === 'requirement' && ids.has(item.item_id)).map(item => item.source_ref))];
  if (sources.length !== 1) return;
  const [source] = sources;
  const [file] = source.split('#', 1);
  const known = resolveCurrentScopeSource(projectRoot, source);
  const description = typeof row.description === 'string' ? row.description.trim().replace(/\r\n/g, '\n') : '';
  if (checkRequirementQuote(description, known.bytes.toString('utf8')) === 'ok') return { source_path: file, snippet: description };
}

function projectAcceptanceStructure(projectRoot: string, blueprint: BlueprintRecord, selected: readonly BlueprintContentLocation[],
  acceptance: BlueprintRecord, depend: (file: string) => void): void {
  const criteria = asRecords(acceptance.criteria);
  const traced = requirementTraceability(blueprint);
  const inputs = currentScopeItems(blueprint);
  for (const row of criteria) {
    if (typeof row.id !== 'string' || typeof row.ut_layer !== 'string' || !isP0DeviceInteractive(row as unknown as AcceptanceCriterion)) continue;
    if (row.requirement_ref === undefined) {
      const addressed = new Set(selected.filter(({ target }) => asRecords(asRecord(target.acceptance)?.criteria).some(ac => ac.id === row.id))
        .map(({ ref }) => blueprintRefAddress(ref)));
      const ref = deriveAcceptanceRequirementRef(projectRoot, row, addressed, traced, inputs);
      if (ref) row.requirement_ref = ref;
    }
    const file = asRecord(row.requirement_ref)?.source_path;
    if (typeof file === 'string' && isInsideProjectRoot(projectRoot, path.resolve(projectRoot, file))) depend(path.resolve(projectRoot, file));
  }
  const flows = acceptance.flows === undefined && projectAcceptanceFlows(criteria.filter(row => typeof row.id === 'string' && typeof row.ut_layer === 'string') as unknown as AcceptanceCriterion[]);
  if (flows && Object.keys(flows).length) acceptance.flows = flows;
}

/** 同一目标被引用即整体继承；数组按原行身份合并，对象只接受完整相等。无 IO/门禁/授权裁决。 */
export function mergeBlueprintTargetContent(selected: readonly BlueprintContentLocation[], field: 'acceptance' | 'contracts' | 'use_cases', onError?: (error: unknown) => void): BlueprintRecord | undefined {
  const parts = selected.filter(({ target }) => target[field] !== undefined);
  if (!parts.length) return undefined;
  const locate = (part: BlueprintContentLocation, at: string = field): DesignAuthorityLocation => ({ blueprint_id: part.ref.blueprint_id, target: part.ref.target, field: at });
  const conflictLocations = (key: string, rowId?: string): DesignAuthorityLocation[] => parts.flatMap(part => {
    const record = asRecord(part.target[field]);
    if (!record || !Object.prototype.hasOwnProperty.call(record, key) || !hasAuthoritativeBlueprintSource(part.target)) return [];
    const value = record[key];
    if (rowId && (!Array.isArray(value) || !value.some(row => projectionRowIdentity(row) === rowId))) return [];
    return [locate(part, `${field}.${key}`)];
  });
  const result: BlueprintRecord = {};
  let failed = false;
  const reject = (error: BlueprintContentError): void => {
    if (!onError) throw error;
    failed = true; onError(error);
  };
  for (const part of parts) {
    if (!hasAuthoritativeBlueprintSource(part.target)) {
      reject(new BlueprintContentError('authority_target_provenance_missing', `component-design: ${part.ref.target.id} 缺获准来源`, [locate(part)]));
      continue;
    }
    const record = asRecord(part.target[field]);
    if (!record) {
      const prose = typeof part.target[field] === 'string' && !!(part.target[field] as string).trim();
      reject(new BlueprintContentError(prose ? 'authority_content_not_machine_structure' : 'authority_content_missing', `${field} 必须是机器结构；文本需交责任 Skill 澄清`, [locate(part)]));
      continue;
    }
    for (const [key, value] of Object.entries(record)) {
      if (field === 'contracts' && key === 'change_unit') continue;
      if (!(key in result)) result[key] = structuredClone(value);
      else if (Array.isArray(result[key]) && Array.isArray(value)) {
        const rows = result[key] as unknown[];
        for (const item of value) {
          if (rows.some(old => canonical(old) === canonical(item))) continue;
          const id = projectionRowIdentity(item);
          if (id && rows.some(old => projectionRowIdentity(old) === id)) {
            reject(new BlueprintContentError('authority_content_conflict', `component-design/外部 owner: ${field}.${key} 同一标识 ${id} 内容冲突`, conflictLocations(key, id)));
            continue;
          }
          rows.push(structuredClone(item));
        }
      } else if (canonical(result[key]) !== canonical(value)) reject(new BlueprintContentError('authority_content_conflict', `component-design/外部 owner: ${field}.${key} 存在冲突`, conflictLocations(key)));
    }
  }
  return failed ? undefined : result;
}

/** Request designs share typed content with CU projection, without inventing a CU or canonical identity. */
export function selectBlueprintRequestContent(blueprint: BlueprintRecord, onError?: (error: unknown) => void): { selected: BlueprintContentLocation[]; acceptance?: BlueprintRecord; contracts?: BlueprintRecord; useCases?: BlueprintRecord } {
  const attempt = <T>(read: () => T): T | undefined => {
    try { return read(); } catch (error) { if (!onError) throw error; onError(error); return undefined; }
  };
  const methods = attempt(() => blueprintMethodProjection(blueprint));
  // Typed content sits on the design target that owns it (acceptance on scenario/logical nodes or runtime flows, contracts on development nodes); a request without CUs reads every such target.
  const selected: BlueprintContentLocation[] = asRecords(blueprint.design_views).flatMap(view => [
    ...asRecords(view.nodes).map(row => ({ kind: 'node' as const, id: getId(row, 'node_id'), row })),
    ...asRecords(view.runtime_data_flows).map(row => ({ kind: 'flow' as const, id: getId(row, 'flow_id'), row })),
  ].filter(({ row }) => row.acceptance !== undefined || row.contracts !== undefined || row.use_cases !== undefined)
    .map(({ kind, id, row }) => {
      const ref = { blueprint_id: String(blueprint.blueprint_id ?? ''), target: { kind, view_id: String(view.view_id ?? ''), id: String(id ?? '') } };
      const target = structuredClone(row);
      methods?.expand(target, blueprintRefAddress(ref), issue => { attempt(() => methodContentError(issue)); });
      return { ref, target };
    }));
  return { selected, acceptance: mergeBlueprintTargetContent(selected, 'acceptance', onError), contracts: mergeBlueprintTargetContent(selected, 'contracts', onError), useCases: mergeBlueprintTargetContent(selected, 'use_cases', onError) };
}

/** Request subject consumes the same typed design; only the canonical CU branch needs design_refs. */
export function deriveRequestBlueprintSkillInput(projectRoot: string, request: import('./capability-resolution-entry-input').PreparedRequest,
  frameworkRoot: string, kind: BlueprintProjectionKind): BlueprintSkillProjection {
  const dependencies: ResolutionDependency[] = [];
  if (!request.blueprint || !request.origin_request) return { state: 'absent', dependencies, detail: 'request has no original blueprint-bound design input' };
  try {
    const { prepareDesignRequest } = require('./automatic-request') as typeof import('./automatic-request');
    const source = prepareDesignRequest({ projectRoot, frameworkRoot, blueprintId: request.blueprint.ref.blueprint_id,
      requestFile: path.relative(projectRoot, request.origin_request), readonly: true });
    // A managed tool or the author's own check reads only its acceptance, contracts and identity, as its preparation did
    // (plan 0dad87e7 §3.2b); design problems unrelated to them do not decide whether it runs. Either may come from a Goal
    // started without a native session, which has no intake.
    const narrow = !!request.managed_tool || !!request.author_check;
    if (!source.intake && !narrow || source.originGap) throw new Error(`request design source unverified: ${source.originGap ?? 'native intake missing'}`);
    const resolved = narrow
      ? resolveComponentBlueprintRefFromLoaded(loadCanonicalBlueprint(projectRoot, request.blueprint.ref.blueprint_id), request.blueprint.ref)
      : resolveComponentBlueprintRef(projectRoot, request.blueprint.ref, undefined,
        { requestIntake: source.intake, requestSourceItems: source.currentScopeItems });
    for (const file of [resolved.canonicalPath, ...blueprintSourceRefFiles(projectRoot, resolved.blueprint)]) dependencies.push({ path: file, exists: fs.existsSync(file), sha256: fs.existsSync(file) ? digest(file) : null, role: 'artifact' });
    const feature = request.managed_tool?.changeUnitFeature;
    const unit = feature ? parseChangeUnitFeatureId(feature) : undefined;
    const onError = narrow ? toolReadError : undefined;
    const selected = unit ? selectBlueprintSkillContent(resolved.blueprint,
      asChangeUnitArtifact(loadCanonicalChangeUnit(projectRoot, unit.blueprintId, unit.changeUnitId).changeUnit), onError)
      : selectBlueprintRequestContent(resolved.blueprint, onError);
    const acceptance = selected.acceptance && structuredClone(selected.acceptance);
    if (acceptance) {
      const criteria = asRecords(acceptance.criteria);
      if (request.phase !== 'review' && request.blueprint.acceptance_ids.some(id => !criteria.some(item => item.id === id))) throw new Error('request references acceptance IDs absent from the current blueprint');
      acceptance.criteria = criteria.filter(item => request.blueprint!.acceptance_ids.includes(String(item.id)));
      projectAcceptanceStructure(projectRoot, resolved.blueprint, selected.selected, acceptance, file => {
        if (!dependencies.some(dep => dep.path === file)) dependencies.push({ path: file, exists: fs.existsSync(file), sha256: fs.existsSync(file) ? digest(file) : null, role: 'artifact' });
      });
    }
    const contracts = selected.contracts && structuredClone(selected.contracts);
    const artifacts = { ...(acceptance ? { 'acceptance@1': acceptance } : {}), ...(contracts ? { 'contracts@1': contracts } : {}), ...(selected.useCases ? { 'use-cases@1': selected.useCases } : {}) };
    const raw = kind === 'acceptance' ? acceptance : contracts;
    if (!raw) return { state: 'absent', dependencies, detail: `request blueprint has no typed ${kind}` };
    const parsed = resolveArtifactContent(`${kind}@1`, raw, { frameworkRoot });
    if (parsed.issues.length) throw new Error(parsed.issues.map(issue => `${issue.path}: ${issue.message}`).join('；'));
    return { state: 'resolved', dependencies, value: parsed.value as AcceptanceSpec | ContractsSpec, artifacts };
  } catch (error) { return { state: 'invalid', dependencies, detail: String(error) }; }
}

/** 原投影与人读文档唯一的目标选取/合并内核；完整身份与语义检查仍在 derive 中。 */
export function selectBlueprintSkillContent(blueprint: BlueprintRecord, cu: ChangeUnitArtifact, onError?: (error: unknown) => void): { selected: BlueprintContentTarget[]; acceptance?: BlueprintRecord; contracts?: BlueprintRecord; useCases?: BlueprintRecord } {
  const attempt = <T>(read: () => T): T | undefined => {
    try { return read(); } catch (error) { if (!onError) throw error; onError(error); return undefined; }
  };
  const methods = attempt(() => blueprintMethodProjection(blueprint));
  const selected = cu.design_refs.flatMap(ref => {
    const target = attempt(() => structuredClone(resolveBlueprintTarget(blueprint, ref.target)));
    if (!target) return [];
    methods?.expand(target, blueprintRefAddress(ref), issue => { attempt(() => methodContentError(issue)); });
    return [{ ref, target }];
  });
  const flows = selected.filter(({ ref }) => ref.target.kind === 'flow');
  for (const part of selected) for (const state of asRecords(asRecord(part.target.contracts)?.state_management)) {
    const matching = state.design_ref === undefined
      ? part.ref.target.kind === 'flow' ? [part] : flows.filter(({ target }) => asRecord(target.state_owner)?.ref === state.owner_ref)
      : flows.filter(({ ref }) => typeof state.design_ref === 'string'
        ? state.design_ref === `flow:${ref.target.id}` || state.design_ref === `view:${ref.target.view_id}/flow:${ref.target.id}`
        : canonical(state.design_ref) === canonical(ref));
    // An explicit cross-flow or stale identity is never replaced by a convenient owner match.
    if (matching.length !== 1) continue;
    if (part.ref.target.kind === 'flow' && matching[0].ref !== part.ref) {
      attempt(() => { throw new BlueprintContentError('authority_content_conflict', `${part.ref.target.id}: state_management.design_ref 跨 flow 指向 ${matching[0].ref.target.id}`,
        [{ blueprint_id: part.ref.blueprint_id, target: part.ref.target, field: 'contracts.state_management.design_ref' }]); });
      continue;
    }
    const { ref, target: flow } = matching[0];
    attempt(() => {
      const location = (field: string): DesignAuthorityLocation[] => [{ blueprint_id: part.ref.blueprint_id, target: part.ref.target, field: `contracts.state_management.${field}` }];
      const fill = (row: BlueprintRecord, key: string, value: unknown, field = key): void => {
        if (value === undefined) return;
        if (row[key] === undefined) row[key] = structuredClone(value);
        else if (canonical(row[key]) !== canonical(value)) throw new BlueprintContentError('authority_content_conflict', `${ref.target.id}: ${field} 期望=${JSON.stringify(value)} 实际=${JSON.stringify(row[key])}`, location(field));
      };
      state.design_ref = structuredClone(ref);
      const declaredFlow = methods?.index.get(blueprintRefAddress(ref));
      if (state.ordered_steps === undefined && asStrings(declaredFlow?.ordered_steps).some(isBlueprintMethodRef)) {
        state.ordered_steps = structuredClone(flow.ordered_steps);
      }
      fill(state, 'owner_ref', asRecord(flow.state_owner)?.ref);
      const contracts = [...new Set([...asStrings(flow.logical_contract_refs), ...asStrings(flow.external_contract_refs)])];
      if (state.contract_refs !== undefined && canonical([...asStrings(state.contract_refs)].sort()) === canonical([...contracts].sort())) state.contract_refs = contracts;
      else if (contracts.length) fill(state, 'contract_refs', contracts);
      for (const [field, id, keys] of [
        ['mutations', 'mutation_id', ['mutation_id', 'kind', 'publication_ref', 'recovery_ref']],
        ['publications', 'publication_id', ['publication_id']],
        ['subscriptions', 'subscription_id', ['subscription_id', 'consumer_ref', 'publication_ref', 'replay_or_snapshot', 'cleanup']],
        ['consumers', 'consumer_id', ['consumer_id', 'initial_load_ref', 'update_ref']],
      ] as const) {
        const source = asRecords(flow[field]).map(row => {
          const result = Object.fromEntries(keys.filter(key => row[key] !== undefined).map(key => [key, row[key]]));
          if (field === 'subscriptions' && result.publication_ref === undefined) {
            const consumers = asRecords(flow.consumers).filter(consumer => `consumer:${String(consumer.consumer_id)}` === row.consumer_ref);
            const publication = consumers.length === 1 ? consumers[0].update_ref : undefined;
            if (typeof publication === 'string' && asRecords(flow.publications).filter(item => `publication:${String(item.publication_id)}` === publication).length === 1) result.publication_ref = publication;
          }
          return result;
        });
        if (!source.length) continue;
        if (state[field] === undefined) state[field] = structuredClone(source);
        else for (const expected of source) {
          const rows = asRecords(state[field]).filter(row => row[id] === expected[id]);
          if (rows.length !== 1) continue; // Original stable-ID checks retain missing/duplicate/unknown authored rows.
          for (const [key, value] of Object.entries(expected)) {
            // Existing lifecycle choices can be more specific than the flow's description.
            if (['replay_or_snapshot', 'cleanup'].includes(key) && rows[0][key] !== undefined) continue;
            fill(rows[0], key, value, `${field}.${String(expected[id])}.${key}`);
          }
        }
      }
    });
  }
  const contracts = attempt(() => mergeBlueprintTargetContent(selected, 'contracts', onError));
  return { selected, acceptance: attempt(() => mergeBlueprintTargetContent(selected, 'acceptance', onError)), contracts,
    useCases: attempt(() => mergeBlueprintTargetContent(selected, 'use_cases', onError)) };
}

/**
 * 蓝图任意深度的 `source_ref`（需求的 current-scope 来源、契约与事实的 provenance、选型证据……）指向的项目内现存文件
 *（绝对路径，按出现顺序去重）。投影的依赖记录与无人值守修复的保护集合共用这一份解析。
 */
export function blueprintSourceRefFiles(projectRoot: string, blueprint: unknown, includeMissing = false, includeRef?: (ref: string) => boolean): string[] {
  const files = new Set<string>();
  for (const { ref, field } of blueprintSourceReferences(blueprint, projectRoot)) {
    if (includeRef && !includeRef(ref) || isOwnBlueprintSource(ref, asRecord(blueprint) ?? {}, projectRoot)) continue;
    const locator = blueprintEvidencePath(ref);
    if (!locator || path.win32.isAbsolute(locator) && !path.isAbsolute(locator)) continue;
    const file = path.resolve(projectRoot, locator);
    if (!isInsideProjectRoot(projectRoot, file) || path.resolve(projectRoot) === file || files.has(file)) continue;
    const actual = existingProjectPathSpelling(projectRoot, file);
    if (!actual && (!includeMissing || !isDeclaredBlueprintFile(locator, field))) continue;
    try {
      const safe = realProjectPath(projectRoot, path.relative(projectRoot, actual ?? file), 'blueprint source');
      if (includeMissing || actual && fs.statSync(safe).isFile()) files.add(actual ?? file);
    } catch { /* Keep out-of-project links outside the design read boundary. */ }
  }
  return [...files];
}

/**
 * Copy only explicit machine content selected by the canonical CU; never infer from refs/touches.
 * 投影只读取 canonical CU/design 来源；阶段产物由责任阶段的对齐门与 materialize writer 检查，
 * 不拿待比较的 use-cases.yaml 反向判定设计权威是否有效。
 */
export function deriveBlueprintSkillInput(projectRoot: string, feature: string, frameworkRoot: string, kind: BlueprintProjectionKind, authorityReaders?: IdentityNeutralDigestReaders,
  candidateArchitecture?: ArchitectureDsl | null, authoredMapping?: ChangeUnitConstructionMapping, candidateBinding = false): BlueprintSkillProjection {
  const dependencies: ResolutionDependency[] = [];
  const depend = (file: string): void => {
    if (dependencies.some(dep => dep.path === file)) return;
    const actual = existingProjectPathSpelling(projectRoot, file);
    if (actual && path.relative(projectRoot, actual) !== path.relative(projectRoot, file)) {
      throw new BlueprintContentError('authority_projection_shape_invalid', `已有文件大小写不一致：${path.relative(projectRoot, file)}；实际路径：${path.relative(projectRoot, actual)}`);
    }
    const exists = fs.existsSync(file);
    dependencies.push({ path: file, exists, sha256: exists ? digest(file) : null, role: 'artifact' });
  };
  if (!feature.startsWith('cu-')) return { state: 'absent', dependencies, detail: 'blueprint projection requires canonical CU context' };
  let reason: DesignAuthorityInvalidReason = 'other';
  const codes: string[] = [];
  const messages: string[] = [];
  const locations: DesignAuthorityLocation[] = [];
  const failures: NonNullable<BlueprintSkillProjection['failures']> = [];
  const fail = (failed: string | string[], message: string, at: DesignAuthorityLocation[] = [], candidateOwned = false): void => {
    const failure = { codes: [failed].flat(), detail: message, locations: at, ...(candidateOwned ? { candidateOwned } : {}) };
    for (const code of failure.codes) if (!codes.includes(code)) codes.push(code);
    if (!messages.includes(message)) messages.push(message);
    if (!failures.some(old => canonical(old) === canonical(failure))) failures.push(failure);
    for (const location of at) if (!locations.some(old => canonical(old) === canonical(location))) locations.push(location);
  };
  const recordError = (error: unknown): void => {
    if (error instanceof ArtifactSchemaError) throw error;
    const thrown = (error as { code?: unknown }).code;
    fail(typeof thrown === 'string' ? thrown : [], String(error), error instanceof BlueprintContentError ? error.locations : []);
  };
  const attempt = <T>(read: () => T): T | undefined => {
    try { return read(); } catch (error) { recordError(error); return undefined; }
  };
  const invalid = (): BlueprintSkillProjection => ({ state: 'invalid', dependencies, detail: messages.join('\n'), reason, codes, failures,
    ...(locations.length ? { locations } : {}) });
  const sources = new Map<string, ReturnType<typeof loadCanonicalBlueprint>>();
  const checkedSources = new Set<string>();
  const readSource = (root: string, ref: unknown) => {
    const identity = validateComponentBlueprintRefShape(ref);
    const key = componentBlueprintPath(root, identity.blueprint_id);
    depend(key);
    let source = sources.get(key);
    if (!source) { source = loadCanonicalBlueprint(root, identity.blueprint_id); sources.set(key, source); }
    return { key, source, identity: candidateBinding ? identity : currentComponentBlueprintRef(source, identity) };
  };
  const resolveRef: typeof resolveComponentBlueprintRef = (root, ref) => {
    if (candidateBinding && authorityReaders?.blueprint) {
      const identity = validateComponentBlueprintRefShape(ref);
      depend(componentBlueprintPath(root, identity.blueprint_id));
      return authorityReaders.blueprint(root, identity);
    }
    const { key, source, identity } = readSource(root, ref);
    if (authorityReaders?.blueprint) return authorityReaders.blueprint(root, identity);
    if (checkedSources.has(key)) return resolveComponentBlueprintRefFromLoaded(source, identity);
    try {
      const resolved = resolveComponentBlueprintRef(root, identity, source);
      checkedSources.add(key);
      return resolved;
    }
    catch (error) {
      if ((error as { code?: string }).code !== 'component_blueprint_invalid') throw error;
      recordError(error);
      checkedSources.add(key);
      // Invalid admission cannot authorize a write, but exact identity still permits independent diagnostics.
      return resolveComponentBlueprintRefFromLoaded(source, identity);
    }
  };
  try {
    const identity = parseChangeUnitFeatureId(feature);
    depend(changeUnitPath(projectRoot, identity.blueprintId, identity.changeUnitId));
    const loaded = (authorityReaders?.loadChangeUnit ?? loadCanonicalChangeUnit)(projectRoot, identity.blueprintId, identity.changeUnitId);
    depend(loaded.canonicalPath);
    const currentUnit = candidateBinding ? loaded.changeUnit : structuredClone(loaded.changeUnit);
    if (!candidateBinding) {
      const { blueprintIdentityPointers } = require('./change-unit-blueprint-identity') as typeof import('./change-unit-blueprint-identity');
      for (const pointer of blueprintIdentityPointers(currentUnit)) if (pointer) Object.assign(pointer, readSource(projectRoot, pointer).identity);
    }
    const cu = asChangeUnitArtifact(currentUnit);
    const cuIssues = (authorityReaders?.changeUnitIssues ? authorityReaders.changeUnitIssues(projectRoot, { ...loaded, changeUnit: currentUnit }) : validateChangeUnit(currentUnit, { projectRoot, canonicalPath: loaded.canonicalPath, resolveBlueprintRef: resolveRef })).filter(issue => issue.severity === 'BLOCKER');
    if (cuIssues.length) {
      if (cuIssues.every(issue => issue.id === BLUEPRINT_REF_STALE_ISSUE)) reason = 'blueprint_ref_stale';
      fail(cuIssues.map(issue => issue.id), 'component-design: ' + cuIssues.map(issue => issue.message).join('; '));
    }
    const parent = resolveRef(projectRoot, cu.component_blueprint_ref);
    depend(parent.canonicalPath);
    for (const file of blueprintSourceRefFiles(projectRoot, parent.blueprint)) depend(file);
    const design = validateChangeUnitDesign(projectRoot, currentUnit, { resolveBlueprintRef: resolveRef });
    for (const issue of design.issues) fail(issue.id, `component-design: ${issue.message}`, issue.authority ? [issue.authority] : []);
    const usableRefs = cu.design_refs.filter(ref => attempt(() => { depend(resolveRef(projectRoot, ref).canonicalPath); return true; }));
    const bundle = selectBlueprintSkillContent(parent.blueprint, { ...cu, design_refs: usableRefs }, recordError);
    const selected = bundle.selected;
    if (bundle.contracts) {
      const mapping = attempt(() => constructionMapping(cu, loaded.artifactSha256, selected, authoredMapping));
      if (mapping) bundle.contracts.change_unit = mapping;
    }
    const source = `derive.blueprint-${kind}:${loaded.artifactSha256}:${cu.component_blueprint_ref.artifact_sha256}`;
    const acceptance = bundle.acceptance;
    const componentProjection = kind === 'contracts' && bundle.contracts
      ? attempt(() => resolveComponentSelectionProjection(projectRoot, bundle.contracts as unknown as ContractsSpec, cu, resolveRef)) : undefined;
    const construction = componentProjection?.contracts as unknown as BlueprintRecord | undefined;
    const useCases = bundle.useCases;
    for (const [field, value] of [['acceptance', acceptance], ['contracts', bundle.contracts], ['use_cases', useCases]] as const) {
      if (!value && selected.some(({ target }) => target[field] !== undefined)) fail([], `因 ${field} 来源内容不能确定合并，未能检查依赖该内容的投影；其余独立检查继续，不能签为通过。`);
    }
    const raw = kind === 'acceptance' ? acceptance : construction;
    const absent: BlueprintSkillProjection = { state: 'absent', dependencies, detail: `${kind === 'acceptance' ? 'spec' : 'plan'}: 缺精确 ${kind} 内容，design_refs/verification_refs 不等价于设计` };
    if (!acceptance && !construction && !useCases) return messages.length ? invalid() : absent;
    if (raw) { raw.feature = feature; raw.source = source; }
    if (acceptance) {
      acceptance.feature = feature;
      acceptance.source = `derive.blueprint-acceptance:${loaded.artifactSha256}:${cu.component_blueprint_ref.artifact_sha256}`;
      attempt(() => projectAcceptanceStructure(projectRoot, parent.blueprint, selected, acceptance, depend));
    }
    if (useCases) { useCases.feature = feature; useCases.source = `derive.blueprint-contracts:${loaded.artifactSha256}:${cu.component_blueprint_ref.artifact_sha256}`; }
    const artifacts: Record<string, unknown> = { ...(acceptance ? { 'acceptance@1': acceptance } : {}), ...(construction ? { 'contracts@1': construction } : {}), ...(useCases ? { 'use-cases@1': useCases } : {}) };
    const parsed = new SpecLoader(projectRoot, undefined, undefined, frameworkRoot).loadFeatureSpec(feature, {
      context: { schema_version: '1.1', subject: { feature }, obligations: {}, required_outputs: [] }, phase: 'plan', values: {}, artifacts,
    }, contracts => attempt(() => resolveCuConstructionModules(projectRoot, frameworkRoot, contracts, cu, resolveRef, depend, candidateArchitecture)));
    for (const issue of parsed.shape_issues ?? []) {
      fail('authority_projection_shape_invalid', issue, [], !!authoredMapping && issue.includes('$.change_unit'));
    }
    const projectionContext = { projectRoot, frameworkRoot, feature, featureSpec: parsed, phaseRule: {} } as CheckContext;
    if (parsed.useCases && !construction) {
      const failures = attempt(() => checkUseCaseSpecSchema(projectionContext).filter(check => check.status === 'FAIL')) ?? [];
      if (failures.length) fail('authority_construction_content_incomplete', 'plan: ' + failures.map(check => check.details).join('; '));
    }
    if (parsed.acceptance) {
      const ctx = projectionContext;
      const content = attempt(() => checkAcceptanceContent(ctx)) ?? [];
      if (content.some(check => check.status === 'FAIL')) fail('authority_acceptance_content_invalid', 'spec: ' + content.map(check => check.details).join('; '));
      const covered = new Set([...parsed.acceptance.criteria, ...(parsed.acceptance.boundaries ?? [])].map(item => item.id.toUpperCase()));
      const unmapped = cu.target_predicates.filter(predicate => !predicate.verification_refs.flatMap(extractAcceptanceIdRefs).length);
      if (unmapped.length) fail('authority_predicate_acceptance_unmapped', 'spec: CU predicate 缺明确验收 ID 映射：' + unmapped.map(predicate => predicate.predicate_id).join(', '));
      const missing = cu.target_predicates.map(predicate => predicate.verification_refs.flatMap(extractAcceptanceIdRefs))
        .filter(refs => refs.length && !refs.some(id => covered.has(id))).flat();
      if (missing.length) fail('authority_acceptance_content_invalid', 'spec: 蓝图缺少 CU 已引用的验收 ID：' + [...new Set(missing)].join(', '), [], true);
      const failures = [
        ...(attempt(() => checkAcceptanceUtLayerComplete(ctx, (_c, _s, id) => id)) ?? []),
        ...(attempt(() => checkAcceptanceDeviceFocusPresent(ctx, (_c, _s, id) => id)) ?? []),
        ...(attempt(() => checkAcceptanceLinkedUseCases(ctx)) ?? []),
        ...(attempt(() => evaluateAcceptanceFlowStructure(projectRoot, parsed.acceptance!, 'declared')) ?? []),
      ].filter(check => check.status === 'FAIL');
      if (failures.length) fail('authority_acceptance_content_invalid', 'spec: ' + failures.map(check => check.details).join('; '));
    }
    if (construction) {
      const contracts = parsed.contracts!;
      if (contracts.change_unit) {
        const mappingIssues = changeUnitMappingIssues(projectRoot, contracts.change_unit as unknown as BlueprintRecord, cu, 'plan');
        if (mappingIssues.length) fail(mappingIssues.map(issue => issue.id), 'plan/component-design: ' + mappingIssues.map(issue => issue.message).join('; '));
      }
      for (const finding of componentProjection?.findings ?? []) {
        const blueprintOwned = finding.route === 'reconcile_blueprint';
        const locations: DesignAuthorityLocation[] = [];
        const node = /^view:development\/node:(.+)$/.exec(finding.targetAddress ?? '');
        if (blueprintOwned && node) locations.push({ blueprint_id: cu.blueprint_id,
          target: { kind: 'node', view_id: 'development', id: node[1] }, field: 'contracts.components' });
        if (blueprintOwned && finding.decision) locations.push({ blueprint_id: cu.blueprint_id, target: finding.decision, field: 'target_ref' });
        fail(blueprintOwned ? 'change_unit_blueprint_reconciliation_required' : 'change_unit_design_mapping_incomplete',
          finding.message, locations, !blueprintOwned);
      }
      const contentIssues = attempt(() => checkTypedConstructionContent(projectionContext).filter(check => check.status === 'FAIL')) ?? [];
      if (contentIssues.length) fail('authority_construction_content_incomplete', 'plan: ' + contentIssues.map(check => check.details).join('; '));

      const closure = resolveContractFileReferences(projectRoot, contracts);
      for (const file of [...closure.planned_files, ...closure.references.map(ref => ref.path)]) {
        const actual = existingProjectPathSpelling(projectRoot, file);
        if (actual && path.relative(projectRoot, actual).replace(/\\/g, '/') !== file) {
          fail('authority_projection_shape_invalid', `已有文件大小写不一致：${file}；实际路径：${path.relative(projectRoot, actual).replace(/\\/g, '/')}`,
            selected.map(item => ({ blueprint_id: item.ref.blueprint_id, target: item.ref.target, field: 'contracts.files' })));
        }
      }
      if (closure.invalid_paths.length) fail('authority_contract_write_set_open', 'plan: 非法文件引用：' + closure.invalid_paths.map(issue => issue.message).join('; '));
      const projection = validateChangeUnitFeatureProjection(projectRoot, feature, contracts, parsed.acceptance, !!parsed.useCases, 'plan', [],
        { changeUnitOverride: cu, designOnly: true, resolveBlueprintRef: resolveRef, architecture: candidateArchitecture });
      if (projection.issues.length) fail(projection.issues.flatMap(i => i.codes ?? [i.id]), 'plan/component-design: ' + projection.issues.map(i => i.message).join('; '));
    }
    if (messages.length) return invalid();
    const normalized = { ...(parsed.acceptance ? { 'acceptance@1': parsed.acceptance } : {}), ...(parsed.contracts ? { 'contracts@1': parsed.contracts } : {}), ...(parsed.useCases ? { 'use-cases@1': parsed.useCases } : {}) };
    if (!raw) return { ...absent, artifacts: normalized };
    return { state: 'resolved', dependencies, value: kind === 'acceptance' ? parsed.acceptance : parsed.contracts, artifacts: normalized };
  } catch (error) {
    recordError(error);
    return invalid();
  }
}

/** Unpublished references and authored mappings can name the wrong target even on an admitted blueprint. */
export function blueprintCandidateAuthorityFindings(projectRoot: string, blueprintId: string, projection: BlueprintSkillProjection): DesignAuthorityFinding[] {
  const diagnosed: NonNullable<BlueprintSkillProjection['failures']> = projection.failures
    ?? [{ codes: projection.codes ?? [], detail: projection.detail ?? '', locations: projection.locations ?? [] }];
  return diagnosed.flatMap(failure => {
    if (failure.candidateOwned) return [];
    const codes = failure.codes.filter(code => (code.startsWith('authority_') || code === 'cu_architecture_impact_not_effective'
      || code.startsWith('change_unit_runtime_') && code !== 'change_unit_runtime_vertical_role_missing' || code === 'change_unit_use_cases_required'
      || code === 'change_unit_blueprint_reconciliation_required' || failure.locations.length > 0)
      && classifyDesignAuthorityCodes([code]).artifacts.includes('blueprint'));
    if (!codes.length) return [];
    const verdict = classifyDesignAuthorityCodes(codes);
    return [{ check: 'authoritative_content_aligned', codes, class: verdict.class, needs: verdict.needs, basis: failure.detail,
      artifacts: [...new Set([blueprintId, ...failure.locations.map(location => location.blueprint_id)])]
        .map(id => path.relative(projectRoot, componentBlueprintPath(projectRoot, id)).replace(/\\/g, '/')),
      ...(failure.locations.length ? { locations: failure.locations } : {}) }];
  });
}

/** Current unpublished content diagnostics through the same consumer; never an input binding or publication. */
export function deriveBlueprintCandidateSkillInput(projectRoot: string, feature: string, frameworkRoot: string, kind: BlueprintProjectionKind,
  candidate: { blueprint: BlueprintRecord; changeUnit: ChangeUnitArtifact; architecture?: ArchitectureDsl | null; constructionMapping?: ChangeUnitConstructionMapping;
    blueprintSource?: ReturnType<typeof loadCanonicalBlueprint> }): BlueprintSkillProjection {
  const readers = createIdentityNeutralDigestReaders();
  const canonicalPath = changeUnitPath(projectRoot, candidate.changeUnit.blueprint_id, candidate.changeUnit.change_unit_id);
  const bytes = Buffer.from(YAML.stringify(candidate.changeUnit));
  const originalUnit = fs.existsSync(canonicalPath) ? loadCanonicalChangeUnit(projectRoot, candidate.changeUnit.blueprint_id, candidate.changeUnit.change_unit_id)
    : { canonicalPath, bytes, artifactSha256: 'sha256:' + crypto.createHash('sha256').update(bytes).digest('hex'), changeUnit: candidate.changeUnit };
  const originalBlueprint = candidate.blueprintSource ?? loadCanonicalBlueprint(projectRoot, candidate.changeUnit.blueprint_id);
  readers.loadChangeUnit = (root, blueprint, unit) => blueprint === candidate.changeUnit.blueprint_id && unit === candidate.changeUnit.change_unit_id
    ? { ...originalUnit, changeUnit: { ...candidate.changeUnit } } : loadCanonicalChangeUnit(root, blueprint, unit);
  readers.blueprint = (_root, value) => resolveBlueprintCandidateRefFromLoaded(originalBlueprint, candidate.blueprint, value);
  readers.architecture = (root, blueprint, modifiable, designDecisionIds) =>
    relevantArchitectureImpactDecisions(root, blueprint, modifiable, designDecisionIds, candidate.architecture);
  readers.changeUnitIssues = (root, loaded) => validateChangeUnit(loaded.changeUnit,
    { projectRoot: root, canonicalPath: loaded.canonicalPath, resolveBlueprintRef: readers.blueprint });
  return deriveBlueprintSkillInput(projectRoot, feature, frameworkRoot, kind, readers, candidate.architecture, candidate.constructionMapping, true);
}

export interface AuthoritativeDriftItem { id: string; field: string; expected: unknown; actual: unknown }
export type AuthoritativeContentDrift =
  | { state: 'aligned' }
  | { state: 'not_applicable' }
  | { state: 'drift'; items: AuthoritativeDriftItem[] }
  | { state: 'invalid'; detail: string; reason: DesignAuthorityInvalidReason; codes: string[]; locations?: DesignAuthorityLocation[] };
/**
 * 集合语义字段；其余数组一律有序。contracts 内的列表型文件引用字段名取自统一解析边界登记
 * （`CONTRACT_FILE_REFERENCE_FIELDS` 中 `schemaField` 以 `[]` 结尾者），本地只补边界外的 contracts.files /
 * planned_locations 与 acceptance tags。
 */
const SET_FIELDS = new Set([
  'files', 'planned_locations', 'tags',
  ...CONTRACT_FILE_REFERENCE_FIELDS.filter(field => field.schemaField.endsWith('[]')).map(field => field.kind.slice(field.kind.lastIndexOf('.') + 1)),
]);
/** 顶层身份 / 来源字段不比；`change_unit` 由 `changeUnitMappingIssues` 负责。 */
const UNCOMPARED_TOP_LEVEL = new Set(['feature', 'source', 'version', 'change_unit']);
const rowLabel = (row: unknown): string => { const r = asRecord(row)!; return String(r.id ?? r.name ?? r.class ?? r.data); };

function alignNode(expected: unknown, actual: unknown, id: string, field: string, key: string, items: AuthoritativeDriftItem[]): void {
  if (Array.isArray(expected)) {
    if (!Array.isArray(actual)) { items.push({ id, field, expected, actual }); return; }
    if (SET_FIELDS.has(key)) {
      if (expected.some(item => !actual.some(row => canonical(row) === canonical(item)))
        || (key === 'files' && actual.some(item => !expected.some(row => canonical(row) === canonical(item))))) items.push({ id, field, expected, actual });
      return;
    }
    // 有序数组：投影元素按权威顺序以子序列出现在手写侧，其间 / 末尾可插入补充元素。
    let cursor = 0;
    let wholeArray = false;
    for (const item of expected) {
      const identity = projectionRowIdentity(item);
      const matches = (row: unknown): boolean => {
        if (identity !== undefined) return projectionRowIdentity(row) === identity;
        if (!asRecord(item) || !asRecord(row)) return canonical(row) === canonical(item);
        // Unkeyed records obey the same owned-field comparison as keyed records; extra declarations are not identity drift.
        const differences: AuthoritativeDriftItem[] = [];
        alignNode(item, row, id, field, key, differences);
        return differences.length === 0;
      };
      const at = actual.findIndex((row, index) => index >= cursor && matches(row));
      const found = at >= 0 ? at : actual.findIndex(matches);
      if (found < 0) {
        if (identity !== undefined) items.push({ id: rowLabel(item), field: '<missing>', expected: item, actual: undefined });
        else if (asRecord(item)) items.push({ id: canonical(item), field: '<missing>', expected: item, actual: undefined });
        else wholeArray = true;
        continue;
      }
      if (at < 0) wholeArray = true;
      else cursor = at + 1;
      if (identity !== undefined) alignNode(item, actual[found], rowLabel(item), '', '', items);
    }
    if (wholeArray) items.push({ id, field, expected, actual });
    return;
  }
  const record = asRecord(expected);
  if (record) {
    const other = asRecord(actual);
    if (!other) { items.push({ id, field, expected, actual }); return; }
    for (const [child, value] of Object.entries(record)) alignNode(value, other[child], id, field ? `${field}.${child}` : child, child, items);
    return;
  }
  if (canonical(expected) !== canonical(actual)) items.push({ id, field, expected, actual });
}

/**
 * 手写与带来源戳的阶段产物共用权威字段对齐，允许不冲突的补充；来源戳的精确身份仍由 artifact resolver 核对。
 * `absent`（蓝图不携带机器内容）→ not_applicable；投影自身 invalid → 不跳过，交调用方报 `authority_projection_invalid`。
 * 放弃的准确性：投影删除的旧条目仍留在手写侧按补充放行（无旧投影可比，不建档案）。
 */
export function compareAuthoritativeContent(projected: unknown, actual: unknown): AuthoritativeContentDrift {
  const record = asRecord(actual);
  if (!record) return { state: 'drift', items: [{ id: '$', field: '', expected: projected, actual }] };
  const items: AuthoritativeDriftItem[] = [];
  for (const [key, value] of Object.entries(asRecord(projected) ?? {})) {
    if (UNCOMPARED_TOP_LEVEL.has(key) || key === 'files' || key === 'planned_locations') continue;
    if (key === 'components') {
      const linked = (rows: unknown): string[] => [...new Set(asRecords(rows).flatMap(row => asStrings(row.linked_functions)))].sort();
      alignNode(linked(value), linked(record[key]), key, 'linked_functions', 'tags', items);
      continue;
    }
    if (key === 'state_management') {
      const runtime = (rows: unknown) => asRecords(rows).map(({ holder: _holder, decorator: _decorator, ...facts }) => {
        if (!facts.design_ref && !facts.owner_ref && !facts.contract_refs) delete facts.data;
        return facts;
      }).filter(row => Object.keys(row).length > 0);
      const expectedStates = runtime(value), actualStates = structuredClone(runtime(record[key]));
      // Optional mutation kind is flow-derived; older exact-bound mirrors may omit it.
      for (const state of actualStates) {
        if (asRecord(state.design_ref)?.artifact !== 'component-blueprint@1') continue;
        const sources = expectedStates.filter(source => projectionRowIdentity(source) === projectionRowIdentity(state)
          && canonical(source.design_ref) === canonical(state.design_ref));
        if (sources.length !== 1) continue;
        for (const mutation of asRecords(state.mutations)) {
          if (mutation.kind !== undefined) continue;
          const declarations = asRecords(sources[0].mutations).filter(source => source.mutation_id === mutation.mutation_id);
          if (declarations.length === 1 && declarations[0].kind !== undefined) mutation.kind = structuredClone(declarations[0].kind);
        }
      }
      alignNode(expectedStates, actualStates, key, '', key, items);
      continue;
    }
    if (key === 'interfaces' || key === 'data_models') {
      const withoutLocation = (rows: unknown) => asRecords(rows).map(({ file: _file, ...contract }) => contract);
      alignNode(withoutLocation(value), withoutLocation(record[key]), key, '', key, items);
    } else alignNode(value, record[key], key, '', key, items);
  }
  return items.length ? { state: 'drift', items } : { state: 'aligned' };
}

export function authoritativeContentDrift(projectRoot: string, feature: string, frameworkRoot: string, kind: BlueprintProjectionKind, handwritten: unknown, outputs?: { useCases: unknown; projection?: BlueprintSkillProjection }): AuthoritativeContentDrift {
  let record = asRecord(handwritten);
  if (!record) return { state: 'not_applicable' };
  const projected = outputs?.projection ?? deriveBlueprintSkillInput(projectRoot, feature, frameworkRoot, kind);
  if (projected.state === 'absent' && !projected.artifacts?.['use-cases@1']) return { state: 'not_applicable' };
  if (projected.state === 'invalid') return { state: 'invalid', detail: projected.detail ?? 'blueprint projection invalid', reason: projected.reason ?? 'other', codes: projected.codes ?? [], ...(projected.locations ? { locations: projected.locations } : {}) };
  if (kind === 'contracts' && feature.startsWith('cu-')) {
    const identity = parseChangeUnitFeatureId(feature);
    const cu = asChangeUnitArtifact(loadCanonicalChangeUnit(projectRoot, identity.blueprintId, identity.changeUnitId).changeUnit);
    record = structuredClone(projectComponentSelections(projectRoot, record as unknown as ContractsSpec, cu)) as unknown as BlueprintRecord;
    const expectedModules = asRecords(asRecord(projected.artifacts?.['contracts@1'])?.modules);
    for (const module of asRecords(record.modules)) {
      const matches = expectedModules.filter(expected => (module.name === undefined || module.name === expected.name)
        && (module.package_path === undefined || module.package_path === expected.package_path));
      if (matches.length === 1) completeModuleFields(module, matches[0]);
    }
  }
  const primary = projected.artifacts?.[`${kind}@1`];
  const drift = primary ? compareAuthoritativeContent(primary, record) : { state: 'aligned' as const };
  if (kind !== 'contracts' || !projected.artifacts?.['use-cases@1']) return primary ? drift : { state: 'not_applicable' };
  // Scope/assessment calls have the bound contracts value; include the real plan output as well.
  // Checkers supply their already-loaded output so both consumers share the same alignment.
  const useCases = outputs ? outputs.useCases : new SpecLoader(projectRoot, undefined, undefined, frameworkRoot).loadFeatureSpec(feature).useCases;
  const cases = compareAuthoritativeContent(projected.artifacts['use-cases@1'], useCases);
  const items = [...(drift.state === 'drift' ? drift.items : []), ...(cases.state === 'drift' ? cases.items.map(item => ({ ...item, id: `use_cases:${item.id}` })) : [])];
  const expected = asRecord(projected.artifacts['use-cases@1']);
  const actual = asRecord(useCases);
  if (String(actual?.source ?? '').startsWith('derive.blueprint-') && (actual?.source !== expected?.source || actual?.feature !== expected?.feature)) items.push({ id: 'use_cases', field: 'source', expected: expected?.source, actual: actual?.source });
  return items.length ? { state: 'drift', items } : { state: 'aligned' };
}

const driftLabel = (item: AuthoritativeDriftItem): string => item.field ? `${item.id}.${item.field}` : item.id;
/** 人读缺口：drift → `手写<验收/设计>与当前设计权威不一致：<id.field …>`；invalid → `authority_projection_invalid：…`；其余 undefined。 */
export function describeAuthoritativeDrift(drift: AuthoritativeContentDrift, kind: BlueprintProjectionKind): string | undefined {
  if (drift.state === 'invalid') return `authority_projection_invalid：${kind === 'acceptance' ? '验收' : '设计'}权威投影不可用（${drift.detail}）`;
  if (drift.state !== 'drift') return undefined;
  return `手写${kind === 'acceptance' ? '验收' : '设计'}与当前设计权威不一致：${drift.items.map(driftLabel).join(', ')}`;
}

/** 责任阶段门（spec → acceptance / plan → contracts）：BLOCKER `authoritative_content_aligned`。不适用时不出行。 */
/** Read-only resources and already-authorized omissions remain plan work, not design changes. */
export function designWriteSetExpansion(projectRoot: string, expected: ContractsSpec, actual: ContractsSpec): string[] {
  const allowed = new Set(resolveContractFileReferences(projectRoot, expected).planned_files);
  const closure = resolveContractFileReferences(projectRoot, actual);
  return [...new Set([...closure.planned_files, ...closure.references.map(ref => ref.path)])].filter(file => {
    if (allowed.has(file)) return false;
    const refs = closure.references.filter(ref => ref.path === file);
    return !(refs.length && refs.every(ref => ref.kind.startsWith('resource_keys.')) && fs.existsSync(path.resolve(projectRoot, file)));
  });
}

export function checkAuthoritativeContentAligned(ctx: CheckContext, kind: BlueprintProjectionKind, candidateProjection?: BlueprintSkillProjection): CheckResult[] {
  if (candidateProjection && candidateProjection.state !== 'invalid') return [];
  const value = kind === 'acceptance' ? ctx.featureSpec.acceptance : ctx.featureSpec.contracts;
  const projection = candidateProjection ?? deriveBlueprintSkillInput(ctx.projectRoot, ctx.feature, ctx.frameworkRoot, kind);
  const drift: AuthoritativeContentDrift = candidateProjection ? { state: 'invalid', detail: candidateProjection.detail ?? 'blueprint projection invalid',
    reason: candidateProjection.reason ?? 'other', codes: candidateProjection.codes ?? [], locations: candidateProjection.locations }
    : authoritativeContentDrift(ctx.projectRoot, ctx.feature, ctx.frameworkRoot, kind, value, { useCases: ctx.featureSpec.useCases, projection });
  if (drift.state === 'not_applicable') return [];
  const file = `${kind}.yaml`;
  const sources = { source_attempt_dependencies: projection.dependencies };
  const base = { id: 'authoritative_content_aligned', category: 'traceability' as const, severity: 'BLOCKER' as const, description: `手写 ${file} 与当前设计权威按稳定 ID 逐字段对齐`, affected_files: [featureFilePath(ctx.projectRoot, ctx.feature, file)], structured: sources };
  if (drift.state === 'aligned') return [{ ...base, status: 'PASS', details: `${file} 与当前规范化投影对齐（补充内容不判）` }];
  // 无效分支责任在链外的设计 owner（plan f7045213 最终评审返修二）：既有字段 repair_owner='external' 让 goal 首次即停交设计 owner；漂移分支不标。
  if (drift.state === 'invalid') return [{ ...base, status: 'FAIL', repair_owner: 'external', structured: { ...sources, kind: 'design_authority', reason: drift.reason, codes: drift.codes, ...(drift.locations ? { locations: drift.locations } : {}) }, details: describeAuthoritativeDrift(drift, kind)!, suggestion: '设计权威投影自身不可用：回设计 owner 修复蓝图 / CU 后重跑。' }];
  const details = drift.items.map(item => `${driftLabel(item)}: 期望=${JSON.stringify(item.expected)} 实际=${JSON.stringify(item.actual)}`).join('\n');
  return [{ ...base, status: 'FAIL', details, structured: { ...sources, authoritative_content_drift: { artifact: kind, items: drift.items } },
    suggestion: `按设计权威改写 ${file}，保留不冲突的补充。` }];
}

/**
 * One writer: prepare and validate the complete bundle before touching any artifact.
 * `refresh`（只由 CU 指针原位升版传入）：来源戳匹配且原完整 contracts 冻结绑定证明等价时才改身份；
 * 无安全刷新依据时复核依赖后保留整个 Feature，返回空写集，由阶段 owner 重建。写出中途失败仍回滚本次已写文件。
 */
export type DesignRepairClass = 'B1' | 'B2';
type DesignArtifactKind = 'blueprint' | 'change_unit';
const DESIGN_AUTHORITY_CLASS_ROWS: ReadonlyArray<readonly [DesignRepairClass, DesignArtifactKind, string, readonly string[]]> = [
  // ---- B1 ----
  ['B1', 'blueprint', '蓝图里的机器内容被写成了一段文字：按原文含义改回机器结构（不新增决定）', ['authority_content_not_machine_structure']],
  // 不能"改指当前 CU"：发布新 revision 后调和会把 CU 再升一版，引用立即又过期（蓝图字节含 CU 的 sha、CU 字节含蓝图的 sha）。
  // ---- B2：投影自身的抛错点（取证清单 §1 #6–#12）----
  ['B2', 'blueprint', '蓝图里该处的机器内容为空或不是可恢复的内容（null、数字等）：缺内容，需要设计 owner 给出', ['authority_content_missing']],
  ['B2', 'blueprint', '投影规范化报形状问题（含缺必填路径、路径越界等没有确定替代值的情形）：需要设计 owner 判断怎么补', ['authority_projection_shape_invalid']],
  ['B2', 'blueprint', 'design_ref 目标带验收 / 契约 / 用例却缺权威来源：需要取得权威来源', ['authority_target_provenance_missing']],
  ['B2', 'blueprint', '多个 design_ref 目标的同一内容互相冲突：需要有权者裁决保留哪一份', ['authority_content_conflict']],
  ['B2', 'blueprint', '蓝图验收内容未过内容门或缺少 CU 已引用的验收 ID：需要补全验收定义', ['authority_acceptance_content_invalid']],
  ['B2', 'change_unit', 'CU predicate 缺明确验收 ID 映射：需要补全当前 CU 的验收引用', ['authority_predicate_acceptance_unmapped']],
  ['B2', 'change_unit', '候选施工落点缺失或不属于本 CU：交候选作者修正映射，保留蓝图权威', [
    'change_unit_mapping_ref_unconsumable', 'change_unit_mapping_path_invalid', 'change_unit_mapping_file_missing', 'change_unit_mapping_symbol_missing',
    'change_unit_predicate_mapping_duplicate', 'change_unit_predicate_mapping_unknown', 'change_unit_predicate_mapping_missing', 'change_unit_predicate_mapping_incomplete',
    'change_unit_provide_mapping_duplicate', 'change_unit_provide_mapping_unknown', 'change_unit_provide_mapping_missing', 'change_unit_provide_mapping_incomplete',
    'change_unit_design_mapping_missing', 'change_unit_design_mapping_duplicate', 'change_unit_design_mapping_unknown', 'change_unit_design_mapping_incomplete',
    'change_unit_definition_copied', 'change_unit_projection_unknown_field', 'change_unit_feature_identity_mismatch',
  ]],
  ['B2', 'blueprint', '蓝图施工契约不完整或路径引用无效：由设计 owner 修正实质契约，文件预测不作授权', ['authority_construction_content_incomplete', 'authority_contract_files_missing', 'authority_contract_write_set_open']],
  // ---- B2：canonical CU 的加载与解析（§1 #1–#2；change-unit-path）----
  ['B2', 'change_unit', 'canonical CU 缺失、无法解析或身份与路径不符：需要恢复或确认 CU 定义', [
    'change_unit_id_reserved', 'change_unit_missing', 'change_unit_yaml_invalid', 'change_unit_root_invalid', 'change_unit_identity_mismatch',
    'change_unit_ref_invalid', 'change_unit_invalid', 'change_unit_feature_binding_conflict', 'change_unit_ref_unresolvable', 'change_unit_feature_identity_invalid']],
  // ---- B2：validateChangeUnit（§1 #3a–#3c；change-unit-validator）----
  ['B2', 'change_unit', 'CU 指针指向旧蓝图 revision：框架已尝试原位升版未完成，原因见说明（竞争退出时不需要改设计内容）', ['change_unit_blueprint_ref_stale']],
  ['B2', 'change_unit', 'CU 的 owner 蓝图不可解析：需要修蓝图或确认 CU 指向', ['change_unit_provenance_owner_unresolvable', 'change_unit_blueprint_ref_invalid']],
  ['B2', 'change_unit', 'canonical CU 未过 schema / 语义门：需要设计 owner 判断；从未完成且无运行/已停住时用 reviseChangeUnitContent 同 ID 修订，运行中 busy；完成后新增交付或拆分/合并/迁移用新 ID + supersedes，补足原义务沿既有同 Feature 恢复', [
    'change_unit_schema_invalid', 'change_unit_artifact_invalid', 'change_unit_forbidden_authority_field', 'change_unit_path_identity_mismatch',
    'change_unit_blueprint_mismatch', 'change_unit_blueprint_owner_invalid', 'change_unit_blueprint_owner_mismatch', 'change_unit_blueprint_identity_mismatch',
    'change_unit_provenance_context_missing', 'change_unit_provenance_source_unrecognized', 'change_unit_provenance_authority_invalid', 'change_unit_provenance_time_invalid',
    'change_unit_purpose_missing', 'change_unit_provides_missing', 'change_unit_design_refs_missing', 'change_unit_touches_missing', 'change_unit_invariants_missing',
    'change_unit_predicates_missing', 'change_unit_verification_missing', 'change_unit_provide_id_duplicate', 'change_unit_predicate_id_duplicate',
    'change_unit_invariant_id_duplicate', 'change_unit_require_id_duplicate', 'change_unit_blocker_id_duplicate', 'change_unit_touch_blueprint_mismatch',
    'change_unit_touch_not_in_design_refs', 'change_unit_touch_write_refs_missing', 'change_unit_predicate_provide_invalid', 'change_unit_predicate_verification_missing',
    'change_unit_invariant_evidence_missing', 'change_unit_self_dependency', 'change_unit_safe_intermediate_state_invalid', 'change_unit_blocker_self_resolved',
    'change_unit_blocker_probe_missing', 'change_unit_blocker_authority_missing', 'component_closure']],
  // ---- B2：蓝图引用解析（§1 #4；component-blueprint-path）----
  ['B2', 'blueprint', '蓝图缺失、无法解析、身份与引用不符或未过准入：需要修蓝图并重新准入', [
    'blueprint_id_invalid', 'component_id_invalid', 'component_blueprint_ref_invalid', 'component_blueprint_missing', 'component_blueprint_yaml_invalid',
    'component_blueprint_root_invalid', 'component_blueprint_identity_mismatch', 'component_blueprint_invalid']],
  // ---- B2：设计门（§1 #5、§2；change-unit-design-gate）----
  ['B2', 'blueprint', 'CU 的 owner 蓝图或某条 design_ref 在当前蓝图解析不到：缺明确的替代目标，需要设计 owner 给出', ['change_unit_blueprint_unresolvable', 'change_unit_design_ref_unresolvable']],
  ['B2', 'change_unit', 'CU 设计闭包缺稳定地址或 touch 未指向 development 视图节点：设计 owner 按缺失地址修订 CU 的 design_refs/touches，沿既有 consumer 与恢复入口继续', ['change_unit_design_closure_incomplete', 'change_unit_touch_development_owner_missing']],
  ['B2', 'blueprint', '设计闭包内有未决决策、blocker 或 unknown：需要有权者裁决', ['change_unit_current_design_unresolved']],
  ['B2', 'blueprint', '闭包里的 contract 缺权威来源：需要取得权威来源', ['change_unit_contract_not_admitted']],
  ['B2', 'blueprint', '施工事实推翻了蓝图：需要回设计 owner 调和蓝图', ['change_unit_blueprint_reconciliation_required']],
  // ---- B2：CU 施工投影的 reconcile 路线（§2；change-unit-feature-projection）----
  ['B2', 'blueprint', '施工范围越出蓝图 touches 派生的可修改模块：扩大范围需要设计 owner 决定', ['cu_scope_matches_blueprint']],
  ['B2', 'blueprint', '相关架构影响未经权威裁决，或与架构 DSL 冲突：需要有权者裁决（DSL 改动走 framework-init 获准路径）', ['cu_architecture_impact_not_effective']],
];
const DESIGN_AUTHORITY_CODE_TABLE = new Map(DESIGN_AUTHORITY_CLASS_ROWS.flatMap(([cls, artifact, needs, codes]) => codes.map(code => [code, { class: cls, artifact, needs }] as const)));
const UNLISTED_DESIGN_CODE = { class: 'B2' as const, artifact: 'blueprint' as const, needs: '原因码未登记在分类表里，按需要有权者判断处理' };

/** 一组原因码的分类：全部是 B1 才算 B1；空集、未登记、任一 B2 → B2。 */
export function classifyDesignAuthorityCodes(codes: readonly string[]): { class: DesignRepairClass; artifacts: DesignArtifactKind[]; needs: string[] } {
  const rows = (codes.length ? codes : ['']).map(code => DESIGN_AUTHORITY_CODE_TABLE.get(code) ?? UNLISTED_DESIGN_CODE);
  return {
    class: codes.length > 0 && rows.every(row => row.class === 'B1') ? 'B1' : 'B2',
    artifacts: [...new Set(rows.map(row => row.artifact))],
    needs: [...new Set(rows.map(row => row.needs))],
  };
}

/** 修复简报的一条：哪条检查、哪个产物、原因码与分类、依据（检查原文）、缺什么。 */
export interface DesignAuthorityFinding {
  check: string;
  codes: string[];
  class: DesignRepairClass;
  /** 要修的设计产物（工程相对路径）。 */
  artifacts: string[];
  basis: string;
  needs: string[];
  /** B1 原因码的位置（投影抛错点经检查的 structured 通道带出）；无人值守修复只许改这些位置。 */
  locations?: DesignAuthorityLocation[];
  /** A signed refusal and recheck keep the original repair group when routed to design. */
  refusal?: { fingerprint: string; phase: string; owner: string; files: string[]; originals: string[]; evidence: string };
}

/** 重跑结果：`unevaluable` 非空 = 这道门此刻重评不了（输入解析失败 / 门的对象不在），调用方不得据此认为阻断已消除。 */
export interface DesignAuthorityDiagnosis { findings: DesignAuthorityFinding[]; unevaluable?: string }

function blueprintObjectPath(value: unknown, target: BlueprintRecord): Array<string | number> | undefined {
  if (value === target) return [];
  if (!value || typeof value !== 'object') return undefined;
  for (const [key, child] of Object.entries(value)) {
    const rest = blueprintObjectPath(child, target);
    if (rest) return [Array.isArray(value) ? Number(key) : key, ...rest];
  }
  return undefined;
}

/** Map an existing machine location to the same concrete field that Review cites. */
export function blueprintAuthorityLocationLines(file: string, location: DesignAuthorityLocation): [number, number] | undefined {
  try {
    const lineCounter = new YAML.LineCounter();
    const doc = YAML.parseDocument(fs.readFileSync(file, 'utf8'), { lineCounter });
    if (doc.errors.length) return undefined;
    const blueprint = doc.toJS() as BlueprintRecord;
    const target = resolveBlueprintTarget(blueprint, location.target as ComponentBlueprintRef['target']);
    const objectPath = blueprintObjectPath(blueprint, target);
    if (!objectPath) return undefined;
    const fieldPath = [...objectPath, ...location.field.split('.')];
    const field = doc.getIn(fieldPath, true);
    const parent = doc.getIn(fieldPath.slice(0, -1), true);
    const key = YAML.isMap(parent) ? parent.items.find(item => YAML.isScalar(item.key) && item.key.value === fieldPath.at(-1))?.key : undefined;
    if (!YAML.isNode(field) || !field.range) return undefined;
    const start = YAML.isNode(key) && key.range ? key.range[0] : field.range[0];
    return [lineCounter.linePos(start).line, lineCounter.linePos(Math.max(start, field.range[1] - 1)).line];
  } catch { return undefined; }
}

/** Read the authority producer before a construction scope exists; absent content remains downstream work. */
export function diagnoseBlueprintSkillAuthority(projectRoot: string, frameworkRoot: string, feature: string,
  kinds: readonly BlueprintProjectionKind[] = ['acceptance', 'contracts']): DesignAuthorityDiagnosis {
  if (!feature.startsWith('cu-')) return { findings: [] };
  const identity = parseChangeUnitFeatureId(feature);
  const relative = (file: string): string => path.relative(projectRoot, file).replace(/\\/g, '/');
  const paths = { blueprint: relative(componentBlueprintPath(projectRoot, identity.blueprintId)),
    change_unit: relative(changeUnitPath(projectRoot, identity.blueprintId, identity.changeUnitId)) };
  const findings = kinds.flatMap(kind => {
    const projected = deriveBlueprintSkillInput(projectRoot, feature, frameworkRoot, kind);
    // Missing construction decisions remain executable plan work. Only invalid declared
    // design content belongs to the design-author repair path.
    if (projected.state !== 'invalid') return [];
    const sources = projected.dependencies.map(dependency => relative(dependency.path)).join('、');
    const describe = (codes: string[], detail: string, locations?: DesignAuthorityLocation[]): DesignAuthorityFinding => {
      const verdict = classifyDesignAuthorityCodes(codes);
      return { check: 'authoritative_content_aligned', codes, class: verdict.class,
        artifacts: verdict.artifacts.map(artifact => paths[artifact]), basis: `${detail}\n来源：${sources}`,
        needs: verdict.needs, ...(locations?.length ? { locations } : {}) };
    };
    const failures = projected.failures ?? [];
    const located = failures.filter(failure => failure.locations.length);
    if (!located.length) return [describe(projected.codes ?? [], `${kind}: ${projected.detail ?? '设计权威投影不可用'}`, projected.locations)];
    const unlocated = failures.filter(failure => !failure.locations.length && failure.codes.length);
    return [
      ...located.map(failure => describe(failure.codes, failure.detail, failure.locations)),
      ...(unlocated.length ? [describe([...new Set(unlocated.flatMap(failure => failure.codes))],
        `${kind}: ${unlocated.map(failure => failure.detail).join('\n')}`)] : []),
    ];
  });
  return { findings: [...new Map(findings.map(finding => [canonical(finding), finding])).values()] };
}

export function diagnoseDesignAuthority(projectRoot: string, frameworkRoot: string, feature: string,
  _phase: string, _runId?: string): DesignAuthorityDiagnosis {
  return diagnoseBlueprintSkillAuthority(projectRoot, frameworkRoot, feature);
}

/** A conflict located only in typed content the tools do not read (use cases) does not stop them; any other still throws. */
function toolReadError(error: unknown): void {
  if (!(error instanceof BlueprintContentError) || !error.locations.length
    || error.locations.some(location => !String(location.field ?? '').startsWith('use_cases'))) throw error;
}

/**
 * What a managed tool and the request write boundary actually read from the design: acceptance ids, contracts.files,
 * the containers that hold them and the identity fields. A whole-design validation is not their precondition
 * (plan 0dad87e7 §3.2b/c); a read failure still throws.
 */
export function readBlueprintToolContent(blueprint: BlueprintRecord, cu?: ChangeUnitArtifact): { acceptance?: BlueprintRecord; contractFiles: string[] } {
  for (const key of ['component_id', 'source_fingerprint'] as const) {
    if (typeof blueprint[key] !== 'string' || !blueprint[key]) throw new Error(`蓝图身份字段 ${key} 不可读`);
  }
  if (!Number.isInteger(Number(blueprint.revision))) throw new Error('蓝图 revision 不可读');
  const selected = cu ? selectBlueprintSkillContent(blueprint, cu, toolReadError) : selectBlueprintRequestContent(blueprint, toolReadError);
  const criteria = selected.acceptance?.criteria;
  const ids = Array.isArray(criteria) ? criteria.map(item => asRecord(item)?.id) : [];
  if (criteria !== undefined && (!Array.isArray(criteria) || ids.some(id => typeof id !== 'string' || !id) || new Set(ids).size !== ids.length)) {
    throw new Error('验收条目编号不可读或重复');
  }
  const files = selected.contracts?.files;
  if (files !== undefined && (!Array.isArray(files) || files.some(file => typeof file !== 'string'))) throw new Error('contracts.files 不可读');
  return { acceptance: selected.acceptance, contractFiles: (files as string[] | undefined) ?? [] };
}
