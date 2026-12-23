import * as fs from 'fs';
import * as path from 'path';
import { createHash } from 'crypto';
import * as YAML from 'yaml';
import { prepareDesignRequest, type PreparedDesignRequest } from './automatic-request';
import { componentBlueprintPath, loadCanonicalBlueprint, resolveComponentBlueprintRef } from './component-blueprint-path';
import { asRecord } from './component-blueprint-model';
import { isSmallBlueprintRequest, validateComponentBlueprint } from './component-blueprint-validator';
import { currentScopeItems } from './blueprint-requirement-traceability';
import { validateBlueprintReviewPublication } from './blueprint-host-seams';
import { blueprintReviewPath, materializeBlueprintReview } from './blueprint-review-materialization';
import { isInsideProjectRoot, projectRootDriveSpellings, realProjectPath } from './project-relative-path';
import { DESIGN_PUBLICATION_TIMING, STORY_PUBLICATION_REQUIREMENT_TIMING, STORY_LOCAL_TOOL_TIMING, STORY_REVIEW_TIMING, resolveDesignExtensionBindings, runDesignExtensionAction } from './design-extension-action';
import { releaseLock, tryAcquireLock } from './goal-run-lock';
import { managedDshPreflightDetail } from './invocation-completion';
import { capturePhaseInvocationSnapshot, diffPhaseInvocationSnapshots, phaseWriteWindows, type PhaseInvocationSnapshot } from './phase-write-boundary';
import type { DesignRepairInvocationGuard, DesignRepairInvokeOutcome } from './design-repair-unattended';
import { stableStringify } from './evidence-bytes';
import { selectBlueprintRequestContent } from './blueprint-skill-projection';
import type { RequestIntake, PublicationReviewReadScope } from './request-intake';
import type { ExternalDesignSource } from './design-source-acquisition';
import type { ExtensionBinding } from './types';
import { designIntentHasUnquotedToken, isRequirementReferenceImage, namedRequestPaths, requestWritePaths } from './request-intake';
import { publicationOriginalIdentity, type PublicationOriginalIdentity } from './publication-originals';
import { workUnitExtensionControlRoot, workUnitWriteDisposition, type PhaseWriteBoundaryResolution } from './repair-responsibility';
import { collectStoryDraft, resolveStoryWriteScope, storyArchiveAttachments, storyDeclaredOutputs, storyDraftFileIdentities, storyReadyReply, storyRequiresArchiveReferenceEvidence, StoryCollectionFinding, type StoryDraft, type StoryReadyReply, type StoryWriteScope } from './story-publication-artifacts';
import type { StoryToolGrant } from './goal-phase-executor';
import type { SessionExecutionRequest } from './session-execution-handoff';
import { currentPublicationResponse, parsePublicationVerdict, publicationEvidenceCurrent, publicationInvocationEvidence, publicationResponseEvidence,
  storyReviewProjection, publicationReviewObservationIssues,
  type PublicationFeedback, type PublicationFinding, type PublicationInvocationEvidence, type PublicationInvocationOutcome, type PublicationResponse, type PublicationReview, type PublicationVerdict } from './story-publication-review';
import { parseStoryValidationResult, selectStoryValidation, storyValidationMaterial, type StoryValidationState, type StoryValidationAcceptance } from './story-publication-validation';
import { consumeCorrectionFailure, currentCorrectionProgress, finishCorrectionCheck, observeCollectorFailure, observeCollectorPass,
  observeValidation, rememberCollectorPass, type StoryCorrectionProgress } from './story-correction-progress';
import type { StoryReviewAccess } from './story-review-access';
export type { PublicationFeedback, PublicationFinding, PublicationInvocationOutcome, PublicationResponse, PublicationReview } from './story-publication-review';

export const DESIGN_PUBLICATION_AUTHOR = 'design-publication-author';
export const DESIGN_PUBLICATION_VERIFIER = 'design-publication-verifier';
const STORY_REPLY_FORMAT = '最终只交一个完整 JSON 对象。若需先说明，将唯一回报作为空行隔开的完整末段 JSON 或唯一完整末尾 JSON 围栏，之后不附文字。';

type Mode = 'none' | 'local' | 'archive';
type RemoteVersion = { revision: string; sha256: string };
type Document = { path: string; sha256: string };
type Design = { kind: 'compact' | 'full'; revision: number; sha256: string; review_sha256?: string };
type PublicationBasis = { kind: 'trivial' | 'compact' | 'full'; sha256: string; design?: Omit<Design, 'kind'>; acceptance_ids?: string[] };
type RuleReference = { path: string; sha256: string };
interface PublicationDecision {
  input_sha256: string;
  rule: null | { plugin: string; binding: string; version: string; manifest_sha256: string; script_sha256: string; required: boolean; review_required: boolean; display_required?: boolean; reason: string; rule_refs: RuleReference[] };
  mode: Mode;
  review_required: boolean;
  reason?: string;
  unlock_condition?: string;
}

export interface DesignPublicationRequest {
  projectRoot: string;
  frameworkRoot: string;
  blueprintId: string;
  requestFile: string;
  sessionRef?: string;
  deadline?: string;
  signal?: AbortSignal;
  beforeConstruction?: boolean;
  publicationResponse?: PublicationResponse;
  /** Explicit direct delivery, or the actual previous waiting invocation of the resumed original Goal. */
  reviewRestart?: true | string;
  reviewCapability?: () => StoryReviewAccess['capability'] | undefined;
}

export type PublicationExecutor = (instruction: string, guard: PublicationInvocationGuard, deadline?: string) => Promise<PublicationInvocationOutcome>;
export type DesignPublicationResult = { status: 'skipped' | 'local' | 'archived' | 'released' | 'handoff' | 'waiting' | 'needs_owner';
  document?: string; receipt?: string; reason?: string; unlock_condition?: string; next_command?: string; wait_kind?: 'external' | 'human';
  request_file?: string; feedback_invoke_id?: string; findings?: PublicationFinding[] };

interface ArchivePayload {
  locator: string;
  subject_id: string;
  request_file: string;
  basis: PublicationBasis;
  document: Document;
  attachments: { path: string; remote_name: string; sha256: string }[];
  baseline: RemoteVersion;
}

interface PublicationState {
  decision?: PublicationDecision;
  reference_images?: PublicationOriginalIdentity[];
  output_root?: string;
  draft?: StoryDraft;
  author?: PublicationInvocationEvidence;
  feedback?: StoryPublicationFeedback;
  review?: PublicationReview;
  correction?: StoryCorrection;
  correction_progress?: StoryCorrectionProgress;
  validation?: StoryValidationState;
  pending?: { payload: ArchivePayload; receipt: string; plugin: string; authorization: string; archive_binding: string; requires_reference_evidence?: true; correction?: string };
  success?: NonNullable<PublicationState['pending']>;
  applied_correction?: string;
  construction_released?: { authorization: string };
}

/** A carried answer retains its original reader/author role even when feedback is forwarded to another role. */
type StoryPublicationFeedback = PublicationFeedback & { response_role?: PublicationFeedback['role'] };

interface StoryCorrection {
  source: 'collector' | 'validator';
  author: PublicationInvocationEvidence;
  scope_sha256: string;
  findings: PublicationFinding[];
  ready?: StoryReadyReply;
  paused?: true;
}

export interface PublicationInvocationGuard extends DesignRepairInvocationGuard {
  resolution: PhaseWriteBoundaryResolution;
  storyScope: StoryWriteScope;
  runtimeDir?: string;
  resumeInvocationId?: string;
}

const sha = (data: string | Buffer) => createHash('sha256').update(data).digest('hex');
const relative = (root: string, file: string) => path.relative(root, file).replace(/\\/g, '/');
const equal = (a: unknown, b: unknown) => stableStringify(a) === stableStringify(b);
const isHash = (value: unknown): value is string => typeof value === 'string' && /^[a-f0-9]{64}$/.test(value);
const fileData = (file: string) => fs.readFileSync(file);
function remoteVersion(value: unknown): RemoteVersion | undefined {
  const version = asRecord(value);
  if (typeof version?.revision === 'string' && version.revision.trim() && isHash(version.sha256)) {
    return { revision: version.revision, sha256: version.sha256 };
  }
  return undefined;
}

function nextCommand(input: DesignPublicationRequest, prepareSource = false): string {
  return `npm run check:component-blueprint -- --project-root ${JSON.stringify(input.projectRoot)} --blueprint ${JSON.stringify(input.blueprintId)} --request-file ${JSON.stringify(input.requestFile)} ${prepareSource ? '--prepare-source' : '--deliver-publication' + (input.beforeConstruction ? ' --publication-before-construction' : '')} --json`;
}

function waiting(input: DesignPublicationRequest, reason: string, unlock_condition: string, wait_kind: 'external' | 'human' = 'external'): DesignPublicationResult {
  return { status: 'waiting', reason, unlock_condition, wait_kind, request_file: input.requestFile, next_command: nextCommand(input) };
}

function readObject(file: string): Record<string, unknown> {
  const record = asRecord(JSON.parse(fs.readFileSync(file, 'utf8')));
  if (!record) throw new Error('本地出版依据格式无效。');
  return record;
}

function publicationRecord(projectRoot: string, requestFile: string): string {
  return realProjectPath(projectRoot, relative(projectRoot, path.join(path.dirname(requestFile), 'publication.json')), '本单出版记录');
}

function readPublicationState(file: string): PublicationState {
  return fs.existsSync(file) ? readObject(file) : {};
}

function readOriginal(input: DesignPublicationRequest, publicationReviewScope?: PublicationReviewReadScope) {
  const requestFile = realProjectPath(input.projectRoot, input.requestFile, '原设计请求');
  if (!fs.existsSync(requestFile)) return undefined;
  const carrier = readObject(requestFile);
  if (typeof carrier.design_target === 'string' && carrier.design_target !== relative(input.projectRoot, componentBlueprintPath(input.projectRoot, input.blueprintId))
    || typeof carrier.origin_request === 'string' && readObject(realProjectPath(input.projectRoot, carrier.origin_request, '原 Goal')).feature !== input.blueprintId) {
    throw new Error('本单出版入口与原请求主体不一致。');
  }
  const prepared = prepareDesignRequest({ ...input, sessionRef: undefined, userDeadlineAt: input.deadline, readonly: true, publicationReviewScope });
  if (input.sessionRef && input.sessionRef !== prepared.intake?.session_ref) {
    throw new Error('请先沿本单原请求受理真实用户更正，再续办归档。');
  }
  return { requestFile, prepared, source: prepared.externalSource, intent: prepared.intake?.design_intent };
}

function ruleCandidates(input: Pick<DesignPublicationRequest, 'projectRoot' | 'frameworkRoot'>, prepared: PreparedDesignRequest) {
  const intake = prepared.intake;
  if (!intake || intake.control.exempt || intake.design_intent?.source_only) return [];
  const candidates = resolveDesignExtensionBindings(input.projectRoot, STORY_PUBLICATION_REQUIREMENT_TIMING,
    prepared.externalSource?.plugin_id ?? intake.design_intent?.source?.plugin_id, input.frameworkRoot)
    .filter(binding => binding.selected);
  const named = candidates.filter(binding => (intake.user_messages ?? [intake.user])
    .some(user => designIntentHasUnquotedToken(user.text, binding.ability)));
  return named.length ? named : candidates;
}

export function hasSelectedPublicationRule(input: Pick<DesignPublicationRequest, 'projectRoot' | 'frameworkRoot'>, prepared: PreparedDesignRequest): boolean {
  return ruleCandidates(input, prepared).length > 0;
}

function originalUsers(prepared: PreparedDesignRequest): { id: string; text: string }[] {
  if (prepared.publicationUsers) return prepared.publicationUsers;
  const intake = prepared.intake;
  if (!intake) return [];
  const users = (intake.user_messages ?? [intake.user]).map(({ id, text }) => ({ id, text }));
  const evidence = intake.design_intent?.evidence;
  if (evidence && !users.some(user => user.id === evidence.user_id)) users.push({ id: evidence.user_id, text: evidence.quote });
  return users;
}

function ruleReference(root: string, binding: ExtensionBinding, value: string): RuleReference {
  const [file, ...fragment] = value.split('#');
  const withinPackage = path.resolve(binding.rootDir, file);
  const candidate = isInsideProjectRoot(binding.rootDir, withinPackage) && fs.existsSync(withinPackage)
    ? relative(root, withinPackage) : file;
  const actual = realProjectPath(root, candidate, '项目已采纳的 Story 规则原件');
  if (!fs.statSync(actual).isFile()) throw new Error('Story 规则出处必须是可读文件。');
  return { path: relative(root, actual) + (fragment.length ? '#' + fragment.join('#') : ''), sha256: sha(fileData(actual)) };
}

function publicationDecisionInput(input: DesignPublicationRequest, original: Original, candidates: ExtensionBinding[], state: PublicationState) {
  const { prepared, intent, source } = original;
  const intake = prepared.intake!;
  const requested = intent?.publication ?? 'unspecified';
  const root = input.projectRoot;
  const fileHashes = (files: string[]) => [...new Set(files)].map(ref => {
    const file = realProjectPath(root, ref.split('#', 1)[0], 'Story 规则输入');
    return [ref, sha(fileData(file))];
  });
  const originals = publicationReferenceInputs(input, original, state);
  const publicationIdentities = [...new Map([...originals.identities,
    ...(!prepared.publicationMaterialGap ? source?.publication_sources ?? [] : [])].map(item => [item.path, item.sha256]))];
  const publicationSources = publicationIdentities.map(([file]) => file);
  const payload = { project_root: root, request_file: relative(root, original.requestFile), subject_id: input.blueprintId,
    ...(source ? { source: { plugin_id: source.plugin_id, locator: source.locator } } : {}),
    scale: intake.policy.selected, targets: [...new Set(intake.targets)].sort(), ...(intake.control.fixed ? { fixed_scale: intake.control.fixed } : {}),
    intent: { publication: requested, ...(intent?.review_required ? { review_required: true } : {}), ...(intent?.design_only ? { design_only: true } : {}) },
    user_messages: originalUsers(prepared), source_refs: [...new Set([...prepared.sourceRefs, ...prepared.publicationSourceRefs ?? []])], material_sources: prepared.materialSources ?? [],
    ...(publicationSources.length ? { publication_sources: publicationSources } : {}) };
  const refHashes = (rule: PublicationDecision['rule']) => rule?.rule_refs.map(ref => {
    try { return { path: ref.path, sha256: sha(fileData(realProjectPath(root, ref.path.split('#', 1)[0], 'Story 规则原件'))) }; }
    catch { return { path: ref.path, sha256: '' }; }
  }) ?? [];
  const bindingKeys = candidates.map(binding => ({ plugin: binding.ability, id: binding.id, enabled: binding.enabled,
    ref: binding.ref, script: binding.absPath && fs.existsSync(binding.absPath) ? sha(fileData(binding.absPath)) : null,
    manifest: fs.existsSync(path.join(binding.rootDir, 'manifest.yaml')) ? sha(fileData(path.join(binding.rootDir, 'manifest.yaml'))) : null }));
  const fingerprints = (refs: RuleReference[]) => {
    const sources = [...fileHashes([...payload.source_refs, ...payload.material_sources]), ...publicationIdentities];
    return projectRootDriveSpellings(root).map(project_root => sha(stableStringify({ payload: { ...payload, project_root }, sources, bindings: bindingKeys, refs })));
  };
  return { requested, payload, fingerprints, refHashes, gap: originals.gap };
}

