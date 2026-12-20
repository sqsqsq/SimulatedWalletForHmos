/**
 * restore.js（候选 S04/S08 模拟版）— 按 AR/story-src/publish.json.restore.items['AR-design.md'] 还原覆盖前备份，
 * 核对备份与当前远端 SHA 后写入，写入返回后记 written_at，同件读回一致记 readback。
 */
'use strict';
const fs = require('node:fs');
const path = require('node:path');
const crypto = require('node:crypto');
const { callMcp, REQUIREMENT_URL } = require('./mcp');
const { resolveFeatureRoot } = require('./dirs');

const PUBLISH_REL = path.join('AR', 'story-src', 'publish.json');
const sha256Hex = bufOrStr => crypto.createHash('sha256').update(bufOrStr).digest('hex');

const {startOperation,atomicWriteJson,recoverOne,readback}=require('./archive');

async function restoreOne(reqNo, mcpToken, options) {
  const root=resolveFeatureRoot(reqNo, options?.featureRoot);
  const pubFile=path.join(root,PUBLISH_REL);
  let pub=JSON.parse(fs.readFileSync(pubFile,'utf8'));
  if (pub.feature!==reqNo) throw new Error('恢复单号不符');
  if (options) {
    const {archive,cancel,prior}=options;
    const body=archive.items['AR-design.md'];
    const backup=body.before;
    const remote=await callMcp(REQUIREMENT_URL,'getBody',{reqNo,name:'design.md'},mcpToken);
    const observed=remote===null ? null : sha256Hex(remote);
    const conflict=observed!==backup.sha256 && observed!==body.readback.sha256;
    if (conflict && prior.some(op=>op.status==='cancelled' && op.archive_id===archive.id &&
        op.conflict_version===observed)) return {status:'cancelled',archive_id:archive.id,conflict_version:observed};
    const id=crypto.randomUUID();
    const op={id,archive_id:archive.id,feature:reqNo,items:{'AR-design.md':{backup,remote_path:'design.md',observed_remote_sha256:observed}}};
    if (conflict) {
      const version=observed ?? 'absent';
      if (cancel && cancel===version) {
        startOperation(root,'restore',{...op,status:'cancelled',conflict_version:observed},reqNo);
        return {status:'cancelled',archive_id:archive.id,conflict_version:observed};
      }
      return {ok:false,status:'conflict',archive_id:archive.id,conflict_version:version,expected:body.readback.sha256};
    }
    if (cancel) throw new Error('当前冲突版本已变，取消不授予恢复写入');
    pub=startOperation(root,'restore',op,reqNo);
  }
  const item = pub?.restore?.items?.['AR-design.md'];
  if (!item?.backup?.path || !/^[0-9a-f]{64}$/.test(String(item.backup?.sha256 ?? ''))) {
    throw new Error('publish.json 缺少有效的 restore.items[AR-design.md] 恢复准备与 64 位备份摘要');
  }
  if (item.pending || item.written_at && !item.readback) return recoverOne(reqNo,mcpToken,'restore',pub.restore.id,{featureRoot:root});
  if (!/^\.backups\/cloud\/[^/\\]+\.md$/.test(item.backup.path)) throw new Error('备份路径不属本单');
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
      item.pending=true;
      atomicWriteJson(pubFile,pub);
      await callMcp(REQUIREMENT_URL, 'putBody', { reqNo, name: 'design.md', content: backupText }, mcpToken);
      item.written_at = new Date().toISOString();
      delete item.error;
      atomicWriteJson(pubFile, pub);
    }
    const back = await callMcp(REQUIREMENT_URL, 'getBody', { reqNo, name: 'design.md' }, mcpToken);
    if (back !== backupText) throw new Error('读回内容与恢复目标备份不同');
    item.readback = readback(sha256Hex(back));
    pub.restore.completed_at = new Date().toISOString();
    delete item.pending;
    delete item.error;
    atomicWriteJson(pubFile, pub);
  } catch (e) {
    // 目录模拟器在打开写目标时被拒，断连等其它错误仍保留 pending。
    if (!item.written_at && e.syscall==='open' && ['EPERM','EACCES','EROFS'].includes(e.code)) delete item.pending;
    item.error = e.message;
    atomicWriteJson(pubFile, pub);
    throw new Error(`正文恢复未确认（${e.message}）：请重新 fetch 并做恢复准备`);
  }
  return { restored: true, verified: true, archive_id: pub.restore.archive_id, backupPath: item.backup.path };
}

module.exports = { restoreOne, restoreFromArchive:restoreOne };
