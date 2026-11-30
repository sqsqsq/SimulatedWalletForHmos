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

import type { ImageInputMode } from './multimodal-probe';
import { formatReadImageEvidenceInstructions } from './read-image-evidence';
import * as fs from 'fs';
import * as path from 'path';
import * as crypto from 'crypto';
import * as YAML from 'yaml';
import type { VerifierEvidence } from './verifier-evidence';
import type { VerifierItemScope } from './verifier-item-scope';
import { readVerifierSummaryRows, verifierSemanticChecks } from './repair-candidates';
import { isInsideProjectRoot, validateProjectRelativePath } from './project-relative-path';
import { featureRelativePath } from './feature-identity';

import { featurePhaseReportsDir, relFeaturesDir } from '../../config';
import {
  Phase,
  CheckResult,
  CheckStatus,
  ScriptReport,
  ReportSummary,
  Severity,
  Verdict,
  VisualHandoffResolutionRow,
  HarnessResolvedProfile,
  ScriptReportCompatApplied,
  ScriptReportCompatExpired,
  ContextFileEntry,
  RequestCheckContext,
} from './types';
import { applyCompatDowngrade } from '../../compat-loader';
import { collectDisclosedFailures, dropRedundantAggregates, isBlockingCheck, isRequiredCheckGap, resolveCurrentDisposition } from './check-disposition';
import { readCurrentDispositionInput } from './verify-feature-completion';
import { fillCompatMessage, SUGGESTION_COMPAT_APPLIED, SUGGESTION_COMPAT_EXPIRED } from '../../compat-messages';
import { collectBlockedCapabilityFacts } from './capability-resolution';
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

/**
 * Step 4/5（组装 prompt / 合并报告）阶段若出现未捕获异常，
 * 必须将失败回写到已经落盘的 script-report.json，避免"磁盘 PASS + 控制台崩栈"误导。
 *
 * 行为：
 *   1. 把 err 转成一条 BLOCKER / FAIL 的 CheckResult，追加到 report.checks
 *   2. 重算 summary（verdict 会自动变成 FAIL）
 *   3. 覆盖写回 script-report.json
 *   4. 删除同目录下可能残留的 ai-prompt.md / merged-report.md（避免下游误读）
 */
export function fatalFailureKindForStage(stage: 'assemble_ai_prompt' | 'generate_merged_report' | 'closure_finalization'): 'closure_finalization_failed' | 'framework_bug' {
  return stage === 'closure_finalization' ? 'closure_finalization_failed' : 'framework_bug';
}

export function failScriptReportWithFatalError(
  report: ScriptReport,
  stage: 'assemble_ai_prompt' | 'generate_merged_report' | 'closure_finalization',
  err: Error,
  frameworkRoot?: string,
  knownFailure?: 'verification_evidence_gap',
): ScriptReport {
  const fatal: CheckResult = {
    id: `runner_${stage}_failed`,
    category: 'structure',
    description: knownFailure ? 'Verifier 所需的基线原件不可读取' : `Harness runner 在 ${stage} 阶段抛出未捕获异常`,
    severity: 'BLOCKER',
    status: 'FAIL',
    details: knownFailure ? err.message : `[Harness runner fatal] ${err.message}\n${err.stack ?? ''}`,
    failure_kind: knownFailure ?? fatalFailureKindForStage(stage),
    ...(knownFailure ? { actionability: 'agent_fixable' }
      : { blocking_class: stage === 'closure_finalization' ? 'closure_finalization' : 'framework_bug', actionability: 'human_only' }),
  };

  const updated: ScriptReport = {
    ...report,
    checks: [...report.checks, fatal],
    summary: computeSummary([...report.checks, fatal]),
    timestamp: new Date().toISOString(),
    compat_applied: report.compat_applied,
    compat_expired: report.compat_expired,
  };

  const dir = ensureReportDir(updated.project_root, updated.feature, updated.phase, frameworkRoot);
  fs.writeFileSync(
    path.join(dir, 'script-report.json'),
    JSON.stringify(updated, null, 2),
    'utf-8',
  );

  for (const stale of ['ai-prompt.md', 'merged-report.md']) {
    const p = path.join(dir, stale);
    if (fs.existsSync(p)) {
      try { fs.unlinkSync(p); } catch { /* best-effort */ }
    }
  }

  return updated;
}

// --------------------------------------------------------------------------
// AI Prompt 组装
// --------------------------------------------------------------------------

