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
import { validateProvenanceRecord } from './blueprint-provenance';
import { APP_LENS_QUESTIONS, isApplicableView, isChangedView } from './blueprint-views';
import { stableStringify } from './phase-evidence-manifest';
import { resolveBlueprintReaderSource } from './blueprint-reader-guide';
import { blueprintAcceptanceAddress, blueprintReviewAnchor, stableAddressIndex } from './blueprint-addressing';
import { evaluateDerivedConclusionFreshness } from './derived-conclusion-freshness';
import { componentBlueprintPath } from './component-blueprint-path';
import { blueprintMethodRef } from './blueprint-method-projection';
import { isInsideProjectRoot, realProjectPath } from './project-relative-path';
import { isComponentId } from './component-assets';

/** Compare declared evidence paths without opening them or treating a Windows drive as a URI scheme. */
export function questioningEvidencePath(ref: string, projectRoot?: string): string | undefined {
  let file = ref.replace(/\\/g, '/').split(/#|:(?=\d)/)[0];
  if (!file || /^[A-Za-z][A-Za-z0-9+.-]*:/.test(file) && !/^[A-Za-z]:\//.test(file)) return undefined;
  if (projectRoot && !path.isAbsolute(file) && !path.win32.isAbsolute(file)) file = path.resolve(projectRoot, file).replace(/\\/g, '/');
  return path.posix.normalize(file).replace(/^([A-Z]):/, (_, drive: string) => drive.toLowerCase() + ':');
}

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
    const value = location && resolveBlueprintReaderSource(blueprint, location)?.value;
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

export type QuestioningDependencyChange = string | { reference: string; authorOnly?: true };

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
  const authorities = [
    { section: 'decisions_and_gaps', key: 'decisions', id: 'decision_id' },
    { section: 'decisions_and_gaps', key: 'gaps', id: 'gap_id' },
    { key: 'contracts', id: 'contract_id' },
    { section: 'discovery', key: 'facts', id: 'fact_id' },
    { key: 'quality_attributes', id: 'qa_id' },
    { key: 'data_domains', id: 'data_domain_id' },
  ];
  const normalizeReference = (ref: string): string => ref.replace(/^data_domain:/, 'data-domain:');
  const address = (key: string, id: string): string => {
    id = normalizeReference(id);
    const kind = key.slice(0, -3).replace(/_/g, '-');
    return id.startsWith(kind + ':') ? id : `${kind}:${id}`;
  };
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
    for (const { section, key, id } of authorities) {
      for (const row of asRecords(section ? asRecord(content[section])?.[key] : content[key])) {
        if (nonEmptyString(row[id])) {
          const ref = address(id, row[id]);
          authorityRefs.add(ref);
          if (out.has(ref)) duplicateAuthority = true;
          out.set(ref, row);
        }
      }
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
  const invalid = validateBlueprintQuestioning({ ...before, review_summary: { ...asRecord(before.review_summary), questioning: previous } }, projectRoot)
    .filter(error => error.id !== 'blueprint_admission_false_pass' && error.id !== 'blueprint_questioning_coverage_missing');
  const invalidIndexes = new Set(invalid.flatMap(error => {
    const index = /\.items\[(\d+)\]/.exec(error.path); return index ? [Number(index[1])] : [];
  }));
  for (const [ref, kind] of required) {
    const candidates = items.filter(item => item.scope_ref === ref);
    // A stable open decision is still the independent answer. Existing admission handles current owner work.
    if (revisitFindings && (candidates.length !== 1 && (candidates.length > 1 || questioningAnswerRequired(current, ref, kind))
      || candidates.some(item => item.disposition === 'blocker')
      || asRecords(previous.items).some((item, index) => invalidIndexes.has(index) && item.scope_ref === ref))) affected.add(ref);
  }
  const global = (doc: BlueprintRecord): BlueprintRecord => {
    const copy = blueprintAuthorContent(doc);
    for (const key of ['design_views', 'relations', 'app_lens', 'reader_guide', 'review_summary']) delete copy[key];
    const app = { ...asRecord(doc.app_lens) }; for (const question of APP_LENS_QUESTIONS) delete app[question];
    if (Object.keys(app).length) copy.app_lens = app;
    // Derived graph bytes do not add business authority; compare their source entries instead.
    delete copy.generated_graphs;
    for (const { section, key } of authorities) {
      if (section) { const record = asRecord(copy[section]); if (record) delete record[key]; }
      else delete copy[key];
    }
    const discovery = asRecord(copy.discovery); if (discovery) delete discovery.inputs;
    for (const section of ['discovery', 'decisions_and_gaps']) if (asRecord(copy[section]) && !Object.keys(copy[section] as BlueprintRecord).length) delete copy[section];
    return copy;
  };
  if (!sameQuestioningFact(global(before), global(current))) return [...required.keys()];
  const changedAuthorities = new Set<string>();
  for (const { section, key, id } of authorities) {
    const rows = (doc: BlueprintRecord): unknown => section ? asRecord(doc[section])?.[key] : doc[key];
    const oldRows = rows(oldContent), nextRows = rows(nextContent);
    if (stableStringify(oldRows) === stableStringify(nextRows)) continue;
    for (const values of [oldRows, nextRows]) {
      if (values === undefined) continue;
      if (!Array.isArray(values) || values.some(row => !asRecord(row) || !nonEmptyString(row[id]))) return [...required.keys()];
      const ids = values.map(row => address(id, String(row[id])));
      if (new Set(ids).size !== ids.length) return [...required.keys()];
    }
    const refs = [...asRecords(oldRows), ...asRecords(nextRows)].map(row => address(id, String(row[id])));
    for (const ref of refs) if (!sameQuestioningFact(old.get(ref), next.get(ref))) {
      changedAuthorities.add(ref); changedBusiness.add(ref);
    }
  }
  const summary = (doc: BlueprintRecord): BlueprintRecord => {
    const copy = { ...asRecord(blueprintAuthorContent(doc).review_summary) }; delete copy.reader_guide; return copy;
  };
  if (!sameQuestioningFact(summary(before), summary(current))) {
    for (const ref of required.keys()) if (ref.startsWith('view:')) { affected.add(ref); changedBusiness.add(ref); }
  }
  const oldGuide = asRecords(asRecord(asRecord(before.review_summary)?.reader_guide)?.sections);
  const newGuide = asRecords(asRecord(asRecord(current.review_summary)?.reader_guide)?.sections);
  for (let index = 0; index < Math.max(oldGuide.length, newGuide.length); index++) {
    if (sameQuestioningFact(oldGuide[index], newGuide[index])) continue;
    let located = false;
    for (const [doc, section] of [[before, oldGuide[index]], [current, newGuide[index]]] as const) {
      for (const pointer of asStrings(section?.source_refs)) {
        const view = /^\/design_views\/(\d+)(?:\/runtime_data_flows\/(\d+))?/.exec(pointer);
        const relation = /^\/relations\/(\d+)/.exec(pointer), lens = /^\/app_lens\/([^/]+)/.exec(pointer);
        if (view) {
          const target = asRecords(doc.design_views)[Number(view[1])];
          if (target && required.has(`view:${target.view_id}`)) { affected.add(`view:${target.view_id}`); located = true; }
          const flow = view[2] && asRecords(target?.runtime_data_flows)[Number(view[2])];
          if (flow && required.has(`flow:${flow.flow_id}`)) affected.add(`flow:${flow.flow_id}`);
        } else if (relation) {
          const target = asRecords(doc.relations)[Number(relation[1])];
          if (target && required.has(`relation:${target.relation_id}`)) { affected.add(`relation:${target.relation_id}`); located = true; }
        } else if (lens && required.has(`app_lens:${lens[1]}`)) { affected.add(`app_lens:${lens[1]}`); located = true; }
      }
    }
    if (!located) for (const ref of required.keys()) if (ref.startsWith('view:')) affected.add(ref);
  }
  // Hand-authored sequence content is displayed authority when current; its precise owners retain independent review.
  const visibleSequences = (doc: BlueprintRecord): Map<string, BlueprintRecord> => new Map(asRecords(doc.generated_graphs)
    .filter(graph => graph.format === 'mermaid' && /^\s*sequenceDiagram\b/.test(String(graph.content))
      && asRecords(doc.derived_results).some(result => result.result_id === graph.graph_id && evaluateDerivedConclusionFreshness(result, doc).current))
    .map(graph => [String(graph.graph_id), graph]));
  const oldSequences = visibleSequences(before), nextSequences = visibleSequences(current);
  for (const id of new Set([...oldSequences.keys(), ...nextSequences.keys()])) {
    if (stableStringify(asRecords(before.generated_graphs).find(graph => String(graph.graph_id) === id))
      === stableStringify(asRecords(current.generated_graphs).find(graph => String(graph.graph_id) === id))) continue;
    let located = false;
    for (const [doc, graph] of [[before, oldSequences.get(id)], [current, nextSequences.get(id)]] as const) {
      if (!graph) continue;
      const index = stableAddressIndex(doc);
      for (const ref of asStrings(graph.node_refs)) {
        if (!index.has(ref)) continue;
        const flow = /^view:[^/]+\/flow:(.+)$/.exec(ref), view = /^view:([^/]+)(?:\/|$)/.exec(ref);
        const scopes = [flow && `flow:${flow[1]}`, view && `view:${view[1]}`, ref];
        for (const scope of scopes) if (scope && required.has(scope)) { affected.add(scope); changedBusiness.add(scope); located = true; }
      }
    }
    if (!located) return [...required.keys()];
  }
  // A reader guide's source_digest refresh alone is a new projection identity, not a new business fact.
  const originalRefs = (item: BlueprintRecord): string[] => [...asStrings(item.verification_refs), ...asStrings(item.evidence_refs),
    String(asRecord(item.provenance)?.source_ref ?? '')];
  const pointerOwner = (doc: BlueprintRecord, ref: string, index: ReadonlyMap<BlueprintRecord, string>): string | undefined => {
    for (let at = ref; at; at = at.slice(0, at.lastIndexOf('/'))) {
      const owner = asRecord(resolveBlueprintReaderSource(doc, at)?.value);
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
    const oldSource = resolveBlueprintReaderSource(before, pointer);
    const newSource = resolveBlueprintReaderSource(current, pointer);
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
        if (key.endsWith('_id') && nonEmptyString(child)) ids.add(address(key, child));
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
          .flatMap(match => precise ? [match[1]] : match[1].split('/')).map(normalizeReference));
        if (field === 'calls' && knownLinkedFacts.has(`method:${input}`)) local.add(`method:${input}`);
        if (field === 'ref' || /_refs?$/.test(field) || ['files', 'decisions_and_gaps', 'needed_by', 'landing'].includes(field)) {
          const pointer = input.startsWith('/') ? input : '/' + input;
          if (resolvePointers && resolveBlueprintReaderSource(doc, pointer)) {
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
                const owner = asRecord(resolveBlueprintReaderSource(doc, parts.slice(0, length).join('/'))?.value);
                const id = owner && Object.entries(owner).find(([key, value]) => key.endsWith('_id') && nonEmptyString(value));
                if (id && knownIds.has(address(id[0], String(id[1])))) {
                  local.add(address(id[0], String(id[1]))); located = true; break;
                }
              }
              if (!located) unresolved = true;
            }
          } else if (resolvePointers && /^\/(?:(?:design_views|relations|contracts|quality_attributes|data_domains)\/\d+(?:\/|$)|decisions_and_gaps\/(?:decisions|gaps)(?:\/|$)|discovery\/(?:facts|inputs)(?:\/|$)|app_lens\/)/.test(pointer)) {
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
      verification_refs: item.verification_refs, provenance: item.provenance }));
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
    if (typeof dependency === 'string' || !dependency.authorOnly) for (const item of items) {
      if ([...originalRefs(item), String(asRecord(item.review_original)?.path ?? '')].some(ref =>
        !(resolveBlueprintReaderSource(before, ref) && resolveBlueprintReaderSource(current, ref))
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
    const codeSources = [old.get(ref), next.get(ref)].flatMap(value => {
      const provenance = asRecord(asRecord(value)?.provenance);
      const file = provenance?.source_kind === 'code' && nonEmptyString(provenance.source_ref)
        ? questioningEvidencePath(provenance.source_ref, projectRoot) : undefined;
      return file ? ['source:' + file] : [];
    });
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

export function renderQuestioningResultInstructions(blueprint: BlueprintRecord, providerId: string, selected?: readonly string[]): string[] {
  const existing = asRecords(asRecord(asRecord(blueprint.review_summary)?.questioning)?.items);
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
    `只返回现有 questioning JSON 的 items[]。每项业务必填：${BLUEPRINT_SCHEMA.$defs.questioningItem.required.join(' / ')}，另给 scope_kind / scope_ref / disposition / verification_refs / provenance；answered_with_evidence 另需 answer 与 evidence_refs。`,
    renderBlueprintFieldResponsibilities(),
    `disposition只能使用以下合法值：${DISPOSITIONS.join(' / ')}；不要用open等其它拼写。`,
    '',
    QUESTIONING_COUNTEREXAMPLE_RULE,
    QUESTIONING_SCOPE_HEADING,
    ...scopes,
    ...(lens.length ? [`首审用这些 App 视角查漏：${lens.join('、')}。相关义务已有独立结论时可省略重复行；发现实际反例仍交回该 scope 及具体依据。`] : []),
    '每个实际复核项都在 evidence_refs 或 verification_refs 引用具体决定、稳定地址或精确字段指针，定位结论所据的义务和事实。',
    '适用视图、流程、关系、具体承诺和未闭合发现逐项实答。通用 app_lens 行用于定位与查漏，相关实际义务已有独立结论时可省略重复行。只交回本轮实际复核的范围；未选中的旧结论沿用原题、原答与原件。同引未变的需求文档不能证明受影响。同一 scope 的仍开放旧反例和独立新反例写在同一条内。用紧凑JSON返回，不写临时结果或复述完整材料。',
    '用原需求逐项核对引文和预期是否指向同一对象、独立验收 ID 和适用观察通道。遇到近义名称或同一词在不同位置可能转指，定向读前序需求、实际页面标题和路由调用，用宿主证据给出对象对应，再逐句核对所有当前适用原文和可观察结果。若认为某句只适用于成功或失败，引用支撑适用条件的原句或裁决。导航先列动作前的实际入口链，再沿栈执行原文要求的移除动作。移除范围包含起始页时，一并移除该页，核其已知前驱能否成为栈顶。确认能兼顾原句且可达时，直接给出带依据的栈顶、保留和移除项，并核该结果分支的其它交接承诺。首审也按这些事实检查你自己提出的修法；返修复核同样检查旧意见及修法直接影响的每个承诺，即使蓝图和 AC 已一起照旧意见改写。证据仍不足或确实找不到兼顾原句的解法时，沿既有未决决定交回具体缺口。参考图按既有来源核验并保留到施工/视觉验收。',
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
    const source = pointer.startsWith('/') && resolveBlueprintReaderSource(content, pointer);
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
    if (outside && old && item.disposition !== 'blocker') return [];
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
  const current = new Set(fresh.map(item => String(item.scope_ref)));
  const retained = prior.filter(item => scopes.get(String(item.scope_ref)) === item.scope_kind
    && !selected.includes(String(item.scope_ref)) && !current.has(String(item.scope_ref)));
  const positions = new Map(prior.map((item, index) => [item.scope_ref, index]));
  const items = [...retained, ...fresh].sort((a, b) =>
    (positions.get(a.scope_ref) ?? prior.length) - (positions.get(b.scope_ref) ?? prior.length));
  return independentQuestioningEnvelope({ ...result, items }, providerId,
    asRecord(blueprint.review_summary)?.authored_by, previous);
}

/** Called only after the caller confirms a real isolated invocation completed. */
export function archiveIndependentQuestioningOutput(blueprintPath: string, outputPath: string, output: string): void {
  if (path.resolve(blueprintPath) === path.resolve(outputPath)) throw new Error('质询原件不能覆盖蓝图。');
  fs.mkdirSync(path.dirname(outputPath), { recursive: true });
  if (fs.existsSync(outputPath)) {
    if (fs.readFileSync(outputPath, 'utf8') !== output) throw new Error('本次质询原件已存在且与真实返回不同。');
  } else fs.writeFileSync(outputPath, output, { encoding: 'utf8', flag: 'wx' });
}

export function applyIndependentQuestioningOutput(
  blueprintPath: string, outputPath: string, output: string, providerId: string, projectRoot?: string,
): BlueprintRecord {
  archiveIndependentQuestioningOutput(blueprintPath, outputPath, output);
  const result = parseIndependentQuestioningOutput(output);
  const blueprint = asRecord(YAML.parse(fs.readFileSync(blueprintPath, 'utf8')));
  if (!blueprint) throw new Error('蓝图不可解析，无法回填真实质询结果。');
  const review = asRecord(blueprint.review_summary) ?? {};
  let questioning = mergeIndependentQuestioningResult(blueprint, result, providerId, asRecord(review.questioning));
  // Managed invocations already bind the exact before-image, completion and write snapshots.
  const invocationDir = path.dirname(outputPath), phasesDir = path.dirname(path.dirname(invocationDir));
  if (projectRoot && path.basename(phasesDir) === 'phases') {
    const runDir = path.dirname(phasesDir);
    const { readDesignQuestioningOriginal, reusableDesignQuestioning, signedDesignQuestioningMaterial } = require('./design-repair-unattended') as typeof import('./design-repair-unattended');
    const { readExecutionRequestOriginal, sessionEvents } = require('./session-execution-handoff') as typeof import('./session-execution-handoff');
    const events = sessionEvents(runDir);
    const start = events.find(event => event.type === 'agent_invoke_start' && event.invoke_id === path.basename(invocationDir));
    const original = start && readDesignQuestioningOriginal(runDir, start, events, projectRoot);
    const verified = original && reusableDesignQuestioning({ ...original, projectRoot, blueprintPath, blueprint });
    if (verified) questioning = verified;
    else if (original?.requireCounterexampleSources ?? (start?.handoff_request && hasQuestioningCounterexampleSourceRule(
      signedDesignQuestioningMaterial(readExecutionRequestOriginal(runDir, start.invoke_id, events))))) {
      throw new Error('本次已签质询缺少可核原件，按原质询责任重新核验。');
    }
  }
  if (projectRoot && typeof blueprint.blueprint_id === 'string') {
    const { componentBlueprintPath } = require('./component-blueprint-path') as typeof import('./component-blueprint-path');
    const { enumerateCanonicalChangeUnits } = require('./change-unit-path') as typeof import('./change-unit-path');
    if (path.resolve(blueprintPath) === path.resolve(componentBlueprintPath(projectRoot, blueprint.blueprint_id))
      && enumerateCanonicalChangeUnits(projectRoot, blueprint.blueprint_id).some(unit =>
        asRecord(unit.changeUnit.component_blueprint_ref)?.revision === blueprint.revision)) return questioning;
    // Bound revisions retain their bytes; the current evaluation reads this invocation's original result.
  }
  blueprint.review_summary = { ...review, questioning };
  const temporary = `${blueprintPath}.tmp-${process.pid}-questioning`;
  try {
    fs.writeFileSync(temporary, YAML.stringify(blueprint), { encoding: 'utf8', flag: 'wx' });
    fs.renameSync(temporary, blueprintPath);
  } finally { if (fs.existsSync(temporary)) fs.rmSync(temporary); }
  return questioning;
}

/** A complete report can still explicitly deny the design; schema success is not acceptance. */
export function independentQuestioningBlockers(blueprint: BlueprintRecord): BlueprintRecord[] {
  return asRecords(asRecord(asRecord(blueprint.review_summary)?.questioning)?.items).filter(item => item.disposition === 'blocker');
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
  const content = blueprintAuthorContent(blueprint, false, true);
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
        for (const ref of [`acceptance:${item.id}`, target, `#${blueprintReviewAnchor(target)}`]) {
          acceptanceTargets.set(ref, [...(acceptanceTargets.get(ref) ?? []), target]);
        }
        if (rows.filter(row => row.id === item.id).length === 1) anchors.set(item, target);
      }
    }
  }
  const file = questioningEvidencePath(blueprintPath, projectRoot);
  const reviewFile = questioningEvidencePath(path.join(path.dirname(blueprintPath), 'component-blueprint.review.md'), projectRoot);
  for (const finding of findings) {
    const targets = [...asStrings(finding.verification_refs), ...asStrings(finding.evidence_refs)].flatMap(ref => {
      const reviewFragment = ref.indexOf('#design-');
      const acceptance = acceptanceTargets.get(reviewFragment > 0 && questioningEvidencePath(ref, projectRoot) === reviewFile
        ? ref.slice(reviewFragment) : ref);
      if (acceptance?.length === 1) return acceptance;
      if (addresses.has(ref)) return [ref];
      const fragment = ref.indexOf('#/');
      const pointer = fragment === 0 || fragment > 0 && questioningEvidencePath(ref, projectRoot) === file
        ? ref.slice(fragment + 1) : ref.replace(/^blueprint:(?=\/)/, '');
      if (!resolveBlueprintReaderSource(content, pointer) || !pointer) return [];
      for (let at = pointer; at; at = at.slice(0, at.lastIndexOf('/'))) {
        let value = resolveBlueprintReaderSource(content, at)?.value;
        const anchor = anchors.get(value);
        if (!anchor) continue;
        const segments = pointer === at ? [] : pointer.slice(at.length + 1).split('/');
        if (segments.some(field => /^(?:provenance|evidence_refs|verification_refs)$/.test(field))) return [];
        const stableFields: string[] = [];
        let prefix = at;
        for (const segment of segments) {
          prefix += `/${segment}`;
          const child = resolveBlueprintReaderSource(content, prefix)?.value;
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

export function validateBlueprintQuestioning(blueprint: BlueprintRecord, projectRoot?: string): BlueprintIssue[] {
  const out: BlueprintIssue[] = [];
  const review = asRecord(blueprint.review_summary);
  const questioning = asRecord(review?.questioning);
  if (!questioning || questioning.status !== 'complete') {
    return [issue('blueprint_questioning_provider_missing', '$.review_summary.questioning', '送评审前必须有已完成的独立质询结果。')];
  }
  if (questioning.isolated_context !== true || !nonEmptyString(questioning.provider_id)) {
    out.push(issue('blueprint_questioning_not_independent', '$.review_summary.questioning', '质询 provider 必须标识独立且使用隔离上下文。'));
  }
  if (questioning.provider_id === review?.authored_by) {
    out.push(issue('blueprint_questioning_self_attested', '$.review_summary.questioning.provider_id', '蓝图编写方不得自证质询 PASS。'));
  }
  const items = asRecords(questioning.items);
  if (items.length === 0) {
    out.push(issue('blueprint_questioning_items_missing', '$.review_summary.questioning.items', '质询必须逐项记录问题与处置。'));
  }
  const requiredScopes = requiredQuestioningScopes(blueprint);
  const unchangedScopes = unchangedViewQuestioningScopes(blueprint);
  const covered = new Set<string>();
  items.forEach((item, index) => {
    const base = `$.review_summary.questioning.items[${index}]`;
    for (const field of BLUEPRINT_SCHEMA.$defs.questioningItem.required as string[]) {
      if (!nonEmptyString(item[field])) out.push(issue('blueprint_questioning_item_incomplete', `${base}.${field}`, `质询项缺 ${field}。`));
    }
    const scopeKind = String(item.scope_kind ?? '');
    const scopeRef = String(item.scope_ref ?? '');
    if (!['view', 'relation', 'flow', 'app_lens', 'terminology'].includes(scopeKind) || requiredScopes.get(scopeRef) !== scopeKind) {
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
    out.push(...validateProvenanceRecord(item.provenance, `${base}.provenance`));
  });
  for (const [scopeRef, scopeKind] of requiredScopes) {
    if (!covered.has(scopeRef) && questioningAnswerRequired(blueprint, scopeRef, scopeKind)) {
      out.push(issue('blueprint_questioning_coverage_missing', '$.review_summary.questioning.items', `缺少 ${scopeKind} 质询覆盖：${scopeRef}。`));
    }
  }
  if (questioning.writes_ssot === true) {
    out.push(issue('blueprint_questioning_parallel_ssot', '$.review_summary.questioning.writes_ssot', '质询报告是过程证据，不能成为新 SSOT。'));
  }
  return out;
}