async function decidePublication(input: DesignPublicationRequest, original: Original, state: PublicationState, candidates: ExtensionBinding[]): Promise<PublicationDecision | undefined> {
  const { prepared, intent, source } = original;
  const intake = prepared.intake;
  if (!intake || intake.control.exempt || intent?.source_only) return undefined;
  const { requested, payload, fingerprints, refHashes, gap } = publicationDecisionInput(input, original, candidates, state);
  const mode: Mode = requested === 'archive' || requested === 'local' ? requested : 'none';
  const selected = candidates.length === 1 ? candidates[0] : undefined;
  const root = input.projectRoot;
  const old = state.decision;
  // A missing publication original is not a new business decision to waive the
  // already adopted obligation. Re-evaluate after the original has been recovered.
  if (old?.mode !== undefined && old.mode !== 'none' && (requested === 'unspecified' || requested === old.mode)
    && gap) return old;
  const inputHashes = fingerprints(refHashes(old?.rule ?? null));
  if (old && inputHashes.includes(old.input_sha256) && (!old.reason || old.reason.startsWith('本单明确不要稿'))) return old;
  const result: PublicationDecision = { input_sha256: inputHashes[0], mode, review_required: intent?.review_required === true, rule: null };
  const problem = (reason: string, unlock_condition: string): PublicationDecision => ({ ...result,
    // A previously established obligation remains visible during a temporary dependency failure.
    mode: mode === 'none' && old?.mode === 'local' ? 'local' as const : mode, rule: old?.rule ?? null, reason, unlock_condition });
  if (candidates.length > 1) return problem('本单有多个已选 Story 规则提供方。', '沿原请求确认适用的唯一提供方。');
  if (!selected) {
    if (old?.rule?.required || old?.rule?.review_required && mode !== 'none') return problem('此前已经采用的本单交付规则目前不可用。', '恢复已采用的规则或取得本单有权豁免。');
    return result;
  }
  if (!selected.enabled || !selected.absPath) return problem(selected.reason ?? '本单所需 Story 规则不可用。', '恢复宿主已采用的规则后续办原请求。');
  if (source && !intake.control.fixed && intake.policy.selected === 'unknown') return problem('本单外部原件的实际规模尚未核定。', '核对本批来源及真实规模后继续。');
  const resolution = { projectRoot: root, executionRole: 'verifier' as const, protectedRoots: fs.readdirSync(root).filter(name => name !== '.git') };
  const snapshotOptions = { wholeProject: true, ...(prepared.originRequest ? { runtimeExcluded: [path.dirname(path.resolve(root, prepared.originRequest))] } : {}) };
  const before = capturePhaseInvocationSnapshot(resolution, snapshotOptions);
  if (before.failureReason) return problem('本单只读规则的输入范围暂不可核实。', '恢复本单材料可读性后继续。');
  const response = await runDesignExtensionAction(root, selected, payload, { frameworkRoot: input.frameworkRoot,
    deadline: prepared.userDeadlineAt, signal: input.signal });
  const delta = diffPhaseInvocationSnapshots(before, capturePhaseInvocationSnapshot(resolution, snapshotOptions));
  if (delta.kind === 'changed') return problem('本单只读规则实际改变了宿主文件：' + delta.changes.map(change => change.path).join('、'),
    '由规则维护方保全实际变化并恢复本单只读判断能力。');
  if (delta.kind === 'unverifiable') return problem('本单只读规则的实际变化无法核实。', '恢复本单输入范围后续办。');
  if (response.status !== 'success') return problem(response.reason, response.unlock_condition);
  if (typeof response.required !== 'boolean' || typeof response.review_required !== 'boolean'
    || response.display_required !== undefined && typeof response.display_required !== 'boolean'
    || typeof response.reason !== 'string' || !response.reason.trim() || !Array.isArray(response.rule_refs)
    || !response.rule_refs.length || !response.rule_refs.every(ref => typeof ref === 'string' && ref.trim())) {
    return problem('Story 规则结果或出处不完整。', '由扩展维护方修复实际规则的输出后续办。');
  }
  try {
    const refs = response.rule_refs.map(ref => ruleReference(root, selected, ref as string));
    const manifest = fileData(path.join(selected.rootDir, 'manifest.yaml'));
    const version = asRecord(YAML.parse(manifest.toString('utf8')))?.version;
    if (typeof version !== 'string' || !version.trim()) throw new Error('本单规则提供方版本不可核实。');
    result.input_sha256 = fingerprints(refs)[0];
    result.rule = { plugin: selected.ability, binding: selected.id, version, manifest_sha256: sha(manifest), script_sha256: sha(fileData(selected.absPath)), required: response.required,
      review_required: response.review_required, ...(typeof response.display_required === 'boolean' ? { display_required: response.display_required } : {}),
      reason: response.reason, rule_refs: refs };
    result.review_required ||= response.review_required;
    if (requested === 'unspecified' && response.required) result.mode = 'local';
    if (requested === 'none' && response.required) {
      result.reason = `本单明确不要稿，与已采用的必交规则冲突：${response.reason}`;
      result.unlock_condition = '沿原请求核实规则出处并取得有权豁免或更正。';
    }
    return result;
  } catch (error) {
    return problem((error as Error).message, '恢复本单规则出处后续办原请求。');
  }
}

async function preparePublicationDecision(input: DesignPublicationRequest, original: Original, state: PublicationState): Promise<{
  original: Original; decision?: PublicationDecision;
}> {
  if (!original.prepared.intake || original.prepared.intake.control.exempt || original.intent?.source_only) return { original };
  const candidates = ruleCandidates(input, original.prepared);
  if (!state.decision && !candidates.length && original.intent?.publication !== 'local'
    && original.intent?.publication !== 'archive' && !original.intent?.review_required) return { original };
  const prepared = preparePublicationOriginal(input, original);
  return { original: prepared, decision: await decidePublication(input, prepared, state, candidates) };
}

export async function prepareDesignPublication(input: DesignPublicationRequest): Promise<void> {
  const original = readOriginal(input);
  if (!original || original.prepared.originGap || !original.prepared.intake) return;
  const stateFile = publicationRecord(input.projectRoot, original.requestFile);
  const lockPath = stateFile + '.lock';
  const lock = tryAcquireLock(lockPath, { run_id: 'publication-' + sha(input.requestFile).slice(0, 16) });
  if (!lock) return;
  try {
    const state = readPublicationState(stateFile);
    const assessment = await preparePublicationDecision(input, original, state);
    const { decision } = assessment;
    let changed = false;
    if (decision && !equal(state.decision, decision)) { state.decision = decision; changed = true; }
    if (decision && decision.mode !== 'none' && retainPublicationReferences(input, assessment.original, state)) changed = true;
    if (publicationNoObligation(assessment.original, state) && state.feedback && !state.feedback.closed) { state.feedback.closed = true; changed = true; }
    if (changed) saveState(stateFile, state);
  } finally { releaseLock(lockPath, lock.ownerId); }
}

function selectBindings(input: DesignPublicationRequest, mode: Mode, source?: ExternalDesignSource, provider?: string, prepared?: PreparedDesignRequest) {
  const candidates = resolveDesignExtensionBindings(input.projectRoot, DESIGN_PUBLICATION_TIMING, source?.plugin_id ?? provider, input.frameworkRoot);
  const enabled = candidates.filter(candidate => candidate.enabled && candidate.absPath);
  const knowledge = enabled.filter(candidate => candidate.kind === 'knowledge' && candidate.document);
  const named = !source && !provider && prepared ? knowledge.filter(binding => originalUsers(prepared).some(user => designIntentHasUnquotedToken(user.text, binding.ability))) : [];
  const choices = named.length ? named : knowledge;
  const selected = choices.length === 1 ? choices[0] : undefined;
  const actions = enabled.filter(candidate => candidate.kind === 'action' && candidate.ability === selected?.ability);
  const action = actions.length === 1 ? actions[0] : undefined;
  const ready = !!selected && (mode !== 'archive' || !!action && !!source?.plugin_id && !!source.locator);
  return { action, knowledge: selected, ready,
    problem: candidates.filter(binding => binding.selected && (!binding.enabled || binding.issue)).map(binding => `${binding.ability}:${binding.id} ${binding.reason ?? '资源不可用'}`).join('；') };
}

export function designPublicationSummary(prepared?: PreparedDesignRequest, decision?: PublicationDecision) {
  const intake = prepared?.intake;
  if (!intake) return undefined;
  decision ??= prepared && readPublicationState(path.join(path.dirname(prepared.requestFile), 'publication.json')).decision;
  const intent = intake.design_intent;
  if (intake.control.exempt || intent?.source_only) decision = undefined;
  const mode: Mode = intake.control.exempt || intent?.source_only ? 'none'
    : decision?.mode ?? (intent?.publication === 'local' || intent?.publication === 'archive' ? intent.publication : 'none');
  const source = intent?.source;
  const evidence = intent?.evidence ?? { session_ref: intake.session_ref, user_id: intake.user.id, quote: intake.user.text };
  const subject = source ? `本单 ${source.locator}（${source.plugin_id}）` : '本次无选定外部单';
  const description = mode === 'archive' ? '按请求归档' : mode === 'local' ? '只交付本地 Story' : '当前不归档';
  const endpoint = intent?.source_only ? '取材后结束' : intent?.design_only ? '交付止于设计' : '沿原交付终点';
  const independentOrder = /(?:施工|开工|实现|开发|编码).{0,12}(?:不用|无需|不必|不需要)等(?:待)?.{0,10}(?:归档|回执|读回)|(?:归档|回执).{0,10}(?:并行|不阻塞|不影响).{0,10}(?:施工|开工|开发)/u;
  const dependentOrder = /(?:先|必须|须|等(?:待)?).{0,18}(?:归档|回执|读回).{0,12}(?:再|后|才能|才可).{0,8}(?:施工|开工|实现|开发|编码)|(?:归档|读回).{0,8}(?:后|通过后).{0,8}(?:施工|开工|实现|开发|编码)/u;
  const orderText = [...originalUsers(prepared)].reverse().find(user => independentOrder.test(user.text) || dependentOrder.test(user.text));
  const independent = !!orderText && independentOrder.test(orderText.text);
  return { mode, review_required: decision?.review_required ?? intent?.review_required === true, design_only: intent?.design_only === true, ...(source ? { source } : {}), evidence,
    ...(decision?.rule ? { rule: decision.rule } : {}), ...(decision?.reason ? { reason: decision.reason, unlock_condition: decision.unlock_condition } : {}),
    summary: `${subject}，${description}，${endpoint}，依据原用户消息「${evidence.quote}」。`,
    ...(intent?.construction_waits_for_approval ? { construction_waits_for_approval: true as const } : {}),
    ...(mode === 'archive' && independent ? { construction_independent_of_publication: true as const } : {}) };
}

export function describeDesignPublication(input: DesignPublicationRequest):
  (NonNullable<ReturnType<typeof designPublicationSummary>> & { bindings_ready: boolean; reason?: string; command?: string; construction_command?: string; output_root?: string; document?: string; source_notices?: string[] }) | undefined {
  const original = readOriginal(input);
  const state = original && readPublicationState(publicationRecord(input.projectRoot, original.requestFile));
  const selected = designPublicationSummary(original?.prepared, state?.decision);
  if (!original || original.prepared.originGap || !selected) return undefined;
  const construction = selected.mode === 'archive' && !selected.construction_independent_of_publication && !selected.design_only
    ? { construction_command: nextCommand({ ...input, beforeConstruction: true }) } : {};
  if (!state?.decision && hasSelectedPublicationRule(input, original.prepared)) return { ...selected, bindings_ready: false,
    reason: '本单已选择项目 Story 规则，尚需取得有效规则结果。', unlock_condition: '沿原请求准备或续办本单出版决定。', command: nextCommand(input), ...construction };
  if (selected.reason) return { ...selected, bindings_ready: false, command: nextCommand(input), ...construction };
  if (selected.mode === 'none') return { ...selected, bindings_ready: true };
  const references = publicationReferenceInputs(input, original, state ?? {});
  if (references.gap) {
    const result = publicationSourceWaiting(input, original, references.gap);
    return { ...selected, bindings_ready: false, command: result.next_command, ...construction,
      reason: result.reason, unlock_condition: result.unlock_condition };
  }
  const selection = selectBindings(input, selected.mode, original.source, state?.decision?.rule?.plugin, original.prepared);
  const output = publicationOutputRoot(input, original, state ?? {});
  return { ...selected, bindings_ready: selection.ready, command: nextCommand(input), ...construction,
    ...(references.notices.length ? { source_notices: references.notices } : {}),
    output_root: relative(input.projectRoot, output),
    ...(selection.knowledge?.document ? { document: relative(input.projectRoot, path.resolve(output, selection.knowledge.document)) } : {}),
    ...(!selection.ready ? { reason: selection.problem || (selected.mode === 'local' ? '本单所需的业务写作知识及正文声明不可用。' : '本单所需的同包归档动作和业务写作知识不可用。') } : {}) };
}

export function publicationConstructionReleased(input: DesignPublicationRequest): boolean {
  const original = readOriginal(input);
  if (!original || original.intent?.publication !== 'archive') return false;
  const saved = readPublicationState(publicationRecord(input.projectRoot, original.requestFile)).construction_released;
  return saved?.authorization === archiveAuthority(original.intent);
}

function archiveAuthority(intent: Original['intent']): string | undefined {
  return intent?.publication === 'archive' ? (intent.archive_evidence ?? intent.evidence).session_ref : undefined;
}

export function compactPublicationBound(input: DesignPublicationRequest): boolean {
  try {
    const original = readOriginal(input);
    return !!original && designBasis(input, original, false).design.kind === 'compact';
  } catch { return false; }
}

export function publicationArchivePending(input: DesignPublicationRequest): boolean {
  const file = realProjectPath(input.projectRoot, input.requestFile, '原设计请求');
  return !!readPublicationState(publicationRecord(input.projectRoot, file)).pending;
}

function publicationNoObligation(original: Original, state: PublicationState): boolean {
  const selected = designPublicationSummary(original.prepared, state.decision);
  return selected?.mode === 'none' && !selected.reason;
}

function storePublicationResponse(input: DesignPublicationRequest, state: PublicationState, response: PublicationResponse, stateFile: string,
  options: { pendingOwner?: true } = {}): void {
  const feedback = state.feedback;
  if (!feedback || feedback.feedback_invoke_id !== response.feedback_invoke_id) throw new Error('答复与本单当前未关闭的问题不一致。');
  if (!publicationEvidenceCurrent(input.projectRoot, feedback)) throw new Error('本单实际问题交回原件尚不可核实。');
  const evidence = publicationResponseEvidence(input.projectRoot, response);
  const pendingOwner = options.pendingOwner && feedback.target === 'owner';
  const same = equal(feedback.response, response) && equal(feedback.response_evidence, evidence);
  if (same && (!feedback.response_pending_owner || pendingOwner)) return;
  if (feedback.closed) throw new Error('本单该问题已经关闭，需要沿原请求受理新的实际问题。');
  if (feedback.target === 'owner' && feedback.response && feedback.response.feedback_invoke_id !== feedback.feedback_invoke_id
    && feedback.response.explanation === response.explanation && equal(feedback.response_evidence, evidence)) {
    throw new Error('原作者已收到相同问题的这份说明和原件，尚无新增事实可以继续。');
  }
  feedback.response = { feedback_invoke_id: response.feedback_invoke_id, explanation: response.explanation, evidence_refs: response.evidence_refs };
  feedback.response_evidence = evidence;
  feedback.response_role = feedback.role;
  if (pendingOwner) feedback.response_pending_owner = true;
  else delete feedback.response_pending_owner;
  saveState(stateFile, state);
}

/** Read the current original owner's work, never reassign an already answered feedback to that owner. */
export function readPublicationFeedback(input: DesignPublicationRequest, options: { includeAnswered?: boolean } = {}): PublicationFeedback | undefined {
  const original = readOriginal(input);
  if (!original || original.prepared.originGap) return undefined;
  const state = readPublicationState(publicationRecord(input.projectRoot, original.requestFile));
  if (publicationNoObligation(original, state)) return undefined;
  const { feedback } = state;
  if (!feedback || feedback.closed || feedback.target !== 'owner') return undefined;
  if (!publicationEvidenceCurrent(input.projectRoot, feedback)) throw new Error('本单实际问题交回原件尚不可核实。');
  const response = currentPublicationResponse(input.projectRoot, feedback, { includePendingOwner: true });
  if (response && response.feedback_invoke_id !== feedback.feedback_invoke_id) return undefined;
  if (response && !feedback.response_pending_owner && !options.includeAnswered) return undefined;
  return { ...feedback, response, ...(response ? {} : { response_evidence: undefined }) };
}

export async function submitPublicationResponse(input: DesignPublicationRequest, response: PublicationResponse, options: { pendingOwner?: true } = {}): Promise<void> {
  const original = readOriginal(input);
  if (!original || original.prepared.originGap) throw new Error('本单原请求暂不可核实。');
  const stateFile = publicationRecord(input.projectRoot, original.requestFile);
  const lockPath = stateFile + '.lock';
  const lock = tryAcquireLock(lockPath, { run_id: 'publication-' + sha(input.requestFile).slice(0, 16) });
  if (!lock) throw new Error('本单已有出版持有者，沿原请求续办实际交回。');
  try {
    const state = readPublicationState(stateFile);
    if (publicationNoObligation(original, state)) {
      if (state.feedback && !state.feedback.closed) { state.feedback.closed = true; saveState(stateFile, state); }
      return;
    }
    storePublicationResponse(input, state, response, stateFile, options);
  }
  finally { releaseLock(lockPath, lock.ownerId); }
}

type Original = NonNullable<ReturnType<typeof readOriginal>>;

function publicationSourceWaiting(input: DesignPublicationRequest, original: Original, gap: string): DesignPublicationResult {
  const external = !!original.prepared.publicationMaterialGap;
  const prepareSource = external && !original.prepared.originRequest;
  const unlock = prepareSource ? '沿原请求重新取材，恢复已受理出版原件后继续 Story。'
    : external ? '沿原 Goal 续办，由原请求协调器重新取材后继续 Story。'
      : '在原请求恢复确切出版原件后续办本单。';
  return { ...waiting(input, gap, unlock), next_command: nextCommand(input, prepareSource) };
}

