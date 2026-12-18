import type { CapabilityKey, ProfileCapabilitySpec } from './types';

export function normalizeCapabilityKey(key: string): CapabilityKey {
  return key.trim() as CapabilityKey;
}

export function normalizeCapabilitiesMap(
  raw: Partial<Record<string, ProfileCapabilitySpec>> | undefined,
): Partial<Record<CapabilityKey, ProfileCapabilitySpec>> {
  if (!raw || typeof raw !== 'object') return {};
  const out: Partial<Record<CapabilityKey, ProfileCapabilitySpec>> = {};
  for (const [key, value] of Object.entries(raw)) {
    if (key.trim() && value && typeof value === 'object') out[normalizeCapabilityKey(key)] ??= value;
  }
  return out;
}
