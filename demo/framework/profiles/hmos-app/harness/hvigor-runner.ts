// ============================================================================
// hvigor-runner.ts
// ============================================================================
// 封装对 HarmonyOS 构建工具 hvigor 的调用，供：
//   - check-coding.ts  coding_hvigor_build（模块级编译，BLOCKER）
//   - check-ut.ts      ut_hvigor_build（ohosTest 模块编译，BLOCKER）
//   - check-ut.ts      ut_hvigor_test（hypium 装机运行 UT，BLOCKER）
//
// 设计要点：
//  - 使用 `child_process.spawnSync`；coding/ut 构建 stdout+stderr **直写日志 fd**，
//    避免 maxBuffer / 内存复制；超时由 spawnSync.timeout 杀死子进程。
//  - v2.3 起查找顺序：
//      ① framework.local.json > toolchain.devEcoStudio.hvigorBin（显式路径）
//      ② framework.local.json > toolchain.devEcoStudio.installPath → 推导
//        {installPath}/tools/hvigor/bin/hvigorw{.bat}
//      ③ 项目根 hvigorw.bat / hvigorw（向后兼容 Gradle-wrapper 风格工程）
//      ④ 系统 PATH（全局安装的 hvigor / hvigorw）
//      ⑤ 全部未命中 → toolMissing=true，由调用点翻译为 BLOCKER FAIL；
//    现代 DevEco Studio 已不再生成项目本地 wrapper，③④ 基本靠不上，
//    实际落地必走 ①② 路径，必须在 framework.config.json 中声明 DevEco 安装路径。
//  - 日志按 feature/phase 落盘到 reports 目录（便于后续追溯）；
//  - **默认启用**真实编译/运行；环境变量 HARNESS_SKIP_HVIGOR[_TEST]=1 为
//    "逃生阀"，在调用点被转译为 FAIL（不是 SKIP），详见 check-coding.ts /
//    check-ut.ts 里的规则实现。
// ============================================================================

import * as fs from 'fs';
import * as path from 'path';
import { spawnSync, SpawnSyncReturns } from 'child_process';
import {
  resolveHvigorBinFromConfig,
  loadDevEcoConfig,
  loadFrameworkConfig,
  deriveSdkHomeFromInstallPath,
  deriveJbrHomeFromInstallPath,
  HvigorOptionsConfig,
  HvigorCodingConfig,
  featurePhaseReportsDir,
} from '../../../harness/config';
import { diagnoseInstallBlocking, writeUtInstallDiagJson } from './device-install-diag';
import { isLibraryFormat, parseJson5, SDK_RESERVED_SCOPE } from './har-export-resolve';
// type-only：编译期擦除，不构成 hvigor-runner ↔ hdc-runner 运行期 import 环
// （运行期互调仍走函数内 require，见 runHvigorTest）。
import type {
  HdcFailureDiagnosis,
  OhosTestSignDiagnosis,
  OnDeviceUtOptions,
  OnDeviceUtRunResult,
} from './hdc-runner';
import { inferRepoLayout, harnessRootFromLayout } from '../../../harness/repo-layout';
import { stripTrustAnchorEnv } from '../../../harness/scripts/utils/process-integrity';
import { computeHapSha256Full } from './build-fingerprint';
import {
  resolveProductSelection,
  buildProductSelectionUnresolvedGuidance,
} from './product-selection';
import {
  classifyHvigorEnvError,
  collectHvigorEnvEvidence,
  computeHvigorInvocationFingerprint,
  recordHvigorBuildOutcome,
  scanLogFileForHvigorEnvErrorCodes,
  type HvigorInvocationDims,
} from './toolchain-probe';

export interface OnDeviceFailureEvidence {
  failedAt?: OnDeviceUtRunResult['failedAt'];
  unsignedPresent?: boolean;
  signSkipped?: boolean;
  signingConfigMissing?: boolean;
  artifactValidation?: StaleSignedSuspect;
  installDiagnosis?: Pick<HdcFailureDiagnosis, 'kind' | 'summary' | 'suggestion' | 'systemSetup'>;
  /**
   * t1（openspec device-readiness-and-completion）：aa test 阶段诊断的**结构化**透传。
   * 此前该诊断只进 `errors[].message` 的散文（`失败阶段：device_locked；…`），下游分类
   * 只能靠子串匹配判 device_locked——既脆弱又无法参与机器判定，导致锁屏最终兜底成
   * `code_regression`（须改码、可重试）。结构化后由 `kind` 直接驱动分类。
   */
  runDiagnosis?: Pick<HdcFailureDiagnosis, 'kind' | 'summary' | 'suggestion' | 'systemSetup'>;
}

export interface HvigorRunResult {
  /** 是否真正执行了 hvigor（false：工具链缺失 / 被 env 跳过） */
  executed: boolean;
  /** 工具是否不可用（wrapper / PATH 均未找到） */
  toolMissing?: boolean;
  /** 被用户环境变量显式跳过 */
  skippedByEnv?: boolean;
  /** 退出码（仅当 executed=true） */
  exitCode?: number;
  /** spawnSync 超时杀死（仅 executed=true） */
  timedOut?: boolean;
  /** 日志尾部是否命中成功哨兵（仅 requireSuccessMarker 时检查；UT 路径恒 true） */
  successMarkerFound?: boolean;
  /** 执行耗时 ms */
  durationMs: number;
  /** 报告用日志尾部摘要（约 8KB），非完整日志 */
  logExcerpt: string;
  /** 落盘的完整日志路径（相对 process.cwd()） */
  logPath?: string;
  /** hvigor-build.meta.json 等（相对 process.cwd()） */
  metaPath?: string;
  /** 日志绝对路径（供上层读取全量，不依赖 cwd） */
  logAbsPath?: string;
  /** 解析出的错误条目 */
  errors: HvigorError[];
  /** 运行时诊断提示；不参与 PASS/FAIL 判定，只帮助定位慢编译 / 增量缓存问题 */
  diagnostics?: string[];
  /** hypium test 解析结果（仅 runHvigorTest 填充） */
  testResult?: HypiumTestResult;
  /** 装机预检阻塞诊断（runHvigorTest 在 install_preflight 短路时填充） */
  installBlocking?: import('./device-install-diag').InstallBlockingDiagnosis;
  /** on-device 失败阶段与签名/安装证据；上层分类只消费结构化字段，不解析错误文本。 */
  onDeviceFailureEvidence?: OnDeviceFailureEvidence;
  /** 执行命令的完整 argv，便于复现 */
  command?: string;
  /** 调用驱动：node_hvigorw_js / hvigorw_wrapper / path / … */
  invocationDriver?: string;
  /** 日志命中 `Will skip sign`（plan d7e4b2a9 t3：签名被跳过，产物仅 unsigned） */
  signSkipped?: boolean;
  /** 日志命中 `No signingConfigs profile is configured`（signSkipped 的已知原因之一） */
  signingConfigMissing?: boolean;
  /** 本次实际调用的非秘密环境选择（不代表签名子进程的已观测执行）。 */
  environment?: ReturnType<typeof describeHvigorEnvironment>;
  /** 同调用 UT 出包复用所绑定的实际维度与当前包；不套用主应用记录。 */
  buildInvocation?: HvigorInvocationDims;
  builtHap?: { path: string; sha256: string } | null;
}

/**
 * 构建成功判据（plan a7c3f9e2 t1）：**只**由 executed / timedOut / exitCode /
 * successMarkerFound 决定；`errors[]` 不参与终态判定。
 *
 * 为什么去掉 `errors.length === 0`：宿主自定义插件（如 ConfigurationMng）会在构建中打
 * 两条**非致命** `> hvigor ERROR:` 后继续构建并 `BUILD SUCCESSFUL`——历史死规则
 * `> hvigor ERROR/` 在剥 ANSI 前从不命中，`2cb124bd` 给 parseBuildErrors 加 stripAnsi 后
 * 被激活，构建真成功也被判 FAIL（08-17 宿主实证：exitCode=0 / BUILD SUCCESSFUL /
 * successMarkerFound=true 的日志被判 errors=2 → FAIL）。
 *
 * 契约：coding（coding-host-rules `isCompilePass`）与 device-testing
 * （device-test-build `ok` / check-testing `compileOk`）两个生产出口必须共用本函数，
 * 不得各自内联判据——errors[] 继续解析、继续进归因与诊断，只是不再单独决定终态。
 * 不回退 stripAnsi，不新增"致命 ERROR 文本分类器"。
 */
export function isHvigorBuildSuccessful(res: {
  executed?: boolean;
  timedOut?: boolean;
  exitCode?: number;
  successMarkerFound?: boolean;
}): boolean {
  return Boolean(
    res.executed === true &&
      !res.timedOut &&
      res.exitCode === 0 &&
      res.successMarkerFound !== false,
  );
}

export interface HvigorError {
  file?: string;
  line?: number;
  code?: string;
  message: string;
}

export interface HypiumTestResult {
  total: number;
  passed: number;
  failed: number;
  skipped: number;
  native_summary?: { total: number; failure: number; error: number; passed: number; skipped?: number };
  failures: Array<{ suite: string; test: string; message: string; status_code?: number; stream?: string }>;
  passed_tests?: Array<{ suite: string; test: string }>;
}

export interface ProjectDependencyIssue {
  found: boolean;
  dependencies: string[];
  indicators: string[];
  harnessNodeModulesReady: boolean;
  ohModulesExists: boolean;
  ohPackageFiles: string[];
  missingDeclarations: string[];
  installHints: string[];
}

const MAX_LOG_CHARS = 200_000;

/** coding 阶段未配置 toolchain.hvigor.timeoutMs 时的默认超时 */
export const DEFAULT_HVIGOR_TIMEOUT_CODING_MS = 45 * 60 * 1000;

/** ut 相关 hvigor 未配置 timeout 时的默认超时 */
export const DEFAULT_HVIGOR_TIMEOUT_UT_MS = 15 * 60 * 1000;

const MAX_LOG_ANALYSIS_BYTES = 32 * 1024 * 1024;
const TAIL_SUCCESS_SCAN_BYTES = 256 * 1024;
const REPORT_EXCERPT_TAIL_CHARS = 8000;

const DEFAULT_SUCCESS_REGEX_SOURCES = ['BUILD SUCCESSFUL', 'Compilation successful!'];

export function resolveHvigorTimeout(projectRoot: string, kind: 'coding' | 'ut'): number {
  try {
    const t = loadFrameworkConfig(projectRoot).toolchain?.hvigor?.timeoutMs;
    if (typeof t === 'number' && Number.isFinite(t) && t > 0) {
      return Math.floor(t);
    }
  } catch {
    /* ignore */
  }
  return kind === 'coding' ? DEFAULT_HVIGOR_TIMEOUT_CODING_MS : DEFAULT_HVIGOR_TIMEOUT_UT_MS;
}

