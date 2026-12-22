/**
 * 已采用材料与原型贡献只读查询（复用 material-inventory，不回引写入模块，不依赖宿主接入层）。
 */
import * as fs from 'node:fs';
import * as path from 'node:path';
import { markdownLinks } from '../../../../hooks/shared/markdown-links.mjs';
import {
  plainFeatureRoot, readTextOrNull, relDisplay, resolveAuthorizedPath,
} from '../../../../hooks/shared/paths.mjs';
import {
  IMG_EXTS, fileDigest, posix, scanPendingInbox,
} from './material-inventory.mjs';

function joinPosix(base, ref) {
  const parts = String(base ?? '').split('/').filter(p => p && p !== '.');
  for (const seg of String(ref ?? '').split(/[\\/]/)) { if (seg === '..') parts.pop(); else if (seg && seg !== '.') parts.push(seg); }
  return parts.join('/');
}

const normSha = s => String(s ?? '').replace(/^sha256:/, '');

function normalizeManifest(m, featureRoot = null) {
  if (!m || typeof m !== 'object' || m.schema !== 1 || !Array.isArray(m.items)) {
    return { schema: m?.schema ?? null, invalidSchema: true, items: null, sources: null, origins: null, materials: null, inbox: null, files: null, drafts: null };
  }
  const sources = [], origins = [], files = [], materials = [];
  for (const it of m.items) {
    const hist = [...(it.history ?? []), it], versions = [];
    for (const h of hist) {
      const ver = h.version ?? it.version, origPath = h.source?.path ?? h.assets?.[0]?.path ?? null;
      const orig = origPath ? { path: origPath, sha256: h.source?.sha256 ?? h.assets?.[0]?.sha256 ?? h.sha256 } : null;
      const read = h.reading?.path ? { path: h.reading.path, sha256: h.reading.sha256 } : null;
      versions.push({ version: ver, dir: h.dir ?? it.dir, acquired_at: h.acquired_at ?? it.acquired_at ?? '', original: orig, readable: read, ...(h.evidence?.path ? { evidence: h.evidence } : {}), image_paths: (h.assets ?? []).map(a => a.path) });
      if (h.evidence?.path) files.push({ path: h.evidence.path, role: 'text', sha256: h.evidence.sha256, source_id: it.id, kind: h.kind, dir: it.dir, version: ver });
      if (read?.path) files.push({ path: read.path, role: h.kind === 'answer' ? 'answer' : h.kind === 'meeting' ? 'raw' : 'text', sha256: read.sha256, source_id: it.id, kind: h.kind, dir: it.dir, version: ver });
      if (orig?.path) files.push({ path: orig.path, role: h.kind === 'answer' ? 'answer_record' : (read ? 'original' : 'image'), sha256: orig.sha256, source_id: it.id, kind: h.kind, dir: it.dir, version: ver });
      for (const a of h.assets ?? []) files.push({ path: a.path, role: a.role ?? 'image', sha256: a.sha256, source_id: it.id, kind: h.kind, dir: it.dir, version: ver });
      if (h.source?.inbox_path) files.push({ path: `inbox/${h.source.inbox_path}`, role: 'alias', sha256: h.source.sha256, source_id: it.id, kind: h.kind, dir: it.dir, version: ver, reference: read ?? orig });
    }
    sources.push({ source_id: it.id, kind: it.kind, class: it.class, origin: it.source ?? {}, versions });
    if (it.kind !== 'answer') {
      const readablePaths = it.adopted?.draft ? [it.adopted.draft] : [...(it.evidence?.path ? [it.evidence.path] : []), ...(it.reading?.path ? [it.reading.path] : [])];
      const imageOnly = !it.reading?.path && !it.adopted?.draft && it.assets?.length === 1 && it.source?.path === it.assets[0]?.path;
      if (!imageOnly) origins.push({ path: it.source?.path ?? it.assets?.[0]?.path ?? '', kind: it.kind, class: it.class, source_id: it.id, version: it.version, sha256: it.source?.sha256 ?? it.sha256, readable_paths: readablePaths, image_paths: (it.assets ?? []).map(a => a.path) });
      for (const a of it.assets ?? []) {
        materials.push({ kind: 'image', source_id: it.id, version: it.version, sha256: a.sha256, paths: [a.path] });
      }
    }
  }
  for (const [dp, d] of Object.entries(m.drafts ?? {})) {
    for (const v of d.versions ?? []) if (v.readable?.path) files.push({ path: v.readable.path, role: 'text', sha256: v.readable.sha256, source_id: `draft:${dp}`, kind: 'draft', version: v.version, components: v.components ?? [] });
    const last = d.versions?.at(-1);
    if (last?.readable?.path) files.push({ path: dp, role: 'text', sha256: last.current_sha256, source_id: `draft:${dp}`, kind: 'draft', version: last.version, components: last.components ?? [], reference: { path: last.readable.path, sha256: last.readable.sha256 } });
  }
  return { schema: 1, digest: m.digest ?? null, items: m.items, sources, origins, materials, inbox: featureRoot ? scanPendingInbox(featureRoot, m.items) : [], files, drafts: m.drafts ?? {}, notes: m.notes ?? {} };
}

