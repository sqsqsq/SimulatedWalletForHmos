/**
 * S04/S06 Story 正式登记、交付只读核验、逐件历史回执读取、只读发布状态投影与三方归档/恢复协调器
 * （纯 schema: 1 `state.json` + `AR/story-src/publish.json` + `AR/story-src/publish-history/*.json`）。
 *
 * 依赖方向严格保持 `update → publish`，登记不调用更新模块写件记录。
 */
import * as fs from 'node:fs';
import * as path from 'node:path';
import { atomicWriteJson, canonicalJson, createContext, resolveProjectPaths, sha256Hex } from './next-driver.mjs';
import { GateError, loadStateSafe, nowIso, posix, readJsonStrict } from './gates.mjs';
import { canonicalStoryBytes, readingWork, switchView } from './figures.mjs';
import { storyCheck } from './story-check.mjs';
import { checkStoryReview, computeReviewIdentity, isRegistrationCurrent, registrationSignature } from './review.mjs';
import { scanCurrentSources } from './materials.mjs';

const ITEMS = {
  'AR-design.md': { ref_key: 'AR/story.md', remote_path: 'design.md', published_rel: '.backups/published/story.md', legacy_ver_name: 'story.md' },
  'design-review.md': { ref_key: 'blueprint/component-blueprint.review.md', remote_path: 'design-review.md', published_rel: null, legacy_ver_name: 'design-review.md' },
};
const normSha64 = v => (/^(?:sha256:)?([0-9a-fA-F]{64})$/.exec(String(v ?? '').trim())?.[1]?.toLowerCase() ?? null);
const fileBytes = abs => (fs.existsSync(abs) && fs.statSync(abs).isFile() ? fs.readFileSync(abs) : null);
const toMs = v => (typeof v === 'string' && /(?:Z|[+-]\d{2}:\d{2})$/i.test(v.trim()) ? Date.parse(v) : NaN);

function withMermaidView(featureRoot, fn) {
  const prev = readingWork(featureRoot).mode;
  if (prev !== 'mermaid') switchView(featureRoot, 'mermaid');
  try { return fn(); } finally {
    if (prev === 'reading') { try { switchView(featureRoot, 'reading'); } catch {} }
  }
}

function copyAtomic(srcAbs, dstAbs) {
  fs.mkdirSync(path.dirname(dstAbs), { recursive: true });
  const data = fs.readFileSync(srcAbs), tmp = `${dstAbs}.${process.pid}.${Date.now()}.tmp`;
  fs.writeFileSync(tmp, data);
  fs.renameSync(tmp, dstAbs);
  return sha256Hex(data);
}

const normRel = p => posix(String(p ?? '').replace(/\\/g, '/'));

function verifyLocalFile(featureRoot, relPath, wantSha = null) {
  if (!relPath) return { ok: false, rel: null, abs: null, sha: null, bytes: null };
  const rel = normRel(relPath);
  const rootAbs = path.resolve(featureRoot);
  const abs = path.resolve(rootAbs, ...rel.split('/'));
  if (!abs.startsWith(rootAbs + path.sep)) return { ok: false, rel, abs, sha: null, bytes: null, escaped: true };
  const bytes = fileBytes(abs);
  if (!bytes) return { ok: false, rel, abs, sha: null, bytes: null };
  const sha = sha256Hex(bytes);
  return { ok: !wantSha || sha === wantSha, rel, abs, sha, bytes };
}

function readRemoteSha(paths, fetched, key) {
  const f = (Array.isArray(fetched.items) ? fetched.items : []).find(x => x?.name === key);
  if (!f || f.status === 'failed') throw new GateError(`${paths.fetchedRel} 中 ${key} 的远端现状不可用（status=${f?.status ?? 'missing'}）`);
  const sha = f.status === 'absent' ? null : normSha64(f.sha256);
  if (f.status !== 'absent' && !sha) throw new GateError(`${paths.fetchedRel} 中 ${key} 缺少 64 位 sha256`);
  return sha;
}

function uniqueOpId(baseId, existing) {
  let id = baseId, idx = 2;
  while (existing.some(x => x.id === id)) { id = `${baseId}-${idx}`; idx += 1; }
  return id;
}

function writeHistoryRecord(paths, kind, opDoc) {
  if (!opDoc || typeof opDoc !== 'object') return null;
  const histDir = path.join(paths.srcDir, 'publish-history');
  fs.mkdirSync(histDir, { recursive: true });
  const seq = Number.isInteger(opDoc.seq) && opDoc.seq > 0 ? opDoc.seq : 0;
  const opId = String(opDoc.id || `${kind}-${Date.now()}`).replace(/[^A-Za-z0-9._-]/g, '_');
  const payload = { schema: 1, feature: paths.feature, kind, ...(seq ? { seq } : {}), [kind]: opDoc };
  const rawName = `${String(seq).padStart(4, '0')}-${kind}-${opId}`;
  let candidate = path.join(histDir, `${rawName}.json`), idx = 1;
  while (fs.existsSync(candidate)) {
    try { if (JSON.stringify(readJsonStrict(candidate, candidate)) === JSON.stringify(payload)) return candidate; } catch {}
    candidate = path.join(histDir, `${rawName}-${++idx}.json`);
  }
  atomicWriteJson(candidate, payload);
  return candidate;
}

function hasSystemArMaterial(paths) {
  if (!fs.existsSync(paths.materialsPath)) return false;
  try {
    const mat = readJsonStrict(paths.materialsPath, paths.materialsRel);
    return Array.isArray(mat?.items) && mat.items.some(it => it?.kind === 'system' && it?.source?.role === 'AR');
  } catch { return false; }
}

