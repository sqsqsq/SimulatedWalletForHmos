import * as fs from 'fs';
import * as path from 'path';
import * as crypto from 'crypto';
import * as YAML from 'yaml';
import { resolveFeatureArtifact, loadFrameworkConfig, featureFilePath, catalogPath, type ArchitectureDsl } from '../../config';
import { loadWorkflowSpec } from '../../workflow-loader';
import { loadResolvedProfile } from '../../profile-loader';
import { tryLoadUtSourceRootResolver } from '../../profile-host-loader';
import { loadEffectiveExecutionScope, resolveEffectiveScopeSource } from './goal-run-creation';
import { resolveExecutionScope, findSubtractedRequiredObligations, readScopeRevisionUserControl, applyScopeUserControl, type ExecutionScope, type ExecutionScopeInput } from './execution-scope';
import { readScopeAcceptance, collectResolvedScopeFacts, resolveChangeUnitImpactFacts, recomputeDefinitionFacts, featureTrackDeclPath } from './feature-track';
import { loadGoalManifestFromRun } from './goal-manifest';
import { asRecord, asRecords, asStrings, getId, issue, type BlueprintIssue, type BlueprintRecord } from './component-blueprint-model';
import { resolveBlueprintTarget, stableAddressIndex } from './blueprint-addressing';
import type { ComponentBlueprintRef } from './component-blueprint-model';
import type { ChangeUnitArtifact } from './change-unit-model';
import { componentBlueprintPath, loadCanonicalBlueprint, resolveComponentBlueprintRef, resolveComponentBlueprintRefFromLoaded, resolveBlueprintCandidateRefFromLoaded, validateComponentBlueprintRefShape } from './component-blueprint-path';
import { parseChangeUnitFeatureId, loadCanonicalChangeUnit, asChangeUnitArtifact, changeUnitPath, BLUEPRINT_REF_STALE_ISSUE } from './change-unit-path';
import { validateChangeUnitDesign } from './change-unit-design-gate';
import { blueprintRefAddress } from './change-unit-model';
import { currentScopeItems, requirementTraceability, resolveCurrentScopeSource } from './blueprint-requirement-traceability';
import { validateChangeUnit } from './change-unit-validator';
import { checkChangeUnitFeatureProjection, validateChangeUnitFeatureProjection, changeUnitMappingIssues, deriveModifiableModules } from './change-unit-feature-projection';
import { projectImplementationModules } from './diff-scope';
import { loadCatalog } from './catalog-parser';
import { projectComponentSelections, resolveComponentSelectionProjection } from './component-selection-check';
import { resolveContractFileReferences, findUnplannedContractFileReferences, CONTRACT_FILE_REFERENCE_FIELDS } from './contract-reference-closure';
import { acceptanceLinkedUseCaseFailure, acceptanceUnitDeviceFocusConflict, checkAcceptanceContent, checkAcceptanceUtLayerComplete, checkAcceptanceDeviceFocusPresent, checkAcceptanceLinkedUseCases, extractAcceptanceIdRefs } from './check-acceptance';
import { isInsideProjectRoot, existingProjectPathSpelling, inferLegacyProjectRoot, resolveDependencyPath } from './project-relative-path';
import { evaluateAcceptanceFlowStructure, isP0DeviceInteractive, projectAcceptanceFlows, type AcceptanceCriterion } from './p0-semantic-gates';
import { SpecLoader, normalizeUseCasePortCalls } from './spec-loader';
import { inspectTypedConstructionContent } from './design-content-checks';
import { checkUseCaseSpecSchema } from '../check-ut';
import type { AcceptanceSpec, CheckContext, CheckResult, ContractsSpec } from './types';
import { readBoundInput, type ResolutionDependency, type InputBinding } from './capability-resolution';
import { resolveCheckDisposition } from './check-disposition';
import { createIdentityNeutralDigestReaders, identityNeutralDigest, type IdentityNeutralDigestReaders } from './identity-neutral-digest';
import { classifyGoalRunsDir } from './fidelity-shared';
import { ArtifactSchemaError, resolveArtifactContent } from './artifact-content';
import { blueprintMethodProjection, isBlueprintMethodRef, type BlueprintMethodIssue } from './blueprint-method-projection';

export type BlueprintProjectionKind = 'acceptance' | 'contracts';
/** Author-produced temporary mapping; canonical identity is filled by the accepting writer. */
export type ChangeUnitConstructionMapping = Omit<NonNullable<ContractsSpec['change_unit']>, 'change_unit_ref'>;

/** Deterministic copies never replace an authored value, including an explicit invalid one. */
function completeModuleFields(module: BlueprintRecord, inferred: BlueprintRecord): void {
  for (const field of ['name', 'layer', 'format', 'change_type', 'package_path']) {
    if (module[field] === undefined && inferred[field] !== undefined) module[field] = inferred[field];
  }
}

/** Complete module metadata only where frozen construction paths identify an authorized real module. */
function completeConstructionModules(projectRoot: string, frameworkRoot: string, contracts: BlueprintRecord, cu: ChangeUnitArtifact,
  resolveRef: typeof resolveComponentBlueprintRef, depend: (file: string) => void): void {
  const originalModules = contracts.modules;
  if (originalModules !== undefined && !Array.isArray(originalModules)) return; // The original schema reports malformed declarations.
  const declared = asRecords(originalModules);
  const files = new Set(resolveContractFileReferences(projectRoot, contracts as unknown as ContractsSpec).planned_files);
  for (const rows of Object.values(asRecord(contracts.change_unit) ?? {})) for (const row of asRecords(rows)) {
    for (const key of ['implementation_refs', 'test_refs', 'verification_refs']) for (const ref of asStrings(row[key])) {
      files.add(ref.replace(/^planned:/, '').split('#')[0]);
    }
  }
  const modules = projectImplementationModules(projectRoot).filter(module =>
    [...files].some(file => file.startsWith(module.package_path + '/')));
  if (!modules.length) return; // Flat software inputs have no module contract to manufacture.
  const profile = loadResolvedProfile(projectRoot, loadFrameworkConfig(projectRoot), frameworkRoot);
  const utRoots = (tryLoadUtSourceRootResolver(profile.profileDir)?.(projectRoot, modules) ?? [])
    .map(root => path.relative(projectRoot, root).replace(/\\/g, '/') + '/');
  if (![...files].some(file => utRoots.some(root => file.startsWith(root)))) return;
  const allowed = new Set(deriveModifiableModules(projectRoot, cu, resolveRef));
  const catalog = loadCatalog(projectRoot);
  depend(catalogPath(projectRoot));
  const additions: BlueprintRecord[] = [];
  for (const name of new Set(modules.map(module => module.name))) {
    if (!allowed.has(name)) continue; // The existing CU write-domain check owns unauthorized paths.
    const candidates = modules.filter(module => module.name === name);
    const current = declared.filter(module => module.name === name
      || module.name === undefined && candidates.some(candidate => module.package_path === candidate.package_path));
    const cards = catalog.ok ? catalog.catalog.modules.filter(module => module.name === name) : [];
    const missing = (why: string): never => { throw new BlueprintContentError('authority_construction_content_incomplete',
      `plan: contracts.modules 的 ${name} 无法确定：${why}；原契约写方须在同次候选补明 name/layer/format/change_type/package_path，保持本 CU 的已授权文件范围。`); };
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
    additions.push({ name, layer: card.layer, format: card.format, change_type: 'modify', package_path: module.package_path });
  }
  if (additions.length) contracts.modules = [...(originalModules ?? []), ...additions];
}