function readManifest(ctx) {
  if (!ctx.srcDir) return null;
  const text = readTextOrNull(path.join(ctx.srcDir, 'materials.json'));
  if (text === null) return null;
  try { return normalizeManifest(JSON.parse(text.replace(/^\ufeff/, '')), ctx.featureRoot); } catch { return 'broken'; }
}

/**
 * 基于已读取的蓝图 `source_index`（单一权威来源选择）与材料清单，确定性划分本需求已采用材料、未采用库存与原型/用图资产。
 * - 调用方已解析 `paths`（含 `featureRoot` 与 `featureRel`）时直接复用；未传时按普通单配置解析。
 */
export function resolveAdoptedMaterials(projectRoot, feature, { designRead = null, storyText = null, featureRoot: explicitRoot = null } = {}) {
  const root = path.resolve(projectRoot || '.');
  const fRoot = explicitRoot ? resolveAuthorizedPath(root, [root], explicitRoot) : plainFeatureRoot(root, feature);
  const fRel = relDisplay(root, fRoot);
  const paths = { root, featureRoot: fRoot, featureRel: fRel };
  const manifest = readManifest({ srcDir: path.join(paths.featureRoot, 'AR', 'story-src'), featureRoot: paths.featureRoot });
  const reqs = Array.isArray(designRead?.source_index?.requirements) ? designRead.source_index.requirements : null;
  const req = reqs ? (reqs.find(r => r?.requirement === feature) ?? null) : null;
  const reqFiles = Array.isArray(req?.files) ? req.files : [];
  const conflictFiles = Array.isArray(req?.conflictFiles) ? req.conflictFiles : [];
  const adoptedGaps = [];
  const emptyResult = (extra = {}) => ({
    adoptedMaterials: [], inventoryMaterials: [], adoptedPrototypes: [], availablePrototypes: [],
    adoptedFiles: reqFiles, conflictFiles, meetings: [], manifestDigest: null,
    adopted_gaps: adoptedGaps, ...extra,
  });
  if (manifest === 'broken' || manifest?.invalidSchema) {
    const manifestError = manifest === 'broken'
      ? `${paths.featureRel}/AR/story-src/materials.json 解析失败（源损坏）`
      : `${paths.featureRel}/AR/story-src/materials.json schema 无效（仅支持 schema 1）`;
    adoptedGaps.push({ kind: 'manifest_error', feature, reason: manifestError, return_to: 'story' });
    return emptyResult({ manifest_error: manifestError });
  }
  if (!manifest) {
    if (designRead && designRead.status && designRead.status !== 'ok') {
      adoptedGaps.push({ kind: 'design_source_error', feature, reason: `蓝图来源读取异常：${designRead.status}`, return_to: 'design' });
    }
    return emptyResult();
  }
  if (designRead && designRead.status && designRead.status !== 'ok') {
    adoptedGaps.push({ kind: 'design_source_error', feature, reason: `蓝图来源读取异常（${designRead.status}），无法核对 ${feature} 采用版本`, return_to: 'design' });
  } else if (reqs && !req) {
    adoptedGaps.push({
      kind: 'missing_requirement_row',
      feature,
      reason: `source_index.requirements 中缺少 ${feature} 对应的正式采用行（保留原有材料索引，不以其他需求行冒替）`,
      return_to: 'design',
    });
  }
  for (const prob of designRead?.source_index?.problems ?? []) {
    const msg = String(prob ?? '').trim();
    if (msg && !adoptedGaps.some(g => g.reason === msg)) {
      adoptedGaps.push({ kind: 'source_index_problem', feature, reason: msg, return_to: /materials\.json|材料索引/.test(msg) ? 'story' : 'design' });
    }
  }
  const seenReqFilePaths = new Set();
  for (const f of reqFiles) {
    if (!f?.path || f.reference) continue;
    const normP = posix(f.path);
    if (seenReqFilePaths.has(normP)) continue;
    seenReqFilePaths.add(normP);
    const abs = path.isAbsolute(f.path) ? f.path : path.resolve(paths.root, f.path);
    const actualSha = fileDigest(abs);
    if (!actualSha) {
      adoptedGaps.push({
        kind: 'missing_adopted_file',
        feature,
        path: f.path,
        reason: `已采用原件缺失：${f.path}（${f.source_id ?? 'source'}@v${f.version ?? '?'}）`,
        return_to: 'story',
      });
      continue;
    }
    const wantSha = f.sha256 ? normSha(f.sha256) : '';
    if (wantSha && actualSha !== wantSha) {
      adoptedGaps.push({
        kind: 'adopted_sha_mismatch',
        feature,
        path: f.path,
        reason: `已采用原件摘要不匹配：${f.path}（期望 ${wantSha.slice(0, 12)}，实际 ${actualSha.slice(0, 12)}）`,
        return_to: 'story',
      });
    }
  }
  const relPrefix = `${paths.featureRel}/`;
  const featRelOf = (rawPath) => {
    const p = posix(rawPath).replace(/^\.\//, '');
    return p.startsWith(relPrefix) ? p.slice(relPrefix.length) : p;
  };
  const adoptedDocKeys = new Set();
  const adoptedUxKeys = new Set();
  const blueprintImagePaths = new Set();
  for (const f of reqFiles) {
    const fRel = f?.path ? featRelOf(f.path) : '';
    if (f?.role === 'image') {
      if (fRel) blueprintImagePaths.add(fRel);
      if (f.source_id && f.version !== undefined && f.version !== null) {
        adoptedUxKeys.add(`${f.source_id}@${f.version}`);
      }
      continue;
    }
    if (f?.source_id && !String(f.source_id).startsWith('draft:') && f.version !== undefined && f.version !== null) {
      adoptedDocKeys.add(`${f.source_id}@${f.version}`);
    }
  }
  const storyImagePaths = new Set();
  const isRealImageRow = r => r?.role === 'image' && r?.path && !r?.reference && IMG_EXTS.has(path.posix.extname(String(r.path)).toLowerCase());
  const regImgFiles = new Map((manifest.files ?? []).filter(isRealImageRow).map(r => [r.path, r]));
  for (const line of String(storyText ?? '').split(/\r?\n/)) {
    for (const l of markdownLinks(line).links) {
      if (!l.image || !l.target || /^[a-z][a-z0-9+.-]*:/i.test(l.target) || /^[#/]/.test(l.target)) continue;
      let clean; try { clean = decodeURIComponent(l.target.split(/[?#]/)[0]); } catch { continue; }
      const joined = joinPosix('AR', clean);
      if (regImgFiles.has(joined)) storyImagePaths.add(joined);
    }
  }
  const adoptedFileRels = new Set(reqFiles.map(f => (f?.path ? featRelOf(f.path) : '')).filter(Boolean));
  const draftVersions = Object.values(manifest.drafts ?? {}).flatMap(d => d?.versions ?? []);
  const draftForVersion = (sid, ver) => {
    const comp = `${sid}@${ver}`;
    const hits = draftVersions.filter(dv => dv?.readable?.path && (dv.components ?? []).includes(comp));
    const exactAdopted = hits.findLast(dv => adoptedFileRels.has(dv.readable.path));
    return exactAdopted?.readable?.path ? `${paths.featureRel}/${posix(exactAdopted.readable.path)}` : null;
  };
  const assetRows = (manifest.files ?? []).filter(isRealImageRow);
  const bp = designRead?.blueprint ?? null;
  const bpRefNotes = new Map();
  const nodeNoteByRef = new Map();
  const addRefNote = (rawRef, text) => {
    const cleanRef = posix(String(rawRef ?? '').split('#')[0].trim()).replace(/^\.\//, '');
    const t = String(text ?? '').trim();
    if (!cleanRef || !t || bpRefNotes.has(cleanRef)) return;
    bpRefNotes.set(cleanRef, t);
  };
  const views = Array.isArray(bp?.design_views) ? bp.design_views : Object.values(bp?.design_views ?? {});
  for (const vw of views) {
    for (const nd of vw?.nodes ?? []) {
      const nText = String(nd?.summary || nd?.description || nd?.name || '').trim();
      if (vw?.view_id && nd?.node_id && nText) nodeNoteByRef.set(`view:${vw.view_id}/node:${nd.node_id}`, nText);
      addRefNote(nd?.provenance?.source_ref, nText);
    }
  }
  const traceMap = new Map();
  for (const tr of bp?.discovery?.requirement_traceability ?? []) {
    if (tr?.item_id && Array.isArray(tr?.blueprint_refs)) traceMap.set(tr.item_id, tr.blueprint_refs);
  }
  for (const sc of bp?.discovery?.inputs?.current_scope_items ?? []) {
    const traceNote = (traceMap.get(sc?.item_id) ?? []).map(ref => nodeNoteByRef.get(ref)).find(Boolean);
    addRefNote(sc?.source_ref ?? sc?.provenance?.source_ref, sc?.summary || sc?.description || sc?.rationale || traceNote);
  }
  const boundNoteFor = (relPath) => {
    const full = `${paths.featureRel}/${posix(relPath)}`;
    return bpRefNotes.get(full) || bpRefNotes.get(posix(relPath)) || '';
  };

  const adoptedMaterials = [], inventoryMaterials = [], adoptedPrototypes = [], availablePrototypes = [], meetings = [];
  const seenAdoptedProto = new Set(), seenAdoptedPaths = new Set(), seenAvailProto = new Set();
  const recordProto = (rawRel, { owner = null, version = null, fallbackSha = '', absPath = null, used = false, source = 'blueprint', imageOnly = false, dedupByPath = false }) => {
    const relPath = posix(rawRel), pRel = `${paths.featureRel}/${relPath}`;
    const protoKey = `${owner ?? ''}@${version ?? ''}:${pRel}`;
    const resolvedAbs = absPath ?? path.join(paths.featureRoot, ...relPath.split('/'));
    const sha = fileDigest(resolvedAbs) || String(fallbackSha ?? '').replace(/^sha256:/, '');
    const base = { path: pRel, relPath, sha256: sha, owner, version, caption: boundNoteFor(relPath) };
    if (used) {
      if (seenAdoptedProto.has(protoKey) || (dedupByPath && seenAdoptedPaths.has(pRel))) return;
      seenAdoptedProto.add(protoKey);
      seenAdoptedPaths.add(pRel);
      adoptedPrototypes.push({ ...base, imageOnly, source });
    } else if (!seenAvailProto.has(protoKey)) {
      seenAvailProto.add(protoKey);
      availablePrototypes.push(base);
    }
  };

  for (const s of manifest.sources ?? []) {
    if (!s || s.kind === 'answer') continue;
    for (const v of s.versions ?? []) {
      const vk = `${s.source_id}@${v.version}`;
      const origRel = v.original?.path ? posix(v.original.path) : null;
      const srcPath = origRel ? `${paths.featureRel}/${origRel}` : `${paths.featureRel}/AR/story-src/materials.json`;
      const srcAbs = origRel ? path.join(paths.featureRoot, ...origRel.split('/')) : null;
      const srcSha = (srcAbs && fileDigest(srcAbs)) || v.original?.sha256 || '';
      const readingRel = v.readable?.path ? posix(v.readable.path) : null;
      const readingPath = readingRel ? `${paths.featureRel}/${readingRel}` : null;
      const readingSha = readingRel ? (fileDigest(path.join(paths.featureRoot, ...readingRel.split('/'))) || v.readable?.sha256 || null) : null;
      const evRel = v.evidence?.path ? posix(v.evidence.path) : null;
      const evidencePath = evRel ? `${paths.featureRel}/${evRel}` : null;
      const evidenceSha = evRel ? (fileDigest(path.join(paths.featureRoot, ...evRel.split('/'))) || v.evidence?.sha256 || null) : null;
      const isOwnImage = !readingRel && Boolean(origRel && IMG_EXTS.has(path.posix.extname(origRel).toLowerCase()));
      if (isOwnImage) {
        const usedByBp = blueprintImagePaths.has(origRel) || adoptedUxKeys.has(vk);
        recordProto(origRel, {
          owner: s.source_id, version: v.version, fallbackSha: srcSha, absPath: srcAbs,
          used: usedByBp || storyImagePaths.has(origRel), source: usedByBp ? 'blueprint' : 'story', imageOnly: false,
        });
        continue;
      }

      const isAdopted = adoptedDocKeys.has(vk);
      const draftPath = isAdopted ? draftForVersion(s.source_id, v.version) : null;
      const entry = {
        id: s.source_id, kind: s.kind, class: s.class, version: v.version,
        sourcePath: srcPath, sourceSha: srcSha, sourceSha16: String(srcSha).slice(0, 16), readingPath,
        ...(readingSha ? { readingSha } : {}),
        ...(evidencePath ? { evidencePath } : {}),
        ...(evidenceSha ? { evidenceSha } : {}),
        ...(draftPath ? { draftPath } : {}),
        adopted: isAdopted,
      };
      if (isAdopted) adoptedMaterials.push(entry);
      else inventoryMaterials.push(entry);
      if (s.kind === 'meeting') {
        const conflict = conflictFiles.some(f => f.source_id === s.source_id && f.version === v.version);
        if (isAdopted || conflict || v === s.versions.at(-1)) {
          const gap = (ref, reason) => adoptedGaps.push({ kind: 'meeting', id: s.source_id, version: v.version, path: ref, reason });
          const valid = (ref, digest) => {
            if (ref && digest && fileDigest(resolveAuthorizedPath(paths.root, [paths.featureRoot], ref)) === digest) return true;
            gap(ref, '会议原件缺失或摘要与登记不一致，请核对本版留存');
            return false;
          };
          const originalOk = valid(srcPath, v.original?.sha256);
          const rawOk = valid(readingPath, v.readable?.sha256);
          const proof = v.evidence;
          const draft = fileDigest(path.join(paths.featureRoot, v.dir, 'corrections.json'));
          let usable = false;
          if (proof) {
            const intact = valid(evidencePath, proof.sha256);
            const sameRaw = proof.raw_sha256 === v.readable?.sha256;
            if (!sameRaw) gap(readingPath, '更正不属于本版会议原文');
            const changed = designRead?.source_index?.sources.some(row =>
              row.path.split('#')[0] === evidencePath && normSha(row.sha256) !== proof.sha256);
            if (changed) gap(evidencePath, '登记更正与蓝图引用的版本不同，请核对所选原件');
            usable = originalOk && rawOk && sameRaw && intact && !changed;
          }
          meetings.push({
            id: s.source_id, version: v.version, adopted: isAdopted, conflict,
            originalPath: srcPath, rawPath: readingPath, evidencePath: usable ? evidencePath : null,
            adoptedCorrections: usable ? proof.adopted_corrections : [],
            draftChanged: Boolean(draft && draft !== proof?.corrections_sha256),
          });
        }
      }
      for (const aRow of assetRows) {
        if (aRow.source_id !== s.source_id || aRow.version !== v.version) continue;
        const usedBp = blueprintImagePaths.has(aRow.path);
        recordProto(aRow.path, {
          owner: s.source_id, version: v.version, fallbackSha: aRow.sha256,
          used: usedBp || storyImagePaths.has(aRow.path), source: usedBp ? 'blueprint' : 'story', imageOnly: !isAdopted,
        });
      }
    }
  }
  for (const f of reqFiles) {
    if (f?.role !== 'image' || !f?.path) continue;
    const parentAdopted = Boolean(f.source_id && f.version != null && adoptedDocKeys.has(`${f.source_id}@${f.version}`));
    recordProto(featRelOf(f.path), {
      owner: f.source_id ?? null, version: f.version ?? null, fallbackSha: f.sha256,
      absPath: path.join(paths.root, ...posix(f.path).split('/')),
      used: true, source: 'blueprint', imageOnly: !parentAdopted, dedupByPath: true,
    });
  }
  const excludedImages = (manifest.notes?.source_selection?.image_decisions ?? [])
    .filter(d => d && d.disposition === 'excluded' && typeof d.path === 'string' && d.path.trim());
  for (const dec of excludedImages) {
    const decRel = featRelOf(dec.path);
    if (storyImagePaths.has(decRel) || blueprintImagePaths.has(decRel)) {
      adoptedGaps.push({
        kind: 'excluded_image_referenced',
        feature,
        path: `${paths.featureRel}/${decRel}`,
        reason: `图片 ${decRel} 已被明确排除（${dec.reason || '本轮不采用'}），但仍在正文或设计中被引用，请由作者修正`,
        return_to: 'story',
      });
    }
  }
  return {
    adoptedMaterials,
    inventoryMaterials,
    adoptedPrototypes,
    availablePrototypes: availablePrototypes.filter(a => !seenAdoptedPaths.has(a.path)),
    adoptedFiles: reqFiles,
    conflictFiles,
    meetings,
    manifestDigest: manifest.digest ?? null,
    adopted_gaps: adoptedGaps,
  };
}
