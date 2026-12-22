import * as fs from 'fs';
import * as path from 'path';
import { createHash } from 'crypto';
import { asRecord } from './component-blueprint-model';
import { parseStoryReplyObject } from './story-publication-reply';
import { realProjectPath } from './project-relative-path';
import { stableStringify } from './evidence-bytes';
import type { DesignRepairInvokeOutcome } from './design-repair-unattended';
import type { StoryReviewAccess } from './story-review-access';

export { storyReviewProjection, publicationReviewObservationIssues } from './story-review-observations';
export type { StoryReviewProjection, StoryReviewSubject } from './story-review-observations';

export interface PublicationFinding {
  kind: 'counterexample' | 'missing_evidence';
  problem: string;
  evidence: string[];
  close_condition: string;
}

export interface PublicationResponse {
  feedback_invoke_id: string;
  explanation: string;
  evidence_refs: string[];
}

export interface PublicationInvocationOutcome extends DesignRepairInvokeOutcome {
  reportRef?: string;
  providerSessionId?: string;
}

export interface PublicationInvocationEvidence {
  invoke_id: string;
  report_ref?: string;
  report_sha256?: string;
  provider_session_id?: string;
}

export interface PublicationObservation {
  subject: string;
  basis: 'source' | 'display';
  evidence: string[];
  finding: string;
}

export type PublicationVerdict = { status: 'ready' | 'needs_owner' | 'waiting'; findings: PublicationFinding[];
  observations?: PublicationObservation[]; invalid_observations?: true };
export interface PublicationFeedback {
  feedback_invoke_id: string;
  role: 'author' | 'verifier';
  target: 'author' | 'owner' | 'verifier';
  findings: PublicationFinding[];
  scope_sha256: string;
  report_ref?: string;
  report_sha256?: string;
  provider_session_id?: string;
  closed?: true;
  response?: PublicationResponse;
  response_evidence?: { ref: string; sha256: string }[];
  response_pending_owner?: true;
}

export interface PublicationReview extends PublicationInvocationEvidence {
  scope_sha256: string;
  verdict: PublicationVerdict;
  access?: StoryReviewAccess;
  incomplete?: { findings: PublicationFinding[]; retried: boolean };
}

const sha = (bytes: Buffer) => createHash('sha256').update(bytes).digest('hex');
const nonempty = (value: unknown): value is string => typeof value === 'string' && !!value.trim();
const strings = (value: unknown): value is string[] => Array.isArray(value) && value.every(nonempty);

export function parsePublicationVerdict(output: string | undefined, role: 'author' | 'verifier'): PublicationVerdict | undefined {
  try {
    const raw = parseStoryReplyObject(output);
    if (!raw || (raw.status !== 'ready' && raw.status !== 'needs_owner' && raw.status !== 'waiting')) return undefined;
    // Only the independent reader can publish a pass or a pure evidence gap.
    if (role === 'author' && raw.status !== 'needs_owner') return undefined;
    if (!Array.isArray(raw.findings)) return undefined;
    const findings: PublicationFinding[] = [];
    for (const item of raw.findings) {
      const row = asRecord(item);
      const kind = row?.kind ?? (role === 'author' ? 'counterexample' : undefined);
      if (!row || (kind !== 'counterexample' && kind !== 'missing_evidence') || !nonempty(row.problem)
        || !strings(row.evidence) || !row.evidence.length || !nonempty(row.close_condition)) return undefined;
      findings.push({ kind, problem: row.problem, evidence: row.evidence, close_condition: row.close_condition });
    }
    if (raw.status === 'ready' && findings.length || raw.status !== 'ready' && !findings.length) return undefined;
    if (role === 'verifier' && raw.status === 'waiting' && findings.some(finding => finding.kind !== 'missing_evidence')) return undefined;
    if (role === 'verifier' && raw.status === 'needs_owner' && !findings.some(finding => finding.kind === 'counterexample')) return undefined;
    const verdict: PublicationVerdict = { status: raw.status, findings };
    if (role === 'verifier' && raw.observations !== undefined) {
      verdict.observations = [];
      if (!Array.isArray(raw.observations)) verdict.invalid_observations = true;
      else for (const item of raw.observations) {
        const row = asRecord(item);
        if (!row || !nonempty(row.subject) || (row.basis !== 'source' && row.basis !== 'display')
          || !strings(row.evidence) || !row.evidence.length || !nonempty(row.finding)) {
          verdict.invalid_observations = true;
          continue;
        }
        verdict.observations.push({ subject: row.subject, basis: row.basis, evidence: row.evidence, finding: row.finding });
      }
    }
    return verdict;
  } catch { return undefined; }
}

function readProjectEvidence(root: string, ref: string): { ref: string; sha256: string } {
  const file = realProjectPath(root, ref.split('#', 1)[0], '本单事实原件');
  if (!fs.statSync(file).isFile()) throw new Error(`本单事实原件不是实际文件：${ref}`);
  return { ref, sha256: sha(fs.readFileSync(file)) };
}

export function publicationInvocationEvidence(root: string, role: string, outcome: PublicationInvocationOutcome,
  runtimeDir?: string, independent = false): PublicationInvocationEvidence | undefined {
  if (!nonempty(outcome.invokeId) || /[\\/]/.test(outcome.invokeId) || !nonempty(outcome.reportRef)) return undefined;
  const evidence: PublicationInvocationEvidence = { invoke_id: outcome.invokeId,
    ...(nonempty(outcome.providerSessionId) ? { provider_session_id: outcome.providerSessionId } : {}) };
  if (independent && !evidence.provider_session_id) return undefined;
  if (outcome.reportRef) try {
    const file = realProjectPath(root, outcome.reportRef, '本单实际调用报告');
    const directory = runtimeDir ? path.join(runtimeDir, 'phases', role, outcome.invokeId) : undefined;
    if (directory && path.relative(directory, path.dirname(file)) !== '') return undefined;
    if (!directory && path.basename(path.dirname(file)) !== outcome.invokeId) return undefined;
    const entry = readProjectEvidence(root, outcome.reportRef);
    evidence.report_ref = entry.ref;
    evidence.report_sha256 = entry.sha256;
  } catch { return undefined; }
  return evidence;
}

export function publicationEvidenceCurrent(root: string, evidence: Pick<PublicationInvocationEvidence, 'report_ref' | 'report_sha256'>): boolean {
  if (!evidence.report_ref) return true;
  try { return readProjectEvidence(root, evidence.report_ref).sha256 === evidence.report_sha256; }
  catch { return false; }
}

export function publicationResponseEvidence(root: string, response: PublicationResponse): { ref: string; sha256: string }[] {
  if (!nonempty(response?.feedback_invoke_id) || !nonempty(response.explanation) || !strings(response.evidence_refs) || !response.evidence_refs.length) {
    throw new Error('需要当前问题的真实调用身份、实际处理说明和可核事实原件。');
  }
  return [...new Set(response.evidence_refs)].map(ref => readProjectEvidence(root, ref));
}

export function currentPublicationResponse(root: string, feedback?: PublicationFeedback, options: { includePendingOwner?: boolean } = {}): PublicationResponse | undefined {
  if (!feedback?.response || feedback.response_pending_owner && !options.includePendingOwner) return undefined;
  try {
    return stableStringify(publicationResponseEvidence(root, feedback.response)) === stableStringify(feedback.response_evidence)
      ? feedback.response : undefined;
  } catch { return undefined; }
}
