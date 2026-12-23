// 架构约束对实际引用的判定。引用从哪来、模块出口在哪由平台读取器给出，这里只认模块身份、逻辑层和规则。
import * as fs from 'fs';
import * as path from 'path';
import { ARCHITECTURE_UNCONFIGURED, getForbiddenInnerImports, getOuterLayerIds, loadArchitectureDsl, moduleDependencyPermission, type ArchitectureDsl, type DependencyPermission } from '../../config';
import type { SourceReferenceReader } from '../../profile-host-loader';
import { collectProductSourceFiles } from './product-source-files';
import { isProgramSource, isWithin, modulesWithCards, type ProjectModule } from './project-structure';
import { createImportReader } from './source-imports';
import { CHECK_NOT_APPLICABLE_MARKER, type CheckContext, type CheckResult } from './types';

type Violation = { file: string; message: string };

export interface ArchitectureJudgement {
  architecture: ArchitectureDsl;
  /** 实际读到引用的文件；其它文件没有被核对。 */
  analyzed: string[];
  /** 模块内分层违规。 */
  inner: Violation[];
  /** 模块之间的违规：跨层、同层策略、绕过出口、同层 dag 成环。 */
  modules: Violation[];
  /** 不知道引用了什么：没能分析的源码、去向不明的引用。模块内外都不能算合规。 */
  unread: string[];
  /** 知道引用了谁但判不了许可，以及同层回路没有查全。模块之间不能算合规。 */
  unresolved: string[];
}

/** 逐条核对实际引用：先认包，再看逻辑层。项目没有启用架构约束时返回 undefined。 */
export function judgeArchitecture(projectRoot: string, files: readonly string[],
  reader: () => SourceReferenceReader = () => createImportReader(projectRoot)): ArchitectureJudgement | undefined {
  const architecture = loadArchitectureDsl(projectRoot);
  if (!architecture) return undefined;
  const { structure, modules } = modulesWithCards(projectRoot);
  const references = reader();
  const cards = new Map(modules.map(mod => [mod.package_path, mod.card]));
  // 旧布局里目录名就是层名；同一目录下有模块卡写了别的层时，目录说明不了任何模块的层。
  const folders = getOuterLayerIds(architecture)
    .filter(id => modules.every(mod => !isWithin(mod.package_path, id) || (mod.card?.layer ?? id) === id));
  const locate = (file: string) => {
    const own = structure.ownerOf(file);
    return { own, module: own?.name ?? file, layer: (own && cards.get(own.package_path)?.layer) ?? folders.find(id => isWithin(file, id)) };
  };
  // 只看包内的目录：包放在哪里不说明它的内层。
  const innerLayer = (file: string, own?: ProjectModule): string | undefined =>
    architecture.module_inner_layers.find(id => (own ? file.slice(own.package_path.length) : `/${file}`).includes(`/${id}/`));

  const judged: ArchitectureJudgement = { architecture, analyzed: [], inner: [], modules: [], unread: [], unresolved: [] };
  const read = (sources: string[]) => {
    const found = references.read(sources);
    return { found, missed: sources.filter(file => isProgramSource(file) && !found.some(item => item.filePath === file)) };
  };
  const neighbours = new Map<string, ProjectModule[]>();
  /** 一个模块在同层里实际引用了谁。 */
  const sameLayerTargets = (mod: ProjectModule, layer: string | undefined): ProjectModule[] => {
    const known = neighbours.get(mod.package_path);
    if (known) return known;
    const { found, missed } = read(collectProductSourceFiles(projectRoot, mod.package_path).filter(file => structure.ownerOf(file)?.package_path === mod.package_path));
    const ends = found.flatMap(({ filePath, imports }) => imports.map(item => ({ filePath, unresolved: item.unresolved, end: item.targetFile ? locate(item.targetFile) : undefined })));
    // 去向、模块或层说不清的引用，都可能正好接上回路。
    const unknown = [...new Set([...missed, ...ends.filter(({ end, unresolved }) => end ? !end.layer || end.layer === layer && !end.own : unresolved).map(({ filePath }) => filePath)])];
    if (unknown.length) judged.unresolved.push(`${layer} 层要求同层依赖无环，但 ${mod.name} 的引用没有全部查清，不能证明无环：${unknown.slice(0, 5).join('、')}${unknown.length > 5 ? ` 等 ${unknown.length} 个文件` : ''}`);
    const targets = new Map(ends.flatMap(({ end }) => end?.own && end.layer === layer && end.own.package_path !== mod.package_path ? [[end.own.package_path, end.own] as const] : []));
    neighbours.set(mod.package_path, [...targets.values()]);
    return neighbours.get(mod.package_path)!;
  };
  /** 从 start 沿同层引用走回 goal 的一条路。 */
  const wayBack = (start: ProjectModule, goal: ProjectModule, layer: string | undefined, seen = new Set<string>()): string[] | undefined => {
    if (start.package_path === goal.package_path) return [start.name];
    seen.add(start.package_path);
    for (const next of sameLayerTargets(start, layer)) {
      const rest = seen.has(next.package_path) ? undefined : wayBack(next, goal, layer, seen);
      if (rest) return [start.name, ...rest];
    }
    return undefined;
  };

  const present = files.filter(file => fs.statSync(path.join(projectRoot, file), { throwIfNoEntry: false })?.isFile());
  const { found, missed } = read(present);
  judged.unread.push(...missed.map(file => `${file}：现有的引用读取不支持这种源码，没有核对`));
  for (const { filePath, imports } of found) {
    judged.analyzed.push(filePath);
    const from = locate(filePath);
    for (const item of imports) {
      const where = `${filePath} line ${item.lineNumber}`;
      // 目标文件不在，但知道它该在哪里时，模块和层仍按那个位置核对。
      const target = item.targetFile;
      if (item.unresolved) (target ? judged.unresolved : judged.unread).push(`${where} ${item.modulePath}：导入目标未解析`);
      if (!target) continue;
      const to = locate(target);
      if (from.own?.package_path === to.own?.package_path && (from.own || from.layer === to.layer)) {
        const [source, dest] = [innerLayer(filePath, from.own), innerLayer(target, to.own)];
        if (source && dest && getForbiddenInnerImports(architecture, source).includes(dest)) {
          judged.inner.push({ file: filePath, message: `${source} 层文件 ${filePath} 不允许 import ${dest} 层 (line ${item.lineNumber})` });
        }
        // 两端都不属于已知模块时，只有同一目录里的文件能确定在同一个模块。
        if (from.own || path.posix.dirname(filePath) === path.posix.dirname(target)) continue;
      }
      // 同层策略管的是模块之间；有一端不是已知模块时，同层不等于同一模块，也不等于许可。
      const permission: DependencyPermission = from.layer === to.layer && !(from.own && to.own)
        ? { state: 'unresolved', reason: `${from.own ? target : filePath} 不属于已知模块` }
        : moduleDependencyPermission(architecture, from, to);
      if (permission.state === 'unresolved' && !item.unresolved) judged.unresolved.push(`${where} ${item.modulePath}：${permission.reason}`);
      if (permission.state === 'forbidden') {
        judged.modules.push({ file: filePath, message: `${from.layer === to.layer ? `${from.module} 不可依赖同层模块 ${to.module}` : `${from.layer} 层不可依赖 ${to.layer} 层`}：${permission.reason} (${where})` });
      }
      if (!from.own || !to.own) continue;
      const entry = references.entryFile(to.own);
      if (!item.unresolved && target !== entry) judged.modules.push({ file: filePath,
        message: `${from.own.name} 跨模块访问 ${to.own.name} 必须经出口 ${entry}，不能直达 ${target} (${where})` });
      if (permission.state === 'allowed' && from.layer === to.layer && architecture.outer_layers.find(layer => layer.id === from.layer)?.intra_layer_deps === 'dag') {
        const back = wayBack(to.own, from.own, from.layer);
        if (back) judged.modules.push({ file: filePath, message: `${from.layer} 层要求同层依赖无环，实际成环：${[from.own.name, ...back].join(' → ')} (${where})` });
      }
    }
  }
  return judged;
}