function publicationOutputDeclarations(input: DesignPublicationRequest, original: Original, state: PublicationState) {
  const candidates = ruleCandidates(input, original.prepared);
  const provider = state.decision?.rule?.plugin ?? (candidates.length === 1 ? candidates[0].ability : undefined);
  const knowledge = selectBindings(input, 'local', original.source, provider, original.prepared).knowledge;
  if (!knowledge?.document) return undefined;
  try { return storyDeclaredOutputs(input.projectRoot, publicationOutputRoot(input, original, state), knowledge); }
  catch { return undefined; /* The actual story write-scope resolution remains responsible for invalid declarations. */ }
}

function isDeclaredPublicationOutput(root: string, outputs: ReturnType<typeof publicationOutputDeclarations>, file: string): boolean {
  return !!outputs && [{ path: outputs.document, match: 'exact' }, ...outputs.declarations].some(declaration =>
    declaration.match === 'directory' ? isInsideProjectRoot(path.resolve(root, declaration.path), path.resolve(root, file))
      : path.relative(path.resolve(root, declaration.path), path.resolve(root, file)) === '');
}

/** An actual Story output cannot acquire an independent engineering source role
 * merely because its filename is mentioned or a neighboring image is created.
 * Explicit engineering source files and the user's reference instructions win. */
export function engineeringPublicationOutputExclusion(input: Pick<DesignPublicationRequest, 'projectRoot' | 'frameworkRoot' | 'blueprintId'>, prepared: PreparedDesignRequest | undefined,
  userText: string, engineeringRefs: readonly string[]): (file: string) => boolean {
  if (!prepared?.intake || prepared.originGap) return () => false;
  let outputs: ReturnType<typeof publicationOutputDeclarations>;
  let recorded: string[];
  try {
    const state = readPublicationState(publicationRecord(input.projectRoot, prepared.requestFile));
    const selected = designPublicationSummary(prepared, state.decision);
    if (selected?.mode !== 'local' && selected?.mode !== 'archive') return () => false;
    const original: Original = { requestFile: prepared.requestFile, prepared, source: prepared.externalSource, intent: prepared.intake.design_intent };
    outputs = publicationOutputDeclarations({ ...input, requestFile: prepared.requestFile }, original, state);
    recorded = state.draft ? [state.draft.document.path, ...state.draft.resources.map(resource => resource.path)] : [];
  } catch {
    // An unavailable publication record is not authority to remove engineering sources.
    return () => false;
  }
  if (!outputs && !recorded.length) return () => false;
  const root = input.projectRoot;
  const explicit = [...engineeringRefs.map(ref => ref.split('#', 1)[0]),
    ...[...namedRequestPaths(root, userText, { preserveInputPath: true })]
      .filter(([, value]) => value.role !== 'excluded' && value.explicitReference).map(([ref]) => ref)]
    .map(ref => {
      const requested = path.resolve(root, ref);
      try { return realProjectPath(root, relative(root, requested), '工程用户原件'); }
      catch { return requested; }
    });
  return file => {
    const actual = path.resolve(root, file);
    if (explicit.some(ref => path.relative(ref, actual) === '')) return false;
    return isDeclaredPublicationOutput(root, outputs, file)
      || recorded.some(ref => path.relative(path.resolve(root, ref), actual) === '');
  };
}

function publicationReferenceInputs(input: DesignPublicationRequest, original: Original, state: PublicationState) {
  const root = input.projectRoot;
  const prepared = original.prepared;
  const retained = state.reference_images ?? [];
  const candidates = prepared.publicationReferenceCandidates ?? [];
  const outputs = candidates.some(candidate => !candidate.explicitReference) ? publicationOutputDeclarations(input, original, state) : undefined;
  const paths = new Map(candidates.filter(candidate =>
    candidate.explicitReference || retained.some(source => source.path === candidate.path) || !isDeclaredPublicationOutput(root, outputs, candidate.path))
    .map(candidate => [candidate.path, candidate.required]));
  const actualNamed = namedRequestPaths(root, originalUsers(prepared).map(user => user.text).join('\n'), { preserveInputPath: true });
  for (const source of retained) {
    const named = actualNamed.get(source.path);
    if (named?.role === 'excluded') continue; // A real user has withdrawn that source.
    paths.set(source.path, true);
  }
  const identities: PublicationOriginalIdentity[] = [];
  const remembered: PublicationOriginalIdentity[] = [];
  const gaps: string[] = [];
  const notices: string[] = [];
  if (prepared.publicationMaterialGap) gaps.push(prepared.publicationMaterialGap);
  for (const [file, required] of paths) {
    try {
      // A former source cannot be silently treated as a read input after a
      // current explicit writing restriction or target has changed its role.
      const candidate = candidates.find(candidate => candidate.path === file);
      if (!candidate) {
        throw new Error(`已受理参考图目前不能作为本单出版依据：${file}`);
      }
      const identity = publicationOriginalIdentity(root, file);
      identities.push(identity);
      remembered.push(identity);
      if (!isRequirementReferenceImage(file)) {
        notices.push(`已绑定参考原件 ${file}。如需核其实际图面，须使用获准的可靠查看方式；无法观察时报告实际缺证。`);
      }
    } catch (error) {
      const previous = retained.find(source => source.path === file);
      if (previous) remembered.push(previous);
      (required ? gaps : notices).push((error as Error).message);
    }
  }
  return { identities, remembered, gap: gaps.join('；') || undefined, notices };
}

function retainPublicationReferences(input: DesignPublicationRequest, original: Original, state: PublicationState): boolean {
  const { remembered } = publicationReferenceInputs(input, original, state);
  if (equal(state.reference_images ?? [], remembered)) return false;
  state.reference_images = remembered;
  return true;
}

function preparePublicationOriginal(input: DesignPublicationRequest, original: Original): Original {
  if (original.prepared.publicationSourceRefs?.some(file => !fs.existsSync(realProjectPath(input.projectRoot, file, '本单业务原件')))) {
    prepareDesignRequest({ ...input, sessionRef: undefined, requestFile: relative(input.projectRoot, original.requestFile),
      userDeadlineAt: input.deadline, readonly: false, publicationSources: true });
    const reread = readOriginal(input);
    if (!reread || reread.prepared.originGap) throw new Error('本单真实补充内容尚未准备。');
    return reread;
  }
  return original;
}

function publicationOutputRoot(input: DesignPublicationRequest, original: Original, state: PublicationState): string {
  const featureDir = path.dirname(path.dirname(componentBlueprintPath(input.projectRoot, input.blueprintId)));
  const requestDir = original.prepared.reportDir;
  const proposed = original.prepared.intake?.policy.selected === 'trivial' && !original.prepared.originRequest ? requestDir : featureDir;
  if (!state.output_root) return proposed;
  const retained = realProjectPath(input.projectRoot, state.output_root, '本单 Story 输出根');
  if (retained !== requestDir && retained !== featureDir) throw new Error('本单 Story 输出根与原请求不一致。');
  return retained;
}

function designBasis(input: DesignPublicationRequest, original: Original, writeReview = true) {
  const { projectRoot, blueprintId } = input;
  const loaded = loadCanonicalBlueprint(projectRoot, blueprintId);
  const context = { projectRoot, canonicalPath: loaded.canonicalPath, requestIntake: original.prepared.intake,
    requestSourceItems: original.prepared.currentScopeItems, requestExternalSource: Boolean(original.source) };
  if (!original.prepared.intake || original.prepared.originGap) throw new Error('本单真实用户或原始需求尚未核实。');
  const compact = isSmallBlueprintRequest(context);
  const errors = validateComponentBlueprint(loaded.blueprint, context)
    .filter(issue => issue.severity === 'BLOCKER');
  if (errors.length) throw new Error(`当前设计尚未通过：${errors.map(issue => issue.id).join('、')}`);
  const revision = Number(loaded.blueprint.revision);
  const design: Design = { kind: compact ? 'compact' : 'full', revision, sha256: loaded.artifactSha256 };
  let acceptanceIds: string[] | undefined;
  if (compact) {
    const binding = asRecord(readObject(original.requestFile).blueprint);
    const resolved = resolveComponentBlueprintRef(projectRoot, binding?.ref, loaded, context);
    const criteria = asRecord(selectBlueprintRequestContent(loaded.blueprint).acceptance)?.criteria;
    const chosen = binding?.acceptance_ids;
    if (resolved.ref.target.kind !== 'blueprint' || resolved.ref.target.id !== blueprintId || !Array.isArray(chosen) || !chosen.length
      || new Set(chosen).size !== chosen.length || !chosen.every(id => typeof id === 'string' && Array.isArray(criteria)
        && criteria.some(item => asRecord(item)?.id === id))) throw new Error('原请求尚未正式绑定当前短蓝图及适用验收条目。');
    acceptanceIds = chosen;
  } else {
    const summary = asRecord(loaded.blueprint.review_summary);
    if (asRecord(summary?.admission)?.status !== 'pass') {
      throw new Error('当前设计尚未准入。');
    }
    if (!context.requestSourceItems.length || context.requestSourceItems.some(item => !currentScopeItems(loaded.blueprint).some(entry =>
      entry.item_id === item.item_id && entry.source_ref === item.source_ref && entry.source_sha256 === item.source_sha256))) {
      throw new Error('当前完整设计未绑定本单原件。');
    }
  }
  const review = blueprintReviewPath(projectRoot, blueprintId);
  if (writeReview) {
    const rebuilt = materializeBlueprintReview(projectRoot, blueprintId, {}, { requireTrustedSources: true });
    if (rebuilt.status === 'failed') throw new Error('同版评审正文尚不可核实。');
  }
  const reviewBytes = fileData(review);
  if (validateBlueprintReviewPublication(reviewBytes.toString('utf8'), projectRoot, blueprintId).length) {
    throw new Error('评审正文与当前蓝图或有效 CU 不一致。');
  }
  design.review_sha256 = sha(reviewBytes);
  return { design, review, acceptanceIds, componentId: String(loaded.blueprint.component_id), blueprintPath: loaded.canonicalPath };
}

function publicationBasis(input: DesignPublicationRequest, original: Original, writeReview = true,
  references = publicationReferenceInputs(input, original, readPublicationState(publicationRecord(input.projectRoot, original.requestFile)))) {
  const root = input.projectRoot;
  const prepared = original.prepared;
  const requestFile = relative(root, original.requestFile);
  if (references.gap) throw new Error(references.gap);
  const originalPaths = [...new Set([...prepared.sourceRefs.map(ref => ref.split('#', 1)[0]),
    ...prepared.publicationSourceRefs ?? [], ...original.source?.material_sources ?? [],
    ...references.identities.map(item => item.path), ...prepared.publicationMaterialSources ?? [],
    ...(original.source?.materialization ? [original.source.materialization] : [])])];
  const targets = prepared.intake?.targets ?? [];
  const selected = prepared.intake?.policy.selected;
  if (selected === 'trivial' && prepared.intake?.design_intent?.design_only) throw new Error('原请求固定为特别简单，同时明确需要正式设计；须沿原请求澄清。');
  const formal = selected === 'trivial' ? undefined : designBasis(input, original, writeReview);
  const kind = formal?.design.kind ?? 'trivial';
  const sources = [...new Set([requestFile, ...originalPaths, ...(formal ? [relative(root, formal.blueprintPath), relative(root, formal.review)] : [])])];
  const hashInput = (file: string): [string, string | null] => {
    const actual = realProjectPath(root, file, 'Story 输入');
    return [file, fs.existsSync(actual) && fs.statSync(actual).isFile() ? sha(fileData(actual)) : null];
  };
  const content = originalPaths.map(file => {
    const item = hashInput(file);
    if (!item[1]) throw new Error(`本单业务原件不可读：${file}`);
    return item;
  });
  const facts = kind === 'trivial' ? { targets: targets.map(hashInput) } : undefined;
  const design = formal && { revision: formal.design.revision, sha256: formal.design.sha256.replace(/^sha256:/, ''), review_sha256: formal.design.review_sha256 };
  const basis: PublicationBasis = { kind, sha256: sha(stableStringify({ content, design, acceptance: formal?.acceptanceIds, facts })),
    ...(design ? { design } : {}), ...(formal?.acceptanceIds ? { acceptance_ids: formal.acceptanceIds } : {}) };
  const actualSources = [...new Set([...sources, ...(kind === 'trivial' ? targets : [])])];
  const knownHashes = new Map([...content, ...facts?.targets ?? []]);
  const sourceIdentities = actualSources.flatMap(file => {
    const hash = knownHashes.has(file) ? knownHashes.get(file) : hashInput(file)[1];
    return hash ? [{ path: file, sha256: hash }] : [];
  });
  return { basis, sources: actualSources, sourceIdentities, targets, acceptanceIds: formal?.acceptanceIds, sourceNotices: references.notices };
}

function saveState(file: string, state: PublicationState) {
  const temporary = file + '.' + process.pid + '.tmp';
  try {
    fs.writeFileSync(temporary, JSON.stringify(state, null, 2) + '\n', { flag: 'wx' });
    fs.renameSync(temporary, file);
  } finally { fs.rmSync(temporary, { force: true }); }
}

function readReceipt(root: string, pending: NonNullable<PublicationState['pending']>) {
  try {
    const file = realProjectPath(root, pending.receipt, '本单回传回执');
    if (relative(root, file) !== pending.receipt) return undefined;
    const { readback, payload, operation_id, expected_document_sha256 } = readObject(file);
    const version = remoteVersion(readback);
    const actual = asRecord(readback);
    const docSha = asRecord(actual?.document)?.sha256;
    const attachments = actual?.attachments;
    if (!version || !isHash(docSha) || expected_document_sha256 !== docSha
      || !pending.payload.attachments.length && !pending.requires_reference_evidence && docSha !== pending.payload.document.sha256
      || operation_id !== sha(stableStringify(pending.payload)) || !equal(payload, pending.payload)
      || !Array.isArray(attachments)) return undefined;
    const entries = attachments.map(entry => asRecord(entry));
    if (entries.some(entry => !entry || typeof entry.remote_name !== 'string' || !entry.remote_name.trim() || !isHash(entry.sha256))
      || new Set(entries.map(entry => entry!.remote_name)).size !== entries.length) return undefined;
    const normalized = entries.map(entry => ({ remote_name: entry!.remote_name as string, sha256: entry!.sha256 as string }))
      .sort((a, b) => a.remote_name < b.remote_name ? -1 : a.remote_name > b.remote_name ? 1 : 0);
    if (version.sha256 !== sha(stableStringify([docSha, normalized])) || pending.payload.attachments.some(attachment =>
      !normalized.some(item => item.remote_name === attachment.remote_name && item.sha256 === attachment.sha256))) return undefined;
    if ((pending.requires_reference_evidence || docSha !== pending.payload.document.sha256)
      && (typeof actual?.reference_evidence !== 'string' || !actual.reference_evidence.trim())) return undefined;
    return version;
  } catch { return undefined; }
}

function archiveBindingIdentity(action: ExtensionBinding): string {
  const version = asRecord(YAML.parse(fs.readFileSync(path.join(action.rootDir, 'manifest.yaml'), 'utf8')))?.version;
  return sha(stableStringify({ plugin: action.ability, binding: action.id, ref: action.ref, version, script_sha256: sha(fileData(action.absPath!)) }));
}

function matchesArchiveTarget(record: NonNullable<PublicationState['pending']>, input: DesignPublicationRequest, source?: ExternalDesignSource): boolean {
  return !!source && record.plugin === source.plugin_id && record.payload.locator === source.locator
    && record.payload.subject_id === input.blueprintId
    && record.payload.request_file === relative(input.projectRoot, path.resolve(input.projectRoot, input.requestFile));
}

function sameRemoteContent(payload: ArchivePayload, draft: StoryDraft): boolean {
  const remote = (items: ArchivePayload['attachments']) => items.map(({ remote_name, sha256 }) => ({ remote_name, sha256 }));
  return payload.document.sha256 === draft.document.sha256 && equal(remote(payload.attachments), remote(storyArchiveAttachments(draft)));
}

function overwriteConfirmation(locator: string, version: RemoteVersion): string {
  return `${locator} 确认归档覆盖远端版本 ${JSON.stringify(version.revision)} SHA-256 ${version.sha256}。`;
}

function revisedBaseline(intent: Original['intent'], baseline: RemoteVersion, consumed?: string): { version: RemoteVersion; correction?: string } {
  const grant = intent?.archive_evidence ?? intent?.evidence;
  if (intent?.archive_override && grant?.user_id !== consumed) {
    return { version: intent.archive_override, correction: grant?.user_id };
  }
  return { version: baseline };
}

function publicationToolGrant(input: DesignPublicationRequest, knowledge: ExtensionBinding, scope: StoryWriteScope): StoryToolGrant | undefined {
  const bindings = resolveDesignExtensionBindings(input.projectRoot, STORY_LOCAL_TOOL_TIMING, knowledge.ability, input.frameworkRoot)
    .filter(binding => binding.enabled && binding.kind === 'action' && binding.resource === 'hook_script' && binding.absPath)
    .map(binding => ({ id: binding.id, ref: binding.ref, sha256: sha(fileData(binding.absPath!)) }));
  if (!bindings.length) return undefined;
  return { plugin_id: knowledge.ability, request_file: relative(input.projectRoot, path.resolve(input.projectRoot, input.requestFile)),
    output_root: scope.outputRoot, document: scope.document, read_paths: scope.sources, bindings };
}

