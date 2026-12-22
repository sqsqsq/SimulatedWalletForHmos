#!/usr/bin/env node
// 纯只读 inspectInstanceExtensions，按用途区分未选择、已选但损坏/未调度、本次需要而缺失。零写盘。
import { parseBizKnowledgeManifest } from '../../../hooks/shared/knowledge.mjs';
import { spawnSync } from 'node:child_process';
import * as fs from 'node:fs';
import * as path from 'node:path';
import { fileURLToPath } from 'node:url';
import { loadNative } from '../../../hooks/shared/framework-access.mjs';
import { sha256Hex } from '../../../hooks/shared/paths.mjs';
import { parseYaml } from '../../../hooks/shared/yaml.mjs';

export const VALID_PURPOSES = new Set(['general', 'local_story', 'archive', 'policy', 'validation', 'tools', 'usage']);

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

export function readAdaptation(root, dir, manifest) {
  if (!fs.existsSync(manifest)) return { doc: {}, entries: null, error: null };
  try {
    const { entries, ...doc } = parseBizKnowledgeManifest(root, dir, manifest);
    return { doc, entries, error: null };
  } catch (error) {
    return { doc: {}, entries: null, error: error.message };
  }
}

function readPriorHostManifest(projectRoot, extDir, currentHostText) {
  const topRes = spawnSync('git', ['-C', projectRoot, 'rev-parse', '--show-toplevel'], { encoding: 'utf8' });
  if (topRes.status !== 0 || !topRes.stdout) return null;
  const gitTop = fs.realpathSync(topRes.stdout.trim());
  const relRoot = path.relative(gitTop, fs.realpathSync(projectRoot)).split(path.sep).join('/');
  if (relRoot.startsWith('..')) return null;
  const prefix = relRoot && relRoot !== '.' ? `${relRoot}/` : '';
  const relManifest = `${prefix}${extDir.replace(/\\/g, '/').replace(/^\/+|\/+$/g, '')}/manifest.yaml`;
  const blobRes = spawnSync('git', ['-C', gitTop, 'cat-file', '-p', `HEAD:${relManifest}`], { encoding: 'utf8' });
  if (blobRes.status !== 0 || typeof blobRes.stdout !== 'string' || !blobRes.stdout.trim()) return null;
  if (currentHostText !== null && blobRes.stdout.replace(/\r\n/g, '\n') === currentHostText.replace(/\r\n/g, '\n')) {
    return null;
  }
  try {
    const doc = parseYaml(blobRes.stdout, { filePath: `HEAD:${relManifest}`, projectRoot });
    if (!doc || typeof doc !== 'object' || Array.isArray(doc)) return null;
    const prevBindings = doc.plugins?.devops?.bindings;
    return prevBindings && typeof prevBindings === 'object' ? prevBindings : null;
  } catch {
    return null;
  }
}

/**
 * 通过 Framework 原生纯只读 `inspectInstanceExtensions` 核启用态、待升状态、已选绑定、宿主桥与 findings（零写盘）。
 * 分开三类状态：
 * - `unselected_bindings`：未启用/默认关闭/主动停用的项（如停用归档、默认关闭的成文规则），不令通用安装或本地取件全局失败；
 * - `broken_bindings`：已选但磁盘缺件、摘要漂移或未调度；
 * - `missing_for_purpose`：按 `options.purpose`（general / local_story / archive / policy）核本次实际需要而缺失的项。
 */
