import * as fs from 'fs';
import * as path from 'path';
import { spawnSync } from 'child_process';
import { createHash } from 'crypto';
import { setTimeout as delay } from 'node:timers/promises';
import type { GoalRunEvent } from './goal-runner-phase';
import { isInsideProjectRoot, realProjectPath } from './project-relative-path';
import { featurePhaseReportsDir, loadFrameworkConfig } from '../../config';
import { loadResolvedProfile } from '../../profile-loader';
import { dispatchRequestTargetProbe, readRequestDeviceResetIdentity, runsRequestCasesSeparately } from '../../capability-registry';
import { createChildSettleWaiter, killProcessTree, spawnHeadlessChild } from './agent-invoke';
import { defaultProcessProbe } from './device-session';
import { classifyGuardianBinding, identifyWithRetry, pidExists, type GuardianBoundRecord } from './goal-containment-reconcile';
import { readRequestExecutionInputs, rebuildableSource, type RequestBuildArtifact, type RequestExecutionInputs } from './request-execution-inputs';
import { extractDerivedPlanCases, lintDerivedHylyrePlanSteps, parsePlannedStepsFromCell, renderRequestDevicePlan, requestDevicePlanProblems, type HylyreResetIdentity, type RequestDeviceCase } from './derived-hylyre-plan';
import { isBlockingCheck, isRequiredCheckGap } from './check-disposition';
import { resolveBlockerActionability } from './goal-failure-classifier';
import type { CheckResult } from './types';
import type { InstalledVerificationTarget, SourceInstallTarget } from './request-intake';
import { extractTrailingJsonObject } from './usage-capture';
import { stableStringify } from './evidence-bytes';

export interface WorkUnitToolOperation {
  operation: 'compile' | 'ut' | 'testing';
  test_targets?: string[];
  test_plan?: string;
  cases?: string;
  /** Cases selected for formal execution; the runner renders the provider's plan from them. */
  device_plan?: RequestDeviceCase[];
}
export interface WorkUnitToolObservation {
  invoke_id: string;
  operation: WorkUnitToolOperation['operation'];
  executed: boolean;
  successful: boolean;
  conclusive_failure?: boolean;
  pending?: true;
  detail: string;
  evidence: Array<{path: string; sha256: string}>;
  observations?: Array<{path: string; sha256: string}>;
  binding?: { targets: string[]; execution_sha256: string; artifacts?: Array<{ path: string; sha256: string }> };
}

interface Input {
  projectRoot: string;
  frameworkRoot: string;
  runId: string;
  feature: string;
  runDir: string;
  originRequest?: string;
  installedTarget?: InstalledVerificationTarget;
  sourceInstallTarget?: SourceInstallTarget;
  targets: string[];
  allowed: readonly WorkUnitToolOperation['operation'][];
  candidate: string;
  /** The explicitly selected inputs of the whole candidate, already chosen before any tool starts. */
  candidateInputs?: readonly string[];
  invokeId: string;
  tool: WorkUnitToolOperation;
  compileForTesting?: boolean;
  explicitSelection?: boolean;
  /** The current Story finding disputes this earlier observation, so only the exact resumed execution is reusable. */
  freshObservation?: boolean;
  deadline?: string;
  signal?: AbortSignal;
  retryAfter?: string;
  history(): GoalRunEvent[];
  emit(event: Record<string, unknown>): void;
}

/** Work-unit report phases; their output trees are results, never candidate input. */
export const WORK_UNIT_REPORT_PHASES = ['compile', 'ut', 'testing', 'review'] as const;

/** A result lives with the request or CU it verifies, whatever transport ran it. Run and invocation ids keep executions apart. */
export function workUnitToolDir(projectRoot: string, feature: string, runId: string, operation: string, invokeId: string): string {
  return path.join(featurePhaseReportsDir(projectRoot, feature, operation), `${runId}-${invokeId}`);
}

/** Each execution's own issued outputs. Its inputs (author plans, cases) stay the author's; changing them only ends the evidence's currency. */
export function issuedToolOutputs(projectRoot: string, feature: string, runId: string, events: readonly GoalRunEvent[]): string[] {
  return events.flatMap(event => {
    const tool = event.type === 'harness_end' ? event.work_unit_tool_result : undefined;
    if (!tool) return [];
    const own = path.relative(projectRoot, workUnitToolDir(projectRoot, feature, runId, tool.operation, tool.invoke_id)).split(path.sep).join('/') + '/';
    return tool.evidence.map(file => file.path).filter(file => file.startsWith(own));
  });
}

export function currentWorkUnitFiles(root: string, authorized: readonly string[]): string[] {
  const targets = new Set<string>();
  function visit(file: string): void {
    const local = fs.lstatSync(path.resolve(root, file), { throwIfNoEntry: false });
    if (!local || local.isSymbolicLink()) return;
    const candidate = realProjectPath(root, file, 'work unit target');
    if (local.isDirectory()) {
      for (const entry of fs.readdirSync(candidate)) {
        if (!entry.startsWith('.') && !['build', 'dist', 'node_modules', 'oh_modules', 'coverage'].includes(entry)) visit(path.join(file, entry));
      }
    } else if (local.isFile() && !path.basename(file).startsWith('.')) targets.add(path.relative(root, candidate).split(path.sep).join('/'));
  }
  for (const file of authorized) visit(file);
  return [...targets].sort();
}

/** UT modules of the authorized work. A planned file not yet written belongs to its module already: modules are path prefixes. */
export function unitTestModules(root: string, frameworkRoot: string, authorized: readonly string[]): string[] {
  const planned = authorized.filter(file => !fs.lstatSync(path.resolve(root, file), { throwIfNoEntry: false }));
  return readRequestExecutionInputs(root, frameworkRoot, 'ut', [...currentWorkUnitFiles(root, authorized), ...planned])?.scope ?? [];
}

/**
 * When the request asks for UT, test files in the UT modules of the authorized files are the author's to write
 * (user ruling 2026-12-08): existing tests and profile-recognized registrations exactly, new files only in a
 * directory that holds nothing but tests. Derived from the project on each launch, never from the design.
 */
