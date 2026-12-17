/**
 * S06 `/story update` 单一控制器（schema:1 `state.json.update` + `AR/story-src/updates/<id>/record.json`）：
 * inputs / prepare / status / close / restore / feedback；
 * 保留 B/L/H 三方底稿比较、评审输入快照、不变项表、人工后改保护、多 CU 过期阶段只读汇总与 usage 计时衔接。
 */
import * as fs from 'node:fs';
import * as path from 'node:path';
import { fileURLToPath } from 'node:url';
import { checkDeliverV1, derivePublishState, readPublishHistory } from './publish.mjs';
import {
  checkFeedback, currentDisposition, feedbackRelated, phaseEvidence, readBlueprint,
} from '../../../../hooks/shared/framework-access.mjs';
import {
  atomicWriteJson, canonicalJson, driveNext, loadStateForFeature,
  materialGateState, resolveProjectPaths, sha256Hex, unchangedRows,
} from './next-driver.mjs';
import { checkStoryReview, computeReviewIdentity, isRegistrationCurrent } from './review.mjs';
import { readJsonStrict, nowIso, posix } from './gates.mjs';
import { formalFigures } from './figures.mjs';
import { listPendingInbox, scanCurrentSources } from './materials.mjs';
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

function scanOwned(featureRoot) {
  const sets = loadContractUpdateFiles(), out = {};
  const walk = dir => {
    for (const e of fs.readdirSync(dir, { withFileTypes: true }).sort((a, b) => a.name.localeCompare(b.name))) {
      const full = path.join(dir, e.name);
      if (e.isSymbolicLink()) continue;
      if (e.isDirectory()) { walk(full); continue; }
      const rel = posix(path.relative(featureRoot, full));
      if (['editable', 'regenerate'].includes(classifyFile(rel, sets))) out[rel] = fileSha(full);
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

function readRegistrationBaseline(paths, st) {
  const candidates = [
    ...(st?.story?.baseline ? [st.story.baseline] : []),
    ...[...(st?.story_baselines ?? [])].reverse(),
  ];
  const seen = new Set();
  for (const b of candidates) {
    if (!b?.path || seen.has(b.path)) continue;
    seen.add(b.path);
    const baseAbs = path.join(paths.root, ...String(b.path).split('/'));
    const mfAbs = path.join(baseAbs, 'manifest.json');
    if (!fs.existsSync(mfAbs)) continue;
    const mf = readJsonStrict(mfAbs, `${b.path}/manifest.json`);
    if (mf?.sources_baseline && typeof mf.sources_baseline === 'object') {
      return { baselinePath: b.path, baselineAbs: baseAbs, manifest: mf, ...mf.sources_baseline };
    }
  }
  return null;
}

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

function fetchedThisRound(paths, st, records, roundStartIso = null) {
  const rec = readReceipt(paths);
  if (!rec) return false;
  if (rec.reqNo && rec.reqNo !== paths.feature) {
    throw new UpdateError(`${paths.fetchedRel} 单号为 ${rec.reqNo}，与当前需求 ${paths.feature} 不匹配`);
  }
  const fetchedMs = toMomentMs(rec.fetchedAt);
  if (Number.isNaN(fetchedMs)) throw new UpdateError(`${paths.fetchedRel} 的 fetchedAt 不是合法 ISO 8601 时刻：重跑取材`);
  const closed = latestRec(records, 'closed');
  const boundaries = [closed?.[1]?.closed_at, st.story?.registered_at, roundStartIso]
    .map(toMomentMs)
    .filter(ms => !Number.isNaN(ms));
  if (!boundaries.length) return true;
  return fetchedMs >= Math.max(...boundaries);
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
        if (curReceipt.reqNo && curReceipt.reqNo !== paths.feature) {
          Object.assign(entry, { status: 'unreadable', note: `批次回执单号 ${curReceipt.reqNo} 与当前需求 ${paths.feature} 不符` });
          out.push(entry);
          continue;
        }
        const mate = (curReceipt.items ?? []).find(i => (
          typeof i?.saved === 'string'
          && i.saved.replace(/\\/g, '/') === saved
          && (!name || String(i?.name ?? '') === name)
        ));
        const sha = fileSha(path.join(fr, ...saved.split('/')));
        const rRel = `${batch}/.receipt.json`, rSha = fileSha(path.join(fr, ...rRel.split('/')));
        const explicitBaseSha = normSha64(item.reviewed_base_sha256 ?? mate?.reviewed_base_sha256 ?? item.base_sha256 ?? mate?.base_sha256);
        const explicitBasePath = (item.reviewed_base_path ?? mate?.reviewed_base_path ?? item.base_path ?? mate?.base_path) || null;
        const explicitBaseSource = (item.reviewed_base_source ?? mate?.reviewed_base_source ?? item.base_source ?? mate?.base_source) || null;
        if (!mate) Object.assign(entry, { status: 'missing', note: '批次回执里没有匹配同件键与路径的条目' });
        else if (!sha) Object.assign(entry, { status: 'missing', receipt: rRel, receipt_sha256: rSha, note: '批次回执记了原件，盘上不在' });
        else if ((item.sha256 && normSha64(item.sha256) !== sha) || (mate.sha256 && normSha64(mate.sha256) !== sha)) {
          Object.assign(entry, { status: 'unreadable', receipt: rRel, receipt_sha256: rSha, note: '原件摘要与回执不符' });
        } else {
          Object.assign(entry, {
            sha256: sha, receipt: rRel, receipt_sha256: rSha,
            origin: entry.origin ?? mate?.origin ?? null,
            digest: entry.digest ?? mate?.digest ?? null,
            credential_status: explicitBaseSha || explicitBasePath ? 'declared_base' : 'unprovided_by_producer',
            ...(explicitBaseSha ? { base_sha256: explicitBaseSha } : {}),
            ...(explicitBasePath ? { base_path: explicitBasePath } : {}),
            ...(explicitBaseSource ? { base_source: explicitBaseSource } : {}),
          });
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

const revIdKey = e => JSON.stringify(e.system_item ? ['s', e.system_item, e.batch ?? '', e.path ?? '', e.sha256 ?? e.status] : e.path ? ['l', e.path, e.sha256 ?? ''] : ['b', e.batch, e.status]);
const labelReview = rows => rows.map(e => ({ ...e, state: ({ fetched: '已取得', same: '已取得', failed: '失败', absent: '系统上没有', missing: '缺原件', unreadable: '摘要或身份不符', local: '未读' })[e.status] ?? '未读' }));

/**
 * 列出本单同件可核验的共同底稿候选（S06 §11.3）：
 * 来源严格限定为 §10 逐件发布/恢复历史中已核原件、已登记基线原件，
 * 绝不把当前 L（AR/story.md）、评审输入 H（inbox/）、.backups/local/ 或未登记副本列入候选。
 */
function listVerifiableBaseCandidates(paths, st, item, incomingPath = null) {
  const fr = paths.featureRoot;
  const normIncoming = String(incomingPath || '').replace(/\\/g, '/').replace(/^\/+|\/+$/g, '');
  const isDisallowed = rel => !rel || Object.values(PUBLISHED_LOCAL).includes(rel) || (normIncoming && rel === normIncoming) || rel.startsWith('inbox/') || rel.startsWith('.backups/local/');
  const out = [];
  const seen = new Set();
  const pushCand = (ref, abs, sha, label, kind) => {
    if (!abs || !abs.startsWith(fr + path.sep) || !fs.existsSync(abs)) return;
    const rel = posix(path.relative(fr, abs));
    if (isDisallowed(rel)) return;
    const actualSha = fileSha(abs);
    if (!actualSha || (sha && actualSha !== sha)) return;
    const key = `${rel}|${actualSha}`;
    if (seen.has(key)) return;
    seen.add(key);
    out.push({ ref, path: rel, abs, sha256: actualSha, label, kind });
  };

  let hist = null;
  try { hist = readPublishHistory(paths); } catch { hist = null; }
  const itemHist = hist?.per_item?.[item];
  if (itemHist) {
    for (const orig of [...itemHist.originals].reverse()) {
      if (!orig.verified || !orig.source_abs) continue;
      pushCand(`archive:${orig.archive_id}`, orig.source_abs, orig.sha256, `已核发布原件（${orig.archive_id}，${orig.source_path}）`, 'archive_original');
    }
    if (item === 'AR-design.md') {
      for (const rst of [...itemHist.restorable_overwrites].reverse()) {
        if (!rst.before?.verified || !rst.before.abs) continue;
        pushCand(`before:${rst.archive_id}`, rst.before.abs, rst.before.sha256, `归档覆盖前原件（${rst.archive_id}，${rst.before.path}）`, 'restore_before');
      }
    }
  }
  const seenBases = new Set();
  for (const b of [...(st.story_baselines ?? []), ...(st.story?.baseline ? [st.story.baseline] : [])].reverse()) {
    if (!b?.path || seenBases.has(b.path)) continue;
    seenBases.add(b.path);
    const baseName = path.posix.basename(String(b.path).replace(/\\/g, '/'));
    const baseAbs = path.join(paths.root, ...String(b.path).split('/'));
    const mfAbs = path.join(baseAbs, 'manifest.json');
    let mf = null;
    if (fs.existsSync(mfAbs)) {
      try { mf = readJsonStrict(mfAbs, `${b.path}/manifest.json`); } catch { mf = null; }
    }
    if (!mf || mf.feature !== paths.feature) continue;
    const refs = mf.sources_baseline?.file_refs ?? {};
    if (item === 'AR-design.md') {
      const wantSha = normSha64(mf.story_sha256 ?? b.story_sha256);
      if (!wantSha) continue;
      const relRef = refs['AR/story.md'];
      const f = relRef ? path.resolve(paths.featureRoot, ...String(relRef).split('/')) : path.join(baseAbs, 'story.md');
      pushCand(`baseline:${baseName}`, f, wantSha, `已登记基线原件（${b.path}/story.md）`, 'registered_baseline');
    } else if (item === 'design-review.md') {
      // §10/§11.3：按所指历史登记清单的 projection_sha256 严格核验，撤 pushCand(..., null, ...) 免验
      const wantSha = normSha64(mf.projection_sha256);
      if (!wantSha) continue;
      const relRef = refs['blueprint/component-blueprint.review.md'];
      const f = relRef ? path.resolve(paths.featureRoot, ...String(relRef).split('/')) : path.join(baseAbs, 'blueprint-review.md');
      pushCand(`baseline:${baseName}`, f, wantSha, `已登记基线投影（${b.path}/blueprint-review.md）`, 'registered_baseline');
    }
  }
  return out;
}

/**
 * 共同底稿 B 解析（S06 §11.3）：
 * 仅当回执明确给出被评版本（wantSha / wantPath）且命中可核候选，或本轮有权人通过 decide 确认可核候选时才定为 B；
 * H 与某已实收稿逐字相同只说明未改稿，不虚构三方 B；目录、同名、L/H 或未登记副本绝不充当 B。
 */
function resolveBaseFile(paths, st, item, { wantSha = null, wantPath = null, srcNote = null, incomingPath = null, incomingSha = null, confirmedAnswer = null } = {}) {
  const rawSha = normSha64(wantSha);
  const normWant = String(wantPath || '').replace(/\\/g, '/').replace(/^\/+|\/+$/g, '');
  const normIncoming = String(incomingPath || '').replace(/\\/g, '/').replace(/^\/+|\/+$/g, '');
  const isDisallowed = rel => !rel || Object.values(PUBLISHED_LOCAL).includes(rel) || (normIncoming && rel === normIncoming) || rel.startsWith('inbox/') || rel.startsWith('.backups/local/');
  const candidates = listVerifiableBaseCandidates(paths, st, item, incomingPath);
  const sameAsPublished = Boolean(incomingSha && candidates.some(c => c.kind === 'archive_original' && c.sha256 === incomingSha));

  if (confirmedAnswer && confirmedAnswer.candidate_ref && confirmedAnswer.candidate_ref !== 'none') {
    const hit = candidates.find(c => c.ref === confirmedAnswer.candidate_ref && (!confirmedAnswer.candidate_sha256 || c.sha256 === confirmedAnswer.candidate_sha256));
    if (hit) {
      return {
        resolved: [hit.abs, hit.sha256, `本轮人答确认共同底稿（${confirmedAnswer.id} → ${hit.label}）`, hit.ref],
        candidates, sameAsPublished,
      };
    }
    return { resolved: null, candidates, sameAsPublished, driftReason: `已确认候选 ${confirmedAnswer.candidate_ref} 缺失或字节已漂移` };
  }

  if (normWant && isDisallowed(normWant)) {
    return { resolved: null, candidates, sameAsPublished };
  }
  if (rawSha || normWant) {
    for (const c of candidates) {
      if (normWant && c.path !== normWant) continue;
      if (rawSha && c.sha256 !== rawSha) continue;
      return { resolved: [c.abs, c.sha256, srcNote || `回执声明并已核验（${c.label}）`, c.ref], candidates, sameAsPublished };
    }
  }
  return { resolved: null, candidates, sameAsPublished };
}

function materializeResolvedBase(beforeDir, item, inp, resolved) {
  if (!resolved) return null;
  const [abs, sha] = resolved;
  const nameSeed = item || String(inp || 'base');
  const rel = `.base/${path.posix.basename(nameSeed, path.posix.extname(nameSeed))}-${sha.slice(0, 16)}.md`;
  const dst = path.join(beforeDir, ...rel.split('/'));
  if (!fs.existsSync(dst) || fileSha(dst) !== sha) copyFileMkdir(abs, dst);
  return rel;
}

function snapshotComparisonBases(paths, st, entries, beforeDir) {
  const out = [];
  for (const e of entries) {
    const item = String(e.system_item ?? '');
    if (!((item in PUBLISHED_LOCAL && ['fetched', 'same'].includes(e.status) && e.sha256) || e.base_sha256 || e.base_path)) continue;
    const res = resolveBaseFile(paths, st, item, {
      wantSha: e.base_sha256, wantPath: e.base_path, srcNote: e.base_source,
      incomingPath: e.path, incomingSha: e.sha256,
    });
    const hit = res.resolved;
    const rel = materializeResolvedBase(beforeDir, item, e.path, hit);
    const pubCands = res.candidates.map(({ ref, path: p, sha256, label, kind }) => ({ ref, path: p, sha256, label, kind }));
    const unchanged = !hit && res.sameAsPublished;
    out.push({
      input_path: e.path ?? null,
      system_item: e.system_item ?? null,
      batch: e.batch ?? null,
      incoming_sha256: e.sha256 ?? null,
      base_path: rel,
      base_sha256: hit ? hit[1] : null,
      ...(hit?.[3] ? { candidate_ref: hit[3] } : {}),
      status: hit ? 'resolved' : unchanged ? 'unchanged' : 'unresolved',
      candidates: pubCands,
      provenance: hit ? hit[2]
        : unchanged ? 'H 与同件已实收发布稿逐字相同（无改稿，不虚构三方底稿）'
          : pubCands.length
            ? `回执未明示被评版本，已检出 ${pubCands.length} 个可核候选，待有权人经 decide 确认唯一共同底稿 B（未证实前保留 L 与 H 原件）`
            : `未找到 ${e.base_sha256 ? `${String(e.base_sha256).slice(0, 12)}…` : item} 可证明的共同底稿 B（保留 L 与 H 原件）`,
    });
  }
  return out;
}

/** 为存在可核候选但未证实的评审件签发一个本轮同件 `update-base-*` 问题（不挤占已有有效问题）。 */
function maybeIssueBaseQuestion(paths, st, rid, rec) {
  if (st.pending_question) return st.pending_question;
  const bases = Array.isArray(rec.comparison_bases) ? rec.comparison_bases : [];
  for (const b of bases) {
    if (b.status !== 'unresolved') continue;
    const cands = Array.isArray(b.candidates) ? b.candidates : [];
    if (!cands.length) continue;
    const declined = (st.answers ?? []).some(a => (
      a.kind === 'base_confirmation'
      && a.round_id === rid
      && (a.input_path ?? null) === (b.input_path ?? null)
      && (a.incoming_sha256 ?? null) === (b.incoming_sha256 ?? null)
      && a.candidate_ref === 'none'
    ));
    if (declined) continue;
    const basis = sha256Hex(canonicalJson({
      round_id: rid,
      input_path: b.input_path ?? null,
      system_item: b.system_item ?? null,
      batch: b.batch ?? null,
      incoming_sha256: b.incoming_sha256 ?? null,
      candidates: cands.map(c => ({ ref: c.ref, path: c.path, sha256: c.sha256 })),
    }));
    const nums = [...(st.answers ?? [])].map(x => Number(/^update-base-(\d+)$/.exec(x?.id ?? '')?.[1] ?? 0));
    const qid = `update-base-${Math.max(0, ...nums) + 1}`;
    const options = [
      ...cands.map(c => ({ key: c.ref, label: `${c.label}（sha256:${c.sha256.slice(0, 16)}）` })),
      { key: 'none', label: '以上都不是本次被评底稿（保留 L 与 H 原件为未决）' },
    ];
    st.pending_question = {
      id: qid,
      stage: 'update',
      kind: 'base_confirmation',
      round_id: rid,
      input_path: b.input_path ?? null,
      system_item: b.system_item ?? null,
      batch: b.batch ?? null,
      incoming_sha256: b.incoming_sha256 ?? null,
      candidates: cands,
      basis,
      question: `本轮更新（${rid}）评审件 ${b.system_item || b.input_path}（H sha256:${String(b.incoming_sha256 ?? '').slice(0, 16)}）回执未明示被评版本，请从以下可核候选中确认共同底稿 B，或选 none 保留 L/H 原件`,
      options,
      recommended: cands[0].ref,
      created_at: nowIso(),
    };
    atomicWriteJson(paths.statePath, st);
    return st.pending_question;
  }
  return null;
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

/**
 * H3：把「本轮受影响/已失效需要重跑」的 `stale_units` 与「更新前本就未完成（closure !== closed 但无新增失效/阻塞）」的 `pre_existing_unfinished` 分开报告，
 * 避免纯改措辞或无关改动把更新前本就未收口的 CU 误报成新失效。
 */
function classifyUnitStatus(units, unitsBefore = null) {
  const beforeMap = new Map(
    (Array.isArray(unitsBefore) ? unitsBefore : [])
      .filter(u => u && u.feature_id)
      .map(u => [u.feature_id, u]),
  );
  const stale = [];
  const preExistingUnfinished = [];
  const isPhaseInvalidated = p => p.readable === false || (p.evidence !== 'fresh' && p.evidence !== 'absent') || (p.blocking?.length ?? 0) > 0;
  for (const u of units) {
    if (u.readable === false) { stale.push({ blueprint_id: u.blueprint_id, why: u.why, phases: [] }); continue; }
    const prevU = beforeMap.get(u.feature_id) ?? null;
    const prevPhases = new Map((prevU?.phases ?? []).map(p => [p.phase, p]));
    const stalePhases = [];
    const unfinishedPhases = [];
    for (const p of u.phases ?? []) {
      const prevP = prevPhases.get(p.phase) ?? null;
      if (isPhaseInvalidated(p)) {
        // 若开轮前就处于非 closed 且与本轮前完全一致（同一 evidence / closure / blocking），归入更新前本就未完成而非本轮新失效
        const samePreExistingOpen = Boolean(
          prevP
          && prevP.readable !== false
          && prevP.closure !== 'closed'
          && p.closure !== 'closed'
          && prevP.evidence === p.evidence
          && JSON.stringify(prevP.blocking ?? []) === JSON.stringify(p.blocking ?? []),
        );
        if (samePreExistingOpen) unfinishedPhases.push(p);
        else stalePhases.push(p);
      } else if (p.closure !== 'closed') {
        unfinishedPhases.push(p);
      }
    }
    const d = u.disposition ?? {}, listed = new Set((u.phases ?? []).map(p => p.phase));
    const unit = Object.fromEntries([
      ['completion_blocking', (d.completion_blocking ?? []).filter(b => !listed.has(b.phase) && !listed.has(b.owner))],
      ['release_blocking', d.release_blocking ?? []], ['disclosed', d.disclosed ?? []],
    ].filter(([, v]) => v.length));
    const unknown = d.status === 'unknown' ? (d.why || '处置读不出') : null;
    if (stalePhases.length || Object.keys(unit).length || unknown) {
      stale.push({
        change_unit_id: u.change_unit_id, feature_id: u.feature_id,
        ...(stalePhases.length ? { from: stalePhases[0].phase } : {}),
        phases: stalePhases.map(p => ({ phase: p.phase, evidence: p.evidence, closure: p.closure, blocking: p.blocking ?? [] })),
        ...(Object.keys(unit).length ? { unit } : {}), ...(unknown ? { disposition_unknown: unknown } : {}),
      });
    } else if (unfinishedPhases.length) {
      preExistingUnfinished.push({
        change_unit_id: u.change_unit_id, feature_id: u.feature_id,
        phases: unfinishedPhases.map(p => ({ phase: p.phase, evidence: p.evidence, closure: p.closure, blocking: p.blocking ?? [] })),
      });
    }
  }
  return { stale, preExistingUnfinished };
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

function importedSince(records, mat, regBase = null) {
  const closed = latestRec(records, 'closed');
  const baseSources = closed ? (closed[1]?.sources ?? []) : (regBase?.sources ?? null);
  if (!baseSources) return [];
  const prevSet = new Set(baseSources.map(s => `${s.source_id}@${s.version}`));
  const all = (mat.items ?? []).filter(i => i.kind !== 'answer').map(i => ({ source_id: i.id, version: i.version, sha256: i.source?.sha256, class: i.class, dir: i.dir }));
  return all.filter(s => !prevSet.has(`${s.source_id}@${s.version}`));
}

function refreshUnresolvedBases(paths, st, rDir, rec) {
  const bases = rec.comparison_bases ?? [];
  const answers = (st.answers ?? []).filter(a => a && typeof a === 'object' && a.kind === 'base_confirmation');
  if (!bases.length) return;
  let changed = false;
  for (const b of bases) {
    const item = String(b.system_item ?? ''), inp = String(b.input_path ?? '');
    const matching = answers.filter(a => (
      a.round_id === rec.id
      && (a.input_path ?? null) === (b.input_path ?? null)
      && (a.system_item ?? null) === (b.system_item ?? null)
      && (a.incoming_sha256 ?? null) === (b.incoming_sha256 ?? null)
    ));
    if (!matching.length) continue;
    const validHits = [];
    for (const a of matching) {
      if (a.candidate_ref === 'none') continue;
      const res = resolveBaseFile(paths, st, item, {
        incomingPath: inp, incomingSha: b.incoming_sha256, confirmedAnswer: a,
      });
      if (res.resolved) validHits.push(res.resolved);
      else if (res.driftReason && b.status === 'unresolved') {
        b.provenance = `${res.driftReason}，保留 L 与 H 原件为 unresolved`;
        changed = true;
      }
    }
    if (b.status === 'unchanged') continue;
    if (b.status === 'resolved') {
      const extra = [...new Set(validHits.filter(h => h[1] !== b.base_sha256).map(h => h[1].slice(0, 12)))].sort();
      if (extra.length) {
        b.conflict_note = `同轮另收到冲突底稿确认（${extra.join(', ')}），已保留原固定 B（${String(b.base_sha256 ?? '').slice(0, 12)}）未改写`;
        changed = true;
      }
      continue;
    }
    const uniqShas = new Set(validHits.map(h => h[1]));
    if (uniqShas.size > 1) {
      b.provenance = '同轮底稿确认指向不同候选，保留 L/H 与 unresolved';
      changed = true;
    } else if (uniqShas.size === 1) {
      const [, sha, prov, candRef] = validHits[0];
      const rel = materializeResolvedBase(path.join(rDir, 'before'), item, inp, validHits[0]);
      Object.assign(b, { base_path: rel, base_sha256: sha, candidate_ref: candRef, status: 'resolved', provenance: prov });
      changed = true;
    }
  }
  if (changed) atomicWriteJson(path.join(rDir, 'record.json'), rec);
}

function gatherFacts(paths, st, records) {
  const { seen, unreadable, mat, pending } = scanCurrentSources(paths);
  const closed = latestRec(records, 'closed');
  const regBase = closed ? null : readRegistrationBaseline(paths, st);
  const baseClosed = closed?.[1]?.files ?? regBase?.files ?? null;
  const diff = diffFiles(seen, baseClosed, unreadable);
  const reviewInputs = collectReviewInputs(paths);
  const prevRevIds = new Set((closed?.[1]?.review_inputs ?? []).map(revIdKey));
  return {
    current: seen, unreadable, diff, changed: [...diff.added, ...diff.modified, ...diff.removed],
    pending, superseded_hint: supersededHint(paths, mat, pending), imported: importedSince(records, mat, regBase),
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
  // §11.1：先记本轮 begin 并读回落盘起点，再让 inputs 与 prepare 共用同一 roundStart 核 fetchedThisRound
  const uRes = recordUsage(paths.root, 'begin', { feature: paths.feature, step: 'story update' });
  const usageErrors = uRes && !uRes.ok ? uRes.errors : null;
  const roundStart = (() => { try { return updateStart(paths.featureRoot, paths.feature); } catch { return null; } })();
  const hasFreshFetch = paths.source !== 'system' || fetchedThisRound(paths, st, records, roundStart);
  if (!hasFreshFetch) {
    const uPaths = buildUpdatePaths(paths);
    const fetchCmd = `node ${paths.extensionDir}/devops/adapters/scripts/story.js fetch ${paths.feature} <token> --project-root . --out ${uPaths.fetch_batch}`;
    return {
      ok: false,
      stage: 'fetch_required',
      needs_fetch: true,
      paths: uPaths,
      fetch_command: fetchCmd,
      ...(usageErrors ? { usage_errors: usageErrors } : {}),
      reason: '系统需求这一轮还没取上游：请先运行下方 adapter fetch 命令取最新上游到 fetch_batch，再重跑 update --action inputs（未取材前不签发输入确认，不开放 prepare）',
      action: fetchCmd,
    };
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
    ...(usageErrors ? { usage_errors: usageErrors } : {}),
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
    const baseQuestion = maybeIssueBaseQuestion(paths, st, rid, rec);
    const gap = carryUpdateStart(paths, rid, rec);
    return {
      ok: true, comparison: 'resume', update: rid, requested_result: rec.requested_result,
      notes: `${paths.featureRel}/AR/story-src/updates/${rid}/update-notes.md`,
      comparison_bases: rec.comparison_bases ?? [],
      ...(baseQuestion ? { base_question: baseQuestion } : {}),
      ...(gap ? { usage_error: gap } : {}),
    };
  }
  const existingStart = (() => { try { return updateStart(paths.featureRoot, paths.feature); } catch { return null; } })();
  if (paths.source === 'system' && !fetchedThisRound(paths, st, records, existingStart)) {
    throw new UpdateError('系统需求这一轮还没取上游：先跑 story-cli update --action inputs 取得 fetch_batch 并调用 adapter fetch，再报输入');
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
  const prevClosedId = latestRec(records, 'closed')?.[0] ?? null, baseAfter = prevClosedId ? path.join(updatesDir(paths.featureRoot), prevClosedId, 'after') : null;
  const regBase = !prevClosedId ? readRegistrationBaseline(paths, st) : null;
  let diffsWritten = 0;
  for (const k of [...facts.diff.added, ...facts.diff.modified]) {
    const rel = k.startsWith('current:') ? k.slice(8) : (k.startsWith('source:') ? null : k);
    if (!rel) continue;
    let oldF = baseAfter ? path.join(baseAfter, ...rel.split('/')) : null;
    if (!oldF && regBase) {
      const ref = regBase.file_refs?.[rel];
      oldF = ref ? path.join(paths.featureRoot, ...String(ref).split('/')) : (rel === 'AR/story.md' ? path.join(regBase.baselineAbs, 'story.md') : null);
    }
    const newF = path.join(paths.featureRoot, ...rel.split('/'));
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
  const unitsBefore = collectUnitFacts(paths);
  const rec = {
    schema: 1, feature: paths.feature, id: rid, opened_at: nowIso(), status: 'open', requested_result: result,
    inputs: { path: paths.materialsRel, sha256: fileSha(paths.materialsPath) },
    before: { path: beforeRel, sha256: sha256Hex(canonicalJson(owned)) },
    owned_before: owned, owned_after: null, files: facts.current, unreadable: facts.unreadable,
    units_before: unitsBefore,
    comparison: facts.diff, sources: (facts.pending, scanCurrentSources(paths).mat.items ?? []).filter(i => i.kind !== 'answer').map(i => ({ source_id: i.id, version: i.version, sha256: i.source?.sha256, class: i.class, dir: i.dir })),
    review_inputs: facts.review_inputs, review_new_count: facts.review_new.length,
    comparison_bases: comparisonBases,
    materials: { pending: facts.pending, imported: facts.imported },
    mirror: { path: beforeRel, files: Object.keys(owned).length, review_inputs: copiedRev.size },
  };
  atomicWriteJson(path.join(rDir, 'record.json'), rec);
  const baseQuestion = maybeIssueBaseQuestion(paths, st, rid, rec);
  const gap = carryUpdateStart(paths, rid, rec);
  const kind = (facts.changed.length || facts.imported.length || facts.review_new.length) ? 'changed'
    : (!facts.diff.complete || Object.keys(facts.unreadable).length) ? 'incomplete' : 'unchanged';
  return {
    ok: true, comparison: kind, update: rid, requested_result: result, changed: facts.changed, pending: facts.pending,
    superseded_hint: facts.superseded_hint, imported: facts.imported, review_inputs: labelReview(facts.review_inputs),
    comparison_bases: comparisonBases, unreadable: facts.unreadable, baseline: facts.diff.complete, diffs: diffsWritten, mirror: beforeRel,
    ...(baseQuestion ? { base_question: baseQuestion } : {}),
    ...(gap ? { usage_error: gap } : {}),
  };
}

export function updateStatus(projectRoot, feature) {
  const paths = resolveProjectPaths(projectRoot, feature);
  const st = ensureInitialized(paths), records = listUpdateRecords(paths.featureRoot);
  const active = latestRec(records, null, ACTIVE), closed = latestRec(records, 'closed');
  const units = collectUnitFacts(paths);
  const { stale, preExistingUnfinished } = classifyUnitStatus(units, active?.[1]?.units_before ?? null);
  const out = {
    ok: true, rounds: records.length, units, stale_units: stale,
    ...(preExistingUnfinished.length ? { pre_existing_unfinished: preExistingUnfinished } : {}),
    stage: st.update?.stage ?? null, paths: buildUpdatePaths(paths),
  };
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

/**
 * §13.2 在真实写入处登记本轮可撤件（`owned_after`）：
 * 仅对已知活动更新轮（status='open'）的可改/可重生件生效；
 * 写前字节须与该件当前可信基线（已记 `owned_after[rel]` 或开轮 `owned_before[rel]`）一致，
 * 写后重读盘上实际字节核验相符后才逐件写入 `owned_after`，绝不借投影/重编号给已被直接手改的整份 Story 签所有权。
 */
export function recordOwnedAfter(projectRoot, feature, writes = []) {
  if (!Array.isArray(writes) || !writes.length) return { recorded: [], skipped: [] };
  const paths = resolveProjectPaths(projectRoot, feature);
  let records;
  try { records = listUpdateRecords(paths.featureRoot); } catch { return { recorded: [], skipped: [] }; }
  const active = latestRec(records, 'open');
  if (!active) return { recorded: [], skipped: [] };
  const [rid, rec] = active;
  const rDir = path.join(updatesDir(paths.featureRoot), rid);
  const sets = loadContractUpdateFiles();
  const ownedBefore = rec.owned_before ?? {};
  const ownedAfter = rec.owned_after && typeof rec.owned_after === 'object' ? { ...rec.owned_after } : {};
  const recorded = [], skipped = [];
  let changed = false;

  for (const w of writes) {
    if (!w || !w.rel) continue;
    const rel = posix(String(w.rel).replace(/\\/g, '/').replace(/^\/+/, ''));
    const kind = classifyFile(rel, sets);
    if (!['editable', 'regenerate'].includes(kind)) { skipped.push({ rel, reason: `protected:${kind}` }); continue; }
    const abs = path.resolve(paths.featureRoot, ...rel.split('/'));
    if (!abs.startsWith(path.resolve(paths.featureRoot) + path.sep)) { skipped.push({ rel, reason: 'outside_feature' }); continue; }
    const beforeSha = w.beforeBytes !== undefined
      ? (w.beforeBytes === null ? null : sha256Hex(Buffer.isBuffer(w.beforeBytes) ? w.beforeBytes : Buffer.from(String(w.beforeBytes), 'utf8')))
      : (w.beforeSha ?? null);
    const expectedAfterSha = w.afterBytes !== undefined
      ? (w.afterBytes === null ? null : sha256Hex(Buffer.isBuffer(w.afterBytes) ? w.afterBytes : Buffer.from(String(w.afterBytes), 'utf8')))
      : (w.afterSha ?? null);
    const diskSha = fileSha(abs);
    if (diskSha !== expectedAfterSha) { skipped.push({ rel, reason: 'disk_after_mismatch' }); continue; }
    if (beforeSha === diskSha) { skipped.push({ rel, reason: 'unchanged' }); continue; }
    const trustedSha = (rel in ownedAfter) ? ownedAfter[rel] : (ownedBefore[rel] ?? null);
    if (beforeSha !== trustedSha) { skipped.push({ rel, reason: 'prior_unowned_edit' }); continue; }
    ownedAfter[rel] = diskSha;
    recorded.push({ rel, before_sha256: beforeSha, after_sha256: diskSha });
    changed = true;
  }

  if (changed) {
    rec.owned_after = ownedAfter;
    atomicWriteJson(path.join(rDir, 'record.json'), rec);
  }
  return { recorded, skipped };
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
  // §13.2：收口停止全树扫盘补签 owned_after，保留真实写点逐件登记的 owned_after
  const { seen, unreadable, mat } = scanCurrentSources(paths);
  const kept = keepAfterFiles(paths.featureRoot, seen, path.join(rDir, 'after'));
  const units = collectUnitFacts(paths);
  const { stale, preExistingUnfinished } = classifyUnitStatus(units, rec.units_before ?? null);
  const gap = carryUpdateStart(paths, rid, rec);
  const unresolvedBases = (rec.comparison_bases ?? [])
    .filter(b => b?.status === 'unresolved')
    .map(b => ({ input_path: b.input_path ?? null, system_item: b.system_item ?? null, provenance: b.provenance ?? null }));
  const closedAt = nowIso(), recRel = `${paths.featureRel}/AR/story-src/updates/${rid}/record.json`;
  Object.assign(rec, {
    status: 'closed', closed_at: closedAt, files: seen, unreadable,
    sources: (mat.items ?? []).filter(i => i.kind !== 'answer').map(i => ({ source_id: i.id, version: i.version, sha256: i.source?.sha256, class: i.class, dir: i.dir })),
    notes: `${paths.featureRel}/AR/story-src/updates/${rid}/update-notes.md`,
    after: { path: `${paths.featureRel}/AR/story-src/updates/${rid}/after`, files: kept, sha256: sha256Hex(canonicalJson(seen)) },
    diff: rec.comparison?.added || rec.comparison?.modified ? { path: `${paths.featureRel}/AR/story-src/updates/${rid}/diff`, sha256: sha256Hex(canonicalJson(rec.comparison)) } : null,
    units, stale_units: stale,
    ...(preExistingUnfinished.length ? { pre_existing_unfinished: preExistingUnfinished } : {}),
    review_inputs_not_carried: notCarried,
    ...(unresolvedBases.length ? { unresolved_comparison_bases: unresolvedBases } : {}),
    ...(noChangeReused ? { no_change_reused: true } : {}),
  });
  atomicWriteJson(path.join(rDir, 'record.json'), rec);
  const prevRounds = Array.isArray(st.update?.closed_rounds) ? st.update.closed_rounds.filter(x => x.id !== rid) : [];
  const nextClosed = [...prevRounds, { id: rid, record: recRel, closed_at: closedAt }];
  st.update = { open: null, closed_rounds: nextClosed, last_closed: rid };
  if (st.pending_question?.stage === 'update') delete st.pending_question;
  atomicWriteJson(paths.statePath, st);
  const uRes = recordUsage(paths.root, 'close', { feature: paths.feature });
  let nextCard = null;
  try { nextCard = driveNext(paths.root, paths.feature, { getPublishState: (p, s) => derivePublishState(p, s) }); } catch {}
  return {
    ok: true, update: rid, status: 'closed', requested_result: rec.requested_result, compared_next_time: kept,
    ...(noChangeReused ? { no_change_reused: true } : {}),
    ...(gap ? { usage_error: gap } : {}), ...(!uRes.ok ? { usage_errors: uRes.errors } : {}),
    unreadable, units, stale_units: stale,
    ...(preExistingUnfinished.length ? { pre_existing_unfinished: preExistingUnfinished } : {}),
    review_inputs_not_carried: notCarried,
    ...(unresolvedBases.length ? { unresolved_comparison_bases: unresolvedBases } : {}),
    next: nextCard?.next ?? 'status',
  };
}

function extractReferencedFigureIds(storyText) {
  const ids = new Set();
  if (!storyText) return ids;
  for (const f of formalFigures(storyText)) {
    if (f?.id) ids.add(String(f.id));
  }
  // 读图模式下 `<!-- fig:<id> ... -->` 与 `figures/<id>.svg` 引用也一并计入
  for (const m of String(storyText).matchAll(/<!--\s*fig:([A-Za-z0-9_-]+)/g)) ids.add(m[1]);
  for (const m of String(storyText).matchAll(/figures\/([A-Za-z0-9_-]+)\.(?:svg|mmd)\b/gi)) ids.add(m[1]);
  return ids;
}

function figureIdFromOwnedPath(rel) {
  const m = /^(?:AR\/story-src\/figures|AR\/figures)\/([A-Za-z0-9_-]+)\.(?:mmd|svg)$/i.exec(String(rel ?? ''));
  return m ? m[1] : null;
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

  // H2 两阶段撤回：先判定最终保留的 AR/story.md 及其引用的图 ID，再处置其余文件（绝不删/退回仍被保留正文引用的图源）
  const canRestoreRel = (rel) => {
    const was = before[rel] ?? null, nowSha = current[rel] ?? null, afterSha = after ? (after[rel] ?? null) : null;
    if (nowSha === was) return 'already_restored';
    if (after !== null && rel in after && nowSha === afterSha) {
      if (was === null) return 'remove';
      const src = path.join(bDir, ...rel.split('/'));
      if (fs.existsSync(src) && fileSha(src) === was) return 'restore';
    }
    return 'preserve';
  };

  const storyDecision = canRestoreRel('AR/story.md');
  const storyBeforeAbs = path.join(bDir, 'AR', 'story.md');
  const finalStoryText = storyDecision === 'restore'
    ? (fs.existsSync(storyBeforeAbs) ? fs.readFileSync(storyBeforeAbs, 'utf8') : '')
    : (fs.existsSync(paths.storyPath) ? fs.readFileSync(paths.storyPath, 'utf8') : '');
  const keptFigureIds = extractReferencedFigureIds(finalStoryText);
  const storyPreserved = storyDecision === 'preserve';

  const items = [], conflicts = [], restored = [], removed = [];
  for (const rel of keys) {
    if (rel === 'AR/story-src/materials.json') continue;
    const was = before[rel] ?? null, nowSha = current[rel] ?? null, afterSha = after ? (after[rel] ?? null) : null;
    const plan = rel === 'AR/story.md' ? storyDecision : canRestoreRel(rel);
    if (plan === 'already_restored') {
      items.push({ file: rel, before_sha256: was, after_sha256: afterSha, observed_sha256: nowSha, action: 'already_restored' });
      continue;
    }
    const figId = figureIdFromOwnedPath(rel);
    if (figId && keptFigureIds.has(figId)) {
      if (plan === 'remove' || (plan === 'restore' && storyPreserved)) {
        items.push({
          file: rel, before_sha256: was, after_sha256: afterSha, observed_sha256: nowSha,
          action: 'preserved_referenced',
          reason: plan === 'remove'
            ? `图源 ${figId} 仍被最终保留的 AR/story.md 引用，保图不删`
            : `图源 ${figId} 仍被冲突保留的 AR/story.md 引用，保现版不回退旧图源`,
        });
        continue;
      }
    }
    const dst = path.join(paths.featureRoot, ...rel.split('/')), src = path.join(bDir, ...rel.split('/'));
    if (plan === 'remove') {
      if (fs.existsSync(dst)) fs.unlinkSync(dst);
      removed.push(rel);
      items.push({ file: rel, before_sha256: null, after_sha256: afterSha, observed_sha256: nowSha, action: 'restored' });
      continue;
    }
    if (plan === 'restore') {
      copyFileMkdir(src, dst);
      restored.push(rel);
      items.push({ file: rel, before_sha256: was, after_sha256: afterSha, observed_sha256: nowSha, action: 'restored' });
      continue;
    }
    items.push({ file: rel, before_sha256: was, after_sha256: afterSha, observed_sha256: nowSha, action: 'preserved' });
    conflicts.push({
      file: rel,
      before: was ? `${paths.featureRel}/AR/story-src/updates/${rid}/before/${rel}` : null,
      current: nowSha ? `${snapRel}/${rel}` : null,
      in_place: nowSha ? `${paths.featureRel}/${rel}` : null,
      why: after === null || !(rel in after) ? '缺少本轮可证写入登记（owned_after 未记该件），保留开轮原貌与现稿' : '本轮可证写入之后又被直接改过（现稿与 owned_after 不符），保留开轮原貌与现稿',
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
    const prevClosed = latestRec(records, 'closed')?.[0] ?? null;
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
