/**
 * archive.js — 按 AR/story-src/publish.json（schema: 1）的 archive.items 逐件写入并同件读回：
 * - 正文（AR-design.md）走文本通道，其余本次授权附件均走二进制安全通道（Buffer）
 * - 覆盖前写 .backups/cloud/ 备份并核 SHA-256，支持自定义业务根（featureRoot）
 * - 提供 readRemoteScope 计算与 Maison 3.1.0 对齐的远端受管范围组合摘要
 */
'use strict';
const fs = require('node:fs');
const path = require('node:path');
const crypto = require('node:crypto');
const { callMcp, REQUIREMENT_URL, ATTACHMENT_URL } = require('./mcp');
const { PROJECT_ROOT, resolveFeatureRoot, cloudBackupDir, timestamp } = require('./dirs');

const PUBLISH_REL = path.join('AR', 'story-src', 'publish.json');
const BODY_KEY = 'AR-design.md';
const sha256Hex = bufOrStr => crypto.createHash('sha256').update(bufOrStr).digest('hex');

function canonicalJson(value) {
  if (Array.isArray(value)) return `[${value.map(canonicalJson).join(',')}]`;
  if (value && typeof value === 'object') {
    const keys = Object.keys(value).filter(k => value[k] !== undefined).sort();
    return `{${keys.map(k => `${JSON.stringify(k)}:${canonicalJson(value[k])}`).join(',')}}`;
  }
  return JSON.stringify(value);
}

function isSafeRemoteName(name) {
  return typeof name === 'string'
    && Boolean(name.trim())
    && name === name.trim()
    && !/[\\/:]/.test(name)
    && !name.includes('\0')
    && name !== '.'
    && name !== '..'
    && name !== 'review.md'
    && path.basename(name) === name;
}

function specFor(key, item) {
  if (key === BODY_KEY) {
    return {
      get: 'getBody', put: 'putBody', url: REQUIREMENT_URL,
      prefix: 'design', binary: false, ext: '.md',
    };
  }
  const remoteName = item?.remote_path ?? key;
  if (!isSafeRemoteName(remoteName)) {
    throw new Error(`非法远端附件名：${remoteName}`);
  }
  const ext = path.extname(remoteName) || '.bin';
  const stem = path.basename(remoteName, path.extname(remoteName)).replace(/[^A-Za-z0-9_.-]/g, '_') || 'att';
  return {
    get: 'getAttachment', put: 'putAttachment', url: ATTACHMENT_URL,
    prefix: `att-${stem}`, binary: true, ext,
  };
}

function atomicWriteJson(filePath, doc) {
  fs.mkdirSync(path.dirname(filePath), { recursive: true });
  const tmp = `${filePath}.${process.pid}.${Date.now()}.tmp`;
  fs.writeFileSync(tmp, `${JSON.stringify(doc, null, 2)}\n`, 'utf-8');
  fs.renameSync(tmp, filePath);
}

function startOperation(root, kind, operation, featureName = null) {
  const feat = featureName ?? operation.feature ?? path.basename(root);
  const target = path.join(root, PUBLISH_REL);
  const history = path.join(path.dirname(target), 'publish-history');
  fs.mkdirSync(history, { recursive: true });
  let seq = 0;
  if (fs.existsSync(target)) {
    const prior = JSON.parse(fs.readFileSync(target, 'utf8'));
    if (prior.feature !== feat || prior.schema !== 1) throw new Error('原发布操作不属于本单');
    for (const op of [prior.archive, prior.restore].filter(Boolean)) {
      if (Object.values(op.items).some(row => !row.readback && (row.pending || row.written_at))) {
        throw new Error('原写入仍待核实，不能覆盖记录');
      }
      if (op.id === operation.id) throw new Error('操作编号已占用，请先查询已有结果');
      seq = Math.max(seq, op.seq ?? prior.seq ?? 0);
    }
    atomicWriteJson(path.join(history, `${sha256Hex(JSON.stringify(prior))}.json`), prior);
  }
  const pub = { schema: 1, feature: feat, [kind]: { ...operation, seq: seq + 1, prepared_at: new Date().toISOString() } };
  atomicWriteJson(target, pub);
  return pub;
}

const readback = sha256 => ({ revision: `sha256:${sha256}`, sha256, at: new Date().toISOString() });

/**
 * 读取远端受管范围（正文 design.md + 全部受管附件）并计算组合摘要。
 * 传入 expectedReferences 时仅在实际远端附件中逐件核实存在且字节一致后才返回脱敏 reference_evidence。
 */
