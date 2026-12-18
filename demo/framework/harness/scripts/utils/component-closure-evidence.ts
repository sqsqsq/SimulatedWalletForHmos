import * as fs from 'fs';
import * as path from 'path';
import { validateProjectRelativePath } from './project-relative-path';
import { sha256Bytes } from './component-blueprint-path';
import { ComponentClosureCoverageRow, ClosureProviderObservation } from './component-closure-model';
import { ResolvedComponentClosureInputs } from './component-closure-inputs';
import { readWorkUnitAuthorityObservations, type WorkUnitAuthorityObservation, type WorkUnitCompletion } from './work-unit-completion';

interface ClosureEvidenceIdentityPayload {
  schema: 'component-closure-evidence@1';
  obligation_id: string;
  authority_ref: string;
  source_sha256: string;
  feature_ids: string[];
  provider_id: ClosureProviderObservation['provider_id'];
}

export function providerForEvidenceLevel(
  level: ComponentClosureCoverageRow['evidence_level'],
): ClosureProviderObservation['provider_id'] | null {
  if (level === 'ui_device') return 'ui-device-visual-evidence';
  if (level === 'manual_risk') return 'human-acceptance-risk';
  if (level === 'unit_contract' || level === 'integration_combination') return 'automated-construction-evidence';
  return null;
}

export function splitProjectEvidenceRef(rawRef: string): { pathPart: string; symbol: string } | null {
  if (!rawRef || rawRef.startsWith('planned:') || /^[A-Za-z][A-Za-z0-9+.-]*:/.test(rawRef)) return null;
  const hash = rawRef.indexOf('#');
  if (hash < 1 || hash === rawRef.length - 1) return null;
  return { pathPart: rawRef.slice(0, hash), symbol: rawRef.slice(hash + 1) };
}

export function createClosureEvidenceIdentity(
  projectRoot: string,
  obligationId: string,
  rawRef: string,
  featureIds: string[],
  evidenceLevel: ComponentClosureCoverageRow['evidence_level'],
): string | null {
  const split = splitProjectEvidenceRef(rawRef);
  if (!split) return null;
  let normalized: string;
  try {
    normalized = validateProjectRelativePath(projectRoot, split.pathPart, 'component closure evidence ref');
  } catch {
    return null;
  }
  const absolute = path.resolve(projectRoot, normalized);
  if (!fs.existsSync(absolute) || !fs.statSync(absolute).isFile()) return null;
  const bytes = fs.readFileSync(absolute);
  if (!bytes.toString('utf8').includes(split.symbol)) return null;
  const providerId = providerForEvidenceLevel(evidenceLevel);
  const normalizedFeatureIds = [...new Set(featureIds)].sort();
  if (!providerId || normalizedFeatureIds.length === 0) return null;
  const payload: ClosureEvidenceIdentityPayload = {
    schema: 'component-closure-evidence@1',
    obligation_id: obligationId,
    authority_ref: `${normalized}#${split.symbol}`,
    source_sha256: sha256Bytes(bytes),
    feature_ids: normalizedFeatureIds,
    provider_id: providerId,
  };
  return `closure-evidence@1:${Buffer.from(JSON.stringify(payload), 'utf8').toString('base64url')}`;
}

export function parseClosureEvidenceIdentity(identity: string): ClosureEvidenceIdentityPayload | null {
  if (!identity.startsWith('closure-evidence@1:')) return null;
  try {
    const payload = JSON.parse(Buffer.from(identity.slice('closure-evidence@1:'.length), 'base64url').toString('utf8')) as ClosureEvidenceIdentityPayload;
    if (payload.schema !== 'component-closure-evidence@1'
      || !payload.obligation_id
      || !payload.authority_ref
      || !/^sha256:[a-f0-9]{64}$/.test(payload.source_sha256)
      || !Array.isArray(payload.feature_ids)
      || payload.feature_ids.length === 0
      || payload.feature_ids.some(id => typeof id !== 'string' || id.length === 0)
      || !['automated-construction-evidence', 'ui-device-visual-evidence', 'human-acceptance-risk'].includes(payload.provider_id)) return null;
    return payload;
  } catch {
    return null;
  }
}

