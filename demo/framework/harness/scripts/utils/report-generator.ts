import { computeGateFingerprint } from './gate-fingerprint';
import { reviewCoverageDisclosure } from './diff-scope';
// ============================================================================
// 统一报告生成器
// ============================================================================
// 功能：
//   1. 生成 script-report.json（脚本 Harness 报告）
//   2. 组装 ai-prompt.md（填充 AI Harness prompt 模板 + 上下文）
//   3. 生成 merged-report.md（合并报告，供人工审查）
//
// 报告目录由 config.featurePhaseReportsDir() 解析（默认可走 doc/features/.../reports）。
// ============================================================================

import * as fs from 'fs';
import * as path from 'path';
import * as crypto from 'crypto';

import { featurePhaseReportsDir } from '../../config';
import {
  Phase,
  CheckResult,
  CheckStatus,
  ScriptReport,
  ReportSummary,
  Severity,
  Verdict,
  ScriptReportCompatApplied,
  ScriptReportCompatExpired,
  RequestCheckContext,
} from './types';
import { applyCompatDowngrade } from '../../compat-loader';
import { collectDisclosedFailures, dropRedundantAggregates, isBlockingCheck, isRequiredCheckGap, resolveCurrentDisposition } from './check-disposition';
import { readCurrentDispositionInput } from './current-disposition-input';
import { fillCompatMessage, SUGGESTION_COMPAT_APPLIED, SUGGESTION_COMPAT_EXPIRED } from '../../compat-messages';
import type { CapabilityResolutionReport } from './capability-resolution';

// --------------------------------------------------------------------------
// 报告目录管理
// --------------------------------------------------------------------------

function ensureReportDir(projectRoot: string, feature: string, phase: Phase, frameworkRoot?: string): string {
  const dir = featurePhaseReportsDir(projectRoot, feature, phase, frameworkRoot);
  fs.mkdirSync(dir, { recursive: true });
  return dir;
}

// --------------------------------------------------------------------------
// 脚本报告生成
// --------------------------------------------------------------------------

/**
 * t1a①（plan e6a3c9f4）：suggestion 规范化——BLOCKER 级 FAIL 缺 suggestion 时补统一 fallback。
 * 在 finalizeChecksForScriptReport（ScriptReport 落盘前的唯一上游）应用，
 * 使 script-report.json / summary.json / merged-report / console --failures-only 四出口一致；
 * 只改渲染面会漏 summary-blockers 透传与控制台出口（codex round3 坐实）。
 */
export function resolveEffectiveSuggestion(check: CheckResult, phase: Phase): string | undefined {
  if (check.suggestion && check.suggestion.trim().length > 0) return check.suggestion;
  if (!isBlockingCheck(check)) return check.suggestion;
  // P1-7（plan 7c4f2e9b）：agent 通道只给产物级动作——旧文案「检索 id=… 查看判定实现」
  // 把弱模型引进 framework 源码逆向（事故 i5：135 次工具调用 62 Bash+33 Grep 全在读门禁
  // 实现、写 debug 脚本进 framework/harness/，0 次产物修复）。源码定位指引移 operator_note
  // （goal-report 渲染，不进重试回喂）。
  const origin = check.source ?? `check-${phase}.ts`;
  if (!check.operator_note) {
    check.operator_note =
      `（operator 参考）判定实现：framework/harness/scripts/ 或对应 profile harness 的 ${origin}，` +
      `检索 id="${check.id}"；各阶段门禁速查见 docs/operations/harness-runbook.md §5。`;
  }
  return (
    `（自动指引）按 details 与 affected_files 修产物；` +
    `本阶段负责的产物在本阶段修复并复验；属于其它责任方或涉及验收/范围/授权裁定时，若报告已有 repair_owner/repair_candidates，按其走原责任入口。` +
    `没有合法恢复条件时如实报告缺口，不用 notes 代替路由，不读改 framework 实现绕过检查。`
  );
}

