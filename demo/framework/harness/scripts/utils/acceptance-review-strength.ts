import * as fs from 'fs';
import * as path from 'path';
import { createHash } from 'crypto';
import { isCapabilitySkipped } from '../../capability-registry';
import { loadFrameworkConfig, resolveFeatureArtifact } from '../../config';
import { loadResolvedProfile } from '../../profile-loader';
import { inferRepoLayout } from '../../repo-layout';
import { getLastProfileHarnessLoadError, tryLoadProfileHarnessModule, tryLoadUtHostImpl } from '../../profile-host-loader';
import { isUnitUtLayer } from './acceptance-layering';
import { coverageEvidenceRel } from './coverage-evidence';
import { extractUtItBlocks, staticUtItNames } from './ut-it-blocks';
import { hasExactUtScopeTag } from './ut-tag-match';
import { isInsideProjectRoot, validateProjectRelativePath } from './project-relative-path';
import { stableStringify } from './phase-evidence-manifest';
import { readCurrentUtCaseReport } from './ut-execution-evidence';
import { issueVerificationRejection, latestIssueAnswerIndex, readIndependentReviewOutputs, readableIssueEvidence, uniqueIssueVerification, type IssueVerificationEntry } from './repair-candidates';
import { collectNativeAcceptanceEvidence } from './verifier-material';
import { partitionConstructionFiles } from './repair-responsibility';
import { readRunBoundContracts } from './capability-resolution';
import { readScopeAcceptance } from './feature-track';
import { loadGoalManifestFromRun } from './goal-manifest';
import { SpecLoader } from './spec-loader';
import type { AcceptanceSpec, CheckContext } from './types';
import type { ExecutionScope } from './execution-scope';
import type { IdentityNeutralDigestReaders } from './identity-neutral-digest';

interface AcceptanceReviewInput {
  projectRoot: string;
  feature: string;
  frameworkRoot?: string;
  runId?: string;
  executionScope?: ExecutionScope;
  authorityReaders?: IdentityNeutralDigestReaders;
  utFreshness?: boolean;
  readGoalBaseline?: () => import('./goal-run-baseline').GoalRunBaseline;
  readReviewHistory?: () => import('./repair-candidates').ReviewRunHistory;
}

type StrengthReview = {
  issue: string;
  acceptance: AcceptanceSpec['criteria'][number] | AcceptanceSpec['boundaries'][number] | NonNullable<AcceptanceSpec['performance']>[number];
  tests: Array<{ file: string; name: string; candidate?: true }>;
  files: string[];
  priorProduction: string[];
  digest: string;
  attempted: boolean;
  verdict: IssueVerificationEntry | undefined;
  passed: boolean;
  rejectionReason?: string;
  conflicts?: Array<{ verdict: string; originals: string[] }>;
};

function citesTestName(evidence: string, name: string, currentNames: Iterable<string[]>): boolean {
  const calls = staticUtItNames(evidence);
  const matchingCalls = calls.filter(call => call.name === name);
  const literals = matchingCalls.map(call => evidence.slice(call.start, call.end));
  const otherNames: Array<{ start: number; end: number }> = [];
  for (const names of currentNames) for (const other of names) {
    if (other === name || !other.includes(name) && !literals.some(literal => other.includes(literal))) continue;
    for (let start = evidence.indexOf(other); start !== -1; start = evidence.indexOf(other, start + 1)) {
      otherNames.push({ start, end: start + other.length });
    }
  }
  const inside = (start: number, end: number, spans: readonly { start: number; end: number }[]) =>
    spans.some(span => span.start <= start && end <= span.end);
  if (matchingCalls.some(call => !inside(call.start, call.end, otherNames))) return true;
  const excluded = [...calls, ...otherNames];
  // A complete name in prose can contain it('…') as part of its own text.
  for (let start = evidence.indexOf(name); start !== -1; start = evidence.indexOf(name, start + 1)) {
    if (!inside(start, start + name.length, excluded)) return true;
  }
  return false;
}

/** Only a signed request that carries the contradiction can supersede both prior answers. */
export function acceptanceReviewConflictInstruction(issue: string, digest: string): string {
  return `重新裁定同一材料上的独立结论冲突：${issue}（当前材料 ${digest}）。对照两份原件，解释取舍并引用真实断言与生产证据。`;
}

