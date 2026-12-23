// 实际实现域与原需求范围共享判定。文件/模块预测只作线索；写入归属由阶段观察负责。
import * as fs from 'fs';
import * as path from 'path';
import { createHash } from 'crypto';
import { resolveProbeFrameworkRoot } from '../../repo-layout';
import { loadFrameworkConfig } from '../../config';
import { isWithin, readProjectStructure, type ProjectStructure } from './project-structure';
import { diffChangedFilesWithStatus, readFileAtRef, type StatusDiffEntry } from './git-diff';
import { parseScope, type StatedModules } from './scope-parser';
import { isInsideProjectRoot, validateProjectRelativePath } from './project-relative-path';
import type { ContractsSpec, ContextFileEntry, FeatureSpec } from './types';
import type { ResolvedPhaseInputs } from './capability-resolution';

// --------------------------------------------------------------------------
// 层级前缀与分类
// --------------------------------------------------------------------------

/** 观察产品变化的目录前缀（含尾随 "/"），来自工程结构；只用于分类，不表示可写。 */
export function sourceDirPrefixes(projectRoot: string): string[] {
  return readProjectStructure(projectRoot).sourceRoots.map(toDirPrefix);
}

export function isUnderLayerDir(relPath: string, prefixes: string[]): boolean {
  const normalized = relPath.replace(/\\/g, '/');
  return prefixes.some(prefix => normalized.startsWith(prefix));
}

export interface DiffScopeClassification {
  /** 层目录下且不在任何 in_scope 模块前缀内（越界） */
  violations: string[];
  /** 层目录下且命中 in_scope 模块前缀 */
  inScopeHits: string[];
  /** 不在任何层目录下（框架性/文档等中性变更） */
  neutralCount: number;
}

export function classifyChangedFiles(
  files: string[],
  allowedPrefixes: string[],
  layerPrefixes: string[],
): DiffScopeClassification {
  const violations: string[] = [];
  const inScopeHits: string[] = [];
  let neutralCount = 0;
  for (const file of files) {
    const normalized = file.replace(/\\/g, '/');
    if (!isUnderLayerDir(normalized, layerPrefixes)) {
      neutralCount++;
      continue;
    }
    const hit = allowedPrefixes.find(p => normalized.startsWith(p));
    if (hit) inScopeHits.push(normalized);
    else violations.push(normalized);
  }
  return { violations, inScopeHits, neutralCount };
}

// --------------------------------------------------------------------------
// 模块名 → 路径前缀解析（施工范围与责任边界共享）
// --------------------------------------------------------------------------

/** 规范化为目录前缀：正斜杠 + 恰一个尾随 "/" */
function toDirPrefix(p: string): string {
  return p.replace(/\\/g, '/').replace(/\/+$/, '') + '/';
}

export interface ModulePrefixResolution {
  /** 已解析出的 in_scope 模块目录前缀（正斜杠、含尾随 /） */
  allowedPrefixes: string[];
  /** 找不到或同名多处、无法唯一定位的模块名（fail-closed 判定的证据） */
  unmapped: string[];
  /** moduleName → 目录前缀（已解析成功的模块） */
  prefixByModule: Map<string, string>;
  /** 没有采用的声明及原因 */
  diagnostics: string[];
}

/**
 * 把模块名解析为目录前缀。位置以工程结构为准（见 project-structure）；`contractsModules` 只作线索：
 * 可在同名包里指明一个，或给出尚未创建的新模块，不能改写已有包的位置。
 * 解析不到唯一位置 → 计入 unmapped，由调用方按 fail-closed 语义处置。
 */
export function resolveModulePathPrefixes(
  projectRoot: string,
  moduleNames: string[],
  contractsModules?: Array<{ name?: string; package_path?: string }>,
): ModulePrefixResolution {
  const structure = readProjectStructure(projectRoot, { hints: contractsModules });
  const prefixByModule = new Map<string, string>();
  const unmapped: string[] = [];
  for (const name of moduleNames) {
    const found = structure.locate(name);
    if (found.length === 1) prefixByModule.set(name, toDirPrefix(found[0]));
    else unmapped.push(name);
  }
  return { allowedPrefixes: [...new Set(prefixByModule.values())], unmapped, prefixByModule, diagnostics: structure.diagnostics };
}

/** Project source domains are not the predicted set of modules for one implementation. */
export function projectImplementationModules(projectRoot: string,
  hints: Array<{ name?: string; package_path?: string }> = []): Array<{ name: string; package_path: string }> {
  return readProjectStructure(projectRoot, { hints }).modules;
}

/**
 * Only a Scope in the original request is an explicit machine-readable restriction. A name it lists that does not
 * resolve to one package stays unmapped; it never falls back to the whole project.
 */
