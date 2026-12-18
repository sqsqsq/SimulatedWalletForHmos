import { DEVICE_SETUP_GUIDANCE } from '../../../harness/scripts/utils/device-unlock-helper';
// ============================================================================
// hdc-runner.ts
// ============================================================================
// 封装对 HarmonyOS Device Connector (hdc) 的调用，用于 v2.3 P2 的 ut_hvigor_test
// 真机执行链路：genOnDeviceTestHap 出包 → hdc install → hdc shell aa test → 解析。
//
// 为什么不直接用 `hvigor test`：
//   `hvigor test` 走 unit test 路径，强制要求模块下存在 TestAbility.ets。
//   HAR / HSP 库模块（如某 Feature 级 HAR）没有 TestAbility，hvigor 立刻报：
//     ERROR: srcEntry file '.../testability/TestAbility.ets' does not exist.
//   而 DevEco Studio "Run ohosTest" 实际是用 `genOnDeviceTestHap` 出 ohosTest
//   HAP，再用 hdc 完成装机 + aa test。本模块按这套流程把它复刻进 harness。
//
// 数据来源（一次配置不必再传）：
//   bundleName       ← AppScope/app.json5 > app.bundleName
//   ohosTestModule   ← <srcPath>/src/ohosTest/module.json5 > module.name
//   testRunner       ← 默认 "/ets/testrunner/OpenHarmonyTestRunner"（hypium 标准），
//                      可由 framework.config.json > toolchain.hmosDevice.testRunner 覆盖
//   timeoutMs        ← framework.config.json > toolchain.hmosDevice.aaTestTimeoutMs，默认 60s
// ============================================================================

import * as fs from 'fs';
import { detectStaleSignedSuspect, detectProduct } from './hvigor-runner';
import * as os from 'os';
import * as path from 'path';
import { spawnSync, type SpawnSyncOptions, type SpawnSyncReturns } from 'child_process';
import { loadDevEcoConfig, loadHmosDeviceConfig, featurePhaseReportsDir } from '../../../harness/config';
import { stripTrustAnchorEnv } from '../../../harness/scripts/utils/process-integrity';
import { HypiumTestResult } from './hvigor-runner';

const MAX_LOG_CHARS = 200_000;

/** hdc daemon 隔离 cwd — 防止 daemon 继承 framework/harness 锁住目录。 */
export const HDC_ISOLATED_CWD = path.join(os.tmpdir(), 'maison-hdc');

export const MAISON_KILL_HDC_ON_FINISH_ENV = 'MAISON_KILL_HDC_ON_FINISH';

/** 解析结果缓存：同进程内 hdc 路径不变，避免重复探测。单测可 `resetHdcExecutableCache()`。 */
let cachedHdcExecutable: string | null = null;

/** 本进程是否走过 hdc（供 phase/check finally 决定是否 kill）。 */
let usedHdc = false;

/** 已为哪条 exe 预热过 daemon（`ensureHdcServerWarm` / probe 咽喉点）。 */
let hdcServerWarmedExe: string | null = null;

export function ensureHdcIsolatedCwd(): string {
  fs.mkdirSync(HDC_ISOLATED_CWD, { recursive: true });
  return HDC_ISOLATED_CWD;
}

export function markHdcUsed(): void {
  usedHdc = true;
}

export function wasHdcUsed(): boolean {
  return usedHdc;
}

/** 单测重置 used 标志。 */
export function resetHdcUsed(): void {
  usedHdc = false;
}

/** 单测重置 warm 状态。 */
export function resetHdcServerWarmState(): void {
  hdcServerWarmedExe = null;
}

export type HdcKillPolicySource = 'env' | 'config' | 'ci_default' | 'dev_default';

export interface HdcKillPolicy {
  shouldKill: boolean;
  source: HdcKillPolicySource;
}

export interface HdcKillResult {
  attempted: boolean;
  ok: boolean;
  exitCode: number | null;
  error: string | null;
}

/** 纯函数：组装 hdc spawnSync 选项（统一隔离 cwd + 信任锚 env 剥离）。 */
export function buildHdcSpawnOptions(
  exe: string,
  opts?: { timeout?: number; maxBuffer?: number },
): SpawnSyncOptions & { encoding: 'utf-8' } {
  const useShell = process.platform === 'win32' && exe === 'hdc';
  return {
    encoding: 'utf-8',
    cwd: ensureHdcIsolatedCwd(),
    shell: useShell,
    windowsHide: true,
    // codex 十轮（二期）P0：HDC executable 可由 HARNESS_HDC_EXE/HDC_EXE 指定（宿主可控），
    // 属"可执行宿主/设备工具"——统一 wrapper 剥离信任锚 env（此前默认继承 gate harness
    // 完整环境，违反 3.9f 契约）。仅剥离、保留 process.env 的 PATH 原样（不再 merge——
    // mergeEnvWithHdcOnPath 会经 resolveHdcExecutableSync 探测回调本函数造成无限递归）。
    env: stripTrustAnchorEnv(process.env).env,
    ...(opts?.timeout !== undefined ? { timeout: opts.timeout } : {}),
    maxBuffer: opts?.maxBuffer ?? 64 * 1024 * 1024,
  };
}

/**
 * 唯一底层 hdc spawn 入口（profile hmos harness 禁止绕过）。
 * 每次调用登记 usedHdc，cwd 固定在 HDC_ISOLATED_CWD。
 */
export function runHdcRaw(
  exe: string,
  args: string[],
  opts?: { timeout?: number; maxBuffer?: number },
): SpawnSyncReturns<string> {
  markHdcUsed();
  return spawnSync(exe, args, buildHdcSpawnOptions(exe, opts));
}

/** 纯函数：`list targets` probe 是否视为 warm 成功（单测回归）。 */
export function isHdcListTargetsProbeOk(
  probe: Pick<SpawnSyncReturns<string>, 'error' | 'status'>,
): boolean {
  return !probe.error && probe.status === 0;
}

function warmHdcServerForExecutable(exe: string): { ok: boolean; error: string | null } {
  if (hdcServerWarmedExe === exe) return { ok: true, error: null };
  const probe = runHdcRaw(exe, [...hdcTargetPrefix(), 'list', 'targets'], {
    timeout: 5000,
    maxBuffer: 2 * 1024 * 1024,
  });
  if (isHdcListTargetsProbeOk(probe)) {
    hdcServerWarmedExe = exe;
    return { ok: true, error: null };
  }
  const err =
    probe.error?.message ??
    (String(probe.stderr ?? probe.stdout ?? '').trim().slice(0, 500) || 'list targets failed');
  return { ok: false, error: err };
}

export interface HdcServerWarmResult {
  prewarmed: boolean;
  exe: string;
  isolatedCwd: string;
  warm_error: string | null;
}

/** 显式预热 daemon（隔离 cwd）；spawnHylyre 前调用。 */
export function ensureHdcServerWarm(): HdcServerWarmResult {
  const exe = resolveHdcExecutableSync();
  const warm = warmHdcServerForExecutable(exe);
  return {
    prewarmed: warm.ok,
    exe,
    isolatedCwd: ensureHdcIsolatedCwd(),
    warm_error: warm.error,
  };
}

export function resolveKillHdcServerPolicy(projectRoot?: string): HdcKillPolicy {
  const envRaw = (process.env[MAISON_KILL_HDC_ON_FINISH_ENV] ?? '').trim().toLowerCase();
  if (envRaw === '1' || envRaw === 'true' || envRaw === 'yes') {
    return { shouldKill: true, source: 'env' };
  }
  if (envRaw === '0' || envRaw === 'false' || envRaw === 'no') {
    return { shouldKill: false, source: 'env' };
  }
  if (projectRoot) {
    const cfg = loadHmosDeviceConfig(projectRoot);
    if (typeof cfg?.killHdcServerOnFinish === 'boolean') {
      return { shouldKill: cfg.killHdcServerOnFinish, source: 'config' };
    }
  }
  const isCi = Boolean(
    process.env.CI ||
      process.env.GITHUB_ACTIONS ||
      process.env.GITLAB_CI ||
      process.env.JENKINS_URL,
  );
  if (isCi) return { shouldKill: true, source: 'ci_default' };
  return { shouldKill: false, source: 'dev_default' };
}

/** best-effort `hdc kill`（cwd 隔离）。 */
export function killHdcServer(): HdcKillResult {
  try {
    const exe = resolveHdcExecutableSync();
    const r = runHdcRaw(exe, ['kill'], { timeout: 10_000, maxBuffer: 1024 * 1024 });
    const err =
      r.error?.message ??
      (r.status !== 0 ? String(r.stderr ?? r.stdout ?? '').trim().slice(0, 500) || null : null);
    hdcServerWarmedExe = null;
    return {
      attempted: true,
      ok: r.status === 0 && !r.error,
      exitCode: r.status,
      error: err,
    };
  } catch (e) {
    return {
      attempted: true,
      ok: false,
      exitCode: null,
      error: (e as Error).message,
    };
  }
}

