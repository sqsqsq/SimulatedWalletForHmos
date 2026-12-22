import { createHash } from 'crypto';
import { stableStringify } from './evidence-bytes';
import type { PhaseInvocationSnapshot } from './phase-write-boundary';
import type { StoryCollectionFinding, StoryReadyReply, StoryWriteScope } from './story-publication-artifacts';
import type { StoryValidationResult } from './story-publication-validation';

interface NativeIssue {
  id: string;
  kind: string;
  target: string;
  reference?: true;
  invalid?: true;
  target_present?: true;
}

interface ValidationIssues {
  ids: string[];
  checked: string[];
  acceptance: string[];
  identities: Record<string, string[]>;
  missing_counts: Record<string, number>;
  unknown_missing: number;
}

/** The unresolved machine facts and credits for distinct, actually demonstrated improvements. */
export interface StoryCorrectionProgress {
  basis_sha256: string;
  unsuccessful: number;
  closed: string[];
  collector?: NativeIssue[];
  native_best?: Record<string, number>;
  validator?: ValidationIssues;
  validator_scope?: string;
  last_author?: string;
  pending?: { author: string; offered: boolean; improved: boolean };
}

const hash = (value: unknown) => createHash('sha256').update(stableStringify(value)).digest('hex');
const sorted = (values: string[]) => [...new Set(values)].sort();
const comparable = (value: string) => process.platform === 'win32' ? value.toLowerCase() : value;
const plainPath = (value: string) => comparable(value.split('#', 1)[0].replace(/\\/g, '/'));
const nativeGroups = ['references', 'missing_document', 'missing_resource', 'missing_receipt_file', 'missing_editor_resource',
  'duplicate_editor_source', 'empty_editor_source', 'missing_editor_source', 'misplaced_production'];
const nativeGroup = (issue: NativeIssue) => issue.reference ? 'references' : issue.kind;

export function currentCorrectionProgress(previous: StoryCorrectionProgress | undefined, basis: string): StoryCorrectionProgress {
  return previous?.basis_sha256 === basis ? previous : { basis_sha256: basis, unsuccessful: 0, closed: [] };
}

function noteClosures(progress: StoryCorrectionProgress, current: string[], previous: string[], closed: string[]) {
  const known = new Set(progress.closed);
  const regression = current.some(id => known.has(id) && !previous.includes(id));
  const improved = closed.some(id => !known.has(id)) && !regression;
  for (const id of closed) known.add(id);
  progress.closed = [...known].sort();
  return { improved, regression, sameIssues: current.length === previous.length && current.every(id => previous.includes(id)) };
}

function collectorIssues(finding: StoryCollectionFinding): NativeIssue[] {
  const references = finding.referenceIssues.map(issue => {
    const target = comparable(issue.target);
    return { id: 'collector:' + hash({ kind: issue.kind, target, reason: issue.reason }), kind: issue.kind, target,
      reference: true as const, ...(issue.reason === 'invalid_format' ? { invalid: true as const } : {}) };
  });
  const others = finding.issues.flatMap(issue => issue.targets.map(file => {
    const target = plainPath(file);
    return { id: 'collector:' + hash({ kind: issue.kind, target }), kind: issue.kind, target };
  }));
  return [...new Map([...references, ...others].map(issue => [issue.id, issue])).values()];
}