function constructionMapping(projectRoot: string, feature: string, cu: ChangeUnitArtifact,
  sha: string, selected: BlueprintContentTarget[], authored?: ChangeUnitConstructionMapping, refresh?: ProjectionRefresh): ContractsSpec['change_unit'] | undefined {
  const existing = resolveFeatureArtifact(projectRoot, feature, 'contracts.yaml');
  const stageArtifact = existing.exists ? asRecord(YAML.parse(fs.readFileSync(existing.actualPath, 'utf8'))) : undefined;
  const stage = asRecord(stageArtifact?.change_unit);
  const explicit = selected.map(item => asRecord(asRecord(item.target.contracts)?.change_unit)).filter((item): item is BlueprintRecord => {
    if (!item) return false;
    const identity = asRecord(item.change_unit_ref);
    if (identity && (identity.change_unit_id !== cu.change_unit_id || identity.blueprint_id !== cu.blueprint_id
      || identity.artifact_sha256 !== sha || identity.revision !== cu.revision)) return false;
    const matches = (key: 'predicate' | 'provide', expected: string[]): boolean => {
      const actual = asRecords(item[`${key}_mappings`]).map(row => row[`${key}_id`]);
      return actual.length === expected.length && expected.every(id => actual.includes(id));
    };
    return matches('predicate', cu.target_predicates.map(row => row.predicate_id)) && matches('provide', cu.provides.map(row => row.provide_id));
  });
  const unique = [...new Map(explicit.map(item => [canonical(item), item])).values()];
  if (!authored && !stage && unique.length > 1) throw new Error('设计来源含多个不同 CU 映射，原作者须在同次候选明确本 CU 的实际落点');
  const stageRef = asRecord(stage?.change_unit_ref);
  const currentStage = stageRef?.artifact_sha256 === sha && stageRef.revision === cu.revision && stageRef.change_unit_id === cu.change_unit_id;
  const raw = authored ?? (currentStage || refresh ? stage : undefined) ?? unique[0] ?? stage;
  if (!raw) return undefined;
  const ref = { artifact: 'change-unit@1' as const, component_id: cu.component_id, blueprint_id: cu.blueprint_id,
    change_unit_id: cu.change_unit_id, revision: cu.revision, artifact_sha256: sha };
  const result = structuredClone(raw) as BlueprintRecord;
  const mapDesignRef = (previous: BlueprintRecord | undefined, prior: ProjectionRefresh): ComponentBlueprintRef | undefined =>
    previous?.blueprint_id === cu.blueprint_id && previous.component_id === cu.component_id && previous.artifact_sha256 === prior.blueprintSha
      ? cu.design_refs.find(candidate => canonical(candidate.target) === canonical(previous.target)) : undefined;
  const stamp = typeof stageArtifact?.source === 'string' && /^derive\.blueprint-contracts:(sha256:[a-f0-9]{64}):(sha256:[a-f0-9]{64})$/.exec(stageArtifact.source);
  if (!refresh && !authored && !currentStage && raw === stage && stamp && stageArtifact?.feature === feature
    && stageRef?.artifact === 'change-unit@1' && stageRef.blueprint_id === cu.blueprint_id && stageRef.change_unit_id === cu.change_unit_id
    && stageRef.component_id === cu.component_id && stageRef.artifact_sha256 === stamp[1]
    && typeof stageRef.revision === 'number' && stageRef.revision < cu.revision) {
    const prior = { changeUnitSha: stamp[1], blueprintSha: stamp[2] };
    // The owner's current design projection can carry forward the same addresses; persisted stage output still needs its own proof or re-signing.
    if (asRecords(result.design_ref_mappings).every(row => mapDesignRef(asRecord(row.design_ref), prior))) refresh = prior;
  }
  if (refresh && raw === stage && asRecord(result.change_unit_ref)?.artifact_sha256 === refresh.changeUnitSha) {
    result.change_unit_ref = ref;
    for (const mapping of asRecords(result.design_ref_mappings)) {
      const current = mapDesignRef(asRecord(mapping.design_ref), refresh);
      if (current) mapping.design_ref = structuredClone(current);
    }
  }
  if (raw !== stage || authored) for (const mapping of asRecords(result.design_ref_mappings)) {
    const target = asRecord(mapping.design_ref);
    if (target && !target.artifact) {
      const matches = cu.design_refs.filter(ref => canonical(ref.target) === canonical(target));
      if (matches.length === 1) mapping.design_ref = structuredClone(matches[0]);
    }
  }
  // Reused canonical mappings retain their identity and are checked by the original validator.
  return { ...result, change_unit_ref: authored ? ref : (result.change_unit_ref ?? ref) } as ContractsSpec['change_unit'];
}

