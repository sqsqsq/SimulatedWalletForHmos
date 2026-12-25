/** 渠道记录的只读解释：一件写到哪一步、一次操作之后平台应是什么样、发出过哪些稿。只看交来的目录，不查宿主，取材动作也能用。 */
import * as fs from 'node:fs';
import * as path from 'node:path';
import { canonicalJson, computeRemoteBaselineSha256, normalizeRemoteAttachments, resolveAuthorizedPath } from '../../../../hooks/shared/paths.mjs';

export const BODY = 'AR-design.md';
export const isHash = value => /^[0-9a-f]{64}$/.test(String(value ?? ''));
export const wasSent = item => Boolean(item.pending || item.written_at || item.readback);
export const itemsOf = op => Object.values(op.items);
export const idOf = op => op.operation_id ?? op.id;

/**
 * 一件现在是什么状态，全插件只在这里推导。`item` 是渠道记录，`observed` 是本次从平台读到的这一件，平台上没有时 `sha256` 为 `null`。
 * 本次没读或读不到时 `observed` 为 `undefined`：以前的读回只说明当时。
 */
export function partState(item, observed) {
  const before = item.expected_remote_sha256 ?? null;
  if (!wasSent(item)) return observed && observed.sha256 !== before ? 'conflict' : 'not_written';
  if (!observed) return 'unknown';
  if (observed.sha256 === (item.expected_remote_body_sha256 ?? item.local_sha256)) return 'confirmed';
  return item.readback || observed.sha256 !== before ? 'conflict' : 'unknown';
}

/** 一次已核操作之后，远端应当是什么样。没有写前范围的记录不猜，返回 `null`。 */
export function scopeAfter(op) {
  const done = op.composite_readback;
  if (done) return { document_sha256: done.document.sha256, attachments: done.attachments, sha256: done.sha256 };
  if (!op.baseline_scope) return null;
  let document = op.baseline_scope.document_sha256;
  const left = new Map(op.baseline_scope.attachments.map(a => [a.remote_name, a.sha256]));
  for (const [key, item] of Object.entries(op.items)) {
    if (!item.readback) continue;
    if (key === BODY) document = item.readback.sha256;
    else left.set(item.remote_path, item.readback.sha256);
  }
  const attachments = [...left].map(([remote_name, sha256]) => ({ remote_name, sha256 }));
  return { document_sha256: document, attachments, sha256: computeRemoteBaselineSha256(document, attachments) };
}

/** 引用范围和证明要求一项都没登记过的记录。`expected_references` 写着 `null` 的不算：那是核过、确实不知道。 */
export const unregistered = op => op.expected_references === undefined && op.requires_reference_evidence === undefined;

/** 当时就办完了的旧操作。`completed_at` 只在没登记过引用范围的记录上有这个意义，由当时的渠道写下；现在的渠道不写它，补核也不补记。 */
export const finishedThen = op => Boolean(unregistered(op) && op.completed_at);

/** 正文里的链接还差什么。`unknown` 是不知道引用了哪些件，`missing` 是要证明而没有；核清、不用核或当时已经办完的返回 `null`。 */
export function linkGap(op, evidence) {
  const refs = op.expected_references, body = op.items[BODY];
  if (evidence || finishedThen(op)) return null;
  if (!Array.isArray(refs)) return 'unknown';
  return refs.length || op.requires_reference_evidence || (body?.expected_remote_body_sha256 && body.expected_remote_body_sha256 !== body.local_sha256) ? 'missing' : null;
}

/**
 * 一次操作整组核清了没有，全插件只在这里判断：每件都读回过，整组读回包含这些件，链接也不差证明。逐件都成功不等于整组核清。
 * 从没登记过引用范围的记录，当时办完了的不重开；当时没办完的，补核没有拿到引用范围和证明就一直算没办完。
 */
export function isComplete(op) {
  const done = op.composite_readback, rows = Object.entries(op.items);
  const seen = (key, item) => (key === BODY ? done.document?.sha256 : done.attachments?.find(a => a.remote_name === item.remote_path)?.sha256);
  if (!rows.length || !rows.every(([, item]) => item.readback)) return false;
  return (done ? rows.every(([key, item]) => seen(key, item) === item.readback.sha256) : unregistered(op)) && !linkGap(op, done?.reference_evidence);
}

/** 被取代的旧操作。取代它的那次一件都没发出时不算，旧待办照旧。 */
export const replacedIn = ops => new Set(ops.filter(op => itemsOf(op).some(wasSent)).flatMap(op => (op.supersedes ?? []).map(s => s.operation_id)));

/** 一个目录里的渠道记录文件，旧的在前。 */
export function recordFiles(featureRoot) {
  const dir = path.join(featureRoot, 'AR', 'story-src'), history = path.join(dir, 'publish-history'), current = path.join(dir, 'publish.json');
  return [...(fs.existsSync(history) ? fs.readdirSync(history).filter(n => n.endsWith('.json')).sort().map(n => path.join(history, n)) : []), ...(fs.existsSync(current) ? [current] : [])];
}