function receiptObjectSatisfied(issue: NativeIssue, scope: StoryWriteScope, ready: StoryReadyReply, snapshot: PhaseInvocationSnapshot): boolean {
  const target = issue.target;
  const actual = (file: string) => snapshot.entries.some(entry => entry.kind === 'file' && comparable(entry.path) === file);
  if (issue.reference) {
    if (issue.invalid || issue.target_present || !actual(target)) return false;
    return target === comparable(scope.document) || scope.declarations.some(declaration => declaration.delivery !== 'production'
      && (target === comparable(declaration.path) || declaration.match === 'directory' && target.startsWith(comparable(declaration.path) + '/')))
      || issue.kind === 'link' && scope.sources.some(file => comparable(file) === target);
  }
  if (issue.kind === 'missing_document') return true; // The other receipt checks require a readable nonempty body.
  if (issue.kind === 'missing_resource' || issue.kind === 'missing_editor_resource' || issue.kind === 'missing_receipt_file') {
    return actual(target) || scope.declarations.some(declaration => declaration.match === 'directory' && comparable(declaration.path) === target
      && snapshot.entries.some(entry => entry.kind === 'file' && comparable(entry.path).startsWith(target + '/')));
  }
  const relations = (ready.editor_sources ?? []).filter(relation => plainPath(relation.resource) === target);
  if (issue.kind === 'missing_editor_source' || issue.kind === 'duplicate_editor_source') {
    // A complete collection scan checked the disclosed relation and its source, including actual content and authorization.
    return actual(target) && relations.length === 1 && actual(plainPath(relations[0].source));
  }
  return false;
}

export function observeCollectorFailure(progress: StoryCorrectionProgress, failure: StoryCollectionFinding, scope: StoryWriteScope,
  ready: StoryReadyReply, snapshot: PhaseInvocationSnapshot) {
  const previous = progress.collector ?? [];
  const current = collectorIssues(failure).map(issue => issue.reference && receiptObjectSatisfied(issue, scope, ready, snapshot)
    ? { ...issue, target_present: true as const } : issue);
  const currentIds = current.map(issue => issue.id);
  const best = progress.native_best ??= {};
  const count = (issues: NativeIssue[], group: string) => issues.filter(issue => nativeGroup(issue) === group).length;
  if (!failure.referencesChecked) {
    // Missing or unreadable body: claims about previous references and relations cannot be made yet.
    best.missing_document = Math.min(best.missing_document ?? Infinity, count(current, 'missing_document'));
    progress.collector = [...new Map([...previous, ...current].map(issue => [issue.id, issue])).values()];
    return noteClosures(progress, currentIds, previous.map(issue => issue.id), []);
  }
  const closed = previous.filter(issue => {
    if (currentIds.includes(issue.id)) return false;
    const group = nativeGroup(issue);
    const remaining = count(current, group);
    const priorBest = best[group] ?? count(previous, group);
    // A verified object can close a real obligation even when its group previously had no outstanding issues.
    return remaining < priorBest || remaining <= count(previous, group) && receiptObjectSatisfied(issue, scope, ready, snapshot);
  });
  for (const group of nativeGroups) {
    const remaining = count(current, group);
    // An editor-source obligation arises when its actual resource exists. Before any such difference has
    // been observed, an empty group does not establish that the later obligations were already fulfilled.
    if (group === 'missing_editor_source' && best[group] === undefined && remaining === 0) continue;
    best[group] = Math.min(best[group] ?? Infinity, remaining);
  }
  progress.collector = current;
  return noteClosures(progress, currentIds, previous.map(issue => issue.id), closed.map(issue => issue.id));
}

export function observeCollectorPass(progress: StoryCorrectionProgress): boolean {
  const previous = progress.collector ?? [];
  const best = progress.native_best ??= {};
  const closed = previous.filter(issue => best[nativeGroup(issue)] !== 0).map(issue => issue.id);
  for (const group of nativeGroups) if (group !== 'missing_editor_source' || best[group] !== undefined) best[group] = 0;
  delete progress.collector;
  return noteClosures(progress, [], previous.map(issue => issue.id), closed).improved;
}

function containsIdentity(text: string, id: string): boolean {
  const literal = id.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
  return new RegExp(`(?:^|[^A-Za-z0-9_-])${literal}(?![A-Za-z0-9_-])`).test(text);
}

