/**
 * S06 `/story update` 单一控制器（schema:1 `state.json.update` + `AR/story-src/updates/<id>/record.json`）：
 * inputs / prepare / status / close / restore / feedback；
 * 保留 B/L/H 三方底稿比较、评审输入快照、不变项表、人工后改保护、多 CU 过期阶段只读汇总与 usage 计时衔接。
 */
import * as fs from 'node:fs';
import * as path from 'node:path';
import { fileURLToPath } from 'node:url';
import { checkDeliverV1 } from './publish.mjs';
import {
  checkFeedback, currentDisposition, feedbackRelated, phaseEvidence, readBlueprint,
} from '../../../../hooks/shared/framework-access.mjs';
import {
  atomicWriteJson, canonicalJson, driveNext, loadStateForFeature,
  materialGateState, resolveProjectPaths, sha256Hex,
} from './next-driver.mjs';
import { checkStoryReview, computeReviewIdentity, isRegistrationCurrent } from './review.mjs';
import { readJsonStrict, nowIso, posix } from './gates.mjs';
import { dropUpdateStart, recordUsage, updateStart, UsageError } from './usage.mjs';

export class UpdateError extends Error {}

const PHASES = ['spec', 'plan', 'coding', 'review', 'ut', 'testing'];
const ACTIVE = new Set(['open', 'restore_conflicted']);
const RESULTS = new Set(['materials', 'documents']);
const PUBLISHED_LOCAL = { 'AR-design.md': 'AR/story.md', 'design-review.md': 'blueprint/component-blueprint.review.md' };
const SHA64_RE = /^(?:sha256:)?([0-9a-fA-F]{64})$/;
const FEEDBACK_FILE = 'design-feedback.json';
const PRODUCTS = ['AR/story.md'];
const CONTRACT_FILE = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..', 'contracts', 'story-chapters.json');

function createTwoFilesPatch(rel, oldText, newText) {
  const a = oldText.split(/\r?\n/), b = newText.split(/\r?\n/);
  if (oldText === newText) return '';
  let head = 0;
  while (head < a.length && head < b.length && a[head] === b[head]) head += 1;
  let tail = 0;
  while (tail < a.length - head && tail < b.length - head && a[a.length - 1 - tail] === b[b.length - 1 - tail]) tail += 1;
  const aMid = a.slice(head, a.length - tail), bMid = b.slice(head, b.length - tail);
  return `--- 上次/${rel}\n+++ 现在/${rel}\n@@ -${head + 1},${aMid.length} +${head + 1},${bMid.length} @@\n${aMid.map(l => `-${l}`).join('\n')}${aMid.length && bMid.length ? '\n' : ''}${bMid.map(l => `+${l}`).join('\n')}\n`;
}

const fileSha = abs => (fs.existsSync(abs) && fs.statSync(abs).isFile() ? sha256Hex(fs.readFileSync(abs)) : null);
const normSha64 = v => SHA64_RE.exec(String(v ?? '').trim())?.[1]?.toLowerCase() ?? null;
const copyFileMkdir = (src, dst) => { fs.mkdirSync(path.dirname(dst), { recursive: true }); fs.copyFileSync(src, dst); };
const stamp15 = (d = new Date()) => d.toISOString().replace(/[-:]/g, '').replace('T', '-').slice(0, 15);
const toMomentMs = v => (typeof v === 'string' && /(?:Z|[+-]\d{2}:\d{2})$/i.test(v.trim()) ? Date.parse(v) : NaN);

function loadContractUpdateFiles() {
  const c = readJsonStrict(CONTRACT_FILE, 'contracts/story-chapters.json');
  const uf = c?.update_files;
  if (!uf) throw new UpdateError('contracts/story-chapters.json 缺少 update_files');
  return Object.fromEntries(['field_owned', 'protected', 'editable', 'regenerate'].map(k => [k, (uf[k] ?? []).map(String)]));
}

const matchesPattern = (rel, pat) => (pat.endsWith('/**') ? rel.startsWith(pat.slice(0, -2)) : rel === pat);

function classifyFile(rel, sets) {
  for (const kind of ['field_owned', 'protected', 'editable', 'regenerate']) {
    if (sets[kind].some(p => matchesPattern(rel, p))) return kind;
  }
  return 'protected';
}

const isReadingEvidence = rel => {
  const parts = rel.split('/');
  return parts.length > 4 && parts[0] === 'AR' && parts[1] === 'story-src' && parts[2] === 'figures' && parts[3].endsWith('.reading');
};

function scanOwned(featureRoot) {
  const sets = loadContractUpdateFiles(), out = {};
  const walk = dir => {
    for (const e of fs.readdirSync(dir, { withFileTypes: true }).sort((a, b) => a.name.localeCompare(b.name))) {
      const full = path.join(dir, e.name);
      if (e.isSymbolicLink()) continue;
      if (e.isDirectory()) { walk(full); continue; }
      const rel = posix(path.relative(featureRoot, full));
      if (!isReadingEvidence(rel) && ['editable', 'regenerate'].includes(classifyFile(rel, sets))) out[rel] = fileSha(full);
    }
  };
  if (fs.existsSync(featureRoot)) walk(featureRoot);
  return out;
}

const updatesDir = fr => path.join(fr, 'AR', 'story-src', 'updates');

function listUpdateRecords(fr) {
  const dir = updatesDir(fr);
  if (!fs.existsSync(dir)) return [];
  return fs.readdirSync(dir, { withFileTypes: true }).filter(e => e.isDirectory()).map(e => e.name).sort().map(rid => {
    const rf = path.join(dir, rid, 'record.json');
    if (!fs.existsSync(rf)) throw new UpdateError(`AR/story-src/updates/${rid} 缺 record.json`);
    return [rid, readJsonStrict(rf, `AR/story-src/updates/${rid}/record.json`)];
  });
}

const latestRec = (records, status = null, among = null) => [...records].reverse().find(([, r]) => (
  (!status && !among) || (status && r.status === status) || (among && among.has(r.status))
)) ?? null;

const lastValidClosedId = records => {
  const hit = [...records].reverse().find(([, r]) => r.status === 'closed' && r.kind !== 'story_baseline' && r.no_change_reused !== true);
  return hit ? hit[0] : null;
};

function ensureInitialized(paths) {
  const res = loadStateForFeature(paths);
  if (!res.ok) throw new UpdateError(res.error?.observed || 'state.json 无法读取');
  if (!res.state) throw new UpdateError(`需求 ${paths.feature} 尚未初始化：先执行 story-cli next --feature ${paths.feature}`);
  return res.state;
}

function readReceipt(paths) {
  if (!fs.existsSync(paths.fetchedPath)) return null;
  try { return readJsonStrict(paths.fetchedPath, paths.fetchedRel); } catch (e) {
    throw new UpdateError(`${paths.fetchedRel} 读不出来（${e.message}）：重跑取材，它会重写回执`);
  }
}

function fetchedThisRound(paths, st, records) {
  const rec = readReceipt(paths);
  if (!rec) return false;
  const fetchedMs = toMomentMs(rec.fetchedAt);
  if (Number.isNaN(fetchedMs)) throw new UpdateError(`${paths.fetchedRel} 的 fetchedAt 不是合法 ISO 8601 时刻：重跑取材`);
  const closed = latestRec(records, 'closed');
  const stamp = closed?.[1]?.closed_at || st.story?.registered_at || null;
  if (!stamp) return true;
  const stampMs = toMomentMs(stamp);
  return Number.isNaN(stampMs) || fetchedMs >= stampMs;
}

function listPendingInbox(paths) {
  const mat = fs.existsSync(paths.materialsPath) ? readJsonStrict(paths.materialsPath, paths.materialsRel) : { items: [] };
  const known = new Map();
  for (const it of mat.items ?? []) {
    if (it.kind !== 'answer' && it.source?.inbox_path) known.set(it.source.inbox_path, it.source.sha256);
  }
  const pending = [];
  const walk = dir => {
    for (const e of fs.readdirSync(dir, { withFileTypes: true }).sort((a, b) => a.name.localeCompare(b.name))) {
      const full = path.join(dir, e.name), rel = posix(path.relative(paths.inboxDir, full));
      if (rel === 'review' || rel.startsWith('review/')) continue;
      if (e.isDirectory()) { walk(full); continue; }
      if (e.name === '.classify.json' || e.name === 'README.md' || e.name === '.receipt.json') continue;
      if (!known.has(rel) || known.get(rel) !== fileSha(full)) pending.push(rel);
    }
  };
  if (fs.existsSync(paths.inboxDir)) walk(paths.inboxDir);
  return { mat, pending };
}

