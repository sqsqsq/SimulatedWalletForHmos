import { isRequiredCheckGap, requiredSummaryCheckGaps, phaseCompletionProblems, resolveCurrentDisposition, renderCurrentDisposition, type CurrentDisposition } from './scripts/utils/check-disposition';
import { readCurrentDispositionInput, readReusableCheckResult, applicableCheckFamilies, currentCompletionEvaluation, hasChangedVerifierMaterialInputs } from './scripts/utils/verify-feature-completion';
import { resolvePhaseEvidenceManifest, writePhaseEvidenceManifest, loadPhaseEvidenceManifest, recomputeManifestAggregate, type EvidenceEntry } from './scripts/utils/phase-evidence-manifest';
import { readCuUtFreshness } from './scripts/utils/cu-ut-freshness';
import { retainUtExecutionInputs } from './scripts/utils/ut-execution-evidence';
import { implementationFiles, readImplementationReviewChanges, type ImplementationReviewChanges } from './scripts/utils/diff-scope';
import { resolveRepairResponsibility, type RepairResponsibilityContext } from './scripts/utils/repair-responsibility';
import { createIdentityNeutralDigestReaders } from './scripts/utils/identity-neutral-digest';
import { isInsideProjectRoot, validateProjectRelativePath } from './scripts/utils/project-relative-path';
// ============================================================================
// Harness 统一运行入口
// ============================================================================
// 用法（在仓库根目录执行）:
//   cd framework/harness && npx ts-node harness-runner.ts --phase coding --feature home-page
//   cd framework/harness && npx ts-node harness-runner.ts --phase prd --feature home-page
//   cd framework/harness && npx ts-node harness-runner.ts --list
//
// 流程:
//   1. 读取 framework/specs/phase-rules/{phase}-rules.yaml (阶段级规约)
//   2. 读取 doc/features/{feature}/ (功能级规约 · 实例工程根，扁平归档)
//   3. 运行脚本 Harness (scripts/check-{phase}.ts)
//   4. 输出脚本报告到实例解析的报告目录（默认可为 doc/features/{feature}/{phase}/reports/script-report.json）
//   5. 组装 AI Harness 的 prompt (填充模板 + 上下文)
//   6. 输出 prompt 到同目录 ai-prompt.md
//   7. 生成合并报告 merged-report.md
//
// 模型无关: 第 5/6 步只生成 prompt，不调用任何 AI API。
// ============================================================================

import * as crypto from 'crypto';
import * as path from 'path';
import * as fs from 'fs';
import { isDeepStrictEqual } from 'util';
import { spawnSync } from 'child_process';
import minimist from 'minimist';
import { decodeTextFile, SpecLoader, FeatureArtifactInspection } from './scripts/utils/spec-loader';
import { assembleKnowledge, FEATURE_AUTHOR_AT, FEATURE_VERIFY_AT, knowledgeContextFiles, renderKnowledge, type KnowledgeAssembly } from './scripts/utils/knowledge-context';
import {
  generateScriptReport,
  assembleAIPrompt,
  generateMergedReport,
  loadVerifierPromptTemplate,
  rebuildVerifierItemReviewPrompt,
  mergeContextFiles,
  projectScriptReportForPrompt,
  printReportToConsole,
  failScriptReportWithFatalError,
} from './scripts/utils/report-generator';
import {
  buildVerifierMaterialView,
  independentVerificationContext,
  collectCurrentAcceptanceEvidence,
  readVerifierMaterialOrNull,
  writeVerifierMaterial,
  computeMaterialSha256,
  verifierMaterialFileHash,
  verifierUsesImplementationChanges,
  VerifierPreimagesUnavailable,
  type VerifierMaterialView,
} from './scripts/utils/verifier-material';
import { assembleGoalBrief, CONSOLE_BRIEF_SECTIONS, renderGoalBrief, resolvedInputsCarryRequirement } from './scripts/utils/goal-brief';
import { projectFactsForPhase, resolveFactsAbsPath } from './scripts/utils/context-facts';
import { phaseEvidenceManifestCandidatePaths } from './scripts/utils/phase-evidence-manifest';
import { REVALIDATE_ENV, runRevalidate } from './scripts/utils/revalidate';
import { resolveAuthoritativeHylyreTracePath } from './scripts/utils/testing-trace-gates';
import {
  Phase,
  CheckResult,
  CheckContext,
  ContextFileEntry,
  PhaseChecker,
  ScriptReport,
  GLOBAL_FEATURE_SENTINEL,
  HarnessRunSummary,
  isCheckNotApplicable,
} from './scripts/utils/types';
import { isLegacyPhaseId, normalizePhaseId } from './scripts/utils/phase-alias';
import { buildSummaryBlockers } from './scripts/utils/summary-blockers';
import { collectDisclosedFailures } from './scripts/utils/check-disposition';
import {
  applyAssetAxisInheritance,
  deriveSummaryVerdictLattice,
  extractCompletionGaps,
  projectCompletionStatus,
  projectReleaseReadiness,
  resolveEffectiveVerdict,
  SUMMARY_ASSURANCE_SCHEMA_VERSIONS,
  SUMMARY_SCHEMA_VERSION_CURRENT,
  validateSummaryV11,
} from './scripts/utils/quality-axes';
import { createHash } from 'crypto';
import { receiptDirPath } from './config';
import {
  annotateAssetTriState,
  assetDomainDebtRevision,
  countBlockingDebt,
  deriveVisualDebt,
  loadVisualDebtEx,
  writeVisualDebt,
} from './scripts/utils/visual-debt';
import { computeGateFingerprint } from './scripts/utils/gate-fingerprint';
import {
  commitVisualRound,
  visualRoundsLedgerPath,
  type VisualRoundEvaluation,
} from './scripts/utils/visual-rounds-ledger';
import {
  appendJournalProposal,
  intermediateRoundsJournalPath,
} from './scripts/utils/intermediate-rounds-journal';
import { deleteEnvKeyCaseInsensitive, runProcessIntegrityPreflight } from './scripts/utils/process-integrity';
import { beginManagedAuthorCheck, effectiveForceDevice, finishManagedAuthorCheck, managedAuthorCheckMatchesEvidence } from './scripts/utils/managed-goal-invocation';
import { validateAttendedGoalContext } from './scripts/utils/attended-goal-context';
import {
  resolveFidelityContextFromFeature,
  resolveEffectiveFidelityContext,
  resolveOcrAvailableForRun,
  loadFidelityIntentSsot,
  loadCapabilitySnapshot,
  deriveEffectiveAdapterImageInput,
  effectiveAssetAcquisitionMode,
  resolveUiRelevanceForRun,
} from './scripts/utils/fidelity-shared';
import { reviewVisionForMode } from './scripts/utils/visual-provider-identity';
import {
  resolvePaths,
  featureFilePath,
  featureDir,
  relFeatureFile,
  relFeatureArtifact,
  resolveFeatureArtifact,
  catalogPath,
  glossaryPath,
  relCatalog,
  relGlossary,
  statefilePath,
  loadFrameworkConfig,
  relFeaturePhaseReportsDir,
  featurePhaseReportsDir,
  relFeaturesDir,
  resolveReceiptFilePath,
} from './config';
import {
  ensurePersonalSetup,
} from './scripts/utils/personal-setup-gate';
import {
  parseReviewIssueRows,
  reviewIssueRequiresRepair,
  buildSummaryRepairCandidates,
  reviewRepairVerificationContext,
  readPhaseRepairIssues,
  phaseIssuesForVerifierSubject,
  verifiedPhaseDesignFindings,
  projectDesignFindingsIntoSummary,
  repairDeclineContextFiles,
  type PhaseRepairIssues,
  extractFailureClassification,
  formatRepairEvidenceRefs,
  scopeRevisionInputFromRepairCandidates,
  writeScopeRevisionInputToScriptReport,
} from './scripts/utils/repair-candidates';
import { evaluateConfigPlacementGate } from './scripts/utils/config-placement-gate';
import { resolvePhasePersonalPrerequisites } from './scripts/utils/phase-personal-prerequisites';
import { runCapabilityPreflight, emitHarnessPreflightGap } from './scripts/utils/capability-preflight';
import {
  applyPhaseEntryDeviceGate,
  selectDeviceExecutionTarget,
  applyFrozenDeviceEnv,
  buildTestingTargetKindCap,
} from './scripts/utils/device-readiness-gate';
import { phaseRequiresDevice, phaseHasNativeExecution } from './scripts/utils/phase-device-requirement';
import { computeProductWorktreeDigest } from './scripts/utils/worktree-digest';
import {
  loadVerifierEvidenceForSubject,
  loadCurrentVerifierEvidenceForSubject,
  verifierReportItemGaps,
  verdictReportTextWithOriginals,
  planVerifierItemReview,
  type LoadVerifierEvidenceResult,
} from './scripts/utils/verifier-evidence';
import {
  buildVerifierRequest,
  computePromptSha256,
  renderVerifierRequest,
  verifierRequestFilename,
  parseVerifierRequest,
} from './scripts/utils/verifier-request';
import { SUBJECT_ID_PATTERN, verifierReportMdFilename } from './scripts/utils/verifier-subject';
import {
  canProduceVerifierRequest,
  resolveVerifierPlan,
  workflowVerifierPrompt,
  type VerifierPlan,
  type VerifierRequestEligibility,
} from './scripts/utils/verifier-plan';
import { readRunControl } from './scripts/utils/goal-run-control';
import {
  isAgentSideGoalHarness,
  isGoalOrchestrationEnv,
  hasGoalExecutionSignal,
  readGoalGateDeadlineMs,
  MAISON_GOAL_RUNNER_ENV,
  applyGoalVisualProviderEnv,
  mergeAndWritePhaseState,
  syncPhaseStateOnReceiptPassStrict,
  tryValidateReceipt,
  runSyncClosure,
  type ReceiptValidation,
} from './scripts/utils/phase-state';
import {
  runAdhocCorrection,
  runCorrectionInit,
} from './scripts/utils/correction-commands';
import { correctionStatePath } from './scripts/utils/correction-state';
import {
  loadResolvedProfile,
  loadPhaseRuleWithOverlays,
  isPhaseDisabledByProfile,
} from './profile-loader';
import {
  resolveWorkflowSpec,
  workflowPhaseIdSet,
  isPhaseGlobalInWorkflow,
  listWorkflowPhases,
  type WorkflowSpec,
} from './workflow-loader';
import {
  DEFAULT_BALANCED_VERIFIER_RETAINED_PHASES,
  resolveEvidencePolicy,
  resolveFeatureTrack,
  resolvePhaseChain,
  resolvePhaseClosureSource,
  type RuntimeContext,
} from './scripts/utils/runtime-policy';
import { loadFeatureTrackDecl } from './scripts/utils/feature-track';
import { resolveFeaturePhaseCapabilityInput } from './scripts/utils/capability-resolution-entry-input';
import { ensureFeatureExecutionScopeFrozen, applyFeatureScopeRevisionsThenMaybeComplete } from './scripts/utils/feature-execution-scope';
import { runExplicitRequest } from './scripts/utils/request-phase';
import { finalizePhaseClosure, executedEvidenceInputs, preparePhaseRepairFeedback, currentRequirementEvidenceSha } from './scripts/utils/phase-closure-finalizer';
import {
  assertCapabilityConsumption,
  capabilityResolutionChecks,
  collectBlockedCapabilityFacts,
  resolveCapabilityInputs,
  type CapabilityResolutionReport,
  type ResolvedPhaseInputs,
} from './scripts/utils/capability-resolution';
import { assessAndRenderNextStep } from './scripts/utils/assess-renderer';
import {
  dispatchLifecycleHooks,
  type HookDispatchPayload,
  type HookEventName,
} from './hooks-dispatcher';
import * as YAML from 'yaml';
import { checkExtensionBindingProduces, checkExtensionManifest, issueWithExtensionVerifierMaterial, phaseExtensionMaterialFiles, preparePhaseExtensionInputs } from './scripts/utils/extension-runtime';
import { detectRepoLayout, frameworkAbs, frameworkRelPath, frameworkLogicalRelPath, inferRepoLayout, type RepoLayout } from './repo-layout';
import {
  collectAuthoritativeImagePaths,
  describeVisionCapabilitySource,
  probeAdapterImageInput,
  resolveCanaryExecutionIdentity,
  resolveContextAdapterImageInput,
  type CanaryExecutionIdentity,
} from './scripts/utils/multimodal-probe';
import { resolveEffectiveVisionContext } from './scripts/utils/effective-vision-context';

export type HarnessFidelityContextFields = Pick<
  CheckContext,
  | 'fidelityTarget'
  | 'declaredFidelityTarget'
  | 'fidelityClamped'
  | 'fidelityClampReason'
  | 'acceptanceStrictness'
  | 'assetAcquisitionMode'
  | 'effectiveAssetAcquisitionMode'
  | 'fidelityDeferrals'
  | 'adapterMultimodal'
  | 'adapterImageInput'
  | 'adapterImageInputSource'
  | 'fidelityClampVisionSource'
>;

/**
 * Resolve the exact fidelity fields consumed by CheckContext. Keeping this as one exported helper
 * lets chain-level tests prove that recovery rebuilt the on-disk SSOT actually read by the harness,
 * rather than merely asserting the goal preflight's in-memory routing result.
 */
export function resolveHarnessFidelityContextFields(input: {
  projectRoot: string;
  frameworkRoot: string;
  feature: string;
  adapter: string;
  profileDir: string;
  phaseIsGlobal: boolean;
  execution?: CanaryExecutionIdentity;
}): HarnessFidelityContextFields {
  const execution = resolveCanaryExecutionIdentity(input.execution);
  const intentSsot = input.phaseIsGlobal
    ? null
    : loadFidelityIntentSsot(input.projectRoot, input.feature);
  const capSnap = input.phaseIsGlobal
    ? null
    : loadCapabilitySnapshot(input.projectRoot, input.feature);
  // 冻结的盲档限制当前图片输入，冻结的视觉档仍取实际执行能力。
  const mmProbe = capSnap?.vision.verdict === false ? null : resolveContextAdapterImageInput(
    input.projectRoot, input.frameworkRoot, input.adapter, execution,
  );
  // 沿用无快照时的双重判定；只有实时两条链发生分歧时，钳制来源才与图片输入来源不同。
  const currentAxis = !input.phaseIsGlobal && !capSnap && mmProbe?.supported
    ? resolveEffectiveVisionContext({ ...input, ...execution }).vision_capability
    : undefined;
  const hasVision = capSnap?.vision.verdict ?? (currentAxis?.verdict === 'tool_read' || currentAxis?.verdict === 'native');
  const frozenVisionSource = capSnap
    ? describeVisionCapabilitySource(capSnap.vision.source, capSnap.vision.canary, execution.runId)
    : undefined;
  const adapterImageInputSource = mmProbe
    ? describeVisionCapabilitySource(mmProbe.source, mmProbe.canaryEvidence, execution.runId)
    : frozenVisionSource;
  const fidelityClampVisionSource = frozenVisionSource ?? (currentAxis && !hasVision
    ? describeVisionCapabilitySource(currentAxis.source, currentAxis.evidence, execution.runId)
    : adapterImageInputSource);
  const fidelityCtx = input.phaseIsGlobal
    ? {
        fidelityTarget: 'semantic_layout' as const,
        declaredFidelityTarget: 'semantic_layout' as const,
        fidelityClamped: false,
        fidelityClampReason: undefined as 'no_vision_ocr_available' | 'no_vision_no_ocr' | undefined,
        assetAcquisitionMode: 'approximate' as const,
        effectiveAssetAcquisitionMode: 'approximate' as const,
        fidelityDeferrals: [] as CheckContext['fidelityDeferrals'],
      }
    : (() => {
        const projection = resolveFidelityContextFromFeature(input.projectRoot, input.feature);
        const raw = intentSsot
          ? {
              ...projection,
              fidelityTarget: intentSsot.selected_fidelity,
              assetAcquisitionMode: intentSsot.asset_acquisition_mode,
              effectiveAssetAcquisitionMode: effectiveAssetAcquisitionMode(
                intentSsot.selected_fidelity,
                intentSsot.asset_acquisition_mode,
              ),
            }
          : projection;
        return resolveEffectiveFidelityContext(raw, {
          hasVision,
          ...(capSnap?.vision_mode
            ? { reviewVision: reviewVisionForMode(capSnap.vision_mode) }
            : {}),
          ocrAvailable: capSnap
            ? capSnap.ocr.verdict
            : resolveOcrAvailableForRun(
                input.projectRoot,
                input.profileDir,
                input.adapter,
                execution,
              ),
        });
      })();
  return {
    fidelityTarget: fidelityCtx.fidelityTarget,
    declaredFidelityTarget: fidelityCtx.declaredFidelityTarget,
    fidelityClamped: fidelityCtx.fidelityClamped,
    fidelityClampReason: fidelityCtx.fidelityClampReason,
    acceptanceStrictness: intentSsot?.acceptance_strictness ?? 'best_effort',
    assetAcquisitionMode: fidelityCtx.assetAcquisitionMode,
    effectiveAssetAcquisitionMode: fidelityCtx.effectiveAssetAcquisitionMode,
    fidelityDeferrals: fidelityCtx.fidelityDeferrals,
    adapterMultimodal: capSnap?.vision.verdict ?? mmProbe?.supported,
    adapterImageInput: deriveEffectiveAdapterImageInput(
      capSnap?.vision.verdict ?? null,
      mmProbe?.imageInput,
    ),
    adapterImageInputSource,
    fidelityClampVisionSource,
  };
}
import { workflowForExistingRun } from './workflow-loader';
import { resolveExecutionScope } from './scripts/utils/execution-scope';
import { resolveAuthoritativePath } from './scripts/utils/visual-source-resolver';
import { parseUiChangeFromSpecMarkdown, UI_CHANGE_REQUIRES_UI_SPEC, uiSpecRelPath, uiSpecAbsPath } from './scripts/utils/ui-spec-shared';

// --------------------------------------------------------------------------
// CLI 参数解析
// --------------------------------------------------------------------------

const args = minimist(process.argv.slice(2), {
  string: [
    'phase', 'feature', 'ai-report', 'adapter', 'workflow', 'adhoc-cases', 'correction-request',
    'q-requirement', 'q-contract', 'q-code', 'goal-run-id', 'goal-attempt-id',
    'goal-owner-id', 'goal-owner-epoch', 'from', 'screen',
    'request-file', 'report-dir', 'project-root', 'framework-root', 'module', 'term', 'package-path', 'path', 'session-ref', 'target', 'test-target', 'allow-test-write', 'cases', 'test-plan',
    'requirement', 'requirement-file', 'user-deadline-at', 'adapter-model', 'adapter-provider', 'adapter-reasoning', 'adapter-model-config',
    'frontend-request-file', 'frontend-session-id', 'frontend-request-id', 'verifier-worker-subject', 'verifier-worker-expected', 'verifier-wait-timeout-ms', 'resume-verifier',
  ],
  boolean: ['list', 'help', 'verbose', 'clear-state', 'sync-closure', 'report-reconcile-only', 'force-device', 'revalidate', 'measure', 'summary', 'failures-only', 'skip-visual-handoff', 'skip-ui-spec', 'skip-visual-parity', 'correction-init', 'adhoc-correction', 'prepare-request', 'execute-verifier', 'cancel-verifier', 'author-tool'],
  alias: {
    p: 'phase',
    f: 'feature',
    l: 'list',
    h: 'help',
    v: 'verbose',
  },
});

/** Retaining a managed author's report also retains the exact inputs it executed against. */
export function readRetainedManagedAuthorCheck(input: Parameters<typeof readReusableCheckResult>[0] & {
  frameworkRoot: string; runId: string; device?: Parameters<typeof managedAuthorCheckMatchesEvidence>[0]['device'];
  executionScope?: Parameters<typeof readCuUtFreshness>[0]['executionScope'];
}): { report: ScriptReport; utInputs?: EvidenceEntry[] } | undefined {
  const evidence = loadPhaseEvidenceManifest(input.projectRoot, input.feature, input.phase);
  if (!evidence?.integrityOk || !managedAuthorCheckMatchesEvidence({ ...input, evidenceSha256: evidence.fileSha256 })
    || !readReusableCheckResult(input) || input.phase === 'ut' && readCuUtFreshness(input)) return;
  const reports = featurePhaseReportsDir(input.projectRoot, input.feature, input.phase, input.frameworkRoot);
  const report = JSON.parse(fs.readFileSync(path.join(reports, 'script-report.json'), 'utf8')) as ScriptReport;
  return { report, ...(input.phase === 'ut' ? { utInputs: evidence.manifest.inputs } : {}) };
}

/** Deferred native execution reports its real gate result so the runtime can keep the original condition wait. */
export async function prepareHarnessDeviceExecution(input: { projectRoot: string; phase: string; deferred?: boolean;
  onTarget?: (target: import('./scripts/utils/device-readiness-gate').DeviceTarget) => void }): Promise<CheckResult | undefined> {
  let gate: import('./scripts/utils/device-readiness-gate').PhaseEntryDeviceGateDecision | undefined;
  let executionError: string | undefined;
  try {
    gate = await applyPhaseEntryDeviceGate({ projectRoot: input.projectRoot, phase: input.phase,
      startedBy: `harness-${input.phase}-${process.pid}`, log: line => console.log(`   · [device] ${line}`) });
  } catch (error) { executionError = `设备策略检查执行失败：${(error as Error).message}`; }
  if (gate?.ok) {
    if (gate.target) input.onTarget?.(gate.target);
    return undefined;
  }
  const details = executionError ?? gate?.reason ?? '设备前置未通过';
  if (!input.deferred) { console.error(`   ✗ ${details.replace(/\n/g, '\n     ')}`); process.exit(1); }
  const external = gate?.code === 'blocked' || gate?.code === 'ambiguous' || gate?.code === 'device_policy_unset';
  const check: CheckResult = {
    id: 'device_test_install', category: 'structure', description: '设备执行前置就绪', severity: 'BLOCKER', status: 'FAIL', details,
    failure_kind: gate?.code === 'blocked' ? 'device_blocked' : external ? 'capability_missing' : 'framework_bug',
    blocking_class: external ? 'externalBlocked' : 'framework_internal',
    suggestion: gate?.code === 'blocked' ? '由原协调器等待设备条件恢复，在同一调用继续；不修改产品或绕过设备门。'
      : external ? '按设备门原诊断补齐策略或明确目标后接回原任务。' : '核查设备策略/配置读取与门执行错误，保留已有原件后修复同一入口。',
  };
  return input.phase === 'ut' ? { ...check, id: 'ut_hvigor_test' } : check;
}

export function bindAttendedGoalContext(input: {
  projectRoot: string;
  feature?: string;
  phase?: string;
  goalRunId?: string;
  goalAttemptId?: string;
  goalOwnerId?: string;
  goalOwnerEpoch?: string | number;
  checkFamily?: boolean;
  env?: NodeJS.ProcessEnv;
}): { bound: boolean; runId?: string; attemptId?: string; ownerId?: string; ownerEpoch?: number } {
  const extraContextPresent =
    input.goalAttemptId !== undefined || input.goalOwnerId !== undefined || input.goalOwnerEpoch !== undefined;
  if (input.goalRunId === undefined) {
    if (extraContextPresent) throw new Error('attended goal 上下文缺 --goal-run-id');
    return { bound: false };
  }
  const runId = input.goalRunId.trim();
  if (!runId) throw new Error('--goal-run-id 显式给出时不能为空');
  const attemptId = input.goalAttemptId?.trim() ?? '';
  const ownerId = input.goalOwnerId?.trim() ?? '';
  const ownerEpoch = Number(input.goalOwnerEpoch);
  const context = validateAttendedGoalContext({
    projectRoot: input.projectRoot,
    feature: input.feature?.trim() ?? '',
    runId,
    phase: input.phase?.trim() ?? '',
    attemptId,
    ownerId,
    ownerEpoch,
    checkFamily: input.checkFamily,
  });
  const env = input.env ?? process.env;
  deleteEnvKeyCaseInsensitive(env, 'MAISON_GOAL_RUN_ID');
  deleteEnvKeyCaseInsensitive(env, MAISON_GOAL_RUNNER_ENV);
  deleteEnvKeyCaseInsensitive(env, 'MAISON_GOAL_ATTEMPT');
  deleteEnvKeyCaseInsensitive(env, 'MAISON_GOAL_ATTEMPT_PHASE');
  deleteEnvKeyCaseInsensitive(env, 'MAISON_GOAL_GATE_HARNESS');
  env.MAISON_GOAL_RUN_ID = runId;
  env[MAISON_GOAL_RUNNER_ENV] = '1';
  env.MAISON_GOAL_ATTEMPT = attemptId;
  env.MAISON_GOAL_ATTEMPT_PHASE = context.identity.phase;
  // plan 6279fcd7 修法一：attended 执行者自检与 detached agent 侧同一角色——**不置**
  // MAISON_GOAL_GATE_HARNESS（上面只清父环境残留）。全部 goal CLI 只产 proposal，
  // 正式写者为 runtime，由它在 gate 前后顺序收编进正式账本。
  // plan ab072691 t5①（返修）：attended 也必须注入 **manifest 冻结的** provider 身份。
  // 少了这一步，attended gate 会回落去读 framework.local.json——run 中途改个人配置就能
  // 换掉本 run 的视觉 endpoint，manifest 冻结形同虚设。与 detached runner 共用同一执行器
  // （成对写、成对清；无 pin 时只清不写）。
  applyGoalVisualProviderEnv(env, context.manifest.visual_provider_pin);
  return { bound: true, runId, attemptId, ownerId, ownerEpoch };
}

// --------------------------------------------------------------------------
// 帮助信息
// --------------------------------------------------------------------------

function printHelp(): void {
  console.log(`
全局局部范围：catalog --module <name>；glossary --term <term> / --module <name>；
module-graph --module <name> [--package-path <path>]；docs --path <inventory-path-or-directory>。
--project-root 可显式指定宿主根；未提供局部选择参数时执行该 phase 的项目级校验。
Harness — Spec/Harness 验证工具

用法（需先 cd framework/harness）:
  npx ts-node harness-runner.ts [options]

选项:
  -p, --phase <phase>       指定验证阶段（合法集合由当前 workflow 决定，默认见 framework/workflows/spec-driven.workflow.yaml）
  --workflow <name>         覆盖 framework.config.json 的 active_workflow（CLI 优先）
  -f, --feature <name>      指定功能模块名 (如 home-page)；全局 scope 阶段可不填（默认 _global）
  --request-file <path>     专项请求 JSON 配 --report-dir；或复用 component-design 原 request 自动续接 review/ut，不与 Feature/Goal 身份并用
  --report-dir <path>       专项请求独立报告目录（项目内、Feature/framework/.git 外）
  --prepare-request        只解析专项目标、基线和待补输入，输出 JSON，不写控制文件或运行 checker
  --adapter <adapter_name>      init 必选；须与 framework/agents/<adapter_name>/ 存在且含 adapter.yaml（其他阶段忽略）
  --goal-run-id <run_id>    attended phase context；须与下面三项成组传入
  --goal-attempt-id <id>    attended attempt identity（来自 phase_execute_request）
  --author-tool            在当前签发的作者调用内记录正式构建、UT 或设备工具原件，独立核验仍由框架调度
  --goal-owner-id <id>      attended fenced session owner identity
  --goal-owner-epoch <n>    attended fenced session owner epoch
  -l, --list                列出可用的 Spec 文件
  -v, --verbose             展开全部检查项（默认控制台只打印 FAIL/WARN）
  --ai-report <path>        指定 AI Harness 报告文件路径，合并到最终报告
  --adhoc-cases <text>      normalized fallback cases when testing has no acceptance.yaml
  --clear-state             丢弃当前阶段状态文件（用于明确放弃某个未闭环阶段）；一并清理残留的 .current-correction.json（no-feature 修正状态）
  --execute-verifier        执行并等待已签的独立核验（需 --phase 与 --feature）；--verifier-wait-timeout-ms 只限制等待，--cancel-verifier 明确取消本轮
                            --resume-verifier <invoke_id> 显式恢复已取消或过期的原调用。原任务截止后还须传新授权的 --user-deadline-at
  --sync-closure            不跑脚本 harness；仅 check-receipt + 同步 .current-phase.json / summary.json
  --revalidate              检查执行器：按链找 stale 阶段，逐阶段重跑脚本门禁并按 T4 路径闭环（需 --feature；可选 --from <phase>）
  --measure                 视觉量测（只测量不裁决）：对 ui-spec 声明元素输出 bounds/间距/重叠/与参考图差值/取色，写 device-screenshots/measure-<screen>.json（需 --feature；可选 --screen <id>；由 profile 提供）
                            同材料复用真实既有报告；业务/必要证据变化只补受影响核验，不能借历史PASS通过
  --report-reconcile-only   testing 专属：只读既有 trace/plan/timing/meta，完整重算报告门禁，不调用设备/provider/视觉/lifecycle hook
  --force-device            testing / ut：忽略同执行键复用，强制真机真跑（用户要求 fresh 或 N 轮稳定性时用）
  --summary                 输出稳定短摘要，并写入实例解析的报告目录（同 phase）summary.json
  --failures-only           控制台只打印 FAIL/WARN/BLOCKER-SKIP 项（默认已启用；保留给脚本显式表达）
  --skip-visual-handoff     spec 阶段跳过 Visual Handoff 脚本检查（应急）；建议设置环境变量 HARNESS_SKIP_VISUAL_HANDOFF_REASON 留审计说明
  -h, --help                显示帮助

修正路由（修正三问先分层再动手；重验 = --revalidate 只跑脚本门禁，无收口命令）:
  --correction-init         归属 + 三问分层；feature 归属只打印责任阶段与重验提示（不写状态，实施后 --revalidate）
                            no-feature 写 .current-correction.json 供 --adhoc-correction 读 base_commit
                            必带 --correction-request "<原始请求>" 与三问答案
                            --q-requirement y|n --q-contract y|n --q-code y|n；
                            可选 --feature <name> 显式点名归属（缺省取活跃 state，均无 = no-feature）
  --adhoc-correction        no-feature 载体：compile + lint + 架构规则 + catalog 反查
                            touched modules；报告落 framework/harness/reports/_adhoc/<ts>/

示例:
  cd framework/harness && npx ts-node harness-runner.ts --phase coding --feature home-page
  cd framework/harness && npx ts-node harness-runner.ts --phase catalog
  cd framework/harness && npx ts-node harness-runner.ts --phase glossary
  cd framework/harness && npx ts-node harness-runner.ts --phase docs
  cd framework/harness && npx ts-node harness-runner.ts --phase init --adapter generic
  cd framework/harness && npx ts-node harness-runner.ts --list

放弃当前阶段（清理 Stop hook 的状态文件）:
  cd framework/harness && npx ts-node harness-runner.ts --clear-state

跨会话恢复闭环态（framework 升级 / 新会话前）:
  cd framework/harness && npx ts-node harness-runner.ts --sync-closure --phase review --feature <feature>

修正后重验（改完 SSOT/代码/测试输入后一条命令；只重跑脚本门禁，语义不重审并如实标注）:
  cd framework/harness && npx ts-node harness-runner.ts --revalidate --feature <feature> [--from plan]

视觉量测（几何事实 + 取色；不改 ui-spec，不改 verdict）:
  cd framework/harness && npx ts-node harness-runner.ts --measure --feature <feature> [--screen <screen_id>]
`);
}

