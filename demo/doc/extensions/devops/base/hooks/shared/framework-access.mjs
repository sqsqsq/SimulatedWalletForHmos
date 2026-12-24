/**
 * 只读对接原生宿主：身份解析、蓝图与独立采用读取、受管请求与出版查询、受管运行只读投影。
 */
import { spawnSync } from 'node:child_process';
import * as fs from 'node:fs';
import { createRequire } from 'node:module';
import * as path from 'node:path';
import { readConfig, resolveAuthorizedPath, sha256Hex } from './paths.mjs';
import { markdownLinks } from './markdown-links.mjs';

const loaded = new Map();
const pubStatusCache = new Map();
const SAFE_BP_SEGMENT = /^[A-Za-z0-9][A-Za-z0-9._-]*$/;

function readFeaturesDir(projectRoot) {
  const raw = readConfig(projectRoot)?.paths?.features_dir;
  return typeof raw === 'string' && raw.trim()
    ? raw.trim().replace(/\\/g, '/').replace(/^\/+|\/+$/g, '')
    : 'doc/features';
}

function safeBlueprintSubpath(projectRoot, blueprintId, filename) {
  const id = String(blueprintId ?? '').trim();
  if (!SAFE_BP_SEGMENT.test(id) || id === '.' || id === '..') {
    throw new Error(`blueprint_id=${JSON.stringify(blueprintId)} 非法；只允许单个安全路径段`);
  }
  const root = path.resolve(projectRoot);
  const featuresDir = readFeaturesDir(root);
  return resolveAuthorizedPath(root, [root], path.join(root, ...featuresDir.split('/'), id, 'blueprint', filename));
}

function resolveNpmSpawn() {
  const dir = path.dirname(process.execPath);
  for (const c of [path.join(dir, 'node_modules/npm/bin/npm-cli.js'), path.join(dir, '../lib/node_modules/npm/bin/npm-cli.js')]) {
    if (fs.existsSync(c)) return { cmd: process.execPath, prefix: [c] };
  }
  return { cmd: process.platform === 'win32' ? 'npm.cmd' : 'npm', prefix: [] };
}

/** 公开只读 CLI（check:component-blueprint -- --publication-status --json），无 shell 拼接，单进程按 (root, reqFile, bpId) 缓存。 */
export function readPublicPublicationStatus(projectRoot, { requestFile, blueprintId = null, timeoutMs = 30000, fresh = false } = {}) {
  const root = path.resolve(projectRoot || '.');
  const failRes = (error, req = requestFile ?? null, issues = [], status = 'FAIL') =>
    ({ ok: false, status, request_file: req, blueprint_id: blueprintId ?? null, publication: null, issues, error });
  if (typeof requestFile !== 'string' || !requestFile.trim()) return failRes('缺少 --request-file', null);
  let safeReqRel;
  try { safeReqRel = rel(root, resolveAuthorizedPath(root, [root], path.resolve(root, requestFile))); }
  catch (err) { return failRes(String(err?.message ?? err)); }
  const cacheKey = `${root}\0${safeReqRel}\0${blueprintId ?? ''}`;
  if (!fresh && pubStatusCache.has(cacheKey)) return pubStatusCache.get(cacheKey);
  if (!fs.existsSync(path.join(root, 'framework', 'harness', 'package.json'))) return failRes('当前工程未接入 Framework harness', safeReqRel);
  const { cmd, prefix } = resolveNpmSpawn();
  const proc = spawnSync(cmd, [
    ...prefix, '--prefix', path.join('framework', 'harness'), 'run', '--silent', 'check:component-blueprint', '--',
    '--project-root', root, '--request-file', safeReqRel, ...(blueprintId ? ['--blueprint', String(blueprintId)] : []), '--publication-status', '--json',
  ], { cwd: root, encoding: 'utf8', timeout: timeoutMs, windowsHide: true });
  let parsed = null;
  const rawOut = String(proc.stdout ?? '').trim();
  if (rawOut) {
    try { parsed = JSON.parse(rawOut); } catch {
      const s = rawOut.indexOf('{'), e = rawOut.lastIndexOf('}');
      if (s >= 0 && e > s) { try { parsed = JSON.parse(rawOut.slice(s, e + 1)); } catch {} }
    }
  }
  const pub = parsed?.publication;
  const ok = Boolean(proc.status === 0 && !proc.error && parsed?.status === 'OK'
    && typeof pub?.required === 'boolean' && typeof pub?.complete === 'boolean'
    && typeof pub?.review?.required === 'boolean' && typeof pub?.review?.current === 'boolean');
  const result = ok
    ? { ok: true, status: 'OK', request_file: parsed.request_file ?? safeReqRel, blueprint_id: parsed.blueprint_id ?? blueprintId ?? null, publication: pub, issues: [], error: null }
    : failRes(
      proc.error ? `公开出版状态查询执行失败：${proc.error.message}`
        : (Array.isArray(parsed?.issues) && parsed.issues.length ? parsed.issues.map(i => i?.message || i?.id || String(i)).join('；')
          : (String(proc.stderr ?? '').trim() || `公开出版状态查询失败（退出码 ${proc.status}）`)),
      safeReqRel, Array.isArray(parsed?.issues) ? parsed.issues : [], parsed?.status ?? 'FAIL',
    );
  pubStatusCache.set(cacheKey, result);
  return result;
}

/**
 * 内部宿主加载器（不对外导出）：仅限本接入模块按具名只读能力调用原生固定包。
 * @param {string} projectRoot 消费工程根（含 framework.config.json 与 framework/）
 * @returns {{ root: string, frameworkRoot: string, harness: string, require: (id: string) => any, module: (rel: string) => any }}
 */
function loadNative(projectRoot) {
  const root = path.resolve(projectRoot);
  if (loaded.has(root)) return loaded.get(root);
  const frameworkRoot = path.join(root, 'framework');
  const harness = path.join(frameworkRoot, 'harness');
  const pkg = path.join(harness, 'package.json');
  if (!fs.existsSync(pkg)) throw new Error(`${root} 没有接入 Framework（缺 framework/harness/package.json）`);
  const req = createRequire(pkg);
  try {
    req('ts-node').register({ project: path.join(harness, 'tsconfig.json'), transpileOnly: true });
  } catch (e) {
    throw new Error(`Framework harness 的依赖不可用（${e?.code ?? e?.message ?? e}）：先在 ${harness} 下跑 npm install`);
  }
  const api = {
    root, frameworkRoot, harness,
    require: req,
    module: relPath => req(path.join(harness, ...relPath.split('/'))),
  };
  loaded.set(root, api);
  return api;
}

const rel = (root, p) => path.relative(root, p).split(path.sep).join('/');
const failure = (status, error) => ({ status, issues: [{ code: error?.code ?? 'error', message: String(error?.message ?? error) }] });

function blueprintRef(loadedBp, blueprintId) {
  const b = loadedBp.blueprint;
  return {
    artifact: 'component-blueprint@1', component_id: b.component_id, blueprint_id: blueprintId,
    revision: b.revision, source_fingerprint: b.source_fingerprint, artifact_sha256: loadedBp.artifactSha256,
    target: { kind: 'blueprint', id: blueprintId },
  };
}

/**
 * 只读检查蓝图：draft 可返回未准入草稿与原生 issues，delivery 要求已准入。
 * 显式区分 blocking_issues 与 review_summary.admission.status（仅 pass 且零 BLOCKER 为 true；合法短蓝图无 admission 为 null）。
 */
export function readBlueprint(projectRoot, blueprintId, purpose = 'draft', consume = null, options = null) {
  const native = loadNative(projectRoot);
  const paths = native.module('scripts/utils/component-blueprint-path.ts');
  const check = native.module('scripts/check-component-blueprint.ts');
  let validationCtx = options?.context ?? {};
  if (!options?.context && options?.requestFile) {
    try {
      const autoReq = native.module('scripts/utils/automatic-request.ts');
      const prep = autoReq.prepareDesignRequest({
        projectRoot: native.root,
        frameworkRoot: native.frameworkRoot,
        blueprintId,
        requestFile: options.requestFile,
        readonly: true,
      });
      validationCtx = {
        requestIntake: prep.intake,
        requestSourceItems: prep.currentScopeItems,
        requestExternalSource: Boolean(prep.externalSource),
        replacedSourceItems: prep.replacedSourceItems,
      };
    } catch {}
  }
  let first;
  let checked;
  try {
    first = paths.loadCanonicalBlueprint(native.root, blueprintId);
    checked = check.checkCanonicalComponentBlueprint(native.root, blueprintId, validationCtx);
  } catch (e) {
    return failure(e?.code === 'component_blueprint_missing' ? 'missing' : 'invalid', e);
  }
  if (checked.artifactSha256 !== first.artifactSha256) {
    return { status: 'stale', issues: [{ code: 'blueprint_changed_while_reading', message: '读取期间蓝图被改写，重新读取' }] };
  }
  const blockingCount = (checked.issues ?? []).filter(i => i?.severity === 'BLOCKER').length;
  const rawAdm = checked.blueprint?.review_summary?.admission?.status;
  const admissionStatus = (rawAdm === 'pass' || rawAdm === 'blocker') ? rawAdm : null;
  const admitted = (blockingCount > 0 || admissionStatus === 'blocker')
    ? false
    : (admissionStatus === 'pass' ? true : null);
  let last;
  try {
    last = paths.loadCanonicalBlueprint(native.root, blueprintId);
  } catch (e) {
    return failure('stale', e);
  }
  if (last.artifactSha256 !== first.artifactSha256) {
    return { status: 'stale', issues: [{ code: 'blueprint_changed_while_reading', message: '读取期间蓝图被改写，重新读取' }] };
  }
  const requirement = consume ?? blueprintId;
  const sourceIndex = sourcesOf(native, checked.blueprint, requirement, { canonicalPath: checked.canonicalPath });
  const out = {
    status: 'ok', canonical_path: rel(native.root, checked.canonicalPath), blueprint: checked.blueprint,
    blueprint_ref: blueprintRef(checked, blueprintId), admitted, blocking_issues: blockingCount,
    admission_status: admissionStatus, issues: checked.issues ?? [],
    projection: readProjection(native, checked, blueprintId),
    units: admitted === true ? activeUnits(native, projectRoot, blueprintId) : [],
    source_index: sourceIndex,
  };
  if (purpose === 'delivery' && admitted === false) out.status = 'not_admitted';
  return out;
}

