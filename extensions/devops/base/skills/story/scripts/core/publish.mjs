/**
 * S04 Story 正式登记、交付只读核验与三方归档/恢复协调器（纯 schema: 1 `state.json` + `AR/story-src/publish.json`）。
 */
import * as fs from 'node:fs';
import * as path from 'node:path';
import { atomicWriteJson, canonicalJson, resolveProjectPaths, sha256Hex } from './next-driver.mjs';
import { GateError, loadStateSafe, nowIso, posix, readJsonStrict } from './gates.mjs';
import { canonicalStoryBytes, readingWork, switchView } from './figures.mjs';
import { storyCheck } from './story-check.mjs';
import { createContext } from './next-driver.mjs';
import { checkStoryReview, computeReviewIdentity, isRegistrationCurrent, registrationSignature } from './review.mjs';
import { recordOwnedAfter, scanCurrentSources } from './update.mjs';

const ITEMS = {
  'AR-design.md': { local_path: 'AR/story.md', remote_path: 'design.md', published_rel: '.backups/published/story.md' },
  'design-review.md': { local_path: 'blueprint/component-blueprint.review.md', remote_path: 'design-review.md', published_rel: '.backups/published/design-review.md' },
};
const normSha64 = v => (/^(?:sha256:)?([0-9a-fA-F]{64})$/.exec(String(v ?? '').trim())?.[1]?.toLowerCase() ?? null);
const fileBytes = abs => (fs.existsSync(abs) && fs.statSync(abs).isFile() ? fs.readFileSync(abs) : null);
const readJsonOpt = abs => { try { return JSON.parse(fs.readFileSync(abs, 'utf-8').replace(/^\uFEFF/, '')); } catch { return null; } };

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

const S06_ARCHIVE_GUIDANCE = '按本单已获准的实际选件交付。逐件核当前原件和读回，报告已收、缺项及其影响。发生外改时仅询问该件当次覆盖。';
const S06_RESTORE_GUIDANCE = '核指定正文前像、最近实际改变正文的操作和远端现状。恢复后只签被恢复的正文，未动的附件沿各自当前回执。';

function listPublishHistoryDocs(paths) {
  const histDir = path.join(paths.srcDir, 'publish-history');
  if (!fs.existsSync(histDir)) return [];
  const docs = [];
  for (const f of fs.readdirSync(histDir).filter(x => x.endsWith('.json')).sort().reverse()) {
    const d = readJsonOpt(path.join(histDir, f));
    if (d && typeof d === 'object' && d.archive?.id) docs.push(d);
  }
  return docs;
}

function listArchiveRecords(paths, pub) {
  const out = [];
  const seen = new Set();
  if (pub?.archive?.id) {
    out.push(pub);
    seen.add(pub.archive.id);
  }
  for (const h of listPublishHistoryDocs(paths)) {
    if (!seen.has(h.archive.id)) {
      out.push(h);
      seen.add(h.archive.id);
    }
  }
  return out;
}

function nextArchiveId(paths, storySha) {
  const now = new Date();
  const ts14 = now.toISOString().replace(/[-:TZ.]/g, '').slice(0, 14);
  const ms3 = String(now.getUTCMilliseconds()).padStart(3, '0');
  const existing = [];
  const pub = readPubStrict(paths);
  if (pub?.archive?.id) existing.push(pub.archive.id);
  for (const h of listPublishHistoryDocs(paths)) existing.push(h.archive.id);
  let seq = 1;
  while (true) {
    const candidate = `pub-${ts14}-${ms3}-${String(seq).padStart(2, '0')}-${storySha.slice(0, 8)}`;
    if (!existing.some(id => id >= candidate)) return candidate;
    seq += 1;
  }
}

