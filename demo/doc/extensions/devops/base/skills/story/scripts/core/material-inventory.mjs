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

const DECISION_CHOICES = {
  origin: new Set(['use_current', 'subset']),
  reply: new Set(['added', 'no_supplement', 'subset']),
};

const CONFIRM_GUIDE_MSG = '当前选择依据不能证明用户已明确本轮材料范围，未登记确认；请先执行材料盘点（operation:"inventory"），向用户展示盘点结论与两项确认选项并结束当前回合等待用户回复';

function stripEdgePunct(text) {
  return String(text ?? '').trim().replace(/^[\s\p{P}\p{S}]+|[\s\p{P}\p{S}]+$/gu, '').replace(/\s+/g, ' ').trim();
}

function escapeRegExp(text) {
  return String(text).replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
}

function containsIdToken(text, token) {
  const id = String(token ?? '').trim();
  if (!id) return false;
  return new RegExp(`(?<![A-Za-z0-9_-])${escapeRegExp(id)}(?![A-Za-z0-9_-])`, 'i').test(String(text ?? ''));
}

function extractFeatureTokens(feature, locator = null) {
  const out = new Set();
  for (const raw of [feature, locator]) {
    const stripped = String(raw ?? '').trim().replace(/^local:/i, '').replace(/\\/g, '/').replace(/\/+$/, '').trim();
    if (!stripped) continue;
    out.add(stripped);
    if (stripped.includes('/')) {
      const seg = stripped.split('/').filter(Boolean).pop();
      if (seg) out.add(seg);
    }
  }
  return [...out];
}

function matchesSubsetProvenance(originText, spec, { featureTokens = [], isWholeOriginQuote = false } = {}) {
  const src = String(originText ?? '');
  if (!src || !spec || typeof spec !== 'object') return false;
  const relPath = posix(String(spec.path ?? '').trim()).replace(/^\.\//, '');
  if (relPath && src.includes(relPath)) return true;
  if (relPath) {
    const base = path.posix.basename(relPath);
    if (base && src.includes(base)) return true;
    const ext = path.posix.extname(base);
    const stem = ext ? base.slice(0, -ext.length) : base;
    if (stem && stem.length >= 2 && containsIdToken(src, stem)) return true;
  }
  const role = typeof spec.role === 'string' && spec.role.trim() ? spec.role.trim() : null;
  if (role && containsIdToken(src, role)) return true;
  const ticket = typeof spec.ticket === 'string' && spec.ticket.trim() ? spec.ticket.trim() : null;
  if (ticket && containsIdToken(src, ticket)) {
    if (!isWholeOriginQuote || !featureTokens.some(t => t.toLowerCase() === ticket.toLowerCase())) {
      return true;
    }
  }
  return false;
}

/** 校验本轮材料范围确认决策（固定 schema：{ basis: "origin"|"reply", choice, quote }，结合单号与可得原话拦截代选）。 */
export function validateSelectionDecision(raw, context = null) {
  if (!raw || typeof raw !== 'object' || Array.isArray(raw)) {
    return { ok: false, error: 'decision 必须是包含 basis、choice、quote 的 JSON 对象' };
  }
  const basis = typeof raw.basis === 'string' ? raw.basis.trim() : '';
  const choice = typeof raw.choice === 'string' ? raw.choice.trim() : '';
  const quote = typeof raw.quote === 'string' ? raw.quote.trim() : '';
  if (!Object.hasOwn(DECISION_CHOICES, basis)) {
    return { ok: false, error: `decision.basis 非法（${basis || '缺失'}），仅允许 origin 或 reply` };
  }
  if (!DECISION_CHOICES[basis].has(choice)) {
    return { ok: false, error: `decision.choice（${choice || '缺失'}）与 basis=${basis} 不匹配（允许 ${[...DECISION_CHOICES[basis]].join(' / ')}）` };
  }
  const normQuote = stripEdgePunct(quote);
  if (!quote || !normQuote) {
    return { ok: false, error: 'decision.quote 不能为空，请填写用户确认原话' };
  }
  const featureTokens = extractFeatureTokens(context?.feature, context?.locator);
  const originText = typeof context?.originText === 'string' && context.originText.trim() ? context.originText.trim() : null;
  const normOrigin = originText ? stripEdgePunct(originText) : null;
  const isWholeOriginQuote = Boolean(normOrigin && normQuote === normOrigin);

  if (basis === 'origin' && choice === 'use_current') {
    const compactQuote = normQuote.replace(/\s+/g, '');
    const lowerNorm = normQuote.toLowerCase();
    const lowerCompact = compactQuote.toLowerCase();
    if (
      compactQuote.length < 4
      || featureTokens.some(tok => {
        const lowerTok = tok.toLowerCase();
        return containsIdToken(quote, tok) || lowerTok.includes(lowerNorm) || lowerTok.includes(lowerCompact);
      })
    ) {
      return { ok: false, code: 'origin_use_current_rejected', error: CONFIRM_GUIDE_MSG };
    }
    if (originText && (!originText.includes(quote) || isWholeOriginQuote)) {
      return { ok: false, code: 'origin_use_current_rejected', error: CONFIRM_GUIDE_MSG };
    }
  } else if (basis === 'origin' && choice === 'subset') {
    if (originText && !originText.includes(quote)) {
      return { ok: false, code: 'origin_subset_rejected', error: CONFIRM_GUIDE_MSG };
    }
    if (Array.isArray(context?.selectedItems) && context.selectedItems.length === 0) {
      return { ok: false, code: 'origin_subset_empty', error: CONFIRM_GUIDE_MSG };
    }
    const specs = Array.isArray(context?.explicitSpecs) ? context.explicitSpecs : null;
    if (specs !== null) {
      if (specs.length === 0) {
        return { ok: false, code: 'origin_subset_missing_specs', error: CONFIRM_GUIDE_MSG };
      }
      if (originText) {
        const missingProv = specs.filter(sp => !matchesSubsetProvenance(originText, sp, { featureTokens, isWholeOriginQuote }));
        if (missingProv.length) {
          return { ok: false, code: 'origin_subset_provenance_missing', error: CONFIRM_GUIDE_MSG };
        }
      }
    }
  } else if (basis === 'reply') {
    if (originText && isWholeOriginQuote) {
      return { ok: false, code: 'reply_repeats_origin', error: CONFIRM_GUIDE_MSG };
    }
  }
  return {
    ok: true,
    decision: { basis, choice, quote },
    verification: {
      structure_checked: true,
      origin_text_checked: Boolean(originText),
      semantic_verified_offline: false,
    },
  };
}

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
  const run = spawnSync(py, ['-B', DOCX_SVG, ...args], { encoding: 'utf-8', maxBuffer: 32 * 1024 * 1024 });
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
  throw new MaterialError(`AR/story-src/materials.json schema=${d?.schema ?? '缺失'}，仅支持 schema 1`);
}

