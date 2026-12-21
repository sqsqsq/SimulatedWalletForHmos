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
import { isInsideProjectRoot, realProjectPath } from './project-relative-path';
import { DESIGN_PUBLICATION_TIMING, STORY_PUBLICATION_REQUIREMENT_TIMING, STORY_LOCAL_TOOL_TIMING, STORY_REVIEW_TIMING, resolveDesignExtensionBindings, runDesignExtensionAction } from './design-extension-action';
import { releaseLock, tryAcquireLock } from './goal-run-lock';
import { managedDshPreflightDetail } from './invocation-completion';
import { capturePhaseInvocationSnapshot, diffPhaseInvocationSnapshots, phaseWriteWindows } from './phase-write-boundary';
import type { DesignRepairInvocationGuard, DesignRepairInvokeOutcome } from './design-repair-unattended';
import { stableStringify } from './evidence-bytes';
import { selectBlueprintRequestContent } from './blueprint-skill-projection';
import type { RequestIntake } from './request-intake';
import type { ExternalDesignSource } from './design-source-acquisition';
import type { ExtensionBinding } from './types';
import { designIntentHasUnquotedToken, namedRequestPaths } from './request-intake';
import { workUnitExtensionControlRoot, workUnitWriteDisposition, type PhaseWriteBoundaryResolution } from './repair-responsibility';
import { collectStoryDraft, resolveStoryWriteScope, storyArchiveAttachments, storyDraftFileIdentities, storyReadyReply, storyRequiresArchiveReferenceEvidence, type StoryDraft, type StoryWriteScope } from './story-publication-artifacts';
import type { StoryToolGrant } from './goal-phase-executor';
import type { SessionExecutionRequest } from './session-execution-handoff';
import { currentPublicationResponse, parsePublicationVerdict, publicationEvidenceCurrent, publicationInvocationEvidence, publicationResponseEvidence,
  type PublicationFeedback, type PublicationFinding, type PublicationInvocationOutcome, type PublicationResponse, type PublicationReview, type PublicationVerdict } from './story-publication-review';
export type { PublicationFeedback, PublicationFinding, PublicationInvocationOutcome, PublicationResponse, PublicationReview } from './story-publication-review';

export const DESIGN_PUBLICATION_AUTHOR = 'design-publication-author';
export const DESIGN_PUBLICATION_VERIFIER = 'design-publication-verifier';