function scanCurrentSources(paths) {
  const seen = {}, unreadable = {};
  const { mat, pending } = listPendingInbox(paths);
  for (const it of mat.items ?? []) {
    if (it.kind !== 'answer' && it.source?.sha256) seen[`source:${it.id}`] = it.source.sha256;
    if (it.reading?.path && fs.existsSync(path.join(paths.featureRoot, ...it.reading.path.split('/')))) {
      seen[`current:${it.reading.path}`] = fileSha(path.join(paths.featureRoot, ...it.reading.path.split('/')));
    }
  }
  const direct = [...new Set([...Object.keys(mat.drafts ?? {}), 'RR/prd.md', 'SR/design.md', 'AR/design.md', 'AR/story-src/upstream.md', 'assets/ux/README.md'])];
  for (const rel of [...direct, ...PRODUCTS]) {
    const abs = path.join(paths.featureRoot, ...rel.split('/'));
    if (!fs.existsSync(abs)) continue;
    try { seen[PRODUCTS.includes(rel) ? rel : `current:${rel}`] = fileSha(abs); } catch (e) { unreadable[rel] = e.message; }
  }
  return { seen, unreadable, mat, pending };
}

function supersededHint(paths, mat, pending) {
  if (!pending.length) return [];
  const clsFile = path.join(paths.inboxDir, '.classify.json');
  const clsMap = fs.existsSync(clsFile) ? readJsonStrict(clsFile, `${paths.featureRel}/inbox/.classify.json`) : {};
  const known = (mat.items ?? []).filter(i => i.kind !== 'answer').map(i => [i.id, i.class]);
  return pending.flatMap(nw => {
    const cls = clsMap?.[nw] ?? null;
    const olds = [...new Set(known.filter(([, c]) => cls === null || c === cls).map(([id]) => id))].sort();
    return olds.length ? [{ new: nw, same_class: olds, note: `若 ${nw} 是其中某个来源的新版，读了在影响分析里写明；设计改依据哪一版由设计修订决定` }] : [];
  });
}

function keepAfterFiles(fr, current, afterDir) {
  let kept = 0;
  for (const k of Object.keys(current)) {
    const rel = k.startsWith('current:') ? k.slice(8) : (k.startsWith('source:') ? null : k);
    if (!rel) continue;
    const src = path.join(fr, ...rel.split('/'));
    if (fs.existsSync(src) && fs.statSync(src).isFile()) { copyFileMkdir(src, path.join(afterDir, ...rel.split('/'))); kept += 1; }
  }
  return kept;
}

function diffFiles(cur, base, unreadable) {
  if (!base) return { complete: false, added: [], modified: [], removed: [], unknown: Object.keys(cur).sort() };
  return {
    complete: true,
    added: Object.keys(cur).filter(k => !(k in base)).sort(),
    modified: Object.keys(cur).filter(k => k in base && cur[k] !== base[k]).sort(),
    removed: Object.keys(base).filter(k => !(k in cur) && !(k in unreadable)).sort(),
    unknown: [],
  };
}

function reviewBatchReceipts(fr, extraDirs = []) {
  const base = path.join(fr, 'inbox', 'review'), batches = {}, broken = {};
  const loadBatch = (bDir, label) => {
    const rFile = path.join(bDir, '.receipt.json');
    if (!fs.existsSync(rFile)) return;
    try {
      const payload = readJsonStrict(rFile, `${label}/.receipt.json`);
      if (!Array.isArray(payload?.items)) throw new Error('缺少 items 数组');
      batches[bDir] = payload;
    } catch (err) { broken[bDir] = err.message; }
  };
  if (fs.existsSync(base)) {
    for (const e of fs.readdirSync(base, { withFileTypes: true }).sort((a, b) => a.name.localeCompare(b.name))) {
      if (e.isDirectory()) loadBatch(path.join(base, e.name), `inbox/review/${e.name}`);
    }
  }
  for (const rel of extraDirs) {
    const clean = String(rel || '').replace(/\\/g, '/').replace(/^\/+|\/+$/g, '');
    if (!clean) continue;
    const bDir = path.join(fr, ...clean.split('/'));
    if (bDir.startsWith(fr + path.sep) && fs.existsSync(bDir) && fs.statSync(bDir).isDirectory() && !(bDir in batches) && !(bDir in broken)) {
      loadBatch(bDir, clean);
    }
  }
  return { base, batches, broken };
}

const REVIEW_ITEM_NAMES = new Set(['AR-design.md', 'review-feedback.md', 'review.md', 'design-review.md']);

function collectReviewInputs(paths) {
  const fr = paths.featureRoot, receipt = readReceipt(paths);
  const revOutDir = typeof receipt?.review_out === 'string' ? receipt.review_out.replace(/\\/g, '/').replace(/^\/+|\/+$/g, '') : '';
  const { base, batches, broken } = reviewBatchReceipts(fr, [revOutDir, receipt?.review_batch]);
  const out = [];
  const localEntry = p => ({ path: posix(path.relative(fr, p)), sha256: fileSha(p), origin: null, system_item: null, status: 'local', digest: null });
  const batchDirs = Object.keys(batches).sort();
  const curBatch = receipt?.review_batch ? path.join(fr, ...String(receipt.review_batch).split('/')) : revOutDir ? path.join(fr, ...revOutDir.split('/')) : batchDirs.at(-1) ?? null;
  if (curBatch && broken[curBatch]) throw new UpdateError(`${broken[curBatch]}：当前评审批次回执读不出`);
  const curReceipt = curBatch ? batches[curBatch] : null;
  const expected = [];
  if (Array.isArray(receipt?.review_out)) expected.push(...receipt.review_out);
  if (Array.isArray(receipt?.review_inputs)) expected.push(...receipt.review_inputs);
  if (!expected.length && (revOutDir || receipt?.delivery_return)) {
    const fromItems = (receipt?.items ?? []).filter(it => {
      if (!it || typeof it !== 'object') return false;
      const sv = typeof it.saved === 'string' ? it.saved.replace(/\\/g, '/').replace(/^\/+|\/+$/g, '') : '';
      return (revOutDir && (sv === revOutDir || sv.startsWith(`${revOutDir}/`))) || REVIEW_ITEM_NAMES.has(String(it.name ?? ''));
    });
    if (fromItems.length) expected.push(...fromItems);
    else if (Array.isArray(curReceipt?.items) && curReceipt.items.length) expected.push(...curReceipt.items.map(it => ({ ...it, status: it.status ?? 'fetched' })));
  }
  if (expected.length) {
    const curRel = curBatch ? posix(path.relative(fr, curBatch)) : null;
    const regPaths = new Set();
    for (const [bDir, payload] of Object.entries(batches)) {
      for (const it of payload.items ?? []) {
        if (typeof it?.saved !== 'string') continue;
        const abs = path.resolve(fr, ...it.saved.split('/'));
        if (abs.startsWith(path.resolve(bDir) + path.sep)) regPaths.add(posix(path.relative(fr, abs)));
      }
    }
    for (const item of expected) {
      const name = String(item?.name ?? ''), saved = typeof item?.saved === 'string' ? item.saved.trim().replace(/\\/g, '/') : '';
      const status = String(item?.status ?? 'fetched'), batch = curRel || (saved ? saved.split('/').slice(0, 3).join('/') : null);
      const entry = { path: saved || null, sha256: null, origin: item?.origin ?? null, system_item: name, status: ['failed', 'absent'].includes(status) ? status : 'fetched', digest: item?.digest ?? null, batch };
      if (['failed', 'absent'].includes(status)) entry.note = item?.note ?? (status === 'absent' ? '系统上没有这一份' : '');
      else if (!saved || !curBatch || !curReceipt) { entry.status = 'missing'; entry.note = '缺失原件或批次回执'; }
      else {
        const mate = (curReceipt.items ?? []).find(i => (typeof i?.saved === 'string' && saved && i.saved.replace(/\\/g, '/') === saved) || String(i?.name ?? '') === name);
        const sha = fileSha(path.join(fr, ...saved.split('/')));
        const rRel = `${batch}/.receipt.json`, rSha = fileSha(path.join(fr, ...rRel.split('/')));
        const cred = ['review_credential', 'return_id', 'revision_id', 'version_id'].map(k => item?.[k] ?? mate?.[k]).find(v => typeof v === 'string' && v.trim())?.trim() ?? null;
        if (!mate) Object.assign(entry, { status: 'missing', note: '批次回执里没有这一件' });
        else if (!sha) Object.assign(entry, { status: 'missing', receipt: rRel, receipt_sha256: rSha, note: '批次回执记了原件，盘上不在' });
        else if ((item.sha256 && normSha64(item.sha256) !== sha) || (mate.sha256 && normSha64(mate.sha256) !== sha)) {
          Object.assign(entry, { status: 'unreadable', receipt: rRel, receipt_sha256: rSha, note: '原件摘要与回执不符' });
        } else {
          Object.assign(entry, { sha256: sha, receipt: rRel, receipt_sha256: rSha, origin: entry.origin ?? mate?.origin ?? null, digest: entry.digest ?? mate?.digest ?? null, credential_status: cred ? 'verified' : 'unprovided_by_producer', ...(cred ? { review_credential: cred } : {}), ...(item.base_sha256 || mate.base_sha256 ? { base_sha256: item.base_sha256 || mate.base_sha256 } : {}), ...(item.base_path || mate.base_path ? { base_path: item.base_path || mate.base_path } : {}), ...(item.base_source || mate.base_source ? { base_source: item.base_source || mate.base_source } : {}) });
        }
      }
      out.push(entry);
    }
    if (fs.existsSync(base)) {
      const walkRev = d => {
        for (const e of fs.readdirSync(d, { withFileTypes: true }).sort((a, b) => a.name.localeCompare(b.name))) {
          const p = path.join(d, e.name);
          if (e.isDirectory()) walkRev(p);
          else if (e.name !== '.receipt.json' && !regPaths.has(posix(path.relative(fr, p)))) out.push(localEntry(p));
        }
      };
      walkRev(base);
    }
  } else if (fs.existsSync(base)) {
    const walkLoc = d => {
      for (const e of fs.readdirSync(d, { withFileTypes: true }).sort((a, b) => a.name.localeCompare(b.name))) {
        const p = path.join(d, e.name);
        if (e.isDirectory()) walkLoc(p);
        else if (e.name !== '.receipt.json') out.push(localEntry(p));
      }
    };
    walkLoc(base);
  }
  return out;
}

