import * as crypto from 'crypto';
import { relCatalog, relGlossary } from '../../config';
import {
  BlueprintIssue,
  BlueprintRecord,
  asRecord,
  asRecords,
  asStrings,
  issue,
  nonEmptyString,
} from './component-blueprint-model';
import { currentScopeItems, resolveCurrentScopeSource, sameCurrentScopeItem, type CurrentScopeItem } from './blueprint-requirement-traceability';
import { blueprintEvidencePath, blueprintSourceReferences, isDeclaredBlueprintFile, isOwnBlueprintSource } from './blueprint-provenance';
import { resolveAdmittedModules } from './component-assets';
import { loadGlossary, lookupTerm } from './glossary-parser';
import { createAppViewInstances } from './blueprint-views';
import { currentBlueprintSliceId } from './blueprint-admission';

export function stableJson(value: unknown): string {
  if (Array.isArray(value)) return `[${value.map(stableJson).join(',')}]`;
  if (value && typeof value === 'object') {
    const record = value as Record<string, unknown>;
    return `{${Object.keys(record).sort().map(key => `${JSON.stringify(key)}:${stableJson(record[key])}`).join(',')}}`;
  }
  return JSON.stringify(value);
}

/** Bind frozen inputs and actual source locators, leaving design wording and live bytes to their own checks. */
export function fingerprintBlueprintSources(blueprint: BlueprintRecord): string {
  const currentScopeSources = currentScopeItems(blueprint).map(item => ({
    item_id: item.item_id,
    kind: item.kind,
    source_ref: item.source_ref,
    source_revision: item.source_revision ?? asRecord(item.provenance)?.source_revision ?? null,
    source_sha256: item.source_sha256 ?? null,
    source_kind: asRecord(item.provenance)?.source_kind ?? null,
    evidence_strength: asRecord(item.provenance)?.evidence_strength ?? null,
  }));
  const adopted = blueprintSourceReferences(blueprint).filter(source => {
    if (source.target.startsWith('/discovery/inputs/current_scope_items/')) return false;
    if (isOwnBlueprintSource(source.ref, blueprint)) return false;
    const file = blueprintEvidencePath(source.ref);
    return /^https?:\/\//i.test(source.ref) || !!file && isDeclaredBlueprintFile(file, source.field);
  }).map(({ field: _field, path: _path, ...source }) => stableJson(source));
  const normalized = {
    sources: [...new Set(adopted)].sort(),
    current_scope_items: currentScopeSources.map(stableJson).sort(),
  };
  return `sha256:${crypto.createHash('sha256').update(stableJson(normalized)).digest('hex')}`;
}

/** Use the existing source resolver; an unreadable source stays visible for its original validator. */
export function prepareBlueprintSourceItems(projectRoot: string, sourceRefs: readonly string[], observedAt: string): CurrentScopeItem[] {
  return [...new Set(sourceRefs)].map(sourceRef => {
    let sourceSha: string | undefined;
    try { sourceSha = resolveCurrentScopeSource(projectRoot, sourceRef).source_sha256; }
    catch { /* Keep the source and missing hash so the shared validator reports the actual gap. */ }
    return {
      item_id: `requirement:${crypto.createHash('sha256').update(sourceRef).digest('hex')}`,
      kind: 'requirement', source_ref: sourceRef,
      ...(sourceSha ? { source_sha256: sourceSha } : {}),
      provenance: { source_kind: 'requirement', source_ref: sourceRef, observed_at: observedAt,
        evidence_strength: 'authoritative', extraction_method: 'runtime_requirement_source' },
    };
  });
}

