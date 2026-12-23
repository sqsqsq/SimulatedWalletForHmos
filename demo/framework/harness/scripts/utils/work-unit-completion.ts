import { createHash } from 'node:crypto';
import { spawnSync } from 'node:child_process';
import * as fs from 'node:fs';
import * as path from 'node:path';
import { featureDeviceTestPaths, featureFilePath, featurePhaseReportsDir, relFeaturesDir, resolveFeatureArtifact } from '../../config';
import { resolveProbeFrameworkRoot } from '../../repo-layout';
import { readInvokeFinalText, supportsProviderSessionResume } from './agent-invoke';
import { type CurrentDisposition, type CurrentDispositionProblem, resolveCurrentDisposition } from './check-disposition';
import type { ChangeUnitArtifact } from './change-unit-model';
import { asChangeUnitArtifact, enumerateCanonicalChangeUnits, inspectDerivedFeatureBinding, loadCanonicalChangeUnit } from './change-unit-path';
import type { ChangeUnitReadySet } from './change-unit-ready-set';
import type { ChangeUnitCompletionObservation } from './change-unit-completion';
import { originalDeliveryForManifest, readOriginalDeliveryRuns } from './delivery-origin';
import { readRunControl } from './goal-run-control';
import { tryParseCuFeatureId } from './feature-identity';
import { classifyGoalRunsDir } from './goal-runner-phase';
import { isInitialDesignManifest, loadGoalRunManifestFromRun, type GoalRunManifest, type InitialDesignGoalManifest } from './goal-manifest';
import { filterAuthoritativeEvents, loadEventsJsonlStrict, type GoalRunEvent } from './goal-runner-phase';
import { capturePhaseInvocationSnapshot, phaseWriteConflictProblems } from './phase-write-boundary';
import { isInsideProjectRoot, realProjectPath } from './project-relative-path';
import { acceptedSessionReport, handbackInvocationCompleted, readExecutionRequestOriginal, verifiedReadonlyReturn, type HandoffReference } from './session-execution-handoff';
import { stableStringify } from './evidence-bytes';
import { currentWorkUnitVerificationTools, WORK_UNIT_REPORT_PHASES, workUnitToolCurrent, workUnitToolDir, workUnitUtErrorsWithoutAssertionFailure, type WorkUnitToolObservation, type WorkUnitToolOperation } from './work-unit-tools';
import { requirementHomePath } from './requirement-home';
import { resolveArtifact, resolveToolScreenshot, SCREEN_ARTIFACT_KINDS } from './hylyre-artifact-resolution';
import { reduceCase } from './hylyre-crossrow-verifier';
import { loadHylyreOutputSchema } from './hylyre-contract-schema';
import { validateLiteSchema } from './lite-json-schema';
import type { ArtifactRefV1, CaseResultV1, StepResultV1 } from './hylyre-result-protocol';
import { lastScreenAction } from '../../../profiles/hmos-app/harness/native-request-steps';
import type { CheckResult } from './types';
import { applicableContinuationSources, continuationSourceBindings, imageRequirementReplacement, sourcesForIssuedUserBindings,
  type ContinuationImpact, type ExpectationCorrection, type IndependentDesignComparison, type IndependentRequestExpectation, type RequestSource } from './independent-request-observations';
import type { ExpectationChallenge, OwnerVerification } from './work-unit-construction';
import { EXCLUDED_DIR_NAMES } from './product-source-files';
import { isProgramSource, readProjectStructure } from './project-structure';
import { rebuildableSource, requestBuildInputRoots } from './request-execution-inputs';
import { isProductTarget } from './request-intake';
import { readSignedExtensionVerifierKnowledge, type ExtensionVerifierKnowledge } from './knowledge-context';
import { readExtensionVerifierKnowledge, sameExtensionVerifierKnowledge } from './extension-runtime';
import { ordinaryFile } from './extension-files';

export { rebuildableSource } from './request-execution-inputs';

export type WorkUnitExpectation = IndependentRequestExpectation;
export const UNOBSERVED_WORK_UNIT_EXPECTATION = '缺当前候选的独立验收原件';

export const TOOL_READBACK_NOTICE = '引用位置读不回：';

type CollectReadbackFacts = (invokeId: string, issue: string, keys: readonly string[]) => void;

export interface WorkUnitEvidenceResult {
  expectation: WorkUnitExpectation;
  expectation_number?: number;
  status: 'satisfied' | 'counterexample' | 'missing_evidence';
  actual: string;
  evidence: string[];
  /** Exact references in the current, signed knowledge originals; never product or tool observations. */
  knowledge_evidence?: string[];
  author_action?: boolean;
}

type ExpectationOwner = 'combination' | 'unassigned' | { change_unit_id: string };

export interface WorkUnitCompletion extends CurrentDisposition {
  runId: string;
  candidateSha256?: string;
  workUnitResults: WorkUnitEvidenceResult[];
  satisfiedWithoutPostActionScreen?: Array<Pick<WorkUnitEvidenceResult, 'expectation_number' | 'evidence'>>;
  previousCandidateEvidenceGaps?: WorkUnitEvidenceResult[];
  pendingChallenges?: ExpectationChallenge[];
  judgmentIssues?: Record<string, string[]>;
  evidenceCounts?: { independentDeviceBatches: number; promisesUsingAuthorOriginals: number; expiredOriginalsRejected: number };
  verificationComplete: boolean;
  /** A current candidate has a retained independent return whose knowledge basis requires a new judgment. */
  knowledgeRecheckNeeded?: true;
  knowledgeRecheckNumbers?: number[];
  /** Open defects from the independent read-through that have consequences but no expectation number. */
  qualityDefects?: QualityDefect[];
  /** Non-blocking read-through suggestions; they never start a repair round. */
  qualitySuggestions?: string[];
}

export type QualityConsequence = 'correctness' | 'authorization' | 'budget' | 'recovery';
const CONSEQUENCES: readonly QualityConsequence[] = ['correctness', 'authorization', 'budget', 'recovery'];
export interface QualityDefect {
  location: string; consequence: QualityConsequence; counterexample: string; evidence: string[]; close_condition: string;
  /** The author disputed it with facts and the verifier kept it open without new facts: open and reported, not sent back. */
  held?: true;
  /** The verifier's new facts answering the author's dispute; they go back to the author with the defect. */
  reply?: string;
}
export interface QualityReview {
  coverage: { read: string[]; unread: Array<{ path: string; reason: string }> };
  defects: QualityDefect[]; suggestions: string[]; demoted: number; closed: number[];
  /** Offered defects the verifier found still open, by index; `facts` answers the author's dispute with something new. */
  open: Array<{ defect: number; facts?: string }>;
}

/**
 * Only a literally identical claim is the same claim: location, wrong behavior, consequence and close condition all equal.
 * Anything else is a new claim; an occasional near-duplicate is the price of never swallowing a different error.
 */
export function qualityKey(defect: Pick<QualityDefect, 'location' | 'consequence' | 'counterexample' | 'close_condition'>): string {
  return stableStringify([defect.location.trim(), defect.counterexample.trim(), defect.consequence, defect.close_condition.trim()]);
}

/**
 * One reader for every construction return (author and verifier): the whole reply, else its last fenced block,
 * else an object closing the reply. Explanatory prose around the JSON is allowed.
 */
export function readReplyObject(text: string | undefined): { value?: Record<string, unknown>; problem?: string } {
  const body = text?.trim();
  if (!body) return { problem: '交回为空' };
  const fenced = [...body.matchAll(/\x60{3}[^\n\x60]*\n([\s\S]*?)\x60{3}/g)].map(match => match[1]).reverse();
  const closing: string[] = [];
  for (let at = body.lastIndexOf('\n{'); at > 0; at = body.lastIndexOf('\n{', at - 1)) closing.push(body.slice(at + 1));
  const parse = (source: string): Record<string, unknown> | string => {
    try {
      const parsed = JSON.parse(source) as unknown;
      return parsed && typeof parsed === 'object' && !Array.isArray(parsed) ? parsed as Record<string, unknown> : '顶层不是 JSON 对象';
    } catch (error) { return (error as Error).message; }
  };
  for (const item of [body, ...fenced, ...closing]) {
    const value = parse(item);
    if (typeof value !== 'string') return { value };
  }
  // Where and why: the reply's own last JSON block when it has one, else the whole reply.
  return { problem: parse(fenced[0] ?? body) as string };
}

/** Read the verifier's `review` block. A defect without a concrete counterexample or close condition stays a suggestion. */
export function parseQualityReview(text: string | undefined): QualityReview | undefined {
  const parsed = readReplyObject(text).value?.review;
  const review = parsed && typeof parsed === 'object' && !Array.isArray(parsed) ? parsed as Record<string, unknown> : undefined;
  if (!review) return undefined;
  const textOf = (value: unknown) => typeof value === 'string' ? value.trim() : '';
  const list = (value: unknown) => Array.isArray(value) ? value : [];
  const coverage = (review.coverage && typeof review.coverage === 'object' ? review.coverage : {}) as Record<string, unknown>;
  const defects: QualityDefect[] = [];
  const suggestions = list(review.suggestions).map(textOf).filter(Boolean);
  let demoted = 0;
  for (const row of list(review.defects)) {
    const item = (row && typeof row === 'object' ? row : {}) as Record<string, unknown>;
    const defect = { location: textOf(item.location), consequence: textOf(item.consequence) as QualityConsequence,
      counterexample: textOf(item.counterexample), close_condition: textOf(item.close_condition),
      evidence: list(item.evidence).map(textOf).filter(Boolean) };
    if (defect.location && defect.counterexample && defect.close_condition && CONSEQUENCES.includes(defect.consequence)) defects.push(defect);
    else if (defect.location || defect.counterexample) { demoted += 1; suggestions.push([defect.location, defect.counterexample].filter(Boolean).join('：')); }
  }
  return { coverage: { read: list(coverage.read).map(textOf).filter(Boolean),
    unread: list(coverage.unread).flatMap(entry => {
      const row = (entry && typeof entry === 'object' ? entry : {}) as Record<string, unknown>;
      return textOf(row.path) ? [{ path: textOf(row.path), reason: textOf(row.reason) }] : [];
    }) }, defects, suggestions, demoted, closed: list(review.closed).filter((value): value is number => Number.isInteger(value)),
    open: list(review.open).flatMap(entry => {
      const row = (entry && typeof entry === 'object' ? entry : { defect: entry }) as Record<string, unknown>;
      return Number.isInteger(row.defect) ? [{ defect: row.defect as number, ...(textOf(row.facts) ? { facts: textOf(row.facts) } : {}) }] : [];
    }) };
}

/**
 * How one review accounts for the open defects it was offered: each index closed or still open, the rest unaccounted
 * and unchanged. A listed defect identical to an offered claim is that claim repeated; any other listed defect is new.
 */
export function accountOffered(offered: readonly QualityDefect[], quality: QualityReview): {
  closed: number[]; open: Map<number, string | undefined>; unaccounted: number[]; added: QualityDefect[];
} {
  const closed = [...new Set(quality.closed)].filter(index => offered[index]);
  const open = new Map(quality.open.filter(item => offered[item.defect] && !closed.includes(item.defect)).map(item => [item.defect, item.facts] as const));
  const added: QualityDefect[] = [];
  for (const defect of quality.defects) {
    const index = offered.findIndex((item, at) => !closed.includes(at) && qualityKey(item) === qualityKey(defect));
    if (index < 0) added.push(defect);
    else if (!open.has(index)) open.set(index, undefined);
  }
  return { closed, open, unaccounted: offered.flatMap((_, index) => closed.includes(index) || open.has(index) ? [] : [index]), added };
}

interface WorkUnitConstructionEvidence extends WorkUnitCompletion {
  childRuns?: ReadonlyMap<string, string>;
  combinationResults?: WorkUnitEvidenceResult[];
  readySet?: ChangeUnitReadySet;
}

type WorkUnitRunEvent = GoalRunEvent & {
  candidate_sha256?: string;
  original?: HandoffReference;
  work_unit_evidence_tool?: string;
  work_unit_tool_result?: WorkUnitToolObservation;
  work_unit_subject?: { tests?: string[]; origin_request?: string; inputs?: HandoffReference[]; selection?: { test_plan?: string; device_plan?: unknown[] } };
  completion_target?: string;
  required_operations?: string[];
};

function sha256(bytes: string | Buffer): string {
  return createHash('sha256').update(bytes).digest('hex');
}

function fileMatches(root: string, ref: HandoffReference): boolean {
  try {
    const file = fs.realpathSync(path.resolve(root, ref.path));
    return isInsideProjectRoot(fs.realpathSync(root), file) && sha256(fs.readFileSync(file)) === ref.sha256;
  } catch { return false; }
}

function expectationKey(item: WorkUnitExpectation): string {
  return stableStringify(item);
}

function eventsForRun(runDir: string): WorkUnitRunEvent[] {
  const events = loadEventsJsonlStrict(path.join(runDir, 'events.jsonl'));
  if (events.corruptLines.length) throw new Error('当前 run 的原始事件不可读取');
  return filterAuthoritativeEvents(events.events);
}

function candidateInputs(projectRoot: string, feature: string): { paths: string[]; binding?: string } | undefined {
  const identity = tryParseCuFeatureId(feature);
  if (!identity) return undefined;
  const loaded = loadCanonicalChangeUnit(projectRoot, identity.blueprintId, identity.changeUnitId);
  const unit = asChangeUnitArtifact(loaded.changeUnit);
  const paths = new Set<string>();
  const visited = new Set<string>();
  const dependencies: Array<{ unit: string; requires: string[][]; provides: string[] }> = [];
  function include(current: ChangeUnitArtifact): void {
    if (visited.has(current.change_unit_id)) return;
    visited.add(current.change_unit_id);
    dependencies.push({ unit: current.change_unit_id,
      requires: current.requires.map(item => [item.from_change_unit_id, item.provide_id]).sort(),
      provides: current.provides.map(item => item.provide_id).sort() });
    for (const touch of current.touches) {
      for (const ref of touch.write_refs) {
        const rel = ref.replace(/^planned:/, '').split('#')[0];
        if (rel && !rel.includes(':') && isInsideProjectRoot(projectRoot, path.resolve(projectRoot, rel))) paths.add(rel);
      }
    }
    for (const item of current.requires) {
      const dependency = loadCanonicalChangeUnit(projectRoot, identity!.blueprintId, item.from_change_unit_id);
      include(asChangeUnitArtifact(dependency.changeUnit));
    }
  }
  include(unit);
  if (!paths.size) throw new Error('正式 CU 未提供可定位的候选文件');
  const binding = stableStringify(dependencies.sort((left, right) => left.unit.localeCompare(right.unit)));
  return { paths: [...paths], binding };
}

/** Hash product bytes and test inputs the actual unit can change. The built/install object remains in tool evidence. */
function singleRequestProductRoots(projectRoot: string, roots: string[], flat: boolean, product: (file: string) => boolean): string[] | undefined {
  // Ignored build outputs are not candidate bytes: a tool's own build must not change the candidate it is checking.
  const listed = (...roots: string[]) => {
    const git = spawnSync('git', ['ls-files', '-z', '--cached', '--others', '--exclude-standard', '--', ...roots], {
      cwd: projectRoot, windowsHide: true, encoding: 'utf8', maxBuffer: 64 * 1024 * 1024,
    });
    return git.status === 0 ? git.stdout.split('\0').filter(Boolean) : undefined;
  };
  const productDirs = !flat && roots.some(root => fs.statSync(path.resolve(projectRoot, root), { throwIfNoEntry: false })?.isDirectory());
  if (productDirs) return listed(...roots) ?? roots;
  return listed()?.filter(product);
}