function publicationPathRestrictions(root: string, outputRoot: string, original: Original) {
  const paths = requestWritePaths(root, originalUsers(original.prepared));
  return { excluded: [...paths].filter(([, role]) => role === 'excluded').map(([file]) => file),
    only: [...paths].filter(([file, role]) => role === 'only' && isInsideProjectRoot(outputRoot, path.resolve(root, file))).map(([file]) => file) };
}

function publicationResponsePaths(root: string, outputRoot: string, knowledge: ExtensionBinding, feedback: StoryPublicationFeedback | undefined,
  response: PublicationResponse | undefined): string[] {
  const paths = response?.evidence_refs.map(ref => ref.split('#', 1)[0]) ?? [];
  if ((feedback?.response_role ?? feedback?.role) !== 'verifier' || !paths.length) return paths;
  // A reader's evidence may point to a current Story output (for example the restored view or a Mermaid block).
  // It remains the author's already-declared product, not a new external source overlapping the write scope.
  const outputs = storyDeclaredOutputs(root, outputRoot, knowledge);
  return paths.filter(file => !isDeclaredPublicationOutput(root, outputs, file));
}

function currentStoryDraft(scope: StoryWriteScope, basis: string, draft?: StoryDraft): boolean {
  if (!draft || draft.basis !== basis || draft.document.path !== scope.document) return false;
  try {
    const actual = collectStoryDraft(scope, basis, { document: draft.document.path, resources: draft.resources.map(resource => resource.path),
      editor_sources: draft.editor_sources }, draft.author_invocation);
    // Viewing-only production files may be missing even when the actual formal稿 is unchanged. The reader must obtain the evidence or report the gap.
    return equal({ ...actual, view_paths: draft.view_paths }, draft);
  } catch { return false; }
}

function feedbackResult(input: DesignPublicationRequest, feedback: PublicationFeedback, status: 'needs_owner' | 'waiting', reason?: string): DesignPublicationResult {
  return { status, reason: reason ?? (status === 'needs_owner' ? '本单实际问题需原请求责任方处理。' : '本单尚缺当前整稿必要证据。'),
    unlock_condition: status === 'needs_owner' ? '原责任方核实问题并在原请求交回实际说明和可核原件；直接入口可用 --publication-response 提交 feedback_invoke_id、explanation、evidence_refs。'
      : '补足实际所需证据或核实处理结果后继续当前整稿审读。直接入口可用 --publication-response 补交有据说明。',
    next_command: nextCommand(input), request_file: relative(input.projectRoot, path.resolve(input.projectRoot, input.requestFile)),
    feedback_invoke_id: feedback.feedback_invoke_id, findings: feedback.findings, ...(status === 'waiting' ? { wait_kind: 'external' as const } : {}) };
}

function feedbackMaterial(root: string, feedback?: PublicationFeedback): string[] {
  if (!feedback) return [];
  const response = currentPublicationResponse(root, feedback);
  return [...(!feedback.closed ? [`当前实际交回问题（invocation ${feedback.feedback_invoke_id}，来源 ${feedback.role}）：\n${JSON.stringify(feedback.findings)}`] : []),
    ...(response ? [`原请求责任方已核查的说明和实际事实原件：\n${JSON.stringify(response)}`] : [])];
}

function outstandingReviewMaterial(state: PublicationState): string[] {
  const previous = state.review;
  if (!previous || previous.verdict.status === 'ready' || state.feedback?.feedback_invoke_id === previous.invoke_id) return [];
  return [`此前独立审读未关闭的实际问题（invocation ${previous.invoke_id}）：\n${JSON.stringify(previous.verdict.findings)}`];
}

function correctionMaterial(state: PublicationState): string[] {
  return state.correction ? [`本单当前实际机器差距（来源 ${state.correction.source}，作者调用 ${state.correction.author.invoke_id}）：\n${JSON.stringify(state.correction.findings)}`] : [];
}

function correctionWaiting(input: DesignPublicationRequest, correction: StoryCorrection): DesignPublicationResult {
  return { ...waiting(input, correction.paused ? 'no_progress_guard: 原作者已处理实际差距但仍无改善。' : correction.findings.map(finding => finding.problem).join('；'),
    '在本单获准写域内修正稿件或提供新增的可核事实后沿原请求继续。'), findings: correction.findings,
    feedback_invoke_id: correction.author.invoke_id, request_file: relative(input.projectRoot, path.resolve(input.projectRoot, input.requestFile)) };
}

function validationEvidenceWaiting(input: DesignPublicationRequest, findings: PublicationFinding[]): DesignPublicationResult {
  return { ...waiting(input, '本单专业校验尚缺必要证据。', '补足实际校验原件后继续。'), findings };
}

function receiptCorrectionScope(basis: string, scope: StoryWriteScope, ready: StoryReadyReply, snapshot: PhaseInvocationSnapshot, response: unknown): string {
  const declaredFiles = (file: string) => file === scope.document || scope.declarations.some(item => item.delivery !== 'production'
    && (item.match === 'directory' ? file.startsWith(item.path + '/') : file === item.path));
  const disclosed = new Set([...(ready.resources ?? []), ...(ready.view_paths ?? []), ...ready.editor_sources?.map(item => item.source.split('#', 1)[0]) ?? []]);
  return sha(stableStringify({ basis, ready, artifacts: snapshot.entries.filter(entry => declaredFiles(entry.path) || disclosed.has(entry.path)), response }));
}

function receiptCorrectionReply(scope: StoryWriteScope, ready: StoryReadyReply, scratch?: string): StoryReadyReply {
  const normalized = (file: string) => path.posix.normalize(file.replace(/\\/g, '/'));
  const paths = (files: string[] | undefined) => [...new Set((files ?? []).map(normalized))].sort();
  const editor_sources = (ready.editor_sources ?? []).map(item => {
    const [file, ...fragment] = item.source.split('#');
    return { resource: normalized(item.resource), source: [normalized(file), ...fragment].join('#') };
  });
  editor_sources.sort((a, b) => a.resource.localeCompare(b.resource) || a.source.localeCompare(b.source));
  return { document: normalized(ready.document ?? scope.document), resources: paths(ready.resources), editor_sources,
    view_paths: paths(ready.view_paths).filter(file => !scratch || !file.startsWith(scratch + '/')) };
}

function sameCorrection(previous: StoryCorrection | undefined, next: StoryCorrection, sameIssues = false): boolean {
  const findings = (items: PublicationFinding[]) => items.map(stableStringify).sort();
  return previous?.source === next.source && previous.scope_sha256 === next.scope_sha256 && (sameIssues || equal(findings(previous.findings), findings(next.findings)));
}

function publicationFeedback(role: PublicationFeedback['role'], target: PublicationFeedback['target'], scope_sha256: string,
  findings: PublicationFinding[], evidence: NonNullable<ReturnType<typeof publicationInvocationEvidence>>): StoryPublicationFeedback {
  const { invoke_id, ...reference } = evidence;
  return { feedback_invoke_id: invoke_id, role, target, scope_sha256, findings, ...reference };
}

function retainPublicationResponse(root: string, feedback: StoryPublicationFeedback, previous?: StoryPublicationFeedback): void {
  if (!previous?.response || !currentPublicationResponse(root, previous)) return;
  feedback.response = previous.response;
  feedback.response_evidence = previous.response_evidence;
  feedback.response_role = previous.response_role ?? previous.role;
}

function distinctPublicationFindings(findings: PublicationFinding[]): PublicationFinding[] {
  return [...new Map(findings.map(finding => [stableStringify(finding), finding])).values()];
}

function partialPublicationScope(basis: string, guard: PublicationInvocationGuard, outcome: PublicationInvocationOutcome): string {
  return sha(stableStringify({ basis, artifacts: outcome.postSnapshot?.entries.filter(entry =>
    workUnitWriteDisposition(guard.resolution, entry.path, guard.options) === 'allowed') }));
}

function reviewKnowledge(input: DesignPublicationRequest, plugin: string): ExtensionBinding | undefined {
  const selected = resolveDesignExtensionBindings(input.projectRoot, STORY_REVIEW_TIMING, plugin, input.frameworkRoot)
    .filter(binding => binding.enabled && binding.kind === 'knowledge' && binding.absPath);
  return selected.length === 1 ? selected[0] : undefined;
}

function storyReviewScope(root: string, draft: StoryDraft, knowledge: ExtensionBinding, original: Original, state: PublicationState,
  current: ReturnType<typeof publicationBasis>) {
  const draftViews = [...new Set(draft.view_paths)].map(file => {
    try { return publicationOriginalIdentity(root, file); }
    catch { return { path: file, sha256: null }; }
  });
  const response = currentPublicationResponse(root, state.feedback);
  const knowledgePath = relative(root, knowledge.absPath!);
  const originalSources = current.sourceIdentities;
  const sourceIdentities = new Map(originalSources.map(file => [file.path, file]));
  const actualSources = new Set(originalSources.map(file => file.path));
  const formalOutputs = new Set([draft.document.path, ...draft.resources.map(file => file.path), ...draft.editor_sources.map(relation => relation.source.split('#', 1)[0])]);
  const views = new Map(draftViews.map(file => [file.path, file]));
  for (const item of response ? state.feedback?.response_evidence ?? [] : []) {
    const file = item.ref.split('#', 1)[0];
    sourceIdentities.set(file, { path: file, sha256: item.sha256 });
    if ((state.feedback?.response_role ?? state.feedback?.role) !== 'verifier' || actualSources.has(file) || formalOutputs.has(file) || !isRequirementReferenceImage(file)) continue;
    try {
      const view = publicationOriginalIdentity(root, file);
      if (view.sha256 === item.sha256) views.set(file, view);
    } catch { /* A response path alone cannot establish a current usable display. */ }
  }
  const viewIdentities = [...views.values()].sort((a, b) => a.path.localeCompare(b.path));
  const actualViews = viewIdentities.filter((view): view is { path: string; sha256: string } => view.sha256 !== null);
  const ruleRefs = state.decision?.rule?.rule_refs ?? [];
  const projection = storyReviewProjection(root, draft, { userMessages: originalUsers(original.prepared), displayRequired: state.decision?.rule?.display_required,
    ruleRefs, originalSources, sources: [...sourceIdentities.values()], views: actualViews, knowledgePath });
  const scope_sha256 = sha(stableStringify({ basis: draft.basis, document: draft.document, resources: draft.resources, editor_sources: draft.editor_sources,
    views: viewIdentities, projection, knowledge: { plugin: knowledge.ability, binding: knowledge.id, sha256: sha(fileData(knowledge.absPath!)) },
    ...(response ? { explanation: response.explanation, facts: state.feedback?.response_evidence } : {}) }));
  return { scope_sha256, knowledgePath, views: viewIdentities, actualViews, projection, sourcePaths: [...sourceIdentities.keys()] };
}

function currentReviewReady(root: string, review: PublicationReview | undefined, material: ReturnType<typeof storyReviewScope>): boolean {
  return !!review && review.verdict.status === 'ready' && !review.incomplete && review.scope_sha256 === material.scope_sha256
    && publicationEvidenceCurrent(root, review) && !publicationReviewObservationIssues(material.projection, review.verdict, review.access).length;
}

function incompleteReviewWaiting(input: DesignPublicationRequest, review: PublicationReview, feedback?: StoryPublicationFeedback): DesignPublicationResult {
  return { ...waiting(input, '本单独立审读回件缺少当前图示需要的观察说明。', '保留原回件，沿本单原入口补充实际查看证据（可用 --publication-response 及当前 feedback_invoke_id）或明确续办一次，由原独立读者补齐实际图对象、依据和所见。'),
    feedback_invoke_id: review.invoke_id, request_file: relative(input.projectRoot, path.resolve(input.projectRoot, input.requestFile)),
    findings: feedback?.feedback_invoke_id === review.invoke_id && !feedback.closed ? feedback.findings : review.incomplete?.findings };
}

function currentStoryValidation(input: DesignPublicationRequest, original: Original, state: PublicationState, plugin: string,
  readBasis: () => ReturnType<typeof publicationBasis>, draft: StoryDraft) {
  const selected = selectStoryValidation(input.projectRoot, input.frameworkRoot, plugin, state.validation);
  if (!selected) return undefined;
  const current = readBasis();
  const root = input.projectRoot;
  const decision = state.decision;
  const rule = decision?.rule;
  const response = currentPublicationResponse(root, state.feedback);
  const sources = new Map(current.sourceIdentities.map(file => [file.path, file]));
  for (const ref of response?.evidence_refs ?? []) {
    const file = ref.split('#', 1)[0];
    sources.set(file, { path: file, sha256: sha(fileData(realProjectPath(root, file, 'Story 原责任方实际原件'))) });
  }
  const rule_refs = (rule?.rule_refs ?? []).map(ref => ({ path: ref.path,
    sha256: sha(fileData(realProjectPath(root, ref.path.split('#', 1)[0], 'Story 已采用规则'))) }));
  const acceptance: StoryValidationAcceptance = current.basis.kind === 'trivial' ? { kind: 'none', ids: [] }
    : current.acceptanceIds ? { kind: 'bound', ids: current.acceptanceIds } : { kind: 'from_sources', ids: [] };
  const material = storyValidationMaterial(root, selected.binding, { project_root: root, plugin_id: plugin,
    request_file: relative(root, original.requestFile), basis: current.basis, rule_refs, sources: [...sources.values()], acceptance,
    ...(acceptance.kind === 'from_sources' ? { current_scope_items: original.prepared.currentScopeItems } : {}) }, draft,
  { rule: rule && { plugin: rule.plugin, binding: rule.binding, version: rule.version, script_sha256: rule.script_sha256, rule_refs },
    response: response && { explanation: response.explanation, evidence: state.feedback?.response_evidence } });
  return { ...selected, ...material };
}

function currentValidationResult(state: PublicationState, validation: NonNullable<ReturnType<typeof currentStoryValidation>>) {
  return state.validation && equal(state.validation.adopted, validation.adopted)
    && !!state.author && state.author.invoke_id === state.draft?.author_invocation && publicationEvidenceCurrent(validation.input.project_root, state.author)
    && state.validation.result && validation.matchesScope(state.validation.result.scope_sha256) && equal(state.validation.result.implementation, validation.implementation)
    ? state.validation.result : undefined;
}

function validationCurrent(state: PublicationState, validation: ReturnType<typeof currentStoryValidation>): boolean {
  return !validation || currentValidationResult(state, validation)?.validation.status === 'pass';
}

function publicationProtectedInputs(root: string, stateFile: string, state: PublicationState): string[] {
  return [...new Set([relative(root, stateFile), state.pending?.receipt, state.success?.receipt, state.author?.report_ref,
    state.correction?.author.report_ref, state.feedback?.report_ref, state.review?.report_ref].filter((file): file is string => !!file))];
}

function publicationDraftBasis(input: DesignPublicationRequest, original: Original, mode: Mode, decision: PublicationDecision | undefined, scope: StoryWriteScope): string {
  const root = input.projectRoot;
  const basis = publicationBasis(input, original, false).basis;
  const selected = selectBindings(input, mode, original.source, decision?.rule?.plugin, original.prepared).knowledge;
  if (!selected?.absPath || !selected.document) throw new Error('本单当前 Story 写作知识不可核实。');
  const selectedTools = publicationToolGrant(input, selected, scope);
  const rulePaths = decision?.rule?.rule_refs.map(ref => ref.path.split('#', 1)[0]) ?? [];
  return sha(stableStringify({ basis, knowledge: { plugin: selected.ability, binding: selected.id, document: selected.document,
    write_paths: selected.writePaths ?? [], sha256: sha(fileData(selected.absPath)), tools: selectedTools?.bindings ?? [] },
    rule_sources: rulePaths.map(file => [file, sha(fileData(realProjectPath(root, file, 'Story 已采用规则')))]) }));
}

function publicationDecisionCurrent(input: DesignPublicationRequest, original: Original, state: PublicationState,
  candidates = ruleCandidates(input, original.prepared)): boolean {
  if (!state.decision) return !candidates.length;
  const { fingerprints, refHashes } = publicationDecisionInput(input, original, candidates, state);
  return fingerprints(refHashes(state.decision.rule)).includes(state.decision.input_sha256);
}

