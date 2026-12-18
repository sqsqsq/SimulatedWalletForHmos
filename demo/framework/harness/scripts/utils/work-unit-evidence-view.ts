import * as fs from 'node:fs';
import { posix as path } from 'node:path';
import { sha256File } from './evidence-bytes';
import { realProjectPath } from './project-relative-path';
import { observedControlFlags, type CaseResultV1, type StepResultV1 } from './hylyre-result-protocol';
import type { CheckResult } from './types';
import type { WorkUnitToolObservation } from './work-unit-tools';
import { renderUtCaseLocations } from './work-unit-ut-view';

interface PathLine {
  path: string;
  children?: PathLine[];
}

function pathOutline(paths: readonly string[]): PathLine[] {
  const folders = new Map<string, string[]>();
  const lines: PathLine[] = [];
  for (const file of paths) {
    const slash = file.indexOf('/');
    if (slash < 0) {
      lines.push({ path: file });
      continue;
    }
    const folder = file.slice(0, slash + 1);
    const children = folders.get(folder) ?? [];
    children.push(file.slice(slash + 1));
    folders.set(folder, children);
  }
  for (const [folder, files] of folders) {
    const children = pathOutline(files);
    lines.push(children.length === 1 ? { ...children[0], path: folder + children[0].path } : { path: folder, children });
  }
  return lines;
}

function pathLines(paths: readonly string[]): string[] {
  function render(lines: readonly PathLine[], indent: string): string[] {
    return lines.flatMap(line => [indent + line.path, ...render(line.children ?? [], indent + '  ')]);
  }
  return render(pathOutline([...new Set(paths)]), '  ');
}

function originalsView(paths: readonly string[], observations: ReadonlySet<string> = new Set()): string[] {
  const directory = (file: string) => file.slice(0, file.lastIndexOf('/') + 1);
  const reportDirectories = new Set(paths.filter(file => /(?:^|\/)(?:script-report|compile-report)\.json$/u.test(file)).map(directory));
  const direct: string[] = [], nested: string[] = [];
  for (const file of new Set(paths)) {
    const observed = observations.has(file);
    const location = observed ? `${file} *` : file;
    if (reportDirectories.has(directory(file)) || observed && observations.size === 1) direct.push(`  ${location}`);
    else nested.push(location);
  }
  return [...direct, ...pathLines(nested)];
}

const pathGuide = '路径以项目根为起点，缩进按上级目录拼接。';

function executionState(tool: WorkUnitToolObservation): string {
  if (tool.pending) return '待工具交回';
  if (!tool.executed) return '无可采信的执行';
  if (tool.successful) return tool.operation === 'testing' ? '执行原件已交回' : '执行通过';
  return tool.conclusive_failure ? '实跑失败' : '已执行，结论不完整';
}

interface DeviceCaseDetails {
  request_device_case?: { tc_id: string };
  request_device_case_source?: { original?: string };
  request_device_screen_facts?: {
    last_action?: { step: number; operation: string };
    before?: string[];
    after?: string[];
    comparison?: { changes: string[]; screenshot_identical?: boolean | null };
  };
}

const controlProperties = new Set(['id', 'key', 'text', 'type', ...observedControlFlags]);
const stableControlId = /^(?!.*\d{6})[A-Za-z_][A-Za-z0-9_.-]{0,127}$/u;