/** Read-only construction inputs shared by readiness, scope preparation and the original writer. */
export function resolveChangeUnitConstructionInputs(projectRoot: string, feature: string, frameworkRoot: string, effectiveContracts?: ContractsSpec): {
  contracts?: ContractsSpec; acceptance?: AcceptanceSpec; useCasesPresent: boolean; gap?: string;
} {
  const projected = deriveBlueprintSkillInput(projectRoot, feature, frameworkRoot, 'contracts');
  if (projected.state === 'invalid' || projected.state !== 'resolved' && !effectiveContracts) return { useCasesPresent: false, gap: projected.detail ?? '设计未给出可消费的施工映射' };
  // A real plan artifact may supply decisions the blueprint deliberately leaves to plan.
  // Its caller already resolved this value through P1; do not replace it with an incomplete prediction.
  const stage = effectiveContracts ? new SpecLoader(projectRoot, undefined, undefined, frameworkRoot).loadFeatureSpec(feature) : undefined;
  const contracts = effectiveContracts ?? projected.value as ContractsSpec;
  const acceptance = stage?.acceptance ?? projected.artifacts?.['acceptance@1'] as AcceptanceSpec | undefined;
  const useCasesPresent = !!(stage?.useCases ?? projected.artifacts?.['use-cases@1']);
  const validation = validateChangeUnitFeatureProjection(projectRoot, feature, contracts, acceptance, useCasesPresent, 'plan');
  if (validation.issues.length) return { useCasesPresent, gap: validation.issues.map(issue => issue.message).join('；') };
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

/**
 * CU 指针原位升版时的旧来源身份（`changeUnitSha` / `blueprintSha`），只由调和 writer 传入。
 * 匹配来源戳只是刷新候选；完整 contracts 冻结绑定证明等价后仅改身份，合法阶段补充保持原字节。
 */
export interface ProjectionRefresh { changeUnitSha: string; blueprintSha: string }
/** `materializeBlueprintSkillInputs` 写出的三份派生文件。 */
export const BLUEPRINT_PROJECTION_FILES: Readonly<Record<string, string>> = { 'acceptance@1': 'acceptance.yaml', 'contracts@1': 'contracts.yaml', 'use-cases@1': 'use-cases.yaml' };
function hasPreBumpStamp(artifact: string, existing: unknown, refresh: ProjectionRefresh): boolean {
  const record = asRecord(existing);
  const kind = artifact === 'acceptance@1' ? 'acceptance' : 'contracts';
  if (record?.source !== `derive.blueprint-${kind}:${refresh.changeUnitSha}:${refresh.blueprintSha}`) return false;
  const mapping = asRecord(record.change_unit);
  return artifact !== 'contracts@1' || !mapping || asRecord(mapping.change_unit_ref)?.artifact_sha256 === refresh.changeUnitSha;
}

function repointProjectionText(text: string, source: string, cu: ChangeUnitArtifact, cuSha: string, refresh: ProjectionRefresh): string {
  const doc = YAML.parseDocument(text);
  const edits: Array<{ node: YAML.Scalar; value: unknown }> = [];
  const edit = (map: YAML.YAMLMap, values: Record<string, unknown>): void => {
    for (const [key, value] of Object.entries(values)) {
      const node = map.get(key, true);
      if (!YAML.isScalar(node) || !node.range) throw new Error(`来源身份 ${key} 无法原位更新`);
      edits.push({ node, value });
    }
  };
  if (!YAML.isMap(doc.contents)) throw new Error('派生产物须为 map');
  edit(doc.contents, { source });
  YAML.visit(doc, { Map: (_key, map) => {
    if (map.get('artifact') === 'component-blueprint@1' && map.get('blueprint_id') === cu.blueprint_id && map.get('artifact_sha256') === refresh.blueprintSha) {
      edit(map, { revision: cu.component_blueprint_ref.revision, source_fingerprint: cu.component_blueprint_ref.source_fingerprint, artifact_sha256: cu.component_blueprint_ref.artifact_sha256 });
    }
    if (map.get('artifact') === 'change-unit@1' && map.get('blueprint_id') === cu.blueprint_id && map.get('change_unit_id') === cu.change_unit_id && map.get('artifact_sha256') === refresh.changeUnitSha) {
      edit(map, { revision: cu.revision, artifact_sha256: cuSha });
    }
  } });
  let next = text;
  for (const { node, value } of edits.sort((a, b) => b.node.range![0] - a.node.range![0])) {
    const scalar = node.type === 'QUOTE_DOUBLE' ? JSON.stringify(String(value)) : node.type === 'QUOTE_SINGLE' ? `'${String(value).replace(/'/g, "''")}'` : String(value);
    next = next.slice(0, node.range![0]) + scalar + next.slice(node.range![1]);
  }
  return next;
}

/** 原输入绑定须经同一 reader 证明业务值相等；机械身份更新不要求旧 raw SHA 再次命中。 */
function recordedArtifactFingerprints(projectRoot: string, feature: string, artifact: string, file: string,
  frameworkRoot: string, authorityReaders: IdentityNeutralDigestReaders): string[] {
  const runIds = classifyGoalRunsDir(featureFilePath(projectRoot, feature, 'goal-runs')).runs;
  const fingerprints = new Set<string>();
  for (const runId of [undefined, ...runIds]) {
    let scope: ExecutionScope | undefined;
    try { scope = resolveEffectiveScopeSource(projectRoot, feature, runId)?.scope; } catch { continue; }
    for (const binding of (scope?.obligations ?? []).flatMap(row => [...row.basis, ...(row.satisfied_by ?? [])])) {
      if (!('input_id' in binding) || binding.source.kind !== 'artifact' || binding.source.artifact !== artifact) continue;
      if (!binding.dependencies.some(dep => path.resolve(projectRoot, dep.path) === path.resolve(file) && dep.exists)) continue;
      try {
        readBoundInput({ projectRoot, frameworkRoot, feature, phase: '', track: 'full', authorityReaders }, binding, inferLegacyProjectRoot(projectRoot, scope));
        fingerprints.add(binding.content_fingerprint);
      } catch { /* 原绑定的内容、来源、依赖存在性或 role 不成立，不能取得机械刷新资格。 */ }
    }
  }
  try {
    const candidate = asRecord(asRecord(YAML.parse(fs.readFileSync(featureTrackDeclPath(projectRoot, feature), 'utf8')))?.execution_scope);
    for (const record of asRecords(candidate?.facts).flatMap(row => [...asRecords(row.basis), ...asRecords(row.satisfied_by)])) {
      try {
        const binding = record as unknown as InputBinding;
        if (typeof binding.input_id !== 'string' || binding.source.kind !== 'artifact' || binding.source.artifact !== artifact) continue;
        if (!binding.source_refs.some(ref => path.resolve(projectRoot, ref) === path.resolve(file))) continue;
        if (!binding.dependencies.some(dep => dep.role === 'artifact' && path.resolve(projectRoot, dep.path) === path.resolve(file)
          && dep.exists)) continue;
        readBoundInput({ projectRoot, frameworkRoot, feature, phase: '', track: 'full', authorityReaders }, binding);
        fingerprints.add(binding.content_fingerprint);
      } catch { /* 缺原完整绑定或当前原件已变，不取得机械刷新依据。 */ }
    }
  } catch { /* 未保存候选时仍只消费原冻结依据。 */ }
  return [...fingerprints];
}

export function recordedArtifactContentEquivalent(projectRoot: string, feature: string, artifact: string, file: string, next: unknown, frameworkRoot = path.resolve(__dirname, '../../..')): boolean {
  const parsed = new SpecLoader(projectRoot, undefined, undefined, frameworkRoot).loadFeatureSpec(feature,
    { context: { schema_version: '1.1', subject: { feature }, obligations: {}, required_outputs: [] }, phase: '', values: {}, artifacts: { [artifact]: next } });
  if (parsed.shape_issues?.length) return false;
  const value = artifact === 'contracts@1' ? parsed.contracts : artifact === 'acceptance@1' ? parsed.acceptance : parsed.useCases;
  const readers = createIdentityNeutralDigestReaders();
  const readArtifact = readers.readArtifact;
  if (!readArtifact) return false;
  // The writer already computed this identity-only candidate from the existing artifact.
  // Reuse the public binding reader's full dependency and typed-content contract before publishing it.
  readers.readArtifact = candidate => path.resolve(candidate) === path.resolve(file) ? next : readArtifact(candidate);
  const neutral = identityNeutralDigest(projectRoot, artifact, value, readers);
  return !!neutral && recordedArtifactFingerprints(projectRoot, feature, artifact, file, frameworkRoot, readers).includes(neutral);
}
/**
 * 升版前只读核对既有派生文件的来源戳：
 *  - `'none'`：没有任何文件带 `derive.blueprint-` 来源戳——不是本 writer 的产物（手写 / 阶段产出），不刷新也不覆盖；
 *  - `'stamped'`：全部既有文件的来源戳都指向升版前身份，可交刷新 writer；
 *  - 文件名数组：部分带戳、或戳不指向升版前身份——不能证明是机器投影。
 */
export function inspectProjectionStamps(projectRoot: string, feature: string, refresh: ProjectionRefresh): 'none' | 'stamped' | string[] {
  const existing = Object.entries(BLUEPRINT_PROJECTION_FILES).flatMap(([artifact, name]) => {
    const location = resolveFeatureArtifact(projectRoot, feature, name);
    if (!location.exists) return [];
    let doc: unknown;
    try { doc = YAML.parse(fs.readFileSync(location.actualPath, 'utf8')); } catch { doc = undefined; }
    return [{ artifact, name, doc }];
  });
  if (!existing.some(({ doc }) => String(asRecord(doc)?.source ?? '').startsWith('derive.blueprint-'))) return 'none';
  const mismatched = existing.filter(({ artifact, doc }) => !hasPreBumpStamp(artifact, doc, refresh)).map(({ name }) => name);
  return mismatched.length ? mismatched : 'stamped';
}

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
  const p0 = evaluateAcceptanceFlowStructure(projectRoot, feature, {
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
  const text = known.bytes.toString('utf8').replace(/\r\n/g, '\n');
  const description = typeof row.description === 'string' ? row.description.trim().replace(/\r\n/g, '\n') : '';
  if (description && text.includes(description)) return { source_path: file, snippet: description };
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
  const result: BlueprintRecord = {};
  let failed = false;
  const reject = (error: BlueprintContentError): void => {
    if (!onError) throw error;
    failed = true; onError(error);
  };
  for (const part of parts) {
    if (asRecord(part.target.provenance)?.evidence_strength !== 'authoritative') {
      reject(new BlueprintContentError('authority_target_provenance_missing', `component-design: ${part.ref.target.id} 缺获准来源`, [locate(part)]));
      continue;
    }
    const record = asRecord(part.target[field]);
    if (!record) {
      const prose = typeof part.target[field] === 'string' && !!(part.target[field] as string).trim();
      const locations = selected.flatMap(item => (['acceptance', 'contracts', 'use_cases'] as const).flatMap(key => typeof item.target[key] === 'string' && !!(item.target[key] as string).trim() ? [locate(item, key)] : []));
      reject(new BlueprintContentError(prose ? 'authority_content_not_machine_structure' : 'authority_content_missing', `${field} 必须是机器结构；文本需交责任 Skill 澄清`, prose ? locations : [locate(part)]));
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
            reject(new BlueprintContentError('authority_content_conflict', `component-design/外部 owner: ${field}.${key} 同一标识 ${id} 内容冲突`, parts.map(item => locate(item, `${field}.${key}`))));
            continue;
          }
          rows.push(structuredClone(item));
        }
      } else if (canonical(result[key]) !== canonical(value)) reject(new BlueprintContentError('authority_content_conflict', `component-design/外部 owner: ${field}.${key} 存在冲突`, parts.map(item => locate(item, `${field}.${key}`))));
    }
  }
  return failed ? undefined : result;
}

