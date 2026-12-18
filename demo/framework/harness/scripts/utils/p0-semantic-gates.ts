import * as fs from 'fs';
import * as path from 'path';
import { checkRequirementQuote } from './request-intake';
import type { CheckResult } from './types';
import { normalizeHylyreBack } from './planned-step-normalizer';

export interface AcCheckpoint {
  pre_screen?: string;
  pre_screen_element_id?: string;
  action?: { type?: string; target_element_id?: string; value_class?: string; mode?: string; side?: string };
  post_screen?: string;
  required_element_ids?: string[];
  forbidden_element_ids?: string[];
  assertions?: Array<{ element_id: string; exact_text: string }>;
}

export interface AcRequirementRef {
  source_path?: string;
  locator?: string;
  snippet?: string;
  // snippet_sha256 已退役（openspec runner-owned-machine-facts）：hash 是机器可派生
  // 事实，门禁自行读源文档验 snippet 逐字在场——存量 YAML 中的该字段被忽略，无需迁移。
}

export interface AcceptanceCriterion {
  id: string;
  priority?: string;
  ut_layer?: string;
  linked_flow?: string;
  description?: string;
  checkpoint?: AcCheckpoint;
  requirement_ref?: AcRequirementRef;
}

export interface AcceptanceFlowsDoc {
  flows: Record<string, string[]>;
  criteria: AcceptanceCriterion[];
}

function readAcceptanceFlows(supplied: unknown): AcceptanceFlowsDoc | null {
  if (!supplied || typeof supplied !== 'object') return null;
  try {
    const doc = supplied as {
      flows?: Record<string, { screens?: string[] } | string[]>;
      criteria?: AcceptanceCriterion[];
    };
    const flows: Record<string, string[]> = {};
    for (const [name, v] of Object.entries(doc?.flows ?? {})) {
      const screens = Array.isArray(v) ? v : v?.screens;
      if (Array.isArray(screens) && screens.every((s) => typeof s === 'string')) {
        flows[name] = screens as string[];
      }
    }
    return { flows, criteria: Array.isArray(doc?.criteria) ? doc!.criteria! : [] };
  } catch {
    return null;
  }
}

export function isP0DeviceInteractive(ac: AcceptanceCriterion): boolean {
  const layer = (ac.ut_layer ?? '').toLowerCase();
  return ac.priority === 'P0' && (layer === 'device' || layer === 'both');
}

const CHECKPOINT_ACTION_TYPES = new Set(['tap', 'touch', 'click', 'input', 'swipe', 'scroll', 'back']);

type CheckpointAction =
  | { kind: 'target'; target: string }
  | { kind: 'back'; mode: 'key' | 'swipe'; side?: 'LEFT' | 'RIGHT' };

function resolveCheckpointAction(action: AcCheckpoint['action']): CheckpointAction | null {
  if (!action || typeof action !== 'object') return null;
  if (action.type !== undefined && (typeof action.type !== 'string' || !CHECKPOINT_ACTION_TYPES.has(action.type.trim().toLowerCase()))) return null;
  const kind = action.type?.trim().toLowerCase();
  if (kind !== 'back') {
    const target = action.target_element_id;
    return typeof target === 'string' && target.trim() && action.mode === undefined && action.side === undefined
      ? { kind: 'target', target } : null;
  }
  if (action.target_element_id !== undefined) return null;
  const back = normalizeHylyreBack(action);
  return back && { kind: 'back', ...back };
}

function checkpointComplete(cp: AcCheckpoint | undefined): boolean {
  return Boolean(
    cp &&
      cp.pre_screen &&
      cp.post_screen &&
      (cp.pre_screen_element_id === undefined || typeof cp.pre_screen_element_id === 'string' && cp.pre_screen_element_id.trim()) &&
      resolveCheckpointAction(cp.action) &&
      Array.isArray(cp.required_element_ids) &&
      cp.required_element_ids.length > 0 &&
      (cp.assertions === undefined || Array.isArray(cp.assertions) && cp.assertions.length > 0
        && cp.assertions.every(assertion => typeof assertion?.exact_text === 'string' && !!assertion.exact_text.trim()
          && typeof assertion.element_id === 'string' && cp.required_element_ids!.includes(assertion.element_id))
        && new Set(cp.assertions.map(assertion => JSON.stringify([assertion.element_id, assertion.exact_text]))).size === cp.assertions.length),
  );
}

