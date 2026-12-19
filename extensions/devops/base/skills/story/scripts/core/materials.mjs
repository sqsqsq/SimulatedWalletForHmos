/** Unified materials owner: acquire(source, destination), imports, materials.json (schema 1), image notes, retire & Maison materialization. */
import * as crypto from 'node:crypto';
import * as fs from 'node:fs';
import * as os from 'node:os';
import * as path from 'node:path';
import { execFileSync, spawnSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import { loadNative, readBlueprint, sourcesIdentity } from '../../../../hooks/shared/framework-access.mjs';
import { knowledgeRegistrations } from '../../../../hooks/shared/knowledge.mjs';
import {
  atomicWriteJson, canonicalJson, extensionRoot, featureRoot as resolveFeatureRoot,
  readJsonOrNull, readTextOrNull, relDisplay, resolveAuthorizedPath, resolveProjectPaths, sha256Hex,
} from '../../../../hooks/shared/paths.mjs';
import { imagesIn } from './figures.mjs';
import { markdownLinks, markdownTarget } from './story-check.mjs';
import { appendixChapter, materialSubsectionName, normalizeHeading, parseDocument, subsectionSpan } from './story-doc.mjs';

const DOCX_SVG = path.join(path.dirname(fileURLToPath(import.meta.url)), 'docx-svg.py');
const CLASSES = ['RR', 'SR', 'AR', 'UX', 'IMAGES', 'MEETING'];
const SYS_ROLES = new Set(['RR', 'SR', 'AR']);
const IMG_EXTS = new Set(['.png', '.jpg', '.jpeg', '.webp', '.bmp']);
const DIRECT = { 'RR/prd.md': 'RR', 'SR/design.md': 'SR', 'AR/design.md': 'AR' };
const DRAFT_CLS = { 'RR/prd.md': 'RR', 'SR/design.md': 'SR', 'AR/design.md': 'AR', 'AR/story-src/upstream.md': 'AR', 'assets/ux/README.md': 'UX' };
const GEN_MARK = '<!-- 本文件由 story-cli import 按收件箱与已取得的系统材料生成；直接改了它，导入时登记为直接原文、不再覆盖 -->';

export class MaterialError extends Error {}

const posix = p => String(p ?? '').split(path.sep).join('/');
const nowIso = () => new Date().toISOString().replace(/\.\d{3}Z$/, 'Z');
const safeLabel = t => (String(t).replace(/[\\/:*?"<>|\s]+/g, '-').replace(/^[.-]+|[.-]+$/g, '').slice(0, 60).replace(/^[.-]+|[.-]+$/g, '') || '材料');
const storedName = (n, b) => { const e = path.posix.extname(n).toLowerCase(); return `${path.posix.basename(n, e)}.${sha256Hex(b).slice(0, 16)}${e}`; };
const keptPath = (k, b) => { const d = path.posix.dirname(k); return ['.backups/local/inbox', ...(d === '.' ? [] : [d]), storedName(path.posix.basename(k), b)].join('/'); };
const derivedName = k => `${path.posix.basename(k, path.posix.extname(k))}.${sha256Hex(k).slice(0, 16)}`;
const readPath = (c, l, v, ext = '.md') => `.backups/local/${c}/${l}-v${v}${ext}`;
const isLocalRef = t => Boolean(t) && !/^[a-z][a-z0-9+.-]*:/i.test(t) && !t.startsWith('#') && !t.startsWith('/');
const fileDigest = p => (fs.existsSync(p) && fs.statSync(p).isFile() ? sha256Hex(fs.readFileSync(p)) : null);
const isTextUtf8 = b => { try { new TextDecoder('utf-8', { fatal: true }).decode(b); return true; } catch { return false; } };

const isSystemRequirement = id => /^AR/i.test(String(id ?? '').trim());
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
  const out = JSON.parse(execFileSync(py, [DOCX_SVG, ...args], { encoding: 'utf-8', maxBuffer: 32 * 1024 * 1024 }).trim());
  if (!out.ok) throw new MaterialError(out.error || 'docx-svg 失败');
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

function scanInbox(inbox) {
  if (!fs.existsSync(inbox)) return { sources: [], receipts: {}, classify: {} };
  const receipts = {};
  const walk = (dir) => fs.readdirSync(dir, { withFileTypes: true }).sort((a, b) => a.name.localeCompare(b.name)).flatMap((e) => {
    if (e.isSymbolicLink()) throw new MaterialError(`收件箱不允许符号链接：${posix(path.relative(inbox, path.join(dir, e.name)))}`);
    const full = path.join(dir, e.name);
    if (e.isDirectory()) return (dir === inbox && e.name === 'review') ? [] : walk(full);
    if (!e.isFile()) return [];
    if (e.name === '.receipt.json') {
      const relDir = posix(path.relative(inbox, dir)) || '.';
      let d; try { d = JSON.parse(fs.readFileSync(full, 'utf-8').replace(/^\uFEFF/, '')); } catch (err) { throw new MaterialError(`inbox/${relDir}/.receipt.json 非法 JSON（${err.message}）`); }
      for (const it of d?.items ?? []) {
        if (it?.status === 'fetched' && SYS_ROLES.has(it?.role) && it?.ticket && it?.name) {
          receipts[relDir === '.' ? String(it.name) : `${relDir}/${it.name}`] = { ...it, batch: relDir, reqNo: d.reqNo, parentNo: d.parentNo, rrNo: d.rrNo, fetchedAt: d.fetchedAt };
        }
      }
      return [];
    }
    return (!e.name.startsWith('.') && !e.name.startsWith('~$') && e.name.toLowerCase() !== 'readme.md') ? [full] : [];
  });
  const sources = walk(inbox), cFile = path.join(inbox, '.classify.json');
  let classify = {};
  if (fs.existsSync(cFile)) {
    try { classify = JSON.parse(fs.readFileSync(cFile, 'utf-8').replace(/^\uFEFF/, '')); } catch (err) { throw new MaterialError(`inbox/.classify.json 非法 JSON（${err.message}）`); }
    if (!classify || typeof classify !== 'object' || Array.isArray(classify)) throw new MaterialError('inbox/.classify.json 必须是 JSON 对象');
  }
  return { sources, receipts, classify };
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

function saveMeetingVersion(featureDir, srcPath, key) {
  const blob = fs.readFileSync(srcPath), sha = sha256Hex(blob);
  const folderRel = `AR/story-src/meetings/${derivedName(key)}/${sha.slice(0, 8)}`, folder = path.join(featureDir, ...folderRel.split('/'));
  const metaPath = path.join(folder, 'source.json');
  if (fs.existsSync(metaPath)) {
    const meta = JSON.parse(fs.readFileSync(metaPath, 'utf-8'));
    if (meta.sha256 !== sha) throw new MaterialError(`会议版本目录 ${folderRel} 已被不同字节占用`);
    return { folderRel, sha, rawRel: `${folderRel}/raw.md`, rawSha: meta.text_sha256, origRel: `${folderRel}/original.docx`, assets: meta.assets ?? [], reused: true };
  }
  const res = runDocxSvg(['--convert', srcPath, '--asset-ref', 'media']), text = res.text.endsWith('\n') ? res.text : `${res.text}\n`;
  fs.mkdirSync(folder, { recursive: true });
  fs.writeFileSync(path.join(folder, 'original.docx'), blob);
  const assets = Object.entries(res.media_base64 ?? {}).map(([name, b64]) => {
    const data = Buffer.from(b64, 'base64'), mdir = path.join(folder, 'media');
    fs.mkdirSync(mdir, { recursive: true });
    fs.writeFileSync(path.join(mdir, name), data);
    return { path: `${folderRel}/media/${name}`, sha256: sha256Hex(data), role: 'image' };
  });
  const rawSha = sha256Hex(text);
  fs.writeFileSync(path.join(folder, 'raw.md'), text, 'utf-8');
  fs.writeFileSync(metaPath, `${JSON.stringify({ file: path.basename(srcPath), inbox_path: key, sha256: sha, text_sha256: rawSha, assets, acquired_at: nowIso() }, null, 2)}\n`, 'utf-8');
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
  const written = [], held = [];
  for (const [tgt, list] of [...groups.entries()].sort((a, b) => a[0].localeCompare(b[0]))) {
    list.sort((a, b) => a.sort.localeCompare(b.sort));
    const text = `${[GEN_MARK, '', ...list.flatMap(x => [`## ${x.title}`, '', demote(x.body.trim(), 2), ''])].join('\n').trimEnd()}\n`;
    const buf = Buffer.from(text, 'utf-8'), sha = sha256Hex(buf), comps = list.map(x => x.comp);
    const prevList = manifest.drafts[tgt]?.versions ?? [], last = prevList.at(-1) ?? null, tPath = path.join(featureDir, ...tgt.split('/')), have = fileDigest(tPath);
    if (have && have !== sha && have !== last?.current_sha256) { held.push(tgt); continue; }
    if (have !== sha) { fs.mkdirSync(path.dirname(tPath), { recursive: true }); fs.writeFileSync(tPath, buf); written.push(tgt); }
    if (last && last.current_sha256 === sha && canonicalJson(last.components) === canonicalJson(comps)) continue;
    const ver = (last?.version ?? 0) + 1, stable = readPath(DRAFT_CLS[tgt], `${safeLabel(path.posix.basename(tgt, '.md'))}-聚合`, ver);
    const proj = Buffer.from(reroot(text, path.posix.dirname(tgt), path.posix.dirname(stable)), 'utf-8');
    writeOnce(featureDir, stable, proj);
    manifest.drafts[tgt] = { versions: [...prevList, { version: ver, current_sha256: sha, readable: { path: stable, sha256: sha256Hex(proj) }, components: comps, generated_at: nowIso() }] };
    for (const it of manifest.items) if (comps.includes(`${it.id}@${it.version}`)) it.adopted = { ...(it.adopted ?? {}), draft: tgt, stable_draft: stable, stable_sha256: sha256Hex(proj) };
  }
  return { written, held };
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

export function importSources(projectRoot, feature, { featureDir: explicitDir = null } = {}) {
  const featureDir = explicitDir ? path.resolve(explicitDir) : resolveFeatureRoot(projectRoot, feature);
  const manifest = readMaterialManifest(featureDir) ?? { schema: 1, feature, digest: null, items: [], drafts: {}, notes: {} };
  const inbox = path.join(featureDir, 'inbox'), { sources, receipts, classify } = scanInbox(inbox);
  const problems = [], keyMap = new Map();
  for (const full of sources) {
    const key = posix(path.relative(inbox, full)), ext = path.extname(full).toLowerCase();
    keyMap.set(key, full);
    const cls = receipts[key]?.role ?? (CLASSES.includes(classify[key]) ? classify[key] : null);
    if (ext !== '.docx' && !IMG_EXTS.has(ext) && !isTextUtf8(fs.readFileSync(full))) problems.push(`「${key}」不是可读 UTF-8 文本、.docx 或图片`);
    if (key in receipts) continue;
    if (!classify[key]) problems.push(`「${key}」未在 inbox/.classify.json 归类（${CLASSES.join('/')}）`);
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
    if (prev && prev.class !== cls) problems.push(`「${key}」已作为 ${prev.class} 导入（${prev.id}），不可直接改归为 ${cls}`);
    if (cls !== 'MEETING' && MD_EXTS.has(path.extname(full).toLowerCase())) problems.push(...missingMdImageProblems(key, full, keyMap, manifest.items));
  }
  if (problems.length) throw new MaterialError(problems.join('\n'));

  const destByInboxKey = new Map();
  for (const it of manifest.items) {
    const ik = it.source?.inbox_path;
    const dst = it.reading?.path ?? it.assets?.[0]?.path ?? it.source?.path ?? null;
    if (ik && dst) destByInboxKey.set(ik, dst);
  }
  const planned = new Map(), imported = [], reused = [], meetings = [], mdEntries = [];
  for (const [key, full] of [...keyMap.entries()].sort((a, b) => a[0].localeCompare(b[0]))) {
    const ext = path.extname(full).toLowerCase(), r = receipts[key], cls = r?.role ?? classify[key];
    if (cls === 'MEETING') {
      const m = saveMeetingVersion(featureDir, full, key), sid = `meeting:${key}`, cur = manifest.items.find(it => it.id === sid);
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
      reused.push({ file: key, id: sid, version: cur.version }); continue;
    }
    const ver = (cur?.version ?? 0) + 1, hereDir = `.backups/local/${cls}`, assets = [];
    let origRel = keptPath(key, blob), readingObj = null;
    if (IMG_EXTS.has(ext)) {
      origRel = `assets/ux/${storedName(path.basename(full), blob)}`;
      writeOnce(featureDir, origRel, blob);
      assets.push({ path: origRel, sha256: origSha, role: 'image' });
    } else if (ext === '.docx') {
      const converted = runDocxSvg(['--convert', full, '--asset-ref', '@media']), folder = `assets/${derivedName(r ? label : key)}`, mNames = {};
      for (const [mName, b64] of Object.entries(converted.media_base64 ?? {})) {
        const mBuf = Buffer.from(b64, 'base64'), mRel = `${folder}/${storedName(mName, mBuf)}`;
        writeOnce(featureDir, mRel, mBuf); assets.push({ path: mRel, sha256: sha256Hex(mBuf), role: 'image' }); mNames[mName] = mRel;
      }
      if (cls === 'IMAGES' && !assets.length) throw new MaterialError(`「${key}」归为 IMAGES（只抽图）但文档内没有图片`);
      writeOnce(featureDir, origRel, blob);
      if (cls !== 'IMAGES') {
        let md = relinkMd(converted.text, p => (p.startsWith('@media/') && mNames[p.slice(7)] ? path.posix.relative(hereDir, mNames[p.slice(7)]) : null));
        const rRel = readPath(cls, label, ver, '.md'), rBuf = Buffer.from(md.endsWith('\n') ? md : `${md}\n`, 'utf-8');
        writeOnce(featureDir, rRel, rBuf); readingObj = { path: rRel, sha256: sha256Hex(rBuf) };
      }
    } else {
      writeOnce(featureDir, origRel, blob);
      const rRel = readPath(cls, label, ver, ext || '.md');
      writeOnce(featureDir, rRel, blob); readingObj = { path: rRel, sha256: origSha };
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
    if (!mdChanged.has(m.key)) { reused.push({ file: m.key, id: m.sid, version: m.cur.version }); continue; }
    const ver = (m.cur?.version ?? 0) + 1, origRel = keptPath(m.key, m.blob);
    writeOnce(featureDir, origRel, m.blob);
    const { rRel, rBuf } = renderMdBuf(m), rSha = sha256Hex(rBuf);
    writeOnce(featureDir, rRel, rBuf);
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
    writeOnce(featureDir, readRel, buf);
    manifest.items = [...manifest.items.filter(it => it.id !== id), { id, kind: 'direct', class: cls, label, version: ver, dir: `${label}-v${ver}`, sha256: sha, acquired_at: nowIso(), source: { path: rel, direct_path: rel, sha256: sha }, reading: { path: readRel, sha256: sha }, assets: [], history: cur ? [...(cur.history ?? []), { ...cur, history: undefined }] : [] }];
    direct.push(rel);
  }
  const { written: drafts, held } = writeCombinedDrafts(featureDir, manifest);
  manifest.items.sort((a, b) => a.id.localeCompare(b.id));
  const digestRows = manifest.items.filter(it => it.kind !== 'answer').map(it => (it.kind === 'meeting' ? [it.id, it.source?.sha256] : [it.id, it.source?.sha256, it.reading?.sha256 ?? null, (it.assets ?? []).map(a => a.sha256).sort()])).sort((a, b) => String(a[0]).localeCompare(String(b[0])));
  manifest.digest = `sha256:${sha256Hex(canonicalJson(digestRows)).slice(0, 16)}`;
  atomicWriteJson(path.join(featureDir, 'AR', 'story-src', 'materials.json'), manifest);
  const materialBasis = computeMaterialBasisFromDoc(manifest);
  const inventoryPath = `${posix(path.relative(path.resolve(projectRoot), featureDir))}/AR/story-src/.material-gaps.json`;
  return { ok: true, feature, digest: manifest.digest, material_basis: materialBasis, inventory_path: inventoryPath, imported, reused, meetings, drafts, held, direct };
}

export function previewSource(filePath) {
  const full = path.resolve(filePath);
  if (!fs.existsSync(full) || !fs.statSync(full).isFile()) throw new MaterialError(`「${filePath}」不存在`);
  return path.extname(full).toLowerCase() === '.docx' ? runDocxSvg(['--preview', full])
    : { ok: true, file: path.basename(full), kind: 'text', text: fs.readFileSync(full, 'utf-8'), images: [] };
}

export function retireSource(projectRoot, feature, key, { featureDir: explicitDir = null } = {}) {
  const featureDir = explicitDir ? path.resolve(explicitDir) : resolveFeatureRoot(projectRoot, feature), inbox = path.join(featureDir, 'inbox');
  if (!key || key !== path.posix.normalize(key) || key.includes('\\') || key.startsWith('/') || key.startsWith('..')) throw new MaterialError(`--retire「${key}」请写相对 inbox 的 POSIX 路径`);
  const src = path.join(inbox, ...key.split('/'));
  if (!fs.existsSync(src) || !fs.statSync(src).isFile()) throw new MaterialError(`--retire：inbox 中找不到「${key}」`);
  const blob = fs.readFileSync(src), backupRel = keptPath(key, blob), dest = path.join(featureDir, ...backupRel.split('/'));
  if (fs.existsSync(dest)) {
    if (!fs.readFileSync(dest).equals(blob)) throw new MaterialError(`--retire：${backupRel} 已存在且内容不同`);
    fs.unlinkSync(src);
  } else { fs.mkdirSync(path.dirname(dest), { recursive: true }); fs.renameSync(src, dest); }
  const cFile = path.join(inbox, '.classify.json');
  let removed = false;
  if (fs.existsSync(cFile)) {
    const c = JSON.parse(fs.readFileSync(cFile, 'utf-8').replace(/^\uFEFF/, ''));
    if (key in c) { delete c[key]; fs.writeFileSync(cFile, `${JSON.stringify(c, null, 2)}\n`, 'utf-8'); removed = true; }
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

const MEETING_CITE_RE = /(?:([^\s`'"()（），,;；\[\]:：]+\.md)\s*[:：]\s*|(raw|evidence)(?:\.md)?\s*[:：]?\s*)(?:L|l)(\d+)(?:\s*[-–—~]\s*(?:L|l)?(\d+))?/g;
const escRe = s => String(s).replace(/[.*+?^${}()|[\]\\]/g, '\\$&');

function collectPendingMeetings(paths, activeItems) {
  const meetings = activeItems.filter(i => String(i?.class ?? '').toUpperCase() === 'MEETING');
  if (!meetings.length) return [];
  const docPath = path.join(paths.srcDir, 'doc-refresh.md');
  const sections = [];
  let cur = null;
  for (const line of (fs.existsSync(docPath) ? fs.readFileSync(docPath, 'utf8') : '').replace(/^\uFEFF/, '').split(/\r?\n/)) {
    if (/^###\s+\S/.test(line.trim())) { cur = { heading: line.trim(), lines: [] }; sections.push(cur); }
    else if (cur) cur.lines.push(line);
  }
  const countLines = (abs) => {
    if (!abs || !fs.existsSync(abs) || !fs.statSync(abs).isFile()) return 0;
    const raw = fs.readFileSync(abs, 'utf8').replace(/\n$/, '');
    return raw.length ? raw.split(/\r?\n/).length : 0;
  };
  const featPrefix = paths.featureRel ? `${posix(paths.featureRel)}/` : '';
  const normDocRel = p => {
    const clean = posix(String(p ?? '').trim()).replace(/^\.\//, '');
    return featPrefix && clean.startsWith(featPrefix) ? clean.slice(featPrefix.length) : clean;
  };

  // 构建所有会议版本（含历史版本）的精确识别令牌，避免跨会议、跨版本借用行号出处
  const allSources = [];
  const pathToSource = new Map();
  const seenSourceKeys = new Set();
  for (const it of meetings) {
    for (const h of [...(it.history ?? []), it]) {
      const ver = h.version ?? it.version;
      const key = `${it.id}@v${ver}`;
      if (seenSourceKeys.has(key)) continue;
      seenSourceKeys.add(key);
      const readingPath = h.reading?.path ? normDocRel(h.reading.path) : null;
      const evidencePath = h.evidence?.path ? normDocRel(h.evidence.path) : null;
      const src = {
        key,
        readingPath,
        evidencePath,
        refRe: new RegExp(`(?<![A-Za-z0-9_.:-])${escRe(key)}(?![0-9A-Za-z_.-])`, 'g'),
        readRe: readingPath ? new RegExp(`(?<![A-Za-z0-9_./-])${escRe(readingPath)}(?![0-9A-Za-z_./-])`, 'g') : null,
        evRe: evidencePath ? new RegExp(`(?<![A-Za-z0-9_./-])${escRe(evidencePath)}(?![0-9A-Za-z_./-])`, 'g') : null,
      };
      allSources.push(src);
      if (readingPath) pathToSource.set(readingPath, { key, isEvidence: false });
      if (evidencePath) pathToSource.set(evidencePath, { key, isEvidence: true });
    }
  }
  const findLineRefs = (line) => {
    const hits = [];
    for (const src of allSources) {
      for (const re of [src.refRe, src.readRe, src.evRe]) {
        if (!re) continue;
        re.lastIndex = 0;
        let m;
        while ((m = re.exec(line))) hits.push({ key: src.key, index: m.index, end: m.index + m[0].length });
      }
    }
    hits.sort((a, b) => a.index - b.index || b.end - a.end);
    return hits;
  };

  // 逐节解析每条行号出处绑定到的唯一会议版本：
  // 1) 显式路径（<path.md>:L..）只绑定到该路径对应的会议版本；
  // 2) 简写（raw/evidence L..）优先绑定同行前邻唯一来源（或同行唯一来源）；
  // 3) 若同行未指名来源，仅在整节仅涉及单一会议版本时绑定该唯一来源，多源同节禁止借证。
  const parsedSections = sections.map((sec) => {
    const nonEmptyCount = sec.lines.filter(l => l.trim()).length;
    const lineInfos = sec.lines.map(line => ({ line, refs: findLineRefs(line) }));
    const mentioned = new Set(lineInfos.flatMap(li => li.refs.map(r => r.key)));
    const spansByKey = new Map();
    const pushSpan = (key, span) => {
      if (!spansByKey.has(key)) spansByKey.set(key, []);
      spansByKey.get(key).push(span);
    };
    const soleSectionKey = mentioned.size === 1 ? [...mentioned][0] : null;
    for (const { line, refs } of lineInfos) {
      const lineKeys = [...new Set(refs.map(r => r.key))];
      let prevSpanEnd = 0;
      MEETING_CITE_RE.lastIndex = 0;
      let m;
      while ((m = MEETING_CITE_RE.exec(line))) {
        const rawPath = m[1] ? normDocRel(m[1]) : null;
        const bareWord = m[2] ? m[2].toLowerCase() : null;
        const isBareName = !rawPath || (!rawPath.includes('/') && (rawPath.toLowerCase() === 'raw.md' || rawPath.toLowerCase() === 'evidence.md'));
        const s = Number(m[3]), e = m[4] !== undefined ? Number(m[4]) : s;
        let targetKey = null, isEvidence = false;
        if (!isBareName) {
          const hit = pathToSource.get(rawPath);
          if (hit) { targetKey = hit.key; isEvidence = hit.isEvidence; }
        } else {
          isEvidence = (bareWord ?? rawPath ?? '').toLowerCase().startsWith('evidence');
          const beforeKeys = [...new Set(refs.filter(r => r.index >= prevSpanEnd && r.end <= m.index).map(r => r.key))];
          if (beforeKeys.length === 1) targetKey = beforeKeys[0];
          else if (beforeKeys.length === 0 && lineKeys.length === 1) targetKey = lineKeys[0];
          else if (lineKeys.length === 0 && soleSectionKey) targetKey = soleSectionKey;
        }
        prevSpanEnd = m.index + m[0].length;
        if (targetKey) pushSpan(targetKey, { s, e, hasEnd: m[4] !== undefined, isEvidence });
      }
    }
    return { heading: sec.heading, nonEmptyCount, mentioned, spansByKey };
  });

  const pending = [];
  for (const it of meetings) {
    const stableRef = `${it.id}@v${it.version}`;
    const readingPath = it.reading?.path ?? null, evidencePath = it.evidence?.path ?? null;
    const rawAbs = readingPath ? path.join(paths.featureRoot, ...posix(readingPath).split('/')) : null;
    const evAbs = evidencePath ? path.join(paths.featureRoot, ...posix(evidencePath).split('/')) : null;
    const maxLine = countLines(rawAbs);
    const evMaxLine = countLines(evAbs);
    const checkEvidenceIntegrity = () => {
      if (!evidencePath || !evAbs || !fs.existsSync(evAbs) || !fs.statSync(evAbs).isFile()) {
        return `${stableRef} 尚未通过 --meeting-corrections 登记有效 evidence.md`;
      }
      if (it.evidence?.sha256 && sha256Hex(fs.readFileSync(evAbs)) !== it.evidence.sha256) {
        return `${evidencePath} 盘面内容与 materials.json 登记摘要不符（禁止绕过 --meeting-corrections 手改 evidence.md）`;
      }
      if (it.evidence?.raw_sha256 && rawAbs && fs.existsSync(rawAbs) && sha256Hex(fs.readFileSync(rawAbs)) !== it.evidence.raw_sha256) {
        return `${readingPath} 已变更，与 ${evidencePath} 登记的 raw_sha256 不符，须重新执行 --meeting-corrections`;
      }
      return null;
    };
    let covered = false, issueReason = maxLine < 1 ? `会议原件 ${readingPath ?? stableRef} 缺失或为空，无法校验行界` : null;
    if (maxLine >= 1) {
      for (const sec of parsedSections) {
        if (!sec.mentioned.has(stableRef)) continue;
        if (sec.nonEmptyCount < 2) {
          issueReason = `话题「${sec.heading}」仅提及 ${stableRef}，缺少按读会协议写清的判断或排除内容`;
          continue;
        }
        const boundSpans = sec.spansByKey.get(stableRef) ?? [];
        if (!boundSpans.length) {
          issueReason = `话题「${sec.heading}」提及 ${stableRef} 但缺少绑定到该会议原件的行号出处（同话题多源须逐项写清各自出处，不能借用其他会议行号）`;
          continue;
        }
        const bad = boundSpans.find(sp => {
          if (sp.isEvidence) {
            const evErr = checkEvidenceIntegrity();
            if (evErr) { issueReason = `话题「${sec.heading}」引用的 evidence 无效：${evErr}`; return true; }
            if (!Number.isInteger(sp.s) || !Number.isInteger(sp.e) || sp.s < 1 || sp.e < sp.s || sp.e > evMaxLine) {
              issueReason = `话题「${sec.heading}」引用的 evidence 行界 L${sp.s}${sp.hasEnd ? `-L${sp.e}` : ''} 超出 ${evidencePath} 实际行数（1..${evMaxLine}）`;
              return true;
            }
            return false;
          }
          if (!Number.isInteger(sp.s) || !Number.isInteger(sp.e) || sp.s < 1 || sp.e < sp.s || sp.e > maxLine) { issueReason = `话题「${sec.heading}」引用的行界 L${sp.s}${sp.hasEnd ? `-L${sp.e}` : ''} 超出 ${readingPath} 实际行数（1..${maxLine}）`; return true; }
          return false;
        });
        if (!bad) { covered = true; break; }
      }
    }
    if (!covered) {
      pending.push({
        id: it.id, class: it.class, version: it.version, stable_ref: stableRef,
        source_path: it.source?.path ?? null, reading_path: readingPath, evidence_path: evidencePath,
        change: it.version > 1 ? 'replaced_meeting' : 'added_meeting', ...(issueReason ? { reason: issueReason } : {}),
      });
    }
  }
  return pending;
}

function checkMaterializationFreshness(paths, manifest) {
  if (!fs.existsSync(paths.materializationPath)) return { status: 'missing', stale: [], error: null };
  let doc;
  try { doc = JSON.parse(fs.readFileSync(paths.materializationPath, 'utf8').replace(/^\uFEFF/, '')); }
  catch (e) { return { status: 'corrupt', stale: [], error: `requirement-source-materialization.json 解析失败：${e?.message ?? e}` }; }
  if (!doc || typeof doc !== 'object' || !Array.isArray(doc.items)) return { status: 'corrupt', stale: [], error: 'requirement-source-materialization.json 缺少合法 items 数组' };

  const { byPath } = registeredLookup(manifest);
  const currentBySid = new Map(), historyShas = new Map();
  const shasOf = (h) => new Set([h.sha256, h.evidence?.sha256, h.reading?.sha256, h.source?.sha256, ...(h.assets ?? []).map(a => a.sha256)].filter(Boolean));
  for (const it of manifest.items ?? []) {
    if (it?.kind === 'answer') continue;
    currentBySid.set(it.id, { version: it.version, shas: shasOf(it) });
    for (const h of [...(it.history ?? []), it]) historyShas.set(`${it.id}@v${h.version ?? it.version}`, shasOf(h));
  }
  for (const [dp, d] of Object.entries(manifest.drafts ?? {})) {
    const sid = `draft:${dp}`, versions = Array.isArray(d?.versions) ? d.versions : [];
    for (const v of versions) historyShas.set(`${sid}@v${v.version}`, new Set([v.current_sha256, v.readable?.sha256].filter(Boolean)));
    const last = versions.at(-1);
    if (last) currentBySid.set(sid, { version: last.version, shas: historyShas.get(`${sid}@v${last.version}`) });
  }
  const featRel = posix(path.relative(path.resolve(paths.root), path.resolve(paths.featureRoot)));
  const stale = [];
  for (const item of doc.items) {
    const itemSha = String(item?.source_sha256 ?? '').replace(/^sha256:/, '').trim() || null;
    const m = /^(.+)@v(\d+)$/.exec(String(item?.provenance?.source_revision ?? '').trim());
    let sid = m ? m[1] : null, ver = m ? Number(m[2]) : null;
    if (!sid && item?.source_ref) {
      const head = String(item.source_ref).replace(/\\/g, '/').split('#')[0];
      const rec = byPath.get(head.startsWith(`${featRel}/`) ? head.slice(featRel.length + 1) : head);
      if (rec?.source_id && rec?.version) { sid = rec.source_id; ver = rec.version; }
    }
    if (!sid || !ver) continue;
    if (item?.pinned_version === true) {
      const pinned = historyShas.get(`${sid}@v${ver}`);
      if (!pinned || (itemSha && !pinned.has(itemSha))) stale.push({ item_id: item.item_id, source_id: sid, materialized_version: ver, change: 'pinned_version_invalid' });
      continue;
    }
    const cur = currentBySid.get(sid);
    if (!cur) stale.push({ item_id: item.item_id, source_id: sid, materialized_version: ver, change: 'retired_or_removed' });
    else if (cur.version !== ver) stale.push({ item_id: item.item_id, source_id: sid, materialized_version: ver, current_version: cur.version, change: 'version_replaced' });
    else if (itemSha && !cur.shas.has(itemSha)) stale.push({ item_id: item.item_id, source_id: sid, materialized_version: ver, current_version: cur.version, change: 'content_replaced' });
  }
  return { status: stale.length ? 'stale' : 'current', stale, error: null };
}

export function evaluateMaterialReadiness(paths, state, matData = undefined) {
  const mat = matData !== undefined ? matData : readJsonOrNull(paths.materialsPath);
  const items = Array.isArray(mat?.items) ? mat.items : [];
  const activeItems = items.filter(i => i?.kind !== 'answer');
  const hasMat = Boolean(mat && mat.schema === 1 && items.length);
  const basis = computeMaterialBasisFromDoc(mat);
  const hasSystem = paths.source === 'system' || items.some(i => i.kind === 'system' || (i.adopted?.components ?? []).some(c => String(c).startsWith('system:')));
  const gate = state?.gate, answers = Array.isArray(state?.answers) ? state.answers : [];
  const sameBasis = Boolean(gate?.basis && basis && gate.basis === basis);

  const invPath = path.join(paths.srcDir, '.material-gaps.json');
  let invData = null, invError = null;
  const invExists = fs.existsSync(invPath);
  if (invExists) {
    try { const parsed = JSON.parse(fs.readFileSync(invPath, 'utf8').replace(/^\uFEFF/, '')); if (parsed && typeof parsed === 'object' && !Array.isArray(parsed)) invData = parsed; }
    catch (e) { invError = String(e?.message ?? e); }
  }
  const invState = !invExists ? 'missing' : invError ? 'corrupt' : !Array.isArray(invData?.missing) ? 'invalid' : (!basis || invData.basis !== basis) ? 'stale' : 'current';
  const invOk = invState === 'current';
  const hasValidAnswer = Boolean(gate?.id && gate?.decision && !gate?.pending_supplement && answers.some(a => a.id === gate.id && a.basis === gate.basis && a.choice === gate.decision));

  const changedSources = [];
  let confirmed = Boolean(hasValidAnswer && sameBasis);
  if (hasValidAnswer && !sameBasis) {
    if (Array.isArray(gate.confirmed_items)) {
      const curById = new Map(activeItems.map(i => [i.id, i]));
      const confIds = new Set(gate.confirmed_items.map(i => i.id));
      for (const prev of gate.confirmed_items) {
        const cur = curById.get(prev.id);
        if (!cur) changedSources.push({ id: prev.id, class: prev.class ?? null, change: 'removed', previous_version: prev.version });
        else if (cur.version !== prev.version || cur.sha256 !== prev.sha256 || (prev.reading_sha256 && cur.reading?.sha256 && cur.reading.sha256 !== prev.reading_sha256)) {
          changedSources.push({
            id: prev.id, class: cur.class ?? prev.class ?? null,
            change: (cur.version !== prev.version || cur.sha256 !== prev.sha256) ? 'replaced' : 'reading_changed',
            previous_version: prev.version, current_version: cur.version, source_path: cur.source?.path ?? null, reading_path: cur.reading?.path ?? null,
          });
        }
      }
      for (const cur of activeItems) {
        if (!confIds.has(cur.id)) changedSources.push({ id: cur.id, class: cur.class ?? null, change: 'added', current_version: cur.version, source_path: cur.source?.path ?? null, reading_path: cur.reading?.path ?? null });
      }
    }
    if (invOk && invData.same_business_commitment === true && invData.confirmed_basis === gate.basis && invData.missing.length === 0 && String(invData.why ?? '').trim()) confirmed = true;
  }

  const pq = state?.pending_question;
  const activePendingQuestion = Boolean(pq?.id && pq?.basis && pq.stage !== 'S5' && !(pq.id.startsWith('materials') && basis && pq.basis !== basis));
  const pendingSupplement = Boolean(!confirmed && sameBasis && gate?.pending_supplement);
  const pendingMeetings = (confirmed && !activePendingQuestion) ? collectPendingMeetings(paths, activeItems) : [];
  const matFreshness = (confirmed && !activePendingQuestion && !pendingMeetings.length && hasMat)
    ? checkMaterializationFreshness(paths, mat) : { status: 'unchecked', stale: [], error: null };

  let scopeBlocker = null;
  if (!hasMat) scopeBlocker = { next: 'import', reason: '尚未导入有效材料（AR/story-src/materials.json 缺失或为空），请先执行 import' };
  else if (state?.update?.stage === 'inputs') {
    if (pq?.id && pq.stage === 'update') scopeBlocker = { next: 'decide', reason: `update 阶段存在待用户答复的问题（${pq.id}），请先执行 decide` };
    else if (state.update.pending_supplement) scopeBlocker = { next: 'import', reason: 'update 阶段等待补充材料放入 inbox/ 并执行 import' };
    else if (!(state.update.confirmed_basis && state.update.confirmed_basis === state.update.inputs_basis)) scopeBlocker = { next: 'update --inputs', reason: 'update 阶段材料尚未确认，请先完成 update --inputs 与 decide' };
  } else if (activePendingQuestion) scopeBlocker = { next: 'decide', reason: `当前存在未答复的人工确认问题（${pq.id}，basis=${pq.basis}），未取得有效答复前禁止写入定界或发起新轮质询；请先执行 decide` };
  else if (pendingSupplement) scopeBlocker = { next: 'import', reason: '当前等待补充材料放入 inbox/ 并执行 import，材料未确认前禁止写入' };
  else if (!confirmed) {
    const nextAction = invOk ? 'decide' : 'inventory';
    const detail = changedSources.length ? `（变化来源：${changedSources.map(c => `${c.id}:${c.change}`).join('、')}）` : '';
    scopeBlocker = { next: nextAction, reason: `当前材料范围尚未完成有效确认${detail}（inventory=${invState}），请先完成 ${nextAction === 'inventory' ? '材料盘点与确认' : '材料确认（decide）'}` };
  } else if (pendingMeetings.length) {
    scopeBlocker = { next: 'read-meeting', reason: `存在尚未按读会协议记入 AR/story-src/doc-refresh.md 的会议材料：${pendingMeetings.map(m => `${m.stable_ref}${m.reason ? `（${m.reason}）` : ''}`).join('；')}；请先完成读会再继续` };
  }

  let questioningBlocker = scopeBlocker;
  if (!questioningBlocker) {
    if (matFreshness.status === 'corrupt') questioningBlocker = { next: 'import --scope', reason: `来源物化文件已损坏（${matFreshness.error}），请先修复或重新执行 import --scope` };
    else if (hasSystem && matFreshness.status === 'missing') questioningBlocker = { next: 'import --scope', reason: '系统需求尚未生成来源物化（blueprint/requirement-source-materialization.json），请先执行 import --scope' };
    else if (matFreshness.stale.length) questioningBlocker = { next: 'import --scope', reason: `现有来源物化包含已换版、已改写或已退役条目（${matFreshness.stale.map(x => `${x.item_id}:${x.source_id}@v${x.materialized_version}:${x.change}`).join('、')}），请先执行 import --scope 刷新受影响条目` };
  }

  return {
    mat, hasMat, basis, hasSystem, pendingSupplement, confirmed, activePendingQuestion,
    invOk, invState, invError, invData, changedSources, pendingMeetings, meetingAdditions: pendingMeetings,
    materializationStatus: matFreshness.status, materializationError: matFreshness.error,
    staleScopeItems: hasSystem ? matFreshness.stale : [], allStaleScopeItems: matFreshness.stale,
    scopeBlocker, questioningBlocker,
  };
}

export function fillScopeItems(featureDir, projectRoot, wanted) {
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

// ── Transition helpers for S03–S06 in-flight consumers ──────────────────────────────
const dsCache = new WeakMap();
const sha = d => crypto.createHash('sha256').update(d).digest('hex');

export function requiredAnswers(ctx) {
  try { readMaterialManifest(ctx.featureRoot); } catch (err) { return { files: [], problems: [err.message] }; }
  return { files: [], problems: [] };
}

export function designSource(ctx) {
  if (dsCache.has(ctx)) return dsCache.get(ctx);
  const problems = [], id = ctx.args.feature;
  const read = ctx.designRead ?? (fs.existsSync(path.join(ctx.featureRoot, 'blueprint', 'component-blueprint.yaml')) ? readBlueprint(ctx.projectRoot, id, 'draft', id) : { status: 'missing' });
  const answers = ctx.projectRoot ? requiredAnswers(ctx) : { files: [], problems: [] };
  const out = { blueprint: null, ref: null, adopted: null, problems, read, answers };
  problems.push(...answers.problems);
  if (read.status === 'missing') problems.push(`蓝图 ${id} 还没建立`);
  else if (read.status !== 'ok') problems.push(`蓝图 ${id}：原生读取 ${read.status}`);
  else if (read.consumption?.status !== 'ok') problems.push(`蓝图 ${id} 没有采用本需求的来源：${(read.consumption?.issues ?? []).map(i => i.message).join('；')}`);
  else if (read.projection?.status !== 'valid') problems.push(`蓝图 ${id} 的评审投影 ${read.projection?.path} ${read.projection?.status}`);
  else {
    Object.assign(out, { blueprint: read.blueprint, ref: read.blueprint_ref, projection: read.projection.path, canonical: read.canonical_path, admitted: read.admitted === true, storyGaps: read.story_gaps ?? [], nativeIssues: (read.issues ?? []).map(i => `${i.code ?? i.id ?? 'issue'}${i.path ? ` @${i.path}` : ''}：${i.message ?? ''}`), adopted: { ...read.source_index, own: read.source_index.requirements.find(r => r?.requirement === id) ?? null, answers: answers.files } });
  }
  dsCache.set(ctx, out);
  return out;
}

function currentBasis(ctx) {
  const source = designSource(ctx), a = source.adopted;
  const rows = knowledgeRegistrations(ctx.projectRoot).map((r) => {
    let bytes = null; try { bytes = fs.readFileSync(path.join(extensionRoot(ctx.projectRoot), ...r.file.split('/'))); } catch {}
    return { file: r.file, audience: r.audience, summary: r.summary, sha256: bytes === null ? null : sha(bytes) };
  });
  return { problems: source.problems, blueprint_ref: source.ref, sources_sha256: a ? sourcesIdentity([...a.sources, ...(a.own?.files ?? []), ...a.projectFiles, ...a.authorityFiles, ...a.answers]) : null, knowledge_sha256: sha(JSON.stringify(rows)) };
}

export function basisDriftProblems() {
  return [];
}

/** Authoritative CU UX image discovery: per-adopted-source & version occurrences returning `{ images, gaps }`, never guessing aliases/versions or fabricating UI behavior. */
export function resolveCuUxImages(root, bpFeatureDir, n, bp, unit, selected, explicitUx, { bpRead = null, parentFeature = null, hasStory = false } = {}) {
  const { blueprintRefAddress } = n.module('scripts/utils/change-unit-model.ts');
  const { currentScopeItems, requirementTraceability } = n.module('scripts/utils/blueprint-requirement-traceability.ts');
  const addressed = new Set((unit?.design_refs ?? []).map(r => blueprintRefAddress(r)));
  const tracedRefsByItem = new Map(requirementTraceability(bp).filter(t => (t.blueprint_refs ?? []).some(ref => addressed.has(ref))).map(t => [t.item_id, t.blueprint_refs ?? []]));
  const isImg = p => /\.(png|jpe?g|webp|gif)$/i.test(p);
  const cleanText = v => String(v ?? '').replace(/\s+/g, ' ').trim();
  const toRel = ref => { const bare = String(ref ?? '').split('#')[0].replace(/\\/g, '/').trim(); return (!bare || path.isAbsolute(bare)) ? '' : relDisplay(root, path.resolve(root, bare)); };
  const cuIdLabel = unit?.change_unit_id ?? unit?.id ?? 'CU';
  const gaps = [], factsByRef = new Map();

  for (const fct of bp?.discovery?.facts ?? []) {
    const k = cleanText(fct?.provenance?.source_ref), v = cleanText(fct?.value || fct?.summary);
    if (!k || !v) continue;
    const list = factsByRef.get(k) ?? [];
    if (!list.includes(v)) list.push(v);
    factsByRef.set(k, list);
  }
  const selectedByAddr = new Map();
  for (const e of selected ?? []) {
    const addr = e?.address || (e?.ref ? blueprintRefAddress(e.ref) : '');
    if (addr && e?.target && typeof e.target === 'object') selectedByAddr.set(addr, e.target);
  }
  const actionOf = t => cleanText(t?.responsibility || t?.user_action || t?.behavior || t?.target_state || t?.delta || t?.summary || t?.description);

  let adoptedByPath = null;
  if ((hasStory || Boolean(bpFeatureDir && fs.existsSync(path.join(bpFeatureDir, 'AR', 'story-src', 'materials.json')))) && parentFeature) {
    const adoptedRes = resolveAdoptedMaterials(root, parentFeature, { designRead: bpRead });
    if (adoptedRes.adopted_gaps?.length) gaps.push(...adoptedRes.adopted_gaps);
    adoptedByPath = new Map();
    const putAdopted = (p, rec) => {
      if (!p) return;
      const pRel = relDisplay(root, path.isAbsolute(p) ? p : path.resolve(root, p));
      if (isImg(pRel) && !adoptedByPath.has(pRel)) adoptedByPath.set(pRel, { ...rec, path: pRel });
    };
    for (const u of adoptedRes.adoptedPrototypes ?? []) putAdopted(u?.path, { source_id: u.owner || null, version: u.version ?? null, role: 'asset' });
    for (const f of adoptedRes.adoptedFiles ?? []) if (!f?.reference) putAdopted(f?.path, { source_id: f.source_id || null, version: f.version ?? null, role: f.role || null });
  }

  const occurrences = [], occSeen = new Set();
  const addOcc = (rawRef, objectRef, behaviorText) => {
    const refStr = cleanText(rawRef), rel = toRel(refStr);
    if (!rel || !isImg(rel)) return;
    const beh = cleanText(behaviorText) || (factsByRef.get(refStr) ?? []).join('；');
    const key = `${rel}\0${refStr}\0${objectRef}\0${beh}`;
    if (!occSeen.has(key)) { occSeen.add(key); occurrences.push({ path: rel, ref: refStr, object_ref: objectRef, behavior: beh }); }
  };
  for (const item of currentScopeItems(bp)) {
    if (!tracedRefsByItem.has(item.item_id) || !item.source_ref) continue;
    const tracedBeh = (tracedRefsByItem.get(item.item_id) ?? []).map(a => actionOf(selectedByAddr.get(a))).filter(Boolean).join('；');
    addOcc(item.source_ref, `scope_item:${item.item_id}`, cleanText(item.summary || item.description || item.title) || tracedBeh);
  }
  addOcc(unit?.provenance?.source_ref, `cu:${cuIdLabel}`, unit?.purpose || unit?.summary || '');
  addOcc(unit?.source_ref, `cu:${cuIdLabel}`, unit?.purpose || '');
  for (const e of selected ?? []) {
    if (!e?.target || typeof e.target !== 'object') continue;
    const act = actionOf(e.target), objRef = e?.address || (e?.ref ? blueprintRefAddress(e.ref) : '') || e.target.node_id || e.target.id || cuIdLabel;
    addOcc(e.target?.provenance?.source_ref, objRef, act);
    addOcc(e.target?.source_ref, objRef, act);
  }

  const derivedPaths = new Set(occurrences.map(o => o.path));
  if (Array.isArray(explicitUx)) {
    const explicitSet = new Set();
    for (const u of explicitUx) {
      const cleanPath = cleanText(typeof u === 'string' ? u : u?.path).replace(/\\/g, '/');
      if (!cleanPath) continue;
      const abs = path.isAbsolute(cleanPath) ? cleanPath : path.resolve(root, cleanPath), rel = relDisplay(root, abs);
      if (rel.startsWith('..') || !fs.existsSync(abs) || !fs.statSync(abs).isFile() || !isImg(rel)) {
        gaps.push({ kind: 'missing_ux_file', path: rel, ref: cleanPath, object_ref: `cu:${cuIdLabel}`, reason: `显式 --ux 原型图路径无效或盘上缺失：${cleanPath}`, return_to: 'story' });
        continue;
      }
      explicitSet.add(rel);
      if (!derivedPaths.has(rel)) {
        gaps.push({ kind: 'unmatched_cu_ux_image', path: rel, ref: cleanPath, object_ref: `cu:${cuIdLabel}`, reason: `显式 --ux 原型图 ${rel} 不属于当前 CU（${cuIdLabel}）的蓝图设计关系（禁止借用兄弟单元或凭 --ux 自造归属）`, return_to: 'design' });
      }
    }
    for (const reqPath of derivedPaths) {
      if (!explicitSet.has(reqPath)) gaps.push({ kind: 'missing_cu_ux_image', path: reqPath, ref: reqPath, object_ref: `cu:${cuIdLabel}`, reason: `显式 --ux 遗漏了当前 CU（${cuIdLabel}）蓝图设计关系所需的原型图 ${reqPath}`, return_to: 'story' });
    }
  }

  const byFile = new Map();
  for (const occ of occurrences) {
    const abs = path.resolve(root, occ.path);
    if (occ.path.startsWith('..') || !fs.existsSync(abs) || !fs.statSync(abs).isFile()) {
      gaps.push({ kind: 'missing_ux_file', path: occ.path, ref: occ.ref, object_ref: occ.object_ref, reason: `引用的原型图盘上缺失或路径非法：${occ.path}`, return_to: 'story' });
      continue;
    }
    const adopted = adoptedByPath ? adoptedByPath.get(occ.path) : null;
    if (adoptedByPath && !adopted) {
      gaps.push({ kind: 'unadopted_ux_image', path: occ.path, ref: occ.ref, object_ref: occ.object_ref, reason: `原型图 ${occ.path} 未列入本单已采用版本（不得以未采用库存或其他版本替代）`, return_to: 'design' });
      continue;
    }
    if (!occ.behavior) {
      gaps.push({ kind: 'missing_ux_behavior', path: occ.path, ref: occ.ref, object_ref: occ.object_ref, reason: `原型图 ${occ.path}（${occ.object_ref}）缺少真实界面动作依据`, return_to: 'design' });
      continue;
    }
    const sourceId = adopted?.source_id || null, version = adopted?.version ?? null;
    const owner = sourceId ? `${sourceId}${version !== null ? `@v${version}` : ''}` : cuIdLabel;
    const entry = byFile.get(occ.path) ?? { path: occ.path, owner, source_id: sourceId, version, behaviors: [], occurrences: [] };
    if (!byFile.has(occ.path)) byFile.set(occ.path, entry);
    if (!entry.behaviors.includes(occ.behavior)) entry.behaviors.push(occ.behavior);
    entry.occurrences.push({ source_id: sourceId, owner, version, path: occ.path, ref: occ.ref, object_ref: occ.object_ref, behavior: occ.behavior });
  }
  return {
    images: [...byFile.values()].map(e => ({ path: e.path, owner: e.owner, ...(e.source_id ? { source_id: e.source_id } : {}), ...(e.version !== null ? { version: e.version } : {}), behavior: e.behaviors.join('；'), occurrences: e.occurrences })),
    gaps,
  };
}

const relFromStory = rel => path.posix.relative('AR', String(rel ?? '').split(path.sep).join('/'));
export const relFromFeature = (ctx, target) => path.relative(ctx.featureRoot, target).split(path.sep).join('/');

export function joinPosix(base, ref) {
  const parts = String(base ?? '').split('/').filter(p => p && p !== '.');
  for (const seg of String(ref ?? '').split(/[\\/]/)) { if (seg === '..') parts.pop(); else if (seg && seg !== '.') parts.push(seg); }
  return parts.join('/');
}

function scanPendingInbox(featureRoot, items) {
  const inbox = path.join(featureRoot, 'inbox');
  if (!fs.existsSync(inbox)) return [];
  const imported = new Map();
  for (const it of items ?? []) if (it.source?.inbox_path) imported.set(it.source.inbox_path, it.source.sha256);
  const pending = [], walk = dir => {
    for (const e of fs.readdirSync(dir, { withFileTypes: true }).sort((a, b) => a.name.localeCompare(b.name))) {
      const full = path.join(dir, e.name);
      if (e.isDirectory()) { if (!(dir === inbox && e.name === 'review')) walk(full); continue; }
      if (!e.isFile() || e.name.startsWith('.') || e.name.toLowerCase() === 'readme.md') continue;
      const key = path.relative(inbox, full).split(path.sep).join('/');
      if (imported.get(key) !== sha256Hex(fs.readFileSync(full))) pending.push({ path: `inbox/${key}`, status: 'pending' });
    }
  };
  walk(inbox);
  return pending;
}

export function readManifest(ctx) {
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
  return { schema: 1, digest: m.digest ?? null, items: m.items, sources, origins, materials, inbox: featureRoot ? scanPendingInbox(featureRoot, m.items) : [], files, drafts: m.drafts ?? {} };
}

export function latestOf(ctx, cls) {
  const m = readManifest({ srcDir: ctx.srcDir ?? path.join(ctx.featureRoot, 'AR', 'story-src') });
  if (!m || m === 'broken' || !Array.isArray(m.sources)) return [];
  return m.sources.filter(s => s?.class === cls && s.kind !== 'answer' && Array.isArray(s.versions) && s.versions.length)
    .map(s => ({ ...s.versions.at(-1), source_id: s.source_id, kind: s.kind, class: s.class, origin: s.origin ?? {} }));
}

function adoptedOf(ctx, cls) {
  const designed = ctx.projectRoot && ctx.args?.feature && fs.existsSync(path.join(ctx.featureRoot, 'blueprint', 'component-blueprint.yaml'));
  const own = designed ? designSource(ctx).adopted?.own : null;
  if (!own) return latestOf(ctx, cls);
  const dirs = new Set(own.versions), m = readManifest({ srcDir: ctx.srcDir ?? path.join(ctx.featureRoot, 'AR', 'story-src') });
  if (!m || m === 'broken' || !Array.isArray(m.sources)) return [];
  return m.sources.filter(s => s?.class === cls && s.kind !== 'answer' && Array.isArray(s.versions)).flatMap(s => {
    const v = s.versions.findLast(x => dirs.has(String(x?.dir)));
    return v ? [{ ...v, source_id: s.source_id, kind: s.kind, class: s.class, origin: s.origin ?? {} }] : [];
  });
}

const missingSourceLine = m => `${m.label}（${m.doc}）：材料索引里没有这一类来源${m.required ? '——它是必备来源，缺了这一轮的材料就不完整；系统单由取材命令取回 `inbox/<批次>/` 后导入，本地单把文档放进 `inbox/` 归类导入' : `（${m.why ?? '可选来源'}，缺了是正常的）`}`;

function sourceStatus(ctx) {
  const docs = [], missing = [];
  for (const [doc, decl] of Object.entries(ctx.contract.sources ?? {})) {
    const found = latestOf(ctx, doc).filter(v => v.readable?.path);
    for (const v of found) { const t = readText(path.join(ctx.featureRoot, ...v.readable.path.split('/'))); if (t !== null) docs.push({ doc, rel: v.readable.path, text: t, kind: v.kind }); }
    if (!found.length) missing.push({ doc, label: decl?.label ?? doc, systemRequired: decl?.required_for === 'system' });
  }
  const remote = isSystemRequirement(path.basename(ctx.featureRoot));
  const adjusted = missing.map(m => (remote && m.systemRequired ? { ...m, required: true } : { ...m, required: false, why: m.systemRequired ? '本地单没有需求系统给的这一类' : '可选来源' }));
  return { docs, missing: adjusted, blocking: adjusted.filter(m => m.required) };
}

export function registeredPaths(ctx) {
  const m = readManifest(ctx);
  return m && m !== 'broken' ? [...(m.origins ?? []).map(o => o.path), ...(m.materials ?? []).flatMap(x => x.paths ?? [])] : [];
}

function materialSet(ctx) {
  const data = readManifest(ctx);
  if (data === null) return null;
  const fix = '——这份索引由 `story-cli import` 按磁盘现状生成', none = gap => ({ origins: null, pending: [], images: [], gaps: [gap] });
  if (data === 'broken') return none(`AR/story-src/materials.json：读不出材料索引${fix}`);
  if (data.invalidSchema || data.schema !== 1 || !Array.isArray(data.items) || !Array.isArray(data.origins) || !Array.isArray(data.inbox) || !Array.isArray(data.files)) {
    return none(`AR/story-src/materials.json：仅支持 schema 1（当前 ${data.schema ?? '缺失'}）${fix}；旧版需求请在旧版收口或重新 init，这个目录原样保留`);
  }
  const { images, gap } = imagesIn(data);
  return {
    origins: data.origins, pending: data.inbox.filter(s => s?.path).map(s => s.path), images,
    current: new Map(data.files.filter(r => r?.reference?.path).map(r => [r.path, r.reference.path])),
    versionsBySource: new Map((data.sources ?? []).map(s => [s.source_id, s.versions ?? []])),
    fileSha: new Map(data.files.filter(r => r?.path && r?.sha256).map(r => [r.path, r.sha256])),
    drafts: data.drafts ?? {}, gaps: gap ? [gap] : [],
  };
}

const normSha = s => String(s ?? '').replace(/^sha256:/, '');
const readBytes = abs => { try { return fs.readFileSync(abs); } catch { return null; } };
const mdLink = rel => { const to = relFromStory(rel), name = String(rel).split('/').pop(); return `[${name}](${/[\s()]/.test(to) ? `<${to}>` : to})`; };

function adoptedState(ctx) {
  const own = ctx.projectRoot && ctx.args?.feature && fs.existsSync(path.join(ctx.featureRoot, 'blueprint', 'component-blueprint.yaml')) ? designSource(ctx).adopted?.own : null;
  const cited = new Map(), paths = new Set(), keys = new Set(), prefix = own?.root ? `${own.root}/` : '';
  for (const f of own?.files ?? []) {
    if (f.source_id && f.version !== undefined) { cited.set(f.source_id, new Set([...(cited.get(f.source_id) ?? []), f.version])); keys.add(`${f.source_id}@${f.version}`); }
    if (f.path) paths.add(prefix && f.path.startsWith(prefix) ? f.path.slice(prefix.length) : f.path);
  }
  return { own, cited, paths, keys };
}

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
  const docRefreshAbs = path.join(paths.featureRoot, 'AR', 'story-src', 'doc-refresh.md');
  const docRefreshRel = fs.existsSync(docRefreshAbs) ? `${paths.featureRel}/AR/story-src/doc-refresh.md` : null;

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
  for (const fct of bp?.discovery?.facts ?? []) {
    const val = typeof fct?.value === 'string' ? fct.value : (fct?.value?.summary || fct?.value?.rationale || '');
    addRefNote(fct?.provenance?.source_ref, val);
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
      if (isAdopted) {
        adoptedMaterials.push(entry);
        if (s.kind === 'meeting') {
          const adoptedCorr = Array.isArray(v.evidence?.adopted_corrections) ? v.evidence.adopted_corrections : null;
          meetings.push({ rawPath: readingPath || srcPath, originalPath: srcPath, evidencePath, adoptedCorrections: adoptedCorr, refreshPath: docRefreshRel, version: v.version });
        }
      } else {
        inventoryMaterials.push(entry);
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

export function redactMaterialLinks(storyText, ctx) {
  const appendix = appendixChapter(ctx.contract), name = materialSubsectionName(ctx.contract);
  const span = appendix && name ? subsectionSpan(storyText, appendix.title, name) : null;
  if (!span) return storyText;
  const lines = String(storyText).split(/\r?\n/);
  for (let i = span.start; i < span.end && i < lines.length; i++) {
    for (const l of [...markdownLinks(lines[i]).links].reverse()) lines[i] = lines[i].slice(0, l.start) + '原文链接' + lines[i].slice(l.end);
  }
  return lines.join('\n');
}

export function sourceProblems(ctx) {
  const { missing, blocking } = sourceStatus(ctx);
  return {
    problems: blocking.map(m => `${missingSourceLine(m)}；必需性按合同 sources 的 required 与单据来源判（本地单不要求需求系统给的 PRD、SE）`),
    notes: missing.filter(x => !x.required).map(missingSourceLine),
  };
}

export function materialListProblems(ctx, storyText) {
  const problems = [], notes = [], appendix = appendixChapter(ctx.contract), name = materialSubsectionName(ctx.contract);
  const span = appendix && name ? subsectionSpan(storyText, appendix.title, name) : null;
  if (!span) return { problems, notes };
  const where = `「${appendix.title}·${name}」`, rawH = appendix?.projection?.sections?.[name ?? '']?.table;
  const header = rawH ? String(rawH).split('|').map(h => h.trim()) : null;
  if (!header) return { problems: [`章节合同附录投影没登记「${name}」的表头（projection.sections.${name}.table）——这张表按合同登记的列核，维护者补合同`], notes };
  const lines = storyText.split(/\r?\n/).slice(span.start, span.end), doc = parseDocument(lines.join('\n')), lineNo = i => span.start + 1 + i;
  const tables = doc.tables.filter(t => t.header.map(normalizeHeading).join('|') === header.map(normalizeHeading).join('|'));
  const inTable = new Set(tables.flatMap(t => Array.from({ length: t.rows.length + 2 }, (_, k) => t.line + k)));
  if (tables.length !== 1) problems.push(`${where}：要${tables.length ? '只有' : ''}一张表头为「${header.join(' | ')}」的表（现在 ${tables.length} 张）——一行一份阅读稿：材料列写名称与阅读稿链接，来源列列齐它的全部原件链接与采用版本，贡献列写采用了什么、未采用写原因`);
  lines.forEach((line, i) => { if (!inTable.has(i) && !doc.fenced.has(i) && markdownLinks(line).links.length) problems.push(`${where}第 ${lineNo(i)} 行：表外有链接——材料与来源只写在「${header.join(' | ')}」表里，列表写法已退出`); });
  const set = materialSet(ctx), gap = set && set.origins === null ? set.gaps[0] : null;
  if (set === null) notes.push('AR/story-src/materials.json：不在，来源覆盖未核——这份索引由 `story-cli import` 生成');
  if (gap) problems.push(`${gap}；${where}的来源覆盖按它核`);
  const { own, cited, paths: adoptedPaths, keys: adoptedKeys } = adoptedState(ctx);
  const latestKeys = new Set((set?.origins ?? []).filter(o => o.source_id && o.version !== undefined).map(o => `${o.source_id}@${o.version}`));
  const origins = new Map(), addOrig = (p, rec) => { if (p) { const l = origins.get(p) ?? []; if (!l.some(x => x.origin.source_id === rec.origin.source_id && x.version === rec.version)) l.push(rec); origins.set(p, l); } };
  for (const o of set?.origins ?? []) {
    const allV = set?.versionsBySource?.get(o.source_id) ?? [], curV = allV.find(x => x.version === o.version), curOrig = curV?.original?.path;
    addOrig(o.path, { origin: o, version: o.version, origSha: normSha(curV?.original?.sha256 || o.sha256), checkPath: curOrig && curOrig !== o.path ? curOrig : o.path });
    for (const v of allV) if (v?.original?.path) addOrig(v.original.path, { origin: o, version: v.version, origSha: normSha(v.original.sha256 || (v.version === o.version ? o.sha256 : '')), checkPath: v.original.path });
  }
  const diskSha = rel => { const b = readBytes(path.join(ctx.featureRoot, ...String(rel).split('/'))); return b ? crypto.createHash('sha256').update(b).digest('hex') : null; };
  const shaOf = rel => diskSha(rel) ?? normSha(set?.fileSha?.get(rel));
  const pending = new Set(set?.pending ?? []), generated = new Set([relFromFeature(ctx, ctx.storyPath)]), srcDir = ctx.srcDir ? `${relFromFeature(ctx, ctx.srcDir)}/` : null;
  const storyDir = path.dirname(relFromFeature(ctx, ctx.storyPath)), fromDir = path.dirname(ctx.storyPath), rowsOf = new Map(), table = tables[0];
  (table?.rows ?? []).forEach((cells, r) => {
    const at = `${where}第 ${lineNo(table.line + 2 + r)} 行`;
    if (cells.length !== header.length) { problems.push(`${at}：${cells.length} 格，表头是 ${header.length} 列——格里的竖线写成 \`\\|\``); return; }
    const [mat, src] = [markdownLinks(cells[0]), markdownLinks(cells[1])];
    for (const b of [...mat.bad, ...src.bad]) problems.push(`${at}：链接写法解析不了（${b.text}）——带空格或括号的路径写成 \`[名称](<路径>)\``);
    if (!mat.links.length) problems.push(`${at}：材料列没有阅读稿链接`);
    if (!src.links.length) problems.push(`${at}：来源列没有原件链接`);
    if (!cells[2].replace(/\{\{[^}]*\}\}/g, '').trim()) problems.push(`${at}：贡献列是空的——写采用了什么，未采用写原因`);
    const resolve = l => {
      let rel; try { rel = joinPosix(storyDir, decodeURI(l.target)); } catch { rel = joinPosix(storyDir, l.target); }
      if (/^(https?:|mailto:)/i.test(l.target)) return null;
      if (!fs.existsSync(path.resolve(fromDir, l.target)) && !fs.existsSync(path.join(ctx.featureRoot, rel))) { problems.push(`${at}：链接点不开，${l.target} 解析不到文件——链接按 ${relFromFeature(ctx, ctx.storyPath)} 所在目录解析`); return null; }
      return rel;
    };
    const readable = new Set(), fixedReadable = new Set(), fixedExpectSha = new Map(), readableShas = new Set(), rowKeys = new Set();
    const multiCompTarget = p => (set?.drafts?.[p]?.versions ?? []).some(dv => (dv?.components?.length ?? 0) > 1);
    const floatingDraftTarget = p => multiCompTarget(p) || (set?.drafts?.[p]?.versions?.length ?? 0) > 1;
    const allow = (p, { fixed = false, expectSha = '' } = {}) => {
      if (!p) return; readable.add(p); const want = normSha(expectSha) || normSha(set?.fileSha?.get(p));
      if (fixed && !floatingDraftTarget(p)) { fixedReadable.add(p); if (want && !fixedExpectSha.has(p)) fixedExpectSha.set(p, want); }
      const s = want || shaOf(p); if (s) readableShas.add(s);
    };
    for (const l of src.links) {
      const rel = resolve(l); if (!rel || !set || gap) continue;
      if (l.image || /\.(png|jpe?g|webp|bmp|gif|svg)$/i.test(rel)) { problems.push(`${at}：来源列放了图 ${rel}——图不进这张表，图的说明与不用的理由走图片登记`); continue; }
      if (origins.has(rel)) {
        const cands = origins.get(rel), actualSha = diskSha(rel);
        const matched = cands.filter(c => { const s = c.checkPath === rel ? actualSha : diskSha(c.checkPath); return Boolean(s && (!c.origSha || (s.startsWith(c.origSha) && (c.checkPath === rel || actualSha?.startsWith(c.origSha))))); });
        if (!matched.length) {
          const c0 = cands[0], fixedSha = c0.checkPath === rel ? actualSha : diskSha(c0.checkPath), wantDesc = cands.map(c => `${c.origin.source_id}@${c.version}:${c.origSha.slice(0, 12)}`).join('、');
          problems.push(!fixedSha ? `${at}：来源固定原件 ${c0.checkPath}（${wantDesc}）缺失，不能由可变别名 ${rel} 替代——由导入或版本原件所有者恢复固定原件`
            : c0.origSha && !fixedSha.startsWith(c0.origSha) ? `${at}：来源原件 ${c0.checkPath} 的实际字节与登记摘要不一致（登记 ${wantDesc}，当前 ${fixedSha.slice(0, 12)}）——由导入或版本原件所有者恢复`
              : `${at}：可变别名 ${rel} 已漂移（登记 ${wantDesc}，别名当前 ${(actualSha || '缺失').slice(0, 12)}），请改链或恢复固定原件 ${c0.checkPath}`);
        }
        for (const { origin, version } of matched) {
          if (!rowsOf.has(origin.path)) rowsOf.set(origin.path, []); rowsOf.get(origin.path).push(at);
          const allVers = set.versionsBySource?.get(origin.source_id) ?? [], v = allVers.find(x => x.version === version), vSha = normSha(v?.readable?.sha256 || v?.original?.sha256);
          rowKeys.add(`${origin.source_id}@${version}`); if (vSha && !multiCompTarget(v?.readable?.path)) readableShas.add(vSha);
          for (const [p, pSha] of [[v?.readable?.path, v?.readable?.sha256], [v?.original?.path, v?.original?.sha256]]) if (p && !multiCompTarget(p) && !(set.current?.has(p) && vSha && shaOf(p) !== vSha)) allow(p, { fixed: !floatingDraftTarget(p), expectSha: pSha || vSha });
          if (!v && version === origin.version) allow(origin.path, { fixed: !floatingDraftTarget(origin.path), expectSha: origin.sha256 });
          if (rel === origin.path && !floatingDraftTarget(origin.path) && (origin.kind === 'direct' || origin.kind === 'meeting' || Boolean((origin.image_paths ?? []).length) || /\.(md|markdown|txt)$/i.test(origin.path))) {
            const oSha = normSha(origin.sha256); if (!oSha || actualSha?.startsWith(oSha)) allow(origin.path, { fixed: true, expectSha: oSha });
          }
          for (const x of origin.readable_paths ?? []) if (!multiCompTarget(x) && (!allVers.length || origin.kind === 'meeting' || (readableShas.size && readableShas.has(shaOf(x))))) allow(x, { fixed: !floatingDraftTarget(x) });
        }
      } else if (pending.has(rel)) problems.push(`${at}：${rel} 还在收件箱、没导入——先导入，作者表写一行替代不了导入`);
      else if (generated.has(rel) || (srcDir && rel.startsWith(srcDir))) problems.push(`${at}：${rel} 是本轮生成件，不是来源——来源列只收 materials.json 的 origins`);
      else problems.push(`${at}：${rel} 不在本轮来源集合里——来源列只收 materials.json 的 origins（各来源最新版本的原件：需求系统取得、本地提供、会议留存）`);
    }
    const compOk = c => { const sid = c.slice(0, c.lastIndexOf('@')); return own && cited.has(sid) ? adoptedKeys.has(c) : latestKeys.has(c); };
    const draftOk = dv => Boolean(dv?.readable?.path && dv.components?.length && dv.components.every(c => rowKeys.has(c)) && ((own && adoptedPaths.has(dv.readable.path)) || dv.components.every(compOk)));
    const draftByFixed = new Map(), draftLatest = new Map();
    for (const [tp, d] of Object.entries(set?.drafts ?? {})) {
      const vers = d?.versions ?? [], latest = vers.at(-1);
      for (const dv of vers) { if (dv?.readable?.path) draftByFixed.set(dv.readable.path, dv); if (draftOk(dv)) allow(dv.readable.path, { fixed: true, expectSha: dv.readable.sha256 }); }
      if (latest) { draftLatest.set(tp, latest); if (draftOk(latest) && (!latest.current_sha256 || shaOf(tp) === normSha(latest.current_sha256))) allow(tp, { fixed: !floatingDraftTarget(tp) }); }
    }
    let hasFixed = false, matErr = false;
    for (const l of mat.links) {
      const rel = resolve(l), fixedDv = rel && draftByFixed.get(rel), latestDv = rel && !fixedDv ? draftLatest.get(rel) : null, regDv = fixedDv ?? latestDv;
      const expectSha = fixedDv ? normSha(fixedDv.readable?.sha256) : fixedExpectSha.get(rel) ?? '', gotSha = rel ? diskSha(rel) : null, drifted = Boolean(expectSha && gotSha && gotSha !== expectSha);
      const ok = !drifted && (fixedDv ? draftOk(fixedDv) : latestDv ? draftOk(latestDv) && (!latestDv.current_sha256 || shaOf(rel) === normSha(latestDv.current_sha256)) : readable.has(rel) || Boolean(readableShas.size && readableShas.has(shaOf(rel))));
      if (drifted) { matErr = true; problems.push(`${at}：固定阅读件 ${rel} 的实际字节与登记摘要不一致——由导入或版本原件所有者恢复`); }
      else if (rel && (readable.size || rowKeys.size) && !ok) { matErr = true; problems.push(`${at}：材料列链到 ${rel}，不是来源列那几份原件的阅读稿${regDv && (regDv.components ?? []).some(c => !rowKeys.has(c)) ? `（合成稿登记组件 ${regDv.components.join('、')}，本行来源列缺少 ${regDv.components.filter(c => !rowKeys.has(c)).join('、')}）` : `（本轮对应版本：${[...fixedReadable, ...readable].filter((v, i, a) => a.indexOf(v) === i).join('、') || '无'}）`}`); }
      else if (rel && (fixedDv || fixedReadable.has(rel))) hasFixed = true;
    }
    if (mat.links.length && !matErr && set && !gap && (fixedReadable.size || rowKeys.size) && !hasFixed) {
      const choices = [...fixedReadable].filter(p => !fixedExpectSha.get(p) || diskSha(p) === fixedExpectSha.get(p));
      problems.push(`${at}：材料列缺少可直达的固定阅读件入口（仅写了随版本变化的当前导航或同字节别名）——至少保留一条直达固定阅读件的链接${choices.length ? `（可替换为：${choices.map(p => mdLink(p)).join('、')}）` : ''}；当前导航可并列附注并标明随版本变化`);
    }
  });
  for (const [rel, ats] of rowsOf) if (ats.length > 1) problems.push(`${where}：原件 ${rel} 写在了 ${ats.length} 行（${ats.join('、')}）——一份原件只在它的阅读稿那一行出现`);
  for (const o of set?.origins ?? []) if (!rowsOf.has(o.path)) problems.push(`${where}：少了来源 ${o.path}（阅读稿 ${(o.readable_paths ?? []).join('、')}）——集合按 materials.json 的 origins 核，任务包「材料与来源」一节逐份列着`);
  return { problems, notes };
}

const SOURCE_PRODUCTS = ['AR/story.md'];

export function listPendingInbox(paths) {
  const mat = fs.existsSync(paths.materialsPath)
    ? JSON.parse(fs.readFileSync(paths.materialsPath, 'utf-8').replace(/^\uFEFF/, ''))
    : { items: [] };
  const known = new Map();
  for (const it of mat.items ?? []) {
    if (it.kind !== 'answer' && it.source?.inbox_path) known.set(it.source.inbox_path, it.source.sha256);
  }
  const pending = [];
  for (const full of scanInbox(paths.inboxDir).sources) {
    const rel = posix(path.relative(paths.inboxDir, full));
    const curSha = fs.existsSync(full) && fs.statSync(full).isFile() ? sha256Hex(fs.readFileSync(full)) : null;
    if (!known.has(rel) || known.get(rel) !== curSha) pending.push(rel);
  }
  return { mat, pending };
}

export function scanCurrentSources(paths) {
  const seen = {}, unreadable = {};
  const { mat, pending } = listPendingInbox(paths);
  const shaOrNull = abs => (fs.existsSync(abs) && fs.statSync(abs).isFile() ? sha256Hex(fs.readFileSync(abs)) : null);
  for (const it of mat.items ?? []) {
    if (it.kind !== 'answer' && it.source?.sha256) seen[`source:${it.id}`] = it.source.sha256;
    if (it.reading?.path && fs.existsSync(path.join(paths.featureRoot, ...it.reading.path.split('/')))) {
      seen[`current:${it.reading.path}`] = shaOrNull(path.join(paths.featureRoot, ...it.reading.path.split('/')));
    }
  }
  const direct = [...new Set([...Object.keys(mat.drafts ?? {}), 'RR/prd.md', 'SR/design.md', 'AR/design.md', 'AR/story-src/upstream.md', 'assets/ux/README.md'])];
  for (const rel of [...direct, ...SOURCE_PRODUCTS]) {
    const abs = path.join(paths.featureRoot, ...rel.split('/'));
    if (!fs.existsSync(abs)) continue;
    try { seen[SOURCE_PRODUCTS.includes(rel) ? rel : `current:${rel}`] = shaOrNull(abs); } catch (e) { unreadable[rel] = e.message; }
  }
  return { seen, unreadable, mat, pending };
}

// ── Unified S03 acquire(source, destination) ────────────────────────────────────
const ACQUIRE_IMG_EXTS = new Set(['.png', '.jpg', '.jpeg', '.webp', '.bmp', '.gif', '.svg']);
const ACQUIRE_TEXT_EXTS = new Set(['.md', '.txt', '.json', '.yaml', '.yml', '.csv', '.xml', '.html', '.htm']);

function writeBatchFile(destAbs, relPath, buf, allowedRoots, projectRoot) {
  const normRel = posix(relPath).replace(/^\/+/, '');
  let target = resolveAuthorizedPath(projectRoot, allowedRoots, path.join(destAbs, ...normRel.split('/')));
  if (fs.existsSync(target)) {
    const existing = fs.readFileSync(target);
    if (existing.equals(buf)) return { abs: target, rel: relDisplay(projectRoot, target), versioned: false };
    const ext = path.extname(target);
    const stem = target.slice(0, target.length - ext.length);
    target = resolveAuthorizedPath(projectRoot, allowedRoots, `${stem}.${sha256Hex(buf).slice(0, 12)}${ext}`);
    if (fs.existsSync(target) && fs.readFileSync(target).equals(buf)) {
      return { abs: target, rel: relDisplay(projectRoot, target), versioned: true };
    }
  }
  fs.mkdirSync(path.dirname(target), { recursive: true });
  const tmp = path.join(path.dirname(target), `.${path.basename(target)}.${process.pid}.${Date.now()}.tmp`);
  try {
    fs.writeFileSync(tmp, buf);
    fs.renameSync(tmp, target);
  } finally {
    try { if (fs.existsSync(tmp)) fs.unlinkSync(tmp); } catch {}
  }
  return { abs: target, rel: relDisplay(projectRoot, target), versioned: false };
}

function resolveSystemToken(projectRoot, explicitToken = null) {
  if (explicitToken && String(explicitToken).trim()) return String(explicitToken).trim();
  const ext = extensionRoot(projectRoot);
  const tokScript = path.join(ext, 'devops', 'adapters', 'scripts', 'token.js');
  if (fs.existsSync(tokScript)) {
    const r = spawnSync(process.execPath, [tokScript], { cwd: projectRoot, encoding: 'utf8', timeout: 30_000 });
    const out = String(r.stdout ?? '').trim().split(/\r?\n/)[0]?.trim();
    if (r.status === 0 && out) return out;
  }
  const home = os.homedir();
  for (const name of ['.cac.json', '.claude.json']) {
    const cfg = readJsonOrNull(path.join(home, name));
    const tok = cfg?.mcpServers?.['requirement-mcp']?.headers?.['X-MCP-Token'];
    if (typeof tok === 'string' && tok.trim()) return tok.trim();
  }
  return null;
}

function walkLocalSourceDir(srcDir, skipAbsDir = null) {
  const out = [];
  const skipNorm = skipAbsDir ? path.resolve(skipAbsDir).toLowerCase() : null;
  const walk = (dir) => {
    for (const entry of fs.readdirSync(dir, { withFileTypes: true }).sort((a, b) => a.name.localeCompare(b.name))) {
      const full = path.join(dir, entry.name);
      if (entry.isSymbolicLink()) {
        throw new MaterialError(`本地来源目录不允许符号链接：${posix(path.relative(srcDir, full))}`);
      }
      if (skipNorm && path.resolve(full).toLowerCase() === skipNorm) continue;
      if (entry.isDirectory()) {
        if (dir === srcDir && entry.name === 'review') continue;
        if (entry.name.startsWith('.') || entry.name === '__pycache__') continue;
        walk(full);
        continue;
      }
      if (!entry.isFile()) continue;
      if (entry.name.startsWith('.') || entry.name.startsWith('~$') || entry.name.toLowerCase() === 'readme.md') continue;
      out.push(full);
    }
  };
  if (fs.existsSync(srcDir) && fs.statSync(srcDir).isDirectory()) walk(srcDir);
  return out;
}

function ingestFileIntoBatch({
  projectRoot, destAbs, allowedRoots, fullPath, originRel, kind, role = null, ticket = null, title = null, revision = null,
}) {
  const buf = fs.readFileSync(fullPath);
  const origSha = sha256Hex(buf);
  const ext = path.extname(originRel).toLowerCase();
  const baseId = kind === 'system' && role && ticket ? `system:${role}:${ticket}` : `local:${originRel}`;
  const items = [], images = [], originals = [];

  if (ext === '.docx') {
    const origSaved = writeBatchFile(destAbs, `originals/${originRel}`, buf, allowedRoots, projectRoot);
    originals.push({ id: baseId, kind, role, origin: originRel, path: origSaved.rel, sha256: origSha, bytes: buf.length });
    let converted;
    try {
      converted = runDocxSvg(['--convert', fullPath, '--asset-ref', '@media']);
    } catch (err) {
      items.push({
        id: baseId, kind, role, ticket, title, origin: originRel, revision,
        original_path: origSaved.rel, original_sha256: origSha,
        readable_path: null, readable_sha256: null, readable_bytes: 0,
        assets: [], status: 'unreadable', error: String(err?.message ?? err),
      });
      return { items, images, originals };
    }
    const stemNoExt = originRel.slice(0, originRel.length - ext.length);
    const mdTargetRel = `readable/${stemNoExt}.md`;
    const mdDirPosix = path.posix.dirname(mdTargetRel);
    const mediaFolderRel = `media/${safeLabel(stemNoExt)}.${origSha.slice(0, 8)}`;
    const mediaMap = new Map();
    const docAssets = [];
    for (const [mName, b64] of Object.entries(converted.media_base64 ?? {})) {
      const mBuf = Buffer.from(String(b64), 'base64');
      const mSha = sha256Hex(mBuf);
      const mSaved = writeBatchFile(destAbs, `${mediaFolderRel}/${mName}`, mBuf, allowedRoots, projectRoot);
      const batchRel = posix(path.relative(destAbs, mSaved.abs));
      mediaMap.set(`@media/${mName}`, path.posix.relative(mdDirPosix, batchRel));
      const assetRec = { id: `${baseId}#${mName}`, kind, origin: `${originRel}#${mName}`, path: mSaved.rel, sha256: mSha, bytes: mBuf.length, name: mName };
      docAssets.push(assetRec);
      images.push(assetRec);
    }
    const rawMd = `${String(converted.text ?? '').replace(/\r\n/g, '\n').trimEnd()}\n`;
    const linkedMd = relinkMd(rawMd, target => (mediaMap.has(target) ? mediaMap.get(target) : null));
    const mdBuf = Buffer.from(linkedMd, 'utf8');
    const mdSaved = writeBatchFile(destAbs, mdTargetRel, mdBuf, allowedRoots, projectRoot);
    items.push({
      id: baseId, kind, role, ticket, title, origin: originRel, revision,
      original_path: origSaved.rel, original_sha256: origSha,
      readable_path: mdSaved.rel, readable_sha256: sha256Hex(mdBuf), readable_bytes: mdBuf.length,
      assets: docAssets, status: 'ok',
    });
    return { items, images, originals };
  }

  if (ACQUIRE_IMG_EXTS.has(ext)) {
    const imgSaved = writeBatchFile(destAbs, `media/${originRel}`, buf, allowedRoots, projectRoot);
    images.push({ id: baseId, kind, origin: originRel, path: imgSaved.rel, sha256: origSha, bytes: buf.length, name: path.posix.basename(originRel) });
    return { items, images, originals };
  }

  if (ACQUIRE_TEXT_EXTS.has(ext) || isTextUtf8(buf)) {
    const textSaved = writeBatchFile(destAbs, `readable/${originRel}`, buf, allowedRoots, projectRoot);
    items.push({
      id: baseId, kind, role, ticket, title, origin: originRel, revision,
      original_path: textSaved.rel, original_sha256: origSha,
      readable_path: textSaved.rel, readable_sha256: origSha, readable_bytes: buf.length,
      assets: [], status: 'ok',
    });
    return { items, images, originals };
  }

  const binSaved = writeBatchFile(destAbs, `originals/${originRel}`, buf, allowedRoots, projectRoot);
  originals.push({ id: baseId, kind, role, origin: originRel, path: binSaved.rel, sha256: origSha, bytes: buf.length });
  items.push({
    id: baseId, kind, role, ticket, title, origin: originRel, revision,
    original_path: binSaved.rel, original_sha256: origSha,
    readable_path: null, readable_sha256: null, readable_bytes: 0,
    assets: [], status: 'unreadable', error: `非文本二进制文件无法作为可读正文：${originRel}`,
  });
  return { items, images, originals };
}

/**
 * 统一取材入口（S03）：供 `/story init` 与原生 `fetch-source.mjs` 共用。
 * - 本地来源（`kind === 'local'`、显式 `sourceDir` 或非 `AR` 编号）严格离线，绝不访问外部系统；
 * - 外部来源（`AR*` 编号且未禁用网络）经目标仓 `adapters/scripts/story.js fetch` 拉取至授权 `destination`；
 * - 全部落盘受 `resolveAuthorizedPath` 约束，同名异版分开保留，`.docx` 经 `docx-svg.py` 拆出可读 `.md` 与独立图片；
 * - 不创建 `AR/story-src/state.json`，不建蓝图目录，不触发阶段推进。
 */
export function acquire(source, destination, options = null) {
  const projectRoot = path.resolve(source?.projectRoot || '.');
  const rawDest = typeof destination === 'string' ? destination : destination?.dir;
  const allowedRoots = options?.allowedRoots ?? (typeof destination === 'object' ? destination?.allowedRoots : null) ?? [projectRoot];
  const destAbs = resolveAuthorizedPath(projectRoot, allowedRoots, rawDest);
  const locator = String(source?.locator ?? source?.feature ?? '').trim();
  const feature = String(source?.feature ?? locator).trim();
  const requestedKind = String(source?.kind ?? 'auto').trim().toLowerCase();
  const explicitSourceDir = source?.sourceDir ? path.resolve(projectRoot, String(source.sourceDir)) : null;
  const isLocal = requestedKind === 'local'
    || Boolean(explicitSourceDir)
    || (requestedKind !== 'system' && !isSystemRequirement(locator));

  const acquiredAt = nowIso();
  fs.mkdirSync(destAbs, { recursive: true });
  const items = [], images = [], originals = [], missing = [];

  if (isLocal) {
    let srcDir = explicitSourceDir;
    if (!srcDir) {
      if (locator.startsWith('local:')) {
        srcDir = path.resolve(projectRoot, locator.slice('local:'.length));
      } else {
        const directCandidate = path.resolve(projectRoot, locator);
        if (locator && fs.existsSync(directCandidate)) {
          srcDir = directCandidate;
        } else {
          const paths = resolveProjectPaths(projectRoot, feature || locator);
          srcDir = paths.inboxDir;
        }
      }
    }
    if (!srcDir || !fs.existsSync(srcDir)) {
      missing.push({ kind: 'local_source', reason: `本地来源路径不存在：${srcDir ? relDisplay(projectRoot, srcDir) : locator}` });
      return {
        ok: true, mode: 'local', feature, locator, destination: relDisplay(projectRoot, destAbs),
        acquired_at: acquiredAt, items, images, originals, missing, remote_baseline: null,
      };
    }
    const stat = fs.lstatSync(srcDir);
    if (stat.isSymbolicLink()) {
      throw new MaterialError(`本地来源不允许符号链接：${relDisplay(projectRoot, srcDir)}`);
    }
    const files = stat.isFile() ? [srcDir] : walkLocalSourceDir(srcDir, destAbs);
    const baseDir = stat.isFile() ? path.dirname(srcDir) : srcDir;
    if (!files.length) {
      missing.push({ kind: 'local_source', reason: `本地来源目录尚无可读材料：${relDisplay(projectRoot, srcDir)}` });
    }
    for (const full of files) {
      const originRel = posix(path.relative(baseDir, full));
      const part = ingestFileIntoBatch({ projectRoot, destAbs, allowedRoots: [destAbs], fullPath: full, originRel, kind: 'local' });
      items.push(...part.items);
      images.push(...part.images);
      originals.push(...part.originals);
    }
    return {
      ok: true, mode: 'local', feature, locator, destination: relDisplay(projectRoot, destAbs),
      acquired_at: acquiredAt, items, images, originals, missing, remote_baseline: null,
    };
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
  const token = resolveSystemToken(projectRoot, source?.token ?? null);
  if (!token) {
    return {
      ok: false, status: 'waiting', reason: 'token_missing',
      unlock_condition: '缺少需求系统访问 Token（token.js 与 ~/.cac.json 均未提供），请配置凭证后继续。',
    };
  }
  const remoteOut = resolveAuthorizedPath(projectRoot, [destAbs], path.join(destAbs, 'remote'));
  fs.mkdirSync(remoteOut, { recursive: true });
  const run = spawnSync(
    process.execPath,
    [storyJs, 'fetch', ticket, token, '--project-root', projectRoot, '--out', remoteOut],
    { cwd: projectRoot, encoding: 'utf8', maxBuffer: 32 * 1024 * 1024, timeout: 120_000 },
  );
  const jsonLine = String(run.stdout ?? '').split(/\r?\n/).reverse().find(l => l.trim().startsWith('{'));
  let adapterOut = null;
  if (jsonLine) { try { adapterOut = JSON.parse(jsonLine); } catch { adapterOut = null; } }
  if (run.status !== 0 || (adapterOut && adapterOut.success === false)) {
    const errMsg = String(adapterOut?.error || run.stderr || run.stdout || `story.js fetch 退出码 ${run.status}`).replace(/[\r\n]+/g, ' ').trim();
    const isConflict = /conflict|版本冲突/i.test(errMsg);
    return {
      ok: false,
      status: 'waiting',
      reason: isConflict ? 'version_conflict' : 'source_fetch_failed',
      unlock_condition: `拉取外部单 ${ticket} 失败：${errMsg.slice(0, 380)}`,
      ...(isConflict && adapterOut?.remote_version ? { remote_version: adapterOut.remote_version } : {}),
    };
  }
  const receipt = readJsonOrNull(path.join(remoteOut, '.receipt.json')) ?? adapterOut ?? {};
  const fetchedAt = String(receipt.fetchedAt || adapterOut?.fetchedAt || acquiredAt);
  const rawItems = Array.isArray(receipt.items) ? receipt.items : (Array.isArray(adapterOut?.items) ? adapterOut.items : []);
  const paths = resolveProjectPaths(projectRoot, ticket);
  const existingMat = readJsonOrNull(paths.materialsPath);

  for (const row of rawItems) {
    const role = row?.role ? String(row.role) : null;
    if (role && !SYS_ROLES.has(role)) continue;
    const name = String(row?.name ?? '').trim();
    if (!name) continue;
    const status = String(row?.status ?? '').trim();
    if (status === 'absent') {
      missing.push({ kind: role || name, reason: String(row?.note || '系统上暂无该材料') });
      continue;
    }
    if (status === 'failed') {
      return {
        ok: false, status: 'waiting', reason: 'source_fetch_failed',
        unlock_condition: `拉取 ${role || name}（${row?.ticket || ticket}）失败：${String(row?.note || '读取故障')}`,
      };
    }
    let srcFile = path.join(remoteOut, name);
    if (!fs.existsSync(srcFile) && row?.saved) {
      const fromOut = path.join(remoteOut, String(row.saved));
      const fromFeat = path.resolve(paths.featureRoot, String(row.saved));
      if (fs.existsSync(fromOut)) srcFile = fromOut;
      else if (fs.existsSync(fromFeat)) srcFile = fromFeat;
    }
    if (!fs.existsSync(srcFile) && status === 'same') {
      // Adapter skipped writing because identical to existing local stored version; copy from local backup into batch destination
      const prev = existingMat?.schema === 1 && Array.isArray(existingMat.items)
        ? existingMat.items.filter(it => it?.kind === 'system' && it?.source?.role === role && it?.source?.ticket === row?.ticket).at(-1)
        : null;
      const candidate = prev?.source?.path ? path.join(paths.featureRoot, ...String(prev.source.path).split('/'))
        : (role === 'AR' && fs.existsSync(paths.storyPath) ? paths.storyPath : null);
      if (candidate && fs.existsSync(candidate) && fs.statSync(candidate).isFile()) {
        srcFile = candidate;
      }
    }
    if (!fs.existsSync(srcFile) || !fs.statSync(srcFile).isFile()) {
      missing.push({ kind: role || name, reason: `远端返回 ${status} 但未取得落盘文件 ${name}` });
      continue;
    }
    const part = ingestFileIntoBatch({
      projectRoot, destAbs, allowedRoots: [destAbs],
      fullPath: srcFile, originRel: name, kind: 'system',
      role, ticket: String(row?.ticket || ticket), title: row?.title ?? null, revision: fetchedAt,
    });
    items.push(...part.items);
    images.push(...part.images);
    originals.push(...part.originals);
  }

  let remoteBaseline = null;
  const okRemote = items.filter(it => it.kind === 'system' && it.status === 'ok' && it.readable_sha256);
  if (okRemote.length) {
    const primary = okRemote.find(it => it.role === 'AR') ?? okRemote[0];
    const baseSha = primary.role === 'AR'
      ? primary.readable_sha256
      : sha256Hex(canonicalJson(okRemote.map(it => [it.id, it.readable_sha256])));
    remoteBaseline = { revision: `${ticket}@${fetchedAt}`, sha256: baseSha };
  }
  return {
    ok: true, mode: 'system', feature: ticket, locator: ticket,
    destination: relDisplay(projectRoot, destAbs), acquired_at: acquiredAt,
    fetched_at: fetchedAt, parent_no: receipt.parentNo ?? adapterOut?.parentNo ?? null,
    rr_no: receipt.rrNo ?? adapterOut?.rrNo ?? null,
    items, images, originals, missing, remote_baseline: remoteBaseline,
  };
}
