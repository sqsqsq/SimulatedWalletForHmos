import * as fs from 'fs';
import * as path from 'path';
import { createHash } from 'crypto';
import { STEPS_FILE_CONTRACT } from './adhoc-derive-helpers';
import { stableStringify } from './evidence-bytes';
import { readInvokeFinalText } from './agent-invoke';
import { nativeCompileDiagnosticRefs } from './goal-failure-classifier';
import { isBlockingCheck } from './check-disposition';
import type { CheckResult } from './types';
import { acceptedSessionReport, handbackInvocationCompleted, readExecutionRequestOriginal, verifiedReadonlyReturn } from './session-execution-handoff';
import type { GoalRunEvent } from './goal-runner-phase';
import { accountOffered, authorChanges, captureWorkUnitCandidate, HELD, observedWorkUnitDeviceCases, parseQualityReview, qualityKey, readReplyObject, readWorkUnitCompletion, readWorkUnitExpectations, readCurrentWorkUnitTools, selectedWorkUnitToolRows, TOOL_READBACK_NOTICE, UNOBSERVED_WORK_UNIT_EXPECTATION,
  workUnitKnowledgeBasePhases, workUnitKnowledgePhases, workUnitKnowledgeRead, type QualityDefect, type WorkUnitEvidenceResult, type WorkUnitExpectation } from './work-unit-completion';
import type { ExtensionVerifierKnowledge } from './knowledge-context';
import type { DesignRepairInvokeOutcome } from './design-repair-unattended';
import type { PublicationFeedback, PublicationResponse } from './design-publication';
import { currentWorkUnitVerificationTools, independentDeviceCases, prepareWorkUnitSelection, workUnitToolCurrent, workUnitToolDir, workUnitUtErrorFacts, workUnitUtExecutedFiles, workUnitUtScope, type ToolSubject, type WorkUnitToolOperation, type WorkUnitToolObservation } from './work-unit-tools';
import { applicableContinuationSources, continuationSourceBindings, expectationCorrectionInstruction, interpretationGuidance,
  renderExpectationConditionProblems } from './independent-request-observations';
import type { ExpectationCorrection, RequestSource } from './independent-request-observations';
import { namedRequestPaths } from './request-intake';
import type { CaseResultV1 } from './hylyre-result-protocol';
import { normalizeTcToken } from './derived-hylyre-plan';
import { realProjectPath } from './project-relative-path';
import { renderPriorEvidence, renderToolEvidence } from './work-unit-evidence-view';
import { renderUtCaseLocations } from './work-unit-ut-view';
import { requirementHomePath } from './requirement-home';
import { componentBlueprintPath, sha256Bytes } from './component-blueprint-path';
import { blueprintReviewPath, inspectBlueprintReview, materializeBlueprintReview } from './blueprint-review-materialization';
import { readPhaseRecoveryFile } from './phase-write-boundary';
import { workUnitWriteDisposition } from './repair-responsibility';

export const CONSTRUCTION_AUTHOR = 'work-unit-author';
export const CONSTRUCTION_VERIFIER = 'work-unit-verifier';
type Label = typeof CONSTRUCTION_AUTHOR | typeof CONSTRUCTION_VERIFIER;
const evidenceGapFollowup = '本候选按原编号补证。';
interface AuthorInput {
  candidate_sha256: string;
  user_sources?: string[];
  feedback: WorkUnitEvidenceResult[];
  expectations?: WorkUnitExpectation[];
  expectation_numbers?: number[];
  tool_feedback?: WorkUnitToolObservation[];
  quality_feedback?: QualityDefect[];
  self_checks?: WorkUnitToolObservation[];
  verification_feedback?: { request: OwnerVerification; evidence?: string };
  rejected_requests?: string[];
  authority_basis?: string;
  design_refs?: Readonly<Record<string, string>>;
  publication_feedback?: PublicationFeedback;
  no_progress: number;
  decisions: string;
}
type Material = AuthorInput | { candidate_sha256: string; user_sources?: string[]; tools: WorkUnitToolObservation[];
  required_operations: Array<WorkUnitToolOperation['operation']>; expectations: WorkUnitExpectation[];
  available_operations?: readonly WorkUnitToolOperation['operation'][];
  expectation_numbers: number[]; selection?: true; author_unavailable?: AuthorUnavailable[];
  owner_verification?: OwnerVerification;
  publication_feedback?: PublicationFeedback;
  publication_response?: PublicationResponse;
  challenges?: ExpectationChallenge[];
  owner_self_checks?: WorkUnitToolObservation[];
  rejected_operations?: string[];
  review_files?: Array<{ path: string; how: string }>; open_defects?: QualityDefect[];
  extension_verifier_knowledge?: ExtensionVerifierKnowledge };
export interface ExpectationChallenge { expectation: number; reason: string; evidence: string[] }
export interface OwnerVerification {
  author_invoke_id: string;
  numbers: number[];
  challenges: ExpectationChallenge[];
  reason?: string;
}
interface Dispute { defect: QualityDefect; reason: string; evidence: string[] }
interface AuthorUnavailable { expectation: number; attempted: string; reason: string }
interface ReviewScope { files: Array<{ path: string; how: string }>; open: QualityDefect[]; disputes?: Dispute[] }

interface ConstructionOptions {
  projectRoot: string;
  frameworkRoot: string;
  runDir: string;
  feature: string;
  runId: string;
  source: string;
  design: string;
  writeScope: string;
  allowAuthor: boolean;
  allowRepair: boolean;
  managedExecutionOnly?: boolean;
  requestedTools: Array<WorkUnitToolOperation['operation']> | (() => Array<WorkUnitToolOperation['operation']>);
  verifierKnowledgeBasePhases?: readonly string[];
  allowedTools?: readonly WorkUnitToolOperation['operation'][];
  authorTestingNeedsCompile?: boolean;
  installedTestingBundle?: string | null;
  /** The tests explicitly named by the user, when fixed. */
  testTargets?: string[];
  /** The user named the tests to run; the author's own tests are not added. */
  testTargetsFixed?: boolean;
  canTest?: (file: string) => boolean;
  /** A single-result delivery: the author revises derived design itself instead of returning it to the design owner. */
  ownsDerivedDesign?: boolean;
  /** Where the current profile documents executable device steps; rendered into the independent tool selection. */
  deviceStepGuide?: string;
  retryAfter?: string;
  authorityBasis?: string;
  /** A local design issue can reopen when its own addressed design point changes. */
  designRefs?: Readonly<Record<string, string>>;
  direct?: boolean;
  combination?: boolean;
  verifyOnly?: boolean;
  publicationFeedback?: PublicationFeedback;
  publicationResponse?: PublicationResponse;
  deadline?: string;
  signal?: AbortSignal;
  history(): GoalRunEvent[];
  yieldAtBoundary?(): boolean;
  emit(event: Record<string, unknown>): void;
  /** `session` resumes that provider session for a handback; absent starts a fresh one. */
  invoke(label: Label, prompt: string, material: Material, session?: string): Promise<DesignRepairInvokeOutcome>;
  runTool(operation: WorkUnitToolOperation, candidate: string, selector: string, candidateInputs: readonly string[],
    compileForTesting?: boolean, explicitSelection?: boolean, freshObservation?: boolean): Promise<WorkUnitToolObservation>;
}

export interface WorkUnitDesignFeedback {
  result: WorkUnitEvidenceResult;
  ref: string;
  attempted: string;
  reason: string;
}

type Outcome = { status: 'complete' | 'verified' | 'handoff' | 'transferred' | 'wait'; detail: string; noProgress?: boolean;
   waitKind?: 'human'; design?: WorkUnitDesignFeedback[]; publicationResponse?: PublicationResponse; publicationDesignNeeded?: boolean };
type Row = Record<string, unknown>;
function object(value: unknown): Row | undefined {
  return value && typeof value === 'object' && !Array.isArray(value) ? value as Row : undefined;
}
/** A list field accepts one object or an array of them. */
function rows(value: unknown): Row[] {
  return Array.isArray(value) ? value.map(object).filter((item): item is Row => !!item) : object(value) ? [object(value)!] : [];
}
function text(value: unknown): string | undefined { return typeof value === 'string' && value.trim() ? value.trim() : undefined; }
function strings(input: unknown): string[] { return Array.isArray(input) ? input.flatMap(value => text(value) ?? []) : []; }
function response(output?: string): Row | undefined { return readReplyObject(output).value; }

export function publicationOwnerResponse(projectRoot: string, output: string | undefined, feedback: PublicationFeedback): PublicationResponse | undefined {
  const reply = object(response(output)?.publication_response);
  const explanation = text(reply?.explanation);
  const evidence = strings(reply?.evidence_refs);
  if (reply?.feedback_invoke_id !== feedback.feedback_invoke_id || !explanation || !evidence.length) return;
  if (!evidence.every(ref => {
    try { return fs.statSync(realProjectPath(projectRoot, ref.split('#', 1)[0], 'Story 原责任方查证原件')).isFile(); }
    catch { return false; }
  })) return;
  return { feedback_invoke_id: feedback.feedback_invoke_id, explanation, evidence_refs: evidence };
}

function verificationNumber(value: unknown): number | undefined {
  if (typeof value === 'number' && Number.isInteger(value)) return value;
  if (typeof value === 'string' && value === value.trim() && /^(?:0|[1-9][0-9]*)$/u.test(value)) return Number(value);
}

function verificationChoice(projectRoot: string, reply: Row | undefined, numbers: readonly number[], feedback: readonly WorkUnitEvidenceResult[]) {
  const problems: string[] = [];
  if (reply?.deliver !== undefined && typeof reply.deliver !== 'boolean') problems.push('deliver 须为 true 或 false。');
  const selected = new Set<number>();
  if (reply?.verify === 'all') numbers.forEach(number => selected.add(number));
  else if (reply?.verify !== undefined) {
    if (!Array.isArray(reply.verify) || !reply.verify.length) problems.push('verify 须为 "all" 或至少一个本工作单元的承诺编号。');
    else for (const value of reply.verify) {
      const number = verificationNumber(value);
      if (number === undefined) problems.push(`独立核验编号 ${JSON.stringify(value)} 须为整数或标准十进制编号字符串。`);
      else if (!numbers.includes(number)) problems.push(`独立核验编号 ${JSON.stringify(value)} 不属于当前工作单元。`);
      else selected.add(number);
    }
  }
  const challenges: ExpectationChallenge[] = [];
  const rawChallenges = reply?.challenge === undefined ? [] : Array.isArray(reply.challenge) ? reply.challenge : [reply.challenge];
  if (reply?.challenge !== undefined && !rawChallenges.length) problems.push('challenge 至少需要一项带原件的异议。');
  for (const [index, entry] of rawChallenges.entries()) {
    const row = object(entry);
    if (!row) {
      problems.push(`第 ${index + 1} 项 challenge 须给出承诺编号、具体异议和原件位置。`);
      continue;
    }
    const number = verificationNumber(row.expectation);
    if (number === undefined || !numbers.includes(number)) {
      problems.push(`异议编号 ${JSON.stringify(row.expectation)} ${number === undefined
        ? '须为整数或标准十进制编号字符串' : '不属于当前工作单元'}。`);
      continue;
    }
    const reason = text(row.reason);
    const evidence = [...new Set(strings(row.evidence).flatMap(reference => {
      const [file] = reference.split('#', 1);
      try {
        const original = realProjectPath(projectRoot, file, '核验异议原件');
        if (!fs.statSync(original).isFile()) throw new Error('不是可读文件');
        return path.relative(projectRoot, original).replace(/\\/g, '/') + reference.slice(file.length);
      } catch {
        problems.push(`异议编号 ${JSON.stringify(number)} 的原件位置无法读取：${reference}。`);
        return [];
      }
    }))].sort();
    if (!reason || !evidence.length) {
      problems.push(`异议编号 ${JSON.stringify(number)}：须指向本工作单元的承诺，并给出具体异议、原件或来源位置。`);
      continue;
    }
    if (!feedback.some(item => item.expectation_number === number && item.status === 'satisfied')) {
      problems.push(`独立预期 ${number} 当前没有可质疑的满足结论，可用 verify 重新核对。`);
      continue;
    }
    selected.add(number);
    const challenge = { expectation: number, reason, evidence };
    if (!challenges.some(item => stableStringify(item) === stableStringify(challenge))) challenges.push(challenge);
  }
  return { numbers: numbers.filter(number => selected.has(number)), challenges, reason: text(reply?.verify_reason), problems };
}

function sameVerification(left: OwnerVerification, right: OwnerVerification) {
  return stableStringify(left.numbers) === stableStringify(right.numbers)
    && stableStringify(left.challenges) === stableStringify(right.challenges);
}
/** Where and why a non-empty return cannot be read as the requested JSON object. */
function unreadable(output?: string): string | undefined {
  const read = readReplyObject(output);
  return read.value ? undefined : read.problem;
}

function requestedTools(input: ConstructionOptions): Array<WorkUnitToolOperation['operation']> {
  return typeof input.requestedTools === 'function' ? input.requestedTools() : input.requestedTools;
}

const acceptanceOperations = (operations: readonly WorkUnitToolOperation['operation'][] | undefined) =>
  stableStringify(operations?.filter(operation => operation !== 'compile'));

const remainingRequiredChecks = (required: readonly WorkUnitToolOperation['operation'][], tools: readonly WorkUnitToolObservation[] = []) =>
  required.filter(operation => !tools.some(tool => tool.operation === operation
    && (tool.successful || operation === 'compile' && tool.conclusive_failure)));

const operationInputs = (operation: WorkUnitToolOperation): string[] => operation.operation === 'ut' ? operation.test_targets ?? []
  : operation.operation === 'testing' ? [...operation.device_plan?.length || !operation.test_plan ? [] : [operation.test_plan],
    ...(operation.cases ? [operation.cases] : [])] : [];

function namedUtSources(projectRoot: string, sources: readonly RequestSource[]) {
  const mentions = sources.flatMap(source => (source.continuation ? '' : source.text ?? '').split(/[。！？；;!?\r\n]/u).flatMap(clause => {
    const files = [...namedRequestPaths(projectRoot, clause).keys()].filter(file => /\.(?:test|spec)\.(?:[cm]?[jt]sx?|ets)$/i.test(file));
    return files.length ? [{ source: source.source_ref, clause: clause.trim(), files }] : [];
  }));
  return [...new Map(mentions.map(item => [item.clause, item])).values()];
}

function namedUtFacts({ projectRoot, feature, runId }: ConstructionOptions, named: ReturnType<typeof namedUtSources>,
  history: readonly GoalRunEvent[], candidate: string, tools: readonly WorkUnitToolObservation[]): string {
  if (!named.length) return '';
  const visible = new Set(tools.filter(tool => tool.operation === 'ut' && tool.executed).map(tool => tool.invoke_id));
  const current = visible.size
    ? readCurrentWorkUnitTools(projectRoot, feature, runId, history, candidate).filter(tool => visible.has(tool.invoke_id)) : [];
  const actual = workUnitUtExecutedFiles(projectRoot, history, current);
  const files = [...new Set(named.flatMap(item => item.files))];
  return [
    `原文点名的 UT 文件：${files.join('、')}。`,
    ...named.map(item => `原句 ${item.source}：${item.clause}`),
    `同候选已实跑：${files.filter(file => actual.has(file)).map(file => `${file}（原件 ${actual.get(file)}）`).join('、') || '无'}。`,
    `同候选未确认实跑：${files.filter(file => !actual.has(file)).join('、') || '无'}。`,
  ].join('\n');
}

const readbackProblem = (problem: string) => problem.replace(/"[^"\n]*"|'[^'\n]*'/gu, '‹内容›');

function repeatedReadback(calls: readonly { output?: string; at?: string }[], latest: string, mayRetry: (at?: string) => boolean): boolean {
  return calls.filter(call => {
    const problem = unreadable(call.output);
    return problem && !mayRetry(call.at) && readbackProblem(problem) === readbackProblem(latest);
  }).length >= 2;
}

/** Device cases as the independent wrote them; the runner renders the provider's plan and checks it before running. */
function deviceCases(value: unknown): WorkUnitToolOperation['device_plan'] {
  const entries = Array.isArray(value) ? value : rows(value);
  const cases = entries.map(entry => object(entry) ?? {}).map(row => ({ id: text(row.id) ?? '', name: text(row.name), precondition: text(row.precondition),
    steps: Array.isArray(row.steps) ? row.steps : [], expected: text(row.expected) ?? '', acceptance: strings(row.acceptance) }));
  return cases.length ? cases : undefined;
}

function reuseDeviceCases(input: ConstructionOptions, tool: WorkUnitToolOperation | undefined, originals: readonly WorkUnitToolObservation[],
  history: readonly GoalRunEvent[]): { runnable?: WorkUnitToolOperation; reused: WorkUnitToolObservation[] } {
  const cases = tool && independentDeviceCases(tool);
  if (!cases) return { runnable: tool, reused: [] };
  const available = new Map<string, WorkUnitToolObservation>();
  for (const original of originals) {
    if (original.operation !== 'testing' || !workUnitToolCurrent(input.projectRoot, input.frameworkRoot, original)) continue;
    const start = history.find(event => event.type === 'harness_start' && event.invoke_id === original.invoke_id);
    const subject = start && 'work_unit_subject' in start ? start.work_unit_subject as ToolSubject : undefined;
    if (!subject || input.installedTestingBundle === null || subject.installed_target?.bundle !== input.installedTestingBundle) continue;
    const selected = subject.selection;
    const previous = selected && independentDeviceCases(selected);
    if (!previous) continue;
    const observed = observedWorkUnitDeviceCases(input.projectRoot, original);
    for (const item of previous) if (observed.has(normalizeTcToken(item.id))) available.set(stableStringify(item), original);
  }
  const reused = new Set<WorkUnitToolObservation>();
  const remaining = cases.filter(item => {
    const original = available.get(stableStringify(item));
    if (!original) return true;
    reused.add(original);
    return false;
  });
  return { runnable: remaining.length ? { ...tool!, device_plan: remaining } : undefined, reused: [...reused] };
}