/**
 * Tier_1：若 harness 自身 npm 未安装，部分环境下顶层 import 仍可能侥幸启动；
 * 在正式进入 phase 逻辑前做确定性探测，给出可读报错或按需自动安装。
 */
function ensureHarnessTier1DepsOrExit(): void {
  const harnessRoot = __dirname;
  const marker = path.join(harnessRoot, 'node_modules', 'ts-node', 'package.json');
  if (fs.existsSync(marker)) {
    return;
  }

  if (process.env.HARNESS_AUTO_NPM_INSTALL === '1') {
    console.error('[harness] HARNESS_AUTO_NPM_INSTALL=1 → 正在 framework/harness 执行 npm install ...');
    const npmCmd = process.platform === 'win32' ? 'npm.cmd' : 'npm';
    const result = spawnSync(npmCmd, ['install'], {
      cwd: harnessRoot,
      stdio: 'inherit',
      env: process.env,
    });
    if (result.status !== 0) {
      process.exit(result.status ?? 1);
    }
    if (!fs.existsSync(marker)) {
      console.error(
        '[harness] npm install 已结束但仍未检测到 ts-node；请见 framework/skills/reference/host-harness-readiness.md'
      );
      process.exit(1);
    }
    return;
  }

  console.error(
    '[harness] Tier_1 缺失：未检测到 framework/harness/node_modules/ts-node（请先安装 harness npm 依赖）。\n' +
      '  cd framework/harness && npm install\n' +
      '  SSOT: framework/skills/reference/host-harness-readiness.md\n' +
      '  可选（自担 registry/联网策略）：HARNESS_AUTO_NPM_INSTALL=1 cd framework/harness && npx ts-node harness-runner.ts ...'
  );
  process.exit(1);
}

// --------------------------------------------------------------------------
// 主流程
// --------------------------------------------------------------------------