/** 读取并核验当前登记 manifest 及登记原件路径/摘要（零切换本地阅读态）。 */
function readRegistrationManifest(paths, st) {
  const baseRel = st?.story?.baseline?.path;
  if (!baseRel) throw new GateError('当前状态缺少正式登记基线路径（state.story.baseline.path），请重新执行 publish --register');
  const mfRel = posix(path.posix.join(String(baseRel).replace(/\\/g, '/'), 'manifest.json'));
  const mfAbs = path.join(paths.root, ...mfRel.split('/'));
  if (!fs.existsSync(mfAbs)) throw new GateError(`找不到当前登记清单 ${mfRel}：请重新执行 publish --register`);
  const mf = readJsonStrict(mfAbs, mfRel);
  if (!mf || typeof mf !== 'object' || mf.feature !== paths.feature) {
    throw new GateError(`${mfRel} 归属单号不匹配（期望 ${paths.feature}，实际 ${mf?.feature ?? '缺失'}）`);
  }
  if (st.story.registration_sha256 && mf.registration_sha256 !== st.story.registration_sha256) {
    throw new GateError(`${mfRel} 的 registration_sha256 与当前登记不一致`);
  }
  if (mf.story_sha256 !== st.story.story_sha256) {
    throw new GateError(`${mfRel} 的 story_sha256 与当前登记不一致`);
  }
  const refs = mf.sources_baseline?.file_refs ?? {};
  const manifestRelInFeature = posix(path.relative(paths.featureRoot, mfAbs));
  const resolveRegisteredItem = (itemKey, expectedSha) => {
    const spec = ITEMS[itemKey], relInFeature = refs[spec.ref_key] ? normRel(refs[spec.ref_key]) : null;
    if (!relInFeature) throw new GateError(`${mfRel} 的 sources_baseline.file_refs 缺少 ${spec.ref_key}`);
    const f = verifyLocalFile(paths.featureRoot, relInFeature, expectedSha);
    if (f.escaped) throw new GateError(`${mfRel} 中 ${itemKey} 原件路径越界：${relInFeature}`);
    if (!f.bytes) throw new GateError(`缺少登记原件：${paths.featureRel}/${relInFeature}`);
    if (!f.ok) throw new GateError(`登记原件 ${paths.featureRel}/${relInFeature} 字节摘要（${f.sha}）与登记清单（${expectedSha}）不符`);
    return { local_path: relInFeature, local_abs: f.abs, local_sha256: f.sha, bytes: f.bytes };
  };
  return {
    manifest: mf,
    manifest_rel: mfRel,
    manifest_in_feature: manifestRelInFeature,
    registration_sha256: mf.registration_sha256,
    story_sha256: mf.story_sha256,
    projection_sha256: mf.projection_sha256 ?? null,
    resolveItem: (itemKey) => resolveRegisteredItem(
      itemKey,
      itemKey === 'AR-design.md' ? mf.story_sha256 : (mf.projection_sha256 ?? null),
    ),
  };
}

export function registerStory(projectRoot, feature, { requireCurrentProjection = false } = {}) {
  const paths = resolveProjectPaths(projectRoot, feature);
  if (!fs.existsSync(paths.storyPath)) throw new GateError(`找不到 ${paths.featureRel}/AR/story.md：无法登记`);
  return withMermaidView(paths.featureRoot, () => {
    const chk = storyCheck(createContext({ feature: paths.feature, projectRoot: paths.root }), { registration: false, numbered: true });
    if (chk.problems.length) throw new GateError(`登记阻塞：Story 检查未通过：\n- ${chk.problems.join('\n- ')}`);
    const id = computeReviewIdentity(paths.root, paths.feature);
    const rev = checkStoryReview(paths.root, paths.feature, id);
    if (!rev.deliverable) throw new GateError(`登记阻塞：独立审查或必做增强图未履行：\n- ${rev.problems.join('\n- ')}`);
    const st = loadStateSafe(paths.root, paths.feature, paths.featureRoot);
    const projectionChanged = Boolean(requireCurrentProjection && st.story?.projection_sha256 && id.projectionSha && st.story.projection_sha256 !== id.projectionSha);
    if (!projectionChanged && isRegistrationCurrent(paths, st, id, rev)) {
      return { ok: true, idempotent: true, feature: paths.feature, story: st.story };
    }

    const registeredAt = nowIso(), regSha = registrationSignature(id, rev);
    const baseRel = `${paths.featureRel}/AR/story-src/baselines/registered-${id.storySha.slice(0, 12)}-${regSha.slice(0, 8)}`;
    const baseAbs = path.join(paths.root, ...baseRel.split('/'));
    fs.mkdirSync(baseAbs, { recursive: true });
    fs.writeFileSync(path.join(baseAbs, 'story.md'), Buffer.from(id.canonicalText, 'utf8'));
    fs.copyFileSync(paths.blueprintPath, path.join(baseAbs, 'blueprint.yaml'));
    fs.copyFileSync(paths.reviewProjectionPath, path.join(baseAbs, 'blueprint-review.md'));
    if (fs.existsSync(paths.materialsPath)) fs.copyFileSync(paths.materialsPath, path.join(baseAbs, 'materials.json'));
    const scanned = scanCurrentSources(paths);
    const baseInFeature = posix(path.relative(paths.featureRoot, baseAbs));
    const items = scanned.mat?.items ?? [];
    const fileRefs = {
      'AR/story.md': `${baseInFeature}/story.md`,
      'blueprint/component-blueprint.yaml': `${baseInFeature}/blueprint.yaml`,
      'blueprint/component-blueprint.review.md': `${baseInFeature}/blueprint-review.md`,
    };
    for (const [k, sha] of Object.entries(scanned.seen)) {
      if (k.startsWith('source:')) continue;
      const rel = k.startsWith('current:') ? k.slice(8) : k;
      if (rel === 'AR/story.md') continue;
      const matItem = items.find(i => i.reading?.path === rel);
      if (matItem && (rel.startsWith('AR/story-src/meetings/') || rel.startsWith('.backups/local/'))) {
        fileRefs[rel] = rel;
        continue;
      }
      const copyRel = matItem?.copy?.path ?? null;
      if (copyRel) {
        const copyAbs = path.join(paths.featureRoot, ...String(copyRel).split('/'));
        if (fs.existsSync(copyAbs) && sha256Hex(fs.readFileSync(copyAbs)) === sha) {
          fileRefs[rel] = copyRel;
          continue;
        }
      }
      const srcAbs = path.join(paths.featureRoot, ...rel.split('/'));
      if (fs.existsSync(srcAbs) && fs.statSync(srcAbs).isFile()) {
        const dstRel = `${baseInFeature}/sources/${rel}`;
        const dstAbs = path.join(paths.featureRoot, ...dstRel.split('/'));
        fs.mkdirSync(path.dirname(dstAbs), { recursive: true });
        fs.copyFileSync(srcAbs, dstAbs);
        fileRefs[rel] = dstRel;
      }
    }
    const sourcesBaseline = {
      schema: 1,
      recorded_at: registeredAt,
      files: scanned.seen,
      unreadable: scanned.unreadable,
      sources: items.filter(i => i.kind !== 'answer').map(i => ({
        source_id: i.id,
        version: i.version,
        sha256: i.source?.sha256 ?? null,
        class: i.class ?? null,
        dir: i.dir ?? null,
        ...(i.reading?.path ? { reading_path: i.reading.path } : {}),
      })),
      file_refs: fileRefs,
    };
    const reviewSummary = {
      status: rev.status,
      ...(rev.story_review?.report ? { report: rev.story_review.report, report_sha256: rev.story_review.report_sha256 } : {}),
      textKey: rev.textKey,
      blueprint_sha256: rev.effective_blueprint_sha256,
      blueprint_reused: Boolean(rev.blueprint_reused),
      enhancement_fulfilled: rev.enhancement_fulfilled,
      enhance_figures: rev.enhance_figures,
      visual_verification: rev.visual_verification,
    };
    const manifestDoc = {
      schema: 1, feature: paths.feature, registration_sha256: regSha, story_sha256: id.storySha,
      blueprint_revision: id.blueprintRev, blueprint_sha256: id.blueprintSha, projection_sha256: id.projectionSha,
      materials_digest: id.materialsDigest, answers_sha256: id.answersSha, textKey: rev.textKey,
      figureAssets: rev.figureAssets, review: reviewSummary, sources_baseline: sourcesBaseline, registered_at: registeredAt,
    };
    atomicWriteJson(path.join(baseAbs, 'manifest.json'), manifestDoc);
    if (st.story?.baseline?.path) {
      st.story_baselines = Array.isArray(st.story_baselines) ? st.story_baselines : [];
      if (!st.story_baselines.some(b => b.path === st.story.baseline.path)) {
        st.story_baselines.push({ ...st.story.baseline, registered_at: st.story.registered_at });
      }
    }
    st.story = {
      registration_sha256: regSha, story_sha256: id.storySha, blueprint_revision: id.blueprintRev,
      blueprint_sha256: id.blueprintSha, projection_sha256: id.projectionSha, materials_digest: id.materialsDigest,
      answers_sha256: id.answersSha, textKey: rev.textKey, figureAssets: rev.figureAssets, review: reviewSummary,
      baseline: { path: baseRel, story_sha256: id.storySha, registration_sha256: regSha }, registered_at: registeredAt,
    };
    atomicWriteJson(paths.statePath, st);
    return { ok: true, idempotent: false, feature: paths.feature, story: st.story };
  });
}