async function readRemoteScope(reqNo, mcpToken, opts = {}) {
  const detail = await callMcp(REQUIREMENT_URL, 'getDetail', { reqNo }, mcpToken);
  const body = await callMcp(REQUIREMENT_URL, 'getBody', { reqNo, name: 'design.md' }, mcpToken);
  const list = await callMcp(ATTACHMENT_URL, 'listAttachments', { reqNo }, mcpToken);
  const afterBody = await callMcp(REQUIREMENT_URL, 'getBody', { reqNo, name: 'design.md' }, mcpToken);
  if (body !== afterBody || !Array.isArray(list)) {
    throw new Error('读取远端受管范围期间内容发生变化或附件列表不可核');
  }
  const docSha = body === null ? null : sha256Hex(Buffer.from(body, 'utf8'));
  const attachments = list
    .map(a => ({ remote_name: String(a.remote_name), sha256: String(a.sha256) }))
    .sort((a, b) => (a.remote_name < b.remote_name ? -1 : a.remote_name > b.remote_name ? 1 : 0));
  const compositeSha = docSha ? sha256Hex(canonicalJson([docSha, attachments])) : null;
  const meta = detail?.sources?.['design.md'];
  const revision = (meta?.sha256 === docSha && typeof meta?.revision === 'string' && meta.revision.trim())
    ? meta.revision.trim()
    : (compositeSha ? `sha256:${compositeSha}` : 'absent');
  let referenceEvidence = null;
  const expectedRefs = Array.isArray(opts?.expectedReferences) ? opts.expectedReferences : null;
  if (docSha !== null && expectedRefs && expectedRefs.length > 0) {
    const allMatched = expectedRefs.every(ref => attachments.some(a => a.remote_name === ref.remote_name && a.sha256 === ref.sha256));
    if (allMatched) {
      const summary = expectedRefs
        .map(a => `${a.remote_name}@${String(a.sha256).slice(0, 12)}`)
        .sort()
        .join(', ');
      referenceEvidence = `remote-readback: verified ${expectedRefs.length} attachment(s) [${summary}]`;
    }
  } else if (docSha !== null && !expectedRefs && attachments.length > 0) {
    const summary = attachments
      .map(a => `${a.remote_name}@${String(a.sha256).slice(0, 12)}`)
      .join(', ');
    referenceEvidence = `remote-readback: observed ${attachments.length} attachment(s) [${summary}]`;
  }
  return {
    revision,
    sha256: compositeSha,
    document_sha256: docSha,
    document: docSha ? { sha256: docSha } : null,
    attachments,
    ...(referenceEvidence ? { reference_evidence: referenceEvidence } : {}),
  };
}

// 写入结果未确认时只查询原目标。不得重新准备备份、重发正文或补发附件。
async function recoverOne(reqNo, mcpToken, kind, id, opts = {}) {
  const root = resolveFeatureRoot(reqNo, opts?.featureRoot);
  const file = path.join(root, PUBLISH_REL);
  const pub = JSON.parse(fs.readFileSync(file, 'utf8'));
  const op = pub[kind];
  if (pub.feature !== reqNo || !id || op?.id !== id) throw new Error('找不到本单原操作');
  for (const [key, item] of Object.entries(op.items)) {
    if (item.readback) continue;
    const spec = specFor(key, item);
    if (!(item.pending || item.written_at)) throw new Error('有尚未发出的交付件 ' + key);
    const actual = await callMcp(spec.url, spec.get, { reqNo, name: item.remote_path, ...(spec.binary ? { binary: true } : {}) }, mcpToken);
    const expected = kind === 'restore' ? item.backup.sha256 : item.local_sha256;
    const actualSha = actual === null ? null : sha256Hex(Buffer.isBuffer(actual) ? actual : Buffer.from(actual, 'utf8'));
    if (actualSha !== expected) throw new Error('原写入尚无一致读回 ' + key);
    item.readback = { ...readback(expected), after_pending: true };
    delete item.pending;
    delete item.error;
    atomicWriteJson(file, pub);
  }
  op.completed_at ??= new Date().toISOString();
  atomicWriteJson(file, pub);
  return { verified: true, recovered: true, id };
}

function resolveLocalSource(item, featureRoot, projectRoot) {
  const base = item.local_path_base === 'project_root' ? path.resolve(projectRoot) : path.resolve(featureRoot);
  const abs = path.resolve(base, item.local_path);
  const rel = path.relative(base, abs);
  if (!rel || rel.startsWith('..') || path.isAbsolute(rel)) {
    throw new Error('交付源越界：' + item.local_path);
  }
  return abs;
}

