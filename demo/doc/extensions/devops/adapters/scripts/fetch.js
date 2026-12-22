/**
 * fetch.js — 取单据：取件只写授权批次，更新另登记需求目录和评审件。
 * `publishedBefore` 与 `delivery_return` 仅从 AR/story-src/publish.json（schema: 1）与 publish-history/*.json 推导，退出 .backups/published/story.md 第二份副本准入要求。
 */
'use strict';
const fs = require('node:fs');
const path = require('node:path');
const crypto = require('node:crypto');
const { callMcp, REQUIREMENT_URL, ATTACHMENT_URL } = require('./mcp');
const { resolveFeatureRoot } = require('./dirs');

const log = msg => console.error(`[fetch.js] ${msg}`);
const text = v => (typeof v === 'string' && v.trim() ? v.trim() : null);
const getDetail = (reqNo, tok) => callMcp(REQUIREMENT_URL, 'getDetail', { reqNo }, tok);
const getBody = (reqNo, name, tok) => callMcp(REQUIREMENT_URL, 'getBody', { reqNo, name }, tok);
const readOr = file => { try { return fs.readFileSync(file, 'utf-8'); } catch { return null; } };

function latestStored(root, role, ticket) {
  let index;
  try { index = JSON.parse(readOr(path.join(root, 'AR', 'story-src', 'materials.json')) ?? 'null'); } catch { index = null; }
  if (index?.schema !== 1 || !Array.isArray(index.items)) return null;
  const v = index.items.filter(it => it?.kind === 'system' && it?.source?.role === role && it?.source?.ticket === ticket).at(-1);
  return v?.source?.path
    ? { dir: v.source.inbox_path ?? v.source.path, path: v.source.path, body: readOr(path.join(root, ...String(v.source.path).split('/'))) }
    : null;
}

function probeRelativeFile(root, rel) {
  const parts = String(rel).split(/[\\/]/).filter(Boolean);
  let cur = path.resolve(root);
  for (let i = 0; i < parts.length - 1; i += 1) {
    cur = path.join(cur, parts[i]);
    const dirRel = parts.slice(0, i + 1).join('/');
    try {
      if (!fs.statSync(cur).isDirectory()) return { state: 'invalid', at: dirRel, why: '应为目录但实际不是目录' };
    } catch (e) {
      if (e?.code === 'ENOENT') return { state: 'absent' };
      return { state: 'invalid', at: dirRel, why: `状态无法确认（${e?.code ?? e?.message ?? 'unknown'}）` };
    }
  }
  const target = path.join(cur, parts[parts.length - 1]);
  try {
    return fs.statSync(target).isFile() ? { state: 'file', file: target } : { state: 'invalid', at: rel, why: '已存在但不是普通文件' };
  } catch (e) {
    if (e?.code === 'ENOENT') return { state: 'absent' };
    return { state: 'invalid', at: rel, why: `状态无法确认（${e?.code ?? e?.message ?? 'unknown'}）` };
  }
}

function readJsonStrict(root, rel, reason) {
  const probe = probeRelativeFile(root, rel);
  if (probe.state === 'absent') return null;
  if (probe.state === 'invalid') throw new Error(`${probe.at} ${probe.why}（检查 ${rel} 时发现）：${reason}`);
  let raw, doc;
  try { raw = fs.readFileSync(probe.file, 'utf-8'); } catch (e) { throw new Error(`${rel} 读不出来（${e.message}）：${reason}`); }
  try { doc = JSON.parse(raw.replace(/^\uFEFF/, '')); } catch (e) { throw new Error(`${rel} 不是合法 JSON（${e.message}）：${reason}`); }
  if (!doc || typeof doc !== 'object' || Array.isArray(doc)) throw new Error(`${rel} 顶层不是 JSON 对象：${reason}`);
  return doc;
}