export function checkDeliverV1(projectRoot, feature) {
  const paths = resolveProjectPaths(projectRoot, feature), problems = [];
  let st = null, reviewStatus = null, registrationCurrent = false;
  try { st = loadStateSafe(paths.root, paths.feature, paths.featureRoot); } catch (e) { problems.push(e.message); }
  const can = fs.existsSync(paths.storyPath) ? canonicalStoryBytes(paths.featureRoot) : null;
  if (!can) problems.push(`找不到 ${paths.featureRel}/AR/story.md`);
  else if (can.problems?.length) problems.push(...can.problems);
  else {
    try { problems.push(...storyCheck(createContext({ feature: paths.feature, projectRoot: paths.root }), { registration: true, numbered: true }).problems); } catch (e) { problems.push(e.message); }
    try {
      const id = computeReviewIdentity(paths.root, paths.feature);
      const rev = checkStoryReview(paths.root, paths.feature, id);
      reviewStatus = rev.status;
      if (!rev.deliverable) problems.push(...rev.problems);
      if (!st?.story?.registered_at || !st?.story?.story_sha256) problems.push('尚未完成正式登记（请运行 story-cli publish --register）');
      else {
        registrationCurrent = isRegistrationCurrent(paths, st, id, rev);
        if (!registrationCurrent) problems.push('当前正式稿、蓝图、图资产或审查身份与最近一次正式登记不一致，请重审后重新运行 publish --register');
      }
    } catch (e) { problems.push(e.message); }
  }
  return { ok: true, feature: paths.feature, deliverable: problems.length === 0 && registrationCurrent, registration_current: registrationCurrent, ...(reviewStatus ? { review_status: reviewStatus } : {}), problems };
}

function readFetched(paths, { optional = false } = {}) {
  if (!fs.existsSync(paths.fetchedPath)) {
    if (optional) return null;
    throw new GateError(`找不到 ${paths.fetchedRel}：系统单归档或恢复前须先执行 story.js fetch`);
  }
  const doc = readJsonStrict(paths.fetchedPath, paths.fetchedRel);
  if (!doc || typeof doc !== 'object' || Array.isArray(doc) || doc.reqNo !== paths.feature || typeof doc.delivery_requirements?.design_reference !== 'boolean') {
    if (optional) return null;
    throw new GateError(`${paths.fetchedRel} 格式非法、单号不匹配或缺少布尔 delivery_requirements.design_reference`);
  }
  return doc;
}

function readPubStrict(paths) {
  if (!fs.existsSync(paths.publishPath)) return null;
  const doc = readJsonStrict(paths.publishPath, `${paths.featureRel}/AR/story-src/publish.json`);
  if (!doc || typeof doc !== 'object' || Array.isArray(doc) || doc.schema !== 1) {
    throw new GateError(`${paths.featureRel}/AR/story-src/publish.json 须为 schema: 1 对象`);
  }
  return doc;
}

function verifyOriginalForArchiveItem(paths, archive, key, item) {
  const wantSha = normSha64(item?.readback?.sha256);
  if (!wantSha) return { verified: false, source_path: null, sha256: null, missing_reason: '无有效 readback 摘要' };
  const candidates = [];
  if (archive?.registration_manifest) {
    try {
      const mfF = verifyLocalFile(paths.featureRoot, archive.registration_manifest);
      if (mfF.bytes) {
        const refRel = readJsonStrict(mfF.abs, archive.registration_manifest)?.sources_baseline?.file_refs?.[ITEMS[key]?.ref_key];
        if (refRel) candidates.push(normRel(refRel));
      }
    } catch {}
  }
  if (item?.local_path) candidates.push(normRel(item.local_path));
  if (item?.published?.path) candidates.push(normRel(item.published.path));
  if (archive?.id && ITEMS[key]?.legacy_ver_name) candidates.push(`.backups/versions/${archive.id}/${ITEMS[key].legacy_ver_name}`);
  for (const rel of new Set(candidates.filter(Boolean))) {
    const f = verifyLocalFile(paths.featureRoot, rel, wantSha);
    if (f.ok) return { verified: true, source_path: rel, source_abs: f.abs, sha256: wantSha, missing_reason: null };
  }
  return { verified: false, source_path: candidates[0] ?? null, sha256: wantSha, missing_reason: '登记原件或历史版本文件缺失或字节与 readback 不符' };
}

