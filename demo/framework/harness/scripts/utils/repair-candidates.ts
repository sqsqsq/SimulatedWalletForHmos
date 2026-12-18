import * as fs from 'fs';
import * as path from 'path';
import { isInsideProjectRoot } from './project-relative-path';
import { extractTables, getSectionContent } from './markdown-parser';
import type { CorrectionCategory } from './correction-routing';
import type { GoalRunEvent } from './goal-runner-phase';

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

export type ReviewRunHistory = ReadonlyArray<{ run_id: string; events: GoalRunEvent[] }>;

function signedFilesWithBasename(signedFiles: readonly string[], name: string): string[] {
  return signedFiles.filter(file => path.basename(file) === name);
}

/** Current project-local evidence; no new evidence protocol or caller-provided freshness flag. */
export function readableIssueEvidence(projectRoot: string, text: string, context?: {
  feature?: string; diagnostics?: string[]; signedShortPaths?: () => readonly string[];
}): Array<{ label: string; content: string }> {
  const out = new Map<string, string>();
  const unlocated: Array<{ label: string; detail: string }> = [];
  const refs = [...text.matchAll(ISSUE_EVIDENCE_LINE_REF)];
  if (!refs.length) return [];
  let signedShortPaths: readonly string[] | undefined;
  for (const ref of refs) {
    const citation = ref[1].replace(/\\/g, '/');
    const rel = citation.replace(/^\.\//, '');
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
    if (!existing.length && !citation.includes('/') && context?.signedShortPaths) {
      signedShortPaths ??= context.signedShortPaths();
      const matches = signedFilesWithBasename(signedShortPaths, rel);
      if (matches.length > 1) { fail(`证据引用有歧义：${matches.join('、')}`); continue; }
      if (matches.length === 1) {
        const signed = matches[0];
        const absolute = path.resolve(projectRoot, signed);
        if (path.relative(projectRoot, absolute).replace(/\\/g, '/') !== signed || !isInsideProjectRoot(projectRoot, absolute)
          || /[:\0]/.test(signed)) { fail('证据引用越出项目范围'); continue; }
        existing.push(absolute);
      }
    }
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

function reviewIssueClosed(state: string): boolean {
  return /^(?:已关闭|已修复|closed|fixed)(?:$|[（(：:\s])/i.test(state.trim());
}

/** Classification is verified by the existing issue verifier; missing fidelity never grants disclosure. */
export function reviewIssueRequiresRepair(row: ReviewIssueRow): boolean {
  return ['BLOCKER', 'MAJOR'].includes(row.severity) && !reviewIssueClosed(row.state);
}

export function openReviewIssues(reportText: string): ReviewIssueRow[] {
  return parseReviewIssueRows(reportText).filter(row => reviewIssueRequiresRepair(row));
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

/** 来源核验：返回依据原文；不是拒修或引文不逐字 → null。 */
export function verifiedDeclineBasis(decision: string, requirementText: string, verifyFact?: (basis: string) => boolean): string | null {
  const m = /^\s*declined:\s*([\s\S]*\S)\s*$/.exec(decision);
  if (!m) return null;
  const quotes = [...m[1].matchAll(/「([^」]*)」/g)].map(q => q[1]);
  // eslint-disable-next-line @typescript-eslint/no-require-imports
  const { checkRequirementQuote } = require('./request-intake') as typeof import('./request-intake');
  if (quotes.length) return quotes.every(q => checkRequirementQuote(q, requirementText) === 'ok') ? m[1] : null;
  return verifyFact?.(m[1]) ? m[1] : null;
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

/** 归因文本回退解析（**全仓唯一**"失败归因：xxx"实现）；导出供测试与 D1 判据注入，禁止复制第二份。 */
export function extractFailureClassification(details: string): string | undefined {
  const match = details.match(/失败归因：([a-zA-Z0-9_]+)/);
  return match?.[1];
}