async function main(): Promise<void> {
  ensureHarnessTier1DepsOrExit();

  if (args.help) {
    printHelp();
    process.exit(0);
  }

  const harnessRoot = __dirname;
  if (args['execute-verifier'] && (args['request-file'] !== undefined || args['report-dir'] !== undefined || args['prepare-request']
    || args['session-ref'] !== undefined || args.target !== undefined || args['test-target'] !== undefined
    || args['sync-closure'] || args['clear-state'] || args['revalidate'] || args.measure || args.list || args['report-reconcile-only']
    || args['correction-init'] || args['adhoc-correction'] || args['force-device'])) {
    throw new Error('--execute-verifier 只执行当前已签核验，请单独调用。');
  }
  if (args['request-file'] !== undefined || args['report-dir'] !== undefined || args['prepare-request'] || args['session-ref'] !== undefined || args.target !== undefined || args['test-target'] !== undefined) {
    const detected = detectRepoLayout(harnessRoot);
    try {
      process.exitCode = await runExplicitRequest({ args, projectRoot: typeof args['project-root'] === 'string' ? path.resolve(args['project-root']) : detected.projectRoot,
        frameworkRoot: typeof args['framework-root'] === 'string' ? path.resolve(args['framework-root']) : detected.frameworkRoot });
    } catch (error) { console.error(String(error)); process.exitCode = 1; }
    return;
  }
  const layout = typeof args['project-root'] === 'string' ? inferRepoLayout(path.resolve(args['project-root'])) : detectRepoLayout(harnessRoot);
  if (args['framework-root'] && fs.realpathSync(path.resolve(args['framework-root'])) !== fs.realpathSync(layout.frameworkRoot)) throw new Error('--framework-root 与项目 layout 不一致');
  const { projectRoot, frameworkRoot: resolvedFrameworkRoot, frameworkRel, kind: layoutKind } = layout;
  if (args['execute-verifier']) {
    try {
      const phase = normalizePhaseId(String(args.phase ?? ''));
      if (!phase || typeof args.feature !== 'string' || !args.feature.trim()) throw new Error('请同时指定 --phase 与 --feature。');
      const { executeStandaloneStageVerifier } = require('./scripts/utils/standalone-stage-verifier') as typeof import('./scripts/utils/standalone-stage-verifier');
      process.exitCode = await executeStandaloneStageVerifier({ projectRoot, frameworkRoot: resolvedFrameworkRoot, feature: args.feature,
        phase, entry: __filename, argv: args, rawArgs: process.argv.slice(2) });
    } catch (error) {
      console.error('[verifier] ' + (error as Error).message);
      process.exitCode = 1;
    }
    return;
  }
  // D1 §6.4：前置条件从「必须有 run 身份」放开为「有 run 或有 feature 冻结记录」——
  // 无 run 的零设备 feature 同样不该被要求交 trace。
  if (args['report-reconcile-only'] && args.phase === 'testing' && typeof args.feature === 'string' && !args['sync-closure'] && !args['clear-state'] && !args.list) {
    const feature = args.feature; const phase = 'testing';
    const goalRunId = String(args['goal-run-id'] || process.env.MAISON_GOAL_RUN_ID || '') || undefined;
    // D1.2/D1.4：无 run 的 reconcile-only 与普通 phase 走**同一个冻结入口**——锁前置、
    // 首次冻结、候选漂移核对一次做完。绕过它就等于多一条读旧冻结范围的入口。
    const reconcileFrozen = ensureFeatureExecutionScopeFrozen({
      projectRoot, frameworkRoot: resolvedFrameworkRoot, feature, runId: goalRunId,
    });
    if (reconcileFrozen.checks.length) {
      for (const check of reconcileFrozen.checks) {
        console.error(`[harness] BLOCKER: ${check.details}`);
        if (check.suggestion) console.error(`   ↳ ${check.suggestion}`);
      }
      process.exit(1);
    }
    const { loadEffectiveExecutionScope } = require('./scripts/utils/goal-run-creation') as typeof import('./scripts/utils/goal-run-creation');
    const { hasNoTestingObligation } = require('./scripts/utils/execution-scope') as typeof import('./scripts/utils/execution-scope');
    const scope = loadEffectiveExecutionScope(projectRoot, feature, goalRunId, resolvedFrameworkRoot, phase);
    if (scope && hasNoTestingObligation(scope)) {
      const { executionScopeEvidenceIssues } = require('./scripts/utils/verify-feature-completion') as typeof import('./scripts/utils/verify-feature-completion');
      // D2: same-run evidence is not sealed yet (a revision never seals), so the terminal check is
      // skipped for THIS run only — cross-run references keep it.
      const issues = executionScopeEvidenceIssues(projectRoot, feature, scope, undefined, goalRunId, undefined, resolvedFrameworkRoot);
      console.log(JSON.stringify({ subject: 'feature', feature, phase, report_reconcile_only: true, applicability: issues.length ? 'unknown' : 'not_applicable', issues }));
      process.exit(issues.length ? 1 : 0);
    }
  }

  try {
    bindAttendedGoalContext({
      projectRoot,
      checkFamily: true,
      feature: typeof args.feature === 'string' ? args.feature : undefined,
      phase: typeof args.phase === 'string' ? args.phase : undefined,
      goalRunId: Object.prototype.hasOwnProperty.call(args, 'goal-run-id')
        ? String(args['goal-run-id'])
        : undefined,
      goalAttemptId: Object.prototype.hasOwnProperty.call(args, 'goal-attempt-id')
        ? String(args['goal-attempt-id'])
        : undefined,
      goalOwnerId: Object.prototype.hasOwnProperty.call(args, 'goal-owner-id')
        ? String(args['goal-owner-id'])
        : undefined,
      goalOwnerEpoch: Object.prototype.hasOwnProperty.call(args, 'goal-owner-epoch')
        ? String(args['goal-owner-epoch'])
        : undefined,
    });
  } catch (error) {
    console.error(`[harness] BLOCKER: ${(error as Error).message}`);
    process.exit(1);
  }
  const paths = resolvePaths(projectRoot, resolvedFrameworkRoot);
  const specLoader = new SpecLoader(projectRoot, paths.phaseRulesDir, paths.featuresDir, resolvedFrameworkRoot);
  const phaseRulesRel = path.relative(projectRoot, paths.phaseRulesDir).replace(/\\/g, '/');
  const featuresRel = path.relative(projectRoot, paths.featuresDir).replace(/\\/g, '/');

  // --list 模式
  if (args.list) {
    printAvailableSpecs(specLoader, projectRoot, phaseRulesRel, featuresRel);
    process.exit(0);
  }

  // --clear-state 模式：明确放弃当前阶段，让 Stop hook 不再以陈旧 state
  // 拦截后续 cli 会话。无条件删除：state file 本身只承载判定状态，
  // 历史 verdict / 报告落在 paths.reports_dir_pattern 解析目录，或遗留 layout 下的 framework/harness/reports。
  if (args['clear-state']) {
    handleClearState(projectRoot);
    process.exit(0);
  }

  if (args['sync-closure']) {
    if (args['report-reconcile-only']) {
      console.error('错误: --report-reconcile-only 不能与 --sync-closure 同时使用');
      process.exit(1);
    }
    const syncPhase = args.phase as Phase | undefined;
    const syncFeature = args.feature as string | undefined;
    if (!syncPhase || !syncFeature) {
      console.error('错误: --sync-closure 必须同时指定 --phase 与 --feature');
      printHelp();
      process.exit(1);
    }
    // D1.2/D1.4：`--sync-closure` 同样是**无 run 入口**——在 receipt 校验与任何早退之前，
    // 走与普通 phase 同一个冻结入口（锁前置 + 首次冻结 + 候选漂移核对）。
    const syncFrozen = ensureFeatureExecutionScopeFrozen({
      projectRoot, frameworkRoot: resolvedFrameworkRoot, feature: syncFeature,
      runId: process.env.MAISON_GOAL_RUN_ID?.trim(),
    });
    if (syncFrozen.checks.length) {
      for (const check of syncFrozen.checks) {
        console.error(`[harness] BLOCKER: ${check.details}`);
        if (check.suggestion) console.error(`   ↳ ${check.suggestion}`);
      }
      process.exit(1);
    }
    const exitCode = runSyncClosure(harnessRoot, projectRoot, syncFeature, syncPhase, resolvedFrameworkRoot);
    // Independent closure reports its result; full delivery must transfer to the shared runtime.
    if (exitCode === 0 && !hasGoalExecutionSignal()) {
      try {
        const outcome = applyFeatureScopeRevisionsThenMaybeComplete({
          projectRoot,
          frameworkRoot: resolvedFrameworkRoot,
          feature: syncFeature,
          phase: syncPhase,
          workflowTrack: resolveFeatureTrack(loadFeatureTrackDecl(projectRoot, syncFeature)),
          runId: process.env.MAISON_GOAL_RUN_ID?.trim(),
        });
        if (outcome.skippedReason === 'goal-runtime-required') console.log('   → 本次仅完成独立阶段检查；完整交付须经 goal-mode-entry --prepare-run 正式承接既有范围，再用 --next / --report-result。');
      } catch (error) {
        // 第四轮阻断 4：`--sync-closure` 出口同样「写 BLOCKER 进失败报告 + 非零退出」。
        // 这条出口的报告面就是本阶段的 script-report，用既有 writer 追加一条 BLOCKER。
        const message = (error as Error).message;
        console.error(`   ✗ feature 范围收尾失败: ${message}`);
        try {
          const reportAbs = path.join(featurePhaseReportsDir(projectRoot, syncFeature, syncPhase, resolvedFrameworkRoot), 'script-report.json');
          if (fs.existsSync(reportAbs)) {
            const report = JSON.parse(fs.readFileSync(reportAbs, 'utf8')) as { checks?: unknown[]; summary?: { verdict?: string; blockers?: number } };
            report.checks = [...(report.checks ?? []), {
              id: 'execution_scope_frozen', category: 'structure', severity: 'BLOCKER', status: 'FAIL',
              description: 'feature 级冻结范围可用且与候选一致', details: message,
              suggestion: '候选已变更而冻结范围未经修订：走既有 stale/correction 路径（harness-runner --correction-init）；不要手改冻结记录。',
            }];
            if (report.summary) { report.summary.verdict = 'FAIL'; report.summary.blockers = (report.summary.blockers ?? 0) + 1; }
            fs.writeFileSync(reportAbs, JSON.stringify(report, null, 2) + String.fromCharCode(10), 'utf-8');
          }
        } catch (writeError) {
          console.error(`   ✗ 失败报告写入失败: ${(writeError as Error).message}`);
        }
        process.exit(1);
      }
    }
    process.exit(exitCode);
  }

  // plan 07a41ec6 T8：--revalidate 只是检查执行器（不拥有阶段推进、不建第二套状态机）。
  if (args.revalidate) {
    const revFeature = typeof args.feature === 'string' ? args.feature : '';
    if (!revFeature) {
      console.error('错误: --revalidate 必须指定 --feature');
      process.exit(1);
    }
    if (process.env[REVALIDATE_ENV] === '1') {
      console.error('错误: --revalidate 不得嵌套（子进程 harness 已在重验中）');
      process.exit(1);
    }
    process.exit(
      runRevalidate(harnessRoot, projectRoot, resolvedFrameworkRoot, revFeature, typeof args.from === 'string' ? args.from : undefined),
    );
  }

  // plan 07a41ec6 T10：--measure 只承担测量（几何事实 + 取色），由 profile 的 harness/visual-measure 提供。
  if (args.measure) {
    const mFeature = typeof args.feature === 'string' ? args.feature : '';
    if (!mFeature) {
      console.error('错误: --measure 必须指定 --feature');
      process.exit(1);
    }
    const cfgForMeasure = loadFrameworkConfig(projectRoot);
    const profileForMeasure = loadResolvedProfile(projectRoot, cfgForMeasure);
    const measureModulePath = path.join(profileForMeasure.profileDir, 'harness', 'visual-measure');
    let measureModule: { runVisualMeasure?: (o: Record<string, unknown>) => number } | null = null;
    try {
      /* eslint-disable-next-line @typescript-eslint/no-require-imports */
      measureModule = require(measureModulePath) as { runVisualMeasure?: (o: Record<string, unknown>) => number };
    } catch {
      measureModule = null;
    }
    if (!measureModule?.runVisualMeasure) {
      console.error(`错误: 当前 profile（${profileForMeasure.name}）不提供 --measure（缺 harness/visual-measure 模块）`);
      process.exit(1);
    }
    process.exit(
      measureModule.runVisualMeasure({
        projectRoot,
        frameworkRoot: resolvedFrameworkRoot,
        feature: mFeature,
        screen: typeof args.screen === 'string' ? args.screen : undefined,
        specVisualSources: cfgForMeasure.spec?.visual_sources,
      }),
    );
  }

  // 修正路由命令（三问分层；feature 修正无状态无收口命令，重验走 --revalidate）
  if (args['correction-init']) {
    const requestText = String(args['correction-request'] ?? '').trim();
    if (!requestText) {
      console.error('错误: --correction-init 必须携带 --correction-request "<原始修正请求>"（fingerprint 防换题复用）');
      process.exit(1);
    }
    for (const k of ['q-requirement', 'q-contract', 'q-code'] as const) {
      const v = String(args[k] ?? '').trim().toLowerCase();
      if (v !== 'y' && v !== 'n') {
        console.error(`错误: --${k} 必须显式给 y|n（修正三问不许缺答，见 AGENTS §4.0 修正三问）`);
        process.exit(1);
      }
    }
    const yn = (k: string): boolean => String(args[k]).trim().toLowerCase() === 'y';
    process.exit(
      runCorrectionInit(projectRoot, {
        requestedFeature: (args.feature as string | undefined) ?? undefined,
        answers: {
          requirement_changed: yn('q-requirement'),
          contract_changed: yn('q-contract'),
          code_change_needed: yn('q-code'),
        },
        requestText,
        frameworkRoot: resolvedFrameworkRoot,
      }),
    );
  }
  if (args['adhoc-correction']) {
    process.exit(await runAdhocCorrection(projectRoot, harnessRoot, resolvedFrameworkRoot));
  }

  // 参数校验
  const rawPhase = args.phase as Phase | undefined;
  let feature = args.feature as string | undefined;

  if (!rawPhase) {
    const { loadEffectiveExecutionScope } = require('./scripts/utils/goal-run-creation') as typeof import('./scripts/utils/goal-run-creation');
    const scope = feature ? loadEffectiveExecutionScope(projectRoot, feature, process.env.MAISON_GOAL_RUN_ID?.trim(), resolvedFrameworkRoot) : undefined;
    const families = applicableCheckFamilies(scope ?? undefined);
    if (!families.length) {
      console.error('错误: 当前请求尚无可判定的适用检查；准备原请求范围或显式选择 --phase 检查族，不默认执行全套。');
      process.exit(1);
    }
    let failed = false;
    for (const family of families) {
      const result = spawnSync(process.execPath, [path.join(harnessRoot, 'node_modules/ts-node/dist/bin.js'), __filename,
        ...process.argv.slice(2), '--phase', family], { cwd: process.cwd(), env: process.env, stdio: 'inherit', windowsHide: true });
      if (result.status !== 0) failed = true;
    }
    process.exit(failed ? 1 : 0);
  }

  const phase =
    isLegacyPhaseId(rawPhase) || rawPhase === 'prd' || rawPhase === 'design'
      ? normalizePhaseId(rawPhase)
      : rawPhase;
  const reportReconcileOnly = Boolean(args['report-reconcile-only']);
  // plan 07a41ec6 T6：唯一显式逃生口——用户要 fresh / N 轮稳定性时强制真跑，不复用同键 run
  const forceDevice = effectiveForceDevice(Boolean(args['force-device']), { projectRoot, feature, phase });

  const fwConfigEarly = loadFrameworkConfig(projectRoot);
  let workflowSpec: WorkflowSpec;
  try {
    workflowSpec = resolveWorkflowSpec(projectRoot, {
      config: fwConfigEarly,
      workflowOverride: typeof args.workflow === 'string' ? args.workflow : undefined,
      frameworkRoot: resolvedFrameworkRoot,
    });
  } catch (err) {
    console.error(`错误: 无法解析 workflow：${(err as Error).message}`);
    process.exit(1);
  }

  const existingRunId = process.env.MAISON_GOAL_RUN_ID?.trim();
  let executionAdapter = fwConfigEarly.agent_adapter;
  if (existingRunId && feature) {
    const { loadGoalManifestFromRun } = require('./scripts/utils/goal-manifest') as typeof import('./scripts/utils/goal-manifest');
    const manifest = loadGoalManifestFromRun(projectRoot, existingRunId, { feature });
    executionAdapter = manifest.adapter?.trim() || executionAdapter;
    workflowSpec = workflowForExistingRun(workflowSpec, manifest, resolvedFrameworkRoot, projectRoot);
  }
  const phaseIds = workflowPhaseIdSet(workflowSpec);
  if (!phaseIds.has(phase)) {
    const hint = listWorkflowPhases(workflowSpec).join(', ');
    console.error(`错误: 无效的阶段 "${phase}"。当前 workflow 合法 phase: ${hint}`);
    process.exit(1);
  }

  // workflow 中 scope=global 的阶段不归属任何 feature。
  // 若用户显式传了 --feature 也尊重其值（便于在不同 staging 轮次下分别归档报告），
  // 否则使用哨兵值 GLOBAL_FEATURE_SENTINEL（= "_global"）。
  const phaseIsGlobal = isPhaseGlobalInWorkflow(workflowSpec, phase);
  for (const [flag, allowed] of Object.entries({ module: ['catalog', 'glossary', 'module-graph'], term: ['glossary'], 'package-path': ['module-graph'], path: ['docs'] })) {
    if (args[flag] !== undefined && (!phaseIsGlobal || !allowed.includes(phase) || typeof args[flag] !== 'string' || !args[flag].trim())) {
      console.error('错误: --' + flag + ' 不适用于本次阶段或值为空'); process.exit(1);
    }
  }
  if (args['package-path'] && !args.module) { console.error('错误: --package-path 需要 --module'); process.exit(1); }
  if (phaseIsGlobal) {
    if (!feature) {
      feature = GLOBAL_FEATURE_SENTINEL;
    }
  } else if (!feature) {
    console.error('错误: 必须指定 --feature 参数');
    printHelp();
    process.exit(1);
  }

  const authorToolFlags = new Set(['phase', 'p', 'feature', 'f', 'project-root', 'framework-root', 'summary', 'author-tool',
    'goal-run-id', 'goal-attempt-id', 'goal-owner-id', 'goal-owner-epoch']);
  if (args['author-tool'] && (args._.length || Object.entries(args).some(([key, value]) => key !== '_'
    && value !== undefined && value !== false && !authorToolFlags.has(key)))) {
    throw new Error('--author-tool 使用当前签发的原检查参数，不可缩小范围或覆盖工作流。');
  }
  const managedAuthorCheck = args['author-tool']
    ? beginManagedAuthorCheck({ projectRoot, feature, phase, frameworkRoot: resolvedFrameworkRoot }) : undefined;

  if (reportReconcileOnly && (phase !== 'testing' || feature === GLOBAL_FEATURE_SENTINEL)) {
    console.error('错误: --report-reconcile-only 仅适用于带 feature 的 testing 阶段');
    process.exit(1);
  }


  // D1.2（第三轮阻断 3）：**首次冻结必须早于 track 过滤**——否则 feature.yaml 里残留的
  // 冻结记录仍是唯一权威：这里不看候选自报，只是把「确立权威」这一步放到它该在的位置。
  const featureScopeFreezeChecks: CheckResult[] = [];
  const capabilityInputChecks: CheckResult[] = [];
  if (!phaseIsGlobal && feature && feature !== GLOBAL_FEATURE_SENTINEL) {
    try {
      featureScopeFreezeChecks.push(...ensureFeatureExecutionScopeFrozen({
        projectRoot, frameworkRoot: resolvedFrameworkRoot, feature,
        runId: process.env.MAISON_GOAL_RUN_ID?.trim(),
      }).checks);
    } catch (error) {
      capabilityInputChecks.push({
        id: 'execution_scope_frozen',
        category: 'structure',
        description: 'feature execution scope resolves before checker execution',
        severity: 'BLOCKER',
        status: 'FAIL',
        details: (error as Error).message,
        suggestion: '修复当前范围绑定或由其 owner 完成合法修订后重跑。',
      });
    }
  }
  // Rejected authority has no right to replace the current run's reports.
  if (featureScopeFreezeChecks.length || capabilityInputChecks.length) {
    for (const check of [...featureScopeFreezeChecks, ...capabilityInputChecks]) {
      console.error(`[${check.id}] ${check.details}\n${check.suggestion ?? ''}`);
    }
    process.exit(1);
  }
  // Authority is established before selecting this feature's legal check family.
  if (!phaseIsGlobal && feature && feature !== GLOBAL_FEATURE_SENTINEL) {
    const featureTrack = resolveFeatureTrack(loadFeatureTrackDecl(projectRoot, feature));
    const trackChain = resolvePhaseChain(workflowSpec, featureTrack);
    if (!trackChain.idSet.has(phase)) {
      console.error(
        `错误: phase "${phase}" 不在 feature "${feature}"（track=${featureTrack}）的合法集。` +
          `该 track 合法 feature phase: ${trackChain.featureOrdered.join(', ')}`,
      );
      process.exit(1);
    }
  }

  console.log(`\n🔍 Harness 验证开始: phase=${phase}, feature=${feature}\n`);

  const personalSetupExemptPhases = new Set<Phase>(['init', 'docs']);
  const initInternalGlobalRun = process.env.HARNESS_INIT_INTERNAL_GLOBAL_RUN === '1';
  const skipPersonalGateForInitInternal =
    initInternalGlobalRun && (phase === 'catalog' || phase === 'glossary');
  if (!reportReconcileOnly && !personalSetupExemptPhases.has(phase) && !skipPersonalGateForInitInternal) {
    const resolvedForGate = loadResolvedProfile(projectRoot, fwConfigEarly, resolvedFrameworkRoot);
    const placement = evaluateConfigPlacementGate(projectRoot);
    if (!placement.ok) {
      console.error(`   ✗ ${placement.message.replace(/\n/g, '\n     ')}`);
      console.error('     Step1: init UPDATE / migrate-config 清场 project personal 字段；');
      console.error(
        '     Step2: cd framework/harness && npx ts-node scripts/check-personal-setup.ts --json --ensure --phase ' +
          `${phase} --project-root <repo-root>`,
      );
      process.exit(1);
    }
    // t3-min（openspec capability-gap-preflight）：共享 preflight——缺口输出结构化
    // HARNESS_PREFLIGHT（stdout 标记行+state 持久化，goal/交互态同源可分类）+ 双出口话术；
    // 机器行为恒=非零退出，不读 stdin、不放行（07-16 事故 A：裸 console.error 让 goal 侧无从归因）。
    const preflight = runCapabilityPreflight(projectRoot, phase, resolvedForGate);
    if (!preflight.ok) {
      emitHarnessPreflightGap(projectRoot, phase, preflight);
      console.error(`   ✗ [${preflight.code}] ${preflight.message.replace(/\n/g, '\n     ')}`);
      console.error(`     ${preflight.guidance_install}`);
      console.error(`     ${preflight.guidance_stop}`);
      console.error(
        '     或修正 materialized_adapters / 物化产物；详见 framework/skills/reference/personal-setup-gate.md',
      );
      process.exit(1);
    }
  }

  if (phase === 'testing' && feature === '_adhoc') {
    console.error(
      '   ✗ 即席（ad-hoc）真机测试勿使用 harness-runner --feature _adhoc。\n' +
        '     请改用: derive-adhoc-hylyre-hint 或 adhoc-device-test --steps "…"（derive）；\n' +
        '     跑机: adhoc-device-test --bundle <id> --plan <agent写的 test-plan.hylyre.md>\n' +
        '     （CLI 内自动 ensureHylyreReady，不要求用户 pip install / 手删 .hylyre/venv）\n' +
        '     详见 framework/skills/feature/device-testing/SKILL.md Step 4.B',
    );
    process.exit(1);
  }

  const preparedExtensions = reportReconcileOnly || phase === 'extensions' ? undefined
    : preparePhaseExtensionInputs(projectRoot, resolvedFrameworkRoot, [phase], 'check');
  const resolvedProfile = loadResolvedProfile(projectRoot, fwConfigEarly, resolvedFrameworkRoot, preparedExtensions);

  // ---------------------------------------------------------------------------
  // verifier 适用性解析（plan a9d4e7c2 T1 / d2f7a9c4）——**一次解析，全员消费**
  // ---------------------------------------------------------------------------
  // 生产端不再无条件装配：Step 4（ai-prompt）与 request 生成都由 plan.mode 门控。
  // 各运行模式按同一阶段策略决定适用性。
  // 结果**不落 summary 快照**：适用性是随时可重算的判断，不是会漂移的状态。
  const verifierRuntimeCtx: RuntimeContext = {
    mode: isGoalOrchestrationEnv() || isAgentSideGoalHarness() ? 'goal' : 'interactive',
    adapter: fwConfigEarly.agent_adapter ?? 'generic',
    phase,
    workflow: fwConfigEarly.active_workflow ?? 'spec-driven',
    can_prompt_user: false,
    can_collect_usage: false,
  };
  const verifierTrack = resolveFeatureTrack(
    phaseIsGlobal ? null : loadFeatureTrackDecl(projectRoot, feature),
  );
  const verifierPlan: VerifierPlan = resolveVerifierPlan({
    phase,
    track: verifierTrack,
    runtimeMode: verifierRuntimeCtx.mode,
    policy: resolveEvidencePolicy(verifierTrack, verifierRuntimeCtx, {
      evidence_profile: fwConfigEarly.evidence_profile,
    }),
    workflowVerifierPrompt: workflowVerifierPrompt(workflowSpec, phase),
    phaseDisabledByProfile: isPhaseDisabledByProfile(phase, resolvedProfile),
  });

  // Step 1: 加载 Spec
  console.log('📋 Step 1: 加载 Spec 规约...');
  let phaseRule;
  try {
    phaseRule = specLoader.loadPhaseRule(phase);
    phaseRule = loadPhaseRuleWithOverlays(phase, phaseRule, resolvedProfile);
    console.log(`   ✓ 阶段级规约: ${phaseRulesRel}/${phase}-rules.yaml`);
    console.log(`   ✓ project_profile: ${resolvedProfile.name}${resolvedProfile.subVariant ? ` / ${resolvedProfile.subVariant}` : ''}`);
  } catch (err) {
    console.error(`   ✗ 无法加载阶段级规约: ${(err as Error).message}`);
    process.exit(1);
  }

  // Refresh derived inventory before this invocation captures its immutable input hashes.
  // Refreshing inside the coding checker would invalidate the inputs just captured by this same call.
  if (phase === 'coding' && !reportReconcileOnly && process.env.MAISON_GOAL_RUN_ID?.trim()) {
    const { componentIndexPath } = require('./config') as typeof import('./config');
    if (fs.existsSync(componentIndexPath(projectRoot))) {
      try {
        const inventory = (require('yaml') as typeof import('yaml')).parse(fs.readFileSync(componentIndexPath(projectRoot), 'utf8'));
        if (inventory?.schema_version === '1.0' && Array.isArray(inventory.components)) {
          const { refreshComponentIndex } = require('./scripts/utils/component-assets') as typeof import('./scripts/utils/component-assets');
          refreshComponentIndex(projectRoot, feature);
        }
      } catch (error) { console.warn(`组件索引未刷新，由原检查报告具体缺口：${(error as Error).message}`); }
    }
  }

  // Contract capability resolution is the one immutable pre-check report. It is
  // intentionally computed before checker execution and never receives runtime
  // build/install/run outcomes.
  let capabilityReport: CapabilityResolutionReport | undefined;
  let resolvedInputs: import('./scripts/utils/capability-resolution').ResolvedPhaseInputs | undefined;
  let factsContext: import('./scripts/utils/context-facts').FactsInvocationContext | undefined;
  if (!phaseIsGlobal && capabilityInputChecks.length === 0) {
    try {
      const explicitRequirement = Object.prototype.hasOwnProperty.call(args, 'requirement')
        || Object.prototype.hasOwnProperty.call(args, 'requirement-file');
      const capabilityInput = resolveFeaturePhaseCapabilityInput({
        frameworkRoot: resolvedFrameworkRoot,
        projectRoot,
        feature,
        phase,
        featuresDir: featuresRel,
        goalRunId: process.env.MAISON_GOAL_RUN_ID,
        goalAttemptId: process.env.MAISON_GOAL_ATTEMPT,
        explicitAdhocCases: typeof args['adhoc-cases'] === 'string' ? args['adhoc-cases'] : undefined,
      }, workflowSpec, explicitRequirement ? { requirement: args.requirement, requirementFile: args['requirement-file'] } : undefined);
      const resolution = resolveCapabilityInputs({
        frameworkRoot: resolvedFrameworkRoot,
        projectRoot,
        feature,
        phase,
        track: resolveFeatureTrack(loadFeatureTrackDecl(projectRoot, feature)),
        ...capabilityInput,
      });
      capabilityReport = resolution.report;
      if (resolution.inputs) {
        resolvedInputs = resolution.inputs;
        factsContext = capabilityInput.factsContext;
      }
    } catch (error) {
      const factsFailure = /^facts /i.test((error as Error).message);
        const factsOwner = factsFailure ? (require('./scripts/utils/repair-responsibility') as typeof import('./scripts/utils/repair-responsibility')).factsCheckRepairOwner({
          projectRoot, frameworkRoot: resolvedFrameworkRoot, feature, runId: process.env.MAISON_GOAL_RUN_ID?.trim(), currentPhase: phase }) : undefined;
      capabilityInputChecks.push({
        id: factsFailure ? 'context_exploration_facts_source_stale' : 'capability_resolution_contract',
        category: 'structure',
        description: factsFailure ? 'facts 来源与入场基线须有效' : 'feature capability contract resolves before checker execution',
        severity: 'BLOCKER',
        status: 'FAIL',
        details: (error as Error).message,
          ...(factsOwner ? { repair_owner: factsOwner } : {}),
        suggestion: factsFailure ? '按实际变化来源回首个责任阶段读源并重建 canonical facts，不只改 run_id。' : '修复 contract.yaml 的 capability/input source 声明后重跑。',
        ...(factsFailure ? { affected_files: [resolveFactsAbsPath(projectRoot, feature)] } : {}),
      });
    }
  }

  if (capabilityInputChecks.length) {
    const quickReport = generateScriptReport(harnessRoot, phase, feature, projectRoot, capabilityInputChecks, resolvedFrameworkRoot);
    const quickSummary = writeRunSummaryBase(projectRoot, quickReport, resolvedFrameworkRoot);
    printReportToConsole(quickReport, { failuresOnly: true });
    if (!phaseIsGlobal) printQuickCheckResult(projectRoot, resolvedFrameworkRoot, quickReport, quickSummary);
    process.exit(1);
  }
  const artifactInspection = phaseIsGlobal ? null : specLoader.inspectFeatureArtifacts(feature, phase, resolvedInputs);
  if (artifactInspection) {
    printFeatureArtifactInspection(projectRoot, artifactInspection, featuresRel);
    if (artifactInspection.verdict === 'missing_directory' || artifactInspection.verdict === 'path_not_directory') {
      const blocker = featureArtifactBlocker(projectRoot, artifactInspection, paths.frameworkRoot);
      const quickReport = generateScriptReport(harnessRoot, phase, feature, projectRoot, [blocker], resolvedFrameworkRoot);
      const quickSummary = writeRunSummaryBase(projectRoot, quickReport, resolvedFrameworkRoot);
      printReportToConsole(quickReport, {
        failuresOnly: Boolean(args['failures-only']) || !Boolean(args.verbose),
      });
      printQuickCheckResult(projectRoot, resolvedFrameworkRoot, quickReport, quickSummary);
      process.exit(1);
    }
  }

  // catalog/glossary 是全局阶段，不加载功能级规约
  const featureSpec = phaseIsGlobal ? { feature } : specLoader.loadFeatureSpec(feature, resolvedInputs);


  if (phaseIsGlobal) {
    console.log(`   ⊘ 全局阶段（${phase}）：跳过功能级规约加载。`);
  } else {
    if (featureSpec.contracts) {
      console.log(`   ✓ 功能级规约: ${relFeatureFile(projectRoot, feature, 'contracts.yaml')}`);
    } else {
      console.log(`   ⊘ 功能级规约: contracts.yaml 不存在 (跳过契约检查)`);
    }
    if (featureSpec.acceptance) {
      console.log(`   ✓ 功能级规约: ${relFeatureFile(projectRoot, feature, 'acceptance.yaml')}`);
    } else {
      console.log(`   ⊘ 功能级规约: acceptance.yaml 不存在 (跳过验收检查)`);
    }
  }

  // ==========================================================================
  // 普通模式设备前置（b3f7d9a2 t2）——排在 Step 2 之前，即**任何设备操作之前**
  //
  // 事故（2026-08-17 宿主）：普通模式 UT 撞上锁屏，自动解锁链从未启动。两条根因都在
  // 这里收口：① 解锁链的目标解析只认 `HARNESS_HDC_TARGET`，而普通模式没人注入它，
  // hdc 却隐式选唯一在线设备 → 解锁链"不知道对哪台动手"整体跳过；② 普通模式的
  // `device-policy --check` + 四选一只有 SKILL 文档约束，无进程级门。
  //
  // 与 goal 侧共用**同一就绪核心**（ensureDeviceReady），此处只做出口翻译：
  // 未通过 = 前脚本 fail-fast（打印 guidance + 非零退出，**不调用任何 checker/provider**）。
  // 通过则把解析到的目标经 deviceEnvFor 注入本进程 env，后续 wake/解锁/bm dump/
  // install/aa test 全链经 hdcTargetPrefix 共用同一 serial（目标只解析一次）。
  //
  // 写 process.env 与 deviceEnvFor 头注"不写全局 process.env"不冲突：那条约束防的是
  // **长驻的 goal-runner** 跨 phase/run 串 target；此处进程生命周期**就是**单个 phase。
  // ==========================================================================
  /**
   * 模拟器/未知目标的 testing 结论封顶（Step 2 之后与其它 CheckResult 一并入账）。
   * 在门这里生成、稍后 push——目标分类只有门知道，而 checks 数组要到 Step 2 才存在。
   */
  let deviceConclusionCap: CheckResult | undefined;
  const prepareDeviceExecution = async (deferred = false): Promise<CheckResult | undefined> => {
    if (!phaseRequiresDevice(phase, resolvedProfile, devicePreparationScope) || reportReconcileOnly) return undefined;
    return prepareHarnessDeviceExecution({ projectRoot, phase, deferred, onTarget: target => {
      deviceConclusionCap = buildTestingTargetKindCap(phase, target);
      if (deviceConclusionCap) console.log(`   ⚠ [device] testing 结论将被封顶（target_kind=${target.targetKind}，非 physical）`);
    } });
  };
  const devicePreparationScope = phaseIsGlobal ? undefined
    : (require('./scripts/utils/goal-run-creation') as typeof import('./scripts/utils/goal-run-creation')).resolveEffectiveScopeSource(
      projectRoot, feature, process.env.MAISON_GOAL_RUN_ID?.trim())?.scope;
  if ((phase === 'testing' || phase === 'ut') && phaseRequiresDevice(phase, resolvedProfile, devicePreparationScope) && !reportReconcileOnly) {
    const selected = selectDeviceExecutionTarget({ projectRoot, sessionId: process.env.MAISON_DEVICE_SESSION_ID ?? `harness-${phase}-${process.pid}` });
    if (selected) {
      applyFrozenDeviceEnv(process.env, selected.env);
      deviceConclusionCap = buildTestingTargetKindCap(phase, selected.target);
    } else await prepareDeviceExecution();
  } else if (phase !== 'testing' && phase !== 'ut') await prepareDeviceExecution();

  const formalUtCheck = phase === 'ut' && !!args['goal-gate-token'];
  let nativeUtInputs: Parameters<NonNullable<CheckContext['bindNativeUtInputs']>>[0] | undefined;
  let retainedAuthorReport: ScriptReport | undefined;
  let retainedUtInputs: EvidenceEntry[] | undefined;
  if (!phaseIsGlobal && !managedAuthorCheck && !forceDevice && !reportReconcileOnly && !args['skip-ui-spec'] && !args['skip-visual-handoff'] && !args['skip-visual-parity']) {
    const runId = process.env.MAISON_GOAL_RUN_ID?.trim();
    if (runId && args['goal-gate-token'] && ['coding', 'ut'].includes(phase)) {
      const device = phaseRequiresDevice(phase, resolvedProfile, devicePreparationScope) ? {
        serial: process.env.HARNESS_HDC_TARGET, targetKind: process.env.MAISON_DEVICE_TARGET_KIND,
      } : undefined;
      const retained = readRetainedManagedAuthorCheck({ projectRoot, frameworkRoot: resolvedFrameworkRoot, feature, phase, runId, device,
        ...(phase === 'ut' ? { resolvedInputs, factsContext, executionScope: devicePreparationScope } : {}) });
      retainedAuthorReport = retained?.report;
      retainedUtInputs = retained?.utInputs;
    }
    const reused = formalUtCheck ? null : readReusableCheckResult({ projectRoot, feature, phase, frameworkRoot: resolvedFrameworkRoot,
      runId: process.env.MAISON_GOAL_RUN_ID?.trim(), resolvedInputs, factsContext,
      deviceRequired: phaseRequiresDevice(phase, resolvedProfile) || phaseHasNativeExecution(phase, resolvedProfile) });
    if (reused && !hasChangedVerifierMaterialInputs({ projectRoot, feature, phase, resolvedInputs, factsContext,
      runId: process.env.MAISON_GOAL_RUN_ID?.trim(), frameworkRoot: resolvedFrameworkRoot, summary: reused.summary,
      checkFiles: verifierPlan.mode === 'enabled' })) {
      const feedback = preparePhaseRepairFeedback({ projectRoot, feature, phase, frameworkRoot: resolvedFrameworkRoot,
        goalRunId: process.env.MAISON_GOAL_RUN_ID?.trim(), resolvedInputs });
      const currentResult = feedback?.repairCandidates === undefined ? reused
        : { ...reused, summary: { ...(reused.summary as HarnessRunSummary), repair_candidates: feedback.repairCandidates } };
      const disposition = feedback?.disposition ?? resolveCurrentDisposition(readCurrentDispositionInput({ projectRoot, feature, frameworkRoot: resolvedFrameworkRoot,
        chain: [phase], runId: process.env.MAISON_GOAL_RUN_ID?.trim(), currentResults: [currentResult] }));
      if (!phaseCompletionProblems(disposition, [phase]).some(problem => problem.phase === phase && problem.id === 'lineage_fresh' && problem.action === 'verify')) {
        const summary = reused.summary as HarnessRunSummary;
        console.log(`CHECK_RESULT reused=${path.join(featurePhaseReportsDir(projectRoot, feature, phase, resolvedFrameworkRoot), 'script-report.json')}`);
        printStableSummary(summary, currentCompletionEvaluation({ projectRoot, feature, frameworkRoot: resolvedFrameworkRoot,
          chain: [phase], runId: process.env.MAISON_GOAL_RUN_ID?.trim(), currentResults: [currentResult] }, disposition));
        console.log(buildNextLine(summary, phase, feature, { currentDisposition: disposition,
          outerGoalRerun: outerGoalHarnessWillRerun(projectRoot, feature) }));
        process.exit(phaseCompletionProblems(disposition, [phase]).length ? 1 : 0);
      }
    }
  }

  let projectScope: ReturnType<typeof resolveExecutionScope> | undefined;
  if (phaseIsGlobal) {
    projectScope = resolveExecutionScope({ request: { completion_target: 'request', requested_results: [phase + ':' + (args.module ?? args.term ?? args.path ?? 'project')], requested_phases: [phase] }, facts: [], contract_fingerprints: [] }, workflowSpec);
    console.log('本次项目请求范围: ' + JSON.stringify(projectScope));
  }

  // Step 2: 运行脚本 Harness
  console.log('\n🔧 Step 2: 运行脚本 Harness...');
  const fwConfig = fwConfigEarly;
  const vhMode = fwConfig.spec?.visual_handoff_enforcement as
    | 'strict'
    | 'warn'
    | 'reachable'
    | 'off'
    | undefined;
  const uiSpecMode = fwConfig.spec?.ui_spec_enforcement as typeof vhMode;
  const vpMode = fwConfig.coding?.visual_parity_enforcement as typeof vhMode;
  // E2：能力钳制——全局阶段（catalog/glossary/docs）不涉及 feature UI，固定 semantic_layout
  // 不钳制；feature 阶段按 mmProbe.supported（视觉能力）+ profile OCR 就绪度钳制 desired→effective，
  // 单点收口：全部 19 处 isPixel1to1/fidelityTarget 消费面只读 context.fidelityTarget（此处赋的
  // 有效档位），零改动自动随能力降级（capture_completeness_external 等 pixel 分支天然降 WARN）。
  // plan f6b2d9a4 v5/v7：fidelity-intent.json 为三轴唯一 SSOT（initializer 首产）——
  // 在场时 selected 档位/素材轴以 SSOT 为准（spec.md Visual Handoff 仅为投影，由
  // check-spec 复核一致性）；缺失（legacy/未初始化）回落投影解析。capability 输入
  // snapshot 优先（v3 P1-4 同源），live policy meet 仍参与（blind-safe 降级只收紧不放宽）。
  const fidelityFields = resolveHarnessFidelityContextFields({
    projectRoot,
    frameworkRoot: resolvedFrameworkRoot,
    feature,
    adapter: executionAdapter,
    profileDir: resolvedProfile.profileDir,
    phaseIsGlobal,
  });
  const context: CheckContext = {
    gateDeadlineMs: readGoalGateDeadlineMs(),
    ...(phase === 'ut' ? {
      bindNativeUtInputs: inputs => { nativeUtInputs = inputs; },
    } : {}),
    prepareDeviceExecution: () => prepareDeviceExecution(true),
    module: args.module, term: args.term, packagePath: args['package-path'], docPath: args.path,
    resolvedInputs,
    factsContext,
    phase,
    feature,
    projectRoot,
    phaseRule,
    featureSpec,
    adapter: typeof args.adapter === 'string' ? args.adapter : undefined,
    visualHandoffEnforcement: vhMode,
    uiSpecEnforcement: uiSpecMode,
    visualParityEnforcement: vpMode,
    specVisualSources: fwConfig.spec?.visual_sources,
    docsCommitted: fwConfig.paths.docs_committed ?? false,
    skipVisualHandoff: Boolean(args['skip-visual-handoff']),
    reportReconcileOnly,
    forceDevice,
    skipUiSpec: Boolean(args['skip-ui-spec']),
    skipVisualParity: Boolean(args['skip-visual-parity']),
    ...fidelityFields,
    frameworkRoot: resolvedFrameworkRoot,
    frameworkRel,
    harnessRoot,
    layoutKind,
    resolvedProfile,
  };

  // 记录本次 harness 运行起点的 commit，供 ut_no_src_mutation 等规则使用
  // （注意：HEAD 是当前已提交状态；UT 阶段未提交的改动会被 git diff 检测到）
  recordStartCommit(harnessRoot, phase, feature, projectRoot, resolvedFrameworkRoot);

  // 阶段状态机：标记 running，供 Stop hook 在 agent 想结束消息时判断
  // "当前是否处于阶段流程中"。harness 跑完后会再次更新 verdict / blocker_count；
  // Stop hook 以磁盘 summary.closure_status=closed 为准；state 仅作运行中提示。
  mergeAndWritePhaseState(projectRoot, workflowSpec, {
    phase,
    feature,
    status: 'running',
    started_at: new Date().toISOString(),
  });

  const hookOpts = {
    enabled: fwConfig.lifecycle_hooks_enabled !== false,
    timeoutMs: 30000,
  };
  const lifecycleFragments: string[] = [];

  async function emitLifecycle(
    event: HookEventName,
    extra?: Partial<Pick<HookDispatchPayload, 'checkScript' | 'violation'>>,
  ): Promise<CheckResult[]> {
    if (reportReconcileOnly) {
      // T7：report-only 的输入闭包只允许既有 testing artifacts；即使工程声明了
      // lifecycle hook，也不能让任意 .mjs 在 no-device 重算中启动子进程或改写状态。
      return [];
    }
    const { promptFragments, hookCheckResults } = await dispatchLifecycleHooks(
      harnessRoot,
      event,
      {
        projectRoot,
        phase: phase as Phase,
        feature: feature as string,
        resolvedProfileName: resolvedProfile.name,
        hookEvent: event,
        ...extra,
      },
      resolvedProfile,
      hookOpts,
    );
    lifecycleFragments.push(...promptFragments);
    return hookCheckResults;
  }

  let checks: CheckResult[] = [...capabilityInputChecks];
  if (retainedAuthorReport) {
    checks = retainedAuthorReport.checks;
    console.log('CHECK_RESULT retained_author_tool=' + phase);
  } else {
    if (projectScope) checks.push({ id: 'project_request_scope', category: 'structure', severity: 'MINOR', status: 'PASS', description: '本次项目请求范围（不代表校验通过）', details: JSON.stringify(projectScope), structured: { execution_scope: projectScope } });
    // P0-7②：进程预加载注入自检（file-drift 对进程注入无感，须独立防线）。
    checks.push(...runProcessIntegrityPreflight({ projectRoot, harnessDir: harnessRoot }));
    checks.push(...(await emitLifecycle('pre_phase')));
    checks.push(...(await emitLifecycle('pre_check', { checkScript: `check-${phase}.ts` })));
    checks.push(...checkExtensionManifest(resolvedProfile.extensionBundle));
    checks.push(...checkExtensionBindingProduces({
      bundle: resolvedProfile.extensionBundle,
      projectRoot,
      phase,
      at: FEATURE_AUTHOR_AT,
    }));
    checks.push(...checkExtensionBindingProduces({
      bundle: resolvedProfile.extensionBundle,
      projectRoot,
      phase,
      at: FEATURE_VERIFY_AT,
    }));

    // P0-2（plan d9b4f7e2 复审）：spec-loader 形状留痕升结构化 FAIL——归一化只防崩溃，
    // "modules: {} 被归空后某门禁安静 PASS"属静默洗形状，此处兜底拦截（agent 可修：
    // details 给期望形状与最小样例）。
    if (context.featureSpec.shape_issues?.length) {
      checks.push({
        id: 'feature_spec_shape',
        category: 'structure',
        description: 'contracts/acceptance/use-cases 集合字段与根节点形状合法',
        severity: 'BLOCKER',
        status: 'FAIL',
        details: context.featureSpec.shape_issues.join('\n'),
        suggestion: '按 details 中的最小合法样例修正对应 YAML 字段形状后重跑；这是产物形状问题（agent 可修），非框架缺陷。',
      });
    }

    checks.push(
      ...(isPhaseDisabledByProfile(phase, resolvedProfile)
        ? [
            {
              id: 'phase_disabled_by_profile',
              category: 'structure' as const,
              description: `阶段 ${phase} 已由 project_profile 禁用（跳过脚本规则集）`,
              severity: 'MINOR' as const,
              status: 'SKIP' as const,
              details: `profile=${resolvedProfile.name}，参见 framework/profiles/${resolvedProfile.name}/profile.yaml phases_disabled`,
            },
          ]
        : await runScriptHarness(harnessRoot, context)),
    );

    checks.push(...(await emitLifecycle('post_check', { checkScript: `check-${phase}.ts` })));

    // 设备目标分类导致的 testing 结论封顶：与 checker 事实同账，参与 violations/报告/退出码。
    // 由入口设备门产出（只有它知道 target_kind），不依赖 agent 自报。
    if (deviceConclusionCap) checks.push(deviceConclusionCap);

    const violations = checks.filter(
      c => c.status === 'FAIL' && (c.severity === 'BLOCKER' || c.severity === 'MAJOR'),
    );
    for (const v of violations) {
      checks.push(
        ...(await emitLifecycle('on_violation', {
          violation: { ruleId: v.id, severity: v.severity, details: v.details ?? '' },
        })),
      );
    }

    checks.push(...(await emitLifecycle('pre_verifier')));
    checks.push(...(await emitLifecycle('on_context_load')));
    checks.push(...(await emitLifecycle('post_verifier')));
    checks.push(...(await emitLifecycle('post_phase')));

    if (capabilityReport) {
      // Capability-owned CheckResults are the sole materialization of the immutable
      // pre-check report. Runtime checker facts remain separate; duplicate IDs prove
      // a checker attempted to contradict the contract and fail consumption.
      checks.push(...capabilityResolutionChecks(capabilityReport));
      assertCapabilityConsumption(capabilityReport, checks);
    }
  }

  // Step 3: 生成脚本报告
  console.log('\n📊 Step 3: 生成脚本报告...');
  const scriptReport = retainedAuthorReport ?? generateScriptReport(harnessRoot, phase, feature, projectRoot, checks, resolvedFrameworkRoot, capabilityReport);
  // plan f7045213 §5：阶段结论在内存求值一次，控制台、verifier 资格、合并报告与 summary 写入器共用。
  const scriptPhaseVerdict = resolvePhaseVerdict(projectRoot, scriptReport, resolvedFrameworkRoot);
  printReportToConsole(scriptReport, {
    failuresOnly: Boolean(args['failures-only']) || !Boolean(args.verbose),
    verdict: scriptPhaseVerdict.verdict,
  });

  // Step 4/5：组装 AI prompt + 合并报告。
  // 这两步发生在 Step 3（script-report.json 已落盘）之后，若裸调用崩栈会造成
  // "磁盘 PASS + 控制台崩栈" 的错位假 PASS。因此统一捕获：任何崩栈都回写
  // script-report.json 为 FAIL（并清理 ai-prompt.md / merged-report.md 残留）。
  const reportDirRel = relFeaturePhaseReportsDir(projectRoot, feature, phase, paths.frameworkRoot);
  let finalReport = scriptReport;

  // Step 4 门控（plan a9d4e7c2 T1 阶梯 + plan 3a7f9c12 D1 窄例外）：资格由
  // `canProduceVerifierRequest` 单点求解，writer 侧复核同一函数。
  //   · adapter 无审查员 → 已在 plan 侧判 disabled（如实披露、不阻断），零产物；
  //   · disabled → 缺席即为零：不装配、不生成 request/subject。磁盘上可能还留着上一代
  //     enabled 时的产物——不清理、也不因它们复活能力（当前是否启用只由本次解析决定）；
  //   · 脚本非 PASS → **默认**仍不产出调用面（留一份"看起来可以调用"的 prompt 只会诱导
  //     违规调用）；唯二例外是 D1 已复现的两类可诊断产品失败（review 负面裁决、UT 真实
  //     断言失败），它们的回修候选本就依赖 verifier 逐条确认，不放行就只能原地重试到耗尽。
  //     产品 verdict/closure 一律不变——诊断不是通过。
  // plan 07a41ec6 T7：审前材料视图——subject 按它寻址（不再按 ai-prompt.md 字节）。
  let verifierMaterial: VerifierMaterialView | null = null;
  // plan 33784ed1 §3：目标简报现算一次，verifier 提示词、材料摘要与控制台收尾同源消费。
  const goalBrief = !phaseIsGlobal && feature !== GLOBAL_FEATURE_SENTINEL ? assembleGoalBrief(projectRoot, feature) : null;
  const verifierEligibility = resolveVerifierRequestEligibility(verifierPlan.mode, scriptPhaseVerdict);
  const verifierProductionAllowed = verifierEligibility.allowed;
  if (!verifierProductionAllowed) {
    const why = verifierPlan.mode === 'enabled' ? verifierEligibility.reason : verifierPlan.message;
    console.log(`🤖 Step 4: 跳过 AI Harness prompt 装配 —— ${why}`);
  } else {
    try {
      // Step 4: 组装 AI prompt
      console.log('🤖 Step 4: 组装 AI Harness prompt...');
      // Test hook：用于验证 Step 4 崩栈回写链路，仅自动化验证场景使用
      if (process.env.HARNESS_FORCE_STEP4_FAIL) {
        throw new TypeError('relativePath.endsWith is not a function (simulated by HARNESS_FORCE_STEP4_FAIL)');
      }
      const assembled = assembleVerifierPhasePrompt(harnessRoot, layout, specLoader, context, scriptReport, {
        phaseIsGlobal, phaseIssues: scriptPhaseVerdict.phaseIssues ?? null, resolvedProfile, lifecycleFragments, goalBrief,
        verifierPromptRel: verifierPlan.verifier_prompt ?? undefined,
        repairDiagnosis: verifierEligibility.kind === 'repair_diagnosis'
          ? { failedCheckIds: verifierEligibility.diagnosticCheckIds, reason: verifierEligibility.reason } : undefined,
      });
      verifierMaterial = assembled.material;
      console.log(`   ✓ AI prompt 已写入 ${reportDirRel}/ai-prompt.md`);
    } catch (err) {
      const e = err as Error;
      console.error(`   ✗ Step 4 组装 AI Harness prompt 失败: ${e.message}`);
      finalReport = failScriptReportWithFatalError(scriptReport, 'assemble_ai_prompt', e, resolvedFrameworkRoot,
        e instanceof VerifierPreimagesUnavailable ? 'verification_evidence_gap' : undefined);
    }
  }

  if (finalReport === scriptReport) {
    try {
      // Step 5: 合并报告（仅当 Step 4 成功时才执行）
      console.log('\n📝 Step 5: 生成合并报告...');
      const aiReportPath = args['ai-report'];
      let aiReportContent: string | undefined;
      if (aiReportPath && fs.existsSync(aiReportPath)) {
        aiReportContent = fs.readFileSync(aiReportPath, 'utf-8');
        console.log(`   ✓ 读取 AI 报告: ${aiReportPath}`);
      }

      generateMergedReport(harnessRoot, projectRoot, phase, feature, scriptReport, aiReportContent, resolvedFrameworkRoot, scriptPhaseVerdict.verdict);
      console.log(`   ✓ 合并报告已写入 ${reportDirRel}/merged-report.md`);
    } catch (err) {
      const e = err as Error;
      console.error(`   ✗ Step 5 生成合并报告失败: ${e.message}`);
      finalReport = failScriptReportWithFatalError(scriptReport, 'generate_merged_report', e, resolvedFrameworkRoot);
    }
  }

  // 阶段状态机：先落 base summary，再由 check-receipt 按 summary/verifier/policy 尝试 finalize。
  // receipt 只在 summary closed 后 best-effort 投影，不是输入或 Stop 判据。
  let nextDisposition: CurrentDisposition | undefined;
  const onCurrentDisposition = (disposition: CurrentDisposition | undefined): void => { nextDisposition = disposition; };
  let baseSummary = writeRunSummaryBase(projectRoot, finalReport, resolvedFrameworkRoot, {
    onCurrentDisposition,
    resolvedInputs,
    factsContext,
    verifierPlan,
    verifierMaterial,
    // Step 4/5 崩栈时 finalReport 已换成致命失败报告，writer 按报告身份核对后自行重算。
    phaseVerdict: scriptPhaseVerdict,
  });
  const publishCheckEvidence = (summary: HarnessRunSummary) => {
    try {
      const runId = process.env.MAISON_GOAL_RUN_ID?.trim() || summary.run_id?.trim();
      const requirementSha = currentRequirementEvidenceSha({ projectRoot, feature, runId, resolvedInputs });
      if (runId && requirementSha === null) throw new Error(`当前run无法绑定原始需求血缘（run=${runId}）`);
      const evidence = resolvePhaseEvidenceManifest({ projectRoot, feature, phase,
        frameworkRoot: resolvedFrameworkRoot, resolvedInputs, factsContext, deviceTestEvidence: context.deviceTestEvidence,
        requirementSha, extraInputs: retainedUtInputs?.map(entry => entry.path)
          ?? [...executedEvidenceInputs(projectRoot, feature, phase, resolvedFrameworkRoot), ...(nativeUtInputs?.paths ?? [])] });
      if (retainedUtInputs) retainUtExecutionInputs(evidence, retainedUtInputs);
      else nativeUtInputs?.assertCurrent(evidence.inputs);
      const published = writePhaseEvidenceManifest(projectRoot, evidence);
      return { manifestSha256: published.sha256, stablePaths: evidence.inputs.map(entry => entry.path) };
    } catch (error) {
      console.warn(`检查原结果已保留；输入/证据绑定未完成，不能复用或据此签完成：${String(error)}`);
      return undefined;
    }
  };
  const closureTrack = resolveFeatureTrack(loadFeatureTrackDecl(projectRoot, feature));
  // adjudicated-repair-loop P0 宿主回放：goal-runner 只有等本 gate 子进程返回后，才能从
  // script-report.json 读取 uncertain/disputed 信号。full track 若在这里先验 receipt 并关环，
  // 外层随后 halt 会形成 PASS/closed + WAITING 的矛盾权威态。现有 gate 标志即所有权边界：
  // 子进程只落 base summary；外层 goal-runner 完成裁决后独占 receipt validation/finalization。
  const deferFullClosureToGoalRunner =
    !phaseIsGlobal &&
    closureTrack === 'full' &&
    hasGoalExecutionSignal();
  const passEvidence = !phaseIsGlobal && !deferFullClosureToGoalRunner && baseSummary.verdict === 'PASS'
    ? publishCheckEvidence(baseSummary) : undefined;
  const receiptValidation =
    phaseIsGlobal || deferFullClosureToGoalRunner
      ? null
      : tryValidateReceipt(harnessRoot, projectRoot, phase, feature);
  let runSummary: HarnessRunSummary = baseSummary;
  let closureFinalized = false;
  if (
    !phaseIsGlobal &&
    !deferFullClosureToGoalRunner &&
    closureTrack === 'full' &&
    baseSummary.verdict === 'PASS' &&
    (phase !== 'ut' || passEvidence) &&
    receiptValidation?.status === 'passed'
  ) {
    try {
      const finalized = finalizePhaseClosure({
        resolvedInputs,
        factsContext,
        projectRoot,
        frameworkRoot: resolvedFrameworkRoot,
        feature,
        phase,
        blockerCount: baseSummary.blocker_count,
        persistPhaseState: () =>
          syncPhaseStateOnReceiptPassStrict(
            projectRoot,
            feature,
            phase,
            receiptValidation,
            {
              blocker_count: baseSummary.blocker_count,
              frameworkRoot: resolvedFrameworkRoot,
            },
          ),
      });
      runSummary = finalized.summary;
      closureFinalized = true;
    } catch (err) {
      const e = err as Error;
      console.error(`   ✗ closure finalization 失败: ${e.message}`);
      finalReport = failScriptReportWithFatalError(
        finalReport,
        'closure_finalization',
        e,
        resolvedFrameworkRoot,
      );
      baseSummary = writeRunSummaryBase(projectRoot, finalReport, resolvedFrameworkRoot, {
        onCurrentDisposition,
        resolvedInputs,
        factsContext,
        verifierPlan,
        verifierMaterial,
      });
    }
  }
  if (!closureFinalized) {
    mergeAndWritePhaseState(projectRoot, workflowSpec, {
      phase,
      feature,
      status: 'harness_finished',
      last_run_at: new Date().toISOString(),
      verdict: baseSummary.verdict,
      blocker_count: baseSummary.blocker_count,
      receipt: receiptValidation,
    });
    runSummary = patchRunSummaryClosure(
      projectRoot,
      finalReport,
      baseSummary,
      receiptValidation,
      resolvedFrameworkRoot,
      onCurrentDisposition,
    );
  }
  // The final open summary remains bound to the result for standalone receipt sync and managed handback.
  const openCheckEvidence = phaseIsGlobal || closureFinalized ? undefined : publishCheckEvidence(runSummary);
  const authorToolEvidence = managedAuthorCheck ? openCheckEvidence : undefined;
  if (!phaseIsGlobal) {
    const currentResults = [{ phase, summary: runSummary, checks: finalReport.checks, resolvedInputs }];
    nextDisposition = resolveCurrentDisposition(readCurrentDispositionInput({ projectRoot, frameworkRoot: resolvedFrameworkRoot,
      feature, chain: [phase], runId: process.env.MAISON_GOAL_RUN_ID?.trim(), currentResults }));
    printStableSummary(runSummary, currentCompletionEvaluation({ projectRoot, frameworkRoot: resolvedFrameworkRoot,
      feature, chain: [phase], runId: process.env.MAISON_GOAL_RUN_ID?.trim(), currentResults }, nextDisposition));
  } else if (args.summary || args['failures-only']) printStableSummary(runSummary);

  if (!phaseIsGlobal && feature !== GLOBAL_FEATURE_SENTINEL) {
    assessAndRenderNextStep({
      projectRoot,
      frameworkRoot: resolvedFrameworkRoot,
      feature,
      phase,
      // b3e8d4c7 t3：判的是"在不在 goal run 里"，**不是**"是不是 agent 侧"。
      // 自检与外层 gate 均为 goal CLI；正式收口由 runtime 负责。
      // 用既有并集，不新造谓词。
      mode: isGoalOrchestrationEnv() || isAgentSideGoalHarness() ? 'goal_mode' : 'manual',
      status: `${runSummary.verdict}/${runSummary.closure_status ?? 'open'}`,
    });
  }
  // review-fix 轮3（codex P2-2）：账本落盘失败在交互态也 fail-closed——ledger 是熔断与
  // 校准的持久化基础，写失败不得以 exit 0 溜走（goal 态另有 summary 消费路径双保险）。
  if (runSummary.visual_round?.disposition === 'append_failed') {
    console.error('\n  ❌ 视觉轮次账本落盘失败（append_failed）——本轮评估未持久化，按失败退出（修复磁盘/权限后重跑）。');
    process.exit(1);
  }

  // 最终结果
  console.log('\n' + '='.repeat(60));
  // plan f7045213 §5：最终控制台与退出码读最后一次写入的 summary（共享结论），不读脚本报告的 legacy 结论。
  const outerGoalRerun = outerGoalHarnessWillRerun(projectRoot, String(feature));
  if (runSummary.verdict === 'PASS') {
    console.log('  ✅ 脚本 Harness 检查通过');
    for (const line of buildPassGuidanceLines(runSummary, verifierPlan, phase, String(feature), outerGoalRerun)) {
      console.log(line);
    }
  } else if (runSummary.verdict === 'INCOMPLETE') {
    // plan a9d4e7c2 P1-3：INCOMPLETE 不止"设备不可用"一种成因。统一渲染机器投影
    // next_action，不再把所有 INCOMPLETE 硬解释成设备问题。
    console.log('  ⚠️  脚本 Harness 部分就绪（INCOMPLETE）');
    console.log(`  ➡️  next_action = ${runSummary.next_action}`);
  } else {
    const runnerFailed = finalReport.checks.some(c => c.id.startsWith('runner_') && c.status === 'FAIL');
    if (runnerFailed) {
      console.log(`  ❌ Harness runner 执行异常 (详见 ${reportDirRel}/script-report.json)`);
      console.log('  🔧 请修复 runner_*_failed 报告项后重新运行');
    } else {
      console.log(`  ❌ 脚本 Harness 检查未通过 (${runSummary.blocker_count} BLOCKER)`);
      if (!nextDisposition) console.log('  🔧 请修复 BLOCKER 项后重新运行');
    }
  }
  console.log(
    `  ${buildNextLine(runSummary, phase, String(feature), {
      outerGoalRerun,
      currentDisposition: nextDisposition,
      responsibility: { projectRoot, frameworkRoot: resolvedFrameworkRoot, feature: String(feature), runId: runSummary.run_id },
    })}`,
  );
  // plan 33784ed1 §3.3：普通模式执行者的目标简报送达点——只打印"明确不做"与"已裁决的冲突"，两栏都空不打印。
  const consoleBrief = goalBrief ? renderGoalBrief(goalBrief, { sections: CONSOLE_BRIEF_SECTIONS }) : '';
  if (consoleBrief) console.log(`\n${consoleBrief}\n`);
  console.log('='.repeat(60) + '\n');

  // D1.2（第四轮阻断 4）：收尾失败已写进失败报告，退出码也必须非零——只打印会让
  // 脚本调用方以 exit 0 溜过去。
  const exitCode = nextDisposition ? phaseCompletionProblems(nextDisposition, [phase]).length ? 1 : 0 : runSummary.verdict !== 'PASS' ? 1 : 0;
  if (managedAuthorCheck && authorToolEvidence) {
    const { readCurrentCheckObservation } = require('./scripts/utils/verify-feature-completion') as typeof import('./scripts/utils/verify-feature-completion');
    const observation = readCurrentCheckObservation({ projectRoot, feature, frameworkRoot: resolvedFrameworkRoot, phase, runId: managedAuthorCheck.actor.run_id });
    const inputs = phase === 'ut' ? observation.publishedInputs : observation.inputs;
    if (inputs) finishManagedAuthorCheck(managedAuthorCheck, { ...authorToolEvidence, exitCode, verdict: runSummary.verdict, inputs, ...(process.env.HARNESS_HDC_TARGET ? {
      device: { serial: process.env.HARNESS_HDC_TARGET ?? null, target_kind: process.env.MAISON_DEVICE_TARGET_KIND ?? null,
        session_id: process.env.MAISON_DEVICE_SESSION_ID ?? null },
    } : {}) });
  }
  process.exit(exitCode);
}

