// ============================================================================
// HAR 导出入口路径解析（hmos-app / Harmony HAR）
// ============================================================================
// 由 check-coding.ts 的 har_index_export 规则按 profile 动态加载。
// ============================================================================

import * as fs from 'fs';
import * as path from 'path';

/** SDK 点分命名空间不是可声明的 ohpm vendor scope；架构和构建归因共用。 */
export const SDK_RESERVED_SCOPE = /^@(?:ohos|kit|system|arkts)(?:\.|$)/i;

function readFileIfExists(filePath: string): string | null {
  if (!fs.existsSync(filePath)) return null;
  return fs.readFileSync(filePath, 'utf-8');
}

export function parseJson5(content: string): unknown {
  let stripped = content.replace(/^\s*\/\/.*$/gm, '');
  stripped = stripped.replace(/([^"':])\s*\/\/.*$/gm, '$1');
  stripped = stripped.replace(/\/\*[\s\S]*?\*\//g, '');
  stripped = stripped.replace(/,(\s*[}\]])/g, '$1');
  return JSON.parse(stripped);
}

/** hmos-app library format：HAR（静态）与 HSP（动态）在 harness 语义下等价。 */
export function isLibraryFormat(format?: string): boolean {
  if (!format) return false;
  const normalized = format.trim().toUpperCase();
  return normalized === 'HAR' || normalized === 'HSP';
}

export function normalizeRelativePath(relPath: string): string {
  return relPath
    .replace(/\\/g, '/')
    .replace(/^\.\/+/, '')
    .replace(/^\/+/, '')
    .replace(/\/+$/, '');
}

/**
 * 当前文件的 .ets 无扩展名 basename 是否与 cross_module_exports_file 的 stem 一致（大小写不敏感）。
 */
export function isCrossModuleExportFileStem(
  fileStem: string,
  crossModuleExportsFile: string,
): boolean {
  const exportStem = path.parse(crossModuleExportsFile).name;
  if (!exportStem) return false;
  return fileStem.toLowerCase() === exportStem.toLowerCase();
}

export function readOhPackageField(
  projectRoot: string,
  packagePath: string,
  field: 'main' | 'name',
): string | null {
  const ohPackagePath = path.join(projectRoot, normalizeRelativePath(packagePath), 'oh-package.json5');
  const ohPackageContent = readFileIfExists(ohPackagePath);
  if (!ohPackageContent) return null;
  try {
    const ohPkg = parseJson5(ohPackageContent) as Record<string, unknown>;
    const value = ohPkg[field];
    return typeof value === 'string' ? value.trim() : null;
  } catch {
    return null;
  }
}

export interface HarExportEntryResolution {
  relPath: string;
  source: 'oh-package.json5 main' | 'framework.config fallback';
  warning?: string;
  error?: string;
}

function resolveFallbackEntryPath(
  projectRoot: string,
  packagePath: string,
  indexFileName: string,
  read?: (relativePath: string) => string | null,
): string {
  const candidates = [
    `${packagePath}/${indexFileName}`,
    `${packagePath}/src/main/ets/${indexFileName}`,
  ];
  for (const relPath of candidates) {
    if (read ? read(relPath) !== null : fs.existsSync(path.join(projectRoot, relPath))) {
      return relPath;
    }
  }
  return candidates[0];
}

/** 项目没有约定跨模块出口时，鸿蒙库模块的缺省出口文件名。 */
export const DEFAULT_EXPORTS_FILE = 'index.ets';

/** `exportsFile` 是项目约定的出口文件名；没有约定时以 oh-package.json5 的 main 为准，不再要求它叫什么。 */
export function resolveHarExportEntryPath(
  projectRoot: string,
  mod: Pick<{ name: string; package_path: string }, 'name' | 'package_path'>,
  exportsFile: string | undefined,
  read?: (relativePath: string) => string | null,
): HarExportEntryResolution {
  const indexFileName = exportsFile ?? DEFAULT_EXPORTS_FILE;
  const packagePath = normalizeRelativePath(mod.package_path);
  const ohPackagePath = path.join(projectRoot, packagePath, 'oh-package.json5');
  const ohPackageContent = read ? read(`${packagePath}/oh-package.json5`) : readFileIfExists(ohPackagePath);

  if (ohPackageContent) {
    try {
      const ohPkg = parseJson5(ohPackageContent) as Record<string, unknown>;
      const main = typeof ohPkg.main === 'string' ? ohPkg.main.trim() : '';
      if (main) {
        const normalizedMain = normalizeRelativePath(main);
        const mainStem = path.parse(path.posix.basename(normalizedMain)).name;
        if (exportsFile && !isCrossModuleExportFileStem(mainStem, exportsFile)) {
          return {
            relPath: `${packagePath}/${normalizedMain}`,
            source: 'oh-package.json5 main',
            error:
              `${mod.name}: oh-package.json5 main 指向 ${normalizedMain}，` +
              `但架构约定 HAR/HSP 库模块导出入口文件名 stem 须与 ${indexFileName} 一致（大小写不敏感）`,
          };
        }
        return {
          relPath: `${packagePath}/${normalizedMain}`,
          source: 'oh-package.json5 main',
        };
      }
    } catch {
      return {
        relPath: resolveFallbackEntryPath(projectRoot, packagePath, indexFileName, read),
        source: 'framework.config fallback',
        warning: `${mod.name}: oh-package.json5 解析失败，已回退到默认出口路径`,
      };
    }
  }

  return {
    relPath: resolveFallbackEntryPath(projectRoot, packagePath, indexFileName, read),
    source: 'framework.config fallback',
  };
}
