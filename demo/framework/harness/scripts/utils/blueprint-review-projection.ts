import * as path from 'path';
import * as YAML from 'yaml';
import { stableAddressIndex } from './blueprint-addressing';
import { authoredBlueprintGraphs, generateMermaidModuleDependencyGraph, generateMermaidRelationGraph, inspectGeneratedBlueprintGraphs, mermaidLabel } from './blueprint-graph-generator';
import { asRecord, asRecords, asStrings, nonEmptyString, type BlueprintRecord } from './component-blueprint-model';
import { reviewChangeUnitBindings, type BlueprintReviewInputs } from './blueprint-review-inputs';
import { currentScopeItems } from './blueprint-requirement-traceability';

export const BLUEPRINT_REVIEW_FORMAT = 'component-blueprint-review@15';

const VIEW_TITLES: Record<string, string> = {
  scenarios: '2 用户怎么走（场景）', logical: '3 谁负责什么（逻辑）', runtime: '4 跑起来是什么顺序（运行）',
  development: '5 代码落在哪（开发）', deployment: '6 装在哪、跑在哪（部署）',
};
const ASSET_CHOICES: Record<string, string> = {
  reuse: '直接复用已有组件', configure: '用已有参数表达需求', adapt: '在使用方编写局部包装或组合',
  evolve: '兼容演进共享定义', custom: '自定义实现',
};
const GAP_STATES: Record<string, string> = { open_decision: '待决', unknown: '待确认', blocker: '阻塞' };

function present(value: unknown): boolean {
  return value !== undefined && value !== null && value !== '' && (!Array.isArray(value) || value.length > 0);
}

function words(value: unknown): string {
  if (!present(value)) return '';
  if (Array.isArray(value)) return value.map(words).filter(Boolean).join('；');
  const record = asRecord(value);
  if (record) return words(record.description ?? record.semantics ?? record.rule ?? record.summary ?? record.answer ?? record.handling);
  return String(value);
}

function firstWords(...values: unknown[]): string {
  for (const value of values) {
    const candidate = Array.isArray(value) ? value.map(item => firstWords(item)).filter(Boolean).join('；') : words(value).trim();
    if (candidate) return candidate;
  }
  return '';
}

function text(value: unknown): string {
  return words(value).replace(/[&<>]/g, char => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;' })[char]!)
    .replace(/[\\`\[\]*_]/g, '\\$&')
    .replace(/([，。；：！？、]) +(?=\S)/g, '$1').replace(/(\p{Script=Han}) +(?=\p{Script=Han})/gu, '$1');
}

function cell(value: string): string {
  return value.replace(/\|/g, '\\|').replace(/\r?\n/g, '<br>');
}

function table(headers: string[], rows: string[][], optional: number[] = []): string[] {
  if (!rows.length) return [];
  const columns = headers.map((_, index) => index).filter(index => !optional.includes(index) || rows.some(values => values[index]?.trim()));
  const row = (cells: string[]) => `| ${cells.map(cell).join(' | ')} |`;
  return [row(columns.map(index => headers[index]!)), row(columns.map(() => '---')),
    ...rows.map(values => row(columns.map(index => values[index] ?? ''))), ''];
}

function heading(title: unknown, level = '###'): string[] {
  return [`${level} ${text(title).replace(/\r?\n/g, ' ')}`, ''];
}

function paragraph(value: unknown): string[] {
  return words(value) ? [text(value).split(/\r?\n/).map(line => line.replace(/^(\s*)([#>-])/, '$1\\$2')).join('\n'), ''] : [];
}

function list(lines: string[], ordered = false): string[] {
  const entries = lines.filter(Boolean);
  return entries.length ? [...entries.map((entry, i) => `${ordered ? `${i + 1}.` : '-'} ${entry.replace(/\r?\n/g, ' ')}`), ''] : [];
}

function fenced(content: string, language: string): string[] {
  const length = Math.max(2, ...[...content.matchAll(/`+/g)].map(match => match[0].length)) + 1;
  const mark = '`'.repeat(length);
  return [mark + language, content, mark, ''];
}

function localLink(label: string, file: string, line?: number, title?: string): string {
  const url = file.split('/').map(encodeURIComponent).join('/');
  const hint = title ? ` "${title.replace(/\r?\n/g, ' ').replace(/[\\"]/g, '\\$&')}"` : '';
  return `[${text(label)}](${url}${line ? `#L${line}` : ''}${hint})`;
}

/** Positions come from the loaded byte snapshot, including comments, aliases and hand formatting. */
function blueprintDetails(blueprint: BlueprintRecord, bytes?: Buffer) {
  const lines = new Map<object, number>();
  if (bytes) {
    const lineCounter = new YAML.LineCounter();
    const document = YAML.parseDocument(bytes.toString('utf8'), { lineCounter });
    const walk = (value: unknown, node: unknown): void => {
      if (!value || typeof value !== 'object' || !YAML.isNode(node)) return;
      if (node.range && !lines.has(value)) lines.set(value, lineCounter.linePos(node.range[0]).line);
      if (Array.isArray(value) && YAML.isSeq(node)) {
        node.items.forEach((child, i) => walk(value[i], child));
      } else if (asRecord(value) && YAML.isMap(node)) {
        for (const pair of node.items) if (YAML.isScalar(pair.key) && typeof pair.key.value === 'string') {
          walk((value as BlueprintRecord)[pair.key.value], pair.value);
        }
      }
    };
    walk(blueprint, document.contents);
  }
  return (label: string, row?: object, title?: string): string => localLink(label, './component-blueprint.yaml', row && lines.get(row), title);
}

