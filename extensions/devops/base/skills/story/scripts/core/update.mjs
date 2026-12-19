import fs from 'node:fs';
import path from 'node:path';
import { atomicWriteJson, canonicalJson, resolveAuthorizedPath, sha256Hex } from '../../../../hooks/shared/paths.mjs';

export function updateRecord(paths, id) {
  if (!/^[A-Za-z0-9][A-Za-z0-9_.-]*$/.test(id ?? '')) throw new Error('请提供本轮 --update-id');
  resolveAuthorizedPath(paths.root,[paths.root],paths.featureRoot);
  const dir = path.join(paths.srcDir, 'updates', id);
  const file = resolveAuthorizedPath(paths.root, [paths.featureRoot], path.join(dir, 'record.json'));
  const record = fs.existsSync(file) ? JSON.parse(fs.readFileSync(file, 'utf8')) : null;
  if (record && (record.feature !== paths.feature || record.update_id !== id)) throw new Error('更新记录与本次身份不符');
  return { dir, file, record };
}

const STORY = 'AR/story.md';
const {update_files: {editable}} = JSON.parse(fs.readFileSync(new URL('../../contracts/story-chapters.json',import.meta.url),'utf8'));

function target(paths, rel) {
  if (typeof rel !== 'string' || /[\\:]/.test(rel) || rel.split('/').some(part=>!part || part==='.' || part==='..')
      || !editable.some(rule=>rule.endsWith('/**') ? rel.startsWith(rule.slice(0,-2)) : rule === rel))
    throw new Error('不在单次更新可编辑范围内 ' + rel);
  const abs = path.join(paths.featureRoot, rel);
  const real = resolveAuthorizedPath(paths.root,[paths.featureRoot],abs);
  if (path.relative(fs.realpathSync(paths.featureRoot),real).split(path.sep).join('/') !== rel)
    throw new Error('写入路径存在链接或别名 ' + rel);
  return real;
}

function snapshot(file) {
  if (!fs.existsSync(file)) return null;
  const bytes = fs.readFileSync(file);
  return {sha256:sha256Hex(bytes),bytes:bytes.toString('base64')};
}
const hash = entry => entry?.sha256 ?? null;
const textOf = entry => Buffer.from(entry?.bytes ?? '', 'base64').toString('utf8');
const hashes = files => Object.fromEntries(Object.entries(files).map(([rel,v])=>[rel,hash(v)]));
const capture = (paths,files) => Object.fromEntries(files.map(rel=>[rel,snapshot(target(paths,rel))]));
const source = (paths,ref) => snapshot(resolveAuthorizedPath(paths.root,[paths.root],ref));

export function updateInputs(paths,id,request,data={}) {
  const {file,record} = updateRecord(paths,id);
  const {targets=[STORY],sources=[],opinions=[],base=null} = data;
  const input = {request,targets,sources,opinions,base};
  if (record) {
    if (canonicalJson(input)!==canonicalJson(record.input)) throw new Error('更新编号已用于其他输入，请另选编号');
    return updatePrepare(paths,record);
  }
  if (!request?.trim() || !Array.isArray(targets) || !targets.length || new Set(targets.map(t=>String(t).toLowerCase())).size!==targets.length || !Array.isArray(sources) || !Array.isArray(opinions))
    throw new Error('请提供更新原话和目标清单');
  const before = capture(paths,[...new Set([STORY,...targets])]);
  if (!before[STORY]) throw new Error('当前稿缺失 ' + STORY);
  for (const row of opinions) {
    if (row.targets?.some(ref=>!targets.includes(ref))) throw new Error('意见目标未纳入本轮快照');
    if (!row.text?.trim() || !row.anchor?.trim() || !['wording','behavior'].includes(row.kind))
      throw new Error('每条意见须有原话、被评位置和影响类型');
  }
  const incoming = Object.fromEntries(sources.map(ref=>[ref,source(paths,ref)]));
  const change = {feature:paths.feature,update_id:id,input,started_at:new Date().toISOString(),
    before,reviewed:base ? source(paths,base) : null,incoming,decisions:[],ownedAfter:{}};
  atomicWriteJson(file,change);
  return updatePrepare(paths,change);
}

