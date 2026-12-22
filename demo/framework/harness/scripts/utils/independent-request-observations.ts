import * as fs from 'fs';
import * as path from 'path';
import { createHash } from 'crypto';
import { readDesignGoalOrigin } from './automatic-request';
import { stableAddressIndex } from './blueprint-addressing';
import { resolveCurrentScopeSource } from './blueprint-requirement-traceability';
import { blueprintReviewPath } from './blueprint-review-materialization';
import { collectBlueprintReviewInputs } from './blueprint-review-inputs';
import { loadCanonicalBlueprint } from './component-blueprint-path';
import { blueprintRefAddress, type ChangeUnitArtifact } from './change-unit-model';
import { asRecord, asRecords, nonEmptyString, type BlueprintRecord } from './component-blueprint-model';
import { namedRequestPaths, resolveRequirementReferenceImages, resolveRequestSourceFile, REQUIREMENT_DOC_MAX_BYTES, type RequestIntake } from './request-intake';
import { externalEngineeringImageAllowed } from './design-source-acquisition';
import type { VerifiedScopeUserControlSource } from './execution-scope';
import type { InitialDesignGoalManifest } from './goal-manifest';
import { loadAuthoritativeEvents } from './goal-runner-phase';
import { invocationCompleted } from './invocation-completion';
import { createCodexTerminalScanner, extractProviderFinalText, extractProviderSessionId, resolveTerminalEventParser } from './codex-terminal-events';
import { modelMismatchInEvents } from './adapter-model';
import { supportsProviderSessionResume } from './agent-invoke';
import { stableStringify } from './evidence-bytes';
import { acceptedSessionReport, readExecutionRequestOriginal, readHandoffMaterial, readIndependentProcessOutcome, verifiedReadonlyReturn } from './session-execution-handoff';
import { resolveProbeFrameworkRoot } from '../../repo-layout';
import { designVerifierKnowledgePhases, readExtensionVerifierKnowledge, sameExtensionVerifierKnowledge } from './extension-runtime';
import { readSignedExtensionVerifierKnowledge, renderExtensionVerifierKnowledge } from './knowledge-context';

export const REQUEST_EXPECTATIONS_PHASE = 'initial-design-expectations';
export const DESIGN_COMPARISON_PHASE = 'initial-design-comparison';

export interface IndependentRequestExpectation {
  source_ref: string;
  initial_state: string;
  action: string;
  expected_result: string;
  close_condition: string;
  /** Exact user clauses or identifiable reference-image objects that must each be checked. */
  source_requirements?: string[];
  /** Exact parts of the observation conditions introduced by the independent reader. */
  model_assumptions?: string[];
}

export interface RequestSource {
  source_ref: string;
  sha256?: string;
  text?: string;
  missing?: true;
  /** A verified user follow-up associated with the same original request. */
  continuation?: true;
}

const sourceBinding = (source: RequestSource): string => stableStringify([source.source_ref, source.sha256]);

export function continuationSourceBindings(sources: readonly RequestSource[]): string[] {
  return sources.filter(source => source.continuation).map(sourceBinding);
}

export interface ContinuationImpact {
  source_ref: string;
  affected_expectations: number[];
}

export function applicableContinuationSources(sources: readonly RequestSource[], impacts: readonly ContinuationImpact[], numbers: readonly number[]): RequestSource[] {
  if (!numbers.length) return [];
  return sources.filter(source => {
    if (!source.continuation) return false;
    const impact = impacts.find(item => item.source_ref === source.source_ref);
    return !impact || impact.affected_expectations.some(number => numbers.includes(number));
  });
}

export function sourcesForIssuedUserBindings(sources: readonly RequestSource[], bindings: unknown): RequestSource[] {
  const accepted = new Set(Array.isArray(bindings) ? bindings : []);
  return sources.filter(source => !source.continuation || accepted.has(sourceBinding(source)));
}

function nativeFile(ref: string): string {
  const file = path.normalize(ref.slice(0, ref.lastIndexOf('#')));
  return process.platform === 'win32' ? file.toLowerCase() : file;
}

function containsRequestSupplement(text: string, intake: RequestIntake): boolean {
  const message = text.trim();
  const action = message.split(intake.user.id).join('').replace(/[。！!\s]+$/u, '').trim();
  // A transport request adds no business source. This only recognizes a whole-message continuation, never a clause in a ruling.
  return message !== intake.user.text.trim() && !/^(?:请\s*)?(?:(?:继续|接着|恢复|重试|补跑)\s*(?:原(?:请求|任务|运行|run)|本(?:次|轮)?(?:请求|任务)|当前(?:请求|任务)|做|跑|执行|推进|验收|交付|施工)?|(?:please\s+)?(?:continue|resume)(?:\s+(?:the\s+)?(?:original|current)?\s*(?:request|task|run))?)$/iu.test(action);
}

export function isRelatedUserContinuation(intake: RequestIntake | undefined, source: VerifiedScopeUserControlSource): boolean {
  return !!intake && intake.user_control_verified !== false && source.user.id !== intake.user.id
    && nativeFile(source.session_ref) === nativeFile(intake.session_ref)
    && !!intake.user_messages?.some(message => message.id === source.user.id && message.text === source.user.text)
    && containsRequestSupplement(source.user.text, intake);
}

export function requestSourceFiles(projectRoot: string, sources: readonly RequestSource[]): string[] {
  return [...new Set(sources.flatMap(source => {
    const file = source.source_ref.split('#', 1)[0];
    if (source.missing || path.isAbsolute(file)) return [];
    try { return fs.existsSync(resolveRequestSourceFile(projectRoot, file)) ? [file] : []; } catch { return []; }
  }))];
}

export function requestImageInputs(sources: readonly RequestSource[]) {
  return sources.flatMap(source => !source.missing && source.sha256 && /\.(?:png|jpe?g|gif|webp|bmp|svg)$/iu.test(source.source_ref)
    ? [{ path: source.source_ref, sha256: source.sha256.replace(/^sha256:/u, '') }] : []);
}

export interface IndependentRequestExpectations {
  items: IndependentRequestExpectation[];
  interpretations: string[];
  sources: RequestSource[];
  invokeId: string;
  providerSessionId: string;
  pendingUserSources?: string[];
  /** Readback diagnostics for optional source excerpts, indexed by the original criterion. */
  conditionProblems?: ReadonlyMap<number, string>;
}

type ExpectationOwner = 'combination' | 'unassigned' | { change_unit_id: string };

export interface DesignKnowledgeFinding {
  knowledge_ref: { path: string; sha256: string };
  design_ref: string;
  difference: string;
  close_condition: string;
}

export interface IndependentDesignComparison {
  ownership: Array<{ expectation: number; owner: ExpectationOwner }>;
  findings: Array<{ expectation: number; design_ref: string; difference: string; close_condition: string }>;
  knowledgeCurrent: boolean;
  knowledgeFindings: DesignKnowledgeFinding[];
  invokeId: string;
  providerSessionId?: string;
  corrections?: ExpectationCorrection[];
  pendingUserSources?: string[];
  correctionProblems?: string[];
  findingProblems?: string[];
  imageCorrectionProblems?: Array<{ expectation: number; source_ref: string; reason: string }>;
  continuationImpacts?: ContinuationImpact[];
}

export interface ExpectationCorrection extends IndependentRequestExpectation {
  expectation: number;
  source_anchor: string;
  reason: string;
  remove_model_assumptions?: string[];
  misread_condition?: string;
  /** Set by the reader from a verified source in the issued request, never from model output. */
  fromContinuation?: true;
  introducedUserConditions?: string[];
  supersededUserConditions?: string[];
}

export function remainingExpectationConditionProblems(problems: ReadonlyMap<number, string> | undefined,
  corrections: readonly ExpectationCorrection[]): ReadonlyMap<number, string> {
  const remaining = new Map(problems);
  for (const correction of corrections) {
    if (!correction.fromContinuation && correction.source_requirements?.length) remaining.delete(correction.expectation);
  }
  return remaining;
}