function readCandidate(projectRoot: string, feature: string, runId: string, plannedInputs: readonly string[] = [],
  issuedThrough?: number) {
  const unit = candidateInputs(projectRoot, feature);
  const featureDirectory = path.relative(projectRoot, featureFilePath(projectRoot, feature, '')).replace(/\\/g, '/');
  const featuresDirectory = relFeaturesDir(projectRoot).replace(/\\/g, '/');
  const testInputDirs = ['testing', 'device-testing', 'ut'].map(dir => `${featureDirectory}/${dir}`);
  const generatedTestReport = resolveFeatureArtifact(projectRoot, feature, 'test-report.md').actualPath;
  // Step result trees and the generated home page are outputs of verification, not candidate input.
  // Author-owned tests, plans, cases and assertions beside them stay in the candidate.
  const generatedResults = [...WORK_UNIT_REPORT_PHASES.map(phase => featurePhaseReportsDir(projectRoot, feature, phase)),
    requirementHomePath(projectRoot, feature)].map(file => path.relative(projectRoot, file).replace(/\\/g, '/'));
  const runtimeExcluded = ['framework', 'framework.local.json', '.codex', '.cursor', '.claude', '.maison', generatedTestReport,
    '.hylyre', 'tmp_hypium', 'doc/app-snapshot-cache', ...generatedResults,
    ...testInputDirs.map(dir => `${dir}/trace.json`)];
  const runDir = featureFilePath(projectRoot, feature, `goal-runs/${runId}`);
  const framework = resolveProbeFrameworkRoot(projectRoot);
  const structure = readProjectStructure(projectRoot, { frameworkRoot: framework });
  const declared = requestBuildInputRoots(projectRoot, framework, structure);
  const events = eventsForRun(runDir);
  const changed = unit ? [] : authorChanges(projectRoot, events).map(write => write.path);
  // Source the author was allowed to change is part of the delivery wherever it lies. A project that does not say where
  // its source is has every source file checked. Both only make the candidate stricter; neither opens a write.
  const unplaced = !declared.some(file => structure.holds(file));
  const product = (file: string) => declared.some(root => file === root || file.startsWith(root + '/'))
    || isProductTarget(projectRoot, framework, file, isProgramSource(file) && (changed.includes(file)
      || unplaced && !file.split('/').some(part => EXCLUDED_DIR_NAMES.has(part))) ? [file] : [], structure);
  const productRoots = unit ? [...unit.paths, ...declared.filter(file => !fs.statSync(path.resolve(projectRoot, file), { throwIfNoEntry: false })?.isDirectory())]
    : singleRequestProductRoots(projectRoot, declared, structure.flat, product);
  const observedProduct = changed.filter(product);
  const tests = featureDeviceTestPaths(projectRoot, feature);
  const rel = (file: string) => path.relative(projectRoot, file).replace(/\\/g, '/');
  const standardPlans = new Set([rel(tests.topPlan.actualPath), rel(tests.topPlan.canonicalPath), rel(tests.stableDerivedPlan)]);
  const issuedInputs = (issuedThrough === undefined ? events : events.slice(0, issuedThrough + 1)).flatMap(event => {
    const subject = event.work_unit_subject;
    if (event.type !== 'harness_start' || !subject) return [];
    const generatedPlan = event.phase === 'testing' && event.invoke_id && subject.selection?.device_plan?.length
      ? rel(path.join(workUnitToolDir(projectRoot, feature, runId, 'testing', event.invoke_id), 'independent-test-plan.md')) : undefined;
    return [...subject.tests ?? [], ...subject.inputs?.filter(ref => ref.path !== subject.origin_request && ref.path !== generatedPlan).map(ref => ref.path) ?? []];
  });
  const selected = new Set([...plannedInputs, ...issuedInputs].flatMap(file => {
    try {
      const located = rel(realProjectPath(projectRoot, file, 'candidate test input'));
      return located.startsWith('framework/') ? [] : [located];
    } catch { return []; }
  }));
  const actualInput = (file: string) => standardPlans.has(file) || selected.has(file)
    || testInputDirs.some(dir => file.startsWith(dir + '/') && /\.(?:test|spec)\.(?:[cm]?[jt]sx?|ets)$/iu.test(file));
  const roots = [...productRoots ?? [], ...testInputDirs, ...standardPlans, ...observedProduct, ...selected];
  const snapshot = capturePhaseInvocationSnapshot({ projectRoot, protectedRoots: roots, executionRole: 'author' }, {
    wholeProject: !productRoots, runtimeExcluded, includeFiles: [...selected], strictRead: true,
  });
  if (snapshot.failureReason) throw new Error(snapshot.failureReason);
  const rebuildable = rebuildableSource(projectRoot, framework);
  const entries = snapshot.entries.filter(entry => actualInput(entry.path)
    || !(entry.path === featuresDirectory || entry.path.startsWith(featuresDirectory + '/')) && (!!productRoots || product(entry.path))
      && !(entry.kind === 'file' && rebuildable(entry.path, entry.sha256)));
  return { sha256: sha256(JSON.stringify([unit?.binding, entries])), files: new Set(entries.filter(entry => entry.kind === 'file').map(entry => entry.path)) };
}

function gitIgnored(projectRoot: string, files: readonly string[]): Set<string> {
  if (!files.length) return new Set();
  const git = spawnSync('git', ['check-ignore', '-z', '--stdin'], { cwd: projectRoot, input: files.join('\0'), windowsHide: true,
    encoding: 'utf8', maxBuffer: 64 * 1024 * 1024 });
  return new Set(git.status === 0 ? git.stdout.split('\0').filter(Boolean) : []);
}

/**
 * The files this unit's author changed in its own windows after `since`: its owned writes, and the writes a refused return
 * made inside the author's own domains, which stay on disk and in the candidate (real run dev3). Git-ignored paths and files
 * the profile regenerates on every build are build state, not changes. The one reading behind the candidate, tool targets,
 * the verifier's read-through list and default UT targets.
 */
export function authorChanges(projectRoot: string, events: readonly GoalRunEvent[], since = 0): Array<{ path: string; how: string }> {
  const rows = events.slice(since).flatMap(event => {
    if (event.type !== 'phase_write_observed' || event.phase !== 'work-unit-author') return [];
    const { owned, observations } = event as { owned?: unknown; observations?: unknown };
    const own = (Array.isArray(observations) ? observations : []).filter(row => row?.owner === event.phase
      && Array.isArray(row.roles) && row.roles.some((role: { kind?: unknown }) => role?.kind === 'source' || role?.kind === 'artifact'));
    return [...Array.isArray(owned) ? owned : [], ...own].flatMap(row => typeof row?.path === 'string'
      && isInsideProjectRoot(projectRoot, path.resolve(projectRoot, row.path)) ? [{ path: String(row.path), how: String(row.how ?? 'modified') }] : []);
  });
  const latest = [...new Map(rows.map(row => [row.path, row])).values()];
  const ignored = gitIgnored(projectRoot, latest.map(row => row.path));
  const rebuildable = rebuildableSource(projectRoot);
  return latest.filter(row => !ignored.has(row.path) && !rebuildable(row.path));
}

/** A released author's tool targets: the files it changed that still exist. */
export function authorToolTargets(projectRoot: string, events: readonly GoalRunEvent[]): string[] {
  return authorChanges(projectRoot, events).map(write => write.path).filter(file => fs.existsSync(path.resolve(projectRoot, file))).sort();
}

/**
 * A released single result's tools check what its author changed. With no change of this run's author still present
 * (the product already holds, or a later run checks an earlier run's change), compile and testing check the whole
 * released layer; UT runs the existing tests the verifier selected inside that layer, without a coverage duty on source
 * nobody changed, and reports a missing target when it selected none there.
 */
export function releasedToolTargets(projectRoot: string, events: readonly GoalRunEvent[],
  tool: { operation: string; test_targets?: readonly string[] }, layer: readonly string[]): string[] {
  const changed = authorToolTargets(projectRoot, events);
  if (changed.length) return changed;
  // ponytail: the whole-layer fallback lists every layer file in the tool subject; record directories instead if a huge layer makes events heavy.
  if (tool.operation !== 'ut') return [...layer];
  const inLayer = (file: string) => layer.some(root => file === root || file.startsWith(root.replace(/\/+$/, '') + '/'));
  return (tool.test_targets ?? []).map(file => file.replace(/\\/g, '/')).filter(inLayer);
}

export function captureWorkUnitCandidate(projectRoot: string, feature: string, runId: string, plannedInputs?: readonly string[]): string {
  return readCandidate(projectRoot, feature, runId, plannedInputs).sha256;
}

function rootInputs(projectRoot: string, manifest: InitialDesignGoalManifest) {
  const { readIndependentRequestExpectations, readIndependentDesignComparison, applyExpectationCorrections } = require('./independent-request-observations') as typeof import('./independent-request-observations');
  const expected = readIndependentRequestExpectations(projectRoot, manifest);
  const comparison = expected && readIndependentDesignComparison(projectRoot, manifest, expected);
  const expectations = [...expected?.items ?? []];
  const corrections = comparison?.corrections ?? [];
  const applied = new Set<string>();
  applyExpectationCorrections(expectations, expectations.map((_, number) => number), corrections, applied);
  const units = enumerateCanonicalChangeUnits(projectRoot, manifest.feature).map(item => asChangeUnitArtifact(item.changeUnit));
  const ownership = units.length ? comparison?.ownership : undefined;
  const owners = new Map<number, ExpectationOwner>();
  const repeated = new Set<number>();
  for (const item of ownership ?? []) {
    if (owners.has(item.expectation)) repeated.add(item.expectation);
    const owner = item.owner;
    owners.set(item.expectation, typeof owner === 'string' || units.some(unit => unit.change_unit_id === owner.change_unit_id)
      ? owner : 'unassigned');
  }
  for (const index of repeated) owners.set(index, 'unassigned');
  return { expectations, owners, units, applied, corrections, sources: expected?.sources ?? [], conditionProblems: expected?.conditionProblems,
    designCorrectionProblems: comparison?.imageCorrectionProblems,
    pendingUserSources: comparison ? comparison.pendingUserSources ?? [] : expected?.pendingUserSources ?? [],
    continuationImpacts: comparison?.continuationImpacts ?? [],
    verifierSession: comparison?.providerSessionId ?? expected?.providerSessionId };
}

type WorkUnitExpectationRead = ReturnType<typeof resolveWorkUnitCriteria> & { missing: string[]; root?: { feature: string; runId: string } };

function workUnitExpectationsFromRead(projectRoot: string, manifest: GoalRunManifest, origin: InitialDesignGoalManifest | null,
  root?: ReturnType<typeof rootInputs>, events?: WorkUnitRunEvent[]): WorkUnitExpectationRead {
  try {
    const current = root ?? (origin && rootInputs(projectRoot, origin));
    if (!origin || !current?.expectations.length) return { ...resolveWorkUnitCriteria([], [], [], [], new Set(), []), missing: ['缺原始用户来源的独立可观察预期'] };
    const identity = tryParseCuFeatureId(manifest.feature);
    const numbers = current.expectations.flatMap((_item, number) => {
      const owner = current.owners.get(number);
      const applicable = identity ? owner && typeof owner !== 'string' && owner.change_unit_id === identity.changeUnitId
        : !current.units.length || owner === 'combination';
      return applicable ? [number] : [];
    });
    const runDir = path.resolve(projectRoot, manifest.report_dir);
    const phases = origin.initial_design.requested_phases;
    const combination = isInitialDesignManifest(manifest) && current.units.length > 0;
    const verifyOnly = combination || phases.length > 0 && phases.every(phase => ['compile', 'review', 'ut', 'testing'].includes(phase));
    const base = workUnitKnowledgeBasePhases(phases, verifyOnly, combination);
    return { ...resolveWorkUnitCriteria(numbers.map(number => current.expectations[number]), numbers, current.sources,
      readWorkUnitJudgments(projectRoot, manifest, events ?? eventsForRun(runDir), runDir, base), new Set(current.applied), current.corrections, current.verifierSession,
      current.pendingUserSources, current.continuationImpacts, current.conditionProblems, current.designCorrectionProblems),
      missing: identity && !numbers.length ? ['正式 CU 缺其负责的独立预期归属'] : [], root: { feature: origin.feature, runId: origin.run_id } };
  } catch (error) {
    return { ...resolveWorkUnitCriteria([], [], [], [], new Set(), []), missing: [String(error)] };
  }
}

export function readWorkUnitExpectations(projectRoot: string, feature: string, runId: string): WorkUnitExpectationRead {
  try {
    const manifest = loadGoalRunManifestFromRun(projectRoot, runId, { feature });
    return workUnitExpectationsFromRead(projectRoot, manifest, originalDeliveryForManifest(projectRoot, manifest));
  } catch (error) {
    return { ...resolveWorkUnitCriteria([], [], [], [], new Set(), []), missing: [String(error)] };
  }
}

function missingEvidence(expectation: WorkUnitExpectation, actual: string): WorkUnitEvidenceResult {
  return { expectation, status: 'missing_evidence', actual, evidence: [] };
}

interface ToolFact {
  tool: WorkUnitToolObservation;
  candidate: string;
  index: number;
  startedAt: number;
  author: boolean;
}

function readActualTools(projectRoot: string, events: readonly WorkUnitRunEvent[], former = false): Map<string, ToolFact> {
  const started = new Map<string, { event: WorkUnitRunEvent; index: number }>();
  const authors = new Set(events.flatMap(event => event.type === 'agent_invoke_end' && event.phase === 'work-unit-author' && event.invoke_id ? [event.invoke_id] : []));
  const tools = new Map<string, ToolFact>();
  const frameworkRoot = resolveProbeFrameworkRoot(projectRoot);
  for (const [index, event] of events.entries()) {
    const id = event.invoke_id, operation = event.work_unit_evidence_tool;
    const candidate = event.candidate_sha256;
    if (!id || !operation || !candidate || event.phase !== operation) continue;
    if (event.type === 'harness_start') started.set(id, { event, index });
    const issued = started.get(id);
    if (event.type !== 'harness_end' || !issued) continue;
    const start = issued.event;
    if (start.work_unit_evidence_tool !== operation || start.candidate_sha256 !== candidate) continue;
    const tool = event.work_unit_tool_result;
    if (tool?.operation !== operation || tool.invoke_id !== id || !tool.executed || !Array.isArray(tool.evidence) || !tool.evidence.length) continue;
    if (tool.observations?.some(observation => !tool.evidence.some(ref => ref.path === observation.path && ref.sha256 === observation.sha256))) continue;
    if (former || (start.work_unit_subject?.inputs ?? []).every(ref => fileMatches(projectRoot, ref))
      && workUnitToolCurrent(projectRoot, frameworkRoot, tool, false)) {
      const author = authors.has(id.replace(/-self-\d+(?:-\d+)?$/u, ''));
      tools.set(id, { tool, candidate, index, startedAt: issued.index, author });
    }
  }
  return tools;
}

function sameCandidate(productRoot: string, feature: string, runId: string, candidate: string) {
  const fingerprints = new Map<number, string>();
  return (sha: string | undefined, issuedAt: number) => {
    if (sha === candidate) return true;
    if (!sha) return false;
    // Adding a separate test plan to later tool inputs changes the whole fingerprint. The earlier test still
    // covers the same product when the original input set, read from its issued start, hashes to the same bytes.
    if (!fingerprints.has(issuedAt)) fingerprints.set(issuedAt, readCandidate(productRoot, feature, runId, [], issuedAt).sha256);
    return sha === fingerprints.get(issuedAt);
  };
}

function currentToolFacts(projectRoot: string, events: readonly WorkUnitRunEvent[], matches: ReturnType<typeof sameCandidate>) {
  return new Map([...readActualTools(projectRoot, events)].filter(([, fact]) => matches(fact.candidate, fact.startedAt)));
}

export function readCurrentWorkUnitTools(projectRoot: string, feature: string, runId: string,
  events: readonly GoalRunEvent[], candidate: string): WorkUnitToolObservation[] {
  return [...currentToolFacts(projectRoot, events, sameCandidate(projectRoot, feature, runId, candidate)).values()].map(fact => fact.tool);
}

type SourceRead = { lines: Array<{ line: number; text: string }> } | { pointer: string[] };
interface EvidenceObservation { ref: string; value: unknown; artifacts?: string[]; nativeCase?: CaseResultV1;
  utCase?: readonly [outcome: string, suite: string | undefined, test: string]; sourceRead?: SourceRead }
type DeviceScreenshot = HandoffReference & { caseId: string };
type DeviceCaseTiming = { steps: readonly StepResultV1[]; lastAction?: number };
type DeviceCaseFile = { caseId?: string; status: CheckResult['status']; original?: true;
  screen?: 'before' | 'after' | 'failed_action'; timing?: DeviceCaseTiming };

/** The locator names the exact recorded step, using the original JSON Pointer syntax. */
function deviceStepAt(reference: string, record: DeviceCaseFile | undefined): StepResultV1 | undefined {
  if (!record?.original || !record.timing) return;
  const pointer = reference.slice(reference.indexOf('#') + 1);
  // An attachment locator reads the attachment, not a claim that the enclosing step executed.
  if (/^\/steps\/\d+\/artifacts(?:\/|$)/u.test(pointer)) return;
  const index = /^\/steps\/(0|[1-9]\d*)(?:\/|$)/u.exec(pointer)?.[1];
  const step = index === undefined ? undefined : record.timing.steps[Number(index)];
  return step?.index === Number(index) ? step : undefined;
}

type DeviceEvidenceTiming = { ref: string; device?: DeviceCaseFile; step?: StepResultV1; index: number };

function isDeviceScreenAction(step?: StepResultV1): boolean {
  return step?.role === 'action' && !!lastScreenAction([{ [step.kind]: {} }]);
}

const timingReasons = {
  'same-case-screen-too-early': '所引同例画面采于这些步骤之前',
  'same-case-screen-not-cited': '所引画面来自其它用例，未引用这些步骤的同例画面',
  'same-case-screen-time-unknown': '所引同例画面的采集时点无法核实',
  'step-not-executed': '所引步骤受阻、跳过或尚未实际执行',
  'step-failed': '所引步骤实际执行失败',
  'before-screen-without-action': '只引了动作之前那屏，缺同用例中与该时点对应的已执行较早操作定位',
} as const;
type TimingReason = keyof typeof timingReasons;

