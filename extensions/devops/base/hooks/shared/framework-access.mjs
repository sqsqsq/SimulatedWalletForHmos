/**
 * 只读对接 Maison 原生宿主：身份解析、蓝图与独立采用读取、原生受管请求与出版查询、受管运行只读投影。
 *
 * 移出受管主路径重演蓝图准入的 scopeConsumption / authorityOf 及旧阶段报告目录；
 * 保留独立导入真实使用的原件与版本展开，并统一 S03 / S13 / S14 的原生只读入口。
 */
import * as fs from 'node:fs';
import { createRequire } from 'node:module';
import * as path from 'node:path';
import { markdownLinks } from '../../skills/story/scripts/core/story-check.mjs';

const loaded = new Map();

/**
 * @param {string} projectRoot 消费工程根（含 framework.config.json 与 framework/）
 * @returns {{ root: string, frameworkRoot: string, harness: string, require: (id: string) => any, module: (rel: string) => any }}
 */
export function loadNative(projectRoot) {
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
 * 前后两次核对 artifactSha256 防读取期间被改写（stale），不重演原生契约权威检查或私有 consumption 判定。
 */
export function readBlueprint(projectRoot, blueprintId, purpose = 'draft', consume = null) {
  const native = loadNative(projectRoot);
  const paths = native.module('scripts/utils/component-blueprint-path.ts');
  const check = native.module('scripts/check-component-blueprint.ts');
  let first;
  let checked;
  try {
    first = paths.loadCanonicalBlueprint(native.root, blueprintId);
    checked = check.checkCanonicalComponentBlueprint(native.root, blueprintId);
  } catch (e) {
    return failure(e?.code === 'component_blueprint_missing' ? 'missing' : 'invalid', e);
  }
  if (checked.artifactSha256 !== first.artifactSha256) {
    return { status: 'stale', issues: [{ code: 'blueprint_changed_while_reading', message: '读取期间蓝图被改写，重新读取' }] };
  }
  const admitted = !(checked.issues ?? []).some(i => i?.severity === 'BLOCKER');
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
    blueprint_ref: blueprintRef(checked, blueprintId), admitted, issues: checked.issues ?? [],
    projection: readProjection(native, checked, blueprintId),
    units: admitted ? activeUnits(native, projectRoot, blueprintId) : [],
    source_index: sourceIndex,
  };
  if (purpose === 'delivery' && !admitted) out.status = 'not_admitted';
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

function readProjection(native, checked, blueprintId) {
  const file = path.join(path.dirname(checked.canonicalPath), 'component-blueprint.review.md');
  const out = { path: rel(native.root, file) };
  if (!fs.existsSync(file)) return { ...out, status: 'missing', issues: [] };
  const issues = native.module('scripts/utils/blueprint-host-seams.ts')
    .validateBlueprintReviewPublication(fs.readFileSync(file, 'utf8'), native.root, String(blueprintId));
  return { ...out, status: issues.length ? 'stale' : 'valid', issues };
}

function resolveIdentityParts(native, feature) {
  const identity = native.module('scripts/utils/feature-identity.js');
  const { loadFrameworkConfig } = native.module('config.ts');
  const kind = identity.classifyFeatureId(feature);
  const relPath = identity.featureRelativePath(feature);
  const featuresDir = loadFrameworkConfig(native.root).paths?.features_dir ?? 'doc/features';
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
    return { ...out, ...failure('invalid', e) };
  }
}

export function featureDir(projectRoot, feature) {
  return featureIdentity(projectRoot, feature).dir ?? null;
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
  try {
    return path.posix.normalize(native.module('scripts/utils/project-relative-path.ts')
      .validateProjectRelativePath(native.root, String(ref ?? '').split('#')[0], 'source_ref'));
  } catch {
    return null;
  }
}

const withScheme = ref => /^[A-Za-z][A-Za-z0-9+.-]*:/.test(String(ref ?? ''));