const labelOf = (row: BlueprintRecord | undefined, fallback?: unknown): string =>
  words(row?.label ?? row?.name ?? row?.title ?? fallback);

function detailId(address: string): string {
  if (address.includes('/')) return address.slice(address.lastIndexOf('/') + 1).replace(/^[^:]+:/, '');
  return address.replace(/^[^:]+:/, '');
}

function orderedText(value: unknown): string {
  if (!nonEmptyString(value)) return words(value);
  return value.replace(/^interface:.*\/([^/]+)#(.+)$/, '$1.$2');
}

function decisionText(row: BlueprintRecord): string {
  if (row.kind === 'architecture_impact') {
    if (row.change === 'dependency_edge') return [words(row.from), words(row.to)].filter(Boolean).join(' → ');
    if (row.change === 'move_module') return [words(row.module), [words(row.from_layer), words(row.to_layer)].filter(Boolean).join(' → ')].filter(Boolean).join(' · ');
    return words(row.description ?? row.module ?? row.affected_items);
  }
  return words(row.conclusion ?? row.resolution ?? row.decision ?? row.description ?? row.human_decision ?? row.canonical_module ?? row.target_state);
}

function businessTitle(row: BlueprintRecord | undefined, id: unknown, ...fallbacks: unknown[]): string {
  return [row?.label, row?.name, row?.title, ...fallbacks].map(value => firstWords(value))
    .find(value => value && value !== id && !/^(?:decision|gap)[:.][\w:.-]+$/.test(value)) ?? '';
}

function gapTitle(row: BlueprintRecord, includeUnlock: boolean): string {
  const title = businessTitle(row, row.gap_id, row.question, row.summary, row.description, row.reason,
    includeUnlock ? row.unlock_condition : undefined);
  return title && (includeUnlock || title !== firstWords(row.unlock_condition)) ? title : '待决定事项';
}

function decisionTitle(row: BlueprintRecord): string {
  const title = businessTitle(row, row.decision_id);
  if (title) return title;
  const choice = row.kind === 'architecture_impact' ? decisionText(row)
    : firstWords(row.conclusion, row.resolution, row.decision, row.description, row.target_state);
  return businessTitle(row, row.decision_id, row.question, row.term, row.summary, choice, row.rationale) || '设计取舍';
}

function decisionExplanation(row: BlueprintRecord): string[] {
  return [...new Set([decisionText(row).trim(), firstWords(row.rationale),
    row.kind === 'design_choice' ? firstWords(row.impact) : ''])].filter(Boolean);
}

function alternativeText(row: BlueprintRecord): string {
  const reason = [...new Set([words(row.rejected_reason), words(row.defect)].filter(Boolean))].join('；');
  return [words(row.option), reason].filter(Boolean).join('（') + (words(row.option) && reason ? '）' : '');
}

interface ReviewTable { contract: BlueprintRecord; row: BlueprintRecord; name: string }

function tableReferences(tables: ReviewTable[]): Array<[string, string, string]> {
  const edges = new Map<string, [string, string, string]>();
  for (const { row, name } of tables) {
    const add = (from: unknown, target: unknown, separateColumn?: unknown) => {
      const ref = asRecord(target);
      const inline = typeof target === 'string' ? target.trim() : '';
      const parenthesized = /^([\w.]+)\s*\(([^)]+)\)$/.exec(inline);
      const qualified = separateColumn === undefined ? /^([\w.]+)\.(\w+)$/.exec(inline) : null;
      const tableName = /^[\w.]+$/.test(inline) ? inline : undefined;
      const to = words(ref?.table ?? parenthesized?.[1] ?? qualified?.[1] ?? tableName);
      const columns = words(ref?.columns ?? ref?.column ?? parenthesized?.[2] ?? qualified?.[2] ?? separateColumn);
      const sourceColumns = words(from);
      if (!name || !to) return;
      const label = [sourceColumns, columns].filter(Boolean).join(' → ');
      edges.set(JSON.stringify([name, to, label]), [name, to, label]);
    };
    for (const fk of asRecords(row.foreign_keys)) add(fk.columns ?? fk.column ?? fk.from, fk.references ?? fk.ref_table, fk.ref_column);
    for (const constraint of Array.isArray(row.constraints) ? row.constraints : []) {
      const rule = asRecord(constraint);
      if (rule && /^(?:foreign_key|foreign key|references)$/i.test(String(rule.type ?? rule.kind))) {
        add(rule.columns ?? rule.column, rule.references ?? rule.ref_table, rule.ref_column);
      } else if (typeof constraint === 'string') {
        const fk = /FOREIGN(?:_|\s+)KEY\s*\(([^)]+)\)\s+REFERENCES\s+([\w.]+)\s*\(([^)]+)\)/i.exec(constraint);
        if (fk) add(fk[1], fk[2], fk[3]);
      }
    }
    for (const column of asRecords(row.columns)) {
      const inline = /\bREFERENCES\s+([\w.]+)\s*\(([^)]+)\)/i.exec(words(column.type));
      if (column.references ?? column.foreign_key) add(column.name, column.references ?? column.foreign_key);
      else if (inline) add(column.name, inline[1], inline[2]);
    }
  }
  return [...edges.values()];
}