export function renderExpectationConditionProblems(problems: ReadonlyMap<number, string>, numbers: readonly number[]): string[] {
  const scoped = numbers.flatMap(number => {
    const problem = problems.get(number);
    return problem ? [`独立预期 ${number}：${problem}`] : [];
  });
  return scoped.length ? ['首次签发中的以下摘录尚未定位。原判据和已定位的用户条件继续有效。请核对列出的原件及实际参考图，保留真实限制。', ...scoped] : [];
}

export const interpretationGuidance: string = [
  '依据已签发的用户原文、参考图、有效裁决和用户明确要求遵守的规范。保留有出处的技术约束和用户要求的验证方式。产品技术约束写入判据，本次检查的验证方式由执行侧遵守。证据只能证明实际核到的事实。源码可证明实现，UT 可证明实跑断言。用户要求的是操作后的可见反馈时，须有该操作确已发生和界面实际响应的证据。仅凭已有状态、源码推断或逻辑 UT 仍缺证。关闭条件不能缩小用户要求的动作和结果。来源未限定的默认值、内部命名、实现形式和取证手段不能成为用户关闭条件。明确且能同时成立的条件都要保留，不能把附加条件当成例外。仅在来源支持不同结果时列替代读法，需要选择时采用来源依据更强的一支并说明依据。',
  '核对动作后的实际变化和后续处理采用的状态。若来源要求几个结果彼此对应，证据要能认出这些结果来自同一次操作。本应互不影响的结果仍按原约束核对。一个观察可证多项，相关观察可合用。能区分的原件可复用，观察不足可另选方法。对照和取证假设不增设产品要求，不能拼接不同读法。',
  '当前候选的有效证据须覆盖所有共同条件才判满足。有替代读法时，须证实共同条件和至少一支完整读法。共同条件有确证反例或所有有据读法均被排除即判反例。没有确证反例但仍缺必要观察时判缺证，例如只排除一支且其余仍缺证。actual 写已核事实和缺口。已有反例也要说清它违反的要求及同编号还未核到的独立结果。evidence 引原件。',
  '只用确属本请求的真实用户裁决订正受影响的原编号，引用裁决原件，保留其余共同条件。继续请求和转述不改变判据。',
].join('\n');

const candidateCommitmentGuidance = '本次运行方式、实际检查和收尾汇报由执行与交付侧负责。用户明确要求本次实际做的动作仍须按授权执行并如实交代。这些不得成为候选的关闭条件。用户要求产品自身执行操作或生成报告时，仍须签发可观察的产品行为和产物。';
const sourceConditionGuidance = '逐字摘录同一 source_ref 的文字要求，保留动作、否定、例外、数量和适用范围。不连续的原文分写为数组元素，章节只作定位。图上条件引实际图件并写可定位的对象和关系。解读和证据引用不得充作用户条件。';

const correctionInstructions = [
  candidateCommitmentGuidance,
  '同一独立方可用 corrections 订正误读或混入判据的实现假设。corrections 每项含 expectation（原编号）、source_ref、source_anchor、reason、initial_state、action、expected_result、close_condition、source_requirements（该项的可定位用户条件字符串数组，无可定位条件时可省略）。锚点逐字引原文或定位原图对象，reason 说明旧判据与来源的差异，实际观察写在 results.actual。',
  sourceConditionGuidance,
  '保留 source_requirements 中仍有效的条件，可补同来源遗漏。首次未登记条件时，先保持判据原样并补录。remove_model_assumptions 只填已标明且原来源允许撤回的推断原话。',
  '将误当用户要求的旧短语原样写入 misread_condition，以对应的原句或原图对象为 source_anchor，并列入 source_requirements。说明冲突。暂选另一支有据读法本身不构成误读。',
  '订正已登记的图上误读时，沿同一原图和编号，在 misread_condition 只摘实际读错的片段。用 source_anchor 写修正后的图上事实，在 source_requirements 的原条款内只替换该片段，两侧内容和其它条件原样保留。说明读错了什么，单纯重述不算订正。派生判据按修正事实更新，无需与旧图描述逐字相同。',
  '后到裁决使用该用户消息的 source_ref 和逐字 source_anchor。用户明确改口时，在 source_requirements 保留共同条件及其余有效裁决，只省略被这次明确替代的旧裁决条件。',
  '订正依据不足时，仍按原编号和现行条件核对候选，results 交回原件能证实的结论。',
].join('\n');

export const expectationCorrectionInstruction = correctionInstructions;

export function imageRequirementReplacement(previous: IndependentRequestExpectation, change: ExpectationCorrection) {
  const misread = change.misread_condition;
  if (!misread || change.source_ref !== previous.source_ref || change.fromContinuation
    || !imageReference.test(previous.source_ref.split('#', 1)[0])) return;
  const matches = previous.source_requirements?.filter(item => item.includes(misread));
  if (!matches?.length) return;
  const displaced = matches.filter(item => !change.source_requirements?.includes(item));
  const [original] = displaced;
  if (displaced.length !== 1 || original.indexOf(misread) !== original.lastIndexOf(misread)) {
    return `同图订正无法唯一定位旧误读 ${JSON.stringify(misread)}。请摘录能定位到原条款的具体片段。`;
  }
  if (change.source_anchor.replace(/\s+/gu, '') === misread.replace(/\s+/gu, '')) {
    return '同图订正须说明修正后的图上事实，不能重述旧误读。';
  }
  const revised = original.replace(misread, () => change.source_anchor);
  if (!change.source_requirements?.includes(revised)) {
    return `同图订正应只在旧条款中替换误读片段 ${JSON.stringify(misread)}。请在 source_requirements 中列入 ${JSON.stringify(revised)}，保留其余条件。`;
  }
  return { original, revised };
}

function resolveExpectationCorrection(previous: IndependentRequestExpectation, change: ExpectationCorrection): IndependentRequestExpectation | string {
  const { initial_state, action, expected_result, close_condition, remove_model_assumptions: removed = [] } = change;
  const priorRequirements = previous.source_requirements ?? [];
  if (change.source_ref !== previous.source_ref && !change.fromContinuation) return `订正须引用该编号的原始来源 ${previous.source_ref} 或本次已签发的真实用户补充。`;
  if (!priorRequirements.length && !change.fromContinuation) {
    const sameCriterion = change.source_ref === previous.source_ref && initial_state === previous.initial_state
      && action === previous.action && expected_result === previous.expected_result && close_condition === previous.close_condition;
    return sameCriterion && change.source_requirements?.length && !removed.length && !change.misread_condition
      ? { ...previous, source_requirements: change.source_requirements } : '此编号尚未登记原始用户条件。先补可定位的原话，并保持现行判据原文。';
  }
  const imageReplacement = imageRequirementReplacement(previous, change);
  if (typeof imageReplacement === 'string') return imageReplacement;
  const retained = priorRequirements.filter(requirement => requirement !== imageReplacement?.original
    && !change.supersededUserConditions?.includes(requirement));
  const sourceRequirements = [...new Set([...change.source_requirements ?? retained, ...change.fromContinuation ? [change.source_anchor] : []])];
  const omitted = retained.filter(requirement => !sourceRequirements.includes(requirement));
  if (omitted.length) return `漏列仍有效的用户条件 ${omitted.join('、')}。请保留这些条件。`;
  const assumptions = previous.model_assumptions ?? [];
  const unsupported = removed.filter(item => !assumptions.includes(item) || sourceRequirements.includes(item));
  if (unsupported.length) return `不能通过 remove_model_assumptions 删除 ${unsupported.join('、')}。这里仅可移除已登记且仍非用户条件的模型假设。`;
  const retainedAssumptions = assumptions.filter(item => !removed.includes(item));
  if (change.misread_condition && !imageReplacement && (!sourceRequirements.includes(change.source_anchor)
    || ![previous.initial_state, previous.action, previous.expected_result, previous.close_condition].some(text => text.includes(change.misread_condition!))
    || [initial_state, action, expected_result, close_condition].some(text => text.includes(change.misread_condition!))
    || retained.some(requirement => requirement.includes(change.misread_condition!)))) return 'misread_condition 须引用旧判据的错读原话，且不能移除仍有效的用户条件。';
  return { source_ref: previous.source_ref, initial_state, action, expected_result, close_condition,
    ...(sourceRequirements.length ? { source_requirements: sourceRequirements } : {}),
    ...(retainedAssumptions.length ? { model_assumptions: retainedAssumptions } : {}) };
}

