/**
 * 独立更新基线只读比较器（零写盘、零联网）。
 * 按已保存的上一有效关闭记录快照（正文、最终引用图、已处理材料身份/版本/摘要）与已核系统批次回执比较，
 * 不依赖文件时间戳或写前图集推定。
 */
import fs from 'node:fs';
import path from 'node:path';
import { figureAssets } from './figures.mjs';
import { describeEdition } from './story-doc.mjs';
import { findMatchingBatchReceipts, readVerifiedBatchReceipt } from './material-batch.mjs';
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

/**
 * 从当前 materials.json 生成轻量的已处理材料快照（不复制目录，只保留来源键、版本、类别/用途与原件/阅读稿摘要）。
 */
export function snapshotProcessedMaterials(paths) {
  const matRead = readJsonChecked(paths.materialsPath);
  if (!matRead.ok || !matRead.doc || typeof matRead.doc !== 'object') return null;
  const items = Array.isArray(matRead.doc.items) ? matRead.doc.items : [];
  const selMap = new Map();
  for (const s of matRead.doc.notes?.source_selection?.selected_items ?? []) {
    if (s?.id) selMap.set(s.id, s.usage ?? 'engineering');
    if (s?.path) selMap.set(`path:${s.path}`, s.usage ?? 'engineering');
  }
  return {
    digest: matRead.doc.digest ?? null,
    items: items
      .filter(it => it && typeof it === 'object')
      .map(it => {
        const key = it.source?.inbox_path ?? it.source?.path ?? it.id;
        const usage = selMap.get(it.id)
          ?? (it.source?.inbox_path ? selMap.get(`path:${it.source.inbox_path}`) : null)
          ?? (it.class === 'IMAGES' ? 'images_only' : 'engineering');
        return {
          id: String(it.id ?? key),
          key: String(key ?? ''),
          kind: String(it.kind ?? 'local'),
          class: it.class ?? null,
          version: Number(it.version ?? 1),
          usage,
          source_sha256: it.source?.sha256 ?? it.sha256 ?? null,
          reading_sha256: it.reading?.sha256 ?? null,
        };
      })
      .sort((a, b) => a.id.localeCompare(b.id)),
  };
}

