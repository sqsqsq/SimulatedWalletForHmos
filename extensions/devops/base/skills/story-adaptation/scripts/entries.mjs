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

/** 通过 Framework 原生纯只读 `inspectInstanceExtensions` 核启用态、待升状态、已选宿主桥与 findings（零写副作用）。 */
export function evaluateDevopsEntries(root) {
  const native = loadNative(root);
  const inspect = native.module('scripts/utils/extension-inspect.ts').inspectInstanceExtensions(native.root, native.frameworkRoot, { ability: 'devops' });
  const extDir = inspect.extensionRoot;
  if (!extDir || !fs.existsSync(path.join(native.root, ...extDir.split('/'), 'devops', 'manifest.yaml'))) {
    const dirErr = (inspect.manifestErrors ?? []).find(e => e.code === 'extension_dir_path')?.message;
    throw new Error(dirErr ?? `未检测到 2.0 插件清单 ${extDir ?? 'doc/extensions'}/devops/manifest.yaml：请由 Framework 原生 extension.ts install 安装正式插件`);
  }
  const inst = (inspect.installations ?? []).find(item => item.ability === 'devops') ?? null;
  const fmtFinding = f => `${f.message}${f.suggestion ? `（${f.suggestion}）` : ''}`;
  const findings = inspect.findings ?? [];
  const unsupported = findings.filter(f => f.code === 'extension_bridge_adapter_unsupported').map(fmtFinding);
  const findingPaths = new Set(findings.map(f => f.path).filter(Boolean));
  const bridgeRows = (inspect.rows ?? []).filter(r => r.type === 'bridge' && r.ability === 'devops');
  const presentBridges = bridgeRows.filter(r => r.status === 'present').map(r => r.source);
  const problems = [
    ...(inspect.manifestErrors ?? []).map(e => `manifest：${e.code} ${e.message}`),
    ...(!inst ? ['未检测到 devops 插件安装']
      : [...(inst.pendingUpgrade ? [inst.pendingUpgrade] : inst.state !== 'enabled' ? [`devops 未处于已启用状态（state=${inst.state}）`] : []),
        ...(inst.activation?.failure ? [inst.activation.failure] : [])]),
    ...findings.filter(f => f.code && f.code !== 'extension_bridge_adapter_unsupported').map(fmtFinding),
    ...bridgeRows.filter(r => r.status !== 'present' && !findingPaths.has(r.source)).map(r => `扩展 Skill 桥接未就位（status=${r.status}）：${r.source}`),
  ];
  if (!problems.length && !presentBridges.length) {
    problems.push(unsupported.length
      ? `未检测到已物化且就位（present）的 devops 宿主入口桥（没有可用桥，不能完成适配）：${unsupported.join('；')}`
      : '未检测到已物化且就位（present）的 devops 宿主入口桥（请确认 materialized_adapters 并执行 extension.ts materialize）');
  }
  return {
    enabled: Boolean(inst && inst.state === 'enabled' && !inst.pendingUpgrade),
    state: inst?.state ?? 'missing', pending_upgrade: inst?.pendingUpgrade ?? null,
    present_bridges: presentBridges, unsupported, problems, warnings: unsupported,
  };
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const argv = process.argv.slice(2), opt = k => { const i = argv.indexOf(k); return i >= 0 ? argv[i + 1] : undefined; };
  const root = opt('--project-root'), action = opt('--action');
  try {
    if (action === 'plan' || action === 'materialize') throw new Error(`已退出旧 1.x --action ${action}：2.0 宿主入口物化由 Framework 原生 extension.ts install/materialize 承担，本脚本仅保留只读 --action check`);
    if (!root || action !== 'check') throw new Error('用法：--project-root <工程根> --action check');
    const { present_bridges, unsupported, problems, warnings } = evaluateDevopsEntries(root);
    process.stdout.write(`${JSON.stringify({ present_bridges, unsupported, problems, warnings }, null, 1)}\n`);
    process.exitCode = problems.length ? 1 : 0;
  } catch (e) {
    process.stderr.write(`[entries] ${e?.message ?? e}\n`);
    process.exitCode = 2;
  }
}
