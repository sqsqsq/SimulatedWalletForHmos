// ============================================================================
// ArkTS/ETS AST 分析器
// ============================================================================
// 对 .ets 文件做轻量级静态分析（导入复用 TS 语法解析，其余按 ArkTS 行扫描），提取：
//   - import 语句（模块路径、目标文件）
//   - class/interface/struct 声明与方法签名
//   - 装饰器使用 (@State, @Prop, @Link, @Entry, @Component 等)
//   - $r() 资源引用
//   - 硬编码字符串检测
//   - export 语句
//
// ArkUI DSL 不交给 TS 类型检查；导入目标复用公共读取器，本平台只补 SDK 名、ohpm 清单和 HAR/HSP 出口。逻辑层由公共架构检查判断。
// ============================================================================

import * as fs from 'fs';
import * as path from 'path';
import { loadArchitectureDsl } from '../../../harness/config';
import type { SourceImport } from '../../../harness/profile-host-loader';
import { createImportReader } from '../../../harness/scripts/utils/source-imports';
import { parseJson5, resolveHarExportEntryPath, SDK_RESERVED_SCOPE } from './har-export-resolve';

// --------------------------------------------------------------------------
// 数据结构
// --------------------------------------------------------------------------

export interface MethodSignature {
  name: string;
  params: Array<{ name: string; type: string }>;
  returnType: string;
  isAsync: boolean;
  lineNumber: number;
}

export interface ClassInfo {
  name: string;
  kind: 'class' | 'interface' | 'struct' | 'enum';
  decorators: string[];
  methods: MethodSignature[];
  properties: Array<{
    name: string;
    type: string;
    decorator?: string;
    lineNumber: number;
  }>;
  exportType: 'default' | 'named' | 'none';
  lineNumber: number;
}

export interface ResourceRef {
  raw: string;
  resourceType: string;
  key: string;
  lineNumber: number;
}

export interface HardcodedString {
  value: string;
  lineNumber: number;
  context: string;
}

export interface FileAnalysis {
  filePath: string;
  imports: SourceImport[];
  classes: ClassInfo[];
  resourceRefs: ResourceRef[];
  hardcodedStrings: HardcodedString[];
  exports: string[];
}

/** 鸿蒙工程的引用读取：SDK 命名空间、ohpm 清单和 HAR/HSP 出口由本平台说明。 */
export function openSourceReferences(projectRoot: string): ReturnType<typeof createImportReader> {
  const exportsFile = loadArchitectureDsl(projectRoot)?.cross_module_exports_file;
  return createImportReader(projectRoot, {
    // BuildProfile 由构建在本模块里生成，不指向别的模块。
    isSdk: specifier => SDK_RESERVED_SCOPE.test(specifier) || specifier === 'BuildProfile',
    manifests: ['oh-package.json5', 'package.json'],
    parse: parseJson5,
    entryFile: mod => resolveHarExportEntryPath(projectRoot, mod, exportsFile).relPath,
  });
}

export class AstAnalyzer {
  private projectRoot: string;
  private references: ReturnType<typeof openSourceReferences>;

  constructor(projectRoot: string) {
    this.projectRoot = projectRoot;
    this.references = openSourceReferences(projectRoot);
  }

  /** 分析单个 .ets 文件 */
  analyzeFile(filePath: string): FileAnalysis {
    const fullPath = path.isAbsolute(filePath)
      ? filePath
      : path.join(this.projectRoot, filePath);

    const content = fs.readFileSync(fullPath, 'utf-8');
    const lines = content.split('\n');
    const relativePath = path.relative(this.projectRoot, fullPath).replace(/\\/g, '/');

    return {
      filePath: relativePath,
      imports: this.references.imports(relativePath, content),
      classes: this.extractClasses(lines),
      resourceRefs: this.extractResourceRefs(lines),
      hardcodedStrings: this.extractHardcodedStrings(lines, relativePath),
      exports: this.extractExports(lines),
    };
  }

  /** 批量分析多个文件 */
  analyzeFiles(filePaths: string[]): FileAnalysis[] {
    return filePaths
      .filter(p => {
        const full = path.isAbsolute(p) ? p : path.join(this.projectRoot, p);
        return fs.existsSync(full);
      })
      .map(p => this.analyzeFile(p));
  }

  // --------------------------------------------------------------------------
  // Class / Interface / Struct 提取
  // --------------------------------------------------------------------------

  private extractClasses(lines: string[]): ClassInfo[] {
    const results: ClassInfo[] = [];
    const classRe = /^\s*(export\s+(default\s+)?)?(abstract\s+)?(class|interface|struct|enum)\s+(\w+)/;
    const decoratorRe = /^\s*@(\w+)(\([^)]*\))?/;

    let pendingDecorators: string[] = [];

    for (let i = 0; i < lines.length; i++) {
      const line = lines[i];

      const decMatch = decoratorRe.exec(line);
      if (decMatch) {
        pendingDecorators.push(decMatch[1]);
        continue;
      }

      const classMatch = classRe.exec(line);
      if (classMatch) {
        const exportKeyword = classMatch[1]?.trim();
        const kind = classMatch[4] as ClassInfo['kind'];
        const name = classMatch[5];

        let exportType: ClassInfo['exportType'] = 'none';
        if (exportKeyword?.includes('default')) {
          exportType = 'default';
        } else if (exportKeyword?.startsWith('export')) {
          exportType = 'named';
        }

        const classInfo: ClassInfo = {
          name,
          kind,
          decorators: [...pendingDecorators],
          methods: [],
          properties: [],
          exportType,
          lineNumber: i + 1,
        };

        if (kind !== 'enum') {
          this.extractMembers(lines, i, classInfo);
        }

        results.push(classInfo);
        pendingDecorators = [];
      } else if (line.trim() && !line.trim().startsWith('//') && !line.trim().startsWith('/*')) {
        pendingDecorators = [];
      }
    }