function observationLabel(step: StepResultV1): string {
  const { kind, outcome } = step;
  if (outcome.status === 'blocked') return `${kind} 阻塞未执行`;
  if (outcome.status === 'skipped') return `${kind} 跳过未执行`;

  // Read the native selector only. A text predicate, arbitrary selector fields and input values stay in the originals.
  const selector = step.device_session === true ? step.selector?.request : undefined;
  const constraints = selector?.constraints;
  const selectorKind = selector?.kind === 'composite' ? constraints?.primary : selector?.kind;
  const id = selector?.value;
  const target = selectorKind === 'by_id' && typeof id === 'string' && stableControlId.test(id) ? ` by_id=${id}`
    : selectorKind === 'by_text' ? ' by_text' : '';
  const label = `${kind}${target}`;
  const flags = step.role === 'assertion' ? observedControlFlags.flatMap(key =>
    typeof constraints?.[key] === 'boolean' ? [`${key}=${constraints[key]}`] : []) : [];
  const condition = flags.length ? `（条件 ${flags.join('、')}）` : '';
  if (outcome.status === 'failed') return `${label}${condition} 失败（${outcome.failure.code}）`;
  if (step.device_session !== true) return `${kind} 未见设备执行记录`;

  const observation = outcome.observation;
  if (step.role === 'assertion') {
    switch (observation.assertion_type) {
      case 'presence': return `${label}${condition} 所写存在条件成立`;
      case 'absence': return `${label}${condition} 所写消失条件成立`;
      case 'toast': return `${label} 所写通知条件成立`;
      default: return `${label}${condition} 所写条件成立`;
    }
  }
  if (kind === 'wait') return 'wait 计时结束';
  if (kind === 'get_component_property') {
    const { property, value } = observation.facts ?? {};
    const propertyName = typeof property === 'string' && controlProperties.has(property) ? ` ${property}` : '';
    const booleanProperty = typeof property === 'string' && observedControlFlags.includes(property);
    const valueNote = booleanProperty && typeof value === 'boolean' ? `=${value}` : value === '[REDACTED]' ? '（值已遮蔽）'
      : value === undefined ? '（未记录值）' : '（值见原生步骤）';
    return `读取控件属性${target}${propertyName}${valueNote}`;
  }
  if (kind === 'current_app') return '读取当前应用（结果见原生步骤）';
  if (kind === 'has_app') return '读取应用安装状态（结果见原生步骤）';
  if (kind === 'set_checked') {
    const { before, after } = observation.facts ?? {};
    if (typeof before === 'boolean' && typeof after === 'boolean') return `${label} 读到 checked ${before} → ${after}`;
  }
  return `${label} ${observation.performed === true ? '已执行' : '未见设备执行记录'}`;
}

function deviceComparison(comparison: NonNullable<DeviceCaseDetails['request_device_screen_facts']>['comparison'],
  before: string[], after: string[]): string {
  if (!comparison) return '';
  const pair = (extension: string) => [before, after].every(files => files.some(file => file.endsWith(extension)));
  const changes = (pair('ui-dump.json') ? comparison.changes : ['缺可比较的控件树原件']).map(item => {
    // Reports that predate the distinction do not establish which heuristic produced this text.
    if (item === '页面已切换') return '原报告未区分页面路径不同与结构变化，无法可靠逐项对比';
    if (item === '无变化') return '已比较的控件树属性无变化';
    if (item === '无对比') return '缺可比较的控件树原件';
    return item;
  });
  const pixels = comparison.screenshot_identical == null || !pair('.png') ? '' : `截图文件字节${comparison.screenshot_identical ? '相同' : '不同'}`;
  return [...changes.slice(0, 2), ...(changes.length > 2 ? ['其余对比见设备报告'] : []), pixels].filter(Boolean).join('。');
}

