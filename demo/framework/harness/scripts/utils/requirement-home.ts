/**
 * Requirement home page (plan 4688c97d §6): one generated README per requirement, rebuilt from the
 * originals on disk whenever a result lands. It is a projection only — never a completion source.
 */
import * as fs from 'fs';
import * as path from 'path';
import { featureDir, featureFilePath, featurePhaseReportsDir } from '../../config';
import { resolveProbeFrameworkRoot } from '../../repo-layout';
import { tryParseCuFeatureId } from './feature-identity';
import { deriveChangeUnitFeatureId } from './change-unit-path';
import { findLastRunEnd, resolveEffectiveRunEnd, type GoalRunEvent } from './goal-runner-phase';
import type { CheckResult } from './types';
import type { WorkUnitCompletion } from './work-unit-completion';
import type { WorkUnitToolObservation } from './work-unit-tools';

const STEPS = ['compile', 'ut', 'testing', 'review'] as const;
type Row = Record<string, unknown>;

/** The page belongs to the requirement; a CU result is listed on its parent's page. */
export function requirementHomePath(projectRoot: string, feature: string): string {
  return featureFilePath(projectRoot, tryParseCuFeatureId(feature)?.blueprintId ?? feature, 'README.md');
}

function readJson(file: string): Row | undefined {
  try { return JSON.parse(fs.readFileSync(file, 'utf8')) as Row; } catch { return undefined; }
}
function cell(value: unknown): string { return String(value ?? '').replace(/\|/g, '\\|').replace(/\s*\n\s*/g, ' '); }
function homeLink(home: string, file: string): string { return path.relative(path.dirname(home), file).replace(/\\/g, '/'); }
function dirs(dir: string): string[] {
  try { return fs.readdirSync(dir, { withFileTypes: true }).filter(entry => entry.isDirectory()).map(entry => entry.name).sort(); } catch { return []; }
}

interface RunFacts { id: string; dir: string; events: GoalRunEvent[] }

function goalRuns(projectRoot: string, feature: string): RunFacts[] {
  const { loadAuthoritativeEvents } = require('./goal-runner-phase') as typeof import('./goal-runner-phase');
  const root = featureFilePath(projectRoot, feature, 'goal-runs');
  return dirs(root).flatMap(id => {
    const dir = path.join(root, id);
    if (!readJson(path.join(dir, 'manifest.json'))) return [];
    let events: GoalRunEvent[] = [];
    try { events = loadAuthoritativeEvents(path.join(dir, 'events.jsonl')); } catch { /* An unreadable log shows as no events. */ }
    return [{ id, dir, events }];
  });
}

/** Units of one requirement: the root plus every CU directory that holds a change-unit.yaml. */
function units(projectRoot: string, root: string): Array<{ feature: string; label: string }> {
  const base = featureDir(projectRoot, root);
  return [{ feature: root, label: '整体需求' }, ...dirs(base)
    .filter(name => fs.existsSync(path.join(base, name, 'change-unit.yaml')))
    .map(name => ({ feature: deriveChangeUnitFeatureId(root, name), label: `CU ${name}` }))];
}

function caseLines(step: string, checks: CheckResult[]): string[] {
  return checks.flatMap(check => {
    const structured = check.structured as Row | undefined;
    if (step === 'testing' && check.id === 'request_device_native') {
      const tc = (structured?.request_device_case as Row | undefined)?.tc_id;
      return [`用例 ${cell(tc ?? check.id)}：${check.status}${check.details ? ` — ${cell(check.details).slice(0, 160)}` : ''}`];
    }
    if (step === 'testing' && check.id === 'request_device_acceptance') {
      return [`验收 ${cell(String(structured?.acceptance_id ?? check.id))}：${check.status === 'WARN' ? '本次未测' : check.status}`];
    }
    if (step === 'ut' && check.id === 'request_ut_native') {
      const sources = Array.isArray(structured?.request_ut_sources) ? structured!.request_ut_sources as Array<{ file?: string; cases?: string[] }> : [];
      if (!sources.length) return [`UT：${check.status}，${cell(check.details)}（类级统计，逐名未核实）`];
      return sources.flatMap(source => Array.isArray(source.cases) && source.cases.length
        ? source.cases.map(name => `UT ${cell(source.file)} › ${cell(name)}：${check.status}`)
        : [`UT ${cell(source.file)}：${check.status}（类级统计，逐名未核实）`]);
    }
    return [];
  });
}

