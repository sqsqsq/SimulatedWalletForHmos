import { spawnSync } from 'node:child_process';
import { describeEdition } from './story-doc.mjs';
import { figureAssets } from './figures.mjs';
import { createRequire } from 'node:module';
import { extensionRoot } from '../../../../hooks/shared/paths.mjs';
import fs from 'node:fs';
import path from 'node:path';
import { sha256Hex, canonicalJson, resolveAuthorizedPath } from '../../../../hooks/shared/paths.mjs';

const BODY='AR-design.md';
const requireChannel = createRequire(import.meta.url);
function channel(root,name) {
  const file = resolveAuthorizedPath(root,[root],path.join(extensionRoot(root),'devops/adapters/scripts',name+'.js'));
  if (!fs.existsSync(file)) throw new Error('未配置渠道 '+file);
  return requireChannel(file);
}

export function readPublishHistory(featureRoot,query={}) {
  const dir = path.join(featureRoot, 'AR/story-src');
  const history = path.join(dir, 'publish-history');
  const sources = fs.existsSync(history) ? fs.readdirSync(history).filter(n => n.endsWith('.json')).map(n => path.join(history,n)) : [];
  const current = path.join(dir, 'publish.json');
  if (fs.existsSync(current)) sources.push(current);
  const operations = new Map();
  for (const file of sources) {
    const record = JSON.parse(fs.readFileSync(resolveAuthorizedPath(featureRoot,[dir],file),'utf8'));
    if (record.schema !== 1 || record.feature && record.feature !== path.basename(featureRoot)) throw new Error('渠道记录身份错误：' + file);
    for (const kind of ['archive','restore']) {
      const op = record[kind];
      if (!op) continue;
      if (!op.id || !op.items || Array.isArray(op.items)) throw new Error('渠道操作缺少身份或目标：' + file);
      const key=kind+'/'+op.id;
      const entry={...op,kind,seq:op.seq ?? record.seq};
      const other=operations.get(key);
      if (other && canonicalJson(other)!==canonicalJson(entry)) throw new Error('同一操作出现不同记录 '+key);
      operations.set(key,entry);
    }
  }
  const target=query.target ?? BODY;
  const observed=op=>op.items[target]?.readback;
  const stamp=op=>Date.parse(observed(op)?.at ?? op.completed_at) || 0;
  const all = [...operations.values()].sort((a,b)=>
    Number.isInteger(a.seq) && Number.isInteger(b.seq) ? a.seq-b.seq : stamp(a)-stamp(b));
  const confirmed=all.filter(op=>/^[a-f0-9]{64}$/.test(observed(op)?.sha256));
  const pending=all.filter(op=>Object.values(op.items).some(it=>!it.readback && (it.written_at || it.pending)));
  const archives=confirmed.filter(op=>{
    const item=op.items[target];
    const original=item.before?.sha256;
    if (op.kind!=='archive' || item.mode==='verify_readback' || !item.before?.path ||
        !/^[a-f0-9]{64}$/.test(original) || original===item.local_sha256 ||
        item.local_sha256!==observed(op).sha256) return false;
    // 发送响应丢失时，覆盖前已核的基线与原目标补查共同确认可恢复的版本。
    return !!item.written_at || (item.readback.after_pending && item.expected_remote_sha256===original);
  });
  const archive=query.archive_id ? archives.find(op=>op.id===query.archive_id) : archives.at(-1);
  return {all, last_confirmed:confirmed.at(-1) ?? null, pending,
    archive:archive ?? null,before:archive?.items[target].before ?? null};
}

export function publicationStatus(paths) {
  const history = readPublishHistory(paths.featureRoot);
  const story = fs.existsSync(paths.storyPath) ? sha256Hex(fs.readFileSync(paths.storyPath)) : null;
  const remote = history.last_confirmed?.items['AR-design.md']?.readback?.sha256;
  return { ...history, story_sha256: story, matches_readback: !!story && remote === story };
}

const waiting = (reason, unlock_condition) => ({status:'waiting', reason, unlock_condition});
const unknown = () => waiting('write_state_unknown','原操作写入状态尚不可核，请在有权查询时核实本单读回，再续办同一请求。');

export async function managedArchive(input) {
  const {project_root:root, feature_dir, receipt_path, recover_only, locator, blueprint_id, component_id,
    request_file, design, document, baseline} = input;
  const payload = {locator, blueprint_id, component_id, request_file, design, document, baseline};
  if (typeof recover_only !== 'boolean' || Object.values(payload).some(v => !v)) return unknown();
  const feature = resolveAuthorizedPath(root,[root],feature_dir);
  const request = resolveAuthorizedPath(root,[root],request_file);
  const receipt = resolveAuthorizedPath(root,[path.dirname(request)],receipt_path);
  if (path.dirname(receipt) !== path.dirname(request) || !receipt.endsWith('.receipt.json')
      || path.resolve(root,document.path) !== path.join(feature,'AR/story.md')) return unknown();
  const history = readPublishHistory(feature);
  const matched = history.all.filter(op => op.kind === 'archive' && op.payload && canonicalJson(op.payload) === canonicalJson(payload));
  const sent = matched.filter(op => op.status !== 'not_written');
  if (sent.length) {
    if (sent.length !== 1) return unknown();
    let op=sent[0];
    if (history.pending.includes(op)) {
      const adapter=channel(root,'archive');
      if (!adapter.recoverOne || !op.items[BODY]?.local_sha256) return unknown();
      await adapter.recoverOne(path.basename(feature),undefined,'archive',op.id);
      op=readPublishHistory(feature).all.find(row=>row.kind==='archive' && row.id===op.id);
    }
    if (!op || Object.values(op.items).some(it=>!it.readback || it.local_sha256 && it.readback.sha256!==it.local_sha256)) return unknown();
    const readback = op.items[BODY]?.readback;
    if (!readback?.revision?.trim() || readback.sha256 !== document.sha256) return unknown();
    const actual = {...payload,readback:{revision:readback.revision,sha256:readback.sha256}};
    if (fs.existsSync(receipt)) {
      if (canonicalJson(JSON.parse(fs.readFileSync(receipt,'utf8'))) !== canonicalJson(actual)) return unknown();
    } else fs.writeFileSync(receipt, JSON.stringify(actual) + '\n', { flag:'wx' });
    return {status:'success', receipt:receipt_path};
  }
  if (history.pending.length) return unknown();
  if (recover_only) return matched.length
    ? waiting('not_written','此前未发出写入，可清除原待办后按当前稿继续。') : unknown();
  if (!matched.length) {
    const file = path.join(extensionRoot(root),'devops/adapters/scripts/archive.js');
    if (!fs.existsSync(file)) return unknown();
    const channel = createRequire(import.meta.url)(file);
    if (!channel.recordNotWritten) return unknown();
    resolveAuthorizedPath(root,[feature],path.join(feature,'AR/story-src/publish-history'));
    channel.recordNotWritten(feature,payload);
  }
  return archiveEligibility(root,feature,[request],document.sha256);
}

