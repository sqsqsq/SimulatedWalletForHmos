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

export function registerStory(projectRoot, feature) {
  const paths = resolveProjectPaths(projectRoot, feature);
  if (!fs.existsSync(paths.storyPath)) throw new GateError(`找不到 ${paths.featureRel}/AR/story.md：无法登记`);
  return withMermaidView(paths.featureRoot, () => {
    const chk = storyCheck(createContext({ feature: paths.feature, projectRoot: paths.root }), { registration: false, numbered: true });
    if (chk.problems.length) throw new GateError(`登记阻塞：Story 检查未通过：\n- ${chk.problems.join('\n- ')}`);
    const id = computeReviewIdentity(paths.root, paths.feature);
    const rev = checkStoryReview(paths.root, paths.feature, id);
    if (!rev.deliverable) throw new GateError(`登记阻塞：独立审查或必做增强图未履行：\n- ${rev.problems.join('\n- ')}`);
    const st = loadStateSafe(paths.root, paths.feature, paths.featureRoot);
    if (isRegistrationCurrent(paths, st, id, rev)) return { ok: true, idempotent: true, feature: paths.feature, story: st.story };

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

function baselineRemoteSha(paths, pub, st, key) {
  const cur = pub?.archive?.items?.[key];
  if (cur?.readback?.sha256 && (!pub.restore?.completed_at || key !== 'AR-design.md')) return normSha64(cur.readback.sha256);
  if (st.delivery?.target === 'submit' && st.delivery?.published_sha256?.[key]) return normSha64(st.delivery.published_sha256[key]);
  const histDir = path.join(paths.srcDir, 'publish-history');
  if (fs.existsSync(histDir)) {
    for (const f of fs.readdirSync(histDir).filter(x => x.endsWith('.json')).sort().reverse()) {
      const h = readJsonOpt(path.join(histDir, f));
      if (h?.restore?.completed_at && h.restore.archive_id === h.archive?.id && key === 'AR-design.md') continue;
      if (h?.archive?.items?.[key]?.readback?.sha256) return normSha64(h.archive.items[key].readback.sha256);
    }
  }
  return null;
}

export function prepareArchive(projectRoot, feature, { reply = null, withDesignReference = false } = {}) {
  const paths = resolveProjectPaths(projectRoot, feature);
  if (paths.source !== 'system') throw new GateError(`${paths.feature} 是本地需求：无需求系统远端，交付终点为仓内已登记的 AR/story.md`);
  const deliv = checkDeliverV1(paths.root, paths.feature);
  if (!deliv.deliverable) throw new GateError(`发布阻塞：不满足交付资格：\n- ${deliv.problems.join('\n- ')}`);

  const st = loadStateSafe(paths.root, paths.feature, paths.featureRoot), fetched = readFetched(paths);
  const selected = ['AR-design.md', ...(fetched.delivery_requirements.design_reference || withDesignReference ? ['design-review.md'] : [])];
  const localMap = withMermaidView(paths.featureRoot, () => Object.fromEntries(selected.map((k) => {
    const buf = fileBytes(path.join(paths.featureRoot, ...ITEMS[k].local_path.split('/')));
    if (!buf) throw new GateError(`缺少本地待交付原件：${paths.featureRel}/${ITEMS[k].local_path}`);
    return [k, { sha256: sha256Hex(buf), meta: ITEMS[k] }];
  })));
  const existingPub = readPubStrict(paths);
  const resuming = Boolean(existingPub?.archive && !existingPub.archive.completed_at && existingPub.archive.registered_story_sha256 === st.story.story_sha256);
  const conflicts = [], planned = {}, remoteItems = Array.isArray(fetched.items) ? fetched.items : [];
  for (const k of selected) {
    const L = localMap[k].sha256, meta = localMap[k].meta, prev = resuming ? existingPub.archive.items?.[k] : null;
    const f = remoteItems.find(x => x?.name === k);
    if (!f || f.status === 'failed') throw new GateError(`${paths.fetchedRel} 中 ${k} 的远端现状不可用（status=${f?.status ?? 'missing'}）`);
    const E = f.status === 'absent' ? null : normSha64(f.sha256);
    if (f.status !== 'absent' && !E) throw new GateError(`${paths.fetchedRel} 中 ${k} 缺少 64 位 sha256`);
    if (prev && prev.local_sha256 === L && normSha64(prev.readback?.sha256) === L) {
      const B = normSha64(prev.readback.sha256);
      if (E === L) {
        planned[k] = { ...prev, remote_path: meta.remote_path, expected_remote_sha256: E, mode: 'verify_readback' };
        continue;
      }
      if (E !== B && E !== L) conflicts.push({ name: k, E, B, L });
      planned[k] = { local_path: meta.local_path, local_sha256: L, remote_path: meta.remote_path, expected_remote_sha256: E, mode: 'write', ...(prev?.before ? { before: prev.before } : {}) };
      continue;
    }
    const B = baselineRemoteSha(paths, existingPub, st, k);
    if (E !== null && E !== L && E !== B) conflicts.push({ name: k, E, B, L });
    planned[k] = { local_path: meta.local_path, local_sha256: L, remote_path: meta.remote_path, expected_remote_sha256: E, mode: E === L ? 'verify_readback' : 'write', ...(prev?.before ? { before: prev.before } : {}) };
  }
  if (conflicts.length) {
    const blocked = gateConflict(paths, st, 'archive-overwrite', conflicts, reply, `需求系统远端 ${conflicts.map(c => c.name).join('、')} 与基线不同（E!=B 且 E!=L），是否按本次摘要确认覆盖？`, ['确认覆盖远端当前差异（绑定本次 E/L 摘要）', '暂不覆盖，保留远端现状'], 'publishable');
    if (blocked) return blocked;
  }
  if (!resuming && existingPub?.archive) {
    const histPath = path.join(paths.srcDir, 'publish-history', `${existingPub.archive.id}.json`);
    if (!fs.existsSync(histPath)) atomicWriteJson(histPath, existingPub);
  }
  const archiveId = resuming ? existingPub.archive.id : `pub-${nowIso().replace(/[-:TZ]/g, '').slice(0, 14)}-${st.story.story_sha256.slice(0, 8)}`;
  atomicWriteJson(paths.publishPath, { schema: 1, feature: paths.feature, archive: { id: archiveId, registered_story_sha256: st.story.story_sha256, prepared_at: resuming ? existingPub.archive.prepared_at : nowIso(), items: planned }, ...(resuming && existingPub?.restore ? { restore: existingPub.restore } : {}) });
  if (st.pending_question?.id === 'archive-overwrite') { delete st.pending_question; atomicWriteJson(paths.statePath, st); }
  return { ok: true, publishable: true, resumed: resuming, archive_id: archiveId, selected, publish_path: `${paths.featureRel}/AR/story-src/publish.json` };
}

export function finalizeArchive(projectRoot, feature) {
  const paths = resolveProjectPaths(projectRoot, feature), pub = readPubStrict(paths);
  if (!pub?.archive?.items) throw new GateError(`找不到 ${paths.featureRel}/AR/story-src/publish.json 的 archive 记录`);
  const publishedShaMap = withMermaidView(paths.featureRoot, () => {
    const map = {};
    for (const [k, item] of Object.entries(pub.archive.items)) {
      if (item.error) throw new GateError(`归档项 ${k} 失败：${item.error}`);
      if (normSha64(item.readback?.sha256) !== item.local_sha256) throw new GateError(`归档项 ${k} 未通过同件读回校验`);
      const srcAbs = path.join(paths.featureRoot, ...item.local_path.split('/')), curBuf = fileBytes(srcAbs);
      if (!curBuf || sha256Hex(curBuf) !== item.local_sha256) throw new GateError(`本地原件 ${item.local_path} 已于归档准备后被改动`);
      const pubRel = ITEMS[k]?.published_rel;
      if (!pubRel) throw new GateError(`未知交付件键：${k}`);
      const pubSha = copyAtomic(srcAbs, path.join(paths.featureRoot, ...pubRel.split('/')));
      copyAtomic(srcAbs, path.join(paths.featureRoot, '.backups', 'versions', pub.archive.id, path.posix.basename(pubRel)));
      item.published = { path: pubRel, sha256: pubSha };
      map[k] = pubSha;
    }
    return map;
  });
  pub.archive.completed_at = nowIso();
  atomicWriteJson(paths.publishPath, pub);
  const st = loadStateSafe(paths.root, paths.feature, paths.featureRoot);
  st.publish_state = { status: 'submitted', receipt: `${paths.featureRel}/AR/story-src/publish.json`, archive_id: pub.archive.id, story_sha256: pub.archive.registered_story_sha256, items: Object.keys(pub.archive.items), published_sha256: publishedShaMap, completed_at: pub.archive.completed_at };
  atomicWriteJson(paths.statePath, st);
  return { ok: true, feature: paths.feature, archive_id: pub.archive.id, completed_at: pub.archive.completed_at, items: pub.archive.items, publish_state: st.publish_state, delivery: st.delivery ?? null };
}

export function prepareRestore(projectRoot, feature, { archiveId = null, reply = null } = {}) {
  const paths = resolveProjectPaths(projectRoot, feature);
  if (paths.source !== 'system') throw new GateError(`${paths.feature} 是本地需求：无需求系统远端，不适用恢复`);
  const st = loadStateSafe(paths.root, paths.feature, paths.featureRoot), fetched = readFetched(paths), pub = readPubStrict(paths);
  const hasBefore = a => Boolean(a?.items?.['AR-design.md']?.before?.path && a?.items?.['AR-design.md']?.before?.sha256);
  const histArch = archiveId ? readJsonOpt(path.join(paths.srcDir, 'publish-history', `${archiveId}.json`))?.archive
    : (hasBefore(pub?.archive) ? pub.archive : (() => {
      const hd = path.join(paths.srcDir, 'publish-history');
      if (!fs.existsSync(hd)) return pub?.archive ?? null;
      for (const f of fs.readdirSync(hd).filter(x => x.endsWith('.json')).sort().reverse()) {
        const a = readJsonOpt(path.join(hd, f))?.archive; if (hasBefore(a)) return a;
      }
      return pub?.archive ?? null;
    })());
  const targetArchive = (archiveId && pub?.archive?.id === archiveId) ? pub.archive : histArch;
  const archItem = targetArchive?.items?.['AR-design.md'];
  if (!archItem?.before?.path || !archItem.before?.sha256) throw new GateError('本次归档前需求系统上尚无 AR-design.md 原稿，无备份可供还原（不制造空备份）');
  const backupSha = normSha64(archItem.before.sha256), backupBuf = fileBytes(path.join(paths.featureRoot, ...String(archItem.before.path).split('/')));
  if (!backupBuf || sha256Hex(backupBuf) !== backupSha) throw new GateError(`恢复备份 ${archItem.before.path} 缺失或与记录 SHA 不符`);
  const f = (Array.isArray(fetched.items) ? fetched.items : []).find(x => x?.name === 'AR-design.md');
  if (!f || f.status === 'failed') throw new GateError(`${paths.fetchedRel} 缺少 AR-design.md 远端现状`);
  const E = f.status === 'absent' ? null : normSha64(f.sha256), B = normSha64(archItem.readback?.sha256 ?? archItem.local_sha256), L = backupSha;
  if (E !== L && E !== B) {
    const blocked = gateConflict(paths, st, 'restore-overwrite', [{ name: 'AR-design.md', E, B, L }], reply, '远端 AR-design.md 在归档后已被人改过（E!=B 且 E!=L），是否仍用原备份覆盖？', ['确认用覆盖前备份还原远端（绑定本次 E/L 摘要）', '取消还原，保护远端他人修改'], 'restorable');
    if (blocked) return blocked;
  }
  const nextPub = { schema: 1, feature: paths.feature, archive: targetArchive };
  nextPub.restore = { archive_id: targetArchive.id, prepared_at: nowIso(), items: { 'AR-design.md': { backup: { path: posix(archItem.before.path), sha256: L }, expected_remote_sha256: B, observed_remote_sha256: E } } };
  atomicWriteJson(paths.publishPath, nextPub);
  if (st.pending_question?.id === 'restore-overwrite') { delete st.pending_question; atomicWriteJson(paths.statePath, st); }
  return { ok: true, restorable: true, archive_id: targetArchive.id, backup: nextPub.restore.items['AR-design.md'].backup, publish_path: `${paths.featureRel}/AR/story-src/publish.json` };
}

export function finalizeRestore(projectRoot, feature) {
  const paths = resolveProjectPaths(projectRoot, feature), pub = readPubStrict(paths), item = pub?.restore?.items?.['AR-design.md'];
  if (!item) throw new GateError(`找不到 ${paths.featureRel}/AR/story-src/publish.json 的 restore 记录`);
  if (item.error) throw new GateError(`远端恢复未完成：${item.error}`);
  const want = normSha64(item.backup?.sha256), got = normSha64(item.readback?.sha256);
  if (!got || got !== want) throw new GateError(`远端恢复读回不一致（readback=${got ?? '缺失'}，期望备份 ${want}）`);
  pub.restore.completed_at = nowIso();
  atomicWriteJson(paths.publishPath, pub);
  for (const rel of ['.backups/published/story.md', '.backups/published/design-review.md']) {
    const abs = path.join(paths.featureRoot, ...rel.split('/'));
    try { if (fs.existsSync(abs)) fs.unlinkSync(abs); } catch {}
  }
  const st = loadStateSafe(paths.root, paths.feature, paths.featureRoot);
  st.publish_state = { ...(st.publish_state ?? {}), status: 'restored', restored_archive_id: pub.restore.archive_id, restored_at: pub.restore.completed_at, receipt: `${paths.featureRel}/AR/story-src/publish.json` };
  atomicWriteJson(paths.statePath, st);
  return { ok: true, feature: paths.feature, archive_id: pub.restore.archive_id, completed_at: pub.restore.completed_at, backup: item.backup, publish_state: st.publish_state, delivery: st.delivery ?? null };
}