interface Execution {
  step: string; name: string; link: string; original: string; mode: string; executed: string; result: string; brief: string; identity: string; cases: string[];
  runId?: string; candidate?: string; issuedAt?: string; tool?: WorkUnitToolObservation;
}

function readExecution(projectRoot: string, home: string, step: string, dir: string, runs: RunFacts[]): Execution {
  const name = path.basename(dir);
  const link = homeLink(home, dir) + '/';
  const prefixed = runs.filter(item => name.startsWith(`${item.id}-`));
  const matching = prefixed.flatMap(run => {
    const invokeId = name.slice(run.id.length + 1);
    const started = run.events.find(event => event.type === 'harness_start' && event.phase === step && event.invoke_id === invokeId
      && event.work_unit_evidence_tool === step);
    return started ? [{ run, started }] : [];
  });
  const execution = matching.length === 1 ? matching[0] : undefined;
  const run = execution?.run ?? (matching.length === 0 && prefixed.length === 1 ? prefixed[0] : undefined);
  const mode = name.startsWith('adhoc-') ? '即席' : run ? `Goal ${run.id}` : '具名';
  const started = execution?.started;
  const returned = execution && [...execution.run.events].reverse().find(event => event.type === 'harness_end'
    && event.phase === step && event.invoke_id === started?.invoke_id && event.candidate_sha256 === started?.candidate_sha256
    && event.work_unit_evidence_tool === step)?.work_unit_tool_result;
  const tool = returned?.invoke_id === started?.invoke_id && returned?.operation === step ? returned : undefined;
  const compile = readJson(path.join(dir, 'compile-report.json'));
  const script = readJson(path.join(dir, 'script-report.json'));
  const checks = ((compile ?? script)?.checks as CheckResult[] | undefined) ?? [];
  const packages = tool?.binding?.artifacts?.map(ref => ref.sha256)
    ?? ([compile?.execution_artifact, ...Array.isArray(script?.execution_artifacts) ? script.execution_artifacts : []]
      .map(item => (item as Row | undefined)?.sha256).filter((value): value is string => typeof value === 'string'));
  const identity = [started?.candidate_sha256 ? `候选 ${String(started.candidate_sha256).slice(0, 12)}` : '',
    ...new Set(packages.map(sha => `包 ${sha.slice(0, 12)}`))].filter(Boolean).join('；') || '未定位';
  const assertion = checks.find(check => check.id === 'request_test_execution');
  let executed = '未知', result = '见原件';
  if (compile) {
    const execution = compile.execution as Row | undefined;
    executed = execution?.executed === true ? '是' : '否';
    result = execution?.executed === true ? (execution.exitCode === 0 && !checks.some(check => check.status === 'FAIL') ? '构建成功' : '构建失败') : '未执行';
  } else if (script) {
    executed = assertion ? '是' : checks.some(check => check.id === 'request_test_not_executed') ? '否' : '未知';
    result = assertion ? `${assertion.status}（${cell(assertion.details)}）` : String((script.summary as Row | undefined)?.verdict ?? '见原件');
  } else if (fs.existsSync(path.join(dir, 'review.md'))) {
    executed = '是'; result = '见检视报告';
  } else if (fs.existsSync(path.join(dir, 'hylyre', 'test-report.md'))) {
    executed = '是'; result = '见即席报告（仅诊断，未独立核验）';
  }
  const original = [compile && 'compile-report.json', script && 'script-report.json', 'review.md', 'invocation.log']
    .find((file): file is string => typeof file === 'string' && fs.existsSync(path.join(dir, file)));
  const counts = assertion?.details?.match(/total=(\d+), failed=(\d+)/);
  const fromOriginal = original && tool?.evidence.some(ref => ref.path === path.relative(projectRoot, path.join(dir, original)).replace(/\\/g, '/'));
  const failedCases = step === 'testing' && (!tool || fromOriginal) ? checks.flatMap(check => {
    const id = (check.structured as { request_device_case?: { tc_id?: string } } | undefined)?.request_device_case?.tc_id;
    return check.id === 'request_device_native' && check.status === 'FAIL' && id ? [id] : [];
  }) : [];
  const brief = tool && !fromOriginal ? (tool.successful ? '通过' : '未通过')
    : counts ? `${Number(counts[1]) - Number(counts[2])}/${counts[1]} 通过${tool?.successful === false && Number(counts[2]) === 0 ? '（专项未通过）' : ''}` : result;
  const cases = caseLines(step, checks);
  if (tool && !tool.successful && tool.detail.includes('。续点 ')) cases.push(cell(tool.detail));
  return { step, name, link, original: original ? link + original : link, mode, executed, result,
    brief: failedCases.length ? `${brief}（失败 ${failedCases.slice(0, 3).join('、')}${failedCases.length > 3 ? '等' : ''}）` : brief, identity, cases,
    runId: started ? run?.id : undefined, candidate: started?.candidate_sha256, issuedAt: started?.ts, tool };
}