/**
 * t1（plan f7a3d9c2）：消费 check 的 visual_diff 结构化 payload——runner 侧追加轮次账本
 * （check 只读判定、runner 写：账本与判定文件的红线切分），并生成 summary.visual_round
 * 回执（goal-runner 写入 events.jsonl 做 integrity 对账）。
 * disposition=duplicate：不追加，但**同样回传重放后的 decision**（rev5：agent 自跑首检
 * fuse 后，外层 gate 必须仍能看到 no_progress_fuse）。
 */
export function consumeVisualRoundPayload(
  projectRoot: string,
  report: ScriptReport,
): HarnessRunSummary['visual_round'] | undefined {
  for (const c of report.checks) {
    const s = c.structured as { kind?: string; round?: VisualRoundEvaluation } | undefined;
    if (!s || s.kind !== 'visual_diff' || !s.round) continue;
    // goal 自检与外层 gate CLI 均写 journal；runtime 在 gate 前后顺序收编。
    // 独立无 goal CLI 保留直写，旧 gate flag 不再授予正式写者职责。
    // b7e4d2a9 Todo3：判定统一走共享谓词（对现状是超集收紧——HEADLESS/ATTEMPT-only
    // 形态也走 journal，语义一致；check-spec attestation 同谓词，永不再分叉）。
    const isGoalAgentSide = isAgentSideGoalHarness();
    if (isGoalAgentSide && s.round.disposition === 'appended' && !s.round.row.attempt_id) {
      return { loop_id: s.round.row.loop_id, disposition: 'append_failed' } as HarnessRunSummary['visual_round'];
    }
    if (isGoalAgentSide && s.round.disposition === 'appended' && s.round.row.attempt_id) {
      try {
        const row = s.round.row;
        const rowAttemptId = row.attempt_id as string; // 外层已判真值
        appendJournalProposal(
          intermediateRoundsJournalPath(
            projectRoot,
            report.feature,
            (process.env.MAISON_GOAL_RUN_ID ?? row.goal_run_id ?? 'unknown-run').trim(),
          ),
          {
            attemptId: rowAttemptId,
            roundInput: {
              loopId: row.loop_id,
              attemptId: rowAttemptId,
              goalRunId: row.goal_run_id ?? null,
              buildFingerprint: row.build_fingerprint,
              screensHash: row.screens_hash,
              defectFingerprints: row.defect_fingerprints,
              sourceFailHitIds: row.source_fail_hit_ids,
              sourceWarnIds: row.source_warn_ids,
              fingerprintable: row.fingerprintable,
              awaitHumanOnly: row.await_human_only,
              actionableResidual: row.actionable_residual,
            },
            claimed: {
              base_state_hash: row.base_state_hash,
              row_hash: row.row_hash,
              fused: s.round.decision.fused,
            },
            // plan d8c5f3a7 T2：传**评估时刻**（row.at 即算出 claimed.row_hash 时用的 at）。
            // 此前不传 → appendJournalProposal 用 new Date() 重打，与 claimed 不同源；
            // at 参与 row_hash 不参与 base_state_hash，runner 重放遂得「base 全对、
            // fused 全对、row 全错」→ 被判篡改 halt（2026-07-24 事故直接死因）。
            at: row.at,
          },
        );
        console.log('   [visual-rounds] goal 态中间轮已写 journal proposal（runner 收编后入正式账本）');
        return {
          loop_id: row.loop_id,
          attempt: row.attempt_id,
          row_hash: row.row_hash,
          disposition: 'journaled',
          decision: s.round.decision,
        } as HarnessRunSummary['visual_round'];
      } catch (e) {
        console.warn(`   ⚠ [visual-rounds] journal 写入失败（${(e as Error).message}）——按 append_failed 上报`);
        return { loop_id: s.round.row.loop_id, attempt: s.round.row.attempt_id, disposition: 'append_failed' } as HarnessRunSummary['visual_round'];
      }
    }
    // review-fix（codex P1-2）：commitVisualRound 落盘失败返回 disposition=append_failed
    // （无 row_hash）——如实进 summary，goal-runner 据此 fail-closed halt；绝不在写失败后
    // 仍宣称 appended（末轮无下次对账兜底）。
    const receipt = commitVisualRound(visualRoundsLedgerPath(projectRoot, report.feature), s.round);
    if (receipt.disposition === 'append_failed') {
      console.warn('   ⚠ [visual-rounds] 账本追加失败——已按 append_failed 上报（goal 态将 fail-closed halt）');
    }
    return receipt;
  }
  return undefined;
}

/**
 * D1（plan 3a7f9c12）：request 生产资格的**唯一求解点**——Step 4 门控与
 * `writeRunSummaryBase` 的 writer 复核共用它，两处输入必须一致。
 *
 * `has_blocked` / `report_validity` 复用 `deriveSummaryVerdictLattice` 的既有纯投影
 * （不再运行 provider、不另算一套）；lattice 是纯函数，算两次的代价可忽略，换来的是
 * "Step 4 允许装配、writer 却判不许签发"这类错位不可能发生。
 */
function resolveVerifierRequestEligibility(
  planMode: VerifierPlan['mode'] | undefined,
  phaseVerdict: PhaseVerdict,
): VerifierRequestEligibility {
  const { report, lattice } = phaseVerdict;
  return canProduceVerifierRequest({
    planMode: planMode ?? 'disabled',
    phase: report.phase,
    scriptVerdict: phaseVerdict.verdict,
    checks: report.checks,
    reportValidity: lattice.report_validity,
    hasBlockedCapability: lattice.has_blocked,
    currentAxes: Object.fromEntries(Object.entries(lattice.quality_axes).map(([name, axis]) => [name, { ...axis,
      resolution: axis.resolution ? { ...axis.resolution, owner: axis.resolution.owner ?? undefined, retry_phase: axis.resolution.retry_phase ?? undefined } : undefined }])),
    upstreamDiagnosis: phaseVerdict.phaseIssues,
    parseClassificationFromDetails: extractFailureClassification,
  });
}

/**
 * plan f7045213 §5：阶段结论的**唯一计算处**——既有质量格与有效结论函数在内存求值一次。
 * 不先读磁盘。结果绑定到它所求值的那份报告对象：报告被致命失败替换后必须重算。
 * 脚本报告里的 legacy 结论字段保留，供旧产物读取与设备外部阻塞判据使用。
 */
export interface PhaseVerdict {
  phaseIssues?: PhaseRepairIssues | null;
  report: ScriptReport;
  verdict: 'PASS' | 'FAIL' | 'INCOMPLETE';
  legacy: 'PASS' | 'FAIL' | 'INCOMPLETE';
  mismatch: boolean;
  /** 只读：写入器改轴（继承、视觉债务）前自行克隆。 */
  lattice: ReturnType<typeof deriveSummaryVerdictLattice>;
}

export function resolvePhaseVerdict(projectRoot: string, report: ScriptReport, frameworkRoot?: string): PhaseVerdict {
  const lattice = deriveSummaryVerdictLattice(
    report.checks,
    resolveAxisApplicability(projectRoot, report.feature, report.phase),
    report.capability_resolution_contract_fingerprint === null
      ? undefined
      : { capabilities: report.capability_resolutions as CapabilityResolutionReport['capabilities'] },
  );
  const legacy = report.summary.verdict;
  const { verdict, mismatch } = resolveEffectiveVerdict({
    pre: lattice.pre_projection_verdict,
    post: lattice.projected_verdict,
    legacy,
  });
  return { report, verdict, legacy, mismatch, lattice, phaseIssues: readPhaseRepairIssues(projectRoot, report.feature, report.phase, { frameworkRoot }) };
}

/**
 * blind-visual-hardening d1 切片二：轴适用性判定（visual=UI 需求；asset=ui-spec 声明素材）。
 * 懒 require ui-spec-shared——非 UI 项目不引入依赖面（沿 check-review 先例）；
 * 任何读取失败按"不适用"保守处理（不适用轴的 FAIL 会被 deriveQualityAxes 重映射 functional，
 * 不会丢失阻断）。
 */
function resolveAxisApplicability(
  projectRoot: string,
  feature: string,
  phase: Phase,
): { phase: Phase; visualApplicable: boolean; assetApplicable: boolean } {
  let visualApplicable = false;
  let assetApplicable = false;
  try {
    // eslint-disable-next-line @typescript-eslint/no-require-imports
    const shared = require('./scripts/utils/ui-spec-shared') as typeof import('./scripts/utils/ui-spec-shared');
    visualApplicable = resolveUiRelevanceForRun(projectRoot, feature, null);
    if (visualApplicable) {
      const uiDoc = shared.loadUiSpecFile(shared.uiSpecAbsPath(projectRoot, feature));
      const assets = (uiDoc as { assets?: unknown[] } | null)?.assets;
      assetApplicable = Array.isArray(assets) && assets.length > 0;
    }
  } catch {
    /* 保守：读取失败按不适用处理 */
  }
  return { phase, visualApplicable, assetApplicable };
}

/**
 * blind-visual-hardening d5：视觉债务管线（派生→验收消费→落盘→轴调整）。
 * 全程 try/catch best-effort（债务管线异常不阻断 summary 落盘——但打印告警不静默）。
 */
/**
 * S7（P2-J.2）I/O 面：五指纹一致性判定 → AssetAxisInheritance（null=coding summary 不可得，
 * 不继承）。判据：coding summary 1.1 存在且 asset 轴可读；review 闭环 attestation 对账 ok
 * （源码/资产未漂移——build/source/inventory 三链的现实可得代理）；visual-debt 无 open 的
 * asset 域条目（debt revision 面）。证据引用=coding summary sha256 + attestation inventory。
 */
const REVIEW_ATTESTATION_MISSING = '无 review closure attestation（源码基线不可证）';
export function resolveAssetAxisInheritance(
  projectRoot: string,
  feature: string,
): import('./scripts/utils/quality-axes').AssetAxisInheritance | null {
  try {
    const codingSummaryPath = path.join(
      receiptDirPath(projectRoot, feature, 'coding'),
      'reports',
      'summary.json',
    );
    if (!fs.existsSync(codingSummaryPath)) return null;
    const raw = fs.readFileSync(codingSummaryPath, 'utf-8');
    const parsed = JSON.parse(raw) as {
      schema_version?: string;
      gate_fingerprint?: { fingerprint?: string } | string;
      quality_axes?: { asset?: { applicable?: boolean; verdict?: string } };
      asset_debt_revision?: string;
    };
    // plan a9d4e7c2 T3：兼容读取面同步纳入当代 1.3（版本集合唯一出处 quality-axes）——
    // 漏掉即等于「升级后 asset 轴继承整体失效」的静默回退。
    if (
      (parsed.schema_version !== '1.1' &&
        !SUMMARY_ASSURANCE_SCHEMA_VERSIONS.has(String(parsed.schema_version))) ||
      !parsed.quality_axes?.asset
    ) return null;
    const upstreamVerdict = String(parsed.quality_axes.asset.verdict ?? 'UNVERIFIED');
    const summaryHash = createHash('sha256').update(raw).digest('hex').slice(0, 16);
    const issues: string[] = [];
    // 指纹链 0（codex 实施 review P1-2 + 二轮 P1-6 fail-closed）：coding gate_fingerprint
    // vs 当前重算——规则面变更后 asset 结论按 STALE；任一侧**缺失**同样不继承（缺指纹
    // ≠ 指纹一致，fail-closed）。
    try {
      // eslint-disable-next-line @typescript-eslint/no-require-imports
      const gf = require('./scripts/utils/gate-fingerprint') as typeof import('./scripts/utils/gate-fingerprint');
      // plan a3f7c1d9 D1(a)：detectRepoLayout 从入参向上找 harness-runner.ts，consumer/standalone
      // 的 projectRoot 都在它下方 → 恒抛 → 恒"重算异常"不继承；按 projectRoot 推断布局。
      const layout = inferRepoLayout(projectRoot);
      const current = gf.computeGateFingerprint(layout.frameworkRoot, 'coding');
      const recorded =
        typeof parsed.gate_fingerprint === 'string'
          ? parsed.gate_fingerprint
          : parsed.gate_fingerprint?.fingerprint;
      if (!current || !recorded) {
        issues.push(`coding gate_fingerprint 不可比（recorded=${recorded ?? '缺失'}，current=${current ?? '缺失'}）——缺指纹不继承`);
      } else if (current !== recorded) {
        issues.push(`coding gate_fingerprint 漂移（规则面已变：${recorded} → ${current}）`);
      }
    } catch (e) {
      issues.push(`gate fingerprint 重算异常：${(e as Error).message}`);
    }
    // 指纹链 1：review 闭环 attestation 对账（源码漂移检测=source fingerprint 实质绑定）；
    // 证据引用记 inventory aggregate_sha256（二轮 P1-6：file_count 不是 hash）。
    let inventoryRef = '';
    try {
      // eslint-disable-next-line @typescript-eslint/no-require-imports
      const ca = require('./scripts/utils/closure-attestation') as typeof import('./scripts/utils/closure-attestation');
      const att = ca.loadReviewClosureAttestation(projectRoot, feature);
      if (!att) issues.push(REVIEW_ATTESTATION_MISSING);
      else {
        const rec = ca.reconcileSourceTreeAgainstAttestation(projectRoot, att);
        if (!rec.ok) issues.push(`源码漂移（+${rec.added.length}/~${rec.modified.length}/-${rec.deleted.length}）`);
        const aggregate = (att.inventory as { aggregate_sha256?: string }).aggregate_sha256;
        if (!aggregate) issues.push('attestation inventory 缺 aggregate_sha256——inventory hash 不可锚定');
        else inventoryRef = `inventory:${aggregate}`;
      }
    } catch (e) {
      issues.push(`attestation 对账异常：${(e as Error).message}`);
    }
    // 指纹链 2（二轮 P1-6 补上游比对）：asset 域债务 revision——coding summary 落盘值 vs
    // 当前重算（域内投影，跨阶段其他域条目变动不误伤）；coding 侧未记录 → 不继承。
    let debtRevisionRef = '';
    try {
      // eslint-disable-next-line @typescript-eslint/no-require-imports
      const vd = require('./scripts/utils/visual-debt') as typeof import('./scripts/utils/visual-debt');
      const load = vd.loadVisualDebtEx(projectRoot, feature);
      if (load.state === 'invalid') issues.push('visual-debt.json 损坏');
      else {
        const openAsset = (load.doc?.entries ?? []).filter(
          e => e.status === 'open' && /asset/i.test(e.source_check_id ?? ''),
        );
        if (openAsset.length > 0) issues.push(`债务账本存在 open 资产条目（${openAsset.map(e => e.id).join(',')}）`);
        const currentRevision = vd.assetDomainDebtRevision(load.doc);
        const recordedRevision = (parsed.asset_debt_revision ?? '').trim();
        if (!recordedRevision) {
          issues.push('coding summary 未记录 asset_debt_revision——债务 revision 链不可比（旧版 summary 不继承）');
        } else if (recordedRevision !== currentRevision) {
          issues.push(`asset 域债务 revision 漂移（coding=${recordedRevision} → 当前=${currentRevision}）`);
        }
        debtRevisionRef = `debt:${currentRevision}`;
      }
    } catch (e) {
      issues.push(`debt 账本读取异常：${(e as Error).message}`);
    }
    // 指纹链 3（build）由本阶段 `device_test_install` 的 build/install HAP 指纹一致性承担
    // （check-testing :2456）；不一致时 testing FAIL，不会到继承。HAP↔源码树的密码学绑定
    // 留 7.2b（plan c2e9f4d7，3.1.0），此处不再恒并入缺证原因（plan a3f7c1d9 D1(b)）。
    return {
      upstreamPhase: 'coding',
      upstreamVerdict: upstreamVerdict as import('./scripts/utils/quality-axes').AxisVerdict,
      provenanceIntact: issues.length === 0,
      reviewUnattestedOnly: issues.length === 1 && issues[0] === REVIEW_ATTESTATION_MISSING,
      provenanceDetail: issues.join('；') || 'ok',
      evidenceRefs: [
        `summary:${summaryHash}`,
        ...(inventoryRef ? [inventoryRef] : []),
        ...(debtRevisionRef ? [debtRevisionRef] : []),
      ],
    };
  } catch {
    return null;
  }
}

export function applyVisualDebtPipeline(
  projectRoot: string,
  report: ScriptReport,
  lattice: ReturnType<typeof deriveSummaryVerdictLattice>,
): void {
  try {
    const prevLoad = loadVisualDebtEx(projectRoot, report.feature);
    if (prevLoad.state === 'invalid') {
      // codex 三轮 P0-1：损坏账本≠不存在——fail-closed 且**不覆盖**原文件（保留取证现场）
      throw new Error(`visual-debt.json 损坏（${prevLoad.reason}）——单调 ledger 不可信，禁止按"无历史"重建`);
    }
    const prev = prevLoad.doc;
    // A report-only pass did not observe pixels and cannot settle screen debt.
    const debtChecks = report.checks.some(check => check.id === 'report_reconcile_only')
      ? report.checks.filter(check => check.id !== 'visual_diff'
        && (check.structured as { kind?: string } | undefined)?.kind !== 'visual_diff') : report.checks;
    let debtDoc = annotateAssetTriState(deriveVisualDebt(report.feature, debtChecks, prev), debtChecks);
    if (debtDoc.entries.length === 0 && !prev) return; // 无债务面（非 UI/全绿且无历史）不落空文件

    writeVisualDebt(projectRoot, debtDoc);

    const { open } = countBlockingDebt(debtDoc);
    const visual = lattice.quality_axes.visual;
    // plan a3f7c1d9 D3(d)：压轴只在 testing（release point）——上游阶段的 visual 轴只反映
    // 本阶段检查，否则回退重跑的 coding 会被 testing 遗留债务污染快照；账本写入仍每阶段执行。
    if (report.phase === 'testing' && open > 0 && visual.applicable && visual.verdict === 'PASS') {
      // plan 6fd6c8c1 §4.1：债务只保留**发布影响**与披露——不把债务数量无差别改写成
      // “agent 返修 testing”（retry_phase=null）。真实硬失败仍由源检查的 FAIL 走原门禁。
      lattice.quality_axes.visual = {
        ...visual,
        verdict: 'UNVERIFIED',
        blocking_class: 'needs_fix',
        resolution: { class: 'needs_fix', owner: 'agent', retry_phase: null },
      };
    }
    // 债务影响 release/completion 投影（advance 投影不含 visual UNVERIFIED，等价性不破）
    lattice.release_readiness = projectReleaseReadiness(lattice.quality_axes);
    // codex review：重投影不得把 COMPLETE_WITH_P0_GAPS 洗回普通状态——带 gaps
    lattice.completion_status = projectCompletionStatus(lattice.quality_axes, extractCompletionGaps(report.checks));
  } catch (e) {
    // fail-closed（codex 实施 review P0-2）：治理链自身失败时**最不该**放行——
    // release 直接 BLOCKED、completion 记管线故障、visual 轴降 UNVERIFIED(needs_fix)；
    // 债务文件不更新（保留 last-known-good），summary 携带故障态落盘。
    console.warn(`   ⚠ [visual-debt] 债务管线异常——fail-closed：release=BLOCKED（${(e as Error).message}）`);
    const visual = lattice.quality_axes.visual;
    if (visual.applicable && (visual.verdict === 'PASS' || visual.verdict === 'NOT_APPLICABLE')) {
      lattice.quality_axes.visual = {
        ...visual,
        applicable: true,
        verdict: 'UNVERIFIED',
        blocking_class: 'needs_fix',
        resolution: { class: 'needs_fix', owner: 'toolchain', retry_phase: String(report.phase) },
      };
    }
    lattice.release_readiness = 'BLOCKED';
    lattice.completion_status = 'DEBT_PIPELINE_ERROR';
  }
}

/**
 * t2 receipt-slim（plan e6a3c9f4 / openspec receipt-slim）：base summary——**无 receipt 依赖**、
 * 完整 schema-valid、原子写。closure 字段以"未闭环/等待 receipt"初值填充，由后续
 * patchRunSummaryClosure 定稿；进程中途崩溃不会留下非法 JSON 或残留旧 closed 态。
 */
/** best-effort 文本读取（repair candidates 的输入面：缺文件=null=零候选，不抛） */
function readTextOrNull(absPath: string): string | null {
  try {
    return fs.existsSync(absPath) ? fs.readFileSync(absPath, 'utf-8') : null;
  } catch {
    return null;
  }
}

/**
 * 读 feature 文档（canonical + legacy 全候选）——**必须走既有 artifact resolver**：
 * 正式 review 报告在 `<feature>/review/review-report.md`，手拼 `<feature>/<doc>` 会读成
 * null，导致 review 候选恒不生成（codex review 冻结项①：纯函数测试绕过生产读取路径，
 * 出现假绿）。不新增路径规则或兼容层。
 */
function readFeatureDocOrNull(
  projectRoot: string,
  feature: string,
  docName: string,
): string | null {
  const resolved = resolveFeatureArtifact(projectRoot, feature, docName);
  return resolved.exists ? readTextOrNull(resolved.actualPath) : null;
}

