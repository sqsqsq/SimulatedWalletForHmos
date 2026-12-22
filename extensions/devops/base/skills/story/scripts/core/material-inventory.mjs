/**
 * 材料公共常量、纯路径/转换辅助、收件箱只读枚举与盘点（不写盘、不导入宿主接入层）。
 */
import * as fs from 'node:fs';
import * as path from 'node:path';
import { spawnSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import { markdownLinks } from '../../../../hooks/shared/markdown-links.mjs';
import {
  canonicalJson, isReadableUtf8Text, plainFeatureRoot, sha256Hex,
} from '../../../../hooks/shared/paths.mjs';

const DOCX_SVG = path.join(path.dirname(fileURLToPath(import.meta.url)), 'docx-svg.py');

export const CLASSES = ['RR', 'SR', 'AR', 'UX', 'IMAGES', 'MEETING'];
export const SYS_ROLES = new Set(['RR', 'SR', 'AR']);
export const IMG_EXTS = new Set(['.png', '.jpg', '.jpeg', '.webp', '.bmp', '.gif', '.svg']);
export const MD_EXTS = new Set(['.md', '.markdown']);
export const DIRECT = { 'RR/prd.md': 'RR', 'SR/design.md': 'SR', 'AR/design.md': 'AR' };
export const DRAFT_CLS = { 'RR/prd.md': 'RR', 'SR/design.md': 'SR', 'AR/design.md': 'AR', 'AR/story-src/upstream.md': 'AR', 'assets/ux/README.md': 'UX' };
export const GEN_MARK = '<!-- 本文件由 story-cli import 按收件箱与已取得的系统材料生成；直接改了它，导入时登记为直接原文、不再覆盖 -->';

export class MaterialError extends Error {
  constructor(message, details = null) {
    super(message);
    if (details) this.details = details;
  }
}

export const posix = p => String(p ?? '').split(path.sep).join('/');
export const cmpStr = (a, b) => (a < b ? -1 : a > b ? 1 : 0);
export const nowIso = () => new Date().toISOString().replace(/\.\d{3}Z$/, 'Z');
export const safeLabel = t => (String(t).replace(/[\\/:*?"<>|\s]+/g, '-').replace(/^[.-]+|[.-]+$/g, '').slice(0, 60).replace(/^[.-]+|[.-]+$/g, '') || '材料');
export const storedName = (n, b) => { const e = path.posix.extname(n).toLowerCase(); return `${path.posix.basename(n, e)}.${sha256Hex(b).slice(0, 16)}${e}`; };
export const keptPath = (k, b) => { const d = path.posix.dirname(k); return ['.backups/local/inbox', ...(d === '.' ? [] : [d]), storedName(path.posix.basename(k), b)].join('/'); };
export const derivedName = k => `${path.posix.basename(k, path.posix.extname(k))}.${sha256Hex(k).slice(0, 16)}`;
export const readPath = (c, l, v, ext = '.md') => `.backups/local/${c}/${l}-v${v}${ext}`;
export const isLocalRef = t => Boolean(t) && !/^[a-z][a-z0-9+.-]*:/i.test(t) && !t.startsWith('#') && !t.startsWith('/');
export const fileDigest = p => (fs.existsSync(p) && fs.statSync(p).isFile() ? sha256Hex(fs.readFileSync(p)) : null);
export const isTextUtf8 = b => isReadableUtf8Text(b);

export function computeMaterialBasisFromDoc(mat) {
  if (!mat) return null;
  if (mat.schema === 1 && Array.isArray(mat.items)) {
    const adopted = mat.items.filter(i => i.kind !== 'answer').map(i => [i.id, i.version, i.sha256]);
    return sha256Hex(canonicalJson({ digest: mat.digest ?? '', adopted }));
  }
  return null;
}

export function writeOnce(featureDir, rel, buf) {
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

export function runDocxSvg(args) {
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

export function relinkMd(text, mover) {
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

export const reroot = (txt, fromD, toD) => relinkMd(txt, p => path.posix.relative(toD, path.posix.normalize(path.posix.join(fromD, p))));
export const demote = (md, shift) => md.split(/\r?\n/).map(l => { const m = /^(#{1,6})(\s)/.exec(l); return m ? `${'#'.repeat(Math.min(m[1].length + shift, 6))}${l.slice(m[1].length)}` : l; }).join('\n');

export function readMaterialManifest(featureDir) {
  const file = path.join(featureDir, 'AR', 'story-src', 'materials.json');
  if (!fs.existsSync(file)) return null;
  let d;
  try {
    d = JSON.parse(fs.readFileSync(file, 'utf-8').replace(/^\uFEFF/, ''));
  } catch (err) {
    throw new MaterialError(`materials.json 非法 JSON（${err.message}）`);
  }
  if (d?.schema === 1 && Array.isArray(d.items)) return d;
  throw new MaterialError(`AR/story-src/materials.json schema=${d?.schema ?? '缺失'}，本版仅支持 schema 1（旧版需求请在旧版收口或重新 init）`);
}

export function scanInbox(inbox, { destination, filesOnly = false, excludeReviewDir = true, collectErrors = false } = {}) {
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

export function scanPendingInbox(featureRoot, items) {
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

/**
 * 严格只读盘点本单收件箱与已登记原件差异（供 status、导入与更新盘点共用，零写盘、不建目录）。
 */
export function inspectInboxInventory(projectRoot, feature, { featureDir: explicitDir = null } = {}) {
  const featureDir = explicitDir ? path.resolve(explicitDir) : plainFeatureRoot(projectRoot, feature);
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