export function resolveImplementationScope(projectRoot: string, feature: string,
  hints: Array<{ name?: string; package_path?: string }> = [], runId?: string, originalRequirement?: string) {
  const structure = readProjectStructure(projectRoot, { hints });
  const { collectCurrentRequirementText } = require('./request-intake') as typeof import('./request-intake');
  const requirement = originalRequirement ?? collectCurrentRequirementText(projectRoot, feature,
    loadFrameworkConfig(projectRoot).paths?.features_dir ?? 'doc/features', runId);
  const explicit = requestedScope(requirement);
  return { ...limitToScope(structure, explicit), modules: structure.modules,
    sourceRoots: structure.sourceRoots, diagnostics: structure.diagnostics, explicit, requirement };
}

/** The modules an original request limits itself to. A declaration that is incomplete or unreadable still limits. */
export function requestedScope(requirement: string): StatedModules | null {
  return parseScope(requirement).stated ?? null;
}

/** The part of the project a request leaves open. A package nested in a chosen one belongs to itself. */
export function limitToScope(structure: ProjectStructure, explicit: StatedModules | null) {
  const { in_scope_modules: only, out_of_scope_modules: ruledOut }: StatedModules = explicit ?? { out_of_scope_modules: [] };
  const packages = structure.modules.map(module => module.package_path);
  const inside = (file: string, roots: readonly string[]): boolean => roots.some(root => isWithin(file, root));
  const excluded = ruledOut.flatMap(name => structure.locate(name));
  // The names that decide what may change need a place: the listed modules, or the exclusions when nothing else is written.
  const unmapped = only ? only.filter(name => structure.locate(name).length !== 1) : ruledOut.filter(name => !structure.locate(name).length);
  /** Only what is chosen is open. Otherwise everything is, except what is ruled out. */
  const bounded = !!only || unmapped.length > 0;
  const chosen = only ? [...new Set(only.filter(name => !unmapped.includes(name)).flatMap(name => structure.locate(name)))].filter(rel => !excluded.includes(rel))
    : bounded ? [] : [...packages,
      // Source that no package holds is still this project's: a flat layout has nothing else.
      ...structure.sourceRoots.filter(root => !packages.some(rel => isWithin(rel, root)))].filter(rel => !inside(rel, excluded));
  const closed = [...new Set([...excluded.filter(rel => !chosen.some(root => isWithin(root, rel))),
    ...packages.filter(rel => !chosen.includes(rel) && inside(rel, chosen))])];
  return { unmapped, bounded, allowedPrefixes: chosen.map(toDirPrefix), excludedPrefixes: closed.map(toDirPrefix),
    allows: (file: string): boolean => (!bounded || inside(file, chosen)) && !inside(file, closed) };
}

/** Default to HEAD against current bytes; the frozen run start is a historical reference. */
export function readCurrentImplementationDiff(projectRoot: string, runId?: string) {
  const { resolveHarnessDiffBaseRef } = require('./phase-state') as typeof import('./phase-state');
  return diffChangedFilesWithStatus({ projectRoot, baseRef: (!runId ? resolveHarnessDiffBaseRef() : undefined) ?? 'HEAD' });
}

/** Review material comes from the requirement's signed references and actual resolver dependencies. */
export function implementationPathSelector(projectRoot: string, contracts?: Pick<ContractsSpec, 'files' | 'modules'>,
  resolvedInputs?: ResolvedPhaseInputs, modules: readonly { package_path?: string }[] = contracts?.modules ?? []): (file: string) => boolean {
  const rel = (file: string) => path.relative(projectRoot, path.resolve(projectRoot, file)).replace(/\\/g, '/');
  const bound = Object.values(resolvedInputs?.values ?? {}).flatMap(input => input.state === 'resolved'
    && input.binding.source.kind === 'derive' && ['derive.codebase', 'derive.test-targets'].includes(input.binding.source.provider_id)
    ? input.binding.dependencies.filter(dep => dep.role === 'derive' && isInsideProjectRoot(projectRoot, dep.path)).map(dep => rel(dep.path)) : []);
  const files = new Set([...(contracts?.files ?? []).map(rel), ...bound]);
  const modulePrefixes = modules.flatMap(module => module.package_path ? [toDirPrefix(rel(module.package_path))] : []);
  return file => files.size > 0 ? files.has(rel(file)) : isUnderLayerDir(rel(file), modulePrefixes);
}

export function coveredReviewPaths(report: string, candidates: readonly string[]): string[] {
  const { getSectionContent } = require('./markdown-parser') as typeof import('./markdown-parser');
  const scope = (getSectionContent(report, '审查范围') ?? '').replace(/\\/g, '/');
  return candidates.filter(file => {
    const escaped = file.replace(/\\/g, '/').replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
    return new RegExp(`(?<![\\w./-])(?:\\./)?${escaped}(?![\\w./-])`).test(scope);
  });
}