// S11 过渡保护：独立发布在 S13 接回原生同版审查资格前，仅以实际版次核验并保留等待。
function archiveEligibility(root,feature,refs,expected) {
  let gap;
  try {
    const file = path.join(feature,'AR/story.md');
    const storyBytes = fs.readFileSync(file);
    const figures = figureAssets(feature, storyBytes.toString('utf8'));
    const basisIdentity = { refs: (refs ?? []).map(r => String(r)) };
    const edition = describeEdition({ storyBytes, figureAssets: figures, basisIdentity });
    gap = expected && edition.story_sha256 !== expected ? '当前稿与所选版本不同'
      : '版次 ' + edition.edition_id + ' 未取得原调用的同版独立终答及签收';
  } catch (error) { gap=error.message; }
  return waiting('review_required',gap+'。保留本单和原件，未发送。');
}

export async function publish(paths,flags,values) {
  const {root,feature,featureRoot}=paths;
  resolveAuthorizedPath(root,[root],featureRoot);
  const archiveId=values.get('--archive-id');
  const history=readPublishHistory(featureRoot,{archive_id:archiveId});
  if (flags.has('--archive')===flags.has('--restore')) throw new Error('归档与恢复须按本次委托单独执行');
  if (history.pending.length) {
    const op=history.pending[0];
    if (history.pending.length!==1 || op.payload || (op.kind==='archive')!==flags.has('--archive')
        || archiveId && (op.kind==='archive'?op.id:op.archive_id)!==archiveId || paths.source!=='system')
      return {ok:false,status:'write_state_unknown',reason:'原操作须由原调用核实，未重传'};
    try {
      return await channel(root,'archive').recoverOne(feature,values.get('--token'),op.kind,op.id);
    } catch (error) { return {ok:false,status:'write_state_unknown',reason:error.message}; }
  }
  if (flags.has('--archive')) {
    const result=archiveEligibility(root,featureRoot,[paths.blueprintPath],values.get('--sha256'));
    return {ok:false,...result};
  }
  if (paths.source!=='system') throw new Error('本地单不访问远端恢复');
  const {archive,before}=history;
  if (!archive || !before?.path || !/^\.backups\/cloud\/[^/\\]+\.md$/.test(before.path)) throw new Error('本单无可证覆盖前备份 '+(archiveId ?? ''));
  const backup=resolveAuthorizedPath(root,[path.join(featureRoot,'.backups/cloud')],path.resolve(featureRoot,before.path));
  resolveAuthorizedPath(root,[featureRoot],backup);
  if (!fs.existsSync(backup) || sha256Hex(fs.readFileSync(backup))!==before.sha256)
    throw new Error('覆盖前备份缺失或摘要不符 '+before.path);
  const adapter=channel(root,'restore');
  if (!adapter.restoreFromArchive) throw new Error('目标渠道不支持按原归档恢复，请核对接版本');
  return adapter.restoreFromArchive(feature,values.get('--token'),{archive,cancel:values.get('--cancel-conflict'),
    prior:history.all.filter(op=>op.kind==='restore')});
}

export function feedback(root,message) {
  if (!message?.trim()) throw new Error('请原样提供问题说明');
  const dir=resolveAuthorizedPath(root,[root],path.join(extensionRoot(root),'devops/adapters/skills/feedback'));
  const skill=path.join(dir,'SKILL.md');
  if (!fs.existsSync(skill)) return {status:'unconfigured',sent:false,message};
  const entry=['record.mjs','record-mock.mjs'].find(name=>fs.existsSync(path.join(dir,name)));
  if (!entry) return {status:'unconfigured',skill,sent:false,message,reason:'无脚本入口，按目标仓 Skill 办理'};
  const file=resolveAuthorizedPath(root,[dir],path.join(dir,entry));
  const run=spawnSync(process.execPath,[file],{cwd:root,input:message,encoding:'utf8'});
  const fail=reason=>({ok:false,status:'failed',sent:false,message,reason});
  if (run.status!==0) return fail(run.error?.message || run.stderr || '反馈服务无有效回执');
  let receipt;
  try { receipt=JSON.parse(run.stdout); } catch {return fail('收件结果不可读，先核原发送');}
  if (receipt.mode==='mock' && receipt.sent===false && receipt.message===message)
    return {status:'mock',sent:false,message,receipt};
  if (entry==='record.mjs' && receipt.sent===true && receipt.id)
    return {status:'received',sent:true,message,receipt};
  return fail('未获实际接收凭据，先核原操作');
}
