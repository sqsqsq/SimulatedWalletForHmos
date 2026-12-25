/**
 * archive.js — 归档渠道：读平台现状、转换正文链接、按已准备的操作逐件写入并读回、核原操作。
 *
 * 操作记录在本单 `AR/story-src/publish.json`，换新操作时旧记录移进 `publish-history/`。
 * 这里只如实记下每件发没发、读回了什么；该不该写、结果怎样算由通用层判断。
 */
'use strict';
const fs = require('node:fs');
const path = require('node:path');
const crypto = require('node:crypto');
const { callMcp, capabilities, REQUIREMENT_URL, ATTACHMENT_URL } = require('./mcp');
const { PROJECT_ROOT, resolveFeatureRoot, cloudBackupDir, timestamp } = require('./dirs');

const BODY_KEY = 'AR-design.md';
const sha256Hex = data => crypto.createHash('sha256').update(data).digest('hex');
const now = () => new Date().toISOString();
const wasSent = item => Boolean(item.pending || item.written_at || item.readback);
const recordsDir = root => path.join(root, 'AR', 'story-src');

function atomicWriteJson(file, doc) {
  fs.mkdirSync(path.dirname(file), { recursive: true });
  const tmp = `${file}.${process.pid}.${Date.now()}.tmp`;
  fs.writeFileSync(tmp, `${JSON.stringify(doc, null, 2)}\n`, 'utf-8');
  fs.renameSync(tmp, file);
}

/** 本单记录的独占短锁，只保证本地记录不互相覆盖。平台上的并发靠条件写。 */
function withLock(root, fn) {
  const lock = path.join(recordsDir(root), 'publish.json.lock'), deadline = Date.now() + 5000;
  fs.mkdirSync(path.dirname(lock), { recursive: true });
  for (;;) {
    try { fs.closeSync(fs.openSync(lock, 'wx')); break; } catch (e) {
      if (e.code !== 'EEXIST') throw e;
      if (Date.now() > deadline) throw new Error(`归档记录正被占用：确认没有别的归档在跑，删掉 ${lock} 再重试`);
      Atomics.wait(new Int32Array(new SharedArrayBuffer(4)), 0, 0, 30);
    }
  }
  try { return fn(); } finally { fs.rmSync(lock, { force: true }); }
}

/** 这次操作记在哪个文件里：先看当前记录，再看历史。 */
function locate(root, kind, id) {
  const past = path.join(recordsDir(root), 'publish-history');
  const files = [path.join(recordsDir(root), 'publish.json'), ...(fs.existsSync(past) ? fs.readdirSync(past).filter(n => n.endsWith('.json')).map(n => path.join(past, n)) : [])];
  for (const file of files) {
    const pub = fs.existsSync(file) ? JSON.parse(fs.readFileSync(file, 'utf8')) : null;
    if (pub?.[kind]?.id === id) return { file, pub };
  }
  return null;
}

const save = (root, kind, op) => withLock(root, () => {
  const { file, pub } = locate(root, kind, op.id);
  atomicWriteJson(file, { ...pub, [kind]: op });
});

/** 登记一次操作并返回它的记录。发送过的沿用原记录；没发过的按这次的准备重写。 */
function startOperation(root, kind, operation, reqNo) {
  return withLock(root, () => {
    const known = locate(root, kind, operation.id);
    if (known && Object.values(known.pub[kind].items).some(wasSent)) return known.pub[kind];
    const file = path.join(recordsDir(root), 'publish.json');
    const prior = known?.file !== file && fs.existsSync(file) ? JSON.parse(fs.readFileSync(file, 'utf8')) : null;
    let seq = known?.pub[kind].seq ?? 1;
    if (prior) {
      if (prior.feature !== reqNo || prior.schema !== 1) throw new Error('原发布操作不属于本单');
      const replaced = new Set((operation.supersedes ?? []).map(s => s.operation_id));
      for (const op of [prior.archive, prior.restore].filter(Boolean)) {
        const rows = Object.values(op.items), { requires_reference_evidence: proof, composite_readback: done } = op;
        const open = rows.some(r => !r.readback) || (proof !== undefined && (!done || (proof && !done.reference_evidence)));
        if (rows.some(wasSent) && open && !replaced.has(op.operation_id ?? op.id)) throw new Error('原写入仍待核实，不能覆盖记录');
        seq = Math.max(seq, (op.seq ?? prior.seq ?? 0) + 1);
      }
      atomicWriteJson(path.join(recordsDir(root), 'publish-history', `${sha256Hex(JSON.stringify(prior))}.json`), prior);
    }
    // 没发过的旧准备被这次的取代，历史里不留同号的第二份
    if (known && known.file !== file && Object.keys(known.pub).filter(k => ['archive', 'restore'].includes(k)).length === 1) fs.rmSync(known.file);
    const op = { ...operation, seq, prepared_at: now() };
    atomicWriteJson(file, { schema: 1, feature: reqNo, [kind]: op });
    return op;
  });
}