function publishedBefore(root, reqNo) {
  const pubRel = 'AR/story-src/publish.json';
  const pub = readJsonStrict(root, pubRel, '无法核清发布身份，不能按首次 AR 取材');
  if (pub !== null) {
    if (pub.schema !== 1 || pub.feature !== reqNo) {
      throw new Error(`${pubRel} 格式或单号与 ${reqNo} 不匹配`);
    }
  }
  const toMs = v => (typeof v === 'string' && /(?:Z|[+-]\d{2}:\d{2})$/i.test(v.trim()) ? Date.parse(v) : NaN);
  const maxMs = list => {
    let best = -Infinity;
    for (const v of list) { const ms = toMs(v); if (!Number.isNaN(ms) && ms > best) best = ms; }
    return best;
  };
  const records = [];
  if (pub !== null) records.push(pub);
  const histDir = path.join(root, 'AR', 'story-src', 'publish-history');
  if (fs.existsSync(histDir)) {
    for (const f of fs.readdirSync(histDir).filter(x => x.endsWith('.json')).sort()) {
      const h = readJsonStrict(root, `AR/story-src/publish-history/${f}`, '读取历史发布回执失败');
      if (h.schema !== 1 || (h.feature && h.feature !== reqNo)) continue;
      records.push(h);
    }
  }

  // 按操作单调序号 seq（兼容老记录退回时间戳）找出最新一次已读回的正文恢复界；界前归档义务结束
  const opRank = (op, rec, times) => ({
    seq: Number.isInteger(op?.seq) ? op.seq : (Number.isInteger(rec?.seq) ? rec.seq : null),
    ms: maxMs(times),
  });
  const isAfterBoundary = (opR, boundR) => {
    if (!boundR) return true;
    if (opR.seq !== null && boundR.seq !== null) return opR.seq > boundR.seq;
    return opR.ms > boundR.ms;
  };
  let latestRestoreRank = null;
  const restoredArchiveIds = new Set();
  for (const rec of records) {
    const r = rec?.restore;
    const rItem = r?.items?.['AR-design.md'];
    if (r?.completed_at && rItem?.readback?.sha256) {
      const rank = opRank(r, rec, [r.completed_at, rItem.readback.at, rItem.written_at, r.prepared_at]);
      if (!latestRestoreRank || isAfterBoundary(rank, latestRestoreRank)) latestRestoreRank = rank;
      if (r.archive_id) restoredArchiveIds.add(String(r.archive_id));
    }
  }

  let completedAfterBoundary = false;
  let bodyActiveAfterBoundary = false;
  let latestArchiveRank = null;
  let lastConfirmedBodySha = null;
  for (const rec of records) {
    const arch = rec?.archive;
    if (!arch || arch.status === 'not_written') continue;
    const archId = String(arch.id ?? '');
    const bItem = arch.items?.['AR-design.md'] ?? null;
    const archCompleteRank = opRank(arch, rec, [arch.completed_at]);
    const bodyEventRank = opRank(arch, rec, [bItem?.readback?.at, bItem?.written_at, arch.completed_at]);
    const isThisRestored = Boolean(latestRestoreRank && restoredArchiveIds.has(archId) && !isAfterBoundary(archCompleteRank, latestRestoreRank));
    if (arch.completed_at && !isThisRestored && isAfterBoundary(archCompleteRank, latestRestoreRank)) {
      completedAfterBoundary = true;
    }
    const bodyMutatedOrVerified = Boolean(bItem && (bItem.written_at || bItem.readback?.sha256));
    if (bodyMutatedOrVerified && !isThisRestored && isAfterBoundary(bodyEventRank, latestRestoreRank)) {
      bodyActiveAfterBoundary = true;
      if (bItem?.readback?.sha256 && (!latestArchiveRank || isAfterBoundary(bodyEventRank, latestArchiveRank))) {
        latestArchiveRank = bodyEventRank;
        lastConfirmedBodySha = bItem.readback.sha256;
      }
    }
  }

  return { published: completedAfterBoundary || bodyActiveAfterBoundary, lastConfirmedBodySha };
}