/** Prepare known structure before authoring; no applicability, decision or answer is inferred. */
export function prepareBlueprintDesignDraft(blueprint: BlueprintRecord | undefined, context: {
  blueprintId: string; componentId?: string; sourceRef?: string; observedAt?: string;
  currentScopeItems?: readonly CurrentScopeItem[];
  preserveScopeItems?: boolean;
  replacedScopeItems?: readonly CurrentScopeItem[];
}): BlueprintRecord {
  const draft = structuredClone(blueprint ?? {});
  if (draft.artifact === undefined) draft.artifact = 'component-blueprint@1';
  if (draft.blueprint_id === undefined) draft.blueprint_id = context.blueprintId;
  if (draft.component_id === undefined) draft.component_id = context.componentId ?? context.blueprintId;
  if (draft.revision === undefined) draft.revision = 1;
  if (draft.design_views === undefined || Array.isArray(draft.design_views)) {
    const views = asRecords(draft.design_views);
    const generated = createAppViewInstances(Object.fromEntries(views.map(view => [String(view.view_id), view])));
    draft.design_views = [
      ...(Array.isArray(draft.design_views) ? draft.design_views : []).map(value => {
        const view = asRecord(value);
        return view ? { ...generated.find(seed => seed.view_id === view.view_id), ...view } : value;
      }),
      ...generated.filter(seed => !views.some(view => view.view_id === seed.view_id)),
    ];
  }
  if (draft.discovery === undefined) draft.discovery = {};
  const discovery = asRecord(draft.discovery);
  if (discovery) {
    if (discovery.inputs === undefined) discovery.inputs = { current_scope_items: [] };
    const inputsRecord = asRecord(discovery.inputs);
    if (inputsRecord && (inputsRecord.current_scope_items === undefined || Array.isArray(inputsRecord.current_scope_items))) {
      const previousItems = inputsRecord.current_scope_items === undefined ? [] : inputsRecord.current_scope_items as unknown[];
      const items = previousItems.filter(item => !context.replacedScopeItems?.some(earlier => sameCurrentScopeItem(earlier, item as CurrentScopeItem)));
      for (const item of context.currentScopeItems ?? []) {
        if (context.preserveScopeItems) {
          const index = items.findIndex(existing => asRecord(existing)?.item_id === item.item_id);
          if (index >= 0) items[index] = structuredClone(item);
          else items.push(structuredClone(item));
          continue;
        }
        const current = asRecords(items).find(existing => existing.source_ref === item.source_ref);
        if (current) {
          if (current.source_sha256 === undefined && item.source_sha256) current.source_sha256 = item.source_sha256;
        } else items.push(structuredClone(item));
      }
      inputsRecord.current_scope_items = items;
    }
    if (discovery.requirement_traceability === undefined) discovery.requirement_traceability = [];
  }
  for (const key of ['relations', 'contracts', 'providers', 'derived_results']) if (draft[key] === undefined) draft[key] = [];
  if (draft.decisions_and_gaps === undefined) draft.decisions_and_gaps = { decisions: [], gaps: [] };
  if (draft.app_lens === undefined) draft.app_lens = {};
  if (draft.review_summary === undefined) draft.review_summary = {};
  return draft;
}

export interface TermFact {
  term: string;
  canonical_module: string;
  confidence: string;
  easily_confused_with: string[];
  extraction_method: string;
}

export function terminologyFacts(blueprint: BlueprintRecord, projectRoot: string): TermFact[] {
  return readTerminology(blueprint, projectRoot).terms;
}

export function validateTerminologyFacts(blueprint: BlueprintRecord, projectRoot?: string, architecture?: import('../../config').ArchitectureDsl | null): BlueprintIssue[] {
  return readTerminology(blueprint, projectRoot, architecture).issues;
}