function resolveSystemBatchReceipt(paths, { receiptPath = null, sessionRef = null } = {}) {
  const missing = [];
  let loaded = null;
  if (receiptPath) {
    const check = readVerifiedBatchReceipt(paths.root, paths.featureRoot, paths.feature, receiptPath, { expectedSessionRef: sessionRef || null });
    if (!check.ok) {
      missing.push(`指定系统取材回执不可核实（${receiptPath}）：${check.error ?? '未知原因'}`);
      return { systemFetch: null, missing };
    }
    loaded = check.receipt;
  } else if (sessionRef) {
    const found = findMatchingBatchReceipts(paths.root, paths.featureRoot, paths.feature, sessionRef);
    if (found.invalid?.length) {
      missing.push(`当前会话存在不可核实的系统取材回执：${found.invalid.map(i => `${i.path}（${i.reason}）`).join('；')}`);
    }
    if (found.matches.length > 1) {
      missing.push(`当前会话存在多份系统取材回执（${found.matches.map(m => m.project_path ?? m.path).join('、')}），请显式传 --receipt 指定`);
      return { systemFetch: null, missing };
    }
    if (found.matches.length === 1) {
      loaded = found.matches[0];
    }
  }
  if (!loaded) return { systemFetch: null, missing };

  const byStatus = { fetched: [], same: [], absent: [], failed: [] };
  const seenFailedOrAbsent = new Set();
  for (const it of loaded.items ?? []) {
    const st = it?.status === 'same' ? 'same' : 'fetched';
    byStatus[st].push({
      name: it.origin ?? it.name ?? 'unknown',
      role: it.role ?? null,
      ticket: it.ticket ?? null,
      saved: it.original_path ?? it.saved ?? null,
      sha256: it.original_sha256 ?? it.sha256 ?? null,
      note: null,
    });
  }
  for (const it of loaded.absent_or_failed ?? []) {
    const st = it?.status === 'absent' ? 'absent' : 'failed';
    const name = it.origin ?? it.name ?? 'unknown';
    seenFailedOrAbsent.add(`${st}:${name}`);
    byStatus[st].push({
      name,
      role: it.role ?? null,
      ticket: it.ticket ?? null,
      saved: null,
      sha256: null,
      note: it.note ?? it.reason ?? null,
    });
  }
  let hasReviewDeliveryReturn = false;
  for (const rv of loaded.reviews ?? []) {
    if (rv?.delivery_return === true) hasReviewDeliveryReturn = true;
    if (rv?.status === 'failed' || rv?.status === 'absent') {
      const name = rv.origin ?? rv.name ?? 'unknown';
      const key = `${rv.status}:${name}`;
      if (!seenFailedOrAbsent.has(key)) {
        seenFailedOrAbsent.add(key);
        byStatus[rv.status].push({
          name,
          role: rv.role ?? null,
          ticket: rv.ticket ?? null,
          saved: null,
          sha256: null,
          note: rv.note ?? rv.reason ?? null,
        });
      }
    }
  }
  for (const m of loaded.missing ?? []) {
    const st = m?.status === 'absent' ? 'absent' : 'failed';
    const name = m.name ?? m.kind ?? 'unknown';
    if (seenFailedOrAbsent.has(`${st}:${name}`)) continue;
    seenFailedOrAbsent.add(`${st}:${name}`);
    byStatus[st].push({
      name,
      role: m.role ?? null,
      ticket: m.ticket ?? null,
      saved: null,
      sha256: null,
      note: m.reason ?? null,
    });
  }

  return {
    systemFetch: {
      receipt_path: loaded.project_path ?? loaded.path ?? null,
      session_ref: loaded.session_ref ?? null,
      fetched_at: loaded.fetched_at ?? loaded.acquired_at ?? null,
      ok: loaded.ok !== false && byStatus.failed.length === 0,
      delivery_return: loaded.delivery_return === true || hasReviewDeliveryReturn,
      review_out: loaded.review_out ?? null,
      ...byStatus,
    },
    missing,
  };
}

/**
 * 基于正文、引用图与正式依据身份计算统一版次摘要（委托 describeEdition）。
 * 无受管请求/材料清单的独立本地稿回退确定性非空 `{ local_story_only: true }`。
 */
export function buildStoryEdition({ storyBytes, figureAssets: assets = [], basisIdentity = null } = {}) {
  if (!storyBytes?.length) return null;
  const basis = (basisIdentity && typeof basisIdentity === 'object' && Object.keys(basisIdentity).length)
    ? basisIdentity
    : { local_story_only: true };
  try {
    const ed = describeEdition({ storyBytes, figureAssets: assets, basisIdentity: basis });
    return {
      edition_id: ed.edition_id,
      story_sha256: ed.story_sha256,
      figures_digest: ed.figures_digest,
      basis_digest: ed.basis_digest,
    };
  } catch {
    return null;
  }
}

/**
 * 只读基线对比：严格按上一有效未撤回关闭记录（正文、最终引用图、已处理材料快照与版次摘要）与已核系统回执对比。
 */
