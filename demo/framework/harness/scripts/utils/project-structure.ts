// 工程里实际有哪些包、源码在哪里。只按当前文件回答位置，不授予写权限，也不判断逻辑层。
import * as fs from 'fs';
import * as path from 'path';
import { loadFrameworkConfig, type FrameworkConfig } from '../../config';
import { getLastProfileHarnessLoadError, tryLoadOptionalProfileHarnessModule, type ProjectStructureProvider, type SourceDirectoryScan } from '../../profile-host-loader';
import { resolveProbeFrameworkRoot } from '../../repo-layout';
import { describeCatalogError, loadCatalog, parseCatalog, type ModuleCard } from './catalog-parser';
import { readFileAtRef } from './git-diff';
import { existingProjectPathSpelling, realProjectPath, validateProjectRelativePath } from './project-relative-path';

export interface ProjectModule { name: string; package_path: string }

export interface ProjectStructure {
  /** Packages whose root is established, one entry per root. */
  modules: ProjectModule[];
  /** Directories where product changes can appear. Observation only: a write still needs the original request. */
  sourceRoots: string[];
  /** Neither the platform nor a layered layout says where source is: files have to be judged one by one. */
  flat: boolean;
  /** Statements that were not used and why, for whoever has to correct them. */
  diagnostics: string[];
  /** Every root that answers to a name. More than one means the name alone cannot decide. */
  locate(name: string): string[];
  /** The deepest package that holds a file. */
  ownerOf(file: string): ProjectModule | undefined;
  /** Whether a file, written or planned, is project source. A flat project's includes the files at its root. */
  holds(file: string): boolean;
  /** Directories that hold platform source although nothing above claims them: for scans, never a build input or open to a writer. */
  undeclared(): string[];
}

type Committed = { layers?: Set<string>; cards: ModuleCard[] } | undefined;
const committedRecords = new Map<string, { onDisk: string; committed: Committed }>();

/** 程序源码的文件名；图片、文档、配置和数据不是。 */
export const isProgramSource = (file: string): boolean =>
  /\.(?:ets|[cm]?[jt]sx?|vue|svelte|cj|kts?|java|scala|groovy|swift|mm?|go|py|rs|c|cc|cpp|cxx|hh?|hpp|cs|rb|php|dart|lua)$/i.test(file);

/** Every package with the module card that describes it, if one does. */
export function modulesWithCards(projectRoot: string): { structure: ProjectStructure; modules: Array<ProjectModule & { card?: ModuleCard }> } {
  const structure = readProjectStructure(projectRoot);
  const loaded = loadCatalog(projectRoot);
  const cards = new Map((loaded.ok ? loaded.catalog.modules : []).flatMap(card => structure.locate(card.name).map(place => [place, card] as const)));
  return { structure, modules: structure.modules.map(mod => ({ ...mod, card: cards.get(mod.package_path) })) };
}

/** Same project-relative POSIX path, or below it. */
export function isWithin(file: string, dir: string): boolean {
  return file === dir || file.startsWith(dir + '/');
}

const deepest = (file: string, roots: Iterable<string>): string | undefined =>
  [...roots].filter(root => isWithin(file, root)).sort((left, right) => right.length - left.length)[0];

/**
 * Names settle from the strongest statement down: the platform's build declaration, a module card, then a directory
 * name in the old layered layout. A weaker statement may pick one of the known roots; it never moves them. Layer names,
 * cards and contracts are only records, so one that nothing else supports counts once it is committed.
 */