export interface HdcKillIfUsedResult extends HdcKillResult {
  policy: HdcKillPolicy;
  used: boolean;
  skipped_reason?: 'hdc_not_used' | 'policy_disabled';
}

export interface HdcCleanupArtifact {
  ts: string;
  used: boolean;
  attempted: boolean;
  ok: boolean;
  exit_code: number | null;
  error: string | null;
  policy: HdcKillPolicy;
  skipped_reason: HdcKillIfUsedResult['skipped_reason'] | null;
}

/** 将 hdc cleanup 决策写入 phase reports（`hdc-cleanup.json`）。 */
export function writeHdcCleanupArtifact(
  reportsDir: string,
  cleanup: HdcKillIfUsedResult,
): string | null {
  try {
    fs.mkdirSync(reportsDir, { recursive: true });
    const payload: HdcCleanupArtifact = {
      ts: new Date().toISOString(),
      used: cleanup.used,
      attempted: cleanup.attempted,
      ok: cleanup.ok,
      exit_code: cleanup.exitCode,
      error: cleanup.error,
      policy: cleanup.policy,
      skipped_reason: cleanup.skipped_reason ?? null,
    };
    const file = path.join(reportsDir, 'hdc-cleanup.json');
    fs.writeFileSync(file, JSON.stringify(payload, null, 2), 'utf-8');
    return file;
  } catch {
    return null;
  }
}

/** phase/check 顶层 finally：仅当 usedHdc 且策略允许时 kill daemon。 */
export function killHdcServerIfUsed(projectRoot?: string): HdcKillIfUsedResult {
  const policy = resolveKillHdcServerPolicy(projectRoot);
  const used = wasHdcUsed();
  if (!used) {
    return {
      attempted: false,
      ok: true,
      exitCode: null,
      error: null,
      policy,
      used: false,
      skipped_reason: 'hdc_not_used',
    };
  }
  if (!policy.shouldKill) {
    return {
      attempted: false,
      ok: true,
      exitCode: null,
      error: null,
      policy,
      used: true,
      skipped_reason: 'policy_disabled',
    };
  }
  const kill = killHdcServer();
  return { ...kill, policy, used: true };
}

function findFrameworkInstanceRoot(startDir: string, maxUp = 12): string | null {
  let d = path.resolve(startDir);
  for (let i = 0; i < maxUp; i++) {
    if (fs.existsSync(path.join(d, 'framework.config.json'))) {
      return d;
    }
    const parent = path.dirname(d);
    if (parent === d) {
      break;
    }
    d = parent;
  }
  return null;
}

function defaultHdcPathUnderDevEco(installPath: string): string {
  const toolchains = path.join(installPath, 'sdk', 'default', 'openharmony', 'toolchains');
  return process.platform === 'win32' ? path.join(toolchains, 'hdc.exe') : path.join(toolchains, 'hdc');
}

function hdcListTargetsProbe(executable: string): boolean {
  const probe = runHdcRaw(executable, [...hdcTargetPrefix(), 'list', 'targets'], {
    timeout: 5000,
    maxBuffer: 2 * 1024 * 1024,
  });
  if (isHdcListTargetsProbeOk(probe)) {
    hdcServerWarmedExe = executable;
    return true;
  }
  return false;
}

/**
 * 解析可执行的 hdc。
 *
 * 顺序：`HARNESS_HDC_EXE` / `HDC_EXE`（须为可执行文件路径）→ PATH 上的 `hdc` →
 * 自 `framework.local.json`（自 cwd 向上找到实例根）`toolchain.devEcoStudio.installPath` 推导
 * `…/sdk/default/openharmony/toolchains/hdc(.exe)`。
 *
 * Cursor / CI 子进程常 **不继承** 用户图形会话里配的 PATH；本回退与 hvigor 已配置的 DevEco 路径对齐。
 */
export function resolveHdcExecutableSync(): string {
  if (cachedHdcExecutable !== null) {
    return cachedHdcExecutable;
  }

  const fromEnv = (process.env.HARNESS_HDC_EXE ?? process.env.HDC_EXE ?? '').trim();
  if (fromEnv && fs.existsSync(fromEnv) && hdcListTargetsProbe(fromEnv)) {
    cachedHdcExecutable = fromEnv;
    return fromEnv;
  }

  if (hdcListTargetsProbe('hdc')) {
    cachedHdcExecutable = 'hdc';
    return 'hdc';
  }

  const root = findFrameworkInstanceRoot(process.cwd());
  if (root) {
    const dev = loadDevEcoConfig(root);
    const installPath = dev?.installPath?.trim();
    if (installPath) {
      const candidate = defaultHdcPathUnderDevEco(installPath);
      if (fs.existsSync(candidate) && hdcListTargetsProbe(candidate)) {
        cachedHdcExecutable = candidate;
        return candidate;
      }
      if (fs.existsSync(candidate)) {
        cachedHdcExecutable = candidate;
        warmHdcServerForExecutable(candidate);
        return candidate;
      }
    }
  }

  cachedHdcExecutable = 'hdc';
  warmHdcServerForExecutable('hdc');
  return 'hdc';
}

/** 仅单测或需要强制重解析 PATH / 配置变更时使用。 */
export function resetHdcExecutableCache(): void {
  cachedHdcExecutable = null;
}

/**
 * 执行键里的设备与显示身份——HARNESS_HDC_TARGET 优先，否则 `hdc list targets` 恰好一台时取其
 * 序列号；显示环境取 `wm size`（best-effort）。设备身份未知时不允许同键复用。
 *
 * plan 5e1c7a93 D2：原为 check-testing.ts 的模块私有函数，UT leg 也要用，下移到已拥有
 * runHdcRaw / resolveHdcExecutableSync 的本文件，两侧共用一份，不复制。
 * 注意：这两条是**身份查询**，不是装机/执行调用——report-only 与复用轮的"零设备调用"
 * 承诺不含它们（见 plan §6）。
 */
export function resolveExecutionDeviceIdentity(): { device: string | null; display_env: string } {
  let device = process.env.HARNESS_HDC_TARGET?.trim() || null;
  let exe: string | null = null;
  try {
    exe = resolveHdcExecutableSync();
  } catch {
    exe = null;
  }
  if (!device && exe) {
    try {
      const probe = runHdcRaw(exe, ['list', 'targets'], { timeout: 5000 });
      const lines = String(probe.stdout ?? '').split(/\r?\n/).map(l => l.trim()).filter(l => l && !/\[Empty\]/i.test(l));
      if (probe.status === 0 && lines.length === 1) device = lines[0];
    } catch {
      /* 探测失败 = 设备未知 */
    }
  }
  let displayEnv = '';
  if (device && exe) {
    try {
      const wm = runHdcRaw(exe, ['-t', device, 'shell', 'wm', 'size'], { timeout: 5000 });
      if (wm.status === 0) displayEnv = String(wm.stdout ?? '').split(/\r?\n/)[0].trim();
    } catch {
      displayEnv = '';
    }
  }
  return { device, display_env: displayEnv };
}

/**
 * 解析 hdc 所在 toolchains 目录（不要求 `hdc list targets` 探测成功）。
 * 供 Python/Hypium 子进程 PATH 注入：Hypium 以裸命令 `hdc` 查找，不读 Node 侧绝对路径。
 */
export function resolveHdcToolchainsDirSync(): string | null {
  const fromEnv = (process.env.HARNESS_HDC_EXE ?? process.env.HDC_EXE ?? '').trim();
  if (fromEnv) {
    const absEnv = path.isAbsolute(fromEnv) ? fromEnv : path.resolve(fromEnv);
    if (fs.existsSync(absEnv)) {
      return path.dirname(absEnv);
    }
  }

  const exe = resolveHdcExecutableSync();
  if (exe && exe !== 'hdc') {
    const abs = path.isAbsolute(exe) ? exe : path.resolve(exe);
    if (fs.existsSync(abs)) {
      return path.dirname(abs);
    }
  }

  const root = findFrameworkInstanceRoot(process.cwd());
  if (root) {
    const dev = loadDevEcoConfig(root);
    const installPath = dev?.installPath?.trim();
    if (installPath) {
      const candidate = defaultHdcPathUnderDevEco(installPath);
      if (fs.existsSync(candidate)) {
        return path.dirname(candidate);
      }
    }
  }

  return null;
}

/**
 * 将 hdc toolchains 目录 prepend 到 PATH / Path。
 * Claude Code CLI、CI 等子进程常不继承用户图形会话 PATH；与 `resolveHdcExecutableSync` 互补。
 */
export function mergeEnvWithHdcOnPath(base: NodeJS.ProcessEnv): NodeJS.ProcessEnv {
  const dir = resolveHdcToolchainsDirSync();
  if (!dir) {
    return { ...base };
  }
  const sep = path.delimiter;
  const merged = `${dir}${sep}${base.Path ?? base.PATH ?? ''}`;
  const out: NodeJS.ProcessEnv = { ...base, PATH: merged };
  if (process.platform === 'win32') {
    out.Path = merged;
  }
  return out;
}

