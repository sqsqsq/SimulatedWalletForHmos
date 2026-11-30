/**
 * UT 产物格式预校验（供 validate-ut-artifact.ts CLI 与单元测试复用）。
 */
import * as fs from 'fs';
import * as path from 'path';
import * as YAML from 'yaml';
import { detectRepoLayout } from '../../repo-layout';
import {
  collectDoublesMissingStrategy,
  collectMockPlanTypedIssues,
  parseMockPlanFile,
  parseTestabilityAuditFromTextDetailed,
} from './ut-artifact-parse';
import type { CoverageEvidenceFile } from './coverage-evidence';
import { highestEvidenceSource } from './coverage-evidence';

export interface ArtifactValidationIssue {
  field: string;
  message: string;
}

export interface ArtifactValidationResult {
  ok: boolean;
  errors: ArtifactValidationIssue[];
  warnings: ArtifactValidationIssue[];
}

const MARKDOWN_TABLE_RE = /^\s*\|[^\n]+\|\s*$/m;
const MARKDOWN_FENCE_RE = /```\s*ya?ml/i;

function err(field: string, message: string): ArtifactValidationIssue {
  return { field, message };
}

/**
 * 解析 --file 路径：优先 cwd；不存在时相对 project root（显式 --project-root 或自动推断）。
 */
export function resolveUtArtifactFilePath(fileArg: string, projectRootOpt?: string): string {
  const trimmed = fileArg.trim();
  if (!trimmed) return trimmed;
  if (path.isAbsolute(trimmed)) {
    return path.resolve(trimmed);
  }
  const cwdResolved = path.resolve(trimmed);
  if (fs.existsSync(cwdResolved)) {
    return cwdResolved;
  }
  let projectRoot: string;
  try {
    projectRoot = projectRootOpt?.trim()
      ? path.resolve(projectRootOpt.trim())
      : detectRepoLayout(path.join(__dirname, '..')).projectRoot;
  } catch {
    return cwdResolved;
  }
  return path.resolve(projectRoot, trimmed);
}

export function validateTestabilityAuditContent(text: string, filePath?: string): ArtifactValidationResult {
  const errors: ArtifactValidationIssue[] = [];
  const warnings: ArtifactValidationIssue[] = [];
  const label = filePath ?? 'testability-audit.md';

  const parsed = parseTestabilityAuditFromTextDetailed(text);
  if (MARKDOWN_TABLE_RE.test(text) && parsed.records.length === 0) {
    errors.push(
      err('format', `${label} 含 Markdown 表格；须改为 fenced yaml 块且根字段 records[]`),
    );
  }

  for (const message of parsed.errors) {
    errors.push(err('yaml', `${label}: ${message}`));
  }
  const records = parsed.records;
  if (records.length === 0) {
    errors.push(err('records', `${label} 未解析到任何 records[] 条目（需 fenced yaml 或纯 YAML）`));
  }

  for (const r of records) {
    if (!r.acceptance_id?.trim()) {
      errors.push(err('acceptance_id', '存在空的 acceptance_id'));
    } else if (/[-][a-z]$/.test(r.acceptance_id)) {
      warnings.push(
        err('acceptance_id', `${r.acceptance_id} 疑似子编号（如 -a）；须与 acceptance.yaml 已有 ID 一致`),
      );
    }
  }

  return { ok: errors.length === 0, errors, warnings };
}

export function validateTestabilityAuditFile(filePath: string): ArtifactValidationResult {
  if (!fs.existsSync(filePath)) {
    return {
      ok: false,
      errors: [err('file', `文件不存在：${filePath}`)],
      warnings: [],
    };
  }
  const text = fs.readFileSync(filePath, 'utf-8').replace(/^\uFEFF/, '');
  return validateTestabilityAuditContent(text, filePath);
}

export function validateMockPlanContent(text: string, filePath?: string): ArtifactValidationResult {
  const errors: ArtifactValidationIssue[] = [];
  const warnings: ArtifactValidationIssue[] = [];
  const label = filePath ?? 'mock-plan.yaml';

  if (MARKDOWN_FENCE_RE.test(text)) {
    errors.push(err('format', `${label} 含 markdown 围栏；须为纯 YAML 文件`));
  }

  let plan: ReturnType<typeof parseMockPlanFile> = null;
  try {
    const doc = YAML.parse(text.replace(/^\uFEFF/, ''));
    if (doc && typeof doc === 'object' && !Array.isArray(doc)) {
      plan = doc as ReturnType<typeof parseMockPlanFile>;
    } else {
      errors.push(err('root', `${label} 根节点必须是 YAML mapping/object`));
    }
  } catch (e) {
    errors.push(err('yaml', `YAML 解析失败：${(e as Error).message}`));
  }

  if (plan) {
    for (const msg of collectDoublesMissingStrategy(plan)) {
      errors.push(err('doubles.strategy', msg));
    }
    const typed = collectMockPlanTypedIssues(plan);
    for (const msg of typed) {
      errors.push(err('presets', msg));
    }
    if (!Array.isArray(plan.spies) || plan.spies.length === 0) {
      warnings.push(err('spies', 'spies[] 为空或未声明'));
    }
  }

  return { ok: errors.length === 0, errors, warnings };
}

const EVIDENCE_SOURCES = new Set(['dag_archived', 'dag_ephemeral', 'ac_coverage', 'ut_tags']);

export function validateCoverageEvidenceContent(
  text: string,
  filePath?: string,
): ArtifactValidationResult {
  const errors: ArtifactValidationIssue[] = [];
  const warnings: ArtifactValidationIssue[] = [];
  const label = filePath ?? 'coverage-evidence.json';

  let doc: CoverageEvidenceFile | null = null;
  try {
    doc = JSON.parse(text.replace(/^\uFEFF/, '')) as CoverageEvidenceFile;
  } catch (e) {
    errors.push(err('json', `JSON 解析失败：${(e as Error).message}`));
    return { ok: false, errors, warnings };
  }

  if (typeof doc?.schema_version !== 'string' || !doc.schema_version.trim()) {
    errors.push(err('schema_version', `${label} 缺少 schema_version`));
  }
  if (typeof doc?.feature !== 'string' || !doc.feature.trim()) {
    errors.push(err('feature', `${label} 缺少 feature`));
  }
  if (doc?.primary_evidence_source && !EVIDENCE_SOURCES.has(doc.primary_evidence_source)) {
    errors.push(err('primary_evidence_source', `未知 evidence_source: ${doc.primary_evidence_source}`));
  }
  if (doc?.mappings !== undefined && !Array.isArray(doc.mappings)) {
    errors.push(err('mappings', 'mappings 须为数组'));
  }
  for (const m of Array.isArray(doc?.mappings) ? doc.mappings : []) {
    if (typeof m?.scope_id !== 'string' || !m.scope_id.trim()) errors.push(err('mappings.scope_id', '存在空的 scope_id'));
    if (!EVIDENCE_SOURCES.has(m?.evidence_source)) {
      errors.push(err('mappings.evidence_source', `未知 evidence_source: ${m?.evidence_source}`));
    }
  }

  const available = new Set(
    Object.entries(doc?.sources ?? {})
      .filter(([, v]) => Array.isArray(v) && v.length > 0)
      .map(([k]) => k),
  ) as Set<import('./coverage-evidence').EvidenceSourceKind>;
  const highest = highestEvidenceSource(available);
  if (doc?.primary_evidence_source && highest && doc.primary_evidence_source !== highest) {
    warnings.push(
      err(
        'primary_evidence_source',
        `primary_evidence_source=${doc.primary_evidence_source} 与可用源最高优先级 ${highest} 不一致`,
      ),
    );
  }

  return { ok: errors.length === 0, errors, warnings };
}

export function validateCoverageEvidenceFile(filePath: string): ArtifactValidationResult {
  if (!fs.existsSync(filePath)) {
    return {
      ok: false,
      errors: [err('file', `文件不存在：${filePath}`)],
      warnings: [],
    };
  }
  const text = fs.readFileSync(filePath, 'utf-8');
  return validateCoverageEvidenceContent(text, filePath);
}

export function validateMockPlanFile(filePath: string): ArtifactValidationResult {
  if (!fs.existsSync(filePath)) {
    return {
      ok: false,
      errors: [err('file', `文件不存在：${filePath}`)],
      warnings: [],
    };
  }
  const text = fs.readFileSync(filePath, 'utf-8');
  const result = validateMockPlanContent(text, filePath);
  if (!parseMockPlanFile(filePath) && result.errors.every(e => e.field !== 'yaml')) {
    result.errors.push(err('parse', `${filePath} 无法解析为 mock-plan`));
    result.ok = false;
  }
  return result;
}
