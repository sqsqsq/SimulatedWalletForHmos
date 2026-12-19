#!/usr/bin/env node
/**
 * 2.0 插件宿主入口只读核验：经原生纯只读 `inspectInstanceExtensions` 核启用态、已选绑定、文件摘要与已物化宿主桥。
 *
 * 只读铁律（防 I-24 复发）：
 * - 本脚本绝不调用会触发清理/写盘副作用的 `extension.ts inspect` CLI 或 `prepare-skill`；
 * - 仅调用 `framework/harness/scripts/utils/extension-inspect.ts` 导出的纯只读 `inspectInstanceExtensions`，
 *   并辅以只读 `readFileSync` / `parseYaml` 核对绑定文件摘要、旧 overlay 残留与 `adapted_for` 游标。
 *
 * 用法：node entries.mjs --project-root <工程根> --action check
 * 输出 JSON（含 status: ready | not_adapted | missing_bridge | disabled | corrupt_manifest）；
 * 退出 0 通过（ready / not_adapted 且无 problems），1 核对不符，2 参数、布局或依赖错误。
 */
import * as fs from 'node:fs';
import * as path from 'node:path';
import { fileURLToPath } from 'node:url';
import { loadNative } from '../../../hooks/shared/framework-access.mjs';
import { sha256Hex } from '../../../hooks/shared/paths.mjs';
import { parseYaml } from '../../../hooks/shared/yaml.mjs';

const RETIRED_OVERLAY_RE = /^base\/rules\/[a-z0-9_-]+-rules\.overlay\.yaml$/i;

function readManifestReadOnly(absPath, projectRoot) {
  if (!fs.existsSync(absPath)) return { exists: false, doc: null, error: null };
  try {
    const doc = parseYaml(fs.readFileSync(absPath, 'utf-8'), { filePath: absPath, projectRoot });
    if (!doc || typeof doc !== 'object' || Array.isArray(doc)) {
      return { exists: true, doc: null, error: `${absPath} 根节点不是 YAML 映射` };
    }
    return { exists: true, doc, error: null };
  } catch (e) {
    return { exists: true, doc: null, error: String(e?.message ?? e) };
  }
}