export function readProjectStructure(projectRoot: string, options: {
  frameworkRoot?: string;
  /** Contract modules and author predictions: clues, never facts. */
  hints?: ReadonlyArray<{ name?: string; package_path?: string }>;
} = {}): ProjectStructure {
  const config = loadFrameworkConfig(projectRoot);
  const features = config.paths.features_dir.replace(/\\/g, '/').replace(/^\.\/|\/+$/g, '');
  const diagnostics: string[] = [];
  const packages = new Map<string, { name: string; declared: boolean }>();
  const named = new Map<string, Set<string>>();
  const roots = new Set<string>();

  const isDir = (rel: string): boolean => fs.statSync(path.join(projectRoot, rel), { throwIfNoEntry: false })?.isDirectory() === true;
  /** A usable product directory in the spelling the disk uses. */
  const place = (declared: string, label: string): string | undefined => {
    try {
      const safe = path.posix.normalize(validateProjectRelativePath(projectRoot, declared, label));
      const physical = path.relative(fs.realpathSync(projectRoot), realProjectPath(projectRoot, safe, label)).split(path.sep).join('/');
      const spelled = existingProjectPathSpelling(projectRoot, safe);
      const rel = spelled ? path.relative(path.resolve(projectRoot), spelled).split(path.sep).join('/') : safe;
      if (!rel || rel === '.') throw new Error('工程根不是包边界');
      if ([rel, physical].some(file => isWithin(file.toLowerCase(), 'framework') || /^doc\/(?:reports|runs)(?:\/|$)/.test(file)
        || isWithin(file, features) || isWithin(features, file)
        || file.split('/').some(part => part.startsWith('.') || part === 'node_modules' || part === 'oh_modules'))) {
        throw new Error('是框架、工具、依赖、运行产物或需求目录');
      }
      return rel;
    } catch (error) {
      diagnostics.push(`${label} 的位置 ${declared} 未采用：${(error as Error).message}`);
      return undefined;
    }
  };
  const covered = (rel: string): boolean => [...roots, ...packages.keys()].some(root => isWithin(rel, root));
  const claim = (claims: Map<string, Set<string>>, label: string): void => {
    for (const [name, paths] of claims) {
      const known = named.get(name);
      const agreed = known && [...paths].filter(rel => known.has(rel));
      if (!known) named.set(name, paths);
      else if (agreed!.length) named.set(name, new Set(agreed));
      else diagnostics.push(`${label}把 ${name} 放在 ${[...paths].join('、')}，工程中是 ${[...known].join('、')}；以工程事实为准，请更正该记录`);
    }
  };
  const collect = (claims: Map<string, Set<string>>, name: string, rel: string): void => {
    claims.set(name, (claims.get(name) ?? new Set()).add(rel));
  };
  const catalogFile = config.paths.module_catalog.replace(/\\/g, '/');
  /** What the last commit already said, or undefined when nothing is committed here to compare with. */
  const readCommitted = (): Committed => {
    if (!readFileAtRef(projectRoot, 'HEAD', './')) return undefined;
    const text = (rel: string) => readFileAtRef(projectRoot, 'HEAD', './' + rel)?.toString('utf8');
    const cards = parseCatalog(text(catalogFile) ?? '');
    // A project that keeps its config out of version control has no earlier layer names to compare with.
    const raw = text('framework.config.json');
    const layers = raw === undefined ? undefined : new Set<string>();
    if (raw !== undefined) try {
      for (const layer of (JSON.parse(raw) as Partial<FrameworkConfig>).architecture?.outer_layers ?? []) if (layer.id) layers!.add(layer.id);
    } catch { /* An unreadable committed config vouches for nothing. */ }
    return { layers, cards: cards.ok ? cards.catalog.modules : [] };
  };
  // Git is asked once while the two records stay as they are on disk. A refusal is always asked again: the record may be committed by now.
  const onDisk = ['framework.config.json', catalogFile].map(file => {
    const stat = fs.statSync(path.join(projectRoot, file), { throwIfNoEntry: false });
    return stat ? `${stat.mtimeMs}:${stat.size}` : '';
  }).join('|');
  let asked = false;
  const vouched = (holds: (committed: Committed) => boolean): boolean => {
    const known = committedRecords.get(projectRoot);
    if (known?.onDisk === onDisk && (asked || holds(known.committed))) return holds(known.committed);
    asked = true;
    const committed = readCommitted();
    committedRecords.set(projectRoot, { onDisk, committed });
    return holds(committed);
  };

  // 1. The platform's own declaration.
  let unread = false;
  const host = tryLoadOptionalProfileHarnessModule<{ discoverProjectStructure?: ProjectStructureProvider; scanSourceDirectories?: SourceDirectoryScan }>(
    path.join(options.frameworkRoot ?? resolveProbeFrameworkRoot(projectRoot), 'profiles', config.project_profile.name), 'project-structure');
  if (host !== undefined) try {
    if (!host?.discoverProjectStructure) throw new Error(getLastProfileHarnessLoadError() ?? '缺少 discoverProjectStructure');
    const found = host.discoverProjectStructure(projectRoot);
    const declared = new Map<string, Set<string>>();
    for (const module of found.modules) {
      const rel = place(module.package_path, `构建声明的模块 ${module.name}`);
      if (!rel) continue;
      if (!packages.has(rel)) packages.set(rel, { name: module.name, declared: true });
      collect(declared, module.name, rel);
    }
    claim(declared, '构建声明');
    for (const dir of found.sourceRoots) {
      const rel = place(dir, '源码目录');
      if (rel && isDir(rel)) roots.add(rel);
    }
  } catch (error) {
    unread = true;
    diagnostics.push(`当前平台的工程结构未能读取：${(error as Error).message}`);
  }

  // 2. The old layered layout: a layer id is also a directory, and its children are packages.
  const folders = new Map<string, Set<string>>();
  for (const { id } of config.architecture?.outer_layers ?? []) {
    const dir = place(id.trim().replace(/^\/+|\/+$/g, ''), `架构层 ${id}`);
    if (!dir) continue;
    const children = isDir(dir) ? fs.readdirSync(path.join(projectRoot, dir), { withFileTypes: true })
      .filter(entry => entry.isDirectory() && !entry.name.startsWith('.') && !['node_modules', 'oh_modules'].includes(entry.name)).map(entry => `${dir}/${entry.name}`) : [];
    const accepted = vouched(committed => committed?.layers?.has(id) ?? true);
    // A layer name written only in the working tree opens nothing: packages under it stand on their own evidence.
    const unsupported = accepted ? [] : (children.length ? children : [dir]).filter(rel => !covered(rel)
      && ![...roots, ...packages.keys()].some(root => isWithin(root, rel)));
    if (accepted) roots.add(dir);
    else if (unsupported.length) diagnostics.push(`架构层 ${id} 只出现在未提交的配置里，${unsupported.join('、')} 没有构建声明或源码佐证，不按产品目录处理`);
    for (const child of children) {
      if (packages.has(child)) collect(folders, path.posix.basename(child), child);
      else if ((accepted || roots.has(child)) && ![...packages].some(([root, item]) => item.declared && (isWithin(child, root) || isWithin(root, child)))) {
        packages.set(child, { name: path.posix.basename(child), declared: false });
        collect(folders, path.posix.basename(child), child);
      }
    }
  }

  // A flat project says nothing else about itself. A platform that could not be read is a gap, not a flat project.
  // These two are places by convention, not layers: what is below them is source, and no module is made up from it.
  const flat = !unread && !roots.size && !packages.size;
  if (flat) for (const dir of ['src', 'app']) {
    const rel = isDir(dir) && place(dir, '源码目录');
    if (rel) roots.add(rel);
  }

  /** A root nobody declared: inside what is already observed, or a new directory next to known packages. */
  const supported = (rel: string): boolean => {
    if (covered(rel)) return true;
    let parent = rel;
    while (parent !== '.' && !fs.existsSync(path.join(projectRoot, parent))) parent = path.posix.dirname(parent);
    return parent !== rel && (parent === '.' || covered(parent) || [...packages.keys()].some(root => isWithin(root, parent)));
  };
  const admit = (name: string, rel: string, label: string, trusted: () => boolean): boolean => {
    const holder = [...packages].find(([root, item]) => item.declared && root !== rel && isWithin(rel, root));
    const known = packages.get(rel);
    if (known) {
      // Another name for a package somebody else already holds would hand it to whoever may change that name.
      if (known.name === name || path.posix.basename(rel) === name || trusted()) return true;
      diagnostics.push(`${label}把 ${rel} 叫作 ${name}，工程中它是 ${known.name}；请更正名称`);
    } else if (holder) diagnostics.push(`${label} ${name} 的 ${rel} 在包 ${holder[1].name}（${holder[0]}）内，构建声明中没有这个独立包`);
    else if (!supported(rel) && !trusted()) diagnostics.push(`${label} ${name} 的 ${rel} 没有构建声明、源码目录或已提交的记录佐证，不按产品目录处理`);
    else { packages.set(rel, { name, declared: false }); return true; }
    return false;
  };

  // 3. Module cards.
  const catalog = loadCatalog(projectRoot);
  if (!catalog.ok && catalog.error.kind !== 'file_not_found') diagnostics.push(describeCatalogError(catalog.error));
  const cards = new Map<string, Set<string>>();
  for (const card of catalog.ok ? catalog.catalog.modules : []) {
    const entry = path.posix.normalize(card.entry_file.replace(/\\/g, '/'));
    const layered = card.layer && `${card.layer}/${card.name}`;
    const holder = card.entry_file ? deepest(entry, packages.keys()) : undefined;
    const declared = card.package_path ?? holder ?? (layered && (card.entry_file ? isWithin(entry, layered) : isDir(layered)) ? layered : undefined);
    const rel = declared && place(declared, `模块卡 ${card.name}`);
    const unchanged = () => vouched(committed => !committed || committed.cards.some(old => old.name === card.name && old.package_path === card.package_path
      && old.entry_file === card.entry_file && old.layer === card.layer));
    if (rel && (named.has(card.name) || admit(card.name, rel, '模块卡', unchanged))) collect(cards, card.name, rel);
  }
  claim(cards, '模块卡');
  for (const [name, paths] of folders) if (!named.has(name)) named.set(name, paths);

  // 4. Contracts and predictions.
  for (const hint of options.hints ?? []) {
    const rel = hint.name && hint.package_path ? place(hint.package_path, `契约模块 ${hint.name}`) : undefined;
    if (rel && (named.has(hint.name!) || admit(hint.name!, rel, '契约模块', () => false))) claim(new Map([[hint.name!, new Set([rel])]]), '契约');
  }

  const observed = [...new Set([...roots, ...packages.keys()])];
  return {
    modules: [...packages].map(([package_path, { name }]) => ({ name, package_path })).sort((left, right) => left.package_path.localeCompare(right.package_path)),
    sourceRoots: observed.filter(rel => !observed.some(root => root !== rel && isWithin(rel, root))).sort(),
    flat,
    diagnostics,
    locate: name => [...named.get(name) ?? []].sort(),
    ownerOf: file => {
      const root = deepest(file, packages.keys());
      return root ? { name: packages.get(root)!.name, package_path: root } : undefined;
    },
    holds: file => observed.some(root => isWithin(file, root)) || flat && !file.includes('/') && isProgramSource(file),
    undeclared: () => (host?.scanSourceDirectories?.(projectRoot) ?? []).flatMap(dir => place(dir, '未声明的源码目录') ?? [])
      .filter(rel => !observed.some(root => isWithin(rel, root))),
  };
}
