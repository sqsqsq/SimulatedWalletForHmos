/**
 * archive.js（候选 S04/S08 模拟版）— 按 AR/story-src/publish.json（schema: 1）的 archive.items 逐件写入并同件读回，
 * 覆盖前写 .backups/cloud/ 备份，写入返回后先记 written_at 再读回记 readback，不写 fetched.json / body_write。
 */
'use strict';
const fs = require('node:fs');
const path = require('node:path');
const crypto = require('node:crypto');
const { callMcp, REQUIREMENT_URL, ATTACHMENT_URL } = require('./mcp');
const { featureDir, cloudBackupDir, timestamp } = require('./dirs');

const PUBLISH_REL = path.join('AR', 'story-src', 'publish.json');
const REMOTE = {
  'AR-design.md': { get: 'getBody', put: 'putBody', url: REQUIREMENT_URL, prefix: 'design' },
  'design-review.md': { get: 'getAttachment', put: 'putAttachment', url: ATTACHMENT_URL, prefix: 'design-review' },
};
const sha256Hex = bufOrStr => crypto.createHash('sha256').update(bufOrStr).digest('hex');

function atomicWriteJson(filePath, doc) {
  const tmp = `${filePath}.${process.pid}.${Date.now()}.tmp`;
  fs.writeFileSync(tmp, `${JSON.stringify(doc, null, 2)}\n`, 'utf-8');
  fs.renameSync(tmp, filePath);
}

async function archiveOne(reqNo, mcpToken) {
  const root = featureDir(reqNo);
  const pubFile = path.join(root, PUBLISH_REL);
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
  const order = Object.keys(itemsMap).filter(k => REMOTE[k]);
  if (!order.length) throw new Error('publish.json archive.items 中没有已知交付件');

  const localTexts = {};
  for (const k of order) {
    const item = itemsMap[k];
    const abs = path.join(root, ...String(item.local_path).split('/'));
    if (!fs.existsSync(abs)) throw new Error(`缺少本地交付源 ${item.local_path}`);
    const txt = fs.readFileSync(abs, 'utf-8');
    if (sha256Hex(Buffer.from(txt, 'utf8')) !== item.local_sha256) {
      throw new Error(`${item.local_path} 在发布准备后已被修改（期望 ${item.local_sha256}）：一件都未写`);
    }
    localTexts[k] = txt;
  }

  for (const k of order) {
    const item = itemsMap[k], spec = REMOTE[k], txt = localTexts[k];
    const current = await callMcp(spec.url, spec.get, { reqNo, name: item.remote_path }, mcpToken);
    const curSha = current === null ? null : sha256Hex(Buffer.from(current, 'utf8'));
    if (curSha !== (item.expected_remote_sha256 ?? null)) {
      throw new Error(`需求系统上的 ${k} 在发布准备后已变化（期望 ${item.expected_remote_sha256 ?? 'absent'}，实得 ${curSha ?? 'absent'}）：停写保护`);
    }
    if (item.mode === 'verify_readback') {
      if (current !== txt) throw new Error(`${k} 远端与本地内容不一致，无法跳过写入`);
      item.readback = { sha256: curSha, at: new Date().toISOString() };
      delete item.error;
      atomicWriteJson(pubFile, pub);
      continue;
    }
    if (current !== null && current !== txt && !item.before) {
      const dir = cloudBackupDir(reqNo);
      fs.mkdirSync(dir, { recursive: true });
      const baseName = `${spec.prefix}-${timestamp()}`;
      let bFile = path.join(dir, `${baseName}.md`);
      for (let i = 2; fs.existsSync(bFile); i += 1) {
        bFile = path.join(dir, `${baseName}-${i}.md`);
      }
      fs.writeFileSync(bFile, current, 'utf-8');
      item.before = { path: path.relative(root, bFile).split(path.sep).join('/'), sha256: curSha };
      atomicWriteJson(pubFile, pub);
    }
    try {
      if (current !== txt) {
        await callMcp(spec.url, spec.put, { reqNo, name: item.remote_path, content: txt }, mcpToken);
        item.written_at = new Date().toISOString();
        delete item.error;
        atomicWriteJson(pubFile, pub);
      }
      const back = await callMcp(spec.url, spec.get, { reqNo, name: item.remote_path }, mcpToken);
      if (back !== txt) throw new Error('读回内容与本地这一份不同');
      item.readback = { sha256: sha256Hex(Buffer.from(back, 'utf8')), at: new Date().toISOString() };
      delete item.error;
      atomicWriteJson(pubFile, pub);
    } catch (e) {
      item.error = e.message;
      atomicWriteJson(pubFile, pub);
      throw new Error(`${k} 归档失败（${e.message}）：已完成项与覆盖前备份已保留`);
    }
  }

  return {
    archived: true,
    archive_id: pub.archive.id,
    backupPath: itemsMap['AR-design.md']?.before?.path ?? null,
    verified: true,
    items: order.map(k => ({ name: k, remote_path: itemsMap[k].remote_path, readback: itemsMap[k].readback })),
  };
}

// 只记录当前授权动作在发送之前停止。既有渠道操作原样保留。
function recordNotWritten(root, payload) {
  const dir = path.join(root, 'AR', 'story-src', 'publish-history');
  fs.mkdirSync(dir, {recursive:true});
  const id = 'unsent-' + crypto.createHash('sha256').update(JSON.stringify(payload)).digest('hex');
  const record = {schema:1, feature:path.basename(root), archive:{id, payload, status:'not_written', items:{}}};
  fs.writeFileSync(path.join(dir, id + '.json'), JSON.stringify(record) + '\n', {flag:'wx'});
}
module.exports = { archiveOne, recordNotWritten };
