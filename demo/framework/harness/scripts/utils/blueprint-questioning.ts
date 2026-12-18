import * as fs from 'fs';
import * as path from 'path';
import * as YAML from 'yaml';
import * as crypto from 'crypto';
import {
  BlueprintIssue,
  BlueprintRecord,
  asRecord,
  asRecords,
  asStrings,
  getId,
  issue,
  nonEmptyString,
  DISPOSITIONS,
  BLUEPRINT_SCHEMA,
  blueprintAuthorContent,
  renderBlueprintFieldResponsibilities,
} from './component-blueprint-model';
import { extractJsonObjectFromText } from './json-object-from-text';
import { blueprintEvidencePath as questioningEvidencePath, blueprintSourceReferences } from './blueprint-provenance';
export { blueprintEvidencePath as questioningEvidencePath } from './blueprint-provenance';
import { validateLiteSchema } from './lite-json-schema';
import { APP_LENS_QUESTIONS, isApplicableView, isChangedView } from './blueprint-views';
import { stableStringify } from './evidence-bytes';
import { BLUEPRINT_COMPARISON_AUTHORITIES, blueprintAcceptanceAddress, blueprintComparisonAuthorities, blueprintComparisonReference, resolveBlueprintPointer, normalizeBlueprintAuthorityReference, stableAddressIndex } from './blueprint-addressing';
import { authoredBlueprintGraphs, blueprintGraphWithoutLabel } from './blueprint-graph-generator';
import { componentBlueprintPath } from './component-blueprint-path';
import { blueprintMethodRef } from './blueprint-method-projection';
import { isInsideProjectRoot, realProjectPath } from './project-relative-path';
import { isComponentId } from './component-assets';

/**
 * M7：evolution_impact 显式接线。**每个 applicable 视图**（含 verified_unchanged）都进入
 * 质询 scope——按字面 `applicability !== 'applicable'` 跳过是旧行为，正交化后不得让
 * verified_unchanged 视图无人质询。两类视图的**质询义务不同**：
 *
 * - `changed`：全量根问题（视图本身 + 其 runtime flow）；
 * - `verified_unchanged`：义务 = 核实不变声明与其事实依据；其 runtime flow 触发条件本次
 *   不评估，故不进入 flow scope。
 */
export function requiredQuestioningScopes(blueprint: BlueprintRecord): Map<string, string> {
  // 同一 scope 内审查 4+1 深度、共享继承/写集与本侧外部证据，不增平行 scope/缺字段门。
  const scopes = new Map<string, string>();
  for (const view of asRecords(blueprint.design_views)) {
    if (!isApplicableView(view)) continue;
    if (nonEmptyString(view.view_id)) scopes.set(`view:${view.view_id}`, 'view');
    if (!isChangedView(view)) continue;
    for (const flow of asRecords(view.runtime_data_flows)) {
      if (nonEmptyString(flow.flow_id)) scopes.set(`flow:${flow.flow_id}`, 'flow');
    }
  }
  for (const relation of asRecords(blueprint.relations)) {
    if (nonEmptyString(relation.relation_id)) scopes.set(`relation:${relation.relation_id}`, 'relation');
  }
  for (const question of APP_LENS_QUESTIONS) scopes.set(`app_lens:${question}`, 'app_lens');
  // plan a3c7e9d1 t2：current_scope_items 引用的业务名词是否都有术语事实——只要求质询给 disposition，机器不做全覆盖判定。
  if (asRecords(asRecord(asRecord(blueprint.discovery)?.inputs)?.current_scope_items).length > 0) {
    scopes.set('terminology:current_scope_items', 'terminology');
  }
  return scopes;
}

function questioningAnswerRequired(blueprint: BlueprintRecord, ref: string, kind: string): boolean {
  if (kind !== 'app_lens') return true;
  const disposition = asRecord(asRecord(blueprint.app_lens)?.[ref.slice('app_lens:'.length)])?.disposition;
  return disposition === 'open_decision' || disposition === 'blocker';
}

export function mandatoryQuestioningScopes(blueprint: BlueprintRecord): string[] {
  return [...requiredQuestioningScopes(blueprint)].filter(([ref, kind]) => questioningAnswerRequired(blueprint, ref, kind)).map(([ref]) => ref);
}

/**
 * verified_unchanged 视图的质询 scope → 该视图声明的不变依据（`unchanged_evidence.evidence_refs`）。
 * 质询项必须**核实这份依据**，因此其 evidence_refs 至少要与之有交集——否则"核实"可以拿任意
 * 无关证据搪塞，等同于自证。
 */
export function unchangedViewQuestioningScopes(blueprint: BlueprintRecord): Map<string, string[]> {
  const out = new Map<string, string[]>();
  for (const view of asRecords(blueprint.design_views)) {
    if (isApplicableView(view) && !isChangedView(view) && nonEmptyString(view.view_id)) {
      out.set(`view:${view.view_id}`, asStrings(asRecord(view.unchanged_evidence)?.evidence_refs));
    }
  }
  return out;
}

function questioningId(kind: unknown, ref: unknown): string {
  return `q:${crypto.createHash('sha256').update(String(kind ?? '') + '\n' + String(ref ?? '')).digest('hex').slice(0, 16)}`;
}

const QUESTIONING_SCOPE_HEADING = '## 必答范围（每个恰好一项）';
const QUESTIONING_COUNTEREXAMPLE_RULE = '已签范围以外的 blocker 只用于可复现的新反例。由独立质询判断它是否有确定性正确性、真实授权、硬预算或已承诺完成与自动恢复的后果。在 answer 写清原承诺、可达触发和具体后果，用 verification_refs 标明要核的义务，用 evidence_refs 或 verification_refs 指向具体稳定地址、蓝图字段指针（如 #/design_views/…）、唯一的 acceptance:ID 或已签发文件的路径#L行。';
export const QUESTIONING_REPAIR_SOURCE_ORDER = '返修复核先独立核源，再读旧裁决和作者修法。先打开本轮原始需求，逐句标出动作、对象、共同约束、各分支特有条件和可观察结果。涉及已有对象且名称近义、同词可能在不同句子转指或动作对象不清时，按当前原件的链接、需求名称或编号定向找到并实际打开可用的同系列前序需求，引用能识别对象的原句位置，并与实际标题、入口链或其它宿主事实互证。两处出现同一个词时分别核它在各自句子里的动作和对象。对每个适用分支独立从真实入口演算共同动作和该分支自己的条件，列出保留与移除的对象及可观察结果，再找能同时满足所有原句的解释。将共同动作限定到某一分支须给出明确的适用条件或有效裁决。先形成能引用原句和宿主依据的结论，再按变更坐标打开旧裁决、改稿、AC 和实现，核对它们各自是否符合这项结论。';
type SignedQuestioningScopes = ReadonlyMap<string, { kind: string; questionId: string }>;

export function hasQuestioningCounterexampleSourceRule(segments?: readonly unknown[]): boolean {
  const at = segments?.indexOf(QUESTIONING_SCOPE_HEADING) ?? -1;
  return !!segments && at > 0 && at === segments.lastIndexOf(QUESTIONING_SCOPE_HEADING) && segments[at - 1] === QUESTIONING_COUNTEREXAMPLE_RULE;
}

/** Read the scope lines already frozen in the independent request material. */
export function readSignedQuestioningScopes(segments?: readonly unknown[]): SignedQuestioningScopes | undefined {
  const at = segments?.indexOf(QUESTIONING_SCOPE_HEADING) ?? -1;
  if (!segments || at < 0 || at !== segments.lastIndexOf(QUESTIONING_SCOPE_HEADING)) return undefined;
  const scopes = new Map<string, { kind: string; questionId: string }>();
  const questionIds = new Set<string>();
  for (const line of segments.slice(at + 1)) {
    const match = typeof line === 'string' && /^- (\S+)（(view|flow|relation|app_lens|terminology)；question_id=([^，]+)，机器已给出）$/.exec(line);
    if (!match) break;
    if (scopes.has(match[1]) || questionIds.has(match[3])) return undefined;
    scopes.set(match[1], { kind: match[2], questionId: match[3] });
    questionIds.add(match[3]);
  }
  return scopes;
}

/** Normalize only an address with one current target and no competing answer. */
export function normalizeQuestioningItems(blueprint: BlueprintRecord, items: BlueprintRecord[], signed?: SignedQuestioningScopes): BlueprintRecord[] {
  const scopes = requiredQuestioningScopes(blueprint);
  if (signed) {
    try { stableAddressIndex(blueprint); } catch { signed = undefined; }
  }
  const flows = asRecords(blueprint.design_views).flatMap(view => asRecords(view.runtime_data_flows));
  const normalized = items.map(item => {
    const match = /^view:([^/]+)\/flow:(.+)$/.exec(String(item.scope_ref));
    const owners = match && asRecords(blueprint.design_views).filter(view => view.view_id === match[1]
      && asRecords(view.runtime_data_flows).some(flow => flow.flow_id === match[2]));
    const occurrences = match && flows.filter(flow => flow.flow_id === match[2]).length;
    return match && owners?.length === 1 && occurrences === 1 && scopes.get(`flow:${match[2]}`) === 'flow'
      && item.scope_kind === 'flow' ? { ...item, scope_ref: `flow:${match[2]}` } : item;
  });
  const aliases = normalized.map(item => {
    if (!signed || typeof item.scope_ref !== 'string' || !item.scope_ref || item.scope_ref.includes(':')) return undefined;
    if (item.scope_kind === 'flow' && flows.filter(flow => flow.flow_id === item.scope_ref).length !== 1) return undefined;
    const ref = `${String(item.scope_kind)}:${item.scope_ref}`;
    const scope = signed.get(ref);
    return scope && scope.kind === item.scope_kind && scopes.get(ref) === item.scope_kind ? ref : undefined;
  });
  const attached = normalized.map((item, index) => {
    const ref = aliases[index];
    if (!ref || aliases.filter(alias => alias === ref).length !== 1 || normalized.some(other => other.scope_ref === ref)) return item;
    if (item.question_id !== undefined && item.question_id !== signed?.get(ref)?.questionId) return item;
    return { ...item, scope_ref: ref };
  });
  const emptyPlaceholder = (item: BlueprintRecord): boolean => {
    const provenance = asRecord(item.provenance);
    return item.disposition === 'not_applicable' && !nonEmptyString(item.answer) && !nonEmptyString(item.rationale)
      && !asStrings(item.evidence_refs).length && !item.authority && provenance?.evidence_strength === 'unknown'
      && nonEmptyString(item.question) && item.question === item.owner && item.question === provenance.source_ref
      && asStrings(item.verification_refs).length > 0 && asStrings(item.verification_refs).every(ref => ref === item.question);
  };
  return attached.filter(item => !emptyPlaceholder(item) || !attached.some(other => other !== item
    && other.scope_ref === item.scope_ref && !emptyPlaceholder(other)));
}