async function archiveOne(reqNo, mcpToken, operation, opts = {}) {
  const root = resolveFeatureRoot(reqNo, opts?.featureRoot);
  const projRoot = opts?.projectRoot ? path.resolve(opts.projectRoot) : PROJECT_ROOT;
  const pubFile = path.join(root, PUBLISH_REL);
  if (operation) {
    if (!operation.id || !operation.items?.[BODY_KEY]) throw new Error('缺归档编号或正文');
    const existing = fs.existsSync(pubFile) && JSON.parse(fs.readFileSync(pubFile, 'utf8')).archive;
    if (existing?.id !== operation.id) startOperation(root, 'archive', operation, reqNo);
    else if (existing.items[BODY_KEY].local_sha256 !== operation.items[BODY_KEY].local_sha256) {
      throw new Error('同一归档编号不能重用到不同正文');
    }
  }
  let pub;
  try {
    pub = JSON.parse(fs.readFileSync(pubFile, 'utf-8'));
  } catch (e) {
    throw new Error(`${PUBLISH_REL.split(path.sep).join('/')} 读不出来（${e.message}）：先执行 publish --archive 准备`);
  }
  const itemsMap = pub?.archive?.items;
  if (pub?.schema !== 1 || !itemsMap || typeof itemsMap !== 'object') {
    throw new Error('AR/story-src/publish.json 缺少有效的 archive.items（请由发布协调器准备）');
  }
  const order = Object.keys(itemsMap).sort((a, b) => (a === BODY_KEY ? -1 : b === BODY_KEY ? 1 : a.localeCompare(b)));
  if (!order.length) throw new Error('publish.json archive.items 为空');

  if (pub.feature !== reqNo || !pub.archive.id) throw new Error('发布身份不符');
  if (Object.values(itemsMap).some(i => i.pending || (i.written_at && !i.readback))) {
    return recoverOne(reqNo, mcpToken, 'archive', pub.archive.id, { featureRoot: root });
  }

  const localPayloads = {};
  const specs = {};
  for (const k of order) {
    const item = itemsMap[k];
    const spec = specFor(k, item);
    specs[k] = spec;
    const abs = resolveLocalSource(item, root, projRoot);
    if (!item.remote_path || path.basename(item.remote_path) !== item.remote_path || (k !== BODY_KEY && !isSafeRemoteName(item.remote_path))) {
      throw new Error('交付目标路径越界：' + item.remote_path);
    }
    if (!fs.existsSync(abs)) throw new Error(`缺少本地交付源 ${item.local_path}`);
    const rawBuf = fs.readFileSync(abs);
    if (sha256Hex(rawBuf) !== item.local_sha256) {
      throw new Error(`${item.local_path} 在发布准备后已被修改（期望 ${item.local_sha256}）：一件都未写`);
    }
    localPayloads[k] = spec.binary ? rawBuf : rawBuf.toString('utf8');
  }

  for (const k of order) {
    const item = itemsMap[k];
    const spec = specs[k];
    const payloadData = localPayloads[k];
    const payloadBuf = Buffer.isBuffer(payloadData) ? payloadData : Buffer.from(payloadData, 'utf8');
    if (item.readback?.sha256 === item.local_sha256) continue;

    const current = await callMcp(spec.url, spec.get, { reqNo, name: item.remote_path, ...(spec.binary ? { binary: true } : {}) }, mcpToken);
    const curBuf = current === null ? null : (Buffer.isBuffer(current) ? current : Buffer.from(current, 'utf8'));
    const curSha = curBuf === null ? null : sha256Hex(curBuf);
    const sameBytes = curBuf !== null && curBuf.equals(payloadBuf);

    if (!sameBytes && curSha !== (item.expected_remote_sha256 ?? null)) {
      throw new Error(`需求系统上的 ${k} 在发布准备后已变化（期望 ${item.expected_remote_sha256 ?? 'absent'}，实得 ${curSha ?? 'absent'}）：停写保护`);
    }
    if (sameBytes || item.mode === 'verify_readback') {
      if (!sameBytes) throw new Error(`${k} 远端与本地内容不一致，无法跳过写入`);
      item.readback = readback(curSha);
      delete item.error;
      atomicWriteJson(pubFile, pub);
      continue;
    }
    if (curBuf !== null && !sameBytes && !item.before) {
      const dir = cloudBackupDir(reqNo, root);
      fs.mkdirSync(dir, { recursive: true });
      const baseName = `${spec.prefix}-${timestamp()}`;
      let bFile = path.join(dir, `${baseName}${spec.ext}`);
      for (let i = 2; fs.existsSync(bFile); i += 1) {
        bFile = path.join(dir, `${baseName}-${i}${spec.ext}`);
      }
      if (!fs.realpathSync(dir).startsWith(fs.realpathSync(root) + path.sep)) throw new Error('备份目录越界');
      const tmp = path.join(dir, `${crypto.randomUUID()}.tmp`);
      fs.writeFileSync(tmp, curBuf, { flag: 'wx' });
      fs.linkSync(tmp, bFile);
      fs.unlinkSync(tmp);
      if (sha256Hex(fs.readFileSync(bFile)) !== curSha) throw new Error('覆盖前备份不完整');
      item.before = { path: path.relative(root, bFile).split(path.sep).join('/'), sha256: curSha };
      atomicWriteJson(pubFile, pub);
    }
    try {
      if (!sameBytes) {
        if (curBuf !== null && (!item.before || item.before.sha256 !== curSha
          || sha256Hex(fs.readFileSync(path.join(root, item.before.path))) !== curSha)) {
          throw new Error('覆盖前备份不符');
        }
        const recheck = await callMcp(spec.url, spec.get, { reqNo, name: item.remote_path, ...(spec.binary ? { binary: true } : {}) }, mcpToken);
        const recheckBuf = recheck === null ? null : (Buffer.isBuffer(recheck) ? recheck : Buffer.from(recheck, 'utf8'));
        const recheckSha = recheckBuf === null ? null : sha256Hex(recheckBuf);
        if (recheckSha !== curSha) throw new Error('备份过程中远端已变化，停写保护');

        item.pending = true;
        atomicWriteJson(pubFile, pub);
        await callMcp(spec.url, spec.put, { reqNo, name: item.remote_path, content: payloadData }, mcpToken);
        item.written_at = new Date().toISOString();
        delete item.error;
        atomicWriteJson(pubFile, pub);
      }
      const back = await callMcp(spec.url, spec.get, { reqNo, name: item.remote_path, ...(spec.binary ? { binary: true } : {}) }, mcpToken);
      const backBuf = back === null ? null : (Buffer.isBuffer(back) ? back : Buffer.from(back, 'utf8'));
      if (!backBuf || !backBuf.equals(payloadBuf)) throw new Error('读回内容与本地这一份不同');
      item.readback = readback(sha256Hex(backBuf));
      delete item.pending;
      delete item.error;
      atomicWriteJson(pubFile, pub);
    } catch (e) {
      if (!item.written_at && e.syscall === 'open' && ['EPERM', 'EACCES', 'EROFS'].includes(e.code)) delete item.pending;
      item.error = e.message;
      atomicWriteJson(pubFile, pub);
      throw new Error(`${k} 归档失败（${e.message}）：已完成项与覆盖前备份已保留`);
    }
  }

  pub.archive.completed_at ??= new Date().toISOString();
  try {
    const expectedRefs = Array.isArray(operation?.expected_references)
      ? operation.expected_references
      : order.filter(k => k !== BODY_KEY).map(k => ({ remote_name: itemsMap[k].remote_path, sha256: itemsMap[k].local_sha256 }));
    const scope = await readRemoteScope(reqNo, mcpToken, { expectedReferences: expectedRefs });
    if (scope?.document_sha256 === itemsMap[BODY_KEY].local_sha256) {
      pub.archive.composite_readback = {
        revision: scope.revision,
        sha256: scope.sha256,
        document: scope.document,
        attachments: scope.attachments,
        ...(scope.reference_evidence ? { reference_evidence: scope.reference_evidence } : {}),
      };
    }
  } catch {}
  atomicWriteJson(pubFile, pub);
  return {
    archived: true,
    archive_id: pub.archive.id,
    backupPath: itemsMap[BODY_KEY]?.before?.path ?? null,
    verified: true,
    items: order.map(k => ({ name: k, remote_path: itemsMap[k].remote_path, readback: itemsMap[k].readback })),
    ...(pub.archive.composite_readback ? { composite_readback: pub.archive.composite_readback } : {}),
  };
}

// 只记录当前授权动作在发送之前停止。既有渠道操作原样保留。
function recordNotWritten(root, payload, featureName = null) {
  const dir = path.join(root, 'AR', 'story-src', 'publish-history');
  fs.mkdirSync(dir, { recursive: true });
  const opId = sha256Hex(canonicalJson(payload));
  const id = `unsent-${opId}`;
  const feat = featureName ?? payload?.locator ?? path.basename(root);
  const record = { schema: 1, feature: feat, archive: { id, operation_id: opId, payload, status: 'not_written', items: {} } };
  const dest = path.join(dir, `${id}.json`);
  if (fs.existsSync(dest)) return;
  fs.writeFileSync(dest, `${JSON.stringify(record)}\n`, { flag: 'wx' });
}

module.exports = { archiveOne, recordNotWritten, startOperation, atomicWriteJson, recoverOne, readback, readRemoteScope };