function deviceStepInput(file: string, operation: WorkUnitToolObservation['operation']): boolean {
  return operation === 'testing' && path.posix.basename(file) === 'request-steps.json';
}

function sameDeviceCase(screen: DeviceEvidenceTiming, item: DeviceEvidenceTiming): boolean {
  return screen.index === item.index && !!screen.device?.timing && item.device?.timing === screen.device.timing;
}

function screenCoversStep(screen: DeviceEvidenceTiming, item: DeviceEvidenceTiming, counterexample: boolean): boolean {
  if (!sameDeviceCase(screen, item) || !item.step) return false;
  // The end screen was captured after the reached steps of this case.
  if (screen.device?.screen !== 'before') return true;
  const before = screen.device.timing?.lastAction;
  const step = item.step.index + 1;
  // A front screen at the attempted operation can show why the action failed.
  return before !== undefined && (step < before || step === before && counterexample && item.step.outcome.status === 'failed');
}

function matchedDeviceAssertion(step?: StepResultV1): boolean {
  return step?.device_session === true && step.role === 'assertion' && step.outcome.status === 'passed'
    && step.outcome.observation?.kind === 'assertion' && step.outcome.observation.matched === true;
}

function actionRelativeScreens<T extends DeviceEvidenceTiming>(observed: readonly T[], counterexample: boolean) {
  const screens = observed.filter(item => item.device?.screen);
  const assertionAnchors = new Map<T, number>();
  const usable = screens.filter(screen => {
    if (screen.device?.screen !== 'before') return screen.device?.screen === 'after';
    if (counterexample || observed.some(item =>
      isDeviceScreenAction(item.step) && item.step?.device_session === true && item.step.outcome.status === 'passed'
        && screenCoversStep(screen, item, false))) return true;
    const timing = screen.device.timing;
    const lastAction = timing?.lastAction;
    // The provider captured the front screen after the prefix, immediately before the last planned screen action.
    if (!timing || lastAction === undefined || !observed.some(item => item.step && item.step.index + 2 === lastAction
      && matchedDeviceAssertion(item.step) && sameDeviceCase(screen, item))) return false;
    if (!timing.steps.some(step => step.index + 2 < lastAction && isDeviceScreenAction(step)
      && step.device_session === true && step.outcome.status === 'passed')) return false;
    assertionAnchors.set(screen, lastAction);
    return true;
  });
  const gaps = new Map<TimingReason, T[]>();
  let separateAssertions = false;
  for (const item of observed) {
    const step = item.step;
    if (!step) continue;
    let reason: TimingReason;
    if (step.device_session !== true || step.outcome.status === 'blocked' || step.outcome.status === 'skipped') reason = 'step-not-executed';
    else if (step.outcome.status === 'failed' && !counterexample) reason = 'step-failed';
    else {
      if (!screens.length || screens.some(screen => screenCoversStep(screen, item, counterexample))) continue;
      if (matchedDeviceAssertion(step)) {
        separateAssertions = true;
        continue;
      }
      const own = screens.filter(screen => sameDeviceCase(screen, item));
      reason = !own.length ? 'same-case-screen-not-cited'
        : own.every(screen => screen.device?.screen === 'before' && screen.device.timing?.lastAction !== undefined)
          ? 'same-case-screen-too-early' : 'same-case-screen-time-unknown';
    }
    gaps.set(reason, [...gaps.get(reason) ?? [], item]);
  }
  return { usable, gaps, separateAssertions, assertionAnchors };
}

function readableToolObservations(projectRoot: string, tool: WorkUnitToolObservation): Set<string> {
  return new Set(tool.observations?.filter(ref => fileMatches(projectRoot, ref)).map(ref => ref.path));
}

function artifactDescriptor(value: unknown): value is ArtifactRefV1 {
  if (!value || typeof value !== 'object') return false;
  const record = value as Record<string, unknown>;
  return typeof record.kind === 'string' && (SCREEN_ARTIFACT_KINDS.has(record.kind)
    || 'path' in record && 'sha256' in record);
}

function utCaseAt(value: unknown, locator: string): EvidenceObservation['utCase'] {
  const indexed = /^\/testResult\/(passed_tests|failures)\/(0|[1-9]\d*)(?:\/|$)/u.exec(locator);
  if (!indexed) return;
  const rows = (value as { testResult?: Record<string, unknown> } | null)?.testResult?.[indexed[1]];
  const entry = Array.isArray(rows) ? rows[Number(indexed[2])] : undefined;
  if (typeof entry?.test === 'string' && entry.test.trim() && entry.test.trim() !== '<unknown>') {
    return [indexed[1], typeof entry.suite === 'string' ? entry.suite.trim() : undefined, entry.test.trim()];
  }
}

function observationLineRange(locator: string) {
  const lines = /^L(\d+)(?:-L?(\d+))?(?![\w-])/.exec(locator);
  if (lines) return { first: Number(lines[1]), last: Number(lines[2] ?? lines[1]), length: lines[0].length };
}

const normalizeObservationText = (text: string) => text.replace(/\s+/g, ' ').trim();

function observedSourceLines(content: string, first: number, quote?: string) {
  let offset = 0;
  const lines = content.split(/\r?\n/).flatMap((row, at) => {
    const text = normalizeObservationText(row);
    if (!text) return [];
    const line = { line: first + at, text, end: offset + text.length };
    offset = line.end + 1;
    return [line];
  });
  if (!quote) return lines;
  const text = lines.map(line => line.text).join(' ');
  const at = text.indexOf(quote);
  if (at < 0) return;
  const lastAt = text.lastIndexOf(quote);
  const lineAt = (position: number) => lines.findIndex(line => position < line.end);
  const firstLine = lineAt(at), lastLine = lineAt(at + quote.length - 1);
  // A quote is locatable only if every occurrence covers the same source lines.
  if (firstLine !== lineAt(lastAt) || lastLine !== lineAt(lastAt + quote.length - 1)) return;
  return lines.slice(firstLine, lastLine + 1);
}

function addsNewSourceObservation(previous: Iterable<EvidenceObservation>, observed: readonly EvidenceObservation[]): boolean {
  const originals = [...previous];
  return observed.some(({ ref, value, sourceRead }) => {
    if (!sourceRead) return false;
    const file = ref.split('#', 1)[0];
    const sameFile = originals.filter(item => item.ref.split('#', 1)[0] === file);
    if (!sameFile.length) return false;
    if ('lines' in sourceRead) {
      const positions = new Set<number>();
      const texts = new Set<string>();
      for (const { sourceRead: original } of sameFile) {
        if (!original || !('lines' in original)) return false;
        for (const { line, text } of original.lines) {
          positions.add(line);
          texts.add(text);
        }
      }
      return sourceRead.lines.some(({ line, text }) => !positions.has(line) && !texts.has(text));
    }
    if (typeof value !== 'string' && typeof value !== 'number' && typeof value !== 'boolean') return false;
    return sameFile.every(({ sourceRead: original, value: oldValue }) => original && 'pointer' in original
      && oldValue !== value && !(original.pointer.length <= sourceRead.pointer.length
        && original.pointer.every((key, at) => key === sourceRead.pointer[at])));
  });
}

function observationAt(projectRoot: string, ref: string, files: ReadonlySet<string>, toolOriginal = false,
  screenshots: ReadonlyMap<string, DeviceScreenshot> = new Map(), parsedOriginals?: Map<string, unknown>, verifiedContent?: string): EvidenceObservation | undefined {
  const separator = ref.indexOf('#');
  const file = ref.slice(0, separator < 0 ? ref.length : separator).replace(/\\/g, '/');
  if (!files.has(file)) return;
  if (/\.png$/iu.test(file)) {
    const screenshot = screenshots.get(file);
    if (separator >= 0 && ref.slice(separator + 1).toUpperCase() !== screenshot?.caseId.toUpperCase()) return;
    return screenshot && resolveToolScreenshot(projectRoot, screenshot) ? { ref, value: screenshot.sha256 } : undefined;
  }
  if (separator < 1 || separator === ref.length - 1) return;
  const locator = ref.slice(separator + 1);
  try {
    const original = path.resolve(projectRoot, file);
    if (!locator.startsWith('/')) {
      if (toolOriginal && path.extname(file) === '.json') return;
      const content = verifiedContent ?? fs.readFileSync(original, 'utf8');
      // A verifier quotes the original verbatim, or names lines `L12`/`L12-L14`, optionally with a wrapped quote such as
      // `L12 \`text\`` (spaces for tabs) and an unwrapped note after. A bare quote must appear in the file and a quote
      // after lines within those lines, whitespace aside; lines without a wrapped quote read back as written; a paraphrase
      // never does. No line drift is tolerated: the verifier cites the same immutable original it read (plan 0dad87e7).
      const read = (value: string, within: string, first: number, quote?: string): EvidenceObservation => {
        const lines = toolOriginal ? undefined : observedSourceLines(within, first, quote);
        return { ref: `${file}#${locator}`, value, ...(lines ? { sourceRead: { lines } } : {}) };
      };
      const found = (quoted: string, within: string, first = 1) => {
        const quote = normalizeObservationText(quoted);
        return quote && normalizeObservationText(within).includes(quote) ? read(quote, within, first, quote) : undefined;
      };
      const lines = observationLineRange(locator);
      if (!lines) return found(/`([^`]*)`/.exec(locator)?.[1] ?? locator.trim().replace(/^["'“「]+|["'”」]+$/g, ''), content);
      const { first, last, length } = lines;
      const rows = content.split(/\r?\n/);
      const text = first >= 1 && last >= first && last <= rows.length ? rows.slice(first - 1, last).join('\n') : '';
      const rest = locator.slice(length);
      const wrapped = /`([^`]*)`/.exec(rest) ?? /"([^"]*)"|“([^”]*)”|「([^」]*)」|'([^']*)'/.exec(rest);
      if (wrapped) return found(wrapped.slice(1).find(part => part !== undefined) ?? '', text, first);
      return text.trim() ? read(text, text, first) : undefined;
    }
    const artifacts = new Set<string>();
    let nativeCase: CaseResultV1 | undefined;
    const verifyDescriptor = (artifact: ArtifactRefV1): boolean => {
      const resolved = resolveArtifact(original, artifact);
      if (!resolved.ok || (artifact.bytes !== undefined && fs.statSync(resolved.absolutePath).size !== artifact.bytes)) return false;
      artifacts.add(path.relative(projectRoot, resolved.absolutePath).replace(/\\/g, '/'));
      return true;
    };
    const nestedArtifactsValid = (value: unknown): boolean => {
      if (artifactDescriptor(value)) return verifyDescriptor(value);
      return !value || typeof value !== 'object' || Object.values(value).every(nestedArtifactsValid);
    };
    // Only the caller's current digest-checked tool batch can supply a parsed native original.
    let value: unknown;
    if (toolOriginal && parsedOriginals?.has(original)) value = parsedOriginals.get(original);
    else {
      value = JSON.parse(verifiedContent ?? fs.readFileSync(original, 'utf8'));
      if (toolOriginal) parsedOriginals?.set(original, value);
    }
    const utCase = toolOriginal ? utCaseAt(value, locator) : undefined;
    const observeCase = (object: unknown): void => {
      if (!object || typeof object !== 'object') return;
      const row = object as Record<string, unknown>;
      if (typeof row.id === 'string' && Array.isArray(row.steps) && typeof row.expected_check_mode === 'string') nativeCase = row as unknown as CaseResultV1;
    };
    const pointer = locator.slice(1).split('/').map(part => part.replace(/~1/g, '/').replace(/~0/g, '~'));
    for (const key of pointer) {
      if (!value || typeof value !== 'object' || !Object.prototype.hasOwnProperty.call(value, key)) return;
      if (toolOriginal && artifactDescriptor(value) && !verifyDescriptor(value)) return;
      if (toolOriginal) observeCase(value);
      value = (value as Record<string, unknown>)[key];
    }
    if (value !== null && value !== '' && value !== undefined && (!toolOriginal || nestedArtifactsValid(value))) {
      if (toolOriginal) observeCase(value);
      return { ref: `${file}#${locator}`, value, ...(artifacts.size ? { artifacts: [...artifacts] } : {}),
        ...(nativeCase ? { nativeCase } : {}), ...(utCase ? { utCase } : {}), ...(!toolOriginal ? { sourceRead: { pointer } } : {}) };
    }
  } catch { /* An unresolved locator supplies no observation. */ }
}

/** A successful case in a failed UT batch must be identifiable in the cited native record. */
function namedUtPassAt(projectRoot: string, reference: string, files: ReadonlySet<string>): EvidenceObservation | undefined {
  const caseRef = /^.+?#\/testResult\/passed_tests\/(?:0|[1-9]\d*)(?=\/|$)/u.exec(reference)?.[0];
  if (!caseRef) return;
  const observedCase = observationAt(projectRoot, caseRef, files, true);
  if (!observedCase?.utCase) return;
  return reference === caseRef ? observedCase : observationAt(projectRoot, reference, files, true);
}

/** Resolve only the existing native result collections for navigation. Leave the case index to the verifier. */
function utCaseCollections(projectRoot: string, file: string): string[] {
  if (!/\.json$/iu.test(file)) return [];
  try {
    const result = JSON.parse(fs.readFileSync(path.resolve(projectRoot, file), 'utf8'))?.testResult;
    return ['passed_tests', 'failures'].flatMap(key => {
      const rows = result?.[key];
      return Array.isArray(rows) && rows.length ? [`${file}#/testResult/${key}/<用例索引>`] : [];
    });
  } catch { return []; }
}

function nativeStepCaptureFiles(projectRoot: string, check: CheckResult, caseFile: string, actual: CaseResultV1,
  observations: ReadonlyMap<string, HandoffReference>, lastAction?: number): string[] {
  try {
    const original = path.resolve(projectRoot, caseFile);
    return actual.steps.flatMap(step => {
      if (step.device_session !== true || step.outcome.status !== 'failed') return [];
      const dirname = path.posix.dirname(caseFile);
      const metadata = path.posix.join(dirname, lastAction && step.index + 1 < lastAction ? 'before-action' : '', 'device-test-run.meta.json');
      const metaRef = observations.get(metadata);
      if (!check.affected_files?.includes(metadata) || !metaRef || !fileMatches(projectRoot, metaRef)) return [];
      const { failure_dir: folder } = JSON.parse(fs.readFileSync(path.resolve(projectRoot, metadata), 'utf8')) as { failure_dir?: string };
      if (!folder) return [];
      const captureDir = fs.realpathSync(path.resolve(projectRoot, folder));
      if (!isInsideProjectRoot(fs.realpathSync(path.dirname(original)), captureDir)) return [];
      const anchor = path.join(captureDir, path.basename(original));
      return step.artifacts.flatMap(artifact => {
        if (!SCREEN_ARTIFACT_KINDS.has(artifact.kind)) return [];
        const resolved = resolveArtifact(anchor, artifact);
        if (!resolved.ok || artifact.bytes !== undefined && fs.statSync(resolved.absolutePath).size !== artifact.bytes) return [];
        const relative = path.relative(fs.realpathSync(projectRoot), resolved.absolutePath).replace(/\\/g, '/');
        return observations.get(relative)?.sha256 === resolved.sha256 ? [relative] : [];
      });
    });
  } catch { return []; }
}

/** Only registered case originals and their actual native step captures belong to a case. */
function deviceCaseFiles(projectRoot: string, tool: WorkUnitToolObservation): Map<string, DeviceCaseFile> {
  const report = tool.evidence.find(ref => ref.path.endsWith('/script-report.json'));
  if (tool.operation !== 'testing' || !report || !fileMatches(projectRoot, report)) return new Map();
  const observations = new Map((tool.observations ?? []).map(ref => [ref.path, ref]));
  try {
    const { checks } = JSON.parse(fs.readFileSync(path.resolve(projectRoot, report.path), 'utf8')) as { checks?: CheckResult[] };
    return new Map((checks ?? []).flatMap(check => {
      if (check.id !== 'request_device_native') return [];
      const structured = check.structured as { request_device_case?: { tc_id?: string }; request_device_case_source?: { original?: string };
        request_device_screen_facts?: { before?: string[]; after?: string[]; last_action?: { step: number } } } | undefined;
      const caseId = structured?.request_device_case?.tc_id;
      const facts = structured?.request_device_screen_facts;
      const caseFile = structured?.request_device_case_source?.original;
      const caseRef = caseFile && check.affected_files?.includes(caseFile) ? observations.get(caseFile) : undefined;
      const raw = caseRef && fileMatches(projectRoot, caseRef)
        ? JSON.parse(fs.readFileSync(path.resolve(projectRoot, caseRef.path), 'utf8')) as CaseResultV1 : undefined;
      const actual = raw && raw.id === caseId && Array.isArray(raw.steps) ? raw : undefined;
      const lastAction = facts?.last_action?.step;
      const lastStep = lastAction === undefined ? undefined : actual?.steps[lastAction - 1];
      const lastActionPassed = lastAction === undefined || lastStep?.index === lastAction - 1
        && lastStep.device_session === true && lastStep.outcome.status === 'passed';
      const captures = caseRef && actual ? nativeStepCaptureFiles(projectRoot, check, caseRef.path, actual, observations, lastAction) : [];
      const files = [...check.affected_files ?? [], ...captures];
      const timing = caseRef && actual ? { steps: actual.steps,
        lastAction: lastAction !== undefined && lastStep?.index === lastAction - 1 ? lastAction : undefined } : undefined;
      return files.map(file => [file, { caseId, status: check.status, ...(actual && file === caseFile ? { original: true as const } : {}),
        timing, screen: facts?.before?.includes(file) ? 'before'
        : actual && facts?.after?.includes(file) ? lastActionPassed ? 'after' : 'failed_action' : undefined }] as const);
    }));
  } catch { return new Map(); }
}

