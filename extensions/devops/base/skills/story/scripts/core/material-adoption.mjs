/**
 * 已采用材料、原型贡献和选用送达的只读查询。蓝图事实由调用方从宿主公开查询取得后传入。
 */
import * as fs from 'node:fs';
import * as path from 'node:path';
import { markdownLinks } from '../../../../hooks/shared/markdown-links.mjs';
import {
  plainFeatureRoot, readJsonOrNull, readTextOrNull, relDisplay, resolveAuthorizedPath, sameTicket,
} from '../../../../hooks/shared/paths.mjs';
import {
  batchPieces, droppedImages, IMG_EXTS, fileDigest, posix,
} from './material-inventory.mjs';

function joinPosix(base, ref) {
  const parts = String(base ?? '').split('/').filter(p => p && p !== '.');
  for (const seg of String(ref ?? '').split(/[\\/]/)) { if (seg === '..') parts.pop(); else if (seg && seg !== '.') parts.push(seg); }
  return parts.join('/');
}

const normSha = s => String(s ?? '').replace(/^sha256:/, '');

function normalizeManifest(m) {
  if (!m || typeof m !== 'object' || m.schema !== 1 || !Array.isArray(m.items)) {
    return { schema: m?.schema ?? null, invalidSchema: true, items: null, sources: null, origins: null, materials: null, files: null, drafts: null };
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
  return { schema: 1, digest: m.digest ?? null, items: m.items, sources, origins, materials, files, drafts: m.drafts ?? {}, notes: m.notes ?? {} };
}

function readManifest(ctx) {
  if (!ctx.srcDir) return null;
  const text = readTextOrNull(path.join(ctx.srcDir, 'materials.json'));
  if (text === null) return null;
  try { return normalizeManifest(JSON.parse(text.replace(/^\ufeff/, ''))); } catch { return 'broken'; }
}

/**
 * 蓝图实际引用了本单材料索引里的哪些版本，连同它们带到的图和被合成的原稿。
 * 引到会换版的位置、没登记的文件，或认不出是哪一版时记入 `problems`，不替设计方挑一版。
 */
/** 设计写明绑定的字节；公开查询给的是文件现在的摘要，两者不同就是换过版。 */
const boundBytes = design => new Map((design?.blueprint?.discovery?.inputs?.current_scope_items ?? [])
  .filter(i => i?.source_ref && i.source_sha256).map(i => [posix(i.source_ref).split('#')[0], i.source_sha256]));

function adoptionOf(design, manifest, root, fRel) {
  const problems = [], versionKey = r => `${r.source_id}@${r.version}`, at = p => `${fRel}/${p}`;
  const bound = boundBytes(design);
  const fileOf = r => ({ path: at(r.path), sha256: bound.get(at(r.path)) ?? `sha256:${r.sha256}`, role: r.role, source_id: r.source_id, version: r.version, kind: r.kind, dir: r.dir });
  const rows = new Map();
  for (const r of manifest.files) {
    const group = rows.get(at(r.path)) ?? [];
    if (!group.some(x => versionKey(x) === versionKey(r))) group.push(r);
    rows.set(at(r.path), group);
  }
  const versionOf = r => manifest.sources.find(s => s.source_id === r.source_id)?.versions.find(v => v.version === r.version);
  const reading = r => at((versionOf(r)?.readable ?? versionOf(r)?.original)?.path ?? r.path);
  const isImage = group => group.every(r => r.role === 'image');
  const ownImage = group => group.length === 1 && versionOf(group[0])?.original?.path === group[0].path;
  const leaf = group => ({ ...fileOf(group[0]), dir: null, ...(group.length > 1 ? { source_id: null, version: null } : {}) });
  const designDir = `${path.posix.dirname(posix(design.canonical_path))}/`;

  const pick = (r, label, leaves) => {
    const file = path.posix.normalize(posix(r.path).split('#')[0]), group = rows.get(file);
    if (r.issue && !/^[a-z][a-z0-9+.-]*:/i.test(r.path)) problems.push(`${r.where} 引用的${label} ${r.path} 解析不了：${r.issue}——设计负责方补上这份文件或改正引用`);
    if (!file.startsWith(`${fRel}/`) || (r.design && file.startsWith(designDir) && !group)) return null;
    if (!group) {
      problems.push(`${r.where} 引用的${label} ${file} 不是本单材料索引登记的文件（不在或没导入）——设计负责方按材料索引同步`);
      return null;
    }
    const alias = group.find(x => x.reference);
    if (alias) {
      problems.push(`${r.where} 引用的${label} ${file} 是会换版的当前位置，不是依据：它此刻对应 ${at(alias.reference.path)}（${versionKey(alias)}）——设计负责方把引用改成这份稳定文件`);
      return null;
    }
    const named = String(r.provenance?.source_revision ?? '').trim(), given = r.provenance?.material_version;
    const match = /^(.+)@v?(\d+)$/i.exec(named);
    const wanted = given !== undefined && given !== null && String(given).trim()
      ? { source_id: group.length === 1 ? group[0].source_id : null, version: String(given).trim().replace(/^v/i, '') }
      : match && manifest.files.some(x => x.source_id === match[1]) ? { source_id: match[1], version: match[2] } : null;
    if (wanted) {
      const hit = group.find(x => (!wanted.source_id || x.source_id === wanted.source_id) && String(x.version) === wanted.version);
      if (!hit) {
        problems.push(`${r.where} 引用的${label} ${file} 声明的材料版本 v${wanted.version} 与导入记录 ${group.map(x => `${x.source_id}@v${x.version}`).join('、')} 不一致——设计负责方改引实际已导入版本或先重新导入`);
        return null;
      }
      if (!isImage(group) || ownImage(group)) return versionKey(hit);
      if (!leaves.has(file)) leaves.set(file, leaf([hit]));
      return null;
    }
    if (isImage(group) && !ownImage(group)) { if (!leaves.has(file)) leaves.set(file, leaf(group)); return null; }
    if (group.length === 1) return versionKey(group[0]);
    problems.push(`${r.where} 引用的${label} ${file} 是 ${group.map(versionKey).join('、')} 共用的留存，认不出是哪一版——设计负责方改引那一版的阅读稿：${[...new Set(group.map(reading))].join('、')}`);
    return null;
  };

  const expand = (seed, leaves, report) => {
    const keys = new Set(seed), queue = [...keys], files = [];
    const follow = (key) => { if (!keys.has(key)) { keys.add(key); queue.push(key); } };
    for (const key of queue) {
      for (const r of manifest.files.filter(x => !x.reference && versionKey(x) === key)) {
        files.push(fileOf(r));
        (r.components ?? []).forEach(c => follow(String(c)));
        if (!['text', 'raw'].includes(r.role) || !/\.md$/i.test(r.path)) continue;
        for (const line of (readTextOrNull(path.join(root, ...at(r.path).split('/'))) ?? '').split(/\r?\n/)) {
          for (const { target } of markdownLinks(line).links) {
            if (!target || /^[a-z][a-z0-9+.-]*:/i.test(target) || /^[#/]/.test(target)) continue;
            let to; try { to = path.posix.normalize(path.posix.join(path.posix.dirname(at(r.path)), decodeURIComponent(target.split(/[?#]/)[0]))); } catch { continue; }
            const group = rows.get(to);
            if (!group) continue;
            if (group.some(x => x.reference)) { if (report) problems.push(`${at(r.path)} 链到会换版的当前位置 ${to}：稳定阅读稿要链当时那一份，重跑导入改写`); }
            else if (isImage(group)) { if (!files.some(x => x.path === to) && !leaves.has(to)) leaves.set(to, leaf(group)); }
            else group.forEach(x => follow(versionKey(x)));
          }
        }
      }
    }
    for (const [file, f] of leaves) if (!files.some(x => x.path === file)) files.push(f);
    return files;
  };
  const adopted = new Set(), conflicted = new Set(), leaves = new Map(), conflictLeaves = new Map();
  for (const r of [...design.sources, ...design.support]) { const key = pick(r, '', leaves); if (key) adopted.add(key); }
  for (const r of design.conflicts) { const key = pick(r, '冲突依据', conflictLeaves); if (key) conflicted.add(key); }
  return { files: expand(adopted, leaves, true), conflictFiles: expand([...conflicted].filter(k => !adopted.has(k)), conflictLeaves, false), problems: [...new Set(problems)] };
}

/**
 * 现选用的每件、每张图和用途，是不是真在设计者手里的那一批。还没有取材批次时 `delivered` 为 null。
 * 续办没报错、摘要相同都不算送到：按来源、位置和字节逐件核批次里的实物。已经不用的件还留在那一批里，也算没送对。
 */
export function deliveredSelection(projectRoot, selection, external, featureRel) {
  if (!selection || !external?.materialization) return { delivered: null, undelivered: [] };
  const undelivered = [], miss = (key, reason) => undelivered.push({ key, reason }), result = () => ({ delivered: !undelivered.length, undelivered });
  const doc = readJsonOrNull(path.join(projectRoot, external.materialization));
  if (!sameTicket(projectRoot, external.locator, selection.locator)) miss(null, `现有的取材批次是为 ${external.locator} 取的`);
  else if (!Array.isArray(doc?.items)) miss(null, `取材批次读不到：${external.materialization}`);
  if (undelivered.length) return result();
  const intact = (file, sha) => Boolean(file) && fileDigest(path.join(projectRoot, file.split('#')[0])) === normSha(sha);
  // 只换成文来源时宿主沿用原工程批次，成文件在并列的另一批里，位置都从各自的批次目录算起
  const batches = path.posix.dirname(path.posix.dirname(posix(external.materialization)));
  const placeOf = file => path.posix.relative(batches, posix(file)).split('/').slice(1).join('/');
  const handed = new Set((external.material_sources ?? []).map(posix)), papers = external.publication_sources ?? [];
  const pictures = [...doc.items.flatMap(i => (i.origin?.images ?? []).map(x => ({ ...x, of: i.origin.name }))), ...(doc.standalone_images ?? [])];
  /** 现选用认领过的批次文件，剩下的就是多出来的。 */
  const claimed = new Set();
  const holds = (rows, sha) => { for (const r of rows) claimed.add(r.path); return rows.length > 0 && rows.every(r => normSha(r.sha256) === sha && intact(r.path, sha)); };
  const shown = (rows, sha) => holds(rows, sha) && rows.every(r => handed.has(r.path));
  const pieces = batchPieces(selection, featureRel), engineering = new Map();
  for (const { key, usage, picture, name, place, side, sha256, item_id: id, images } of pieces) {
    if (usage === 'publication_only') {
      if ([{ place, sha256 }, ...images].some(want => !holds(papers.filter(p => placeOf(p.path) === want.place), want.sha256))) miss(key, '成文来源里没有它，或缺图、不是选定的那一版');
      continue;
    }
    if (picture || usage === 'images_only') {
      const wanted = picture ? [{ sha256, rows: pictures.filter(p => (usage === 'images_only' ? placeOf(p.path) === place : p.source === name)) }]
        : images.map(i => ({ ...i, rows: pictures.filter(p => placeOf(p.path) === i.place) }));
      if (wanted.filter(w => !shown(w.rows, w.sha256)).length) miss(key, '选中的图没有送全，或不是选定的那一版');
      continue;
    }
    engineering.set(name, key);
    const parts = doc.items.filter(i => i.origin?.name === name), originals = papers.filter(p => placeOf(p.path) === `originals/${name}`);
    if (!parts.length) { miss(key, '没有送到'); continue; }
    if (parts.some(i => normSha(i.origin.sha256) !== sha256)) miss(key, '送的是旧版原件');
    else if (id && parts.some(i => (i.origin.part ? i.item_id.replace(/-p\d+$/, '') : i.item_id) !== id)) miss(key, '送的是另一张单的原件');
    else if (parts.some(i => i.origin.path && !intact(i.origin.path, sha256)) || (originals.length && !holds(originals, sha256))) miss(key, '批次里的原件被改过或不在了');
    else if (new Set(parts.map(i => i.origin.part ?? 1)).size !== (parts[0].origin.total_parts ?? 1) || parts.some(i => !intact(i.source_ref, i.source_sha256))) miss(key, '批次里的阅读稿缺分片、被改过或不在了');
    for (const i of images) if (!shown(pictures.filter(p => p.of === name && p.source === i.name), i.sha256)) miss(key, `随附图 ${i.path} 没送到，或送的是旧图`);
  }
  const keyOf = name => (name.startsWith('direct/') ? `direct:${name.slice(7)}` : name.startsWith('local-supplements/') ? `local:${name.slice(18)}` : pieces.find(p => p.name === name)?.key ?? `system:${name}`);
  for (const name of new Set(doc.items.map(i => i.origin?.name ?? ''))) if (!engineering.has(name)) miss(keyOf(name), '已不作工程依据，正文仍在设计者那一批里');
  for (const p of pictures.filter(x => !claimed.has(x.path) && (!x.of || engineering.has(x.of)))) {
    // Word 里的图跟着那份 Word 走
    const word = [...engineering.keys()].find(name => p.source?.startsWith(`${name}#`));
    if (!word) miss(null, `图 ${p.source ?? p.path} 已不选用，仍在设计者那一批里`);
    else if (!shown([p], normSha(p.sha256))) miss(engineering.get(word), `批次里的随附图 ${p.source} 被改过或不在了`);
  }
  for (const file of handed) if (!pictures.some(p => p.path === file)) miss(null, `${file} 不在这一批的清单里，却交给了设计者`);
  for (const p of papers) if (!claimed.has(p.path)) miss(null, `${p.path} 已不选用，仍在成文来源里`);
  return result();
}

/**
 * 基于宿主给出的正式设计与材料清单，确定性划分本需求已采用材料、未采用库存与原型/用图资产。`designRead` 是 `blueprint` 查询的原样回件。
 * - `featureRoot` 是材料所在的单据目录，未传时按普通单配置解析；`storyDir` 是正文所在目录，正文可以不和材料放在一起。
 */
export function resolveAdoptedMaterials(projectRoot, feature, { designRead = null, storyText = null, featureRoot: explicitRoot = null, storyDir = null } = {}) {
  const root = path.resolve(projectRoot || '.');
  const fRoot = explicitRoot ? resolveAuthorizedPath(root, [root], explicitRoot) : plainFeatureRoot(root, feature);
  const fRel = relDisplay(root, fRoot);
  const paths = { root, featureRoot: fRoot, featureRel: fRel };
  const manifest = readManifest({ srcDir: path.join(paths.featureRoot, 'AR', 'story-src') });
  const design = designRead?.status === 'ok' ? designRead.data : null;
  const adoption = design && manifest && manifest !== 'broken' && !manifest.invalidSchema ? adoptionOf(design, manifest, root, fRel) : { files: [], conflictFiles: [], problems: [] };
  const { files: reqFiles, conflictFiles } = adoption;
  const adoptedGaps = [];
  if (designRead && !['ok', 'missing'].includes(designRead.status)) {
    adoptedGaps.push({ kind: 'design_source_error', feature, reason: `正式设计没有读到（${designRead.reason ?? designRead.status}），无法核对采用版本`, return_to: 'design' });
  }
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
  if (!manifest) return emptyResult();
  for (const reason of adoption.problems) adoptedGaps.push({ kind: 'source_index_problem', feature, reason, return_to: /材料索引/.test(reason) ? 'story' : 'design' });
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
      const joined = joinPosix(storyDir ?? `${fRel}/AR`, clean), rel = joined.startsWith(relPrefix) ? joined.slice(relPrefix.length) : null;
      if (regImgFiles.has(rel)) storyImagePaths.add(rel);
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
  const bp = design?.blueprint ?? null;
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
            const bound = boundBytes(design).get(evidencePath), changed = bound && normSha(bound) !== proof.sha256;
            if (changed) gap(evidencePath, '登记更正与蓝图引用的版本不同，请核对所选原件');
            usable = originalOk && rawOk && sameRaw && intact && !changed;
          }
          meetings.push({
            id: s.source_id, version: v.version, adopted: isAdopted, conflict,
            originalPath: srcPath, rawPath: readingPath, evidencePath: usable ? evidencePath : null,
            adoptedCorrections: usable ? proof.adopted_corrections : [],
            draftChanged: Boolean(draft && draft !== proof?.corrections_sha256),
            correctionsPath: relDisplay(paths.root, path.join(paths.featureRoot, v.dir, 'corrections.json')),
            corrections_args: ['import', '--feature', feature, '--meeting-corrections', '--meeting', v.dir, '--json'],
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
  // 排除按原件说，引用指向导入后的那份，两种写法都要认得
  const usedImages = [...new Set([...storyImagePaths, ...blueprintImagePaths])];
  for (const dec of manifest.notes?.source_selection?.image_decisions ?? []) {
    const [named] = droppedImages([dec]);
    if (!named) continue;
    for (const decRel of usedImages.filter(p => [p, ...droppedImages([{ disposition: 'excluded', path: String(regImgFiles.get(p)?.source_id ?? '') }])].includes(featRelOf(named)))) {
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