function publicationReadCandidate(input: DesignPublicationRequest, original: Original, state: PublicationState, stateFile: string,
  mode: Mode, knowledge: ExtensionBinding) {
  const root = input.projectRoot;
  const current = publicationBasis(input, original, false);
  const outputRoot = publicationOutputRoot(input, original, state);
  const rulePaths = state.decision?.rule?.rule_refs.map(ref => ref.path.split('#', 1)[0]) ?? [];
  const response = currentPublicationResponse(root, state.feedback);
  const sources = [...new Set([...current.sources, relative(root, knowledge.absPath!), ...rulePaths,
    ...publicationResponsePaths(root, outputRoot, knowledge, state.feedback, response)])];
  const protectedInputs = publicationProtectedInputs(root, stateFile, state);
  const restrictions = publicationPathRestrictions(root, outputRoot, original);
  const scope = resolveStoryWriteScope(root, outputRoot, knowledge, DESIGN_PUBLICATION_AUTHOR, sources, restrictions.excluded, restrictions.only, protectedInputs);
  const basis = publicationDraftBasis(input, original, mode, state.decision, scope);
  return { current, scope, basis };
}

export function readPublicationCompletion(input: DesignPublicationRequest, details?: { reason?: string }): { required: boolean; complete: boolean; result?: DesignPublicationResult } {
  const optional = { required: false, complete: true };
  let rolePending: DesignPublicationResult | undefined;
  const pending = (result?: DesignPublicationResult, reason = '本单当前交付条件尚未核实。') => {
    if (details) details.reason = reason;
    return { required: true, complete: false, result: result ?? rolePending };
  };
  let state: PublicationState = {};
  try {
    const root = input.projectRoot;
    const file = realProjectPath(root, input.requestFile, '原设计请求');
    if (!fs.existsSync(file)) return optional;
    const stateFile = publicationRecord(root, file);
    state = readPublicationState(stateFile);
    const original = readOriginal(input);
    if (!original || original.prepared.originGap) return state.decision?.mode && state.decision.mode !== 'none' ? pending(undefined, '本单原请求或业务依据尚不可核实。') : optional;
    if (!original.prepared.intake || original.prepared.intake.control.exempt || original.intent?.source_only) return optional;
    const selected = designPublicationSummary(original.prepared, state.decision);
    if (!selected) return optional;
    const mode = selected.mode;
    if (selected.reason) return pending(waiting(input, selected.reason, selected.unlock_condition ?? '核本单出版决定。'), '本单出版决定尚待核实。');
    if (mode !== 'none') {
      const gap = publicationReferenceInputs(input, original, state).gap;
      if (gap) return pending(publicationSourceWaiting(input, original, gap), '本单已受理业务或参考原件尚不可核实。');
    }
    if (mode !== 'none' && state.feedback && !state.feedback.closed) {
      const response = currentPublicationResponse(root, state.feedback);
      const repeatedOwnerProblem = state.feedback.target === 'owner' && response && response.feedback_invoke_id !== state.feedback.feedback_invoke_id;
      const result = feedbackResult(input, state.feedback, state.feedback.target === 'owner' && !response ? 'needs_owner' : 'waiting',
        repeatedOwnerProblem ? 'no_progress_guard: 当前仍是已查证但未解决的同一问题，需要新增实际事实。' : undefined);
      if (state.correction) {
        const correction = correctionWaiting(input, state.correction);
        const current = result.status === 'needs_owner' ? result : correction;
        return pending({ ...current, findings: [...state.feedback.findings, ...state.correction.findings] }, '本单尚有未关闭的反馈及修正事项。');
      }
      const lastValidation = state.validation?.result?.validation;
      if (result.status === 'needs_owner' || !state.review?.incomplete && (lastValidation?.status !== 'findings'
        || lastValidation.findings.some(finding => finding.kind === 'counterexample'))) return pending(result, '本单尚有未关闭的反馈事项。');
      // A role's earlier actual findings remain open. If this same candidate also has a
      // current professional evidence gap, show both rather than reassigning either one.
      rolePending = result;
    }
    if (mode !== 'none' && state.correction) return pending(correctionWaiting(input, state.correction), '本单当前稿件尚有待修正差距。');
    if (mode !== 'none' && !state.draft) return pending(undefined, '本单尚无正式收件的 Story 稿件。');
    if (!publicationDecisionCurrent(input, original, state)) return pending(undefined, '本单出版决定与当前依据不一致或尚未核定。');
    if (mode === 'none') return optional;
    if (state.feedback?.response && !currentPublicationResponse(root, state.feedback)) return pending(undefined, '本单有效答复原件尚不可核实。');
    const choice = selectBindings(input, mode, original.source, state.decision?.rule?.plugin, original.prepared);
    if (!choice.ready || !choice.knowledge?.absPath || !choice.knowledge.document) return pending(undefined, '本单已采用的成文或归档绑定不可核实。');
    const { current, scope, basis } = publicationReadCandidate(input, original, state, stateFile, mode, choice.knowledge);
    if (!state.draft || !currentStoryDraft(scope, basis, state.draft)) return pending(undefined, '当前正文或正式成果与原收件版本不一致。');
    try {
      const validation = currentStoryValidation(input, original, state, choice.knowledge.ability, () => current, state.draft);
      if (!validationCurrent(state, validation)) {
        const checked = validation && currentValidationResult(state, validation)?.validation;
        if (checked?.status === 'findings' && checked.findings.every(finding => finding.kind === 'missing_evidence')) {
          const gap = validationEvidenceWaiting(input, checked.findings);
          return pending(rolePending ? { ...gap, feedback_invoke_id: rolePending.feedback_invoke_id,
            findings: [...rolePending.findings ?? [], ...checked.findings] } : gap, '本单正式专业校验尚缺必要证据。');
        }
        return pending(undefined, '当前稿件缺少适用的正式专业校验通过结果。');
      }
    } catch (error) {
      return pending(rolePending ?? waiting(input, (error as Error).message, '恢复本单已采用的正式校验及实际输入后继续。'), '本单已采用的正式专业校验或输入不可核实。');
    }
    if (selected.review_required) {
      const knowledge = reviewKnowledge(input, choice.knowledge.ability);
      if (!knowledge) return pending(undefined, '本单已采用的独审知识不可核实。');
      const material = storyReviewScope(root, state.draft, knowledge, original, state, current);
      if (state.review?.incomplete && state.review.scope_sha256 === material.scope_sha256 && publicationEvidenceCurrent(root, state.review)) {
        const incomplete = incompleteReviewWaiting(input, state.review, state.feedback);
        return pending(rolePending && rolePending.feedback_invoke_id !== incomplete.feedback_invoke_id
          ? { ...incomplete, findings: distinctPublicationFindings([...rolePending.findings ?? [], ...incomplete.findings ?? []]) } : incomplete, '当前独审回件尚未补齐。');
      }
      if (!currentReviewReady(root, state.review, material)) return pending(undefined, '当前稿件缺少适用的独审通过结论。');
    }
    if (rolePending) return pending(undefined, '本单尚有未关闭的反馈事项。');
    if (mode === 'local') return { required: true, complete: true, result: { status: 'local', document: scope.document } };
    if (!choice.action || !state.success || state.pending || original.intent?.publication !== 'archive'
      || !matchesArchiveTarget(state.success, input, original.source) || state.success.archive_binding !== archiveBindingIdentity(choice.action)
      || !sameRemoteContent(state.success.payload, state.draft) || !readReceipt(root, state.success)
      || original.intent.archive_override && (original.intent.archive_evidence ?? original.intent.evidence).user_id !== state.applied_correction) return pending(undefined,
        state.pending ? '本单已有归档动作尚待核对本地回执。' : '本单当前已授权归档缺少适用的本地回执或确认。');
    return { required: true, complete: true, result: { status: 'archived', document: scope.document, receipt: state.success.receipt } };
  } catch { return state.decision && state.decision.mode !== 'none' ? pending(undefined, '本单当前原件或已采用的交付依据不可核实。') : optional; }
}

export interface PublicationStatus {
  required: boolean;
  complete: boolean;
  reason?: string;
  review: { required: boolean; verdict: PublicationVerdict['status'] | null; current: boolean; reason?: string };
}

function statusPublicationState(file: string): PublicationState {
  const state = readPublicationState(file);
  const decision = state.decision;
  const review = state.review;
  if (decision !== undefined && (!asRecord(decision) || !['none', 'local', 'archive'].includes(decision.mode)
    || !isHash(decision.input_sha256) || typeof decision.review_required !== 'boolean'
    || decision.rule !== null && (!asRecord(decision.rule) || typeof decision.rule.required !== 'boolean'
      || typeof decision.rule.review_required !== 'boolean' || !Array.isArray(decision.rule.rule_refs)))) {
    throw new Error('本单出版决定记录格式无效。');
  }
  if (review !== undefined && (!asRecord(review) || !isHash(review.scope_sha256) || typeof review.invoke_id !== 'string'
    || !asRecord(review.verdict) || !['ready', 'needs_owner', 'waiting'].includes(review.verdict.status) || !Array.isArray(review.verdict.findings))) {
    throw new Error('本单独审记录格式无效。');
  }
  return state;
}

/** Determine the already accepted obligations without running a new rule or interpreting a new user message. */
function acceptedPublicationObligation(input: DesignPublicationRequest, original: Original, state: PublicationState) {
  const intake = original.prepared.intake;
  const retained = state.decision;
  if (!intake) {
    if (retained && retained.mode !== 'none') return { mode: retained.mode, reviewRequired: retained.review_required, decided: false };
    throw new Error('本单已受理的原生用户依据不可核实，无法确定成文及独审义务。');
  }
  if (intake.control.exempt || original.intent?.source_only) return { mode: 'none' as const, reviewRequired: false, decided: true };
  const intent = original.intent;
  const explicitMode: Mode = intent?.publication === 'local' || intent?.publication === 'archive' ? intent.publication : 'none';
  const explicitReview = explicitMode !== 'none' && intent?.review_required === true;
  let candidates: ExtensionBinding[] | undefined;
  let decided = false;
  try {
    candidates = ruleCandidates(input, original.prepared);
    decided = publicationDecisionCurrent(input, original, state, candidates) && !retained?.reason && !original.prepared.originGap;
  } catch { /* An unavailable rule or source is not a new decision. */ }
  if (decided) {
    const selected = designPublicationSummary(original.prepared, retained)!;
    return { mode: selected.mode, reviewRequired: selected.mode !== 'none' && selected.review_required, decided };
  }
  // Without an applicable project rule the actual accepted intent itself establishes the obligations.
  if (candidates?.length === 0 && !retained?.rule?.required && !(retained?.rule?.review_required && explicitMode !== 'none')) {
    return { mode: explicitMode, reviewRequired: explicitReview, decided: false };
  }
  // A previously adopted, definite obligation remains visible while its dependencies are pending.
  if (retained?.rule && retained.mode !== 'none') {
    return { mode: retained.mode, reviewRequired: retained.review_required || explicitReview, decided: false };
  }
  if (explicitMode !== 'none' && explicitReview) return { mode: explicitMode, reviewRequired: true, decided: false };
  throw new Error('本单出版规则尚未取得有效决定，无法确定成文及独审义务。');
}

function publicationResponseGapReason(root: string, feedback?: StoryPublicationFeedback): string {
  const generic = '本单有效答复原件缺失或已变化。';
  const response = feedback?.response;
  if (!response || typeof response.feedback_invoke_id !== 'string' || !response.feedback_invoke_id.trim()
    || typeof response.explanation !== 'string' || !response.explanation.trim() || !Array.isArray(response.evidence_refs)
    || !Array.isArray(feedback?.response_evidence)) return generic;
  const changed = new Set<string>();
  for (const item of feedback.response_evidence) {
    if (typeof item?.ref !== 'string' || !isHash(item.sha256) || !response.evidence_refs.includes(item.ref)) continue;
    const file = item.ref.split('#', 1)[0];
    if (/[\x00-\x1f\x7f]/.test(file)) continue;
    try { realProjectPath(root, file, '本单答复原件'); } catch { continue; }
    const safePath = relative(root, path.resolve(root, file));
    try {
      const [actual] = publicationResponseEvidence(root, { ...response, evidence_refs: [item.ref] });
      if (actual.sha256 === item.sha256) continue;
    } catch { /* A signed local evidence reference is no longer readable. */ }
    changed.add(safePath);
  }
  return changed.size ? `本单有效答复原件缺失或已变化：${[...changed].join('、')}。` : generic;
}

/** Read the current independent conclusion separately from the ordinary delivery result. */
export function readPublicationStatus(input: DesignPublicationRequest): PublicationStatus {
  let root: string;
  let file: string;
  let stateFile: string;
  let state: PublicationState;
  try {
    root = fs.realpathSync(input.projectRoot);
    file = realProjectPath(root, input.requestFile, '原设计请求');
    const carrier = readObject(file);
    const intake = asRecord(carrier.intake_context);
    if (carrier.phase !== 'component-design' || carrier.schema_version !== '1.0'
      || !carrier.origin_request && (typeof intake?.session_ref !== 'string' || !intake.session_ref.trim())) {
      throw new Error('invalid request');
    }
    stateFile = publicationRecord(root, file);
    state = statusPublicationState(stateFile);
  } catch {
    throw new Error('本单原设计请求或已有出版记录无法识别或读取。');
  }
  const acceptedScope: PublicationReviewReadScope = { omittedRelated: false, sourceGaps: [] };
  let original: Original;
  try {
    const prepared = readOriginal(input, acceptedScope);
    if (!prepared) throw new Error('invalid request');
    original = prepared;
  } catch {
    throw new Error('本单原设计请求主体或已受理的原生用户依据不可核实。');
  }
  const obligation = acceptedPublicationObligation(input, original, state);
  const required = obligation.mode !== 'none';
  const verdict = state.review?.verdict.status ?? null;
  const review: PublicationStatus['review'] = { required: obligation.reviewRequired, verdict, current: false };
  if (!review.required) review.reason = required ? '本单已受理范围无需独审。' : '本单已受理范围无成文义务。';
  else if (original.prepared.originGap || original.prepared.publicationMaterialGap || acceptedScope.sourceGaps.length) {
    review.reason = acceptedScope.sourceGaps[0] ?? '本单已受理的原请求或业务原件尚不可核实。';
  } else if (!obligation.decided) review.reason = '本单已采用的出版决定与当前依据不一致或尚未核实。';
  else if (verdict === null) review.reason = '本单尚无已保存的独审结论。';
  else if (state.review?.incomplete) review.reason = '本单最近的独审通过回件尚未完整补齐。';
  else if (verdict !== 'ready') review.reason = verdict === 'waiting' ? '本单独审尚缺必要证据。' : '本单独审仍有未关闭反例。';
  else if (!publicationEvidenceCurrent(root, state.review!)) review.reason = '上次独审实际交回报告缺失或已变化。';
  else if (state.feedback?.response && !currentPublicationResponse(root, state.feedback)) review.reason = publicationResponseGapReason(root, state.feedback);
  else if (!state.draft) review.reason = '本单当前无正式收件的 Story 稿件。';
  else try {
    const choice = selectBindings(input, obligation.mode, original.source, state.decision?.rule?.plugin, original.prepared);
    if (!choice.knowledge?.absPath || !choice.knowledge.document) review.reason = '本单当前成文知识或正文声明不可核实。';
    else {
      const { scope, basis, current } = publicationReadCandidate(input, original, state, stateFile, obligation.mode, choice.knowledge);
      if (!currentStoryDraft(scope, basis, state.draft)) review.reason = '当前正文或实际正式成果与原收件版本不一致。';
      else {
        const knowledge = reviewKnowledge(input, choice.knowledge.ability);
        if (!knowledge) review.reason = '本单已采用的独审知识不可核实。';
        else {
          const material = storyReviewScope(root, state.draft, knowledge, original, state, current);
          review.current = currentReviewReady(root, state.review, material);
          if (!review.current) review.reason = state.review?.scope_sha256 === material.scope_sha256
            ? '上次独审回件缺少支持当前通过结论的实际观察依据。' : '当前稿件或审读依据与上次通过的范围不一致。';
        }
      }
    }
  } catch { review.reason = '本单当前业务原件、设计或正式稿件依据不可核实。'; }
  if (acceptedScope.omittedRelated) review.reason = [review.reason, '仅核本单已受理范围，后续相关消息未计入。'].filter(Boolean).join(' ');

  // Deliberately use the actual ordinary completion read; the filtered review scope cannot become execution authority.
  const completionDetails: { reason?: string } = {};
  const completion = readPublicationCompletion(input, completionDetails);
  const complete = completion.complete && (!required || completion.required);
  const reason = complete ? undefined : acceptedScope.omittedRelated && review.current
    ? '尚有后续相关消息未受理，按当前正式原请求尚不能确认整体交付完成。'
    : [completionDetails.reason ?? (obligation.decided ? '本单当前交付条件尚未满足。' : '本单出版决定或依据尚待核实。'),
      ...(acceptedScope.omittedRelated ? ['尚有后续相关消息未受理。'] : [])].join(' ');
  return { required, complete, ...(reason ? { reason } : {}), review };
}