/** c7e4a2d9：测试入口导出（runner 集成测试经桩调用真实 writer 落盘，禁止手搓 summary）。 */
export function writeRunSummaryBase(
  projectRoot: string,
  report: ScriptReport,
  frameworkRoot: string,
  opts?: {
    resolvedInputs?: CheckContext['resolvedInputs'];
    factsContext?: CheckContext['factsContext'];
    /**
     * 本次 run 的 verifier 能力解析结果（plan a9d4e7c2）。缺省 = 调用方未解析
     * （测试桩入口）→ 按 disabled 处理：不写 verifier 字段、不生成 request。
     */
    verifierPlan?: VerifierPlan | null;
    /** plan 07a41ec6 T7：Step 4 计算的审前材料视图（subject 寻址材料）；缺省/null = 不生成 request */
    verifierMaterial?: VerifierMaterialView | null;
    /** plan f7045213 §5：调用方已求值的共享结论；与本报告对象不符（或缺省）时就地重算。 */
    phaseVerdict?: PhaseVerdict;
    /** 本次同步组装的事实供控制台复用，不落盘也不跨写入缓存。 */
    onCurrentDisposition?: (disposition: CurrentDisposition | undefined) => void;
  },
): HarnessRunSummary {
  const phaseVerdict = opts?.phaseVerdict?.report === report ? opts.phaseVerdict : resolvePhaseVerdict(projectRoot, report);
  const dir = featurePhaseReportsDir(projectRoot, report.feature, report.phase, frameworkRoot);
  const rel = (name: string): string => path.relative(projectRoot, path.join(dir, name)).replace(/\\/g, '/');
  // review#3：blocker 映射抽至 buildSummaryBlockers（可测纯函数），保真传 c.blocking_class（如 device_toolchain）。
  const blockers = buildSummaryBlockers(report.checks, excerpt, extractFailureClassification);
  const runStatuses = report.checks
    .filter(c => c.id.endsWith('_run_status'))
    .map(c => ({
      id: c.id,
      status: c.status,
      can_claim_done: extractCanClaimDone(c.details),
      details: c.details,
    }));
  // plan 3abca824 t3：summary.blocking_warnings 已停写——没有决策读取方（decideNextAction 只读
  // blocking_skips）；schema 保留该属性，带它的旧 summary 照常可读。
  // plan 7b3e9a15 D2（codex 实施 review 一轮 medium）：SKIP+BLOCKER 的语义是"门禁没跑完"。
  // 已确认不适用的章节（check-plan 的 n/a 出口）同样是 SKIP+BLOCKER，进这里就会让
  // decideNextAction 提前返回 review_blocking_skips_then_verifier——把不适用说成待办，
  // 还绕过 disabled 与 verifier FAIL 两条分支。按机读标注排除，status/severity 不动。
  const blockingSkips = report.checks
    .filter(c => c.status === 'SKIP' && c.severity === 'BLOCKER' && !isCheckNotApplicable(c))
    .map(c => ({
      id: c.id,
      blocking_class: c.blocking_class,
      details_excerpt: excerpt(c.details, 500),
      suggestion: c.suggestion,
      ...(c.source ? { source: c.source } : {}),
    }));
  const utStatus = runStatuses.find(c => c.id === 'ut_run_status')?.details;
  const readinessSignals = buildReadinessSignals(report);
  // plan c8e5b3f1 t2 A：blocked capability 通用诊断——确定性提取（capability_input_unresolved）。
  // 通用投影只转述 capability/input/attempt/dependency；requirement 专属话术只来自 derive.requirement
  // 自己的 attempt.detail（经 fact.unresolved[].detail 原样带出），此处不硬编码。
  readinessSignals.push(...capabilityBlockedReadinessSignals(report));
  // plan 07a41ec6 T8：--revalidate 只重跑脚本门禁；语义 verifier 不重审——如实标注，不宣称完整语义再审。
  if (process.env[REVALIDATE_ENV] === '1') {
    readinessSignals.push({
      id: 'script_revalidated',
      status: 'ready',
      message:
        '--revalidate：脚本门禁已按当前输入重跑；语义 verifier 未重审' +
        '（只有同材料且原件可证明有效时复用；实际业务或证据变化须由原独立职责复核）',
    });
  }
  // 回执 stale 治理：机器写入门禁集指纹（agent 零参与）；check-receipt 消费时重算比对，
  // framework 门禁集升级后旧 summary/回执即失效（round6 Checkpoint-2：旧 spec 回执整体豁免 P0-D 的洞）。
  const gateFingerprint = computeGateFingerprint(frameworkRoot, report.phase);
  // t1（f7a3d9c2）：runner 侧追加视觉轮次账本 + 回执（在 summary 落盘前完成，保证
  // summary.visual_round 与账本一致）。
  const visualRound = consumeVisualRoundPayload(projectRoot, report);
  // blind-visual-hardening d1 切片二：多轴产品裁决 + report_validity（harness 派生，
  // 非 agent 自报）。外部阻塞分类以 resolveVerdictFromChecks 为唯一 oracle。
  // plan c8e5b3f1 t2 B：归因统一走共享 deriveSummaryVerdictLattice（暴露 pre/post/has_blocked），
  // runner 与测试同源；post 已含 hasBlocked 顶层钳制（不拿 rawPost 归因，否则 visual/asset blocked
  // 会漏判），pre 供 pre!==legacy 的真派生缺陷判定。
  // 共享结论的格只读；下面的继承与视觉债务会改轴（只影响 release/completion，不影响结论），先克隆。
  const lattice = structuredClone(phaseVerdict.lattice);
  const { has_blocked: hasBlocked, pre_projection_verdict: pre, projected_verdict: post } = lattice;
  // S7（visual-capability-truth P2-J.2）：testing 期 asset 轴带 provenance 继承——
  // 上游（coding）asset PASS 只有在源码/资产指纹链未漂移时才可继承为证据引用；
  // 任一漂移 → STALE（needs_fix），不复制裸 PASS。应用后重投影。
  if (report.phase === 'testing') {
    const inh = resolveAssetAxisInheritance(projectRoot, report.feature);
    if (inh) {
      applyAssetAxisInheritance(lattice.quality_axes, inh);
      lattice.release_readiness = projectReleaseReadiness(lattice.quality_axes);
      lattice.completion_status = projectCompletionStatus(lattice.quality_axes, extractCompletionGaps(report.checks));
    }
  }
  // blind-visual-hardening d5：视觉债务 SSOT 派生（harness 派生非 agent 自报）+ 人工验收
  // legacy receipt 不参与；未清偿债务 → visual 轴 UNVERIFIED/needs_fix
  //（advance 不受影响——visual 非推进阻断轴，等价性保持；release 由此 BLOCKED）。
  applyVisualDebtPipeline(projectRoot, report, lattice);
  // 债务管线会重投影 release/completion；明确执行缺口仍须保持未完成。
  if (report.checks.some(check => isRequiredCheckGap(check))) {
    lattice.release_readiness = 'BLOCKED';
    lattice.completion_status = 'INCOMPLETE';
  }
  // Existing handoff deferrals remain the source; review disclosure never verifies device visuals.
  const fidelityDeferrals = resolveFidelityContextFromFeature(projectRoot, report.feature).fidelityDeferrals;
  const fidelity = loadFidelityIntentSsot(projectRoot, report.feature);
  const disclosedReviewVisual = report.phase === 'review' && parseReviewIssueRows(readFeatureDocOrNull(projectRoot, report.feature, 'review-report.md') ?? '')
    .some(row => row.classification === '视觉保真' && row.severity === 'MAJOR' && !/已关闭|已修复|closed|fixed/i.test(row.state)
      && !reviewIssueRequiresRepair(row, fidelity));
  if (fidelityDeferrals.length || disclosedReviewVisual) {
    lattice.release_readiness = 'BLOCKED';
    readinessSignals.push({ id: 'visual_debt_disclosure', status: 'unknown',
      message: `保留视觉差异/未验披露：${fidelityDeferrals.map(entry => entry.element_id).join(', ') || 'review 可披露视觉 MAJOR'}；阶段检查不构成设备视觉验真，release 仍 BLOCKED。` });
  }

  // S7 二轮 P1-6：asset 域债务 revision 落盘（继承指纹链 2 的上游锚点——testing 期
  // resolveAssetAxisInheritance 重算比对；债务管线刚写完盘，此处读的是本轮定稿态）。
  let assetDebtRevision: string | undefined;
  try {
    const debtNow = loadVisualDebtEx(projectRoot, report.feature);
    if (debtNow.state !== 'invalid') assetDebtRevision = assetDomainDebtRevision(debtNow.doc);
  } catch {
    /* 债务面异常时不落 revision（继承侧按缺失 fail-closed） */
  }
  // 不变量对账（codex 实施 review P0-2 fail-closed）：顶层 verdict 取**更严一侧**
  //（FAIL > INCOMPLETE > PASS），绝不选择较宽松侧放行。plan c8e5b3f1 t2 B 因果归因：
  //   · 仅 pre===legacy && post!==legacy → 差异由 capability 合法投影造成，**不报** mismatch；
  //   · pre!==legacy → 独立派生缺陷，即使同时存在 blocked 也**照报** mismatch。
  // plan c8e5b3f1 t2 B：顶层 verdict 归因统一走共享纯函数 resolveEffectiveVerdict（评审：裁决逻辑
  // 不该埋在 runner 内联，且 FAIL 降级保护须有守门测试）。它保证投影取更严侧、不把既有 FAIL 降级，
  // mismatch 只在 pre!==legacy 时报（pre===legacy 的 capability 合法投影不报）。
  // plan f7045213 §5：求值在 resolvePhaseVerdict 一处完成，这里只取结果。
  const { legacy, verdict: effectiveVerdict, mismatch } = phaseVerdict;
  // plan a9d4e7c2 T2：verifier **调用凭证**的单点生成。放在这里而不是 Step 4，是因为
  // 这里同时握有 gate 指纹与 worktree/source identity，且 ai-prompt.md 已在 Step 4 落盘——
  // 一个函数内取齐全部输入，不给第二个生产者留位置。
  // `enabled` 之外一律零产物：disabled 缺席即为零（含 adapter 无审查员）。
  const sourceCommitSha = resolveGitHeadSha(projectRoot);
  const worktreeDigest = computeProductWorktreeDigest(
    projectRoot,
    (loadFrameworkConfig(projectRoot).architecture?.outer_layers ?? []).map(l => l.id),
  );
  // 与 Step 4 **同一函数**（plan 3a7f9c12 D1）：writer 侧独立复核，保证即使调用方漏传
  // 门控也不会凭空产出一份没有 prompt 的凭证；同时保证 Step 4 装了 prompt 而 writer 拒签
  // 这类错位不可能发生（两处判据只有一处实现）。
  const eligibility = resolveVerifierRequestEligibility(opts?.verifierPlan?.mode, phaseVerdict);
  const verifierIssued = eligibility.allowed
    ? issueVerifierRequest({
        dir,
        report,
        projectRoot,
        frameworkRoot,
        gateFingerprint: gateFingerprint ?? null,
        sourceCommitSha,
        worktreeDigest,
        material: opts?.verifierMaterial ?? null,
      })
    : null;
  // S0b（plan 7b3e9a15 D1）：policy off = "不要求"，**不等于"忽略"**。disabled 时不签发新
  // 凭证，但同一份材料上已经存在的有效负面结论不得被静默丢弃——沿用上一轮的 subject。
  const carriedVerifierSubjectId = verifierIssued
    ? null
    : resolveCarriedVerifierSubject(projectRoot, report, frameworkRoot, opts?.verifierPlan?.mode, gateFingerprint ?? null, opts?.resolvedInputs, opts?.factsContext);
  const anchoredSubjectId = verifierIssued?.subjectId ?? carriedVerifierSubjectId;
  const loadedVerifier = anchoredSubjectId ? loadCurrentVerifierEvidenceForSubject(projectRoot, report.feature, report.phase,
    anchoredSubjectId, { frameworkRoot, resolvedInputs: opts?.resolvedInputs }) : null;
  const verifierEvidence = resolveVerifierEvidenceState(opts?.verifierPlan?.mode, loadedVerifier, carriedVerifierSubjectId !== null);
  // plan a9d4e7c2 P1-5：锚到本轮刚签发的 subject（不传 subjectId 会读到**上一轮**的
  // 磁盘 summary 现值）。此处提到 candidate 组装之前是因为 D3/D4 的正文可采信性判定
  // 与候选组装读的必须是同一份正文。S0b：沿用态锚到沿用的 subject（同样是显式 subject，
  // 不是"读磁盘现值"）。
  const phaseIssues = phaseVerdict.phaseIssues;
  const runId = process.env.MAISON_GOAL_RUN_ID?.trim();
  const verifierReportText = loadedVerifier?.ok ? verdictReportTextWithOriginals({ projectRoot, feature: report.feature,
    phase: report.phase, frameworkRoot, runId, currentSubject: anchoredSubjectId ?? undefined, resolvedInputs: opts?.resolvedInputs }, loadedVerifier.evidence) : null;
  const currentEvidence = report.phase === 'spec' || report.phase === 'plan' ? (() => {
    const authorityReaders = createIdentityNeutralDigestReaders();
    const issueSubjectId = loadedVerifier?.ok ? loadedVerifier.evidence.subject_id : anchoredSubjectId;
    const issues = readPhaseRepairIssues(projectRoot, report.feature, report.phase, { subjectId: issueSubjectId, frameworkRoot, runId });
    return { phaseIssues: issues, authorityReaders, acceptanceEvidence: collectCurrentAcceptanceEvidence({
      projectRoot, feature: report.feature, phase: report.phase, frameworkRoot, subjectId: anchoredSubjectId,
      phaseIssues: issues, runId, authorityReaders,
    }) };
  })() : undefined;
  const verifiedPhaseIssues = phaseIssuesForVerifierSubject(projectRoot, report.feature, report.phase, anchoredSubjectId, frameworkRoot,
    phaseIssues, runId, currentEvidence);
  const reviewReportText = report.phase === 'review' ? phaseIssues?.reportText ?? null : null;
  const { declinedFingerprints, declinedIssues } = reviewRepairVerificationContext(projectRoot, report.feature,
    process.env.MAISON_GOAL_RUN_ID?.trim(), carriedVerifierSubjectId === null);
  // D3/D4（codex 一轮 medium）：终态自洽 ≠ 正文可采信。诊断轮的必需检查项读不出来
  // （表格/YAML 缺项、冲突、占位）时**不得**落回"先修原始 blocker"——那条路让重复
  // harness 反复复用同一份坏正文、恒零候选。仍走 run_verifier_for_repair（NEXT 在该
  // 分支里给出"先按原始回复重写报告"的出口），不新增动作字符串/状态机。
  const unreadableDiagnosisChecks = loadedVerifier?.ok ? verifierReportItemGaps({ projectRoot, feature: report.feature,
    phase: report.phase, frameworkRoot, runId, currentSubject: anchoredSubjectId ?? undefined,
    phaseIssues: verifiedPhaseIssues ?? phaseIssues, resolvedInputs: opts?.resolvedInputs,
    testStrengthCheck: report.checks.find(check => check.id === 'coding_existing_test_preserved'),
    diagnosisRequired: eligibility.kind === 'repair_diagnosis' || carriedVerifierSubjectId !== null,
    verifierSubjectCurrent: carriedVerifierSubjectId === null }, loadedVerifier.evidence) : [];
  if (unreadableDiagnosisChecks.length > 0) {
    console.warn(
      `   ⚠ [verifier-report] 诊断轮正文读不出必需检查项（${unreadableDiagnosisChecks.join('、')}）——` +
        (verifierIssued ? '按当前 request 的原始回复修正报告转录，不要因此改产品。'
          : '当前 request 未签发，保留旧结论，按当前资格说明处理；不能改写旧 subject 洗绿。'),
    );
  }
  const diagnosisSignal = unreadableDiagnosisChecks.length > 0
    || (report.phase === 'review' && effectiveVerdict === 'FAIL' && !verifierIssued && !carriedVerifierSubjectId) ? {
      id: 'verifier_repair_diagnosis', status: 'incomplete' as const,
      message: [
        ...(unreadableDiagnosisChecks.length > 0 ? [`逐条诊断：${unreadableDiagnosisChecks.join('；')}`] : []),
        verifierIssued ? (report.phase === 'spec' || report.phase === 'plan'
          ? '已签发当前 request：本轮须补核具体验收、修复目标、事实与责任。'
          : '已签发当前 request：运行时先从原始回复恢复报告，确无可用原件再补核。')
          : `当前 verifier request 未签发：${eligibility.reason} `
            + (carriedVerifierSubjectId ? `沿用 subject=${carriedVerifierSubjectId}，保留旧负面结论与拒修依据。` : '')
            + '先修当前阶段可合法修复的资格缺口；若能力已禁用，不自动改配置，需新的逐条判断时用既有配置入口启用。真实 FAIL/open 不由人签放行。',
      ].join('；'),
    } : null;
  if (mismatch) {
    // 文案按 pre 说话（review：mismatch=pre!==legacy，post 可能 ===legacy，写「投影≠legacy」是假话）。
    console.warn(
      `   ⚠ [quality-axes] 投影前(pre=${pre}) ≠ legacy(${legacy})（post=${post} 已按 capability 投影/钳制）——独立派生缺陷，按更严侧 ${effectiveVerdict} 落盘（框架缺陷，请回灌源仓）`,
    );
    readinessSignals.push({
      id: 'quality_axes_projection_mismatch',
      status: 'incomplete',
      message: `quality_axes 投影前(pre=${pre}) ≠ legacy=${legacy}（post=${post}）——独立派生缺陷，已按更严侧 ${effectiveVerdict} 落盘`,
    });
  }
  const summary: HarnessRunSummary = {
    schema_version: SUMMARY_SCHEMA_VERSION_CURRENT,
    phase: report.phase,
    feature: report.feature,
    verdict: effectiveVerdict,
    report_validity: lattice.report_validity,
    quality_axes: lattice.quality_axes,
    release_readiness: lattice.release_readiness,
    completion_status: lattice.completion_status,
    // plan f7045213 §5：计数由谓词得出，就是有效阻断清单（§4.4 去重后）的长度，不另建计数来源。
    blocker_count: blockers.length,
    fail_count: report.summary.fail,
    warn_count: report.summary.warn,
    ...(gateFingerprint ? { gate_fingerprint: gateFingerprint } : {}),
    ...(assetDebtRevision ? { asset_debt_revision: assetDebtRevision } : {}),
    script_report: rel('script-report.json'),
    merged_report: rel('merged-report.md'),
    // plan a9d4e7c2 T3：ai_prompt 改**条件字段**——verifier disabled 的 phase 根本
    // 不装配 prompt，写一个指向不存在文件的路径只会诱导消费方去读。
    ...(verifierIssued ? { ai_prompt: rel('ai-prompt.md') } : {}),
    summary_json: rel('summary.json'),
    run_statuses: runStatuses,
    ut_run_status: utStatus,
    readiness_signals: readinessSignals,
    blocking_skips: blockingSkips,
    blockers,
    // plan f7045213 §4.3：被披露（不阻断）的失败；条数已计入完成缺口。去向表为空时恒空。
    disclosed_failures: collectDisclosedFailures(report.checks),
    // base 初值：未闭环/等待 receipt——closure 定稿归 patchRunSummaryClosure。
    next_action: 'fill_receipt_then_sync_closure',
    closure_status: 'open',
    assurance: report.assurance,
    capability_resolutions: report.capability_resolutions,
    capability_resolution_contract_fingerprint: report.capability_resolution_contract_fingerprint,
    // t2 v2（codex BLOCKER3）：run identity——slim 回执三方绑定的机器锚（同版本 framework 下
    // 旧 PASS 件复用被 sha 失配拒绝）。
    generated_at: new Date().toISOString(),
    ...(sourceCommitSha ? { source_commit_sha: sourceCommitSha } : {}),
    // t2 v3（codex 阻断3）：dirty worktree 绑定——层目录 tracked diff+untracked 摘要，
    // HEAD 不动但源码已改时旧 PASS 件同样失效。
    worktree_digest: worktreeDigest,
    // plan a9d4e7c2 T3 + d2f7a9c4：verifier 字段**条件化**——身份=subject、适用性=plan
    //（由 resolveVerifierPlan 随时重算，不落快照）、报告落点=verifier_report。
    // enabled 时才在场；disabled 时缺席，缺席=不适用，不是"缺失"。
    // finalizer 的 closure patch 走 {...base} 展开，open→closed 原样保留。
    ...(verifierIssued
      ? {
          verifier_subject_id: verifierIssued.subjectId,
          verifier_request: verifierIssued.requestRel,
          verifier_report: verifierIssued.reportRel,
        }
      : carriedVerifierSubjectId
        ? {
            // S0b：沿用态只保留身份锚与报告落点——本轮**没有**签发新凭证，写
            // verifier_request 会指向一份不属于本轮的 request，诱导调用方再投一次。
            verifier_subject_id: carriedVerifierSubjectId,
            verifier_report: rel(verifierReportMdFilename(carriedVerifierSubjectId)),
          }
        : {}),
    ...(process.env.MAISON_GOAL_RUN_ID?.trim() ? { run_id: process.env.MAISON_GOAL_RUN_ID.trim() } : {}),
    ...(visualRound ? { visual_round: visualRound } : {}),
  };
  // 诊断披露不作为 readiness 动作选择的输入，保持原资格/失败路由。
  if (diagnosisSignal) summary.readiness_signals.push(diagnosisSignal);
  const compileFirstError = extractCompileFirstError(report);
  if (compileFirstError) {
    summary.compile_first_error = compileFirstError;
  }
  // 责任阶段统一路由（plan b6e4c9f2 t1）：可信可修缺陷的单一共享事实——harness 派生
  // 非 agent 自报；manual/batch/goal 消费同一字段（goal 的 deterministic_defects 只是
  // 其指纹投影）。信任闸（c7e4a2d9 收窄）：report_validity 只抑制**依赖报告自由文本**
  // 的 review 候选；机器 check / verifier 合取候选（含 p0_coverage_integrity FAIL+
  // code_regression）不得因产品负面结论被整体清空（负面结论恰是回修候选最需要存活的
  // 时刻）。review 侧另叠 verifier 逐条 confirmed；人工授权不再抑制 candidate。
  // agent 自跑轮 verifier 证据可能尚未发布 → 零 candidate（gate 轮自然出现）。
  // plan d2f7a9c4：正文取自当前 subject 的 verifier.report.<subject>.md（经
  // loadVerifierReportTextOrNull，subject 回显与 verdict 自洽才接受）。报告可被编辑而不被
  // 机器识别，这是本轮明确放弃的准确性——回修候选的可信度因此靠下游门禁与人，不靠指纹。
  try {
    // 生产接线走**共享实现** buildSummaryRepairCandidates（测试调同一函数——
    // 源码正则冒充接线验证已被 codex 二轮冻结项③点名禁止）
    const repairCandidates = buildSummaryRepairCandidates({
      responsibility: { projectRoot, frameworkRoot, feature: report.feature, runId: process.env.MAISON_GOAL_RUN_ID?.trim(), currentPhase: report.phase },
      reviewFidelity: loadFidelityIntentSsot(projectRoot, report.feature),
      phase: report.phase,
      checks: report.checks,
      reportValidity: lattice.report_validity,
      reviewReportText,
      phaseIssues: verifiedPhaseIssues,
      // 上面已按本轮 subject 读出（不传 subjectId 的话 loader 会读磁盘 summary 现值——
      // 而此刻它还是**上一轮**的）。本轮没签发凭证（disabled/脚本非 PASS/签发失败）
      // → null = 零候选。
      verifierReportText,
      parseClassificationFromDetails: extractFailureClassification,
      // plan 33784ed1 §4.5：沿用的历史 subject 没看过拒修依据，确认不了拒修在案的 review 候选。
      verifierSubjectCurrent: carriedVerifierSubjectId === null,
      ...(declinedFingerprints ? { declinedFingerprints, declinedIssues } : {}),
    });
    if (repairCandidates.length > 0) summary.repair_candidates = repairCandidates;
  } catch (e) {
    // best-effort 事实层：组装失败不阻断 summary（无 candidate=落回既有 retry/halt 行为）
    console.warn(`   ⚠ [repair-candidates] 组装失败（零候选继续）：${(e as Error).message}`);
  }
  if (lattice.report_validity !== 'FAIL') projectDesignFindingsIntoSummary(summary, verifiedPhaseDesignFindings({
    phaseIssues: verifiedPhaseIssues, verifierReportText, declinedFingerprints, declinedIssues, responsibility: { projectRoot, feature: report.feature },
    verifierSubjectCurrent: carriedVerifierSubjectId === null,
  }));
  const featureScoped = report.feature && report.feature !== GLOBAL_FEATURE_SENTINEL
    && !isPhaseGlobalInWorkflow(resolveWorkflowSpec(projectRoot, { frameworkRoot }), report.phase);
  const currentDisposition = featureScoped ? resolveCurrentDisposition(readCurrentDispositionInput({ projectRoot, frameworkRoot,
    feature: report.feature, chain: [report.phase], runId: summary.run_id,
    ...(currentEvidence ? { authorityReaders: currentEvidence.authorityReaders } : {}),
    currentResults: [{ phase: report.phase, summary, checks: report.checks,
      resolvedInputs: opts?.resolvedInputs,
      ...(currentEvidence ? { phaseIssues: currentEvidence.phaseIssues, acceptanceEvidence: currentEvidence.acceptanceEvidence } : {}) }] })) : undefined;
  // D0.3：设计归属与链外 coding 候选 → 同 run 范围修订输入，回写进**磁盘** script-report.json。
  // 位置不动（本轮 verifier subject 已锚定），因此 PASS / FAIL 两轮都到得了这里。
  // **刻意在上面的 best-effort catch 之外**：载体写不成 = runtime 看不到修订输入，
  // 静默吞掉会让「summary 有候选、范围却永远不修订」这种半截状态活下来。
  if (summary.repair_candidates?.length) {
    const revision = scopeRevisionInputFromRepairCandidates(summary.repair_candidates, {
      projectRoot, frameworkRoot, feature: report.feature,
      currentDisposition,
    });
    if (revision) {
      writeScopeRevisionInputToScriptReport(path.join(dir, 'script-report.json'), revision.input, revision.candidateIds);
    }
  }
  opts?.onCurrentDisposition?.(currentDisposition);
  summary.next_action = decideNextAction(report, blockers, runStatuses, blockingSkips, readinessSignals, {
    effectiveVerdict, capabilityBlocked: hasBlocked, verifierMode: opts?.verifierPlan?.mode,
    verifierEvidence: verifierEvidence === 'pass' && unreadableDiagnosisChecks.length ? 'invalid' : verifierEvidence,
    currentDisposition,
    repairDiagnosisNeedsVerifier: eligibility.kind === 'repair_diagnosis' && Boolean(verifierIssued)
      && (verifierEvidence === 'absent' || verifierEvidence === 'invalid' || unreadableDiagnosisChecks.length > 0),
  });
  // Writer fail-fast：1.2/1.3 extend the quality lattice with assurance provenance and closure state.
  const v11Errors = validateSummaryV11(summary);
  if (v11Errors.length > 0) {
    throw new Error(
      `[quality-axes] summary ${SUMMARY_SCHEMA_VERSION_CURRENT} 契约违反（框架缺陷，拒绝落盘）：${v11Errors.join('；')}`,
    );
  }
  atomicWriteJson(path.join(dir, 'summary.json'), summary);
  return summary;
}

/**
 * 本轮 verifier 证据现状（plan a9d4e7c2 P1-3）——只看**本轮刚签发的 subject**。
 *
 * 绝不去读磁盘 summary 现值：写这份 base summary 时它还是**上一轮**的，按它取证据等于
 * 把旧 subject 的结论算到新 run 头上。签发失败（无 subject）就诚实返回 absent。
 */
function resolveVerifierEvidenceState(
  mode: 'disabled' | 'enabled' | undefined,
  loaded: LoadVerifierEvidenceResult | null,
  /**
   * S0b（plan 7b3e9a15 D1）：本轮 policy off，但沿用到了一份**已验真的非 PASS** 报告
   * （由 resolveCarriedVerifierSubject 判定）。此时 mode 仍是 disabled，却必须报 'fail'。
   */
  carriedFail = false,
): 'not_applicable' | 'absent' | 'pass' | 'fail' | 'invalid' {
  if (mode !== 'enabled') return carriedFail ? 'fail' : 'not_applicable';
  if (!loaded) return 'absent';
  if (loaded.ok) return loaded.evidence.verdict === 'PASS' ? 'pass' : 'fail';
  return loaded.code === 'report_missing' ? 'absent' : 'invalid';
}

/**
 * S0b（plan 7b3e9a15 D1）：policy off 下"当前 subject 已有的有效负面结论"的取法。
 *
 * disabled 时 Step 4 被 policy 关闭，`buildVerifierMaterialView` 的**全部**输入在 writer 里
 * 取不到（模板 / phase 规则文本 / contextFiles），无法重算 subject。改为按**既有材料身份**
 * 判定沿用：拿上一轮落盘 summary 的 `verifier_subject_id`，再把它当初签发时落盘的材料视图
 * （`verifier.material.<subject>.json`）与**本轮以 policy 无关输入重算**的材料视图逐面比较。
 *
 * 参与比较的是材料视图里 policy 无关的三面（见 carriedMaterialStillCurrent）：
 *   · phase 输入/产物文件哈希（`resolvePhaseEvidenceManifest`，与 policy 无关）；
 *   · `gate_fingerprint`；
 *   · `script_checks` 投影（`<id>=<status>/<severity>`）。
 *
 * **刻意不用 `source_commit_sha` / `worktree_digest`**（codex 实施 review 第 1 轮 high）：
 * 二者早已退出 subject 派生（verifier-request.ts `canonicalRequestInput`），且
 * `worktree_digest` 把 `framework.config.json` 算在内（worktree-digest.ts ROOT_CONFIG_PATHSPECS）
 * ——用它们当沿用判据时，"strict 轮跑出有效 FAIL → 只把 evidence_profile 改成 balanced"
 * 就会因摘要漂移丢弃 subject，脚本 PASS 直接放行。那是**少否决**，恰是本条要堵的洞。
 *
 * 放弃的准确性：模板 / phase 规则 / contextFiles（源码、用例、图片）三面在 disabled 下取不到，
 * 明确**排除**在比较之外——"prompt 模板或被审源码已改而 manifest 文件与脚本结论未变"仍会沿用
 * 旧 FAIL（多否决，不是少否决）。解除它需要跑一轮 strict 让 verifier 自己撤回结论——只有
 * verifier 能收回 verifier 的负面结论，改配置不构成洗白。
 */
