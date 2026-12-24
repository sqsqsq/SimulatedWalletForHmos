import * as fs from 'fs';
import * as path from 'path';
import * as YAML from 'yaml';
import * as crypto from 'crypto';
import { acceptDesignIntent, parseDesignIntent, readRequestIntake, resolveRequestSessionReference, intakeIdentity, readBuiltCandidateInstallationGrant, type AcceptedDesignIntent, type DesignIntentProposal, type RequestIntake, type PublicationReviewReadScope } from './request-intake';
import { compareRequestContent, deriveContentImpact, type RequestComparison } from './content-impact';
import { designRequestOwner, namedStepReportDir, standaloneReportDir } from './standalone-report-dir';
import { realProjectPath } from './project-relative-path';
import type { PreparedRequest } from './capability-resolution-entry-input';
import { prepareBlueprintSourceItems } from './blueprint-discovery';
import type { CurrentScopeItem } from './blueprint-requirement-traceability';
import type { BlueprintRecord } from './component-blueprint-model';
import type { InitialDesignGoalManifest } from './goal-manifest';
import type { ScopeUserControlSource } from './execution-scope';
import type { GoalRunEvent } from './goal-runner-phase';
import { stableStringify } from './evidence-bytes';
import type { AcceptanceSpec } from './types';
import type { ToolSubject } from './work-unit-tools';
import { collectRequestDeviceAcceptance } from './acceptance-layering';
import { componentBlueprintPath } from './component-blueprint-path';
import { loadFrameworkConfig } from '../../config';
import { loadResolvedProfile } from '../../profile-loader';
import { dispatchRequestTargetProbe } from '../../capability-registry';
import { parseUserDeadlineAt } from './goal-manifest';
import { acquireExternalDesignSource, checkDesignSourceTransport, readExternalDesignSource, replacedMaterializationItems, resolveDesignSourceSelection, verifyExternalDesignSource, verifyExternalPublicationSources, type ExternalDesignSource } from './design-source-acquisition';
import { publicationReferenceCandidates, type PublicationReferenceCandidate } from './publication-originals';

/** Project original request obligations from the same acceptance and current product impact. */
export function requestTestingScope(projectRoot: string, intake: RequestIntake | undefined, acceptance: AcceptanceSpec, acceptanceIds: readonly string[], comparison?: RequestComparison) {
  const excluded = intake?.control.exempt || intake?.control.excluded.includes('testing') || false;
  const items = collectRequestDeviceAcceptance(acceptance, acceptanceIds);
  const impacts = intake ? deriveContentImpact(projectRoot, intake, comparison).filter(item => item.verification_family === 'testing') : [];
  return { excluded, items, impacts, required: !excluded && (items.length > 0 || impacts.length > 0) };
}

export function completedDesignRunEnd(events: readonly GoalRunEvent[]): GoalRunEvent | undefined {
  return events.find(event => event.type === 'run_end' && event.status === 'COMPLETED');
}

function deliveredUserFilter(root: string, manifest: InitialDesignGoalManifest, end: GoalRunEvent, rootEvents: GoalRunEvent[],
  controls: readonly ScopeUserControlSource[]): NonNullable<Parameters<typeof readRequestIntake>[0]['relatedUserAllowed']> {
  let bindings: Set<string> | undefined;
  const signedBindings = () => {
    const { readOriginalDeliveryRuns } = require('./delivery-origin') as typeof import('./delivery-origin');
    const { filterAuthoritativeEvents } = require('./goal-runner-phase') as typeof import('./goal-runner-phase');
    const { readExecutionRequestOriginal, handbackInvocationCompleted, verifiedReadonlyReturn } =
      require('./session-execution-handoff') as typeof import('./session-execution-handoff');
    const deliveredAt = Date.parse(String(end.ts));
    const sources = new Set<string>();
    for (const run of readOriginalDeliveryRuns(root, manifest)) {
      const events = run.manifest.run_id === manifest.run_id && run.manifest.feature === manifest.feature ? rootEvents
        : filterAuthoritativeEvents(run.events).filter(event => Date.parse(String(event.ts)) <= deliveredAt);
      const runDir = path.resolve(root, run.manifest.report_dir);
      for (const event of events) {
        if (event.type !== 'agent_invoke_end' || !event.invoke_id
          || !['initial-design-expectations', 'initial-design-comparison', 'work-unit-verifier'].includes(event.phase ?? '')) continue;
        const issued = readExecutionRequestOriginal(runDir, event.invoke_id, events);
        if (!issued || issued.request.write_boundary?.executionRole !== 'verifier'
          || !handbackInvocationCompleted(runDir, issued, event, events) || !verifiedReadonlyReturn(runDir, issued, event, events)) continue;
        const segments = issued.request.context.workInput?.material.segments;
        const basis = (event.phase === 'work-unit-verifier' ? segments?.at(-1) : segments?.[1]) as { user_sources?: unknown } | undefined;
        if (Array.isArray(basis?.user_sources)) for (const item of basis.user_sources) if (typeof item === 'string') sources.add(item);
      }
    }
    return sources;
  };
  return (session, user) => {
    if (controls.some(control => control.session_ref === `${session.file}#${user.id}` && control.user?.text === user.text)) return true;
    bindings ??= signedBindings();
    const sha = 'sha256:' + crypto.createHash('sha256').update(user.text).digest('hex');
    return bindings.has(stableStringify([`native:${session.id}#${user.id}`, sha]));
  };
}

/** Canonical original Goal is an existing requirement source, never a second mutable request. */
export function readDesignGoalOrigin(root: string, reference: string) {
  root = fs.realpathSync(root);
  const file = realProjectPath(root, reference, 'original design Goal');
  const raw = JSON.parse(fs.readFileSync(file, 'utf8'));
  const { loadGoalRunManifestFromRun, isInitialDesignManifest } = require('./goal-manifest') as typeof import('./goal-manifest');
  const { assertGoalRunAttachable } = require('./goal-run-creation') as typeof import('./goal-run-creation');
  const manifest = loadGoalRunManifestFromRun(root, raw.run_id, { feature: raw.feature });
  if (!isInitialDesignManifest(manifest) || path.resolve(root, manifest.report_dir, 'manifest.json') !== path.resolve(file)) throw new Error('origin_request must locate the canonical original initial-design manifest');
  assertGoalRunAttachable(root, manifest);
  const { loadAuthoritativeEvents } = require('./goal-runner-phase') as typeof import('./goal-runner-phase');
  const { readAcceptedScopeUserControlSource } = require('./execution-scope') as typeof import('./execution-scope');
  const history = loadAuthoritativeEvents(path.resolve(root, manifest.report_dir, 'events.jsonl'));
  const delivered = completedDesignRunEnd(history);
  const events = delivered ? history.slice(0, history.indexOf(delivered)) : history;
  const controls = events.flatMap(event => {
    const control = (event as unknown as Record<string, unknown>).user_control;
    if (event.type !== 'run_start' || !control) return [];
    const source = readAcceptedScopeUserControlSource(control as ScopeUserControlSource, { feature: manifest.feature, runId: manifest.run_id });
    return source ? [source] : [];
  });
  return { manifest, reference: path.relative(root, file).replace(/\\/g, '/'), controls,
    relatedUserAllowed: delivered ? deliveredUserFilter(root, manifest, delivered, events, controls) : undefined };
}
export function applyDesignGoalControl(intake: RequestIntake, controls: readonly ScopeUserControlSource[]): RequestIntake {
  const { nativeFixedScale } = require('./request-intake') as typeof import('./request-intake');
  const { resolveDeliveryPolicy } = require('./execution-scope') as typeof import('./execution-scope');
  const control = structuredClone(intake.control);
  for (const source of controls) {
    if (source.fixed) control.fixed = nativeFixedScale(source.fixed);
    control.excluded = [...new Set([...control.excluded, ...(source.excluded ?? [])])].filter(family => !source.included?.includes(family));
    if (!control.sources.includes(source.session_ref)) control.sources.push(source.session_ref);
  }
  return { ...intake, control, policy: resolveDeliveryPolicy(intake.facts, control.fixed),
    gaps: intake.gaps };
}

