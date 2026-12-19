import fs from 'node:fs';
import os from 'node:os';
import { spawnSync } from 'node:child_process';
import { figureAssets } from './figures.mjs';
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
  const input = {request,targets,sources,opinions,base,actor:data.actor ?? null};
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
  const originalAssets = figureAssets(paths.featureRoot,textOf(before[STORY]));
  const incoming = Object.fromEntries(sources.map(ref=>[ref,source(paths,ref)]));
  const change = {feature:paths.feature,update_id:id,input,started_at:new Date().toISOString(),
    before,originalAssets,reviewed:base ? source(paths,base) : null,incoming,decisions:[],ownedAfter:{}};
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
  if (!pending.length) {
    try { figureAssets(paths.featureRoot,fs.readFileSync(paths.storyPath,'utf8')); }
    catch (error) { pending.push(error.message); }
  }
  record.pending=pending;
  if (!pending.length) {
    record.status='closed';
    record.closed_at=new Date().toISOString();
  }
  atomicWriteJson(file,record);
  return {...updatePrepare(paths,record),ok:!pending.length};
}

function verifiedBytes(entry,rel) {
  if (!entry) return null;
  const buf = Buffer.from(entry.bytes,'base64');
  if (sha256Hex(buf)!==entry.sha256) throw new Error('备份摘要不符 '+rel);
  return buf;
}