/**
 * 读取 prompts/{verify-phase}.md 模板，用上下文填充占位符，
 * 将组装好的 prompt 写到 reports/{feature}/{phase}/ai-prompt.md。
 * 返回组装后的完整 prompt 文本。
 */
/**
 * 模板解析（plan 07a41ec6 T7 抽出）：workflow 声明的模板 + 可选 profile overlay。
 * assembleAIPrompt 与审前材料视图（verifier-material.ts）共用同一份文本，模板改动即换 subject。
 */
export function loadVerifierPromptTemplate(
  harnessRoot: string,
  phase: Phase,
  resolvedProfile?: HarnessResolvedProfile,
  verifierPromptRel?: string,
): string {
  const declaredRel = verifierPromptRel?.trim();
  const templatePath = declaredRel
    ? path.resolve(harnessRoot, declaredRel)
    : path.join(harnessRoot, 'prompts', `verify-${phase}.md`);
  if (!fs.existsSync(templatePath)) {
    // fail-closed：声明了却读不到 = 声明与磁盘不一致，必须明确失败。
    // 绝不 fallback——"造一个通用模板顶上"会让 verifier 审了一份谁也没声明过的东西，
    // 而绑定链照样把它当有效证据。
    throw new Error(
      `[report-generator] verifier prompt 模板不存在：${templatePath}` +
        (declaredRel
          ? `（workflow 为 phase "${phase}" 声明的是 verifier_prompt: ${declaredRel}）`
          : `（phase "${phase}" 的默认模板）`) +
        '。请修正 workflow 的 verifier_prompt 声明或补齐该模板；框架不会自动生成替代品。',
    );
  }
  let template = fs.readFileSync(templatePath, 'utf-8');
  if (resolvedProfile) {
    const overlayPath = path.join(resolvedProfile.profileDir, 'harness', 'prompts', `verify-${phase}.overlay.md`);
    if (fs.existsSync(overlayPath)) {
      const overlay = fs.readFileSync(overlayPath, 'utf-8').trim();
      if (overlay.length > 0) {
        template = `${template.trimEnd()}\n\n---\n\n## Profile Overlay：${resolvedProfile.name}\n\n${overlay}\n`;
      }
    }
  }
  return template;
}

/**
 * plan 07a41ec6 T7：prompt 内嵌的脚本报告只带 **非 PASS** 检查项全文，PASS 项只留 id 列表。
 * verifier 的职责是语义审查，不是复读 60 条 PASS 的 details（宿主 ai-prompt 里脚本报告占 40%+）。
 */
export function projectScriptReportForPrompt(report: ScriptReport): Record<string, unknown> {
  return {
    ...report,
    checks: report.checks.filter(c => c.status !== 'PASS'),
    passed_check_ids: report.checks.filter(c => c.status === 'PASS').map(c => c.id),
  };
}

/**
 * D1/D2（plan 3a7f9c12）：产品失败诊断的 prompt 正文段。
 *
 * 只披露实际资格理由和本轮诊断对象，不把 request 资格冒充其它检查通过。
 * ③报告终态 = 本轮**语义检查**的结论，与产品是否合格是两件事——不得为了"和产品一致"
 * 就把终态改成 FAIL 并跳过检查项（D3 的终态口径：blocker_count 只数本轮语义 BLOCKER FAIL）。
 */
function formatRepairDiagnosisNotice(
  diagnosis: { failedCheckIds: readonly string[]; reason: string },
): string {
  const ids = diagnosis.failedCheckIds.length > 0 ? diagnosis.failedCheckIds.join('、') : '(未列出)';
  return [
    '## 本轮为独立问题诊断',
    '',
    '本轮 request 用于核验下列具体问题，签发本身不代表脚本门禁或产品已通过：',
    `**${diagnosis.reason}**`,
    '',
    `- 本轮独立诊断检查项：\`${ids}\`。其它 FAIL、SKIP、未解析输入以及设备/编译/工具缺口以原报告为准，仍须分别处理。`,
    '- 上方内嵌的脚本报告保留原始比较事实与执行结果，不投影成 PASS。当前材料下核实的反证可以关闭对应待办，',
    '  但不能覆盖其它未解决的问题或缺失执行；缺可信原件时明确未知并完整核验。',
    '',
    '**你要做的**：照常按「语义检查项」逐项评估并给出汇总表——尤其是与这些失败直接相关的项',
    '（问题清单逐条是否属实、论证是否成立；测试是否驱动适用业务、断言与失败路径是否充分）。',
    '',
    '**终态块的口径不变**：`blocker_count` = **本轮你自己的语义检查**中 severity=BLOCKER 且 status=FAIL 的项数，',
    '`verdict=PASS` 当且仅当它为 0。**不要**因为产品失败就把终态写成 FAIL——那是把产品裁决塞进报告裁决，',
    '会让本该产生的回修候选整批消失；也**不要**因为你判 PASS 就宣称产品通过。两者是两个独立事实。',
  ].join('\n');
}