function readTerminology(blueprint: BlueprintRecord, projectRoot?: string, architecture?: import('../../config').ArchitectureDsl | null): {
  terms: TermFact[]; issues: BlueprintIssue[];
} {
  const group = asRecord(blueprint.decisions_and_gaps);
  const mappings = asRecords(group?.decisions).flatMap((row, index) => row.kind === 'terminology_mapping' ? [{ row, index }] : []);
  const gaps = asRecords(group?.gaps);
  const glossaryPath = projectRoot && relGlossary(projectRoot);
  const catalogPath = projectRoot && relCatalog(projectRoot);
  const glossaryRefs = glossaryPath && blueprintSourceReferences(blueprint)
    .filter(source => !mappings.some(mapping => source.path.startsWith(`$.decisions_and_gaps.decisions[${mapping.index}].`)))
    .filter(source => blueprintEvidencePath(source.ref) === glossaryPath && source.ref.includes('#')) || [];
  if (!mappings.length && !glossaryRefs.length) return { terms: [], issues: [] };
  const issues: BlueprintIssue[] = [];
  const terms = new Map<string, TermFact>();
  const seen = new Set<string>();
  const admitted = projectRoot ? resolveAdmittedModules(projectRoot, blueprint, architecture) : undefined;
  const glossary = projectRoot ? loadGlossary(projectRoot) : undefined;
  const currentSliceId = currentBlueprintSliceId(blueprint);
  const report = (at: string, term: string, message: string, severity: 'BLOCKER' | 'WARN' = 'BLOCKER') =>
    issues.push(issue('terminology_facts_confirmed', at, `术语「${term}」：${message}`, severity));
  const exact = (term: string) => {
    const match = glossary?.ok ? lookupTerm(glossary.glossary, term) : undefined;
    return match?.matched_as === 'exact' ? match.term : undefined;
  };
  const isAdmitted = (module: string) => !admitted || admitted.modules.has(module);
  for (const source of glossaryRefs) {
    const term = source.ref.slice(source.ref.indexOf('#') + 1);
    if (terms.has(term)) continue;
    const hit = exact(term);
    if (!hit || !isAdmitted(hit.canonical_module)) {
      report(source.path, term, `${source.ref} 必须定位词典中的精确词条与获准模块；需要消歧时登记 terminology_mapping 决定。`);
      continue;
    }
    terms.set(term, { term, canonical_module: hit.canonical_module, confidence: 'high', extraction_method: 'glossary_exact',
      easily_confused_with: hit.easily_confused_with.map(item => item.module) });
  }
  for (const { row, index } of mappings) {
    const at = `$.decisions_and_gaps.decisions[${index}]`;
    const term = String(row.term ?? '');
    const method = String(row.extraction_method ?? '');
    const fail = (message: string, severity: 'BLOCKER' | 'WARN' = 'BLOCKER') => report(at, term, message, severity);
    if (!term.trim() || !nonEmptyString(row.canonical_module) || !['high', 'medium', 'low'].includes(String(row.confidence))
      || !Array.isArray(row.easily_confused_with) || asStrings(row.easily_confused_with).length !== row.easily_confused_with.length
      || !nonEmptyString(row.source_ref) || !nonEmptyString(row.extraction_method)) {
      fail('terminology_mapping 必须声明 term、canonical_module、confidence、easily_confused_with、extraction_method 和 source_ref。');
      continue;
    }
    if (seen.has(term)) {
      fail('同一术语只登记一次消歧决定。');
      continue;
    }
    seen.add(term);
    const module = row.canonical_module;
    const locator = blueprintEvidencePath(row.source_ref);
    if (projectRoot && locator !== glossaryPath && locator !== catalogPath) {
      fail('source_ref 必须指向实际配置的 glossary 或 module catalog。');
      continue;
    }
    if (!isAdmitted(module) || terms.has(term) && terms.get(term)!.canonical_module !== module) {
      fail(`canonical_module=${module} 不对应获准模块或与已引用精确词条冲突。`);
      continue;
    }
    if (projectRoot && locator === glossaryPath && (!row.source_ref.includes('#') || !exact(row.source_ref.split('#')[1]))) {
      fail('glossary 来源必须定位真实词条。');
      continue;
    }
    const candidate = { term, canonical_module: module, confidence: String(row.confidence),
      easily_confused_with: asStrings(row.easily_confused_with), extraction_method: method };
    if (row.confidence === 'high') {
      if (projectRoot && (locator !== glossaryPath || exact(term)?.canonical_module !== module)) {
        fail('high 只能由 glossary 精确命中且 canonical_module 一致时直确认；否则降为 medium|low 并请用户确认。');
        continue;
      }
      terms.set(term, { ...candidate, extraction_method: 'glossary_exact' });
      continue;
    }
    if (method === 'user_confirmed') {
      terms.set(term, candidate);
      continue;
    }
    if (method === 'headless_assumed') {
      fail('headless 自动继续（headless_assumed），入 must-review；不得记为 user_confirmed，也不回写 glossary。', 'WARN');
      terms.set(term, candidate);
      continue;
    }
    const decisionRef = `decision:${String(row.decision_id)}`;
    const termGaps = gaps.filter(gap => asStrings(gap.verification_refs).includes(decisionRef));
    const neededNow = termGaps.some(gap => gap.needed_by === currentSliceId || gap.status === 'blocker');
    const parked = nonEmptyString(currentSliceId) && !neededNow
      && termGaps.find(gap => gap.status === 'open_decision' && nonEmptyString(gap.needed_by) && gap.needed_by !== currentSliceId);
    if (parked) {
      fail(`${String(row.confidence)} 置信度未确认，已由 gap ${String(parked.gap_id)} 停放到远期切片 ${String(parked.needed_by)}；进入该切片前须确认并记 user_confirmed。`, 'WARN');
    } else {
      fail(`${String(row.confidence)} 置信度未经用户确认（extraction_method=${method}）；仅远期使用时可登记 open_decision gap 引用 ${decisionRef}。`);
    }
  }
  return { terms: [...terms.values()], issues };
}