function readConclusion(projectRoot: string, feature: string): { completion?: WorkUnitCompletion; unavailable?: string } {
  const { readWorkUnitCompletion } = require('./work-unit-completion') as typeof import('./work-unit-completion');
  try {
    return { completion: readWorkUnitCompletion(projectRoot, feature) };
  } catch (error) { return { unavailable: cell((error as Error).message) }; }
}

function conclusionSummary({ completion, unavailable }: ReturnType<typeof readConclusion>, run?: RunFacts, verificationOnly = false): string {
  if (!completion) return unavailable ? `独立结论暂不可读（${unavailable}）` : '尚无独立核验结论（未经独立核验）。';
  const start = run?.id === completion.runId ? run.events.find(event => event.type === 'work_unit_start') : undefined;
  const count = (status: string) => completion.workUnitResults.filter(item => item.status === status).length;
  const verification = start && 'completion_target' in start && start.completion_target === 'direct'
    ? ['未经独立核验（按实际检查判定）']
    : [`独立核验满足 ${count('satisfied')}、反例 ${count('counterexample')}、缺证 ${count('missing_evidence')}`,
      `核验${completion.verificationComplete ? '已完整' : '未完整'}`];
  return [completion.candidateSha256 && `当前候选 ${completion.candidateSha256.slice(0, 12)}`,
    ...verification,
    !verificationOnly && `交付${completion.completionEligible ? '已满足完成条件' : '未达到完成条件'}`].filter(Boolean).join(' · ');
}