export function verifyClosureEvidenceIdentity(
  projectRoot: string,
  identity: string,
  inputs: ResolvedComponentClosureInputs,
  expectedProviderId: ClosureProviderObservation['provider_id'],
): ClosureProviderObservation['observations'][number] {
  const payload = parseClosureEvidenceIdentity(identity);
  if (!payload) {
    return { evidence_identity: identity, authority_ref: 'invalid', source_sha256: `sha256:${'0'.repeat(64)}`, status: 'invalid' };
  }
  const split = splitProjectEvidenceRef(payload.authority_ref);
  if (!split) return { evidence_identity: identity, authority_ref: payload.authority_ref, source_sha256: payload.source_sha256, status: 'invalid' };
  if (payload.provider_id !== expectedProviderId) {
    return { evidence_identity: identity, authority_ref: payload.authority_ref, source_sha256: payload.source_sha256, status: 'invalid' };
  }
  try {
    const normalized = validateProjectRelativePath(projectRoot, split.pathPart, 'component closure evidence identity');
    const absolute = path.resolve(projectRoot, normalized);
    if (!fs.existsSync(absolute) || !fs.statSync(absolute).isFile()) {
      return { evidence_identity: identity, authority_ref: payload.authority_ref, source_sha256: payload.source_sha256, status: 'invalid' };
    }
    const bytes = fs.readFileSync(absolute);
    if (!bytes.toString('utf8').includes(split.symbol)) {
      return { evidence_identity: identity, authority_ref: payload.authority_ref, source_sha256: payload.source_sha256, status: 'invalid' };
    }
    if (sha256Bytes(bytes) !== payload.source_sha256) {
      return { evidence_identity: identity, authority_ref: payload.authority_ref, source_sha256: payload.source_sha256, status: 'stale' };
    }
    const current = hasCurrentWorkUnitExecution(projectRoot, inputs, payload);
    return {
      evidence_identity: identity,
      authority_ref: payload.authority_ref,
      source_sha256: payload.source_sha256,
      status: current ? 'current' : 'invalid',
    };
  } catch {
    return { evidence_identity: identity, authority_ref: payload.authority_ref, source_sha256: payload.source_sha256, status: 'invalid' };
  }
}

const workUnitAssemblyEvidence = new WeakMap<WorkUnitCompletion, WorkUnitAuthorityObservation[]>();

function hasCurrentWorkUnitExecution(projectRoot: string, inputs: ResolvedComponentClosureInputs, payload: ClosureEvidenceIdentityPayload): boolean {
  const source = splitProjectEvidenceRef(payload.authority_ref);
  const root = inputs.constructionEvidence;
  if (!source || payload.provider_id === 'human-acceptance-risk') return false;
  const owner = payload.feature_ids.length === 1 ? inputs.currentUnits.find(unit => unit.input.feature_id === payload.feature_ids[0]) : undefined;
  const hasCase = (feature: string, current: WorkUnitCompletion, results: WorkUnitCompletion['workUnitResults']): boolean => {
    let observations = workUnitAssemblyEvidence.get(current);
    if (!observations) {
      observations = readWorkUnitAuthorityObservations(projectRoot, feature, current.runId, results);
      workUnitAssemblyEvidence.set(current, observations);
    }
    return observations.some(item => (payload.provider_id !== 'ui-device-visual-evidence' || item.operation === 'testing')
      && normalizedReportPath(item.inputPath) === source.pathPart && item.caseId === source.symbol);
  };
  if (root?.combinationResults?.length && hasCase(inputs.blueprintRef.blueprint_id, root, root.combinationResults)) return true;
  const local = owner?.completionObservation.workUnit;
  return !!local && owner.input.completion === 'VALID' && hasCase(owner.input.feature_id, local, local.workUnitResults);
}

function normalizedReportPath(raw: string): string {
  return raw.replace(/\\/g, '/').replace(/^\.\//, '');
}

export function applyEvidenceProviderAvailability(
  rows: ComponentClosureCoverageRow[],
  providers: ClosureProviderObservation[],
): ComponentClosureCoverageRow[] {
  const byId = new Map(providers.map(provider => [provider.provider_id, provider]));
  return rows.map(row => {
    const providerId = providerForEvidenceLevel(row.evidence_level);
    if (!providerId || row.observation !== 'covered') return row;
    const provider = byId.get(providerId);
    if (!provider || provider.status === 'missing' || !provider.available) return { ...row, observation: 'uncovered' };
    const observations = new Map(provider.observations.map(item => [item.evidence_identity, item.status]));
    if (row.evidence_identities.some(identity => !observations.has(identity))) return { ...row, observation: 'uncovered' };
    if (row.evidence_identities.some(identity => observations.get(identity) === 'invalid')) return { ...row, observation: 'invalid' };
    if (row.evidence_identities.some(identity => observations.get(identity) === 'stale')) return { ...row, observation: 'stale' };
    return row;
  });
}

export function retainCurrentCoverageEvidence(rows: ComponentClosureCoverageRow[], providers: ClosureProviderObservation[]): ComponentClosureCoverageRow[] {
  const valid = new Set(providers.filter(provider => provider.available && provider.status !== 'conflict')
    .flatMap(provider => provider.observations.filter(item => item.status === 'current').map(item => item.evidence_identity)));
  return rows.map(row => providerForEvidenceLevel(row.evidence_level)
    ? { ...row, evidence_identities: row.evidence_identities.filter(identity => valid.has(identity)) } : row);
}
