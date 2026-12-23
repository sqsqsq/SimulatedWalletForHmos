// TypeScript 语法族（TS/JS/ArkTS）的 import 读取与目标解析。平台 host 没有自己的读取器时用它；
// 平台 host 也复用它，只补本平台才知道的 SDK 名、依赖清单和出口约定。
import * as fs from 'fs';
import * as path from 'path';
import { isBuiltin } from 'module';
import * as ts from 'typescript';
import { loadArchitectureDsl } from '../../config';
import type { SourceImport, SourceReferenceReader } from '../../profile-host-loader';
import { modulesWithCards } from './project-structure';

const SOURCE = /\.(?:ets|[cm]?[jt]sx?)$/;

export interface ImportPlatform {
  /** 平台 SDK：不落在工程里，也不写进依赖清单。 */
  isSdk(specifier: string): boolean;
  /** 依赖清单文件名：包在导入语句里的名字和外部依赖从这里读。 */
  manifests: readonly string[];
  parse(text: string): unknown;
  /** 模块卡没有写明出口时，包对外的出口文件。 */
  entryFile(module: { name: string; package_path: string }): string;
}

const plainPlatform = (projectRoot: string): ImportPlatform => ({
  isSdk: () => false,
  manifests: ['package.json'],
  parse: JSON.parse,
  entryFile: ({ package_path }) => {
    const name = loadArchitectureDsl(projectRoot)?.cross_module_exports_file ?? 'index.ts';
    const places = [`${package_path}/${name}`, `${package_path}/src/${name}`];
    return places.find(file => fs.existsSync(path.join(projectRoot, file))) ?? places[0];
  },
});