function sourcesOf(native, blueprint, requirement, checked) {
  const out = {
    status: 'ok', sources: [], support: [], conflicts: [], projectFiles: [],
    authorityFiles: [], authorityIssues: [], requirements: [], problems: [],
  };
  const featuresDir = native.module('config.ts').loadFrameworkConfig(native.root).paths?.features_dir ?? 'doc/features';
  const root = `${path.posix.normalize(featuresDir)}/${requirement}`;
  const fileAt = ref => projectFile(native, ref);
  const designDir = checked.canonicalPath ? `${path.posix.dirname(rel(native.root, checked.canonicalPath))}/` : null;
  const designRecord = (r, file) => Boolean(r.design && designDir && file?.startsWith(designDir));
  for (const item of native.module('scripts/utils/blueprint-requirement-traceability.ts').currentScopeItems(blueprint)) {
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

  const resolve = native.module('scripts/utils/blueprint-requirement-traceability.ts').resolveCurrentScopeSource;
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
        const got = resolve(native.root, r.path);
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

/**
 * 严格只读定位原生 component-design 原请求（供 S03 status、S13 独立归档、S14 末轮结算共用）。
 * 按 design_target / blueprint.blueprint_id / origin_request 原 Goal / external_source.locator 交叉核对身份，
 * 绝不按最新时间或正文上一级目录名猜测内部主体。
 */
export function findManagedDesignRequests(projectRoot, { feature = null, locator = null, requestFile = null } = {}) {
  const native = loadNative(projectRoot);
  const autoReq = native.module('scripts/utils/automatic-request.ts');
  const { loadFrameworkConfig } = native.module('config.ts');
  const cfg = loadFrameworkConfig(native.root);
  const candidates = [];
  if (requestFile) {
    const abs = path.isAbsolute(requestFile) ? path.resolve(requestFile) : path.resolve(native.root, requestFile);
    if (fs.existsSync(abs) && fs.statSync(abs).isFile()) candidates.push(abs);
  } else {
    const roots = new Set([
      path.join(native.root, 'doc', 'reports', 'request'),
      ...(cfg?.paths?.reports_dir ? [path.resolve(native.root, cfg.paths.reports_dir)] : []),
      path.resolve(native.root, cfg?.paths?.features_dir ?? 'doc/features'),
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
    const subjectId = doc.design_target?.blueprint_id
      ?? doc.blueprint?.blueprint_id
      ?? doc.intake_context?.design_intent?.blueprint_id
      ?? originFeature
      ?? null;
    const extLocator = doc.external_source?.locator ?? doc.intake_context?.design_intent?.source?.locator ?? null;
    if (!requestFile) {
      const hitFeature = Boolean(feature && (subjectId === feature || originFeature === feature || extLocator === feature));
      const hitLocator = Boolean(locator && extLocator === locator);
      if ((feature || locator) && !hitFeature && !hitLocator) continue;
    }
    matched.push({
      request_file: reqRel,
      subject_id: subjectId,
      origin_feature: originFeature,
      origin_request: doc.origin_request ?? null,
      external_source: doc.external_source ?? null,
      locator: extLocator,
      publication_file: fs.existsSync(path.join(path.dirname(abs), 'publication.json'))
        ? rel(native.root, path.join(path.dirname(abs), 'publication.json')) : null,
    });
  }
  return matched;
}

/**
 * 严格只读查询单个受管设计请求的来源、出版资格、完成态与应传附件（供 S03 status 与 S13 独立归档共用）。
 */
export function readManagedDesignRequest(projectRoot, { blueprintId, requestFile }) {
  const native = loadNative(projectRoot);
  const autoReq = native.module('scripts/utils/automatic-request.ts');
  const pubMod = native.module('scripts/utils/design-publication.ts');
  const artifactsMod = (() => {
    try { return native.module('scripts/utils/story-publication-artifacts.ts'); } catch { return null; }
  })();
  const options = { projectRoot: native.root, frameworkRoot: native.frameworkRoot, blueprintId, requestFile };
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
  const requiresRefEvidence = Boolean(
    pubDoc?.draft && typeof artifactsMod?.storyRequiresArchiveReferenceEvidence === 'function'
      && (() => { try { return artifactsMod.storyRequiresArchiveReferenceEvidence(native.root, pubDoc.draft); } catch { return false; } })(),
  );
  return {
    request_file: rel(native.root, prepared.requestFile),
    blueprint_id: blueprintId,
    stale,
    origin_gap: prepared.originGap ?? null,
    external_source: prepared.externalSource ?? null,
    source_refs: prepared.sourceRefs ?? [],
    material_sources: prepared.materialSources ?? [],
    current_scope_items: prepared.currentScopeItems ?? [],
    formal_requirement_items: prepared.formalRequirementItems ?? [],
    policy: prepared.intake?.policy ?? null,
    design_intent: prepared.intake?.design_intent ?? null,
    publication,
    completion,
    archive_pending: archivePending,
    publication_file: fs.existsSync(pubPath) ? rel(native.root, pubPath) : null,
    publication_doc: pubDoc,
    attachments,
    requires_reference_evidence: requiresRefEvidence,
  };
}

/**
 * 严格只读查询受管运行（Goal / 直接设计请求）的已完成事实（供 S14 当次结算共用，零写盘）。
 */
export function readManagedRunState(projectRoot, { feature = null, runId = null, requestFile = null } = {}) {
  const native = loadNative(projectRoot);
  const { loadFrameworkConfig } = native.module('config.ts');
  const featuresDir = loadFrameworkConfig(native.root).paths?.features_dir ?? 'doc/features';
  if (runId && feature) {
    const gm = native.module('scripts/utils/goal-manifest.ts');
    const origin = native.module('scripts/utils/delivery-origin.ts');
    const runner = native.module('scripts/utils/goal-runner-phase.ts');
    const work = native.module('scripts/utils/work-unit-completion.ts');
    const design = native.module('scripts/utils/initial-design-delivery.ts');
    const submitted = gm.loadGoalRunManifestFromRun(native.root, runId, { feature, featuresDir });
    const manifest = origin.originalDeliveryForManifest(native.root, submitted) ?? submitted;
    const events = runner.loadAuthoritativeEvents(path.join(native.root, manifest.report_dir, 'events.jsonl'));
    const end = runner.resolveEffectiveRunEnd(events);
    const initial = gm.isInitialDesignManifest(manifest);
    if (initial) {
      const proj = design.projectInitialDesignDelivery({ projectRoot: native.root, frameworkRoot: native.frameworkRoot, manifest });
      const owned = Object.fromEntries(work.readWorkUnitOwnedRuns(native.root, manifest));
      return {
        kind: 'initial_design_delivery',
        feature: manifest.feature,
        run_id: manifest.run_id,
        request_run_id: runId,
        report_dir: manifest.report_dir,
        verification_only: Boolean(design.initialDesignVerificationOnly(manifest)),
        complete: proj.complete === true,
        status: proj.status,
        stage: proj.stage,
        publication: proj.publication ?? null,
        owned_runs: owned,
        run_end: end ?? null,
        events,
      };
    }
    const evidence = work.readWorkUnitCompletion(native.root, manifest.feature, manifest.run_id);
    return {
      kind: 'goal_run',
      feature: manifest.feature,
      run_id: manifest.run_id,
      request_run_id: runId,
      report_dir: manifest.report_dir,
      verification_only: end?.completion_target === 'verification',
      complete: evidence?.completionEligible === true,
      status: end?.status ?? null,
      completion_target: end?.completion_target ?? null,
      evidence: evidence ?? null,
      run_end: end ?? null,
      events,
    };
  }
  if (requestFile) {
    const found = findManagedDesignRequests(native.root, { requestFile });
    if (!found.length) throw new Error(`找不到受管原请求：${requestFile}`);
    const row = found[0];
    const bpId = feature || row.subject_id || row.locator;
    return {
      kind: 'direct_design_request',
      ...readManagedDesignRequest(native.root, { blueprintId: bpId, requestFile: row.request_file }),
    };
  }
  throw new Error('readManagedRunState 需要 feature + runId 或 requestFile');
}