function reviewGuard(input: DesignPublicationRequest, scope: StoryWriteScope, draft: StoryDraft,
  material: ReturnType<typeof storyReviewScope>, protectedInputs: string[], runtimeDir?: string, resumeInvocationId?: string): PublicationInvocationGuard {
  const root = input.projectRoot;
  const requestDir = relative(root, path.dirname(path.resolve(root, input.requestFile)));
  const imageInputs = [...new Map([...sourceImageInputs(scope), ...draft.resources, ...material.actualViews]
    .filter(file => /\.(?:png|jpe?g|webp|gif)$/i.test(file.path)).map(file => [file.path, file])).values()];
  const inputs = [...new Set([...scope.sources, ...material.sourcePaths, ...protectedInputs, material.knowledgePath, draft.document.path,
    ...draft.resources.map(file => file.path), ...draft.editor_sources.map(relation => relation.source.split('#', 1)[0]), ...material.actualViews.map(file => file.path)])];
  const resolution: PhaseWriteBoundaryResolution = { projectRoot: root, feature: input.blueprintId, phaseOrder: [DESIGN_PUBLICATION_VERIFIER],
    executionRole: 'verifier', protectedRoots: fs.readdirSync(root).filter(name => name !== '.git'), immutableInputPaths: inputs,
    extensionControlRoot: workUnitExtensionControlRoot(root), domains: [], diagnostics: [], unresolvedSourcePhases: [] };
  const options = { wholeProject: true, strictRead: true, ownedPrefixes: [requestDir],
    runtimeExcluded: [...(runtimeDir ? [runtimeDir] : []), `${requestDir}/publication.json.lock`], includeFiles: inputs };
  return { resolution, options, pre: capturePhaseInvocationSnapshot(resolution, options), storyScope: scope, runtimeDir,
    resumeInvocationId, ...(imageInputs.length ? { imageInputs } : {}) };
}

export function publicationWriteGuard(input: DesignPublicationRequest, scope: StoryWriteScope, protectedInputs: string[], excluded: string[],
  runtimeDir?: string, storyTools?: StoryToolGrant, storyPublicationOwner?: string): PublicationInvocationGuard {
  const root = input.projectRoot;
  const requestDir = relative(root, path.dirname(path.resolve(root, input.requestFile)));
  const resolution: PhaseWriteBoundaryResolution = { projectRoot: root, feature: input.blueprintId, phaseOrder: [DESIGN_PUBLICATION_AUTHOR],
    executionRole: 'author', protectedRoots: fs.readdirSync(root).filter(name => name !== '.git'),
    immutableInputPaths: [...scope.sources, ...protectedInputs], excludedWritePaths: excluded,
    extensionControlRoot: workUnitExtensionControlRoot(root), domains: scope.domains, diagnostics: [], unresolvedSourcePhases: [] };
  const writes = scope.domains.map(domain => domain.path);
  // Observe the original request's carrier and other files in its report directory. Domains, not these observation prefixes, grant write authority.
  const options = { wholeProject: true, ownedPrefixes: [...writes, requestDir],
    runtimeExcluded: [...(runtimeDir ? [runtimeDir] : []), `${requestDir}/publication.json.lock`],
    includeFiles: [...writes, requestDir, ...scope.sources, ...protectedInputs] };
  const pre = capturePhaseInvocationSnapshot(resolution, options);
  const imageInputs = sourceImageInputs(scope);
  return { resolution, options, pre, storyScope: scope, runtimeDir, ...(imageInputs.length ? { imageInputs } : {}),
    ...(storyTools ? { storyTools, storyPublicationOwner } : {}) };
}

function sourceImageInputs(scope: StoryWriteScope): PublicationOriginalIdentity[] {
  return scope.sources.filter(isRequirementReferenceImage).flatMap(file => {
    try { return [publicationOriginalIdentity(scope.projectRoot, file)]; } catch { return []; }
  });
}

export function publicationInvocationGuard<T extends DesignRepairInvocationGuard>(guard: T, invocationDir: string): T {
  if (!guard.storyTools?.bindings.length) return guard;
  const scratch_dir = relative(guard.resolution.projectRoot, path.join(invocationDir, 'scratch'));
  const existing = guard.resolution.domains ?? [];
  return { ...guard, storyTools: { ...guard.storyTools, scratch_dir }, resolution: { ...guard.resolution,
    domains: [...existing, { owner: DESIGN_PUBLICATION_AUTHOR, kind: 'phase_workspace', match: 'prefix', path: scratch_dir, source: '本次 Story 工具临时位置' }] },
    options: { ...guard.options, runtimeExcluded: [...guard.options?.runtimeExcluded ?? [], scratch_dir] } };
}

export function publicationInvocationMatches(request: SessionExecutionRequest, guard: DesignRepairInvocationGuard): boolean {
  if (!request.write_boundary) return false;
  if (guard.resolution.executionRole === 'verifier') {
    const review = asRecord(guard.material?.[1])?.story_review;
    const signed = request.context.workInput?.material;
    if (!review || !equal(review, asRecord(signed?.segments[1])?.story_review)
      || !equal(guard.imageInputs ?? [], signed?.imageInputs ?? [])) return false;
  }
  const previous = request.context.workInput?.material.storyTools;
  const { scratch_dir, ...previousGrant } = previous ?? {};
  const domains = request.write_boundary.domains.filter(domain => !scratch_dir || domain.path !== scratch_dir);
  return equal(domains, guard.resolution.domains ?? [])
    && equal(previous ? previousGrant : undefined, guard.storyTools)
    && equal(request.write_boundary.immutableInputPaths ?? [], guard.resolution.immutableInputPaths ?? [])
    && equal(request.snapshot_options?.includeFiles ?? [], guard.options?.includeFiles ?? [])
    && equal(request.snapshot_options?.ownedPrefixes ?? [], guard.options?.ownedPrefixes ?? []);
}

function checkHandback(outcome: DesignRepairInvokeOutcome, guard: PublicationInvocationGuard): string | undefined {
  if (!outcome.preSnapshot || !outcome.postSnapshot) return '缺少写作调用或实际交回的文件依据。';
  const windows = phaseWriteWindows(outcome.preSnapshot, outcome.bindingSnapshot ?? null, outcome.postSnapshot);
  if (windows.kind === 'unverifiable') return managedDshPreflightDetail(outcome) || (!outcome.ok && guard.resolution.executionRole === 'verifier')
    ? undefined : '本次写作范围不可核实。';
  const outside = [...windows.beforeBinding, ...windows.returned].filter(change =>
    workUnitWriteDisposition(guard.resolution, change.path, guard.options, change.how === 'added') !== 'allowed');
  if (outside.length) return (guard.storyScope.declarations.length ? '写作窗口发现本单获准写域之外的变化：' : '写作窗口发现本单正文以外的变化：')
    + [...new Set(outside.map(change => change.path))].join('、');
  return undefined;
}

function publicationInvocationWaiting(input: DesignPublicationRequest, outcome: DesignRepairInvokeOutcome, independent = false): DesignPublicationResult {
  const preflight = managedDshPreflightDetail(outcome);
  return waiting(input, outcome.detail || (independent ? '本单独立审读尚未实际交回。' : '本单专用写作尚未交回。'),
    preflight ? '按所报条件核正本次受管角色配置或原模型绑定，沿本单原请求及已有合法成果继续。'
      : independent ? '接回准确独立读者并取得实际整稿结论。' : '恢复同一写作运输后继续本单交付。');
}

function publicationScratch(guard: PublicationInvocationGuard, outcome: DesignRepairInvokeOutcome): string | undefined {
  return guard.runtimeDir && outcome.invokeId && guard.storyTools
    ? relative(guard.resolution.projectRoot, path.join(guard.runtimeDir, 'phases', DESIGN_PUBLICATION_AUTHOR, outcome.invokeId, 'scratch')) : undefined;
}

export function reusablePublicationHandback(outcome: PublicationInvocationOutcome, guard: PublicationInvocationGuard): boolean {
  if (!outcome.ok || !outcome.postSnapshot || checkHandback(outcome, guard)) return false;
  try {
    const root = guard.resolution.projectRoot;
    if (!sameRelevantPublicationFiles(guard, guard.pre, outcome.postSnapshot)) return false;
    // Replay the actual reader handback for the coordinator to assess. This is not reuse of its claimed verdict.
    if (guard.resolution.executionRole === 'verifier') return !!parsePublicationVerdict(outcome.output, 'verifier')
      && !!publicationInvocationEvidence(root, DESIGN_PUBLICATION_VERIFIER, outcome, guard.runtimeDir, true);
    if (parsePublicationVerdict(outcome.output, 'author')) return !!publicationInvocationEvidence(root, DESIGN_PUBLICATION_AUTHOR, outcome, guard.runtimeDir);
    const ready = storyReadyReply(outcome.output);
    if (!ready || !publicationInvocationEvidence(root, DESIGN_PUBLICATION_AUTHOR, outcome, guard.runtimeDir)) return false;
    try {
      const draft = collectStoryDraft(guard.storyScope, '', ready, outcome.invokeId, publicationScratch(guard, outcome));
      return storyDraftFileIdentities(root, draft)
        .every(file => outcome.postSnapshot!.entries.some(entry => entry.path === file.path && entry.kind === 'file' && entry.sha256 === file.sha256));
    } catch (error) {
      return error instanceof StoryCollectionFinding;
    }
  } catch { return false; }
}

function sameRelevantPublicationFiles(guard: PublicationInvocationGuard, a: PhaseInvocationSnapshot, b: PhaseInvocationSnapshot): boolean {
  if (a.failureReason || b.failureReason) return false;
  const root = guard.resolution.projectRoot;
  const relevant = (snapshot: PhaseInvocationSnapshot) => snapshot.entries.filter(entry => workUnitWriteDisposition(guard.resolution, entry.path, guard.options) === 'allowed'
    || guard.resolution.immutableInputPaths?.some(file => isInsideProjectRoot(path.resolve(root, file), path.resolve(root, entry.path))));
  return equal(relevant(a), relevant(b));
}

