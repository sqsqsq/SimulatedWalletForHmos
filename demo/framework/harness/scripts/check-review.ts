import { executeCheck } from './utils/check-execution';
import { implementationFiles, implementationReviewReferences, coveredReviewPaths, readImplementationReviewChanges } from './utils/diff-scope';
// ============================================================================
// Review 阶段脚本 Harness — check-review.ts
// ============================================================================
// 读取 framework/specs/phase-rules/review-rules.yaml + doc/features/{feature}/review-report.md
// 执行确定性的结构 / 追溯验证。
//
// 检查项（与 review-rules.yaml 对应）：
//   Structure:     required_chapters, issue_table_format, severity_values,
//                  issue_category_values, statistics_summary,
//                  scope_declaration, conclusion_with_verdict, metadata_header
//   Traceability:  issue_to_file, issue_to_coding_rule, review_scope_to_design
//
// 独立判断和实际观察由普通独立 Review提供。
// ============================================================================

import { checkRequirementQuote } from './utils/request-intake';
import { getReviewIssueTable as getIssueTable, openReviewIssues } from './utils/repair-candidates';
import * as fs from 'fs';
import * as path from 'path';
import {
  PhaseChecker,
  CheckContext,
  CheckResult,
} from './utils/types';
import { SpecLoader } from './utils/spec-loader';
import { extractHeadings, getSectionContent, extractTables, extractMetadata, extractReviewVerdict } from './utils/markdown-parser';
import { relFeatureArtifact, conventionsPath, relConventions, resolveFeatureArtifact } from '../config';
import { loadPhaseRuleWithOverlays } from '../profile-loader';
import { blueprintConventionReferences } from './utils/blueprint-provider-boundary';
import { asChangeUnitArtifact, resolveChangeUnitRef } from './utils/change-unit-path';
import { loadCanonicalBlueprint, resolveComponentBlueprintRefFromLoaded } from './utils/component-blueprint-path';
import { resolveRequestInputs } from './utils/capability-resolution';
import { realProjectPath } from './utils/project-relative-path';
import { resolveCurrentScopeSource } from './utils/blueprint-requirement-traceability';

// --------------------------------------------------------------------------
// Helpers
// --------------------------------------------------------------------------

function ruleDesc(
  ctx: CheckContext<'feature' | 'request'>,
  section: 'structure_checks' | 'semantic_checks' | 'traceability_checks',
  id: string,
): string {
  const checks = ctx.phaseRule[section] as Record<string, { description: string }>;
  return checks?.[id]?.description?.trim() ?? id;
}

function loadReviewReport(ctx: CheckContext<'feature' | 'request'>): string | null {
  if (ctx.subject === 'request') {
    const value = ctx.resolvedInputs.values.review_report;
    return value?.state === 'resolved' && typeof value.value === 'string' ? value.value : null;
  }
  return new SpecLoader(ctx.projectRoot, undefined, undefined, ctx.frameworkRoot)
    .loadFeatureDoc(ctx.projectRoot, ctx.feature, 'review-report.md');
}

function loadDesign(ctx: CheckContext): string | null {
  return new SpecLoader(ctx.projectRoot, undefined, undefined, ctx.frameworkRoot)
    .loadFeatureDoc(ctx.projectRoot, ctx.feature, 'plan.md', ctx.resolvedInputs);
}

function reviewTargetFiles(ctx: CheckContext<'feature' | 'request'>): string[] {
  if (ctx.subject === 'request') return ctx.request.targets.files;
  if (!ctx.resolvedInputs) {
    const references = implementationReviewReferences(ctx.projectRoot, ctx.feature,
      { frameworkRoot: ctx.frameworkRoot, featureSpec: ctx.featureSpec });
    return implementationFiles(ctx.projectRoot, ctx.feature, ctx.featureSpec.contracts, process.env.MAISON_GOAL_RUN_ID?.trim(), undefined, references);
  }
  const code = ctx.resolvedInputs.values.code;
  return code?.state === 'resolved' && Array.isArray(code.value) ? code.value.map((file: { path: string }) => file.path) : [];
}

function checkReviewContext(ctx: CheckContext): CheckResult[] {
  const results: CheckResult[] = [];
  if (ctx.resolvedInputs?.context.obligations.implementation === 'required') {
    for (const id of ['contracts', 'acceptance']) if (ctx.resolvedInputs.values[id]?.state !== 'resolved') results.push({
      id: 'review_required_design', category: 'structure', severity: 'BLOCKER', status: 'SKIP', failure_kind: 'capability_missing', description: '组合实现审查必须有有效设计与验收', details: `required comparison unavailable; review not executed: ${id}`, suggestion: '回设计责任方补齐真实对照输入，不能以独立代码审查替代实现验收。',
    });
  }
  const files = reviewTargetFiles(ctx);
  if (!files.length && (ctx.resolvedInputs?.context.obligations.implementation === 'required' || ctx.featureSpec.contracts?.files?.length)) {
    results.push({ id: 'review_context_source_files', category: 'structure', description: '审查必须有可读取的实际源码输入', severity: 'BLOCKER', status: 'FAIL',
      failure_kind: 'missing_source_from_contracts', details: '缺少实际源码输入，不能以预测文件表或旧报告代替实现审查。', suggestion: '核对实际代码、diff 和输入解析；不要求为预测位置创建空壳。' });
  }
  const missingSources = files.filter(f => (ctx.resolvedInputs || f.endsWith('.ets')) && !fs.existsSync(path.join(ctx.projectRoot, f)));
  if (missingSources.length > 0) {
    results.push({
      id: 'review_context_source_files',
      category: 'structure',
      description: 'Review 阶段需要 实际审查输入源码文件真实存在',
      severity: 'BLOCKER',
      status: 'FAIL',
      details: `${missingSources.length}/${files.length} 个实际审查源码文件不存在：\n${missingSources.slice(0, 20).map(f => `  - ${f}`).join('\n')}`,
      affected_files: missingSources,
      suggestion: '核对实际 diff 与源码读取结果；私有定位变化更新派生材料，真实源码缺失交 coding 修复。',
      failure_kind: 'missing_source_from_contracts',
      blocking_class: 'review_context',
    });
  }
  return results;
}

// --------------------------------------------------------------------------
// Structure Checks
// --------------------------------------------------------------------------