export function requestedUnitTestWrites(root: string, frameworkRoot: string, modules: readonly string[],
  isTest: (file: string) => boolean, requested: readonly string[]): Array<{ path: string; match: 'exact' | 'prefix' }> {
  if (!requested.includes('ut') || !modules.length) return [];
  const git = spawnSync('git', ['ls-files', '-z', '--cached', '--others', '--exclude-standard', '--', ...modules],
    { cwd: root, windowsHide: true, encoding: 'utf8', maxBuffer: 64 * 1024 * 1024 });
  if (git.status !== 0) return [];
  const files = git.stdout.split('\0').filter(Boolean);
  let registrations: string[] = [];
  try {
    registrations = dispatchRequestTargetProbe(loadResolvedProfile(root, loadFrameworkConfig(root), frameworkRoot), 'ut', root, files.filter(isTest)).registrationFiles;
  } catch { /* Without a readable profile only named test files are recognized. */ }
  const tests = [...new Set([...files.filter(isTest), ...registrations])];
  const dirs = [...new Set(tests.map(file => path.posix.dirname(file)))]
    .filter(dir => files.every(file => path.posix.dirname(file) !== dir || tests.includes(file)));
  return [...dirs.sort().map(dir => ({ path: dir, match: 'prefix' as const })),
    ...tests.filter(file => !dirs.includes(path.posix.dirname(file))).sort().map(file => ({ path: file, match: 'exact' as const }))];
}

function toolPaths(root: string, files: readonly string[]): WorkUnitToolObservation['evidence'] {
  return [...new Set(files)].flatMap(file => {
    try {
      const real = realProjectPath(root, file, 'independent tool evidence');
      return [{ path: path.relative(root, real).replace(/\\/g, '/'), sha256: createHash('sha256').update(fs.readFileSync(real)).digest('hex') }];
    } catch { return []; }
  });
}

export interface ToolSubject {
  selection?: WorkUnitToolOperation;
  origin_request?: string;
  installed_target?: InstalledVerificationTarget;
  source_install_target?: SourceInstallTarget;
  targets: string[];
  tests: string[];
  inputs?: WorkUnitToolObservation['evidence'];
  execution_inputs?: RequestExecutionInputs | null;
}

interface ToolReport {
  subject?: string;
  phase?: string;
  request_sha256?: string;
  request_file?: string;
  summary?: { verdict: string };
  checks?: CheckResult[];
  execution?: { executed?: boolean; exitCode?: number };
  targets?: Array<string | {path: string}>;
  execution_inputs?: RequestExecutionInputs;
  execution_artifact?: RequestBuildArtifact;
  execution_artifacts?: RequestBuildArtifact[];
}

function readToolReport(projectRoot: string, dir: string, operation: WorkUnitToolOperation['operation']) {
  const absolute = path.join(dir, operation === 'compile' ? 'compile-report.json' : 'script-report.json');
  const bytes = fs.readFileSync(absolute);
  const report = JSON.parse(bytes.toString('utf8')) as ToolReport;
  const reference = path.relative(projectRoot, absolute).split(path.sep).join('/');
  return { absolute, report, reference, digest: createHash('sha256').update(bytes).digest('hex') };
}

/** The public CLI prints its actual report after it has finished writing the originals. */
function returnedToolReport(projectRoot: string, dir: string, operation: WorkUnitToolOperation['operation']) {
  try {
    const current = readToolReport(projectRoot, dir, operation);
    const stdout = fs.readFileSync(path.join(dir, 'invocation.log'), 'utf8').trimEnd();
    if (operation === 'compile') {
      // compile --json emits a pretty-printed top-level document after any profile diagnostics.
      const start = stdout.lastIndexOf('\n{') + 1;
      const end = stdout.lastIndexOf('\n}');
      const value = extractTrailingJsonObject(stdout.slice(start, end >= start ? end + 2 : undefined));
      if (!value || value.target !== 'project' || typeof value.reportDir !== 'string' || path.resolve(projectRoot, value.reportDir) !== dir
        || value.executed !== current.report.execution?.executed || value.exitCode !== current.report.execution?.exitCode
        || (value.status !== 'PASS' && value.status !== 'FAIL')) return;
      return { ...current, code: value.status === 'PASS' ? 0 : 1 };
    }
    const lines = stdout.split(/\r?\n/).reverse();
    for (const line of lines) {
      let value: Record<string, unknown>;
      try { value = JSON.parse(line); } catch { continue; }
      if (!value || typeof value !== 'object') continue;
      if (value.subject !== 'request' || typeof value.report !== 'string' || path.resolve(projectRoot, value.report) !== current.absolute
        || current.report.subject !== 'request' || current.report.phase !== operation || !current.report.request_sha256
        || value.request_sha256 !== current.report.request_sha256 || value.verdict !== current.report.summary?.verdict) continue;
      const summary = JSON.parse(fs.readFileSync(path.join(dir, 'summary.json'), 'utf8')) as {
        subject?: string; phase?: string; request_sha256?: string; verdict?: string;
        evidence?: { script_report?: string; script_report_sha256?: string; native?: unknown };
      };
      const originals = (current.report.checks ?? []).flatMap(check =>
        (check.structured as { request_evidence?: WorkUnitToolObservation['evidence'] } | undefined)?.request_evidence ?? []);
      if (summary.subject === 'request' && summary.phase === operation && summary.request_sha256 === current.report.request_sha256
        && summary.verdict === value.verdict && summary.evidence?.script_report === current.reference
        && summary.evidence?.script_report_sha256 === current.digest && JSON.stringify(summary.evidence.native ?? []) === JSON.stringify(originals)) {
        return { ...current, code: value.verdict === 'PASS' ? 0 : 1 };
      }
    }
  } catch { /* A report without its terminal originals cannot settle the tool window. */ }
}

function reportMatchesOriginal(projectRoot: string, dir: string, operation: WorkUnitToolOperation['operation'],
  subject: ToolSubject, report: ToolReport): boolean {
  if (!subject.origin_request) return true;
  if (!report.request_file) return false;
  const supplied = path.resolve(projectRoot, report.request_file);
  const origin = path.resolve(projectRoot, subject.origin_request);
  if (operation === 'compile') return supplied === origin;
  if (supplied !== path.join(dir, 'request.json')) return false;
  try {
    const original = JSON.parse(fs.readFileSync(supplied, 'utf8')) as { origin_request?: string; phase?: string };
    return original.phase === operation && !!original.origin_request && path.resolve(projectRoot, original.origin_request) === origin;
  } catch { return false; }
}

function isInstalledVerificationRun(input: Input): boolean {
  if (!input.originRequest) return false;
  try {
    const { isInitialDesignManifest, loadGoalRunManifestFromRun } = require('./goal-manifest') as typeof import('./goal-manifest');
    const { initialDesignVerificationOnly } = require('./initial-design-delivery') as typeof import('./initial-design-delivery');
    const manifest = loadGoalRunManifestFromRun(input.projectRoot, input.runId, { feature: input.feature });
    return isInitialDesignManifest(manifest) && initialDesignVerificationOnly(manifest);
  } catch { return false; }
}

