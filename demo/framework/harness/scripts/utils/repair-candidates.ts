// ============================================================================
// repair-candidates.ts — 责任阶段统一路由的单一共享事实层（plan b6e4c9f2 t1）
// ----------------------------------------------------------------------------
// 宿主实锤（run 20260816T125231Z-4a2d28）：review 发现 3 条可信 MAJOR 产品缺陷，
// 但「存在可回修缺陷」这一事实的唯一采集器写死在 goal-runner 的 testing 分支，
// assess 收到 deterministic_defects=[] 只能连推 rerun_phase:review 直到耗尽。
// 本模块把缺陷事实提升为 summary.repair_candidates[]（可选字段）——manual/batch/goal
// 三模式消费同一事实，goal 的 deterministic_defects 从此只是其指纹投影。
//
// 设计红线（codex 三轮定稿）：
// · 复用 CorrectionCategory，真实修复对象与负责方由 repair-responsibility 解析；
//   verification 保留具体产物/义务负责方，路径或剩余队列不再一律兜底 coding。
// · 两层指纹：item_fingerprint=hash(编号+规范化文件+规范化摘要)——缺陷身份；
//   round_fingerprint=排序后 item 集合 hash——整轮防震荡。不新增第三种指纹或账本。
// · review 侧信任合取：报告结构可信 + verifier 对该条**逐条**验证 confirmed
//   （issue_accuracy 抽样全局 PASS 不够——误报率≤10% 也 PASS，一个幻觉 CR 不得驱动
//   coding 改正确代码）；legacy conditional_review_authorization 不再抑制自动回退。
// ============================================================================

import * as fs from 'fs';
import * as path from 'path';
import * as YAML from 'yaml';
import { inferLegacyProjectRoot, isInsideProjectRoot, realProjectPath, resolveDependencyPath, validateProjectRelativePath } from './project-relative-path';
import { createHash } from 'crypto';
import { citesFilePath, extractTables, getSectionContent, extractDeclaredVerdict, extractReviewVerdict } from './markdown-parser';
import type { CorrectionCategory } from './correction-routing';
import type { ExecutionScopeInput } from './execution-scope';
import { deviceTestEvidencePath } from './device-test-evidence-shared';
import type { GoalRunEvent } from './goal-runner-phase';
import { isBlockingCheck, resultBasisOwner, type CurrentDisposition } from './check-disposition';
import type { FidelityIntentSsot } from './fidelity-shared';
import { currentRepairObject, resolveRepairResponsibility, repairResponsibilityContext, repairOwnerArtifactTargets, repairOwnerSourceTargets, workUnitMayWritePath, workUnitWriteDomains, factsRepairResponsibility, type RepairResponsibilityContext, type RepairResponsibility } from './repair-responsibility';

/** 与现有 correction 类别一致，具体负责方由真实对象解析。 */
export type RepairOwnerCategory = CorrectionCategory;

/** 只读交接定位，不参与归属、指纹或修复进展；原 StepResult 仍是结果真源。 */
export interface RepairEvidenceRef {
  trace_path: string;
  case_id: string;
  step_index: number;
  derived_plan_path?: string;
  artifact_paths?: string[];
}

export interface RepairCandidate {
  /** 缺陷编号（review 表 ID 列，如 CR-001）或机器 check id */
  id: string;
  /** 责任类别（既有 CorrectionCategory 子集；phase 由 assess 按 workflow 映射） */
  category: RepairOwnerCategory;
  /** 规范化涉及文件（posix 相对路径，排序去重） */
  files: string[];
  /** 修复建议/问题描述摘要（单行截断） */
  summary: string;
  /** 缺陷身份指纹：hash(id + files + summary 规范化) */
  item_fingerprint: string;
  /** 生产阶段（审计与注入定位；不参与归属判定） */
  source_phase: string;
  evidence_refs?: RepairEvidenceRef[];
  /**
   * adjudicated-repair-loop（plan e2b7c4a9）：信号级候选标记。
   * 仅 testing 视觉信号候选携带 `'signal@1'`（identity = sha256(computeDefectFingerprint)）；
   * 无字段 = legacy check-domain 候选——可诊断/路由，但**不参与**累计 one-shot 收敛
   * 与 no-op 判定（新旧同为 64-hex，不可凭内容区分，只能凭本标记）。
   */
  identity_schema?: 'signal@1';
}

// ---------------------------------------------------------------------------
// 指纹（两层）
// ---------------------------------------------------------------------------

function sha256Hex(text: string | Buffer): string {
  return createHash('sha256').update(text).digest('hex');
}

function normalizeFiles(files: readonly string[]): string[] {
  return [...new Set(files.map(f => f.trim().replace(/\\/g, '/')).filter(Boolean))].sort();
}

/** review 定位中的行号不属于文件身份；历史别名回放与当前问题表共用。 */
function normalizeReviewFiles(files: readonly string[]): string[] {
  return normalizeFiles(files.map(file => file.replace(/`/g, '').trim().replace(/:\d+(?:-\d+)?$/, ''))
    .filter(file => file && file !== '-'));
}

function normalizeSummary(text: string): string {
  return text.replace(/\s+/g, ' ').trim().slice(0, 400);
}

export function itemFingerprintOf(id: string, files: readonly string[], summary: string): string {
  return sha256Hex([id.trim(), ...normalizeFiles(files), normalizeSummary(summary)].join('\n'));
}

/** 整轮防震荡指纹：排序后的 item_fingerprint 集合 hash（与 goal-runner
 *  roundFingerprintOf 同构——排序去重连接再 hash；同一轮缺陷集合恒同指纹）。 */
export function roundFingerprintOfCandidates(
  candidates: readonly Pick<RepairCandidate, 'item_fingerprint'>[],
): string {
  return sha256Hex([...new Set(candidates.map(c => c.item_fingerprint))].sort().join('\n'));
}

// ---------------------------------------------------------------------------
// 归属推导（路径域兜底——机器 check id 归属在各生产点显式给定，优先于此）
// ---------------------------------------------------------------------------

/**
 * 按涉及文件路径域推导责任类别（codex 优先级②）。
 * 全部文件同域才归类；混合域/空清单 → null（不产 candidate）。
 * 来源只有已有产物/源码契约；未知或混合目标不猜成 coding。
 */
export function deriveCategoryFromFiles(files: readonly string[], context: RepairResponsibilityContext = {}): RepairOwnerCategory | null {
  if (!files.length || files.some(isDesignAuthorityRepairFile)) return null;
  let authority: RepairResponsibilityContext;
  try { authority = repairResponsibilityContext({ frameworkRoot: path.resolve(__dirname, '../../..'), ...context }); }
  catch { return null; }
  const resolved = files.map(file => resolveRepairResponsibility({ ...authority, target: { files: [file] } }).category);
  return resolved.every(category => category && category === resolved[0]) ? resolved[0] : null;
}

// ---------------------------------------------------------------------------
// verifier 逐条验证块（issue-verification fenced block——与 read-image-evidence
// 同款「prompt 产出端与解析端共用 SSOT」契约）
// ---------------------------------------------------------------------------

export const ISSUE_VERIFICATION_FENCE = 'issue-verification';

export type IssueVerificationVerdict = 'confirmed' | 'refuted' | 'unclear';

export interface IssueVerificationEntry {
  issue: string;
  verdict: IssueVerificationVerdict;
  /**
   * 证据新鲜度绑定（codex review 冻结项⑥）：该条验证所依据的问题内容摘要。
   * 消费侧要求它与当前报告同一 CR 的内容一致——否则判为**上一轮旧产物**，不采信
   * （同一 CR ID 被复用但缺陷内容已变时，旧 confirmed 不得驱动自动回退）。
   * 缺失=旧格式=不采信（fail-closed），不新增 receipt/key/registry/ledger。
   */
  evidence?: string;
  /** 非法原始 verdict 不等同于合法 unclear，仅供同源诊断。 */
  invalid_reason?: string;
  /** Existing responsibility field, optional on a current independently-verified issue. No write grant. */
  repair_owner?: string;
  production_paths?: string[];
}

const ISSUE_FENCE_RE = new RegExp(
  '```' + ISSUE_VERIFICATION_FENCE + '\\s*\\r?\\n([\\s\\S]*?)```',
  'ig',
);

type IssueVerificationRead = {
  ok: boolean;
  entries: IssueVerificationEntry[];
  reason: string;
  unreadable?: { fragment: string; diagnostics: string[] };
};

function parseIssueVerificationYaml(fragment: string, normalize?: (rows: Array<Record<string, unknown>>) => unknown[]): IssueVerificationRead {
  const lineCounter = new YAML.LineCounter();
  let doc = YAML.parseDocument(fragment, { lineCounter, prettyErrors: false });
  if (doc.errors.length) {
    const lines = fragment.split(/\r?\n/);
    const first = doc.errors[0];
    const index = lineCounter.linePos(first.pos[0]).line - 1;
    const evidence = /^( +)(evidence:[ \t]+)([^\s"'|>\[\]{},&*!#?%@`][^\r\n]*)$/.exec(lines[index] ?? '');
    const continuation = lines[index + 1]?.match(/^( +)\S/)?.[1].length ?? 0;
    if (!normalize && evidence && continuation <= evidence[1].length
      && doc.errors.every(error => error.code === 'BLOCK_AS_IMPLICIT_KEY' && lineCounter.linePos(error.pos[0]).line === index + 1)) {
      // Read an unquoted single-line evidence value with a colon as the literal text it contains.
      const repaired = [...lines];
      repaired[index] = evidence[1] + evidence[2] + JSON.stringify(evidence[3]);
      const parsed = YAML.parseDocument(repaired.join('\n'));
      if (!parsed.errors.length) doc = parsed;
    }
    if (doc.errors.length) return { ok: false, entries: [], reason: `${ISSUE_VERIFICATION_FENCE} YAML不可解析（${doc.errors.length} 项）`,
      unreadable: { fragment, diagnostics: doc.errors.map(error => {
        const { line, col } = lineCounter.linePos(error.pos[0]);
        return `围栏内第 ${line} 行第 ${col} 列 ${error.code}：${error.message}\n${lines[line - 1]?.slice(0, 200) ?? ''}`;
      }) } };
  }
  let rows: unknown;
  try { rows = doc.toJS(); }
  catch (error) {
    const reason = `${ISSUE_VERIFICATION_FENCE} YAML不可解析：${(error as Error).message}`;
    return { ok: false, entries: [], reason, unreadable: { fragment, diagnostics: [reason] } };
  }
  if (!Array.isArray(rows)) return { ok: false, entries: [], reason: `${ISSUE_VERIFICATION_FENCE} 必须是原逐项数组` };
  const entries: IssueVerificationEntry[] = [];
  for (const row of normalize ? normalize(rows) : rows) {
    if (!row || typeof row !== 'object' || typeof row.issue !== 'string' || !row.issue.trim()) continue;
    const issue = row.issue.trim();
    const acceptanceStrength = issue.startsWith('acceptance_test_strength_');
    if (typeof row.verdict !== 'string' && !acceptanceStrength && !issue.startsWith('testing_failure_routing_')) continue;
    const raw = typeof row.verdict === 'string' ? row.verdict.toLowerCase() : undefined;
    const evidence = typeof row.evidence === 'string' && row.evidence.trim() ? row.evidence.trim() : undefined;
    const repairOwner = typeof row.repair_owner === 'string' && /^[a-z][a-z0-9_-]*$/.test(row.repair_owner) ? row.repair_owner : undefined;
    const paths = Array.isArray(row.production_paths) ? row.production_paths.filter((file: unknown) => typeof file === 'string') : undefined;
    const production = paths && (acceptanceStrength || paths.length === row.production_paths.length) ? paths : undefined;
    const invalid = raw === undefined ? 'verdict 缺失或不是字符串' : !['confirmed', 'refuted', 'unclear'].includes(raw) ? `非法 verdict=${raw}` : undefined;
    entries.push({
      issue,
      verdict: raw === 'confirmed' || raw === 'refuted' ? raw : 'unclear',
      ...(evidence ? { evidence } : {}),
      ...(repairOwner ? { repair_owner: repairOwner } : {}),
      ...(production ? { production_paths: [...new Set<string>(production)] } : {}),
      ...(invalid ? { invalid_reason: invalid } : {}),
    });
  }
  if (entries.length === 0) return { ok: false, entries: [], reason: '逐条验证块无合法条目' };
  return { ok: true, entries, reason: `${entries.length} 条逐条验证` };
}

/**
 * 从 verifier 报告解析逐条验证块。契约：
 * ```issue-verification
 * - issue: CR-001
 *   verdict: confirmed
 * ```
 * 无块/空块 → ok:false（消费方视为「未逐条验证」，零 candidate——fail-closed）。
 * verdict 非法值按 unclear 处理（不明确不产 candidate）。
 */
export function parseIssueVerificationBlock(text: string): IssueVerificationRead {
  if (!text || !text.trim()) return { ok: false, entries: [], reason: 'verifier 报告为空' };
  const blocks = [...text.matchAll(ISSUE_FENCE_RE)];
  if (blocks.length !== 1) return { ok: false, entries: [], reason: `需要唯一 ${ISSUE_VERIFICATION_FENCE} fenced 块` };
  return parseIssueVerificationYaml(blocks[0][1]);
}

export function uniqueIssueVerification(entries: readonly IssueVerificationEntry[], issue: string): IssueVerificationEntry | undefined {
  const rows = entries.filter(row => row.issue === issue);
  return rows.length === 1 && !rows[0].invalid_reason && !!rows[0].evidence ? rows[0] : undefined;
}

export function latestIssueAnswerIndex(reports: ReadonlyArray<{ entries: readonly IssueVerificationEntry[] }>, issue: string): number {
  return reports.findIndex(report => report.entries.some(entry => entry.issue === issue));
}

/** The same parsed answer determines both eligibility and the next review brief. */
export function issueVerificationRejection(read: IssueVerificationRead, issue: string): string | undefined {
  const rows = read.entries.filter(row => row.issue === issue);
  if (rows.length > 1) return '同题出现多条答复，请保留唯一逐项裁决。';
  if (rows.length === 1) return rows[0].invalid_reason ?? (rows[0].evidence ? undefined : '缺少具体 evidence，请补该题依据。');
  return read.unreadable ? `${read.reason}。${read.unreadable.diagnostics[0] ?? ''}`
    : `缺少该题的逐项答复${read.ok ? '' : `（${read.reason}）`}。`;
}

type TestStrengthCheck = { id: string; details?: string; affected_files?: readonly string[] };

function citesAffectedFile(evidence: string, file: string, files: readonly string[]): boolean {
  const basename = path.posix.basename(file);
  return citesFilePath(evidence, file === basename ? `./${file}` : file)
    || (files.filter(other => path.posix.basename(other) === basename).length === 1 && citesFilePath(evidence, basename, false));
}

/** The signed comparison identifies the check. The response supplies its independent judgment. */
export function readTestStrengthVerification(input: {
  check: TestStrengthCheck;
  verifierReportText: string | null;
  verifierSubjectCurrent: boolean;
}): IssueVerificationEntry | string {
  const { check } = input;
  if (!input.verifierSubjectCurrent) return '缺当前比较的独立核验原件';
  if (check.id !== 'coding_existing_test_preserved' || !check.affected_files?.length || !check.details?.trim()) return '缺当前机器比较及涉及测试文件';
  const parsed = parseIssueVerificationBlock(input.verifierReportText ?? '');
  if (!parsed.ok) return parsed.reason ?? '缺可解析的 issue-verification 块';
  const entries = parsed.entries.filter(entry => entry.issue === check.id);
  if (entries.length === 0) return `缺 ${check.id} 逐条裁决`;
  if (entries.length !== 1) return `${check.id} 逐条裁决重复或冲突`;
  const [entry] = entries;
  if (entry.invalid_reason) return entry.invalid_reason;
  if (!entry.evidence?.trim()) return '缺前像、当前断言或证据缺口的具体说明';
  if (entry.verdict === 'unclear') return entry;
  const evidence = entry.evidence.replace(/\\/g, '/');
  const files = normalizeFiles(check.affected_files).map(file => file.replace(/^\.\//, ''));
  const missing = files.filter(file => !citesAffectedFile(evidence, file, files));
  if (entry.verdict === 'refuted' && missing.length) return `反证尚未说明这些受影响测试：${missing.join('、')}`;
  if (missing.length === files.length) return `依据须定位当前受影响测试之一：${files.join('、')}`;
  return entry;
}

export function testStrengthVerification(input: Parameters<typeof readTestStrengthVerification>[0]): IssueVerificationEntry | null {
  const response = readTestStrengthVerification(input);
  return typeof response === 'string' ? null : response;
}

// ---------------------------------------------------------------------------
// review 侧生产点
// ---------------------------------------------------------------------------

type DeclinedRepairIssue = Pick<RepairDeclineState, 'id' | 'summary' | 'files' | 'source_phase'> & { item_fingerprint?: string };

export interface ReviewCandidateInput {
  responsibility?: RepairResponsibilityContext;
  reviewFidelity?: ReviewFidelity | null;
  /** review-report.md 全文 */
  reportText: string;
  phaseIssues?: PhaseRepairIssues | null;
  /** verifier.report.md 全文（缺失传 null——零 candidate） */
  verifierReportText: string | null;
  /** @deprecated legacy receipt flag, ignored; human authorization cannot suppress a defect. */
  conditionalReceiptValid?: boolean;
  /** 整体验真失败抑制报告派生候选，独立原件仍可逐项核对。 */
  reportValidityBlocked: boolean;
  /**
   * plan 33784ed1 §4.5：有拒修在案的候选（resolveRepairDeclineState 的 declined_rounds>0）。
   * 与 verifierSubjectCurrent=false 合取时该行不成立——沿用的历史评审没看过拒修依据。
   */
  declinedFingerprints?: ReadonlySet<string>;
  /** 历史原料不全时只要求当前审查，不据此宣称指纹等价。来源仍是共享拒修回放。 */
  declinedIssues?: ReadonlyArray<DeclinedRepairIssue>;
  /** verifier 正文是否属于本轮签发的 subject（false = 沿用历史 subject）；缺省视为 true */
  verifierSubjectCurrent?: boolean;
}

export interface ReviewIssueRow {
  classification: string;
  id: string;
  severity: string;
  state: string;
  files: string[];
  summary: string;
  /** Concrete diagnosis locations, separate from the authority artifact to repair. */
  evidence?: string;
}

const ISSUE_COLUMNS = {
  id: ['编号', 'ID'],
  severity: ['严重程度', '严重等级'],
  classification: ['分类'],
  description: ['问题描述', '描述'],
  files: ['涉及文件'],
  fix: ['修复建议'],
  state: ['状态'],
  evidence: ['依据', '证据'],
} as const;

const reviewIssueId = (id: string): string => id.replace(/^open_finding:/, '');
const ISSUE_EVIDENCE_LINE_REF = /`([^`\r\n]+?):(\d+)(?:-(\d+))?`/g;

export function getReviewIssueTable(reportText: string) {
  const section = getSectionContent(reportText, '问题清单');
  const table = section && extractTables(section)[0];
  if (!table) return null;
  const keys = Object.keys(ISSUE_COLUMNS) as Array<keyof typeof ISSUE_COLUMNS>;
  const headers = table.headers.map(header => header.replace(/[*`]/g, '').split(/[/／]/).map(name => name.trim()));
  const columns = Object.fromEntries(keys.map(key => [key, headers.flatMap((names, index) => {
    const aliases: readonly string[] = ISSUE_COLUMNS[key];
    return names.some(name => aliases.some(alias => name === alias || name.startsWith(alias + '（') || name.startsWith(alias + ' ('))
      || key === 'id' && name === '问题编号') ? [index] : [];
  })])) as Record<keyof typeof ISSUE_COLUMNS, number[]>;
  const cells = (row: string[], key: keyof typeof ISSUE_COLUMNS): string[] =>
    [...new Set(columns[key].map(index => (row[index] ?? '').trim()).filter(Boolean))];
  const missing = keys.filter(key => key !== 'state' && key !== 'evidence' && !columns[key].length)
    .map(key => ISSUE_COLUMNS[key].join('/'));
  const idCounts = new Map<string, number>();
  for (const row of table.rows) for (const id of cells(row, 'id')) {
    idCounts.set(id, (idCounts.get(id) ?? 0) + 1);
  }
  const conflicts = table.rows.flatMap((row, index) =>
    keys.some(key => cells(row, key).length > 1) || cells(row, 'id').some(id => idCounts.get(id) !== 1) ? [index + 1] : []);
  return { ...table, columns, missing, conflicts, cells };
}

