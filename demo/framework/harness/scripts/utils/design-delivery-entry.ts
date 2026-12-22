import { relFeaturesDir } from '../../config';
import { resolveWorkflowSpec } from '../../workflow-loader';
import { loadCanonicalChangeUnit, parseChangeUnitFeatureId } from './change-unit-path';
import { featurePhasesFromWorkflow } from './phase-transition-policy';
import { readRequestIntake, type DesignIntentProposal } from './request-intake';
import { prepareDesignRequest, prepareDesignRequestWithSource, type PreparedDesignRequest } from './automatic-request';
import { checkDesignSourceTransport } from './design-source-acquisition';
import { describeDesignPublication, designPublicationSummary, hasSelectedPublicationRule, prepareDesignPublication } from './design-publication';
import * as path from 'path';

export async function prepareDesignDeliverySource(input: {
  projectRoot: string; frameworkRoot: string; feature: string; sessionRef?: string;
  designIntent?: string | DesignIntentProposal;
  externalSourceTransport?: string; requirementSourceFiles?: string[]; deadline?: string; signal?: AbortSignal;
  verificationOnly?: boolean; requestedPhases?: string[]; startPhase?: string; endPhase?: string;
}): Promise<PreparedDesignRequest | undefined> {
  const supplied = input.designIntent !== undefined || input.externalSourceTransport !== undefined;
  if (!designSubjectAvailable(input.projectRoot, input.feature)) {
    if (supplied) throw new Error('设计意图须从原请求入口受理。');
    return undefined;
  }
  const request = { ...input, blueprintId: input.feature, requirementSources: input.requirementSourceFiles };
  if (!supplied) try { readRequestIntake(input); } catch { return undefined; }
  const known = prepareDesignRequest({ ...request, readonly: true });
  if (!supplied && !known.intake?.design_intent && (input.verificationOnly || explicitRequestVerificationPhases(input).length
    || !hasSelectedPublicationRule(input, known))) return undefined;
  if (known.originRequest && input.designIntent === undefined) {
    checkDesignSourceTransport(input.externalSourceTransport, known.intake?.design_intent?.source);
    return known;
  }
  const prepared = await prepareDesignRequestWithSource(request);
  if (!prepared.originGap && !prepared.intake?.design_intent?.source_only) {
    await prepareDesignPublication({ ...request, sessionRef: undefined, requestFile: path.relative(input.projectRoot, prepared.requestFile), deadline: prepared.userDeadlineAt });
  }
  return prepared;
}

export function designSubjectAvailable(projectRoot: string, feature: string): boolean {
  try {
    const identity = parseChangeUnitFeatureId(feature);
    loadCanonicalChangeUnit(projectRoot, identity.blueprintId, identity.changeUnitId);
    return false;
  } catch { /* A name alone is not a canonical CU. */ }
  return true;
}

export function designSourceFrontDoorResult(root: string, prepared?: PreparedDesignRequest) {
  if (!prepared || !prepared.externalSource && !prepared.originGap) return undefined;
  const designRequested = prepared.intake?.design_intent?.source_only !== true;
  if (!prepared.originGap && designRequested) return undefined;
  const gap = prepared.originGap ?? prepared.publicationMaterialGap;
  return { type: gap ? 'design_source_waiting' : 'design_source_prepared',
    request_file: path.relative(root, prepared.requestFile).replace(/\\/g, '/'),
    source_refs: prepared.sourceRefs, material_sources: prepared.materialSources, formal_requirement_items: prepared.formalRequirementItems,
    publication_sources: prepared.publicationMaterialSources, publication_gap: prepared.publicationMaterialGap,
    external_source: prepared.externalSource, design_policy: prepared.intake?.policy, publication: designPublicationSummary(prepared),
    reason: gap ?? '已取得本单原件。原用户请求到取材为止。' };
}

export function isRequestVerificationPhase(phase: string): boolean {
  return phase === 'review' || phase === 'ut' || phase === 'testing';
}

