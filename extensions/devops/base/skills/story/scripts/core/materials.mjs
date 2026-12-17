/** Unified materials owner: imports, materials.json (schema 1), image notes, retire, Maison materialization & S02 transition helpers. */
import * as crypto from 'node:crypto';
import * as fs from 'node:fs';
import * as path from 'node:path';
import { execFileSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import { loadNative, readBlueprint, sourcesIdentity } from '../../../../hooks/shared/framework-access.mjs';
import { blueprintKnowledge } from '../../../../hooks/shared/knowledge-application.mjs';
import { knowledgeRegistrations } from '../../../../hooks/shared/knowledge.mjs';
import { extensionRoot, featureRoot as resolveFeatureRoot, readJsonOrNull, relDisplay } from '../../../../hooks/shared/paths.mjs';
import {
  atomicWriteJson, canonicalJson, computeMaterialBasisFromDoc, isSystemRequirement, loadStateForFeature,
  readJson, readText, resolveProjectPaths, sha256Hex, SHELL, shellArg,
} from './next-driver.mjs';
import { imagesIn } from './figures.mjs';
import { inspectStoryQualificationReadOnly } from './review.mjs';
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

function loadStateSafe(projectRoot, feature, featureDir) {
  const paths = resolveProjectPaths(projectRoot, feature);
  if (featureDir) {
    paths.statePath = path.join(featureDir, 'AR', 'story-src', 'state.json');
    paths.legacyFlowPath = path.join(featureDir, 'AR', 'story-src', 'story-flow.json');
    paths.stateRel = relDisplay(paths.root, paths.statePath);
    paths.legacyFlowRel = relDisplay(paths.root, paths.legacyFlowPath);
  }
  return loadStateForFeature(paths);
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

function parseDocRefreshSections(docText) {
  const lines = String(docText ?? '').replace(/^\uFEFF/, '').split(/\r?\n/);
  const sections = [];
  let cur = null;
  for (const line of lines) {
    if (/^###\s+\S/.test(line.trim())) {
      if (cur) sections.push(cur);
      cur = { heading: line.trim(), lines: [] };
    } else if (cur) {
      cur.lines.push(line);
    }
  }
  if (cur) sections.push(cur);
  return sections;
}

function physicalLineCount(absPath) {
  if (!absPath || !fs.existsSync(absPath) || !fs.statSync(absPath).isFile()) return 0;
  const raw = fs.readFileSync(absPath, 'utf8');
  if (!raw) return 0;
  const trimmed = raw.endsWith('\n') ? raw.slice(0, -1) : raw;
  return trimmed.length ? trimmed.split(/\r?\n/).length : 0;
}

const MEETING_LINE_SPAN_RE = /(?:(?:raw|evidence)(?:\.md)?\s*[:：]?\s*|\.md:)(?:L|l)(\d+)(?:\s*[-–—~]\s*(?:L|l)?(\d+))?/g;

function collectPendingMeetings(paths, activeItems) {
  const meetings = activeItems.filter(i => String(i?.class ?? '').toUpperCase() === 'MEETING');
  if (!meetings.length) return [];
  const docRefreshPath = path.join(paths.srcDir, 'doc-refresh.md');
  const docText = fs.existsSync(docRefreshPath) ? fs.readFileSync(docRefreshPath, 'utf8') : '';
  const sections = parseDocRefreshSections(docText);
  const pending = [];
  for (const it of meetings) {
    const stableRef = `${it.id}@v${it.version}`;
    const readingPath = it.reading?.path ?? null;
    const evidencePath = it.evidence?.path ?? null;
    const rawAbs = readingPath ? path.join(paths.featureRoot, ...posix(readingPath).split('/')) : null;
    const maxLine = physicalLineCount(rawAbs);
    const evAbs = evidencePath ? path.join(paths.featureRoot, ...posix(evidencePath).split('/')) : null;
    const hasRegisteredEvidence = Boolean(evidencePath && evAbs && fs.existsSync(evAbs));
    let covered = false;
    let issueReason = null;
    if (maxLine < 1) {
      issueReason = `会议原件 ${readingPath ?? stableRef} 缺失或为空，无法校验行界`;
    } else {
      for (const sec of sections) {
        const nonEmptyLines = sec.lines.map(l => l.trim()).filter(Boolean);
        const body = sec.lines.join('\n');
        const mentionsMeeting = body.includes(stableRef)
          || (readingPath && body.includes(readingPath))
          || (evidencePath && body.includes(evidencePath));
        if (!mentionsMeeting) continue;
        if (nonEmptyLines.length < 2) {
          issueReason = `话题「${sec.heading}」仅提及 ${stableRef}，缺少按读会协议写清的判断或排除内容`;
          continue;
        }
        const matches = [...body.matchAll(MEETING_LINE_SPAN_RE)];
        if (!matches.length) {
          issueReason = `话题「${sec.heading}」提及 ${stableRef} 但缺少 raw.md / evidence.md 行号出处（如 raw L1–L2 或 raw.md:L1-L2）`;
          continue;
        }
        let secValid = true;
        for (const m of matches) {
          const full = m[0];
          const start = Number(m[1]);
          const end = m[2] !== undefined ? Number(m[2]) : start;
          if (/evidence/i.test(full) && !hasRegisteredEvidence) {
            issueReason = `话题「${sec.heading}」引用了 evidence 行界，但 ${stableRef} 尚未通过 --meeting-corrections 登记有效 evidence.md`;
            secValid = false;
            break;
          }
          if (!Number.isInteger(start) || !Number.isInteger(end) || start < 1 || end < start || end > maxLine) {
            issueReason = `话题「${sec.heading}」引用的行界 L${start}${m[2] !== undefined ? `-L${end}` : ''} 超出 ${readingPath} 实际行数（1..${maxLine}）`;
            secValid = false;
            break;
          }
        }
        if (secValid) {
          covered = true;
          break;
        }
      }
    }
    if (!covered) {
      pending.push({
        id: it.id,
        class: it.class,
        version: it.version,
        stable_ref: stableRef,
        source_path: it.source?.path ?? null,
        reading_path: readingPath,
        evidence_path: evidencePath,
        change: it.version > 1 ? 'replaced_meeting' : 'added_meeting',
        ...(issueReason ? { reason: issueReason } : {}),
      });
    }
  }
  return pending;
}

function checkMaterializationFreshness(paths, manifest) {
  if (!fs.existsSync(paths.materializationPath)) {
    return { status: 'missing', stale: [], error: null };
  }
  let doc;
  try {
    doc = JSON.parse(fs.readFileSync(paths.materializationPath, 'utf8').replace(/^\uFEFF/, ''));
  } catch (e) {
    return { status: 'corrupt', stale: [], error: `requirement-source-materialization.json 解析失败：${e?.message ?? e}` };
  }
  if (!doc || typeof doc !== 'object' || !Array.isArray(doc.items)) {
    return { status: 'corrupt', stale: [], error: 'requirement-source-materialization.json 缺少合法 items 数组' };
  }
  const { byPath } = registeredLookup(manifest);
  const currentBySourceId = new Map();
  const historyBySourceVer = new Map();
  for (const it of manifest.items ?? []) {
    if (it?.kind === 'answer') continue;
    const curShas = new Set([it.sha256, it.evidence?.sha256, it.reading?.sha256, it.source?.sha256, ...(it.assets ?? []).map(a => a.sha256)].filter(Boolean));
    currentBySourceId.set(it.id, { version: it.version, shas: curShas });
    for (const h of [...(it.history ?? []), it]) {
      const ver = h.version ?? it.version;
      const shas = new Set([h.sha256, h.evidence?.sha256, h.reading?.sha256, h.source?.sha256, ...(h.assets ?? []).map(a => a.sha256)].filter(Boolean));
      historyBySourceVer.set(`${it.id}@v${ver}`, shas);
    }
  }
  for (const [dp, d] of Object.entries(manifest.drafts ?? {})) {
    const sid = `draft:${dp}`;
    const versions = Array.isArray(d?.versions) ? d.versions : [];
    for (const v of versions) {
      const shas = new Set([v.current_sha256, v.readable?.sha256].filter(Boolean));
      historyBySourceVer.set(`${sid}@v${v.version}`, shas);
    }
    const last = versions.at(-1);
    if (last) {
      currentBySourceId.set(sid, { version: last.version, shas: new Set([last.current_sha256, last.readable?.sha256].filter(Boolean)) });
    }
  }
  const featRel = posix(path.relative(path.resolve(paths.root), path.resolve(paths.featureRoot)));
  const stale = [];
  for (const item of doc.items) {
    const rev = String(item?.provenance?.source_revision ?? '').trim();
    const itemSha = String(item?.source_sha256 ?? '').replace(/^sha256:/, '').trim() || null;
    const m = /^(.+)@v(\d+)$/.exec(rev);
    let sid = m ? m[1] : null;
    let ver = m ? Number(m[2]) : null;
    if (!sid && item?.source_ref) {
      const head = String(item.source_ref).replace(/\\/g, '/').split('#')[0];
      const rel = head.startsWith(`${featRel}/`) ? head.slice(featRel.length + 1) : head;
      const rec = byPath.get(rel);
      if (rec?.source_id && rec?.version) {
        sid = rec.source_id;
        ver = rec.version;
      }
    }
    if (!sid || !ver) continue;
    if (item?.pinned_version === true) {
      const pinnedShas = historyBySourceVer.get(`${sid}@v${ver}`);
      if (!pinnedShas || (itemSha && !pinnedShas.has(itemSha))) {
        stale.push({ item_id: item.item_id, source_id: sid, materialized_version: ver, change: 'pinned_version_invalid' });
      }
      continue;
    }
    const cur = currentBySourceId.get(sid);
    if (!cur) {
      stale.push({ item_id: item.item_id, source_id: sid, materialized_version: ver, change: 'retired_or_removed' });
    } else if (cur.version !== ver) {
      stale.push({ item_id: item.item_id, source_id: sid, materialized_version: ver, current_version: cur.version, change: 'version_replaced' });
    } else if (itemSha && !cur.shas.has(itemSha)) {
      stale.push({ item_id: item.item_id, source_id: sid, materialized_version: ver, current_version: cur.version, change: 'content_replaced' });
    }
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
  let invRead = { exists: false, data: null, error: null };
  if (fs.existsSync(invPath)) {
    try {
      invRead = { exists: true, data: JSON.parse(fs.readFileSync(invPath, 'utf8').replace(/^\uFEFF/, '')), error: null };
    } catch (e) {
      invRead = { exists: true, data: null, error: String(e?.message ?? e) };
    }
  }
  const invData = invRead.exists && !invRead.error && invRead.data && typeof invRead.data === 'object' && !Array.isArray(invRead.data) ? invRead.data : null;
  const invState = !invRead.exists ? 'missing'
    : invRead.error ? 'corrupt'
      : (!invData || !Array.isArray(invData.missing)) ? 'invalid'
        : (!basis || invData.basis !== basis) ? 'stale' : 'current';
  const invOk = invState === 'current';
  const hasValidAnswer = Boolean(gate?.id && gate?.decision && !gate?.pending_supplement
    && answers.some(a => a.id === gate.id && a.basis === gate.basis && a.choice === gate.decision));
  const changedSources = [];
  let confirmed = false;
  if (hasValidAnswer) {
    if (sameBasis) {
      confirmed = true;
    } else {
      if (Array.isArray(gate.confirmed_items)) {
        const curById = new Map(activeItems.map(i => [i.id, i]));
        const confById = new Map(gate.confirmed_items.map(i => [i.id, i]));
        for (const prev of gate.confirmed_items) {
          const cur = curById.get(prev.id);
          if (!cur) {
            changedSources.push({ id: prev.id, class: prev.class ?? null, change: 'removed', previous_version: prev.version });
          } else if (cur.version !== prev.version || cur.sha256 !== prev.sha256) {
            changedSources.push({
              id: prev.id, class: cur.class ?? prev.class ?? null, change: 'replaced',
              previous_version: prev.version, current_version: cur.version,
              source_path: cur.source?.path ?? null, reading_path: cur.reading?.path ?? null,
            });
          } else if (prev.reading_sha256 && cur.reading?.sha256 && cur.reading.sha256 !== prev.reading_sha256) {
            changedSources.push({
              id: prev.id, class: cur.class ?? prev.class ?? null, change: 'reading_changed',
              previous_version: prev.version, current_version: cur.version,
              source_path: cur.source?.path ?? null, reading_path: cur.reading?.path ?? null,
            });
          }
        }
        for (const cur of activeItems) {
          if (confById.has(cur.id)) continue;
          changedSources.push({
            id: cur.id, class: cur.class ?? null, change: 'added',
            current_version: cur.version,
            source_path: cur.source?.path ?? null, reading_path: cur.reading?.path ?? null,
          });
        }
      }
      if (invOk && invData.same_business_commitment === true && invData.confirmed_basis === gate.basis
        && invData.missing.length === 0 && String(invData.why ?? '').trim().length > 0) {
        confirmed = true;
      }
    }
  }
  const pq = state?.pending_question;
  const activePendingQuestion = Boolean(pq?.id && pq?.basis && pq.stage !== 'S5' && !(pq.id.startsWith('materials') && basis && pq.basis !== basis));
  const pendingSupplement = Boolean(!confirmed && sameBasis && gate?.pending_supplement);
  const pendingMeetings = (confirmed && !activePendingQuestion) ? collectPendingMeetings(paths, activeItems) : [];
  const matFreshness = (confirmed && !activePendingQuestion && !pendingMeetings.length && hasMat)
    ? checkMaterializationFreshness(paths, mat)
    : { status: 'unchecked', stale: [], error: null };
  const staleScopeItems = hasSystem ? matFreshness.stale : [];

  let scopeBlocker = null;
  if (!hasMat) {
    scopeBlocker = { next: 'import', reason: '尚未导入有效材料（AR/story-src/materials.json 缺失或为空），请先执行 import' };
  } else if (state?.update?.stage === 'inputs') {
    if (state.pending_question?.id && state.pending_question.stage === 'update') {
      scopeBlocker = { next: 'decide', reason: `update 阶段存在待用户答复的问题（${state.pending_question.id}），请先执行 decide` };
    } else if (state.update.pending_supplement) {
      scopeBlocker = { next: 'import', reason: 'update 阶段等待补充材料放入 inbox/ 并执行 import' };
    } else if (!(state.update.confirmed_basis && state.update.confirmed_basis === state.update.inputs_basis)) {
      scopeBlocker = { next: 'update --inputs', reason: 'update 阶段材料尚未确认，请先完成 update --inputs 与 decide' };
    }
  } else if (activePendingQuestion) {
    scopeBlocker = { next: 'decide', reason: `当前存在未答复的人工确认问题（${pq.id}，basis=${pq.basis}），未取得有效答复前禁止写入定界或发起新轮质询；请先执行 decide` };
  } else if (pendingSupplement) {
    scopeBlocker = { next: 'import', reason: '当前等待补充材料放入 inbox/ 并执行 import，材料未确认前禁止写入' };
  } else if (!confirmed) {
    const nextAction = invOk ? 'decide' : 'inventory';
    const changeDetail = changedSources.length ? `（变化来源：${changedSources.map(c => `${c.id}:${c.change}`).join('、')}）` : '';
    scopeBlocker = {
      next: nextAction,
      reason: `当前材料范围尚未完成有效确认${changeDetail}（inventory=${invState}），请先完成 ${nextAction === 'inventory' ? '材料盘点与确认' : '材料确认（decide）'}`,
    };
  } else if (pendingMeetings.length) {
    const details = pendingMeetings.map(m => `${m.stable_ref}${m.reason ? `（${m.reason}）` : ''}`).join('；');
    scopeBlocker = {
      next: 'read-meeting',
      reason: `存在尚未按读会协议记入 AR/story-src/doc-refresh.md 的会议材料：${details}；请先完成读会再继续`,
    };
  }

  let questioningBlocker = scopeBlocker;
  if (!questioningBlocker && hasSystem) {
    if (matFreshness.status === 'missing') {
      questioningBlocker = { next: 'import --scope', reason: '系统需求尚未生成来源物化（blueprint/requirement-source-materialization.json），请先执行 import --scope' };
    } else if (matFreshness.status === 'corrupt') {
      questioningBlocker = { next: 'import --scope', reason: `来源物化文件已损坏（${matFreshness.error}），请先修复或重新执行 import --scope` };
    } else if (matFreshness.stale.length) {
      questioningBlocker = {
        next: 'import --scope',
        reason: `现有来源物化包含已换版、已改写或已退役条目（${matFreshness.stale.map(x => `${x.item_id}:${x.source_id}@v${x.materialized_version}:${x.change}`).join('、')}），请先执行 import --scope 刷新受影响条目`,
      };
    }
  } else if (!questioningBlocker && !hasSystem && matFreshness.status === 'corrupt') {
    questioningBlocker = { next: 'import --scope', reason: `来源物化文件已损坏（${matFreshness.error}），请先修复或重新定界` };
  } else if (!questioningBlocker && !hasSystem && matFreshness.status === 'stale') {
    questioningBlocker = {
      next: 'import --scope',
      reason: `已有来源物化包含已换版或已退役条目（${matFreshness.stale.map(x => `${x.item_id}:${x.source_id}@v${x.materialized_version}:${x.change}`).join('、')}），请先刷新受影响条目`,
    };
  }

  return {
    mat, hasMat, basis, hasSystem, pendingSupplement, confirmed,
    activePendingQuestion,
    invOk, invState, invError: invRead.error ?? null, invData,
    changedSources, pendingMeetings, meetingAdditions: pendingMeetings,
    materializationStatus: matFreshness.status,
    materializationError: matFreshness.error,
    staleScopeItems,
    allStaleScopeItems: matFreshness.stale,
    scopeBlocker,
    questioningBlocker,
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
    paths.statePath = path.join(paths.srcDir, 'state.json');
  }
  const stRes = loadStateSafe(projectRoot, feature, featureDir);
  if (!stRes.ok) throw new MaterialError(`${stRes.error?.path ?? 'AR/story-src/state.json'}：${stRes.error?.observed || stRes.error?.rule || 'state.json 无法读取'}`);
  const readiness = evaluateMaterialReadiness(paths, stRes.state, manifest);
  if (readiness.scopeBlocker) {
    throw new MaterialError(`定界前材料准入未满足（已阻断，零写入）：${readiness.scopeBlocker.reason}`);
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
  const dir = ctx.featureRoot, stPath = path.join(dir, 'AR', 'story-src', 'state.json');
  const st = loadStateSafe(ctx.projectRoot, ctx.args?.feature ?? path.basename(dir), dir), files = [];
  if (!st.ok) return { files: [], problems: [`${st.error?.path ?? 'AR/story-src/state.json'}：${st.error?.observed || st.error?.rule || '状态文件无效'}`] };
  try { readMaterialManifest(dir); } catch (err) { return { files: [], problems: [err.message] }; }
  if (st.state?.answers?.length) files.push({ path: posix(path.relative(ctx.projectRoot, stPath)), sha256: `sha256:${sha(fs.readFileSync(stPath))}`, role: 'answer_record' });
  return { files, problems: [] };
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

export function basisDriftProblems(ctx) {
  const feature = ctx.args?.feature ?? path.basename(ctx.featureRoot);
  const st = loadStateSafe(ctx.projectRoot, feature, ctx.featureRoot);
  if (!st.ok) return [`${st.error?.path ?? 'AR/story-src/state.json'}：${st.error?.observed || st.error?.rule || '状态文件无效'}`];
  const basis = st.state?.story;
  if (!basis) return [];
  const now = currentBasis(ctx);
  if (now.problems.length) return now.problems;
  const out = [], was = basis.blueprint_ref ?? { revision: basis.blueprint_revision, artifact_sha256: basis.blueprint_sha256 };
  const again = '——按当前蓝图与来源同步 Story 里受影响的章节，再 `story-cli review --prepare` 定稿并交独立读者按当前正式全文复核（同父会话优先续接原读者），审查通过后跑 `story-cli publish --register` 重新登记';
  const short = x => String(x ?? '').replace(/^sha256:/, '').slice(0, 12);
  const bpChanged = (was.revision !== undefined && was.revision !== now.blueprint_ref?.revision)
    || (was.artifact_sha256 && was.artifact_sha256 !== now.blueprint_ref?.artifact_sha256);
  if (bpChanged) {
    const qual = inspectStoryQualificationReadOnly(resolveProjectPaths(ctx.projectRoot, feature), st.state);
    if (!qual.regCurrent || !qual.rev?.blueprint_reused) {
      if (was.revision !== undefined && was.revision !== now.blueprint_ref?.revision) out.push(`登记之后蓝图换了版本（登记时 r${was.revision}，现在 r${now.blueprint_ref?.revision}）${again}`);
      else out.push(`登记之后蓝图内容变了（版本仍是 r${was.revision}，内容摘要 ${short(was.artifact_sha256)} → ${short(now.blueprint_ref?.artifact_sha256)}）${again}`);
    }
  }
  if (basis.sources_sha256 && basis.sources_sha256 !== now.sources_sha256) out.push(`登记之后设计采用的来源或必读人答变了${again}`);
  if (basis.knowledge_sha256 && basis.knowledge_sha256 !== now.knowledge_sha256) out.push(`登记之后激活知识或知识原文变了${again}`);
  return out;
}

/** Authoritative CU UX image discovery: per-adopted-source & version occurrences returning `{ images, gaps }`, never guessing aliases/versions or fabricating UI behavior. */
export function resolveCuUxImages(root, bpFeatureDir, n, bp, unit, selected, explicitUx, { bpRead = null, parentFeature = null, hasStory = false } = {}) {
  const { blueprintRefAddress } = n.module('scripts/utils/change-unit-model.ts');
  const { currentScopeItems, requirementTraceability } = n.module('scripts/utils/blueprint-requirement-traceability.ts');
  const addressed = new Set((unit?.design_refs ?? []).map(r => blueprintRefAddress(r)));
  const traceRows = requirementTraceability(bp).filter(t => (t.blueprint_refs ?? []).some(ref => addressed.has(ref)));
  const tracedRefsByItem = new Map(traceRows.map(t => [t.item_id, t.blueprint_refs ?? []]));
  const isImg = p => /\.(png|jpe?g|webp|gif)$/i.test(p);
  const normRef = ref => String(ref ?? '').split('#')[0].replace(/\\/g, '/').trim();
  const cleanText = v => String(v ?? '').replace(/\s+/g, ' ').trim();
  const toRel = ref => {
    const bare = normRef(ref);
    if (!bare || path.isAbsolute(bare)) return '';
    return relDisplay(root, path.resolve(root, bare));
  };
  const cuIdLabel = unit?.change_unit_id ?? unit?.id ?? 'CU';
  const gaps = [];

  // Map blueprint facts by exact source_ref so each occurrence keeps its real design fact
  const factsByExactRef = new Map();
  const pushFact = (map, key, val) => {
    const txt = cleanText(val);
    if (!key || !txt) return;
    const list = map.get(key) ?? [];
    if (!list.includes(txt)) list.push(txt);
    map.set(key, list);
  };
  for (const fct of bp?.discovery?.facts ?? []) {
    const rawRef = cleanText(fct?.provenance?.source_ref);
    if (!rawRef) continue;
    const val = fct?.value || fct?.summary || '';
    pushFact(factsByExactRef, rawRef, val);
  }
  const selectedByAddr = new Map();
  for (const entry of selected ?? []) {
    const addr = entry?.address || (entry?.ref ? blueprintRefAddress(entry.ref) : '');
    if (addr && entry?.target && typeof entry.target === 'object') selectedByAddr.set(addr, entry.target);
  }
  const actionFromTarget = t => cleanText(t?.responsibility || t?.user_action || t?.behavior || t?.target_state || t?.delta || t?.summary || t?.description || '');

  // Authoritative adopted source_index files (ONLY adopted versions when Story/materials exist; never iterate historical versions!)
  const hasMatFile = Boolean(bpFeatureDir && fs.existsSync(path.join(bpFeatureDir, 'AR', 'story-src', 'materials.json')));
  let adoptedByPath = null;
  if ((hasStory || hasMatFile) && parentFeature) {
    const adoptedRes = resolveAdoptedMaterials(root, parentFeature, { designRead: bpRead });
    if (Array.isArray(adoptedRes.adopted_gaps) && adoptedRes.adopted_gaps.length) {
      gaps.push(...adoptedRes.adopted_gaps);
    }
    adoptedByPath = new Map();
    for (const f of adoptedRes.adoptedFiles ?? []) {
      if (!f?.path || f.reference) continue;
      const pRel = relDisplay(root, path.isAbsolute(f.path) ? f.path : path.resolve(root, f.path));
      if (!adoptedByPath.has(pRel)) adoptedByPath.set(pRel, { source_id: f.source_id || null, version: f.version ?? null, role: f.role || null, path: pRel });
    }
    for (const u of adoptedRes.adoptedPrototypes ?? []) {
      if (!u?.path) continue;
      const pRel = relDisplay(root, path.isAbsolute(u.path) ? u.path : path.resolve(root, u.path));
      if (!adoptedByPath.has(pRel)) adoptedByPath.set(pRel, { source_id: u.owner || null, version: u.version ?? null, role: 'asset', path: pRel });
    }
  }

  // Collect raw per-occurrence image references (preserving object ref, source ref, and real behavior without cross-occurrence borrowing)
  const occurrences = [];
  const occSeen = new Set();
  const addOcc = (rawRef, objectRef, behaviorText) => {
    const refStr = cleanText(rawRef);
    const bare = normRef(refStr);
    if (!bare) return;
    const rel = toRel(bare);
    if (!rel || !isImg(rel)) return;
    const factList = factsByExactRef.get(refStr) ?? [];
    const beh = cleanText(behaviorText) || factList.join('；');
    const key = `${rel}\0${refStr}\0${objectRef}\0${beh}`;
    if (occSeen.has(key)) return;
    occSeen.add(key);
    occurrences.push({ path: rel, ref: refStr, object_ref: objectRef, behavior: beh, explicit: false });
  };

  for (const item of currentScopeItems(bp)) {
    if (!tracedRefsByItem.has(item.item_id) || !item.source_ref) continue;
    const tracedTargets = (tracedRefsByItem.get(item.item_id) ?? []).map(a => selectedByAddr.get(a)).filter(Boolean);
    const tracedBeh = tracedTargets.map(actionFromTarget).filter(Boolean).join('；');
    addOcc(item.source_ref, `scope_item:${item.item_id}`, cleanText(item.summary || item.description || item.title) || tracedBeh);
  }
  addOcc(unit?.provenance?.source_ref, `cu:${cuIdLabel}`, unit?.purpose || unit?.summary || '');
  addOcc(unit?.source_ref, `cu:${cuIdLabel}`, unit?.purpose || '');
  for (const entry of selected ?? []) {
    const t = entry?.target;
    if (!t || typeof t !== 'object') continue;
    const act = actionFromTarget(t);
    const objRef = entry?.address || (entry?.ref ? blueprintRefAddress(entry.ref) : '') || t.node_id || t.id || cuIdLabel;
    addOcc(t?.provenance?.source_ref, objRef, act);
    addOcc(t?.source_ref, objRef, act);
  }

  const derivedPaths = new Set(occurrences.map(o => o.path));
  if (Array.isArray(explicitUx)) {
    const explicitNormSet = new Set();
    for (const u of explicitUx) {
      const rawPath = typeof u === 'string' ? u : u?.path;
      const cleanPath = cleanText(rawPath).replace(/\\/g, '/');
      if (!cleanPath) continue;
      const abs = path.isAbsolute(cleanPath) ? cleanPath : path.resolve(root, cleanPath);
      const rel = relDisplay(root, abs);
      if (rel.startsWith('..') || !fs.existsSync(abs) || !fs.statSync(abs).isFile() || !isImg(rel)) {
        gaps.push({ kind: 'missing_ux_file', path: rel, ref: cleanPath, object_ref: `cu:${cuIdLabel}`, reason: `显式 --ux 原型图路径无效或盘上缺失：${cleanPath}`, return_to: 'story' });
        continue;
      }
      explicitNormSet.add(rel);
      if (!derivedPaths.has(rel)) {
        gaps.push({
          kind: 'unmatched_cu_ux_image',
          path: rel,
          ref: cleanPath,
          object_ref: `cu:${cuIdLabel}`,
          reason: `显式 --ux 原型图 ${rel} 不属于当前 CU（${cuIdLabel}）的蓝图设计关系（禁止借用兄弟单元或凭 --ux 自造归属）`,
          return_to: 'design',
        });
      }
    }
    for (const reqPath of derivedPaths) {
      if (!explicitNormSet.has(reqPath)) {
        gaps.push({
          kind: 'missing_cu_ux_image',
          path: reqPath,
          ref: reqPath,
          object_ref: `cu:${cuIdLabel}`,
          reason: `显式 --ux 遗漏了当前 CU（${cuIdLabel}）蓝图设计关系所需的原型图 ${reqPath}`,
          return_to: 'story',
        });
      }
    }
  }

  // Validate each occurrence against disk + adopted version + non-empty real UI behavior; group by physical file preserving all behaviors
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
    const sourceIdVal = adopted?.source_id || null;
    const versionVal = adopted?.version ?? null;
    const ownerLabel = sourceIdVal
      ? `${sourceIdVal}${versionVal !== null && versionVal !== undefined ? `@v${versionVal}` : ''}`
      : (occ.explicit && occ.object_ref !== 'explicit:--ux' ? occ.object_ref : cuIdLabel);
    let entry = byFile.get(occ.path);
    if (!entry) {
      entry = { path: occ.path, owner: ownerLabel, source_id: sourceIdVal, version: versionVal, behaviors: [], occurrences: [] };
      byFile.set(occ.path, entry);
    }
    if (!entry.behaviors.includes(occ.behavior)) entry.behaviors.push(occ.behavior);
    entry.occurrences.push({
      source_id: sourceIdVal,
      owner: ownerLabel,
      version: versionVal,
      path: occ.path,
      ref: occ.ref,
      object_ref: occ.object_ref,
      behavior: occ.behavior,
    });
  }

  const images = [...byFile.values()].map(e => ({
    path: e.path,
    owner: e.owner,
    ...(e.source_id ? { source_id: e.source_id } : {}),
    ...(e.version !== null ? { version: e.version } : {}),
    behavior: e.behaviors.join('；'),
    occurrences: e.occurrences,
  }));
  return { images, gaps };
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
  let manifestError = null;
  if (manifest === 'broken' || manifest?.invalidSchema) {
    manifestError = manifest === 'broken'
      ? `${paths.featureRel}/AR/story-src/materials.json 解析失败（源损坏）`
      : `${paths.featureRel}/AR/story-src/materials.json schema 无效（仅支持 schema 1）`;
    adoptedGaps.push({ kind: 'manifest_error', feature, reason: manifestError, return_to: 'story' });
    return {
      adoptedMaterials: [], inventoryMaterials: [], adoptedPrototypes: [], availablePrototypes: [],
      adoptedFiles: reqFiles, conflictFiles, meetings: [], manifestDigest: null,
      manifest_error: manifestError, adopted_gaps: adoptedGaps,
    };
  }
  if (!manifest) {
    if (designRead && designRead.status && designRead.status !== 'ok') {
      adoptedGaps.push({ kind: 'design_source_error', feature, reason: `蓝图来源读取异常：${designRead.status}`, return_to: 'design' });
    }
    return {
      adoptedMaterials: [], inventoryMaterials: [], adoptedPrototypes: [], availablePrototypes: [],
      adoptedFiles: reqFiles, conflictFiles, meetings: [], manifestDigest: null,
      adopted_gaps: adoptedGaps,
    };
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
    if (!cleanRef || !t || t === '设计按这份材料理解系统约束' || bpRefNotes.has(cleanRef)) return;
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
  const readingNoteFor = (readingRel, relPath) => {
    const full = `${paths.featureRel}/${posix(relPath)}`;
    const bpHit = bpRefNotes.get(full) || bpRefNotes.get(posix(relPath));
    if (bpHit) return bpHit;
    if (readingRel) {
      const md = readText(path.join(paths.featureRoot, ...posix(readingRel).split('/')));
      if (md) {
        const base = path.posix.basename(relPath);
        const lines = md.split(/\r?\n/);
        for (let i = 0; i < lines.length; i += 1) {
          if (!lines[i].includes(base) && !lines[i].includes(posix(relPath))) continue;
          const m = /!\[([^\]]*)\]/.exec(lines[i]);
          if (m && m[1].trim() && m[1].trim() !== base) return m[1].trim();
          const prev = lines.slice(Math.max(0, i - 1), i).find(l => l.trim() && !l.trim().startsWith('#'));
          if (prev) return prev.trim();
        }
      }
    }
    return '';
  };

  const adoptedMaterials = [];
  const inventoryMaterials = [];
  const adoptedPrototypes = [];
  const availablePrototypes = [];
  const meetings = [];
  const seenAdoptedProto = new Set();
  const seenAvailProto = new Set();
  const protoEntry = (row, srcFlag, imageOnlyFlag, readingRel = null) => {
    const rel = `${paths.featureRel}/${posix(row.path)}`;
    const abs = path.join(paths.featureRoot, ...posix(row.path).split('/'));
    const sha = fileDigest(abs) || row.sha256 || '';
    return {
      path: rel,
      relPath: posix(row.path),
      sha256: sha,
      owner: row.source_id || null,
      version: row.version ?? null,
      caption: readingNoteFor(readingRel, row.path),
      imageOnly: imageOnlyFlag,
      source: srcFlag,
    };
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
        const imgSha = srcSha;
        const usedByBp = blueprintImagePaths.has(origRel) || adoptedUxKeys.has(vk);
        const usedByStory = storyImagePaths.has(origRel);
        const pRel = `${paths.featureRel}/${origRel}`;
        const protoKey = `${vk}:${pRel}`;
        const cap = readingNoteFor(null, origRel);
        if (usedByBp || usedByStory) {
          if (!seenAdoptedProto.has(protoKey)) {
            seenAdoptedProto.add(protoKey);
            adoptedPrototypes.push({
              path: pRel, relPath: origRel, sha256: imgSha, owner: s.source_id, version: v.version,
              caption: cap, imageOnly: false, source: usedByBp ? 'blueprint' : 'story',
            });
          }
        } else {
          if (!seenAvailProto.has(protoKey)) {
            seenAvailProto.add(protoKey);
            availablePrototypes.push({
              path: pRel, relPath: origRel, sha256: imgSha, owner: s.source_id, version: v.version,
              caption: cap,
            });
          }
        }
        continue;
      }

      const isAdopted = adoptedDocKeys.has(vk);
      const draftPath = isAdopted ? draftForVersion(s.source_id, v.version) : null;
      const entry = {
        id: s.source_id,
        kind: s.kind,
        class: s.class,
        version: v.version,
        sourcePath: srcPath,
        sourceSha: srcSha,
        sourceSha16: String(srcSha).slice(0, 16),
        readingPath,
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
          meetings.push({
            rawPath: readingPath || srcPath,
            originalPath: srcPath,
            evidencePath,
            adoptedCorrections: adoptedCorr,
            refreshPath: docRefreshRel,
            version: v.version,
          });
        }
      } else {
        inventoryMaterials.push(entry);
      }
      // 隶属于该文档/会议/IMAGES 版本的嵌套图片资产
      for (const aRow of assetRows) {
        if (aRow.source_id !== s.source_id || aRow.version !== v.version) continue;
        const aSha = (fileDigest(path.join(paths.featureRoot, ...posix(aRow.path).split('/'))) || aRow.sha256 || '');
        const pRel = `${paths.featureRel}/${posix(aRow.path)}`;
        const protoKey = `${vk}:${pRel}`;
        const usedBp = blueprintImagePaths.has(aRow.path);
        const usedStory = storyImagePaths.has(aRow.path);
        if (usedBp || usedStory) {
          if (!seenAdoptedProto.has(protoKey)) {
            seenAdoptedProto.add(protoKey);
            adoptedPrototypes.push(protoEntry(aRow, usedBp ? 'blueprint' : 'story', !isAdopted, readingRel));
          }
        } else if (!seenAvailProto.has(protoKey)) {
          seenAvailProto.add(protoKey);
          availablePrototypes.push({
            path: pRel, relPath: posix(aRow.path), sha256: aSha, owner: s.source_id, version: v.version,
            caption: readingNoteFor(readingRel, aRow.path),
          });
        }
      }
    }
  }
  // 兜底：若蓝图直接引用了 `reqFiles` 中的图片叶子但未归入上述遍历（如共享去重 `source_id: null`），也确保纳入 `adoptedPrototypes`
  for (const f of reqFiles) {
    if (f?.role !== 'image' || !f?.path) continue;
    const relPath = featRelOf(f.path), fullRel = `${paths.featureRel}/${relPath}`;
    const vk = `${f.source_id ?? ''}@${f.version ?? ''}`;
    const protoKey = `${vk}:${fullRel}`;
    if (seenAdoptedProto.has(protoKey) || [...seenAdoptedProto].some(k => k.endsWith(`:${fullRel}`))) continue;
    const sha = fileDigest(path.join(paths.root, ...posix(f.path).split('/'))) || String(f.sha256 ?? '').replace(/^sha256:/, '');
    seenAdoptedProto.add(protoKey);
    const parentAdopted = Boolean(f.source_id && f.version != null && adoptedDocKeys.has(`${f.source_id}@${f.version}`));
    adoptedPrototypes.push({
      path: fullRel, relPath, sha256: sha, owner: f.source_id ?? null, version: f.version ?? null,
      caption: readingNoteFor(null, relPath), imageOnly: !parentAdopted, source: 'blueprint',
    });
  }
  const adoptedPathSet = new Set(adoptedPrototypes.map(a => a.path));
  const filteredAvailable = availablePrototypes.filter(a => !adoptedPathSet.has(a.path));
  return {
    adoptedMaterials,
    inventoryMaterials,
    adoptedPrototypes,
    availablePrototypes: filteredAvailable,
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