function renderDeviceCaseLocations(projectRoot: string, tool: WorkUnitToolObservation, remaining: Set<string>): string[] {
  const signed = new Map(tool.evidence.map(ref => [ref.path, ref.sha256]));
  const registered = new Map(tool.observations?.filter(ref => signed.get(ref.path) === ref.sha256).map(ref => [ref.path, ref.sha256]));
  const boundFile = (file: string, entries: ReadonlyMap<string, string>) => {
    const digest = entries.get(file);
    if (!digest) return;
    try {
      const absolute = realProjectPath(projectRoot, file, '设备原件');
      if (sha256File(absolute) === digest) return absolute;
    } catch { /* Keep unreadable originals out of the case index. */ }
  };
  const read = <T>(file: string | undefined): T | undefined => {
    if (!file) return;
    try { return JSON.parse(fs.readFileSync(file, 'utf8')) as T; }
    catch { /* Preserve the existing tool reason when a case index is unavailable. */ }
  };
  const reportPath = tool.evidence.find(ref => path.basename(ref.path) === 'script-report.json')?.path;
  if (!reportPath) return [];
  const report = read<{ checks: CheckResult[] }>(boundFile(reportPath, signed));
  const cases = (report?.checks ?? []).flatMap((check, checkIndex) => {
    if (check.id !== 'request_device_native') return [];
    const details = check.structured as DeviceCaseDetails | undefined;
    const id = details?.request_device_case?.tc_id;
    if (!id) return [];
    const original = details.request_device_case_source?.original;
    const affected = new Set(check.affected_files ?? []);
    const native = original && affected.has(original) ? read<CaseResultV1>(boundFile(original, registered)) : undefined;
    if (!original || native?.id !== id || !Array.isArray(native.steps)) {
      const reason = original ? '' : check.details.split(/\r?\n/u, 1)[0].slice(0, 280);
      return [`${id} 缺可读的登记步骤原件及可核实的画面时点。${reason ? ` ${reason}` : ''} 见 #/checks/${checkIndex}`];
    }

    const directory = path.dirname(original);
    const filename = path.basename(original);
    const steps = native.steps;
    const stepRef = (step: StepResultV1, file = '') => steps[step.index] === step
      ? `${file}#/steps/${step.index}` : `第 ${step.index + 1} 步（定位未核实）`;
    const last = steps.filter(step => step.device_session === true && ['passed', 'failed'].includes(step.outcome.status)).at(-1);
    const relative = (file: string, observation = true) => {
      if (last && check.status === 'PASS') remaining.delete(file);
      return path.relative(directory, file) + (observation ? ' *' : '');
    };
    const screen = details.request_device_screen_facts;
    const action = screen?.last_action;
    const actionStep = action && steps.find(step => step.index + 1 === action.step);
    const actionState = actionStep?.outcome.status === 'failed' ? '失败'
      : actionStep?.outcome.status === 'blocked' || actionStep?.outcome.status === 'skipped' ? '未执行'
      : actionStep?.device_session === true && actionStep.outcome.status === 'passed' ? '已执行' : '未见执行记录';

    const screenFiles = (paths?: string[]) => (paths ?? []).filter(file => file.startsWith(directory + '/')
      && affected.has(file) && boundFile(file, registered));
    const before = screenFiles(screen?.before);
    const after = screenFiles(screen?.after);
    const picture = (label: string, files: string[]) =>
      `${label} ${files.map(file => relative(file)).join('、')}${files.some(file => file.endsWith('.png')) ? '' : '（无可读截图）'}`;
    const nativeInputs = ['before-action/request-steps.json', 'request-steps.json'].map(file => path.join(directory, file))
      .filter(file => affected.has(file) && boundFile(file, signed));
    const failureFiles = steps.flatMap(step => step.outcome.status !== 'failed' ? [] : (step.artifacts ?? []).flatMap(artifact => {
      const suffix = '/' + artifact.path.replace(/\\/g, '/');
      const matches = [...registered].filter(([file, sha]) => file.startsWith(directory + '/') && file.endsWith(suffix)
        && sha === artifact.sha256 && boundFile(file, registered));
      return matches.map(([file]) => `${stepRef(step)} ${relative(file)}`);
    }));
    const comparison = deviceComparison(screen?.comparison, before, after);
    const endsAfterAction = last === actionStep && last?.outcome.status === 'passed';
    return [
      `${id} 原件目录 ${directory}/`,
      `步骤原件 ${relative(original)}`,
      ...(nativeInputs.length ? [`步骤输入 ${nativeInputs.map(file => relative(file, false)).join('、')}（可定位计划，不能证明已执行）`] : []),
      ...(!steps.some(step => step.role === 'assertion') ? [native.verification === 'inconclusive' ? '无原生断言，原生核验无结论' : '无原生断言'] : []),
      ...steps.map(step => `${stepRef(step)} ${observationLabel(step)}`),
      ...(action ? [`${picture(`前屏（第 ${action.step} 步前）`, before)}。末次计划操作 ${action.operation}${actionStep ? ` ${stepRef(actionStep, filename)}` : ''}（${actionState}）`] : []),
      picture(last ? `末屏（${endsAfterAction ? '该操作后结束' : '用例结束'}）` : '末屏（未核实到达时点）', after)
        + (last && !endsAfterAction ? `。最后到达 ${last.kind} ${stepRef(last, filename)}${last.outcome.status === 'failed' ? '（失败）' : ''}` : ''),
      ...(failureFiles.length ? [`失败步骤原件 ${failureFiles.join('、')}`] : []),
      ...(comparison ? [`两屏对照 ${comparison}。详见 #/checks/${checkIndex}`] : []),
    ];
  });
  return cases.length ? [`设备用例索引 ${reportPath}。文件名相对于各例目录，#/checks 指设备报告，完整对照见对应检查下 /structured/request_device_screen_facts/comparison。每个 #/steps/… 分别接到同例 case-result.json 路径后引用。用前屏判满足时，同时引用同用例画面和对应实跑步骤（case-result.json#/steps/N），前屏也可直接报告可见反例。画面只证明采集时的状态，判断变化需能区分前后。未执行动作或未采集时点仍需另证。`, ...cases] : [];
}

