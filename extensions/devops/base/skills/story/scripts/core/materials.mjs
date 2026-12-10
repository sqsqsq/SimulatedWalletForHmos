/** Unified materials owner: imports, materials.json (schema 1 + legacy schema 5 read), image notes, retire, Maison materialization & S02 transition helpers. */
import * as crypto from 'node:crypto';
import * as fs from 'node:fs';
import * as path from 'node:path';
import { execFileSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import { loadNative, readBlueprint, readSourceFiles, relatedStories, sourcesIdentity } from '../../../../hooks/shared/framework-access.mjs';
import { blueprintKnowledge } from '../../../../hooks/shared/knowledge-application.mjs';
import { knowledgeRegistrations } from '../../../../hooks/shared/knowledge.mjs';
import { extensionRoot, featureRoot as resolveFeatureRoot, readJsonOrNull, relDisplay } from '../../../../hooks/shared/paths.mjs';
import { queryFlowStatus } from './flow/client.mjs';
import { atomicWriteJson, canonicalJson, loadStateForFeature, materialGateState, resolveProjectPaths, sha256Hex } from './next-driver.mjs';
import { ledgerDigestProblems, readJson, readText, requirementContext, SHELL, shellArg } from './story/context.mjs';
import { canonicalStoryBytes, diagramsOf, diagramTopic, imagesIn, readablePaths } from './figures.mjs';
import { markdownLinks, markdownTarget } from './story-check.mjs';
import { materialSet, originRows, relFromStory, upstreamDocs } from './story/sources.mjs';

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
  if (featureDir) paths.statePath = path.join(featureDir, 'AR', 'story-src', 'state.json');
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

function relinkMd(text, mover) {
  return text.split(/(?<=\n)/).map((line) => {
    const links = markdownLinks(line);
    if (!links.length) return line;
    let out = line;
    for (let i = links.length - 1; i >= 0; i -= 1) {
      const { start, end, target } = links[i];
      if (!isLocalRef(target)) continue;
      const cut = target.search(/[?#]/), next = mover(decodeURIComponent(cut >= 0 ? target.slice(0, cut) : target));
      if (next !== null) out = out.slice(0, start) + markdownTarget(next, cut >= 0 ? target.slice(cut) : '') + out.slice(end);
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
    return (!e.name.startsWith('.') && e.name.toLowerCase() !== 'readme.md') ? [full] : [];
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
  if ((d?.schema === 1 && Array.isArray(d.items)) || (d?.schema === 5 && Array.isArray(d.sources))) return d;
  throw new MaterialError(`AR/story-src/materials.json schema=${d?.schema ?? '缺失'}，不兼容当前版本`);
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

export function importSources(projectRoot, feature, { featureDir: explicitDir = null } = {}) {
  const featureDir = explicitDir ? path.resolve(explicitDir) : resolveFeatureRoot(projectRoot, feature);
  const existing = readMaterialManifest(featureDir);
  if (existing?.schema === 5) throw new MaterialError('materials.json 为旧版 schema 5；请重新初始化或迁移');
  const manifest = existing ?? { schema: 1, feature, digest: null, items: [], drafts: {}, notes: {} };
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
  for (const [key] of keyMap) {
    const r = receipts[key], cls = r?.role ?? classify[key];
    if (cls === 'MEETING') continue;
    const sid = r ? `system:${r.role}:${r.ticket}` : `local:${key}`, prev = manifest.items.find(it => it.id === sid);
    if (prev && prev.class !== cls) problems.push(`「${key}」已作为 ${prev.class} 导入（${sid}），不可直接改归为 ${cls}`);
  }
  if (problems.length) throw new MaterialError(problems.join('\n'));

  const planned = new Map(), imported = [], reused = [], meetings = [];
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
    if (cur && (cur.source?.sha256 === origSha || (cur.kind === 'system' && [cur, ...(cur.history ?? [])].some(v => v.source?.inbox_path === key && v.source?.sha256 === origSha)))) {
      reused.push({ file: key, id: sid, version: cur.version }); continue;
    }
    const label = uniqueLabel(manifest.items, sid, r ? `${r.role}-${r.ticket}` : path.posix.basename(key, path.posix.extname(key)), planned);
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
    imported.push(key);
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
  return { ok: true, feature, digest: manifest.digest, imported, reused, meetings, drafts, held, direct };
}

export function previewSource(filePath) {
  const full = path.resolve(filePath);
  if (!fs.existsSync(full) || !fs.statSync(full).isFile()) throw new MaterialError(`「${filePath}」不存在`);
  return path.extname(full).toLowerCase() === '.docx' ? runDocxSvg(['--preview', full])
    : { ok: true, file: path.basename(full), kind: 'text', text: fs.readFileSync(full, 'utf-8'), images: [] };
}

function updateImageNote(projectRoot, feature, targetArg, field, value, { featureDir: explicitDir = null } = {}) {
  const featureDir = explicitDir ? path.resolve(explicitDir) : resolveFeatureRoot(projectRoot, feature);
  const target = path.isAbsolute(targetArg) ? path.resolve(targetArg) : path.resolve(projectRoot, targetArg);
  if (!fs.existsSync(target) || !IMG_EXTS.has(path.extname(target).toLowerCase())) throw new MaterialError(`读不到合法图片：${targetArg}`);
  if (![path.resolve(featureDir, 'assets'), path.resolve(featureDir, 'AR', 'story-src', 'meetings')].some(r => target.startsWith(r + path.sep) || target === r)) {
    throw new MaterialError('只能为导入后落在 assets/ 或 meetings/ 的图写说明');
  }
  const manifest = readMaterialManifest(featureDir) ?? { schema: 1, feature, digest: null, items: [], drafts: {}, notes: {} };
  const sha = sha256Hex(fs.readFileSync(target));
  manifest.notes = manifest.notes ?? {};
  const entry = { ...(manifest.notes[sha] ?? {}) };
  if (value === null) delete entry[field]; else entry[field] = value;
  if (Object.keys(entry).length) manifest.notes[sha] = entry; else delete manifest.notes[sha];
  atomicWriteJson(path.join(featureDir, 'AR', 'story-src', 'materials.json'), manifest);
  return { ok: true, sha256: sha, note: entry };
}
export const captionImage = (r, f, img, cap, o) => updateImageNote(r, f, img, 'caption', String(cap ?? '').trim() || (() => { throw new MaterialError('缺 --caption'); })(), o);
export const markImageUnused = (r, f, img, rsn, o) => updateImageNote(r, f, img, 'unused', String(rsn ?? '').trim() || (() => { throw new MaterialError('缺 --unused'); })(), o);
export const markImageUsed = (r, f, img, o) => updateImageNote(r, f, img, 'unused', null, o);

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

function registeredLookup(manifest) {
  const byPath = new Map(), acquired = new Map();
  if (manifest?.schema === 1) {
    for (const it of manifest.items ?? []) {
      const add = (p, role, sha, kind, origin, ver, ref) => p && byPath.set(p, { path: p, role, sha256: sha, source_id: it.id, kind, dir: it.dir, version: ver, origin, acquired_at: it.acquired_at, ...(ref ? { reference: ref } : {}) });
      for (const h of [...(it.history ?? []), it]) {
        const ver = h.version ?? it.version;
        acquired.set(`${it.id}@${ver}`, h.acquired_at ?? it.acquired_at ?? '');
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
  for (const s of manifest?.sources ?? []) for (const v of s.versions ?? []) acquired.set(`${s.source_id}@${v.version}`, v.acquired_at ?? '');
  for (const [t, d] of Object.entries(manifest?.drafts ?? {})) for (const v of d.versions ?? []) acquired.set(`draft:${t}@${v.version}`, v.generated_at ?? '');
  for (const r of manifest?.files ?? []) if (r?.path) byPath.set(r.path, r);
  return { byPath, acquired };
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
      provenance: { source_kind: sourceKind, source_ref: sourceRef, ...(rec.source_id && rec.version ? { source_revision: `${rec.source_id}@v${rec.version}` } : {}), observed_at: String(acquired.get(`${rec.source_id}@${rec.version}`) || rec.acquired_at || nowIso()), evidence_strength: 'observed', extraction_method: rec.kind === 'answer' ? 'recorded_user_reply' : 'imported_file_observation' },
      authority: { owner: String(item.authority.owner).trim(), formality: item.authority.formality },
    };
    return { entry, row: rec };
  });
}

export function materializeScope(projectRoot, feature, wanted, { blueprintId = feature, componentId = null, featureDir: explicitDir = null } = {}) {
  const featureDir = explicitDir ? path.resolve(explicitDir) : resolveFeatureRoot(projectRoot, feature);
  const filled = fillScopeItems(featureDir, projectRoot, wanted), items = filled.map(f => f.entry);
  const hasSystem = filled.some(({ row }) => row.kind === 'system' || (row.components ?? []).some(c => String(c).startsWith('system:')));
  if (!hasSystem && !componentId) return { ok: true, current_scope_items: items };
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

export function flowMaterials(ctx) {
  const dir = ctx.featureRoot, feat = ctx.args?.feature ?? path.basename(dir);
  if (!fs.existsSync(path.join(dir, 'AR', 'story-src', 'state.json')) && fs.existsSync(path.join(dir, 'AR', 'story-src', 'story-flow.json'))) {
    return queryFlowStatus(ctx.projectRoot, feat, { timeoutMs: 120000, materialsOnly: true, featureDir: dir });
  }
  const paths = { ...resolveProjectPaths(ctx.projectRoot, feat), materialsPath: path.join(dir, 'AR', 'story-src', 'materials.json') };
  const st = loadStateSafe(ctx.projectRoot, feat, dir), gs = materialGateState(paths, st?.state);
  return { data: { material_confirmed: gs.confirmed, pending_supplement: gs.pendingSupplement, required_answers: { exported: { files: [] }, problems: [] } }, error: null };
}

export function requiredAnswers(ctx) {
  const dir = ctx.featureRoot, stPath = path.join(dir, 'AR', 'story-src', 'state.json'), flowPath = path.join(dir, 'AR', 'story-src', 'story-flow.json');
  if (!fs.existsSync(stPath) && fs.existsSync(flowPath)) {
    const fm = flowMaterials(ctx), ra = fm?.data?.required_answers;
    return { files: (ra?.exported?.files ?? []).map(f => ({ ...f, path: posix(path.relative(ctx.projectRoot, path.join(dir, ...String(f.path ?? '').split('/')))), sha256: String(f.sha256 ?? '').startsWith('sha256:') ? f.sha256 : `sha256:${f.sha256}` })), problems: [...(fm?.error ? [fm.error] : []), ...(ra?.problems ?? []).map(p => `必读人答：${p}`)] };
  }
  const st = loadStateSafe(ctx.projectRoot, ctx.args?.feature ?? path.basename(dir), dir), files = [];
  if (st?.state?.answers?.length) files.push({ path: posix(path.relative(ctx.projectRoot, stPath)), sha256: `sha256:${sha(fs.readFileSync(stPath))}`, role: 'answer_record' });
  const manifest = readJsonOrNull(path.join(dir, 'AR', 'story-src', 'materials.json'));
  if (manifest?.schema === 5) {
    const latest = (manifest.sources ?? []).find(s => s.kind === 'answer')?.versions?.at(-1), rPath = latest?.readable?.path ?? latest?.original?.path;
    if (rPath && fs.existsSync(path.join(dir, ...rPath.split('/')))) {
      files.push({ path: posix(path.relative(ctx.projectRoot, path.join(dir, ...rPath.split('/')))), sha256: `sha256:${sha(fs.readFileSync(path.join(dir, ...rPath.split('/'))))}`, role: 'answer' });
    }
  }
  return { files, problems: [] };
}

export function designSource(ctx) {
  if (dsCache.has(ctx)) return dsCache.get(ctx);
  const problems = [], id = ctx.args.feature;
  const read = fs.existsSync(path.join(ctx.featureRoot, 'blueprint', 'component-blueprint.yaml')) ? readBlueprint(ctx.projectRoot, id, 'draft', id) : { status: 'missing' };
  const answers = ctx.projectRoot ? requiredAnswers(ctx) : { files: [], problems: [] };
  const out = { blueprint: null, ref: null, adopted: null, problems, read, answers };
  problems.push(...answers.problems);
  if (read.status === 'missing') problems.push(`蓝图 ${id} 还没建立`);
  else if (read.status !== 'ok') problems.push(`蓝图 ${id}：原生读取 ${read.status}`);
  else if (read.consumption?.status !== 'ok') problems.push(`蓝图 ${id} 没有采用本需求的来源：${(read.consumption?.issues ?? []).map(i => i.message).join('；')}`);
  else if (read.projection?.status !== 'valid') problems.push(`蓝图 ${id} 的评审投影 ${read.projection?.path} ${read.projection?.status}`);
  else {
    Object.assign(out, { blueprint: read.blueprint, ref: read.blueprint_ref, projection: read.projection.path, canonical: read.canonical_path, admitted: read.admitted === true, storyGaps: read.story_gaps ?? [], nativeIssues: (read.issues ?? []).map(i => `${i.code ?? i.id ?? 'issue'}${i.path ? ` @${i.path}` : ''}：${i.message ?? ''}`), adopted: { ...read.source_index, own: read.source_index.requirements[0] ?? null, answers: answers.files } });
  }
  dsCache.set(ctx, out);
  return out;
}

export const designStatusLines = s => (!s?.ref ? [] : [`蓝图 ${s.ref.blueprint_id} r${s.ref.revision}：${s.admitted ? '已准入' : '草稿，未准入'}；原生问题 ${s.nativeIssues?.length ?? 0} 条`, ...(s.nativeIssues ?? []).map(i => `  - ${i}`)]);

export function currentBasis(ctx) {
  const source = designSource(ctx), a = source.adopted;
  const rows = knowledgeRegistrations(ctx.projectRoot).map((r) => {
    let bytes = null; try { bytes = fs.readFileSync(path.join(extensionRoot(ctx.projectRoot), ...r.file.split('/'))); } catch {}
    return { file: r.file, audience: r.audience, summary: r.summary, sha256: bytes === null ? null : sha(bytes) };
  });
  return { problems: source.problems, blueprint_ref: source.ref, sources_sha256: a ? sourcesIdentity([...a.sources, ...(a.own?.files ?? []), ...a.projectFiles, ...a.authorityFiles, ...a.answers]) : null, knowledge_sha256: sha(JSON.stringify(rows)) };
}

export function basisDriftProblems(ctx) {
  const st = loadStateSafe(ctx.projectRoot, ctx.args?.feature ?? path.basename(ctx.featureRoot), ctx.featureRoot), flow = readJson(ctx.flowPath, null);
  const basis = st?.state?.story ?? (flow?.status === 'story_written' ? flow.story_basis : null);
  if (!basis) return flow?.status === 'story_written' ? ['AR/story-src/story-flow.json：缺 story_basis'] : [];
  const now = currentBasis(ctx);
  if (now.problems.length) return now.problems;
  const out = [], was = basis.blueprint_ref ?? { revision: basis.blueprint_revision, artifact_sha256: basis.blueprint_sha256 };
  const again = '——按当前蓝图与来源同步 Story 里受影响的章节，再 `story-cli review --prepare` 定稿并交独立读者按当前正式全文复核（同父会话优先续接原读者），审查通过后跑 `story-cli publish --register` 重新登记';
  const short = x => String(x ?? '').replace(/^sha256:/, '').slice(0, 12);
  if (was.revision !== undefined && was.revision !== now.blueprint_ref?.revision) out.push(`登记之后蓝图换了版本（登记时 r${was.revision}，现在 r${now.blueprint_ref?.revision}）${again}`);
  else if (was.artifact_sha256 && was.artifact_sha256 !== now.blueprint_ref?.artifact_sha256) out.push(`登记之后蓝图内容变了（版本仍是 r${was.revision}，内容摘要 ${short(was.artifact_sha256)} → ${short(now.blueprint_ref?.artifact_sha256)}）${again}`);
  if (basis.sources_sha256 && basis.sources_sha256 !== now.sources_sha256) out.push(`登记之后设计采用的来源或必读人答变了${again}`);
  if (basis.knowledge_sha256 && basis.knowledge_sha256 !== now.knowledge_sha256) out.push(`登记之后激活知识或知识原文变了${again}`);
  return out;
}

export function knowledgeJudgmentLines(projectRoot, blueprint) {
  const judged = blueprintKnowledge(projectRoot, blueprint);
  const what = d => (d.kind === 'patterns' ? '模式' : d.domain ? '整域' : d.unit);
  return { rows: judged.rows.map(d => `- \`${d.source_ref}\`（${what(d)}）→ ${d.outcome}：${d.rationale ?? ''}${d.target_refs.length ? `；落在 ${d.target_refs.join('、')}` : ''}`), problems: judged.problems };
}

export function storyInputs(ctx, { origins = null } = {}) {
  const srcDir = ctx.srcDir ?? path.join(ctx.featureRoot, 'AR', 'story-src'), set = materialSet({ ...ctx, srcDir }), src = designSource(ctx), status = designStatusLines(src);
  const feature = ctx.args.feature, featDir = resolveFeatureRoot(ctx.projectRoot, feature), { images, gap } = imagesIn(readJsonOrNull(path.join(featDir, 'AR', 'story-src', 'materials.json')));
  const imgLines = ['## 4a. 材料里的图', '', ...(gap ? [gap] : !images.length ? ['材料清单里现在没有图片。'] : ['一张图一项（按 `phases/story-write.md` 图片方法写进正文，不用跑 `--unused`，恢复跑 `--used`）。', '', ...images.flatMap((img, i) => {
    const readable = readablePaths(featDir, img.paths), main = readable[0], fRel = relDisplay(ctx.projectRoot, featDir), cap = String(img.caption ?? '').trim(), un = String(img.unused ?? '').trim();
    const aliases = img.paths.filter(p => p !== main), impPy = relDisplay(ctx.projectRoot, path.join(path.dirname(fileURLToPath(import.meta.url)), 'import_sources.py'));
    return main ? [`- \`![${cap || '这张图是什么'}](${markdownTarget(relFromStory(main))})\`${cap ? '' : ' ← **没有说明**'}${un ? ` ← **已登记不用**：${un}` : ' ← 还没登记取舍'}`, ...(aliases.length ? [`  同一张图的其它落点：${aliases.join('、')}（**是同一张，只引一次**）`] : []), '', `  \`\`\`${SHELL}`, `  python ${impPy} --feature ${shellArg(feature)} --caption-image ${shellArg(`${fRel}/${main}`)} ${un ? '--used' : '--unused "<为什么它不属于本需求>"'}`, '  ```', '']
      : [`- **${cap || `第 ${i + 1} 张图`}**：登记的落点一个都读不到（${img.paths.join('、')}）`, ''];
  })])];
  const upDocs = upstreamDocs(ctx);
  const upLines = ['## 4b. 上游里的图（在 story 里的去向）', '', ...(!upDocs.length ? ['材料索引里没有系统设计来源的阅读稿——上游里有没有图、各讲什么，现在给不出来。'] : upDocs.flatMap(([label, text, rel]) => {
    const ds = diagramsOf(text);
    return ds.length ? [`原件在 \`${rel}\`：`, ...ds.flatMap(d => [`- **${label} ${d.id}**（${diagramTopic(d)}）——原件 \`${rel}\` 第 ${d.at.from}–${d.at.to} 行；\`- 承接上游图：${label} ${d.id}\``, '', '````mermaid', ...d.lines, '````', ''])] : [`${label}（\`${rel}\`）里现在没有图。`];
  }))];
  const graphs = (src.blueprint?.generated_graphs ?? []).filter(g => g?.graph_id && typeof g.content === 'string');
  const judged = src.blueprint ? knowledgeJudgmentLines(ctx.projectRoot, src.blueprint) : null;
  const ux = [...new Set((set?.origins ?? []).filter(o => o.class === 'UX').flatMap(o => o.readable_paths ?? []))];
  return [
    ...(status.length ? ['## 设计状态', '', ...status, ''] : []),
    '## 4. 材料与来源', '', ...(origins ?? originRows({ ...ctx, srcDir })), '',
    ...(ux.length ? [`界面交互说明在 ${ux.map(r => `\`${r}\``).join('、')}`, ''] : []),
    ...imgLines, '', ...upLines, '',
    ...(graphs.length ? ['## 4c. 蓝图生成图（参考）', '', `蓝图 r${src.ref?.revision} 的生成图：`, '', ...graphs.flatMap(g => [`- **${g.graph_id}**`, '', '````mermaid', ...g.content.trim().split(/\r?\n/), '````', ''])] : []),
    ...(src.blueprint && src.projection ? ['## 4d. 设计参考与知识判断', '', `设计参考是 \`${src.projection}\`（蓝图 r${src.ref?.revision} 的原生评审投影），canonical 在 \`${src.canonical}\``, '', ...(judged?.rows?.length ? judged.rows : ['蓝图里还没有知识判断。']), ...(judged?.problems ?? []).map(p => `- **设计缺口**：${p}`)] : []),
  ];
}

export function unitSources(projectRoot, feature, known = null) {
  const related = relatedStories(projectRoot, feature, known);
  const out = { status: related.status, documents: new Map(), excluded: new Map(), stories: [], problems: [...related.problems], blueprint: related.blueprint };
  const read = readSourceFiles(projectRoot, related.sources);
  for (const [at, why] of read.excluded) { out.problems.push(`采用来源 ${at}：${why}`); out.excluded.set(at, why); }
  for (const f of read.files) if (/\.md$/i.test(f.file_path)) out.documents.set(f.file_path, f.bytes.toString('utf-8').replace(/^\uFEFF/, ''));
  for (const r of related.requirements) {
    const ctx = requirementContext(projectRoot, path.join(projectRoot, ...r.root.split('/'))), flow = readJson(ctx.flowPath, null);
    const hasWritten = flow?.status === 'story_written' || Boolean(loadStateSafe(projectRoot, r.requirement, ctx.featureRoot)?.state?.story);
    const entry = { ...r, ctx, story: `${r.root}/AR/story.md`, ...(hasWritten ? { state: 'current', why: [] } : { state: 'unwritten', why: ['Story 未登记'] }) };
    if (hasWritten) {
      const stateStory = loadStateSafe(projectRoot, r.requirement, ctx.featureRoot)?.state?.story, basis = flow?.story_basis;
      if (!stateStory && flow?.status === 'story_written' && (!basis?.files || !basis?.blueprint_ref || !basis?.sources_sha256)) {
        entry.state = 'broken';
        entry.why = ['流程契约记着已成文登记，登记数据不完整（缺文件指纹或成文依据）——需求负责方按当前内容重新登记'];
      } else {
        const ds = designSource(ctx), stale = [...ds.problems, ...(ds.adopted?.own ? readSourceFiles(projectRoot, [...ds.adopted.own.files, ...ds.adopted.answers]).problems : []), ...ledgerDigestProblems(ctx), ...basisDriftProblems(ctx)];
        if (stale.length) { entry.state = stale.some(x => ds.problems.includes(x)) ? 'broken' : 'stale'; entry.why = stale; }
      }
    }
    out.stories.push(entry);
    if (entry.state === 'broken') out.problems.push(...entry.why.map(w => `关联需求 ${r.requirement}：${w}`));
    if (entry.state === 'current') out.documents.set(entry.story, (canonicalStoryBytes(ctx.featureRoot).text ?? readText(ctx.storyPath) ?? '').replace(/^\uFEFF/, ''));
    else out.excluded.set(entry.story, entry.why.join('；'));
  }
  return out;
}

function collectSourceStrings(val, out = new Set()) {
  if (!val) return out;
  if (Array.isArray(val)) { for (const v of val) collectSourceStrings(v, out); return out; }
  if (typeof val === 'object') {
    for (const [k, v] of Object.entries(val)) {
      if ((k === 'source_ref' || k === 'source') && typeof v === 'string' && v.trim()) out.add(v.trim());
      else collectSourceStrings(v, out);
    }
  }
  return out;
}

/** Authoritative CU UX image discovery (Q2/R2): CU design_refs traceability + selected/CU provenance + explicit --ux. */
export function resolveCuUxImages(root, bpFeatureDir, n, bp, unit, selected, explicitUx) {
  const { blueprintRefAddress } = n.module('scripts/utils/change-unit-model.ts');
  const { currentScopeItems, requirementTraceability } = n.module('scripts/utils/blueprint-requirement-traceability.ts');
  const addressed = new Set((unit?.design_refs ?? []).map(r => blueprintRefAddress(r)));
  const tracedIds = new Set(requirementTraceability(bp).filter(t => (t.blueprint_refs ?? []).some(ref => addressed.has(ref))).map(t => t.item_id));
  const cuRaw = new Set();
  for (const item of currentScopeItems(bp)) if (tracedIds.has(item.item_id) && item.source_ref) cuRaw.add(String(item.source_ref).trim());
  if (unit?.provenance?.source_ref) cuRaw.add(String(unit.provenance.source_ref).trim());
  for (const entry of selected ?? []) collectSourceStrings(entry?.target, cuRaw);

  const cuFilePaths = new Set();
  for (const raw of [...cuRaw]) {
    const bare = String(raw).split('#')[0].replace(/\\/g, '/').trim();
    if (!bare) continue;
    cuRaw.add(bare);
    if (!path.isAbsolute(bare)) cuFilePaths.add(relDisplay(root, path.resolve(root, bare)));
  }

  const mat = readJsonOrNull(path.join(bpFeatureDir, 'AR', 'story-src', 'materials.json'));
  const rawList = [], unusedAssets = new Set(), matKnown = new Set();
  const isImg = p => /\.(png|jpe?g|webp|gif)$/i.test(p);
  const cuIdLabel = unit?.change_unit_id ?? unit?.id ?? 'CU';
  if (mat?.items) {
    for (const it of mat.items) {
      const itSrc = String(it?.source?.path ?? '').replace(/\\/g, '/');
      const itSrcRel = itSrc ? relDisplay(root, path.resolve(bpFeatureDir, ...itSrc.split('/'))) : '';
      const itRootRel = itSrc ? relDisplay(root, path.resolve(root, ...itSrc.split('/'))) : '';
      if (it?.unused) {
        if (itSrcRel) unusedAssets.add(itSrcRel);
        for (const a of it?.assets ?? []) { const ap = String(a?.path ?? '').replace(/\\/g, '/'); if (ap) unusedAssets.add(relDisplay(root, path.resolve(bpFeatureDir, ...ap.split('/')))); }
        continue;
      }
      const single = (it?.assets ?? []).length === 1 && (it?.kind === 'UX' || isImg(itSrc));
      const itemHit = Boolean(single && ((it?.id && cuRaw.has(String(it.id))) || (itSrc && cuRaw.has(itSrc)) || (itSrcRel && cuFilePaths.has(itSrcRel)) || (itRootRel && cuFilePaths.has(itRootRel))));
      for (const a of it?.assets ?? []) {
        const ap = String(a?.path ?? '').replace(/\\/g, '/');
        if (!isImg(ap)) continue;
        const assetRel = relDisplay(root, path.resolve(bpFeatureDir, ...ap.split('/')));
        matKnown.add(assetRel);
        if (itemHit || cuRaw.has(ap) || cuRaw.has(assetRel) || cuFilePaths.has(assetRel)) {
          rawList.push({ path: assetRel, owner: it?.id ?? cuIdLabel, behavior: a?.caption || it?.title || '交互原型' });
        }
      }
    }
  }
  for (const rel of cuFilePaths) {
    if (isImg(rel) && !unusedAssets.has(rel) && !matKnown.has(rel)) rawList.push({ path: rel, owner: cuIdLabel, behavior: '设计来源交互原型' });
  }
  if (Array.isArray(explicitUx)) {
    for (const u of explicitUx) rawList.push(typeof u === 'string' ? { path: u, owner: cuIdLabel, behavior: 'CU 显式原型' } : u);
  }
  const seen = new Set(), resolved = [];
  for (const item of rawList) {
    const norm = String(item?.path ?? '').replace(/\\/g, '/');
    if (!norm || seen.has(norm)) continue;
    const abs = path.isAbsolute(norm) ? norm : path.resolve(root, norm), rel = relDisplay(root, abs);
    if (seen.has(rel)) continue;
    if (rel.startsWith('..') || !fs.existsSync(abs) || !isImg(rel)) throw new MaterialError(`UX 原型路径无效或盘上缺失：${norm}`);
    seen.add(norm); seen.add(rel);
    resolved.push({ path: rel, owner: item.owner || cuIdLabel, behavior: String(item.behavior || '交互原型').replace(/\s+/g, ' ').slice(0, 60) });
  }
  return resolved;
}