export function evaluateDevopsEntries(root, adaptation = null, options = null) {
  const rawPurpose = options?.purpose === undefined || options?.purpose === null ? 'general' : String(options.purpose).trim();
  if (!VALID_PURPOSES.has(rawPurpose)) {
    throw new Error(`不支持的 --purpose「${rawPurpose}」：有效值为 ${[...VALID_PURPOSES].join('|')}`);
  }
  const purpose = rawPurpose;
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
  const bizParsed = adaptation ?? readAdaptation(native.root, path.dirname(pluginDir), bizManifestPath);

  const inst = (inspect.installations ?? []).find(item => item.ability === 'devops') ?? null;
  const fmtFinding = f => `${f.message}${f.suggestion ? `（${f.suggestion}）` : ''}`;
  const findings = inspect.findings ?? [];
  const unsupported = findings.filter(f => f.code === 'extension_bridge_adapter_unsupported').map(fmtFinding);
  const findingPaths = new Set(findings.map(f => f.path).filter(Boolean));
  const rows = inspect.rows ?? [];
  const bridgeRows = rows.filter(r => r.type === 'bridge' && r.ability === 'devops');
  const bridgeEntries = bridgeRows.map(r => {
    const m = /^adapter=([^\s]+)/.exec(String(r.timing ?? ''));
    return { adapter: m ? m[1] : null, path: r.source, status: r.status, consumer: r.consumer ?? null };
  });
  const pathAdapters = new Map();
  for (const b of bridgeEntries) {
    if (!b.path) continue;
    const list = pathAdapters.get(b.path) ?? [];
    if (b.adapter && !list.includes(b.adapter)) list.push(b.adapter);
    pathAdapters.set(b.path, list);
  }
  const presentBridges = [...new Set(bridgeRows.filter(r => r.status === 'present').map(r => r.source))];
  const bridgeAdapters = bridgeEntries.map(b => ({
    ...b,
    shared_with: (pathAdapters.get(b.path) ?? []).filter(a => a !== b.adapter),
  }));
  const bindingRows = rows.filter(r => r.ability === 'devops' && Boolean(r.bindingId));
  const activeBindings = bindingRows
    .filter(r => r.state === 'scheduled')
    .map(r => ({ id: r.bindingId, at: r.at ?? null, phase: r.phase ?? null, type: r.type, source: r.source }));

  const hostManifestText = fs.existsSync(hostManifestPath) ? fs.readFileSync(hostManifestPath, 'utf-8') : null;
  const priorHostBindings = readPriorHostManifest(native.root, extDir, hostManifestText);
  const hostPlugin = hostParsed.doc?.plugins?.devops ?? null;
  const hostFiles = hostPlugin && typeof hostPlugin.files === 'object' ? hostPlugin.files : {};
  const hostBindings = hostPlugin && typeof hostPlugin.bindings === 'object' ? hostPlugin.bindings : {};
  const declaredBindings = pluginParsed.doc?.bindings && typeof pluginParsed.doc.bindings === 'object' ? pluginParsed.doc.bindings : {};
  const scheduledSet = new Set(activeBindings.map(b => b.id));

  const selectedBindings = [];
  const unselectedBindings = [];
  const bindingDigestProblems = [];
  const brokenSelected = [];
  const missingForPurpose = [];

  const requiredIdsForPurpose = () => {
    const req = new Set(
      Object.entries(declaredBindings)
        .filter(([, decl]) => decl?.required === true)
        .map(([id]) => id),
    );
    if (purpose === 'archive') {
      req.add('story-policy');
      req.add('story-write-knowledge');
      req.add('story-review');
      req.add('story-archive-action');
    } else if (purpose === 'policy') {
      req.add('story-policy');
    } else if (purpose === 'validation') {
      req.add('story-validation');
    } else if (purpose === 'local_story') {
      req.add('story-write-knowledge');
      req.add('story-review');
    } else if (purpose === 'tools') {
      req.add('story-local-tool');
    } else if (purpose === 'usage') {
      req.add('usage-entry');
    }
    return req;
  };
  const purposeRequired = requiredIdsForPurpose();

  for (const [id, decl] of Object.entries(declaredBindings)) {
    const selected = hostBindings[id] === true;
    const ref = typeof decl?.ref === 'string' ? decl.ref : null;
    const absRef = ref ? path.join(pluginDir, ...ref.split('/')) : null;
    const exists = Boolean(absRef && fs.existsSync(absRef) && fs.statSync(absRef).isFile());
    const fileSha = exists ? sha256Hex(fs.readFileSync(absRef)) : null;
    const recordedSha = ref && typeof hostFiles[ref] === 'string' ? hostFiles[ref] : null;
    const digestMatchesHost = recordedSha ? fileSha === recordedSha : null;
    const rowStatus = bindingRows.find(row => row.bindingId === id)?.status ?? null;
    const scheduled = scheduledSet.has(id);
    const enableCmd = `extension.ts enable --ability devops --binding ${id}`;

    selectedBindings.push({
      id,
      at: decl?.at ?? null,
      phase: decl?.phase ?? null,
      kind: decl?.kind ?? null,
      ref,
      required: decl?.required === true,
      enabled_by_default: decl?.enabled_by_default !== false,
      selected,
      scheduled,
      file_sha256: fileSha,
      digest_matches_host: digestMatchesHost,
    });
    if (inst?.state !== 'enabled') continue;

    if (!selected) {
      let reason = 'unselected_origin_unknown';
      if (priorHostBindings) {
        if (!Object.hasOwn(priorHostBindings, id)) reason = 'upgrade_new';
        else if (priorHostBindings[id] === false) reason = 'previously_disabled';
        else if (priorHostBindings[id] === true) reason = 'disabled';
      }
      const note = `${id} 未启用（${reason}，${ref}）。保留现状，仅在获准时执行 ${enableCmd}`;
      unselectedBindings.push({ id, ref, at: decl?.at ?? null, reason, enable_command: enableCmd, message: note });
      if (purposeRequired.has(id)) {
        missingForPurpose.push(note);
      }
    } else if (!exists) {
      bindingDigestProblems.push(`已选绑定 ${id} 引用的文件缺失：${ref}`);
    } else if (!digestMatchesHost) {
      bindingDigestProblems.push(`已选绑定 ${id} 文件摘要与宿主受管记录不一致：${ref}`);
    } else if (!scheduled) {
      brokenSelected.push(`${id} 已选但未调度，请核对绑定与宿主时点：${rowStatus ?? ref}`);
    } else if (Array.isArray(decl?.validation_inputs)) {
      for (const dep of decl.validation_inputs) {
        const depRef = typeof dep === 'string' ? dep.trim().replace(/\\/g, '/') : '';
        const depAbs = depRef ? path.join(pluginDir, ...depRef.split('/')) : null;
        if (!depAbs || !fs.existsSync(depAbs) || !fs.statSync(depAbs).isFile()) {
          bindingDigestProblems.push(`已选校验绑定 ${id} 声明的依赖缺失：${depRef}`);
        } else if (typeof hostFiles[depRef] === 'string' && sha256Hex(fs.readFileSync(depAbs)) !== hostFiles[depRef]) {
          bindingDigestProblems.push(`已选校验绑定 ${id} 声明的依赖摘要与宿主受管记录不一致：${depRef}`);
        }
      }
    }
  }

  // 按用途列出需要但连清单中都未声明的绑定
  if (inst?.state === 'enabled') {
    for (const reqId of purposeRequired) {
      if (!Object.hasOwn(declaredBindings, reqId)) {
        missingForPurpose.push(`缺少当前用途（${purpose}）所需的绑定声明：${reqId}`);
      }
    }
  }

  const manifestErrors = [
    ...(inspect.manifestErrors ?? []).map(e => `manifest：${e.code} ${e.message}`),
    ...(pluginParsed.error ? [`插件清单损坏：${pluginParsed.error}`] : []),
    ...(bizParsed.error ? [`知识清单损坏：${bizParsed.error}`] : []),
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
    ...(!isDisabled ? [...new Set(bridgeRows.filter(r => r.status !== 'present' && !findingPaths.has(r.source)).map(r => `扩展 Skill 桥接未就位（status=${r.status}）：${r.source}`))] : []),
    ...bindingDigestProblems,
    ...brokenSelected,
    ...missingForPurpose,
  );
  if (inst?.state === 'enabled' && !presentBridges.length) {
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
  else if (!inst) status = 'not_installed';
  else if (inst.pendingUpgrade) status = 'pending_upgrade';
  else if (isDisabled) status = 'disabled';
  else if (inst.state !== 'enabled') status = 'unavailable';
  else if (hasBridgeIssue) status = 'missing_bridge';
  else if (bindingDigestProblems.length) status = 'binding_drift';
  else if (brokenSelected.length || missingForPurpose.length) status = 'binding_unavailable';
  else if (problems.length) status = 'unavailable';
  else if (!adaptedFor || adaptedFor !== pkgVersion) status = 'not_adapted';
  else status = 'ready';

  const optionalWarnings = unselectedBindings
    .filter(u => !missingForPurpose.includes(u.message))
    .map(u => u.message);

  return {
    status,
    purpose,
    enabled: Boolean(inst && inst.state === 'enabled' && !inst.pendingUpgrade),
    disabled: isDisabled,
    state: isDisabled ? 'disabled' : (inst?.state ?? 'missing'),
    version: pkgVersion,
    adapted_for: adaptedFor,
    pending_upgrade: inst?.pendingUpgrade ?? null,
    present_bridges: presentBridges,
    bridge_adapters: bridgeAdapters,
    active_bindings: activeBindings,
    selected_bindings: selectedBindings,
    unselected_bindings: unselectedBindings,
    broken_bindings: [...bindingDigestProblems, ...brokenSelected],
    missing_for_purpose: missingForPurpose,
    unsupported,
    problems,
    warnings: [...unsupported, ...optionalWarnings],
  };
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const argv = process.argv.slice(2), opt = k => { const i = argv.indexOf(k); return i >= 0 ? argv[i + 1] : undefined; };
  const root = opt('--project-root'), action = opt('--action'), purpose = opt('--purpose') ?? 'general';
  try {
    if (action === 'plan' || action === 'materialize') throw new Error(`不支持 --action ${action}：宿主入口物化由 Framework 原生 extension.ts install/materialize 承担，本脚本仅提供只读 --action check`);
    if (!root || action !== 'check') throw new Error('用法：--project-root <工程根> --action check [--purpose general|local_story|archive|policy|validation|tools|usage]');
    const res = evaluateDevopsEntries(root, null, { purpose });
    process.stdout.write(argv.includes('--text')
      ? [res.status, ...res.problems, ...res.warnings].join('\n') + '\n'
      : JSON.stringify(res, null, 1) + '\n');
    process.exitCode = res.problems.length ? 1 : 0;
  } catch (e) {
    process.stderr.write(`[entries] ${e?.message ?? e}\n`);
    process.exitCode = 2;
  }
}