export function compareUpdateBaseline(paths, {
  lastClosedRecord = null,
  currentRecord = null,
  storyExists = false,
  storyText = '',
  inventory = null,
  receiptPath = null,
  sessionRef = null,
  basisIdentity = null,
} = {}) {
  const changed = [];
  const unchanged = [];
  const missingEvidence = [];
  const storyBytes = storyExists ? Buffer.from(storyText, 'utf8') : null;
  const currentStorySha = storyBytes ? sha256Hex(storyBytes) : null;

  let currentAssets = [];
  let figuresReadable = true;
  if (storyExists) {
    try { currentAssets = figureAssets(paths.featureRoot, storyText); }
    catch (e) { figuresReadable = false; missingEvidence.push(`当前正文引用图核查受阻：${e.message}`); }
  }

  // 1) 正文与最终引用图基线比较（优先使用关闭时保存的 closed_story_sha256 与 closed_figures）
  let baselineInfo = { exists: false, update_id: null, closed_at: null, story_sha256: null, edition_id: null };
  if (lastClosedRecord) {
    const baseStorySha = lastClosedRecord.closed_story_sha256
      ?? lastClosedRecord.preservedExternal?.[STORY]?.observed_sha256
      ?? hashOf(lastClosedRecord.ownedAfter?.[STORY])
      ?? hashOf(lastClosedRecord.before?.[STORY])
      ?? null;
    baselineInfo = {
      exists: true,
      update_id: lastClosedRecord.update_id ?? null,
      closed_at: lastClosedRecord.closed_at ?? null,
      story_sha256: baseStorySha,
      edition_id: lastClosedRecord.closed_edition?.edition_id ?? null,
    };
    if (storyExists && baseStorySha) {
      if (currentStorySha === baseStorySha) unchanged.push({ kind: 'story', path: STORY, sha256: currentStorySha });
      else changed.push({ kind: 'story', path: STORY, reason: '正文较上次已关闭更新已变化', before_sha256: baseStorySha, current_sha256: currentStorySha });
    } else if (!storyExists && baseStorySha) {
      changed.push({ kind: 'story', path: STORY, reason: '原正文在当前工作区缺失', before_sha256: baseStorySha, current_sha256: null });
    }

    const closedStoryEqBefore = Boolean(baseStorySha && hashOf(lastClosedRecord.before?.[STORY]) === baseStorySha);
    const noAssetOwnedAfter = !Object.keys(lastClosedRecord.ownedAfter ?? {}).some(k => k !== STORY);
    if (Array.isArray(lastClosedRecord.closed_figures)) {
      const baseMap = new Map(lastClosedRecord.closed_figures.filter(a => a?.path).map(a => [a.path, a.sha256]));
      const curMap = new Map(currentAssets.map(a => [a.path, a.sha256]));
      for (const [p, curSha] of curMap) {
        const prevSha = baseMap.get(p);
        if (!prevSha) changed.push({ kind: 'figure', path: p, reason: '新增引用图或资源', before_sha256: null, current_sha256: curSha });
        else if (prevSha !== curSha) changed.push({ kind: 'figure', path: p, reason: '引用图或资源内容已变化', before_sha256: prevSha, current_sha256: curSha });
        else unchanged.push({ kind: 'figure', path: p, sha256: curSha });
      }
      for (const [p, prevSha] of baseMap) {
        if (!curMap.has(p)) changed.push({ kind: 'figure', path: p, reason: '原引用图已移除或不再引用', before_sha256: prevSha, current_sha256: null });
      }
    } else if (Array.isArray(lastClosedRecord.originalAssets) && closedStoryEqBefore && noAssetOwnedAfter) {
      // 未保存 closed_figures 且可证明关闭正文相对写前未变、无相关资产写后变更的历史记录：仅用可证明的 originalAssets
      const baseMap = new Map(lastClosedRecord.originalAssets.filter(a => a?.path).map(a => [a.path, a.sha256]));
      const curMap = new Map(currentAssets.map(a => [a.path, a.sha256]));
      for (const [p, curSha] of curMap) {
        const prevSha = baseMap.get(p);
        if (!prevSha) changed.push({ kind: 'figure', path: p, reason: '新增引用图或资源', before_sha256: null, current_sha256: curSha });
        else if (prevSha !== curSha) changed.push({ kind: 'figure', path: p, reason: '引用图或资源内容已变化', before_sha256: prevSha, current_sha256: curSha });
        else unchanged.push({ kind: 'figure', path: p, sha256: curSha });
      }
      for (const [p, prevSha] of baseMap) {
        if (!curMap.has(p)) changed.push({ kind: 'figure', path: p, reason: '原引用图已移除或不再引用', before_sha256: prevSha, current_sha256: null });
      }
    } else {
      missingEvidence.push(`历史更新 ${lastClosedRecord.update_id} 缺少关闭时最终引用图快照（closed_figures），未从当前现场倒填图基线`);
    }
  } else {
    missingEvidence.push('无历史已关闭更新基线（不得将缺基线或首次盘点误判为未变）');
  }

  // 2) 在途目标冻结前后变化
  if (currentRecord?.before) {
    for (const [rel, beforeEntry] of Object.entries(currentRecord.before)) {
      let curSha = null;
      try {
        const abs = resolveAuthorizedPath(paths.root, [paths.featureRoot], path.join(paths.featureRoot, ...rel.split('/')));
        curSha = snapshotFile(abs)?.sha256 ?? null;
      } catch { curSha = null; }
      const bSha = hashOf(beforeEntry);
      if (bSha !== curSha) {
        changed.push({ kind: 'in_progress_target', path: rel, reason: '本轮冻结后目标文件已变化', before_sha256: bSha, current_sha256: curSha });
      }
    }
  }

  // 3) 已处理材料对比（严格按来源键、版本、用途与原件摘要，绝不按 imported_at / updated_at 时间戳猜新旧）
  const materialsRead = readJsonChecked(paths.materialsPath);
  const currentMaterials = materialsRead.ok ? snapshotProcessedMaterials(paths) : null;
  const materialsItems = currentMaterials?.items ?? [];
  if (materialsRead.error) {
    missingEvidence.push(`AR/story-src/materials.json 读取失败：${materialsRead.error}`);
  } else if (!materialsRead.ok) {
    missingEvidence.push('未发现 AR/story-src/materials.json 材料台账');
  } else if (lastClosedRecord) {
    const prevMat = lastClosedRecord.closed_materials;
    if (prevMat && Array.isArray(prevMat.items)) {
      const prevMap = new Map(prevMat.items.map(it => [it.id, it]));
      const curMap = new Map(materialsItems.map(it => [it.id, it]));
      for (const [id, cur] of curMap) {
        const prev = prevMap.get(id);
        if (!prev) {
          changed.push({
            kind: 'material',
            id,
            path: cur.key,
            version: cur.version,
            usage: cur.usage,
            reason: '上次更新关闭后新导入的材料',
            before_sha256: null,
            current_sha256: cur.source_sha256,
          });
        } else if (prev.source_sha256 !== cur.source_sha256 || prev.version !== cur.version || prev.usage !== cur.usage || prev.reading_sha256 !== cur.reading_sha256) {
          changed.push({
            kind: 'material',
            id,
            path: cur.key,
            version: cur.version,
            usage: cur.usage,
            reason: prev.source_sha256 !== cur.source_sha256
              ? '材料原件内容已换版'
              : (prev.usage !== cur.usage ? `材料用途由 ${prev.usage} 变更为 ${cur.usage}` : '材料阅读稿或版本已更新'),
            before_sha256: prev.source_sha256,
            current_sha256: cur.source_sha256,
          });
        } else {
          unchanged.push({ kind: 'material', id, path: cur.key, version: cur.version, sha256: cur.source_sha256 });
        }
      }
      for (const [id, prev] of prevMap) {
        if (!curMap.has(id)) {
          changed.push({
            kind: 'material',
            id,
            path: prev.key,
            reason: '上次已处理材料不再位于当前材料台账',
            before_sha256: prev.source_sha256,
            current_sha256: null,
          });
        }
      }
    } else if (materialsItems.length > 0) {
      missingEvidence.push(`历史更新 ${lastClosedRecord.update_id} 缺少关闭时材料快照（closed_materials），无法按时间推定 ${materialsItems.length} 份已处理材料是否未变`);
    }
  }

  // 4) 本轮已核系统取材回执对比（来自真实 init/acquire 产生的 .batch-receipt.json）
  const { systemFetch, missing: receiptMissing } = resolveSystemBatchReceipt(paths, { receiptPath, sessionRef });
  missingEvidence.push(...receiptMissing);
  if (systemFetch) {
    for (const f of systemFetch.failed) {
      missingEvidence.push(`系统件取得失败：${f.name}（${f.note ?? '原因未知'}）`);
    }
    const prevSysByKey = new Map();
    for (const pm of lastClosedRecord?.closed_materials?.items ?? []) {
      if (pm.kind === 'system' || String(pm.id).startsWith('system:')) {
        prevSysByKey.set(pm.key, pm.source_sha256);
        prevSysByKey.set(pm.id, pm.source_sha256);
      }
    }
    for (const item of systemFetch.fetched) {
      const isDeliveryReturn = systemFetch.delivery_return && (item.role === 'AR' || item.name === 'AR-design.md');
      const prevSha = prevSysByKey.get(item.name) ?? (item.role && item.ticket ? prevSysByKey.get(`system:${item.role}:${item.ticket}`) : null);
      if (prevSha && item.sha256 && prevSha === item.sha256) {
        unchanged.push({ kind: isDeliveryReturn ? 'delivery_return' : 'system_fetch', path: item.saved ?? item.name, sha256: item.sha256 });
      } else {
        changed.push({
          kind: isDeliveryReturn ? 'delivery_return' : 'system_fetch',
          path: item.saved ?? item.name,
          reason: isDeliveryReturn ? '系统交付回流稿' : '本轮系统最新取材件',
          before_sha256: prevSha ?? null,
          current_sha256: item.sha256 ?? null,
        });
      }
    }
    for (const item of systemFetch.same) {
      unchanged.push({ kind: 'system_fetch', path: item.saved ?? item.name, sha256: item.sha256 ?? null });
    }
  }

  // 5) 收件箱与本地直放原稿待导入与缺口
  const invItems = Array.isArray(inventory?.items) ? inventory.items : [];
  const pendingInbox = invItems.filter(it => it?.state === 'pending');
  for (const p of pendingInbox) {
    changed.push({
      kind: 'pending_inbox',
      path: p.path,
      reason: p.previous_sha256 ? '收件箱已有原件内容已变化，待导入' : '收件箱待导入新件',
      before_sha256: p.previous_sha256 ?? null,
      current_sha256: p.sha256 ?? null,
    });
  }
  const directItems = Array.isArray(inventory?.direct_items) ? inventory.direct_items : [];
  const pendingDirect = directItems.filter(it => it?.state === 'pending');
  for (const d of pendingDirect) {
    changed.push({
      kind: 'pending_direct',
      path: d.path,
      reason: d.previous_sha256 ? '本地直放原稿内容已变化，待确认导入' : '新增本地直放原稿，待确认导入',
      before_sha256: d.previous_sha256 ?? null,
      current_sha256: d.sha256 ?? null,
    });
  }
  for (const u of [...invItems, ...directItems].filter(it => it?.state === 'unknown')) {
    missingEvidence.push(`材料条目不可读或状态未知：${u.path}（${u.reason ?? '未知原因'}）`);
  }
  for (const m of Array.isArray(inventory?.missing) ? inventory.missing : []) {
    missingEvidence.push(`已登记原件当前不在收件箱：${m.path}（${m.reason ?? '未推断删除'}）`);
  }
  for (const g of Array.isArray(inventory?.gaps) ? inventory.gaps : []) {
    missingEvidence.push(`收件箱盘点缺口：${g.path ?? ''} ${g.reason ?? ''}`.trim());
  }

  const effectiveBasis = (basisIdentity && typeof basisIdentity === 'object' && Object.keys(basisIdentity).length)
    ? basisIdentity
    : (currentMaterials?.digest ? { materials_digest: currentMaterials.digest } : { local_story_only: true });
  const currentEdition = (storyExists && figuresReadable)
    ? buildStoryEdition({ storyBytes, figureAssets: currentAssets, basisIdentity: effectiveBasis })
    : null;
  if (baselineInfo.edition_id && currentEdition?.edition_id && baselineInfo.edition_id !== currentEdition.edition_id
    && !changed.some(c => c.kind === 'story' || c.kind === 'figure' || c.kind === 'material')) {
    changed.push({
      kind: 'edition_basis',
      path: STORY,
      reason: '正式依据身份较上次关闭版次已变化',
      before_edition_id: baselineInfo.edition_id,
      current_edition_id: currentEdition.edition_id,
    });
  }

  return {
    baseline: baselineInfo,
    has_prior_closed_baseline: baselineInfo.exists,
    current_story_sha256: currentStorySha,
    current_edition: currentEdition,
    current_figures: currentAssets.map(a => ({ id: a.id, path: a.path, sha256: a.sha256 })),
    materials_count: materialsItems.length,
    system_fetch: systemFetch,
    pending_inbox: pendingInbox,
    pending_direct: pendingDirect,
    changed,
    unchanged,
    missing_evidence: missingEvidence,
  };
}