function resolveCarriedVerifierSubject(
  projectRoot: string,
  report: ScriptReport,
  frameworkRoot: string,
  mode: 'disabled' | 'enabled' | undefined,
  gateFingerprint: string | null,
  resolvedInputs?: CheckContext['resolvedInputs'],
  factsContext?: CheckContext['factsContext'],
): string | null {
  if (mode === 'enabled') return null;
  const dir = featurePhaseReportsDir(projectRoot, report.feature, report.phase, frameworkRoot);
  let prior: Record<string, unknown>;
  try {
    prior = JSON.parse(fs.readFileSync(path.join(dir, 'summary.json'), 'utf-8')) as Record<string, unknown>;
  } catch {
    return null; // 无上一轮 summary / 不可解析 → 无沿用锚，零要求
  }
  const subjectId = typeof prior.verifier_subject_id === 'string' ? prior.verifier_subject_id.trim() : '';
  if (!SUBJECT_ID_PATTERN.test(subjectId)) return null;
  // 材料视图缺席（凭证由更早的、还不落材料视图的世代签发）→ 无从核实身份，不沿用。
  const priorMaterial = readVerifierMaterialOrNull(dir, subjectId);
  if (!priorMaterial) return null;
  const loaded = loadVerifierEvidenceForSubject(projectRoot, report.feature, report.phase, subjectId, { frameworkRoot });
  if (!loaded.ok || loaded.evidence.verdict === 'PASS') return null;
  try {
    if (!carriedMaterialStillCurrent(
      priorMaterial,
      // policy 无关的材料面：manifest 文件 + gate + 脚本报告投影。取不到的三面传空值——
      // 它们不参与比较（carriedMaterialStillCurrent 只读上面三面）。
      buildVerifierMaterialView({
        resolvedInputs,
        factsContext,
        projectRoot,
        feature: report.feature,
        phase: report.phase,
        frameworkRoot,
        gateFingerprint,
        phaseRuleText: '',
        templateText: '',
        checks: report.checks,
        contextFiles: [],
      }),
      phaseEvidenceManifestCandidatePaths({
        resolvedInputs,
        factsContext,
        projectRoot,
        feature: report.feature,
        phase: report.phase as Phase,
        // reports 面的排除与上面 buildVerifierMaterialView 同参解析（自定义 reports_dir_pattern
        // 下两边必须算出同一个 reports 目录，否则归属判定分叉——codex 三轮 medium）。
        frameworkRoot,
      }),
    )) return null;
  } catch (error) {
    if (!(error instanceof VerifierPreimagesUnavailable)) throw error;
    // An unavailable original cannot prove equivalence or lift a recorded negative conclusion.
    console.warn(`   ⚠ [verifier] ${error.message} 仅保留旧否决 ${subjectId.slice(0, 12)}…`);
    return subjectId;
  }
  console.log(
    `   ℹ [verifier] policy off，但当前 subject ${subjectId.slice(0, 12)}… 已有有效 ` +
      `verdict=${loaded.evidence.verdict} 报告（${loaded.evidence.md_path_rel}）——沿用该否决，不签发新凭证。`,
  );
  return subjectId;
}

/**
 * 沿用判据：签发时的材料视图与本轮重算视图在 **policy 无关的三面**上全等。
 *
 * 文件面**双向**核对（codex 实施 review 二轮 medium）：
 *   · 本轮材料面里的每个文件，签发时视图必须有同路径同哈希；
 *   · 签发时视图里**属于 manifest 面**（`phaseEvidenceManifestCandidatePaths`）的文件，
 *     本轮必须仍在且同哈希。
 * 单向比较漏掉删除——`resolvePhaseEvidenceManifest` 的可选条目「存在才纳入」，被删的可选
 * 输入（如 review 的 spec.md）整条从本轮 manifest 消失，正向遍历永远看不到它。
 *
 * 签发时视图多出来的 context-only 条目（contextFiles 带进去的源码/用例/图片，以及
 * `reports_dir_pattern` 落在 phase 目录内时被构建器当运行期产出排除掉的那些产物）仍**排除**
 * 在外——disabled 下算不出来，比较它们只会把"多否决"变成"少否决"。候选集与构建器共用
 * `createRuntimeArtifactPredicate`，归属判定逐字同源（codex 三轮 medium）。
 */
function carriedMaterialStillCurrent(
  prior: VerifierMaterialView,
  current: VerifierMaterialView,
  manifestFace: ReadonlySet<string>,
): boolean {
  if (prior.input_bindings_sha256 !== current.input_bindings_sha256) return false;
  if ((prior.gate_fingerprint ?? null) !== (current.gate_fingerprint ?? null)) return false;
  if (prior.script_checks.join('\n') !== current.script_checks.join('\n')) return false;
  const priorFiles = new Map(prior.files.map(f => [f.path, f.sha256]));
  const currentFiles = new Map(current.files.map(f => [f.path, f.sha256]));
  for (const [p, sha] of currentFiles) {
    if (!priorFiles.has(p) || priorFiles.get(p) !== sha) return false;
  }
  for (const [p, sha] of priorFiles) {
    if (!manifestFace.has(p)) continue;
    if (!currentFiles.has(p) || currentFiles.get(p) !== sha) return false;
  }
  return true;
}

/**
 * plan a9d4e7c2 T2：生成本轮 run 的 verifier **调用凭证**（短 request JSON）。
 *
 * 只在 `resolveVerifierPlan` 判 enabled 时调用。产物两样：
 *   · `verifier.request.<subject>.json`——独立核验执行者按 `prompt_path` 读取已签提示；
 *   · `summary.verifier_subject_id` / `summary.verifier_request`——闭环侧的身份锚。
 *
 * subject 按**实际审查材料**寻址：`prompt_sha256` 直接哈希磁盘 ai-prompt.md 原文，
 * 没有 canonical 投影、没有 telemetry 归一。相同材料复用同一 subject（既有验真 JSON
 * 照用，直接进 receipt）；材料变化必换 subject（check-receipt 指引重跑 verifier）。
 * 时间戳导致换 subject 是合法结果——**不得**为提高复用率去改造 prompt producer。
 *
 * 输入面刻意**不含整份 summary SHA**：base summary 以 closure_status=open 落盘、
 * finalizer 闭环时改写为 closed——整份 SHA 入 subject 会让正常闭环自锁。
 *
 * prompt 缺席（Step 4 崩栈已清理残留）或写盘失败 → 返回 null：summary 不写 verifier
 * 字段，闭环侧按"能力启用但凭证缺失"指引重跑 harness，绝不产生半截凭证。
 */
function issueVerifierRequest(input: {
  dir: string;
  report: ScriptReport;
  projectRoot: string;
  frameworkRoot: string;
  gateFingerprint: string | null;
  sourceCommitSha: string | null;
  worktreeDigest: string | null;
  material: VerifierMaterialView | null;
  promptAbs?: string;
}): { subjectId: string; requestRel: string; reportRel: string } | null {
  return issueWithExtensionVerifierMaterial(input.projectRoot, input.frameworkRoot, input.material?.files ?? [],
    () => writeVerifierRequest(input));
}

function writeVerifierRequest(input: Parameters<typeof issueVerifierRequest>[0]) {
  const promptAbs = input.promptAbs ?? path.join(input.dir, 'ai-prompt.md');
  const promptRaw = fs.existsSync(promptAbs) ? readTextOrNull(promptAbs) : null;
  if (promptRaw === null) {
    console.warn('   ⚠ [verifier-request] ai-prompt.md 不可读，本轮不生成 verifier 调用凭证。');
    return null;
  }
  // 生产路径 Step 4 必带审前材料视图；测试桩入口（writeRunSummaryBase 直调）退回按 prompt 字节寻址。
  const materialSha256 = input.material?.material_sha256 ?? computePromptSha256(promptRaw);
  const rel = (abs: string): string => path.relative(input.projectRoot, abs).replace(/\\/g, '/');
  const request = buildVerifierRequest({
    feature: input.report.feature,
    phase: input.report.phase,
    prompt_path: rel(promptAbs),
    prompt_sha256: computePromptSha256(promptRaw),
    material_sha256: materialSha256,
    gate_fingerprint: input.gateFingerprint,
    source_commit_sha: input.sourceCommitSha,
    worktree_digest: input.worktreeDigest,
  });
  const requestAbs = path.join(input.dir, verifierRequestFilename(request.subject_id));
  try {
    fs.writeFileSync(requestAbs, renderVerifierRequest(request), 'utf-8');
    if (input.material) writeVerifierMaterial(input.dir, request.subject_id, input.material);
  } catch (e) {
    console.warn(`   ⚠ [verifier-request] 凭证落盘失败：${(e as Error).message}`);
    return null;
  }
  // plan d2f7a9c4：报告路径与 request 同时定下来，写进 summary.verifier_report——
  // 调用方（phase executor / 主 agent）把 verifier 回复原样写到这里，永远不用自己拼路径。
  const reportAbs = path.join(input.dir, verifierReportMdFilename(request.subject_id));
  return { subjectId: request.subject_id, requestRel: rel(requestAbs), reportRel: rel(reportAbs) };
}