export function finalizeChecksForScriptReport(
  checks: CheckResult[],
  phase: Phase,
  feature: string,
  projectRoot: string,
  nowMs: number = Date.now(),
): {
  checks: CheckResult[];
  compat_applied?: ScriptReportCompatApplied;
  compat_expired?: ScriptReportCompatExpired;
} {
  const { results: downgraded, stats } = applyCompatDowngrade(checks, { feature, phase, projectRoot }, nowMs);
  // t1a/t1d（plan e6a3c9f4）：非 PASS 结果统一补 source 回退与 suggestion fallback——
  // 在 ScriptReport 落盘前完成，下游（summary/merged/console）零各自兜底。
  const results = downgraded.map(c => {
    if (c.status === 'PASS') return c;
    const withSource = c.source ? c : { ...c, source: `check-${phase}.ts` };
    const effective = resolveEffectiveSuggestion(withSource, phase);
    return effective === withSource.suggestion ? withSource : { ...withSource, suggestion: effective };
  });
  let compat_applied: ScriptReportCompatApplied | undefined;
  if (stats.appliedIds.length > 0) {
    compat_applied = {
      count: stats.appliedIds.length,
      ids: [...stats.appliedIds],
      suggestion: fillCompatMessage(SUGGESTION_COMPAT_APPLIED, projectRoot, feature, phase),
    };
  }
  let compat_expired: ScriptReportCompatExpired | undefined;
  if (stats.expiredFired) {
    compat_expired = {
      feature,
      suggestion: fillCompatMessage(SUGGESTION_COMPAT_EXPIRED, projectRoot, feature, phase),
    };
  }
  return { checks: results, compat_applied, compat_expired };
}

export function buildScriptReport(
  phase: Phase,
  feature: string,
  projectRoot: string,
  checks: CheckResult[],
  capabilityReport?: CapabilityResolutionReport,
): ScriptReport {
  const finalized = finalizeChecksForScriptReport(checks, phase, feature, projectRoot);
  const summary = computeSummary(finalized.checks);
  const report: ScriptReport = {
    phase,
    feature,
    timestamp: new Date().toISOString(),
    project_root: projectRoot,
    assurance: capabilityReport?.assurance ?? 'not_applicable',
    capability_resolutions: capabilityReport?.capabilities ?? [],
    capability_resolution_contract_fingerprint: capabilityReport?.contract_fingerprint ?? null,
    checks: finalized.checks,
    summary,
  };

  if (finalized.compat_applied) {
    report.compat_applied = finalized.compat_applied;
  }
  if (finalized.compat_expired) {
    report.compat_expired = finalized.compat_expired;
  }
  return report;
}

export function generateScriptReport(
  _harnessRoot: string,
  phase: Phase,
  feature: string,
  projectRoot: string,
  checks: CheckResult[],
  frameworkRoot?: string,
  capabilityReport?: CapabilityResolutionReport,
): ScriptReport {
  const report = buildScriptReport(phase, feature, projectRoot, checks, capabilityReport);
  const dir = ensureReportDir(projectRoot, feature, phase, frameworkRoot);
  const reportPath = path.join(dir, 'script-report.json');
  fs.writeFileSync(reportPath, JSON.stringify(report, null, 2), 'utf-8');

  return report;
}