export function observedWorkUnitDeviceCases(projectRoot: string, tool: WorkUnitToolObservation): Set<string> {
  return new Set([...deviceCaseFiles(projectRoot, tool).values()].flatMap(file =>
    file.original && file.caseId && (file.status === 'PASS' || file.status === 'FAIL') ? [file.caseId] : []));
}

function deviceScreenshots(tool: WorkUnitToolObservation, files: ReadonlyMap<string, DeviceCaseFile>): Map<string, DeviceScreenshot> {
  return new Map((tool.observations ?? []).flatMap(ref => {
    const caseId = files.get(ref.path)?.caseId;
    return caseId && /\.png$/iu.test(ref.path) ? [[ref.path, { ...ref, caseId }] as const] : [];
  }));
}

/** A screenshot belongs to the case that actually emitted it in this device tool return. */
export function workUnitDeviceScreenshots(projectRoot: string, tool: WorkUnitToolObservation, omitBeforeAction = false): Map<string, DeviceScreenshot> {
  const files = deviceCaseFiles(projectRoot, tool);
  if (omitBeforeAction) for (const [file, info] of files) if (info.screen === 'before') files.delete(file);
  return deviceScreenshots(tool, files);
}

/** Read only the originals of the case conclusions the provider could actually establish. */
function deviceCaseOriginals(observed: ReadonlySet<string>, files: ReadonlyMap<string, DeviceCaseFile>, includeFailure: boolean): Set<string> {
  return new Set([...observed].filter(file => {
    const status = files.get(file)?.status;
    return status === 'PASS' || includeFailure && status === 'FAIL';
  }));
}

function sameCaseScreenLocators(projectRoot: string, item: DeviceEvidenceTiming, counterexample: boolean, bound?: {
  cases: ReadonlyMap<string, DeviceCaseFile>; originals: ReadonlySet<string>; screenshots: ReadonlyMap<string, DeviceScreenshot>;
}): string[] {
  if (!bound || item.step && (item.step.device_session !== true
    || item.step.outcome.status !== 'passed' && !(counterexample && item.step.outcome.status === 'failed'))) return [];
  return [...bound.cases].flatMap(([file, device]) => {
    const screen = { ref: file, device, index: item.index };
    if (!device.screen || device.screen === 'failed_action' && !counterexample || !bound.originals.has(file)
      || !(item.step ? screenCoversStep(screen, item, counterexample) : device.screen === 'after' && sameDeviceCase(screen, item))) return [];
    let ref = file;
    if (/\.txt$/iu.test(file)) {
      try {
        const lines = fs.readFileSync(path.resolve(projectRoot, file), 'utf8').trimEnd().split(/\r?\n/u);
        const first = lines.findIndex(line => !!line.trim()) + 1;
        if (!first) return [];
        ref += `#L${first}${lines.length > first ? `-L${lines.length}` : ''}`;
      } catch { return []; }
    } else if (!/\.png$/iu.test(file)) return [];
    return observationAt(projectRoot, ref, bound.originals, true, bound.screenshots) ? [ref] : [];
  });
}

export interface WorkUnitAuthorityObservation {
  operation: 'ut' | 'testing';
  inputPath: string;
  caseId: string;
}

function nativeVerificationPassed(item: CaseResultV1, schema: ReturnType<typeof loadHylyreOutputSchema>): boolean {
  if (!schema.ok || validateLiteSchema(item, { $ref: '#/$defs/caseResultV1', $defs: schema.schema.$defs }).length) return false;
  const reduced = reduceCase(item);
  return reduced.execution === 'completed' && reduced.verification === 'passed' && reduced.evidence === 'complete'
    && item.execution === reduced.execution && item.verification === reduced.verification && item.evidence === reduced.evidence;
}

/** Projects the authority input and case that the actual provider executed and the verifier cited. */
export function readWorkUnitAuthorityObservations(projectRoot: string, feature: string, runId: string,
  results: readonly WorkUnitEvidenceResult[]): WorkUnitAuthorityObservation[] {
  const run = loadGoalRunManifestFromRun(projectRoot, runId, { feature });
  const events = eventsForRun(path.resolve(projectRoot, run.report_dir));
  const toolFacts = readActualTools(projectRoot, events);
  const references = [...new Set(results.filter(item => item.status === 'satisfied').flatMap(item => item.evidence))];
  const frameworkRoot = resolveProbeFrameworkRoot(projectRoot);
  let nativeSchema: ReturnType<typeof loadHylyreOutputSchema> | undefined;
  return [...toolFacts].flatMap(([id, { tool }]) => {
    if (!tool.successful || tool.operation === 'compile' || !tool.binding) return [];
    const subject = events.find(event => event.type === 'harness_start' && event.invoke_id === id)?.work_unit_subject;
    const reportFile = path.join(workUnitToolDir(projectRoot, feature, runId, tool.operation, id), 'script-report.json');
    const reportPath = path.relative(projectRoot, reportFile).replace(/\\/g, '/');
    if (!subject || !tool.evidence.some(item => item.path === reportPath)) return [];
    const { checks } = JSON.parse(fs.readFileSync(reportFile, 'utf8')) as { checks?: CheckResult[] };
    const originals = readableToolObservations(projectRoot, tool);
    const screenshots = workUnitDeviceScreenshots(projectRoot, tool);
    const parsedOriginals = new Map<string, unknown>();
    const cited = references.flatMap(ref => observationAt(projectRoot, ref, originals, true, screenshots, parsedOriginals) ?? []);
    const citingFiles = new Set(cited.map(item => item.ref.split('#')[0]));
    const nativeByFile = new Map<string, Set<string>>();
    if (tool.operation === 'testing') {
      const checkedCases = new WeakMap<CaseResultV1, boolean>();
      for (const item of cited) {
        const file = item.ref.split('#')[0];
        const native = item.nativeCase;
        if (!native) continue;
        let passed = checkedCases.get(native);
        if (passed === undefined) {
          passed = nativeVerificationPassed(native, nativeSchema ??= loadHylyreOutputSchema(frameworkRoot));
          checkedCases.set(native, passed);
        }
        if (!passed) continue;
        const caseIds = nativeByFile.get(file) ?? new Set<string>();
        caseIds.add(native.id);
        nativeByFile.set(file, caseIds);
      }
    }
    return (checks ?? []).flatMap((check): WorkUnitAuthorityObservation[] => {
      if (check.status !== 'PASS') return [];
      if (tool.operation === 'testing' && check.id === 'request_device_native') {
        const record = check.structured as { request_device_case?: { tc_id?: string }; request_device_case_source?: { test_plan?: string; original?: string } } | undefined;
        const source = record?.request_device_case_source;
        const caseId = record?.request_device_case?.tc_id;
        if (typeof source?.test_plan !== 'string' || typeof caseId !== 'string' || typeof source.original !== 'string'
          || !originals.has(source.original) || !check.affected_files?.includes(source.original)) return [];
        const plan = subject.selection?.device_plan?.length ? path.posix.join(path.posix.dirname(reportPath), 'independent-test-plan.md') : subject.selection?.test_plan;
        if (!plan || path.resolve(projectRoot, plan) !== path.resolve(projectRoot, source.test_plan)) return [];
        const input = subject.inputs?.find(item => item.path === source.test_plan);
        if (!input || !tool.evidence.some(ref => ref.path === input.path && ref.sha256 === input.sha256)) return [];
        return nativeByFile.get(source.original)?.has(caseId) ? [{ operation: 'testing', inputPath: source.test_plan, caseId }] : [];
      }
      if (tool.operation !== 'ut' || check.id !== 'request_ut_native') return [];
      const targets = tool.binding?.targets ?? [];
      const sources = (check.structured as { request_ut_sources?: Array<{ file: string; cases: string[] }> })?.request_ut_sources;
      if (!Array.isArray(sources) || !check.affected_files?.some(file => citingFiles.has(file))) return [];
      return sources.flatMap(source => subject.tests?.includes(source.file) && targets.includes(source.file) && Array.isArray(source.cases)
        ? source.cases.map(caseId => ({ operation: 'ut', inputPath: source.file, caseId })) : []);
    });
  });
}

interface IndependentResult {
  expectation?: number;
  status?: WorkUnitEvidenceResult['status'];
  actual?: string;
  evidence?: string[];
  new_fact?: string;
  author_action?: boolean;
  failed_assumptions?: string[];
  source_requirements?: string[];
}

function counterexampleBasisWithdrawn(row: IndependentResult, previous: WorkUnitExpectation, current: WorkUnitExpectation,
  replacedImageReading?: string): boolean {
  const sourceFailures = row.source_requirements ?? [];
  const assumptionFailures = row.failed_assumptions ?? [];
  return Array.isArray(sourceFailures) && Array.isArray(assumptionFailures)
    && sourceFailures.length + assumptionFailures.length > 0
    && sourceFailures.every(item => item === replacedImageReading && !current.source_requirements?.includes(item))
    && assumptionFailures.every(item => previous.model_assumptions?.includes(item) && !current.model_assumptions?.includes(item));
}

interface IndependentMaterial {
  candidate_sha256?: string;
  required_operations?: WorkUnitToolObservation['operation'][];
  available_operations?: readonly WorkUnitToolObservation['operation'][];
  expectations?: WorkUnitExpectation[];
  expectation_numbers?: number[];
  owner_verification?: OwnerVerification;
  challenges?: ExpectationChallenge[];
  selection?: true;
  user_sources?: string[];
  review_files?: Array<{ path: string; how: string }>;
  author_unavailable?: Array<{ expectation: number; attempted: string; reason: string }>;
  tools?: WorkUnitToolObservation[];
  open_defects?: QualityDefect[];
  /** Indices of open_defects the author disputed with facts before this check. */
  disputed?: number[];
  extension_verifier_knowledge?: ExtensionVerifierKnowledge;
}

/** Scope is actual original work and checks, never the set of merely available tools. */
export function workUnitKnowledgeBasePhases(phases: readonly string[], verifyOnly: boolean, combination: boolean): string[] {
  return [...new Set([...(!verifyOnly && !combination ? ['coding', 'review'] : []), ...phases.filter(phase => phase === 'review')])].sort();
}

export function workUnitKnowledgePhases(base: readonly string[], material: Pick<IndependentMaterial, 'required_operations' | 'available_operations' | 'tools'>): string[] {
  return [...new Set([...base, ...material.required_operations ?? [], ...material.tools?.filter(tool => tool.executed
    || material.required_operations?.includes(tool.operation) || material.available_operations?.includes(tool.operation)).map(tool => tool.operation) ?? []])].sort();
}

/** One synchronous read may examine many signed returns from the same actual scope. */
export function workUnitKnowledgeRead(projectRoot: string, frameworkRoot: string) {
  const projections = new Map<string, ExtensionVerifierKnowledge>();
  const current = (phases: readonly string[]) => {
    const key = stableStringify([...new Set(phases)].sort());
    if (!projections.has(key)) projections.set(key, readExtensionVerifierKnowledge(projectRoot, frameworkRoot, phases));
    return projections.get(key)!;
  };
  return { current, matches(segments: readonly unknown[], fallbackPhases: readonly string[], requiredPhases?: readonly string[]): boolean {
    try {
      const issued = readSignedExtensionVerifierKnowledge(segments);
      return sameExtensionVerifierKnowledge(issued, current(requiredPhases ?? issued?.phases ?? fallbackPhases));
    } catch { return false; }
  } };
}

function parseIndependentResults(text: string): IndependentResult[] {
  const rows = readReplyObject(text).value?.results;
  return Array.isArray(rows) ? rows.filter(item => item && typeof item === 'object') : [];
}

interface KnowledgeReference {
  evidence?: string;
  note: string;
  unread?: true;
}

/** Read only actual signed knowledge. Its locator is an auxiliary basis, never a product observation. */
function readWorkUnitKnowledgeReferences(projectRoot: string, issued: ExtensionVerifierKnowledge | undefined,
  current: boolean, output: string): { current: boolean; references: ReadonlyMap<string, KnowledgeReference> } {
  const references = new Map<string, KnowledgeReference>();
  if (!issued) return { current, references };
  const rules = new Map(issued.bindings.flatMap(binding => binding.selected && binding.enabled && binding.path && binding.resource_sha256
    ? [[binding.path, binding.resource_sha256] as const] : []));
  const navigation = new Set([issued.host_manifest, ...issued.bindings.map(binding => binding.plugin_manifest)].filter(Boolean));
  if (!rules.size && !navigation.size) return { current, references };
  const originals = new Map<string, string | undefined>();
  const ruleReferences = new Map<string, string>();
  for (const row of parseIndependentResults(output)) for (const reference of Array.isArray(row.evidence) ? row.evidence : []) {
    if (typeof reference !== 'string') continue;
    const file = reference.split('#', 1)[0].replace(/\\/g, '/');
    if (rules.has(file)) ruleReferences.set(reference, file);
    else if (navigation.has(file)) references.set(reference, { note: `扩展清单定位 ${reference} 仅供查找已签选择及来源，未签其原文摘要。` });
  }
  if (current) for (const file of new Set(ruleReferences.values())) {
    try {
      const bytes = fs.readFileSync(ordinaryFile(projectRoot, file));
      if (createHash('sha256').update(bytes).digest('hex') === rules.get(file)) originals.set(file, bytes.toString('utf8'));
      else current = false;
    } catch { current = false; }
  }
  for (const [reference, file] of ruleReferences) {
    const content = originals.get(file);
    const found = current && content !== undefined
      ? observationAt(projectRoot, reference, new Set([file]), false, undefined, undefined, content) : undefined;
    references.set(reference, found
      ? { evidence: found.ref, note: `已读回本次签发的工程知识依据（辅助）：${found.ref}。` }
      : { unread: true, note: `工程知识依据 ${reference} 未能核实：${current ? '定位与签发原件不匹配，请使用实际行号、逐字引用或 JSON Pointer。'
        : '签发知识的当前选择、版本、路径或原件摘要已变化，或原件不可读取，须按当前依据重核。'}` });
  }
  return { current, references };
}

export function selectedWorkUnitToolRows(value: unknown): Array<Record<string, unknown> & Pick<WorkUnitToolOperation, 'operation'>> {
  const rows = Array.isArray(value) ? value : [value];
  return rows.filter((row): row is Record<string, unknown> & Pick<WorkUnitToolOperation, 'operation'> =>
    row && typeof row === 'object' && !Array.isArray(row) && (row.operation === 'compile' || row.operation === 'ut' || row.operation === 'testing'));
}

interface WorkUnitJudgment {
  id: string;
  index: number;
  original: HandoffReference;
  output: string;
  material: IndependentMaterial;
  session: string;
  adapter: string;
  rebuiltFrom?: string;
  knowledgeCurrent: boolean;
  knowledgeReferences: ReadonlyMap<string, KnowledgeReference>;
}