/** A reply carries one device plan: the testing entry's own, else the one returned beside the tool list. */
function selectedTools(reply: Row | undefined, mandatory: readonly WorkUnitToolOperation['operation'][],
  reusableSelections: ReadonlyMap<WorkUnitToolOperation['operation'], WorkUnitToolOperation>): WorkUnitToolOperation[] {
  const plan = deviceCases(reply?.device_plan);
  const tools: WorkUnitToolOperation[] = selectedWorkUnitToolRows(reply?.tools).map(input => ({ operation: input.operation,
    test_targets: input.operation === 'ut' && input.test_targets === undefined ? undefined : strings(input.test_targets),
    test_plan: text(input.test_plan), cases: text(input.cases),
    device_plan: deviceCases(input.device_plan) ?? (input.operation === 'testing' ? plan : undefined),
  }));
  for (const operation of mandatory) if (!tools.some(tool => tool.operation === operation)) {
    tools.push(operation === 'testing' && plan ? { operation, device_plan: plan } : reusableSelections.get(operation) ?? { operation });
  }
  return [...new Map(tools.map(tool => [stableStringify(tool), tool])).values()]
    .sort((a, b) => Number(b.operation === 'compile') - Number(a.operation === 'compile'));
}

function toolChoiceProblems(reply: Row | undefined): string[] {
  if (reply?.tools === undefined) return [];
  const entries = Array.isArray(reply.tools) ? reply.tools : [reply.tools];
  return entries.flatMap((entry, index) => selectedWorkUnitToolRows(entry).length ? []
    : [`第 ${index + 1} 项 tools 的操作不受支持：${JSON.stringify(object(entry)?.operation ?? entry)}。`]);
}

function missedDeviceObservations(input: ConstructionOptions, candidate: string, history: readonly GoalRunEvent[],
  evidenceIndex: number, verdict: string | undefined, tools: readonly WorkUnitToolObservation[],
  selections: readonly ReturnType<typeof invocationRecords>[number][], missing: readonly WorkUnitEvidenceResult[]) {
  const before = history.slice(0, evidenceIndex);
  const testing = tools.filter(tool => tool.operation === 'testing');
  const claims = rows(response(verdict)?.results);
  const started = before.flatMap(event => {
    if (event.type !== 'harness_start' || event.candidate_sha256 !== candidate || event.work_unit_evidence_tool !== 'testing'
      || !('work_unit_subject' in event)) return [];
    const cases = (event.work_unit_subject as ToolSubject).selection?.device_plan;
    return cases?.length ? [{ id: event.invoke_id, cases }] : [];
  });
  const roundFor = (id: string | undefined) => selections.find(call => id?.startsWith(call.invokeId + '-tool-'));
  const returnedCases = testing.flatMap(tool => {
    if (started.some(item => item.id === tool.invoke_id)) return [];
    // A selected operation may return a real startup gap before producing a harness start.
    const reply = response(roundFor(tool.invoke_id)?.output);
    const cases = selectedTools(reply, [], new Map()).flatMap(operation => operation.operation === 'testing' ? operation.device_plan ?? [] : []);
    return cases.length ? [{ id: tool.invoke_id, cases }] : [];
  });
  const caseKey = (plan: NonNullable<WorkUnitToolOperation['device_plan']>[number]) =>
    stableStringify([normalizeTcToken(plan.id), plan.expected, plan.acceptance]);
  return testing.flatMap(tool => {
    const ownPlan = started.find(item => item.id === tool.invoke_id)?.cases;
    const issued = before.find(event => event.type === 'harness_end' && event.invoke_id === tool.invoke_id
      && event.candidate_sha256 === candidate)?.work_unit_tool_result;
    if (!tool.executed || !ownPlan || !issued || stableStringify(issued) !== stableStringify(tool)
      || !workUnitToolCurrent(input.projectRoot, input.frameworkRoot, tool)) return [];
    const report = tool.evidence.find(file => path.basename(file.path) === 'script-report.json');
    if (!report || !claims.length) return [];
    try {
      const { checks } = JSON.parse(fs.readFileSync(path.resolve(input.projectRoot, report.path), 'utf8')) as { checks?: CheckResult[] };
      return (checks ?? []).flatMap(check => {
        if (check.id !== 'request_device_native' || check.status !== 'FAIL' || check.failure_kind) return [];
        const source = (check.structured as { request_device_case_source?: { original?: string } } | undefined)?.request_device_case_source?.original;
        if (!source || !tool.observations?.some(file => file.path === source)) return [];
        const result = JSON.parse(fs.readFileSync(path.resolve(input.projectRoot, source), 'utf8')) as CaseResultV1;
        const plan = ownPlan.find(item => normalizeTcToken(item.id) === result.id);
        if (!plan || result.execution !== 'aborted' || result.steps.length !== plan.steps.length) return [];
        const related = [...started, ...returnedCases].filter(item => item.cases.some(test => caseKey(test) === caseKey(plan)));
        // Multiple operations from one selection belong to the same round. Only this verifier's later selection consumes the repair.
        const rounds = new Set(related.flatMap(item => roundFor(item.id)?.invokeId ?? []));
        if (rounds.size > 1) return [];
        const failed = result.steps.find(step => step.outcome.status === 'failed' && step.device_session === true
          && result.steps.some(later => later.index > step.index && later.outcome.status === 'blocked'
            && later.outcome.cause.type === 'prior_step' && later.outcome.cause.step_index === step.index));
        if (!failed) return [];
        const relatives = tool.observations.filter(file => file.path.startsWith(path.posix.dirname(source) + '/')
          && failed.artifacts.some(artifact => artifact.sha256 === file.sha256)).map(file => file.path);
        if (!relatives.length) return [];
        const cited = claims.filter(row => strings(row.evidence).some(reference =>
          [source, ...relatives].includes(reference.split('#')[0].replace(/\\/g, '/'))));
        const observations = cited.filter(row => row.status === 'missing_evidence' && row.author_action === false
          && missing.some(item => item.expectation_number === row.expectation)
          && !cited.some(other => other.expectation === row.expectation && (other.status === 'counterexample' || other.author_action === true)));
        const triedSteps = related.flatMap(item => item.cases.filter(test => caseKey(test) === caseKey(plan)).map(test => stableStringify(test.steps)));
        return observations.length ? [{ plan, source, step: failed.index, numbers: observations.map(row => row.expectation), triedSteps }] : [];
      });
    } catch { return []; }
  });
}

function resultText(results: readonly WorkUnitEvidenceResult[], missing: readonly string[] = [], showReadback = false): string {
  return [...missing, ...results.filter(result => result.status !== 'satisfied'
    || showReadback && result.actual.split('\n').some(line => line.startsWith(TOOL_READBACK_NOTICE))).map(result =>
    `${result.expectation.source_ref}；初态 ${result.expectation.initial_state}；${result.expectation.action} → ${result.expectation.expected_result}\n${result.actual}\n原件 ${result.evidence.join('、')}\n关闭条件 ${result.expectation.close_condition}`)].join('\n');
}

const verdictNames = { satisfied: '满足', counterexample: '反例', missing_evidence: '缺证' };
const verdictHeading = (result: WorkUnitEvidenceResult) => `反馈：独立预期 ${result.expectation_number} · ${verdictNames[result.status]}`;

function verdictText(input: ConstructionOptions, results: readonly WorkUnitEvidenceResult[], history: GoalRunEvent[]): string {
  return results.map(result => [
    verdictHeading(result),
    result.actual,
    `原件 ${feedbackOriginals(input, result, history).join('、') || '无'}`,
    `关闭条件 ${result.expectation.close_condition}`,
    ...(result.author_action === true ? ['独立方指出此项需要负责人处理。'] : []),
    ...(result.status === 'missing_evidence' && result.author_action !== true
      ? [`可用 verify:[${result.expectation_number}] 请独立方补证或重验。`] : []),
  ].join('\n')).join('\n\n');
}

function verificationSummary(results: readonly WorkUnitEvidenceResult[]): string {
  return Object.entries(verdictNames).map(([status, label]) => {
    const numbered = results.filter(result => result.status === status).map(result => result.expectation_number);
    return `${label} ${numbered.length} 项${numbered.length ? `（原编号 ${numbered.join('、')}）` : ''}`;
  }).join('，');
}

const noPostActionScreenHeading = '未引用动作后画面的已满足原编号：';

function noPostActionScreenNotice(scope: readonly number[], entries: readonly { expectation_number?: number }[] | undefined,
  instructions: readonly (string | undefined)[]): string | undefined {
  if (!entries?.length) return;
  const sent = new Set(instructions.flatMap(instruction => (instruction ?? '').split('\n').flatMap(line =>
    line.startsWith(noPostActionScreenHeading) ? line.slice(noPostActionScreenHeading.length).split('。', 1)[0].split('、').map(Number) : [])));
  const remaining = scope.filter(number => !sent.has(number) && entries.some(item => item.expectation_number === number));
  if (remaining.length) return `${noPostActionScreenHeading}${remaining.join('、')}。这些结论仍按各自有效原件能证明的事实判断。`;
}

/** Compare the rejection independently of echoed attempts to locate or quote its basis. */
function verificationIssueFacts(issues: readonly string[], output: string | undefined, tools: readonly WorkUnitToolObservation[],
  readbackFacts?: ReadonlyMap<string, readonly string[]>): readonly (readonly string[])[] {
  const reply = response(output);
  const refs = rows(reply?.results).flatMap(item => strings(item.evidence));
  const quotes = rows(reply?.corrections).flatMap(item => [text(item.source_anchor), text(item.source_requirements), ...strings(item.source_requirements)]
    .flatMap(quote => quote ? [JSON.stringify(quote)] : []));
  const locations = [...new Set([...refs, ...refs.map(ref => ref.split('#', 1)[0]),
    ...tools.flatMap(tool => [...tool.evidence, ...tool.observations ?? []].map(ref => ref.path))]
    .filter(Boolean).map(ref => ref.replace(/\\/g, '/')))];
  locations.sort((left, right) => right.length - left.length);
  return issues.map(issue => {
    const facts = readbackFacts?.get(issue);
    if (facts) return facts;
    const comparable = issue.includes('的订正未采信。')
      ? quotes.reduce((detail, quote) => detail.split(quote).join('<引语>'), issue).replace(/<引语>(?:、<引语>)+/gu, '<引语>') : issue;
    const normalized = locations.reduce((detail, ref) => detail.split(ref).join('<原件>'), comparable.replace(/\\/g, '/'))
      .replace(/<原件>(?:[、；]\s*<原件>)+/gu, '<原件>').replace(/\s+/gu, ' ').trim();
    return [normalized];
  });
}

function verdictFacts(result: WorkUnitEvidenceResult): string {
  // The first reference is the independent handback when it is present. A new copy of the same finding can have a new handback path.
  const [first, ...evidence] = result.evidence;
  return stableStringify({ ...result, evidence: first && /^phases\/work-unit-verifier\/[^/]+\/construction-output\.txt$/u
    .test(first.replace(/\\/g, '/')) ? evidence : result.evidence });
}

function ownerToolFeedbackText(projectRoot: string, tools: readonly WorkUnitToolObservation[], previous: readonly WorkUnitToolObservation[]): string[] {
  const returned = new Map(previous.map(tool => [tool.invoke_id, tool]));
  return tools.map(tool => {
    const status = tool.successful ? '通过' : tool.conclusive_failure ? '须处理' : '缺证';
    const reportName = tool.operation === 'compile' ? 'compile-report.json' : 'script-report.json';
    const entry = tool.evidence.find(ref => path.basename(ref.path) === reportName) ?? tool.evidence[0] ?? tool.observations?.[0];
    const locator = entry ? `原件 ${entry.path}。` : '';
    const earlier = returned.get(tool.invoke_id);
    if (earlier && stableStringify(earlier) === stableStringify(tool))
      return `沿用当前候选已交回的实际检查${status} ${tool.operation}。调用 ${tool.invoke_id}。${locator}`;
    const followup = tool.conclusive_failure ? '以当前候选上相同检查通过作为关闭条件。'
      : tool.successful ? '' : '报告实际阻碍、谁能补和续点，继续可执行事项。';
    const cases = renderUtCaseLocations(projectRoot, tool);
    return [`实际检查${status} ${tool.operation}：${tool.detail}。调用 ${tool.invoke_id}。${locator}${followup}`, cases]
      .filter(Boolean).join('\n');
  });
}

function feedbackOriginals(input: ConstructionOptions, entry: WorkUnitEvidenceResult, originals = input.history()): string[] {
  return [...new Set(entry.evidence.flatMap(reference => {
    const paths = originals.find(event => event.type === 'harness_end' && event.invoke_id === reference)?.work_unit_tool_result?.evidence;
    if (paths?.length) return paths.map(file => file.path);
    const raw = path.resolve(input.runDir, reference);
    return fs.existsSync(raw) ? [path.relative(input.projectRoot, raw).replace(/\\/g, '/')] : [reference];
  }))];
}

/** What a tool actually observed, without invocation ids or report paths: rerunning the same state compares equal. */
function toolDecisionFacts(root: string, tool: WorkUnitToolObservation) {
  const errors = workUnitUtErrorFacts(root, tool);
  if (errors) return ['ut', errors];
  const compile = tool.evidence.find(file => path.basename(file.path) === 'compile-report.json');
  const script = tool.evidence.find(file => path.basename(file.path) === 'script-report.json');
  let findings: string[] = [];
  try {
    if (compile) {
      const report = JSON.parse(fs.readFileSync(path.resolve(root, compile.path), 'utf8')) as { checks?: CheckResult[] };
      findings = (report.checks ?? []).filter(check => isBlockingCheck(check)).flatMap(check =>
        nativeCompileDiagnosticRefs(check, root) ?? [stableStringify([check.id, check.affected_files ?? []])]);
    } else if (script) {
      // Executed cases and failures; per-module requested/actual counts are the native check's first line.
      const report = JSON.parse(fs.readFileSync(path.resolve(root, script.path), 'utf8')) as { checks?: CheckResult[] };
      findings = (report.checks ?? []).flatMap(check => check.id === 'request_test_execution' ? [check.details]
        : /_native$/.test(check.id) ? [`${check.status} ${String(check.details).split('\n', 1)[0]}`]
          : isBlockingCheck(check) ? [stableStringify([check.id, check.failure_kind, check.status, check.details])] : []);
    }
  } catch { /* The original tool state remains a comparable fact. */ }
  return [tool.operation, tool.executed, tool.conclusive_failure, [...new Set(findings)].sort(),
    !tool.executed && !tool.evidence.length ? tool.detail : undefined];
}

function selfChecksNeedHandback(root: string, results: readonly WorkUnitToolObservation[], previouslySent: readonly WorkUnitToolObservation[]) {
  const identity = (tool: WorkUnitToolObservation) => stableStringify(tool.executed ? tool.invoke_id : toolDecisionFacts(root, tool));
  const sent = new Set(previouslySent.map(identity));
  return results.some(tool => !sent.has(identity(tool)));
}

function qualityText(defects: readonly QualityDefect[]): string[] {
  return defects.map((defect, index) => `通读缺陷 ${index}（${defect.consequence}）\n位置 ${defect.location}\n反例 ${defect.counterexample}\n原件 ${defect.evidence.join('、') || '无'}\n关闭条件 ${defect.close_condition}`
    + `${defect.reply ? `\n独立方回应你的不同意：${defect.reply}` : ''}${defect.held ? `\n${HELD.slice(1)}` : ''}`);
}

const disputedIndex = (review: ReviewScope, dispute: Dispute) => review.open.findIndex(open => qualityKey(open) === qualityKey(dispute.defect));

function reviewPrompt(review: ReviewScope): string {
  return [`代码通读：在本次交回 results 的同一调用里，读本候选相对原请求基线的改动${review.files.length ? `：\n${JSON.stringify(review.files)}` : '（本轮没有新的作者改动）'}`
    + `${review.open.length ? `\n并按原关闭条件逐条复核仍开放的通读缺陷（序号对应）：\n${JSON.stringify(review.open)}` : ''}`
    + `${review.disputes?.length ? `\n作者对以下开放缺陷有据不同意（不改、原因及可复核事实）。按原关闭条件和作者给的事实复核：不成立的序号写进 review.closed；仍成立但没有回应作者的新事实的，只把序号写进 review.open，它留在报告里、不再交回作者；有新事实的在 review.open 写 {"defect":序号,"facts":"回应作者的新事实"}，连同事实交回作者：\n${JSON.stringify(review.disputes.map(item => ({ defect: disputedIndex(review, item), reason: item.reason, evidence: item.evidence })))}` : ''}`,
  '只读候选改动及其直接依赖，并核用户原文和原图；读不到或基线不明的如实列入 unread。已有编号的差距只写 results。通读发现漏编的原始承诺且当前产品存在可核差距时写 review.defects，列具体操作与事实、原句或原图对象及来源引用、实际观察原件和可执行关闭条件。缺观察时写缺证据，轻微样式差异写 review.suggestions。',
  '其它没有编号、会造成确定性错误(correctness)、真实越权(authorization)、硬预算失守(budget)或已承诺的完成与自动恢复确定性失败(recovery)的问题也写 review.defects。分层、重复、硬编码等改进意见写 review.suggestions。',
  '开放缺陷逐条按序号交代：按原关闭条件复验已关闭的写进 review.closed，仍未关闭的写进 review.open，不要重抄进 review.defects；没交代的照旧开放。review.defects 只列本轮新发现的不同错误。',
  'results 同级附 "review":{"coverage":{"read":["项目相对路径"],"unread":[{"path":"项目相对路径","reason":"原因"}]},"defects":[{"location":"文件:行或具体行为","consequence":"correctness|authorization|budget|recovery","counterexample":"具体输入或状态→错误结果","evidence":["原件路径#位置"],"close_condition":"可执行的关闭条件"}],"suggestions":["建议"],"closed":[开放缺陷序号],"open":[开放缺陷序号]}。'].join('\n');
}

