// ============================================================================
// Capability registry（由 project profile 驱动，供 check-*.ts 查询）
// ============================================================================

import type {
  CheckContext,
  HarnessResolvedProfile,
  CapabilityKey,
  ProfileCapabilitySpec,
  CheckResult,
} from './scripts/utils/types';
import { normalizeCapabilityKey } from './scripts/utils/capability-alias';
import * as path from 'path';
import { CheckExecutionError } from './scripts/utils/check-execution';
import { loadFrameworkConfig } from './config';
import { loadResolvedProfile } from './profile-loader';
import type { HylyreResetIdentity } from './scripts/utils/derived-hylyre-plan';

export function getCapability(
  resolved: HarnessResolvedProfile,
  key: CapabilityKey | string,
): ProfileCapabilitySpec | undefined {
  const canon = normalizeCapabilityKey(String(key));
  return resolved.capabilities[canon];
}

/** generic 等 profile 声明 SKIP 时，脚本层应返回 SKIP 而非调用工具链 */
export function isCapabilitySkipped(resolved: HarnessResolvedProfile, key: CapabilityKey): boolean {
  const c = resolved.capabilities[key];
  return c !== undefined && c.severity === 'SKIP';
}

/** coding.deps_install 是否可执行（profile 声明 provider 且非 SKIP） */
export function isDepsInstallExecutable(resolved: HarnessResolvedProfile): boolean {
  const c = getCapability(resolved, 'coding.deps_install');
  if (!c || c.severity === 'SKIP') return false;
  const provider = c.provider?.trim();
  return Boolean(provider && provider !== 'none');
}

type ProviderModule = Record<string, unknown>;

interface ProviderMetadata {
  id: string;
  capability: CapabilityKey;
  exports: readonly string[];
}

/**
 * Provider 模块 ID → `profiles/<name>/harness/providers/<file>` 基名。
 *
 * 与「profile 静态规则包」（如 `coding-host-rules` / `ut-host-impl`）不同：
 * 后者由根 `check-*` 通过 `profile-host-loader` 按模块名直接 require，
 * 不经本表的 capability provider 路径。
 */
const PROVIDER_MODULE_BY_ID: Record<string, string> = {
  ohpm: 'deps-install',
  hvigor: 'coding-compile',
  hvigor_ohostest: 'ut-compile',
  hvigor_hypium: 'ut-run',
  hvigor_app: 'device-test-build',
  hdc: 'device-test',
  hdc_app: 'device-test-install',
  hylyre: 'device-test-run',
};

function requireCapabilityProvider(
  resolved: HarnessResolvedProfile,
  key: CapabilityKey,
): ProviderModule {
  const capability = getCapability(resolved, key);
  if (!capability) {
    throw new Error(`[capability-registry] profile=${resolved.name} 未声明 capability ${key}`);
  }

  const provider = capability.provider?.trim();
  if (!provider || provider === 'none' || capability.severity === 'SKIP') {
    throw new Error(
      `[capability-registry] capability ${key} 在 profile=${resolved.name} 中不可执行（provider=${provider ?? 'none'}, severity=${capability.severity}）`,
    );
  }

  const moduleName = PROVIDER_MODULE_BY_ID[provider] ?? provider;
  const modulePath = path.join(resolved.profileDir, 'harness', 'providers', moduleName);
  // eslint-disable-next-line @typescript-eslint/no-var-requires
  const mod = require(modulePath) as ProviderModule & { provider?: ProviderMetadata };
  const meta = mod.provider;
  if (!meta || typeof meta !== 'object') {
    throw new Error(
      `[capability-registry] provider=${provider} 缺少 provider metadata（profile=${resolved.name}, capability=${key}）`,
    );
  }
  if (meta.id !== provider) {
    throw new Error(
      `[capability-registry] provider metadata id 不匹配：声明=${provider}, 实现=${meta.id}（profile=${resolved.name}, capability=${key}）`,
    );
  }
  if (meta.capability !== key) {
    throw new Error(
      `[capability-registry] provider metadata capability 不匹配：期望=${key}, 实现=${meta.capability}（profile=${resolved.name}, provider=${provider}）`,
    );
  }
  return mod;
}

function requireProviderFunction<T extends (...args: any[]) => any>(
  resolved: HarnessResolvedProfile,
  key: CapabilityKey,
  exportName: string,
): T {
  const mod = requireCapabilityProvider(resolved, key);
  const meta = (mod as ProviderModule & { provider?: ProviderMetadata }).provider;
  if (meta && !meta.exports.includes(exportName)) {
    throw new Error(
      `[capability-registry] provider for ${key} 未在 metadata.exports 声明 ${exportName}（profile=${resolved.name}）`,
    );
  }
  const fn = mod[exportName];
  if (typeof fn !== 'function') {
    throw new Error(
      `[capability-registry] provider for ${key} 缺少导出函数 ${exportName}（profile=${resolved.name}）`,
    );
  }
  return fn as T;
}