/** 通过 Framework 原生纯只读 `inspectInstanceExtensions` 核启用态、待升状态、已选绑定摘要、已选宿主桥与 findings（零写副作用）。 */
export function evaluateDevopsEntries(root) {
  const native = loadNative(root);
  const inspect = native.module('scripts/utils/extension-inspect.ts').inspectInstanceExtensions(native.root, native.frameworkRoot, { ability: 'devops' });
  const extDir = inspect.extensionRoot;
  const pluginDir = extDir ? path.join(native.root, ...extDir.split('/'), 'devops') : null;
  const pluginManifestPath = pluginDir ? path.join(pluginDir, 'manifest.yaml') : null;
  if (!extDir || !pluginManifestPath || !fs.existsSync(pluginManifestPath)) {
    const dirErr = (inspect.manifestErrors ?? []).find(e => e.code === 'extension_dir_path')?.message;
    throw new Error(dirErr ?? `未检测到 2.0 插件清单 ${extDir ?? 'doc/extensions'}/devops/manifest.yaml：请由 Framework 原生 extension.ts install 安装正式插件`);
  }

  const hostManifestPath = path.join(native.root, ...extDir.split('/'), 'manifest.yaml');
  const bizManifestPath = path.join(pluginDir, 'knowledge', 'manifest.yaml');
  const pluginParsed = readManifestReadOnly(pluginManifestPath, native.root);
  const hostParsed = readManifestReadOnly(hostManifestPath, native.root);
  const bizParsed = readManifestReadOnly(bizManifestPath, native.root);

  const inst = (inspect.installations ?? []).find(item => item.ability === 'devops') ?? null;
  const fmtFinding = f => `${f.message}${f.suggestion ? `（${f.suggestion}）` : ''}`;
  const findings = inspect.findings ?? [];
  const unsupported = findings.filter(f => f.code === 'extension_bridge_adapter_unsupported').map(fmtFinding);
  const findingPaths = new Set(findings.map(f => f.path).filter(Boolean));
  const rows = inspect.rows ?? [];
  const bridgeRows = rows.filter(r => r.type === 'bridge' && r.ability === 'devops');
  const presentBridges = bridgeRows.filter(r => r.status === 'present').map(r => r.source);
  const bindingRows = rows.filter(r => r.ability === 'devops' && Boolean(r.bindingId));
  const activeBindings = bindingRows
    .filter(r => r.state === 'scheduled')
    .map(r => ({ id: r.bindingId, at: r.at ?? null, phase: r.phase ?? null, type: r.type, source: r.source }));

  const hostPlugin = hostParsed.doc?.plugins?.devops ?? null;
  const hostFiles = hostPlugin && typeof hostPlugin.files === 'object' ? hostPlugin.files : {};
  const hostBindings = hostPlugin && typeof hostPlugin.bindings === 'object' ? hostPlugin.bindings : {};
  const declaredBindings = pluginParsed.doc?.bindings && typeof pluginParsed.doc.bindings === 'object' ? pluginParsed.doc.bindings : {};
  const scheduledSet = new Set(activeBindings.map(b => b.id));

  // 即使版本号相同，也逐项只读核对已选绑定的磁盘文件存在性与 SHA-256（与宿主清单 files 摘要交叉核对）
  const selectedBindings = [];
  const bindingDigestProblems = [];
  for (const [id, decl] of Object.entries(declaredBindings)) {
    const selected = Object.hasOwn(hostBindings, id) ? Boolean(hostBindings[id]) : Boolean(decl?.enabled_by_default);
    const ref = typeof decl?.ref === 'string' ? decl.ref : null;
    const absRef = ref ? path.join(pluginDir, ...ref.split('/')) : null;
    const exists = Boolean(absRef && fs.existsSync(absRef) && fs.statSync(absRef).isFile());
    const fileSha = exists ? sha256Hex(fs.readFileSync(absRef)) : null;
    const recordedSha = ref && typeof hostFiles[ref] === 'string' ? hostFiles[ref] : null;
    const digestMatchesHost = recordedSha ? fileSha === recordedSha : null;
    selectedBindings.push({
      id,
      at: decl?.at ?? null,
      phase: decl?.phase ?? null,
      kind: decl?.kind ?? null,
      ref,
      selected,
      scheduled: scheduledSet.has(id),
      file_sha256: fileSha,
      digest_matches_host: digestMatchesHost,
    });
    if (inst?.state === 'enabled' && selected && !exists) {
      bindingDigestProblems.push(`已选绑定 ${id} 引用的文件缺失：${ref}`);
    } else if (inst?.state === 'enabled' && selected && digestMatchesHost === false) {
      bindingDigestProblems.push(`已选绑定 ${id} 文件摘要与宿主受管记录不一致：${ref}`);
    }
  }

  // 检测已退出的旧 2.0.9 phase_rules_overlays / harness.* 残留
  const retiredOverlays = [];
  for (const row of rows) {
    if (row.ability === 'devops' && row.type === 'phase_rules_overlay') {
      retiredOverlays.push(`overlay 绑定未退出：${row.source}`);
    } else if (row.ability === 'devops' && typeof row.at === 'string' && row.at.startsWith('harness.')) {
      retiredOverlays.push(`已退出的 harness 绑定残留：${row.bindingId ?? row.source}（${row.at}）`);
    }
  }
  for (const relFile of Object.keys(hostFiles)) {
    if (RETIRED_OVERLAY_RE.test(relFile)) {
      retiredOverlays.push(`宿主清单仍记录已退出 overlay 文件：${relFile}`);
    }
  }
  const rulesDir = path.join(pluginDir, 'base', 'rules');
  if (fs.existsSync(rulesDir) && fs.statSync(rulesDir).isDirectory()) {
    for (const name of fs.readdirSync(rulesDir)) {
      if (RETIRED_OVERLAY_RE.test(`base/rules/${name}`)) {
        retiredOverlays.push(`磁盘残留已退出 overlay 文件：base/rules/${name}`);
      }
    }
  }

  const manifestErrors = [
    ...(inspect.manifestErrors ?? []).map(e => `manifest：${e.code} ${e.message}`),
    ...(pluginParsed.error ? [`插件清单损坏：${pluginParsed.error}`] : []),
    ...(hostParsed.error ? [`宿主清单损坏：${hostParsed.error}`] : []),
  ];

  const isDisabled = Boolean(inst && inst.state === 'installed' && !inst.pendingUpgrade && hostPlugin?.enabled === false);
  const problems = [...manifestErrors];
  if (!inst) {
    problems.push('未检测到 devops 插件安装');
  } else if (inst.pendingUpgrade) {
    problems.push(inst.pendingUpgrade);
  } else if (isDisabled) {
    problems.push('devops 插件已被宿主明确停用（enabled=false）');
    if (activeBindings.length) {
      problems.push(`devops 已停用但仍有绑定被调度：${activeBindings.map(b => b.id).join('、')}`);
    }
  } else if (inst.state !== 'enabled') {
    problems.push(`devops 未处于已启用状态（state=${inst.state}）`);
  }
  if (inst?.activation?.failure) problems.push(inst.activation.failure);
  problems.push(
    ...findings.filter(f => f.code && f.code !== 'extension_bridge_adapter_unsupported').map(fmtFinding),
    ...(!isDisabled ? bridgeRows.filter(r => r.status !== 'present' && !findingPaths.has(r.source)).map(r => `扩展 Skill 桥接未就位（status=${r.status}）：${r.source}`) : []),
    ...bindingDigestProblems,
    ...retiredOverlays,
  );
  if (!isDisabled && !manifestErrors.length && !problems.length && !presentBridges.length) {
    problems.push(unsupported.length
      ? `未检测到已物化且就位（present）的 devops 宿主入口桥（没有可用桥，不能完成适配）：${unsupported.join('；')}`
      : '未检测到已物化且就位（present）的 devops 宿主入口桥（请确认 materialized_adapters 并执行 extension.ts materialize）');
  }

  const pkgVersion = typeof pluginParsed.doc?.version === 'string' ? pluginParsed.doc.version : (inst?.version ?? null);
  const adaptedFor = typeof bizParsed.doc?.adapted_for === 'string' ? bizParsed.doc.adapted_for : null;
  const hasBridgeIssue = !isDisabled && (
    findings.some(f => String(f.code ?? '').startsWith('extension_bridge_') && f.code !== 'extension_bridge_adapter_unsupported')
    || bridgeRows.some(r => r.status !== 'present')
    || presentBridges.length === 0
  );

  let status;
  if (manifestErrors.length) status = 'corrupt_manifest';
  else if (isDisabled) status = 'disabled';
  else if (hasBridgeIssue) status = 'missing_bridge';
  else if (!bizParsed.exists || !adaptedFor || (pkgVersion && adaptedFor !== pkgVersion)) status = 'not_adapted';
  else status = 'ready';

  return {
    status,
    enabled: Boolean(inst && inst.state === 'enabled' && !inst.pendingUpgrade),
    disabled: isDisabled,
    state: isDisabled ? 'disabled' : (inst?.state ?? 'missing'),
    version: pkgVersion,
    adapted_for: adaptedFor,
    pending_upgrade: inst?.pendingUpgrade ?? null,
    present_bridges: presentBridges,
    active_bindings: activeBindings,
    selected_bindings: selectedBindings,
    retired_overlays: retiredOverlays,
    unsupported,
    problems,
    warnings: unsupported,
  };
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const argv = process.argv.slice(2), opt = k => { const i = argv.indexOf(k); return i >= 0 ? argv[i + 1] : undefined; };
  const root = opt('--project-root'), action = opt('--action');
  try {
    if (action === 'plan' || action === 'materialize') throw new Error(`已退出旧 1.x --action ${action}：2.0 宿主入口物化由 Framework 原生 extension.ts install/materialize 承担，本脚本仅保留只读 --action check`);
    if (!root || action !== 'check') throw new Error('用法：--project-root <工程根> --action check');
    const res = evaluateDevopsEntries(root);
    process.stdout.write(`${JSON.stringify({
      status: res.status,
      state: res.state,
      enabled: res.enabled,
      disabled: res.disabled,
      version: res.version,
      adapted_for: res.adapted_for,
      present_bridges: res.present_bridges,
      active_bindings: res.active_bindings,
      selected_bindings: res.selected_bindings,
      retired_overlays: res.retired_overlays,
      unsupported: res.unsupported,
      problems: res.problems,
      warnings: res.warnings,
    }, null, 1)}\n`);
    process.exitCode = res.problems.length ? 1 : 0;
  } catch (e) {
    process.stderr.write(`[entries] ${e?.message ?? e}\n`);
    process.exitCode = 2;
  }
}