const revIdKey = e => JSON.stringify(e.system_item ? ['s', e.system_item, e.sha256 ?? e.status, e.review_credential ?? ''] : e.path ? ['l', e.path, e.sha256 ?? ''] : ['b', e.batch, e.status]);
const labelReview = rows => rows.map(e => ({ ...e, state: ({ fetched: '已取得', same: '已取得', failed: '失败', absent: '系统上没有', missing: '缺原件', unreadable: '摘要或身份不符', local: '未读' })[e.status] ?? '未读' }));

function resolveBaseFile(paths, st, item, wantSha, wantPath, srcNote, incomingPath = null) {
  const rawSha = normSha64(wantSha), normWant = String(wantPath || '').replace(/\\/g, '/').replace(/^\/+|\/+$/g, '');
  const normIncoming = String(incomingPath || '').replace(/\\/g, '/').replace(/^\/+|\/+$/g, '');
  const isDisallowed = rel => !rel || Object.values(PUBLISHED_LOCAL).includes(rel) || (normIncoming && rel === normIncoming) || rel.startsWith('inbox/') || rel.startsWith('.backups/local/');
  if (normWant && isDisallowed(normWant)) return null;
  if (!rawSha && !normWant && !(item in PUBLISHED_LOCAL)) return null;
  const fr = paths.featureRoot, cand = [];
  const pub = fs.existsSync(paths.publishPath) ? readJsonStrict(paths.publishPath, paths.publishRel) : null;
  if (pub?.archive?.items) {
    const info = pub.archive.items[item];
    if (info?.published?.path && info.published.sha256) cand.push([path.join(fr, ...info.published.path.split('/')), `已核发布副本（${info.published.path}）`, normSha64(info.published.sha256)]);
    if ((rawSha || normWant) && info?.before?.path && info.before.sha256) cand.push([path.join(fr, ...info.before.path.split('/')), `覆盖前远端备份（${info.before.path}）`, normSha64(info.before.sha256)]);
  }
  for (const b of [...(st.story_baselines ?? []), ...(st.story?.baseline ? [st.story.baseline] : [])].reverse()) {
    if (item === 'AR-design.md' && b?.path) {
      const f = path.join(paths.root, ...b.path.split('/'), 'story.md');
      if (fs.existsSync(f)) cand.push([f, `已登记基线（${b.path}）`, b.story_sha256]);
    }
  }
  const pubLocal = PUBLISHED_LOCAL[item];
  if (pubLocal) {
    for (const r of [...(st.update?.closed_rounds ?? [])].reverse()) {
      if (!r?.id) continue;
      const f = path.join(updatesDir(fr), r.id, 'after', ...pubLocal.split('/'));
      if (fs.existsSync(f)) cand.push([f, `已收口更新轮次（${r.id}/after/${pubLocal}）`, null]);
    }
  }
  if (normWant && normWant.startsWith('.backups/published/')) {
    const abs = path.join(fr, ...normWant.split('/'));
    if (abs.startsWith(fr + path.sep) && fs.existsSync(abs)) cand.push([abs, srcNote || normWant, rawSha || fileSha(abs)]);
  }
  for (const [abs, why, regSha] of cand) {
    if (!abs.startsWith(fr + path.sep) || !fs.existsSync(abs)) continue;
    const rel = posix(path.relative(fr, abs));
    if (isDisallowed(rel) || (normWant && rel !== normWant)) continue;
    const s = fileSha(abs);
    if (!s || (regSha && s !== regSha) || (rawSha && s !== rawSha)) continue;
    return [abs, s, srcNote || why];
  }
  return null;
}

function snapshotComparisonBases(paths, st, entries, beforeDir) {
  const out = [];
  for (const e of entries) {
    const item = String(e.system_item ?? '');
    if (!((item in PUBLISHED_LOCAL && ['fetched', 'same'].includes(e.status) && e.sha256) || e.base_sha256 || e.base_path)) continue;
    const hit = resolveBaseFile(paths, st, item, e.base_sha256, e.base_path, e.base_source, e.path);
    const rel = hit ? `.base/${path.posix.basename(item || String(e.path || 'base'), path.posix.extname(item || String(e.path || 'base')))}-${hit[1].slice(0, 16)}.md` : null;
    if (hit && rel) {
      const dst = path.join(beforeDir, ...rel.split('/'));
      if (!fs.existsSync(dst) || fileSha(dst) !== hit[1]) copyFileMkdir(hit[0], dst);
    }
    out.push({
      input_path: e.path ?? null, system_item: e.system_item ?? null, base_path: rel,
      base_sha256: hit ? hit[1] : null, status: hit ? 'resolved' : 'unresolved',
      provenance: hit ? hit[2] : `未找到 ${e.base_sha256 ? `${String(e.base_sha256).slice(0, 12)}…` : item} 可证明的共同底稿 B（保留 L 与 H 原件）`,
    });
  }
  return out;
}