/** The runner renders the verifier's own review into the unit's review step; the page is display, not a gate. */
function writeReviewReport(input: ConstructionOptions, invokeId: string, candidate: string, output: string | undefined, scope: ReviewScope, original: string): void {
  const review = parseQualityReview(output);
  const dir = workUnitToolDir(input.projectRoot, input.feature, input.runId, 'review', invokeId);
  fs.mkdirSync(dir, { recursive: true });
  const lines = [`# 独立通读 ${input.feature}`, '', `- 候选 ${candidate}；独立调用 ${invokeId}；原件 [construction-output.txt](${path.relative(dir, original).split(path.sep).join('/')})`,
    `- 本轮应读改动 ${scope.files.length} 个；复核开放缺陷 ${scope.open.length} 条`];
  if (!review) lines.push('- 本次交回没有 review 块：通读覆盖与结论均缺，按未通读处理。');
  else lines.push(`- 已读 ${review.coverage.read.length}，未读 ${review.coverage.unread.length}${review.coverage.unread.length ? `：${review.coverage.unread.map(item => `${item.path}（${item.reason}）`).join('；')}` : ''}`,
    `- 新必修（有实际后果）${review.defects.length} 条，其中有具体反例 ${review.defects.filter(item => item.counterexample).length} 条；缺反例或关闭条件而降为建议 ${review.demoted} 条；建议 ${review.suggestions.length} 条；本轮关闭 ${review.closed.length} 条，仍开放 ${review.open.length} 条`,
    '', '## 必修', '', ...(review.defects.length ? qualityText(review.defects).map(item => `- ${item.replace(/\n/g, '；')}`) : ['- 无']),
    '', '## 建议（不触发返修）', '', ...(review.suggestions.length ? review.suggestions.map(item => `- ${item}`) : ['- 无']));
  fs.writeFileSync(path.join(dir, 'review.md'), lines.join('\n') + '\n', 'utf8');
}

function verifierPrompt(input: ConstructionOptions, candidate: string, expectations: readonly WorkUnitExpectation[],
  scope: { numbers: readonly number[]; allNumbers: readonly number[]; feedback: readonly WorkUnitEvidenceResult[]; source: string;
    pendingUserSources: readonly string[]; noPostActionScreen?: string;
    required: readonly WorkUnitToolOperation['operation'][]; testTargets: readonly string[];
    reportedOperations: readonly WorkUnitToolOperation['operation'][] },
  tools?: readonly WorkUnitToolObservation[], missing?: readonly WorkUnitEvidenceResult[], selectionTools?: readonly WorkUnitToolObservation[],
  review?: ReviewScope, skipped: readonly string[] = [], corrections: readonly ExpectationCorrection[] = [], blocked: readonly AuthorUnavailable[] = [],
  verification?: OwnerVerification, challenges = verification?.challenges ?? []): string {
  const { numbers, allNumbers, feedback, pendingUserSources, required, testTargets, reportedOperations } = scope;
  const available = input.allowedTools ?? required;
  const whole = stableStringify(numbers) === stableStringify(allNumbers);
  const remaining = !tools && whole ? remainingRequiredChecks(required, selectionTools) : [];
  const unexecuted = remaining.filter(operation => !selectionTools?.some(tool => tool.operation === operation && tool.executed));
  const failed = remaining.filter(operation => selectionTools?.some(tool => tool.operation === operation && tool.executed && tool.conclusive_failure));
  const partial = remaining.filter(operation => !unexecuted.includes(operation) && !failed.includes(operation));
  const needsInput = unexecuted.filter(operation => available.includes(operation) && !reportedOperations.includes(operation)
    && !selectionTools?.some(tool => tool.operation === operation));
  const blockedChecks = unexecuted.filter(operation => !available.includes(operation));
  const currentTools = tools ?? selectionTools ?? [];
  const hasUnexecuted = currentTools.some(tool => !tool.executed);
  const originals = tools || currentTools.length ? renderToolEvidence(currentTools.map(tool => tool.executed ? tool
    : { ...tool, observations: undefined }), input.projectRoot) : undefined;
  const scoped = new Map(numbers.map((number, index) => [number, expectations[index]]));
  const retained = feedback.filter(item => item.expectation_number !== undefined && scoped.has(item.expectation_number)
    && item.status !== 'missing_evidence' && stableStringify(scoped.get(item.expectation_number)) === stableStringify(item.expectation));
  const needsReview = numbers.filter(number => !retained.some(item => item.expectation_number === number)
    || challenges.some(item => item.expectation === number));
  const toolExamples = [
    { operation: 'compile' }, { operation: 'ut', test_targets: ['项目相对路径'] },
    { operation: 'testing', device_plan: [{ id: 'TC-1', name: '用例名', precondition: '前置条件',
      steps: [{ 一步: '一个对象' }], expected: '可判定的预期', acceptance: ['关联编号，仅作导航'] }] },
  ].filter(item => available.includes(item.operation as WorkUnitToolOperation['operation']));
  return [`独立只读核验 ${input.feature} 的当前候选 ${candidate}。从原始来源核对预期、初态、动作、真实结果及关闭条件。`,
    `本次签发范围为${whole ? '整单' : '局部'}，原承诺编号 ${numbers.join('、')}。${remaining.length ? '能作出结论时按本次签发编号交回。' : '最终判词按本次签发编号逐项交回，通读的改动文件只用于定位。'}`,
    ...(!tools ? [
      `选独立取证操作。获准通道 ${available.join('、') || '无'}。${verification && !whole ? '这次只按所请编号取证。' : ''}`,
      ...(remaining.length ? [
        ...(unexecuted.length ? [`当前候选尚缺必需实际检查：${unexecuted.join('、')}。${blockedChecks.length ? `当前没有可执行通道：${blockedChecks.join('、')}，按实际限制保留缺证。` : ''}`] : []),
        ...(failed.length ? [`必需检查已实跑并有失败：${failed.join('、')}。按逐例原件核对失败和已观察的结果，失败不能计作通过。`] : []),
        ...(partial.length ? [`必需检查已有实跑记录但尚未取得完整结果：${partial.join('、')}。沿已取得的观察和实际限制判断。`] : []),
        ...(needsInput.includes('ut') ? [testTargets.length
          ? `UT 已有${input.testTargetsFixed ? '原请求限定的' : '候选'}目标 ${testTargets.join('、')}。可在 test_targets 指定本次实际执行的文件。`
          : input.testTargetsFixed ? '原请求限定的 UT 目标当前无可执行文件。保留原范围，说明限制。'
          : 'UT 尚缺 test_targets。给出原授权范围内实际包含可执行用例的单测文件。'] : []),
        ...(needsInput.includes('testing') ? ['真机尚缺 device_plan 或 test_plan。给出待观察的用例和步骤，或选现有测试计划。'] : []),
        `选择执行时在 tools 交回操作及输入。可在 results 写已核实的事实和仍缺的观察。${unexecuted.length ? '源码可供定位，不能替代尚未执行的必需检查。' : ''}`,
      ] : ['已有实证足以判断时可直接交 results，否则按仍缺的观察自选获准工具。']),
      ...(toolExamples.length ? [`工具输入例如 ${JSON.stringify({ tools: toolExamples })}。`] : []),
      ...(available.includes('ut') ? ['UT 的 test_targets 选择原授权范围内可执行的用例文件。注册入口只供定位，单列不能执行。用户已限定目标时保留该范围。'] : []),
      ...(available.includes('testing') ? ['真机步骤每步一个对象，沿本 profile 原生格式。也可用 test_plan 指定现有计划，无蓝图时可附 cases 指定原用例。真机通常在工具识别的末个计划界面操作前，以及用例结束或中止后尝试采集画面。操作之后可能还有等待或断言，其它中间时点无自动采集保证。'] : []),
      ...(input.deviceStepGuide && available.includes('testing') ? [input.deviceStepGuide] : []),
    ] : []),
    ...(pendingUserSources.length ? [`按随本请求提供的用户原件 ${pendingUserSources.join('、')} 核对其适用的承诺。${whole ? '本次按当前来源逐项交回；未受影响的承诺可沿用实际原件。' : '本次只交回签发的编号。'}`] : []),
    ...(needsReview.length && !(whole && pendingUserSources.length) ? [`待补证或复核的原编号 ${needsReview.join('、')}。`] : []),
    ...(retained.length ? [`已有当前候选判词 ${retained.map(item => `${item.expectation_number}（${verdictNames[item.status]}）`).join('、')}。结论仍成立时可沿用有效原件，仍按原编号交回结论。有异议或新事实时按本次依据复核。`] : []),
    ...(scope.noPostActionScreen ? [scope.noPostActionScreen] : []),
    scope.source, input.design, `现行独立预期（expectation 为原承诺编号）：\n${JSON.stringify(expectations.map((item, index) => ({ expectation: numbers[index], ...item })))}`,
    ...(verification?.reason ? [`负责人请你留意：${verification.reason}。按原始来源和原件独立判断。`] : []),
    interpretationGuidance,
    ...(challenges.length ? [`负责人质疑以下满足结论。直接打开所指原件或用户来源，独立判断并说明理由：\n${JSON.stringify(challenges)}。证实原判时说明异议为何不成立。原结论缺依据时，返回 status="missing_evidence" 并具体说明缺口。发现反例时给出足以推翻原判的可核对事实和位置。同一原件有新事实时说明具体事实。`] : []),
    ...(corrections.length ? [`已按来源订正的承诺：\n${JSON.stringify(corrections)}`] : []),
    expectationCorrectionInstruction,
    ...(blocked.length ? [`作者实际尝试后报告以下事项：\n${JSON.stringify(blocked)}。重读所指用户原件，沿原编号订正，或引用来源位置说明现行判据为何成立。按当前原件说明仍需处理的差距或证据缺口。`] : []),
    ...(missing?.length ? [`本次仍缺必需实证的承诺及相关原件：\n${JSON.stringify(missing.map(item => ({
      expectation: item.expectation_number, missing: item.actual,
    })))}`] : []),
    ...(originals ? [`${tools ? '本候选的真实工具原件' : hasUnexecuted ? '当前候选的工具回执' : '当前候选可复用的实跑原件，按实际用例和观察使用，报告索引供定位'}：\n${originals}`
      + (hasUnexecuted ? '\n未取得实证的回执及其原件只供定位实际障碍。' : '')
      + (tools ? '\n分别说明实际业务失败和设备、能力或框架限制。' : '')] : []),
    ...(available.includes('testing') ? ['画面说明采集时实际可见的状态。核对变化时用可区分前后的观察，原生等待通过只证明其检查条件。用前屏证明早先的动作结果时引用同用例画面和对应实跑步骤（case-result.json#/steps/N，N 为对应实跑动作的零基索引）。核对末次动作使用对应后屏，未到观察点如实写缺口。\n对照用户原图和候选同状态的真机图核对布局、图位与可复用资源。仅来自图示且不影响布局与行为的轻微样式差异可列建议；用户明确要求的细节按原话。'] : []),
    'UT 引用可定位的逐例结果或实跑断言。汇总次数只说明执行。新发现的取证盲区可以用来复核本次范围内的类似结论。',
    ...(skipped.length ? [`本次预检未接纳的操作或用例未运行：\n${[...new Set(skipped)].join('\n')}\n缺这些观察的承诺如实写 missing_evidence。原授权内的选证问题由独立方修正，仍缺时写 author_action=false。`] : []),
    `${tools ? '最终返回 JSON' : '交回判词时用 JSON'} {"results":[{"expectation":0,"status":"satisfied|counterexample|missing_evidence","actual":"动作、实际结果及仍缺的事实","evidence":["项目相对路径#/JSON/观察位置","源码路径#L12-L16"],"author_action":false}]}。按原编号写事实、出处和结论。可用获准 tools，确需写入才标 author_action=true。`,
    '撤回满足时写明缺失的事实。用同一原件改判反例时在 new_fact 写新增的实证。'
      + (retained.some(item => item.status === 'counterexample') ? '复核同一候选、同一判据上的源码反例，确认原判误读时，在 evidence 引用同一文件中此前未采用且能直接核对该承诺的事实，在 new_fact 说明原观察为何不能支撑反例。仅换标签或找到另一处碰巧符合要求的内容时，仍按实际反例交回。' : '')
      + '按订正后判满足时在结果的 source_requirements 列原件证明的现行用户条件；反例列实际违反的条件，用 failed_assumptions 指出受到反例的原模型假设。',
    ...(review ? [reviewPrompt(review)] : []),
  ].join('\n\n');
}

function constructionReturnRef(dir: string, managed: boolean | undefined): string {
  return managed ? path.join(dir, 'design-result.json') + '#/outcome/output' : path.join(dir, 'agent-output.log');
}

function publishEvidence(input: ConstructionOptions, candidate: string, call: { invokeId: string; dir: string; output?: string }): string {
  const output = path.join(call.dir, 'construction-output.txt');
  fs.writeFileSync(output, call.output ?? '', 'utf8');
  input.emit({ type: 'work_unit_evidence', phase: CONSTRUCTION_VERIFIER, candidate_sha256: candidate, invoke_id: call.invokeId,
    original: { path: path.relative(input.runDir, output).replace(/\\/g, '/'), sha256: createHash('sha256').update(call.output ?? '').digest('hex') } });
  return output;
}

function invocationRecords(input: Pick<ConstructionOptions, 'runDir' | 'history'>, label: Label) {
  const events = input.history();
  return events.flatMap((event, index) => {
    if (event.type !== 'agent_invoke_start' || event.phase !== label || !event.invoke_id) return [];
    const original = readExecutionRequestOriginal(input.runDir, event.invoke_id, events);
    const end = events.slice(index + 1).find(row => row.type === 'agent_invoke_end' && row.invoke_id === event.invoke_id);
    if (!original || !end || !handbackInvocationCompleted(input.runDir, original, end, events)) return [];
    if (label === CONSTRUCTION_VERIFIER && !verifiedReadonlyReturn(input.runDir, original, end, events)) return [];
    const dir = path.join(input.runDir, path.dirname(original.reference.path));
    const archived = path.join(dir, 'design-result.json');
    const handback = acceptedSessionReport(input.runDir, original, events);
    const details = handback?.report.details;
    const archivedOutcome = details == null && fs.existsSync(archived)
      ? (JSON.parse(fs.readFileSync(archived, 'utf8')) as { outcome?: DesignRepairInvokeOutcome }).outcome : undefined;
    const log = path.join(dir, 'agent-output.log');
    const output = details ?? archivedOutcome?.output ?? readInvokeFinalText('', log, original.request.context.adapter) ?? undefined;
    const authorReturn = label === CONSTRUCTION_AUTHOR && original.request.write_boundary?.executionRole === 'author'
      ? { feature: original.request.context.feature, runId: original.request.context.runId,
        path: details != null && handback?.event.handoff_report ? path.join(input.runDir, handback.event.handoff_report.path)
          : archivedOutcome?.output != null ? archivedOutcome.invokeId === event.invoke_id ? archived : undefined : log }
      : undefined;
    return [{ invokeId: event.invoke_id, dir, at: end.ts, index, session: end.provider_session_id,
      instruction: original.request.context.instruction,
      outputPath: handback?.event.handoff_report?.path ? path.join(input.runDir, handback.event.handoff_report.path)
        : fs.existsSync(archived) ? archived : log,
       authorReturn, usableReturn: archivedOutcome?.ok !== false,
       segments: original.request.context.workInput?.material.segments ?? [],
      material: original.request.context.workInput?.material.segments.at(-1) as Material | undefined, output }];
  });
}

function constructionPublicationResponse(projectRoot: string, authors: ReturnType<typeof invocationRecords>, feedback: PublicationFeedback) {
  const returned = authors.filter(call => {
    const signed = call.material && 'feedback' in call.material ? call.material.publication_feedback : undefined;
    return call.usableReturn && !!call.authorReturn?.path && signed?.feedback_invoke_id === feedback.feedback_invoke_id
      && (!feedback.response_pending_owner || signed.response_pending_owner
        && stableStringify(signed.response) === stableStringify(feedback.response)
        && stableStringify(signed.response_evidence) === stableStringify(feedback.response_evidence));
  })
    .flatMap(call => {
      const reply = publicationOwnerResponse(projectRoot, call.output, feedback);
      const designRequired = rows(response(call.output)?.cannot_continue).find(item => item.responsibility === 'local_design'
        && typeof item.design_ref === 'string' && typeof item.reason === 'string' && typeof item.attempted === 'string');
      return reply ? [{ response: reply, invokeId: call.invokeId, index: call.index, designRequired }] : [];
    });
  const latest = returned.at(-1);
  return latest && returned.find(call => stableStringify([call.response, call.designRequired]) === stableStringify([latest.response, latest.designRequired]));
}

/** The original signed author material and its accepted response are the recovery source. */
export function readConstructionPublicationResponse(projectRoot: string, runDir: string, events: GoalRunEvent[], feedback: PublicationFeedback) {
  return constructionPublicationResponse(projectRoot, invocationRecords({ runDir, history: () => events }, CONSTRUCTION_AUTHOR), feedback);
}

export function readConstructionPublicationVerification(runDir: string, events: GoalRunEvent[], feedback: PublicationFeedback,
  reply: PublicationResponse, candidate: string | undefined, after = -1) {
  return invocationRecords({ runDir, history: () => events }, CONSTRUCTION_VERIFIER).filter(call => {
    const material = call.material;
    return call.usableReturn && call.index > after && material && 'tools' in material && material.candidate_sha256 === candidate
      && material.publication_feedback?.feedback_invoke_id === feedback.feedback_invoke_id
      && stableStringify(material.publication_response) === stableStringify(reply)
      && events.some(event => event.type === 'work_unit_evidence' && event.invoke_id === call.invokeId);
  }).at(-1);
}

function selfCheckHandbacks(authors: ReturnType<typeof invocationRecords>, matches: (candidate: string, index: number) => boolean) {
  const receipts: WorkUnitToolObservation[] = [];
  const selections = new Set<string>();
  for (const [index, call] of authors.entries()) {
    const material = call.material;
    if (!material || !('feedback' in material) || !material.self_checks?.length || !matches(material.candidate_sha256, call.index)) continue;
    receipts.push(...material.self_checks);
    for (const operation of selectedTools(response(authors[index - 1]?.output), [], new Map())) {
      selections.add(stableStringify(operation));
    }
  }
  return { receipts, selections };
}