function readWorkUnitJudgments(projectRoot: string, manifest: GoalRunManifest, events: readonly WorkUnitRunEvent[], runDir: string,
  verifierBasePhases: readonly string[]): WorkUnitJudgment[] {
  const knowledge = workUnitKnowledgeRead(projectRoot, resolveProbeFrameworkRoot(projectRoot));
  const authorSessions = new Set(events.filter(event => event.phase === 'work-unit-author').map(event => event.provider_session_id).filter(Boolean));
  const completedVerifiers = new Map<string, WorkUnitRunEvent>();
  const handled = new Set<string>();
  const judgments: WorkUnitJudgment[] = [];
  for (const [index, event] of events.entries()) {
    const id = event.invoke_id;
    if (!id) continue;
    if (event.type === 'agent_invoke_end' && event.phase === 'work-unit-verifier') completedVerifiers.set(id, event);
    if (event.type !== 'work_unit_evidence' || !event.candidate_sha256 || handled.has(id)
      || !event.original || !fileMatches(runDir, event.original)) continue;
    const end = completedVerifiers.get(id);
    const settled = events.find(item => item.type === 'agent_process_settled' && item.invoke_id === id);
    const verifierSession = end?.provider_session_id ?? settled?.provider_session_id;
    if (!end || !verifierSession || authorSessions.has(verifierSession)) continue;
    try {
      const issued = readExecutionRequestOriginal(runDir, id, [...events]);
      const saved = issued?.request.context.workInput?.material.segments.at(-1) as IndependentMaterial | undefined;
      if (!issued || issued.request.context.phase !== 'work-unit-verifier' || issued.request.write_boundary?.executionRole !== 'verifier'
        || issued.request.context.feature !== manifest.feature || issued.request.context.runId !== manifest.run_id
        || saved?.candidate_sha256 !== event.candidate_sha256 || !Array.isArray(saved.expectations)
        || !Array.isArray(saved.tools) || !Array.isArray(saved.required_operations)
        || issued.request.context.provider_session_id && authorSessions.has(issued.request.context.provider_session_id)
        || !handbackInvocationCompleted(runDir, issued, end, events)
        || !verifiedReadonlyReturn(runDir, issued, end, events)) continue;
      const output = fs.readFileSync(path.resolve(runDir, event.original.path), 'utf8');
      const issuedDirectory = path.resolve(runDir, path.dirname(issued.reference.path));
      if (path.resolve(runDir, event.original.path) !== path.join(issuedDirectory, 'construction-output.txt')) continue;
      const received = acceptedSessionReport(runDir, issued, events)?.report.details;
      const archive = path.join(issuedDirectory, 'design-result.json');
      const archived = received === undefined && fs.existsSync(archive) ? (JSON.parse(fs.readFileSync(archive, 'utf8')) as {
        outcome?: { ok?: boolean; invokeId?: string; output?: string };
      }).outcome : undefined;
      const terminal = received ?? (archived?.ok && archived.invokeId === id ? archived.output : undefined)
        ?? readInvokeFinalText('', path.join(issuedDirectory, 'agent-output.log'), issued.request.context.adapter);
      if (output !== terminal) continue;
      const context = issued.request.context;
      const startIndex = events.findIndex(item => item.type === 'agent_invoke_start' && item.invoke_id === id);
      const previous = startIndex > 0 ? events.slice(0, startIndex).reverse().find(item => item.type === 'agent_invoke_end'
        && item.phase === 'work-unit-verifier') : undefined;
      const failedResume = !context.provider_session_id && previous?.invoke_id && previous.status !== 'passed'
        && 'nativeSessionRebuildReason' in previous && previous.nativeSessionRebuildReason
        ? readExecutionRequestOriginal(runDir, previous.invoke_id, events)?.request.context : undefined;
      const rebuiltFrom = failedResume?.provider_session_id && failedResume.adapter === context.adapter && failedResume.adapterModel === context.adapterModel
        && failedResume.runId === context.runId && failedResume.feature === context.feature
        && stableStringify(failedResume.workInput?.material.segments.at(-1)) === stableStringify(saved) ? failedResume.provider_session_id : undefined;
      const segments = issued.request.context.workInput!.material.segments;
      let signedKnowledge: ExtensionVerifierKnowledge | undefined;
      try { signedKnowledge = readSignedExtensionVerifierKnowledge(segments); } catch { /* The existing currentness check rejects malformed material. */ }
      const citedKnowledge = readWorkUnitKnowledgeReferences(projectRoot, signedKnowledge,
        knowledge.matches(segments, workUnitKnowledgePhases(verifierBasePhases, saved)), output);
      judgments.push({ id, index, original: event.original, output, material: saved, session: verifierSession, adapter: context.adapter,
        rebuiltFrom, knowledgeCurrent: citedKnowledge.current, knowledgeReferences: citedKnowledge.references });
      handled.add(id);
    } catch { continue; }
  }
  return judgments;
}

function resolveWorkUnitCriteria(expectations: WorkUnitExpectation[], numbers: number[], sources: RequestSource[], judgments: WorkUnitJudgment[],
  applied: Set<string>, designCorrections: readonly ExpectationCorrection[], verifierSession?: string, pendingUserSources: readonly string[] = [],
  continuationImpacts: readonly ContinuationImpact[] = [], conditionProblems?: ReadonlyMap<number, string>,
  designCorrectionProblems: NonNullable<IndependentDesignComparison['imageCorrectionProblems']> = []) {
  const { readExpectationCorrections, applyExpectationCorrections, changedCorrectionBasis, remainingExpectationConditionProblems } =
    require('./independent-request-observations') as typeof import('./independent-request-observations');
  const correctedAt = new Map<number, number>();
  const pendingDesignCorrections = new Map(designCorrectionProblems.filter(item => numbers.includes(item.expectation))
    .map(item => [item.expectation, item]));
  const accepted = designCorrections.filter(item => numbers.includes(item.expectation));
  const returns = judgments.map(judgment => {
    const { material, output, index, session, adapter, rebuiltFrom } = judgment;
    const supplied = material.expectation_numbers ?? numbers;
    const prior = [...expectations];
    const reply = readReplyObject(output).value;
    const positions = supplied.map(number => numbers.indexOf(number));
    const validScope = supplied.length === material.expectations!.length
      && supplied.length === new Set(supplied).size && positions.every(index => index >= 0);
    const matching = validScope ? supplied.filter((_number, at) =>
      stableStringify(material.expectations![at]) === stableStringify(prior[positions[at]])) : [];
    const sameBasis = validScope && matching.length === supplied.length;
    const visible = sourcesForIssuedUserBindings(sources, material.user_sources);
    const { changes: proposed, problems: rejectedCorrections, repeated, rows: correctionRows } =
      readExpectationCorrections(reply?.corrections, visible, numbers, prior, accepted);
    const canCorrect = !verifierSession || !supportsProviderSessionResume(adapter) || session === verifierSession
      || rebuiltFrom === verifierSession;
    const applicable = proposed.filter(item => {
      const number = item.expectation;
      if (!supplied.includes(number)) rejectedCorrections.set(number, '该编号不在本次签发的核验范围内。');
      else if (!matching.includes(number)) rejectedCorrections.set(number, '该编号的签发判据与现行口径不一致，请按现行判据核对。');
      else if (!canCorrect) rejectedCorrections.set(number, '未能核对本次独立会话与原判据会话的接续。');
      return !rejectedCorrections.has(number);
    });
    const revised = applyExpectationCorrections(expectations, numbers, applicable, applied, rejectedCorrections);
    if ((sameBasis || revised.length) && canCorrect && verifierSession && rebuiltFrom === verifierSession) verifierSession = session;
    for (const number of revised) {
      correctedAt.set(number, index);
      const correction = applicable.find(item => item.expectation === number)!;
      accepted.push(correction);
      if (!correction.fromContinuation && correction.misread_condition
        && pendingDesignCorrections.get(number)?.source_ref === correction.source_ref) pendingDesignCorrections.delete(number);
    }
    const rejectedBases = new Map<number, string[]>();
    for (const row of correctionRows) {
      const number = row.expectation;
      if (typeof number !== 'number' || revised.includes(number)) continue;
      if (!supplied.includes(number) || !numbers.includes(number)) {
        rejectedCorrections.set(number, '该编号不在本次签发的核验范围内。');
        continue;
      }
      if (repeated.has(number) || !rejectedCorrections.has(number)) continue;
      const issued = material.expectations![supplied.indexOf(number)];
      const change = issued && changedCorrectionBasis(issued, row, visible);
      if (change) rejectedBases.set(number, [...rejectedBases.get(number) ?? [], ...change.omitted]);
    }
    const selectedOperations = selectedWorkUnitToolRows(reply?.tools).map(tool => tool.operation);
    const awaitingFinal = material.selection === true && (revised.length > 0 || selectedOperations.length > 0
      || !material.tools?.length && !!material.required_operations?.length && !parseIndependentResults(output).length);
    // Rows retain the exact criteria that were issued, except for a grounded correction on this same return.
    return { ...judgment, revised, rejectedCorrections, rejectedBases, sameBasis, awaitingFinal, selectedOperations, numbers: supplied, expectations: material.expectations!.map((item, at) =>
      revised.includes(supplied[at]) ? expectations[positions[at]] : item) };
  });
  const corrections = [...new Map(accepted.map(item => [item.expectation, item])).values()];
  return { expectations, numbers, sources, verifierSession, correctedAt, corrections, judgments: returns, pendingUserSources,
    conditionProblems: remainingExpectationConditionProblems(conditionProblems, accepted), designCorrectionProblems: [...pendingDesignCorrections.values()],
    continuationImpacts: continuationImpacts.filter(impact => !pendingUserSources.includes(impact.source_ref)
      && !accepted.some(item => item.fromContinuation && item.source_ref === impact.source_ref
        && !impact.affected_expectations.includes(item.expectation))) };
}