function readRegisteredManifestForDelivery(paths, st) {
  const baseRel = st?.story?.baseline?.path;
  if (!baseRel) throw new GateError('当前正式稿缺少登记基线引用（st.story.baseline.path）');
  const mfRel = `${baseRel}/manifest.json`;
  const mfAbs = path.join(paths.root, ...mfRel.split('/'));
  if (!fs.existsSync(mfAbs)) throw new GateError(`找不到登记基线清单 ${mfRel}：请重新执行 publish --register`);
  const mf = readJsonStrict(mfAbs, mfRel);
  if (mf?.schema !== 1 || mf.feature !== paths.feature) {
    throw new GateError(`登记基线清单 ${mfRel} 格式或单号与 ${paths.feature} 不匹配`);
  }
  if (st.story.registration_sha256 && mf.registration_sha256 !== st.story.registration_sha256) {
    throw new GateError(`登记基线清单 ${mfRel} 的登记签名与 state.json 不一致`);
  }
  if (mf.story_sha256 !== st.story.story_sha256) {
    throw new GateError(`登记基线清单 ${mfRel} 的 story_sha256 与 state.json 不一致`);
  }
  return { manifestRel: mfRel, manifest: mf };
}

function verifyRegisteredItemBytes(paths, mf, key) {
  const fileRefs = mf?.sources_baseline?.file_refs ?? {};
  const wantSourceKey = key === 'AR-design.md' ? 'AR/story.md' : 'blueprint/component-blueprint.review.md';
  const wantSha = normSha64(key === 'AR-design.md' ? mf.story_sha256 : mf.projection_sha256);
  const rel = fileRefs[wantSourceKey];
  if (!rel || typeof rel !== 'string') {
    throw new GateError(`登记基线缺少 ${key}（${wantSourceKey}）的 sources_baseline.file_refs 引用`);
  }
  if (!wantSha) throw new GateError(`登记基线缺少 ${key} 的期望 64 位 SHA-256`);
  const abs = path.join(paths.featureRoot, ...rel.split('/'));
  const buf = fileBytes(abs);
  if (!buf) throw new GateError(`登记原件缺失：${paths.featureRel}/${rel}`);
  const gotSha = sha256Hex(buf);
  if (gotSha !== wantSha) {
    throw new GateError(`登记原件 ${paths.featureRel}/${rel} 字节已被篡改或损坏（期望 ${wantSha}，实得 ${gotSha}）`);
  }
  return { localPath: posix(rel), sha256: gotSha, buf, abs };
}