export function expectationFromCorrection(previous: IndependentRequestExpectation, change: ExpectationCorrection): IndependentRequestExpectation | undefined {
  const resolved = resolveExpectationCorrection(previous, change);
  return typeof resolved === 'string' ? undefined : resolved;
}

function suppliedStrings(value: unknown): string[] | undefined {
  return Array.isArray(value) && value.every(nonEmptyString) ? [...new Set(value.map(item => item.trim()))] : undefined;
}

const imageReference = /\.(?:png|jpe?g|gif|webp|bmp|svg)$/iu;

function sourceExcerpt(source: RequestSource, supplied: string): string | undefined {
  if (!supplied) return;
  const { text } = source;
  if (text === undefined) return imageReference.test(source.source_ref.split('#', 1)[0]) ? supplied : undefined;
  if (text.includes(supplied)) return supplied;
  const quote = /^(?:([^\r\n:：]+)\s*[:：]\s*)?(?:“([^”]+)”|「([^」]+)」|"([^"]+)")$/u.exec(supplied);
  if (!quote) return;
  const excerpt = quote.slice(2).find(Boolean)!;
  if (!quote[1]) return text.includes(excerpt) ? excerpt : undefined;
  const locator = /^(\S.*?)\s*(\d+)$/u.exec(quote[1].trim());
  if (!locator) return;
  const [, title, number] = locator;
  // A heading plus a list number locates the quoted text without turning the label into a condition.
  let heading = '';
  for (const line of text.split(/\r?\n/u)) {
    const headingLine = /^ {0,3}#{1,6}[ \t]+(.+)$/u.exec(line);
    if (headingLine) heading = headingLine[1].trim().replace(/[:：]$/u, '').trimEnd();
    const listItem = /^\s*(?:[-*+]\s+)?(\d+)[.．、)）]\s*(.*)$/u.exec(line);
    if (heading === title && listItem?.[1] === number && listItem[2].includes(excerpt)) return excerpt;
  }
}

function sourceConditions(source: RequestSource, supplied: unknown, retained: readonly string[] = []) {
  const entries = nonEmptyString(supplied) ? [supplied.trim()] : suppliedStrings(supplied);
  if (entries === undefined) return { conditions: [], problem: 'source_requirements 须为原文条件的字符串数组。' };
  const conditions = new Set<string>();
  const missing = entries.filter(item => {
    const excerpt = retained.includes(item) ? item : sourceExcerpt(source, item);
    if (excerpt === undefined) return true;
    conditions.add(excerpt);
    return false;
  });
  return { conditions: [...conditions], ...(missing.length ? {
    problem: `原件 ${source.source_ref} 中找不到条件原文或其章节位置 ${missing.map(item => JSON.stringify(item)).join('、')}。若是图上对象，请引用实际图件。`,
  } : {}) };
}

function correctionContent(change: ExpectationCorrection): string {
  return stableStringify([change.expectation, change.source_ref, change.source_anchor, change.initial_state, change.action,
    change.expected_result, change.close_condition, change.source_requirements?.slice().sort(), change.remove_model_assumptions?.slice().sort(), change.misread_condition]);
}

function resolveRuling(change: ExpectationCorrection, current: IndependentRequestExpectation | undefined, accepted: readonly ExpectationCorrection[],
  sources: readonly RequestSource[]): string | undefined {
  const preceding = current?.source_requirements ?? [];
  const order = (ref: string) => sources.findIndex(source => source.source_ref === ref);
  const older = new Set<string>();
  const at = order(change.source_ref);
  for (const previous of accepted) {
    if (!previous.fromContinuation || previous.expectation !== change.expectation || previous.source_ref === change.source_ref) continue;
    const active = (previous.introducedUserConditions ?? []).filter(item => preceding.includes(item));
    if (!active.length) continue;
    const earlier = order(previous.source_ref);
    if (earlier < 0 || earlier > at) return `所引裁决早于当前有效裁决 ${previous.source_ref}，请按当前裁决核对。`;
    for (const item of active) older.add(item);
  }
  const unchangedCriterion = current && preceding.includes(change.source_anchor) && expectationFields.every(field => current[field] === change[field]);
  if (older.size && !change.source_requirements && !unchangedCriterion) {
    return `此编号已有裁决条件 ${[...older].join('、')}。请用 source_requirements 列明仍有效的条件，只省略本次改口明确替代的条款。`;
  }
  const retained = change.source_requirements;
  const superseded = retained ? [...older].filter(item => item !== change.source_anchor && !retained.includes(item)) : [];
  const introduced = [...new Set([...change.source_requirements ?? [], change.source_anchor])].filter(item => !preceding.includes(item));
  if (superseded.length) change.supersededUserConditions = superseded;
  if (introduced.length) change.introducedUserConditions = introduced;
}

function hasProtectedTextOccurrence(source: RequestSource, reading: string, imageAnchor: string): boolean {
  const { text } = source;
  if (text === undefined) return false;
  const excerpt = sourceExcerpt(source, reading);
  if (!excerpt) return false;
  if (source.continuation || imageAnchor === excerpt || !imageAnchor.includes(excerpt)) return true;

  for (let start = text.indexOf(excerpt); start !== -1; start = text.indexOf(excerpt, start + 1)) {
    const anchorStart = text.lastIndexOf(imageAnchor, start);
    if (anchorStart === -1 || start + excerpt.length > anchorStart + imageAnchor.length) return true;
  }
  return false;
}

function protectedImageMisread(previous: IndependentRequestExpectation, change: ExpectationCorrection,
  sources: readonly RequestSource[], accepted: readonly ExpectationCorrection[]): string | undefined {
  const misread = change.misread_condition;
  const replacement = imageRequirementReplacement(previous, change);
  if (!misread || !replacement || typeof replacement === 'string') return;
  const preceding = previous.source_requirements ?? [];
  const textSources = sources.filter(source => !source.missing && source.text !== undefined);
  const replacesOriginalText = textSources.some(source => !source.continuation && hasProtectedTextOccurrence(source, misread, change.source_anchor));
  const textConditions = preceding.filter(item => textSources.some(source => hasProtectedTextOccurrence(source, item, change.source_anchor)));
  const activeRulings = accepted.filter(item => item.fromContinuation && item.expectation === change.expectation)
    .flatMap(item => item.introducedUserConditions ?? []).filter(item => preceding.includes(item));
  if (replacesOriginalText || [...textConditions, ...activeRulings].some(item => item === replacement.original
    || replacement.original.includes(item) && !replacement.revised.includes(item))) {
    return `旧片段 ${JSON.stringify(misread)} 涉及可定位的用户文字或有效裁决，不能用同图订正撤销。`;
  }
}