function compileSuccessMarkerRegexes(sources: string[] | undefined): RegExp[] {
  const src = sources?.length ? sources : DEFAULT_SUCCESS_REGEX_SOURCES;
  return src.map((p) => {
    const t = p.trim();
    if (t.startsWith('/') && t.length > 2) {
      const last = t.lastIndexOf('/');
      if (last > 0) {
        try {
          return new RegExp(t.slice(1, last), t.slice(last + 1));
        } catch {
          /* fall through */
        }
      }
    }
    try {
      return new RegExp(t.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'), 'i');
    } catch {
      return /$^/;
    }
  });
}

function scanSuccessMarkers(text: string, regexes: RegExp[]): boolean {
  return regexes.some((re) => re.test(text));
}

function readLogTextForAnalysis(logAbs: string): string {
  try {
    const st = fs.statSync(logAbs);
    if (st.size <= MAX_LOG_ANALYSIS_BYTES) {
      return fs.readFileSync(logAbs, 'utf-8');
    }
    const fd = fs.openSync(logAbs, 'r');
    const take = MAX_LOG_ANALYSIS_BYTES;
    const buf = Buffer.alloc(take);
    const start = st.size - take;
    fs.readSync(fd, buf, 0, take, start);
    fs.closeSync(fd);
    return `[…日志前 ${st.size - take} 字节已省略，以下仅为尾部 ${take} 字节用于错误解析…]\n${buf.toString('utf-8')}`;
  } catch {
    return '';
  }
}

function readFileTailUtf8(file: string, maxBytes: number): string {
  try {
    const st = fs.statSync(file);
    const take = Math.min(maxBytes, st.size);
    if (take <= 0) return '';
    const fd = fs.openSync(file, 'r');
    const buf = Buffer.alloc(take);
    fs.readSync(fd, buf, 0, take, st.size - take);
    fs.closeSync(fd);
    return buf.toString('utf-8');
  } catch {
    return '';
  }
}

function metaBasenameFromLog(logBasename: string): string {
  if (logBasename.endsWith('.log')) {
    return logBasename.replace(/\.log$/i, '.meta.json');
  }
  return `${logBasename}.meta.json`;
}

function quoteCmdArgWin(s: string): string {
  if (!/[ \t"&]/.test(s)) return s;
  return `"${s.replace(/"/g, '\\"')}"`;
}

/**
 * 解析 DevEco 安装根：环境变量优先，其次 framework.config.json。
 */
export function resolveDevEcoInstallRoot(projectRoot: string): string | null {
  const tryRoot = (raw: string | undefined): string | null => {
    if (!raw || typeof raw !== 'string') return null;
    const trimmed = raw.trim().replace(/[/\\]+$/, '');
    if (!trimmed) return null;
    const nodeName = process.platform === 'win32' ? 'node.exe' : 'node';
    const nodeExe = path.join(trimmed, 'tools', 'node', nodeName);
    return fs.existsSync(nodeExe) ? trimmed : null;
  };

  const fromEnv =
    tryRoot(process.env.DEVECO_STUDIO_HOME) ??
    tryRoot(process.env.HUAWEI_DEVECO_STUDIO_HOME);
  if (fromEnv) return fromEnv;

  try {
    const p = loadDevEcoConfig(projectRoot)?.installPath;
    return tryRoot(p);
  } catch {
    return null;
  }
}

function resolveNodeHvigorwJs(projectRoot: string): { root: string; nodeExe: string; hvigorwJs: string } | null {
  const root = resolveDevEcoInstallRoot(projectRoot);
  if (!root) return null;
  const nodeName = process.platform === 'win32' ? 'node.exe' : 'node';
  const nodeExe = path.join(root, 'tools', 'node', nodeName);
  const hvigorwJs = path.join(root, 'tools', 'hvigor', 'bin', 'hvigorw.js');
  if (!fs.existsSync(nodeExe) || !fs.existsSync(hvigorwJs)) return null;
  return { root, nodeExe, hvigorwJs };
}

interface ResolvedHvigorOptions {
  daemon: boolean;
  parallel: boolean;
  incremental: boolean;
  analyze: 'off' | 'normal' | 'advanced';
}

const DEFAULT_HVIGOR_OPTIONS: ResolvedHvigorOptions = {
  daemon: true,
  parallel: true,
  incremental: true,
  analyze: 'normal',
};

// 真实"依赖解析失败"信号。**刻意不含** /oh_modules/ 或 /ohpm/——那两个是路径/工具名，
// 几乎每条 Harmony 构建日志都提到，会让"依赖问题"判定近乎恒真、把真实代码错也盖成依赖未声明
// （根因 B）。只保留会明确表达"某 specifier 解析不到"的信号。
const PROJECT_DEPENDENCY_PATTERNS = [
  /Failed to resolve OhmUrl/i,
  /Cannot find module/i,
  /Could not resolve/i,
  /Cannot resolve/i,
  /Unable to resolve/i,
  /Module not found/i,
];

/** 版本目录碎片（如 @1.0.0-301/oh_modules）——非包名，来自 .ohpm 缓存路径，物理上不可声明。 */
function isVersionFragmentDep(scope: string, name: string): boolean {
  return /^@\d/.test(scope) || name === 'oh_modules';
}

/**
 * "依赖解析失败"信号的**单一判据**（根因 B 收敛点）。
 * coding / ut 两条归因链都用它作为"是否走依赖分支"的前置门，避免各自内联正则漂移。
 * 与 `analyzeProjectDependencyIssue().found` 同源（后者即 `PROJECT_DEPENDENCY_PATTERNS.some` 命中）。
 */
export function hasDependencyResolutionFailure(log: string): boolean {
  return PROJECT_DEPENDENCY_PATTERNS.some(re => re.test(log));
}

/**
 * hvigor **配置阶段**错误（plan f9c2e6b4 t2）。
 *
 * 立项事故 run 20260803T103413Z-3f72a8：hvigor 在 23 毫秒内失败，输出
 *   `00303149 Configuration Error` / `Error Message: Path not found. At file: <模块路径>`
 *   `* Try: Please check field: modules in file: build-profile.json5`
 * 这是**工程配置**问题，既不是编译错误、也不是 ohpm 依赖解析失败——上述六条
 * `PROJECT_DEPENDENCY_PATTERNS` 一条都不匹配，于是落到兜底 `project_build`，
 * 把 agent 指向一个根本不存在的 file:line。
 *
 * 判据取**结构化字段**（八位错误码 + `At file:` 段），不扫散文关键词。
 * **必须先剥 ANSI**：hvigor 落盘日志保留转义（实证 `> hvigor ^[[91mERROR: ^[[31m00303149 …`），
 * 不剥则 `> hvigor ERROR` 之类的既有规则同样匹配不到。
 */
export interface HvigorConfigError {
  /** 八位 hvigor 错误码；本检测器只产出 `00303149` */
  code: string;
  /** `At file:` 解析出的路径原文（可能是相对或绝对）——**恒非空**，缺失时整体返回 null */
  atPath: string;
}

const ANSI_ESCAPE_RE = /\[[0-9;]*m/g;

export function stripAnsi(text: string): string {
  return text.replace(ANSI_ESCAPE_RE, '');
}

/**
 * 本分流**只认** `00303149`（"引用路径找不到"）这一个错误码。
 * codex 复核订正：原实现匹配任意八位码、且允许 `At file:` 缺失，会把其他配置错误
 * （本应由既有 toolchain/config 分类处置）吞成"环境不一致"并错误停放。范围超出 plan。
 * 不满足两个条件之一 → 返回 null，**完全走既有分类**。
 */
export const HVIGOR_PATH_NOT_FOUND_CODE = '00303149';

export function detectHvigorConfigError(log: string): HvigorConfigError | null {
  const clean = stripAnsi(log);
  const code = /\b(\d{8})\s+Configuration Error\b/.exec(clean);
  if (!code || code[1] !== HVIGOR_PATH_NOT_FOUND_CODE) return null;
  const at = /^\s*(?:Error Message:\s*)?.*?At file:\s*(\S.*?)\s*$/m.exec(clean);
  if (!at) return null;
  const atPath = at[1].trim();
  return atPath ? { code: code[1], atPath } : null;
}

export function analyzeProjectDependencyIssue(
  projectRoot: string,
  input: Pick<HvigorRunResult, 'logExcerpt' | 'errors' | 'logAbsPath'> | string,
  frameworkRoot?: string,
): ProjectDependencyIssue {
  let log: string;
  if (typeof input === 'string') {
    log = input;
  } else {
    const fromDisk =
      input.logAbsPath && fs.existsSync(input.logAbsPath)
        ? readLogTextForAnalysis(input.logAbsPath)
        : '';
    log = [
      fromDisk,
      input.logExcerpt,
      ...input.errors.map((e) => `${e.file ?? ''} ${e.message}`),
    ]
      .filter((s) => s && String(s).trim().length > 0)
      .join('\n');
  }
  const indicators = PROJECT_DEPENDENCY_PATTERNS
    .filter(re => re.test(log))
    .map(re => re.source.replace(/\\/g, ''));
  const dependencies = extractDependencyNames(log);
  const ohPackageFiles = collectOhPackageFiles(projectRoot);
  const declared = new Set<string>();
  for (const file of ohPackageFiles) {
    const content = safeReadText(file);
    for (const dep of dependencies) {
      if (content.includes(dep)) declared.add(dep);
    }
  }
  const missingDeclarations = dependencies.filter(dep => !declared.has(dep));
  const harnessRoot = frameworkRoot
    ? path.join(path.resolve(frameworkRoot), 'harness')
    : harnessRootFromLayout(inferRepoLayout(projectRoot));
  const harnessNodeModulesReady = fs.existsSync(
    path.join(harnessRoot, 'node_modules', 'ts-node', 'package.json'),
  );
  const ohModulesExists = fs.existsSync(path.join(projectRoot, 'oh_modules'));
  const installHints: string[] = [];
  if (!harnessNodeModulesReady) {
    installHints.push('framework/harness/node_modules 缺失：可在 framework/harness 执行 npm install 后重跑。');
  }
  if (!ohModulesExists || dependencies.length > 0) {
    installHints.push('Harmony 工程依赖可能未安装或未解析：可在工程根执行 ohpm install 后重跑。');
  }
  if (missingDeclarations.length > 0) {
    installHints.push(`以下依赖未在已扫描 oh-package.json5 中声明：${missingDeclarations.join(', ')}；请先确认依赖声明或内网 registry。`);
  }

  return {
    // 只有命中真实解析失败信号才算"依赖问题"（根因 A.4）。
    // "仅提取到包名"不足以判定——那可能只是失败行里顺带出现的路径；已由 A.1 收窄，此处再兜一道。
    found: indicators.length > 0,
    dependencies,
    indicators,
    harnessNodeModulesReady,
    ohModulesExists,
    ohPackageFiles: ohPackageFiles.map(f => path.relative(projectRoot, f).replace(/\\/g, '/')),
    missingDeclarations,
    installHints,
  };
}

/**
 * 合并 UT 失败归因用的 hvigor 文本：优先读落盘全量日志，再拼 excerpt / command / errors。
 * （与 `analyzeProjectDependencyIssue` 同源思路，避免仅凭 8KB 尾部误判。）
 */
export function mergeHvigorLogForUtClassification(
  res: Pick<HvigorRunResult, 'logExcerpt' | 'errors' | 'logAbsPath' | 'command'>,
): string {
  const fromDisk =
    res.logAbsPath && fs.existsSync(res.logAbsPath)
      ? readLogTextForAnalysis(res.logAbsPath)
      : '';
  return [
    fromDisk,
    res.logExcerpt,
    res.command ?? '',
    ...((res.errors ?? []).map(e => `${e.file ?? ''} ${e.message}`)),
  ]
    .filter(s => s && String(s).trim().length > 0)
    .join('\n');
}

/** 日志文件名里的模块名消毒（模块名理论上是标识符，防御性处理路径分隔等字符） */
export function sanitizeLogModuleName(moduleName: string): string {
  return moduleName.replace(/[^\w.-]/g, '_') || 'module';
}

/**
 * 识别 hvigor「task 不存在」失败（plan 423e5d0f P0）：
 *   `ERROR: Task 'genOnDeviceTestHap' was not found in project ...`
 * 先核对模块类型对应的任务，再核对真实配置/插件；根 targets 只列 default 不证明 UT 未注册。
 */
export function detectHvigorTaskNotFound(log: string): { task: string } | null {
  const cleaned = stripAnsi(log);
  const m = /Task\s+(?:\[\s*)?['"]?([\w:@.-]+)['"]?(?:\s*\])?\s+(?:was\s+)?not\s+found/i.exec(cleaned);
  if (m) return { task: m[1] };
  return null;
}

/** Build and execution use the same module declaration; contracts only cross-check it. */
export function resolveUtBuildTask(projectRoot: string, moduleName: string, contractFormat?: string): string {
  const module = listBuildProfileModules(projectRoot).find(entry => entry.name === moduleName);
  if (!module) throw new Error(`UT 构建配置：工程未登记模块 ${moduleName}`);
  const file = path.join(projectRoot, module.srcPath, 'src/main/module.json5');
  let type: unknown;
  try { type = (parseJson5(fs.readFileSync(file, 'utf-8')) as { module?: { type?: unknown } }).module?.type; }
  catch (error) { throw new Error(`UT 构建配置：无法读取 ${file}：${(error as Error).message}`); }
  const format = type === 'entry' || type === 'feature' ? 'HAP' : type === 'har' ? 'HAR' : type === 'shared' ? 'HSP' : null;
  if (!format) throw new Error(`UT 构建配置：${moduleName} 的 module.type 无效：${String(type)}`);
  const declaredFormat = contractFormat?.trim().toUpperCase();
  if (declaredFormat && (declaredFormat === 'ATOMICSERVICE' ? 'HAP' : declaredFormat) !== format) {
    throw new Error(`UT 构建配置：${moduleName} 的 module.type=${String(type)} 与 contracts.format=${contractFormat} 不一致`);
  }
  return isLibraryFormat(format) ? 'genOnDeviceTestHap' : 'assembleHap';
}

/**
 * 探测工程根 build-profile.json5 中某模块是否注册了 ohosTest target。
 * 返回三态：true / false / undefined（文件缺失、解析失败、模块未找到——不可判定）。
 * 仅用于失败归因的证据增强，**不**作为跳过编译的硬前置（探测失败不拦真实编译）。
 */
export function moduleDeclaresOhosTestTarget(
  projectRoot: string,
  moduleName: string,
): boolean | undefined {
  try {
    const buildProfile = path.join(projectRoot, 'build-profile.json5');
    if (!fs.existsSync(buildProfile)) return undefined;
    const obj = parseProductJson5(fs.readFileSync(buildProfile, 'utf-8')) as {
      modules?: Array<{ name?: string; targets?: Array<{ name?: string }> }>;
    };
    const mod = (obj?.modules ?? []).find(x => x?.name === moduleName);
    if (!mod) return undefined;
    const targets = mod.targets;
    if (!Array.isArray(targets)) return false;
    return targets.some(t => typeof t?.name === 'string' && /ohosTest/i.test(t.name));
  } catch {
    return undefined;
  }
}

/**
 * 粗粒度识别「hvigor 命令形态未对齐 ohosTest / DevEco」导致的伪编译失败。
 * 命中时应优先修 harness/参数，而不是引导 `ohpm install`。
 */
export function looksLikeUtHvigorCommandMismatch(log: string): boolean {
  const utContext =
    /genOnDeviceTestHap/i.test(log) ||
    /@ohosTest/i.test(log) ||
    /ohosTest/i.test(log);
  if (!utContext) return false;

  if (/isOhosTest:\s*false/i.test(log) || /isOhosTest\s*=\s*false/i.test(log)) return true;
  if (/-p\s+isOhosTest=false/i.test(log) || /-p\s*isOhosTest=false/i.test(log)) return true;

  const firstCmdLine = log.split(/\r?\n/).find(l => l.trim().startsWith('$')) ?? '';
  if (/genOnDeviceTestHap/i.test(firstCmdLine) && !/--mode\s+module/i.test(firstCmdLine)) return true;

  const mProd = firstCmdLine.match(/-p\s+product=([^\s]+)/);
  const productArg = mProd?.[1];
  if (productArg && productArg !== 'default' && /entryTarget:\s*default/i.test(log)) return true;

  return false;
}

function extractDependencyNames(log: string): string[] {
  const deps = new Set<string>();
  const scopedRe = /@[a-zA-Z0-9._-]+\/[a-zA-Z0-9._-]+(?:\/[a-zA-Z0-9._\-\/]+)?/g;
  for (const line of log.split(/\r?\n/)) {
    // 根因 A.1：只从"真实解析失败行"抽 import specifier。
    // 构建进度 / 路径列举 / .ohpm 缓存路径（含 @<版本>/oh_modules 碎片）都不在失败行里 →
    // 不再被通配误抓。行过滤复用 PROJECT_DEPENDENCY_PATTERNS，天然与 indicators 一致、不漂移。
    if (!PROJECT_DEPENDENCY_PATTERNS.some(re => re.test(line))) continue;
    for (const match of line.matchAll(scopedRe)) {
      const raw = match[0].replace(/\\/g, '/');
      const parts = raw.split('/');
      if (parts.length < 2) continue;
      const scope = parts[0];
      const name = parts[1];
      if (isVersionFragmentDep(scope, name)) continue; // A.2：版本目录碎片
      if (SDK_RESERVED_SCOPE.test(scope)) continue; // A.3：点分 SDK 命名空间（不碰连字符 vendor）
      deps.add(`${scope}/${name}`);
    }
  }
  return Array.from(deps).sort();
}

function collectOhPackageFiles(projectRoot: string): string[] {
  const out: string[] = [];
  const skip = new Set(['.git', 'node_modules', 'oh_modules', 'build', 'dist', '.preview']);
  const walk = (dir: string, depth: number) => {
    if (depth > 5) return;
    let entries: fs.Dirent[];
    try {
      entries = fs.readdirSync(dir, { withFileTypes: true });
    } catch {
      return;
    }
    for (const entry of entries) {
      if (skip.has(entry.name)) continue;
      const abs = path.join(dir, entry.name);
      if (entry.isFile() && entry.name === 'oh-package.json5') {
        out.push(abs);
      } else if (entry.isDirectory()) {
        walk(abs, depth + 1);
      }
    }
  };
  walk(projectRoot, 0);
  return out.sort();
}

function safeReadText(file: string): string {
  try {
    return fs.readFileSync(file, 'utf-8');
  } catch {
    return '';
  }
}

/**
 * 按 v2.3 查找顺序解析 hvigor 可执行命令：
 *   ① framework.local.json > toolchain.devEcoStudio.hvigorBin（显式）
 *   ② framework.local.json > toolchain.devEcoStudio.installPath → 推导
 *   ③ 项目根 hvigorw.bat / hvigorw（老工程兼容）
 *   ④ 系统 PATH
 * 返回 `source` 便于诊断信息里告诉用户命中的是哪条路径。
 */
function resolveHvigorCommand(
  projectRoot: string,
): { cmd: string; useShell: boolean; source: 'config_hvigorBin' | 'config_installPath' | 'project_wrapper' | 'path' } | null {
  const isWin = process.platform === 'win32';

  // ① / ②：从 framework.config.json 解析
  const configBin = safeResolveFromConfig(projectRoot);
  if (configBin) {
    if (fs.existsSync(configBin.path)) {
      return { cmd: configBin.path, useShell: isWin, source: configBin.source };
    }
    // 声明了但路径不存在——不静默回退，返回 null 让调用方把错误消息指回 config
    // （若路径存在才继续；否则停在这里，保持"配置优先、且不骗人"）
    // 注：为了不破坏老工程（仅设置了 installPath 但路径错了）的回退能力，这里
    // 仍然允许继续往下走 ③④，但 toolMissing 的消息会提示配置问题。
  }

  // ③：项目根 wrapper
  const wrapperNames = isWin ? ['hvigorw.bat', 'hvigorw'] : ['hvigorw', 'hvigorw.bat'];
  for (const name of wrapperNames) {
    const abs = path.join(projectRoot, name);
    if (fs.existsSync(abs)) {
      return { cmd: abs, useShell: isWin, source: 'project_wrapper' };
    }
  }

  // ④ PATH 兜底：允许全局 hvigor CLI（DevEco / ohpm 安装）
  const globalCandidates = isWin
    ? ['hvigorw.bat', 'hvigor.bat', 'hvigorw', 'hvigor']
    : ['hvigorw', 'hvigor'];
  for (const name of globalCandidates) {
    const probe = spawnSync(isWin ? 'where' : 'which', [name], {
      windowsHide: true,
      encoding: 'utf-8',
      shell: false,
    });
    if (probe.status === 0 && probe.stdout && probe.stdout.trim()) {
      return { cmd: name, useShell: isWin, source: 'path' };
    }
  }

  return null;
}

/**
 * 构造传给 hvigor 子进程的 env：
 *   - 继承当前进程 env；
 *   - 若用户未显式设置 DEVECO_SDK_HOME，尝试从 installPath 派生补上。
 *
 * HarmonyOS hvigor 命令行跑时，若没有 DEVECO_SDK_HOME 会直接报
 * `Invalid value of 'DEVECO_SDK_HOME' in the system environment path`。
 * IDE 内部跑时 DevEco 会注入，但 harness 命令行跑不会。
 */
export function buildChildEnv(projectRoot: string): NodeJS.ProcessEnv {
  // codex 八轮 P0：hvigor/ohpm 子进程会执行**宿主可产出的代码**（hvigorfile.ts/构建插件/
  // 脚本钩子）——信任锚材料（MAISON_HMAC_*/MAISON_TRUST_REGISTRY/checkpoint 路径）绝不
  // 得进入该链，否则 agent 经宿主构建脚本间接读密钥即可伪造 head/checkpoint/receipt。
  const env: NodeJS.ProcessEnv = stripTrustAnchorEnv(process.env).env;
  let installPath: string | undefined;
  try {
    installPath = resolveDevEcoInstallRoot(projectRoot) ?? loadDevEcoConfig(projectRoot)?.installPath;
  } catch {
    return env;
  }

  if (!env.DEVECO_SDK_HOME) {
    const sdkHome = deriveSdkHomeFromInstallPath(installPath);
    if (sdkHome && fs.existsSync(sdkHome)) env.DEVECO_SDK_HOME = sdkHome;
  }

  // DevEco 自带 JBR；签名阶段 hap-sign-tool.jar 依赖 `java` 可执行。
  // 若用户 PATH 中没有 java，这里从 installPath 推导 JBR 并注入：
  //   - 未设 JAVA_HOME 则填上；
  //   - 把 <jbrHome>/bin 前插到 PATH，保证 `spawn java` 能命中。
  // 已有 JAVA_HOME / PATH 的用户不会被覆盖，最大兼容。
  const jbrHome = deriveJbrHomeFromInstallPath(installPath);
  if (jbrHome) {
    const javaExe = process.platform === 'win32'
      ? path.join(jbrHome, 'bin', 'java.exe')
      : path.join(jbrHome, 'bin', 'java');
    if (fs.existsSync(javaExe)) {
      const existingHome = env.JAVA_HOME;
      const existingJava =
        existingHome && typeof existingHome === 'string'
          ? path.join(
              existingHome,
              'bin',
              process.platform === 'win32' ? 'java.exe' : 'java',
            )
          : '';
      if (!existingHome || !fs.existsSync(existingJava)) {
        env.JAVA_HOME = jbrHome;
      }
      const jbrBin = path.join(jbrHome, 'bin');
      const pathKey = process.platform === 'win32' ? 'Path' : 'PATH';
      const cur = env[pathKey] ?? env.PATH ?? '';
      const sep = process.platform === 'win32' ? ';' : ':';
      // 始终前插 DevEco JBR，避免用户 Path 无 java 导致 PackageHap/SignHap spawn ENOENT
      const rest = cur
        .split(sep)
        .map(p => p.trim())
        .filter(p => p && path.resolve(p) !== path.resolve(jbrBin));
      const merged = [jbrBin, ...rest].join(sep);
      env[pathKey] = merged;
      if (pathKey === 'Path') env.PATH = merged;
      else env.Path = merged;
    }
  }

  return env;
}

/** 只解析本次子进程 PATH，不猜测签名脚本最终执行的 Java 或版本兼容性。 */
export function describeHvigorEnvironment(env: NodeJS.ProcessEnv, cwd: string) {
  const pathValue = env[process.platform === 'win32' ? 'Path' : 'PATH'] ?? env.PATH ?? '';
  const javaName = process.platform === 'win32' ? 'java.exe' : 'java';
  let pathJava: string | null = null;
  for (const entry of pathValue.split(path.delimiter)) {
    if (!entry.trim()) continue;
    const candidate = path.resolve(cwd, entry.trim().replace(/^"|"$/g, ''), javaName);
    try {
      if (fs.statSync(candidate).isFile()) {
        fs.accessSync(candidate, process.platform === 'win32' ? fs.constants.F_OK : fs.constants.X_OK);
        pathJava = candidate; break;
      }
    } catch { /* 下一个 PATH 条目 */ }
  }
  return {
    DEVECO_SDK_HOME: env.DEVECO_SDK_HOME ?? null,
    JAVA_HOME: env.JAVA_HOME ?? null,
    pathJava,
    pathJavaSource: pathJava ? 'child_process_PATH' : 'unknown',
  };
}

export interface HvigorVersionProbeResult {
  ok: boolean;
  hvigorBin?: string;
  version?: string;
  error?: string;
  command?: string;
  cwd: string;
  args: string[];
  invocationDriver?: string;
  environment?: ReturnType<typeof describeHvigorEnvironment>;
  exitCode?: number | null;
  timedOut?: boolean;
}

export function runHvigorVersionProbe(projectRoot: string): HvigorVersionProbeResult {
  const base = { cwd: projectRoot, args: ['--version'] };
  let facts: Omit<HvigorVersionProbeResult, 'ok'> = base;
  try {
    const env = buildChildEnv(projectRoot);
    const environment = describeHvigorEnvironment(env, projectRoot);
    const resolved = resolveCodingHvigorSpawnPlan(projectRoot, base.args);
    if ('toolMissing' in resolved) return { ...base, environment, ok: false, error: buildToolMissingMessage(projectRoot) };
    const plan = resolved.spawnPlan;
    facts = { ...base, environment, command: plan.commandDisplay, hvigorBin: plan.hvigorBin,
      invocationDriver: plan.invocationDriver };
    const result = spawnSync(plan.spawnFile, plan.useShell ? [] : plan.spawnArgs, {
      cwd: projectRoot, env, shell: plan.useShell, encoding: 'utf-8', timeout: 60_000, windowsHide: true,
    });
    const version = `${result.stdout ?? ''}\n${result.stderr ?? ''}`.match(/(\d+\.\d+\.\d+)/)?.[1];
    return { ...facts, ok: !result.error && result.status === 0, version,
      exitCode: result.status, timedOut: (result.error as NodeJS.ErrnoException)?.code === 'ETIMEDOUT',
      error: result.error?.message ?? (result.status === 0 ? undefined : `hvigor --version exit=${result.status}`) };
  } catch (error) {
    return { ...facts, ok: false, error: (error as Error).message };
  }
}

/**
 * 构造 toolMissing 诊断消息：区分"从未配置"与"配置了但路径不对"两种情况，
 * 明确指向 framework.config.json 的字段，帮助用户一次性修对。
 */
function buildToolMissingMessage(projectRoot: string): string {
  const header = '未找到 hvigor 可执行文件。';
  const cfgPath = 'framework.local.json > toolchain.devEcoStudio';
  let configStatus: string;
  try {
    // eslint-disable-next-line @typescript-eslint/no-require-imports
    const { loadDevEcoConfig } = require('../../../harness/config') as typeof import('../../../harness/config');
    const cfg = loadDevEcoConfig(projectRoot);
    if (!cfg) {
      configStatus =
        `[未配置] 请在 ${cfgPath} 声明 installPath（DevEco Studio 安装路径），示例：\n` +
        '  "toolchain": { "devEcoStudio": { "installPath": "D:/Program Files/Huawei/DevEco Studio" } }';
    } else if (cfg.hvigorBin) {
      configStatus =
        `[已配置但文件不存在] ${cfgPath}.hvigorBin = "${cfg.hvigorBin}"\n` +
        '  请确认该路径指向真实存在的 hvigorw 可执行文件。';
    } else if (cfg.installPath) {
      configStatus =
        `[已配置但推导路径不存在] ${cfgPath}.installPath = "${cfg.installPath}"\n` +
        `  期望存在：${cfg.installPath}/tools/hvigor/bin/hvigorw${process.platform === 'win32' ? '.bat' : ''}\n` +
        '  请确认 DevEco Studio 已正确安装，或改用 hvigorBin 字段显式指定 wrapper 路径。';
    } else {
      configStatus = `[配置异常] ${cfgPath} 既未设置 installPath 也未设置 hvigorBin。`;
    }
  } catch (err) {
    configStatus = `[读取配置失败] ${(err as Error).message}`;
  }
  const detector =
    '自动探测：npx ts-node framework/harness/scripts/detect-deveco.ts';
  return `${header}\n${configStatus}\n${detector}`;
}

/**
 * 从 framework.config.json 解析 hvigor 可执行路径。出错时返回 null，
 * 不抛异常——加载 config 的错误不应阻断 hvigor-runner 的回退链。
 */
function safeResolveFromConfig(
  projectRoot: string,
): { path: string; source: 'config_hvigorBin' | 'config_installPath' } | null {
  try {
    const bin = resolveHvigorBinFromConfig(projectRoot);
    if (!bin) return null;
    // 区分来源：若 config 里直接写了 hvigorBin 则是 config_hvigorBin，否则是 installPath 推导
    // 重新读一次配置看是走了哪条
    // eslint-disable-next-line @typescript-eslint/no-require-imports
    const { loadDevEcoConfig } = require('../../../harness/config') as typeof import('../../../harness/config');
    const cfg = loadDevEcoConfig(projectRoot);
    const source: 'config_hvigorBin' | 'config_installPath' = cfg?.hvigorBin
      ? 'config_hvigorBin'
      : 'config_installPath';
    return { path: bin, source };
  } catch {
    return null;
  }
}

function ensureHvigorLogReportDir(
  projectRoot: string,
  feature: string | undefined,
  phase: string,
  frameworkRoot?: string,
  reportDir?: string,
): string {
  if (!reportDir && !feature) throw new Error('reportDir or Feature is required');
  const dir = reportDir ?? featurePhaseReportsDir(projectRoot, feature!, phase, frameworkRoot);
  if (!fs.existsSync(dir)) fs.mkdirSync(dir, { recursive: true });
  return dir;
}

function truncateLog(text: string): string {
  if (text.length <= MAX_LOG_CHARS) return text;
  const head = text.slice(0, MAX_LOG_CHARS / 2);
  const tail = text.slice(text.length - MAX_LOG_CHARS / 2);
  return `${head}\n\n... [日志过长，已截断中段] ...\n\n${tail}`;
}

function resolveHvigorOptions(projectRoot: string): ResolvedHvigorOptions {
  let fromConfig: HvigorOptionsConfig | undefined;
  try {
    fromConfig = loadFrameworkConfig(projectRoot).toolchain?.hvigor;
  } catch {
    fromConfig = undefined;
  }

  const goalOrchestrated =
    process.env.MAISON_GOAL_RUNNER === '1' || process.env.MAISON_GOAL_HEADLESS === '1';

  return {
    daemon: goalOrchestrated
      ? false
      : (fromConfig?.daemon ?? DEFAULT_HVIGOR_OPTIONS.daemon),
    parallel: fromConfig?.parallel ?? DEFAULT_HVIGOR_OPTIONS.parallel,
    incremental: fromConfig?.incremental ?? DEFAULT_HVIGOR_OPTIONS.incremental,
    analyze: fromConfig?.analyze ?? DEFAULT_HVIGOR_OPTIONS.analyze,
  };
}

function buildHvigorTuningArgs(
  projectRoot: string,
  override?: Partial<ResolvedHvigorOptions>,
): string[] {
  const opts = { ...resolveHvigorOptions(projectRoot), ...override };
  const args: string[] = [opts.daemon ? '--daemon' : '--no-daemon'];

  if (opts.parallel) args.push('--parallel');
  if (opts.incremental) args.push('--incremental');
  else if (override?.incremental === false) args.push('--no-incremental');
  if (opts.analyze !== 'off') args.push(`--analyze=${opts.analyze}`);

  return args;
}

/**
 * UT（ohosTest / genOnDeviceTestHap）专用调优参数：parallel / incremental / daemon 仍读全局
 * `toolchain.hvigor`；`analyze` 在**非 off** 时固定为 `normal`，以对齐 DevEco Run ohosTest。
 */
export function buildUtHvigorTuningArgs(projectRoot: string): string[] {
  const opts = resolveHvigorOptions(projectRoot);
  const analyzeLevel = opts.analyze === 'off' ? 'off' : 'normal';
  const args: string[] = [opts.daemon ? '--daemon' : '--no-daemon'];

  if (opts.parallel) args.push('--parallel');
  if (opts.incremental) args.push('--incremental');
  if (analyzeLevel !== 'off') args.push(`--analyze=${analyzeLevel}`);

  return args;
}

/**
 * 解析 hvigor 编译日志里的错误行。
 * 常见模式：
 *   > hvigor ERROR: ArkTS:ERROR File: xxx.ets:12:34
 *   error TS2322: ...
 *   ArkTS:ERROR xxx.ets(12, 34): Some message
 *
 * 逐行判定前先剥 ANSI（宿主真实日志为 `> hvigor ^[[91mERROR:`，见 plan c9e3f7d1 t2①，
 * 与 detectHvigorConfigError 同源处理）；`Failed :<module>:<target>@<Task>` 失败任务行与
 * `BUILD FAILED` 是包装行，不入 errors（t2⑤）。
 */

/**
 * 失败任务行判据 SSOT（plan c9e3f7d1 t2④⑤）：只认精确形态 `Failed :<module>:<target>@<Task>`。
 * parseBuildErrors 的包装行排除与 buildHvigorDiagnostics 的失败任务提取共用同一正则，
 * 避免两套判据漂移；模块/产品名允许 `-` `.`（与 sanitizeLogModuleName 的 [^\w.-] 口径一致）。
 * 不匹配 `Failed: <正文>`（冒号后直接文本）之类的真实错误正文。
 */
const HVIGOR_FAILED_TASK_RE = /Failed\s*:\s*([\w.-]+:[\w.-]+@[\w.-]+)/;

export function parseBuildErrors(log: string): HvigorError[] {
  const errors: HvigorError[] = [];
  const lines = log.split(/\r?\n/).map(stripAnsi);
  for (let i = 0; i < lines.length; i++) {
    const line = lines[i];

    // 包装行：失败任务 / 构建汇总，不构成错误条目（实际错误按日志顺序进 errors）。
    // 判据与 buildHvigorDiagnostics 共用 HVIGOR_FAILED_TASK_RE，避免两套正则漂移。
    if (HVIGOR_FAILED_TASK_RE.test(line) || /BUILD FAILED\b/.test(line)) {
      continue;
    }

    // TypeScript style: `file.ts(12,34): error TS1234: message`
    const mTsc = line.match(/^(.+?)\((\d+),\s*(\d+)\):\s*error\s+(TS\d+):\s*(.+)$/);
    if (mTsc) {
      errors.push({
        file: mTsc[1],
        line: Number(mTsc[2]),
        code: mTsc[4],
        message: mTsc[5].trim(),
      });
      continue;
    }

    // hvigor style: `> hvigor ERROR: ArkTS:ERROR File: xxx.ets:12:34`
    if (/> hvigor ERROR/.test(line) || /ArkTS:ERROR/.test(line)) {
      // 合并后续 2 行作为消息上下文，便于诊断
      const msg = [line, lines[i + 1], lines[i + 2]]
        .filter(Boolean)
        .join(' | ')
        .trim();
      const mLoc = msg.match(/([^\s:]+\.ets)\s*[:(]\s*(\d+)[:,]\s*(\d+)/);
      errors.push({
        file: mLoc?.[1],
        line: mLoc ? Number(mLoc[2]) : undefined,
        message: msg,
      });
      continue;
    }

    // 通用 ERROR 行（降级抓取）
    if (/^\s*ERROR\b/i.test(line) && !/\b0 errors\b/i.test(line)) {
      errors.push({ message: line.trim() });
      continue;
    }

    if (/00308018|Failed to find the incremental input file/i.test(line)) {
      const msg = [line, lines[i + 1], lines[i + 2]]
        .filter(Boolean)
        .join(' | ')
        .trim();
      errors.push({
        code: /00308018/.test(msg) ? '00308018' : undefined,
        message: msg,
      });
    }
  }
  // 去重（完全相同的 message 合并）
  const seen = new Set<string>();
  return errors.filter(e => {
    const key = `${e.file ?? ''}|${e.line ?? ''}|${e.message}`;
    if (seen.has(key)) return false;
    seen.add(key);
    return true;
  });
}

export function buildHvigorDiagnostics(log: string): string[] {
  const diagnostics: string[] = [];
  // 与 parseBuildErrors 同源：判据一律在剥 ANSI 后的文本上（宿主日志含 ^[[91m 等转义）
  const clean = stripAnsi(log);
  // 仅正文命中才算"增量输入缺失"；00308018 本身是 hvigor 的 Unknown Error 码，不用于定性
  const hasIncrementalInputMissing = /Failed to find the incremental input file/i.test(clean);

  // 失败任务：全量日志中首个 `Failed :<module>:<target>@<Task>`（plan c9e3f7d1 t2④）。
  // 与 parseBuildErrors 的包装行排除共用 HVIGOR_FAILED_TASK_RE，避免两套正则漂移。
  const failedTask = clean.match(HVIGOR_FAILED_TASK_RE);
  if (failedTask) {
    // 捕获组可能带尾部省略号（`entry:product@CompileArkTS...`），清理后再展示
    const task = failedTask[1].replace(/^:+|\.+$/g, '');
    diagnostics.push(
      `检测到失败任务：${task}。该任务未成功完成，具体错误见 errors 与完整日志。`,
    );
  }

  // 00308018 且正文不匹配增量判据 → SDK/hvigor 内部未知错误，不做根因猜测（t2③）。
  // 正文 = 含码行 + 后续堆栈行（如 ets-loader 的 `t.isReferencedAliasDeclaration ...`）。
  const unknown00308018 = /00308018/i.test(clean) && !hasIncrementalInputMissing;
  if (unknown00308018) {
    const allLines = clean.split(/\r?\n/);
    const codeLineIdx = allLines.findIndex(l => /00308018/i.test(l));
    const excerpt = allLines
      .slice(codeLineIdx < 0 ? 0 : codeLineIdx, codeLineIdx < 0 ? 1 : codeLineIdx + 4)
      .filter(l => l.trim().length > 0)
      .map(l => l.trim())
      .join(' | ')
      .slice(0, 500);
    diagnostics.push(
      `检测到 SDK/hvigor 内部未知错误（00308018 即 hvigor 的 Unknown Error 码）。原始错误正文：${excerpt || 'Error Code: 00308018 Unknown Error'}。请以 errors 与完整日志中的堆栈为准，本报告不为其编造根因。`,
    );
  }

  if (hasIncrementalInputMissing) {
    const inputMatch = clean.match(/Failed to find the incremental input file[:：]?\s*([^\r\n]+)/i);
    diagnostics.push(
      [
        '检测到 hvigor 增量输入缺失（Failed to find the incremental input file）。',
        inputMatch?.[1]?.trim() ? `缺失输入：${inputMatch[1].trim()}` : '',
        '这通常不是 ArkTS 编译错误，而是签名/打包链路的增量状态引用了不存在的 unsigned 产物。',
      ].filter(Boolean).join(' '),
    );
  }

  if (hasIncrementalInputMissing && /onlineSign|SignHap|archivePackage/i.test(clean)) {
    diagnostics.push(
      '日志同时出现 onlineSign/SignHap/archivePackage 线索：请优先核对自定义签名任务是否声明 inputs/outputs，以及 unsigned/signed 文件命名是否与标准 PackageHap/SignHap 产物一致。',
    );
  }

  if (/--analyze=advanced/.test(clean)) {
    diagnostics.push(
      '`--analyze=advanced` 已显式开启（非默认，默认与 DevEco 对齐为 normal）；它适合诊断构建图，如非必要可去掉该配置再跑。',
    );
  }

  if (hasIncrementalInputMissing && /--daemon/.test(clean)) {
    diagnostics.push(
      '`--daemon` 已启用；若增量输入缺失只在命令行 harness 复现，请补充 daemon=false 的对比日志，以排除 daemon 复用脏增量状态。',
    );
  }

  const javaSpawnEnoent =
    /spawn\s+java\s+ENOENT/i.test(log) ||
    (/ENOENT/i.test(log) && /spawn\s+java/i.test(log));
  if (javaSpawnEnoent) {
    diagnostics.push(
      [
        '检测到 PackageHap/SignHap 阶段 spawn java ENOENT：签名链找不到 java 可执行文件（非 ArkTS 编译错误）。',
        'Harness 按现行规则尝试从 framework.local.json → toolchain.devEcoStudio.installPath 派生 JBR/bin 前插 PATH；有效 JAVA_HOME 保留，缺失或失效才回退。',
        '主应用打包装机使用 --no-daemon 并保留增量；JAVA_HOME 与子进程 PATH 首个 Java 分别记录在元数据中，不能据此推断签名服务根因。',
        '若仍失败：在 DevEco 内 Build Hap 一次，或确认系统 JAVA_HOME 未指向无效目录。',
      ].join(' '),
    );
  }

  const signSkip = detectSignSkip(log);
  if (signSkip.signSkipped) {
    diagnostics.push(
      [
        '检测到 hvigor 签名被跳过（Will skip sign）：本轮产物为 unsigned，非编译错误。',
        signSkip.signingConfigMissing
          ? 'hvigor 明确报告：当前工程未配置 signingConfigs profile（No signingConfigs profile is configured）。'
          : '未命中 "No signingConfigs profile is configured" 提示，具体跳过原因请见完整日志。',
        '如需真机安装/自动化测试签名产物：在 DevEco 配置签名（如启用自动签名），并确认 build-profile.json5',
        '最终存在可供 headless hvigor 使用的 signingConfigs（不承诺特定 IDE 版本点击后必定持久化，请核实落盘结果）；',
        '或扩展自定义签名任务覆盖该 target。',
      ].join(' '),
    );
  }

  return diagnostics;
}

/**
 * plan d7e4b2a9 t3①：从 hvigor 日志解析签名跳过的机读标志。
 * 不参与 PASS/FAIL 判定，供 HvigorRunResult.signSkipped/signingConfigMissing 与
 * 下游 ut/testing 分层诊断消费（宿主 bc-openCard 现场日志即命中此模式）。
 */
export function detectSignSkip(log: string): { signSkipped: boolean; signingConfigMissing: boolean } {
  return {
    signSkipped: /Will skip sign/i.test(log),
    signingConfigMissing: /No signingConfigs profile is configured/i.test(log),
  };
}

/** 解析 hypium test 输出 */
function parseHypiumOutput(log: string): HypiumTestResult {
  const result: HypiumTestResult = { total: 0, passed: 0, failed: 0, skipped: 0, failures: [] };
  const lines = log.split(/\r?\n/);

  let curSuite = '';
  let pendingTest = '';
  for (const line of lines) {
    // OHOS_REPORT_RESULT 汇总行（hypium）
    //  OHOS_REPORT_RESULT: Tests run: 12, Failure: 2, Error: 0, Pass: 10
    const mSummary = line.match(/Tests run:\s*(\d+),\s*Failure:\s*(\d+),\s*Error:\s*(\d+),\s*Pass:\s*(\d+)/);
    if (mSummary) {
      result.total = Number(mSummary[1]);
      result.failed = Number(mSummary[2]) + Number(mSummary[3]);
      result.passed = Number(mSummary[4]);
      continue;
    }

    // OHOS_REPORT_STATUS: class=<suite>
    const mClass = line.match(/OHOS_REPORT_STATUS:\s*class=(.+)/);
    if (mClass) {
      curSuite = mClass[1].trim();
      continue;
    }

    // OHOS_REPORT_STATUS_CODE: -2  （hypium: -2 = failure, -3 = error, 0 = pass）
    //  搭配 OHOS_REPORT_STATUS: test=<name> 与 stack=<msg>
    const mTest = line.match(/OHOS_REPORT_STATUS:\s*test=(.+)/);
    if (mTest) {
      pendingTest = mTest[1].trim();
      // 保存"最近一个 test" 便于配对 stack
      (result as unknown as Record<string, string>).__lastTest = mTest[1].trim();
      continue;
    }

    const status = line.match(/OHOS_REPORT_STATUS_CODE:\s*(-?\d+)\s*$/);
    if (status && Number(status[1]) !== 1) {
      if (Number(status[1]) === 0 && pendingTest) (result.passed_tests ??= []).push({ suite: curSuite, test: pendingTest });
      pendingTest = '';
    }

    const mStack = line.match(/OHOS_REPORT_STATUS:\s*stack=(.+)/);
    if (mStack) {
      const rec = result as unknown as Record<string, string>;
      const testName = rec.__lastTest ?? '<unknown>';
      result.failures.push({ suite: curSuite, test: testName, message: mStack[1].trim() });
      continue;
    }
  }

  // 规整：__lastTest 是内部临时字段，清理掉
  delete (result as unknown as Record<string, unknown>).__lastTest;
  return result;
}

// ----------------------------------------------------------------------------
// product 探测（plan a7c3f9e2 t5 重定义）
// ----------------------------------------------------------------------------
//
// hvigor `-p product=` 指定使用的 product 名（来自 build-profile.json5
// app.products[].name）。**生产解析一律走 `product-selection.ts` 的
// `resolveProductSelection`**（五源优先级：explicit_run → confirmed_env →
// explicit_config → sole_candidate → unresolved；名称启发式仅用于候选展示排序）。
// 本节的 `detectProduct` 只是供既有 9 处消费点的薄包装（unresolved 抛错）。
// 历史静默猜测语义（preferredProduct 直接覆盖、名称启发式选值、无来源兜底 default）已作废：
// 它把推断值冒充用户意图，猜错且恰好编译成功时会直接签发 PASS。

/** 简易 JSON5 解析（容忍 // / /* 注释与尾逗号） */
export function parseProductJson5(content: string): unknown {
  let s = content.replace(/^\s*\/\/.*$/gm, '');
  s = s.replace(/([^"':])\s*\/\/.*$/gm, '$1');
  s = s.replace(/\/\*[\s\S]*?\*\//g, '');
  s = s.replace(/,(\s*[}\]])/g, '$1');
  return JSON.parse(s);
}

/**
 * 探测当前工程应当传给 hvigor `-p product=` 的 product 名（plan a7c3f9e2 t5 ⑥）。
 *
 * **薄包装**：等价 `resolveProductSelection({ projectRoot, purpose: 'coding' })`——
 * 唯一区别是 unresolved（**构建形态无法确定**：多候选未确认 / build-profile 缺失 /
 * products 为空 / build-profile 不可解析）时**抛错**而非静默兜底 `'default'`
 * （历史上正是那个兜底把宿主推到错误形态并签发假 PASS；后三者无真实候选，
 * 不得虚构 default）。
 *
 * 调用语境核验（9 处既有消费点，实施记录）：
 *   - buildCodingHvigorArgs / buildAssembleAppArgs / runHvigorAssembleApp：coding 与
 *     device-testing 调用方在 dispatch 前已自解析并显式传 product，此处仅作兜底；
 *   - buildUtHvigorArgs / buildModuleHapArgs / runHvigorBuild / runHvigorTest：
 *     ut-host 已解析并显式传 product，其余上游（goal/交互式）有 try/catch 或
 *     provider 先行阻断，抛错不会打崩门禁脚本；
 *   - testing-build-conventions.resolveDeviceTestProduct：goal-runner 走 try/catch
 *     （resolveFrozenDeviceTestConfig），device-test-build provider 先行处理 unresolved。
 *
 * 单测覆盖：profiles/hmos-app/harness/tests/unit/detect-product.unit.test.ts。
 */
export function detectProduct(projectRoot: string): string {
  const sel = resolveProductSelection({ projectRoot, purpose: 'coding' });
  if (sel.source === 'unresolved') {
    throw new Error(
      `[product-selection] 编译形态无法确定——${buildProductSelectionUnresolvedGuidance(sel)}`,
    );
  }
  return sel.product!;
}

/**
 * 探测 build-profile.json5 声明的 product 候选（**真实枚举**，plan a7c3f9e2 review P1）。
 *
 * 与 `listAvailableProducts` 的区别：后者是展示辅助（缺失/为空/不可解析时返回 `[]`
 * 而非虚构 `default`），本函数额外给出**原因状态**供解析器区分
 * 「单候选（sole_candidate 合法）」与「无法确定（stop，不得产出选定值）」。
 * 虚构 `default` 被冒充成 `sole_candidate` 会重新引入"猜 default 后可能错误 PASS"
 * 的核心风险——08-17 事故正是 framework 替宿主猜形态。
 */
export type DeclaredProductsStatus = 'ok' | 'missing' | 'empty' | 'unparseable';

export interface DeclaredProductsProbe {
  status: DeclaredProductsStatus;
  /** status==='ok' 时为全部真实声明名（可能为空）；其余恒 [] */
  names: string[];
}

export function probeDeclaredProducts(projectRoot: string): DeclaredProductsProbe {
  const buildProfile = path.join(projectRoot, 'build-profile.json5');
  if (!fs.existsSync(buildProfile)) {
    return { status: 'missing', names: [] };
  }
  let raw: string;
  try {
    raw = fs.readFileSync(buildProfile, 'utf-8');
  } catch {
    return { status: 'unparseable', names: [] };
  }
  let obj: unknown;
  try {
    obj = parseProductJson5(raw);
  } catch {
    return { status: 'unparseable', names: [] };
  }
  const app = (obj as { app?: unknown } | null)?.app;
  if (!app || typeof app !== 'object' || Array.isArray(app)) {
    return { status: 'empty', names: [] };
  }
  const products = (app as { products?: unknown }).products;
  if (!Array.isArray(products)) {
    return { status: 'empty', names: [] };
  }
  const names = products
    .map((p) => {
      const n = (p as { name?: unknown } | null)?.name;
      return typeof n === 'string' ? n.trim() : '';
    })
    .filter((n) => n.length > 0);
  return names.length > 0 ? { status: 'ok', names } : { status: 'empty', names: [] };
}

/**
 * 枚举 build-profile.json5 中声明的全部 product 名（**真实枚举**，无虚构兜底）。
 * 缺失 / 为空 / 解析失败 → `[]`（展示方与解析器都必须如实呈现"没有真实候选"，
 * 不得把历史展示兜底 `['default']` 冒充成工程声明——见 probeDeclaredProducts）。
 */
export function listAvailableProducts(projectRoot: string): string[] {
  return probeDeclaredProducts(projectRoot).names;
}

export interface BuildProfileModuleEntry {
  name: string;
  srcPath: string;
}

/** build-profile.json5 > modules[]（相对路径去掉 `./`）。没有该文件即没有声明；文件读不出时抛错，不当作空工程。 */
export function readBuildProfileModules(projectRoot: string): BuildProfileModuleEntry[] {
  const buildProfile = path.join(projectRoot, 'build-profile.json5');
  if (!fs.existsSync(buildProfile)) {
    return [];
  }
  const raw = fs.readFileSync(buildProfile, 'utf-8');
  const obj = parseProductJson5(raw) as {
    modules?: Array<{ name?: string; srcPath?: string }>;
  };
  const mods = obj?.modules ?? [];
  return mods
    .map((m) => ({
      name: typeof m?.name === 'string' ? m.name.trim() : '',
      srcPath: typeof m?.srcPath === 'string' ? m.srcPath.replace(/^\.\//, '').trim() : '',
    }))
    .filter((m) => m.name.length > 0 && m.srcPath.length > 0);
}

/** 同一解析，读不出时按无模块处理，用于扫描主应用 HAP 产物目录。 */
export function listBuildProfileModules(projectRoot: string): BuildProfileModuleEntry[] {
  try {
    return readBuildProfileModules(projectRoot);
  } catch {
    return [];
  }
}

/** G2（plan d7e4b2a9）：build/<segment>/outputs/ 下枚举到的主 HAP signed 候选。 */
export interface HapDiscoveryCandidate {
  path: string;
  moduleName: string;
  moduleSrcPath: string;
  /** `build/<segment>/` 段名（如 product、default，或其他自定义 target 名） */
  segment: string;
  /** `outputs/<outputsDir>/` 段名 */
  outputsDir: string;
}

export interface HapDiscoveryResult {
  /** 按四级排序键选出的首选 signed HAP（无命中为 null） */
  signedPath: string | null;
  /** 全部命中的候选，按同一排序键升序（[0] === signedPath 所在候选） */
  candidates: HapDiscoveryCandidate[];
  /** 实际扫描过的 outputs 目录（相对 projectRoot，正斜杠），无论是否命中都记录 */
  scannedDirs: string[];
}

const OHOS_TEST_OUTPUTS_DIR_RE = /^ohostest$/i;
const OHOS_TEST_NAME_RE = /ohostest/i;

function rankBySegmentOrProduct(name: string, resolvedProduct: string): number {
  if (name === resolvedProduct) return 0;
  if (name === 'default') return 1;
  return 2;
}

interface RawHapCandidate {
  path: string;
  moduleName: string;
  moduleSrcPath: string;
  moduleIndex: number;
  segment: string;
  outputsDir: string;
  fileName: string;
}

/**
 * 四级确定性排序键（plan d7e4b2a9 t1，codex round2 采纳）：
 * ① segment rank（resolvedProduct → default → 其余字典序）
 * ② build-profile modules[] 声明序
 * ③ outputs 子目录 rank（resolvedProduct → default → 其余非 ohosTest 字典序）
 * ④ 文件名 rank（非 ohostest 命名优先 → 字典序尾条，与既有行为一致）
 */
function compareHapCandidates(a: RawHapCandidate, b: RawHapCandidate, resolvedProduct: string): number {
  const segRankA = rankBySegmentOrProduct(a.segment, resolvedProduct);
  const segRankB = rankBySegmentOrProduct(b.segment, resolvedProduct);
  if (segRankA !== segRankB) return segRankA - segRankB;
  if (segRankA === 2 && a.segment !== b.segment) return a.segment < b.segment ? -1 : 1;

  if (a.moduleIndex !== b.moduleIndex) return a.moduleIndex - b.moduleIndex;

  const outRankA = rankBySegmentOrProduct(a.outputsDir, resolvedProduct);
  const outRankB = rankBySegmentOrProduct(b.outputsDir, resolvedProduct);
  if (outRankA !== outRankB) return outRankA - outRankB;
  if (outRankA === 2 && a.outputsDir !== b.outputsDir) return a.outputsDir < b.outputsDir ? -1 : 1;

  const ohosA = OHOS_TEST_NAME_RE.test(a.fileName) ? 1 : 0;
  const ohosB = OHOS_TEST_NAME_RE.test(b.fileName) ? 1 : 0;
  if (ohosA !== ohosB) return ohosA - ohosB;

  // 字典序尾条：与既有行为一致（pool.sort() 后取最后一条 = 更大的文件名优先）
  if (a.fileName !== b.fileName) return a.fileName < b.fileName ? 1 : -1;
  return 0;
}

/**
 * 枚举模块 `build/<segment>/outputs/<outputsDir>/` 下的已签名主应用 HAP（非 ohosTest）。
 * 不再硬编码 outputs 子目录名为 'default'——真实布局中 target 段可能与 product 同名
 * （如 `build/product/outputs/product/`），旧实现只扫 `outputs/default` 导致 headless
 * 已签出的主 HAP 被判"未找到"（宿主 bc-openCard 误报根因）。
 */
export function discoverAppHapArtifacts(projectRoot: string, buildProduct?: string): HapDiscoveryResult {
  const resolvedProduct = buildProduct?.trim() ?? '';
  const modules = listBuildProfileModules(projectRoot);
  const scannedDirs: string[] = [];
  const raw: RawHapCandidate[] = [];

  modules.forEach((m, moduleIndex) => {
    const buildRoot = path.join(projectRoot, m.srcPath, 'build');
    if (!fs.existsSync(buildRoot)) return;
    let segEntries: fs.Dirent[];
    try {
      segEntries = fs.readdirSync(buildRoot, { withFileTypes: true });
    } catch {
      return;
    }
    for (const segEnt of segEntries) {
      if (!segEnt.isDirectory()) continue;
      const segment = segEnt.name;
      if (resolvedProduct && segment !== resolvedProduct) continue;
      const outputsRoot = path.join(buildRoot, segment, 'outputs');
      if (!fs.existsSync(outputsRoot)) continue;
      let outEntries: fs.Dirent[];
      try {
        outEntries = fs.readdirSync(outputsRoot, { withFileTypes: true });
      } catch {
        continue;
      }
      for (const outEnt of outEntries) {
        if (!outEnt.isDirectory()) continue;
        if (OHOS_TEST_OUTPUTS_DIR_RE.test(outEnt.name)) continue; // ohosTest 产物由 findOhosTestSignedHap 负责
        const outputsDir = path.join(outputsRoot, outEnt.name);
        scannedDirs.push(path.relative(projectRoot, outputsDir).split(path.sep).join('/'));
        let files: string[];
        try {
          files = fs.readdirSync(outputsDir).filter((f) => f.endsWith('-signed.hap'));
        } catch {
          continue;
        }
        for (const fileName of files) {
          raw.push({
            path: path.join(outputsDir, fileName),
            moduleName: m.name,
            moduleSrcPath: m.srcPath,
            moduleIndex,
            segment,
            outputsDir: outEnt.name,
            fileName,
          });
        }
      }
    }
  });

  raw.sort((a, b) => compareHapCandidates(a, b, resolvedProduct));

  const candidates: HapDiscoveryCandidate[] = raw.map((c) => ({
    path: c.path,
    moduleName: c.moduleName,
    moduleSrcPath: c.moduleSrcPath,
    segment: c.segment,
    outputsDir: c.outputsDir,
  }));

  return {
    signedPath: candidates.length > 0 ? candidates[0]!.path : null,
    candidates,
    scannedDirs,
  };
}

/**
 * 薄包装（codex round2 采纳）：保持既有 `string | null` 契约，供
 * device-test-build-reuse.ts / providers/device-test-build.ts 等既有调用方零改动消费。
 * 需要 scannedDirs/candidates 的调用方应改用 discoverAppHapArtifacts。
 */
export function findAppSignedHap(projectRoot: string, buildProduct?: string): string | null {
  return discoverAppHapArtifacts(projectRoot, buildProduct).signedPath;
}

/**
 * 在同模块/同目录按 basename 验证 signed/unsigned 配对。mtime 只检查陈旧，
 * 不证明签名因果或完整源码一致性；未知配对不能作为安装依据。
 */
export interface StaleSignedSuspect {
  staleSuspect: boolean;
  unsignedPath: string | null;
  note?: string;
  status: 'valid' | 'stale' | 'unknown';
  signedPath: string;
  signedMtimeMs?: number;
  unsignedMtimeMs?: number;
}

export function detectStaleSignedSuspect(signedPath: string): StaleSignedSuspect {
  const SIGNED_SUFFIX = '-signed.hap';
  if (!signedPath.endsWith(SIGNED_SUFFIX)) {
    return { staleSuspect: false, unsignedPath: null, signedPath, status: 'unknown', note: '缺少配对验证依据：signed 文件名不符合配对约定' };
  }
  const unsignedPath = `${signedPath.slice(0, -SIGNED_SUFFIX.length)}-unsigned.hap`;
  if (!fs.existsSync(unsignedPath)) {
    return { staleSuspect: false, unsignedPath, signedPath, status: 'unknown', note: `缺少配对验证依据：${unsignedPath}` };
  }
  try {
    const signedStat = fs.statSync(signedPath);
    const unsignedStat = fs.statSync(unsignedPath);
    if (!signedStat.isFile() || !unsignedStat.isFile()) throw new Error('配对路径不是普通文件');
    fs.accessSync(signedPath, fs.constants.R_OK);
    fs.accessSync(unsignedPath, fs.constants.R_OK);
    const signedMtime = signedStat.mtimeMs;
    const unsignedMtime = unsignedStat.mtimeMs;
    if (unsignedMtime > signedMtime) {
      return {
        staleSuspect: true,
        unsignedPath,
        signedPath,
        status: 'stale',
        signedMtimeMs: signedMtime,
        unsignedMtimeMs: unsignedMtime,
        note: `签名产物陈旧/未更新：signed=${signedPath} (${signedMtime}) 早于配对 unsigned=${unsignedPath} (${unsignedMtime})；核对构建和签名任务及原日志，原因尚未确认`,
      };
    }
    return { staleSuspect: false, unsignedPath, signedPath, status: 'valid', signedMtimeMs: signedMtime, unsignedMtimeMs: unsignedMtime };
  } catch (error) {
    return { staleSuspect: false, unsignedPath, signedPath, status: 'unknown', note: `配对产物读取失败：signed=${signedPath} unsigned=${unsignedPath}；${(error as Error).message}` };
  }
}

/** framework.config > toolchain.hvigor.coding 与默认值合并（不抛） */
function loadResolvedCodingConfig(projectRoot: string): {
  driver: NonNullable<HvigorCodingConfig['driver']>;
  mode: 'module' | 'project';
  task: string;
  passBuildModeDebug: boolean;
  extraArgs: string[];
  successMarkers: string[] | undefined;
} {
  let raw: HvigorCodingConfig | undefined;
  try {
    raw = loadFrameworkConfig(projectRoot).toolchain?.hvigor?.coding;
  } catch {
    raw = undefined;
  }
  const driver = raw?.driver ?? 'node_hvigorw_js';
  const defaultTask = driver === 'assemble_app_project' ? 'assembleApp' : 'assembleHap';
  return {
    driver,
    mode: raw?.mode ?? 'module',
    task: raw?.task ?? defaultTask,
    passBuildModeDebug: raw?.passBuildModeDebug !== false,
    extraArgs: raw?.extraArgs ?? [],
    successMarkers: raw?.successMarkers,
  };
}

/**
 * coding_hvigor_build 传给 hvigorw 的参数列表（不含 node / wrapper 可执行文件）。
 * 默认对齐 DevEco：`--mode module … assembleHap`；`driver=assemble_app_project` 时同 `buildAssembleAppArgs`。
 */
export function buildCodingHvigorArgs(
  projectRoot: string,
  overrides?: {
    task?: string;
    extraArgs?: string[];
    /** 覆盖 detectProduct / preferredProduct（含显式 `-p product=`） */
    product?: string;
    /** 显式 buildMode；不设时沿用 config.passBuildModeDebug（默认追 debug） */
    buildMode?: 'debug' | 'release';
    /** 装依赖后重编译：强制 --no-daemon */
    forceNoDaemon?: boolean;
    /** 内部打包装机策略：只关闭 daemon，保留正常增量配置。 */
    daemon?: boolean;
    /** 仅安装构建：extraArgs 后再次落实已冻结的 product/buildMode。 */
    freezeDimensions?: boolean;
  },
): string[] {
  const c = loadResolvedCodingConfig(projectRoot);
  const task = overrides?.task ?? c.task;
  const extraArgs = (overrides?.extraArgs ?? c.extraArgs).filter(arg =>
    !(arg === '--daemon' && (overrides?.daemon === false || overrides?.forceNoDaemon)) &&
    !(overrides?.forceNoDaemon && /^--(?:no-)?incremental(?:=|$)/.test(arg)));
  const product = overrides?.product?.trim() || detectProduct(projectRoot);
  if (c.driver === 'assemble_app_project') {
    return buildAssembleAppArgs(projectRoot, task, extraArgs, {
      product: overrides?.product?.trim() || undefined,
      buildMode: overrides?.buildMode,
      daemon: overrides?.daemon,
      forceNoDaemon: overrides?.forceNoDaemon,
      freezeDimensions: overrides?.freezeDimensions,
    });
  }
  const args: string[] = ['--mode', c.mode];
  args.push('-p', `product=${product}`);
  if (overrides?.buildMode) {
    args.push('-p', `buildMode=${overrides.buildMode}`);
  } else if (c.passBuildModeDebug) {
    args.push('-p', 'buildMode=debug');
  }
  args.push(
    ...buildHvigorTuningArgs(
      projectRoot,
      overrides?.forceNoDaemon ? { daemon: false, incremental: false } :
        overrides?.daemon === undefined ? undefined : { daemon: overrides.daemon },
    ),
  );
  args.push(...extraArgs);
  if (overrides?.freezeDimensions) args.push('-p', `product=${product}`, '-p', `buildMode=${overrides.buildMode ?? 'debug'}`);
  args.push(task);
  return args;
}

export interface HvigorSpawnPlan {
  spawnFile: string;
  spawnArgs: string[];
  useShell: boolean;
  /** shell 模式下的整条命令行（与 spawnFile 相同） */
  shellCmdLine?: string;
  commandDisplay: string;
  invocationDriver: string;
  hvigorArgs?: string[];
  /** Hvigor 入口文件本身；不使用 node.exe 或 shell 命令行冒充。 */
  hvigorBin?: string;
}

function buildSpawnPlanFromResolved(
  resolved: NonNullable<ReturnType<typeof resolveHvigorCommand>>,
  hvigorArgs: string[],
  driverLabel: string,
): HvigorSpawnPlan {
  const needsShell = resolved.useShell;
  if (needsShell) {
    const shellCmdLine = [resolved.cmd, ...hvigorArgs].map(quoteCmdArgWin).join(' ');
    return {
      spawnFile: shellCmdLine,
      spawnArgs: [],
      useShell: true,
      shellCmdLine,
      commandDisplay: shellCmdLine,
      invocationDriver: driverLabel,
      hvigorArgs,
      hvigorBin: resolved.cmd,
    };
  }
  return {
    spawnFile: resolved.cmd,
    spawnArgs: hvigorArgs,
    useShell: false,
    commandDisplay: `${resolved.cmd} ${hvigorArgs.join(' ')}`,
    invocationDriver: driverLabel,
    hvigorArgs,
    hvigorBin: resolved.cmd,
  };
}

/**
 * 解析 coding 阶段真实 spawn 形态：优先 node+hvigorw.js（DevEco 对齐），失败再回退 hvigorw wrapper。
 */
export function resolveCodingHvigorSpawnPlan(
  projectRoot: string,
  hvigorArgs: string[],
): { spawnPlan: HvigorSpawnPlan } | { toolMissing: true } {
  const cfg = loadResolvedCodingConfig(projectRoot);

  if (cfg.driver === 'hvigorw_wrapper') {
    const resolved = resolveHvigorCommand(projectRoot);
    if (!resolved) return { toolMissing: true };
    return { spawnPlan: buildSpawnPlanFromResolved(resolved, hvigorArgs, 'hvigorw_wrapper') };
  }

  const nodePair = resolveNodeHvigorwJs(projectRoot);
  if (nodePair) {
    const display =
      `${quoteCmdArgWin(nodePair.nodeExe)} ${quoteCmdArgWin(nodePair.hvigorwJs)} ${hvigorArgs.map(quoteCmdArgWin).join(' ')}`;
    return {
      spawnPlan: {
        spawnFile: nodePair.nodeExe,
        spawnArgs: [nodePair.hvigorwJs, ...hvigorArgs],
        useShell: false,
        commandDisplay: display,
        invocationDriver: 'node_hvigorw_js',
        hvigorArgs,
        hvigorBin: nodePair.hvigorwJs,
      },
    };
  }

  const resolved = resolveHvigorCommand(projectRoot);
  if (!resolved) return { toolMissing: true };
  return {
    spawnPlan: buildSpawnPlanFromResolved(
      resolved,
      hvigorArgs,
      'hvigorw_wrapper_fallback',
    ),
  };
}

/**
 * UT 阶段 spawn 解析：与 coding 共用 `resolveCodingHvigorSpawnPlan`（node+hvigorw.js 优先），
 * 仅参数装配由 `buildUtHvigorArgs` 负责，避免在通用 framework.config 模板增加 hvigor.ut 段。
 */
export function resolveUtHvigorSpawnPlan(
  projectRoot: string,
  hvigorArgs: string[],
): { spawnPlan: HvigorSpawnPlan } | { toolMissing: true } {
  return resolveCodingHvigorSpawnPlan(projectRoot, hvigorArgs);
}

export interface HvigorInvokeOpts {
  /** 项目根（hvigorw 所在目录、env / config 解析锚点） */
  projectRoot: string;
  /**
   * 子进程 cwd；不传则用 projectRoot。
   * 模块级 task 必须切到模块目录下跑（hvigor `--mode module` 默认从 cwd 推断
   * 当前模块），否则即使传 qualified task name 也会报 "Task was not found"。
   */
  cwd?: string;
  /** harness 根（reports 落盘） */
  harnessRoot: string;
  /** framework 资产根；缺省时从 projectRoot infer */
  frameworkRoot?: string;
  /** feature 名（reports 子目录） */
  feature?: string;
  reportDir?: string;
  testClasses?: string[];
  /** phase（reports 子目录） */
  phase: string;
  /** 日志文件名（相对 reports/<feature>/<phase>/），如 'hvigor-build.log' */
  logBasename: string;
  /**
   * 传给 hvigor 的参数（不含可执行路径）。与 `spawnPlan` 二选一：
   * 提供 `spawnPlan` 时忽略此字段。
   */
  args?: string[];
  /** 已解析的 spawn（coding 路径）；未提供时按 ut 语义 `resolveHvigorCommand` + `args`。 */
  spawnPlan?: HvigorSpawnPlan;
  /** 被此环境变量跳过时，返回 skippedByEnv=true（调用方应翻译为 FAIL） */
  skipEnvVar?: string;
  /** 超时（ms）；未设置时用 timeoutKind 默认 */
  timeoutMs?: number;
  /** 与 toolchain.hvigor.timeoutMs 共同决定默认超时时长 */
  timeoutKind?: 'coding' | 'ut';
  /**
   * coding 门禁：exitCode=0 且无解析 error 时仍要求日志尾部命中成功哨兵；
   * ut 模块编译为 false。
   */
  requireSuccessMarker?: boolean;
  /** 覆盖 config 中的 toolchain.hvigor.coding.successMarkers */
  successMarkerSources?: string[];
  /** 合并进落盘 *.meta.json 的额外字段（如 `utHvigor`） */
  metaExtras?: Record<string, unknown>;
}

function excerptFromLogFile(logAbs: string): string {
  const tailBytes = readFileTailUtf8(logAbs, Math.max(REPORT_EXCERPT_TAIL_CHARS * 6, 24_000));
  if (tailBytes.length <= REPORT_EXCERPT_TAIL_CHARS) return tailBytes;
  return tailBytes.slice(-REPORT_EXCERPT_TAIL_CHARS);
}

function invokeHvigor(opts: HvigorInvokeOpts): HvigorRunResult {
  const t0 = Date.now();

  if (opts.skipEnvVar && process.env[opts.skipEnvVar]) {
    return {
      executed: false,
      skippedByEnv: true,
      durationMs: 0,
      logExcerpt: `[skipped] env ${opts.skipEnvVar}=${process.env[opts.skipEnvVar]}`,
      errors: [],
    };
  }

  const childEnv = buildChildEnv(opts.projectRoot);
  const childCwd = opts.cwd ?? opts.projectRoot;
  const environment = describeHvigorEnvironment(childEnv, childCwd);
  const timeoutMs =
    opts.timeoutMs ?? resolveHvigorTimeout(opts.projectRoot, opts.timeoutKind ?? 'ut');

  let spawnPlan: HvigorSpawnPlan;
  if (opts.spawnPlan) {
    spawnPlan = opts.spawnPlan;
  } else {
    const hvigorArgs = opts.args;
    if (!hvigorArgs) {
      return {
        executed: false,
        durationMs: Date.now() - t0,
        logExcerpt: '[Harness 内部错误] invokeHvigor 缺少 args 与 spawnPlan',
        errors: [{ message: 'invokeHvigor：必须提供 args 或 spawnPlan' }],
      };
    }
    const resolved = resolveCodingHvigorSpawnPlan(opts.projectRoot, hvigorArgs);
    if ('toolMissing' in resolved) {
      return {
        executed: false,
        toolMissing: true,
        durationMs: Date.now() - t0,
        logExcerpt: buildToolMissingMessage(opts.projectRoot),
        errors: [],
      };
    }
    spawnPlan = resolved.spawnPlan;
  }

  const dir = ensureHvigorLogReportDir(opts.projectRoot, opts.feature, opts.phase, opts.frameworkRoot, opts.reportDir);
  const logAbs = path.join(dir, opts.logBasename);
  const commandDisplay = spawnPlan.commandDisplay;
  const header = `$ ${commandDisplay}\n\n`;

  let logFd: number;
  try {
    logFd = fs.openSync(logAbs, 'w');
  } catch (err) {
    const e = err as Error;
    return {
      executed: false,
      durationMs: Date.now() - t0,
      logExcerpt: `[open log error] ${e.message}`,
      errors: [{ message: `无法创建 hvigor 日志文件：${e.message}` }],
    };
  }

  fs.writeSync(logFd, header, undefined, 'utf-8');

  let spawnRet: SpawnSyncReturns<string | Buffer>;
  try {
    spawnRet = spawnPlan.useShell
      ? spawnSync(spawnPlan.spawnFile, [], {
          cwd: childCwd,
          shell: true,
          timeout: timeoutMs,
          env: childEnv,
          stdio: ['ignore', logFd, logFd],
          windowsHide: true,
        })
      : spawnSync(spawnPlan.spawnFile, spawnPlan.spawnArgs, {
          cwd: childCwd,
          shell: false,
          timeout: timeoutMs,
          env: childEnv,
          stdio: ['ignore', logFd, logFd],
          windowsHide: true,
        });
  } catch (err) {
    const e = err as Error;
    fs.writeSync(logFd, `[spawnSync error] ${e.message}\n`);
    spawnRet = { error: e, status: null, signal: null, pid: 0, output: [], stdout: '', stderr: '' };
  }

  fs.closeSync(logFd);

  const errCode = spawnRet.error && (spawnRet.error as NodeJS.ErrnoException).code;
  const timedOut = errCode === 'ETIMEDOUT';

  let logBytes = 0;
  try {
    logBytes = fs.statSync(logAbs).size;
  } catch {
    logBytes = 0;
  }

  const analysisText = readLogTextForAnalysis(logAbs);
  const errors = parseBuildErrors(analysisText);
  if (spawnRet.error) errors.unshift({ message: `hvigor ${timedOut ? '执行超时' : '启动失败'}：${spawnRet.error.message}` });
  const diagnostics = buildHvigorDiagnostics(analysisText);
  const excerptTail = excerptFromLogFile(logAbs);

  const requireMarker = opts.requireSuccessMarker === true;
  const markers = requireMarker
    ? compileSuccessMarkerRegexes(
      opts.successMarkerSources ?? loadResolvedCodingConfig(opts.projectRoot).successMarkers,
    )
    : [];
  const tailForMarker = readFileTailUtf8(logAbs, TAIL_SUCCESS_SCAN_BYTES);
  const successMarkerFound = requireMarker ? scanSuccessMarkers(tailForMarker, markers) : true;

  const metaAbs = path.join(dir, metaBasenameFromLog(opts.logBasename));
  const metaPayload = {
    tool: 'hvigor',
    command: commandDisplay,
    cwd: childCwd,
    exitCode: spawnRet.status ?? null,
    signal: spawnRet.signal ?? null,
    durationMs: Date.now() - t0,
    timedOut,
    logBytes,
    successMarkerRequired: requireMarker,
    successMarkerFound,
    invocationDriver: spawnPlan.invocationDriver,
    args: spawnPlan.hvigorArgs ?? opts.args ?? spawnPlan.spawnArgs,
    daemonArgs: (spawnPlan.hvigorArgs ?? opts.args ?? spawnPlan.spawnArgs).filter(arg => arg === '--daemon' || arg === '--no-daemon'),
    spawnError: spawnRet.error?.message ?? null,
    envProbe: {
      DEVECO_SDK_HOME: Boolean(childEnv.DEVECO_SDK_HOME),
      // plan a9f3c7d2 A12：既有布尔只说明**变量是否非空**（用户已设时 buildChildEnv 会保留原值，不等于框架派生成功），
      // 诊断要回答「这次到底用的哪个 SDK」就得有路径本身。
      // 布尔字段保留不动（既有消费面不变）；路径是本机绝对路径，报告对外共享前须脱敏。
      DEVECO_SDK_HOME_PATH: typeof childEnv.DEVECO_SDK_HOME === 'string' ? childEnv.DEVECO_SDK_HOME : null,
      JAVA_HOME: typeof childEnv.JAVA_HOME === 'string' ? childEnv.JAVA_HOME : null,
      pathJava: environment.pathJava,
      pathJavaSource: environment.pathJavaSource,
      DEVECO_STUDIO_HOME: Boolean(process.env.DEVECO_STUDIO_HOME),
      HUAWEI_DEVECO_STUDIO_HOME: Boolean(process.env.HUAWEI_DEVECO_STUDIO_HOME),
    },
    logFile: path.basename(logAbs),
    ...(opts.metaExtras ?? {}),
  };
  try {
    fs.writeFileSync(metaAbs, JSON.stringify(metaPayload, null, 2), 'utf-8');
  } catch {
    /* best-effort */
  }

  const logPath = path.relative(process.cwd(), logAbs).replace(/\\/g, '/');
  const metaPath = path.relative(process.cwd(), metaAbs).replace(/\\/g, '/');
  const signSkip = detectSignSkip(analysisText);

  return {
    executed: true,
    exitCode: timedOut ? -1 : (spawnRet.status ?? -1),
    timedOut,
    successMarkerFound,
    durationMs: Date.now() - t0,
    logExcerpt: excerptTail,
    logPath,
    metaPath,
    logAbsPath: logAbs,
    errors,
    diagnostics,
    command: commandDisplay,
    invocationDriver: spawnPlan.invocationDriver,
    environment,
    signSkipped: signSkip.signSkipped,
    signingConfigMissing: signSkip.signingConfigMissing,
  };
}

/**
 * 模块级编译。
 *
 * 用于 ut_hvigor_build：HAP 用 assembleHap，HAR/HSP 用 genOnDeviceTestHap。
 * Coding 阶段默认走 `runHvigorAssembleApp`（`toolchain.hvigor.coding`，与 DevEco `--mode module assembleHap` 对齐）。
 *
 * 注意：**HAR / HSP 模块没有 assembleHap task**。如果把 `task` 设为
 * `assembleHap` 同时模块是 library，会报 "Task was not found"；此时应把
 * `task` 改为 genOnDeviceTestHap（ohosTest）或 assembleHar（library 出包）。
 */
export function runHvigorBuild(
  opts: Omit<HvigorInvokeOpts, 'args' | 'logBasename'> & {
    /** 目标模块名（对应 build-profile.json5 > modules[].name） */
    moduleName: string;
    /** 对应 build 目标；ohosTest 模块用 'ohosTest' */
    target?: 'default' | 'ohosTest';
    moduleFormat?: string;
    /**
     * t5（plan a7c3f9e2）：本次构建显式 product（由上游单次解析传入）；
     * 缺省时才回落到 detectProduct 薄包装（unresolved 抛错，调用方须已处置）。
     */
    product?: string;
    /**
     * 要执行的 hvigor task 名（unqualified hook task）。
     * - 默认：default 目标 → assembleHap；ohosTest 目标依 module.type 选择任务。
     *   两者都是 hvigor 命令行直接接受的 hook task：
     *     · `assembleHap` 触发模块 default target 的完整编译 + 签名；
     *     · `genOnDeviceTestHap` 触发 ohosTest target 的 ArkTS 编译 + 装机包生成
     *       （等价于 DevEco "Run ohosTest" 出包的那一步）。
     *   **不要**传 `OhosTestCompileArkTS` / `UnitTestArkTS` 这类 internal task —
     *   它们只在 hook 内部展开，CLI 直接调用会报 "Task was not found"。
     * - 调用方可显式覆盖（比如 HAR 模块想跑 'assembleHar'）。
     */
    task?: string;
  },
): HvigorRunResult {
  if (opts.skipEnvVar && process.env[opts.skipEnvVar]) {
    return {
      executed: false,
      skippedByEnv: true,
      durationMs: 0,
      logExcerpt: `[skipped] env ${opts.skipEnvVar}=${process.env[opts.skipEnvVar]}`,
      errors: [],
    };
  }

  const target = opts.target ?? 'default';
  let task: string;
  try { task = opts.task ?? (target === 'ohosTest' ? resolveUtBuildTask(opts.projectRoot, opts.moduleName, opts.moduleFormat) : 'assembleHap'); }
  catch (error) {
    const message = (error as Error).message;
    return { executed: false, durationMs: 0, logExcerpt: message, errors: [{ message }] };
  }
  const resolvedProduct = opts.product?.trim() || detectProduct(opts.projectRoot);

  if (target === 'ohosTest') {
    const utArgs = buildUtHvigorArgs(opts.projectRoot, opts.moduleName, task, resolvedProduct);
    const resolved = resolveUtHvigorSpawnPlan(opts.projectRoot, utArgs);
    if ('toolMissing' in resolved) {
      return {
        executed: false,
        toolMissing: true,
        durationMs: 0,
        logExcerpt: buildToolMissingMessage(opts.projectRoot),
        errors: [],
      };
    }
    const product = resolvedProduct;
    const result = applyBuildProbe(
      opts.projectRoot,
      { module: opts.moduleName, target: 'ohosTest', task, product, buildMode: 'test' },
      invokeHvigor({
        ...opts,
        spawnPlan: resolved.spawnPlan,
        // plan 423e5d0f P0：每模块独立日志——多模块循环时共用一个 'w' 打开的文件会互相覆盖，
        // 最终只剩最后一次调用的内容，无法证明前面模块编译过。
        logBasename: `hvigor-ut-build.${sanitizeLogModuleName(opts.moduleName)}.log`,
        timeoutKind: 'ut',
        requireSuccessMarker: false,
        metaExtras: {
          utHvigor: {
            mode: 'module',
            product,
            buildMode: 'test',
            isOhosTest: true,
            task,
          },
        },
      }),
    );
    const module = listBuildProfileModules(opts.projectRoot).find(entry => entry.name === opts.moduleName);
    const { discoverOhosTestArtifacts } = require('./hdc-runner') as typeof import('./hdc-runner');
    const artifact = module ? discoverOhosTestArtifacts(opts.projectRoot, module.srcPath, opts.moduleName, product) : null;
    const sha = artifact?.artifactValidation?.status === 'valid' ? computeHapSha256Full(artifact.signedPath) : null;
    result.buildInvocation = { module: opts.moduleName, target: 'ohosTest', task, product, buildMode: 'test' };
    result.builtHap = isHvigorBuildSuccessful(result) && artifact?.signedPath && sha ? { path: artifact.signedPath, sha256: sha } : null;
    return result;
  }

  const args = buildModuleHapArgs(opts.projectRoot, opts.moduleName, 'default', task, resolvedProduct);
  return applyBuildProbe(
    opts.projectRoot,
    { module: opts.moduleName, target: 'default', task, product: resolvedProduct, buildMode: 'default' },
    invokeHvigor({
      ...opts,
      args,
      logBasename: 'hvigor-build.log',
      timeoutKind: 'ut',
      requireSuccessMarker: false,
    }),
  );
}

/**
 * t6 toolchain-probe-truth（plan e6a3c9f4）：真实编译结果 → probe 快照（wrapper 唯一写入方）
 * + 环境类错误码证据分层诊断头部化。
 *   - 成功 → project_compile=verified（绑定 invocation 指纹，TTL 见 toolchain-probe.ts）；
 *   - 命中可信环境分类（00303217/00303168）→ capability_failed（含 failure_code/evidence），
 *     并在 logExcerpt 头部注入 ≤180 字诊断头 + 下一步指引（先于构建日志，不埋尾）；
 *   - 普通源码编译失败 → last_attempt 人读留痕；已达源码阶段=装配链全通，旧 capability_failed
 *     一并清回 unknown（v3，codex 阻断2），verified 不受影响。
 * 导出仅供单测（post-impl codex 复核：分类输入曾只取 8KB 尾部 excerpt——错误码被长堆栈
 * 推出窗口时会漏判成 source_failure，还连带误清既有 capability_failed；回归例钉死全量输入）。
 */
export function applyBuildProbe(
  projectRoot: string,
  dims: HvigorInvocationDims,
  r: HvigorRunResult,
): HvigorRunResult {
  if (!r.executed) return r; // toolMissing / skippedByEnv：binary 层职责，不写 compile 态
  const fingerprint = computeHvigorInvocationFingerprint(projectRoot, dims);
  const success = r.exitCode === 0 && r.successMarkerFound !== false && !r.timedOut;
  if (success) {
    recordHvigorBuildOutcome(projectRoot, { kind: 'verified', fingerprint });
    return r;
  }
  // t6 v2（codex BLOCKER2）：生产链证据采集——incompatible_suspected 分支在真实链可达。
  // 分类输入=落盘全量日志（mergeHvigorLogForUtClassification 优先读 logAbsPath，32MB 上限），
  // 不是 8KB 尾部 excerpt——错误码后跟长堆栈时尾部窗口会漏判（post-impl codex 复核项）。
  const envEvidence = collectHvigorEnvEvidence(projectRoot);
  let cls = classifyHvigorEnvError(mergeHvigorLogForUtClassification(r), envEvidence);
  if (r.logAbsPath) {
    // P2/P1 收尾：>32MB 日志 readLogTextForAnalysis 只保尾部——错误码更早时漏判；且尾部
    // 先命中低优先级 00303168 时不得短路（头部可能藏高优先级 00303217，codex P1）。
    // 大文件恒分块全扫：命中以全扫结果为准（双码收齐保 classify 优先级），无码/失败回退尾部结论。
    try {
      if (fs.statSync(r.logAbsPath).size > MAX_LOG_ANALYSIS_BYTES) {
        const fullScan = scanLogFileForHvigorEnvErrorCodes(r.logAbsPath);
        if (fullScan) cls = classifyHvigorEnvError(fullScan, envEvidence) ?? cls;
      }
    } catch {
      /* stat/扫描失败：维持尾部分析结论 */
    }
  }
  if (cls) {
    recordHvigorBuildOutcome(projectRoot, {
      kind: 'capability_failed',
      fingerprint,
      failure_code: cls.code,
      evidence: cls.evidence,
    });
    return {
      ...r,
      logExcerpt: `[env-diagnosis] ${cls.header}\n[next] ${cls.guidance}\n${r.logExcerpt}`,
    };
  }
  recordHvigorBuildOutcome(projectRoot, {
    kind: 'source_failure',
    summary: (r.logExcerpt ?? 'hvigor build failed').slice(0, 400),
  });
  return r;
}

/**
 * 停止 hvigor daemon（真编译前调用，避免旧 worker 进程缺少 JBR/java 导致 PackageHap ENOENT）。
 * 失败不阻断后续 assemble；仅 best-effort。
 */
export function stopHvigorDaemon(
  opts: Pick<HvigorInvokeOpts, 'projectRoot' | 'harnessRoot' | 'frameworkRoot' | 'feature' | 'phase'>,
): void {
  const resolved = resolveCodingHvigorSpawnPlan(opts.projectRoot, ['--stop-daemon']);
  if ('toolMissing' in resolved) return;
  invokeHvigor({
    ...opts,
    spawnPlan: resolved.spawnPlan,
    logBasename: 'hvigor-stop-daemon.log',
    timeoutKind: 'coding',
    requireSuccessMarker: false,
  });
}

/**
 * Coding 阶段项目级 / 模块级 hvigor 门禁入口（默认与 DevEco 一致：`node hvigorw.js --mode module … assembleHap`）。
 *
 * 由 `toolchain.hvigor.coding` 控制 driver/mode/task；`driver=assemble_app_project` 时等价于历史 `assembleApp` 项目级验证。
 */
export function runHvigorAssembleApp(
  opts: Omit<HvigorInvokeOpts, 'args' | 'logBasename' | 'spawnPlan'> & {
    /** 覆盖 config 中的 coding.task */
    task?: string;
    /** 覆盖 / 合并 config 的 coding.extraArgs（此处传入即整段替换 config 的 extraArgs） */
    extraArgs?: string[];
    /** 覆盖 `-p product=`（device-testing device-testing 等） */
    product?: string;
    /** 覆盖 `-p buildMode=` */
    buildMode?: 'debug' | 'release';
    /** 装依赖后重编译：强制 --no-daemon，避免 daemon 缓存漏读新 oh_modules */
    forceNoDaemon?: boolean;
    daemon?: boolean;
    freezeDimensions?: boolean;
    /** 自定义日志基名（默认 hvigor-build.log） */
    logBasename?: string;
  },
): HvigorRunResult {
  const { task, extraArgs, product, buildMode, forceNoDaemon, daemon, freezeDimensions, logBasename, ...rest } = opts;
  if (rest.skipEnvVar && process.env[rest.skipEnvVar]) {
    return {
      executed: false,
      skippedByEnv: true,
      durationMs: 0,
      logExcerpt: `[skipped] env ${rest.skipEnvVar}=${process.env[rest.skipEnvVar]}`,
      errors: [],
    };
  }

  const hvigorArgs = buildCodingHvigorArgs(opts.projectRoot, {
    task,
    extraArgs,
    product,
    buildMode,
    forceNoDaemon,
    daemon,
    freezeDimensions,
  });
  const resolved = resolveCodingHvigorSpawnPlan(opts.projectRoot, hvigorArgs);
  if ('toolMissing' in resolved) {
    return {
      executed: false,
      toolMissing: true,
      durationMs: 0,
      logExcerpt: buildToolMissingMessage(opts.projectRoot),
      errors: [],
    };
  }
  // t6 v2（cursor C1）：coding/device-test-build 主路径同样过 probe——事故 A 的主链正是
  // 这条 assembleApp 路径；不包=成功不写 verified、00303168 不进 preflight 缺口通道。
  return applyBuildProbe(
    opts.projectRoot,
    {
      module: '(project)',
      target: 'app',
      task: task ?? '(config-default)',
      product: product ?? detectProduct(opts.projectRoot),
      buildMode: buildMode ?? '(config-default)',
    },
    invokeHvigor({
      ...rest,
      spawnPlan: resolved.spawnPlan,
      logBasename: logBasename ?? 'hvigor-build.log',
      timeoutKind: 'coding',
      requireSuccessMarker: true,
    }),
  );
}

// ----------------------------------------------------------------------------
// args 装配（单测覆盖：profiles/hmos-app/harness/tests/unit/hvigor-args.unit.test.ts）
// ----------------------------------------------------------------------------
//
// 把 args 装配从 runHvigorBuild / runHvigorAssembleApp 抽出来，独立函数有两个
// 好处：
//   1. 单测可以直接断言"加了哪些 flag、product 是不是探测来的"，而不必 mock
//      整个 spawnSync；
//   2. 编辑参数时一处生效，coding / ut / 未来其它 phase 不会漂。

/**
 * 装配项目级 assembleApp 的 hvigor args（coding 阶段用）。
 *
 * v2.7 加速纪律：
 *   - product 由 detectProduct() 自动探测；
 *   - 强制 `-p buildMode=debug`：assembleApp 默认 release，coding 门禁只验通过
 *     性，debug 可砍 30%~50% 编译时间；用户需要 release 校验可通过 `extraArgs`
 *     传 `-p buildMode=release` 覆盖（hvigor 后传同名 -p 以最后一次为准，因此
 *     extraArgs 必须放在 task 之前的末端位置）；
 *   - `--parallel` / `--incremental`：开 hvigor 并发 + 缓存。
 */
export function buildAssembleAppArgs(
  projectRoot: string,
  task: string = 'assembleApp',
  extraArgs?: string[],
  assembleOpts?: { product?: string; buildMode?: 'debug' | 'release'; daemon?: boolean; forceNoDaemon?: boolean; freezeDimensions?: boolean },
): string[] {
  const product = assembleOpts?.product ?? detectProduct(projectRoot);
  const buildMode = assembleOpts?.buildMode ?? 'debug';
  return [
    '--mode', 'project',
    '-p', `product=${product}`,
    '-p', `buildMode=${buildMode}`,
    ...buildHvigorTuningArgs(projectRoot, assembleOpts?.forceNoDaemon ? { daemon: false, incremental: false } :
      assembleOpts?.daemon === undefined ? undefined : { daemon: assembleOpts.daemon }),
    ...(extraArgs ?? []).filter(arg =>
      !(arg === '--daemon' && (assembleOpts?.daemon === false || assembleOpts?.forceNoDaemon)) &&
      !(assembleOpts?.forceNoDaemon && /^--(?:no-)?incremental(?:=|$)/.test(arg))),
    ...(assembleOpts?.freezeDimensions ? ['-p', `product=${product}`, '-p', `buildMode=${buildMode}`] : []),
    task,
  ];
}

/**
 * 装配 ohosTest / `genOnDeviceTestHap` 的 hvigor args（ut_hvigor_build / ut_hvigor_test 共用）。
 *
 * 与 DevEco Studio「Run ohosTest」默认对齐：`node hvigorw.js --mode module`
 * + `-p module=<name>@ohosTest` + `-p isOhosTest=true` + `-p product=<productOverride|detectProduct()>`
 * + `-p buildMode=test` + task + `--analyze=normal`（analyze 非 off 时）+ parallel/incremental/daemon。
 *
 * **不**写入通用 `framework.config` 模板；平台默认收敛在本函数与 `resolveUtHvigorSpawnPlan`。
 * t5（plan a7c3f9e2）：显式 product 由调用方（ut-host 单次解析）传入；
 * 缺省回落 detectProduct 薄包装（unresolved 抛错）。
 */
export function buildUtHvigorArgs(
  projectRoot: string,
  moduleName: string,
  task: string = 'genOnDeviceTestHap',
  productOverride?: string,
): string[] {
  return [
    '--mode', 'module',
    '-p', `module=${moduleName}@ohosTest`,
    '-p', 'isOhosTest=true',
    '-p', `product=${productOverride?.trim() || detectProduct(projectRoot)}`,
    '-p', 'buildMode=test',
    task,
    ...buildUtHvigorTuningArgs(projectRoot),
  ];
}

/**
 * 装配模块级 default target 的 hvigor args（历史路径：不传 `--mode`，与 wrapper 直跑兼容）。
 *
 * **ohosTest** 请使用 `buildUtHvigorArgs`（`runHvigorBuild(..., target: 'ohosTest')` 已内置）。
 * t5（plan a7c3f9e2）：显式 product 由调用方传入；缺省回落 detectProduct 薄包装。
 */
export function buildModuleHapArgs(
  projectRoot: string,
  moduleName: string,
  target: 'default' | 'ohosTest',
  task: string,
  productOverride?: string,
): string[] {
  if (target === 'ohosTest') {
    return buildUtHvigorArgs(projectRoot, moduleName, task, productOverride);
  }
  return [
    '-p', `module=${moduleName}@${target}`,
    '-p', `product=${productOverride?.trim() || detectProduct(projectRoot)}`,
    ...buildHvigorTuningArgs(projectRoot),
    task,
  ];
}

/**
 * v2.3 P2：真机执行 UT 的完整链路。
 *
 * v2.2 旧路：直接跑 `hvigor test` —— 这条 task 走 unit test 路径，强制要求模块下
 * 存在 TestAbility.ets。HAR / HSP 库模块（典型如 feature 级 HAR）没有
 * TestAbility，hvigor 立刻挂在 UnitTestArkTS。
 *
 * v2.3 新路（与 DevEco Studio "Run ohosTest" 等效）：
 *   ① genOnDeviceTestHap：编译 ohosTest 代码 + 打 ohosTest HAP + 签名
 *   ② hdc install -r <hap>：装机
 *   ③ hdc shell aa test -b <bundle> -m <module> -s unittest <runner> -w <ms>
 *   ④ 解析 OHOS_REPORT_RESULT 行得到 hypium 统计
 *
 * 任何阶段失败都会被翻译成 HvigorRunResult，并把上下文（命令、日志路径、设备列表、
 * 失败阶段标记）回填，便于上层 check-ut.ts 给用户精准诊断。
 */

/**
 * 确保 errors 里存在一条 `失败阶段：<X>` 前缀的消息，供 ut-host-impl.ts 的
 * `stageHint = errors.find(e => /失败阶段：/.test(e.message))` 契约消费
 * （plan d7e4b2a9 review P1，codex round5 指出）。
 *
 * 只在**没有任何一条**消息命中 `/失败阶段：/` 时才**前插**一条合成消息——不能只判断
 * `errors.length === 0`：hdc-runner 的诊断消息（sign-skip 分层诊断、部分无 diagnosis
 * 的 install/aa-test 失败文案）可能已有内容但不含该前缀，此时若不补，会让
 * `stageHint` 落空、suggestion 误导向"修改 UT"。也不能无条件覆盖/前插：已有
 * `失败阶段：device_locked；...` 这类更具体消息时，`failedAt`（如 'run'）粒度更粗，
 * 前插反而会用粗粒度覆盖 `.find()` 命中的细粒度消息，丢失 device_locked 特判。
 */
export function ensureFailedAtStageTag(
  errors: HvigorError[],
  failedAt: string | undefined,
): HvigorError[] {
  if (!failedAt) return errors;
  if (errors.some((e) => /失败阶段：/.test(e.message))) return errors;
  return [{ message: `失败阶段：${failedAt}` }, ...errors];
}

/**
 * 组装 runHvigorTest → runOnDeviceUt 的模块级签名诊断透传对象（plan d7e4b2a9 t3③）。
 * 抽成纯函数供单测覆盖"接线是否正确"（cursor round5 minor：此前仅测了分层文案本身，
 * 未测 runHvigorTest 是否真的把 buildRes 的字段传对）。
 */
export function buildOnDeviceSignDiagnosis(
  buildRes: Pick<HvigorRunResult, 'signSkipped' | 'signingConfigMissing'>,
  mainAppSignedPath: string | null,
): OhosTestSignDiagnosis {
  return {
    signSkipped: buildRes.signSkipped,
    signingConfigMissing: buildRes.signingConfigMissing,
    mainAppSignedPath,
  };
}

/**
 * 把当前模块的 build/on-device 结果组装为上层可消费的结构化失败证据。
 * 缺失值保持 undefined，禁止用 false/默认 kind 掩盖接线回归。
 */
export function buildOnDeviceFailureEvidence(
  buildRes: Pick<HvigorRunResult, 'signSkipped' | 'signingConfigMissing'>,
  onDevice: Pick<OnDeviceUtRunResult, 'failedAt' | 'unsignedPresent' | 'install' | 'aaTest' | 'artifactValidation'>,
): OnDeviceFailureEvidence {
  return {
    failedAt: onDevice.failedAt,
    unsignedPresent: onDevice.unsignedPresent,
    artifactValidation: onDevice.artifactValidation,
    signSkipped: buildRes.signSkipped,
    signingConfigMissing: buildRes.signingConfigMissing,
    installDiagnosis: onDevice.install?.diagnosis,
    runDiagnosis: onDevice.aaTest?.diagnosis,
  };
}

export function runHvigorTest(
  opts: Omit<HvigorInvokeOpts, 'args' | 'logBasename'> & {
    moduleName: string;
    /** 模块源码相对路径（相对 projectRoot），如 '02-Feature/FeatureAlpha' */
    moduleSrcPath: string;
    moduleFormat?: string;
    /** t5（plan a7c3f9e2）：本次构建显式 product（由 ut-host 单次解析传入） */
    product?: string;
    /**
     * plan 5e1c7a93 D1：同次 harness 调用内 ut_hvigor_build 已经出过的同参数包。
     * 在场即跳过 ① 的内建出包（调用方只在 isHvigorBuildSuccessful 时才传）；
     * 缺席时行为逐字不变（check-exit 直调等无 collector 路径）。
     */
    prebuild?: HvigorRunResult;
    sourceInstall?: OnDeviceUtOptions['sourceInstall'];
  },
): HvigorRunResult {
  const t0 = Date.now();

  const resolvedProduct = opts.product?.trim() || detectProduct(opts.projectRoot);
  // ① 出包：与 ut_hvigor_build 共用模块任务选择。
  //    ohosTest 模块的 task 入口必须用 hook task，不能用 `test`（要 TestAbility）也不能
  //    用 OhosTestCompileArkTS（CLI 拒收的内部 task）。
  const prior = opts.prebuild;
  const priorDims = prior?.buildInvocation;
  const currentDiscovery = prior ? (require('./hdc-runner') as typeof import('./hdc-runner')).discoverOhosTestArtifacts(
    opts.projectRoot, opts.moduleSrcPath, opts.moduleName, resolvedProduct) : null;
  const priorReusable = prior && isHvigorBuildSuccessful(prior) && priorDims?.module === opts.moduleName &&
    priorDims.product === resolvedProduct && priorDims.target === 'ohosTest' && priorDims.buildMode === 'test' &&
    priorDims.task === resolveUtBuildTask(opts.projectRoot, opts.moduleName, opts.moduleFormat) &&
    (prior.builtHap ? currentDiscovery?.artifactValidation?.status === 'valid' &&
      prior.builtHap.path === currentDiscovery.signedPath && prior.builtHap.sha256 === computeHapSha256Full(currentDiscovery.signedPath)
      : currentDiscovery?.artifactValidation?.status !== 'valid');
  const buildRes = (priorReusable ? prior : undefined) ?? runHvigorBuild({
    ...opts,
    moduleName: opts.moduleName,
    target: 'ohosTest',
    product: resolvedProduct,
  });
  if (!isHvigorBuildSuccessful(buildRes)) {
    // build 失败/被跳过：直接把 build 结果原样返回，让 check-ut 沿用 ut_hvigor_build 的失败语义。
    return buildRes;
  }

  const { discoverOhosTestArtifacts } = require('./hdc-runner') as typeof import('./hdc-runner');
  const discovery = discoverOhosTestArtifacts(opts.projectRoot, opts.moduleSrcPath, opts.moduleName, resolvedProduct);
  if (!discovery.signedPath || discovery.artifactValidation?.status !== 'valid') {
    const { describeOhosTestSignSkipDiagnosis } = require('./hdc-runner') as typeof import('./hdc-runner');
    const diagnosis = discovery.artifactValidation?.note ?? describeOhosTestSignSkipDiagnosis(discovery, buildRes) ?? '所选 product 未发现 ohosTest signed HAP，核对构建日志与产物路径';
    return { ...buildRes, executed: false, exitCode: 1,
      onDeviceFailureEvidence: { failedAt: 'hap_not_found', unsignedPresent: Boolean(discovery.unsignedPath),
        signSkipped: buildRes.signSkipped, signingConfigMissing: buildRes.signingConfigMissing,
        artifactValidation: discovery.artifactValidation },
      errors: [{ message: `失败阶段：hap_not_found；${diagnosis}` }],
      logExcerpt: `product=${resolvedProduct} buildMode=test\n${diagnosis}\n命令：${buildRes.command ?? '(未知)'}\n元数据：${buildRes.metaPath ?? '(无)'}\n原构建日志：${buildRes.logPath ?? '(无)'}\n${buildRes.logExcerpt}`,
    };
  }
  // 装机前诊断：版本降级 / 设备可用性（与 testing 侧 device-install-diag 共用逻辑）
  const installDiag = diagnoseInstallBlocking(opts.projectRoot, opts.sourceInstall);
  writeUtInstallDiagJson(
    opts.projectRoot,
    opts.feature,
    opts.phase,
    opts.frameworkRoot ?? inferRepoLayout(opts.projectRoot).frameworkRoot,
    installDiag,
    opts.reportDir,
  );
  if (installDiag.kind !== 'clear') {
    return {
      executed: false,
      exitCode: 1,
      durationMs: Date.now() - t0,
      logExcerpt:
        `[install-preflight blocked] kind=${installDiag.kind}\n${installDiag.details}`,
      logPath: buildRes.logPath,
      errors: [{ message: `失败阶段：install_preflight (${installDiag.kind})` }],
      installBlocking: installDiag,
      command: `${buildRes.command ?? 'ohosTest build'} + install_preflight`,
    };
  }

  // ② / ③ / ④：装机 + 执行 + 解析（封装在 hdc-runner，避免本文件臃肿）
  // 这里通过 require 动态导入，避免 hvigor-runner ↔ hdc-runner 之间形成 import 环。
  // eslint-disable-next-line @typescript-eslint/no-require-imports
  const { runOnDeviceUt } = require('./hdc-runner') as typeof import('./hdc-runner');
  // plan d7e4b2a9 t3③④：模块级签名诊断——同函数内直传，不跨阶段传输，防多 ohosTest 模块串诊断。
  // mainAppSignedPath 仅扫描磁盘、不核对来源（codex round5 P1）：不得断言"本轮/本环境
  // 已验证签名链路可用"，只作为"headless 全局不支持签名"这一归因不成立的弱证据，
  // 具体措辞见 describeOhosTestSignSkipDiagnosis。
  const mainAppDiscovery = discoverAppHapArtifacts(opts.projectRoot, resolvedProduct);
  const onDevice = runOnDeviceUt({
    projectRoot: opts.projectRoot,
    harnessRoot: opts.harnessRoot,
    frameworkRoot: opts.frameworkRoot,
    feature: opts.feature,
    reportDir: opts.reportDir,
    testClasses: opts.testClasses,
    sourceInstall: opts.sourceInstall,
    phase: opts.phase,
    srcModuleName: opts.moduleName,
    srcPath: opts.moduleSrcPath,
    buildProduct: resolvedProduct,
    skipEnvVar: opts.skipEnvVar, // 允许跟 build 用同一个 env 变量整体跳过
    signDiagnosis: buildOnDeviceSignDiagnosis(buildRes, mainAppDiscovery.signedPath),
  });

  // 把 onDevice 结果折叠进 HvigorRunResult，让上层报告看见完整链路日志。
  const combinedLog =
    `[stage 1: build]\n${buildRes.logExcerpt}\n\n` +
    `[stage 2: on-device]\n${onDevice.logExcerpt}`;
  const res: HvigorRunResult = {
    executed: onDevice.executed,
    toolMissing: onDevice.toolMissing,
    skippedByEnv: onDevice.skippedByEnv,
    exitCode: onDevice.aaTest?.exitCode ?? (onDevice.executed ? 1 : -1),
    durationMs: Date.now() - t0,
    logExcerpt: truncateLog(combinedLog).slice(-8000),
    logPath: onDevice.logPath ?? buildRes.logPath,
    errors: onDevice.errors.length ? onDevice.errors : (buildRes.errors ?? []),
    testResult: onDevice.report,
    onDeviceFailureEvidence: buildOnDeviceFailureEvidence(buildRes, onDevice),
    command: `${buildRes.command ?? 'ohosTest build'} + hdc install -r + hdc shell aa test`,
  };
  // 用 onDevice.failedAt 标注失败阶段：当 install 失败时仍属于真实执行链路异常，
  // 让 check-ut 把它当 BLOCKER FAIL 报；on_pass=有用例 fail 也是 FAIL。
  // 成功路径下 onDevice.report?.failed === 0 + executed=true，res.exitCode=0。
  res.errors = ensureFailedAtStageTag(res.errors, onDevice.failedAt);
  if (onDevice.report && onDevice.report.failed === 0 && onDevice.executed) {
    res.exitCode = 0;
  }
  return res;
}

/** @deprecated 使用 hdc-runner.probeDevices（统一隔离 cwd + hdcTargetPrefix）。 */
export { probeDevices } from './hdc-runner';