export function parseReviewIssueRows(reportText: string): ReviewIssueRow[] {
  const table = getReviewIssueTable(reportText);
  if (!table || !table.columns.id.length || !table.columns.severity.length || !table.columns.files.length) return [];
  return table.rows.flatMap((row, index) => {
    if (table.conflicts.includes(index + 1)) return [];
    const value = (key: keyof typeof ISSUE_COLUMNS): string => table.cells(row, key)[0] ?? '';
    const id = value('id');
    if (!id) return [];
    return [{ id, severity: value('severity'), classification: value('classification'), state: value('state'),
      files: normalizeReviewFiles(value('files').split(/[,，、;；\s]+/)),
      summary: normalizeSummary(value('fix') || value('description')),
      evidence: [...new Set([value('description'), value('evidence')].filter(Boolean))].join('；') }];
  });
}

export interface PhaseRepairIssues {
  phase: string;
  reportText: string;
  reportPath: string;
  /** Only proposals with readable current line references qualify for failed-phase diagnosis. */
  rows: ReviewIssueRow[];
  evidenceFiles: Array<{ label: string; content: string }>;
  diagnostics?: string[];
  /** Derived from an actual independent report invocation, never an authored report flag. */
  independentReviewRows?: readonly string[];
  /** Unique rows whose report and relevant source bytes match the verifier's signed input. */
  signedIssueIds?: readonly string[];
}

export type ReviewRunHistory = ReadonlyArray<{ run_id: string; events: GoalRunEvent[] }>;

function* independentReviewInvocations(projectRoot: string, feature: string, runId: string, reportPath: string,
  history?: ReviewRunHistory, options?: { includeUnanswered?: boolean }) {
  const { featureFilePath } = require('../../config') as typeof import('../../config');
  const { readExecutionRequestOriginal, acceptedSessionReport, handbackInvocationCompleted, readHandoffMaterial, sessionRunMaterialPath } = require('./session-execution-handoff') as typeof import('./session-execution-handoff');
  const { invocationCompleted } = require('./invocation-completion') as typeof import('./invocation-completion');
  const { workUnitExecutionRole } = require('./goal-phase-executor') as typeof import('./goal-phase-executor');
  const reportAbs = path.resolve(projectRoot, reportPath);
  try { realProjectPath(projectRoot, path.relative(projectRoot, reportAbs), 'independent review result'); }
  catch { return; }
  for (const run of [...history ?? readRepairDeclineHistory(projectRoot, feature, runId)].reverse()) {
    const runDir = featureFilePath(projectRoot, feature, 'goal-runs/' + run.run_id);
    try { realProjectPath(projectRoot, path.relative(projectRoot, runDir), 'independent review run'); }
    catch { continue; }
    for (const start of [...run.events].reverse()) {
      if (start.type !== 'agent_invoke_start' || start.phase !== 'review' || !start.invoke_id) continue;
      let original: ReturnType<typeof readExecutionRequestOriginal>;
      try { original = readExecutionRequestOriginal(runDir, start.invoke_id, run.events); }
      catch { continue; }
      if (!original) continue;
      const { request } = original;
      const ctx = request.context;
      if (options?.includeUnanswered && !ctx.workInput?.material.acceptanceReview) continue;
      if (ctx.feature !== feature || ctx.runId !== run.run_id || ctx.phase !== start.phase || request.invoke_id !== start.invoke_id
        || workUnitExecutionRole(request.context, request.purpose) !== 'verifier'
        || !request.write_boundary?.verifierResultPath || !request.pre_snapshot) continue;
      const sourceRoot = ctx.projectRoot;
      if (typeof sourceRoot !== 'string' || typeof ctx.runDir !== 'string') continue;
      const sourcePath = path.win32.isAbsolute(sourceRoot) && !sourceRoot.startsWith('/') ? path.win32 : path.posix;
      if (!sourcePath.isAbsolute(sourceRoot) || !sourcePath.isAbsolute(ctx.runDir)) continue;
      const inCurrentRoot = (file: string): string | null => {
        try {
          const relative = sourcePath.isAbsolute(file) ? sourcePath.relative(sourceRoot, file) : file;
          return path.resolve(projectRoot, validateProjectRelativePath(projectRoot, relative, 'independent review evidence'));
        } catch { return null; }
      };
      if (inCurrentRoot(ctx.runDir) !== path.resolve(runDir)
        || inCurrentRoot(request.write_boundary.verifierResultPath) !== reportAbs) continue;
      const relocated = path.resolve(sourceRoot) !== path.resolve(projectRoot);
      if (relocated) {
        // Only a signed original at the same run-relative location travels with an archived report.
        const issuer = original.event;
        const reference = issuer.handoff_request;
        if (!reference || !ctx.owner || reference.path !== original.reference.path || reference.sha256 !== original.reference.sha256
          || issuer.phase !== start.phase || issuer.invoke_id !== start.invoke_id
          || issuer.attempt_id !== ctx.attemptId || issuer.owner_id !== ctx.owner.owner_id || issuer.owner_epoch !== ctx.owner.epoch
          || ctx.owner.run_id !== run.run_id || request.issued_at !== start.ts
          || request.write_boundary.executionRole !== 'verifier'
          || typeof request.write_boundary.projectRoot !== 'string'
          || sourcePath.relative(sourceRoot, request.write_boundary.projectRoot) !== '') continue;
      }
      const segment = run.events.slice(run.events.indexOf(start) + 1);
      const end = segment.find(event => event.type === 'agent_invoke_end' && event.phase === start.phase && event.invoke_id === start.invoke_id);
      try { if (!end || !handbackInvocationCompleted(runDir, original, end, run.events)) continue; }
      catch { continue; }
      const writes = segment.filter(event => event.type === 'phase_write_observed' && event.phase === start.phase && event.invoke_id === start.invoke_id
        && (event as Record<string, unknown>).pre_snapshot === request.pre_snapshot!.sha256)
        .flatMap(event => {
          const observed = event as GoalRunEvent & { owned?: Array<{ path: string; post_sha256?: string | null }>;
            observations?: Array<{ path: string; post_sha256?: string | null }> };
          return [...(observed.owned ?? []), ...(observed.observations ?? [])];
        });
      const target = (file: string): boolean => inCurrentRoot(file) === reportAbs;
      const output = writes.filter(write => target(write.path)).at(-1);
      let accepted: { post_snapshot?: NonNullable<typeof request.pre_snapshot>; draft_outputs?: Record<string, string> } | undefined;
      let handedBack: ReturnType<typeof acceptedSessionReport> | undefined;
      let archivePath: string;
      const archivedName = 'independent-' + path.basename(reportPath);
      try {
        handedBack = end.handoff_report ? acceptedSessionReport(runDir, original, run.events) : undefined;
        if (handedBack?.event.handoff_report) accepted = readHandoffMaterial(runDir, handedBack.event.handoff_report);
        archivePath = sessionRunMaterialPath(runDir, path.join(runDir, path.dirname(original.reference.path), archivedName));
      } catch { continue; }
      const outputHash = output?.post_sha256 ?? (accepted
        ? accepted.post_snapshot?.entries.find(item => target(item.path))?.sha256
        : undefined);
      const latestHash = outputHash && !request.pre_snapshot.entries.some(item => target(item.path) && item.sha256 === outputHash)
        ? outputHash : undefined;
      if (!latestHash && !options?.includeUnanswered) continue;
      const entries = new Map(request.pre_snapshot.entries.filter(item => item.kind === 'file')
        .map(item => [inCurrentRoot(item.path), item.sha256]));
      const freshness = new Map<string, boolean>();
      const matchesCurrent = (file: string): boolean => {
        if (freshness.has(file)) return freshness.get(file)!;
        const absolute = path.resolve(projectRoot, file);
        let current = false;
        try {
          current = isInsideProjectRoot(projectRoot, absolute) && isInsideProjectRoot(fs.realpathSync(projectRoot), fs.realpathSync(absolute))
            && entries.get(absolute) === sha256Hex(fs.readFileSync(absolute));
        } catch { /* Missing or unreadable evidence cannot establish freshness. */ }
        freshness.set(file, current);
        return current;
      };
      yield { request, reportHash: latestHash, matchesCurrent, signedFiles: [...entries.keys()].filter((file): file is string => file !== null),
        requestPath: path.join(runDir, original.reference.path),
        archivePath, archived: accepted?.draft_outputs?.[archivedName],
        attendedArchive: handedBack?.event.handoff_report && path.join(runDir, handedBack.event.handoff_report.path) };
    }
  }
}

type IndependentReviewInvocation = ReturnType<typeof independentReviewInvocations> extends Generator<infer T> ? T : never;

function readIndependentReviewReport(invocation: IndependentReviewInvocation,
  liveReport: string): { text: string; file: string } | undefined {
  if (!invocation.reportHash) return undefined;
  if (invocation.archived && invocation.attendedArchive) {
    const bytes = Buffer.from(invocation.archived, 'base64');
    if (sha256Hex(bytes) === invocation.reportHash) return { text: bytes.toString('utf8'), file: invocation.attendedArchive };
  }
  for (const file of [invocation.archivePath, liveReport]) try {
    const bytes = fs.readFileSync(file);
    if (sha256Hex(bytes) === invocation.reportHash) return { text: bytes.toString('utf8'), file };
  } catch { /* A replaced or missing original remains unknown. */ }
  return undefined;
}

