// 初始化能从工程里直接读出来的事实：用哪个平台、叫什么名字。读不准就留空，由 Skill 去问，不替用户选。
import * as fs from 'fs';
import * as path from 'path';
import YAML from 'yaml';
import { listProfiles, readProfile, type ProfileCatalogEntry } from '../../profile-loader';

/** 用户这次明确指定的内容；没指定的沿用已有配置，再不行才推断。 */
export interface InitProjectChoices {
  profile?: string;
  subVariant?: string;
  projectName?: string;
}

export interface InitProjectFacts {
  profile_catalog: { profiles: Array<ProfileCatalogEntry & { matched_files: string[] }>; issues: string[] };
  project_profile: {
    name: string | null;
    sub_variant?: string;
    source: 'config' | 'requested' | 'detected' | 'legacy' | 'unresolved';
    reason: string;
  };
  project_name: { value: string; source: string };
}

const text = (value: unknown): string => typeof value === 'string' ? value.trim() : '';
const record = (value: unknown): Record<string, unknown> =>
  value && typeof value === 'object' && !Array.isArray(value) ? value as Record<string, unknown> : {};

/** 平台元数据和 package.json 顶层的 name。带注释的 JSON5 也认；认不出就当没写。 */
function declaredName(file: string): string {
  try {
    const plain = fs.readFileSync(file, 'utf8')
      .replace(/("(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*')|\/\/[^\n]*|\/\*[\s\S]*?\*\//g, '$1');
    return text(record(YAML.parse(plain)).name);
  } catch { return ''; }
}

export function readInitProjectFacts(
  projectRoot: string,
  frameworkRoot: string,
  existing: Record<string, unknown> | undefined,
  choices: InitProjectChoices = {},
): InitProjectFacts {
  const { profiles, issues } = listProfiles(frameworkRoot);
  const catalog = profiles.map(entry => ({
    ...entry,
    matched_files: entry.signature_files.filter(file => fs.existsSync(path.join(projectRoot, file))),
  }));

  const configured = record(existing?.project_profile);
  const configuredName = text(configured.name);
  const requestedName = text(choices.profile);
  const requestedSub = text(choices.subVariant);
  const hits = catalog.filter(entry => entry.matched_files.length > 0);
  let profile: InitProjectFacts['project_profile'];
  if (requestedName || configuredName) {
    const name = requestedName || configuredName;
    readProfile(name, frameworkRoot); // 指名的平台用不了就停在这里，把原因说清
    const sub = requestedSub || (name === configuredName ? text(configured.sub_variant) : '');
    const changed = name !== configuredName || (requestedSub && requestedSub !== text(configured.sub_variant));
    profile = {
      name, ...(sub ? { sub_variant: sub } : {}),
      source: changed ? 'requested' : 'config',
      reason: changed ? '按这次指定' : '沿用 framework.config.json',
    };
  } else if (existing) {
    const sub = requestedSub || (existing.project_type === 'atomic_service' ? 'element-service' : '');
    profile = { name: 'hmos-app', ...(sub ? { sub_variant: sub } : {}), source: 'legacy', reason: '早先的配置没有写平台，当时的框架只支持 hmos-app，沿用它' };
  } else if (hits.length === 1) {
    profile = { name: hits[0].name, ...(requestedSub ? { sub_variant: requestedSub } : {}), source: 'detected', reason: `工程根有 ${hits[0].matched_files.join('、')}` };
  } else {
    profile = {
      name: null, source: 'unresolved',
      reason: hits.length
        ? `同时符合 ${hits.map(entry => `${entry.name}（${entry.matched_files.join('、')}）`).join('、')}，分不出用哪个`
        : '工程根没有任何平台登记的标志文件',
    };
  }
  const known = catalog.find(entry => entry.name === profile.name);
  if (requestedSub && known && !known.sub_variants.includes(requestedSub)) {
    throw new Error(`平台 ${known.name} 没有子型 "${requestedSub}"。${known.sub_variants.length ? `可选：${known.sub_variants.join('、')}；标准形态不用填。` : '它不分子型，不用填。'}`);
  }

  const files = [...(known?.signature_files ?? []), 'package.json'];
  const named = files.map(file => ({ file, value: declaredName(path.join(projectRoot, file)) })).find(entry => entry.value);
  const project_name = text(choices.projectName) ? { value: text(choices.projectName), source: '按这次指定' }
    : text(existing?.project_name) ? { value: text(existing?.project_name), source: 'framework.config.json' }
      : named ? { value: named.value, source: named.file }
        : { value: path.basename(path.resolve(projectRoot)), source: '工程根目录名' };
  return { profile_catalog: { profiles: catalog, issues }, project_profile: profile, project_name };
}

/**
 * 这一轮要写进 framework.config.json 的内容：已有配置原样保留，只叠上明确指定或推断出来的几项。
 * 平台还没定就返回 undefined，不写一份半截配置。
 */
export function initConfigPayload(
  existing: Record<string, unknown> | undefined,
  facts: Pick<InitProjectFacts, 'project_profile' | 'project_name'>,
  adapters: string[] = [],
): Record<string, unknown> | undefined {
  const { name, sub_variant, source } = facts.project_profile;
  if (!name) return undefined;
  const payload = JSON.parse(JSON.stringify(existing ?? {})) as Record<string, unknown>;
  if (source !== 'config') {
    const kept = record(payload.project_profile);
    payload.project_profile = { ...(kept.name === name ? kept : {}), name, ...(sub_variant ? { sub_variant } : {}) };
  }
  if (payload.project_name !== facts.project_name.value) payload.project_name = facts.project_name.value;
  if (adapters.length) payload.materialized_adapters = [...new Set(adapters)];
  return payload;
}