function renderTableRelations(tables: ReviewTable[], details: ReturnType<typeof blueprintDetails>): string[] {
  if (!tables.length) return [];
  const edges = tableReferences(tables);
  const names = [...new Set([...tables.map(item => item.name), ...edges.flatMap(([from, to]) => [from, to])])];
  const lines = [
    ...heading('存储表'),
    ...table(['表', '主键', '约束与列'], tables.map(({ contract, row, name }) => [text(name), text(row.primary_key), details(`存储明细 · ${contract.contract_id} / ${name}`, row)])),
  ];
  if (edges.length && edges.length <= 3) {
    lines.push(...table(['引用表', '被引用表', '关联列'], edges.map(edge => edge.map(text))));
  } else if (edges.length) {
    const ids = new Map(names.map((name, i) => [name, `t${i + 1}`]));
    const diagram = ['flowchart LR', ...names.map(name => `  ${ids.get(name)}["${mermaidLabel(name)}"]`),
      ...edges.map(([from, to, label]) => `  ${ids.get(from)} -->${label ? `|${mermaidLabel(label)}|` : ''} ${ids.get(to)}`)].join('\n');
    lines.push(...paragraph(`看${names.join('、')}之间已声明的键引用。`), ...fenced(diagram, 'mermaid'));
  }
  return lines;
}

function renderModuleRelations(declarations: BlueprintRecord[], details: ReturnType<typeof blueprintDetails>): string[] {
  const dependencies = new Map<string, Set<string>>();
  const source = new Map<string, BlueprintRecord>();
  const modules = new Map<string, BlueprintRecord>();
  for (const contracts of declarations) {
    for (const module of asRecords(contracts?.modules)) if (nonEmptyString(module.name)) modules.set(module.name, module);
    for (const [name, consumes] of Object.entries(asRecord(contracts?.module_dependencies) ?? {})) {
      const existing = dependencies.get(name) ?? new Set<string>();
      for (const dependency of asStrings(consumes)) existing.add(dependency);
      dependencies.set(name, existing);
      if (existing.size) source.set(name, contracts);
    }
  }
  const { edges, content } = generateMermaidModuleDependencyGraph({
    modules: [...modules.values()], module_dependencies: Object.fromEntries([...dependencies].map(([name, set]) => [name, [...set]])),
  });
  if (!edges.length) return [];
  const names = [...new Set(edges.flatMap(({ from, to }) => [from, to]))];
  return [
    ...heading('模块依赖'),
    ...(edges.length <= 3 ? table(['使用方', '依赖', '依据'], edges.map(({ from, to }) => [text(from), text(to), details(`依赖声明 · ${from}`, source.get(from))]))
      : [...paragraph(`看${names.join('、')}之间已声明的模块依赖。`), ...fenced(content.trimEnd(), 'mermaid'),
        ...list([...source].map(([name, row]) => details(`依赖声明 · ${name}`, row)))]),
  ];
}


function renderFileTree(files: string[]): string {
  interface Directory { children: Map<string, Directory>; file?: string }
  const root: Directory = { children: new Map() };
  for (const file of files) {
    let node = root;
    for (const part of file.split('/')) {
      if (!node.children.has(part)) node.children.set(part, { children: new Map() });
      node = node.children.get(part)!;
    }
    node.file = file;
  }
  const lines: string[] = [];
  const walk = (node: Directory, prefix: string) => {
    const entries = [...node.children].sort(([a], [b]) => a < b ? -1 : a > b ? 1 : 0);
    entries.forEach(([initialName, initialNode], index) => {
      let name = initialName;
      let child = initialNode;
      while (!child.file && child.children.size === 1) {
        const [nextName, next] = [...child.children][0];
        if (next.file) break;
        name += `/${nextName}`;
        child = next;
      }
      const last = index === entries.length - 1;
      lines.push(`${prefix}${last ? '└── ' : '├── '}${name}${child.file ? '' : '/'}`);
      walk(child, prefix + (last ? '    ' : '│   '));
    });
  };
  walk(root, '');
  return lines.join('\n');
}

type AcceptanceGroup = { address: string; target: BlueprintRecord; rows: { row: BlueprintRecord; kind: string }[] };
function acceptanceResult(row: BlueprintRecord): string {
  return words(row.expected_result ?? row.expected_behavior ?? row.handling)
    || [words(row.metric ?? row.description), words(row.threshold), words(row.unit)].filter(Boolean).join(' ');
}