function hasInstalledVerificationEvidence(projectRoot: string, dir: string, target: InstalledVerificationTarget | undefined, originals: WorkUnitToolObservation['evidence'],
  evidence: WorkUnitToolObservation['evidence'], expectedHap?: string): boolean {
  if (!target) return false;
  try {
    const records = originals.filter(original => path.basename(original.path) === 'execution-key.json'
      && isInsideProjectRoot(dir, path.resolve(projectRoot, original.path)));
    if (records.length !== 1 || !evidence.some(file => file.path === records[0].path && file.sha256 === records[0].sha256)) return false;
    const record = JSON.parse(fs.readFileSync(path.resolve(projectRoot, records[0].path), 'utf8'));
    return record.schema_version === '1.0' && ['success', 'failed'].includes(record.outcome)
      && typeof record.inputs?.device === 'string' && !!record.inputs.device.trim()
      && (!target.device || record.inputs.device === target.device)
      && !target.excludedDevices?.includes(record.inputs.device)
      && /^[0-9a-f]{64}$/.test(record.inputs?.hap_sha256_full ?? '')
      && (!expectedHap || record.inputs.hap_sha256_full === expectedHap)
      && Array.isArray(record.inputs?.flags) && record.inputs.flags.includes('bundle=' + target.bundle);
  } catch { return false; }
}

function toolRecoveryLines(checks: readonly CheckResult[], operation: WorkUnitToolOperation['operation']): string[] {
  return checks.flatMap(check => {
    if (!isBlockingCheck(check) && !isRequiredCheckGap(check)) return [];
    const action = resolveBlockerActionability({ id: check.id, classification: check.failure_kind,
      actionability: check.actionability, blocking_class: check.blocking_class });
    const owner = action === 'framework_blocked' ? '框架维护方' : action === 'human_only' ? '原授权方'
      : check.failure_kind === 'device_blocked' ? '设备维护方' : check.failure_kind === 'verification_evidence_gap' ? '独立取证方'
        : action === 'toolchain_blocked' || check.blocking_class === 'externalBlocked' ? '执行环境负责人' : undefined;
    if (!owner) return [];
    const id = (check.structured as { request_device_case?: { tc_id?: string } } | undefined)?.request_device_case?.tc_id ?? check.id;
    return [`${id} 报告 ${check.details.split(/\r?\n/u, 1)[0]}。${owner}可补。续点 ${operation} ${id}${check.suggestion ? `（${check.suggestion}）` : ''}`];
  });
}

function readToolObservation(input: Input, invokeId: string, dir: string, subject: ToolSubject, code: number | null,
  returned = readToolReport(input.projectRoot, dir, input.tool.operation)): WorkUnitToolObservation {
  const { projectRoot, frameworkRoot } = input;
  const { operation } = input.tool;
  const { report, reference } = returned;
  const resolve = (file: string) => path.relative(projectRoot, file).split(path.sep).join('/');
  const assertion = report.checks?.find(check => check.id === 'request_test_execution');
  const originals = (assertion?.structured as { request_evidence?: WorkUnitToolObservation['evidence'] } | undefined)?.request_evidence ?? [];
  const evidence = toolPaths(projectRoot, [resolve(path.join(dir, 'invocation.log')), reference,
    ...(operation !== 'compile' ? [resolve(path.join(dir, 'summary.json'))] : []), ...originals.map(entry => entry.path),
    ...(subject.inputs ?? []).map(entry => entry.path)]);
  const bindingTargets = report.targets?.map(target => typeof target === 'string' ? target : target.path) ?? [...subject.targets, ...subject.tests];
  const scoped = [...subject.targets, ...subject.tests].every(target => bindingTargets.includes(target));
  const checked = readRequestExecutionInputs(projectRoot, frameworkRoot, operation, bindingTargets);
  const packages = [...report.execution_artifacts ?? [], ...(report.execution_artifact ? [report.execution_artifact] : [])].map(artifact => ({
    path: path.isAbsolute(artifact.path) ? resolve(artifact.path) : artifact.path, sha256: artifact.sha256,
  }));
  const matchedPackages = toolPaths(projectRoot, packages.map(artifact => artifact.path));
  const present = (ref: WorkUnitToolObservation['evidence'][number], files = evidence) =>
    files.some(item => item.path === ref.path && item.sha256 === ref.sha256);
  const stableInputs = (subject.inputs ?? []).every(ref => present(ref));
  const stable = scoped && stableInputs && checked && checked.sha256 === (report.execution_inputs?.sha256 ?? subject.execution_inputs?.sha256);
  const observedDevice = operation !== 'testing' || (subject.source_install_target
    ? packages.length === 1 && hasInstalledVerificationEvidence(projectRoot, dir, subject.source_install_target, originals, evidence, packages[0].sha256)
    : isInstalledVerificationRun(input)
      ? hasInstalledVerificationEvidence(projectRoot, dir, subject.installed_target, originals, evidence) : packages.length > 0);
  const sameObjects = observedDevice && packages.every(ref => present(ref, matchedPackages));
  const binding = stable && sameObjects ? { targets: bindingTargets, execution_sha256: checked.sha256, ...(packages.length ? { artifacts: packages } : {}) } : undefined;
  const reachedTests = originals.length > 0 && originals.every(ref => present(ref));
  const changedInputs = report.checks?.some(check => [
    'request_execution_inputs_changed', 'request_input_changed', 'request_binding_stale',
  ].includes(check.id));
  const unbound = changedInputs || report.checks?.some(check => isRequiredCheckGap(check));
  const partialDevice = operation === 'testing' && assertion?.status === 'SKIP' && !changedInputs && report.checks?.some(check => {
    if (check.id !== 'request_device_native') return false;
    const original = (check.structured as { request_device_case_source?: { original?: string } } | undefined)?.request_device_case_source?.original;
    return !!original && check.affected_files?.includes(original) && originals.some(ref => ref.path === original);
  });
  const executed = code !== null && !!binding && (operation === 'compile' ? report.execution?.executed === true
    : reachedTests && (['PASS', 'FAIL'].includes(assertion?.status ?? '') || partialDevice === true));
  const successful = executed && code === 0 && (operation === 'compile' ? report.execution?.exitCode === 0 : assertion?.status === 'PASS');
  const blocking = [...new Set(report.checks?.filter(check => isBlockingCheck(check)).map(check => check.details).filter(Boolean))].join('；');
  const compileFailures = operation === 'compile' ? blocking : undefined;
  const conclusive_failure = executed && !unbound && (operation === 'compile'
    ? !!report.execution?.exitCode || !!compileFailures : assertion?.status === 'FAIL');
  const counts = assertion?.details.match(/total=(\d+), failed=(\d+)/);
  const untested = (report.checks ?? []).filter(check => check.id === 'request_device_acceptance' && check.status === 'WARN')
    .map(check => (check.structured as { acceptance_id?: string } | undefined)?.acceptance_id).filter(Boolean);
  const unlinked = (report.checks ?? []).flatMap(check => {
    const row = (check.structured as { request_device_case?: { tc_id?: string; unlinked_acceptance_ids?: string[] } } | undefined)?.request_device_case;
    return row?.unlinked_acceptance_ids?.length ? [`${row.tc_id} 的 ${row.unlinked_acceptance_ids.join('、')} 未关联到该承诺`] : [];
  });
  const unsourced = (report.checks?.find(check => check.id === 'request_expectation_source')?.structured as { missing_sources?: string[] } | undefined)?.missing_sources ?? [];
  const notes = [subject.tests.length ? `目标 ${subject.tests.join('、')}` : '', untested.length ? `本次未测 ${untested.join('、')}` : '',
    unsourced.length ? `缺来源断言（导航）${unsourced.join('、')}` : '', ...unlinked].filter(Boolean);
  const ran = counts ? `本次 ${Number(counts[1]) - Number(counts[2])}/${counts[1]}`
    + (operation === 'testing' ? ' 例完成原生步骤并取得末屏控件树。按逐例原件判断业务结果。' : ' 通过') : assertion?.details;
  if (!successful) notes.push(...toolRecoveryLines(report.checks ?? [], operation));
  const executionDetail = ran ?? (compileFailures || (operation === 'compile' && report.execution?.exitCode
    ? `编译退出码 ${report.execution.exitCode}` : '已执行'));
  return { invoke_id: invokeId, operation, executed, successful, conclusive_failure, ...(binding ? { binding } : {}),
    detail: `${operation} ${executed ? executionDetail : `缺完整或当前可比的真实执行${blocking ? `：${blocking}` : ''}`}${notes.map(note => `；${note}`).join('')}；原件 ${reference}`,
    evidence, ...(reachedTests ? { observations: originals } : {}) };
}