function collectGeneratedDigests(manifest) {
  const draftShas = new Set(), derivedShas = new Set();
  if (!manifest || typeof manifest !== 'object') return { draftShas, derivedShas };
  for (const d of Object.values(manifest.drafts ?? {})) {
    if (typeof d?.sha256 === 'string' && d.sha256) draftShas.add(d.sha256);
    for (const v of d?.versions ?? []) {
      if (v?.current_sha256) draftShas.add(v.current_sha256);
      if (v?.readable?.sha256) draftShas.add(v.readable.sha256);
    }
  }
  const addDerived = (val) => {
    if (!val) return;
    if (typeof val === 'string') derivedShas.add(val);
    else if (Array.isArray(val)) val.forEach(addDerived);
    else if (typeof val === 'object' && typeof val.sha256 === 'string' && val.sha256) derivedShas.add(val.sha256);
  };
  for (const it of manifest.items ?? []) {
    for (const h of [...(it.history ?? []), it]) {
      const srcSha = h?.source?.sha256 ?? null;
      if (h?.adopted?.stable_sha256) draftShas.add(h.adopted.stable_sha256);
      addDerived(h?.derived);
      if (h?.reading?.sha256 && h.reading.sha256 !== srcSha) derivedShas.add(h.reading.sha256);
      if (h?.evidence?.sha256 && h.evidence.sha256 !== srcSha) derivedShas.add(h.evidence.sha256);
    }
  }
  return { draftShas, derivedShas };
}

/** 判定给定原件字节是否属于插件生成聚合稿或已登记阅读派生稿（禁止回灌或冒充直放业务原稿）。 */
export function detectGeneratedArtifact(buf, manifest = null, { ownSourceSha = null } = {}) {
  if (!Buffer.isBuffer(buf)) return null;
  if (isTextUtf8(buf) && buf.toString('utf8').replace(/^\uFEFF/, '').trimStart().startsWith(GEN_MARK)) {
    return { code: 'generated_combined_draft', reason: '含插件生成聚合标记，属于派生聚合稿，禁止作为独立原件二次认领' };
  }
  if (!manifest) return null;
  const sha = sha256Hex(buf), { draftShas, derivedShas } = collectGeneratedDigests(manifest);
  if (draftShas.has(sha)) return { code: 'generated_draft_digest', reason: '字节摘要命中已登记生成聚合稿，禁止作为独立原件二次认领' };
  if (derivedShas.has(sha) && sha !== ownSourceSha) return { code: 'registered_derived_digest', reason: '字节摘要命中已登记阅读派生稿，禁止作为独立原件二次认领' };
  return null;
}