/** A returned correction must point to the same user originals the independent party received. */
export function readExpectationCorrections(raw: unknown, sources: readonly RequestSource[], numbers: readonly number[],
  current: readonly IndependentRequestExpectation[] = [], accepted: readonly ExpectationCorrection[] = []) {
  const rows = asRecords(raw);
  const changes: ExpectationCorrection[] = [];
  const problems = new Map<number, string>();
  const repeated = new Set<number>();
  const seen = new Set<number>();
  for (const row of rows) {
    if (typeof row.expectation !== 'number' || !numbers.includes(row.expectation)) continue;
    const source = sources.find(item => item.source_ref === row.source_ref && !item.missing && item.sha256);
    const fields = ['source_ref', 'source_anchor', 'reason', 'initial_state', 'action', 'expected_result', 'close_condition'] as const;
    const blank = fields.filter(field => !nonEmptyString(row[field]));
    const [source_ref, suppliedAnchor, reason, initial_state, action, expected_result, close_condition] =
      fields.map(field => nonEmptyString(row[field]) ? row[field].trim() : '');
    const criterion = current[numbers.indexOf(row.expectation)];
    const preceding = criterion?.source_requirements ?? [];
    const source_anchor = source && sourceExcerpt(source, suppliedAnchor);
    const removed = suppliedStrings(row.remove_model_assumptions);
    const misread = nonEmptyString(row.misread_condition) ? row.misread_condition.trim() : undefined;
    const number = row.expectation;
    if (seen.has(number)) problems.set(number, '同一承诺在本次回执中有重复订正。请合并成一条。');
    else if (blank.length) problems.set(number, `缺订正字段 ${blank.join('、')}。`);
    else if (!source) problems.set(number, `原件 ${source_ref} 未随本次请求签发或不可读。`);
    else if (!source_anchor) problems.set(number, `原件 ${source_ref} 中找不到锚点 ${JSON.stringify(suppliedAnchor)}。`);
    else if (row.misread_condition !== undefined && (!misread || source.text?.includes(misread))) {
      problems.set(number, 'misread_condition 须写误读的旧判据片段。');
    } else if (row.remove_model_assumptions !== undefined && !removed) problems.set(number, 'remove_model_assumptions 须为已有模型假设的字符串数组。');
    else {
      const change: ExpectationCorrection = { expectation: number, source_ref, source_anchor, reason, initial_state, action, expected_result, close_condition,
        ...(removed ? { remove_model_assumptions: removed } : {}),
        ...(misread ? { misread_condition: misread } : {}), ...(source.continuation ? { fromContinuation: true } : {}) };
      const checkConditions = (retained: readonly string[] = []) => row.source_requirements === undefined ? undefined
        : sourceConditions(source, row.source_requirements, retained);
      const replay = accepted.some(previous => {
        if (previous.expectation !== number || previous.source_ref !== source_ref) return false;
        const checked = checkConditions(previous.source_requirements);
        return !checked?.problem && correctionContent(previous) === correctionContent({ ...change, source_requirements: checked?.conditions });
      });
      if (replay) repeated.add(number);
      else {
        const checked = checkConditions(preceding);
        if (checked?.conditions) change.source_requirements = checked.conditions;
        const problem = checked?.problem ?? (source.continuation ? resolveRuling(change, criterion, accepted, sources)
          : criterion && source.text === undefined ? protectedImageMisread(criterion, change, sources, accepted) : undefined);
        if (problem) problems.set(number, problem);
        else changes.push(change);
      }
    }
    seen.add(row.expectation);
  }
  const invalid = new Set(problems.keys());
  for (const number of invalid) repeated.delete(number);
  return { changes: changes.filter(item => !invalid.has(item.expectation)), invalid, rows, problems, repeated };
}

export function applyExpectationCorrections(items: IndependentRequestExpectation[], numbers: readonly number[], changes: readonly ExpectationCorrection[],
  applied: Set<string>, problems?: Map<number, string>): number[] {
  return changes.flatMap(change => {
    const index = numbers.indexOf(change.expectation);
    if (index < 0) return [];
    const replacement = resolveExpectationCorrection(items[index], change);
    if (typeof replacement === 'string') {
      problems?.set(change.expectation, replacement);
      return [];
    }
    const basis = JSON.stringify([change.expectation, change.source_ref, change.source_anchor.replace(/\s+/gu, ''),
      Boolean(items[index]?.source_requirements?.length)]);
    if (stableStringify(items[index]) === stableStringify(replacement)) return [];
    if (applied.has(basis)) {
      problems?.set(change.expectation, `该来源锚点已有采信的订正。改变现行判据须给新的来源依据。`);
      return [];
    }
    applied.add(basis);
    items[index] = replacement;
    return [change.expectation];
  });
}

const relative = (root: string, file: string) => path.relative(root, file).replace(/\\/g, '/');
const sha = (value: string | Buffer) => 'sha256:' + createHash('sha256').update(value).digest('hex');
const expectationFields = ['initial_state', 'action', 'expected_result', 'close_condition'] as const;

export function changedCorrectionBasis(issued: IndependentRequestExpectation, row: Record<string, unknown>, sources: readonly RequestSource[]) {
  const source = sources.find(item => item.source_ref === row.source_ref && !item.missing && item.sha256);
  const requirements = source ? sourceConditions(source, row.source_requirements, issued.source_requirements).conditions
    : nonEmptyString(row.source_requirements) ? [row.source_requirements.trim()] : suppliedStrings(row.source_requirements) ?? [];
  const omitted = row.source_requirements === undefined ? [] : (issued.source_requirements ?? []).filter(item => !requirements.includes(item));
  const changedField = (['source_ref', ...expectationFields] as const).some(field => {
    const value = row[field];
    return nonEmptyString(value) && value.trim() !== issued[field];
  });
  const misread = row.misread_condition;
  const replacesMisread = nonEmptyString(misread) && expectationFields.some(field => issued[field].includes(misread.trim()));
  const removed = Array.isArray(row.remove_model_assumptions) ? row.remove_model_assumptions : [row.remove_model_assumptions];
  const activeConditions = [...issued.model_assumptions ?? [], ...issued.source_requirements ?? []];
  const removesCondition = removed.some(item => nonEmptyString(item) && activeConditions.includes(item.trim()));
  if (changedField || omitted.length || replacesMisread || removesCondition) return { omitted };
}

/** Material for the blind instruction is rooted in the request and its actual authorized sources. */
export function independentRequestSources(projectRoot: string, manifest: InitialDesignGoalManifest): RequestSource[] {
  const { initialDesignRequestOptions, readInitialDesignSource } = require('./initial-design-delivery') as typeof import('./initial-design-delivery');
  const { resolveProbeFrameworkRoot } = require('../../repo-layout') as typeof import('../../repo-layout');
  const frameworkRoot = resolveProbeFrameworkRoot(projectRoot);
  const origin = readDesignGoalOrigin(projectRoot, initialDesignRequestOptions(projectRoot, frameworkRoot, manifest).originRequest);
  const prepared = readInitialDesignSource(projectRoot, frameworkRoot, manifest);
  if (prepared?.originGap) throw new Error(prepared.originGap);
  const requirement = manifest.requirement ?? '';
  const original = origin.reference + '#requirement';
  const sources = new Map<string, RequestSource>();
  const addText = (source_ref: string, text: string, continuation?: true) =>
    sources.set(source_ref, { source_ref, sha256: sha(text), text, ...(continuation ? { continuation } : {}) });
  const intake = prepared?.intake;
  if (!intake) addText(original, requirement);
  if (intake) {
    const nativeRef = (id: string) => `native:${intake.session_id}#${id}`;
    addText(nativeRef(intake.user.id), intake.user.text);
    // Control-only returns are accepted separately for execution scope. They cannot introduce new acceptance clauses.
    const related = new Map<string, string>();
    if (intake.user_control_verified !== false && fs.existsSync(nativeFile(intake.session_ref))) {
      for (const user of intake.user_messages ?? []) if (user.id !== intake.user.id) related.set(user.id, user.text);
    }
    // The original accepted by the fenced continuation survives later changes to native history.
    for (const control of origin.controls) {
      if (control.user && !control.fixed && !control.excluded?.length && !control.included?.length
        && nativeFile(control.session_ref) === nativeFile(intake.session_ref)) related.set(control.user.id, control.user.text);
    }
    for (const [id, text] of related) if (id !== intake.user.id && containsRequestSupplement(text, intake)) addText(nativeRef(id), text, true);
  }
  const userText = [...sources.values()].map(source => source.text).filter(Boolean).join('\n');
  const namedPaths = namedRequestPaths(projectRoot, userText);
  const named = new Set([...namedPaths].filter(([, item]) => item.role !== 'excluded').map(([ref]) => ref));
  const namedText: string[] = [];
  const excluded = new Set<string>();
  const textExtension = /\.(?:md|txt|rst|adoc|ya?ml|json)$/i;
  const siblingSources: string[] = [];
  const externalDir = prepared?.externalSource?.materialization && path.posix.dirname(prepared.externalSource.materialization);
  // A front-door source survives a second natural-language parse when the user's own words still name it.
  const primary = (ref: string) => named.has(ref.split('#', 1)[0]) || userText.includes(ref.split('#', 1)[0])
    || Boolean(externalDir && ref.startsWith(externalDir + '/'));
  const registered = (manifest.requirement_source_files ?? []).filter(ref => !intake || primary(ref));
  const formalRefs = [...registered,
    ...(prepared?.sourceRefs ?? []).filter(ref => !intake || ref !== original && primary(ref)),
    ...(prepared?.materialSources ?? [])];
  const isStoryOutput = prepared
    ? (require('./design-publication') as typeof import('./design-publication')).engineeringPublicationOutputExclusion(
      { projectRoot, frameworkRoot, blueprintId: manifest.feature }, prepared, userText, formalRefs)
    : () => false;
  for (const [source_ref, { file, role }] of namedPaths) {
    if (role === 'excluded') {
      excluded.add(source_ref);
      continue;
    }
    if (isStoryOutput(source_ref)) {
      named.delete(source_ref);
      continue;
    }
    const textInput = role === 'source' && textExtension.test(file);
    const stat = fs.statSync(file, { throwIfNoEntry: false });
    if (stat?.isFile() && textInput) namedText.push(source_ref);
    else if (!stat && (textInput || /\.(?:png|jpe?g|gif|webp|bmp|svg)$/i.test(file))) {
      sources.set(source_ref, { source_ref, missing: true });
    }
    // A document the user named as a source brings its one-level sibling images, whatever the wording and however the run was started.
    if (textInput && stat?.isFile()) siblingSources.push(file);
  }
  const refs = [...formalRefs, ...namedText];
  // A registered source brings its sibling images here as it does for the design author, so both read the same pictures.
  for (const ref of registered) if (!excluded.has(ref.split('#', 1)[0])) siblingSources.push(ref.split('#', 1)[0]);
  const images = resolveRequirementReferenceImages(projectRoot, userText, {
    explicitSourcePaths: [...named].map(file => path.resolve(projectRoot, file)), requirementSourceFiles: siblingSources,
  });
  const imageRefs = new Set(images.map(file => relative(projectRoot, file)).filter(file =>
    !isStoryOutput(file) && externalEngineeringImageAllowed(prepared?.externalSource, refs, file)));
  for (const source_ref of [...refs, ...imageRefs]) {
    if (sources.has(source_ref) || excluded.has(source_ref.split('#', 1)[0])) continue;
    try {
      const file = resolveRequestSourceFile(projectRoot, source_ref);
      const isImage = imageRefs.has(source_ref) || /\.(?:png|jpe?g|gif|webp|bmp|svg)$/iu.test(file);
      const stat = fs.statSync(file);
      if (!stat.isFile() || !isImage && stat.size > REQUIREMENT_DOC_MAX_BYTES) throw new Error('来源不可作为文档读取');
      const fragmentAt = source_ref.indexOf('#');
      const locator = relative(projectRoot, file) + (fragmentAt >= 0 ? source_ref.slice(fragmentAt) : '');
      const { bytes, source_sha256 } = resolveCurrentScopeSource(projectRoot, locator);
      sources.set(source_ref, { source_ref, sha256: source_sha256,
        ...(!isImage && !bytes.includes(0) ? { text: bytes.toString('utf8') } : {}) });
    } catch {
      sources.set(source_ref, { source_ref, missing: true });
    }
  }
  return [...sources.values()];
}

