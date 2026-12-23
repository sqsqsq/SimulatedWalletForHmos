import * as crypto from 'crypto';
import * as fs from 'fs';
import * as path from 'path';
import { sha256File, stableStringify } from './evidence-bytes';
import { isWithin, readProjectStructure } from './project-structure';

/** 目录级排除（结构扫描与 inventory 走树共用；命中即整棵剪枝） */
export const EXCLUDED_DIR_NAMES = new Set([
  'node_modules', 'oh_modules', '.git', '.hvigor', '.idea', '.preview', '.claude',
  '.cursor', 'build', 'dist', 'out', 'framework', 'doc', 'hvigor', 'scratch',
  'reports', '.hylyre', '.agents',
]);

/** src 下的测试子树（产品 inventory 排除；t3 行为开关扫描同口径） */
const TEST_SUBTREE = /(?:^|\/)src\/(?:ohosTest|test|tests|mock)(?:\/|$)/;

function toPosix(p: string): string {
  return p.split(path.sep).join('/');
}

export interface InventoryFile {
  path: string;
  sha256: string;
}

export interface SourceInventory {
  roots: string[];
  files: InventoryFile[];
  file_count: number;
  aggregate_sha256: string;
}

/** 扫描用的源码目录：工程结构认定的，加上构建声明漏掉、但实际放着平台源码的。后者只扫描，不算构建输入，也不放开写入。 */
export function scannedSourceRoots(projectRoot: string): string[] {
  const structure = readProjectStructure(projectRoot);
  const roots = [...structure.sourceRoots, ...structure.undeclared()];
  return roots.filter(rel => !roots.some(root => root !== rel && isWithin(rel, root)));
}

/** 走单个源码目录（排除测试子树），返回项目根相对文件清单。目录可以是包，也可以是平铺工程的 src。 */
export function collectProductSourceFiles(projectRoot: string, rootRel: string): string[] {
  const out: string[] = [];
  const walk = (dirAbs: string): void => {
    let entries: fs.Dirent[];
    try {
      entries = fs.readdirSync(dirAbs, { withFileTypes: true });
    } catch {
      return;
    }
    for (const ent of entries) {
      const childAbs = path.join(dirAbs, ent.name);
      const rel = toPosix(path.relative(projectRoot, childAbs));
      if (TEST_SUBTREE.test(rel)) continue;
      if (ent.isDirectory()) {
        if (!EXCLUDED_DIR_NAMES.has(ent.name)) walk(childAbs);
      } else if (ent.isFile()) out.push(rel);
    }
  };
  walk(path.join(projectRoot, rootRel));
  return out.sort();
}

/**
 * 构建产品源码 inventory。fail-safe②：expectProductSources 且清单为空 → throw
 * （不对空集生成合法 aggregate——空集 hash 会让"根本没扫到东西"看起来像"零文件合法快照"）。
 */
export function buildSourceInventory(
  projectRoot: string,
  opts: { expectProductSources: boolean; roots?: string[] },
): SourceInventory {
  const roots = opts.roots ?? scannedSourceRoots(projectRoot);
  const files: InventoryFile[] = [];
  for (const root of roots) {
    for (const rel of collectProductSourceFiles(projectRoot, root)) {
      const hash = sha256File(path.join(projectRoot, rel));
      if (hash) files.push({ path: rel, sha256: hash });
    }
  }
  files.sort((a, b) => a.path.localeCompare(b.path));
  if (opts.expectProductSources && files.length === 0) {
    throw new Error(
      '[closure-attestation] 产品源码 inventory 为空但项目类型预期有产品源码——root discovery 失败即 fail-closed，不生成空集快照。',
    );
  }
  const aggregate = crypto
    .createHash('sha256')
    .update(stableStringify(files), 'utf-8')
    .digest('hex');
  return { roots, files, file_count: files.length, aggregate_sha256: aggregate };
}