export function readConstructionChoices(projectRoot: string, runDir: string, events: GoalRunEvent[], numbers: readonly number[],
  matches: (candidate: string, index: number) => boolean) {
  const authors = invocationRecords({ runDir, history: () => events }, CONSTRUCTION_AUTHOR).filter(call => call.material && 'feedback' in call.material);
  const returns = authors.flatMap(call => {
    const material = call.material;
    if (!material || !('feedback' in material) || !Array.isArray(material.feedback)) return [];
    const reply = response(call.output);
    return [{ candidate: material.candidate_sha256, index: call.index, invokeId: call.invokeId, reply,
      ...verificationChoice(projectRoot, reply, numbers, material.feedback) }];
  });
  const last = returns.at(-1);
  const reply = last?.reply;
  const lastCall = authors.at(-1);
  const publication = lastCall?.material && 'feedback' in lastCall.material ? lastCall.material.publication_feedback : undefined;
  const publicationReply = publication && lastCall?.usableReturn && lastCall.authorReturn?.path
    ? publicationOwnerResponse(projectRoot, lastCall.output, publication) : undefined;
  const publicationVerified = !!publicationReply && reply?.deliver === true && !!last && invocationRecords({ runDir, history: () => events }, CONSTRUCTION_VERIFIER).some(call => {
    const material = call.material;
    return call.usableReturn && call.index > last.index && material && 'tools' in material && matches(material.candidate_sha256, call.index)
      && material.publication_feedback?.feedback_invoke_id === publication?.feedback_invoke_id
      && stableStringify(material.publication_response) === stableStringify(publicationReply)
      && (!last.numbers.length || last.numbers.every(number => material.expectation_numbers.includes(number)))
      && events.some(event => event.type === 'work_unit_evidence' && event.invoke_id === call.invokeId);
  });
  const sent = selfCheckHandbacks(authors, matches);
  const returned = last ? events.flatMap((event, index) => index > last.index && event.type === 'harness_end'
    && event.invoke_id?.startsWith(`${last.invokeId}-self-`) && event.work_unit_tool_result && event.candidate_sha256
    && matches(event.candidate_sha256, index) ? [event.work_unit_tool_result] : []) : [];
  const unknownSelection = selectedTools(reply, [], new Map()).some(tool => !sent.selections.has(stableStringify(tool)));
  return {
    investigating: !!last && (!reply || last.problems.length > 0 || reply.deliver === false || !publicationVerified && (reply.verify !== undefined || reply.challenge !== undefined)
      || unknownSelection || selfChecksNeedHandback(projectRoot, returned, sent.receipts) || toolChoiceProblems(reply).length > 0),
    challenges: returns.flatMap(item => item.challenges.map(challenge => ({ challenge, candidate: item.candidate, index: item.index }))),
  };
}

/**
 * Derived-design adjustments a single-result author reported in its returns, in round order with the return each came
 * from. The signed design and its review draft stay as issued; readers list these beside them (plan 0dad87e7 §4.1).
 */
export function constructionDesignAdjustments(runDir: string, events: GoalRunEvent[]): Array<{ invoke_id: string; design_ref: string; change: string; reason: string }> {
  return invocationRecords({ runDir, history: () => events } as ConstructionOptions, CONSTRUCTION_AUTHOR).flatMap(call =>
    rows(response(call.output)?.local_design).flatMap(item => {
      const ref = text(item.design_ref), change = text(item.change);
      return ref && change ? [{ invoke_id: call.invokeId, design_ref: ref, change, reason: text(item.reason) ?? '' }] : [];
    }));
}

/** Authorization gaps an author returned without naming a promise; they never block completion and stay visible. */
export function constructionAuthorityNotes(runDir: string, events: GoalRunEvent[]): Array<{ invoke_id: string; attempted: string; reason: string }> {
  return invocationRecords({ runDir, history: () => events } as ConstructionOptions, CONSTRUCTION_AUTHOR).flatMap(call =>
    rows(response(call.output)?.cannot_continue).flatMap(item => {
      const attempted = text(item.attempted), reason = text(item.reason);
      return typeof item.expectation !== 'number' && item.defect === undefined && attempted && reason ? [{ invoke_id: call.invokeId, attempted, reason }] : [];
    }));
}

function refreshReturnedBlueprintReview(input: ConstructionOptions, blueprintId: string, authors: ReturnType<typeof invocationRecords>,
  events: GoalRunEvent[]): string | undefined {
  const { projectRoot, runDir } = input;
  const blueprint = componentBlueprintPath(projectRoot, blueprintId);
  const review = blueprintReviewPath(projectRoot, blueprintId);
  const relative = (file: string) => path.relative(projectRoot, file).replace(/\\/g, '/');
  const blueprintFile = relative(blueprint);
  const reviewFile = relative(review);
  const latest = events.flatMap(event => event.type === 'phase_write_observed' && event.phase === CONSTRUCTION_AUTHOR
    ? rows(object(event)?.observations).filter(item => item.path === blueprintFile).map(source => ({ invokeId: event.invoke_id, source })) : []).at(-1);
  if (!latest) return;
  const { invokeId, source } = latest;
  const notice = (detail: string) => `八章稿 ${reviewFile} 未更新，不作为当前设计依据。${detail}。`;
  try {
    if (!authors.some(call => call.invokeId === invokeId) || source.how !== 'modified'
      || typeof source.pre_sha256 !== 'string' || typeof source.post_sha256 !== 'string'
      || source.pre_sha256 === source.post_sha256) return notice('没有可采信的施工蓝图改写');
    const sourceBytes = readPhaseRecoveryFile(projectRoot, blueprint).bytes;
    if (!sourceBytes || sha256Bytes(sourceBytes) !== 'sha256:' + source.post_sha256) {
      return notice('蓝图与已交回的后像不一致，已保留原稿');
    }

    const current = inspectBlueprintReview(projectRoot, blueprintId);
    if (current.status === 'current' && !current.hasSourceErrors) return;

    const issued = readExecutionRequestOriginal(runDir, invokeId, events)?.request;
    const lastAuthorId = authors.at(-1)?.invokeId;
    const currentRequest = lastAuthorId === invokeId ? issued : readExecutionRequestOriginal(runDir, lastAuthorId, events)?.request;
    const canRefresh = (request: typeof issued) => {
      const boundary = request?.write_boundary;
      return boundary?.executionRole === 'author' && [blueprint, review].every(file =>
        boundary.observedWritePaths?.some(known => path.relative(path.resolve(projectRoot, known), file) === '')
        && workUnitWriteDisposition(boundary, file, request?.snapshot_options) === 'observed');
    };
    const before = issued?.pre_snapshot?.entries;
    if (!canRefresh(issued) || !canRefresh(currentRequest)
      || before?.find(item => item.path === blueprintFile)?.sha256 !== source.pre_sha256) {
      return notice('无法核对原写界、当前写界或蓝图前像');
    }

    const bytes = readPhaseRecoveryFile(projectRoot, review).bytes;
    const reviewBefore = before?.find(item => item.path === reviewFile);
    const verified = issued?.context.workInput?.material.segments.some(segment => {
      const proof = object(object(segment)?.blueprint_review_preimage);
      return proof?.path === reviewFile && proof.sha256 === reviewBefore?.sha256;
    });
    if (!verified || !bytes || reviewBefore?.kind !== 'file' || createHash('sha256').update(bytes).digest('hex') !== reviewBefore.sha256) {
      return notice('无法确认原稿是仍可替换的旧投影，已保留原稿');
    }

    const rebuilt = materializeBlueprintReview(projectRoot, blueprintId, {}, { requireTrustedSources: true });
    if (rebuilt.status === 'failed') return notice(rebuilt.reason ?? '现行蓝图投影失败');
  } catch (error) {
    return notice((error as Error).message);
  }
}