export function readIssuedAcceptanceReview(text: string, issues: Readonly<Record<string, readonly string[]>>): IssueVerificationRead {
  const fences = [...text.matchAll(/^ *```issue-verification[ \t]*$/gim)];
  const titled = [...text.matchAll(/^#{1,6}[ \t]+[^\r\n]*\bissue-verification\b[^\r\n]*\r?\n(?:[ \t]*\r?\n)*[ \t]*```(?:yaml|yml)[ \t]*\r?\n([\s\S]*?)^ *```[ \t]*$/gim)];
  const isIssued = (issue: unknown): issue is string => typeof issue === 'string' && Object.prototype.hasOwnProperty.call(issues, issue);
  if (fences.length + titled.length !== 1) return { ok: false, entries: [], reason: '需要唯一的 issue-verification 块' };
  if (fences.length === 1) {
    const parsed = parseIssueVerificationBlock(text);
    const entries = parsed.entries.filter(row => isIssued(row.issue));
    return { ...parsed, entries, ok: entries.length > 0,
      reason: parsed.ok && !entries.length ? '逐项答复未包含此轮签发题目' : parsed.reason };
  }
  return parseIssueVerificationYaml(titled[0][1], rows => rows.flatMap(row => {
      if (row?.issue !== undefined && row.id !== undefined && row.issue !== row.id) {
        return [row.issue, row.id].filter(isIssued).map(issue => ({ issue, verdict: 'invalid' }));
      }
      const issue = row?.issue ?? row?.id;
      return isIssued(issue) ? [{ ...row, issue }] : [];
  }));
}

/** Locate a CU review handback by its existing request, authorized result path and observed digest. */
export function readIndependentReviewOutputs(projectRoot: string, feature: string, runId: string, history?: ReviewRunHistory) {
  const { resolveFeatureArtifact } = require('../../config') as typeof import('../../config');
  const report = resolveFeatureArtifact(projectRoot, feature, 'review-report.md');
  return [...independentReviewInvocations(projectRoot, feature, runId, report.actualPath, history, { includeUnanswered: true })].flatMap(invocation => {
    const work = invocation.request.context.workInput?.material;
    const material = work?.acceptanceReview;
    if (!material) return [];
    const original = readIndependentReviewReport(invocation, report.actualPath);
    const read: IssueVerificationRead = original ? readIssuedAcceptanceReview(original.text, material)
      : { ok: false, entries: [], reason: '已签发 Review 未交回可核对的答卷原件' };
    const signed = new Set(invocation.signedFiles);
    return [{ material, signedSegments: work.segments, ...read, matchesCurrent: invocation.matchesCurrent,
      includesFile: (file: string) => signed.has(path.resolve(projectRoot, file)), originals: original ? [invocation.requestPath, original.file] : [] }];
  });
}

/** File references in a signed diagnosis must resolve in that request's read snapshot. */
function signedReviewEvidence(projectRoot: string, featureRoot: string, diagnosis: string, signedFiles: readonly string[], diagnostics?: string[]): string[] | null {
  const out = new Set<string>();
  const invalid = (file: string, reason: string): null => { diagnostics?.push(`${file}：${reason}`); return null; };
  const refs = [
    ...Array.from(diagnosis.matchAll(ISSUE_EVIDENCE_LINE_REF), ([, file]) => ({ file, located: true })),
    ...Array.from(diagnosis.matchAll(/`([^\s`():]+\.[A-Za-z0-9]+)`/g), ([, file]) => ({ file, located: false })),
  ];
  const abbreviated: Array<{ name: string; required: boolean }> = [];
  for (const { file, located } of refs) {
    const name = file.replace(/\\/g, '/');
    const paths = [...new Set([path.resolve(projectRoot, name), path.resolve(featureRoot, name)])];
    const matches = signedFiles.filter(signed => paths.includes(signed));
    if (!matches.length && !name.includes('/')) {
      if (paths.some(candidate => fs.existsSync(candidate))) return invalid(file, '不属于本轮已签发文件');
      abbreviated.push({ name, required: located });
      continue;
    }
    if (matches.length !== 1) return invalid(file, '无法唯一对应本轮已签文件或该发现的原审查报告');
    out.add(matches[0]);
  }
  for (const { name, required } of abbreviated) {
    const matches = signedFiles.filter(file => path.basename(file) === name);
    if (!matches.length && !required) continue; // Unlocated inline code such as flowStore.start is not a file reference.
    if (matches.length === 1) { out.add(matches[0]); continue; }
    const local = matches.filter(file => [...out].some(anchor => anchor.startsWith(path.dirname(file) + path.sep)));
    const closest = local.filter(file => !local.some(other => path.dirname(other).startsWith(path.dirname(file) + path.sep)));
    if (closest.length !== 1) return invalid(name, '文件名在本轮已签材料中无法唯一定位');
    out.add(closest[0]);
  }
  return [...out];
}

function nativeReviewRowEvidence(projectRoot: string, featureRoot: string, rows: readonly ReviewIssueRow[], row: ReviewIssueRow,
  invocation: IndependentReviewInvocation): string[] | null {
  if (!row.files.length || !row.evidence?.trim() || rows.filter(other => other.id === row.id).length !== 1) return null;
  const evidence = signedReviewEvidence(projectRoot, featureRoot, row.evidence, invocation.signedFiles);
  return evidence && evidence.every(invocation.matchesCurrent) && row.files.every(invocation.matchesCurrent) ? evidence : null;
}

function independentReviewRows(projectRoot: string, feature: string, runId: string | undefined,
  reportPath: string, reportText: string, rows: readonly ReviewIssueRow[], nativeTable = false, history?: ReviewRunHistory): string[] | undefined {
  if (!runId) return undefined;
  const { featureFilePath } = require('../../config') as typeof import('../../config');
  const { invocationCompleted } = require('./invocation-completion') as typeof import('./invocation-completion');
  const reportHash = sha256Hex(reportText);
  const runs = history ?? readRepairDeclineHistory(projectRoot, feature, runId);
  const completedOriginal = (file: string): boolean => runs.some(run => {
    const relative = path.relative(featureFilePath(projectRoot, feature, 'goal-runs/' + run.run_id), path.resolve(projectRoot, file));
    const parts = relative.split(path.sep);
    return parts.length >= 4 && parts[0] === 'phases' && run.events.some(event => event.type === 'agent_invoke_end'
      && event.phase === parts[1] && event.invoke_id === parts[2] && invocationCompleted({ ...event, exitCode: event.exit_code }));
  });
  for (const invocation of independentReviewInvocations(projectRoot, feature, runId, reportPath, runs)) {
    if (invocation.reportHash !== reportHash) return undefined;
    if (nativeTable) {
      const table = getReviewIssueTable(reportText);
      if (!table || table.missing.length) return [];
      return rows.filter(row => nativeReviewRowEvidence(projectRoot, featureFilePath(projectRoot, feature, ''), rows, row, invocation) !== null).map(row => row.id);
    }
    return rows.filter(row => {
      const evidence = readableIssueEvidence(projectRoot, row.evidence ?? '', { feature });
      return row.files.length > 0 && rows.filter(other => other.id === row.id).length === 1
        && row.files.every(invocation.matchesCurrent) && !!row.evidence?.trim()
        && evidence.every(file => invocation.matchesCurrent(file.label) || completedOriginal(file.label));
    }).map(row => row.id);
  }
  return undefined;
}

type IndependentReviewFinding = { id: string; item_fingerprint: string; owner: string; files: string[]; detail: string;
  evidence: string[]; verificationRequired?: boolean };

/** Project active signed issues from the report originals, with each existing repair-group identity. */
export function readIndependentReviewFindings(input: RepairResponsibilityContext & {
  projectRoot: string; feature: string; runId: string; verifierReportText?: string | null;
  phaseIssues?: PhaseRepairIssues | null;
  readReviewHistory?: () => ReviewRunHistory;
}): { findings: IndependentReviewFinding[]; closed: ReadonlySet<string> } {
  const { resolveFeatureArtifact, featureFilePath } = require('../../config') as typeof import('../../config');
  const { loadFidelityIntentSsot } = require('./fidelity-shared') as typeof import('./fidelity-shared');
  const { projectRoot, feature, runId } = input;
  const report = resolveFeatureArtifact(projectRoot, feature, 'review-report.md');
  const featureRoot = featureFilePath(projectRoot, feature, '');
  const fidelity = loadFidelityIntentSsot(projectRoot, feature);
  const currentVerification = parseIssueVerificationBlock(input.verifierReportText ?? '').entries.map(entry => ({ ...entry, issue: reviewIssueId(entry.issue) }));
  const seen = new Set<string>();
  const closed = new Set<string>();
  const out = new Map<string, IndependentReviewFinding>();
  let currentHash: string | undefined;
  try { currentHash = sha256Hex(fs.readFileSync(report.actualPath)); } catch { /* Archived originals may still be available. */ }
  const rechecks = new Map<string, { entry: IssueVerificationEntry; originals: string[] }>();
  const reviewGaps = new Map<string, string>();
  const rel = (file: string): string => path.relative(projectRoot, file).replace(/\\/g, '/');
  const originals = [...independentReviewInvocations(projectRoot, feature, runId, report.actualPath, input.readReviewHistory?.())].flatMap((invocation, index) => {
    const original = readIndependentReviewReport(invocation, report.actualPath);
    if (!original) return [];
    const table = getReviewIssueTable(original.text);
    const verdict = extractReviewVerdict(original.text).verdict;
    const rows = table && !table.missing.length && verdict ? parseReviewIssueRows(original.text) : [];
    const findings = rows.filter(row => reviewIssueRequiresRepair({ ...row, state: '' }, fidelity)
      && rows.filter(other => other.id === row.id).length === 1);
    return [{ invocation, original, index, verdict, rows, findings }];
  });
  const archiveRoot = path.join(featureRoot, 'goal-runs');
  const archives = new Map(originals.filter(({ original }) => isInsideProjectRoot(archiveRoot, original.file))
    .map(record => [record.original.file, record]));
  const isReviewArchive = (file: string): boolean => {
    const [name, , phase, phases, , runs] = file.split(path.sep).reverse();
    return runs === 'goal-runs' && phases === 'phases' && phase === 'review'
      && (name === 'independent-' + path.basename(report.actualPath) || /^execution-report(?:-e\d+)?\.json$/.test(name));
  };
  for (const { invocation, original, index, verdict, rows, findings } of originals) {
    const parsed = parseIssueVerificationBlock(original.text);
    const issued = invocation.request.context.workInput?.evaluation?.disposition.problems.filter(problem =>
      !!problem.item_fingerprint && (problem.source_phase ?? problem.phase) === 'review' && !!problem.files?.length) ?? [];
    const assigned = new Map<string, Array<{ entry: IssueVerificationEntry; problem: typeof issued[number] }>>();
    const gaps = new Map(issued.map(problem => [problem.item_fingerprint!, parsed.ok ? '缺该发现的逐条裁决' : parsed.reason ?? '缺可解析的逐条裁决']));
    for (const entry of parsed.entries) {
      const evidence = entry.evidence ?? '';
      const sameId = issued.filter(problem => reviewIssueId(problem.id) === reviewIssueId(entry.issue));
      const explicitlyCitesFingerprint = /\bitem_fingerprint\s*[:=]\s*`?[0-9a-f]{64}\b/i.test(evidence);
      const named = sameId.filter(problem => evidence.includes(problem.item_fingerprint!));
      const matches = explicitlyCitesFingerprint || named.length ? named : sameId;
      if (matches.length !== 1) {
        for (const problem of sameId) gaps.set(problem.item_fingerprint!, '请用本题 item_fingerprint 区分同号发现或修正不匹配的指纹');
        continue;
      }
      const fp = matches[0].item_fingerprint!;
      if (rechecks.has(fp)) continue;
      assigned.set(fp, [...assigned.get(fp) ?? [], { entry, problem: matches[0] }]);
    }
    const currentFiles = assigned.size ? invocation.signedFiles.filter(file => !isReviewArchive(file)) : [];
    for (const [fp, responses] of assigned) {
      if (responses.length !== 1) { gaps.set(fp, '该发现的逐条裁决重复或冲突'); continue; }
      const [{ entry, problem }] = responses;
      if (entry.invalid_reason || !entry.evidence?.trim()) { gaps.set(fp, entry.invalid_reason ?? '缺当前观察与原发现的判断依据'); continue; }
      const stale = [...problem.files!, ...entry.production_paths ?? []].filter(file => !invocation.matchesCurrent(file));
      if (stale.length) { gaps.set(fp, `当前文件缺失、变动或未签发：${stale.join('、')}`); continue; }
      // The signed finding selects the older original. Its output digest is checked separately from current inputs.
      const historical = new Set((problem.evidence ?? []).map(file => path.resolve(projectRoot, file)).filter(file => {
        const archive = archives.get(file);
        return archive && archive.index > index && archive.findings.some(row => row.id === reviewIssueId(problem.id)
          && problem.files!.every(file => row.files.includes(file)) && itemFingerprintOf(row.id, problem.files!, row.summary) === fp);
      }));
      const diagnostics: string[] = [];
      const referenced = signedReviewEvidence(projectRoot, featureRoot, entry.evidence, [...currentFiles, ...historical], diagnostics);
      if (!referenced) { gaps.set(fp, diagnostics.join('；')); continue; }
      const changed = referenced.filter(file => !historical.has(file) && !invocation.matchesCurrent(file));
      if (changed.length) { gaps.set(fp, `所引当前证据已变动：${changed.map(rel).join('、')}`); continue; }
      gaps.delete(fp);
      rechecks.set(fp, { entry, originals: [rel(original.file), ...referenced.map(rel)] });
    }
    for (const [fp, reason] of gaps) if (!reviewGaps.has(fp)) reviewGaps.set(fp, reason);
    for (const row of findings) {
      const evidence = nativeReviewRowEvidence(projectRoot, featureRoot, rows, row, invocation);
      const currentResponse = invocation.reportHash === currentHash && !reviewIssueDiagnosis(row, currentVerification, {
        signedIssueIds: input.phaseIssues?.reportText === original.text ? input.phaseIssues.signedIssueIds : undefined,
      })
        ? uniqueIssueVerification(currentVerification, row.id) : undefined;
      for (const { category, files } of issueResponsibilityGroups(row, input, currentResponse?.repair_owner)) {
        const fp = itemFingerprintOf(row.id, files, row.summary);
        if (seen.has(fp)) continue;
        const recheck = rechecks.get(fp);
        const response = recheck?.entry ?? currentResponse;
        if (response?.verdict === 'refuted' || evidence !== null && reviewIssueClosed(row.state)) {
          seen.add(fp); closed.add(fp); out.delete(fp); continue;
        }
        if (verdict !== '有条件通过' && verdict !== '不通过') continue;
        const confirmed = (evidence !== null || recheck?.entry.verdict === 'confirmed') && response?.verdict !== 'unclear';
        const owner = confirmed ? resolveRepairResponsibility({ ...input, currentPhase: 'review', target: { files, category } }).owner : 'review';
        if (!owner) continue;
        // A newer unverified observation does not supersede a still-current independent original.
        if (confirmed) seen.add(fp);
        if (!confirmed && out.has(fp)) continue;
        out.set(fp, { id: row.id, item_fingerprint: fp, owner, files,
          detail: [row.evidence, row.summary, response?.evidence, !recheck && reviewGaps.has(fp) ? `上次复核未采用：${reviewGaps.get(fp)}` : undefined].filter(Boolean).join('；'),
          evidence: [...new Set([rel(original.file), ...(evidence ?? []).map(rel), ...recheck?.originals ?? []])],
          ...(!confirmed ? { verificationRequired: true } : {}) });
      }
    }
  }
  return { findings: [...out.values()], closed };
}

/** The existing test-strength protocol may be returned by the unit's actual independent reviewer. */
export function independentReviewTestStrength(input: {
  projectRoot: string; feature: string; runId?: string;
  check: TestStrengthCheck;
}): IssueVerificationEntry | null {
  if (!input.runId || input.check.id !== 'coding_existing_test_preserved' || !input.check.affected_files?.length) return null;
  const { resolveFeatureArtifact } = require('../../config') as typeof import('../../config');
  const { testStrengthFactSha256 } = require('./verifier-material') as typeof import('./verifier-material');
  const report = resolveFeatureArtifact(input.projectRoot, input.feature, 'review-report.md');
  const comparison = testStrengthFactSha256(input, input.check);
  for (const invocation of independentReviewInvocations(input.projectRoot, input.feature, input.runId, report.actualPath)) {
    if (!input.check.affected_files.every(invocation.matchesCurrent)) continue;
    const original = readIndependentReviewReport(invocation, report.actualPath);
    if (!original) continue;
    const result = testStrengthVerification({ check: input.check, verifierReportText: original.text, verifierSubjectCurrent: true });
    if (!result) continue;
    const signed = invocation.request.context.workInput?.material.testStrengthComparisonSha256;
    if (signed !== comparison) continue;
    const references = readableIssueEvidence(input.projectRoot, result.evidence ?? '', { feature: input.feature });
    if (references.every(file => invocation.matchesCurrent(file.label))) return result;
  }
  return null;
}

export function verifierSemanticChecks(reportText: string, phase: string, feature?: string): Record<string, unknown>[] {
  const findings: Record<string, unknown>[] = [];
  for (const block of reportText.matchAll(/```(?:yaml|yml)\s*\r?\n([\s\S]*?)```/g)) {
    try {
      const result = YAML.parse(block[1])?.verification_result;
      if (result?.phase !== phase || feature && result.feature !== feature || !Array.isArray(result?.checks)) continue;
      findings.push(...result.checks.filter((row: unknown): row is Record<string, unknown> => !!row && typeof row === 'object' && !Array.isArray(row)));
    } catch { /* The existing diagnosis path requests a readable independent conclusion. */ }
  }
  return findings;
}

/** The verifier's structured findings share the existing row-level confirmation and owner route. */
export function readVerifierSemanticIssues(projectRoot: string, feature: string, phase: string, reportText: string, reportPath: string, frameworkRoot = path.resolve(__dirname, '../../..'), runId = process.env.MAISON_GOAL_RUN_ID?.trim()): PhaseRepairIssues | null {
  if (phase !== 'spec' && phase !== 'plan') return null;
  const findings = verifierSemanticChecks(reportText, phase, feature);
  if (!findings.some(finding => finding.status === 'FAIL' && ['MAJOR', 'BLOCKER'].includes(String(finding.severity))
    && (!Array.isArray(finding.acceptance_ids) || finding.acceptance_ids.length > 0))) return null;
  const { SpecLoader } = require('./spec-loader') as typeof import('./spec-loader');
  const { resolveFeatureArtifact } = require('../../config') as typeof import('../../config');
  const acceptanceFile = resolveFeatureArtifact(projectRoot, feature, 'acceptance.yaml');
  let inputs: import('./capability-resolution').ResolvedPhaseInputs | undefined;
  if (!acceptanceFile.exists) {
    const { resolveCapabilityResolutionEntryInput } = require('./capability-resolution-entry-input') as typeof import('./capability-resolution-entry-input');
    const { resolveCapabilityInputs } = require('./capability-resolution') as typeof import('./capability-resolution');
    const { resolveFeatureTrack } = require('./runtime-policy') as typeof import('./runtime-policy');
    const { loadFeatureTrackDecl } = require('./feature-track') as typeof import('./feature-track');
    const { relFeaturesDir } = require('../../config') as typeof import('../../config');
    const entry = resolveCapabilityResolutionEntryInput({ purpose: 'design-authority-probe', frameworkRoot, projectRoot, feature, phase,
      featuresDir: relFeaturesDir(projectRoot), ...(runId ? { goalRunId: runId } : {}) });
    inputs = resolveCapabilityInputs({ purpose: 'design-authority-probe', frameworkRoot, projectRoot, feature, phase,
      track: resolveFeatureTrack(loadFeatureTrackDecl(projectRoot, feature)), ...(runId ? { goalRunId: runId } : {}), ...entry }).inputs;
  }
  const acceptance = new SpecLoader(projectRoot, undefined, undefined, frameworkRoot).loadFeatureSpec(feature, inputs).acceptance;
  if (!acceptance) return null;
  const required = new Set([...acceptance.criteria, ...(acceptance.boundaries ?? [])].map(row => row.id));
  const rows: ReviewIssueRow[] = [], evidenceFiles = new Map<string, string>();
  const diagnostics: string[] = [];
  for (const finding of findings) {
    if (finding.status !== 'FAIL' || typeof finding.id !== 'string' || !['MAJOR', 'BLOCKER'].includes(String(finding.severity))) continue;
    // Severity alone cannot turn a suggestion into a mandatory product obligation.
    if (!Array.isArray(finding.acceptance_ids)) {
      diagnostics.push(`${finding.id}：旧发现未区分必需验收问题与建议；原独立 verifier 对照当前材料补 acceptance_ids（仅建议写 []），必需问题再补 affected_files 及逐条核实。不改历史报告、不从自由文本猜责任。`);
      continue;
    }
    if (!finding.acceptance_ids.length) continue;
    if (!finding.acceptance_ids.every(id => typeof id === 'string' && required.has(id))) {
      diagnostics.push(`${finding.id}：acceptance_ids 未对上当前验收；原独立 verifier 核对真实义务或明确为建议。`); continue;
    }
    if (findings.filter(other => other.id === finding.id).length !== 1 || typeof finding.details !== 'string' || typeof finding.suggestion !== 'string') {
      diagnostics.push(`${finding.id}：必需验收问题的编号重复或缺 details/suggestion；由原独立 verifier 补核当前原始发现。`); continue;
    }
    if (!Array.isArray(finding.affected_files) || !finding.affected_files.length || !finding.affected_files.every(file => typeof file === 'string')) {
      diagnostics.push(`${finding.id}：必需验收问题缺真实 affected_files；由原独立 verifier 补核责任对象。`); continue;
    }
    const files = normalizeReviewFiles(finding.affected_files as string[]);
    if (files.some(file => path.isAbsolute(file) || /^[A-Za-z]:/.test(file) || !isInsideProjectRoot(projectRoot, path.resolve(projectRoot, file)))) {
      diagnostics.push(`${finding.id}：affected_files 不是合法项目内目标；由原独立 verifier 核对实际责任产物。`); continue;
    }
    const referenceDiagnostics: string[] = [];
    const evidence = readableIssueEvidence(projectRoot, finding.details, { feature, diagnostics: referenceDiagnostics });
    diagnostics.push(...referenceDiagnostics.map(message => `${finding.id}：${message}；由原独立 verifier 明确证据引用。`));
    if (!evidence.length) { diagnostics.push(`${finding.id}：必需验收问题缺当前可读的项目相对路径:行号证据；由原独立 verifier 补核，不新增问题文件。`); continue; }
    let readable = true;
    for (const file of files) {
      try {
        if (!isInsideProjectRoot(fs.realpathSync(projectRoot), fs.realpathSync(path.resolve(projectRoot, file)))) { readable = false; break; }
        evidenceFiles.set(file, fs.readFileSync(path.resolve(projectRoot, file), 'utf8'));
      } catch { readable = false; break; }
    }
    if (!readable) { diagnostics.push(`${finding.id}：真实修复目标不可读取；由原独立 verifier 补核当前来源和责任对象。`); continue; }
    for (const entry of evidence) evidenceFiles.set(entry.label, entry.content);
    rows.push({ id: finding.id, severity: String(finding.severity), state: '', classification: '必需验收', files,
      summary: normalizeSummary(`${finding.details}；${finding.suggestion}`).trim(), evidence: finding.details });
  }
  if (!rows.length && !diagnostics.length) return null;
  if (acceptanceFile.exists) evidenceFiles.set(path.relative(projectRoot, acceptanceFile.actualPath).replace(/\\/g, '/'), fs.readFileSync(acceptanceFile.actualPath, 'utf8'));
  else {
    const resolved = inputs?.values.acceptance;
    if (resolved?.state === 'resolved') for (const dependency of resolved.binding.dependencies) {
      const file = resolveDependencyPath(projectRoot, dependency.path);
      if (dependency.exists && isInsideProjectRoot(projectRoot, file) && /\.(?:yaml|yml|md|json)$/.test(file)) {
        evidenceFiles.set(path.relative(projectRoot, file).replace(/\\/g, '/'), fs.readFileSync(file, 'utf8'));
      }
    }
  }
  return { phase, reportText, reportPath, rows, evidenceFiles: [...evidenceFiles].map(([label, content]) => ({ label, content })), diagnostics };
}

/** Upstream diagnosis cannot hand the current producer's own artifacts back as someone else's implementation work. */
function currentPhaseOwnsRepairTarget(phase: string, files: string[], context: RepairResponsibilityContext): boolean {
  return files.length > 0 && files.every(file => resolveRepairResponsibility({ ...context, currentPhase: phase, target: { files: [file] } }).owner === phase);
}

/** A producer may retain verification while its contract permits another legal modifier. */
function verifiedRepairOwnerMatches(result: RepairResponsibility, verifiedOwner?: string): boolean {
  return !verifiedOwner || result.owner === verifiedOwner
    || result.roles.verifier === verifiedOwner && result.roles.legalModifier === result.owner;
}

/** Current project-local evidence; no new evidence protocol or caller-provided freshness flag. */
export function readableIssueEvidence(projectRoot: string, text: string, context?: { feature?: string; diagnostics?: string[] }): Array<{ label: string; content: string }> {
  const out = new Map<string, string>();
  const unlocated: Array<{ label: string; detail: string }> = [];
  const refs = [...text.matchAll(ISSUE_EVIDENCE_LINE_REF)];
  if (!refs.length) return [];
  for (const ref of refs) {
    const rel = ref[1].replace(/\\/g, '/').replace(/^\.\//, '');
    const fail = (reason: string): void => { context?.diagnostics?.push(`${ref[0]}：${reason}`); };
    if (!isInsideProjectRoot(projectRoot, path.resolve(projectRoot, rel)) || path.isAbsolute(rel) || /^[A-Za-z]:/.test(rel)) {
      fail('证据引用越出项目范围'); continue;
    }
    const candidates = [path.resolve(projectRoot, rel)];
    if (context?.feature) {
      const { featureFilePath } = require('../../config') as typeof import('../../config');
      const featureRoot = featureFilePath(projectRoot, context.feature, '');
      const local = path.resolve(featureRoot, rel);
      if (isInsideProjectRoot(featureRoot, local)) candidates.push(local);
    }
    const existing = [...new Set(candidates)].filter(file => fs.existsSync(file));
    if (existing.length !== 1) {
      fail(existing.length ? `证据引用有歧义：${existing.map(file => path.relative(projectRoot, file).replace(/\\/g, '/')).join('、')}` : '证据文件不存在'); continue;
    }
    const abs = existing[0];
    try {
      if (!isInsideProjectRoot(fs.realpathSync(projectRoot), fs.realpathSync(abs))) { fail('证据链接越出项目范围'); continue; }
      const content = fs.readFileSync(abs, 'utf8');
      const lines = content.split(/\r?\n/);
      const start = Number(ref[2]); const end = Number(ref[3] ?? ref[2]);
      const label = path.relative(projectRoot, abs).replace(/\\/g, '/');
      if (start < 1 || end < start || end > lines.length || !lines.slice(start - 1, end).join('').trim()) {
        unlocated.push({ label, detail: `${ref[0]}：证据行号不存在或内容为空` });
        continue;
      }
      out.set(label, content);
    } catch { fail('证据文件不可读取'); }
  }
  for (const { label, detail } of unlocated) if (!out.has(label)) context?.diagnostics?.push(detail);
  return [...out].map(([label, content]) => ({ label, content }));
}

/** All production consumers resolve the same stage-owned artifact, including canonical/legacy rules. */
export function readPhaseRepairIssues(projectRoot: string, feature: string, phase: string,
  context?: { subjectId?: string | null; frameworkRoot?: string; runId?: string; readReviewHistory?: () => ReviewRunHistory }): PhaseRepairIssues | null {
  if (phase === 'spec' || phase === 'plan') {
    const { loadVerifierReportTextOrNull } = require('./verifier-evidence') as typeof import('./verifier-evidence');
    const { parseResultBlock, verifierReportMdFilename } = require('./verifier-subject') as typeof import('./verifier-subject');
    const { featurePhaseReportsDir } = require('../../config') as typeof import('../../config');
    const frameworkRoot = context?.frameworkRoot ?? path.resolve(__dirname, '../../..');
    const text = loadVerifierReportTextOrNull(projectRoot, feature, phase, { frameworkRoot, ...(context && 'subjectId' in context ? { subjectId: context.subjectId } : {}) });
    const terminal = parseResultBlock(text);
    if (!text || !terminal) return null;
    const file = path.join(featurePhaseReportsDir(projectRoot, feature, phase, frameworkRoot), verifierReportMdFilename(terminal.subject_id));
    return readVerifierSemanticIssues(projectRoot, feature, phase, text, path.relative(projectRoot, file).replace(/\\/g, '/'), frameworkRoot, context?.runId);
  }
  const name = phase === 'review' ? 'review-report.md' : phase === 'coding' ? 'upstream-issues.md'
    : phase === 'ut' ? 'testability-audit.md' : null;
  if (!name) return null;
  const { resolveFeatureArtifact } = require('../../config') as typeof import('../../config');
  try {
    const resolved = resolveFeatureArtifact(projectRoot, feature, name);
    if (!resolved.exists) return null;
    const reportText = fs.readFileSync(resolved.actualPath, 'utf8');
    const evidenceFiles = new Map<string, string>();
    const parsed = openReviewIssues(reportText);
    const diagnostics: string[] = [];
    const frameworkRoot = context?.frameworkRoot ?? path.resolve(__dirname, '../../..');
    let responsibilityContext: RepairResponsibilityContext | undefined;
    const authority = (): RepairResponsibilityContext => responsibilityContext ??= repairResponsibilityContext({ projectRoot, frameworkRoot, feature,
      runId: context?.runId ?? process.env.MAISON_GOAL_RUN_ID?.trim() });
    {
      const { loadVerifierReportTextOrNull } = require('./verifier-evidence') as typeof import('./verifier-evidence');
      const verification = parseIssueVerificationBlock(loadVerifierReportTextOrNull(projectRoot, feature, phase, { frameworkRoot }) ?? '');
      for (const row of parsed) {
        const verified = verification.entries.find(entry => entry.issue === row.id && entry.verdict === 'confirmed' && entry.repair_owner);
        if (!verified || reviewIssueDiagnosis(row, verification.entries, {})) continue;
        const target = resolveRepairResponsibility({ ...authority(), target: { files: row.files, owner: verified.repair_owner } });
        if (!verifiedRepairOwnerMatches(target, verified.repair_owner)) diagnostics.push(`${row.id}：核实的负责方与实际修复职责不一致：${target.reason}。请核对真实修复对象及其产物/修改/验证职责后独立重验；诊断页不能替代上游产物。`);
      }
    }
    if (!parsed.length && phase !== 'review') diagnostics.push('问题文件存在但没有可读取的问题表行。使用 ## 问题清单 与列 ID | 严重程度 | 分类 | 问题描述 | 涉及文件 | 修复建议；问题描述须含当前可读证据 `项目相对路径:行号`，涉及文件填真正修复对象。coding-upstream-issues@1 不接受纯叙述替代表格。');
    const rows = parsed.filter(row => {
      if (phase === 'review') return true;
      if (parsed.filter(other => other.id === row.id).length !== 1) return false;
      if (!row.files.length || row.files.some(file => !isInsideProjectRoot(projectRoot, path.resolve(projectRoot, file)))) return false;
      for (const file of row.files) {
        const abs = path.resolve(projectRoot, file);
        if (fs.existsSync(abs) && !isInsideProjectRoot(fs.realpathSync(projectRoot), fs.realpathSync(abs))) return false;
      }
      row.files = normalizeFiles(row.files.map(file => path.relative(projectRoot, path.resolve(projectRoot, file)).replace(/\\/g, '/')));
      if (currentPhaseOwnsRepairTarget(phase, row.files, authority())) { diagnostics.push(`${row.id}：修复目标属于当前 ${phase}，请在本阶段修正；上游提案应填写真正责任产物。`); return false; }
      const referenceDiagnostics: string[] = [];
      const evidence = readableIssueEvidence(projectRoot, row.evidence ?? '', { feature, diagnostics: referenceDiagnostics });
      diagnostics.push(...referenceDiagnostics.map(message => `${row.id}：${message}；由原独立 verifier 明确证据引用。`));
      if (!evidence.length) { diagnostics.push(`${row.id}：缺少可读的当前证据；在问题描述提供 \`项目相对路径:行号\`，不能把证据文件误作修复目标。`); return false; }
      row.summary = [row.evidence, row.summary].filter(Boolean).join('；').replace(/\s+/g, ' ').trim();
      for (const file of evidence) evidenceFiles.set(file.label, file.content);
      for (const file of row.files) {
        try { evidenceFiles.set(file, fs.readFileSync(path.resolve(projectRoot, file), 'utf8')); }
        catch { /* A missing authority may itself be the proposed gap; independent verification decides. */ }
      }
      return true;
    });
    const reportPath = path.relative(projectRoot, resolved.actualPath).replace(/\\/g, '/');
    return { phase, reportText, reportPath, rows,
      evidenceFiles: [...evidenceFiles].map(([label, content]) => ({ label, content })), diagnostics,
      ...(phase === 'review' ? { independentReviewRows: independentReviewRows(projectRoot, feature,
        context?.runId ?? process.env.MAISON_GOAL_RUN_ID?.trim(), reportPath, reportText, rows, true, context?.readReviewHistory?.()) } : {}) };
  } catch { return null; }
}