function activeUnits(native, projectRoot, blueprintId) {
  const retired = native.module('scripts/utils/component-closure-inputs.ts').retiredChangeUnitIds(native.root, blueprintId);
  const encode = native.module('scripts/utils/feature-identity.js').encodeCuFeatureId;
  return native.module('scripts/utils/change-unit-path.ts').enumerateCanonicalChangeUnits(native.root, blueprintId)
    .map(u => String(u.changeUnit.change_unit_id)).filter(id => !retired.has(id)).sort()
    .map(id => {
      const featureId = encode(blueprintId, id);
      const dir = featureDir(projectRoot, featureId);
      return { change_unit_id: id, feature_id: featureId, path: dir ? rel(native.root, dir) : null };
    });
}

/**
 * 经宿主公开零写盘 CLI（`extension -- inspect <ability> --project-root <root> --readonly --json`）只读获取扩展检查结果。
 * 复用 `resolveNpmSpawn()` 参数数组传入，不拼 shell、不跨安装缓存、绝不静默降级为无 `--readonly` 的命令。
 */
export function inspectHostExtension(projectRoot, ability = 'devops', { timeoutMs = 60000 } = {}) {
  const root = path.resolve(projectRoot || '.');
  const frameworkRoot = path.join(root, 'framework');
  const harnessDir = path.join(frameworkRoot, 'harness');
  if (!fs.existsSync(path.join(harnessDir, 'package.json'))) {
    throw new Error(`${root} 没有接入 Framework（缺 framework/harness/package.json）`);
  }
  const { cmd, prefix } = resolveNpmSpawn();
  const cliArgs = [
    ...prefix, '--prefix', harnessDir, 'run', '--silent', 'extension', '--',
    'inspect', ...(ability ? [String(ability)] : []), '--project-root', root, '--readonly', '--json',
  ];
  const proc = spawnSync(cmd, cliArgs, {
    cwd: root,
    encoding: 'utf8',
    timeout: timeoutMs,
    maxBuffer: 16 * 1024 * 1024,
    windowsHide: true,
  });
  if (proc.error) {
    throw new Error(`公开扩展只读检视执行失败：${proc.error.message}`);
  }
  if (proc.status !== 0) {
    const detail = String(proc.stderr ?? '').trim() || String(proc.stdout ?? '').trim() || `退出码 ${proc.status}`;
    throw new Error(`公开扩展只读检视返回非零（${proc.status}）：${detail}`);
  }
  const rawOut = String(proc.stdout ?? '').trim();
  let parsed = null;
  if (rawOut) {
    try { parsed = JSON.parse(rawOut); } catch {
      const s = rawOut.indexOf('{'), e = rawOut.lastIndexOf('}');
      if (s >= 0 && e > s) { try { parsed = JSON.parse(rawOut.slice(s, e + 1)); } catch {} }
    }
  }
  if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)
    || parsed.action !== 'inspect'
    || !Array.isArray(parsed.cleaned)
    || !parsed.inspection || typeof parsed.inspection !== 'object' || Array.isArray(parsed.inspection)) {
    throw new Error('公开扩展只读检视返回无效 JSON 结构（须含 action="inspect"、cleaned[] 与 inspection 对象）');
  }
  if (parsed.cleaned.length > 0) {
    throw new Error(`公开扩展只读检视意外报告清理动作（cleaned=${parsed.cleaned.length}），拒绝采信`);
  }
  return { root, frameworkRoot, inspect: parsed.inspection };
}

function inspectBlueprintReviewProjection(native, blueprintId, canonicalPath = null) {
  const seamsMod = native.module('scripts/utils/blueprint-host-seams.ts');
  const projPath = canonicalPath
    ? path.join(path.dirname(canonicalPath), 'component-blueprint.review.md')
    : safeBlueprintSubpath(native.root, blueprintId, 'component-blueprint.review.md');
  const projRel = rel(native.root, projPath);
  if (!fs.existsSync(projPath) || !fs.statSync(projPath).isFile()) {
    return { ok: false, exists: false, status: 'missing', path: projRel, sha256: null, issues: [] };
  }
  const bytes = fs.readFileSync(projPath);
  const issues = seamsMod.validateBlueprintReviewPublication(bytes.toString('utf8'), native.root, String(blueprintId)) ?? [];
  return {
    ok: issues.length === 0,
    exists: true,
    status: issues.length ? 'stale' : 'valid',
    path: projRel,
    sha256: sha256Hex(bytes),
    issues,
  };
}

function readProjection(native, checked, blueprintId) {
  const res = inspectBlueprintReviewProjection(native, blueprintId, checked?.canonicalPath ?? null);
  return { path: res.path, status: res.status, issues: res.issues };
}

function resolveIdentityParts(native, feature) {
  const identity = native.module('scripts/utils/feature-identity.js');
  const kind = identity.classifyFeatureId(feature);
  const relPath = identity.featureRelativePath(feature);
  const featuresDir = readFeaturesDir(native.root);
  const dir = path.join(native.root, ...featuresDir.split('/'), ...String(relPath).split('/'));
  return { kind, relPath, featuresDir, dir };
}

export function featureIdentity(projectRoot, feature) {
  const native = loadNative(projectRoot);
  let parts;
  try {
    parts = resolveIdentityParts(native, feature);
  } catch (e) {
    return failure('invalid', e);
  }
  const out = { status: 'ok', ...parts.kind, dir: parts.dir, design_refs: [], blueprint_ref: null, issues: [] };
  if (parts.kind.kind !== 'cu') return out;
  try {
    const unit = native.module('scripts/utils/change-unit-path.ts').loadCanonicalChangeUnit(native.root, parts.kind.blueprintId, parts.kind.changeUnitId).changeUnit;
    return { ...out, design_refs: unit.design_refs ?? [], blueprint_ref: unit.component_blueprint_ref };
  } catch (e) {
    return { ...out, dir: null, ...failure('invalid', e) };
  }
}

export function featureDir(projectRoot, feature) {
  const ident = featureIdentity(projectRoot, feature);
  return ident.status === 'ok' ? (ident.dir ?? null) : null;
}

function requirementIndex(native, root) {
  let index;
  try {
    index = JSON.parse(fs.readFileSync(path.join(native.root, ...root.split('/'), 'AR', 'story-src', 'materials.json'), 'utf8'));
  } catch {
    return null;
  }
  if (Array.isArray(index?.files) && Array.isArray(index?.sources)) return index;
  if (index?.schema !== 1 || !Array.isArray(index?.items)) return null;
  const files = [], bySource = new Map();
  for (const top of index.items) {
    const sid = String(top?.id ?? top?.source_id ?? '');
    for (const it of [...(Array.isArray(top?.history) ? top.history : []), top]) {
      const ver = Number(it?.version ?? top?.version ?? 1), kind = String(it?.kind ?? top?.kind ?? 'local');
      const sp = typeof it?.source === 'string' ? it.source : (it?.source?.path ?? ''), dir = it?.dir ?? top?.dir ?? (sp.includes('/') ? sp.slice(0, sp.lastIndexOf('/')) : null);
      const origSha = it?.source?.sha256 ?? it?.sha256;
      if (sp && origSha) files.push({ path: sp, sha256: origSha, role: 'original', source_id: sid, version: ver, kind, dir });
      if (it?.evidence?.path && it?.evidence?.sha256 && kind === 'meeting') {
        files.push({ path: it.evidence.path, sha256: it.evidence.sha256, role: 'text', source_id: sid, version: ver, kind, dir });
      }
      if (it?.reading?.path && it?.reading?.sha256) files.push({ path: it.reading.path, sha256: it.reading.sha256, role: 'text', source_id: sid, version: ver, kind, dir });
      for (const a of (Array.isArray(it?.assets) ? it.assets : [])) if (a?.path && a?.sha256) files.push({ path: a.path, sha256: a.sha256, role: 'image', source_id: sid, version: ver, kind, dir });
      bySource.set(sid, [...(bySource.get(sid) ?? []), { version: ver, kind, original: sp && origSha ? { path: sp, sha256: origSha } : null, readable: it?.reading ?? null }]);
    }
  }
  for (const [dp, d] of Object.entries(index.drafts ?? {})) {
    const versions = [];
    for (const v of d?.versions ?? []) {
      if (!v?.readable?.path || !v?.readable?.sha256) continue;
      files.push({
        path: v.readable.path, sha256: v.readable.sha256, role: 'text',
        source_id: `draft:${dp}`, version: v.version, kind: 'draft',
        components: Array.isArray(v.components) ? v.components : [],
        dir: v.readable.path.includes('/') ? v.readable.path.slice(0, v.readable.path.lastIndexOf('/')) : null,
      });
      versions.push({ version: v.version, kind: 'draft', original: null, readable: v.readable });
    }
    const last = d?.versions?.at(-1);
    if (last?.readable?.path) {
      files.push({
        path: dp, sha256: last.current_sha256 ?? last.readable.sha256, role: 'text',
        source_id: `draft:${dp}`, version: last.version, kind: 'draft',
        components: Array.isArray(last.components) ? last.components : [],
        reference: { path: last.readable.path, sha256: last.readable.sha256 },
      });
    }
    if (versions.length) bySource.set(`draft:${dp}`, versions);
  }
  return { ...index, files, sources: [...bySource.entries()].map(([source_id, versions]) => ({ source_id, kind: versions[0]?.kind ?? 'local', versions })) };
}