/** 统一逐件发布与恢复历史只读读取（G2）：单操作建档、单调 seq 排序，不以时间戳作操作身份。 */
export function readPublishHistory(paths) {
  const curPub = readPubStrict(paths);
  if (curPub?.feature && curPub.feature !== paths.feature) {
    throw new GateError(`${paths.featureRel}/AR/story-src/publish.json 单号不匹配（期望 ${paths.feature}，实际 ${curPub.feature}）`);
  }
  const rawRecords = [];
  const histDir = path.join(paths.srcDir, 'publish-history');
  if (fs.existsSync(histDir)) {
    for (const f of fs.readdirSync(histDir).filter(x => x.endsWith('.json')).sort()) {
      const rel = `${paths.featureRel}/AR/story-src/publish-history/${f}`;
      const h = readJsonStrict(path.join(histDir, f), rel);
      if (!h || typeof h !== 'object' || Array.isArray(h) || h.schema !== 1) throw new GateError(`${rel} 须为 schema: 1 对象`);
      if (!h.feature || h.feature === paths.feature) rawRecords.push({ source: 'history', file: rel, doc: h });
    }
  }
  if (curPub) rawRecords.push({ source: 'current', file: `${paths.featureRel}/AR/story-src/publish.json`, doc: curPub });

  let maxSeq = 0, orderCounter = 0;
  const archiveById = new Map(), restoreById = new Map();
  const upsert = (map, id, op, docSeq, r) => {
    const seq = Number.isInteger(op.seq) ? op.seq : (Number.isInteger(docSeq) ? docSeq : null);
    if (seq !== null && seq > maxSeq) maxSeq = seq;
    const prev = map.get(id), order = ++orderCounter;
    if (!prev || r.source === 'current' || (seq !== null && (prev._seq === null || seq >= prev._seq))) map.set(id, { ...op, _seq: seq, _order: order });
  };
  for (const r of rawRecords) {
    if (Number.isInteger(r.doc.seq) && r.doc.seq > maxSeq) maxSeq = r.doc.seq;
    if (r.doc.archive?.id) upsert(archiveById, String(r.doc.archive.id), r.doc.archive, r.doc.seq, r);
    if (r.doc.restore?.archive_id && r.doc.restore?.prepared_at) {
      const rst = r.doc.restore;
      const rid = rst.id ? String(rst.id) : `legacy:${rst.archive_id}|${rst.source_archive_id ?? rst.archive_id}|${rst.prepared_at}|${r.file}`;
      upsert(restoreById, rid, rst, r.doc.seq, r);
    }
  }

  const compareOp = (a, b) => {
    const aHas = Number.isInteger(a._seq), bHas = Number.isInteger(b._seq);
    if (aHas && bHas && a._seq !== b._seq) return a._seq - b._seq;
    if (aHas !== bHas) return aHas ? 1 : -1;
    const aMs = toMs(a.prepared_at), bMs = toMs(b.prepared_at);
    return (!Number.isNaN(aMs) && !Number.isNaN(bMs) && aMs !== bMs) ? aMs - bMs : a._order - b._order;
  };
  const archives = [...archiveById.values()].sort(compareOp);
  const restores = [...restoreById.values()].sort(compareOp);
  const perItem = {};

  for (const key of Object.keys(ITEMS)) {
    const events = [], originals = [], restorableOverwrites = [], unconfirmedWrites = [];
    for (const arch of archives) {
      const it = arch.items?.[key];
      if (!it) continue;
      const readbackSha = normSha64(it.readback?.sha256), localSha = normSha64(it.local_sha256), beforeSha = normSha64(it.before?.sha256);
      if (readbackSha) {
        const rec = {
          kind: 'archive', archive_id: arch.id, registration_manifest: arch.registration_manifest ?? null,
          registration_sha256: arch.registration_sha256 ?? null, registered_story_sha256: arch.registered_story_sha256 ?? null,
          sha256: readbackSha, local_sha256: localSha, written_at: it.written_at ?? null, readback_at: it.readback?.at ?? null,
          completed_at: arch.completed_at ?? null, prepared_at: arch.prepared_at ?? null, _seq: arch._seq, _order: arch._order,
          ...verifyOriginalForArchiveItem(paths, arch, key, it),
        };
        originals.push(rec);
        events.push({ type: 'readback', ...rec });
      } else if (it.written_at) {
        events.push({ type: 'unverified_write', kind: 'archive', archive_id: arch.id, post_sha256: localSha, written_at: it.written_at, prepared_at: arch.prepared_at ?? null, error: it.error ?? null, _seq: arch._seq, _order: arch._order });
      } else if (it.before?.path && beforeSha) {
        unconfirmedWrites.push({ archive_id: arch.id, prepared_at: arch.prepared_at ?? null, before: it.before, error: it.error ?? null });
      }
      if (key === 'AR-design.md' && it.written_at && it.before?.path && beforeSha) {
        const bf = verifyLocalFile(paths.featureRoot, it.before.path, beforeSha);
        restorableOverwrites.push({
          archive_id: arch.id, archive: arch, written_at: it.written_at, prepared_at: arch.prepared_at ?? null,
          before: { path: bf.rel, sha256: beforeSha, verified: bf.ok, abs: bf.ok ? bf.abs : null },
          post_sha256: readbackSha ?? localSha, _seq: arch._seq, _order: arch._order,
        });
      }
    }
    if (key === 'AR-design.md') {
      for (const rst of restores) {
        const it = rst.items?.['AR-design.md'];
        if (!it) continue;
        const readbackSha = normSha64(it.readback?.sha256);
        const rstMeta = { kind: 'restore', restore_id: rst.id ?? null, archive_id: rst.archive_id, source_archive_id: rst.source_archive_id ?? rst.archive_id, prepared_at: rst.prepared_at ?? null, _seq: rst._seq, _order: rst._order };
        if (readbackSha) {
          const bf = verifyLocalFile(paths.featureRoot, it.backup?.path, readbackSha);
          events.push({ type: 'readback', ...rstMeta, sha256: readbackSha, backup: it.backup, source_path: bf.ok ? bf.rel : null, source_abs: bf.ok ? bf.abs : null, verified: bf.ok, written_at: it.written_at ?? null, readback_at: it.readback?.at ?? null, completed_at: rst.completed_at ?? null });
        } else if (it.written_at) {
          events.push({ type: 'unverified_write', ...rstMeta, post_sha256: normSha64(it.backup?.sha256), written_at: it.written_at, error: it.error ?? null });
        }
      }
    }
    events.sort(compareOp);
    restorableOverwrites.sort(compareOp);
    const latestEvent = events.at(-1) ?? null;
    perItem[key] = {
      originals, events,
      latest_readback: events.filter(e => e.type === 'readback').at(-1) ?? null,
      unverified_write: latestEvent?.type === 'unverified_write' ? latestEvent : null,
      latest_mutation: events.filter(e => Boolean(e.written_at)).at(-1) ?? null,
      restorable_overwrites: restorableOverwrites,
      unconfirmed_writes: unconfirmedWrites,
    };
  }
  return { current: curPub, next_seq: maxSeq + 1, archives, restores, per_item: perItem };
}