function conclusionLines(projectRoot: string, home: string, feature: string, completion?: WorkUnitCompletion): string[] {
  if (!completion) return [];
  const { HELD } = require('./work-unit-completion') as typeof import('./work-unit-completion');
  const results = completion.workUnitResults;
  const runDir = featureFilePath(projectRoot, feature, `goal-runs/${completion.runId}`);
  const relative = (ref: string) => {
    const file = ref.split('#')[0];
    const target = fs.existsSync(path.resolve(runDir, file)) ? path.resolve(runDir, file) : path.resolve(projectRoot, file);
    return fs.existsSync(target) ? `[${cell(path.basename(file))}](${homeLink(home, target)})` : cell(ref);
  };
  const quality = completion.qualityDefects ?? [];
  const withoutScreen = completion.satisfiedWithoutPostActionScreen ?? [];
  const counts = completion.evidenceCounts;
  return [
    ...(counts ? [`- 独立方发起真机批次 ${counts.independentDeviceBatches} · 当前正式判定中引用作者原件的承诺 ${counts.promisesUsingAuthorOriginals} · 判词中因过期拒用的不同原件路径 ${counts.expiredOriginalsRejected}`] : []),
    ...(results.length ? ['', '| 承诺 | 结论 | 实际 | 关闭条件 | 原件 |', '|---|---|---|---|---|', ...results.map(item =>
      `| ${cell(item.expectation.source_ref)}：${cell(item.expectation.action)} → ${cell(item.expectation.expected_result)} | ${item.status} | ${cell(item.actual).slice(0, 200)} | ${cell(item.expectation.close_condition)} | ${item.evidence.map(relative).join('<br>')} |`), ''] : []),
    ...(withoutScreen.length ? ['- 未引用动作后画面而判满足的承诺', ...withoutScreen.map(item =>
      `  - 独立预期 ${item.expectation_number}，原件 ${item.evidence.map(relative).join('、')}`)] : []),
    `- 通读质量缺陷（未关闭）：${quality.length}，其中有具体反例 ${quality.filter(item => item.counterexample).length}；建议：${(completion.qualitySuggestions ?? []).length}`,
    ...quality.map(item => `  - ${cell(item.location)}：${cell(item.counterexample)}；关闭条件 ${cell(item.close_condition)}${item.held ? cell(HELD) : ''}`),
  ];
}

function authorityNotes(run?: RunFacts): string[] {
  if (!run) return [];
  const { constructionAuthorityNotes } = require('./work-unit-construction') as typeof import('./work-unit-construction');
  try {
    const notes = constructionAuthorityNotes(run.dir, run.events).map(item => `${cell(item.attempted)}；${cell(item.reason)}`);
    return notes.length ? ['- 作者交回的授权说明', ...[...new Set(notes)].map(note => `  - ${note}`)] : [];
  } catch { return []; }
}

function describeRun(home: string, run: RunFacts) {
  const end = resolveEffectiveRunEnd(run.events);
  const json = path.join(run.dir, 'goal-report.json');
  const md = path.join(run.dir, 'goal-report.md');
  // A later start supersedes the saved terminal report until that same run writes another.
  const report = end || !findLastRunEnd(run.events) ? readJson(json) : undefined;
  const recovery = report?.recovery as Row | undefined;
  const failure = report?.independent_failure as Row | undefined;
  const original = typeof failure?.original === 'string' ? `（[原件](${homeLink(home, path.join(run.dir, failure.original))}/)）` : '';
  const status = cell(end?.status ?? report?.status ?? '运行中或未出报告');
  const reason = cell(end?.halt_reason ?? report?.halt_reason ?? report?.interruption);
  const stop = cell(report?.interruption ?? (end && 'error' in end ? end.error : undefined) ?? recovery?.halt_guidance ?? reason);
  const reportFile = report && fs.existsSync(md) ? md : report ? json : path.join(run.dir, 'events.jsonl');
  const link = `[${path.basename(reportFile)}](${homeLink(home, reportFile)})`;
  return { status, reason, stop, next: cell(report?.next_action), phase: cell((report?.current as Row | undefined)?.phase ?? report?.stage),
    failure: failure?.summary ? `${cell(failure.summary)}${original}` : '', link };
}

