import * as fs from 'fs';
import * as path from 'path';
import { createHash } from 'crypto';
import { isDeepStrictEqual } from 'node:util';
import { featureFilePath } from '../../config';
import { loadReleaseManifest, readFrameworkManifestSha256 } from '../utils/framework-integrity';
import { filterAuthoritativeEvents, loadEventsJsonlStrict, resolveEffectiveRunEnd, SUCCESSFUL_RUN_END_STATUSES } from '../utils/goal-runner-phase';
import { resolveToolScreenshot } from '../utils/hylyre-artifact-resolution';
import { requireV1ForGate, type StepResultV1 } from '../utils/hylyre-result-protocol';
import { isInsideProjectRoot, realProjectPath } from '../utils/project-relative-path';
import type { CheckResult } from '../utils/types';
import { readWorkUnitCompletion } from '../utils/work-unit-completion';
import { workUnitToolCurrent, workUnitToolDir } from '../utils/work-unit-tools';

type NativeFact =
  | { kind: 'action'; operation: string; control_id: string }
  | { kind: 'presence'; control_id: string; present: boolean }
  | { kind: 'visible_text'; text: string; present: boolean };

interface RequiredObservation {
  id: string;
  source_ref: string;
  facts: NativeFact[];
  screenshot?: boolean;
}

interface GoldenContract {
  observations: RequiredObservation[];
}

interface GoldenEvalInput {
  projectRoot: string;
  frameworkRoot?: string;
  feature: string;
  runId: string;
  expectedManifestSha: string;
  contractPath: string;
}

interface GoldenEvalItem {
  id: string;
  verdict: 'PASS' | 'FAIL';
  detail: string;
}

const hash = (value: Buffer) => createHash('sha256').update(value).digest('hex');
const isSha256 = (value: string) => /^[a-f0-9]{64}$/.test(value);
const relative = (root: string, file: string) => path.relative(root, file).split(path.sep).join('/');
const nonEmpty = (value: unknown): value is string => typeof value === 'string' && !!value.trim();
const comparable = (value: string) => value.trim().replace(/\s+/gu, ' ');

function validFact(fact: NativeFact): boolean {
  if (fact?.kind === 'visible_text') return nonEmpty(fact.text) && typeof fact.present === 'boolean';
  if (fact?.kind === 'presence') return nonEmpty(fact.control_id) && typeof fact.present === 'boolean';
  return fact?.kind === 'action' && nonEmpty(fact.operation) && nonEmpty(fact.control_id);
}

function readContract(bytes: Buffer): GoldenContract {
  const contract = JSON.parse(bytes.toString('utf8')) as GoldenContract;
  const rows = contract?.observations;
  if (!Array.isArray(rows) || !rows.length || rows.some(row => !row || !nonEmpty(row.id)
    || ['candidate_binding', 'run_binding', 'run_evidence'].includes(row.id)
    || !nonEmpty(row.source_ref)
    || !Array.isArray(row.facts) || !row.facts.every(validFact)
    || !row.facts.some(fact => fact.kind !== 'action' && fact.present)
    || row.screenshot !== undefined && typeof row.screenshot !== 'boolean')
    || new Set(rows.map(row => row.id)).size !== rows.length) {
    throw new Error('Golden 契约需要唯一编号、用户来源和可区分状态的正向事实。');
  }
  return contract;
}

function confirmedFacts(required: RequiredObservation, steps: StepResultV1[], texts: ReadonlySet<string> | undefined): boolean {
  let next = 0;
  let matchedFinalState = false;
  const lastAction = steps.map(step => step.role).lastIndexOf('action');
  const matched = required.facts.every(fact => {
    if (fact.kind === 'visible_text') {
      const found = texts?.has(comparable(fact.text)) === fact.present;
      if (found && fact.present) matchedFinalState = true;
      return found;
    }
    const index = steps.findIndex((step, index) => {
      if (index < next || step.outcome.status !== 'passed' || step.selector?.request.kind !== 'by_id'
        || step.selector.request.value !== fact.control_id) return false;
      const observation = step.outcome.observation;
      if (fact.kind === 'action') return observation.kind === 'action' && observation.operation === fact.operation && observation.performed === true
        && step.selector.resolution.selected?.id === fact.control_id;
      return observation.kind === 'assertion' && observation.matched === true
        && observation.assertion_type === (fact.present ? 'presence' : 'absence')
        && observation.facts?.observed_present === fact.present
        && (fact.present ? step.selector.resolution.selected?.id === fact.control_id : observation.facts.candidate_count === 0);
    });
    if (fact.kind === 'presence' && fact.present && index > lastAction) matchedFinalState = true;
    next = index + 1;
    return index >= 0;
  });
  return matched && (!required.screenshot || matchedFinalState);
}