/** 只读推导当前发布状态（S06 §10.6）：不写 `state.json`。 */
export function derivePublishState(projectRootOrPaths, featureOrSt = null) {
  const paths = typeof projectRootOrPaths === 'string' ? resolveProjectPaths(projectRootOrPaths, featureOrSt) : projectRootOrPaths;
  if (paths.source !== 'system') return null;
  let st = typeof projectRootOrPaths === 'string' ? null : featureOrSt;
  if (!st) try { st = loadStateSafe(paths.root, paths.feature, paths.featureRoot); } catch { st = null; }
  let hist;
  try { hist = readPublishHistory(paths); } catch { return null; }
  if (!hist.current && !hist.archives.length && !hist.restores.length) return null;

  const needRef = Boolean(readFetched(paths, { optional: true })?.delivery_requirements?.design_reference);
  const regStorySha = st?.story?.story_sha256 ?? null, regProjSha = st?.story?.projection_sha256 ?? null;
  const body = hist.per_item['AR-design.md'], ref = hist.per_item['design-review.md'];
  const itemsState = {}, missingItems = [];
  const evalItem = (k, rec, unv, wantSha, required) => {
    const qualified = Boolean(wantSha && rec?.kind === 'archive' && rec.sha256 === wantSha && rec.verified === true && !unv);
    if (rec || unv) {
      itemsState[k] = {
        ...(rec ? { last_verified_kind: rec.kind, archive_id: rec.archive_id, readback_sha256: rec.sha256, readback_at: rec.readback_at, source_path: rec.source_path ?? null, original_verified: Boolean(rec.verified), ...(rec.missing_reason ? { missing_reason: rec.missing_reason } : {}), matches_current_registration: qualified } : {}),
        ...(unv ? { unverified_write: { archive_id: unv.archive_id, written_at: unv.written_at, post_sha256: unv.post_sha256, error: unv.error ?? null } } : {}),
      };
    }
    if (required && !qualified) missingItems.push(k);
    return qualified;
  };
  const bodyOk = evalItem('AR-design.md', body.latest_readback, body.unverified_write, regStorySha, true);
  const refOk = evalItem('design-review.md', ref.latest_readback, ref.unverified_write, regProjSha, needRef);
  const curArch = hist.current?.archive ?? null;
  const curArchDone = Boolean(curArch?.completed_at && regStorySha && curArch.registered_story_sha256 === regStorySha && !(hist.current?.restore?.completed_at && hist.current.restore.archive_id === curArch.id));
  const bodyLatest = body.latest_readback, refLatest = ref.latest_readback;
  const status = (bodyLatest?.kind === 'restore' && !body.unverified_write) ? 'restored'
    : (bodyOk && (!needRef || refOk) && curArchDone) ? 'submitted'
      : (bodyLatest?.kind === 'archive' || refLatest?.kind === 'archive' || body.unverified_write || ref.unverified_write) ? 'partial'
        : 'unsubmitted';

  return {
    status, receipt: `${paths.featureRel}/AR/story-src/publish.json`,
    archive_id: (status === 'restored' ? bodyLatest?.archive_id : curArch?.id) ?? bodyLatest?.archive_id ?? null,
    ...(status === 'restored' ? { restored_archive_id: bodyLatest?.archive_id ?? null, source_archive_id: bodyLatest?.source_archive_id ?? bodyLatest?.archive_id ?? null, restored_at: bodyLatest?.completed_at ?? bodyLatest?.readback_at ?? null } : {}),
    ...(regStorySha ? { story_sha256: regStorySha, registered_story_sha256: regStorySha } : {}),
    items: Object.keys(itemsState), per_item: itemsState, missing_items: missingItems,
    ...(curArch?.completed_at && status === 'submitted' ? { completed_at: curArch.completed_at } : {}),
    last_verified_at: [bodyLatest?.readback_at, refLatest?.readback_at, curArch?.completed_at].filter(Boolean).sort().at(-1) ?? null,
    observation_basis: 'last_verified_local_receipt',
  };
}

