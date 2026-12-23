// ============================================================================
// fan-out-scanner — 静态估算 in-scope 模块被其它模块 import 的 fan-out
// ============================================================================

import * as fs from 'fs';
import * as path from 'path';
import { readProjectStructure } from './project-structure';
import { parseScope } from './scope-parser';
import { SpecLoader } from './spec-loader';

function readInScopeModules(projectRoot: string, feature: string, frameworkRoot?: string): string[] {
  const loader = new SpecLoader(projectRoot, undefined, undefined, frameworkRoot);
  const prd = loader.loadFeatureDoc(projectRoot, feature, 'spec.md');
  if (!prd) return [];
  const { scope } = parseScope(prd);
  return scope?.in_scope_modules ?? [];
}

function resolvePackageImportToken(projectRoot: string, moduleName: string, packagePaths: string[]): string[] {
  const tokens: string[] = [moduleName];
  for (const packagePath of packagePaths) {
    const ohPkg = path.join(projectRoot, packagePath, 'oh-package.json5');
    if (fs.existsSync(ohPkg)) {
      try {
        const raw = fs.readFileSync(ohPkg, 'utf-8');
        const nameMatch = /"name"\s*:\s*"([^"]+)"/.exec(raw);
        if (nameMatch?.[1]) tokens.push(nameMatch[1]);
      } catch {
        /* ignore */
      }
    }
  }
  return [...new Set(tokens.map(t => t.trim()).filter(Boolean))];
}

function listEtsFiles(rootDir: string): string[] {
  const out: string[] = [];
  if (!fs.existsSync(rootDir)) return out;
  const stack = [rootDir];
  while (stack.length > 0) {
    const dir = stack.pop()!;
    for (const ent of fs.readdirSync(dir, { withFileTypes: true })) {
      const abs = path.join(dir, ent.name);
      if (ent.isDirectory()) {
        if (ent.name === 'node_modules' || ent.name === 'build' || ent.name === '.git') continue;
        stack.push(abs);
      } else if (ent.isFile() && ent.name.endsWith('.ets')) {
        out.push(abs);
      }
    }
  }
  return out;
}

function countImportReferences(content: string, tokens: string[]): number {
  let count = 0;
  for (const token of tokens) {
    const escaped = token.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
    const re = new RegExp(`(?:import|from)\\s+['"][^'"]*${escaped}[^'"]*['"]`, 'g');
    const matches = content.match(re);
    if (matches) count += matches.length;
  }
  return count;
}

/**
 * 返回 in-scope 模块的最大 fan-out（被其它 .ets 文件 import 的次数估计）。
 * 扫描工程的源码目录；包位置不明时仅用模块名匹配。估算只作探索深度的线索。
 */
export function computeMaxDependencyFanOut(
  projectRoot: string,
  feature: string,
  frameworkRoot?: string,
  inScopeOverride?: string[],
): number {
  const inScope = inScopeOverride ?? readInScopeModules(projectRoot, feature, frameworkRoot);
  if (inScope.length === 0) return 0;

  const structure = readProjectStructure(projectRoot, { frameworkRoot });
  const scanRoots = structure.sourceRoots.length ? structure.sourceRoots : [''];
  const allEts = scanRoots.flatMap(dir => listEtsFiles(path.join(projectRoot, dir)))
    .map(file => ({ file, owner: structure.ownerOf(path.relative(projectRoot, file).replace(/\\/g, '/'))?.package_path ?? '' }));
  let maxFanOut = 0;

  for (const moduleName of inScope) {
    const packages = structure.locate(moduleName);
    const tokens = resolvePackageImportToken(projectRoot, moduleName, packages);
    let moduleFanOut = 0;

    for (const { file, owner } of allEts) {
      if (packages.includes(owner)) continue;
      try {
        const content = fs.readFileSync(file, 'utf-8');
        moduleFanOut += countImportReferences(content, tokens);
      } catch {
        /* ignore unreadable */
      }
    }
    maxFanOut = Math.max(maxFanOut, moduleFanOut);
  }

  return maxFanOut;
}

/**
 * 估算 in-scope 模块源码行数（.ets 文件 LOC 之和，取最大单模块）。
 */
export function computeMaxInScopeModuleLoc(
  projectRoot: string,
  feature: string,
  frameworkRoot?: string,
  inScopeOverride?: string[],
): number {
  const inScope = inScopeOverride ?? readInScopeModules(projectRoot, feature, frameworkRoot);
  if (inScope.length === 0) return 0;

  const structure = readProjectStructure(projectRoot, { frameworkRoot });
  let maxLoc = 0;
  for (const moduleName of inScope) {
    const packages = structure.locate(moduleName);
    if (packages.length !== 1) continue; // Unknown, not zero lines: the other dimensions still decide.
    const etsFiles = listEtsFiles(path.join(projectRoot, packages[0]))
      .filter(file => structure.ownerOf(path.relative(projectRoot, file).replace(/\\/g, '/'))?.package_path === packages[0]);
    let loc = 0;
    for (const f of etsFiles) {
      try {
        loc += fs.readFileSync(f, 'utf-8').split(/\r?\n/).length;
      } catch {
        /* ignore */
      }
    }
    maxLoc = Math.max(maxLoc, loc);
  }
  return maxLoc;
}