const restrictedDeviceStep = (step: Record<string, unknown>) => 'clear_app' in step || 'uninstall' in step || 'shell' in step
  || /^(?:clear_app|uninstall|shell)$/i.test(String((step.action as { type?: unknown } | undefined)?.type ?? ''));
const restrictedDeviceDetail = '设备操作涉及清除数据、卸载或 shell，需要走具备明确授权的设备操作入口。';

/** Validate the complete plan the tool will sign and execute. */
export function workUnitSelectionProblems(projectRoot: string, tool: WorkUnitToolOperation,
  frameworkRoot?: string, canTest?: (file: string) => boolean, installedBundle?: string | null): string[] {
  if (tool.operation === 'ut') {
    const tests = tool.test_targets ?? [];
    if (!tests.length) return ['ut 没有 test_targets：请选择本工作单元实际可执行的单测文件。'];
    const outside = canTest ? tests.filter(file => !canTest(file)) : [];
    if (outside.length) return [`本单元无法启动范围外或不可读的单测 ${outside.join('、')}。`];
    if (!frameworkRoot) return [];
    let selected: string[];
    try {
      selected = tests.map(file => path.relative(projectRoot, realProjectPath(projectRoot, file, 'UT test target')).replace(/\\/g, '/'));
    } catch (error) { return [(error as Error).message]; }
    const profile = loadResolvedProfile(projectRoot, loadFrameworkConfig(projectRoot), frameworkRoot);
    const { caseFiles, registrationFiles } = dispatchRequestTargetProbe(profile, 'ut', projectRoot, selected);
    if (!caseFiles) return [];
    const notExecutable = selected.filter(file => !caseFiles.includes(file) && !registrationFiles.includes(file));
    if (caseFiles.length && !notExecutable.length) return [];
    return [`UT 目标 ${notExecutable.length ? notExecutable.join('、') : selected.join('、')} 未选中可执行用例。注册入口不能单独执行，UT 需要含具体用例的测试文件。`];
  }
  if (tool.operation !== 'testing') return [];
  if (!tool.device_plan?.length && !tool.test_plan) return ['testing 没有用例：在 testing 项下给 device_plan 用例，或用 test_plan 指定现有用例文件。'];
  let plan: string;
  try {
    plan = tool.device_plan?.length ? renderRequestDevicePlan(tool.device_plan)
      : fs.readFileSync(realProjectPath(projectRoot, tool.test_plan!, 'independent device test plan'), 'utf8');
  } catch (error) { return [(error as Error).message]; }
  const rows = extractDerivedPlanCases(plan);
  if (tool.device_plan?.length && rows.length !== tool.device_plan.length) return ['用例 id 须形如 TC-1，且每条用例都要有 id。'];
  const sensitive = rows.filter(row => {
    const steps = parsePlannedStepsFromCell(row.steps_raw);
    return steps.ok && steps.steps.some(restrictedDeviceStep);
  }).map(row => `${row.tc_id}：${restrictedDeviceDetail}`);
  const separateCases = runsRequestCasesSeparately(projectRoot, frameworkRoot);
  return [...requestDevicePlanProblems(plan, () => frameworkRoot ? readRequestDeviceResetIdentity(projectRoot, frameworkRoot, installedBundle) : null,
    { separateCases }), ...sensitive];
}

/** Only a generated inline plan without a separately bound plan or case list can be trimmed. */
export function independentDeviceCases(tool: WorkUnitToolOperation): RequestDeviceCase[] | undefined {
  return tool.operation === 'testing' && !tool.test_plan && !tool.cases && tool.device_plan?.length ? tool.device_plan : undefined;
}

const crossCaseNavigation = (cases: readonly RequestDeviceCase[]) => lintDerivedHylyrePlanSteps(renderRequestDevicePlan(cases))
  .violations.filter(issue => issue.rule_id === 'NAV-003');