export function isDesignAuthorityRepairFile(file: string): boolean {
  return /(?:^|\/)(?:component-blueprint|change-unit)\.yaml$/.test(file) || file === 'framework.config.json';
}

/** The current subject must have read these exact proposal/evidence bytes, including runtime logs. */
export function phaseIssuesForVerifierSubject(projectRoot: string, feature: string, phase: string, subjectId: string | null,
  frameworkRoot?: string, phaseIssues?: PhaseRepairIssues | null, runId = process.env.MAISON_GOAL_RUN_ID?.trim(),
  currentEvidence?: { phaseIssues: PhaseRepairIssues | null; acceptanceEvidence: readonly import('./types').ContextFileEntry[];
    authorityReaders?: import('./identity-neutral-digest').IdentityNeutralDigestReaders },
  issuedMaterial?: import('./verifier-material').VerifierMaterialView): PhaseRepairIssues | null {
  const semantic = phase === 'spec' || phase === 'plan';
  if (currentEvidence) phaseIssues = currentEvidence.phaseIssues;
  else if (semantic || phaseIssues === undefined) phaseIssues = readPhaseRepairIssues(projectRoot, feature, phase, { ...(semantic ? { subjectId } : {}), frameworkRoot, runId });
  if (!phaseIssues) return null;
  if (!subjectId) return phase === 'review' ? phaseIssues : null;
  const { featurePhaseReportsDir } = require('../../config') as typeof import('../../config');
  const { readVerifierMaterialOrNull, collectCurrentAcceptanceEvidence, verifierMaterialFileMatchesCurrent } = require('./verifier-material') as typeof import('./verifier-material');
  const material = issuedMaterial ?? readVerifierMaterialOrNull(featurePhaseReportsDir(projectRoot, feature, phase, frameworkRoot), subjectId);
  if (phase === 'review') {
    if (!material || !verifierMaterialFileMatchesCurrent({ projectRoot, feature, material, file: phaseIssues.reportPath })) return phaseIssues;
    const { featureFilePath } = require('../../config') as typeof import('../../config');
    const featureRoot = featureFilePath(projectRoot, feature, '');
    const signedFiles = material.files.map(file => path.resolve(projectRoot, file.path));
    const matches = (file: string) => verifierMaterialFileMatchesCurrent({ projectRoot, feature, material,
      file: path.relative(projectRoot, path.resolve(projectRoot, file)).replace(/\\/g, '/') });
    const { rows } = phaseIssues;
    const signedIssueIds = rows.filter(row => rows.filter(other => other.id === row.id).length === 1 && row.files.every(matches)
      && signedReviewEvidence(projectRoot, featureRoot, row.evidence ?? '', signedFiles)?.every(matches)).map(row => row.id);
    return { ...phaseIssues, signedIssueIds };
  }
  if (!material) return null;
  if (runId && designRepairDeclines(projectRoot, feature, runId).length) {
    const { assembleGoalBrief, renderGoalBrief } = require('./goal-brief') as typeof import('./goal-brief');
    const brief = assembleGoalBrief(projectRoot, feature, { runId });
    if (![true, false].some(requirementInContext => sha256Hex(renderGoalBrief(brief, { requirementInContext }).replace(/\r\n/g, '\n')) === material.goal_brief_sha256)) return null;
  }
  // A verifier report is this subject's output; hashing it as its own input creates a cycle.
  const digestReaders = semantic ? currentEvidence?.authorityReaders ?? (require('./identity-neutral-digest') as typeof import('./identity-neutral-digest')).createIdentityNeutralDigestReaders() : undefined;
  const acceptanceEvidence = semantic ? (currentEvidence?.acceptanceEvidence ?? collectCurrentAcceptanceEvidence({ projectRoot, feature, phase, frameworkRoot, subjectId, phaseIssues, runId, authorityReaders: digestReaders }))
    .filter(entry => !entry.label.startsWith('(')) : [];
  for (const file of [...(semantic ? [] : [phaseIssues.reportPath]), ...phaseIssues.evidenceFiles.map(entry => entry.label), ...acceptanceEvidence.map(entry => entry.label)]) {
    try {
      if (!verifierMaterialFileMatchesCurrent({ projectRoot, feature, material, file, authorityReaders: digestReaders })) return null;
    } catch { return null; }
  }
  return semantic ? phaseIssues : { ...phaseIssues, signedIssueIds: phaseIssues.rows.map(row => row.id) };
}

