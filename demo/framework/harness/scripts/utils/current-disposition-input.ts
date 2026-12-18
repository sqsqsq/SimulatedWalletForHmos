import * as fs from 'fs';
import * as path from 'path';
import type { DispositionCheck, CurrentDispositionInput } from './check-disposition';
import { isRequiredCheckGap } from './check-disposition';
import { stableAddressIndex } from './blueprint-addressing';
import { asRecord, type BlueprintIssue, type BlueprintRecord } from './component-blueprint-model';
import { isIndependentQuestioningIssue } from './blueprint-questioning';
import { nativeCompileDiagnosticRefs } from './goal-failure-classifier';

export interface CurrentRequestDispositionOptions {
  endpoint: 'request';
  projectRoot: string;
  frameworkRoot?: string;
  request: import('./capability-resolution-entry-input').PreparedRequest;
  checks?: readonly DispositionCheck[];
  summary?: { verdict?: string };
}

export interface CurrentDesignDispositionOptions {
  endpoint: 'design'; projectRoot: string; blueprintPath: string; blueprint: BlueprintRecord | undefined;
  blueprintIssues: readonly BlueprintIssue[]; questioningResult?: BlueprintRecord; questioningFindings?: readonly BlueprintRecord[]; phase?: string;
  checks?: readonly DispositionCheck[];
  providerState?: 'available' | 'unavailable' | 'unknown';
}

function blueprintIssueReferences(blueprint: BlueprintRecord | undefined, location: string): string[] {
  if (!blueprint || typeof blueprint.blueprint_id !== 'string') return [];
  try {
    const index = stableAddressIndex(blueprint);
    const pieces = location.replace(/^\$\.?/, '').replace(/\[(\d+)\]/g, '.$1').split('.').filter(Boolean);
    let current: unknown = blueprint, anchor: string | undefined;
    for (const part of pieces) {
      if (!current || typeof current !== 'object') break;
      const address = [...index].find(([, value]) => value === current)?.[0];
      if (address) anchor = address;
      const scope = asRecord(current)?.scope_ref;
      if (typeof scope === 'string' && /^(?:view|relation|flow|app_lens|terminology):/.test(scope)) anchor = scope;
      current = (current as Record<string, unknown>)[part];
    }
    if (anchor && anchor !== `blueprint:${blueprint.blueprint_id}`) return [`${blueprint.blueprint_id}/${anchor}#${pieces.at(-1) ?? '$'}`];
    return /\[\d+\]/.test(location) ? [] : [`blueprint:${blueprint.blueprint_id}#${location}`];
  } catch { return []; }
}

export function readCurrentDispositionInput(opts: CurrentRequestDispositionOptions | CurrentDesignDispositionOptions): CurrentDispositionInput {
  if ('blueprintIssues' in opts) {
    const phase = opts.phase ?? 'component-design';
    const problems: NonNullable<CurrentDispositionInput['additionalProblems']>[number][] = [];
    for (const issue of opts.blueprintIssues) {
      if (issue.severity !== 'BLOCKER' || isIndependentQuestioningIssue(issue)) continue;
      problems.push({ phase, id: `open_finding:${issue.id}@${issue.path}`, action: 'repair', affects: 'completion', severity: 'BLOCKER', owner: phase,
        detail: `${issue.id} ${issue.path}: ${issue.message}`, files: [path.relative(opts.projectRoot, opts.blueprintPath).replace(/\\/g, '/')],
        evidence: issue.evidence ?? blueprintIssueReferences(opts.blueprint, issue.path) });
    }
    if (!opts.blueprint && !problems.length) problems.push({ phase, id: 'verdict_pass', action: 'verify', affects: 'completion', severity: 'BLOCKER', detail: '蓝图事实尚不可读取，不能由空问题集推通过。' });
    return { endpoint: 'request', phases: opts.checks?.length ? [{ phase, summaryPresent: false, verdict: null,
      schemaCurrent: false, closureCommitted: false, checks: opts.checks,
      requiredGaps: opts.checks.filter(check => isRequiredCheckGap(check)) }] : [], additionalProblems: problems };
  }
  let checks = opts.checks;
  let summary = opts.summary;
  let missingResult: string | undefined;
  if (checks === undefined) {
    try {
      const { readRequestScriptConclusion } = require('./capability-resolution-entry-input') as typeof import('./capability-resolution-entry-input');
      const { inferRepoLayout } = require('../../repo-layout') as typeof import('../../repo-layout');
      const result = readRequestScriptConclusion(opts.projectRoot, opts.frameworkRoot ?? inferRepoLayout(opts.projectRoot).frameworkRoot, opts.request);
      checks = result.checks; summary = result.summary;
    } catch (error) { missingResult = String(error); }
  }
  checks = checks?.map(check => {
    const evidence = typeof check.id === 'string' ? nativeCompileDiagnosticRefs(check, opts.projectRoot) : undefined;
    return evidence === undefined ? check : { ...check, evidence };
  });
  const reviewIssues = opts.request.phase === 'review' && checks !== undefined
    ? (() => {
      try {
        const { openReviewIssues } = require('./repair-candidates') as typeof import('./repair-candidates');
        return openReviewIssues(fs.readFileSync(opts.request.inputs.review_report, 'utf8'))
          .map(row => ({ id: row.id, detail: row.summary, owner: 'review', verificationRequired: true,
            files: row.files, evidence: [`review:${row.id}:${row.summary}`] }));
      } catch { return []; }
    })() : [];
  return { endpoint: 'request', phases: [{ phase: opts.request.phase, summaryPresent: !!summary,
    verdict: summary?.verdict ?? null, schemaCurrent: false, closureCommitted: false,
    requiredGaps: (checks ?? []).filter(check => isRequiredCheckGap(check)), checks, failingChecks: (checks ?? []).filter(check => check.status === 'FAIL'),
    openFindings: reviewIssues }],
    ...(checks === undefined ? { additionalProblems: [{ phase: opts.request.phase, id: 'verdict_pass', action: 'verify' as const,
      affects: 'completion' as const, severity: 'BLOCKER' as const, detail: `当前专项请求 ${opts.request.request_sha256} 尚无可用结果${missingResult ? '：' + missingResult : ''}` }] } : {}) };
}