/** Request reports reuse checks/summary serializers without Feature compatibility or closure writes. */
export function generateRequestScriptReport(ctx: RequestCheckContext, checks: CheckResult[]): { verdict: Verdict; reportPath: string; reviewCoverage?: string } {
  const finalized = checks.map(check => ({ ...check, suggestion: resolveEffectiveSuggestion(check, ctx.phase) }));
  const summary = { ...computeSummary(finalized), disclosed_failures: collectDisclosedFailures(finalized) };
  const disposition = resolveCurrentDisposition(readCurrentDispositionInput({ endpoint: 'request', projectRoot: ctx.projectRoot,
    request: ctx.request, checks: finalized, summary }));
  if (!disposition.completionEligible) summary.verdict = summary.verdict === 'INCOMPLETE' ? 'INCOMPLETE' : 'FAIL';
  const reviewFile = ctx.request.inputs.review_report;
  const reviewCoverage = ctx.phase === 'review' ? reviewCoverageDisclosure(ctx.projectRoot, [],
    fs.existsSync(reviewFile) ? fs.readFileSync(reviewFile, 'utf8') : undefined) : undefined;
  const common = { subject: 'request', completion_target: 'request', request_sha256: ctx.request.request_sha256, phase: ctx.phase,
    request_file: path.relative(ctx.projectRoot, ctx.request.requestFile).replace(/\\/g, '/'),
    gate_fingerprint: computeGateFingerprint(ctx.frameworkRoot, ctx.phase),
    ...(ctx.executionInputs ? { execution_inputs: ctx.executionInputs } : {}),
    ...(ctx.executionArtifacts ? { execution_artifacts: ctx.executionArtifacts } : {}),
    ...(reviewCoverage ? { review_coverage: reviewCoverage } : {}),
    ...(ctx.request.comparison_gap ? { comparison_gap: ctx.request.comparison_gap } : {}),
    ...(ctx.request.intake_context ? { request_origin: `${ctx.request.intake_context.session_id}#${ctx.request.intake_context.user.id}` } : {}),
    ...(ctx.request.origin_gap ? { origin_gap: ctx.request.origin_gap } : {}),
    requested_result: ctx.request.requested_result, baseline: ctx.request.baseline, targets: ctx.request.bindings,
    timestamp: new Date().toISOString(), project_root: ctx.projectRoot };
  const inputBindings = Object.fromEntries(Object.entries(ctx.resolvedInputs.values).filter(([, value]) => value.state === 'resolved').map(([id, value]) => [id, value.state === 'resolved' ? value.binding : null]));
  const report = { ...common, checks: finalized, summary, input_bindings: inputBindings };
  fs.mkdirSync(ctx.reportDir, { recursive: true });
  const reportPath = path.join(ctx.reportDir, 'script-report.json');
  fs.writeFileSync(reportPath, JSON.stringify(report, null, 2) + '\n');
  const native = finalized.flatMap(check => (check.structured as { request_evidence?: unknown[] } | undefined)?.request_evidence ?? []);
  fs.writeFileSync(path.join(ctx.reportDir, 'summary.json'), JSON.stringify({ ...common, ...summary, input_bindings: inputBindings, evidence: { script_report: path.relative(ctx.projectRoot, reportPath).replace(/\\/g, '/'), script_report_sha256: crypto.createHash('sha256').update(fs.readFileSync(reportPath)).digest('hex'), native } }, null, 2) + '\n');
  return { verdict: summary.verdict, reportPath, reviewCoverage };
}

// --------------------------------------------------------------------------
// 控制台输出
// --------------------------------------------------------------------------

export interface PrintReportOptions {
  failuresOnly?: boolean;
  maxDetailsChars?: number;
  /** plan f7045213 §5：阶段共享结论；缺省回退脚本报告自身结论。 */
  verdict?: Verdict;
}