/** A signed current issue table identifies each row. Other callers still need to bind its exact summary. */
function isVerificationEvidenceCurrent(
  evidence: string | undefined,
  row: { files: string[]; summary: string },
  signedIssueSource?: boolean,
): boolean {
  if (!evidence || !evidence.trim()) return false;
  const files = normalizeFiles(row.files).map(file => file.replace(/^\.\//, ''));
  const evidencePaths = evidence.replace(/\\/g, '/');
  if (files.length && !files.some(file => citesAffectedFile(evidencePaths, file, files))) return false;
  if (signedIssueSource && files.length) return true;
  const current = row.summary.replace(/\s+/g, '').toLowerCase();
  if (current.length === 0) return false;
  return evidence.replace(/\s+/g, '').toLowerCase().includes(current);
}

export type ReviewFidelity = Pick<FidelityIntentSsot, 'effective_fidelity' | 'acceptance_strictness'>;

function reviewIssueClosed(state: string): boolean {
  return /^(?:已关闭|已修复|closed|fixed)(?:$|[（(：:\s])/i.test(state.trim());
}

/** Classification is verified by the existing issue verifier; missing fidelity never grants disclosure. */
export function reviewIssueRequiresRepair(row: ReviewIssueRow, fidelity?: ReviewFidelity | null): boolean {
  if (!['BLOCKER', 'MAJOR'].includes(row.severity) || reviewIssueClosed(row.state)) return false;
  return !(row.classification === '视觉保真' && row.severity === 'MAJOR'
    && fidelity?.acceptance_strictness === 'best_effort'
    && ['pixel_1to1', 'semantic_layout', 'reference_only'].includes(fidelity.effective_fidelity));
}

function openReviewIssues(reportText: string, fidelity?: ReviewFidelity | null): ReviewIssueRow[] {
  return parseReviewIssueRows(reportText).filter(row => reviewIssueRequiresRepair(row, fidelity));
}

function sameDeclinedIssue(issue: DeclinedRepairIssue, row: ReviewIssueRow, sourcePhase?: string): boolean {
  if (!sourcePhase || sourcePhase === 'review') return issue.id === row.id && issue.summary.replace(/\s+/g, ' ').trim() === row.summary;
  return issue.source_phase === sourcePhase && !issue.summary.endsWith('…')
    && issue.summary.replace(/\s+/g, ' ').trim() === row.summary
    && (issue.files ? JSON.stringify(normalizeReviewFiles(issue.files)) === JSON.stringify(row.files) : issue.id === row.id);
}

export interface ReviewDiagnosisContext {
  reportText: string;
  rows?: ReviewIssueRow[];
  sourcePhase?: string;
  declinedFingerprints?: ReadonlySet<string>;
  declinedIssues?: ReadonlyArray<DeclinedRepairIssue>;
  verifierSubjectCurrent?: boolean;
  signedIssueIds?: readonly string[];
  diagnostics?: readonly string[];
}

/** Writer and runtime read the same proposal, diagnostics, refusal and subject context. */
export function buildCurrentVerifierDiagnosisContext(input: {
  projectRoot: string; feature: string; phase: string; frameworkRoot?: string; runId?: string;
  subjectId: string | null; phaseIssues?: PhaseRepairIssues | null; verifierSubjectCurrent?: boolean;
}): ReviewDiagnosisContext | undefined {
  const issues = input.phaseIssues === undefined ? readPhaseRepairIssues(input.projectRoot, input.feature, input.phase,
    { subjectId: input.subjectId, frameworkRoot: input.frameworkRoot, runId: input.runId }) : input.phaseIssues;
  if (!issues) return undefined;
  const signedIssueIds = issues.signedIssueIds ?? (['review', 'coding', 'ut'].includes(input.phase) && input.verifierSubjectCurrent !== false
    ? phaseIssuesForVerifierSubject(input.projectRoot, input.feature, input.phase, input.subjectId, input.frameworkRoot, issues, input.runId)?.signedIssueIds : undefined);
  return { reportText: issues.reportText, rows: issues.rows, diagnostics: issues.diagnostics, sourcePhase: input.phase, signedIssueIds,
    ...reviewRepairVerificationContext(input.projectRoot, input.feature, input.runId, input.verifierSubjectCurrent ?? true) };
}

/** 候选生产与失败诊断同一判据；合法 refuted/unclear 不因 verdict 本身被重投。 */
export function reviewIssueDiagnosis(
  row: ReviewIssueRow,
  entries: readonly IssueVerificationEntry[],
  context: Pick<ReviewDiagnosisContext, 'declinedFingerprints' | 'declinedIssues' | 'verifierSubjectCurrent' | 'sourcePhase' | 'signedIssueIds'>,
): string | null {
  const matches = entries.filter(entry => entry.issue === row.id);
  if (matches.length === 0) return `${row.id}：缺逐条验证条目`;
  if (matches.length !== 1) return `${row.id}：逐条验证条目重复/冲突`;
  const verified = matches[0];
  if (verified.invalid_reason) return `${row.id}：${verified.invalid_reason}`;
  if (!verified.evidence?.trim()) return `${row.id}：缺 evidence 绑定`;
  const bound = context.verifierSubjectCurrent !== false && context.signedIssueIds?.includes(row.id);
  if (!isVerificationEvidenceCurrent(verified.evidence, row, bound)) {
    return `${row.id}：evidence 未定位当前修复对象${bound ? '' : '或未绑定原问题摘要'}，请核对 ${row.files.join('、') || row.summary}`;
  }
  if (context.verifierSubjectCurrent === false
    && (context.declinedFingerprints?.has(itemFingerprintOf(row.id, row.files, row.summary))
      || context.declinedIssues?.some(issue => sameDeclinedIssue(issue, row, context.sourcePhase)))) {
    return `${row.id}：拒修在案，沿用的旧 subject 无法作当前逐条确认`;
  }
  return null;
}

/**
 * review 侧候选组装（信任合取，缺一不产）：
 * · 结论 ∈ {有条件通过, 不通过}（负面裁决两分支都覆盖）；
 * · 该行 severity ∈ {BLOCKER, MAJOR} 且状态未关闭；
 * · verifier 逐条验证块存在且该条 verdict=confirmed（抽样全局 PASS 不算数）；
 * · 无 report-validity BLOCKER；人工授权不得抑制可信缺陷候选；
 * · 归属可推导（路径域一致；review 无机器 check id 归属，走兜底）。
 */
export function collectReviewRepairCandidates(input: ReviewCandidateInput): RepairCandidate[] {
  const { verdict } = extractReviewVerdict(input.reportText);
  if (verdict !== '有条件通过' && verdict !== '不通过') return [];
  const verification = parseIssueVerificationBlock(input.reportValidityBlocked ? '' : input.verifierReportText ?? '');
  const entries = verification.entries.map(entry => ({ ...entry, issue: reviewIssueId(entry.issue) }));
  const independentlyReviewed = input.phaseIssues?.reportText === input.reportText
    ? input.phaseIssues.independentReviewRows ?? [] : [];
  if (!verification.ok && !independentlyReviewed.length) return [];
  const out: RepairCandidate[] = [];
  for (const row of openReviewIssues(input.reportText, input.reviewFidelity)) {
    const verified = uniqueIssueVerification(entries, row.id);
    const current = verified && !reviewIssueDiagnosis(row, entries, { ...input,
      signedIssueIds: input.phaseIssues?.reportText === input.reportText ? input.phaseIssues.signedIssueIds : undefined }) ? verified : undefined;
    if (current ? current.verdict !== 'confirmed' : !independentlyReviewed.includes(row.id)) continue;
    for (const { category, files } of issueResponsibilityGroups(row, input.responsibility, current?.repair_owner)) out.push({
      id: row.id,
      category,
      files,
      summary: row.summary,
      item_fingerprint: itemFingerprintOf(row.id, files, row.summary),
      source_phase: 'review',
    });
  }
  return out;
}

/** The independently verified issue can state a cause owner; test permission still needs the real comparison. */
function issueResponsibilityGroups(row: ReviewIssueRow, context: RepairResponsibilityContext = {}, verifiedOwner?: string): Array<{ category: RepairOwnerCategory; files: string[] }> {
  const groups = new Map<RepairOwnerCategory, string[]>();
  let authority: RepairResponsibilityContext;
  try { authority = repairResponsibilityContext({ frameworkRoot: path.resolve(__dirname, '../../..'), ...context }); }
  catch { return []; }
  for (const file of row.files) {
    const factsFile = authority.projectRoot && authority.feature
      ? (require('./context-facts') as typeof import('./context-facts')).resolveFactsAbsPath(authority.projectRoot, authority.feature) : undefined;
    const factsOwner = factsFile && path.resolve(authority.projectRoot!, file) === path.resolve(factsFile)
      ? factsRepairResponsibility(authority)?.owner ?? undefined : undefined;
    const result = resolveRepairResponsibility({ ...authority, target: { files: [file], owner: verifiedOwner, ...(factsOwner ? { factsOwner } : {}) } });
    if (!verifiedRepairOwnerMatches(result, verifiedOwner)) continue;
    if (!result.category) continue;
    const files = groups.get(result.category) ?? []; files.push(file); groups.set(result.category, files);
  }
  return [...groups].map(([category, files]) => ({ category, files: normalizeFiles(files) }));
}

/** Review keeps its verdict contract; coding/UT proposals use the same row-level verification. */
export function verifiedPhaseRepairIssues(input: {
  phaseIssues?: PhaseRepairIssues | null;
  verifierReportText: string | null;
  declinedFingerprints?: ReadonlySet<string>;
  declinedIssues?: ReviewCandidateInput['declinedIssues'];
  verifierSubjectCurrent?: boolean;
}): ReviewIssueRow[] {
  const verification = parseIssueVerificationBlock(input.verifierReportText ?? '');
  if (!input.verifierReportText && input.phaseIssues?.phase === 'review' && input.phaseIssues.independentReviewRows?.length) {
    return input.phaseIssues.rows.filter(row => input.phaseIssues!.independentReviewRows!.includes(row.id));
  }
  if (!verification.ok) return [];
  return (input.phaseIssues?.rows ?? []).filter(row => !input.phaseIssues?.diagnostics?.some(message => message.startsWith(`${row.id}：`))
    && !reviewIssueDiagnosis(row, verification.entries, { ...input, sourcePhase: input.phaseIssues?.phase, signedIssueIds: input.phaseIssues?.signedIssueIds })
    && verification.entries.find(entry => entry.issue === row.id)?.verdict === 'confirmed');
}

/** Projection of the same verified rows into the existing external/design-authority finding contract. */
export function verifiedPhaseDesignFindings(input: Parameters<typeof verifiedPhaseRepairIssues>[0] & {
  responsibility?: Pick<RepairResponsibilityContext, 'projectRoot' | 'feature'>;
}): import('./blueprint-skill-projection').DesignAuthorityFinding[] {
  return verifiedPhaseRepairIssues(input).flatMap(row => {
    const artifacts = row.files.filter(isDesignAuthorityRepairFile);
    if (!artifacts.length) return [];
    const { projectRoot, feature } = input.responsibility ?? {};
    const nativeReview = input.phaseIssues?.phase === 'review' && !input.verifierReportText;
    const codeFiles = nativeReview ? issueResponsibilityGroups(row, input.responsibility)
      .filter(group => group.category === 'coding').flatMap(group => group.files) : [];
    const projections = row.files.filter(file => !artifacts.includes(file) && !codeFiles.includes(file));
    if (projections.some(file => {
      if (!projectRoot || !feature || !['acceptance.yaml', 'contracts.yaml', 'use-cases.yaml'].includes(path.basename(file))) return true;
      const { resolveFeatureArtifact } = require('../../config') as typeof import('../../config');
      const target = resolveFeatureArtifact(projectRoot, feature, path.basename(file));
      try { return path.resolve(projectRoot, file) !== path.resolve(target.actualPath)
        || !String(YAML.parse(fs.readFileSync(target.actualPath, 'utf8'))?.source ?? '').startsWith('derive.blueprint-'); }
      catch { return true; }
    })) return [];
    const verifiedOwner = parseIssueVerificationBlock(input.verifierReportText ?? '').entries.find(entry => entry.issue === row.id)?.repair_owner;
    if (['spec', 'plan'].includes(input.phaseIssues!.phase) && verifiedOwner !== 'external') return [];
    const responsibility = resolveRepairResponsibility({ target: { files: artifacts, owner: verifiedOwner, designAuthority: true } });
    if (responsibility.action !== 'design') return [];
    return [{ check: `${input.phaseIssues!.phase}:${row.id}`, codes: ['change_unit_blueprint_reconciliation_required'], class: 'B2' as const,
      artifacts, basis: `${input.phaseIssues?.reportPath} → ${row.id}（${REPAIR_DECLINE_GATE_PREFIX}${itemFingerprintOf(row.id, row.files, row.summary)}）：${row.summary}；${row.evidence ?? ''}`,
      needs: ['设计 owner 对照当前提案与所引事实修订权威产物，或给出有依据的拒修理由。'] }];
  });
}

/** Verified findings are summary facts, never invented script execution results. */
export function projectDesignFindingsIntoSummary(summary: import('./types').HarnessRunSummary,
  findings: readonly import('./blueprint-skill-projection').DesignAuthorityFinding[]): void {
  if (!findings.length) return;
  for (const finding of findings) {
    if (summary.blockers.some(blocker => blocker.id === finding.check)) continue;
    summary.blockers.push({ id: finding.check, status: 'FAIL', severity: 'BLOCKER', repair_owner: 'external',
      details_excerpt: finding.basis, affected_files: finding.artifacts,
      suggestion: finding.needs.join('；'), source: 'issue-verification' });
  }
  summary.blocker_count = summary.blockers.length;
  summary.verdict = 'FAIL'; summary.closure_status = 'open'; summary.release_readiness = 'BLOCKED';
  summary.completion_status = 'INCOMPLETE'; summary.next_action = 'fix_blockers_then_rerun';
  if (summary.quality_axes) summary.quality_axes.functional = { ...summary.quality_axes.functional, applicable: true, verdict: 'FAIL',
    blocking_class: 'needs_fix', source_checks: [...new Set([...summary.quality_axes.functional.source_checks, ...findings.map(finding => finding.check)])],
    resolution: { class: 'needs_fix', owner: 'external', retry_phase: String(summary.phase) } };
}

/** Diagnose/probe reads the same current proposal, verifier subject and refusal context as the writer. */
export function readVerifiedPhaseDesignFindings(projectRoot: string, frameworkRoot: string, feature: string, phase: string, runId?: string): import('./blueprint-skill-projection').DesignAuthorityFinding[] {
  const { featurePhaseReportsDir } = require('../../config') as typeof import('../../config');
  const { loadVerifierReportTextOrNull } = require('./verifier-evidence') as typeof import('./verifier-evidence');
  try {
    const summary = JSON.parse(fs.readFileSync(path.join(featurePhaseReportsDir(projectRoot, feature, phase, frameworkRoot), 'summary.json'), 'utf8'));
    if (summary.report_validity === 'FAIL' && phase !== 'review') return [];
    const phaseIssues = phaseIssuesForVerifierSubject(projectRoot, feature, phase, summary.verifier_subject_id ?? null, frameworkRoot, undefined, runId ?? summary.run_id);
    return verifiedPhaseDesignFindings({ phaseIssues, responsibility: { projectRoot, feature },
      verifierReportText: summary.report_validity === 'FAIL' ? null : loadVerifierReportTextOrNull(projectRoot, feature, phase, { frameworkRoot }),
      ...reviewRepairVerificationContext(projectRoot, feature, runId ?? summary.run_id, Boolean(summary.verifier_request)) });
  } catch { return []; }
}

// ---------------------------------------------------------------------------
// 机器 check id 直接归属的生产点（codex 优先级①——路径域不参与）
// ---------------------------------------------------------------------------

/** check id → 责任类别的机器归属注册表（锁定例；ui_scope_violation 即使
 *  affected_files 是产品源码也归 plan——scope 越界是 plan 冻结面的裁决问题）。 */
export const CHECK_ID_OWNER_REGISTRY: Readonly<Record<string, RepairOwnerCategory>> = Object.freeze({
  scope_consistency_with_spec: 'spec',
  device_ac_delegation: 'spec',
  ui_scope_violation: 'plan',
});

export interface CheckOwnedCandidateInput {
  checkId: keyof typeof CHECK_ID_OWNER_REGISTRY | string;
  sourcePhase: string;
  /** 该 check FAIL 的人类可读明细（进 summary 与指纹） */
  detail: string;
  affectedFiles?: readonly string[];
}

/**
 * plan f7045213 §7：check id 的有效责任方——去向表登记的结果依据类读去向表，没登记的读既有注册表。
 * 'current_phase' = 当前阶段修复与重试，不产生回退候选。
 */
export function effectiveRepairOwner(checkId: string): RepairOwnerCategory | 'current_phase' | null {
  const owner = resultBasisOwner(checkId);
  if (owner) return owner;
  return CHECK_ID_OWNER_REGISTRY[checkId] ?? null;
}

/** 机器 check id 归属的候选（check FAIL 时由所在阶段的组装层调用；
 *  信任条件=该 check 自身的判定，不再叠加 verifier）。未注册 id 或当前阶段责任 → null。 */
export function checkOwnedCandidate(input: CheckOwnedCandidateInput): RepairCandidate | null {
  const category = effectiveRepairOwner(input.checkId);
  if (!category || category === 'current_phase' || category === input.sourcePhase) return null;
  const files = normalizeFiles(input.affectedFiles ?? []);
  const summary = normalizeSummary(input.detail);
  return {
    id: input.checkId,
    category,
    files,
    summary,
    item_fingerprint: itemFingerprintOf(input.checkId, files, summary),
    source_phase: input.sourcePhase,
  };
}

// ---------------------------------------------------------------------------
// verifier 报告 check 状态解析（D3 · plan 3a7f9c12）
// ---------------------------------------------------------------------------
// F02 实锤：`verify-*.md` §7.1 要求的**正式输出**是一张汇总表（每个检查项一行，PASS 也列），
// §7.2 的 YAML 明细**只列 status ≠ PASS 的项**。旧解析器只认 YAML 的 `- id: / status:`，
// 于是「PASS」这一半永远读不到——`end_to_end_driving` / `business_assertion_value` 的
// PASS 合取恒不成立，UT 的 coding 候选在规范报告下恒为零；只有写了非规范 PASS YAML 的报告
// 才碰巧能产出候选。两种形态给出**不同结论**，正是本 plan 要收口的等值缺口。
//
// 收口：先读正式汇总表（复用 markdown-parser.extractTables，不另写表格解析器），再叠加旧
// YAML 形态；两处口径合并去重。只认 PASS/FAIL/WARN；同条一致重复去重；**冲突或坏状态一律
// 不采信（null）**——不选择有利的那个 PASS。null 走各消费者既有的「未确认」通道。
// ---------------------------------------------------------------------------

type VerifierCheckStatus = 'PASS' | 'FAIL' | 'WARN';

/**
 * 单元格/字面量归一：只剥**允许的装饰**（反引号、加粗/斜体、删除线、首尾空白）后
 * **精确**匹配单一状态；其余（SKIP、`PASS / FAIL`、`NOT PASS`、`<PASS>`、空）= 坏状态。
 *
 * 旧实现用 `/\b(PASS|FAIL|WARN)\b/` 取**第一个**状态词，于是冲突态（`PASS / FAIL`）、
 * 否定态（`NOT PASS`）与占位符（`<PASS>`）全部被采信成 PASS，并据此产出 coding 候选
 * ——正是 D3 明令禁止的"选择有利的那个 PASS"（codex 一轮 medium）。
 */
function normalizeVerifierStatusCell(raw: string | undefined): VerifierCheckStatus | null {
  const token = (raw ?? '').replace(/[`*_~]/g, '').trim().toUpperCase();
  return token === 'PASS' || token === 'FAIL' || token === 'WARN' ? token : null;
}

/**
 * 表格 id 单元格归一（模型常写成 `` `end_to_end_driving` `` 或 **加粗**）。
 * **不剥下划线**——它是 check id 的一部分（`end_to_end_driving`），当成强调符号剥掉
 * 会让所有 id 永远匹配不上。
 */
function normalizeVerifierIdCell(raw: string | undefined): string {
  return (raw ?? '').replace(/[`*~\s]/g, '');
}

export interface VerifierSummaryRow {
  id: string;
  status: VerifierCheckStatus | 'SKIP';
  severity: 'BLOCKER' | 'MAJOR' | 'MINOR' | 'INFO';
  evidence: string;
  line: number;
}

/** A readable four-column summary can have missing rows, but ownership of each row must be unique. */
export function readVerifierSummaryRows(text: string): VerifierSummaryRow[] | null {
  const tables = extractTables(text).filter(({ headers }) => {
    const [id, status, severity, evidence] = headers.map(cell => cell.trim().toLowerCase());
    return headers.length === 4 && id === 'id' && status === 'status' && severity === 'severity'
      && /^(?:证据|evidence)(?:$|\s|[（(])/.test(evidence);
  });
  if (tables.length !== 1) return null;

  const table = tables[0];
  const rows: VerifierSummaryRow[] = [];
  const seen = new Set<string>();
  for (const [index, cells] of table.rows.entries()) {
    if (cells.length !== 4) return null;
    const [idCell, statusCell, severityCell, evidence] = cells;
    const id = normalizeVerifierIdCell(idCell);
    const status = normalizeVerifierStatusCell(statusCell) ??
      (statusCell.replace(/[`*_~]/g, '').trim().toUpperCase() === 'SKIP' ? 'SKIP' : null);
    const severity = severityCell.replace(/[`*_~]/g, '').trim().toUpperCase();
    if (!/^[A-Za-z][A-Za-z0-9_.-]*$/.test(id) || seen.has(id) || !status
      || (severity !== 'BLOCKER' && severity !== 'MAJOR' && severity !== 'MINOR' && severity !== 'INFO')) return null;
    seen.add(id);
    rows.push({ id, status, severity, evidence, line: table.lineNumber + index + 2 });
  }
  return rows;
}

export function parseVerifierCheckStatus(
  text: string,
  checkId: string,
): VerifierCheckStatus | null {
  if (!text || !text.trim()) return null;
  const seen = new Set<VerifierCheckStatus>();
  let malformed = false;

  // ① 正式汇总表：**精确**列头 id + status（`| id | status | severity | 证据 |`）。
  //    列头不精确的表一概不看——prompt 里「本轮检查项与严重等级」表只有 id/severity，
  //    宽松匹配会把它当结论表读，凭空造出并不存在的状态。
  for (const table of extractTables(text)) {
    const iId = table.headers.findIndex(h => h.trim().toLowerCase() === 'id');
    const iStatus = table.headers.findIndex(h => h.trim().toLowerCase() === 'status');
    if (iId < 0 || iStatus < 0) continue;
    for (const row of table.rows) {
      if (normalizeVerifierIdCell(row[iId]) !== checkId) continue;
      const status = normalizeVerifierStatusCell(row[iStatus]);
      if (status) seen.add(status);
      else malformed = true; // SKIP / 空 / `<status>` 占位 / 乱写 → 不采信
    }
  }

  // ② 旧 YAML 形态（`- id: <check>` 后 3 行内的 `status:`）——继续兼容，不再首个即返回。
  //    值取**整行剩余部分**（归一函数自己 trim）而非首个非空白词：`(\S+)` 会先把
  //    `status: PASS / FAIL` 截成 `PASS` 再归一，整格精确匹配就白做了（codex 二轮 medium）。
  //    prompt 模板里的 `status: FAIL | WARN | SKIP` 占位行同理，照抄不改一律不采信。
  const lines = text.split(/\r?\n/);
  const idLine = new RegExp(`^\\s*-\\s*id:\\s*${checkId}\\s*$`);
  for (let i = 0; i < lines.length; i++) {
    if (!idLine.test(lines[i])) continue;
    let status: VerifierCheckStatus | null = null;
    for (let j = i + 1; j < Math.min(i + 4, lines.length); j++) {
      const m = /^\s*status:\s*(.*)$/.exec(lines[j]);
      if (m) {
        status = normalizeVerifierStatusCell(m[1]);
        break;
      }
      if (/^\s*-\s*id:/.test(lines[j])) break;
    }
    if (status) seen.add(status);
    else malformed = true;
  }

  if (malformed || seen.size !== 1) return null;
  return [...seen][0];
}

/**
 * D3/D4（plan 3a7f9c12）：诊断轮的**必需检查项**能不能从当前 subject 的正文里读出来。
 *
 * loader 的终态校验只证明报告有一个自洽的结论块（PASS/0 或 FAIL/B），**不**证明这些
 * 项可采信。表格/YAML 缺项或冲突时，正确的出路是「按 verifier 的原始回复重写报告」——
 * 而不是把调用方指回"先修原始 blocker"（重复 harness 只会复用同一份坏正文，零候选）。
 *
 * 返回读不出来的必需项 id；空数组 = 正文可采信。两个分支都复用本文件已有解析器，
 * 不另写第二套判据：
 *  · ut：`end_to_end_driving` / `business_assertion_value`（候选合取的两项，D3 表 UT 行）；
 *  · review：`issue-verification` 逐条验证块（负面裁决必然有待核问题，块缺席=格式缺口）。
 */
export function findUnreadableDiagnosisChecks(
  phase: string,
  verifierReportText: string | null,
  review?: ReviewDiagnosisContext,
): string[] {
  if (!verifierReportText || !verifierReportText.trim()) return [];
  if (phase === 'spec' || phase === 'plan') {
    const incomplete = verifierSemanticChecks(verifierReportText, phase).flatMap(finding => finding.status === 'FAIL'
      && ['MAJOR', 'BLOCKER'].includes(String(finding.severity)) && !Array.isArray(finding.acceptance_ids)
      ? [`${finding.id}：原独立 verifier 补核 acceptance_ids/affected_files；仅建议显式写 acceptance_ids: []`] : []);
    if (incomplete.length || review?.diagnostics?.length) return [...new Set([...incomplete, ...(review?.diagnostics ?? [])])];
    if (!review?.rows?.length) return [];
    const verification = parseIssueVerificationBlock(verifierReportText);
    if (!verification.ok) return [ISSUE_VERIFICATION_FENCE];
    return review.rows.flatMap(row => { const reason = reviewIssueDiagnosis(row, verification.entries, { ...review, sourcePhase: phase }); return reason ? [reason] : []; });
  }
  if ((phase === 'coding' || phase === 'ut') && review?.rows?.length) {
    const verification = parseIssueVerificationBlock(verifierReportText);
    if (!verification.ok) return [ISSUE_VERIFICATION_FENCE];
    return [...(review.diagnostics ?? []).filter(message => review.rows!.some(row => message.startsWith(`${row.id}：`))),
      ...review.rows.flatMap(row => { const reason = reviewIssueDiagnosis(row, verification.entries, { ...review, sourcePhase: phase }); return reason ? [reason] : []; })];
  }
  if (phase === 'ut') {
    return ['end_to_end_driving', 'business_assertion_value'].filter(
      id => parseVerifierCheckStatus(verifierReportText, id) === null,
    );
  }
  if (phase === 'review') {
    if (review && openReviewIssues(review.reportText).length === 0) return [];
    const verification = parseIssueVerificationBlock(verifierReportText);
    if (!verification.ok) return [ISSUE_VERIFICATION_FENCE];
    return review ? openReviewIssues(review.reportText)
      .flatMap(row => { const reason = reviewIssueDiagnosis(row, verification.entries, review); return reason ? [reason] : []; }) : [];
  }
  return [];
}

// ---------------------------------------------------------------------------
// 阶段级组装（harness-runner summary 落盘前调用——共享输入层，非 goal-runner 私有）
// ---------------------------------------------------------------------------

export interface PhaseCandidateInput {
  responsibility?: RepairResponsibilityContext;
  reviewFidelity?: ReviewFidelity | null;
  phase: string;
  /** review-report.md 全文（review 阶段；其余 null） */
  reviewReportText: string | null;
  phaseIssues?: PhaseRepairIssues | null;
  /** reports/verifier.report.md 全文（agent 自跑轮可能尚无——零 candidate，gate 轮出现） */
  verifierReportText: string | null;
  /** summary.report_validity（harness 派生）——非 PASS 时**报告自由文本**派生候选抑制
   * （c7e4a2d9：机器 check / verifier 合取候选不受此闸，负面结论不得抹掉机器修复事实） */
  reportValidity: 'PASS' | 'FAIL' | 'UNVERIFIED';
  /** @deprecated legacy receipt flag, ignored. */
  conditionalReceiptValid?: boolean;
  /** §4.5：见 ReviewCandidateInput 同名字段 */
  declinedFingerprints?: ReadonlySet<string>;
  declinedIssues?: ReadonlyArray<DeclinedRepairIssue>;
  verifierSubjectCurrent?: boolean;
  /** 本轮 checks（机器 check id 归属的生产点消费） */
  checks: ReadonlyArray<{
    id: string;
    status: string;
    severity?: string;
    details?: string;
    classification?: string;
    failure_kind?: string;
    failure_code?: string;
    repair_owner?: 'coding' | 'spec' | 'plan' | 'ut' | 'testing' | 'capability' | 'external';
    coding_candidate?: boolean;
    affected_files?: readonly string[];
    structured?: unknown;
  }>;
}

/**
 * 按阶段组装 repair_candidates。生产点（plan b6e4c9f2 t1 + c7e4a2d9）：
 * · review：问题表 × verifier 逐条 confirmed × 路径域归属（信任合取见 collectReview…）；
 * · plan：scope_consistency_with_spec FAIL → spec（机器归属）；
 * · ut：verifier device_ac_delegation FAIL → spec（机器归属）；
 *   （ut→coding 的 assertion 合取与 testing 缺陷并入在 t4 端到端接线时接入）
 * · testing：已执行 native StepResult assertion + assertion_mismatch 机器合取 → coding
 *  （不注册整个 check，只消费 gate 已写出的 failure pair；report_validity 不抑制机器事实）；
 * · coding：ui_diff_within_declared_files 的 ui_scope_violation 分类 → plan（机器归属）。
 * report_validity 只约束**依赖报告自由文本**的 review 候选（c7e4a2d9 §2.3）：机器 check /
 * verifier 合取候选不得因产品负面结论而被整体清空——负面结论恰恰是回修候选最需要存活的时刻。
 */
export function collectPhaseRepairCandidates(input: PhaseCandidateInput): RepairCandidate[] {
  const out: RepairCandidate[] = [];
  for (const check of input.checks.filter(check => check.status === 'FAIL' && check.repair_owner && check.repair_owner !== input.phase
    && ['context_exploration_facts_source_stale', 'context_exploration_facts_baseline_stale', 'context_exploration_facts_established_by_invalid'].includes(check.id))) {
    const result = resolveRepairResponsibility({ ...input.responsibility, target: { factsOwner: check.repair_owner, files: check.affected_files } });
    if (!result.category || out.some(candidate => candidate.id === check.id && candidate.category === result.category)) continue;
    const files = normalizeFiles(check.affected_files ?? []), summary = normalizeSummary(check.details ?? check.id);
    out.push({ id: check.id, category: result.category, files, summary, item_fingerprint: itemFingerprintOf(check.id, files, summary), source_phase: input.phase });
  }
  if (['spec', 'plan', 'coding', 'ut'].includes(input.phase) && input.reportValidity !== 'FAIL') {
    for (const row of verifiedPhaseRepairIssues(input)) {
      const prior = input.declinedIssues?.find(issue => sameDeclinedIssue(issue, row, input.phase));
      const verified = parseIssueVerificationBlock(input.verifierReportText ?? '').entries.find(entry => entry.issue === row.id);
      for (const { category, files } of issueResponsibilityGroups(row, input.responsibility, verified?.repair_owner)) out.push({ id: row.id, category, files, summary: row.summary,
        item_fingerprint: prior?.item_fingerprint ?? itemFingerprintOf(row.id, row.files, row.summary), source_phase: input.phase });
    }
  }
  if (input.phase === 'review' && input.reviewReportText) {
    out.push(...collectReviewRepairCandidates({
      responsibility: input.responsibility,
      reportText: input.reviewReportText,
      phaseIssues: input.phaseIssues,
      reviewFidelity: input.reviewFidelity,
      verifierReportText: input.verifierReportText,
      // c7e4a2d9：review 候选依赖报告内容——report invalid 时继续抑制；机器候选不受此闸
      reportValidityBlocked: input.reportValidity !== 'PASS',
      declinedFingerprints: input.declinedFingerprints,
      declinedIssues: input.declinedIssues,
      verifierSubjectCurrent: input.verifierSubjectCurrent,
    }));
  }
  for (const check of input.checks.filter(check => check.status === 'FAIL' && (check.repair_owner === 'ut' || check.repair_owner === 'testing'))) {
    const files = normalizeFiles(check.affected_files ?? []);
    const summary = normalizeSummary(check.details ?? check.id);
    out.push({ id: check.id, category: 'verification', files, summary,
      item_fingerprint: itemFingerprintOf(check.id, files, summary), source_phase: input.phase });
  }
  if (input.phase === 'plan') {
    const scope = input.checks.find(
      c => c.id === 'scope_consistency_with_spec' && c.status === 'FAIL',
    );
    if (scope) {
      const c = checkOwnedCandidate({
        checkId: 'scope_consistency_with_spec',
        sourcePhase: 'plan',
        detail: scope.details ?? 'spec Scope 声明缺陷',
        affectedFiles: scope.affected_files,
      });
      if (c) out.push(c);
    }
  }
  if (input.phase === 'coding' || input.phase === 'review') {
    for (const check of input.checks.filter(c => c.status === 'FAIL' && (c.repair_owner === 'plan' || c.repair_owner === 'spec'))) {
      const files = normalizeFiles(check.affected_files ?? []);
      const summary = normalizeSummary(check.details ?? check.id);
      out.push({ id: check.id, category: check.repair_owner as 'plan' | 'spec', files, summary,
        item_fingerprint: itemFingerprintOf(check.id, files, summary), source_phase: input.phase });
    }
  }
  if (input.phase === 'ut') {
    for (const check of input.checks.filter(c => c.id === 'ut_unsupported_targets_handled' && c.status === 'FAIL')) {
      const repairs = (check.structured as { repair_candidates?: unknown } | undefined)?.repair_candidates;
      if (!Array.isArray(repairs)) continue;
      for (const repair of repairs) {
        if (!repair || !['coding', 'spec'].includes(repair.category) || typeof repair.id !== 'string'
          || typeof repair.summary !== 'string' || !Array.isArray(repair.files) || !repair.files.every((file: unknown) => typeof file === 'string')) continue;
        const files = normalizeFiles(repair.files);
        const summary = normalizeSummary(repair.summary);
        if (files.length && summary) out.push({ id: repair.id, category: repair.category, files, summary,
          item_fingerprint: itemFingerprintOf(repair.id, files, summary), source_phase: 'ut' });
      }
    }
    for (const check of input.checks.filter(c => c.status === 'FAIL' && c.repair_owner === 'plan')) {
      const files = normalizeFiles(check.affected_files ?? []);
      const summary = normalizeSummary(check.details ?? check.id);
      out.push({ id: check.id, category: 'plan', files, summary,
        item_fingerprint: itemFingerprintOf(check.id, files, summary), source_phase: 'ut' });
    }
  }
  if (input.phase === 'ut' && input.verifierReportText) {
    if (parseVerifierCheckStatus(input.verifierReportText, 'device_ac_delegation') === 'FAIL') {
      const c = checkOwnedCandidate({
        checkId: 'device_ac_delegation',
        sourcePhase: 'ut',
        detail: 'UT verifier 判定 AC 属设备域、应回 spec 建模（device_ac_delegation FAIL）',
      });
      if (c) out.push(c);
    }
    // UT product assertion → coding（信任合取，缺一不产；不造 LLM 根因分类器——
    // 全部条件来自既有 verifier/门禁产物）：
    //   ① ut_hvigor_test FAIL 且归因 code_regression（真实断言失败，非 toolchain/
    //      build_config_invalid/device_blocked 等环境类）；
    //   ② UT 结构门禁通过（除 ut_hvigor_test 外无 BLOCKER FAIL——结构坏时先修 UT 自身）；
    //   ③ verifier 确认测试语义有效（end_to_end_driving 与 business_assertion_value
    //      均 PASS——测试真在驱动业务且断言有价值，否则失败可能是 UT 写错）。
    const utTest = input.checks.find(c => c.id === 'ut_hvigor_test');
    const utStructureClean = !input.checks.some(
      c => isBlockingCheck(c) && c.id !== 'ut_hvigor_test',
    );
    const semanticsValid =
      parseVerifierCheckStatus(input.verifierReportText, 'end_to_end_driving') === 'PASS' &&
      parseVerifierCheckStatus(input.verifierReportText, 'business_assertion_value') === 'PASS';
    if (
      utTest?.status === 'FAIL' &&
      utTest.classification === 'code_regression' &&
      utStructureClean &&
      semanticsValid
    ) {
      const files = input.responsibility ? repairOwnerSourceTargets('coding', utTest.affected_files ?? [], input.responsibility) : normalizeFiles(utTest.affected_files ?? []);
      const summary = normalizeSummary(
        utTest.details ?? 'UT 真实断言失败且测试语义已验真——产品源码缺陷',
      );
      out.push({
        id: 'ut_product_assertion_failure',
        category: 'coding',
        files,
        summary,
        item_fingerprint: itemFingerprintOf('ut_product_assertion_failure', files, summary),
        source_phase: 'ut',
      });
    }
  }
  if (input.phase === 'testing') {
    // Only a real P0 definition gap goes upstream; ordinary visual evidence bookkeeping stays local.
    for (const check of input.checks.filter(c => c.status === 'FAIL' && c.repair_owner === 'spec'
      && ['p0_coverage_integrity', 'p0_semantic_coverage_integrity'].includes(c.id))) {
      const files = normalizeFiles(check.affected_files ?? []);
      const summary = normalizeSummary(check.details ?? check.id);
      if (!out.some(c => c.category === 'spec' && c.summary === summary)) out.push({
        id: check.id, category: 'spec', files, summary,
        item_fingerprint: itemFingerprintOf(check.id, files, summary), source_phase: 'testing',
      });
    }
    // T3：coding candidate 只允许由已执行 StepResult 的冻结 pair 产生。
    // explicit skip/unexecuted 没有 failure_kind/code，不能通过 check id 或 status 猜测 coding。
    //
    // plan e7a2c4f1 §3.5（G26）：**第二档（账本/形状）失败不产生回退交接。**
    // 原先还有一条 `repair_owner === 'spec' | 'plan'` 分支。testing 期真正能落这两个值的
    // 只有一个生产点——`testing_channel_evidence_obligation` 把视觉 gate 的
    // `evidence_block_owner` 提上来（commit 8868988d）；Step Outcome v1 的路由只会给出
    // `coding`（`hylyre-failure-routing-v1.ts` 的 `repairCategory`）或 capability/external/testing。
    // 也就是说这条分支的唯一实际含义是"本轮视觉证据不可消费、责任在 spec"——账本/形状缺口，
    // 它没有上游产物需要作废，要的是对齐或披露。
    // **删掉的只是"生成回退交接候选"这一件事**：责任方与责任文件仍由该 check 的
    // `repair_owner` / `affected_files` → summary blocker → `classifyFailureKind`
    // （`spec_capture_gap`）如实披露，一个字未少。
    // 落在生产点而不是 runner 的回退调用点，是因为 assess 读的是**盘上 summary** 的
    // `repair_candidates`，在 runner 内存里过滤挡不住它的责任阶段推荐（实测：过滤后仍
    // `backtrack_to_phase → spec`）。`resolveInvalidatablePhases` 未动。
    for (const failure of input.checks.filter(
      c => c.status === 'FAIL' && (
        (c.failure_kind === 'assertion' &&
          c.failure_code === 'assertion_mismatch' &&
          c.coding_candidate === true) ||
        (c.coding_candidate === true && c.repair_owner === 'coding')
      ),
    )) {
      const files = normalizeFiles(failure.affected_files ?? []);
      const summary = normalizeSummary(
        failure.details ?? '已执行 StepResult assertion_mismatch——默认回 coding/product 修复',
      );
      const ref = (failure.structured as { repair_evidence?: unknown } | null)?.repair_evidence;
      out.push({
        id: failure.id,
        category: 'coding',
        files,
        summary,
        item_fingerprint: itemFingerprintOf(failure.id, files, summary),
        source_phase: 'testing',
        ...(ref && validateRepairEvidenceRef(ref).length === 0 ? { evidence_refs: [ref as RepairEvidenceRef] } : {}),
      });
    }
  }
  if (input.phase === 'coding') {
    const scopeViolation = input.checks.find(
      c => c.id === 'ui_diff_within_declared_files' && c.classification === 'ui_scope_violation',
    );
    if (scopeViolation) {
      const c = checkOwnedCandidate({
        checkId: 'ui_scope_violation',
        sourcePhase: 'coding',
        detail: scopeViolation.details ?? 'coding 改动超出 plan 冻结的 UI scope 白名单',
        affectedFiles: scopeViolation.affected_files,
      });
      if (c) out.push(c);
    }
  }
  // plan f7045213 §7：去向表登记的结果依据类失败——责任在上游（spec/plan/coding）的产生回退候选，由既有 assess
  // 推荐路由；责任在当前阶段的走既有的当前阶段修复与重试（checkOwnedCandidate 对 current_phase 返回 null）。
  for (const check of input.checks) {
    if (check.status !== 'FAIL' || !resultBasisOwner(check.id) || out.some(c => c.id === check.id)) continue;
    const c = checkOwnedCandidate({ checkId: check.id, sourcePhase: input.phase, detail: check.details ?? check.id, affectedFiles: check.affected_files });
    if (c) out.push(c);
  }
  if (input.responsibility) for (const candidate of out) {
    const cause = input.checks.find(check => check.id === candidate.id || check.failure_kind === candidate.id)?.repair_owner
      ?? effectiveRepairOwner(candidate.id);
    if ((cause === 'spec' || cause === 'plan') && candidate.category === cause) {
      const targets = repairOwnerArtifactTargets(cause, input.responsibility);
      const projectRoot = input.responsibility.projectRoot;
      const declared = !!projectRoot && candidate.files.length > 0 && candidate.files.every(file => targets.some(target =>
        path.resolve(projectRoot, target) === path.resolve(projectRoot, file)));
      const diagnosis = !declared && candidate.files.length > 0 && candidate.files.every(file => {
        const actual = resolveRepairResponsibility({ ...input.responsibility, target: { files: [file] } });
        return actual.action === 'current' && actual.owner === input.phase && actual.owner !== cause;
      });
      if (targets.length && (!candidate.files.length || diagnosis)) candidate.files = targets;
    }
  }
  return out;
}

// ---------------------------------------------------------------------------
// 生产接线（harness-runner summary writer 与测试**共用同一实现**——codex 二轮
// 冻结项③：禁止用源码正则或手工拼对象冒充生产接线验证）
// ---------------------------------------------------------------------------

/** CheckResult 的最小形状（types.ts CheckResult 的结构子集，避免循环依赖） */
export interface RepairCandidateCheckInput {
  id: string;
  status: string;
  severity?: string;
  details?: string;
  /** 机器归因（check 侧真实字段；ui-scope-gate 等只写它，details 未必含归因文本） */
  failure_kind?: string;
  failure_code?: string;
  repair_owner?: 'coding' | 'spec' | 'plan' | 'ut' | 'testing' | 'capability' | 'external';
  coding_candidate?: boolean;
  affected_files?: string[];
  structured?: unknown;
}

export interface SummaryRepairCandidatesInput {
  responsibility?: RepairResponsibilityContext;
  reviewFidelity?: ReviewFidelity | null;
  phase: string;
  checks: readonly RepairCandidateCheckInput[];
  reportValidity: 'PASS' | 'FAIL' | 'UNVERIFIED';
  reviewReportText: string | null;
  phaseIssues?: PhaseRepairIssues | null;
  verifierReportText: string | null;
  /** @deprecated legacy receipt flag, ignored. */
  conditionalReceiptValid?: boolean;
  /** details 文本兜底归因解析器（harness-runner 既有实现注入，测试同款） */
  parseClassificationFromDetails?: (details: string) => string | undefined;
  /** §4.5：见 ReviewCandidateInput 同名字段 */
  declinedFingerprints?: ReadonlySet<string>;
  declinedIssues?: ReadonlyArray<DeclinedRepairIssue>;
  verifierSubjectCurrent?: boolean;
}

/**
 * summary writer 侧的候选组装**唯一实现**：checks 的机器归因（failure_kind 优先、
 * details 文本兜底）→ 组装 → 候选。harness-runner 调它，测试也调它——
 * 生产接线因此可被行为测试真正覆盖（而非源码正则）。
 */
export function buildSummaryRepairCandidates(
  input: SummaryRepairCandidatesInput,
): RepairCandidate[] {
  return collectPhaseRepairCandidates({
    responsibility: input.responsibility ? repairResponsibilityContext(input.responsibility) : undefined,
    phase: input.phase,
    reviewReportText: input.reviewReportText,
    phaseIssues: input.phaseIssues,
    reviewFidelity: input.reviewFidelity,
    verifierReportText: input.verifierReportText,
    reportValidity: input.reportValidity,
    declinedFingerprints: input.declinedFingerprints,
    declinedIssues: input.declinedIssues,
    verifierSubjectCurrent: input.verifierSubjectCurrent,
    checks: input.checks.map((c) => ({
      id: c.id,
      status: c.status,
      severity: c.severity,
      details: c.details,
      // codex 冻结项⑤：check 侧真实机器归因优先，details 文本仅兜底
      classification: c.failure_kind
        ?? (c.details ? input.parseClassificationFromDetails?.(c.details) : undefined),
      failure_kind: c.failure_kind,
      failure_code: c.failure_code,
      repair_owner: c.repair_owner,
      coding_candidate: c.coding_candidate,
      affected_files: c.affected_files,
      structured: c.structured,
    })),
  });
}

/** runtime 的有界候选事件投影，证据与原身份同时保留。 */
export function serializeBacktrackRepairCandidate(candidate: RepairCandidate): RepairCandidate {
  return {
    id: candidate.id, category: candidate.category, files: candidate.files.slice(0, 10),
    summary: candidate.summary.length > 400 ? `${candidate.summary.slice(0, 400)}…` : candidate.summary,
    item_fingerprint: candidate.item_fingerprint, source_phase: candidate.source_phase,
    ...(candidate.identity_schema ? { identity_schema: candidate.identity_schema } : {}),
    ...(candidate.evidence_refs ? { evidence_refs: candidate.evidence_refs } : {}),
  };
}

/** 最后一条回退覆盖原候选；非 repair 回退自动清空，旧证据不泄漏到后续 prompt。 */
export function restoreBacktrackCandidatesFromEvents(
  events: ReadonlyArray<{ type?: string; candidates?: unknown }>,
): RepairCandidate[] {
  let out: RepairCandidate[] = [];
  for (const e of events) {
    if (e.type !== 'phase_backtrack_requested') continue;
    out = Array.isArray(e.candidates) ? (e.candidates as RepairCandidate[]) : [];
  }
  return out;
}

// ---------------------------------------------------------------------------
// 拒修与反驳状态（plan 33784ed1 §4.3）——四处判定与目标简报的唯一来源
// ---------------------------------------------------------------------------
// 回修轮 = 一条 phase_backtrack_requested 及其窗口（到同 run 下一条同类事件；没有时到该 run 的有效
// run_end——resolveEffectiveRunEnd：没被其后 run_start/resume 取代的最后一条；没有则窗口开放）。
// 拒修动作 = 候选责任阶段账本里的一行：gate_id=repair_candidate:<fp>、decision 以 `declined:` 开头，
// run_id 等于回修轮所在 run 且 ts 落在窗口内；来源核验 = 依据里「」引文全部逐字出现在当前目标文本。
// 只读事件与账本：内存回退待办、完成事件上的清单都不是来源。

export const REPAIR_DECLINE_GATE_PREFIX = 'repair_candidate:';

export interface RepairDeclineRound { run_id: string; ts: string }

export interface RepairDeclineState {
  id: string;
  summary: string;
  files?: string[];
  source_phase?: string;
  /** 有来源核验通过的拒修动作的回修轮数 */
  declined_rounds: number;
  /** 是否已在一次拒修之后再次出现在回修轮里（反驳轮已用） */
  rebuttal_used: boolean;
  /** 最近一次拒修：依据原文、所在 run 与回修轮 */
  basis: { text: string; run_id: string; round: RepairDeclineRound } | null;
  /** 第一次拒修所在回修轮——已尝试记录只豁免这一轮 */
  first_declined_round: RepairDeclineRound | null;
}

/** A refusal is a public argument; only the current independent response may confirm, refute or leave it unknown. */
export function verifiedRepairDeclineResponses(input: {
  verifierReportText: string;
  verifierSubjectCurrent: boolean;
  declines: ReadonlyMap<string, RepairDeclineState>;
}): IssueVerificationEntry[] {
  if (!input.verifierSubjectCurrent) return [];
  const parsed = parseIssueVerificationBlock(input.verifierReportText);
  if (!parsed.ok) return [];
  const out: IssueVerificationEntry[] = [];
  for (const [fingerprint, state] of input.declines) {
    if (!state.basis) continue;
    const matches = parsed.entries.filter(entry => entry.issue === state.id || entry.issue === REPAIR_DECLINE_GATE_PREFIX + fingerprint);
    if (matches.length !== 1) continue;
    const entry = matches[0];
    if (entry.issue === state.id && [...input.declines.values()].filter(other => other.id === state.id).length !== 1) continue;
    if (!entry.invalid_reason && entry.evidence?.includes(state.basis.text)) out.push(entry);
  }
  return out;
}

export interface DeclineLedgerLine { run_id: string; gate_id: string; decision: string; ts: string }

/** 来源核验：返回依据原文；不是拒修或引文不逐字 → null。 */
export function verifiedDeclineBasis(decision: string, requirementText: string, verifyFact?: (basis: string) => boolean): string | null {
  const m = /^\s*declined:\s*([\s\S]*\S)\s*$/.exec(decision);
  if (!m) return null;
  const quotes = [...m[1].matchAll(/「([^」]*)」/g)].map(q => q[1]);
  // eslint-disable-next-line @typescript-eslint/no-require-imports
  const { checkRequirementQuote } = require('./fidelity-shared') as typeof import('./fidelity-shared');
  if (quotes.length) return quotes.every(q => checkRequirementQuote(q, requirementText) === 'ok') ? m[1] : null;
  return verifyFact?.(m[1]) ? m[1] : null;
}

/** 旧候选的 producer 类别投影；实际写权仍由当前单元的共享 resolver 决定。 */
function roundOwnerPhase(category: unknown, files: unknown, context: RepairResponsibilityContext = {}): string | null {
  if (category !== 'spec' && category !== 'plan' && category !== 'coding' && category !== 'verification') return null;
  const { loadWorkflowSpec } = require('../../workflow-loader') as typeof import('../../workflow-loader');
  const workflow = context.workflow ?? loadWorkflowSpec(context.frameworkRoot ?? path.resolve(__dirname, '../../..'), 'obligation-driven');
  const result = resolveRepairResponsibility({ ...context, workflow, target: { category, files: Array.isArray(files) && files.every(file => typeof file === 'string') ? files : undefined } });
  return result.owner;
}

export function resolveRepairDeclineState(input: {
  responsibility?: RepairResponsibilityContext;
  /** 交付周期内的 run（祖先在前与否不限，按回修事件 ts 排序） */
  runs: ReadonlyArray<{ run_id: string; events: ReadonlyArray<{ ts?: string; type?: string; to_phase?: unknown; invalidated_phases?: unknown; candidates?: unknown }> }>;
  /** 方法工作区 → 原账本行；同一单元作者的论据不由工作区名称裁掉。 */
  ledgers: Readonly<Record<string, ReadonlyArray<DeclineLedgerLine>>>;
  requirementText: string;
  verifyFactDecline?: (input: { owner: string; ledgerOwner?: string; fingerprint: string; basis: string; runId: string }) => boolean;
}): Map<string, RepairDeclineState> {
  // eslint-disable-next-line @typescript-eslint/no-require-imports
  const { resolveEffectiveRunEnd } = require('./goal-runner-phase') as typeof import('./goal-runner-phase');
  const rounds: Array<RepairDeclineRound & { end: number; candidates: Array<{ fp: string; id: string; summary: string; owner: string; files?: string[]; source_phase?: string }> }> = [];
  const ledgerLines = Object.entries(input.ledgers).flatMap(([ledgerOwner, entries]) => entries.map(line => ({ ledgerOwner, line })));
  const canonicalFingerprints = new Map<string, string>();
  for (const run of input.runs) {
    const bts = run.events.filter(e => e.type === 'phase_backtrack_requested' && typeof e.ts === 'string');
    // 窗口上界：同 run 下一条回修事件；没有时取 resolveEffectiveRunEnd（没被其后 run_start/resume 取代的
    // 最后一条 run_end，其后的 finalize_* 收尾事件不影响），有则以它关窗，否则保持开放
    //（停机后 resume 同一 run 会接着写同一个 events 文件、不重发回修事件，resume 后写的拒修仍属这一轮）。
    const effectiveEnd = resolveEffectiveRunEnd(run.events as GoalRunEvent[]);
    const runEnded = typeof effectiveEnd?.ts === 'string' ? Date.parse(effectiveEnd.ts) : Infinity;
    bts.forEach((e, i) => {
      // 原候选保留 producer 身份；拒修材料仍按真实 run、窗口和指纹绑定。
      const candidates = (Array.isArray(e.candidates) ? e.candidates : [])
        .map(c => c as Record<string, unknown>)
        .filter(c => c && typeof c.item_fingerprint === 'string')
        .map(c => {
          const fp = String(c.item_fingerprint);
          // 只由原事件完整身份原料证明别名。截断/缺字段不能倒推旧 fp，native 原身份不变。
          if (c.source_phase === 'review' && typeof c.id === 'string' && typeof c.summary === 'string'
            && Array.isArray(c.files) && c.files.every(file => typeof file === 'string')
            && itemFingerprintOf(c.id, c.files, c.summary) === fp) {
            canonicalFingerprints.set(fp, itemFingerprintOf(c.id, normalizeReviewFiles(c.files), c.summary));
          }
          return { fp, id: String(c.id ?? ''), summary: String(c.summary ?? ''), owner: roundOwnerPhase(c.category, c.files, input.responsibility),
            ...(Array.isArray(c.files) && c.files.every(file => typeof file === 'string') ? { files: normalizeReviewFiles(c.files as string[]) } : {}),
            ...(typeof c.source_phase === 'string' ? { source_phase: c.source_phase } : {}) };
        })
        .filter((c): c is { fp: string; id: string; summary: string; owner: string; files?: string[]; source_phase?: string } => c.owner !== null);
      const next = bts[i + 1]?.ts;
      rounds.push({ run_id: run.run_id, ts: e.ts!, end: next ? Date.parse(next) : runEnded, candidates });
    });
  }
  rounds.sort((a, b) => Date.parse(a.ts) - Date.parse(b.ts));
  const out = new Map<string, RepairDeclineState>();
  for (const round of rounds) {
    const start = Date.parse(round.ts);
    const candidates = new Map<string, typeof round.candidates[number] & { originalFps: Set<string> }>();
    for (const candidate of round.candidates) {
      const fp = canonicalFingerprints.get(candidate.fp) ?? candidate.fp;
      const key = `${candidate.owner}:${fp}`;
      const grouped = candidates.get(key);
      if (grouped) grouped.originalFps.add(candidate.fp);
      else candidates.set(key, { ...candidate, fp, originalFps: new Set([candidate.fp]) });
    }
    for (const c of candidates.values()) {
      let st = out.get(c.fp);
      if (!st) {
        st = { id: c.id, summary: c.summary, declined_rounds: 0, rebuttal_used: false, basis: null, first_declined_round: null };
        out.set(c.fp, st);
      }
      for (const fp of c.originalFps) out.set(fp, st);
      if (st.declined_rounds > 0) st.rebuttal_used = true;
      st.id = c.id;
      st.summary = c.summary;
      st.files = c.files; st.source_phase = c.source_phase;
      let latest: { text: string; at: number } | null = null;
      for (const { ledgerOwner, line } of ledgerLines) {
        if (!c.originalFps.has(line.gate_id.slice(REPAIR_DECLINE_GATE_PREFIX.length))
          || !line.gate_id.startsWith(REPAIR_DECLINE_GATE_PREFIX) || line.run_id !== round.run_id) continue;
        const at = Date.parse(line.ts);
        if (!(at >= start && at < round.end)) continue;
        const text = verifiedDeclineBasis(line.decision, input.requirementText, basis => input.verifyFactDecline?.({
          owner: c.owner, ledgerOwner, fingerprint: c.fp, basis, runId: round.run_id,
        }) ?? false);
        if (text !== null && (!latest || at >= latest.at)) latest = { text, at };
      }
      if (!latest) continue;
      const key = { run_id: round.run_id, ts: round.ts };
      st.declined_rounds += 1;
      st.first_declined_round ??= key;
      st.basis = { text: latest.text, run_id: round.run_id, round: key };
    }
  }
  return out;
}

/** 本次出现即反驳轮：拒修过一次且反驳轮未用（整轮重复判断排除它）。 */
export function isRebuttalAppearance(state: RepairDeclineState | undefined): boolean {
  return !!state && state.declined_rounds === 1 && !state.rebuttal_used;
}

/** 已尝试记录的豁免：只豁免该候选第一次拒修所在的回修轮。 */
export function declineAttemptExemption(
  states: ReadonlyMap<string, RepairDeclineState>,
  runId: string,
): (backtrackEvent: { ts?: string }, fingerprint: string) => boolean {
  return (e, fp) => {
    const first = states.get(fp)?.first_declined_round;
    return !!first && first.run_id === runId && first.ts === e.ts;
  };
}

/** 未收敛停机说明：并列执行者的拒修依据与裁判的缺陷描述（§4.5）。 */
export function declineDisputeLines(
  candidates: ReadonlyArray<Pick<RepairCandidate, 'id' | 'summary' | 'item_fingerprint'>>,
  states: ReadonlyMap<string, RepairDeclineState>,
): string[] {
  const rows = candidates.flatMap(c => {
    const b = states.get(c.item_fingerprint)?.basis;
    return b ? [`- ${c.id}：执行者拒修依据（run ${b.run_id}）：${b.text}；裁判缺陷描述：${c.summary}`] : [];
  });
  return rows.length ? ['双方依据（执行者按目标拒修、裁判仍然提出；是否修改需求由用户看过双方依据后决定）：', ...rows] : [];
}

/**
 * 从盘上读出交付周期内的原事件、Skill 方法账本与当前目标文本，
 * 交给 resolveRepairDeclineState。run 不存在或不可读 → 空状态。
 */
export function readRepairDeclineHistory(projectRoot: string, feature: string, runId: string,
  parsed?: { manifest: Pick<import('./goal-manifest').GoalManifest, 'successor_of' | 'execution_scope'>; events: GoalRunEvent[] }): ReviewRunHistory {
  /* eslint-disable @typescript-eslint/no-require-imports */
  const pathMod = require('path') as typeof import('path');
  const { loadFrameworkConfig } = require('../../config') as typeof import('../../config');
  const { featureRelativePath } = require('./feature-identity') as typeof import('./feature-identity');
  const { readSupersededAncestorRuns, loadAuthoritativeEvents, filterAuthoritativeEvents } = require('./goal-runner-phase') as typeof import('./goal-runner-phase');
  /* eslint-enable @typescript-eslint/no-require-imports */
  if (!runId.trim()) return [];
  let featuresDir = 'doc/features';
  try { featuresDir = (loadFrameworkConfig(projectRoot).paths?.features_dir ?? featuresDir).replace(/\\/g, '/'); } catch { /* 默认目录 */ }
  const runDir = pathMod.join(projectRoot, featuresDir, featureRelativePath(feature), 'goal-runs', runId);
  const eventsPath = pathMod.join(runDir, 'events.jsonl');
  if (!fs.existsSync(eventsPath)) return [];
  let successorSeed: string[] = [];
  try {
    const m = parsed?.manifest ?? JSON.parse(fs.readFileSync(pathMod.join(runDir, 'manifest.json'), 'utf8')) as { successor_of?: unknown; execution_scope?: unknown };
    if (m.execution_scope && typeof m.successor_of === 'string' && m.successor_of) successorSeed = [m.successor_of];
  } catch { /* 无 manifest → 只看事件里的 supersede */ }
  const events = parsed ? filterAuthoritativeEvents(parsed.events) : loadAuthoritativeEvents(eventsPath);
  const ancestors = readSupersededAncestorRuns({ projectRoot, featuresDir, feature, seedTargets: successorSeed, currentEvents: events });
  return [...ancestors, { run_id: runId, events }];
}

export function loadRepairDeclineState(projectRoot: string, feature: string, runId: string, frameworkRoot = path.resolve(__dirname, '../../..')): Map<string, RepairDeclineState> {
  const runs = readRepairDeclineHistory(projectRoot, feature, runId);
  if (!runs.length) return new Map();
  const { relFeaturesDir } = require('../../config') as typeof import('../../config');
  const { loadHeadlessLedger } = require('./headless-assumptions') as typeof import('./headless-assumptions');
  const { collectCurrentRequirementText } = require('./fidelity-shared') as typeof import('./fidelity-shared');
  const { loadFeatureContracts, phaseContractIndex } = require('./skill-contract') as typeof import('./skill-contract');
  const phases = phaseContractIndex(loadFeatureContracts(frameworkRoot)).keys();
  const ledgers: Record<string, DeclineLedgerLine[]> = {};
  for (const p of phases) ledgers[p] = loadHeadlessLedger(projectRoot, feature, p)?.entries ?? [];
  return resolveRepairDeclineState({
    responsibility: { projectRoot, frameworkRoot, feature, runId },
    runs,
    ledgers,
    requirementText: collectCurrentRequirementText(projectRoot, feature, relFeaturesDir(projectRoot), runId),
    verifyFactDecline: ({ owner, ledgerOwner, fingerprint, basis }) => {
      const { loadVerifierReportTextOrNull } = require('./verifier-evidence') as typeof import('./verifier-evidence');
      const { readVerifierMaterialOrNull } = require('./verifier-material') as typeof import('./verifier-material');
      const { featurePhaseReportsDir } = require('../../config') as typeof import('../../config');
      const { headlessLedgerPath } = require('./headless-assumptions') as typeof import('./headless-assumptions');
      const evidence = readableIssueEvidence(projectRoot, basis);
      if (!evidence.length) return false;
      try {
        const dir = featurePhaseReportsDir(projectRoot, feature, owner);
        const summary = JSON.parse(fs.readFileSync(path.join(dir, 'summary.json'), 'utf8'));
        if (!summary.verifier_request || !summary.verifier_subject_id) return false;
        const material = readVerifierMaterialOrNull(dir, summary.verifier_subject_id);
        const ledger = path.relative(projectRoot, headlessLedgerPath(projectRoot, feature, ledgerOwner ?? owner)).replace(/\\/g, '/');
        for (const file of [ledger, ...evidence.map(entry => entry.label)]) {
          if (material?.files.find(entry => entry.path === file)?.sha256 !== createHash('sha256').update(fs.readFileSync(path.resolve(projectRoot, file))).digest('hex')) return false;
        }
        const verification = parseIssueVerificationBlock(loadVerifierReportTextOrNull(projectRoot, feature, owner) ?? '');
        const entries = verification.entries.filter(entry => entry.issue === `${REPAIR_DECLINE_GATE_PREFIX}${fingerprint}`);
        return verification.ok && entries.length === 1 && entries[0].verdict === 'confirmed' && !entries[0].invalid_reason
          && !!entries[0].evidence?.replace(/\s+/g, '').includes(basis.replace(/\s+/g, ''));
      } catch { return false; }
    },
  });
}

/** One read of original ledgers and their actual request/window/fingerprint attribution. */
export function readRepairDeclineOriginals(projectRoot: string, feature: string, runId: string | undefined, frameworkRoot = path.resolve(__dirname, '../../..')):
  Array<{ path: string; raw: string; entries: import('./headless-assumptions').HeadlessDecisionEntry[] }> {
  if (!runId) return [];
  const { loadHeadlessLedger, headlessLedgerPath } = require('./headless-assumptions') as typeof import('./headless-assumptions');
  const { loadFeatureContracts, phaseContractIndex } = require('./skill-contract') as typeof import('./skill-contract');
  const { resolveEffectiveRunEnd } = require('./goal-runner-phase') as typeof import('./goal-runner-phase');
  const out: Array<{ path: string; raw: string; entries: import('./headless-assumptions').HeadlessDecisionEntry[] }> = [];
  const runs = readRepairDeclineHistory(projectRoot, feature, runId);
  const windows = runs.flatMap(run => {
    const rounds = (run.events as Array<GoalRunEvent & { candidates?: Array<{ item_fingerprint?: string }> }>)
      .filter(event => event.type === 'phase_backtrack_requested' && typeof event.ts === 'string');
    const end = resolveEffectiveRunEnd(run.events)?.ts;
    return rounds.map((round, index) => ({ runId: run.run_id, start: Date.parse(round.ts ?? ''),
      end: rounds[index + 1]?.ts ? Date.parse(rounds[index + 1].ts!) : end ? Date.parse(end) : Infinity,
      fingerprints: new Set((Array.isArray(round.candidates) ? round.candidates : []).map(candidate => candidate.item_fingerprint)) }));
  });
  const { readExecutionRequestOriginal } = require('./session-execution-handoff') as typeof import('./session-execution-handoff');
  const { workUnitExecutionRole } = require('./goal-phase-executor') as typeof import('./goal-phase-executor');
  const { featureFilePath } = require('../../config') as typeof import('../../config');
  for (const run of runs) {
    const runEnd = resolveEffectiveRunEnd(run.events)?.ts;
    for (const [index, event] of run.events.entries()) {
      if (event.type !== 'agent_invoke_start' || !event.invoke_id || !event.ts) continue;
      try {
        const original = readExecutionRequestOriginal(featureFilePath(projectRoot, feature, `goal-runs/${run.run_id}`), event.invoke_id);
        const context = original?.request.context;
        if (!context || context.runId !== run.run_id || context.feature !== feature
          || workUnitExecutionRole(context, original?.request.purpose) !== 'author'
          || event.owner_id && context.owner.owner_id !== event.owner_id
          || event.owner_epoch !== undefined && context.owner.epoch !== event.owner_epoch) continue;
        const fingerprints = new Set([...(context.instruction ?? '').matchAll(/item_fingerprint:\s*([0-9a-f]{64})/g)].map(match => match[1]));
        if (!fingerprints.size) continue;
        const ended = run.events.slice(index + 1).find(item => item.type === 'agent_invoke_end' && item.invoke_id === event.invoke_id)?.ts;
        windows.push({ runId: run.run_id, start: Date.parse(event.ts),
          end: Math.min(ended ? Date.parse(ended) : Infinity, runEnd ? Date.parse(runEnd) : Infinity), fingerprints });
      } catch { /* Missing original requests cannot establish another refusal window. */ }
    }
  }
  for (const phase of phaseContractIndex(loadFeatureContracts(frameworkRoot)).keys()) {
    const entries = loadHeadlessLedger(projectRoot, feature, phase)?.entries.filter(entry =>
      entry.gate_id.startsWith(REPAIR_DECLINE_GATE_PREFIX) && entry.decision.startsWith('declined:')
      && windows.some(window => entry.run_id === window.runId && window.fingerprints.has(entry.gate_id.slice(REPAIR_DECLINE_GATE_PREFIX.length))
        && Date.parse(entry.ts) >= window.start && Date.parse(entry.ts) < window.end)) ?? [];
    if (!entries.length) continue;
    const file = headlessLedgerPath(projectRoot, feature, phase);
    out.push({ path: path.relative(projectRoot, file).replace(/\\/g, '/'), raw: fs.readFileSync(file, 'utf8'), entries });
  }
  return out;
}

/** Pending and accepted refusals retain full original bytes and separately explain attribution. */
export function repairDeclineContextFiles(projectRoot: string, feature: string, runId: string | undefined, frameworkRoot = path.resolve(__dirname, '../../..')): Array<{ label: string; content: string }> {
  const out: Array<{ label: string; content: string }> = [];
  for (const original of readRepairDeclineOriginals(projectRoot, feature, runId, frameworkRoot)) {
    out.push({ label: original.path, content: '以下保留原账本完整字节；当前匹配实际请求/调用窗口及候选指纹的原行另列，其它身份/窗口的条目不采信为本次拒修。\n'
      + original.raw + '\n当前匹配原行：\n' + original.entries.map(entry => JSON.stringify(entry)).join('\n') });
    for (const entry of original.entries) out.push(...readableIssueEvidence(projectRoot, entry.decision));
  }
  if (out.length) out.push({ label: '(repair decline verification)', content:
    '责任方拒修是待核实依据，不是修改需求或 PASS。读取原账本与当前证据；对没有目标引文的事实拒修，在原 issue-verification 块按 issue=<gate_id> 逐条给 confirmed/refuted/unclear，evidence 原样包含 declined: 后的完整依据并说明事实核对。目标冲突仍核「」内的目标原文。原提案阶段收到理由后修自身产物或补真实新事实；换ID、措辞和路径格式不算新事实。' });
  return out;
}

// ---------------------------------------------------------------------------
// 证据链验真器产出的候选合并（testing actionable defects——收编统一路由）
// ---------------------------------------------------------------------------

/** Existing failed design-repair results preserve independently checked refusal reasons without claiming publication. */
export function designRepairDeclines(projectRoot: string, feature: string, runId: string): Array<{ candidate: string; basis: string; run_id: string }> {
  const { featureFilePath } = require('../../config') as typeof import('../../config');
  const { loadAuthoritativeEvents } = require('./goal-runner-phase') as typeof import('./goal-runner-phase');
  try {
    return loadAuthoritativeEvents(featureFilePath(projectRoot, feature, `goal-runs/${runId}/events.jsonl`)).flatMap(event => {
      const e = event as unknown as Record<string, unknown>;
      return e.type === 'design_authority_repair' && e.stage === 'failed' && e.failed_step === 'declined' && typeof e.reason === 'string'
        ? [{ candidate: Array.isArray(e.checks) ? e.checks.map(check => String((check as { check?: unknown }).check)).join('、') : '设计提案', basis: e.reason, run_id: runId }] : [];
    });
  } catch { return []; }
}

/**
 * 把 testing 侧证据链验真器（collectActionableDefects：截图/build 身份/时间窗三重绑定）
 * 的产物转成候选形态。**验真器保留、路由统一**（codex review 冻结项⑦）：
 * item_fingerprint = sha256(验真器结构化锚指纹)——保留「文案微调不改指纹」的抗噪语义，
 * 同时满足候选契约的 64-hex 形状；category 恒 coding（真机缺陷要改产品源码）。
 */
export function actionableDefectsToCandidates(
  defects: ReadonlyArray<{
    source: string;
    screen_or_case_id: string;
    instructions: string[];
    fingerprint: string;
    evidence_path: string;
    /** adjudicated-repair-loop：仅结构化视觉信号进 signal@1；缺省=legacy */
    signal_identity?: boolean;
  }>,
  sourcePhase: string,
  responsibility?: RepairResponsibilityContext,
): RepairCandidate[] {
  return defects.map((d) => ({
    id: `${d.source}:${d.screen_or_case_id}`,
    category: 'coding' as const,
    files: responsibility ? repairOwnerSourceTargets('coding', d.evidence_path ? [d.evidence_path] : [], responsibility)
      : normalizeFiles(d.evidence_path ? [d.evidence_path] : []),
    summary: normalizeSummary((responsibility && d.evidence_path ? `诊断证据：${d.evidence_path}；` : '') + d.instructions.join('；')),
    // M1（plan e2b7c4a9）：信号级身份——collectActionableDefects 已把 fingerprint 存为
    // 单条 computeDefectFingerprint(screen, defect)；这里 sha256 成 64-hex identity。
    item_fingerprint: sha256Hex(d.fingerprint),
    source_phase: sourcePhase,
    // review 修复：仅结构化视觉信号（signal_identity=true）标 signal@1；crash /
    // device_test / 纯文本 must_fix 兜底保持 legacy（不入累计收敛、不需 defect-review）。
    ...(d.signal_identity === true ? { identity_schema: 'signal@1' as const } : {}),
  }));
}

/**
 * 把候选合并回 phase summary（唯一真源）——runner 侧证据验真器产出的候选据此进入
 * assess 的统一裁决面，manual/batch 读同一份事实。按 item_fingerprint 去重，原子写；
 * 返回合并后的完整候选集。写失败抛出（调用方 fail-closed：候选丢失＝回退链断）。
 */
export function mergeRepairCandidatesIntoSummary(input: {
  summaryPath: string;
  candidates: readonly RepairCandidate[];
}): RepairCandidate[] {
  const raw = fs.readFileSync(input.summaryPath, 'utf-8');
  const summary = JSON.parse(raw) as { repair_candidates?: RepairCandidate[] };
  const merged = [...(summary.repair_candidates ?? [])];
  const seen = new Set(merged.map((c) => c.item_fingerprint));
  for (const c of input.candidates) {
    if (seen.has(c.item_fingerprint)) continue;
    seen.add(c.item_fingerprint);
    merged.push(c);
  }
  if (merged.length === (summary.repair_candidates?.length ?? 0)) return merged;
  const shapeErrors = validateRepairCandidatesShape(merged);
  if (shapeErrors.length > 0) {
    throw new Error(`[repair-candidates] 合并后形状违约：${shapeErrors.join('；')}`);
  }
  summary.repair_candidates = merged;
  const tmp = `${input.summaryPath}.tmp-${process.pid}`;
  fs.writeFileSync(tmp, JSON.stringify(summary, null, 2), 'utf-8');
  fs.renameSync(tmp, input.summaryPath);
  return merged;
}

// ---------------------------------------------------------------------------
// 失效面推导（goal 观测组装消费；manual/batch 同语义可复用）
// ---------------------------------------------------------------------------

/**
 * 失效面 = testing 缺陷特例（coding 目标，既有语义）∪ repair candidates 的
 * **最上游**映射目标及其下游全部（级联失效覆盖 mixed-owner 的下游责任阶段）。
 * 目标映射不到链内（mapCategoryToChainPhase=null）不参与——全部失败返回空，
 * driver 据此判目标缺席（backtrack_target_absent），不静默回链首。
 */
export function resolveInvalidatablePhases(input: {
  responsibility?: RepairResponsibilityContext;
  candidates?: readonly RepairCandidate[];
  chain: readonly string[];
  /** testing 缺陷特例在场（既有 collectActionableDefects 供给；t4 收编后并入候选） */
  hasActionable: boolean;
  candidateCategories: readonly RepairOwnerCategory[];
  track: 'full';
}): string[] {
  const { affectedScopePhases } = require('./execution-scope') as typeof import('./execution-scope');
  const { loadWorkflowSpec } = require('../../workflow-loader') as typeof import('../../workflow-loader');
  const workflow = input.responsibility?.workflow ?? loadWorkflowSpec(path.resolve(__dirname, '../../..'), 'obligation-driven');
  const targets = input.candidates?.map(candidate => resolveRepairResponsibility({ ...input.responsibility, workflow,
    target: candidate }).owner)
    ?? input.candidateCategories.map(category => resolveRepairResponsibility({ ...input.responsibility, workflow, target: { category } }).owner);
  if (input.hasActionable) targets.push(resolveRepairResponsibility({ ...input.responsibility, workflow, target: { category: 'coding' } }).owner);
  return affectedScopePhases(targets.filter((owner): owner is string => !!owner && input.chain.includes(owner)), input.chain,
    { scope: input.responsibility?.executionScope, workflow });
}

// ---------------------------------------------------------------------------
// summary 字段形状校验（validateSummaryV11 消费；可选字段——缺失合法）
// ---------------------------------------------------------------------------

const OWNER_CATEGORIES: ReadonlySet<string> = new Set(['spec', 'plan', 'coding', 'verification']);

function evidencePathValid(value: unknown): boolean {
  return typeof value === 'string' && value.trim().length > 0 && !/^[\\/]|^[A-Za-z]:|\\|\0/.test(value)
    && !value.split('/').includes('..');
}

export function validateRepairEvidenceRef(value: unknown): string[] {
  if (!value || typeof value !== 'object' || Array.isArray(value)) return ['证据引用非对象'];
  const ref = value as Record<string, unknown>;
  const errors: string[] = [];
  if (Object.keys(ref).some(key => !['trace_path', 'case_id', 'step_index', 'derived_plan_path', 'artifact_paths'].includes(key))) errors.push('证据引用含未知字段');
  if (!evidencePathValid(ref.trace_path)) errors.push('trace_path 须为工程相对路径');
  if (typeof ref.case_id !== 'string' || !ref.case_id.trim()) errors.push('case_id 缺失/空');
  if (!Number.isInteger(ref.step_index) || Number(ref.step_index) < 0) errors.push('step_index 非非负整数');
  if (ref.derived_plan_path !== undefined && !evidencePathValid(ref.derived_plan_path)) errors.push('derived_plan_path 须为工程相对路径');
  if (ref.artifact_paths !== undefined && (!Array.isArray(ref.artifact_paths) || !ref.artifact_paths.every(evidencePathValid))) errors.push('artifact_paths 须为工程相对路径数组');
  return errors;
}

/** executor prompt 的证据段；修复目标仍只来自 candidate.files。 */
export function formatRepairEvidenceRefs(candidate: Pick<RepairCandidate, 'evidence_refs' | 'files'>): string[] {
  const refs = Array.isArray(candidate.evidence_refs)
    ? candidate.evidence_refs.filter(ref => validateRepairEvidenceRef(ref).length === 0) : [];
  if (refs.length === 0) return [];
  return [
    ...refs.map(ref => `  只读证据：${ref.trace_path} → case=${ref.case_id} step=${ref.step_index}`
      + (ref.derived_plan_path ? `；派生计划=${ref.derived_plan_path}` : '')
      + (ref.artifact_paths?.length ? `；失败边界=${ref.artifact_paths.join('、')}` : '')),
    '  读取原 StepResult 的 selector request/resolution、outcome 与 diagnostic；证据路径不是修复目标或范围授权。',
    ...(candidate.files.length === 0 ? ['  产品源码尚未机器定位；在当前已授权范围内调查，不能把 trace/截图当作源码修改。'] : []),
  ];
}

/**
 * plan a2f7c9e4 §3.6 / c3f8a2d7 §3.3：返修窗口的局部复看要求——coding 收到候选（任何来源）且本 run
 * 有设备资格（调用方由有效阶段链经 `chainRequiresDevice` 派生）时给出；其余情形返回空。
 * 只是提示词要求：不加检查、不看 `_adhoc` 产物，设备当下是否可用仍由 adhoc 设备门判断。
 */
export function formatRepairLocalDiagnosis(
  phase: string,
  mine: readonly unknown[],
  ctx: { harnessDir: string; feature: string; deviceCapable: boolean },
): string[] {
  if (phase !== 'coding' || mine.length === 0 || !ctx.deviceCapable) return [];
  const cli = `cd ${ctx.harnessDir} && npm run adhoc-device-test -- --bundle <app bundle id>`;
  return [
    '**Local device diagnosis — recheck before handing back (diagnosis, not acceptance):** you have no visual judgement of your own, but you CAN obtain current device observation data — element geometry and screenshots.',
    '- For a repair that affects device UI or interaction, when the conditions allow you MUST reproduce the relevant state with your current build and check the fix result before handing back. One valid recheck of the same screen can cover several related candidates.',
    '- If the conditions do not allow it (device gate stops, no device, the state cannot be reached), record what you tried, the obstacle and the remaining uncertainty in the existing handoff section of coding/notes.md.',
    '- This recheck does not replace review → UT → testing acceptance, and a missing diagnosis file never blocks the phase on its own.',
    `- Before fixing, look at the failing screen as it is now: \`${cli} --dump-ui-only\` (current screen), or \`--observe-ui --steps "<navigation in natural language>"\` to drive there first and dump.`,
    `- After fixing, put YOUR current build on the device and look again: add \`--install-current-build\` to the same command (it builds the current working tree with the same product/build-mode resolver as testing and force-installs it); add \`--measure-screen <screen_id> --feature ${ctx.feature}\` for a screenshot + layout + measurement of that screen's ui-spec elements.`,
    '- By default outputs go to `doc/features/_adhoc/testing/reports/` (stderr `ADHOC_DUMP_UI_PATH=` / `ADHOC_MEASURE_DIR=`); do not point `--dump-ui-out` at formal feature directories. They only help you pick a fix: they sign nothing, are not acceptance evidence, and never replace review → UT → testing; testing re-installs and re-judges its own build. Do not edit formal testing / device-testing evidence.',
    '- The CLI runs the device gate itself; if it stops there, keep working from the source and the evidence above instead of working around the gate. Its time counts toward this invocation\'s active time and timeout; there is no separate allowance.',
  ];
}

export function validateRepairCandidatesShape(value: unknown): string[] {
  if (value === undefined || value === null) return [];
  if (!Array.isArray(value)) return ['repair_candidates 非数组'];
  const errors: string[] = [];
  value.forEach((c, i) => {
    if (!c || typeof c !== 'object') { errors.push(`repair_candidates[${i}] 非对象`); return; }
    const r = c as Record<string, unknown>;
    if (typeof r.id !== 'string' || !r.id.trim()) errors.push(`repair_candidates[${i}].id 缺失/空`);
    if (typeof r.category !== 'string' || !OWNER_CATEGORIES.has(r.category)) {
      errors.push(`repair_candidates[${i}].category 非法（${String(r.category)}）`);
    }
    if (!Array.isArray(r.files)) errors.push(`repair_candidates[${i}].files 非数组`);
    if (r.evidence_refs !== undefined) {
      if (!Array.isArray(r.evidence_refs)) errors.push(`repair_candidates[${i}].evidence_refs 非数组`);
      else r.evidence_refs.forEach((ref, index) => errors.push(...validateRepairEvidenceRef(ref)
        .map(error => `repair_candidates[${i}].evidence_refs[${index}] ${error}`)));
    }
    if (typeof r.item_fingerprint !== 'string' || !/^[0-9a-f]{64}$/.test(r.item_fingerprint)) {
      errors.push(`repair_candidates[${i}].item_fingerprint 非 sha256`);
    }
    // M1（plan e2b7c4a9 t1.2）：identity_schema 可选；存在时仅接受 'signal@1'（信号级）。
    if (r.identity_schema !== undefined && r.identity_schema !== null && r.identity_schema !== 'signal@1') {
      errors.push(`repair_candidates[${i}].identity_schema 非法（${String(r.identity_schema)}；仅允许 signal@1 或缺失）`);
    }
  });
  return errors;
}

// ---------------------------------------------------------------------------
// D0.3 — 已归属的 spec / plan 候选 → 同 run 范围修订输入
// ---------------------------------------------------------------------------
// 单向数据流：**输入 = 既有归属层产出的候选，输出 = 设计事实**。这里不新增 check id、
// 不动 CHECK_ID_OWNER_REGISTRY、不判断意图——机器分不出「获准目标确有设计缺口」与
// 「coding 改错了文件」，那一步由 plan 的独立裁决兜底（D0.3 原文：修订提议不预设结论）。
// 触发条件只有一条：设计归属候选，以及完整交付中已出链的 coding 候选；source_phase ∈ {coding, review, ut, testing}。

/** 允许产出修订输入的来源阶段（写集越界类未注册归属，结构上到不了这里）。 */
const SCOPE_REVISION_SOURCE_PHASES: ReadonlySet<string> = new Set(['coding', 'review', 'ut', 'testing']);

export function repairCandidateCanReviseScope(candidate: RepairCandidate): boolean {
  return SCOPE_REVISION_SOURCE_PHASES.has(candidate.source_phase)
    && (candidate.files.length > 0 || candidate.category === 'coding');
}

export function scopeRepairReason(owner: string, candidate: RepairCandidate): string {
  return `需要 ${owner} 裁决：${candidate.summary}`;
}

/** 候选类别 → 它要求的设计事实种类（review 归因 spec 时是验收定义）。 */
export const SCOPE_REVISION_FACT_KIND: Readonly<Partial<Record<RepairOwnerCategory, string>>> = Object.freeze({
  plan: 'design-decision',
  spec: 'acceptance-definition',
  coding: 'implementation',
});

export interface ScopeRevisionInputContext {
  currentDisposition?: CurrentDisposition;
  projectRoot: string;
  frameworkRoot: string;
  feature: string;
  /** 缺省取 MAISON_GOAL_RUN_ID；无 run（交互路径）时由统一入口读 feature 冻结记录。 */
  runId?: string;
}

/**
 * 由已归属候选生成一条范围修订输入；无合格候选、无有效范围或无可核验绑定时返回 null。
 *
 * 已登记事实按 id（`<kind>:<candidate.id>`）原位更新。写入前由范围解析器判断是否需要重签。
 */
export function scopeRevisionInputFromRepairCandidates(
  candidates: readonly RepairCandidate[],
  ctx: ScopeRevisionInputContext,
): { input: ExecutionScopeInput; candidateIds: string[] } | null {
  const owned = candidates.filter(repairCandidateCanReviseScope);
  if (!owned.length) return null;
  const runId = ctx.runId ?? process.env.MAISON_GOAL_RUN_ID?.trim();
  /* eslint-disable @typescript-eslint/no-require-imports */
  const { resolveEffectiveScopeSource } = require('./goal-run-creation') as typeof import('./goal-run-creation');
  const { OBLIGATION_PROVIDERS } = require('./execution-scope') as typeof import('./execution-scope');
  const { resolveCapabilityInputs, readRunBoundContracts } = require('./capability-resolution') as typeof import('./capability-resolution');
  const { featurePhaseReportsDir } = require('../../config') as typeof import('../../config');
  /* eslint-enable @typescript-eslint/no-require-imports */
  // 第五轮必修 1：无 run 时**不能**直接返回 null——那样 D0.3 的修订触发在交互路径上整条失效
  //（无 run 出口读到的提案永远是空）。统一入口自己按载体选来源：有 run 读 run 的有效范围，
  // 无 run 读 feature 冻结记录；两者皆无才不产提议。不新增第二套校验。
  const scope = resolveEffectiveScopeSource(ctx.projectRoot, ctx.feature, runId)?.scope;
  if (!scope) return null;
  const context = repairResponsibilityContext({ ...ctx, runId, executionScope: scope });
  const legacyRoot = inferLegacyProjectRoot(ctx.projectRoot, scope);
  const sourceOwners = [...new Set(workUnitWriteDomains(context.contracts?.domains ?? [], scope)
    .filter(domain => domain.kind === 'source').map(domain => domain.owner))];

  const facts = scope.obligations.map(obligation => structuredClone(obligation) as ExecutionScopeInput['facts'][number]);
  const responsible: string[] = [];
  const candidateIds: string[] = [];
  for (const candidate of owned) {
    const responsibility = resolveRepairResponsibility({ ...context, target: candidate });
    const phase = responsibility.owner;
    if (!phase || responsibility.action === 'design') continue;
    if (responsibility.action === 'unavailable') {
      const object = currentRepairObject(context, candidate);
      const boundary = context.contracts && { ...context.contracts, executionRole: 'author' as const };
      // This only proposes a necessary duty under the original full-Feature goal.
      // The live source grant remains denied until the existing revision boundary accepts it.
      const mayPropose = scope.completion_target === 'feature' && candidate.category === 'coding'
        && object?.action === 'repair' && object.owner === phase && candidate.files.length > 0 && !!boundary
        && candidate.files.every(file => object.files?.some(current => path.resolve(ctx.projectRoot, current) === path.resolve(ctx.projectRoot, file))
          && repairOwnerSourceTargets(phase, [file], context).length === 1 && workUnitMayWritePath(boundary, file));
      if (!mayPropose) continue;
    }
    // Existing source repairs keep their grant; definition decisions still require the original proposal.
    if (responsibility.action === 'current' && responsibility.category !== 'plan' && responsibility.category !== 'spec' && (candidate.files.length
      ? candidate.files.every(file => sourceOwners.some(owner => repairOwnerSourceTargets(owner, [file], context).length > 0))
      : sourceOwners.includes(phase))) continue;
    if (responsibility.action === 'current' && (responsibility.category === 'plan' || responsibility.category === 'spec')) {
      // An approved absent local output stays unfinished work until its first valid definition proof.
      const kinds = OBLIGATION_PROVIDERS[responsibility.category === 'plan' ? 'obligations.plan' : 'obligations.spec'];
      const unfinished = scope.obligations.filter(obligation => obligation.owner_phase === phase
        && obligation.applicability === 'required' && kinds.includes(obligation.kind));
      const artifacts = new Set(repairOwnerArtifactTargets(phase, context).map(file => path.resolve(ctx.projectRoot, file)));
      if (unfinished.length && unfinished.every(obligation => !obligation.satisfied_by?.length) && candidate.files.length
        && candidate.files.every(file => {
          const target = path.resolve(ctx.projectRoot, file);
          const original = unfinished.flatMap(obligation => obligation.basis.flatMap(binding => binding.dependencies))
            .filter(dependency => resolveDependencyPath(ctx.projectRoot, dependency.path, legacyRoot) === target);
          return artifacts.has(target) && original.length > 0 && original.every(dependency => dependency.exists === false);
        })) continue;
    }
    // Unit modification authority does not make a disabled formal check capability executable.
    if (!context.workflow?.artifacts.some(artifact => artifact.id === phase)
      || !context.skillContracts?.has(phase) || context.profile?.phasesDisabled.has(phase)) continue;
    const provider = context.workflow?.artifacts.find(artifact => artifact.id === phase)?.obligation_provider_id;
    const kinds = OBLIGATION_PROVIDERS[provider ?? ''] ?? [];
    const kind = SCOPE_REVISION_FACT_KIND[responsibility.category ?? candidate.category] ?? kinds[0];
    if (!kind) continue;
    const id = `${kind}:${candidate.id}`;
    const priorIndex = facts.findIndex(fact => fact.id === id);
    let targets = [...candidate.files];
    let deviceAcceptance: ExecutionScopeInput['facts'][number]['basis'][number] | undefined;
    if (kind === 'device-evidence') {
      const receipt = deviceTestEvidencePath(featurePhaseReportsDir(ctx.projectRoot, ctx.feature, phase, ctx.frameworkRoot));
      targets = targets.filter(file => path.relative(receipt, resolveDependencyPath(ctx.projectRoot, file, legacyRoot)) !== '');
      if (!targets.length && candidate.files.length) {
        deviceAcceptance = scope.obligations.filter(duty => duty.kind === kind && duty.applicability === 'required')
          .flatMap(duty => duty.basis).find(binding => binding.source.kind === 'artifact' && binding.source.artifact === 'acceptance@1');
        if (!deviceAcceptance) continue;
      }
    }
    let invalidated: string[] = [];
    if (responsibility.category === 'coding') {
      // UT 的 affected_files 是诊断落点（可含 ohosTest 目录/占位），不代表实现源码或写集。
      // 候选只触发修订；实现事实复用本 run 已有实现依据，重新解析当前源码指纹。
      const sourceFiles = (files: string[]): string[] => [...new Set(files.map(file => resolveDependencyPath(ctx.projectRoot, file, legacyRoot))
        .filter(file => {
          if (!isInsideProjectRoot(ctx.projectRoot, file)) return false;
          try { return fs.statSync(file).isFile(); } catch { return false; }
        }).map(file => path.relative(ctx.projectRoot, file).replace(/\\/g, '/')))];
      targets = sourceFiles(scope.obligations.filter(obligation => obligation.kind === 'implementation')
        .flatMap(obligation => obligation.basis.filter(binding => binding.source.kind === 'derive' && binding.source.provider_id === 'derive.codebase')
          .flatMap(binding => binding.dependencies.filter(dep => dep.role === 'derive').map(dep => dep.path))));
      if (!targets.length) {
        try { targets = sourceFiles(readRunBoundContracts(ctx.projectRoot, ctx.frameworkRoot, ctx.feature, runId).files ?? []); }
        catch { continue; } // 既有实现与受信契约都无真实源码依据时，不凭诊断猜写集。
      }
      if (!targets.length) continue;
      invalidated = resolveInvalidatablePhases({ chain: context.workflow!.artifacts.filter(artifact => artifact.scope === 'feature').map(artifact => artifact.id),
        responsibility: context, hasActionable: false, candidateCategories: ['coding'], track: 'full' });
    }
    // 文件绑定走生产解析器，指纹与 §4.1.0 的核验同源（不自行拼 InputBinding）。
    const resolvedInputs = targets.length ? resolveCapabilityInputs({
      projectRoot: ctx.projectRoot, frameworkRoot: ctx.frameworkRoot, feature: ctx.feature, phase, track: 'full',
      testTargets: targets,
      inputContext: { schema_version: '1.1', subject: { feature: ctx.feature }, obligations: {}, required_outputs: [] },
    }).inputs?.values : undefined;
    const sourceBindings = Object.values(resolvedInputs ?? {}).filter(value => value.state === 'resolved' && value.binding.source.kind === 'derive'
      && ['derive.codebase', 'derive.test-targets'].includes(value.binding.source.provider_id)
      && targets.every(target => value.binding.dependencies.some(dependency => path.resolve(dependency.path) === path.resolve(ctx.projectRoot, target))));
    const resolved = sourceBindings.find(value => value.state === 'resolved' && value.binding.source.kind === 'derive'
      && value.binding.source.provider_id === (responsibility.category === 'verification' && kinds.includes('unit-evidence') ? 'derive.test-targets' : 'derive.codebase'));
    const basis = deviceAcceptance ?? (resolved?.state === 'resolved' ? resolved.binding : undefined);
    if (!basis) continue;
    for (const fact of facts) if (scope.obligations.some(obligation => obligation.id === fact.id && invalidated.includes(obligation.owner_phase))) delete fact.satisfied_by;
    const fact = {
      id, kind, applicability: 'required',
      // 语义是「这项发现需要责任阶段裁决」，不是「机器已证明该扩展合理」——
      // OpenSpec 的 scenario 要求 reason 本身说清这一点，不能只转述候选摘要。
      reason: scopeRepairReason(phase, candidate),
      basis: [basis],
    } satisfies ExecutionScopeInput['facts'][number];
    if (priorIndex === -1) facts.push(fact);
    else facts[priorIndex] = fact;
    responsible.push(phase);
    candidateIds.push(candidate.id);
  }
  if (!candidateIds.length) return null;
  const remaining = scope.obligations
    .filter(obligation => obligation.applicability === 'required' && !obligation.satisfied_by?.length)
    .map(obligation => String(obligation.owner_phase));
  return {
    input: {
      request: {
        completion_target: scope.completion_target,
        requested_results: [...scope.requested_results],
        requested_phases: [...new Set([...responsible, ...remaining])],
        ...(scope.request_impact ? { impact: structuredClone(scope.request_impact) } : {}),
      },
      facts,
      contract_fingerprints: [],
      ...(scope.control_edges ? { control_edges: structuredClone(scope.control_edges) } : {}),
    },
    candidateIds,
  };
}

/**
 * 把修订输入回写进**磁盘** script-report.json —— runtime 只从那里读
 * （`goal-phase-runtime.ts` 的 `checks[].scope_revision_input`），内存 CheckResult 到不了消费方。
 *
 * 载体 check 取**产出该候选的那条 check**：机器归属候选的 id 是注册表键（如 `ui_scope_violation`），
 * 而产出它的 check id 是 `ui_diff_within_declared_files`，所以同时按 id 与 failure_kind 匹配；
 * 都匹配不上才退到首条（它只决定事件里的 `trigger.check_id`）。
 *
 * **失败即抛**：回写不成 = 载体不可确认 = runtime 看不到修订输入。调用方据此 fail-closed
 * （writer 让本次 summary 写入失败、finalizer 让闭环停在 open），不得静默吞掉。
 * 返回值区分 `written` 与 `unchanged`（内容已相同，字节不动）。
 */
export function writeScopeRevisionInputToScriptReport(
  scriptReportPath: string,
  input: ExecutionScopeInput,
  candidateIds: readonly string[],
): 'written' | 'unchanged' {
  if (!fs.existsSync(scriptReportPath)) throw new Error(`[scope-revision] script-report 不存在，修订输入无处落盘：${scriptReportPath}`);
  let report: { checks?: Array<Record<string, unknown>> };
  try {
    report = JSON.parse(fs.readFileSync(scriptReportPath, 'utf8')) as { checks?: Array<Record<string, unknown>> };
  } catch (error) {
    throw new Error(`[scope-revision] script-report 不可解析，修订输入无处落盘：${scriptReportPath}（${(error as Error).message}）`);
  }
  const checks = Array.isArray(report.checks) ? report.checks : [];
  if (!checks.length) throw new Error(`[scope-revision] script-report 无 checks，修订输入无处挂载：${scriptReportPath}`);
  const carrier = checks.find(check => candidateIds.includes(String(check.id)) || candidateIds.includes(String(check.failure_kind))) ?? checks[0];
  if (JSON.stringify(carrier.scope_revision_input) === JSON.stringify(input)) return 'unchanged';
  for (const check of checks) if (check !== carrier) delete check.scope_revision_input;
  carrier.scope_revision_input = input;
  fs.writeFileSync(scriptReportPath, JSON.stringify(report, null, 2), 'utf-8');
  return 'written';
}

/** 归因文本回退解析（**全仓唯一**"失败归因：xxx"实现）；导出供测试与 D1 判据注入，禁止复制第二份。 */
export function extractFailureClassification(details: string): string | undefined {
  const match = details.match(/失败归因：([a-zA-Z0-9_]+)/);
  return match?.[1];
}

/** Shared current/carried-subject input for writer and closure recomputation. */
export function reviewRepairVerificationContext(projectRoot: string, feature: string, runId: string | undefined, verifierSubjectCurrent: boolean): Pick<ReviewCandidateInput, 'declinedFingerprints' | 'declinedIssues' | 'verifierSubjectCurrent'> {
  const declines = runId ? loadRepairDeclineState(projectRoot, feature, runId) : undefined;
  return { verifierSubjectCurrent,
    declinedFingerprints: declines ? new Set([...declines].filter(([, state]) => state.declined_rounds > 0).map(([fp]) => fp)) : undefined,
    declinedIssues: declines ? [...declines].filter(([, state]) => state.declined_rounds > 0)
      .map(([item_fingerprint, { id, summary, files, source_phase }]) => ({ id, summary, files, source_phase, item_fingerprint })) : undefined };
}