export interface OhosTestMetadata {
  bundleName: string;
  ohosTestModuleName: string;
  testRunner: string;
  /** 单条用例超时（ms），传给 aa test -w */
  testTimeoutMs: number;
}

export interface DeviceProbeResult {
  available: boolean;
  hdcPresent: boolean;
  targets: string[];
  raw: string;
}

export interface HdcInstallResult {
  ok: boolean;
  exitCode: number;
  durationMs: number;
  output: string;
  diagnosis?: HdcFailureDiagnosis;
}

export interface AaTestResult {
  ok: boolean;
  exitCode: number;
  durationMs: number;
  /** 完整 stdout + stderr（截断到 MAX_LOG_CHARS） */
  output: string;
  /** hypium 解析后的统计；仅当能解析到 OHOS_REPORT_RESULT 时填充 */
  report?: HypiumTestResult;
  diagnosis?: HdcFailureDiagnosis;
}

export type HdcFailureKind =
  | 'device_locked'
  | 'ability_start_failed'
  | 'aa_test_timeout'
  | 'aa_test_no_result'
  | 'install_failed'
  | 'install_downgrade'
  | 'install_signature_mismatch'
  | 'install_conflict'
  | 'test_failed';

export interface HdcFailureDiagnosis {
  systemSetup?: import('../../../harness/scripts/utils/device-unlock-helper').DeviceSetupObservation;
  kind: HdcFailureKind;
  summary: string;
  suggestion: string;
}

export interface OnDeviceUtRunResult {
  /** 是否真正进入装机/执行阶段（false：被 env 跳过 / 工具不存在 / 找不到 hap） */
  executed: boolean;
  toolMissing?: boolean;
  skippedByEnv?: boolean;
  /**
   * 哪一阶段触发的失败（只在失败时设置）；用于 check-ut.ts 显示更精准的诊断：
   *   'metadata' = 解析 bundle / module 失败
   *   'hap_not_found' = 找不到 ohosTest 出包
   *   'install' = hdc install 失败
   *   'run' = aa test 启动失败 / 异常退出
   *   'no_pass' = 跑通但有用例 fail / error
   */
  failedAt?: 'metadata' | 'hap_not_found' | 'install' | 'run' | 'no_pass';
  /** ohosTest 产物发现阶段是否命中 unsigned HAP；不据此单独推断签名原因。 */
  unsignedPresent?: boolean;
  artifactValidation?: ReturnType<typeof detectStaleSignedSuspect>;
  durationMs: number;
  /** 总日志（命令拼接 + 各阶段输出），落盘 + 报告展示 */
  logExcerpt: string;
  /** 完整日志落盘路径（相对 cwd） */
  logPath?: string;
  /** 各阶段细分结果 */
  install?: HdcInstallResult;
  aaTest?: AaTestResult;
  metadata?: OhosTestMetadata;
  /** 直接复用 hvigor-runner 的 HypiumTestResult，让上层报告统一 */
  report?: HypiumTestResult;
  /** 错误条目，给 check 报告 */
  errors: Array<{ message: string }>;
}