const fileOf = (root, row) => ({
  path: `${root}/${row.path}`, sha256: `sha256:${row.sha256}`, role: row.role,
  source_id: row.source_id, version: row.version, kind: row.kind, dir: row.dir,
});

function localTargets(text, fromDir) {
  const out = [];
  for (const line of String(text).split(/\r?\n/)) {
    for (const { target } of markdownLinks(line).links) {
      if (!target || /^[a-z][a-z0-9+.-]*:/i.test(target) || /^[#/]/.test(target)) continue;
      let file;
      try { file = decodeURIComponent(target.split(/[?#]/)[0]); } catch { continue; }
      if (file) out.push(path.posix.normalize(path.posix.join(fromDir, file)));
    }
  }
  return out;
}

function refsOf(blueprint) {
  const support = [], conflicts = [];
  const put = (list, ref, where, provenance = null, design = false) => {
    if (typeof ref === 'string' && ref.trim()) list.push({ path: ref.trim(), where, provenance, design });
  };
  const prov = (list, obj, where, design = false) => put(list, obj?.provenance?.source_ref, where, obj?.provenance ?? null, design);
  prov(support, blueprint, 'provenance');
  (blueprint?.discovery?.inputs?.current_scope_items ?? []).forEach((it, i) => {
    put(support, it?.source_ref ?? it?.provenance?.source_ref, `discovery.inputs.current_scope_items[${it?.item_id ?? i}]`, it?.provenance ?? null);
  });
  (blueprint?.discovery?.requirement_traceability ?? []).forEach((t, i) => {
    put(support, t?.source_ref ?? t?.provenance?.source_ref, `discovery.requirement_traceability[${t?.item_id ?? i}]`, t?.provenance ?? null);
  });
  (blueprint?.design_views ?? []).forEach((v, i) => {
    (v?.nodes ?? []).forEach((n, j) => prov(support, n, `design_views[${v?.view_id ?? i}].nodes[${n?.node_id ?? j}]`, true));
    (v?.runtime_data_flows ?? []).forEach((n, j) => prov(support, n, `design_views[${v?.view_id ?? i}].runtime_data_flows[${j}]`, true));
  });
  (blueprint?.relations ?? []).forEach((r, i) => prov(support, r, `relations[${r?.relation_id ?? i}]`, true));
  for (const key of ['decisions', 'gaps']) {
    (blueprint?.decisions_and_gaps?.[key] ?? []).forEach((d, i) =>
      prov(support, d, `decisions_and_gaps.${key}[${d?.decision_id ?? d?.gap_id ?? i}]`, true));
  }
  (blueprint?.contracts ?? []).forEach((c, i) => prov(support, c, `contracts[${c?.contract_id ?? i}]`, true));
  (blueprint?.discovery?.conflicts ?? []).forEach((c, i) => {
    prov(conflicts, c, `discovery.conflicts[${i}]`);
    (c?.sources ?? []).forEach((s, j) => (typeof s === 'string'
      ? put(conflicts, s, `discovery.conflicts[${i}].sources[${j}]`)
      : put(conflicts, s?.source_ref ?? s?.provenance?.source_ref, `discovery.conflicts[${i}].sources[${j}]`)));
  });
  return { support, conflicts };
}

function projectFile(native, ref) {
  const raw = String(ref ?? '').split('#')[0].trim().replace(/\\/g, '/');
  if (!raw || raw.includes('\0') || path.isAbsolute(raw) || /^[A-Za-z]:/.test(raw)) return null;
  const parts = raw.split('/');
  if (parts.some(p => p === '..')) return null;
  try {
    const abs = resolveAuthorizedPath(native.root, [native.root], path.resolve(native.root, raw));
    const normalized = path.posix.normalize(rel(native.root, abs));
    return normalized && !normalized.startsWith('..') && normalized !== '.' ? normalized : null;
  } catch {
    return null;
  }
}

function resolveCurrentScopeSourceLocal(projectRoot, sourceRef) {
  const raw = String(sourceRef ?? '');
  const hashAt = raw.indexOf('#');
  const relPath = hashAt >= 0 ? raw.slice(0, hashAt) : raw;
  const fragment = hashAt >= 0 ? raw.slice(hashAt + 1) : '';
  const safePath = projectFile({ root: projectRoot }, relPath);
  if (!safePath) throw new Error(`current-scope 来源路径非法：${sourceRef}`);
  const abs = path.resolve(projectRoot, ...safePath.split('/'));
  if (!fs.existsSync(abs) || !fs.statSync(abs).isFile()) {
    throw new Error(`current-scope 来源不存在：${sourceRef}`);
  }
  const bytes = fs.readFileSync(abs);
  if (hashAt >= 0 && (!fragment.trim() || !bytes.toString('utf8').includes(fragment))) {
    throw new Error(`current-scope source fragment 无法解析：${sourceRef}`);
  }
  return { bytes, fragment, source_sha256: `sha256:${sha256Hex(bytes)}` };
}

const withScheme = ref => /^[A-Za-z][A-Za-z0-9+.-]*:/.test(String(ref ?? ''));

function sourcesOf(native, blueprint, requirement, checked) {
  const out = {
    status: 'ok', sources: [], support: [], conflicts: [], projectFiles: [],
    authorityFiles: [], authorityIssues: [], requirements: [], problems: [],
  };
  const featuresDir = readFeaturesDir(native.root);
  const root = `${path.posix.normalize(featuresDir)}/${requirement}`;
  const fileAt = ref => projectFile(native, ref);
  const designDir = checked.canonicalPath ? `${path.posix.dirname(rel(native.root, checked.canonicalPath))}/` : null;
  const designRecord = (r, file) => Boolean(r.design && designDir && file?.startsWith(designDir));
  const rawScopeItems = Array.isArray(blueprint?.discovery?.inputs?.current_scope_items)
    ? blueprint.discovery.inputs.current_scope_items.filter(it => it && typeof it === 'object')
    : [];
  for (const item of rawScopeItems) {
    if (!fileAt(item.source_ref)) {
      out.problems.push(`蓝图条目 ${item.item_id} 的来源 ${item.source_ref} 不是工程内路径——设计负责方处理`);
      continue;
    }
    out.sources.push({
      path: String(item.source_ref), sha256: String(item.source_sha256 ?? ''), item_id: String(item.item_id),
      kind: item.kind, provenance: item.provenance ?? null, where: `discovery.inputs.current_scope_items[${item.item_id}]`,
    });
  }
  const inRoot = file => file && file.startsWith(`${root}/`);
  const index = requirementIndex(native, root);
  const registered = file => Boolean(index?.files?.some(x => `${root}/${x.path}` === file));
  const refs = refsOf(blueprint);
  out.support = refs.support;
  out.conflicts = refs.conflicts;

  const exists = file => { try { return fs.statSync(path.join(native.root, ...file.split('/'))).isFile(); } catch { return false; } };
  const design = new Set();
  for (const [use, list] of [['support', refs.support], ['conflict', refs.conflicts]]) {
    for (const r of list) {
      const file = fileAt(r.path);
      const record = designRecord(r, file) && !registered(file);
      if (record) design.add(r);
      if (!file || withScheme(r.path)) continue;
      if (!exists(file)) {
        if (record || !inRoot(file)) {
          out.problems.push(`${r.where} 引用的${record ? '设计记录' : '工程文件'} ${r.path} 不在——设计负责方补上这份文件或改正引用`);
        }
        continue;
      }
      try {
        const got = resolveCurrentScopeSourceLocal(native.root, r.path);
        if (!inRoot(file)) out.projectFiles.push({ path: file, sha256: got.source_sha256, role: 'project_file', use, where: r.where });
        else if (record) out.projectFiles.push({ path: file, sha256: got.source_sha256, role: 'design_file', use, where: r.where });
      } catch (e) {
        out.problems.push(`${r.where} 引用的 ${r.path} 解析不了：${String(e?.message ?? e).split(/\r?\n/)[0]}——设计负责方按原文修正片段`);
      }
    }
  }
  // 无独立 materials.json 时不阻塞纯受管来源读取，只返回空 requirements
  if (!index) return out;

  const cited = [...out.sources, ...refs.support.filter(r => !design.has(r))].map(r => ({ ...r, file: fileAt(r.path) }));
  const versionKey = r => `${r.source_id}@${r.version}`;
  const rows = new Map();
  for (const r of index.files) {
    const at = `${root}/${r.path}`;
    const group = rows.get(at) ?? [];
    if (!group.some(x => versionKey(x) === versionKey(r))) group.push(r);
    rows.set(at, group);
  }
  const stable = index.files.filter(r => !r.reference);
  const isImage = group => group.every(r => r.role === 'image');
  const versionOf = r => (index.sources ?? []).find(s => s?.source_id === r.source_id)?.versions?.find(x => x?.version === r.version);
  const reading = r => {
    const v = versionOf(r);
    return `${root}/${(v?.readable ?? v?.original)?.path ?? r.path}`;
  };
  const leaf = group => ({ ...fileOf(root, group[0]), dir: null, ...(group.length > 1 ? { source_id: null, version: null } : {}) });
  const ownImage = group => group.length === 1 && versionOf(group[0])?.original?.path === group[0].path;

  const pick = (r, file, label, leaves) => {
    const group = rows.get(file);
    if (!group) {
      out.problems.push(`${r.where} 引用的${label} ${file} 不是需求 ${requirement} 材料索引登记的文件（不在或没导入）——设计负责方按材料索引 files 同步`);
      return null;
    }
    const alias = group.find(x => x.reference);
    if (alias) {
      out.problems.push(`${r.where} 引用的${label} ${file} 是会换版的当前位置，不是依据：它此刻对应 ${root}/${alias.reference.path}（${versionKey(alias)}）——设计负责方把引用改成这份稳定文件`);
      return null;
    }
    const named = String(r.provenance?.source_revision ?? '').trim();
    const explicitMatVer = (() => {
      const mv = r.provenance?.material_version;
      if (mv !== undefined && mv !== null && String(mv).trim()) {
        const cleanVer = String(mv).trim().replace(/^v/i, '');
        return { source_id: group.length === 1 ? group[0].source_id : null, version: cleanVer, raw: `v${cleanVer}` };
      }
      const m = named.match(/^(.+)@v?(\d+)$/i);
      if (!m) return null;
      const knownIds = new Set(index.files.map(x => x.source_id).filter(Boolean));
      return (knownIds.has(m[1]) || group.some(x => x.source_id === m[1]))
        ? { source_id: m[1], version: m[2], raw: named }
        : null;
    })();
    if (explicitMatVer) {
      const matched = group.find(x => (!explicitMatVer.source_id || x.source_id === explicitMatVer.source_id) && String(x.version) === explicitMatVer.version);
      if (!matched) {
        out.problems.push(`${r.where} 引用的${label} ${file} 声明材料版本 ${explicitMatVer.raw} 与导入记录稳定版本 ${group.map(x => `${x.source_id}@v${x.version}`).join('、')} 不一致——设计负责方改引实际已导入版本或先重新导入`);
        return null;
      }
      if (isImage(group) && !ownImage(group)) {
        if (!leaves.has(file)) leaves.set(file, leaf([matched]));
        return null;
      }
      return versionKey(matched);
    }
    if (isImage(group) && !ownImage(group)) {
      if (!leaves.has(file)) leaves.set(file, leaf(group));
      return null;
    }
    const hit = group.length === 1 ? group[0] : group.find(x => `${x.source_id}@v${x.version}` === named);
    if (!hit) {
      out.problems.push(`${r.where} 引用的${label} ${file} 是 ${group.map(versionKey).join('、')} 共用的留存，认不出是哪一版——设计负责方改引那一版的阅读稿：${[...new Set(group.map(reading))].join('、')}`);
      return null;
    }
    return versionKey(hit);
  };

  const adopted = new Set(), conflicted = new Set(), adoptedLeaves = new Map(), conflictLeaves = new Map();
  for (const r of cited) {
    if (!inRoot(r.file)) continue;
    const key = pick(r, r.file, '', adoptedLeaves);
    if (key) adopted.add(key);
  }
  for (const r of refs.conflicts) {
    const file = fileAt(r.path);
    if (!inRoot(file) || design.has(r)) continue;
    const key = pick(r, file, '冲突依据', conflictLeaves);
    if (key) conflicted.add(key);
  }

  const expand = (seed, use, leaves) => {
    const keys = new Set(seed), queue = [...keys], files = [];
    while (queue.length) {
      const key = queue.shift();
      for (const r of stable.filter(x => versionKey(x) === key)) {
        const f = fileOf(root, r);
        files.push(f);
        for (const c of r.components ?? []) {
          const k = String(c);
          if (!keys.has(k)) { keys.add(k); queue.push(k); }
        }
        if (f.role !== 'text' || !/\.md$/i.test(f.path)) continue;
        let text;
        try { text = fs.readFileSync(path.join(native.root, ...f.path.split('/')), 'utf8'); } catch { continue; }
        for (const target of localTargets(text, path.posix.dirname(f.path))) {
          const group = rows.get(target);
          if (!group) continue;
          if (group.some(x => x.reference)) {
            if (use) out.problems.push(`${f.path} 链到会换版的当前位置 ${target}：稳定阅读稿要链当时那一份，重跑导入改写`);
            continue;
          }
          if (isImage(group)) {
            if (!files.some(x => x.path === target) && !leaves.has(target)) leaves.set(target, leaf(group));
            continue;
          }
          for (const row of group) {
            if (!keys.has(versionKey(row))) { keys.add(versionKey(row)); queue.push(versionKey(row)); }
          }
        }
      }
    }
    for (const [file, f] of leaves) if (!files.some(x => x.path === file)) files.push(f);
    return files;
  };
  const files = expand(adopted, true, adoptedLeaves);
  const answers = (() => {
    const mine = (index.sources ?? []).find(s => s?.kind === 'answer');
    const last = mine?.versions?.at(-1);
    return last ? index.files.filter(r => r.source_id === mine.source_id && r.version === last.version).map(r => fileOf(root, r)) : [];
  })();
  out.requirements.push({
    requirement, root,
    versions: [...new Set(files.map(f => f.dir).filter(Boolean))].sort(),
    files, answers,
    conflictFiles: expand(new Set([...conflicted].filter(k => !adopted.has(k))), false, conflictLeaves),
  });
  return out;
}

function walkRequestFiles(rootDir, out = []) {
  if (!fs.existsSync(rootDir)) return out;
  for (const entry of fs.readdirSync(rootDir, { withFileTypes: true }).sort((a, b) => a.name.localeCompare(b.name))) {
    if (entry.isSymbolicLink()) continue;
    const full = path.join(rootDir, entry.name);
    if (entry.isDirectory()) {
      if (['node_modules', '.git', 'framework', '.adapt'].includes(entry.name)) continue;
      walkRequestFiles(full, out);
    } else if (entry.isFile() && entry.name === 'request.json') {
      out.push(full);
    }
  }
  return out;
}

function resolveBlueprintIdFromTarget(native, targetPath, featuresDir) {
  if (typeof targetPath !== 'string' || !targetPath.trim()) return null;
  const norm = targetPath.trim().replace(/\\/g, '/').replace(/^\.\//, '');
  const prefix = `${String(featuresDir || 'doc/features').replace(/\\/g, '/').replace(/^\/+|\/+$/g, '')}/`;
  if (!norm.startsWith(prefix)) return null;
  const rest = norm.slice(prefix.length);
  const m = /^([^/]+)\/blueprint\/component-blueprint\.yaml$/.exec(rest);
  if (!m) return null;
  const candidate = m[1];
  try {
    const expected = safeBlueprintSubpath(native.root, candidate, 'component-blueprint.yaml');
    if (path.resolve(native.root, norm) === path.resolve(expected)) return candidate;
  } catch {}
  return null;
}

/**
 * 严格只读定位原生 component-design 原请求。
 * 按 blueprint_id / design_intent / origin_request 原 Goal / 正向核回的 design_target 路径 / external_source.locator 核对身份；
 * 显式 requestFile 只缩小候选，仍校验目标匹配，不按时间或目录名猜单。
 */
export function findManagedDesignRequests(projectRoot, { feature = null, locator = null, requestFile = null, includeMismatched = false } = {}) {
  const native = loadNative(projectRoot);
  const autoReq = native.module('scripts/utils/automatic-request.ts');
  const cfg = readConfig(native.root);
  const featuresDir = readFeaturesDir(native.root);
  const candidates = [];
  if (requestFile) {
    if (path.isAbsolute(requestFile)) {
      const resolved = path.resolve(requestFile);
      const relCheck = path.relative(native.root, resolved);
      if (relCheck.startsWith('..') || path.isAbsolute(relCheck)) {
        throw new Error(`--request-file 必须位于当前工程内：${requestFile}`);
      }
      if (fs.existsSync(resolved) && fs.statSync(resolved).isFile()) candidates.push(resolved);
    } else {
      const abs = path.resolve(native.root, requestFile);
      const relCheck = path.relative(native.root, abs);
      if (relCheck.startsWith('..') || path.isAbsolute(relCheck)) {
        throw new Error(`--request-file 越出工程目录：${requestFile}`);
      }
      if (fs.existsSync(abs) && fs.statSync(abs).isFile()) candidates.push(abs);
    }
  } else {
    const roots = new Set([
      path.join(native.root, 'doc', 'reports', 'request'),
      ...(cfg?.paths?.reports_dir ? [path.resolve(native.root, cfg.paths.reports_dir)] : []),
      path.resolve(native.root, featuresDir),
    ]);
    for (const r of roots) walkRequestFiles(r, candidates);
  }

  const seen = new Set();
  const matched = [];
  for (const abs of candidates) {
    const reqRel = rel(native.root, abs);
    if (seen.has(reqRel)) continue;
    seen.add(reqRel);
    let doc;
    try {
      doc = JSON.parse(fs.readFileSync(abs, 'utf8'));
    } catch {
      continue;
    }
    if (!doc || typeof doc !== 'object' || doc.phase !== 'component-design') continue;

    let originFeature = null;
    if (typeof doc.origin_request === 'string' && doc.origin_request.trim()) {
      try {
        originFeature = autoReq.readDesignGoalOrigin(native.root, doc.origin_request)?.manifest?.feature ?? null;
      } catch {
        originFeature = null;
      }
    }
    const targetBpId = resolveBlueprintIdFromTarget(
      native,
      typeof doc.design_target === 'string' ? doc.design_target : null,
      featuresDir,
    );
    const subjectId = doc.blueprint?.blueprint_id
      ?? doc.intake_context?.design_intent?.blueprint_id
      ?? originFeature
      ?? targetBpId
      ?? null;
    const extLocator = doc.external_source?.locator ?? doc.intake_context?.design_intent?.source?.locator ?? null;
    const hitFeature = Boolean(feature && (subjectId === feature || originFeature === feature || extLocator === feature));
    const hitLocator = Boolean(locator && extLocator === locator);
    const targetMatches = locator
      ? hitLocator
      : (feature ? hitFeature : true);
    if (!targetMatches && !includeMismatched) continue;
    matched.push({
      request_file: reqRel,
      subject_id: subjectId,
      design_target: typeof doc.design_target === 'string' ? doc.design_target : null,
      origin_feature: originFeature,
      origin_request: doc.origin_request ?? null,
      external_source: doc.external_source ?? null,
      locator: extLocator,
      target_matches: targetMatches,
      publication_file: fs.existsSync(path.join(path.dirname(abs), 'publication.json'))
        ? rel(native.root, path.join(path.dirname(abs), 'publication.json')) : null,
    });
  }
  return matched;
}

/**
 * 严格只读查询单个受管设计请求的来源、出版资格、完成态与应传附件。
 */
export function readManagedDesignRequest(projectRoot, { blueprintId = null, requestFile }) {
  const native = loadNative(projectRoot);
  const autoReq = native.module('scripts/utils/automatic-request.ts');
  const pubMod = native.module('scripts/utils/design-publication.ts');
  const artifactsMod = (() => {
    try { return native.module('scripts/utils/story-publication-artifacts.ts'); } catch { return null; }
  })();
  let effectiveBpId = blueprintId;
  if (!effectiveBpId) {
    const found = findManagedDesignRequests(native.root, { requestFile, includeMismatched: true });
    effectiveBpId = found[0]?.subject_id || found[0]?.locator || '';
  }
  const options = { projectRoot: native.root, frameworkRoot: native.frameworkRoot, blueprintId: String(effectiveBpId ?? ''), requestFile };
  const prepared = autoReq.prepareDesignRequest({ ...options, readonly: true });
  const pubPath = path.join(path.dirname(prepared.requestFile), 'publication.json');
  const readPubRaw = () => {
    if (!fs.existsSync(pubPath)) return null;
    try { return fs.readFileSync(pubPath); } catch { return null; }
  };
  const beforePub = readPubRaw();
  const publication = typeof pubMod.describeDesignPublication === 'function'
    ? pubMod.describeDesignPublication(options) : null;
  const completion = typeof pubMod.readPublicationCompletion === 'function'
    ? pubMod.readPublicationCompletion(options) : null;
  const archivePending = typeof pubMod.publicationArchivePending === 'function'
    ? Boolean(pubMod.publicationArchivePending(options)) : false;
  const afterPub = readPubRaw();
  const stale = Boolean((beforePub === null) !== (afterPub === null) || (beforePub && afterPub && !beforePub.equals(afterPub)));

  let pubDoc = null;
  if (afterPub) {
    try { pubDoc = JSON.parse(afterPub.toString('utf8')); } catch { pubDoc = null; }
  }
  let attachments = [];
  if (pubDoc?.draft && typeof artifactsMod?.storyArchiveAttachments === 'function') {
    attachments = artifactsMod.storyArchiveAttachments(pubDoc.draft) ?? [];
  } else if (pubDoc?.draft && typeof pubMod.storyArchiveAttachments === 'function') {
    attachments = pubMod.storyArchiveAttachments(pubDoc.draft) ?? [];
  } else if (pubDoc?.draft?.resources) {
    attachments = (pubDoc.draft.resources ?? []).filter(r => r?.remote_name && r?.sha256);
  }
  let requiresRefEvidence = false;
  let refEvidenceError = null;
  if (pubDoc?.draft) {
    if (typeof artifactsMod?.storyRequiresArchiveReferenceEvidence !== 'function') {
      requiresRefEvidence = null;
      refEvidenceError = '宿主 storyRequiresArchiveReferenceEvidence 接口不可用，无法核清归档引用证据义务';
    } else {
      try {
        requiresRefEvidence = Boolean(artifactsMod.storyRequiresArchiveReferenceEvidence(native.root, pubDoc.draft));
      } catch (err) {
        requiresRefEvidence = null;
        refEvidenceError = String(err?.message ?? err);
      }
    }
  }
  const outputRoot = pubDoc?.output_root ?? publication?.output_root ?? null;
  const documentPath = completion?.result?.document ?? pubDoc?.draft?.document?.path ?? publication?.document ?? null;
  let outputRootMismatch = false;
  if (outputRoot && documentPath) {
    const outAbs = path.resolve(native.root, outputRoot);
    const docAbs = path.resolve(native.root, documentPath);
    const r = path.relative(outAbs, docAbs);
    if (!r || r.startsWith('..') || path.isAbsolute(r)) outputRootMismatch = true;
  }
  return {
    request_file: rel(native.root, prepared.requestFile),
    blueprint_id: effectiveBpId || null,
    stale,
    origin_gap: prepared.originGap ?? null,
    external_source: prepared.externalSource ?? null,
    source_refs: prepared.sourceRefs ?? [],
    material_sources: prepared.materialSources ?? [],
    current_scope_items: prepared.currentScopeItems ?? [],
    formal_requirement_items: prepared.formalRequirementItems ?? [],
    policy: prepared.intake?.policy ?? null,
    design_intent: prepared.intake?.design_intent ?? null,
    output_root: outputRoot,
    document_path: documentPath,
    output_root_mismatch: outputRootMismatch,
    publication,
    completion,
    archive_pending: archivePending,
    publication_file: fs.existsSync(pubPath) ? rel(native.root, pubPath) : null,
    publication_doc: pubDoc,
    attachments,
    requires_reference_evidence: requiresRefEvidence,
    reference_evidence_error: refEvidenceError,
  };
}

/** 复用宿主短设计验收绑定判定，不另行按编号数组长度推断。 */
export function isCompactPublicationBound(projectRoot, { blueprintId = null, requestFile }) {
  if (!requestFile) return false;
  try {
    const native = loadNative(projectRoot);
    const pubMod = native.module('scripts/utils/design-publication.ts');
    if (typeof pubMod.compactPublicationBound !== 'function') return false;
    return Boolean(pubMod.compactPublicationBound({
      projectRoot: native.root,
      frameworkRoot: native.frameworkRoot,
      blueprintId: String(blueprintId ?? ''),
      requestFile,
    }));
  } catch {
    return false;
  }
}

/** 核验蓝图评审投影（用于独立归档核对 design-review.md），与 readBlueprint 共用同一权威定位、校验与摘要计算。 */
export function validateReviewProjection(projectRoot, blueprintId) {
  if (!blueprintId) return { ok: false, exists: false, path: null, sha256: null, issues: ['缺少蓝图主体标识'] };
  const native = loadNative(projectRoot);
  const res = inspectBlueprintReviewProjection(native, blueprintId);
  if (!res.exists) {
    return { ok: false, exists: false, path: res.path, sha256: null, issues: [`蓝图评审投影不存在：${res.path}`] };
  }
  return {
    ok: res.ok,
    exists: true,
    path: res.path,
    sha256: res.sha256,
    issues: res.issues.map(i => (typeof i === 'string' ? i : i.message || String(i))),
  };
}

/**
 * 统一定位单次操作对应的实际业务根与受管原请求（供 status / check / view / update / publish / usage 共用）。
 * 显式 requestFile 必须相对工程根且与操作目标一致；多候选返回实际选择列表，不按时间猜稿。
 */
export function resolveStoryContext(projectRoot, { feature = null, locator = null, requestFile = null, requireExternalLocator = false } = {}) {
  const root = path.resolve(projectRoot || '.');
  const hasFw = fs.existsSync(path.join(root, 'framework', 'harness', 'package.json'));
  if (requestFile) {
    if (path.isAbsolute(requestFile)) {
      return { ok: false, reason: 'invalid_request_file', message: `--request-file 必须使用相对工程根路径：${requestFile}` };
    }
    const absReq = path.resolve(root, requestFile);
    const relReq = path.relative(root, absReq);
    if (relReq.startsWith('..') || path.isAbsolute(relReq)) {
      return { ok: false, reason: 'invalid_request_file', message: `--request-file 越出工程目录：${requestFile}` };
    }
    if (!fs.existsSync(absReq) || !fs.statSync(absReq).isFile()) {
      return { ok: false, reason: 'request_not_found', message: `原请求文件不存在：${requestFile}` };
    }
    if (!hasFw) {
      return { ok: false, reason: 'framework_unavailable', message: '当前工程未接入受管宿主，无法读取原请求' };
    }
    const rows = findManagedDesignRequests(root, {
      feature: requireExternalLocator ? null : feature,
      locator: requireExternalLocator ? (locator || feature) : locator,
      requestFile,
      includeMismatched: true,
    });
    if (!rows.length) {
      return { ok: false, reason: 'invalid_request_file', message: `不是有效的 component-design 原请求：${requestFile}` };
    }
    const row = rows[0];
    if (!row.target_matches) {
      const targetLabel = requireExternalLocator ? (locator || feature) : (locator || feature);
      return {
        ok: false,
        reason: 'request_target_mismatch',
        message: `原请求 ${row.request_file} 对应主体/外部单（subject=${row.subject_id ?? '无'}，locator=${row.locator ?? '无'}）与本次指定目标 ${targetLabel} 不符，已停止操作`,
        request: row,
      };
    }
    const bpId = row.subject_id || row.locator || feature || '';
    const detail = readManagedDesignRequest(root, { blueprintId: bpId, requestFile: row.request_file });
    if (detail.output_root_mismatch) {
      return { ok: false, reason: 'output_root_mismatch', message: `原请求 ${row.request_file} 的正文路径与 output_root 不一致` };
    }
    return {
      ok: true,
      managed: true,
      request_file: row.request_file,
      row,
      detail,
      output_root: detail.output_root,
      document_path: detail.document_path,
      subject_id: row.subject_id,
      locator: row.locator,
    };
  }

  if (!hasFw) {
    if (requireExternalLocator) {
      return { ok: false, reason: 'framework_unavailable', message: '当前工程未接入受管宿主，无法核验原请求' };
    }
    return { ok: true, managed: false, request_file: null, row: null, detail: null, output_root: null, document_path: null, subject_id: feature, locator };
  }

  const rows = findManagedDesignRequests(root, {
    feature: requireExternalLocator ? null : feature,
    locator: requireExternalLocator ? (locator || feature) : locator,
  });
  if (!rows.length) {
    if (requireExternalLocator) {
      return { ok: false, reason: 'request_not_found', message: `未找到与外部单 ${locator || feature} 匹配的原生原请求` };
    }
    return { ok: true, managed: false, request_file: null, row: null, detail: null, output_root: null, document_path: null, subject_id: feature, locator };
  }
  const enriched = rows.map(row => {
    const bpId = row.subject_id || row.locator || feature || '';
    try {
      const detail = readManagedDesignRequest(root, { blueprintId: bpId, requestFile: row.request_file });
      return { row, detail, error: null };
    } catch (error) {
      return { row, detail: null, error: String(error?.message ?? error) };
    }
  });
  const unreadable = enriched.filter(e => e.error);
  if (unreadable.length) {
    return {
      ok: false,
      reason: 'request_unreadable',
      message: `已找到受管原请求但无法读取：${unreadable.map(e => `${e.row.request_file}（${e.error}）`).join('；')}`,
      candidates: unreadable.map(e => ({ request_file: e.row.request_file, error: e.error })),
    };
  }
  if (enriched.length > 1) {
    return {
      ok: false,
      reason: 'ambiguous_request',
      message: '找到多个受管原请求（含同目录多请求），请用 --request-file 明确指定',
      candidates: enriched.map(e => ({
        request_file: e.row.request_file,
        subject_id: e.row.subject_id,
        locator: e.row.locator,
        output_root: e.detail?.output_root ?? null,
        document_path: e.detail?.document_path ?? null,
        document_sha256: e.detail?.publication_doc?.draft?.document?.sha256 ?? null,
      })),
    };
  }
  const chosen = enriched[0];
  if (chosen.detail.output_root_mismatch) {
    return { ok: false, reason: 'output_root_mismatch', message: `原请求 ${chosen.row.request_file} 的正文路径与 output_root 不一致` };
  }
  return {
    ok: true,
    managed: true,
    request_file: chosen.row.request_file,
    row: chosen.row,
    detail: chosen.detail,
    output_root: chosen.detail.output_root,
    document_path: chosen.detail.document_path,
    subject_id: chosen.row.subject_id,
    locator: chosen.row.locator,
  };
}

export function extractWorkUnitAcceptedActivities(projectRoot, {
  runId, feature, reportDir, events = [], runEnd = null, evidence = null, tools = [], deliveredChanges = [],
  parseQualityReview = null,
}) {
  const parseReplyJson = (text) => {
    const s = String(text ?? '').trim();
    if (!s) return null;
    try { return JSON.parse(s); } catch {}
    const fenced = /```json\s*([\s\S]*?)```/i.exec(s);
    if (fenced) { try { return JSON.parse(fenced[1]); } catch {} }
    const start = s.indexOf('{'), end = s.lastIndexOf('}');
    if (start >= 0 && end > start) { try { return JSON.parse(s.slice(start, end + 1)); } catch {} }
    return null;
  };
  const eventOwnedPaths = (ev, phaseName) => {
    const paths = [];
    for (const arr of [ev.owned, ev.produced]) {
      if (Array.isArray(arr)) {
        for (const row of arr) if (typeof row?.path === 'string') paths.push(row.path.replace(/\\/g, '/'));
      }
    }
    if (Array.isArray(ev.observations)) {
      for (const row of ev.observations) {
        if (row?.owner === phaseName && typeof row?.path === 'string') paths.push(row.path.replace(/\\/g, '/'));
      }
    }
    return paths;
  };
  const out = [];
  const isVerifyOnly = runEnd?.completion_target === 'verification';
  const runDir = path.resolve(projectRoot, reportDir);

  if (!isVerifyOnly && evidence?.completionEligible === true) {
    const deliveredSet = new Set((deliveredChanges ?? []).map(row => String(typeof row === 'string' ? row : (row?.path ?? '')).replace(/\\/g, '/')).filter(Boolean));
    if (deliveredSet.size > 0) {
      const invByPath = new Map();
      for (const ev of events ?? []) {
        if (!ev || ev.type !== 'phase_write_observed' || ev.phase !== 'work-unit-author') continue;
        const invId = typeof ev.invoke_id === 'string' && ev.invoke_id.trim() ? ev.invoke_id.trim() : null;
        if (!invId) continue;
        for (const p of eventOwnedPaths(ev, 'work-unit-author')) {
          if (!deliveredSet.has(p)) continue;
          if (!invByPath.has(p)) invByPath.set(p, new Set());
          invByPath.get(p).add(invId);
        }
      }
      // 只有每个已交付路径能唯一归属到单次作者调用，才按调用归时；同路径多调用无法分摊时记未归属+计时缺口
      const uniqueAuthors = new Set();
      let authorAmbiguous = invByPath.size === 0;
      for (const invs of invByPath.values()) {
        if (invs.size !== 1) {
          authorAmbiguous = true;
          break;
        }
        uniqueAuthors.add([...invs][0]);
      }
      if (!authorAmbiguous && uniqueAuthors.size > 0) {
        for (const invId of uniqueAuthors) {
          out.push({ id: `invoke:${runId}:${invId}`, step: 'coding', invoke_id: invId, kind: 'invoke' });
        }
      } else {
        out.push({
          id: `coding:${feature}:${runId}:${evidence.candidateSha256 || 'current'}`,
          step: 'coding',
          invoke_id: null,
          kind: 'unattributed',
          timing_gap: `工作单元 ${runId} 存在已交付变更，但无法从原生记录唯一归属到具体作者调用，保留 coding 完成行而不填零`,
        });
      }
    }
  }

  const acceptedResults = (Array.isArray(evidence?.workUnitResults) ? evidence.workUnitResults : [])
    .filter(r => r && (r.status === 'satisfied' || r.status === 'counterexample'));
  const acceptedDefects = Array.isArray(evidence?.qualityDefects) ? evidence.qualityDefects : [];
  const acceptedQuality = acceptedDefects.length > 0;
  if (acceptedResults.length > 0 || acceptedQuality) {
    const candidateSha = typeof evidence?.candidateSha256 === 'string' && evidence.candidateSha256.trim()
      ? evidence.candidateSha256.trim() : null;
    const issuesByInvoke = evidence?.judgmentIssues && typeof evidence.judgmentIssues === 'object'
      ? evidence.judgmentIssues : {};
    const authorSessions = new Set(
      (events ?? [])
        .filter(e => e?.phase === 'work-unit-author' && typeof e?.provider_session_id === 'string' && e.provider_session_id.trim())
        .map(e => e.provider_session_id.trim()),
    );
    const verifierStarts = new Set();
    const verifierEnds = new Map();
    const verifierSettled = new Map();
    for (const ev of events ?? []) {
      if (!ev || typeof ev.invoke_id !== 'string' || !ev.invoke_id.trim()) continue;
      const id = ev.invoke_id.trim();
      if (ev.type === 'agent_invoke_start' && ev.phase === 'work-unit-verifier') verifierStarts.add(id);
      if (ev.type === 'agent_invoke_end' && ev.phase === 'work-unit-verifier') verifierEnds.set(id, ev);
      if (ev.type === 'agent_process_settled') verifierSettled.set(id, ev);
    }
    const hasVerifierLifecycle = verifierStarts.size > 0 || verifierEnds.size > 0;

    // 仅收集具备候选摘要匹配、独立会话、无判词缺陷且原件摘要校验通过的候审核验调用
    const candidates = [];
    const seenVerifiers = new Set();
    if (candidateSha) {
      for (const ev of events ?? []) {
        if (!ev || ev.type !== 'work_unit_evidence' || typeof ev.invoke_id !== 'string' || !ev.invoke_id.trim()) continue;
        const invId = ev.invoke_id.trim();
        if (seenVerifiers.has(invId)) continue;
        if (ev.candidate_sha256 !== candidateSha) continue;
        if (Array.isArray(issuesByInvoke[invId]) && issuesByInvoke[invId].length > 0) continue;
        if (hasVerifierLifecycle) {
          const endEv = verifierEnds.get(invId);
          if (!endEv) continue;
          const vSess = endEv.provider_session_id ?? verifierSettled.get(invId)?.provider_session_id ?? null;
          if (vSess && authorSessions.has(vSess)) continue;
        }
        if (!ev.original?.path || !ev.original?.sha256) continue;
        const origAbs = path.resolve(runDir, ev.original.path);
        if (!fs.existsSync(origAbs) || !fs.statSync(origAbs).isFile()) continue;
        const origBytes = fs.readFileSync(origAbs);
        if (sha256Hex(origBytes) !== ev.original.sha256) continue;
        const origText = origBytes.toString('utf8');
        const parsed = parseReplyJson(origText);
        if (!parsed || typeof parsed !== 'object') continue;
        const parsedQuality = typeof parseQualityReview === 'function' ? (parseQualityReview(origText) ?? null) : null;
        seenVerifiers.add(invId);
        candidates.push({ invId, parsed, parsedQuality });
      }
    }

    // 按被采信结果逐条检查是否能唯一归属到单次调用；多条记录结果行相同或无法唯一归属时一律判不可归属
    const attributedInvokes = new Set();
    let verifierAmbiguous = false;
    for (const target of acceptedResults) {
      const owners = candidates.filter(({ parsed }) => {
        const rows = Array.isArray(parsed.results) ? parsed.results : [];
        return rows.some(row => row && row.expectation === target.expectation_number && row.status === target.status);
      });
      if (owners.length === 1) {
        attributedInvokes.add(owners[0].invId);
      } else {
        verifierAmbiguous = true;
      }
    }
    const defectKeyOf = (d) => {
      const loc = String(d?.location ?? '').trim();
      const ce = String(d?.counterexample ?? '').trim();
      return (loc || ce) ? `${loc}\0${ce}` : '';
    };
    if (acceptedQuality) {
      if (typeof parseQualityReview !== 'function') {
        verifierAmbiguous = true;
      } else {
        for (const targetDef of acceptedDefects) {
          const targetKey = defectKeyOf(targetDef);
          if (!targetKey) { verifierAmbiguous = true; continue; }
          const dOwners = candidates.filter(({ parsedQuality }) => {
            const defs = Array.isArray(parsedQuality?.defects) ? parsedQuality.defects : [];
            return defs.some(d => defectKeyOf(d) === targetKey);
          });
          if (dOwners.length === 1) attributedInvokes.add(dOwners[0].invId);
          else verifierAmbiguous = true;
        }
      }
    }

    if (!verifierAmbiguous && attributedInvokes.size > 0) {
      for (const invId of attributedInvokes) {
        out.push({ id: `invoke:${runId}:${invId}`, step: 'review', invoke_id: invId, kind: 'invoke' });
      }
    } else {
      out.push({
        id: `review:${feature}:${runId}:${candidateSha || 'current'}`,
        step: 'review',
        invoke_id: null,
        kind: 'unattributed',
        timing_gap: `工作单元 ${runId} 已有被采信的独立判词，但无法从原生记录唯一归属到具体核验调用，保留 review 完成行而不填零`,
      });
    }
  }

  for (const tool of tools ?? []) {
    if (!tool || tool.executed !== true || tool.successful !== true) continue;
    if (tool.operation !== 'ut' && tool.operation !== 'testing') continue;
    out.push({
      id: `tool:${runId}:${tool.operation}:${tool.invoke_id}`,
      step: tool.operation,
      invoke_id: tool.invoke_id,
      operation: tool.operation,
      kind: 'tool',
    });
  }
  return out;
}

/**
 * 严格只读查询受管运行（Goal / 直接设计请求）的已完成事实（零写盘）。
 */
export function readManagedRunState(projectRoot, { feature = null, runId = null, requestFile = null } = {}) {
  const native = loadNative(projectRoot);
  const featuresDir = readFeaturesDir(native.root);
  if (runId && feature) {
    const gm = native.module('scripts/utils/goal-manifest.ts');
    const origin = native.module('scripts/utils/delivery-origin.ts');
    const runner = native.module('scripts/utils/goal-runner-phase.ts');
    const work = native.module('scripts/utils/work-unit-completion.ts');
    const design = native.module('scripts/utils/initial-design-delivery.ts');
    const pubMod = native.module('scripts/utils/design-publication.ts');
    const submitted = gm.loadGoalRunManifestFromRun(native.root, runId, { feature, featuresDir });
    const manifest = origin.originalDeliveryForManifest(native.root, submitted) ?? submitted;
    const events = runner.loadAuthoritativeEvents(path.join(native.root, manifest.report_dir, 'events.jsonl'));
    const end = runner.resolveEffectiveRunEnd(events);
    const initial = gm.isInitialDesignManifest(manifest);

    const readRunTools = (rFeature, rRunId, rEvents, candidateSha) => {
      if (!candidateSha || typeof work.readCurrentWorkUnitTools !== 'function') return [];
      return work.readCurrentWorkUnitTools(native.root, rFeature, rRunId, rEvents, candidateSha) ?? [];
    };
    const extractInitialAcceptedActivities = ({ rRunId, rFeature, rEvents, designAccepted, designKind, bpRead, pubDetail }) => {
      const eventOwnedPaths = (ev, phaseName) => {
        const paths = [];
        for (const arr of [ev.owned, ev.produced]) {
          if (Array.isArray(arr)) {
            for (const row of arr) if (typeof row?.path === 'string') paths.push(row.path.replace(/\\/g, '/'));
          }
        }
        if (Array.isArray(ev.observations)) {
          for (const row of ev.observations) {
            if (row?.owner === phaseName && typeof row?.path === 'string') paths.push(row.path.replace(/\\/g, '/'));
          }
        }
        return paths;
      };
      const out = [];
      if (designAccepted && designKind !== 'none') {
        const seen = new Set();
        const designInvokes = [];
        for (const ev of rEvents ?? []) {
          if (!ev || ev.type !== 'phase_write_observed' || ev.phase !== 'initial-design-author') continue;
          const invId = typeof ev.invoke_id === 'string' && ev.invoke_id.trim() ? ev.invoke_id.trim() : null;
          if (!invId || seen.has(invId)) continue;
          if (eventOwnedPaths(ev, 'initial-design-author').length > 0) {
            seen.add(invId);
            designInvokes.push(invId);
          }
        }
        if (designInvokes.length) {
          for (const invId of designInvokes) {
            out.push({ id: `invoke:${rRunId}:${invId}`, step: 'design', invoke_id: invId, kind: 'invoke' });
          }
        } else {
          out.push({
            id: `design:${rFeature}:${rRunId}`,
            step: 'design',
            invoke_id: null,
            kind: 'unattributed',
            timing_gap: `正式设计（${rRunId}）已准入，但宿主未将设计交回归属到具体调用，保留 design 完成行而不填零`,
          });
        }
        const qInfo = designKind === 'full' ? bpRead?.blueprint?.review_summary?.questioning : null;
        if (qInfo && typeof qInfo === 'object') {
          const qSrc = typeof qInfo.source === 'string' ? qInfo.source : (typeof qInfo.source?.path === 'string' ? qInfo.source.path : '');
          const qMatch = /phases\/(?:initial-design-questioning|design-repair-questioning)\/([^/]+)\//.exec(qSrc.replace(/\\/g, '/'));
          if (qMatch?.[1]) {
            out.push({ id: `invoke:${rRunId}:${qMatch[1]}`, step: 'review', invoke_id: qMatch[1], kind: 'invoke' });
          } else {
            out.push({
              id: `design-questioning:${rFeature}:${rRunId}`,
              step: 'review',
              invoke_id: null,
              kind: 'unattributed',
              timing_gap: `设计独立质询（${rRunId}）已采信，但原件未提供具体调用号，保留 review 完成行而不填零`,
            });
          }
        }
      }
      const pubDoc = pubDetail?.publication_doc;
      if (pubDetail?.completion?.required && pubDetail?.completion?.complete && pubDoc?.draft?.document?.sha256
        && pubDoc.draft.status !== 'needs_owner') {
        const authorInv = typeof pubDoc.draft.author_invocation === 'string' && pubDoc.draft.author_invocation.trim()
          ? pubDoc.draft.author_invocation.trim() : null;
        out.push({
          id: `invoke:${authorInv || `draft:${pubDoc.draft.document.sha256}`}`,
          step: 'story',
          invoke_id: authorInv,
          kind: authorInv ? 'invoke' : 'unattributed',
          ...(authorInv ? {} : { timing_gap: '成文缺少具体调用号，保留 story 完成行而不填零' }),
        });
        const rev = pubDoc.review;
        if (rev?.verdict?.status === 'ready' && rev?.invoke_id) {
          out.push({ id: `invoke:${rev.invoke_id}`, step: 'review', invoke_id: rev.invoke_id, kind: 'invoke' });
        }
      }
      return out;
    };
    const collectRunCandidateInputs = (rEvents) => {
      const inputs = [];
      for (const ev of rEvents ?? []) {
        if (!ev || typeof ev !== 'object') continue;
        const subj = ev.work_unit_subject;
        if (Array.isArray(subj?.inputs)) {
          for (const item of subj.inputs) {
            if (typeof item === 'string') inputs.push(item);
            else if (typeof item?.path === 'string') inputs.push(item.path);
          }
        }
        const bindingTargets = ev.work_unit_tool_result?.binding?.targets;
        if (Array.isArray(bindingTargets)) {
          for (const t of bindingTargets) if (typeof t === 'string') inputs.push(t);
        }
      }
      return inputs;
    };
    const manifestActor = (m) => {
      const agent = typeof m?.adapter === 'string' && m.adapter.trim() ? m.adapter.trim() : null;
      const model = typeof m?.adapter_model_pin?.model === 'string' && m.adapter_model_pin.model.trim()
        ? m.adapter_model_pin.model.trim() : null;
      return (agent || model) ? { agent, model } : null;
    };

    if (initial) {
      const proj = design.projectInitialDesignDelivery({ projectRoot: native.root, frameworkRoot: native.frameworkRoot, manifest });
      const owned = Object.fromEntries(work.readWorkUnitOwnedRuns(native.root, manifest));
      let deliveryActivity = null;
      let runs = [];
      let childReadError = null;
      try {
        deliveryActivity = origin.readOriginalDeliveryActivity(native.root, manifest);
      } catch (error) {
        childReadError = String(error?.message ?? error);
      }
      const rawRuns = deliveryActivity?.runs?.length
        ? deliveryActivity.runs
        : [{ manifest, events }];
      const candidateInputs = new Set();

      let sourceInfo = null;
      let pubDetail = null;
      let designAccepted = false;
      let designKind = 'none';
      let bpRead = null;
      try {
        const src = design.readInitialDesignSource(native.root, native.frameworkRoot, manifest);
        if (src?.intake && !src.originGap) {
          const reqOpts = design.initialDesignRequestOptions(native.root, native.frameworkRoot, manifest);
          const bpPolicy = src.intake?.policy?.blueprint ?? 'full';
          for (const t of src.intake?.targets ?? []) if (typeof t === 'string') candidateInputs.add(t);
          if (src.requestFile && fs.existsSync(src.requestFile)) {
            try {
              const reqDoc = JSON.parse(fs.readFileSync(src.requestFile, 'utf8'));
              for (const t of reqDoc?.intake_context?.targets ?? reqDoc?.targets ?? []) {
                if (typeof t === 'string') candidateInputs.add(t);
              }
            } catch {}
          }
          if (bpPolicy === 'compact') {
            designKind = 'compact';
            designAccepted = typeof pubMod.compactPublicationBound === 'function'
              ? Boolean(pubMod.compactPublicationBound(reqOpts)) : false;
          } else if (bpPolicy !== 'none' && bpPolicy !== 'trivial') {
            designKind = 'full';
            bpRead = readBlueprint(native.root, manifest.feature, 'draft');
            designAccepted = Boolean(bpRead.status === 'ok' && bpRead.admitted && bpRead.blueprint?.review_summary?.admission?.status === 'pass');
          }
          sourceInfo = {
            request_file: rel(native.root, src.requestFile),
            blueprint_policy: bpPolicy,
          };
          if (reqOpts?.requestFile) {
            pubDetail = readManagedDesignRequest(native.root, { blueprintId: manifest.feature, requestFile: reqOpts.requestFile });
          }
        }
      } catch {}

      runs = rawRuns.map(r => {
        const rIsInitial = gm.isInitialDesignManifest(r.manifest);
        const rEvents = Array.isArray(r.events) ? r.events : [];
        const rEnd = runner.resolveEffectiveRunEnd(rEvents);
        const rEvidence = rIsInitial ? null : work.readWorkUnitCompletion(native.root, r.manifest.feature, r.manifest.run_id);
        const rTools = rEvidence?.candidateSha256
          ? readRunTools(r.manifest.feature, r.manifest.run_id, rEvents, rEvidence.candidateSha256)
          : [];
        for (const p of collectRunCandidateInputs(rEvents)) candidateInputs.add(p);
        const accepted = rIsInitial
          ? extractInitialAcceptedActivities({
            rRunId: r.manifest.run_id, rFeature: r.manifest.feature, rEvents,
            designAccepted, designKind, bpRead, pubDetail,
          })
          : extractWorkUnitAcceptedActivities(native.root, {
            runId: r.manifest.run_id, feature: r.manifest.feature, reportDir: r.manifest.report_dir,
            events: rEvents, runEnd: rEnd, evidence: rEvidence, tools: rTools,
            deliveredChanges: typeof work.authorChanges === 'function' ? (work.authorChanges(native.root, rEvents) ?? []) : [],
            parseQualityReview: typeof work.parseQualityReview === 'function' ? work.parseQualityReview : null,
          });
        return {
          run_id: r.manifest.run_id,
          feature: r.manifest.feature,
          report_dir: r.manifest.report_dir,
          created_at: r.manifest.created_at ?? null,
          is_initial: rIsInitial,
          actor: manifestActor(r.manifest),
          run_end: rEnd ?? null,
          evidence: rEvidence ?? null,
          tools: rTools,
          accepted_activities: accepted,
          events: rEvents,
        };
      });

      return {
        kind: 'initial_design_delivery',
        feature: manifest.feature,
        run_id: manifest.run_id,
        request_run_id: runId,
        report_dir: manifest.report_dir,
        created_at: manifest.created_at ?? null,
        actor: manifestActor(manifest),
        verification_only: Boolean(design.initialDesignVerificationOnly(manifest)),
        complete: proj.complete === true,
        status: proj.status,
        stage: proj.stage,
        next_action: proj.next_action ?? null,
        publication: proj.publication ?? null,
        publication_detail: pubDetail,
        design_source: sourceInfo,
        design_accepted: designAccepted,
        design_kind: designKind,
        owned_runs: owned,
        child_read_error: childReadError,
        runs,
        candidate_inputs: [...candidateInputs],
        delivery_activity: deliveryActivity
          ? { calls: deliveryActivity.calls, active_ms: deliveryActivity.active_ms, first_start_ms: deliveryActivity.firstAuthoritativeStartMs }
          : null,
        run_end: end ?? null,
        events,
      };
    }
    const evidence = work.readWorkUnitCompletion(native.root, manifest.feature, manifest.run_id);
    const tools = evidence?.candidateSha256
      ? readRunTools(manifest.feature, manifest.run_id, events, evidence.candidateSha256)
      : [];
    const candidateInputs = [...new Set(collectRunCandidateInputs(events))];
    const accepted = extractWorkUnitAcceptedActivities(native.root, {
      runId: manifest.run_id, feature: manifest.feature, reportDir: manifest.report_dir,
      events, runEnd: end, evidence, tools,
      deliveredChanges: typeof work.authorChanges === 'function' ? (work.authorChanges(native.root, events) ?? []) : [],
      parseQualityReview: typeof work.parseQualityReview === 'function' ? work.parseQualityReview : null,
    });
    return {
      kind: 'goal_run',
      feature: manifest.feature,
      run_id: manifest.run_id,
      request_run_id: runId,
      report_dir: manifest.report_dir,
      created_at: manifest.created_at ?? null,
      actor: manifestActor(manifest),
      verification_only: end?.completion_target === 'verification',
      complete: evidence?.completionEligible === true,
      status: end?.status ?? null,
      completion_target: end?.completion_target ?? null,
      evidence: evidence ?? null,
      tools,
      candidate_inputs: candidateInputs,
      runs: [{
        run_id: manifest.run_id,
        feature: manifest.feature,
        report_dir: manifest.report_dir,
        created_at: manifest.created_at ?? null,
        is_initial: false,
        actor: manifestActor(manifest),
        run_end: end ?? null,
        evidence: evidence ?? null,
        tools,
        accepted_activities: accepted,
        events,
      }],
      run_end: end ?? null,
      events,
    };
  }
  if (requestFile) {
    const found = findManagedDesignRequests(native.root, { requestFile, includeMismatched: true });
    if (!found.length) throw new Error(`找不到受管原请求：${requestFile}`);
    const row = found[0];
    const bpId = feature || row.subject_id || row.locator;
    return {
      kind: 'direct_design_request',
      subject_id: row.subject_id,
      design_target: row.design_target,
      locator: row.locator,
      ...readManagedDesignRequest(native.root, { blueprintId: bpId, requestFile: row.request_file }),
    };
  }
  throw new Error('readManagedRunState 需要 feature + runId 或 requestFile');
}