function readActualResults(projectRoot: string, feature: string, runId: string, events: readonly WorkUnitRunEvent[], criteria: ReturnType<typeof resolveWorkUnitCriteria>,
  currentCandidate: ReturnType<typeof readCandidate>, collectReadbackFacts?: CollectReadbackFacts): { results: WorkUnitEvidenceResult[]; missingOperations: string[]; verificationComplete: boolean;
    missingWholeVerification: boolean; knowledgeRecheckNeeded: boolean; knowledgeRecheckNumbers: number[]; pendingUserSources: string[];
    qualityDefects: QualityDefect[]; qualitySuggestions: string[];
    pendingChallenges: ExpectationChallenge[]; ownerInvestigating: boolean; judgmentIssues: NonNullable<WorkUnitCompletion['judgmentIssues']>;
    satisfiedWithoutPostActionScreen: NonNullable<WorkUnitCompletion['satisfiedWithoutPostActionScreen']>;
    previousCandidateEvidenceGaps: WorkUnitEvidenceResult[]; evidenceCounts: NonNullable<WorkUnitCompletion['evidenceCounts']> } {
  const openDefects = new Map<string, QualityDefect>();
  const closedOn = new Map<string, string | undefined>();
  const suggestions = new Set<string>();
  const { sha256: candidate, files } = currentCandidate;
  const results = new Map<number, { result: WorkUnitEvidenceResult; observations: ReadonlyMap<string, EvidenceObservation>; observedAt: number;
    judgedAt: number; superseded?: boolean; failedSource?: boolean; candidate?: string; provisionalSelection?: number; postActionScreen?: boolean;
    authorOriginal?: boolean; withdrawnSatisfaction?: true; verifier?: string; sourceHistory?: ReadonlyMap<string, EvidenceObservation>; knowledgeCurrent: boolean }>();
  const previousCandidate = criteria.judgments.filter(judgment => !judgment.awaitingFinal
    && judgment.material.candidate_sha256 !== candidate).at(-1)?.material.candidate_sha256;
  const previousGaps = new Map<number, WorkUnitEvidenceResult>();
  const { numbers, expectations, correctedAt } = criteria;
  const sourceFile = (reference: string) => path.posix.normalize(reference.split('#', 1)[0].replace(/\\/g, '/'));
  const sourceFiles = new Set([...criteria.sources, ...expectations].map(item => sourceFile(item.source_ref)));
  const corrections = new Map(criteria.corrections.map(item => [item.expectation, item]));
  const matches = sameCandidate(projectRoot, feature, runId, candidate);
  const liveTools = readActualTools(projectRoot, events);
  const actualTools = new Map([...liveTools].filter(([, fact]) => matches(fact.candidate, fact.startedAt)));
  // The existing reuse path can credit older judgment material whose execution inputs still match.
  const currentVerificationIds = new Set(currentWorkUnitVerificationTools(projectRoot, events,
    [...liveTools.values()].map(fact => fact.tool)).map(tool => tool.invoke_id));
  const caseFiles = new Map<number, Map<string, DeviceCaseFile>>();
  const readableByTool = new Map<number, Set<string>>();
  // A new formal read verifies each tool's registered originals again.
  const originalsOf = (fact: ToolFact): Set<string> => {
    const known = readableByTool.get(fact.index);
    if (known) return known;
    const originals = readableToolObservations(projectRoot, fact.tool);
    readableByTool.set(fact.index, originals);
    return originals;
  };
  const successfulOperations = new Set<WorkUnitToolObservation['operation']>();
  const observedOperations = new Set<WorkUnitToolObservation['operation']>();
  const currentJudgments = criteria.judgments.filter(judgment => judgment.knowledgeCurrent && matches(judgment.material.candidate_sha256, judgment.index));
  const wholeScope = (supplied: readonly number[]) => supplied.length === numbers.length && numbers.every(number => supplied.includes(number));
  const hasPartialRequest = currentJudgments.some(judgment => judgment.material.owner_verification && !wholeScope(judgment.numbers));
  let wholeJudgment = false;
  const userBasis = applicableContinuationSources(criteria.sources, criteria.continuationImpacts, numbers);
  const acceptedUserBindings = continuationSourceBindings(userBasis);
  const needsNewJudgment = numbers.filter(number => applicableContinuationSources(userBasis, criteria.continuationImpacts, [number]).length);
  const scopedImpactSources = userBasis.filter(source => criteria.continuationImpacts.some(impact => impact.source_ref === source.source_ref));
  const affectedBindings = new Map(numbers.map(number => [number,
    continuationSourceBindings(applicableContinuationSources(scopedImpactSources, criteria.continuationImpacts, [number]))]));
  let currentUserBasis = !acceptedUserBindings.length;
  const selectedNumbers = new Set(currentJudgments.filter(judgment => judgment.awaitingFinal).flatMap(judgment => judgment.numbers));
  const requiredOperations = (currentJudgments.at(-1) ?? criteria.judgments.at(-1))?.material.required_operations ?? [];
  const screenRulesApply = (material?: IndependentMaterial) => material?.available_operations?.includes('testing')
    || material?.required_operations?.includes('testing');
  const deviceEvidence = !!screenRulesApply((currentJudgments.at(-1) ?? criteria.judgments.at(-1))?.material);
  const priorTools = readActualTools(projectRoot, events, true);
  const expired = new Set<string>();
  const originalsByPath = new Map<string, ToolFact>();
  const utReferences = new Map<string, { fact: ToolFact; observation?: HandoffReference }>();
  const utCollections = new Map<string, string[]>();
  const utTestIssuedAt = new Map<string, number>();
  for (const [index, event] of events.entries()) {
    if (event.type !== 'harness_start' || event.phase !== 'ut' || event.work_unit_evidence_tool !== 'ut') continue;
    for (const target of event.work_unit_subject?.tests ?? []) {
      const file = target.replace(/\\/g, '/');
      if (!utTestIssuedAt.has(file)) utTestIssuedAt.set(file, index);
    }
  }
  for (const fact of priorTools.values()) {
    if (fact.tool.operation === 'ut') for (const ref of fact.tool.evidence) {
      if (/(?:^|\/)(?:script-report|summary)\.json$/u.test(ref.path)) utReferences.set(ref.path, { fact });
    }
    for (const ref of fact.tool.observations ?? []) {
      originalsByPath.set(ref.path, fact);
      if (fact.tool.operation === 'ut') utReferences.set(ref.path, { fact, observation: ref });
    }
  }
  const selections = new Map<number, { index: number; finalized: boolean; operations: WorkUnitToolOperation['operation'][] }>();
  const answeredChallenges = new Set<string>();
  const verifierContinuity = new Map<string, string>();
  const judgmentIssues: NonNullable<WorkUnitCompletion['judgmentIssues']> = {};
  const pendingKnowledge = new Set<number>();
  const answeredKnowledge = new Set<number>();
  let pendingReviewKnowledge = false;
  for (const { id, index, original, material, output, adapter, session, rebuiltFrom, rejectedCorrections, rejectedBases, sameBasis, awaitingFinal, selectedOperations, numbers: supplied, expectations: issued, knowledgeCurrent, knowledgeReferences } of criteria.judgments) {
    const sessionKey = stableStringify([adapter, session]);
    const previousSession = rebuiltFrom ? stableStringify([adapter, rebuiltFrom]) : sessionKey;
    const verifier = verifierContinuity.get(previousSession) ?? previousSession;
    verifierContinuity.set(sessionKey, verifier);
    const judgingCurrentCandidate = matches(material.candidate_sha256, index);
    const finalCurrent = judgingCurrentCandidate && !awaitingFinal && sameBasis && knowledgeCurrent;
    const wholeCurrent = finalCurrent && wholeScope(supplied);
    if (judgingCurrentCandidate && !knowledgeCurrent) for (const number of supplied) if (numbers.includes(number)) {
      pendingKnowledge.add(number);
      answeredKnowledge.delete(number);
    }
    const reject = (detail: string) => {
      if (!judgingCurrentCandidate) return;
      const issues = judgmentIssues[id] ??= [];
      if (!issues.includes(detail)) issues.push(detail);
    };
    const answerChallenges = (number: number) => {
      if (!finalCurrent) return;
      pendingKnowledge.delete(number);
      answeredKnowledge.add(number);
      for (const challenge of material.owner_verification?.challenges ?? material.challenges ?? []) {
        if (challenge.expectation === number) answeredChallenges.add(stableStringify(challenge));
      }
    };
    const trackingPreviousGaps = !judgingCurrentCandidate && !awaitingFinal && material.candidate_sha256 === previousCandidate;
    if (judgingCurrentCandidate && knowledgeCurrent && material.selection) {
      for (const number of supplied) {
        const prior = selections.get(number);
        if (awaitingFinal) selections.set(number, {
          index: prior && !prior.finalized ? prior.index : index, finalized: false, operations: selectedOperations,
        });
        else if (prior) prior.operations = [];
      }
    }
    const response = parseIndependentResults(output);
    const quality = parseQualityReview(output);
    if (quality && (!material.owner_verification || wholeScope(supplied))) {
      if (judgingCurrentCandidate && !knowledgeCurrent) pendingReviewKnowledge = true;
      if (wholeCurrent && (quality.coverage.read.length || material.review_files?.length === 0)) {
        wholeJudgment = true;
        pendingReviewKnowledge = false;
      }
      // Only the verifier closes a defect, re-checked against its original close condition on a later candidate.
      // Each offered claim stays open until the verifier closes its index; new claims always join (plan 0dad87e7 实施记录).
      const offered = Array.isArray(material.open_defects) ? material.open_defects : [];
      const disputed = new Set(Array.isArray(material.disputed) ? material.disputed : []);
      const account = accountOffered(offered, quality);
      for (const index of account.closed) {
        if (!knowledgeCurrent) continue;
        closedOn.set(qualityKey(offered[index]), material.candidate_sha256);
        openDefects.delete(qualityKey(offered[index]));
      }
      // A dispute the verifier keeps open without new facts is held: open and reported, not sent back to the author.
      for (const [index, offeredClaim] of offered.entries()) {
        const facts = account.open.get(index);
        const known = openDefects.get(qualityKey(offeredClaim));
        if (!known || account.closed.includes(index) || !facts && !disputed.has(index)) continue;
        const { held: _held, reply: _reply, ...claim } = known;
        openDefects.set(qualityKey(claim), facts ? { ...claim, reply: facts } : { ...claim, held: true });
      }
      // The identical claim raised again on the candidate it was closed on stays closed; a different candidate can bring it back.
      for (const defect of account.added) if (!openDefects.has(qualityKey(defect))
        && closedOn.get(qualityKey(defect)) !== material.candidate_sha256) openDefects.set(qualityKey(defect), defect);
      for (const suggestion of quality.suggestions) suggestions.add(suggestion);
    }
    const matchingTools = (source: ReadonlyMap<string, ToolFact>) => material.tools!.flatMap(item => {
      const fact = source.get(item.invoke_id);
      if (!fact || fact.index >= index || !judgingCurrentCandidate && fact.candidate !== material.candidate_sha256) return [];
      if (stableStringify(item) !== stableStringify(fact.tool)) return [];
      return [fact];
    });
    const tools = matchingTools(judgingCurrentCandidate ? actualTools : liveTools);
    const historicalTools = !judgingCurrentCandidate && (deviceEvidence || trackingPreviousGaps) ? matchingTools(priorTools) : tools;
    if (judgingCurrentCandidate || !deviceEvidence && !selectedNumbers.size) for (const { tool } of tools) {
      // Whole-operation credit follows current execution. Original case references remain available below.
      if (!currentVerificationIds.has(tool.invoke_id)) continue;
      if (tool.successful) successfulOperations.add(tool.operation);
      if (tool.successful || tool.conclusive_failure && !workUnitUtErrorsWithoutAssertionFailure(projectRoot, tool)) observedOperations.add(tool.operation);
    }
    const occurrences = new Map<number, number>();
    for (const row of response) if (typeof row.expectation === 'number') occurrences.set(row.expectation, (occurrences.get(row.expectation) ?? 0) + 1);
    const coversUserBasis = !currentUserBasis && wholeCurrent && acceptedUserBindings.every(binding => material.user_sources?.includes(binding));
    const answeredOnUserBasis = new Set<number>();
    for (const [number, problem] of rejectedCorrections) reject(`独立预期 ${number} 的订正未采信。${problem}`);
    if (finalCurrent) {
      const unanswered = supplied.filter((number, at) => !occurrences.has(material.expectation_numbers ? number : at));
      if (unanswered.length) reject(`本次独立判词漏答的原承诺编号：${unanswered.join('、')}。`);
    }
    for (const row of response) {
      if (typeof row.expectation !== 'number' || occurrences.get(row.expectation) !== 1
        || typeof row.actual !== 'string' || !row.actual.trim() || !Array.isArray(row.evidence)
        || (row.status !== 'satisfied' && row.status !== 'counterexample' && row.status !== 'missing_evidence')) {
        reject(`独立预期 ${JSON.stringify(row.expectation)} 的判词格式不完整、编号重复或状态无效。`);
        continue;
      }
      // Older results use their original local positions. New requests carry the request-wide number explicitly.
      const number = material.expectation_numbers ? row.expectation : supplied[row.expectation];
      const at = supplied.indexOf(number);
      const expectation = issued[at];
      const current = expectations[numbers.indexOf(number)];
      if (!expectation || !current) {
        reject(`独立预期 ${row.expectation} 不在本次独立核验的签发范围内。`);
        continue;
      }
      if (affectedBindings.get(number)?.some(binding => !material.user_sources?.includes(binding))) continue;
      const superseded = index < (correctedAt.get(number) ?? -1);
      const imageSource = /\.(?:png|jpe?g|gif|webp|bmp|svg)$/iu.test(expectation.source_ref.split('#', 1)[0]);
      const correction = corrections.get(number);
      const replacement = superseded && correction ? imageRequirementReplacement(expectation, correction) : undefined;
      const oldImageReading = replacement && typeof replacement !== 'string' && current.source_requirements?.includes(replacement.revised)
        && !current.source_requirements.includes(replacement.original) ? correction?.misread_condition : undefined;
      if (superseded) {
        if (!sameBasis || row.status !== 'counterexample' || material.candidate_sha256 !== candidate) continue;
        if (correction?.fromContinuation) continue;
        if (counterexampleBasisWithdrawn(row, expectation, current, oldImageReading)) continue;
      } else if (expectationKey(expectation) !== expectationKey(current)) {
        reject(`独立预期 ${number} 的判词依据已被订正，须按现行判据重新核对。`);
        continue;
      }
      const prior = results.get(number);
      const selection = selections.get(number);
      if (judgingCurrentCandidate && knowledgeCurrent && !awaitingFinal && selection
        && (row.status === 'satisfied' || row.status === 'counterexample' || row.status === 'missing_evidence')) selection.finalized = true;
      if (awaitingFinal && row.status === 'satisfied' && prior?.result.status === 'satisfied'
        && prior.candidate === material.candidate_sha256 && prior.provisionalSelection === undefined) continue;
      const needsDeviceFacts = row.status === 'satisfied' && screenRulesApply(material);
      const canUseSource = judgingCurrentCandidate || needsDeviceFacts;
      // Request originals explain the acceptance criteria. Referencing them alongside
      // an observation does not introduce another candidate observation to read back.
      const externalReferences = row.evidence.filter(reference => typeof reference !== 'string' || !sourceFiles.has(sourceFile(reference)));
      const knowledge = externalReferences.flatMap(reference => typeof reference === 'string' ? knowledgeReferences.get(reference) ?? [] : []);
      const knowledgeEvidence = [...new Set(knowledge.flatMap(reference => reference.evidence ?? []))];
      const knowledgeNotes = [...new Set(knowledge.map(reference => reference.note))];
      const unreadKnowledge = [...new Set(knowledge.filter(reference => reference.unread).map(reference => reference.note))];
      const references = externalReferences.filter(reference => typeof reference !== 'string' || !knowledgeReferences.has(reference));
      const confirmed = row.source_requirements;
      const changedBasis = row.status === 'satisfied' ? rejectedBases.get(number) : undefined;
      const unconfirmed = rejectedCorrections.has(number) && row.status === 'satisfied' && Array.isArray(confirmed) && confirmed.length
        ? expectation.source_requirements?.filter(requirement => !confirmed.includes(requirement)) : undefined;
      const omitted = [...new Set([...(changedBasis ?? []), ...(unconfirmed ?? [])])];
      const correctionGap = [changedBasis && '订正未成立，满足所依判据与现行判据不同',
        omitted.length ? `仍缺现行用户条件：${omitted.join('；')}` : undefined].filter(Boolean).join('。');
      const readsMixedUtPass = (tool: WorkUnitToolObservation) => row.status === 'satisfied' && tool.operation === 'ut'
        && tool.executed && !tool.successful && tool.conclusive_failure === true;
      const citesUtResult = references.some(reference => typeof reference === 'string'
        && (utReferences.get(reference.split('#', 1)[0].replace(/\\/g, '/'))?.fact.index ?? Infinity) < index);
      const eligibleForClaim = (tool: WorkUnitToolObservation) => tool.operation !== 'compile'
        && (tool.successful || tool.operation === 'testing' && tool.executed || tool.conclusive_failure && row.status === 'counterexample'
          || readsMixedUtPass(tool));
      const readBack = (toolFacts: readonly ToolFact[]) => {
        const eligibleTools = toolFacts.filter(({ tool }) => eligibleForClaim(tool));
        const toolOriginals = eligibleTools.map(fact => {
          const cases = caseFiles.get(fact.index) ?? deviceCaseFiles(projectRoot, fact.tool);
          caseFiles.set(fact.index, cases);
          const originals = originalsOf(fact);
          return { fact, cases, originals,
            files: fact.tool.operation === 'testing' && !fact.tool.successful && !(fact.tool.conclusive_failure && row.status === 'counterexample')
              ? deviceCaseOriginals(originals, cases, row.status === 'counterexample') : originals,
            screenshots: deviceScreenshots(fact.tool, cases) };
        });
        const excludedCases = new Set<string>();
        const observationsByReference = references.map(reference => {
          if (typeof reference !== 'string') return [];
          const file = reference.split('#', 1)[0].replace(/\\/g, '/');
          const related = toolOriginals.flatMap(({ fact, cases, files, originals, screenshots }) => {
            if (deviceStepInput(file, fact.tool.operation)) return [];
            const device = cases.get(file);
            const step = deviceStepAt(reference, device);
            const readable = device?.screen || step ? originals : files;
            if (device && originals.has(file) && !readable.has(file)) excludedCases.add(reference);
            // A later assertion can fail after the recorded action has already succeeded.
            const found = readsMixedUtPass(fact.tool) ? namedUtPassAt(projectRoot, reference, files)
              : observationAt(projectRoot, reference, readable, true, screenshots);
            return found ? [{ ...found, index: fact.index, operation: fact.tool.operation, device, step, author: fact.author }] : [];
          });
          if (related.length || !canUseSource || originalsByPath.has(file)) return related;
          const source = observationAt(projectRoot, reference, files);
          return source ? [{ ...source, index: -1, operation: undefined, device: undefined, step: undefined, author: false }] : [];
        });
        const observed = observationsByReference.flat();
        const counterexample = row.status === 'counterexample';
        const { usable: postActionScreens, gaps, separateAssertions, assertionAnchors } = actionRelativeScreens(observed, counterexample);
        const ut = observed.some(item => item.operation === 'ut');
        const hasBefore = observed.some(item => item.device?.screen === 'before');
        const frontOnly = !gaps.size && row.status === 'satisfied' && hasBefore && !postActionScreens.length && !ut;
        if (frontOnly) gaps.set('before-screen-without-action', observed.filter(item => item.device?.screen === 'before'));
        const temporalGap = row.status === 'missing_evidence' ? undefined
          : gaps.size ? `${frontOnly ? '' : '所引画面时点不能核对这些步骤。'}${[...gaps].map(([reason, steps]) => {
            const locators = [...new Set(steps.flatMap(item => sameCaseScreenLocators(projectRoot, item, counterexample,
              toolOriginals.find(({ fact }) => fact.index === item.index))))];
            const positions = [...new Set(steps.map(item => item.ref))].join('、');
            const available = reason === 'step-not-executed' || reason === 'step-failed' ? ''
              : locators.length ? `同例已登记可核位置：${locators.join('、')}。`
                : '在本次已签发原件中未找到时点相符的同例截图或可定位文本。';
            return `${timingReasons[reason]}：${positions}。${available}`;
          }).join('')}` : undefined;
        const unreadHints = references.filter((_reference, at) => !observationsByReference[at].length).map(String);
        const onlyUtSource = row.status === 'satisfied' && (citesUtResult || material.required_operations?.includes('ut'))
          && observed.length > 0 && observed.every(item => item.operation === undefined
            && (utTestIssuedAt.get(item.ref.split('#', 1)[0].replace(/\\/g, '/')) ?? Infinity) < index);
        const gapReason = correctionGap || temporalGap || (onlyUtSource ? '只引了测试源码，缺可定位的逐例实跑原件' : undefined) || needsDeviceFacts && (
          imageSource && !postActionScreens.some(item => /\.png$/iu.test(item.ref.split('#', 1)[0])) ? '参考图来源缺之后截图'
          : postActionScreens.length || ut ? undefined
          : observed.some(item => item.device?.screen === 'failed_action') ? '所引用例的最后一个操作没有执行成功'
          : unreadHints.length ? `${TOOL_READBACK_NOTICE}${unreadHints.join('；')}`
          : observed.length && observed.every(item => item.index === -1) ? '只引了源码，缺当前候选上执行过的原件'
          : '缺当前候选上的动作后画面或 UT 原件');
        return { observed, postActionScreens, unreadHints, gapReason, temporalGap, timingCauses: [...gaps.keys()], separateAssertions, excludedCases, assertionAnchors };
      };
      const evidenceTools = needsDeviceFacts ? historicalTools : tools;
      const readback = readBack(evidenceTools);
      const evidencePaths = (observations: readonly EvidenceObservation[]) =>
        [original.path, ...new Set(observations.flatMap(item => [item.ref, ...item.artifacts ?? []]))];
      if (trackingPreviousGaps) {
        // Retained originals explain the previous candidate even after its inputs or package have been replaced.
        const historical = evidenceTools === historicalTools ? readback : readBack(historicalTools);
        if (row.status === 'missing_evidence' && !row.author_action || historical.gapReason) {
          previousGaps.set(number, { ...missingEvidence(current, historical.gapReason || row.actual), expectation_number: number,
            evidence: evidencePaths(historical.observed) });
        } else if (historical.observed.length || row.author_action) previousGaps.delete(number);
      }
      const { observed, postActionScreens, unreadHints, gapReason, temporalGap, timingCauses, separateAssertions, excludedCases, assertionAnchors } = readback;
      const observedAt = Math.max(-1, ...observed.map(item => item.index));
      const observations = new Map<string, EvidenceObservation>(observed.map(({ ref, value, sourceRead }) => {
        const separator = ref.indexOf('#');
        const range = separator >= 0 ? observationLineRange(ref.slice(separator + 1)) : undefined;
        // Compare the line span the reader used and keep the original reference for feedback.
        const location = range ? [ref.slice(0, separator), range.first, range.last] : ref;
        return [stableStringify([location, value]), { ref, value, sourceRead }];
      }));
      const expiredReferences = unreadHints.filter(ref => {
        const fact = originalsByPath.get(ref.split('#', 1)[0].replace(/\\/g, '/'));
        return fact && fact.index < index && (judgingCurrentCandidate ? !matches(fact.candidate, fact.startedAt)
          : fact.candidate !== material.candidate_sha256 && !material.tools?.some(tool => tool.invoke_id === fact.tool.invoke_id));
      });
      for (const ref of expiredReferences) expired.add(ref.split('#', 1)[0].replace(/\\/g, '/'));
      const explicit = observed.length > 0 && !gapReason;
      if (!judgingCurrentCandidate && (deviceEvidence || needsDeviceFacts) && row.status !== 'counterexample') continue;
      // Only this candidate's verdict can settle its selected promise, even when another candidate's tool original still reads back.
      if (!judgingCurrentCandidate && selectedNumbers.has(number) && !(explicit && row.status === 'counterexample')) continue;
      const scopedAuthorDecision = typeof row.author_action === 'boolean' && material.author_unavailable?.some(note => note.expectation === number);
      const reinterpreted = prior?.superseded && !prior.failedSource && corrections.get(number)?.misread_condition
        && current.source_requirements?.length && Array.isArray(confirmed) && current.source_requirements.every(requirement => confirmed.includes(requirement));
      const facts = (items: Iterable<EvidenceObservation>) => stableStringify([...new Set([...items].map(item => stableStringify(item.value)))].sort());
      const freshObservation = prior && observedAt > prior.observedAt && facts(observations.values()) !== facts(prior.observations.values());
      const guidance = new Map<string, Set<string>>();
      let hasUnregistered = false;
      let hasUnreadUt = false;
      for (const ref of judgingCurrentCandidate ? unreadHints : expiredReferences) {
        const [file, locator] = ref.replace(/\\/g, '/').split('#', 2);
        const utRef = utReferences.get(file);
        hasUnreadUt ||= !!utRef;
        const fact = originalsByPath.get(file) ?? utRef?.fact;
        const json = /\.json$/iu.test(file);
        let reason: string;
        if (!fact) {
          if (files.has(file)) reason = '候选源码的定位未能读回。';
          else if (evidenceTools.some(({ tool }) => tool.evidence.some(entry => entry.path === file))) reason = '此工具文件供导航，未登记为观测。';
          else {
            hasUnregistered = true;
            reason = '未在本次登记为工具观测。正式判词可引用本次签发的观测，或按原授权请求受管执行。';
          }
        }
        else if (expiredReferences.includes(ref)) reason = '原件已过期，候选或工具输入已变更。';
        else if (fact.index >= index || !material.tools?.some(tool => tool.invoke_id === fact.tool.invoke_id)) {
          reason = '该批工具原件未随本次核验签发。';
        } else if (utRef && !utRef.observation) reason = '这是工具报告汇总。请引用已登记的逐例观测。';
        else if (!originalsOf(fact).has(file)) reason = '原件路径或摘要与登记不匹配。';
        else if (!evidenceTools.some(item => item.tool.invoke_id === fact.tool.invoke_id)) reason = '该批工具绑定无法由正式执行记录核实。';
        else if (deviceStepInput(file, fact.tool.operation)) {
          reason = '这是设备用例的步骤输入。核对实际执行请引用同例 case-result.json#/steps/N 或已登记的画面、控件树。';
        } else if (excludedCases.has(ref)) reason = '该原件属未通过用例，不能支持本次判词。';
        else if (!eligibleForClaim(fact.tool)) reason = '该批已登记的执行结果无法支持本次判词。';
        else if (readsMixedUtPass(fact.tool)) reason = '该批 UT 有实际失败。请引用已登记逐例结果中具名的通过用例。';
        else if (/\.png$/iu.test(file)) reason = '截图定位未能读回。请直接引用图片路径，或在路径后加 #用例号。';
        else {
          const format = json ? `请使用指向实际${utRef ? '逐例记录' : '观测'}的 JSON Pointer（#/...）。`
            : '请使用原文件中的实际行号（#L...）或逐字引用。';
          const problem = !locator?.trim() ? '已登记的原件缺少定位'
            : json && !locator?.startsWith('/') ? 'JSON 定位格式不匹配' : '定位与原件不匹配';
          reason = `${problem}。${format}`;
        }
        const refs = guidance.get(reason) ?? new Set<string>();
        refs.add(ref);
        guidance.set(reason, refs);
      }
      const referenceHelp = [...guidance].map(([reason, refs]) => `${TOOL_READBACK_NOTICE}${[...refs].join('、')}。${reason}`);
      if (judgingCurrentCandidate && (hasUnreadUt || !needsDeviceFacts && hasUnregistered)) {
        const offered = new Set(tools.filter(({ tool }) => tool.operation === 'ut' && eligibleForClaim(tool)).flatMap(fact => [...originalsOf(fact)]));
        const preferred = references.filter((ref): ref is string => typeof ref === 'string')
          .map(ref => ref.split('#', 1)[0].replace(/\\/g, '/')).filter(file => offered.has(file));
        const json = [...new Set([...preferred, ...offered])].find(file => {
          if (!utCollections.has(file)) utCollections.set(file, utCaseCollections(projectRoot, file));
          return utCollections.get(file)!.length > 0;
        });
        const text = preferred.find(file => /\.(?:log|txt|out)$/iu.test(file));
        const locators = [...json ? utCollections.get(json)! : [], ...text ? [`${text}#L<实际行号>`] : []];
        if (locators.length) referenceHelp.push(`当前候选已签发的 UT 原件和定位格式：${locators.join('、')}。请按承诺选择实际用例索引或行号。`);
      }
      const observationNotes = [
        ...knowledgeNotes,
        ...referenceHelp,
        separateAssertions ? '已读回成功的原生断言，其结果可单独核对，不能替代对应操作后的画面。' : '',
        ...[...assertionAnchors].map(([screen, step]) => `${screen.ref} 采于第 ${step} 步操作前。第 ${step} 步及之后的结果需另核。`),
      ].filter(Boolean);
      const countHint = observed.some(item => item.operation === 'ut' && typeof item.value === 'number'
        && /#\/testResult\/(?:total|passed|failed|skipped)$/u.test(item.ref))
        ? '该定位可以读回汇总计数。核对业务时请选能对应承诺的逐例观测。' : '';
      const actual = [row.actual, referenceHelp.length ? '未读回的辅助引用，仅作提示。' : '', ...observationNotes, countHint,
        oldImageReading ? '此反例原件来自同图订正前。保留仍有证据的事实，已撤的误读不再作为现行条件。' : ''].filter(Boolean).join('\n');
      const currentPrior = !!prior && matches(prior.candidate, prior.judgedAt);
      const newFact = typeof row.new_fact === 'string' ? row.new_fact.trim() : '';
      // Static evidence has no execution timestamp. Keep the runtime freshness comparison unchanged.
      const sourceCounterexample = row.status === 'satisfied' && explicit && finalCurrent
        && prior?.result.status === 'counterexample' && !prior.superseded && prior.candidate === candidate
        && material.candidate_sha256 === candidate && prior.observedAt === -1 && observedAt === -1 && prior.verifier === verifier
        ? prior : undefined;
      const sourceReread = sourceCounterexample?.sourceHistory && !!newFact
        && addsNewSourceObservation(sourceCounterexample.sourceHistory.values(), observed);
      let keepEvidenceGap = row.status === 'missing_evidence';
      if (explicit && row.status === 'counterexample') {
        const priorSatisfaction = prior?.result.status === 'satisfied' || prior?.withdrawnSatisfaction;
        const reread = finalCurrent && currentPrior && priorSatisfaction && !!prior && !!newFact
          && [...prior.observations.values()].some(old => observed.some(item => old.ref.split('#', 1)[0] === item.ref.split('#', 1)[0]));
        // The same still-readable counterexample may be confirmed under the newly current knowledge, without rerunning its observation.
        const reconfirmed = finalCurrent && currentPrior && prior?.result.status === 'counterexample' && !prior.knowledgeCurrent;
        if (prior && !reread && !reconfirmed && !scopedAuthorDecision && (priorSatisfaction || prior.observations.size === observations.size)
          && [...observations.keys()].every(key => prior.observations.has(key))) {
          if (priorSatisfaction) reject(`独立预期 ${number} 缺少能推翻先前满足结论的新事实。可在 new_fact 写出同一原件中未采用的具体事实。`);
          if (!finalCurrent || !currentPrior || prior.result.status !== 'satisfied') continue;
          keepEvidenceGap = true;
        } else if (prior && priorSatisfaction && observedAt < prior.observedAt && !reread) {
          reject(`独立预期 ${number} 引用了早于当前满足结论的观察，缺少能推翻该结论的新事实。`);
          continue;
        }
      }
      if (keepEvidenceGap || !explicit || row.status === 'satisfied' && prior?.result.status === 'counterexample' && !freshObservation && !reinterpreted && !sourceReread) {
        // An unproven claim keeps its own readback problem as missing evidence.
        const claimed = row.status === 'counterexample';
        const missingDetail = gapReason && !gapReason.startsWith(TOOL_READBACK_NOTICE) ? gapReason : '缺可定位且可复核的当前候选业务观察';
        const gap = keepEvidenceGap ? row.actual : claimed
          ? [row.actual, temporalGap || (!referenceHelp.length && missingDetail)].filter(Boolean).join('\n') : missingDetail;
        const withdrawsSatisfaction = keepEvidenceGap && finalCurrent && currentPrior && prior?.result.status === 'satisfied';
        const withdrawnBasis = prior && (withdrawsSatisfaction || currentPrior && prior.withdrawnSatisfaction) ? prior : undefined;
        if (keepEvidenceGap) {
          answerChallenges(number);
          if (wholeCurrent) wholeJudgment = true;
          if (coversUserBasis) answeredOnUserBasis.add(number);
        }
        else {
          const prefix = `独立预期 ${number} 的${claimed ? '反例' : '满足'}未采信：`;
          if (finalCurrent && temporalGap && gapReason === temporalGap) {
            const issue = prefix + [temporalGap, ...referenceHelp, ...unreadKnowledge].join('\n');
            reject(issue);
            collectReadbackFacts?.(id, issue, timingCauses.map(reason => stableStringify([number, 'device-timing', reason])));
          } else {
            const reason = !claimed && prior?.result.status === 'counterexample' && explicit
              ? '未给出能关闭现有反例的新观察' + (sourceCounterexample
                ? '。复核同一份源码时，引用同文件此前未采用且足以推翻原判的事实，在 new_fact 说明原观察为何不能支撑反例。' : '')
              : missingDetail;
            reject(prefix + [reason, ...referenceHelp, ...unreadKnowledge].join('；'));
          }
        }
        if (!prior || prior.result.status === 'missing_evidence' || withdrawsSatisfaction) results.set(number, { candidate: material.candidate_sha256,
          judgedAt: index, knowledgeCurrent,
          observedAt: withdrawnBasis?.observedAt ?? -1, observations: withdrawnBasis?.observations ?? new Map(),
          ...(withdrawnBasis ? { withdrawnSatisfaction: true as const } : {}), result: {
          ...missingEvidence(current, [gap, ...observationNotes].filter(Boolean).join('\n')),
          ...(judgingCurrentCandidate && (keepEvidenceGap || observed.some(item => item.operation !== undefined))
            ? { evidence: evidencePaths(observed) } : {}),
          ...(knowledgeEvidence.length ? { knowledge_evidence: knowledgeEvidence } : {}),
          ...(row.status === 'missing_evidence' && row.author_action === true ? { author_action: true } : {}),
        } });
        continue;
      }
      answerChallenges(number);
      if (wholeCurrent) wholeJudgment = true;
      if (coversUserBasis) answeredOnUserBasis.add(number);
      // Narrowing a still-open source counterexample must not make its earlier evidence new.
      const sourceHistory = row.status === 'counterexample' && !superseded && material.candidate_sha256 === candidate
        && observedAt === -1 && (prior?.observedAt ?? -1) === -1
        ? new Map([...(prior?.result.status === 'counterexample' && prior.candidate === candidate && !prior.superseded
          ? prior.sourceHistory ?? [] : []), ...observations])
        : undefined;
      if (row.status === 'satisfied' || row.status === 'counterexample') results.set(number, { observations, sourceHistory,
        candidate: material.candidate_sha256, judgedAt: index, knowledgeCurrent, postActionScreen: postActionScreens.length > 0, authorOriginal: observed.some(item => item.author),
        ...(judgingCurrentCandidate && !awaitingFinal && sameBasis && row.status === 'counterexample' ? { verifier } : {}),
        provisionalSelection: row.status === 'satisfied' && awaitingFinal && judgingCurrentCandidate ? selection?.index : undefined,
        superseded, failedSource: row.status === 'counterexample' && (!!oldImageReading || Array.isArray(row.source_requirements)
          && !!expectation.source_requirements?.some(item => row.source_requirements?.includes(item))),
        observedAt: Math.max(observedAt, prior?.observedAt ?? -1), result: {
        expectation: current, status: row.status, actual: newFact && (row.status === 'counterexample' || sourceReread)
          ? `${actual}\n新事实：${newFact}` : actual,
        ...(row.status === 'counterexample' && scopedAuthorDecision ? { author_action: row.author_action } : {}),
        evidence: evidencePaths(observed),
        ...(knowledgeEvidence.length ? { knowledge_evidence: knowledgeEvidence } : {}),
      } });
    }
    if (coversUserBasis && needsNewJudgment.every(number => answeredOnUserBasis.has(number))) currentUserBasis = true;
  }
  const outcomes = expectations.map((expectation, at) => {
    const number = numbers[at];
    const entry = results.get(number);
    const selection = selections.get(number);
    const pending = selection && !selection.finalized && entry?.provisionalSelection === selection.index;
    const result = pending ? missingEvidence(expectation, '已选取核验操作，缺同一候选的独立终判')
      : entry?.result.status === 'satisfied' && (!entry.knowledgeCurrent || pendingKnowledge.has(number))
        ? { ...missingEvidence(expectation, '原独立满足结论的工程知识依据已变化，须在当前候选上重核。'), evidence: entry.result.evidence }
        : entry?.result ?? missingEvidence(expectation, UNOBSERVED_WORK_UNIT_EXPECTATION);
    return { ...result, expectation_number: number };
  });
  const pendingOperations = [...selections.values()].filter(selection => !selection.finalized).flatMap(selection => selection.operations);
  const operations = [...new Set([...requiredOperations, ...pendingOperations])];
  const { readConstructionChoices } = require('./work-unit-construction') as typeof import('./work-unit-construction');
  const owner = readConstructionChoices(projectRoot, featureFilePath(projectRoot, feature, `goal-runs/${runId}`), [...events], numbers, matches);
  const pendingChallenges = [...new Map(owner.challenges
    .filter(item => matches(item.candidate, item.index) && !answeredChallenges.has(stableStringify(item.challenge)))
    .map(({ challenge }) => [stableStringify(challenge), challenge])).values()];
  const knowledgeRecheckNumbers = [...new Set([...pendingKnowledge, ...(pendingReviewKnowledge ? numbers : []), ...[...results]
    .flatMap(([number, item]) => !item.knowledgeCurrent && !answeredKnowledge.has(number) ? [number] : [])])];
  const knowledgeRecheckNeeded = pendingReviewKnowledge || knowledgeRecheckNumbers.length > 0;
  return { results: outcomes, qualityDefects: [...openDefects.values()], qualitySuggestions: [...suggestions],
    pendingChallenges, ownerInvestigating: owner.investigating, judgmentIssues, knowledgeRecheckNeeded, knowledgeRecheckNumbers,
    missingWholeVerification: hasPartialRequest && !wholeJudgment,
    pendingUserSources: currentUserBasis ? [] : userBasis.map(source => source.source_ref),
    satisfiedWithoutPostActionScreen: deviceEvidence ? outcomes.flatMap(({ status, expectation_number, evidence }) =>
      status === 'satisfied' && !results.get(expectation_number)?.postActionScreen ? [{ expectation_number, evidence: evidence.slice(1) }] : []) : [],
    previousCandidateEvidenceGaps: [...previousGaps.values()],
    evidenceCounts: { independentDeviceBatches: events.filter(event => event.type === 'harness_start' && event.work_unit_evidence_tool === 'testing'
      && !event.invoke_id?.includes('-self-')).length,
      promisesUsingAuthorOriginals: outcomes.filter(result => result.status !== 'missing_evidence' && results.get(result.expectation_number)?.authorOriginal).length,
      expiredOriginalsRejected: expired.size },
    missingOperations: operations.filter(operation => !successfulOperations.has(operation)),
    verificationComplete: !knowledgeRecheckNeeded && currentUserBasis && !(hasPartialRequest && !wholeJudgment) && !pendingChallenges.length && outcomes.length > 0
      && outcomes.every(result => result.status !== 'missing_evidence')
      && operations.every(operation => observedOperations.has(operation)) };
}

export function readWorkUnitOwnedRuns(projectRoot: string, original: InitialDesignGoalManifest): ReadonlyMap<string, string> {
  const scoped = readOriginalDeliveryRuns(projectRoot, original).filter(run => !isInitialDesignManifest(run.manifest));
  scoped.sort((left, right) => String(left.manifest.created_at).localeCompare(String(right.manifest.created_at))
    || left.manifest.run_id.localeCompare(right.manifest.run_id));
  return new Map(scoped.map(({ manifest }) => [manifest.feature, manifest.run_id]));
}

/** Reuse only a VALID observation of the very same canonical CU, owned run and current candidate. */
function currentReadyUnit(projectRoot: string, unit: ChangeUnitArtifact, ownedRuns: ReadonlyMap<string, string>, readySet: ChangeUnitReadySet): ChangeUnitCompletionObservation | undefined {
  const observed = readySet.units.find(item => item.changeUnit.change_unit_id === unit.change_unit_id);
  const completion = observed?.completion;
  const work = completion?.workUnit;
  if (completion?.state !== 'VALID' || !work?.completionEligible || !work.candidateSha256
    || ownedRuns.get(completion.featureId) !== work.runId || !observed
    || stableStringify(observed.changeUnit) !== stableStringify(unit)) return undefined;
  try {
    const runDir = featureFilePath(projectRoot, completion.featureId, `goal-runs/${work.runId}`);
    const owner = readRunControl(runDir, work.runId)?.owner;
    if (owner?.state === 'active' || owner?.state === 'orphaned_session') return undefined;
    const binding = inspectDerivedFeatureBinding(projectRoot, unit.blueprint_id, unit.change_unit_id, unit.component_id);
    if (binding.status !== 'conflict' && captureWorkUnitCandidate(projectRoot, completion.featureId, work.runId) === work.candidateSha256) return completion;
  } catch { /* The normal path handles unobservable current inputs. */ }
}

/** Only used by the progress projection after the authoritative construction read in the same call. */
export function currentReadySetForProjection(projectRoot: string, units: ChangeUnitArtifact[], ownedRuns: ReadonlyMap<string, string>, readySet: ChangeUnitReadySet): ChangeUnitReadySet | undefined {
  if (readySet.allCompleted && readySet.units.length === units.length && units.every(unit => currentReadyUnit(projectRoot, unit, ownedRuns, readySet))) return readySet;
}

/** Used only for closure assembly immediately following this function's actual construction read. */
export function observeCurrentClosureCompletion(evidence: WorkUnitConstructionEvidence | undefined) {
  if (!evidence?.readySet || !evidence.childRuns) return undefined;
  const { readySet, childRuns } = evidence;
  return (root: string, unit: ChangeUnitArtifact) => currentReadyUnit(root, unit, childRuns, readySet)
    ?? (require('./change-unit-completion') as typeof import('./change-unit-completion')).observeChangeUnitCompletion(root, unit, { ownedRuns: childRuns });
}

export function readCurrentWorkUnitOwnedRuns(projectRoot: string, feature: string): ReadonlyMap<string, string> | undefined {
  const runId = currentRunId(projectRoot, feature);
  if (!runId) return;
  const manifest = loadGoalRunManifestFromRun(projectRoot, runId, { feature });
  if (isInitialDesignManifest(manifest)) return readWorkUnitOwnedRuns(projectRoot, manifest);
}

function problemFor(result: WorkUnitEvidenceResult, owner = 'construction'): CurrentDispositionProblem[] {
  if (result.status === 'satisfied') return [];
  const { source_ref, initial_state, action, expected_result, close_condition } = result.expectation;
  return [{ phase: owner, id: result.status === 'counterexample' ? 'open_finding' : 'required_check_conclusion',
    action: result.status === 'counterexample' || result.author_action ? 'repair' : 'verify', affects: 'completion', severity: 'BLOCKER', owner,
    detail: `${source_ref}；初态 ${initial_state}；执行 ${action}；预期 ${expected_result}；实际 ${result.actual}；关闭条件 ${close_condition}`,
    evidence: result.evidence }];
}

/** An open read-through defect keeps the same completion reader incomplete, without a made-up expectation. */
export const HELD = '；作者有据不同意，独立方维持且未给新事实，留在报告、不再交回作者';
function qualityProblem(defect: QualityDefect): CurrentDispositionProblem {
  return { phase: 'construction', id: 'open_finding', action: 'repair', affects: 'completion', severity: 'BLOCKER', owner: 'construction',
    detail: `通读缺陷 ${defect.location}（${defect.consequence}）：${defect.counterexample}；关闭条件 ${defect.close_condition}${defect.held ? HELD : ''}`, evidence: defect.evidence };
}

function missingProblem(detail: string, owner = 'construction'): CurrentDispositionProblem {
  return { phase: owner, id: 'required_check_conclusion', action: 'verify', affects: 'completion', severity: 'BLOCKER', owner, detail };
}

function currentRunId(projectRoot: string, feature: string): string | undefined {
  const { deliveryCycleView, supersededRunIds } = require('./goal-run-creation') as typeof import('./goal-run-creation');
  const runs = classifyGoalRunsDir(featureFilePath(projectRoot, feature, 'goal-runs'));
  if (!runs.runs.length) return undefined;
  const superseded = supersededRunIds(deliveryCycleView(projectRoot, feature).siblings, false);
  return runs.runs.filter(id => !superseded.has(id)).at(-1);
}

/** Evidence input for the formal assembly evaluator, which contributes the remaining root conditions. */
export function readWorkUnitConstructionEvidence(projectRoot: string, feature: string, runId?: string,
  collectReadbackFacts?: CollectReadbackFacts): WorkUnitConstructionEvidence | undefined {
  runId ??= currentRunId(projectRoot, feature);
  if (!runId) return undefined;
  const runDirectory = featureFilePath(projectRoot, feature, `goal-runs/${runId}`);
  const manifestFile = path.join(runDirectory, 'manifest.json');
  if (!fs.existsSync(manifestFile)) return undefined;
  const inputEvents = loadEventsJsonlStrict(path.join(runDirectory, 'events.jsonl'));
  const events: WorkUnitRunEvent[] = filterAuthoritativeEvents(inputEvents.events);
  const start = events.find(event => event.type === 'work_unit_start');
  const started = !!start;
  if (!started) {
    const raw: GoalRunManifest = JSON.parse(fs.readFileSync(manifestFile, 'utf8'));
    if (!isInitialDesignManifest(raw) || !enumerateCanonicalChangeUnits(projectRoot, feature).length) return undefined;
  }
  if (inputEvents.corruptLines.length) throw new Error('当前 run 的原始事件不可读取');
  const manifest = loadGoalRunManifestFromRun(projectRoot, runId, { feature });
  const origin = originalDeliveryForManifest(projectRoot, manifest);
  const { initialDesignVerificationOnly } = require('./initial-design-delivery') as typeof import('./initial-design-delivery');
  const verificationOnly = !!origin && initialDesignVerificationOnly(origin);
  const verifier = 'work-unit-verifier';
  const problems: CurrentDispositionProblem[] = [];
  let candidate: string | undefined;
  let results: WorkUnitEvidenceResult[] = [];
  let verificationComplete = false;
  let parent = false;
  let childRuns: ReadonlyMap<string, string> | undefined;
  let readySet: ChangeUnitReadySet | undefined;
  let combinationResults: WorkUnitEvidenceResult[] | undefined;
  let quality: Pick<WorkUnitCompletion, 'qualityDefects' | 'qualitySuggestions'> = {};
  let satisfiedWithoutPostActionScreen: NonNullable<WorkUnitCompletion['satisfiedWithoutPostActionScreen']> = [];
  let previousCandidateEvidenceGaps: WorkUnitEvidenceResult[] = [];
  let knowledgeRecheckNeeded = false;
  const knowledgeRecheckNumbers = new Set<number>();
  let pendingChallenges: WorkUnitCompletion['pendingChallenges'];
  let judgmentIssues: WorkUnitCompletion['judgmentIssues'];
  let evidenceCounts: WorkUnitCompletion['evidenceCounts'];
  let currentRoot: ReturnType<typeof rootInputs> | undefined;

  if (isInitialDesignManifest(manifest) && origin) {
    const { expectations, owners, units, pendingUserSources } = currentRoot = rootInputs(projectRoot, origin);
    if (units.length) {
      parent = true;
      const { deriveChangeUnitReadySet } = require('./change-unit-ready-set') as typeof import('./change-unit-ready-set');
      childRuns = readWorkUnitOwnedRuns(projectRoot, origin);
      const ready = readySet = deriveChangeUnitReadySet(projectRoot, feature, { completion: { ownedRuns: childRuns } });
      const children = new Map(ready.units.map(unit => [unit.changeUnit.change_unit_id, unit.completion.workUnit]));
      if (!expectations.length) problems.push(missingProblem('缺原始用户来源的独立可观察预期', 'component-design'));
      if (pendingUserSources.length) problems.push(missingProblem(`独立设计对照尚缺原请求用户补充的判断：${pendingUserSources.join('、')}`, 'component-design'));
      for (const unit of ready.units) {
        const child = unit.completion.workUnit;
        knowledgeRecheckNeeded ||= !!child?.knowledgeRecheckNeeded;
        child?.knowledgeRecheckNumbers?.forEach(number => knowledgeRecheckNumbers.add(number));
        const id = unit.changeUnit.change_unit_id;
        if (!child?.completionEligible) {
          problems.push(...(child?.completionBlocking.length ? child.completionBlocking : [missingProblem(
            `CU ${id} 尚无当前候选完成证据${unit.completion.reasons.length ? `：${unit.completion.reasons.join('；')}` : ''}`, id)]));
        }
        for (const blocker of unit.blockers) if (blocker.id !== 'change_unit_completion_incomplete') {
          problems.push(missingProblem(`CU ${id}：${blocker.message}`, id));
        }
      }
      const rootExpectations = expectations.filter((_item, index) => owners.get(index) === 'combination');
      if (started && rootExpectations.length) {
        try {
        const current = readCandidate(projectRoot, feature, runId);
        candidate = current.sha256;
          const observed = readActualResults(projectRoot, feature, runId, events, workUnitExpectationsFromRead(projectRoot, manifest, origin, currentRoot, events), current, collectReadbackFacts);
          results = observed.results;
          combinationResults = observed.results;
          satisfiedWithoutPostActionScreen = observed.satisfiedWithoutPostActionScreen;
          previousCandidateEvidenceGaps = observed.previousCandidateEvidenceGaps;
          judgmentIssues = observed.judgmentIssues;
          evidenceCounts = observed.evidenceCounts;
          verificationComplete = observed.verificationComplete;
          knowledgeRecheckNeeded ||= observed.knowledgeRecheckNeeded;
          observed.knowledgeRecheckNumbers.forEach(number => knowledgeRecheckNumbers.add(number));
          problems.push(...observed.missingOperations.map(operation => missingProblem(`缺当前候选的 ${operation} 实际检查`, 'component-closure')));
        } catch (error) { problems.push(missingProblem(String(error), 'component-closure')); }
      }
      results = expectations.map((expectation, index) => {
        const owner = owners.get(index);
        if (owner && typeof owner !== 'string' && children.has(owner.change_unit_id)) {
          const child = children.get(owner.change_unit_id);
          const result = child?.workUnitResults.find(item => item.expectation_number === index)
            ?? missingEvidence(expectation, `CU ${owner.change_unit_id} 缺同一承诺的当前验收证据`);
          const audit = child?.satisfiedWithoutPostActionScreen?.find(item => item.expectation_number === index);
          if (audit) satisfiedWithoutPostActionScreen.push(audit);
          if (!children.get(owner.change_unit_id)?.completionBlocking.length) problems.push(...problemFor(result, owner.change_unit_id));
          return result;
        }
        const combined = owner === 'combination';
        const result = results.find(item => item.expectation_number === index)
          ?? missingEvidence(expectation, combined ? '跨 CU 组合结果尚无实证' : '承诺尚无负责的正式 CU，交回原设计责任方');
        problems.push(...problemFor(result, combined ? 'component-closure' : 'component-design'));
        return result;
      });
      verificationComplete = verificationComplete && results.every(item => item.status !== 'missing_evidence');
      for (const child of children.values()) if (child?.evidenceCounts) {
        const total = evidenceCounts ??= { independentDeviceBatches: 0, promisesUsingAuthorOriginals: 0, expiredOriginalsRejected: 0 };
        for (const key of Object.keys(total) as Array<keyof typeof total>) total[key] += child.evidenceCounts[key];
      }
    } else if (!started) return undefined;
  } else if (!started) return undefined;

  if (start?.completion_target === 'direct') {
    try {
      candidate = captureWorkUnitCandidate(projectRoot, feature, runId);
      const tools = [...readActualTools(projectRoot, events).values()].filter(fact => fact.candidate === candidate).map(fact => fact.tool);
      const applicable = start.required_operations?.length ? start.required_operations : ['compile'];
      verificationComplete = true;
      for (const operation of applicable) {
        const current = tools.filter(tool => tool.operation === operation).at(-1);
        if (!current?.successful) problems.push(missingProblem(current?.detail ?? `缺当前候选的 ${operation} 实际检查`,
          verificationOnly ? operation : undefined));
        if (!current?.successful && (!current?.conclusive_failure
          || workUnitUtErrorsWithoutAssertionFailure(projectRoot, current))) verificationComplete = false;
      }
    } catch (error) { problems.push(missingProblem(String(error))); }
  } else if (!parent) {
    const inputs = workUnitExpectationsFromRead(projectRoot, manifest, origin, currentRoot, events);
    for (const detail of inputs.missing) problems.push(missingProblem(detail));
    try {
      const current = readCandidate(projectRoot, feature, runId);
      candidate = current.sha256;
      const observed = readActualResults(projectRoot, feature, runId, events, inputs, current, collectReadbackFacts);
      results = observed.results;
      satisfiedWithoutPostActionScreen = observed.satisfiedWithoutPostActionScreen;
      previousCandidateEvidenceGaps = observed.previousCandidateEvidenceGaps;
      pendingChallenges = observed.pendingChallenges;
      judgmentIssues = observed.judgmentIssues;
      evidenceCounts = observed.evidenceCounts;
      quality = { qualityDefects: observed.qualityDefects, qualitySuggestions: observed.qualitySuggestions };
      knowledgeRecheckNeeded ||= observed.knowledgeRecheckNeeded;
      observed.knowledgeRecheckNumbers.forEach(number => knowledgeRecheckNumbers.add(number));
      problems.push(...observed.qualityDefects.map(qualityProblem));
      verificationComplete = observed.verificationComplete;
      problems.push(...observed.pendingChallenges.map(item => missingProblem(
        `独立预期 ${item.expectation} 的异议尚无可采信的独立回应：${item.reason}`)));
      if (observed.ownerInvestigating) problems.push(missingProblem('负责人仍在调查或等待所请工具的反馈，当前候选尚未交验。'));
      if (observed.missingWholeVerification) problems.push(missingProblem('当前候选尚缺覆盖本单元全部承诺的独立核验及适用通读。'));
      if (observed.pendingUserSources.length) problems.push(missingProblem(`当前独立判词尚未核对原请求用户补充：${observed.pendingUserSources.join('、')}`));
      problems.push(...observed.missingOperations.map(operation => missingProblem(`缺当前候选的 ${operation} 实际检查`,
        verificationOnly ? operation : undefined)));
    } catch (error) {
      results = inputs.expectations.map(item => missingEvidence(item, String(error)));
      if (!results.length) problems.push(missingProblem(String(error)));
    }
    problems.push(...results.flatMap(result => problemFor(result)));
  }
  if (knowledgeRecheckNeeded) problems.push(missingProblem('当前候选的独立工程知识依据已变化，须由原核验责任方重核。', parent ? 'component-closure' : verifier));
  // The result can block product completion even when this request has no owner authorized to repair it.
  const evidenceProblems = verificationOnly ? problems.map((problem): CurrentDispositionProblem => {
    if (problem.id === 'open_finding') {
      const { owner: _repairOwner, ...finding } = problem;
      return { ...finding, phase: verifier, action: 'disclose' };
    }
    return problem.id === 'required_check_conclusion'
      ? { ...problem, phase: problem.phase === 'construction' ? verifier : problem.phase, action: 'verify', owner: verifier }
      : problem;
  }) : problems;
  const writeConflicts = phaseWriteConflictProblems(projectRoot, events, { feature, runId });
  return { ...resolveCurrentDisposition({ endpoint: 'feature-completion', phases: [],
    additionalProblems: [...evidenceProblems, ...writeConflicts] }), runId,
    ...(candidate ? { candidateSha256: candidate } : {}), ...(childRuns ? { childRuns, readySet } : {}),
    ...(combinationResults ? { combinationResults } : {}), ...quality, workUnitResults: results,
    ...(satisfiedWithoutPostActionScreen?.length ? { satisfiedWithoutPostActionScreen } : {}),
    ...(previousCandidateEvidenceGaps.length ? { previousCandidateEvidenceGaps } : {}),
    ...(pendingChallenges?.length ? { pendingChallenges } : {}),
    ...(judgmentIssues && Object.keys(judgmentIssues).length ? { judgmentIssues } : {}),
    ...(evidenceCounts ? { evidenceCounts } : {}), ...(knowledgeRecheckNeeded ? { knowledgeRecheckNeeded: true as const, knowledgeRecheckNumbers: [...knowledgeRecheckNumbers] } : {}),
    verificationComplete: !knowledgeRecheckNeeded && verificationComplete && writeConflicts.length === 0 };
}

/** The common delivery outcome joins current observations and the formal component assembly, when applicable. */
export function readWorkUnitCompletion(projectRoot: string, feature: string, runId?: string,
  collectReadbackFacts?: CollectReadbackFacts, onReadySet?: (readySet: ChangeUnitReadySet) => void): WorkUnitCompletion | undefined {
  const evidence = readWorkUnitConstructionEvidence(projectRoot, feature, runId, collectReadbackFacts);
  if (!evidence) return;
  const { childRuns, combinationResults: _combinationResults, readySet: _readySet, ...current } = evidence;
  let result: WorkUnitCompletion = current;
  if (childRuns && current.completionEligible) {
    const { evaluateComponentClosure } = require('./component-closure-validator') as typeof import('./component-closure-validator');
    try {
      const closure = evaluateComponentClosure(projectRoot, feature, { constructionEvidence: evidence, observeCompletion: observeCurrentClosureCompletion(evidence) });
      result = { ...current, ...closure.currentDisposition };
    } catch (error) {
      result = { ...current, ...resolveCurrentDisposition({ endpoint: 'feature-completion', phases: [], additionalProblems: [
        ...current.problems, missingProblem(`正式组装无法核验：${String(error)}`, 'component-closure'),
      ] }) };
    }
  }
  if (_readySet) onReadySet?.(_readySet);
  return result;
}