export function printReportToConsole(report: ScriptReport, options: PrintReportOptions = {}): void {
  const chalk = tryLoadChalk();

  console.log('');
  console.log(`${'='.repeat(60)}`);
  console.log(`  Harness Script Report — ${report.phase}/${report.feature}`);
  console.log(`  ${report.timestamp}`);
  console.log(`  assurance=${report.assurance}`);
  console.log(`  capability_resolutions=${report.capability_resolutions.length}`);
  console.log(`${'='.repeat(60)}`);
  console.log('');

  const checksToPrint = options.failuresOnly
    ? report.checks.filter(check => check.status === 'FAIL' || check.status === 'WARN' || (check.status === 'SKIP' && check.severity === 'BLOCKER'))
    : report.checks;

  if (options.failuresOnly) {
    const hidden = report.checks.length - checksToPrint.length;
    console.log(`  Showing FAIL/WARN/BLOCKER-SKIP only (${checksToPrint.length} shown, ${hidden} PASS/SKIP hidden; use --verbose to expand).`);
    console.log('');
  }

  if (checksToPrint.length === 0) {
    console.log('  No FAIL/WARN checks.');
  }

  for (const check of checksToPrint) {
    const badge = statusBadge(check.status, chalk);
    const sev = severityTag(check.severity, chalk);
    console.log(`  ${badge} ${sev} ${check.id}`);
    if (check.status !== 'PASS') {
      console.log(`       ${formatConsoleDetails(check.details, options.maxDetailsChars ?? 4000)}`);
      if (check.affected_files?.length) {
        console.log(`       Files: ${check.affected_files.slice(0, 5).join(', ')}${check.affected_files.length > 5 ? ` (+${check.affected_files.length - 5} more)` : ''}`);
      }
      // t1a（plan e6a3c9f4）：console 出口与 script-report/summary/merged 同源展示修复指引与来源。
      if (check.suggestion) {
        console.log(`       Fix: ${formatConsoleDetails(check.suggestion, 600)}`);
      }
      if (check.source) {
        console.log(`       Source: ${check.source}`);
      }
    }
  }

  console.log('');
  console.log(`${'─'.repeat(60)}`);
  console.log(`  Total: ${report.summary.total}  |  PASS: ${report.summary.pass}  |  FAIL: ${report.summary.fail}  |  WARN: ${report.summary.warn}  |  SKIP: ${report.summary.skip}`);
  console.log(`  Blockers: ${report.summary.blockers}`);
  const verdict = options.verdict ?? report.summary.verdict;
  const verdictLabel =
    verdict === 'PASS'
      ? (chalk ? chalk.green('PASS') : 'PASS')
      : verdict === 'INCOMPLETE'
        ? (chalk ? chalk.yellow('INCOMPLETE') : 'INCOMPLETE')
        : (chalk ? chalk.red('FAIL') : 'FAIL');
  console.log(`  Verdict: ${verdictLabel}`);
  console.log(`${'─'.repeat(60)}`);
  console.log('');
}

function formatConsoleDetails(details: string, maxChars: number): string {
  const normalized = details.replace(/\r/g, '');
  if (normalized.length <= maxChars) return normalized;
  return `${normalized.slice(0, maxChars)}\n       ... details truncated in console; read script-report.json for full content.`;
}

// --------------------------------------------------------------------------
// 辅助方法
// --------------------------------------------------------------------------

function isUtDeviceExternalBlocked(checks: CheckResult[]): boolean {
  const build = checks.find(c => c.id === 'ut_hvigor_build');
  const test = checks.find(c => c.id === 'ut_hvigor_test');
  if (build?.status !== 'PASS' || test?.status !== 'FAIL') return false;
  return test.blocking_class === 'externalBlocked' || test.failure_kind === 'device_blocked';
}

function areBlockersOnlyUtDeviceExternal(checks: CheckResult[]): boolean {
  const blockerFails = checks.filter(c => isBlockingCheck(c));
  if (blockerFails.length === 0) return false;
  return blockerFails.every(
    c =>
      c.id === 'ut_hvigor_test' &&
      (c.blocking_class === 'externalBlocked' || c.failure_kind === 'device_blocked'),
  );
}

function isTestingDeviceExternalBlocked(checks: CheckResult[]): boolean {
  const build = checks.find(c => c.id === 'device_test_build');
  const install = checks.find(c => c.id === 'device_test_install');
  if (build?.status !== 'PASS' || install?.status !== 'FAIL') return false;
  return install.blocking_class === 'externalBlocked' || install.failure_kind === 'device_blocked';
}

function areBlockersOnlyTestingDeviceExternal(checks: CheckResult[]): boolean {
  const blockerFails = checks.filter(c => isBlockingCheck(c));
  if (blockerFails.length === 0) return false;
  return blockerFails.every(
    c =>
      c.id === 'device_test_install' &&
      (c.blocking_class === 'externalBlocked' || c.failure_kind === 'device_blocked'),
  );
}

/**
 * f9c2e6b4 t2（codex 复核补接）：coding 编译的**外部条件阻塞**——构建事务原样重跑后
 * 仍报"引用路径找不到、但它就在那儿"，属环境/复验不一致，不是本轮编码的内容问题。
 * 与 ut/testing 设备阻塞同构：唯一 BLOCKER 且标 `externalBlocked` → 投影 INCOMPLETE，
 * 后续由 dependency policy 走 defer_external 分支，而不是回去让 agent 改代码。
 */