/** Coalesce one original used for several purposes and keep distinct versions readable. */
export function mergeContextFiles(projectRoot: string, contextFiles: readonly ContextFileEntry[]): ContextFileEntry[] {
  const grouped = new Map<string, ContextFileEntry[]>();
  for (const file of contextFiles) {
    const source = file.kind === 'image' && file.imagePath ? file.imagePath : file.label;
    const physical = !source.startsWith('(');
    const normalized = physical ? path.resolve(projectRoot, source.replace(/\\/g, '/')) : source;
    const key = physical && process.platform === 'win32' ? normalized.toLowerCase() : normalized;
    const group = grouped.get(key) ?? [];
    group.push(file);
    grouped.set(key, group);
  }
  return [...grouped.values()].flatMap(group => {
    const originals = group.filter(file => file.kind !== 'path');
    const purposes = group.filter(file => file.kind === 'path').flatMap(file => [file.content, ...file.references ?? []]);
    if (!originals.length) {
      const [content = '', ...references] = new Set(purposes.filter(Boolean));
      return [{ ...group[0], content, references }];
    }
    const copies = new Map<string, ContextFileEntry>();
    for (const original of originals) {
      const key = (original.kind ?? 'text') + '\0' + original.content;
      const prior = copies.get(key);
      copies.set(key, { ...original, references: [...new Set([...purposes, ...prior?.references ?? [], ...original.references ?? []].filter(Boolean))] });
    }
    return [...copies.values()];
  });
}

export interface VerifierItemReview {
  scope: VerifierItemScope;
  previousReport: VerifierEvidence | null;
  currentReportPath?: string;
}

