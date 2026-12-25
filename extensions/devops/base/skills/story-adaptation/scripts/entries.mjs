#!/usr/bin/env node
// 已装 devops 的只读状态：启用、待升、绑定、入口桥、受管文件。零写盘。知识和适配状态不在这里。
import * as fs from 'node:fs';
import * as path from 'node:path';
import { fileURLToPath } from 'node:url';
import { readExtension } from '../../../hooks/shared/framework-access.mjs';
import { sha256Hex } from '../../../hooks/shared/paths.mjs';
import { parseYaml } from '../../../hooks/shared/yaml.mjs';

const POLICY = 'story-policy';
const BRIDGE_UNSUPPORTED = 'extension_bridge_adapter_unsupported';
/** 宿主逐件报出的内容变化与缺件。影响哪项绑定由下面自己核，这里不重复当成安装问题 */
const FILE_FACTS = ['extension_file_modified', 'extension_file_missing', 'extension_dependency_missing'];

function readMapping(file, projectRoot) {
  if (!fs.existsSync(file)) return { doc: null, error: null };
  try {
    const doc = parseYaml(fs.readFileSync(file, 'utf-8'), { filePath: file, projectRoot });
    if (!doc || typeof doc !== 'object' || Array.isArray(doc)) throw new Error(`${file} 根节点不是 YAML 映射`);
    return { doc, error: null };
  } catch (e) {
    return { doc: null, error: String(e?.message ?? e) };
  }
}

/** 与宿主登记的摘要比。检出时只有换行变化的不算改动。 */
function fileState(file, recorded) {
  const st = fs.lstatSync(file, { throwIfNoEntry: false });
  if (!st?.isFile()) return 'missing';
  if (!recorded) return 'unregistered';
  const bytes = fs.readFileSync(file);
  if (sha256Hex(bytes) === recorded) return 'ok';
  const lf = bytes.toString('latin1').replace(/\r\n/g, '\n');
  return [lf, lf.replace(/\n/g, '\r\n')].some(t => sha256Hex(Buffer.from(t, 'latin1')) === recorded) ? 'ok' : 'changed';
}
const STATE_TEXT = { missing: '缺失', changed: '与安装时登记的内容不同', unregistered: '没有随安装登记' };

/**
 * - `selected_bindings`：清单声明的每项绑定及其启停、是否在调度；`unselected_bindings` 是没启用的那些；
 * - `broken_bindings`：已启用但引用文件或声明的依赖缺失、被改，或没有被调度；
 * - `drifted_files`：其余受管文件的缺失与改动，只提示，不影响安装状态；
 * - `policy_conflict`：企业要求的成文政策被关着，相关签收等有权者处理。
 */