export function updatePrepare(paths,change) {
  if (!change) throw new Error('本轮尚未保留原件，请先办理 inputs');
  const {input,before,ownedAfter,reviewed,incoming,decisions} = change;
  const current = capture(paths,Object.keys(before));
  const issues = [];
  const sources = Object.entries(incoming).map(([ref,raw])=>{
    if (!raw || hash(source(paths,ref))!==hash(raw)) issues.push('来源缺失或已换版 ' + ref);
    return {path:ref,sha256:hash(raw),status:!raw?'missing':'acquired'};
  });
  const opinions = input.opinions.map((row,index)=>{
    const base = reviewed ?? (!input.base && !row.external ? before[STORY] : null);
    const find = entry => textOf(entry).split(/\r?\n/).filter(line=>line.includes(row.anchor));
    const original = find(base), local = find(current[STORY]);
    const conflict = !base || row.version && row.version !== hash(base) ? '缺被评版或版次不符'
      : original.length !== 1 || local.length !== 1 || original[0] !== local[0] ? '定位不唯一或同段已改' : null;
    const decision = decisions[index];
    return {...row,index,route:row.kind==='behavior'?'original_request':'author',conflict:decision ? decision.conflict : conflict,
      decision:decision ?? null, pending:!decision || decision.outcome==='pending'};
  });
  const links = textOf(current[STORY]).split(/\r?\n/).flatMap((line,i)=>
    /^#{2,4} |!\[|^\||^(?:~~~|```)mermaid/.test(line) ? [{line:i+1,text:line}] : []);
  return {feature:change.feature,update_id:change.update_id,request:input.request,
    status:change.status ?? 'open',before:hashes(before),current:hashes(current),ownedAfter:hashes(ownedAfter),
    reviewed:hash(reviewed),sources,opinions,issues,targets:input.targets,inspect:links,
    pending:change.pending ?? [],started_at:change.started_at,closed_at:change.closed_at};
}

export function updateFeedback(paths,id,data) {
  const {file,record} = updateRecord(paths,id);
  const prep = updatePrepare(paths,record);
  const {index,outcome,reason,authority} = data;
  const row = prep.opinions[index];
  if (prep.status!=='open' || !Number.isInteger(index) || !row || !reason?.trim()
      || !['accepted','equivalent','retained','pending'].includes(outcome))
    throw new Error('只处理本轮未结束的意见，按原序号给出决定和处理依据');
  if (outcome!=='pending' && (row.kind==='behavior' || row.conflict)) {
    const evidence = authority && source(paths,authority);
    if (!evidence?.bytes || [record.reviewed,...Object.values(record.incoming),...Object.values(record.before)].some(item=>hash(item)===hash(evidence)))
      throw new Error('缺原请求或设计责任方的有效决定，来稿不能自行证明采纳');
    data = {...data,authority_sha256:evidence.sha256};
  }
  record.decisions[index] = {...data,conflict:row.conflict};
  atomicWriteJson(file,record);
  return updatePrepare(paths,record);
}

export function updateClose(paths,id,results) {
  const {file,record} = updateRecord(paths,id);
  const prep = updatePrepare(paths,record);
  if (prep.status==='restored') throw new Error('本轮已撤回');
  if (prep.status==='closed') return prep;
  const pending = [...prep.issues,...prep.opinions.filter(r=>r.pending).map(r=>'意见 '+r.index+' 未决')];
  for (const row of prep.opinions) {
    const decision = row.decision;
    if (decision?.authority_sha256 && hash(source(paths,decision.authority))!==decision.authority_sha256)
      pending.push('裁定依据已变 ' + decision.authority);
  }
  for (const rel of prep.targets) {
    const item = snapshot(target(paths,rel));
    const result = results?.[rel];
    if (result && result.sha256===hash(item) && (item?.bytes || (rel!==STORY && result.deleted===true))) {
      if (hash(record.before[rel])!==hash(item)) record.ownedAfter[rel]=item;
      else {
        delete record.ownedAfter[rel];
        if (!result.kept?.trim()) pending.push(rel+' 未变，请说明保留依据');
      }
    } else if (!Object.hasOwn(record.ownedAfter,rel) || hash(record.ownedAfter[rel])!==hash(item))
      pending.push(rel+' 缺本轮写后实物或摘要不符');
  }
  for (const row of prep.opinions.filter(r=>r.decision?.outcome==='accepted')) {
    for (const rel of row.targets ?? [STORY]) {
      if (!Object.hasOwn(record.ownedAfter,rel)) pending.push('已采纳意见 '+row.index+' 尚无对应实物 '+rel);
    }
  }
  record.pending=pending;
  if (!pending.length) {
    record.status='closed';
    record.closed_at=new Date().toISOString();
  }
  atomicWriteJson(file,record);
  return {...updatePrepare(paths,record),ok:!pending.length};
}