/** 扫描单据目录下 DIRECT 直放业务原稿（零写盘，自动排除插件生成聚合稿与已登记派生阅读稿）。 */
export function scanDirectOriginals(featureDir, manifest = null, { collectErrors = false } = {}) {
  const entries = [], errors = [];
  const fail = (err) => { if (collectErrors) errors.push(err); else throw new MaterialError(`「${err.path}」${err.reason}`); };
  for (const [rel, cls] of Object.entries(DIRECT)) {
    const full = path.join(featureDir, ...rel.split('/'));
    const st = fs.lstatSync(full, { throwIfNoEntry: false });
    if (!st) continue;
    if (st.isSymbolicLink()) { fail({ path: rel, kind: 'direct', class: cls, reason: '直放原稿不允许符号链接' }); continue; }
    if (!st.isFile()) continue;
    let buf;
    try { buf = fs.readFileSync(full); } catch (e) { fail({ path: rel, kind: 'direct', class: cls, reason: `无法读取直放原稿：${e.message}` }); continue; }
    const sha = sha256Hex(buf);
    if (!isTextUtf8(buf)) { fail({ path: rel, kind: 'direct', class: cls, sha256: sha, reason: '不是可读 UTF-8 文本' }); continue; }
    const reg = (manifest?.items ?? []).find(it => it.kind === 'direct' && (it.id === `direct:${rel}` || it.source?.direct_path === rel));
    if (detectGeneratedArtifact(buf, manifest, { ownSourceSha: reg?.source?.sha256 ?? null })) continue;
    entries.push({ rel, full, cls, sha, buf });
  }
  entries.sort((a, b) => cmpStr(a.rel, b.rel));
  return { entries, errors };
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
 * 严格只读盘点本单收件箱、直放业务原稿与已登记原件差异（供 status、导入与更新盘点共用，零写盘、不建目录）。
 */
export function inspectInboxInventory(projectRoot, feature, { featureDir: explicitDir = null, receipt = null } = {}) {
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
  const registeredByDirect = new Map();
  for (const it of manifest?.items ?? []) {
    const sha = it.source?.sha256 ?? null;
    if (it.source?.inbox_path) registeredByKey.set(it.source.inbox_path, { id: it.id, version: it.version, sha256: sha, class: it.class });
    if (it.kind === 'system' && it.id) registeredBySys.set(it.id, { id: it.id, version: it.version, sha256: sha, class: it.class });
    if (it.kind === 'direct' && (it.source?.direct_path || it.source?.path)) {
      const dRel = posix(it.source.direct_path ?? it.source.path);
      registeredByDirect.set(dRel, { id: it.id, version: it.version, sha256: sha, class: it.class });
    }
  }
  const excludedMap = new Map();
  for (const ex of [...(manifest?.notes?.source_selection?.excluded ?? []), ...(manifest?.notes?.excluded_inbox ?? [])]) {
    if (ex && typeof ex.path === 'string' && ex.path.trim()) {
      const p = posix(ex.path.trim()).replace(/^inbox\//, '');
      const val = { sha256: ex.sha256 ?? null, reason: ex.reason ?? '已明确排除' };
      if (ex.kind) excludedMap.set(`${ex.kind}:${p}`, val);
      else excludedMap.set(`any:${p}`, val);
    }
  }
  const findExcluded = (kind, key) => excludedMap.get(`${kind}:${key}`) ?? excludedMap.get(`any:${key}`) ?? null;

  const seenKeys = new Set();
  const items = [];
  for (const err of scan.errors) {
    if (!err.path || err.path.endsWith('.json')) continue;
    seenKeys.add(err.path);
    items.push({ path: err.path, kind: 'local', sha256: null, previous_sha256: registeredByKey.get(err.path)?.sha256 ?? null, state: 'unknown', reason: err.reason });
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
      items.push({ path: key, kind: 'local', sha256: null, previous_sha256: prevSha, state: 'unknown', ...(cls ? { class: cls } : {}), reason });
      continue;
    }
    const sha = sha256Hex(rawBuf);
    if (ext !== '.docx' && !IMG_EXTS.has(ext) && !isTextUtf8(rawBuf)) {
      const reason = '不是可读 UTF-8 文本、.docx 或图片';
      gaps.push({ path: key, reason });
      items.push({ path: key, kind: 'local', sha256: sha, previous_sha256: prevSha, state: 'unknown', ...(cls ? { class: cls } : {}), reason });
      continue;
    }
    if (ext !== '.docx' && !IMG_EXTS.has(ext)) {
      const gen = detectGeneratedArtifact(rawBuf, manifestBroken ? null : manifest, { ownSourceSha: prevSha });
      if (gen) {
        gaps.push({ path: key, code: gen.code, reason: gen.reason });
        items.push({ path: key, kind: 'local', sha256: sha, previous_sha256: prevSha, state: 'unknown', generated: true, ...(cls ? { class: cls } : {}), reason: gen.reason });
        continue;
      }
    }
    if (manifestBroken) {
      items.push({ path: key, kind: 'local', sha256: sha, previous_sha256: null, state: 'unknown', ...(cls ? { class: cls } : {}), reason: 'materials.json 不可读，无法比较历史版本' });
      continue;
    }
    const ex = findExcluded(r ? 'system' : 'local', key);
    if (ex && (!ex.sha256 || ex.sha256 === sha)) {
      items.push({ path: key, kind: r ? 'system' : 'local', sha256: sha, previous_sha256: prevSha, state: 'excluded', ...(cls ? { class: cls } : {}), reason: ex.reason });
      continue;
    }
    const state = prevSha && prevSha === sha ? 'imported' : 'pending';
    items.push({ path: key, kind: r ? 'system' : 'local', sha256: sha, previous_sha256: prevSha, state, ...(cls ? { class: cls } : {}) });
  }
  items.sort((a, b) => cmpStr(a.path, b.path));

  const directScan = scanDirectOriginals(featureDir, manifestBroken ? null : manifest, { collectErrors: true });
  const directItems = [], seenDirect = new Set();
  for (const err of directScan.errors) {
    seenDirect.add(err.path);
    gaps.push({ path: err.path, reason: err.reason });
    directItems.push({ path: err.path, kind: 'direct', id: `direct:${err.path}`, class: err.class, sha256: err.sha256 ?? null, previous_sha256: registeredByDirect.get(err.path)?.sha256 ?? null, state: 'unknown', reason: err.reason });
  }
  for (const d of directScan.entries) {
    seenDirect.add(d.rel);
    const prevSha = registeredByDirect.get(d.rel)?.sha256 ?? null;
    const base = { path: d.rel, kind: 'direct', id: `direct:${d.rel}`, class: d.cls, sha256: d.sha, previous_sha256: manifestBroken ? null : prevSha };
    if (manifestBroken) { directItems.push({ ...base, state: 'unknown', reason: 'materials.json 不可读，无法比较历史版本' }); continue; }
    const ex = findExcluded('direct', d.rel);
    if (ex && (!ex.sha256 || ex.sha256 === d.sha)) directItems.push({ ...base, state: 'excluded', reason: ex.reason });
    else directItems.push({ ...base, state: prevSha && prevSha === d.sha ? 'imported' : 'pending' });
  }
  directItems.sort((a, b) => cmpStr(a.path, b.path));

  const missing = [];
  if (!manifestBroken) {
    for (const [key, reg] of [...registeredByKey.entries()].sort((a, b) => cmpStr(a[0], b[0]))) {
      if (!seenKeys.has(key)) missing.push({ path: key, source_id: reg.id, previous_sha256: reg.sha256, reason: '已登记原件当前不在 inbox 目录（未推断删除已获批准）' });
    }
    for (const [rel, reg] of [...registeredByDirect.entries()].sort((a, b) => cmpStr(a[0], b[0]))) {
      if (!seenDirect.has(rel) && !fs.existsSync(path.join(featureDir, ...rel.split('/')))) missing.push({ path: rel, kind: 'direct', source_id: reg.id, previous_sha256: reg.sha256, reason: '已登记直放原件当前缺失（未推断删除已获批准）' });
    }
  }
  const systemItems = Array.isArray(receipt?.items)
    ? receipt.items.map(it => ({ path: it.origin, kind: 'system', id: it.role && it.ticket ? `system:${it.role}:${it.ticket}` : `system:${it.origin}`, role: it.role ?? null, ticket: it.ticket ?? null, revision: it.revision ?? null, sha256: it.original_sha256 ?? null, state: 'arrived' }))
    : null;
  return { inbox: 'inbox', exists, items, direct_items: directItems, ...(systemItems ? { system_items: systemItems } : {}), missing, gaps };
}