export function selectSignedAcceptanceReviewVerdict<T extends { row: IssueVerificationEntry }>(
  evidence: readonly (T | null)[], latest: { entries: readonly IssueVerificationEntry[]; signedSegments: readonly unknown[] } | undefined,
  issue: string, digest: string,
): { verdict: T | null; conflicting: boolean } {
  const [latestVerdict] = evidence;
  const [first, ...other] = evidence.filter(verdict => verdict !== null);
  if (latestVerdict && latest?.signedSegments.includes(acceptanceReviewConflictInstruction(issue, digest))) {
    return { verdict: latestVerdict, conflicting: false };
  }
  const conflicting = !!first && other.some(item => item.row.verdict !== first.row.verdict);
  const explicitUnusable = !latestVerdict && latest?.entries.some(row => row.issue === issue);
  return { verdict: !explicitUnusable && !conflicting ? first ?? null : null, conflicting };
}

export function readTaggedAcceptanceStrength(input: AcceptanceReviewInput) {
  const { projectRoot, feature, runId, executionScope, authorityReaders } = input;
  const unit = executionScope?.obligations.some(item => item.kind === 'unit-evidence' && item.applicability === 'required');
  const review = executionScope?.obligations.some(item => item.owner_phase === 'review' && item.applicability === 'required');
  if (!unit || !review || !runId) return [];
  const gap = (issue: string, files: string[], owner: 'spec' | 'plan' | 'ut' | 'framework', action: 'verify' | 'repair' | 'wait', detail: string) =>
    ({ issue, files, gap: { owner, action, detail }, attempted: false as const, passed: false as const, verdict: undefined });
  const artifact = (file: string) => path.relative(projectRoot, resolveFeatureArtifact(projectRoot, feature, file).actualPath).replace(/\\/g, '/');
  let source: 'spec' | 'plan' | 'ut' | 'framework' = 'framework';
  let sourceFiles: string[] = [];
  try {
    const frameworkRoot = input.frameworkRoot ?? inferRepoLayout(projectRoot).frameworkRoot;
    const profile = loadResolvedProfile(projectRoot, loadFrameworkConfig(projectRoot), frameworkRoot);
    if (profile.phasesDisabled.has('review') || profile.phasesDisabled.has('ut')
      || isCapabilitySkipped(profile, 'ut.compile') || isCapabilitySkipped(profile, 'ut.run')) return [];
    source = 'spec';
    sourceFiles = [artifact('acceptance.yaml')];
    const scoped = readScopeAcceptance(projectRoot, { facts: executionScope!.obligations }, { feature, frameworkRoot, authorityReaders });
    if (!scoped) return [];
    const acceptance = [...(scoped.value.criteria ?? []), ...(scoped.value.boundaries ?? []), ...(scoped.value.performance ?? [])]
      .filter(item => isUnitUtLayer(item.ut_layer));
    if (!acceptance.length) return [];
    const isSafeFile = (file: string): boolean => {
      try {
        const rel = validateProjectRelativePath(projectRoot, file, 'acceptance test evidence');
        const absolute = path.resolve(projectRoot, rel);
        return isInsideProjectRoot(fs.realpathSync(projectRoot), fs.realpathSync(absolute)) && fs.statSync(absolute).isFile();
      } catch { return false; }
    };
    source = 'plan';
    sourceFiles = [artifact('contracts.yaml')];
    const contracts = readRunBoundContracts(projectRoot, frameworkRoot, feature, runId, authorityReaders, executionScope!);
    source = 'framework';
    sourceFiles = [];
    const host = tryLoadUtHostImpl(profile.profileDir);
    if (!host) throw new Error(getLastProfileHarnessLoadError() ?? '找不到当前 profile 的 UT 读取器');
    const ut = require('../check-ut') as typeof import('../check-ut');
    const harnessRoot = path.join(frameworkRoot, 'harness');
    const loader = new SpecLoader(projectRoot, undefined, undefined, frameworkRoot);
    const ctx: CheckContext = { projectRoot, feature, frameworkRoot, harnessRoot, phase: 'ut', resolvedProfile: profile,
      frameworkRel: path.relative(projectRoot, frameworkRoot).replace(/\\/g, '/'),
      phaseRule: loader.loadPhaseRule('ut'),
      featureSpec: { feature, acceptance: scoped.value, contracts } };
    source = 'ut';
    sourceFiles = [coverageEvidenceRel(projectRoot, feature, frameworkRoot)];
    const { allUtFiles, targetResolution } = ut.loadUtCoverageTargets(ctx, host, runId, input.readGoalBaseline);
    if (targetResolution.mode !== 'cover_feature_change') return [];
    const coverage = ut.inspectCoverageEvidence(ctx);
    if (coverage.status === 'invalid') return [gap('ut_coverage_evidence_present', [coverage.relPath], 'ut', 'repair',
      '修复当前 UT 覆盖映射后再核验断言强度。' + coverage.errors.join('；'))];
    const dags = ut.loadDagFiles(ctx);
    if (dags.issues.length) return [gap('dag_files_parseable', dags.issues.map(issue => issue.path), 'ut', 'repair',
      '修复当前 UT 的 DAG 后再核验断言强度。' + dags.issues.map(issue => issue.path + ' ' + issue.error).join('；'))];
    if (dags.files.some(({ dag }) => dag.use_case)) {
      source = 'plan';
      sourceFiles = [artifact('use-cases.yaml')];
      const { useCases, shape_issues } = loader.loadFeatureSpec(feature);
      const errors = shape_issues?.filter(issue => issue.includes('use-cases.yaml')) ?? [];
      if (errors.length) throw new Error(errors.join('；'));
      ctx.featureSpec.useCases = useCases;
      source = 'ut';
      sourceFiles = [coverage.relPath];
    }
    const resolveCases = ut.readUtAcceptanceCases(ctx, targetResolution.targetCaseView, dags.files, coverage);
    const candidates = acceptance.map(item => ({ item, ...resolveCases(item) }));
    const discovered = new Map(allUtFiles.map(file => [file.path, file.content]));
    let caseNames: Map<string, string[]> | undefined;
    const readCaseNames = () => caseNames ??= new Map(allUtFiles.map(file => [file.path, extractUtItBlocks(file.content).map(test => test.name)]));
    const parsed = new Map([...new Set(candidates.flatMap(candidate => candidate.cases.map(test => test.file)))].map(file => {
      sourceFiles = [file];
      if (!isSafeFile(file)) throw new Error('测试源码无法读取或越出项目范围 ' + file);
      const bytes = fs.readFileSync(path.resolve(projectRoot, file));
      if (bytes.toString('utf8') !== discovered.get(file)) throw new Error('测试源码已变化，重新读取 ' + file);
      return [file, createHash('sha256').update(bytes).digest('hex')] as const;
    }));
    sourceFiles = [coverage.relPath];
    const answers = readIndependentReviewOutputs(projectRoot, feature, runId, input.readReviewHistory?.());
    let executed: Map<string, Set<string>> | undefined;
    let signedExecution: ReturnType<typeof readCurrentUtCaseReport> | undefined;
    const currentExecution = () => {
      if (signedExecution === undefined) signedExecution = readCurrentUtCaseReport(input);
      return signedExecution;
    };
    const executions = (): Map<string, Set<string>> => {
      if (executed) return executed;
      executed = new Map();
      try {
        const native = tryLoadProfileHarnessModule<typeof import('../../../profiles/hmos-app/harness/execution-key')>(profile.profileDir, 'execution-key');
        const hdc = tryLoadProfileHarnessModule<typeof import('../../../profiles/hmos-app/harness/hdc-runner')>(profile.profileDir, 'hdc-runner');
        const host = tryLoadProfileHarnessModule<typeof import('../../../profiles/hmos-app/harness/ut-host-impl')>(profile.profileDir, 'ut-host-impl');
        if (!native || !hdc || !host) return executed;
        const observed = currentExecution();
        if (!observed) return executed;
        const { report } = observed;
        const originals = collectNativeAcceptanceEvidence({ ...input, phase: 'review', subjectId: null, testSources: [...parsed.keys()] }, observed);
        const originalPaths = new Set(originals.map(entry => entry.label));
        const key = originals.find(entry => entry.label.endsWith('/' + native.EXECUTION_KEY_FILE));
        if (!key) return executed;
        const record = JSON.parse(fs.readFileSync(path.resolve(projectRoot, key.label), 'utf8')) as import('../../../profiles/hmos-app/harness/execution-key').ExecutionKeyRecord;
        if (record.outcome !== 'success' || Date.parse(report.timestamp) < Date.parse(record.run_started_at)) return executed;
        if (record.goal_invocation && record.goal_invocation.run_id !== runId) {
          const lineage = new Set<string>();
          let manifest = loadGoalManifestFromRun(projectRoot, runId, { feature });
          const requirement = manifest.requirement;
          while (manifest.requirement === requirement && !lineage.has(manifest.run_id)) {
            lineage.add(manifest.run_id);
            if (!manifest.successor_of) break;
            manifest = loadGoalManifestFromRun(projectRoot, manifest.successor_of, { feature });
          }
          if (!lineage.has(record.goal_invocation.run_id)) return executed;
        }
        const modules = native.utExecutionModules(record);
        const owners = modules.flatMap(name => (contracts.modules ?? []).filter(module => module.name === name));
        if (owners.length !== modules.length || host.currentUtExecutionBuildSha(projectRoot, owners) !== record.inputs.hap_sha256_full
          || !record.inputs.hap_sha256_full) return executed;
        for (const module of modules) {
          const frozen = path.posix.dirname(key.label);
          const log = path.posix.join(frozen, 'frozen.hdc-test.' + module + '.log');
          const result = path.posix.join(frozen, 'frozen.ut-result.' + module + '.json');
          if (!originalPaths.has(log) || !originalPaths.has(result)) continue;
          const nativeResult = hdc.parseHypiumStdout(fs.readFileSync(path.resolve(projectRoot, log), 'utf8'));
          if (nativeResult && nativeResult.failed === 0 && nativeResult.total > 0
            && host.utModuleRoundSucceeded(JSON.parse(fs.readFileSync(path.resolve(projectRoot, result), 'utf8')))) {
            executed.set(module, new Set((nativeResult.passed_tests ?? []).map(test => test.test)));
          }
        }
      } catch { /* A missing or damaged execution original leaves the source verdict reusable. */ }
      return executed;
    };
    return candidates.flatMap<StrengthReview | ReturnType<typeof gap>>(({ item, cases, required, evidenceFiles }) => {
      const id = item.id.toUpperCase();
      const issue = 'acceptance_test_strength_' + id;
      if (!cases.length) return required ? [gap(issue, evidenceFiles, 'ut', 'repair', `${id} 找不到可核验的实际 it()。请将对应的覆盖映射或分支指向当前责任域的具名用例，再跑 UT。`)] : [];
      const testFiles = [...new Set(cases.map(test => test.file))].sort();
      const indirect = cases.filter(test => !hasExactUtScopeTag(test.name, item.id))
        .map(test => test.file + '#' + test.name).sort();
      const candidateNames = cases.filter(test => 'candidate' in test).map(test => test.file + '#' + test.name).sort();
      const digest = createHash('sha256').update(stableStringify({ item, tests: testFiles.map(file => [file, parsed.get(file)]),
        ...(indirect.length ? { indirect } : {}), ...(candidateNames.length ? { candidates: candidateNames } : {}) })).digest('hex');
      const issued = answers.filter(answer => answer.material[issue]);
      const signed = issued.filter(answer => answer.material[issue].includes(digest));
      const priorProduction = new Set<string>();
      const evaluated = signed.map(answer => {
        const reason = issueVerificationRejection(answer, issue);
        const row = uniqueIssueVerification(answer.entries, issue);
        if (!row) return { verdict: null, reason };
        const declared = [...new Set((row.production_paths ?? []).flatMap(raw => {
          try { return path.posix.normalize(validateProjectRelativePath(projectRoot, raw, 'production_paths')); }
          catch { return []; }
        }))];
        const production = partitionConstructionFiles(projectRoot, profile.profileDir, { ...contracts, files: declared }).implementation
          .filter(file => !testFiles.includes(file) && /\.(?:[cm]?[jt]sx?|ets)$/.test(file))
          .filter(file => signed.some(candidate => candidate.includesFile(file)) || isSafeFile(file));
        for (const file of production) priorProduction.add(file);

        const staleTests = testFiles.filter(file => !answer.matchesCurrent(file));
        if (staleTests.length) return { verdict: null, reason: `测试文件与该轮签发材料不匹配：${staleTests.join('、')}。` };
        const missing = production.filter(file => !answer.includesFile(file));
        if (missing.length) return { verdict: null, reason: `生产依据未纳入该轮签发快照：${missing.join('、')}。` };
        const stale = production.filter(file => !answer.matchesCurrent(file));
        if (stale.length) return { verdict: null, reason: `生产依据与该轮签发时的内容不同或已缺失：${stale.join('、')}。` };
        if (row.verdict !== 'refuted') return { verdict: { row, asserted: [] } };

        const evidence = row.evidence!;
        const asserted = cases.filter(test => citesTestName(evidence, test.name, readCaseNames().values()));
        if (!asserted.length) return { verdict: null,
          reason: `evidence 缺少当前 it() 的准确名称：${cases.map(test => test.name).join('、')}。` };
        const diagnostics: string[] = [];
        const paths = new Set(readableIssueEvidence(projectRoot, evidence, { feature, diagnostics }).map(ref => ref.label));
        if (!production.some(file => paths.has(file))) return { verdict: null,
          reason: `evidence 至少需要一处已声明生产源码的有效源码行${production.length ? `：${production.join('、')}` : '，请核对 production_paths'}。` + diagnostics.join('；') };
        return { verdict: { row, asserted } };
      });
      const verdicts = evaluated.map(result => result.verdict);
      const latest = Math.max(0, latestIssueAnswerIndex(signed, issue));
      const { verdict, conflicting } = selectSignedAcceptanceReviewVerdict(verdicts.slice(latest), signed[latest], issue, digest);
      const conflicts = conflicting ? signed.flatMap((answer, index) => {
        const observed = verdicts[index];
        return observed ? [{ verdict: observed.row.verdict, originals: answer.originals }] : [];
      }) : undefined;
      const observed = input.utFreshness !== false && verdict?.row.verdict === 'refuted' ? currentExecution() : null;
      const passed = !!observed && verdict!.asserted.every(test => {
        const exact = observed.report.checks.filter(check => check.id === test.name && check.status === 'PASS' && check.affected_files?.includes(test.file));
        if (!observed.current(test.file) || exact.length !== 1) return false;
        const owners = contracts.modules?.filter(candidate => test.file.startsWith(candidate.package_path.replace(/\/$/, '') + '/')) ?? [];
        if (owners.length !== 1) return false;
        const modulePath = owners[0].package_path.replace(/\/$/, '') + '/';
        const named = [...readCaseNames()].flatMap(([file, names]) => file.startsWith(modulePath) ? names.filter(name => name === test.name) : []);
        if (named.length !== 1) return false;
        if (observed.passed.includes(exact[0]) && observed.originals(exact[0]).length) return true;
        return executions().get(owners[0].name)?.has(test.name) === true;
      });
      const rejectionReason = !verdict ? evaluated[latest]?.reason ?? (conflicting
        ? '同一签发材料的独立结论相互冲突，请对照原件重新裁定。'
        : !signed.length && issued.length
        ? `该题的已签发输入已变化，请核对当前验收及其测试：${testFiles.join('、')}。` : undefined) : undefined;
      return [{ issue, acceptance: item, tests: cases, files: testFiles, priorProduction: [...priorProduction], digest, attempted: !!verdict, verdict: verdict?.row, passed,
        ...(rejectionReason ? { rejectionReason } : {}),
        ...(conflicts ? { conflicts } : {}) }];
    });
  } catch (error) {
    const detail = error instanceof Error ? error.message : String(error);
    const issue = source === 'ut' ? 'ut_coverage_evidence_resolves' : source === 'framework' ? 'ut_profile_host_missing' : 'required_check_conclusion';
    return [gap(issue, sourceFiles, source, source === 'framework' ? 'wait' : 'verify',
      `当前验收断言强度材料不可读。恢复 ${source} 的原输入后重验：${detail}`)];
  }
}