/** Check all known problems per case before signing the individually executable subset. */
export function prepareWorkUnitSelection(projectRoot: string, tool: WorkUnitToolOperation,
  frameworkRoot: string, canTest?: (file: string) => boolean, installedBundle?: string | null):
  { runnable?: WorkUnitToolOperation; problems: string[] } {
  const cases = tool.operation === 'testing' ? tool.device_plan : undefined;
  if (!cases?.length) {
    const problems = workUnitSelectionProblems(projectRoot, tool, frameworkRoot, canTest, installedBundle);
    return { runnable: problems.length ? undefined : tool, problems };
  }
  const ids = new Set<string>();
  const duplicates = new Set<string>();
  const runnable: RequestDeviceCase[] = [];
  const problems: string[] = [];
  const separateCases = runsRequestCasesSeparately(projectRoot, frameworkRoot);
  const crossCaseProblems = !separateCases && cases.length > 1 ? crossCaseNavigation(cases) : [];
  let identity: HylyreResetIdentity | null | undefined;
  const resetIdentity = () => {
    if (identity === undefined) identity = readRequestDeviceResetIdentity(projectRoot, frameworkRoot, installedBundle);
    return identity;
  };
  for (const [index, item] of cases.entries()) {
    const plan = renderRequestDevicePlan([item]);
    const id = extractDerivedPlanCases(plan)[0]?.tc_id;
    const label = item.id || `第 ${index + 1} 例`;
    if (id && ids.has(id)) duplicates.add(id);
    if (id) ids.add(id);
    const issues = id ? [] : ['用例 id 须形如 TC-1，且每条用例都要有 id。'];
    // An invalid label must not hide errors in this case's steps. This temporary ID is never signed.
    const lintPlan = id ? plan : renderRequestDevicePlan([{ ...item, id: 'TC-1' }]);
    issues.push(...requestDevicePlanProblems(lintPlan, resetIdentity).map(detail => id ? detail : detail.replace(/TC-1\b/g, () => label)));
    if (item.steps.some(step => {
      const parsed = parsePlannedStepsFromCell(typeof step === 'string' ? step : JSON.stringify(step) ?? '');
      return parsed.ok && parsed.steps.some(restrictedDeviceStep);
    })) issues.push(restrictedDeviceDetail);
    issues.push(...crossCaseProblems.filter(issue => issue.tc_id === id).map(issue => issue.message));
    const previous = runnable.at(-1);
    if (!separateCases && !issues.length && previous) issues.push(...crossCaseNavigation([previous, item]).map(issue => issue.message));
    if (issues.length) problems.push(`${label}：${issues.join('；')}`);
    else runnable.push(item);
  }
  if (duplicates.size) return { problems: [`用例编号重复：${[...duplicates].join('、')}`, ...problems] };
  if (problems.length && !independentDeviceCases(tool)) return { problems };
  return { runnable: runnable.length ? { ...tool, device_plan: runnable } : undefined, problems };
}

export function workUnitToolCurrent(projectRoot: string, frameworkRoot: string, tool: WorkUnitToolObservation, includeObservations = true): boolean {
  const bound = tool.binding;
  const observed = new Set(tool.observations?.map(ref => ref.path));
  return !!bound
    && readRequestExecutionInputs(projectRoot, frameworkRoot, tool.operation, bound.targets)?.sha256 === bound.execution_sha256
    && [...tool.evidence.filter(ref => includeObservations || !observed.has(ref.path)), ...bound.artifacts ?? []]
      .every(entry => toolPaths(projectRoot, [entry.path])[0]?.sha256 === entry.sha256);
}

function readUtOriginal(projectRoot: string, ref: { path: string; sha256: string }) {
  const bytes = fs.readFileSync(realProjectPath(projectRoot, ref.path, 'UT 原件'));
  if (createHash('sha256').update(bytes).digest('hex') !== ref.sha256) throw new Error('UT 原件摘要已变化');
  return JSON.parse(bytes.toString('utf8'));
}

type UtNativeSummary = { total: number; failure: number; error: number; passed: number; skipped?: number };

function utNativeErrorSummaries(projectRoot: string, tool: WorkUnitToolObservation): Array<UtNativeSummary | undefined> | undefined {
  if (tool.operation !== 'ut' || !tool.executed || tool.successful || !tool.binding) return;
  const report = tool.evidence.find(ref => path.posix.basename(ref.path) === 'script-report.json');
  if (!report) return;
  try {
    const checks = (readUtOriginal(projectRoot, report) as ToolReport).checks?.filter(check => check.id === 'request_ut_native') ?? [];
    const summaries = checks.map(check => {
      const item = (check.structured as { request_ut_native_summary?: UtNativeSummary } | undefined)?.request_ut_native_summary;
      return item && [item.total, item.failure, item.error, item.passed, item.skipped ?? 0].every(n => Number.isInteger(n) && n >= 0)
        ? item : undefined;
    });
    if (summaries.some(item => item && item.error > 0)) return summaries;
  } catch { /* An unverified native report cannot supersede another result or request a new execution. */ }
}

/** All native summaries are known, with execution errors and no recorded assertion failure. */
export function workUnitUtErrorsWithoutAssertionFailure(projectRoot: string, tool: WorkUnitToolObservation): UtNativeSummary[] | undefined {
  const summaries = utNativeErrorSummaries(projectRoot, tool);
  if (summaries?.every((item): item is UtNativeSummary => item?.failure === 0)) return summaries;
}

export function workUnitUtErrorFacts(projectRoot: string, tool: WorkUnitToolObservation): string | undefined {
  const summaries = workUnitUtErrorsWithoutAssertionFailure(projectRoot, tool);
  if (!summaries) return;
  try {
    // Compare the native facts, not variable paths, clocks, or stack text.
    const cases = (tool.observations ?? []).filter(ref => /^ut-result\..+\.json$/u.test(path.posix.basename(ref.path))
      && tool.evidence.some(item => item.path === ref.path && item.sha256 === ref.sha256)).flatMap(ref => {
      const result = readUtOriginal(projectRoot, ref).testResult;
      return (Array.isArray(result?.failures) ? result.failures : []).map((item: Record<string, unknown>) =>
        stableStringify([item.suite, item.test, item.status_code]));
    });
    return stableStringify([summaries.map(stableStringify).sort(), [...new Set(cases)].sort()]);
  } catch { return; }
}

export function workUnitUtScope(history: readonly GoalRunEvent[], invokeId: string): string | undefined {
  const start = history.find(event => event.type === 'harness_start' && event.phase === 'ut' && event.invoke_id === invokeId);
  const subject = start && 'work_unit_subject' in start ? start.work_unit_subject as ToolSubject : undefined;
  if (!subject) return;
  return stableStringify([subject.origin_request, subject.targets, subject.tests, subject.installed_target, subject.source_install_target]);
}