function selectTemplateReviewSections(template: string, itemReview?: VerifierItemReview): string {
  if (itemReview?.scope.mode !== 'partial') return template;
  const reviewIds = new Set(itemReview.scope.reviewIds);
  const sections = /^### [ \t]*检查[^\r\n]*[（(]([A-Za-z][\w.-]*)[）)][^\r\n]*\r?\n[\s\S]*?(?=^#{1,3}[ \t]|^---[ \t]*\r?$|(?![\s\S]))/gm;
  const selected = template.replace(sections, (section, id: string) => reviewIds.has(id) ? section : '');
  return reviewIds.has('visual_multimodal_parity') ? selected
    : selected.replace(/^## 七-b、[^\r\n]*\r?\n[\s\S]*?(?=^## 八、)/m, '');
}

const ITEM_REVIEW_HEADING = '## 本轮复核范围';
const ITEM_REVIEW_BLOCK = /^## 本轮复核范围\r?\n([\s\S]*?)\r?\n---\r?\n\r?\n/;
const FEATURE_ROOT_PLACEHOLDER = '{features_dir}/{feature_name}';

function verifierFeatureRoot(projectRoot: string, feature: string): string {
  return path.posix.join(relFeaturesDir(projectRoot), featureRelativePath(feature));
}

export function readVerifierItemReviewPrompt(prompt: string) {
  const block = ITEM_REVIEW_BLOCK.exec(prompt)?.[1];
  if (!block) return null;
  const selected = /^本轮逐项核验 (.+)。$/m.exec(block)?.[1] ?? '';
  const reviewIds = [...selected.matchAll(/`([A-Za-z][\w.-]*)`/g)].map(match => match[1]);
  return { reviewIds, reusedRows: readVerifierSummaryRows(block) ?? [] };
}

export function renderVerifierItemReviewNotice(projectRoot: string, itemReview?: VerifierItemReview): string {
  if (itemReview?.scope.mode !== 'partial') return '';
  const { scope, previousReport } = itemReview;
  const sections = [ITEM_REVIEW_HEADING, '', `本轮逐项核验 ${scope.reviewIds.map(id => '\`' + id + '\`').join('、')}。`,
    '下方模板只展开这些检查。完整汇总表保留本轮核出的行与下方已有独立依据的行。没有原行且本轮无核验义务的项不补写结论。',
    '沿用行保留原 id、status、severity，并简述沿用的依据。下表已将原报告定位绑定到各项，可直接沿用，无需复抄原报告路径和明细。报告终态回显本轮 subject，计入所有有效的 BLOCKER FAIL（包括沿用行）。'];
  if (scope.reusedRows.length && previousReport) {
    const { loadVerifierEvidenceForSubject, readVerifierOriginalReference } = require('./verifier-evidence') as typeof import('./verifier-evidence');
    const originals = new Map<string, VerifierEvidence | null>();
    const preserveInPlace = new Set<string>();
    const sourceRows = scope.reusedRows.map(row => {
      const given = readVerifierOriginalReference(row.evidence);
      let source = previousReport;
      let line = row.line;
      let evidence = given ? row.evidence.replace(given.marker, '').trim() : row.evidence;
      if (given) {
        const subject = /^verifier\.report\.([0-9a-f]{64})\.md$/.exec(path.posix.basename(given.report))?.[1];
        if (subject && subject !== previousReport.subject_id && path.posix.dirname(given.report) === path.posix.dirname(previousReport.md_path_rel)) {
          if (!originals.has(subject)) {
            const loaded = loadVerifierEvidenceForSubject(projectRoot, previousReport.feature, previousReport.phase, subject);
            originals.set(subject, loaded.ok ? loaded.evidence : null);
          }
          const original = originals.get(subject);
          const candidate = original && readVerifierSummaryRows(original.report_text)?.find(item => item.id === row.id && item.line === given.line);
          if (original?.md_path_rel === given.report && candidate && candidate.status === row.status && candidate.severity === row.severity) {
            source = original;
            line = candidate.line;
            evidence = candidate.evidence;
          }
        }
      }
      const reference = source.md_path_rel !== itemReview.currentReportPath ? ` [原核验](<${source.md_path_rel}#L${line}>)` : '';
      if (!reference && row.status !== 'PASS') preserveInPlace.add(row.id);
      return `| ${row.id} | ${row.status} | ${row.severity} | ${escapeMdCell(evidence)}${reference} |`;
    });
    sections.push('', '| id | status | severity | 证据 |', '|---|---|---|---|', ...sourceRows);
    const details = verifierSemanticChecks(previousReport.report_text, previousReport.phase, previousReport.feature)
      .filter(check => typeof check.id === 'string' && preserveInPlace.has(check.id));
    if (details.length) sections.push('', '本次报告与下列原明细使用同一落点。改写时须保留这些明细及已有责任：', '', '\`\`\`yaml',
      YAML.stringify(details).trimEnd(), '\`\`\`');
  }
  return sections.join('\n') + '\n\n---\n\n';
}

/** A late counterargument may reopen more checks. Restore them from the same bound template. */
export function rebuildVerifierItemReviewPrompt(projectRoot: string, prompt: string, template: string, itemReview: VerifierItemReview,
  feature = itemReview.previousReport?.feature): string {
  const scoped = selectTemplateReviewSections(template, itemReview);
  const sections = [
    /^## 五、语义检查项[^\r\n]*\r?\n[\s\S]*?(?=^## 六、)/m,
    /^## 七-b、[^\r\n]*\r?\n[\s\S]*?(?=^## 八、)/m,
  ];
  let text = prompt.replace(ITEM_REVIEW_BLOCK, '');
  for (const section of sections) {
    const raw = scoped.match(section)?.[0] ?? '';
    const replacement = feature ? raw.split(FEATURE_ROOT_PLACEHOLDER).join(verifierFeatureRoot(projectRoot, feature)) : raw;
    if (section.test(text)) text = text.replace(section, () => replacement);
    else if (replacement && section === sections[1]) text = text.replace(/^## 八、/m, () => replacement + '## 八、');
  }
  return renderVerifierItemReviewNotice(projectRoot, itemReview) + text;
}

export function assembleAIPrompt(
  harnessRoot: string,
  projectRoot: string,
  phase: Phase,
  feature: string,
  contextFiles: ContextFileEntry[],
  scriptReportJson: string,
  specContent: string,
  resolvedProfile?: HarnessResolvedProfile,
  lifecycleHookFragments?: string[],
  frameworkRoot?: string,
  options?: {
    imageInput?: ImageInputMode;
    extensionInstructions?: string;
    /**
     * plan a9d4e7c2 P1-1：**workflow 声明的模板路径**（`verifier_prompt`，相对 harness 根），
     * 由 `resolveVerifierPlan` 带出。调用方必须传——装配用哪个模板是 workflow 的声明说了算。
     *
     * 曾经这里硬编码 `prompts/verify-<phase>.md` 并在文件缺失时**偷偷造一个 fallback**：
     * custom workflow 声明模板 B，runner 却按 A（或 fallback）装配，hook 仍会把这份
     * 「审错了东西」的 prompt 哈希绑成有效证据——静默审错，正是本 plan 要根治的形态。
     * 缺省仅为**兼容既有非 verifier 调用点**（如 init 的 prompt 组装）；一旦传入，
     * 声明路径不可读即抛错，绝不回退。
     */
    verifierPromptRel?: string;
    /**
     * D1/D2（plan 3a7f9c12）：本轮属**产品失败诊断**（脚本 FAIL 的窄放行分支）。
     * 在场时正文尾部追加一段说明——列出已被放行的失败 check、以及"报告终态只表示本轮
     * 语义检查结论，产品执行 FAIL 原样保留"。缺省 = 常规验证请求，正文一字不变。
     */
    repairDiagnosis?: { failedCheckIds: readonly string[]; reason: string };
    /** plan 33784ed1 §3.3：目标简报渲染文本（renderGoalBrief 输出），追加在正文尾部；同一文本进材料摘要。 */
    goalBrief?: string;
    itemReview?: VerifierItemReview;
    /** Use the same resolved template read as the material builder and scope selector. */
    templateText?: string;
  },
): string {
  const template = selectTemplateReviewSections(options?.templateText
    ?? loadVerifierPromptTemplate(harnessRoot, phase, resolvedProfile, options?.verifierPromptRel), options?.itemReview);

  const dir = ensureReportDir(projectRoot, feature, phase, frameworkRoot);
  const contextImageDir = path.join(dir, 'context-images');
  const sidecarNames: string[] = [];

  const scope = options?.itemReview?.scope;
  const reviewPaths = new Set(scope?.mode === 'partial' ? scope.reviewPaths : []);
  const merged = mergeContextFiles(projectRoot, contextFiles).map(file => {
    if (!reviewPaths.size || file.kind === 'path' || file.kind === 'image' || file.label.startsWith('(')
      || reviewPaths.has(file.label) || file.references?.includes('开放发现的直接依据')) return file;
    const resolved = path.resolve(projectRoot, file.label);
    if (path.isAbsolute(file.label)) return file;
    try {
      const relative = validateProjectRelativePath(projectRoot, file.label, 'verifier original');
      if (!isInsideProjectRoot(fs.realpathSync(projectRoot), fs.realpathSync(resolved)) || fs.readFileSync(resolved, 'utf8') !== file.content) return file;
      return { ...file, label: relative, kind: 'path' as const, content: '本轮范围内需要核对时 Read 原件' };
    } catch { return file; }
  });
  const pathEntries = merged.filter(cf => cf.kind === 'path');
  const inlineSection = merged
    .filter(cf => cf.kind !== 'path')
    .map(cf => {
      if (cf.kind === 'image' && cf.imagePath && fs.existsSync(cf.imagePath)) {
        fs.mkdirSync(contextImageDir, { recursive: true });
        const base = path.basename(cf.imagePath).replace(/[^\w.-]+/g, '_');
        const sidecarName = `${String(sidecarNames.length).padStart(2, '0')}-${base}`;
        const sidecarAbs = path.join(contextImageDir, sidecarName);
        fs.copyFileSync(cf.imagePath, sidecarAbs);
        sidecarNames.push(sidecarName);
        const sidecarRel = path.join('context-images', sidecarName).replace(/\\/g, '/');
        const mime = cf.mime ?? 'image/png';
        return [
          `### ${cf.label}`,
          '',
          `> 多模态上下文图片（sidecar）：\`${sidecarRel}\` · ${mime}`,
          '',
          `![${cf.label}](${sidecarRel})`,
          '',
          [cf.content || 'VL verifier 须读取 sidecar 像素文件对照 ui-spec（禁止把 data URI 当保真注入）。',
            ...cf.references ?? []].join('\n\n'),
        ].join('\n');
      }
      const references = cf.references?.map(reference => `> ${reference}`).join('\n') ?? '';
      const content = cf.kind === 'image' ? '本轮图片原件不可读取。' : cf.content;
      return [`### ${cf.label}`, references, `\`\`\`\n${content}\n\`\`\``].filter(Boolean).join('\n\n');
    })
    .join('\n\n');
  // plan 07a41ec6 T7：上游文档 / 源码不内联，只给路径清单——verifier 按需 Read，不全量通读。
  const pathSection =
    pathEntries.length > 0
      ? [
          '### 按需读取的文件（未内联 · 需要核对时用 Read 按路径读取，不要全量通读）',
          '',
          ...pathEntries.map(cf => [`- \`${cf.label}\``, [cf.content, ...cf.references ?? []].filter(Boolean).join('；')].filter(Boolean).join(' — ')),
        ].join('\n')
      : '';
  const contextSection = [inlineSection, pathSection].filter(s => s.length > 0).join('\n\n');

  let tail = '';
  if (options?.repairDiagnosis) {
    tail += `\n\n---\n\n${formatRepairDiagnosisNotice(options.repairDiagnosis)}\n`;
  }
  if (phase === 'coding' && options?.imageInput === 'tool_read'
    && (scope?.mode !== 'partial' || scope.reviewIds.includes('visual_multimodal_parity'))) {
    tail +=
      '\n\n---\n\n## 多模态读图取证（tool_read · M3）\n\n' +
      (sidecarNames.length ? formatReadImageEvidenceInstructions(sidecarNames) : '本轮没有图片 sidecar，按模板保留视觉证据缺口。') +
      '\n';
  }
  if (lifecycleHookFragments && lifecycleHookFragments.length > 0) {
    tail +=
      '\n\n---\n\n## Lifecycle hooks（实例 / profile / framework）\n\n' +
      lifecycleHookFragments.map((f, i) => `### Hook fragment ${i + 1}\n\n${f}`).join('\n\n');
  }
  if (options?.extensionInstructions) {
    tail += `\n\n---\n\n${options.extensionInstructions}\n`;
  }
  if (options?.goalBrief) {
    tail += `\n\n---\n\n${options.goalBrief}\n`;
  }

  // 占位符填充抽成纯函数：写盘文本与规范化摘要**同一次装配、同一套输入**产出，
  // 只有两处 runner telemetry 取不同值。这样"规范化"不再是事后对自由文本猜正则，
  // 而是在格式化之前就精确知道哪两段是易变量。
  // round7 skills/文案批（plan a9c4e7f1）：{features_dir} 解析实例配置的 paths.features_dir，
  // custom 宿主下 verifier 读/引用真实路径，不再硬编码 doc/features。
  // e7a2c4f1 §10.4④：一次扫描 + 函数替换值——内联内容逐字保留。字符串替换值会把
  // `$\``/`$'`/`$&`/`$$` 当特殊模式（宿主 prompt 自我复制 9 份、ArkTS `$$this` 被改成 `$this`），
  // 逐段顺序替换还会把内联内容里的 `{phase}`/`{timestamp}` 等字样二次改写。
  const fill = (scriptReportValue: string, timestampValue: string): string => {
    const values: Record<string, string> = {
      spec_content: specContent,
      script_report: scriptReportValue,
      feature_name: feature,
      phase,
      timestamp: timestampValue,
      features_dir: relFeaturesDir(projectRoot),
      context_files: contextSection,
    };
    return template.replace(
      /\{features_dir\}\/\{feature_name\}|\{(spec_content|script_report|feature_name|phase|timestamp|features_dir|context_files)\}/g,
      (_match, key: string | undefined) => key ? values[key] : verifierFeatureRoot(projectRoot, feature),
    ) + tail;
  };

  // plan a9d4e7c2 T4：这里曾经额外产出一份「规范化摘要」（把 {timestamp} 与
  // {script_report} 换成占位符）供 subject 派生，好让零改动重跑不换代。整套 canonical
  // 投影已随「稳定 subject」承诺一并裁撤——subject 现在直接哈希写盘的 ai-prompt.md 字节。
  const assembled = renderVerifierItemReviewNotice(projectRoot, options?.itemReview) + fill(scriptReportJson, new Date().toISOString());

  const promptPath = path.join(dir, 'ai-prompt.md');
  fs.writeFileSync(promptPath, assembled, 'utf-8');

  return assembled;
}


// --------------------------------------------------------------------------
// 合并报告
// --------------------------------------------------------------------------

function collectVisualResolutionRows(scriptReport: ScriptReport): VisualHandoffResolutionRow[] {
  const out: VisualHandoffResolutionRow[] = [];
  for (const check of scriptReport.checks) {
    const rows = check.visual_resolution_rows;
    if (rows && rows.length > 0) out.push(...rows);
  }
  return out;
}

function escapeMdCell(s: string): string {
  return s.replace(/\r?\n/g, ' ').replace(/\|/g, '\\|');
}

/**
 * 合并脚本报告和 AI 报告（AI 报告可选），输出 merged-report.md
 */
export function generateMergedReport(
  harnessRoot: string,
  projectRoot: string,
  phase: Phase,
  feature: string,
  scriptReport: ScriptReport,
  aiReportContent?: string,
  frameworkRoot?: string,
  /** plan f7045213 §5：阶段共享结论（与 summary.verdict 同源）；缺省回退脚本报告自身结论（旧调用方）。 */
  verdict: Verdict = scriptReport.summary.verdict,
): string {
  const lines: string[] = [];

  lines.push(`# ${phase.toUpperCase()} 阶段验证报告 — ${feature}`);
  lines.push('');
  lines.push(`> 生成时间: ${new Date().toISOString()}`);
  lines.push(`> 保证等级: ${scriptReport.assurance}`);
  lines.push(`> 能力解析: ${scriptReport.capability_resolutions.length} 项`);
  lines.push('');

  // 脚本 Harness 摘要
  lines.push('## 一、脚本 Harness 检查结果');
  lines.push('');
  lines.push(`| 指标 | 值 |`);
  lines.push(`|------|-----|`);
  lines.push(`| 总检查项 | ${scriptReport.summary.total} |`);
  lines.push(`| PASS | ${scriptReport.summary.pass} |`);
  lines.push(`| FAIL | ${scriptReport.summary.fail} |`);
  lines.push(`| WARN | ${scriptReport.summary.warn} |`);
  lines.push(`| SKIP | ${scriptReport.summary.skip} |`);
  lines.push(`| BLOCKER 数 | ${scriptReport.summary.blockers} |`);
  lines.push(`| **裁定** | **${verdict}** |`);
  lines.push('');

  // 失败项明细
  const failedChecks = scriptReport.checks.filter(c => c.status === 'FAIL');
  if (failedChecks.length > 0) {
    lines.push('### 失败项明细');
    lines.push('');
    for (const check of failedChecks) {
      lines.push(`#### ${severityBadge(check.severity)} ${check.id}`);
      lines.push('');
      lines.push(`- **描述**: ${check.description}`);
      lines.push(`- **详情**: ${check.details}`);
      if (check.affected_files?.length) {
        lines.push(`- **涉及文件**: ${check.affected_files.join(', ')}`);
      }
      if (check.suggestion) {
        lines.push(`- **建议**: ${check.suggestion}`);
      }
      if (check.source) {
        lines.push(`- **来源**: ${check.source}`);
      }
      lines.push('');
    }
  }

  // 警告项
  const warnChecks = scriptReport.checks.filter(c => c.status === 'WARN');
  if (warnChecks.length > 0) {
    lines.push('### 警告项');
    lines.push('');
    for (const check of warnChecks) {
      lines.push(`- ${severityBadge(check.severity)} **${check.id}**: ${check.details}`);
    }
    lines.push('');
  }

  // Visual Handoff：结构化解析与可达性（仅 spec 且 spec 声明 handoff 并由脚本写出 visual_resolution_rows）
  if (phase === 'spec') {
    const vRows = collectVisualResolutionRows(scriptReport);
    if (vRows.length > 0) {
      lines.push('### Resolved Visual Sources');
      lines.push('');
      lines.push('| ref_id | declared_path | declared_url | resolution_kind | agent_reachable | resolved_absolute | note |');
      lines.push('|--------|----------------|--------------|-----------------|-----------------|-------------------|------|');
      for (const row of vRows) {
        lines.push(
          '| ' +
            [
              escapeMdCell(row.ref_id),
              escapeMdCell(row.declared_path ?? '—'),
              escapeMdCell(row.declared_url ?? '—'),
              escapeMdCell(row.resolution_kind ?? '—'),
              escapeMdCell(String(row.agent_reachable)),
              escapeMdCell(row.resolved_absolute ?? '—'),
              escapeMdCell(row.note ?? '—'),
            ].join(' | ') +
            ' |',
        );
      }
      lines.push('');
    }
  }

  // AI Harness
  lines.push('## 二、AI Harness 语义验证');
  lines.push('');
  if (aiReportContent) {
    lines.push(aiReportContent);
  } else {
    const dir = ensureReportDir(projectRoot, feature, phase, frameworkRoot);
    const promptPath = path.join(dir, 'ai-prompt.md');
    if (fs.existsSync(promptPath)) {
      lines.push(`> AI Harness prompt 已生成，请将以下文件发送给任意 AI 模型执行验证：`);
      lines.push(`> \`${path.relative(process.cwd(), promptPath)}\``);
    } else {
      lines.push('> AI Harness 尚未执行。');
    }
  }
  lines.push('');

  // plan c8e5b3f1 t2 A：blocked capability 明细（人读面，非门禁）——从 capability_resolutions 确定性
  // 提取 active ∧ blocked 的事实。requirement 专属话术只来自该 capability 的 attempt.detail（原样转述），
  // 通用段不夹带专属建议。
  const blockedFacts = collectBlockedCapabilityFacts({ capabilities: scriptReport.capability_resolutions });
  if (blockedFacts.length > 0) {
    lines.push('## 二·五、blocked capability 明细');
    lines.push('');
    for (const fact of blockedFacts) {
      lines.push(`### capability: ${fact.capability}（axis=${fact.axis}）`);
      lines.push('');
      if (fact.unresolved.length === 0) {
        lines.push(
          `- applicability invalid：provider=${fact.applicability_provider ?? 'n/a'}` +
            (fact.applicability_dependencies.length > 0
              ? `，path=${fact.applicability_dependencies.map((d) => d.path).join(', ')}`
              : '') +
            '。补齐该输入后重跑当前 phase。',
        );
      }
      for (const u of fact.unresolved) {
        lines.push(`- input=${u.input} source=${u.source}${u.detail ? `：${u.detail}` : ''}`);
        if (u.upstream_producer) {
          lines.push(`  upstream_producer=${u.upstream_producer}`);
        }
        if (u.dependencies.length > 0) {
          lines.push(
            `  dependencies: ${u.dependencies.map((d) => `${d.path}${d.exists ? '' : ' (missing)'}`).join(', ')}`,
          );
        }
      }
      lines.push('');
    }
  }

  // 最终裁定
  lines.push('## 三、最终裁定');
  lines.push('');
  // plan f7045213 返修 R3：按传入结论分支；blockedFacts 只选 INCOMPLETE 的原因文案（旧调用方不传结论时，
  // legacy PASS 遇 blocked capability 仍按 INCOMPLETE 写——只会更严，不会把非 PASS 写成 PASS）。
  if (verdict === 'FAIL') {
    lines.push(
      scriptReport.summary.blockers > 0
        ? `**FAIL** — 存在 ${scriptReport.summary.blockers} 个 BLOCKER 级别失败，必须修复后重新验证。`
        : '**FAIL** — 报告合法性或质量轴判定未通过（见 summary.json 的 report_validity / quality_axes），必须修复后重新验证。',
    );
  } else if (blockedFacts.length > 0) {
    // review P2：已列出 blocked capability（脚本 checks 或无 BLOCKER，但 capability unresolved）——
    // 不得宣告 PASS，明确阶段 INCOMPLETE、先补输入重跑（不改 ScriptReport 领域模型）。
    lines.push(
      `**INCOMPLETE** — 脚本 Harness 未发现 BLOCKER 失败，但存在 ${blockedFacts.length} 个 blocked capability（见上「blocked capability 明细」）；` +
      '阶段因 capability 输入未解析为 INCOMPLETE，请补齐输入后重跑当前 phase。',
    );
  } else if (verdict === 'INCOMPLETE') {
    lines.push(
      '**INCOMPLETE** — 本阶段未就绪（如外部设备或环境阻塞），不得视为通过；按 summary.json 的 next_action 处理后重跑当前 phase。',
    );
  } else {
    lines.push('**PASS** — 脚本 Harness 未发现 BLOCKER 失败。注意：脚本 PASS 不代表阶段闭环完成，仍必须继续执行 verifier 语义验证并填写 completion receipt。');
  }
  lines.push('');

  if (phase === 'review') {
    const { featureReviewCoverageDisclosure } = require('./diff-scope') as typeof import('./diff-scope');
    lines.push(featureReviewCoverageDisclosure(projectRoot, feature), '');
  }
  const report = lines.join('\n');
  const dir = ensureReportDir(projectRoot, feature, phase, frameworkRoot);
  fs.writeFileSync(path.join(dir, 'merged-report.md'), report, 'utf-8');

  return report;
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

function severityBadge(severity: Severity): string {
  switch (severity) {
    case 'BLOCKER': return '🚫';
    case 'MAJOR': return '⚠️';
    case 'MINOR': return 'ℹ️';
  }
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