export function resumeAcceptedDesignIntake(projectRoot: string, submitted: RequestIntake | undefined,
  origin: ReturnType<typeof readDesignGoalOrigin>, publicationReviewScope?: PublicationReviewReadScope): RequestIntake | undefined {
  if (!submitted || submitted.design_intent) return undefined;
  const verified = origin.controls.find(source => source.session_ref === submitted.session_ref && source.user?.id === submitted.user?.id
    && source.user.text === submitted.user.text);
  if (!verified?.user || !submitted.session_id || typeof submitted.session_ref !== 'string') return undefined;
  if (publicationReviewScope && (submitted.user_messages ?? []).some(message =>
    !origin.controls.some(source => source.user?.id === message.id && source.user.text === message.text))) {
    publicationReviewScope.sourceGaps.push('本单部分已受理原生用户原件尚不可核实。');
  }
  const { resolveDeliveryPolicy } = require('./execution-scope') as typeof import('./execution-scope');
  const facts = Object.fromEntries(Object.keys(submitted.facts).map(key => [key,
    { value: 'unknown', reason: '继续已受理的工作流选择', sources: [] }])) as unknown as RequestIntake['facts'];
  const targets = (submitted.explicit_targets ?? []).map(file => path.relative(projectRoot, realProjectPath(projectRoot, file, 'retained explicit target')).replace(/\\/g, '/'));
  const { requestTargetFingerprint } = require('./request-intake') as typeof import('./request-intake');
  return applyDesignGoalControl({
    session_ref: verified.session_ref, session_id: submitted.session_id, user: { ...verified.user, line: submitted.user.line },
    user_messages: origin.controls.flatMap((source, index) => source.user ? [{ ...source.user, line: index + 1 }] : []),
    boundary: { origin_user_id: verified.user.id, explanation: '沿原 Goal 的已受理用户来源接续', source_line: submitted.user.line },
    control: { exempt: false, scope: 'request', excluded: [], sources: [] },
    facts, policy: resolveDeliveryPolicy(facts), baseline: submitted.baseline, explicit_targets: targets, targets,
    attribution_unknown: [], content_fingerprint: requestTargetFingerprint(projectRoot, targets), gaps: [],
  }, origin.controls);
}

function list(value: unknown): string[] {
  if (value === undefined) return [];
  const values = Array.isArray(value) ? value : [value];
  if (values.some(item => typeof item !== 'string' || !item.trim())) throw new Error('request targets must be nonempty paths');
  return values as string[];
}
function atomicText(file: string, value: string): void {
  const temporary = `${file}.${process.pid}.tmp`;
  try { fs.writeFileSync(temporary, value, { flag: 'wx' }); fs.renameSync(temporary, file); }
  finally { if (fs.existsSync(temporary)) fs.unlinkSync(temporary); }
}
export type DesignPreparationWrite = (file: string, text: string) => void;
/**
 * Request files are signed inputs of the checks that read them. Live native tool state (`source_results`) stays in memory
 * and in reports. Identical bytes are not written. A failed publication or check puts back only what this call wrote.
 */
function writeRequest(file: string, request: Record<string, any>, check?: () => void, publish: DesignPreparationWrite = atomicText): void {
  const text = JSON.stringify({ ...request, intake_context: request.intake_context && { ...request.intake_context, source_results: undefined } }, null, 2) + '\n';
  const read = () => fs.existsSync(file) ? fs.readFileSync(file) : undefined;
  const bytes = Buffer.from(text), old = read(), same = old?.equals(bytes);
  try {
    if (!same) publish(file, text);
    check?.();
  } catch (error) {
    const now = read();
    // An interrupted publication leaves the beginning of `text`; any other content was not written here.
    if (!same && (now ? now.equals(bytes.subarray(0, now.length)) : old)) { if (old) fs.writeFileSync(file, old); else fs.unlinkSync(file); }
    throw error;
  }
}
/** One synchronous checker call: retain only its request/source/canonical write preimages. */
export function createDesignPreparationWrite(): { write: DesignPreparationWrite; commit(): void; rollback(): void } {
  const originals = new Map<string, Buffer | undefined>();
  let committed = false;
  return {
    write(file, value) {
      if (committed) throw new Error('design preparation already committed');
      if (!originals.has(file)) originals.set(file, fs.existsSync(file) ? fs.readFileSync(file) : undefined);
      atomicText(file, value);
    },
    commit() { committed = true; originals.clear(); },
    rollback() {
      if (committed) return;
      for (const [file, before] of [...originals].reverse()) {
        if (before) { const temporary = `${file}.${process.pid}.rollback`; fs.writeFileSync(temporary, before); fs.renameSync(temporary, file); }
        else if (fs.existsSync(file)) fs.unlinkSync(file);
      }
      originals.clear();
    },
  };
}
export function retainRequestFailures(reportDir: string, currentRequestSha?: string): void {
  for (const name of ['summary.json', 'script-report.json']) {
    const original = path.join(reportDir, name);
    if (!fs.existsSync(original)) continue;
    const bytes = fs.readFileSync(original), prior = JSON.parse(bytes.toString('utf8'));
    if (!['FAIL', 'INCOMPLETE'].includes(prior.verdict ?? prior.summary?.verdict) && (!currentRequestSha || prior.request_sha256 === currentRequestSha)) continue;
    const retained = path.join(reportDir, name.replace('.json', `.${crypto.createHash('sha256').update(bytes).digest('hex')}.json`));
    if (!fs.existsSync(retained)) fs.copyFileSync(original, retained, fs.constants.COPYFILE_EXCL);
  }
}

export interface DesignRequestOptions {
  projectRoot: string; frameworkRoot: string; blueprintId: string;
  sessionRef?: string; requestFile?: string; reportDir?: string; targets?: string[];
  requirementSources?: string[]; readonly?: boolean;
  write?: DesignPreparationWrite;
  originRequest?: string;
  externalSource?: ExternalDesignSource;
  userDeadlineAt?: string;
  publicationSources?: boolean;
  publicationReviewScope?: PublicationReviewReadScope;
}
export interface PreparedDesignRequest {
  requestFile: string; reportDir: string; intake?: RequestIntake;
  sourceRefs: string[]; currentScopeItems: CurrentScopeItem[]; originGap?: string;
  componentId?: string;
  originRequest?: string;
  userDeadlineAt?: string;
  externalSource?: ExternalDesignSource; materialSources?: string[]; formalRequirementItems?: string[];
  replacedSourceItems?: CurrentScopeItem[];
  intentOnly?: true;
  publicationSourceRefs?: string[];
  publicationReferenceCandidates?: PublicationReferenceCandidate[];
  publicationMaterialSources?: string[];
  publicationMaterialGap?: string;
  publicationUsers?: { id: string; text: string }[];
}

/** Only an existing publication obligation (or explicit fetch-only request) requires publication material recovery. */
export function publicationAcquisitionRequired(prepared: PreparedDesignRequest, intent = prepared.intake?.design_intent): boolean {
  if (!prepared.intake || prepared.intake.control.exempt) return false;
  if (intent?.source_only || intent?.publication === 'local' || intent?.publication === 'archive') return true;
  if (intent?.publication === 'none') return false;
  const { designPublicationSummary } = require('./design-publication') as typeof import('./design-publication');
  const summary = designPublicationSummary(prepared);
  return summary?.mode === 'local' || summary?.mode === 'archive';
}

