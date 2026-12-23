// ============================================================================
// Profile host 模块加载（根 harness 按 project_profile 动态 require）
// ============================================================================
// 约定：各 profile 在 `framework/profiles/<name>/harness/*.ts` 导出实现，
// 根目录 `check-coding` / `check-ut` / `check-testing` 只负责编排与 SSOT 读取，
// 不硬编码宿主路径、扩展名或工具链名词。
// ============================================================================

import * as fs from 'fs';
import * as path from 'path';
import type { GraphExtractor } from './graph-extractor/types';
import type { CheckContext, CheckResult } from './scripts/utils/types';

export type ProjectCompileContext = Pick<CheckContext, 'projectRoot' | 'frameworkRoot' | 'harnessRoot' | 'resolvedProfile'> & {
  feature?: string;
  reportDir?: string;
};

export interface ProjectCompileResult {
  checks: CheckResult[];
  execution?: {
    executed?: boolean;
    exitCode?: number;
    command?: string;
    logPath?: string;
    metaPath?: string;
    durationMs?: number;
  };
}

/** 源码里的一条实际引用。指向 SDK、第三方依赖等工程外内容的没有 targetFile。 */
export interface SourceImport {
  importedNames: string[];
  modulePath: string;
  lineNumber: number;
  /** 指向的工程内文件；文件不在但位置确定时，是它应在的位置。 */
  targetFile?: string;
  /** 没有找到目标文件；连位置也说不出时没有 targetFile。 */
  unresolved: boolean;
}

/** 平台对源码的读取：谁引用了哪个文件、一个包的出口在哪。逻辑层和许可由公共检查判断。 */
export interface SourceReferenceReader {
  /** 只返回本平台能分析的文件；没有返回的程序源码按没有核对处理。 */
  read(files: readonly string[]): Array<{ filePath: string; imports: SourceImport[] }>;
  entryFile(module: { name: string; package_path: string }): string;
}

/** ArkTS / 其它宿主下由 profile 贡献的源码后缀列表（不含点也可，调用方 normalize） */
export type ProfileCodingHost = {
  readonly sourceFileSuffixes: readonly string[];
  /** Whether the author-window bytes are a rebuildable generated source. */
  isRebuildableSourceWrite?(projectRoot: string, file: string, postSha256: string): boolean;
  runStructureChecks(ctx: CheckContext, analyses: unknown[]): CheckResult[];
  runTraceabilityChecks(ctx: CheckContext): CheckResult[];
  /** 真实编译闭环（工具链与失败归因文案由 profile 承担；根 check-coding 仅编排） */
  checkCodingCompile(ctx: CheckContext): CheckResult[];
  /** 工程级构建与恢复；独立调用必须传宿主报告目录，不依赖 Feature 契约。 */
  compileProject?(ctx: ProjectCompileContext): ProjectCompileResult;
  /** 本平台的引用读取；未实现时公共检查按 TS/JS/ArkTS 的通用语法读取。 */
  openSourceReferences?(projectRoot: string): SourceReferenceReader;
  /** Existing profile architecture/export predicates with actual files, without Feature identity. */
  checkProjectArchitecture?(ctx: ProjectCompileContext & { files: string[]; phaseRule: CheckContext['phaseRule'] }): CheckResult[];
  /**
   * 未实现 = 宿主无 lint 工具链声明——exit 侧呈现 MAJOR WARN 可见缺项，不阻断闭环。
   */
  checkCodingLint?(ctx: CheckContext): CheckResult[] | Promise<CheckResult[]>;
};

// UtHostSuggestionPaths / getUtSuggestionPaths 已退役（plan f4c8d2b7 t5）：
// 模板路径统一解析自 profiles/<profile>/skills/skill-assets.yaml（见 utils/ut-template-paths.ts），
// 不再由各 profile host impl 维护平行硬编码路径表。

export type UtFileEntry = { path: string; content: string };

export type UtFilePartition = {
  all: UtFileEntry[];
  scoped: UtFileEntry[];
  scopeSources: string[];
  scopeDiagnostics?: string[];
};