function areBlockersOnlyCodingBuildExternal(checks: CheckResult[]): boolean {
  const blockerFails = checks.filter(c => isBlockingCheck(c));
  if (blockerFails.length === 0) return false;
  return blockerFails.every(
    c =>
      c.blocking_class === 'externalBlocked' &&
      c.failure_kind === 'project_build_environment_inconsistent',
  );
}

/**
 * Provider/profile capability gaps are generic external blockers. They are
 * distinct from a provider that declared support and then emitted invalid
 * evidence, which deliberately has no externalBlocked classification.
 */
function areBlockersOnlyCapabilityMissing(checks: CheckResult[]): boolean {
  const blockerFails = checks.filter(c => isBlockingCheck(c));
  if (blockerFails.length === 0) return false;
  return blockerFails.every(
    c => c.blocking_class === 'externalBlocked' && c.failure_kind === 'capability_missing',
  );
}

/** 供 unit test 与 report 生成复用 */
export function resolveVerdictFromChecks(checks: CheckResult[]): Verdict {
  let blockers = 0;
  for (const check of checks) {
    if (isBlockingCheck(check)) {
      blockers++;
    }
  }
  if (blockers === 0) return checks.some(check => isRequiredCheckGap(check)) ? 'INCOMPLETE' : 'PASS';
  if (areBlockersOnlyUtDeviceExternal(checks) && isUtDeviceExternalBlocked(checks)) {
    return 'INCOMPLETE';
  }
  if (areBlockersOnlyTestingDeviceExternal(checks) && isTestingDeviceExternalBlocked(checks)) {
    return 'INCOMPLETE';
  }
  if (areBlockersOnlyCodingBuildExternal(checks)) {
    return 'INCOMPLETE';
  }
  if (areBlockersOnlyCapabilityMissing(checks)) {
    return 'INCOMPLETE';
  }
  return 'FAIL';
}

function computeSummary(checks: CheckResult[]): ReportSummary {
  const summary: ReportSummary = {
    total: checks.length,
    pass: 0,
    fail: 0,
    warn: 0,
    skip: 0,
    blockers: 0,
    verdict: 'PASS',
  };

  for (const check of checks) {
    switch (check.status) {
      case 'PASS': summary.pass++; break;
      case 'FAIL': summary.fail++; break;
      case 'WARN': summary.warn++; break;
      case 'SKIP': summary.skip++; break;
    }
  }
  // plan f7045213 §4.4 返修 R4：公开的阻断计数取有效阻断集合（谓词 + 聚合去重），与 summary 的阻断清单同源；
  // 结论仍按全部阻断检查求值（聚合项照常参与），总数与 FAIL 数保持原始 checks。
  summary.blockers = dropRedundantAggregates(checks.filter(c => isBlockingCheck(c))).length;

  summary.verdict = resolveVerdictFromChecks(checks);

  return summary;
}


function statusBadge(status: CheckStatus, chalk: ChalkLike | null): string {
  if (chalk) {
    switch (status) {
      case 'PASS': return chalk.green('✓ PASS');
      case 'FAIL': return chalk.red('✗ FAIL');
      case 'WARN': return chalk.yellow('⚠ WARN');
      case 'SKIP': return chalk.gray('⊘ SKIP');
    }
  }
  switch (status) {
    case 'PASS': return '✓ PASS';
    case 'FAIL': return '✗ FAIL';
    case 'WARN': return '⚠ WARN';
    case 'SKIP': return '⊘ SKIP';
  }
}

function severityTag(severity: Severity, chalk: ChalkLike | null): string {
  const tag = `[${severity}]`;
  if (chalk) {
    switch (severity) {
      case 'BLOCKER': return chalk.red(tag);
      case 'MAJOR': return chalk.yellow(tag);
      case 'MINOR': return chalk.gray(tag);
    }
  }
  return tag;
}

interface ChalkLike {
  green(s: string): string;
  red(s: string): string;
  yellow(s: string): string;
  gray(s: string): string;
}

function tryLoadChalk(): ChalkLike | null {
  try {
    return require('chalk') as ChalkLike;
  } catch {
    return null;
  }
}
