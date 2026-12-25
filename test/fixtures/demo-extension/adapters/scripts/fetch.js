/**
 * fetch.js — 取单据：取件只写授权批次，更新另登记需求目录和评审件。
 * 平台上这份正文是不是以前归档上去的，由调用方查归档记录后用 `deliveredBody`（最后发出的正文摘要）告诉本脚本，这里不解析归档记录。
 */
'use strict';
const fs = require('node:fs');
const path = require('node:path');
const crypto = require('node:crypto');
const { callMcp, REQUIREMENT_URL, ATTACHMENT_URL } = require('./mcp');
const { readRemoteScope } = require('./archive');
const { resolveFeatureRoot } = require('./dirs');

const log = msg => console.error(`[fetch.js] ${msg}`);
const text = v => (typeof v === 'string' && v.trim() ? v.trim() : null);
const getDetail = reqNo => callMcp(REQUIREMENT_URL, 'getDetail', { reqNo });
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

async function fetchUpstream(reqNo, { outDir, batchOnly = false, featureRoot = null, deliveredBody = null }) {
  const root = resolveFeatureRoot(reqNo, featureRoot), published = Boolean(deliveredBody);
  const detail = await getDetail(reqNo);
  const srNo = text(detail.parentNo), srDetail = srNo ? await getDetail(srNo) : null;
  const rrNo = text(detail.rrNo) ?? text(srDetail?.parentNo) ?? text(srDetail?.rrNo);
  const rrDetail = rrNo ? await getDetail(rrNo) : null;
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
        ? await callMcp(ATTACHMENT_URL, 'getAttachment', { reqNo: w.no, name: w.attachment })
        : await callMcp(REQUIREMENT_URL, 'getBody', { reqNo: w.no, name: w.body });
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
      const sameArchived = Boolean(w.name === 'AR-design.md' && hash === deliveredBody);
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
  // 写回时要核的平台现状。取件期间正文变了，或现状读不到，就如实说没有，不拿旧的顶替
  let remote_scope = null, remote_scope_error = null;
  try {
    remote_scope = await readRemoteScope(reqNo);
    const body = items.find(i => i.name === 'AR-design.md');
    if (body?.sha256 && (body.bytes ? body.sha256 : null) !== remote_scope.document_sha256) throw new Error('取件期间平台上的正文变了');
  } catch (e) { remote_scope = null; remote_scope_error = e.message; }
  const reviewOut = reviewItems.some(i => i.status !== 'absent') ? path.relative(root, reviewDir).split(path.sep).join('/') : null;
  const receipt = {
    mode: 'fetch', reqNo, parentNo: srNo, rrNo, fetchedAt,
    delivery_requirements: { design_reference: detail.design_reference_required === true },
    items,
    ...(remote_scope ? { remote_scope } : { remote_scope_error }),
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