function renderRuntime(
  runtime: BlueprintRecord | undefined, useCases: { address: string; value: BlueprintRecord }[], scenarios: BlueprintRecord[],
  acceptance: AcceptanceGroup[], details: ReturnType<typeof blueprintDetails>, labels: (value: unknown) => string,
): string[] {
  const flows = asRecords(runtime?.runtime_data_flows);
  const out: string[] = [];
  const interactions: string[][] = [];
  const states: string[][] = [];
  const recovery: string[][] = [];
  const stepsFor = (row: BlueprintRecord) => [
    { label: '', values: asStrings(row.ordered_steps), source: row },
    ...asRecords(asRecord(row.contracts)?.state_management).map(state => ({
      label: words(state.label ?? state.state_id), values: asStrings(state.ordered_steps), source: state,
    })),
  ];
  const seenSteps = new Set<string>();
  const addInteractions = (row: BlueprintRecord, title: string, id: string) => {
    for (const { label, values, source } of stepsFor(row)) {
      const key = JSON.stringify(values);
      if (!values.length || seenSteps.has(key)) continue;
      seenSteps.add(key);
      const link = details(`调用步骤 · ${id}${label ? ` / ${label}` : ''}`, source);
      values.forEach((step, index) => interactions.push([index === 0 ? link : '', String(index + 1), text(orderedText(step))]));
    }
    if (!stepsFor(row).some(step => step.values.length) && words(row.description)) interactions.push([text(title), '', text(row.description)]);
  };
  for (const flow of flows) {
    const id = String(flow.flow_id);
    const title = labelOf(flow, id);
    addInteractions(flow, title, id);
    const initial = asRecord(flow.initial_load);
    if (initial) interactions.push([text(title), '初次读取', text([labels(initial.owner), words(initial.strategy), words(initial.data_scope)].filter(Boolean).join(' · '))]);
    for (const publication of asRecords(flow.publications)) {
      const payload = asRecord(publication.payload);
      const fields = payload ? Object.entries(payload).flatMap(([key, value]) => {
        const semantics = words(value);
        return semantics && !['provenance', 'source_ref', 'verification_refs'].includes(key) ? [`${key} · ${semantics}`] : [];
      }) : [];
      const payloadSummary = words(publication.payload) || fields.join('；');
      interactions.push([text(title), '发布', text([words(publication.timing), payloadSummary || words(publication.snapshot ?? publication.semantics)].filter(Boolean).join(' · '))]);
    }
    for (const consumer of asRecords(flow.consumers)) {
      const subscriptions = asRecords(flow.subscriptions).filter(row => row.consumer_ref === `consumer:${consumer.consumer_id}`);
      const change = [labels(consumer.update_ref), words(consumer.consumption), words(consumer.handling), ...subscriptions.flatMap(row => [
        words(row.attach), words(row.replay_or_snapshot), words(row.cleanup ?? row.detach),
      ])].filter(Boolean).join(' · ');
      if (change) interactions.push([text(title), text(labelOf(consumer, consumer.consumer_id)), text(change)]);
    }
    const owner = asRecord(flow.state_owner);
    const truth = asRecord(flow.source_of_truth);
    if (owner || truth) states.push([text(title), text(labels(owner?.ref ?? truth?.authority)), text(owner?.states),
      text([words(truth?.persistence), labels(truth?.projections_and_caches), words(truth?.reconciliation)].filter(Boolean).join(' · '))]);
    const failure = asRecord(flow.failure_recovery);
    if (failure) {
      const display = details(`恢复 · ${id} / ${String(failure.recovery_id ?? id)}`, failure);
      const known = [['写入失败', failure.persistence_failure], ['订阅失败', failure.subscription_failure], ['进程重建', failure.process_recreation]] as const;
      for (const [trigger, response] of known) {
        const value = asRecord(response);
        const seen = words(value?.expected_result ?? value?.handling ?? response);
        const next = firstWords(value?.retry, value?.next_action);
        if (seen.trim() || next) recovery.push([text(`${title} · ${trigger}`), text(seen), text(next), display]);
      }
      const seen = words(failure.handling ?? failure.strategy);
      const next = firstWords(failure.retry);
      if (seen.trim() || next) {
        recovery.push([text(failure.trigger ?? failure.label ?? labelOf(failure, failure.recovery_id)), text(seen), text(next), display]);
      }
    }
  }
  for (const node of asRecords(runtime?.nodes)) addInteractions(node, labelOf(node, node.node_id), String(node.node_id));
  for (const scenario of scenarios) {
    for (const variant of asRecords(scenario.path_variants)) {
      const seen = words(variant.expected_result ?? variant.difference);
      const next = firstWords(variant.next_action);
      if (!seen.trim() && !next) continue;
      recovery.push([text(variant.user_type ?? variant.condition), text(seen), text(next),
        details(`路径 · ${String(scenario.node_id)}${variant.user_type ? ` / ${String(variant.user_type)}` : ''}`, variant)]);
    }
  }
  for (const { address, value } of useCases) {
    for (const branch of asRecords(value.branches)) {
      const ids = asStrings(branch.linked_acceptance).map(id => id.replace(/^acceptance:/, ''));
      const linked = ids.flatMap(id => {
        const groups = acceptance.filter(item => item.rows.some(({ row }) => row.id === id));
        const scoped = groups.filter(item => item.address === address || asStrings(item.target.runtime_refs).includes(address));
        const owner = scoped.length === 1 ? scoped[0] : groups.length === 1 ? groups[0] : undefined;
        return owner ? owner.rows.filter(({ row }) => row.id === id) : [];
      });
      const explicit = words(branch.expected_result ?? branch.expected_behavior ?? branch.user_visible ?? branch.outcome);
      const phases = asStrings(branch.expected_phase_seq);
      const terminal = phases.at(-1);
      const outcomes = explicit || [...new Set(linked.map(({ row }) => acceptanceResult(row)).filter(Boolean))].join('；') || terminal;
      const next = firstWords(branch.next_action, branch.retry, branch.handling, branch.go_to);
      if (!outcomes && !next) continue;
      recovery.push([text(branch.scenario ?? branch.label ?? branch.id), text(outcomes), text(next),
        [details(`用例分支 · ${String(value.id)} / ${String(branch.id)}`, branch),
          ...linked.map(({ row }) => details(String(row.id), row))].join(' · ')]);
    }
  }
  const realInteractions = interactions.filter(row => row[2]);
  if (realInteractions.length) out.push(...heading('关键交互'), ...table(['流程与依据', '顺序或参与方', '动作与结果'], realInteractions));
  if (states.length) out.push(...heading('状态归属'), ...table(['流程', '持有方', '状态', '持久化、缓存与调和'], states));
  if (recovery.length) out.push(...heading('结果与恢复'), ...table(['触发情形', '用户看到什么', '接下来能做什么', '依据'], recovery, [2]));
  return out;
}