/** Request designs share typed content with CU projection, without inventing a CU or canonical identity. */
export function selectBlueprintRequestContent(blueprint: BlueprintRecord): { selected: BlueprintContentLocation[]; acceptance?: BlueprintRecord; contracts?: BlueprintRecord; useCases?: BlueprintRecord } {
  const methods = blueprintMethodProjection(blueprint);
  const selected: BlueprintContentLocation[] = asRecords(blueprint.design_views).filter(view => view.view_id === 'development')
    .flatMap(view => asRecords(view.nodes).filter(node => node.acceptance !== undefined || node.contracts !== undefined || node.use_cases !== undefined)
      .map(node => {
        const ref = { blueprint_id: String(blueprint.blueprint_id ?? ''), target: { kind: 'node' as const, view_id: 'development', id: String(getId(node, 'node_id') ?? '') } };
        const target = structuredClone(node);
        methods.expand(target, blueprintRefAddress(ref), methodContentError);
        return { ref, target };
      }));
  return { selected, acceptance: mergeBlueprintTargetContent(selected, 'acceptance'), contracts: mergeBlueprintTargetContent(selected, 'contracts'), useCases: mergeBlueprintTargetContent(selected, 'use_cases') };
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
    if (!source.intake || source.originGap) throw new Error(`request design source unverified: ${source.originGap ?? 'native intake missing'}`);
    const resolved = resolveComponentBlueprintRef(projectRoot, request.blueprint.ref, undefined,
      { requestIntake: source.intake, requestSourceItems: source.currentScopeItems });
    for (const file of [resolved.canonicalPath, ...blueprintSourceRefFiles(projectRoot, resolved.blueprint)]) dependencies.push({ path: file, exists: fs.existsSync(file), sha256: fs.existsSync(file) ? digest(file) : null, role: 'artifact' });
    const selected = selectBlueprintRequestContent(resolved.blueprint);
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
  const files: string[] = [];
  const visit = (value: unknown): void => {
    if (!value || typeof value !== 'object') return;
    for (const [key, child] of Object.entries(value)) {
      if (key === 'source_ref' && typeof child === 'string') {
        if (includeRef && !includeRef(child)) continue;
        if (/^[A-Za-z][A-Za-z0-9+.-]*:/.test(child) && !/^[A-Za-z]:[\\/]/.test(child)) continue;
        const file = path.resolve(projectRoot, child.split('#')[0]);
        const actual = existingProjectPathSpelling(projectRoot, file);
        if (!files.includes(file) && (includeMissing || isInsideProjectRoot(projectRoot, file) && actual && fs.statSync(actual).isFile())) files.push(file);
      } else visit(child);
    }
  };
  visit(blueprint);
  return files;
}