export async function deliverDesignPublication(input: DesignPublicationRequest, authorize: 'construction' | 'closeout' | 'direct', author: PublicationExecutor,
  runtimeDir?: string, verifier?: PublicationExecutor): Promise<DesignPublicationResult> {
  try {
    const root = fs.realpathSync(input.projectRoot);
    input = { ...input, projectRoot: root };
    const file = realProjectPath(root, input.requestFile, '原设计请求');
    if (!fs.existsSync(file)) return waiting(input, '本单原请求暂不可核实。', '用本单原请求路径继续。', 'human');
    const stateFile = publicationRecord(root, file);
    const lockPath = stateFile + '.lock';
    const lock = tryAcquireLock(lockPath, { run_id: 'publication-' + sha(input.requestFile).slice(0, 16) });
    if (!lock) return waiting(input, '本单已在出版交付中。', '等待本单当前持有者交回后继续。');
    try {
      const state = readPublicationState(stateFile);
      let confirmedWrites = 0;
      let recoveredReceipt: string | undefined;
      let submittedResponse = input.publicationResponse;
      let reviewRestart = input.publicationResponse ? undefined : input.reviewRestart;
      const reviewedScopes = new Set<string>();
      const adoptValidation = (plugin: string) => {
        const selected = selectStoryValidation(root, input.frameworkRoot, plugin, state.validation);
        if (selected && !equal(state.validation?.adopted, selected.adopted)) {
          state.validation = { adopted: selected.adopted };
          saveState(stateFile, state);
        }
        return selected;
      };
      // A readback proves its own operation. Re-enter the current decision and actual draft after I/O before reporting delivery or releasing construction.
      for (;;) {
        let original = readOriginal(input);
        if (!original?.prepared.intake || original.prepared.originGap) {
          return waiting(input, '本单原请求或真实用户暂不可核实。', '用本单原请求路径及准确原生用户消息继续。', 'human');
        }
        if (authorize === 'construction' && original.intent?.construction_waits_for_approval) {
          if (submittedResponse && !publicationNoObligation(original, state)) storePublicationResponse(input, state, submittedResponse, stateFile);
          return { status: 'waiting', reason: '原用户明确要求先满足批准条件再施工。',
            unlock_condition: '待有权人明确批准本单施工后，沿原请求受理该用户消息，显式设置 construction_waits_for_approval:false，再接回原 Goal。', wait_kind: 'human' };
        }
        input.deadline = original.prepared.userDeadlineAt;
        const assessment = await preparePublicationDecision(input, original, state);
        original = assessment.original;
        const { intent } = original;
        const { decision } = assessment;
        let stateChanged = false;
        if (decision && !equal(state.decision, decision)) { state.decision = decision; stateChanged = true; }
        if (decision && decision.mode !== 'none' && retainPublicationReferences(input, original, state)) stateChanged = true;
        if (stateChanged) saveState(stateFile, state);
        // An original operation may have produced its receipt before a withdrawal or interruption. Reading it does not create a new external write.
        if (state.pending && matchesArchiveTarget(state.pending, input, original.source) && readReceipt(root, state.pending)) {
          state.success = state.pending;
          if (state.pending.correction) state.applied_correction = state.pending.correction;
          delete state.pending;
          saveState(stateFile, state);
        }
        if (decision?.reason) return waiting(input, decision.reason, decision.unlock_condition ?? '沿原请求核实本单出版决定。',
          decision.reason.startsWith('本单明确不要稿') || decision.reason.startsWith('本单有多个') ? 'human' : 'external');
        const mode = decision?.mode ?? 'none';
        if (mode === 'none') {
          if (state.feedback && !state.feedback.closed) { state.feedback.closed = true; saveState(stateFile, state); }
          return { status: 'skipped', reason: '本单没有实际成文义务。' };
        }
        if (submittedResponse) {
          storePublicationResponse(input, state, submittedResponse, stateFile);
          submittedResponse = undefined;
        }
        const authorization = archiveAuthority(intent);
        const finish = (result: DesignPublicationResult) => {
          if (authorize === 'construction' && result.status === 'archived' && authorization) {
            state.construction_released = { authorization };
            saveState(stateFile, state);
          }
          return result;
        };
        if (authorize === 'construction' && authorization && state.construction_released?.authorization === authorization) return { status: 'released' };
        if (input.signal?.aborted || input.deadline && !(Date.parse(input.deadline) > Date.now())) {
          return waiting(input, '已到本请求截止或已取消。', '由原入口按本请求授权接续。', 'human');
        }
        if (state.feedback && state.feedback.response && !currentPublicationResponse(root, state.feedback, { includePendingOwner: true })) {
          delete state.feedback.closed;
          if (state.feedback.role === 'verifier' && state.feedback.target === 'verifier'
            && (state.feedback.response_role ?? state.feedback.role) === 'verifier') {
            // A changed supplemental observation is no longer current reader evidence. Retain the actual finding,
            // and require the new independent result to stand on the now-current material.
            delete state.feedback.response;
            delete state.feedback.response_evidence;
            delete state.feedback.response_pending_owner;
            delete state.feedback.response_role;
          } else state.feedback.target = 'owner';
          saveState(stateFile, state);
        }
        const activeFeedback = state.feedback?.closed ? undefined : state.feedback;
        const response = currentPublicationResponse(root, state.feedback);
        if (activeFeedback?.target === 'owner' && !response) return feedbackResult(input, activeFeedback, 'needs_owner');
        if (activeFeedback?.target === 'owner' && response && response.feedback_invoke_id !== activeFeedback.feedback_invoke_id) {
          return feedbackResult(input, activeFeedback, 'waiting', 'no_progress_guard: 当前仍是已查证但未解决的同一问题，需要新增实际事实。');
        }
        const selection = selectBindings(input, mode, original.source, decision?.rule?.plugin, original.prepared);
        const { action, knowledge } = selection;
        if (!selection.ready || !knowledge?.absPath || !knowledge.document) {
          return waiting(input, selection.problem || (mode === 'local' ? '本单业务写作知识或正文声明不可用。' : '本单出版所需的同包动作或写作知识不可用。'),
            mode === 'local' ? '在宿主启用本单提供方的业务写作知识与正文声明。' : '在宿主安装并启用本单提供方的写作知识与回传绑定。');
        }
        const outputRoot = publicationOutputRoot(input, original, state);
        const requestFile = relative(root, original.requestFile);
        const { source } = original;
        if (mode === 'archive' && (state.pending && !matchesArchiveTarget(state.pending, input, source)
          || state.success && !matchesArchiveTarget(state.success, input, source))) {
          return waiting(input, '本单归档目标与已记录的归档不同。', '沿新目标的真实取材与授权发起独立归档。', 'human');
        }
        let lastReadback = mode === 'archive' && state.success ? readReceipt(root, state.success) : undefined;

        const runPending = async (pending: NonNullable<PublicationState['pending']>, recoverOnly: boolean) => {
          let verified = readReceipt(root, pending);
          if (!verified) {
            if (!action) return waiting(input, '本单归档动作不可用。', '恢复本单已采用的归档动作。');
            const revised = readOriginal(input);
            if (!revised || revised.prepared.originGap || revised.intent?.publication !== 'archive' || revised.source?.plugin_id !== action.ability
              || !matchesArchiveTarget(pending, input, revised.source) || revised.requestFile !== original.requestFile) {
              return waiting(input, '本单当前原话或目标不再授权回传。', '由真实用户确认本单目标及归档意图。', 'human');
            }
            if (input.signal?.aborted || input.deadline && Date.parse(input.deadline) <= Date.now()) {
              return waiting(input, '已到本请求截止或已取消。', '由原入口按本请求授权接续。', 'human');
            }
            const currentBinding = selectBindings(input, revised.intent.publication, revised.source, decision?.rule?.plugin);
            if (!currentBinding.ready || currentBinding.action?.absPath !== action.absPath || currentBinding.knowledge?.document !== knowledge.document) {
              return waiting(input, '本单回传绑定已变化。', '核实当前已启用的发布动作后继续。');
            }
            const knownRemote = lastReadback ?? remoteVersion(revised.source.remote_baseline);
            if (!recoverOnly && (pending.authorization !== archiveAuthority(revised.intent) || pending.archive_binding !== archiveBindingIdentity(currentBinding.action!)
              || !state.draft || !deliveryCurrent() || !equal(pending.payload.document, state.draft.document)
              || !equal(pending.payload.attachments, storyArchiveAttachments(state.draft)) || currentBasis() !== basis || !knownRemote
              || !equal(revisedBaseline(revised.intent, knownRemote, state.applied_correction).version, pending.payload.baseline))) {
              return waiting(input, '成文或设计输入已改变。', '重读当前正式设计后继续本单归档。');
            }
            const response = await runDesignExtensionAction(root, action, { ...pending.payload, project_root: root,
              output_root: relative(root, outputRoot), operation_id: sha(stableStringify(pending.payload)), receipt_path: pending.receipt, recover_only: recoverOnly },
            { deadline: input.deadline, signal: input.signal, frameworkRoot: input.frameworkRoot });
            if (response.status !== 'success') {
              if (response.reason === 'not_written' && recoverOnly) {
                if (state.pending === pending) { delete state.pending; saveState(stateFile, state); }
                return undefined;
              }
              const remote = response.reason === 'version_conflict' ? remoteVersion(response.remote_version) : undefined;
              const unlock = remote
                ? `请核对当前远端版本。确需覆盖时，请将下面一行作为真实用户消息回复，再沿本单原入口受理更正。\n${overwriteConfirmation(pending.payload.locator, remote)}`
                : response.unlock_condition;
              return waiting(input, response.reason, unlock, response.reason === 'version_conflict' ? 'human' : 'external');
            }
            verified = response.receipt === pending.receipt ? readReceipt(root, pending) : undefined;
            if (!verified) return waiting(input, '宿主回执未证明本次目标、版本和正文均已读回。', '由宿主适配方按本单实际写入结果恢复脱敏读回回执。');
          }
          state.success = pending;
          lastReadback = verified;
          if (pending.correction) state.applied_correction = pending.correction;
          if (state.pending === pending) delete state.pending;
          saveState(stateFile, state);
          return { status: 'archived' as const, document: pending.payload.document.path, receipt: pending.receipt };
        };

        if (mode === 'archive' && state.pending) {
          const pending = state.pending;
          const carried = await runPending(pending, true);
          if (carried?.status === 'waiting') return carried;
          continue;
        }
        if (mode === 'archive' && state.success && !lastReadback) {
          if (recoveredReceipt === state.success.receipt) return waiting(input, '上次恢复的归档读回原件在本次核对中再次缺失。', '恢复原回执并保留实际远端结果后继续。');
          recoveredReceipt = state.success.receipt;
          const recovered = await runPending(state.success, true);
          if (!recovered || recovered.status === 'waiting') return recovered ?? waiting(input, '上次已确认归档的远端读回尚无法恢复。', '核对原操作的实际远端结果。');
          continue;
        }

        // Recover any previous unknown remote operation before examining new
        // publication originals or requiring the new candidate to be complete.
        const references = publicationReferenceInputs(input, original, state);
        if (references.gap) return publicationSourceWaiting(input, original, references.gap);
        const current = publicationBasis(input, original, true, references);
        const validator = adoptValidation(knowledge.ability);
        if (validator && !validator.binding.enabled) return waiting(input, `本单已采用 Story 专业校验不可用：${validator.binding.id} ${validator.binding.reason ?? ''}`,
          '恢复本单已采用的只读专业校验后继续。');
        const knowledgePath = relative(root, knowledge.absPath);
        const rulePaths = decision?.rule?.rule_refs.map(ref => ref.path.split('#', 1)[0]) ?? [];
        const responsePaths = publicationResponsePaths(root, outputRoot, knowledge, state.feedback, response);
        const sources = [...new Set([...current.sources, knowledgePath, ...rulePaths, ...responsePaths])];
        const protectedInputs = publicationProtectedInputs(root, stateFile, state);
        const restrictions = publicationPathRestrictions(root, outputRoot, original);
        const scope = resolveStoryWriteScope(root, outputRoot, knowledge, DESIGN_PUBLICATION_AUTHOR, sources, restrictions.excluded, restrictions.only, protectedInputs);
        const documentPath = scope.document;
        const target = path.resolve(root, documentPath);
        const storyTools = publicationToolGrant(input, knowledge, scope);
        if (!state.output_root) { state.output_root = relative(root, outputRoot); saveState(stateFile, state); }
        const currentBasis = () => {
          const effective = readOriginal(input);
          if (!effective || effective.prepared.originGap) throw new Error('本单当前原始依据不可核实。');
          return publicationDraftBasis(input, effective, mode, decision, scope);
        };
        const basis = currentBasis();
        const validationFor = (draft: StoryDraft) => {
          const effective = readOriginal(input);
          if (!effective || effective.prepared.originGap) throw new Error('本单当前原始依据不可核实。');
          return currentStoryValidation(input, effective, state, knowledge.ability, () => publicationBasis(input, effective, false), draft);
        };
        const reviewFor = (draft: StoryDraft, selected: ExtensionBinding) => {
          const effective = readOriginal(input);
          if (!effective || effective.prepared.originGap) throw new Error('本单当前原始依据不可核实。');
          return storyReviewScope(root, draft, selected, effective, state, publicationBasis(input, effective, false));
        };
        const decisionCurrent = () => {
          const effective = readOriginal(input);
          if (!effective || effective.prepared.originGap) return false;
          const candidates = ruleCandidates(input, effective.prepared);
          if (!state.decision) return !candidates.length;
          return publicationDecisionCurrent(input, effective, state, candidates);
        };
        const deliveryCurrent = () => {
          try {
            if (input.signal?.aborted || input.deadline && Date.parse(input.deadline) <= Date.now()
              || state.correction || state.feedback && (!state.feedback.closed || state.feedback.response && !currentPublicationResponse(root, state.feedback))
              || !state.draft || !decisionCurrent() || currentBasis() !== basis
              || !currentStoryDraft(scope, basis, state.draft) || !validationCurrent(state, validationFor(state.draft))) return false;
            if (!decision?.review_required) return true;
            const review = reviewKnowledge(input, knowledge.ability);
            return !!review && currentReviewReady(root, state.review, reviewFor(state.draft, review));
          } catch { return false; }
        };
        const correctionResponse = response && { explanation: response.explanation, evidence: state.feedback?.response_evidence };
        const correctionProgressBasis = sha(stableStringify({ basis, response: correctionResponse }));
        const correctionProgress = () => state.correction_progress = currentCorrectionProgress(state.correction_progress, correctionProgressBasis);
        const existingDraft = currentStoryDraft(scope, basis, state.draft);
        const correction = state.correction;
        if (correction && !publicationEvidenceCurrent(root, correction.author)) return waiting(input, '本单机器差距关联的实际作者交回原件不可核实。', '恢复本次作者的实际交回原件后继续。');
        const priorValidation = existingDraft && correction?.source === 'validator' ? validationFor(state.draft!) : undefined;
        const validationCorrection = correction?.source === 'validator' && (!existingDraft || priorValidation?.matchesScope(correction.scope_sha256));
        const authorFeedback = !!activeFeedback && (activeFeedback.target === 'author' || activeFeedback.target === 'owner' && !!response);
        if (authorFeedback || !existingDraft || correction?.source === 'collector' || validationCorrection) {
          const guard = publicationWriteGuard(input, scope, protectedInputs, restrictions.excluded, runtimeDir, storyTools, lock.ownerId);
          guard.resumeInvocationId = correction?.author.invoke_id ?? (activeFeedback?.role === 'author' ? activeFeedback.feedback_invoke_id : state.draft?.author_invocation);
          if (guard.pre.failureReason) return waiting(input, '写作前的授权文件范围不可核实。', '恢复本单材料的可读性后重试。');
          if (correction?.paused && (correction.source === 'collector' && correction.ready
            && receiptCorrectionScope(basis, scope, correction.ready, guard.pre, correctionResponse) === correction.scope_sha256
            || correction.source === 'validator' && priorValidation?.matchesScope(correction.scope_sha256))) return correctionWaiting(input, correction);
          const writable = scope.declarations.length ? `本单获准写入：${documentPath}\n${scope.declarations.map(item => `- ${item.path}${item.match === 'directory' ? '/' : ''}（${item.purpose}，${item.delivery}${item.required || item.delivery === 'archive' && item.match === 'exact' ? '，必需' : ''}${item.editor_source_required ? '，须交唯一实际编辑源关系' : ''}）`).join('\n')}` : `唯一可写文件：${documentPath}`;
          const instruction = [`你是本单专用业务 Story 写作者。${writable}。正式输入摘要：${basis}。`,
            `先完整读取包的业务写作指引：${knowledgePath}。使用其模板和文体。`,
            `原请求、设计及已核实材料：\n${sources.filter(file => file !== knowledgePath).map(file => '- ' + file).join('\n')}`,
            ...current.sourceNotices,
            ...feedbackMaterial(root, state.feedback),
            ...outstandingReviewMaterial(state),
            ...correctionMaterial(state),
            ...(authorFeedback ? ['本单原作者已收到上述实际差距或查证事实。可在现有写域内修稿、修图或据原件澄清。正式依据/工程范围的问题须给原责任方处理，不伪造全部完成；缺证只能说明真实缺口。'] : []),
            ...(storyTools ? [`本单已获准的本地工具绑定：${storyTools.bindings.map(tool => `${tool.id}（${tool.ref}）`).join('、')}。DSH 使用 story_tool(binding_id,input,output)，路径为宿主相对路径（单项或数组）；其他已获准命令的客户端按写作知识调用同一具体离线工具。核实际输出及显示，可在同次写作内自主修正。临时查看仅使用本调用核准的 scratch，不写入正式成果。`] : []),
            ...(current.acceptanceIds ? ['本单正式绑定的验收编号：' + current.acceptanceIds.join('、')] : []),
            ...(current.basis.kind === 'trivial' ? [`本单为特别简单的真实修改，无正式蓝图或 CU。核实原话、当前目标${current.targets.length ? '：' + current.targets.join('、') : '及已知文件'}，区分已实现/已验证事实与预期。${authorize === 'construction' ? '施工前只能描述预期。' : '按当前实际目标核实结果；原有正确稿可直接保留。'}`] : []),
            '以本单实际依据与原请求写清业务目标、场景条件、用户可见结果、异常、恢复、验收和必要上线约束。未核完整的信息照实说明。',
            ...(scope.declarations.length ? ['正文和必要资源已实际就绪后，最终回报 JSON {"status":"ready","document":"<项目相对正文>","resources":["<实际正式资源>"],"editor_sources":[{"resource":"<实际成果>","source":"<唯一编辑源>"}],"view_paths":["<已有实际查看入口>"]}。标记需要编辑源的每份实际正式资源都须提供其唯一真实编辑源关系（可指正文内嵌源）。核对正式声明、实际引用和已产生文件；应传成员和名字由宿主声明决定。'] : ['正文及必需事实确实准备好后，最终回报 JSON {"status":"ready"}。']),
            '若发现需要原请求责任方处理的问题，可保留已有半稿，最终回报 JSON {"status":"needs_owner","findings":[{"kind":"counterexample","problem":"具体问题与实际影响","evidence":["原话/正式依据/可核原件路径"],"close_condition":"继续写作前需解决的问题或补充事实"}]}。缺实际证据时可用 kind:missing_evidence。',
            STORY_REPLY_FORMAT,
            '不完整不得这样回报。不可调用外部平台、归档脚本、目标施工或其它委派，不读取凭据，不改设计、来源、配置和回执。'].join('\n\n');
          fs.mkdirSync(path.dirname(target), { recursive: true });
          const outcome = await author(instruction, guard, input.deadline);
          if (outcome.handoff) return { status: 'handoff' };
          if (!outcome.ok && (!outcome.preSnapshot || !outcome.postSnapshot)) return publicationInvocationWaiting(input, outcome);
          const violation = checkHandback(outcome, guard);
          if (violation) return waiting(input, violation, '保全现场，由实际写入方恢复本单获准写域以外的越界写入。', 'human');
          if (!outcome.ok) return publicationInvocationWaiting(input, outcome);
          const needsOwner = parsePublicationVerdict(outcome.output, 'author');
          if (needsOwner) {
            const evidence = publicationInvocationEvidence(root, DESIGN_PUBLICATION_AUTHOR, outcome, runtimeDir);
            if (!evidence) return waiting(input, '本单实际作者交回身份不可核实。', '恢复本次准确原调用结果后继续。');
            if (currentBasis() !== basis) return waiting(input, '作者交回期间本单正式输入已变化。', '按当前真实依据核对本次问题后继续。');
            const next = publicationFeedback('author', 'owner', partialPublicationScope(basis, guard, outcome), needsOwner.findings, evidence);
            const repeated = activeFeedback?.role === 'author' && !!response && activeFeedback.scope_sha256 === next.scope_sha256 && equal(activeFeedback.findings, next.findings);
            if (repeated) {
              retainPublicationResponse(root, next, activeFeedback);
            }
            state.feedback = next;
            if (state.correction) state.correction.author = evidence;
            delete state.draft;
            saveState(stateFile, state);
            if (repeated) return feedbackResult(input, next, 'waiting', 'no_progress_guard: 已交回实际处理说明，原作者仍遇到同一未解决问题。');
            return feedbackResult(input, next, 'needs_owner');
          }
          const ready = storyReadyReply(outcome.output);
          if (!ready) return waiting(input, '本单作者尚未交回明确的成稿结果。', `保留已完成实物，沿原请求补交 ready 或 needs_owner 回报。${STORY_REPLY_FORMAT}`);
          const evidence = publicationInvocationEvidence(root, DESIGN_PUBLICATION_AUTHOR, outcome, runtimeDir);
          if (!evidence) return waiting(input, '本单实际作者交回身份不可核实。', '恢复本次准确原调用结果后继续。');
          if (currentBasis() !== basis) return waiting(input, '作者交回期间本单正式输入已变化。', '按当前真实依据核对本次作者成果后继续。');
          let draft: StoryDraft;
          try { draft = collectStoryDraft(scope, basis, ready, outcome.invokeId, publicationScratch(guard, outcome)); }
          catch (error) {
            if (!(error instanceof StoryCollectionFinding)) return waiting(input, (error as Error).message, '按当前原请求核实实际交回和权限后继续。');
            const observed = capturePhaseInvocationSnapshot(guard.resolution, guard.options);
            if (!outcome.postSnapshot || !sameRelevantPublicationFiles(guard, observed, outcome.postSnapshot) || currentBasis() !== basis) {
              return waiting(input, '本单实际成果或成文期间正式输入变化。', '按当前正式依据确认本单当前稿件和实际资源。');
            }
            const received = receiptCorrectionReply(scope, ready, publicationScratch(guard, outcome));
            const next: StoryCorrection = { source: 'collector', author: evidence,
              scope_sha256: receiptCorrectionScope(basis, scope, received, observed, correctionResponse), findings: error.findings, ready: received };
            const progress = correctionProgress();
            const change = observeCollectorFailure(progress, error, scope, received, observed);
            const consumed = consumeCorrectionFailure(progress, evidence.invoke_id, !!correction, change.improved, change.regression, sameCorrection(correction, next, change.sameIssues));
            if (consumed.paused || consumed.replay && correction?.paused) next.paused = true;
            state.correction = next;
            saveState(stateFile, state);
            if (next.paused || consumed.replay) return correctionWaiting(input, next);
            continue;
          }
          if (!storyDraftFileIdentities(root, draft).every(file => outcome.postSnapshot?.entries.some(entry => entry.path === file.path && entry.kind === 'file' && entry.sha256 === file.sha256))
            || currentBasis() !== basis) return waiting(input, '本单实际成果或成文期间正式输入变化。', '按当前正式依据确认本单当前稿件和实际资源。');
          state.draft = draft;
          state.author = evidence;
          if (state.correction_progress || correction) {
            const progress = correctionProgress();
            rememberCollectorPass(progress, evidence.invoke_id, !!correction, observeCollectorPass(progress));
          }
          if (state.correction?.source === 'collector') delete state.correction;
          else if (state.correction) state.correction.author = evidence;
          if (state.feedback && !state.feedback.closed && authorFeedback) {
            if (decision?.review_required) state.feedback.target = 'verifier';
            else state.feedback.closed = true;
          }
          saveState(stateFile, state);
        }
        const draft = state.draft!;
        const { document } = draft;
        adoptValidation(knowledge.ability);
        const validation = validationFor(draft);
        if (!validationCurrent(state, validation)) {
          if (!validation) throw new Error('本单已采用的专业校验当前不可核实。');
          if (!state.author || state.author.invoke_id !== draft.author_invocation || !publicationEvidenceCurrent(root, state.author)) {
            return waiting(input, '本单当前整稿的实际作者交回身份不可核实。', '恢复本次准确原调用结果后继续专业校验。');
          }
          const validationFiles = [...new Set([...validation.inputFiles, ...publicationProtectedInputs(root, stateFile, state)])];
          const validationResolution = { projectRoot: root, executionRole: 'verifier' as const,
            protectedRoots: fs.readdirSync(root).filter(name => name !== '.git'), immutableInputPaths: validationFiles };
          const validationOptions = { wholeProject: true, ownedPrefixes: [relative(root, original.prepared.reportDir)],
            runtimeExcluded: [...(runtimeDir ? [runtimeDir] : []), `${relative(root, original.prepared.reportDir)}/publication.json.lock`],
            includeFiles: validationFiles };
          const before = capturePhaseInvocationSnapshot(validationResolution, validationOptions);
          if (before.failureReason) return waiting(input, '本单只读专业校验的输入范围暂不可核实。', '恢复实际同版原件后继续。');
          const result = await runDesignExtensionAction(root, validation.binding, validation.input, { frameworkRoot: input.frameworkRoot,
            deadline: input.deadline, signal: input.signal, expectedSha256: validation.implementation.script.sha256,
            expectedValidationInputs: validation.implementation.validation_inputs });
          const delta = diffPhaseInvocationSnapshots(before, capturePhaseInvocationSnapshot(validationResolution, validationOptions));
          if (delta.kind === 'changed') return waiting(input, '本单只读专业校验实际改变了宿主文件：' + delta.changes.map(change => change.path).join('、'),
            '由校验维护方保全实际变化并恢复本单只读校验能力。', 'human');
          if (delta.kind === 'unverifiable') return waiting(input, '本单专业校验的实际变化无法核实。', '恢复本单输入范围后续办。');
          if (input.signal?.aborted || input.deadline && Date.parse(input.deadline) <= Date.now()) return waiting(input, '已到本请求截止或已取消。', '由原入口按本请求授权接续。', 'human');
          if (result.status !== 'success') return waiting(input, result.reason, result.unlock_condition);
          if (!decisionCurrent() || currentBasis() !== basis || !currentStoryDraft(scope, basis, draft)
            || validationFor(draft)?.scope_sha256 !== validation.scope_sha256) {
            return waiting(input, '专业校验期间本单实际稿件、选择或有效依据已变化。', '重新核对当前同版实物并继续。');
          }
          const checked = parseStoryValidationResult(result, validation);
          if (!checked) return waiting(input, '本单专业校验的实际适用范围、原件或判定不可核实。', '由扩展维护方核正实际检查结果后续办。');
          state.validation = { adopted: validation.adopted, result: { scope_sha256: validation.scope_sha256, implementation: validation.implementation, validation: checked } };
          const validationProgressScope = sha(stableStringify({ implementation: validation.implementation, acceptance: validation.input.acceptance, rule_refs: validation.input.rule_refs }));
          if (checked.status === 'findings') {
            const concrete = checked.findings.filter(finding => finding.kind === 'counterexample');
            if (!concrete.length) {
              if (state.correction?.source === 'validator') delete state.correction;
              saveState(stateFile, state);
              return validationEvidenceWaiting(input, checked.findings);
            }
            const next: StoryCorrection = { source: 'validator', author: state.author,
              scope_sha256: validation.scope_sha256, findings: concrete };
            const progress = correctionProgress();
            // Formal validation can only assess an already valid native receipt; record that achieved baseline even on the first check.
            observeCollectorPass(progress);
            const change = observeValidation(progress, validationProgressScope, checked);
            const consumed = consumeCorrectionFailure(progress, state.author.invoke_id, false, change.improved, change.regression, sameCorrection(correction, next, change.sameIssues));
            if (consumed.paused || consumed.replay && correction?.paused) next.paused = true;
            state.correction = next;
            saveState(stateFile, state);
            if (next.paused || consumed.replay) return correctionWaiting(input, next);
            continue;
          }
          if (state.correction_progress) {
            const progress = correctionProgress();
            observeCollectorPass(progress);
            finishCorrectionCheck(progress, observeValidation(progress, validationProgressScope, checked).improved);
          }
          if (state.correction?.source === 'validator') delete state.correction;
          saveState(stateFile, state);
        }
        if (state.correction_progress?.pending) {
          finishCorrectionCheck(state.correction_progress, false);
          saveState(stateFile, state);
        }
        if (decision?.review_required) {
          const knowledgeForReview = reviewKnowledge(input, knowledge.ability);
          if (!knowledgeForReview) return waiting(input, '本单需要独立审读，已采用提供方的审读知识不可用或不唯一。', '恢复同包实际 story.review@1 审读知识后续办。');
          const material = storyReviewScope(root, draft, knowledgeForReview, original, state, current);
          const previous = state.review;
          const reusable = currentReviewReady(root, previous, material);
          if (!reusable) {
            const sameReview = previous?.scope_sha256 === material.scope_sha256 ? previous : undefined;
            const incomplete = sameReview?.incomplete;
            if (incomplete && sameReview) {
              if (!publicationEvidenceCurrent(root, sameReview)) return waiting(input, '原独立审读回件原件暂不可核实。', '恢复准确独立调用的实际回件后续办。');
              if (incomplete.retried) {
                if (reviewRestart !== true && reviewRestart !== sameReview.invoke_id) return incompleteReviewWaiting(input, sameReview, state.feedback);
                // Persist the newly authorized question before signing it so that an attended handback can be consumed on the next step.
                reviewRestart = undefined;
                incomplete.retried = false;
                saveState(stateFile, state);
              }
            }
            if (sameReview?.verdict.status === 'waiting' && !incomplete) {
              if (!publicationEvidenceCurrent(root, sameReview)) return waiting(input, '原独立审读缺证回件暂不可核实。', '恢复准确独立调用的实际回件后续办。');
              const capabilityRestored = !!sameReview.access && sameReview.access.capability !== 'image' && input.reviewCapability?.() === 'image';
              if (!capabilityRestored) {
                if (state.feedback?.feedback_invoke_id === sameReview.invoke_id) return feedbackResult(input, state.feedback, 'waiting');
                return { ...waiting(input, '本单尚缺当前整稿必要证据。', '补足当前实际查看件或沿本单原入口提供新增可核事实后续办。'),
                  feedback_invoke_id: sameReview.invoke_id, findings: sameReview.verdict.findings };
              }
            }
            if (previous?.scope_sha256 === material.scope_sha256 && previous.verdict.status === 'needs_owner'
              && state.feedback?.target === 'verifier' && !state.feedback.closed && !reviewedScopes.has(material.scope_sha256)) {
              // 已交给原作者处理但案物和事实完全未变，继续原有反例需新的实际事实。
              return feedbackResult(input, state.feedback, 'waiting', 'no_progress_guard: 原作者处理后仍是已有反例的同版整稿，当前尚无新事实。');
            }
            if (!verifier) return waiting(input, '本单当前业务稿尚缺适用独立审读结论。', '接回本单当前正文的独立审读并取得适用结论。');
            if (!incomplete && reviewedScopes.has(material.scope_sha256) && state.feedback) return feedbackResult(input, state.feedback, 'waiting', 'no_progress_guard: 当前同版整稿尚有未解决反例。');
            reviewedScopes.add(material.scope_sha256);
            const guard = reviewGuard(input, scope, draft, material, publicationProtectedInputs(root, stateFile, state), runtimeDir, previous?.invoke_id);
            if (guard.pre.failureReason) return waiting(input, '本单独立审读输入暂不可核实。', '恢复实际同版正文、资源或可读依据后续办。');
            const instruction = ['你是本单专用独立 Story 审读者。当前仅有只读权限，直接核原始请求和当前实际整稿，不由作者或其委派签收。',
              `当前审读对象与依据摘要：${material.scope_sha256}。先读审读知识 ${material.knowledgePath}。`,
              `原始业务、设计与已核事实原件：\n${[...new Set([...sources, ...material.sourcePaths])].map(file => '- ' + file).join('\n')}`,
              ...current.sourceNotices,
              `实际正文 ${draft.document.path}，必要正式资源、编辑源及当前查看入口：\n${JSON.stringify({ document: draft.document, resources: draft.resources, editor_sources: draft.editor_sources, views: material.views })}`,
              `本单实际图示对象及适用核验范围：\n${JSON.stringify(material.projection)}`,
              ...feedbackMaterial(root, state.feedback),
              ...outstandingReviewMaterial(state),
              ...(incomplete && sameReview ? [`原实际独立回件 ${sameReview.invoke_id} 的补交条件：${state.feedback?.feedback_invoke_id === sameReview.invoke_id ? '见上述反馈' : JSON.stringify(incomplete.findings)}。只补齐本次审读的对象、真实依据和所见；有反例或确实缺证时照实交回，不虚构已取得的图像。`] : []),
              '核对业务含义、适用的视觉呈现约束、事实与预期及授权范围。分别核各图的当前实际对象和关系。文本可证的 Mermaid、文本图及最终 SVG 关系可据源核清，注明未实看的范围，不因没有画面而拒绝已经完全核实的业务语义。若本单要求显示、实际关键关系必须看画面，或正式派生图与源可能不一致，核当前真实对象及必要的同版显示；编辑源正确不能代签旧派生物。已有实际图像就核所见、方向、裁切和遮挡，无法取得必需证据时照实报告。仅文件路径、作者说明和工具成功不能替代实际观察。',
              '有图的通过结论返回 JSON {"status":"ready","findings":[],"observations":[{"subject":"当前签入图对象","basis":"source","evidence":["当前实际原件定位"],"finding":"具体所核关系及未实看的范围与理由"}]}。实际核对显示时填 basis:"display"，并写明具体所见及实际依据。按签入对象逐项填报，必要时一个对象分别给 source 和 display；无图稿可沿 {"status":"ready","findings":[]}。有具体反例返回 {"status":"needs_owner","findings":[{"kind":"counterexample","problem":"实际差距及后果","evidence":["实际原件或当前稿位置"],"close_condition":"怎样才算修好"}]}。只有缺必需证明时返回 {"status":"waiting","findings":[{"kind":"missing_evidence","problem":"缺哪份证据与当前所见","evidence":["原件位置"],"close_condition":"如何取得必要证明"}]}。已核到的反例与必要显示缺证同时交齐；不得用未取得的画面填通过。不得修改正文、图形、设计、证据、状态或回执。',
              STORY_REPLY_FORMAT].join('\n\n');
            guard.material = [instruction, { story_review: { scope_sha256: material.scope_sha256, draft, sources: [...new Set([...sources, ...material.sourcePaths])],
              ...(previous ? { previous_review_invoke_id: previous.invoke_id } : {}),
              review_knowledge: material.knowledgePath, views: material.views, projection: material.projection } }];
            const outcome = await verifier(instruction, guard, input.deadline);
            if (outcome.handoff) return { status: 'handoff' };
            if (!outcome.ok && (!outcome.preSnapshot || !outcome.postSnapshot)) return publicationInvocationWaiting(input, outcome, true);
            const violation = checkHandback(outcome, guard);
            if (violation) return waiting(input, violation, '恢复被改动的当前受验原件并接回独立读者。', 'human');
            if (!outcome.ok) return publicationInvocationWaiting(input, outcome, true);
            const verdict = parsePublicationVerdict(outcome.output, 'verifier');
            const evidence = publicationInvocationEvidence(root, DESIGN_PUBLICATION_VERIFIER, outcome, runtimeDir, true);
            if (!verdict || !evidence) return waiting(input, '本单独立审读的实际身份、报告或业务结论不可核实。', `保留现稿，恢复准确独立调用并交回 status/findings。${STORY_REPLY_FORMAT}`);
            const selectedReview = reviewKnowledge(input, knowledge.ability);
            if (!decisionCurrent() || currentBasis() !== basis || !currentStoryDraft(scope, basis, draft) || !selectedReview
              || reviewFor(draft, selectedReview).scope_sha256 !== material.scope_sha256) {
              return waiting(input, '独立审读期间本单实际稿件或有效依据已变化。', '重新核对当前同版实物并继续独立审读。');
            }
            const observationIssues = publicationReviewObservationIssues(material.projection, verdict, outcome.storyReviewAccess);
            const reviewed: PublicationReview = { ...evidence, scope_sha256: material.scope_sha256, verdict,
              ...(outcome.storyReviewAccess ? { access: outcome.storyReviewAccess } : {}) };
            if (verdict.status === 'ready' && observationIssues.length) {
              const replay = sameReview?.invoke_id === evidence.invoke_id;
              reviewed.incomplete = { findings: observationIssues, retried: !!incomplete && (!replay || incomplete.retried) };
              const oldFeedback = state.feedback;
              const generated = oldFeedback?.feedback_invoke_id === previous?.invoke_id ? previous?.incomplete?.findings ?? [] : [];
              const retained = oldFeedback && !oldFeedback.closed ? oldFeedback.findings.filter(finding => !generated.some(issue => equal(issue, finding))) : [];
              const feedback = publicationFeedback('verifier', 'verifier', material.scope_sha256,
                distinctPublicationFindings([...retained, ...observationIssues]), evidence);
              retainPublicationResponse(root, feedback, oldFeedback);
              state.review = reviewed;
              state.feedback = feedback;
              saveState(stateFile, state);
              if (reviewed.incomplete.retried || replay) return incompleteReviewWaiting(input, reviewed, feedback);
              continue;
            }
            state.review = reviewed;
            if (verdict.status === 'ready') {
              if (state.feedback && !state.feedback.closed) state.feedback.closed = true;
              saveState(stateFile, state);
            } else {
              const previousFeedback = state.feedback;
              state.feedback = publicationFeedback('verifier', verdict.status === 'waiting' ? 'verifier' : 'author', material.scope_sha256, verdict.findings, evidence);
              // The actual response remains applicable to this same unclosed evidence gap or counterexample.
              retainPublicationResponse(root, state.feedback, previousFeedback);
              saveState(stateFile, state);
              if (verdict.status === 'waiting') return feedbackResult(input, state.feedback, 'waiting');
              continue;
            }
          } else if (state.feedback && !state.feedback.closed) {
            state.feedback.closed = true;
            saveState(stateFile, state);
          }
        }
        if (!deliveryCurrent()) return waiting(input, '本单实际成果、正式校验或独立审读的适用依据已变化。', '核对当前同版成果后沿原请求继续。');
        if (state.correction_progress) { delete state.correction_progress; saveState(stateFile, state); }
        if (mode === 'local') return finish({ status: 'local', document: documentPath });
        if (!action || !authorization) return waiting(input, '本单归档动作或当前明确授权不可用。', '恢复本单归档动作与有效授权后续办。');
        const archive_binding = archiveBindingIdentity(action);
        if (state.success && state.success.archive_binding === archive_binding && sameRemoteContent(state.success.payload, draft) && lastReadback
          && (!intent?.archive_override || (intent.archive_evidence ?? intent.evidence).user_id === state.applied_correction)) {
          return finish({ status: 'archived', document: documentPath, receipt: state.success.receipt });
        }
        const previous = lastReadback ?? remoteVersion(source?.remote_baseline);
        if (!previous || !source?.locator) return waiting(input, '本单取材时的远端版本及字节摘要尚未核实。', '由本单取材或有权人提供获准覆盖的准确远端版本。', 'human');
        if (confirmedWrites >= 2) return waiting(input, '本次归档期间当前应传内容再次发生变化，已保留已核旧操作。', '停止并发修改，沿原请求核对当前正式成果后继续。');
        const authority = revisedBaseline(intent, previous, state.applied_correction);
        const payload: ArchivePayload = { locator: source.locator, subject_id: input.blueprintId,
          request_file: requestFile, basis: current.basis, document, attachments: storyArchiveAttachments(draft), baseline: authority.version };
        const receipt = relative(root, path.join(original.prepared.reportDir, 'publication-' + sha(stableStringify(payload)).slice(0, 24) + '.receipt.json'));
        state.pending = { payload, receipt, plugin: action.ability, authorization, archive_binding,
          ...(storyRequiresArchiveReferenceEvidence(root, draft) ? { requires_reference_evidence: true } : {}),
          ...(authority.correction ? { correction: authority.correction } : {}) };
        saveState(stateFile, state);
        const result = await runPending(state.pending, false);
        if (!result) return waiting(input, '回传未完成。', '恢复宿主平台，然后继续本单归档。');
        if (result.status !== 'archived') return result;
        confirmedWrites++;
      }
    } finally { releaseLock(lockPath, lock.ownerId); }
  } catch (error) {
    return waiting(input, (error as Error).message, '核实本单原请求、设计终点和宿主绑定后继续。');
  }
}