export function dispatchCodingCompile(
  ctx: Pick<CheckContext, 'resolvedProfile'>,
  options: Record<string, unknown>,
): any {
  const fn = requireProviderFunction(ctx.resolvedProfile, 'coding.compile', 'runHvigorAssembleApp');
  return fn(options);
}

export function dispatchDepsInstall(
  ctx: Pick<CheckContext, 'resolvedProfile'>,
  options: Record<string, unknown>,
): any {
  const fn = requireProviderFunction(ctx.resolvedProfile, 'coding.deps_install', 'installProjectDeps');
  return fn(options);
}

export function dispatchUtCompile(
  ctx: CheckContext,
  options: Record<string, unknown>,
): any {
  const fn = requireProviderFunction(ctx.resolvedProfile, 'ut.compile', 'runHvigorBuild');
  return fn(options);
}

export function dispatchUtRun(
  ctx: CheckContext,
  options: Record<string, unknown>,
): any {
  const fn = requireProviderFunction(ctx.resolvedProfile, 'ut.run', 'runHvigorTest');
  return fn(options);
}

export interface RequestTargetProbe {
  gaps: string[];
  registrationFiles: string[];
  rejectedWrites: string[];
  caseFiles?: string[];
}

/** 只读探测落点、注册和申请的写入路径。旧 provider 可仅返回 gaps 或省略探测。 */
export function dispatchRequestTargetProbe(
  resolved: HarnessResolvedProfile,
  phase: string,
  projectRoot: string,
  tests: readonly string[],
  writes: readonly string[] = [],
  inferCasesFromWrites = false,
): RequestTargetProbe {
  const empty = { gaps: [], registrationFiles: [], rejectedWrites: [] };
  const key: CapabilityKey = phase === 'ut' ? 'ut.run' : 'device_test.run';
  // 「本来就没有可执行 provider」是正常形态（未声明 / none / SKIP）：静默返回空，现状不变。
  const capability = resolved.capabilities[key];
  const provider = capability?.provider?.trim();
  if (!capability || !provider || provider === 'none' || capability.severity === 'SKIP') return empty;
  let mod: ProviderModule & { provider?: ProviderMetadata };
  try {
    mod = requireCapabilityProvider(resolved, key) as ProviderModule & { provider?: ProviderMetadata };
  } catch (error) {
    // 到这里说明 provider **应该**可用却加载失败（缺依赖、模块异常、metadata 不匹配）——
    // 那是真实缺口，不能和「没有探测导出」混成同一种静默（第一轮代码 review 建议 2）。
    return { ...empty, gaps: [`capability:${key}:provider_unavailable（${(error as Error).message}）`], rejectedWrites: [...writes] };
  }
  if (mod.provider && !mod.provider.exports.includes('inspectRequestTargets')) return empty;
  const fn = mod['inspectRequestTargets'];
  if (typeof fn !== 'function') return empty;
  const result = fn(projectRoot, tests, writes, inferCasesFromWrites) as Partial<Record<keyof RequestTargetProbe, unknown>> | undefined;
  const strings = (value: unknown): string[] => Array.isArray(value) ? value.filter((item): item is string => typeof item === 'string') : [];
  return { gaps: strings(result?.gaps), registrationFiles: strings(result?.registrationFiles), rejectedWrites: strings(result?.rejectedWrites),
    ...(Array.isArray(result?.caseFiles) ? { caseFiles: strings(result.caseFiles) } : {}) };
}

function requestTestProvider(resolved: HarnessResolvedProfile, key: 'ut.run' | 'device_test.run') {
  const capability = getCapability(resolved, key);
  if (!capability?.provider?.trim() || capability.provider === 'none' || isCapabilitySkipped(resolved, key)) return;
  const mod = requireCapabilityProvider(resolved, key);
  const meta = (mod as ProviderModule & { provider?: ProviderMetadata }).provider;
  if ((!meta || meta.exports.includes('runRequestTests')) && typeof mod.runRequestTests === 'function') {
    return mod.runRequestTests as (ctx: CheckContext<'request'>) => unknown;
  }
}

export function supportsRequestDeviceTests(resolved: HarnessResolvedProfile): boolean {
  try { return !!requestTestProvider(resolved, 'device_test.run'); } catch { return false; }
}

/** Optional request execution detail from the selected provider, never from the test plan. */
function requestDeviceCaseStart(resolved: HarnessResolvedProfile): { separateCases: boolean; guidance: string } | undefined {
  try {
    const read = requireProviderFunction<() => { separateCases: boolean; guidance: string }>(
      resolved, 'device_test.run', 'readRequestDeviceCaseStart',
    );
    return read();
  } catch { return undefined; }
}