const list = (rows: string[]): string => rows.slice(0, 10).map(row => `  - ${row}`).join('\n') + (rows.length > 10 ? `\n  ... 还有 ${rows.length - 10} 处` : '');

/** 同一次判定写成两项检查结果。 */
export function architectureResults(judged: ArchitectureJudgement | undefined, phaseRule: CheckContext['phaseRule']): CheckResult[] {
  const outcome = (rule: string, violations: Violation[] = [], open: string[] = [], direction?: string): Pick<CheckResult, 'status' | 'details'> & Partial<CheckResult> =>
    !judged ? { status: 'SKIP', details: `${ARCHITECTURE_UNCONFIGURED}，本项未核验。`, structured: { applicability: CHECK_NOT_APPLICABLE_MARKER } }
      : violations.length ? { status: 'FAIL', details: `${violations.length} 处不符合${rule}：\n${list(violations.map(row => row.message))}`,
        affected_files: [...new Set(violations.map(row => row.file))], suggestion: direction }
        : open.length ? { status: 'WARN', details: `以下内容无法判定，不能证明符合${rule}：\n${list(open)}`,
          suggestion: '按 catalog 和平台配置核对模块归属、别名或动态目标；现有工具读不了的源码由人或独立检视直接核对。' }
          : judged.analyzed.length ? { status: 'PASS', details: `${judged.analyzed.length} 个文件均符合${rule}。` }
            : { status: 'SKIP', details: '无可分析的宿主源码文件（当前 Profile 的依赖分析没有覆盖本次文件）。' };
  // 按 DSL 顺序给出依赖方向提示：[shared → data → domain → presentation] 之类
  const layers = judged?.architecture.module_inner_layers ?? [];
  const inner = outcome('模块内分层规则', judged?.inner, judged?.unread, layers.length > 1
    ? `依赖方向：${[...layers].reverse().join(' → ')}（索引大的层可依赖索引小的，反之禁止）` : `内层仅 ${layers[0]}，无需跨层依赖。`);
  const modules = outcome('分层依赖规则', judged?.modules, judged && [...judged.unread, ...judged.unresolved], judged
    && `依赖方向由 framework.config.json 的 architecture.outer_layers[].can_depend_on 与 intra_layer_deps 决定，当前 outer layers：${getOuterLayerIds(judged.architecture).join(' / ')}。`);
  const described = (id: string): string => phaseRule.structure_checks?.[id]?.description?.trim() ?? id;
  return [
    { id: 'layer_compliance', category: 'structure', description: described('layer_compliance'), severity: 'BLOCKER', ...inner, status: inner.status },
    { id: 'inter_module_dependency', category: 'structure', description: described('inter_module_dependency'), severity: 'BLOCKER', ...modules, status: modules.status },
  ];
}