function checkRequiredChapters(ctx: CheckContext<'feature' | 'request'>, report: string): CheckResult[] {
  const expectedPairs = [
    ['审查范围'],
    ['审查方法', '审查维度'],
    ['问题清单'],
    ['问题统计'],
    ['修复建议', '修复建议摘要'],
    ['结论', '审查结论'],
  ];

  const headingTexts = extractHeadings(report).map(h => h.text);
  const missing: string[] = [];

  for (const alternatives of expectedPairs) {
    const found = headingTexts.some(t =>
      alternatives.some(alt => t.includes(alt)),
    );
    if (!found) missing.push(alternatives.join(' / '));
  }

  if (missing.length === 0) {
    return [{
      id: 'required_chapters', category: 'structure',
      description: ruleDesc(ctx, 'structure_checks', 'required_chapters'),
      severity: 'BLOCKER', status: 'PASS',
      details: `全部 ${expectedPairs.length} 个必需章节均存在。`,
    }];
  }
  return [{
    id: 'required_chapters', category: 'structure',
    description: ruleDesc(ctx, 'structure_checks', 'required_chapters'),
    severity: 'BLOCKER', status: 'FAIL',
    details: `缺少 ${missing.length} 个必需章节：${missing.join('、')}`,
    suggestion: '请补充缺失的审查报告章节。',
  }];
}

function checkIssueTableFormat(ctx: CheckContext<'feature' | 'request'>, report: string): CheckResult[] {
  const section = getSectionContent(report, '问题清单');
  if (!section) {
    return [{
      id: 'issue_table_format', category: 'structure',
      description: ruleDesc(ctx, 'structure_checks', 'issue_table_format'),
      severity: 'BLOCKER', status: 'FAIL',
      details: '未找到「问题清单」章节。',
    }];
  }

  const table = getIssueTable(report);
  if (!table) {
    const hasNoIssueIndicator = /无问题|暂无|无\s*$|问题数.*0|^$/i.test(section.trim());
    if (hasNoIssueIndicator || section.trim().length < 20) {
      return [{
        id: 'issue_table_format', category: 'structure',
        description: ruleDesc(ctx, 'structure_checks', 'issue_table_format'),
        severity: 'BLOCKER', status: 'PASS',
        details: '「问题清单」为空（无问题），表格格式检查跳过。',
      }];
    }
    return [{
      id: 'issue_table_format', category: 'structure',
      description: ruleDesc(ctx, 'structure_checks', 'issue_table_format'),
      severity: 'BLOCKER', status: 'FAIL',
      details: '「问题清单」中未找到 Markdown 表格。',
    }];
  }

  if (table.missing.length || table.conflicts.length) {
    return [{
      id: 'issue_table_format', category: 'structure',
      description: ruleDesc(ctx, 'structure_checks', 'issue_table_format'),
      severity: 'BLOCKER', status: 'FAIL',
      details: [table.missing.length ? `问题清单表格缺少列：${table.missing.join('、')}。实际表头：${table.headers.join('、')}` : '',
        table.conflicts.length ? `问题清单行无法唯一解析（编号重复或同义列冲突）：${table.conflicts.join('、')}` : ''].filter(Boolean).join('；'),
    }];
  }

  return [{
    id: 'issue_table_format', category: 'structure',
    description: ruleDesc(ctx, 'structure_checks', 'issue_table_format'),
    severity: 'BLOCKER', status: 'PASS',
    details: `问题清单表格包含 ${table.rows.length} 行，表头列齐全。`,
  }];
}

function checkSeverityValues(ctx: CheckContext<'feature' | 'request'>, report: string): CheckResult[] {
  const table = getIssueTable(report);
  if (!table) {
    return [{
      id: 'severity_values', category: 'structure',
      description: ruleDesc(ctx, 'structure_checks', 'severity_values'),
      severity: 'BLOCKER', status: 'SKIP',
      details: '问题清单无表格可分析。',
    }];
  }

  if (!table.columns.severity.length) {
    return [{
      id: 'severity_values', category: 'structure',
      description: ruleDesc(ctx, 'structure_checks', 'severity_values'),
      severity: 'BLOCKER', status: 'SKIP',
      details: '问题清单表格无"严重程度"列。',
    }];
  }

  const allowed = new Set(['BLOCKER', 'MAJOR', 'MINOR', 'INFO']);
  const values = table.rows.map(row => table.cells(row, 'severity')[0] ?? '');
  const invalid = values.filter(v => !allowed.has(v));

  if (invalid.length === 0) {
    return [{
      id: 'severity_values', category: 'structure',
      description: ruleDesc(ctx, 'structure_checks', 'severity_values'),
      severity: 'BLOCKER', status: 'PASS',
      details: `全部 ${values.length} 行的严重程度值合法。`,
    }];
  }
  return [{
    id: 'severity_values', category: 'structure',
    description: ruleDesc(ctx, 'structure_checks', 'severity_values'),
    severity: 'BLOCKER', status: 'FAIL',
    details: `${invalid.length} 个无效的严重程度值：${[...new Set(invalid)].join('、')}。允许值：BLOCKER/MAJOR/MINOR/INFO`,
  }];
}

function checkIssueCategoryValues(ctx: CheckContext<'feature' | 'request'>, report: string): CheckResult[] {
  const table = getIssueTable(report);
  if (!table) {
    return [{
      id: 'issue_category_values', category: 'structure',
      description: ruleDesc(ctx, 'structure_checks', 'issue_category_values'),
      severity: 'MAJOR', status: 'SKIP',
      details: '问题清单无表格可分析。',
    }];
  }

  if (!table.columns.classification.length) {
    return [{
      id: 'issue_category_values', category: 'structure',
      description: ruleDesc(ctx, 'structure_checks', 'issue_category_values'),
      severity: 'MAJOR', status: 'SKIP',
      details: '问题清单表格无"分类"列。',
    }];
  }

  const allowed = new Set([
    '分层违规', '接口不一致', '资源引用', '命名规范',
    '硬编码', '逻辑错误', '异常处理', '性能', '安全', '视觉保真', '其他',
  ]);

  const values = table.rows.map(row => table.cells(row, 'classification')[0] ?? '');
  const invalid = values.filter(v => !allowed.has(v));

  if (invalid.length === 0) {
    return [{
      id: 'issue_category_values', category: 'structure',
      description: ruleDesc(ctx, 'structure_checks', 'issue_category_values'),
      severity: 'MAJOR', status: 'PASS',
      details: `全部 ${values.length} 行的分类值合法。`,
    }];
  }
  return [{
    id: 'issue_category_values', category: 'structure',
    description: ruleDesc(ctx, 'structure_checks', 'issue_category_values'),
    severity: 'MAJOR', status: 'WARN',
    details: `${invalid.length} 个未定义的分类值：${[...new Set(invalid)].join('、')}。建议使用预定义类别。`,
  }];
}