    return results;
  }

  private extractMembers(lines: string[], classLineIndex: number, classInfo: ClassInfo): void {
    let braceCount = 0;
    let started = false;
    let pendingDecorator: string | undefined;
    const methodRe = /^\s*(async\s+)?(\w+)\s*\(([^)]*)\)\s*(?::\s*([^\s{]+(?:<[^>]+>)?))?/;
    const propertyRe = /^\s*(?:readonly\s+)?(\w+)\s*(?:\??\s*:\s*(.+?))\s*(?:=|;|$)/;
    const decoratorRe = /^\s*@(\w+)(\([^)]*\))?/;

    for (let i = classLineIndex; i < lines.length; i++) {
      const line = lines[i];

      if (line.includes('{')) {
        braceCount += (line.match(/\{/g) || []).length;
        started = true;
      }
      if (line.includes('}')) {
        braceCount -= (line.match(/\}/g) || []).length;
      }
      if (started && braceCount <= 0) break;
      if (i === classLineIndex) continue;

      const decMatch = decoratorRe.exec(line);
      if (decMatch) {
        pendingDecorator = decMatch[0].trim();
        continue;
      }

      const mMatch = methodRe.exec(line);
      if (mMatch && !line.trim().startsWith('//') && !line.trim().startsWith('*')) {
        const methodName = mMatch[2];
        if (['if', 'for', 'while', 'switch', 'return', 'catch', 'new', 'this', 'super'].includes(methodName)) {
          pendingDecorator = undefined;
          continue;
        }

        classInfo.methods.push({
          name: methodName,
          params: this.parseParams(mMatch[3]),
          returnType: mMatch[4] || 'void',
          isAsync: !!mMatch[1],
          lineNumber: i + 1,
        });
        pendingDecorator = undefined;
        continue;
      }

      const pMatch = propertyRe.exec(line);
      if (pMatch && !line.trim().startsWith('//') && !line.trim().startsWith('*')) {
        classInfo.properties.push({
          name: pMatch[1],
          type: pMatch[2]?.trim() || 'unknown',
          decorator: pendingDecorator,
          lineNumber: i + 1,
        });
        pendingDecorator = undefined;
      }
    }
  }

  private parseParams(raw: string): Array<{ name: string; type: string }> {
    if (!raw.trim()) return [];
    return raw.split(',').map(segment => {
      const parts = segment.trim().split(/\s*:\s*/);
      return {
        name: parts[0]?.replace(/\?$/, '').trim() || '',
        type: parts.slice(1).join(':').trim() || 'unknown',
      };
    }).filter(p => p.name);
  }

  // --------------------------------------------------------------------------
  // $r() 资源引用提取
  // --------------------------------------------------------------------------

  private extractResourceRefs(lines: string[]): ResourceRef[] {
    const results: ResourceRef[] = [];
    const rRe = /\$r\(\s*'app\.(\w+)\.([^']+)'\s*\)/g;

    for (let i = 0; i < lines.length; i++) {
      let match: RegExpExecArray | null;
      rRe.lastIndex = 0;
      while ((match = rRe.exec(lines[i])) !== null) {
        results.push({
          raw: match[0],
          resourceType: match[1],
          key: match[2],
          lineNumber: i + 1,
        });
      }
    }
    return results;
  }

  // --------------------------------------------------------------------------
  // 硬编码字符串检测
  // --------------------------------------------------------------------------

  private extractHardcodedStrings(lines: string[], filePath: string): HardcodedString[] {
    const isPresentationFile = filePath.includes('/presentation/');
    if (!isPresentationFile) return [];

    const results: HardcodedString[] = [];
    const chineseRe = /(['"])([^'"]*[\u4e00-\u9fa5][^'"]*)\1/g;

    for (let i = 0; i < lines.length; i++) {
      const line = lines[i].trim();
      if (line.startsWith('//') || line.startsWith('*') || line.startsWith('import')) continue;
      if (line.includes('console.') || line.includes('Logger.') || line.includes('hilog.')) continue;

      chineseRe.lastIndex = 0;
      let match: RegExpExecArray | null;
      while ((match = chineseRe.exec(line)) !== null) {
        if (line.includes('$r(')) continue;
        results.push({
          value: match[2],
          lineNumber: i + 1,
          context: line.substring(0, 80),
        });
      }
    }
    return results;
  }

  // --------------------------------------------------------------------------
  // Export 提取
  // --------------------------------------------------------------------------

  private extractExports(lines: string[]): string[] {
    const results: string[] = [];
    const exportRe = /^\s*export\s+\{([^}]+)\}/;
    const exportDeclRe = /^\s*export\s+(default\s+)?(class|interface|struct|enum|function|const|let)\s+(\w+)/;

    for (const line of lines) {
      const match1 = exportRe.exec(line);
      if (match1) {
        results.push(...match1[1].split(',').map(s => s.trim()).filter(Boolean));
        continue;
      }
      const match2 = exportDeclRe.exec(line);
      if (match2) {
        results.push(match2[3]);
      }
    }
    return results;
  }
}