export function evaluateConsumerGolden(input: GoldenEvalInput) {
  const { projectRoot, feature, runId, expectedManifestSha } = input;
  if (!/^[\w.-]+$/.test(runId) || runId.startsWith('.')) throw new Error('run-id 不是有效运行标识。');
  const frameworkRoot = input.frameworkRoot ?? path.resolve(__dirname, '../../..');
  const contractBytes = fs.readFileSync(input.contractPath);
  const contract = readContract(contractBytes);
  const manifest = loadReleaseManifest(frameworkRoot);
  const installed = readFrameworkManifestSha256(frameworkRoot);
  const manifestPath = relative(projectRoot, path.join(frameworkRoot, 'RELEASE-MANIFEST.json'));
  const boundManifest = manifest.raw !== null && hash(manifest.raw) === installed && isSha256(expectedManifestSha)
    && installed === expectedManifestSha;
  const items: GoldenEvalItem[] = [{
    id: 'candidate_binding', verdict: boundManifest ? 'PASS' : 'FAIL',
    detail: boundManifest ? '安装的 Maison manifest 与候选一致。' : '安装的 Maison manifest 缺失、损坏或与候选不一致。',
  }];
  const screenshot_hashes: Record<string, string> = {};
  let candidate: string | undefined;
  try {
    const runDir = featureFilePath(projectRoot, feature, 'goal-runs/' + runId);
    const loaded = loadEventsJsonlStrict(path.join(runDir, 'events.jsonl'));
    if (loaded.missing || loaded.corruptLines.length) throw new Error('运行事件不存在或无法读取。');
    const events = filterAuthoritativeEvents(loaded.events);
    const end = resolveEffectiveRunEnd(events);
    const lastObservation = events.map(event => event.type).lastIndexOf('work_unit_evidence');
    if (!end?.status || !SUCCESSFUL_RUN_END_STATUSES.has(end.status) || lastObservation < 0 || events.indexOf(end) <= lastObservation) {
      throw new Error('当前运行缺少独立核验后的成功终点。');
    }
    const completion = readWorkUnitCompletion(projectRoot, feature, runId);
    candidate = completion?.candidateSha256;
    if (!completion?.verificationComplete || !completion.completionEligible || !candidate) {
      throw new Error('当前候选尚未通过正式独立终判。');
    }
    items.push({ id: 'run_binding', verdict: 'PASS', detail: '当前候选的独立核验与运行终点均可读。' });

    const nativeCases = events.slice(0, lastObservation).flatMap((event, index) => {
      const tool = event.work_unit_tool_result;
      if (event.type !== 'harness_end' || event.phase !== 'testing' || event.candidate_sha256 !== candidate
        || !tool?.executed || tool.operation !== 'testing' || !tool.binding?.artifacts?.length
        || !tool.evidence.some(file => file.path === manifestPath && file.sha256 === installed)
        || !workUnitToolCurrent(projectRoot, frameworkRoot, tool)) return [];
      const invocation = tool.invoke_id;
      if (event.invoke_id !== invocation || !events.slice(0, index).some(start => start.type === 'harness_start'
        && start.phase === 'testing' && start.invoke_id === invocation && start.candidate_sha256 === candidate)) return [];
      const reportDir = workUnitToolDir(projectRoot, feature, runId, 'testing', invocation);
      const report = relative(projectRoot, path.join(reportDir, 'script-report.json'));
      if (!tool.evidence.some(file => file.path === report)) return [];
      const stored = JSON.parse(fs.readFileSync(realProjectPath(projectRoot, report, '真机报告'), 'utf8')) as { checks?: CheckResult[] };
      return (stored.checks ?? []).flatMap(check => {
        const row = check.structured as { request_device_case?: { tc_id: string }; request_device_case_source?: { original: string };
          request_device_screen_facts?: { last_action?: { step: number } } } | undefined;
        if (check.id !== 'request_device_native' || check.status !== 'PASS' || !row?.request_device_case?.tc_id) return [];
        const originals = tool.observations?.filter(file => check.affected_files?.includes(file.path)
          && tool.evidence.some(item => item.path === file.path && item.sha256 === file.sha256)
          && isInsideProjectRoot(reportDir, realProjectPath(projectRoot, file.path, '本次设备工具原件'))) ?? [];
        const original = originals.find(file => file.path === row.request_device_case_source?.original);
        if (!original) return [];
        const caseDir = path.posix.dirname(original.path);
        const loadSteps = (trace: string) => {
          if (!originals.some(file => file.path === trace)) return;
          const raw = JSON.parse(fs.readFileSync(realProjectPath(projectRoot, trace, '用例原生轨迹'), 'utf8'));
          if (raw?.artifacts?.use_fakes !== false) return;
          const checked = requireV1ForGate(raw, { frameworkRoot }).trace;
          const batch = checked?.cases.length === 1 ? checked.cases[0].steps : undefined;
          if (batch?.length && batch.every(step => step.device_session === true && step.outcome.status === 'passed')) return batch;
        };
        const after = loadSteps(`${caseDir}/native-trace.json`);
        if (!after) return [];
        const lastAction = row.request_device_screen_facts?.last_action;
        const before = lastAction ? loadSteps(`${caseDir}/before-action/native-trace.json`) : [];
        if (!before || lastAction && before.length !== Math.max(1, lastAction.step - 1)) return [];
        const combined = [...(lastAction?.step === 1 ? [] : before), ...after].map((step, index) => ({ ...step, index }));
        const native = JSON.parse(fs.readFileSync(realProjectPath(projectRoot, original.path, '用例实际步骤'), 'utf8')) as { id?: string; steps?: unknown };
        if (native.id !== row.request_device_case.tc_id || !isDeepStrictEqual(native.steps, combined)) return [];
        const caseOriginals = originals.filter(file => path.posix.dirname(file.path) === caseDir);
        const text = caseOriginals.find(file => path.posix.basename(file.path) === 'ui-texts.txt');
        const texts = text && new Set(fs.readFileSync(realProjectPath(projectRoot, text.path, '用例可见文字'), 'utf8')
          .split(/\r?\n/u).filter(line => line.includes('\t')).map(line => comparable(line.split('\t').slice(2).join('\t'))));
        return [{ originals: caseOriginals, steps: combined, texts }];
      });
    });
    for (const required of contract.observations) {
      const results = completion.workUnitResults.filter(row => row.status === 'satisfied'
        && (row.expectation.source_ref === required.source_ref
          || !required.source_ref.includes('#') && row.expectation.source_ref.split('#', 1)[0] === required.source_ref));
      if (!results.length) {
        items.push({ id: required.id, verdict: 'FAIL', detail: '缺该用户来源对应承诺的独立满足结论。' });
        continue;
      }
      const matched = nativeCases.filter(row => confirmedFacts(required, row.steps, row.texts));
      const proven = results.flatMap(result => {
        const cited = new Set(result.evidence.map(ref => ref.split('#', 1)[0]));
        return matched.flatMap(row => {
          const originals = row.originals.filter(file => cited.has(file.path));
          const shot = originals.find(file => path.posix.basename(file.path) === 'screenshot.png' && resolveToolScreenshot(projectRoot, file));
          return originals.length && (!required.screenshot || shot) ? [{ result, shot }] : [];
        });
      })[0];
      if (proven?.shot) screenshot_hashes[required.id] = proven.shot.sha256;
      items.push({ id: required.id, verdict: proven ? 'PASS' : 'FAIL',
        detail: proven ? proven.result.actual : '当前用例缺场外要求的原生动作、观察事实或独立方引用的截图。' });
    }
  } catch (error) {
    items.push({ id: 'run_evidence', verdict: 'FAIL', detail: (error as Error).message });
  }
  return {
    schema_version: '2.0', feature, run_id: runId, generated_at: new Date().toISOString(), candidate_sha256: candidate ?? null,
    installed_manifest_sha256: isSha256(installed) ? installed : null, expected_manifest_sha256: expectedManifestSha,
    contract_sha256: hash(contractBytes), screenshot_hashes, items,
    verdict: items.every(item => item.verdict === 'PASS') ? 'PASS' : 'FAIL',
  };
}

export function main(argv = process.argv.slice(2)): number {
  const get = (key: string) => argv[argv.indexOf('--' + key) + 1];
  const required = ['project-root', 'feature', 'run-id', 'contract', 'expected-manifest-sha', 'out'];
  if (required.some(flag => !argv.includes('--' + flag) || !get(flag) || get(flag).startsWith('--'))) {
    throw new Error('用法：evaluate.ts ' + required.map(flag => '--' + flag + ' <值>').join(' '));
  }
  const report = evaluateConsumerGolden({ projectRoot: path.resolve(get('project-root')), feature: get('feature'),
    runId: get('run-id'), contractPath: path.resolve(get('contract')), expectedManifestSha: get('expected-manifest-sha') });
  const out = path.resolve(get('out'));
  fs.mkdirSync(path.dirname(out), { recursive: true });
  fs.writeFileSync(out, JSON.stringify(report, null, 2) + '\n');
  console.log(report.verdict + ' ' + out);
  return report.verdict === 'PASS' ? 0 : 1;
}

if (require.main === module) {
  try { process.exitCode = main(); }
  catch (error) { console.error((error as Error).message); process.exitCode = 1; }
}