export function createImportReader(projectRoot: string, platform: ImportPlatform = plainPlatform(projectRoot)):
SourceReferenceReader & { imports(filePath: string, source: string): SourceImport[] } {
  const { structure, modules } = modulesWithCards(projectRoot);
  const packages = [...modules].sort((a, b) => b.package_path.length - a.package_path.length);
  const configFile = ts.findConfigFile(projectRoot, ts.sys.fileExists);
  const config = configFile ? ts.readConfigFile(configFile, ts.sys.readFile) : undefined;
  const compilerOptions: ts.CompilerOptions = configFile && config && !config.error
    ? ts.parseJsonConfigFileContent(config.config, ts.sys, path.dirname(configFile)).options : {};

  type Manifest = { name?: unknown; types?: unknown; main?: unknown; dependencies?: Record<string, string>; devDependencies?: Record<string, string> };
  const manifest = (dir: string, name: string): Manifest | undefined => {
    try { return platform.parse(fs.readFileSync(path.join(projectRoot, dir, name), 'utf8')) as Manifest; }
    catch { return undefined; /* Missing or unsupported package metadata leaves the import unresolved. */ }
  };
  const importNames = new Map(packages.map(mod => [mod.package_path, [mod.name, ...platform.manifests.map(file => manifest(mod.package_path, file)?.name)]
    .filter((name): name is string => typeof name === 'string' && name !== '')]));
  const entryFile = (mod: { name: string; package_path: string }): string =>
    packages.find(item => item.package_path === mod.package_path)?.card?.entry_file || platform.entryFile(mod);

  type Target = Pick<SourceImport, 'targetFile' | 'unresolved'>;
  const external: Target = { unresolved: false };
  const localFile = (base: string): Target => {
    const within = (file: string): string | undefined => {
      const rel = path.relative(projectRoot, file).replace(/\\/g, '/');
      return rel.startsWith('../') || path.isAbsolute(rel) ? undefined : rel;
    };
    const rel = within(base);
    const mod = packages.find(item => item.package_path === rel);
    const declared = mod || rel === undefined ? [] : platform.manifests.map(name => manifest(rel, name)).flatMap(data => [data?.types, data?.main]);
    const candidates = mod ? [path.join(projectRoot, entryFile(mod))]
      : [base, ...['.ets', '.ts', '.tsx', '.js', '.jsx', '.mts', '.cts', '.mjs', '.cjs'].map(ext => base + ext),
        ...[...declared, 'index.ets', 'index.ts', 'index.js'].flatMap(name => typeof name === 'string' ? [path.join(base, name)] : [])];
    const found = candidates.find(file => fs.existsSync(file) && fs.statSync(file).isFile());
    const targetFile = within(found ? fs.realpathSync(found) : base);
    return { targetFile, unresolved: !found || targetFile === undefined };
  };

  const resolveImport = (specifier: string, currentFile: string): Target => {
    if (platform.isSdk(specifier) || isBuiltin(specifier)) return external;
    if (specifier.startsWith('.')) return localFile(path.resolve(projectRoot, path.dirname(currentFile), specifier));
    for (const mod of packages) {
      const name = importNames.get(mod.package_path)!.find(value => specifier === value || specifier.startsWith(value + '/'));
      if (name) return localFile(path.join(projectRoot, mod.package_path, specifier.slice(name.length)));
    }
    if (structure.sourceRoots.some(dir => specifier.startsWith(dir + '/'))) {
      const direct = localFile(path.resolve(projectRoot, specifier));
      if (!direct.unresolved) return direct;
    }
    const resolved = ts.resolveModuleName(specifier, path.resolve(projectRoot, currentFile), compilerOptions, ts.sys).resolvedModule;
    if (resolved) {
      // 工作区软链接装进来的仍是工程自己的包；落在依赖目录或工程之外的才是第三方。
      const local = localFile(resolved.resolvedFileName);
      return resolved.isExternalLibraryImport && (!local.targetFile || /(?:^|\/)(?:node|oh)_modules\//.test(local.targetFile)) ? external : local;
    }
    const own = structure.ownerOf(currentFile)?.package_path;
    for (const dir of own ? [own, ''] : ['']) {
      for (const name of platform.manifests) {
        const data = manifest(dir, name);
        for (const [dep, version] of Object.entries({ ...data?.dependencies, ...data?.devDependencies })) {
          if (specifier !== dep && !specifier.startsWith(dep + '/')) continue;
          if (/^file:/.test(version)) return localFile(path.resolve(projectRoot, dir, version.slice(5), specifier.slice(dep.length + 1)));
          if (!/^(?:link:|workspace:)/.test(version)) return external;
        }
      }
    }
    return { unresolved: true };
  };

  const imports = (filePath: string, source: string): SourceImport[] => {
    // ArkTS 的延迟导入比 TS 多一个 lazy；原位留空，行列不变。
    const file = ts.createSourceFile(filePath, source.replace(/^(\s*import\s+)lazy(?=\s+(?!from\b))/gm, '$1    '), ts.ScriptTarget.Latest, true);
    const results: SourceImport[] = [];
    const add = (at: number, specifier: ts.Node | undefined, importedNames: string[] = [], unknown = '<dynamic import>'): void => {
      const modulePath = specifier && ts.isStringLiteralLike(specifier) ? specifier.text : undefined;
      results.push({ modulePath: modulePath ?? unknown, importedNames, lineNumber: file.getLineAndCharacterOfPosition(at).line + 1,
        ...(modulePath === undefined ? { unresolved: true } : resolveImport(modulePath, filePath)) });
    };
    const visit = (node: ts.Node): void => {
      const at = node.getStart(file);
      if (ts.isImportDeclaration(node)) {
        const clause = node.importClause;
        const names = clause?.namedBindings;
        add(at, node.moduleSpecifier, [...(clause?.name ? [clause.name.text] : []),
          ...(names ? ts.isNamedImports(names) ? names.elements.map(item => item.getText(file)) : [names.name.text] : [])]);
      } else if (ts.isExportDeclaration(node) && node.moduleSpecifier) add(at, node.moduleSpecifier);
      else if (ts.isExternalModuleReference(node)) add(at, node.expression);
      else if (ts.isImportTypeNode(node)) add(at, ts.isLiteralTypeNode(node.argument) ? node.argument.literal : undefined);
      else if (ts.isCallExpression(node) && node.expression.end - at < 24) {
        const callee = node.expression.getText(file);
        if (/^(?:import|(?:module\.)?require)$/.test(callee)) add(at, node.arguments[0]);
        // 打包工具按目录批量引用，逐个文件说不出来。
        else if (/^(?:require\.(?:context|ensure)|import\.meta\.glob(?:Eager)?)$/.test(callee)) add(at, undefined, [], `<${callee}>`);
      }
      ts.forEachChild(node, visit);
    };
    visit(file);
    // ArkTS 的 struct 等写法本来就不是 TS 语法，解析报错不说明漏读；其它源码有语法错误时，后面的引用可能没有读到。
    const broken = (file as ts.SourceFile & { parseDiagnostics: readonly ts.Diagnostic[] }).parseDiagnostics[0];
    if (broken && !filePath.endsWith('.ets')) add(broken.start ?? 0, undefined, [], '<语法错误，引用可能没有读全>');
    return results;
  };

  return {
    imports,
    entryFile,
    read: files => files.filter(file => SOURCE.test(file))
      .map(filePath => ({ filePath, imports: imports(filePath, fs.readFileSync(path.join(projectRoot, filePath), 'utf8')) })),
  };
}