export function evaluateDevopsEntries(root) {
  const nativeRoot = path.resolve(root), { status: read, data: inspect, reason } = readExtension(nativeRoot);
  if (read !== 'ok') throw new Error(`安装状态未核：${reason}`);
  const extDir = inspect.extensionRoot;
  const pluginDir = extDir ? path.join(nativeRoot, ...extDir.split('/'), 'devops') : null;
  const pluginManifestPath = pluginDir ? path.join(pluginDir, 'manifest.yaml') : null;
  if (!pluginManifestPath || !fs.existsSync(pluginManifestPath)) {
    const dirErr = (inspect.manifestErrors ?? []).find(e => e.code === 'extension_dir_path')?.message;
    throw new Error(dirErr ?? `未检测到 2.0 插件清单 ${extDir ?? 'doc/extensions'}/devops/manifest.yaml：请由 Framework 原生 extension.ts install 安装正式插件`);
  }
  const plugin = readMapping(pluginManifestPath, nativeRoot);
  const host = readMapping(path.join(nativeRoot, ...extDir.split('/'), 'manifest.yaml'), nativeRoot);
  const inst = (inspect.installations ?? []).find(item => item.ability === 'devops') ?? null;
  const isEnabled = inst?.state === 'enabled';

  // 入口桥
  const fmtFinding = f => `${f.message}${f.suggestion ? `（${f.suggestion}）` : ''}`;
  const findings = inspect.findings ?? [];
  const unsupported = findings.filter(f => f.code === BRIDGE_UNSUPPORTED).map(fmtFinding);
  const blocking = findings.filter(f => f.code && f.code !== BRIDGE_UNSUPPORTED && !FILE_FACTS.includes(f.code));
  const rows = (inspect.rows ?? []).filter(r => r.ability === 'devops');
  const bridgeRows = rows.filter(r => r.type === 'bridge');
  const bridges = bridgeRows.map(r => ({
    adapter: /^adapter=([^\s]+)/.exec(String(r.timing ?? ''))?.[1] ?? null, path: r.source, status: r.status, consumer: r.consumer ?? null,
  }));
  const bridgeAdapters = bridges.map(b => ({
    ...b, shared_with: [...new Set(bridges.filter(o => o.path === b.path && o.adapter && o.adapter !== b.adapter).map(o => o.adapter))],
  }));
  const presentBridges = [...new Set(bridgeRows.filter(r => r.status === 'present').map(r => r.source))];

  // 绑定与受管文件
  const hostPlugin = host.doc?.plugins?.devops ?? {};
  const recorded = hostPlugin.files ?? {};
  const switches = hostPlugin.bindings ?? {};
  const fileStates = new Map(Object.entries(recorded).map(([rel, sha]) => [rel, fileState(path.join(pluginDir, ...rel.split('/')), sha)]));
  const stateOf = rel => fileStates.get(rel) ?? fileState(path.join(pluginDir, ...rel.split('/')), null);
  const activeBindings = rows.filter(r => r.bindingId && r.state === 'scheduled')
    .map(r => ({ id: r.bindingId, at: r.at ?? null, phase: r.phase ?? null, type: r.type, source: r.source }));
  const selectedBindings = [], unselectedBindings = [], broken = [], requiredOff = [];
  const claimed = new Set();
  for (const [id, decl] of Object.entries(plugin.doc?.bindings ?? {})) {
    const row = {
      id, at: decl?.at ?? null, phase: decl?.phase ?? null, kind: decl?.kind ?? null, ref: decl?.ref ?? null,
      required: decl?.required === true, enabled_by_default: decl?.enabled_by_default !== false,
      selected: switches[id] === true, scheduled: activeBindings.some(b => b.id === id),
    };
    selectedBindings.push(row);
    if (!isEnabled) continue;
    if (!row.selected) {
      const reason = row.enabled_by_default || id === POLICY ? '原因未知' : '默认关闭，没有启用';
      const message = `${id} 未启用（${reason}）。保留现状，仅在获准时执行 extension.ts enable --ability devops --binding ${id}`;
      unselectedBindings.push({ id, ref: row.ref, at: row.at, required: row.required, reason, message });
      if (row.required && id !== POLICY) requiredOff.push(message);
      continue;
    }
    const needs = [row.ref, decl.describe, ...(decl.validation_inputs ?? []), ...(decl.description_inputs ?? [])];
    const bad = [...new Set(needs)].filter(rel => rel && stateOf(rel) !== 'ok');
    bad.forEach(rel => claimed.add(rel));
    broken.push(...bad.map(rel => ({ binding: id, path: rel, state: stateOf(rel), message: `已启用的绑定 ${id} 所用文件${STATE_TEXT[stateOf(rel)]}：${rel}` })));
    if (!bad.length && !row.scheduled) {
      broken.push({ binding: id, path: row.ref, state: 'not_scheduled',
        message: `${id} 已启用但未调度，请核对绑定与宿主时点：${rows.find(r => r.bindingId === id)?.status ?? row.ref}` });
    }
  }
  const driftedFiles = [...fileStates].filter(([rel, state]) => state !== 'ok' && !claimed.has(rel)).map(([rel, state]) => ({ path: rel, state }));
  const policy = unselectedBindings.find(b => b.id === POLICY);

  // 汇总
  const manifestErrors = [
    // 知识清单坏了由知识状态说，不算安装坏了
    ...(inspect.manifestErrors ?? []).filter(e => e.code !== 'knowledge_index').map(e => `manifest：${e.code} ${e.message}`),
    ...(plugin.error ? [`插件清单损坏：${plugin.error}`] : []),
    ...(host.error ? [`宿主清单损坏：${host.error}`] : []),
  ];
  const isDisabled = Boolean(inst?.state === 'installed' && !inst.pendingUpgrade && hostPlugin.enabled === false);
  const findingPaths = new Set(findings.map(f => f.path));
  const problems = [...manifestErrors];
  if (!inst) problems.push('未检测到 devops 插件安装');
  else if (inst.pendingUpgrade) problems.push(inst.pendingUpgrade);
  else if (isDisabled) {
    problems.push('devops 插件已被宿主明确停用（enabled=false）');
    if (activeBindings.length) problems.push(`devops 已停用但仍有绑定被调度：${activeBindings.map(b => b.id).join('、')}`);
  } else if (!isEnabled) problems.push(`devops 未处于已启用状态（state=${inst.state}）`);
  if (inst?.activation?.failure) problems.push(inst.activation.failure);
  problems.push(...blocking.map(fmtFinding));
  if (!isDisabled) {
    problems.push(...new Set(bridgeRows.filter(r => r.status !== 'present' && !findingPaths.has(r.source)).map(r => `扩展 Skill 桥接未就位（status=${r.status}）：${r.source}`)));
  }
  problems.push(...broken.map(b => b.message), ...requiredOff);
  if (isEnabled && !presentBridges.length) {
    problems.push(`未检测到已就位（present）的 devops 宿主入口桥${unsupported.length ? `：${unsupported.join('；')}` : '（请确认 materialized_adapters 并执行 extension.ts materialize）'}`);
  }
  const bridgeBroken = !isDisabled && (!presentBridges.length || bridgeRows.some(r => r.status !== 'present')
    || blocking.some(f => String(f.code).startsWith('extension_bridge_')));

  let status = 'ready';
  if (manifestErrors.length) status = 'corrupt_manifest';
  else if (!inst) status = 'not_installed';
  else if (inst.pendingUpgrade) status = 'pending_upgrade';
  else if (isDisabled) status = 'disabled';
  else if (!isEnabled) status = 'unavailable';
  else if (bridgeBroken) status = 'missing_bridge';
  else if (broken.some(b => b.state !== 'not_scheduled')) status = 'binding_drift';
  else if (broken.length || requiredOff.length) status = 'binding_unavailable';
  else if (problems.length) status = 'unavailable';

  return {
    status,
    enabled: Boolean(isEnabled && !inst.pendingUpgrade),
    disabled: isDisabled,
    state: isDisabled ? 'disabled' : (inst?.state ?? 'missing'),
    version: typeof plugin.doc?.version === 'string' ? plugin.doc.version : (inst?.version ?? null),
    pending_upgrade: inst?.pendingUpgrade ?? null,
    present_bridges: presentBridges,
    bridge_adapters: bridgeAdapters,
    active_bindings: activeBindings,
    selected_bindings: selectedBindings,
    unselected_bindings: unselectedBindings,
    broken_bindings: broken,
    drifted_files: driftedFiles,
    policy_conflict: policy ? {
      binding: POLICY, selected: false, reason: policy.reason, source: policy.ref,
      impact: '无法判断企业单是否必须交 Story，相关结果暂不能签收',
      owner: '工程中有权修改扩展启停的人',
      recover: `用 Framework 的扩展管理入口启用 ${POLICY}`,
    } : null,
    unsupported,
    problems,
    warnings: [
      ...unsupported,
      ...unselectedBindings.filter(b => !requiredOff.includes(b.message)).map(b => b.message),
      ...driftedFiles.map(f => `随包文件${STATE_TEXT[f.state]}：${f.path}`),
    ],
  };
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const argv = process.argv.slice(2), opt = k => { const i = argv.indexOf(k); return i >= 0 ? argv[i + 1] : undefined; };
  try {
    const root = opt('--project-root');
    if (!root || opt('--action') !== 'check') throw new Error('用法：--project-root <工程根> --action check [--text]。安装、物化与启停由 Framework 原生 extension.ts 承担');
    const res = evaluateDevopsEntries(root);
    console.log(argv.includes('--text') ? [res.status, ...res.problems, ...res.warnings].join('\n') : JSON.stringify(res, null, 1));
  } catch (e) {
    console.error(`[entries] ${e?.message ?? e}`);
    process.exitCode = 2;
  }
}