function checkStatisticsSummary(ctx: CheckContext<'feature' | 'request'>, report: string): CheckResult[] {
  const section = getSectionContent(report, '问题统计');
  if (!section) {
    return [{
      id: 'statistics_summary', category: 'structure',
      description: ruleDesc(ctx, 'structure_checks', 'statistics_summary'),
      severity: 'MAJOR', status: 'FAIL',
      details: '未找到「问题统计」章节。',
    }];
  }

  const severityKeywords = ['BLOCKER', 'MAJOR', 'MINOR', 'INFO'];
  const found = severityKeywords.filter(kw => section.includes(kw));

  if (found.length < 3) {
    return [{
      id: 'statistics_summary', category: 'structure',
      description: ruleDesc(ctx, 'structure_checks', 'statistics_summary'),
      severity: 'MAJOR', status: 'FAIL',
      details: `「问题统计」中仅找到 ${found.length} 个严重程度关键字（${found.join('、')}），期望至少包含 BLOCKER/MAJOR/MINOR/INFO 的计数。`,
    }];
  }

  const table = getIssueTable(report);
  if (table) {
    if (table.columns.severity.length) {
      const counts: Record<string, number> = { BLOCKER: 0, MAJOR: 0, MINOR: 0, INFO: 0 };
      for (const row of table.rows) {
        const [sev] = table.cells(row, 'severity');
        if (sev in counts) counts[sev]++;
      }

      const mismatches: string[] = [];
      for (const [sev, count] of Object.entries(counts)) {
        const re = new RegExp(`${sev}[^\\d]*(\\d+)`, 'i');
        const match = section.match(re);
        if (!match) {
          const reReverse = new RegExp(`(\\d+)[^\\d]*${sev}`, 'i');
          const matchRev = section.match(reReverse);
          if (matchRev) {
            const reported = parseInt(matchRev[1], 10);
            if (reported !== count) {
              mismatches.push(`${sev}: 报告 ${reported}, 实际 ${count}`);
            }
          }
        } else {
          const reported = parseInt(match[1], 10);
          if (reported !== count) {
            mismatches.push(`${sev}: 报告 ${reported}, 实际 ${count}`);
          }
        }
      }

      if (mismatches.length > 0) {
        // plan 07a41ec6 T5：统计表是问题清单的派生值，由 checker 自动回写，不再让 agent 手工对账
        const rewritten = rewriteStatisticsTable(report, counts);
        if (rewritten && writeReviewReport(ctx, rewritten)) {
          return [{
            id: 'statistics_summary', category: 'structure',
            description: ruleDesc(ctx, 'structure_checks', 'statistics_summary'),
            severity: 'MAJOR', status: 'PASS',
            details:
              `问题统计表已由 harness 按问题清单自动回写（原不一致：${mismatches.join('；')}）：` +
              `BLOCKER ${counts.BLOCKER} / MAJOR ${counts.MAJOR} / MINOR ${counts.MINOR} / INFO ${counts.INFO} / 合计 ${table.rows.length}。`,
          }];
        }
        return [{
          id: 'statistics_summary', category: 'structure',
          description: ruleDesc(ctx, 'structure_checks', 'statistics_summary'),
          severity: 'MAJOR', status: 'WARN',
          details: `问题统计与问题清单计数不一致（自动回写失败，统计表形状无法定位）：\n${mismatches.map(m => `  - ${m}`).join('\n')}`,
          suggestion: '统计表须紧跟「问题统计」标题且为 Markdown 表格；修正形状后重跑，harness 会按问题清单自动回写数量。',
        }];
      }
    }
  }

  return [{
    id: 'statistics_summary', category: 'structure',
    description: ruleDesc(ctx, 'structure_checks', 'statistics_summary'),
    severity: 'MAJOR', status: 'PASS',
    details: `问题统计包含 ${found.join('、')} 的计数汇总。`,
  }];
}

