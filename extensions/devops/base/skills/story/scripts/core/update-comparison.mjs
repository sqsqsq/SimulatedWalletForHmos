/**
 * 独立更新的基线比较（零写盘、零联网）。只比较留有记录的身份、版本和摘要，不从文件时间推定材料是否变过。
 */
import fs from 'node:fs';
import path from 'node:path';
import { figureAssets, figureReferences } from './figures.mjs';
import { entryKey, itemKey } from './material-inventory.mjs';
import { readVerifiedBatchReceipt } from './material-batch.mjs';
import { resolveAuthorizedPath, sha256Hex } from '../../../../hooks/shared/paths.mjs';

const STORY = 'AR/story.md';

function readJsonChecked(file) {
  if (!fs.existsSync(file)) return { ok: false, missing: true, doc: null, error: null };
  try {
    return { ok: true, missing: false, doc: JSON.parse(fs.readFileSync(file, 'utf8')), error: null };
  } catch (e) {
    return { ok: false, missing: false, doc: null, error: String(e?.message ?? e) };
  }
}

function hashOf(entry) {
  return entry?.sha256 ?? null;
}

function snapshotFile(file) {
  if (!fs.existsSync(file)) return null;
  const bytes = fs.readFileSync(file);
  return { sha256: sha256Hex(bytes) };
}

/** 本轮用的是哪些材料：来源键、版本、用途和两份摘要。选用已核实时只取选中的件，否则取台账登记的全部。 */
export function snapshotProcessedMaterials(paths) {
  const doc = readJsonChecked(paths.materialsPath).doc;
  if (!doc || typeof doc !== 'object') return null;
  const selection = doc.notes?.source_selection, usages = new Map();
  for (const s of selection?.selected_items ?? []) usages.set(entryKey(s), [...(usages.get(entryKey(s)) ?? []), s.usage ?? 'engineering']);
  const row = (id, it, sha, reading) => ({
    id, key: id.replace(/^(?:local|direct):/, ''), kind: String(it.kind ?? 'local'), class: it.class ?? null, version: it.version ?? 1,
    usage: usages.get(id)?.join('、') ?? (it.class === 'IMAGES' ? 'images_only' : 'engineering'), source_sha256: sha ?? null, reading_sha256: reading ?? null,
  });
  const items = selection?.basis
    ? [...new Map(selection.selected_items.map(s => [entryKey(s), row(entryKey(s), s, s.original_sha256, s.reading_sha256 ?? s.readable_sha256)])).values()]
    : (Array.isArray(doc.items) ? doc.items : []).filter(it => it && typeof it === 'object').map(it => row(itemKey(it), it, it.source?.sha256 ?? it.sha256, it.reading?.sha256));
  return { digest: doc.digest ?? null, items: items.sort((a, b) => a.id.localeCompare(b.id)) };
}

/** 本批系统回执：指明了就用那一份，否则取选用记录采用的那一批。 */
function resolveSystemBatchReceipt(paths, receiptPath) {
  const missing = [], wanted = receiptPath ?? readJsonChecked(paths.materialsPath).doc?.notes?.source_selection?.receipt?.project_path;
  const check = wanted ? readVerifiedBatchReceipt(paths.root, paths.materialRoot, paths.feature, wanted) : null;
  if (check && !check.ok) missing.push(`系统取材回执不可核实（${wanted}）：${check.error ?? '未知原因'}`);
  const loaded = check?.ok ? check.receipt : null;
  if (!loaded) return { systemFetch: null, missing };

  const byStatus = { fetched: [], same: [], absent: [], failed: [] }, told = new Set();
  for (const it of loaded.items ?? []) {
    byStatus[it?.status === 'same' ? 'same' : 'fetched'].push({
      name: it.origin ?? it.name ?? 'unknown', role: it.role ?? null, ticket: it.ticket ?? null,
      saved: it.original_path ?? it.saved ?? null, sha256: it.original_sha256 ?? it.sha256 ?? null, note: null,
    });
  }
  const reviews = loaded.reviews ?? [];
  for (const it of [...(loaded.absent_or_failed ?? []), ...reviews.filter(rv => ['failed', 'absent'].includes(rv?.status)), ...(loaded.missing ?? [])]) {
    const st = it?.status === 'absent' ? 'absent' : 'failed', name = it.origin ?? it.name ?? it.kind ?? 'unknown';
    if (told.has(`${st}:${name}`)) continue;
    told.add(`${st}:${name}`);
    byStatus[st].push({ name, role: it.role ?? null, ticket: it.ticket ?? null, saved: null, sha256: null, note: it.note ?? it.reason ?? null });
  }

  return {
    systemFetch: {
      receipt_path: loaded.project_path ?? loaded.path ?? null,
      fetched_at: loaded.fetched_at ?? loaded.acquired_at ?? null,
      ok: loaded.ok !== false && byStatus.failed.length === 0,
      delivery_return: loaded.delivery_return === true || reviews.some(rv => rv?.delivery_return === true),
      review_out: loaded.review_out ?? null,
      reviews: reviews.filter(rv => rv?.sha256).map(rv => ({ path: rv.path, sha256: rv.sha256, delivery_return: rv.delivery_return === true })),
      ...byStatus,
    },
    missing,
  };
}

