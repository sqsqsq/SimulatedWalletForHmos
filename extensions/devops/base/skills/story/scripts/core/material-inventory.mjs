/**
 * 材料公共常量、纯路径/转换辅助，和本单唯一的材料盘点（不写盘、不导入宿主接入层）。
 */
import * as fs from 'node:fs';
import * as path from 'node:path';
import { spawnSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import { imageLinks, markdownLinks } from '../../../../hooks/shared/markdown-links.mjs';
import {
  canonicalJson, isReadableUtf8Text, readJsonOrNull, relDisplay, sha256Hex, sourceOf,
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
    return ignoredName(e.name) ? [] : [full];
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

/** 不当材料的文件名：隐藏件、Word 临时锁、说明页。收件箱与直放位置同一条规则。 */
const ignoredName = name => name.startsWith('.') || name.startsWith('~$') || name.toLowerCase() === 'readme.md';
const DIRECT_EXTS = new Set(['.docx', '.txt', ...MD_EXTS, ...IMG_EXTS]);

/** 单目录里直接放着的原稿：三个固定位置，加上单目录、`RR/`、`SR/` 第一层的可读件。`detail.json` 只作元信息。 */
function scanDirect(featureRoot) {
  const files = [], metadata = [];
  for (const dir of ['', 'RR', 'SR', 'AR']) {
    const abs = path.join(featureRoot, dir);
    const st = dir ? fs.lstatSync(abs, { throwIfNoEntry: false }) : fs.statSync(abs, { throwIfNoEntry: false });
    if (!st?.isDirectory()) continue;
    for (const e of fs.readdirSync(abs, { withFileTypes: true }).sort((a, b) => cmpStr(a.name, b.name))) {
      const rel = dir ? `${dir}/${e.name}` : e.name;
      if (!e.isFile() || ignoredName(e.name)) continue;
      if (dir && e.name === 'detail.json') metadata.push({ path: rel, title: readJsonOrNull(path.join(abs, e.name))?.title ?? null });
      else if (DIRECT[rel] || (dir !== 'AR' && DIRECT_EXTS.has(path.extname(e.name).toLowerCase()))) files.push(rel);
    }
  }
  return { files, metadata };
}

/** 本地单成立：收件箱、材料索引、直放件、元信息至少有一样。只有空目录不算，宿主签发取材目录时会先建出它。 */
export function hasLocalMaterial(featureRoot) {
  if (['inbox', 'AR/story-src/materials.json'].some(p => fs.existsSync(path.join(featureRoot, p)))) return true;
  const { files, metadata } = scanDirect(featureRoot);
  return files.length + metadata.length > 0;
}

/** 正文引用的本地图片：`{ target, path }`，`path` 相对 `root`，引到 `root` 以外时为 null。 */
function localImages(text, rel) {
  const seen = new Map();
  for (const line of text.split(/\r?\n/)) {
    for (const { target, path: ref } of imageLinks(line).images) {
      if (!ref || !isLocalRef(ref)) continue;
      const at = path.posix.normalize(path.posix.join(path.posix.dirname(rel), ref));
      seen.set(at, { target, path: at.startsWith('../') ? null : at });
    }
  }
  return [...seen.values()];
}

function unreadableReason(rel, bytes) {
  const ext = path.extname(rel).toLowerCase();
  if (IMG_EXTS.has(ext)) return bytes.length ? null : '图片是空文件';
  if (ext === '.docx') return bytes.subarray(0, 2).toString('latin1') === 'PK' && bytes.includes('word/document.xml') ? null : '文件不是有效的 Word 文档';
  if (!isTextUtf8(bytes)) return '不是可读 UTF-8 文本、.docx 或图片';
  return bytes.toString('utf8').trim() ? null : '正文为空';
}

const inboxKey = p => `local:${posix(p).replace(/^(?:local:)?(?:inbox\/)?/, '')}`;
/** 选用记录里一件的来源键。 */
export const entryKey = ent => ent?.key ?? ent?.id ?? (ent?.path ? inboxKey(ent.path) : null);
/** 已登记条目的来源键：同名的本地件与系统件不会混。 */
export const itemKey = it => (it.source?.inbox_path ? inboxKey(it.source.inbox_path) : it.source?.direct_path ? `direct:${it.source.direct_path}` : it.id);
/** 用户已说明不要的图片，写成相对单目录的路径。 */
export const droppedImages = decisions => new Set((decisions ?? [])
  .filter(d => d?.disposition === 'excluded' && typeof d.path === 'string')
  .map(d => posix(d.path.trim()).replace(/^local:(?:inbox\/)?/, 'inbox/').replace(/^direct:/, '')));

/**
 * 选用范围：选了哪些件、哪一版、怎么用，哪些不用，哪些图不要。照记录算，说明选定的是什么；
 * 给了 `disk`（`{ root, featureRel }`）就把原件、阅读稿和随附图从磁盘重读一遍，说明现在的实物还是不是它。
 * 收件箱原件已移走的取留存副本。
 */
export function selectionScope(selection, disk = null) {
  const now = (rel, was) => (disk && rel ? fileDigest(path.join(disk.root, rel)) : was ?? null);
  const rows = (selection?.selected_items ?? []).map((s) => {
    const key = entryKey(s), box = disk && key.startsWith('local:') ? `${disk.featureRel}/inbox/${key.slice(6)}` : null;
    return {
      key, class: s.class ?? null, usage: s.usage ?? 'engineering',
      original: now(box && fs.existsSync(path.join(disk.root, box)) ? box : s.original_path, s.original_sha256),
      reading: now(s.reading_path ?? s.readable_path, s.reading_sha256 ?? s.readable_sha256),
      images: (s.assets ?? []).map(a => [a.path, now(a.path, a.sha256)]).sort((a, b) => cmpStr(a[0], b[0])),
    };
  });
  for (const e of selection?.excluded ?? []) rows.push({ key: entryKey(e), usage: 'excluded', original: e.sha256 ?? null, images: (e.assets ?? []).map(a => [a.path, a.sha256 ?? null]).sort((a, b) => cmpStr(a[0], b[0])) });
  for (const p of droppedImages(selection?.image_decisions)) rows.push({ key: `image:${p}`, usage: 'excluded' });
  rows.sort((a, b) => cmpStr(`${a.key} ${a.usage}`, `${b.key} ${b.usage}`));
  return { sha256: sha256Hex(canonicalJson(rows)), rows };
}

/** 两次选用范围差在哪几件、哪几张图。 */
export function scopeChanges(before, after) {
  const id = r => `${r.key} ${r.usage}`, was = new Map(before.map(r => [id(r), r])), is = new Map(after.map(r => [id(r), r])), out = [];
  for (const [k, r] of was) {
    const n = is.get(k), other = n ? null : after.find(x => x.key === r.key);
    if (!n) { out.push({ key: r.key, reason: other ? `用途由 ${r.usage} 改为 ${other.usage}` : '不再选用' }); continue; }
    if (r.original !== n.original) out.push({ key: r.key, reason: n.original ? '原件换过' : '原件不在了' });
    else if (r.reading !== n.reading || r.class !== n.class) out.push({ key: r.key, reason: '阅读稿或类别变了' });
    const old = new Map(r.images), now = new Map(n.images);
    for (const p of new Set([...old.keys(), ...now.keys()])) {
      if ((old.get(p) ?? null) !== (now.get(p) ?? null)) out.push({ key: r.key, image: p, reason: !now.get(p) ? '随附图不在了' : old.get(p) ? '随附图换过' : '随附图补上了' });
    }
  }
  for (const [k, r] of is) if (!was.has(k) && !before.some(x => x.key === r.key)) out.push({ key: r.key, reason: r.usage === 'excluded' ? '后来排除' : '后来选用' });
  return out;
}

/** 系统件在取材批次里的条目名，按角色和单号定。 */
export const systemItemId = (role, ticket) => (role && ticket ? `${role.toLowerCase()}-${ticket}`.replace(/[^A-Za-z0-9._:-]+/g, '-') : null);

/**
 * 选用的每一件要让设计者拿到什么、放在取材批次哪里。取材照它落盘，核送达照它逐件找，两边说的才是同一份。
 * `name` 是工程原件和随附图的原件名，`place` 是只取图、只供写稿时的批内位置。用户说过不要的图不在里面。
 */
export function batchPieces(selection, featureRel) {
  const dropped = droppedImages(selection?.image_decisions);
  return (selection?.selected_items ?? []).flatMap((ent) => {
    const key = entryKey(ent), at = key.slice(key.indexOf(':') + 1), kind = ['direct', 'local'].find(k => key.startsWith(`${k}:`)) ?? 'system';
    const usage = ent.usage ?? 'engineering', picture = IMG_EXTS.has(path.extname(ent.original_path ?? '').toLowerCase());
    if (picture && dropped.has(kind === 'local' ? `inbox/${at}` : at)) return [];
    const side = `${kind}/${kind === 'system' ? ent.path : at}`, only = usage === 'images_only';
    const assets = (kind === 'direct' || (only && !picture) ? ent.assets ?? [] : []).map(a => ({ ...a, rel: path.posix.relative(featureRel, a.path) })).filter(a => !dropped.has(a.rel));
    return [{
      ent, key, usage, picture, kind, side, assets, sha256: ent.original_sha256, item_id: kind === 'system' ? systemItemId(ent.role, ent.ticket) : null,
      name: kind === 'system' ? ent.path : `${kind === 'local' ? 'local-supplements' : kind}/${at}`, place: `${only ? 'aux-images' : 'publication'}/${side}`,
      images: assets.filter(a => a.sha256).map((a, i) => ({
        ...a, name: `direct/${a.rel}`, place: only ? `aux-images/${side}/${String(i + 1).padStart(2, '0')}-${path.posix.basename(a.rel)}` : `publication/direct/${a.rel}`,
      })),
    }];
  });
}

/** 一批实物的摘要：来源键、原件摘要和随附图。登记状态不影响它，增删换件、只换随附图都会改变它。 */
export const inventoryDigest = (feature, items) => sha256Hex(canonicalJson([feature, ...[...items].sort((a, b) => cmpStr(a.key, b.key))
  .map(i => [i.key, i.sha256, (i.assets ?? []).map(a => [a.path, a.sha256])])]));

/**
 * 本单材料的唯一盘点：系统件（取自已核的本批回执）、直放原稿、收件箱。
 * 只读磁盘，不联网、不转换、不判断够不够用。`imported` 是已登记、也没有待用户定的取舍，用没用看 `usage`。
 */
export function buildInventory(projectRoot, { feature, featureRoot, receipt = null }) {
  const inbox = path.join(featureRoot, 'inbox');
  const exists = Boolean(fs.statSync(inbox, { throwIfNoEntry: false })?.isDirectory());
  const gaps = [], items = [], missing = [];
  let manifest = null, broken = null;
  try { manifest = readMaterialManifest(featureRoot); } catch (err) {
    broken = 'materials.json 不可读，无法比较历史版本';
    gaps.push({ kind: 'index_broken', path: 'AR/story-src/materials.json', reason: err.message });
  }
  const selection = manifest?.notes?.source_selection ?? {};
  const registered = new Map((manifest?.items ?? []).map(it => [itemKey(it), it]));
  const excluded = new Map([...(selection.excluded ?? []), ...(manifest?.notes?.excluded_inbox ?? [])].map(e => [entryKey(e), e]));
  const selected = new Map();
  for (const s of selection.selected_items ?? []) selected.set(entryKey(s), [...(selected.get(entryKey(s)) ?? []), s]);
  const dropped = droppedImages(selection.image_decisions);
  const unread = new Map((selection.unread ?? []).map(u => [entryKey(u), u]));
  const seen = new Set();
  const sameAssets = (a, b) => canonicalJson((a ?? []).map(x => [x.path, x.sha256 ?? null])) === canonicalJson((b ?? []).map(x => [x.path, x.sha256 ?? null]));
  // 选用记录里的图写的是相对工程的路径。逐个位置比，两张图对调也是换过
  const recorded = list => (list ?? []).map(a => ({ ...a, path: relDisplay(projectRoot, path.join(featureRoot, ...a.path.split('/'))) }));

  /** 取舍跟着版本走：用户定过这个来源键、但定的不是现在这一版（含随附图），登记了也还要问，`previous_usage` 只是上一版的用途。 */
  const add = (item, { was = null, reason = null, assets = [] }) => {
    const { key, sha256 } = item, ex = excluded.get(key), chosen = selected.get(key) ?? [];
    const usage = chosen.filter(s => s.original_sha256 === sha256 && (item.origin !== 'direct' || sameAssets(s.assets, recorded(assets)))).map(s => s.usage ?? 'engineering');
    const decided = chosen.length || ex || (unread.has(key) && unread.get(key).sha256 !== sha256);
    const state = reason || broken ? 'unknown'
      : ex && (!ex.sha256 || (ex.sha256 === sha256 && sameAssets(ex.assets, assets))) ? 'excluded'
        : usage.length || (!decided && was?.sha256 === sha256 && sameAssets(was?.assets, assets)) ? 'imported' : 'pending';
    const why = reason ?? broken ?? (state === 'excluded' ? ex.reason ?? '已明确排除' : null);
    seen.add(key);
    items.push({
      ...item, previous_sha256: chosen[0]?.original_sha256 ?? was?.sha256 ?? null, state, ...(assets.length ? { assets } : {}),
      ...(state === 'imported' && usage.length ? { usage } : {}),
      ...(state === 'pending' && chosen.length ? { previous_usage: chosen.map(s => s.usage ?? 'engineering') } : {}), ...(why ? { reason: why } : {}),
    });
  };
  /** 读一份磁盘原件并记下读不了的原因。 */
  const load = (abs, shown) => {
    let bytes = null, reason = null;
    try { bytes = fs.readFileSync(abs); reason = unreadableReason(abs, bytes); } catch (err) { reason = `无法读取原件：${err.message}`; }
    if (reason) gaps.push({ kind: 'unreadable', path: shown, reason });
    return { bytes, reason, sha256: bytes ? sha256Hex(bytes) : null };
  };
  const noteImage = (doc, { target, path: at }, found) => {
    if (found || dropped.has(at)) return;
    gaps.push(at === null
      ? { kind: 'outside_root', path: doc, target, reason: '引用的图片不在本单目录里' }
      : { kind: 'missing_image', path: doc, target, image: at, reason: '引用的图片不存在' });
  };

  for (const it of receipt?.items ?? []) {
    const key = it.role && it.ticket ? `system:${it.role}:${it.ticket}` : `system:${it.origin}`;
    add({ key, origin: 'system', path: it.origin, sha256: it.original_sha256, class: it.role ?? null, ticket: it.ticket ?? null },
      { reason: it.readable_path ? null : '无法提取可读正文' });
  }
  // 没有角色的缺席行是可有可无的附件，只有读失败才值得说
  for (const it of receipt?.absent_or_failed ?? []) if (it.role || it.status === 'failed') missing.push({ origin: 'system', role: it.role ?? it.origin, status: it.status, reason: it.note });

  const { files, metadata } = scanDirect(featureRoot);
  const docs = files.map(rel => ({ rel, ...load(path.join(featureRoot, ...rel.split('/')), rel) }));
  for (const d of docs) {
    d.images = d.bytes && !d.reason && MD_EXTS.has(path.extname(d.rel).toLowerCase()) ? localImages(d.bytes.toString('utf8'), d.rel) : [];
  }
  const attached = new Set(docs.flatMap(d => d.images.map(i => i.path)));
  for (const { rel, reason, sha256, images } of docs) {
    const key = `direct:${rel}`, last = manifest?.drafts?.[rel]?.versions?.at(-1) ?? null, was = registered.get(key);
    seen.add(key);
    // 导入合成的稿不是原稿；被人改过的单独列出，写明由哪些来源合成。随附图跟着引用它的正文
    if (last && last.current_sha256 === sha256) continue;
    if (attached.has(rel) && IMG_EXTS.has(path.extname(rel).toLowerCase())) continue;
    const assets = images.map((img) => {
      const digest = img.path === null ? null : fileDigest(path.join(featureRoot, ...img.path.split('/')));
      noteImage(rel, img, digest);
      return { path: img.path ?? img.target, sha256: digest };
    });
    const twin = assets.length ? null : items.find(i => i.origin === 'system' && i.sha256 === sha256);
    add({
      key, origin: 'direct', path: rel, sha256, class: DIRECT[rel] ?? was?.class ?? null,
      ...(twin ? { same_as: twin.key } : {}),
      ...(last ? { edited_from: last.components.map(c => c.replace(/@\d+$/, '')) } : {}),
    }, { was: was && { sha256: was.source.sha256, assets: was.source.assets }, reason, assets });
  }

  const scan = exists ? scanInbox(inbox, { collectErrors: true }) : { sources: [], receipts: {}, classify: {}, errors: [] };
  for (const err of scan.errors) {
    const json = err.path.endsWith('.json');
    gaps.push({ kind: json ? 'index_broken' : 'outside_root', path: `inbox/${err.path}`, reason: err.reason });
    if (!json) add({ key: inboxKey(err.path), origin: 'inbox', path: err.path, sha256: null, class: null }, { reason: err.reason });
  }
  const box = scan.sources.map((full) => {
    const rel = posix(path.relative(inbox, full)), got = load(full, `inbox/${rel}`);
    return { rel, ...got, images: got.bytes && !got.reason && MD_EXTS.has(path.extname(rel).toLowerCase()) ? localImages(got.bytes.toString('utf8'), rel) : [] };
  });
  const inBox = new Set(box.map(f => f.rel));
  const usedBy = new Map(box.flatMap(f => f.images.map(i => [i.path, inboxKey(f.rel)])));
  for (const { rel, reason, sha256, images } of box) {
    const key = inboxKey(rel), row = scan.receipts[rel];
    const was = (row && (manifest?.items ?? []).find(it => it.id === `system:${row.role}:${row.ticket}`)) || registered.get(key);
    for (const img of images) noteImage(`inbox/${rel}`, { target: img.target, path: img.path && `inbox/${img.path}` }, inBox.has(img.path) || registered.has(inboxKey(img.path ?? '')));
    add({
      key, origin: 'inbox', path: rel, sha256,
      class: row?.role ?? (CLASSES.includes(scan.classify[rel]) ? scan.classify[rel] : was?.class ?? null),
      ...(usedBy.has(rel) && IMG_EXTS.has(path.extname(rel).toLowerCase()) ? { attached_to: usedBy.get(rel) } : {}),
    }, { was: was && { sha256: was.source.sha256 }, reason });
  }

  for (const [key, it] of registered) {
    if (seen.has(key) || !/^(?:local|direct):/.test(key)) continue;
    missing.push({
      origin: key.startsWith('direct:') ? 'direct' : 'inbox', key, previous_sha256: it.source.sha256,
      reason: '已登记的原件现在不在原位置，未据此认定用户要撤件',
    });
  }
  if ((items.length || metadata.length) && !items.some(i => i.state !== 'unknown' && !IMG_EXTS.has(path.extname(i.path).toLowerCase()))) {
    gaps.push({ kind: 'no_text', path: relDisplay(projectRoot, featureRoot), reason: '只有单据信息或图片，没有可读正文' });
  }
  items.sort((a, b) => cmpStr(a.key, b.key));
  return {
    feature, source: sourceOf(projectRoot, feature).kind, feature_root: relDisplay(projectRoot, featureRoot),
    inbox: { path: relDisplay(projectRoot, inbox), exists }, receipt: receipt?.project_path ?? null,
    inventory_sha256: inventoryDigest(feature, items),
    items, metadata, missing, gaps,
  };
}

/** 用户没有特别说明时就会选用的件。非固定位置的直放件和人改过的合并稿要点名才用。 */
export const usedByDefault = i => ['pending', 'imported'].includes(i.state) && !i.same_as
  && (i.origin !== 'direct' || (Boolean(DIRECT[i.path]) && !i.edited_from) || Boolean(i.usage ?? i.previous_usage));

/** 与默认取舍不同时 `--data` 怎样写：每种差异一例，来源键取自这份盘点。 */
export function dataFormat(inv) {
  const key = (ok, other) => inv.items.find(ok)?.key ?? other, reason = '<原因>';
  return {
    note: '默认全部作工程依据。只写与默认不同的件，加在导入命令的 --data 后面。每种差异各举一例，只留用得上的。用户没被问就主动更正时，每件再加 quote，引他原话里的一段',
    overrides: [
      { path: key(usedByDefault, '<来源键>'), usage: 'engineering | publication_only | images_only' },
      { path: key(i => i.origin === 'direct' && !i.class, 'direct:<从位置看不出类别的件>'), class: CLASSES.join(' | ') },
    ],
    excluded: [{ path: key(usedByDefault, '<来源键>'), reason }],
    image_decisions: [{ path: inv.gaps.find(g => g.image)?.image ?? '<缺的图>', disposition: 'excluded', reason }],
    arrived: [{ path: '<提问以后才放进来的件>', selected: true, quote: '<用户原话里的一段>' }],
  };
}

/** 把盘点说成人话：`facts` 是现状，`ask` 是要问用户的那一行。件数不含读不了的件、随附图和元信息。`fresh` 是选定以后才来或变了的件，有它就只问这几件。 */
export function describeInventory(inv, fresh = null) {
  const roles = { RR: '产品需求', SR: '系统设计', AR: '本单正文' };
  const how = i => i.usage ?? i.previous_usage;
  const mark = i => (how(i)?.includes('images_only') || i.class === 'IMAGES' ? '（只取图片）' : how(i)?.includes('publication_only') ? '（只供写稿）' : '');
  const list = rows => (rows.length > 8 ? `${rows.slice(0, 8).join('、')} 等 ${rows.length} 份` : rows.join('、'));
  const used = inv.items.filter(i => usedByDefault(i) && !i.attached_to);
  const of = origin => used.filter(i => i.origin === origin).map(i => `${i.path}${mark(i)}`);
  const [system, direct, inbox] = [of('system'), of('direct'), of('inbox')];
  const got = [
    ...(system.length ? [`系统需求 ${system.length} 份（${list(system)}）`] : []),
    ...(direct.length ? [`直接放入的 ${list(direct)}`] : []),
    ...(inbox.length ? [`收件箱里的 ${list(inbox)}`] : []),
  ];
  const say = (label, rows) => (rows.length ? [`${label}：${rows.join('；')}。`] : []);
  const gap = kind => inv.gaps.filter(g => kind.includes(g.kind));
  const optional = inv.items.filter(i => i.origin === 'direct' && ['pending', 'imported'].includes(i.state) && !i.same_as && !usedByDefault(i));
  const facts = [
    got.length ? `${inv.feature} 已取到：${got.join('、')}。` : `${inv.feature} 还没有可用的材料。`,
    ...say('未读到', inv.items.filter(i => i.state === 'unknown').map(i => `${i.path}（${i.reason}）`)),
    ...say('未取得', inv.missing.filter(m => m.origin === 'system').map(m => `${roles[m.role] ?? m.role}（${m.reason}）`)),
    ...say('之前登记过、现在不在', inv.missing.filter(m => m.origin !== 'system').map(m => m.key.replace(/^\w+:/, ''))),
    ...say('缺图', gap(['missing_image', 'outside_root']).filter(g => g.target).map(g => `${g.path} 引用的 ${g.target}`)),
    ...say('此前已说明不用', inv.items.filter(i => i.state === 'excluded').map(i => `${i.path}（${i.reason}）`)),
    ...say('默认不用，要用请说明', optional.map(i => `${i.path}${i.edited_from ? '（改过的合并稿）' : ''}`)),
    ...say('没有正文', gap(['no_text']).map(g => g.reason)),
    `补充材料请放到 ${inv.inbox.path}/。`,
  ].join('\n');
  const ask = fresh ? `${inv.feature} 选定以后又有变化的 ${list(fresh.map(i => `${i.path}${mark(i)}${i.sha256 === i.previous_sha256 ? '（随附图变了）' : ''}`))}，这次用不用？`
    : used.length ? `${inv.feature} 现有 ${used.length} 份材料，还有要补充的吗，有没有不用或只取图片的？`
    : `${inv.feature} 还没有可用的材料，现在补充吗？`;
  return { facts, ask, count: used.length };
}