/** Read per-file UT execution facts from native results already accepted for the current candidate. */
export function workUnitUtExecutedFiles(projectRoot: string, history: readonly GoalRunEvent[],
  currentTools: readonly WorkUnitToolObservation[]): Map<string, string> {
  const observed = new Map<string, string>();
  for (const tool of currentTools) {
    if (tool.operation !== 'ut' || !tool.executed || !tool.binding) continue;
    const returned = history.find(event => event.type === 'harness_end' && event.phase === 'ut'
      && event.invoke_id === tool.invoke_id && stableStringify(event.work_unit_tool_result) === stableStringify(tool));
    if (!returned?.candidate_sha256) continue;
    const start = history.find(event => event.type === 'harness_start' && event.phase === 'ut'
      && event.invoke_id === tool.invoke_id && event.candidate_sha256 === returned.candidate_sha256);
    const subject = start && 'work_unit_subject' in start ? start.work_unit_subject as ToolSubject : undefined;
    const tests = subject?.tests;
    if (!tests?.length) continue;
    const report = tool.evidence.find(ref => path.posix.basename(ref.path) === 'script-report.json');
    if (!report) continue;
    let checks: CheckResult[];
    try { checks = (readUtOriginal(projectRoot, report) as ToolReport).checks ?? []; }
    catch { continue; }
    for (const check of checks) {
      if (check.id !== 'request_ut_native' || !['PASS', 'FAIL'].includes(check.status)) continue;
      const data = check.structured as { request_ut_sources?: { file: string; cases: string[] }[]; request_ut_native_summary?: UtNativeSummary } | undefined;
      for (const file of check.affected_files ?? []) {
        const ref = tool.observations?.find(item => item.path === file
          && tool.evidence.some(signed => signed.path === file && signed.sha256 === item.sha256));
        if (!ref || !/\.json$/iu.test(file)) continue;
        try {
          const result = readUtOriginal(projectRoot, ref);
          const native = result.testResult;
          const summary = native?.native_summary ?? data?.request_ut_native_summary;
          if (result.executed !== true || result.timedOut || result.toolMissing || result.skippedByEnv || result.installBlocking
            || !Number.isSafeInteger(native?.total) || native.total < 1) continue;
          const passedCount = summary?.passed ?? native.passed;
          const failedCount = summary?.failure ?? 0;
          if (!Number.isSafeInteger(passedCount) || !Number.isSafeInteger(failedCount) || passedCount < 0 || failedCount < 0
            || passedCount + failedCount < 1 || summary && (summary.error !== 0 || summary.total !== native.total)
            || check.status === 'FAIL' && failedCount === 0) continue;
          // A passing module binds its test files explicitly. For a failure without per-file attribution,
          // only a single signed test target can be identified from the batch.
          const files = check.status === 'PASS' && Array.isArray(data?.request_ut_sources)
            ? data.request_ut_sources.filter(source => source && Array.isArray(source.cases) && source.cases.length).map(source => source.file)
            : tests.length === 1 ? tests : [];
          for (const target of files) if (tests.includes(target) && tool.binding.targets.includes(target)) observed.set(target, file);
        } catch { /* An original that cannot be re-read supplies no execution fact. */ }
      }
    }
  }
  return observed;
}

/** A batch that preceded a same-scope execution error cannot supply the current aggregate pass. */
export function currentWorkUnitVerificationTools(projectRoot: string, history: readonly GoalRunEvent[], tools: readonly WorkUnitToolObservation[]): WorkUnitToolObservation[] {
  const byId = new Map(tools.filter(tool => tool.operation === 'ut').map(tool => [tool.invoke_id, tool]));
  const errored = new Set<string>();
  const superseded = new Set<string>();
  for (let index = history.length - 1; index >= 0; index--) {
    const event = history[index];
    if (event.type !== 'harness_end' || !event.invoke_id) continue;
    const tool = byId.get(event.invoke_id);
    if (!tool) continue;
    const scope = workUnitUtScope(history, tool.invoke_id);
    if (!scope) continue;
    if (!errored.has(scope) && utNativeErrorSummaries(projectRoot, tool)) errored.add(scope);
    if (tool.successful && errored.has(scope)) superseded.add(tool.invoke_id);
  }
  return tools.filter(tool => !superseded.has(tool.invoke_id));
}

function toolProcessProbe() {
  const probe = defaultProcessProbe();
  if (process.platform === 'win32') return probe;
  return { ...probe, identify(pid: number) {
    const row = spawnSync('ps', ['-p', String(pid), '-o', 'lstart=', '-o', 'comm=', '-o', 'args='],
      { encoding: 'utf8', timeout: 5000, windowsHide: true }).stdout?.trim();
    const match = /^(\S.{23})\s+(\S+)\s+(.+)$/.exec(row ?? '');
    const startedAtMs = Date.parse(match?.[1] ?? '');
    return match && Number.isFinite(startedAtMs) ? { pid, startedAtMs, executable: match[2], commandLine: match[3] } : null;
  } };
}

function toolProcessState(events: readonly GoalRunEvent[], invokeId: string): 'active' | 'gone' | 'unverified' {
  if (events.some(event => event.invoke_id === invokeId && ['agent_process_settled', 'orphan_reclaimed'].includes(event.type ?? ''))) return 'gone';
  const bound = events.find(event => event.invoke_id === invokeId && event.type === 'agent_process_bound');
  if (!bound || !('pid' in bound) || typeof bound.pid !== 'number') return 'unverified';
  const exists = process.platform === 'win32' ? pidExists : (pid: number) => {
    try { process.kill(-pid, 0); return true; } catch (error) { return (error as NodeJS.ErrnoException).code !== 'ESRCH'; }
  };
  const result = classifyGuardianBinding(bound as unknown as GuardianBoundRecord, toolProcessProbe(), exists);
  if (result.kind === 'guardian_gone') return 'gone';
  // A surviving POSIX group can still contain the tool's descendants after the leader exits.
  if (process.platform === 'win32' && result.kind === 'guardian_identity_unverifiable' && result.identity_mismatch) return 'gone';
  return result.kind === 'guardian_alive_matching' ? 'active' : 'unverified';
}