const QUESTIONING_PROSE_FIELDS = new Set(['description', 'summary', 'rationale']);
function questioningFact(value: unknown, field = ''): unknown {
  if (typeof value === 'string' && QUESTIONING_PROSE_FIELDS.has(field)) {
    return value.trim().replace(/(?<=[\p{L}\p{M}])。$|(?<!\S)([A-Za-z]+)\.$/u, '$1');
  }
  if (Array.isArray(value)) return value.map(item => questioningFact(item, field));
  const record = asRecord(value);
  return record ? Object.fromEntries(Object.entries(record).map(([key, item]) => [key, questioningFact(item, key)])) : value;
}

const sameQuestioningFact = (before: unknown, after: unknown, field?: string): boolean =>
  stableStringify(questioningFact(before, field)) === stableStringify(questioningFact(after, field));

function questioningEvidenceMatches(declared: string, evidence: string, projectRoot?: string, originalSource?: string | null): boolean {
  const parse = (value: string) => {
    const at = value.search(/#|:(?=\d)/);
    const location = at < 0 ? '' : value.slice(at + 1);
    const lines = /^(?:L?[1-9]\d*(?:-L?[1-9]\d*)?)(?:,L?[1-9]\d*(?:-L?[1-9]\d*)?)*$/i.test(location)
      ? location.split(',').map(range => {
        const [start, end = start] = range.replace(/l/gi, '').split('-').map(Number);
        return { start, end };
      }) : undefined;
    return { file: questioningEvidencePath(value, projectRoot), location, lines };
  };
  const need = parse(declared), given = parse(evidence);
  if (!given.lines && declared === evidence) return true;
  if (!need.file || need.file !== given.file) return false;
  if (given.lines?.some(line => line.end < line.start)) return false;
  if (given.lines && projectRoot && originalSource !== null) {
    try {
      if (!isInsideProjectRoot(projectRoot, given.file)) return false;
      const source = originalSource ?? fs.readFileSync(realProjectPath(projectRoot, path.relative(projectRoot, given.file), 'questioning evidence lines'), 'utf8');
      const last = source ? source.split(/\r\n?|\n/).length - (/\r$|\n$/.test(source) ? 1 : 0) : 0;
      if (given.lines.some(line => line.end > last)) return false;
    } catch { return false; }
  }
  if (!need.location) return !given.location || !!given.lines;
  if (need.lines && given.lines) return need.lines.some(left => given.lines!.some(right =>
    left.start <= left.end && left.start <= right.end && right.start <= left.end));
  return need.location.startsWith('/') && given.location.startsWith(need.location + '/');
}

/** A shared persistent state and separately observable P0 writes locate the interaction that the original answer must cover. */
function unansweredWriteInteraction(blueprint: BlueprintRecord, item: BlueprintRecord): string[] {
  if (item.scope_kind !== 'flow' || item.disposition === 'blocker') return [];
  const runtime = asRecords(blueprint.design_views).find(view => view.view_id === 'runtime');
  const flow = asRecords(runtime?.runtime_data_flows).find(row => item.scope_ref === `flow:${row.flow_id}`);
  const persistence = asRecord(flow?.source_of_truth)?.persistence;
  if (!flow || !nonEmptyString(persistence)) return [];
  const ownerRefs = new Set([flow.development_owner_ref, ...asRecords(flow.consumers).map(row => row.ref)]);
  const owners = [flow, ...asRecords(blueprint.design_views).flatMap(view => asRecords(view.nodes).filter(node =>
    ownerRefs.has(`view:${view.view_id}/node:${node.node_id}`)))];
  const p0 = new Set(owners.flatMap(owner => asRecords(asRecord(owner.acceptance)?.criteria)
    .filter(criterion => criterion.priority === 'P0' && nonEmptyString(criterion.linked_flow)).map(criterion => criterion.id)));
  const writes = asRecords(flow.mutations).filter(row => row.persistence_ref === persistence).flatMap(mutation => {
    const refs = asStrings(mutation.verification_refs);
    const promises = refs.filter(ref => p0.has(ref));
    return promises.length ? [{ mutation, refs, promises }] : [];
  });
  if (writes.length < 2 || new Set(writes.flatMap(write => write.promises)).size < 2) return [];
  const missing = writes.map(write => String(write.mutation.mutation_id));
  if (!['answered_with_evidence', 'decided_with_authority', 'open_decision'].includes(String(item.disposition))) return missing;
  const evidence = new Set([...asStrings(item.verification_refs), ...asStrings(item.evidence_refs)]);
  const pointer = (ref: string) => {
    if (ref.startsWith('#/')) return ref.slice(1);
    if (ref.startsWith('/')) return ref;
    const at = ref.indexOf('#/');
    if (at >= 0 && questioningEvidencePath(ref)?.endsWith(`/${blueprint.blueprint_id}/blueprint/component-blueprint.yaml`)) return ref.slice(at + 1);
    return undefined;
  };
  const sources = new Set([...evidence].flatMap(ref => {
    const location = pointer(ref);
    const value = location && resolveBlueprintPointer(blueprint, location)?.value;
    return asRecord(value) ? [value as BlueprintRecord] : [];
  }));
  const independentlyChecked = new Set([...evidence].map(ref => ref.replace(/^acceptance:/, '')).filter(ref => p0.has(ref)));
  for (const owner of owners) {
    const cases = asRecords(asRecord(owner.use_cases)?.use_cases);
    for (const criterion of asRecords(asRecord(owner.acceptance)?.criteria)) {
      if (!nonEmptyString(criterion.id) || !p0.has(criterion.id)) continue;
      const matching = cases.filter(row => row.id === criterion.linked_flow);
      const signedBranch = matching.length === 1 && asRecords(matching[0].branches).some(branch =>
        sources.has(branch) && asStrings(branch.linked_acceptance).includes(criterion.id as string));
      if (sources.has(criterion) || signedBranch) independentlyChecked.add(criterion.id);
    }
  }
  if (writes.every(write => sources.has(write.mutation) && write.promises.some(id => independentlyChecked.has(id)))) return [];
  for (const owner of owners) {
    const cases = asRecords(asRecord(owner.use_cases)?.use_cases);
    const acceptance = asRecord(owner.acceptance);
    for (const criterion of [...asRecords(acceptance?.criteria), ...asRecords(acceptance?.boundaries)]) {
      if (!nonEmptyString(criterion.id) || !writes.every(write => write.refs.includes(criterion.id as string))) continue;
      const matchingCases = cases.filter(candidate => candidate.id === criterion.linked_flow);
      if (matchingCases.length !== 1) continue;
      const branches = asRecords(matchingCases[0].branches);
      const matchingBranches = branches.filter(row => row.id === criterion.linked_branch);
      if (matchingBranches.length !== 1 || !asStrings(matchingBranches[0].linked_acceptance).includes(criterion.id)) continue;
      const [branch] = matchingBranches;
      const calls = asStrings(branch.expected_port_calls);
      // Join calls through the existing single-operation acceptance branches, not method names.
      const independentPorts = writes.map(write => new Set(branches.flatMap(other => {
        const observed = asStrings(other.expected_port_calls);
        const links = asStrings(other.linked_acceptance);
        return observed.length === 1 && write.promises.some(id => links.includes(id))
          && !writes.some(sibling => sibling !== write && sibling.promises.some(id => links.includes(id))) ? observed : [];
      })));
      const matchedPorts = independentPorts.map(ports => [...ports].filter(port => calls.includes(port)));
      if (matchedPorts.some(ports => ports.length !== 1) || new Set(matchedPorts.flat()).size !== writes.length) continue;
      if (evidence.has(criterion.id) || evidence.has(`acceptance:${criterion.id}`) || sources.has(criterion) || sources.has(branch)) return [];
    }
  }
  const contractRefs = new Set([...asStrings(flow.external_contract_refs), ...asStrings(flow.logical_contract_refs),
    ...asRecords(asRecord(flow.contracts)?.state_management).flatMap(row => asStrings(row.contract_refs))]);
  for (const contract of asRecords(blueprint.contracts)) {
    if (!contractRefs.has(`contract:${contract.contract_id}`)) continue;
    const field = asRecord(contract.idempotency);
    if (!field || !(sources.has(field) || nonEmptyString(field.source_ref) && evidence.has(field.source_ref))) continue;
    const verifies = asStrings(field.verification_refs);
    if (writes.every(write => write.promises.some(id => verifies.includes(id) && independentlyChecked.has(id)))) return [];
  }
  return missing;
}

/** Let the reviewer locate both original documents without previewing the author's conclusions. */
export function describeQuestioningChanges(before: BlueprintRecord, current: BlueprintRecord, beforeFile: string, currentFile: string): string {
  const old = blueprintAuthorContent(before), next = blueprintAuthorContent(current);
  const addresses = new Map<BlueprintRecord, string>();
  for (const doc of [old, next]) {
    try { for (const [address, row] of stableAddressIndex(doc)) if (row !== doc) addresses.set(row, address); }
    catch { /* Absolute JSON pointers still locate ambiguous records. */ }
  }
  const locations: Array<{ at: string; owner?: string }> = [];
  let truncated = false;
  const walk = (left: unknown, right: unknown, pointer: string, owner: string, field = ''): void => {
    if (sameQuestioningFact(left, right, field)) return;
    if (locations.length >= 24) { truncated = true; return; }
    const l = asRecord(left), r = asRecord(right);
    const address = r && addresses.get(r) || l && addresses.get(l) || owner;
    if (l && r) {
      for (const key of new Set([...Object.keys(l), ...Object.keys(r)])) {
        walk(l[key], r[key], `${pointer}/${key.replace(/~/g, '~0').replace(/\//g, '~1')}`, address, key);
      }
    } else if (Array.isArray(left) && Array.isArray(right)) {
      for (let index = 0; index < Math.max(left.length, right.length); index++) {
        walk(left[index], right[index], `${pointer}/${index}`, address, field);
      }
    } else {
      locations.push({ at: pointer || '/', ...(address ? { owner: address } : {}) });
    }
  };
  walk(old, next, '', '');
  return JSON.stringify({ state: locations.length ? 'drift' : 'aligned', locations, before: beforeFile, current: currentFile,
    ...(truncated ? { more: '其余变更核对原件' } : {}) });
}

export type QuestioningDependencyChange = string | { reference: string };

/** Scope facts and explicit references, rather than shared business nouns, establish the reuse boundary. */
export function selectQuestioningScopes(before: BlueprintRecord | undefined, current: BlueprintRecord,
  previous?: BlueprintRecord, changedDependencies: readonly QuestioningDependencyChange[] = [],
  projectRoot?: string, revisitFindings = true): string[] {
  const required = requiredQuestioningScopes(current);
  if (!before || !previous) return [...new Set([...mandatoryQuestioningScopes(current), ...asRecords(previous?.items)
    .filter(item => item.disposition === 'blocker' || item.disposition === 'open_decision')
    .filter(item => required.get(String(item.scope_ref)) === item.scope_kind).map(item => String(item.scope_ref))])];
  let beforeAddresses: Map<BlueprintRecord, string>, currentAddresses: Map<BlueprintRecord, string>;
  const addresses = (doc: BlueprintRecord) => new Map([...stableAddressIndex(doc)].map(([key, value]) => [value, key]));
  try { beforeAddresses = addresses(before); currentAddresses = addresses(current); }
  catch { return [...required.keys()]; }
  const oldContent = blueprintAuthorContent(before), nextContent = blueprintAuthorContent(current);
  let duplicateAuthority = false;
  const authorityRefs = new Set<string>();
  const facts = (content: BlueprintRecord): Map<string, unknown> => {
    const out = new Map<string, unknown>();
    for (const view of asRecords(content.design_views)) {
      out.set(`view:${view.view_id}`, view);
      for (const flow of asRecords(view.runtime_data_flows)) out.set(`flow:${flow.flow_id}`, flow);
    }
    for (const relation of asRecords(content.relations)) out.set(`relation:${relation.relation_id}`, relation);
    for (const question of APP_LENS_QUESTIONS) out.set(`app_lens:${question}`, asRecord(content.app_lens)?.[question]);
    out.set('terminology:current_scope_items', asRecord(content.discovery)?.inputs);
    for (const { ref, row } of blueprintComparisonAuthorities(content)) {
      authorityRefs.add(ref);
      if (out.has(ref)) duplicateAuthority = true;
      out.set(ref, row);
    }
    return out;
  };
  const old = facts(oldContent), next = facts(nextContent), affected = new Set<string>(), changedBusiness = new Set<string>();
  if (duplicateAuthority) return [...required.keys()];
  // A member can reopen its own view's conclusion without changing the view shared by its siblings.
  const memberAddress = /^(view:[^/]+)\/(node|flow):(.+)$/;
  const splitView = (source: Map<string, unknown>) => {
    const rows = new Map(source);
    for (const [ref, row] of source) if (ref.startsWith('view:')) {
      const { nodes, runtime_data_flows, ...view } = asRecord(row) ?? {};
      if (nodes !== undefined && (!Array.isArray(nodes) || nodes.some(node => !nonEmptyString(node?.node_id)))) view.nodes = nodes;
      if (runtime_data_flows !== undefined && (!Array.isArray(runtime_data_flows) || runtime_data_flows.some(flow => !nonEmptyString(flow?.flow_id)))) {
        view.runtime_data_flows = runtime_data_flows;
      }
      rows.set(ref, view);
      for (const node of asRecords(nodes)) if (nonEmptyString(node.node_id)) rows.set(`${ref}/node:${node.node_id}`, node);
      for (const flow of asRecords(runtime_data_flows)) if (nonEmptyString(flow.flow_id)) {
        rows.delete(`flow:${flow.flow_id}`);
        rows.set(`${ref}/flow:${flow.flow_id}`, flow);
      }
    }
    return rows;
  };
  const preciseBefore = splitView(old), preciseAfter = splitView(next);
  const withoutAcceptance = (row: unknown): unknown => {
    if (!asRecord(row)?.acceptance) return row;
    const { acceptance: _, ...owner } = asRecord(row)!;
    return owner;
  };
  const linkedFacts = (address: string, value: unknown): Map<string, BlueprintRecord> => {
    const row = asRecord(value);
    const facts = new Map<string, BlueprintRecord>();
    const acceptance = asRecord(row?.acceptance);
    for (const item of ['criteria', 'boundaries', 'performance'].flatMap(key => asRecords(acceptance?.[key]))) {
      if (nonEmptyString(item.id)) facts.set(`acceptance:${item.id}`, item);
    }
    for (const contract of asRecords(asRecord(row?.contracts)?.interfaces)) {
      if (!nonEmptyString(contract.class)) continue;
      for (const method of asRecords(contract.methods)) {
        if (!nonEmptyString(method.name)) continue;
        facts.set(`method:${contract.class}.${method.name}`, method);
        facts.set(blueprintMethodRef(address, contract.class, method.name), method);
      }
    }
    return facts;
  };
  const knownLinkedFacts = new Set<string>(), changedLinkedFacts = new Set<string>();
  const acceptanceOwners = new Set<string>();
  for (const ref of new Set([...preciseBefore.keys(), ...preciseAfter.keys()])) {
    const beforeRow = preciseBefore.get(ref), afterRow = preciseAfter.get(ref);
    if (!authorityRefs.has(ref) && !sameQuestioningFact(withoutAcceptance(beforeRow), withoutAcceptance(afterRow))) changedBusiness.add(ref);
    if (!sameQuestioningFact(asRecord(beforeRow)?.acceptance, asRecord(afterRow)?.acceptance)) acceptanceOwners.add(ref);
    const oldFacts = linkedFacts(ref, preciseBefore.get(ref)), newFacts = linkedFacts(ref, preciseAfter.get(ref));
    for (const id of new Set([...oldFacts.keys(), ...newFacts.keys()])) {
      knownLinkedFacts.add(id);
      if (!sameQuestioningFact(oldFacts.get(id), newFacts.get(id))) changedLinkedFacts.add(id);
    }
  }
  const items = normalizeQuestioningItems(before, asRecords(previous.items));
  const originalItems = asRecords(previous.items);
  const invalidScopes = new Set(questioningValidationIssues(before, previous, projectRoot).flatMap(error => {
    const at = /\.items\[(\d+)\]/.exec(error.path);
    const item = at && originalItems[Number(at[1])];
    if (!error.scope_ref || error.id === 'blueprint_admission_false_pass'
      || item && required.get(error.scope_ref) !== item.scope_kind) return [];
    return [error.scope_ref];
  }));
  for (const [ref, kind] of required) {
    const candidates = items.filter(item => item.scope_ref === ref && item.scope_kind === kind);
    // A stable open decision is still the independent answer. Existing admission handles current owner work.
    if (revisitFindings && (candidates.length !== 1 && (candidates.length > 1 || questioningAnswerRequired(current, ref, kind))
      || candidates.some(item => item.disposition === 'blocker')
      || invalidScopes.has(ref))) affected.add(ref);
  }
  const global = (doc: BlueprintRecord): BlueprintRecord => {
    const copy = blueprintAuthorContent(doc);
    for (const key of ['design_views', 'relations', 'app_lens', 'review_summary']) delete copy[key];
    const app = { ...asRecord(doc.app_lens) }; for (const question of APP_LENS_QUESTIONS) delete app[question];
    if (Object.keys(app).length) copy.app_lens = app;
    // Derived graph bytes do not add business authority; compare their source entries instead.
    delete copy.generated_graphs;
    for (const { section, key } of BLUEPRINT_COMPARISON_AUTHORITIES) {
      if (section) { const record = asRecord(copy[section]); if (record) delete record[key]; }
      else delete copy[key];
    }
    const discovery = asRecord(copy.discovery);
    if (discovery) { delete discovery.inputs; delete discovery.facts; }
    for (const section of ['discovery', 'decisions_and_gaps']) if (asRecord(copy[section]) && !Object.keys(copy[section] as BlueprintRecord).length) delete copy[section];
    return copy;
  };
  if (!sameQuestioningFact(global(before), global(current))) return [...required.keys()];
  const changedAuthorities = new Set<string>();
  for (const { section, key, id } of BLUEPRINT_COMPARISON_AUTHORITIES) {
    const rows = (doc: BlueprintRecord): unknown => section ? asRecord(doc[section])?.[key] : doc[key];
    const oldRows = rows(oldContent), nextRows = rows(nextContent);
    if (stableStringify(oldRows) === stableStringify(nextRows)) continue;
    for (const values of [oldRows, nextRows]) {
      if (values === undefined) continue;
      if (!Array.isArray(values) || values.some(row => !asRecord(row) || !nonEmptyString(row[id]))) return [...required.keys()];
      const ids = values.map(row => blueprintComparisonReference(id, String(row[id])));
      if (new Set(ids).size !== ids.length) return [...required.keys()];
    }
    const refs = [...asRecords(oldRows), ...asRecords(nextRows)].map(row => blueprintComparisonReference(id, String(row[id])));
    for (const ref of refs) if (!sameQuestioningFact(old.get(ref), next.get(ref))) {
      changedAuthorities.add(ref); changedBusiness.add(ref);
    }
  }
  if (!sameQuestioningFact(oldContent.review_summary, nextContent.review_summary)) {
    for (const ref of required.keys()) if (ref.startsWith('view:')) { affected.add(ref); changedBusiness.add(ref); }
  }
  const graphs = (doc: BlueprintRecord): Map<string, BlueprintRecord> => new Map(authoredBlueprintGraphs(doc)
    .map(graph => [String(graph.graph_id), blueprintGraphWithoutLabel(graph)]));
  const oldGraphs = graphs(before), nextGraphs = graphs(current);
  for (const id of new Set([...oldGraphs.keys(), ...nextGraphs.keys()])) {
    if (stableStringify(oldGraphs.get(id)) === stableStringify(nextGraphs.get(id))) continue;
    let located = false;
    for (const graph of [oldGraphs.get(id), nextGraphs.get(id)]) {
      if (!graph) continue;
      const scopes = ['view:' + String(graph.source_view_id), ...asStrings(graph.relation_refs)];
      for (const ref of asStrings(graph.node_refs)) {
        const flow = /^view:[^/]+\/flow:(.+)$/.exec(ref), view = /^view:([^/]+)(?:\/|$)/.exec(ref);
        if (flow) scopes.push('flow:' + flow[1]);
        if (view) scopes.push('view:' + view[1]);
        scopes.push(ref);
      }
      for (const scope of scopes) if (required.has(scope)) { affected.add(scope); changedBusiness.add(scope); located = true; }
    }
    if (!located) return [...required.keys()];
  }
  const originalRefs = (item: BlueprintRecord): string[] => [...asStrings(item.verification_refs), ...asStrings(item.evidence_refs),
    String(asRecord(item.provenance)?.source_ref ?? '')];
  const pointerOwner = (doc: BlueprintRecord, ref: string, index: ReadonlyMap<BlueprintRecord, string>): string | undefined => {
    for (let at = ref; at; at = at.slice(0, at.lastIndexOf('/'))) {
      const owner = asRecord(resolveBlueprintPointer(doc, at)?.value);
      if (owner && index.has(owner)) return index.get(owner);
    }
  };
  const answerConsumers = new Map<string, Set<string>>();
  const blueprintFile = projectRoot && nonEmptyString(before.blueprint_id)
    ? questioningEvidencePath(componentBlueprintPath(projectRoot, before.blueprint_id), projectRoot) : undefined;
  const noteAnswerConsumer = (ref: string, scope: string): void => {
    const consumers = answerConsumers.get(ref) ?? new Set<string>();
    consumers.add(scope);
    answerConsumers.set(ref, consumers);
  };
  for (const item of items) for (const ref of originalRefs(item)) {
    const scope = String(item.scope_ref);
    if (authorityRefs.has(ref)) noteAnswerConsumer(ref, scope);
    if ([ref, `method:${ref}`].some(id => changedLinkedFacts.has(id) && !id.startsWith('acceptance:'))) affected.add(scope);
    const fragment = ref.indexOf('#/');
    const pointer = fragment === 0 || fragment > 0 && blueprintFile && questioningEvidencePath(ref, projectRoot) === blueprintFile
      ? ref.slice(fragment + 1) : ref;
    if (!pointer.startsWith('/') || pointer.includes('#') || /:|^\/\//.test(pointer)
      || /^\/(?:generated_graphs|derived_results|review_summary\/questioning)(?:\/|$)/.test(pointer)) continue;
    const oldSource = resolveBlueprintPointer(before, pointer);
    const newSource = resolveBlueprintPointer(current, pointer);
    if (!!oldSource !== !!newSource) {
      if (fragment === -1) return [...required.keys()];
      affected.add(scope);
    }
    if (!oldSource || !newSource) continue;
    const owner = pointerOwner(before, pointer, beforeAddresses);
    if (owner !== pointerOwner(current, pointer, currentAddresses)) {
      if (fragment === -1) return [...required.keys()];
      affected.add(scope);
      continue;
    }
    const oldAddress = asRecord(oldSource.value) && beforeAddresses.get(oldSource.value as BlueprintRecord);
    const newAddress = asRecord(newSource.value) && currentAddresses.get(newSource.value as BlueprintRecord);
    if (!sameQuestioningFact(oldAddress && preciseBefore.has(oldAddress) ? withoutAcceptance(preciseBefore.get(oldAddress)) : oldSource.value,
      newAddress && preciseAfter.has(newAddress) ? withoutAcceptance(preciseAfter.get(newAddress)) : newSource.value, pointer.split('/').at(-1))) {
      affected.add(scope);
      if (owner && authorityRefs.has(owner)) noteAnswerConsumer(owner, scope);
    }
  }
  const identifiers = (value: unknown): Set<string> => {
    const ids = new Set<string>();
    const visit = (input: unknown): void => {
      if (Array.isArray(input)) { input.forEach(visit); return; }
      const record = asRecord(input); if (!record) return;
      for (const [key, child] of Object.entries(record)) {
        if (key.endsWith('_id') && nonEmptyString(child)) ids.add(blueprintComparisonReference(key, child));
        else visit(child);
      }
    }; visit(value); return ids;
  };
  const allIds = new Set([...knownLinkedFacts, ...[...old.values(), ...next.values()].flatMap(value => [...identifiers(value)])]);
  const rawIds = new Map<string, Set<string>>();
  for (const id of allIds) {
    const raw = id.slice(id.indexOf(':') + 1);
    if (!rawIds.has(raw)) rawIds.set(raw, new Set());
    rawIds.get(raw)!.add(id);
  }
  const knownIds = new Set([...allIds, ...required.keys()]);
  const stableReferences = new Set([...beforeAddresses.values(), ...currentAddresses.values()]);
  const sourceKey = (ref: string): string => {
    const separator = ref.indexOf('#');
    return String(questioningEvidencePath(ref, projectRoot)) + (separator < 0 ? '' : ref.slice(separator));
  };
  const preciseSources = new Set(changedDependencies.flatMap(dep => typeof dep === 'string' ? [] : [sourceKey(dep.reference)]));
  let unresolved = false;
  const references = (value: unknown, doc: BlueprintRecord, resolvePointers = false, precise = false): Set<string> => {
    const refs = new Set<string>();
    const visit = (input: unknown, field = '', depth = 0): void => {
      if (typeof input === 'string') {
        const local = knownLinkedFacts.has(input) ? new Set([input]) : new Set([...input.matchAll(/(?:^|[^\p{L}\p{N}._:-])([a-z][a-z0-9_-]*:[\p{L}\p{N}][\p{L}\p{N}._:-]*(?:\/[a-z][a-z0-9_-]*:[\p{L}\p{N}][\p{L}\p{N}._:-]*)*)/gu)]
          .flatMap(match => precise ? [match[1]] : match[1].split('/')).map(normalizeBlueprintAuthorityReference));
        if (field === 'calls' && knownLinkedFacts.has(`method:${input}`)) local.add(`method:${input}`);
        if (field === 'ref' || /_refs?$/.test(field) || ['files', 'decisions_and_gaps', 'needed_by', 'landing'].includes(field)) {
          const pointer = input.startsWith('/') ? input : '/' + input;
          if (resolvePointers && resolveBlueprintPointer(doc, pointer)) {
            const lens = /^\/app_lens\/([^/]+)(?:\/|$)/.exec(pointer);
            const scope = lens ? `app_lens:${lens[1]}` : /^\/discovery\/inputs(?:\/|$)/.test(pointer) ? 'terminology:current_scope_items' : undefined;
            if (scope) {
              if (required.has(scope)) local.add(scope); else unresolved = true;
            } else {
              const preciseOwner = precise && pointerOwner(doc, pointer, doc === before ? beforeAddresses : currentAddresses);
              if (preciseOwner) local.add(preciseOwner);
              const parts = pointer.split('/');
              let located = !!preciseOwner;
              for (let length = parts.length; !located && length > 1; length--) {
                const owner = asRecord(resolveBlueprintPointer(doc, parts.slice(0, length).join('/'))?.value);
                const id = owner && Object.entries(owner).find(([key, value]) => key.endsWith('_id') && nonEmptyString(value));
                if (id && knownIds.has(blueprintComparisonReference(id[0], String(id[1])))) {
                  local.add(blueprintComparisonReference(id[0], String(id[1]))); located = true; break;
                }
              }
              if (!located) unresolved = true;
            }
          } else if (resolvePointers && /^\/(?:(?:design_views|relations|contracts|quality_attributes|data_domains)\/\d+(?:\/|$)|decisions_and_gaps\/(?:decisions|gaps)(?:\/|$)|discovery\/inputs(?:\/|$)|app_lens\/)/.test(pointer)) {
            unresolved = true;
          } else if ((/^(?:source|evidence|verification|knowledge)_refs?$/.test(field) || field === 'files')
            && questioningEvidencePath(input) && /[\\/]|\.[A-Za-z0-9]+(?:#|:|$)/.test(input)) {
            local.add('source:' + questioningEvidencePath(input, projectRoot));
          }
          if (preciseSources.size && /^(?:source|evidence|verification|design_basis|current_state)_refs?$/.test(field)) {
            const key = sourceKey(input);
            if (preciseSources.has(key)) local.add('source-ref:' + key);
          }
          const matches = rawIds.get(input);
          const kind = field.replace(/_refs?$/, '').replace(/^(?:logical|external)_/, '').replace(/_/g, '-');
          const typed = matches && [...matches].filter(ref => ref.startsWith(kind + ':'));
          // A bare ambiguous ID reaches its actual candidate consumers; an unrelated ambiguity is not a global change.
          (typed?.length ? typed : matches)?.forEach(ref => local.add(ref));
          // These fields declare a design landing; slice ownership and asset/source references do not.
          if (resolvePointers && depth === 1 && ['landing', 'target_ref'].includes(field) && nonEmptyString(input)
            && (!local.size || [...local].some(ref => !knownIds.has(ref) && !(precise && stableReferences.has(ref))))) unresolved = true;
        }
        local.forEach(ref => refs.add(ref));
      } else if (Array.isArray(input)) input.forEach(child => visit(child, field, depth));
      else if (asRecord(input)) {
        const row = input as BlueprintRecord;
        const provenance = asRecord(row.provenance);
        const selectedComponentSource = row.kind === 'component_asset_selection' && isComponentId(row.component_ref)
          && nonEmptyString(provenance?.source_ref) ? provenance.source_ref.split('#')[0] : undefined;
        for (const [key, child] of Object.entries(row)) {
          if (key.endsWith('_id')) continue;
          // A named selection consumes that component. Inventory-wide availability still matters for custom choices.
          if (key === 'provenance' && selectedComponentSource && preciseSources.size) {
            visit({ ...provenance, source_ref: `${selectedComponentSource}#${String(row.component_ref)}` }, key, depth + 1);
          } else visit(child, key, depth + 1);
        }
      }
    }; visit(value); return refs;
  };
  const dependencies = new Map<string, Set<string>>();
  for (const ref of changedAuthorities.size ? new Set([...required.keys(), ...changedAuthorities]) : []) {
    const prior = items.filter(item => item.scope_ref === ref).map(item => ({ evidence_refs: item.evidence_refs,
      verification_refs: item.verification_refs, source_ref: asRecord(item.provenance)?.source_ref }));
    unresolved = false;
    dependencies.set(ref, new Set([...references(old.get(ref), oldContent, authorityRefs.has(ref)), ...references(next.get(ref), nextContent, authorityRefs.has(ref)),
      ...[...references(prior, oldContent, true)].filter(source => authorityRefs.has(source) || source.startsWith('source:'))]));
  }
  const expand = (seeds: Iterable<string>, graph: ReadonlyMap<string, Set<string>>): Set<string> => {
    const reached = new Set(seeds);
    for (const ref of reached) graph.get(ref)?.forEach(consumer => reached.add(consumer));
    return reached;
  };
  const preciseRefs = new Map<string, Set<string>>();
  for (const ref of new Set([...preciseBefore.keys(), ...preciseAfter.keys()])) {
    const authority = authorityRefs.has(ref);
    unresolved = false;
    preciseRefs.set(ref, new Set([...references(preciseBefore.get(ref), before, authority, true),
      ...references(preciseAfter.get(ref), current, authority, true)]));
    if (unresolved && changedAuthorities.has(ref)) return [...required.keys()];
  }
  const identities = new Map([...preciseRefs.keys()].map(ref => {
    const member = memberAddress.exec(ref);
    return [ref, member ? [ref, `${member[2]}:${member[3]}`] : [ref]];
  }));
  const preciseGraph = new Map<string, Set<string>>();
  for (const [ref, sources] of preciseRefs) {
    const authority = authorityRefs.has(ref);
    preciseGraph.set(ref, new Set([...preciseRefs].filter(([other, refs]) => other !== ref && (
      (authority || !authorityRefs.has(other)) && identities.get(ref)!.some(id => refs.has(id))
      || authority && !authorityRefs.has(other) && identities.get(other)!.some(id => sources.has(id))
    )).map(([other]) => other)));
  }
  const scopesReached = (seeds: readonly string[], propagate: 'direct' | 'authority' = 'direct'): Set<string> => {
    const reached = new Set<string>();
    const entries = new Set(seeds);
    if (propagate === 'direct') for (const seed of seeds) preciseGraph.get(seed)?.forEach(ref => entries.add(ref));
    for (const entry of propagate === 'authority' ? expand(seeds, preciseGraph) : entries) {
      if (required.has(entry)) reached.add(entry);
      for (const scope of answerConsumers.get(entry) ?? []) if (required.has(scope)) reached.add(scope);
      const member = memberAddress.exec(entry);
      if (!member) continue;
      if (required.has(member[1])) reached.add(member[1]);
      if (member[2] === 'flow' && required.has(`flow:${member[3]}`)) reached.add(`flow:${member[3]}`);
    }
    return reached;
  };
  for (const dependency of changedDependencies) {
    const file = typeof dependency === 'string' ? questioningEvidencePath(dependency, projectRoot) : undefined;
    const exact = typeof dependency === 'string' ? undefined : sourceKey(dependency.reference);
    const matches = (source?: string) => !!source && !!file && (source === file || file.startsWith(source + '/'));
    const related = new Set<string>();
    for (const item of items) {
      if ([...originalRefs(item), String(asRecord(item.review_original)?.path ?? '')].some(ref =>
        !(resolveBlueprintPointer(before, ref) && resolveBlueprintPointer(current, ref))
        && (exact ? exact === sourceKey(ref) : matches(questioningEvidencePath(ref, projectRoot))))) related.add(String(item.scope_ref));
    }
    const located = [...preciseRefs].filter(([, refs]) => [...refs].some(ref => exact
      ? ref === 'source-ref:' + exact
      : ref.startsWith('source:') && matches(ref.slice('source:'.length))));
    scopesReached(located.map(([ref]) => ref)).forEach(scope => related.add(scope));
    if (!related.size) return [...required.keys()];
    related.forEach(scope => affected.add(scope));
  }
  const businessSeeds = [...identities].filter(([, aliases]) => aliases.some(alias => changedBusiness.has(alias))).map(([ref]) => ref);
  for (const [ref, sources] of preciseRefs) {
    if ([...changedLinkedFacts].some(id => sources.has(id) && !id.startsWith('acceptance:'))) businessSeeds.push(ref);
  }
  const changedAcceptance = [...changedLinkedFacts].filter(id => id.startsWith('acceptance:'));
  const acceptanceAuthorities = [...preciseRefs].filter(([ref, sources]) => authorityRefs.has(ref)
    && changedAcceptance.some(id => sources.has(id))).map(([ref]) => ref);
  for (const scope of scopesReached(acceptanceAuthorities)) affected.add(scope);
  const acceptanceConsumers = [...preciseRefs].filter(([ref, sources]) => {
    if (authorityRefs.has(ref) || !changedAcceptance.some(id => sources.has(id))) return false;
    // A view or node can cite a broad verification case without depending on a particular checkpoint.
    // A precise evidence citation or the changed case's own row identifies that dependency.
    if (!ref.startsWith('view:') || memberAddress.exec(ref)?.[2] === 'flow') return true;
    return [preciseBefore.get(ref), preciseAfter.get(ref)].some(row =>
      changedAcceptance.some(id => asStrings(asRecord(row)?.evidence_refs).includes(id)));
  }).map(([ref]) => ref);
  for (const ref of [...acceptanceOwners, ...acceptanceConsumers]) {
    if (required.has(ref)) affected.add(ref);
    const member = memberAddress.exec(ref);
    if (member && required.has(member[1])) affected.add(member[1]);
    if (member?.[2] === 'flow' && required.has(`flow:${member[3]}`)) affected.add(`flow:${member[3]}`);
  }
  for (const item of items) {
    const evidence = asStrings(item.evidence_refs);
    if (changedAcceptance.some(ref => evidence.includes(ref) || evidence.includes(ref.slice('acceptance:'.length)))) affected.add(String(item.scope_ref));
  }
  for (const scope of scopesReached(businessSeeds)) affected.add(scope);
  for (const ref of changedBusiness) if (required.has(ref)) affected.add(ref);
  for (const ref of changedAuthorities) {
    const reached = scopesReached([ref], 'authority');
    // A decision grounded in a specific implementation file has direct evidence consumers.
    const codeSources = [old.get(ref), next.get(ref)].flatMap(value => blueprintSourceReferences(value, projectRoot))
      .filter(source => source.field === 'source_ref' && !source.target.slice(1).includes('/'))
      .map(source => questioningEvidencePath(source.ref, projectRoot)).filter(file => file && /\.(?:ets|ts|tsx|js|jsx|kt|java|swift|go|py|rs|cpp|c|h|hpp|cs|rb|dart)(?:$|[/?])/i.test(file))
      .map(file => 'source:' + file);
    for (const scope of required.keys()) {
      if (codeSources.some(source => dependencies.get(scope)?.has(source))) reached.add(scope);
    }
    // A shared document can locate an otherwise unplaced edit, but cannot expand a known landing.
    if (!reached.size) for (const scope of required.keys()) {
      if ([...dependencies.get(ref) ?? []].some(source => source.startsWith('source:') && dependencies.get(scope)?.has(source))) reached.add(scope);
    }
    if (!reached.size) return [...required.keys()];
    for (const scope of reached) affected.add(scope);
  }
  return [...required.keys()].filter(ref => affected.has(ref));
}

export function renderQuestioningResultInstructions(blueprint: BlueprintRecord, providerId: string, selected?: readonly string[], previous?: BlueprintRecord): string[] {
  const existing = asRecords(previous?.items);
  const assigned = new Set(selected ?? mandatoryQuestioningScopes(blueprint));
  const scopes = [...requiredQuestioningScopes(blueprint)].filter(([ref]) => assigned.has(ref)).map(([ref, kind]) => {
    const id = existing.find(item => item.scope_ref === ref && nonEmptyString(item.question_id))?.question_id ?? questioningId(kind, ref);
    return `- ${ref}（${kind}；question_id=${String(id)}，机器已给出）`;
  });
  const unchanged = [...unchangedViewQuestioningScopes(blueprint)].filter(([ref]) => !selected || selected.includes(ref))
    .map(([ref, refs]) => `- ${ref}：须核实不变声明及其依据（answered_with_evidence，evidence_refs 至少含其一：${refs.join(', ') || '（未声明）'}）`);
  const lens = APP_LENS_QUESTIONS.filter(question => !assigned.has(`app_lens:${question}`));
  return [
    `质询方标识 provider_id：${providerId}`,
    `只返回现有 questioning JSON 的 items[]。每项业务必填：${BLUEPRINT_SCHEMA.$defs.questioningItem.required.join(' / ')}，另给 scope_kind / scope_ref / disposition / verification_refs；answered_with_evidence 另需 answer 与 evidence_refs。`,
    `provenance 必须是 JSON 对象，必填 ${BLUEPRINT_SCHEMA.$defs.questioningItem.properties.provenance.required.join(' / ')}；evidence_strength 取 ${BLUEPRINT_SCHEMA.$defs.questioningItem.properties.provenance.properties.evidence_strength.enum.join(' / ')}。依据本次实际核过的原件填写来源和证据强度。`,
    renderBlueprintFieldResponsibilities(),
    `disposition只能使用以下合法值：${DISPOSITIONS.join(' / ')}；不要用open等其它拼写。`,
    '',
    QUESTIONING_COUNTEREXAMPLE_RULE,
    QUESTIONING_SCOPE_HEADING,
    ...scopes,
    ...(lens.length ? [`首审用这些 App 视角查漏：${lens.join('、')}。相关义务已有独立结论时可省略重复行；发现实际反例仍交回该 scope 及具体依据。`] : []),
    '每个实际复核项都在 evidence_refs 或 verification_refs 引用具体决定、稳定地址或精确字段指针，定位结论所据的义务和事实。',
    '适用视图、流程、关系、具体承诺和未闭合发现逐项实答。通用 app_lens 行用于定位与查漏，相关实际义务已有独立结论时可省略重复行。只交回本轮实际复核的范围；未选中的旧结论沿用原题、原答与原件。同引未变的需求文档不能证明受影响。同一 scope 的仍开放旧反例和独立新反例写在同一条内。用紧凑JSON返回，不写临时结果或复述完整材料。',
    '用原需求逐项核对引文和预期是否指向同一对象、独立验收 ID 和适用观察通道。逐处核对名称、所指对象和可见标题原文。名称有分歧时查原文、前序需求、图和路由证据；写出每种读法下动作后的观察、所取读法和理由。实际名称或标题与预期不同，需有证据确认同一对象才能记满足；否则列差异，必需证据不足的记未验。无标题时只取有来源的可见特征。若认为某句只适用于成功或失败，引用支撑适用条件的原句或裁决。导航先列动作前的实际入口链，再沿栈执行原文要求的移除动作。移除范围包含起始页时，一并移除该页，核其已知前驱能否成为栈顶。确认能兼顾原句且可达时，直接给出带依据的栈顶、保留和移除项，并核该结果分支的其它交接承诺。首审也按这些事实检查你自己提出的修法；返修复核同样检查旧意见及修法直接影响的每个承诺，即使蓝图和 AC 已一起照旧意见改写。确实无法兼顾原句时，在设计对照中披露分叉并按证据较强的读法继续；涉及真实授权或外部契约的变化仍由有权方处理。参考图按既有来源核验并保留到施工/视觉验收。',
    '当实际写入与清空作用于同一持久状态、分别承担本次用户承诺时，核对操作开始和完成允许的顺序、实际落盘与结果消费者。沿当前 flow 的具体 mutation、对应验收与用例分支，或同一现有合同中的明确顺序保证给出独立裁决。若引用合同，给出能证明有关操作先后的具体原文，并在回执引用两侧各自的 P0 或可定位的验收分支。重复同一操作的幂等与不同操作间的顺序是两项承诺。若两操作不可能冲突，引用各操作和相关验收位置说明约束来源。只核对真实触发或承诺的生命周期；没有正向依据的通用事件由独立方判断是否适用。',
    '同一通道可以承担不同义务。按原需求分别核对输入映射和默认值、生产写入与读回、外部界面与导航、可见时间变化和真实调用次数。逐项核对 P0 的动作和断言，多个 UI 义务可以共用同一动作，各自的预期结果须有可观察的断言。结果页出现可以证明导航；持久状态和调用次数须由能读取实际值的应用内测试承担，应用内测试即使在真机执行也归 unit。不同 CU 的局部同号及多个目标共用同一完整定义可按实际消费范围保留。',
    '当前义务遗漏或混写、证据通道无法观察所承诺的结果、产品设计存在实质矛盾或违反本次授权时，在对应 scope 给 blocker，写清原文或相冲突的设计出处、条目位置与实际后果。核对动作发生时必需的生产者、接收者、触发、交接或清理是否成立。例如选卡页首次进入时若拿不到用户刚选的银行和卡型，就无法列出本行卡片，选卡、同意协议及进入验证码的承诺也无法兑现。该缺口须判 blocker 并交设计作者。当前必须裁决的需求或授权沿既有未决决定与权限处理。',
    '指称具体改动越权、无法编译或关键用例无法执行前，逐文件和行为核对本轮材料中的原请求排除、实际发给施工者的签发写界，以及同一材料的范围、编译、注册或运行原件。蓝图或 CU 没逐项列出某文件，只能证明登记漏项。确认已授权且没有可证实的实质后果时，在原答卷给责任方非阻断备注。范围或编译 PASS 仅证明该检查覆盖的事实，仍须逐项判断产品、测试注册和业务实测，引用实际材料支持剩余的否决。',
    '设计已明确义务、可观察通道及生产行为时，以设计原文完成 answered_with_evidence。例如已明确选卡页首次进入时从路由参数或已签发的只读流程接口取得本次银行和卡型，具体参数名可以交施工。将应交责任 CU 计划的执行细节单独在 answer 另起一行，格式为「施工交接 acceptance:AC-编号：具体前置条件、动作和预期观察」，并把同一个 acceptance:ID 加入 verification_refs。同号验收出现在不同 CU 时，同时在 verification_refs 给该验收条目的精确字段指针。只有具体测试 API、定位或注入方式、数据前置和用例步骤未定时按施工交接处理。若产品承诺本身缺失，仍须否决并由设计作者补回原 AC。可选表达建议保留在答复中。远期决定沿原 owner、needed-by 和解除条件记录；其依赖未变时复用原结论。',
    ...(unchanged.length ? ['', '## verified_unchanged 视图', ...unchanged] : []),
  ];
}

export function createIndependentQuestioningResult(input: {
  providerId: string;
  authoredBy: string;
  items: BlueprintRecord[];
  previous?: BlueprintRecord;
}): BlueprintRecord {
  return independentQuestioningEnvelope({ items: input.items }, input.providerId, input.authoredBy, input.previous);
}

/** Read only the existing structured result, never infer a verdict from prose. */
export function parseIndependentQuestioningOutput(output: string): BlueprintRecord {
  const decode = (text: string): BlueprintRecord | undefined => {
    const value: unknown = JSON.parse(text);
    return Array.isArray(value) ? { items: value } : asRecord(value);
  };
  const questioning = (value: BlueprintRecord | undefined): BlueprintRecord | undefined => {
    const result = asRecord(asRecord(value?.review_summary)?.questioning) ?? asRecord(value?.questioning) ?? value;
    return result && Array.isArray(result.items) && result.items.every(item => !!asRecord(item)) ? result : undefined;
  };
  let parsed: BlueprintRecord | undefined;
  try { parsed = questioning(decode(output)); }
  catch {
    const fences = [...output.matchAll(/^ {0,3}(`{3,}|~{3,})([^\r\n]*)\r?$/gm)];
    const prose: string[] = [];
    let offset = 0;
    const include = (result: BlueprintRecord | undefined): void => {
      if (!result) return;
      if (parsed) throw new Error('独立质询须交回唯一的结构化结论。');
      parsed = result;
    };
    for (let index = 0; index < fences.length; index++) {
      const open = fences[index];
      prose.push(output.slice(offset, open.index));
      let closing = index + 1;
      while (closing < fences.length && (fences[closing][2].trim()
        || fences[closing][1][0] !== open[1][0] || fences[closing][1].length < open[1].length)) closing++;
      const close = fences[closing];
      const body = output.slice(open.index! + open[0].length, close?.index);
      index = closing;
      offset = close ? close.index! + close[0].length : output.length;
      const looksJson = /^[\[{]/.test(body.trimStart());
      const json = /^\s*json(?:\s|$)/i.test(open[2]) || !open[2].trim() && looksJson;
      if (!json && !looksJson) continue;
      let result: BlueprintRecord | undefined;
      try { result = questioning(decode(body)); }
      catch (error) {
        if (json) throw new Error(`独立质询 JSON 围栏不可解析：${(error as Error).message}`);
      }
      if ((json || result) && (!result || !close)) {
        throw new Error('独立质询 JSON 围栏须完整交回 questioning 对象或 items 数组。');
      }
      include(result);
    }
    prose.push(output.slice(offset));
    // A legacy object outside the fences is also a possible reply.
    for (const text of prose) {
      let result: BlueprintRecord | undefined;
      try { result = questioning(decode(text)); }
      catch { result = questioning(extractJsonObjectFromText(text) ?? undefined); }
      include(result);
    }
  }
  if (!parsed) {
    throw new Error('独立质询必须返回现有 questioning JSON 对象及 items 数组；自然语言总结不能签发结果。');
  }
  const declaredIds = new Map<string, unknown>();
  for (const item of asRecords(parsed.items)) if (nonEmptyString(item.question_id)) {
    if (declaredIds.has(item.question_id) && declaredIds.get(item.question_id) !== item.scope_ref) {
      throw new Error(`独立质询 question_id 重复占用不同范围：${item.question_id}。`);
    }
    declaredIds.set(item.question_id, item.scope_ref);
  }
  return parsed;
}

export function independentQuestioningEnvelope(result: BlueprintRecord, providerId: string, authoredBy: unknown, previous?: BlueprintRecord): BlueprintRecord {
  if (!nonEmptyString(providerId) || providerId === authoredBy) throw new Error('质询 provider 必须独立于蓝图编写方。');
  const priorItems = asRecords(previous?.items);
  const items = asRecords(result.items).map(item => ({ ...item,
    question_id: priorItems.find(prior => prior.scope_kind === item.scope_kind && prior.scope_ref === item.scope_ref && nonEmptyString(prior.question_id))?.question_id
      ?? questioningId(item.scope_kind, item.scope_ref) }));
  return { ...result, items, status: 'complete', provider_id: providerId, isolated_context: true, writes_ssot: false };
}

function counterexampleSourceExists(blueprint: BlueprintRecord, item: BlueprintRecord, evidence?: {
  projectRoot: string; readSignedFile: (file: string) => string | null | undefined;
} | null): boolean {
  const verificationRefs = asStrings(item.verification_refs);
  if (!verificationRefs.some(nonEmptyString)) return false;
  // Earlier signed requests allowed a nonempty verification reference without a specific locator.
  if (evidence === null) return true;
  const content = blueprintAuthorContent(blueprint);
  let addresses: Map<string, BlueprintRecord>;
  try { addresses = stableAddressIndex(content); } catch { return false; }
  return [...verificationRefs, ...asStrings(item.evidence_refs)].some(ref => {
    if (ref === item.scope_ref || ref.startsWith('blueprint:') && !ref.startsWith('blueprint:/')) return false;
    const isScope = (row: unknown) => row === addresses.get(String(item.scope_ref))
      || item.scope_kind === 'flow' && `flow:${String(asRecord(row)?.flow_id)}` === item.scope_ref;
    if (addresses.has(ref) && !isScope(addresses.get(ref))) return true;
    const pointer = ref.replace(/^(?:blueprint:|#)(?=\/)/, '');
    const source = pointer.startsWith('/') && resolveBlueprintPointer(content, pointer);
    if (source && !isScope(source.value)) return true;
    if (ref.startsWith('acceptance:')) {
      const id = ref.slice('acceptance:'.length);
      const matches = [...addresses.values()].flatMap(row => ['criteria', 'boundaries', 'performance']
        .flatMap(key => asRecords(asRecord(row.acceptance)?.[key])).filter(criterion => criterion.id === id));
      if (matches.length === 1) return true;
    }
    const file = evidence && questioningEvidencePath(ref, evidence.projectRoot);
    if (!file || !/#L?\d|:\d/i.test(ref)) return false;
    const original = evidence.readSignedFile(file);
    return original !== undefined && questioningEvidenceMatches(file, ref, evidence.projectRoot, original);
  });
}

export function mergeIndependentQuestioningResult(blueprint: BlueprintRecord, result: BlueprintRecord, providerId: string,
  previous?: BlueprintRecord, selected: readonly string[] = [...requiredQuestioningScopes(blueprint).keys()],
  original?: { path: string; sha256: string }, signed?: SignedQuestioningScopes,
  evidence?: Parameters<typeof counterexampleSourceExists>[2]): BlueprintRecord {
  const prior = asRecords(previous?.items);
  const scopes = requiredQuestioningScopes(blueprint);
  const fresh = normalizeQuestioningItems(blueprint, asRecords(result.items), signed).flatMap(item => {
    const old = prior.find(row => row.scope_ref === item.scope_ref && row.scope_kind === item.scope_kind);
    const outside = scopes.get(String(item.scope_ref)) === item.scope_kind && !selected.includes(String(item.scope_ref));
    if (outside && item.disposition === 'blocker' && (!nonEmptyString(item.answer) || !counterexampleSourceExists(blueprint, item, evidence))) return [];
    if (outside && previous && item.disposition !== 'blocker') return [];
    const copy = { ...item }; delete copy.review_original;
    if (outside && old?.disposition === 'blocker') {
      if (old.question === item.question && old.answer === item.answer) return [];
      const oldSource = asRecord(old.review_original)?.path;
      copy.answer = [`仍开放的原质询：${String(old.question)}`, String(old.answer ?? ''), oldSource, `本次反例：${String(item.answer)}`].filter(nonEmptyString).join('\n');
      copy.verification_refs = [...new Set([...asStrings(old.verification_refs), ...asStrings(item.verification_refs)])];
      copy.evidence_refs = [...new Set([...asStrings(old.evidence_refs), ...asStrings(item.evidence_refs)])];
    }
    return [original ? { ...copy, review_original: original } : copy];
  });
  const current = new Set(fresh.filter(item => scopes.get(String(item.scope_ref)) === item.scope_kind)
    .map(item => String(item.scope_ref)));
  const retained = prior.filter(item => scopes.get(String(item.scope_ref)) === item.scope_kind
    && !selected.includes(String(item.scope_ref)) && !current.has(String(item.scope_ref)));
  const positions = new Map(prior.map((item, index) => [item.scope_ref, index]));
  const items = [...retained, ...fresh].sort((a, b) =>
    (positions.get(a.scope_ref) ?? prior.length) - (positions.get(b.scope_ref) ?? prior.length));
  return independentQuestioningEnvelope({ ...result, items }, providerId,
    asRecord(blueprint.review_summary)?.authored_by, previous);
}

/** Called only after the caller confirms a real isolated invocation completed. */
export function archiveIndependentQuestioningOutput(blueprintPath: string, outputPath: string, output: string | Buffer): void {
  if (path.resolve(blueprintPath) === path.resolve(outputPath)) throw new Error('质询原件不能覆盖蓝图。');
  fs.mkdirSync(path.dirname(outputPath), { recursive: true });
  if (fs.existsSync(outputPath)) {
    if (!fs.readFileSync(outputPath).equals(Buffer.from(output))) throw new Error('本次质询原件已存在且与真实返回不同。');
  } else fs.writeFileSync(outputPath, output, { flag: 'wx' });
}

export interface QuestioningOriginalRef { path: string; sha256: string }

export function questioningOriginalRef(projectRoot: string, file: string, bytes: Buffer = fs.readFileSync(file)): QuestioningOriginalRef {
  return { path: path.relative(projectRoot, file).replace(/\\/g, '/'), sha256: crypto.createHash('sha256').update(bytes).digest('hex') };
}

export function publishedQuestioningRef(blueprint: BlueprintRecord): QuestioningOriginalRef | undefined {
  const review = asRecord(blueprint.review_summary);
  const original = asRecord(review?.questioning);
  if (asRecord(review?.admission)?.status === 'pass' && nonEmptyString(original?.path)
    && typeof original.sha256 === 'string' && /^[a-f0-9]{64}$/.test(original.sha256)) {
    return { path: original.path, sha256: original.sha256 };
  }
}

/** A direct provider supplies its own isolation declaration and real structured answer. */
export function readDirectQuestioningResult(blueprint: BlueprintRecord, bytes: Buffer, reference: QuestioningOriginalRef): BlueprintRecord {
  const result = parseIndependentQuestioningOutput(bytes.toString('utf8'));
  const authoredBy = asRecord(blueprint.review_summary)?.authored_by;
  if (result.status !== 'complete' || result.isolated_context !== true || result.writes_ssot === true
    || !nonEmptyString(result.provider_id) || result.provider_id === authoredBy) return result;
  return mergeIndependentQuestioningResult(blueprint, result, result.provider_id, undefined, undefined, reference);
}

export interface PublishedBlueprintQuestioning { result?: BlueprintRecord; issues: QuestioningValidationIssue[] }

const missingQuestioning = () => issue('blueprint_questioning_provider_missing', '$.review_summary.questioning',
  '送评审前必须有已完成的独立质询结果。');

export function readPublishedBlueprintQuestioning(projectRoot: string, blueprint: BlueprintRecord, canonicalPath: string): PublishedBlueprintQuestioning {
  const reference = publishedQuestioningRef(blueprint);
  if (!reference) return { issues: [missingQuestioning()] };
  try {
    const file = realProjectPath(projectRoot, reference.path, '独立质询原件');
    let bytes: Buffer;
    try { bytes = fs.readFileSync(file); }
    catch (error) {
      if ((error as NodeJS.ErrnoException).code === 'ENOENT') return { issues: [] };
      throw error;
    }
    if (path.relative(canonicalPath, file) === '' || questioningOriginalRef(projectRoot, file, bytes).sha256 !== reference.sha256) {
      throw new Error('原件字节与发布摘要不同。');
    }
    if (/(?:^|\/)goal-runs\/[^/]+\/phases\/(?:initial-design-questioning|design-repair-questioning)\//.test(reference.path)) {
      const { readPublishedManagedQuestioning } = require('./design-repair-unattended') as typeof import('./design-repair-unattended');
      return readPublishedManagedQuestioning(projectRoot, file, blueprint, canonicalPath);
    }
    const result = readDirectQuestioningResult(blueprint, bytes, reference);
    return { result, issues: questioningValidationIssues(blueprint, result, projectRoot) };
  } catch (error) {
    return { issues: [issue('blueprint_questioning_provider_missing', '$.review_summary.questioning',
      `独立质询已发布原件 ${reference.path} 不可核实：${(error as Error).message}`)] };
  }
}

/** A complete report can still explicitly deny the design. */
export function independentQuestioningBlockers(result?: BlueprintRecord | null): BlueprintRecord[] {
  return asRecords(result?.items).filter(item => item.disposition === 'blocker');
}

export function attachedQuestioningBlockers(blueprint: BlueprintRecord, result: BlueprintRecord): BlueprintRecord[] {
  const scopes = requiredQuestioningScopes(blueprint);
  const items = asRecords(result.items);
  return items.filter(item => item.disposition === 'blocker' && nonEmptyString(item.scope_ref) && scopes.get(item.scope_ref) === item.scope_kind
    && nonEmptyString(item.scope_kind) && (nonEmptyString(item.question) || nonEmptyString(item.answer)
      && (asStrings(item.evidence_refs).length > 0 || asStrings(item.verification_refs).length > 0))
    && items.filter(other => other.scope_ref === item.scope_ref && other.scope_kind === item.scope_kind).length === 1);
}

function questioningRowId(value: unknown): string | undefined {
  const row = asRecord(value);
  if (!row) return undefined;
  const named = getId(row, 'id', 'name', 'class');
  if (named) return named;
  const keys = Object.keys(row).filter(key => key.endsWith('_id') && nonEmptyString(row[key]));
  return keys.length === 1 ? getId(row, keys[0]) : undefined;
}

/** Locate what a denial asks the author to verify, independent of wording or report coordinates. */
export function questioningRepairTargets(blueprint: BlueprintRecord, projectRoot: string, blueprintPath: string,
  findings: readonly BlueprintRecord[]): Map<BlueprintRecord, string[]> {
  const result = new Map<BlueprintRecord, string[]>();
  if (!findings.length) return result;
  const content = blueprintAuthorContent(blueprint, true);
  let addresses: ReturnType<typeof stableAddressIndex>;
  try { addresses = stableAddressIndex(content); } catch { return result; }
  addresses.delete(`blueprint:${String(content.blueprint_id)}`);
  const anchors = new Map<unknown, string>([...addresses].map(([address, row]) => [row, address]));
  const acceptanceTargets = new Map<string, string[]>();
  for (const [address, row] of addresses) {
    const acceptance = asRecord(row.acceptance);
    for (const section of ['criteria', 'boundaries', 'performance']) {
      const rows = asRecords(acceptance?.[section]);
      for (const item of rows) {
        if (!nonEmptyString(item.id)) continue;
        const target = blueprintAcceptanceAddress(address, section, item.id);
        for (const ref of [`acceptance:${item.id}`, target]) {
          acceptanceTargets.set(ref, [...(acceptanceTargets.get(ref) ?? []), target]);
        }
        if (rows.filter(row => row.id === item.id).length === 1) anchors.set(item, target);
      }
    }
  }
  const file = questioningEvidencePath(blueprintPath, projectRoot);
  for (const finding of findings) {
    const targets = [...asStrings(finding.verification_refs), ...asStrings(finding.evidence_refs)].flatMap(ref => {
      const acceptance = acceptanceTargets.get(ref);
      if (acceptance?.length === 1) return acceptance;
      if (addresses.has(ref)) return [ref];
      const fragment = ref.indexOf('#/');
      const pointer = fragment === 0 || fragment > 0 && questioningEvidencePath(ref, projectRoot) === file
        ? ref.slice(fragment + 1) : ref.replace(/^blueprint:(?=\/)/, '');
      if (!resolveBlueprintPointer(content, pointer) || !pointer) return [];
      for (let at = pointer; at; at = at.slice(0, at.lastIndexOf('/'))) {
        let value = resolveBlueprintPointer(content, at)?.value;
        const anchor = anchors.get(value);
        if (!anchor) continue;
        const segments = pointer === at ? [] : pointer.slice(at.length + 1).split('/');
        if (segments.some(field => /^(?:provenance|evidence_refs|verification_refs)$/.test(field))) return [];
        const stableFields: string[] = [];
        let prefix = at;
        for (const segment of segments) {
          prefix += `/${segment}`;
          const child = resolveBlueprintPointer(content, prefix)?.value;
          if (Array.isArray(value)) {
            const id = questioningRowId(child);
            if (!id || value.filter(row => questioningRowId(row) === id).length !== 1) break;
            stableFields.push(`@${id.replace(/~/g, '~0').replace(/\//g, '~1')}`);
          } else stableFields.push(segment);
          value = child;
        }
        return [stableFields.length ? `${anchor}#/${stableFields.join('/')}` : anchor];
      }
      return [];
    });
    result.set(finding, [...new Set(targets)].filter(target => target !== finding.scope_ref
      && !(finding.scope_kind === 'flow' && target.endsWith(`/${String(finding.scope_ref)}`))).sort());
  }
  return result;
}

export type QuestioningValidationIssue = BlueprintIssue & { scope_ref?: string; item_question?: string; original?: QuestioningOriginalRef };

export function isIndependentQuestioningIssue(problem: BlueprintIssue): boolean {
  return problem.id.startsWith('blueprint_questioning_') || /^\$\.items(?:\[|$)/.test(problem.path)
    || problem.path.startsWith('$.review_summary.questioning');
}

export function validateBlueprintQuestioning(blueprint: BlueprintRecord, questioning?: BlueprintRecord, projectRoot?: string): QuestioningValidationIssue[] {
  const out: QuestioningValidationIssue[] = [];
  const review = asRecord(blueprint.review_summary);
  if (!questioning || questioning.status !== 'complete') return [missingQuestioning()];
  if (questioning.isolated_context !== true || !nonEmptyString(questioning.provider_id)) {
    out.push(issue('blueprint_questioning_not_independent', '$', '质询 provider 必须标识独立且使用隔离上下文。'));
  }
  if (questioning.provider_id === review?.authored_by) {
    out.push(issue('blueprint_questioning_self_attested', '$.provider_id', '蓝图编写方不得自证质询 PASS。'));
  }
  const items = asRecords(questioning.items);
  if (items.length === 0) {
    out.push(issue('blueprint_questioning_items_missing', '$.items', '质询必须逐项记录问题与处置。'));
  }
  const requiredScopes = requiredQuestioningScopes(blueprint);
  const unchangedScopes = unchangedViewQuestioningScopes(blueprint);
  const covered = new Set<string>();
  items.forEach((item, index) => {
    const base = `$.items[${index}]`;
    for (const field of BLUEPRINT_SCHEMA.$defs.questioningItem.required as string[]) {
      if (field !== 'provenance' && !nonEmptyString(item[field])) out.push(issue('blueprint_questioning_item_incomplete', `${base}.${field}`, `质询项缺 ${field}。`));
    }
    const scopeKind = String(item.scope_kind ?? '');
    const scopeRef = String(item.scope_ref ?? '');
    if (!nonEmptyString(item.scope_kind) || !nonEmptyString(item.scope_ref) || requiredScopes.get(scopeRef) !== scopeKind) {
      out.push(issue('blueprint_questioning_scope_invalid', `${base}.scope_ref`, `质询 scope 无法映射到当前蓝图：kind=${scopeKind}, ref=${scopeRef}。`));
    } else if (covered.has(scopeRef)) {
      out.push(issue('blueprint_questioning_scope_duplicate', `${base}.scope_ref`, `质询 scope 重复：${scopeRef}。`));
    } else {
      covered.add(scopeRef);
    }
    const disposition = String(item.disposition);
    if (!(DISPOSITIONS as readonly string[]).includes(disposition)) {
      out.push(issue('blueprint_questioning_disposition_invalid', `${base}.disposition`, '质询 disposition 非法。'));
    }
    if (disposition === 'blocker') {
      out.push(issue('blueprint_admission_false_pass', `${base}.disposition`,
        `独立质询尚有实质否定（${scopeRef}）：${String(item.question ?? '')}；${String(item.answer ?? '')}`));
    }
    if (disposition === 'answered_with_evidence' && (asStrings(item.evidence_refs).length === 0 || !nonEmptyString(item.answer))) {
      out.push(issue('blueprint_questioning_evidence_missing', base, 'answered_with_evidence 必须有证据回答与 evidence_refs。'));
    }
    const writeInteraction = unansweredWriteInteraction(blueprint, item);
    if (writeInteraction.length) out.push(issue('blueprint_questioning_evidence_missing', base,
      `质询 ${scopeRef} 尚未给出同一持久状态的操作（${writeInteraction.join('、')}）及各自 P0 结果之间的独立裁决。引用相关用例分支、可定位的合同顺序依据，或引用各操作及验收位置解释为何无法发生冲突。`));
    // M7：verified_unchanged 视图的质询义务是"核实不变声明与其依据"，只能以证据作答；
    // 用 not_applicable/open_decision 打发等于把不变声明变成无人核实的自证。
    if (unchangedScopes.has(scopeRef)) {
      if (disposition !== 'answered_with_evidence') {
        out.push(issue(
          'blueprint_questioning_unchanged_not_verified',
          `${base}.disposition`,
          `verified_unchanged 视图 ${scopeRef} 的质询义务是核实不变声明与依据，必须 answered_with_evidence（实际 ${disposition}）。`,
        ));
      } else {
        // 且必须核实的是**这份**不变依据，不能拿任意无关证据充数。
        const declared = unchangedScopes.get(scopeRef)!;
        const answered = asStrings(item.evidence_refs);
        if (declared.length > 0 && !answered.some(ref => declared.some(need => questioningEvidenceMatches(need, ref, projectRoot)))) {
          out.push(issue(
            'blueprint_questioning_unchanged_evidence_unrelated',
            `${base}.evidence_refs`,
            `verified_unchanged 视图 ${scopeRef} 的质询证据与其声明的不变依据无交集（声明=${declared.join(', ')}；质询=${answered.join(', ') || '(空)'}）；核实必须针对该视图交出的依据。`,
          ));
        }
      }
    }
    if (asStrings(item.verification_refs).length === 0) {
      out.push(issue('blueprint_questioning_verification_missing', `${base}.verification_refs`, '质询项必须有 verification_refs。'));
    }
    if (!asRecord(item.provenance)) out.push(issue('blueprint_provenance_missing', `${base}.provenance`, 'provenance 必须是对象。'));
  });
  for (const [scopeRef, scopeKind] of requiredScopes) {
    if (!covered.has(scopeRef) && questioningAnswerRequired(blueprint, scopeRef, scopeKind)) {
      out.push({ ...issue('blueprint_questioning_coverage_missing', '$.items', `缺少 ${scopeKind} 质询覆盖：${scopeRef}。`),
        scope_ref: scopeRef });
    }
  }
  if (questioning.writes_ssot === true) {
    out.push(issue('blueprint_questioning_parallel_ssot', '$.writes_ssot', '质询报告是过程证据，不能成为新 SSOT。'));
  }
  return out;
}

export function questioningValidationIssues(blueprint: BlueprintRecord, result: BlueprintRecord, projectRoot?: string): QuestioningValidationIssue[] {
  const items = asRecords(result.items);
  const scopes = requiredQuestioningScopes(blueprint);
  const issues = validateBlueprintQuestioning(blueprint, result, projectRoot);
  const validatedPaths = new Set(issues.map(problem => problem.path));
  const schema = BLUEPRINT_SCHEMA.$defs.questioning;
  const schemaIssues = validateLiteSchema(result, schema, BLUEPRINT_SCHEMA, '$')
    .filter(problem => !validatedPaths.has(problem.path) && ![...validatedPaths].some(path => path.endsWith('.provenance') && problem.path.startsWith(path + '.')))
    .map(problem => issue('component_blueprint_schema_invalid', problem.path, problem.message));
  return [...issues, ...schemaIssues]
    .map(problem => {
      const at = /\.items\[(\d+)\]/.exec(problem.path);
      if (!at) return problem;
      const item = items[Number(at[1])];
      return { ...problem, ...(nonEmptyString(item?.scope_ref) ? { scope_ref: item.scope_ref } : {}),
        ...(asRecord(item?.review_original) ? { original: asRecord(item.review_original) as unknown as QuestioningOriginalRef } : {}),
        ...(item && scopes.get(String(item.scope_ref)) !== item.scope_kind && nonEmptyString(item.question) ? { item_question: item.question } : {}) };
    });
}

const QUESTIONING_VALIDATION_FEEDBACK = '上次独立答卷的完整校验结果（路径基于合并已保留条目后的答卷）：\n';
export const QUESTIONING_VALIDATION_REPAIR = '在上轮原件中按 scope_ref 和问题定位，修复校验指出的具体问题并保留成立的结论和证据。本轮核源发现相关事实变化时，复核受影响的结论。纠正或移除无法附着的行；若无重选范围且无新发现，交回空 items，由框架保留有效条目。';

export function renderQuestioningValidationFeedback(issues: readonly QuestioningValidationIssue[]): string {
  return issues.some(issue => issue.id !== 'blueprint_admission_false_pass') ? QUESTIONING_VALIDATION_FEEDBACK + JSON.stringify(issues, null, 2) : '';
}

export function repeatedQuestioningValidation(issues: readonly QuestioningValidationIssue[], material: readonly unknown[], instruction: string): boolean {
  const delivered = material.find((part): part is string => typeof part === 'string' && part.startsWith(QUESTIONING_VALIDATION_FEEDBACK));
  if (!issues.length || !delivered || !instruction.includes(delivered)) return false;
  // Row indexes and question text locate feedback in the answer. The validator's facts identify the error.
  const facts = (rows: readonly QuestioningValidationIssue[]) => rows.map(({ id, severity, path, message, scope_ref, evidence }) =>
    stableStringify({ id, severity, path: path.replace(/\.items\[\d+\]/, '.items[]'), message, scope_ref, evidence })).sort();
  try { return stableStringify(facts(issues)) === stableStringify(facts(JSON.parse(delivered.slice(QUESTIONING_VALIDATION_FEEDBACK.length)))); }
  catch { return false; }
}