export function independentExpectationsInstruction(sources: RequestSource[]): string {
  return [
    '首签推导预期时，只读下方已签发的用户来源及用户明确指认的规范。有可读参考图才用原生读图工具打开，引用可见标题原文或用可见特征定位。不要查阅当前作者设计、候选源码、现有测试、自评或旧评审来补用户要求。',
    candidateCommitmentGuidance,
    '写可复现的初态、动作、预期和关闭条件。若其它结果都正确时某结果仍可出错，或一个错误会遮住其它结果，就把可分别判断和返修的结果写清。能一起证明的可合写。不同读法分别说明动作后的可观察结果、采信读法及依据，在同一原编号保留共同条件及各支结果。取证推断可用 model_assumptions 摘录判据原话。',
    interpretationGuidance,
    '覆盖用户要求的产品动作、功能反馈和文字。有可读参考图时，依据实际图面写它支持的交互状态、布局、图位及资源复用，定位到宽窄、相对位置、容器、同排元素。应有图处留空或已有可用资源仍增加重复文件属于反例。无可复用图时允许不同图片。仅来自图的示例文案、示例状态、颜色、形状、字重及轻微间距，在不影响用户要求、交互或布局时作为建议。像素级还原须有用户明确要求。',
    '仅返回 JSON。items 数组只列候选产品应兑现的结果。items 每项含 source_ref、initial_state、action、expected_result、close_condition、source_requirements（该项的可定位用户条件字符串数组，无可定位条件时可省略），source_ref 仅选给定的可读来源。interpretations 是可为空的字符串数组。产品自身承担的操作与产物列在 items，本次怎么执行、留下核验记录或向用户汇报的安排可简记在 interpretations，不为这些安排签发编号或关闭条件。',
    sourceConditionGuidance,
    '只在 interpretations 说明确有出处却标记 missing 或实际无法读回的附件，保留已有依据的产品预期。未提供且未要求参考图时不列缺项，以文字为准，不从无图推导视觉条件。',
    JSON.stringify(sources),
  ].join('\n\n');
}

export function independentNativeFinal(raw: string, adapter: string, model: string | undefined, session: string) {
  const sessions = new Set<string>();
  const scanner = createCodexTerminalScanner({ onRecord(record) {
    const id = extractProviderSessionId(record, adapter);
    if (id) sessions.add(id);
  } }, resolveTerminalEventParser(adapter));
  scanner.push(raw);
  scanner.flush();
  // OpenCode's native text decoder also validates its final stop envelope.
  return sessions.size === 1 && sessions.has(session) && (adapter === 'opencode' || scanner.state().completionObserved) && !modelMismatchInEvents(adapter, model, raw)
    ? extractProviderFinalText(raw, adapter) ?? undefined : undefined;
}

function* independentReturns(projectRoot: string, manifest: InitialDesignGoalManifest, phase: string,
  materialMatches: (segments: readonly unknown[]) => boolean, sourceSession?: string) {
  const runDir = path.resolve(projectRoot, manifest.report_dir);
  try {
    const events = loadAuthoritativeEvents(path.join(runDir, 'events.jsonl'));
    for (const end of [...events].reverse()) {
      if (end.type !== 'agent_invoke_end' || end.phase !== phase || !end.invoke_id) continue;
      const providerSessionId = typeof end.provider_session_id === 'string' && end.provider_session_id;
      if (!providerSessionId || !invocationCompleted({ ...end, exitCode: end.exit_code })
        || events.some(event => event.invoke_id === end.invoke_id && event.type === 'phase_write_violation')) continue;
      const issued = readExecutionRequestOriginal(runDir, end.invoke_id, events);
      const request = issued?.request;
      if (!issued || !request || request.purpose !== 'questioning' || request.context.runId !== manifest.run_id
        || request.context.feature !== manifest.feature || request.context.phase !== phase
        || request.write_boundary?.executionRole !== 'verifier'
        || events.some(event => event.type === 'agent_invoke_end' && event.provider_session_id === providerSessionId && 'purpose' in event && event.purpose === 'author')) continue;
      const segments = request.context.workInput?.material.segments ?? [];
      if (!materialMatches(segments)) continue;
      if (sourceSession && providerSessionId !== sourceSession && supportsProviderSessionResume(request.context.adapter)) {
        const rebuilt = events.some(previous => previous.type === 'agent_invoke_end' && previous.phase === phase
          && previous.invoke_id && 'nativeSessionRebuildReason' in previous && previous.nativeSessionRebuildReason
          && events.indexOf(previous) < events.indexOf(end) && (() => {
            const old = readExecutionRequestOriginal(runDir, previous.invoke_id, events)?.request.context;
            return old?.provider_session_id === sourceSession && materialMatches(old.workInput?.material.segments ?? []);
          })());
        if (!rebuilt) continue;
      }
      const received = acceptedSessionReport(runDir, issued, events);
      let raw: unknown;
      try {
        if (!verifiedReadonlyReturn(runDir, issued, end, events)) continue;
        if (end.handoff_report && received) {
          const archived = readHandoffMaterial<{ draft_outputs?: Record<string, string> }>(runDir, end.handoff_report);
          const stream = archived.draft_outputs?.['agent-events.jsonl'];
          raw = stream && independentNativeFinal(Buffer.from(stream, 'base64').toString('utf8'),
            request.context.adapter, request.context.adapterModel, providerSessionId);
        } else if (!end.handoff_report) {
          const outcome = readIndependentProcessOutcome(runDir, issued, end);
          if (outcome?.ok) raw = outcome.output;
        }
        if (typeof raw !== 'string') continue;
      }
      catch { continue; }
      const originalPath = end.handoff_report?.path ?? path.join(path.dirname(issued.reference.path), 'design-result.json');
      const record = { providerSessionId, invokeId: end.invoke_id, segments, context: request.context,
        originalPath: relative(projectRoot, path.resolve(runDir, originalPath)) };
      try {
        const output = asRecord(JSON.parse(raw.trim().replace(/^\x60{3}(?:json)?\s*([\s\S]*?)\s*\x60{3}$/, '$1')));
        yield { ...record, output, ...(output ? {} : { problem: '顶层不是 JSON 对象' }) };
      } catch (error) { yield { ...record, output: undefined, problem: (error as Error).message }; }
    }
  } catch { /* A partial or unverifiable return supplies no independent result. */ }
}