async function executeTool(input: Input, invokeId: string, args: string[], log: string): Promise<{ code: number | null; pending?: true }> {
  if (input.signal?.aborted || input.deadline && Date.parse(input.deadline) <= Date.now()) return { code: null };
  const env = Object.fromEntries(Object.entries(process.env).filter((entry): entry is [string, string] => entry[1] !== undefined));
  for (const key of Object.keys(env)) if (/^MAISON_(GOAL_|FEATURE|CURRENT_PHASE|PHASE_|RUN_ID|ORCHESTRATION)/i.test(key)) delete env[key];
  env.TS_NODE_PROJECT = path.join(input.frameworkRoot, 'harness', 'tsconfig.json');
  // Names the exact execution directory the runner chose; only an origin request makes the process a managed request tool.
  env.MAISON_WORK_UNIT_TOOL = JSON.stringify({ feature: input.feature, runId: input.runId, invokeId });
  const windows = process.platform === 'win32';
  const child = spawnHeadlessChild({ argv: [process.execPath, '-r', require.resolve('ts-node/register/transpile-only'), ...args], label: input.tool.operation },
    input.projectRoot, { extraEnv: env, ...(windows ? { containment: { runId: input.runId, invokeId } } : {}) });
  const processFacts = { invoke_id: invokeId, run_id: input.runId, phase: input.tool.operation, work_unit_evidence_tool: input.tool.operation };
  if (child.pid) {
    const processToken = windows ? `${input.runId}/${invokeId}` : args[args.indexOf('--report-dir') + 1];
    const identity = identifyWithRetry(child.pid, toolProcessProbe());
    input.emit({ type: 'agent_process_bound', ...processFacts, pid: child.pid, token: processToken,
      ...(identity?.commandLine?.includes(processToken) ? { started_at_ms: identity.startedAtMs, executable: identity.executable } : {}) });
  }
  const sink = fs.createWriteStream(log, { flags: 'wx' });
  child.stdout?.pipe(sink, { end: false });
  child.stderr?.pipe(sink, { end: false });
  let exited = false;
  const markExited = () => { exited = true; };
  child.once('exit', markExited);
  child.once('close', markExited);
  child.once('error', error => { markExited(); sink.write(String(error)); });
  const settle = createChildSettleWaiter(child, { outputStream: sink });
  const abort = () => {
    settle.armForceSettleAfterKill();
    if (child.pid) void killProcessTree(child.pid);
  };
  sink.on('error', abort);
  const timeout = input.deadline ? setTimeout(abort, Math.min(2 ** 31 - 1, Math.max(1, Date.parse(input.deadline) - Date.now()))) : undefined;
  input.signal?.addEventListener('abort', abort, { once: true });
  if (input.signal?.aborted) abort();
  try {
    const result = await settle.promise;
    if (!exited) return { code: null, pending: true };
    input.emit({ type: 'agent_process_settled', ...processFacts, exit_code: result.exitCode });
    return { code: result.spawn_error ? null : result.exitCode };
  } finally {
    if (timeout) clearTimeout(timeout);
    input.signal?.removeEventListener('abort', abort);
  }
}