export function registerStory(projectRoot, feature, { withDesignReference = false } = {}) {
  const paths = resolveProjectPaths(projectRoot, feature);
  if (!fs.existsSync(paths.storyPath)) throw new GateError(`找不到 ${paths.featureRel}/AR/story.md：无法登记`);
  return withMermaidView(paths.featureRoot, () => {
    const chk = storyCheck(createContext({ feature: paths.feature, projectRoot: paths.root }), { registration: false, numbered: true });
    if (chk.problems.length) throw new GateError(`登记阻塞：Story 检查未通过：\n- ${chk.problems.join('\n- ')}`);
    const id = computeReviewIdentity(paths.root, paths.feature);
    const rev = checkStoryReview(paths.root, paths.feature, id);
    if (!rev.deliverable) throw new GateError(`登记阻塞：独立审查或必做增强图未履行：\n- ${rev.problems.join('\n- ')}`);
    const st = loadStateSafe(paths.root, paths.feature, paths.featureRoot);
    const refProjectionChanged = Boolean(withDesignReference && st?.story?.projection_sha256 && st.story.projection_sha256 !== id.projectionSha);
    if (!refProjectionChanged && isRegistrationCurrent(paths, st, id, rev)) {
      return {
        ok: true,
        idempotent: true,
        feature: paths.feature,
        story: st.story,
        design_review: {
          revision: st.story.blueprint_revision ?? id.blueprintRev,
          projection_sha256: st.story.projection_sha256 ?? id.projectionSha,
        },
      };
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
    const manifestDoc = { schema: 1, feature: paths.feature, registration_sha256: regSha, story_sha256: id.storySha, blueprint_revision: id.blueprintRev, blueprint_sha256: id.blueprintSha, projection_sha256: id.projectionSha, materials_digest: id.materialsDigest, answers_sha256: id.answersSha, textKey: rev.textKey, figureAssets: rev.figureAssets, review: reviewSummary, sources_baseline: sourcesBaseline, registered_at: registeredAt };
    atomicWriteJson(path.join(baseAbs, 'manifest.json'), manifestDoc);
    if (st.story?.baseline?.path) {
      st.story_baselines = Array.isArray(st.story_baselines) ? st.story_baselines : [];
      if (!st.story_baselines.some(b => b.path === st.story.baseline.path)) st.story_baselines.push({ ...st.story.baseline, registered_at: st.story.registered_at });
    }
    st.story = { registration_sha256: regSha, story_sha256: id.storySha, blueprint_revision: id.blueprintRev, blueprint_sha256: id.blueprintSha, projection_sha256: id.projectionSha, materials_digest: id.materialsDigest, answers_sha256: id.answersSha, textKey: rev.textKey, figureAssets: rev.figureAssets, review: reviewSummary, baseline: { path: baseRel, story_sha256: id.storySha, registration_sha256: regSha }, registered_at: registeredAt };
    atomicWriteJson(paths.statePath, st);
    recordOwnedAfter(paths.root, paths.feature);
    return {
      ok: true,
      idempotent: false,
      feature: paths.feature,
      story: st.story,
      design_review: {
        revision: id.blueprintRev,
        projection_sha256: id.projectionSha,
      },
    };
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

function readFetched(paths) {
  if (!fs.existsSync(paths.fetchedPath)) throw new GateError(`找不到 ${paths.fetchedRel}：系统单归档或恢复前须先执行 story.js fetch`);
  const doc = readJsonStrict(paths.fetchedPath, paths.fetchedRel);
  if (!doc || typeof doc !== 'object' || Array.isArray(doc) || doc.reqNo !== paths.feature || typeof doc.delivery_requirements?.design_reference !== 'boolean') {
    throw new GateError(`${paths.fetchedRel} 格式非法、单号不匹配或缺少布尔 delivery_requirements.design_reference`);
  }
  return doc;
}

function gateConflict(paths, st, questionId, conflicts, reply, question, labels, flagKey) {
  const basis = sha256Hex(canonicalJson(conflicts.map(c => ({ name: c.name, expected_remote_sha256: c.E, local_sha256: c.L }))));
  let rep = reply;
  if (typeof rep === 'string') {
    const s = rep.trim(), abs = path.isAbsolute(s) ? s : path.resolve(paths.root, s);
    rep = fs.existsSync(abs) && fs.statSync(abs).isFile() ? readJsonStrict(abs, s) : (s.startsWith('{') ? JSON.parse(s) : null);
  }
  const okAns = Array.isArray(st.answers) && st.answers.some(a => a.id === questionId && a.basis === basis && a.choice === 'overwrite');
  const okRep = Boolean(rep && typeof rep === 'object' && ((rep.basis === basis && (rep.choice === 'overwrite' || rep.action === 'overwrite'))
    || (rep.items && conflicts.every(c => rep.items[c.name]?.action === 'overwrite' && normSha64(rep.items[c.name]?.expected_remote_sha256) === c.E && normSha64(rep.items[c.name]?.local_sha256) === c.L))));
  if (okAns || okRep) return null;
  st.pending_question = {
    id: questionId, stage: 'S5', basis, conflicts, question, recommended: 'abort', created_at: nowIso(),
    options: [{ key: 'overwrite', label: labels[0] }, { key: 'abort', label: labels[1] }],
  };
  atomicWriteJson(paths.statePath, st);
  return { ok: false, conflict: true, [flagKey]: false, basis, question: st.pending_question, conflicts };
}

function readPubStrict(paths) {
  if (!fs.existsSync(paths.publishPath)) return null;
  const doc = readJsonStrict(paths.publishPath, `${paths.featureRel}/AR/story-src/publish.json`);
  if (!doc || typeof doc !== 'object' || Array.isArray(doc) || doc.schema !== 1) throw new GateError(`${paths.featureRel}/AR/story-src/publish.json 须为 schema: 1 对象`);
  return doc;
}

function isRecordRestored(rec) {
  return Boolean(
    rec?.restore?.completed_at
    && rec.restore.archive_id === rec?.archive?.id
    && normSha64(rec.restore.items?.['AR-design.md']?.readback?.sha256),
  );
}

function baselineRemoteSha(paths, pub, key) {
  for (const rec of listArchiveRecords(paths, pub)) {
    const restored = isRecordRestored(rec);
    if (key === 'AR-design.md' && restored) return null;
    const rb = normSha64(rec?.archive?.items?.[key]?.readback?.sha256);
    if (rb) return rb;
  }
  return null;
}

export function derivePublishState(paths, st, pubOpt = null) {
  const pub = pubOpt === undefined ? null : (pubOpt ?? readPubStrict(paths));
  const records = listArchiveRecords(paths, pub);
  const currentStorySha = st?.story?.story_sha256 ?? null;
  const activeArchive = pub?.archive ?? null;
  const restored = isRecordRestored(pub);
  const matchesCurStory = Boolean(activeArchive && currentStorySha && activeArchive.registered_story_sha256 === currentStorySha);
  const latestItems = activeArchive?.items ?? {};
  const perItem = {};
  for (const k of ['AR-design.md', 'design-review.md']) {
    let cur = latestItems[k] ?? null;
    if (!cur) {
      for (const rec of records) {
        if (k === 'AR-design.md' && isRecordRestored(rec)) break;
        if (rec?.archive?.items?.[k]) {
          cur = rec.archive.items[k];
          break;
        }
      }
    }
    if (!cur) continue;
    if (k === 'AR-design.md' && restored) {
      perItem[k] = {
        status: 'restored',
        readback_sha256: normSha64(pub.restore.items['AR-design.md'].readback?.sha256),
        backup_sha256: normSha64(pub.restore.items['AR-design.md'].backup?.sha256),
        source_archive_id: pub.restore.source_archive_id ?? pub.restore.archive_id,
      };
      continue;
    }
    const rbSha = normSha64(cur.readback?.sha256);
    perItem[k] = {
      status: cur.error ? 'failed' : (rbSha && rbSha === cur.local_sha256 ? (cur.published ? 'verified' : 'readback_only') : (cur.written_at ? 'unverified_write' : 'pending')),
      local_path: cur.local_path ?? null,
      local_sha256: cur.local_sha256 ?? null,
      readback_sha256: rbSha,
      ...(cur.published ? { published: cur.published } : {}),
      ...(cur.written_at ? { written_at: cur.written_at } : {}),
      ...(cur.error ? { error: cur.error } : {}),
    };
  }
  const hasPublishedBody = Boolean(perItem['AR-design.md']?.status === 'verified' && !restored && matchesCurStory && activeArchive?.completed_at);
  const hasAnyVerified = Object.values(perItem).some(x => x.status === 'verified');
  const status = restored ? 'restored' : (hasPublishedBody ? 'submitted' : (hasAnyVerified ? 'partial' : 'not_archived'));
  const publishedShaMap = {};
  for (const [k, info] of Object.entries(perItem)) {
    if (info.status === 'verified' && info.readback_sha256) publishedShaMap[k] = info.readback_sha256;
  }
  return {
    status,
    ...(activeArchive ? { archive_id: activeArchive.id, story_sha256: activeArchive.registered_story_sha256, items: Object.keys(activeArchive.items ?? {}) } : {}),
    ...(activeArchive?.completed_at ? { completed_at: activeArchive.completed_at } : {}),
    ...(restored ? {
      restored_archive_id: pub.restore.archive_id,
      ...(pub.restore.source_archive_id ? { restored_source_archive_id: pub.restore.source_archive_id } : {}),
      restored_at: pub.restore.completed_at,
    } : {}),
    registration_matches_archive: matchesCurStory,
    ...(st?.story ? {
      design_review_revision: st.story.blueprint_revision ?? null,
      design_review_sha256: st.story.projection_sha256 ?? null,
    } : {}),
    per_item: perItem,
    published_sha256: publishedShaMap,
    receipt: `${paths.featureRel}/AR/story-src/publish.json`,
  };
}

export function prepareArchive(projectRoot, feature, { reply = null, withDesignReference = false } = {}) {
  const paths = resolveProjectPaths(projectRoot, feature);
  if (paths.source !== 'system') throw new GateError(`${paths.feature} 是本地需求：无需求系统远端，交付终点为仓内已登记的 AR/story.md`);
  const deliv = checkDeliverV1(paths.root, paths.feature);
  if (!deliv.deliverable) throw new GateError(`发布阻塞：不满足交付资格：\n- ${deliv.problems.join('\n- ')}`);

  const st = loadStateSafe(paths.root, paths.feature, paths.featureRoot), fetched = readFetched(paths);
  const { manifestRel, manifest } = readRegisteredManifestForDelivery(paths, st);
  const selected = ['AR-design.md', ...(fetched.delivery_requirements.design_reference || withDesignReference ? ['design-review.md'] : [])];
  const localMap = Object.fromEntries(selected.map((k) => {
    const verified = verifyRegisteredItemBytes(paths, manifest, k);
    return [k, { sha256: verified.sha256, localPath: verified.localPath, meta: ITEMS[k] }];
  }));
  const existingPub = readPubStrict(paths);
  const canResumeBase = Boolean(
    existingPub?.archive
    && !existingPub.archive.completed_at
    && !existingPub.restore?.completed_at
    && existingPub.archive.registered_story_sha256 === st.story.story_sha256
  );
  const conflicts = [], planned = {}, remoteItems = Array.isArray(fetched.items) ? fetched.items : [];
  let needsNewArchiveId = false;
  for (const k of selected) {
    const L = localMap[k].sha256, regLocalPath = localMap[k].localPath, meta = localMap[k].meta;
    const prev = canResumeBase ? existingPub.archive.items?.[k] : null;
    const f = remoteItems.find(x => x?.name === k);
    if (!f || f.status === 'failed') throw new GateError(`${paths.fetchedRel} 中 ${k} 的远端现状不可用（status=${f?.status ?? 'missing'}）`);
    const E = f.status === 'absent' ? null : normSha64(f.sha256);
    if (f.status !== 'absent' && !E) throw new GateError(`${paths.fetchedRel} 中 ${k} 缺少 64 位 sha256`);
    const prevVerified = Boolean(prev && prev.local_sha256 === L && normSha64(prev.readback?.sha256) === L);
    if (prevVerified) {
      const B = normSha64(prev.readback.sha256);
      if (E === L) {
        planned[k] = {
          ...prev,
          local_path: regLocalPath,
          local_sha256: L,
          remote_path: meta.remote_path,
          expected_remote_sha256: E,
          registered_manifest: manifestRel,
          mode: 'verify_readback',
        };
        continue;
      }
      if (E !== B && E !== L) conflicts.push({ name: k, E, B, L });
      needsNewArchiveId = true;
      planned[k] = {
        local_path: regLocalPath,
        local_sha256: L,
        remote_path: meta.remote_path,
        expected_remote_sha256: E,
        registered_manifest: manifestRel,
        mode: 'write',
      };
      continue;
    }
    const B = baselineRemoteSha(paths, existingPub, k);
    if (E !== null && E !== L && E !== B) conflicts.push({ name: k, E, B, L });
    planned[k] = {
      local_path: regLocalPath,
      local_sha256: L,
      remote_path: meta.remote_path,
      expected_remote_sha256: E,
      registered_manifest: manifestRel,
      mode: E === L ? 'verify_readback' : 'write',
    };
  }
  if (conflicts.length) {
    const blocked = gateConflict(
      paths,
      st,
      'archive-overwrite',
      conflicts,
      reply,
      `${S06_ARCHIVE_GUIDANCE} 需求系统远端 ${conflicts.map(c => c.name).join('、')} 与基线不同（E!=B 且 E!=L），是否按本次摘要确认覆盖？`,
      ['确认覆盖远端当前差异（绑定本次 E/L 摘要）', '暂不覆盖，保留远端现状'],
      'publishable',
    );
    if (blocked) return blocked;
  }
  const resuming = canResumeBase && !needsNewArchiveId;
  if (resuming) {
    for (const k of selected) {
      const prev = existingPub.archive.items?.[k];
      if (prev?.before && planned[k].mode === 'write' && !planned[k].before) {
        planned[k].before = prev.before;
      }
    }
  } else if (existingPub?.archive) {
    const histPath = path.join(paths.srcDir, 'publish-history', `${existingPub.archive.id}.json`);
    atomicWriteJson(histPath, existingPub);
  }
  const archiveId = resuming ? existingPub.archive.id : nextArchiveId(paths, st.story.story_sha256);
  atomicWriteJson(paths.publishPath, {
    schema: 1,
    feature: paths.feature,
    archive: {
      id: archiveId,
      registered_story_sha256: st.story.story_sha256,
      registration_sha256: st.story.registration_sha256 ?? null,
      registered_manifest: manifestRel,
      design_review_revision: manifest.blueprint_revision ?? null,
      design_review_sha256: manifest.projection_sha256 ?? null,
      prepared_at: resuming ? existingPub.archive.prepared_at : nowIso(),
      items: planned,
    },
  });
  if (st.pending_question?.id === 'archive-overwrite') { delete st.pending_question; atomicWriteJson(paths.statePath, st); }
  return {
    ok: true,
    publishable: true,
    resumed: resuming,
    archive_id: archiveId,
    selected,
    design_review_revision: manifest.blueprint_revision ?? null,
    design_review_sha256: manifest.projection_sha256 ?? null,
    registered_manifest: manifestRel,
    guidance: S06_ARCHIVE_GUIDANCE,
    publish_path: `${paths.featureRel}/AR/story-src/publish.json`,
  };
}

export function finalizeArchive(projectRoot, feature) {
  const paths = resolveProjectPaths(projectRoot, feature), pub = readPubStrict(paths);
  if (!pub?.archive?.items) throw new GateError(`找不到 ${paths.featureRel}/AR/story-src/publish.json 的 archive 记录`);
  const st = loadStateSafe(paths.root, paths.feature, paths.featureRoot);
  let regInfo = null, regErr = null;
  try { regInfo = readRegisteredManifestForDelivery(paths, st); } catch (e) { regErr = e.message; }
  const shortfalls = [], unattempted = [], verifiedFiles = {};
  let priorFailed = false;
  for (const [k, item] of Object.entries(pub.archive.items)) {
    const pubRel = ITEMS[k]?.published_rel;
    if (!pubRel) {
      shortfalls.push({ item: k, status: 'unknown_item', reason: `未知交付件键：${k}` });
      priorFailed = true;
      continue;
    }
    if (item.error) {
      shortfalls.push({ item: k, status: 'failed', reason: item.error });
      priorFailed = true;
      continue;
    }
    if (!item.readback?.sha256 && !item.written_at) {
      unattempted.push({
        item: k,
        status: 'unattempted',
        reason: priorFailed ? '前序交付件失败，本件未尝试写入或读回' : '尚无本次实际写入或读回证据',
      });
      continue;
    }
    if (normSha64(item.readback?.sha256) !== item.local_sha256) {
      shortfalls.push({ item: k, status: 'readback_mismatch', reason: `归档项 ${k} 未通过同件读回校验` });
      priorFailed = true;
      continue;
    }
    if (regErr || !regInfo) {
      shortfalls.push({ item: k, status: 'missing_registration', reason: regErr || '缺少有效登记基线' });
      priorFailed = true;
      continue;
    }
    try {
      const checked = verifyRegisteredItemBytes(paths, regInfo.manifest, k);
      if (checked.localPath !== item.local_path || checked.sha256 !== item.local_sha256) {
        throw new GateError(`交付件 ${k}（${item.local_path}）与当前登记基线原件（${checked.localPath}）不一致`);
      }
      item.published = {
        path: checked.localPath,
        sha256: checked.sha256,
        manifest: regInfo.manifestRel,
        registered_story_sha256: st.story.story_sha256,
      };
      verifiedFiles[k] = checked.abs;
      if (k === 'design-review.md') {
        copyAtomic(checked.abs, path.join(paths.featureRoot, ...pubRel.split('/')));
      }
    } catch (e) {
      shortfalls.push({ item: k, status: 'source_mismatch', reason: e.message });
      priorFailed = true;
    }
  }
  const totalCount = Object.keys(pub.archive.items).length;
  const allOk = totalCount > 0 && shortfalls.length === 0 && unattempted.length === 0;
  if (allOk) {
    if (verifiedFiles['AR-design.md']) {
      copyAtomic(verifiedFiles['AR-design.md'], path.join(paths.featureRoot, ...ITEMS['AR-design.md'].published_rel.split('/')));
    }
    pub.archive.completed_at = nowIso();
  }
  atomicWriteJson(paths.publishPath, pub);
  st.publish_state = derivePublishState(paths, st, pub);
  atomicWriteJson(paths.statePath, st);
  return {
    ok: allOk,
    partial: !allOk && Object.keys(verifiedFiles).length > 0,
    feature: paths.feature,
    archive_id: pub.archive.id,
    completed_at: pub.archive.completed_at ?? null,
    items: pub.archive.items,
    shortfalls,
    unattempted,
    publish_state: st.publish_state,
  };
}

function findLatestBodyWrite(paths, pub) {
  for (const rec of listArchiveRecords(paths, pub)) {
    const restored = isRecordRestored(rec);
    if (restored) {
      const rItem = rec.restore.items?.['AR-design.md'];
      return {
        kind: 'restore',
        archive_id: rec.archive.id,
        sha256: normSha64(rItem?.readback?.sha256 ?? rItem?.backup?.sha256),
      };
    }
    const bodyItem = rec?.archive?.items?.['AR-design.md'];
    if (bodyItem?.written_at) {
      return {
        kind: 'archive_write',
        archive_id: rec.archive.id,
        sha256: normSha64(bodyItem.readback?.sha256 ?? bodyItem.local_sha256),
      };
    }
  }
  return null;
}

export function prepareRestore(projectRoot, feature, { archiveId = null, reply = null } = {}) {
  const paths = resolveProjectPaths(projectRoot, feature);
  if (paths.source !== 'system') throw new GateError(`${paths.feature} 是本地需求：无需求系统远端，不适用恢复`);
  const st = loadStateSafe(paths.root, paths.feature, paths.featureRoot), fetched = readFetched(paths), pub = readPubStrict(paths);
  const records = listArchiveRecords(paths, pub);
  const hasBeforeWrite = a => Boolean(
    a?.items?.['AR-design.md']?.before?.path
    && a?.items?.['AR-design.md']?.before?.sha256
    && a?.items?.['AR-design.md']?.written_at,
  );
  const effectiveArchiveId = archiveId || (!pub?.restore?.completed_at ? pub?.restore?.source_archive_id : null) || null;
  let targetArchive = null;
  if (effectiveArchiveId) {
    targetArchive = records.find(r => r.archive?.id === effectiveArchiveId)?.archive ?? null;
  } else {
    targetArchive = records.find(r => hasBeforeWrite(r.archive))?.archive ?? null;
  }
  const archItem = targetArchive?.items?.['AR-design.md'];
  if (!archItem?.before?.path || !archItem.before?.sha256) throw new GateError('本次归档前需求系统上尚无 AR-design.md 原稿，无备份可供还原（不制造空备份）');
  const backupSha = normSha64(archItem.before.sha256), backupBuf = fileBytes(path.join(paths.featureRoot, ...String(archItem.before.path).split('/')));
  if (!backupBuf || sha256Hex(backupBuf) !== backupSha) throw new GateError(`恢复备份 ${archItem.before.path} 缺失或与记录 SHA 不符`);
  const f = (Array.isArray(fetched.items) ? fetched.items : []).find(x => x?.name === 'AR-design.md');
  if (!f || f.status === 'failed') throw new GateError(`${paths.fetchedRel} 缺少 AR-design.md 远端现状`);
  const latestWrite = findLatestBodyWrite(paths, pub);
  const E = f.status === 'absent' ? null : normSha64(f.sha256);
  const B = latestWrite?.sha256 ?? normSha64(archItem.readback?.sha256 ?? archItem.local_sha256);
  const L = backupSha;
  if (E !== L && E !== B) {
    const blocked = gateConflict(
      paths,
      st,
      'restore-overwrite',
      [{ name: 'AR-design.md', E, B, L }],
      reply,
      `${S06_RESTORE_GUIDANCE} 远端 AR-design.md 在最近一次正文写入后已被人改过（E!=B 且 E!=L），是否仍用原备份覆盖？`,
      ['确认用覆盖前备份还原远端（绑定本次 E/L 摘要）', '取消还原，保护远端他人修改'],
      'restorable',
    );
    if (blocked) return blocked;
  }
  const hostArchive = pub?.archive ?? targetArchive;
  const nextPub = { schema: 1, feature: paths.feature, archive: hostArchive };
  nextPub.restore = {
    archive_id: hostArchive.id,
    source_archive_id: targetArchive.id,
    latest_write_archive_id: latestWrite?.archive_id ?? targetArchive.id,
    prepared_at: nowIso(),
    items: {
      'AR-design.md': {
        backup: { path: posix(archItem.before.path), sha256: L },
        source_archive_id: targetArchive.id,
        latest_write_archive_id: latestWrite?.archive_id ?? targetArchive.id,
        expected_remote_sha256: B,
        observed_remote_sha256: E,
      },
    },
  };
  atomicWriteJson(paths.publishPath, nextPub);
  if (st.pending_question?.id === 'restore-overwrite') { delete st.pending_question; atomicWriteJson(paths.statePath, st); }
  return {
    ok: true,
    restorable: true,
    archive_id: nextPub.restore.archive_id,
    source_archive_id: targetArchive.id,
    latest_write_archive_id: latestWrite?.archive_id ?? targetArchive.id,
    expected_remote_sha256: B,
    observed_remote_sha256: E,
    backup: nextPub.restore.items['AR-design.md'].backup,
    guidance: S06_RESTORE_GUIDANCE,
    publish_path: `${paths.featureRel}/AR/story-src/publish.json`,
  };
}

export function finalizeRestore(projectRoot, feature) {
  const paths = resolveProjectPaths(projectRoot, feature), pub = readPubStrict(paths), item = pub?.restore?.items?.['AR-design.md'];
  if (!item) throw new GateError(`找不到 ${paths.featureRel}/AR/story-src/publish.json 的 restore 记录`);
  if (item.error) throw new GateError(`远端恢复未完成：${item.error}`);
  const want = normSha64(item.backup?.sha256), got = normSha64(item.readback?.sha256);
  if (!got || got !== want) throw new GateError(`远端恢复读回不一致（readback=${got ?? '缺失'}，期望备份 ${want}）`);
  pub.restore.completed_at = nowIso();
  atomicWriteJson(paths.publishPath, pub);
  const bodyPubAbs = path.join(paths.featureRoot, ...ITEMS['AR-design.md'].published_rel.split('/'));
  try { if (fs.existsSync(bodyPubAbs)) fs.unlinkSync(bodyPubAbs); } catch {}
  const st = loadStateSafe(paths.root, paths.feature, paths.featureRoot);
  st.publish_state = derivePublishState(paths, st, pub);
  atomicWriteJson(paths.statePath, st);
  return {
    ok: true,
    feature: paths.feature,
    archive_id: pub.restore.archive_id,
    source_archive_id: pub.restore.source_archive_id ?? pub.restore.archive_id,
    completed_at: pub.restore.completed_at,
    backup: item.backup,
    publish_state: st.publish_state,
  };
}
