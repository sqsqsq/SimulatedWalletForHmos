/** Unified materials owner: acquire(source, destination), imports, materials.json (schema 1), image notes, retire & Maison materialization. */
import { imageLinks, markdownLinks, markdownTarget } from './story-check.mjs';
import * as fs from 'node:fs';
import * as path from 'node:path';
import { spawnSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import { loadNative } from '../../../../hooks/shared/framework-access.mjs';
import {
  atomicWriteJson, canonicalJson, computeRemoteBaselineSha256, extensionRoot, featureRoot as resolveFeatureRoot,
  isReadableUtf8Text, isSystemRequirement, normalizeRemoteAttachments, readTextOrNull, relDisplay,
  resolveAuthorizedPath, resolveProjectPaths, sha256Hex,
} from '../../../../hooks/shared/paths.mjs';
const DOCX_SVG = path.join(path.dirname(fileURLToPath(import.meta.url)), 'docx-svg.py');
const CLASSES = ['RR', 'SR', 'AR', 'UX', 'IMAGES', 'MEETING'];
const SYS_ROLES = new Set(['RR', 'SR', 'AR']);
const IMG_EXTS = new Set(['.png', '.jpg', '.jpeg', '.webp', '.bmp', '.gif', '.svg']);
const DIRECT = { 'RR/prd.md': 'RR', 'SR/design.md': 'SR', 'AR/design.md': 'AR' };
const DRAFT_CLS = { 'RR/prd.md': 'RR', 'SR/design.md': 'SR', 'AR/design.md': 'AR', 'AR/story-src/upstream.md': 'AR', 'assets/ux/README.md': 'UX' };
const GEN_MARK = '<!-- 本文件由 story-cli import 按收件箱与已取得的系统材料生成；直接改了它，导入时登记为直接原文、不再覆盖 -->';

export class MaterialError extends Error {
  constructor(message, details = null) {
    super(message);
    if (details) this.details = details;
  }
}

const posix = p => String(p ?? '').split(path.sep).join('/');
const cmpStr = (a, b) => (a < b ? -1 : a > b ? 1 : 0);
const nowIso = () => new Date().toISOString().replace(/\.\d{3}Z$/, 'Z');
const safeLabel = t => (String(t).replace(/[\\/:*?"<>|\s]+/g, '-').replace(/^[.-]+|[.-]+$/g, '').slice(0, 60).replace(/^[.-]+|[.-]+$/g, '') || '材料');
const storedName = (n, b) => { const e = path.posix.extname(n).toLowerCase(); return `${path.posix.basename(n, e)}.${sha256Hex(b).slice(0, 16)}${e}`; };
const keptPath = (k, b) => { const d = path.posix.dirname(k); return ['.backups/local/inbox', ...(d === '.' ? [] : [d]), storedName(path.posix.basename(k), b)].join('/'); };
const derivedName = k => `${path.posix.basename(k, path.posix.extname(k))}.${sha256Hex(k).slice(0, 16)}`;
const readPath = (c, l, v, ext = '.md') => `.backups/local/${c}/${l}-v${v}${ext}`;
const isLocalRef = t => Boolean(t) && !/^[a-z][a-z0-9+.-]*:/i.test(t) && !t.startsWith('#') && !t.startsWith('/');
const fileDigest = p => (fs.existsSync(p) && fs.statSync(p).isFile() ? sha256Hex(fs.readFileSync(p)) : null);
const isTextUtf8 = b => isReadableUtf8Text(b);

const readText = p => readTextOrNull(p);
function computeMaterialBasisFromDoc(mat) {
  if (!mat) return null;
  if (mat.schema === 1 && Array.isArray(mat.items)) {
    const adopted = mat.items.filter(i => i.kind !== 'answer').map(i => [i.id, i.version, i.sha256]);
    return sha256Hex(canonicalJson({ digest: mat.digest ?? '', adopted }));
  }
  return null;
}

function writeOnce(featureDir, rel, buf) {
  const full = path.join(featureDir, ...rel.split('/'));
  if (fs.existsSync(full)) {
    if (fs.readFileSync(full).equals(buf)) return false;
    throw new MaterialError(`${rel} 已存在且内容不同：留存文件不覆盖`);
  }
  fs.mkdirSync(path.dirname(full), { recursive: true });
  const tmp = path.join(path.dirname(full), `.${path.basename(full)}.${process.pid}.tmp`);
  fs.writeFileSync(tmp, buf);
  fs.renameSync(tmp, full);
  return true;
}

function runDocxSvg(args) {
  const py = process.env.PYTHON || (process.platform === 'win32' ? 'python' : 'python3');
  const run = spawnSync(py, [DOCX_SVG, ...args], { encoding: 'utf-8', maxBuffer: 32 * 1024 * 1024 });
  if (run.error) throw run.error;
  if (!run.stdout) throw new MaterialError('文档转换失败：' + run.stderr.trim());
  const out = JSON.parse(run.stdout);
  if (!out.ok || run.status !== 0) throw new MaterialError(out.error || '文档转换失败');
  return out;
}

function encodeLinkTarget(filePath, suffix = '') {
  const encoded = `${String(filePath ?? '').replace(/[%#?<>]/g, c => `%${c.charCodeAt(0).toString(16).toUpperCase()}`)}${suffix}`;
  return /[\s()]/.test(encoded) ? `<${encoded}>` : encoded;
}

function relinkMd(text, mover) {
  return text.split(/(?<=\n)/).map((line) => {
    const { links } = markdownLinks(line);
    if (!links.length) return line;
    let out = line;
    for (let i = links.length - 1; i >= 0; i -= 1) {
      const { start, end, text: linkText, target, image } = links[i];
      if (!isLocalRef(target)) continue;
      const cut = target.search(/[?#]/);
      let decoded;
      try { decoded = decodeURIComponent(cut >= 0 ? target.slice(0, cut) : target); } catch { continue; }
      const next = mover(decoded);
      if (next !== null) out = out.slice(0, start) + `${image ? '!' : ''}[${linkText}](${encodeLinkTarget(next, cut >= 0 ? target.slice(cut) : '')})` + out.slice(end);
    }
    return out;
  }).join('');
}
const reroot = (txt, fromD, toD) => relinkMd(txt, p => path.posix.relative(toD, path.posix.normalize(path.posix.join(fromD, p))));
const demote = (md, shift) => md.split(/\r?\n/).map(l => { const m = /^(#{1,6})(\s)/.exec(l); return m ? `${'#'.repeat(Math.min(m[1].length + shift, 6))}${l.slice(m[1].length)}` : l; }).join('\n');

function scanInbox(inbox, { destination, filesOnly = false, excludeReviewDir = true, collectErrors = false } = {}) {
  if (!fs.existsSync(inbox)) return { sources: [], receipts: {}, classify: {}, errors: [] };
  const receipts = {};
  const errors = [];
  const walk = (dir) => fs.readdirSync(dir, { withFileTypes: true }).sort((a, b) => cmpStr(a.name, b.name)).flatMap((e) => {
    const full = path.join(dir, e.name);
    const relKey = posix(path.relative(inbox, full));
    if (e.isSymbolicLink()) {
      if (collectErrors) {
        errors.push({ path: relKey, reason: `收件箱不允许符号链接：${relKey}` });
        return [];
      }
      throw new MaterialError(`收件箱不允许符号链接：${relKey}`);
    }
    if (e.isDirectory()) {
      if ((excludeReviewDir && dir === inbox && e.name === 'review') || e.name.startsWith('.') || full === destination) return [];
      return walk(full);
    }
    if (!e.isFile()) return [];
    if (!filesOnly && e.name === '.receipt.json') {
      const relDir = posix(path.relative(inbox, dir)) || '.';
      let d;
      try {
        d = JSON.parse(fs.readFileSync(full, 'utf-8').replace(/^\uFEFF/, ''));
      } catch (err) {
        if (collectErrors) {
          errors.push({ path: `${relDir === '.' ? '' : `${relDir}/`}.receipt.json`, reason: `inbox/${relDir}/.receipt.json 非法 JSON（${err.message}）` });
          return [];
        }
        throw new MaterialError(`inbox/${relDir}/.receipt.json 非法 JSON（${err.message}）`);
      }
      for (const it of d?.items ?? []) {
        if (it?.status === 'fetched' && it?.name) {
          receipts[relDir === '.' ? String(it.name) : `${relDir}/${it.name}`] = {
            ...it,
            batch: relDir,
            reqNo: d.reqNo ?? null,
            parentNo: d.parentNo ?? null,
            rrNo: d.rrNo ?? null,
            fetchedAt: d.fetchedAt ?? null,
          };
        }
      }
      return [];
    }
    return (!e.name.startsWith('.') && !e.name.startsWith('~$') && e.name.toLowerCase() !== 'readme.md') ? [full] : [];
  });
  const sources = walk(inbox), cFile = path.join(inbox, '.classify.json');
  let classify = {};
  if (!filesOnly && fs.existsSync(cFile)) {
    try {
      const parsed = JSON.parse(fs.readFileSync(cFile, 'utf-8').replace(/^\uFEFF/, ''));
      if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
        throw new Error('inbox/.classify.json 必须是 JSON 对象');
      }
      classify = parsed;
    } catch (err) {
      if (collectErrors) {
        errors.push({ path: '.classify.json', reason: `inbox/.classify.json 无效（${err.message}）` });
      } else {
        throw new MaterialError(`inbox/.classify.json 无效（${err.message}）`);
      }
    }
  }
  return { sources, receipts, classify, errors };
}

/**
 * 严格只读盘点本单收件箱与已登记原件差异（供 status 与更新盘点共用，零写盘、不建目录）。
 */
export function inspectInboxInventory(projectRoot, feature, { featureDir: explicitDir = null } = {}) {
  const featureDir = explicitDir ? path.resolve(explicitDir) : resolveFeatureRoot(projectRoot, feature);
  const inbox = path.join(featureDir, 'inbox');
  const exists = fs.existsSync(inbox) && fs.statSync(inbox).isDirectory();
  const gaps = [];
  let manifest = null;
  let manifestBroken = false;
  const matFile = path.join(featureDir, 'AR', 'story-src', 'materials.json');
  if (fs.existsSync(matFile)) {
    try {
      manifest = readMaterialManifest(featureDir);
    } catch (err) {
      manifestBroken = true;
      gaps.push({ path: 'AR/story-src/materials.json', reason: String(err?.message ?? err) });
    }
  }
  const scan = exists ? scanInbox(inbox, { excludeReviewDir: true, collectErrors: true }) : { sources: [], receipts: {}, classify: {}, errors: [] };
  for (const err of scan.errors) gaps.push(err);

  const registeredByKey = new Map();
  const registeredBySys = new Map();
  for (const it of manifest?.items ?? []) {
    const sha = it.source?.sha256 ?? null;
    if (it.source?.inbox_path) registeredByKey.set(it.source.inbox_path, { id: it.id, version: it.version, sha256: sha, class: it.class });
    if (it.kind === 'system' && it.id) registeredBySys.set(it.id, { id: it.id, version: it.version, sha256: sha, class: it.class });
  }
  const excludedMap = new Map();
  for (const ex of [...(manifest?.notes?.source_selection?.excluded ?? []), ...(manifest?.notes?.excluded_inbox ?? [])]) {
    if (ex && typeof ex.path === 'string' && ex.path.trim()) {
      excludedMap.set(posix(ex.path.trim()).replace(/^inbox\//, ''), { sha256: ex.sha256 ?? null, reason: ex.reason ?? '已明确排除' });
    }
  }

  const seenKeys = new Set();
  const items = [];
  for (const err of scan.errors) {
    if (!err.path || err.path.endsWith('.json')) continue;
    seenKeys.add(err.path);
    items.push({ path: err.path, sha256: null, previous_sha256: registeredByKey.get(err.path)?.sha256 ?? null, state: 'unknown', reason: err.reason });
  }
  for (const full of scan.sources) {
    const key = posix(path.relative(inbox, full));
    seenKeys.add(key);
    const ext = path.extname(full).toLowerCase();
    const r = scan.receipts[key];
    const reg = (r ? registeredBySys.get(`system:${r.role}:${r.ticket}`) : null) ?? registeredByKey.get(key) ?? null;
    const prevSha = reg?.sha256 ?? null;
    const cls = r?.role ?? (CLASSES.includes(scan.classify[key]) ? scan.classify[key] : (reg?.class ?? null));
    let rawBuf;
    try {
      rawBuf = fs.readFileSync(full);
    } catch (err) {
      const reason = `无法读取原件：${err.message}`;
      gaps.push({ path: key, reason });
      items.push({ path: key, sha256: null, previous_sha256: prevSha, state: 'unknown', ...(cls ? { class: cls } : {}), reason });
      continue;
    }
    const sha = sha256Hex(rawBuf);
    if (ext !== '.docx' && !IMG_EXTS.has(ext) && !isTextUtf8(rawBuf)) {
      const reason = '不是可读 UTF-8 文本、.docx 或图片';
      gaps.push({ path: key, reason });
      items.push({ path: key, sha256: sha, previous_sha256: prevSha, state: 'unknown', ...(cls ? { class: cls } : {}), reason });
      continue;
    }
    if (manifestBroken) {
      items.push({ path: key, sha256: sha, previous_sha256: null, state: 'unknown', ...(cls ? { class: cls } : {}), reason: 'materials.json 不可读，无法比较历史版本' });
      continue;
    }
    const ex = excludedMap.get(key);
    if (ex && (!ex.sha256 || ex.sha256 === sha)) {
      items.push({ path: key, sha256: sha, previous_sha256: prevSha, state: 'excluded', ...(cls ? { class: cls } : {}), reason: ex.reason });
      continue;
    }
    const state = prevSha && prevSha === sha ? 'imported' : 'pending';
    items.push({ path: key, sha256: sha, previous_sha256: prevSha, state, ...(cls ? { class: cls } : {}) });
  }
  items.sort((a, b) => cmpStr(a.path, b.path));

  const missing = [];
  if (!manifestBroken) {
    for (const [key, reg] of [...registeredByKey.entries()].sort((a, b) => cmpStr(a[0], b[0]))) {
      if (!seenKeys.has(key)) {
        missing.push({ path: key, source_id: reg.id, previous_sha256: reg.sha256, reason: '已登记原件当前不在 inbox 目录（未推断删除已获批准）' });
      }
    }
  }
  return { inbox: 'inbox', exists, items, missing, gaps };
}

function readMaterialManifest(featureDir) {
  const file = path.join(featureDir, 'AR', 'story-src', 'materials.json');
  if (!fs.existsSync(file)) return null;
  let d; try { d = JSON.parse(fs.readFileSync(file, 'utf-8').replace(/^\uFEFF/, '')); } catch (err) { throw new MaterialError(`materials.json 非法 JSON（${err.message}）`); }
  if (d?.schema === 1 && Array.isArray(d.items)) return d;
  throw new MaterialError(`AR/story-src/materials.json schema=${d?.schema ?? '缺失'}，本版仅支持 schema 1（旧版需求请在旧版收口或重新 init）`);
}

function uniqueLabel(items, id, base, planned) {
  const existing = items.find(it => it.id === id);
  if (existing?.label) return existing.label;
  if (planned.has(id)) return planned.get(id);
  const label = safeLabel(base), taken = new Set(items.filter(it => it.id !== id && it.label).map(it => it.label.toLowerCase()));
  for (const v of planned.values()) taken.add(v.toLowerCase());
  for (const t of Object.keys(DRAFT_CLS)) taken.add(`${safeLabel(path.posix.basename(t, '.md'))}-聚合`.toLowerCase());
  const chosen = taken.has(label.toLowerCase()) ? `${label}-${sha256Hex(id).slice(0, 6)}` : label;
  planned.set(id, chosen);
  return chosen;
}

function inspectMeetingDir(featureDir, folderRel, sha) {
  const folder = path.join(featureDir, ...folderRel.split('/'));
  const metaPath = path.join(folder, 'source.json');
  if (!fs.existsSync(metaPath)) return { exists: false, folder, metaPath, needConvert: true, missingAssets: [] };
  const meta = JSON.parse(fs.readFileSync(metaPath, 'utf-8'));
  if (meta.sha256 !== sha) throw new MaterialError(`会议版本目录 ${folderRel} 已被不同字节占用`);
  const origDiskSha = fileDigest(path.join(folder, 'original.docx'));
  if (origDiskSha && origDiskSha !== sha) throw new MaterialError(`会议原件 ${folderRel}/original.docx 已被改写，保留原件与纠偏依据，不能原样复用`);
  const rawDiskSha = fileDigest(path.join(folder, 'raw.md'));
  if (rawDiskSha && rawDiskSha !== meta.text_sha256) throw new MaterialError(`会议原文 ${folderRel}/raw.md 已被改写，保留原件与纠偏依据，不能原样复用`);
  const missingAssets = [];
  for (const a of meta.assets ?? []) {
    const aSha = fileDigest(path.join(featureDir, ...a.path.split('/')));
    if (aSha && aSha !== a.sha256) throw new MaterialError(`会议媒体 ${a.path} 已被改写，保留原件与纠偏依据，不能原样复用`);
    if (!aSha) missingAssets.push(a);
  }
  return { exists: true, folder, metaPath, meta, origDiskSha, rawDiskSha, missingAssets, needConvert: !origDiskSha || !rawDiskSha || missingAssets.length > 0 };
}

function verifyMeetingRebuild(folderRel, info, conv) {
  const text = conv.text.endsWith('\n') ? conv.text : `${conv.text}\n`;
  if (!info.rawDiskSha && sha256Hex(text) !== info.meta.text_sha256) {
    throw new MaterialError(`会议原文 ${folderRel}/raw.md 重建后字节与登记摘要不符，保留原件与纠偏依据，不将旧摘要附到新文本`);
  }
  const mediaMap = new Map(Object.entries(conv.media_base64 ?? {}).map(([n, b]) => [`${folderRel}/media/${n}`, Buffer.from(b, 'base64')]));
  for (const a of info.missingAssets) {
    const mBuf = mediaMap.get(a.path);
    if (!mBuf || sha256Hex(mBuf) !== a.sha256) throw new MaterialError(`会议媒体 ${a.path} 无法还原为登记字节，保留原件与纠偏依据`);
  }
  return { text, mediaMap };
}

function saveMeetingVersion(featureDir, srcPath, key, { preConverted = null } = {}) {
  const blob = fs.readFileSync(srcPath), sha = sha256Hex(blob);
  const folderRel = `AR/story-src/meetings/${derivedName(key)}/${sha.slice(0, 8)}`;
  const info = inspectMeetingDir(featureDir, folderRel, sha);
  if (info.exists) {
    if (!info.needConvert) {
      return { folderRel, sha, rawRel: `${folderRel}/raw.md`, rawSha: info.meta.text_sha256, origRel: `${folderRel}/original.docx`, assets: info.meta.assets ?? [], reused: true };
    }
    const res = preConverted ?? runDocxSvg(['--convert', info.origDiskSha ? path.join(info.folder, 'original.docx') : srcPath, '--asset-ref', 'media']);
    const { text, mediaMap } = verifyMeetingRebuild(folderRel, info, res);
    if (!info.origDiskSha) writeOnce(featureDir, `${folderRel}/original.docx`, blob);
    if (!info.rawDiskSha) writeOnce(featureDir, `${folderRel}/raw.md`, Buffer.from(text, 'utf-8'));
    for (const a of info.missingAssets) writeOnce(featureDir, a.path, mediaMap.get(a.path));
    return { folderRel, sha, rawRel: `${folderRel}/raw.md`, rawSha: info.meta.text_sha256, origRel: `${folderRel}/original.docx`, assets: info.meta.assets ?? [], reused: true, repaired: true };
  }
  const res = preConverted ?? runDocxSvg(['--convert', srcPath, '--asset-ref', 'media']), text = res.text.endsWith('\n') ? res.text : `${res.text}\n`;
  fs.mkdirSync(info.folder, { recursive: true });
  fs.writeFileSync(path.join(info.folder, 'original.docx'), blob);
  const assets = Object.entries(res.media_base64 ?? {}).sort((a, b) => cmpStr(a[0], b[0])).map(([name, b64]) => {
    const data = Buffer.from(b64, 'base64'), mdir = path.join(info.folder, 'media');
    fs.mkdirSync(mdir, { recursive: true });
    fs.writeFileSync(path.join(mdir, name), data);
    return { path: `${folderRel}/media/${name}`, sha256: sha256Hex(data), role: 'image' };
  });
  const rawSha = sha256Hex(text);
  fs.writeFileSync(path.join(info.folder, 'raw.md'), text, 'utf-8');
  fs.writeFileSync(info.metaPath, `${JSON.stringify({ file: path.basename(srcPath), inbox_path: key, sha256: sha, text_sha256: rawSha, assets, acquired_at: nowIso() }, null, 2)}\n`, 'utf-8');
  return { folderRel, sha, rawRel: `${folderRel}/raw.md`, rawSha, origRel: `${folderRel}/original.docx`, assets, reused: false };
}

function writeCombinedDrafts(featureDir, manifest) {
  const groups = new Map(), inbox = path.join(featureDir, 'inbox');
  for (const it of manifest.items) {
    if (!['system', 'local'].includes(it.kind) || !it.reading?.path) continue;
    const tgt = it.class === 'AR' ? (it.kind === 'system' ? 'AR/design.md' : 'AR/story-src/upstream.md') : ({ RR: 'RR/prd.md', SR: 'SR/design.md', UX: 'assets/ux/README.md' }[it.class] ?? null);
    if (!tgt || (it.kind === 'local' && !fs.existsSync(path.join(inbox, ...(it.source?.inbox_path ?? '').split('/'))))) continue;
    const rFull = path.join(featureDir, ...it.reading.path.split('/'));
    if (!fs.existsSync(rFull)) continue;
    const o = it.source ?? {}, title = it.kind === 'system' ? [o.role, o.ticket, o.title].filter(Boolean).join(' ') : o.inbox_path;
    const body = reroot(fs.readFileSync(rFull, 'utf-8'), path.posix.dirname(it.reading.path), path.posix.dirname(tgt));
    if (!groups.has(tgt)) groups.set(tgt, []);
    groups.get(tgt).push({ sort: `${it.kind === 'system' ? 0 : 1}:${title}`, title, body, comp: `${it.id}@${it.version}` });
  }
  const written = [], held = [], heldDetails = [];
  for (const [tgt, list] of [...groups.entries()].sort((a, b) => cmpStr(a[0], b[0]))) {
    list.sort((a, b) => cmpStr(a.sort, b.sort));
    const text = `${[GEN_MARK, '', ...list.flatMap(x => [`## ${x.title}`, '', demote(x.body.trim(), 2), ''])].join('\n').trimEnd()}\n`;
    const buf = Buffer.from(text, 'utf-8'), sha = sha256Hex(buf), comps = list.map(x => x.comp);
    const prevList = manifest.drafts[tgt]?.versions ?? [], last = prevList.at(-1) ?? null, tPath = path.join(featureDir, ...tgt.split('/')), have = fileDigest(tPath);
    if (have && have !== sha && have !== last?.current_sha256) {
      held.push(tgt);
      heldDetails.push({
        path: tgt,
        human_sha256: have,
        previous_generated_sha256: last?.current_sha256 ?? null,
        incoming_sha256: sha,
        incoming_components: comps,
      });
      continue;
    }
    if (have !== sha) { fs.mkdirSync(path.dirname(tPath), { recursive: true }); fs.writeFileSync(tPath, buf); written.push(tgt); }
    if (last && last.current_sha256 === sha && canonicalJson(last.components) === canonicalJson(comps)) {
      if (last.readable?.path && fileDigest(path.join(featureDir, ...last.readable.path.split('/'))) !== last.readable.sha256) {
        const proj = Buffer.from(reroot(text, path.posix.dirname(tgt), path.posix.dirname(last.readable.path)), 'utf-8');
        writeOnce(featureDir, last.readable.path, proj);
      }
      continue;
    }
    const ver = (last?.version ?? 0) + 1, stable = readPath(DRAFT_CLS[tgt], `${safeLabel(path.posix.basename(tgt, '.md'))}-聚合`, ver);
    const proj = Buffer.from(reroot(text, path.posix.dirname(tgt), path.posix.dirname(stable)), 'utf-8');
    writeOnce(featureDir, stable, proj);
    manifest.drafts[tgt] = { versions: [...prevList, { version: ver, current_sha256: sha, readable: { path: stable, sha256: sha256Hex(proj) }, components: comps, generated_at: nowIso() }] };
    for (const it of manifest.items) if (comps.includes(`${it.id}@${it.version}`)) it.adopted = { ...(it.adopted ?? {}), draft: tgt, stable_draft: stable, stable_sha256: sha256Hex(proj) };
  }
  return { written, held, heldDetails };
}

const MD_EXTS = new Set(['.md', '.markdown']);

function missingMdImageProblems(key, full, keyMap, manifestItems) {
  const knownInbox = new Set(manifestItems.map(it => it.source?.inbox_path).filter(Boolean));
  const problems = [], text = fs.readFileSync(full, 'utf-8'), baseDir = path.posix.dirname(key);
  for (const line of text.split(/\r?\n/)) {
    for (const { target, image } of markdownLinks(line).links) {
      if (!image || !isLocalRef(target)) continue;
      const cut = target.search(/[?#]/);
      let raw;
      try { raw = decodeURIComponent(cut >= 0 ? target.slice(0, cut) : target); } catch { continue; }
      if (!raw) continue;
      const relKey = path.posix.normalize(path.posix.join(baseDir, raw));
      if (relKey.startsWith('..') || (!keyMap.has(relKey) && !knownInbox.has(relKey))) {
        problems.push(`「${key}」引用了收件箱不存在的本地图片：${raw}`);
      }
    }
  }
  return problems;
}

function verifySelectionInput(projectRoot, feature, featureDir, selectionData, keyMap, receipts, problems) {
  if (!selectionData) return null;
  if (typeof selectionData !== 'object' || Array.isArray(selectionData)) {
    problems.push('--data 选择参数必须是 JSON 对象');
    return null;
  }
  const sessionRef = typeof selectionData.session_ref === 'string' && selectionData.session_ref.trim() ? selectionData.session_ref.trim() : '';
  const userId = typeof selectionData.user_id === 'string' && selectionData.user_id.trim() ? selectionData.user_id.trim() : '';
  const locator = typeof selectionData.locator === 'string' && selectionData.locator.trim() ? selectionData.locator.trim() : feature;
  if (!sessionRef || !userId) {
    problems.push('--data 来源选择缺少真实起始消息的 session_ref 或 user_id');
  }
  if (!locator.startsWith('local:') && locator !== feature) {
    problems.push(`--data 来源选择单号（${locator}）与当前单号（${feature}）不符`);
  }
  let verifiedReceipt = null;
  if (selectionData.receipt) {
    const recRaw = String(selectionData.receipt).trim();
    try {
      const fromProj = path.resolve(projectRoot, recRaw);
      const recAbs = fs.existsSync(fromProj)
        ? resolveAuthorizedPath(projectRoot, [featureDir], fromProj)
        : resolveAuthorizedPath(featureDir, [featureDir], recRaw);
      const recDoc = JSON.parse(fs.readFileSync(recAbs, 'utf-8').replace(/^\uFEFF/, ''));
      if (!recDoc || typeof recDoc !== 'object' || recDoc.mode !== 'fetch' && recDoc.mode !== 'system') {
        problems.push(`--data 指向的系统回执格式无效：${recRaw}`);
      } else if (recDoc.reqNo && recDoc.reqNo !== feature) {
        problems.push(`--data 指向的系统回执单号（${recDoc.reqNo}）与当前单号（${feature}）不符`);
      } else {
        const recDir = path.dirname(recAbs);
        const recItems = [];
        for (const it of recDoc.items ?? []) {
          if (it?.review) continue;
          const relOrig = typeof it?.original_path === 'string' ? it.original_path : (typeof it?.saved === 'string' ? it.saved : null);
          const wantSha = it?.original_sha256 ?? it?.sha256 ?? null;
          if (!relOrig || !/^[a-f0-9]{64}$/.test(String(wantSha ?? ''))) continue;
          const origAbs = fs.existsSync(path.resolve(projectRoot, relOrig))
            ? resolveAuthorizedPath(projectRoot, [featureDir], path.resolve(projectRoot, relOrig))
            : resolveAuthorizedPath(featureDir, [featureDir], path.resolve(recDir, relOrig));
          const actualSha = fileDigest(origAbs);
          if (!actualSha || actualSha !== wantSha) {
            problems.push(`系统回执原件 ${relOrig} 缺失或字节已变化，不可复用`);
          } else {
            recItems.push({
              origin: it.origin ?? it.name ?? path.basename(origAbs),
              role: it.role ?? null,
              ticket: it.ticket ?? null,
              title: it.title ?? null,
              revision: it.revision ?? null,
              authority: it.authority ?? null,
              source_kind: it.source_kind ?? it.role ?? null,
              original_path: relDisplay(projectRoot, origAbs),
              original_sha256: actualSha,
            });
          }
        }
        verifiedReceipt = {
          path: relDisplay(featureDir, recAbs),
          sha256: sha256Hex(fs.readFileSync(recAbs)),
          reqNo: recDoc.reqNo ?? feature,
          parentNo: recDoc.parentNo ?? null,
          rrNo: recDoc.rrNo ?? null,
          fetched_at: recDoc.fetchedAt ?? recDoc.fetched_at ?? null,
          remote_baseline: recDoc.remote_baseline ?? null,
          remote_attachments: recDoc.remote_attachments ?? null,
          baseline_gap: recDoc.baseline_gap ?? null,
          items: recItems,
        };
      }
    } catch (err) {
      problems.push(`--data 系统回执不可读或越界（${recRaw}）：${err.message}`);
    }
  }
  const declaredItems = Array.isArray(selectionData.items) ? selectionData.items : [];
  const normalizedSelected = [];
  for (const entry of declaredItems) {
    const rawKey = typeof entry === 'string' ? entry : entry?.path;
    const key = posix(String(rawKey ?? '').trim()).replace(/^inbox\//, '');
    if (!key) { problems.push('--data.items 包含空路径'); continue; }
    const usage = typeof entry === 'object' && entry?.usage ? String(entry.usage).trim() : 'engineering';
    if (!['engineering', 'publication_only', 'images_only', 'excluded'].includes(usage)) {
      problems.push(`--data.items[${key}] 用途非法：${usage}`);
      continue;
    }
    const full = keyMap.get(key);
    if (!full) {
      const inReceipt = verifiedReceipt?.items?.find(it => it.origin === key || it.original_path.endsWith(`/${key}`));
      if (!inReceipt) {
        problems.push(`--data.items 引用的来源不在当前单收件箱或已核系统回执内：${key}`);
        continue;
      }
      if (typeof entry === 'object' && entry?.sha256 && entry.sha256 !== inReceipt.original_sha256) {
        problems.push(`--data.items[${key}] 摘要与已核系统回执不一致`);
        continue;
      }
      normalizedSelected.push({ path: key, sha256: inReceipt.original_sha256, usage, reason: entry?.reason ?? null, from_receipt: true });
      continue;
    }
    const actualSha = sha256Hex(fs.readFileSync(full));
    if (typeof entry === 'object' && entry?.sha256 && entry.sha256 !== actualSha) {
      problems.push(`--data.items[${key}] 摘要与当前收件箱原件不一致（原件已变更，请重新确认）`);
      continue;
    }
    normalizedSelected.push({ path: key, sha256: actualSha, usage, reason: entry?.reason ?? null, from_receipt: false });
  }
  const excluded = [];
  for (const ex of Array.isArray(selectionData.excluded) ? selectionData.excluded : []) {
    const rawKey = typeof ex === 'string' ? ex : ex?.path;
    const key = posix(String(rawKey ?? '').trim()).replace(/^inbox\//, '');
    if (!key) continue;
    const full = keyMap.get(key);
    excluded.push({
      path: key,
      sha256: (typeof ex === 'object' && ex?.sha256) || (full ? sha256Hex(fs.readFileSync(full)) : null),
      reason: (typeof ex === 'object' && ex?.reason) ? String(ex.reason) : '本轮明确排除',
    });
  }
  return {
    locator,
    session_ref: sessionRef,
    user_id: userId,
    confirmed_at: typeof selectionData.confirmed_at === 'string' && selectionData.confirmed_at.trim() ? selectionData.confirmed_at.trim() : nowIso(),
    receipt: verifiedReceipt,
    selected_entries: normalizedSelected,
    excluded,
    image_decisions: Array.isArray(selectionData.image_decisions) ? selectionData.image_decisions : [],
  };
}

export function importSources(projectRoot, feature, { featureDir: explicitDir = null, selectionData = null } = {}) {
  const featureDir = explicitDir ? path.resolve(explicitDir) : resolveFeatureRoot(projectRoot, feature);
  const manifest = readMaterialManifest(featureDir) ?? { schema: 1, feature, digest: null, items: [], drafts: {}, notes: {} };
  const inbox = path.join(featureDir, 'inbox'), { sources, receipts, classify } = scanInbox(inbox);
  const problems = [], unclassified = [], keyMap = new Map();
  for (const full of sources) {
    const key = posix(path.relative(inbox, full)), ext = path.extname(full).toLowerCase();
    keyMap.set(key, full);
    const rawBuf = fs.readFileSync(full);
    const actualSha = sha256Hex(rawBuf);
    const r = receipts[key];
    const cls = r?.role ?? (CLASSES.includes(classify[key]) ? classify[key] : null);
    if (ext !== '.docx' && !IMG_EXTS.has(ext) && !isTextUtf8(rawBuf)) problems.push(`「${key}」不是可读 UTF-8 文本、.docx 或图片`);
    if (r) {
      const expectedTicket = ({ AR: feature, SR: r.parentNo, RR: r.rrNo })[r.role];
      if (!r.reqNo || r.reqNo !== feature) {
        problems.push(`「${key}」的系统回执归属单号（${r.reqNo ?? '缺失'}）与当前单号 ${feature} 不符，保留两版并由责任人核实来源，不得转手工分类绕过`);
      } else if (!SYS_ROLES.has(r.role) || !r.ticket || !expectedTicket || r.ticket !== expectedTicket) {
        problems.push(`「${key}」的系统回执角色与关联单号不符（role=${r.role ?? '缺失'}，ticket=${r.ticket ?? '缺失'}，期望 ${expectedTicket ?? '缺失'}），保留原件与差异`);
      } else if (!r.saved || (posix(r.saved) !== `inbox/${key}` && posix(r.saved) !== key)) {
        problems.push(`「${key}」路径与系统回执记录（${r.saved ?? '缺失'}）不符，保留原件并核对来源回执`);
      } else if (!/^[a-f0-9]{64}$/.test(String(r.sha256 ?? '')) || r.sha256 !== actualSha) {
        problems.push(`「${key}」实际字节（${actualSha.slice(0, 12)}）与系统回执 .receipt.json（${String(r.sha256 ?? '缺失').slice(0, 12)}）不一致，保留两版并由责任人辨认，不按旧系统身份或手填分类直接采纳`);
      }
      continue;
    }
    if (!classify[key]) {
      problems.push(`「${key}」未在 inbox/.classify.json 归类（${CLASSES.join('/')}）`);
      unclassified.push({ key, preview_path: `${relDisplay(projectRoot, inbox)}/${key}` });
    }
    else if (!CLASSES.includes(classify[key])) problems.push(`「${key}」归类「${classify[key]}」非法`);
    else if (cls === 'MEETING' && ext !== '.docx') problems.push(`「${key}」为 MEETING 但只收 .docx`);
    else if (IMG_EXTS.has(ext) && cls !== 'UX') problems.push(`「${key}」为图片，只能归 UX`);
  }
  for (const k of Object.keys(classify)) if (!keyMap.has(k)) problems.push(`inbox/.classify.json 中的「${k}」不存在`);
  for (const [key, full] of keyMap) {
    const r = receipts[key], cls = r?.role ?? classify[key];
    const prev = manifest.items.find(it => (r
      ? it.id === `system:${r.role}:${r.ticket}`
      : (it.source?.inbox_path === key || it.id === `local:${key}` || it.id === `meeting:${key}`)));
    if (prev && prev.class !== cls) {
      const usage = prev.adopted?.draft ? `，关联草稿 ${prev.adopted.draft}` : '';
      problems.push(`「${key}」已作为 ${prev.class} 导入（${prev.id}@v${prev.version}${usage}），不可借同键或 --retire 直接改归为 ${cls}；如需建立独立新来源请另存为新路径并按新采用决定办理`);
    }
    if (cls !== 'MEETING' && MD_EXTS.has(path.extname(full).toLowerCase())) problems.push(...missingMdImageProblems(key, full, keyMap, manifest.items));
  }
  const verifiedSelection = verifySelectionInput(projectRoot, feature, featureDir, selectionData, keyMap, receipts, problems);
  if (problems.length) {
    throw new MaterialError(
      problems.join('\n'),
      unclassified.length ? { rule: 'import_classification_required', unclassified } : null,
    );
  }

  // 第一阶段（零写盘）：前置全部转换、仅图校验、会议完整性检查与写前冲突检查，避免首件已落盘而尾件失败留脏副本
  const stagedDocx = new Map();
  const sortedEntries = [...keyMap.entries()].sort((a, b) => cmpStr(a[0], b[0]));
  const prePlanned = new Map();
  const preDestCheck = new Map();
  const stageCheckWriteOnce = (rel, buf) => {
    const full = path.join(featureDir, ...rel.split('/'));
    if (preDestCheck.has(rel) && !preDestCheck.get(rel).equals(buf)) {
      problems.push(`${rel} 本批存在内容冲突，拒绝覆盖`);
      return;
    }
    if (fs.existsSync(full) && !fs.readFileSync(full).equals(buf)) {
      problems.push(`${rel} 已存在且内容不同：留存文件不覆盖`);
      return;
    }
    preDestCheck.set(rel, buf);
  };

  for (const [key, full] of sortedEntries) {
    const ext = path.extname(full).toLowerCase(), r = receipts[key], cls = r?.role ?? classify[key];
    const blob = fs.readFileSync(full), origSha = sha256Hex(blob);
    if (cls === 'MEETING') {
      const folderRel = `AR/story-src/meetings/${derivedName(key)}/${origSha.slice(0, 8)}`;
      let info;
      try {
        info = inspectMeetingDir(featureDir, folderRel, origSha);
      } catch (err) {
        problems.push(err.message);
        continue;
      }
      if (info.needConvert) {
        try {
          const conv = runDocxSvg(['--convert', full, '--asset-ref', 'media']);
          stagedDocx.set(key, conv);
          if (info.exists) verifyMeetingRebuild(folderRel, info, conv);
        } catch (err) {
          problems.push(`「${key}」文档转换失败：${err.message}`);
        }
      }
      continue;
    }
    const sid = r ? `system:${r.role}:${r.ticket}` : `local:${key}`, cur = manifest.items.find(it => it.id === sid);
    const sameSrc = cur && (cur.source?.sha256 === origSha || (cur.kind === 'system' && [cur, ...(cur.history ?? [])].some(v => v.source?.inbox_path === key && v.source?.sha256 === origSha)));
    const label = cur?.label ?? uniqueLabel(manifest.items, sid, r ? `${r.role}-${r.ticket}` : path.posix.basename(key, path.posix.extname(key)), prePlanned);
    if (ext === '.docx') {
      const readingMissing = Boolean(sameSrc && cur.reading?.path && fileDigest(path.join(featureDir, ...cur.reading.path.split('/'))) !== cur.reading.sha256);
      const assetsMissing = Boolean(sameSrc && (cur.assets ?? []).some(a => fileDigest(path.join(featureDir, ...a.path.split('/'))) !== a.sha256));
      if (!sameSrc || readingMissing || assetsMissing) {
        try {
          const converted = runDocxSvg(['--convert', full, '--asset-ref', '@media']);
          stagedDocx.set(key, converted);
          const mediaEntries = Object.entries(converted.media_base64 ?? {}).sort((a, b) => cmpStr(a[0], b[0]));
          if (!sameSrc && cls === 'IMAGES' && !mediaEntries.length) {
            problems.push(`「${key}」归为 IMAGES（只抽图）但文档内没有图片`);
          }
          if (!sameSrc) {
            const ver = (cur?.version ?? 0) + 1, hereDir = `.backups/local/${cls}`;
            const folder = `assets/${derivedName(r ? label : key)}`, mNames = {};
            for (const [mName, b64] of mediaEntries) {
              const mBuf = Buffer.from(b64, 'base64'), mRel = `${folder}/${storedName(mName, mBuf)}`;
              mNames[mName] = mRel;
              stageCheckWriteOnce(mRel, mBuf);
            }
            stageCheckWriteOnce(keptPath(key, blob), blob);
            if (cls !== 'IMAGES') {
              const md = relinkMd(converted.text, p => (p.startsWith('@media/') && mNames[p.slice(7)] ? path.posix.relative(hereDir, mNames[p.slice(7)]) : null));
              stageCheckWriteOnce(readPath(cls, label, ver, '.md'), Buffer.from(md.endsWith('\n') ? md : `${md}\n`, 'utf-8'));
            }
          }
        } catch (err) {
          problems.push(`「${key}」文档转换失败：${err.message}`);
        }
      }
    } else if (!sameSrc && !MD_EXTS.has(ext)) {
      if (IMG_EXTS.has(ext)) {
        stageCheckWriteOnce(`assets/ux/${storedName(path.basename(full), blob)}`, blob);
      } else {
        const ver = (cur?.version ?? 0) + 1;
        stageCheckWriteOnce(keptPath(key, blob), blob);
        stageCheckWriteOnce(readPath(cls, label, ver, ext || '.md'), blob);
      }
    }
  }
  if (problems.length) {
    throw new MaterialError(problems.join('\n'));
  }

  // 第二阶段：使用已转换缓冲发布落盘（不重复转换），记录真实已写路径供异常恢复
  const writtenPaths = [];
  const safeWriteOnce = (rel, buf) => {
    const wrote = writeOnce(featureDir, rel, buf);
    if (wrote) writtenPaths.push(rel);
    return wrote;
  };

  try {
  const destByInboxKey = new Map();
  for (const it of manifest.items) {
    const ik = it.source?.inbox_path;
    const dst = it.reading?.path ?? it.assets?.[0]?.path ?? it.source?.path ?? null;
    if (ik && dst) destByInboxKey.set(ik, dst);
  }
  const planned = new Map(), imported = [], reused = [], meetings = [], mdEntries = [];
  for (const [key, full] of sortedEntries) {
    const ext = path.extname(full).toLowerCase(), r = receipts[key], cls = r?.role ?? classify[key];
    if (cls === 'MEETING') {
      const m = saveMeetingVersion(featureDir, full, key, { preConverted: stagedDocx.get(key) ?? null }), sid = `meeting:${key}`, cur = manifest.items.find(it => it.id === sid);
      if (!m.reused) writtenPaths.push(m.origRel, m.rawRel, ...m.assets.map(a => a.path));
      if (cur && cur.source?.sha256 === m.sha) { reused.push({ file: key, id: sid, version: cur.version }); continue; }
      meetings.push(m.folderRel); imported.push(key);
      const ver = (cur?.version ?? 0) + 1;
      manifest.items = [...manifest.items.filter(it => it.id !== sid), { id: sid, kind: 'meeting', class: 'MEETING', version: ver, dir: m.folderRel, sha256: m.sha, acquired_at: nowIso(), source: { path: m.origRel, inbox_path: key, sha256: m.sha, file: path.basename(full) }, reading: { path: m.rawRel, sha256: m.rawSha }, assets: m.assets, history: cur ? [...(cur.history ?? []), { ...cur, history: undefined }] : [] }];
      continue;
    }
    const blob = fs.readFileSync(full), origSha = sha256Hex(blob), sid = r ? `system:${r.role}:${r.ticket}` : `local:${key}`, cur = manifest.items.find(it => it.id === sid);
    const sameSrc = cur && (cur.source?.sha256 === origSha || (cur.kind === 'system' && [cur, ...(cur.history ?? [])].some(v => v.source?.inbox_path === key && v.source?.sha256 === origSha)));
    const label = cur?.label ?? uniqueLabel(manifest.items, sid, r ? `${r.role}-${r.ticket}` : path.posix.basename(key, path.posix.extname(key)), planned);
    if (MD_EXTS.has(ext)) {
      mdEntries.push({ key, full, ext, r, cls, sid, blob, origSha, cur, label, sameSrc });
      continue;
    }
    if (sameSrc) {
      // 复用原件前核实原件留存、转换阅读件与关联图片仍可打开；仅当缺失时按同版原件重建缺件，不升版、不覆盖人改
      const repaired = [];
      if (cur.source?.path && fileDigest(path.join(featureDir, ...cur.source.path.split('/'))) !== cur.source.sha256) {
        safeWriteOnce(cur.source.path, blob);
        repaired.push(cur.source.path);
      }
      const readingMissing = Boolean(cur.reading?.path && fileDigest(path.join(featureDir, ...cur.reading.path.split('/'))) !== cur.reading.sha256);
      const assetsMissing = (cur.assets ?? []).some(a => fileDigest(path.join(featureDir, ...a.path.split('/'))) !== a.sha256);
      if (readingMissing || assetsMissing) {
        if (IMG_EXTS.has(ext) && cur.assets?.[0]?.path) {
          safeWriteOnce(cur.assets[0].path, blob);
          repaired.push(cur.assets[0].path);
        } else if (ext === '.docx') {
          const converted = stagedDocx.get(key) ?? runDocxSvg(['--convert', full, '--asset-ref', '@media']);
          const folder = `assets/${derivedName(r ? label : key)}`, mNames = {};
          for (const [mName, b64] of Object.entries(converted.media_base64 ?? {}).sort((a, b) => cmpStr(a[0], b[0]))) {
            const mBuf = Buffer.from(b64, 'base64'), mRel = `${folder}/${storedName(mName, mBuf)}`;
            mNames[mName] = mRel;
            if (fileDigest(path.join(featureDir, ...mRel.split('/'))) !== sha256Hex(mBuf)) {
              safeWriteOnce(mRel, mBuf);
              repaired.push(mRel);
            }
          }
          if (readingMissing && cur.reading?.path) {
            const hereDir = path.posix.dirname(cur.reading.path);
            const md = relinkMd(converted.text, p => (p.startsWith('@media/') && mNames[p.slice(7)] ? path.posix.relative(hereDir, mNames[p.slice(7)]) : null));
            const rBuf = Buffer.from(md.endsWith('\n') ? md : `${md}\n`, 'utf-8');
            safeWriteOnce(cur.reading.path, rBuf);
            repaired.push(cur.reading.path);
          }
        } else if (readingMissing && cur.reading?.path) {
          safeWriteOnce(cur.reading.path, blob);
          repaired.push(cur.reading.path);
        }
      }
      reused.push({ file: key, id: sid, version: cur.version, ...(repaired.length ? { repaired } : {}) });
      continue;
    }
    const ver = (cur?.version ?? 0) + 1, hereDir = `.backups/local/${cls}`, assets = [];
    let origRel = keptPath(key, blob), readingObj = null;
    if (IMG_EXTS.has(ext)) {
      origRel = `assets/ux/${storedName(path.basename(full), blob)}`;
      safeWriteOnce(origRel, blob);
      assets.push({ path: origRel, sha256: origSha, role: 'image' });
    } else if (ext === '.docx') {
      const converted = stagedDocx.get(key), folder = `assets/${derivedName(r ? label : key)}`, mNames = {};
      for (const [mName, b64] of Object.entries(converted.media_base64 ?? {}).sort((a, b) => cmpStr(a[0], b[0]))) {
        const mBuf = Buffer.from(b64, 'base64'), mRel = `${folder}/${storedName(mName, mBuf)}`;
        safeWriteOnce(mRel, mBuf); assets.push({ path: mRel, sha256: sha256Hex(mBuf), role: 'image' }); mNames[mName] = mRel;
      }
      if (cls === 'IMAGES' && !assets.length) throw new MaterialError(`「${key}」归为 IMAGES（只抽图）但文档内没有图片`);
      safeWriteOnce(origRel, blob);
      if (cls !== 'IMAGES') {
        let md = relinkMd(converted.text, p => (p.startsWith('@media/') && mNames[p.slice(7)] ? path.posix.relative(hereDir, mNames[p.slice(7)]) : null));
        const rRel = readPath(cls, label, ver, '.md'), rBuf = Buffer.from(md.endsWith('\n') ? md : `${md}\n`, 'utf-8');
        safeWriteOnce(rRel, rBuf); readingObj = { path: rRel, sha256: sha256Hex(rBuf) };
      }
    } else {
      safeWriteOnce(origRel, blob);
      const rRel = readPath(cls, label, ver, ext || '.md');
      safeWriteOnce(rRel, blob); readingObj = { path: rRel, sha256: origSha };
    }
    const meta = r ? { path: origRel, inbox_path: key, sha256: origSha, ticket: r.ticket, role: r.role, title: r.title, reqNo: r.reqNo, parentNo: r.parentNo, rrNo: r.rrNo, fetchedAt: r.fetchedAt, batch: r.batch } : { path: origRel, inbox_path: key, sha256: origSha };
    manifest.items = [...manifest.items.filter(it => it.id !== sid), { id: sid, kind: r ? 'system' : 'local', class: cls, label, version: ver, dir: `${label}-v${ver}`, sha256: readingObj?.sha256 ?? origSha, acquired_at: nowIso(), source: Object.fromEntries(Object.entries(meta).filter(([, v]) => v !== undefined)), reading: readingObj, assets, history: cur ? [...(cur.history ?? []), { ...cur, history: undefined }] : [] }];
    destByInboxKey.set(key, readingObj?.path ?? assets[0]?.path ?? origRel);
    imported.push(key);
  }
  const mdChanged = new Set(mdEntries.filter(e => !e.sameSrc).map(e => e.key));
  const mdByKey = new Map(mdEntries.map(e => [e.key, e]));
  const activeMdPath = (k) => {
    const m = mdByKey.get(k);
    if (!m) return destByInboxKey.get(k) ?? null;
    if (mdChanged.has(k) || !m.cur?.reading?.path) return readPath(m.cls, m.label, (m.cur?.version ?? 0) + 1, m.ext || '.md');
    return m.cur.reading.path;
  };
  const renderMdBuf = (m) => {
    const fromDir = path.posix.dirname(m.key), toRel = activeMdPath(m.key), toDir = path.posix.dirname(toRel);
    const md = relinkMd(m.blob.toString('utf-8'), (p) => {
      const targetKey = path.posix.normalize(path.posix.join(fromDir, p));
      const dst = activeMdPath(targetKey);
      return dst ? path.posix.relative(toDir, dst) : null;
    });
    return { rRel: toRel, rBuf: Buffer.from(md.endsWith('\n') ? md : `${md}\n`, 'utf-8') };
  };
  for (let grew = true; grew;) {
    grew = false;
    for (const m of mdEntries) {
      if (mdChanged.has(m.key)) continue;
      if (sha256Hex(renderMdBuf(m).rBuf) !== m.cur?.reading?.sha256) { mdChanged.add(m.key); grew = true; }
    }
  }
  for (const m of mdEntries) {
    if (!mdChanged.has(m.key)) {
      const repaired = [];
      if (m.cur?.source?.path && fileDigest(path.join(featureDir, ...m.cur.source.path.split('/'))) !== m.cur.source.sha256) {
        safeWriteOnce(m.cur.source.path, m.blob);
        repaired.push(m.cur.source.path);
      }
      if (m.cur?.reading?.path && fileDigest(path.join(featureDir, ...m.cur.reading.path.split('/'))) !== m.cur.reading.sha256) {
        const { rRel, rBuf } = renderMdBuf(m);
        safeWriteOnce(rRel, rBuf);
        repaired.push(rRel);
      }
      reused.push({ file: m.key, id: m.sid, version: m.cur.version, ...(repaired.length ? { repaired } : {}) });
      continue;
    }
    const ver = (m.cur?.version ?? 0) + 1, origRel = keptPath(m.key, m.blob);
    safeWriteOnce(origRel, m.blob);
    const { rRel, rBuf } = renderMdBuf(m), rSha = sha256Hex(rBuf);
    safeWriteOnce(rRel, rBuf);
    const readingObj = { path: rRel, sha256: rSha };
    const meta = m.r ? { path: origRel, inbox_path: m.key, sha256: m.origSha, ticket: m.r.ticket, role: m.r.role, title: m.r.title, reqNo: m.r.reqNo, parentNo: m.r.parentNo, rrNo: m.r.rrNo, fetchedAt: m.r.fetchedAt, batch: m.r.batch } : { path: origRel, inbox_path: m.key, sha256: m.origSha };
    manifest.items = [...manifest.items.filter(it => it.id !== m.sid), { id: m.sid, kind: m.r ? 'system' : 'local', class: m.cls, label: m.label, version: ver, dir: `${m.label}-v${ver}`, sha256: rSha, acquired_at: nowIso(), source: Object.fromEntries(Object.entries(meta).filter(([, v]) => v !== undefined)), reading: readingObj, assets: [], history: m.cur ? [...(m.cur.history ?? []), { ...m.cur, history: undefined }] : [] }];
    imported.push(m.key);
  }
  const direct = [];
  for (const [rel, cls] of Object.entries(DIRECT)) {
    const full = path.join(featureDir, ...rel.split('/'));
    if (!fs.existsSync(full) || !fs.statSync(full).isFile()) continue;
    const buf = fs.readFileSync(full), sha = sha256Hex(buf), id = `direct:${rel}`, cur = manifest.items.find(it => it.id === id);
    if (manifest.drafts[rel]?.versions?.at(-1)?.current_sha256 === sha || cur?.source?.sha256 === sha) continue;
    const label = uniqueLabel(manifest.items, id, `${path.posix.basename(rel, '.md')}-直接`, planned), ver = (cur?.version ?? 0) + 1, readRel = readPath(cls, label, ver, '.md');
    safeWriteOnce(readRel, buf);
    manifest.items = [...manifest.items.filter(it => it.id !== id), { id, kind: 'direct', class: cls, label, version: ver, dir: `${label}-v${ver}`, sha256: sha, acquired_at: nowIso(), source: { path: rel, direct_path: rel, sha256: sha }, reading: { path: readRel, sha256: sha }, assets: [], history: cur ? [...(cur.history ?? []), { ...cur, history: undefined }] : [] }];
    direct.push(rel);
  }
  const { written: drafts, held, heldDetails } = writeCombinedDrafts(featureDir, manifest);
  manifest.items.sort((a, b) => cmpStr(a.id, b.id));
  if (verifiedSelection) {
    const byInboxPath = new Map(manifest.items.filter(it => it.source?.inbox_path).map(it => [it.source.inbox_path, it]));
    const selectedItems = verifiedSelection.selected_entries.map(ent => {
      if (ent.from_receipt) {
        const recIt = verifiedSelection.receipt?.items?.find(it => it.origin === ent.path || it.original_path.endsWith(`/${ent.path}`));
        return {
          path: ent.path,
          id: recIt?.role && recIt?.ticket ? `system:${recIt.role}:${recIt.ticket}` : `receipt:${ent.path}`,
          version: 1,
          original_path: recIt?.original_path ?? null,
          original_sha256: ent.sha256,
          usage: ent.usage,
          ...(ent.reason ? { reason: ent.reason } : {}),
          from_receipt: true,
        };
      }
      const it = byInboxPath.get(ent.path) ?? null;
      const effectiveUsage = it?.class === 'IMAGES' ? 'images_only' : ent.usage;
      return {
        path: ent.path,
        id: it?.id ?? `local:${ent.path}`,
        version: it?.version ?? 1,
        class: it?.class ?? null,
        original_path: it?.source?.path ? relDisplay(projectRoot, path.join(featureDir, ...it.source.path.split('/'))) : null,
        original_sha256: it?.source?.sha256 ?? ent.sha256,
        reading_path: it?.reading?.path ? relDisplay(projectRoot, path.join(featureDir, ...it.reading.path.split('/'))) : null,
        reading_sha256: it?.reading?.sha256 ?? null,
        assets: (it?.assets ?? []).map(a => ({ path: relDisplay(projectRoot, path.join(featureDir, ...a.path.split('/'))), sha256: a.sha256 })),
        usage: effectiveUsage,
        ...(ent.reason ? { reason: ent.reason } : {}),
      };
    });
    manifest.notes = manifest.notes && typeof manifest.notes === 'object' ? manifest.notes : {};
    manifest.notes.source_selection = {
      locator: verifiedSelection.locator,
      session_ref: verifiedSelection.session_ref,
      user_id: verifiedSelection.user_id,
      confirmed_at: verifiedSelection.confirmed_at,
      ...(verifiedSelection.receipt ? { receipt: verifiedSelection.receipt } : {}),
      selected_items: selectedItems,
      excluded: verifiedSelection.excluded,
      ...(verifiedSelection.image_decisions.length ? { image_decisions: verifiedSelection.image_decisions } : {}),
    };
  }
  const digestRows = manifest.items.filter(it => it.kind !== 'answer').map(it => (it.kind === 'meeting' ? [it.id, it.source?.sha256] : [it.id, it.source?.sha256, it.reading?.sha256 ?? null, (it.assets ?? []).map(a => a.sha256).sort(cmpStr)])).sort((a, b) => cmpStr(String(a[0]), String(b[0])));
  manifest.digest = `sha256:${sha256Hex(canonicalJson(digestRows)).slice(0, 16)}`;
  atomicWriteJson(path.join(featureDir, 'AR', 'story-src', 'materials.json'), manifest);
  const materialBasis = computeMaterialBasisFromDoc(manifest);
  const inventoryPath = `${posix(path.relative(path.resolve(projectRoot), featureDir))}/AR/story-src/materials.json`;
  return {
    ok: true, feature, digest: manifest.digest, material_basis: materialBasis, inventory_path: inventoryPath,
    imported, reused, meetings, drafts, held, ...(heldDetails.length ? { held_details: heldDetails } : {}), direct,
    ...(manifest.notes?.source_selection ? { source_selection: manifest.notes.source_selection } : {}),
  };
  } catch (err) {
    if (err instanceof MaterialError) {
      if (writtenPaths.length && !err.details?.written_paths) {
        err.details = { ...(err.details ?? {}), written_paths: writtenPaths };
      }
      throw err;
    }
    throw new MaterialError(`导入写盘中断：${err.message}`, writtenPaths.length ? { written_paths: writtenPaths } : null);
  }
}

export function previewSource(filePath) {
  const full = path.resolve(filePath);
  if (!fs.existsSync(full) || !fs.statSync(full).isFile()) throw new MaterialError(`「${filePath}」不存在`);
  const ext = path.extname(full).toLowerCase();
  if (ext === '.docx') return runDocxSvg(['--preview', full]);
  const buf = fs.readFileSync(full);
  if (IMG_EXTS.has(ext)) {
    return {
      ok: true, file: path.basename(full), path: full, kind: 'image',
      bytes: buf.length, sha256: sha256Hex(buf), images: [path.basename(full)],
    };
  }
  if (!isReadableUtf8Text(buf)) {
    throw new MaterialError(`「${filePath}」包含无效字节或非 UTF-8 文本，无法作为文本预览`);
  }
  return { ok: true, file: path.basename(full), kind: 'text', text: buf.toString('utf-8'), images: [] };
}

export function retireSource(projectRoot, feature, key, { featureDir: explicitDir = null } = {}) {
  const featureDir = explicitDir ? path.resolve(explicitDir) : resolveFeatureRoot(projectRoot, feature), inbox = path.join(featureDir, 'inbox');
  if (!key || key !== path.posix.normalize(key) || key.includes('\\') || key.startsWith('/') || key.startsWith('..')) throw new MaterialError(`--retire「${key}」请写相对 inbox 的 POSIX 路径`);
  const src = resolveAuthorizedPath(featureDir, [inbox], path.join(inbox, ...key.split('/')));
  const srcStat = fs.lstatSync(src, { throwIfNoEntry: false });
  if (!srcStat || srcStat.isSymbolicLink() || !srcStat.isFile()) throw new MaterialError(`--retire：inbox 中找不到普通文件「${key}」`);
  // 写前先读并校验 .classify.json 与备份冲突，失败零改动
  const cFile = path.join(inbox, '.classify.json');
  let classifyObj = null;
  if (fs.existsSync(cFile)) {
    let parsed;
    try { parsed = JSON.parse(fs.readFileSync(cFile, 'utf-8').replace(/^\uFEFF/, '')); } catch (err) { throw new MaterialError(`--retire：inbox/.classify.json 非法 JSON（${err.message}），原件保留未动`); }
    if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) throw new MaterialError('--retire：inbox/.classify.json 必须是 JSON 对象，原件保留未动');
    classifyObj = parsed;
  }
  const blob = fs.readFileSync(src), backupRel = keptPath(key, blob);
  const dest = resolveAuthorizedPath(featureDir, [featureDir], path.join(featureDir, ...backupRel.split('/')));
  const destExists = fs.existsSync(dest);
  if (destExists && !fs.readFileSync(dest).equals(blob)) {
    throw new MaterialError(`--retire：${backupRel} 已存在且内容不同，原件与分类均保留未动`);
  }
  if (destExists) {
    fs.unlinkSync(src);
  } else {
    fs.mkdirSync(path.dirname(dest), { recursive: true });
    fs.renameSync(src, dest);
  }
  let removed = false;
  if (classifyObj && Object.hasOwn(classifyObj, key)) {
    delete classifyObj[key];
    atomicWriteJson(cFile, classifyObj, { root: featureDir, allowedRoots: [inbox] });
    removed = true;
  }
  return { ok: true, retired: key, backup: backupRel, classify_key_removed: removed };
}

function validateMeetingCorrections(rawLines, rawCorr, label) {
  let entries;
  try { entries = JSON.parse(rawCorr.replace(/^\uFEFF/, '')); } catch (e) { return { problems: [`${label} 非法 JSON（${e.message}）`] }; }
  if (!Array.isArray(entries)) return { problems: [`${label} 必须是 JSON 数组`] };
  const problems = [], seen = new Set();
  entries.forEach((c, idx) => {
    const at = `${label}[${idx}]`;
    if (!c || typeof c !== 'object' || Array.isArray(c)) { problems.push(`${at} 必须是对象`); return; }
    const lineNo = c.line;
    if (!Number.isInteger(lineNo) || lineNo < 1 || lineNo > rawLines.length) {
      problems.push(`${at} 行号 ${lineNo} 越界（应在 1..${rawLines.length}）`);
    } else {
      if (seen.has(lineNo)) problems.push(`${at} 第 ${lineNo} 行重复纠偏`);
      seen.add(lineNo);
      if (typeof c.original !== 'string' || c.original !== rawLines[lineNo - 1]) {
        problems.push(`${at} 第 ${lineNo} 行 original 与 raw.md 原行不符`);
      } else if (typeof c.corrected !== 'string' || /[\r\n]/.test(c.corrected)) {
        problems.push(`${at} 第 ${lineNo} 行 corrected 必须为单行字符串（禁止换行）`);
      } else if (rawLines[lineNo - 1].trim() && !c.corrected.trim()) {
        problems.push(`${at} 第 ${lineNo} 行非空原行不得纠偏为空行`);
      }
    }
    if (!String(c.basis ?? '').trim()) problems.push(`${at} 缺少纠偏依据 basis`);
  });
  return { problems, entries };
}

export function applyMeetingCorrections(projectRoot, feature, { meeting = null, featureDir: explicitDir = null } = {}) {
  const featureDir = explicitDir ? path.resolve(explicitDir) : resolveFeatureRoot(projectRoot, feature);
  const manifest = readMaterialManifest(featureDir);
  if (!manifest || manifest.schema !== 1) throw new MaterialError('AR/story-src/materials.json 不存在或非 schema 1，请先导入材料');
  const meetings = (manifest.items ?? []).filter(it => it.kind === 'meeting');
  if (!meetings.length) throw new MaterialError('materials.json 中没有已导入的会议材料');
  const want = meeting ? String(meeting).trim().replace(/\\/g, '/').replace(/^\/+|\/+$/g, '') : null;
  let targets = meetings;
  if (want) {
    targets = meetings.filter(it => it.source?.inbox_path === want || it.dir === want || it.id === `meeting:${want}`
      || (it.source?.inbox_path && path.posix.basename(it.source.inbox_path) === want));
    if (!targets.length) throw new MaterialError(`materials.json 中找不到匹配会议「${meeting}」的已导入版本`);
    if (targets.length > 1) throw new MaterialError(`「${meeting}」匹配到多个同名会议，请传入完整相对路径（如 ${targets.map(t => t.source?.inbox_path || t.dir).join('、')}）`);
  }
  const problems = [], pendingWrites = [];
  for (const it of targets) {
    const folderRel = it.dir, folderAbs = path.join(featureDir, ...folderRel.split('/'));
    const rawRel = it.reading?.path || `${folderRel}/raw.md`, rawAbs = path.join(featureDir, ...rawRel.split('/'));
    const corrAbs = path.join(folderAbs, 'corrections.json');
    if (!fs.existsSync(corrAbs)) {
      if (want) problems.push(`${folderRel}/corrections.json 缺失（无须纠偏请写入 []）`);
      continue;
    }
    if (!fs.existsSync(rawAbs)) { problems.push(`${rawRel} 缺失`); continue; }
    const rawBytes = fs.readFileSync(rawAbs);
    if (fileDigest(path.join(featureDir,it.source.path))!==it.source.sha256 || sha256Hex(rawBytes)!==it.reading.sha256) {
      problems.push(folderRel+' 会议原件或原始可读稿已变，请先核对登记版本');
      continue;
    }
    const rawText = rawBytes.toString('utf-8').replace(/^\uFEFF/, '');
    const endsNl = rawText.endsWith('\n');
    const rawLines = rawText === '' ? [] : (endsNl ? rawText.slice(0, -1) : rawText).split(/\r?\n/);
    const corrBytes = fs.readFileSync(corrAbs);
    const { problems: pList, entries } = validateMeetingCorrections(rawLines, corrBytes.toString('utf-8'), `${folderRel}/corrections.json`);
    if (pList.length) { problems.push(...pList); continue; }
    const outLines = [...rawLines];
    for (const c of entries) outLines[c.line - 1] = c.corrected;
    const outText = outLines.length ? `${outLines.join('\n')}${endsNl ? '\n' : ''}` : '';
    const evRel = `${folderRel}/evidence.md`, evAbs = path.join(featureDir, ...evRel.split('/'));
    const adopted = entries.map(c => ({ line: c.line, basis: c.basis }));
    pendingWrites.push({ it, evRel, evAbs, outBuf: Buffer.from(outText, 'utf-8'), rawSha: sha256Hex(rawBytes), corrSha: sha256Hex(corrBytes), adopted, count: entries.length });
  }
  if (problems.length) throw new MaterialError(problems.join('\n'));
  const updated = [];
  for (const w of pendingWrites) {
    const tmp = path.join(path.dirname(w.evAbs), `.${path.basename(w.evAbs)}.${process.pid}.tmp`);
    fs.writeFileSync(tmp, w.outBuf);
    fs.renameSync(tmp, w.evAbs);
    const evSha = sha256Hex(w.outBuf);
    w.it.evidence = { path: w.evRel, sha256: evSha, raw_sha256: w.rawSha, corrections_sha256: w.corrSha, adopted_corrections: w.adopted };
    updated.push({ id: w.it.id, source: w.it.source?.inbox_path ?? null, dir: w.it.dir, evidence: w.evRel, sha256: evSha, corrections_count: w.count, adopted_corrections: w.adopted });
  }
  if (updated.length) atomicWriteJson(path.join(featureDir, 'AR', 'story-src', 'materials.json'), manifest);
  return { ok: true, feature, updated };
}

function registeredLookup(manifest) {
  if (!manifest || manifest.schema !== 1 || !Array.isArray(manifest.items)) {
    throw new MaterialError(`AR/story-src/materials.json schema=${manifest?.schema ?? '缺失'}，本版仅支持 schema 1`);
  }
  const byPath = new Map(), acquired = new Map();
  for (const it of manifest.items) {
    const add = (p, role, sha, kind, origin, ver, ref) => p && byPath.set(p, { path: p, role, sha256: sha, source_id: it.id, kind, dir: it.dir, version: ver, origin, acquired_at: it.acquired_at, ...(ref ? { reference: ref } : {}) });
    for (const h of [...(it.history ?? []), it]) {
      const ver = h.version ?? it.version;
      acquired.set(`${it.id}@${ver}`, h.acquired_at ?? it.acquired_at ?? '');
      if (h.evidence?.path) add(h.evidence.path, 'text', h.evidence.sha256, h.kind, h.source, ver);
      if (h.reading?.path) add(h.reading.path, h.kind === 'answer' ? 'answer' : h.kind === 'meeting' ? 'raw' : 'text', h.reading.sha256, h.kind, h.source, ver);
      if (h.source?.path) add(h.source.path, h.kind === 'answer' ? 'answer_record' : (h.reading?.path ? 'original' : 'image'), h.source.sha256, h.kind, h.source, ver);
      for (const a of h.assets ?? []) add(a.path, a.role ?? 'image', a.sha256, h.kind, h.source, ver);
      if (h.source?.inbox_path) { const st = h.reading ?? h.source; add(`inbox/${h.source.inbox_path}`, 'alias', h.source.sha256, h.kind, h.source, ver, { path: st.path, sha256: st.sha256 }); }
    }
  }
  for (const [dp, d] of Object.entries(manifest.drafts ?? {})) {
    for (const v of d.versions ?? []) if (v.readable?.path) byPath.set(v.readable.path, { path: v.readable.path, role: 'text', sha256: v.readable.sha256, source_id: `draft:${dp}`, kind: 'draft', version: v.version, components: v.components ?? [], acquired_at: v.generated_at ?? '' });
    const last = d.versions?.at(-1);
    if (last?.readable?.path) byPath.set(dp, { path: dp, role: 'text', sha256: last.current_sha256, source_id: `draft:${dp}`, kind: 'draft', version: last.version, components: last.components ?? [], acquired_at: last.generated_at ?? '', reference: { path: last.readable.path, sha256: last.readable.sha256 } });
  }
  return { byPath, acquired };
}

function fillScopeItems(featureDir, projectRoot, wanted) {
  const manifest = readMaterialManifest(featureDir);
  if (!manifest) throw new MaterialError('AR/story-src/materials.json 不存在，先导入材料');
  const { byPath, acquired } = registeredLookup(manifest), featRel = posix(path.relative(path.resolve(projectRoot), path.resolve(featureDir)));
  return (wanted ?? []).map((item) => {
    if (!item?.item_id || !['requirement', 'goal', 'invariant', 'high_risk'].includes(item?.kind) || !item?.source || !String(item?.authority?.owner ?? '').trim() || !['formal_requirement', 'non_formal_maintenance', 'unspecified'].includes(item?.authority?.formality)) {
      throw new MaterialError(`需求条目字段不齐或非法：${JSON.stringify(item)}`);
    }
    const [head, ...frag] = String(item.source).replace(/\\/g, '/').trim().split('#');
    const rel = head.startsWith(`${featRel}/`) ? head.slice(featRel.length + 1) : head;
    let rec = byPath.get(rel);
    if (!rec) throw new MaterialError(`「${item.source}」不是材料索引登记的文件`);
    const diskSha = fileDigest(path.join(featureDir, ...rec.path.split('/')));
    if (!diskSha || diskSha !== rec.sha256) throw new MaterialError(`登记文件 ${rec.path} 摘要对不上或不存在`);
    if (rec.reference?.path) rec = byPath.get(rec.reference.path) ?? rec;
    const sourceRef = `${featRel}/${rec.path}${frag.length ? `#${frag.join('#')}` : ''}`;
    const sourceKind = rec.kind === 'answer' ? 'human_statement' : rec.kind === 'meeting' ? 'meeting_record' : rec.role === 'image' ? 'requirement_image' : (rec.kind === 'draft' || rec.role === 'text') ? 'requirement_reading' : 'requirement_material';
    const entry = {
      item_id: item.item_id, kind: item.kind, source_ref: sourceRef, source_sha256: `sha256:${rec.sha256}`,
      ...(item.pinned_version === true ? { pinned_version: true } : {}),
      provenance: { source_kind: sourceKind, source_ref: sourceRef, ...(rec.source_id && rec.version ? { source_revision: `${rec.source_id}@v${rec.version}` } : {}), observed_at: String(acquired.get(`${rec.source_id}@${rec.version}`) || rec.acquired_at || nowIso()), evidence_strength: 'observed', extraction_method: rec.kind === 'answer' ? 'recorded_user_reply' : 'imported_file_observation' },
      authority: { owner: String(item.authority.owner).trim(), formality: item.authority.formality },
    };
    return { entry, row: rec };
  });
}

export function materializeScope(projectRoot, feature, wanted, { blueprintId = feature, componentId = null, featureDir: explicitDir = null } = {}) {
  const featureDir = explicitDir ? path.resolve(explicitDir) : resolveFeatureRoot(projectRoot, feature);
  const manifest = readMaterialManifest(featureDir);
  if (!manifest) throw new MaterialError('AR/story-src/materials.json 不存在，先导入材料');
  const filled = fillScopeItems(featureDir, projectRoot, wanted), items = filled.map(f => f.entry);
  const hasSystem = filled.some(({ row }) => row.kind === 'system' || (row.components ?? []).some(c => String(c).startsWith('system:')));
  if (!hasSystem && !componentId) return { ok: true, current_scope_items: items };
  const paths = resolveProjectPaths(projectRoot, feature);
  if (explicitDir) {
    paths.featureRoot = featureDir;
    paths.srcDir = path.join(featureDir, 'AR', 'story-src');
    paths.materialsPath = path.join(paths.srcDir, 'materials.json');
    paths.materializationPath = path.join(featureDir, 'blueprint', 'requirement-source-materialization.json');
  }
  const seams = loadNative(projectRoot).module('scripts/utils/blueprint-host-seams.ts');
  const bpFile = path.join(featureDir, 'blueprint', 'component-blueprint.yaml');
  const owner = fs.existsSync(bpFile) ? (/^component_id:\s*["']?([^"'\s#]+)/m.exec(fs.readFileSync(bpFile, 'utf-8'))?.[1] ?? null) : null;
  if (owner && componentId && owner !== componentId) throw new MaterialError(`蓝图 ${blueprintId} 归属组件 ${owner}，不是 --component 给的 ${componentId}`);
  const finalComp = owner || componentId;
  if (!finalComp) throw new MaterialError('条目来自需求系统，蓝图尚未建立时需传入 --component <组件标识>');
  const envelope = { artifact: 'requirement-source-materialization@1', blueprint_id: blueprintId, component_id: finalComp, producer: { provider_id: 'story-cli', materialized_at: nowIso() }, items };
  const issues = seams.validateRequirementSourceMaterialization(envelope, { projectRoot, blueprintId });
  const blockers = issues.filter(i => i.severity === 'BLOCKER');
  if (blockers.length) throw new MaterialError(`原生来源检查未通过：${blockers.map(b => `${b.id}(${b.path}): ${b.message}`).join('；')}`);
  const dest = path.join(featureDir, 'blueprint', 'requirement-source-materialization.json'), prev = readJsonOrNull(dest);
  const core = d => d && canonicalJson({ artifact: d.artifact, blueprint_id: d.blueprint_id, component_id: d.component_id, items: d.items });
  if (core(prev) !== core(envelope)) atomicWriteJson(dest, envelope);
  return { ok: true, materialization: posix(path.relative(projectRoot, dest)), current_scope_items: items, issues };
}

function joinPosix(base, ref) {
  const parts = String(base ?? '').split('/').filter(p => p && p !== '.');
  for (const seg of String(ref ?? '').split(/[\\/]/)) { if (seg === '..') parts.pop(); else if (seg && seg !== '.') parts.push(seg); }
  return parts.join('/');
}

function scanPendingInbox(featureRoot, items) {
  const inbox = path.join(featureRoot, 'inbox');
  if (!fs.existsSync(inbox)) return [];
  const imported = new Map();
  for (const it of items ?? []) if (it.source?.inbox_path) imported.set(it.source.inbox_path, it.source.sha256);
  const { sources } = scanInbox(inbox, { filesOnly: true, excludeReviewDir: true, collectErrors: true });
  const pending = [];
  for (const full of sources) {
    const key = posix(path.relative(inbox, full));
    try {
      if (imported.get(key) !== sha256Hex(fs.readFileSync(full))) pending.push({ path: `inbox/${key}`, status: 'pending' });
    } catch {
      pending.push({ path: `inbox/${key}`, status: 'unknown' });
    }
  }
  return pending;
}

function readManifest(ctx) {
  if (!ctx.srcDir) return null;
  const text = readText(path.join(ctx.srcDir, 'materials.json'));
  if (text === null) return null;
  try { return normalizeManifest(JSON.parse(text.replace(/^\ufeff/, '')), ctx.featureRoot); } catch { return 'broken'; }
}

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

const normSha = s => String(s ?? '').replace(/^sha256:/, '');
const readBytes = abs => { try { return fs.readFileSync(abs); } catch { return null; } };
const draftReadables = (set, sid, ver, allowedKeys, adoptedPaths = null) => Object.values(set?.drafts ?? {})
  .flatMap(d => d?.versions ?? [])
  .filter(dv => dv?.readable?.path && (dv.components ?? []).includes(`${sid}@${ver}`) && (adoptedPaths?.has(dv.readable.path) || (dv.components?.length && allowedKeys && dv.components.every(c => allowedKeys.has(c)))))
  .map(dv => dv.readable.path);

/**
 * 基于已读取的蓝图 `source_index`（单一权威来源选择）与材料清单，确定性划分本需求已采用材料、未采用库存与原型/用图资产。
 * - 不做 `source_ref` 递归猜测，不做目录级命中，不做全库存兜底；
 * - 历史 `v1` 已采用而 `v2` 仅在库存时，`adoptedMaterials` 只收 `v1`（及匹配 `v1` 的定稿）、`v2` 留 `inventoryMaterials`；
 * - `IMAGES` 或会议文档仅图片被设计/正文引用而文档正文未采用时，图进 `adoptedPrototypes`（`imageOnly: true`），文档正文不进 `adoptedMaterials`。
 */
export function resolveAdoptedMaterials(projectRoot, feature, { designRead = null, storyText = null } = {}) {
  const paths = resolveProjectPaths(projectRoot, feature);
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
  // storyText 中直接嵌入的已登记图片同样记为“已用图片”，仍不视作采用了宿主 IMAGES 文档正文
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
      if (s.kind==='meeting') {
        const conflict=conflictFiles.some(f=>f.source_id===s.source_id && f.version===v.version);
        if (isAdopted || conflict || v===s.versions.at(-1)) {
          const gap=(ref,reason)=>adoptedGaps.push({kind:'meeting',id:s.source_id,version:v.version,path:ref,reason});
          const valid=(ref,digest)=>{
            if (ref && digest && fileDigest(resolveAuthorizedPath(paths.root,[paths.featureRoot],ref))===digest) return true;
            gap(ref,'会议原件缺失或摘要与登记不一致，请核对本版留存');
            return false;
          };
          const originalOk=valid(srcPath,v.original?.sha256);
          const rawOk=valid(readingPath,v.readable?.sha256);
          const proof=v.evidence;
          const draft=fileDigest(path.join(paths.featureRoot,v.dir,'corrections.json'));
          let usable=false;
          if (proof) {
            const intact=valid(evidencePath,proof.sha256);
            const sameRaw=proof.raw_sha256===v.readable?.sha256;
            if (!sameRaw) gap(readingPath,'更正不属于本版会议原文');
            const changed=designRead?.source_index?.sources.some(row=>
              row.path.split('#')[0]===evidencePath && normSha(row.sha256)!==proof.sha256);
            if (changed) gap(evidencePath,'登记更正与蓝图引用的版本不同，请核对所选原件');
            usable=originalOk && rawOk && sameRaw && intact && !changed;
          }
          meetings.push({id:s.source_id,version:v.version,adopted:isAdopted,conflict,
            originalPath:srcPath,rawPath:readingPath,evidencePath:usable ? evidencePath : null,
            adoptedCorrections:usable ? proof.adopted_corrections : [],
            draftChanged:Boolean(draft && draft!==proof?.corrections_sha256)});
        }
      }
      // 隶属于该文档/会议/IMAGES 版本的嵌套图片资产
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
  // 兜底：若蓝图直接引用了 `reqFiles` 中的图片叶子但未归入上述遍历（如共享去重 `source_id: null`），也确保纳入 `adoptedPrototypes`
  for (const f of reqFiles) {
    if (f?.role !== 'image' || !f?.path) continue;
    const parentAdopted = Boolean(f.source_id && f.version != null && adoptedDocKeys.has(`${f.source_id}@${f.version}`));
    recordProto(featRelOf(f.path), {
      owner: f.source_id ?? null, version: f.version ?? null, fallbackSha: f.sha256,
      absPath: path.join(paths.root, ...posix(f.path).split('/')),
      used: true, source: 'blueprint', imageOnly: !parentAdopted, dedupByPath: true,
    });
  }
  // 核明确排除但仍在正文或蓝图引用的图源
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

function saveBatchFile(root, dir, name, bytes) {
  const ref = suffix => resolveAuthorizedPath(root, [dir], path.join(dir, suffix));
  let target = ref(name);
  // 可读件的目录已固定版本。遇到人工改动时保留现场，不能在同层再放另一张同名异版图。
  if (name.startsWith('originals/') && fs.existsSync(target) && !fs.readFileSync(target).equals(bytes)) {
    target = ref(path.join(path.dirname(name), storedName(name, bytes)));
  }
  const rel = relDisplay(root, target);
  if (fs.existsSync(target)) {
    if (!fs.readFileSync(target).equals(bytes)) throw new MaterialError(rel + ' 已被修改，请选新批次，保留旧件');
  } else {
    fs.mkdirSync(path.dirname(target), { recursive: true });
    fs.writeFileSync(target, bytes, { flag: 'wx' });
  }
  return { path: rel, sha256: sha256Hex(bytes), bytes: bytes.length };
}

// 原件先落到真实版本路径，再据该路径生成可读稿。相邻图片同名换版也会改变引用它的稿件。
export function readBatch(root, dir, files, batch) {
  const { images, originals, items, missing } = batch;
  const save = (rel, buf) => saveBatchFile(root, dir, rel, buf);
  const refs = new Map();
  for (const file of files) {
    const { origin, bytes } = file;
    const stored = file.stored ?? save('originals/' + origin, bytes);
    const original = { ...stored, origin, kind: batch.mode, id: file.id };
    refs.set(origin, { original, bytes });
    originals.push(original);
  }
  for (const { bytes, stored, ...source } of files) {
    const { origin } = source;
    const ext = path.extname(origin).toLowerCase();
    if (IMG_EXTS.has(ext)) continue;
    const { original } = refs.get(origin);
    const item = { ...source, kind: batch.mode, original_path: original.path, original_sha256: original.sha256,
      original_bytes: original.bytes, readable_path: null, readable_sha256: null, readable_bytes: 0, assets: [] };
    items.push(item);
    try {
      let readable = original;
      const docx = ext === '.docx';
      if (docx || MD_EXTS.has(ext)) {
        const from = path.posix.dirname(origin);
        const keyOf = target => docx ? target : path.posix.join(from, target);
        // 读取者只会扫描登记正文的同层。先按原文找出真正引用的图，再确定这版的目录。
        const media = new Map();
        let text;
        if (docx) {
          const result = runDocxSvg(['--convert', path.resolve(root, original.path), '--asset-ref', '@media']);
          text = result.text;
          for (const [name, encoded] of Object.entries(result.media_base64)) {
            media.set('@media/' + name, { name, bytes: Buffer.from(encoded, 'base64'),
              origin: origin + '#' + name, id: item.id + '#' + name });
          }
        } else {
          text = new TextDecoder('utf8', { fatal: true, ignoreBOM: true }).decode(bytes);
          for (const line of text.split(/\r?\n/)) {
            for (const link of imageLinks(line).images) {
              if (!isLocalRef(link.path)) continue;
              const key = keyOf(link.path);
              const ref = refs.get(key);
              const suffix = path.posix.extname(key);
              if (!ref || !IMG_EXTS.has(suffix.toLowerCase())) continue;
              media.set(key, { name: derivedName(key) + suffix, bytes: ref.bytes, origin: key,
                id: ref.original.id, original_path: ref.original.path, sha256: ref.original.sha256 });
            }
          }
        }
        const version = docx || !media.size ? original.sha256 :
          sha256Hex(canonicalJson([original.sha256, ...Array.from(media, ([key, img]) => [key, img.sha256])]));
        const folder = 'readable/' + origin + '.' + version.slice(0, 16);
        const to = path.resolve(dir, folder);
        const assets = new Map();
        for (const { bytes: body, ...meta } of media.values()) {
          const asset = { ...meta, ...save(folder + '/' + meta.name, body), kind: batch.mode };
          assets.set(asset.path, asset);
        }
        const linked = relinkMd(text, target => {
          const key = keyOf(target);
          if (media.has(key)) return media.get(key).name;
          const ref = !docx && refs.get(key);
          return ref ? posix(path.relative(to, path.resolve(root, ref.original.path))) : null;
        });
        if (!linked.trim() || linked.includes('\0')) throw new MaterialError('没有可读正文');
        readable = save(folder + '/document.md', Buffer.from(linked));
        const delivered = fs.readFileSync(path.resolve(root, readable.path), 'utf8');
        // 复用目录时也要核宿主实际会看到的同层图，人工添加的文件留在原处。
        const extra = fs.readdirSync(to).filter(name => IMG_EXTS.has(path.extname(name).toLowerCase())
          && !assets.has(relDisplay(root, path.join(to, name))));
        if (extra.length) throw new MaterialError('本版目录含其他图片，请保留现场并更换批次：' + extra.join('、'));
        const gaps = [];
        for (const line of delivered.split(/\r?\n/)) {
          const links = imageLinks(line);
          gaps.push(...links.bad.map(b => b.text));
          for (const link of links.images) {
            if (link.external) continue;
            const file = link.path && path.resolve(to, link.path);
            const img = file && assets.get(relDisplay(root, file));
            if (!img || !img.bytes || fileDigest(file) !== img.sha256) gaps.push(link.target);
            else if (!item.assets.includes(img)) item.assets.push(img);
          }
        }
        images.push(...assets.values());
        if (gaps.length) item.error = '图片缺失或不可读：' + gaps.join('、');
      } else if (!isTextUtf8(bytes) || bytes.includes(0) || !bytes.toString('utf8').trim()) {
        throw new MaterialError('正文为空或不是可读 UTF-8 文件');
      }
      Object.assign(item, { readable_path: readable.path, readable_sha256: readable.sha256,
        readable_bytes: readable.bytes, status: item.error ? 'partial' : 'ok' });
    } catch (err) {
      item.status = 'unreadable';
      item.error = err.message;
    }
    if (item.error) missing.push({ kind: origin, status: item.status, reason: item.error });
  }
  // 独立交回未被正文引用的原图，保留为库存，不放到任何可读稿旁。
  const linked = new Set(images.map(img => img.origin));
  for (const ref of originals) {
    if (IMG_EXTS.has(path.extname(ref.origin).toLowerCase()) && !linked.has(ref.origin)) images.push(ref);
  }
  // 本地登记正文时宿主只自动附带这四种同层图。保留其他格式的原图，交读者逐件核可见性。
  if (batch.mode === 'local') {
    for (const item of items) {
      for (const asset of item.assets) {
        if (!/\.(?:png|jpe?g|webp)$/i.test(asset.path)) {
          missing.push({ kind: 'visual_input', path: asset.path, document: item.readable_path,
            reason: asset.path + ' 未由正文同层扫描送达。请核对本次已获准的可视原件，未核前只保留依赖该图的判断。' });
        }
      }
    }
  }
  const read = items.some(item => item.readable_path);
  const obtained = read || (!items.length && images.some(img => img.bytes));
  const status = obtained ? (missing.length ? 'partial' : 'complete') : 'unavailable';
  const reason = missing.some(row => row.status === 'failed') ? 'source_fetch_failed'
    : items.length ? 'source_unreadable' : 'source_empty';
  return { ...batch, status, ok: obtained, ...(!obtained && {
    reason, unlock_condition: missing.map(m => m.kind + ' ' + m.reason).join('、') || '请提供可读的原件。',
  }) };
}

export function acquire(source, destination, options = null) {
  const projectRoot = path.resolve(source?.projectRoot || '.');
  const rawDest = typeof destination === 'string' ? destination : destination?.dir;
  const allowedRoots = options?.allowedRoots ?? (typeof destination === 'object' ? destination?.allowedRoots : null) ?? [projectRoot];
  const destAbs = resolveAuthorizedPath(projectRoot, allowedRoots, rawDest);
  if (destAbs === projectRoot) throw new MaterialError('请指定工程内独立批次目录');
  const locator = String(source?.locator ?? source?.feature ?? '').trim();
  const feature = source?.feature === null ? null : String(source?.feature ?? locator).trim() || null;
  const requestedKind = String(source?.kind ?? 'auto').trim().toLowerCase();
  const explicitSourceDir = source?.sourceDir ? path.resolve(projectRoot, String(source.sourceDir)) : null;
  const isLocal = requestedKind === 'local'
    || Boolean(explicitSourceDir)
    || (requestedKind !== 'system' && !isSystemRequirement(locator));

  const acquiredAt = nowIso();
  fs.mkdirSync(destAbs, { recursive: true });
  const batch = { mode: isLocal ? 'local' : 'system', feature, resumable_feature: feature, locator, acquired_at: acquiredAt,
    destination: relDisplay(projectRoot, destAbs), items: [], images: [], originals: [], reviews: [],
    missing: [], remote_baseline: null };
  const files = [];
  if (isLocal) {
    const isExplicitLocalDir = Boolean(explicitSourceDir || locator.startsWith('local:'));
    const src = explicitSourceDir ?? (locator.startsWith('local:') ? path.resolve(projectRoot, locator.slice(6))
      : resolveProjectPaths(projectRoot, feature).inboxDir);
    const stat = fs.lstatSync(src, { throwIfNoEntry: false });
    if (stat?.isSymbolicLink()) throw new MaterialError('本地来源不允许符号链接：' + relDisplay(projectRoot, src));
    const paths = stat?.isFile() ? [src] : scanInbox(src, { destination: destAbs, filesOnly: true, excludeReviewDir: !isExplicitLocalDir }).sources;
    if (!paths.length) batch.missing.push({ kind: 'local_source',
      reason: (stat ? '没有材料：' : '来源不存在：') + relDisplay(projectRoot, src) });
    for (const file of paths) {
      const origin = stat?.isFile() ? path.basename(file) : posix(path.relative(src, file));
      try {
        files.push({ origin, id: 'local:' + origin, bytes: fs.readFileSync(file) });
      } catch (error) {
        batch.missing.push({ kind: origin, status: 'failed', reason: error.message });
      }
    }
    return readBatch(projectRoot, destAbs, files, batch);
  }

  // External system acquisition (strictly for explicit AR* / system requests)
  if (source?.allowNetwork === false) {
    return {
      ok: false, status: 'waiting', reason: 'network_disabled',
      unlock_condition: '当前取材调用禁止联网，无法访问外部需求系统；请提供本地材料或允许外部取材后重试。',
    };
  }
  const ticket = locator.replace(/^system:/i, '').trim();
  if (!isSystemRequirement(ticket)) {
    return {
      ok: false, status: 'waiting', reason: 'invalid_system_locator',
      unlock_condition: `外部需求系统单号必须以 AR 开头，当前收到 ${ticket || '（空）'}。`,
    };
  }
  const ext = extensionRoot(projectRoot);
  const storyJs = path.join(ext, 'devops', 'adapters', 'scripts', 'story.js');
  if (!fs.existsSync(storyJs)) {
    return {
      ok: false, status: 'waiting', reason: 'adapter_missing',
      unlock_condition: `目标仓缺少需求系统对接脚本 ${relDisplay(projectRoot, storyJs)}，请配置对接层后继续。`,
    };
  }
  const adapterDirRel = relDisplay(projectRoot, path.dirname(storyJs));
  // 凭据由目标渠道在获权进程内部自行解析，通用层不探测个人配置也不向命令传递密钥
  const remoteOut = fs.mkdtempSync(path.join(destAbs, 'remote-'));
  const run = spawnSync(process.execPath,
    [storyJs, 'fetch', ticket, '--project-root', projectRoot, '--batch-dir', remoteOut],
    { cwd: projectRoot, encoding: 'utf8', maxBuffer: 32 * 1024 * 1024, timeout: 120_000 });
  let receipt = null;
  try { receipt = JSON.parse(run.stdout); } catch { /* 解析失败不臆断缺凭据，也不回显原始 stderr 或绝对路径 */ }
  if (receipt?.reason === 'token_missing') {
    return {
      ok: false, status: 'waiting', reason: 'token_missing',
      unlock_condition: `需求系统 fetch 缺少访问凭据，请在 ${adapterDirRel} 完成环境授权配置后重试。`,
    };
  }
  if (['permission_denied', 'forbidden', 'unauthorized'].includes(receipt?.reason)) {
    return {
      ok: false, status: 'waiting', reason: 'permission_denied',
      unlock_condition: `当前凭据无权执行需求系统 fetch 操作，请核对目标单权限或 ${adapterDirRel} 的授权范围后重试。`,
    };
  }
  if (receipt?.reason === 'version_conflict' && receipt.remote_version
      && typeof receipt.remote_version.revision === 'string'
      && /^[a-f0-9]{64}$/.test(String(receipt.remote_version.sha256 ?? ''))) {
    return {
      ok: false, status: 'waiting', reason: 'version_conflict',
      remote_version: { revision: receipt.remote_version.revision, sha256: receipt.remote_version.sha256 },
      unlock_condition: '本单远端版本冲突，请核对渠道当前版本后继续。',
    };
  }
  if (receipt?.mode !== 'fetch' || receipt.reqNo !== ticket || !Array.isArray(receipt.items)
      || receipt.out !== remoteOut || (run.status !== 0 && !receipt.failed)) {
    return {
      ok: false, status: 'waiting', reason: 'source_fetch_failed',
      unlock_condition: `需求系统 fetch 未返回完整批次回件，请核对 ${adapterDirRel} 对 fetch --batch-dir 的实现、单号与对接状态后重试。`,
    };
  }
  const { reviews, missing } = batch;
  const paths = resolveProjectPaths(projectRoot, ticket);
  const safeRemoteReason = (row, fallback) => {
    const raw = String(row?.note ?? fallback ?? '').trim();
    if (!raw || /[A-Za-z]:\\|\/Users\/|\/home\/|Bearer\s|token|secret|password|authorization/i.test(raw)) return fallback;
    return raw.length <= 160 ? raw : `${raw.slice(0, 157)}...`;
  };
  for (const row of receipt.items) {
    const { role, name, status, saved, sha256 } = row;
    if (!name || path.basename(name) !== name || name === '..') throw new MaterialError('请渠道提供批次内的原件名');
    if (status === 'absent' || status === 'failed') {
      if (role || status === 'failed') missing.push({ kind: role || name, reason: safeRemoteReason(row, status), status });
      continue;
    }
    if (!['fetched', 'same'].includes(status) || !saved || !row.ticket || !/^[a-f0-9]{64}$/.test(sha256)) {
      throw new MaterialError('取材回件缺少可核的状态、单号、文件或摘要');
    }
    const base = status === 'same' ? paths.featureRoot : remoteOut;
    const file = resolveAuthorizedPath(projectRoot, [base], path.resolve(base, saved));
    resolveAuthorizedPath(projectRoot, [projectRoot], file);
    const bytes = fs.statSync(file, { throwIfNoEntry: false })?.isFile() ? fs.readFileSync(file) : null;
    if (!bytes || sha256Hex(bytes) !== sha256) {
      missing.push({ kind: role || name, status: 'failed', reason: name + ' 与本次渠道摘要不一致，须重新取得原件' });
      continue;
    }
    const stored = status === 'same' ? saveBatchFile(projectRoot, destAbs, 'originals/' + name, bytes)
      : { path: relDisplay(projectRoot, file), sha256, bytes: bytes.length };
    if (row.review) {
      reviews.push({ origin: name, ...stored, ticket: row.ticket });
      continue;
    }
    if (!SYS_ROLES.has(role) || row.ticket !== ({ AR: ticket, SR: receipt.parentNo, RR: receipt.rrNo })[role]) {
      throw new MaterialError('正文与本次需求系统关联单不符：' + name);
    }
    const revision = typeof row.revision === 'string' ? row.revision.trim() || null : null;
    files.push({ origin: name, bytes, stored, id: 'system:' + role + ':' + row.ticket, role, ticket: row.ticket,
      title: row.title, revision, authority: row.authority, source_kind: row.source_kind || role, reused: status === 'same' });
    if (role === 'AR' && revision && bytes.length) {
      if (receipt.remote_attachments_complete === true) {
        const normalizedAtts = normalizeRemoteAttachments(receipt.remote_attachments);
        const compositeSha = normalizedAtts ? computeRemoteBaselineSha256(sha256, normalizedAtts) : null;
        if (compositeSha) {
          batch.remote_baseline = { revision, sha256: compositeSha };
          batch.remote_attachments = normalizedAtts;
        } else {
          batch.baseline_gap = '远端受管附件清单格式异常，不具备覆盖基线';
        }
      } else {
        batch.baseline_gap = '本次仅取得正文但未确认远端受管附件范围，不具备覆盖基线';
      }
    }
  }
  if (!batch.remote_baseline && !batch.baseline_gap) batch.baseline_gap = '本次未取得可核的本单远端正文和版本，不具备覆盖依据';
  const result = readBatch(projectRoot, destAbs, files, { ...batch, fetched_at: receipt.fetchedAt,
    parent_no: receipt.parentNo, rr_no: receipt.rrNo });
  if (options?.saveBatchReceipt && result.ok) {
    const receiptAbs = resolveAuthorizedPath(projectRoot, [destAbs], path.join(destAbs, '.batch-receipt.json'));
    const batchReceipt = {
      schema: 1,
      mode: 'system',
      reqNo: ticket,
      parentNo: receipt.parentNo ?? null,
      rrNo: receipt.rrNo ?? null,
      fetchedAt: receipt.fetchedAt ?? acquiredAt,
      acquired_at: acquiredAt,
      remote_baseline: result.remote_baseline ?? null,
      remote_attachments: result.remote_attachments ?? null,
      baseline_gap: result.baseline_gap ?? null,
      items: (result.items ?? []).map(it => ({
        origin: it.origin,
        role: it.role ?? null,
        ticket: it.ticket ?? null,
        title: it.title ?? null,
        revision: it.revision ?? null,
        authority: it.authority ?? null,
        source_kind: it.source_kind ?? null,
        original_path: it.original_path,
        original_sha256: it.original_sha256,
        readable_path: it.readable_path,
        readable_sha256: it.readable_sha256,
      })),
      reviews: (result.reviews ?? []).map(rv => ({
        origin: rv.origin,
        path: rv.path,
        sha256: rv.sha256,
        ticket: rv.ticket ?? null,
        review: true,
      })),
    };
    atomicWriteJson(receiptAbs, batchReceipt, { root: projectRoot, allowedRoots: [destAbs] });
    result.batch_receipt_path = relDisplay(projectRoot, receiptAbs);
  }
  return result;
}