// ----------------------------------------------------------------------------
// JSON5 解析（HarmonyOS 配置文件常含注释、尾逗号；与 check-coding.ts 同源）
// ----------------------------------------------------------------------------
function parseJson5(content: string): unknown {
  let stripped = content.replace(/^\s*\/\/.*$/gm, '');
  stripped = stripped.replace(/([^"':])\s*\/\/.*$/gm, '$1');
  stripped = stripped.replace(/\/\*[\s\S]*?\*\//g, '');
  stripped = stripped.replace(/,(\s*[}\]])/g, '$1');
  return JSON.parse(stripped);
}

// ----------------------------------------------------------------------------
// 元数据解析
// ----------------------------------------------------------------------------

/**
 * 从 AppScope/app.json5 读取 bundleName。
 * 找不到文件或字段缺失抛错（让调用方翻译成 BLOCKER FAIL，不静默兜底）。
 */
export function loadAppBundleName(projectRoot: string, onInvalid: (details: string) => never = details => { throw new Error(details); }): string {
  const appJson = path.join(projectRoot, 'AppScope', 'app.json5');
  if (!fs.existsSync(appJson)) {
    return onInvalid(`未找到 AppScope/app.json5：${appJson}`);
  }
  let obj: { app?: { bundleName?: string } };
  try { obj = parseJson5(fs.readFileSync(appJson, 'utf-8')) as typeof obj; }
  catch (error) { if (error instanceof SyntaxError) return onInvalid(`AppScope/app.json5 不是合法 JSON5：${error.message}`); throw error; }
  const name = obj?.app?.bundleName;
  if (!name || typeof name !== 'string') {
    return onInvalid('AppScope/app.json5 > app.bundleName 缺失或非字符串');
  }
  return name;
}

/** device-testing 装机门禁：与「本次编译输入」对齐的版本信息（来源 AppScope/app.json5）。 */
export interface AppInstallCandidateMeta {
  bundleName: string;
  /** 缺失时为 null，仅跳过数值型降级预检，不阻断装机尝试 */
  versionCode: number | null;
  versionName?: string;
}

/**
 * 读取 bundleName + versionCode（可选），用于与设备 bm dump 对比。
 * versionCode 未声明或为非法类型时返回 null，由上层决定是否跳过降级比对。
 */
export function loadAppInstallCandidateMeta(projectRoot: string): AppInstallCandidateMeta {
  const appJson = path.join(projectRoot, 'AppScope', 'app.json5');
  if (!fs.existsSync(appJson)) {
    throw new Error(`未找到 AppScope/app.json5：${appJson}`);
  }
  const obj = parseJson5(fs.readFileSync(appJson, 'utf-8')) as {
    app?: {
      bundleName?: string;
      versionCode?: number | string;
      versionName?: string;
    };
  };
  const name = obj?.app?.bundleName;
  if (!name || typeof name !== 'string') {
    throw new Error('AppScope/app.json5 > app.bundleName 缺失或非字符串');
  }

  let versionCode: number | null = null;
  const rawVc = obj?.app?.versionCode;
  if (typeof rawVc === 'number' && Number.isFinite(rawVc)) {
    versionCode = rawVc;
  } else if (typeof rawVc === 'string') {
    const s = rawVc.trim();
    if (s && /^\d+$/.test(s)) {
      versionCode = Number(s);
    }
  }

  const versionName =
    typeof obj?.app?.versionName === 'string' ? obj.app.versionName : undefined;

  return { bundleName: name, versionCode, versionName };
}

/**
 * 读取模块的 ohosTest module.json5，拿到 ohosTest module name。
 * srcPath：模块相对项目根的路径（如 `02-Feature/FeatureAlpha`），即 build-profile.json5
 *          modules[].srcPath 去掉 './' 前缀。
 */
export function loadOhosTestModuleName(projectRoot: string, srcPath: string): string {
  const file = path.join(projectRoot, srcPath, 'src', 'ohosTest', 'module.json5');
  if (!fs.existsSync(file)) {
    throw new Error(`未找到 ohosTest/module.json5：${file}`);
  }
  const obj = parseJson5(fs.readFileSync(file, 'utf-8')) as { module?: { name?: string } };
  const name = obj?.module?.name;
  if (!name || typeof name !== 'string') {
    throw new Error(`${file} > module.name 缺失或非字符串`);
  }
  return name;
}

/**
 * 综合解析跑测试需要的全部元数据。
 * testRunner / timeoutMs 允许从 framework.config.json > toolchain.hmosDevice 覆盖；都不配置则走 hypium 默认。
 */
export function loadOhosTestMetadata(projectRoot: string, srcPath: string, built?: { bundle: string; module: string }): OhosTestMetadata {
  const bundleName = built?.bundle ?? loadAppBundleName(projectRoot);
  const ohosTestModuleName = built?.module ?? loadOhosTestModuleName(projectRoot, srcPath);
  const cfg = loadHmosDeviceConfig(projectRoot) ?? {};
  const testRunner = cfg.testRunner || '/ets/testrunner/OpenHarmonyTestRunner';
  const testTimeoutMs = Number(cfg.aaTestTimeoutMs) || 60_000;
  return { bundleName, ohosTestModuleName, testRunner, testTimeoutMs };
}

export interface OhosTestDiscoveryResult {
  signedPath: string | null;
  artifactValidation?: ReturnType<typeof detectStaleSignedSuspect>;
  diagnostic?: string;
  /** 与 signedPath 同目录（或扫描到的首个）未签名产物，用于 sign-skip 分层诊断 */
  unsignedPath: string | null;
  /** 实际扫描过的 outputs/ohosTest 目录（相对 projectRoot，正斜杠） */
  scannedDirs: string[];
}

/**
 * 在模块的 build/<product>/outputs/ohosTest/ 下发现已签名 / 未签名 hap。
 * 命名约定（hvigor 5.x）：`<srcModuleName>-ohosTest-signed.hap`，
 *   srcModuleName 取 build-profile.json5 modules[].name（即 contracts.modules[].name）。
 * 只扫描所选 product；省略参数时按现有工程配置解析，不能跨 product 猜包。
 * unsignedPath/scannedDirs 仅供缺包诊断；配对结论来自实际选中的 signed。
 */
export function discoverOhosTestArtifacts(
  projectRoot: string,
  srcPath: string,
  srcModuleName: string,
  buildProduct?: string,
): OhosTestDiscoveryResult {
  let selectedProduct = buildProduct?.trim();
  if (!selectedProduct) {
    try { selectedProduct = detectProduct(projectRoot); }
    catch (error) { return { signedPath: null, unsignedPath: null, scannedDirs: [], diagnostic: (error as Error).message }; }
  }
  const segments = [selectedProduct];

  const scannedDirs: string[] = [];
  let signedPath: string | null = null;
  let unsignedPath: string | null = null;

  const scanDir = (dir: string): void => {
    if (!fs.existsSync(dir)) return;
    scannedDirs.push(path.relative(projectRoot, dir).split(path.sep).join('/'));
    let files: string[];
    try {
      files = fs.readdirSync(dir);
    } catch {
      return;
    }
    if (!signedPath) {
      const conventional = path.join(dir, `${srcModuleName}-ohosTest-signed.hap`);
      if (fs.existsSync(conventional)) {
        signedPath = conventional;
      } else {
        const hit = files.find((f) => f.endsWith('-signed.hap'));
        if (hit) signedPath = path.join(dir, hit);
      }
    }
    if (!unsignedPath) {
      const conventionalUnsigned = path.join(dir, `${srcModuleName}-ohosTest-unsigned.hap`);
      if (fs.existsSync(conventionalUnsigned)) {
        unsignedPath = conventionalUnsigned;
      } else {
        const hitU = files.find((f) => f.endsWith('-unsigned.hap'));
        if (hitU) unsignedPath = path.join(dir, hitU);
      }
    }
  };

  for (const seg of segments) {
    scanDir(path.join(projectRoot, srcPath, 'build', seg, 'outputs', 'ohosTest'));
  }

  const artifactValidation = signedPath ? detectStaleSignedSuspect(signedPath) : undefined;
  return { signedPath, unsignedPath, scannedDirs, artifactValidation };
}

/**
 * 薄包装（codex round2 采纳）：保持既有 `string | null` 契约，provider
 * `providers/device-test.ts` 公开导出此函数，签名不变。需要 unsignedPath/scannedDirs
 * 的调用方应改用 discoverOhosTestArtifacts。
 */
export function findOhosTestSignedHap(
  projectRoot: string,
  srcPath: string,
  srcModuleName: string,
  buildProduct?: string,
): string | null {
  const result = discoverOhosTestArtifacts(projectRoot, srcPath, srcModuleName, buildProduct);
  return result.artifactValidation?.status === 'valid' ? result.signedPath : null;
}

/** runHvigorTest 内模块级直传的签名诊断（plan d7e4b2a9 t3③；不承担跨阶段传输，仅同函数内传递）。 */
export interface OhosTestSignDiagnosis {
  signSkipped?: boolean;
  signingConfigMissing?: boolean;
  /**
   * 磁盘上检测到的已签名主 HAP 路径（discoverAppHapArtifacts 结果，仅扫描文件系统，
   * 不验证来源）。codex round5 修正：不得断言"本轮/本环境已验证可签名"，只能作为
   * "headless 全局不支持签名"这一归因不成立的弱证据。
   */
  mainAppSignedPath?: string | null;
}

function ohosTestSignReasonLine(signDiag?: OhosTestSignDiagnosis): { text: string; withHostFix: boolean } {
  if (signDiag?.signingConfigMissing) {
    return {
      text: 'hvigor 明确报告 signingConfigs 未配置（No signingConfigs profile is configured）。',
      withHostFix: true,
    };
  }
  if (signDiag?.signSkipped) {
    return {
      text: 'hvigor 明确跳过签名，具体原因见构建日志。',
      withHostFix: false,
    };
  }
  return {
    text: '具体原因未知（未取得 hvigor 签名跳过的机读标志）。',
    withHostFix: true,
  };
}

/**
 * ohosTest signed HAP 未命中时的分层诊断（plan d7e4b2a9 t3②④，codex round3 采纳）：
 * (a) unsignedPath 存在 → 确定层："ohosTest HAP 已构建但未发现对应 signed HAP"；
 * (b) signingConfigMissing → 追加 hvigor 明确原因；
 * (c) 仅 signSkipped → 追加"见构建日志"，不臆测具体原因；
 * (d) 两标志皆无 → 原因未知，仅给核查建议。
 * mainAppSignedPath 非空时额外输出弱证据句（磁盘上检测到已签名主 HAP，来源未核实，
 * 仅提示"headless 全局不支持签名"这一归因未必成立，不断言"本环境已验证可签名"，
 * codex round5 收窄）——原因层复用同一套 (b)/(c)/(d) 拼接，不重复造词。
 * unsignedPath 缺失（即真的从未构建过）时返回 null，调用方回退到通用"请先 genOnDeviceTestHap"文案。
 */
export function describeOhosTestSignSkipDiagnosis(
  discovery: OhosTestDiscoveryResult,
  signDiag?: OhosTestSignDiagnosis,
): string | null {
  if (!discovery.unsignedPath) return null;

  const lines: string[] = ['ohosTest HAP 已构建但未发现对应 signed HAP。', `unsigned 产物：${discovery.unsignedPath}`];

  if (signDiag?.mainAppSignedPath) {
    lines.push(
      `磁盘上检测到已签名的主 HAP（${signDiag.mainAppSignedPath}），来源未核实（可能产出于本次或历史 headless 构建，` +
        '也可能来自 DevEco 会话）——不构成"当前 headless 环境已验证可签名"的证据，仅提示 ohosTest 未签名不一定是' +
        ' headless 全局限制，请结合下方具体原因判断。',
    );
  }

  const reason = ohosTestSignReasonLine(signDiag);
  lines.push(reason.text);
  if (reason.withHostFix) {
    lines.push(
      '修复建议（二选一）：① 在 DevEco 配置签名（如启用自动签名），并确认 build-profile.json5 最终存在可供 headless hvigor 使用的 signingConfigs；' +
        '② 扩展自定义签名任务，使其覆盖 ohosTest 产物。',
    );
  }

  return lines.join('\n');
}

// ----------------------------------------------------------------------------
// 设备探测
// ----------------------------------------------------------------------------

export function probeDevices(): DeviceProbeResult {
  const exe = resolveHdcExecutableSync();
  const probe = runHdcRaw(exe, [...hdcTargetPrefix(), 'list', 'targets'], {
    timeout: 5000,
    maxBuffer: 2 * 1024 * 1024,
  });
  if (probe.error || probe.status !== 0) {
    return {
      available: false,
      hdcPresent: false,
      targets: [],
      raw: probe.stderr ?? probe.error?.message ?? '',
    };
  }
  const raw = (probe.stdout ?? '').trim();
  if (!raw || /^\[?Empty\]?$/i.test(raw)) {
    return { available: false, hdcPresent: true, targets: [], raw };
  }
  const targets = raw.split(/\r?\n/).map(s => s.trim()).filter(Boolean);
  return { available: targets.length > 0, hdcPresent: true, targets, raw };
}

// ----------------------------------------------------------------------------
// hdc install / aa test
// ----------------------------------------------------------------------------

function truncate(s: string): string {
  return s.length > MAX_LOG_CHARS ? s.slice(0, MAX_LOG_CHARS) + '\n... [truncated]' : s;
}

/** 多设备时指定序列号：`hdc -t <id> ……`（环境变量 `HARNESS_HDC_TARGET`）。导出供 `probeDevices` 等与装机链路对齐。 */
export function hdcTargetPrefix(): string[] {
  const t = process.env.HARNESS_HDC_TARGET?.trim();
  return t ? ['-t', t] : [];
}

function runHdc(args: string[], timeoutMs = 60_000, serial?: string): SpawnSyncReturns<string> {
  const exe = resolveHdcExecutableSync();
  return runHdcRaw(exe, [...(serial ? ['-t', serial] : hdcTargetPrefix()), ...args], {
    timeout: timeoutMs,
    maxBuffer: 64 * 1024 * 1024,
  });
}

export interface HdcBmDumpResult {
  exitCode: number;
  output: string;
}

/** `hdc shell bm dump -n <bundleName>`，输出形态随 API 版本可能为 JSON 或混排文本。 */
export function runHdcShellBmDump(bundleName: string, timeoutMs = 45_000, serial?: string): HdcBmDumpResult {
  const ret = runHdc(['shell', 'bm', 'dump', '-n', bundleName], timeoutMs, serial);
  const merged = `${ret.stdout ?? ''}\n${ret.stderr ?? ''}`;
  return { exitCode: ret.status ?? -1, output: merged.trim() };
}

export interface MainAbilityFromDumpResult {
  ability: string | null;
  /** coarse strategy label for logs */
  strategy: 'json_ability_infos' | 'text_main' | 'text_first_ability' | 'none';
}

/**
 * Parse main/entry ability name from `hdc shell bm dump -n <bundle>` output.
 * Output shape varies by HarmonyOS API version (JSON or mixed text).
 */
export function discoverMainAbilityFromBmDump(output: string): string | null {
  const r = discoverMainAbilityFromBmDumpDetailed(output);
  return r.ability;
}

export function discoverMainAbilityFromBmDumpDetailed(output: string): MainAbilityFromDumpResult {
  const text = output.trim();
  if (!text) return { ability: null, strategy: 'none' };

  // JSON path: abilityInfos[]
  if (text.includes('abilityInfos') || text.startsWith('{')) {
    try {
      const jsonStart = text.indexOf('{');
      const jsonSlice = jsonStart >= 0 ? text.slice(jsonStart) : text;
      const obj = JSON.parse(jsonSlice) as {
        abilityInfos?: Array<{ name?: string; launchType?: string; visible?: boolean }>;
      };
      const infos = obj?.abilityInfos;
      if (Array.isArray(infos) && infos.length > 0) {
        const standardVisible = infos.find(
          a =>
            a?.name &&
            String(a.launchType ?? '').toLowerCase() === 'standard' &&
            a.visible !== false,
        );
        if (standardVisible?.name) {
          return { ability: standardVisible.name.trim(), strategy: 'json_ability_infos' };
        }
        const named = infos.find(a => a?.name?.trim());
        if (named?.name) {
          return { ability: named.name.trim(), strategy: 'json_ability_infos' };
        }
      }
    } catch {
      /* fall through to text heuristics */
    }
  }

  // Text: explicit MainAbility / EntryAbility
  for (const candidate of ['MainAbility', 'EntryAbility', 'PhoneAbility']) {
    if (new RegExp(`"${candidate}"|'${candidate}'|\\b${candidate}\\b`).test(text)) {
      return { ability: candidate, strategy: 'text_main' };
    }
  }

  // Text: first *Ability in abilityInfos block
  const blockMatch = text.match(/abilityInfos[\s\S]{0,4000}?"name"\s*:\s*"([A-Za-z][A-Za-z0-9_]*)"/i);
  if (blockMatch?.[1]) {
    return { ability: blockMatch[1], strategy: 'text_first_ability' };
  }

  const anyAbility = text.match(/\b([A-Za-z][A-Za-z0-9_]*Ability)\b/);
  if (anyAbility?.[1]) {
    return { ability: anyAbility[1], strategy: 'text_first_ability' };
  }

  return { ability: null, strategy: 'none' };
}

/** bm uninstall：`bm uninstall -n bundleName`，可选 `-k` 保留用户数据（参见宿主 bm-tool）。 */
export function uninstallBundleViaBm(bundleName: string, opts?: { keepUserData?: boolean }): HdcBmDumpResult {
  const args = ['shell', 'bm', 'uninstall', '-n', bundleName];
  if (opts?.keepUserData) {
    args.push('-k');
  }
  const ret = runHdc(args, 120_000);
  const merged = `${ret.stdout ?? ''}\n${ret.stderr ?? ''}`;
  return { exitCode: ret.status ?? -1, output: merged.trim() };
}

export interface InstalledBundleVersionParse {
  /** true：解析认为 bundle 已安装（含 dump 成功但版本码未解析出） */
  installed: boolean;
  /** 已从输出中提取的版本码；无法解析时为 null（含 bm dump 报 0 的情形，见 versionCodeUnknownReason） */
  versionCode: number | null;
  /** 无法从文本判定是否安装时供上层记录 */
  ambiguous?: boolean;
  /**
   * plan b3d7e5a1 T3：部分 HarmonyOS 的 bm dump 会把 versionCode 误报为 0。0 不是确定值——在解析边界
   * 归为 null 并注明原因，调用方不再各自特判 0；installed 仍按原始文本判定（0 不能把已安装变成未安装）。
   */
  versionCodeUnknownReason?: 'parsed_zero';
}

/**
 * 从 bm dump 文本中提取 versionCode，并粗判「是否未安装」。
 * 不同 OS/API 输出差异大，失败时不抛错，由 ambiguous / versionCode=null 表达不确定性。
 */
export function parseInstalledBundleVersionFromDump(output: string): InstalledBundleVersionParse {
  const text = output.trim();

  const notInstalledHints =
    /bundle\s*(name\s*)?does\s*not\s*exist|cannot\s*find|failed\s+to\s+query|no\s+bundle|not\s+installed|不存在|未安装|查询失败|bundleinfo\s*is\s*empty|error\s*code\s*:\s*\d{5}/i.test(
      text,
    );

  let versionCode: number | null = null;
  const q = text.match(/"versionCode"\s*:\s*(\d+)/i);
  const plain = q ?? text.match(/\bversionCode\s*[:=]\s*(\d+)/i);
  if (plain) {
    const n = Number(plain[1]);
    if (Number.isFinite(n)) {
      versionCode = n;
    }
  }

  if (versionCode === null && text.startsWith('{')) {
    try {
      const obj = JSON.parse(text) as { versionCode?: number };
      if (typeof obj?.versionCode === 'number' && Number.isFinite(obj.versionCode)) {
        versionCode = obj.versionCode;
      }
    } catch {
      /* 非单一 JSON */
    }
  }

  const hasBundleShape =
    /hapModuleInfos|\bbundleName\b|abilityInfos|applicationInfo/i.test(text);

  let installed = false;
  if (notInstalledHints) {
    installed = false;
  } else if (versionCode !== null || hasBundleShape) {
    installed = true;
  }

  const ambiguous = !notInstalledHints && !installed && text.length > 0;

  const parsedZero = versionCode === 0;
  return {
    installed,
    versionCode: parsedZero ? null : versionCode,
    ambiguous: ambiguous || undefined,
    ...(parsedZero ? { versionCodeUnknownReason: 'parsed_zero' as const } : {}),
  };
}

/**
 * 基于 hdc install 合并日志做启发式分类（中文建议便于 Skill / harness 展示）。
 */
export function diagnoseHdcInstallFailure(output: string, exitCode: number): HdcFailureDiagnosis {
  const lower = output.toLowerCase();

  // S9：**锁屏必须先判**——此前 install 诊断器从不产出 device_locked，于是 install 路径上
  // 的锁屏恢复分支实际不可达（锁屏被归入泛化的 install_failed，指引指向"检查签名/包名"）。
  // 与 aa test 侧同一组信号，保持两条路径判据一致。
  if (/screen is locked|unlock screen failed|device screen is locked|need.*unlock|Error Code:\s*10106102/i.test(output)) {
    return {
      kind: 'device_locked',
      summary: '设备已连接，但 hdc install 期间屏幕处于锁定状态。',
      suggestion:
        '请人解锁真机并保持在桌面/前台后重跑；这是环境问题，不要改动代码或签名配置。',
    };
  }

  const downgradeHints =
    /versioncode|version\s*code|downgrade|lower\s+version|older\s+version|版本.*低|降级|无法降级|code\s*962|code\s*956/i.test(
      output,
    );
  if (downgradeHints) {
    return {
      kind: 'install_downgrade',
      summary: `疑为版本降级或设备端版本更高导致拒绝覆盖（hdc install exit=${exitCode}）。`,
      // 本诊断被 UT 与 testing 链共用：只陈述场景中立的事实与风险，
      // 各链路的处置策略（UT=等用户手动处理 / testing=受控卸载重试通道）由各自聚合层追加。
      suggestion: [
        '设备上已装更高 versionCode 的同名应用，安装被拒绝——这是设备环境问题，不是代码或工具链问题。',
        '⚠️ 卸载可解除冲突，但会清除该应用在设备上的全部用户数据（钱包类=卡片/凭据），属破坏性动作。',
        '不要为绕过而提高 app.versionCode：受源码改动门禁约束，且治标不治本。',
      ].join('\n'),
    };
  }

  const sigHints =
    /signature|signing|certificate|cert\b|签名|验签|9625652|9578716/i.test(output);
  if (sigHints) {
    return {
      kind: 'install_signature_mismatch',
      summary: `疑为签名/证书与设备上已装应用不一致（hdc install exit=${exitCode}）。`,
      suggestion: [
        '确认 debug/release 签名配置与设备上现有包一致；或先卸载旧包再安装当前包。',
        '可手动：`hdc shell bm uninstall -n <bundleName>` 后再执行 `hdc install -r <hap>`。',
      ].join('\n'),
    };
  }

  const conflictHints =
    /conflict|inconsistent|mismatch|already\s+exists|duplicate|冲突|不一致|包名/i.test(lower);
  if (conflictHints && !/successfully/.test(lower)) {
    return {
      kind: 'install_conflict',
      summary: `疑为包冲突或元数据不一致（hdc install exit=${exitCode}）。`,
      suggestion: [
        '检查 bundleName 是否与设备上其他壳应用冲突；清理冲突应用或更换调试包名。',
        '查看完整日志中的错误码行；必要时指定设备：`HARNESS_HDC_TARGET=<序列号>`。',
      ].join('\n'),
    };
  }

  return {
    kind: 'install_failed',
    summary: `hdc install 失败 (exit=${exitCode})。`,
    suggestion: [
      '检查设备是否在线且已授权、存储空间是否充足；',
      '核对签名/包名是否与设备上已有应用冲突；可先手动执行日志中的 hdc install 命令查看设备侧报错。',
      '多设备连接时请设置 HARNESS_HDC_TARGET 与 hdc list targets 中的序列号一致。',
    ].join('\n'),
  };
}

/**
 * `hdc install -r <hap>`。-r 表示已存在则覆盖。
 * 注意 hdc 即使 install 失败 stderr 也常为空，需要扫 stdout 找 "msg:install bundle successfully"
 * 之类标志位才稳。这里用 exit code 0 + 不含 "fail/error" 关键词作为成功判据。
 */
export function installHap(hapPath: string, serial?: string): HdcInstallResult {
  const t0 = Date.now();
  const ret = runHdc(['install', '-r', hapPath], 60_000, serial);
  const out = truncate(`$ hdc install -r ${hapPath}\n${ret.stdout ?? ''}\n${ret.stderr ?? ''}`);
  const lower = out.toLowerCase();
  const hasFailureWord = /\bfailed\b|install failed|error\b/.test(lower) && !/successfully/.test(lower);
  const ok = ret.status === 0 && !hasFailureWord;
  const diagnosis = ok ? undefined : diagnoseHdcInstallFailure(out, ret.status ?? -1);
  return { ok, exitCode: ret.status ?? -1, durationMs: Date.now() - t0, output: out, diagnosis };
}

export function isHypiumClassName(name: string): boolean {
  return /^[A-Za-z0-9_.-]+$/.test(name);
}

/**
 * `hdc shell aa test -b <bundle> -m <module> -s unittest <runner> -w <ms>`。
 * 触发 OpenHarmonyTestRunner 在设备上执行 hypium 测试，stdout 同步回流。
 */
export function runAaTest(meta: OhosTestMetadata, testClasses?: string[], execute = runHdc): AaTestResult {
  const t0 = Date.now();
  const { snapshotFaultlogSet, diagnoseNavigationFailure, applicationHilogWindow } = require('./device-crash-diagnostics') as typeof import('./device-crash-diagnostics');
  const probe = { runHdc: (args: string[]): string | null => {
    try { const result = execute(args, 8000); return result.error || result.status !== 0 ? null : result.stdout ?? ''; } catch { return null; }
  } };
  const faultBaseline = snapshotFaultlogSet(probe);
  const hilogBefore = probe.runHdc(['shell', 'hilog', '-x']);
  const cmdParts = [
    'shell', 'aa', 'test',
    '-b', meta.bundleName,
    '-m', meta.ohosTestModuleName,
    '-s', 'unittest', meta.testRunner,
    '-w', String(meta.testTimeoutMs),
  ];
  if (testClasses?.length) {
    if (testClasses.some(name => !isHypiumClassName(name))) throw new Error('unsupported Hypium class selector');
    cmdParts.push('-s', 'class', testClasses.join(','));
  }
  // aa test 的整体 walltime 上界：每条用例 timeoutMs * 估算（最少 5 分钟）
  const walltimeMs = Math.max(5 * 60_000, meta.testTimeoutMs * 10);
  const ret = execute(cmdParts, walltimeMs);
  let out = truncate(`$ hdc ${cmdParts.join(' ')}\n${ret.stdout ?? ''}\n${ret.stderr ?? ''}`);

  const report = parseHypiumStdout(out);
  // 判定是否真的跑过：
  //   1) hdc 命令本身要 exit 0
  //   2) 必须看到 OHOS_REPORT_RESULT 行（不然只是装包成功但 ability 没 ready）
  //   3) Failure + Error 都为 0
  const hasResult = !!report;
  const noFailure = report ? report.failed === 0 : false;
  const ok = ret.status === 0 && hasResult && noFailure;
  let diagnosis = ok
    ? undefined
    : classifyAaTestFailure(out, ret.status ?? -1, report);
  if (!report) {
    const crash = diagnoseNavigationFailure(meta.bundleName, faultBaseline, probe);
    const hilog = applicationHilogWindow(hilogBefore, probe.runHdc(['shell', 'hilog', '-x']), meta.bundleName);
    const crashNote = crash.kind === 'crash_suspected' ? `本应用新增崩溃：${crash.faultFiles.join(', ')}\n${crash.excerpt}`
      : crash.kind === 'diagnosis_unavailable' ? `崩溃诊断不可用：${crash.reason}` : '未发现本应用新增 faultlog；不能据此判定设备或代码责任。';
    out += `\n[aa-test diagnosis]\n${crashNote}\n[application hilog]\n${hilog}\n`;
    if (crash.kind === 'crash_suspected') diagnosis = { kind: 'test_failed', summary: crashNote,
      suggestion: '按本次新增崩溃证据诊断 UT/执行载体；涉及业务源码时交 coding，不因无结果盲目重跑。' };
    else if (diagnosis) {
      const device = classifyAaTestFailure(hilog, ret.status ?? -1);
      if (device.kind === 'device_locked') diagnosis = device;
      const setup = process.env.HARNESS_HDC_TARGET ? (require('../../../harness/scripts/utils/device-readiness-deps') as typeof import('../../../harness/scripts/utils/device-readiness-deps')).readLockScreenSnapshot(process.env.HARNESS_HDC_TARGET, args => {
        const r = execute(args.slice(2), 8000); return { ok: r.status === 0 && !r.error, out: r.stdout ?? '' };
      }).systemSetup : undefined;
      if (setup) diagnosis = { kind: 'aa_test_no_result', systemSetup: setup, summary: DEVICE_SETUP_GUIDANCE, suggestion: DEVICE_SETUP_GUIDANCE };
      diagnosis = { ...diagnosis, summary: `${diagnosis.summary}\n${crashNote}\n${hilog}` };
    }
  }

  return {
    ok,
    exitCode: ret.status ?? -1,
    durationMs: Date.now() - t0,
    output: out,
    report,
    diagnosis,
  };
}

// ----------------------------------------------------------------------------
// hypium 输出解析（与 hvigor-runner 保留两份独立解析，避免循环依赖）
// 导出供单元测试用：DevEco / hypium 升级输出格式时这是回归风险最高的点。
// ----------------------------------------------------------------------------

export function parseHypiumStdout(out: string): HypiumTestResult | undefined {
  const result: HypiumTestResult = { total: 0, passed: 0, failed: 0, skipped: 0, failures: [] };
  type Failure = HypiumTestResult['failures'][number];
  type StatusFields = { suite?: string; test?: string; stack?: string; stream?: string; leadingStack?: string };
  let frame: StatusFields = {};
  let started: { suite: string; test?: string } | undefined;
  let suite = '';
  let lastFailure: Failure | undefined;
  const pendingTails: Array<{ failure: Failure; stack: string }> = [];
  const finishTails = () => {
    if (lastFailure && frame.leadingStack) {
      for (const { failure, stack } of pendingTails) failure.message = stack;
      lastFailure.message = frame.leadingStack;
    }
    pendingTails.length = 0;
  };
  for (const line of out.split(/\r?\n/)) {
    const mSummary = /^OHOS_REPORT_RESULT:\s*(?:stream=)?Tests run:\s*(\d+),\s*Failure:\s*(\d+),\s*Error:\s*(\d+),\s*Pass:\s*(\d+)(?:,\s*Ignore:\s*(\d+))?/.exec(line.trim());
    if (mSummary) {
      const [, total, failure, error, passed, skipped] = mSummary;
      result.native_summary = { total: Number(total), failure: Number(failure), error: Number(error), passed: Number(passed),
        ...(skipped === undefined ? {} : { skipped: Number(skipped) }) };
      result.total = result.native_summary.total;
      result.failed = result.native_summary.failure + result.native_summary.error;
      result.passed = result.native_summary.passed;
      result.skipped = result.native_summary.skipped ?? 0;
      // A stack alone at the end closes a run of legacy post-terminal stacks.
      if (!frame.suite && !frame.test && !frame.stream && !frame.stack) finishTails();
      else pendingTails.length = 0;
      frame = {};
      lastFailure = undefined;
      continue;
    }
    const field = /^OHOS_REPORT_STATUS:\s*(class|test|stack|stream)=(.*)$/.exec(line.trim());
    if (field) {
      const key = field[1] as 'class' | 'test' | 'stack' | 'stream';
      const value = field[2].trim();
      if (value && key === 'stack' && lastFailure && !lastFailure.message && !Object.keys(frame).length) {
        frame.leadingStack = value;
      } else if (value) frame[key === 'class' ? 'suite' : key] = value;
      continue;
    }
    const status = /^OHOS_REPORT_STATUS_CODE:\s*(-?\d+)\s*$/.exec(line.trim());
    if (!status) continue;
    const statusCode = Number(status[1]);
    suite = frame.suite ?? started?.suite ?? suite;
    const test = frame.test ?? started?.test;
    const notice = frame.stream && /^(Failure|Error) in (.+)$/u.exec(frame.stream);
    const matchesFrame = notice && (!test || notice[2] === test || notice[2].startsWith(`${test},`) || notice[2].startsWith(`${test}:`));
    if (lastFailure && frame.leadingStack) {
      if (matchesFrame && statusCode !== 1) {
        // This terminal frame identifies its own stack through the native stream.
        frame.stack ??= frame.leadingStack;
        pendingTails.length = 0;
      } else if ((statusCode === 1 || statusCode === 0) && !frame.stack && !frame.stream) {
        finishTails();
      } else if (frame.test && !frame.stack && !frame.stream) {
        // Until another late stack or a start/pass boundary confirms this order,
        // the leading stack could belong to either failure. Never carry it into the new row.
        pendingTails.push({ failure: lastFailure, stack: frame.leadingStack });
      } else pendingTails.length = 0;
    } else pendingTails.length = 0;
    lastFailure = undefined;
    if (statusCode === 1) {
      started = { suite, test: frame.test };
    } else {
      if (matchesFrame || statusCode < 0 && (test || frame.stack || frame.stream)) {
        lastFailure = { suite, test: test ?? '<unknown>', message: frame.stack ?? '', status_code: statusCode,
          ...(matchesFrame ? { stream: frame.stream } : {}) };
        result.failures.push(lastFailure);
      } else if (statusCode === 0 && test) {
        (result.passed_tests ??= []).push({ suite, test });
      }
      started = undefined;
    }
    frame = {};
  }
  return result.native_summary ? result : undefined;
}

export function classifyAaTestFailure(
  output: string,
  exitCode: number,
  report?: HypiumTestResult,
): HdcFailureDiagnosis {
  if (report && report.failed > 0) {
    return {
      kind: 'test_failed',
      summary: `Hypium 用例失败：total=${report.total} passed=${report.passed} failed=${report.failed} skipped=${report.skipped}`,
      suggestion: report.native_summary?.error
        ? '核对原生 Error 对应的逐例记录和日志，按实际触发与观察判断原因并保留已有断言结果。'
        : '按失败用例堆栈修复 UT 预期、被测实现或 Spy/Stub 预设后重跑。',
    };
  }

  if (/screen is locked|unlock screen failed|device screen is locked|Error Code:\s*10106102/i.test(output)) {
    return {
      kind: 'device_locked',
      summary: '设备已连接，但 aa test 启动测试 Ability 时发现屏幕锁定，无法自动解锁。',
      suggestion:
        '请手动解锁真机并保持在桌面/前台（不要锁屏），确认 `hdc list targets` 仍非空后重跑 UT harness。',
    };
  }

  if (/timed?\s*out|timeout|TestFinished-ResultCode:\s*-?2/i.test(output)) {
    return {
      kind: 'aa_test_timeout',
      summary: `aa test 超时或未在期限内返回 Hypium 结果（exit=${exitCode}）。`,
      suggestion:
        '确认设备未息屏、应用测试 Ability 能启动；必要时调大 framework.config.json > toolchain.hmosDevice.aaTestTimeoutMs 后重跑。',
    };
  }

  if (/failed to start ability|start ability failed|TestFinished-ResultCode:\s*-/i.test(output)) {
    return {
      kind: 'ability_start_failed',
      summary: `aa test 未能启动测试 Ability 或启动后异常退出（exit=${exitCode}）。`,
      suggestion:
        '检查 bundleName、ohosTest module.name、testRunner 路径与设备状态；若日志含锁屏/权限/签名等 Error Code，优先按对应提示处理。',
    };
  }

  return {
    kind: 'aa_test_no_result',
    summary: `aa test 未输出 OHOS_REPORT_RESULT（exit=${exitCode}），无法确认用例真实执行。`,
    suggestion:
      // plan 5e1c7a93 D2：日志已按模块命名（hdc-test.<module>.log），实际路径见 check 的 logPath。
      '查看本模块的 hdc-test.<module>.log（实际路径见 check 结果的日志落盘行），原因尚未确认；依据本次设备观察、faultlog 和应用 hilog 定位，不凭单行错误推断 TestRunner 配置有误。输入或环境未变化时不要重复真跑。',
  };
}

// ----------------------------------------------------------------------------
// 总编排：装机 → 跑测 → 落日志
// ----------------------------------------------------------------------------

export interface OnDeviceUtOptions {
  projectRoot: string;
  harnessRoot: string;
  frameworkRoot?: string;
  feature?: string;
  reportDir?: string;
  testClasses?: string[];
  sourceInstall?: { bundle: string; module: string; device: string; hapSha256: string };
  phase: string;
  /** 模块名（contracts.modules[].name，对应 build-profile.json5 modules[].name） */
  srcModuleName: string;
  /** 模块源码相对路径（相对 projectRoot） */
  srcPath: string;
  /**
   * 与 hvigor `-p product=` / `build/<product>/outputs/ohosTest` 对齐的产物目录段。
   * 不传时按现有工程配置解析，不跨 product 扫描采用。
   */
  buildProduct?: string;
  /** 跳过环境变量（v2.2 风格） */
  skipEnvVar?: string;
  /**
   * 模块级签名诊断（plan d7e4b2a9 t3③）：由 runHvigorTest 在同一函数内从当前模块的
   * buildRes 直传，供 hap 未命中时的分层诊断消费。不跨阶段传输（不同模块不串诊断）。
   */
  signDiagnosis?: OhosTestSignDiagnosis;
}

function ensureHdcLogReportDir(
  projectRoot: string,
  feature: string | undefined,
  phase: string,
  frameworkRoot?: string,
  reportDir?: string,
): string {
  if (!reportDir && !feature) throw new Error('reportDir or Feature is required');
  const dir = reportDir ?? featurePhaseReportsDir(projectRoot, feature!, phase, frameworkRoot);
  fs.mkdirSync(dir, { recursive: true });
  return dir;
}

/**
 * 运行期锁屏恢复（t6）——统一走 device-recovery-bridge，与就绪门同一套授权语义。
 * projectRoot 缺失或未登记凭据 → 零输入，只回一句人读指引。
 */
function recoverFromRuntimeLock(opts: OnDeviceUtOptions): ReturnType<typeof import('./device-recovery-bridge').recoverAfterLockFailure> {
  const projectRoot = opts.projectRoot;
  if (!projectRoot) return { recovered: false, note: '无 projectRoot，跳过运行期恢复' };
  // eslint-disable-next-line @typescript-eslint/no-require-imports
  const bridge = require('./device-recovery-bridge') as typeof import('./device-recovery-bridge');
  return bridge.recoverAfterLockFailure(projectRoot, opts.sourceInstall?.device);
}

export function runOnDeviceUt(opts: OnDeviceUtOptions): OnDeviceUtRunResult {
  const t0 = Date.now();
  const errors: Array<{ message: string }> = [];
  const logChunks: string[] = [];
  const append = (s: string) => logChunks.push(s);

  if (opts.skipEnvVar && process.env[opts.skipEnvVar]) {
    return {
      executed: false,
      skippedByEnv: true,
      durationMs: 0,
      logExcerpt: `[skipped] env ${opts.skipEnvVar}=${process.env[opts.skipEnvVar]}`,
      errors: [],
    };
  }

  // 1) 元数据
  let metadata: OhosTestMetadata;
  try {
    metadata = loadOhosTestMetadata(opts.projectRoot, opts.srcPath, opts.sourceInstall);
    append(`[meta] bundle=${metadata.bundleName} module=${metadata.ohosTestModuleName} runner=${metadata.testRunner} timeoutMs=${metadata.testTimeoutMs}`);
  } catch (err) {
    const msg = (err as Error).message;
    return finalize({
      executed: false,
      failedAt: 'metadata',
      logExcerpt: `[meta] FAIL: ${msg}`,
      errors: [{ message: msg }],
      durationMs: Date.now() - t0,
    }, opts);
  }

  // 2) 找 hap
  const discovery = discoverOhosTestArtifacts(opts.projectRoot, opts.srcPath, opts.srcModuleName, opts.buildProduct);
  const unsignedPresent = Boolean(discovery.unsignedPath);
  const hap = discovery.signedPath;
  if (!hap || discovery.artifactValidation?.status !== 'valid') {
    const prodHint = opts.buildProduct?.trim() ? `product=${opts.buildProduct.trim()}` : '工程选定 product';
    const signSkipMsg = describeOhosTestSignSkipDiagnosis(discovery, opts.signDiagnosis);
    const msg =
      discovery.artifactValidation?.note ?? discovery.diagnostic ?? signSkipMsg ??
      `未在 ${opts.srcPath}/build/<product>/outputs/ohosTest/ 找到 *-signed.hap（已尝试 ${prodHint}），请核对本模块构建日志和产物路径：HAP=assembleHap，HAR/HSP=genOnDeviceTestHap`;
    return finalize({
      executed: false,
      failedAt: 'hap_not_found',
      unsignedPresent,
      artifactValidation: discovery.artifactValidation,
      metadata,
      logExcerpt: `${logChunks.join('\n')}\n[hap] FAIL: ${msg}`,
      errors: [{ message: msg }],
      durationMs: Date.now() - t0,
    }, opts);
  }
  const source = opts.sourceInstall;
  const currentHap = () => !source ||
    (require('./build-fingerprint') as typeof import('./build-fingerprint')).computeHapSha256Full(hap) === source.hapSha256;
  if (source && (process.env.HARNESS_HDC_TARGET !== source.device || !currentHap())) {
    const msg = '当前设备、bundle 或测试 HAP 与源码核验的装机授权不符。';
    return finalize({ executed: false, failedAt: 'install', logExcerpt: msg, errors: [{ message: msg }], durationMs: Date.now() - t0 }, opts);
  }
  append(`[hap] ${hap}`);

  // 3) 设备
  const dev = probeDevices();
  append(`[device] hdcPresent=${dev.hdcPresent} available=${dev.available} targets=${dev.targets.join(',')}`);
  if (!dev.hdcPresent) {
    const msg = '未找到 hdc 命令（HarmonyOS Device Connector）。请确保 DevEco SDK 的 toolchains 在 PATH 中。';
    return finalize({
      executed: false,
      toolMissing: true,
      unsignedPresent,
      metadata,
      logExcerpt: `${logChunks.join('\n')}\n[device] FAIL: ${msg}`,
      errors: [{ message: msg }],
      durationMs: Date.now() - t0,
    }, opts);
  }
  if (!dev.available || source && !dev.targets.includes(source.device)) {
    const msg = 'hdc 检测到 [Empty] —— 没有真机/模拟器在线。本规则不接受 SKIP，请先连接设备或启动模拟器。';
    return finalize({
      executed: false,
      failedAt: 'install',
      unsignedPresent,
      metadata,
      logExcerpt: `${logChunks.join('\n')}\n[device] FAIL: ${msg}\n[device.raw] ${dev.raw}`,
      errors: [{ message: msg }],
      durationMs: Date.now() - t0,
    }, opts);
  }

  // 4) install
  // P1（三轮 review）：UT 侧此前**完全没有操作前检查**，只有失败后补救。
  // 与其它三个边界拉齐：确认为外部阻断时一次 hdc install 都不发。
  if (opts.projectRoot) {
    // eslint-disable-next-line @typescript-eslint/no-require-imports
    const bridge = require('./device-recovery-bridge') as typeof import('./device-recovery-bridge');
    const preReady = bridge.ensureReadyBefore(opts.projectRoot);
    append(`[device-ready/ut-install] ${preReady.note}`);
    if (preReady.blocked) {
      const msg =
        `设备未就绪——已在 UT 装机前阻断（未执行 hdc install）。${preReady.note}\n` +
        '修复建议：按前述具体原因稍后重试或重新登记，也可人工解锁设备后重跑。';
      return finalize({
        executed: false,
        failedAt: 'install',
        unsignedPresent,
        metadata,
        install: {
          ok: false,
          exitCode: -1,
          durationMs: 0,
          output: msg,
          diagnosis: {
            kind: preReady.systemSetup ? 'ability_start_failed' : 'device_locked',
            ...(preReady.systemSetup ? { systemSetup: preReady.systemSetup } : {}),
            summary: `设备未就绪——已在 UT 装机前阻断。${preReady.note}`,
            suggestion: preReady.note,
          },
        },
        logExcerpt: `${logChunks.join('\n')}\n[device] BLOCKED: ${msg}`,
        errors: [{ message: msg }],
        durationMs: Date.now() - t0,
      }, opts);
    }
  }

  // R13：install 同样是设备操作边界——手机可能在装机前刚锁屏。与 aa test 同款语义：
  // 只在锁屏诊断命中时恢复一次，恢复失败就如实失败（不重试、不切目标）。
  if (!currentHap()) {
    const msg = '经授权的测试 HAP 在装机前已变更。';
    return finalize({ executed: false, failedAt: 'install', logExcerpt: msg, errors: [{ message: msg }], durationMs: Date.now() - t0 }, opts);
  }
  let install = source ? installHap(hap, source.device) : installHap(hap);
  if (!install.ok && install.diagnosis?.kind === 'device_locked') {
    const rec = recoverFromRuntimeLock(opts);
    append(`[device-recovery/install] ${rec.note}`);
    if (rec.recovered && currentHap()) install = source ? installHap(hap, source.device) : installHap(hap);
    else if (rec.systemSetup) install.diagnosis = { kind: 'ability_start_failed', systemSetup: rec.systemSetup, summary: rec.note, suggestion: rec.note };
  }
  append(install.output);
  if (!install.ok) {
    const diagnosis = install.diagnosis;
    return finalize({
      executed: true,
      failedAt: 'install',
      unsignedPresent,
      metadata,
      install,
      logExcerpt: logChunks.join('\n'),
      errors: [
        {
          message:
            diagnosis
              ? `失败阶段：install；${diagnosis.summary}\n修复建议：${diagnosis.suggestion}`
              : `hdc install 失败 (exit=${install.exitCode})`,
        },
      ],
      durationMs: Date.now() - t0,
    }, opts);
  }

  // 5) aa test
  // openspec device-readiness-and-completion t6：**运行期再次锁屏的一次有界恢复**。
  // 用户场景是"鸿蒙无法常亮 + 长时间无人值守"——invoke 前就绪门放行，跑到这里手机
  // 已自动锁屏。锁屏信号恰恰只在这一步才暴露（aa test 启动 Ability 失败）。
  // 授权边界与门完全一致：只用登记凭据、同 serial、失败即机器级锁死；未登记则零输入。
  const execute = source ? (args: string[], timeout?: number) => runHdc(args, timeout, source.device) : undefined;
  let aa = runAaTest(metadata, opts.testClasses, execute);
  if (!aa.ok && aa.diagnosis?.kind === 'device_locked') {
    const rec = recoverFromRuntimeLock(opts);
    append(`[device-recovery] ${rec.note}`);
    if (rec.systemSetup) aa.diagnosis = { kind: 'aa_test_no_result', systemSetup: rec.systemSetup, summary: rec.note, suggestion: rec.note };
    if (rec.recovered) aa = runAaTest(metadata, opts.testClasses, execute); // 同 serial 重试原操作**一次**
  }
  append(aa.output);
  if (!aa.ok) {
    const ec = aa.exitCode;
    const diagnosis = aa.diagnosis;
    const msg = diagnosis
      ? `失败阶段：${diagnosis.kind}；${diagnosis.summary}\n修复建议：${diagnosis.suggestion}`
      : aa.report
        ? `用例存在失败：total=${aa.report.total} passed=${aa.report.passed} failed=${aa.report.failed} skipped=${aa.report.skipped}`
        : `aa test 没有输出 OHOS_REPORT_RESULT（exit=${ec}）。常见原因：testRunner 路径错误 / module name 错误 / 测试 ability 未启动。`;
    return finalize({
      executed: true,
      failedAt: aa.report ? 'no_pass' : 'run',
      unsignedPresent,
      metadata,
      install,
      aaTest: aa,
      report: aa.report,
      logExcerpt: logChunks.join('\n'),
      errors: [{ message: msg }],
      durationMs: Date.now() - t0,
    }, opts);
  }

  return finalize({
    executed: true,
    unsignedPresent,
    metadata,
    install,
    aaTest: aa,
    report: aa.report,
    logExcerpt: logChunks.join('\n'),
    errors,
    durationMs: Date.now() - t0,
  }, opts);
}

function finalize(
  res: OnDeviceUtRunResult,
  opts: OnDeviceUtOptions,
): OnDeviceUtRunResult {
  // 落盘日志
  try {
    const dir = ensureHdcLogReportDir(opts.projectRoot, opts.feature, opts.phase, opts.frameworkRoot, opts.reportDir);
    // plan 5e1c7a93 D2：按模块命名——两个 ohosTest 模块时旧的固定 hdc-test.log 会被
    // 第二个模块覆盖，逐模块冻结件（frozen.hdc-test.<module>.log）的前提是先按模块落盘。
    const file = path.join(dir, `hdc-test.${opts.srcModuleName}.log`);
    fs.writeFileSync(file, res.logExcerpt, 'utf-8');
    res.logPath = path.relative(process.cwd(), file).replace(/\\/g, '/');
  } catch {
    // 日志落盘失败不阻断主流程；上层报告里依然能看到 logExcerpt 尾段。
  }
  // 截断 logExcerpt 到 8KB 给报告展示
  if (res.logExcerpt.length > 8000) {
    res.logExcerpt = res.logExcerpt.slice(-8000);
  }
  return res;
}