export async function runWorkUnitTool(input: Input): Promise<WorkUnitToolObservation> {
  const { operation } = input.tool;
  if (input.signal?.aborted || input.deadline && Date.parse(input.deadline) <= Date.now()) return {
    invoke_id: input.invokeId, operation, executed: false, successful: false, evidence: [], detail: '原请求已取消或到达用户时限。',
  };
  const history = input.history();
  const previous = history.filter(event => event.type === 'harness_end' && event.work_unit_evidence_tool === operation
    && (event.invoke_id === input.invokeId || event.invoke_id?.startsWith(input.invokeId + '-')));
  const last = previous.at(-1);
  const prior = last?.work_unit_tool_result;
  const retry = !!input.retryAfter && !!last?.ts && Date.parse(last.ts) < Date.parse(input.retryAfter);
  const pending = history.find(event => event.type === 'harness_start' && event.work_unit_evidence_tool === operation && event.invoke_id
    && !history.some(later => later.type === 'harness_end' && later.invoke_id === event.invoke_id));
  const invokeId = !previous.length ? input.invokeId : `${input.invokeId}-${previous.length + 1}`;
  const facts = { phase: operation, invoke_id: invokeId, candidate_sha256: input.candidate, work_unit_evidence_tool: operation };
  const outcome: WorkUnitToolObservation = { invoke_id: invokeId, operation, executed: false, successful: false, evidence: [], detail: '' };
  if (!input.allowed.includes(operation)) return { ...outcome, detail: `当前原请求未授权 ${operation} 操作。` };
  const { projectRoot, frameworkRoot } = input;
  const relative = (file: string) => path.relative(projectRoot, file).replace(/\\/g, '/');
  const dir = realProjectPath(projectRoot, relative(workUnitToolDir(projectRoot, input.feature, input.runId, operation, invokeId)), 'independent report directory');
  const args = ['--project-root', projectRoot, '--report-dir', relative(dir)];
  const bound = input.originRequest && fs.existsSync(path.resolve(projectRoot, input.originRequest));
  if (input.originRequest && !bound) return { ...outcome, detail: '原工作单元请求原件尚不可读。' };
  if (bound) args.push('--request-file', input.originRequest!);
  if (operation !== 'compile') args.push('--phase', operation);
  let emitted = false;
  const installedManifest = path.join(frameworkRoot, 'RELEASE-MANIFEST.json');
  const declaredInputs = [...input.originRequest && bound ? [input.originRequest] : [],
    ...isInsideProjectRoot(projectRoot, installedManifest) && fs.existsSync(installedManifest) ? [relative(installedManifest)] : []];
  try {
    for (const file of input.candidateInputs ?? []) {
      declaredInputs.push(relative(realProjectPath(projectRoot, file, 'independent candidate input')));
    }
    const tests = input.tool.test_targets ?? [];
    const rebuildable = rebuildableSource(projectRoot, frameworkRoot);
    const scopedTargets = currentWorkUnitFiles(projectRoot, input.targets).filter(file => tests.includes(file) || !rebuildable(file));
    if (!scopedTargets.length) throw new Error('当前获准作用域缺少可供工具核对的文件。');
    const matchesSelection = (start: GoalRunEvent) => {
      const recorded = 'work_unit_subject' in start ? start.work_unit_subject as ToolSubject : undefined;
      return start.candidate_sha256 === input.candidate && recorded && recorded.origin_request === input.originRequest
        && stableStringify(recorded.installed_target) === stableStringify(input.installedTarget)
        && stableStringify(recorded.source_install_target) === stableStringify(input.sourceInstallTarget)
        && stableStringify(recorded.targets) === stableStringify(scopedTargets)
        && stableStringify(recorded.tests) === stableStringify(input.tool.test_targets ?? [])
        && (operation === 'compile' || stableStringify(recorded.selection) === stableStringify(input.tool));
    };
    if (!pending) {
      if (prior && history.some(start => start.type === 'harness_start' && start.invoke_id === last.invoke_id && matchesSelection(start))) {
        if (!prior.executed && !retry && !last.interrupted) return prior;
        if (prior.executed && workUnitToolCurrent(projectRoot, frameworkRoot, prior)) return prior;
      }
      const matching = [...history].reverse().find(event => event.type === 'harness_end' && event.work_unit_evidence_tool === operation
        && event.work_unit_tool_result?.executed && history.some(start => start.type === 'harness_start' && start.invoke_id === event.invoke_id && matchesSelection(start))
        && (!input.compileForTesting || !event.work_unit_tool_result.successful || event.work_unit_tool_result.binding?.artifacts?.length
          || previous.includes(event))
        && workUnitToolCurrent(projectRoot, frameworkRoot, event.work_unit_tool_result));
      const original = matching?.work_unit_tool_result;
      if (original && !input.freshObservation && !(input.explicitSelection && !previous.length && workUnitUtErrorFacts(projectRoot, original))) return original;
    }
    // A managed tool reads its targets from the signed start below; listing a whole released layer here could overflow the command line.
    if (!bound) for (const target of scopedTargets) args.push('--target', target);
    if (operation === 'ut') {
      for (const test of input.tool.test_targets ?? []) args.push('--test-target', relative(realProjectPath(projectRoot, test, 'independent unit test')));
      if (input.tool.test_targets?.length === 0 || !input.tool.test_targets) throw new Error('请选择本工作单元实际可执行的单测文件。');
    }
    if (pending) {
      const pendingId = pending.invoke_id!;
      const originalDir = workUnitToolDir(projectRoot, input.feature, input.runId, operation, pendingId);
      const originalOutcome = { ...outcome, invoke_id: pendingId };
      const originalFacts = { ...facts, invoke_id: pendingId, candidate_sha256: pending.candidate_sha256 };
      const recorded = 'work_unit_subject' in pending ? pending.work_unit_subject as ToolSubject : undefined;
      let state = toolProcessState(history, pendingId);
      while (state === 'active' && !input.signal?.aborted && (!input.deadline || Date.parse(input.deadline) > Date.now())) {
        await delay(input.deadline ? Math.min(1_000, Math.max(1, Date.parse(input.deadline) - Date.now())) : 1_000,
          undefined, { signal: input.signal }).catch(error => { if (!input.signal?.aborted) throw error; });
        state = toolProcessState(input.history(), pendingId);
      }
      const gone = state === 'gone';
      const hasBinding = history.some(event => event.type === 'agent_process_bound' && event.invoke_id === pendingId);
      if (pending.phase === operation && pending.work_unit_evidence_tool === operation && pending.candidate_sha256 && recorded) {
        const returned = returnedToolReport(projectRoot, originalDir, operation);
        if (returned && (!hasBinding || gone) && reportMatchesOriginal(projectRoot, originalDir, operation, recorded, returned.report)) {
          const recovered = readToolObservation({ ...input, tool: recorded.selection ?? input.tool }, pendingId, originalDir, recorded, returned.code, returned);
          input.emit({ type: 'harness_end', ...originalFacts, work_unit_tool_result: recovered });
          return matchesSelection(pending) && workUnitToolCurrent(projectRoot, frameworkRoot, recovered) ? recovered : runWorkUnitTool(input);
        }
      }
      if (gone) {
        const recovered = { ...originalOutcome, detail: '原工具已退出，本次中断且无可采信结果。', evidence: toolPaths(projectRoot, [relative(path.join(originalDir, 'invocation.log'))]) };
        input.emit({ type: 'harness_end', ...originalFacts, interrupted: true, work_unit_tool_result: recovered });
        return runWorkUnitTool(input);
      }
      return { ...originalOutcome, pending: true, detail: '原工具已发起。等原进程交回或核实其已退出后继续。' };
    }
    if (operation === 'testing') {
      if (!bound) throw new Error('设备实际执行需要当前原请求和候选包绑定。');
      const problems = workUnitSelectionProblems(projectRoot, input.tool, frameworkRoot, undefined, input.installedTarget?.bundle);
      if (problems.length) throw new Error(problems.join('；'));
      const testPlan = input.tool.device_plan?.length ? path.join(dir, 'independent-test-plan.md')
        : realProjectPath(projectRoot, input.tool.test_plan!, 'independent device test plan');
      if (input.tool.device_plan?.length) {
        fs.mkdirSync(dir, { recursive: true });
        fs.writeFileSync(testPlan, renderRequestDevicePlan(input.tool.device_plan), 'utf8');
      }
      args.push('--test-plan', relative(testPlan));
      declaredInputs.push(relative(testPlan));
      if (input.tool.cases) {
        const cases = relative(realProjectPath(projectRoot, input.tool.cases, 'independent device cases'));
        args.push('--cases', cases);
        declaredInputs.push(cases);
      }
    }
    fs.mkdirSync(dir, { recursive: true });
    const uniqueInputs = [...new Set(declaredInputs)];
    const inputs = toolPaths(projectRoot, uniqueInputs);
    if (inputs.length !== uniqueInputs.length) throw new Error('独立工具输入原件不可读。');
    const subject = { origin_request: input.originRequest, ...(input.installedTarget ? { installed_target: input.installedTarget } : {}),
      ...(input.sourceInstallTarget ? { source_install_target: input.sourceInstallTarget } : {}), targets: scopedTargets, tests, inputs,
      execution_inputs: readRequestExecutionInputs(projectRoot, frameworkRoot, operation, [...scopedTargets, ...tests]),
      selection: input.tool };
    input.emit({ type: 'harness_start', ...facts, work_unit_subject: subject });
    emitted = true;
    const script = operation === 'compile' ? path.join(frameworkRoot, 'harness', 'scripts', 'compile.ts')
      : path.join(frameworkRoot, 'harness', 'harness-runner.ts');
    const execution = await executeTool(input, invokeId, [script, ...args, ...(operation === 'compile' ? ['--json'] : [])], path.join(dir, 'invocation.log'));
    if (execution.pending) return { ...outcome, pending: true, detail: '原工具的退出尚未确认；保留该调用并在续接时核对。' };
    const settledWithinGrant = !input.signal?.aborted && (!input.deadline || Date.parse(input.deadline) > Date.now());
    Object.assign(outcome, readToolObservation(input, invokeId, dir, subject, settledWithinGrant ? execution.code : null));
  } catch (error) {
    // A tool that wrote no report still said why; its last output line reaches the author and verifier, not only the log.
    const log = path.join(dir, 'invocation.log');
    const said = fs.existsSync(log) ? fs.readFileSync(log, 'utf8').split(/\r?\n/).map(line => line.trim()).filter(Boolean).at(-1) : undefined;
    outcome.detail = [(error as Error).message, said && `工具输出最后一行：${said.slice(0, 300)}`].filter(Boolean).join('；');
    outcome.evidence = toolPaths(projectRoot, [relative(path.join(dir, 'invocation.log'))]);
  }
  if (emitted) input.emit({ type: 'harness_end', ...facts, work_unit_tool_result: outcome });
  (require('./requirement-home') as typeof import('./requirement-home')).refreshRequirementHome(projectRoot, input.feature);
  return outcome;
}