function collectUnitFacts(paths) {
  if (!fs.existsSync(paths.blueprintPath)) return [];
  const read = readBlueprint(paths.root, paths.feature, 'draft', null, PHASES);
  if (read.status !== 'ok') return [{ blueprint_id: paths.feature, readable: false, why: (read.issues ?? []).map(i => i.message).join('；') || read.status }];
  return (read.units ?? []).map(u => {
    const ev = phaseEvidence(paths.root, u.feature_id, PHASES);
    const evMap = ev.status === 'ok' ? Object.fromEntries((ev.results ?? []).map(r => [r.phase, String(r.verdict)])) : Object.fromEntries(PHASES.map(p => [p, 'unknown']));
    const phases = (u.phase_reports ?? []).flatMap(r => {
      if (r.error) return [{ phase: r.phase, readable: false, why: r.error }];
      const sf = path.join(r.dir, 'summary.json');
      if (!fs.existsSync(sf)) return [];
      try {
        const d = JSON.parse(fs.readFileSync(sf, 'utf8').replace(/^\uFEFF/, ''));
        const fresh = evMap[r.phase] ?? 'unknown';
        return [{ phase: r.phase, readable: true, closure: d.closure_status, verdict: d.verdict, evidence: fresh, current: d.closure_status === 'closed' && fresh === 'fresh' }];
      } catch (e) { return [{ phase: r.phase, readable: false, why: e.message }]; }
    });
    const chain = phases.filter(x => x.readable).map(x => x.phase);
    const disp = chain.length ? currentDisposition(paths.root, u.feature_id, chain)
      : { status: 'ok', completion_eligible: null, release_ready: null, completion_blocking: [], release_blocking: [], disclosed: [] };
    const known = disp.status === 'ok';
    const curPhases = phases.map(p => {
      if (!p.readable) return p;
      const blocking = (disp.completion_blocking ?? []).filter(b => p.phase === b.phase || p.phase === b.owner);
      return { ...p, blocking, current: Boolean(p.current && known && !blocking.length) };
    });
    return { change_unit_id: u.change_unit_id, feature_id: u.feature_id, path: u.path, phases: curPhases, disposition: disp };
  });
}

function findStaleUnits(units) {
  const out = [];
  for (const u of units) {
    if (u.readable === false) { out.push({ blueprint_id: u.blueprint_id, why: u.why, phases: [] }); continue; }
    const old = (u.phases ?? []).filter(p => p.readable === false || p.closure !== 'closed' || p.evidence !== 'fresh' || (p.blocking?.length ?? 0) > 0);
    const d = u.disposition ?? {}, listed = new Set((u.phases ?? []).map(p => p.phase));
    const unit = Object.fromEntries([
      ['completion_blocking', (d.completion_blocking ?? []).filter(b => !listed.has(b.phase) && !listed.has(b.owner))],
      ['release_blocking', d.release_blocking ?? []], ['disclosed', d.disclosed ?? []],
    ].filter(([, v]) => v.length));
    const unknown = d.status === 'unknown' ? (d.why || '处置读不出') : null;
    if (old.length || Object.keys(unit).length || unknown) {
      out.push({
        change_unit_id: u.change_unit_id, feature_id: u.feature_id,
        ...(old.length ? { from: old[0].phase } : {}),
        phases: old.map(p => ({ phase: p.phase, evidence: p.evidence, closure: p.closure, blocking: p.blocking ?? [] })),
        ...(Object.keys(unit).length ? { unit } : {}), ...(unknown ? { disposition_unknown: unknown } : {}),
      });
    }
  }
  return out;
}