async function fetchUpstream(reqNo, mcpToken, { outDir, batchOnly = false, featureRoot = null }) {
  const root = resolveFeatureRoot(reqNo, featureRoot);
  const { published, lastConfirmedBodySha } = publishedBefore(root, reqNo);
  const detail = await getDetail(reqNo, mcpToken);
  const srNo = text(detail.parentNo), srDetail = srNo ? await getDetail(srNo, mcpToken) : null;
  const rrNo = text(detail.rrNo) ?? text(srDetail?.parentNo) ?? text(srDetail?.rrNo);
  const rrDetail = rrNo ? await getDetail(rrNo, mcpToken) : null;
  const src = path.join(root, 'AR', 'story-src');
  const reviewDir = batchOnly ? path.join(outDir, 'review') : path.join(root, 'inbox', 'review', path.basename(outDir));
  const details = { AR: detail, SR: srDetail, RR: rrDetail };
  const wanted = [
    { name: 'AR-design.md', role: 'AR', label: '开发需求正文（本单）', no: reqNo, title: text(detail.title), body: 'design.md', local: ['AR/story.md'] },
    { name: 'SR-design.md', role: 'SR', label: '系统设计正文', no: srNo, title: text(srDetail?.title), body: 'design.md', local: [], missing: '本单详情没有给出上一级系统设计单号' },
    { name: 'RR-prd.md', role: 'RR', label: '产品需求正文', no: rrNo, title: text(rrDetail?.title), body: 'prd.md', local: [], missing: '本单与系统设计单都没有给出产品需求单号' },
    { name: 'review-feedback.md', label: '评审人留下的回稿', no: reqNo, body: 'review-feedback.md', local: [] },
    { name: 'review.md', label: '评审记录附件', no: reqNo, attachment: 'review.md', local: [], saveAs: 'review.md' },
    { name: 'design-review.md', label: '设计参考附件', no: reqNo, attachment: 'design-review.md', local: [] },
  ];
  const reviewNames = new Set(['AR-design.md', 'review-feedback.md', 'review.md', 'design-review.md']);
  const items = [], reviewItems = [];
  for (const w of wanted) {
    const id = { name: w.name, label: w.label, ticket: w.no || null, ...(w.role ? { role: w.role, title: w.title } : {}) };
    const reviewInput = reviewNames.has(w.name) && (w.name !== 'AR-design.md' || published);
    if (!w.no) {
      items.push({ ...id, status: 'absent', note: w.missing ?? '这张单上没有挂它' });
      if (reviewInput) reviewItems.push({ ...id, status: 'absent', note: w.missing ?? '这张单上没有挂它' });
      continue;
    }
    let body;
    try {
      body = w.attachment
        ? await callMcp(ATTACHMENT_URL, 'getAttachment', { reqNo: w.no, name: w.attachment }, mcpToken)
        : await getBody(w.no, w.body, mcpToken);
    } catch (e) {
      items.push({ ...id, status: 'failed', note: e.message });
      if (reviewInput) reviewItems.push({ ...id, status: 'failed', note: e.message });
      continue;
    }
    if (body === null) {
      items.push({ ...id, status: 'absent', note: '系统上现在没有这一份' });
      if (reviewInput) reviewItems.push({ ...id, status: 'absent', note: '系统上现在没有这一份' });
      continue;
    }
    const hash = crypto.createHash('sha256').update(body).digest('hex');
    // 只转交本单、本件的显式元数据。正文版本须与本次字节一致。
    const meta = details[w.role]?.sources?.[w.body];
    const facts = {
      ...(meta?.sha256 === hash && text(meta?.revision) ? { revision: text(meta.revision) } : {}),
      ...(meta?.authority ? { authority: meta.authority } : {}),
      ...(meta?.source_kind ? { source_kind: meta.source_kind } : {}),
      digest: `sha256:${hash.slice(0, 16)}`,
      sha256: hash,
      origin: `${w.no}/${w.attachment ? `attachments/${w.attachment}` : w.body}`,
      bytes: Buffer.byteLength(body, 'utf-8'),
    };
    if (reviewInput) {
      fs.mkdirSync(reviewDir, { recursive: true });
      const saved = path.relative(batchOnly ? outDir : root, path.join(reviewDir, w.name)).split(path.sep).join('/');
      fs.writeFileSync(path.join(reviewDir, w.name), body, 'utf-8');
      const sameArchived = Boolean(w.name === 'AR-design.md' && lastConfirmedBodySha && hash === lastConfirmedBodySha);
      const row = {
        name: id.name, review: true,
        ...(w.name === 'AR-design.md' ? { same_as_archived: sameArchived } : {}),
        label: w.name === 'AR-design.md' ? (sameArchived ? '交付回流的 Story（原样回传）' : '交付回流的 Story（被改交付件）') : w.name === 'design-review.md' ? '系统上的设计参考附件' : w.label,
        ticket: id.ticket, ...(id.title ? { title: id.title } : {}), status: 'fetched', saved, ...facts,
      };
      items.push(row);
      reviewItems.push(row);
      continue;
    }
    if (batchOnly) {
      fs.mkdirSync(outDir, { recursive: true });
      const file = path.join(outDir, w.name);
      fs.writeFileSync(file, body, { flag: 'wx' });
      items.push({ ...id, status: 'fetched', saved: w.name, ...facts });
      continue;
    }
    const last = w.role ? latestStored(root, w.role, w.no) : null;
    if (last && last.body === body) { items.push({ ...id, status: 'same', saved: last.path, note: `与来源 ${last.dir} 逐字相同`, ...facts }); continue; }
    const same = w.local.find(rel => readOr(path.join(root, rel)) === body);
    if (same) { items.push({ ...id, status: 'same', saved: same, note: `与本地 ${same} 逐字相同`, ...facts }); continue; }
    fs.mkdirSync(outDir, { recursive: true });
    fs.writeFileSync(path.join(outDir, w.saveAs ?? w.name), body, 'utf-8');
    items.push({ ...id, status: 'fetched', saved: path.relative(root, path.join(outDir, w.saveAs ?? w.name)).split(path.sep).join('/'), ...facts });
  }
  const fetchedAt = new Date().toISOString();
  // 对本单远端受管范围核读附件列表，并与正文读取一致性核对；无权或失败时如实报缺口，不伪造空列表
  let remoteAttachments = null;
  let remoteAttachmentsComplete = false;
  let remoteAttachmentsError = null;
  const arRow = items.find(i => i.role === 'AR' && ['fetched', 'same'].includes(i.status) && i.revision);
  if (arRow) {
    try {
      const list = await callMcp(ATTACHMENT_URL, 'listAttachments', { reqNo }, mcpToken);
      const afterBody = await getBody(reqNo, 'design.md', mcpToken);
      const afterSha = afterBody === null ? null : crypto.createHash('sha256').update(afterBody).digest('hex');
      if (!Array.isArray(list) || afterSha !== arRow.sha256) {
        remoteAttachmentsError = '读取正文与附件期间远端版本发生变化或附件列表不可核，不具备覆盖基线';
      } else {
        remoteAttachments = list;
        remoteAttachmentsComplete = true;
      }
    } catch (e) {
      remoteAttachmentsError = `无法读取 ${reqNo} 远端受管附件范围（${e.message}），不具备覆盖基线`;
    }
  }
  const reviewOut = reviewItems.some(i => i.status !== 'absent') ? path.relative(root, reviewDir).split(path.sep).join('/') : null;
  const receipt = {
    mode: 'fetch', reqNo, parentNo: srNo, rrNo, fetchedAt,
    delivery_requirements: { design_reference: detail.design_reference_required === true },
    items,
    ...(arRow ? {
      remote_attachments_complete: remoteAttachmentsComplete,
      ...(remoteAttachmentsComplete ? { remote_attachments: remoteAttachments } : { remote_attachments_error: remoteAttachmentsError }),
    } : {}),
    ...(reviewOut ? { review_out: reviewOut } : {}),
    ...(published ? { delivery_return: true } : {}),
  };
  const failed = items.filter(i => i.status === 'failed').length;
  if (batchOnly) return {
    ...receipt, out: outDir, failed, fetched: items.filter(i => i.status === 'fetched').length,
    ...(reviewOut ? { review_out: 'review' } : {}),
  };
  fs.mkdirSync(src, { recursive: true });
  fs.writeFileSync(path.join(src, 'fetched.json'), `${JSON.stringify(receipt, null, 2)}\n`, 'utf-8');
  const upstream = items.filter(i => i.role && i.status === 'fetched');
  if (upstream.length) {
    fs.mkdirSync(outDir, { recursive: true });
    fs.writeFileSync(path.join(outDir, '.receipt.json'), `${JSON.stringify({ ...receipt, items: items.filter(i => i.role) }, null, 2)}\n`, 'utf-8');
  }
  if (reviewOut) {
    fs.mkdirSync(reviewDir, { recursive: true });
    fs.writeFileSync(path.join(reviewDir, '.receipt.json'), `${JSON.stringify({ ...receipt, items: reviewItems }, null, 2)}\n`, 'utf-8');
  }
  log(`取回 ${upstream.length} 份上游正文到 ${outDir}${reviewItems.length ? `、${reviewItems.length} 份交付回流到 ${reviewDir}` : ''}${failed ? `，${failed} 份失败` : ''}`);
  return { out: outDir, fetched: items.filter(i => i.status === 'fetched').length, failed, parentNo: srNo, rrNo, items, ...(reviewOut ? { review_out: reviewDir } : {}) };
}

module.exports = { fetchUpstream };