/** 逐个处理正文里看得见的相对链接，围栏和行内代码里的不算。`fn(规范路径, 行号)` 返回新目标就替换。 */
function eachLink(markdown, fn) {
  let fence = null;
  return String(markdown ?? '').split(/(\r?\n)/).map((line, i) => {
    if (i % 2) return line;
    const mark = /^\s*(`{3,}|~{3,})/.exec(line)?.[1];
    if (mark) {
      if (!fence) fence = mark;
      else if (mark[0] === fence[0] && mark.length >= fence.length) fence = null;
      return line;
    }
    if (fence) return line;
    return line.split(/(`+[^`]*`+)/).map((piece, n) => (n % 2 ? piece : piece.replace(/(\]\()(<[^>]*>|(?:[^()\s]|\([^()]*\))+)/g, (whole, open, raw) => {
      const target = raw.replace(/^<|>$/g, '');
      if (!target || /^(?:[a-z][a-z0-9+.-]*:|#|\/)/i.test(target)) return whole;
      const [, clean, suffix] = /^([^?#]*)(.*)$/.exec(target);
      let local = clean;
      try { local = decodeURIComponent(clean); } catch { /* 解不开的按原样交给调用方 */ }
      const to = fn(path.posix.normalize(local.replace(/\\/g, '/')), i / 2 + 1);
      return to ? `${open}${raw.startsWith('<') ? `<${to}${suffix}>` : `${to}${suffix}`}` : whole;
    }))).join('');
  }).join('');
}

const remoteLink = name => `attachments/${name.replace(/[\s()<>%?#]/g, c => `%${c.charCodeAt(0).toString(16).toUpperCase().padStart(2, '0')}`)}`;

/** 把正文里指向应传附件的本地链接换成平台上能打开的链接。`attachments` 的 `path` 是相对正文所在目录的路径；换不过去的列进 `unresolved`。 */
function prepareRemoteDocument(text, attachments = []) {
  const known = new Map(attachments.map(a => [path.posix.normalize(a.path), remoteLink(a.remote_name)])), unresolved = [];
  const body = eachLink(text, (target, line) => {
    if (!known.has(target)) unresolved.push({ target, line });
    return known.get(target);
  });
  return { body, sha256: sha256Hex(Buffer.from(body, 'utf8')), transformed: body !== String(text ?? ''), unresolved };
}

/**
 * 平台现状：目标在不在、版本、正文摘要、附件清单。`expected_references` 是正文实际引用的附件，`null` 是不知道；要求证明时从读回的正文逐条打开附件核字节，
 * 都对上才有 `reference_evidence`。已知没有引用却要求证明时，核的是正文里确实没有指向附件的链接。核不出的写进 `reference_gaps`，不给证明。
 */
async function readRemoteScope(reqNo, { expected_references = null, requires_reference_evidence = false } = {}) {
  const scope = await callMcp(REQUIREMENT_URL, 'getScope', { reqNo });
  if (scope.document_sha256 === null || !expected_references || !(expected_references.length || requires_reference_evidence)) return scope;
  const links = new Set(), proved = [], reference_gaps = [];
  const body = await callMcp(REQUIREMENT_URL, 'getBody', { reqNo, name: 'design.md', binary: true });
  if (body === null || sha256Hex(body) !== scope.document_sha256) throw new Error('核引用期间平台上的正文变了，请重新核对');
  eachLink(body.toString('utf8'), target => { links.add(target); });
  for (const { remote_name, sha256 } of expected_references) {
    const target = `attachments/${remote_name}`, bytes = links.has(target) ? await callMcp(ATTACHMENT_URL, 'getAttachment', { reqNo, name: remote_name, binary: true }) : null;
    if (!links.has(target)) reference_gaps.push(`正文里没有指向 ${target} 的链接`);
    else if (bytes === null || sha256Hex(bytes) !== sha256) reference_gaps.push(`${target} 打开的不是本次这一版`);
    else proved.push(`${target}@${sha256.slice(0, 12)}`);
  }
  if (!expected_references.length) reference_gaps.push(...[...links].filter(target => target.startsWith('attachments/')).map(target => `登记的是没有引用附件，正文里却有指向 ${target} 的链接`));
  return { ...scope, ...(reference_gaps.length ? { reference_gaps } : { reference_evidence: `remote-readback: resolved ${proved.length} body link(s) [${proved.sort().join(', ')}]` }) };
}

/** 覆盖前把平台上那一份存进 `.backups/cloud/`，写完重新读一遍才算数。 */
function backUp(reqNo, root, item, body, bytes) {
  const dir = cloudBackupDir(reqNo, root), ext = body ? '.md' : path.extname(item.remote_path) || '.bin';
  const stem = body ? 'design' : `att-${path.basename(item.remote_path, path.extname(item.remote_path)).replace(/[^A-Za-z0-9_.-]/g, '_') || 'att'}`;
  fs.mkdirSync(dir, { recursive: true });
  if (!fs.realpathSync(dir).startsWith(fs.realpathSync(root) + path.sep)) throw new Error('备份目录越界');
  const base = `${stem}-${timestamp()}`;
  let file = path.join(dir, base + ext);
  for (let i = 2; fs.existsSync(file); i += 1) file = path.join(dir, `${base}-${i}${ext}`);
  fs.writeFileSync(file, bytes, { flag: 'wx' });
  if (!fs.readFileSync(file).equals(bytes)) throw new Error('覆盖前备份不完整');
  return { path: path.relative(root, file).split(path.sep).join('/'), sha256: sha256Hex(bytes) };
}

/** 发送一件并读回。成功返回 null，否则返回原因，后面的件不再发。`observed` 记下本次读到的字节摘要。 */
async function sendItem(ctx, key, item) {
  const { reqNo, root, project, kind, op, observed } = ctx;
  const body = key === BODY_KEY, [url, get, put] = body ? [REQUIREMENT_URL, 'getBody', 'putBody'] : [ATTACHMENT_URL, 'getAttachment', 'putAttachment'];
  const at = { reqNo, name: item.remote_path }, keep = () => save(root, kind, op);
  const stop = (code, message, reason) => { item.error = message; keep(); return { code, message, ...(reason ? { reason } : {}) }; };
  const look = async () => {
    delete observed[key];
    const bytes = await callMcp(url, get, { ...at, binary: true });
    observed[key] = bytes === null || (body && !bytes.length) ? null : sha256Hex(bytes);
    return bytes;
  };
  const base = item.local_path_base === 'project_root' ? project : root, source = path.resolve(base, item.local_path);
  if (path.relative(base, source).startsWith('..') || path.isAbsolute(path.relative(base, source))) return stop('source_outside', `交付源越界：${item.local_path}`);
  const local = fs.existsSync(source) ? fs.readFileSync(source) : null;
  if (!local || sha256Hex(local) !== item.local_sha256) return stop(body ? 'document_changed' : 'attachment_changed', `${item.local_path} 已不是本次准备的那一版`);
  const links = Object.values(op.items).filter(i => i.link).map(i => ({ path: i.link, remote_name: i.remote_path }));
  const out = body && kind === 'archive' ? Buffer.from(prepareRemoteDocument(local.toString('utf8'), links).body, 'utf8') : local, want = sha256Hex(out);
  if (want !== (item.expected_remote_body_sha256 ?? item.local_sha256)) return stop('document_changed', '正文转换后与准备时不同');

  let current;
  try { current = await look(); } catch (e) { return stop(e.code ?? 'remote_unavailable', `写前没读到 ${item.remote_path}：${e.message}`); }
  if (observed[key] !== want) {
    if (observed[key] !== (item.expected_remote_sha256 ?? null)) return stop('conflict', `${item.remote_path} 在平台上已经不是准备时的样子`);
    if (observed[key] !== null && !item.before && (kind === 'archive' || op.confirmed_version)) {
      try { item.before = backUp(reqNo, root, item, body, current); } catch (e) { return stop('backup_failed', `覆盖前没能备份 ${item.remote_path}：${e.message}`); }
    }
    // 比对由平台在写的那一刻做：这一件的字节，加上页面仍是刚核过的版本。只会原子创建的平台比不了版本，只用来建没有的件
    const expect = { ...(observed[key] !== null ? { sha256: observed[key] } : body && op.baseline_scope?.target === 'exists' ? { sha256: null } : { absent: true }),
      ...(ctx.revision && capabilities.conditional_write ? { revision: ctx.revision } : {}) };
    item.pending = true;
    delete item.error;
    keep();
    try { ctx.revision = (await callMcp(url, put, { ...at, content: out, expect })).revision; } catch (e) {
      if (e.code === 'refused') delete item.pending;
      if (e.code === 'conflict') try { await look(); delete item.pending; } catch { /* 读不到就不知道现在是谁的，保留待核 */ }
      return stop(['refused', 'conflict'].includes(e.code) ? e.code : 'unconfirmed', e.message, e.reason);
    }
    item.written_at = now();
    keep();
    try { await look(); } catch (e) { return stop('unconfirmed', `${item.remote_path} 写入后没读回：${e.message}`); }
    if (observed[key] !== want) return stop('unconfirmed', `${item.remote_path} 读回的内容与本次写入的不同`);
  }
  item.readback = { sha256: want, at: now() };
  delete item.pending;
  delete item.error;
  keep();
  return null;
}

/** 正文在前，附件按远端名称，逐件发送；任何一件没确认就停。返回记录、停下的原因和本次读到的摘要，失败不抛错。 */
async function sendOperation(reqNo, kind, operation, { featureRoot, projectRoot, resume_paths = null, resume_baseline = null } = {}) {
  const root = resolveFeatureRoot(reqNo, featureRoot), op = startOperation(root, kind, operation, reqNo), observed = {};
  if (op.status === 'cancelled') return { record: op, error: null, observed };
  if (resume_paths) {
    (op.resumes ??= []).push({ at: now(), paths: resume_paths, baseline: resume_baseline });
    save(root, kind, op);
  }
  const ctx = { reqNo, root, project: path.resolve(projectRoot ?? PROJECT_ROOT), kind, op, observed,
    revision: resume_baseline?.revision ?? (op.baseline_scope?.target === 'exists' ? op.baseline_scope.revision : null) };
  const order = Object.keys(op.items).sort((a, b) => (a === BODY_KEY ? -1 : b === BODY_KEY ? 1 : a < b ? -1 : 1));
  for (const key of order) {
    const item = op.items[key];
    if (wasSent(item) || (resume_paths && !resume_paths.includes(item.local_path))) continue;
    const error = await sendItem(ctx, key, item);
    if (error) return { record: op, error, observed };
  }
  return { record: op, error: null, observed };
}

const archiveOne = (reqNo, operation, options) => sendOperation(reqNo, 'archive', operation, options);

/**
 * 只读平台核原操作，平台上一个字不写。发送过的件现在就是本次字节的，补记读回。原来没登记引用范围、这次原请求给了的，一并登记，以后都按它核。
 * 全部成立并且知道引用范围时才记整组读回，以前缺的引用证明这次拿到了就补上。引用范围仍不知道的只补逐件读回，不替那次操作下结论。
 */
async function recoverOne(reqNo, kind, id, { featureRoot, expected_references = null, requires_reference_evidence = false } = {}) {
  const root = resolveFeatureRoot(reqNo, featureRoot), known = locate(root, kind, id), op = known?.pub[kind];
  if (!op || known.pub.feature !== reqNo) throw new Error('找不到本单原操作');
  if (op.expected_references ?? expected_references) {
    op.expected_references ??= expected_references;
    op.requires_reference_evidence ??= Boolean(requires_reference_evidence);
  }
  const scope = await readRemoteScope(reqNo, op);
  let whole = true;
  for (const [key, item] of Object.entries(op.items)) {
    const got = key === BODY_KEY ? scope.document_sha256 : scope.attachments.find(a => a.remote_name === item.remote_path)?.sha256;
    const want = item.expected_remote_body_sha256 ?? item.local_sha256 ?? item.backup?.sha256;
    if (!wasSent(item) || got !== want) { whole = false; continue; }
    if (item.readback) continue;
    item.readback = { sha256: want, at: now(), ...(item.pending ? { after_pending: true } : {}) };
    delete item.pending;
    delete item.error;
  }
  if (whole && op.expected_references && (!op.composite_readback || (scope.reference_evidence && !op.composite_readback.reference_evidence))) {
    op.composite_readback = { revision: scope.revision, sha256: scope.sha256, document: { sha256: scope.document_sha256 }, attachments: scope.attachments,
      ...(scope.reference_evidence ? { reference_evidence: scope.reference_evidence } : {}) };
  }
  save(root, kind, op);
  return { scope };
}

module.exports = { capabilities, readRemoteScope, prepareRemoteDocument, archiveOne, recoverOne, sendOperation };