export type UtHostImpl = {
  loadUtFiles(ctx: CheckContext): UtFileEntry[];
  /** 可选：将全量 UT 文件分区为 all（编译/注册）与 scoped（追溯/命名） */
  partitionUtFiles?(ctx: CheckContext, allUtFiles: UtFileEntry[]): UtFilePartition;
  checkUtFileNaming(
    ctx: CheckContext,
    utFiles: Array<{ path: string }>,
  ): CheckResult[];
  checkUtFrameworkImport(
    ctx: CheckContext,
    utFiles: Array<{ path: string; content: string }>,
  ): CheckResult[];
  checkUtTscCompiles(
    ctx: CheckContext,
    utFiles: Array<{ path: string; content: string }>,
  ): CheckResult[];
  checkUtHvigorBuild(
    ctx: CheckContext,
    scopedUtFiles?: Array<{ path: string }>,
    /** 基线新增（本 feature 责任域）的 scoped UT 文件；用于编译顺序：feature 归属模块优先 */
    featureNewUtFiles?: Array<{ path: string }>,
    /** plan 5e1c7a93 D1：同次 check-ut 调用内共享的 ohosTest 出包结果（调用方按次创建） */
    builds?: Map<string, unknown>,
    partition?: Pick<UtFilePartition, 'scopeSources' | 'scopeDiagnostics'>,
  ): CheckResult[];
  checkUtHvigorTest(
    ctx: CheckContext,
    scopedUtFiles?: Array<{ path: string }>,
    /** 本 feature 责任域用例（含文件路径，供推导 module::test 身份；target 失败永不豁免） */
    targetCases?: Array<{ path: string; test: string }>,
    /** plan 5e1c7a93 D1：build 阶段出的包；缺席即走 runHvigorTest 内建出包，行为逐字不变 */
    builds?: Map<string, unknown>,
    partition?: Pick<UtFilePartition, 'scopeSources' | 'scopeDiagnostics'>,
  ): CheckResult[] | Promise<CheckResult[]>;
  checkTestRegistration(
    ctx: CheckContext,
    utFiles: Array<{ path: string }>,
  ): CheckResult[];
  isSuiteEntryShim(content: string): boolean;
  /** 可选：profile 额外扫描 harnessRoot 下宿主测试产物（如 ohosTest / *.test.ets） */
  collectHarnessPollutionExtras?(ctx: CheckContext): string[];
};

/**
 * What a platform establishes from its own build files (`project-structure`, optional). Paths are project-relative.
 * `modules` are packages with a formal identity, `sourceRoots` directories worth observing; neither grants a write.
 * A declaration that exists but cannot be read must throw, not answer empty.
 */
export type ProjectStructureProvider = (projectRoot: string) => {
  modules: Array<{ name: string; package_path: string }>;
  sourceRoots: string[];
};

/** Optional beside it, `scanSourceDirectories`: every directory that physically holds this platform's source, declared or not. */
export type SourceDirectoryScan = (projectRoot: string) => string[];

export type UtSourceRootResolver = (
  projectRoot: string,
  modules: ReadonlyArray<{ name: string; package_path: string }>,
) => string[];

/**
 * Best-effort 加载 `profiles/<profile>/harness/<baseName>`（无扩展名，与 Node 解析一致）。
 * 失败返回 null；最近一次 require 错误可通过 getLastProfileHarnessLoadError 读取，
 * 并向 stderr 输出一行诊断（由调用方决定 FAIL / SKIP 语义）。
 */
let lastProfileHarnessLoadError: string | undefined;

export function getLastProfileHarnessLoadError(): string | undefined {
  return lastProfileHarnessLoadError;
}

export function tryLoadProfileHarnessModule<T>(profileDir: string, baseName: string): T | null {
  try {
    lastProfileHarnessLoadError = undefined;
    // eslint-disable-next-line @typescript-eslint/no-require-imports
    return require(path.join(profileDir, 'harness', baseName)) as T;
  } catch (err) {
    const message = err instanceof Error ? err.message : String(err);
    lastProfileHarnessLoadError = message;
    process.stderr.write(`[profile-host-loader] require failed: ${baseName}: ${message}\n`);
    return null;
  }
}