/** Files explicitly used by the typed design or named in this feature's review coverage. */
export function implementationReviewReferences(projectRoot: string, feature: string, options: {
  frameworkRoot?: string; resolvedInputs?: ResolvedPhaseInputs; featureSpec?: Pick<FeatureSpec, 'feature' | 'referenceClosure'>;
} = {}): string[] {
  if (options.featureSpec && options.featureSpec.feature !== feature) throw new Error('review reference feature subject mismatch');
  const { SpecLoader } = require('./spec-loader') as typeof import('./spec-loader');
  const { resolveFeatureArtifact } = require('../../config') as typeof import('../../config');
  const { getSectionContent } = require('./markdown-parser') as typeof import('./markdown-parser');
  const reportFile = resolveFeatureArtifact(projectRoot, feature, 'review-report.md').actualPath;
  const spec = options.featureSpec ?? new SpecLoader(projectRoot, undefined, undefined,
    options.frameworkRoot ?? resolveProbeFrameworkRoot(projectRoot)).loadFeatureSpec(feature, options.resolvedInputs);
  const references = new Set(spec.referenceClosure?.references.map(reference => reference.path) ?? []);
  try {
    const report = fs.readFileSync(reportFile, 'utf8');
    const coverage = getSectionContent(report, '审查范围') ?? '';
    for (const token of coverage.match(/`[^`\r\n]+`|[^\s,;:，。；、：|<>(){}"'`]+/g) ?? []) {
      const file = token.replace(/^`|`$/g, '').replace(/\\/g, '/');
      if (!file.includes('/') || !path.posix.extname(file)) continue;
      try {
        const relative = path.posix.normalize(validateProjectRelativePath(projectRoot, file, 'review reference'));
        const absolute = path.resolve(projectRoot, relative);
        const stat = fs.statSync(absolute, { throwIfNoEntry: false });
        if (!stat || stat.isFile() && isInsideProjectRoot(fs.realpathSync(projectRoot), fs.realpathSync(absolute))) references.add(relative);
      } catch { /* Unusable text references are not source bindings. */ }
    }
  } catch { /* Existing report and input readers still diagnose missing review evidence. */ }
  return [...references].sort();
}

export function reviewCoverageDisclosure(projectRoot: string, reviewedPaths: readonly string[], reviewReport?: string): string {
  const diff = diffChangedFilesWithStatus({ projectRoot, baseRef: 'HEAD' });
  const reviewed = new Set(reviewedPaths.map(file => path.relative(projectRoot, path.resolve(projectRoot, file)).replace(/\\/g, '/')));
  const changed = [...new Set(diff.entries.flatMap(entry => [entry.path, ...(entry.oldPath ? [entry.oldPath] : [])]))];
  if (reviewReport) for (const file of coveredReviewPaths(reviewReport, changed)) reviewed.add(file);
  const pending = changed.filter(file => !reviewed.has(file)).sort();
  return '未纳入本次 review 的工作区改动：' + (!diff.executed ? '路径未取得' : pending.length ? pending.join('、') : '无');
}

/** Actual changed files plus existing planning references; never persisted as another inventory. */
export function implementationFiles(projectRoot: string, _feature: string, contracts?: Pick<ContractsSpec, 'files' | 'modules'>,
  runId?: string, changes?: readonly StatusDiffEntry[] | null, reviewReferences: readonly string[] = []): string[] {
  const explicitReview = changes !== undefined;
  if (changes === undefined) changes = readCurrentImplementationDiff(projectRoot, runId).entries;
  const inScope = implementationPathSelector(projectRoot, contracts);
  const reviewRefs = new Set(reviewReferences);
  const modules = implementationPathSelector(projectRoot, undefined, undefined, contracts?.modules);
  const fallback = !contracts?.files?.length && !contracts?.modules?.length ? sourceDirPrefixes(projectRoot) : [];
  const relevant = (file: string) => explicitReview || inScope(file) || reviewRefs.has(file) || modules(file) || isUnderLayerDir(file, fallback);

  const files = new Set(contracts?.files ?? []);
  for (const entry of changes ?? []) {
    if (relevant(entry.path) || entry.oldPath && relevant(entry.oldPath)) files.add(entry.path);
  }
  return [...files].map(file => validateProjectRelativePath(projectRoot, file, 'implementation input'))
    .filter(file => fs.existsSync(path.join(projectRoot, file)) && fs.statSync(path.join(projectRoot, file)).isFile()).sort();
}

export interface ImplementationReviewChanges {
  entries: StatusDiffEntry[];
  contextFiles: ContextFileEntry[];
  preimages: Array<{ status: 'D' | 'R'; path: string; target?: string; sha256: string | null }>;
}