// 按空行分段，每段作为一次合并单位。只采用无冲突的结果，不写冲突标记。
function retainedStory(before,owned,current,temp) {
  if (!current) throw new Error('现场正文不存在，先核对后续删除');
  if (!owned || hash(before)===hash(current)) return verifiedBytes(current,STORY);
  if (hash(owned)===hash(current)) return verifiedBytes(before,STORY);
  const files = [current,owned,before].map((entry,i)=>{
    const file = path.join(temp,String(i));
    const parts = verifiedBytes(entry,STORY).toString('utf8').split(/(?<=\n)(?=[ \t]*\r?\n|#{1,6} )|(?<=\n\n)|(?<=\r\n\r\n)/);
    fs.writeFileSync(file,parts.filter(Boolean).map(p=>JSON.stringify(p)+'\n\n').join(''));
    return file;
  });
  const merge = spawnSync('git',['merge-file','-p',...files],{encoding:'utf8',maxBuffer:16777216});
  if (merge.status!==0) {
    const at = merge.stdout?.split(/\r?\n/).findIndex(line=>line.startsWith('<<<<<<<')) ?? -1;
    throw new Error(STORY+' 人改冲突或无法合并，段落 '+(at<0?'未知':1+Math.floor(at/2))+' '+(merge.error?.message || merge.stderr || ''));
  }
  return Buffer.from(merge.stdout.trimEnd().split(/\r?\n/).filter(Boolean).map(v=>JSON.parse(v)).join(''));
}

function writeAsset(dest,bytes) {
  if (bytes===null) { fs.rmSync(dest,{force:true}); return; }
  fs.mkdirSync(path.dirname(dest),{recursive:true});
  const tmp = dest+'.'+process.pid+'.tmp';
  fs.writeFileSync(tmp,bytes,{flag:'wx'});
  try { fs.renameSync(tmp,dest); }
  finally { fs.rmSync(tmp,{force:true}); }
}

export function updateRestore(paths,id) {
  const {file,record} = updateRecord(paths,id);
  if (!record) throw new Error('没有本轮更新原件');
  if (record.status==='restored') return updatePrepare(paths,record);
  const {before,ownedAfter,originalAssets} = record;
  if (!before[STORY]?.bytes) throw new Error('缺少本轮写前正文');
  if (!Object.keys(ownedAfter).length) throw new Error('本轮没有已核实的写后实物');
  const current = capture(paths,Object.keys(before));
  const temp = fs.mkdtempSync(path.join(os.tmpdir(),'story-restore-'));
  try {
    const story = retainedStory(before[STORY],ownedAfter[STORY],current[STORY],temp);
    const retained = story.toString('utf8');
    const planned = new Map(), keep = new Set();
    const mirror = path.join(temp,'feature');
    fs.mkdirSync(mirror);
    const stage = (rel,bytes) => {
      const dest = resolveAuthorizedPath(mirror,[mirror],path.resolve(mirror,rel));
      writeAsset(dest,bytes);
    };
    // 只暂存图目录和非标准位置的实际引用。未知文件不进入撤回写集。
    function include(folder) {
      const dir = path.join(paths.featureRoot,folder);
      if (!fs.existsSync(dir)) return;
      resolveAuthorizedPath(paths.root,[paths.featureRoot],dir);
      for (const item of fs.readdirSync(dir,{withFileTypes:true})) {
        const rel = folder+'/'+item.name;
        if (item.isSymbolicLink()) throw new Error('图目录含链接 '+rel);
        if (item.isDirectory()) include(rel);
        else if (item.isFile()) stage(rel,fs.readFileSync(path.join(dir,item.name)));
      }
    }
    include('AR/figures');
    include('AR/story-src/figures');
    for (const item of originalAssets) {
      const actual = snapshot(resolveAuthorizedPath(paths.root,[paths.featureRoot],path.resolve(paths.featureRoot,item.path)));
      if (!Object.hasOwn(ownedAfter,item.path) && hash(actual)!==item.sha256)
        throw new Error('原图或依赖已变且无本轮备份 '+item.path);
      if (actual) stage(item.path,verifiedBytes(actual,item.path));
    }
    for (const [rel,owned] of Object.entries(ownedAfter)) {
      if (rel===STORY) continue;
      target(paths,rel);
      if (!Object.hasOwn(before,rel)) throw new Error('缺少写前快照 '+rel);
      if (hash(current[rel])===hash(before[rel])) continue;
      if (hash(current[rel])!==hash(owned)) throw new Error('后续人改与撤回争用 '+rel);
      const old = verifiedBytes(before[rel],rel);
      if (old) stage(rel,old);
      planned.set(rel,old);
    }
    const required = figureAssets(mirror,retained);
    for (const item of required) {
      const rel=item.path;
      if (!planned.has(rel)) continue;
      if (!planned.get(rel)) {
        if (originalAssets.some(a=>a.path===rel)) throw new Error('缺少写前图 '+rel);
        planned.delete(rel);
        keep.add(rel);
      } else {
        const name = path.posix.basename(rel);
        const previous = textOf(before[STORY]).split(/\r?\n/);
        if (retained.split(/\r?\n/).some(line=>line.includes(name) && !previous.includes(line)))
          throw new Error('后续正文仍引用同名新图 '+rel);
      }
    }
    for (const [rel,bytes] of planned) if (!bytes) stage(rel,null);
    figureAssets(mirror,retained);
    if (canonicalJson(hashes(current))!==canonicalJson(hashes(capture(paths,Object.keys(before)))))
      throw new Error('比较期间现场发生变化，请重新检查');
    if (sha256Hex(story)!==hash(current[STORY])) planned.set(STORY,story);
    const applied = [];
    try {
      for (const [rel,bytes] of [...planned].sort((a,b)=>Number(!a[1])-Number(!b[1]))) {
        writeAsset(target(paths,rel),bytes);
        applied.push(rel);
      }
      const check = fs.readFileSync(paths.storyPath);
      if (!check.equals(story) || canonicalJson(figureAssets(paths.featureRoot,check.toString('utf8')))!==canonicalJson(required))
        throw new Error('撤回后图文与预期不符');
      record.status='restored';
      record.restored_at=new Date().toISOString();
      atomicWriteJson(file,record);
    } catch (error) {
      for (const rel of applied.reverse()) writeAsset(target(paths,rel),verifiedBytes(current[rel],rel));
      throw error;
    }
    return {status:'restored',restored:applied,kept:[...keep],story_sha256:sha256Hex(story)};
  } finally {
    fs.rmSync(temp,{recursive:true,force:true});
  }
}