function gateConflict(paths, st, questionId, conflicts, question, labels, flagKey, extraMeta = {}) {
  const basis = sha256Hex(canonicalJson({
    feature: paths.feature, action: extraMeta.action ?? questionId,
    ...(extraMeta.registration_sha256 ? { registration_sha256: extraMeta.registration_sha256 } : {}),
    ...(extraMeta.source_archive_id ? { source_archive_id: extraMeta.source_archive_id } : {}),
    ...(extraMeta.selected ? { selected: extraMeta.selected } : {}),
    items: conflicts.map(c => ({ name: c.name, expected_remote_sha256: c.E, baseline_sha256: c.B ?? null, prior_written_at: c.prior_written_at ?? null, local_sha256: c.L })),
  }));
  if (Array.isArray(st.answers) && st.answers.some(a => a.id === questionId && a.basis === basis && a.choice === 'overwrite')) return null;
  const existing = st.pending_question;
  if (existing && (existing.id !== questionId || existing.basis !== basis)) {
    return { ok: false, conflict: true, pending_other_question: true, [flagKey]: false, basis: existing.basis, question: existing, conflicts, reason: `当前已有未答问题 ${existing.id}（stage=${existing.stage ?? '?'}），请先通过 story-cli decide 处置该问题，再重入本次动作` };
  }
  st.pending_question = {
    id: questionId, stage: 'S5', basis, conflicts, question, recommended: 'abort', created_at: nowIso(), ...extraMeta,
    options: [{ key: 'overwrite', label: labels[0] }, { key: 'abort', label: labels[1] }],
  };
  atomicWriteJson(paths.statePath, st);
  return { ok: false, conflict: true, [flagKey]: false, basis, question: st.pending_question, conflicts };
}

export function prepareArchive(projectRoot, feature, { withDesignReference = false } = {}) {
  const paths = resolveProjectPaths(projectRoot, feature);
  if (paths.source !== 'system') throw new GateError(`${paths.feature} 是本地需求：无需求系统远端，交付终点为仓内已登记的 AR/story.md`);
  const deliv = checkDeliverV1(paths.root, paths.feature);
  if (!deliv.deliverable) throw new GateError(`发布阻塞：不满足交付资格：\n- ${deliv.problems.join('\n- ')}`);

  let st = loadStateSafe(paths.root, paths.feature, paths.featureRoot);
  const fetched = readFetched(paths);
  const selected = ['AR-design.md', ...(fetched.delivery_requirements.design_reference || withDesignReference ? ['design-review.md'] : [])];
  if (selected.includes('design-review.md') && fs.existsSync(paths.reviewProjectionPath)
    && st.story?.projection_sha256 && sha256Hex(fs.readFileSync(paths.reviewProjectionPath)) !== st.story.projection_sha256) {
    registerStory(paths.root, paths.feature, { requireCurrentProjection: true });
    st = loadStateSafe(paths.root, paths.feature, paths.featureRoot);
  }

  const reg = readRegistrationManifest(paths, st);
  const localMap = Object.fromEntries(selected.map(k => [k, { ...reg.resolveItem(k), meta: ITEMS[k] }]));
  const remoteByKey = Object.fromEntries(selected.map(k => [k, readRemoteSha(paths, fetched, k)]));
  const hist = readPublishHistory(paths), existingPub = hist.current, prevArch = existingPub?.archive ?? null;
  const prevKeys = prevArch?.items ? Object.keys(prevArch.items) : [];
  const sameReg = Boolean(
    prevArch && !prevArch.completed_at && prevArch.registered_story_sha256 === reg.story_sha256
    && (!prevArch.registration_manifest || prevArch.registration_manifest === reg.manifest_in_feature)
    && prevKeys.length === selected.length && selected.every(k => prevArch.items[k]?.local_sha256 === localMap[k].local_sha256),
  );
  const hasRestoreOnPrev = Boolean(prevArch && hist.restores.some(r => r.archive_id === prevArch.id && (r.completed_at || r.items?.['AR-design.md']?.written_at)));
  const resuming = Boolean(sameReg && !hasRestoreOnPrev && !selected.some(k => prevArch.items[k]?.written_at && remoteByKey[k] !== localMap[k].local_sha256));

  const conflicts = [], planned = {};
  for (const k of selected) {
    const { local_path, local_sha256: L, meta } = localMap[k], E = remoteByKey[k];
    const prev = resuming ? prevArch.items[k] : null, itemHist = hist.per_item[k];
    const B = itemHist.latest_readback?.sha256 ?? null, unvPost = itemHist.unverified_write?.post_sha256 ?? null;
    if (E === L) {
      planned[k] = { local_path, local_sha256: L, remote_path: meta.remote_path, expected_remote_sha256: E, mode: 'verify_readback', ...(prev?.written_at && prev?.before ? { before: prev.before } : {}), ...(prev?.written_at ? { written_at: prev.written_at } : {}) };
      continue;
    }
    const priorRemoteSha = unvPost ?? B ?? normSha64(itemHist.unconfirmed_writes.at(-1)?.before?.sha256) ?? normSha64(prev?.before?.sha256) ?? null;
    const hasPriorRemote = Boolean(priorRemoteSha || itemHist.latest_mutation || itemHist.events.length || (k === 'AR-design.md' && hasSystemArMaterial(paths)));
    const matchesKnown = unvPost ? (E === unvPost) : (E === null ? !hasPriorRemote : E === B);
    if (!matchesKnown) {
      conflicts.push({ name: k, E, B: priorRemoteSha, L, prior_written_at: itemHist.latest_mutation?.written_at ?? null, ...(E === null ? { external_deletion: true } : {}) });
    }
    planned[k] = { local_path, local_sha256: L, remote_path: meta.remote_path, expected_remote_sha256: E, mode: 'write', ...(prev?.before?.sha256 && normSha64(prev.before.sha256) === E ? { before: prev.before } : {}) };
  }

  if (conflicts.length) {
    const hasDel = conflicts.some(c => c.external_deletion);
    const blocked = gateConflict(
      paths, st, 'archive-overwrite', conflicts,
      hasDel ? `需求系统远端 ${conflicts.map(c => c.name).join('、')} 先前存在但当前已被外部删除或与基线不同（E!=B 且 E!=L），是否按本次摘要确认重建/覆盖？`
        : `需求系统远端 ${conflicts.map(c => c.name).join('、')} 与基线不同（E!=B 且 E!=L），是否按本次摘要确认覆盖？`,
      [hasDel ? '确认重建/覆盖远端当前状态（绑定本次 E/L 摘要）' : '确认覆盖远端当前差异（绑定本次 E/L 摘要）', '暂不覆盖，保留远端现状'],
      'publishable', { action: 'archive', registration_sha256: reg.registration_sha256, registration_manifest: reg.manifest_in_feature, selected, with_design_reference: Boolean(withDesignReference) },
    );
    if (blocked) return blocked;
  }

  if (!resuming && existingPub?.archive) writeHistoryRecord(paths, 'archive', existingPub.archive);
  const stamp = nowIso().replace(/[-:TZ]/g, '').slice(0, 14);
  const archiveId = resuming ? prevArch.id : uniqueOpId(`pub-${stamp}-${reg.story_sha256.slice(0, 8)}`, hist.archives);
  const preparedAt = resuming ? prevArch.prepared_at : nowIso();
  const nextArchive = {
    id: archiveId, seq: resuming && Number.isInteger(prevArch.seq) ? prevArch.seq : hist.next_seq,
    registration_sha256: reg.registration_sha256, registration_manifest: reg.manifest_in_feature, registered_story_sha256: reg.story_sha256,
    prepared_at: preparedAt, items: planned,
  };
  atomicWriteJson(paths.publishPath, { schema: 1, feature: paths.feature, archive: nextArchive, ...(resuming && existingPub?.restore ? { restore: existingPub.restore } : {}) });
  if (st.pending_question?.id === 'archive-overwrite') { delete st.pending_question; atomicWriteJson(paths.statePath, st); }
  return {
    ok: true, publishable: true, resumed: resuming, archive_id: archiveId, prepared_at: preparedAt,
    registration_sha256: reg.registration_sha256, registration_manifest: reg.manifest_in_feature, selected,
    items: Object.fromEntries(selected.map(k => [k, { local_path: planned[k].local_path, local_sha256: planned[k].local_sha256, expected_remote_sha256: planned[k].expected_remote_sha256, mode: planned[k].mode }])),
    publish_path: `${paths.featureRel}/AR/story-src/publish.json`,
  };
}