type Mode = 'none' | 'local' | 'archive';
type RemoteVersion = { revision: string; sha256: string };
type Document = { path: string; sha256: string };
type Design = { kind: 'compact' | 'full'; revision: number; sha256: string; review_sha256?: string };
type PublicationBasis = { kind: 'trivial' | 'compact' | 'full'; sha256: string; design?: Omit<Design, 'kind'>; acceptance_ids?: string[] };
type RuleReference = { path: string; sha256: string };
interface PublicationDecision {
  input_sha256: string;
  rule: null | { plugin: string; binding: string; version: string; manifest_sha256: string; script_sha256: string; required: boolean; review_required: boolean; reason: string; rule_refs: RuleReference[] };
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
  output_root?: string;
  draft?: StoryDraft;
  feedback?: PublicationFeedback;
  review?: PublicationReview;
  pending?: { payload: ArchivePayload; receipt: string; plugin: string; authorization: string; archive_binding: string; requires_reference_evidence?: true; correction?: string };
  success?: NonNullable<PublicationState['pending']>;
  applied_correction?: string;
  construction_released?: { authorization: string };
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

function nextCommand(input: DesignPublicationRequest): string {
  return `npm run check:component-blueprint -- --project-root ${JSON.stringify(input.projectRoot)} --blueprint ${JSON.stringify(input.blueprintId)} --request-file ${JSON.stringify(input.requestFile)} --deliver-publication${input.beforeConstruction ? ' --publication-before-construction' : ''} --json`;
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

function readOriginal(input: DesignPublicationRequest) {
  const requestFile = realProjectPath(input.projectRoot, input.requestFile, '原设计请求');
  if (!fs.existsSync(requestFile)) return undefined;
  const carrier = readObject(requestFile);
  if (typeof carrier.design_target === 'string' && carrier.design_target !== relative(input.projectRoot, componentBlueprintPath(input.projectRoot, input.blueprintId))
    || typeof carrier.origin_request === 'string' && readObject(realProjectPath(input.projectRoot, carrier.origin_request, '原 Goal')).feature !== input.blueprintId) {
    throw new Error('本单出版入口与原请求主体不一致。');
  }
  const prepared = prepareDesignRequest({ ...input, sessionRef: undefined, userDeadlineAt: input.deadline, readonly: true });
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

function publicationDecisionInput(input: DesignPublicationRequest, original: Original, candidates: ExtensionBinding[]) {
  const { prepared, intent, source } = original;
  const intake = prepared.intake!;
  const requested = intent?.publication ?? 'unspecified';
  const root = input.projectRoot;
  const fileHashes = (files: string[]) => [...new Set(files)].map(ref => {
    const file = realProjectPath(root, ref.split('#', 1)[0], 'Story 规则输入');
    return [ref, sha(fileData(file))];
  });
  const payload = { project_root: root, request_file: relative(root, original.requestFile), subject_id: input.blueprintId,
    ...(source ? { source: { plugin_id: source.plugin_id, locator: source.locator } } : {}),
    scale: intake.policy.selected, targets: [...new Set(intake.targets)].sort(), ...(intake.control.fixed ? { fixed_scale: intake.control.fixed } : {}),
    intent: { publication: requested, ...(intent?.review_required ? { review_required: true } : {}), ...(intent?.design_only ? { design_only: true } : {}) },
    user_messages: originalUsers(prepared), source_refs: [...new Set([...prepared.sourceRefs, ...prepared.publicationSourceRefs ?? []])], material_sources: prepared.materialSources ?? [] };
  const refHashes = (rule: PublicationDecision['rule']) => rule?.rule_refs.map(ref => {
    try { return { path: ref.path, sha256: sha(fileData(realProjectPath(root, ref.path.split('#', 1)[0], 'Story 规则原件'))) }; }
    catch { return { path: ref.path, sha256: '' }; }
  }) ?? [];
  const bindingKeys = candidates.map(binding => ({ plugin: binding.ability, id: binding.id, enabled: binding.enabled,
    ref: binding.ref, script: binding.absPath && fs.existsSync(binding.absPath) ? sha(fileData(binding.absPath)) : null,
    manifest: fs.existsSync(path.join(binding.rootDir, 'manifest.yaml')) ? sha(fileData(path.join(binding.rootDir, 'manifest.yaml'))) : null }));
  const fingerprint = (refs: RuleReference[]) => sha(stableStringify({ payload, sources: fileHashes([...payload.source_refs, ...payload.material_sources]),
    bindings: bindingKeys, refs }));
  return { requested, payload, fingerprint, refHashes };
}

async function decidePublication(input: DesignPublicationRequest, original: Original, state: PublicationState, candidates: ExtensionBinding[]): Promise<PublicationDecision | undefined> {
  const { prepared, intent, source } = original;
  const intake = prepared.intake;
  if (!intake || intake.control.exempt || intent?.source_only) return undefined;
  const { requested, payload, fingerprint, refHashes } = publicationDecisionInput(input, original, candidates);
  const mode: Mode = requested === 'archive' || requested === 'local' ? requested : 'none';
  const selected = candidates.length === 1 ? candidates[0] : undefined;
  const root = input.projectRoot;
  const old = state.decision;
  const inputHash = fingerprint(refHashes(old?.rule ?? null));
  if (old && old.input_sha256 === inputHash && (!old.reason || old.reason.startsWith('本单明确不要稿'))) return old;
  const result: PublicationDecision = { input_sha256: inputHash, mode, review_required: intent?.review_required === true, rule: null };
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
    || typeof response.reason !== 'string' || !response.reason.trim() || !Array.isArray(response.rule_refs)
    || !response.rule_refs.length || !response.rule_refs.every(ref => typeof ref === 'string' && ref.trim())) {
    return problem('Story 规则结果或出处不完整。', '由扩展维护方修复实际规则的输出后续办。');
  }
  try {
    const refs = response.rule_refs.map(ref => ruleReference(root, selected, ref as string));
    const manifest = fileData(path.join(selected.rootDir, 'manifest.yaml'));
    const version = asRecord(YAML.parse(manifest.toString('utf8')))?.version;
    if (typeof version !== 'string' || !version.trim()) throw new Error('本单规则提供方版本不可核实。');
    result.input_sha256 = fingerprint(refs);
    result.rule = { plugin: selected.ability, binding: selected.id, version, manifest_sha256: sha(manifest), script_sha256: sha(fileData(selected.absPath)), required: response.required,
      review_required: response.review_required, reason: response.reason, rule_refs: refs };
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
  (NonNullable<ReturnType<typeof designPublicationSummary>> & { bindings_ready: boolean; reason?: string; command?: string; construction_command?: string; output_root?: string; document?: string }) | undefined {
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
  const selection = selectBindings(input, selected.mode, original.source, state?.decision?.rule?.plugin, original.prepared);
  const output = publicationOutputRoot(input, original, state ?? {});
  return { ...selected, bindings_ready: selection.ready, command: nextCommand(input), ...construction,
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

function publicationBasis(input: DesignPublicationRequest, original: Original, writeReview = true) {
  const root = input.projectRoot;
  const prepared = original.prepared;
  const requestFile = relative(root, original.requestFile);
  const originalPaths = [...new Set([...prepared.sourceRefs.map(ref => ref.split('#', 1)[0]),
    ...prepared.publicationSourceRefs ?? [], ...original.source?.material_sources ?? [],
    ...(original.source?.materialization ? [original.source.materialization] : [])])];
  const targets = prepared.intake?.targets ?? [];
  const selected = prepared.intake?.policy.selected;
  if (selected === 'trivial' && prepared.intake?.design_intent?.design_only) throw new Error('原请求固定为特别简单，同时明确需要正式设计；须沿原请求澄清。');
  const formal = selected === 'trivial' ? undefined : designBasis(input, original, writeReview);
  const kind = formal?.design.kind ?? 'trivial';
  const sources = [...new Set([requestFile, ...originalPaths, ...(formal ? [relative(root, formal.blueprintPath), relative(root, formal.review)] : [])])];
  const hashInput = (file: string) => {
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
  return { basis, sources: [...new Set([...sources, ...(kind === 'trivial' ? targets : [])])], targets, acceptanceIds: formal?.acceptanceIds };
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
  const paths = new Map<string, 'excluded' | 'only'>();
  for (const user of originalUsers(original.prepared)) for (const [file, value] of namedRequestPaths(root, user.text)) {
    if (value.write) paths.set(file, value.write);
  }
  return { excluded: [...paths].filter(([, role]) => role === 'excluded').map(([file]) => file),
    only: [...paths].filter(([file, role]) => role === 'only' && isInsideProjectRoot(outputRoot, path.resolve(root, file))).map(([file]) => file) };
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

function publicationFeedback(role: PublicationFeedback['role'], target: PublicationFeedback['target'], scope_sha256: string,
  findings: PublicationFinding[], evidence: NonNullable<ReturnType<typeof publicationInvocationEvidence>>): PublicationFeedback {
  const { invoke_id, ...reference } = evidence;
  return { feedback_invoke_id: invoke_id, role, target, scope_sha256, findings, ...reference };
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

function storyReviewScope(root: string, draft: StoryDraft, knowledge: ExtensionBinding, feedback?: PublicationFeedback) {
  const locations = [...new Set(draft.view_paths)].sort();
  const views = locations.map(file => {
    try { return { path: file, sha256: sha(fileData(realProjectPath(root, file, 'Story 查看入口'))) }; }
    catch { return { path: file, sha256: null }; }
  });
  const response = currentPublicationResponse(root, feedback);
  const knowledgePath = relative(root, knowledge.absPath!);
  const scope_sha256 = sha(stableStringify({ basis: draft.basis, document: draft.document, resources: draft.resources, editor_sources: draft.editor_sources,
    views, knowledge: { plugin: knowledge.ability, binding: knowledge.id, sha256: sha(fileData(knowledge.absPath!)) },
    ...(response ? { explanation: response.explanation, facts: feedback?.response_evidence } : {}) }));
  const actualViews = views.filter((view): view is { path: string; sha256: string } => view.sha256 !== null);
  return { scope_sha256, knowledgePath, views, actualViews };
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

export function readPublicationCompletion(input: DesignPublicationRequest): { required: boolean; complete: boolean; result?: DesignPublicationResult } {
  const optional = { required: false, complete: true };
  const pending = (result?: DesignPublicationResult) => ({ required: true, complete: false, result });
  let state: PublicationState = {};
  try {
    const root = input.projectRoot;
    const file = realProjectPath(root, input.requestFile, '原设计请求');
    if (!fs.existsSync(file)) return optional;
    const stateFile = publicationRecord(root, file);
    state = readPublicationState(stateFile);
    const original = readOriginal(input);
    if (!original || original.prepared.originGap) return state.decision?.mode && state.decision.mode !== 'none' ? pending() : optional;
    if (!original.prepared.intake || original.prepared.intake.control.exempt || original.intent?.source_only) return optional;
    const selected = designPublicationSummary(original.prepared, state.decision);
    if (!selected) return optional;
    const mode = selected.mode;
    if (selected.reason) return pending(waiting(input, selected.reason, selected.unlock_condition ?? '核本单出版决定。'));
    if (mode !== 'none' && state.feedback && !state.feedback.closed) {
      const response = currentPublicationResponse(root, state.feedback);
      const repeatedOwnerProblem = state.feedback.target === 'owner' && response && response.feedback_invoke_id !== state.feedback.feedback_invoke_id;
      return pending(feedbackResult(input, state.feedback, state.feedback.target === 'owner' && !response ? 'needs_owner' : 'waiting',
        repeatedOwnerProblem ? 'no_progress_guard: 当前仍是已查证但未解决的同一问题，需要新增实际事实。' : undefined));
    }
    if (mode !== 'none' && !state.draft) return pending();
    const candidates = ruleCandidates(input, original.prepared);
    if (!state.decision && candidates.length) return pending();
    if (state.decision) {
      const { fingerprint, refHashes } = publicationDecisionInput(input, original, candidates);
      if (fingerprint(refHashes(state.decision.rule)) !== state.decision.input_sha256) return pending();
    }
    if (mode === 'none') return optional;
    if (state.feedback?.response && !currentPublicationResponse(root, state.feedback)) return pending();
    const choice = selectBindings(input, mode, original.source, state.decision?.rule?.plugin, original.prepared);
    if (!choice.ready || !choice.knowledge?.absPath || !choice.knowledge.document) return pending();
    const current = publicationBasis(input, original, false);
    const outputRoot = publicationOutputRoot(input, original, state);
    const rulePaths = state.decision?.rule?.rule_refs.map(ref => ref.path.split('#', 1)[0]) ?? [];
    const response = currentPublicationResponse(root, state.feedback);
    const sources = [...new Set([...current.sources, relative(root, choice.knowledge.absPath), ...rulePaths, ...response?.evidence_refs.map(ref => ref.split('#', 1)[0]) ?? []])];
    const protectedInputs = [relative(root, stateFile), ...[state.pending?.receipt, state.success?.receipt].filter((value): value is string => !!value)];
    const restrictions = publicationPathRestrictions(root, outputRoot, original);
    const scope = resolveStoryWriteScope(root, outputRoot, choice.knowledge, DESIGN_PUBLICATION_AUTHOR, sources, restrictions.excluded, restrictions.only, protectedInputs);
    const basis = publicationDraftBasis(input, original, mode, state.decision, scope);
    if (!state.draft || !currentStoryDraft(scope, basis, state.draft)) return pending();
    if (selected.review_required) {
      const knowledge = reviewKnowledge(input, choice.knowledge.ability);
      if (!knowledge || state.review?.verdict.status !== 'ready' || !publicationEvidenceCurrent(root, state.review)
        || state.review.scope_sha256 !== storyReviewScope(root, state.draft, knowledge, state.feedback).scope_sha256) return pending();
    }
    if (mode === 'local') return { required: true, complete: true, result: { status: 'local', document: scope.document } };
    if (!choice.action || !state.success || state.pending || original.intent?.publication !== 'archive'
      || !matchesArchiveTarget(state.success, input, original.source) || state.success.archive_binding !== archiveBindingIdentity(choice.action)
      || !sameRemoteContent(state.success.payload, state.draft) || !readReceipt(root, state.success)
      || original.intent.archive_override && (original.intent.archive_evidence ?? original.intent.evidence).user_id !== state.applied_correction) return pending();
    return { required: true, complete: true, result: { status: 'archived', document: scope.document, receipt: state.success.receipt } };
  } catch { return state.decision && state.decision.mode !== 'none' ? pending() : optional; }
}

function reviewGuard(input: DesignPublicationRequest, scope: StoryWriteScope, draft: StoryDraft,
  material: ReturnType<typeof storyReviewScope>, protectedInputs: string[], runtimeDir?: string, resumeInvocationId?: string): PublicationInvocationGuard {
  const root = input.projectRoot;
  const requestDir = relative(root, path.dirname(path.resolve(root, input.requestFile)));
  const imageInputs = [...draft.resources, ...material.actualViews].filter(file => /\.(?:png|jpe?g|webp|gif)$/i.test(file.path));
  const inputs = [...new Set([...scope.sources, ...protectedInputs, material.knowledgePath, draft.document.path,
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
  return { resolution, options, pre, storyScope: scope, runtimeDir, ...(storyTools ? { storyTools, storyPublicationOwner } : {}) };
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
    const relevant = (snapshot: typeof guard.pre) => snapshot.entries.filter(entry => workUnitWriteDisposition(guard.resolution, entry.path, guard.options) === 'allowed'
      || guard.resolution.immutableInputPaths?.some(file => isInsideProjectRoot(path.resolve(root, file), path.resolve(root, entry.path))));
    if (!equal(relevant(guard.pre), relevant(outcome.postSnapshot))) return false;
    if (guard.resolution.executionRole === 'verifier') return !!parsePublicationVerdict(outcome.output, 'verifier')
      && !!publicationInvocationEvidence(root, DESIGN_PUBLICATION_VERIFIER, outcome, guard.runtimeDir, true);
    if (parsePublicationVerdict(outcome.output, 'author')) return !!publicationInvocationEvidence(root, DESIGN_PUBLICATION_AUTHOR, outcome, guard.runtimeDir);
    const ready = storyReadyReply(outcome.output);
    if (!ready) return false;
    const draft = collectStoryDraft(guard.storyScope, '', ready, outcome.invokeId, publicationScratch(guard, outcome));
    return storyDraftFileIdentities(root, draft)
      .every(file => outcome.postSnapshot!.entries.some(entry => entry.path === file.path && entry.kind === 'file' && entry.sha256 === file.sha256));
  } catch { return false; }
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
      const reviewedScopes = new Set<string>();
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
        if (decision && !equal(state.decision, decision)) { state.decision = decision; saveState(stateFile, state); }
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
          state.feedback.target = 'owner';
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
        const current = publicationBasis(input, original);
        const outputRoot = publicationOutputRoot(input, original, state);
        const requestFile = relative(root, original.requestFile);
        const { source } = original;
        const knowledgePath = relative(root, knowledge.absPath);
        const rulePaths = decision?.rule?.rule_refs.map(ref => ref.path.split('#', 1)[0]) ?? [];
        const responsePaths = response?.evidence_refs.map(ref => ref.split('#', 1)[0]) ?? [];
        const sources = [...new Set([...current.sources, knowledgePath, ...rulePaths, ...responsePaths])];
        const protectedInputs = [relative(root, stateFile), ...[state.pending?.receipt, state.success?.receipt].filter((file): file is string => !!file)];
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
              || !state.draft || !currentStoryDraft(scope, basis, state.draft) || !equal(pending.payload.document, state.draft.document)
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

        const authorFeedback = !!activeFeedback && (activeFeedback.target === 'author' || activeFeedback.target === 'owner' && !!response);
        if (authorFeedback || !currentStoryDraft(scope, basis, state.draft)) {
          const guard = publicationWriteGuard(input, scope, protectedInputs, restrictions.excluded, runtimeDir, storyTools, lock.ownerId);
          guard.resumeInvocationId = activeFeedback?.role === 'author' ? activeFeedback.feedback_invoke_id : state.draft?.author_invocation;
          if (guard.pre.failureReason) return waiting(input, '写作前的授权文件范围不可核实。', '恢复本单材料的可读性后重试。');
          const writable = scope.declarations.length ? `本单获准写入：${documentPath}\n${scope.declarations.map(item => `- ${item.path}${item.match === 'directory' ? '/' : ''}（${item.purpose}，${item.delivery}${item.required || item.delivery === 'archive' && item.match === 'exact' ? '，必需' : ''}${item.editor_source_required ? '，须交唯一实际编辑源关系' : ''}）`).join('\n')}` : `唯一可写文件：${documentPath}`;
          const instruction = [`你是本单专用业务 Story 写作者。${writable}。正式输入摘要：${basis}。`,
            `先完整读取包的业务写作指引：${knowledgePath}。使用其模板和文体。`,
            `原请求、设计及已核实材料：\n${sources.filter(file => file !== knowledgePath).map(file => '- ' + file).join('\n')}`,
            ...feedbackMaterial(root, state.feedback),
            ...(authorFeedback ? ['本单原作者已收到上述实际差距或查证事实。可在现有写域内修稿、修图或据原件澄清。正式依据/工程范围的问题须给原责任方处理，不伪造全部完成；缺证只能说明真实缺口。'] : []),
            ...(storyTools ? [`本单已获准的本地工具绑定：${storyTools.bindings.map(tool => `${tool.id}（${tool.ref}）`).join('、')}。DSH 使用 story_tool(binding_id,input,output)，路径为宿主相对路径（单项或数组）；其他已获准命令的客户端按写作知识调用同一具体离线工具。核实际输出及显示，可在同次写作内自主修正。临时查看仅使用本调用核准的 scratch，不写入正式成果。`] : []),
            ...(current.acceptanceIds ? ['本单正式绑定的验收编号：' + current.acceptanceIds.join('、')] : []),
            ...(current.basis.kind === 'trivial' ? [`本单为特别简单的真实修改，无正式蓝图或 CU。核实原话、当前目标${current.targets.length ? '：' + current.targets.join('、') : '及已知文件'}，区分已实现/已验证事实与预期。${authorize === 'construction' ? '施工前只能描述预期。' : '按当前实际目标核实结果；原有正确稿可直接保留。'}`] : []),
            '以本单实际依据与原请求写清业务目标、场景条件、用户可见结果、异常、恢复、验收和必要上线约束。未核完整的信息照实说明。',
            ...(scope.declarations.length ? ['正文和必要资源已实际就绪后，最终回报 JSON {"status":"ready","document":"<项目相对正文>","resources":["<实际正式资源>"],"editor_sources":[{"resource":"<实际成果>","source":"<唯一编辑源>"}],"view_paths":["<已有实际查看入口>"]}。标记需要编辑源的每份实际正式资源都须提供其唯一真实编辑源关系（可指正文内嵌源）。核对正式声明、实际引用和已产生文件；应传成员和名字由宿主声明决定。'] : ['正文及必需事实确实准备好后，最终回报 JSON {"status":"ready"}。']),
            '若发现需要原请求责任方处理的问题，可保留已有半稿，最终回报 JSON {"status":"needs_owner","findings":[{"kind":"counterexample","problem":"具体问题与实际影响","evidence":["原话/正式依据/可核原件路径"],"close_condition":"继续写作前需解决的问题或补充事实"}]}。缺实际证据时可用 kind:missing_evidence。',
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
              next.response = response;
              next.response_evidence = activeFeedback.response_evidence;
            }
            state.feedback = next;
            delete state.draft;
            saveState(stateFile, state);
            if (repeated) return feedbackResult(input, next, 'waiting', 'no_progress_guard: 已交回实际处理说明，原作者仍遇到同一未解决问题。');
            return feedbackResult(input, next, 'needs_owner');
          }
          const ready = storyReadyReply(outcome.output);
          if (!ready) return waiting(input, '本单作者尚未交回明确的成稿结果。', '保留已完成实物，沿原请求补交唯一完整 ready 或 needs_owner JSON 对象；可在末尾唯一 JSON 围栏前附说明。');
          let draft: StoryDraft;
          try { draft = collectStoryDraft(scope, basis, ready, outcome.invokeId, publicationScratch(guard, outcome)); }
          catch (error) { return waiting(input, (error as Error).message, '按当前原请求补足实际正文、资源及引用后继续。'); }
          if (!storyDraftFileIdentities(root, draft).every(file => outcome.postSnapshot?.entries.some(entry => entry.path === file.path && entry.kind === 'file' && entry.sha256 === file.sha256))
            || currentBasis() !== basis) return waiting(input, '本单实际成果或成文期间正式输入变化。', '按当前正式依据确认本单当前稿件和实际资源。');
          state.draft = draft;
          if (state.feedback && !state.feedback.closed && authorFeedback) {
            if (decision?.review_required) state.feedback.target = 'verifier';
            else state.feedback.closed = true;
          }
          saveState(stateFile, state);
        }
        const draft = state.draft!;
        const { document } = draft;
        if (decision?.review_required) {
          const knowledgeForReview = reviewKnowledge(input, knowledge.ability);
          if (!knowledgeForReview) return waiting(input, '本单需要独立审读，已采用提供方的审读知识不可用或不唯一。', '恢复同包实际 story.review@1 审读知识后续办。');
          const material = storyReviewScope(root, draft, knowledgeForReview, state.feedback);
          const previous = state.review;
          const reusable = previous?.scope_sha256 === material.scope_sha256 && previous.verdict.status === 'ready' && publicationEvidenceCurrent(root, previous);
          if (!reusable) {
            if (previous?.scope_sha256 === material.scope_sha256 && previous.verdict.status === 'needs_owner'
              && state.feedback?.target === 'verifier' && !state.feedback.closed && !reviewedScopes.has(material.scope_sha256)) {
              // 已交给原作者处理但案物和事实完全未变，继续原有反例需新的实际事实。
              return feedbackResult(input, state.feedback, 'waiting', 'no_progress_guard: 原作者处理后仍是已有反例的同版整稿，当前尚无新事实。');
            }
            if (!verifier) return waiting(input, '本单当前业务稿尚缺适用独立审读结论。', '接回本单当前正文的独立审读并取得适用结论。');
            if (reviewedScopes.has(material.scope_sha256) && state.feedback) return feedbackResult(input, state.feedback, 'waiting', 'no_progress_guard: 当前同版整稿尚有未解决反例。');
            reviewedScopes.add(material.scope_sha256);
            const guard = reviewGuard(input, scope, draft, material, protectedInputs, runtimeDir, previous?.invoke_id);
            if (guard.pre.failureReason) return waiting(input, '本单独立审读输入暂不可核实。', '恢复实际同版正文、资源或可读依据后续办。');
            const instruction = ['你是本单专用独立 Story 审读者。当前仅有只读权限，直接核原始请求和当前实际整稿，不由作者或其委派签收。',
              `当前审读对象与依据摘要：${material.scope_sha256}。先读审读知识 ${material.knowledgePath}。`,
              `原始业务、设计与已核事实原件：\n${sources.map(file => '- ' + file).join('\n')}`,
              `实际正文 ${draft.document.path}，必要正式资源、编辑源及当前查看入口：\n${JSON.stringify({ document: draft.document, resources: draft.resources, editor_sources: draft.editor_sources, views: material.views })}`,
              ...feedbackMaterial(root, state.feedback),
              '核对业务含义、实际显示、事实与预期及授权范围。图义须取真实显示或可靠查看方式；只有图源文字、工具成功或摘要相符不足以证明实际图义。',
              '全部满足返回 JSON {"status":"ready","findings":[]}。有具体反例返回 {"status":"needs_owner","findings":[{"kind":"counterexample","problem":"实际差距及后果","evidence":["实际原件或当前稿位置"],"close_condition":"怎样才算修好"}]}。只有缺必需证明时返回 {"status":"waiting","findings":[{"kind":"missing_evidence","problem":"缺哪份证据与当前所见","evidence":["原件位置"],"close_condition":"如何取得必要证明"}]}。混合同时一次交齐。不得修改正文、图形、设计、证据、状态或回执。'].join('\n\n');
            guard.material = [instruction, { story_review: { scope_sha256: material.scope_sha256, draft, sources, review_knowledge: material.knowledgePath, views: material.views } }];
            const outcome = await verifier(instruction, guard, input.deadline);
            if (outcome.handoff) return { status: 'handoff' };
            if (!outcome.ok && (!outcome.preSnapshot || !outcome.postSnapshot)) return publicationInvocationWaiting(input, outcome, true);
            const violation = checkHandback(outcome, guard);
            if (violation) return waiting(input, violation, '恢复被改动的当前受验原件并接回独立读者。', 'human');
            if (!outcome.ok) return publicationInvocationWaiting(input, outcome, true);
            const verdict = parsePublicationVerdict(outcome.output, 'verifier');
            const evidence = publicationInvocationEvidence(root, DESIGN_PUBLICATION_VERIFIER, outcome, runtimeDir, true);
            if (!verdict || !evidence) return waiting(input, '本单独立审读的实际身份、报告或业务结论不可核实。', '保留现稿，恢复准确独立调用并交回唯一完整 status/findings JSON；可在末尾唯一 JSON 围栏前附说明。');
            const selectedReview = reviewKnowledge(input, knowledge.ability);
            if (currentBasis() !== basis || !currentStoryDraft(scope, basis, draft) || !selectedReview
              || storyReviewScope(root, draft, selectedReview, state.feedback).scope_sha256 !== material.scope_sha256) {
              return waiting(input, '独立审读期间本单实际稿件或有效依据已变化。', '重新核对当前同版实物并继续独立审读。');
            }
            state.review = { ...evidence, scope_sha256: material.scope_sha256, verdict };
            if (verdict.status === 'ready') {
              if (state.feedback && !state.feedback.closed) state.feedback.closed = true;
              saveState(stateFile, state);
            } else {
              const previousFeedback = state.feedback;
              state.feedback = publicationFeedback('verifier', verdict.status === 'waiting' ? 'verifier' : 'author', material.scope_sha256, verdict.findings, evidence);
              // The actual response remains applicable to this same unclosed evidence gap or counterexample.
              if (previousFeedback?.response && currentPublicationResponse(root, previousFeedback)) {
                state.feedback.response = previousFeedback.response;
                state.feedback.response_evidence = previousFeedback.response_evidence;
              }
              saveState(stateFile, state);
              if (verdict.status === 'waiting') return feedbackResult(input, state.feedback, 'waiting');
              continue;
            }
          } else if (state.feedback && !state.feedback.closed) {
            state.feedback.closed = true;
            saveState(stateFile, state);
          }
        }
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
