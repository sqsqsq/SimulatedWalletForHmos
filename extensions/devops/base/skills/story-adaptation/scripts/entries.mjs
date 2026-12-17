#!/usr/bin/env node
/**
 * 2.0 插件宿主入口只读核验：经原生纯只读 `inspectInstanceExtensions` 核启用态与已物化宿主桥（不触发 `extension.ts` 清理分支，零写盘）。
 *
 * 旧 1.x 的 `plan` / `materialize` / `initSkillBridgeHook` 已随 S42 退出，物化统一归 Framework 原生 `extension.ts install/materialize`。
 * 用法：node entries.mjs --project-root <工程根> --action check
 * 输出 JSON；退出 0 通过，1 核对不符，2 参数、布局或依赖错误。
 */
import * as fs from 'node:fs';
import * as path from 'node:path';
import { fileURLToPath } from 'node:url';
import { loadNative } from '../../../hooks/shared/framework-access.mjs';

/** 通过 Framework 原生纯只读 `inspectInstanceExtensions` 取得 devops 安装检查结果（零写副作用）。 */
export function inspectDevopsExtension(root) {
  const native = loadNative(root);
  return native.module('scripts/utils/extension-inspect.ts')
    .inspectInstanceExtensions(native.root, native.frameworkRoot, { ability: 'devops' });
}

/**
 * 写后只读核验（唯一真源）：经原生纯只读 `inspectInstanceExtensions` 核启用态、待升状态、所有已选宿主桥的 `present` 实态与 findings；
 * 原生不支持桥接的 adapter 单列为 `unsupported` 不作阻断；两座已选桥缺任一座均进 `problems`。
 * 供 `entries.mjs --action check` 与 `adapt-scan.mjs`（--status / --check / --mark-adapted）共用。
 */
export function evaluateDevopsEntries(root) {
  const native = loadNative(root);
  const inspect = inspectDevopsExtension(native.root);
  const extDir = inspect.extensionRoot;
  if (!extDir || !fs.existsSync(path.join(native.root, ...extDir.split('/'), 'devops', 'manifest.yaml'))) {
    const dirErr = (inspect.manifestErrors ?? []).find(e => e.code === 'extension_dir_path')?.message;
    throw new Error(dirErr ?? `未检测到 2.0 插件清单 ${extDir ?? 'doc/extensions'}/devops/manifest.yaml：请由 Framework 原生 extension.ts install 安装正式插件`);
  }
  const installation = (inspect.installations ?? []).find(item => item.ability === 'devops') ?? null;
  const manifestProblems = (inspect.manifestErrors ?? []).map(e => `manifest：${e.code} ${e.message}`);
  const stateProblems = [];
  if (!installation) {
    stateProblems.push('未检测到 devops 插件安装');
  } else {
    if (installation.pendingUpgrade) stateProblems.push(installation.pendingUpgrade);
    else if (installation.state !== 'enabled') stateProblems.push(`devops 未处于已启用状态（state=${installation.state}）`);
    if (installation.activation?.failure) stateProblems.push(installation.activation.failure);
  }
  const unsupported = (inspect.findings ?? [])
    .filter(f => f.code === 'extension_bridge_adapter_unsupported')
    .map(f => `${f.message}${f.suggestion ? `（${f.suggestion}）` : ''}`);
  const findingProblems = (inspect.findings ?? [])
    .filter(f => f.code && f.code !== 'extension_bridge_adapter_unsupported')
    .map(f => `${f.message}${f.suggestion ? `（${f.suggestion}）` : ''}`);
  const bridgeRows = (inspect.rows ?? []).filter(r => r.type === 'bridge' && r.ability === 'devops');
  const presentBridges = bridgeRows.filter(r => r.status === 'present').map(r => r.source);
  const nonPresentRows = bridgeRows.filter(r => r.status !== 'present');
  const findingPaths = new Set((inspect.findings ?? []).map(f => f.path).filter(Boolean));
  const rowProblems = nonPresentRows
    .filter(r => !findingPaths.has(r.source))
    .map(r => `扩展 Skill 桥接未就位（status=${r.status}）：${r.source}`);
  const problems = [...manifestProblems, ...stateProblems, ...findingProblems, ...rowProblems];
  if (!problems.length && !unsupported.length && !presentBridges.length) {
    problems.push('未检测到已物化且就位（present）的 devops 宿主入口桥（请确认 materialized_adapters 并执行 extension.ts materialize）');
  }
  return {
    enabled: Boolean(installation && installation.state === 'enabled' && !installation.pendingUpgrade),
    state: installation?.state ?? 'missing',
    pending_upgrade: installation?.pendingUpgrade ?? null,
    present_bridges: presentBridges,
    unsupported,
    problems,
    warnings: unsupported,
  };
}

function entryCheck(root) {
  const res = evaluateDevopsEntries(root);
  return { problems: res.problems, warnings: res.warnings };
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const argv = process.argv.slice(2);
  const opt = k => { const i = argv.indexOf(k); return i >= 0 ? argv[i + 1] : undefined; };
  const root = opt('--project-root');
  const action = opt('--action');
  try {
    if (action === 'plan' || action === 'materialize') {
      throw new Error(`已退出旧 1.x --action ${action}：2.0 宿主入口物化由 Framework 原生 extension.ts install/materialize 承担，本脚本仅保留只读 --action check`);
    }
    if (!root || action !== 'check') {
      throw new Error('用法：--project-root <工程根> --action check');
    }
    const out = entryCheck(root);
    process.stdout.write(`${JSON.stringify(out, null, 1)}\n`);
    process.exitCode = out.problems.length ? 1 : 0;
  } catch (e) {
    process.stderr.write(`[entries] ${e?.message ?? e}\n`);
    process.exitCode = 2;
  }
}
