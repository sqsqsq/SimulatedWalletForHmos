/**
 * restore.js（候选 S04/S08 模拟版）— 按 AR/story-src/publish.json.restore.items['AR-design.md'] 还原覆盖前备份，
 * 核对备份与当前远端 SHA 后写入，写入返回后记 written_at，同件读回一致记 readback。
 */
'use strict';
const fs = require('node:fs');
const path = require('node:path');
const crypto = require('node:crypto');
const { callMcp, REQUIREMENT_URL } = require('./mcp');
const { featureDir } = require('./dirs');

const PUBLISH_REL = path.join('AR', 'story-src', 'publish.json');
const sha256Hex = bufOrStr => crypto.createHash('sha256').update(bufOrStr).digest('hex');

function atomicWriteJson(filePath, doc) {
  const tmp = `${filePath}.${process.pid}.${Date.now()}.tmp`;
  fs.writeFileSync(tmp, `${JSON.stringify(doc, null, 2)}\n`, 'utf-8');
  fs.renameSync(tmp, filePath);
}

async function restoreOne(reqNo, mcpToken) {
  const root = featureDir(reqNo);
  const pubFile = path.join(root, PUBLISH_REL);
  let pub;
  try {
    pub = JSON.parse(fs.readFileSync(pubFile, 'utf-8'));
  } catch (e) {
    throw new Error(`${PUBLISH_REL.split(path.sep).join('/')} 读不出来（${e.message}）：先执行 publish --restore 准备`);
  }
  const item = pub?.restore?.items?.['AR-design.md'];
  if (!item?.backup?.path || !/^[0-9a-f]{64}$/.test(String(item.backup?.sha256 ?? ''))) {
    throw new Error('publish.json 缺少有效的 restore.items[AR-design.md] 恢复准备与 64 位备份摘要');
  }
  const backupAbs = path.join(root, ...String(item.backup.path).split('/'));
  if (!fs.existsSync(backupAbs)) throw new Error(`备份文件 ${item.backup.path} 不存在，无法恢复`);
  const backupBuf = fs.readFileSync(backupAbs);
  const backupText = backupBuf.toString('utf-8');
  if (sha256Hex(backupBuf) !== item.backup.sha256) {
    throw new Error(`备份 ${item.backup.path} 字节与记录摘要 ${item.backup.sha256} 不符：一个字都未写`);
  }
  const current = await callMcp(REQUIREMENT_URL, 'getBody', { reqNo, name: 'design.md' }, mcpToken);
  const curSha = current === null ? null : sha256Hex(Buffer.from(current, 'utf8'));
  if (curSha !== (item.observed_remote_sha256 ?? null)) {
    throw new Error(`需求系统正文于恢复准备后已变动（期望 ${item.observed_remote_sha256 ?? 'absent'}，实得 ${curSha ?? 'absent'}）：一个字都未写`);
  }
  const skipped = current === backupText;
  try {
    if (!skipped) {
      await callMcp(REQUIREMENT_URL, 'putBody', { reqNo, name: 'design.md', content: backupText }, mcpToken);
      item.written_at = new Date().toISOString();
      delete item.error;
      atomicWriteJson(pubFile, pub);
    }
    const back = await callMcp(REQUIREMENT_URL, 'getBody', { reqNo, name: 'design.md' }, mcpToken);
    if (back !== backupText) throw new Error('读回内容与恢复目标备份不同');
    item.readback = { sha256: sha256Hex(Buffer.from(back, 'utf8')), at: new Date().toISOString() };
    delete item.error;
    atomicWriteJson(pubFile, pub);
  } catch (e) {
    item.error = e.message;
    atomicWriteJson(pubFile, pub);
    throw new Error(`正文恢复未确认（${e.message}）：请重新 fetch 并做恢复准备`);
  }
  return { restored: true, verified: true, archive_id: pub.restore.archive_id, backupPath: item.backup.path };
}

module.exports = { restoreOne };