/** Both transports recover from the same returned native request originals. */
export async function runWorkUnitConstruction(input: ConstructionOptions): Promise<Outcome> {
  let skippedDeviceReturn: { candidate: string; notes: string[] } | undefined;
  let reviewRefresh: { invokeId: string; notice?: string } | undefined;
  const pause = (detail: string, noProgress?: boolean): Outcome => ({
    status: 'wait', detail: [detail, reviewRefresh?.notice, ...skippedDeviceReturn?.notes ?? []].filter(Boolean).join('\n'), noProgress,
  });
  const stopped = () => input.signal?.aborted || input.deadline && Date.parse(input.deadline) <= Date.now();
  const capture = (plannedInputs?: readonly string[]) => captureWorkUnitCandidate(input.projectRoot, input.feature, input.runId, plannedInputs);
  const reportPath = (at: string) => path.relative(input.projectRoot, path.resolve(input.runDir, at)).replace(/\\/g, '/');
  const mayRetry = (at?: string) => !!input.retryAfter && (!at || Date.parse(at) < Date.parse(input.retryAfter));
  const ownerLed = input.allowAuthor && !input.direct && !input.verifyOnly && !input.combination;
  const knowledgeBase = input.verifierKnowledgeBasePhases ?? workUnitKnowledgeBasePhases([], !!input.verifyOnly, !!input.combination);
  const invokeVerifier = (prompt: string, sent: Material, session?: string) => {
    if (!('tools' in sent)) throw new Error('独立核验缺少实际核验材料。');
    const knowledge = workUnitKnowledgeRead(input.projectRoot, input.frameworkRoot).current(workUnitKnowledgePhases(knowledgeBase, sent));
    return input.invoke(CONSTRUCTION_VERIFIER, prompt, { ...sent, extension_verifier_knowledge: knowledge }, session);
  };
  if (stopped()) return pause('原请求已取消或明示时限已到；保留当前候选及未完成事项。');
  if (!input.history().some(event => event.type === 'work_unit_start')) input.emit({ type: 'work_unit_start', phase: CONSTRUCTION_AUTHOR,
    ...(input.direct ? { completion_target: 'direct', required_operations: requestedTools(input) } : {}) });
  constructionRounds: for (;;) {
    if (input.yieldAtBoundary?.()) return { status: 'transferred', detail: '原工作单元已在安全边界移交。' };
    if (stopped()) return pause('原请求已取消或明示时限已到；保留当前候选及未完成事项。');
    const required = requestedTools(input);
    let candidate = capture();
    if (skippedDeviceReturn?.candidate !== candidate) skippedDeviceReturn = undefined;
    const criteria = readWorkUnitExpectations(input.projectRoot, input.feature, input.runId);
    const { expectations, numbers, missing } = criteria;
    const userSources = continuationSourceBindings(criteria.sources);
    const userSourceBasis = stableStringify(userSources);
    const sourcesForScope = (scope: readonly number[]) => applicableContinuationSources(criteria.sources, criteria.continuationImpacts, scope);
    const effectiveUserSources = continuationSourceBindings(sourcesForScope(numbers));
    const sameUserSources = (material?: { user_sources?: string[] }, scope: readonly number[] = numbers) =>
      continuationSourceBindings(sourcesForScope(scope)).every(binding => material?.user_sources?.includes(binding));
    const source = criteria.sources.length ? `用户原始来源和已核实的补充（文字、参考图路径和缺失项）：\n${JSON.stringify(criteria.sources)}` : input.source;
    const authors = invocationRecords(input, CONSTRUCTION_AUTHOR).filter(call => call.material && 'feedback' in call.material);
    const lastAuthor = authors.at(-1);
    const prior = lastAuthor?.material as AuthorInput | undefined;
    const publication = input.publicationFeedback;
    const disputedTool = (tool: WorkUnitToolObservation) => !!publication && publication.findings.some(finding => finding.kind === 'counterexample'
      && finding.evidence.some(reference => [...tool.evidence, ...tool.observations ?? []].some(original =>
        path.relative(path.resolve(input.projectRoot, reference.split('#', 1)[0]), path.resolve(input.projectRoot, original.path)) === '')));
    const publicationReturned = publication && constructionPublicationResponse(input.projectRoot, authors, publication);
    const publicationReply = input.publicationResponse ?? publicationReturned?.response;
    if (publicationReturned?.designRequired && !input.publicationResponse && !input.direct) return {
      ...pause(`原责任方已核实本次 Story 问题涉及正式设计：${JSON.stringify(publicationReturned.designRequired)}`), publicationDesignNeeded: true,
    };
    const publicationNeedsAuthor = !!publication && !publicationReply && !input.combination;
    if (publicationNeedsAuthor && !input.allowAuthor) return { ...pause('当前 Story 反馈须有原责任方处理，当前工作单元没有施工授权。\n' + JSON.stringify(publication.findings)), waitKind: 'human' };
    const ownerHasCurrentSources = !ownerLed || sameUserSources(prior);
    const history = input.history();
    // An author return that cannot be read goes back once to the same session with where and why; two such returns wait.
    const verifierStart = history.map(event => event.type === 'agent_invoke_start' && event.phase === CONSTRUCTION_VERIFIER).lastIndexOf(true);
    const authorProblem = lastAuthor && lastAuthor.index > verifierStart ? unreadable(lastAuthor.output) : undefined;
    if (authorProblem && lastAuthor && input.allowAuthor && ownerHasCurrentSources) {
      if (repeatedReadback(authors.filter(call => call.index > verifierStart), authorProblem, mayRetry)) {
        return pause(`作者交回退回一次后仍不能读回：${authorProblem}`);
      }
      const result = await input.invoke(CONSTRUCTION_AUTHOR, `上次交回不能读回（JSON 正文）：${authorProblem}。原提交 ${constructionReturnRef(lastAuthor.dir, input.managedExecutionOnly)}。施工成果已保留，请在本会话按最初的说明重交完整的最终 JSON。`,
        lastAuthor.material!, lastAuthor.session);
      if (result.handoff) return { status: 'handoff', detail: '已保存本工作单元的原生作者请求和独立反馈。' };
      if (!result.ok) return pause(result.detail);
      continue;
    }
    if (ownerLed && ownerHasCurrentSources && lastAuthor && !authorProblem && 'root' in criteria && criteria.root && reviewRefresh?.invokeId !== lastAuthor.invokeId) {
      reviewRefresh = { invokeId: lastAuthor.invokeId,
        notice: refreshReturnedBlueprintReview(input, criteria.root.feature, authors, history) };
    }
    const reviewNotice = reviewRefresh?.notice;
    const roundInput = reviewNotice && 'root' in criteria && criteria.root
      ? { ...input, design: [input.design.replace(' 和八章稿 ' + blueprintReviewPath(input.projectRoot, criteria.root.feature), ''), reviewNotice]
        .filter(Boolean).join('\n') }
      : input;
    const readbackFacts = new Map<string, Map<string, readonly string[]>>();
    const current = readWorkUnitCompletion(input.projectRoot, input.feature, input.runId, (invokeId, issue, keys) => {
      const issues = readbackFacts.get(invokeId) ?? new Map<string, readonly string[]>();
      issues.set(issue, keys);
      readbackFacts.set(invokeId, issues);
    });
    const feedback = current?.workUnitResults ?? [];
    const knowledgeRecheck = !!current?.knowledgeRecheckNeeded && (!input.combination
      || !!current.knowledgeRecheckNumbers?.some(number => numbers.includes(number)));
    const authorReply = response(lastAuthor?.output);
    const choice = ownerLed && lastAuthor && prior ? verificationChoice(input.projectRoot, authorReply, numbers, prior.feedback) : undefined;
    const choiceProblems = ownerLed ? [...choice?.problems ?? [], ...toolChoiceProblems(authorReply)] : [];
    const ownerRequest: OwnerVerification | undefined = lastAuthor && choice?.numbers.length
      ? { author_invoke_id: lastAuthor.invokeId, numbers: choice.numbers, challenges: choice.challenges, reason: choice.reason } : undefined;
    const authorStaysInProgress = ownerLed && authorReply?.deliver === false;
    const lastRequired = criteria.judgments.filter(item => !item.awaitingFinal && item.material.candidate_sha256 === candidate).at(-1)?.material.required_operations;
    const operationKey = acceptanceOperations;
    const sameRequirements = input.direct || !lastRequired || operationKey(lastRequired) === operationKey(required);
    const hasCurrentWholeJudgment = input.direct || !knowledgeRecheck && (!effectiveUserSources.length || criteria.judgments.some(judgment =>
      judgment.material.candidate_sha256 === candidate && !judgment.awaitingFinal
      && judgment.knowledgeCurrent && sameUserSources(judgment.material) && stableStringify(judgment.numbers) === stableStringify(numbers)));
    const judgments = new Map(criteria.judgments.map(judgment => [judgment.id, judgment]));
    const candidateCalls = (sha: string, recorded: ReturnType<typeof invocationRecords>) => recorded.filter(call => call.material && 'required_operations' in call.material
      && (call.material.candidate_sha256 === sha || call.material.selection && history.some(event => event.type === 'harness_start'
        && event.candidate_sha256 === sha && event.invoke_id?.startsWith(`${call.invokeId}-tool-`))));
    const allCalls = (recorded = invocationRecords(input, CONSTRUCTION_VERIFIER)) => candidateCalls(candidate, recorded);
    const currentKnowledge = (call: ReturnType<typeof invocationRecords>[number], knowledge: ReturnType<typeof workUnitKnowledgeRead>) =>
      !!call.material && 'tools' in call.material && knowledge.matches(call.segments,
        workUnitKnowledgePhases(knowledgeBase, call.material), workUnitKnowledgePhases(knowledgeBase, call.material));
    const matchedVerifier = (call: ReturnType<typeof invocationRecords>[number], knowledge: ReturnType<typeof workUnitKnowledgeRead>) => {
      if (!call.material || !('tools' in call.material)) return false;
      const issued = judgments.get(call.invokeId)?.expectations ?? call.material.expectations;
      const issuedNumbers = call.material.expectation_numbers ?? numbers;
      return currentKnowledge(call, knowledge) && sameUserSources(call.material, issuedNumbers) && issued.length === issuedNumbers.length && issuedNumbers.every((number, index) => {
        const at = numbers.indexOf(number);
        return at >= 0 && stableStringify(issued[index]) === stableStringify(expectations[at]);
      });
    };
    const matchingCalls = (recorded: ReturnType<typeof invocationRecords>) => {
      const knowledge = workUnitKnowledgeRead(input.projectRoot, input.frameworkRoot);
      return recorded.filter(call => matchedVerifier(call, knowledge));
    };
    const calls = () => matchingCalls(allCalls());
    const defects = current?.qualityDefects ?? [];
    // A held dispute stays open and reported but is not sent back; only the verifier's new facts send it again.
    const sendable = defects.filter(defect => !defect.held);
    // The author's reasoned disagreement with an open defect goes to the next independent check, not back to the author.
    const disputes: Dispute[] = lastAuthor ? rows(response(lastAuthor.output)?.cannot_continue).flatMap(item => {
      const defect = typeof item.defect === 'number' ? (lastAuthor.material as AuthorInput).quality_feedback?.[item.defect] : undefined;
      const reason = text(item.reason);
      return defect && reason ? [{ defect, reason, evidence: strings(item.evidence) }] : [];
    }) : [];
    const pendingDisputes = disputes.length > 0 && !history.slice(lastAuthor!.index).some(event => event.type === 'work_unit_evidence');
    const blocked: AuthorUnavailable[] = lastAuthor && prior?.authority_basis === input.authorityBasis ? rows(response(lastAuthor.output)?.cannot_continue).flatMap(item => {
      const attempted = text(item.attempted), reason = text(item.reason);
      if (item.responsibility === 'local_design' || typeof item.expectation !== 'number' || !attempted || !reason) return [];
      const previousPosition = prior?.expectation_numbers?.indexOf(item.expectation) ?? item.expectation;
      const then = prior?.expectations?.[previousPosition];
      const now = feedback.find(result => result.expectation_number === item.expectation && result.status !== 'satisfied');
      return then && now && stableStringify(then) === stableStringify(now.expectation)
        ? [{ expectation: item.expectation, attempted, reason }] : [];
    }) : [];
    const unresolvedAuthorNotes = blocked.filter(note => !criteria.judgments.some(judgment => judgment.knowledgeCurrent && judgment.material.candidate_sha256 === candidate
      && judgment.material.author_unavailable?.some(item => stableStringify(item) === stableStringify(note))));
    const readThrough = criteria.judgments.filter(item => item.knowledgeCurrent && (!item.material.owner_verification || item.numbers.length === numbers.length))
      .filter(item => !!parseQualityReview(item.output)?.coverage.read.length).at(-1);
    const review: ReviewScope | undefined = input.direct || input.verifyOnly || input.combination ? undefined
      : { files: authorChanges(input.projectRoot, history, (readThrough?.index ?? -1) + 1), open: defects,
        ...(pendingDisputes ? { disputes } : {}) };
    const recordedCalls = invocationRecords(input, CONSTRUCTION_VERIFIER);
    const currentCandidateCalls = allCalls(recordedCalls);
    const matched = matchingCalls(currentCandidateCalls);
    const staleKnowledgeCall = (recorded: ReturnType<typeof invocationRecords>) => {
      const knowledge = workUnitKnowledgeRead(input.projectRoot, input.frameworkRoot);
      return recorded.filter(call => call.usableReturn && call.material && 'tools' in call.material && typeof call.material.candidate_sha256 === 'string'
        && !currentKnowledge(call, knowledge) && !history.some(event => event.type === 'work_unit_evidence' && event.invoke_id === call.invokeId)
        && !unreadable(call.output)).at(-1);
    };
    const retainStaleReturn = (call: ReturnType<typeof invocationRecords>[number]) => {
      if (call.usableReturn && call.material && 'tools' in call.material && typeof call.material.candidate_sha256 === 'string'
        && !input.history().some(event => event.type === 'work_unit_evidence' && event.invoke_id === call.invokeId) && !unreadable(call.output)) {
        publishEvidence(input, call.material.candidate_sha256, call);
      }
    };
    // A returned old scope remains real historical evidence, including user-grounded corrections. Its selections are not executed.
    const staleReturn = staleKnowledgeCall(currentCandidateCalls);
    if (staleReturn) { retainStaleReturn(staleReturn); continue; }
    const publicationJudgments = publication && publicationReply ? matched.filter(call => {
      const material = call.material;
      const judgment = judgments.get(call.invokeId);
      return call.usableReturn && !!judgment && !judgment.awaitingFinal && call.index > (publicationReturned?.index ?? -1)
        && material && 'tools' in material && material.publication_feedback?.feedback_invoke_id === publication.feedback_invoke_id
        && stableStringify(material.publication_response) === stableStringify(publicationReply);
    }) : [];
    const publicationVerification = publicationJudgments.filter(call => {
      const judgment = judgments.get(call.invokeId)!;
      return !current?.judgmentIssues?.[judgment.id]?.length
        && judgment.numbers.every(number => rows(response(call.output)?.results).some(row => verificationNumber(row.expectation) === number));
    }).at(-1);
    const publicationRecheck = !!publication && !!publicationReply && !input.direct && numbers.length > 0 && !publicationVerification;
    const publicationPending = publicationNeedsAuthor || publicationRecheck;
    if (publicationRecheck && publicationJudgments.length > 1) {
      const [before, latest] = publicationJudgments.slice(-2);
      const judgment = (call: typeof latest) => stableStringify({ result: response(call.output), problems: current?.judgmentIssues?.[call.invokeId] ?? [] });
      if (!mayRetry(latest.at) && judgment(before) === judgment(latest)) return pause(`独立复验已交回但同一 Story 未了问题没有新的可采信证据：${JSON.stringify(publication?.findings)}`, true);
    }
    if (knowledgeRecheck) {
      const staleIndex = criteria.judgments.filter(judgment => !judgment.knowledgeCurrent).at(-1)?.index ?? -1;
      const returned = matched.filter(call => {
        const judgment = judgments.get(call.invokeId);
        return judgment && !judgment.awaitingFinal && judgment.index > staleIndex;
      }).slice(-2);
      if (returned.length === 2 && !mayRetry(returned[1].at) && stableStringify(response(returned[0].output)) === stableStringify(response(returned[1].output))
        && stableStringify(current?.judgmentIssues?.[returned[0].invokeId] ?? []) === stableStringify(current?.judgmentIssues?.[returned[1].invokeId] ?? [])) {
        return pause('独立知识重核反复交回相同未闭结果，当前候选仍缺可采信的当期判词或通读。', true);
      }
    }
    const currentToolResults = ownerRequest ? readCurrentWorkUnitTools(input.projectRoot, input.feature, input.runId, history, candidate) : [];
    let ownerResponse = ownerRequest && matched.filter(call => {
      const material = call.material && 'tools' in call.material ? call.material : undefined;
      const request = material?.owner_verification;
      const verdict = judgments.get(call.invokeId);
      const repeatedChallenge = authorReply?.verify === undefined && ownerRequest.challenges.length > 0;
      const repeatedWithoutProgress = (prior?.no_progress ?? 0) >= 2 && prior?.candidate_sha256 === candidate;
      return !!request && !!verdict && !verdict.awaitingFinal
        && (request.author_invoke_id === ownerRequest.author_invoke_id
        || (repeatedChallenge || repeatedWithoutProgress) && sameVerification(request, ownerRequest) && !mayRetry(call.at)
          && currentToolResults.every(tool => material?.tools.some(earlier => earlier.invoke_id === tool.invoke_id)));
    }).at(-1);
    const published = history.filter(event => event.type === 'work_unit_evidence' && event.candidate_sha256 === candidate && currentCandidateCalls.some(call =>
      call.invokeId === event.invoke_id && call.material && 'tools' in call.material
      && !judgments.get(call.invokeId)?.awaitingFinal)).at(-1);
    const lastJudgment = currentCandidateCalls.find(call => call.invokeId === published?.invoke_id);
    const lastEvidence = lastJudgment && judgments.get(lastJudgment.invokeId);
    const lastJudgmentIssues = lastEvidence && current?.judgmentIssues?.[lastEvidence.id];
    const rejectionHeading = (original: string) => `上次独立判词的待补或拒收事项（原件 ${reportPath(original)}）：`;
    const evidenceIndex = published ? history.indexOf(published) : -1;
    const oldTools = lastJudgment?.material && 'tools' in lastJudgment.material ? lastJudgment.material.tools : [];
    const failedTools = oldTools.filter(tool => !tool.successful);
    const authorProgress = (tools: readonly WorkUnitToolObservation[]) => {
      // Preserve the same substantive comparison for author dispatch and the no-progress guard.
      const decisions = stableStringify({ results: feedback.map(item => [stableStringify(item.expectation), item.status, item.author_action === true]),
        missing, tools: [...new Set(tools.map(tool => stableStringify(toolDecisionFacts(input.projectRoot, tool))))].sort(),
        authority: input.authorityBasis,
        ...(publication ? { publication_feedback: publication.findings } : {}),
        ...(effectiveUserSources.length ? { user_sources: effectiveUserSources } : {}) });
      if (mayRetry(lastAuthor?.at) || authorStaysInProgress && prior?.candidate_sha256 !== candidate) return { decisions, noProgress: 0 };
      const noProgress = (prior?.feedback.length || prior?.tool_feedback?.length || prior?.quality_feedback?.length || prior?.publication_feedback)
        && prior?.decisions === decisions && sendable.length >= (prior?.quality_feedback?.length ?? 0) ? prior.no_progress + 1 : 0;
      return { decisions, noProgress };
    };
    const canCheckEvidence = input.verifyOnly && ((input.allowedTools ?? required).some(operation => operation !== 'compile')
      || oldTools.some(tool => tool.operation !== 'compile' && tool.executed && tool.observations?.length
        && workUnitToolCurrent(input.projectRoot, input.frameworkRoot, tool, false)));
    const missingResults = feedback.filter(result => result.status === 'missing_evidence' && (!result.author_action || canCheckEvidence));
    const correctedMissing = missingResults.filter(item => {
      const corrected = criteria.correctedAt.get(item.expectation_number!);
      return corrected !== undefined && criteria.judgments.some(judgment => judgment.index === corrected && judgment.material.candidate_sha256 === candidate)
        && criteria.judgments.filter(judgment => judgment.index >= corrected && !judgment.awaitingFinal
          && judgment.material.candidate_sha256 === candidate).length < 2;
    });
    const gapSelections = currentCandidateCalls.filter(call => call.material?.candidate_sha256 === candidate && 'tools' in call.material && call.material.selection
      && call.instruction?.includes(`\n\n${evidenceGapFollowup}`));
    const newIssues = lastJudgment && lastJudgmentIssues?.length ? (() => {
      const delivered = new Set(matched.flatMap(call => {
        const previous = judgments.get(call.invokeId);
        if (!previous || !gapSelections.some(selection => selection.index > call.index && selection.index < evidenceIndex
          && selection.instruction?.includes(rejectionHeading(previous.original.path)))) return [];
        return verificationIssueFacts(current?.judgmentIssues?.[previous.id] ?? [], call.output, previous.material.tools ?? [], readbackFacts.get(previous.id)).flat();
      }));
      const keys = verificationIssueFacts(lastJudgmentIssues, lastJudgment.output, oldTools, readbackFacts.get(lastJudgment.invokeId));
      return lastJudgmentIssues.filter((_issue, index) => keys[index].some(key => !delivered.has(key)));
    })() : [];
    if (!publicationPending && hasCurrentWholeJudgment && sameRequirements && input.verifyOnly && current?.verificationComplete) return { status: 'verified',
      detail: [`独立核验已完成，${verificationSummary(feedback)}。`, resultText(feedback, missing, true), ...skippedDeviceReturn?.notes ?? []].filter(Boolean).join('\n') };
    if (!publicationPending && !(publication && input.direct) && !ownerLed && hasCurrentWholeJudgment && sameRequirements && !input.verifyOnly && (current?.completionEligible || input.combination && expectations.length && expectations.every(expectation => feedback.some(result =>
      result.status === 'satisfied' && stableStringify(result.expectation) === stableStringify(expectation))))) {
      return { status: 'complete', detail: ['当前候选已按独立预期核验。', reviewNotice].filter(Boolean).join('\n'), publicationResponse: publicationReply };
    }
    const hasNewRejection = input.verifyOnly && missingResults.length > 0 && newIssues.length > 0;
    const mayFillEvidenceGaps = !ownerLed && (!gapSelections.length || gapSelections[0].index > evidenceIndex || hasNewRejection);
    const missedDevice = mayFillEvidenceGaps && lastJudgment?.session && input.allowedTools?.includes('testing') !== false && !mayRetry(lastJudgment.at)
      && !correctedMissing.length
      ? missedDeviceObservations(input, candidate, history, evidenceIndex, lastJudgment.output, oldTools,
        currentCandidateCalls.filter(call => call.index < evidenceIndex && call.session === lastJudgment.session
          && call.material && 'tools' in call.material && call.material.selection), missingResults) : [];
    const deviceGaps = missingResults.every(item => missedDevice.some(gap => gap.numbers.includes(item.expectation_number!))) ? missedDevice : [];
    const fillEvidenceGaps = missingResults.length > 0 && !!lastJudgment && mayFillEvidenceGaps;
    const reselect = !ownerLed && missingResults.length > 0 && !!lastJudgment && (fillEvidenceGaps || deviceGaps.length > 0 || mayRetry(lastJudgment.at) || correctedMissing.length > 0
      || matched.some(call => call.index > evidenceIndex && call.material && 'tools' in call.material && !call.material.tools.length));
    const sourcePath = (ref: string) => ref.split('#', 1)[0].replace(/\\/g, '/');
    const notedSources = new Set(criteria.sources.map(item => sourcePath(item.source_ref)));
    const requestedNotes = unresolvedAuthorNotes.filter(note => {
      const locator = sourcePath(note.attempted);
      const expectedRef = expectations[numbers.indexOf(note.expectation)]?.source_ref;
      return notedSources.has(locator) || !!expectedRef && locator === sourcePath(expectedRef)
        || rows(authorReply?.cannot_continue).some(item => item.responsibility === 'authorization' && item.expectation === note.expectation);
    });
    const recheck = knowledgeRecheck || publicationRecheck || reselect || (pendingDisputes || (ownerLed ? requestedNotes : unresolvedAuthorNotes).length > 0) && !!lastJudgment;
    const evidenceCalls = new Set(matched.filter(call =>
      call.material && 'tools' in call.material
      && call.material.tools.every(tool => tool.executed
        ? !tool.binding || workUnitToolCurrent(input.projectRoot, input.frameworkRoot, tool) : !mayRetry(call.at)))
      .map(call => call.invokeId));
    const saved = !recheck && !pendingDisputes && !unresolvedAuthorNotes.length && !!published?.invoke_id
      && evidenceCalls.has(published.invoke_id) && sameRequirements;
    const lastScopedWithdrawal = criteria.judgments.filter(judgment => {
      const request = judgment.material.owner_verification;
      if (!request || judgment.awaitingFinal || !currentCandidateCalls.some(call => call.invokeId === judgment.id)) return false;
      const before = authors.find(call => call.invokeId === request.author_invoke_id)?.material as AuthorInput | undefined;
      return feedback.some(item => item.status === 'missing_evidence' && request.numbers.includes(item.expectation_number!)
        && before?.feedback.some(earlier => earlier.expectation_number === item.expectation_number && earlier.status === 'satisfied'));
    }).at(-1)?.index ?? -1;
    const finalSaved = ownerLed && matched.some(call => {
      const material = call.material;
      if (!material || !('tools' in material)) return false;
      return call.index > lastScopedWithdrawal && judgments.has(call.invokeId) && !judgments.get(call.invokeId)?.awaitingFinal
        && evidenceCalls.has(call.invokeId) && operationKey(material.required_operations) === operationKey(required)
        && stableStringify(material.expectation_numbers ?? numbers) === stableStringify(numbers)
        && (!material.owner_verification || required.every(operation => material.tools.some(tool => tool.operation === operation && tool.executed)));
    });
    // Default UT targets are the tests this unit's author actually wrote; the user's named targets alone when fixed.
    const testTargets = [...new Set(input.testTargetsFixed ? input.testTargets ?? [] : [
      ...input.testTargets ?? [],
      ...authorChanges(input.projectRoot, history).map(write => write.path),
      ...strings(response(lastAuthor?.output)?.test_targets),
    ].filter(file => input.canTest?.(file) && fs.existsSync(path.resolve(input.projectRoot, file))))];
    const allows = (operation: WorkUnitToolOperation['operation']) => input.allowedTools?.includes(operation) !== false;
    const unavailable = (operation: WorkUnitToolOperation['operation']) => operation === 'testing' && required.includes(operation)
      ? '当前 profile 未提供可执行的真机能力，原请求的设备核验仍缺证。' : '该操作不在本次核验范围。';
    const selectUtTargets = (tool: WorkUnitToolOperation) => {
      if (tool.operation !== 'ut') return { tool, fixedOutside: [], outside: [] };
      const fixedOutside: string[] = [];
      const outside: string[] = [];
      const selected = (tool.test_targets ?? testTargets).filter(file => {
        if (input.testTargetsFixed && !testTargets.includes(file)) {
          fixedOutside.push(file);
          return false;
        }
        if (input.canTest && !input.canTest(file)) {
          outside.push(file);
          return false;
        }
        return true;
      });
      return { tool: { ...tool, test_targets: selected }, fixedOutside, outside };
    };
    const prepare = (tool: WorkUnitToolOperation, originals: readonly WorkUnitToolObservation[], toolHistory = history) => {
      if (!allows(tool.operation)) return { problems: [unavailable(tool.operation)], runnable: undefined, reused: [] };
      const { tool: received, fixedOutside, outside } = selectUtTargets(tool);
      const selection = prepareWorkUnitSelection(input.projectRoot, received, input.frameworkRoot, input.canTest, input.installedTestingBundle);
      if (fixedOutside.length) selection.problems.push(
        `原请求限定 UT 目标，不能运行 ${fixedOutside.join('、')}。获准目标为 ${testTargets.join('、')}。`);
      if (outside.length) selection.problems.push(`本单元无法启动范围外或不可读的单测 ${outside.join('、')}。`);
      const { runnable, reused } = reuseDeviceCases(input, selection.runnable, originals, toolHistory);
      if (!runnable || !reused.length) return { ...selection, runnable, reused };
      const remaining = prepareWorkUnitSelection(input.projectRoot, runnable, input.frameworkRoot, input.canTest, input.installedTestingBundle);
      return { runnable: remaining.runnable, problems: [...selection.problems, ...remaining.problems], reused };
    };
    const previousSelfChecks = prior?.self_checks ?? [];
    let handedBack = selfCheckHandbacks(authors, sha => sha === candidate).receipts;
    const newSelfCheckFacts = (results: readonly WorkUnitToolObservation[]) => {
      const seen = new Set(handedBack.map(tool => stableStringify(toolDecisionFacts(input.projectRoot, tool))));
      return results.some(tool => !seen.has(stableStringify(toolDecisionFacts(input.projectRoot, tool))));
    };
    const utSelfCheckChange = (results: WorkUnitToolObservation[]) => {
      if (!lastAuthor || !prior) return undefined;
      const fresh = results.filter(tool => tool.operation === 'ut' && tool.executed
        && tool.invoke_id.startsWith(lastAuthor.invokeId + '-self-') && !handedBack.some(old => old.invoke_id === tool.invoke_id));
      const executionError = (tool: WorkUnitToolObservation) => workUnitUtErrorFacts(input.projectRoot, tool) !== undefined;
      if (!fresh.length || ![...handedBack, ...results].some(executionError)) return undefined;
      return fresh.some(tool => !executionError(tool)) || newSelfCheckFacts(results);
    };
    const authorSelection = lastAuthor && prior && !input.direct && input.allowAuthor ? selectedTools(authorReply, [], new Map()) : [];
    let selfChecks = currentCandidateCalls.flatMap(call => call.material && 'tools' in call.material
      && call.material.owner_verification?.author_invoke_id === ownerRequest?.author_invoke_id && ownerRequest && call.material.owner_self_checks
      ? [call.material.owner_self_checks] : []).at(-1);
    let selfCheckHandback: AuthorInput | undefined;
    let newUtSelfCheckFacts: boolean | undefined;
    if (lastAuthor && prior && authorSelection.length && !selfChecks) {
      const originals = authorSelection.some(independentDeviceCases)
        ? readCurrentWorkUnitTools(input.projectRoot, input.feature, input.runId, history, candidate) : [];
      const prepared = authorSelection.map(tool => prepare(tool, originals));
      const testingNeedsCompile = input.authorTestingNeedsCompile && prepared.some(item => item.runnable?.operation === 'testing');
      if (testingNeedsCompile && !authorSelection.some(tool => tool.operation === 'compile')) {
        const prerequisite: WorkUnitToolOperation = { operation: 'compile' };
        authorSelection.unshift(prerequisite);
        prepared.unshift(prepare(prerequisite, originals));
      }
      const selectedInputs = prepared.flatMap(({ runnable }) => runnable ? operationInputs(runnable) : []);
      const capturedForTools = capture(selectedInputs);
      const toolResults: WorkUnitToolObservation[] = [];
      const addResult = (result: WorkUnitToolObservation) => {
        if (!toolResults.some(item => item.invoke_id === result.invoke_id)) toolResults.push(result);
      };
      for (const [index, tool] of authorSelection.entries()) {
        if (input.yieldAtBoundary?.()) return { status: 'transferred', detail: '原工作单元已在安全边界移交。' };
        if (stopped()) return pause('原请求已取消或明示时限已到；保留已取得的自查原件。');
        const id = `${lastAuthor.invokeId}-self-${index + 1}`;
        const { runnable, problems, reused } = prepared[index];
        if (problems.length) addResult({ invoke_id: runnable || reused.length ? `${id}-rejected` : id,
          operation: tool.operation, executed: false, successful: false, evidence: [], detail: problems.join('；') });
        reused.forEach(addResult);
        if (!runnable) continue;
        const compile = tool.operation === 'testing' && testingNeedsCompile ? toolResults.find(result => result.operation === 'compile') : undefined;
        const compileProblem = compile && (!compile.successful ? `当前候选编译${compile.executed ? '未通过' : '未执行'}：${compile.detail}`
          : !compile.binding?.artifacts?.length ? '当前候选编译未产出可绑定的受测包。' : undefined);
        if (compileProblem) {
          addResult({ invoke_id: id, operation: tool.operation, executed: false, successful: false, evidence: [], detail: compileProblem });
          continue;
        }
        const observation = await input.runTool(runnable, capturedForTools, id, selectedInputs,
          testingNeedsCompile && tool.operation === 'compile', runnable.operation === 'ut');
        if (observation.pending) return pause(observation.detail);
        addResult(observation);
      }
      const toolCandidate = capture();
      if (toolCandidate !== candidate) handedBack = selfCheckHandbacks(authors, sha => sha === toolCandidate).receipts;
      newUtSelfCheckFacts = utSelfCheckChange(toolResults);
      if (ownerRequest || choiceProblems.length || !ownerHasCurrentSources) {
        selfChecks = toolResults;
        if (ownerResponse?.material && 'tools' in ownerResponse.material
          && ownerResponse.material.owner_verification?.author_invoke_id !== ownerRequest?.author_invoke_id && toolResults.some(tool => tool.executed
          && !currentToolResults.some(earlier => earlier.invoke_id === tool.invoke_id))) ownerResponse = undefined;
      } else if (selfChecksNeedHandback(input.projectRoot, toolResults, handedBack)) {
        selfCheckHandback = prior;
        selfChecks = toolResults;
      }
      candidate = toolCandidate;
    }
    // A combined tools + verify return can resume after the independent handback.
    if (newUtSelfCheckFacts === undefined && ownerRequest && selfChecks) {
      newUtSelfCheckFacts = utSelfCheckChange(selfChecks);
    }
    const ownerDelivering = ownerLed && ownerHasCurrentSources && !!lastAuthor && !ownerRequest && !choiceProblems.length && !authorStaysInProgress && !selfCheckHandback;
    const originalCompletedWithoutAuthor = !lastAuthor && criteria.judgments.some(judgment => !judgment.knowledgeCurrent)
      && history.some(event => event.type === 'run_end' && (event.status === 'CHAIN_SLICE_COMPLETED' || event.status === 'COMPLETED'));
    if (!publicationPending && (ownerDelivering || originalCompletedWithoutAuthor || publicationVerification && authorReply?.deliver === true && !choiceProblems.length && !selfCheckHandback)
      && hasCurrentWholeJudgment && !recheck && sameRequirements && current?.completionEligible && current.candidateSha256 === candidate)
      return { status: 'complete', detail: ['当前候选已按独立预期核验。', reviewNotice].filter(Boolean).join('\n'), publicationResponse: publicationReply };
    let toolFeedback: WorkUnitToolObservation[] = [];
    if (input.direct && !publicationNeedsAuthor && (prior || !input.allowAuthor)) {
      const selectedInputs = required.includes('ut') ? testTargets : [];
      candidate = capture(selectedInputs);
      for (const operation of required) {
        if (input.yieldAtBoundary?.()) return { status: 'transferred', detail: '原工作单元已在安全边界移交。' };
        if (stopped()) return pause('原请求已取消或明示时限已到；保留实际检查结果。');
        const disputed = history.some(event => event.type === 'harness_end' && event.work_unit_tool_result?.operation === operation
          && disputedTool(event.work_unit_tool_result));
        const observation = await input.runTool({ operation, ...(operation === 'ut' ? { test_targets: testTargets } : {}) },
          candidate, `${lastAuthor?.invokeId ?? 'direct'}-${operation}`, selectedInputs, undefined, undefined, disputed);
        if (observation.pending) return pause(observation.detail);
        toolFeedback.push(observation);
      }
      if (capture() !== candidate) continue;
      const completion = readWorkUnitCompletion(input.projectRoot, input.feature, input.runId);
      const detail = toolFeedback.filter(item => !item.successful).map(item => item.detail).join('；') || completion?.reasons.join('；') || '直接修改仍缺实际检查';
      if (input.verifyOnly && completion?.verificationComplete) return { status: 'verified',
        detail: completion.completionEligible ? '指定的直接核验已通过。' : detail };
      if (!input.verifyOnly && completion?.completionEligible) return { status: 'complete', detail: '当前直接修改已通过适用实际检查。', publicationResponse: publicationReply };
      toolFeedback = toolFeedback.filter(tool => tool.conclusive_failure || tool.operation === 'ut' && !testTargets.length);
      if (!input.allowRepair || !toolFeedback.length) return pause(detail);
    }
    const fallbackChallenges = ownerDelivering ? current?.pendingChallenges ?? [] : [];
    const retryChallenges = fallbackChallenges.some(challenge => !matched.some(call => call.material && 'tools' in call.material
      && judgments.has(call.invokeId) && call.material.challenges?.some(previous => stableStringify(previous) === stableStringify(challenge))));
    const unseenVerdict = !!published?.invoke_id && matched.some(call => call.invokeId === published.invoke_id) && sameUserSources(lastJudgment?.material)
      && judgments.has(published.invoke_id) && evidenceIndex > (lastAuthor?.index ?? -1);
    const needsVerification = !publicationNeedsAuthor && (knowledgeRecheck || publicationRecheck || (ownerLed ? !!ownerRequest && !ownerResponse
      || ownerDelivering && (recheck || retryChallenges || !unseenVerdict && !finalSaved) : !saved));
    if (!input.direct && !selfCheckHandback && needsVerification && (prior || !input.allowAuthor || knowledgeRecheck)) {
      if (!expectations.length) return pause(missing.join('；') || '原请求尚无独立可观察预期。');
      // A fresh observation can settle this missing promise without reopening other verdicts that cited the same case.
      const focusNumbers = knowledgeRecheck ? numbers : ownerRequest?.numbers
        ?? (deviceGaps.length ? numbers.filter(number => deviceGaps.some(gap => gap.numbers.includes(number))) : numbers);
      const focusExpectations = focusNumbers.map(number => expectations[numbers.indexOf(number)]);
      const issuedReview = focusNumbers.length === numbers.length ? review : undefined;
      const verifierNotes = unresolvedAuthorNotes.filter(note => focusNumbers.includes(note.expectation));
      const material = { candidate_sha256: candidate, required_operations: required, available_operations: input.allowedTools,
        expectations: focusExpectations, expectation_numbers: focusNumbers,
        ...(publication && publicationReply ? { publication_feedback: publication, publication_response: publicationReply } : {}),
        ...(userSources.length ? { user_sources: userSources } : {}),
        ...(ownerRequest ? { owner_verification: ownerRequest, ...(selfChecks ? { owner_self_checks: selfChecks } : {}) } : {}),
        ...(fallbackChallenges.length ? { challenges: fallbackChallenges } : {}),
        ...(verifierNotes.length ? { author_unavailable: verifierNotes } : {}),
        ...(issuedReview ? { review_files: issuedReview.files, open_defects: issuedReview.open,
          ...(issuedReview.disputes?.length ? { disputed: issuedReview.disputes.map(item => disputedIndex(issuedReview, item)).filter(index => index >= 0) } : {}) } : {}) };
      const picks = () => calls().filter(call => call.material && 'tools' in call.material
        && (call.material.selection || !call.material.tools.length || selectedWorkUnitToolRows(response(call.output)?.tools).length > 0)
        && call.material.owner_verification?.author_invoke_id === ownerRequest?.author_invoke_id
        && (!ownerDelivering || call.index > lastScopedWithdrawal)
        && stableStringify(call.material.challenges ?? []) === stableStringify(fallbackChallenges)
        && stableStringify(call.material.expectation_numbers ?? numbers) === stableStringify(focusNumbers)
        && operationKey(call.material.required_operations) === operationKey(required)
        && (!recheck || call.index > evidenceIndex)
        && (!publicationRecheck || call.index > (publicationReturned?.index ?? -1)
          && call.material.publication_feedback?.feedback_invoke_id === publication?.feedback_invoke_id
          && stableStringify(call.material.publication_response) === stableStringify(publicationReply)));
      type VerifierCall = ReturnType<typeof calls>[number];
      // A return that cannot be read back goes once to the same independent session with where and why; two such returns wait.
      const verifierReturn = async (prompt: string, sent: Material, returned: () => VerifierCall[], saved: string, name: string,
        session = criteria.verifierSession): Promise<VerifierCall | Outcome | { knowledgeChanged: true }> => {
        for (;;) {
          const known = returned();
          const last = known.at(-1);
          const problem = last && unreadable(last.output);
          if (last && !problem) return last;
          if (problem && repeatedReadback(known, problem, mayRetry)) {
            return pause(`${name}交回退回一次后仍不能读回：${problem}`);
          }
          const feedback = problem ? `上次交回不能读回（JSON 正文）：${problem}。请在本会话按同一说明重交完整 JSON。`
            : '';
          const result = await invokeVerifier(feedback && last
            ? `${prompt}\n\n${feedback}原提交 ${constructionReturnRef(last.dir, input.managedExecutionOnly)}。` : prompt,
          sent, feedback && last ? last.session : session);
          if (result.handoff) return { status: 'handoff', detail: saved };
          if (!result.ok) return pause(result.detail);
          const received = returned();
          if (!received.some(call => call.invokeId === result.invokeId) && received.length <= known.length) {
            const stale = staleKnowledgeCall(allCalls());
            if (stale && (!result.invokeId || stale.invokeId === result.invokeId)) return { knowledgeChanged: true };
            return pause(`${name}没有可信的交回原件。`);
          }
        }
      };
      // The author may have run self-checks after the round's initial event snapshot.
      const toolHistory = ownerRequest && selfChecks?.length ? input.history() : history;
      const offered = readCurrentWorkUnitTools(input.projectRoot, input.feature, input.runId, toolHistory, candidate).filter(tool => allows(tool.operation));
      const reusable = currentWorkUnitVerificationTools(input.projectRoot, toolHistory, [...new Map([...oldTools.filter(tool => allows(tool.operation)
        && (tool.successful || tool.conclusive_failure) && workUnitToolCurrent(input.projectRoot, input.frameworkRoot, tool, false)),
      ...offered].map(tool => [tool.invoke_id, tool])).values()]).filter(tool => !publicationRecheck || !disputedTool(tool));
      const previousObstacles = failedTools.filter(tool => !reusable.some(item => item.invoke_id === tool.invoke_id));
      const previousRejections = lastJudgment?.material && 'tools' in lastJudgment.material ? lastJudgment.material.rejected_operations ?? [] : [];
      const reusableSelections = new Map<WorkUnitToolOperation['operation'], WorkUnitToolOperation>();
      for (const tool of reusable.filter(item => item.successful)) {
        const recorded = toolHistory.find(event => event.type === 'harness_start' && event.invoke_id === tool.invoke_id);
        const selection = recorded && 'work_unit_subject' in recorded ? object(object(recorded.work_unit_subject)?.selection) : undefined;
        if (selection?.operation === tool.operation) reusableSelections.set(tool.operation, selection as unknown as WorkUnitToolOperation);
      }
      const correctionFocus = fillEvidenceGaps ? missingResults : deviceGaps.length ? missingResults.filter(item =>
        deviceGaps.some(gap => gap.numbers.includes(item.expectation_number))) : correctedMissing.length ? correctedMissing : missingResults;
      const priorJudgment = !lastJudgment ? criteria.judgments.filter(judgment => !judgment.awaitingFinal
        && judgment.material.candidate_sha256 !== candidate).at(-1) : undefined;
      const priorCandidate = priorJudgment?.material.candidate_sha256 ?? (!lastJudgment ? history.filter(event => event.type === 'harness_end'
        && event.work_unit_tool_result?.executed && event.candidate_sha256 !== candidate && !reusable.some(tool => tool.invoke_id === event.invoke_id)).at(-1)?.candidate_sha256 : undefined);
      const priorPick = priorJudgment && priorCandidate && candidateCalls(priorCandidate, recordedCalls).filter(call => call.index <= priorJudgment.index
        && call.material && 'tools' in call.material && call.material.selection).at(-1);
      const priorTools = [...new Map(criteria.judgments.filter(item => priorCandidate && item.material.candidate_sha256 === priorCandidate)
        .flatMap(item => item.material.tools ?? []).concat(history.flatMap(event => event.type === 'harness_end' && event.candidate_sha256 === priorCandidate
          && event.work_unit_tool_result?.executed ? [event.work_unit_tool_result] : [])).map(tool => [tool.invoke_id, tool])).values()];
      const priorEvidence = priorCandidate ? {
        candidate: priorCandidate,
        ...(priorPick ? { selection: path.relative(input.projectRoot, priorPick.outputPath).replace(/\\/g, '/') } : {}),
        tools: priorTools.map(tool => ({ operation: tool.operation, expired: !reusable.some(item => item.invoke_id === tool.invoke_id),
          originals: tool.evidence.filter(file => /\/(?:script-report|compile-report)\.json$/u.test(file.path)).map(file => file.path)
            .concat(tool.observations?.map(file => file.path) ?? []) })),
        missing: current?.previousCandidateEvidenceGaps?.map(item => ({ expectation: item.expectation_number, missing: item.actual })),
      } : undefined;
      const namedUt = namedUtSources(input.projectRoot, criteria.sources);
      const verificationScope = (conditionProblems = criteria.conditionProblems, pickedInstruction?: string,
        reportedOperations: readonly WorkUnitToolOperation['operation'][] = [], utTools = reusable, utHistory = toolHistory) => ({ numbers: focusNumbers, allNumbers: numbers,
        required, testTargets, reportedOperations: [...reportedOperations, ...previousObstacles.map(tool => tool.operation)],
        feedback: current?.candidateSha256 === candidate ? feedback : [],
        source: [source, ...renderExpectationConditionProblems(conditionProblems, focusNumbers),
          namedUtFacts(input, namedUt, utHistory, candidate, utTools)].filter(Boolean).join('\n'),
        noPostActionScreen: noPostActionScreenNotice(focusNumbers, current?.candidateSha256 === candidate ? current.satisfiedWithoutPostActionScreen : undefined,
          [...matched.map(call => call.instruction), pickedInstruction]),
        pendingUserSources: sourcesForScope(focusNumbers).filter(item => !criteria.continuationImpacts.some(impact =>
          impact.source_ref === item.source_ref)).map(item => item.source_ref) });
      const readback = lastEvidence && lastJudgmentIssues?.length
        ? `\n\n${rejectionHeading(lastEvidence.original.path)}\n${lastJudgmentIssues.join('\n')}` : '';
      const evidenceFollowup = fillEvidenceGaps;
      const selectionContext = (shownTools: readonly WorkUnitToolObservation[], shownRejections: readonly string[] = []) => {
        const obstacles = previousObstacles.filter(tool => !shownTools.some(shown => shown.invoke_id === tool.invoke_id));
        const rejections = previousRejections.filter(reason => !shownRejections.includes(reason));
        return (priorEvidence
          ? `\n\n上一候选的选证路径、工具原件和未解决的缺口：\n${renderPriorEvidence(priorEvidence)}\n历史原件供定位，按本次编号和关闭条件核对当前候选。` : '')
        + (obstacles.length || rejections.length ? '\n\n此前未取得可复用原件的操作和实际原因（原件供定位）：\n'
          + [...new Set(rejections), ...(obstacles.length ? [renderToolEvidence(obstacles.map(tool => ({ ...tool, observations: undefined })))] : [])].join('\n') : '')
        + readback
        + (knowledgeRecheck ? '\n\n原候选的工程独核知识依据已变化。请按本次签发的现行知识与原始用户依据重新判断当前产品，仍有效的实际工具原件可以直接引用。既有用户订正和真实反例不能仅因知识启停而消失。' : '')
        + (publication && publicationReply ? `\n\n原 Story 反馈与责任方处理事实（按实际受影响承诺观察，当前候选须重新给出明确结果；旧通过不可代替本次判断）：\n${JSON.stringify({ feedback: publication, response: publicationReply })}` : '')
        + (evidenceFollowup ? `\n\n${evidenceGapFollowup} 对照上述差异和缺口，在现有授权内复用原件、改选观察或说明限制。实证足够时用 results 交回结论及引用，取不到的事实写明原因。`
          + (canCheckEvidence && missingResults.some(item => item.author_action) ? ' 本次只有核验授权。先考虑能否靠已有原件或获准检查补证，确需写入时保留缺证。' : '') : '')
        + (missedDevice.length
          ? `\n\n以下是你先前实际执行后未到观察点的用例。可按仍缺的观察在原授权内选择取证方法。复用仍有效的观察，不改产品。遇到外部阻碍、授权不足或没有新的可执行操作时，返回空 tools 保留缺证。\n` +
            JSON.stringify(missedDevice.map(({ plan, source, step, numbers }) => ({ source, step, numbers, case: plan.id, previous: plan.steps })))
          : '');
      };
      const pickPrompt = verifierPrompt(roundInput, candidate, focusExpectations, verificationScope(), undefined,
        reselect ? correctionFocus : undefined,
        reusable, issuedReview, [], criteria.corrections.filter(item => focusNumbers.includes(item.expectation)), verifierNotes, ownerRequest,
        ownerRequest?.challenges ?? fallbackChallenges) + selectionContext(reusable);
      const selected = await verifierReturn(pickPrompt, { ...material, tools: reusable, selection: true }, picks,
        '已保存当前候选的独立核验请求。', '独立取证操作', deviceGaps.length || hasNewRejection ? lastJudgment?.session : criteria.verifierSession);
      if ('knowledgeChanged' in selected) continue;
      if ('status' in selected) return selected;
      if (!currentKnowledge(selected, workUnitKnowledgeRead(input.projectRoot, input.frameworkRoot))) { retainStaleReturn(selected); continue; }
      const registeredSelection = rows(response(selected.output)?.corrections).length
        && capture() === candidate && !judgments.has(selected.invokeId) ? publishEvidence(input, candidate, selected) : undefined;
      const afterSelection = readWorkUnitExpectations(input.projectRoot, input.feature, input.runId);
      if (stableStringify(continuationSourceBindings(afterSelection.sources)) !== userSourceBasis) continue;
      const selectionRevised = afterSelection.judgments.some(judgment => judgment.id === selected.invokeId && judgment.revised.length);
      const finalMaterial = { ...material,
        expectations: focusNumbers.map(number => afterSelection.expectations[afterSelection.numbers.indexOf(number)]),
        expectation_numbers: focusNumbers };
      const reply = response(selected.output);
      const reportedUt = selectedWorkUnitToolRows(reply?.tools).some(operation => operation.operation === 'ut');
      const previousUt = picks().filter(call => call.index < selected.index).flatMap(call => rows(response(call.output)?.tools)
        .filter(operation => operation.operation === 'ut' && operation.test_targets !== undefined)
        .map(operation => strings(operation.test_targets))).at(-1);
      // Work resumed from this selection may already have its own tool reports. Use what was offered when it chose.
      const issuedSelection = selected.material && 'tools' in selected.material ? selected.material : undefined;
      const wanted = ownerRequest || deviceGaps.length || evidenceFollowup ? []
        : remainingRequiredChecks(issuedSelection?.required_operations ?? required, issuedSelection?.tools)
          // Preserve the independent re-pick's existing check of prior targets. A fixed or owner-led
          // check cannot fill the entire default set when the correction omits a prior explicit choice.
          .filter(operation => operation !== 'ut' || previousUt === undefined || !input.testTargetsFixed && !ownerLed);
      const picked = selectedTools(reply, wanted, reusableSelections);
      const repeatedDeviceCases = new Set<string>();
      const operations = picked.flatMap(operation => {
        if (!deviceGaps.length || !independentDeviceCases(operation)) return [operation];
        const device_plan = operation.device_plan!.filter(item => {
          const repeated = deviceGaps.some(gap =>
            normalizeTcToken(gap.plan.id) === normalizeTcToken(item.id) && gap.plan.expected === item.expected
            && stableStringify(gap.plan.acceptance) === stableStringify(item.acceptance) && gap.triedSteps.includes(stableStringify(item.steps)));
          if (repeated) repeatedDeviceCases.add(item.id);
          return !repeated;
        });
        return device_plan.length ? [{ ...operation, device_plan }] : [];
      }).map(operation => {
        if (operation.operation !== 'ut') return operation;
        if (input.testTargetsFixed && operation.test_targets === undefined) return { ...operation, test_targets: testTargets };
        // Omitting a correction keeps the previous selection in the same check, including any unresolved gap.
        if (!ownerLed && previousUt && (!reportedUt || operation.test_targets === undefined)) return { ...operation, test_targets: previousUt };
        return operation.test_targets !== undefined ? operation : { ...operation, test_targets: testTargets };
      });
      const prepared = operations.map(operation => prepare(operation, reusable, toolHistory));
      const rejected = operations.flatMap((operation, index) => {
        const { problems, runnable } = prepared[index];
        if (!problems.length) return [];
        const fixedUt = operation.operation === 'ut' && input.testTargetsFixed;
        const canRepickUt = fixedUt && !runnable && testTargets.some(file =>
          prepare({ operation: 'ut', test_targets: [file] }, reusable, toolHistory).runnable);
        return problems.map(problem => ({ detail: `${operation.operation}：${problem}${fixedUt ? ' 原用户已限定 UT 目标。' : ''}`,
          fixed: !allows(operation.operation) || fixedUt && !canRepickUt }));
      });
      const preflightSkipped = [...toolChoiceProblems(reply), ...rejected.map(item => item.detail)];
      const repeatedDeviceNotes = [...repeatedDeviceCases].map(id =>
        `testing：${id} 在同一候选上已尝试相同的步骤、预期和验收关联，未到观察点，本次未重新执行。`);
      const skipped = [...preflightSkipped, ...repeatedDeviceNotes];
      const correctable = rejected.filter(item => !item.fixed).map(item => item.detail);
      const knownRejections = picks().flatMap(call => call.material && 'tools' in call.material ? call.material.rejected_operations ?? [] : []);
      const mayCorrect = correctable.some(problem => !knownRejections.includes(problem))
        && (!ownerLed ? picks().filter(call => !unreadable(call.output)).length < 2 : true);
      const partial = prepared.some(item => item.reused.length || item.runnable);
      const askForCorrection = async (known: WorkUnitToolObservation[]): Promise<Outcome | undefined> => {
        const otherRejections = [...new Set(skipped)].filter(reason => !correctable.includes(reason));
        const scope = verificationScope(afterSelection.conditionProblems, selected.instruction, operations.map(operation => operation.operation), known, input.history());
        const prompt = verifierPrompt(roundInput, candidate, finalMaterial.expectations, scope, undefined, reselect ? correctionFocus : undefined,
          known, issuedReview, [], afterSelection.corrections.filter(item => focusNumbers.includes(item.expectation)), verifierNotes, ownerRequest,
          ownerRequest?.challenges ?? fallbackChallenges) + selectionContext(known, skipped);
        const result = await invokeVerifier(`${prompt}\n\n上次预检发现的可补正事项：\n${[...new Set(correctable)].join('\n')}`
          + (otherRejections.length ? `\n\n本次未运行的其它选择：\n${otherRejections.join('\n')}` : '')
          + '\n请在本会话重交完整 JSON，按原授权补齐或改正可修正的选证，复用仍有效的实际原件。按工具回执说明仍未取得的观察和原因。',
          { ...finalMaterial, tools: known, selection: true, rejected_operations: correctable }, selected.session);
        if (result.handoff) return { status: 'handoff', detail: '已保存当前候选的独立核验请求。' };
        if (!result.ok) return pause(result.detail);
      };
      if (mayCorrect && !partial) {
        const stopped = await askForCorrection(reusable);
        if (stopped) return stopped;
        continue;
      }
      const beforeTools = candidate;
      const selectedInputs = prepared.flatMap(({ runnable }) => runnable ? operationInputs(runnable) : []);
      candidate = capture(selectedInputs);
      finalMaterial.candidate_sha256 = candidate;
      // Previously successful reports can only cover the candidate they were collected for.
      const currentTools = reusable;
      let tools: WorkUnitToolObservation[] = [...currentTools];
      const selectedUt: Array<{ operation: WorkUnitToolOperation; observation: WorkUnitToolObservation }> = [];
      const reusedUt = new Set<string>();
      for (const [index, { runnable: selectedOperation }] of prepared.entries()) {
        if (!selectedOperation) continue;
        if (!currentKnowledge(selected, workUnitKnowledgeRead(input.projectRoot, input.frameworkRoot))) { retainStaleReturn(selected); continue constructionRounds; }
        if (input.yieldAtBoundary?.()) return { status: 'transferred', detail: '原工作单元已在安全边界移交。' };
        if (stopped()) return pause('原请求已取消或明示时限已到；保留已经取得的正式原件。');
        const explicitSelection = selectedOperation.operation === 'ut' && reportedUt;
        if (!explicitSelection && currentTools.some(tool => tool.operation === selectedOperation.operation && (tool.operation === 'compile'
          || stableStringify(reusableSelections.get(tool.operation)) === stableStringify(selectedOperation)))) continue;
        const invokeId = `${selected.invokeId}-tool-${index + 1}`;
        const freshObservation = publicationRecheck && [...oldTools, ...offered].some(tool => tool.operation === selectedOperation.operation && disputedTool(tool)
          && (tool.operation === 'compile' || toolHistory.some(event => event.type === 'harness_start' && event.invoke_id === tool.invoke_id
            && 'work_unit_subject' in event && stableStringify(object(event.work_unit_subject)?.selection) === stableStringify(selectedOperation))));
        const observation = await input.runTool(selectedOperation, candidate, invokeId, selectedInputs, undefined, explicitSelection, freshObservation);
        if (observation.pending) return pause(observation.detail);
        if (explicitSelection && observation.executed && observation.invoke_id !== invokeId && !observation.invoke_id.startsWith(invokeId + '-')) {
          reusedUt.add(observation.invoke_id);
        }
        if (selectedOperation.operation === 'ut') selectedUt.push({ operation: selectedOperation, observation });
        if (!tools.some(tool => tool.invoke_id === observation.invoke_id)) tools.push(observation);
      }
      const settledHistory = input.history();
      tools = currentWorkUnitVerificationTools(input.projectRoot, settledHistory, tools);
      const afterTools = capture();
      if (afterTools !== candidate) {
        if (afterTools !== beforeTools || tools.some(tool => tool.executed)) continue;
        candidate = afterTools;
        finalMaterial.candidate_sha256 = candidate;
      }
      if (mayCorrect) {
        const stopped = await askForCorrection(tools);
        if (stopped) return stopped;
        continue;
      }
      let handback = selected;
      if (operations.length || selectionRevised || preflightSkipped.length || ownerRequest && !Array.isArray(reply?.results)) {
        const byInvocation = (observations: readonly WorkUnitToolObservation[]) =>
          stableStringify([...observations].sort((left, right) => left.invoke_id.localeCompare(right.invoke_id)));
        const evaluatedTools = byInvocation(tools);
        const finished = () => {
          const knowledge = workUnitKnowledgeRead(input.projectRoot, input.frameworkRoot);
          return allCalls().filter(call => call.index > selected.index && call.material && 'tools' in call.material && !call.material.selection
          && currentKnowledge(call, knowledge)
          && sameUserSources(call.material, focusNumbers)
          && stableStringify(call.material.expectations) === stableStringify(finalMaterial.expectations)
          && stableStringify(call.material.expectation_numbers) === stableStringify(finalMaterial.expectation_numbers)
          && byInvocation(call.material.tools) === evaluatedTools);
        };
        if (!finished().length && input.yieldAtBoundary?.()) return { status: 'transferred', detail: '原工作单元已在安全边界移交。' };
        const finalPrompt = verifierPrompt(roundInput, candidate, finalMaterial.expectations,
          verificationScope(afterSelection.conditionProblems, selected.instruction, [], tools, settledHistory), tools,
          reselect ? correctionFocus : undefined, undefined, issuedReview, skipped,
          afterSelection.corrections.filter(item => focusNumbers.includes(item.expectation)), verifierNotes, ownerRequest,
          ownerRequest?.challenges ?? fallbackChallenges) + (reusedUt.size
            ? `\n\n所选 UT 沿用先前执行原件（调用 ${[...reusedUt].join('、')}），本次未重新执行这些检查。` : '');
        const final = await verifierReturn(finalPrompt, { ...finalMaterial, tools, rejected_operations: skipped }, finished, '已保存真实工具原件及独立终验请求。', '独立终验',
          afterSelection.verifierSession ?? selected.session);
        if ('knowledgeChanged' in final) continue;
        if ('status' in final) return final;
        const nextTools = selectedTools(response(final.output), [], new Map());
        const toolChoices = (choices: readonly WorkUnitToolOperation[]) => stableStringify(choices.map(tool => selectUtTargets(tool).tool));
        const repeatedSelection = picks().some(call => call.index < final.index
          && toolChoices(selectedTools(response(call.output), [], new Map())) === toolChoices(nextTools));
        const newUtError = repeatedSelection && nextTools.some(next => next.operation === 'ut' && selectedUt.some(({ operation, observation }) => {
          const selection = !input.testTargetsFixed && next.test_targets === undefined ? { ...next, test_targets: operation.test_targets } : next;
          const tests = selectUtTargets(selection).tool.test_targets;
          if (stableStringify(tests) !== stableStringify(operation.test_targets)) return false;
          const facts = workUnitUtErrorFacts(input.projectRoot, observation);
          const scope = workUnitUtScope(settledHistory, observation.invoke_id);
          return facts && scope && !issuedSelection?.tools.some(earlier => workUnitUtScope(settledHistory, earlier.invoke_id) === scope
            && workUnitUtErrorFacts(input.projectRoot, earlier) === facts);
        }));
        if (nextTools.length && (!repeatedSelection || newUtError)) continue;
        // Every offered open defect is closed or still open by index; an incomplete account goes back once, and stays open.
        const judged = issuedReview?.open.length ? parseQualityReview(final.output) : undefined;
        const unaccounted = judged ? accountOffered(issuedReview!.open, judged).unaccounted : [];
        if (judged?.coverage.read.length && unaccounted.length && finished().filter(call => !unreadable(call.output)).length < 2) {
          const result = await invokeVerifier(`${finalPrompt}\n\n上次交回的通读没有交代完开放缺陷序号 ${JSON.stringify(unaccounted)}。请在本会话重交完整 JSON，把每条写进 review.closed 或 review.open。`,
            { ...finalMaterial, tools }, final.session);
          if (result.handoff) return { status: 'handoff', detail: '已保存真实工具原件及独立终验请求。' };
          if (!result.ok) return pause(result.detail);
          continue;
        }
        handback = final;
      } else if (repeatedDeviceNotes.length) {
        // There was no new tool evidence to bring back to the verifier. Keep the notice on the existing exit.
        skippedDeviceReturn = { candidate, notes: repeatedDeviceNotes };
      }
      if (capture() !== candidate) continue;
      const registered = handback.invokeId === selected.invokeId ? registeredSelection : undefined;
      if (!registered && input.history().some(event => event.type === 'work_unit_evidence' && event.invoke_id === handback.invokeId)) {
        return pause(resultText(feedback, missing) || current?.reasons.join('；') || '独立原件已保存，仍缺可复核结果。');
      }
      const output = registered ?? publishEvidence(input, candidate, handback);
      if (issuedReview) {
        try { writeReviewReport(input, handback.invokeId, candidate, handback.output, issuedReview, output); } catch { /* The page is display only. */ }
      }
      if (review) {
        (require('./requirement-home') as typeof import('./requirement-home')).refreshRequirementHome(input.projectRoot, input.feature);
      }
      continue;
    }
    // Tools the judgment rested on that did not succeed reach the author first-hand, as on the direct path.
    if (!input.direct) toolFeedback = ownerResponse?.material && 'tools' in ownerResponse.material ? ownerResponse.material.tools : failedTools;
    const same = (a: WorkUnitExpectation, b: WorkUnitExpectation) => stableStringify(a) === stableStringify(b);
    // `expectation` indexes the independent expectations the author was given; an authorization gap may stand alone.
    type CannotContinue = { expectation?: WorkUnitExpectation; result?: WorkUnitEvidenceResult; attempted: string; reason: string;
      ref?: string; hold: boolean; authorization?: boolean; original?: string };
    const readAuthorLimitations = (forPause = false) => authors.flatMap(call => {
      const previous = call.material as AuthorInput;
      return rows(response(call.output)?.cannot_continue).flatMap<CannotContinue>(item => {
        const position = typeof item.expectation === 'number' ? previous.expectation_numbers?.indexOf(item.expectation) ?? item.expectation : -1;
        const issuedExpectation = previous.expectations?.[position];
        const expectation = issuedExpectation ?? expectations[position];
        const attempted = text(item.attempted), reason = text(item.reason);
        const authorization = item.responsibility === 'authorization';
        // A single-result author revises derived design itself; such an item stays with its repairs.
        const localDesign = item.responsibility === 'local_design' && !input.ownsDerivedDesign;
        if (item.defect !== undefined || !attempted || !reason || previous.authority_basis !== input.authorityBasis) return [];
        if (item.responsibility === 'local_design' && input.ownsDerivedDesign) return [];
        const now = expectation && feedback.find(result => same(result.expectation, expectation)
          && (!forPause || result.expectation_number === item.expectation));
        if (localDesign && !forPause) {
          const ref = text(item.design_ref) ?? '未注明设计位置';
          return now && previous.design_refs && input.designRefs && previous.design_refs[ref] === input.designRefs[ref] && !mayRetry(call.at)
            ? [{ expectation, result: now, attempted, reason, ref, hold: true }] : [];
        }
        if (forPause && (authorization || localDesign)) return [];
        const then = expectation && previous.feedback.find(result => same(result.expectation, expectation));
        if (forPause) {
          const original = call.authorReturn;
          const number = now?.expectation_number;
          if (!now || now.status === 'satisfied' || number === undefined
            || (!issuedExpectation && !then) || !sameUserSources(previous, [number])
            || original?.feature !== input.feature || original.runId !== input.runId || !original.path) return [];
          return [{ expectation, result: now, attempted, reason, hold: false, original: reportPath(original.path) }];
        }
        if (authorization) return now?.status === 'satisfied' ? []
          : [{ expectation, result: now || undefined, attempted, reason, hold: !then, authorization }];
        return now && then ? [{ expectation, result: now, attempted, reason, hold: false }] : [];
      });
    });
    const cannot = readAuthorLimitations();
    const design: WorkUnitDesignFeedback[] = input.allowRepair ? [...new Map(cannot.flatMap(item => item.ref && item.result
      ? [[stableStringify([item.result.expectation, item.ref]), { result: item.result, ref: item.ref, attempted: item.attempted, reason: item.reason }] as const]
      : [])).values()] : [];
    const renderCannot = (items: readonly CannotContinue[]) => [...new Set(items.map(item => {
      const detail = `${item.expectation?.action ?? '授权缺口'}：${item.attempted}；${item.reason}`;
      if (!item.authorization) return detail;
      const resume = item.result?.expectation_number;
      return `${detail}。原授权方可补。续点 ${resume === undefined ? '本工作单元的授权缺口' : `独立预期 ${resume}`}`;
    }))];
    const cannotText = renderCannot(cannot);
    const verdict = ownerResponse && judgments.get(ownerResponse.invokeId);
    if (verdict && ownerRequest?.challenges.length && verdict.material.owner_verification?.author_invoke_id !== ownerRequest.author_invoke_id) {
      const unresolved = ownerRequest.challenges.some(item => current?.pendingChallenges?.some(pending => stableStringify(pending) === stableStringify(item)));
      choiceProblems.push(unresolved ? '此前已按同一候选和原件复核，仍缺可采信的独立回应。附上此前交回。'
        : '同一候选上已答复这项异议，当前没有新的原件。附上此前判词，有新的可核对事实时可继续质疑。');
    }
    const receivedJudgment = verdict || lastEvidence;
    const original = receivedJudgment ? reportPath(receivedJudgment.original.path) : undefined;
    const priorDeliveries = authors.filter(call => call.material?.candidate_sha256 === candidate).reverse();
    const previousAuthorRequest = selfCheckHandback && lastAuthor ? history[lastAuthor.index]?.handoff_request?.path : undefined;
    const historicalOnly = previousAuthorRequest && selfCheckHandback?.candidate_sha256 !== candidate && !lastEvidence;
    const shownResults = ownerLed ? feedback.filter(item => {
      if (item.status === 'missing_evidence' && (item.actual === UNOBSERVED_WORK_UNIT_EXPECTATION
        || historicalOnly && !item.evidence.length && !item.author_action)) return false;
      if (ownerRequest) return ownerRequest.numbers.includes(item.expectation_number!);
      const facts = verdictFacts(item);
      return !priorDeliveries.some(call => call.instruction?.includes(verdictHeading(item)) && (call.material as AuthorInput).feedback.some(previous =>
        previous.expectation_number === item.expectation_number && verdictFacts(previous) === facts
        && call.instruction!.includes(verdictText(input, [previous], history))));
    }) : [];
    const pendingNumbers = (status: WorkUnitEvidenceResult['status']) => feedback.flatMap(item =>
      item.status === status && item.expectation_number !== undefined ? [item.expectation_number] : []);
    const absent = pendingNumbers('missing_evidence');
    const contrary = pendingNumbers('counterexample');
    const home = requirementHomePath(input.projectRoot, input.feature);
    const currentGaps = ownerLed && (absent.length || contrary.length) ? [
      absent.length ? `缺证原编号：${absent.join('、')}。可用 verify:[编号] 主动补证或重验，例如 verify:[${absent[0]}]。` : '',
      contrary.length ? `反例原编号：${contrary.join('、')}。` : '',
      feedback.some(item => item.actual === UNOBSERVED_WORK_UNIT_EXPECTATION) ? `${UNOBSERVED_WORK_UNIT_EXPECTATION}。` : '',
      fs.existsSync(home) ? `现行逐项结果和依据见 ${path.relative(input.projectRoot, home).replace(/\\/g, '/')}。`
        : '判据与来源见上方原承诺编号。',
    ].filter(Boolean).join(' ') : undefined;
    const toolFeedbackCall = ownerResponse || lastJudgment;
    const operationRejections = (ownerLed || input.verifyOnly) && toolFeedbackCall?.material && 'tools' in toolFeedbackCall.material
      ? toolFeedbackCall.material.rejected_operations ?? [] : [];
    const receivedIssues = ownerLed && receivedJudgment ? current?.judgmentIssues?.[receivedJudgment.id] ?? [] : [];
    const judgmentFeedback = original && receivedIssues.length
      ? `独立判词待补或拒收事项（原件 ${original}）：\n${receivedIssues.join('\n')}` : undefined;
    const judgmentFeedbackShown = judgmentFeedback && priorDeliveries.some(call => call.instruction?.includes(judgmentFeedback));
    const toolFeedbackRequest = !input.direct && toolFeedbackCall ? history[toolFeedbackCall.index]?.handoff_request?.path : undefined;
    const toolFeedbackIndex = path.relative(input.projectRoot, path.resolve(input.runDir, toolFeedbackRequest ?? 'events.jsonl')).replace(/\\/g, '/');
    const previousToolFeedback = !input.direct && prior?.candidate_sha256 === candidate && prior.authority_basis === input.authorityBasis
      ? [...prior.tool_feedback ?? [], ...prior.self_checks ?? []] : [];
    const earlierChecks = (selfChecks ?? []).filter(tool => tool.executed && (tool.operation === 'ut' && lastAuthor
      && !tool.invoke_id.startsWith(lastAuthor.invokeId + '-self-') || !!selfCheckHandback
      && previousSelfChecks.some(item => stableStringify(item) === stableStringify(tool))));
    const newChecks = (selfChecks ?? []).filter(tool => !earlierChecks.includes(tool));
    const outstandingChallenges = (current?.pendingChallenges ?? []).map(item => `独立预期 ${item.expectation} 的异议待回应：${item.reason}`);
    const details = (limitations = cannotText) => [resultText(feedback, missing), ...qualityText(defects), ...limitations, ...toolFeedback.map(tool => tool.detail), ...choiceProblems,
      ...operationRejections, judgmentFeedback, ...outstandingChallenges,
      ...(publication ? publication.findings.map(finding => `${finding.problem}\n原件：${finding.evidence.join('、')}\n续办条件：${finding.close_condition}`) : []),
      required.includes('testing') && !allows('testing') ? unavailable('testing') : undefined].filter(Boolean).join('\n');
    const blockedHere = (item: CannotContinue) => item.hold || item.authorization && item.result?.author_action === false;
    const ownerHasBlocked = ownerDelivering && finalSaved && cannot.some(blockedHere)
      && feedback.filter(result => result.status !== 'satisfied').every(result => cannot.some(item => item.result === result && blockedHere(item))) && !sendable.length;
    if (input.verifyOnly && !input.allowAuthor) {
      const gaps = feedback.filter(result => result.status === 'missing_evidence');
      const requiresAuthor = gaps.filter(result => result.author_action === true).map(result => result.expectation_number);
      const rejected = lastEvidence && lastJudgmentIssues?.length ? [rejectionHeading(lastEvidence.original.path), ...lastJudgmentIssues] : [];
      return { ...pause([`独立核验未完成，${verificationSummary(feedback)}。`,
        requiresAuthor.length ? `缺证原编号 ${requiresAuthor.join('、')} 需要有写权的一方处理。本次只有核验授权。` : '',
        details(), ...rejected,
        ...current?.reasons ?? [],
      ].filter(Boolean).join('\n')), ...(gaps.length && requiresAuthor.length === gaps.length ? { waitKind: 'human' as const } : {}) };
    }
    if (!publicationNeedsAuthor && (!ownerLed && saved && !input.allowAuthor || ownerHasBlocked)) {
      return { ...pause(details() || current?.reasons.join('；') || '当前缺独立证据或已无获准的可执行动作。'), ...(design.length ? { design } : {}) };
    }
    if (!input.allowAuthor) return pause(resultText(feedback, missing) || '当前请求尚无施工授权。');
    // Scoped and final handbacks can display different subsets of the current judgment's tool facts.
    const progress = selfCheckHandback
      ? { decisions: selfCheckHandback.decisions, noProgress: selfCheckHandback.no_progress }
      : authorProgress(ownerLed ? oldTools : toolFeedback);
    const hasNewVerification = !!(ownerRequest && ownerResponse && verdict?.index !== undefined
      && verdict.index > lastAuthor!.index);
    const hasVerificationProgress = hasNewVerification && (newUtSelfCheckFacts === undefined || prior?.decisions !== progress.decisions);
    const { decisions } = progress;
    const noProgress = newUtSelfCheckFacts === undefined ? progress.noProgress
      : newUtSelfCheckFacts || hasVerificationProgress || mayRetry(lastAuthor?.at) ? 0 : (prior?.no_progress ?? 0) + 1;
    const hasNewAuthorRejection = choiceProblems.some(problem => !prior?.rejected_requests?.includes(problem))
      || receivedIssues.some(issue => !priorDeliveries.some(call => call.instruction?.includes(`\n${issue}`)));
    if ((!selfCheckHandback || newUtSelfCheckFacts === false) && noProgress >= 2 && !hasVerificationProgress && !hasNewAuthorRejection
      && !newSelfCheckFacts(selfChecks ?? [])) {
      const latest = new Map(readAuthorLimitations(true).map(item => [item.result!.expectation_number,
        `作者报告独立预期 ${item.result!.expectation_number} 受阻：${item.attempted}；${item.reason}。原件 ${item.original}`]));
      const limitations = [...renderCannot(cannot.filter(item => item.authorization || item.hold)), ...latest.values()];
      return { ...pause(`连续两次获准行动后实际交回，当前结果无决策变化。\n${[details(limitations), ...newChecks.map(tool => tool.detail)].filter(Boolean).join('\n')}`, true),
        ...(design.length ? { design } : {}) };
    }
    const material = { candidate_sha256: candidate, feedback: ownerLed ? feedback : [], expectations, expectation_numbers: numbers,
      tool_feedback: toolFeedback, quality_feedback: sendable,
      ...(publication ? { publication_feedback: publication } : {}),
      ...(userSources.length ? { user_sources: userSources } : {}),
      ...(selfChecks?.length ? { self_checks: selfChecks } : {}),
      ...(ownerRequest ? { verification_feedback: { request: ownerRequest, evidence: original } } : {}),
      ...(choiceProblems.length ? { rejected_requests: choiceProblems } : {}),
      authority_basis: input.authorityBasis, design_refs: input.designRefs, no_progress: noProgress, decisions };
    // A return refused for its writes is not read back; the next author call is told why, in the refusal's own words.
    const refused = history.slice((lastAuthor?.index ?? -1) + 1).filter(event => event.type === 'agent_invoke_end' && event.phase === CONSTRUCTION_AUTHOR)
      .map(event => (event as unknown as Record<string, unknown>).write_evidence_rejected).filter((value): value is string => typeof value === 'string').at(-1);
    const noPostActionScreen = ownerLed && noPostActionScreenNotice(ownerRequest?.numbers ?? numbers,
      current?.candidateSha256 === candidate ? current.satisfiedWithoutPostActionScreen : undefined, priorDeliveries.map(call => call.instruction));
    const prompt = [`继续负责原工作单元 ${input.feature}。当前候选 ${candidate}。`, source, roundInput.design, input.writeScope,
      ...(publication ? [`原 Story 写作任务交回当前工作单元的未了问题。请按原有授权核对、订正或据实澄清；证据不足时说明具体续办条件。${JSON.stringify(publication)}\n在最终 JSON 中交 publication_response: {"feedback_invoke_id":${JSON.stringify(publication.feedback_invoke_id)},"explanation":"实际调查、解释或修订","evidence_refs":["原件项目相对路径#位置"]}，适用时仍可用 verify 指定受影响的原预期。确须原正式设计责任方修订的真实冲突，用已有 cannot_continue 中 responsibility="local_design" 及实际 design_ref、attempted、reason 交回，不自行扩大写权。`] : []),
      ...(publication?.response_pending_owner ? ['随附前台补充答复尚未由原工作责任方核实。按本次真实工程与原件调查后交回你实际承担的说明，经当前核验再继续 Story。'] : []),
      ...(previousAuthorRequest ? [`先前任务书及随附原件位置见 ${reportPath(previousAuthorRequest)}。以本次候选和下列反馈决定后续。`] : []),
      ...(!input.managedExecutionOnly ? [`即席自查的步骤文件和临时文件都放 ${path.posix.dirname(STEPS_FILE_CONTRACT.recommended_write_path)}/，主步骤文件按即席工具给的路径写：${STEPS_FILE_CONTRACT.recommended_write_path}；其他自查临时文件放项目外的系统临时目录。`] : []),
      ...(refused ? [`上次交回未被采信：${refused}`] : []),
      `现行独立预期和关闭条件（expectation 为原承诺编号）：\n${JSON.stringify(expectations.map((item, index) => ({ expectation: numbers[index], ...item })))}`,
      ...(ownerLed ? [interpretationGuidance] : []),
      ...(ownerLed && effectiveUserSources.length ? ['若按新补充作出的整单核验还有编号漏答，可用 verify:"all" 请独立方重验。受补充影响的承诺按当前来源核对，其余仍适用的原件可以复用。'] : []),
      ...(criteria.corrections.length ? [`按用户来源订正的判据：\n${JSON.stringify(criteria.corrections)}`] : []),
      ...(ownerRequest ? [`你请求的独立核验已返回。判词原件 ${original ?? '缺可采信的交回原件'}。以下是本次范围在当前候选上的正式结论。`] : []),
      ...(ownerLed && shownResults.length ? [verdictText(input, shownResults, history)] : shownResults.map(result =>
        `反馈：独立预期 ${result.expectation_number}\n${resultText([{ ...result, evidence: feedbackOriginals(input, result) }])}`)),
      ...(currentGaps ? [currentGaps] : []),
      ...(noPostActionScreen ? [noPostActionScreen] : []),
      ...(judgmentFeedback && !judgmentFeedbackShown ? [judgmentFeedback] : []),
      ...qualityText(sendable),
      ...(toolFeedback.length ? [...ownerToolFeedbackText(input.projectRoot, toolFeedback, previousToolFeedback),
        `完整工具原件清单见 ${toolFeedbackIndex}。按工具调用编号查 ${toolFeedbackRequest ? '签发材料 tools' : 'harness_end 的 work_unit_tool_result'}。`] : []),
      ...(selfChecks?.length ? [['你选择的正式自查已交回：',
        ...earlierChecks.filter(tool => tool.operation === 'ut').map(tool =>
          `沿用先前的 UT 原件（调用 ${tool.invoke_id}）。本次未重新执行该检查。`),
        ...ownerToolFeedbackText(input.projectRoot, earlierChecks, previousSelfChecks),
        ...(newChecks.length ? [renderToolEvidence(newChecks, input.projectRoot)] : []),
        '读取实跑原件并决定后续。仍缺自查时可用 tools 选择适用操作。相同候选上的相同自查结果已交回时，可省略 tools。',
      ].join('\n')] : []),
      ...(choiceProblems.length ? [`以下请求不能执行：\n${choiceProblems.join('\n')}`] : []),
      ...(operationRejections.length ? [`独立核验操作未执行的原因：\n${operationRejections.join('\n')}`] : []),
      ...skippedDeviceReturn?.notes ?? [],
      ...outstandingChallenges,
      ...(ownerLed ? ['你决定如何组织交付，可自行实现、用授权内的原生能力委派、调查或换验证方法。交回 JSON 中可选 tools 做受管自查，结果会先回本会话。用 verify:"all" 核验本单元，或用 verify:[原承诺编号] 补证或重验指定承诺。verify_reason 可写要调查的事实和项目相对原件路径。对当前已满足项有新的可核对事实时，可给 challenge:[{"expectation":原编号,"reason":"具体异议","evidence":["原件或用户来源路径#位置"]}]。独立判断回到本会话。仍在调查时用 deliver:false。准备交验时返回 deliver:true 或省略这些字段。每个候选首次交验时，会根据已有有效证据按需发起本单元的整单核验。已有当前候选的整单判词，且适用检查和未决事项未变时，仅再次交验会沿用已有结论，漏答或缺证的编号继续待核。'] : []),
      ...(cannot.length ? [`保留已报告无法继续的事项，处理其它获准工作：\n${cannotText.join('\n')}`] : []),
      input.ownsDerivedDesign
        ? '持续实现、测试及取证。可在授权内修订本单派生设计（如验收的测试层级、内部拆分、非用户承诺的实现选择）并在实现里落实。八章稿沿现有投影从蓝图再生。需要记录调整及原因时，可在最终 JSON 的 local_design 列出 [{"design_ref":"设计位置","change":"改了什么","reason":"原因"}]。要改用户承诺或扩大授权（受保护路径、用户排除的范围、敏感操作）时不改，写进 cannot_continue 并附 responsibility="authorization"，其它工作照常做完。按真实动作交回当前候选。'
        : '持续实现、测试及取证。遇到共享设计、扩大范围或敏感动作先报告实际依赖及有权入口。按真实动作交回当前候选。',
      `最终 JSON 可用 test_targets 列当前授权范围内需实际运行的单测文件。cannot_continue 记录不能继续的事项，形状为 {"expectation":独立预期序号,"attempted":"实际尝试","reason":"不能继续的原因"}，与某条承诺无关的授权缺口可不带 expectation。${input.ownsDerivedDesign
        ? '扩大授权或改用户承诺附 responsibility="authorization"，由原授权方处理。'
        : '本项确须原设计作者局部修订时附 responsibility="local_design" 和正式设计 design_ref；扩大授权附 responsibility="authorization"，由原授权方处理。'}判据与用户来源对不上时，可用 verify 选该编号并在 verify_reason 写原始来源和你的读法。用 cannot_continue 申报时，在 attempted 填该承诺的 source_ref 或原用户裁决的项目相对路径#位置，在 reason 写你的读法。对某条通读缺陷有据不同意时不改，在 cannot_continue 写 {"defect":通读缺陷序号,"reason":"不改的原因","evidence":["可复核事实的原件位置"]}，由独立方按原关闭条件和你的事实复核。`,
    ].join('\n\n');
    const result = await input.invoke(CONSTRUCTION_AUTHOR, prompt, material, publication || selfCheckHandback || ownerRequest || !ownerHasCurrentSources ? lastAuthor?.session : undefined);
    if (result.handoff) return { status: 'handoff', detail: selfCheckHandback ? '已保存正式自查原件和原作者请求。' : '已保存本工作单元的原生作者请求和独立反馈。' };
    if (!result.ok) return pause(result.detail);
  }
}