/** plan 07a41ec6 T5：把「问题统计」标题后的第一张表替换为按问题清单重算的统计表；找不到表返回 null。 */
function rewriteStatisticsTable(report: string, counts: Record<string, number>): string | null {
  const lines = report.split('\n');
  const heading = lines.findIndex(l => /^#{1,6}\s/.test(l) && l.includes('问题统计'));
  if (heading < 0) return null;
  let start = -1;
  for (let i = heading + 1; i < lines.length; i += 1) {
    if (/^#{1,6}\s/.test(lines[i])) break;
    if (lines[i].trim().startsWith('|')) { start = i; break; }
  }
  if (start < 0) return null;
  let end = start;
  while (end < lines.length && lines[end].trim().startsWith('|')) end += 1;
  const total = counts.BLOCKER + counts.MAJOR + counts.MINOR + counts.INFO;
  const table = [
    '| 严重程度 | 数量 |',
    '|---------|------|',
    `| BLOCKER | ${counts.BLOCKER} |`,
    `| MAJOR | ${counts.MAJOR} |`,
    `| MINOR | ${counts.MINOR} |`,
    `| INFO | ${counts.INFO} |`,
    `| **合计** | **${total}** |`,
  ];
  lines.splice(start, end - start, ...table);
  return lines.join('\n');
}

function writeReviewReport(ctx: CheckContext<'feature' | 'request'>, content: string): boolean {
  try {
    if (ctx.subject === 'request') { fs.writeFileSync(ctx.request.inputs.review_report, content, 'utf8'); return true; }
    const resolved = resolveFeatureArtifact(ctx.projectRoot, ctx.feature, 'review-report.md');
    const target = resolved.exists ? resolved.actualPath : resolved.canonicalPath;
    fs.writeFileSync(target, content, 'utf-8');
    return true;
  } catch {
    return false;
  }
}

/**
 * plan 07a41ec6 T5：引用与计数 lint（只提示，不作语义证明）。
 *   · `path:line` / `path:line-line` 引用：文件须存在、行号须在范围内（宿主 2026-09-02 回归 11 组行号漂移）；
 *   · 计数自洽：问题清单行数 vs 统计表合计 vs 正文"共 N 条"。
 * 新报告优先引用「文件 + symbol」；行号需要时由 renderer 生成。
 */
function checkReviewReferenceLint(ctx: CheckContext<'feature' | 'request'>, report: string): CheckResult[] {
  const id = 'review_reference_lint';
  const description = 'review 报告引用新鲜度与计数自洽（WARN 提示：path:line 存在/范围、问题数三方一致）';
  const findings: string[] = [];
  const refRe = /([A-Za-z0-9_][A-Za-z0-9_./\\-]*\.(?:ets|ts|tsx|js|mjs|json5|json|md|yaml|yml|py|java|kt|swift)):(\d+)(?:-(\d+))?/g;
  const seen = new Set<string>();
  const lineCountCache = new Map<string, number | null>();
  const lineCountOf = (abs: string): number | null => {
    if (lineCountCache.has(abs)) return lineCountCache.get(abs)!;
    let n: number | null = null;
    try {
      const bound = ctx.subject === 'request' ? ctx.request.sourceContents.find(file => path.resolve(ctx.projectRoot, file.path) === abs) : undefined;
      if (bound) n = bound.content.split('\n').length;
      else if (fs.existsSync(abs) && fs.statSync(abs).isFile()) n = fs.readFileSync(abs, 'utf-8').split('\n').length;
    } catch { n = null; }
    lineCountCache.set(abs, n);
    return n;
  };
  let m: RegExpExecArray | null;
  while ((m = refRe.exec(report)) !== null) {
    const raw = m[0];
    if (seen.has(raw)) continue;
    seen.add(raw);
    const rel = m[1].replace(/\\/g, '/');
    const line = Number(m[2]);
    const lineEnd = m[3] ? Number(m[3]) : line;
    const abs = path.resolve(ctx.projectRoot, rel);
    const count = lineCountOf(abs);
    if (count === null) {
      findings.push(`${raw}：文件不存在（相对仓根解析）`);
    } else if (lineEnd > count) {
      findings.push(`${raw}：行号超出范围（文件共 ${count} 行）`);
    }
  }
  const table = getIssueTable(report);
  const issueRows = table ? table.rows.filter(r => /CR-\d+/i.test(r[0] ?? '')).length : null;
  const stats = getSectionContent(report, '问题统计') ?? '';
  const totalMatch = /合计[^\d\n]*?(\d+)/.exec(stats);
  const statsTotal = totalMatch ? Number(totalMatch[1]) : null;
  if (issueRows !== null && statsTotal !== null && issueRows !== statsTotal) {
    findings.push(`计数不一致：问题清单 ${issueRows} 条，问题统计合计 ${statsTotal}`);
  }
  const proseSections = [getSectionContent(report, '结论'), getSectionContent(report, '修复建议摘要')].filter((s): s is string => typeof s === 'string');
  for (const sec of proseSections) {
    const pm = /共\s*(\d+)\s*(?:条|个)\s*(?:问题|缺陷|项)/.exec(sec);
    if (pm && issueRows !== null && Number(pm[1]) !== issueRows) {
      findings.push(`计数不一致：正文"共 ${pm[1]} 条"，问题清单 ${issueRows} 条`);
    }
  }
  if (findings.length === 0) {
    return [{ id, category: 'structure', description, severity: 'MAJOR', status: 'PASS', details: `引用 ${seen.size} 处均可定位；计数自洽。` }];
  }
  return [{
    id, category: 'structure', description, severity: 'MAJOR', status: 'WARN',
    details: `${findings.length} 处提示：\n${findings.slice(0, 20).map(f => `  - ${f}`).join('\n')}`,
    suggestion: '这些是确定性提示，不构成语义证明：刷新失效的 path:line（优先改为「文件 + symbol」引用），并让计数以问题清单为准（统计表已由 harness 回写）。',
  }];
}

function checkScopeDeclaration(ctx: CheckContext, report: string): CheckResult[] {
  const section = getSectionContent(report, '审查范围');
  if (!section) {
    return [{
      id: 'scope_declaration', category: 'structure',
      description: ruleDesc(ctx, 'structure_checks', 'scope_declaration'),
      severity: 'MAJOR', status: 'FAIL',
      details: '未找到「审查范围」章节。',
    }];
  }

  const hasModuleRef = /模块|Module/i.test(section);
  const hasFileRef = /文件|\.ets|file/i.test(section);
  const hasTables = extractTables(section).length > 0;
  const hasList = /^[\s]*[-*]\s+/m.test(section);

  if (hasModuleRef || hasFileRef || hasTables || hasList) {
    return [{
      id: 'scope_declaration', category: 'structure',
      description: ruleDesc(ctx, 'structure_checks', 'scope_declaration'),
      severity: 'MAJOR', status: 'PASS',
      details: '审查范围包含模块或文件列表信息。',
    }];
  }
  return [{
    id: 'scope_declaration', category: 'structure',
    description: ruleDesc(ctx, 'structure_checks', 'scope_declaration'),
    severity: 'MAJOR', status: 'WARN',
    details: '「审查范围」未明确列出模块列表或文件范围。',
    suggestion: '请在审查范围中明确列出本次审查涉及的模块和文件。',
  }];
}

export function checkConclusionWithVerdict(ctx: CheckContext<'feature' | 'request'>, report: string): CheckResult[] {
  const affected_files = [ctx.subject === 'request' ? ctx.request.inputs.review_report : relFeatureArtifact(ctx.projectRoot, ctx.feature, 'review-report.md')];
  const declaration = extractReviewVerdict(report);
  if (!declaration.sectionFound) {
    return [{
      id: 'conclusion_with_verdict', category: 'structure',
      description: ruleDesc(ctx, 'structure_checks', 'conclusion_with_verdict'),
      severity: 'BLOCKER', status: 'FAIL',
      details: '未找到「结论」或「审查结论」章节。', affected_files,
    }];
  }

  // 声明式提取：锚定「审查结论:」声明行 + 最长优先，杜绝 '通过'⊂'不通过' 子串误读
  // 与「判定依据/下一步建议」枚举裁决词造成的整段污染。
  const foundVerdict = declaration.verdict;

  if (!foundVerdict) {
    return [{
      id: 'conclusion_with_verdict', category: 'structure',
      description: ruleDesc(ctx, 'structure_checks', 'conclusion_with_verdict'),
      severity: 'BLOCKER', status: 'FAIL',
      details: '「结论」中未找到可机读的审查结论声明行。', affected_files,
      suggestion: '请在结论中写出明确的声明行，例如 `**审查结论**: 不通过`（裁决词须紧邻在"审查结论:"之后）。',
    }];
  }

  const required = openReviewIssues(report);
  if (foundVerdict === '不通过' && !required.length) {
    return [{ id: 'conclusion_with_verdict', category: 'structure', description: ruleDesc(ctx, 'structure_checks', 'conclusion_with_verdict'),
      severity: 'BLOCKER', status: 'FAIL', affected_files, blocking_class: 'review_context',
      details: '审查明确给出不通过，但当前问题表没有可继续处置的必修发现。',
      suggestion: '由原独立 Review 核对当前证据，定位仍未处置的具体问题，或说明原问题为何已经闭合并更新结论。' }];
  }

  return [{
    id: 'conclusion_with_verdict', category: 'structure',
    description: ruleDesc(ctx, 'structure_checks', 'conclusion_with_verdict'),
    severity: 'BLOCKER', status: 'PASS',
    details: `审查声明：${foundVerdict}。未关闭的必修发现沿问题表逐项处置。`, affected_files,
  }];
}

function checkMetadataHeader(ctx: CheckContext<'feature' | 'request'>, report: string): CheckResult[] {
  const metadata = extractMetadata(report);
  const required = ['模块标识', '审查日期', '审查版本', '保证等级'];
  const missing = required.filter(f => !metadata[f]);

  if (missing.length === 0) {
    return [{
      id: 'metadata_header', category: 'structure',
      description: ruleDesc(ctx, 'structure_checks', 'metadata_header'),
      severity: 'MINOR', status: 'PASS',
      details: `元数据齐全：${Object.keys(metadata).join('、')}`,
    }];
  }
  return [{
    id: 'metadata_header', category: 'structure',
    description: ruleDesc(ctx, 'structure_checks', 'metadata_header'),
    severity: 'MINOR', status: 'WARN',
    details: `元数据缺少字段：${missing.join('、')}`,
  }];
}

// --------------------------------------------------------------------------
// Traceability Checks
// --------------------------------------------------------------------------

function checkIssueToFile(ctx: CheckContext<'feature' | 'request'>, report: string): CheckResult[] {
  const table = getIssueTable(report);
  if (!table) {
    return [{
      id: 'issue_to_file', category: 'traceability',
      description: ruleDesc(ctx, 'traceability_checks', 'issue_to_file'),
      severity: 'BLOCKER', status: 'SKIP',
      details: '问题清单无表格可分析。',
    }];
  }

  if (!table.columns.files.length) {
    return [{
      id: 'issue_to_file', category: 'traceability',
      description: ruleDesc(ctx, 'traceability_checks', 'issue_to_file'),
      severity: 'BLOCKER', status: 'SKIP',
      details: '问题清单表格无"涉及文件"列。',
    }];
  }

  const allFiles = new Set<string>();
  for (const row of table.rows) {
    table.cells(row, 'files').join(',').split(/[,，、\n]/)
      .map(file => file.replace(/`/g, '').trim().replace(/:\d+(?:-\d+)?$/, ''))
      .filter(file => file && file !== '-')
      .forEach(file => allFiles.add(file));
  }

  if (allFiles.size === 0) {
    return [{
      id: 'issue_to_file', category: 'traceability',
      description: ruleDesc(ctx, 'traceability_checks', 'issue_to_file'),
      severity: 'BLOCKER', status: 'SKIP',
      details: '问题清单中无可解析的文件路径。',
      ...(table.rows.length === 0 ? { structured: { applicability: 'not_applicable' } } : {}),
    }];
  }

  const missing: string[] = [];
  const invalid: string[] = [];
  for (const filePath of allFiles) {
    try {
      const fullPath = realProjectPath(ctx.projectRoot, filePath, 'review issue file');
      const bound = ctx.subject === 'request' && ctx.request.sourceContents.some(file =>
        path.resolve(ctx.projectRoot, file.path) === path.resolve(ctx.projectRoot, filePath));
      if (!bound && (!fs.existsSync(fullPath) || !fs.statSync(fullPath).isFile())) missing.push(filePath);
    } catch (error) {
      missing.push(filePath);
      invalid.push(`${filePath}：${(error as Error).message}`);
    }
  }

  if (missing.length === 0) {
    return [{
      id: 'issue_to_file', category: 'traceability',
      description: ruleDesc(ctx, 'traceability_checks', 'issue_to_file'),
      severity: 'BLOCKER', status: 'PASS',
      details: `问题清单中引用的全部 ${allFiles.size} 个文件均存在。`,
    }];
  }

  return [{
    id: 'issue_to_file', category: 'traceability',
    description: ruleDesc(ctx, 'traceability_checks', 'issue_to_file'),
    severity: 'BLOCKER', status: 'FAIL',
    details: `${missing.length}/${allFiles.size} 个引用文件不存在或路径无效：\n${missing.slice(0, 10).map(f => `  - ${f}`).join('\n')}${missing.length > 10 ? `\n  ... 还有 ${missing.length - 10} 个` : ''}${invalid.length ? '\n' + invalid.slice(0, 10).join('\n') : ''}`,
    affected_files: [ctx.subject === 'request' ? ctx.request.inputs.review_report : relFeatureArtifact(ctx.projectRoot, ctx.feature, 'review-report.md')],
    suggestion: '请确认问题清单中的文件路径是否正确。',
  }];
}

function checkIssueToCodingRule(ctx: CheckContext<'feature' | 'request'>, report: string): CheckResult[] {
  const table = getIssueTable(report);
  if (!table) {
    return [{
      id: 'issue_to_coding_rule', category: 'traceability',
      description: ruleDesc(ctx, 'traceability_checks', 'issue_to_coding_rule'),
      severity: 'MINOR', status: 'SKIP',
      details: '问题清单无表格可分析。',
    }];
  }

  if (!table.columns.classification.length) {
    return [{
      id: 'issue_to_coding_rule', category: 'traceability',
      description: ruleDesc(ctx, 'traceability_checks', 'issue_to_coding_rule'),
      severity: 'MINOR', status: 'SKIP',
      details: '问题清单表格无"分类"列。',
    }];
  }

  const categoryToRule: Record<string, string> = {
    '分层违规': 'layer_compliance / inter_module_dependency',
    '接口不一致': 'interface_signature_consistency',
    // resource_integrity 已退役：资源引用类问题的机器依据=真实构建（coding_compile）
    '资源引用': 'coding_compile',
    '命名规范': 'naming_conventions',
    '硬编码': 'no_hardcoded_strings',
    '逻辑错误': 'business_logic_correctness',
    '异常处理': 'error_handling_completeness',
  };

  const categories = table.rows.flatMap(row => table.cells(row, 'classification'));
  const traceable = categories.filter(c => c in categoryToRule);
  const total = categories.filter(c => c !== '视觉保真').length;

  if (total === 0) {
    return [{
      id: 'issue_to_coding_rule', category: 'traceability',
      description: ruleDesc(ctx, 'traceability_checks', 'issue_to_coding_rule'),
      severity: 'MINOR', status: 'SKIP',
      details: categories.length ? '视觉保真分类消费保真严格度，不强求 coding-rules 映射。' : '问题清单无分类数据。',
    }];
  }

  const ratio = traceable.length / total;
  if (ratio >= 0.7) {
    return [{
      id: 'issue_to_coding_rule', category: 'traceability',
      description: ruleDesc(ctx, 'traceability_checks', 'issue_to_coding_rule'),
      severity: 'MINOR', status: 'PASS',
      details: `${traceable.length}/${total} (${(ratio * 100).toFixed(0)}%) 条问题的分类可追溯到 coding-rules.yaml。`,
    }];
  }

  return [{
    id: 'issue_to_coding_rule', category: 'traceability',
    description: ruleDesc(ctx, 'traceability_checks', 'issue_to_coding_rule'),
    severity: 'MINOR', status: 'WARN',
    details: `仅 ${traceable.length}/${total} (${(ratio * 100).toFixed(0)}%) 条问题可追溯到 coding-rules.yaml。`,
    suggestion: '建议使用预定义分类以增强问题到规约的追溯性。',
  }];
}

function checkReviewScopeToDesign(ctx: CheckContext<'feature' | 'request'>, report: string): CheckResult[] {
  if (ctx.resolvedInputs) {
    const contracts = ctx.subject === 'request' ? new SpecLoader(ctx.projectRoot, undefined, undefined, ctx.frameworkRoot).loadRequestArtifacts(ctx.resolvedInputs).contracts : ctx.featureSpec.contracts;
    if (!contracts) return [];
    const originals = ctx.subject === 'feature' ? readImplementationReviewChanges(ctx.projectRoot, ctx.feature,
      { frameworkRoot: ctx.frameworkRoot, resolvedInputs: ctx.resolvedInputs, preimagesOnly: true })?.preimages ?? [] : [];
    const targets = [...new Set([...reviewTargetFiles(ctx), ...originals.map(entry => entry.path)])];
    const covered = new Set(coveredReviewPaths(report, targets));
    const missing = targets.filter(file => !covered.has(file));
    return [{ id: 'review_scope_to_design', category: 'traceability', severity: 'BLOCKER', status: missing.length ? 'FAIL' : 'PASS', description: '审查范围覆盖实际施工输入', details: missing.length ? missing.join('\n') : `已覆盖 ${targets.length} 个实际目标；契约与蓝图语义由独立审查逐项对照。`, ...(missing.length ? { suggestion: '读取并审查绑定契约的目标文件，在报告中列明实际覆盖范围。' } : {}) }];
  }
  if (ctx.subject === 'request') return [];
  const design = loadDesign(ctx);
  if (!design) {
    return [{
      id: 'review_scope_to_design', category: 'traceability',
      description: ruleDesc(ctx, 'traceability_checks', 'review_scope_to_design'),
      severity: 'MAJOR', status: 'SKIP',
      details: `plan.md 不存在，无法验证审查范围与plan 文档的一致性。`,
    }];
  }

  const scopeSection = getSectionContent(report, '审查范围');
  if (!scopeSection) {
    return [{
      id: 'review_scope_to_design', category: 'traceability',
      description: ruleDesc(ctx, 'traceability_checks', 'review_scope_to_design'),
      severity: 'MAJOR', status: 'SKIP',
      details: '审查报告无「审查范围」章节。',
    }];
  }

  const allDesignTables = extractTables(design);
  const changeTable = allDesignTables.find(t => {
    const hasModule = t.headers.some(h => h.includes('模块') || h.toLowerCase().includes('module'));
    const hasChangeType = t.headers.some(h => h.includes('变更类型'));
    return hasModule && hasChangeType;
  });

  if (!changeTable) {
    return [{
      id: 'review_scope_to_design', category: 'traceability',
      description: ruleDesc(ctx, 'traceability_checks', 'review_scope_to_design'),
      severity: 'MAJOR', status: 'SKIP',
      details: 'plan.md 中未找到模块变更摘要表。',
    }];
  }

  const moduleCol = changeTable.headers.findIndex(h =>
    h.includes('模块') || h.toLowerCase().includes('module'),
  );
  const designModules = changeTable.rows
    .map(r => (r[moduleCol] || '').trim())
    .filter(Boolean);

  const uncovered = designModules.filter(m => !scopeSection.includes(m));

  if (uncovered.length === 0) {
    return [{
      id: 'review_scope_to_design', category: 'traceability',
      description: ruleDesc(ctx, 'traceability_checks', 'review_scope_to_design'),
      severity: 'MAJOR', status: 'PASS',
      details: `审查范围覆盖了 plan.md 中全部 ${designModules.length} 个模块。`,
    }];
  }

  return [{
    id: 'review_scope_to_design', category: 'traceability',
    description: ruleDesc(ctx, 'traceability_checks', 'review_scope_to_design'),
    severity: 'MAJOR', status: 'WARN',
    details: `${uncovered.length}/${designModules.length} 个 plan.md 模块未在审查范围中提及：${uncovered.join('、')}`,
    suggestion: '请确认审查范围是否应覆盖 plan.md 中的所有模块。',
  }];
}

export function checkRequestAcceptanceReview(ctx: Pick<CheckContext<'request'>, 'projectRoot' | 'frameworkRoot' | 'request' | 'resolvedInputs'>,
  report: string): CheckResult[] {
  if (!ctx.request.blueprint) return [];
  const artifacts = new SpecLoader(ctx.projectRoot, undefined, undefined, ctx.frameworkRoot).loadRequestArtifacts(ctx.resolvedInputs!);
  const ids = [...new Set([...ctx.request.blueprint.acceptance_ids, ...(artifacts.acceptance?.boundaries ?? []).map(item => item.id),
    ...(artifacts.acceptance?.performance ?? []).map(item => item.id)])];
  const current = new Set([...(artifacts.acceptance?.criteria ?? []), ...(artifacts.acceptance?.boundaries ?? []),
    ...(artifacts.acceptance?.performance ?? [])].map(item => item.id));
  const inputs = [ctx.request.requested_result, ...(ctx.request.intake_context?.user_messages ?? []).map(message => message.text),
    ...(ctx.request.requirement_sources ?? []).map(file => resolveCurrentScopeSource(ctx.projectRoot, file).bytes.toString('utf8'))];
  const normalize = (text: string) => text.trim().replace(/^[`“「"]|[`”」"]$/g, '').replace(/\s+/g, ' ');
  const sources = inputs.map(normalize);
  const section = getSectionContent(report, '原请求验收对照') ?? '';
  const table = extractTables(section).find(item => ['验收项', '原用户依据', '当前承诺', '结论', '差异'].every(key => item.headers.includes(key)));
  const problems = ids.flatMap(id => {
    const matching = table?.rows.filter(row => normalize(row[table.headers.indexOf('验收项')] ?? '') === id) ?? [];
    if (matching.length !== 1 || !table) return [`${id} 缺少一条对照原用户请求的审查结论`];
    const row = matching[0];
    const quote = normalize(row[table.headers.indexOf('原用户依据')] ?? '');
    const verdict = normalize(row[table.headers.indexOf('结论')] ?? '');
    const detail = normalize(row[table.headers.indexOf('差异')] ?? '');
    if (quote.length < 2 || !sources.some(text => checkRequirementQuote(quote, text) === 'ok')) return [`${id} 引用与原用户请求或已绑定需求不符：${quote}`];
    if (!current.has(id) || verdict !== '保持') return [`${id} 原用户依据「${quote}」：${detail || '当前蓝图缺失该验收或未核实承诺完整'}`];
    if (!normalize(row[table.headers.indexOf('当前承诺')] ?? '')) return [`${id} 尚未记录当前条件、预期或验收层级`];
    return [];
  });
  return [{ id: 'review_scope_to_design', category: 'traceability', severity: 'BLOCKER',
    status: problems.length ? 'FAIL' : 'PASS', description: '专项审查逐项对照原用户请求',
    details: problems.length ? problems.join('\n') : `已核对 ${ids.join('、')} 的原用户依据和当前验收。`,
    ...(problems.length ? { suggestion: '恢复原用户要求的条件、预期行为和验收层级，再由本请求的审查责任方复核当前版本。' } : {}) }];
}

// --------------------------------------------------------------------------
// Main Checker
// --------------------------------------------------------------------------

/** 惯例只解析标题和 gate 两字段；contracts 只消费 SpecLoader 的归一化结果。 */
export function checkConventionsCoverage(ctx: CheckContext<'feature' | 'request'>, report: string): CheckResult[] {
  const id = 'conventions_coverage';
  const contracts = ctx.subject === 'request' ? new SpecLoader(ctx.projectRoot, undefined, undefined, ctx.frameworkRoot).loadRequestArtifacts(ctx.resolvedInputs).contracts : ctx.featureSpec.contracts;
  const declared = contracts?.conventions_applied ?? [];
  const assetPath = conventionsPath(ctx.projectRoot);
  const cuRef = contracts?.change_unit?.change_unit_ref;
  const blueprintReferences = (): string[] => {
    if (!cuRef) return [];
    const cu = asChangeUnitArtifact(resolveChangeUnitRef(ctx.projectRoot, cuRef).changeUnit);
    const ref = cu.component_blueprint_ref;
    const bound = resolveComponentBlueprintRefFromLoaded(loadCanonicalBlueprint(ctx.projectRoot, ref.blueprint_id), ref);
    return blueprintConventionReferences(bound.blueprint, ctx.projectRoot);
  };
  const result = (status: CheckResult['status'], details: string): CheckResult[] => [{
    id, category: 'traceability', severity: 'MAJOR', status,
    description: ruleDesc(ctx, 'traceability_checks', id), details,
    affected_files: [relConventions(ctx.projectRoot), ctx.subject === 'request' ? path.relative(ctx.projectRoot, ctx.request.inputs.review_report) : relFeatureArtifact(ctx.projectRoot, ctx.feature, 'review-report.md')],
    ...(ctx.subject === 'request' && status === 'SKIP' ? { structured: { applicability: 'not_applicable' } } : {}),
    ...(status === 'FAIL' ? { suggestion: '按 details 补齐惯例覆盖台账或回 plan 修正 conventions_applied；不要复制 gate 判定结果。' } : {}),
  }];
  if (!fs.existsSync(assetPath)) {
    try {
      const references = blueprintReferences();
      if (references.length) return result('FAIL', `蓝图已采用惯例，但配置文件不存在：${references.join('、')}`);
    } catch { /* The design reference check reports an unresolvable CU binding. */ }
    return result(declared.length ? 'FAIL' : 'SKIP', declared.length
      ? 'conventions_applied 非空，但惯例真源文件不存在。'
      : '惯例文件不存在且无声明；本工程未启用惯例核对。');
  }
  let text: string;
  try { text = fs.readFileSync(assetPath, 'utf8'); }
  catch { return result('FAIL', '惯例文件存在但不可读取。'); }
  const errors: string[] = [];
  const headings = extractHeadings(text).filter(heading => heading.level === 2);
  const lines = text.split(/\r?\n/);
  const cards = headings.map((heading, index) => ({
    id: heading.text,
    body: lines.slice(heading.lineNumber, headings[index + 1]?.lineNumber ? headings[index + 1].lineNumber - 1 : lines.length).join('\n'),
  }));
  const ledgerHeadings = extractHeadings(report).filter(heading => heading.text.includes('工程惯例覆盖台账'));
  if (ledgerHeadings.length !== 1) errors.push('须恰有一个「工程惯例覆盖台账」章节。');
  const tables = extractTables(getSectionContent(report, '工程惯例覆盖台账') ?? '');
  const ledger: Array<{ id: string; verdict: string; basis: string }> = [];
  for (const table of tables) {
    const idCol = table.headers.findIndex(header => /^(惯例\s*)?id$/i.test(header.trim()));
    const verdictCol = table.headers.findIndex(header => header === '判定');
    const basisCol = table.headers.findIndex(header => header === '依据');
    if ([idCol, verdictCol, basisCol].some(index => index < 0)) {
      errors.push('台账表头必须包含「惯例 id / 判定 / 依据」。');
      continue;
    }
    for (const row of table.rows) ledger.push({ id: (row[idCol] ?? '').replace(/`/g, '').trim(), verdict: (row[verdictCol] ?? '').trim(), basis: (row[basisCol] ?? '').trim() });
  }
  for (const [side, ids] of [
    ['惯例标题', cards.map(card => card.id)],
    ['覆盖台账', ledger.map(row => row.id)],
    ['conventions_applied', declared.map(entry => entry.id)],
  ] as Array<[string, string[]]>) {
    if (new Set(ids).size !== ids.length) errors.push(`${side} id 重复。`);
  }
  const cardIds = new Set(cards.map(card => card.id));
  const ledgerIds = new Set(ledger.map(row => row.id));
  if (cardIds.size !== ledgerIds.size || [...cardIds].some(cardId => !ledgerIds.has(cardId))) errors.push('台账 id 集合必须与惯例标题 id 集合精确相等。');
  const verdicts = ['PASS', 'VIOLATION', 'GATE_DELEGATED', 'NOT_APPLICABLE', 'NOT_ASSESSED'];
  const issueRows = getIssueTable(report)?.rows ?? [];
  for (const row of ledger) {
    if (!verdicts.includes(row.verdict)) errors.push(`${row.id} 判定值非法：${row.verdict}`);
    if (!row.basis) errors.push(`${row.id} 缺一句依据。`);
    const escaped = row.id.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
    const ref = new RegExp(`(^|[^A-Za-z0-9_-])${escaped}($|[^A-Za-z0-9_-])`);
    if (row.verdict === 'VIOLATION' && !issueRows.some(issueRow => ref.test(issueRow.join(' ')))) errors.push(`${row.id} VIOLATION 未在问题清单引用该 id。`);
  }
  const loader = new SpecLoader(ctx.projectRoot, undefined, undefined, ctx.frameworkRoot);
  for (const card of cards) {
    const enforcement = [...card.body.matchAll(/^enforcement:\s*(.*?)\s*$/gm)];
    const refs = [...card.body.matchAll(/^gate_ref:\s*(.*?)\s*$/gm)];
    const gate = enforcement.length === 1 && enforcement[0][1] === 'gate';
    if (enforcement.length && !gate) errors.push(`${card.id} enforcement 仅允许 gate，review 卡不应携带机器字段。`);
    if (gate ? refs.length !== 1 : refs.length > 0) errors.push(`${card.id} gate_ref 必须且只能出现在 gate 卡中。`);
    if (gate && refs.length === 1) {
      const match = refs[0][1].match(/^([a-z][a-z0-9_-]*)\/([A-Za-z0-9_-]+)$/);
      try {
        if (!match) throw new Error('格式应为 phase/rule_id');
        const rules = loadPhaseRuleWithOverlays(match[1], loader.loadPhaseRule(match[1]), ctx.resolvedProfile);
        if (![rules.structure_checks, rules.semantic_checks, rules.traceability_checks].some(section => Object.prototype.hasOwnProperty.call(section ?? {}, match[2]))) throw new Error('resolved phase rules 中不存在该规则');
      } catch (error) { errors.push(`${card.id} gate_ref 无效：${refs[0][1]}（${(error as Error).message}）`); }
    }
    const row = ledger.find(entry => entry.id === card.id);
    if (row && (row.verdict === 'GATE_DELEGATED') !== gate) errors.push(`${card.id} GATE_DELEGATED 与 gate 卡必须双向对应。`);
  }
  const targets = ctx.subject === 'request' ? ctx.request.targets.files : contracts?.files ?? [];
  for (const entry of declared) {
    if (!cardIds.has(entry.id)) errors.push(`conventions_applied 引用不存在的惯例：${entry.id}`);
    for (const location of entry.planned_locations) {
      if (!targets.some(file => file === location || file.startsWith(`${location}/`))) errors.push(`${entry.id} planned_location 未命中目标文件集合：${location}`);
    }
  }
  if (cuRef) {
    try {
      const covered = new Set([...declared.map(entry => entry.id), ...ledger.filter(row => row.verdict === 'NOT_APPLICABLE').map(row => row.id)]);
      for (const sourceRef of blueprintReferences()) {
        const prefix = `${relConventions(ctx.projectRoot)}#`;
        if (!sourceRef.startsWith(prefix) || !cardIds.has(sourceRef.slice(prefix.length))) errors.push(`蓝图惯例来源不在当前真源中：${sourceRef}`);
        else if (!covered.has(sourceRef.slice(prefix.length))) errors.push(`蓝图惯例未被 CU 声明且未判 NOT_APPLICABLE：${sourceRef.slice(prefix.length)}`);
      }
    } catch (error) { errors.push(`无法核对所引蓝图惯例：${(error as Error).message}`); }
  }
  return result(errors.length ? 'FAIL' : 'PASS', errors.length ? errors.join('\n') : `全部 ${cards.length} 条惯例覆盖与声明一致；gate 仅验证引用存在性。`);
}


const checker: PhaseChecker = {
  phase: 'review',
  subjects: ['request'],

  async check(ctx: CheckContext<'feature' | 'request'>): Promise<CheckResult[]> {
    if (ctx.subject !== 'request') throw new Error('review requires a named request');
    let report = loadReviewReport(ctx);
    if (!report) return [{ id: 'review_report_exists', category: 'structure', severity: 'BLOCKER', status: 'FAIL', description: '专项审查报告缺失', details: ctx.request.inputs.review_report, suggestion: '完成真实审查并写入本次 review_report，再运行同一请求。' }];
    const results = [...checkRequiredChapters(ctx, report), ...checkIssueTableFormat(ctx, report), ...checkSeverityValues(ctx, report), ...checkIssueCategoryValues(ctx, report), ...checkStatisticsSummary(ctx, report)];
    ctx.resolvedInputs = resolveRequestInputs(ctx.projectRoot, ctx.frameworkRoot, ctx.request);
    report = fs.readFileSync(ctx.request.inputs.review_report, 'utf8');
    const issueChecks = [...checkIssueToFile(ctx, report), ...checkIssueToCodingRule(ctx, report)];
    if (!getIssueTable(report) && !results.some(check => check.id === 'issue_table_format' && check.status === 'FAIL')) for (const check of [...results, ...issueChecks]) if (check.status === 'SKIP') check.structured = { applicability: 'not_applicable' };
    results.push(...checkReviewReferenceLint(ctx, report), ...checkConclusionWithVerdict(ctx, report), ...checkMetadataHeader(ctx, report), ...issueChecks,
      ...executeCheck(ctx, () => checkRequiredReviewFindings(ctx, report), 'review_required_findings'));
    const scope = getSectionContent(report, '审查范围') ?? '';
    const missing = ctx.request.targets.files.filter(file => !scope.includes(file));
    if (missing.length) results.push({ id: 'review_request_scope', category: 'traceability', severity: 'BLOCKER', status: 'FAIL', description: '审查范围未覆盖请求目标', details: missing.join(', '), suggestion: '按本次目标与基线审查全部指定文件，并在范围中列出真实目标。' });
    results.push(...checkReviewScopeToDesign(ctx, report), ...checkRequestAcceptanceReview(ctx, report), ...checkConventionsCoverage(ctx, report));
    return results;
  },
};

/** Every open mandatory issue blocks progress on its own row identity. */
export function checkRequiredReviewFindings(ctx: CheckContext<'feature' | 'request'>, report: string): CheckResult[] {
  const rows = openReviewIssues(report);
  return rows.map(row => ({
    id: row.id, source: 'review_required_findings', category: 'semantic', description: `当前 Review 发现 ${row.id}`,
    severity: 'BLOCKER', status: 'FAIL', blocking_class: 'review_context',
    details: [row.evidence, row.summary].filter(Boolean).join('；'), affected_files: row.files,
    suggestion: `由原独立 Review 核对 ${row.id} 涉及的文件和当前证据。确认成立后交修复对象的责任方落实问题表中的建议，再复核同一触发。`,
  }));
}

export default checker;

/** 测试接缝（plan 07a41ec6 T5）：统计表自动回写与引用 lint 的直接入口。 */
export const __testing_checkStatisticsSummary = checkStatisticsSummary;
export const __testing_checkReviewReferenceLint = checkReviewReferenceLint;
