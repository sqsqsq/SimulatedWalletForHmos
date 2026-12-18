import {
  BlueprintRecord,
  ComponentBlueprintResolutionError,
  ComponentBlueprintRef,
  BlueprintIssue,
  asRecord,
  asRecords,
  asStrings,
  findById,
  getId,
  issue,
  nonEmptyString,
} from './component-blueprint-model';

function viewsOf(blueprint: BlueprintRecord): BlueprintRecord[] {
  return asRecords(blueprint.design_views);
}

function findView(blueprint: BlueprintRecord, viewId: string): BlueprintRecord | undefined {
  return findById(viewsOf(blueprint), viewId, 'view_id');
}

export function blueprintAcceptanceAddress(owner: string, section: string, id: unknown): string {
  return `acceptance:${owner}/${section}:${id}`;
}

/** JSON Pointer 只读定位，空值/false/0 是存在的来源；不接受原型链属性。 */
export function resolveBlueprintPointer(blueprint: unknown, pointer: string): { pointer: string; value: unknown } | undefined {
  if (pointer === '') return { pointer, value: blueprint };
  if (!pointer.startsWith('/') || /~(?:[^01]|$)/.test(pointer)) return undefined;
  let value: unknown = blueprint;
  for (const part of pointer.slice(1).split('/')) {
    const key = part.replace(/~1/g, '/').replace(/~0/g, '~');
    if ((!Array.isArray(value) && !asRecord(value)) || (Array.isArray(value) && !/^(0|[1-9]\d*)$/.test(key))
      || !Object.prototype.hasOwnProperty.call(value, key)) return undefined;
    value = (value as BlueprintRecord)[key];
  }
  return { pointer, value };
}

function assertOptionalView(blueprint: BlueprintRecord, viewId: string | undefined, kind: string): void {
  if (viewId && !findView(blueprint, viewId)) {
    throw new ComponentBlueprintResolutionError(
      'component_blueprint_target_view_missing',
      `${kind} 的可选关联 view_id=${viewId} 不存在。`,
    );
  }
}

export function resolveBlueprintTarget(
  blueprint: BlueprintRecord,
  target: ComponentBlueprintRef['target'],
): BlueprintRecord {
  const viewId = target.view_id;
  let resolved: BlueprintRecord | undefined;
  switch (target.kind) {
    case 'blueprint':
      if (target.id !== blueprint.blueprint_id) {
        throw new ComponentBlueprintResolutionError(
          'component_blueprint_target_missing',
          `blueprint target.id=${target.id} 必须等于 blueprint_id=${String(blueprint.blueprint_id)}。`,
        );
      }
      resolved = blueprint;
      break;
    case 'view':
      resolved = findView(blueprint, target.id);
      break;
    case 'node': {
      const view = findView(blueprint, viewId!);
      resolved = view && findById(view.nodes, target.id, 'node_id');
      break;
    }
    case 'flow': {
      const view = findView(blueprint, viewId!);
      resolved = view && findById(view.runtime_data_flows, target.id, 'flow_id');
      break;
    }
    case 'relation':
      assertOptionalView(blueprint, viewId, 'relation');
      resolved = findById(blueprint.relations, target.id, 'relation_id');
      if (resolved) {
        const relation = resolved;
        const addresses = stableAddressIndex(blueprint);
        for (const endpoint of ['from', 'to'] as const) {
          if (!nonEmptyString(relation[endpoint]) || !addresses.has(relation[endpoint])) {
            throw new ComponentBlueprintResolutionError(
              'component_blueprint_relation_endpoint_missing',
              `relation=${target.id} 的 ${endpoint}=${String(relation[endpoint])} 无法解析。`,
            );
          }
        }
      }
      break;
    case 'decision': {
      assertOptionalView(blueprint, viewId, 'decision');
      const decisionsAndGaps = asRecord(blueprint.decisions_and_gaps);
      resolved = findById(decisionsAndGaps?.decisions, target.id, 'decision_id');
      break;
    }
    case 'contract':
      assertOptionalView(blueprint, viewId, 'contract');
      resolved = findById(blueprint.contracts, target.id, 'contract_id');
      break;
  }
  if (!resolved) {
    throw new ComponentBlueprintResolutionError(
      'component_blueprint_target_missing',
      `无法解析 target kind=${target.kind} id=${target.id}${viewId ? ` view_id=${viewId}` : ''}。`,
    );
  }
  return resolved;
}

interface BlueprintIdentity {
  ref: string;
  path: string;
  row: BlueprintRecord;
}

function identifiedRows(value: unknown, at: string, key: string, ref: (id: string) => string): BlueprintIdentity[] {
  if (!Array.isArray(value)) return [];
  return value.flatMap((item, index) => {
    const row = asRecord(item), id = row?.[key];
    return row && nonEmptyString(id) ? [{ ref: ref(id), path: `${at}[${index}].${key}`, row }] : [];
  });
}