export function finalizeArchive(projectRoot, feature, { prepared = null } = {}) {
  const paths = resolveProjectPaths(projectRoot, feature), pub = readPubStrict(paths);
  if (!pub?.archive?.items) throw new GateError(`找不到 ${paths.featureRel}/AR/story-src/publish.json 的 archive 记录`);
  const arch = pub.archive;
  if (prepared) {
    if (prepared.archive_id && arch.id !== prepared.archive_id) throw new GateError(`收尾拒签：publish.json archive.id（${arch.id}）与本次准备（${prepared.archive_id}）不一致`);
    if (prepared.registration_manifest && arch.registration_manifest !== prepared.registration_manifest) throw new GateError('收尾拒签：publish.json registration_manifest 已变动');
    const wantKeys = Object.keys(prepared.items ?? {});
    if (wantKeys.length && (wantKeys.length !== Object.keys(arch.items).length || wantKeys.some(k => !arch.items[k]))) throw new GateError('收尾拒签：publish.json 选件集合与本次准备不一致');
    for (const [k, exp] of Object.entries(prepared.items ?? {})) {
      const got = arch.items[k];
      if (!got || got.local_path !== exp.local_path || got.local_sha256 !== exp.local_sha256) throw new GateError(`收尾拒签：交付项 ${k} 的路径或摘要与本次准备不一致`);
    }
  }
  const verifiedItems = {}, missingItems = [], itemErrors = {};
  for (const [k, item] of Object.entries(arch.items)) {
    const f = verifyLocalFile(paths.featureRoot, item.local_path, item.local_sha256);
    if (!f.ok) { itemErrors[k] = `登记原件 ${item.local_path} 缺失或已于归档准备后被改动`; missingItems.push(k); continue; }
    if (item.error) { itemErrors[k] = item.error; missingItems.push(k); continue; }
    if (normSha64(item.readback?.sha256) !== item.local_sha256) { itemErrors[k] = '未通过同件读回校验（readback 缺失或摘要不符）'; missingItems.push(k); continue; }
    verifiedItems[k] = { local_path: item.local_path, local_sha256: item.local_sha256, readback_sha256: normSha64(item.readback.sha256), readback_at: item.readback.at ?? null, written_at: item.written_at ?? null };
  }
  const allVerified = missingItems.length === 0 && Object.keys(verifiedItems).length > 0;
  if (allVerified) {
    const bodyPath = arch.items['AR-design.md']?.local_path;
    if (bodyPath) copyAtomic(path.resolve(paths.featureRoot, ...String(bodyPath).split('/')), path.join(paths.featureRoot, '.backups', 'published', 'story.md'));
    arch.completed_at = nowIso();
    atomicWriteJson(paths.publishPath, pub);
  }
  const pubState = derivePublishState(paths, loadStateSafe(paths.root, paths.feature, paths.featureRoot));
  return {
    ok: allVerified, feature: paths.feature, archive_id: arch.id, registration_manifest: arch.registration_manifest ?? null,
    ...(allVerified ? { completed_at: arch.completed_at } : {}), items: arch.items, verified_items: verifiedItems,
    missing_items: missingItems, ...(Object.keys(itemErrors).length ? { errors: itemErrors } : {}), publish_state: pubState,
  };
}