export function renderBlueprintReviewMarkdown(blueprint: BlueprintRecord, artifactSha256: string,
  inputs: BlueprintReviewInputs = { units: [], sourceGaps: [], closureExists: false }): string {
  if (!nonEmptyString(blueprint.component_id) || !nonEmptyString(blueprint.blueprint_id)) throw new Error('生成评审投影前必须有 component_id 与 blueprint_id。');
  const review = asRecord(blueprint.review_summary) ?? {};
  const views = asRecords(blueprint.design_views);
  const view = (id: string) => views.find(row => row.view_id === id);
  const designIndex = stableAddressIndex(blueprint);
  const details = blueprintDetails(blueprint, inputs.canonicalBytes);
  const decisionLink = (label: string, row: BlueprintRecord): string => details(label, row, words(row.decision_id));
  const gapLink = (row: BlueprintRecord, includeUnlock: boolean): string => details(gapTitle(row, includeUnlock), row, words(row.gap_id));
  const labels = (value: unknown): string => Array.isArray(value) ? value.map(labels).filter(Boolean).join('、')
    : typeof value === 'string' && designIndex.has(value) ? labelOf(designIndex.get(value), detailId(value)) : words(value);
  const decisionsAndGaps = asRecord(blueprint.decisions_and_gaps);
  const decisions = asRecords(decisionsAndGaps?.decisions);
  const gaps = asRecords(decisionsAndGaps?.gaps).filter(gap => GAP_STATES[String(gap.status)]);
  const derived = {
    artifact: blueprint.artifact, component_id: blueprint.component_id, blueprint_id: blueprint.blueprint_id, revision: blueprint.revision,
    source_fingerprint: blueprint.source_fingerprint, artifact_sha256: artifactSha256, change_units: reviewChangeUnitBindings(inputs),
  };
  const out = ['---', YAML.stringify({ derived_from: derived, projection: BLUEPRINT_REVIEW_FORMAT }).trimEnd(), '---', '',
    ...heading(review.title ?? blueprint.title ?? blueprint.blueprint_id, '#')];
  const graphIssues = inspectGeneratedBlueprintGraphs(blueprint).graphIssues;
  const graphs = new Map<string, BlueprintRecord[]>();
  for (const graph of authoredBlueprintGraphs(blueprint)) {
    const declared = String(graph.source_view_id ?? '');
    const section = VIEW_TITLES[declared] && view(declared) ? declared : 'overview';
    graphs.set(section, [...graphs.get(section) ?? [], graph]);
  }
  const graphLines = (section: string): string[] => (graphs.get(section) ?? []).flatMap(graph => {
    const refs = [...asStrings(graph.node_refs), ...asStrings(graph.relation_refs)].filter(ref => designIndex.has(ref));
    const topics = [...new Set(refs.map(labels).filter(Boolean))];
    const title = nonEmptyString(graph.label) ? graph.label : (topics.length ? `看${topics.join('、')}的关系与去向。`
      : section === 'overview' ? '查看设计总览的关联与去向。' : `查看${VIEW_TITLES[section].replace(/^\d+ /, '')}中的关系与去向。`);
    const issues = graphIssues.get(graph) ?? [];
    const shapeInvalid = issues.some(issue => ['blueprint_generated_graph_shape_invalid', 'blueprint_generated_graph_parse_failed'].includes(issue.id));
    const placementProblem = section === 'overview' && graph.source_view_id !== 'overview'
      && `没有可对应的视图${graph.source_view_id ? `（${text(graph.source_view_id)}）` : ''}，在总览保留图源。`;
    const diagnostics = [placementProblem, ...issues.map(issue => text(issue.message))].filter((value): value is string => !!value);
    return [...heading(title, '####'), ...(diagnostics.length ? list(diagnostics) : []),
      ...(nonEmptyString(graph.content) ? fenced(graph.content, shapeInvalid ? 'text' : 'mermaid') : []),
      details(`图源 · ${String(graph.graph_id ?? 'generated_graphs')}`, graph), ''];
  });
  const attention = Array.isArray(review.must_review) ? asStrings(review.must_review) : [words(review.must_review)].filter(Boolean);
  const explicit = new Set(decisions.filter(row => attention.some(item =>
    item === row.decision_id || item.match(/\bdecision:[\w.-]+/g)?.includes(`decision:${String(row.decision_id)}`),
  )));
  const decisionView = (row: BlueprintRecord): string => {
    const target = /^view:([^/]+)/.exec(String(row.target_ref ?? ''))?.[1];
    if (target && VIEW_TITLES[target] && view(target)) return target;
    const declared = String(row.view_id ?? '');
    if (VIEW_TITLES[declared] && view(declared)) return declared;
    const references = views.filter(view => asStrings(view.decisions_and_gaps).includes(`decision:${row.decision_id}`));
    return references.length === 1 ? String(references[0].view_id) : 'overview';
  };
  const decisionLines = (section: string): string[] => {
    const rows = decisions.filter(row => row.kind !== 'component_asset_selection' && decisionView(row) === section);
    const detailed = rows.filter(row => explicit.has(row));
    const condensed = rows.filter(row => !explicit.has(row) && (asRecords(row.alternatives).length || row.kind === 'design_choice'));
    if (!detailed.length && !condensed.length) return [];
    return [...heading('设计取舍'),
      ...detailed.flatMap(row => {
        const title = decisionTitle(row);
        return [...heading(title, '####'), ...decisionExplanation(row).filter(value => value !== title).flatMap(value => paragraph(value)),
          ...list(asRecords(row.alternatives).map(option => text(alternativeText(option)))),
          decisionLink('取舍依据', row), ''];
      }),
      ...table(['取舍', '选择及理由', '其它考虑的方案'], condensed.map(row => [
        decisionLink(decisionTitle(row), row), text(decisionExplanation(row).join(' · ')),
        text(asRecords(row.alternatives).map(alternativeText)),
      ])),
    ];
  };
  const chapter = (name: string, section: string) => out.push(...heading(name, '##'), ...decisionLines(section), ...graphLines(section));
  const currentSlice = asRecord(asRecord(review.admission)?.current_slice);
  const whenNeeded = (gap: BlueprintRecord): string => words(gap.needed_by) && (
    gap.needed_by === review.current_slice_id || gap.needed_by === currentSlice?.slice_id ? '当前切片' : words(gap.needed_by));
  out.push(...heading('1 一页看懂', '##'), ...paragraph(review.background), ...paragraph(review.problem), ...paragraph(review.summary), ...paragraph(review.positioning),
    ...list(asRecords(review.goals).map(goal => text([words(goal.statement), words(goal.success_measures)].filter(Boolean).join(' · ')))));
  if (!firstWords(review.background, review.problem, review.summary, review.positioning) && !asRecords(review.goals).length) {
    out.push(...list(currentScopeItems(blueprint).map(item => `原请求来源 · ${text(item.source_ref)}`)));
  }
  if (words(review.in_scope)) out.push(...heading('本次范围'), ...list((Array.isArray(review.in_scope) ? review.in_scope : [review.in_scope]).map(text)));
  if (words(review.non_goals)) out.push(...heading('范围之外'), ...list((Array.isArray(review.non_goals) ? review.non_goals : [review.non_goals]).map(text)));
  if (gaps.length) out.push(...heading('需要决定'), ...list(gaps.map(gap => [
    gapLink(gap, true), GAP_STATES[String(gap.status)], text(whenNeeded(gap)),
  ].filter(Boolean).join(' · '))));
  const assumedTerms = decisions.filter(row => row.kind === 'terminology_mapping' && row.extraction_method === 'headless_assumed');
  if (attention.length || assumedTerms.length) out.push(...heading('需要关注'), ...list([
    ...attention.map(text),
    ...assumedTerms.filter(row => !attention.some(item => item.includes(String(row.term)))).map(row =>
      [details(`术语假定 · ${String(row.term)}`, row), text(row.canonical_module)].filter(Boolean).join(' · ')),
  ]));
  out.push(...decisionLines('overview'), ...graphLines('overview'));

  const targets = [...designIndex].filter(([address]) => !/^(?:blueprint:|gap:)/.test(address));
  const useCases = targets.flatMap(([address, target]) => asRecords(asRecord(target.use_cases)?.use_cases).map(value => ({ address, value })));
  const acceptance: AcceptanceGroup[] = targets.map(([address, target]) => ({ address, target,
    rows: ['criteria', 'boundaries', 'performance'].flatMap(kind => asRecords(asRecord(target.acceptance)?.[kind]).map(row => ({ row, kind }))),
  })).filter(group => group.rows.length);
  const scenarios = asRecords(view('scenarios')?.nodes);
  chapter(VIEW_TITLES.scenarios, 'scenarios');
  for (const scenario of scenarios) {
    const id = String(scenario.node_id);
    const steps = asRecords(scenario.journey_steps);
    const shownJourneys = (graphs.get('scenarios') ?? []).some(graph => /\b(?:flowchart|graph)\s+[A-Z]{2}\b/.test(words(graph.content))
      && asStrings(graph.node_refs).includes(`view:scenarios/node:${id}`)
      && !(graphIssues.get(graph) ?? []).some(issue => issue.id.includes('parse_failed') || issue.id.includes('shape_invalid')));
    const statement = words(scenario.description ?? scenario.target_state);
    if (!steps.length && !statement) continue;
    out.push(...heading(labelOf(scenario, id)), ...paragraph(statement));
    if (!shownJourneys) out.push(...list(steps.map(step => text([
      words(step.preconditions), words(step.user_action), words(step.system_behavior),
    ].filter(Boolean).join(' · '))), true));
    if (steps.length) out.push(details(`旅程步骤 · ${id}`, scenario), '');
  }
  const roles: Record<string, string> = { entry: '入口', progress: '过程', result: '结果', dialog: '弹层', passive: '接收' };
  const shownInterfaces = new Set<string>();
  const interfaces = useCases.flatMap(({ value }) => asRecords(value.ui_bindings).flatMap(item => {
    const key = words(item.ui);
    if (!key || shownInterfaces.has(key)) return [];
    shownInterfaces.add(key);
    const entry = firstWords(item.entry_condition, item.preconditions);
    const destination = firstWords(item.destination, item.next);
    const actions = asRecords(item.user_actions).flatMap(action => [words(action.trigger)].filter(Boolean)).join('；');
    return [[details(key, item), text(roles[String(item.role)] ?? item.role), text(actions), text(entry), text(destination)]];
  }));
  if (interfaces.length) out.push(...heading('界面与入口'), ...table(['界面', '用途', '触发动作', '进入条件', '去向'], interfaces, [3, 4]));
  if (!scenarios.length && !interfaces.length) out.push(...list(useCases.map(({ value }) => text(firstWords(value.description, value.title)))));

  chapter(VIEW_TITLES.logical, 'logical');
  const logical = view('logical');
  out.push(...paragraph(logical?.target_state ?? logical?.description));
  const capabilities = asRecords(logical?.nodes);
  if (capabilities.length) out.push(...table(['能力或对象', '责任方', '职责与边界'], capabilities.map(row => [
    details(labelOf(row, row.node_id), row), text(labels(row.owner ?? row.owner_ref)),
    text(row.responsibilities ?? row.target_state ?? row.description),
  ])));
  const developmentNodes = asRecords(view('development')?.nodes);
  const rootContracts = asRecords(blueprint.contracts);
  const typedContracts = targets.flatMap(([, row]) => {
    const contracts = asRecord(row.contracts);
    return contracts ? [contracts] : [];
  });
  out.push(...renderModuleRelations([...rootContracts, ...typedContracts], details));
  const relationRows = asRecords(blueprint.relations).filter(row => designIndex.has(String(row.from)) && designIndex.has(String(row.to)));
  if (relationRows.length > 3) {
    const graph = generateMermaidRelationGraph(blueprint, relationRows.map(row => `relation:${String(row.relation_id)}`));
    const objects = [...new Set(graph.node_refs.map(labels))];
    out.push(...heading('跨视图责任'), ...paragraph(`看${objects.join('、')}在各视图中的归属与实现关系。`),
      ...fenced(graph.content.trimEnd(), 'mermaid'));
  } else if (relationRows.length) out.push(...table(['起点', '关系', '终点'], relationRows.map(row => [
    text(labels(row.from)), details(labelOf(row, row.label ?? row.relation_type), row), text(labels(row.to)),
  ])));
  const tables = rootContracts.flatMap(contract => {
    const schema = asRecord(contract.table_schema);
    if (!schema) return [];
    const rows = asRecords(schema.tables);
    return (rows.length ? rows : [schema]).flatMap(row => {
      const name = words(row.name ?? row.table ?? row.table_name);
      return name ? [{ contract, row, name }] : [];
    });
  });
  out.push(...renderTableRelations(tables, details));
  const external = rootContracts.filter(contract => words(asRecord(contract.operation)?.operation_id));
  if (external.length) out.push(...heading('契约边界'), ...table(['契约', '责任方', '操作与方向'], external.map(row => {
    const operation = asRecord(row.operation)!;
    return [details(`契约明细 · ${String(row.contract_id)}`, row), text(row.owner), text([operation.operation_id, operation.direction])];
  })));
  const domains = asRecords(blueprint.data_domains);
  if (domains.length) out.push(...heading('数据使用与保护'), ...table(['数据', '用途', '保护与隔离', '保留与清理'], domains.map(row => [
    details(labelOf(row, row.data_domain_id), row), text(row.usage), text([row.security, row.isolation]), text([row.retention, row.cleanup]),
  ])));
  const quality = asRecords(blueprint.quality_attributes);
  if (quality.length) out.push(...list(quality.map(row => [text(row.requirement), text(labels(row.landing)),
    details(`质量约束 · ${String(row.qa_id)}`, row)].filter(Boolean).join(' · '))));

  chapter(VIEW_TITLES.runtime, 'runtime');
  out.push(...renderRuntime(view('runtime'), useCases, scenarios, acceptance, details, labels));

  chapter(VIEW_TITLES.development, 'development');
  const files = new Set(developmentNodes.flatMap(node => asStrings(asRecord(node.contracts)?.files)));
  const modules = new Set(developmentNodes.flatMap(node => {
    const contracts = asRecord(node.contracts);
    return [node.module, ...asRecords(contracts?.modules).map(module => module.name)].filter(nonEmptyString);
  }));
  if (files.size) {
    out.push(...paragraph([modules.size ? `${modules.size} 个涉及模块` : '', `${files.size} 个不同文件`].filter(Boolean).join('，') + '。'));
    for (const node of developmentNodes) {
      const paths = [...new Set(asStrings(asRecord(node.contracts)?.files))];
      if (!paths.length) continue;
      const groups = [...new Set(paths.map(file => path.posix.dirname(file)))];
      const title = labelOf(node, node.node_id);
      out.push(...heading(title), ...paragraph(node.responsibilities ?? node.target_state ?? node.description));
      if (paths.length > 4) out.push(`<details><summary>${text(groups.join('、'))}（${paths.length} 个文件）</summary>`, '',
        ...fenced(renderFileTree(paths), 'text'), '</details>', '');
      else out.push(...fenced(renderFileTree(paths), 'text'));
      out.push(details(`文件声明 · ${String(node.node_id)}`, node), '');
    }
  }
  const methodGroups = new Map<string, Map<string, BlueprintRecord>>();
  for (const node of developmentNodes) for (const api of asRecords(asRecord(node.contracts)?.interfaces)) {
    if (!nonEmptyString(api.class)) continue;
    const methods = methodGroups.get(api.class) ?? new Map<string, BlueprintRecord>();
    for (const method of asRecords(api.methods)) if (nonEmptyString(method.name)) {
      const key = JSON.stringify([method.name, method.description, method.params, method.return]);
      if (!methods.has(key)) methods.set(key, method);
    }
    if (methods.size) methodGroups.set(api.class, methods);
  }
  if (methodGroups.size) {
    const methods = [...methodGroups.values()].reduce((total, group) => total + group.size, 0);
    out.push(...heading(`接口摘要（${methodGroups.size} 个类，${methods} 个方法）`),
      ...[...methodGroups].flatMap(([name, rows]) => [
        ...heading(name, '####'), ...list([...rows.values()].map(row => [
          details(`${String(row.name)}`, row), text(row.description),
        ].filter(Boolean).join(' · '))),
      ]));
  }
  const assets = decisions.filter(row => row.kind === 'component_asset_selection');
  if (assets.length) out.push(...heading('组件选型'), ...table(['目标', '选择', '已有资产', '理由'], assets.map(row => {
    const ref = words(row.target_ref);
    const id = detailId(ref);
    const title = businessTitle(row, row.decision_id) || businessTitle(designIndex.get(ref), id) || id || '组件选型';
    return [decisionLink(title, row), text(ASSET_CHOICES[String(row.asset_resolution)] ?? row.asset_resolution),
      text(row.component_ref), text(row.rationale)];
  })));

  chapter(VIEW_TITLES.deployment, 'deployment');
  const deployment = view('deployment');
  out.push(...paragraph(deployment?.target_state ?? deployment?.description ?? deployment?.current_state));
  const runtimeLocations = asRecords(deployment?.nodes);
  if (runtimeLocations.length) out.push(...list(runtimeLocations.map(row => [
    details(labelOf(row, row.node_id), row), text(row.responsibilities ?? row.target_state ?? row.description), text(row.failure_impact),
  ].filter(Boolean).join(' · '))));
  for (const row of asRecords(deployment?.coordination)) out.push(...paragraph([row.counterpart, row.relation]));
  for (const { contract, row, name } of tables) {
    const schema = asRecord(contract.table_schema);
    const boundary = [schema?.database, row.security ?? schema?.security, row.account_scope ?? schema?.account_scope];
    if (boundary.some(present)) out.push(...paragraph([name, ...boundary].filter(present)));
  }

  out.push(...heading('7 怎么拆着做', '##'));
  const units = inputs.units.filter(item => item.binding === 'bound' && !item.retiredBy && item.unit);
  if (!inputs.units.length) out.push(...paragraph(review.delivery_order ?? '蓝图未列出独立交付单元。'));
  else if (!units.length) out.push(...paragraph('正式交付单元待完成当前蓝图绑定。'));
  for (const item of units) {
    const unit = item.unit!;
    const location = `../${item.id}/change-unit.yaml`;
    const dependencies = unit.requires?.map(row => row.from_change_unit_id ?? row.require_id).filter(Boolean);
    out.push(...heading(item.id), ...paragraph(unit.purpose),
      ...list([words(unit.provides?.map(row => row.description)) && `交付 · ${text(unit.provides?.map(row => row.description))}`,
        dependencies?.length ? `依赖 · ${text(dependencies)}` : '',
        words(unit.safe_intermediate_state?.description) && `安全中间态 · ${text(unit.safe_intermediate_state.description)}`,
        localLink(`CU 明细 · ${item.id}`, location)]));
  }

  out.push(...heading('8 怎么算做完', '##'));
  for (const group of acceptance) {
    out.push(...heading(labelOf(group.target, detailId(group.address))),
      ...table(['验收', '操作与输入', '可观察结果', '验证重点'], group.rows.map(({ row }) =>
        [details(String(row.id), row), text(row.verification_steps ?? row.scenario),
          text(acceptanceResult(row)), text([row.ut_focus, row.device_focus])]), [1, 3]));
  }
  if (gaps.length) out.push(...heading('待定问题及解锁条件'), ...table(['问题', '状态', '适用时点', '责任方', '解锁条件'], gaps.map(row => [
    gapLink(row, false), GAP_STATES[String(row.status)], text(whenNeeded(row)), text(labels(row.owner)), text(row.unlock_condition),
  ])));
  out.push(...list([details('打开设计原件'), inputs.closureExists ? localLink('组件施工完成情况', './component-closure.md') : '']));
  return out.join('\n').replace(/(^## [1-8] .+\n\n)(?=## [1-8] )/gm, '$1蓝图尚未说明此项。\n\n');
}