/** External I/O belongs to the front door. Ordinary checks only revalidate the accepted batch. */
export async function prepareDesignRequestWithSource(options: DesignRequestOptions & {
  designIntent?: string | DesignIntentProposal;
  externalSourceTransport?: string; deadline?: string; signal?: AbortSignal;
  allowExternalAcquisition?: boolean;
}): Promise<PreparedDesignRequest> {
  if (options.publicationReviewScope) throw new Error('已受理独审范围仅可用于原请求只读查询。');
  options = { ...options, userDeadlineAt: earliestDesignDeadline(options.userDeadlineAt, options.deadline) };
  const located = prepareDesignRequest({ ...options, readonly: true });
  const managed = require('../../../agents/shared/goal-execution-signal.cjs').hasGoalExecutionSignal(process.env)
    || Boolean(process.env.MAISON_EXTENSION_ROOT);
  if (options.allowExternalAcquisition === false || managed && !options.originRequest) {
    if (options.designIntent !== undefined || options.externalSourceTransport !== undefined) throw new Error('指认须由原请求的独立 --prepare-source 受理。');
    if (located.externalSource && located.originGap) return located;
    if (located.externalSource && located.userDeadlineAt && Date.parse(located.userDeadlineAt) <= Date.now()) {
      return { ...located, originGap: '原请求硬截止已到' };
    }
    return prepareDesignRequest({ ...options, readonly: false });
  }
  const proposed = parseDesignIntent(options.designIntent);
  if (proposed && (managed || options.originRequest || !located.intake)) throw new Error('未核到独立原请求入口的真实用户消息指认。');
  const retainedRequest = proposed && fs.existsSync(located.requestFile) ? JSON.parse(fs.readFileSync(located.requestFile, 'utf8')) : undefined;
  const accepted = proposed && located.intake ? acceptDesignIntent({ ...options, intake: located.intake, proposal: proposed,
    hasPreparedOriginal: retainedRequest?.intake_context?.session_ref === located.intake.session_ref
      && retainedRequest?.intake_context?.user?.id === located.intake.user.id,
    resolveSource: quote => resolveDesignSourceSelection(options, proposed.source, quote, located.intake?.design_intent?.source),
  }) : located.intake?.design_intent;
  if (accepted?.blueprint_id !== undefined && accepted.blueprint_id !== options.blueprintId) throw new Error('本次设计意图已绑定其它蓝图。');
  checkDesignSourceTransport(options.externalSourceTransport, accepted?.source);
  const root = fs.realpathSync(options.projectRoot);
  const stable = { ...options, projectRoot: root, requestFile: path.relative(root, located.requestFile),
    reportDir: path.relative(root, located.reportDir), readonly: false };
  const sameSource = accepted?.source?.locator === located.externalSource?.locator
    && accepted?.source?.plugin_id === located.externalSource?.plugin_id;
  const refreshPublication = publicationAcquisitionRequired(located, accepted);
  if (proposed && located.intake?.design_intent && sameSource && (!located.externalSource || located.componentId)
    && !(refreshPublication && located.publicationMaterialGap)) {
    return { ...prepareDesignRequestInternal(stable, accepted), intentOnly: true };
  }
  if (located.originRequest && !options.originRequest) {
    if (proposed && !sameSource) throw new Error('本单已进入原 Goal，由其协调器准备变更的外部来源；沿原 Goal 续办。');
    return prepareDesignRequestInternal(stable, accepted);
  }
  if (!accepted?.source || !located.intake) return prepareDesignRequestInternal(stable, accepted);
  const intake = { ...located.intake, design_intent: accepted };
  const externalSource = await acquireExternalDesignSource({ ...located, intake, projectRoot: root, frameworkRoot: options.frameworkRoot, blueprintId: options.blueprintId }, {
    retained: located.externalSource, deadline: located.userDeadlineAt, signal: options.signal, refreshPublication,
    persist: source => { prepareDesignRequestInternal({ ...stable, write: undefined, externalSource: source }, accepted); },
  });
  const prepared = prepareDesignRequestInternal({ ...stable, write: undefined, externalSource }, accepted);
  // A publication-only recovery keeps the already bound design source. The
  // direct front door must not prepare an existing canonical blueprint again.
  if (refreshPublication && sameSource && located.publicationMaterialGap && located.componentId
    && externalSource?.materialization === located.externalSource?.materialization
    && externalSource?.materialization_sha256 === located.externalSource?.materialization_sha256) prepared.intentOnly = true;
  return prepared.userDeadlineAt && Date.parse(prepared.userDeadlineAt) <= Date.now() && !prepared.originGap
    ? { ...prepared, originGap: '原请求硬截止已到' } : prepared;
}

function earliestDesignDeadline(...values: unknown[]): string | undefined {
  return values.map(parseUserDeadlineAt).filter((value): value is string => value !== undefined).sort()[0];
}

/** Same request carrier, genuine design subject; no verification phase or Feature is invented. */
export function prepareDesignRequest(options: DesignRequestOptions): PreparedDesignRequest {
  return prepareDesignRequestInternal(options);
}