function validationIssues(result: StoryValidationResult): ValidationIssues {
  const checked = sorted(result.checked);
  const acceptance = sorted(result.applicable_acceptance_ids);
  const scopeIds = sorted([...checked, ...acceptance]);
  const groups = new Map<string, number>();
  const identified: Record<string, string[]> = {};
  const missingCounts: Record<string, number> = {};
  let unknownMissing = 0;
  for (const finding of result.findings) {
    const identities = scopeIds.filter(id => containsIdentity(finding.problem, id) || containsIdentity(finding.close_condition, id));
    const group = identities.length ? 'validator:identified:' + hash(identities) : 'validator:generic';
    if (identities.length) identified[group] = identities;
    if (finding.kind === 'missing_evidence') {
      if (identities.length) missingCounts[group] = (missingCounts[group] ?? 0) + 1;
      else unknownMissing++;
      continue;
    }
    // A checked or applicable ID establishes a concrete object. Without one, the actual number of outstanding
    // differences is reliable, but changing explanations, file names and evidence locations are not distinct accomplishments.
    groups.set(group, (groups.get(group) ?? 0) + 1);
  }
  const ids = [...groups].flatMap(([key, count]) => Array.from({ length: count }, (_, index) => `${key}:${index + 1}`));
  return { ids: sorted(ids), checked, acceptance, identities: identified, missing_counts: missingCounts, unknown_missing: unknownMissing };
}

export function observeValidation(progress: StoryCorrectionProgress, scope: string, result: StoryValidationResult) {
  const scopeChanged = !!progress.validator_scope && progress.validator_scope !== scope;
  if (scopeChanged) {
    // The actual adopted rule or its dependencies changed, which gives an authorized new factual basis for this check.
    progress.unsuccessful = 0;
    progress.closed = progress.closed.filter(id => !id.startsWith('validator:'));
    delete progress.validator;
  }
  progress.validator_scope = scope;
  const previous = progress.validator;
  const current = validationIssues(result);
  const comparableCoverage = !previous || previous.checked.every(check => current.checked.includes(check))
    && stableStringify(previous.acceptance) === stableStringify(current.acceptance);
  const proven = result.status === 'pass' || comparableCoverage && current.unknown_missing <= (previous?.unknown_missing ?? 0);
  const old = previous?.ids ?? [];
  const hasUnidentified = current.ids.some(id => id.startsWith('validator:generic:'));
  const newMissingIds = new Set(Object.entries(current.missing_counts).flatMap(([group, count]) =>
    count > (previous?.missing_counts?.[group] ?? 0) ? current.identities[group] : []));
  const missing = (id: string) => (previous?.identities?.[id.slice(0, id.lastIndexOf(':'))] ?? []).some(identity => newMissingIds.has(identity));
  const closed = proven ? old.filter(id => !current.ids.includes(id) && !missing(id) && (result.status === 'pass'
    || current.ids.length < old.length || !id.startsWith('validator:generic:') && !hasUnidentified)) : [];
  if (result.status === 'pass') delete progress.validator;
  else progress.validator = current;
  const change = noteClosures(progress, current.ids, old, closed);
  return { ...change, improved: scopeChanged || change.improved };
}

export function rememberCollectorPass(progress: StoryCorrectionProgress, author: string, offered: boolean, improved: boolean): void {
  if (progress.pending?.author === author || progress.last_author === author) return;
  progress.pending = { author, offered, improved };
}

/** A single author handback can lead to both receipt and validation; consume its opportunity once. */
export function consumeCorrectionFailure(progress: StoryCorrectionProgress, author: string, offered: boolean, improved: boolean,
  regression: boolean, exactRepeat: boolean): { paused: boolean; replay: boolean } {
  const pending = progress.pending?.author === author ? progress.pending : undefined;
  if (progress.last_author === author) return { paused: false, replay: exactRepeat };
  const handled = offered || !!pending?.offered;
  const advanced = !regression && (improved || !!pending?.improved);
  if (advanced) progress.unsuccessful = 0;
  else if (handled) progress.unsuccessful = Math.min(2, progress.unsuccessful + 1);
  progress.last_author = author;
  delete progress.pending;
  return { paused: handled && (exactRepeat || progress.unsuccessful >= 2), replay: false };
}

export function finishCorrectionCheck(progress: StoryCorrectionProgress, improved: boolean): void {
  if (improved || progress.pending?.improved) progress.unsuccessful = 0;
  if (progress.pending) progress.last_author = progress.pending.author;
  delete progress.pending;
}