export function requestDeviceCaseStartGuidance(resolved: HarnessResolvedProfile): string | undefined {
  return requestDeviceCaseStart(resolved)?.guidance;
}

export function runsRequestCasesSeparately(projectRoot: string, frameworkRoot?: string): boolean {
  if (!frameworkRoot) return false;
  try {
    const profile = loadResolvedProfile(projectRoot, loadFrameworkConfig(projectRoot), frameworkRoot);
    return requestDeviceCaseStart(profile)?.separateCases === true;
  } catch { return false; }
}

export function readRequestDeviceResetIdentity(projectRoot: string, frameworkRoot: string, installedBundle?: string | null): HylyreResetIdentity | null {
  if (installedBundle === null) return null;
  try {
    const profile = loadResolvedProfile(projectRoot, loadFrameworkConfig(projectRoot), frameworkRoot);
    const read = requireProviderFunction<(root: string, bundle?: string) => HylyreResetIdentity | null>(
      profile, 'device_test.run', 'readRequestDeviceResetIdentity',
    );
    return read(projectRoot, installedBundle);
  } catch {
    return null;
  }
}

/** Request transport on the same installed test capability; no caller-supplied commands. */
export function dispatchRequestTests(ctx: CheckContext<'request'>): unknown | Promise<unknown> {
  const key = ctx.phase === 'ut' ? 'ut.run' : 'device_test.run';
  const unavailable = (details: string): never => { throw new CheckExecutionError({
    id: 'request_provider_unavailable', category: 'structure', severity: 'BLOCKER', status: 'SKIP',
    description: '专项请求执行能力缺失', details,
    failure_kind: 'capability_missing', blocking_class: 'externalBlocked',
    suggestion: '请 profile 维护者补齐本次专项执行能力后重新发起请求；保留已有有效产物。',
  }); };
  const provider = requestTestProvider(ctx.resolvedProfile, key);
  return provider ? provider(ctx) : unavailable(`request requires an available ${key} provider supporting runRequestTests`);
}

export function probeUtRunDevices(ctx: CheckContext): any {
  const fn = requireProviderFunction(ctx.resolvedProfile, 'ut.run', 'probeDevices');
  return fn();
}

export function analyzeProjectDependencyIssueViaProfile(
  ctx: CheckContext,
  result: unknown,
): any {
  const fn = requireProviderFunction(
    ctx.resolvedProfile,
    'ut.compile',
    'analyzeProjectDependencyIssue',
  );
  return fn(ctx.projectRoot, result, ctx.frameworkRoot);
}

export function analyzeCodingDependencyIssueViaProfile(
  ctx: Pick<CheckContext, 'projectRoot' | 'frameworkRoot' | 'resolvedProfile'>,
  result: unknown,
): any {
  const fn = requireProviderFunction(
    ctx.resolvedProfile,
    'coding.compile',
    'analyzeProjectDependencyIssue',
  );
  return fn(ctx.projectRoot, result, ctx.frameworkRoot);
}

export function mergeUtCompileLogForClassification(ctx: CheckContext, result: unknown): string {
  const fn = requireProviderFunction(
    ctx.resolvedProfile,
    'ut.compile',
    'mergeHvigorLogForUtClassification',
  );
  return fn(result);
}

export function looksLikeUtCompileCommandMismatch(ctx: CheckContext, log: string): boolean {
  const fn = requireProviderFunction(
    ctx.resolvedProfile,
    'ut.compile',
    'looksLikeUtHvigorCommandMismatch',
  );
  return fn(log);
}

export function dispatchDeviceTestInstall(
  ctx: Pick<CheckContext, 'resolvedProfile'>,
  options: Record<string, unknown>,
): unknown {
  const fn = requireProviderFunction(ctx.resolvedProfile, 'device_test.install', 'installDeviceTestApp');
  return fn(options);
}

/**
 * Rule id 对照（fixture / 报告兼容）：
 * - `coding_compile` ≡ 原 `coding_hvigor_build`（真实编译门禁）
 * - `ut_compile` ≡ 原 `ut_hvigor_build`
 * - `ut_run` ≡ 原 `ut_hvigor_test`
 * profile 声明 `SKIP` 时脚本层对上述规则产出 `SKIP`，并顺带写入 canonical id 行（明细相同）。
 */
export const LEGACY_CODING_COMPILE_ID = 'coding_hvigor_build';
export const CANONICAL_CODING_COMPILE_ID = 'coding_compile';
export const LEGACY_UT_COMPILE_ID = 'ut_hvigor_build';
export const CANONICAL_UT_COMPILE_ID = 'ut_compile';
export const LEGACY_UT_RUN_ID = 'ut_hvigor_test';
export const CANONICAL_UT_RUN_ID = 'ut_run';
