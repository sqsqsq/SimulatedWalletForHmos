import { loadFrameworkConfig, relFeaturesDir } from '../../config';
import { resolveWorkflowSpec } from '../../workflow-loader';
import { profileHasDesignLens } from './blueprint-provider-boundary';
import { loadCanonicalChangeUnit, parseChangeUnitFeatureId } from './change-unit-path';
import { readFeatureFrozenScope } from './feature-execution-scope';
import { featureTrackDeclPath } from './feature-track';
import * as fs from 'fs';
import * as YAML from 'yaml';
import { decideRunContinuation, inspectGoalRunCreation } from './goal-run-creation';
import { loadGoalRunManifestFromRun, isInitialDesignManifest } from './goal-manifest';
import { featurePhasesFromWorkflow } from './phase-transition-policy';
import { readRequestIntake } from './request-intake';

/** Read-only entry projection. The Goal runtime owns the subsequent design and CU calls. */
export function designDeliveryNextStep(input: {
  projectRoot: string; frameworkRoot: string; feature: string;
  completionTarget?: 'request' | 'feature'; requestedPhases?: string[];
  startPhase?: string; endPhase?: string; requirement?: string; requirementSourceFiles?: string[];
  sessionRef?: string;
}) {
  const { projectRoot, frameworkRoot, feature } = input;
  if (!profileHasDesignLens(loadFrameworkConfig(projectRoot).project_profile.name)) return null;
  try {
    const identity = parseChangeUnitFeatureId(feature);
    loadCanonicalChangeUnit(projectRoot, identity.blueprintId, identity.changeUnitId);
    return null;
  } catch { /* A name alone is not a canonical CU. */ }
  if (readFeatureFrozenScope(projectRoot, feature)) return null;
  let intake: ReturnType<typeof readRequestIntake> | undefined;
  try { intake = readRequestIntake({ projectRoot, frameworkRoot, sessionRef: input.sessionRef?.trim() || undefined }); } catch { /* Unavailable origin cannot authorize a direct frame; existing design/recovery remains. */ }
  const { findInitialDesignRun } = require('./initial-design-delivery') as typeof import('./initial-design-delivery');
  const managed = findInitialDesignRun({ projectRoot, feature, requirement: input.requirement });
  const continuation = managed ? null : decideRunContinuation({ projectRoot, frameworkRoot, feature, call: {
    requirement: input.requirement, requirementSourceFiles: input.requirementSourceFiles,
  } });
  if (continuation?.kind === 'rejoin' || continuation?.kind === 'successor') {
    const manifest = loadGoalRunManifestFromRun(projectRoot, continuation.kind === 'rejoin' ? continuation.runId : continuation.source, { feature });
    const creation = inspectGoalRunCreation(projectRoot, manifest);
    if (!isInitialDesignManifest(manifest) && (creation.state === 'complete' || creation.state === 'legacy')) return null;
  }
  if (continuation?.kind === 'hold') return null; // Existing recovery owns this decision.
  if (intake?.control.exempt || !managed && intake?.policy.blueprint === 'none') return {
    type: 'direct_change' as const, feature,
    reason: intake.control.exempt ? '真实user已明确豁免本请求，不创建Maison设计/CU/run。' : '同源规则判定为特别简单：直接修改，不创建蓝图、CU或Feature身份。',
    materials: { requirement: intake.user.text, session_ref: intake.session_ref },
    next: intake.control.exempt ? '沿用户本请求范围继续；不扩大真实授权和硬预算。' : '同一作者继续本请求。先核实不可逆存量变换与真实授权，再执行相应动作；修改后调用现有compile，执行实际影响适用的review、UT、testing及架构检查。',
    steps: intake.control.exempt ? [] : [{ command: `npm run compile -- --project-root ${JSON.stringify(projectRoot)} --session-ref ${JSON.stringify(intake.session_ref)} --json` }],
  };

  if (!managed && intake?.policy.blueprint === 'compact') return {
    type: 'compact_design_required' as const, feature,
    reason: '同源判定为小型；在同一蓝图完成本请求设计，不创建 CU 或初始设计 Goal。',
    materials: { requirement: intake.user.text, session_ref: intake.session_ref, requirement_source_files: input.requirementSourceFiles ?? [] },
    next: '沿同一 checker 准备原请求的设计地址与来源，在该地址写目标、验收 ID、已知文件和必要局部选择。涉及路由或持久化时，写明实际跳转或重启读回的步骤与预期，并执行适用验证。新事实需要完整设计时，保留原 request、蓝图地址与有效材料，原位补全。',
    steps: [{ skill: 'component-design', command: `npm run check:component-blueprint -- --project-root ${JSON.stringify(projectRoot)} --blueprint <actual-blueprint-id> --session-ref ${JSON.stringify(intake.session_ref)} --prepare-source --json` }],
  };

  const file = featureTrackDeclPath(projectRoot, feature);
  const candidate = fs.existsSync(file) ? YAML.parse(fs.readFileSync(file, 'utf8'))?.execution_scope : undefined;
  const target = input.completionTarget ?? candidate?.request?.completion_target ?? 'feature';
  if (target !== 'feature') return null;
  const workflowPhases: string[] = featurePhasesFromWorkflow(resolveWorkflowSpec(projectRoot, { frameworkRoot }));
  const start = input.startPhase ? workflowPhases.indexOf(input.startPhase) : 0;
  const end = input.endPhase ? workflowPhases.indexOf(input.endPhase) + 1 : workflowPhases.length;
  const phases: string[] = input.requestedPhases ?? candidate?.request?.requested_phases ?? workflowPhases.slice(start, end);
  if (!intake && !phases.some(phase => phase === 'spec' || phase === 'plan')) return null;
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
    reason: unknown + '原始完整交付进入同一 Goal runtime 的完整设计，CU 边界待定。设计准入后按真实交付、消费与分批验收边界提出候选，经原接收器接受再施工。',
    materials: { requirement: input.requirement, requirement_source_files: input.requirementSourceFiles ?? [], features_dir: relFeaturesDir(projectRoot),
      ...(intake ? { session_ref: intake.session_ref } : {}) },
    next: transport === 'unattended' ? '按原始用户选择接入无人值守；启动后在本对话执行回执的 wait_command，直到正式终点或真实等待条件。'
      : '在当前会话领取并执行准确返回的受管请求，直到正式终点或真实等待条件。',
    launch: { transport, command: launch, parameters: { requirement_arguments: requirementArguments, ...(intake ? { session_ref: intake.session_ref } : {}) } },
    steps: [
      { skill: 'component-design', action: 'runtime签发受控作者请求，读取原始需求及已有蓝图/准入/CU；续用既有材料，完成蓝图、真实独立质询与校验，不凭空填写CU身份。', command: 'npm run check:component-blueprint -- --project-root <project-root> --blueprint <actual-blueprint-id> --write-review --json' },
      { action: '无 CU 时在既有蓝图 blueprint/ 目录写 JSON 数组 [{providerId, artifact}] 临时候选，不放工作区根；命令接受成功即删除候选（readiness 未就绪也删除），拒绝时保留，清理失败只提示。已有 CU 时仅用 --readiness 重派生（含指针调和和文档物化）。', command: `npm run check:change-unit -- --project-root <project-root> --blueprint <actual-blueprint-id> --accept-candidates "${relFeaturesDir(projectRoot)}/<actual-blueprint-id>/blueprint/change-unit-candidates.json" --json`, resume_command: 'npm run check:change-unit -- --project-root <project-root> --blueprint <actual-blueprint-id> --readiness --json' },
      { skill: 'change-unit-progression', action: '按既有 ready-set/selector 选择，读取命令返回的 canonical Feature id；不跳过 CU 依赖。', command: 'npx ts-node scripts/goal-mode-entry.ts --project-root <project-root> --prepare-scope --feature <returned-feature-id> --completion-target feature --requested-results <requested-results> --requested-phases <requested-phases> <requirement-arguments>', parameters: { project_root: projectRoot, requested_phases: phases, requirement_arguments: requirementArguments, requirement_source_files: input.requirementSourceFiles ?? [] } },
    ],
  };
}

export class DesignDeliveryPreparationRequired extends Error {
  constructor(readonly result: NonNullable<ReturnType<typeof designDeliveryNextStep>>) { super(result.reason); }
}