/** 一个目录里的全部渠道记录。读坏或身份不符都抛错，不当作没有。 */
export function readPublishHistory(featureRoot, query = {}) {
  const dir = path.join(featureRoot, 'AR', 'story-src'), files = recordFiles(featureRoot), operations = new Map(), feature = query.feature ?? (path.basename(featureRoot) === 'component-design' ? null : path.basename(featureRoot));
  for (const file of files) {
    let record;
    try { record = JSON.parse(fs.readFileSync(resolveAuthorizedPath(featureRoot, [dir], file), 'utf8')); } catch (error) { throw new Error(`渠道记录读不出来：${file}（${error.message}）`); }
    if (record?.schema !== 1 || (feature && record.feature && record.feature !== feature)) throw new Error('渠道记录身份错误：' + file);
    for (const kind of ['archive', 'restore']) {
      const op = record[kind];
      if (!op) continue;
      if (!op.id || !op.items || Array.isArray(op.items)) throw new Error('渠道操作缺少身份或目标：' + file);
      const items = kind === 'archive' ? op.items
        : Object.fromEntries(Object.entries(op.items).map(([key, i]) => [key, { expected_remote_sha256: i.observed_remote_sha256, local_sha256: i.backup?.sha256, ...i }]));
      const key = `${kind}/${op.id}`, entry = { ...op, items, kind, seq: op.seq ?? record.seq }, other = operations.get(key);
      if (other && canonicalJson(other) !== canonicalJson(entry)) throw new Error('同一操作出现不同记录 ' + key);
      operations.set(key, entry);
    }
  }
  const body = op => op.items[query.target ?? BODY], stamp = op => Date.parse(body(op)?.readback?.at ?? op.completed_at) || 0;
  const all = [...operations.values()].sort((a, b) => (Number.isInteger(a.seq) && Number.isInteger(b.seq) ? a.seq - b.seq : stamp(a) - stamp(b)));
  const landed = op => itemsOf(op).length > 0 && itemsOf(op).every(i => i.readback), replaced = replacedIn(all);
  // 发送过、整组还没核清的。发过的件都读回过的旧操作，被后来一次逐件写成的操作盖过以后就不再算
  const pending = all.filter((op, n) => itemsOf(op).some(wasSent) && !isComplete(op) && !replaced.has(idOf(op))
    && (itemsOf(op).some(i => wasSent(i) && !i.readback) || !all.slice(n + 1).some(landed)));
  const restorable = all.filter((op) => {
    const item = body(op), before = item?.before, wrote = item?.expected_remote_body_sha256 ?? item?.local_sha256;
    return op.kind === 'archive' && before?.path && isHash(before.sha256) && before.sha256 !== wrote && item.readback?.sha256 === wrote
      && Boolean(item.written_at || (item.readback.after_pending && item.expected_remote_sha256 === before.sha256));
  });
  const archive = query.archive_id ? restorable.find(op => op.id === query.archive_id) : restorable.length === 1 ? restorable[0] : null;
  return { all, last_confirmed: all.filter(op => isHash(body(op)?.readback?.sha256)).at(-1) ?? null, pending, restorable, archive: archive ?? null, before: archive ? body(archive).before : null };
}

/** 平台上这份正文是不是以前归档上去的：`roots` 各处记录里最后发出或恢复的那一份，且确由某次归档写成。不是就返回 `null`。 */
export function deliveredBody(roots, locator) {
  const wrote = (op) => { const item = op.items[BODY]; return item && wasSent(item) ? item.expected_remote_body_sha256 ?? item.local_sha256 : null; };
  const at = ({ items: { [BODY]: i }, prepared_at, completed_at }) => Date.parse(i.readback?.at ?? i.written_at ?? completed_at ?? prepared_at) || 0;
  const sent = roots.map(dir => readPublishHistory(dir, { feature: locator }).all.filter(wrote)), last = sent.map(ops => ops.at(-1)).filter(Boolean).sort((a, b) => at(a) - at(b)).at(-1);
  return last && sent.flat().some(op => op.kind === 'archive' && wrote(op) === wrote(last)) ? wrote(last) : null;
}

/** 渠道交回的平台现状。目标状态不明或清单不全就当没读到。 */
export function asScope(raw) {
  const attachments = normalizeRemoteAttachments(raw?.attachments), document = raw?.document_sha256 ?? null;
  if (!['absent', 'exists'].includes(raw?.target) || !attachments || (document !== null && !isHash(document)) || (raw.target === 'exists' && !String(raw.revision ?? '').trim())) {
    throw Object.assign(new Error(raw?.target === 'unknown' ? '平台没有说清目标在不在' : '平台现状不完整'), { code: 'remote_unavailable' });
  }
  return { ...raw, document_sha256: document, attachments, sha256: computeRemoteBaselineSha256(document, attachments) };
}
export const versionOf = scope => (scope?.target === 'exists' ? { revision: scope.revision, sha256: scope.sha256 } : null);