/** A profile without this module answers undefined; one that ships it but cannot load it answers null. */
export function tryLoadOptionalProfileHarnessModule<T>(profileDir: string, baseName: string): T | null | undefined {
  // Loaded by its real path: Node remembers what a linked framework directory pointed at, even after it is replaced.
  return ['.ts', '.js'].some(ext => fs.existsSync(path.join(profileDir, 'harness', baseName + ext)))
    ? tryLoadProfileHarnessModule<T>(fs.realpathSync(profileDir), baseName) : undefined;
}

export function tryLoadProfileCodingHost(profileDir: string): ProfileCodingHost | null {
  const m = tryLoadProfileHarnessModule<{ profileCodingHost?: ProfileCodingHost }>(
    profileDir,
    'coding-host-rules',
  );
  const h = m?.profileCodingHost;
  if (!h || !Array.isArray(h.sourceFileSuffixes)) return null;
  if (
    typeof h.runStructureChecks !== 'function' ||
    typeof h.runTraceabilityChecks !== 'function' ||
    typeof h.checkCodingCompile !== 'function'
  ) {
    return null;
  }
  return h;
}

export function tryLoadUtHostImpl(profileDir: string): UtHostImpl | null {
  const m = tryLoadProfileHarnessModule<{ utHostImpl?: UtHostImpl }>(profileDir, 'ut-host-impl');
  const u = m?.utHostImpl;
  if (!u) return null;
  const keys: (keyof UtHostImpl)[] = [
    'loadUtFiles',
    'checkUtFileNaming',
    'checkUtFrameworkImport',
    'checkUtTscCompiles',
    'checkUtHvigorBuild',
    'checkUtHvigorTest',
    'checkTestRegistration',
    'isSuiteEntryShim',
  ];
  for (const k of keys) {
    if (typeof u[k] !== 'function') return null;
  }
  return u;
}

type GraphExtractorModule = {
  graphExtractor?: GraphExtractor;
  hmosGraphExtractor?: GraphExtractor;
};

function pickGraphExtractor(m: GraphExtractorModule | null): GraphExtractor | null {
  const g = m?.graphExtractor ?? m?.hmosGraphExtractor;
  if (!g || typeof g.extractModule !== 'function' || typeof g.profileId !== 'string') {
    return null;
  }
  return g;
}

/** Code Graph 派生层抽取（profile host impl，不经 capability registry） */
export function tryLoadGraphExtractor(profileDir: string): GraphExtractor | null {
  for (const baseName of ['graph-extractor', 'hmos-graph-extractor'] as const) {
    const g = pickGraphExtractor(
      tryLoadProfileHarnessModule<GraphExtractorModule>(profileDir, baseName),
    );
    if (g) return g;
  }
  return null;
}

/** git diff 业务源码过滤：测试工作区路径排除（正则作用于正斜杠路径） */
export function tryLoadDiffExcludeTestPathRegexes(profileDir: string): RegExp[] | null {
  const m = tryLoadProfileHarnessModule<{ diffExcludeTestPathRegexes?: RegExp[] }>(
    profileDir,
    'profile-path-conventions',
  );
  const rx = m?.diffExcludeTestPathRegexes;
  if (!Array.isArray(rx) || !rx.every(r => r instanceof RegExp)) return null;
  return rx;
}

/** Profile-owned UT path convention used by the phase write-owner resolver. */
export function tryLoadUtSourceRootResolver(profileDir: string): UtSourceRootResolver | null {
  const m = tryLoadProfileHarnessModule<{ resolveUtSourceRoots?: UtSourceRootResolver }>(
    profileDir,
    'profile-path-conventions',
  );
  return typeof m?.resolveUtSourceRoots === 'function' ? m.resolveUtSourceRoots : null;
}