/** Build a screen chain only where approved linked checkpoints place every screen unambiguously. */
export function projectAcceptanceFlows(criteria: readonly AcceptanceCriterion[]): Record<string, string[]> {
  const flows = new Map<string, string[]>();
  const groups = new Map<string, AcceptanceCriterion[]>();
  for (const row of criteria.filter(isP0DeviceInteractive)) {
    if (!row.linked_flow) continue;
    const group = groups.get(row.linked_flow) ?? [];
    group.push(row);
    groups.set(row.linked_flow, group);
  }
  for (const [id, rows] of groups) {
    if (rows.some(row => !checkpointComplete(row.checkpoint))) continue;
    const checkpoints = rows.map(row => row.checkpoint!);
    const edges = new Map<string, string>();
    const screens = new Set(checkpoints.flatMap(cp => [cp.pre_screen!, cp.post_screen!]));
    const forwardScreens = new Set(checkpoints.filter(cp => resolveCheckpointAction(cp.action)?.kind === 'target')
      .flatMap(cp => [cp.pre_screen!, cp.post_screen!]));
    if (checkpoints.some(cp => {
      if (cp.pre_screen === cp.post_screen) return false;
      if (resolveCheckpointAction(cp.action)?.kind === 'back' && forwardScreens.has(cp.pre_screen!) && forwardScreens.has(cp.post_screen!)) return false;
      if (edges.has(cp.pre_screen!) && edges.get(cp.pre_screen!) !== cp.post_screen) return true;
      edges.set(cp.pre_screen!, cp.post_screen!);
      return false;
    })) continue;
    const incoming = new Set(edges.values());
    const starts = [...screens].filter(screen => !incoming.has(screen));
    if (starts.length !== 1) continue;
    const chain = new Set<string>();
    let screen: string | undefined = starts[0];
    while (screen !== undefined && !chain.has(screen)) {
      chain.add(screen);
      screen = edges.get(screen);
    }
    if (screen === undefined && chain.size === screens.size) flows.set(id, [...chain]);
  }
  return Object.fromEntries(flows);
}

