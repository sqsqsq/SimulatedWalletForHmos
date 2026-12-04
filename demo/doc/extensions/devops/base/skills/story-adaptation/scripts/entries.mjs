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

/** 写后只读核验：经原生纯只读 `inspectInstanceExtensions` 沿原生有效配置定位扩展目录，核 devops 已启用、无待升状态且原生宿主桥全部有效。 */
function entryCheck(root) {
  const native = loadNative(root);
  const inspect = inspectDevopsExtension(native.root);
  const extDir = inspect.extensionRoot;
  if (!extDir || !fs.existsSync(path.join(native.root, ...extDir.split('/'), 'devops', 'manifest.yaml'))) {
    const dirErr = (inspect.manifestErrors ?? []).find(e => e.code === 'extension_dir_path')?.message;
    throw new Error(dirErr ?? `未检测到 2.0 插件清单 ${extDir ?? 'doc/extensions'}/devops/manifest.yaml：请由 Framework 原生 extension.ts install 安装正式插件`);
  }
  const installation = (inspect.installations ?? []).find(item => item.ability === 'devops');
  return {
    problems: [
      ...(inspect.manifestErrors ?? []).map(e => `manifest：${e.code} ${e.message}`),
      ...(!installation || installation.state !== 'enabled' || installation.pendingUpgrade
        ? [installation?.pendingUpgrade ?? 'devops 未处于已启用状态'] : []),
      ...(inspect.findings ?? []).filter(f => f.code?.startsWith('extension_bridge_')).map(f => f.message),
    ],
    warnings: [],
  };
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