function latestIndependentExpectations(projectRoot: string, manifest: InitialDesignGoalManifest) {
  let sources: RequestSource[];
  try { sources = independentRequestSources(projectRoot, manifest); } catch { return; }
  const issuanceSources = (segments: readonly unknown[]) => sourcesForIssuedUserBindings(sources, asRecord(segments[1])?.user_sources);
  // Real changes to the original materials still invalidate the derivation. Appended user messages use numbered corrections.
  const returns = independentReturns(projectRoot, manifest, REQUEST_EXPECTATIONS_PHASE, segments =>
    segments[0] === independentExpectationsInstruction(issuanceSources(segments)));
  const returned = returns.next().value;
  if (!returned) return;
  const atIssue = issuanceSources(returned.segments);
  const { items, problems, conditionProblems } = readExpectationItems(returned.output, atIssue, returned.problem);
  return { returned, sources, atIssue, instruction: String(returned.segments[0]), items, problems, conditionProblems, repeats: () => {
    const issueKey = (issues: readonly string[]) => stableStringify(issues.map(issue => issue.replace(/"[^"\n]*"|'[^'\n]*'/gu, '‹内容›')));
    const key = issueKey(problems);
    return [...returns].some(previous => issueKey(readExpectationItems(previous.output, issuanceSources(previous.segments), previous.problem).problems) === key);
  } };
}

function readExpectationItems(output: Record<string, unknown> | undefined, sources: readonly RequestSource[], problem?: string) {
  const items: IndependentRequestExpectation[] = [];
  const conditionProblems = new Map<number, string>();
  if (!output) return { items, problems: [problem ?? '原件未返回 JSON 对象'], conditionProblems };
  const problems: string[] = [];
  const rows: unknown[] = Array.isArray(output.items) ? output.items : [];
  if (!rows.length) problems.push('items 须为非空数组');
  if (!Array.isArray(output.interpretations) || !output.interpretations.every(nonEmptyString)) problems.push('interpretations 须为非空字符串数组');
  rows.forEach((row, index) => {
    const item = asRecord(row);
    const blank = expectationFields.filter(field => !nonEmptyString(item?.[field]));
    if (blank.length) problems.push(`items[${index}] 缺 ${blank.join('、')}`);
    const source = sources.find(candidate => candidate.source_ref === item?.source_ref && !candidate.missing);
    if (!source) {
      problems.push(`items[${index}] 的 source_ref ${JSON.stringify(item?.source_ref ?? null)} 不在给定的可读来源内`);
      return;
    }
    if (blank.length || !item) return;
    const checked = item.source_requirements !== undefined ? sourceConditions(source, item.source_requirements) : undefined;
    if (checked?.problem) conditionProblems.set(index, checked.problem);
    const { source_ref, initial_state, action, expected_result, close_condition } = item;
    const criterion = { source_ref, initial_state, action, expected_result, close_condition } as IndependentRequestExpectation;
    const anchored = checked?.conditions;
    const claimedAssumptions = suppliedStrings(item.model_assumptions);
    const assumptions = (item.source_requirements === undefined || anchored?.length && !checked?.problem) && claimedAssumptions?.every(assumption =>
      !anchored?.includes(assumption) && !source.text?.includes(assumption)
      && expectationFields.some(field => criterion[field].includes(assumption))) ? claimedAssumptions : undefined;
    items.push({ ...criterion, ...(anchored?.length ? { source_requirements: anchored } : {}), ...(assumptions ? { model_assumptions: assumptions } : {}) });
  });
  return { items, problems, conditionProblems };
}

/** Why the latest independent expectation return cannot be read back, named item by item. */
export function independentExpectationProblems(projectRoot: string, manifest: InitialDesignGoalManifest) {
  const latest = latestIndependentExpectations(projectRoot, manifest);
  return latest?.problems.length ? { instruction: latest.instruction, problems: latest.problems,
    invokeId: latest.returned.invokeId, providerSessionId: latest.returned.providerSessionId, repeated: latest.repeats() } : undefined;
}

export function readIndependentRequestExpectations(projectRoot: string, manifest: InitialDesignGoalManifest): IndependentRequestExpectations | undefined {
  const latest = latestIndependentExpectations(projectRoot, manifest);
  if (!latest || latest.problems.length) return;
  const { returned: { output, invokeId, providerSessionId }, sources, atIssue, items, conditionProblems } = latest;
  if (!output) return;
  const basis = new Set(atIssue.map(sourceBinding));
  const pendingUserSources = sources.filter(source => source.continuation && !basis.has(sourceBinding(source))).map(source => source.source_ref);
  return { items, interpretations: output.interpretations as string[], sources, invokeId, providerSessionId,
    ...(conditionProblems.size ? { conditionProblems } : {}),
    ...(pendingUserSources.length ? { pendingUserSources } : {}) };
}

/** Share the exact blueprint addresses and formal unit relationships with the comparison. */
export function independentComparisonMaterial(projectRoot: string, manifest: InitialDesignGoalManifest, expectations: IndependentRequestExpectations,
  priorCorrections: readonly ExpectationCorrection[] = [], frameworkRoot = resolveProbeFrameworkRoot(projectRoot)) {
  const blueprint = loadCanonicalBlueprint(projectRoot, manifest.feature);
  const inputs = collectBlueprintReviewInputs(projectRoot, blueprint);
  const review = { path: blueprintReviewPath(projectRoot, manifest.feature) };
  if (inputs.hasSourceErrors) return;
  const units = inputs.units.flatMap(unit => unit.binding === 'bound' && !unit.retiredBy && unit.unit && unit.loaded
    ? [unit.unit] : []);
  const userSources = continuationSourceBindings(expectations.sources);
  const items = [...expectations.items];
  const numbers = items.map((_, index) => index);
  applyExpectationCorrections(items, numbers, priorCorrections, new Set());
  const knowledge = readExtensionVerifierKnowledge(projectRoot, frameworkRoot,
    designVerifierKnowledgePhases(projectRoot, frameworkRoot, manifest, blueprint.blueprint));
  // Only actual repair publication can renew this part of the design comparison. Ordinary author feedback edits
  // are handled by the original once-delivered opinion and the existing design checks.
  const repairPublication = knowledge.bindings.some(binding => binding.selected)
    ? (require('./design-repair-unattended') as typeof import('./design-repair-unattended'))
      .designRepairPublicationKnowledgeBasis(projectRoot, manifest, blueprint) : undefined;
  const basis = { expectations: expectations.invokeId, ...(userSources.length ? { user_sources: userSources } : {}),
    ...(repairPublication ? { design_repair_publication: repairPublication } : {}) };
  const instruction = [
    '从用户原始来源对照已有预期和同版设计。仅交回影响兑现的矛盾或遗漏，写明设计位置、差距和可观察关闭条件。已有明确归属的工作可继续。',
    interpretationGuidance,
    '多 CU 时依据真实设计地址、提供项、依赖和可单独验收的边界标明归属。共享契约由提供者证明，组合结果标成 combination。无法定位标成 unassigned 并指出遗漏。',
    '仅返回 JSON。findings 每项含 expectation（原数组从零起算位置）、design_ref、difference、close_condition。ownership 每项含 expectation、owner（combination、unassigned 或 {change_unit_id}）、design_ref；共享契约另给 provide_id；单需求可返回空 ownership。',
    expectationCorrectionInstruction,
    ...renderExpectationConditionProblems(remainingExpectationConditionProblems(expectations.conditionProblems, priorCorrections), numbers),
    ...(userSources.length ? ['逐条核对本次已签发的后续用户消息。可选数组 continuation_impacts 的每项用 source_ref 指向消息，affected_expectations 列全受影响的原承诺编号。裁决改动判据仍用 corrections。只有核明确实不改变任何承诺才返回空 affected_expectations。无法确定、消息新增要求但无适用编号、或原件不足时省略这一项，保留原核验。'] : []),
    ...(knowledge.bindings.length || knowledge.host_status === 'unreadable' || knowledge.diagnostics?.length ? [
      '可从本次签发的工程知识原件核对适用规则。知识证实的实际差距优先列入受影响的已有用户编号 findings。确无对应编号时，knowledge_findings 每项含 knowledge_ref: {path, sha256}（本次签发的已启用可读原件定位及摘要）、design_ref、difference、close_condition。请先实读原件、具体判断适用性，不新增用户承诺。无此差距可交回空数组。',
      renderExtensionVerifierKnowledge(knowledge),
    ] : []),
    JSON.stringify({ basis, expectations: items, sources: expectations.sources, interpretations: expectations.interpretations,
      blueprint: relative(projectRoot, blueprint.canonicalPath), review: relative(projectRoot, review.path), units }),
  ].join('\n\n');
  return { instruction, blueprint, review, units, basis, knowledge };
}

/** Prior rows only fill commitments omitted by a focused comparison. Current CU relations still decide ownership. */
export function resolveIndependentDesignOwnership(count: number, blueprint: BlueprintRecord, units: readonly ChangeUnitArtifact[],
  comparisons: readonly unknown[]): IndependentDesignComparison['ownership'] {
  const addresses = stableAddressIndex(blueprint);
  const records = comparisons.map(asRecords);
  return Array.from({ length: count }, (_, expectation) => {
    const selected = records.map(rows => rows.filter(row => row.expectation === expectation)).find(rows => rows.length) ?? [];
    const claim = selected.length === 1 ? selected[0] : undefined;
    let owner: ExpectationOwner = 'unassigned';
    if (claim?.owner === 'combination' && units.length > 1) owner = 'combination';
    else if (typeof claim?.design_ref === 'string' && addresses.has(claim.design_ref)) {
      const { design_ref } = claim;
      const id = asRecord(claim.owner)?.change_unit_id;
      const matches = units.filter(unit => unit.design_refs.some(ref => blueprintRefAddress(ref) === design_ref));
      const provider = typeof claim.provide_id === 'string' ? matches.find(unit => unit.provides.some(provide => provide.provide_id === claim.provide_id)
        && matches.filter(other => other !== unit).every(other => other.requires.some(requirement =>
          requirement.from_change_unit_id === unit.change_unit_id && requirement.provide_id === claim.provide_id))) : undefined;
      const responsible = provider || (matches.length === 1 && matches[0]);
      if (responsible && responsible.change_unit_id === id) owner = { change_unit_id: responsible.change_unit_id };
    }
    return { expectation, owner };
  });
}

export function readIndependentDesignComparison(projectRoot: string, manifest: InitialDesignGoalManifest,
  currentExpectations?: IndependentRequestExpectations, frameworkRoot = resolveProbeFrameworkRoot(projectRoot)): IndependentDesignComparison | undefined {
  // A caller may supply the original expectations it has just read in the same synchronous observation.
  const expectations = currentExpectations ?? readIndependentRequestExpectations(projectRoot, manifest);
  if (!expectations) return;
  try {
    const current = independentComparisonMaterial(projectRoot, manifest, expectations, [], frameworkRoot);
    if (!current) return;
    const returns = [...independentReturns(projectRoot, manifest, DESIGN_COMPARISON_PHASE, segments =>
      asRecord(segments[1])?.expectations === expectations.invokeId, expectations.providerSessionId)];
    const originals = returns.flatMap(item => item.output && Array.isArray(item.output.findings) && Array.isArray(item.output.ownership)
      ? [{ ...item, output: item.output }] : []);
    const result = originals[0];
    if (!result) return;
    // A later incomplete return did not establish a new comparison. Keep the last effective facts, but retry the
    // current opinion rather than using that older return as confirmation of the new knowledge selection.
    const incomplete = returns[0].invokeId !== result.invokeId;
    let issuedKnowledge: ReturnType<typeof readSignedExtensionVerifierKnowledge>;
    let knowledgeCurrent = false;
    try {
      issuedKnowledge = readSignedExtensionVerifierKnowledge(result.segments);
      knowledgeCurrent = !incomplete && sameExtensionVerifierKnowledge(issuedKnowledge, current.knowledge);
      if (knowledgeCurrent && !sameExtensionVerifierKnowledge(undefined, current.knowledge)) {
        knowledgeCurrent = stableStringify(asRecord(result.segments[1])?.design_repair_publication)
          === stableStringify(current.basis.design_repair_publication);
      }
    } catch { /* Malformed signed knowledge cannot establish a current application; original user facts still have their own evidence. */ }
    const inRange = (value: unknown): value is number => typeof value === 'number' && Number.isInteger(value) && value >= 0 && value < expectations.items.length;
    const parseFindings = (raw: unknown) => {
      const problems: Array<{ index: number; expectation?: number; invalid: string[] }> = [];
      const rows = Array.isArray(raw) ? raw.flatMap((value, index) => {
        const row = asRecord(value);
        const expectation = inRange(row?.expectation) ? row.expectation : undefined;
        const design_ref = nonEmptyString(row?.design_ref) ? row.design_ref : undefined;
        const difference = nonEmptyString(row?.difference) ? row.difference : undefined;
        const close_condition = nonEmptyString(row?.close_condition) ? row.close_condition : undefined;
        if (expectation !== undefined && design_ref && difference && close_condition) {
          return [{ expectation, design_ref, difference, close_condition }];
        }
        const invalid = Object.entries({ expectation, design_ref, difference, close_condition })
          .filter(([, field]) => field === undefined).map(([field]) => field);
        problems.push({ index, expectation, invalid });
        return [];
      }) : [];
      return { rows, problems };
    };
    const findingsByReturn = new Map(originals.map(original => [original.invokeId, parseFindings(original.output.findings)]));
    const findingProblems = findingsByReturn.get(result.invokeId)!.problems.map(({ index, expectation, invalid }) =>
      `设计对照 findings[${index}]${expectation === undefined ? '' : `（独立预期 ${expectation}）`} 未采信，缺失或无效字段 ${invalid.join('、')}。原件 ${result.originalPath}。`);
    // The same format defect gets the same repair instruction across retries; the actual returned originals remain
    // in the invocation ledger and do not turn each identical attempt into new work.
    if (incomplete) findingProblems.push('最近一次独立设计对照未交回完整 JSON 对象中的 findings 与 ownership 两个数组，请补齐正式对照结果，保留已有有效事实。');
    const knowledgeFindings: DesignKnowledgeFinding[] = [];
    const rawKnowledgeFindings = result.output.knowledge_findings;
    if (rawKnowledgeFindings !== undefined && !Array.isArray(rawKnowledgeFindings)) {
      findingProblems.push(`设计对照 knowledge_findings 未采信，须为数组。原件 ${result.originalPath}。`);
    }
    for (const [index, value] of (Array.isArray(rawKnowledgeFindings) ? rawKnowledgeFindings : []).entries()) {
      const row = asRecord(value);
      const ref = asRecord(row?.knowledge_ref);
      const signed = issuedKnowledge?.bindings.some(binding => binding.selected && binding.enabled
        && binding.path === ref?.path && binding.resource_sha256 === ref?.sha256);
      if (!signed || !nonEmptyString(ref?.path) || !nonEmptyString(ref?.sha256) || !nonEmptyString(row?.design_ref)
        || !nonEmptyString(row.difference) || !nonEmptyString(row.close_condition)) {
        findingProblems.push(`设计对照 knowledge_findings[${index}] 未采信，知识原件未于本次授权签发或差距字段无效。原件 ${result.originalPath}。`);
        continue;
      }
      if (knowledgeCurrent) knowledgeFindings.push({ knowledge_ref: { path: ref.path, sha256: ref.sha256 },
        design_ref: row.design_ref, difference: row.difference, close_condition: row.close_condition });
    }
    const ownership = resolveIndependentDesignOwnership(expectations.items.length, current.blueprint.blueprint, current.units,
      originals.map(original => original.output.ownership));
    const numbers = expectations.items.map((_, index) => index);
    const items = [...expectations.items];
    const applied = new Set<string>();
    const corrections: ExpectationCorrection[] = [];
    const revisedBy = new Map<string, number[]>();
    const rejectedCorrections = new Map<string, { expectation: number; source: RequestSource; reason: string }>();
    const continuationImpacts = new Map<string, ContinuationImpact>();
    const earlierFindings = new Set<string>();
    const earlierOwnership = new Map<number, string>();
    for (const original of [...originals].reverse()) {
      const visible = sourcesForIssuedUserBindings(expectations.sources, asRecord(original.segments[1])?.user_sources);
      const { changes, rows, problems, repeated } = readExpectationCorrections(original.output.corrections, visible, numbers, items, corrections);
      const changed = applyExpectationCorrections(items, numbers, changes, applied, problems);
      revisedBy.set(original.invokeId, changed);
      corrections.push(...changes.filter(item => changed.includes(item.expectation)));
      for (const row of rows) {
        const source = visible.find(item => item.source_ref === row.source_ref);
        if (!source || !inRange(row.expectation)) continue;
        const sameImage = !source.missing && source.sha256 && source.text === undefined && imageReference.test(source.source_ref.split('#', 1)[0])
          && items[row.expectation].source_ref === source.source_ref;
        if (!source.continuation && !sameImage) continue;
        const key = stableStringify([source.source_ref, row.expectation]);
        const problem = problems.get(row.expectation);
        if (problem) rejectedCorrections.set(key, { expectation: row.expectation, source, reason: problem });
        else if (source.continuation || changed.includes(row.expectation) || repeated.has(row.expectation)) rejectedCorrections.delete(key);
      }
      const reported = asRecords(original.output.continuation_impacts);
      const acceptedImpacts: ContinuationImpact[] = [];
      for (const source of visible.filter(item => item.continuation && item.sha256 && !item.missing)) {
        const claims = reported.filter(item => item.source_ref === source.source_ref);
        const related = rows.filter(row => row.source_ref === source.source_ref);
        const changedNumbers = corrections.filter(row => row.source_ref === source.source_ref).map(row => row.expectation);
        if (!claims.length) {
          const prior = continuationImpacts.get(source.source_ref);
          if (prior && related.some(row => !inRange(row.expectation) || problems.has(row.expectation)
            || !prior.affected_expectations.includes(row.expectation))) continuationImpacts.delete(source.source_ref);
          continue;
        }
        continuationImpacts.delete(source.source_ref);
        const affected = claims[0].affected_expectations;
        if (claims.length !== 1 || !Array.isArray(affected) || !affected.every(inRange)
          || new Set(affected).size !== affected.length || changedNumbers.some(number => !affected.includes(number))
          || related.some(row => !inRange(row.expectation) || problems.has(row.expectation) || !affected.includes(row.expectation))) continue;
        acceptedImpacts.push({ source_ref: source.source_ref, affected_expectations: affected });
      }
      const returnedFindings = findingsByReturn.get(original.invokeId)!.rows;
      const returnedOwnership = asRecords(original.output.ownership).filter(row => inRange(row.expectation));
      const ownerKey = (row: Record<string, unknown>) => stableStringify([row.owner, row.design_ref, row.provide_id]);
      const uncovered = [
        ...returnedFindings.filter(row => !earlierFindings.has(stableStringify(row))).map(row => row.expectation),
        ...returnedOwnership.flatMap(row => {
          const number = row.expectation as number;
          return earlierOwnership.has(number) && earlierOwnership.get(number) !== ownerKey(row) ? [number] : [];
        }),
      ].some(number => !acceptedImpacts.some(impact => impact.affected_expectations.includes(number)));
      if (Array.isArray(original.output.findings) && returnedFindings.length === original.output.findings.length
        && Array.isArray(original.output.ownership) && !uncovered) {
        for (const impact of acceptedImpacts) continuationImpacts.set(impact.source_ref, impact);
      }
      for (const row of returnedFindings) earlierFindings.add(stableStringify(row));
      for (const row of returnedOwnership) earlierOwnership.set(row.expectation as number, ownerKey(row));
    }
    const scanned = new Set<number>();
    const findings = originals.flatMap(original => {
      const { rows, problems } = findingsByReturn.get(original.invokeId)!;
      const preserved = rows.filter(row => !scanned.has(row.expectation));
      const unreviewed = new Set(problems.map(problem => problem.expectation));
      for (const row of asRecords(original.output.ownership)) {
        if (inRange(row.expectation) && !unreviewed.has(row.expectation)) scanned.add(row.expectation);
      }
      for (const row of rows) scanned.add(row.expectation);
      for (const index of revisedBy.get(original.invokeId) ?? []) scanned.add(index);
      return preserved;
    });
    if (current.units.length) for (const { expectation, owner } of ownership) {
      if (owner !== 'unassigned' || findings.some(row => row.expectation === expectation)) continue;
      findings.push({ expectation, design_ref: 'blueprint:' + manifest.feature, difference: '原承诺未能归属到一个正式 CU 或父层组合。',
        close_condition: items[expectation].close_condition });
    }
    const visible = new Set(sourcesForIssuedUserBindings(expectations.sources, asRecord(result.segments[1])?.user_sources).map(sourceBinding));
    for (const correction of corrections) if (correction.fromContinuation) {
      // An accepted ruling has been consumed for this commitment even if a later return repeats it incorrectly.
      rejectedCorrections.delete(stableStringify([correction.source_ref, correction.expectation]));
    }
    const rejected = [...rejectedCorrections.values()];
    const rejectedRulings = rejected.filter(item => item.source.continuation);
    const rejectedSources = new Set(rejectedRulings.map(item => item.source.source_ref));
    const pendingUserSources = expectations.sources.filter(source => source.continuation
      && (!visible.has(sourceBinding(source)) || rejectedSources.has(source.source_ref))).map(source => source.source_ref);
    const correctionProblems = rejectedRulings.map(({ expectation, source, reason }) => `独立预期 ${expectation}（${source.source_ref}）${reason}`);
    const imageCorrectionProblems = rejected.filter(item => !item.source.continuation)
      .map(({ expectation, source, reason }) => ({ expectation, source_ref: source.source_ref, reason }));
    return { ownership, findings, knowledgeCurrent, knowledgeFindings, corrections, invokeId: result.invokeId, providerSessionId: result.providerSessionId,
      ...(correctionProblems.length ? { correctionProblems } : {}),
      ...(findingProblems.length ? { findingProblems } : {}),
      ...(imageCorrectionProblems.length ? { imageCorrectionProblems } : {}),
      ...(continuationImpacts.size ? { continuationImpacts: [...continuationImpacts.values()] } : {}),
      ...(pendingUserSources.length ? { pendingUserSources } : {}) };
  } catch { /* Current sources, review and formal CU relationships are all needed for comparison. */ }
}

/** No new design comparison for an original request whose ordinary entry has no such phase. */
export function initialDesignComparisonKnowledgePending(projectRoot: string, frameworkRoot: string,
  manifest: InitialDesignGoalManifest): boolean {
  try {
    const { initialDesignVerificationOnly, readInitialDesignRequest } = require('./initial-design-delivery') as typeof import('./initial-design-delivery');
    if (initialDesignVerificationOnly(manifest) || readInitialDesignRequest(projectRoot, frameworkRoot, manifest)?.frame === 'trivial') return false;
    const comparison = readIndependentDesignComparison(projectRoot, manifest, undefined, frameworkRoot);
    if (comparison) return comparison.knowledgeCurrent === false;
    const { blueprint } = loadCanonicalBlueprint(projectRoot, manifest.feature);
    const knowledge = readExtensionVerifierKnowledge(projectRoot, frameworkRoot, designVerifierKnowledgePhases(projectRoot, frameworkRoot, manifest, blueprint));
    return !sameExtensionVerifierKnowledge(undefined, knowledge);
  } catch { return false; /* The ordinary design/source reader already accounts for an unreadable blueprint. */ }
}