function unchangedRows(text) {
  const lines = text.split(/\r?\n/);
  const idx = lines.findIndex(l => /^#{2,4}\s+.*不变项/.test(l));
  if (idx < 0) return 0;
  const rows = [];
  for (const l of lines.slice(idx + 1)) {
    if (l.startsWith('#')) break;
    if (/^\s*\|.*\|\s*$/.test(l) && !/^\s*\|[\s:|-]+\|\s*$/.test(l)) rows.push(l);
  }
  return Math.max(rows.length - 1, 0);
}

function carryUpdateStart(paths, rid, rec) {
  const recAbs = path.join(updatesDir(paths.featureRoot), rid, 'record.json');
  try {
    if (!rec.started_at) {
      const started = updateStart(paths.featureRoot, paths.feature);
      if (!started) return null;
      rec.started_at = started;
      atomicWriteJson(recAbs, rec);
    }
    dropUpdateStart(paths.featureRoot, paths.feature);
    return null;
  } catch (e) {
    return `这一轮 update 的开始时刻还没移进记录（${e instanceof UsageError ? e.message : e.message}）：暂存保留着，下一次 prepare 或收口时照原值再移`;
  }
}

function importedSince(records, mat) {
  const closed = latestRec(records, 'closed');
  const prevSet = new Set((closed?.[1]?.sources ?? []).map(s => `${s.source_id}@${s.version}`));
  const all = (mat.items ?? []).filter(i => i.kind !== 'answer').map(i => ({ source_id: i.id, version: i.version, sha256: i.source?.sha256, class: i.class, dir: i.dir }));
  return closed ? all.filter(s => !prevSet.has(`${s.source_id}@${s.version}`)) : [];
}

function refreshUnresolvedBases(paths, st, rDir, rec) {
  const bases = rec.comparison_bases ?? [], answers = [...(rec.answers ?? []), ...(st.answers ?? [])];
  if (!bases.length || !answers.length) return;
  let changed = false;
  for (const b of bases) {
    const item = String(b.system_item ?? ''), inp = String(b.input_path ?? '');
    const others = bases.filter(x => x !== b && x.input_path).map(x => String(x.input_path));
    const hits = [], rawClaims = new Set();
    for (const a of answers) {
      if (!a || typeof a !== 'object') continue;
      const aInp = String(a.input_path ?? '').trim(), aItem = String(a.system_item ?? '').trim();
      const qtxt = String(a.question ?? ''), rtxt = String(a.reply ?? a.note ?? '');
      if (aInp && aInp !== inp) continue;
      if (!aInp && aItem && aItem !== item) continue;
      if (!aInp && !aItem) {
        const scope = (inp && rtxt.includes(inp)) || bases.length > 1 ? rtxt : `${qtxt} ${rtxt}`;
        if (!(inp && scope.includes(inp)) && !(item && scope.includes(item))) continue;
        if (others.some(o => scope.includes(o))) continue;
      }
      const shas = [...(a.base_sha256 ? [normSha64(a.base_sha256)].filter(Boolean) : []), ...[...rtxt.matchAll(/(?:sha256:)?([0-9a-fA-F]{64})/g)].map(m => m[1].toLowerCase())];
      const bPaths = [...(a.base_path ? [String(a.base_path).replace(/\\/g, '/').replace(/^\/+|\/+$/g, '')] : []), ...[...rtxt.matchAll(/((?:\.backups|AR|inbox)\/[^\s,，。;；)）"'`]+\.md)/g)].map(m => m[1].replace(/\\/g, '/'))].filter(p => p !== inp);
      const claims = shas.length === 1 && bPaths.length === 1 ? [[shas[0], bPaths[0]]] : [...new Set(shas).values()].map(s => [s, '']).concat([...new Set(bPaths).values()].map(p => ['', p]));
      const src = `开轮后人答补证（${a.ask_id || 'update'}/${a.item_id || 'reply'}）`;
      for (const [ws, wp] of claims) {
        rawClaims.add(`${ws}|${wp}`);
        const hit = resolveBaseFile(paths, st, item, ws, wp, src);
        if (hit) hits.push(hit);
      }
    }
    if (b.status === 'resolved') {
      const extra = [...new Set(hits.filter(h => h[1] !== b.base_sha256).map(h => h[1].slice(0, 12)))].sort();
      if (extra.length) { b.conflict_note = `同轮另收到冲突底稿补证（${extra.join(', ')}），已保留原固定 B（${String(b.base_sha256 ?? '').slice(0, 12)}）未改写`; changed = true; }
      continue;
    }
    const uniq = new Set(hits.map(h => h[1]));
    if (uniq.size > 1 || (hits.length === 1 && rawClaims.size > 1)) {
      b.provenance = '同轮补证存在冲突底稿证据，保留 L/H 与 unresolved，待人确认唯一交付底稿 B'; changed = true;
    } else if (uniq.size === 1) {
      const [abs, sha, prov] = hits[0];
      const rel = `.base/${path.posix.basename(item || inp || 'base', path.posix.extname(item || inp || 'base'))}-${sha.slice(0, 16)}.md`;
      copyFileMkdir(abs, path.join(rDir, 'before', ...rel.split('/')));
      Object.assign(b, { base_path: rel, base_sha256: sha, status: 'resolved', provenance: prov });
      changed = true;
    }
  }
  if (changed) atomicWriteJson(path.join(rDir, 'record.json'), rec);
}

function gatherFacts(paths, st, records) {
  const { seen, unreadable, mat, pending } = scanCurrentSources(paths);
  const baseClosed = latestRec(records, 'closed')?.[1]?.files ?? null;
  const diff = diffFiles(seen, baseClosed, unreadable);
  const reviewInputs = collectReviewInputs(paths);
  const prevRevIds = new Set((latestRec(records, 'closed', null)?.[1]?.review_inputs ?? []).map(revIdKey));
  return {
    current: seen, unreadable, diff, changed: [...diff.added, ...diff.modified, ...diff.removed],
    pending, superseded_hint: supersededHint(paths, mat, pending), imported: importedSince(records, mat),
    review_inputs: reviewInputs, review_new: reviewInputs.filter(e => !prevRevIds.has(revIdKey(e))),
  };
}

function buildUpdatePaths(paths) {
  return {
    project_root: posix(paths.root), feature_root: posix(paths.featureRoot),
    inbox: posix(paths.inboxDir), review_inbox: posix(path.join(paths.inboxDir, 'review')),
    fetch_batch: posix(path.join(paths.inboxDir, `fetch-${stamp15()}`)),
  };
}

function computeUpdateInputsBasis(paths, facts) {
  return sha256Hex(canonicalJson({
    feature: paths.feature,
    pending: facts.pending,
    changed: facts.changed,
    imported: facts.imported.map(i => `${i.source_id}@${i.version}`),
    review_inputs: facts.review_inputs.map(e => ({ path: e.path ?? null, sha256: e.sha256 ?? null, system_item: e.system_item ?? null, status: e.status })),
  }));
}

function loadUpdateGateOptions() {
  const c = readJsonStrict(CONTRACT_FILE, 'contracts/story-chapters.json');
  const opts = (c?.gates?.material_scope?.options ?? []).filter(o => o?.key);
  if (!opts.length) throw new UpdateError('contracts/story-chapters.json 缺少 gates.material_scope.options');
  return opts;
}

export function updateInputs(projectRoot, feature) {
  const paths = resolveProjectPaths(projectRoot, feature);
  const st = ensureInitialized(paths), records = listUpdateRecords(paths.featureRoot);
  const active = latestRec(records, null, ACTIVE);
  if (active) {
    const [rid] = active;
    return { ok: true, comparison: 'resume', update: rid, notes: `${paths.featureRel}/AR/story-src/updates/${rid}/update-notes.md`, paths: buildUpdatePaths(paths), action: `上一次 update（${rid}）还开着：先读它的 update-notes 与 before/ 接着做完或 restore` };
  }
  if (paths.source === 'system' && !fetchedThisRound(paths, st, records)) {
    throw new UpdateError('系统需求这一轮还没取上游：先调用 adapter fetch 取最新上游到 fetch_batch，再报输入');
  }
  const facts = gatherFacts(paths, st, records), basis = computeUpdateInputsBasis(paths, facts);
  const alreadyConfirmed = st.update?.confirmed_basis === basis && !st.update?.pending_supplement;
  let question = null;
  if (!alreadyConfirmed) {
    if (st.pending_question?.id?.startsWith('update-materials-') && st.pending_question.basis === basis) {
      question = st.pending_question;
    } else {
      const options = loadUpdateGateOptions();
      const nums = [...(st.answers ?? []), st.pending_question].map(x => Number(/^update-materials-(\d+)$/.exec(x?.id ?? '')?.[1] ?? 0));
      const nextId = `update-materials-${Math.max(0, ...nums) + 1}`;
      const recOpt = facts.pending.length ? (options.find(o => o.request)?.key ?? options[0].key) : (options.find(o => !o.request)?.key ?? options.at(-1).key);
      question = {
        id: nextId, stage: 'update', basis,
        question: facts.pending.length ? `本轮 update 有待导入材料（${facts.pending.join('、')}）：${options.map(o => `${o.key}=${o.label}`).join(' / ')}`
          : `本轮 update 输入已收集（变化 ${facts.changed.length} 项，评审输入 ${facts.review_inputs.length} 件），请确认：${options.map(o => `${o.key}=${o.label}`).join(' / ')}`,
        options: options.map(o => ({ key: o.key, label: o.label })), recommended: recOpt, created_at: nowIso(),
      };
      st.pending_question = question;
    }
  } else if (st.pending_question?.stage === 'update') {
    delete st.pending_question;
  }
  st.update = {
    open: null, closed_rounds: st.update?.closed_rounds ?? [], ...(st.update?.last_closed ? { last_closed: st.update.last_closed } : {}),
    stage: 'inputs', inputs_at: nowIso(), inputs_basis: basis,
    confirmed_basis: alreadyConfirmed ? basis : null,
    decision: alreadyConfirmed ? (st.update?.decision ?? null) : null,
    pending_supplement: Boolean(!alreadyConfirmed && st.update?.inputs_basis === basis && st.update?.pending_supplement),
  };
  atomicWriteJson(paths.statePath, st);
  return {
    ok: true, stage: 'inputs', confirmed: alreadyConfirmed, question, paths: buildUpdatePaths(paths), changed: facts.changed, unreadable: facts.unreadable,
    baseline: facts.diff.complete, pending: facts.pending, superseded_hint: facts.superseded_hint, imported: facts.imported,
    review_inputs: labelReview(facts.review_inputs), review_new: labelReview(facts.review_new),
    upstream: paths.source === 'system' ? readReceipt(paths) : null,
    action: alreadyConfirmed ? '已确认本轮输入：跑 story-cli update --action prepare --result <materials|documents>'
      : '若有补料请放入 inbox/ 并先 decide -> import -> 重跑 inputs；已齐直接 decide 后跑 update --action prepare --result <materials|documents>',
  };
}

export function updatePrepare(projectRoot, feature, { result = null } = {}) {
  const paths = resolveProjectPaths(projectRoot, feature);
  let st = ensureInitialized(paths), records = listUpdateRecords(paths.featureRoot);
  if (!RESULTS.has(result)) throw new UpdateError('prepare 要传 --result materials|documents');
  const active = latestRec(records, null, ACTIVE);
  if (active) {
    const [rid, rec] = active, rDir = path.join(updatesDir(paths.featureRoot), rid);
    if (result !== rec.requested_result) {
      if (rec.requested_result === 'documents') throw new UpdateError('已登记终点为 documents，不能降级为 materials');
      rec.requested_result = result;
      atomicWriteJson(path.join(rDir, 'record.json'), rec);
    }
    refreshUnresolvedBases(paths, st, rDir, rec);
    const gap = carryUpdateStart(paths, rid, rec);
    return {
      ok: true, comparison: 'resume', update: rid, requested_result: rec.requested_result,
      notes: `${paths.featureRel}/AR/story-src/updates/${rid}/update-notes.md`,
      comparison_bases: rec.comparison_bases ?? [], ...(gap ? { usage_error: gap } : {}),
    };
  }
  if (paths.source === 'system' && !fetchedThisRound(paths, st, records)) {
    throw new UpdateError('系统需求这一轮还没取上游：先调用 adapter fetch 取最新上游到 fetch_batch，再报输入');
  }
  const facts = gatherFacts(paths, st, records), basis = computeUpdateInputsBasis(paths, facts);
  if (facts.pending.length) throw new UpdateError(`inbox 里还有未导入的件：${facts.pending.join('、')}`);
  if (st.update?.stage !== 'inputs' || st.update?.inputs_basis !== basis) {
    throw new UpdateError('本轮输入尚未报盘或材料/评审输入已变化：先跑 story-cli update --action inputs 与 decide 确认后再 prepare');
  }
  if (st.pending_question?.stage === 'update' || st.update?.pending_supplement || st.update?.confirmed_basis !== basis) {
    throw new UpdateError('输入阶段还没完成补料/范围人答确认：先完成 decide 后再 prepare');
  }
  const stem = stamp15(); let rid = stem, idx = 1;
  while (fs.existsSync(path.join(updatesDir(paths.featureRoot), rid))) { idx += 1; rid = `${stem}-${idx}`; }
  const rDir = path.join(updatesDir(paths.featureRoot), rid), bDir = path.join(rDir, 'before');
  fs.mkdirSync(bDir, { recursive: true });
  const owned = scanOwned(paths.featureRoot);
  for (const rel of [...Object.keys(owned), 'AR/story-src/state.json']) {
    const src = path.join(paths.featureRoot, ...rel.split('/'));
    if (fs.existsSync(src)) copyFileMkdir(src, path.join(bDir, ...rel.split('/')));
  }
  const copiedRev = new Set();
  for (const e of facts.review_inputs) {
    if (e.path) copiedRev.add(e.path);
    const bRel = e.batch ? `${e.batch}/.receipt.json` : e.path ? `${path.posix.dirname(e.path)}/.receipt.json` : null;
    if (bRel) copiedRev.add(bRel);
  }
  for (const rel of copiedRev) {
    const src = path.join(paths.featureRoot, ...rel.split('/'));
    if (fs.existsSync(src)) copyFileMkdir(src, path.join(bDir, ...rel.split('/')));
  }
  const comparisonBases = snapshotComparisonBases(paths, st, facts.review_inputs, bDir);
  const prevClosedId = lastValidClosedId(records), baseAfter = prevClosedId ? path.join(updatesDir(paths.featureRoot), prevClosedId, 'after') : null;
  let diffsWritten = 0;
  for (const k of [...facts.diff.added, ...facts.diff.modified]) {
    const rel = k.startsWith('current:') ? k.slice(8) : (k.startsWith('source:') ? null : k);
    if (!rel) continue;
    const oldF = baseAfter ? path.join(baseAfter, ...rel.split('/')) : null, newF = path.join(paths.featureRoot, ...rel.split('/'));
    if (!oldF || !fs.existsSync(oldF) || !fs.existsSync(newF)) continue;
    const patch = createTwoFilesPatch(rel, fs.readFileSync(oldF, 'utf8'), fs.readFileSync(newF, 'utf8'));
    if (patch.trim()) {
      const outP = path.join(rDir, 'diff', `${rel.replace(/\//g, '__')}.diff`);
      fs.mkdirSync(path.dirname(outP), { recursive: true });
      fs.writeFileSync(outP, patch, 'utf8');
      diffsWritten += 1;
    }
  }
  const recRel = `${paths.featureRel}/AR/story-src/updates/${rid}/record.json`;
  st.update = {
    open: { id: rid, record: recRel },
    closed_rounds: st.update?.closed_rounds ?? [],
    ...(prevClosedId ? { last_closed: prevClosedId } : {}),
  };
  atomicWriteJson(paths.statePath, st);
  copyFileMkdir(paths.statePath, path.join(bDir, 'AR', 'story-src', 'state.json'));
  const beforeRel = `${paths.featureRel}/AR/story-src/updates/${rid}/before`;
  const rec = {
    schema: 1, feature: paths.feature, id: rid, opened_at: nowIso(), status: 'open', requested_result: result,
    inputs: { path: paths.materialsRel, sha256: fileSha(paths.materialsPath) },
    before: { path: beforeRel, sha256: sha256Hex(canonicalJson(owned)) },
    owned_before: owned, owned_after: null, files: facts.current, unreadable: facts.unreadable,
    comparison: facts.diff, sources: (facts.pending, scanCurrentSources(paths).mat.items ?? []).filter(i => i.kind !== 'answer').map(i => ({ source_id: i.id, version: i.version, sha256: i.source?.sha256, class: i.class, dir: i.dir })),
    review_inputs: facts.review_inputs, review_new_count: facts.review_new.length,
    comparison_bases: comparisonBases,
    materials: { pending: facts.pending, imported: facts.imported },
    mirror: { path: beforeRel, files: Object.keys(owned).length, review_inputs: copiedRev.size },
  };
  atomicWriteJson(path.join(rDir, 'record.json'), rec);
  const gap = carryUpdateStart(paths, rid, rec);
  const kind = (facts.changed.length || facts.imported.length || facts.review_new.length) ? 'changed'
    : (!facts.diff.complete || Object.keys(facts.unreadable).length) ? 'incomplete' : 'unchanged';
  return {
    ok: true, comparison: kind, update: rid, requested_result: result, changed: facts.changed, pending: facts.pending,
    superseded_hint: facts.superseded_hint, imported: facts.imported, review_inputs: labelReview(facts.review_inputs),
    comparison_bases: comparisonBases, unreadable: facts.unreadable, baseline: facts.diff.complete, diffs: diffsWritten, mirror: beforeRel,
    ...(gap ? { usage_error: gap } : {}),
  };
}

export function updateStatus(projectRoot, feature) {
  const paths = resolveProjectPaths(projectRoot, feature);
  const st = ensureInitialized(paths), records = listUpdateRecords(paths.featureRoot);
  const active = latestRec(records, null, ACTIVE), closed = latestRec(records, 'closed');
  const units = collectUnitFacts(paths), stale = findStaleUnits(units);
  const out = { ok: true, rounds: records.length, units, stale_units: stale, stage: st.update?.stage ?? null, paths: buildUpdatePaths(paths) };
  if (active) {
    const [rid, rec] = active, notes = path.join(updatesDir(paths.featureRoot), rid, 'update-notes.md');
    return {
      ...out, open: rid, opened_at: rec.opened_at, requested_result: rec.requested_result,
      restore_conflicts: rec.restore_conflicts ?? [],
      notes: fs.existsSync(notes) ? `${paths.featureRel}/AR/story-src/updates/${rid}/update-notes.md` : null,
    };
  }
  return { ...out, open: null, last_closed: closed?.[0] ?? null };
}

export function updateClose(projectRoot, feature) {
  const paths = resolveProjectPaths(projectRoot, feature);
  const st = ensureInitialized(paths), records = listUpdateRecords(paths.featureRoot);
  const active = latestRec(records, null, ACTIVE);
  if (!active) throw new UpdateError('没有开着的更新可以收口：先执行 update --action prepare');
  const [rid, rec] = active, rDir = path.join(updatesDir(paths.featureRoot), rid);
  if (rec.status === 'restore_conflicted') throw new UpdateError(`${rid} 还有未处理的恢复冲突，先完成 restore 后再 close`);
  const notes = path.join(rDir, 'update-notes.md');
  if (!fs.existsSync(notes) || !fs.readFileSync(notes, 'utf8').trim()) throw new UpdateError(`${rid} 缺少 update-notes.md`);
  const nText = fs.readFileSync(notes, 'utf8');
  if (unchangedRows(nText) < 1) throw new UpdateError(`${rid} 的 update-notes.md 缺「不变项与理由」表格行`);
  const before = rec.owned_before ?? {};
  const touchedStory = PRODUCTS.filter(rel => fileSha(path.join(paths.featureRoot, ...rel.split('/'))) !== (before[rel] ?? null));
  if (rec.requested_result === 'materials' && touchedStory.length) {
    throw new UpdateError(`终点为 materials 却改动了 ${touchedStory.join('、')}：请先 --action prepare --result documents`);
  }
  let noChangeReused = false;
  if (rec.requested_result === 'documents' && (fs.existsSync(paths.storyPath) || st.story)) {
    const del = checkDeliverV1(paths.root, paths.feature);
    if (!del.deliverable) throw new UpdateError(`documents 收口前 Story 交付校验未通过：${del.problems.join('；')}`);
    const idNow = computeReviewIdentity(paths.root, paths.feature), revNow = checkStoryReview(paths.root, paths.feature, idNow);
    if (!touchedStory.length && st.story && isRegistrationCurrent(paths, st, idNow, revNow)) {
      noChangeReused = true;
    }
  }
  const snapRev = rec.review_inputs ?? [], snapKeys = new Set(snapRev.map(revIdKey)), snapById = new Map(snapRev.map(e => [e.path || e.system_item, e]));
  const curRev = collectReviewInputs(paths);
  const notCarried = [
    ...snapRev.filter(e => ['failed', 'missing', 'unreadable'].includes(e.status)).map(e => ({ path: e.path ?? null, system_item: e.system_item ?? null, status: e.status, sha256: null, reason: e.note || `prepare 固定快照时状态为 ${e.status}` })),
    ...curRev.filter(cur => {
      if (['failed', 'absent'].includes(cur.status)) return false;
      if (!snapKeys.has(revIdKey(cur))) return true;
      const prev = snapById.get(cur.path || cur.system_item);
      return Boolean(prev?.sha256 && cur.sha256 && prev.sha256 !== cur.sha256);
    }).map(cur => ({ path: cur.path ?? null, system_item: cur.system_item ?? null, status: cur.status, sha256: cur.sha256 ?? null, reason: 'prepare 快照之后才到或发生变更，留在评审用途区供下次 update 处理' })),
  ];
  const nowOwned = scanOwned(paths.featureRoot);
  rec.owned_after = Object.fromEntries([...new Set([...Object.keys(before), ...Object.keys(nowOwned)])].sort().map(k => [k, nowOwned[k] ?? null]));
  const { seen, unreadable, mat } = scanCurrentSources(paths);
  const kept = keepAfterFiles(paths.featureRoot, seen, path.join(rDir, 'after'));
  const units = collectUnitFacts(paths), stale = findStaleUnits(units);
  const gap = carryUpdateStart(paths, rid, rec);
  const closedAt = nowIso(), prevClosed = lastValidClosedId(records), recRel = `${paths.featureRel}/AR/story-src/updates/${rid}/record.json`;
  Object.assign(rec, {
    status: 'closed', closed_at: closedAt, files: seen, unreadable,
    sources: (mat.items ?? []).filter(i => i.kind !== 'answer').map(i => ({ source_id: i.id, version: i.version, sha256: i.source?.sha256, class: i.class, dir: i.dir })),
    notes: `${paths.featureRel}/AR/story-src/updates/${rid}/update-notes.md`,
    after: { path: `${paths.featureRel}/AR/story-src/updates/${rid}/after`, files: kept, sha256: sha256Hex(canonicalJson(seen)) },
    diff: rec.comparison?.added || rec.comparison?.modified ? { path: `${paths.featureRel}/AR/story-src/updates/${rid}/diff`, sha256: sha256Hex(canonicalJson(rec.comparison)) } : null,
    units, stale_units: stale, review_inputs_not_carried: notCarried,
    ...(noChangeReused ? { no_change_reused: true } : {}),
  });
  atomicWriteJson(path.join(rDir, 'record.json'), rec);
  const prevRounds = Array.isArray(st.update?.closed_rounds) ? st.update.closed_rounds.filter(x => x.id !== rid) : [];
  const nextClosed = [...prevRounds, { id: rid, record: recRel, closed_at: closedAt }];
  st.update = { open: null, closed_rounds: nextClosed, last_closed: noChangeReused && prevClosed ? prevClosed : rid };
  atomicWriteJson(paths.statePath, st);
  const uRes = recordUsage(paths.root, 'close', { feature: paths.feature });
  let nextCard = null;
  try { nextCard = driveNext(paths.root, paths.feature); } catch {}
  return {
    ok: true, update: rid, status: 'closed', requested_result: rec.requested_result, compared_next_time: kept,
    ...(noChangeReused ? { no_change_reused: true } : {}),
    ...(gap ? { usage_error: gap } : {}), ...(!uRes.ok ? { usage_errors: uRes.errors } : {}),
    unreadable, units, stale_units: stale, review_inputs_not_carried: notCarried,
    next: nextCard?.next ?? 'status',
  };
}

export function updateRestore(projectRoot, feature) {
  const paths = resolveProjectPaths(projectRoot, feature);
  const st = ensureInitialized(paths), records = listUpdateRecords(paths.featureRoot);
  const active = latestRec(records, null, ACTIVE);
  if (!active) throw new UpdateError('没有开着的更新可以还原');
  const [rid, rec] = active, rDir = path.join(updatesDir(paths.featureRoot), rid), bDir = path.join(rDir, 'before');
  if (!fs.existsSync(bDir)) throw new UpdateError(`${rid} 缺少 before/，无法还原`);
  const before = rec.owned_before ?? {}, after = rec.owned_after ?? null, current = scanOwned(paths.featureRoot);
  const keys = [...new Set([...Object.keys(before), ...Object.keys(current), ...(after ? Object.keys(after) : [])])].sort();
  const snapDir = path.join(rDir, `restore-${stamp15()}`), snapRel = `${paths.featureRel}/AR/story-src/updates/${rid}/${path.basename(snapDir)}`;
  for (const k of keys) {
    if (current[k] && current[k] !== before[k]) copyFileMkdir(path.join(paths.featureRoot, ...k.split('/')), path.join(snapDir, ...k.split('/')));
  }
  const items = [], conflicts = [], restored = [], removed = [];
  for (const rel of keys) {
    if (rel === 'AR/story-src/materials.json') continue;
    const was = before[rel] ?? null, nowSha = current[rel] ?? null, afterSha = after ? (after[rel] ?? null) : null;
    if (nowSha === was) {
      items.push({ file: rel, before_sha256: was, after_sha256: afterSha, observed_sha256: nowSha, action: 'already_restored' });
      continue;
    }
    if (after !== null && rel in after && nowSha === afterSha) {
      const dst = path.join(paths.featureRoot, ...rel.split('/')), src = path.join(bDir, ...rel.split('/'));
      if (was === null) {
        fs.unlinkSync(dst); removed.push(rel);
        items.push({ file: rel, before_sha256: null, after_sha256: afterSha, observed_sha256: nowSha, action: 'restored' });
        continue;
      }
      if (fs.existsSync(src) && fileSha(src) === was) {
        copyFileMkdir(src, dst); restored.push(rel);
        items.push({ file: rel, before_sha256: was, after_sha256: afterSha, observed_sha256: nowSha, action: 'restored' });
        continue;
      }
    }
    items.push({ file: rel, before_sha256: was, after_sha256: afterSha, observed_sha256: nowSha, action: 'preserved' });
    conflicts.push({
      file: rel,
      before: was ? `${paths.featureRel}/AR/story-src/updates/${rid}/before/${rel}` : null,
      current: nowSha ? `${snapRel}/${rel}` : null,
      why: after === null || !(rel in after) ? '本轮没到完成点，改动没有登记的那一版可比' : '本轮完成点之后又改过',
    });
  }
  const at = nowIso();
  rec.status = conflicts.length ? 'restore_conflicted' : 'restored';
  rec.restored_at = at;
  rec.restore_conflicts = conflicts;
  rec.restore_copy = snapRel;
  rec.restore = { at, items };
  atomicWriteJson(path.join(rDir, 'record.json'), rec);
  if (!conflicts.length) {
    const prevClosed = lastValidClosedId(records);
    st.update = { open: null, closed_rounds: st.update?.closed_rounds ?? [], last_restored: rid, ...(prevClosed ? { last_closed: prevClosed } : {}) };
    atomicWriteJson(paths.statePath, st);
  }
  return { ok: true, update: rid, status: rec.status, restored, removed, conflicts, restore: rec.restore };
}

function rulingEvidenceProblems(paths, rec, rid, items) {
  const fr = paths.featureRoot, mat = fs.existsSync(paths.materialsPath) ? readJsonStrict(paths.materialsPath, paths.materialsRel) : { items: [], drafts: {} };
  const byPath = new Map();
  for (const it of mat.items ?? []) {
    if (it.source?.path && it.source?.sha256) byPath.set(it.source.path, { kind: it.kind, sha: it.source.sha256 });
    if (it.reading?.path && it.reading?.sha256) byPath.set(it.reading.path, { kind: it.kind, sha: it.reading.sha256, origPath: it.source?.path, origSha: it.source?.sha256 });
  }
  const revMap = new Map();
  for (const e of (rec?.review_inputs ?? [])) {
    if (!e.path || !e.sha256 || !['fetched', 'same', 'local'].includes(e.status)) continue;
    revMap.set(e.path, e.sha256);
    if (rid) revMap.set(`AR/story-src/updates/${rid}/before/${e.path}`, e.sha256);
  }
  const probs = [];
  for (const it of items ?? []) {
    if (it?.kind !== 'authoritative_ruling') continue;
    const refs = Array.isArray(it.evidence_refs) ? it.evidence_refs : [];
    const fid = it.feedback_id || '(未编号)';
    if (!refs.length) { probs.push(`${fid} 是有权裁决却没有引用 evidence_refs`); continue; }
    let human = 0; const tech = [];
    for (const raw of refs) {
      const s = typeof raw === 'string' ? raw : (raw?.path || raw?.ref || '');
      let rel = String(s).trim().replace(/\\/g, '/').replace(/^\/+/, '');
      if (rel.startsWith(`${paths.featureRel}/`)) rel = rel.slice(paths.featureRel.length + 1);
      const abs = path.resolve(fr, ...rel.split('/'));
      if (!rel || (!abs.startsWith(fr + path.sep)) || !fs.existsSync(abs) || !fs.statSync(abs).isFile()) {
        probs.push(`${fid} 的 evidence_refs「${s}」不在需求目录或读不到`); continue;
      }
      if (revMap.has(rel)) {
        if (fileSha(abs) !== revMap.get(rel)) {
          probs.push(`${fid} 的 evidence_refs「${rel}」摘要漂移或与本轮快照不一致`); continue;
        }
        human += 1; continue;
      }
      const row = byPath.get(rel);
      if (row) {
        const have = fileSha(abs);
        if (have !== row.sha || (row.origPath && fileSha(path.join(fr, ...row.origPath.split('/'))) !== row.origSha)) {
          probs.push(`${fid} 的 evidence_refs「${rel}」摘要漂移或原件不在盘上`); continue;
        }
        human += 1; continue;
      }
      tech.push(rel);
    }
    if (!probs.length && !human) probs.push(`${fid} 的裁决只引了技术佐证（${tech.join('、')}），缺少已导出人答、材料索引原件或本轮评审输入`);
  }
  return probs;
}

export function updateFeedback(projectRoot, feature, { questioningCandidate = null } = {}) {
  const paths = resolveProjectPaths(projectRoot, feature);
  const st = ensureInitialized(paths), records = listUpdateRecords(paths.featureRoot);
  const active = latestRec(records, null, ACTIVE);
  const rid = active ? active[0] : null, rec = active ? active[1] : null;
  const fbPath = rid ? path.join(updatesDir(paths.featureRoot), rid, FEEDBACK_FILE) : path.join(paths.srcDir, 'answers', FEEDBACK_FILE);
  const fbRel = posix(path.relative(paths.root, fbPath));
  if (!fs.existsSync(fbPath)) throw new UpdateError(`还没有 ${fbRel}`);
  if (!fs.existsSync(paths.blueprintPath)) throw new UpdateError('还没有同根蓝图：设计反馈评的是原生蓝图');
  const doc = readJsonStrict(fbPath, fbRel);
  const cand = String(questioningCandidate ?? '').trim();
  const digest = fileSha(fbPath), state = (rec ? rec.design_feedback : st.design_feedback) ?? {};
  let reviewed = st.blueprint?.revision ?? null;
  if (state.digest !== digest || !state.eligible || (state.questioning_candidate ?? '') !== cand) {
    if (reviewed === null && !cand) throw new UpdateError('还没有已准入蓝图或成文登记：首次反馈需传 --questioning-candidate <candidate.yaml>');
    const out = checkFeedback(paths.root, paths.feature, doc, cand || null);
    const probs = [...rulingEvidenceProblems(paths, rec, rid, doc.items)];
    if (reviewed === null) {
      if (!out.questioning?.revision) {
        const fb = { path: fbRel, digest, blueprint_id: paths.feature, source_revision: doc.source_revision, reviewed_revision: null, questioning_candidate: cand, items: [], problems: probs, native_issues: out.issues ?? [], candidates: null, eligible: false };
        if (rec) { rec.design_feedback = fb; atomicWriteJson(path.join(updatesDir(paths.featureRoot), rid, 'record.json'), rec); }
        else { st.design_feedback = fb; atomicWriteJson(paths.statePath, st); }
        return { ok: false, ...fb, feedback: [] };
      }
      reviewed = Number(out.questioning.revision);
    }
    if (doc.source_revision !== reviewed) probs.push(`source_revision 应是被评版本 ${reviewed}（写的是 ${doc.source_revision}）`);
    const eligible = !probs.length && out.status === 'ok';
    const fb = {
      path: fbRel, digest, blueprint_id: paths.feature, source_revision: doc.source_revision, reviewed_revision: reviewed,
      questioning_candidate: cand, items: doc.items ?? [], problems: probs, native_issues: out.issues ?? [],
      candidates: eligible ? out.candidates : null, eligible, ...(out.questioning ? { questioning: out.questioning } : {}),
    };
    if (rec) { rec.design_feedback = fb; atomicWriteJson(path.join(updatesDir(paths.featureRoot), rid, 'record.json'), rec); }
    else { st.design_feedback = fb; atomicWriteJson(paths.statePath, st); }
  }
  const curFb = (rec ? rec.design_feedback : st.design_feedback) ?? {};
  const ids = (curFb.items ?? []).map(i => i.feedback_id);
  const relOut = feedbackRelated(paths.root, paths.feature, fbRel, ids);
  const observed = (curFb.items ?? []).map(it => ({ ...it, state: '待确认', related_decisions: relOut.related?.[it.feedback_id] ?? [] }));
  return { ok: true, update: rid, where: fbRel, feedback: observed, eligible: Boolean(curFb.eligible), problems: curFb.problems ?? [], native_issues: curFb.native_issues ?? [], candidates: curFb.candidates ?? null, source_revision: curFb.source_revision, reviewed_revision: curFb.reviewed_revision };
}

export function recordBaseline(projectRoot, feature) {
  const paths = resolveProjectPaths(projectRoot, feature);
  const records = listUpdateRecords(paths.featureRoot);
  if (records.some(([, r]) => r.kind !== 'story_baseline')) return null;
  for (const [id] of records) fs.rmSync(path.join(updatesDir(paths.featureRoot), id), { recursive: true, force: true });
  const rid = `${stamp15()}-story`, rDir = path.join(updatesDir(paths.featureRoot), rid);
  const { seen, unreadable, mat } = scanCurrentSources(paths);
  const kept = keepAfterFiles(paths.featureRoot, seen, path.join(rDir, 'after'));
  atomicWriteJson(path.join(rDir, 'record.json'), {
    schema: 1, feature: paths.feature, id: rid, kind: 'story_baseline', status: 'closed', closed_at: nowIso(),
    files: seen, unreadable, after: { path: `${paths.featureRel}/AR/story-src/updates/${rid}/after`, files: kept },
    sources: (mat.items ?? []).filter(i => i.kind !== 'answer').map(i => ({ source_id: i.id, version: i.version, sha256: i.source?.sha256, class: i.class, dir: i.dir })),
  });
  return rid;
}

export function recordOwnedAfter(projectRoot, feature) {
  const paths = resolveProjectPaths(projectRoot, feature);
  const active = latestRec(listUpdateRecords(paths.featureRoot), null, ACTIVE);
  if (!active) return null;
  const [rid, rec] = active, nowOwned = scanOwned(paths.featureRoot);
  rec.owned_after = Object.fromEntries([...new Set([...Object.keys(rec.owned_before ?? {}), ...Object.keys(nowOwned)])].sort().map(k => [k, nowOwned[k] ?? null]));
  atomicWriteJson(path.join(updatesDir(paths.featureRoot), rid, 'record.json'), rec);
  return rid;
}