/**
 * Copy only explicit machine content selected by the canonical CU; never infer from refs/touches.
 * 投影只读取 canonical CU/design 来源；阶段产物由责任阶段的对齐门与 materialize writer 检查，
 * 不拿待比较的 use-cases.yaml 反向判定设计权威是否有效。
 */
export function deriveBlueprintSkillInput(projectRoot: string, feature: string, frameworkRoot: string, kind: BlueprintProjectionKind, authorityReaders?: IdentityNeutralDigestReaders,
  candidateArchitecture?: ArchitectureDsl, authoredMapping?: ChangeUnitConstructionMapping, refreshMapping?: ProjectionRefresh): BlueprintSkillProjection {
  const dependencies: ResolutionDependency[] = [];
  const depend = (file: string): void => {
    const actual = existingProjectPathSpelling(projectRoot, file);
    if (actual && path.relative(projectRoot, actual) !== path.relative(projectRoot, file)) {
      throw new BlueprintContentError('authority_projection_shape_invalid', `已有文件大小写不一致：${path.relative(projectRoot, file)}；实际路径：${path.relative(projectRoot, actual)}`);
    }
    if (!dependencies.some(dep => dep.path === file)) dependencies.push({ path: file, exists: fs.existsSync(file), sha256: fs.existsSync(file) ? digest(file) : null, role: 'artifact' });
  };
  if (!feature.startsWith('cu-')) return { state: 'absent', dependencies, detail: 'blueprint projection requires canonical CU context' };
  let reason: DesignAuthorityInvalidReason = 'other';
  const codes: string[] = [];
  const messages: string[] = [];
  const locations: DesignAuthorityLocation[] = [];
  const failures: NonNullable<BlueprintSkillProjection['failures']> = [];
  const fail = (failed: string | string[], message: string, at: DesignAuthorityLocation[] = [], candidateOwned = false): void => {
    for (const code of [failed].flat()) if (!codes.includes(code)) codes.push(code);
    if (!messages.includes(message)) {
      messages.push(message);
      failures.push({ codes: [failed].flat(), detail: message, locations: at, ...(candidateOwned ? { candidateOwned } : {}) });
    }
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
  const resolveRef: typeof resolveComponentBlueprintRef = (root, ref) => {
    const identity = validateComponentBlueprintRefShape(ref);
    const key = componentBlueprintPath(root, identity.blueprint_id);
    depend(key);
    if (authorityReaders?.blueprint) return authorityReaders.blueprint(root, ref);
    let source = sources.get(key);
    if (!source) { source = loadCanonicalBlueprint(root, identity.blueprint_id); sources.set(key, source); }
    if (checkedSources.has(key)) return resolveComponentBlueprintRefFromLoaded(source, ref);
    try {
      const resolved = resolveComponentBlueprintRef(root, ref, source);
      checkedSources.add(key);
      return resolved;
    }
    catch (error) {
      if ((error as { code?: string }).code !== 'component_blueprint_invalid') throw error;
      recordError(error);
      checkedSources.add(key);
      // Invalid admission cannot authorize a write, but exact identity still permits independent diagnostics.
      return resolveComponentBlueprintRefFromLoaded(source, ref);
    }
  };
  try {
    const identity = parseChangeUnitFeatureId(feature);
    depend(changeUnitPath(projectRoot, identity.blueprintId, identity.changeUnitId));
    const loaded = (authorityReaders?.loadChangeUnit ?? loadCanonicalChangeUnit)(projectRoot, identity.blueprintId, identity.changeUnitId);
    depend(loaded.canonicalPath);
    const cu = asChangeUnitArtifact(loaded.changeUnit);
    const cuIssues = (authorityReaders?.changeUnitIssues ? authorityReaders.changeUnitIssues(projectRoot, loaded) : validateChangeUnit(loaded.changeUnit, { projectRoot, canonicalPath: loaded.canonicalPath, resolveBlueprintRef: resolveRef })).filter(issue => issue.severity === 'BLOCKER');
    if (cuIssues.length) {
      if (cuIssues.every(issue => issue.id === BLUEPRINT_REF_STALE_ISSUE)) reason = 'blueprint_ref_stale';
      fail(cuIssues.map(issue => issue.id), 'component-design: ' + cuIssues.map(issue => issue.message).join('; '));
    }
    const parent = resolveRef(projectRoot, cu.component_blueprint_ref);
    depend(parent.canonicalPath);
    for (const file of blueprintSourceRefFiles(projectRoot, parent.blueprint)) depend(file);
    const design = validateChangeUnitDesign(projectRoot, loaded.changeUnit, { resolveBlueprintRef: resolveRef });
    for (const issue of design.issues) fail(issue.id, `component-design: ${issue.message}`, issue.authority ? [issue.authority] : []);
    const usableRefs = cu.design_refs.filter(ref => attempt(() => { depend(resolveRef(projectRoot, ref).canonicalPath); return true; }));
    const bundle = selectBlueprintSkillContent(parent.blueprint, { ...cu, design_refs: usableRefs }, recordError);
    const selected = bundle.selected;
    if (bundle.contracts) {
      const mapping = attempt(() => constructionMapping(projectRoot, feature, cu, loaded.artifactSha256, selected, authoredMapping, refreshMapping));
      if (mapping) bundle.contracts.change_unit = mapping;
      attempt(() => completeConstructionModules(projectRoot, frameworkRoot, bundle.contracts!, cu, resolveRef, depend));
    }
    const source = `derive.blueprint-${kind}:${loaded.artifactSha256}:${cu.component_blueprint_ref.artifact_sha256}`;
    const acceptance = bundle.acceptance;
    const staged = kind === 'contracts' ? resolveFeatureArtifact(projectRoot, feature, 'contracts.yaml') : undefined;
    const stagedContracts = staged?.exists && !authoredMapping
      ? asRecord(YAML.parse(fs.readFileSync(staged.actualPath, 'utf8'))) : undefined;
    const stageMapping = asRecord(stagedContracts?.change_unit);
    const componentProjection = kind === 'contracts' && bundle.contracts
      ? attempt(() => resolveComponentSelectionProjection(projectRoot, bundle.contracts as unknown as ContractsSpec, cu, resolveRef,
        stageMapping ? asRecords(stagedContracts?.components) as unknown as ContractsSpec['components'] : [])) : undefined;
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
    const parsed = new SpecLoader(projectRoot, undefined, undefined, frameworkRoot).loadFeatureSpec(feature, { context: { schema_version: '1.1', subject: { feature }, obligations: {}, required_outputs: [] }, phase: 'plan', values: {}, artifacts });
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
        ...(attempt(() => evaluateAcceptanceFlowStructure(projectRoot, feature, parsed.acceptance!, 'declared')) ?? []),
      ].filter(check => check.status === 'FAIL');
      if (failures.length) fail('authority_acceptance_content_invalid', 'spec: ' + failures.map(check => check.details).join('; '));
    }
    if (construction) {
      const contracts = parsed.contracts!;
      if (contracts.change_unit && (authoredMapping || !stageMapping)) {
        const mappingIssues = changeUnitMappingIssues(projectRoot, contracts.change_unit as unknown as BlueprintRecord, cu, 'plan');
        if (mappingIssues.length) fail(mappingIssues.map(issue => issue.id), 'plan/component-design: ' + mappingIssues.map(issue => issue.message).join('; '));
      }
      for (const finding of componentProjection?.findings ?? []) {
        const blueprintOwned = finding.route === 'reconcile_blueprint';
        if (!blueprintOwned && !authoredMapping && stageMapping) continue;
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
  candidate: { blueprint: BlueprintRecord; changeUnit: ChangeUnitArtifact; architecture?: ArchitectureDsl; constructionMapping?: ChangeUnitConstructionMapping;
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
  readers.changeUnitIssues = (root, loaded) => validateChangeUnit(loaded.changeUnit,
    { projectRoot: root, canonicalPath: loaded.canonicalPath, resolveBlueprintRef: readers.blueprint });
  return deriveBlueprintSkillInput(projectRoot, feature, frameworkRoot, kind, readers, candidate.architecture, candidate.constructionMapping);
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

/** A recoverable preparation finding; filesystem/programming errors retain their original type. */
export class BlueprintProjectionPreparationError extends Error {
  constructor(readonly owner: 'spec' | 'plan' | 'external', readonly artifacts: string[],
    readonly reason: 'conflict' | 'stale' | 'invalid', message: string, readonly projection?: BlueprintSkillProjection) { super(message); }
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
export function materializeBlueprintSkillInputs(projectRoot: string, feature: string, frameworkRoot: string, refresh?: ProjectionRefresh, phase?: 'spec' | 'plan', authoredMapping?: ChangeUnitConstructionMapping): string[] {
  const acceptance = phase === 'plan' ? undefined : deriveBlueprintSkillInput(projectRoot, feature, frameworkRoot, 'acceptance');
  const contracts = phase === 'spec' ? undefined : deriveBlueprintSkillInput(projectRoot, feature, frameworkRoot, 'contracts', undefined, undefined, authoredMapping, refresh);
  const projections = [acceptance, contracts].filter((result): result is BlueprintSkillProjection => !!result);
  const verifyDependencies = (): void => {
    for (const dep of projections.flatMap(result => result.dependencies)) if (fs.existsSync(dep.path) !== dep.exists || (dep.exists && digest(dep.path) !== dep.sha256)) throw new BlueprintProjectionPreparationError('external', [dep.path], 'stale', 'blueprint projection stale; return to design owner');
  };
  const preserveStageFiles = (): string[] => { verifyDependencies(); return []; };
  for (const result of projections) if (result.state !== 'resolved') {
    if (refresh) return preserveStageFiles();
    if (phase && result.state === 'absent') return preserveStageFiles();
    throw new BlueprintProjectionPreparationError('external', [], 'invalid', result.detail ?? 'blueprint projection invalid', result);
  }
  const artifacts: Record<string, unknown> = {
    ...(contracts?.artifacts?.['contracts@1'] ? { 'contracts@1': contracts.artifacts['contracts@1'] } : {}),
    ...(contracts?.artifacts?.['use-cases@1'] ? { 'use-cases@1': contracts.artifacts['use-cases@1'] } : {}),
    ...(acceptance ? { 'acceptance@1': acceptance.value } : {}),
  };
  if (!refresh && contracts?.state === 'resolved' && (contracts.value as ContractsSpec).change_unit) {
    const actual = validateChangeUnitFeatureProjection(projectRoot, feature, contracts.value as ContractsSpec,
      contracts.artifacts?.['acceptance@1'] as AcceptanceSpec | undefined, !!contracts.artifacts?.['use-cases@1'], 'plan');
    if (actual.issues.length) throw new BlueprintProjectionPreparationError('external', [], 'invalid', actual.issues.map(issue => issue.message).join('; '), {
      state: 'invalid', dependencies: contracts.dependencies, codes: actual.issues.flatMap(issue => issue.codes ?? [issue.id]),
      detail: actual.issues.map(issue => issue.message).join('; '),
    });
  }
  if (refresh) {
    const identity = parseChangeUnitFeatureId(feature);
    const loaded = loadCanonicalChangeUnit(projectRoot, identity.blueprintId, identity.changeUnitId);
    const location = resolveFeatureArtifact(projectRoot, feature, 'contracts.yaml');
    const previous = location.exists ? fs.readFileSync(location.actualPath, 'utf8') : '';
    const record = previous ? asRecord(YAML.parse(previous)) : undefined;
    const ref = asRecord(asRecord(record?.change_unit)?.change_unit_ref);
    const next = previous && ref?.artifact_sha256 === refresh.changeUnitSha
      ? YAML.parse(repointProjectionText(previous, String(asRecord(contracts?.value)?.source), asChangeUnitArtifact(loaded.changeUnit), loaded.artifactSha256, refresh))
      : undefined;
    if (!next || !recordedArtifactContentEquivalent(projectRoot, feature, 'contracts@1', location.actualPath, next, frameworkRoot)) return preserveStageFiles();
  }
  const names = BLUEPRINT_PROJECTION_FILES;
  const writes: Array<{ file: string; text: string; previous?: Buffer }> = [];
  for (const [artifact, value] of Object.entries(artifacts)) {
    const location = resolveFeatureArtifact(projectRoot, feature, names[artifact]);
    if (location.exists) {
      const previous = fs.readFileSync(location.actualPath);
      const existing = YAML.parse(previous.toString('utf8'));
      const normalized = resolveArtifactContent(artifact, existing, { frameworkRoot });
      if (canonical(normalized.value) === canonical(value)) continue;
      if (!refresh) {
        const oldContracts = artifact === 'contracts@1' ? normalized.value as ContractsSpec : undefined;
        const oldMappingValid = !oldContracts || !validateChangeUnitFeatureProjection(projectRoot, feature, oldContracts,
          contracts?.artifacts?.['acceptance@1'] as AcceptanceSpec | undefined, !!contracts?.artifacts?.['use-cases@1'], 'plan').issues.length;
        if (artifact === 'contracts@1' && authoredMapping && !oldMappingValid && !normalized.issues.length
          && compareAuthoritativeContent(value, normalized.value).state === 'aligned') {
          const next = { ...existing, change_unit: (value as ContractsSpec).change_unit };
          const parsed = resolveArtifactContent(artifact, next, { frameworkRoot });
          if (parsed.issues.length) throw new BlueprintProjectionPreparationError('external', [location.actualPath], 'invalid', '作者映射合并后契约结构无效');
          const checked = validateChangeUnitFeatureProjection(projectRoot, feature, parsed.value as ContractsSpec,
            contracts?.artifacts?.['acceptance@1'] as AcceptanceSpec | undefined, !!contracts?.artifacts?.['use-cases@1'], 'plan');
          if (checked.issues.length) throw new BlueprintProjectionPreparationError('external', [location.actualPath], 'invalid', checked.issues.map(issue => issue.message).join('; '));
          writes.push({ file: location.actualPath, text: YAML.stringify(next), previous }); continue;
        }
        if (!normalized.issues.length && compareAuthoritativeContent(value, normalized.value).state === 'aligned'
          && oldMappingValid
          && (!String(asRecord(existing)?.source ?? '').startsWith('derive.blueprint-') || asRecord(existing)?.source === asRecord(value)?.source)) continue;
        const owner = artifact === 'acceptance@1' ? 'spec' : 'plan';
        throw new BlueprintProjectionPreparationError(owner, [location.actualPath], 'conflict', `${owner}: 既有 ${names[artifact]} 与投影冲突，不覆盖人工决策；由原 ${owner} owner 对照 authoritative_content_aligned 核对，设计内容有误则交设计 owner`);
      }
      if (!hasPreBumpStamp(artifact, existing, refresh)) return preserveStageFiles();
      const identity = parseChangeUnitFeatureId(feature);
      const loaded = loadCanonicalChangeUnit(projectRoot, identity.blueprintId, identity.changeUnitId);
      const nextText = repointProjectionText(previous.toString('utf8'), String(asRecord(value)?.source), asChangeUnitArtifact(loaded.changeUnit), loaded.artifactSha256, refresh);
      const next = resolveArtifactContent(artifact, YAML.parse(nextText), { frameworkRoot }).value;
      const unchanged = canonical(next) === canonical(value)
        || recordedArtifactContentEquivalent(projectRoot, feature, artifact, location.actualPath, next, frameworkRoot);
      if (!unchanged || normalized.issues.length || compareAuthoritativeContent(value, next).state !== 'aligned') return preserveStageFiles();
      writes.push({ file: location.actualPath, text: nextText, previous });
    } else writes.push({ file: location.canonicalPath, text: YAML.stringify(value) });
  }
  verifyDependencies();
  const done: typeof writes = [];
  try {
    for (const write of writes) {
      fs.mkdirSync(path.dirname(write.file), { recursive: true });
      if (!write.previous && fs.existsSync(write.file)) throw new Error(`plan: ${write.file} 已存在，不覆盖`);
      // temp → rename：写到一半失败只留临时文件，被覆盖的旧文件保持原字节（与 completion 原件同一写法）。
      const tmp = `${write.file}.tmp-${process.pid}`;
      try {
        fs.writeFileSync(tmp, write.text);
        fs.renameSync(tmp, write.file);
      } catch (error) {
        fs.rmSync(tmp, { force: true });
        throw error;
      }
      done.push(write);
    }
  } catch (error) {
    for (const write of done) if (write.previous) fs.writeFileSync(write.file, write.previous); else fs.rmSync(write.file, { force: true });
    throw error;
  }
  return writes.map(write => write.file);
}

// ---------------------------------------------------------------------------
// plan 9c3d7e1a §5.0：设计 owner 阻断的 B1 / B2 分类——唯一一张表。goal 运行时的停机说明、探针
// design_authority_projectable 与无人值守 B1 接手（§5.5）共用；不解析 detail 文本，只按 issue code 判。
//   B1 = 在既有授权内、依据明确：code 本身就证明有原内容或唯一的替代目标可依，改正不需要新的设计决定。
//   B2 = 需要新的产品选择、扩大范围或缺少事实；混合原因码（形状错误本身不证明可依据既有权威恢复）一律归 B2。
// 未列入的 code 默认 B2。`needs` 是停机说明里"缺什么"的那句话。
// ---------------------------------------------------------------------------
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
}

/** 重跑结果：`unevaluable` 非空 = 这道门此刻重评不了（输入解析失败 / 门的对象不在），调用方不得据此认为阻断已消除。 */
export interface DesignAuthorityDiagnosis { findings: DesignAuthorityFinding[]; unevaluable?: string }

/** Read the authority producer before a construction scope exists; absent content remains downstream work. */
export function diagnoseBlueprintSkillAuthority(projectRoot: string, frameworkRoot: string, feature: string,
  kinds: readonly BlueprintProjectionKind[] = ['acceptance', 'contracts']): DesignAuthorityDiagnosis {
  if (!feature.startsWith('cu-')) return { findings: [] };
  const identity = parseChangeUnitFeatureId(feature);
  const relative = (file: string): string => path.relative(projectRoot, file).replace(/\\/g, '/');
  const paths = { blueprint: relative(componentBlueprintPath(projectRoot, identity.blueprintId)),
    change_unit: relative(changeUnitPath(projectRoot, identity.blueprintId, identity.changeUnitId)) };
  return { findings: kinds.flatMap(kind => {
    const projected = deriveBlueprintSkillInput(projectRoot, feature, frameworkRoot, kind);
    // Missing construction decisions remain executable plan work. Only invalid declared
    // design content belongs to the design-author repair path.
    if (projected.state !== 'invalid') return [];
    const codes = projected.codes ?? [];
    const verdict = classifyDesignAuthorityCodes(codes);
    return [{ check: 'authoritative_content_aligned', codes, class: verdict.class,
      artifacts: verdict.artifacts.map(artifact => paths[artifact]),
      basis: `${kind}: ${projected.detail ?? '设计权威投影不可用'}\n来源：${projected.dependencies.map(dependency => relative(dependency.path)).join('、')}`,
      needs: verdict.needs, ...(projected.locations ? { locations: projected.locations } : {}) }];
  }) };
}

/**
 * 只读重跑某阶段的设计权威门（spec → A1 验收；其余阶段 → CU 施工投影，plan 另含 A1 契约），返回其中责任在设计 owner 的阻断
 *（`repair_owner='external'` 且带 `structured.kind='design_authority'`）。停机说明的分类 / 简报与探针共用。
 * 输入走生产检查同一条解析路径（harness-runner：`resolveCapabilityResolutionEntryInput` → `resolveCapabilityInputs` →
 * `SpecLoader.loadFeatureSpec(feature, inputs)`），所以只来自派生输入的施工契约也看得到。只有一处不同：不带 run 冻结的期望绑定
 *——这里问的是"按当前输入这道门还拦不拦"，冻结绑定是否仍有效由 `staleFrozenBindings` 另判。
 */
export function diagnoseDesignAuthority(projectRoot: string, frameworkRoot: string, feature: string, phase: string, runId?: string): DesignAuthorityDiagnosis {
  const { readVerifiedPhaseDesignFindings } = require('./repair-candidates') as typeof import('./repair-candidates');
  const verifiedFindings = readVerifiedPhaseDesignFindings(projectRoot, frameworkRoot, feature, phase, runId);
  const cuGate = ['plan', 'change', 'coding', 'review', 'ut'].includes(phase);
  if (phase !== 'spec' && !cuGate) return { findings: verifiedFindings };
  const authority = diagnoseBlueprintSkillAuthority(projectRoot, frameworkRoot, feature,
    phase === 'spec' ? ['acceptance'] : phase === 'plan' ? ['acceptance', 'contracts'] : ['contracts']);
  const fallbackFindings = [...verifiedFindings, ...authority.findings];
  let featureSpec: CheckContext['featureSpec'];
  try {
    /* eslint-disable @typescript-eslint/no-require-imports */
    const { resolveCapabilityResolutionEntryInput } = require('./capability-resolution-entry-input') as typeof import('./capability-resolution-entry-input');
    const { resolveCapabilityInputs } = require('./capability-resolution') as typeof import('./capability-resolution');
    const { resolveFeatureTrack } = require('./runtime-policy') as typeof import('./runtime-policy');
    const { loadFeatureTrackDecl } = require('./feature-track') as typeof import('./feature-track');
    const { relFeaturesDir } = require('../../config') as typeof import('../../config');
    /* eslint-enable @typescript-eslint/no-require-imports */
    const entry = resolveCapabilityResolutionEntryInput({ purpose: 'design-authority-probe', frameworkRoot, projectRoot, feature, phase, featuresDir: relFeaturesDir(projectRoot), ...(runId ? { goalRunId: runId } : {}) });
    const { expected_bindings: _frozen, ...inputContext } = entry.inputContext ?? ({} as NonNullable<typeof entry.inputContext>);
    const resolution = resolveCapabilityInputs({
      purpose: 'design-authority-probe', frameworkRoot, projectRoot, feature, phase, track: resolveFeatureTrack(loadFeatureTrackDecl(projectRoot, feature)),
      ...entry, ...(entry.inputContext ? { inputContext } : {}),
    });
    featureSpec = new SpecLoader(projectRoot, undefined, undefined, frameworkRoot).loadFeatureSpec(feature, resolution.inputs);
  } catch (error) {
    return fallbackFindings.length ? { findings: fallbackFindings } : { findings: [], unevaluable: `${phase} 的输入按生产路径解析失败：${(error as Error).message}` };
  }
  // 门的对象不在（解析不出 acceptance / contracts）时，门会按"不适用"空转——那不是阻断消除了，是重评不了。
  if (phase === 'spec' ? !featureSpec.acceptance : feature.startsWith('cu-') && !featureSpec.contracts) {
    return fallbackFindings.length ? { findings: fallbackFindings } : { findings: [], unevaluable: `${phase} 的 ${phase === 'spec' ? 'acceptance' : 'contracts'} 按当前输入解析不出来，设计权威门无法重评` };
  }
  const ctx = { projectRoot, frameworkRoot, feature, phase, phaseRule: {}, featureSpec } as unknown as CheckContext;
  const checks = phase === 'spec' ? checkAuthoritativeContentAligned(ctx, 'acceptance') : checkChangeUnitFeatureProjection(ctx, phase as 'plan');
  const rel = (file: string): string => path.relative(projectRoot, file).replace(/\\/g, '/');
  const paths = (() => {
    try {
      const identity = parseChangeUnitFeatureId(feature);
      return { blueprint: rel(componentBlueprintPath(projectRoot, identity.blueprintId)), change_unit: rel(changeUnitPath(projectRoot, identity.blueprintId, identity.changeUnitId)) };
    } catch { return { blueprint: '(canonical 蓝图)', change_unit: '(canonical Change Unit)' }; }
  })();
  const findings = [...verifiedFindings, ...checks.flatMap(check => {
    const structured = asRecord(check.structured);
    if (check.status !== 'FAIL' || check.repair_owner !== 'external' || structured?.kind !== 'design_authority') return [];
    const codes = Array.isArray(structured.codes) ? structured.codes.map(String) : [];
    const verdict = classifyDesignAuthorityCodes(codes);
    const locations = Array.isArray(structured.locations) ? structured.locations as DesignAuthorityLocation[] : undefined;
    return [{ check: check.id, codes, class: verdict.class, artifacts: verdict.artifacts.map(kind => paths[kind]), basis: check.details, needs: verdict.needs, ...(locations ? { locations } : {}) }];
  })];
  const represented = new Set(findings.flatMap(finding => finding.codes));
  return { findings: [...findings, ...authority.findings.filter(finding => !finding.codes.length || finding.codes.some(code => !represented.has(code)))] };
}