export const BLUEPRINT_COMPARISON_AUTHORITIES = [
  { section: 'decisions_and_gaps', key: 'decisions', id: 'decision_id', kind: 'decision' },
  { section: 'decisions_and_gaps', key: 'gaps', id: 'gap_id', kind: 'gap' },
  { key: 'contracts', id: 'contract_id', kind: 'contract' },
  { key: 'quality_attributes', id: 'qa_id', kind: 'qa' },
  { key: 'data_domains', id: 'data_domain_id', kind: 'data-domain' },
];

export function normalizeBlueprintAuthorityReference(ref: string): string {
  return ref.replace(/^data_domain:/, 'data-domain:');
}

export function blueprintComparisonReference(key: string, id: string): string {
  const ref = normalizeBlueprintAuthorityReference(id), kind = key.slice(0, -3).replace(/_/g, '-');
  return ref.startsWith(kind + ':') ? ref : `${kind}:${ref}`;
}

/** The named global authority records used by independent questioning's incremental comparison. */
export function blueprintComparisonAuthorities(blueprint: BlueprintRecord): BlueprintIdentity[] {
  return BLUEPRINT_COMPARISON_AUTHORITIES.flatMap(({ section, key, id }) => identifiedRows(
    (section ? asRecord(blueprint[section]) : blueprint)?.[key], `$.${section ? section + '.' : ''}${key}`, id, value => blueprintComparisonReference(id, value)));
}

function stableBlueprintAddresses(blueprint: BlueprintRecord): BlueprintIdentity[] {
  const entries: BlueprintIdentity[] = [];
  if (nonEmptyString(blueprint.blueprint_id)) entries.push({ ref: `blueprint:${blueprint.blueprint_id}`, path: '$.blueprint_id', row: blueprint });
  for (const view of identifiedRows(blueprint.design_views, '$.design_views', 'view_id', id => `view:${id.trim()}`)) {
    const at = view.path.slice(0, -'.view_id'.length);
    entries.push(view, ...identifiedRows(view.row.nodes, `${at}.nodes`, 'node_id', id => `${view.ref}/node:${id.trim()}`),
      ...identifiedRows(view.row.runtime_data_flows, `${at}.runtime_data_flows`, 'flow_id', id => `${view.ref}/flow:${id.trim()}`));
  }
  entries.push(...identifiedRows(blueprint.relations, '$.relations', 'relation_id', id => `relation:${id.trim()}`));
  for (const { section, key, id, kind } of BLUEPRINT_COMPARISON_AUTHORITIES) {
    if (!['decision', 'gap', 'contract'].includes(kind)) continue;
    entries.push(...identifiedRows((section ? asRecord(blueprint[section]) : blueprint)?.[key],
      `$.${section ? section + '.' : ''}${key}`, id, value => `${kind}:${value.trim()}`));
  }
  return entries;
}

export function stableAddressIndex(blueprint: BlueprintRecord): Map<string, BlueprintRecord> {
  const index = new Map<string, BlueprintRecord>();
  for (const { ref, row } of stableBlueprintAddresses(blueprint)) {
    if (index.has(ref)) throw new ComponentBlueprintResolutionError('blueprint_address_duplicate', `稳定地址重复：${ref}`);
    index.set(ref, row);
  }
  return index;
}

export function blueprintIdentityIssues(blueprint: BlueprintRecord): BlueprintIssue[] {
  const found = new Map<string, BlueprintIssue>();
  for (const entries of [blueprintComparisonAuthorities(blueprint), stableBlueprintAddresses(blueprint)]) {
    const byRef = new Map<string, BlueprintIdentity[]>();
    for (const entry of entries) {
      const group = byRef.get(entry.ref);
      if (group) group.push(entry);
      else byRef.set(entry.ref, [entry]);
    }
    for (const [ref, rows] of byRef) {
      if (rows.length < 2 || found.has(rows[0].path)) continue;
      const locations = rows.map(({ path, row }) => {
        const refs = [asRecord(row.provenance)?.source_ref, row.source_ref, ...asStrings(row.evidence_refs), ...asStrings(row.verification_refs)].filter(nonEmptyString);
        return `${path}${nonEmptyString(row.subject) ? `（${row.subject}）` : ''}${refs.length ? ` 来源/引用=${[...new Set(refs)].join('、')}` : ''}`;
      });
      found.set(rows[0].path, { ...issue('blueprint_address_duplicate', rows[0].path,
        `稳定权威 ID ${ref} 冲突：${locations.join('；')}。由原授权蓝图作者核对各处原件和引用，保留真实义务并修正 ID 及相关引用，再交独立质询重新核签。`),
        evidence: [`${blueprint.blueprint_id}/${ref}`] });
    }
  }
  return [...found.values()];
}