export function assertGoalDeliveryCliOptions(args: Readonly<Record<string, unknown>>): void {
  const unsupported = ['target', 'test-target', 'allow-test-write', 'cases', 'test-plan', 'request-file', 'report-dir']
    .filter(option => args[option] !== undefined).map(option => `--${option}`);
  if (unsupported.length) {
    throw new Error(`${unsupported.join('、')} 只用于单阶段专项入口。请去掉 --completion-target verification，使用 goal-runner --requested-phases <review|ut|testing> 提交这些参数。`);
  }
}

export function explicitRequestVerificationPhases(input: {
  projectRoot: string; frameworkRoot: string; requestedPhases?: string[]; startPhase?: string; endPhase?: string;
}): string[] {
  let phases = input.requestedPhases;
  if (phases?.some(phase => !isRequestVerificationPhase(phase))) return [];
  if (input.startPhase && input.endPhase) {
    const workflow = featurePhasesFromWorkflow(resolveWorkflowSpec(input.projectRoot, { frameworkRoot: input.frameworkRoot }));
    const first = workflow.indexOf(input.startPhase), last = workflow.indexOf(input.endPhase);
    if (first >= 0 && last >= first) {
      const bounds = workflow.slice(first, last + 1);
      if (bounds.every(isRequestVerificationPhase)) {
        phases = phases?.length ? phases.filter(phase => bounds.includes(phase)) : bounds;
        if (!phases.length) throw new Error('请求动作与显式核验边界没有交集。');
      }
    }
  }
  return [...new Set(phases)];
}