/** 上次正式交付用过的材料：先取物化批次里的工程正文与图片，再并入成文来源。 */
function deliveredBaseline(root, delivery) {
  const external = delivery?.external_source;
  if (!external?.materialization) return null;
  const batch = readJsonChecked(path.join(root, external.materialization)).doc;
  if (!Array.isArray(batch?.items)) return null;
  const rows = new Map(), add = (name, sha) => { const clean = String(sha ?? '').replace(/^sha256:/, ''); if (/^[0-9a-f]{64}$/.test(clean)) rows.set(clean, name); };
  for (const i of batch.items) {
    add(i.origin?.name, i.origin?.sha256);
    for (const x of i.origin?.images ?? []) add(x.name ?? x.path ?? i.origin.name, x.sha256);
  }
  for (const i of batch.standalone_images ?? []) add(i.name ?? i.path, i.sha256);
  for (const p of external.publication_sources ?? []) add(p.path, p.sha256);
  return rows;
}

/**
 * 只读基线对比：现稿、引用图和材料与上次采用的版本差在哪里。`lastClosed` 是最近一次没撤回的已结案更新，
 * 没有就取 `delivery` 里原请求签收的稿与来源。`read` 限定能读哪些图，同 `figureFiles()`。`settled` 为假表示本轮材料还没定，这时只报盘点事实，不给差异。
 */