function toolSummary(projectRoot: string, executions: Execution[], completion?: WorkUnitCompletion, detailedGaps = true): string[] {
  const { workUnitToolCurrent } = require('./work-unit-tools') as typeof import('./work-unit-tools');
  const frameworkRoot = resolveProbeFrameworkRoot(projectRoot);
  const names: Record<string, string> = { compile: '编译', ut: 'UT', testing: '真机' };
  return Object.entries(names).flatMap(([step, label]) => {
    const records = executions.filter(item => item.step === step)
      .sort((left, right) => (right.issuedAt ?? '').localeCompare(left.issuedAt ?? '') || right.name.localeCompare(left.name));
    const sameCandidate = records.filter(item => !!completion?.candidateSha256 && item.candidate === completion.candidateSha256
      && item.runId === completion.runId);
    const current = sameCandidate.find(item => !!item.tool?.executed && workUnitToolCurrent(projectRoot, frameworkRoot, item.tool));
    const recent = current ?? records.find(item => item.tool?.executed || item.mode === '具名' && item.executed === '是');
    const lastAttempt = sameCandidate[0];
    if (!recent && !lastAttempt && !completion?.candidateSha256) return [];
    const result = recent ? ` · ${current ? '当前实跑' : recent.mode === '具名' ? '具名实跑' : '历史实跑'} ${cell(recent.brief)}（${recent.identity}） [原件](${recent.original})` : '';
    const gap = detailedGaps && !current && lastAttempt?.tool?.detail.split('；').find(part => part.includes('。续点 '));
    return [`- **${label}**${!current && completion?.candidateSha256 ? ' · 当前候选缺可采信的实跑结果' : ''}${result}`,
      ...(gap ? [`  - ${cell(gap)} [本次原件](${lastAttempt!.original})`] : [])];
  });
}

