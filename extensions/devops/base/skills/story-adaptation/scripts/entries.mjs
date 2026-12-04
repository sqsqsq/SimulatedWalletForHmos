#!/usr/bin/env node
/**
 * 2.0 插件宿主入口只读核验：消费 Framework 原生 CLI `extension.ts inspect devops --json` 核启用态与已物化宿主桥。
 *
 * 旧 1.x 的 `plan` / `materialize` / `initSkillBridgeHook` 已随 S42 退出，物化统一归 Framework 原生 `extension.ts install/materialize`。
 * 用法：node entries.mjs --project-root <工程根> --action check
 * 输出 JSON；退出 0 通过，1 核对不符，2 参数、布局或依赖错误。
 */
import { spawnSync } from 'node:child_process';
import * as fs from 'node:fs';
import * as path from 'node:path';
import { fileURLToPath } from 'node:url';

function configuredExtensionDir(absRoot) {
  try {
    const raw = JSON.parse(fs.readFileSync(path.join(absRoot, 'framework.config.json'), 'utf8'));
    const dir = String(raw?.paths?.extension_dir ?? '').trim();
    return dir || 'doc/extensions';
  } catch {
    return 'doc/extensions';
  }
}

/** 通过 Framework 原生 `extension.ts inspect devops --json` 取得只读检查结果。 */
export function inspectDevopsExtension(root) {
  const absRoot = path.resolve(root);
  const harness = path.join(absRoot, 'framework', 'harness');
  const script = path.join(harness, 'scripts', 'extension.ts');
  const reg = path.join(harness, 'node_modules', 'ts-node', 'register', 'transpile-only');
  if (!fs.existsSync(script) || !fs.existsSync(path.join(harness, 'node_modules', 'ts-node'))) {
    throw new Error(`找不到目标工程的 framework/harness/scripts/extension.ts 或 ts-node 依赖（${absRoot}）`);
  }
  const proc = spawnSync(
    process.execPath,
    ['-r', reg, script, 'inspect', 'devops', '--project-root', absRoot, '--json'],
    { cwd: harness, encoding: 'utf8', maxBuffer: 16 * 1024 * 1024 },
  );
  if (proc.error) throw new Error(`执行原生 extension.ts inspect 失败：${proc.error.message}`);
  const out = String(proc.stdout ?? '').trim();
  const start = out.indexOf('{');
  if (proc.status !== 0 || start < 0) {
    throw new Error(`原生 extension.ts inspect devops --json 失败（退出 ${proc.status}）：${(proc.stderr || out).trim()}`);
  }
  let parsed;
  try {
    parsed = JSON.parse(out.slice(start));
  } catch (e) {
    throw new Error(`原生 extension.ts inspect JSON 解析失败：${e?.message ?? e}`);
  }
  if (!parsed?.inspection || typeof parsed.inspection !== 'object') {
    throw new Error('原生 extension.ts inspect 返回缺少 inspection 对象');
  }
  return parsed.inspection;
}

/** 写后只读核验：devops 插件处于已启用、无待升状态，且原生宿主桥全部有效。 */
function entryCheck(root) {
  const absRoot = path.resolve(root);
  const extDir = configuredExtensionDir(absRoot);
  const extRoot = path.join(absRoot, ...extDir.split('/'));
  if (!fs.existsSync(path.join(extRoot, 'devops', 'manifest.yaml'))) {
    throw new Error(`未检测到 2.0 插件清单 ${extDir}/devops/manifest.yaml：请由 Framework 原生 extension.ts install 安装正式插件`);
  }
  const inspect = inspectDevopsExtension(absRoot);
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