export function compareUpdateBaseline(paths, {
  lastClosed = null, delivery = null, currentRecord = null, storyText = null, inventory = null, receiptPath = null, settled = true, seen = new Set(), read = null,
} = {}) {
  const changed = [], unchanged = [], missing = [];
  const storySha = storyText === null ? null : sha256Hex(Buffer.from(storyText, 'utf8'));
  /** 按标识逐件比两份摘要表。 */
  const diff = (kind, before, after, why) => {
    for (const [k, sha] of after) {
      const was = before.get(k) ?? null;
      if (was === sha) unchanged.push({ kind, path: k, sha256: sha });
      else changed.push({ kind, path: k, reason: was ? why.changed : why.added, before_sha256: was, current_sha256: sha });
    }
    for (const [k, was] of before) if (!after.has(k)) changed.push({ kind, path: k, reason: why.gone, before_sha256: was, current_sha256: null });
  };

  let figures = [], unread = new Set();
  if (storyText !== null) {
    try {
      figures = figureAssets(paths.featureRoot, storyText, read);
      // 上次记下的件里有这次不能读的，也不当成已经移除
      if (read) unread = new Set([...figureReferences(storyText).filter(ref => !ref.optional), ...(lastClosed?.closed_figures ?? [])].map(ref => ref.path).filter(rel => read(rel) === undefined));
    } catch (e) { figures = null; missing.push(`当前正文引用图核查受阻，图没有比较：${e.message}`); }
  }
  if (unread.size) missing.push(`这些图不在本次可读范围，没有读，也没有比较：${[...unread].join('、')}`);
  const signed = !lastClosed && delivery && !delivery.publication.preview_only ? delivery.publication.document?.sha256 ?? null : null;
  const delivered = lastClosed ? null : deliveredBaseline(paths.root, delivery);
  const baseline = {
    exists: Boolean(lastClosed || signed || delivered), update_id: lastClosed?.update_id ?? null, closed_at: lastClosed?.closed_at ?? null,
    ...(!lastClosed && (signed || delivered) ? { request_file: delivery.request_file } : {}),
    story_sha256: lastClosed ? lastClosed.closed_story_sha256 ?? hashOf(lastClosed.ownedAfter?.[STORY]) ?? hashOf(lastClosed.before?.[STORY]) : signed,
  };
  if (!baseline.exists) missing.push('没有可对照的历史基线，不等于没有变化');

  for (const [rel, before] of Object.entries(currentRecord?.before ?? {})) {
    let now = null;
    try { now = snapshotFile(resolveAuthorizedPath(paths.root, [paths.featureRoot], path.join(paths.featureRoot, ...rel.split('/'))))?.sha256 ?? null; } catch { /* 按缺失列出 */ }
    if (hashOf(before) !== now) changed.push({ kind: 'in_progress_target', path: rel, reason: '开轮以后目标文件已变化', before_sha256: hashOf(before), current_sha256: now });
  }

  const ledger = readJsonChecked(paths.materialsPath), materials = ledger.ok ? snapshotProcessedMaterials(paths)?.items ?? [] : [];
  let system_fetch = null;
  if (settled) {
    if (baseline.story_sha256) {
      const one = sha => new Map(sha ? [[STORY, sha]] : []);
      diff('story', one(baseline.story_sha256), one(storySha), { changed: '正文较上次采用的版本已变化', gone: '原正文在当前工作区缺失' });
    }
    if (!figures) { /* 现在的图没核成，不把上次的都说成移除 */ } else if (Array.isArray(lastClosed?.closed_figures)) {
      const rows = list => new Map(list.filter(a => !unread.has(a.path)).map(a => [a.path, a.sha256]));
      diff('figure', rows(lastClosed.closed_figures), rows(figures), { added: '新增引用图或资源', changed: '引用图或资源内容已变化', gone: '原引用图已移除或不再引用' });
    } else if (lastClosed) missing.push(`历史更新 ${lastClosed.update_id} 没有保存当时的引用图，无法比较图`);

    if (ledger.error) missing.push(`AR/story-src/materials.json 读取失败：${ledger.error}`);
    else if (!ledger.ok) missing.push('未发现 AR/story-src/materials.json 材料台账');
    const before = lastClosed?.closed_materials?.items;
    if (before) {
      const prior = new Map(before.map(it => [it.id, it])), now = new Set(materials.map(it => it.id));
      for (const it of materials) {
        const was = prior.get(it.id), row = { kind: 'material', id: it.id, path: it.key, version: it.version, usage: it.usage };
        const reason = !was ? '上次更新以后新用的材料' : was.source_sha256 !== it.source_sha256 ? '材料原件内容已换版'
          : was.usage !== it.usage ? `材料用途由 ${was.usage} 变更为 ${it.usage}` : was.version !== it.version || was.reading_sha256 !== it.reading_sha256 ? '材料阅读稿或版本已更新' : null;
        if (reason) changed.push({ ...row, reason, before_sha256: was?.source_sha256 ?? null, current_sha256: it.source_sha256 });
        else unchanged.push({ ...row, sha256: it.source_sha256 });
      }
      for (const was of before) if (!now.has(was.id)) changed.push({ kind: 'material', id: was.id, path: was.key, reason: '上次用过的材料现在不在选用范围里', before_sha256: was.source_sha256, current_sha256: null });
    } else if (delivered) {
      const mine = new Set(materials.flatMap(it => [it.source_sha256, it.reading_sha256]));
      for (const it of materials) {
        const row = { kind: 'material', id: it.id, path: it.key, version: it.version, usage: it.usage };
        if (delivered.has(it.source_sha256) || delivered.has(it.reading_sha256)) unchanged.push({ ...row, sha256: it.source_sha256 });
        else changed.push({ ...row, reason: '上次正式交付没有用过这一版', before_sha256: null, current_sha256: it.source_sha256 });
      }
      for (const [sha, name] of delivered) if (!mine.has(sha)) changed.push({ kind: 'material', path: name, reason: '上次正式交付用过，现在的选用里没有这一版', before_sha256: sha, current_sha256: null });
    } else if (lastClosed && materials.length) missing.push(`历史更新 ${lastClosed.update_id} 没有保存当时的材料，无法判断 ${materials.length} 份材料是否变过`);

    const batch = resolveSystemBatchReceipt(paths, receiptPath);
    system_fetch = batch.systemFetch;
    missing.push(...batch.missing);
    for (const f of system_fetch?.failed ?? []) missing.push(`系统件取得失败：${f.name}（${f.note ?? '原因未知'}）`);
    const prior = new Map((before ?? []).map(m => [m.id, m.source_sha256])), listed = new Set(materials.map(m => m.id));
    for (const item of system_fetch?.fetched ?? []) {
      const key = `system:${item.role}:${item.ticket}`, back = system_fetch.delivery_return && item.role === 'AR', was = prior.get(key) ?? null;
      if (listed.has(key) && !back) continue; // 上面已按选用的材料比过
      const row = { kind: back ? 'delivery_return' : 'system_fetch', path: item.saved ?? item.name };
      if (item.sha256 && (was === item.sha256 || delivered?.has(item.sha256))) unchanged.push({ ...row, sha256: item.sha256 });
      else changed.push({ ...row, reason: back ? '系统交付回流稿' : '本轮系统最新取材件', before_sha256: was, current_sha256: item.sha256 ?? null });
    }
    for (const item of system_fetch?.same ?? []) unchanged.push({ kind: 'system_fetch', path: item.saved ?? item.name, sha256: item.sha256 ?? null });
    // 取回的评审回稿：自己交出去又原样传回的不算新意见，已在以前某轮处理过的不再当新的
    for (const rv of system_fetch?.reviews ?? []) {
      const row = { kind: rv.delivery_return ? 'delivery_return' : 'review_return', path: rv.path };
      if (rv.delivery_return || seen.has(rv.sha256)) unchanged.push({ ...row, sha256: rv.sha256 });
      else changed.push({ ...row, reason: '新取回的评审回稿', before_sha256: null, current_sha256: rv.sha256 });
    }
  }

  const items = inventory?.items ?? [], pending = items.filter(it => it.state === 'pending' && it.origin !== 'system');
  for (const p of pending) {
    changed.push({
      kind: p.origin === 'direct' ? 'pending_direct' : 'pending_inbox', path: p.path,
      reason: `${p.origin === 'direct' ? '直接放入的原稿' : '收件箱原件'}${p.previous_sha256 ? '内容已变化，待导入' : '是新件，待导入'}`,
      before_sha256: p.previous_sha256 ?? null, current_sha256: p.sha256 ?? null,
    });
  }
  for (const u of items.filter(it => it.state === 'unknown')) missing.push(`材料读不了或无法比较：${u.path}（${u.reason ?? '未知原因'}）`);
  for (const m of (inventory?.missing ?? []).filter(row => row.key)) missing.push(`${m.key}：${m.reason}`);
  for (const g of (inventory?.gaps ?? []).filter(row => row.kind !== 'unreadable')) missing.push(`材料缺口：${g.path} ${g.target ? `${g.target} ` : ''}${g.reason}`);

  return {
    settled, baseline, has_prior_closed_baseline: Boolean(lastClosed), current_story_sha256: storySha,
    current_figures: (figures ?? []).map(a => ({ id: a.id, path: a.path, sha256: a.sha256 })), materials_count: materials.length,
    system_fetch, pending_inbox: pending, changed, unchanged, missing_evidence: missing,
  };
}