function prepareDesignRequestInternal(options: DesignRequestOptions, accepted?: AcceptedDesignIntent): PreparedDesignRequest {
  const root = fs.realpathSync(options.projectRoot);
  if (options.publicationReviewScope && !options.readonly) throw new Error('已受理独审范围仅可用于原请求只读查询。');
  const existingFile = options.requestFile ? realProjectPath(root, options.requestFile, 'design request') : undefined;
  let previous = existingFile && fs.existsSync(existingFile) ? JSON.parse(fs.readFileSync(existingFile, 'utf8')) as Record<string, unknown> : undefined;
  const publish = options.write ?? atomicText;
  let origin = options.originRequest || typeof previous?.origin_request === 'string'
    ? readDesignGoalOrigin(root, options.originRequest ?? String(previous!.origin_request)) : undefined;
  if (previous && previous.phase !== 'component-design') throw new Error('design source must be the original component-design request');
  let readonlyIntake: RequestIntake | undefined;
  if (previous && options.readonly) {
    const { prepareRequestInput } = require('./capability-resolution-entry-input') as typeof import('./capability-resolution-entry-input');
    const parsed = prepareRequestInput({ projectRoot: root, frameworkRoot: options.frameworkRoot, phase: 'component-design', requestFile: path.relative(root, existingFile!),
      reportDir: options.reportDir ?? path.relative(root, path.dirname(existingFile!)), publicationReviewScope: options.publicationReviewScope });
    if (options.sessionRef === undefined && options.targets === undefined) readonlyIntake = parsed.intake_context;
  }
  const sessionRef = options.sessionRef ?? (previous?.intake_context as RequestIntake | undefined)?.session_ref;
  const location = origin && !sessionRef ? {} : resolveRequestSessionReference(sessionRef, root);
  let intake: RequestIntake | undefined, originGap = location.gap;
  if (location.sessionRef) try {
    intake = readonlyIntake?.session_ref === location.sessionRef ? readonlyIntake : readRequestIntake({ projectRoot: root, frameworkRoot: options.frameworkRoot, sessionRef: location.sessionRef,
      explicitTargets: options.targets ?? (previous?.intake_context as RequestIntake | undefined)?.explicit_targets ?? (!previous?.intake_context ? (previous?.targets as { files?: string[] } | undefined)?.files : undefined),
      previous: previous?.intake_context as RequestIntake | undefined, relatedUserAllowed: origin?.relatedUserAllowed,
      publicationReviewScope: options.publicationReviewScope });
  } catch (error) { originGap = String(error); }
  const fallbackId = crypto.createHash('sha256').update(options.blueprintId).digest('hex').slice(0, 16);
  const requestedDir = options.reportDir ?? (existingFile ? path.relative(root, path.dirname(existingFile)) : `doc/reports/request/${origin ? 'goal-' + crypto.createHash('sha256').update(origin.reference).digest('hex').slice(0, 16) : intake ? intakeIdentity(intake) : 'unverified-' + fallbackId}/component-design`);
  const reportDir = standaloneReportDir(root, options.frameworkRoot, requestedDir);
  const requestFile = existingFile ?? realProjectPath(root, path.relative(root, path.join(reportDir, 'request.json')), 'design request');
  if (!previous && fs.existsSync(requestFile)) {
    previous = JSON.parse(fs.readFileSync(requestFile, 'utf8')) as Record<string, unknown>;
    if (previous.phase !== 'component-design') throw new Error('design request path belongs to another subject');
    const retained = previous.intake_context as RequestIntake | undefined;
    if (retained && !intake) throw new Error('existing design request origin cannot be replaced by an unverified request');
    if (intake && retained) {
      intake = readRequestIntake({ projectRoot: root, frameworkRoot: options.frameworkRoot, sessionRef: intake.session_ref,
        explicitTargets: options.targets ?? retained.explicit_targets,
         previous: retained, relatedUserAllowed: origin?.relatedUserAllowed, publicationReviewScope: options.publicationReviewScope });
    }
  }
  if (!origin && typeof previous?.origin_request === 'string') origin = readDesignGoalOrigin(root, previous.origin_request);
  if (origin && previous?.origin_request && previous.origin_request !== origin.reference) throw new Error('design request belongs to another original Goal');
  if (origin && !intake) {
    intake = resumeAcceptedDesignIntake(root, previous?.intake_context as RequestIntake | undefined, origin, options.publicationReviewScope);
    if (intake || !location.sessionRef && !previous?.intake_context && !options.externalSource) originGap = undefined;
  } else if (intake && origin) intake = applyDesignGoalControl(intake, origin.controls);
  if (intake && accepted) intake = { ...intake, design_intent: accepted };
  const userDeadlineAt = earliestDesignDeadline(previous?.user_deadline_at, options.userDeadlineAt, origin?.manifest.user_deadline_at);
  const retained = previous?.intake_context as RequestIntake | undefined;
  const retainedIntentUnverified = Boolean(retained?.design_intent && !intake);
  if (retainedIntentUnverified) options = { ...options, readonly: true };
  if (intake?.policy.selected === 'unknown' && previous?.blueprint && retained?.policy.blueprint === 'compact'
    && !Object.values(intake.facts).some(fact => fact.value === 'unknown' && fact.sources.length)
    && retained.session_id === intake.session_id && retained.user.id === intake.user.id) {
    intake = { ...intake, policy: { ...intake.policy, selected: 'small', blueprint: 'compact' } };
  }
  const sourceRefs: string[] = [];
  const sourceGaps: string[] = [...options.publicationReviewScope?.sourceGaps ?? []];
  if (retainedIntentUnverified) sourceGaps.push(`已受理意图的原生用户原件暂不可核，保留原请求：${originGap ?? '原话不可用'}`);
  const nativeUsers = intake ? intake.user_messages ?? [intake.user] : [];
  const nativeSourceName = (message: RequestIntake['user']) => `user-${crypto.createHash('sha256').update(message.id + '\n' + message.text).digest('hex').slice(0, 24)}.txt`;
  const externalSource = options.externalSource ?? readExternalDesignSource(previous?.external_source);
  const canonicalBlueprint = componentBlueprintPath(root, options.blueprintId);
  const designTargetPath = path.relative(root, canonicalBlueprint).replace(/\\/g, '/');
  if (intake?.design_intent && intake.design_intent.blueprint_id !== options.blueprintId
    || externalSource && previous?.design_target && previous.design_target !== designTargetPath) {
    throw new Error('本次取材已绑定其它蓝图，须用原请求的蓝图地址');
  }
  let verifiedExternal: ReturnType<typeof verifyExternalDesignSource> | undefined;
  let publicationMaterialGap: string | undefined;
  const externalContext = { projectRoot: root, frameworkRoot: options.frameworkRoot, blueprintId: options.blueprintId, requestFile, reportDir, intake };
  if (externalSource) try {
    verifiedExternal = verifyExternalDesignSource(externalContext, externalSource);
  } catch (error) { sourceGaps.push((error as Error).message); }
  if (externalSource && verifiedExternal) try {
    verifyExternalPublicationSources(externalContext, externalSource);
  } catch (error) {
    publicationMaterialGap = [(error as Error).message, externalSource.waiting?.reason, externalSource.waiting?.unlock_condition].filter(Boolean).join('；');
  }
  if (intake && verifiedExternal && !intake.control.fixed && !hasCurrentSourceJudgments(intake, externalSource!, verifiedExternal)) {
    const { resolveDeliveryPolicy } = require('./execution-scope') as typeof import('./execution-scope');
    const facts = Object.fromEntries(Object.keys(intake.facts).map(key => [key,
      { value: 'unknown', reason: '需沿当前取材批次核实', sources: [] }])) as unknown as RequestIntake['facts'];
    intake = { ...intake, facts, policy: resolveDeliveryPolicy(facts) };
  }
  const declared = options.requirementSources ?? previous?.requirement_sources as string[] | undefined
    ?? (origin ? origin.manifest.requirement_source_files?.length ? origin.manifest.requirement_source_files
      : externalSource ? undefined : [origin.reference + '#requirement'] : undefined);
  const correctedId = intake?.design_intent?.evidence.user_id;
  const correction = nativeUsers.find(message => message.id === correctedId && message.id !== intake?.user.id);
  const correctionName = correction && nativeSourceName(correction);
  if (declared?.length) for (const source of declared) {
    const [sourcePath, ...fragment] = source.split('#');
    const file = realProjectPath(root, sourcePath, 'requirement source');
    const relative = path.relative(root, file).replace(/\\/g, '/') + (fragment.length ? '#' + fragment.join('#') : '');
    if (options.publicationReviewScope && !origin && !isInsideReport(reportDir, file)
      && nativeUsers.some(message => path.basename(file) === nativeSourceName(message))) throw new Error('本单已受理的稳定用户原文不属于当前原请求目录。');
    const generated = isInsideReport(reportDir, file) && path.basename(file).startsWith('user-');
    if (generated && path.basename(file) === correctionName) continue;
    const nativeInput = generated ? nativeUsers.find(message => path.basename(file) === nativeSourceName(message)) : undefined;
    if (!options.readonly && nativeInput && !fs.existsSync(file)) { fs.mkdirSync(path.dirname(file), { recursive: true }); publish(file, nativeInput.text); }
    if (!fs.existsSync(file) || !fs.statSync(file).isFile()) { sourceGaps.push(`需求原始输入尚不可读：${relative}`); continue; }
    if (!options.readonly && nativeInput && fs.readFileSync(file, 'utf8') !== nativeInput.text) publish(file, nativeInput.text);
    if (generated && intake && !nativeUsers.some(message => fs.readFileSync(file, 'utf8') === message.text)) sourceGaps.push(`稳定原文与已核user不一致：${relative}`);
    else if (!generated && intake && (!origin && !previous || externalSource) && !nativeUsers.some(user => user.text.replace(/\\/g, '/').includes(relative))) {
      sourceGaps.push(`需求文件未由本请求真实用户指向：${relative}`);
    }
    sourceRefs.push(relative);
  }
  // Preserve exact, immutable native input bytes; later user corrections add their own input,
  // whereas changing facts/targets never rewrites the requirement or hashes mutable request JSON.
  const knownUsers = new Set(retained?.design_intent ? (retained.user_messages ?? []).map(user => user.id) : []);
  const retainedInlineNames = new Set(sourceRefs.map(source => path.posix.basename(source)));
  const businessUsers = nativeUsers.filter(message => message.id === intake?.user.id || message.id !== correctedId
    && (!knownUsers.has(message.id) || retainedInlineNames.has(nativeSourceName(message))));
  const inlineUsers = externalSource ? businessUsers
    : origin ? [] : sourceRefs.length ? businessUsers.filter(message => message.id !== intake?.user.id) : businessUsers;
  for (const message of inlineUsers) {
    const name = nativeSourceName(message);
    const source = realProjectPath(root, path.relative(root, path.join(reportDir, name)), 'native user input');
    if (!options.readonly) { fs.mkdirSync(reportDir, { recursive: true }); if (!fs.existsSync(source) || fs.readFileSync(source, 'utf8') !== message.text) publish(source, message.text); }
    if (!fs.existsSync(source)) sourceGaps.push('稳定原文尚未准备；在同一check调用中准备来源后重验');
    else if (fs.readFileSync(source, 'utf8') !== message.text) sourceGaps.push('稳定原文被改变，应由同writer按真实user原件恢复');
    const relative = path.relative(root, source).replace(/\\/g, '/');
    if (!sourceRefs.includes(relative)) sourceRefs.push(relative);
  }
  // Publication may need a genuine supplemental business decision even when the
  // normal design source projector excludes a publication-control correction.
  // Use the same immutable user material, without changing design traceability.
  const publicationUsers = [...nativeUsers];
  const evidence = intake?.design_intent?.evidence;
  if (evidence && !publicationUsers.some(user => user.id === evidence.user_id)) {
    publicationUsers.push({ id: evidence.user_id, text: evidence.quote, line: 0 });
  }
  for (const control of origin?.controls ?? []) if (control.user && !publicationUsers.some(user => user.id === control.user!.id)) {
    publicationUsers.push({ ...control.user, line: 0 });
  }
  const publicationSourceRefs: string[] = [];
  const writePublicationSources = !options.readonly && (options.publicationSources
    || intake?.design_intent?.publication === 'local' || intake?.design_intent?.publication === 'archive');
  for (const message of publicationUsers) {
    let controlText = message.text;
    for (const token of [options.blueprintId, externalSource?.locator, intake?.user.id].filter((value): value is string => Boolean(value))) {
      controlText = controlText.split(token).join('');
    }
    controlText = controlText.replace(/\b(?:[A-Z]+-\d+|v\d+|SHA-256|Story|[0-9a-f]{64})\b/gi, '')
      .replace(/[\s“”「」"'`，。！？、：；.,;:!?]/g, '');
    const controlOnly = message.id !== intake?.user.id && /^(?:继续|接续|恢复|暂停|取消|撤回|批准|确认|同意|授权|不同意|不再|不用|无需|不需要|不要|本单|本次|原请求|原|现有|请|的|仍需|只|按|特别简单|小型|中型|复杂|处理|归档|上传|送审|回传|远端|正文|覆盖|版本|摘要|基线|施工|开工|开发|等待|并行|不影响|已完成|保持|不变|范围|和|为|用|取|我|可|以|但|第三方|产品|已|先|后|才|允许)+$/u.test(controlText);
    if (controlOnly) continue;
    const file = realProjectPath(root, path.relative(root, path.join(reportDir, nativeSourceName(message))), 'publication native user input');
    if (writePublicationSources) {
      fs.mkdirSync(reportDir, { recursive: true });
      if (!fs.existsSync(file) || fs.readFileSync(file, 'utf8') !== message.text) publish(file, message.text);
    }
    publicationSourceRefs.push(path.relative(root, file).replace(/\\/g, '/'));
    if (previous && writePublicationSources && (!fs.existsSync(file) || fs.readFileSync(file, 'utf8') !== message.text)) {
      sourceGaps.push('本单出版业务原话尚不可读。');
    }
  }
  if (sourceGaps.length) originGap = sourceGaps.join('；');
  const localItems = prepareBlueprintSourceItems(root, sourceRefs, intake?.user.at
    ?? (verifiedExternal ? String(verifiedExternal.items[0].provenance.observed_at) : new Date().toISOString()));
  if (verifiedExternal?.items.some(item => localItems.some(local => item.item_id === local.item_id))) throw new Error('物化条目 ID 与本请求本地来源冲突');
  if (!options.readonly) {
    fs.mkdirSync(reportDir, { recursive: true });
    const namedByUser = nativeUsers.some(user => user.text.replace(/\\/g, '/').includes(designTargetPath));
    const designTarget = previous?.design_target ?? (intake?.design_intent || externalSource || namedByUser || !fs.existsSync(canonicalBlueprint) ? designTargetPath : undefined);
    const raw = { schema_version: '1.0', phase: 'component-design', requested_result: origin?.manifest.requirement ?? intake?.user.text ?? '设计原请求来源未核',
      targets: { files: intake?.targets ?? options.targets ?? [], tests: [] }, baseline: previous?.baseline ?? { head: 'WORKTREE' },
      inputs: {}, allowed_test_writes: [], requirement_sources: sourceRefs, ...(designTarget ? { design_target: designTarget } : {}), ...(origin ? { origin_request: origin.reference } : {}),
      ...(externalSource ? { external_source: externalSource } : {}),
      ...(userDeadlineAt ? { user_deadline_at: userDeadlineAt } : {}),
      ...(intake ? { intake_context: intake } : origin && !originGap ? {} : { origin_gap: originGap ?? '原生用户来源未核' }),
      ...(previous?.blueprint ? { blueprint: previous.blueprint } : {}) };
    const { prepareRequestInput } = require('./capability-resolution-entry-input') as typeof import('./capability-resolution-entry-input');
    writeRequest(requestFile, raw, () => prepareRequestInput({ projectRoot: root, frameworkRoot: options.frameworkRoot, phase: 'component-design',
      requestFile: path.relative(root, requestFile), reportDir: path.relative(root, reportDir) }), publish);
  } else if (!previous) originGap = originGap ?? '原component-design request尚不存在';
  const items = [...verifiedExternal?.items ?? [], ...localItems];
  return { requestFile, reportDir, intake, sourceRefs: [...new Set([...verifiedExternal?.items.map(item => item.source_ref) ?? [], ...sourceRefs])], publicationSourceRefs,
    publicationReferenceCandidates: publicationReferenceCandidates(root, publicationUsers, intake),
    ...(externalSource?.publication_sources ? { publicationMaterialSources: externalSource.publication_sources.map(item => item.path) } : {}),
    ...(publicationMaterialGap ? { publicationMaterialGap } : {}),
    publicationUsers: publicationUsers.map(({ id, text }) => ({ id, text })),
    currentScopeItems: items, ...(originGap ? { originGap } : {}), ...(origin ? { originRequest: origin.reference } : {}),
    ...(userDeadlineAt ? { userDeadlineAt } : {}),
    ...(externalSource ? { externalSource } : {}),
    ...(verifiedExternal ? { componentId: verifiedExternal.componentId, materialSources: verifiedExternal.materialSources, formalRequirementItems: verifiedExternal.formalItems,
      replacedSourceItems: replacedMaterializationItems(externalContext, externalSource!) } : {}) };
}

function hasCurrentSourceJudgments(intake: RequestIntake, source: ExternalDesignSource, material: NonNullable<ReturnType<typeof verifyExternalDesignSource>>): boolean {
  const references = new Set([source.materialization, ...material.materialSources, ...material.items.map(item => item.source_ref.split('#', 1)[0])]);
  const judgments = Object.values(intake.facts);
  return judgments.every(fact => !fact.reason.endsWith('尚无带来源的调研判断'))
    && judgments.some(fact => fact.sources.some((file: string) => references.has(file)));
}
function isInsideReport(root: string, file: string): boolean { const relative = path.relative(root, file); return relative !== '..' && !relative.startsWith('..' + path.sep) && !path.isAbsolute(relative); }

/** Publish only an actually validated blueprint identity into the existing design request. */
export function bindDesignRequestBlueprint(options: { projectRoot: string; frameworkRoot: string; requestFile: string; blueprintId: string; acceptanceIds?: string[]; write?: DesignPreparationWrite }): PreparedRequest['blueprint'] {
  const prepared = prepareDesignRequest({ ...options, readonly: true });
  if (!prepared.intake || prepared.originGap) throw new Error(`blueprint binding source is unverified: ${prepared.originGap ?? 'native intake missing'}`);
  const { loadCanonicalBlueprint, resolveComponentBlueprintRef } = require('./component-blueprint-path') as typeof import('./component-blueprint-path');
  const { selectBlueprintRequestContent } = require('./blueprint-skill-projection') as typeof import('./blueprint-skill-projection');
  const loaded = loadCanonicalBlueprint(options.projectRoot, options.blueprintId);
  const blueprint = loaded.blueprint;
  const ref = { artifact: 'component-blueprint@1' as const, component_id: String(blueprint.component_id), blueprint_id: options.blueprintId,
    revision: Number(blueprint.revision), source_fingerprint: String(blueprint.source_fingerprint), artifact_sha256: loaded.artifactSha256,
    target: { kind: 'blueprint' as const, id: options.blueprintId } };
  resolveComponentBlueprintRef(options.projectRoot, ref, loaded, { requestIntake: prepared.intake, requestSourceItems: prepared.currentScopeItems,
    requestExternalSource: !!prepared.externalSource });
  const content = selectBlueprintRequestContent(blueprint);
  const criteria = (content.acceptance?.criteria ?? []) as Array<{ id?: string }>;
  const available = criteria.map(criterion => criterion.id).filter((id): id is string => typeof id === 'string');
  const raw = JSON.parse(fs.readFileSync(prepared.requestFile, 'utf8'));
  const ids = options.acceptanceIds ?? available;
  if (!ids.length || ids.some(id => !available.includes(id))) throw new Error('blueprint request must bind actual acceptance IDs');
  const binding = { ref, acceptance_ids: [...new Set(ids)] };
  if (JSON.stringify(raw.blueprint) !== JSON.stringify(binding)) {
    writeRequest(prepared.requestFile, { ...raw, blueprint: binding }, undefined, options.write);
  }
  return binding;
}

/** Only the original request JSON persists intake; no entry ticket, Feature or external state. */
export function prepareAutomaticRequest(projectRoot: string, frameworkRoot: string, args: Record<string, unknown>, design?: { requestFile: string; blueprint?: PreparedRequest['blueprint']; sourceRefs: string[]; intake?: RequestIntake; requestedResult?: string; baseline?: RequestComparison }): { requestFile: string; reportDir: string } {
  if (!['review', 'ut', 'testing'].includes(String(args.phase))) throw new Error('automatic request supports review/ut/testing');
  const requestedInputs = {
    ...(typeof args.cases === 'string' ? { cases: args.cases } : {}),
    ...(args.phase === 'testing' && typeof args['test-plan'] === 'string' ? { test_plan: args['test-plan'] } : {}),
  };
  const targets = list(args.target);
  const location = resolveRequestSessionReference(typeof args['session-ref'] === 'string' ? args['session-ref'] : undefined, projectRoot);
  let intake: RequestIntake | undefined;
  let sourceGap = location.gap;
  if (location.sessionRef) try { intake = readRequestIntake({ projectRoot, frameworkRoot, sessionRef: location.sessionRef,
    explicitTargets: targets.length ? [...(design?.intake?.explicit_targets ?? []), ...targets] : design?.intake?.explicit_targets, previous: design?.intake }); }
  catch (error) { sourceGap = String(error); }
  if (!intake && design?.intake && !targets.length) intake = design.intake;
  if (!intake) {
    if (!targets.length && !list(args['test-target']).length) throw new Error('自动request需要原生 --session-ref 或局部显式 --target/--test-target；来源未核不能签完整通过');
    const phase = String(args.phase);
    const id = crypto.createHash('sha256').update(JSON.stringify([targets, list(args['test-target'])])).digest('hex').slice(0, 16);
    const reportDir = standaloneReportDir(projectRoot, frameworkRoot, typeof args['report-dir'] === 'string' ? args['report-dir'] : `doc/reports/request/local-${id}/${phase}`, { phase });
    fs.mkdirSync(reportDir, { recursive: true });
    const file = realProjectPath(projectRoot, path.relative(projectRoot, path.join(reportDir, 'request.json')), 'local request');
    const request = { schema_version: '1.0', phase, requested_result: '仅验证本次显式目标；原生用户来源、档位和完整diff归属未核',
      targets: { files: targets, tests: list(args['test-target']) }, baseline: { head: 'WORKTREE' },
      inputs: requestedInputs, allowed_test_writes: list(args['allow-test-write']),
      origin_gap: `${sourceGap ?? '客户端没有可消费的原生原件'}：结论仅覆盖显式局部目标` };
    if (fs.existsSync(file)) {
      const old = JSON.parse(fs.readFileSync(file, 'utf8'));
      if (!old.origin_gap || JSON.stringify(old.targets) !== JSON.stringify(request.targets)) throw new Error('报告目录不属于相同的局部显式目标');
    }
    const { prepareExplicitRequest } = require('./capability-resolution-entry-input') as typeof import('./capability-resolution-entry-input');
    writeRequest(file, request, () => prepareExplicitRequest({ projectRoot, frameworkRoot, phase,
      requestFile: path.relative(projectRoot, file), reportDir: path.relative(projectRoot, reportDir) }));
    return { requestFile: path.relative(projectRoot, file).replace(/\\/g, '/'), reportDir: path.relative(projectRoot, reportDir).replace(/\\/g, '/') };
  }
  const phase = String(args.phase);
  const reportDir = standaloneReportDir(projectRoot, frameworkRoot, typeof args['report-dir'] === 'string' ? args['report-dir'] : `doc/reports/request/${intakeIdentity(intake)}/${phase}`,
    design ? { feature: designRequestOwner(design.requestFile), phase } : undefined);
  const file = realProjectPath(projectRoot, path.relative(projectRoot, path.join(reportDir, 'request.json')), 'automatic request');
  let previous: Record<string, unknown> | undefined;
  if (fs.existsSync(file)) {
    previous = JSON.parse(fs.readFileSync(file, 'utf8'));
    if (!previous?.intake_context) throw new Error('自动request路径已有其它文件，不能覆盖');
    const retained = previous.intake_context as RequestIntake;
    if (design?.intake) {
      if (retained.session_id !== intake.session_id || retained.user.id !== intake.user.id) throw new Error('原request不属于本次定位的真实用户请求');
    } else intake = readRequestIntake({ projectRoot, frameworkRoot, sessionRef: intake.session_ref,
      explicitTargets: targets.length ? targets : undefined, previous: retained });
  }
  if (design?.intake) intake = { ...intake, control: design.intake.control, policy: design.intake.policy };
  // Preserve the persisted legacy carrier until a new stage result actually needs it to be rewritten.
  if (previous && design && !targets.length && !Object.keys(requestedInputs).length && !list(args['test-target']).length && !list(args['allow-test-write']).length
    && JSON.stringify(previous.blueprint) === JSON.stringify(design.blueprint)
    && previous.origin_request === path.relative(projectRoot, design.requestFile).replace(/\\/g, '/')) {
    return { requestFile: path.relative(projectRoot, file).replace(/\\/g, '/'), reportDir: path.relative(projectRoot, reportDir).replace(/\\/g, '/') };
  }
  if (intake.control.excluded.includes(phase)) throw new Error(`用户已明确排除${phase}，保留未执行，不以能力调用重加验证`);
  if (phase === 'testing' && intake.control.exempt) throw new Error('本请求已明确豁免 Maison，未执行设备测试');
  const normalize = (files: string[]) => files.map(file => path.relative(projectRoot, realProjectPath(projectRoot, file, 'test target')).replace(/\\/g, '/'));
  const originalTargets = previous?.targets as { tests?: string[] } | undefined;
  const requestedTests = list(args['test-target']);
  const allowed = normalize(list(args['allow-test-write']).length ? list(args['allow-test-write']) : (previous?.allowed_test_writes as string[] | undefined) ?? []);
  const tests = [...new Set(normalize(requestedTests.length ? requestedTests : originalTargets?.tests ?? []))];
  if (phase === 'ut' && !tests.length && allowed.length) {
    const profile = loadResolvedProfile(projectRoot, loadFrameworkConfig(projectRoot), frameworkRoot);
    const inferred = dispatchRequestTargetProbe(profile, phase, projectRoot, [], allowed, true);
    tests.push(...(inferred.caseFiles ?? allowed));
  }
  const testSet = new Set([...tests, ...allowed]);
  const request = {
    schema_version: '1.0', phase, requested_result: design?.requestedResult ?? intake.user.text,
    targets: { files: intake.targets.filter(file => !testSet.has(file)), tests },
    baseline: previous?.baseline ?? design?.baseline ?? { head: 'WORKTREE' },
    inputs: {
      ...(phase === 'testing' && design?.blueprint ? { test_plan: path.relative(projectRoot, path.join(reportDir, 'test-plan.hylyre.md')).replace(/\\/g, '/') } : {}),
      ...((previous?.inputs as Record<string, string> | undefined) ?? {}), ...requestedInputs,
    },
    allowed_test_writes: allowed,
    intake_context: intake,
    ...(design ? { origin_request: path.relative(projectRoot, design.requestFile).replace(/\\/g, '/'), blueprint: design.blueprint, requirement_sources: design.sourceRefs } : {}),
  };
  // Check path/write/baseline/carrier rules before publishing the derived request.
  const { prepareExplicitRequest } = require('./capability-resolution-entry-input') as typeof import('./capability-resolution-entry-input');
  fs.mkdirSync(reportDir, { recursive: true });
  writeRequest(file, request, () => prepareExplicitRequest({ projectRoot, frameworkRoot, phase, requestFile: path.relative(projectRoot, file),
    reportDir: path.relative(projectRoot, reportDir), allowPlannedTargets: args['prepare-request'] === true }));
  return { requestFile: path.relative(projectRoot, file).replace(/\\/g, '/'), reportDir: path.relative(projectRoot, reportDir).replace(/\\/g, '/') };
}

/** Resolve a tool process back to the concrete work unit and the authorized start record. */
export function readManagedVerificationTool(projectRoot: string, frameworkRoot: string, originFile: string, reportDir: string | undefined, operation: string) {
  const locator = process.env.MAISON_WORK_UNIT_TOOL;
  if (!locator) return;
  const { feature, runId, invokeId } = JSON.parse(locator);
  if (typeof feature !== 'string' || typeof runId !== 'string' || typeof invokeId !== 'string' || !/^[\w.-]+$/.test(invokeId)) {
    throw new Error('受管专项工具身份不完整。');
  }
  const { loadGoalRunManifestFromRun } = require('./goal-manifest') as typeof import('./goal-manifest');
  const { originalDeliveryForManifest } = require('./delivery-origin') as typeof import('./delivery-origin');
  const { initialDesignRequestOptions } = require('./initial-design-delivery') as typeof import('./initial-design-delivery');
  const { workUnitToolDir, workUnitToolCurrent } = require('./work-unit-tools') as typeof import('./work-unit-tools');
  const { loadAuthoritativeEvents } = require('./goal-runner-phase') as typeof import('./goal-runner-phase');
  const { captureWorkUnitCandidate } = require('./work-unit-completion') as typeof import('./work-unit-completion');
  const manifest = loadGoalRunManifestFromRun(projectRoot, runId, { feature });
  const origin = originalDeliveryForManifest(projectRoot, manifest);
  if (!origin || path.resolve(projectRoot, initialDesignRequestOptions(projectRoot, frameworkRoot, origin).requestFile) !== path.resolve(projectRoot, originFile)
    || !reportDir || path.resolve(projectRoot, reportDir) !== workUnitToolDir(projectRoot, feature, runId, operation, invokeId)) {
    throw new Error('受管专项必须绑定同一原请求及本次独立工具报告目录。');
  }
  const runDir = path.resolve(projectRoot, manifest.report_dir);
  const events = loadAuthoritativeEvents(path.join(runDir, 'events.jsonl'));
  const started = events.find(event => event.type === 'harness_start' && event.invoke_id === invokeId && event.phase === operation
    && event.work_unit_evidence_tool === operation);
  const candidate = started?.candidate_sha256;
  const subject = started && 'work_unit_subject' in started ? started.work_unit_subject as ToolSubject : undefined;
  if (!candidate || !subject?.origin_request || path.resolve(projectRoot, subject.origin_request) !== path.resolve(projectRoot, originFile)
    || events.some(event => event.type === 'harness_end' && event.invoke_id === invokeId)
    || candidate !== captureWorkUnitCandidate(projectRoot, feature, runId)) {
    throw new Error('本次专项工具启动原件、原请求或候选已失配。');
  }
  const { assertFencedOwner } = require('./goal-run-control') as typeof import('./goal-run-control');
  if (typeof started?.owner_id !== 'string' || typeof started.owner_epoch !== 'number') throw new Error('本次专项工具缺少实际签发 owner。');
  assertFencedOwner(runDir, { run_id: runId, owner_id: started.owner_id, epoch: started.owner_epoch }, '当前专项工具来源');
  const selectedPlan = operation === 'testing' && (subject.selection?.device_plan?.length
    ? path.resolve(projectRoot, reportDir, 'independent-test-plan.md')
    : subject.selection?.test_plan && path.resolve(projectRoot, subject.selection.test_plan));
  const devicePlan = selectedPlan ? subject.inputs?.find(file => /^[a-f0-9]{64}$/.test(file.sha256)
    && path.relative(selectedPlan, path.resolve(projectRoot, file.path)) === '') : undefined;
  const normalize = (files: string[]) => [...new Set(files.map(file => path.relative(projectRoot, realProjectPath(projectRoot, file, '受管专项文件')).split(path.sep).join('/')))].sort();
  const testingInputs = operation === 'testing' ? subject.execution_inputs?.sha256 : undefined;
  const currentCompile = [...events].reverse().find(event => event.type === 'harness_end' && event.candidate_sha256 === candidate
    && event.work_unit_tool_result?.operation === 'compile' && event.work_unit_tool_result.successful
    && event.work_unit_tool_result.binding?.artifacts?.length
    && (!testingInputs || event.work_unit_tool_result.binding.execution_sha256 === testingInputs)
    && workUnitToolCurrent(projectRoot, frameworkRoot, event.work_unit_tool_result));
  const compile = currentCompile?.work_unit_tool_result?.evidence.find(file => path.basename(file.path) === 'compile-report.json');
  return { feature, origin, changeUnitFeature: manifest.delivery_origin ? manifest.feature : undefined, targets: normalize(subject.targets), installedTarget: subject.installed_target,
    tests: normalize(subject.tests), devicePlan, sourceInstallTarget: subject.source_install_target,
    ...(compile ? { compileReport: path.resolve(projectRoot, compile.path) } : {}) };
}

interface DesignVerificationRequest {
  file: string;
  source: PreparedDesignRequest;
  intake?: RequestIntake;
  managed?: ReturnType<typeof readManagedVerificationTool>;
  binding?: PreparedRequest['blueprint'];
  blueprint?: BlueprintRecord;
  acceptance?: AcceptanceSpec;
  targets: string[];
  baseline: PreparedRequest['baseline'];
  requestedResult: string;
}

/**
 * The current canonical design as a request binding, reading only what a tool reads: identity, the CU's own binding and
 * the acceptance; the whole design is not re-validated here (plan 0dad87e7 §3.2b).
 */
export function currentDesignBinding(projectRoot: string, blueprintId: string, changeUnitFeature?: string): {
  binding: NonNullable<PreparedRequest['blueprint']>; blueprint: BlueprintRecord; acceptance?: AcceptanceSpec;
} {
  const { currentComponentBlueprintRef, loadCanonicalBlueprint, resolveComponentBlueprintRefFromLoaded } = require('./component-blueprint-path') as typeof import('./component-blueprint-path');
  const { loadCanonicalChangeUnit, asChangeUnitArtifact, parseChangeUnitFeatureId } = require('./change-unit-path') as typeof import('./change-unit-path');
  const { readBlueprintToolContent } = require('./blueprint-skill-projection') as typeof import('./blueprint-skill-projection');
  const loaded = loadCanonicalBlueprint(projectRoot, blueprintId);
  const unit = changeUnitFeature ? parseChangeUnitFeatureId(changeUnitFeature) : undefined;
  const cu = unit && asChangeUnitArtifact(loadCanonicalChangeUnit(projectRoot, unit.blueprintId, unit.changeUnitId).changeUnit);
  if (cu) resolveComponentBlueprintRefFromLoaded(loaded, currentComponentBlueprintRef(loaded, cu.component_blueprint_ref));
  const acceptance = readBlueprintToolContent(loaded.blueprint, cu || undefined).acceptance as unknown as AcceptanceSpec | undefined;
  const ref = { artifact: 'component-blueprint@1' as const, component_id: String(loaded.blueprint.component_id), blueprint_id: blueprintId,
    revision: Number(loaded.blueprint.revision), source_fingerprint: String(loaded.blueprint.source_fingerprint), artifact_sha256: loaded.artifactSha256,
    target: { kind: 'blueprint' as const, id: blueprintId } };
  return { binding: { ref, acceptance_ids: acceptance?.criteria?.map(item => item.id) ?? [] }, blueprint: loaded.blueprint, acceptance };
}

/** Reopen the verified original subject without writing a new request. */
export function readDesignVerificationRequest(projectRoot: string, frameworkRoot: string, requestFile: string,
  options?: { phase?: string; targets?: string[]; compile?: boolean; reportDir?: string;
    author?: ReturnType<typeof import('./managed-goal-invocation').activeManagedAuthor> }): DesignVerificationRequest {
  const file = realProjectPath(projectRoot, requestFile, 'design request');
  const raw = JSON.parse(fs.readFileSync(file, 'utf8'));
  if (raw.phase !== 'component-design') throw new Error('original component-design request is required');
  const originalGoal = raw.origin_request ? readDesignGoalOrigin(projectRoot, raw.origin_request) : undefined;
  const blueprintId = raw.blueprint?.ref.blueprint_id ?? originalGoal?.manifest.feature ?? (options?.compile ? 'request-compile' : undefined);
  if (!blueprintId) throw new Error('original design request has no current design or original Goal');
  const source = prepareDesignRequest({ projectRoot, frameworkRoot, blueprintId, requestFile: path.relative(projectRoot, file), readonly: true, targets: options?.targets });
  if (options?.phase === 'testing' && source.intake?.control.excluded.includes('testing')) throw new Error('用户已明确排除testing，本次未执行');
  if (options?.phase === 'testing' && source.intake?.control.exempt) throw new Error('本请求已明确豁免 Maison，未执行设备测试');
  const { prepareRequestInput } = require('./capability-resolution-entry-input') as typeof import('./capability-resolution-entry-input');
  const prepared = prepareRequestInput({ projectRoot, frameworkRoot, phase: 'component-design', requestFile: path.relative(projectRoot, file),
    reportDir: path.relative(projectRoot, source.reportDir) });
  const nativeIntake = source.intake;
  const managed = readManagedVerificationTool(projectRoot, frameworkRoot, file, options?.reportDir, options?.phase ?? 'compile');
  if (managed) {
    if (source.originGap) throw new Error(source.originGap);
    if (options?.targets?.length) {
      const declared = [...new Set(options.targets.map(target => path.relative(projectRoot, realProjectPath(projectRoot, target, '受管专项目标')).split(path.sep).join('/')))].sort();
      if (JSON.stringify(declared) !== JSON.stringify(managed.targets)) throw new Error('CLI 目标须匹配本次受管专项签发。');
    }
    const contextResult = { file, source, managed, intake: nativeIntake, targets: managed.targets,
      baseline: prepared.baseline, requestedResult: raw.requested_result as string };
    const { initialDesignVerificationOnly } = require('./initial-design-delivery') as typeof import('./initial-design-delivery');
    if (managed.sourceInstallTarget) {
      const original = managed.origin;
      const scoped = managed.sourceInstallTarget;
      const grant = readBuiltCandidateInstallationGrant(nativeIntake?.user.text ?? original.requirement ?? '',
        original.initial_design.requested_phases, original.requirement);
      if (!initialDesignVerificationOnly(original) || !original.initial_design.verify_built_candidate_with_install || managed.installedTarget
        || !options?.phase || !original.initial_design.requested_phases.includes(options.phase)
        || !grant.target || scoped.bundle !== grant.target.bundle || !scoped.device
        || grant.target.device && scoped.device !== grant.target.device || grant.target.excludedDevices?.includes(scoped.device)
        || scoped.testModulesAuthorized && !grant.testModulesAuthorized) throw new Error('受管设备工具与原用户的应用安装授权不一致。');
    }
    if (initialDesignVerificationOnly(managed.origin) || nativeIntake?.policy.blueprint === 'none' && !managed.changeUnitFeature) return contextResult;
    return { ...contextResult, ...currentDesignBinding(projectRoot, managed.origin.feature, managed.changeUnitFeature) };
  }
  // Only the current construction author of this very request checks its own tests here (plan 0dad87e7 §6.1); a full
  // design signs no request binding, so its current canonical design is the binding.
  const authorCheck = (): DesignVerificationRequest => {
    const author = options?.author;
    const { loadGoalRunManifestFromRun } = require('./goal-manifest') as typeof import('./goal-manifest');
    const { originalDeliveryForManifest } = require('./delivery-origin') as typeof import('./delivery-origin');
    const { initialDesignRequestOptions } = require('./initial-design-delivery') as typeof import('./initial-design-delivery');
    const manifest = author && loadGoalRunManifestFromRun(projectRoot, author.actor.run_id, { feature: author.original.context.feature });
    const origin = manifest && originalDeliveryForManifest(projectRoot, manifest);
    if (!origin || path.resolve(projectRoot, initialDesignRequestOptions(projectRoot, frameworkRoot, origin).requestFile) !== file) {
      throw new Error('full design must continue through its original design/Goal responsibility');
    }
    return { file, source, intake: nativeIntake, ...currentDesignBinding(projectRoot, origin.feature, manifest.delivery_origin ? manifest.feature : undefined),
      targets: [...new Set([...prepared.targets.files, ...nativeIntake?.targets ?? []])].sort(), baseline: prepared.baseline, requestedResult: raw.requested_result as string };
  };
  if (!nativeIntake || source.originGap) {
    // A Goal started without a native session (unattended, or from requirement text) has no intake; its design is still that Goal's full design.
    if (!source.originGap && raw.origin_request && !options?.compile) return authorCheck();
    if (options?.compile) return { file, source, intake: nativeIntake, targets: prepared.targets.files, baseline: prepared.baseline, requestedResult: raw.requested_result as string };
    throw new Error(`original design source is not ready: ${source.originGap ?? 'missing native intake'}`);
  }
  const depth = nativeIntake.policy.blueprint;
  if (depth === 'full') return authorCheck();
  if (depth === 'compact' && !raw.blueprint) throw new Error('small request must bind its actual current blueprint');
  const { resolveComponentBlueprintRef, loadCanonicalBlueprint } = require('./component-blueprint-path') as typeof import('./component-blueprint-path');
  const signed = depth === 'compact' ? raw.blueprint as NonNullable<PreparedRequest['blueprint']> : undefined;
  let binding = signed;
  const loaded = signed && loadCanonicalBlueprint(projectRoot, signed.ref.blueprint_id);
  if (signed && loaded && options?.phase === 'review' && loaded.artifactSha256 !== signed.ref.artifact_sha256) {
    binding = { ...signed, ref: { ...signed.ref, revision: Number(loaded.blueprint.revision),
      source_fingerprint: String(loaded.blueprint.source_fingerprint), artifact_sha256: loaded.artifactSha256 } };
  }
  const resolved = binding && resolveComponentBlueprintRef(projectRoot, binding.ref, loaded || undefined, {
    requestIntake: nativeIntake, requestSourceItems: source.currentScopeItems,
  });
  const targets = [...new Set([...prepared.targets.files, ...nativeIntake.targets])].sort();
  return { file, source, intake: nativeIntake, binding, blueprint: resolved?.blueprint, targets, baseline: prepared.baseline, requestedResult: raw.requested_result as string };
}

/** Continue the original design request through the existing verification writer/provider. */
export function prepareDesignVerificationRequest(projectRoot: string, frameworkRoot: string, args: Record<string, unknown>,
  author?: ReturnType<typeof import('./managed-goal-invocation').activeManagedAuthor>): { requestFile: string; reportDir: string } {
  const phase = String(args.phase);
  const directory = typeof args['report-dir'] === 'string' ? args['report-dir'] : undefined;
  const { file, source, intake, managed, binding, requestedResult, baseline } = readDesignVerificationRequest(projectRoot, frameworkRoot, String(args['request-file']),
    { phase, reportDir: directory, targets: list(args.target), author });
  // A Goal started without a native session gives its current author no session to continue; like a managed tool, the
  // author's own check carries the Goal's design binding and the files it names (plan 0dad87e7 §6.1).
  if (managed || author && !intake) {
    const named = (values: string[]) => values.map(target => path.relative(projectRoot, realProjectPath(projectRoot, target, '测试目标')).split(path.sep).join('/')).sort();
    const requestedTests = named(list(args['test-target']));
    if (managed && requestedTests.length && JSON.stringify(requestedTests) !== JSON.stringify(managed.tests)) throw new Error('CLI 测试文件须匹配本次受管专项签发。');
    const tests = managed ? managed.tests : requestedTests;
    // readManagedVerificationTool already pinned a managed directory to the signed execution under its own request.
    const reportDir = realProjectPath(projectRoot, directory ?? path.relative(projectRoot, namedStepReportDir(projectRoot, file, phase)), 'report-dir');
    const requestFile = path.join(reportDir, 'request.json');
    const relative = (target: string) => path.relative(projectRoot, target).split(path.sep).join('/');
    const inputs = typeof args['test-plan'] === 'string' ? { test_plan: args['test-plan'] } : {};
    if (typeof args.cases === 'string') Object.assign(inputs, { cases: args.cases });
    const request = {
      schema_version: '1.0', phase, requested_result: requestedResult,
      targets: { files: (managed ? managed.targets : named(list(args.target))).filter(target => !tests.includes(target)), tests },
      baseline, inputs, allowed_test_writes: [],
      origin_request: relative(file), blueprint: binding, requirement_sources: source.sourceRefs,
      ...(intake ? { intake_context: intake } : {}),
    };
    fs.mkdirSync(reportDir, { recursive: true });
    writeRequest(requestFile, request);
    return { requestFile: relative(requestFile), reportDir: relative(reportDir) };
  }
  if (!intake) throw new Error('原设计请求缺少已核实的用户来源');
  return prepareAutomaticRequest(projectRoot, frameworkRoot, { ...args,
    'session-ref': intake.session_ref, 'report-dir': typeof args['report-dir'] === 'string' ? args['report-dir'] : path.relative(projectRoot, namedStepReportDir(projectRoot, file, phase)) },
  { requestFile: file, blueprint: binding, sourceRefs: source.sourceRefs, intake, requestedResult, baseline });
}

/** Native author decisions plus current bytes actually read by the existing request parser. */
export function materializeAutomaticFacts(prepared: PreparedRequest, projectRoot: string, resolvedInputs?: import('./capability-resolution').ResolvedPhaseInputs): void {
  if (prepared.managed_tool || prepared.author_check) return;
  const intake = prepared.intake_context;
  if (!intake && !prepared.origin_gap) return;
  if (fs.existsSync(prepared.factsPath) && fs.readFileSync(prepared.factsPath, 'utf8').includes(`request_sha256: ${prepared.request_sha256}`)) return;
  const files = [...new Set([...prepared.bindings.filter(binding => binding.exists).map(binding => binding.path), ...Object.entries(prepared.inputs).filter(([id, file]) => id !== 'review_report' && fs.existsSync(file)).map(([, file]) => path.relative(projectRoot, file).replace(/\\/g, '/'))])];
  const parsedInputs = new Set(Object.values(resolvedInputs?.values ?? {}).flatMap(input =>
    input.state === 'resolved' ? input.binding.source_refs : []));
  const observed = files.filter(file => parsedInputs.has(file) || prepared.sourceContents.some(source => source.path === file));
  if (!observed.length) return;
  const record = { schema_version: '1.1', request_sha256: prepared.request_sha256, established_by: prepared.phase,
    ready_to_produce: files.every(file => observed.includes(file)), has_blocker_coverage_risk: false,
    source_code_paths: observed, key_inputs_read: observed, files_inspected_count: observed.length,
    searches_performed_estimate: observed.length, decisions_unlocked: intake ? Object.values(intake.facts).filter(fact => fact.value !== 'unknown').map(fact => fact.reason) : ['仅读取显式目标运行局部能力；原生用户来源未知'],
    exploration_mode: 'sequential', change_intent: 'read_only', estimated_loc_delta: 0, single_function_scope: false };
  fs.mkdirSync(path.dirname(prepared.factsPath), { recursive: true });
  fs.writeFileSync(prepared.factsPath, '---\n' + YAML.stringify(record) + '---\n## Code Facts\n| 路径 | 事实 | 影响 |\n|---|---|---|\n'
    + observed.map(file => `| ${file} | 原request parser已读取并绑定当前字节 | 机械读取不取代原作者带来源的语义调研 |`).join('\n') + '\n');
}
export function automaticRequestChecks(intake: RequestIntake | undefined, projectRoot: string, range?: RequestComparison) {
  if (!intake) return [];
  const comparison = compareRequestContent(projectRoot, range);
  const impacts = deriveContentImpact(projectRoot, intake, range, comparison);
  const complete = comparison.executed && !intake.gaps.length && !intake.source_results?.length && intake.policy.selected !== 'unknown';
  return [{ id: 'request_intake_reconciliation', category: 'structure' as const, severity: 'MINOR' as const,
    status: complete ? 'PASS' as const : 'WARN' as const,
    description: '原请求来源与内容影响提示',
    details: JSON.stringify({ policy: intake.policy, gaps: intake.gaps, attribution_unknown: intake.attribution_unknown,
      attribution_disclosures: intake.attribution_disclosures, native_result_diagnostics: intake.source_results,
      comparison_gap: comparison.error, candidate_paths: comparison.entries, examined_paths: intake.targets, content_impact: impacts }),
    structured: { intake_context: intake, content_impact: impacts },
  }];
}