export function prepareRestore(projectRoot, feature, { archiveId = null } = {}) {
  const paths = resolveProjectPaths(projectRoot, feature);
  if (paths.source !== 'system') throw new GateError(`${paths.feature} 是本地需求：无需求系统远端，不适用恢复`);
  const st = loadStateSafe(paths.root, paths.feature, paths.featureRoot), fetched = readFetched(paths);
  const hist = readPublishHistory(paths), bodyHist = hist.per_item['AR-design.md'];
  const targetEntry = archiveId ? (bodyHist.restorable_overwrites.find(r => r.archive_id === archiveId) ?? null) : (bodyHist.restorable_overwrites.at(-1) ?? null);
  if (!targetEntry) {
    const unconf = archiveId ? bodyHist.unconfirmed_writes.find(u => u.archive_id === archiveId) : bodyHist.unconfirmed_writes.at(-1);
    if (unconf) throw new GateError(`归档 ${unconf.archive_id} 仅留有覆盖前备份 ${unconf.before.path} 但无 written_at（写入未确认），请先核实远端现状`);
    if (archiveId && !hist.archives.some(a => a.id === archiveId)) throw new GateError(`找不到归档记录 ${archiveId}，无法定位恢复前像`);
    throw new GateError(archiveId ? `归档 ${archiveId} 未实际覆盖远端 AR-design.md 或无覆盖前备份（不制造空备份）` : '本次归档前需求系统上尚无 AR-design.md 原稿或无已确认的覆盖写入，无备份可供还原（不制造空备份）');
  }
  if (!targetEntry.before.verified) throw new GateError(`恢复备份 ${targetEntry.before.path} 缺失或与记录 SHA（${targetEntry.before.sha256}）不符`);

  const E = readRemoteSha(paths, fetched, 'AR-design.md'), L = targetEntry.before.sha256;
  const B = bodyHist.latest_mutation?.post_sha256 ?? bodyHist.latest_mutation?.sha256 ?? targetEntry.post_sha256;
  if (E !== L && E !== B) {
    const blocked = gateConflict(
      paths, st, 'restore-overwrite', [{ name: 'AR-design.md', E, B, L, prior_written_at: bodyHist.latest_mutation?.written_at ?? null }],
      '远端 AR-design.md 在最近已知写入后已被外部改写（E!=B 且 E!=L），是否仍用所选覆盖前备份覆盖？',
      ['确认用覆盖前备份还原远端（绑定本次目标与 E/L 摘要）', '取消还原，保护远端他人修改'],
      'restorable', { action: 'restore', source_archive_id: targetEntry.archive_id, explicit_archive_id: archiveId || null },
    );
    if (blocked) return blocked;
  }

  const existingPub = hist.current, curArchive = existingPub?.archive ?? targetEntry.archive;
  const prevRestore = existingPub?.restore ?? null, prevItem = prevRestore?.items?.['AR-design.md'] ?? null;
  const resuming = Boolean(
    prevRestore && !prevRestore.completed_at && (prevRestore.source_archive_id ?? prevRestore.archive_id) === targetEntry.archive_id
    && normSha64(prevItem?.backup?.sha256) === L && prevItem?.written_at && E === L,
  );
  if (prevRestore && !resuming) writeHistoryRecord(paths, 'restore', prevRestore);

  const preparedAt = resuming ? prevRestore.prepared_at : nowIso();
  const restoreSeq = resuming && Number.isInteger(prevRestore.seq) ? prevRestore.seq : hist.next_seq;
  const restoreId = resuming && prevRestore.id ? prevRestore.id : uniqueOpId(`rst-${preparedAt.replace(/[-:TZ]/g, '').slice(0, 14)}-${String(restoreSeq).padStart(4, '0')}`, hist.restores);
  const nextRestore = {
    id: restoreId, seq: restoreSeq, archive_id: curArchive.id, source_archive_id: targetEntry.archive_id, prepared_at: preparedAt,
    items: { 'AR-design.md': { backup: { path: targetEntry.before.path, sha256: L }, expected_remote_sha256: B, observed_remote_sha256: E, ...(resuming ? { written_at: prevItem.written_at } : {}) } },
  };
  atomicWriteJson(paths.publishPath, { schema: 1, feature: paths.feature, archive: curArchive, restore: nextRestore });
  if (st.pending_question?.id === 'restore-overwrite') { delete st.pending_question; atomicWriteJson(paths.statePath, st); }
  return {
    ok: true, restorable: true, resumed: resuming, restore_id: restoreId, archive_id: curArchive.id, source_archive_id: targetEntry.archive_id,
    prepared_at: preparedAt, backup: nextRestore.items['AR-design.md'].backup, observed_remote_sha256: E, expected_remote_sha256: B,
    publish_path: `${paths.featureRel}/AR/story-src/publish.json`,
  };
}

export function finalizeRestore(projectRoot, feature, { prepared = null } = {}) {
  const paths = resolveProjectPaths(projectRoot, feature), pub = readPubStrict(paths);
  const rst = pub?.restore, item = rst?.items?.['AR-design.md'];
  if (!rst || !item) throw new GateError(`找不到 ${paths.featureRel}/AR/story-src/publish.json 的 restore 记录`);
  if (prepared) {
    const checks = [
      [prepared.restore_id && rst.id && rst.id !== prepared.restore_id, `restore_id（${rst.id}）与本次准备（${prepared.restore_id}）不一致`],
      [prepared.archive_id && rst.archive_id !== prepared.archive_id, `archive_id（${rst.archive_id}）与本次准备（${prepared.archive_id}）不一致`],
      [prepared.source_archive_id && (rst.source_archive_id ?? rst.archive_id) !== prepared.source_archive_id, 'source_archive_id 与本次准备不一致'],
      [prepared.prepared_at && rst.prepared_at !== prepared.prepared_at, 'prepared_at 与本次准备不一致'],
      [prepared.backup?.path && normRel(item.backup?.path) !== normRel(prepared.backup.path), `备份路径（${item.backup?.path ?? '缺失'}）与本次准备（${prepared.backup?.path}）不一致`],
      [prepared.backup?.sha256 && normSha64(item.backup?.sha256) !== normSha64(prepared.backup.sha256), '备份摘要与本次准备不一致'],
      ['observed_remote_sha256' in prepared && (item.observed_remote_sha256 === null ? null : normSha64(item.observed_remote_sha256)) !== (prepared.observed_remote_sha256 === null ? null : normSha64(prepared.observed_remote_sha256)), '观测远端摘要 observed_remote_sha256 与本次准备不一致'],
    ];
    const bad = checks.find(([cond]) => cond);
    if (bad) throw new GateError(`恢复收尾拒签：${bad[1]}`);
  }
  const want = normSha64(item.backup?.sha256), got = normSha64(item.readback?.sha256);
  const bf = verifyLocalFile(paths.featureRoot, item.backup?.path, want);
  const error = item.error ? `远端恢复未完成：${item.error}`
    : !want || !bf.ok ? `恢复备份 ${item.backup?.path ?? '缺失'} 缺失或摘要与记录不符`
      : (!got || got !== want) ? `远端恢复读回不一致（readback=${got ?? '缺失'}，期望备份 ${want}）` : null;
  if (!error) {
    rst.completed_at = nowIso();
    atomicWriteJson(paths.publishPath, pub);
    const storyPub = path.join(paths.featureRoot, '.backups', 'published', 'story.md');
    try { if (fs.existsSync(storyPub)) fs.unlinkSync(storyPub); } catch {}
  }
  return {
    ok: !error, feature: paths.feature, ...(rst.id ? { restore_id: rst.id } : {}),
    archive_id: rst.archive_id, source_archive_id: rst.source_archive_id ?? rst.archive_id,
    ...(error ? { error } : { completed_at: rst.completed_at }), backup: item.backup,
    publish_state: derivePublishState(paths, loadStateSafe(paths.root, paths.feature, paths.featureRoot)),
  };
}
