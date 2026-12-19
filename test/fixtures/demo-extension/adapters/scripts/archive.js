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

function startOperation(root,kind,operation) {
  const target = path.join(root,PUBLISH_REL);
  const history = path.join(path.dirname(target),'publish-history');
  fs.mkdirSync(history,{recursive:true});
  let seq = 0;
  if (fs.existsSync(target)) {
    const prior = JSON.parse(fs.readFileSync(target,'utf8'));
    if (prior.feature!==path.basename(root) || prior.schema!==1) throw new Error('原发布操作不属于本单');
    for (const op of [prior.archive,prior.restore].filter(Boolean)) {
      if (Object.values(op.items).some(row=>!row.readback && (row.pending || row.written_at)))
        throw new Error('原写入仍待核实，不能覆盖记录');
      if (op.id===operation.id) throw new Error('操作编号已占用，请先查询已有结果');
      seq=Math.max(seq,op.seq ?? prior.seq ?? 0);
    }
    atomicWriteJson(path.join(history,sha256Hex(JSON.stringify(prior))+'.json'),prior);
  }
  const pub={schema:1,feature:path.basename(root),[kind]:{...operation,seq:seq+1,prepared_at:new Date().toISOString()}};
  atomicWriteJson(target,pub);
  return pub;
}

const readback = sha256 => ({revision:'sha256:'+sha256,sha256,at:new Date().toISOString()});

// 写入结果未确认时只查询原目标。不得重新准备备份、重发正文或补发附件。
async function recoverOne(reqNo, mcpToken, kind, id) {
  const file=path.join(featureDir(reqNo),PUBLISH_REL);
  const pub=JSON.parse(fs.readFileSync(file,'utf8'));
  const op=pub[kind];
  if (pub.feature!==reqNo || !id || op?.id!==id) throw new Error('找不到本单原操作');
  for (const [key,item] of Object.entries(op.items)) {
    if (item.readback) continue;
    const spec=REMOTE[key];
    if (!spec || !(item.pending || item.written_at)) throw new Error('有尚未发出的交付件 '+key);
    const actual=await callMcp(spec.url,spec.get,{reqNo,name:item.remote_path},mcpToken);
    const expected=kind==='restore' ? item.backup.sha256 : item.local_sha256;
    if (actual===null || sha256Hex(actual)!==expected) throw new Error('原写入尚无一致读回 '+key);
    item.readback={...readback(expected),after_pending:true};
    delete item.pending;
    delete item.error;
    atomicWriteJson(file,pub);
  }
  op.completed_at ??= new Date().toISOString();
  atomicWriteJson(file,pub);
  return {verified:true,recovered:true,id};
}

async function archiveOne(reqNo, mcpToken, operation) {
  const root = featureDir(reqNo);
  const pubFile = path.join(root, PUBLISH_REL);
  if (operation) {
    if (!operation.id || !operation.items?.['AR-design.md']) throw new Error('缺归档编号或正文');
    const existing=fs.existsSync(pubFile) && JSON.parse(fs.readFileSync(pubFile,'utf8')).archive;
    if (existing?.id!==operation.id) startOperation(root,'archive',operation);
    else if (existing.items['AR-design.md'].local_sha256!==operation.items['AR-design.md'].local_sha256)
      throw new Error('同一归档编号不能重用到不同正文');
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
  const order = Object.keys(itemsMap).filter(k => REMOTE[k]);
  if (!order.length) throw new Error('publish.json archive.items 中没有已知交付件');

  if (pub.feature!==reqNo || !pub.archive.id) throw new Error('发布身份不符');
  if (Object.values(itemsMap).some(i=>i.pending || i.written_at && !i.readback))
    return recoverOne(reqNo,mcpToken,'archive',pub.archive.id);
  const localTexts = {};
  for (const k of order) {
    const item = itemsMap[k];
    const abs = path.resolve(root,item.local_path);
    if (!abs.startsWith(root+path.sep) || path.basename(item.remote_path)!==item.remote_path)
      throw new Error('交付源或目标越界');
    if (!fs.existsSync(abs)) throw new Error(`缺少本地交付源 ${item.local_path}`);
    const txt = fs.readFileSync(abs, 'utf-8');
    if (sha256Hex(Buffer.from(txt, 'utf8')) !== item.local_sha256) {
      throw new Error(`${item.local_path} 在发布准备后已被修改（期望 ${item.local_sha256}）：一件都未写`);
    }
    localTexts[k] = txt;
  }

  for (const k of order) {
    const item = itemsMap[k], spec = REMOTE[k], txt = localTexts[k];
    if (item.readback?.sha256===item.local_sha256) continue;
    const current = await callMcp(spec.url, spec.get, { reqNo, name: item.remote_path }, mcpToken);
    const curSha = current === null ? null : sha256Hex(Buffer.from(current, 'utf8'));
    if (current!==txt && curSha !== (item.expected_remote_sha256 ?? null)) {
      throw new Error(`需求系统上的 ${k} 在发布准备后已变化（期望 ${item.expected_remote_sha256 ?? 'absent'}，实得 ${curSha ?? 'absent'}）：停写保护`);
    }
    if (current===txt || item.mode === 'verify_readback') {
      if (current !== txt) throw new Error(`${k} 远端与本地内容不一致，无法跳过写入`);
      item.readback = readback(curSha);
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
      if (!fs.realpathSync(dir).startsWith(fs.realpathSync(root)+path.sep)) throw new Error('备份目录越界');
      const tmp=path.join(dir,crypto.randomUUID()+'.tmp');
      fs.writeFileSync(tmp,current,{flag:'wx'});
      fs.linkSync(tmp,bFile);
      fs.unlinkSync(tmp);
      if (sha256Hex(fs.readFileSync(bFile))!==curSha) throw new Error('覆盖前备份不完整');
      item.before = { path: path.relative(root, bFile).split(path.sep).join('/'), sha256: curSha };
      atomicWriteJson(pubFile, pub);
    }
    try {
      if (current !== txt) {
        if (current!==null && (!item.before || item.before.sha256!==curSha ||
            sha256Hex(fs.readFileSync(path.join(root,item.before.path)))!==curSha)) throw new Error('覆盖前备份不符');
        if (await callMcp(spec.url,spec.get,{reqNo,name:item.remote_path},mcpToken)!==current)
          throw new Error('备份过程中远端已变化，停写保护');
        item.pending=true;
        atomicWriteJson(pubFile,pub);
        await callMcp(spec.url, spec.put, { reqNo, name: item.remote_path, content: txt }, mcpToken);
        item.written_at = new Date().toISOString();
        delete item.error;
        atomicWriteJson(pubFile, pub);
      }
      const back = await callMcp(spec.url, spec.get, { reqNo, name: item.remote_path }, mcpToken);
      if (back !== txt) throw new Error('读回内容与本地这一份不同');
      item.readback = readback(sha256Hex(back));
      delete item.pending;
      delete item.error;
      atomicWriteJson(pubFile, pub);
    } catch (e) {
      // 目录模拟器在打开写目标时被拒，断连等其它错误仍保留 pending。
      if (!item.written_at && e.syscall==='open' && ['EPERM','EACCES','EROFS'].includes(e.code)) delete item.pending;
      item.error = e.message;
      atomicWriteJson(pubFile, pub);
      throw new Error(`${k} 归档失败（${e.message}）：已完成项与覆盖前备份已保留`);
    }
  }

  pub.archive.completed_at ??= new Date().toISOString();
  atomicWriteJson(pubFile,pub);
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
module.exports = { archiveOne, recordNotWritten, startOperation, atomicWriteJson, recoverOne, readback };