/** The presentation and identity use one observed diff and one read of each preimage. */
export function readImplementationReviewChanges(projectRoot: string, feature: string, options: {
  runId?: string; frameworkRoot?: string; resolvedInputs?: ResolvedPhaseInputs;
  modules?: Array<{ name?: string; package_path?: string }>; preimagesOnly?: boolean;
} = {}): ImplementationReviewChanges | null {
  try {
    const diff = readCurrentImplementationDiff(projectRoot, options.runId);
    if (!diff.executed || !diff.baseSha) return null;
    const candidates = options.preimagesOnly ? diff.entries.filter(entry => entry.status === 'D' || entry.status === 'R') : diff.entries;
    const { decodeTextFile, SpecLoader } = require('./spec-loader') as typeof import('./spec-loader');
    const frameworkRoot = options.frameworkRoot ?? resolveProbeFrameworkRoot(projectRoot);
    const featureSpec = new SpecLoader(projectRoot, undefined, undefined, frameworkRoot).loadFeatureSpec(feature, options.resolvedInputs);
    const contracts = featureSpec.contracts;
    const modules = options.modules ?? contracts?.modules ?? [];
    const inScope = implementationPathSelector(projectRoot, contracts, options.resolvedInputs, modules);
    const references = new Set(implementationReviewReferences(projectRoot, feature, { featureSpec }));
    const moduleChanges = implementationPathSelector(projectRoot, undefined, undefined, modules);
    const legacyPrefixes = !contracts?.files?.length && !modules.length ? sourceDirPrefixes(projectRoot) : [];
    const scopedHistory = !options.runId && diff.baseRef !== 'HEAD';
    const used = (file: string) => inScope(file) || references.has(file) || isUnderLayerDir(file, legacyPrefixes)
      || scopedHistory && moduleChanges(file);
    const entries = candidates.filter(entry => used(entry.path) || !!entry.oldPath && used(entry.oldPath));
    const preimages: ImplementationReviewChanges['preimages'] = [];
    const contextFiles: ContextFileEntry[] = [];
    const root = fs.realpathSync(projectRoot);
    if (!options.preimagesOnly) {
      const nearby = candidates.filter(entry => !used(entry.path) && moduleChanges(entry.path)).map(entry => entry.path);
      if (nearby.length) contextFiles.push({ label: '(implementation review candidates)', content:
        '合同模块内还有这些差异。核查实际调用、注册或共享输入，仅把本次实际采用的文件写入审查范围：\n' + nearby.join('\n') });
    }
    if (entries.length && !options.preimagesOnly) contextFiles.push({ label: '(actual implementation changes)', kind: 'text',
      content: '逐项核对当前实现、验收条件和实际调用方。\n'
        + entries.map(entry => entry.status + ': ' + (entry.oldPath ? entry.oldPath + ' -> ' : '') + entry.path).join('\n') });
    for (const entry of entries) {
      const prior = entry.status === 'D' ? entry.path : entry.oldPath;
      if (prior) {
        const bytes = readFileAtRef(projectRoot, diff.baseSha, prior);
        if (entry.status === 'D' || entry.status === 'R') preimages.push({ status: entry.status, path: prior,
          ...(entry.status === 'R' ? { target: entry.path } : {}), sha256: bytes ? createHash('sha256').update(bytes).digest('hex') : null });
        if (!options.preimagesOnly) contextFiles.push({ label: '(before ' + diff.baseSha + ') ' + prior, kind: 'text',
          content: (bytes && decodeTextFile(bytes)) ?? (bytes ? '二进制旧原件，按此 Git 基线和路径核对。' : '基线旧原件不可读取，保留证据缺口。') });
      }
      if (entry.status === 'D' || options.preimagesOnly) continue;
      const abs = path.resolve(projectRoot, entry.path);
      try {
        if (!isInsideProjectRoot(projectRoot, abs) || !isInsideProjectRoot(root, fs.realpathSync(abs))) throw new Error('source leaves project');
        const content = decodeTextFile(fs.readFileSync(abs));
        if (content === null) contextFiles.push({ label: entry.path, kind: 'path', content: '实际变更的二进制原件' });
        else contextFiles.push({ label: entry.path, content, references: ['本轮实际变更'] });
      } catch {
        contextFiles.push({ label: '(implementation evidence gap)', content: entry.path + '：本轮实际变更原件不可读取。' });
      }
    }
    return { entries, contextFiles, preimages };
  } catch { return null; }
}

export function readImplementationChangeContext(projectRoot: string, feature: string, runId?: string, modules: Array<{ name?: string; package_path?: string }> = []): ContextFileEntry[] | null {
  return readImplementationReviewChanges(projectRoot, feature, { runId, modules })?.contextFiles ?? null;
}

export function implementationChangeContext(projectRoot: string, feature: string, runId?: string, modules: Array<{ name?: string; package_path?: string }> = []): ContextFileEntry[] {
  return readImplementationChangeContext(projectRoot, feature, runId, modules) ?? [];
}