/** Read-only entry projection. The Goal runtime owns the subsequent design and CU calls. */
export function designDeliveryNextStep(input: {
  projectRoot: string; frameworkRoot: string; feature: string;
  completionTarget?: 'request' | 'feature'; requestedPhases?: string[];
  startPhase?: string; endPhase?: string; requirement?: string; requirementSourceFiles?: string[];
  sessionRef?: string;
  externalRequest?: PreparedDesignRequest;
  verificationOnly?: boolean;
}) {
  const { projectRoot, frameworkRoot, feature } = input;
  if (!input.verificationOnly && explicitRequestVerificationPhases(input).length) return null;
  if (!designSubjectAvailable(projectRoot, feature)) return null;
  let intake: ReturnType<typeof readRequestIntake> | undefined;
  try { intake = readRequestIntake({ projectRoot, frameworkRoot, sessionRef: input.sessionRef?.trim() || undefined }); } catch { /* Unavailable origin cannot authorize a direct frame; existing design/recovery remains. */ }
  intake = input.externalRequest?.intake ?? intake;
  const { findInitialDesignRun } = require('./initial-design-delivery') as typeof import('./initial-design-delivery');
  const managed = findInitialDesignRun({ projectRoot, feature, requirement: input.requirement });
  const workflowPhases: string[] = featurePhasesFromWorkflow(resolveWorkflowSpec(projectRoot, { frameworkRoot }));
  const start = input.startPhase ? workflowPhases.indexOf(input.startPhase) : 0;
  const end = input.endPhase ? workflowPhases.indexOf(input.endPhase) + 1 : workflowPhases.length;
  const selected: string[] | undefined = input.requestedPhases
    ?? (input.startPhase || input.endPhase ? workflowPhases.slice(start, end) : undefined);
  const phases = selected ?? workflowPhases;
  const designOnly = intake?.design_intent?.design_only === true;
  if (!input.verificationOnly && !managed && !intake?.control.exempt && !designOnly
    && selected && !selected.some(phase => phase === 'coding')) return null;
  const publication = input.externalRequest && !input.externalRequest.originGap ? describeDesignPublication({ projectRoot, frameworkRoot,
    blueprintId: feature, requestFile: path.relative(projectRoot, input.externalRequest.requestFile) }) : undefined;
  const managedPublication = !!intake?.control.transport && (!!input.externalRequest?.externalSource || !!publication && (publication.mode !== 'none' || !!publication.reason));
  if (intake?.control.exempt || !input.verificationOnly && !managed && !designOnly && !managedPublication && intake?.policy.blueprint === 'none') return {
    type: 'direct_change' as const, feature,
    reason: intake.control.exempt ? '真实user已明确豁免本请求，不创建Maison设计/CU/run。' : '同源规则判定为特别简单：直接修改，不创建蓝图、CU或Feature身份。',
    materials: { requirement: intake.user.text, session_ref: intake.session_ref, ...(input.externalRequest ? {
      request_file: path.relative(projectRoot, input.externalRequest.requestFile).replace(/\\/g, '/'), source_refs: input.externalRequest.sourceRefs } : {}) },
    ...(publication ? { publication } : {}),
    next: intake.control.exempt ? '沿用户本请求范围继续；不扩大真实授权和硬预算。' : publication?.construction_waits_for_approval
      ? '原用户要求批准后施工。先沿原请求取得真实批准，重新核对前门后再实施。'
      : (publication?.construction_command ? '先执行本单前置归档，只有真实读回放行后才能施工。' : '')
        + '同一作者继续本请求。先核实不可逆存量变换与真实授权，再执行相应动作；修改后调用现有compile，执行实际影响适用的review、UT、testing及架构检查。',
    steps: intake.control.exempt ? [] : publication?.construction_waits_for_approval ? [{ action: '原用户要求批准后施工，先沿原请求取得批准。' }] : [
      ...(publication?.construction_command ? [{ command: publication.construction_command }] : []),
      { command: `npm run compile -- --project-root ${JSON.stringify(projectRoot)} --session-ref ${JSON.stringify(intake.session_ref)} --json` },
      ...(publication && (publication.mode !== 'none' || publication.reason) && publication.command ? [{ command: publication.command }] : []),
    ],
  };

  const requirementArguments = input.requirementSourceFiles?.length === 1
    ? ['--requirement-file', input.requirementSourceFiles[0]]
    : ['--requirement', input.requirement ?? ''];
  const unknown = !managed && intake?.policy.selected === 'unknown'
    ? '档位未知，按完整设计推进。待核事实：' + intake.policy.unknown.map(key => intake.facts[key].reason).join('；')
      + '。启动前可按 framework/docs/operations/project-entry.md 补实际可读依据，发在正常可见助手文本后调用同一入口。无需为档位等待用户或增加判档轮次。'
    : '';
  const transport = intake?.control.transport?.mode ?? 'attended';
  const launch = `npx ts-node scripts/goal-mode-entry.ts --project-root ${JSON.stringify(projectRoot)} --prepare-run --run-mode attended --feature ${JSON.stringify(feature)} --adapter <active-adapter> <requirement-arguments>${intake ? ' --session-ref <session-ref>' : ''}`;
  return {
    type: 'design_preparation_required' as const, feature,
    reason: input.verificationOnly ? '按原请求独立核验当前对象，仅执行授权的观察和检查。'
      : unknown + '原请求进入同一 Goal runtime。设计链交付同版蓝图和八章，只有分别可交付、验收的多个结果才进入正式 CU 接收。',
    materials: { requirement: input.requirement, requirement_source_files: input.requirementSourceFiles ?? [], features_dir: relFeaturesDir(projectRoot),
      ...(intake ? { session_ref: intake.session_ref } : {}) },
    publication: designPublicationSummary(input.externalRequest),
    next: transport === 'unattended' ? '按原始用户选择接入无人值守；启动后在本对话执行回执的 wait_command，直到正式终点或真实等待条件。'
      : '在当前会话领取并执行准确返回的受管请求，直到正式终点或真实等待条件。',
    launch: { transport, command: launch, parameters: { requirement_arguments: requirementArguments, ...(intake ? { session_ref: intake.session_ref } : {}) } },
    steps: input.verificationOnly ? [{ skill: 'goal-mode', action: '从原请求形成可观察判据并返回核验结果。', parameters: { requested_phases: phases } }] : [
      { skill: 'component-design', action: '运行器派发原作者与独立核验。一个交付结果按原请求继续；确有多个独立结果时，按既有 CU 依赖继续。', parameters: { requested_phases: phases } },
    ],
  };
}

export class DesignDeliveryPreparationRequired extends Error {
  constructor(readonly result: NonNullable<ReturnType<typeof designDeliveryNextStep>>) { super(result.reason); }
}
