import * as path from 'path';
import { featuresDirPath, relComponentIndex } from '../../config';
import {
  BlueprintIssue,
  BlueprintRecord,
  asRecord,
  asRecords,
  asStrings,
  issue,
  nonEmptyString,
} from './component-blueprint-model';

const SOURCE_KEYS = new Set(['source_ref', 'source_refs', 'current_state_ref', 'evidence_refs', 'design_basis_refs', 'verification_refs']);
const OUTSIDE_DESIGN_KEYS = new Set(['derived_results', 'facts', 'reader_guide', 'review_summary', 'requirement_traceability', 'knowledge_assets']);
const ID_KEYS = ['view_id', 'node_id', 'flow_id', 'relation_id', 'decision_id', 'gap_id', 'contract_id', 'item_id', 'conflict_id',
  'qa_id', 'data_domain_id', 'provider_id', 'graph_id', 'operation_id', 'dto_id', 'field_id', 'mapping_id', 'step_id', 'id'];

/** Shared address parsing for design dependencies and signed evidence. */
export function blueprintEvidencePath(ref: string, projectRoot?: string): string | undefined {
  let file = ref.replace(/\\/g, '/').split(/#|:(?=\d)/)[0];
  if (!file || /^[A-Za-z][A-Za-z0-9+.-]*:/.test(file) && !/^[A-Za-z]:\//.test(file)) return undefined;
  if (projectRoot && !path.isAbsolute(file) && !path.win32.isAbsolute(file)) file = path.resolve(projectRoot, file).replace(/\\/g, '/');
  return path.posix.normalize(file).replace(/^([A-Z]):/, (_, drive: string) => drive.toLowerCase() + ':');
}

export function isDeclaredBlueprintFile(path: string, field: string): boolean {
  return /[/.]/.test(path) || ['source_ref', 'source_refs', 'current_state_ref'].includes(field);
}

export function isOwnBlueprintSource(ref: string, blueprint: BlueprintRecord, projectRoot?: string): boolean {
  const file = blueprintEvidencePath(ref);
  if (file === 'component-blueprint.yaml') return true;
  if (projectRoot && file && nonEmptyString(blueprint.blueprint_id)) {
    const own = path.join(featuresDirPath(projectRoot), blueprint.blueprint_id, 'blueprint', 'component-blueprint.yaml');
    if (!path.win32.isAbsolute(file) || path.isAbsolute(file)) return path.relative(own, path.resolve(projectRoot, file)) === '';
    return false;
  }
  return !!file && nonEmptyString(blueprint.blueprint_id) && ('/' + file).endsWith(
      `/${blueprint.blueprint_id}/blueprint/component-blueprint.yaml`);
}

interface BlueprintSourceReference {
  ref: string;
  target: string;
  field: string;
  path: string;
  revision?: string;
  sha256?: string;
  asset?: string;
}

/** Keep the source attached to the stable design position where it is used. */
export function blueprintSourceReferences(value: unknown, projectRoot?: string): BlueprintSourceReference[] {
  const out: BlueprintSourceReference[] = [];
  const componentIndex = projectRoot && blueprintEvidencePath(relComponentIndex(projectRoot));
  const visit = (value: unknown, target: string, at: string): void => {
    if (Array.isArray(value)) { value.forEach((item, index) => visit(item, target, `${at}[${index}]`)); return; }
    const row = asRecord(value);
    if (!row) return;
    const id = ID_KEYS.find(key => nonEmptyString(row[key]));
    if (id) target += `/${id}:${String(row[id])}`;
    const asset = row.kind === 'component_asset_selection' && nonEmptyString(row.component_ref) ? row.component_ref : undefined;
    const collect = (ref: string, field: string, location: string, binding?: BlueprintRecord): void => {
      if (asset && componentIndex && !ref.includes('#') && blueprintEvidencePath(ref) === componentIndex) ref = `${ref}#${asset}`;
      out.push({ ref, target, field, path: location,
        ...(nonEmptyString(binding?.source_revision) ? { revision: binding.source_revision } : {}),
        ...(nonEmptyString(binding?.source_sha256) ? { sha256: binding.source_sha256 } : {}),
        ...(asset ? { asset } : {}) });
    };
    for (const [key, child] of Object.entries(row)) {
      if (OUTSIDE_DESIGN_KEYS.has(key)) continue;
      if (key === 'provenance' && row.artifact !== 'component-blueprint@1') {
        const proof = asRecord(child);
        if (nonEmptyString(proof?.source_ref)) collect(proof.source_ref, 'source_ref', `${at}.provenance.source_ref`, proof);
      } else if (SOURCE_KEYS.has(key)) {
        for (const ref of nonEmptyString(child) ? [child] : asStrings(child)) collect(ref, key, `${at}.${key}`, key === 'source_ref' ? row : undefined);
      } else if (key !== 'provenance') visit(child, `${target}/${key}`, `${at}.${key}`);
    }
  };
  visit(value, '', '$');
  return out;
}

export function blueprintSourceRefs(value: unknown, projectRoot?: string): string[] {
  return [...new Set(blueprintSourceReferences(value, projectRoot).map(source => source.ref))];
}

export function hasAuthoritativeBlueprintSource(target: BlueprintRecord): boolean {
  const proof = asRecord(target.provenance);
  return proof?.evidence_strength === 'authoritative' && nonEmptyString(proof.source_ref);
}

const REQUIRED_PROVENANCE_FIELDS = [
  'source_kind',
  'source_ref',
  'observed_at',
  'evidence_strength',
  'extraction_method',
] as const;

export function validateProvenanceRecord(value: unknown, atPath: string): BlueprintIssue[] {
  const record = asRecord(value);
  if (!record) return [issue('blueprint_provenance_missing', atPath, 'provenance 必须是对象。')];
  const out: BlueprintIssue[] = [];
  for (const field of REQUIRED_PROVENANCE_FIELDS) {
    if (!nonEmptyString(record[field])) {
      out.push(issue('blueprint_provenance_missing', `${atPath}.${field}`, `${field} 必填。`));
    }
  }
  if (!['authoritative', 'observed', 'inferred', 'unknown'].includes(String(record.evidence_strength))) {
    out.push(issue('blueprint_provenance_strength_invalid', `${atPath}.evidence_strength`, 'evidence_strength 非法。'));
  }
  return out;
}

function validateOwnedCollections(blueprint: BlueprintRecord): BlueprintIssue[] {
  const out: BlueprintIssue[] = [];
  const validate = (item: BlueprintRecord, atPath: string, needsAuthority = false): void => {
    if (!needsAuthority && !['acceptance', 'contracts', 'use_cases'].some(field => item[field] !== undefined)) return;
    if (!hasAuthoritativeBlueprintSource(item)) {
      out.push(issue('blueprint_provenance_missing', `${atPath}.provenance`, 'typed 设计目标必须提供实际 source_ref 和 authoritative evidence_strength。'));
    }
  };
  const visit = (items: unknown, atPath: string, needsAuthority = false): void => {
    asRecords(items).forEach((item, index) => validate(item, `${atPath}[${index}]`, needsAuthority));
  };
  asRecords(blueprint.design_views).forEach((view, viewIndex) => {
    validate(view, `$.design_views[${viewIndex}]`);
    visit(view.nodes, `$.design_views[${viewIndex}].nodes`);
    visit(view.runtime_data_flows, `$.design_views[${viewIndex}].runtime_data_flows`);
  });
  visit(blueprint.relations, '$.relations');
  visit(blueprint.contracts, '$.contracts', true);
  const decisionsAndGaps = asRecord(blueprint.decisions_and_gaps);
  visit(decisionsAndGaps?.decisions, '$.decisions_and_gaps.decisions');
  visit(decisionsAndGaps?.gaps, '$.decisions_and_gaps.gaps');
  return out;
}

export function validateBlueprintProvenance(blueprint: BlueprintRecord): BlueprintIssue[] {
  const out = validateOwnedCollections(blueprint);

  asRecords(asRecord(blueprint.discovery)?.conflicts).forEach((conflict, index) => {
    const sources = asRecords(conflict.sources);
    if (sources.length < 2) {
      out.push(issue('blueprint_authority_conflict_incomplete', `$.discovery.conflicts[${index}].sources`, '冲突必须保留至少两个来源。'));
    }
    if (conflict.resolution === 'last_write_wins') {
      out.push(issue('blueprint_authority_last_write_wins', `$.discovery.conflicts[${index}].resolution`, '权威冲突禁止 last-write-wins。'));
    }
    if (!nonEmptyString(conflict.owner)) {
      out.push(issue('blueprint_authority_conflict_owner_missing', `$.discovery.conflicts[${index}].owner`, '冲突必须登记 owner。'));
    }
  });

  asRecords(asRecord(blueprint.decisions_and_gaps)?.gaps).forEach((gap, index) => {
    if (!['open_decision', 'blocker', 'not_applicable'].includes(String(gap.status))) {
      out.push(issue('blueprint_gap_disposition_invalid', `$.decisions_and_gaps.gaps[${index}].status`, '缺口必须使用合法 disposition。'));
    }
    for (const field of ['owner', 'needed_by', 'unlock_condition']) {
      if (!nonEmptyString(gap[field])) {
        out.push(issue('blueprint_gap_control_missing', `$.decisions_and_gaps.gaps[${index}].${field}`, `unknown/缺口必须登记 ${field}。`));
      }
    }
  });
  return out;
}