export function evaluateAcceptanceFlowStructure(projectRoot: string, supplied: unknown, mode: 'declared' | 'blueprint' = 'declared'): CheckResult[] {
  const id = 'acceptance_flow_structure';
  const description = '蓝图已声明的设备 checkpoint、屏链和用户引文';
  const doc = readAcceptanceFlows(supplied);
  if (!doc) {
    return [{ id, category: 'structure', description, severity: 'MINOR', status: 'SKIP', details: '当前蓝图未提供可核对的验收内容。' }];
  }
  const p0 = doc.criteria.filter(ac => isP0DeviceInteractive(ac) && ac.checkpoint !== undefined);
  const failures: string[] = [];
  if (p0.length === 0) {
    return [{ id, category: 'structure', description, severity: 'BLOCKER', status: 'PASS', details: '无 P0 UI 交互型 AC，UI checkpoint/flows 约束不适用；设备义务另按原生步骤核验。' }];
  }

  // ① P0 交互 AC 必须有完整结构化 checkpoint（纯自然语言锚点 FAIL——rev3 起 P0 不降级）
  for (const ac of p0) {
    if (!checkpointComplete(ac.checkpoint)) {
      failures.push(`${ac.id}：缺完整结构化 checkpoint（pre_screen/action/post_screen/required_element_ids）；控件动作填 target_element_id，系统返回填 type: back，边缘返回填 type: back、mode: swipe、side: LEFT 或 RIGHT。`);
    }
  }

  // ①' plan 07a41ec6 T2：checkpoint.action.type 必须是可绑定动作——assert_visible 之类不是动作，
  //    结构上永远绑不到 StepResult；在 spec 期就报，不等跑完真机。
  for (const ac of p0) {
    const type = ac.checkpoint?.action?.type;
    if (typeof type === 'string' && type.trim() && !CHECKPOINT_ACTION_TYPES.has(type.trim().toLowerCase())) {
      failures.push(
        `${ac.id}：checkpoint.action.type=${type.trim()} 不是可绑定动作（可用：${[...CHECKPOINT_ACTION_TYPES].join('/')}）；` +
          'assert_visible 类改为指定触发动作，并把要看见的元素放进 required_element_ids',
      );
    }
  }

  // ② requirement_ref 验存：snippet 忽略空白后逐字存在于源文档。
  //    snippet_sha256 已退役——hash 是机器可派生事实，不让 agent 用 shell 计算再抄写
  //    （宿主实锤 20260815：无 shell 权限的 headless agent 在此烧掉整个 attempt）；
  //    存量 YAML 里的该字段被忽略，不校验、不要求迁移。
  for (const ac of p0) {
    const ref = ac.requirement_ref;
    if (mode === 'blueprint' && ref === undefined) continue; // Projection can fill a uniquely derivable source reference.
    if (typeof ref?.source_path !== 'string' || !ref.source_path || typeof ref.snippet !== 'string' || !ref.snippet.trim()) {
      failures.push(`${ac.id}：缺 requirement_ref{source_path,snippet}`);
      continue;
    }
    const abs = path.resolve(projectRoot, ref.source_path);
    if (!abs.startsWith(path.resolve(projectRoot) + path.sep) || !fs.existsSync(abs)) {
      failures.push(`${ac.id}：requirement_ref.source_path 不存在：${ref.source_path}`);
      continue;
    }
    let sourceText: string;
    try { sourceText = fs.readFileSync(abs, 'utf-8'); }
    catch { failures.push(`${ac.id}：requirement_ref.source_path 不可读取：${ref.source_path}`); continue; }
    if (checkRequirementQuote(ref.snippet, sourceText) !== 'ok') {
      failures.push(`${ac.id}：requirement_ref.snippet 在源文档中不存在（引文伪造/漂移）`);
    }
  }

  // ③ flows 三约束：每条边被 ≥1 P0 checkpoint 拥有；checkpoint 边必须在其 flow 中相邻；
  //    flow=checkpoint edges 有序合成（无 AC 支撑的跳边 FAIL）
  const edgeOwners = new Map<string, string[]>();
  const ownedFlows = new Set<string>();
  for (const ac of p0) {
    if (!checkpointComplete(ac.checkpoint)) continue;
    const cp = ac.checkpoint!;
    const containing = Object.entries(doc.flows).filter(([, flow]) => flow.includes(cp.pre_screen!) && flow.includes(cp.post_screen!));
    const adjacent = containing.filter(([, flow]) => {
      const delta = flow.indexOf(cp.post_screen!) - flow.indexOf(cp.pre_screen!);
      return delta === 0 || delta === 1 || delta < 0 && resolveCheckpointAction(cp.action)?.kind === 'back';
    });
    const declared = mode === 'blueprint' ? containing.filter(([flowName]) => ac.linked_flow === flowName) : containing;
    if (declared.length && !adjacent.length) failures.push(`${ac.id}：checkpoint 边 ${cp.pre_screen}→${cp.post_screen} 是无 AC 支撑的跳边（声明屏链中二者不相邻）`);
    for (const [flowName] of adjacent) {
      if (mode !== 'blueprint' || ac.linked_flow === flowName) ownedFlows.add(flowName);
      if (cp.pre_screen !== cp.post_screen) {
        const key = `${flowName}|${cp.pre_screen}>${cp.post_screen}`;
        edgeOwners.set(key, [...(edgeOwners.get(key) ?? []), ac.id]);
      }
    }
  }
  for (const [flowName, screens] of Object.entries(doc.flows)) {
    if (!ownedFlows.has(flowName)) continue;
    for (let i = 0; i + 1 < screens.length; i++) {
      const key = `${flowName}|${screens[i]}>${screens[i + 1]}`;
      if (!edgeOwners.has(key)) failures.push(`flow ${flowName}：边 ${screens[i]}→${screens[i + 1]} 无任何 P0 AC checkpoint 拥有（流程节点缺证据主体）`);
    }
  }

  if (failures.length > 0) {
    return [{
      id, category: 'structure', description,
      severity: 'BLOCKER', status: 'FAIL',
      repair_owner: 'external',
      details: `P0 结构化流程模型不完整（${failures.length} 项）：\n` + failures.join('\n'),
      suggestion:
        '为每个 P0 交互 AC 补 checkpoint（pre/action/post/required）与 requirement_ref（source_path + 源文档逐字 snippet）；' +
        'flows 可选；若声明屏链，每条边须由 ≥1 P0 AC 拥有。',
    }];
  }
  return [{
    id, category: 'structure', description,
    severity: 'BLOCKER', status: 'PASS',
    details: `P0 交互 AC ${p0.length} 条 checkpoint/引文/flow 合成全部合法。`,
  }];
}