export function renderRequirementHome(projectRoot: string, feature: string): string {
  const root = tryParseCuFeatureId(feature)?.blueprintId ?? feature;
  const home = requirementHomePath(projectRoot, root);
  const runs = goalRuns(projectRoot, root);
  const blueprint = path.join(featureDir(projectRoot, root), 'blueprint', 'component-blueprint.yaml');
  const review = path.join(path.dirname(blueprint), 'component-blueprint.review.md');
  const design = [fs.existsSync(blueprint) ? `[当前蓝图](${homeLink(home, blueprint)})` : '',
    fs.existsSync(review) ? `[人读稿](${homeLink(home, review)})` : ''].filter(Boolean).join(' · ');
  const runLines = runs.map(run => {
    const { status, reason, failure, link } = describeRun(home, run);
    return `| ${run.id} | ${status} | ${[reason, failure].filter(Boolean).join(' · ')} | ${link} |`;
  });
  const views = units(projectRoot, root).map(unit => {
    const unitRuns = unit.feature === root ? runs : goalRuns(projectRoot, unit.feature);
    const conclusion = readConclusion(projectRoot, unit.feature);
    const current = unitRuns.find(run => run.id === conclusion.completion?.runId) ?? unitRuns.at(-1);
    const executions = STEPS.flatMap(step => {
      const base = featurePhaseReportsDir(projectRoot, unit.feature, step);
      return dirs(base).map(name => readExecution(projectRoot, home, step, path.join(base, name), unitRuns));
    });
    return { ...unit, conclusion, current, executions };
  });
  const [overall, ...children] = views;
  const status = overall.current && describeRun(home, overall.current);
  const completion = overall.conclusion.completion;
  const { readInitialDesignPresentation } = require('./initial-design-delivery') as typeof import('./initial-design-delivery');
  const presentation = overall.current && readInitialDesignPresentation(projectRoot, root, overall.current.id, completion?.candidateSha256, overall.current.events);
  const verification = presentation?.verification === true;
  const wait = presentation?.wait;
  const operations = homeLink(home, path.join(resolveProbeFrameworkRoot(projectRoot), 'skills/reference/goal-mode-operations.md')) + '#停机后继续';
  const conflict = completion?.completionBlocking.find(item => item.id === 'phase_write_violation');
  const defect = !verification && completion?.qualityDefects?.find(item => !item.held);
  const repair = !verification && !children.length && completion?.workUnitResults.find(item => item.author_action === true
    || item.status === 'counterexample' && item.author_action !== false);
  const independent = [...conclusionLines(projectRoot, home, root, completion), ...authorityNotes(overall.current)];
  const sections = views.map(({ feature, label, executions, current, conclusion }) =>
    [`### ${label}`, '', ...(feature === root ? [] : [`- ${conclusionSummary(conclusion, current)}`]),
      ...(executions.length ? ['| 步骤 | 执行 | 方式 | 是否实跑 | 结果 | 受测身份 |', '|---|---|---|---|---|---|',
        ...executions.map(item => `| ${item.step} | [${cell(item.name)}](${item.link}) | ${item.mode} | ${item.executed} | ${cell(item.result)} | ${item.identity} |`), '',
        ...executions.filter(item => item.cases.length).flatMap(item => [`- ${item.step} ${item.name}`, ...item.cases.map(line => `  - ${line}`)])]
        : ['- 尚无实际执行原件。']),
      ...(feature === root ? [] : ['', '#### 独立结论', '', ...conclusionLines(projectRoot, home, feature, conclusion.completion), ...authorityNotes(current)]), ''].join('\n'));
  return [`# ${root}`, '',
    '## 当前交付', '',
    ...(status ? [`- **运行** · ${status.status}${verification ? ' · 独立核验' : status.phase ? ` · ${status.phase}` : ''} · ${status.link}`] : []),
    `- ${conclusionSummary(overall.conclusion, overall.current, verification)}`,
    ...(wait ? [`- **停因与续点** · ${wait.next} [运行指引](${operations})`,
      ...wait.causes.map(cause => `  - **${cause.step}** · ${cell(cause.detail)}${cause.owner ? ` · ${cause.owner}可补` : ''}`
        + (cause.original ? ` [本次原件](${homeLink(home, path.resolve(projectRoot, cause.original))})` : ''))]
      : status && status.status !== 'COMPLETED' && (status.stop || !presentation && status.next)
        ? [`- **停因与续点** · ${[status.stop, !presentation && status.next].filter(Boolean).join(' · ')}`] : []),
    ...(status?.failure ? [`- ${status.failure}`] : []),
    ...(conflict ? [`- ${cell(conflict.detail)}`] : []),
    ...(defect ? [`- 原施工作者可补通读发现的问题 · ${cell(defect.location)} [关闭条件](#独立结论)`] : []),
    ...(repair ? [`- 原施工作者可补「${cell(repair.expectation.expected_result).slice(0, 120)}」 [当前反例与关闭条件](#独立结论)`] : []),
    ...toolSummary(projectRoot, overall.executions, completion, !wait),
    ...(children.length ? [`- 变更单元 · ${children.map(unit => `[${unit.label}](#${unit.label.toLowerCase().replace(/\s+/g, '-')})`).join(' · ')}`] : []),
    ...(design ? ['', design] : []), '',
    ...(independent.length ? ['## 独立结论', '', ...independent, ''] : []),
    '## 实际执行原件与逐项结果', '', ...sections, '',
    ...(runLines.length ? ['## 运行记录', '', '| run | 状态 | 停止原因 | 报告 |', '|---|---|---|---|', ...runLines] : [])].join('\n').replace(/\n{3,}/g, '\n\n').trimEnd() + '\n';
}

/** Rebuild after a result lands. A failed projection never stops the caller. */
export function refreshRequirementHome(projectRoot: string, feature: string | undefined): string | undefined {
  if (!feature || feature === '_adhoc' || feature.startsWith('_')) return;
  try {
    const root = tryParseCuFeatureId(feature)?.blueprintId ?? feature;
    if (!fs.existsSync(featureDir(projectRoot, root))) return;
    const home = requirementHomePath(projectRoot, root);
    // A projection, not candidate input or a signed original; a stray edit is simply rebuilt over.
    const temporary = `${home}.${process.pid}.tmp`;
    fs.writeFileSync(temporary, renderRequirementHome(projectRoot, root), 'utf8');
    fs.renameSync(temporary, home);
    return home;
  } catch { return undefined; }
}