/** Late author arguments extend the current independent material; no checker or author is rerun. */
export function refreshVerifierRequestContext(input: {
  projectRoot: string; frameworkRoot: string; feature: string; phase: string; runId: string;
  additionalContextFiles?: readonly { label: string; content: string }[];
  resolvedInputs?: ResolvedPhaseInputs;
}): HarnessRunSummary | null {
  const dir = featurePhaseReportsDir(input.projectRoot, input.feature, input.phase, input.frameworkRoot);
  const summaryPath = path.join(dir, 'summary.json');
  const before = fs.readFileSync(summaryPath);
  const summary = JSON.parse(before.toString('utf8')) as HarnessRunSummary;
  if (!summary.verifier_request || !summary.verifier_subject_id) return null;
  const request = parseVerifierRequest(fs.readFileSync(path.resolve(input.projectRoot,
    validateProjectRelativePath(input.projectRoot, summary.verifier_request, 'verifier request')), 'utf8'));
  const material = readVerifierMaterialOrNull(dir, summary.verifier_subject_id);
  if (!request || !material || request.feature !== input.feature || request.phase !== input.phase
    || request.subject_id !== summary.verifier_subject_id || request.material_sha256 !== material.material_sha256) return null;
  if (hasChangedVerifierMaterialInputs({ ...input, summary })) return null;
  const context = [...repairDeclineContextFiles(input.projectRoot, input.feature, input.runId, input.frameworkRoot),
    ...(input.additionalContextFiles ?? [])];
  const files = new Map(material.files.map(file => [file.path, file.sha256]));
  let changed = false;
  for (const entry of context) {
    if (entry.label.startsWith('(')) continue;
    const file = validateProjectRelativePath(input.projectRoot, entry.label, 'independent context original');
    const sha = verifierMaterialFileHash({ ...input, file, schema: material.schema });
    if (files.get(file) !== sha) { files.set(file, sha); changed = true; }
  }
  if (!changed) return summary;
  const current = { ...material, files: [...files].map(([file, sha256]) => ({ path: file, sha256 }))
    .sort((a, b) => a.path.localeCompare(b.path)) };
  current.material_sha256 = computeMaterialSha256(current);
  const originalPrompt = fs.readFileSync(path.resolve(input.projectRoot,
    validateProjectRelativePath(input.projectRoot, request.prompt_path, 'verifier prompt')), 'utf8');
  const verifierPrompt = workflowVerifierPrompt(resolveWorkflowSpec(input.projectRoot, { frameworkRoot: input.frameworkRoot }), input.phase);
  const profile = loadResolvedProfile(input.projectRoot, loadFrameworkConfig(input.projectRoot), input.frameworkRoot);
  const templateText = verifierPrompt
    ? loadVerifierPromptTemplate(path.join(input.frameworkRoot, 'harness'), input.phase, profile, verifierPrompt) : originalPrompt;
  const itemReview = planVerifierItemReview({ ...input, currentMaterial: current, templateText,
    diagnosisRequired: summary.readiness_signals.some(signal => signal.id === 'verifier_repair_diagnosis' && signal.status === 'incomplete') });
  const scopedPrompt = verifierPrompt ? rebuildVerifierItemReviewPrompt(input.projectRoot, originalPrompt, templateText, itemReview, input.feature) : originalPrompt;
  const promptWithIssueGuide = scopedPrompt.replace(/^(### \(issue-verification evidence requirements\)\r?\n\r?\n```\r?\n)[\s\S]*?(?=\r?\n```)/m,
    (section, heading: string) => {
      const issues = readPhaseRepairIssues(input.projectRoot, input.feature, input.phase, input);
      return issues?.rows.length ? heading + verifierIssueEvidenceRequirements(input, request.subject_id, issues, current) : section;
    });
  const promptAbs = path.join(dir, `ai-prompt.${current.material_sha256}.md`);
  fs.writeFileSync(promptAbs, promptWithIssueGuide + '\n\n## 当前作者论据原件\n'
    + context.map(entry => `### ${entry.label}\n${entry.content}`).join('\n\n') + '\n', 'utf8');
  const report = JSON.parse(fs.readFileSync(path.join(dir, 'script-report.json'), 'utf8')) as ScriptReport;
  const issued = issueVerifierRequest({ dir, report, projectRoot: input.projectRoot, frameworkRoot: input.frameworkRoot, material: current, promptAbs,
    gateFingerprint: request.gate_fingerprint, sourceCommitSha: request.source_commit_sha, worktreeDigest: request.worktree_digest });
  if (!issued) return null;
  const updated = { ...summary, verifier_subject_id: issued.subjectId, verifier_request: issued.requestRel,
    verifier_report: issued.reportRel, ai_prompt: path.relative(input.projectRoot, promptAbs).replace(/\\/g, '/'),
    closure_status: 'open' as const, receipt_status: 'missing', next_action: 'run_verifier' };
  atomicWriteJson(summaryPath, updated);
  const evidence = loadPhaseEvidenceManifest(input.projectRoot, input.feature, input.phase);
  const output = evidence?.manifest.outputs.find(entry => path.resolve(input.projectRoot, entry.path) === summaryPath);
  // Preserve the executed check's original inputs; this action only publishes new independent material.
  if (evidence?.integrityOk && output?.sha256 === crypto.createHash('sha256').update(before).digest('hex')) {
    output.sha256 = crypto.createHash('sha256').update(fs.readFileSync(summaryPath)).digest('hex');
    evidence.manifest.aggregate_sha256 = recomputeManifestAggregate(evidence.manifest);
    writePhaseEvidenceManifest(input.projectRoot, evidence.manifest);
  }
  return updated;
}

/**
 * 当前 git HEAD（best-effort；非 git 环境返回 null）——run identity 锚。
 *
 * 缓存**按 projectRoot 分键**：生产里一个进程只服务一个工程，但 writer 已被 `export`，
 * 单进程内为两个不同工程各写一次 summary 是合法调用（单测即如此）。全局单值缓存会把第一个
 * 工程的 HEAD 算到第二个头上，落盘一份 `source_commit_sha` 与自身 HEAD 不符的 summary
 * （check-receipt 侧表现为 `slim_summary_source_sha_stale`）。
 */
const cachedHeadShaByRoot = new Map<string, string | null>();
function resolveGitHeadSha(projectRoot: string): string | null {
  const hit = cachedHeadShaByRoot.get(projectRoot);
  if (hit !== undefined) return hit;
  let sha: string | null;
  try {
    const r = spawnSync('git', ['rev-parse', 'HEAD'], { windowsHide: true, cwd: projectRoot, encoding: 'utf-8', shell: false });
    sha = r.status === 0 ? r.stdout.trim() : null;
  } catch {
    sha = null;
  }
  cachedHeadShaByRoot.set(projectRoot, sha);
  return sha;
}

/** 原子写 JSON（tmp+rename）——崩溃不留半截文件。 */
function atomicWriteJson(absPath: string, value: unknown): void {
  const tmp = `${absPath}.tmp`;
  fs.writeFileSync(tmp, JSON.stringify(value, null, 2), 'utf-8');
  fs.renameSync(tmp, absPath);
}

/**
 * t2 receipt-slim：closure patch——只定稿 receipt_status/closure_status/next_action 三字段。
 * check-receipt 独立 CLI 通过时由 applyClosurePatchFromReceiptValidation 定稿（含 manifest 封装序）；
 * 本函数负责 harness 在跑（in-run best-effort 校验）后的同义收敛：写入值与 check-receipt
 * PASS 路径一致（byte-stable），不会使已生成的 evidence-manifest 哈希失效。
 */
function patchRunSummaryClosure(
  projectRoot: string,
  report: ScriptReport,
  base: HarnessRunSummary,
  receiptValidation: ReturnType<typeof tryValidateReceipt> | null,
  frameworkRoot: string,
  onCurrentDisposition?: (disposition: CurrentDisposition | undefined) => void,
): HarnessRunSummary {
  // 该 phase 自身脚本 verdict（如 exit 的 script-report PASS），不再被误判为"未闭环"。
  const closureTrack = resolveFeatureTrack(loadFeatureTrackDecl(projectRoot, report.feature));
  const closed = resolvePhaseClosureSource(closureTrack, base.verdict, base.closure_status) !== 'open';
  const featureScoped = report.feature && report.feature !== GLOBAL_FEATURE_SENTINEL
    && !isPhaseGlobalInWorkflow(resolveWorkflowSpec(projectRoot, { frameworkRoot }), report.phase);
  const currentDisposition = featureScoped ? resolveCurrentDisposition(readCurrentDispositionInput({ projectRoot,
    frameworkRoot, feature: report.feature, chain: [report.phase], runId: base.run_id,
    currentResults: [{ phase: report.phase, summary: base, checks: report.checks }] })) : undefined;
  onCurrentDisposition?.(currentDisposition);
  const currentWork = currentDisposition ? phaseCompletionProblems(currentDisposition, [report.phase])
    .some(problem => !['closure_commit_present', 'lineage_fresh', 'attestation_present', 'quality_axes_valid'].includes(problem.id)
      && (problem.owner ?? problem.phase) === report.phase) : false;
  const patched: HarnessRunSummary = {
    ...base,
    next_action: closed && !currentWork ? 'phase_closed_wait_user' : base.next_action,
    receipt_status: receiptValidation?.status,
    closure_status: closed ? 'closed' : 'open',
  };
  const dir = featurePhaseReportsDir(projectRoot, report.feature, report.phase, frameworkRoot);
  atomicWriteJson(path.join(dir, 'summary.json'), patched);
  return patched;
}

/** An early exit is still this check's current result: emit it so the runtime hands its repairs to the work owner. */
function printQuickCheckResult(projectRoot: string, frameworkRoot: string, report: ScriptReport, summary: HarnessRunSummary): void {
  const runId = process.env.MAISON_GOAL_RUN_ID?.trim();
  const currentResults = [{ phase: report.phase, summary, checks: report.checks }];
  const disposition = resolveCurrentDisposition(readCurrentDispositionInput({ projectRoot, frameworkRoot, feature: report.feature, chain: [report.phase], runId, currentResults }));
  printStableSummary(summary, currentCompletionEvaluation({ projectRoot, frameworkRoot, feature: report.feature, chain: [report.phase], runId, currentResults }, disposition));
}

function printStableSummary(summary: HarnessRunSummary, evaluation?: import('./scripts/utils/goal-failure-classifier').CompletionEvaluation): void {
  console.log('');
  console.log('HARNESS_SUMMARY');
  if (evaluation) console.log('current_check_result=' + JSON.stringify({ phase: summary.phase, evaluation }));
  console.log(`phase=${summary.phase}`);
  console.log(`feature=${summary.feature}`);
  console.log(`verdict=${summary.verdict}`);
  console.log(`blocker_count=${summary.blocker_count}`);
  console.log(`summary_json=${summary.summary_json}`);
  console.log(`next_action=${summary.next_action}`);
  if (summary.closure_status) {
    console.log(`closure_status=${summary.closure_status}`);
  }
  if (summary.compile_first_error) {
    const e = summary.compile_first_error;
    const loc = e.file ? `${e.file}${e.line != null ? ':' + e.line : ''}` : '(no file)';
    console.log(`compile_first_error=${loc} — ${e.message}${e.kind ? ` [${e.kind}]` : ''}`);
  }
  if (summary.run_statuses.length > 0) {
    console.log('run_statuses:');
    for (const status of summary.run_statuses) {
      console.log(`  - ${status.id}: ${status.status}${typeof status.can_claim_done === 'boolean' ? `, can_claim_done=${status.can_claim_done ? 'YES' : 'NO'}` : ''}`);
    }
  }
  if (summary.blockers.length > 0) {
    console.log('blockers:');
    for (const b of summary.blockers) {
      console.log(`  - ${b.id}${b.classification ? ` (${b.classification})` : ''}`);
    }
  }
  // plan f7045213 §4.3：被披露（不阻断）的失败在控制台渲染一次——没人看清单等于没处理。
  if (summary.disclosed_failures?.length) {
    console.log('disclosed_failures:');
    for (const d of summary.disclosed_failures) {
      console.log(`  - ${d.id} [${d.protects}/${d.severity}]: ${d.details_excerpt.split('\n')[0]}`);
    }
  }
  // codex P2：readiness_signals 此前只写 summary.json、从不打印——PASS 场景下的"值得单独提醒"
  // 信号（如 fidelity_capability_clamped）用户永远看不到。通用打印，非仅本次改动的信号受益。
  if (summary.readiness_signals.length > 0) {
    console.log('readiness_signals:');
    for (const s of summary.readiness_signals) {
      console.log(`  - ${s.id} [${s.status}]: ${s.message}`);
    }
  }
  console.log('END_HARNESS_SUMMARY');
}

/**
 * 脚本 PASS 后的控制台指引（plan a9d4e7c2 复评 P2）——**按机器投影 `next_action` 渲染**。
 *
 * 旧写法是"只要 summary 里有 verifier_request 就叫人去投给 verifier"，那与材料寻址契约
  * 直接冲突：当前 subject 已有验真 PASS 证据时，正确动作是直接 `--sync-closure`，
 * 而对同一 subject 再跑一次 verifier 只会撞出 conflict。
 *
 * 抽成纯函数是为了让"控制台说了什么"可被断言——只断 summary 字段挡不住渲染层自说自话。
 */
function stageVerifierGuidance(
  summary: { verdict?: string; verifier_request?: string; verifier_report?: string;
    readiness_signals?: ReadonlyArray<{ id: string; message: string }> },
  phase: string,
  feature: string,
  outerGoalRerun = false,
): string {
  const request = summary.verifier_request ?? 'summary.verifier_request';
  const report = summary.verifier_report ?? 'summary.verifier_report';
  const result = `当前检查=${summary.verdict ?? 'PASS'}，request=${request}，报告目标=${report}`;
  const diagnosis = summary.readiness_signals?.find(signal => signal.id === 'verifier_repair_diagnosis')?.message;
  const detail = diagnosis ? ' ' + diagnosis : '';
  if (outerGoalRerun) {
    return result + '。结束本轮并交回检查状态与两个路径，由当前 Goal runtime 派独立核验并重算处置。' + detail;
  }
  return result + '。按当前客户端绑定本轮模型，执行并等待：npx ts-node harness-runner.ts --execute-verifier --phase '
    + phase + ' --feature ' + feature + '。' + detail;
}

const STAGE_VERIFIER_ACTIONS = ['run_verifier_then_receipt', 'rerun_verifier_with_current_request', 'run_verifier_for_repair'];

export function buildPassGuidanceLines(
  summary: Pick<HarnessRunSummary, 'next_action' | 'verifier_request' | 'verifier_subject_id' | 'verifier_report'>,
  plan: Pick<VerifierPlan, 'message'>,
  phase: string,
  feature: string,
  outerGoalRerun = false,
): string[] {
  const syncHint = outerGoalRerun
    ? '  📝 工作完成后回传结果与证据路径，由 Goal runtime 正式检查和收口。'
    : '  📝 下一步：按 summary/verifier/policy 收口 → npx ts-node harness-runner.ts --sync-closure --phase ' + phase + ' --feature ' + feature;
  switch (summary.next_action) {
    case 'run_verifier_then_receipt':
    case 'rerun_verifier_with_current_request':
    case 'run_verifier_for_repair':
      return [`  📤 ${stageVerifierGuidance(summary, phase, feature, outerGoalRerun)}`];
    case 'fill_receipt_then_sync_closure':
      return [
        summary.verifier_subject_id
          ? '  ♻️ 当前审查材料的 verifier 证据已验真可复用，**无需重跑 verifier**'
          : `  ℹ verifier: ${plan.message}`,
        syncHint,
      ];
    case 'fix_verifier_findings_then_rerun_harness':
      return [
        '  🔧 当前统一处置仍有必修任务：按原报告与责任方修改材料，再由原验证方复验；原始总判保留。',
      ];
    default:
      return [`  ➡️  next_action = ${summary.next_action}`];
  }
}

/**
 * plan 07a41ec6 T9：summary 输出末尾唯一一行动作指令。不新增状态——只是把 verdict / next_action /
 * 首个 blocker 投影成"现在该做什么"，让执行者不必再读 framework 源码或整份报告去猜。
 */
export function buildNextLine(
  summary: {
    verifier_report?: string;
    verdict: string;
    next_action?: string;
    script_report?: string;
    verifier_request?: string;
    blockers?: ReadonlyArray<{ id: string; details_excerpt?: string; suggestion?: string }>;
    blocking_skips?: ReadonlyArray<{ id: string; blocking_class?: string; details_excerpt?: string; suggestion?: string }>;
    readiness_signals?: ReadonlyArray<{ id: string; message: string }>;
    repair_candidates?: HarnessRunSummary['repair_candidates'];
    closure_status?: string;
  },
  phase: string,
  feature: string,
  opts?: {
    /**
     * D2.5（plan 3a7f9c12）：本轮由 goal 外层 runner 在 invocation 结束后重跑 gate harness。
     * 缺省 false = 保守告知调用方自己重跑（多跑一次只是浪费；少跑一次则本阶段卡死）。
     */
    outerGoalRerun?: boolean;
    currentDisposition?: CurrentDisposition;
    responsibility?: RepairResponsibilityContext;
  },
): string {
  const disposition = opts?.currentDisposition;
  const pendingVerifier = disposition?.completionBlocking.some(problem => problem.phase === phase
    && problem.id === 'attestation_present' && problem.action === 'verify');
  if (summary.verifier_request && (pendingVerifier || !disposition && STAGE_VERIFIER_ACTIONS.includes(summary.next_action ?? ''))) {
    const route = stageVerifierGuidance(summary, phase, feature, opts?.outerGoalRerun);
    return 'NEXT: ' + route + (disposition ? ' ' + renderCurrentDisposition(disposition).split('\n').join('；') : '');
  }
  if (disposition) return 'NEXT: ' + renderCurrentDisposition(disposition).split('\n').join('；');
  const rerun = `然后重跑：npx ts-node harness-runner.ts --phase ${phase} --feature ${feature}`;
  const firstLine = (s: string | undefined): string => (s ?? '').split(/\r?\n/)[0].trim();
  const tasks = summary.repair_candidates ?? [];
  if (tasks.length && ['fix_verifier_findings_then_rerun_harness', 'fill_receipt_then_sync_closure', 'phase_closed_wait_user'].includes(summary.next_action ?? '')) {
    const work = tasks.map(candidate => {
      const resolved = resolveRepairResponsibility({ ...opts?.responsibility, currentPhase: phase, target: candidate });
      return { candidate, owner: resolved.owner, action: 'repair' };
    });
    const describe = ({ candidate, owner }: typeof work[number]): string => `${candidate.id}（责任=${owner ?? '待既有责任链确定'}）：${candidate.summary}；产物=${candidate.files.join(', ') || '见原报告'}；依据=${formatRepairEvidenceRefs(candidate).join(' ') || summary.verifier_report || summary.script_report || '见上述逐项原始引用'}`;
    const owned = work.filter(item => item.owner === phase && item.action === 'repair');
    const handoffs = work.filter(item => item.owner !== phase && item.action === 'repair');
    const verification = work.filter(item => item.action !== 'repair');
    const details = [
      summary.closure_status === 'closed' ? '既有闭环证明保留' : '',
      owned.length ? `当前本职责必修任务：${owned.map(describe).join('；')}` : '',
      handoffs.length ? `他职责交接任务：${handoffs.map(describe).join('；')}；沿既有责任链交合法 owner 处理` : '',
      verification.length ? `当前待核任务：${verification.map(describe).join('；')}；由原验证方按当前材料核实` : '',
      summary.blockers?.length ? `当前 ${summary.blockers.length} 个 blocker：${summary.blockers.map(blocker => {
        const hint = firstLine(blocker.suggestion) || firstLine(blocker.details_excerpt);
        return `${blocker.id}${hint ? `（${hint}）` : ''}`;
      }).join('；')}` : '',
    ].filter(Boolean);
    if (owned.length) {
      details.push('按原报告与验收修复本职责产物，由原验证方复验后再闭环', opts?.outerGoalRerun
        ? '工作完成后回传结果与证据路径，由 goal runtime 正式 gate 和统一收口' : rerun);
    } else if (summary.verdict !== 'PASS' || summary.next_action === 'fix_verifier_findings_then_rerun_harness' || verification.length) {
      details.push(`原始 ${summary.verdict} 结论保留；待责任方完成并由原验证方复验后，按更新的统一处置继续`);
    } else if (opts?.outerGoalRerun) {
      details.push('按本次冻结目标回传结果与证据路径，由 goal runtime 正式 gate 和统一收口；他职责交接不代表本次工作或 Feature 已完成');
    } else if (summary.next_action === 'fill_receipt_then_sync_closure') {
      details.push(`跑 check-receipt --phase ${phase} --feature ${feature}（或 harness-runner --sync-closure）收口本阶段`);
    } else {
      details.push('本阶段已闭环；停下等待用户指令，不要自行进入下一阶段');
    }
    return `NEXT: ${details.join('；')}。`;
  }
  if (summary.verdict === 'PASS' && opts?.outerGoalRerun
    && ['fill_receipt_then_sync_closure', 'phase_closed_wait_user'].includes(summary.next_action ?? '')) {
    return 'NEXT: 本轮中间检查 PASS；继续完成冻结目标与尚未完成的返修任务。工作完成后回传结果与证据路径，由 goal runtime 正式 gate 和统一收口；自检 PASS 不代表本次工作已经完成。';
  }
  const diagnosis = summary.readiness_signals?.find(signal => signal.id === 'verifier_repair_diagnosis')?.message;
  if (diagnosis && !summary.verifier_request && summary.verdict !== 'PASS') {
    return `NEXT: ${diagnosis}；具体检查与原报告见 ${summary.script_report ?? 'script-report.json'}；${rerun}。`;
  }
  if (summary.verdict !== 'PASS') {
    const gaps = requiredSummaryCheckGaps(summary).filter(check => check.blocking_class === 'framework_internal');
    if (!(summary.blockers?.length) && gaps.length) return `NEXT: 必需检查未取得结论（${gaps.map(check => check.id).join(', ')}），产品结论未知；请 AgentMaison 维护者修复检查后重新发起同一请求，保留有效产物并复验受影响阶段，勿无变化重试。`;
    // codex review：一轮处理全部已知阻断再重跑——列出全部 blocker（最多 6 条），不是只给第一个。
    const blockers = summary.blockers ?? [];
    if (blockers.length > 0) {
      const items = blockers.slice(0, 6).map(b => {
        const hint = firstLine(b.suggestion) || firstLine(b.details_excerpt);
        return `${b.id}${hint ? `（${hint}）` : ''}`;
      });
      const more = blockers.length > 6 ? `…另 ${blockers.length - 6} 条见 ${summary.script_report ?? 'script-report.json'}` : '';
      const deriveDiagnosis = phase === 'testing' && blockers.some(b => b.id === 'device_test_run')
        ? `；最新派生覆盖、路径、mtime 与完整 lint/suggested_fix 见 ${summary.script_report ?? 'script-report.json'} 的 device_test_run.structured.derive_hint；hint 文件只保存源语义基线`
        : '';
      return `NEXT: 一轮修完全部 ${blockers.length} 个 blocker：${items.join('；')}${more ? `；${more}` : ''}${deriveDiagnosis}；${rerun}`;
    }
    return `NEXT: 按 ${summary.script_report ?? 'script-report.json'} 的 FAIL/INCOMPLETE 项一轮修完；${rerun}`;
  }
  switch (summary.next_action) {
    case 'fill_receipt_then_sync_closure':
      return `NEXT: 跑 check-receipt --phase ${phase} --feature ${feature}（或 harness-runner --sync-closure）收口本阶段`;
    case 'fix_verifier_findings_then_rerun_harness':
      return `NEXT: 按当前统一处置完成本职责必修项，逐项依据见 ${summary.verifier_report ?? summary.script_report ?? '原报告'}；一般建议按原结论披露；${rerun}`;
    case 'phase_closed_wait_user':
      return 'NEXT: 本阶段已闭环；停下等待用户指令，不要自行进入下一阶段';
    default:
      return `NEXT: next_action=${summary.next_action ?? '?'}；按上方指引执行`;
  }
}

/** 本轮 verifier 证据现状（仅在 plan=enabled 时有意义）。 */
type VerifierEvidenceState = 'not_applicable' | 'absent' | 'pass' | 'fail' | 'invalid';

/**
 * D2.5（plan 3a7f9c12）：本轮 harness 结束后，**goal 外层 runner 会不会自己再跑一次
 * gate harness**（主循环 agent 返回后无条件 `runHarnessPhase`）。会跑 → agent 写完
 * verifier 报告就该结束本轮，再自跑一次纯属重复。
 *
 * 判据刻意比 `isAgentSideGoalHarness()` 更严：光有环境变量不算——残留的
 * `MAISON_GOAL_RUN_ID` 会把普通交互轮误判成 goal 轮，然后没有任何人重算候选，阶段卡死。
 * 三件事都成立才承认编排仍会重跑（codex 一轮 medium：只查文件可读不够）：
 *  ① 本次 invocation 带着编排发下来的 attempt 身份（`MAISON_GOAL_ATTEMPT`，与 run id
 *    同批注入——见 goal-phase-runtime 的 gateInjectedEnv）；缺席=残留环境变量；
 *  ② 盘上读得到**该 run 自己的** run-control；
 *  ③ 该 run 的 owner 仍是 `active`。`released` / `orphaned_session` 表示编排已交出或
 *    失联——此时没人会重算候选；`quiescing` 表示正在收尾，同样不承诺再跑一轮。
 * 任一不成立就保守返回 false（多跑一次 harness 只是浪费，少跑一次是死锁）。
 */
function outerGoalHarnessWillRerun(projectRoot: string, feature: string): boolean {
  if (!isAgentSideGoalHarness()) return false;
  const runId = process.env.MAISON_GOAL_RUN_ID?.trim();
  if (!runId || !process.env.MAISON_GOAL_ATTEMPT?.trim()) return false;
  try {
    const control = readRunControl(
      path.join(featureDir(projectRoot, feature), 'goal-runs', runId),
      runId,
    );
    return control?.owner?.state === 'active';
  } catch {
    return false;
  }
}

function decideNextAction(
  report: ScriptReport,
  blockers: HarnessRunSummary['blockers'],
  runStatuses: HarnessRunSummary['run_statuses'],
  blockingSkips: HarnessRunSummary['blocking_skips'],
  readinessSignals: HarnessRunSummary['readiness_signals'],
  opts?: {
    effectiveVerdict?: string;
    capabilityBlocked?: boolean;
    /** plan d2f7a9c4：verifier 二态 —— 缺省按 enabled 处理（旧调用点兼容）。 */
    verifierMode?: 'disabled' | 'enabled';
    /** 当前 subject 的证据现状；enabled 时由 writer 探测后传入。 */
    verifierEvidence?: VerifierEvidenceState;
    /**
     * D1/D2（plan 3a7f9c12）：本轮已按 D1 窄例外签发诊断 request，且当前 subject 还没有
     * 可用正文。**必须最先处理**——UT 面板的 `can_claim_done=NO` 分支在下面，产品 FAIL 的
     * UT 诊断恰恰恒满足它，落进去就会把调用方指去"修 run_status"（那正是 verifier 要核对
     * 的东西），诊断永远轮不到。资格已由 canProduceVerifierRequest 排除全部材料/环境失败，
     * 前置于具名 blocker 链不会吞掉任何真实的先修出路。
     */
    repairDiagnosisNeedsVerifier?: boolean;
    currentDisposition?: CurrentDisposition;
  },
): string {
  const currentWork = opts?.currentDisposition ? phaseCompletionProblems(opts.currentDisposition, [report.phase])
    .filter(problem => !['closure_commit_present', 'lineage_fresh', 'attestation_present', 'quality_axes_valid'].includes(problem.id)) : [];
  const ownedWork = currentWork.filter(problem => (problem.owner ?? problem.phase) === report.phase);
  if (ownedWork.some(problem => problem.action === 'verify' && problem.id.startsWith('open_finding:'))
    && !ownedWork.some(problem => problem.action === 'repair' || problem.action === 'wait')) {
    return 'run_verifier_for_repair';
  }
  if (opts?.repairDiagnosisNeedsVerifier === true) return 'run_verifier_for_repair';
  if (ownedWork.some(problem => problem.action === 'repair' && problem.id.startsWith('open_finding:'))) {
    return 'fix_verifier_findings_then_rerun_harness';
  }
  // plan c8e5b3f1 t2：effective verdict = 顶层钳制后的最终值（capability blocked 时 ≠ legacy PASS）。
  // 开头的 legacy INCOMPLETE/device-external 分支保持原语义（legacy 变 INCOMPLETE 的唯一路径就是
  // device-external 例外），不得换成 effective。
  if (report.summary.verdict === 'INCOMPLETE' && report.checks.some(check => isRequiredCheckGap(check))) {
    return 'resolve_blocking_skips_then_rerun';
  }
  if (report.summary.verdict === 'INCOMPLETE') {
    return report.phase === 'testing' ? 'device_ready_then_rerun_testing' : 'device_ready_then_rerun_ut';
  }
  if (blockers.some(b => b.classification === 'install_downgrade_self_healable' || b.details_excerpt.includes('selfHealable'))) {
    return 'set_HARNESS_DEVICE_TEST_UNINSTALL_BEFORE_INSTALL_then_rerun';
  }
  if (blockers.some(b => b.classification === 'install_needs_confirmation' || b.details_excerpt.includes('needsConfirmation'))) {
    return 'confirm_install_action_then_rerun_ut';
  }
  if (blockers.some(b => b.classification === 'stale_diff_base' || b.details_excerpt.includes('stale_diff_base'))) {
    return 'rerun_with_HARNESS_DIFF_BASE_REF_working';
  }
  if (blockers.some(b => b.classification === 'project_dependency_install_failed')) {
    return 'resolve_dependency_install_blocker_then_rerun';
  }
  if (blockers.some(b => b.classification === 'project_dependency_undeclared')) {
    return 'declare_dependencies_then_rerun';
  }
  if (blockers.some(b => b.classification === 'project_dependency_missing')) {
    return 'resolve_project_dependencies_then_rerun';
  }
  if (blockers.some(b => b.classification?.startsWith('missing_') || b.details_excerpt.includes('review_context'))) {
    return 'complete_review_context_then_rerun';
  }
  if (blockers.some(b => b.classification === 'external_project_build_blocker')) {
    return 'defer_external_blocker_or_fix_project_build_then_rerun';
  }
  if (runStatuses.some(s => s.can_claim_done === false)) {
    return 'fix_run_status_blockers_then_rerun';
  }
  // plan c8e5b3f1 t2 C：capability 动作插在具名 blocker 链与 run_status 之后、readiness 通用动作
  // 之前。位置不算保证——必须显式前置条件（真实 blocker/SKIP/run-status 在场时一律不给 capability 动作）。
  if (
    opts?.capabilityBlocked === true &&
    blockers.length === 0 &&
    blockingSkips.length === 0 &&
    !runStatuses.some(s => s.can_claim_done === false)
  ) {
    return 'resolve_capability_inputs_then_rerun';
  }
  if (readinessSignals.some(s => s.id !== 'verifier_repair_diagnosis' && s.status === 'incomplete')) {
    return 'complete_readiness_warnings_then_continue';
  }
  // plan c8e5b3f1 t2 C：最后的 PASS 判定用 effective verdict——capability blocked（effective≠PASS）
  // 时不得落 run_verifier_then_receipt。
  const effectiveVerdict = opts?.effectiveVerdict ?? report.summary.verdict;
  if (effectiveVerdict === 'PASS' && blockingSkips.length > 0) {
    return 'review_blocking_skips_then_verifier';
  }
  if (effectiveVerdict === 'PASS') {
    // plan a9d4e7c2 P1-3：脚本 PASS 之后到底该干什么，取决于 verifier 能力与证据现状——
    // 旧实现恒返回 `run_verifier_then_receipt`，于是 disabled 的阶段被指去跑一个不存在的
    // verifier，已有 PASS 证据的阶段被指去重跑（同 subject 重跑只会造 conflict）。
    const mode = opts?.verifierMode ?? 'enabled';
    // S0b（plan 7b3e9a15 D1）：'fail' 必须**先于** disabled 早退处理。policy off 下 writer
    // 仍可能沿用当前 subject 的有效负面报告（resolveCarriedVerifierSubject），若让 disabled
    // 先返回闭环指令，这条 case 永远读不到，等于把已有的否决换成一句"去填回执"。
    // 同 subject 重跑 verifier 只会撞出 conflict：必须先改材料，让 subject 换代。
    if (opts?.verifierEvidence === 'fail') return 'fix_verifier_findings_then_rerun_harness';
    if (mode === 'disabled') return 'fill_receipt_then_sync_closure';
    switch (opts?.verifierEvidence) {
      case 'pass':
        return 'fill_receipt_then_sync_closure';
      case 'invalid':
        return 'rerun_verifier_with_current_request';
      default:
        return 'run_verifier_then_receipt';
    }
  }
  if (blockers.some(b => b.id === 'ut_no_src_mutation' && /baseRef 可能过旧|HARNESS_DIFF_BASE_REF=working/.test(b.details_excerpt))) {
    return 'rerun_with_HARNESS_DIFF_BASE_REF_working';
  }
  if (blockingSkips.length > 0) {
    return 'resolve_blocking_skips_then_rerun';
  }
  return 'fix_blockers_then_rerun';
}

export { extractFailureClassification } from './scripts/utils/repair-candidates';

function excerpt(text: string, max: number): string {
  const compact = text.replace(/\r/g, '').trim();
  return compact.length <= max ? compact : `${compact.slice(0, max)}...`;
}

function extractCanClaimDone(details: string): boolean | undefined {
  const match = details.match(/can_claim_done:\s*(YES|NO)/i);
  if (!match) return undefined;
  return match[1].toUpperCase() === 'YES';
}

const CODING_COMPILE_CHECK_IDS = new Set(['coding_compile', 'coding_hvigor_build']);

function extractCompileFirstError(report: ScriptReport): HarnessRunSummary['compile_first_error'] | undefined {
  if (report.phase !== 'coding') return undefined;
  const compileCheck = report.checks.find(
    c => CODING_COMPILE_CHECK_IDS.has(c.id) && c.status === 'FAIL',
  );
  if (!compileCheck) return undefined;

  const details = compileCheck.details ?? '';
  const kind = compileCheck.failure_kind ?? extractFailureClassification(details);

  const parsedLine = details.match(/^\s*-\s+(\S+?):(\d+)\s{2,}\S*\s{2,}(.+)$/m);
  if (parsedLine) {
    return {
      file: parsedLine[1].trim(),
      line: Number(parsedLine[2]),
      message: parsedLine[3].trim(),
      kind,
    };
  }

  const atFile = details.match(/At File:\s*([^\r\n]+?):(\d+)(?::\d+)?/i);
  const errMsg = details.match(/Error Message:\s*([^\r\n]+)/i);
  if (atFile || errMsg) {
    return {
      file: atFile?.[1]?.trim(),
      line: atFile ? Number(atFile[2]) : undefined,
      message: (errMsg?.[1] ?? '编译失败，详见完整日志').trim(),
      kind,
    };
  }

  const cannotFind = details.match(/Cannot find module\s+['"]([^'"]+)['"]/);
  if (cannotFind) {
    return {
      message: `Cannot find module '${cannotFind[1]}'`,
      kind: kind ?? 'project_dependency_missing',
    };
  }

  if (kind) {
    return { message: compileCheck.suggestion ?? 'coding_compile 失败，详见 script-report', kind };
  }
  return undefined;
}

export function buildReadinessSignals(report: ScriptReport): HarnessRunSummary['readiness_signals'] {
  const signals: HarnessRunSummary['readiness_signals'] = [];

  if (report.phase === 'docs') {
    const docFreshness = report.checks.find(c => c.id === 'doc_freshness');
    if (docFreshness?.status === 'SKIP') {
      signals.push({
        id: 'doc_freshness_effective',
        status: 'unknown',
        source_check: 'doc_freshness',
        message: docFreshness.details,
      });
    }
  }

  if (report.phase === 'catalog') {
    const modules = report.checks.find(c => c.id === 'modules_is_list');
    if (modules?.status === 'WARN' && /为空/.test(modules.details)) {
      signals.push({
        id: 'bootstrap_incomplete',
        status: 'incomplete',
        source_check: 'modules_is_list',
        message: modules.details,
      });
    }
  }

  if (report.phase === 'glossary') {
    const terms = report.checks.find(c => c.id === 'terms_is_list');
    if (terms?.status === 'WARN' && /为空/.test(terms.details)) {
      signals.push({
        id: 'bootstrap_incomplete',
        status: 'incomplete',
        source_check: 'terms_is_list',
        message: terms.details,
      });
    }
  }

  // E2 P2（codex review）：钳制事实此前只落在 fidelity_target_declared 这个 PASS check 的
  // details 里——summary.json 不收 PASS check，goal run 全绿时用户/runner 看不到降级发生过。
  // readiness_signals 是本文件既有的"PASS 但值得单独提醒"通道，接进来即最小成本获得可见性。
  const fidelityDeclared = report.checks.find(c => c.id === 'fidelity_target_declared');
  if (fidelityDeclared?.status === 'PASS' && fidelityDeclared.details.includes('能力钳制')) {
    signals.push({
      id: 'fidelity_capability_clamped',
      status: 'ready',
      source_check: 'fidelity_target_declared',
      message: fidelityDeclared.details,
    });
  }

  if (report.phase === 'ut') {
    const test = report.checks.find(c => c.id === 'ut_hvigor_test');
    const build = report.checks.find(c => c.id === 'ut_hvigor_build');
    if (
      build?.status === 'PASS' &&
      test?.status === 'FAIL' &&
      (test.blocking_class === 'externalBlocked' || test.failure_kind === 'device_blocked')
    ) {
      signals.push({
        id: 'compile_passed_device_blocked',
        status: 'incomplete',
        source_check: 'ut_hvigor_test',
        message:
          '宿主测试模块编译已通过，但真机/模拟器不可用；summary.verdict=INCOMPLETE，不视为 UT 阶段完成。',
      });
    }
  }

  if (report.phase === 'testing') {
    // plan 1741b6f2 T3：review 后源码漂移由 review_closure_attestation 单次裁决为 WARN，
    // 但 testing 常常是链上最后一个阶段——没有下一阶段可以承接"所需复核"。测试报告在本轮
    // 更早的时点就已生成，读盘只会拿到上一轮，故走本轮 report 的 readiness 通道披露。
    const postReviewDrift = report.checks.find(c => c.id === 'review_closure_attestation');
    if (postReviewDrift?.status === 'WARN') {
      signals.push({
        id: 'post_review_source_drift_unreviewed',
        status: 'unknown',
        source_check: 'review_closure_attestation',
        message: postReviewDrift.details,
      });
    }
    const install = report.checks.find(c => c.id === 'device_test_install');
    const build = report.checks.find(c => c.id === 'device_test_build');
    if (
      build?.status === 'PASS' &&
      install?.status === 'FAIL' &&
      (install.blocking_class === 'externalBlocked' || install.failure_kind === 'device_blocked')
    ) {
      signals.push({
        id: 'compile_passed_device_blocked',
        status: 'incomplete',
        source_check: 'device_test_install',
        message:
          '主应用 HAP 已就绪，但真机/模拟器不可用；summary.verdict=INCOMPLETE，不视为 testing 阶段完成。',
      });
    }
  }

  return signals;
}

/**
 * plan c8e5b3f1 t2 A：blocked capability 的通用诊断 readiness signals（capability_input_unresolved）。
 * 从 report.capability_resolutions 确定性提取 active ∧ blocked 的事实（按 capability id 稳定排序）；
 * message 只转述 capability/input/attempt/dependency，requirement 专属话术只经 fact.unresolved[].detail
 * 原样带出（derive.requirement 自己的 detail），不在此硬编码。applicability invalid 的 blocked（无
 * 普通 input attempt）也产出，避免整项静默漏掉。
 */
function capabilityBlockedReadinessSignals(report: ScriptReport): HarnessRunSummary['readiness_signals'] {
  return collectBlockedCapabilityFacts({ capabilities: report.capability_resolutions }).map((fact) => {
    const parts = fact.unresolved.length > 0
      ? fact.unresolved.map((u) => {
          // 展示**全部**相关 dependency path（不只第一个），保证尝试路径可诊断（review P2）。
          const deps = u.dependencies.filter((d) => !!d.path).map((d) => `${d.path}${d.exists ? '' : '(missing)'}`).join(', ');
          return `input=${u.input} source=${u.source}` +
            (u.detail ? `: ${u.detail}` : '') +
            (deps ? ` path=[${deps}]` : '');
        }).join('；')
      // applicability invalid 的 blocked：展示 provider + 全部 applicability_dependencies path（review P2）。
      : `applicability invalid（provider=${fact.applicability_provider ?? 'n/a'}` +
        (fact.applicability_dependencies.length > 0
          ? `，path=[${fact.applicability_dependencies.map((d) => `${d.path}${d.exists ? '' : '(missing)'}`).join(', ')}]` : '') +
        `）`;
    return {
      id: 'capability_input_unresolved',
      status: 'incomplete' as const,
      source_check: fact.capability,
      message: `capability=${fact.capability} 输入未解析：${parts}`,
    };
  });
}

// --------------------------------------------------------------------------
// 脚本 Harness 调度
// --------------------------------------------------------------------------

async function runScriptHarness(harnessRoot: string, context: CheckContext): Promise<CheckResult[]> {
  const checkerPath = path.join(harnessRoot, 'scripts', `check-${context.phase}.ts`);

  if (!fs.existsSync(checkerPath)) {
    console.log(`   ⊘ 脚本检查器 check-${context.phase}.ts 尚未实现，跳过脚本检查`);
    return [{
      id: `${context.phase}_checker_not_found`,
      category: 'structure',
      description: `check-${context.phase}.ts 检查脚本尚未实现`,
      severity: 'MINOR',
      status: 'SKIP',
      details: `脚本检查器文件 ${checkerPath} 不存在，所有脚本检查项跳过。`,
    }];
  }

  try {
    if (!context.reportReconcileOnly) {
      try {
        const hdc = require('./scripts/utils/hdc-runner') as {
          resetHdcUsed?: () => void;
        };
        hdc.resetHdcUsed?.();
      } catch {
        /* non-hmos profile — no hdc shim */
      }
    }

    const checkerModule = require(checkerPath);
    const checker: PhaseChecker = checkerModule.default || checkerModule.checker || checkerModule;

    if (typeof checker.check !== 'function') {
      console.error(`   ✗ check-${context.phase}.ts 未导出有效的检查器 (需要 { check(ctx): Promise<CheckResult[]> })`);
      return [{
        id: `${context.phase}_checker_invalid`,
        category: 'structure',
        description: `check-${context.phase}.ts 导出格式无效`,
        severity: 'MINOR',
        status: 'SKIP',
        details: '检查器必须导出 { phase, check(ctx) } 或 default export。',
      }];
    }

    console.log(`   ▶ 执行 check-${context.phase}.ts ...`);
    return await checker.check(context);
  } catch (err) {
    console.error(`   ✗ 执行 check-${context.phase}.ts 时出错: ${(err as Error).message}`);
    return [{
      id: `${context.phase}_checker_error`,
      category: 'structure',
      description: `check-${context.phase}.ts 执行异常`,
      severity: 'BLOCKER',
      status: 'FAIL',
      details: (err as Error).message,
    }];
  } finally {
    if (!context.reportReconcileOnly) {
      try {
        const hdc = require('./scripts/utils/hdc-runner') as {
          killHdcServerIfUsed?: (projectRoot?: string) => {
            used: boolean;
            attempted: boolean;
            ok: boolean;
            exitCode: number | null;
            error: string | null;
            policy: { source: string; shouldKill: boolean };
            skipped_reason?: string;
          };
          writeHdcCleanupArtifact?: (
            reportsDir: string,
            cleanup: {
              used: boolean;
              attempted: boolean;
              ok: boolean;
              exitCode: number | null;
              error: string | null;
              policy: { source: string; shouldKill: boolean };
              skipped_reason?: string;
            },
          ) => string | null;
        };
        const cleanup = hdc.killHdcServerIfUsed?.(context.projectRoot);
        if (cleanup && (cleanup.used || cleanup.attempted)) {
          const reportsDir = featurePhaseReportsDir(
            context.projectRoot,
            context.feature,
            context.phase,
            context.frameworkRoot,
          );
          const artifact = hdc.writeHdcCleanupArtifact?.(reportsDir, cleanup);
          const skip = cleanup.skipped_reason ? ` skipped=${cleanup.skipped_reason}` : '';
          const artifactRel = artifact
            ? path.relative(context.projectRoot, artifact).replace(/\\/g, '/')
            : 'write_failed';
          console.log(
            `   hdc daemon cleanup: kill_attempted=${cleanup.attempted} ok=${cleanup.ok} policy_source=${cleanup.policy.source}${skip} artifact=${artifactRel}`,
          );
        }
      } catch {
        /* non-hmos profile */
      }
    }
  }
}

function printFeatureArtifactInspection(
  projectRoot: string,
  inspection: FeatureArtifactInspection,
  featuresRel: string,
): void {
  console.log(`   Feature 目录: ${featuresRel}/${inspection.feature}/ (${inspection.pathKind})`);
  if (inspection.sameNameArchives.length > 0) {
    console.log(`   同名归档旁证: ${inspection.sameNameArchives.join(', ')}（已忽略，正式 feature 只认目录）`);
  }
  if (inspection.relatedSiblingEntries.length > 0) {
    console.log(`   同名前缀旁证: ${inspection.relatedSiblingEntries.join(', ')}（不作为精确 feature）`);
  }
  if (inspection.requiredFiles.length > 0) {
    if (inspection.missingRequiredFiles.length === 0) {
      const present = inspection.requiredFiles.filter(
        (f) => !inspection.missingRequiredFiles.includes(f),
      );
      if (present.length > 0 && inspection.pathKind === 'directory') {
        console.log(`   阶段必需文件均已解析到：`);
        for (const file of present) {
          const r = resolveFeatureArtifact(projectRoot, inspection.feature, file);
          const relActual = path.relative(projectRoot, r.actualPath).replace(/\\/g, '/');
          const relCanon = relFeatureArtifact(projectRoot, inspection.feature, file);
          if (r.legacyDuplicate) {
            console.log(`     - ${file}: ⚠ canonical 与 legacy 双份（读 ${relActual}）`);
          } else if (r.usedLegacy) {
            console.log(`     - ${file}: 兼容旧路径 ${relActual}（建议迁至 ${relCanon}）`);
          } else {
            console.log(`     - ${file}: ${relActual}`);
          }
        }
      } else {
        console.log(`   阶段必需文件: ${inspection.requiredFiles.join(', ')} 均存在`);
      }
    } else {
      console.log(`   阶段必需文件缺失: ${inspection.missingRequiredFiles.join(', ')}`);
      const found = inspection.requiredFiles.filter((f) => !inspection.missingRequiredFiles.includes(f));
      if (found.length > 0 && inspection.pathKind === 'directory') {
        for (const file of found) {
          const r = resolveFeatureArtifact(projectRoot, inspection.feature, file);
          if (!r.exists) continue;
          const relActual = path.relative(projectRoot, r.actualPath).replace(/\\/g, '/');
          const suffix = r.usedLegacy ? '（兼容旧路径）' : r.legacyDuplicate ? '（双份并存）' : '';
          console.log(`     已命中: ${file} → ${relActual}${suffix}`);
        }
      }
    }
  }
}

function featureArtifactBlocker(
  projectRoot: string,
  inspection: FeatureArtifactInspection,
  frameworkRoot?: string,
): CheckResult {
  const featuresRel = path.relative(projectRoot, resolvePaths(projectRoot, frameworkRoot).featuresDir).replace(/\\/g, '/');
  const relPath = `${featuresRel}/${inspection.feature}`;
  const archiveHint = inspection.sameNameArchives.length > 0
    ? `\n检测到同名归档旁证：${inspection.sameNameArchives.join(', ')}。归档不会被当作正式 feature；如需恢复，请先获得用户明确确认后手动恢复为目录。`
    : '';
  const siblingHint = inspection.relatedSiblingEntries.length > 0
    ? `\n检测到同名前缀旁证：${inspection.relatedSiblingEntries.join(', ')}。同名前缀条目不会被当作精确 feature。`
    : '';
  return {
    id: 'feature_artifact_resolution',
    category: 'structure',
    description: `Feature 输入必须解析为 ${featuresRel}/<feature>/ 精确目录`,
    severity: 'BLOCKER',
    status: 'FAIL',
    details: `无法把 feature="${inspection.feature}" 解析为正式目录：${relPath}/，当前路径类型为 ${inspection.pathKind}。${archiveHint}${siblingHint}`,
    affected_files: [relPath],
    suggestion: `请确认 feature 名称，或先把需求产物恢复为 ${featuresRel}/<feature>/ 目录后再运行 harness。`,
    failure_kind: 'feature_artifact_resolution_failed',
    blocking_class: 'feature_artifact_resolution',
  };
}

// --------------------------------------------------------------------------
// trace.json: start_commit 记录
// --------------------------------------------------------------------------

/**
 * 在 reports/<feature>/<phase>/trace.json 记录本次 harness 运行起点的 git commit。
 * 供 ut_no_src_mutation 等规则确定 git diff 的 baseRef。
 *
 * 行为约定：
 *   - 已存在 trace.json 且含 start_commit → 不覆盖（保留首次进入该阶段的 baseline）；
 *   - 否则写入 { phase, feature, started_at, start_commit }；
 *   - 非 git 仓库或 git 不可用 → 静默跳过（rule 端会回退 HEAD~1）。
 */
function recordStartCommit(
  _harnessRoot: string,
  phase: Phase,
  feature: string,
  projectRoot: string,
  frameworkRoot: string,
): void {
  const dir = featurePhaseReportsDir(projectRoot, feature, phase, frameworkRoot);
  const tracePath = path.join(dir, 'trace.json');

  // 已有 start_commit 不动，保留 baseline
  if (fs.existsSync(tracePath)) {
    try {
      const existing = JSON.parse(fs.readFileSync(tracePath, 'utf-8')) as Record<string, unknown>;
      if (existing && typeof existing.start_commit === 'string' && existing.start_commit) {
        return;
      }
    } catch {
      // bad JSON → 重新写
    }
  }

  const headProbe = spawnSync('git', ['rev-parse', 'HEAD'], {
    windowsHide: true,
    cwd: projectRoot,
    encoding: 'utf-8',
    shell: false,
  });
  if (headProbe.status !== 0) {
    return; // 非 git 仓库或 git 不可用
  }
  const startCommit = (headProbe.stdout ?? '').trim();
  if (!startCommit) return;

  if (!fs.existsSync(dir)) fs.mkdirSync(dir, { recursive: true });
  const trace = {
    phase,
    feature,
    started_at: new Date().toISOString(),
    start_commit: startCommit,
  };
  try {
    fs.writeFileSync(tracePath, JSON.stringify(trace, null, 2), 'utf-8');
  } catch {
    // best-effort
  }
}

// --------------------------------------------------------------------------
// 上下文文件收集
// --------------------------------------------------------------------------

function verifierIssueEvidenceRequirements(input: { projectRoot: string; frameworkRoot: string; feature: string; phase: string; runId?: string },
  subjectId: string, issues: NonNullable<ReturnType<typeof readPhaseRepairIssues>>, material: VerifierMaterialView): string {
  const { projectRoot, frameworkRoot, feature, phase, runId } = input;
  const semantic = phase === 'spec' || phase === 'plan';
  const signedIds = semantic ? [] : phaseIssuesForVerifierSubject(projectRoot, feature, phase, subjectId,
    frameworkRoot, issues, runId, undefined, material)?.signedIssueIds ?? [];
  const remaining = [...new Set(issues.rows.filter(row => !signedIds.includes(row.id)).map(row => row.id))];
  return [
    '逐条核对，请在 issue-verification 用原 issue ID，定位真实修复对象，并说明实际触发、查到的事实与修复责任。',
    ...(signedIds.length ? [`本轮已签发问题原表及相关文件的条目：${signedIds.join('、')}。用 issue ID 定位该行，evidence 给当前事实。`] : []),
    ...(remaining.length ? [`另须在 evidence 完整引用原问题摘要的条目：${remaining.join('、')}。${semantic
      ? '用同一交回的 verification_result.checks 对应 details 全文；suggestion 全文来绑定该项。'
      : '原问题摘要见上述各条的 summary 字段。'}`] : []),
  ].join('\n');
}

/** Production Step 4: material is complete even when the verifier only needs to revisit individual checks. */
export function assembleVerifierPhasePrompt(
  harnessRoot: string,
  layout: RepoLayout,
  specLoader: SpecLoader,
  context: Pick<CheckContext, 'phase' | 'feature' | 'phaseRule' | 'featureSpec' | 'resolvedInputs' | 'factsContext' |
    'deviceTestEvidence' | 'adapterMultimodal' | 'adapterImageInput' | 'specVisualSources'>,
  scriptReport: ScriptReport,
  options: {
    phaseIsGlobal?: boolean;
    phaseIssues: ReturnType<typeof readPhaseRepairIssues>;
    resolvedProfile: NonNullable<CheckContext['resolvedProfile']>;
    lifecycleFragments?: string[];
    goalBrief: ReturnType<typeof assembleGoalBrief> | null;
    verifierPromptRel?: string;
    repairDiagnosis?: { failedCheckIds: readonly string[]; reason: string };
  },
) {
  const { projectRoot, frameworkRoot } = layout;
  const { phase, feature, featureSpec, resolvedInputs, factsContext } = context;
  const { resolvedProfile, lifecycleFragments, phaseIssues } = options;
  const phaseIsGlobal = options.phaseIsGlobal ?? feature === GLOBAL_FEATURE_SENTINEL;
  const knowledge = assembleKnowledge({ projectRoot, frameworkRoot, phase, subject: phaseIsGlobal ? 'global' : 'feature',
    role: 'verifier', contracts: featureSpec.contracts, extensionBundle: resolvedProfile.extensionBundle,
    requirement: resolvedInputs?.values.requirement?.state === 'resolved' ? String(resolvedInputs.values.requirement.value) : undefined });
  const factsSubject = factsContext?.subject;
  const runId = process.env.MAISON_GOAL_RUN_ID?.trim() || (factsSubject && 'run_id' in factsSubject ? factsSubject.run_id : undefined);
  const includeImplementationChanges = !phaseIsGlobal && verifierUsesImplementationChanges(phase);
  const reviewChanges = includeImplementationChanges ? readImplementationReviewChanges(projectRoot, feature, {
    runId, frameworkRoot, resolvedInputs, modules: featureSpec.contracts?.modules ?? [],
  }) : null;
  const contextFiles = collectContextFiles(specLoader, layout, phase, feature, featureSpec, { ...context, knowledge, reviewChanges, phaseIssues });
  const specContent = YAML.stringify(context.phaseRule);
  const templateText = loadVerifierPromptTemplate(harnessRoot, phase, resolvedProfile, options.verifierPromptRel);
  const extensionInstructions = knowledge.extensionInstructions;
  const extensionFiles = phaseExtensionMaterialFiles(resolvedProfile.extensionBundle, projectRoot, phase);
  const goalBriefText = options.goalBrief ? renderGoalBrief(options.goalBrief, { requirementInContext: resolvedInputsCarryRequirement(resolvedInputs) }) : '';
  const material = buildVerifierMaterialView({ projectRoot, frameworkRoot, feature, phase, resolvedInputs, factsContext,
    deviceTestEvidence: context.deviceTestEvidence, gateFingerprint: computeGateFingerprint(frameworkRoot, phase),
    phaseRuleText: specContent, templateText, checks: scriptReport.checks, contextFiles, lifecycleFragments, extensionInstructions,
    extensionFiles, goalBriefText, phaseIssues, reviewChanges, runId });
  const reportDir = relFeaturePhaseReportsDir(projectRoot, feature, phase, frameworkRoot);
  const currentSubject = buildVerifierRequest({
    feature, phase, gate_fingerprint: material.gate_fingerprint, source_commit_sha: null, worktree_digest: null,
    prompt_path: path.posix.join(reportDir, 'ai-prompt.md'), prompt_sha256: computePromptSha256(''), material_sha256: material.material_sha256,
  }).subject_id;
  if (phaseIssues?.rows.length) contextFiles.push({ label: '(issue-verification evidence requirements)',
    content: verifierIssueEvidenceRequirements({ projectRoot, frameworkRoot, feature, phase, runId }, currentSubject, phaseIssues, material) });
  const { planVerifierItemReview } = require('./scripts/utils/verifier-evidence') as typeof import('./scripts/utils/verifier-evidence');
  const itemReview = { ...planVerifierItemReview({ projectRoot, frameworkRoot, feature, phase, runId, currentMaterial: material,
    currentSubject, resolvedInputs, templateText, phaseIssues, diagnosisRequired: !!options.repairDiagnosis }),
  currentReportPath: path.posix.join(reportDir, verifierReportMdFilename(currentSubject)) };
  const { previousReport, scope } = itemReview;
  const previousMaterial = previousReport ? readVerifierMaterialOrNull(path.join(projectRoot, path.dirname(previousReport.md_path_rel)), previousReport.subject_id) : null;
  const reviewContext = independentVerificationContext({ previousReport, previousMaterial, currentMaterial: material,
    actualDiff: !includeImplementationChanges || reviewChanges !== null, partialReview: scope.mode === 'partial',
    affectedDependencies: Object.values(resolvedInputs?.values ?? {}).flatMap(value => value.state === 'resolved' ? value.binding.dependencies
      : value.attempts.flatMap(attempt => attempt.dependencies)),
    testStrengthCheck: scriptReport.checks.find(check => check.id === 'coding_existing_test_preserved') });
  const prompt = assembleAIPrompt(harnessRoot, projectRoot, phase, feature, [...contextFiles, ...reviewContext],
    JSON.stringify(projectScriptReportForPrompt(scriptReport), null, 2), specContent, resolvedProfile, lifecycleFragments, frameworkRoot,
    { imageInput: context.adapterImageInput, extensionInstructions, repairDiagnosis: options.repairDiagnosis, goalBrief: goalBriefText, templateText, itemReview });
  return { material, prompt, itemReview };
}

function resolvedVerifierInputContext(projectRoot: string, inputs: NonNullable<CheckContext['resolvedInputs']>): ContextFileEntry[] {
  const files: ContextFileEntry[] = [];
  const selected = new Set<unknown>();
  const addValue = (label: string, value: unknown) => {
    files.push({ label, content: typeof value === 'string' ? value : YAML.stringify(value) });
  };
  const realRoot = fs.realpathSync(projectRoot);
  const readBoundFile = (dep: { path: string; exists: boolean; sha256: string | null }) => {
    const abs = path.resolve(projectRoot, dep.path);
    if (!dep.exists || !dep.sha256 || !isInsideProjectRoot(projectRoot, abs)) return null;
    try {
      if (!isInsideProjectRoot(realRoot, fs.realpathSync(abs))) return null;
      const bytes = fs.readFileSync(abs);
      if (createHash('sha256').update(bytes).digest('hex') === dep.sha256) return bytes;
    } catch { /* Preserve the resolved value when its bound original cannot be read. */ }
    return null;
  };
  for (const [id, input] of Object.entries(inputs.values)) {
    if (input.state !== 'resolved') continue;
    const { value, binding } = input;
    selected.add(value);
    if (binding.source.kind === 'derive' && ['derive.codebase', 'derive.test-targets'].includes(binding.source.provider_id) && Array.isArray(value) && value.length) {
      const dependencies = new Map(binding.dependencies.filter(dep => dep.role === 'derive').map(dep => [path.resolve(projectRoot, dep.path), dep]));
      const originals = value.filter(file => {
        const dep = typeof file?.path === 'string' ? dependencies.get(path.resolve(projectRoot, file.path)) : undefined;
        const bytes = dep && readBoundFile(dep);
        if (!bytes || !(file.binary === true ? file.sha256 === dep!.sha256 : decodeTextFile(bytes) === file.content)) return true;
        const label = path.relative(projectRoot, dep!.path).replace(/\\/g, '/');
        files.push({ label, kind: 'path', content: `绑定输入 ${id}${file.binary === true ? `（二进制，sha256=${file.sha256}）` : ''}` });
        return false;
      });
      if (originals.length) addValue(`(resolved input ${id})`, originals);
      continue;
    }
    if (binding.source.kind === 'artifact') {
      const physical = binding.dependencies.find(dep => {
        const bytes = dep.role === 'artifact' ? readBoundFile(dep) : null;
        const text = bytes && decodeTextFile(bytes);
        if (text === null) return false;
        if (typeof value === 'string') return value === text;
        if (!/\.(?:ya?ml|json)$/i.test(dep.path)) return false;
        try { return isDeepStrictEqual(YAML.parse(text), value); }
        catch { return false; }
      });
      if (physical) {
        files.push({ label: path.relative(projectRoot, physical.path).replace(/\\/g, '/'), kind: 'path', content: `绑定输入 ${id}` });
        continue;
      }
    }
    addValue(`(resolved input ${id})`, value);
  }
  for (const [id, value] of Object.entries(inputs.artifacts)) {
    if (!selected.has(value)) addValue(`(resolved artifact ${id})`, value);
  }
  return files;
}

export function collectContextFiles(
  specLoader: SpecLoader,
  layout: RepoLayout,
  phase: Phase,
  feature: string,
  featureSpec: import('./scripts/utils/types').FeatureSpec,
  opts?: {
    knowledge?: KnowledgeAssembly;
    resolvedInputs?: CheckContext['resolvedInputs'];
    factsContext?: CheckContext['factsContext'];
    adapterMultimodal?: boolean;
    adapterImageInput?: 'none' | 'tool_read' | 'native_attach';
    specVisualSources?: CheckContext['specVisualSources'];
    actualChanges?: readonly ContextFileEntry[] | null;
    reviewChanges?: ImplementationReviewChanges | null;
    phaseIssues?: ReturnType<typeof readPhaseRepairIssues>;
  },
): ContextFileEntry[] {
  const { projectRoot } = layout;
  const knowledge = opts?.knowledge ?? assembleKnowledge({ projectRoot, frameworkRoot: layout.frameworkRoot, phase,
    subject: feature === GLOBAL_FEATURE_SENTINEL ? 'global' : 'feature', role: 'verifier', contracts: featureSpec.contracts });
  const files = knowledgeContextFiles(knowledge);
  const collected = () => mergeContextFiles(projectRoot, files);
  const resolvedInputs = opts?.resolvedInputs;
  const featureScoped = !!feature && feature !== GLOBAL_FEATURE_SENTINEL;
  const relative = (absolute: string) => path.relative(projectRoot, absolute).replace(/\\/g, '/');
  const featureDocument = (name: string) => resolveFeatureArtifact(projectRoot, feature, name);
  const addFeatureOutput = (name: string) => {
    const file = featureDocument(name);
    if (file.exists) files.push({ label: relative(file.actualPath), content: fs.readFileSync(file.actualPath, 'utf8') });
  };
  const factsSubject = opts?.factsContext?.subject;
  const runId = process.env.MAISON_GOAL_RUN_ID?.trim() || (factsSubject && 'run_id' in factsSubject ? factsSubject.run_id : undefined);
  const includeImplementationChanges = featureScoped && verifierUsesImplementationChanges(phase);
  const reviewChanges = !includeImplementationChanges ? null : opts?.reviewChanges !== undefined ? opts.reviewChanges
    : readImplementationReviewChanges(projectRoot, feature, {
      runId, frameworkRoot: layout.frameworkRoot, resolvedInputs, modules: featureSpec.contracts?.modules ?? [],
    });
  const phaseIssues = opts?.phaseIssues === undefined
    ? readPhaseRepairIssues(projectRoot, feature, phase, { frameworkRoot: layout.frameworkRoot, runId }) : opts.phaseIssues;
  files.push(...collectCurrentAcceptanceEvidence({ projectRoot, feature, phase, frameworkRoot: layout.frameworkRoot, phaseIssues,
    runId, factsContext: opts?.factsContext, resolvedInputs, implementationChanges: reviewChanges?.entries ?? null }));
  if (phaseIssues) {
    if (phase !== 'spec' && phase !== 'plan') files.push({ label: phaseIssues.reportPath, content: phaseIssues.reportText, references: ['当前问题清单'] });
    if (phaseIssues.rows.length) files.push({ label: phase === 'review' ? '(open verification findings)' : '(upstream issues to verify)',
      content: JSON.stringify(phaseIssues.rows, null, 2) });
    files.push(...phaseIssues.evidenceFiles.map(file => ({ ...file, references: ['开放发现的直接依据'] })));
    if (phaseIssues.diagnostics?.length) files.push({ label: '(verification reference gaps)', content: phaseIssues.diagnostics.join('\n') });
  }
  files.push(...repairDeclineContextFiles(projectRoot, feature, runId, layout.frameworkRoot));
  if (includeImplementationChanges) files.push(...(opts?.actualChanges !== undefined ? opts.actualChanges ?? [] : reviewChanges?.contextFiles ?? []));
  if (runId && featureScoped) {
    const { loadGoalManifestFromRun } = require('./scripts/utils/goal-manifest') as typeof import('./scripts/utils/goal-manifest');
    const manifest = loadGoalManifestFromRun(projectRoot, runId, { feature });
    files.push({ label: path.posix.join(manifest.report_dir.replace(/\\/g, '/'), 'manifest.json'), kind: 'path', content: '原始请求与真实diff基线；不以作者摘要替代。' });
  }
  if (knowledge.entries.length || knowledge.notices.length) files.push({ label: '(knowledge navigation)',
    content: renderKnowledge({ ...knowledge, extensionInstructions: '' }, false) });
  if (['coding', 'review', 'ut'].includes(phase) && featureSpec.contracts) {
    const legacyInline = !resolvedInputs && phase === 'review'
      && knowledge.entries.some(entry => entry.available && ['conventions', 'component-index'].includes(entry.kind));
    for (const label of implementationFiles(projectRoot, feature, featureSpec.contracts, runId, reviewChanges?.entries ?? null)) {
      if (legacyInline) {
        const content = decodeTextFile(fs.readFileSync(path.join(projectRoot, label)));
        if (content !== null) { files.push({ label, content }); continue; }
      }
      files.push({ label, kind: 'path', content: '实际变更或契约引用的目标源码' });
    }
  }

  const boundSpec = resolvedInputs?.artifacts['spec@1'];
  const prd = typeof boundSpec === 'string' ? boundSpec
    : featureScoped && (!resolvedInputs || resolvedInputs.context.required_outputs.includes('spec.md'))
      ? specLoader.loadFeatureDoc(projectRoot, feature, 'spec.md') : null;
  const uiChange = prd ? parseUiChangeFromSpecMarkdown(prd) : null;
  const wantsVisualContext =
    ['spec', 'coding', 'review'].includes(phase) &&
    uiChange !== null &&
    UI_CHANGE_REQUIRES_UI_SPEC.has(uiChange);

  if (wantsVisualContext) {
    const imageInput = opts?.adapterImageInput ?? (opts?.adapterMultimodal === false ? 'none' : 'tool_read');
    if (imageInput === 'none') {
      files.push({
        label: '(multimodal-degraded)',
        kind: 'text',
        content:
          '视觉多模态层已降级：adapter image_input=none；仅文本 ui-spec + 确定性 parity 生效。',
      });
    } else if (prd) {
      const imgPaths = collectAuthoritativeImagePaths(projectRoot, prd, (p) => {
        const r = resolveAuthoritativePath(p, {
          projectRoot,
          externalRoots: opts?.specVisualSources?.external_roots,
          allowAbsolutePaths: Boolean(opts?.specVisualSources?.allow_absolute_paths),
          allowNetworkPaths: Boolean(opts?.specVisualSources?.allow_network_paths),
        });
        return r.agentReachable ? r.resolvedAbsolute ?? null : null;
      });
      for (const img of imgPaths.slice(0, 8)) {
        const ext = path.extname(img).toLowerCase();
        const mime =
          ext === '.png' ? 'image/png' :
          ext === '.webp' ? 'image/webp' :
          ext === '.gif' ? 'image/gif' :
          'image/jpeg';
        files.push({
          label: path.relative(projectRoot, img).replace(/\\/g, '/'),
          kind: 'image',
          mime,
          imagePath: img,
          content: '权威视觉参考图（sidecar 副本；VL verifier 须读 reports/.../context-images/）',
        });
      }
      if (imgPaths.length === 0) {
        files.push({
          label: '(multimodal-no-images)',
          kind: 'text',
          content:
            'ui_change 需要 ui-spec，但未解析到 reachable 的 authoritative_ref 图片；多模态对照不可用。',
        });
      }
    }
  }

  if (resolvedInputs) {
    files.push(...resolvedVerifierInputContext(projectRoot, resolvedInputs));
    for (const name of featureScoped ? resolvedInputs.context.required_outputs : []) addFeatureOutput(name);
    if (opts.factsContext) {
      const factsPath = resolveFactsAbsPath(projectRoot, feature, opts.factsContext);
      if (fs.existsSync(factsPath)) {
        const raw = fs.readFileSync(factsPath, 'utf8');
        const label = relative(factsPath);
        let content = raw;
        try {
          const { baseline, delta } = projectFactsForPhase(raw, phase);
          content = baseline + (delta.present ? `\n\n## phase_delta: ${phase}\n${delta.content}` : '');
        } catch { /* The script diagnostic describes malformed facts; retain the original for diagnosis. */ }
        for (const entry of files) if (entry.label === label && entry.content === raw) entry.content = content;
        files.push({ label, content, references: ['按此项目路径读取完整 facts 原件。'] });
      }
    }
    if (phase === 'ut' && featureSpec.contracts?.modules?.length) {
      const { tryLoadUtSourceRootResolver } = require('./profile-host-loader') as typeof import('./profile-host-loader');
      const profile = loadResolvedProfile(projectRoot, loadFrameworkConfig(projectRoot), layout.frameworkRoot);
      const roots = tryLoadUtSourceRootResolver(profile.profileDir)?.(projectRoot, featureSpec.contracts.modules) ?? [];
      for (const root of roots) if (fs.existsSync(root)) collectFilesFromDir(root, projectRoot, /\.(ets|ts)$/, files, 20, true);
      for (const module of featureSpec.contracts.modules) {
        const dagDir = path.join(projectRoot, module.package_path, 'test', 'dag');
        if (fs.existsSync(dagDir)) collectFilesFromDir(dagDir, projectRoot, /\.dag\.yaml$/, files, 10);
      }
    }
    if (phase === 'testing') {
      const trace = resolveAuthoritativeHylyreTracePath(featurePhaseReportsDir(projectRoot, feature, phase, layout.frameworkRoot));
      if (trace) files.push({ label: path.relative(projectRoot, trace).replace(/\\/g, '/'), kind: 'path', content: `${fs.statSync(trace).size} bytes; authoritative native trace` });
    }
    return collected();
  }

  // catalog/glossary 是全局阶段：上下文只包含两份 SSOT 文件本身，
  // 不读任何 feature 维度的 spec.md / plan.md / 源码。
  if (phase === 'catalog' || phase === 'glossary') {
    const catPath = catalogPath(projectRoot);
    if (fs.existsSync(catPath)) {
      files.push({
        label: relCatalog(projectRoot),
        content: fs.readFileSync(catPath, 'utf-8'),
      });
    }
    const glosPath = glossaryPath(projectRoot);
    if (fs.existsSync(glosPath)) {
      files.push({
        label: relGlossary(projectRoot),
        content: fs.readFileSync(glosPath, 'utf-8'),
      });
    }
    return collected();
  }

  // docs 是 framework 自检阶段：上下文只放 inventory 自身，
  // 不读 catalog/glossary，也不读 feature 维度文件。
  if (phase === 'docs') {
    const inventoryPath = frameworkAbs(layout, 'docs', 'DOC_INVENTORY.yaml');
    const inventoryLabel = frameworkLogicalRelPath('docs', 'DOC_INVENTORY.yaml');
    if (fs.existsSync(inventoryPath)) {
      files.push({
        label: inventoryLabel,
        content: fs.readFileSync(inventoryPath, 'utf-8'),
      });
    }
    return collected();
  }

  // init 是 framework-init 元阶段：上下文最小化，只放 framework.config.json
  // （若存在）。adapter.yaml / 模板由 check-init.ts 自行解析读取，避免
  // collectContextFiles 重复 IO。CREATE 模式下 framework.config.json 还
  // 没有，files 为空也合法（init 没有 verifier 子 agent，AI prompt 只是
  // 形式上保留）。
  if (phase === 'init') {
    const cfgPath = path.join(projectRoot, 'framework.config.json');
    if (fs.existsSync(cfgPath)) {
      files.push({
        label: 'framework.config.json',
        content: fs.readFileSync(cfgPath, 'utf-8'),
      });
    }
    return collected();
  }

  // plan 07a41ec6 T7：上游文档只在其自身或直接下游阶段内联；再往下只给路径，verifier 按需 Read。
  const upstreamAsPath = ['coding', 'review', 'ut', 'testing'].includes(phase);
  const pathEntry = (label: string, content: string): import('./scripts/utils/types').ContextFileEntry => ({
    label,
    kind: 'path',
    content: `${Buffer.byteLength(content, 'utf-8')} 字节`,
  });
  if (prd) {
    const label = relative(featureDocument('spec.md').actualPath);
    files.push(upstreamAsPath ? pathEntry(label, prd) : { label, content: prd });
  }

  const uiSpecPath = uiSpecAbsPath(projectRoot, feature);
  if (fs.existsSync(uiSpecPath)) {
    files.push({
      label: uiSpecRelPath(projectRoot, feature),
      content: fs.readFileSync(uiSpecPath, 'utf-8'),
    });
  }

  if (['plan', 'coding', 'review', 'ut', 'testing'].includes(phase)) {
    const design = specLoader.loadFeatureDoc(projectRoot, feature, 'plan.md');
    if (design) {
      const label = relative(featureDocument('plan.md').actualPath);
      files.push(phase === 'plan' ? { label, content: design } : pathEntry(label, design));
    }
  }

  if (phase === 'review') {
    if (!phaseIssues) addFeatureOutput('review-report.md');

    const specDir = featureDir(projectRoot, feature);
    for (const specFile of ['acceptance.yaml', 'contracts.yaml']) {
      const specPath = path.join(specDir, specFile);
      if (fs.existsSync(specPath)) {
        files.push({
          label: relFeatureFile(projectRoot, feature, specFile),
          content: fs.readFileSync(specPath, 'utf-8'),
        });
      }
    }
  }

  if (phase === 'ut') {
    const specDir = featureDir(projectRoot, feature);
    for (const specFile of ['acceptance.yaml', 'contracts.yaml', 'use-cases.yaml']) {
      const specPath = path.join(specDir, specFile);
      if (fs.existsSync(specPath)) {
        files.push({
          label: relFeatureFile(projectRoot, feature, specFile),
          content: fs.readFileSync(specPath, 'utf-8'),
        });
      }
    }

    if (featureSpec.contracts?.modules) {
      for (const mod of featureSpec.contracts.modules) {
        const dagDir = path.join(projectRoot, mod.package_path, 'test', 'dag');
        if (fs.existsSync(dagDir)) {
          collectFilesFromDir(dagDir, projectRoot, /\.dag\.yaml$/, files, 10);
        }

        const utDir = path.join(projectRoot, mod.package_path, 'src', 'ohosTest', 'ets', 'test');
        if (fs.existsSync(utDir)) {
          collectFilesFromDir(utDir, projectRoot, /\.test\.ets$/, files, 20);
        }

        const mockDir = path.join(utDir, 'mock');
        if (fs.existsSync(mockDir)) {
          collectFilesFromDir(mockDir, projectRoot, /\.ets$/, files, 10, true);
        }
      }
    }
  }

  if (phase === 'testing') {
    const specDir = featureDir(projectRoot, feature);
    for (const specFile of ['acceptance.yaml', 'contracts.yaml']) {
      const specPath = path.join(specDir, specFile);
      if (fs.existsSync(specPath)) {
        files.push({
          label: relFeatureFile(projectRoot, feature, specFile),
          content: fs.readFileSync(specPath, 'utf-8'),
        });
      }
    }

    addFeatureOutput('test-plan.md');
    addFeatureOutput('test-report.md');
    // plan 07a41ec6 T7（codex review）：verifier 必读的运行期证据按路径送入（进材料视图，verifier 按需 Read）：
    // 最新真机 run 的 trace.json 与 visual-diff.json。
    const testingReports = featurePhaseReportsDir(projectRoot, feature, 'testing');
    const newestTrace = resolveAuthoritativeHylyreTracePath(testingReports);
    if (newestTrace) {
      files.push({
        label: path.relative(projectRoot, newestTrace).replace(/\\/g, '/'),
        kind: 'path',
        content: `${fs.statSync(newestTrace).size} 字节（最新真机 run 的权威 trace；对账用）`,
      });
    }
    const visualDiffJson = path.join(featureDir(projectRoot, feature), 'device-testing', 'device-screenshots', 'visual-diff.json');
    if (fs.existsSync(visualDiffJson)) {
      files.push({
        label: path.relative(projectRoot, visualDiffJson).replace(/\\/g, '/'),
        kind: 'path',
        content: `${fs.statSync(visualDiffJson).size} 字节（视觉 diff 判定 SSOT）`,
      });
    }
  }

  return collected();
}

// --------------------------------------------------------------------------
// 文件收集辅助
// --------------------------------------------------------------------------

function collectFilesFromDir(
  dir: string,
  projectRoot: string,
  pattern: RegExp,
  files: import('./scripts/utils/types').ContextFileEntry[],
  maxFiles: number,
  asPath = false,
): void {
  let count = 0;
  const scan = (d: string) => {
    let entries: fs.Dirent[];
    try { entries = fs.readdirSync(d, { withFileTypes: true }); } catch { return; }
    for (const entry of entries) {
      if (count >= maxFiles) return;
      const full = path.join(d, entry.name);
      if (entry.isDirectory()) {
        scan(full);
      } else if (pattern.test(entry.name)) {
        const relPath = path.relative(projectRoot, full).replace(/\\/g, '/');
        files.push(
          asPath
            ? { label: relPath, kind: 'path', content: `${fs.statSync(full).size} 字节` }
            : { label: relPath, content: fs.readFileSync(full, 'utf-8') },
        );
        count++;
      }
    }
  };
  scan(dir);
}

// --------------------------------------------------------------------------
// 阶段状态机 — 见 scripts/utils/phase-state.ts（check-receipt / harness-runner 共用）
// --------------------------------------------------------------------------

/**
 * `--clear-state` 子命令实现：删除阶段状态文件。
 *
 * 设计取舍：
 *   - 无条件删除：用户明确要"放弃"这个阶段时再触发，没必要再加确认；
 *     脚本化场景（CI / 工具链）友好。
 *   - 不报错：文件不存在视为"已经是干净状态"，console.log 提示即可。
 *   - 不删除其它产物：reports/ / receipt md / trace.json 都不动——
 *     state file 本身只承载 Stop hook 的判定状态，历史审计资料保留。
 */
function handleClearState(projectRoot: string): void {
  const stateAbs = statefilePath(projectRoot);
  const rel = path.relative(projectRoot, stateAbs).replace(/\\/g, '/');
  if (fs.existsSync(stateAbs)) {
    try {
      fs.unlinkSync(stateAbs);
      console.log(`✓ 已删除阶段状态文件 ${rel}`);
    } catch (err) {
      console.error(`✗ 删除 ${rel} 失败: ${(err as Error).message}`);
      process.exitCode = 1;
      return;
    }
  } else {
    console.log(`⊘ ${rel} 不存在，无需清理`);
  }
  // --clear-state 一并清理残留的 no-feature 修正状态（feature 修正不再写状态，Stop hook 也不再读它）。
  const correctionAbs = correctionStatePath(projectRoot);
  const correctionRel = path.relative(projectRoot, correctionAbs).replace(/\\/g, '/');
  if (fs.existsSync(correctionAbs)) {
    try {
      fs.unlinkSync(correctionAbs);
      console.log(`✓ 已删除修正状态文件 ${correctionRel}`);
    } catch (err) {
      console.error(`✗ 删除 ${correctionRel} 失败: ${(err as Error).message}`);
    }
  }
  console.log('');
  console.log('提示：');
  console.log(`  - 历史 verdict / 报告通常在 ${relFeaturesDir(projectRoot)}/<feature>/<phase>/reports/（配置了 reports_dir_pattern 时），回执仍在 ${relFeaturesDir(projectRoot)} 下；`);
  console.log('  - 如需重新进入该阶段，按对应 SKILL.md 重新执行 harness-runner.ts；');
  console.log('  - --clear-state 表示"放弃已有进度"，与"暂停"不同。');
  console.log('  - --sync-closure 仅对齐闭环态（check-receipt + state），不重跑脚本 harness。');
}

// --------------------------------------------------------------------------
// --list 模式
// --------------------------------------------------------------------------

function printAvailableSpecs(
  specLoader: SpecLoader,
  projectRoot: string,
  phaseRulesRel: string,
  featuresRel: string,
): void {
  console.log('\n📋 可用的 Spec 文件:\n');

  console.log(`  阶段级规约 (${phaseRulesRel}/):`);
  const phases = specLoader.listAvailablePhaseRules();
  if (phases.length === 0) {
    console.log('    (无)');
  } else {
    for (const p of phases) {
      console.log(`    ✓ ${p}-rules.yaml`);
    }
  }

  console.log(`\n  功能级需求 (${featuresRel}/):`);
  const features = specLoader.listAvailableFeatures();
  if (features.length === 0) {
    console.log('    (无)');
  } else {
    for (const f of features) {
      const spec = specLoader.loadFeatureSpec(f);
      const parts: string[] = [];
      if (spec.contracts) parts.push('contracts');
      if (spec.acceptance) parts.push('acceptance');
      console.log(`    ✓ ${f}/ [${parts.join(', ')}]`);
    }
  }

  console.log('');
}

// --------------------------------------------------------------------------
// 入口
// --------------------------------------------------------------------------

export { decideNextAction };
export { capabilityBlockedReadinessSignals };
// D2.5：编排有效性判据（NEXT 的 goal/非 goal 分流唯一输入）——按既有 decideNextAction
// 先例导出供单测直驱，不为测试另建注入面。
export { outerGoalHarnessWillRerun };

if (require.main === module) {
  main().catch(err => {
    console.error('致命错误:', err);
    process.exit(2);
  });
}