export function renderToolEvidence(tools: readonly WorkUnitToolObservation[], projectRoot?: string): string {
  const guide = tools.some(tool => tool.observations?.length) ? `${pathGuide} 文件名后的 * 表示登记的观察位置。引用使用路径本身。` : pathGuide;
  const shownTargets = new Map<string, string>();
  return [guide, ...tools.flatMap(tool => {
    const paths = new Set([...tool.evidence.map(ref => ref.path), ...(tool.observations ?? []).map(ref => ref.path)]);
    const observations = new Set(tool.observations?.filter(ref =>
      tool.operation !== 'testing' || path.basename(ref.path) !== 'request-steps.json').map(ref => ref.path));
    const cases = projectRoot && tool.operation === 'testing' ? renderDeviceCaseLocations(projectRoot, tool, paths) : [];
    const ut = projectRoot && tool.operation === 'ut' ? renderUtCaseLocations(projectRoot, tool) : '';
    const targets = tool.binding?.targets ?? [];
    const targetKey = targets.length ? JSON.stringify([...new Set(targets)].sort()) : undefined;
    const targetOwner = targetKey && shownTargets.get(targetKey);
    if (targetKey && !targetOwner) shownTargets.set(targetKey, tool.invoke_id);
    return [`${tool.operation} ${tool.invoke_id}（${executionState(tool)}）`, tool.detail,
      ...cases,
      ...(ut ? [ut] : []),
      ...originalsView([...paths], observations),
      ...(targetOwner ? [`受测目标同 ${targetOwner}`] : targets.length ? ['受测目标', ...pathLines(targets)] : []),
      ...(tool.binding?.artifacts?.length ? ['受测产物', ...pathLines(tool.binding.artifacts.map(ref => ref.path))] : [])];
  })].join('\n');
}

interface PriorEvidence {
  candidate: string;
  selection?: string;
  tools: readonly { operation: string; expired: boolean; originals: readonly string[] }[];
  missing?: readonly { expectation?: number; missing: string }[];
}

export function renderPriorEvidence(prior: PriorEvidence): string {
  return [`历史候选 ${prior.candidate}`, ...(prior.selection ? [`选证原件 ${prior.selection}`] : []), pathGuide,
    ...prior.tools.flatMap(tool => [`${tool.operation}（${tool.expired ? '原件对当前候选已过期' : '仍可用于当前候选'}）`, ...originalsView(tool.originals)]),
    ...(prior.missing ?? []).map(gap => `历史缺证${gap.expectation === undefined ? '' : ` ${gap.expectation}`} ${gap.missing}`),
  ].join('\n');
}
